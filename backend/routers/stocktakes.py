"""Stocktaking: walk one shelf location or one collection and learn what is missing, misfiled or unknown.

`stocktaking.py` holds every decision; this module reads what it decides over,
through the Shelf, and words the result. **Nothing here writes to `books` but a
missing accession number and the date a copy was last seen** (`last_seen_at`,
ticket 866, owner Q399): a label or a search tick stamps its copy when it is
scanned, and a copy an ISBN scan accounted for is stamped at the close
(`_freeze`). Correcting what a stocktake found is maintenance,
and filing the unexpected copies here is the library's bulk action, which a
walk of a collection reaches through `shelve_into_the_collection` once its own
rule lets that walk file (owner, Q263 of ticket 824). A
search tick numbers an owned copy that has none (owner, Q98 of ticket 830),
the one write that cannot hurt, since a number once given is never replaced.
**One write touches a loan**: a close returns each claimed loan whose own copy
was seen (`_freeze`, owner Q189 of ticket 844), the sighting being the proof
the claim wanted; which sightings prove it is `stocktaking.proves_it_is_back`.

**A stocktake is its starter's**, and another member's answers 404, as a Book
they cannot see does. A station acts as its member and may stocktake (owner, Q3
of ticket 26); one it starts leaves the member's private copies out, as the
desk does at a station (Q10), and a station is answered 404 for a stocktake a
member's own session started, whose report would show them.

**A walk of a collection is told only what Shelving tells its starter**
(ticket 824 phase 4, owner Q257): starting one names a collection they may
be told of or answers 400 as an unknown id does, and each read asks again, so
a shelf made restricted later loses its name and its expected copies at once.
An admin, and an admin's station, walks a restricted shelf (owner, Q15).
"""

import contextlib
from datetime import UTC, datetime
from typing import Annotated, Any, Final, cast

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import ColumnElement, CursorResult, false, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import accession
import circulation
import fees
import isbn
import lending
import printing
from auth import enrolled_station, station_route
from dependencies import CurrentUser, DbSession, RowId
from enums import BulkAction, LoanDoor, OwnershipStatus
from lending import Loans
from models import Book, Collection, Loan, Stocktake, StocktakeSighting
from refusals import refuses
from routers import books
from schemas import (
    BulkRequest,
    BulkResult,
    StocktakeCandidateOut,
    StocktakeCollectionOut,
    StocktakeCopyOut,
    StocktakeFileIn,
    StocktakeIn,
    StocktakeOut,
    StocktakeReportOut,
    StocktakeSightingsIn,
    StocktakeSightingsOut,
    StocktakeStartedOut,
    StocktakeTickIn,
)
from schemas.stocktake import StocktakeFrozen, StocktakeFrozenCopy
from shelf import BookFilters, Loading, Shelf, still_stored
from shelving import Shelving
from stocktaking import Reconciliation, Sighting, StocktakeMatch, proves_it_is_back, reconcile

router = APIRouter(prefix="/api/stocktakes", tags=["stocktakes"])

#: The most sightings one stocktake holds. A shelf location is walked in one
#: go; a walk past this is a location too wide to reconcile in one request.
SIGHTINGS_MAX: Final = 5000
#: The most stocktakes one member holds open, stations included. Each holds up
#: to `SIGHTINGS_MAX` scans until it is closed.
OPEN_MAX: Final = 10
#: The most copies a walker's search answers: they choose one from a screen,
#: and a search wider than this is narrowed by typing more.
CANDIDATES_MAX: Final = 20

#: The `detail.code` of the two 409s a push can meet, so a walk tells a stocktake
#: closed elsewhere from a full one without reading the English sentence. Both
#: are permanent: the device stops sending and says what was not recorded.
CLOSED: Final = "closed"
FULL: Final = "full"
#: The `detail.code` of a tick refused because its copy is not the library's
#: to find (owner, Q98), or carries an id no accession number can hold.
NOT_OWNED: Final = "not_owned"
UNNUMBERED: Final = "unnumbered"

_CLOSED = {"message": "This stocktake is closed.", "code": CLOSED}

#: Which of a code's copies is likeliest on a shelf, for an ISBN scan to take
#: first. Without it a member's older reading history row under the ISBN, a
#: library borrowing, outranks the owned copy misfiled here. A licensed ebook
#: is last, since it is on no shelf at all: a print ISBN its record lists names
#: the paperback first.
_ON_A_SHELF: Final = {
    OwnershipStatus.OWNED: 0,
    OwnershipStatus.LOST: 1,
    OwnershipStatus.WITHDRAWN: 2,
    OwnershipStatus.UNKNOWN: 3,
    OwnershipStatus.NOT_OWNED: 4,
    OwnershipStatus.LICENSED: 5,
}


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _own(db: Session, stocktake_id: int, viewer_id: int, station: int | None) -> Stocktake:
    """The caller's stocktake, or 404 whether it is another member's or nobody's."""
    row = db.get(Stocktake, stocktake_id)
    if row is None or row.started_by_user_id != viewer_id or (station is not None and not row.at_station):
        raise HTTPException(status_code=404, detail="Stocktake not found")
    return row


