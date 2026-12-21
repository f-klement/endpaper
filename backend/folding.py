"""What becomes of everything pointing at a Book when two Books turn out to be one.

`fold` is the door. Behind it: which of `books`' and `instances`' child tables
move to the survivor, how each resolves a row the survivor already holds, which
of them are capped, and the order the writes happen in so the unique indexes hold.

**The set of tables is derived, not listed.** `TRANSFERS` declares one policy
per child of `books` and this module refuses to import when that set and
`models.children_of_books` disagree. Delete the check and a child table added to
the schema is cascade deleted on every merge with nothing red, which is the
state this module was written out of: ten hand written blocks in a route handler
with nothing relating them to `Book`'s ten child collections, and seven test
docstrings in seven files each independently warning that the cascade would
silently destroy one table.

**Here rather than in `routers/books.py`, and that is not the split ADR 0008
refuses.** That refusal is of a split by resource, which publishes helpers and
lets no caller stop knowing anything. This is a concept: a caller stops knowing
the ten tables, the four collision rules, the three ceilings, the single open
loan invariant and the accession release ordering. It also restores that ADR's own
rule that a router is the one place shallowness is correct, which 67 statements
of transfer policy had stopped being.
"""

import logging
from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy import Table
from sqlalchemy.orm import Session

import custom_fields
import digital_copies
import evidence
import file_references
import lending
import logs
import patrons
import printing
import reading
import shelf
from book_columns import DESCRIBED_BY_THE_INSTANCE, FILLABLE_FROM_ANOTHER_ROW, INSTANCE_TEXT
from database import Base, hold_book_ceilings
from enums import BookIdentifierScheme, OwnershipStatus
from errors import MetAnotherChange
from models import (
    MAX_ONLINE_LINKS_PER_BOOK,
    AccessRequest,
    Book,
    BookIdentifier,
    Classification,
    CoverImage,
    DigitalCopy,
    DigitalLoan,
    DigitalReference,
    Highlight,
    Hold,
    KosyncDocument,
    Loan,
    LoanRequest,
    Note,
    OnlineLink,
    PatronListEntry,
    PendingHeading,
    Pickup,
    PrintJobItem,
    Quote,
    ReadingProgress,
    ReadwiseBook,
    RecordReport,
    book_tags,
    children_of_books,
    children_of_instances,
)
from schemas import (
    MAX_CLASSIFICATIONS_PER_BOOK,
    MAX_DIGITAL_REFERENCES_PER_BOOK,
    MAX_IDENTIFIERS_PER_BOOK,
)

logger = logging.getLogger("endpaper.folding")


# ── The Books in hand ─────────────────────────────────────────────────────────


@dataclass(frozen=True)
class _Fold:
    """The Books one merge is folding: the survivor, and the rows about to go.

    Private, like `_Transfer` below: `fold` is this module's whole door, and a
    name nothing outside calls is surface a reader has to learn for nothing.

    Handed to every `_Transfer.carry`, so a policy takes one argument and gets
    everything any of them needs. The ids sit beside the objects because most
    transfers query by id, while the tag union is the one that needs the
    losers' loaded collections.
    """

    db: Session
    keeper: Book
    losers: Sequence[Book]
    loser_ids: Sequence[int]
    #: The losers' instances the keeper does not already describe them by.
    loser_instance_ids: Sequence[int]
    #: Whether only the keeper's adder's items follow it (`_Collapse`).
    adder_only: bool
    #: The Books in hand whose instance's headings, identifiers and links the
    #: keeper's instance takes, in rank order (`_carried`).
    carried: Sequence[Book] = ()
    #: Whether the keeper's instance keeps its own: false where its audience
    #: is narrower than the winner's (`_keeps_its_own`).
    keeps_its_own: bool = True


type Carry = Callable[[_Fold], None]


@dataclass(frozen=True)
class _Transfer:
    """What becomes of one child table's rows when the Book they point at loses.

    `table` is the `Table` object and not its name. A mistyped table is then an
    import error rather than a silent disagreement with the derived set, and the
    name the completeness check compares is read off the object.
    """

    table: Table
    carry: Carry


def _table(name: str) -> Table:
    """The `Table` of that name, and the same object the derivation sees.

    Read out of `Base.metadata` rather than off a class attribute, which is
    typed `FromClause` because a class may be mapped to a select. Identity is
    what the completeness check compares, so the two sides have to be one object
    rather than two readings of one name, and a name that is not in the schema
    fails this call rather than the check below.

    A name rather than the class, because two of these tables are owned by
    another module and naming their class here is the import that module's own
    guard refuses: see `reading.RECORDS_TABLE`.
    """
    return Base.metadata.tables[name]


# ── The four collision rules ──────────────────────────────────────────────────


def _union_tags(fold: _Fold) -> None:
    """A set union, since `book_tags` has no payload beyond the pair.

    **No ceiling, deliberately.** `tags.attach` holds `MAX_TAGS_PER_BOOK` against
    every writer naming a tag, and a merge names none: dropping one here would
    lose a name off a member's own shelf that nothing puts back.
    """
    existing = {tag.id for tag in fold.keeper.tags}
    for loser in fold.losers:
        for tag in loser.tags:
            if tag.id not in existing:
                fold.keeper.tags.append(tag)
                existing.add(tag.id)
        loser.tags.clear()


def _moves_wholesale(model: Any) -> Carry:
    """Every row travels: the table carries no uniqueness of its own to resolve.

    Assigned object by object rather than with a bulk UPDATE. A bulk update with
    `synchronize_session=False` leaves the session's loaded collections stale,
    and the delete that follows would cascade straight through them.
    """

    def carry(fold: _Fold) -> None:
        for row in fold.db.query(model).filter(model.book_id.in_(fold.loser_ids)).all():
            row.book_id = fold.keeper.id

    return carry


@dataclass(frozen=True)
class _Capped:
    """A capped table's rule: what a repeat is, what it gives up, and where it stops.

    Shared by the capped child of `books` (`_deduplicated`) and the capped
    children of `instances` (`_Describing`), so the comparison against the
    ceiling is written once: written out per table it was three chances for a
    ceiling to be forgotten and three `>=` comparisons to drift.
    """

    model: Any
    held: Callable[[Book], list[Any]]
    key: Callable[[Any], Hashable]
    ceiling: int
    absorb: Callable[[Any, Any], None] | None = None

    def admits(self, fold: _Fold, kept: dict[Hashable, Any], row: Any) -> bool:
        """Whether `row` joins the survivor's `kept`; a repeat gives up what `absorb` takes first.

        **The overflow is refused and logged by its book and table, never its
        value.** It is a loss: the value came from a Member or from a catalogue and
        nothing regenerates it. But an online link's value is its whole URL, which
        may carry a token, and an identifier's is what a member typed.
        """
        token = self.key(row)
        survivor = kept.get(token)
        if survivor is not None:
            if self.absorb is not None:
                self.absorb(survivor, row)
            return False
        if len(kept) >= self.ceiling:
            logger.info(
                "Book %s is at the %s ceiling; merge drops a row",
                fold.keeper.id,
                self.model.__tablename__,
                extra=logs.event("merge_row.dropped", book_id=fold.keeper.id, table=self.model.__tablename__),
            )
            return False
        return True


