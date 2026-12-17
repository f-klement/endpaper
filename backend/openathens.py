"""Signing a library's patrons in to OpenAthens, by its API connector, behind a seam.

**Experimental: verified against OpenAthens' documentation only.** The library
connects Endpaper to its OpenAthens account as an API connector. OpenAthens
sends a patron without a session to the patron page `/patron/openathens` with
an opaque `returnData`; the page signs the patron in, and Endpaper posts a
session request for them and sends the browser where OpenAthens answers.

**What OpenAthens learns about a patron is a pseudonym and a category, and
nothing else** (owner, Q380). The pseudonym is a keyed digest of the patron's
id under a key Endpaper draws itself and sends nowhere, so it stays the same
across sessions and nobody holding OpenAthens' side can turn it back into the
patron. The category's name goes as the one attribute, so the library can give
categories different resources there.

**`connection_in_force` answers None outside library mode or while a setting is missing
or unreadable**, as `lcp.servers` does, so a household or an unconfigured
library sends nothing.

**The client is behind `Transport`**, so the suite replays the documented
exchanges and never reaches a network. `HttpTransport` is the only one that
opens a connection.
"""

import hashlib
import hmac
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Final, Protocol

import httpx
from sqlalchemy.orm import Session

import credentials
import fetch
import settings_store
from enums import SettingKey

#: The one shape of a Connection URI an admin may enter: OpenAthens' own host,
#: its session path, and one segment each for the domain and the organisation.
#: **Held to OpenAthens' host** so the API key can be sent to no host an admin
#: typed by mistake or was talked into typing.
CONNECTION_URI: Final = re.compile(
    r"https://login\.openathens\.net/api/v1/[A-Za-z0-9._-]+/organisation/[A-Za-z0-9._-]+/local-auth/session"
)

#: The body's media type, as OpenAthens names it.
REQUEST_MEDIA_TYPE: Final = "application/vnd.eduserv.iam.auth.localAccountSessionRequest+json"

#: The most bytes read of an answer, which is a URL and a date.
MAX_REPLY_BYTES: Final = 65_536

#: The pseudonym key's length in bytes, the digest's own.
PSEUDONYM_KEY_BYTES: Final = 32


class OpenAthensError(Exception):
    """Something OpenAthens did that a patron cannot be sent on from."""


class Refused(OpenAthensError):
    """OpenAthens turned the request down: a bad key, a suspended account, or a missing field."""


class Unreachable(OpenAthensError):
    """No answer, a server error, or an answer this client cannot read."""


@dataclass(frozen=True, slots=True)
class Connection:
    """A library's API connector, every field present. Built by `connection_in_force` alone."""

    uri: str
    connection_id: str
    api_key: str = field(repr=False)
    pseudonym_key: bytes = field(repr=False)


def connection_in_force(db: Session) -> Connection | None:
    """The connector in force, or None outside library mode or while any setting is empty.

    **A secret the key cannot open reads as empty**, so OpenAthens is
    unconfigured rather than the patron's route a 500 after a restore onto
    another machine.
    """
    if not settings_store.library_mode(db):
        return None
    # Each key named at its read, so the pinning walk in `tests/test_settings_store.py` can see it.
    uri = settings_store.in_force(db, SettingKey.OPENATHENS_CONNECTION_URI).strip()
    connection_id = settings_store.in_force(db, SettingKey.OPENATHENS_CONNECTION_ID).strip()
    api_key = settings_store.in_force_if_readable(db, SettingKey.OPENATHENS_API_KEY).strip()
    pseudonym_key = settings_store.in_force_if_readable(db, SettingKey.OPENATHENS_PSEUDONYM_KEY).strip()
    if not all((uri, connection_id, api_key, pseudonym_key)) or not CONNECTION_URI.fullmatch(uri):
        return None
    return Connection(uri, connection_id, api_key, bytes.fromhex(pseudonym_key))


def draw_pseudonym_key() -> str:
    """A new pseudonym key, as the hex the setting stores.

    **Random and drawn here, never derived** from the API key or anything else
    OpenAthens sees, which would let OpenAthens recompute every pseudonym.
    """
    return secrets.token_hex(PSEUDONYM_KEY_BYTES)


