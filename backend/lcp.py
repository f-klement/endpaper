"""The client for a library's own Readium LCP servers, behind a seam, and its settings.

**Experimental: verified against the test profile only.** Endpaper encrypts nothing
and signs nothing. It asks the library's License Server for a licence and reads the
Status Server for what became of one; it works with a Readium LCP server, v1
(`lcpserver` beside `lsdserver`) or v2 (one server answering both). The library runs
the servers, holds the production certificate and encrypts its own files.

**The client is behind `Transport`**, the way `z3950.py` keeps YAZ behind `Client`.
`HttpTransport` is the only one that opens a connection, so the suite replays
recorded exchanges through a transport of its own and never reaches a network.

**`servers` answers None outside library mode or while a setting is missing**, and
every LCP route reaches the client through it, so a household or an unconfigured
library meets no LCP surface but the settings themselves.

**The two versions differ in paths and in the shape of a licence request**, and in
nothing this client reads back: a licence and a status document are the
specification's, whichever server signed or wrote them.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Final, Protocol, assert_never
from urllib.parse import quote

import httpx
from sqlalchemy.orm import Session

import credentials
import fetch
import settings_store
from enums import LcpServerVersion, SettingKey

#: The most bytes read of one answer. A licence is a few kilobytes and a status
#: document less, so a megabyte is a server answering something else.
MAX_REPLY_BYTES: Final = 1_048_576

#: The media type of a licence, LCP 1.0 section 2.
LICENCE_MEDIA_TYPE: Final = "application/vnd.readium.lcp.license.v1.0+json"

#: What a PDF the library's `lcpencrypt` protected is, after Readium LCP for
#: PDF. A protected EPUB stays `application/epub+zip`.
PROTECTED_PDF_MEDIA_TYPE: Final = "application/pdf+lcp"


class LcpError(Exception):
    """Something a library's LCP server did that the caller cannot go on from."""


class Unreachable(LcpError):
    """No answer: refused at the address, timed out, too large, or a server error."""


class Unanswered(Unreachable):
    """No reply at all: refused at the address, or timed out.

    Apart from a server error or a reply the client refuses, which come back at
    once, because a caller asking many questions in a row stops at this one
    rather than wait it out again.
    """


#: What `HttpTransport` reads as no reply: a wait run out, or a host not reached.
_NO_REPLY: Final = (httpx.TimeoutException, fetch.DeadlineExceeded, httpx.NetworkError, fetch.AddressRefused)


class Refused(LcpError):
    """The server turned down the credentials (401 or 403)."""


class Unexpected(LcpError):
    """An answer this client cannot read: a status it does not expect, or a body that is not the shape."""


class UnknownLicence(LcpError):
    """The Status Server holds no licence by that id."""


class UnknownContent(LcpError):
    """The License Server holds no content by that id."""


class LicenceState(StrEnum):
    """A licence's status, as the License Status Document 1.0 names them."""

    READY = "ready"
    ACTIVE = "active"
    REVOKED = "revoked"
    RETURNED = "returned"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


@dataclass(frozen=True, slots=True)
class Servers:
    """A library's LCP servers, every field present. Built by `servers` alone."""

    version: LcpServerVersion
    license_url: str
    #: The v1 Status Server's address; for v2, the License Server's own.
    status_url: str
    username: str
    password: str = field(repr=False)
    provider: str