def _hold_open(db: Session, row: Stocktake) -> None:
    """Hold the row until the commit, or 409 when it has closed since it was read.

    **Every write starts here.** An UPDATE that still requires `closed_at IS
    NULL` takes the row lock on Postgres and the write lock on SQLite, so a push
    and a close, or two closes, run one after the other and the later one sees
    the earlier. Without it a push answered 200 lands on a stocktake closed
    meanwhile, outside its frozen report, and a second close freezes an empty
    walk over the first.
    """
    held = cast(
        CursorResult[Any],
        db.execute(
            update(Stocktake)
            .where(Stocktake.id == row.id, Stocktake.closed_at.is_(None))
            .values(closed_at=None)
            .execution_options(synchronize_session=False)
        ),
    )
    if held.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail=_CLOSED)


def _shelf(db: Session, row: Stocktake) -> Shelf:
    """What this stocktake may see: its starter's Shelf, public only when a station started it."""
    shelf = Shelf.seen_by(db, row.started_by_user_id)
    # The stocktake's own rule, not the station's mark: a station request's
    # Session already narrows `seen_by`, but a stocktake a station started is
    # also read and closed later from its member's own session, whose Session
    # carries no mark. `at_station` is the persisted fact; without this line
    # that read lists the member's private copies and freezes them into the
    # report.
    return shelf.where(Book.is_private.is_(False)) if row.at_station else shelf


def _physical(shelf: Shelf) -> list[Book]:
    """The copies on `shelf` that stand on a shelf, in one order. A file is not walked past.

    `Loading.PHYSICAL` loads what `lending.is_requested_not_lent` reads, or each
    audiobook costs a statement.
    """
    books = shelf.all(Book.id.asc(), load=Loading.PHYSICAL)
    return [book for book in books if not lending.is_requested_not_lent(book)]


def _resolved(shelf: Shelf, codes: set[str]) -> dict[str, list[Book]]:
    """The visible physical copies each code names, likeliest on a shelf first.

    The desk's resolution (`circulation.copies`) batched: a label or an
    existing number names its copy, an ISBN every copy under any stored form
    of it, whatever the ownership, so a withdrawn copy on the shelf reads
    unexpected rather than unknown. A code naming nothing visible names
    nothing, which is how another member's private copy reads.
    """
    labels = _typed(codes)
    forms = {
        code: set(isbn.equivalent_forms(code))
        for code in codes - labels.keys()
        if accession.classify(code) == "isbn"
    }
    by_label = _physical(shelf.labelled(*labels.values())) if labels else []
    wanted = set().union(*forms.values())
    by_isbn = _physical(shelf.where(Book.isbn.in_(wanted))) if wanted else []
    by_isbn.sort(key=lambda book: (_ON_A_SHELF.get(book.ownership, len(_ON_A_SHELF)), book.id))
    named = {
        code: [book for book in by_label if typed in (book.accession, book.existing_number)]
        for code, typed in labels.items()
    }
    named |= {code: [book for book in by_isbn if book.isbn in spelt] for code, spelt in forms.items()}
    return named


def _typed(codes: set[str]) -> dict[str, str]:
    """Each code that may name one copy, a label or an existing number, as `Shelf.labelled` reads it.

    The desk's rule (`circulation._named`): neither an ISBN nor a card, and
    not a misread label, card or ISBN, which no copy may carry
    (`accession.existing_number`) and so names nothing.
    """
    labels = {
        code: accession.without_wedge_noise(code) for code in codes if accession.classify(code) == "accession"
    }
    numbers = {code: accession.existing_number(code) for code in codes - labels.keys()}
    return labels | {code: typed for code, typed in numbers.items() if typed is not None}


def _candidates(shelf: Shelf, text: str) -> list[StocktakeCandidateOut]:
    """The owned physical copies on `shelf` whose title, author, ISBN or contents note holds `text`.

    **Owned alone**, because only those can be ticked (`_tick`): a copy that
    is not owned is not the library's to find (owner, Q98 of ticket 830).
    Files are left out in the query, before the cut to `CANDIDATES_MAX`, or a
    library's ebooks of a title could fill the page ahead of its print copy.
    """
    found = (
        shelf.matching(BookFilters(q=text))
        .where(Book.ownership == OwnershipStatus.OWNED, lending.lent_rather_than_requested())
        .limited(CANDIDATES_MAX, Book.title.asc(), Book.id.asc())
    )
    return [
        StocktakeCandidateOut(
            book_id=book.id,
            title=book.title,
            author=book.author,
            accession=book.accession,
            existing_number=book.existing_number,
            location=book.location,
        )
        for book in found
    ]


