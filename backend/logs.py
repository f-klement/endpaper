"""What a log record is: one structured shape, the context it was written in, and what it never carries.

**The shape.** Every record renders the same keys: `timestamp` in UTC with its offset,
`level`, `logger`, `event`, `message`, then the open context (`request_id`, `method`,
`route`, `member_id` for a request; `job`, `job_id`, `member_id` for a job) when one is
open, then the call site's own fields, then `exception` when the record carries one. JSON
renders it as one object per line for a collector; text renders it as one line for a
person at a terminal. `configure` installs one of the two on the root logger once, at
startup, and routes uvicorn's own logs through it.

**An event** is a dotted, lower case `noun.verb` in the past tense, such as
`loan.created` or `sign_in.refused`, so one filter on the name finds every instance. A
call site names one through `event`, which returns the `extra` mapping, and keeps its
message for the person reading: a site that has not been converted renders `event` as
null.

**A context** is opened by `RequestLog` around each HTTP request and by `job` around work
no request carries: a listener's connection, a ticker's pass, a run's loop.

**What never goes into a record**, as message or as field: a person's name or username,
an email or postal address, a password, a token, an API key, a card number, a patron
barcode or PIN, or a title from a shelf the reader of the log could not see. The member
id, a book id, an ISBN, a catalogue's name, a URL's host through `host`, a status and a
count may. Two nets sit under that rule, neither of them the rule: a field whose name
says it is one of those is redacted, at any depth, and a field's value is written only
when it is a plain scalar, a date, an enum, or a mapping or sequence of those
(`_rendered`); anything else becomes its type's name. Nothing can redact a message, which
is free text.
"""

import itertools
import json
import logging
import re
import secrets
import sys
import time
from collections.abc import Awaitable, Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, date, datetime
from enum import Enum
from typing import IO, Final
from urllib.parse import urlparse

import idna
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from enums import LogFormat

logger = logging.getLogger("endpaper.request")

#: Taken from a request when it is well formed, generated when it is not, and always
#: returned on the response, so one request can be found on both sides of a proxy.
REQUEST_ID_HEADER: Final = "X-Request-ID"

#: What an incoming id must be to be kept: short, and nothing a log line would render
#: differently from what was sent. Anything else is replaced rather than cleaned, so a
#: forged id cannot carry a newline or an escape into a text log.
_WELL_FORMED_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")

#: What a host may hold beside ASCII letters and digits: dots and hyphens, the
#: underscore some internal names carry, and an IPv6 literal's colons and
#: brackets.
_HOST_PUNCTUATION: Final = frozenset(".-_:[]")

#: The longest host a record names. A DNS name is at most 253 characters.
_HOST_MAX: Final = 253

#: What a redacted field's value becomes.
REDACTED: Final = "[redacted]"

#: A field whose lower cased name contains one of these is redacted. Each is long enough
#: not to occur inside an ordinary word.
_SECRET_FRAGMENTS: Final = (
    "password",
    "passwd",
    "passphrase",
    "secret",
    "token",
    "apikey",
    "authorization",
    "cookie",
    "credential",
    "session",
    "jwt",
    "email",
    "phone",
    "iban",
    "barcode",
    "username",
    "surname",
    "address",
    "title",
)

#: Too short to match inside a word (`pin` is in `shipping`, `otp` in `footprint`), so
#: matched as a whole word of the name: `pin`, `pin_code`, `patron_pin`.
_SECRET_WORDS: Final = frozenset({"pin", "otp"})

#: Words that name a secret only after the word before them: `key` alone is a setting's or
#: a tag's key and `name` alone may be a catalogue's, but `access_key`, `X-Auth-Key` and
#: `display_name` are secrets.
_SECRET_PAIRS: Final = frozenset(
    {
        ("api", "key"),
        ("private", "key"),
        ("access", "key"),
        ("auth", "key"),
        ("signing", "key"),
        ("secret", "key"),
        ("card", "number"),
        ("display", "name"),
        ("full", "name"),
        ("first", "name"),
        ("last", "name"),
        ("given", "name"),
        ("family", "name"),
        ("real", "name"),
        ("user", "name"),
        ("patron", "name"),
        ("member", "name"),
    }
)