def _deduplicated(
    model: Any,
    *,
    held: Callable[[Book], list[Any]],
    key: Callable[[Any], Hashable],
    ceiling: int,
    absorb: Callable[[Any, Any], None] | None = None,
) -> Carry:
    """A capped child of `books`, whose unique index would refuse the flush.

    Order the losers' rows by id, key them, resolve a row the survivor already
    holds, refuse past the ceiling (`_Capped.admits`), repoint what is left. A
    table that needs no ceiling does not reach this constructor at all.

    **`ceiling` is the constant that already binds the table's other writer**,
    passed in rather than restated. A merge takes up to 20 Books in one request
    carrying no rate limiter, so an uncapped move is a stored write nobody
    bounded: one request would put 8 x 19 = 152 headings on the survivor, which
    is then the baseline for the next merge, and every listing pays for it
    because `books_to_out` selectin loads these relationships onto every row of
    every page. An invariant stated "full stop" with one writer exempt from it
    is worse than a cap that admits it is soft.

    **Keeper first, then losers in id order**, so what survives is what was
    already stored. Same tie break as `classifications.add_headings`.

    `absorb` is what a repeat gives up before it goes, and the table without
    one is the difference worth reading: a caption or a fingerprint where there
    was none is strictly more than before, and a second exact identifier is not.
    A refused row is deleted.
    """
    rule = _Capped(model, held, key, ceiling, absorb)

    def carry(fold: _Fold) -> None:
        kept = {key(row): row for row in held(fold.keeper)}
        for row in fold.db.query(model).filter(model.book_id.in_(fold.loser_ids)).order_by(model.id).all():
            if not rule.admits(fold, kept, row):
                fold.db.delete(row)
                continue
            row.book_id = fold.keeper.id
            kept[key(row)] = row

    return carry


def _absorb_heading(survivor: Classification, losing: Classification) -> None:
    """A losing heading fills the survivor's gaps before it goes.

    The keeper may hold `(ddc, 004, NULL)` from K10plus while the loser holds
    `(ddc, 004, "Informatik")` from the DNB, and deleting that row without
    taking its caption loses the caption for good: nothing re-enriches a
    survivor.

    **And its kind, on the same rule and for a sharper reason**: the loser's row
    may be the corrected one. Only a record that declares a `$2` ever sets it,
    so a merge dropping the half that had it would put a disc back among the
    subjects with nothing to see.
    """
    if survivor.label is None and losing.label is not None:
        survivor.label = losing.label
    if survivor.kind is None and losing.kind is not None:
        survivor.kind = losing.kind


def _carry_highlights(fold: _Fold) -> None:
    """Every highlight travels, and arrives private.

    **A highlight that changes Book is private again, on every path.** Sharing
    chose one Book's readers; the survivor's are another audience, which its
    author never chose, and folding a private Book into a public one would
    otherwise publish every mark shared on it. `highlights.write` applies the
    same rule to a re-import that moves a row.
    """
    for row in fold.db.query(Highlight).filter(Highlight.book_id.in_(fold.loser_ids)).all():
        row.book_id = fold.keeper.id
        row.is_shared = False


def _carry_loans(fold: _Fold) -> None:
    """Loans move whole. No loser is out: `merge_books` refuses one (Q229).

    So the keeper's open loan, if any, stays the only one. A fold that did
    move an open loan onto a lent keeper fails `uq_loans_one_open_per_book` at
    the flush, which `merge_books` answers as its 409 for a loser lent while it
    ran; closing one here instead would return a patron's copy unseen and
    uncharged.
    """
    for loan in fold.db.query(Loan).filter(Loan.book_id.in_(fold.loser_ids)).all():
        loan.book_id = fold.keeper.id
    # What the losers' deleted loans left goes with their live ones. Here and not
    # in `TRANSFERS`: `circulation_months` has no foreign key, so it is no child
    # of `books` and the derived set never names it. Without this call the
    # cascade leaves it alone and the loser's months stay under a dead id.
    lending.carry_months(fold.db, fold.keeper, fold.losers)


class HeldTwice(Exception):
    """A merge would leave one copy claimed twice: put aside for two live
    pickups, or put aside for one while it is on loan.

    `uq_pickups_one_live_per_book` allows one pickup, and a held copy is lent
    to its own borrower alone, so a loan beside it would leave the pickup on a
    copy nobody has. Neither claim can be dropped for the other, so the merge is
    refused before its commit and the caller rolls it back. Cancelling the
    pickup or returning the loan first lets it pass.
    """


def _carry_pickups(fold: _Fold) -> None:
    """Pickups move whole, unless the survivor would then be claimed twice (`HeldTwice`).

    A `ready` row past its date is stored `lapsed` first, so a pickup every
    reader already counts as lapsed frees the index rather than refusing the
    merge. After `_carry_loans`, so at most one open loan is left to count;
    the ids are every party's, so the count holds whether or not the loans'
    move is flushed. **The count is no lock**: the lock `hold_book_ceilings`
    takes does not block the key share lock an insert into `pickups` takes on
    its book (its docstring names both), so a pickup filed after the count
    makes the move hit `uq_pickups_one_live_per_book`, an `IntegrityError` and
    a 500 with nothing written. The index is the backstop; a filing door holds the copy.
    """
    books = [fold.keeper.id, *fold.loser_ids]
    now = datetime.now(UTC).replace(tzinfo=None)
    lending.store_lapses(fold.db, books, now)
    live = lending.live_pickups_on(fold.db, books, now)
    if len(live) > 1 or (live and lending.Loans.open_on(fold.db, books)):
        raise HeldTwice
    _moves_wholesale(Pickup)(fold)


def _carry_print_items(fold: _Fold) -> None:
    """Delegated: `printing.py` owns every `print_job_items` row.

    One item per job is left naming the survivor, since a job naming two of the
    folded copies would otherwise print the survivor's label twice.
    """
    printing.resolve_merge(fold.db, fold.keeper.id, fold.loser_ids)


def _carry_reading_records(fold: _Fold) -> None:
    """Delegated: `reading.py` owns every `user_books` row, merge included.

    Every Member's records and not just the caller's, and the keeper's own row
    wins a collision. `reading.resolve_merge` holds both rules, because a rule
    about who may read a reading record belongs to the module that owns the
    table rather than to whichever feature is writing it this time.
    """
    reading.resolve_merge(fold.db, fold.keeper.id, fold.loser_ids)


def _carry_custom_field_values(fold: _Fold) -> None:
    """Delegated: `custom_fields.py` owns the Library's own fields.

    The keeper's own value wins a collision, and `custom_fields.resolve_merge`
    holds that rule for the reason the reading records' is next door: the module
    that decides who may read a value decides what a merge does to it.
    """
    custom_fields.resolve_merge(fold.db, fold.keeper.id, fold.loser_ids)


def _carry_digital_copy(fold: _Fold) -> None:
    """Delegated: `digital_copies.py` owns the lendable file and its attested basis.

    One per Book, so a merge keeps one; `digital_copies.carry_merge` says which.
    """
    digital_copies.carry_merge(fold.keeper, fold.losers)