def _expected(shelf: Shelf, row: Stocktake, told: Collection | None) -> list[Book]:
    """The physical copies owned and recorded on the shelf `row` walks. A withdrawn copy is not expected."""
    return _physical(shelf.where(_walked(row, told), Book.ownership == OwnershipStatus.OWNED))


def _walked(row: Stocktake, told: Collection | None) -> ColumnElement[bool]:
    """Whether a Book is recorded on the shelf `row` walks: at its location, or filed in its collection.

    **Nothing, on a walk of a collection its starter may not be told of now**
    (`_collection`): one since deleted, made restricted, or holding only copies
    they cannot see. Their Shelf already hides those copies; asking Shelving
    too keeps a walk from expecting what a widened Shelf would show of a shelf
    its starter may not name. `false()` rather than comparing with a null id,
    which SQLAlchemy reads as `IS NULL` and so expects every unfiled copy.
    """
    if row.location is not None:
        return Book.location == row.location
    return false() if told is None else Book.collection_id == told.id


def _collection(db: Session, row: Stocktake, shelving: Shelving | None = None) -> Collection | None:
    """The collection `row` walks, else None.

    None on a walk of a location, and where its starter may not be told of it.

    Asked of `shelving.Shelving` on every read, as the collection doors ask it,
    so a collection made restricted after the walk started, or a demotion,
    withholds its name at once (owner, Q14 of ticket 824). **Once per read**:
    a Shelving reads the starter's whole Shelf, grouped, so a caller naming
    several walks of one starter passes one in, and a read of one walk asks
    once and hands the answer down (`_out`).
    """
    if row.collection_id is None:
        return None
    return (shelving or Shelving.seen_by(db, row.started_by_user_id)).resolve(row.collection_id)


def _named(told: Collection | None) -> StocktakeCollectionOut | None:
    return None if told is None else StocktakeCollectionOut(id=told.id, name=told.name, access=told.access)


def _sightings(db: Session, row: Stocktake) -> list[StocktakeSighting]:
    query = select(StocktakeSighting).where(StocktakeSighting.stocktake_id == row.id)
    return list(db.scalars(query.order_by(StocktakeSighting.seen_at, StocktakeSighting.id)))


def _held(db: Session, row: Stocktake) -> int:
    return db.scalar(select(func.count()).where(StocktakeSighting.stocktake_id == row.id)) or 0


def _live(db: Session, row: Stocktake, told: Collection | None) -> StocktakeFrozen:
    """The report as the catalogue stands now: what `reconcile` decides, as copies."""
    return _reconciled(db, row, told)[1]


def _reconciled(
    db: Session, row: Stocktake, told: Collection | None
) -> tuple[Reconciliation, StocktakeFrozen]:
    """What `reconcile` decides, and the report worded from it; the close reads both."""
    shelf = _shelf(db, row)
    expected = _expected(shelf, row, told)
    scanned = _sightings(db, row)
    named = _resolved(shelf, {sighting.code for sighting in scanned})
    copies = {book.id: book for book in expected} | {
        book.id: book for books in named.values() for book in books
    }
    # Open loans only, never `lending.unavailable_on`: a copy put aside for a
    # pickup never left the library (owner, Q102 of ticket 825), so the walk
    # expects it and an unseen one reads missing, which is what a fetcher's
    # "not found" feeds. Read as out, a held copy seen on its shelf would be
    # "a return never recorded" and an unseen one would hide as on loan.
    out = Loans.open_on(db, copies)
    found = reconcile(
        frozenset(book.id for book in expected),
        frozenset(out),
        [_sighting(sighting, named) for sighting in scanned],
    )
    # The loan each copy seen while out was seen on, where the sighting named
    # that very copy: "Return it now" returns this loan and never whichever is
    # open when it is pressed (ticket 866). An ISBN names a title (Q189), so a
    # copy it named carries none. Nor does a loan opened after the walk began:
    # a sighting holds no server time, so the copy may have been scanned on
    # its shelf and lent at the desk since, and the button would return that
    # patron's loan while they hold the book. Both clocks are the server's;
    # the device's `seen_at` is never trusted for this.
    returnable = {
        book_id: out[book_id].id
        for book_id in found.seen_while_out
        if proves_it_is_back(found.matched.get(book_id)) and out[book_id].loaned_at <= row.started_at
    }
    worded = _worded(found, copies, returnable, len(scanned), row.started_by_user_id)
    seen = sorted({book.id for book in expected} - found.missing - found.on_loan)
    searched = sorted(book_id for book_id, match in found.matched.items() if match is StocktakeMatch.SEARCH)
    return found, worded.model_copy(update={"seen": seen, "searched": searched})