def servers(db: Session) -> Servers | None:
    """The servers in force, or None outside library mode or while any setting is empty.

    **A password the key cannot open reads as empty**, so LCP is unconfigured
    rather than every LCP route a 500 after a restore onto another machine; the
    card says to enter it again.
    """
    if not settings_store.library_mode(db):
        return None
    # Each key named at its read, so the pinning walk in `tests/test_settings_store.py`
    # can see which one is read and through which reader.
    version = settings_store.in_force(db, SettingKey.LCP_SERVER_VERSION)
    license_url = settings_store.in_force(db, SettingKey.LCP_LICENSE_SERVER_URL).strip()
    status = settings_store.in_force(db, SettingKey.LCP_STATUS_SERVER_URL).strip()
    username = settings_store.in_force(db, SettingKey.LCP_USERNAME).strip()
    password = settings_store.in_force_if_readable(db, SettingKey.LCP_CREDENTIAL).strip()
    provider = settings_store.in_force(db, SettingKey.LCP_PROVIDER_URI).strip()
    # The status address is v1's alone; the rest either version needs.
    if version not in LcpServerVersion or not all((license_url, username, password, provider)):
        return None
    which = LcpServerVersion(version)
    if which is LcpServerVersion.V1 and not status:
        return None
    return Servers(
        version=which,
        license_url=license_url,
        status_url=status if which is LcpServerVersion.V1 else license_url,
        username=username,
        password=password,
        provider=provider,
    )


def configured_client(db: Session) -> Client | None:
    """A client of the servers in force, or None where `servers` answers None."""
    found = servers(db)
    return None if found is None else Client(found)


# ── The seam ──────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class Request:
    """One request to an LCP server, before any credential is put on it.

    `authenticated` says the route is private; the transport holds the
    credentials, so a replayed exchange never needs them.
    """

    method: str
    url: str
    query: Mapping[str, str] = field(default_factory=dict)
    body: Mapping[str, Any] | None = None
    authenticated: bool = True


@dataclass(frozen=True, slots=True)
class Reply:
    """An answer, its body read and bounded."""

    status: int
    body: bytes

    def json(self) -> Any:
        """The body as JSON, parsed by `fetch.Fetched.json`; `ValueError` for anything else.

        **Through the one door that parses a response body**, so a body nested
        past the stack is a `ValueError` here rather than a `RecursionError`
        escaping as a 500.
        """
        return fetch.Fetched(self.status, self.body).json()


class Transport(Protocol):
    """What carries a `Request` to a server and brings its `Reply` back."""

    async def send(self, request: Request) -> Reply: ...


@dataclass(frozen=True, slots=True)
class HttpTransport:
    """The transport that opens connections: `fetch.send` on a pinned client.

    **`fetch.HOUSEHOLD_ADDRESSES`**, as the harvester and OPDS use: a library's LCP
    server is usually on its own network, so a private address is admitted, and
    link local, where a cloud metadata endpoint sits, is not. `fetch.send`
    follows no redirect, since a licence request carries the credentials, and
    caps the answer at `MAX_REPLY_BYTES`. Basic auth goes on a private route
    alone, as a `credentials.Credential` bound to the origin asked.
    """

    username: str
    password: str = field(repr=False)
    resolver: fetch.Resolver = fetch.system_resolver

    async def send(self, request: Request) -> Reply:
        login = (
            credentials.Credential(credentials.origin_of(request.url), self.username, self.password)
            if request.authenticated
            else None
        )
        try:
            async with fetch.pinned_client(fetch.HOUSEHOLD_ADDRESSES, resolver=self.resolver) as client:
                answer = await fetch.send(
                    client,
                    request.method,
                    request.url,
                    params=dict(request.query),
                    body=request.body,
                    credential=login,
                    limit=MAX_REPLY_BYTES,
                )
        except _NO_REPLY as failure:
            raise Unanswered(f"{type(failure).__name__} from {_shown(request.url)}") from None
        except httpx.HTTPError as failure:
            # Every other refusal of `fetch.py`'s is an `httpx.HTTPError`, the cap
            # and an unrequested encoding among them. Those came back at once, so
            # one licence's oversized status must not stop every pass at itself.
            raise Unreachable(f"{type(failure).__name__} from {_shown(request.url)}") from None
        return Reply(answer.status_code, answer.content)


def _shown(url: str) -> str:
    """A URL as an error message may carry it: no query, at most 200 characters."""
    return url.split("?", 1)[0][:200]


# ── The client ────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class Content:
    """An encrypted publication the License Server holds, by its id alone.

    Both servers answer the content key beside it. Endpaper never keeps one.
    """

    id: str


