"""SIP2, the validation subset: login, patron status and patron information, as pure functions over one line.

A vendor of licensed content asks whether a library card and its PIN are valid
over SIP2 (owner, Q207). This module is the protocol and nothing else: it reads
one request line, keeps one connection's state, and writes one reply line. The
listener that carries the lines over TLS and the `Door` that answers behind it
(`patron_access.Sip2Door`) live elsewhere, so every rule here is tested without a socket or a database.

**The subset is closed** (Q207): login (93), SC status (99), patron status (23),
patron information (63), end patron session (35) and request ACS resend (97).
Any other command closes the connection, so checkout, checkin, renew and fee
paid answer nothing at all rather than a refusal a client might retry.

**A reply says valid or not and nothing else** (Q206): the one verdict is
written to `BL` (valid patron) and `CQ` (valid patron password) alike, so no
reply tells a caller which half failed, the personal name `AE` is sent empty,
and no count, fee, item or address is filled in. A request without a patron
password is not valid: the door always checks one.

**Login comes first and succeeds once**: anything before a good login, a wrong
login, a second login or a closed door closes the connection. A caller learns
nothing from a wrong secret but that the line went down.

**Every patron check spends the caller's window**, the HTTP door's own count
per caller over all its connections and both doors, before the door is asked:
opening more connections or switching protocol buys a caller no more guesses.

The layout of every message is the public SIP2 2.0 specification's. A line
ends in a carriage return; optional error detection appends `AY` and one
sequence digit, then `AZ` and a checksum, and a reply carries them back when
the request did.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Final, NamedTuple, Protocol

from fastapi import HTTPException

from models import VALIDATION_CALLER_NAME_MAX
from ratelimit import patron_validation_limiter, validation_caller_key
from schemas.patron_account import VALIDATION_SECRET_MAX, VALIDATION_USER_MAX
from schemas.user import MAX_PASSWORD_BYTES

#: The longest request line read, terminator excluded: a longer one is
#: malformed. The longest legal request in the subset is a few hundred bytes.
MAX_LINE: Final = 2048

#: Unreadable lines in a row before the connection closes. The spec's answer to
#: one is `96`, a request to send it again, which a broken client repeats forever.
MAX_RESENDS: Final = 3

#: The longest value, in characters, of each field the door reads: the HTTP
#: door's own bounds on `user`, `pass` and `secret`, and a caller's name as an
#: admin may write it. A longer one makes the line malformed, so nothing
#: unbounded reaches the door.
_FIELD_BOUNDS: Final = {
    "AA": VALIDATION_USER_MAX,
    "AD": MAX_PASSWORD_BYTES,
    "CN": VALIDATION_CALLER_NAME_MAX,
    "CO": VALIDATION_SECRET_MAX,
}

#: Patron status flags: all clear, or the four privileges denied. One pair, so
#: the flags say no more than the verdict does.
_STATUS_VALID: Final = " " * 14
_STATUS_INVALID: Final = "YYYY" + " " * 10

#: `\Z`, not `$`: `$` also matches before a final line feed, which would read a
#: line ending `AZ` and four hex digits and a LF as checked.
_TRAILER: Final = re.compile(rb"(?:AY([0-9]))?AZ([0-9A-Fa-f]{4})\Z")

#: A language code is three ASCII digits. `[0-9]`, not `\d`, which takes any
#: script's digits, each more than one byte on the wire.
_LANGUAGE: Final = re.compile(r"[0-9]{3}")

#: The 16 messages of an ACS status's `BX` field, in the spec's order.
_BX_ORDER: Final = (
    "23",
    "11",
    "09",
    "01",
    "99",
    "97",
    "93",
    "63",
    "35",
    "37",
    "17",
    "19",
    "25",
    "15",
    "29",
    "65",
)


class Verdict(Enum):
    """The door's answer on one patron.

    `CLOSE` is for a caller the door no longer serves, such as one withdrawn
    since it logged in: the connection closes rather than answering a valid
    patron not valid on a line that stays up.
    """

    VALID = "valid"
    NOT_VALID = "not valid"
    CLOSE = "close"


class Caller(NamedTuple):
    """A logged in caller as the door named it: its id and what the door recognised it by.

    **`identity` is checked again on every reload, so an id alone never
    stands for the caller.** SQLite hands a deleted top id to the next row,
    and a connection holding only the id of a withdrawn caller would go on
    validating as whichever caller was added after it.
    """

    id: int
    identity: str


class Door(Protocol):
    """What the protocol asks of the application. Each answer may read the database.

    `login` names a caller, or None for a wrong name or secret;
    `open` is whether the switches let SIP2 answer now; `validate` is the one
    verdict on a patron's card number or username and password, for the caller
    asking.
    """

    def open(self) -> bool: ...

    def login(self, user: str, password: str, now: datetime) -> Caller | None: ...

    def validate(self, caller: Caller, patron: str, password: str, now: datetime) -> Verdict: ...


@dataclass(frozen=True)
class Request:
    """One parsed request: its command, fixed fields, first value of each variable field, sequence digit.

    `fields` stays out of the repr: it holds the patron's PIN and the caller's secret.
    """

    command: str
    fixed: tuple[str, ...]
    fields: dict[str, str] = field(repr=False)
    sequence: str | None
    checked: bool


@dataclass(frozen=True)
class Malformed:
    """A line that did not parse, failed its checksum or ran past a bound: answered `96`."""


@dataclass(frozen=True)
class Unsupported:
    """A command outside the subset: the connection closes."""

    command: str


@dataclass(frozen=True)
class Reply:
    """What the listener writes, if anything, and whether it closes the connection after."""

    data: bytes | None
    close: bool = False


def _spend_the_window(caller_id: int) -> bool:
    """Spend one of the caller's checks, or False when its minute is spent.

    The HTTP door's limiter under its key, never a window of SIP2's own: one
    would give a caller a second 300 a minute by asking through both doors.
    """
    try:
        patron_validation_limiter.check(validation_caller_key(caller_id))
    except HTTPException:
        return False
    return True


def checksum(data: bytes) -> str:
    """The spec's checksum of `data`: its byte sum's 16 bit two's complement, four upper case hex digits."""
    return f"{-sum(data) & 0xFFFF:04X}"