def _sighting(stored: StocktakeSighting, named: dict[str, list[Book]]) -> Sighting:
    """A stored sighting as `reconcile` reads it: a tick names its copy by the number it stored."""
    if stored.by_search:
        match = StocktakeMatch.SEARCH
    elif accession.classify(stored.code) == "isbn":
        match = StocktakeMatch.ISBN
    else:
        match = StocktakeMatch.LABEL
    return Sighting(
        code=stored.code, candidates=tuple(book.id for book in named.get(stored.code, [])), match=match
    )


def _worded(
    found: Reconciliation, copies: dict[int, Book], returnable: dict[int, int], sightings: int, starter: int
) -> StocktakeFrozen:
    def listed(ids: frozenset[int]) -> list[StocktakeFrozenCopy]:
        books = sorted(
            (copies[book_id] for book_id in ids), key=lambda book: (book.title.casefold(), book.id)
        )
        return [_copy(book, starter, found.matched.get(book.id), returnable.get(book.id)) for book in books]

    return StocktakeFrozen(
        sightings=sightings,
        missing=listed(found.missing),
        on_loan=listed(found.on_loan),
        unexpected=listed(found.unexpected),
        seen_while_out=listed(found.seen_while_out),
        unknown=list(found.unknown),
    )


def _copy(
    book: Book, starter: int, matched: StocktakeMatch | None, loan_id: int | None
) -> StocktakeFrozenCopy:
    return StocktakeFrozenCopy(
        loan_id=loan_id,
        book_id=book.id,
        title=book.title,
        author=book.author,
        accession=book.accession,
        isbn=book.isbn,
        location=book.location,
        ownership=book.ownership,
        own=book.added_by_user_id == starter,
        matched_by=matched,
    )


def _withholding(db: Session, row: Stocktake, frozen: StocktakeFrozen) -> StocktakeFrozen:
    """A closed report without the copies its starter may no longer see.

    The lists stay as they stood at close (Q4) except that a copy since hidden,
    another member's public copy made private or a copy deleted, leaves them:
    the frozen titles would otherwise outlive the privacy rule. The starter's
    own copies stay listed after a delete, so "these were missing" stays true,
    except on a station's stocktake, where an own copy made private goes too.
    **Only once gone** (`_gone`): an own copy still standing on a shelf since
    made restricted is hidden from its starter too, and leaves the report.
    """
    lists = (frozen.missing, frozen.on_loan, frozen.unexpected, frozen.seen_while_out)
    ids = {copy.book_id for copies in lists for copy in copies}
    visible = {book_id for (book_id,) in _shelf(db, row).where(Book.id.in_(ids)).select(Book.id)}
    own = {copy.book_id for copies in lists for copy in copies if copy.own} - visible
    gone = _gone(db, row, own) if own and not row.at_station else set()

    def kept(copies: list[StocktakeFrozenCopy]) -> list[StocktakeFrozenCopy]:
        return [c for c in copies if c.book_id in visible or c.book_id in gone]

    return frozen.model_copy(
        update={
            "missing": kept(frozen.missing),
            "on_loan": kept(frozen.on_loan),
            "unexpected": kept(frozen.unexpected),
            "seen_while_out": kept(frozen.seen_while_out),
        }
    )


def _gone(db: Session, row: Stocktake, own: set[int]) -> set[int]:
    """Of the starter's own copies their Shelf no longer shows, those deleted.

    In their trash, or with no row at all. One still standing that no Shelf
    shows them is on a restricted shelf (`models.visible_to`'s second arm), and
    `Shelf.trashed_by` applies that arm too, so a deleted copy on one stays
    hidden as well.
    """
    trashed = Shelf.trashed_by(db, row.started_by_user_id).where(Book.id.in_(own)).select(Book.id)
    return {book_id for (book_id,) in trashed} | (own - still_stored(db, own))


def _still_out(db: Session, frozen: StocktakeFrozen) -> StocktakeFrozen:
    """A closed report whose seen while out copies name their loan only while it is open.

    The list is frozen and the copy's state is not: returned since, by the
    close's own claim return (Q189) or at the desk, and maybe lent again to
    somebody else. The button goes with the loan, so a later patron's loan is
    never offered; `PUT /api/loans/{id}/return` refuses a closed one anyway.
    """
    named = [copy.book_id for copy in frozen.seen_while_out if copy.loan_id is not None]
    still = {loan.id for loan in Loans.open_on(db, named).values()}
    kept = [
        copy if copy.loan_id in still else copy.model_copy(update={"loan_id": None})
        for copy in frozen.seen_while_out
    ]
    return frozen.model_copy(update={"seen_while_out": kept})


