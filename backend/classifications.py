"""The classifications table: what may be written to it, and how much.

Three rules live here and they are one rule seen at three distances, plus the
log helper the first of them needs.
`bounded_headings` decides which of a record's assertions this app can hold at
all. `SCHEME_ORDER` decides which of them survive when a book runs out of room.
`add_headings` puts the survivors on a Book without ever exceeding the ceiling or
depositing a heading twice.

**A module rather than three private functions in `routers/books.py`, which is
where all three were.** They gained a second caller when MARC import arrived:
MARC import writes a Book's headings out of an uploaded catalogue record and
has to obey the same ceiling, the same ordering and the same drop rule. A
router is the wrong place for a rule a domain module needs, and a second copy
of a ceiling is a ceiling that has stopped being one. The lookup path and the
import path now cannot disagree about what a book may carry, because there is
one implementation and no flag on it.

**Nothing here queries.** `add_headings` takes a Book somebody else resolved and adds
rows to it; `bounded_headings` takes a parser's output and touches no session
at all. The privacy rule is `shelf.py`'s and is applied before a Book reaches
either.

**How a scheme's numbers sort is not one of the three, and lives in
`filing.py`.** `SCHEME_ORDER` below decides which heading a full Book keeps, so
it reads like the place a shelf order would go, and it is not: it ranks whole
schemes against each other and a filing rule ranks numbers within one.
"""

import logging
from collections.abc import Iterable, Sequence
from typing import Final

from pydantic import ValidationError
from sqlalchemy import inspect
from sqlalchemy.orm import Session

import logs
from catalogue import Heading
from database import hold_book_ceilings
from enums import ClassificationScheme, HeadingKind
from errors import MetAnotherChange
from logvalues import clipped
from models import Book, Classification, filing_rules
from schemas.classification import MAX_CLASSIFICATIONS_PER_BOOK, ClassificationIn

logger = logging.getLogger("endpaper.classifications")


#: Which heading survives a full book, most worth keeping first.
#:
#: DDC leads because it is the only scheme a tag suggestion is projected from,
#: so losing it costs the member something visible. LCC next: a shelf
#: classification is one assertion per catalogue and the thing a MARC export
#: needs. The two subject vocabularies come after both, because a single record
#: supplies several of each (GND 2.20 per record over 85 live DNB records, LCSH
#: 2.03 per record that carries any over 900 live Library of Congress records,
#: both measured 2026-08-24) and an eighth subject heading is worth less than
#: another catalogue's Dewey number.
#:
#: **GND before LCSH, and the tie is broken on which `number` is stable.** They
#: are the same kind of assertion at nearly the same rate, so the reason has to
#: be the column: a GND row's number is an authority identifier that outlives
#: its own caption, and an LCSH row's number is the heading string itself,
#: which is precisely what moves when the Library of Congress revises a heading
#: (`Afro-Americans` became `African Americans`). The store exists to hold the
#: half that does not move, so the scheme that has one is kept first. Nothing
#: rendered a classification when this was written, so it was not a display
#: preference. That changed: a Book's headings are now shown, filtered and
#: sorted, and this order decides which of them a full Book keeps. It is
#: still a keeping rule rather than a display one, since nothing draws them
#: in this order, but it is no longer invisible when it drops one.
#:
#: A scheme missing from here sorts last rather than raising, which is every
#: scheme a library defined: no reader produces one, so only a member's own
#: post carries it, and the four a catalogue supplies keep their order.
SCHEME_ORDER: Final[dict[str, int]] = {
    ClassificationScheme.DDC: 0,
    ClassificationScheme.LCC: 1,
    ClassificationScheme.GND: 2,
    ClassificationScheme.LCSH: 3,
}