def parse(line: bytes) -> Request | Malformed | Unsupported:
    """One request line, its CR removed.

    A client ending its lines CR LF leaves the LF at the head of the next line,
    so one leading LF is dropped. A checksum is verified before anything else
    is read, so a corrupted line is `Malformed` whatever it would have said.
    Not UTF-8, past `MAX_LINE` or a field past its bound is `Malformed`.
    """
    line = line.removeprefix(b"\n")
    if len(line) > MAX_LINE:
        return Malformed()
    match = _TRAILER.search(line)
    if match is not None and checksum(line[: match.start(2)]) != match.group(2).decode().upper():
        return Malformed()
    body = line if match is None else line[: match.start()]
    try:
        text = body.decode()
    except UnicodeDecodeError:
        return Malformed()
    return _request(text, match)


def _request(text: str, match: re.Match[bytes] | None) -> Request | Malformed | Unsupported:
    """The request a decoded line holds, its trailer already removed and verified."""
    command = text[:2]
    spec = _COMMANDS.get(command)
    if spec is None:
        return Unsupported(command) if len(command) == 2 else Malformed()
    fixed = _fixed(text[2:], spec.widths)
    fields = _variable(text[2 + sum(spec.widths) :])
    if fixed is None or not _within_bounds(fields):
        return Malformed()
    sequence = None if match is None or match.group(1) is None else match.group(1).decode()
    return Request(command, fixed, fields, sequence, match is not None)


def _fixed(text: str, widths: tuple[int, ...]) -> tuple[str, ...] | None:
    """The fixed fields at the head of `text`, or None when it is too short for them."""
    if len(text) < sum(widths):
        return None
    starts = [sum(widths[:index]) for index in range(len(widths))]
    return tuple(text[start : start + width] for start, width in zip(starts, widths, strict=True))