def _report(frozen: StocktakeFrozen) -> StocktakeReportOut:
    def shown(copies: list[StocktakeFrozenCopy]) -> list[StocktakeCopyOut]:
        return [StocktakeCopyOut(**copy.model_dump(exclude={"own"})) for copy in copies]

    return StocktakeReportOut(
        sightings=frozen.sightings,
        missing=shown(frozen.missing),
        on_loan=shown(frozen.on_loan),
        unexpected=shown(frozen.unexpected),
        seen_while_out=shown(frozen.seen_while_out),
        unknown=frozen.unknown,
    )


def _out(db: Session, row: Stocktake) -> StocktakeOut:
    told = _collection(db, row)
    if row.frozen_result is not None:
        frozen = _still_out(db, _withholding(db, row, StocktakeFrozen.model_validate_json(row.frozen_result)))
    else:
        frozen = _live(db, row, told)
    return StocktakeOut(
        id=row.id,
        location=row.location,
        collection=_named(told),
        started_at=row.started_at,
        closed_at=row.closed_at,
        report=_report(frozen),
    )


def _append(db: Session, row: Stocktake, payload: StocktakeSightingsIn) -> StocktakeSightingsOut:
    """Add the batch's sightings this stocktake has not had, by `client_id`, and commit.

    A repeat within the batch or of an earlier push adds nothing, so a device
    that never heard the answer can push the same batch again. `_hold_open`
    first, so two pushes of one batch at once run in turn and the second adds
    nothing rather than meeting the unique index.
    """
    _hold_open(db, row)
    ids = {sighting.client_id for sighting in payload.sightings}
    had = set(
        db.scalars(
            select(StocktakeSighting.client_id).where(
                StocktakeSighting.stocktake_id == row.id, StocktakeSighting.client_id.in_(ids)
            )
        )
    )
    fresh = {sighting.client_id: sighting for sighting in payload.sightings if sighting.client_id not in had}
    held = _held(db, row)
    if held + len(fresh) > SIGHTINGS_MAX:
        raise HTTPException(
            status_code=409,
            detail={"message": f"A stocktake holds at most {SIGHTINGS_MAX} scans.", "code": FULL},
        )
    db.add_all(
        StocktakeSighting(stocktake_id=row.id, code=s.scanned, client_id=s.client_id, seen_at=s.seen_at)
        for s in fresh.values()
    )
    _stamp_labelled(db, row, {s.scanned for s in fresh.values()})
    db.commit()
    return StocktakeSightingsOut(id=row.id, sightings=held + len(fresh), added=len(fresh))


def _tick(db: Session, row: Stocktake, payload: StocktakeTickIn) -> StocktakeSightingsOut:
    """Store the copy the walker chose as a search sighting of its number, numbering it first.

    Every refusal comes before the writes to `books`, so a refused tick
    numbers nothing and stamps nothing seen. A `client_id` the stocktake holds adds nothing, as a
    pushed scan does. 404 for a copy this stocktake cannot see or a file.
    """
    _hold_open(db, row)
    held = _held(db, row)
    had = select(StocktakeSighting.id).where(
        StocktakeSighting.stocktake_id == row.id, StocktakeSighting.client_id == payload.client_id
    )
    if db.scalar(had) is not None:
        return StocktakeSightingsOut(id=row.id, sightings=held, added=0)
    copy = _tickable(db, row, payload.book_id)
    if held >= SIGHTINGS_MAX:
        raise HTTPException(
            status_code=409,
            detail={"message": f"A stocktake holds at most {SIGHTINGS_MAX} scans.", "code": FULL},
        )
    numbered = copy.take_accession()
    if copy.accession is None:
        detail = {"message": "This copy's id is past what an accession number holds.", "code": UNNUMBERED}
        raise HTTPException(status_code=409, detail=detail)
    _refuse_a_taken_number(db)
    now = _now()
    if numbered:
        printing.queue_labels(db, [copy.id], now)
    # A tick names exactly this copy, so it is seen now (ticket 866).
    copy.last_seen_at = now
    db.add(
        StocktakeSighting(
            stocktake_id=row.id,
            code=copy.accession,
            client_id=payload.client_id,
            seen_at=payload.seen_at,
            by_search=True,
        )
    )
    db.commit()
    return StocktakeSightingsOut(id=row.id, sightings=held + 1, added=1)