#: Names that are a secret only as the whole name.
_SECRET_NAMES: Final = frozenset({"pin", "key", "name"})

#: Where a camel cased name changes word: `accessKey` is `access` and `key`.
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")

#: The types a value is written as itself. Exact types, not subclasses: a subclass of
#: `str` can override `__str__`, which is what a text record writes.
_SCALARS: Final = frozenset({str, int, float, bool, type(None)})

#: Control characters, which a text record writes escaped so that a value holding a
#: newline cannot forge a second record.
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")

#: The keys the text rendering writes as its head rather than as `name=value`.
_TEXT_HEAD: Final = frozenset({"timestamp", "level", "logger", "message"})

#: The uvicorn loggers that render through the root's formatter, and the access log,
#: which the request record replaces. Uvicorn configures its own handlers before it
#: imports the app, so `configure` runs after and its changes stand.
_SERVER_LOGGERS: Final = ("uvicorn", "uvicorn.error")
_ACCESS_LOGGER: Final = "uvicorn.access"


@dataclass
class _Context:
    """What every record written inside it carries. Mutable on purpose: see `bind_member`.

    **Holds the request's scope rather than its route**, because the router writes the
    route into the scope only once it matches, after the context opened: read at render
    time, a record written inside the route names it.
    """

    opened_with: dict[str, object]
    scope: Scope | None = None
    member_id: int | None = None

    def fields(self) -> dict[str, object]:
        known = self.opened_with | {"route": _route_template(self.scope), "member_id": self.member_id}
        return {name: value for name, value in known.items() if value is not None}


_context: ContextVar[_Context | None] = ContextVar("endpaper_log_context", default=None)


def event(name: str, /, **fields: object) -> dict[str, object]:
    """The `extra` a call site passes to name its event and carry its fields.

    `logger.info("Signed in", extra=logs.event("sign_in.succeeded", member_id=3))`.
    `name` is positional only, so a field may be called `name` too.
    """
    return {"event": name, "fields": fields}


def host(url: str) -> str:
    """The host of `url`, for a record, or `unknown`. **Never the URL**: a path or a
    query may carry a token, and a member or an admin typed it.

    **`unknown` unless every character is one a host has.** On a malformed URL
    `urlparse` reads path text as the host: after a backslash, a `;`, a space or a
    `%40`, and after a tab, which it deletes before parsing, so that one is refused
    on the text. The text is stripped first, as `notifications.checked_url` strips it
    before sending, so a stored row ending in a newline is named.

    **An internationalised name is written as the name httpx dials**, encoded by the
    `idna` package as httpx encodes it. Python's own `idna` codec is IDNA 2003 and maps
    `straße` to `strasse`, a different name that may exist.
    """
    trimmed = url.strip()
    if any(character in trimmed for character in "\t\r\n"):
        return "unknown"
    try:
        name = urlparse(trimmed).hostname or ""
        if not name.isascii():
            name = idna.encode(name).decode("ascii")
    except ValueError:
        # `idna.IDNAError`, which a name IDNA cannot encode raises, is a
        # `UnicodeError` and so one of these.
        return "unknown"
    return name[:_HOST_MAX] if _is_host_text(name) else "unknown"


def _is_host_text(name: str) -> bool:
    """Whether `name` is non empty and every character is one a host has, by `_HOST_PUNCTUATION`."""
    return bool(name) and all(
        (character.isascii() and character.isalnum()) or character in _HOST_PUNCTUATION for character in name
    )


def bind_member(member_id: int) -> None:
    """Name the member the open context acts as, for every record after this one.

    **Mutates the open context rather than setting the variable.** A sync dependency,
    which is where the member is resolved, runs in a worker thread on a copy of the
    context, so a `set` there would never reach the request record the middleware writes.
    """
    context = _context.get()
    if context is not None:
        context.member_id = member_id


@contextmanager
def job(kind: str) -> Iterator[str]:
    """Open a context for work no HTTP request carries, and yield its fresh id.

    Every record inside carries `job` (`kind`, such as `sip2.connection`) and `job_id`, and
    `bind_member` reaches it as it does a request's. Opened inside a request, it stands in
    for the request's context until it closes, and **keeps the request's `request_id`**, so
    a backup or an import a request runs joins its `request.completed`.
    """
    job_id = secrets.token_hex(16)
    opened = _context.set(_Context(_request_id_carried() | {"job": kind, "job_id": job_id}))
    try:
        yield job_id
    finally:
        _context.reset(opened)