def _variable(text: str) -> dict[str, str]:
    """The variable fields: two character code, value, `|`. The first of a repeated code wins.

    A last field without its `|` is read too, since some clients drop it.
    """
    fields: dict[str, str] = {}
    for part in text.split("|"):
        if len(part) >= 2:
            fields.setdefault(part[:2], part[2:])
    return fields


def _within_bounds(fields: dict[str, str]) -> bool:
    return all(len(fields.get(code, "")) <= bound for code, bound in _FIELD_BOUNDS.items())


def _sip_date(now: datetime) -> str:
    """The spec's 18 character date, `YYYYMMDDZZZZHHMMSS`, in UTC: `now` is naive UTC."""
    return f"{now:%Y%m%d}   Z{now:%H%M%S}"


def _frame(body: str, request: Request) -> bytes:
    """`body` as a line on the wire, with `AY` and `AZ` when the request carried error detection."""
    if request.checked:
        body += ("" if request.sequence is None else f"AY{request.sequence}") + "AZ"
        body += checksum(body.encode())
    return (body + "\r").encode()


def _field(code: str, value: str) -> str:
    """One variable field. A value never carries the separator or a line end, whatever was echoed."""
    return code + re.sub(r"[|\r\n]", "", value) + "|"


def _yes_no(flag: bool) -> str:
    return "Y" if flag else "N"


def _language(request: Request) -> str:
    """The request's language, echoed only as three ASCII digits; anything else is `000`, unknown.

    A raw echo would carry a separator, a line end or a multibyte character
    that shifts every later fixed position of the reply.
    """
    code = request.fixed[0]
    return code if _LANGUAGE.fullmatch(code) else "000"


def _login_response(ok: bool) -> str:
    """94: whether the login was accepted."""
    return "94" + ("1" if ok else "0")


def _acs_status(now: datetime) -> str:
    """98: online, accepting no circulation, offering the subset in `BX`.

    `AO` is required and sent empty: the ACS names no institution of its own,
    and the 99 carries none to echo. The timeout is in tenths of a second, as
    the spec counts it.
    """
    flags = "Y" + "N" * 5
    head = f"98{flags}030003{_sip_date(now)}2.00"
    return head + _field("AO", "") + _field("BX", SUPPORTED_MESSAGES)


def _patron_status_response(request: Request, valid: bool, now: datetime) -> str:
    """24: the verdict, echoing the request's language, institution and patron identifier."""
    status = _STATUS_VALID if valid else _STATUS_INVALID
    return f"24{status}{_language(request)}{_sip_date(now)}" + _patron_fields(request, valid)


def _patron_information_response(request: Request, valid: bool, now: datetime) -> str:
    """64: as 24, with the six item counts at zero, since the door tells no more than the verdict."""
    status = _STATUS_VALID if valid else _STATUS_INVALID
    counts = "0000" * 6
    return f"64{status}{_language(request)}{_sip_date(now)}{counts}" + _patron_fields(request, valid)


def _patron_fields(request: Request, valid: bool) -> str:
    """`AO`, `AA`, an empty `AE`, and the verdict in both `BL` and `CQ`."""
    institution = request.fields.get("AO", "")
    patron = request.fields.get("AA", "")
    verdict = _yes_no(valid)
    named = _field("AO", institution) + _field("AA", patron) + _field("AE", "")
    return named + _field("BL", verdict) + _field("CQ", verdict)


def _end_session_response(request: Request, now: datetime) -> str:
    """36: the session ended, which holds nothing to end here."""
    institution = request.fields.get("AO", "")
    patron = request.fields.get("AA", "")
    return f"36Y{_sip_date(now)}" + _field("AO", institution) + _field("AA", patron)


#: The answer to an unreadable line. Bare: a line that failed to parse has no
#: sequence number to carry back.
RESEND: Final = b"96\r"

_CLOSE: Final = Reply(None, close=True)

#: Writes one patron reply from the request, the verdict and the time.
_Respond = Callable[[Request, bool, datetime], str]