#: Which kind of heading survives a full book, most worth keeping first.
#:
#: A subject leads because it is what the store is for: `models.Classification`
#: opens "one published scheme's assertion about what a book is about", and the
#: other two are not that. A content type comes next because it is still about
#: the work, a genre or a form somebody would browse by. A carrier is last
#: because it describes the object in the member's hand, which they can see.
#:
#: **Only the carrier is demoted, and a content type deliberately ties with a
#: subject.** This outranks `SCHEME_ORDER`, so a rank of its own is a heading
#: dropped before every subject from every scheme. That is the right answer for
#: a disc and the wrong one for `Fiktionale Darstellung`, which is the heading
#: `#162` names as the reason not to refuse the content vocabulary at all: given
#: its own rank it would be dropped before any Library of Congress subject,
#: where `SCHEME_ORDER` alone had kept it ahead of one. So a content type ties
#: and falls through to the scheme order it had before, and the only behaviour
#: this changes is the carrier's.
#:
#: The tie is what makes that true, so it is a rank two of them share rather
#: than a comment saying they are close.
KIND_ORDER: Final[dict[HeadingKind, int]] = {
    HeadingKind.SUBJECT: 0,
    HeadingKind.CONTENT: 0,
    HeadingKind.CARRIER: 1,
}


def kind_of(kind: HeadingKind | None) -> HeadingKind:
    """What a heading asserts, reading an undeclared one as a subject.

    **The one place the null is interpreted**, so the fallback is stated once
    rather than at each of the readers. Every row written before
    `a1e7c93b60df` carries a null, as does every Dewey number and every call
    number today, and a subject is what all of those are.

    **Narrow rather than tolerant, and the first version was tolerant for a
    reason that turned out to be false.** It took `object` and degraded, citing
    `filing.sort_key_under` and the archive `backup.restore` inserts through Core.
    That analogy does not hold: `sort_key_under` **is** called on the restore
    value, at `backup._parse_row`, and this is not called on a column value
    anywhere. What guards the column is `ck_classifications_kind`, which is the
    strong side of the split `tests/test_house_rules.py` holds, so the tolerance
    guarded nothing while reading as though it did.
    """
    return kind if kind is not None else HeadingKind.SUBJECT


def bounded_headings(entries: Iterable[Heading]) -> list[ClassificationIn]:
    """The classifications in a catalogue record, through the schema a client posts.

    **An upstream catalogue is no more trusted than a browser.** The lookup
    response is a draft the client posts straight back, so a caption longer than
    the column or a number longer than `CLASSIFICATION_NUMBER_MAX` has to be
    refused here rather than accepted into a payload that then 422s on the way
    in. Nothing
    in a record is worth failing the whole lookup for, so a bad entry is
    dropped and logged and the rest of the record is answered.

    **Validated first, then truncated.** Slicing the input to
    `MAX_CLASSIFICATIONS_PER_BOOK` before the loop would let eight malformed
    entries hide a ninth good one, which is the opposite of what dropping a bad
    entry is for.

    **Ordered by kind, then by scheme, before the slice, and this is the only
    place that can be.** The kind leads: a disc the DNB wrote into a subject
    field is the first thing a full book should lose, and before this it was
    kept ahead of a Library of Congress subject heading because its number
    happened to be a GND one. A parser can only order the record in front of it,
    and by the time a list reaches here a merge has concatenated the headings of
    every catalogue whose reader builds a `Heading`: the
    leading source's subject headings sit in front of the second catalogue's
    Dewey number and the Library of Congress's call number, which are then the
    first things dropped. Ordering here is what makes "the Dewey number
    survives" true of a book rather than of a record.

    **A catalogue is not the only thing that builds one.** `marc._record` builds
    headings out of an uploaded file and `evidence.confirm_file_headings` hands
    them to this function.
    """
    headings: list[ClassificationIn] = []
    for entry in entries:
        try:
            headings.append(
                ClassificationIn(
                    scheme=entry.scheme,
                    number=entry.number,
                    label=entry.label,
                    kind=entry.kind,
                )
            )
        except ValidationError:
            logger.info(
                "Discarded an unusable classification: %s",
                clipped(entry),
                extra=logs.event("classification.discarded", reason="unusable"),
            )
    # Stable, so within one kind and scheme the catalogues keep the order they
    # answered in and the leading source still wins.
    headings.sort(
        key=lambda heading: (
            KIND_ORDER[kind_of(heading.kind)],
            SCHEME_ORDER.get(heading.scheme, len(SCHEME_ORDER)),
        )
    )
    return headings[:MAX_CLASSIFICATIONS_PER_BOOK]