def _left_to_the_cascade(_fold: _Fold) -> None:
    """Nothing moves: a losing instance's rows go with it when the sweep deletes it.

    **For the pending headings, and a decision rather than an omission.** A
    loser's suggestions were raised by its own harvested record, and the
    keeper is not that record: the merge keeps the keeper's identifier, so no
    later harvest of the loser's record finds the survivor to raise them again
    or to remember they were settled. Carried over, they would offer an admin
    another record's headings for a Book that record no longer names.
    """


# ── One policy per child of `books` ───────────────────────────────────────────

#: What a merge does to every table that points at `books`.
#:
#: **Completeness is checked below, correctness is not.** A `_Transfer` whose
#: carry does nothing passes the check, which the ten inline blocks this
#: replaced gave nobody the chance to write. That is the accepted cost: what it
#: replaces is silence, and a policy that loses rows is now a written decision
#: in a diff rather than a table nobody noticed. The per table behaviour is
#: guarded by the merge tests in `tests/routers/`, not from here.
TRANSFERS: Final[tuple[_Transfer, ...]] = (
    _Transfer(_table(book_tags.name), _union_tags),
    # Notes carry their own history. A merge repoints every one of them whatever
    # its author or its visibility: a rule that skipped a private note here
    # would not hide it, it would delete it.
    _Transfer(_table(Note.__tablename__), _moves_wholesale(Note)),
    # Quotes move with the notes, or the cascade destroys passages somebody
    # typed out by hand. Page numbers travel unchanged and may now describe a
    # different printing, which is the standing cost of merging two rows that
    # were two editions: the alternative is refusing the merge.
    _Transfer(_table(Quote.__tablename__), _moves_wholesale(Quote)),
    # Highlights move whatever their author or sharing, as notes do: a rule
    # that skipped a private one would delete it. Nothing to resolve, because
    # `uq_highlights_member_source_key` does not name the Book. Unlike notes,
    # each moved one is private again: see `_carry_highlights`.
    _Transfer(_table(Highlight.__tablename__), _carry_highlights),
    # `uq_digital_references_location` would refuse the flush where the keeper
    # and a loser were catalogued from the same file, which is the **likely**
    # case rather than an edge: two rows for one Book are commonly two imports
    # of one library. A repeat is dropped after it gives the survivor what one
    # more look at that location may write: see `file_references.absorb`.
    _Transfer(
        _table(DigitalReference.__tablename__),
        _deduplicated(
            DigitalReference,
            held=lambda book: book.digital_references,
            key=lambda row: (row.root_label, row.relative_path),
            ceiling=MAX_DIGITAL_REFERENCES_PER_BOOK,
            absorb=file_references.absorb,
        ),
    ),
    # Further images move whole, and no file moves with them: each is named by
    # its own row (`cover_store.IMAGE_SLOT_PREFIX`), so repointing the row is
    # the whole carry. **No ceiling, deliberately**: the images are already on
    # disk, so a merge adds no bytes, and dropping one would delete a picture a
    # member took that nothing puts back. A survivor past
    # `MAX_COVER_IMAGES_PER_BOOK` takes no upload until one goes.
    _Transfer(_table(CoverImage.__tablename__), _moves_wholesale(CoverImage)),
    _Transfer(_table(Loan.__tablename__), _carry_loans),
    # Requests carry no uniqueness, so every row travels. Two open requests
    # from one member can result, which the holder answers like any other.
    _Transfer(_table(AccessRequest.__tablename__), _moves_wholesale(AccessRequest)),
    # Loan requests too: a pending one asks for the copy that survives, and an
    # admin answers two on it as any two.
    _Transfer(_table(LoanRequest.__tablename__), _moves_wholesale(LoanRequest)),
    # Pickups travel, and a survivor that would hold two live ones refuses
    # the merge: `_carry_pickups`.
    _Transfer(_table(Pickup.__tablename__), _carry_pickups),
    # A queued label follows the copy that survives, one per job: `_carry_print_items`.
    _Transfer(_table(PrintJobItem.__tablename__), _carry_print_items),
    # A report of a problem with a record follows the copy that survives,
    # since the record it is about is the survivor's now; nothing collides.
    _Transfer(_table(RecordReport.__tablename__), _moves_wholesale(RecordReport)),
    # Progress carries no uniqueness, so unlike the reading records below there
    # is nothing to resolve: two Members' readings of what turned out to be one
    # Book are two histories of one Book.
    _Transfer(_table(ReadingProgress.__tablename__), _moves_wholesale(ReadingProgress)),
    _Transfer(_table(reading.RECORDS_TABLE), _carry_reading_records),
    # A device's document names the file, not the Book, so the link follows the
    # Book that survives and nothing collides: the key is the member and the
    # document, which a merge does not touch.
    _Transfer(_table(KosyncDocument.__tablename__), _moves_wholesale(KosyncDocument)),
    # Which Book a member's Readwise book is follows the Book that survives,
    # for the KOReader document's reason: the key is the member and Readwise's
    # own book id, which a merge does not touch.
    _Transfer(_table(ReadwiseBook.__tablename__), _moves_wholesale(ReadwiseBook)),
    _Transfer(_table(custom_fields.VALUES_TABLE), _carry_custom_field_values),
    _Transfer(_table(DigitalCopy.__tablename__), _carry_digital_copy),
    # Loans move whole, as the requests do: a merge says two rows were one
    # Book, so its loans are the survivor's, and a borrower keeps their loan to
    # its end. The survivor may then hold more active loans than its file
    # lends at once; they run out, and `digital_loans.borrow` lends no more
    # until they do.
    _Transfer(_table(DigitalLoan.__tablename__), _moves_wholesale(DigitalLoan)),
)


def _undeclared(transfers: Sequence[_Transfer], children: set[Table]) -> set[Table]:
    """The symmetric difference between what is declared and what the schema has.

    Symmetric rather than one sided: a table added with no policy loses every
    row it holds on the first merge, and a policy left behind by a table that
    was removed is a claim about a merge nobody can read. Both are answered by
    editing `TRANSFERS`, so both belong in the same message.

    Takes its two sides rather than reading them, so the check below can be
    driven against a schema a test builds.
    """
    return {transfer.table for transfer in transfers} ^ children


#: Refused at import, not at the first merge.
#:
#: The failure this replaces is the silent destruction of Members' rows. A check
#: at the first merge fires in production, on somebody's library, after the
#: deploy; a check here fires on the machine of whoever added the table and
#: stops every test run until they declare something. `Base.metadata` is built
#: from code, so nothing in a database can make this fire at runtime and not in
#: the suite.
_UNDECLARED = _undeclared(TRANSFERS, children_of_books(Base.metadata))
if _UNDECLARED:
    raise RuntimeError(
        "TRANSFERS and the children of `books` disagree, so a merge either "
        "destroys rows nobody wrote a policy for or carries a policy for a "
        "table that no longer exists: "
        f"{sorted(table.name for table in _UNDECLARED)}. Every child of `books` "
        "is cascade deleted with a losing Book, so a new one loses every row it "
        "holds on the first merge and says nothing. Give it an entry in TRANSFERS."
    )


# ── One policy per child of `instances` ───────────────────────────────────────


