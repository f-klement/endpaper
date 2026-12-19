"""Applying a parsed export to a Library: the half of importing that writes.

`csv_import.py` is the other half and is deliberately pure: `decode`,
`sniff_delimiter`, `build_mapping`, `parse` and the small matchers, no session
and no writes. It was extracted so it could be tested, and that was right.

What was left behind was everything the database knows about applying the
result, sitting in a route handler: the catalogue index, the matching, the
gap filling, the tag invention, the reading record and the review. **The pure
functions were extracted so they could be tested, and the failures that matter
were in the calling code left behind**, which is the same sentence
`authorship.py` was written under and the same shape.

So this module owns the application. `csv_import.py` is unchanged, still pure,
still the implementation underneath.

## The interface

    run = Import.for_member(db, member.id)
    result = run.apply(parsed, create_missing=False, apply_tags=False)

`for_member` mirrors `Shelf.seen_by` and `Authorship.seen_by`: an import reads
the catalogue as one Member sees it and writes only that Member's reading
records, so the viewer is fixed at construction rather than threaded through.

## What a caller must still know, because it cannot be moved here

**The handler stays `def`, never `async def`.** Everything below blocks:
SQLAlchemy has no async here. An `async` handler runs on the event loop, so a
running import stops the whole application answering. Measured on a 3000 row
file: `GET /api/books` went from 7ms to **14.4 seconds**, and exactly one such
request completed for the duration. FastAPI runs a `def` handler in a
threadpool instead. This module cannot enforce that, so it is said here and at
the handler.

## The rule that is not about performance

**A row whose ISBN only Books this Member cannot see hold is a row like any
other.** One ISBN is one Book among the Books a Member can see (owner, Q212
narrowed by Q222; the add door's rule, `docs/data-model.md`, *Copies*), so
`recognition` answers it `Unknown` and the import creates the Member's own
Book. No count, title or answer differs from a row nobody holds, which is
what the 404-not-403 rule asks: nothing here says whether a Book with this
ISBN exists in this house.
"""

import logging
import re
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, time
from itertools import chain, repeat
from typing import Any, Final, NewType, cast

import annotated_types
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, object_session

import accession
import book_columns
import csv_import
import digital_loans
import evidence
import logs
import marc
import pending_headings
import printing
import recognition
import settings_store
import tags
import tallies
from catalogue import Heading, Link, Record
from database import hold_book_ceilings
from enums import BookFormat, OwnershipStatus, ReadStatus, RecordOrigin, RecordSetLoadKind
from errors import MetAnotherChange
from models import (
    BOOK_COLUMNS,
    MAX_ONLINE_LINKS_PER_BOOK,
    RECORD_SET_KEY_MAX,
    Book,
    Harvest,
    ImportBatch,
    Note,
    OnlineLink,
    RecordSetLoad,
)
from reading import Reading, Records
from schemas import ImportResultOut
from schemas.book import BookCreate, admits_a_container
from shelf import Shelf, describes_beyond_its_adder

logger = logging.getLogger("endpaper.importing")

#: How many unmatched titles come back in the response, and separately how
#: many titles found in the trash and how many two Books answered.
#:
#: A 5000 book export with nothing matching would otherwise return a response
#: larger than the file that produced it.
MAX_UNMATCHED_REPORTED = 50


@dataclass
class _CatalogueIndex:
    """What a reading history import reads once rather than per row.

    Three lookups happen per row and each was its own query: the Book, this
    Member's reading status, and whether they already have a note on it. That
    is fine for one row and is 25,000 statements for a Goodreads export.
    Measured before this existed: a 5000 row file cost **25,001 statements and
    61 seconds**, and profiling put only about 15% of that in SQLite. The rest
    was SQLAlchemy compiling the same three queries five thousand times each.

    **It does not make the per row cost zero, and does not claim to.** A matched
    row still issues one `db.get`, because that is the lookup that has to return
    a live object rather than an id.

    What is measured here rather than inherited: `tests/test_importing.py`
    counts **SELECTs** and finds **one per extra matched row**. The 25,001
    figure above is the original profile and counted every statement, writes
    included, so the two are not the same unit and no total is derived from
    them here. The claim this module makes is the slope, and the slope is one.

    Which Book a row is belongs to `books`, which `recognition` builds.
    """

    books: recognition.Index
    statuses: Records
    notes: set[int]

    @classmethod
    def build(cls, db: Session, user_id: int) -> _CatalogueIndex:
        return cls(
            books=recognition.Index.build(db, user_id, recognition.Source.READING_HISTORY),
            # The Member's whole reading record rather than the matched Books':
            # which Books a 5,000 row file will match is not known until it has
            # been walked, and per row would be one SELECT per line.
            statuses=Reading.by(db, user_id).everything(),
            notes={book_id for (book_id,) in db.query(Note.book_id).filter(Note.user_id == user_id)},
        )


@dataclass(frozen=True, slots=True)
class _FurtherCopy:
    """The answer for a further copy of the Book with `book_id`, which this run
    has already settled: an item of a migrated record past the first
    (`_Copies`)."""

    book_id: int


def _settle_one(
    answer: recognition.Answer | _FurtherCopy,
    tally: _Tally,
    *,
    load: Callable[[int], Book],
    unmatched_title: str,
    create: Callable[[], Book],
    fill_gaps: Callable[[Book], bool | None],
    create_missing: bool,
) -> Book | None:
    """One row, once `recognition` has answered which Book it is.

    **Every importer creates through this function and has no other path to the
    database**, which is what the three hand written copies could not give: a
    fourth importer that writes the refusal itself, or forgets to, cannot add a
    Book at all. `tests/test_importing.py::TestEveryImporterCreatesThroughTheSpine`
    derives the importers from the module rather than listing them, and states
    what that derivation cannot see.

    Returns the Book a per importer tail runs on, or None when the row is
    done. **None means done, not "was not created"**: the refused row and the
    unmatched row both end here, and a caller that carried on would run its
    tail on a row this function declined to act on.

    | answer | with `create_missing` | without |
    |---|---|---|
    | `Seen` | matched, gaps filled | the same |
    | `Unknown` | created | listed unmatched |
    | `Tied` | listed as ambiguous, nothing created | the same |
    | `InTrash` | listed in the trash, nothing written | the same |
    | `_FurtherCopy` | another copy built, counted nowhere | the same |

    A `Seen` Book's id is recorded before it is loaded, so that a Book deleted
    since the index was read is found by `_a_vanished_match_met_another_change`
    wherever the import then fails on it, this load included.

    **`InTrash` writes nothing rather than purging and creating** as the add
    door does. Listing the row is the owner's ruling of 2026-10-17; not
    purging is this module's own reason: the trash view holds other Members'
    public Books too, and a bulk import that purged would destroy one. It holds
    for the CSV, OPDS and MARC importers only. The Calibre library and store
    imports run in the browser and post each Book to the add door, which
    purges the trashed holders and creates only when the caller added every
    one, an admin included, and otherwise answers 409 `in_trash`, as this
    listing does. An admin's exception for a Book nobody added is for the two
    purge routes, not the door. Its title
    is listed because the Member can already see that Book in their trash.

    What stays with each importer, because each difference has a reason:

    * **what `unmatched_title` is spelled from.** Three spellings over three
      sources, and only one of them is behavioural: `OpdsImport` refuses a
      missing title before the match because its own constructor path nulls an
      over wide one, `csv_import` has already dropped such a row, and the MARC
      caller's `or ""` is a type level belt no uploaded file reaches. Each call
      site says which it is.
    * **which columns the gap fill writes**, and every `_create` body.
    * **the tail**, and where it sits relative to the gap fill.
    """
    match answer:
        case _FurtherCopy(book_id=book_id):
            return _settle_further(book_id, tally, create)
        case recognition.Seen(book_id=book_id):
            return _settle_seen(book_id, tally, load=load, fill_gaps=fill_gaps)
        case recognition.InTrash() | recognition.Tied():
            _list_unsettled(answer, tally, unmatched_title)
            return None
        case recognition.Unknown() if create_missing:
            created = create()
            tally.created += 1
            tally.created_ids.add(created.id)
            return created

    _report_title(tally.unmatched, unmatched_title)
    return None


def _settle_further(book_id: int, tally: _Tally, create: Callable[[], Book]) -> Book:
    """`_settle_one`'s `_FurtherCopy` row: another copy of a Book this run settled.

    **Refused unless this run created or loaded that Book**, so the refusal the
    spine exists for has already run on it: a further copy shares its instance
    and its privacy, and a copy of a Book the run never settled would put a
    Book on a description the Member was never shown. Not counted as created,
    since the report counts it among the copies.
    """
    if book_id not in tally.created_ids and book_id not in tally.loaded:
        raise ValueError(f"Book {book_id} was not settled by this import")
    return create()


def _list_unsettled(answer: recognition.InTrash | recognition.Tied, tally: _Tally, title: str) -> None:
    """`_settle_one`'s two rows listed with nothing written: a Book in the
    trash, and a row matching more than one Book."""
    if isinstance(answer, recognition.InTrash):
        tally.in_trash += 1
        _report_title(tally.in_trash_titles, title)
    else:
        tally.ambiguous += 1
        _report_title(tally.ambiguous_titles, title)


def _settle_seen(
    book_id: int, tally: _Tally, *, load: Callable[[int], Book], fill_gaps: Callable[[Book], bool | None]
) -> Book:
    """`_settle_one`'s `Seen` row: the matched Book, loaded and gap filled.

    `fill_gaps` answers whether the shared description kept back a value the
    file would have filled (`_kept_back`), which the report counts.
    """
    # Before the load, because the load is the first place a Book
    # deleted since the index was read can fail. Not re-resolved under
    # a lock here: that is a statement and a lock on every matched row
    # of every import (`docs/decisions.md`, the deadlock 409).
    if book_id not in tally.created_ids:
        tally.loaded.add(book_id)
    book = load(book_id)
    tally.matched += 1
    if fill_gaps(book):
        tally.descriptions_withheld += 1
    return book


def _report_title(titles: list[str], title: str) -> None:
    """List one row's title in a report, up to `MAX_UNMATCHED_REPORTED`.

    The one home of the ceiling `_Tally` leaves to its caller: past it the
    row is still counted, only no longer named.
    """
    if len(titles) < MAX_UNMATCHED_REPORTED:
        titles.append(title)


@contextmanager
def _import_job(kind: str, member_id: int) -> Iterator[None]:
    """A `logs.job` of `kind`, acting as `member_id`, so every record one run writes
    carries its own id beside the request's."""
    with logs.job(kind):
        logs.bind_member(member_id)
        yield


def _completed(result: ImportResultOut) -> ImportResultOut:
    """`result`, once its run is logged by counts. Never by a title: the result names the
    rows it could not place, and those are the member's."""
    logger.info(
        "Applied an import: %d read, %d matched, %d created",
        result.rows_read,
        result.matched,
        result.created,
        extra=logs.event(
            "import.completed",
            rows_read=result.rows_read,
            matched=result.matched,
            created=result.created,
            statuses_updated=result.statuses_updated,
            skipped=result.skipped,
            in_trash=result.in_trash,
            ambiguous=result.ambiguous,
        ),
    )
    return result


class _Batch:
    """The `import_batches` row a file import stamps on each Book it creates.

    Written with the first Book, so an import that only matched leaves no row
    (`models.ImportBatch`), and inside the import's one commit, so a failed
    import leaves none either.
    """

    __slots__ = ("_db", "_origin", "_row", "_run_by")

    def __init__(self, db: Session, origin: RecordOrigin, run_by: int) -> None:
        self._db = db
        self._origin = origin
        self._run_by = run_by
        self._row: ImportBatch | None = None

    def stamp(self, book: Book) -> None:
        """Name the batch on `book` and count it. Called before `book` is flushed."""
        if self._row is None:
            self._row = ImportBatch(origin=self._origin, run_by_user_id=self._run_by, books_added=0)
            self._db.add(self._row)
            self._db.flush()
        book.import_batch_id = self._row.id
        self._row.books_added += 1


