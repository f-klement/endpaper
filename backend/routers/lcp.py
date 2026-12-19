"""The library's Readium LCP servers: their settings, a test of them, and the
link from a lendable file to the content its encryption is held by.

**Experimental: verified against the test profile only.** `lcp.py` holds the
client and `digital_copies.py` the rule for a link; this is the admin's editor,
and the address `lcpencrypt -notify` posts to.

**Library mode only, on the router**, so a route added here later cannot
forget it: a household is answered 404, as a route that is not there.

**Every route but the settings takes `Configured`**, which answers 404 while
`lcp.servers` answers None. So no LCP route is reachable until an admin has
entered every setting, and `tests/routers/test_lcp.py` walks the route table to
hold each later route to it.
"""

import base64
import logging
import secrets
from datetime import UTC, datetime
from typing import Annotated, Any, Final

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from sqlalchemy.orm import Session

import credentials
import digital_copies
import digital_loans
import downloads
import fetch
import lcp
import lcp_licences
import logs
import patron_access
import settings_store
from auth import SettingsAdmin, require_admin, verify_password
from dependencies import BookForAdmin, CurrentUser, DbSession, RowId
from digital_copies import Refusal
from enums import LcpServerVersion, SettingKey
from models import Book, DigitalLoan, User
from ratelimit import login_key, login_limiter
from refusals import refuses
from schemas.lcp import (
    LcpContentIn,
    LcpLinkOut,
    LcpNotificationIn,
    LcpPassphraseIn,
    LcpPassphraseOut,
    LcpProbeOut,
    LcpSettingsIn,
    LcpSettingsOut,
)
from shelf import Shelf

logger = logging.getLogger("endpaper.lcp")


@refuses(status.HTTP_404_NOT_FOUND)
def _library_mode_only(db: DbSession) -> None:
    """404 in a household, never 403, so a household is not told LCP exists."""
    if not settings_store.library_mode(db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


@refuses(status.HTTP_404_NOT_FOUND)
def _configured(db: DbSession) -> lcp.Servers:
    """The servers in force, or 404 while LCP is not configured."""
    servers = lcp.servers(db)
    if servers is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return servers


router = APIRouter(prefix="/api/lcp", tags=["lcp"], dependencies=[Depends(_library_mode_only)])

Admin = Annotated[User, Depends(require_admin)]
Configured = Annotated[lcp.Servers, Depends(_configured)]


def _password_unreadable(db: DbSession) -> bool:
    return SettingKey.LCP_CREDENTIAL.value in settings_store.unreadable_secrets(db)


def _password_stored(db: DbSession) -> bool:
    """Whether a password is stored, never the value: one the key cannot open still is."""
    readable = settings_store.in_force_if_readable(db, SettingKey.LCP_CREDENTIAL)
    return bool(readable) or _password_unreadable(db)


def _settings(db: DbSession) -> LcpSettingsOut:
    version = settings_store.get_raw(db, SettingKey.LCP_SERVER_VERSION)
    return LcpSettingsOut(
        version=LcpServerVersion(version) if version in LcpServerVersion else None,
        license_server_url=settings_store.get_raw(db, SettingKey.LCP_LICENSE_SERVER_URL),
        status_server_url=settings_store.get_raw(db, SettingKey.LCP_STATUS_SERVER_URL),
        username=settings_store.get_raw(db, SettingKey.LCP_USERNAME),
        has_password=_password_stored(db),
        password_unreadable=_password_unreadable(db),
        provider_uri=settings_store.get_raw(db, SettingKey.LCP_PROVIDER_URI),
        configured=lcp.servers(db) is not None,
    )


def _refused(field: str, message: str) -> RequestValidationError:
    """A 422 shaped as FastAPI's own body validation, which is what the schema declares.

    `input` is None: a refused address may carry a password in its user name.
    """
    entry = {"type": "value_error", "loc": ("body", field), "msg": f"Value error, {message}", "input": None}
    return RequestValidationError([entry])


def _refuse_a_password_kept_for_another_address(payload: LcpSettingsIn, db: DbSession) -> None:
    """422 for an address changed while the stored password is kept.

    **A password is sent only to the addresses it was entered with.** Without
    this, an admin who changes only an address and presses Test sends the
    stored login to the new host. The admin enters it again, or removes it.
    """
    if payload.password is not None or not _password_stored(db):
        return
    # Each key named at its read, so the pinning walk in `tests/test_settings_store.py` can see it.
    for field, address, stored in (
        (
            "license_server_url",
            payload.license_server_url,
            settings_store.get_raw(db, SettingKey.LCP_LICENSE_SERVER_URL),
        ),
        (
            "status_server_url",
            payload.status_server_url,
            settings_store.get_raw(db, SettingKey.LCP_STATUS_SERVER_URL),
        ),
    ):
        if address and address != stored:
            raise _refused(
                field,
                "Enter the password again: a server address changed, and the stored "
                "password is sent only to the addresses it was entered with.",
            )


def _refuse_an_untyped_address(payload: LcpSettingsIn) -> None:
    """422 for a server address `fetch.typed_address` refuses.

    **Here and not in the schema**, which sits below `fetch.py`. Without it an
    address carrying `user@` would send the password to another host.
    """
    for field, address in (
        ("license_server_url", payload.license_server_url),
        ("status_server_url", payload.status_server_url),
    ):
        if address and fetch.typed_address(address) is not None:
            raise _refused(field, "Enter an http or https address with no user name, query or fragment.")


@router.get("/settings", response_model=LcpSettingsOut)
def get_lcp_settings(db: DbSession, current_user: Admin) -> LcpSettingsOut:
    """The LCP settings, without the password. Experimental: verified against the test profile only."""
    return _settings(db)


@router.put("/settings", response_model=LcpSettingsOut)
def set_lcp_settings(payload: LcpSettingsIn, db: DbSession, current_user: SettingsAdmin) -> LcpSettingsOut:
    """Replace the LCP settings, the password only when sent, and answer them as stored.

    Experimental: verified against the test profile only. **422** for an
    address that is not http or https or carries a user name, a query or a
    fragment, a provider that is not an absolute URI, a Status Server
    address for a v2 server, and a changed address with the stored password
    kept. **409** for a password with no encryption key to
    seal it with, as every stored secret.
    """
    _refuse_an_untyped_address(payload)
    _refuse_a_password_kept_for_another_address(payload, db)
    # The password first, so a refusal to seal it leaves every row as it was.
    written = {} if payload.password is None else {SettingKey.LCP_CREDENTIAL: payload.password}
    written |= {
        SettingKey.LCP_SERVER_VERSION: payload.version.value if payload.version else "",
        SettingKey.LCP_LICENSE_SERVER_URL: payload.license_server_url,
        SettingKey.LCP_STATUS_SERVER_URL: payload.status_server_url,
        SettingKey.LCP_USERNAME: payload.username,
        SettingKey.LCP_PROVIDER_URI: payload.provider_uri,
    }
    try:
        for key, value in written.items():
            settings_store.set_value(db, key, value)
    except credentials.NoKeyConfigured as refusal:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(refusal)) from None
    return _settings(db)