def _repoint_items(fold: _Fold) -> None:
    """Every other item of a losing instance becomes an item of the keeper's.

    **A merge says two rows were one object, so their instances were one
    description** (owner, Q193): the loser's copies follow it, onto the
    description `_collapse` chose. The losing instance is then empty once the
    losers are deleted, and the sweep in `models.py` removes it in that flush.
    Instances the keeper already holds are left alone. In `shelf.py` because
    the statement moves items no viewer was asked about.
    """
    shelf.items_follow(
        fold.db, fold.keeper, fold.loser_instance_ids, fold.loser_ids, adder_only=fold.adder_only
    )


def _repoint_holds(fold: _Fold) -> None:
    """A losing instance's queue joins the keeper's: whoever waited for either waits for the survivor.

    **Without it the cascade empties the queue** when the sweep deletes the
    emptied instance, and nobody is told. One patron waiting on both keeps
    the earlier place (`lending.repoint_holds`). Nothing moves where only the
    keeper's adder's private items follow (`adder_only`): the losing instance
    keeps its other items and its queue with them.
    """
    if fold.adder_only:
        return
    lending.repoint_holds(fold.db, fold.loser_instance_ids, fold.keeper.instance_id)


def _repoint_listed(fold: _Fold) -> None:
    """A losing instance's private list entries move to the keeper's: whoever kept either keeps the survivor.

    **Without it the cascade empties the lists** when the sweep deletes the
    emptied instance, and no patron is told. One patron keeping both keeps
    the earlier entry (`patrons.repoint_lists`). Nothing moves where only the
    keeper's adder's private items follow (`adder_only`), as `_repoint_holds`
    gives.
    """
    if fold.adder_only:
        return
    patrons.repoint_lists(fold.db, fold.loser_instance_ids, fold.keeper.instance_id)


#: Not copied onto the keeper's instance: the row's own key and its parent.
_NOT_COPIED: Final = frozenset({"id", "instance_id"})


def _copied(row: Any) -> Any:
    """A new row of the same table carrying every value of `row` but its id and instance.

    Read off the table rather than listed, so a column added later travels too.
    """
    model = type(row)
    keys = [column.key for column in model.__table__.columns if column.key not in _NOT_COPIED]
    return model(**{key: getattr(row, key) for key in keys})


@dataclass(frozen=True)
class _Describing:
    """A capped table of rows describing the edition, carried onto the keeper's instance.

    **Only from an instance in the winner's audience** (`_Fold.carried`): the
    collapse rule of Q189 over a set of rows rather than one value. A union of
    rows of one audience discloses nothing, since each was already seen by it;
    a row of a narrower instance is noted for its holder instead
    (`_keep_the_rows_left_behind`). The winner's rows first, then the donors'
    in rank order, so a repeat keeps the wider description's row.

    **Copied rather than repointed.** A losing instance another member's
    private copy keeps (Q209, Q211) keeps its rows, and one the sweep removes
    takes its own rows with it by the cascade, so neither needs telling apart.

    **Where the keeper's instance loses** (`_Fold.keeps_its_own` false), its
    own rows are of a narrower audience and are dropped before the carry, and
    flushed first: the unique index holds a repeat key, and a flush inserts
    before it deletes.
    """

    rule: _Capped
    #: How a merge's note names a row it did not carry.
    line: Callable[[Any], str]

    def __call__(self, fold: _Fold) -> None:
        rows = self.rows_of(fold.keeper)
        if rows and not fold.keeps_its_own:
            rows.clear()
            fold.db.flush()
        kept = {self.rule.key(row): row for row in rows}
        for holder in fold.carried:
            for row in self.rows_of(holder):
                if self.rule.admits(fold, kept, row):
                    copy = _copied(row)
                    rows.append(copy)
                    kept[self.rule.key(copy)] = copy

    def rows_of(self, book: Book) -> list[Any]:
        """The rows of the book's instance, the list the ORM keeps."""
        return self.rule.held(book)

    def lines(self, book: Book) -> list[str]:
        """How a note names each row of the book's instance."""
        return [self.line(row) for row in self.rows_of(book)]


#: What a merge does to every table that points at `instances`, refused at
#: import when short for the reason `TRANSFERS` is. The rows describing the
#: edition are carried before the items follow, while every Book in hand still
#: reads the instance it held.
INSTANCE_TRANSFERS: Final[tuple[_Transfer, ...]] = (
    # Two copies of one edition often carry the same DDC number, and
    # `uq_classifications_instance_scheme_number` would refuse the second. A
    # repeat gives the survivor its caption and kind (`_absorb_heading`).
    _Transfer(
        _table(Classification.__tablename__),
        _Describing(
            _Capped(
                Classification,
                held=lambda book: book.classifications,
                key=lambda row: (str(row.scheme), row.number),
                ceiling=MAX_CLASSIFICATIONS_PER_BOOK,
                absorb=_absorb_heading,
            ),
            line=lambda row: f"Heading: {row.scheme} {row.number}",
        ),
    ),
    # **Only an exact repeat is a duplicate here**, which is the difference from
    # the headings above and the whole reason
    # `uq_book_identifiers_instance_scheme_value` carries the value. Two Kindle
    # entries a Member declared the same Book carry two ASINs and both survive:
    # that is the merge saying which editions were folded together.
    #
    # **A loser's `calibre_uuid` row is dropped like any other at the
    # ceiling**, so a keeper already carrying eight identifiers loses the uuid
    # a re-import is recognised by, and that record would be added once more.
    # Not given a preference, because keeping it means deleting one of the
    # keeper's stored rows instead, which is a loss of a fact too; the drop is
    # logged.
    _Transfer(
        _table(BookIdentifier.__tablename__),
        _Describing(
            _Capped(
                BookIdentifier,
                held=lambda book: book.identifiers,
                key=lambda row: (BookIdentifierScheme(row.scheme).value, row.value),
                ceiling=MAX_IDENTIFIERS_PER_BOOK,
            ),
            line=lambda row: f"Identifier: {BookIdentifierScheme(row.scheme).value} {row.value}",
        ),
    ),
    # Two copies imported from one MARC file carry the same links, and
    # `uq_online_links_instance_url` would refuse the flush. A repeat URL is
    # dropped; its text and relation are the same record's.
    _Transfer(
        _table(OnlineLink.__tablename__),
        _Describing(
            _Capped(
                OnlineLink,
                held=lambda book: book.online_links,
                key=lambda row: row.url,
                ceiling=MAX_ONLINE_LINKS_PER_BOOK,
            ),
            line=lambda row: f"Link: {row.url}",
        ),
    ),
    # A harvest's suggestions stay with the instance its record raised them on:
    # see `_left_to_the_cascade`.
    _Transfer(_table(PendingHeading.__tablename__), _left_to_the_cascade),
    # Before the items follow, while each losing instance still exists.
    _Transfer(_table(Hold.__tablename__), _repoint_holds),
    _Transfer(_table(PatronListEntry.__tablename__), _repoint_listed),
    _Transfer(_table(Book.__tablename__), _repoint_items),
)

#: The capped describing tables, for the notes a merge keeps of what it did not carry.
_DESCRIBING: Final = tuple(
    transfer.carry for transfer in INSTANCE_TRANSFERS if isinstance(transfer.carry, _Describing)
)