def _tickable(db: Session, row: Stocktake, book_id: int) -> Book:
    """The copy a tick names: 404 for one this stocktake cannot see or a file,
    409 `not_owned` for one the library does not own.

    **A licensed ebook answers the 409 although it is a file** (ticket 896): it
    is refused for what it is, as at every lending door, rather than hidden
    the way a member's own file is.
    """
    copy = _shelf(db, row).where(Book.id == book_id).first(load=Loading.PHYSICAL)
    licensed = copy is not None and copy.ownership == OwnershipStatus.LICENSED
    if copy is None or (lending.is_requested_not_lent(copy) and not licensed):
        raise HTTPException(status_code=404, detail="Book not found")
    if copy.ownership != OwnershipStatus.OWNED:
        detail = {"message": "Only a copy the library owns can be ticked.", "code": NOT_OWNED}
        raise HTTPException(status_code=409, detail=detail)
    return copy


def _refuse_a_taken_number(db: Session) -> None:
    """A 409, with nothing written, where the number just minted is another row's.

    A merge can move an owned copy's number onto the row that wins it
    (`folding._take_the_losers_label`), and an id a rebuild reused then mints
    that number again. **Asked of the unique index by a flush rather than by a
    query**, as `routers.books._refuse_a_taken_existing_number` asks it, since
    a query would read every Book past the Shelf. Without it the index answers
    a 500. The upgrade `e830f2c6b9a3` and the bulk action leave such a copy
    unnumbered too.
    """
    try:
        db.flush()
    except IntegrityError as taken:
        db.rollback()
        detail = {"message": "Another copy already carries the number this copy takes.", "code": UNNUMBERED}
        raise HTTPException(status_code=409, detail=detail) from taken


def _freeze(db: Session, row: Stocktake, by_user_id: int) -> None:
    """Freeze the report as it stands, forget the scans and commit; 409 when it closed meanwhile.

    A copy seen while out whose loan is claimed returned comes back at the
    close (owner, Q189 of ticket 844), when the sighting named that very copy
    (`stocktaking.proves_it_is_back`): an ISBN scan proves nothing of which
    copy. Only the loan the walk saw it out on comes back (ticket 866), never
    one opened since. The report keeps it under seen while out, which is what
    was found.

    **A copy an ISBN scan accounted for is stamped last seen here** (ticket
    866): which of a title's copies the scan saw is decided only by
    reconciling the whole walk. A label or a tick stamped its copy when it was
    scanned (`_stamp_labelled`, `_tick`). One an ISBN guessed onto a copy
    recorded out is not stamped at all, for Q189's reason: the copy scanned may
    be a second one misfiled here.
    """
    _hold_open(db, row)
    found, live = _reconciled(db, row, _collection(db, row))
    now = _now()
    row.frozen_result = live.model_dump_json()
    row.closed_at = now
    _stamp_seen(db, row, found, now)
    # The loan the walk saw, by its id, as "Return it now" takes it: one opened
    # since the walk began carries none (`_reconciled`), so a claim on it is not
    # returned on a sighting that may predate the loan. Read by the copy, never
    # by whichever loan is open now, which would return that later loan.
    seen = {copy.book_id: copy.loan_id for copy in live.seen_while_out if copy.loan_id is not None}
    for loan in Loans.open_on(db, list(seen)).values():
        if loan.id == seen[loan.book_id]:
            _return_a_claim(db, loan, now, by_user_id)
    db.query(StocktakeSighting).filter(StocktakeSighting.stocktake_id == row.id).delete()
    db.commit()


def _stamp_seen(db: Session, row: Stocktake, found: Reconciliation, now: datetime) -> None:
    """Stamp `now` as last seen on each copy an ISBN scan accounted for on the
    shelf, where expected or elsewhere, and never on one recorded out.

    Read through the walk's own Shelf, as every copy `found` names was, so a
    copy hidden between the read and this write is stamped by nobody.
    """
    guessed = {book_id for book_id, match in found.matched.items() if match is StocktakeMatch.ISBN}
    seen = guessed - found.seen_while_out
    if not seen:
        return
    for book in _shelf(db, row).where(Book.id.in_(seen)).all():
        book.last_seen_at = now


def _stamp_labelled(db: Session, row: Stocktake, codes: set[str]) -> None:
    """Stamp now as last seen on each copy a label among `codes` names alone (ticket 866).

    The owner's "every stocktake scan" (Q399): a label or an existing number
    names exactly its copy, so the scan is the sighting, whether the walk
    closes or not. An ISBN names a title and is stamped at the close
    (`_stamp_seen`). A label naming two copies, one's accession being the
    other's existing number, stamps neither, now or at the close: which one
    the walk saw is a guess. Through the walk's own Shelf, so a station's walk names,
    and stamps, none of a member's private copies.
    """
    labels = {code for code in codes if accession.classify(code) != "isbn"}
    if not labels:
        return
    now = _now()
    for named in _resolved(_shelf(db, row), labels).values():
        if len(named) == 1:
            named[0].last_seen_at = now