def _request_id_carried() -> dict[str, object]:
    """The open context's `request_id`, for a job opened inside it, or nothing."""
    open_context = _context.get()
    request_id = None if open_context is None else open_context.opened_with.get("request_id")
    return {} if request_id is None else {"request_id": request_id}


def _words(name: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", _CAMEL_BOUNDARY.sub("_", name).lower())


def _is_secret(name: str) -> bool:
    lowered = name.lower()
    words = _words(name)
    return (
        lowered in _SECRET_NAMES
        or any(fragment in lowered for fragment in _SECRET_FRAGMENTS)
        or not _SECRET_WORDS.isdisjoint(words)
        or not _SECRET_PAIRS.isdisjoint(itertools.pairwise(words))
    )


def _type_name(value: object) -> str:
    return f"<{type(value).__name__}>"


def _rendered(value: object) -> object:
    """`value` as far as a record may show it.

    **An allowlist of types, because a value's `str` is whatever its class chose**: a
    pydantic model's names every field, its password included, and an ORM row's names its
    columns. Anything not listed here becomes its type's name, whatever key carries it.
    """
    if isinstance(value, Enum):
        return _rendered(value.value)
    if type(value) in _SCALARS:
        return value
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Mapping):
        return _redacted(value)
    if isinstance(value, list | tuple | set | frozenset):
        return [_rendered(item) for item in value]
    return _type_name(value)


def _key(name: object) -> str:
    return name if type(name) is str else str(_rendered(name))


def _redacted(fields: Mapping[object, object]) -> dict[str, object]:
    named = {_key(name): value for name, value in fields.items()}
    return {name: _redacted_value(name, value) for name, value in named.items()}


def _redacted_value(name: str, value: object) -> object:
    return REDACTED if _is_secret(name) else _rendered(value)


def _timestamp(created: float) -> str:
    return datetime.fromtimestamp(created, UTC).isoformat(timespec="milliseconds")


def _call_site_fields(record: logging.LogRecord) -> dict[str, object]:
    fields = getattr(record, "fields", None)
    return _redacted(fields) if isinstance(fields, Mapping) else {}


def _context_fields() -> dict[str, object]:
    context = _context.get()
    return {} if context is None else context.fields()


def _structured(record: logging.LogRecord) -> dict[str, object]:
    """The record as the ordered mapping both renderings write."""
    shaped: dict[str, object] = {
        "timestamp": _timestamp(record.created),
        "level": record.levelname.lower(),
        "logger": record.name,
        "event": _rendered(getattr(record, "event", None)),
        "message": record.getMessage(),
    }
    for name, value in (_context_fields() | _call_site_fields(record)).items():
        shaped.setdefault(name, value)
    return shaped


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        shaped = _structured(record)
        if record.exc_info:
            shaped["exception"] = self.formatException(record.exc_info)
        # Every value is already one `_rendered` allows; the default is for a context
        # value nobody foresaw, which renders as its type rather than losing the record.
        return json.dumps(shaped, default=_type_name, ensure_ascii=False)


def _escaped(text: object) -> str:
    """`text` with each control character written as its escape: `\\n`, `\\x1b`."""
    return _CONTROL.sub(lambda found: repr(found.group())[1:-1], str(text))


class _TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        shaped = _structured(record)
        head = " ".join(
            _escaped(part) for part in (shaped["timestamp"], record.levelname, record.name, shaped["message"])
        )
        tail = " ".join(
            f"{_escaped(name)}={_escaped(value)}"
            for name, value in shaped.items()
            if name not in _TEXT_HEAD and value is not None
        )
        line = f"{head} {tail}" if tail else head
        # The traceback is left as it is: it is many lines by nature, and follows the record's.
        if record.exc_info:
            line = f"{line}\n{self.formatException(record.exc_info)}"
        return line


def formatter_for(rendering: LogFormat) -> logging.Formatter:
    """The formatter that renders a record as `rendering` says."""
    return {LogFormat.JSON: _JsonFormatter, LogFormat.TEXT: _TextFormatter}[rendering]()