class Import:
    """One parsed export, applied to the Library as one Member.

    Immutable in the sense that matters: the viewer is fixed at construction
    and no method takes another, so nothing can write one Member's reading
    record while reading another's shelf.
    """

    __slots__ = ("_batch", "_db", "_member_id")

    def __init__(self, db: Session, member_id: int) -> None:
        self._db = db
        self._member_id = member_id
        self._batch = _Batch(db, RecordOrigin.CSV_IMPORT, member_id)

    @classmethod
    def for_member(cls, db: Session, member_id: int) -> Import:
        """An import run as this Member.

        Named like `Shelf.seen_by` and `Authorship.seen_by`, and for the same
        reason: everything read is what this Member may see, and everything
        personal that is written is theirs.
        """
        return cls(db, member_id)

    def apply(
        self,
        parsed: csv_import.ParsedFile,
        *,
        create_missing: bool = False,
        apply_tags: bool = False,
    ) -> ImportResultOut:
        """`_apply` inside an `import.csv` job."""
        with _import_job("import.csv", self._member_id):
            return _completed(self._apply(parsed, create_missing=create_missing, apply_tags=apply_tags))

    def _apply(
        self,
        parsed: csv_import.ParsedFile,
        *,
        create_missing: bool,
        apply_tags: bool,
    ) -> ImportResultOut:
        """Apply every row, and report what happened.

        Commits once at the end. A row that cannot be acted on is counted and
        skipped rather than raising, because one bad row in a five thousand row
        export must not throw the other four thousand nine hundred away.

        Statuses are **personal**: this only ever writes the importing Member's
        own `user_books` rows. Importing your shelves does not change what
        anyone else has read, and two Members can import their own exports
        without fighting over the same Books.
        """
        index = _CatalogueIndex.build(self._db, self._member_id)
        tally = _Tally()
        # Built whether or not tags are wanted, because nothing behind it reads
        # until it is asked: the branch this replaced existed only to keep the
        # query off an import that applies no tags.
        naming = tags.Naming.for_member(self._db, self._member_id, budget=tags.MAX_NEW_TAGS_PER_IMPORT)

        with _a_vanished_match_met_another_change(self._db, self._member_id, tally):
            copies = _Copies(self._db, self._member_id, self._batch.stamp, tally)
            library = settings_store.library_mode(self._db)
            for row in parsed.rows:
                created_before = tally.created
                book = self._apply_one(row, index, tally, naming, create_missing, apply_tags)
                copies.add(book, row_items(row, library=library), created=tally.created > created_before)
            copies.queue_labels()
            self._db.commit()

        return ImportResultOut(
            rows_read=len(parsed.rows),
            matched=tally.matched,
            created=tally.created,
            statuses_updated=tally.updated,
            skipped=parsed.skipped,
            # Passed through rather than folded into `skipped`: a row the
            # file itself marked as gone is read off the member's own upload
            # and says nothing about what this deployment holds, so it is
            # counted in the open. See `csv_import.ParsedFile.excluded`.
            excluded=parsed.excluded,
            tags_dropped=tally.tags_dropped,
            unmatched_titles=tally.unmatched,
            in_trash=tally.in_trash,
            in_trash_titles=tally.in_trash_titles,
            ambiguous=tally.ambiguous,
            ambiguous_titles=tally.ambiguous_titles,
            descriptions_withheld=tally.descriptions_withheld,
            copies_added=tally.copies_added,
            copies_refused=tally.copies_refused,
            copies_refused_barcodes=tally.copies_refused_barcodes,
            copies_not_added=tally.copies_not_added,
            copies_withheld=tally.copies_withheld,
            copies_over_the_cap=tally.copies_over_the_cap,
            barcodes_dropped=tally.barcodes_dropped,
            dropped_barcodes=tally.dropped_barcodes,
        )

    def _apply_one(
        self,
        row: csv_import.ImportRow,
        index: _CatalogueIndex,
        tally: _Tally,
        naming: tags.Naming,
        create_missing: bool,
        apply_tags: bool,
    ) -> Book | None:
        """One row: match it, maybe create it, then write what is personal.

        Answers the Book it settled on, which `_Copies` makes the row's copy of.
        """
        book = _settle_one(
            index.books.recognise(title=row.title, author=row.author, isbn=row.isbn),
            tally,
            load=lambda book_id: self._db.get_one(Book, book_id),
            unmatched_title=row.title,
            create=lambda: self._create(row, index),
            fill_gaps=lambda matched: _fill_gaps(matched, row),
            create_missing=create_missing,
        )
        if book is None:
            return None

        if apply_tags and row.tags:
            tally.tags_dropped += self._apply_tags(book, row.tags, naming)

        if self._apply_reading_record(index, book_id=book.id, row=row):
            tally.updated += 1

        if row.notes:
            self._keep_review(index, book_id=book.id, text=row.notes)
        return book

    def _create(self, row: csv_import.ImportRow, index: _CatalogueIndex) -> Book:
        """Add a Book the export lists and the catalogue does not have.

        **No cover is fetched here, and that is deliberate.** Every other add
        path stores one on the way in (`routers/books._store_cover`); this one
        runs over thousands of rows inside a single request, and a fetch per
        row would be thousands of round trips holding the request open until a
        proxy gives up on it. The Books arrive without covers and
        `POST /api/books/covers/backfill` fills them in afterwards,
        concurrently and in bounded batches, which is the same work without a
        request waiting on it.
        """
        book = Book(
            title=row.title,
            author=row.author,
            isbn=row.isbn,
            publisher=row.publisher,
            year=row.year,
            page_count=row.pages,
            format=row.format,
            added_by_user_id=self._member_id,
            # An export says what someone read, not what is on the shelf.
            # Marking these OWNED would assert something nobody checked, so
            # they arrive unverified and are confirmed in bulk afterwards.
            ownership=OwnershipStatus.UNKNOWN,
            record_origin=RecordOrigin.CSV_IMPORT,
            record_modified_here=False,
        )
        self._batch.stamp(book)
        self._db.add(book)
        self._db.flush()
        index.books.remember(book)
        return book

    def _apply_tags(self, book: Book, names: list[str], naming: tags.Naming) -> int:
        """Put the file's tags on the Book. How many names did not go on it.

        **Every rule this used to carry lives in `tags.py` now**, which is the
        point of that module: the fold, the ordering a case differing pair is
        resolved by, the normalisation, the truncation, both caps and, since
        the attach by name door, who a matched Tag may be handed to. This is
        the loop and nothing else, and what it must not do is reimplement any of
        them for the import's convenience.

        **The room check comes before the mint and is not the same check as
        `tags.attach`'s.** A Book already at its ceiling would otherwise spend
        the import's new tag budget on names it is then refused, so a later Book
        in the same file loses tags to one that could not carry them.

        Takes the Naming rather than a cache and a tally: the budget, the
        index and the viewer are spent and counted in one object instead of
        being threaded out of the caller and back in.

        **Four causes, one number, and the fold is the whole reason there is a
        number at all.** A name is not put on the Book when it normalises to
        nothing, when the mint budget is spent, when the Book is already at
        `MAX_TAGS_PER_BOOK`, and when the Tag it names is not this Member's to
        use. Reporting the fourth apart from the other three would answer
        "does a Tag by this name exist on a Book I cannot see" for every name
        in an upload at once, which is the channel the refusal exists to
        narrow.

        **The number counts what reached this loop, which is not what the file
        held**, and the difference is three things upstream of here:
        `csv_import.MAX_TAGS_PER_ROW` cuts a cell before it is parsed into a
        row, `_split_tags` drops a part that is only whitespace, and a row
        settled to no Book never reaches this at all. None of those is a
        refusal and none is counted; `ImportResultOut.tags_dropped` says so
        where a reader of the response meets it.

        **And the fold is a narrowing rather than a closure, stated because a
        published file must not imply otherwise.** A caller writes the file,
        so they control the first three: send one well formed name against an
        empty Book with budget to spare and the count reads the fourth
        directly. What the fold costs them is that they cannot read a batch,
        which is the same protection `tags.Naming` describes and the same
        residue.
        """
        dropped = 0
        for position, raw in enumerate(names):
            if not tags.room_on(book):
                # The rest of this row's cell goes with it, and every one of
                # those names is one the file asked for and did not get.
                # Counted off the position rather than the value, because a
                # cell may list one name twice and `list.index` would answer
                # for the first of them.
                dropped += len(names) - position
                break

            tag = naming.tag(raw)
            if tag is None:
                dropped += 1
                continue

            # False here is the ceiling, which `room_on` has already refused
            # above, so it is unreachable from this loop and the count does
            # not read it. `attach` keeps the check because it is what makes
            # the ceiling true of every writer, not only of this one.
            tags.attach(book, tag)

        return dropped

    def _keep_review(self, index: _CatalogueIndex, *, book_id: int, text: str) -> None:
        """Keep the review the export carried, as this Member's private note.

        The parser has been reading "My Review" all along and the import threw
        it away, which is the same waste the rating and the finish date used to
        be. A review is written by one Member about one Book, and `Note` is the
        row that is keyed that way, so it lands there rather than on the Book.

        **`is_private=True`, and the flag is the whole point of this line.**
        `private notes` is one of the header names a review is read from, so
        without it the column another app called private arrives under this
        Member's own name for everyone to read. `models.Note` says why
        authorship was not already the answer, and `docs/decisions.md` carries
        the owner's decision of 2026-09-06.

        **A note written here through the app is not private**, and that
        asymmetry is deliberate rather than an oversight: somebody typing into
        a shared library's note box can see the box is shared, and somebody
        handing over a CSV cannot see where each column lands.

        Skipped when this Member already has a note on the Book: an import is
        not a reason to append the same paragraph on every re-run. **So an
        earlier import's review stays as it was written, shared**, since
        nothing records that a note came from an import and this line will not
        run again for that Book. It is the Member's own note and they can
        delete it.
        """
        if book_id in index.notes:
            return
        self._db.add(
            Note(
                book_id=book_id,
                user_id=self._member_id,
                content=text[:5000],
                is_private=True,
            )
        )
        index.notes.add(book_id)

    def _apply_reading_record(
        self, index: _CatalogueIndex, *, book_id: int, row: csv_import.ImportRow
    ) -> bool:
        """Write this Member's status, rating and finish date. True if anything
        changed.

        Existing local values are never overwritten: somebody who has already
        rated a Book here has expressed a more recent opinion than an export
        taken from another service. The import fills gaps, on the same
        principle as metadata enrichment.
        """
        if _carries_nothing_personal(row):
            # A file that is a plain book list should not leave an "unread"
            # marker on every Book it touched.
            return False

        # Read before `open()`, because opening is what creates the row.
        changed = _changes_the_status(index.statuses, book_id, row)
        existing = index.statuses.open(book_id)

        if row.status is not None:
            existing.status = row.status

        if row.rating is not None and existing.rating is None:
            existing.rating = row.rating
            changed = True

        finished_at = _finish_to_fill(row, existing.finished_at)
        if finished_at is not None:
            existing.finished_at = finished_at
            changed = True
        return changed


def _finish_to_fill(row: csv_import.ImportRow, finished_at: datetime | None) -> datetime | None:
    """The finish date the row gives a record finished at `finished_at`, or None
    where it gives none: a stored date is never overwritten.

    Only for Books the export says were finished. A date on a currently-reading
    row would be a finish date for a Book nobody finished.
    """
    if row.status is ReadStatus.READ and row.date_read is not None and finished_at is None:
        return datetime.combine(row.date_read, time.min)
    return None