@dataclass(frozen=True, slots=True)
class Licence:
    """A signed licence: its id, and the document exactly as the server sent it."""

    id: str
    document: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class Status:
    """What a Status Document says about one licence."""

    id: str
    state: LicenceState


@dataclass(frozen=True, slots=True)
class LicenceRequest:
    """What Endpaper asks a licence for: never a name, an address or a passphrase.

    `member` is an opaque id, and `passphrase_hash` the hex SHA 256 of the
    member's passphrase, the basic profile's user key; the passphrase itself
    never reaches Endpaper.
    """

    content_id: str
    member: str
    passphrase_hash: str
    hint: str
    #: Zone aware; a naive one is refused, since it names no instant.
    end: datetime


class Client:
    """The calls Endpaper makes of a library's LCP servers, over one `Transport`."""

    def __init__(self, servers: Servers, transport: Transport | None = None) -> None:
        self.servers = servers
        self.transport = transport or HttpTransport(servers.username, servers.password)

    async def probe(self) -> None:
        """Ask each server a private question, so an address and a password are both proved.

        Raises `Refused` for credentials turned down, and `Unreachable` or
        `Unexpected` otherwise; returns once every server answered.
        """
        for request in self._probes():
            reply = await self._sent(request)
            if not 200 <= reply.status < 300:
                raise Unexpected(f"{reply.status} from {_shown(request.url)}")

    async def content(self, content_id: str) -> Content | None:
        """The content by `content_id`, or None where the License Server holds none."""
        reply = await self._sent(self._content(content_id))
        if reply.status == 404:
            return None
        return Content(_string(_object(reply, 200), self._content_id_field()))

    async def issue(self, wanted: LicenceRequest) -> Licence:
        """A licence for `wanted`, signed by the License Server. `UnknownContent` for an unknown id."""
        reply = await self._sent(self._issue(wanted))
        if self._names_unknown_content(reply):
            raise UnknownContent(wanted.content_id)
        return Licence(_string(_object(reply, 201), "id"), reply.body)

    async def status(self, licence_id: str) -> Status:
        """The licence's Status Document. `UnknownLicence` where it holds none."""
        reply = await self._sent(Request("GET", self._status_url(licence_id), authenticated=False))
        if reply.status == 404:
            raise UnknownLicence(licence_id)
        document = _object(reply, 200)
        state = _string(document, "status")
        if state not in LicenceState:
            raise Unexpected(f"a status of {state[:40]!r}")
        return Status(_string(document, "id"), LicenceState(state))

    async def revoke(self, licence_id: str) -> None:
        """Revoke a licence. `UnknownLicence` where the server holds none."""
        reply = await self._sent(self._revoke(licence_id))
        if reply.status == 404:
            raise UnknownLicence(licence_id)
        if not 200 <= reply.status < 300:
            raise Unexpected(f"{reply.status} revoking a licence")

    async def _sent(self, request: Request) -> Reply:
        """The reply, with refused credentials and a server error raised rather than answered."""
        reply = await self.transport.send(request)
        if reply.status in (401, 403) and request.authenticated:
            raise Refused(f"{reply.status} from {_shown(request.url)}")
        if reply.status >= 500:
            raise Unreachable(f"{reply.status} from {_shown(request.url)}")
        return reply

    # Each version's spelling of a request. `match` with `assert_never`, so a
    # third version is a type error at every one until it is spelled.

    def _probes(self) -> tuple[Request, ...]:
        match self.servers.version:
            case LcpServerVersion.V1:
                return (
                    Request("GET", self._license("/licensecount")),
                    Request("GET", f"{self.servers.status_url}/licensecount"),
                )
            case LcpServerVersion.V2:
                return (Request("GET", self._license("/publications/"), {"page": "1", "per_page": "1"}),)
        assert_never(self.servers.version)

    def _content(self, content_id: str) -> Request:
        match self.servers.version:
            case LcpServerVersion.V1:
                return Request("GET", self._license(f"/contents/{_segment(content_id)}/info"))
            case LcpServerVersion.V2:
                return Request("GET", self._license(f"/publications/{_segment(content_id)}"))
        assert_never(self.servers.version)

    def _names_unknown_content(self, reply: Reply) -> bool:
        """Whether a licence request was refused for its content id.

        v2 answers 400 with this detail for an id it holds no publication by,
        recorded against a well formed v4 UUID, where v1 answers 404.
        """
        match self.servers.version:
            case LcpServerVersion.V1:
                return reply.status == 404
            case LcpServerVersion.V2:
                return reply.status == 400 and _detail(reply) == "invalid publication ID"
        assert_never(self.servers.version)

    def _content_id_field(self) -> str:
        match self.servers.version:
            case LcpServerVersion.V1:
                return "id"
            case LcpServerVersion.V2:
                return "uuid"
        assert_never(self.servers.version)

    def _issue(self, wanted: LicenceRequest) -> Request:
        if wanted.end.tzinfo is None:
            # A naive time is no instant: sent as UTC it would end the licence
            # hours early or late wherever the caller meant local time.
            raise ValueError("A licence end needs a time zone.")
        end = wanted.end.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        match self.servers.version:
            case LcpServerVersion.V1:
                body: dict[str, Any] = {
                    "provider": self.servers.provider,
                    "user": {"id": wanted.member},
                    "encryption": {
                        "user_key": {"text_hint": wanted.hint, "hex_value": wanted.passphrase_hash}
                    },
                    "rights": {"end": end},
                }
                return Request(
                    "POST", self._license(f"/contents/{_segment(wanted.content_id)}/license"), body=body
                )
            case LcpServerVersion.V2:
                body = {
                    "publication_id": wanted.content_id,
                    "user_id": wanted.member,
                    "text_hint": wanted.hint,
                    "pass_hash": wanted.passphrase_hash,
                    "end": end,
                }
                return Request("POST", self._license("/licenses/"), body=body)
        assert_never(self.servers.version)

    def _status_url(self, licence_id: str) -> str:
        match self.servers.version:
            case LcpServerVersion.V1:
                return f"{self.servers.status_url}/licenses/{_segment(licence_id)}/status"
            case LcpServerVersion.V2:
                return f"{self.servers.status_url}/status/{_segment(licence_id)}"
        assert_never(self.servers.version)

    def _revoke(self, licence_id: str) -> Request:
        match self.servers.version:
            case LcpServerVersion.V1:
                return Request("PATCH", self._status_url(licence_id), body={"status": "revoked"})
            case LcpServerVersion.V2:
                return Request("PUT", self._license(f"/revoke/{_segment(licence_id)}"))
        assert_never(self.servers.version)

    def _license(self, path: str) -> str:
        return f"{self.servers.license_url}{path}"