@router.post("/test", response_model=LcpProbeOut)
async def test_lcp_servers(current_user: Admin, servers: Configured) -> LcpProbeOut:
    """Ask each configured server a private question, and say how it answered.

    Experimental: verified against the test profile only. Not rate limited:
    admin only, and the servers asked are the library's own.
    """
    try:
        await lcp.Client(servers).probe()
    except lcp.Refused:
        return LcpProbeOut(outcome="refused")
    except lcp.Unreachable:
        return LcpProbeOut(outcome="unreachable")
    except lcp.Unexpected:
        return LcpProbeOut(outcome="unexpected")
    return LcpProbeOut(outcome="answered")


# ── Linking a lendable file to its LCP content ────────────────────────────────


def lcp_client(servers: Configured) -> lcp.Client:
    """The client the linking routes ask through. The seam a test replaces with a recorded transport."""
    return lcp.Client(servers)


LcpClient = Annotated[lcp.Client, Depends(lcp_client)]

#: The prefix of the keys the notify route's failed credentials are counted
#: under. A NUL is in no username a sign in can name, so it shares
#: `login_limiter` with none.
_NOTIFY_KEY: Final = "\x00lcp-notify|"


@refuses(status.HTTP_401_UNAUTHORIZED)
def _notifier(request: Request, servers: Configured) -> None:
    """Nothing for `lcpencrypt` with the LCP credential; 401 for any other request.

    **`lcpencrypt` sends HTTP basic auth and nothing else**, taken from the
    user name and password in its `-notify` address, so the header is held to
    the credential Endpaper uses with the License Server: whoever runs the
    encryption holds it already. Compared in constant time on both halves.

    **Basic auth alone, never a session.** The body is read whatever its
    content type, so with a session arm a cross site post carrying a proxy's
    cookie would link a file as its admin; an admin links by hand with the
    `PUT`, which a declared body shields.

    **Counted by `login_limiter` under the sent user name and the address**, as
    a sign in is, so a stranger posting wrong credentials rations only their
    own key and not `lcpencrypt`'s.
    """
    sent = _basic_credential(request.headers.get("authorization", ""))
    if sent is None:
        raise _unauthorized()
    username, password = sent
    key = _NOTIFY_KEY + login_key(username, request)
    login_limiter.check(key)
    matched = secrets.compare_digest(username.encode(), servers.username.encode()) & secrets.compare_digest(
        password.encode(), servers.password.encode()
    )
    if not matched:
        raise _unauthorized()
    login_limiter.reset(key)