def _carries_nothing_personal(row: csv_import.ImportRow) -> bool:
    """Whether a row names no status, rating or finish date for its Member."""
    return row.status is None and row.rating is None and row.date_read is None


def _changes_the_status(statuses: Records, book_id: int, row: csv_import.ImportRow) -> bool:
    """Whether `Import._apply_reading_record` changes this Book's status record.

    A Book with no record is changed by getting one. One that had a record
    changes only if this row names a different status.

    **`status_of`, not `existing.status`.** A file carrying two rows for one
    Book (a rating on the first, a status on the second) leaves the first
    row's `open()` unflushed, and `find()` answers the second from the identity
    map, so nothing flushes in between: `status` is still None and
    `ReadStatus(None)` raises, taking the whole import down with it. So this is
    read before `open()`, because opening is what creates that row.
    """
    had_a_record = statuses.get(book_id) is not None
    current = statuses.status_of(book_id)
    return not had_a_record or (row.status is not None and current is not row.status)


@dataclass
class _Tally:
    """What one run has done so far.

    A value rather than six locals threaded through the row loop, which is what
    let the loop body move out of the handler at all.
    """

    matched: int = 0
    created: int = 0
    updated: int = 0
    in_trash: int = 0
    ambiguous: int = 0
    #: Records with nothing left to file them under. Only `OpdsImport` counts
    #: these: the other two importers get the number from their parser, which
    #: has already dropped a titleless row before this class is built.
    skipped_untitled: int = 0
    #: Tag names a run tried to put on a Book and did not. Four causes and
    #: one number, argued at `Import._apply_tags`, and **not** a count of what
    #: the source held: `csv_import.MAX_TAGS_PER_ROW` cuts the cell before this
    #: loop sees it. Only the CSV importer counts these, because it is the only
    #: one that reads tags at all.
    tags_dropped: int = 0
    #: Matched Books whose gap fill left a gap in the shared description that
    #: the file had a value for (`_kept_back`).
    descriptions_withheld: int = 0
    #: The file's items `_Copies` kept as copies, refused for a barcode another
    #: copy carries, left off a matched Book for carrying no number, left off a
    #: Book whose description is withheld (`_withheld`), and past the caps
    #: (`MAX_ITEMS_PER_RECORD`, `MAX_ITEMS_PER_FILE`).
    copies_added: int = 0
    copies_refused: int = 0
    copies_not_added: int = 0
    copies_withheld: int = 0
    copies_over_the_cap: int = 0
    #: Copies kept without the barcode the file gave, in a shape no copy may carry.
    barcodes_dropped: int = 0
    #: Capped at `MAX_UNMATCHED_REPORTED` by the caller, not here: this is a
    #: tally, and where the ceiling comes from is the report's business.
    unmatched: list[str] = field(default_factory=list)
    #: Capped the same way, at the same ceiling.
    in_trash_titles: list[str] = field(default_factory=list)
    #: Capped the same way, at the same ceiling.
    ambiguous_titles: list[str] = field(default_factory=list)
    #: Capped the same way, at the same ceiling: the file's own barcodes.
    copies_refused_barcodes: list[str] = field(default_factory=list)
    #: Capped the same way, at the same ceiling.
    dropped_barcodes: list[str] = field(default_factory=list)
    #: Every `Seen` Book a row loaded. **Only those**: a Book the Member could
    #: see when the index was read may be hidden from them since, and checking
    #: any other id the index holds would answer, as 409 against 500, whether
    #: some Book outside the Member's view was deleted.
    loaded: set[int] = field(default_factory=set)
    #: Every Book this run created. A later row naming one matches it, and it
    #: is kept out of `loaded`: a failure's rollback deletes it, so the check
    #: would find it gone and answer 409 to a failure every resend meets again.
    created_ids: set[int] = field(default_factory=set)


#: What an import raises on a matched Book that another transaction deleted
#: after the index was read, by where it meets the gone row: the load raises
#: `InvalidRequestError` (the MARC tail's `hold_book_ceilings` finds the row
#: gone first and raises `MetAnotherChange` itself); a gap fill's UPDATE at the flush raises
#: `StaleDataError`; a child row's INSERT raises a foreign key violation.
#: **Every `SQLAlchemyError` rather than those three**, because the last one's
#: type is the driver's choice: pg8000 raises 23503 as `ProgrammingError`, and
#: it is `database._a_refusal_is_raised_as_its_kind` that makes it
#: `IntegrityError`, so a list naming
#: `IntegrityError` holds only while that listener does. **Never `Exception`**:
#: a privacy refusal in `shelf.py` is a `ValueError` or a `TypeError`, which a
#: resend raises again.
_MEETING_A_GONE_ROW: Final = SQLAlchemyError


@contextmanager
def _a_vanished_match_met_another_change(db: Session, member_id: int, tally: _Tally) -> Iterator[None]:
    """Raise `errors.MetAnotherChange` where the import failed on a matched
    Book that is gone, and anything else unchanged.

    **Around the row loop and the commit together.** The session does not
    autoflush, so a default CSV import writes nothing until its commit, and a
    Book deleted after its row was loaded fails there rather than in the loop.

    **Decided by whether a loaded Book is gone, not by the exception**: an
    unrelated failure raises the same types, a deadlock among them, and is
    raised unchanged unless a loaded Book is gone. The check is one SELECT,
    after the rollback, and only on the failure path: an import that meets no
    race issues nothing more. A loaded Book that has since become invisible
    reads as gone, and the resend then creates the Member's own Book.

    An unrelated failure in the same import as a vanished match answers 409,
    and the resend, whose index no longer names the gone Book, meets it as a
    500 unless a Book it loaded vanishes too. A Book the import created is
    never checked (`_Tally.created_ids`), so it cannot make that 500 a 409.
    """
    try:
        yield
    except _MEETING_A_GONE_ROW as error:
        # First: on Postgres the failure aborted the transaction, so nothing
        # can be read in it, and the import commits nowhere else.
        db.rollback()
        if tally.loaded and _any_gone(db, member_id, tally.loaded):
            raise MetAnotherChange from error
        raise


def _any_gone(db: Session, member_id: int, book_ids: set[int]) -> bool:
    """Whether any of these Books is no longer on this Member's shelf."""
    present = Shelf.seen_by(db, member_id).where(Book.id.in_(book_ids)).count()
    return present < len(book_ids)


def _withheld(book: Book) -> frozenset[str]:
    """The columns a matched Book's gap fill may not write: the shared
    description, where the Book is private and its instance reaches beyond its
    adder (owner, Q207 and Q208).

    **A bulk door's refusal is a skip**: the file's values would otherwise
    fill gaps on a public sibling and go out through OAI and SRU, or show on
    another member's private copy. The item's own columns still fill; a MARC
    record's headings and links, which hang off the instance, are skipped
    whole (`MarcImport._apply_one`). Asked only for a private Book, so a public
    match costs nothing more.
    """
    db = object_session(book)
    if not book.is_private or db is None or not describes_beyond_its_adder(db, book):
        return frozenset()
    return frozenset(book_columns.DESCRIBED_BY_THE_INSTANCE)


def _kept_back(book: Book, values: dict[str, object], withheld: frozenset[str]) -> bool:
    """Whether `withheld` kept back a value the file would have filled.

    **A gap and a value, not the name alone.** A member re-importing the same
    file weekly would otherwise hear each week that a description was left as
    it was, long after its gaps were filled or where the values agree. Asked
    after the fill, which writes no withheld name, so the gaps are still there.
    """
    kept = {name: value for name, value in values.items() if name in withheld}
    return bool(evidence.would_fill(book, kept))


def _fill_gaps(book: Book, row: csv_import.ImportRow) -> bool:
    """Add what the export knows and the catalogue does not, answering whether
    the shared description kept back a value (`_kept_back`).

    Never overwrites. A Book already here was scanned from a real catalogue or
    typed by hand, and both outrank a CSV from another service, on the same
    principle as metadata enrichment. What counts as a gap is `evidence`'s.
    """
    withheld = _withheld(book)
    values: dict[str, object] = {
        "publisher": row.publisher,
        "year": row.year,
        "page_count": row.pages,
        "format": row.format,
    }
    evidence.fill_gaps(book, values, withheld=withheld)
    return _kept_back(book, values, withheld)


# ── MARC ──────────────────────────────────────────────────────────────────────
#
# A second reader on the same application. `csv_import.py` reads a service's
# export of somebody's shelf; `marc.py` reads a library's export of its
# catalogue. They meet here because everything below the parse is the same
# question: is this book already held, and if not, is it wanted.
#
# Three things differ, and each one is why this is not `apply` with a flag.
#
# **A MARC record carries a catalogue, not a reading history.** There is no
# status, no rating, no date read and no review, so nothing personal is
# written at all: a MARC import touches no `user_books` row. That is the whole
# reason the two paths do not share `_apply_one`, which exists to write them.
#
# **It carries classifications**, which a CSV never does. That is the field a
# cataloguer least wants to retype and the one this whole ticket turns on.
#
# **It matches on author and title together**, so a credited record never
# matches on its title alone; a record crediting nobody matches a Book crediting
# nobody by its title. See `identity.work_key`, and `recognition.Source.CATALOGUE`
# for the ladder.


#: A `Record` this Library has already held to its own bounds: what every
#: importer below reads, and what matching keys on.
#:
#: **A `NewType` rather than a second dataclass**, so the column names and their
#: types stay declared once, on `Record`. It is identity at runtime, so nothing
#: is copied and there is no third table of column names to drift against
#: `_MARC_RECORD_FIELDS` and the two ceiling tables.
#:
#: **What it buys is a signature that cannot take an unbounded record.** Without
#: it, "matching reads the bounded view, never the raw record" is a docstring
#: sentence with nothing behind it: handing the raw record to `recognise_stored`
#: behaves identically on every reachable path, because `within_bounds` is the
#: identity there, so no behavioural test could ever observe the mistake.
#:
#: **The type checker and the guard refuse different things, and only the guard
#: reaches a write site.** Measured: `mypy` refuses a plain `Record` where a
#: `Stored` is wanted, which is the whole of what the name buys, and it accepts
#: `Stored(record)` over a raw one, because a `NewType` call is a cast. **Neither
#: create path is checked at the write either, and the reason is the constructor
#: rather than how the kwargs are spelled**: `Book.__init__` is `(self, **kwargs)`,
#: contributed by SQLAlchemy's instrumentation, and the only mypy plugin configured
#: here is pydantic's, so `Book(cover_url=...)` is accepted whatever the value.
#: `OpdsImport._create` names its three fields outright and is no more checked than
#: the walk beside it. So what refuses a column this importer must not write is
#: `tests/test_importing.py::TestTheImporterReachesNoColumnOffItsOwnTuple`,
#: and what keeps the cast to one site is its arm on the mint. **That arm reads
#: this module only**, so a raw record laundered through `Stored` elsewhere
#: satisfies every signature below and is invisible to both instruments.
Stored = NewType("Stored", Record)