_UNDECLARED_ON_INSTANCES = _undeclared(INSTANCE_TRANSFERS, children_of_instances(Base.metadata))
if _UNDECLARED_ON_INSTANCES:
    raise RuntimeError(
        "INSTANCE_TRANSFERS and the children of `instances` disagree: "
        f"{sorted(table.name for table in _UNDECLARED_ON_INSTANCES)}. A child of a "
        "losing instance with no policy stays on it, or goes with it when the sweep "
        "deletes it. Give it an entry in INSTANCE_TRANSFERS."
    )


# ── The survivor's own columns ────────────────────────────────────────────────
#
# Asked rather than listed, for the reason `TRANSFERS` is: a hand written tuple
# of column names relates to `Book` through nothing, so a column added to the
# schema joins it only if somebody remembers. `book_columns` refuses to import
# when a column is classified nowhere, and its cells carry why each exclusion is
# an exclusion: `accession` because it is unique and `fold` releases it in its
# own flush ahead of everything. The ISBN is the description's, so the collapse
# fills it (`_take_the_description`).


def _absorb_fields(keeper: Book, losers: Sequence[Book], collapse: _Collapse) -> None:
    """Fill the survivor's gaps from the rows about to disappear.

    **The shared description is `collapse`'s** (`_take_the_description`), the
    ISBN included; the item's own columns fill from any loser, as they always
    did.
    """
    filled = _take_the_description(keeper, collapse)
    for field in FILLABLE_FROM_ANOTHER_ROW:
        if field in _DESCRIBED or getattr(keeper, field) is not None:
            continue
        value = next((v for loser in losers if (v := _fill_from(loser, field)) is not None), None)
        if value is not None:
            setattr(keeper, field, value)
            filled.append(field)

    # The survivor keeps its own origin, since its record is the one that stays;
    # a work fact taken from a losing row is a change made here.
    evidence.touched(keeper, filled)


def _fill_from(loser: Book, field: str) -> Any:
    """The value a losing row offers the survivor's empty `field`, or None.

    **A restricted shelf is never offered** (ticket 824). An unfiled survivor
    filed there by a merge would leave every member's sight, its open loans
    and its members' reading records with it, which nobody asked of a merge:
    the survivor stays unfiled, or takes the next loser's shelf. Reads
    `loser.collection`, one statement per loser that holds a shelf.
    """
    if field == "collection_id" and lending.is_restricted(loser):
        return None
    return getattr(loser, field)


_DESCRIBED: Final = frozenset(DESCRIBED_BY_THE_INSTANCE)


# ── The description a merge keeps ─────────────────────────────────────────────
#
# **The collapse rule, as at the upgrade** (owner, Q189 and Q211): the folded
# instance takes the description of the widest audience, public before private,
# then live before trashed, then the keeper's, then the oldest instance; a gap
# fills only from a description of the same audience; and a private copy whose
# description lost keeps its own values as a private note for its adder. The
# keeper's before the oldest because the member chose it: between two public
# descriptions the merge keeps the one it always kept.
#
# **A fold of copies all private** keeps Q209's split: only the keeper's
# adder's copies follow it, and another member's private copy keeps its own
# instance, since the two never shared an audience.


@dataclass(frozen=True)
class _Collapse:
    """What a merge does to the descriptions it folds, chosen before anything is written."""

    #: The Book in hand that reads the winning description: the keeper, or a loser.
    winner: Book
    #: The Books in hand whose descriptions may fill the winner's gaps, in rank order.
    donors: Sequence[Book]
    #: Each private copy that follows a losing description, with the Book in
    #: hand that reads that description.
    noted: Sequence[tuple[shelf.Standing, Book]]
    adder_only: bool
    #: The losing instances, whose items follow the keeper's.
    loser_instance_ids: Sequence[int]
    #: Each losing instance a private loser leaves in a public fold, once per
    #: note holder, with the ISBN it held, read before the keeper's
    #: description is overwritten.
    #: The ISBN is what the add door and the importers recognise a book by,
    #: so a value that fills no public gap is kept for its adder rather than
    #: lost (owner, Q189: every losing value kept as a private note).
    losing_isbns: Sequence[tuple[shelf.Standing, str]] = ()
    #: Each losing instance a private loser leaves in a public fold, once per
    #: note holder, with the Book in hand that reads it: its headings,
    #: identifiers and links that reach no public instance are kept on the
    #: keeper for that holder (`_keep_the_rows_left_behind`).
    leaving: Sequence[tuple[shelf.Standing, Book]] = ()


def _collapse(db: Session, keeper: Book, losers: Sequence[Book]) -> _Collapse:
    """The collapse rule over the keeper's instance and the losers' others.

    One SELECT (`shelf.standings_of`), and none where every loser is already
    an item of the keeper's instance, which leaves nothing to choose.
    """
    holders: dict[int, Book] = {keeper.instance_id: keeper}
    for loser in losers:
        holders.setdefault(loser.instance_id, loser)
    if len(holders) == 1:
        return _Collapse(keeper, (), (), adder_only=False, loser_instance_ids=())
    standings = shelf.standings_of(db, list(holders))
    leaving = {loser.id for loser in losers}
    if any(not standing.is_private for standing in standings):
        return _collapse_toward_the_public(keeper, holders, standings, leaving)
    return _collapse_among_the_private(keeper, holders, standings, leaving)


def _ranked(keeper: Book, holders: dict[int, Book], standings: Sequence[shelf.Standing]) -> list[int]:
    """The instances, widest audience first: public, then live, then the keeper's, then oldest."""

    def rank(instance_id: int) -> tuple[bool, bool, bool, int]:
        own = [standing for standing in standings if standing.instance_id == instance_id]
        return (
            all(standing.is_private for standing in own),
            not any(standing.live for standing in own),
            instance_id != keeper.instance_id,
            instance_id,
        )

    return sorted(holders, key=rank)


def _collapse_toward_the_public(
    keeper: Book, holders: dict[int, Book], standings: Sequence[shelf.Standing], leaving: set[int]
) -> _Collapse:
    """A fold with a public copy: every copy follows, onto a public description."""
    ranked = _ranked(keeper, holders, standings)
    public = {standing.instance_id for standing in standings if not standing.is_private}
    winner = ranked[0]
    return _Collapse(
        winner=holders[winner],
        donors=[holders[instance_id] for instance_id in ranked[1:] if instance_id in public],
        noted=[
            (standing, holders[standing.instance_id])
            for standing in standings
            if standing.instance_id != winner and standing.is_private and standing.item_id not in leaving
        ],
        adder_only=False,
        loser_instance_ids=sorted(set(holders) - {keeper.instance_id}),
        losing_isbns=_losing_isbns(holders, standings, winner, leaving),
        leaving=_leaving_private(holders, standings, winner, leaving),
    )


def _losing_isbns(
    holders: dict[int, Book], standings: Sequence[shelf.Standing], winner: int, leaving: set[int]
) -> list[tuple[shelf.Standing, str]]:
    """The ISBN of each losing instance a private loser leaves, once per note holder.

    Keyed by holder and instance, because every item of one instance carries
    its one ISBN: two private copies leaving together would otherwise write
    the same note twice. A staying copy is left out, since its own note
    (`_keep_the_losing_text`) keeps the ISBN on the item that stays, and a
    public loser is left out: the note keeps what a private loser's adder
    alone would lose.
    """
    kept: dict[tuple[int | None, int], tuple[shelf.Standing, str]] = {}
    for standing in standings:
        isbn = holders[standing.instance_id].isbn
        if isbn and standing.instance_id != winner and standing.is_private and standing.item_id in leaving:
            kept.setdefault((standing.note_holder, standing.instance_id), (standing, isbn))
    return list(kept.values())


