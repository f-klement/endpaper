"""Applying outside evidence to a Book that already exists, under a named policy.

A Catalogue record, a matched candidate a Member picked, or a row of an imported
file is evidence: somebody else's statement about a Book this Library already
holds (ADR 0004). Five writers used to apply one, each with its own rules, and two
definitions of empty between them. This module is the one place that decides:

- **what empty is**: `is_empty`, None or a blank string, for every policy. A
  stored blank is a gap to fill, an incoming blank asserts nothing, and a column
  a refresh clears is written null, never blank;
- **which columns evidence may reach**: cells of `book_columns`, never
  `WORK_IDENTITY` outside a refresh, never `SELECTED_ONLY` from a record no
  Member selected (but `google_books_id` from a lookup by that same id,
  `apply_own_volume`), never what a row claims about the Library;
- **bounding**: a record is held to `BookMatch` field by field before it writes;
- **cover precedence**: a cover a Member uploaded outranks any remote one;
- **what an applied record does to provenance**: `touched` sets
  `books.record_modified_here` when a work fact changed, and a refresh, which
  replaces the record, names its catalogue as the origin instead;
- **whether Classifications cross**: only through a door a Member's choice
  opened, which is ADR 0006 held by which door a caller can reach. `confirm`
  is the door for a record a Member selected, `confirm_file_headings` for
  a MARC file a Member chose to import, `confirm_harvested_headings` for
  a harvested Book's pending set an admin confirmed, and `confirm_picked_heading`
  for a heading a Member picked on the Book's heading field.

What stays with the caller: fetching the cover (`routers/books._store_cover`,
which the create paths share and which runs on a thread from a coroutine) and the
commit. Ownership on an OPDS sync stays with `importing`, because its gap is
`UNKNOWN` rather than an empty value.
"""

import logging
from collections.abc import Collection, Iterable, Mapping, Sequence
from enum import Enum
from typing import Any, Final

from pydantic import ValidationError
from sqlalchemy.orm import Session

import book_columns
import covers
import logs
from catalogue import Heading, Record
from classifications import add_headings, bounded_headings
from enums import RecordOrigin
from logvalues import clipped
from models import Book, blank_as_none
from schemas import BookMatch
from schemas.classification import ClassificationIn

logger = logging.getLogger("endpaper.evidence")


class Policy(Enum):
    """How a piece of evidence meets what the Book already holds."""

    #: Write only where the Book holds nothing. The default everywhere: a value a
    #: Member typed outranks a stranger's record, because the person holding the
    #: copy knows more about it.
    FILL_GAPS = "fill_gaps"
    #: Write every column the evidence asserts, for a stored record known to be
    #: wrong. A Member asks for it with `overwrite`.
    OVERWRITE = "overwrite"
    #: `PUT /{book_id}/refresh`: rewrite `REFRESHED` and the cover from the record
    #: the Book's own ISBN found. The only policy that writes `title`.
    REFRESH = "refresh"


#: The columns a refresh rewrites besides the cover, which with it are ten.
#:
#: It writes `title`, which the other policies leave alone as work identity,
#: because the record was found by this Book's own ISBN. Why it skips
#: `categories`, the series fields and `google_books_id` is in
#: `docs/decisions.md`.
REFRESHED: Final[tuple[str, ...]] = (
    "title",
    "subtitle",
    "author",
    "publisher",
    "year",
    "description",
    "language",
    "page_count",
    "contents_note",
)

#: The work's details a record nobody selected does not write: `categories`, the
#: series fields and `google_books_id`. Such a record writes what a refresh
#: writes and no more, owner's ruling of 2026-10-15, with one exception:
#: `apply_own_volume` writes `google_books_id` when it equals the id looked up.
#: The id is an identity claim, which volume this Book is, and a wrong one
#: silently drops the Book out of the identifier backfill's candidates. Derived
#: from `REFRESHED` so the two unselected paths cannot drift apart.
SELECTED_ONLY: Final[tuple[str, ...]] = tuple(
    name for name in book_columns.WORK_DETAIL if name not in REFRESHED
)

#: The columns a refresh clears when the source no longer asserts them: five of
#: `REFRESHED`, and the cover unless the Member uploaded it. The other four keep
#: what the Book had: `title` because the column is not nullable, `language`,
#: `page_count` and `contents_note` because a source lacking one should not
#: delete it. Only MARC sources carry a contents note, so Google's silence on
#: one says nothing (lead's ruling of 2026-12-14).
_CLEARED_BY_REFRESH: Final = frozenset(
    {"subtitle", "author", "publisher", "year", "description", "cover_url"}
)