def stored_record(record: Record) -> Stored:
    """The record as this Library will store it, computed once.

    **Matching reads this, not the record**, which is a correctness fix rather
    than an optimisation: matching on the incoming value and storing the bounded
    one means the key a duplicate is looked up by is not the key that was stored,
    so the same record imported twice can fail to find itself. `Stored` is what
    makes that a signature rather than a sentence.

    **The `within_bounds` call no longer bounds anything, and is kept as belt.**
    Every producer builds its record through `Record.__init__`, so
    `catalogue.Record.__post_init__` has already held every scalar to
    `_TEXT_CEILINGS` or `_NUMBER_RANGES`, and the upload path has truncated the
    cut set in `Record.from_upload` before that. Measured over 86 (field, value,
    constructor) cases, values at each bound, one past it and far past it,
    through both constructors: this function differed from the record's own
    fields in 0 of them. It is weaker than the sample suggests: for all ten
    names the `catalogue` ceiling **equals** `min(column width, BookCreate
    MaxLen)` and each range equals the `Ge` and `Le`, so `within_bounds` is the
    identity over its whole reachable domain and no test driving a record end to
    end can tell it from `return value`.

    **What would make the second bound reachable**, stated so the belt is
    checkable rather than assumed: a `Record` that never ran `__post_init__`.
    That is an `object.__setattr__` outside `catalogue.py`'s own droppers, or a
    record built through `__new__`, `copy` or unpickling. Nothing does either
    today, **and that bypass is what observes this call**:
    `tests/test_importing.py::TestTheSecondBoundHasOneConstructibleBypass`
    pushes each of these columns past each side of its bound after construction,
    a ceiling and, where the bound is a range, a floor, and asserts the value
    that comes back rather than that something changed. Deleting that test leaves
    this line with nothing that would notice it stopping, which is the state this
    docstring described until 2026-09-19.

    **It answers the record itself where the belt altered nothing**, which is
    every reachable path, and that is a behaviour decision rather than a saving.
    `Record.with_scalars` re-runs `__post_init__`, whose droppers cover the **whole**
    record including `isbn`, which `_MARC_RECORD_FIELDS` excludes and which
    therefore reaches its column unbounded by this function. Rebuilding
    unconditionally turns a 40 character ISBN set past the constructor from
    verbatim into `None`: measured, and **nothing in the suite distinguishes the
    two answers**, which is what makes the unconditional spelling tempting and
    wrong to take here.

    **So an over wide ISBN on that bypass reaches its column when the belt altered
    nothing else, and comes back `None` when it altered anything**, because the
    rebuild re-runs the droppers over the whole record. Measured on the one
    constructible bypass, with a 550 character title and again with an out of range
    year: a field this function never walks answers differently depending on an
    unrelated neighbour. That conditionality is the sharper argument for a bound
    that drops rather than cuts, since a value whose fate depends on another column
    is worse than one that is consistently wrong.

    **It stays open on purpose, and it is mechanically closable**, which an earlier
    version of this paragraph denied: `isbn` could join `_MARC_RECORD_FIELDS`,
    `_gap_fields` would
    still drop it because `book_columns.WORK_DETAIL` holds neither it nor `title`,
    and the belt would cut rather than null it because its ceiling equals the
    column's. **The objection is the value, not the mechanism.**
    `catalogue._KEPT_WHOLE_ON_UPLOAD` already records that a cut ISBN is a
    different identifier, and this column is unique across the whole table and is
    this importer's primary match key, so a truncation invents a key that can
    collide with a row no catalogue ever named. Measured: a 40 character value
    cuts to 20 characters that `isbn.parse` refuses. Closing it therefore wants a
    bound that drops rather than cuts, and
    `tests/routers/test_imports_marc.py::TestAMatchedBookNeverGainsAnIsbn` carries
    an arm reading today's tuple that would have to be changed deliberately.

    **Where the belt did alter something, two bounds compose, and that is why
    the tables have to agree per name.** The rebuild re-runs `_drop_unstorable`,
    which **nulls** an over wide string where `within_bounds` **cuts** one. So a
    truncation survives the rebuild only while `min(column width, BookCreate
    MaxLen)` is no wider than `catalogue._TEXT_CEILINGS`, and a range survives
    only while the `Ge` and `Le` sit inside `catalogue._NUMBER_RANGES`. That
    equality was prose while this function returned a dict and never re-entered
    the constructor. It is load bearing now, so it has arms:
    `tests/test_importing.py::TestBothBoundsAgreeOnEveryName`.

    **Which is why this is not where a new column gets its bound.** The
    ceilings live in `catalogue.py` and
    `tests/test_marc.py::TestEveryColumnTheImporterWritesIsBounded` asserts that
    every name in `_MARC_RECORD_FIELDS` has an entry in one of its two tables.
    """
    rebound: dict[str, Any] = {}
    for name in _MARC_RECORD_FIELDS:
        value = getattr(record, name)
        held = within_bounds(name, value)
        if held != value:
            rebound[name] = held
    return Stored(record.with_scalars(**rebound) if rebound else record)


def recognise_stored(index: recognition.Index, stored: Stored) -> recognition.Answer:
    """Which Book a bounded record is.

    Takes a `Stored`, never a plain `Record`: see `stored_record` for what
    matching on the unbounded values cost. The MARC import and its preview
    both ask through here, so the two screens cannot disagree about a record.
    `or ""` is `MarcImport._apply_one`'s belt, said there.
    """
    return index.recognise(title=stored.title or "", author=stored.author, isbn=stored.isbn)


def within_bounds(attribute: str, value: Any) -> Any:
    """One incoming value, held to the bound the API would hold it to.

    **The MARC importer was the one writer of these columns that bounded
    nothing**, and an import is the widest door into this database: a record
    arrives from another institution, not from a form this app rendered.

    **What an unbounded number costs was measured**: 70.5 bytes and 0.624 seconds
    per million elements, so a stored `1e9` is roughly 70 GB and ten minutes, per
    member, per request, until somebody finds the row.

    **The bounds are read off the declarations, never retyped**, so a column and
    the schema in front of it cannot drift apart here.

    **Both widths are consulted and the smaller wins.** SQLite ignores VARCHAR
    width, so a disagreement refuses nothing and is invisible; reading both is a
    second opinion rather than a safety net.

    **Strings truncate, numbers are dropped.** Truncating a title keeps a usable
    record; truncating a number invents a different one.

    **A `MaxLen` on a container field is a count of entries, not a width, and is
    ignored here.** `BookCreate.categories` is `list[CategoryField]` with
    `MaxLen(32)` for the number of subjects, while the column is `Text` and states
    no width, so reading that 32 as a width cut a joined subject string to 32
    characters. Measured, before this guard: `within_bounds("categories", "x" * 200)`
    returned 32 characters. Not reachable today, because `_MARC_RECORD_FIELDS`
    excludes the column, and that tuple's own docstring invites additions.
    `schemas.book.admits_a_container` is the one home for the question.
    """
    if value is None:
        return None

    field = BookCreate.model_fields.get(attribute)
    limits = list(field.metadata) if field is not None else []
    counts_entries = field is not None and admits_a_container(field.annotation)

    if isinstance(value, str):
        return _cut_to_width(attribute, value, limits, counts_entries=counts_entries)
    return _within_range(value, limits)


def _cut_to_width(attribute: str, value: str, limits: list[Any], *, counts_entries: bool) -> str:
    """`within_bounds` for a string: cut to the narrower of the column's width
    and the schema's `MaxLen`, the latter skipped where it counts entries."""
    widths = [
        width
        for width in (
            getattr(BOOK_COLUMNS[attribute].type, "length", None),
            *(m.max_length for m in limits if isinstance(m, annotated_types.MaxLen) and not counts_entries),
        )
        if width is not None
    ]
    return value[: min(widths)] if widths else value


def _within_range(value: Any, limits: list[Any]) -> Any:
    """`within_bounds` for a number: the value, or None outside a `Ge` or `Le`."""
    for limit in limits:
        if isinstance(limit, annotated_types.Ge) and value < limit.ge:
            return None
        if isinstance(limit, annotated_types.Le) and value > limit.le:
            return None
    return value


#: Every column `MarcImport` writes out of a record, and the single list both
#: writers walk.
#:
#: **One tuple rather than a keyword list in `_create` and a second in
#: `_fill_marc_gaps`**, because a guard applied to one writer and not the one
#: beside it is the shape this repository keeps finding. A column added here is
#: bounded on both paths or on neither.
#:
#: `isbn` is deliberately absent and is bounded already: `marc_fields.Fields.isbn`
#: returns `isbn.parse`'s output or None, which is thirteen digits.
#:
#: **`categories` is deliberately absent too, and it is an exclusion rather than an
#: omission.** A MARC record **does** carry uncontrolled subject labels:
#: `marc_fields.Fields.controlled_subjects` answers two lists and `marc.py` puts the
#: plain `$a` on `Record.subjects`. This importer **discards** them, writing only
#: `record.headings`, at `MarcImport._apply_one`. So the exclusion is a decision
#: about what an import writes and not a claim about what a record holds, which an
#: earlier version of this note got backwards.
#:
#: The same labels do reach `books.categories` on the **lookup** path, where
#: `Record.subject_labels` feeds `catalogue.Record.as_match`. Stated because an
#: exclusion and an omission read identically at this site, and `POST /api/books`
#: now writes that column, so the next reader would otherwise have to guess.
_MARC_RECORD_FIELDS: Final = (
    "title",
    "subtitle",
    "author",
    "publisher",
    "year",
    "description",
    "contents_note",
    "language",
    "page_count",
    "series_name",
    "series_index",
)


def _gap_fields(written: Sequence[str]) -> tuple[str, ...]:
    """Of the columns the create path writes, the ones a gap filler may write.

    A function rather than the filter inline, so a test can drive it against a
    tuple it builds: with the names as they stand this filter and `!= "title"`
    return the same nine, and the difference between them only appears on an
    argument this module does not currently produce.

    **It drops silently, which is the trap.** A name added above that is not a
    work fact, a shelving location off `852 $c` being the plausible one, is
    written when a record creates a Book and skipped when one matches an
    existing Book, with both writers still walking one list.
    `tests/test_marc.py::TestEveryColumnTheImporterWritesIsBounded` refuses that
    tuple where it holds a name `book_columns.WORK_FACTS` does not.
    """
    return tuple(name for name in written if name in book_columns.WORK_DETAIL)


#: The columns a matched Book takes from an incoming record.
#:
#: **Fill the gaps, never overwrite.** An import may add what a row is missing
#: and may not replace what somebody here already wrote, because the person who
#: typed a value knows more about this copy than a stranger's record does.
#:
#: **What the create path writes, narrowed to what any gap filler may write**,
#: rather than to everything but the title. The two the narrowing drops are
#: `book_columns.WORK_IDENTITY`: `title`, which a matched Book has by definition
#: since it is half of what matched it, and `isbn`, which the importer writes
#: only on the create path (`book_columns.WORK_IDENTITY` says why), as
#: `tests/routers/test_imports_marc.py::TestAMatchedBookNeverGainsAnIsbn`
#: pins. Naming `title` alone refuses one of the two and passes the other the
#: day it is added above; asking which columns a gap filler may write refuses
#: both, and refuses the next one without an arm.
#:
#: The column by column reasoning, and what each one costs if it is wrong, is in
#: `docs/decisions.md`.
_MARC_GAP_FIELDS: Final = _gap_fields(_MARC_RECORD_FIELDS)


