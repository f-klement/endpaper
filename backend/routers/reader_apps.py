"""The OPDS 2.0 feed for a member's reader apps: their loans, the files they may
borrow, a borrow, a download, and an LCP licence. `reader_feed.py` holds what
each document says and who is asking.

**At `reader_feed.FEED_PREFIX` and not `/api/`**, because the address is what a
member types into the app, and with no session: an app signs in with HTTP
Basic on every request. **A deployment behind a sign in proxy must let exactly
this prefix through unauthenticated**, as it does `/kosync/`, since an app
cannot complete a sign in page. Nothing here reads a proxy header, so the
exemption grants a caller nothing but the feed.

**Library mode only**: a household is 404 everywhere here, before any
credential is read, as `routers/digital_loans.py` is. A refused sign in is 401
with the Authentication for OPDS document as its body, which is how an app
learns to ask for a username and password.

A borrow, a download and a licence answer what the app's own routes answer,
status and body (`routers/digital_loans.py`, `routers/lcp.py`), so a reader
app learns no more from a refusal than the member's browser does.

Not in the OpenAPI schema, for the reason `routers/sru.py` gives: it is a
document another program fetches, not an operation this application's client
calls.
"""

import logging
from datetime import UTC, datetime
from typing import Annotated, Any, Final

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.orm import Session

import digital_loans
import lcp
import lcp_licences
import logs
import reader_feed
import settings_store
import tallies
from accounts import device_member
from dependencies import DbSession, RowId
from errors import a_lost_race_answers_409
from models import Book, DigitalLoan, User
from ratelimit import client_address
from routers.digital_loans import borrow_refused, download_refused, serve
from routers.lcp import LicenceResponse, serve_licence
from shelf import Shelf

logger = logging.getLogger("endpaper.reader_feed")

#: The highest page the lendable feed is asked for: past it the offset is a
#: scan of the whole shelf for an empty page.
_PAGE_MAX: Final = 10_000


class SignIn(Exception):
    """A reader app that has not signed in: answered by `refused_sign_in`."""

    def __init__(self, document: dict[str, Any]) -> None:
        super().__init__("sign in")
        self.document = document


async def refused_sign_in(request: Request, exc: Exception) -> JSONResponse:
    """401 with the Authentication for OPDS document, and the Basic challenge."""
    document = exc.document if isinstance(exc, SignIn) else {}
    return JSONResponse(
        document,
        status_code=status.HTTP_401_UNAUTHORIZED,
        media_type=reader_feed.AUTHENTICATION_TYPE,
        headers={"WWW-Authenticate": 'Basic realm="Endpaper", charset="UTF-8"'},
    )


def _not_found() -> HTTPException:
    """The one 404 here, for every reason: a household, a Book the member cannot
    see, a loan not theirs, a path the feed does not have. Built here alone, so
    `tests/test_refusals.py` exempts it once: no route here is in the schema."""
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


def _library_mode_only(db: DbSession) -> None:
    """404 in a household, never 403: a household lends no file."""
    if not settings_store.library_mode(db):
        raise _not_found()


def _signed_in(request: Request, db: DbSession) -> User:
    """The member an app's Basic header names, or 401.

    **A refused credential is logged once, at warning**, with the client's
    address and never the credential, so the log pipeline sees a run of
    guesses; nothing limits them, because the sync password is too long to
    guess. A request that sent none is not logged: every app's first fetch is
    one, and the 401 is how it learns to ask.
    """
    authorization = request.headers.get("authorization")
    member = device_member(db, *reader_feed.credentials(authorization))
    if member is None:
        if authorization is not None:
            logger.warning(
                "The reader feed refused a sign in from %s",
                client_address(request),
                extra=logs.event("device_sign_in.refused", door="reader_feed", peer=client_address(request)),
            )
        raise SignIn(reader_feed.authentication_document(db))
    logs.bind_member(member.id)
    return member


def _from_another_site(request: Request) -> bool:
    """Whether a browser says another site sent this request.

    `Sec-Fetch-Site` is set by the browser and no page can write it; a reader
    app sends none. Only `same-origin` and `none` (the member's own typing) pass.
    """
    return request.headers.get("sec-fetch-site", "none") not in ("none", "same-origin")


router = APIRouter(
    prefix=reader_feed.FEED_PREFIX,
    include_in_schema=False,
    dependencies=[Depends(_library_mode_only)],
)

Reader = Annotated[User, Depends(_signed_in)]


def _now() -> datetime:
    """Naive UTC, the frame the loan's columns hold; read once per request."""
    return datetime.now(UTC).replace(tzinfo=None)


def _document(body: dict[str, Any], media_type: str = reader_feed.FEED_TYPE, code: int = 200) -> JSONResponse:
    # `private, no-store`: every document is one member's, and a download link
    # in it is theirs alone.
    return JSONResponse(
        body, status_code=code, media_type=media_type, headers={"Cache-Control": "private, no-store"}
    )