def _leaving_private(
    holders: dict[int, Book], standings: Sequence[shelf.Standing], winner: int, leaving: set[int]
) -> list[tuple[shelf.Standing, Book]]:
    """Each losing instance a private loser leaves, once per note holder, as `_losing_isbns` keys it."""
    kept: dict[tuple[int | None, int], tuple[shelf.Standing, Book]] = {}
    for standing in standings:
        if standing.instance_id != winner and standing.is_private and standing.item_id in leaving:
            holder = holders[standing.instance_id]
            kept.setdefault((standing.note_holder, standing.instance_id), (standing, holder))
    return list(kept.values())


def _collapse_among_the_private(
    keeper: Book, holders: dict[int, Book], standings: Sequence[shelf.Standing], leaving: set[int]
) -> _Collapse:
    """A fold of private copies only: the keeper's description, the keeper's adder's copies.

    A loser's description fills a gap only where the keeper's reaches nobody
    but its adder, or it would show that text to another member.
    """
    adder = keeper.added_by_user_id
    keeps_to_its_adder = all(
        standing.adder == adder for standing in standings if standing.instance_id == keeper.instance_id
    )
    ranked = _ranked(keeper, holders, standings)
    return _Collapse(
        winner=keeper,
        donors=[
            holders[instance_id]
            for instance_id in ranked
            if instance_id != keeper.instance_id
            and keeps_to_its_adder
            and holders[instance_id].added_by_user_id == adder
        ],
        noted=[
            (standing, holders[standing.instance_id])
            for standing in standings
            if standing.instance_id != keeper.instance_id
            and standing.adder == adder
            and standing.item_id not in leaving
        ],
        adder_only=True,
        loser_instance_ids=sorted(set(holders) - {keeper.instance_id}),
        # Owner, Q223: a loser's differing ISBN is kept for its adder here
        # too, as a fold toward the public keeps it (Q189).
        losing_isbns=_losing_isbns(holders, standings, keeper.instance_id, leaving),
    )


def _take_the_description(keeper: Book, collapse: _Collapse) -> list[str]:
    """Put the winning description on the keeper's instance and fill its gaps.

    Returns the gaps filled, which `evidence.touched` counts as a change made
    here; a winner's own text is its record, provenance and all.
    """
    if collapse.winner is not keeper:
        for name in DESCRIBED_BY_THE_INSTANCE:
            setattr(keeper, name, getattr(collapse.winner, name))
    filled: list[str] = []
    for name in FILLABLE_FROM_ANOTHER_ROW:
        if name not in _DESCRIBED or getattr(keeper, name) is not None:
            continue
        value = next((v for donor in collapse.donors if (v := getattr(donor, name)) is not None), None)
        if value is not None:
            setattr(keeper, name, value)
            filled.append(name)
    return filled


#: How a note names each value of the description it keeps.
_LABELS: Final[dict[str, str]] = {
    "isbn": "ISBN",
    "title": "Title",
    "subtitle": "Subtitle",
    "author": "Author",
    "publisher": "Publisher",
    "year": "Year",
    "description": "Description",
    "contents_note": "Contents",
    "page_count": "Pages",
    "language": "Language",
    "categories": "Categories",
    "google_books_id": "Google Books id",
    "series_name": "Series",
    "series_index": "Number in series",
}

if set(_LABELS) != set(INSTANCE_TEXT):
    raise RuntimeError(
        f"_LABELS and INSTANCE_TEXT disagree: {sorted(set(_LABELS) ^ set(INSTANCE_TEXT))}. "
        "A merge's note names every value of the description it keeps; give each one a label."
    )

_NOTE_HEAD: Final = "When this book was merged with another, this copy's own description differed, and read:"
_LOSER_NOTE_HEAD: Final = "When a private book was merged into this one, its ISBN differed, and read:"


def _snapshot(collapse: _Collapse) -> dict[int, dict[str, object]]:
    """The text of each losing description, by instance, read before the keeper's is overwritten."""
    return {
        holder.instance_id: {name: getattr(holder, name) for name in INSTANCE_TEXT}
        for _standing, holder in collapse.noted
    }


def _keep_the_losing_text(
    db: Session, keeper: Book, collapse: _Collapse, lost: dict[int, dict[str, object]]
) -> None:
    """One private note per copy in `collapse.noted` whose values the description no longer carries.

    Held by `Standing.note_holder`: the copy's adder, or the lowest id admin,
    and dropped only where there is no admin (owner, Q210).
    """
    for standing, holder in collapse.noted:
        lines = [
            f"{_LABELS[name]}: {value}"
            for name, value in lost[holder.instance_id].items()
            if value is not None and value != getattr(keeper, name)
        ]
        if lines and standing.note_holder is not None:
            content = "\n".join([_NOTE_HEAD, *lines])
            db.add(
                Note(book_id=standing.item_id, user_id=standing.note_holder, content=content, is_private=True)
            )


def _keep_the_losers_isbn(db: Session, keeper: Book, collapse: _Collapse) -> None:
    """A private note on the keeper for each losing ISBN it does not carry.

    The loser's item is deleted, so the note goes on the keeper, for the
    loser's adder. That is always the merger: `Shelf.seen_by` admits a
    private Book to its adder alone, so `note_holder` never falls back to an
    admin here.
    """
    for standing, isbn in collapse.losing_isbns:
        if isbn != keeper.isbn and standing.note_holder is not None:
            content = f"{_LOSER_NOTE_HEAD}\n{_LABELS['isbn']}: {isbn}"
            db.add(Note(book_id=keeper.id, user_id=standing.note_holder, content=content, is_private=True))


_ROWS_NOTE_HEAD: Final = (
    "When this book was merged with another, these headings, identifiers or links did not carry over:"
)


def _carried(keeper: Book, collapse: _Collapse) -> list[Book]:
    """The winner and the donors in rank order, less the keeper's own instance.

    The Books whose instance's rows the keeper's takes (`_Describing`).
    """
    ranked = (collapse.winner, *collapse.donors)
    return [book for book in ranked if book.instance_id != keeper.instance_id]


def _keeps_its_own(keeper: Book, collapse: _Collapse) -> bool:
    """Whether the keeper's instance is the winner or a donor, so of the winner's audience."""
    return any(book.instance_id == keeper.instance_id for book in (collapse.winner, *collapse.donors))


def _lines_of(book: Book) -> list[str]:
    """How a note names each heading, identifier and link of the book's instance."""
    return [line for table in _DESCRIBING for line in table.lines(book)]


def _rows_snapshot(collapse: _Collapse) -> dict[int, list[str]]:
    """The rows of each instance a note may keep, by instance, read before anything is carried."""
    held = (*collapse.noted, *collapse.leaving)
    return {holder.instance_id: _lines_of(holder) for _standing, holder in held}