def _unauthorized() -> HTTPException:
    """The 401 that asks for the basic credential."""
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": 'Basic realm="lcp"'},
    )


def _basic_credential(header: str) -> tuple[str, str] | None:
    """The user name and password of a basic `Authorization` header, or None for another scheme.

    A malformed basic header answers an empty pair, which no configured
    credential matches, so it is counted as a wrong credential.
    """
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() != "basic":
        return None
    try:
        decoded = base64.b64decode(encoded.strip(), validate=True).decode()
    except ValueError:
        return ("", "")
    username, colon, password = decoded.partition(":")
    return (username, password) if colon else ("", "")


@refuses(status.HTTP_404_NOT_FOUND)
def _book_for_notifier(book_id: RowId, db: DbSession, _: Annotated[None, Depends(_notifier)]) -> Book:
    """The Book at `book_id` on the public shelf.

    **`lcpencrypt` is nobody**, so it reaches a public Book alone; a file on a
    private Book is linked by its admin, by hand.
    """
    book = Shelf.seen_by_the_public(db).where(Book.id == book_id).first()
    if book is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return book


#: The sentence beside each refusal's code; 409, as `routers/digital_copies.py` answers.
_REFUSED: Final[dict[Refusal, str]] = {
    Refusal.NO_RIGHTS_BASIS: "A file with no rights basis is not linked to LCP content.",
    Refusal.CONTENT_LINKED_ELSEWHERE: "That LCP content is linked to another file.",
}

#: What a License Server did, as the `detail.code` of a 502.
_FAILED: Final[dict[type[lcp.LcpError], str]] = {
    lcp.Refused: "lcp_credentials_refused",
    lcp.Unreachable: "lcp_unreachable",
}


async def _link(db: DbSession, client: lcp.Client, book: Book, content_id: str) -> LcpLinkOut:
    """Link `book`'s file to `content_id`, asked of the License Server first.

    **404** for a Book with no file; **409** with `no_rights_basis`,
    `unknown_lcp_content` or `lcp_content_linked_to_another_file`; **502**
    where the server refused the credentials, could not be reached or
    answered something else.
    """
    copy = book.digital_copy
    if copy is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This book has no file to lend")
    try:
        digital_copies.refuse_unlinkable(copy)
        await _known_content(client, content_id)
        digital_copies.link_lcp(db, copy, content_id)
    except digital_copies.Refused as refused:
        detail = {"message": _REFUSED[refused.reason], "code": refused.reason.value}
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail) from None
    db.commit()
    return LcpLinkOut(book_id=book.id, content_id=content_id)


async def _known_content(client: lcp.Client, content_id: str) -> None:
    """Nothing where the License Server holds `content_id`; the refusal otherwise."""
    try:
        content = await client.content(content_id)
    except lcp.LcpError as failure:
        code = _FAILED.get(type(failure), "lcp_unexpected")
        detail = {"message": f"The License Server: {failure}", "code": code}
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=detail) from None
    if content is None:
        detail = {"message": "The License Server holds no content by that id.", "code": "unknown_lcp_content"}
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


@router.put("/copies/{book_id}", response_model=LcpLinkOut)
async def link_lcp_content(
    client: LcpClient, payload: LcpContentIn, book: BookForAdmin, db: DbSession
) -> LcpLinkOut:
    """Link this Book's lendable file to the LCP content id an admin enters.

    Experimental: verified against the test profile only. The id is asked of
    the License Server before it is stored. **409** for a file with no rights
    basis, an id the server does not hold, or an id another file is linked
    to; **502** where the server cannot answer.
    """
    return await _link(db, client, book, payload.content_id)