def _counted(db: Session, body: dict[str, Any], document: tallies.FeedDocument) -> JSONResponse:
    """`body` as its document, the fetch counted for the reader app figures (design DIG6).

    Built before it is counted, since `tallies.counted` commits. Only a signed
    in fetch counts: an app's first, unsigned fetch is how it learns to sign in.
    """
    dims = tallies.Dims(detail=document.value)
    tallies.counted(db, lambda: tallies.count(db, tallies.Measure.FEED_REQUEST, _now(), dims))
    return _document(body)


@router.get("/auth")
def reader_feed_authentication(db: DbSession) -> JSONResponse:
    """The Authentication for OPDS document, which an app reads before signing in."""
    return JSONResponse(reader_feed.authentication_document(db), media_type=reader_feed.AUTHENTICATION_TYPE)


@router.get("")
@router.get("/")
def reader_feed_start(db: DbSession, member: Reader) -> JSONResponse:
    """The feed's start: the member's loans, and the files they may borrow."""
    return _counted(db, reader_feed.navigation(db), tallies.FeedDocument.START)


@router.get("/loans")
def reader_feed_loans(db: DbSession, member: Reader) -> JSONResponse:
    """The member's active loans, each with its download link."""
    return _counted(db, reader_feed.loans(db, member, _now()), tallies.FeedDocument.LOANS)


@router.get("/lendable")
def reader_feed_lendable(
    db: DbSession, member: Reader, page: Annotated[int, Query(ge=1, le=_PAGE_MAX)] = 1
) -> JSONResponse:
    """One page of the files the member may borrow, each with its availability."""
    return _counted(db, reader_feed.lendable(db, member, page, _now()), tallies.FeedDocument.LENDABLE)


@router.api_route("/books/{book_id}/borrow", methods=["GET", "POST"])
def reader_feed_borrow(book_id: RowId, request: Request, db: DbSession, member: Reader) -> JSONResponse:
    """Borrow this Book's file: 201 with its publication and download link.

    **404** for a Book the member cannot see, and for a request a browser says
    another site sent; **409** as the app's own borrow answers it. No mail is
    sent: the answer carries the link to the app that asked.

    **A GET borrows too, because that is how a reader app follows the link**:
    Thorium fetches a borrow link typed as a publication with GET and reads the
    publication it answers. A GET that writes is what any page could trigger
    with an image, so `_from_another_site` refuses what a browser marks cross
    site, by either method; docs/security.md has what is left.
    """
    if _from_another_site(request):
        raise _not_found()
    book = Shelf.seen_by(db, member.id).where(Book.id == book_id).first()
    if book is None:
        raise _not_found()
    now = _now()
    try:
        with a_lost_race_answers_409(db, "This book changed while it was borrowed. Try again."):
            loan = digital_loans.borrow(db, book, member, now)
            db.commit()
    except digital_loans.Refused as refused:
        raise borrow_refused(refused.reason) from None
    lent = digital_loans.held_by(db, member.id).filter(DigitalLoan.id == loan.id).one()
    return _document(
        reader_feed.borrowed(db, member, lent, now), reader_feed.PUBLICATION_TYPE, status.HTTP_201_CREATED
    )


@router.get("/download/{token}")
def reader_feed_download(token: str, db: DbSession, member: Reader) -> StreamingResponse:
    """The loan's file, marked and counted, as the app's own download serves it.

    **The borrower's credentials only**: another member's link is 404.
    """
    loan_id = digital_loans.loan_id_in(token)
    mine = digital_loans.held_by(db, member.id)
    loan = None if loan_id is None else mine.filter(DigitalLoan.id == loan_id).first()
    if loan is None:
        raise _not_found()
    try:
        delivery = digital_loans.deliver(db, loan, token, _now())
    except digital_loans.NotDelivered as refused:
        raise download_refused(refused.reason) from None
    db.commit()
    return serve(delivery)


def reader_feed_lcp_client(db: DbSession, member: Reader) -> lcp.Client:
    """The client the licence route asks through, or 404 while LCP is unconfigured.

    After the sign in, so an app that has not signed in is asked to rather
    than told whether the library runs LCP. The seam a test replaces with a
    recorded transport.
    """
    client = lcp.configured_client(db)
    if client is None:
        raise _not_found()
    return client


@router.get("/loans/{loan_id}/licence")
async def reader_feed_licence(
    loan_id: RowId,
    db: DbSession,
    member: Reader,
    client: Annotated[lcp.Client, Depends(reader_feed_lcp_client)],
) -> LicenceResponse:
    """The loan's Readium LCP licence, as the app's own licence route serves it.

    Experimental: verified against the test profile only. **The borrower's
    credentials only**: another member's loan, and a loan whose file has no
    LCP link, is 404; every other refusal is the app's own route's.
    """
    loan = digital_loans.held_by(db, member.id).filter(DigitalLoan.id == loan_id).first()
    if loan is None or lcp_licences.content_of(loan) is None:
        raise _not_found()
    return await serve_licence(db, client, loan, _now())


@router.api_route("/{rest:path}", methods=["GET", "POST"])
def reader_feed_not_found(rest: str) -> None:
    """404 for any other path here, so an app is never answered with the app's page."""
    raise _not_found()