class HarvestKeys:
    """The Books one repository's harvests created, by their records' OAI identifiers.

    **Asked before the ISBN ladder**, by the harvest's apply and its preview
    alike: a record with no ISBN matches only on its title and author, so once
    a cataloguer corrected either on the Book a run created, the next run,
    the natural answer to `truncated`, created it again. An identifier is
    unique only within its repository, so only Books whose run read the same
    address are keyed.

    **Read through `Shelf`**, on the shelf and in the trash as the admin
    running it sees them, so an answer here is one the ladder could give:
    `Seen`, `Tied` for two Books under one identifier, or `InTrash`.
    """

    __slots__ = ("_seen", "_trashed")

    def __init__(self, seen: dict[str, set[int]], trashed: dict[str, set[int]]) -> None:
        self._seen = seen
        self._trashed = trashed

    @classmethod
    def none(cls) -> HarvestKeys:
        """No key at all: a file import's, which names no record identifier."""
        return cls({}, {})

    @classmethod
    def from_repository(cls, db: Session, viewer_id: int, base_url: str) -> HarvestKeys:
        """Every keyed Book harvested from `base_url` that `viewer_id` sees."""
        from_here = Book.harvest_id.in_(select(Harvest.id).where(Harvest.base_url == base_url))

        def keyed(shelf: Shelf) -> dict[str, set[int]]:
            rows = shelf.where(from_here, Book.harvested_identifier.is_not(None)).select(
                Book.harvested_identifier, Book.id
            )
            grouped: dict[str, set[int]] = {}
            for identifier, book_id in rows:
                grouped.setdefault(identifier, set()).add(book_id)
            return grouped

        return cls(keyed(Shelf.seen_by(db, viewer_id)), keyed(Shelf.trashed_by(db, viewer_id)))

    def answer(self, identifier: str | None) -> recognition.Answer | None:
        """Which Book a record with this identifier is, or None to ask the ladder."""
        held = self._seen.get(identifier or "")
        if held:
            return recognition.Seen(next(iter(held))) if len(held) == 1 else recognition.Tied(frozenset(held))
        trashed = self._trashed.get(identifier or "")
        return recognition.InTrash(frozenset(trashed)) if trashed else None

    def remember(self, identifier: str | None, book_id: int) -> None:
        """Key a Book this run just created, so the same record later in the run matches it."""
        if identifier is not None:
            self._seen.setdefault(identifier, set()).add(book_id)


@dataclass(frozen=True, slots=True)
class _Creating:
    """Who a Book a MARC import creates belongs to, and where it says it came from.

    **Apart from the viewer**, which is the split a harvest needs: matching
    reads the shelf as the admin running it sees it, while what it creates is
    nobody's and points at its run (`docs/decisions.md`, *Harvesting an OAI-PMH
    repository*). A file import passes the same Member for both.
    """

    owner_id: int | None
    origin: RecordOrigin
    harvest: Harvest | None = None
    #: A file's batch; a harvest has none, since its run is the batch.
    batch: _Batch | None = None

    @property
    def harvest_id(self) -> int | None:
        """The run's id, flushed by the caller before the import starts."""
        return self.harvest.id if self.harvest is not None else None

    def stamp(self, book: Book) -> None:
        """Name a file's batch on a Book it creates; nothing for a harvest."""
        if self.batch is not None:
            self.batch.stamp(book)

    def items(self, items: tuple[marc.Holding, ...]) -> tuple[marc.Holding, ...]:
        """A file's items; none for a harvest, since what a harvest creates is
        nobody's and a repository's items are another library's stock."""
        return items if self.harvest is None else ()

    def keys(self, db: Session, viewer_id: int) -> HarvestKeys:
        """What a harvest matches first; nothing for a file."""
        return (
            HarvestKeys.none()
            if self.harvest is None
            else HarvestKeys.from_repository(db, viewer_id, self.harvest.base_url)
        )


@dataclass(frozen=True, slots=True)
class _Keyed:
    """One record's OAI identifier, with the keys it is matched and kept by."""

    keys: HarvestKeys
    identifier: str | None


class MarcImport:
    """One parsed MARC file, applied to the Library as one Member.

    Separate from `Import` rather than a mode on it, and the reason is the
    absence rather than the presence: **a MARC import writes nothing personal.**
    A catalogue record carries no reading status, no rating, no date read and
    no review, so there is no `user_books` row to write and no
    `Reading.by(member)` call anywhere below. Folding this into `Import.apply`
    would have meant threading "and skip everything that makes this an import
    of somebody's shelf" through the one method whose job is writing exactly
    that.

    The viewer is still fixed at construction, for `Import`'s reason: what is
    read is what this Member may see. Who a created Book belongs to is
    `_Creating`, the same Member for a file and nobody for a harvest.
    """

    __slots__ = ("_creating", "_db", "_raised", "_viewer_id")

    def __init__(self, db: Session, viewer_id: int, creating: _Creating) -> None:
        self._db = db
        self._viewer_id = viewer_id
        self._creating = creating
        self._raised = 0

    @property
    def headings_raised(self) -> int:
        """How many pending headings a harvest's `apply` raised; none for a file."""
        return self._raised

    @classmethod
    def for_member(cls, db: Session, member_id: int) -> MarcImport:
        return cls(
            db,
            member_id,
            _Creating(
                owner_id=member_id,
                origin=RecordOrigin.MARC_IMPORT,
                batch=_Batch(db, RecordOrigin.MARC_IMPORT, member_id),
            ),
        )

    @classmethod
    def for_harvest(cls, db: Session, viewer_id: int, run: Harvest) -> MarcImport:
        """A harvest run's records, matched as `viewer_id` sees the shelf.

        **What it creates is nobody's, public and points at `run`**, which
        `ck_books_harvested_is_nobodys_and_public` holds in the database.
        **Its headings are not confirmed** (`docs/decisions.md`, *Harvesting an
        OAI-PMH repository*): naming a repository once confirms no record, so
        `_apply_one` raises them as suggestions on a Book the record is, and on
        no other (`_keep_headings`).
        `run` is filled in with what was added and when it finished, in the
        import's one commit.
        """
        return cls(db, viewer_id, _Creating(owner_id=None, origin=RecordOrigin.OAI_HARVEST, harvest=run))

    def apply(
        self,
        parsed: marc.ParsedMarc,
        *,
        create_missing: bool = True,
        identifiers: Sequence[str | None] = (),
    ) -> ImportResultOut:
        """`_apply` inside an `import.marc` job."""
        with _import_job("import.marc", self._viewer_id):
            return _completed(self._apply(parsed, create_missing=create_missing, identifiers=identifiers))

    def _apply(
        self,
        parsed: marc.ParsedMarc,
        *,
        create_missing: bool,
        identifiers: Sequence[str | None],
    ) -> ImportResultOut:
        """Apply every record, and report what happened.

        `identifiers` are a harvest's OAI record identifiers, at the same
        positions as `parsed.records`: each is matched first through
        `HarvestKeys` and kept on the Book it creates. A file has none.

        **`create_missing` defaults to true here and to false on the CSV
        path**, which looks like an inconsistency and is the two files meaning
        different things. A Goodreads export is a reading history, so most of
        its rows are books the household does not own and creating them by
        default would fill the shelf with books nobody has. A MARC file is a
        catalogue somebody is transferring, and importing it without adding the
        records is importing nothing.

        Commits once at the end. One record that cannot be acted on is counted
        and skipped: a catalogue export is the product of years and is not
        uniformly clean, and failing the transfer on record 412 of 5,000 gives
        the cataloguer nothing to act on.
        """
        index = recognition.Index.build(self._db, self._viewer_id, recognition.Source.CATALOGUE)
        keys = self._creating.keys(self._db, self._viewer_id)
        tally = _Tally()

        with _a_vanished_match_met_another_change(self._db, self._viewer_id, tally):
            copies = _Copies(self._db, self._creating.owner_id, self._creating.stamp, tally)
            for (record, links, items), identifier in zip(
                parsed.entries(), chain(identifiers, repeat(None)), strict=False
            ):
                created_before = tally.created
                book = self._apply_one(record, index, tally, create_missing, links, _Keyed(keys, identifier))
                copies.add(book, self._creating.items(items), created=tally.created > created_before)
            copies.queue_labels()
            self._finish_the_run(tally)
            self._db.commit()

        return ImportResultOut(
            rows_read=len(parsed.records),
            matched=tally.matched,
            created=tally.created,
            # Nothing personal is written, so nothing personal changed. Reported
            # as zero rather than omitted, because the field is on the shared
            # result model and a client that hid it for one importer would have
            # to know which one it was looking at.
            statuses_updated=0,
            # Records with no title.
            skipped=parsed.skipped,
            unmatched_titles=tally.unmatched,
            in_trash=tally.in_trash,
            in_trash_titles=tally.in_trash_titles,
            ambiguous=tally.ambiguous,
            ambiguous_titles=tally.ambiguous_titles,
            descriptions_withheld=tally.descriptions_withheld,
            copies_added=tally.copies_added,
            copies_refused=tally.copies_refused,
            copies_refused_barcodes=tally.copies_refused_barcodes,
            copies_not_added=tally.copies_not_added,
            copies_withheld=tally.copies_withheld,
            copies_over_the_cap=tally.copies_over_the_cap,
            barcodes_dropped=tally.barcodes_dropped,
            dropped_barcodes=tally.dropped_barcodes,
        )

    def _apply_one(
        self,
        record: Record,
        index: recognition.Index,
        tally: _Tally,
        create_missing: bool,
        links: Sequence[Link],
        keyed: _Keyed,
    ) -> Book | None:
        """One record settled and its headings and links kept; the Book it settled on, for its items."""
        # Once, before anything reads a value: matching and writing have to see
        # the same strings or a truncated record cannot match itself. See
        # `stored_record`.
        stored = stored_record(record)
        by_identifier = keyed.keys.answer(keyed.identifier)
        created_before = tally.created
        book = _settle_one(
            by_identifier or recognise_stored(index, stored),
            tally,
            load=lambda book_id: self._db.get_one(Book, book_id),
            # A title the caller supplied in their own file, so reporting it
            # discloses nothing they did not already have.
            #
            # **`or ""` is a type level belt and no uploaded file reaches it.**
            # `marc.py` builds through `Record.from_upload`, and `title` is in
            # `catalogue._CUT_ON_UPLOAD`, so an over wide one is cut to the
            # column's width and the unstorable pass then finds it in bounds. A
            # ten thousand character title arrives here as a five hundred
            # character string, and a record with no `245 $a` never becomes a
            # Record at all: `marc.read` counts it in `ParsedMarc.skipped`.
            # **The type checker now requires it**, where it did not while
            # this value arrived out of a `dict[str, Any]`: `Record.title` is
            # declared `str | None` and `unmatched_title` is `str`. So removing
            # it is a mypy error rather than a silent change, and this comment
            # is no longer the only thing holding it in place. What the comment
            # is still for is the half a type cannot say: which file shapes
            # reach the `None` side, and that none of them does.
            #
            # **`OpdsImport._apply_one` is the contrast, not the source.** That
            # path builds through the plain constructor, where the unstorable
            # pass does null an over wide title, which is why its refusal is
            # behavioural where this belt is not. `from_upload` is the single
            # fact the two paths do not share, and a reason carried across it
            # is wrong in exactly this way: this comment said the column had
            # dropped the title, which is the OPDS sentence.
            unmatched_title=stored.title or "",
            create=lambda: self._create(stored, index, keyed),
            fill_gaps=lambda matched: _fill_marc_gaps(matched, stored),
            create_missing=create_missing,
        )
        if book is None:
            return None
        # The headings and links hang off the instance, so on a private match
        # whose instance reaches beyond its adder they would publish the file
        # on a sibling (owner, Q207 and Q208): skipped, as its description is.
        # Not counted in `descriptions_withheld`, which counts kept back values.
        if _withheld(book):
            return book

        # After the create and after the gap fill, so a matched Book gains the
        # headings it lacked as well as a new one getting all of them.
        self._keep_headings(
            book, record.headings, the_records_own=by_identifier is not None or tally.created > created_before
        )
        _keep_links(book, links, self._db)
        return book

    def _keep_headings(self, book: Book, headings: Sequence[Heading], *, the_records_own: bool) -> None:
        """A file's headings written, or a harvest's raised as suggestions.

        **A harvest raises them only on a Book the record is**: one it created,
        or one keyed by the record's identifier. A Book the ladder matched by
        ISBN or by author and title is some other record's, whose headings this
        record has no say over, so it gets none: gaps and links only.
        """
        run = self._creating.harvest
        if run is None:
            evidence.confirm_file_headings(book, headings, self._db)
        elif the_records_own:
            self._raised += pending_headings.raise_on(book, headings, run)

    def _finish_the_run(self, tally: _Tally) -> None:
        """Record on a harvest's run what it added, inside the import's commit."""
        run = self._creating.harvest
        if run is not None:
            run.records_added = tally.created
            run.finished_at = datetime.now(UTC).replace(tzinfo=None)

    def _create(self, stored: Stored, index: recognition.Index, keyed: _Keyed) -> Book:
        """Add a Book the file catalogues and this Library does not hold.

        **`ownership=UNKNOWN`, exactly as the CSV path does it**, and the reason
        is the same one said differently: another institution's record says that
        institution holds the book, not that this one does. Confirmed in bulk
        afterwards, which is what `POST /api/books/bulk` with `SET_OWNERSHIP`
        is for. **A record naming its items is the exception**: each item is a
        copy the library owns, and `_Copies` makes this Book the first of them.

        **No cover is fetched**, for `Import._create`'s reason: a fetch per
        record over a whole catalogue is thousands of round trips holding one
        request open. `POST /api/books/covers/backfill` does it afterwards, in
        bounded batches.
        """
        book = Book(
            # Already bounded, over one list both writers walk, so a column
            # added here cannot skip the guard by being forgotten.
            #
            # **This line is not type checked and must not be described as
            # such**, and the reason is `Book.__init__`, which is
            # `(self, **kwargs)` from SQLAlchemy's instrumentation: spelling the
            # columns out as keywords would be no more checked than this walk.
            # What bounds which columns a record can reach from here is the tuple
            # and the `ast` pass over this module that reads it, named at `Stored`.
            **{name: getattr(stored, name) for name in _MARC_RECORD_FIELDS},
            isbn=stored.isbn,
            added_by_user_id=self._creating.owner_id,
            harvest_id=self._creating.harvest_id,
            harvested_identifier=keyed.identifier,
            ownership=OwnershipStatus.UNKNOWN,
            # The import, not the institution that catalogued it: the file's own
            # `040` is not read, so which agency that was is not known here.
            record_origin=self._creating.origin,
            record_modified_here=False,
        )
        self._creating.stamp(book)
        self._db.add(book)
        self._db.flush()
        index.remember(book)
        keyed.keys.remember(keyed.identifier, book.id)
        return book