def _keep_the_rows_left_behind(
    db: Session, keeper: Book, collapse: _Collapse, lost: dict[int, list[str]]
) -> None:
    """One private note per copy whose instance's rows the keeper's no longer carries.

    On the copy itself for each of `collapse.noted`, and on the keeper for a
    private loser that leaves (`collapse.leaving`), held as
    `_keep_the_losing_text` and `_keep_the_losers_isbn` hold theirs. Read after
    the carry, so a row that reached the keeper's instance is not noted.
    """
    carried = set(_lines_of(keeper))
    targets = [(standing.item_id, standing, holder) for standing, holder in collapse.noted]
    targets += [(keeper.id, standing, holder) for standing, holder in collapse.leaving]
    for item_id, standing, holder in targets:
        lines = [line for line in lost[holder.instance_id] if line not in carried]
        if lines and standing.note_holder is not None:
            content = "\n".join([_ROWS_NOTE_HEAD, *lines])
            db.add(Note(book_id=item_id, user_id=standing.note_holder, content=content, is_private=True))


def _first_holding(losers: Sequence[Book], column: str) -> Book | None:
    """The loser a survivor without its own takes a unique `column` from.

    One spelling for `_released` and the item stamp, which follows the number:
    two would let one choose another loser and the stamp vouch for a code the
    survivor does not carry.
    """
    return next((loser for loser in losers if getattr(loser, column)), None)


def _released(db: Session, keeper: Book, losers: Sequence[Book], column: str) -> str | None:
    """The first losing row's value of a unique `column`, let go, for a survivor without one.

    None, and nothing written, where the survivor has its own or no loser has
    one. Otherwise every loser lets go and the release is flushed **before**
    the caller hands the value to the survivor: both UPDATEs in one executemany
    put the set before the clear and trip the index. `fold`'s docstring says
    why that costs nothing.
    """
    holder = _first_holding(losers, column)
    value: str | None = None if holder is None else getattr(holder, column)
    if getattr(keeper, column) is not None or value is None:
        return None
    for loser in losers:
        setattr(loser, column, None)
    db.flush()
    return value


#: What a survivor becomes owned from when it takes an owned copy's label.
#: WITHDRAWN is left alone: a member took that copy out of stock on purpose.
#: LOST too: only declare, mark and found move it (ticket 844).
_LIFTED_BY_A_HELD_LABEL: Final = frozenset({OwnershipStatus.UNKNOWN, OwnershipStatus.NOT_OWNED})


def _take_the_losers_label(db: Session, keeper: Book, losers: Sequence[Book]) -> None:
    """Fill a survivor's accession number from a loser, never overwriting one.

    `book_columns.COPY_IDENTITY`: a survivor with its own label keeps it, and
    the loser's goes with the loser. Not handed to `_absorb_fields`, because it
    is no work fact and `evidence.touched` must not count it as a change to the
    record.

    **Where the label came from an owned copy, an unconfirmed or wanted
    survivor becomes owned** (owner, Q59): the merge says the rows were one
    object and one of them was held, and the number may already be pencilled
    inside the cover. Without the lift the survivor carries a number the desk
    and the label dialog refuse, since both read owned copies only.
    """
    giver = _first_holding(losers, "accession")
    giver_owned = giver is not None and giver.ownership == OwnershipStatus.OWNED
    code = _released(db, keeper, losers, "accession")
    if code is None:
        return
    keeper.accession = code
    if giver_owned and keeper.ownership in _LIFTED_BY_A_HELD_LABEL:
        keeper.ownership = OwnershipStatus.OWNED


def _keep_a_dropped_number(db: Session, keeper: Book, losers: Sequence[Book]) -> None:
    """Fill a survivor's existing number from a loser, never overwriting one.

    The accession number of a loser the survivor does not take its label from
    first (owner, Q59): the survivor keeps its own label, and the dropped
    copy's number, pencilled inside the cover since every copy is numbered on
    adding (Q43), would otherwise name nothing and answer 404 at the desk.
    Otherwise a loser's own existing number, released as `_released` releases
    a label, since a person recorded it as the number in the book. One slot,
    so where a loser carries both its existing number goes with the row. Read
    before `_take_the_losers_label` clears the losers' numbers.
    """
    if keeper.existing_number is not None:
        return
    taken = None if keeper.accession is not None else _first_holding(losers, "accession")
    dropped = next((loser.accession for loser in losers if loser.accession and loser is not taken), None)
    keeper.existing_number = dropped or _released(db, keeper, losers, "existing_number")


def _keep_the_printed_stamps(keeper: Book, losers: Sequence[Book]) -> None:
    """The survivor's label stamps after the merge (`book_columns.LABELS_PRINTED`).

    The item stamp travels with the accession number, and the spine stamp
    fills but never overwrites. Read before `_released` takes the number: the
    item stamp comes from the loser whose number the survivor is about to
    take, the first numbered one, so it has to be found while that loser
    still holds it.
    """
    numbered = _first_holding(losers, "accession")
    if keeper.accession is None and numbered is not None:
        keeper.item_label_printed_at = numbered.item_label_printed_at
    printed = [loser.spine_label_printed_at for loser in losers if loser.spine_label_printed_at]
    if keeper.spine_label_printed_at is None and printed:
        keeper.spine_label_printed_at = max(printed)


def _keep_the_latest_sighting(keeper: Book, losers: Sequence[Book]) -> None:
    """The latest stocktake sighting of any merged row on the survivor (`book_columns.SIGHTED`)."""
    seen = [book.last_seen_at for book in (keeper, *losers) if book.last_seen_at is not None]
    if seen:
        keeper.last_seen_at = max(seen)


def _clear_a_mixed_batch(keeper: Book, losers: Sequence[Book]) -> None:
    """Take the survivor out of its import batch when a loser was not in it.

    `book_columns.ROW_KEEPING` keeps the survivor's own stamp, which holds only
    while every row folded in came from the same import. A loser from before
    the import, or from another one, brings rows the batch never added, and
    trashing the batch (`routers.books.trash_import_batch`) would then trash
    them with it. Cleared rather than kept, so the undo leaves the survivor.
    """
    if any(loser.import_batch_id != keeper.import_batch_id for loser in losers):
        keeper.import_batch_id = None


# ── The door ──────────────────────────────────────────────────────────────────


class ASetBook(Exception):
    """A merge naming a record set's Book, refused before anything moves.

    A set record never shares an instance with the library's own copy (owner,
    Q330, ticket 896): a vendor update overwrites the description (Q327), so
    a copy sharing it would have its title rewritten by the next load. A merge
    either puts the set Book on another's instance or folds one into it, so
    neither side may be one. It is also the only thing keeping
    `_take_the_losers_label` from writing `OWNED` over `LICENSED`, which
    `ck_books_licensed_is_a_sets` refuses as a 500 at the flush.
    """


def _refuse_a_set_book(books: Sequence[Book]) -> None:
    """Raise `ASetBook` where any of `books` belongs to a record set."""
    if any(book.record_set_id is not None for book in books):
        raise ASetBook


def _hold_every_book(db: Session, books: Sequence[Book]) -> None:
    """Hold every Book in one call and expire each, or raise on one gone.

    `fold`'s docstring says why every Book and why in one call.
    """
    if not hold_book_ceilings(db, *(book.id for book in books)):
        raise MetAnotherChange
    for book in books:
        db.expire(book)