@dataclass
class Session:
    """One connection's state: the caller once logged in, the last reply, unreadable lines in a row.

    `answer` is the whole protocol: the listener feeds it each line and writes
    what it returns. The door is asked about the switches on every message
    after login, so turning SIP2 off closes a live connection at its next request.
    """

    door: Door
    caller: Caller | None = None
    last: bytes | None = None
    resends: int = 0

    def answer(self, line: bytes, now: datetime) -> Reply:
        """The reply to one request line, its terminator removed."""
        request = parse(line)
        if isinstance(request, Malformed):
            return self._unreadable()
        self.resends = 0
        if isinstance(request, Unsupported) or not self._allowed(request.command):
            return _CLOSE
        reply = _COMMANDS[request.command].handler(self, request, now)
        if reply.data is not None and request.command != "97":
            self.last = reply.data
        return reply

    def _unreadable(self) -> Reply:
        """A resend asked for, `MAX_RESENDS` in a row at most; before a login, a close at once.

        **Closed at once before a login**: a resend there would let a client
        with no credentials hold its slot for an idle bound a line.
        """
        self.resends += 1
        return _CLOSE if self.caller is None or self.resends > MAX_RESENDS else Reply(RESEND)

    def _allowed(self, command: str) -> bool:
        """Login only before a login; after one, everything but login, and only while the door is open."""
        if self.caller is None:
            return command == "93"
        return command != "93" and self.door.open()

    def _login(self, request: Request, now: datetime) -> Reply:
        user = request.fields.get("CN", "")
        password = request.fields.get("CO", "")
        caller = self.door.login(user, password, now) if self.door.open() else None
        if caller is None:
            return Reply(_frame(_login_response(False), request), close=True)
        self.caller = caller
        return Reply(_frame(_login_response(True), request))

    def _status(self, request: Request, now: datetime) -> Reply:
        return Reply(_frame(_acs_status(now), request))

    def _patron_status(self, request: Request, now: datetime) -> Reply:
        return self._patron(request, now, _patron_status_response)

    def _patron_information(self, request: Request, now: datetime) -> Reply:
        return self._patron(request, now, _patron_information_response)

    def _patron(self, request: Request, now: datetime, respond: _Respond) -> Reply:
        verdict = self._verdict(request, now)
        if verdict is Verdict.CLOSE:
            return _CLOSE
        return Reply(_frame(respond(request, verdict is Verdict.VALID, now), request))

    def _verdict(self, request: Request, now: datetime) -> Verdict:
        """The door's verdict, asked only for a patron and a password, and only with room in the window."""
        patron = request.fields.get("AA", "")
        password = request.fields.get("AD", "")
        if not patron or not password:
            return Verdict.NOT_VALID
        return self._validated(patron, password, now)

    def _validated(self, patron: str, password: str, now: datetime) -> Verdict:
        """Spend the caller's window, then ask the door. With no login it closes."""
        caller = self.caller
        if caller is None or not _spend_the_window(caller.id):
            return Verdict.CLOSE
        return self.door.validate(caller, patron, password, now)

    def _end_session(self, request: Request, now: datetime) -> Reply:
        return Reply(_frame(_end_session_response(request, now), request))

    def _resend(self, request: Request, now: datetime) -> Reply:
        """The last reply again. A login always stores one, and a 97 reaches here only after a login."""
        return Reply(self.last)


class _Command(NamedTuple):
    """A supported command: the widths of the fixed fields that follow it, in order, and its handler."""

    widths: tuple[int, ...]
    handler: Callable[[Session, Request, datetime], Reply]


#: The subset, once: what `parse` reads, what `answer` runs and what `BX` offers all come from here.
_COMMANDS: Final[dict[str, _Command]] = {
    "93": _Command((1, 1), Session._login),
    "99": _Command((1, 3, 4), Session._status),
    "23": _Command((3, 18), Session._patron_status),
    "63": _Command((3, 18, 10), Session._patron_information),
    "35": _Command((18,), Session._end_session),
    "97": _Command((), Session._resend),
}

#: The supported messages in the `BX` field of an ACS status. Every circulation message is `N`.
SUPPORTED_MESSAGES: Final = "".join(_yes_no(code in _COMMANDS) for code in _BX_ORDER)