def _return_a_claim(db: Session, loan: Loan, now: datetime, by_user_id: int) -> None:
    """Return this loan seen on the shelf if it is claimed, as the desk would,
    its late days counted to the claim (`fees.freeze`); else leave it. A loan
    another request closed meanwhile is left too.

    The claim is read after `hold_open` refreshes the row: read before, a
    withdrawal committed between would be returned anyway, without the proof
    and charged as though never claimed."""
    with contextlib.suppress(lending.AlreadyClosed):
        lending.hold_open(db, loan)
        if loan.claimed_returned_at is None:
            return
        # Frozen before the return, as `routers/loans.desk_return` says why.
        fees.freeze(db, loan, now)
        circulation.suspend(db, loan, now)
        # The stocktake keeps its door even on a station's session, where
        # `routers/loans._door` would say station; `give_back` still counts it
        # at that station, so CIR8 reads a stocktake and DEV3 the station.
        lending.give_back(db, loan, now, LoanDoor.STOCKTAKE, by_user_id=by_user_id)
        lending.capture(db, loan.book, now, library_today=circulation.library_today(db, now))


def _open_count(db: Session, viewer_id: int) -> int:
    query = select(func.count()).where(
        Stocktake.started_by_user_id == viewer_id, Stocktake.closed_at.is_(None)
    )
    return db.scalar(query) or 0


def _refuse_an_untold_collection(db: Session, payload: StocktakeIn, viewer_id: int) -> None:
    """400 where the walk names a collection this member may not be told of, or none exists.

    One answer for both, `routers.books`' for a collection id it refuses:
    a distinct one would confirm a restricted shelf by its id (owner, Q14).
    """
    if payload.collection_id is None:
        return
    if Shelving.seen_by(db, viewer_id).resolve(payload.collection_id) is None:
        raise HTTPException(status_code=400, detail="No such collection")


@router.get("", response_model=list[StocktakeStartedOut])
@station_route
def list_open_stocktakes(
    db: DbSession,
    current_user: CurrentUser,
    # unbounded ok: set by `get_current_user` from a station row, never by the caller.
    station: Annotated[int | None, Depends(enrolled_station)],
) -> list[StocktakeStartedOut]:
    """The caller's open stocktakes, oldest first, so a device that lost an id resumes or closes it.

    A station lists only those a station started, as it reads only those.
    """
    query = select(Stocktake).where(
        Stocktake.started_by_user_id == current_user.id, Stocktake.closed_at.is_(None)
    )
    if station is not None:
        query = query.where(Stocktake.at_station.is_(True))
    rows = db.scalars(query.order_by(Stocktake.started_at, Stocktake.id))
    shelving = Shelving.seen_by(db, current_user.id)
    return [
        StocktakeStartedOut(
            id=row.id,
            location=row.location,
            collection=_named(_collection(db, row, shelving)),
            started_at=row.started_at,
        )
        for row in rows
    ]


@router.post("", response_model=StocktakeOut, status_code=status.HTTP_201_CREATED)
@station_route
def start_stocktake(
    payload: StocktakeIn,
    db: DbSession,
    current_user: CurrentUser,
    # unbounded ok: set by `get_current_user` from a station row, never by the caller.
    station: Annotated[int | None, Depends(enrolled_station)],
) -> StocktakeOut:
    """Start walking a location, or a collection.

    Its report lists every copy expected there as missing until seen.

    400 for a collection the caller may not be told of, as for an id no row
    carries, so a member cannot learn a restricted shelf exists by starting a
    walk of it. 409 when the member already holds `OPEN_MAX` open, stations
    included.
    """
    if _open_count(db, current_user.id) >= OPEN_MAX:
        raise HTTPException(
            status_code=409, detail=f"At most {OPEN_MAX} stocktakes stay open at once. Close one first."
        )
    _refuse_an_untold_collection(db, payload, current_user.id)
    row = Stocktake(
        started_by_user_id=current_user.id,
        location=payload.location,
        collection_id=payload.collection_id,
        at_station=station is not None,
    )
    db.add(row)
    db.commit()
    return _out(db, row)


@router.post("/{stocktake_id}/sightings", response_model=StocktakeSightingsOut)
@refuses(404)
@station_route
def add_sightings(
    stocktake_id: RowId,
    payload: StocktakeSightingsIn,
    db: DbSession,
    current_user: CurrentUser,
    # unbounded ok: set by `get_current_user` from a station row, never by the caller.
    station: Annotated[int | None, Depends(enrolled_station)],
) -> StocktakeSightingsOut:
    """Record a batch of scans, idempotent on each `client_id`, and say how many it added.

    The report is not answered here: a walk pushes a scan at a time, and
    each push would reconcile the whole shelf. 409 once the stocktake is
    closed, or when the batch would take it past `SIGHTINGS_MAX`.
    """
    return _append(db, _own(db, stocktake_id, current_user.id, station), payload)