def _links_to_add(stored: Sequence[OnlineLink], links: Sequence[Link]) -> list[Link]:
    """The links `_keep_links` appends to `stored` as loaded, one per new URL.

    **The one place that says whether a row is added**: the check before the lock
    reads whether this is empty, and the append loop writes only what it
    returns, so the two cannot disagree about a row. A URL already stored, a
    repeat within `links` and one past the per Book cap are not in it.
    """
    held = {row.url for row in stored}
    room = MAX_ONLINE_LINKS_PER_BOOK - len(stored)
    adds: list[Link] = []
    for link in links:
        if len(adds) >= room:
            break
        if link.url not in held:
            held.add(link.url)
            adds.append(link)
    return adds


def _keep_links(book: Book, links: Sequence[Link], db: Session) -> None:
    """Add the record's online links the Book lacks, up to the per Book cap.

    A matched Book gains them as a new one does, as with the headings: a link
    is catalogue evidence, not a value a member typed over. Never fetched.

    **Counted under `database.hold_book_ceilings`**, the lock a merge takes for
    its keeper: a matched Book is one a merge can be carrying links onto, and
    counted beside it the Book lands past the cap. So its links are re-read
    after the lock, flushed first so the ones an earlier record in this import
    added are among them.

    **Only when the loaded links show one this call would add**, for the
    heading writer's reason (`classifications.add_headings`): the lock holds the
    Book against every edit until this import's one commit. Stale, the check
    only makes this call add less, and every append below follows the lock.
    """
    if not _links_to_add(book.online_links, links):
        return
    if not hold_book_ceilings(db, book.id):
        raise MetAnotherChange
    db.flush()
    # The instance too, for `classifications._hold_if_adding`'s reason.
    db.refresh(book, ["instance_id", "instance"])
    db.refresh(book.instance, ["online_links"])
    for link in _links_to_add(book.online_links, links):
        book.online_links.append(OnlineLink(url=link.url, label=link.label, relation=link.relation))


def _fill_marc_gaps(book: Book, stored: Stored) -> bool:
    """Add what the incoming record knows and this catalogue does not.

    Never overwrites: see `_MARC_GAP_FIELDS`. Takes a `Stored`, like every other
    reader of a record here, so a matched Book cannot be given a value the create
    path would have cut. What counts as a gap is `evidence`'s. Answers whether
    the shared description kept back a value (`_kept_back`).
    """
    withheld = _withheld(book)
    values = {attribute: getattr(stored, attribute) for attribute in _MARC_GAP_FIELDS}
    evidence.fill_gaps(book, values, withheld=withheld)
    return _kept_back(book, values, withheld)


# ── Record sets ───────────────────────────────────────────────────────────────
#
# Ticket 896, phase 4: a vendor's set file applied to its set, a chunk at a time.
# `record_sets.py` owns the load (its spool, its steps, its row); this owns what one
# chunk writes, through the spine like every importer.


class SetKeys:
    """The Books of one record set, by their records' `001`, on the shelf and in the trash.

    **Within the set and nowhere else**: no ISBN ladder, since matching across a set's
    boundary is what keeping a set Book on its own instance forbids (owner Q330), and within
    a set `001` is the vendor's own identity. `uq_books_record_set_key` makes each key one
    Book, trashed included, so a re-licensed record restores the Book it was.

    **Read through `Shelf`** as the admin running the load sees it, as `HarvestKeys` is.
    """

    __slots__ = ("_live", "_trashed")

    def __init__(self, live: dict[str, int], trashed: dict[str, int]) -> None:
        self._live = live
        self._trashed = trashed

    @classmethod
    def of(cls, db: Session, viewer_id: int, record_set_id: int) -> SetKeys:
        """Every Book of the set `viewer_id` sees, live and trashed."""
        in_the_set = Book.record_set_id == record_set_id

        def keyed(shelf: Shelf) -> dict[str, int]:
            rows = shelf.where(in_the_set).select(Book.record_set_key, Book.id)
            return dict(rows)

        return cls(keyed(Shelf.seen_by(db, viewer_id)), keyed(Shelf.trashed_by(db, viewer_id)))

    def answer(self, key: str) -> recognition.Answer:
        """Which Book the record with this key is: `Seen`, `InTrash`, or `Unknown` to create."""
        if key in self._live:
            return recognition.Seen(self._live[key])
        if key in self._trashed:
            return recognition.InTrash(frozenset({self._trashed[key]}))
        return recognition.Unknown()

    def live(self, key: str, book_id: int) -> None:
        """Key a Book this load created or restored as on the shelf."""
        self._trashed.pop(key, None)
        self._live[key] = book_id

    def trashed(self, key: str) -> int | None:
        """Move the live Book under `key` to the trash side, answering its id, or None."""
        book_id = self._live.pop(key, None)
        if book_id is not None:
            self._trashed[key] = book_id
        return book_id

    def left_out(self, seen: set[str]) -> list[int]:
        """The live Books whose key a full file did not name, or none where it named no key.

        **A file that keeps nothing withdraws nothing by leaving out**: every record refused,
        say for want of a `001`, is a broken file, not a vendor emptying its set, and sweeping
        on it would trash the whole set.
        """
        if not seen:
            return []
        return [book_id for key, book_id in self._live.items() if key not in seen]


#: A character no set key may hold: a C0 control or DEL.
_CONTROL: Final = re.compile(r"[\x00-\x1f\x7f]")


def usable_set_key(key: str) -> bool:
    """Whether a record's `001` can key a set Book: it fits the column and holds no control
    character. **A control character is refused because `record_sets` keeps a full load's
    keys one per line between its steps**: a key holding a line break would come back as
    two keys, and the sweep would withdraw the Book it names."""
    return len(key) <= RECORD_SET_KEY_MAX and not _CONTROL.search(key)


#: What a vendor's update overwrites on a set Book (owner Q327): every work fact a MARC record
#: carries, the record's value or none, so a field the vendor dropped is dropped here too.
#: `categories` and `google_books_id` are work facts no MARC record carries, so a load leaves
#: them as they are rather than clearing what an enrichment found.
_SET_OVERWRITES: Final = ("isbn", *_MARC_RECORD_FIELDS)

#: How many Books one statement reads by id where a load reads many.
_SET_BATCH: Final = 500


class SetImport:
    """One record set load's records applied to its set, a chunk per `apply`.

    **What it creates is nobody's, public, `licensed` and on its own instance**, which
    `ck_books_record_set_is_nobodys` and `ck_books_licensed_is_a_sets` hold in the database.
    **What it matches it overwrites** (owner Q327), links included, and clears
    `record_modified_here`: the record is the vendor's. **What it withdraws goes to the
    trash** (owner Q328), through `digital_loans.trash`, the one writer of `deleted_at`.

    Counts go onto the load row as they happen; `apply` never commits, so the caller commits
    the chunk and its `position` together.
    """

    __slots__ = ("_db", "_keys", "_load", "_pending", "_viewer_id")

    def __init__(self, db: Session, viewer_id: int, load: RecordSetLoad, keys: SetKeys) -> None:
        self._db = db
        self._viewer_id = viewer_id
        self._load = load
        self._keys = keys
        #: Books withdrawn in this chunk and not yet trashed, by key: trashed together at
        #: the chunk's end, or before a later record of the chunk names the same key.
        self._pending: dict[str, Book] = {}

    @classmethod
    def for_load(cls, db: Session, viewer_id: int, load: RecordSetLoad) -> SetImport:
        """`load`'s records, matched as `viewer_id` sees its set."""
        return cls(db, viewer_id, load, SetKeys.of(db, viewer_id, load.record_set_id))

    def apply(self, chunk: Sequence[marc.KeyedRecord]) -> set[str]:
        """Apply one chunk, answering the keys it named that a full load must keep."""
        tally = _Tally()
        seen: set[str] = set()
        with _a_vanished_match_met_another_change(self._db, self._viewer_id, tally):
            for entry in chunk:
                self._load.records_seen += 1
                key = self._apply_one(entry, tally)
                if key is not None:
                    seen.add(key)
            self._trash_pending()
            self._db.flush()
        return seen

    def sweep(self, seen: set[str]) -> None:
        """Withdraw every live Book of the set a full file left out. Never commits."""
        left_out = self._keys.left_out(seen)
        for start in range(0, len(left_out), _SET_BATCH):
            ids = left_out[start : start + _SET_BATCH]
            books = Shelf.seen_by(self._db, self._viewer_id).where(Book.id.in_(ids)).all()
            self._load.withdrawn += len(books) - len(digital_loans.trash(self._db, books))
        self._db.flush()

    def _apply_one(self, entry: marc.KeyedRecord, tally: _Tally) -> str | None:
        """One record: refused, withdrawn or settled. Answers its key where the file keeps it."""
        key = entry.key
        if key is None or not usable_set_key(key):
            # Without a key a later load cannot find the record, so it would be created
            # again on every load.
            self._load.refused += 1
            return None
        if entry.withdrawn or self._load.kind == RecordSetLoadKind.DELETES:
            self._withdraw(key)
            return None
        if entry.record is None:
            # In the file, so a full load's sweep keeps its Book; unreadable, so nothing is written.
            self._load.refused += 1
            return key
        self._settle(key, entry.record, entry.links, tally)
        return key

    def _settle(self, key: str, record: Record, links: Sequence[Link], tally: _Tally) -> None:
        """A readable record created, or overwritten on the Book its key names."""
        stored = stored_record(record)
        answer, restored = self._answer(key)
        created_before = tally.created
        book = _settle_one(
            answer,
            tally,
            load=lambda book_id: self._db.get_one(Book, book_id),
            # The vendor's own title, which the admin loading the file already holds.
            unmatched_title=stored.title or "",
            create=lambda: self._create(stored, key),
            fill_gaps=lambda matched: _overwrite(matched, stored),
            create_missing=True,
        )
        if book is None:
            return
        changed = self._rewritten(book, record, links)
        if tally.created > created_before:
            self._load.added += 1
        elif changed or restored:
            self._load.updated += 1

    def _answer(self, key: str) -> tuple[recognition.Answer, bool]:
        """Which Book `key` names, a trashed one restored first, and whether it was.

        A Book withdrawn earlier in the chunk is trashed first, so the record naming it
        again restores it rather than finding it still live and then losing it.
        """
        if key in self._pending:
            self._trash_pending()
        answer = self._keys.answer(key)
        if isinstance(answer, recognition.InTrash):
            return self._restore(key, next(iter(answer.book_ids))), True
        return answer, False

    def _rewritten(self, book: Book, record: Record, links: Sequence[Link]) -> bool:
        """A settled Book's links replaced and its headings confirmed, answering whether its
        row, its instance or its links changed."""
        changed = self._db.is_modified(book) or self._db.is_modified(book.instance)
        changed = _replace_links(book, links) or changed
        evidence.confirm_file_headings(book, record.headings, self._db)
        return changed

    def _restore(self, key: str, book_id: int) -> recognition.Seen:
        """Put back the trashed Book a re-licensed record names, as `POST /{id}/restore` does."""
        digital_loans.restore(self._db, self._db.get_one(Book, book_id))
        self._keys.live(key, book_id)
        return recognition.Seen(book_id)

    def _withdraw(self, key: str) -> None:
        """Mark the live Book under `key` for the trash, if there is one."""
        book_id = self._keys.trashed(key)
        if book_id is not None:
            self._pending[key] = self._db.get_one(Book, book_id)

    def _trash_pending(self) -> None:
        """Trash the Books withdrawn so far in this chunk, counting each that went."""
        books = list(self._pending.values())
        self._pending.clear()
        if books:
            self._load.withdrawn += len(books) - len(digital_loans.trash(self._db, books))

    def _create(self, stored: Stored, key: str) -> Book:
        """A Book for a record the set does not hold yet: nobody's, public, licensed, an ebook.

        Its own instance, as every new Book gets: a set record never shares one with the
        library's own copy (owner Q330).
        """
        book = Book(
            **{name: getattr(stored, name) for name in _MARC_RECORD_FIELDS},
            isbn=stored.isbn,
            added_by_user_id=None,
            record_set_id=self._load.record_set_id,
            record_set_key=key,
            ownership=OwnershipStatus.LICENSED,
            format=BookFormat.EBOOK,
            record_origin=RecordOrigin.RECORD_SET,
            record_modified_here=False,
        )
        self._db.add(book)
        self._db.flush()
        self._keys.live(key, book.id)
        return book