@router.delete(
    "/copies/{book_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(_configured)]
)
@refuses(status.HTTP_404_NOT_FOUND)
def unlink_lcp_content(book: BookForAdmin, db: DbSession) -> Response:
    """Drop this Book's file's LCP link. **404** where it has no file or no link."""
    if book.digital_copy is None or not digital_copies.unlink_lcp(book.digital_copy):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This book's file has no LCP link")
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _notification(request: Request) -> LcpNotificationIn:
    """The posted CMS message, read as JSON whatever its content type says.

    **`lcpencrypt` sends no `Content-Type`**, and FastAPI hands a body with
    none to the model as bytes, so a declared body parameter refuses every
    real notification with 422 (`fixtures/lcp/notify.json` records the post).
    A body that is not the message is the 422 a declared body would give.
    """
    try:
        return LcpNotificationIn.model_validate_json(await request.body())
    except ValidationError as invalid:
        errors = [{**error, "loc": ("body", *error["loc"])} for error in invalid.errors(include_url=False)]
        raise RequestValidationError(errors) from None


#: The body `_notification` reads, described for the schema, which shows none
#: for a body no parameter declares.
_NOTIFICATION_BODY: Final = {
    "requestBody": {
        "required": True,
        "content": {"application/json": {"schema": LcpNotificationIn.model_json_schema()}},
    }
}


@router.post("/copies/{book_id}/notify", response_model=LcpLinkOut, openapi_extra=_NOTIFICATION_BODY)
async def take_lcp_notification(
    client: LcpClient,
    book: Annotated[Book, Depends(_book_for_notifier)],
    payload: Annotated[LcpNotificationIn, Depends(_notification)],
    db: DbSession,
) -> LcpLinkOut:
    """Take `lcpencrypt -notify` for this Book's file, and link it to the content id it names.

    Experimental: verified against the test profile only. The address given
    to `-notify` carries the LCP user name and password, which `lcpencrypt`
    sends as basic auth, and nothing else is taken. The body is the
    CMS message `lcpencrypt` posts, a JSON object whose `uuid` is the content
    id, read as JSON with or without a content type. **401** for any other
    credential, **422** for a body naming no content id, and the refusals of
    the admin's route. The credential is checked before the body is read.
    """
    return await _link(db, client, book, payload.uuid)


# ── A member's passphrase and a loan's licence ────────────────────────────────


@router.get("/passphrase", response_model=LcpPassphraseOut)
def get_lcp_passphrase(servers: Configured, current_user: CurrentUser) -> LcpPassphraseOut:
    """Whether the caller has set an LCP passphrase, and its hint. Never the passphrase."""
    return _passphrase(current_user)


@router.put("/passphrase", response_model=LcpPassphraseOut)
def set_lcp_passphrase(
    servers: Configured, payload: LcpPassphraseIn, current_user: CurrentUser, db: DbSession
) -> LcpPassphraseOut:
    """Set the passphrase the caller's LCP licences open with, and its hint.

    Experimental: verified against the test profile only. Only its digest is
    stored. A licence already issued keeps the passphrase it was issued
    under. **422** for a passphrase under eight characters, a common
    password, the user name or the account's own password, and for a hint
    that contains it.
    """
    _refuse_a_guessable_passphrase(payload.passphrase, current_user)
    lcp_licences.set_passphrase(db, current_user, payload.passphrase, payload.hint)
    db.commit()
    return _passphrase(current_user)


def _refuse_a_guessable_passphrase(passphrase: str, member: User) -> None:
    """422 for a passphrase a guesser tries first, or the one the account signs in with.

    **Anyone holding one of the member's licence files can test guesses
    offline** against its `key_check`, at SHA 256 speed, and the digest opens
    every licence the member holds. The card number rule is a patron's and
    has nothing to compare here.
    """
    if patron_access.password_refusal(passphrase, member.username, card_number="") is not None:
        raise _refused("passphrase", "Choose a passphrase that is not a common password or your user name.")
    if member.password_hash and verify_password(passphrase, member.password_hash):
        raise _refused("passphrase", "Choose a passphrase that is not your account password.")


def _passphrase(member: User) -> LcpPassphraseOut:
    return LcpPassphraseOut(
        has_passphrase=member.lcp_passphrase_digest is not None, hint=member.lcp_passphrase_hint
    )


class LicenceResponse(Response):
    """A licence body. A class of its own so the handler's annotation is a
    subclass of `Response`, which is what `tests/test_declared_media_types.py`
    selects a route that sends bytes by; exactly `Response` means no body at
    all, and the licence's declared content would then be refused."""

    media_type = lcp.LICENCE_MEDIA_TYPE


