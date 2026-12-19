"""Loans of the files library mode lends: borrowing, giving back early, the
borrower's own list, the staff's list, and the loan period.
`digital_loans.py` holds the rules.

**Library mode only, on the router**: a household is 404 everywhere here and
keeps its access requests. Any member may borrow a Book they can see; a member
reads and returns only their own loans, and an admin every loan on a Book the
admin may see, as the overdue list's staff reading has it. A loan's file
downloads through its signed link to its borrower alone; `digital_loans.py`
says what closes the link.
"""

import logging
from datetime import UTC, datetime
from typing import Annotated, Any, Final

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Query, Session

import digital_loans
import downloads
import lcp
import lcp_licences
import logs
import marking
import settings_store
from auth import SettingsAdmin, get_current_user, require_admin
from dependencies import BookForRead, CurrentUser, DbSession, Paging, RowId
from digital_loans import Refusal, Refused, Undelivered
from errors import a_lost_race_answers_409
from models import DigitalLoan, User
from refusals import refuses
from routers.auth import post_mail
from schemas.common import Page
from schemas.digital_loan import DigitalLoanOut, DigitalLoanRule

logger = logging.getLogger("endpaper.digital_loans")


@refuses(status.HTTP_404_NOT_FOUND)
def _library_mode_only(db: DbSession) -> None:
    """404 in a household, never 403: a household lends no file."""
    if not settings_store.library_mode(db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


router = APIRouter(
    prefix="/api/digital-loans",
    tags=["digital loans"],
    dependencies=[Depends(get_current_user), Depends(_library_mode_only)],
)

Admin = Annotated[User, Depends(require_admin)]

#: The sentence beside each refusal's code. **409, never 422**, as
#: `routers/digital_copies.py` gives its own.
_REFUSED: Final[dict[Refusal, str]] = {
    Refusal.NOT_LENDABLE: "This book has no file to lend.",
    Refusal.WITHDRAWN: "A withdrawn copy is not lent.",
    Refusal.LOST: "A lost copy is not lent.",
    Refusal.LICENSED: "A licensed ebook is not lent: it is read at the vendor's link.",
    Refusal.RESTRICTED: "This copy is on a restricted shelf and is not lent.",
    Refusal.READING_ROOM: "This copy is read in the reading room and its file is not lent.",
    Refusal.ALREADY_BORROWED: "You already have this file on loan.",
    Refusal.ALL_COPIES_OUT: "Every copy of this file is on loan. Try again when one comes back.",
    Refusal.CANNOT_BE_MARKED: "This file cannot be marked, so it is not lent.",
}

#: The sentence beside each refused download's code.
_UNDELIVERED: Final[dict[Undelivered, str]] = {
    Undelivered.LOAN_ENDED: "This loan has ended.",
    Undelivered.LINK_EXPIRED: "This download link has expired.",
    Undelivered.DOWNLOADS_USED: "This download link has been used up.",
    Undelivered.NO_FILE: "The library cannot reach this file just now.",
    Undelivered.CANNOT_BE_MARKED: "This file cannot be marked, so it is not sent.",
}

#: The refusals answered **410**, the link closed for good; the rest are
#: **409**, the file rather than the link being wrong. Each status is written
#: at its own raise, where `tests/test_refusals.py` can read it.
_LINK_CLOSED: Final = frozenset(
    {Undelivered.LOAN_ENDED, Undelivered.LINK_EXPIRED, Undelivered.DOWNLOADS_USED}
)


def _now() -> datetime:
    """Naive UTC, the frame the loan's columns hold; read once per request."""
    return datetime.now(UTC).replace(tzinfo=None)


def _out(loan: DigitalLoan, viewer: User, now: datetime) -> DigitalLoanOut:
    """The loan as `viewer` reads it: the download link for its borrower alone."""
    left = digital_loans.downloads_left(loan, now) if loan.borrower_user_id == viewer.id else 0
    path = f"{router.prefix}/download/{digital_loans.link_token(loan)}" if left else None
    return DigitalLoanOut(
        id=loan.id,
        book_id=loan.book_id,
        title=loan.book.title,
        borrower=loan.borrower.username,
        started_at=loan.started_at,
        ends_at=loan.ends_at,
        given_back_at=loan.given_back_at,
        status=digital_loans.status(loan, now),
        ends_soon=digital_loans.ends_soon(loan, now),
        download_path=path,
        downloads_left=left,
        link_ends_at=digital_loans.link_ends_at(loan),
    )


def _page(query: Query[DigitalLoan], viewer: User, paging: Paging, active_only: bool) -> Page[DigitalLoanOut]:
    now = _now()
    rows, total = digital_loans.page(
        query, now, active_only=active_only, offset=paging.offset, limit=paging.limit
    )
    return Page(
        items=[_out(row, viewer, now) for row in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.get("/rule", response_model=DigitalLoanRule)
def get_digital_loan_rule(db: DbSession) -> DigitalLoanRule:
    """How many days a new loan of a file runs."""
    return DigitalLoanRule(loan_days=digital_loans.period_days(db))


@router.put("/rule", response_model=DigitalLoanRule)
def put_digital_loan_rule(payload: DigitalLoanRule, db: DbSession, admin: SettingsAdmin) -> DigitalLoanRule:
    """Set how many days a new loan of a file runs. A running loan keeps its end."""
    digital_loans.set_period_days(db, payload.loan_days)
    db.commit()
    return DigitalLoanRule(loan_days=digital_loans.period_days(db))


@router.get("/mine", response_model=Page[DigitalLoanOut])
def list_my_digital_loans(
    db: DbSession, current_user: CurrentUser, paging: Paging, active_only: bool = True
) -> Page[DigitalLoanOut]:
    """The caller's own loans, newest first; active ones only unless `active_only` is false."""
    return _page(digital_loans.held_by(db, current_user.id), current_user, paging, active_only)


@router.get("", response_model=Page[DigitalLoanOut])
def list_digital_loans(
    db: DbSession, admin: Admin, paging: Paging, active_only: bool = True
) -> Page[DigitalLoanOut]:
    """Every member's loans on Books this admin may see, newest first."""
    return _page(digital_loans.seen_by_staff(db, admin.id), admin, paging, active_only)


@router.post("/books/{book_id}", response_model=DigitalLoanOut, status_code=status.HTTP_201_CREATED)
@refuses(status.HTTP_404_NOT_FOUND)
def borrow_digital_copy(
    book: BookForRead, db: DbSession, current_user: CurrentUser, background: BackgroundTasks
) -> DigitalLoanOut:
    """Borrow this Book's file until the loan period ends.

    The answer carries the download link; where mail is set up and the
    account's address is verified, a mail points the borrower to the Book.
    **409**, writing nothing, with the code `not_lendable`, `withdrawn`, `lost`,
    `licensed`, `restricted`, `reading_room`, `already_borrowed`, `all_copies_out`
    or `cannot_be_marked`.
    """
    now = _now()
    try:
        with a_lost_race_answers_409(db, "This book changed while it was borrowed. Try again."):
            loan = digital_loans.borrow(db, book, current_user, now)
            db.commit()
    except Refused as refused:
        raise borrow_refused(refused.reason) from None
    lent = _reloaded(db, current_user, loan.id)
    post_mail(background, digital_loans.link_mail(db, lent))
    return _out(lent, current_user, now)


#: The 200 a download declares: an EPUB or a PDF, saved rather than shown.
_FILE: Final[dict[int | str, dict[str, Any]]] = {
    200: {
        "content": {marking.MEDIA_TYPE: {}, marking.PDF_MEDIA_TYPE: {}},
        "headers": downloads.DOWNLOAD_DISPOSITION,
    }
}


@router.get("/download/{token}", response_class=Response, responses=_FILE)
@refuses(status.HTTP_404_NOT_FOUND)
def download_digital_loan(token: str, db: DbSession, current_user: CurrentUser) -> StreamingResponse:
    """The loan's file, marked with the loan's mark, counted as one of its downloads.

    **The borrower's session only**: another member's link is 404, as an
    unknown loan is. **410** with the code `loan_ended`, `link_expired` or
    `downloads_used`; a link not signed for the loan is `loan_ended` too, so
    a forged link answers as an ended one. **409** with `file_unavailable` or
    `cannot_be_marked`. Nothing is counted on a refusal.
    """
    loan_id = digital_loans.loan_id_in(token)
    mine = digital_loans.held_by(db, current_user.id)
    loan = None if loan_id is None else mine.filter(DigitalLoan.id == loan_id).first()
    if loan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Loan not found")
    try:
        delivery = digital_loans.deliver(db, loan, token, _now())
    except digital_loans.NotDelivered as refused:
        raise download_refused(refused.reason) from None
    db.commit()
    return serve(delivery)


def borrow_refused(reason: Refusal) -> HTTPException:
    """The 409 a refused borrow answers, here and in the reader feed (`routers/reader_apps.py`)."""
    detail = {"message": _REFUSED[reason], "code": reason.value}
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


def download_refused(reason: Undelivered) -> HTTPException:
    """The 410 or 409 a refused download answers, here and in the reader feed."""
    detail = {"message": _UNDELIVERED[reason], "code": reason.value}
    if reason in _LINK_CLOSED:
        return HTTPException(status_code=status.HTTP_410_GONE, detail=detail)
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


def serve(delivery: digital_loans.Delivery) -> StreamingResponse:
    """A counted download on its way out, the count already committed."""
    # `no-store`: every response is one counted, per member download.
    headers = {**downloads.attachment(delivery.name), "Cache-Control": "private, no-store"}
    return StreamingResponse(delivery.chunks, media_type=delivery.media_type, headers=headers)


def lcp_client(db: DbSession) -> lcp.Client | None:
    """The LCP client an early return revokes through, or None while LCP is not
    configured. The seam a test replaces with a recorded transport."""
    return lcp.configured_client(db)


@router.put("/{loan_id}/return", response_model=DigitalLoanOut)
@refuses(status.HTTP_404_NOT_FOUND)
async def return_digital_loan(
    loan_id: RowId,
    db: DbSession,
    current_user: CurrentUser,
    client: Annotated[lcp.Client | None, Depends(lcp_client)],
) -> DigitalLoanOut:
    """End this loan now. The borrower's own, or any for an admin.

    **404** for a loan the caller may not read; **409** for one already
    returned or run out. A loan holding a Readium LCP licence (experimental)
    has it revoked at the library's server first; **502** with
    `lcp_not_revoked` where that fails, and the loan stays open.
    """
    loan = _reloaded(db, current_user, loan_id)
    now = _now()
    try:
        await lcp_licences.withdraw(db, client, loan, now)
    except lcp.LcpError:
        raise _not_revoked(loan.id) from None
    try:
        digital_loans.give_back(db, loan, now)
    except digital_loans.AlreadyEnded:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="This loan has already ended."
        ) from None
    db.commit()
    return _out(_reloaded(db, current_user, loan_id), current_user, now)


def _not_revoked(loan_id: int) -> HTTPException:
    """The 502 an early return answers where the loan's LCP licence was not revoked.

    Logged with the loan's id alone, for the admin, whose probe of the LCP
    settings says what the server did.
    """
    logger.warning(
        "An early return left its loan open: its LCP licence was not revoked",
        extra=logs.event("lcp_licence.not_revoked", digital_loan_id=loan_id),
    )
    detail = {
        "message": "The library's License Server did not revoke this loan's licence, so the loan stays open.",
        "code": "lcp_not_revoked",
    }
    return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=detail)


def _reloaded(db: Session, viewer: User, loan_id: int) -> DigitalLoan:
    """The loan at `loan_id` as `viewer` may read it, or 404."""
    scope = (
        digital_loans.seen_by_staff(db, viewer.id)
        if viewer.is_admin
        else digital_loans.held_by(db, viewer.id)
    )
    loan = scope.filter(DigitalLoan.id == loan_id).first()
    if loan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Loan not found")
    return loan