def _overwrite(book: Book, stored: Stored) -> None:
    """Write the vendor's record over a set Book (owner Q327), each column only where it
    differs, so a load of an unchanged file moves no datestamp."""
    for name in _SET_OVERWRITES:
        value = getattr(stored, name)
        if getattr(book, name) != value:
            setattr(book, name, value)
    book.record_modified_here = False


def _replace_links(book: Book, links: Sequence[Link]) -> bool:
    """Replace a set Book's online links with its record's `856` fields, answering whether
    anything changed.

    **Replaced, never unioned** as `_keep_links` does: a vendor moving its platform must not
    leave the dead URL beside the live one. Deduplicated and capped by `_links_to_add`.
    **No ceiling lock**, which `_keep_links` takes against a merge carrying links onto the
    same Book: a set Book is never merged (`folding.fold` refuses it), and its instance is
    its own.
    """
    wanted = _links_to_add([], links)
    held = [(row.url, row.label, row.relation) for row in book.online_links]
    if held == [(link.url, link.label, link.relation) for link in wanted]:
        return False
    book.online_links = [
        OnlineLink(url=link.url, label=link.label, relation=link.relation) for link in wanted
    ]
    return True


# ── Copies ────────────────────────────────────────────────────────────────────
#
# Ticket 862, owner Q395 to Q397: a file migrating a library names its items,
# `marc._items` for a MARC file and the copy columns for a CSV, and each one
# becomes a copy the library owns. The barcode is kept as the copy's existing
# number, since every scan reads that as a second label; the copy is numbered as
# every door numbers an owned copy.

#: How much of one barcode a report repeats. A refused number is at most
#: `accession.EXISTING_NUMBER_MAX` wide, but a dropped one is any cell a file
#: held, and the report must not grow by the file's widest cell fifty times.
_BARCODE_REPORTED: Final = 64

#: The most copies one record or row makes. **Without it a file is an
#: unbounded write**: an empty `952` is about forty bytes, so a 5 MiB upload
#: could make hundreds of thousands of copies in one transaction holding the
#: write lock, each with its labels queued. A hundred is the most one press of
#: "add another copy" makes (`routers.books.COPIES_AT_ONCE_MAX`). Items past it
#: are counted in `copies_over_the_cap`, never silently dropped.
MAX_ITEMS_PER_RECORD: Final = 100

#: The most copies one file makes, counted over the items `_Copies` reads.
#: `marc.MAX_RECORDS`, for that constant's own reason: one upload cannot become
#: an unbounded import by changing what it carries.
MAX_ITEMS_PER_FILE: Final = marc.MAX_RECORDS

#: What a further copy takes from the Book it copies, as `POST /{id}/copies`
#: takes it. **A local tuple rather than the import at the call site**, because
#: `tests/test_importing.py::TestTheImporterReachesNoColumnOffItsOwnTuple` reads
#: every `**` into `Book(...)` here as a walk over one of this module's own tuples.
_COPIED_FROM_THE_BOOK: Final = book_columns.COPIED_FROM_THE_BOOK


class _Copies:
    """One run's items, written onto the Book each record or row settled on.

    **A Book the run created takes the first item it can**, so a record with
    one item is one copy and not a description beside a copy. Every further
    item is another copy of the same instance, with its privacy, as `POST
    /{id}/copies` makes one. A created Book whose every item was refused stays
    what a record with no items makes: unconfirmed.

    **A matched Book gains only items carrying a number this run keeps.**
    Importing a file twice is the ordinary accident (`schemas.imports.
    MarcPreviewOut`), and a second run of a numbered item is refused as a
    duplicate where an unnumbered one could not be told from a new copy. So
    it is counted in `copies_not_added` and not added. **A Book an earlier
    record or row of this run created is no such match**: the second row of
    an item CSV names the second copy, and a second run creates nothing.

    **A duplicate is asked of the unique index by a flush in a savepoint**, as
    `routers.books._refuse_a_taken_existing_number` asks it, since a query for
    the number would read every Book past the Shelf. The savepoint refuses that
    copy alone and the run goes on (owner, Q396).
    """

    __slots__ = ("_at", "_db", "_numbered", "_owner_id", "_read", "_stamp", "_tally")

    def __init__(
        self, db: Session, owner_id: int | None, stamp: Callable[[Book], None], tally: _Tally
    ) -> None:
        self._db = db
        self._owner_id = owner_id
        self._stamp = stamp
        self._tally = tally
        self._numbered: list[int] = []
        self._read = 0
        self._at = datetime.now(UTC).replace(tzinfo=None)

    def add(self, book: Book | None, items: Sequence[marc.Holding], *, created: bool) -> None:
        """Each of `items` as a copy of `book`, which this record or row `created` or matched.

        None where the record or row settled on no Book, in the trash, tied or
        not created: its items are counted nowhere, as its title is listed.
        """
        if book is None or not items:
            return
        items = self._within_the_caps(items)
        if _withheld(book):
            # A sibling of a private copy whose description reaches beyond its
            # adder would share that description: skipped, as the gap fill is.
            self._tally.copies_withheld += len(items)
            return
        free = created
        new = book.id in self._tally.created_ids
        for item in items:
            number, dropped = _barcode(item)
            if free:
                free = self._take(lambda: book, item, number, dropped, was=OwnershipStatus.UNKNOWN) is None
            elif new or number is not None:
                self._another(book, item, number, dropped)
            else:
                self._tally.copies_not_added += 1

    def _within_the_caps(self, items: Sequence[marc.Holding]) -> Sequence[marc.Holding]:
        """As many of `items` as `MAX_ITEMS_PER_RECORD` and what is left of
        `MAX_ITEMS_PER_FILE` allow, the rest counted in `copies_over_the_cap`."""
        room = max(0, min(MAX_ITEMS_PER_RECORD, MAX_ITEMS_PER_FILE - self._read))
        kept = items[:room]
        self._read += len(kept)
        self._tally.copies_over_the_cap += len(items) - len(kept)
        return kept

    def queue_labels(self) -> None:
        """Queue the labels of every copy this run numbered, on one sheet."""
        printing.queue_labels(self._db, self._numbered, self._at)

    def _another(self, book: Book, item: marc.Holding, number: str | None, dropped: str | None) -> None:
        """`item` as a new copy of `book`, stamped with the run's batch once it is kept."""
        copy = self._take(lambda: self._further(book), item, number, dropped, was=None)
        if copy is not None:
            self._stamp(copy)

    def _further(self, book: Book) -> Book:
        """Another copy of `book`, built through the spine like every Book an import makes.

        The spine's further arm reads neither `load` nor `fill_gaps`, and
        answers what `create` builds or raises: never None, which the cast says.
        """
        return cast(
            "Book",
            _settle_one(
                _FurtherCopy(book.id),
                self._tally,
                load=lambda _: book,
                unmatched_title="",
                create=lambda: _another_copy(book, self._owner_id),
                fill_gaps=lambda _: None,
                create_missing=True,
            ),
        )

    def _take(
        self,
        make: Callable[[], Book],
        item: marc.Holding,
        number: str | None,
        dropped: str | None,
        *,
        was: OwnershipStatus | None,
    ) -> Book | None:
        """The copy `make` builds, held with `item`'s location and `number`, or None where
        another copy carries that number.

        **Built inside the savepoint**: a new copy joins the session through its
        instance as it is built, so one built before would be flushed by the
        savepoint's opening and kept with its number refused.
        """
        try:
            with self._db.begin_nested():
                copy = make()
                copy.ownership = OwnershipStatus.OWNED
                copy.location = within_bounds("location", item.shelving_location)
                copy.existing_number = number
                self._db.add(copy)
                self._db.flush()
        except IntegrityError:
            # Only a number can be taken; a copy without one refused for
            # another constraint is a fault, not a duplicate to list.
            if number is None:
                raise
            self._tally.copies_refused += 1
            _report_title(self._tally.copies_refused_barcodes, number[:_BARCODE_REPORTED])
            return None
        if self._took_a_number(copy):
            self._numbered.append(copy.id)
        tallies.count_holding(self._db, copy, was, self._at)
        self._tally.copies_added += 1
        if dropped is not None:
            self._tally.barcodes_dropped += 1
            _report_title(self._tally.dropped_barcodes, dropped[:_BARCODE_REPORTED])
        return copy

    def _took_a_number(self, copy: Book) -> bool:
        """Number `copy` in its own savepoint, as the bulk action does
        (`routers.books._bulk_assign_accession`): a number a merge moved onto
        another row leaves this copy unnumbered rather than failing the run."""
        try:
            with self._db.begin_nested():
                took = copy.take_accession()
                self._db.flush()
        except IntegrityError:
            return False
        return took


def _another_copy(book: Book, owner_id: int | None) -> Book:
    """Another copy of `book`, as `POST /{id}/copies` builds one: its instance, its
    privacy and its tags, and nothing personal.

    Reached only as the spine's `create` (`_Copies._further`), whose further
    arm refuses a `book` this run did not settle.
    """
    return Book(
        instance=book.instance,
        **{name: getattr(book, name) for name in _COPIED_FROM_THE_BOOK},
        is_private=book.is_private,
        added_by_user_id=owner_id,
        tags=list(book.tags),
    )


