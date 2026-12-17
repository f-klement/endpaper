"""The admin's editor for the files library mode may lend: where each is in the
lending store, and the rights basis it is lent on. `digital_copies.py` holds the
rules.

**Admin only and library mode only, both on the router**, as `routers/fees.py`
has them: a member is 403 in either mode, an admin in a household 404. A Book
is resolved through the Shelf as the admin sees it, so another member's
private Book is 404 here as everywhere.
"""

from datetime import UTC, datetime
from typing import Annotated, Final

from fastapi import APIRouter, Depends, HTTPException, Response, status

import digital_copies
import digital_loans
import settings_store
from auth import require_admin
from dependencies import BookForAdmin, DbSession, Paging
from digital_copies import Refusal, Refused
from models import DigitalCopy, User
from refusals import refuses
from schemas.common import Page
from schemas.digital_copy import DigitalCopyIn, DigitalCopyOut, LendingStoreOut, RightsOut


@refuses(status.HTTP_404_NOT_FOUND)
def _library_mode_only(db: DbSession) -> None:
    """404 in a household, never 403: a household lends no file."""
    if not settings_store.library_mode(db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


router = APIRouter(
    prefix="/api/digital-copies",
    tags=["digital copies"],
    dependencies=[Depends(require_admin), Depends(_library_mode_only)],
)

Admin = Annotated[User, Depends(require_admin)]

#: The sentence beside each refusal's code. **409, never 422**, which the
#: schema types as an array of validation entries (`tests/test_errors.py`).
_REFUSED: Final[dict[Refusal, str]] = {
    Refusal.NO_STORE: "No lending store is mounted on this server.",
    Refusal.NOT_AN_EBOOK: "Only an ebook carries a file to lend.",
    Refusal.OUTSIDE_THE_STORE: "The path must name a file inside the lending store.",
    Refusal.NOT_LENDABLE_FORMAT: "Only an EPUB or a PDF file is lent.",
    Refusal.NO_SUCH_FILE: "No file is at that path in the lending store.",
    Refusal.RECORD_SET_BOOK: "A vendor's ebook is read at the vendor's link; the library has no file of it.",
}


def _out(copy: DigitalCopy) -> DigitalCopyOut:
    rights = None
    if copy.rights_basis is not None and copy.attested_at is not None:
        rights = RightsOut(
            basis=copy.rights_basis,
            licence_id=copy.licence_id,
            copies_held=copy.copies_held,
            attested_by=None if copy.attested_by is None else copy.attested_by.username,
            attested_at=copy.attested_at,
        )
    return DigitalCopyOut(
        book_id=copy.book_id,
        store_path=copy.store_path,
        rights=rights,
        lendable=digital_copies.is_lendable(copy),
        concurrent_loans=digital_copies.concurrency(copy),
        lcp_content_id=copy.lcp_content_id,
    )


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This book has no file to lend")


@router.get("/store", response_model=LendingStoreOut)
def get_lending_store() -> LendingStoreOut:
    """Whether the operator mounted a lending store (`LENDING_STORE_DIR`)."""
    return LendingStoreOut(configured=digital_copies.store_configured())


@router.get("", response_model=Page[DigitalCopyOut])
def list_digital_copies(db: DbSession, admin: Admin, paging: Paging) -> Page[DigitalCopyOut]:
    """The files on Books this admin may see, by Book id."""
    rows, total = digital_copies.page(db, admin.id, paging.offset, paging.limit)
    return Page(items=[_out(row) for row in rows], total=total, page=paging.page, page_size=paging.page_size)


@router.get("/{book_id}", response_model=DigitalCopyOut)
@refuses(status.HTTP_404_NOT_FOUND)
def get_digital_copy(book: BookForAdmin) -> DigitalCopyOut:
    """This Book's file. **404** where it has none."""
    if book.digital_copy is None:
        raise _not_found()
    return _out(book.digital_copy)


@router.put("/{book_id}", response_model=DigitalCopyOut)
def put_digital_copy(
    payload: DigitalCopyIn, book: BookForAdmin, admin: Admin, db: DbSession
) -> DigitalCopyOut:
    """Record this ebook's file in the lending store and the basis it is lent on.

    A changed basis is attested by this admin, now; `rights` null leaves the
    file recorded and not lendable. **409**, writing nothing, with the code
    `no_lending_store`, `not_an_ebook`, `outside_the_store`, `not_epub_or_pdf`,
    `no_such_file_in_the_store`, or `record_set_book` for a vendor's licensed
    ebook, whose file the vendor holds.
    """
    now = datetime.now(UTC).replace(tzinfo=None)
    try:
        copy = digital_copies.record(db, book, payload, admin, now)
    except Refused as refused:
        detail = {"message": _REFUSED[refused.reason], "code": refused.reason.value}
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail) from None
    # A file with no basis is not lent, so a loan running on it ends with the basis.
    if not digital_copies.is_lendable(copy):
        digital_loans.end_all(db, book, now)
    db.commit()
    db.refresh(copy)
    return _out(copy)


@router.delete("/{book_id}", status_code=status.HTTP_204_NO_CONTENT)
@refuses(status.HTTP_404_NOT_FOUND)
def delete_digital_copy(book: BookForAdmin, db: DbSession) -> Response:
    """Stop lending this Book's file. The file stays in the store. **404** where it has none."""
    if not digital_copies.withdraw(book):
        raise _not_found()
    digital_loans.end_all(db, book, datetime.now(UTC).replace(tzinfo=None))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