class _Handler(logging.StreamHandler[IO[str]]):
    """The one handler `configure` installs, a type of its own so a second call finds it."""


def configure(rendering: LogFormat, level: int, stream: IO[str] | None = None) -> None:
    """Install the one handler on the root logger, and route uvicorn's logs through it.

    **Replaces only its own handler**, so another one on the root, such as a test
    runner's capture, keeps receiving. Writes to stderr unless given `stream`. Uvicorn's
    loggers lose the level uvicorn gave them, so `level` governs their lines too.
    """
    root = logging.getLogger()
    for handler in [handler for handler in root.handlers if isinstance(handler, _Handler)]:
        root.removeHandler(handler)
    handler = _Handler(stream or sys.stderr)
    handler.setFormatter(formatter_for(rendering))
    root.addHandler(handler)
    root.setLevel(level)
    for name in _SERVER_LOGGERS:
        server = logging.getLogger(name)
        server.handlers.clear()
        server.setLevel(logging.NOTSET)
        server.propagate = True
    access = logging.getLogger(_ACCESS_LOGGER)
    access.handlers.clear()
    access.propagate = False
    access.disabled = True


def _request_id(scope: Scope) -> str:
    """The caller's id where it is well formed, else a fresh one."""
    sent = dict(scope.get("headers", ())).get(REQUEST_ID_HEADER.lower().encode(), b"")
    offered = sent.decode("latin-1")
    return offered if _WELL_FORMED_ID.fullmatch(offered) else secrets.token_hex(16)


def _route_template(scope: Scope | None) -> str | None:
    path = getattr((scope or {}).get("route"), "path", None)
    return path if isinstance(path, str) else None


def route_of(scope: Scope) -> str:
    """The path template of the route that answered `scope`, or `unrouted`.

    What a record names a request by, never its path, which can carry a capability token
    in a segment (`/download/{token}`) and a member's own words in another.
    """
    return _route_template(scope) or "unrouted"


@dataclass
class _Answer:
    """What the caller was sent and when, read off the messages as they pass."""

    started: float
    # 500 until a response starts: a crash that answers nothing is what the server sends.
    status: int = 500
    ended: float | None = None

    def duration_ms(self, clock: Callable[[], float]) -> float:
        ended = clock() if self.ended is None else self.ended
        return (ended - self.started) * 1000


class RequestLog:
    """Open a request context around each HTTP request, return its id, and write one
    `request.completed` record when it ends. Outermost, so every record a request causes
    is inside it.

    **The duration ends at the answer's last byte**, which is what the caller waited for:
    a background task, such as a mail, runs inside the app call after it and is not
    counted. A task the request starts, by `asyncio.create_task` or FastAPI's background
    tasks, copies the context, so its records carry the request id too.
    """

    def __init__(self, app: ASGIApp, clock: Callable[[], float] = time.perf_counter) -> None:
        self.app = app
        self.clock = clock

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = _request_id(scope)
        context = _Context({"request_id": request_id, "method": scope["method"]}, scope=scope)
        opened = _context.set(context)
        answer = _Answer(started=self.clock())
        try:
            await self.app(scope, receive, _stamping(send, request_id, answer, self.clock))
        finally:
            _complete(context, answer.status, answer.duration_ms(self.clock))
            _context.reset(opened)


def _is_the_last_byte(message: Message) -> bool:
    return message["type"] == "http.response.body" and not message.get("more_body", False)


def _stamping(
    send: Send, request_id: str, answer: _Answer, clock: Callable[[], float]
) -> Callable[[Message], Awaitable[None]]:
    """`send`, with the request id added to the response's headers, its status kept and
    the time its last byte went noted."""

    async def stamped(message: Message) -> None:
        if message["type"] == "http.response.start":
            answer.status = message["status"]
            MutableHeaders(scope=message).append(REQUEST_ID_HEADER, request_id)
        await send(message)
        if _is_the_last_byte(message):
            answer.ended = clock()

    return stamped


def _complete(context: _Context, status: int, duration_ms: float) -> None:
    logger.info(
        "%s %s %s",
        context.opened_with["method"],
        route_of(context.scope or {}),
        status,
        extra=event("request.completed", status=status, duration_ms=round(duration_ms, 1)),
    )