#: The 200 the licence route declares: the licence, saved as a `.lcpl` file.
_LICENCE: Final[dict[int | str, dict[str, Any]]] = {
    200: {"content": {LicenceResponse.media_type: {}}, "headers": downloads.DOWNLOAD_DISPOSITION}
}

#: The sentence a borrower reads beside each code of a licence the server did
#: not issue. **Fixed, never the failure's own text**: that names the License
#: Server's private address, which is the admin's to read, in the log.
_NOT_ISSUED: Final[dict[str, str]] = {
    "lcp_credentials_refused": "The library's License Server refused this application's credentials.",
    "lcp_unreachable": "The library's License Server could not be reached.",
    "lcp_unexpected": "The library's License Server answered something this application cannot read.",
}

#: The sentence beside each refused licence's code.
_NOT_SERVED: Final[dict[lcp_licences.Refusal, str]] = {
    lcp_licences.Refusal.LOAN_ENDED: "This loan has ended.",
    lcp_licences.Refusal.NO_PASSPHRASE: "Set an LCP passphrase first.",
}


def _now() -> datetime:
    """Naive UTC, the frame a loan's columns hold; read once per request."""
    return datetime.now(UTC).replace(tzinfo=None)


@router.get(
    "/loans/{loan_id}/licence", status_code=status.HTTP_200_OK, response_class=Response, responses=_LICENCE
)
@refuses(status.HTTP_404_NOT_FOUND)
async def get_lcp_licence(
    client: LcpClient, loan_id: RowId, db: DbSession, current_user: CurrentUser
) -> LicenceResponse:
    """The Readium LCP licence of the caller's own loan, as a `.lcpl` file.

    Experimental: verified against the test profile only. Issued by the
    library's License Server at the first fetch, for the loan's end and the
    caller's passphrase, and the same licence on every later fetch.
    **The borrower's own loan only**: another member's loan, an admin's
    included, is 404, as an unknown loan and a loan whose file has no LCP
    link are. **410** with `loan_ended`; **409** with `no_lcp_passphrase` or
    `unknown_lcp_content`; **502** where the server cannot answer.
    """
    loan = digital_loans.held_by(db, current_user.id).filter(DigitalLoan.id == loan_id).first()
    if loan is None or lcp_licences.content_of(loan) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Loan not found")
    return await serve_licence(db, client, loan, _now())


async def serve_licence(db: Session, client: lcp.Client, loan: DigitalLoan, now: datetime) -> LicenceResponse:
    """`loan`'s licence as a `.lcpl` file, or the refusal this route answers.

    The caller found `loan` among its borrower's own and checked that its file
    has an LCP link. The reader feed's licence route serves through this too,
    so an app and the browser are answered alike (`routers/reader_apps.py`).
    """
    try:
        document = await lcp_licences.licence(db, client, loan, now)
    except lcp_licences.Refused as refused:
        raise _licence_refused(refused.reason) from None
    except lcp.LcpError as failure:
        raise _issue_failed(failure, loan.id) from None
    headers = {**downloads.attachment(f"loan-{loan.mark}.lcpl"), "Cache-Control": "private, no-store"}
    return LicenceResponse(document.encode(), headers=headers)


def _licence_refused(reason: lcp_licences.Refusal) -> HTTPException:
    """The 410 an ended loan answers, the 409 a borrower with no passphrase does,
    and for a file whose LCP link an admin removed meanwhile, the very 404 the
    route answers a file never linked, so neither tells the two apart.

    Each status is written at its own `HTTPException`, never looked up, so the
    refusal walker (`tests/test_refusals.py`) reads it.
    """
    if reason is lcp_licences.Refusal.NO_CONTENT:
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Loan not found")
    detail = {"message": _NOT_SERVED[reason], "code": reason.value}
    if reason is lcp_licences.Refusal.LOAN_ENDED:
        return HTTPException(status_code=status.HTTP_410_GONE, detail=detail)
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


def _issue_failed(failure: lcp.LcpError, loan_id: int) -> HTTPException:
    """The 409 for content the server no longer holds, and the 502 for any other failure.

    The 502 is logged with the loan's id alone, for the admin, whose probe
    of the settings says what the server did.
    """
    if isinstance(failure, lcp.UnknownContent):
        detail = {"message": "The License Server holds no content by that id.", "code": "unknown_lcp_content"}
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)
    code = _FAILED.get(type(failure), "lcp_unexpected")
    logger.warning(
        "The License Server issued no licence",
        extra=logs.event("lcp_licence.not_issued", digital_loan_id=loan_id),
    )
    return HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY, detail={"message": _NOT_ISSUED[code], "code": code}
    )