def pseudonym(key: bytes, patron_id: int) -> str:
    """The patron's identifier at OpenAthens: HMAC SHA 256 of the patron's id under `key`, in hex."""
    return hmac.new(key, str(patron_id).encode(), hashlib.sha256).hexdigest()


def session_request(
    found: Connection, *, patron_id: int, category: str | None, return_data: str
) -> dict[str, Any]:
    """The body of a session request for one patron, and nothing about them but Q380's two.

    The pseudonym is both the identifier and the display name OpenAthens shows
    in its account lists. A patron with no category is sent no attribute.
    """
    name = pseudonym(found.pseudonym_key, patron_id)
    return {
        "connectionID": found.connection_id,
        "uniqueUserIdentifier": name,
        "displayName": name,
        "returnData": return_data,
        "attributes": {} if category is None else {"category": category},
    }


# ── The seam ──────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class Reply:
    """An answer, its body read and bounded."""

    status: int
    body: bytes


class Transport(Protocol):
    """What carries a session request to OpenAthens and brings its `Reply` back."""

    async def post(self, url: str, body: Mapping[str, Any], api_key: str) -> Reply: ...


@dataclass(frozen=True, slots=True)
class _ApiKey:
    """The `OAApiKey` header, bound to the one origin the key belongs to, as `credentials.Credential` is."""

    origin: str
    key: str = field(repr=False)

    def header_for(self, url: str) -> dict[str, str]:
        reached = credentials.origin_of(url)
        return {"Authorization": f"OAApiKey {self.key}"} if reached and reached == self.origin else {}


@dataclass(frozen=True, slots=True)
class HttpTransport:
    """The transport that opens connections: `fetch.send` on a pinned client.

    **`fetch.PUBLIC_ADDRESSES`**: OpenAthens is on the internet, so no private
    or link local address is admitted. `fetch.send` follows no redirect, since
    the request carries the key.
    """

    resolver: fetch.Resolver = fetch.system_resolver

    async def post(self, url: str, body: Mapping[str, Any], api_key: str) -> Reply:
        try:
            async with fetch.pinned_client(fetch.PUBLIC_ADDRESSES, resolver=self.resolver) as client:
                answer = await fetch.send(
                    client,
                    "POST",
                    url,
                    body=dict(body),
                    credential=_ApiKey(credentials.origin_of(url), api_key),
                    limit=MAX_REPLY_BYTES,
                    media_type=REQUEST_MEDIA_TYPE,
                )
        except httpx.HTTPError as failure:
            # Every refusal of `fetch.py`'s is one, the deadline and a refused address among them.
            raise Unreachable(type(failure).__name__) from None
        return Reply(answer.status_code, answer.content)


# ── The client ────────────────────────────────────────────────────────────────


async def start_session(
    found: Connection, transport: Transport, *, patron_id: int, category: str | None, return_data: str
) -> str:
    """Ask OpenAthens for a session for the patron, and answer the address to send the browser to.

    **`Refused`** for a 400, 401 or 403, and **`Unreachable`** for anything
    else that is not a 200 or 201 carrying an https `sessionInitiatorUrl`. The
    address is held to https so the page that follows it cannot be handed a
    `javascript:` URL.
    """
    body = session_request(found, patron_id=patron_id, category=category, return_data=return_data)
    reply = await transport.post(found.uri, body, found.api_key)
    if reply.status in (400, 401, 403):
        raise Refused(f"OpenAthens answered {reply.status}")
    if reply.status not in (200, 201):
        raise Unreachable(f"OpenAthens answered {reply.status}")
    return _initiator(reply)


def _initiator(reply: Reply) -> str:
    """The `sessionInitiatorUrl` of a reply, or `Unreachable` for one without an https one."""
    try:
        document = fetch.Fetched(reply.status, reply.body).json()
    except ValueError:
        raise Unreachable("OpenAthens answered a body that is not JSON") from None
    address = document.get("sessionInitiatorUrl") if isinstance(document, dict) else None
    if not isinstance(address, str) or not _https(address):
        raise Unreachable("OpenAthens answered no https sessionInitiatorUrl")
    return address


def _https(address: str) -> bool:
    try:
        parsed = httpx.URL(address)
    except httpx.InvalidURL:
        return False
    return parsed.scheme == "https" and bool(parsed.host)
