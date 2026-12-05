"""An admin's run of open access offers over the library, and the accepting of them.

`routers/books.py` answers one member's offer for one Book. This is the same
lookup, `open_access.offer`, asked of every Book the admin may see that is
held, has an ISBN and carries no DOI, one each second in the background
(`open_access.PACE_SECONDS`, Crossref's limit). The admin watches it, may stop
it, and then keeps the offers one or several at a time.

**Only the ISBN, then the DOI, of each Book leave this server**, as for a
member's offer. **The run lives in this process only**: a restart ends it and
drops its offers, which is said in each answer's docstring and on the page,
since an offer is never a row until it is kept (owner, Q208).

**What is kept is what the run found**, never a value from the request: the
accept names Books and halves, and `routers.books.keep_open_access`, the one
writer of an accepted offer, writes what the services answered.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

import open_access
import settings_store
from auth import require_admin
from dependencies import DbSession
from enums import BookIdentifierScheme, OwnershipStatus
from models import Book, BookIdentifier, User
from routers.books import keep_open_access
from schemas.open_access import (
    OpenAccessRunAcceptIn,
    OpenAccessRunAcceptOut,
    OpenAccessRunOfferOut,
    OpenAccessRunOut,
    OpenCopyOut,
)
from shelf import Shelf

router = APIRouter(
    prefix="/api/open-access",
    tags=["open access"],
    dependencies=[Depends(require_admin)],
)

Admin = Annotated[User, Depends(require_admin)]


@router.get("/run", response_model=OpenAccessRunOut | None)
def read_open_access_run(db: DbSession, admin: Admin) -> OpenAccessRunOut | None:
    """The run in hand and its offers, or null where none has run since the server started.

    **A restart ends a run and drops its offers**: they are held in memory
    only, so after one this answers null and the run is started again.
    """
    run = open_access.current()
    return None if run is None else _run_out(run, db, admin)


@router.post("/run", response_model=OpenAccessRunOut)
async def start_open_access_run(db: DbSession, admin: Admin) -> OpenAccessRunOut:
    """Start a run over every held Book the admin may see that has an ISBN and no DOI.

    One Book a second, in the background; one copy of each edition is asked
    about. **409** while another run is going. Unpaywall is asked only while
    the contact address is set, as for a member's offer. **`async` because
    the run is a task on the event loop**: a plain handler runs in a worker
    thread, where there is no loop to start it on.
    """
    books = _books_to_ask(db, admin)
    try:
        run = open_access.start(books, settings_store.open_access_email(db))
    except open_access.RunBusy:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A run is already going.") from None
    return _run_out(run, db, admin)


@router.delete("/run", response_model=OpenAccessRunOut | None)
async def stop_open_access_run(db: DbSession, admin: Admin) -> OpenAccessRunOut | None:
    """Stop the run before its next Book. Its offers so far stay to be reviewed.

    `async` for `open_access.Run.wake`'s reason: it is set on the event loop.
    """
    run = open_access.stop()
    return None if run is None else _run_out(run, db, admin)


@router.post("/run/accept", response_model=OpenAccessRunAcceptOut)
def accept_open_access_run(
    payload: OpenAccessRunAcceptIn, db: DbSession, admin: Admin
) -> OpenAccessRunAcceptOut:
    """Keep the run's offer for each named Book: its DOI, its link, or both.

    **Each Book on its own**, so one Book refused leaves the rest kept. A Book
    is kept only where the run holds an offer for it, the admin may see it,
    its ISBN is still the one asked about, and it carries no DOI but the
    run's. An offer kept in part stays listed with the half left.
    """
    kept: list[int] = []
    not_kept: list[int] = []
    for book_id in dict.fromkeys(payload.book_ids):
        (kept if _keep_one(book_id, payload, db, admin) else not_kept).append(book_id)
    return OpenAccessRunAcceptOut(kept=kept, not_kept=not_kept)


def _books_to_ask(db: DbSession, admin: User) -> list[tuple[int, str]]:
    """`(book_id, isbn)` for one held copy of each edition the admin may see with an ISBN and no DOI.

    **One copy an edition**: the DOI and the link are the instance's, so two
    copies asked about would ask Crossref twice for the same answer. **A
    public copy before a private one**: a private copy whose edition another
    member also sees refuses every accept with
    `_refuse_a_description_beyond_its_adder`'s 409, so asked through it the
    edition could never be kept.
    """
    has_a_doi = (
        db.query(BookIdentifier.id)
        .filter(
            BookIdentifier.instance_id == Book.instance_id,
            BookIdentifier.scheme == BookIdentifierScheme.DOI,
        )
        .exists()
    )
    rows = (
        Shelf.seen_by(db, admin.id)
        .where(Book.ownership == OwnershipStatus.OWNED, Book.isbn.is_not(None), Book.isbn != "", ~has_a_doi)
        .select(Book.id, Book.instance_id, Book.isbn)
        .order_by(Book.is_private, Book.id)
        .all()
    )
    editions: dict[int, tuple[int, str]] = {}
    for book_id, instance_id, isbn in rows:
        editions.setdefault(instance_id, (book_id, isbn))
    return list(editions.values())


def _keep_one(book_id: int, payload: OpenAccessRunAcceptIn, db: DbSession, admin: User) -> bool:
    """Write one Book's held offer, as far as `payload` takes it. Answers whether anything was written."""
    run = open_access.current()
    found = None if run is None else run.found.get(book_id)
    book = Shelf.seen_by(db, admin.id).where(Book.id == book_id).first()
    if found is None or book is None or not _as_asked(book, found):
        return False
    if not _written(book, *_halves(found, payload), db):
        return False
    if _took_every_half(found, payload):
        open_access.accepted(book_id)
    return True