def fold(db: Session, keeper: Book, losers: Sequence[Book]) -> frozenset[int]:
    """Fold the losing Books into the survivor. Everything but the delete.

    Answers the losing instances, read under the hold: another merge may move
    a loser onto a third instance while this one waits, and a caller reading
    them before the hold would treat that instance's cover as one the merge
    does not take and lose it when the commit sweeps the instance.

    The survivor absorbs any column it lacks and every child row the losers
    hold; `TRANSFERS` is what each table does with a row the survivor already
    has. The caller deletes the losing rows afterwards, and has to expire them
    first: their loaded collections still list the rows just moved, and the
    cascade walks those collections rather than the database.

    **The accession number is released in its own flush, before anything
    else** (`_released`). It is unique, so the row it is being taken from has
    to let go first. Both UPDATEs in one executemany puts the set before the
    clear and trips the index. These rows are about to cease to exist, so
    releasing it costs nothing.

    Flushed between the absorb and the transfers, and again at the end, because
    every transfer is written to read the database as it stands rather than what
    a caller has already repointed.

    **Every Book it touches is held before anything reads what it carries**,
    keeper and losers alike, in one call to `database.hold_book_ceilings`, which
    takes them in the one lock order it states. A capped transfer counts the
    keeper's rows and then moves the losers' in, so a writer adding to the
    keeper between the two lands it past the ceiling: a file reference report,
    an enrichment's headings or an import's links, each of which takes the
    same lock. A writer holding a loser, a cover swap demoting the shelf cover
    into a further image for one, otherwise commits a row after the transfer's
    UPDATE read the loser's children and before the loser's DELETE, which
    waits for it, so the cascade took a picture nobody had moved. In that
    order rather than keeper first, because the keeper is whichever Book the
    member chose: two merges with their keepers swapped each held one Book and
    waited on the other's, and Postgres aborted one.

    Each Book is expired after the hold, so every count is read under it
    rather than from a collection a caller loaded before. That discards
    nothing only while this is the transaction's first write to them, which
    the one caller keeps. **A Book the lock finds gone raises
    `MetAnotherChange`**: another merge deleted it while this one waited, and
    nothing has been written yet.

    **A record set's Book on either side raises `ASetBook`**, before the hold
    and so before any write. Read off the rows as the caller loaded them: no
    writer moves a Book into or out of a set.
    """
    _refuse_a_set_book([keeper, *losers])
    _hold_every_book(db, [keeper, *losers])

    # Read before `_released` clears the loser's number, which the item stamp
    # and a dropped number follow.
    _keep_a_dropped_number(db, keeper, losers)
    _keep_the_printed_stamps(keeper, losers)
    _keep_the_latest_sighting(keeper, losers)
    _clear_a_mixed_batch(keeper, losers)
    _take_the_losers_label(db, keeper, losers)
    collapse = _collapse(db, keeper, losers)
    lost = _snapshot(collapse)
    rows_lost = _rows_snapshot(collapse)
    _absorb_fields(keeper, losers, collapse)
    _keep_the_losing_text(db, keeper, collapse, lost)
    _keep_the_losers_isbn(db, keeper, collapse)
    db.flush()

    in_hand = _Fold(
        db=db,
        keeper=keeper,
        losers=losers,
        loser_ids=[book.id for book in losers],
        loser_instance_ids=collapse.loser_instance_ids,
        adder_only=collapse.adder_only,
        carried=_carried(keeper, collapse),
        keeps_its_own=_keeps_its_own(keeper, collapse),
    )
    for transfer in (*TRANSFERS, *INSTANCE_TRANSFERS):
        transfer.carry(in_hand)
    _keep_the_rows_left_behind(db, keeper, collapse, rows_lost)
    db.flush()
    return frozenset(collapse.loser_instance_ids)


# ── One copy onto another title ───────────────────────────────────────────────


class WidensTheDescription(Exception):
    """A relink that would show the target's description to somebody new
    (`shelf.joining_widens`), refused before anything moves."""


def _the_targets_own(_fold: _Fold) -> None:
    """Nothing moves: the target keeps its own description, and the emptied
    source's goes with it when the sweep deletes it (owner, Q233, Q235)."""


def _the_copy_moves_itself(_fold: _Fold) -> None:
    """Nothing here: an emptied source held one item, and `relink` moves it."""


def _on_a_relink(transfer: _Transfer) -> _Transfer:
    """The merge's policy for one child of `instances`, as a relink emptying a title runs it.

    The description stays behind, since the target keeps its own (owner,
    Q233), and the items do, since the emptied source held only the copy
    `relink` moves. Every other child takes the merge's own carry: the queue
    and the list entries move, so whoever waited for, or listed, the only copy
    of a title waits for the title it now is rather than losing the row to the
    cascade, and the pending headings stay with the record that raised them.

    **Two defaults a new child of `instances` can get wrong in silence.** A
    carry reading `fold.losers`, `fold.loser_ids` or `fold.carried` runs empty
    here, since a relink folds no Book; and a describing carry that is not a
    `_Describing` copies the source's rows onto the target, against Q233.
    """
    if isinstance(transfer.carry, _Describing):
        return _Transfer(transfer.table, _the_targets_own)
    if transfer.carry is _repoint_items:
        return _Transfer(transfer.table, _the_copy_moves_itself)
    return transfer


#: What a relink does to each child of the instance it empties, run only where
#: the relink takes the source's last item: a source keeping another item keeps
#: everything but the copy.
#:
#: **Derived from `INSTANCE_TRANSFERS`, never listed**, so it is complete
#: wherever that is, which is refused at import when short. A child added
#: later takes the merge's carry here unless it describes the edition, which
#: is the lossless default: a listed set would need a third place to remember it.
_RELINK_TRANSFERS: Final = tuple(_on_a_relink(transfer) for transfer in INSTANCE_TRANSFERS)


def relink(db: Session, copy: Book, target: Book) -> None:
    """Make `copy` an item of the target's instance. Everything but the commit.

    **Only the copy moves** (owner, Q233): every row about it stays on it,
    since they point at the Book and the Book stays, and the target keeps its
    own description. A source left with no item is swept in the flush (owner,
    Q235), as a merge's losing instance is
    (`models._sweep_described_by_nothing`), after `_RELINK_TRANSFERS` has moved
    its queue and its list entries. A source
    keeping another item, a trashed one or another member's private one
    included, keeps everything but this copy.

    Both Books are held, as `fold` holds them, so a merge deleting either
    meanwhile raises `MetAnotherChange` before anything is written. Refused,
    before any write: a record set's Book on either side (`ASetBook`), and a
    move that would widen the target's description (`WidensTheDescription`).

    **Emptiness is read before the write, and only the two Books are held.**
    Two relinks moving a title's last two copies onto different targets at
    once each see the other's copy still there, so neither moves the queue;
    where the engine commits both, the source is left with no item and its
    queue. SQLite's one writer turns the second into the lost race instead.
    """
    _refuse_a_set_book([copy, target])
    _hold_every_book(db, [copy, target])
    if shelf.joining_widens(db, copy, target.instance_id):
        raise WidensTheDescription
    source = copy.instance_id
    if not shelf.instances_still_held(db, [source], [copy.id]):
        emptied = _Fold(
            db=db, keeper=target, losers=(), loser_ids=(), loser_instance_ids=[source], adder_only=False
        )
        for transfer in _RELINK_TRANSFERS:
            transfer.carry(emptied)
    copy.instance = target.instance
    db.flush()