#: The columns `fill_gaps` may write: the work's details, and `format`, because
#: the CSV importer reads a Member's own shelf export, which describes their
#: copy. The copy's other details are out: no importer names one, and a file
#: naming the shelf or the collection of a matched Book would be filing it.
#: Identity and standing are out, as they are for a merge. The cover is out
#: because it has its own precedence and no importer fetches one.
_FILLABLE: Final = frozenset(book_columns.WORK_DETAIL) | {"format"}

#: The columns whose change `touched` counts: the record's description.
_DESCRIPTION: Final = frozenset(book_columns.WORK_FACTS)


def is_empty(value: object) -> bool:
    """Whether a value is absent: None or a blank string, for every policy.

    A stored blank is a gap rather than a value somebody chose, and an incoming
    blank asserts nothing. Before this, enrichment held that and the importers
    held only None, so one Book took a publisher from Google and refused the same
    one from a file. Blank is `models.blank_as_none`'s, the rule every write of
    a `Book` stores by, so a record and a request cannot disagree on it.
    """
    return blank_as_none(value) is None


def apply_record(book: Book, record: Record, policy: Policy) -> list[str]:
    """Apply one catalogue record to `book`, returning the columns that changed.

    No Classification crosses, under any policy: nobody selected this record.
    `as_match()` carries none and this door reads none.

    `FILL_GAPS` and `OVERWRITE` write `book_columns.WORK_DETAIL` less
    `SELECTED_ONLY`, and the cover, off the record bounded by `BookMatch` one
    field at a time. `REFRESH` writes
    `REFRESHED` and the cover straight off the record: `Record.__post_init__`
    already cleared every scalar the columns cannot hold, so a value too wide
    arrives as None and is read like a source that carries no such field.
    """
    if policy is Policy.REFRESH:
        changed = _write(book, {name: getattr(record, name) for name in REFRESHED}, policy)
        if _write_cover(book, record.cover_url, policy):
            changed.append("cover_url")
        _replaced(book, record, changed)
        return changed
    return _apply_match(book, _unselected(record, SELECTED_ONLY), policy)


def apply_own_volume(book: Book, record: Record, volume_id: str, policy: Policy) -> list[str]:
    """Apply the record a lookup by the Book's own `volume_id` returned.

    The door for the identifier backfill and for `POST /{id}/enrich` when the
    volume id is what found the record. What `apply_record` writes, and
    `google_books_id` as well, **only where the record's id is `volume_id`**:
    then the id is the one the Member's own import carried rather than a
    guess. Compared here rather than trusted to the caller, because
    `google_books.lookup_by_volume_id` checks that the payload's id is a
    volume id, not that it is the one asked for, and a caller's flag is one
    edit from covering a title search. Writing it is what takes the Book out
    of the backfill's candidate set.

    `REFRESH` is refused, for `confirm`'s reason: it reads a `Record` whole
    rather than through a match.
    """
    if policy is Policy.REFRESH:
        raise ValueError("A refresh is found by ISBN, not by a volume id")
    withheld = tuple(
        name for name in SELECTED_ONLY if name != "google_books_id" or record.google_books_id != volume_id
    )
    return _apply_match(book, _unselected(record, withheld), policy)


def confirm(book: Book, match: BookMatch, db: Session, policy: Policy) -> list[str]:
    """Apply a record a Member selected, Classifications included.

    Of the writers applying a catalogue's answer, the one door through which a
    Catalogue record's Classifications reach an existing Book (ADR 0006):
    selecting the row confirms the whole record. The body arrives validated by
    `BookMatch`, so its headings go in as they are.

    `REFRESH` is refused: a refresh selects no record, and its policy reads a
    `Record` rather than a match.
    """
    if policy is Policy.REFRESH:
        raise ValueError("A refresh selects no record, so it confirms nothing")
    changed = _apply_match(book, match, policy)
    if add_headings(book, match.classifications, db):
        changed.append("classifications")
    return changed


def confirm_file_headings(book: Book, headings: Sequence[Heading], db: Session) -> list[str]:
    """Add an imported MARC file's headings to `book`, returning the numbers changed.

    The importer's door for Classifications, matched Book or created one.
    Choosing the file is the confirmation, as selecting a picker row is for
    `confirm`, so nothing waits on a Member afterwards.

    `bounded_headings` drops an entry the column cannot hold and `add_headings`
    counts what the Book already carries, so neither a long caption nor a
    repeated import can push a Book past the ceiling.
    """
    return add_headings(book, bounded_headings(headings), db)