def _key(scheme: str, number: str) -> tuple[str, str]:
    """The pair the unique index is on, with the scheme as the plain code.

    A heading from a reader carries a `ClassificationScheme`, and a stored row
    or a member's post carries a `str`. `str()` makes the three one type, so
    the comparison does not rest on the enum being a `StrEnum`.
    """
    return str(scheme), number


def _headings_to_add(
    stored: Sequence[Classification], headings: Sequence[ClassificationIn]
) -> dict[tuple[str, str], ClassificationIn]:
    """The headings `add_headings` inserts into `stored` as loaded, by `_key`.

    **The one place that says whether a row is added**: the check before the
    lock reads whether this is empty, and the insert loop writes only what it
    returns. Two statements of the rule would let an edit give the loop a new
    insert case that the check does not know, and every insert follows the lock
    only while the two agree. A heading already stored, a repeat within
    `headings` and one past the ceiling are not in it.
    """
    held = {_key(entry.scheme, entry.number) for entry in stored}
    room = MAX_CLASSIFICATIONS_PER_BOOK - len(stored)
    adds: dict[tuple[str, str], ClassificationIn] = {}
    for heading in headings:
        if len(adds) >= room:
            break
        key = _key(heading.scheme, heading.number)
        if key not in held and key not in adds:
            adds[key] = heading
    return adds


def add_headings(book: Book, headings: Sequence[ClassificationIn], db: Session) -> list[str]:
    """Add or complete this book's headings. Returns the numbers it **changed**.

    **Returning a filled in caption as a change is load bearing**, not
    bookkeeping. `apply_enrichment` commits only `if updated:`, and `get_db`
    closes the session in its `finally` without committing, so a call that
    returned `[]` after setting `stored.label` would have the caption rolled
    back and lost. That is reachable: the DNB answers
    `650 $0 (DE-588)4026894-9 $a Informatik` where a stored row from an earlier
    run carries the number and no caption, so a book already complete in every
    column gains nothing but the caption.

    The example used to be a Dewey one, and it stopped being possible on
    2026-08-24: no source captions a Dewey number now that the DNB reads MARC
    082, which carries the notation alone. GND is where a caption arrives.

    **Additive, and never a replacement.** Selecting the same Catalogue record
    may happen more than once. A writer that replaced the set would churn the
    table on every selection, and one that appended blindly would deposit a
    second copy of every heading.
    `uq_classifications_instance_scheme_number` refuses the second copy at the
    database, and this refuses it before the flush, where there is still a
    request to answer.

    Deduplicated **within** the payload too. A client may post the same number
    twice (two catalogues agreed), and two identical rows in one flush trip the
    index rather than the check above.

    A label is never overwritten: a heading already stored came from a
    catalogue too, and the last writer is not the better one. Filling in a
    missing one is the exception, because a caption where there was none is
    strictly more than before.

    **`kind` fills in on the same rule, and that is the only thing that ever
    corrects a row written before `a1e7c93b60df`.** Those rows carry a null
    because the `$2` that would have said was never stored, so no migration can
    tell a disc from a subject among them; a record that declares one is the
    only place the answer exists. It reaches a book when that book is next
    enriched and not before, which is worth knowing rather than assuming. Not an
    overwrite, for the same reason the caption is not: a stored `subject` came
    from a catalogue saying so.

    **The ceiling is counted against the book, not against the payload.** Every
    caller is bounded per request and this writer is additive across requests,
    so without the count here the per book total is unbounded: `enrich/apply`
    takes a client supplied `BookMatch`, makes no outbound call and therefore
    carries no rate limiter, and eight rows per call times any number of calls
    is a stored denial of service that every listing pays for, since
    `books_to_out` selectin-loads this relationship onto every row of every
    page.

    **The count is read under `database.hold_book_ceilings`**, the lock a merge
    takes for its keeper: without it a merge carrying headings onto this Book
    between the read and the commit lands it past the ceiling. So the stored
    headings are re-read after the lock, flushed first so the ones an earlier
    call in this transaction added are among them. A Book not yet in the
    database has no other writer and takes neither.

    **Only when the loaded headings show a row this call would add.** The lock
    holds the Book against every edit until the transaction ends, which for a
    MARC import is the end of the file, so a re-import adding nothing must not
    take it. The check reads without the lock and may be stale, but stale it
    errs one way: a heading it thinks stored, or a ceiling it thinks reached,
    makes this call add less, and every insert below follows the lock and the
    re-read. Filling in a caption or a kind adds no row.
    """
    headings = _quoting_a_scheme(headings, db)
    if not headings:
        return []
    _hold_if_adding(book, headings, db)
    adds = _headings_to_add(book.classifications, headings)
    existing = {_key(entry.scheme, entry.number): entry for entry in book.classifications}
    changed: list[str] = []
    for heading in headings:
        key = _key(heading.scheme, heading.number)
        stored = existing.get(key)
        if stored is not None:
            if _fill_in(stored, heading):
                changed.append(heading.number)
            continue
        new = adds.get(key)
        if new is None:
            logger.info(
                "Book %s already carries %d classifications; dropping %r",
                book.id,
                len(existing),
                heading.number,
                extra=logs.event(
                    "classification.dropped", book_id=book.id, count=len(existing), reason="limit"
                ),
            )
            continue
        row = Classification(
            instance=book.instance,
            scheme=new.scheme,
            number=new.number,
            label=new.label,
            kind=new.kind,
        )
        db.add(row)
        existing[key] = row
        changed.append(heading.number)
    return changed