def _segment(value: str) -> str:
    """An id as one path segment: a `/` in it cannot reach another route.

    **An empty id, `.` and `..` are refused**, since `quote` leaves them as they
    are and httpx removes dot segments, so `..` would ask an authenticated
    question of the route above.
    """
    if value in {"", ".", ".."}:
        raise Unexpected(f"{value!r} is not an id")
    return quote(value, safe="")


def _object(reply: Reply, expected: int) -> dict[str, Any]:
    """The reply's JSON object, where its status is `expected`; `Unexpected` otherwise."""
    if reply.status != expected:
        raise Unexpected(f"{reply.status} where {expected} was expected")
    try:
        document = reply.json()
    except ValueError:
        raise Unexpected("a body that is not JSON") from None
    if not isinstance(document, dict):
        raise Unexpected("a JSON body that is not an object")
    return document


def _detail(reply: Reply) -> str:
    """A problem document's `detail`, or "" where the body is not one."""
    try:
        document = reply.json()
    except ValueError:
        return ""
    detail = document.get("detail") if isinstance(document, dict) else None
    return detail if isinstance(detail, str) else ""


def _string(document: Mapping[str, Any], key: str) -> str:
    """`document[key]` as a non empty string; `Unexpected` otherwise."""
    value = document.get(key)
    if not isinstance(value, str) or not value:
        raise Unexpected(f"no {key!r} in the answer")
    return value