def confirm_harvested_headings(book: Book, headings: Sequence[ClassificationIn], db: Session) -> list[str]:
    """Add the pending headings an admin confirmed to `book`, returning the numbers changed.

    `pending_headings.confirm`'s door. A harvest raised them and wrote none
    (`models.PendingHeading`); the admin confirming the Book's whole set is the
    choice ADR 0006 asks for, as selecting a picker row is for `confirm`. The
    headings arrive through `ClassificationIn`, so `add_headings` takes them as
    they are, and counts the ceiling against what the Book carries.
    """
    return add_headings(book, headings, db)


def confirm_picked_heading(book: Book, heading: ClassificationIn, db: Session) -> list[str]:
    """Add the one heading a Member picked on `book`'s heading field, returning
    the numbers changed.

    `routers.books.add_heading`'s door. The pick is the Member's choice ADR 0006
    asks for, made on this Book rather than on a record, so there is no record to
    review first. `add_headings` counts the ceiling against what the Book carries.
    """
    return add_headings(book, [heading], db)


def fill_gaps(book: Book, values: Mapping[str, object], *, withheld: Collection[str] = ()) -> list[str]:
    """Fill the columns `book` holds nothing in from an imported file's values.

    The importers' door. Which columns each importer names stays at that
    importer (ADR 0008): MARC and OPDS by a tuple, CSV by its own literal. This
    refuses a name outside the work's details and `format`, so a mistake there
    is a `ValueError` in the suite rather than a write. A name in `withheld` is
    not written, which is how an importer skips the shared description of a
    private copy (`importing._withheld`).
    """
    unfillable = set(values) - _FILLABLE
    if unfillable:
        raise ValueError(f"No imported file may fill {sorted(unfillable)}")
    allowed = {name: value for name, value in values.items() if name not in withheld}
    changed = _write(book, allowed, Policy.FILL_GAPS)
    touched(book, changed)
    return changed


def would_fill(book: Book, values: Mapping[str, object]) -> list[str]:
    """The names of `values` that `fill_gaps` would write on `book`, writing nothing.

    How an importer tells a withheld name that cost the file a value from one
    whose gap was filled long ago: only the first is a description left as it
    was (`importing._kept_back`). The same `_policy_keeps` as the write, so the
    two cannot disagree about what a gap is.
    """
    return [
        name
        for name, incoming in values.items()
        if not _policy_keeps(name, incoming, getattr(book, name), Policy.FILL_GAPS)
    ]


def touched(book: Book, changed: Iterable[str]) -> None:
    """Mark `book`'s record as changed here when `changed` names a work fact.

    The one rule every writer after the create shares: the edit route, the
    importers' gap fill, enrichment and a merge's absorb. Who changed it does
    not matter, a member or a catalogue answering a request made here; what
    the flag answers is whether the record is still as it arrived. The origin
    is kept, because the record still came from there (`models.Book`).

    **A work fact, never the cover or a child row.** `book_columns.WORK_FACTS`
    is the record's description; a cover is an image beside it and a heading or
    identifier is a row of its own, and neither is what MARC's `040 $d` says
    was modified.
    """
    if _DESCRIPTION.intersection(changed):
        book.record_modified_here = True


def _replaced(book: Book, record: Record, changed: list[str]) -> None:
    """What a refresh does to provenance: the record is now the catalogue's.

    A refresh rewrites the description from the record the Book's own ISBN
    found, so the origin becomes the catalogue leading that record and the flag
    clears, changed or not: what the row describes is now that record. **A
    record no catalogue on the roster leads** names no origin, so it is an
    ordinary change, flagged and keeping the origin, rather than an origin
    erased.

    **A typed catalogue's record names which one** (owner, Q219), and any other
    origin clears that name, so a refresh from the roster does not leave the
    typed catalogue a record no longer comes from. The key is the row the
    lookup was just asked through; one removed during the request is refused
    by the foreign key at the commit rather than stored dangling.
    """
    origin = RecordOrigin.of_catalogue(record.leading)
    if origin is None:
        touched(book, changed)
        return
    book.record_origin = origin
    book.record_modified_here = False
    book.record_typed_catalogue = record.typed_catalogue