@router.get("/{stocktake_id}", response_model=StocktakeOut)
@refuses(404)
@station_route
def get_stocktake(
    stocktake_id: RowId,
    db: DbSession,
    current_user: CurrentUser,
    # unbounded ok: set by `get_current_user` from a station row, never by the caller.
    station: Annotated[int | None, Depends(enrolled_station)],
) -> StocktakeOut:
    """The stocktake and its report: as the catalogue stands while open, as it stood at close once closed.

    A closed report leaves out a copy its starter can no longer see.
    """
    return _out(db, _own(db, stocktake_id, current_user.id, station))


@router.get("/{stocktake_id}/copies", response_model=list[StocktakeCandidateOut])
@refuses(404)
@station_route
def search_stocktake_copies(
    stocktake_id: RowId,
    q: Annotated[
        str, Query(min_length=2, max_length=200, description="Title, author, ISBN or contents note")
    ],
    db: DbSession,
    current_user: CurrentUser,
    # unbounded ok: set by `get_current_user` from a station row, never by the caller.
    station: Annotated[int | None, Depends(enrolled_station)],
) -> list[StocktakeCandidateOut]:
    """The copies this stocktake may see matching `q`, for ticking a copy that carries no code (ticket 830).

    At most `CANDIDATES_MAX` owned copies, by title, each with its number and
    where it is recorded, so the walker chooses the exact copy. A station's
    stocktake searches without the member's private copies, as it reads.
    """
    return _candidates(_shelf(db, _own(db, stocktake_id, current_user.id, station)), q)


@router.post("/{stocktake_id}/ticks", response_model=StocktakeSightingsOut)
@refuses(404)
@station_route
def tick_stocktake_copy(
    stocktake_id: RowId,
    payload: StocktakeTickIn,
    db: DbSession,
    current_user: CurrentUser,
    # unbounded ok: set by `get_current_user` from a station row, never by the caller.
    station: Annotated[int | None, Depends(enrolled_station)],
) -> StocktakeSightingsOut:
    """Tick a copy chosen from a search as seen here; the report marks it found by search (ticket 830).

    An owned copy without an accession number is numbered, so it scans on the
    next walk (owner, Q98). 409 for a copy that is not owned, one whose id no
    number can hold or whose number another copy carries, a closed stocktake,
    or one at `SIGHTINGS_MAX`.
    """
    return _tick(db, _own(db, stocktake_id, current_user.id, station), payload)


@router.post("/{stocktake_id}/close", response_model=StocktakeOut)
@refuses(404)
@station_route
def close_stocktake(
    stocktake_id: RowId,
    db: DbSession,
    current_user: CurrentUser,
    # unbounded ok: set by `get_current_user` from a station row, never by the caller.
    station: Annotated[int | None, Depends(enrolled_station)],
) -> StocktakeOut:
    """Freeze the report as it stands and forget the scans (owner, Q4 of ticket 26).

    409 when it is already closed.
    """
    row = _own(db, stocktake_id, current_user.id, station)
    _freeze(db, row, current_user.id)
    return _out(db, row)


def _filing_into(db: Session, row: Stocktake) -> Collection:
    """The collection an open walk files into, or the refusal.

    409 on a closed walk, on a walk of a location, which files through the bulk
    shelf write, and on one of a collection its starter may no longer be told
    of, which answers as a location walk does so it confirms nothing. Who may
    file into a marked one is the bulk write's to refuse, as at every door.
    """
    if row.closed_at is not None:
        raise HTTPException(status_code=409, detail=_CLOSED)
    told = _collection(db, row)
    if told is None:
        raise HTTPException(status_code=409, detail="This walk files into no collection")
    return told


@router.post("/{stocktake_id}/file", response_model=BulkResult)
@refuses(403, 404)
def shelve_into_the_collection(
    stocktake_id: RowId,
    payload: StocktakeFileIn,
    db: DbSession,
    current_user: CurrentUser,
) -> BulkResult:
    """File copies an open walk of a collection saw into that collection (owner, Q263 of ticket 824).

    The library's bulk filing, with its permission walk and its refusals, once
    `_filing_into` lets this walk file at all. A non admin filing into a
    marked collection meets the bulk write's 403, the one every book
    door answers (owner, Q263 and Q266). Not a station's route: a joined
    station makes no bulk write.
    """
    told = _filing_into(db, _own(db, stocktake_id, current_user.id, None))
    filing = BulkRequest(action=BulkAction.SET_COLLECTION, book_ids=payload.book_ids, value=told.id)
    return books.bulk_action(filing, db, current_user)