def _barcode(item: marc.Holding) -> tuple[str | None, str | None]:
    """The number `item` keeps as its existing number, and the barcode it drops where it keeps none.

    `$p`, the barcode, is asked first. **`$x` is read only beside no `$p` or
    beside a label of this app's own**, which is where this app's export
    writes the existing number: in MARC 21 `$x` is the nonpublic note, free
    text in every other system, and a note such as `GIFT` would pass as a
    number and refuse the next item carrying the same note as a duplicate.

    **A number in a shape `accession.existing_number` refuses is not kept**
    (owner, Q72): a label's, a card's or an ISBN's shape would make a scan of
    it read two ways, or resolve a misread to a copy. The copy is kept without
    it and its `$p` is listed, so the librarian knows which copies to label
    again; a `$x` is never listed, since outside this app's export it is a
    note and not a barcode.
    """
    barcode = item.piece_designation or None
    kept = _number_kept(barcode)
    if kept is None and (barcode is None or accession.is_accession(barcode)):
        kept = _number_kept(item.nonpublic_note)
    return kept, barcode if kept is None else None


def _number_kept(text: str | None) -> str | None:
    """`text` as an existing number a copy may carry, or None."""
    return accession.existing_number(text) if text else None


def row_items(row: csv_import.ImportRow, *, library: bool) -> tuple[marc.Holding, ...]:
    """A CSV row's copy, where its copy columns name one: one row, at most one copy.
    A seam for the preview's count of items (`routers.imports`).

    A barcode names a copy in either mode; **a location alone, only in library
    mode**. A member's own export writes a location on every row it has one
    for: read as copies in personal mode, each would arrive owned and
    labelled, where a reading history is no evidence of possession
    (`TestImportedBooksAreNotAssumedOwned`)."""
    if row.barcode is None and (row.location is None or not library):
        return ()
    return (marc.Holding(None, shelving_location=row.location, piece_designation=row.barcode),)


# ── OPDS ──────────────────────────────────────────────────────────────────────
#
# A third reader on the same application, and the one whose records carry least.
# `csv_import.py` reads a service's export of somebody's shelf, `marc.py` reads
# a library's export of its catalogue, and `opds.py` reads a member's own
# server. What that server serves, measured across seven of them, is a title and
# an author and nothing else: no identifier of any kind.
#
# So this importer asserts one thing the other two cannot and reads two fields
# the other two also read. **The assertion is ownership.** A Goodreads export
# says what somebody read and a MARC file says what another institution holds;
# a member's own library server says what that member has. That is the whole
# value of the route, and it is why `_create` below arrives at OWNED where
# `MarcImport._create` arrives at UNKNOWN.
#
# **The matching rule is the CSV importer's and not the MARC one's**, by the
# owner's instruction of 2026-09-05: `recognition.Source.READING_HISTORY`, ISBN
# where one exists, then the title. Do not invent a third.


#: The columns an OPDS record can fill on a Book it matched.
#:
#: **One name long, and the shortness is the measurement rather than an
#: oversight.** `_MARC_GAP_FIELDS` has nine because a MARC record carries nine;
#: an OPDS entry carries a title, which is never a gap because it is what
#: matched, an author, and an ISBN, which `_fill_opds_gaps` does not write
#: because the add door refuses an ISBN any Book holds, and a fill would put
#: one past it, beside a Book this member cannot see. Ownership is filled and is not here,
#: because it is not a nullable column: see `_fill_opds_gaps`.
_OPDS_GAP_FIELDS: Final = ("author",)


class OpdsImport:
    """One walk of one OPDS feed, applied to the Library as one Member.

    Separate from `MarcImport` for the reason that separates that one from
    `Import`, said about a different column: **the two do not agree about
    ownership, and they must not.** A MARC file is another institution's
    catalogue and its records arrive UNKNOWN, to be confirmed by a person. An
    OPDS feed is the member's own server and its entries are the closest thing
    this application has to evidence of possession.

    The viewer is fixed at construction, as in both other importers: what is
    read is what this Member may see, and a created Book is attributed to them.

    **Nothing personal is written.** A feed carries no reading status, no rating
    and no review, so there is no `user_books` row here and no `Reading.by` call.
    """

    __slots__ = ("_db", "_member_id")

    def __init__(self, db: Session, member_id: int) -> None:
        self._db = db
        self._member_id = member_id

    @classmethod
    def for_member(cls, db: Session, member_id: int) -> OpdsImport:
        return cls(db, member_id)

    def apply(self, records: Sequence[Record], *, create_missing: bool = True) -> ImportResultOut:
        """`_apply` inside an `import.opds` job."""
        with _import_job("import.opds", self._member_id):
            return _completed(self._apply(records, create_missing=create_missing))

    def _apply(self, records: Sequence[Record], *, create_missing: bool) -> ImportResultOut:
        """Apply every record the walk found, and report what happened.

        **`create_missing` defaults to true, as on the MARC path and against the
        CSV one**, and the reason is what the source means. A reading history is
        mostly books the household does not own, so creating them by default
        would fill the shelf with books nobody has. A member's own library
        server lists what they have, and a sync that adds none of it has synced
        nothing.

        Commits once at the end. One entry that cannot be acted on is counted
        and skipped: a library of thousands is not uniformly clean, and failing
        the sync on entry 412 gives nobody anything to act on.
        """
        # The CSV importer's ladder, by the owner's instruction of 2026-09-05.
        index = recognition.Index.build(self._db, self._member_id, recognition.Source.READING_HISTORY)
        tally = _Tally()

        with _a_vanished_match_met_another_change(self._db, self._member_id, tally):
            for record in records:
                self._apply_one(record, index, tally, create_missing)
            self._db.commit()

        return ImportResultOut(
            rows_read=len(records),
            matched=tally.matched,
            created=tally.created,
            # Nothing personal is written, so nothing personal changed. Reported
            # as zero rather than omitted, for `MarcImport.apply`'s reason: the
            # field is on the shared result model.
            statuses_updated=0,
            # Entries with no title.
            skipped=tally.skipped_untitled,
            unmatched_titles=tally.unmatched,
            in_trash=tally.in_trash,
            in_trash_titles=tally.in_trash_titles,
            ambiguous=tally.ambiguous,
            ambiguous_titles=tally.ambiguous_titles,
            descriptions_withheld=tally.descriptions_withheld,
        )

    def _apply_one(
        self,
        record: Record,
        index: recognition.Index,
        tally: _Tally,
        create_missing: bool,
    ) -> None:
        # Bounded once, before anything reads a value, for `stored_record`'s
        # reason: matching on the incoming value and storing the bounded one
        # means the same feed synced twice can fail to find itself.
        stored = stored_record(record)
        title = stored.title
        if not title:
            # **What reaches here is a record whose title `catalogue.Record`
            # dropped**, not one `within_bounds` truncated: `_drop_unstorable`
            # in `Record.__post_init__` sets a scalar the column cannot hold to
            # None rather than cutting it, because half a title is an assertion
            # nobody made. `opds.entry_record` refuses an entry whose `<title>`
            # is missing or blank, so that is not this arm either.
            #
            # Without it an empty title reaches `recognise` and keys as the
            # empty string, which is what every other untitled row keys as, so
            # the entry would be matched against every untitled Book here.
            # The stated reason here was `within_bounds` truncating to `""`,
            # which it cannot do: a critic read the mechanism rather than the
            # comment. It then said the matcher would raise `AttributeError`,
            # which stopped being true when the title predicate stopped
            # reaching for a method on its argument. **A guard justified by a
            # crash outlives the crash**, and what it is really worth is above:
            # silence, not a traceback. Stated without naming what the
            # predicate does with a missing title, because its signature does
            # not accept one and this arm is what keeps that true.
            tally.skipped_untitled += 1
            return

        # The return is dropped because this importer has no tail. It is the
        # one of the three with nothing to run after the branch, and that is
        # the whole of the difference.
        _settle_one(
            index.recognise(title=title, author=stored.author, isbn=stored.isbn),
            tally,
            load=lambda book_id: self._db.get_one(Book, book_id),
            # A title from the member's own server, so reporting it back to
            # that member discloses nothing they did not already have. Known
            # non-empty: the arm above returned on anything else.
            unmatched_title=title,
            create=lambda: self._create(stored, index),
            fill_gaps=lambda matched: _fill_opds_gaps(matched, stored),
            create_missing=create_missing,
        )

    def _create(self, stored: Stored, index: recognition.Index) -> Book:
        """Add a Book the member's server lists and this Library does not hold.

        **`ownership=OWNED`, where both other importers arrive at UNKNOWN**, and
        the difference is whose catalogue is speaking. A Goodreads export is a
        reading history and a MARC file is another institution's holdings;
        neither is evidence that this household has the book. A member's own
        library server is exactly that evidence, and an import that arrived
        UNKNOWN would make the one thing this route can establish something a
        person has to confirm by hand for every book they own.

        **No cover is fetched**, for `MarcImport._create`'s reason: a fetch per
        record over a whole library is thousands of round trips holding one
        request open. `POST /api/books/covers/backfill` does it afterwards.
        """
        book = Book(
            title=stored.title,
            author=stored.author,
            isbn=stored.isbn,
            added_by_user_id=self._member_id,
            ownership=OwnershipStatus.OWNED,
            record_origin=RecordOrigin.OPDS_IMPORT,
            record_modified_here=False,
        )
        self._db.add(book)
        self._db.flush()
        # Added owned, so numbered on adding as every other door does.
        at = datetime.now(UTC).replace(tzinfo=None)
        if book.take_accession():
            printing.queue_labels(self._db, [book.id], at)
        tallies.count_holding(self._db, book, None, at)
        index.remember(book)
        return book


def _fill_opds_gaps(book: Book, stored: Stored) -> bool:
    """Add what the member's server knows and this catalogue does not.

    **Never overwrites, and ownership is the one that needed a rule.** The other
    columns are filled where `evidence.is_empty`; `books.ownership` is never empty,
    so "the gap" has to be named, and it is `UNKNOWN`, which is the value
    `enums.OwnershipStatus` documents as "nobody has answered the question". A
    Book somebody set to NOT_OWNED, WITHDRAWN or LOST is left alone: they answered, and
    a feed does not overrule a person.

    The ISBN is deliberately not filled even when it is a gap. The add door
    refuses an ISBN any Book holds, whoever may see it, so writing one onto a
    matched Book would put it past that refusal, beside a Book this Member
    cannot see, and onto every copy of the instance. The record
    that carried it matched on its title, which is the weaker key, so this is
    also the case where the ISBN is least likely to be about the same book.
    """
    withheld = _withheld(book)
    values = {attribute: getattr(stored, attribute) for attribute in _OPDS_GAP_FIELDS}
    evidence.fill_gaps(book, values, withheld=withheld)
    if book.ownership == OwnershipStatus.UNKNOWN:
        book.ownership = OwnershipStatus.OWNED
        _count_held(book, numbered=book.take_accession())
    return _kept_back(book, values, withheld)


def _count_held(book: Book, *, numbered: bool) -> None:
    """Count an unconfirmed Book the feed confirmed as held: a copy added, in the session it is in.

    And queue its labels where taking it into stock just `numbered` it, as
    every door that numbers a copy does (`printing.queue_labels`).
    """
    db = object_session(book)
    if db is not None:
        at = datetime.now(UTC).replace(tzinfo=None)
        tallies.count_holding(db, book, OwnershipStatus.UNKNOWN, at)
        if numbered:
            printing.queue_labels(db, [book.id], at)