def _as_asked(book: Book, found: open_access.Found) -> bool:
    """Whether the Book is still the one the run asked about: its ISBN, and no DOI but the run's.

    **A DOI stored since the run asked refuses the link too**: Unpaywall gave
    the link for the run's DOI, not for the one the Book now carries.
    """
    doi = found.offer.doi
    stored = (row.value for row in book.identifiers if row.scheme == BookIdentifierScheme.DOI)
    return book.isbn == found.isbn and all(value == doi for value in stored)


def _took_every_half(found: open_access.Found, payload: OpenAccessRunAcceptIn) -> bool:
    """Whether the accept named every half the offer holds, so nothing of it is left to keep.

    **An offer kept in part stays listed**: a later run never asks about a
    Book carrying a DOI, so an offer dropped on its DOI alone loses its link
    for good.
    """
    return payload.doi and (payload.link or found.offer.copy is None)


def _halves(found: open_access.Found, payload: OpenAccessRunAcceptIn) -> tuple[str | None, str | None]:
    """The DOI and the link of a held offer, each only where `payload` ticks it."""
    copy = found.offer.copy
    doi = found.offer.doi if payload.doi else None
    return doi, copy.url if payload.link and copy is not None else None


def _written(book: Book, doi: str | None, url: str | None, db: DbSession) -> bool:
    """`keep_open_access`, a Book gone and its 409 answered as nothing written rather than raised."""
    try:
        return bool(keep_open_access(book, doi, url, db))
    except HTTPException:
        db.rollback()
        return False


def _run_out(run: open_access.Run, db: DbSession, admin: User) -> OpenAccessRunOut:
    """The run as the admin may see it: offers only for Books on their shelf."""
    return OpenAccessRunOut(
        state=run.state,
        total=len(run.to_ask),
        done=run.done,
        failed=run.failed,
        started_at=run.started_at,
        finished_at=run.finished_at,
        offers=_offers_out(run, db, admin),
    )


def _offers_out(run: open_access.Run, db: DbSession, admin: User) -> list[OpenAccessRunOfferOut]:
    """The run's offers for the Books the admin may see, in the order the run asked.

    **Read from one snapshot, taken in one call**: this runs on a worker
    thread while `_hold` on the event loop adds to `run.found` and an accept
    pops from it, and walking the dict itself as it changes size raises.
    """
    held = list(run.found.values())
    if not held:
        return []
    seen = Shelf.seen_by(db, admin.id).where(Book.id.in_([found.book_id for found in held])).all()
    books = {book.id: book for book in seen}
    return [_offer_out(found, books[found.book_id]) for found in held if found.book_id in books]


def _offer_out(found: open_access.Found, book: Book) -> OpenAccessRunOfferOut:
    """One held offer beside its Book's title and author."""
    copy = found.offer.copy
    return OpenAccessRunOfferOut(
        book_id=book.id,
        title=book.title,
        author=book.author,
        isbn=found.isbn,
        doi=found.offer.doi or "",
        open_copy=None if copy is None else OpenCopyOut.model_validate(copy, from_attributes=True),
        copy_asked=found.offer.copy_asked,
    )