def _quoting_a_scheme(headings: Sequence[ClassificationIn], db: Session) -> Sequence[ClassificationIn]:
    """`headings` less any whose scheme has no row, each dropped with a log line.

    **Dropped rather than refused** on the paths that reach here with one, a
    MARC upload and a catalogue lookup, by `bounded_headings`' rule: a record
    is a third party's, and one heading under a scheme nobody defined should
    not fail the whole book, which `fk_classifications_scheme` would do at the
    flush as a 500. A member's own post is refused before this, with a 422
    naming the field (`routers.books._refuse_unknown_schemes`).
    """
    unknown = set(unknown_schemes(headings, db))
    for index in sorted(unknown):
        logger.info(
            "Discarded a classification under a scheme with no row: %s",
            clipped(headings[index].scheme),
            extra=logs.event("classification.discarded", reason="unknown_scheme"),
        )
    return (
        [heading for index, heading in enumerate(headings) if index not in unknown] if unknown else headings
    )


def unknown_schemes(headings: Sequence[ClassificationIn], db: Session) -> list[int]:
    """The positions in `headings` of each heading whose scheme has no row.

    The table is read only where a heading names a scheme outside
    `ClassificationScheme`, whose rows cannot be deleted, so a catalogue's
    headings cost no statement here.
    """
    if all(heading.scheme in ClassificationScheme for heading in headings):
        return []
    known = filing_rules(db)
    return [index for index, heading in enumerate(headings) if heading.scheme not in known]


def _hold_if_adding(book: Book, headings: Sequence[ClassificationIn], db: Session) -> None:
    """Take `add_headings`' lock and re-read the stored headings, where this
    call would add a row to a Book already in the database.

    The two conditions and why each is there are `add_headings`' last two
    paragraphs."""
    if inspect(book).persistent and _headings_to_add(book.classifications, headings):
        if not hold_book_ceilings(db, book.id):
            raise MetAnotherChange
        db.flush()
        # The instance too: a merge that committed while this waited may have
        # moved the Book onto the keeper's and swept the old one, and a row
        # added to the old one is refused by its foreign key as a 500.
        db.refresh(book, ["instance_id", "instance"])
        db.refresh(book.instance, ["classifications"])


def _fill_in(stored: Classification, heading: ClassificationIn) -> bool:
    """Give a stored heading the caption and the kind it lacks from `heading`,
    never overwriting either, and say whether it gained one."""
    filled = False
    if stored.label is None and heading.label is not None:
        stored.label = heading.label
        filled = True
    if stored.kind is None and heading.kind is not None:
        stored.kind = heading.kind
        filled = True
    return filled