def _apply_match(book: Book, match: BookMatch, policy: Policy) -> list[str]:
    """Copy a validated match onto `book` under `FILL_GAPS` or `OVERWRITE`.

    **A `BookMatch` rather than a dictionary, and that is the bound rather than a
    tidier signature.** Every value written here came from outside the library,
    and until 2026-09-03 one route validated its dictionary and the other did not:
    `series_index` was the sharp one, since `routers/books.list_series` computes
    `set(range(1, max(held) + 1))` over the column for every member. A dictionary
    raises on the first `getattr` rather than writing anything.

    **The loop's set is asked for, not written out**: `book_columns.WORK_DETAIL`,
    the descriptive facts a merge also absorbs and the MARC importer narrows.
    """
    values: dict[str, object] = {}
    for name in book_columns.WORK_DETAIL:
        values[name] = getattr(match, name)
    changed = _write(book, values, policy)
    if _write_cover(book, match.cover_url, policy):
        changed.append("cover_url")
    touched(book, changed)
    return changed


def _unselected(record: Record, withheld: tuple[str, ...]) -> BookMatch:
    """A record nobody selected, bounded, asserting nothing about `withheld`.

    Cleared on the match rather than skipped in `_apply_match`'s loop, so that
    loop stays the one set `confirm` writes. A cleared field asserts nothing
    under `FILL_GAPS` and `OVERWRITE` alike, which `_write` already holds.
    """
    match = _bounded_match(record.as_match())
    return match.model_copy(update=dict.fromkeys(withheld))


def _write(book: Book, values: Mapping[str, object], policy: Policy) -> list[str]:
    """Write each value the policy allows, returning the names that changed."""
    changed: list[str] = []
    for name, incoming in values.items():
        current = getattr(book, name)
        if _policy_keeps(name, incoming, current, policy):
            continue
        if is_empty(incoming):
            # Compared as null, which is what `Book` stores for a blank:
            # compared as the blank, a column already null would be reported
            # changed on every refresh.
            incoming = None
        if current == incoming:
            continue
        setattr(book, name, incoming)
        changed.append(name)
    return changed


def _policy_keeps(name: str, incoming: object, current: object, policy: Policy) -> bool:
    """Whether `policy` leaves the column `name` as it is, whatever `incoming` says."""
    if is_empty(incoming):
        # An absent value asserts nothing, except where a refresh reads the
        # source's silence as the source no longer asserting it.
        return not (policy is Policy.REFRESH and name in _CLEARED_BY_REFRESH)
    return policy is Policy.FILL_GAPS and not is_empty(current)


def _write_cover(book: Book, incoming: str | None, policy: Policy) -> bool:
    """Apply the cover precedence, returning whether `cover_url` changed.

    A cover the Member uploaded outranks any remote one under every policy, and
    `covers.is_local` is the only reader of the prefix that decides it: a literal
    here would not follow the constant, and this writer would then overrule an
    upload with the stored row looking correct.

    Below that it is any other column under `_write`, one a refresh clears: a
    refresh replaces the cover with the record's, clearing it where the record
    has none.

    **An incoming held cover changes nothing.** It can only be a member's choice
    on `enrich/apply`, and only an upload or a swap puts a held file on an
    instance: stored, it would be read as naming another instance's file.
    """
    if covers.is_local(book.cover_url) or covers.is_local(incoming):
        return False
    return bool(_write(book, {"cover_url": incoming}, policy))


def _bounded_match(fields: dict[str, Any]) -> BookMatch:
    """One catalogue record as a bounded match, dropping what the columns cannot hold.

    **The field rather than the record, which is the opposite of
    `routers/books._match_rows` and is deliberate.** A search page can afford to
    lose one row of many; an enrichment answer is about the book in hand, so
    losing it whole would answer "nothing found" for a book the catalogue does
    hold. A cleared field is a gap the member can see and fill; a dropped record
    is a question answered wrongly.
    """
    kept = dict(fields)
    for _ in range(len(kept) + 1):
        try:
            return BookMatch(**kept)
        except ValidationError as exc:
            refused = {str(error["loc"][0]) for error in exc.errors() if error["loc"]} & kept.keys()
            if not refused:
                break
            logger.info(
                "Dropped %s from a record from %s: the column cannot hold it",
                ", ".join(sorted(refused)),
                clipped(fields.get("source")),
                extra=logs.event(
                    "record_field.dropped",
                    source=clipped(fields.get("source")),
                    dropped=sorted(refused),
                    reason="schema",
                ),
            )
            for name in refused:
                del kept[name]

    logger.info(
        "Discarded a record from %s the schema refused whole",
        clipped(fields.get("source")),
        extra=logs.event("record.discarded", source=clipped(fields.get("source")), reason="schema"),
    )
    return BookMatch.model_construct()
