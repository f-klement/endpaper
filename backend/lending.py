"""The lending desk: which Loans a reader may see, when one closes, and what a
Loan is at a given moment.

## The door

An open Loan used to be `returned_at IS NULL`, written at nine sites in five
modules, and a caller who wanted one had to know three more things nothing
owned: that closing a Loan writes a **naive UTC** stamp, that a Loan query
roots at `Shelf.seen_by(db, viewer).select(Loan).join(...)`, and which six
relations to eager load or pay an N+1 per row.

`Loans` owns all four. `Shelf` is the same arrangement one table over, and the
names are deliberately its names: a scope is chosen by a constructor, so there
is no narrowing below that can be given a different audience than the object
was built for.

**Four constructors, because there are four loan audiences**, and a door with
three makes the fourth a workaround somebody writes in one line:

| constructor | audience |
|---|---|
| `seen_by` | one member: the Shelf, so their own private Books and nobody else's |
| `for_a_channel` | a destination with no account: `Shelf.seen_by_the_public`, no ownership arm at all |
| `lent_to_patron` | one signed in patron: `Shelf.lent_to_patron`, their own loans, private copies included |
| `open_on` | no audience at all: Books the caller has already authorised |
| `_whole_table`, private | the table itself: retention's count, the per patron limit, the staff record |

The last row is no caller's to choose, which is why it is a private function
rather than a fifth classmethod. Its users are all in this module: two count
and return no row, and `patron_loan_history` returns one patron's loans with
no Book read, for the caller to title through its own Shelf. The two table
wide deletes, retention's and a purge's, are `_delete_counting`, which hands
back only what the month counts in `models.CirculationMonth` need.

`for_a_channel` is not `seen_by` with an admin's id, and the difference is not
cosmetic: `visible_to` admits the viewer's **own** private Books, so a digest
running as an admin would post that admin's private titles to a Telegram
channel. The refusal is in the query rather than in a count downstream.

**Small by ADR 0008's depth instrument, and that is a fact about size rather than about the
door.** That ratio is statements behind each public name, and this module sits below
`dependencies.py`, the floor that document's central comparison is proved against, while
`Loans` is the arrangement `Shelf` is. It is named there as the module that stops the
comparison reading as a claim about shape. Nothing follows for the door: what a caller stops
knowing is the four facts above, which is `dependencies.py`'s own argument at a ratio of the
same kind. **The figure is deliberately not written here**, because nothing here would
recompute it and a number that is copied rather than derived is what that document exists to
refuse.

## What this module does not own

**The overdue predicate**, which is `notifications.overdue_clauses`: one
spelling for every caller, and it carries a `Book.deleted_at` clause the Python
form cannot. `.overdue(now)` **calls** it and does not absorb it.

**The ordering**, which is presentation and is the caller's argument. The two
routes that page loans differ by exactly that, and a `page()` choosing one
would silently converge them.

**Who is party to a loan.** `notifications.sees_every_loan` decides whether a
member reads every overdue loan or only their own, and that arm is written
beside it. A `.overdue(now)` that carried it by default would hand every member
the admin view of who is holding what.

**Naive UTC throughout, because that is what the columns hold.** `loaned_at`,
`due_at` and `returned_at` are `DateTime` without a timezone, and every clock
in the backend reads `datetime.now(UTC).replace(tzinfo=None)` before comparing
against one. Nothing here normalises, deliberately: subtracting an aware
datetime from a naive one raises, which is the failure worth having, and the
alternative is a module that silently accepts a caller passing a clock in the
wrong frame. `close()` is where that frame stopped being a convention each
writer kept.

**Whole days, floored, and that is the unit the UI asks for.** The story is
telling a week from a year at a glance, so the interesting difference is 7
against 365 and never 6.9 against 7.1.

`timedelta.days` floors toward negative infinity, so a span that has not
happened yet is **-1** rather than 0. Only one of the two counts guards against
that and the reason is the difference between them: `days_overdue` cannot be
handed a future span, because `is_overdue` gates it and that gate is what makes
the subtraction non negative. `days_out` can, because `loaned_at` is a stored
column that a restore or a MARC import can set to a date in the future, and
nothing gates it. So the clamp is where a value can actually arrive, and not
where a reader might expect symmetry.

**`import notifications`, never `from notifications import ...`.** The two
modules import each other: `build_digest` reads the clock facts here and
`.overdue()` reads the predicate there. A plain module import binds the module
object and every attribute is read at call time, so the cycle resolves whichever
side is imported first. A `from` form on **both** sides would not, and it fails
loudly at import rather than quietly at runtime.
`tests/test_house_rules.py::TestTheLendingCycleStaysPlain` pins it.
"""

import itertools
import logging
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any, Final, assert_never, cast

from sqlalchemy import CursorResult, Row, Select, and_, delete, exists, func, not_, or_, select, text, update
from sqlalchemy.orm import (
    InstrumentedAttribute,
    Query,
    Session,
    aliased,
    contains_eager,
    joinedload,
    object_session,
)
from sqlalchemy.orm.util import AliasedClass
from sqlalchemy.sql.elements import ColumnElement, UnaryExpression

import accession
import notifications
import printing
import settings_store
import staff_log
import tallies
from database import hold_book_ceilings, log_on_commit
from enums import (
    LIVE_PICKUP_STATES,
    BookFormat,
    CollectionAccess,
    FeeKind,
    HoldSource,
    HoldState,
    InboxSort,
    InboxTab,
    LendingWillingness,
    LoanDoor,
    OwnershipStatus,
    PickupSource,
    PickupState,
    SettingKey,
    WithdrawalReason,
)
from models import (
    Book,
    CirculationMonth,
    Fee,
    Hold,
    Instance,
    Loan,
    LoanRequest,
    Patron,
    PatronBlock,
    Pickup,
    User,
    settled_minor,
)
from models import Collection as ShelfCollection
from schemas.settings import MAX_HOLD_PAUSE_DAYS, MAX_RESHELVING_HOURS, MIN_HOLD_PAUSE_DAYS
from shelf import Loading, Shelf, held_copies_of, joined_station, private_among

logger = logging.getLogger("endpaper.lending")

#: Everything a rendered loan row reads, as one plan rather than a block
#: retyped per route.
#:
#: It was written out twice in `routers/loans.py`. The two option lists were
#: character identical and the chains around them were not: one carried an
#: `order_by` and the other did not, which is why the loading is one plan here
#: and the ordering is still the caller's argument.
#:
#: **The Book and its instance are the shelf's own row, filled by
#: `contains_eager`.** Every `Loans` scope is `Shelf...select(Loan)`, whose FROM
#: is `books JOIN instances JOIN loans`, so the Book a loan renders is the row the
#: privacy predicate already chose, and rule 2 holds by construction. The FROM's
#: `books` must be joined to `loans` on `Loan.book_id`: `contains_eager` fills
#: the Book from whichever plain `books` row is there, and `joinedload` always
#: followed the loan's own `book_id`.
#: `joinedload(Loan.book)` joined `books` a second time, as an outer join SQLite
#: materialises over the whole table: `/api/loans` took 343 ms against 72 at
#: 50,000 books, measured on one machine 2026-11-28, and Postgres 67 against 67. A
#: query handed these options needs `Book` and `Instance` in its FROM; one
#: without them fails on both engines rather than loading an unscoped Book.
#:
#: Every option is here because dropping it alone was measured, over pages of 3
#: and 10 loans with a distinct adder, lender and borrower per loan. **The
#: deltas, not the absolutes**: each is one lazy load per row, so each costs the
#: page's length.
#:
#:     .joinedload(Book.added_by)   +3 and +10 on any page
#:     joinedload(Loan.loaned_to)   +3 and +10 on any page
#:     joinedload(Loan.loaned_by)   +3 and +10 on any page
#:
#: **"On any page" was re-measured 2026-09-17 and the two critic seats took it
#: independently**: deleting `joinedload(Loan.loaned_to)` alone gives 10
#: statements at three loans and 17 at ten, against a baseline of 7 at both
#: then (8 since `online_links` joined), on the loans list **and** on the
#: `active_only=false` page, and the same +3 and +10 on the overdue page
#: against its 9 then (10 now). Until 2026-09-16 the last two rows
#: read "on a page holding returned loans", because a second `books_to_out`
#: pass fetched every active loan with both users joinedloaded; that pass went
#: with `LoanOut.book`, and two test docstrings went on saying otherwise until
#: this measurement.
#:
#: **The four collection options are the batching a second `books_to_out` pass
#: used to supply**, and that pass went with `LoanOut.book` narrowing to
#: `BookColumns`. Without them every collection on the nested Book lazy loads
#: one SELECT per Book: measured with the three options as they stood on
#: 2026-09-17, 13 statements for 3 loans against 34 for 10.
#:
#: **The typed catalogue join is what keeps `BookColumns` complete from the
#: row.** `record_catalogue_label` reads `Instance.typed_catalogue`, which is
#: `lazy="select"`, so without it a page costs one SELECT per distinct typed
#: catalogue its books came from: measured 10 against 8 over four loans naming
#: two catalogues, and pinned by the typed catalogue cost test beside the others.
#:
#: What pins all of it is the pair of exact statement counts in
#: `tests/routers/test_loans.py`, measured at two page lengths on both routes,
#: rather than this comment.
RENDERED: Final[tuple[Any, ...]] = (
    contains_eager(Loan.book).joinedload(Book.added_by),
    contains_eager(Loan.book).selectinload(Book.tags),
    contains_eager(Loan.book).contains_eager(Book.instance).selectinload(Instance.classifications),
    contains_eager(Loan.book).contains_eager(Book.instance).selectinload(Instance.identifiers),
    contains_eager(Loan.book).contains_eager(Book.instance).selectinload(Instance.online_links),
    contains_eager(Loan.book).contains_eager(Book.instance).joinedload(Instance.typed_catalogue),
    joinedload(Loan.loaned_to),
    joinedload(Loan.loaned_by),
)

#: The two people a loan names, for a caller that renders the badge and not the
#: row: who has the book, and who lent it.
#:
#: Not `RENDERED`, which loads the Book too. `open_on` is asked for the loan
#: **on** a Book the caller is already holding, so joining that Book back in
#: would fetch a row it already has.
_PARTIES: Final[tuple[Any, ...]] = (
    joinedload(Loan.loaned_to),
    joinedload(Loan.loaned_by),
)


#: A patron's history, the latest return first: the order `Loans.back_since`
#: is read in. The loan's own id breaks a tie between two returns in a second.
NEWEST_BACK_FIRST: Final[tuple[UnaryExpression[Any], ...]] = (Loan.returned_at.desc(), Loan.id.desc())


class AlreadyClosed(ValueError):
    """A loan that has already come back, closed a second time.

    Raised rather than re-stamped. A second `returned_at` would move the date
    the book came back to whenever somebody pressed the button again, and
    `days_out` would then answer a different number for a row nothing changed.
    """


class Loans:
    """The loans one audience may see, narrowed but not yet read.

    Immutable: every narrowing returns a new `Loans`, so a half-built one
    cannot be handed to two callers and mutated by one of them.

    Cheap to build: it holds a query and reads nothing until a terminal method
    is called.
    """

    __slots__ = ("_query",)

    def __init__(self, query: Query[Loan]) -> None:
        # Private by convention and by the absence of any other caller: the
        # three classmethods below and this module's `_whole_table` are the
        # only ways in, and each of them is what decides the audience. A caller
        # that builds one of these directly has already decided to write its
        # own privacy rule.
        self._query = query

    # ── The three audiences ───────────────────────────────────────────────────

    @classmethod
    def seen_by(cls, db: Session, viewer_id: int) -> Loans:
        """The loans over Books this Member may see.

        **Rooted at the Shelf and joined outward to `loans`**, so the privacy
        predicate is on the query by construction. A loan of a Book the caller
        cannot see would otherwise disclose its title and who has it, straight
        through the loans list.

        **No party arm, deliberately.** This is every loan over a Book the
        viewer may see, housemates' included, which is what a household's loans
        list is. Narrowing to the loans a member is party to is
        `notifications.overdue_for_viewer`'s, because whether a member gets that
        narrowing is `sees_every_loan`'s decision and not a property of the
        Loan.
        """
        return cls(Shelf.seen_by(db, viewer_id).select(Loan).join(Loan, Loan.book_id == Book.id))

    @classmethod
    def for_a_channel(cls, db: Session) -> Loans:
        """Every loan over a Book that is not private, for a reader with no account.

        **`Shelf.seen_by_the_public`, which is already exactly this audience**,
        rather than a second spelling of its predicate. That shelf is
        `deleted_at IS NULL AND is_private IS false` with **no ownership arm at
        all**, and its docstring carries the two shapes that were refused to get
        it: a sentinel viewer id, and a `visible_to` with a branch inside it.

        Written as `.filter(Book.is_private.is_(False))` on a bare
        `db.query(Loan)` until 2026-09-17, and two things were wrong with that.
        It dropped `deleted_at`, so the constructor on its own answered loans
        over trashed Books, and was safe only because every caller chained
        `.overdue(now)`, which carries that clause; a three audience door whose
        third audience is safe only in combination is not one. And it reached
        `books` through a join from a query rooted elsewhere, which cost
        `lending.py` an entry in `tests/test_shelf.py`'s `JOIN_CALLERS`, and
        that entry exempts every future join in this module rather than the one
        statement it was added for.

        **A strictly different predicate from `seen_by`, not a special case of
        it.** `visible_to(viewer)` admits the viewer's own private Books, so
        running a digest as an admin posts that admin's private titles to a
        Telegram channel or a webhook. There is no viewer to pass here at all:
        the audience is a destination, and this shelf fails safe in the other
        direction too, since a request routed through it by mistake sees less
        rather than more.

        Excluded **in the query**, so a counting mistake downstream cannot put
        a private title in a payload. What the channel is not being told is
        `notifications.count_private_overdue`, which counts without naming.
        """
        return cls(Shelf.seen_by_the_public(db).select(Loan).join(Loan, Loan.book_id == Book.id))

    @classmethod
    def lent_to_patron(cls, db: Session, patron_id: int) -> Loans:
        """The loans made to this patron, for that patron's own card.

        **Rooted at `Shelf.lent_to_patron`, and the join names the patron
        again.** That shelf is every copy this patron holds or held, and a
        copy carries other borrowers' loans too: joined on the copy alone,
        the next borrower's loan of a book this patron returned would be on
        this patron's card. Private and trashed copies are on it, as that
        shelf says; a loan forgotten at return (`close`) no longer names the
        patron, so it is not.
        """
        lent = Shelf.lent_to_patron(db, patron_id).select(Loan)
        return cls(lent.join(Loan, and_(Loan.book_id == Book.id, Loan.loaned_to_patron_id == patron_id)))

    @classmethod
    def open_on(cls, db: Session, book_ids: Collection[int]) -> dict[int, Loan]:
        """The open loan on each of these Books, by book id, in one statement.

        **Plural, and that is the whole reason it is not `open_on(book)`.**
        `serialisation.books_to_out` needs the open loan for a page of Books,
        and a singular door turns the listing into the N+1 that function exists
        to prevent.

        **No viewer, because there is none to have.** Every caller has already
        resolved its Books through the Shelf or through `dependencies.py`, so
        the visibility question was answered before these ids existed. Taking
        ids rather than criteria is what stops this quietly becoming a way to
        read the table.

        **At most one row per Book, and the database is what says so.**
        `uq_loans_one_open_per_book` is a partial unique index over
        `(book_id) WHERE returned_at IS NULL`, so this mapping cannot drop a
        second open loan on the floor. `close` is a friendlier refusal above
        that index and never a replacement for it: three application code paths
        had to agree about this rule once and one of them was wrong, which is
        what `docs/decisions.md` records.

        **Zero statements for an empty set**, which is the guard three call
        sites would otherwise each write as `if book_ids:`.
        """
        ids = frozenset(book_ids)
        if not ids:
            return {}
        rows = (
            db.query(Loan).options(*_PARTIES).filter(Loan.book_id.in_(ids), Loan.returned_at.is_(None)).all()
        )
        return {row.book_id: row for row in rows}

    # ── Narrowing ─────────────────────────────────────────────────────────────

    def open(self) -> Loans:
        """The loans still out: the book has not come back.

        The one spelling of `returned_at IS NULL` a query gets. There is no
        `closed()` beside it because nothing asks for one: the loans list asks
        for every loan or for the open ones, and `active_only=false` is the
        absence of this call rather than its opposite.
        """
        return Loans(self._query.filter(Loan.returned_at.is_(None)))

    def back_since(self, cutoff: datetime | None, *, until: datetime | None = None) -> Loans:
        """The loans that came back at or after `cutoff`; every returned one when None.
        With `until`, only those back at or before it too.

        For a patron's history, which reaches back as far as retention keeps
        a loan and no further (`circulation.retention`), and for the desk's
        rescan of a return dated earlier, which reads a window ending at the
        dated moment (ticket 852).
        """
        back = Loan.returned_at.is_not(None) if cutoff is None else Loan.returned_at >= cutoff
        scope = self._query.filter(back)
        return Loans(scope if until is None else scope.filter(Loan.returned_at <= until))

    def overdue(self, now: datetime) -> Loans:
        """The loans worth chasing: open, past a deadline, over a live Book.

        `notifications.overdue_clauses`, **called** rather than copied. That
        function carries a `Book.deleted_at` clause the Python form in
        `is_overdue` cannot, and it counts its own callers; a second statement
        of the rule here is how a badge and a digest come to disagree about one
        loan.

        It implies `open()`: a returned loan is closed, whenever it came back.
        Calling both is allowed and costs a redundant clause, which is what
        `list_loans` does when it is asked for both.
        """
        return Loans(self._query.filter(*notifications.overdue_clauses(now)))

    # ── Reading ───────────────────────────────────────────────────────────────

    def rendered(self) -> Loans:
        """This scope with the one load plan on it. See `RENDERED`.

        **For a single loan, which `page` cannot serve.** That method applies
        the plan itself and has to: it counts from the query **without** the
        options, so a `selectinload` does not issue its statement for a count
        that discards the rows. A single loan has nothing to count, so the two
        cannot share a call site and the plan is named in two places instead
        of being written out in two places.

        **One caller**, `routers/loans._loan_with_relations`, which is both
        single loan routes. A second caller is a decision about where the plan
        is applied rather than an edit: the drift this closed was two routes
        carrying a hand written trio of joins while the list routes used
        `RENDERED`, and that is exactly what a third spelling restarts.
        """
        return Loans(self._query.options(*RENDERED))

    def with_id(self, loan_id: int) -> Loan | None:
        """One loan from this scope, or None.

        **None becomes 404, never 403**, for the reason `Shelf.first` states: a
        403 confirms the id exists, which is exactly what privacy withholds.
        A loan this audience may not see and a loan that never existed are the
        same answer here.
        """
        return self._query.filter(Loan.id == loan_id).first()

    def with_ids(self, loan_ids: Collection[int]) -> dict[int, Loan]:
        """The loans of these ids this scope holds, by id, in one statement.

        An id this audience may not see is absent, as `with_id` answers None
        for it: a fee's bill names such a loan as withheld and nothing more.
        """
        return {loan.id: loan for loan in self._query.filter(Loan.id.in_(loan_ids))}

    def holds_a_loan_of(self, book_id: int) -> bool:
        """Whether this scope holds any loan of this Book.

        For the desk's return rescan, `back_since(...).holds_a_loan_of(...)`:
        a terminal read here keeps that caller off `as_query`, whose callers
        are counted (`tests/test_lending.py`) because a query handed out can
        write `returned_at` again past this door.
        """
        return self._query.filter(Loan.book_id == book_id).first() is not None

    def to_patrons(self, patron_ids: Collection[int]) -> dict[int, list[Loan]]:
        """The loans in this scope that went to each of these patrons, oldest first.

        **For an admin's patron record**, which lists what a patron still holds
        (owner, 2026-11-20). One statement for a whole page of patrons, and
        every patron asked about has an entry, empty when they hold nothing.
        No Book is loaded: the caller asks the Shelf for the titles, since
        `Loan.book` and a Book column added here both reach a Book past it.
        """
        rows = (
            self._query.filter(Loan.loaned_to_patron_id.in_(patron_ids))
            .order_by(Loan.loaned_at, Loan.id)
            .all()
        )
        return {
            patron_id: [row for row in rows if row.loaned_to_patron_id == patron_id]
            for patron_id in patron_ids
        }

    def claims_of(self, patron_ids: Collection[int]) -> dict[int, int]:
        """How many loans in this scope each of these patrons claimed returned,
        open or kept since, by patron id; a patron with none is absent.

        The count a desk reads before believing a patron's claim (ticket 844),
        in one statement for a page of records. A withdrawn claim is not
        counted: withdrawing clears it, as though it was never made.
        """
        rows = (
            self._query.with_entities(Loan.loaned_to_patron_id, func.count(Loan.id))
            .filter(Loan.loaned_to_patron_id.in_(patron_ids), Loan.claimed_returned_at.is_not(None))
            .group_by(Loan.loaned_to_patron_id)
            .all()
        )
        return {patron_id: count for patron_id, count in rows if patron_id is not None}

    def due_within(self, start: datetime, end: datetime) -> list[Loan]:
        """The loans in this scope due at or after `start` and before `end`,
        for `circulation.move_off_closed_days`. No load plan: the caller
        writes a due date and reads nothing else."""
        return self._query.filter(Loan.due_at >= start, Loan.due_at < end).order_by(Loan.id).all()

    def page(self, offset: int, limit: int, *order: UnaryExpression[Any]) -> tuple[list[Loan], int]:
        """One page of this scope, and how many loans it was cut from.

        `offset` and `limit` rather than the `Paging` dependency, exactly as
        `Shelf.page` takes them: this module is read by `notifications.py`,
        which serves a ticker with no request behind it, and a domain module
        that imported FastAPI's dependency graph to name two integers would be
        the wrong direction.

        Counted before paging, and **from the query without the eager loading
        options**, so a `selectinload` does not issue its statement for a count
        that discards the rows. `order_by(None)` on the count because SQLite
        will not accept an ORDER BY over a bare COUNT.
        """
        total = self._query.with_entities(func.count(Loan.id)).order_by(None).scalar() or 0
        rows = self._query.options(*RENDERED).order_by(*order).offset(offset).limit(limit).all()
        return rows, total

    def as_query(self) -> Query[Loan]:
        """This scope as a query, for a clause this door does not own.

        **Two callers, both in `notifications.py`**, and both adding a clause
        about something other than whether the book is out:
        `overdue_for_viewer` adds the lender-or-borrower arm, and
        `due_for_reminder` adds the reminder interval. Neither is a property of
        a Loan: the first is a decision about who may read what, which
        `sees_every_loan` owns, and the second is delivery state.

        Named and counted rather than left as a bare attribute, the same
        arrangement `shelf.rereading_filtered_rows` has:
        `tests/test_lending.py::TestTheWayOutOfTheDoorHasTheCallersItClaims` is
        what makes a third caller a decision rather than an edit.

        It is not a hole in the privacy rule: the scope is already applied, and
        a caller can only narrow further. It **is** a way to write
        `returned_at` again, which is why the attribute rule in
        `tests/test_house_rules.py` reads every module and not only this one.
        """
        return self._query


def is_requested_not_lent(book: Book) -> bool:
    """Whether this copy is a file a member asks for rather than an object lent.

    **An ebook always; an audiobook only when it carries a digital reference.**
    The CSV import folds "audio cd" onto `AUDIOBOOK`, so the format alone would
    stop a physical disc being lent. A reference says somebody has the copy as
    a file. Such a copy takes no new loan (`routers/loans.py`) and is asked for
    through `models.AccessRequest` instead.

    Reads `book.digital_references`, one statement on a Book that has not loaded
    them; a caller reading many loads them with `Loading.PHYSICAL`.
    """
    if book.format == BookFormat.EBOOK:
        return True
    return book.format == BookFormat.AUDIOBOOK and bool(book.digital_references)


def lent_rather_than_requested() -> ColumnElement[bool]:
    """`is_requested_not_lent` negated, as a criterion, for a query that stops at a page.

    A page cut before the rule is applied in Python can be filled with files
    and answer fewer copies than stand on a shelf. A copy with no format is
    lent, so both comparisons are NULL safe: with `!=` and `==` a NULL format
    reads unknown and drops the copy, a file or not.
    """
    return and_(
        Book.format.is_distinct_from(BookFormat.EBOOK),
        not_(and_(Book.format.is_not_distinct_from(BookFormat.AUDIOBOOK), Book.digital_references.any())),
    )


def is_reserved(book: Book) -> bool:
    """Whether this copy stands in a collection the library marked reserved.

    **Read off the shelf, never stored on the copy**, so a copy filed there
    later is reserved at once and one refiled elsewhere stops being. The lend
    doors treat it as a copy marked never lent, and a station refuses it
    outright (`routers/loans.py`). Reads `book.collection`, one statement on a
    Book that has not loaded it; every caller holds one Book.
    """
    return book.collection is not None and book.collection.access == CollectionAccess.RESERVED


def is_restricted(book: Book) -> bool:
    """Whether this copy stands in a collection the library marked restricted.

    **Never lent, by anybody** (design section 6 of ticket 824): only an admin
    sees such a copy, and the shelf is the library's own, so no acknowledgement
    makes a loan of it possible (`routers/loans.py`). Read off the shelf as
    `is_reserved` is, with the same one statement.
    """
    return book.collection is not None and book.collection.access == CollectionAccess.RESTRICTED


def is_reading_room(book: Book) -> bool:
    """Whether this copy stands in a collection the library marked reading room.

    **Lent for the day inside the building, by any door** (owner, Q195 of
    ticket 848): `routers/loans.py::_lend` marks the loan `in_building` and
    makes it due at the day's closing. Read off the shelf as `is_reserved` is,
    with the same one statement; the loan, once issued, reads its own mark.
    """
    return book.collection is not None and book.collection.access == CollectionAccess.READING_ROOM


def home_first(copies: Iterable[Book]) -> list[Book]:
    """These copies with every reading room copy after the others, each part in the order given.

    **Which copy a hold or a request is offered** (ticket 848): a copy that
    may go home before one read in the room, so a reading room copy is put
    aside only where no other copy is in, and collected it is lent for the
    day (`is_reading_room`). Every door that picks a copy for a patron reads
    this: `place_hold`, `fill` through `_copies_in`,
    `circulation.copy_to_put_aside`, and `capture` on a return
    (`_offered_as_it_comes_in`). A stable sort, so the door's own order (by
    id, or by shelf) holds within each part.
    """
    return sorted(copies, key=is_reading_room)


def needs_approval(book: Book) -> bool:
    """Whether this copy stands in a collection the library marked approval.

    **Lent by an admin, or on one's approval** (owner, Q71 and Q90 of ticket
    824): a member's lend files a `models.LoanRequest` and a station's is
    refused outright (`routers/loans.py`). Read off the shelf as `is_reserved`
    is, with the same one statement.

    **Never a private copy.** No admin sees a member's private copy in library
    mode, so an approval it waited on could never come, and the library's say
    does not reach a book it cannot see. A member cannot make one private on
    the shelf (`routers/books.set_privacy`) nor file one there
    (`_refuse_marked_filing`), so the case left is a copy already private
    when an admin marked its shelf approval.
    """
    if book.is_private:
        return False
    return book.collection is not None and book.collection.access == CollectionAccess.APPROVAL


def close(loan: Loan, now: datetime) -> None:
    """Record that this book came back, at a clock the caller read.

    **The naive UTC frame lives here.** `return_loan` wrote an aware
    `datetime.now(UTC)` into a `DateTime` with no timezone once: it reached the
    disk as the right instant only because SQLAlchemy's SQLite formatter drops
    the offset, and read back naive only because `expire_on_commit` refetched
    it. Anything touching the attribute before that refetch, which is what
    `days_out` does, subtracts a naive datetime from an aware one and raises.
    The whole suite stayed green over that line, so the frame needed an owner
    rather than a test of its effect.

    **`now` is the caller's, and that is not an economy.** A page is serialised
    against the instant its query was filtered with, and a loan closed here is
    stamped with the instant its response reports, so `days_out` on the row
    that comes back counts to the return rather than to a clock read a moment
    later.

    **Refuses a loan that has already come back**, rather than moving the date.
    That refusal is above `uq_loans_one_open_per_book` and never instead of it:
    the index is what makes "at most one open loan per Book" true across three
    code paths that once disagreed, and this only makes the second attempt say
    so in a sentence a person can read.

    **Anything at return that needs the borrower reads it before this call**:
    a patron who asked to be forgotten is taken off the loan here
    (`_forget_the_patron_if_asked`), so a late charge computed after it would
    find nobody and fall to the default terms.

    Does not commit: the caller does, once, with the fee `fees.freeze` writes
    beside the return.
    """
    if not is_open(loan):
        raise AlreadyClosed(
            f"loan {loan.id} came back at {loan.returned_at}, so closing it "
            "again would move the date the book was returned"
        )
    loan.returned_at = now
    _forget_the_patron_if_asked(loan, now)


def _forget_the_patron_if_asked(loan: Loan, now: datetime) -> None:
    """Take the patron off this returned loan if they asked to be forgotten.

    **At return, not at a later sweep**, so no history is kept for even a
    night (owner, Q25 of ticket 826). The loan stays, with its dates and its
    copy, for the circulation counts: the stamp is what `ck_loans_one_borrower`
    admits a loan naming nobody beside, as `patrons.erase` leaves one. No
    statement for a loan to a member or a name: no patron is read. A loan
    in no session, which no route holds, skips the clearing of settled fees.
    """
    if loan.loaned_to_patron_id is None:
        return
    patron = loan.loaned_to_patron
    if patron is not None and patron.forgets_returned_loans:
        loan.loaned_to_patron = None
        loan.loaned_to_patron_id = None
        loan.borrower_anonymised_at = now
        db = object_session(loan)
        if db is not None:
            forget_settled_fees(db, patron.id)


def set_forgetting(db: Session, patron: Patron, forgets: bool, now: datetime) -> None:
    """Turn the patron's "forget my returned loans" on or off. Does not commit.

    **The one write of the switch**, whoever turns it: the patron from their
    card or the desk on the record, for a patron with no account too. Here
    rather than in `patrons.py` because it writes over `returned_at`, which
    this module alone spells. On forgets the loans already back at once
    (`_forget_returned_to`), and each later one at its return (`close`); off
    forgets nothing more and brings nothing back.
    """
    patron.forgets_returned_loans = forgets
    if forgets:
        _forget_returned_to(db, patron.id, now)
        forget_settled_fees(db, patron.id)


def forget_settled_fees(db: Session, patron_id: int) -> None:
    """Cut the link from each settled fee of this patron to a loan forgotten since. Not committed.

    **An unsettled fee keeps its loan**, so the patron can still see and
    dispute what it is for (831 design section 8), and the title stays on
    their own record (`Shelf.charged_to_patron`). Once nothing is left of it
    the fee keeps its amount and days for the accounts and stops naming what
    the patron read. Called where a loan is forgotten and where a fee is
    settled (`fees.pay`, `fees.waive`); a found's settlement and a refund do
    not call it, so such a fee loses its loan at the patron's next payment,
    waiver or return. A void that makes a fee owed again cannot give it its
    loan back: it stays owed naming none (`docs/data-model.md`).

    **A replacement not yet found keeps its loan too**, settled or not:
    `fees.found` reaches it through the loan, and without the link a copy found
    later refunds nobody.

    A forgotten loan is one stamped and naming no patron. `patrons.erase`
    stamps loans too, but takes the patron off every fee as well, so no fee of
    an erased patron is met here.
    """
    # The session does not autoflush (`database.SessionLocal`): without this the
    # update below reads the loan `close` has just forgotten as still naming the
    # patron, and a forgetting return clears nothing.
    db.flush()
    forgotten = select(Loan.id).where(
        Loan.loaned_to_patron_id.is_(None), Loan.borrower_anonymised_at.is_not(None)
    )
    db.execute(
        update(Fee)
        .where(
            Fee.patron_id == patron_id,
            Fee.loan_id.in_(forgotten),
            Fee.amount_minor <= settled_minor(Fee),
            not_((Fee.kind == FeeKind.REPLACEMENT) & Fee.found_at.is_(None)),
        )
        .values(loan_id=None)
        .execution_options(synchronize_session="fetch")
    )


def _forget_returned_to(db: Session, patron_id: int, now: datetime) -> int:
    """Take this patron off every loan of theirs that has come back, and say how many.

    Open loans keep the patron: the desk still needs to know who has the
    book. Stamped as `close` stamps, and the loans stay for the counts.
    """
    statement = (
        update(Loan)
        .where(Loan.loaned_to_patron_id == patron_id, Loan.returned_at.is_not(None))
        .values(loaned_to_patron_id=None, borrower_anonymised_at=now)
        .execution_options(synchronize_session="fetch")
    )
    # A DML statement's result is a cursor result; the session types it wider.
    return cast(CursorResult[Any], db.execute(statement)).rowcount


def close_as_lost(loan: Loan, now: datetime, by_user_id: int | None) -> None:
    """Record that this loan's book is not coming back: closed, at one instant, as lost.

    **Closed by `close`**, so a lost loan is closed by the column every open
    reader already reads: the one open loan index, the overdue clauses, the per
    patron limit and the prune each keep their single spelling, where a second
    closing column would have to be added to every one of them and a lapse in
    any strands the copy (ticket 844). `lost_at` is what tells this close from
    a return wherever the loan is shown, and it is the same instant.

    Refuses a loan already closed, as `close` does. The caller freezes the
    overdue fee first and moves the copy to lost in the same transaction.
    `by_user_id` is None for the ticker's automatic declare.
    """
    close(loan, now)
    loan.lost_at = now
    loan.lost_by_user_id = by_user_id
    _log_on_commit_of(loan, "Closed a loan as lost", "loan.lost", loan_id=loan.id, book_id=loan.book_id)


def _log_on_commit_of(row: Loan | Pickup, message: str, name: str, /, **fields: object) -> None:
    """`log_on_commit` on the session holding `row`, for a step that is handed no
    session. Nothing for a row no session holds, which no commit will write."""
    db = object_session(row)
    if db is not None:
        log_on_commit(db, logger, message, name, **fields)


class ClaimRefused(ValueError):
    """A claim on a loan already claimed, or a withdrawal of a claim never made."""


def claim(db: Session, loan: Loan, now: datetime, by_user_id: int) -> None:
    """Record the borrower's word that this open loan came back, which nobody found.

    **The loan stays open** (owner, Q189 of ticket 844): the copy may still be
    out, and the claim decides nothing. It stops the chase (`is_overdue` and
    `notifications.overdue_clauses` pass a claimed loan by) and the overdue
    count at `now`, which `fees` reads as the end of the late days. It ends by a
    return, by a declare lost, or by `withdraw_claim`.

    Raises `AlreadyClosed` for a loan that came back and `ClaimRefused` for one
    already claimed. The caller holds the row first (`hold_open`), so of two
    claims racing the second reads the first. Counts the claim (LOS2). Does
    not commit.
    """
    if not is_open(loan):
        raise AlreadyClosed(f"loan {loan.id} came back, so nothing is left to claim")
    if loan.claimed_returned_at is not None:
        raise ClaimRefused(f"loan {loan.id} was claimed returned at {loan.claimed_returned_at}")
    loan.claimed_returned_at = now
    loan.claimed_by_user_id = by_user_id
    tallies.count_loan(db, tallies.Measure.CLAIMED, loan, now)


def withdraw_claim(db: Session, loan: Loan, now: datetime) -> None:
    """Take back a claim on this open loan, as though it was never made.

    **Both columns clear**, so the late days count again from the due date and
    the chase resumes at once: a claim the library does not believe is one that
    should not have paused anything. Raises `AlreadyClosed` for a loan that
    came back, whose claim is now its record, and `ClaimRefused` for one with no
    claim. The caller holds the row first. Counts the claim ended, at `now`
    (LOS2). Does not commit.
    """
    if not is_open(loan):
        raise AlreadyClosed(f"loan {loan.id} came back, so its claim is its record")
    if loan.claimed_returned_at is None:
        raise ClaimRefused(f"loan {loan.id} carries no claim")
    loan.claimed_returned_at = None
    loan.claimed_by_user_id = None
    tallies.count_loan(db, tallies.Measure.CLAIM_WITHDRAWN, loan, now)


class OwnershipMoved(ValueError):
    """A copy whose ownership another request changed since the caller read it."""


def lose(db: Session, book: Book, now: datetime, loan: Loan | None = None) -> None:
    """Move this copy to lost, from the ownership the caller read, or raise `OwnershipMoved`.

    **One of the two writers of lost** (ticket 844), with `find`: the declare
    and the mark call it, and `TestLostMovesOnlyThroughItsVerbs` counts its
    callers, so the charge a lost copy will carry is attached here once rather
    than at every site that loses one. **Counted here for the same reason**
    (`tallies.count_lost`, LOS1): `loan` is the loan declared lost, None for a
    copy marked lost with no loan. A claimed loan declared lost ends its claim
    (LOS2). Does not commit.

    **Raises `ValueError` for a loan not yet closed as lost**: the count reads
    who declared it from `close_as_lost`'s columns, so a loan lost before them
    would count a hand declare as the ticker's.
    """
    if loan is not None and loan.lost_at is None:
        raise ValueError(f"loan {loan.id} is not closed as lost: close it as lost first")
    _move(db, book, OwnershipStatus.LOST)
    tallies.count_lost(db, book, now, loan)
    if loan is not None:
        _count_claim_end(db, loan, tallies.Measure.CLAIM_LOST, now)


def find(db: Session, book: Book, now: datetime) -> None:
    """Put a lost copy back on the shelf as owned, or raise `OwnershipMoved` when it is not lost.

    The desk's return scan and the book page call it. **Conditional on lost in
    the statement**, so of two finds of one copy the second raises: each will
    refund what the loss charged, and two would refund it twice, and each
    would count it found (LOS3). **Not counted as added**: a copy back from
    lost was never counted leaving stock. Does not commit.
    """
    if book.ownership != OwnershipStatus.LOST:
        raise OwnershipMoved(f"book {book.id} is not lost")
    _move(db, book, OwnershipStatus.OWNED)
    tallies.count_copy(db, tallies.Measure.FOUND, book, now)


def edit_ownership(
    db: Session, book: Book, to: OwnershipStatus, reason: WithdrawalReason | None, at: datetime
) -> None:
    """An ownership edit's write, from the ownership the caller read, or raise `OwnershipMoved`.

    The caller has refused an edit that sets or clears lost against what it
    read; conditioning the write on that read is what stops a declare, a mark
    or a find committing in between being overwritten. The withdrawal's date
    and reason and the accession follow by `Book.change_ownership`, from the
    ownership read, since `_move` has already refreshed the row to `to`.
    Counts nothing: the caller counts by `tallies.count_holding`. Does not commit.
    """
    was = book.ownership
    _move(db, book, to)
    book.change_ownership(to, reason, at, was=was)


def _move(db: Session, book: Book, to: OwnershipStatus) -> None:
    """Write `to` only while the row still holds what `book` was read with, then read it afresh.

    **The one conditional writer of ownership.** The UPDATE takes the row lock
    on Postgres and the write lock on SQLite, so a second move that read the
    same ownership waits, then matches no row and raises, where an ORM
    assignment would overwrite the first under READ COMMITTED.
    """
    moved = cast(
        CursorResult[Any],
        db.execute(
            update(Book)
            .where(Book.id == book.id, Book.ownership == book.ownership)
            .values(ownership=to)
            .execution_options(synchronize_session=False)
        ),
    )
    if moved.rowcount != 1:
        raise OwnershipMoved(f"book {book.id} is no longer {book.ownership}")
    db.refresh(book)


def hold_open(db: Session, loan: Loan) -> None:
    """Hold this loan's row until the commit and read it afresh, or raise
    `AlreadyClosed` when it came back since the caller read it.

    **Every return and renewal that may freeze a fee starts here.** An UPDATE
    that still requires `returned_at IS NULL` takes the row lock on Postgres and
    the write lock on SQLite, so two returns of one loan, a scanner bounce or a
    double click, run one after the other and the later one finds it closed.
    Without it both read the loan open under READ COMMITTED, both close it and
    both freeze: the patron is charged twice. The refresh is what makes a
    return that waited on a renewal charge from the renewed due date rather
    than the stale one, which would freeze the same late days twice.
    """
    held = cast(
        CursorResult[Any],
        db.execute(
            update(Loan)
            .where(Loan.id == loan.id, Loan.returned_at.is_(None))
            .values(returned_at=None)
            .execution_options(synchronize_session=False)
        ),
    )
    if held.rowcount != 1:
        raise AlreadyClosed(f"loan {loan.id} came back while this request was reading it")
    db.refresh(loan)


class RenewalRefused(ValueError):
    """A renewal the loan rule does not allow. `code` is what the client branches on."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


#: The `code` a renewal of a reading room loan (`models.Loan.in_building`) is
#: refused with: the copy is lent for the day, and a later due date would send
#: it home under the shelf's mark (owner, Q195 of ticket 848).
READING_ROOM: Final = "reading_room"

#: The `code` a renewal of a loan claimed returned is refused with (owner, Q242
#: of ticket 844): a renewal says the borrower still has the copy, which the
#: claim denies, and renewed under the claim the loan would carry a due date
#: past the claim that `fees` caps every later late day at. Staff withdraw the
#: claim first when the patron does have it.
CLAIMED_RETURNED: Final = "claimed_returned"


#: How soon after a renewal the same loan may be renewed again (owner,
#: 2026-11-23). A renewal runs from the later of the due date and now, so a
#: second one a second later adds a whole period and spends a renewal: two desks,
#: two tabs or an API client scanning once each. The desk page drops a repeat
#: scan on its own screen; this is the bound no client can step around. The one
#: home of the figure: nothing else states it, the desk's wording included.
RENEWAL_REPEAT_WINDOW: Final = timedelta(minutes=5)


#: The `code` a renewal earlier than its rule's `renew_not_before_days` is
#: refused with (owner, Q317 of ticket 855). An overdue loan is never too
#: soon, so the ruling that an overdue loan may be renewed (2026-11-23) stands.
TOO_SOON: Final = "too_soon"

#: The `code` a renewal is refused with while somebody waits for the title, and
#: once the loan has been renewed as often as its rule allows. Named, as
#: `TOO_SOON` is, because the automatic renewal's digest keys a line on each.
WANTED: Final = "wanted"
RENEWALS_EXHAUSTED: Final = "renewals_exhausted"


@dataclass(frozen=True)
class Wait:
    """A loan rule's `renew_not_before_days` and the zone its days are counted
    in: the library's, else UTC (`circulation.renewal_wait`). **Library days,
    not 24 hour steps back from the due moment**, as the loan period lands a
    due date on a day there: a loan due on the 29th with a wait of 7 renews
    from local midnight starting the 22nd, whatever hour it is due at."""

    days: int
    zone: tzinfo


def renew(
    loan: Loan,
    now: datetime,
    period_days: int | None,
    renewals_allowed: int,
    settle: Callable[[datetime], datetime],
    *,
    wanted: bool,
    wait: Wait | None,
) -> bool:
    """Give this open loan another loan period, if the rule has one to give.

    **From the later of the due date and now**, so renewing early adds a whole
    period to what the borrower already had, and renewing an overdue loan
    leaves it due a period from today rather than still overdue. Renewing an
    overdue loan is allowed: refusing it would send the borrower home with a
    book the desk insists is late.

    Refused for a loan claimed returned (`CLAIMED_RETURNED`) and for a
    reading room loan (`READING_ROOM`), read off the loan, so
    a shelf marked open since it was issued does not make it renewable.
    Refused when the rule issues no due date, since there is nothing to extend,
    while a patron waits for the copy, within `RENEWAL_REPEAT_WINDOW` of the
    last renewal, once `renewals_allowed` renewals have been made, and before
    `renewable_from` (`TOO_SOON`). `settle` moves the new due date off a
    closed day and to the hard due date (`circulation.settle_due`).

    **Whether it renewed**: where `settle` leaves no date later than the one
    the loan has, as for a loan already due at its hard due date, the loan is
    left as it was, its renewals unspent, and False is answered, so the
    caller counts no renewal. A hard due date shortens a renewal, never the
    loan. Does not commit.

    **`wanted` and `wait` are required and keyword only**
    (`lending.wanted`), so no door renewing a loan can leave the queue or the
    rule's wait out (ticket 843, design section 3): both doors that renew, the
    desk and the patron's card, pass them.
    """
    period = _refuse_unrenewable(loan, period_days, wanted)
    _refuse_over_limits(loan, now, renewals_allowed, wait)
    start = max(loan.due_at or now, now)
    settled = settle(start + timedelta(days=period))
    if loan.due_at is not None and settled <= loan.due_at:
        return False
    loan.due_at = settled
    loan.renewals = loan.renewals + 1
    loan.renewed_at = now
    return True


def _refuse_unrenewable(loan: Loan, period_days: int | None, wanted: bool) -> int:
    """The refusals of a loan that cannot be renewed at all, checked first and in
    this order: closed, claimed returned, reading room, no loan period, wanted.
    Answers the loan period, which the refusal of none has just proved there is."""
    if not is_open(loan):
        raise AlreadyClosed(f"loan {loan.id} has come back, so there is nothing to renew")
    _refuse_while_claimed(loan)
    if loan.in_building:
        raise RenewalRefused(READING_ROOM, "A reading room loan is for the day and is not renewed.")
    if period_days is None:
        raise RenewalRefused(
            "no_loan_period", "The loan rule sets no loan period, so there is nothing to renew."
        )
    _refuse_while_wanted(wanted)
    return period_days


def _refuse_over_limits(loan: Loan, now: datetime, renewals_allowed: int, wait: Wait | None) -> None:
    """The refusals of a loan the rule would renew, checked after the others and in
    this order: renewed a moment ago, renewals used up, too soon."""
    if loan.renewed_at is not None and now - loan.renewed_at < RENEWAL_REPEAT_WINDOW:
        raise RenewalRefused("renewed_just_now", "This loan was renewed a moment ago.")
    if loan.renewals >= renewals_allowed:
        raise RenewalRefused(
            RENEWALS_EXHAUSTED, "This loan has been renewed as often as the loan rule allows."
        )
    _refuse_too_soon(loan, now, wait)


def renewable_from(loan: Loan, now: datetime, wait: Wait | None) -> datetime | None:
    """When this loan may first be renewed under `wait`: midnight starting the
    day `wait.days` before its due date, both read in `wait.zone`; where that
    is still after `now`. Else None, as for no wait, no due date, or a loan
    already overdue. What `renew` refuses on and the patron's card shows. Naive UTC."""
    if wait is None or loan.due_at is None:
        return None
    due_on = loan.due_at.replace(tzinfo=UTC).astimezone(wait.zone).date()
    opens = datetime.combine(due_on - timedelta(days=wait.days), time(), tzinfo=wait.zone)
    first = opens.astimezone(UTC).replace(tzinfo=None)
    return first if first > now else None


def _refuse_too_soon(loan: Loan, now: datetime, wait: Wait | None) -> None:
    """`RenewalRefused` `TOO_SOON` before `renewable_from`."""
    if wait is not None and renewable_from(loan, now, wait) is not None:
        raise RenewalRefused(
            TOO_SOON,
            f"This loan may be renewed only in the last {wait.days} days before it is due.",
        )


def _refuse_while_claimed(loan: Loan) -> None:
    """`RenewalRefused` `CLAIMED_RETURNED` while the borrower says the copy came back."""
    if loan.claimed_returned_at is not None:
        raise RenewalRefused(
            CLAIMED_RETURNED, "This loan is claimed returned; withdraw the claim before renewing it."
        )


def _refuse_while_wanted(wanted: bool) -> None:
    """`RenewalRefused` `wanted` while a patron waits for the copy; its words name nobody.

    The rule 826 set, "refused when someone has asked for the title": the
    queue's only pressure on a loan out, since a hold never recalls one.
    """
    if wanted:
        raise RenewalRefused(WANTED, "Somebody is waiting for this title, so this loan cannot be renewed.")


def reschedule(loan: Loan, due: datetime) -> None:
    """Move an open loan's due date to `due`: the library closed on the day it
    fell due (`circulation.move_off_closed_days`). Does not commit."""
    loan.due_at = due


def redate(db: Session, loan: Loan, due: datetime, now: datetime, by_user_id: int, *, wanted: bool) -> None:
    """Give this open loan the due date staff typed (ticket 857), and keep the
    edit in the staff action log (`staff_log.due_date_edited`): when, the
    date it had, the date typed and who typed it (owner, Q384, Q389 and
    Q404). Spends no renewal, moves no renewal stamp and skips the
    renewal limits and the too soon window (owner, Q388).

    Raises `AlreadyClosed` for a loan that came back, and `RenewalRefused`
    with a renewal's own codes where a renewal would be refused whatever its
    limits (owner, Q388): `CLAIMED_RETURNED` under a claim, whose cap on the
    late days a later date would contradict, and `wanted` while a patron
    waits for the copy (`wanted`, required and keyword only as at `renew`).
    The caller holds `due` to the hard due date (`circulation.typed_within_hard_due`)
    and freezes the late days owed first, as before a renewal. Does not commit."""
    if not is_open(loan):
        raise AlreadyClosed(f"loan {loan.id} has come back, so it has no due date to move")
    if loan.claimed_returned_at is not None:
        raise RenewalRefused(
            CLAIMED_RETURNED, "This loan is claimed returned; withdraw the claim before moving its due date."
        )
    if wanted:
        raise RenewalRefused(WANTED, "Somebody is waiting for this title, so its due date cannot be moved.")
    staff_log.due_date_edited(db, loan, due, by_user_id, now)
    loan.due_at = due


def renewals_left(loan: Loan, period_days: int | None, renewals_allowed: int) -> int:
    """How many more times the rule would renew this loan, before the repeat window.

    `renew`'s count read without renewing: none when the rule gives no loan
    period, since there is nothing to extend, none for a reading room loan or
    a loan claimed returned, which `renew` refuses (owner, Q242), and never
    below none. So the patron's card offers no Renew it would refuse.
    """
    if period_days is None or not _renewable(loan):
        return 0
    return max(renewals_allowed - loan.renewals, 0)


def _renewable(loan: Loan) -> bool:
    """Whether `renew` would consider this loan at all: neither read in the building nor claimed returned."""
    return not loan.in_building and loan.claimed_returned_at is None


# ── The counted verbs ─────────────────────────────────────────────────────────
#
# A loan's events are counted in the transaction that makes them (owner, Q212
# A), so each route that issues, renews or takes back a loan calls one of these
# rather than the bare verb above. The bare `close` stays for a loan that ends
# without coming back: `close_as_lost` closes a lost copy's loan, and that is no return.
#
# **Each is counted at its door and its station** (analytics phase A12): the
# door the route names, and the station whose session called it, read here
# so no route can forget it. Never the member who acted (owner, Q217 A).


def issue(db: Session, loan: Loan, door: LoanDoor, now: datetime) -> None:
    """Add a new loan to the session and count it issued at `door`, and a
    reading room loan as one too (INH1). Does not commit.

    A put back task open on the copy closes (`_taken_from_the_counter`).
    """
    db.add(loan)
    db.flush()
    _taken_from_the_counter(db, loan.book_id, now)
    _count_at(db, tallies.Measure.ISSUED, loan, now, door)
    if loan.in_building:
        _count_at(db, tallies.Measure.READING_ROOM_ISSUED, loan, now, door)
    tallies.count_borrower(db, loan, now)
    _borrower_active(db, loan, now)
    log_on_commit(db, logger, "Lent a copy", "loan.created", loan_id=loan.id, book_id=loan.book_id, door=door)


def extend(
    db: Session,
    loan: Loan,
    now: datetime,
    period_days: int | None,
    renewals_allowed: int,
    settle: Callable[[datetime], datetime],
    *,
    wanted: bool,
    wait: Wait | None,
    door: LoanDoor,
    by_user_id: int | None,
) -> bool:
    """`renew`, and count the renewal at `door`; whether it renewed.

    Raises `RenewalRefused` as `renew` does, having counted nothing, and
    counts nothing where `renew` left the loan as it was. **A renewal by
    staff, `by_user_id`, is kept in the staff action log** with the due date
    before and after (`staff_log.loan_renewed`, owner Q406); None for a
    patron renewing their own loan, which no staff member made. Required, so
    no door renewing a loan can leave the question out.
    """
    due_from = loan.due_at
    if not renew(loan, now, period_days, renewals_allowed, settle, wanted=wanted, wait=wait):
        return False
    if by_user_id is not None:
        # Read off the loan: `renew` always sets a due date when it renews.
        staff_log.loan_renewed(db, loan.id, due_from, cast(datetime, loan.due_at), by_user_id, now)
    _count_at(db, tallies.Measure.RENEWED, loan, now, door)
    log_on_commit(
        db, logger, "Renewed a loan", "loan.renewed", loan_id=loan.id, renewals=loan.renewals, door=door
    )
    return True


def count_refusal(db: Session, loan: Loan, refused: RenewalRefused, now: datetime) -> None:
    """Count a refused renewal under its reason. Does not commit.

    **The caller has rolled back first**: a refusal writes nothing else, and
    whatever the attempt had written, such as a frozen fee, must not ride on
    the commit that keeps this count.
    """
    tallies.count_loan(db, tallies.Measure.RENEW_REFUSED, loan, now, detail=refused.code)


def give_back(
    db: Session, loan: Loan, now: datetime, door: LoanDoor, *, back: datetime | None = None, by_user_id: int
) -> None:
    """`close` a loan its borrower brought back at `door`, count the return,
    its lateness and its days out there, and keep who took it back in the
    staff action log (`staff_log.loan_returned`, owner Q406), naming the loan
    and never the borrower.

    Does not commit. **Late is back after the due date**, `_by_month`'s
    reading, so the two counts of a late return agree. **`back` is a desk
    return dated earlier** (ticket 852), when the book came back rather than
    when it was scanned: the loan closes at it, so the late count here, the
    days out and the late return a pruned loan leaves in `CirculationMonth`
    all read it. Never before the loan began (owner, Q391), which the caller
    holds. **The return itself is counted at `now`**, the scan: `RETURNED`
    is the desk's load by the hour (`tallies.HOURLY`), and a book drop dated
    to its day's first moment would file a morning's work at midnight.
    """
    # Seen at the scan, not at `back`: a dated stamp could move it behind a
    # visit since, and the lifecycle would count the patron lapsed sooner.
    _borrower_active(db, loan, now)
    returned = back or now
    late = loan.due_at is not None and returned > loan.due_at
    close(loan, returned)
    staff_log.loan_returned(db, loan.id, by_user_id, now)
    _count_at(db, tallies.Measure.RETURNED, loan, now, door)
    _count_at(db, tallies.Measure.LOAN_DAYS, loan, returned, door, by=days_out(loan, returned))
    _count_late(db, loan, returned, door, late=late)
    _count_claim_end(db, loan, tallies.Measure.CLAIM_RETURNED, now)
    log_on_commit(
        db,
        logger,
        "Took a copy back",
        "loan.returned",
        loan_id=loan.id,
        book_id=loan.book_id,
        late=late,
        door=door,
    )


def _borrower_active(db: Session, loan: Loan, now: datetime) -> None:
    """`patron_seen` for the loan's patron, at the counted issue and return.
    Read before `close`, which may take the patron off the loan."""
    if loan.loaned_to_patron_id is not None:
        patron_seen(db, loan.loaned_to_patron_id, now)


def patron_seen(db: Session, patron_id: int, now: datetime) -> None:
    """Stamp this patron active at `now` and lift a lock the lifecycle set (ticket 875). Does not commit.

    **Called wherever the library sees the patron**: a loan issued or returned,
    a fee paid, a registration renewed, a door's validation. The lifecycle
    measures a lapse from the stamp, because the loans are pruned long before
    24 months pass; a place it is not called deletes a patron who is using the
    library. Seeing them again lifts the lock. The update keeps a `Patron`
    already loaded in the session in step, so a record answered after it
    reads the stamp. **An anonymised row is never stamped**: a loan, payment
    or renewal on the shell would restart its months and put off its deletion,
    and would lift a lock its unlock route refuses to lift.
    """
    db.execute(
        update(Patron)
        .where(Patron.id == patron_id, Patron.anonymised_at.is_(None))
        .values(last_active_at=now, locked_at=None)
    )


def holding(patron_id: InstrumentedAttribute[int]) -> ColumnElement[bool]:
    """Whether this patron has a loan still out, a pickup live or a hold
    waiting, as a condition correlated to the patron it is asked of: the
    lifecycle's skip (ticket 875). No viewer and no book read: a patron in, a
    condition out. A pickup or a hold is something the library still owes
    them, so their record must outlast it.
    """
    return or_(
        exists().where(Loan.loaned_to_patron_id == patron_id, Loan.returned_at.is_(None)),
        exists().where(Pickup.loaned_to_patron_id == patron_id, Pickup.state.in_(LIVE_PICKUP_STATES)),
        exists().where(Hold.patron_id == patron_id, Hold.state == HoldState.WAITING),
    )


def _count_late(db: Session, loan: Loan, now: datetime, door: LoanDoor, *, late: bool) -> None:
    if late:
        _count_at(db, tallies.Measure.RETURNED_LATE, loan, now, door)


def _count_at(
    db: Session, measure: tallies.Measure, loan: Loan, now: datetime, door: LoanDoor, *, by: int = 1
) -> None:
    """`tallies.count_loan` at `door`, and at the station this session is, if any."""
    station = joined_station(db)
    at = station if station is not None else tallies.NONE_ID
    tallies.count_loan(db, measure, loan, now, door=door, station_id=at, by=by)


def _count_claim_end(db: Session, loan: Loan, measure: tallies.Measure, now: datetime) -> None:
    """A claimed loan closed ends its claim (LOS2), as `measure` says how: back
    or lost. The claim stays on the closed loan as its record."""
    if loan.claimed_returned_at is not None:
        tallies.count_loan(db, measure, loan, now)


def open_loans_held_by(
    db: Session, *, patron_id: int | None = None, user_id: int | None = None, recorded: bool = False
) -> int:
    """How many loans one borrower has out, over every Book in the library: a
    patron id or a user id, exactly one. `ValueError` otherwise, since a None
    compared here would count every loan to a typed name.

    `recorded` also counts the open loans that user lent to a typed name, for
    a member whose limit covers them: without it a member at their limit
    lends the next copy to a name of their own choosing (`routers/loans.py`
    `_refuse_past_the_limit`).

    **No viewer, and a count rather than rows**: the desk asks it to apply
    `LoanRule.max_concurrent_loans`, a limit on the borrower rather than on
    what the caller may see, so a Book private to another member still counts.
    It names no title. A refusal at the limit does tell the lender that this
    borrower is at it, a fact about the borrower and never about a Book.
    """
    if (patron_id is None) == (user_id is None) or (recorded and user_id is None):
        raise ValueError("Name exactly one borrower, and a user for the loans they recorded.")
    held_by = Loan.loaned_to_patron_id == patron_id if user_id is None else Loan.loaned_to_user_id == user_id
    if recorded:
        held_by = held_by | ((Loan.loaned_by_user_id == user_id) & Loan.loaned_to_name.is_not(None))
    held = _whole_table(db).open()._query.filter(held_by)
    return held.with_entities(func.count(Loan.id)).scalar() or 0


def overdue_loans_held_by(db: Session, patron_id: int, now: datetime) -> int:
    """How many of this patron's loans are overdue at `now`, over every Book
    in the library: the count the overdue block reads (`circulation.restriction`).

    **`is_overdue`'s rule over the whole table**, with the trashed copy left
    out as `notifications.overdue_clauses` leaves it out, by an EXISTS on the
    loan's own copy: a loan nobody chases blocks nobody. **Restated rather
    than read through `Loans.overdue`**, which needs `books` joined, and
    `_whole_table` joins nothing; each clause is pinned by a test of the block
    in `tests/routers/test_loans.py`, the claimed return's included. No
    viewer, and a count, for `open_loans_held_by`'s reason: a private copy
    still counts.
    """
    late = (
        _whole_table(db)
        .open()
        ._query.filter(
            Loan.loaned_to_patron_id == patron_id,
            Loan.claimed_returned_at.is_(None),
            Loan.due_at < now,
            Loan.book.has(Book.deleted_at.is_(None)),
        )
    )
    return late.with_entities(func.count(Loan.id)).scalar() or 0


def patron_loan_history(db: Session, patron_id: int) -> list[Loan]:
    """Every loan this patron holds or held, as retention keeps them, newest first.

    **For the staff record and the admin's export of a patron** (Q132, Q133),
    which list every row and ask the viewer's Shelf for each title, so a copy
    the viewer may not see is a row reading "a copy you cannot see" rather
    than a gap: a member at the desk is told the patron has it out, never what
    it is. **No Book is read here**, and the caller drops the Book id of a row
    its Shelf did not title, so nothing about a hidden copy leaves but its dates.
    """
    return (
        _whole_table(db)
        ._query.filter(Loan.loaned_to_patron_id == patron_id)
        .order_by(Loan.loaned_at.desc(), Loan.id.desc())
        .all()
    )


def to_declare_lost(db: Session, due_before: datetime, limit: int) -> list[Loan]:
    """The open loans to a patron due before `due_before`, oldest due first, at
    most `limit`: what the automatic declare closes (ticket 844, owner Q188).

    **Rows to write, never to a reader**, so the whole table with no viewer, as
    `prune_closed_before` reaches it: a patron's loan of a member's private copy
    is declared as the desk would declare it, and no title leaves.

    Never a loan claimed returned (the claim stops the chase, Q189), to a
    member or a typed name, with no due date, of a trashed copy, or in the
    reading room: a reading room copy still out is likelier a return the desk
    missed (owner, Q197 of ticket 848), as `notifications.due_for_patrons` says.
    """
    return (
        _whole_table(db)
        .open()
        ._query.filter(
            Loan.claimed_returned_at.is_(None),
            Loan.loaned_to_patron_id.is_not(None),
            Loan.in_building.is_(False),
            Loan.due_at < due_before,
            Loan.book.has(Book.deleted_at.is_(None)),
        )
        .order_by(Loan.due_at, Loan.id)
        .limit(limit)
        .all()
    )


def _whole_table(db: Session) -> Loans:
    """Every loan in the library, with no viewer: the fourth audience.

    **Private.** Four of its callers here, `open_loans_held_by`,
    `overdue_loans_held_by`, `count_closed_before` and `oldest_back`, apply a
    rule about the table rather than about what a reader may see, and return
    no row; `patron_loan_history` returns one patron's loans with no Book, for
    the caller to title through a Shelf; and `to_declare_lost` hands the
    automatic declare its rows to write and nothing to a reader. The deletes, `prune_closed_before` and
    `count_out`, are `_delete_counting` statements with the same reach. A
    route wanting loans to show starts from `seen_by`.
    """
    return Loans(db.query(Loan))


#: The fees `_came_back_before` asks after, as an alias for the reason its
#: docstring gives. Bound at import, so the table it reads is fixed there and
#: `test_shelf` sees a named entity rather than one chosen at run time.
_OWED: Final = aliased(Fee, name="owed")


def _came_back_before(cutoff: datetime) -> ColumnElement[bool]:
    """Every loan that came back before `cutoff` and has no fee still owed on it.

    **An open loan is never one of them**, with no second clause saying so: its
    `returned_at` is NULL, and NULL compared with anything is not true, on
    SQLite and Postgres alike. Adding `IS NOT NULL` would name the column a
    second time for `TestOnlyTheLendingDeskNamesReturnedAt` to count, and say
    nothing the comparison does not.

    **A loan a fee is owed on is kept**, so the patron can still see and
    dispute what the fee is for. In this predicate rather than beside it, so
    the count an admin confirms and the delete stay one statement of the rule.
    Owed is what `models.settled_minor` leaves of the amount, the reading
    `fees.balance` makes; a settled fee keeps nothing.

    **An alias, correlated to `Loan` by name**, because `_unlink_fees` nests
    this inside an `UPDATE fees`: a bare `Fee` would correlate to the row being
    updated rather than range over the table.
    """
    owed = (
        select(_OWED.id)
        .where(_OWED.loan_id == Loan.id, _OWED.amount_minor > settled_minor(_OWED))
        .correlate(Loan)
        .exists()
    )
    return (Loan.returned_at < cutoff) & ~owed


def lent_now(copy: type[Book] | AliasedClass[Book]) -> ColumnElement[bool]:
    """Whether `copy` has an open loan, as a clause for a query over Books.

    **On loan, not out**: a copy put aside for a pickup is not lent, so this is
    the question for a rule about a loan's parties. `shelf.lent_from`, the
    refusal of a restricted mark, asks it of every copy on one shelf, whoever
    may see it. Whether a copy is in is `out_now`. Here rather than there so
    that `returned_at IS NULL` keeps one home.

    **It reads no viewer and returns no row.** It narrows the caller's query,
    which carries the audience; a loan over a private Book can only hide a
    copy the caller's own clause already chose.

    `correlate(copy)` is load bearing: the copy is a second `books` in the
    caller's FROM, and SQLAlchemy would otherwise correlate it out of this
    subquery or leave it uncorrelated, and count every loan in the table.
    """
    return select(Loan.id).where(open_loan_on(copy)).correlate(copy).exists()


def open_loan_on(copy: type[Book] | AliasedClass[Book]) -> ColumnElement[bool]:
    """The join from `copy` to its open loan, as a clause over Books and Loans.

    **For a caller that wants the loan itself**, as `analytics`' FEE6 weighs
    each open loan's fee: joined on this, a lent copy's earlier, closed loans
    never load. `lent_now` asks the same clause as an EXISTS, so the open
    filter keeps one spelling between them. Reads no viewer: the caller's
    query over Books carries the audience, as `lent_now`'s does.
    """
    return (Loan.book_id == copy.id) & Loan.returned_at.is_(None)


def out_now(copy: type[Book] | AliasedClass[Book], now: datetime) -> ColumnElement[bool]:
    """Whether `copy` is out at `now`: lent, or put aside for a live pickup.

    **The SQL form of `unavailable_on`**, for `Shelf._with_a_copy_in`, the copy
    in filter, which has to ask inside SQL what that function answers for ids
    in hand: a listing narrowed in Python would page wrongly. Correlated for
    `lent_now`'s reason, and reading no viewer for the same one.
    """
    held = select(Pickup.id).where(Pickup.book_id == copy.id, _live_pickup(now)).correlate(copy).exists()
    return lent_now(copy) | held


def _live_pickup(now: datetime) -> ColumnElement[bool]:
    """Whether a pickup holds its copy at `now`: a live state, and not on the counter past its date.

    **Lapse is read, not scheduled** (design, section 1): a `ready` row whose
    `expires_at` has passed counts as lapsed here before any write stores it,
    so a ticker that stopped could never leave a copy held for ever.
    `expires_at` is naive UTC, as `now` is.
    """
    lapsed = (Pickup.state == PickupState.READY) & (Pickup.expires_at <= now)
    return Pickup.state.in_(LIVE_PICKUP_STATES) & ~lapsed


def pickup_is_open(pickup_id: Any) -> ColumnElement[bool]:
    """Whether the pickup with id `pickup_id` is still in a live state, whatever its date.

    For a reader that follows a pickup it holds a reference to (the print queue),
    which cares whether the pickup was closed and not whether its copy is still
    held at this instant, so it takes the state alone. A second reading of
    `Pickup.state` outside this module is what `TestOnlyTheLendingDeskReads...`
    refuses.
    """
    return exists().where(Pickup.id == pickup_id, Pickup.state.in_(LIVE_PICKUP_STATES))


def unavailable_on(db: Session, book_ids: Collection[int], now: datetime) -> frozenset[int]:
    """Which of these Books are out at `now`: an open loan, or a live pickup.

    **"Is it in" is this function's to answer** (owner, Q100 of ticket 825):
    the counts and the filter a reader sees, the public availability and the
    desk's narrowing of a scan to lend all read it, so a copy fetched for one
    borrower is never offered to another. `Loans.open_on` keeps its own
    question, which loan is open, for the badge, a return and the stocktake,
    which expects a held copy on its shelf because it never left (Q102).
    **No viewer**, for `open_on`'s reason: every caller resolved these ids
    through the Shelf. One statement, none for an empty set.
    """
    ids = frozenset(book_ids)
    if not ids:
        return frozenset()
    lent = select(Loan.book_id).where(Loan.book_id.in_(ids), Loan.returned_at.is_(None))
    held = select(Pickup.book_id).where(Pickup.book_id.in_(ids), _live_pickup(now))
    return frozenset(db.scalars(lent.union(held)))


def reshelving_hours(db: Session) -> int:
    """How many hours a returned copy reads as being reshelved, an admin's setting; 0 is off (ticket 859)."""
    return settings_store.get_int(db, SettingKey.RESHELVING_HOURS, minimum=0, maximum=MAX_RESHELVING_HOURS)


def reshelving_on(db: Session, book_ids: Collection[int], now: datetime) -> frozenset[int]:
    """Which of these Books are being reshelved at `now` (ticket 859): back from a loan
    within `reshelving_hours`, and neither out nor put aside since.

    **A label, never a lock.** A copy being reshelved is in to `unavailable_on`,
    so it is lent, captured for a hold and counted in as any other: Koha's cart
    and Evergreen's Reshelving status both lend from the cart. Only the desk's
    copy list reads it, at the desk and at a joined station for the copies a
    scan names, never a listing or a public page, so the public answer keeps
    its three values (issue #29).

    **Library mode only**, where its setting is drawn: a household that left
    library mode has no field to turn it off. **A loan closed as lost is not a
    return**: its copy left the shelf. Read off the loans alone, so a setting
    changed takes effect at once, with nothing to sweep. A raw select by ids
    rather than `Loans.back_since`, as `unavailable_on`: no viewer, for
    `open_on`'s reason, and the ids are all it returns. No statement past the
    settings' while it is off or the set is empty.
    """
    ids = frozenset(book_ids)
    hours = reshelving_hours(db) if ids and settings_store.library_mode(db) else 0
    if not hours:
        return frozenset()
    back = select(Loan.book_id).where(
        Loan.book_id.in_(ids), Loan.lost_at.is_(None), Loan.returned_at >= now - timedelta(hours=hours)
    )
    return frozenset(db.scalars(back)) - unavailable_on(db, ids, now)


def live_pickups_on(db: Session, book_ids: Collection[int], now: datetime) -> dict[int, Pickup]:
    """The live pickup holding each of these Books at `now`, by book id.

    At most one per Book while every lapsed row has been stored, which
    `uq_pickups_one_live_per_book` holds; a `ready` row read as lapsed is not
    returned. No viewer, for `open_on`'s reason. None for an empty set.
    """
    ids = frozenset(book_ids)
    if not ids:
        return {}
    rows = db.scalars(select(Pickup).where(Pickup.book_id.in_(ids), _live_pickup(now)))
    return {row.book_id: row for row in rows}


def store_lapses(db: Session, book_ids: Collection[int], now: datetime) -> None:
    """Store `lapsed` on every pickup of these Books that is ready and past its date.

    **The first write that touches a lapsed row stores it**, so the row stops
    holding `uq_pickups_one_live_per_book`: a merge moving two pickups onto one
    copy, or a later door filing a fresh one, needs the index free first. It
    closes at its own `expires_at`, the moment it lapsed, and by nobody. The
    put back task stays open (`put_back_at` null). Synchronised by `fetch`,
    so a row the session already holds reads `lapsed` too: the merge moves
    loaded objects.
    """
    if not book_ids:
        return
    lapsed = (
        Pickup.book_id.in_(frozenset(book_ids)),
        Pickup.state == PickupState.READY,
        Pickup.expires_at <= now,
    )
    moved = db.scalars(
        update(Pickup)
        .where(*lapsed)
        .values(state=PickupState.LAPSED, closed_at=Pickup.expires_at)
        .returning(Pickup.id)
        .execution_options(synchronize_session="fetch")
    ).all()
    _count_lapses(db, moved, now)


def _count_lapses(db: Session, pickup_ids: Collection[int], now: datetime) -> None:
    """Count each of these pickups lapsed, at `now`, the write that stores it, as `store_expiries` counts.

    **Not at its `expires_at`**: a copy left on the counter past the 31st
    and touched on the 4th would add a lapse to a month already closed (Q248).
    **Only the ids the UPDATE returned**: read before it, a row another
    writer stored meanwhile would count twice on Postgres. Their copies and
    collections are loaded in one statement, not one per pickup.
    """
    if not pickup_ids:
        return
    loaded = joinedload(Pickup.book).joinedload(Book.collection)
    for pickup in db.scalars(select(Pickup).where(Pickup.id.in_(pickup_ids)).options(loaded)):
        tallies.count_copy(db, tallies.Measure.PICKUP_LAPSED, pickup.book, now)


def collect(db: Session, pickup: Pickup, loan: Loan, now: datetime, by_user_id: int) -> None:
    """Close a live pickup as collected by `loan`, the flushed loan just issued to its borrower; counted."""
    _count_collected(db, pickup, now)
    pickup.state = PickupState.COLLECTED
    pickup.closed_at = now
    pickup.closed_by_user_id = by_user_id
    pickup.loan_id = loan.id
    _log_on_commit_of(pickup, "Collected a pickup", "pickup.collected", pickup_id=pickup.id, loan_id=loan.id)


def _count_collected(db: Session, pickup: Pickup, now: datetime) -> None:
    """Count a pickup collected, and where it reached the counter, the whole minutes it stood there."""
    tallies.count_copy(db, tallies.Measure.PICKUP_COLLECTED, pickup.book, now)
    if pickup.ready_at is None:
        return
    tallies.count_copy(db, tallies.Measure.COLLECTED_FROM_COUNTER, pickup.book, now)
    minutes = _minutes(pickup.ready_at, now)
    tallies.count_copy(db, tallies.Measure.COLLECT_MINUTES, pickup.book, now, by=minutes)


def _minutes(start: datetime, end: datetime) -> int:
    """The whole minutes from `start` to `end`, none where a clock ran back."""
    return max(0, int((end - start).total_seconds()) // 60)


def _filed(db: Session, pickup: Pickup | None, now: datetime) -> Pickup | None:
    """Count `pickup` filed under its door, where one was put aside. Returns it.

    For a new request only: `pass_on` moves one already counted to another
    copy, and queues its slip itself. Every pickup filed queues its slip here
    while the switch is on (`printing.slip_filed`).
    """
    if pickup is not None:
        tallies.count_copy(db, tallies.Measure.PICKUP_FILED, pickup.book, now, detail=str(pickup.source))
        printing.slip_filed(db, pickup.id, now)
    return pickup


def file_pickup(db: Session, request: LoanRequest, now: datetime, over_limit_by: int | None) -> Pickup | None:
    """Put an approved `request`'s copy aside for its borrower, or None where the copy is out. Flushed.

    `over_limit_by` is the approving admin where the patron is at their
    request limit (`routers/loans._past_the_request_limit`), stored as the trace.

    **Under the caller's `database.hold_book_ceilings` on the copy**, which
    every lend takes too (`routers/loans._refuse_to_lend`), so a loan and a
    pickup filed at once cannot both pass the check below on Postgres. A ready
    row past its date is stored `lapsed` first, so it frees the copy for this
    one (owner, Q104).

    **On SQLite the hold takes no lock.** `uq_pickups_one_live_per_book`
    backs a pickup racing a pickup there (the flush raises `IntegrityError`),
    but nothing spans `loans` and `pickups`: a lend that read the copy in
    before this commits still inserts its loan, leaving the copy both out
    and put aside.
    """
    filed = _put_aside(
        db,
        Pickup(
            book_id=request.book_id,
            loaned_to_user_id=request.loaned_to_user_id,
            loaned_to_patron_id=request.loaned_to_patron_id,
            loaned_to_name=request.loaned_to_name,
            source=PickupSource.APPROVAL,
            loan_request_id=request.id,
            requested_at=now,
            over_limit_by_user_id=over_limit_by,
        ),
        now,
    )
    return _filed(db, filed, now)


def put_aside_for_patron(
    db: Session, book_id: int, patron_id: int, now: datetime, source: PickupSource = PickupSource.PATRON
) -> Pickup | None:
    """Put `book_id` aside for a patron who asked for it, or None where it is out. Flushed.

    The copy is the caller's to choose and to have held
    (`database.hold_book_ceilings`), for `file_pickup`'s reason;
    `circulation.may_file` says whether this patron may ask at all. `source`
    is the door they asked through: signed in, or a card typed at a Lectern.
    """
    pickup = Pickup(book_id=book_id, loaned_to_patron_id=patron_id, source=source, requested_at=now)
    return _filed(db, _put_aside(db, pickup, now), now)


def _put_aside(db: Session, pickup: Pickup, now: datetime) -> Pickup | None:
    """Add `pickup` unless its copy is out at `now`, storing a lapse on that copy first. Flushed."""
    store_lapses(db, [pickup.book_id], now)
    if pickup.book_id in unavailable_on(db, [pickup.book_id], now):
        return None
    _taken_from_the_counter(db, pickup.book_id, now)
    db.add(pickup)
    db.flush()
    return pickup


def _taken_from_the_counter(db: Session, book_id: int, now: datetime) -> None:
    """Close every put back task open on `book_id`, as a loan or a new pickup takes the copy.

    **A copy taken again needs no putting back** (Q104: a new request takes
    it from the counter). Left open, the task returns to To put back once the
    copy comes back, for a copy already handled, and a copy that lapsed
    twice shows two. Stamped `now`, by nobody.
    """
    db.execute(
        update(Pickup)
        .where(Pickup.book_id == book_id, _waits_to_go_back(now))
        .values(put_back_at=now)
        .execution_options(synchronize_session="fetch")
    )


def live_pickups_for(db: Session, patron_id: int, now: datetime) -> list[Pickup]:
    """The pickups holding a copy for this patron at `now`, oldest first, whichever door filed them.

    What a patron's request limit counts (`circulation.may_file`): a ready
    row past its date is lapsed and counts no more. No viewer: the patron is
    the session's own, and nothing here names a copy to anybody else.
    """
    live = select(Pickup).where(Pickup.loaned_to_patron_id == patron_id, _live_pickup(now))
    return list(db.scalars(live.order_by(Pickup.id)))


def ready_on_the_counter(query: Query[Pickup], now: datetime) -> Query[Pickup]:
    """`query` narrowed to pickups ready and still holding at `now`, by patron, then date.

    For the ready notice (`notifications.ready_for_patrons`): a ready row
    past `expires_at` has lapsed before any write stores it, as `_live_pickup`
    reads it, so the notice never sends a patron to an empty counter. Ordered
    by patron, then the soonest to lapse, so one patron's pickups are adjacent.
    """
    ready = (Pickup.state == PickupState.READY) & _live_pickup(now)
    return query.filter(ready).order_by(Pickup.loaned_to_patron_id, Pickup.expires_at, Pickup.id)


def lapsing_on_the_counter(query: Query[Pickup], now: datetime, lead: timedelta) -> Query[Pickup]:
    """`ready_on_the_counter`, narrowed to the pickups that lapse within `lead` of `now`.

    For the lapsing notice (`notifications.lapsing_for_patrons`): a copy still
    holding, whose last moment falls inside the lead. Ordered as
    `ready_on_the_counter` orders.
    """
    return ready_on_the_counter(query, now).filter(lapses_within(now, lead))


def lapses_within(now: datetime, lead: timedelta) -> ColumnElement[bool]:
    """Whether a pickup's `expires_at` falls within `lead` of `now`: the lapsing notice's window.

    Public for the ready notice's stamp as well (`notifications.run_ready_notices`):
    a ready mail sent inside this window already named the last day, so it
    stands in for the lapsing one.
    """
    return Pickup.expires_at <= now + lead


#: The doors a patron files through themselves, so the patron may close what
#: they filed. An approval's pickup closes with its request, and a desk's is
#: the desk's word to the patron.
_A_PATRONS_OWN: Final = (PickupSource.PATRON, PickupSource.LECTERN)


def cancel_for_patron(db: Session, patron_id: int, book_ids: Collection[int], now: datetime) -> int:
    """Cancel this patron's own live requests on these copies at `now`; how many. Flushed.

    Closed by nobody, since a patron is not a user. A copy that was ready
    keeps its put back task open (`put_back_at` null), as a lapse does.
    """
    live = select(Pickup).where(
        Pickup.loaned_to_patron_id == patron_id,
        Pickup.book_id.in_(frozenset(book_ids)),
        Pickup.source.in_(_A_PATRONS_OWN),
        _live_pickup(now),
    )
    rows = list(db.scalars(live))
    for pickup in rows:
        pickup.state = PickupState.CANCELLED
        pickup.closed_at = now
        tallies.count_copy(db, tallies.Measure.PICKUP_CANCELLED, pickup.book, now)
    db.flush()
    return len(rows)


def pickups_filed_by(db: Session, request_ids: Collection[int], now: datetime) -> dict[int, PickupState]:
    """Where the pickup each of these requests filed stands at `now`, by request id.

    A ready row past its date reads `lapsed`, as every reader here reads it. A
    request with no pickup is absent: one approved before approval filed
    pickups issued its loan at once. One statement, none for an empty set.

    **A request with several pickups reads its live one, else its newest.**
    A copy not found passes the pickup to the next copy (Q102), leaving one
    request a closed row and a live one; reading whichever the database
    returned last told the requester the pickup was cancelled while a copy
    waited for them.
    """
    ids = frozenset(request_ids)
    if not ids:
        return {}
    rows = db.execute(
        select(Pickup.loan_request_id, Pickup.state, Pickup.expires_at)
        .where(Pickup.loan_request_id.in_(ids))
        .order_by(Pickup.id)
    )
    filed: dict[int, PickupState] = {}
    for request_id, state, expires_at in rows:
        if request_id is not None and filed.get(request_id) not in LIVE_PICKUP_STATES:
            filed[request_id] = PickupState.LAPSED if _past_its_date(state, expires_at, now) else state
    return filed


def _past_its_date(state: PickupState, expires_at: datetime | None, now: datetime) -> bool:
    """`_live_pickup`'s lapse, for a row in hand: ready, and its date passed."""
    return state == PickupState.READY and expires_at is not None and expires_at <= now


def holds_for(pickup: Pickup, user_id: int | None, patron_id: int | None, name: str | None) -> bool:
    """Whether `pickup` is put aside for this borrower: the same one of the three, the same value."""
    return (pickup.loaned_to_user_id, pickup.loaned_to_patron_id, pickup.loaned_to_name) == (
        user_id,
        patron_id,
        name,
    )


# ── The fetch inbox: from the shelf to the counter, and back ─────────────────
#
# Ticket 825, devices design 2 phase 4. Every verb is one UPDATE that still
# requires the state it moves from, `cancel_hold`'s reason: of two members
# pressing at once, the second matches no row and is refused, rather than
# overwriting what the first wrote. Library mode only, at the door.

#: The `code` of each refusal an inbox verb raises.
NOT_TO_FETCH: Final = "not_to_fetch"
NOT_LIVE: Final = "not_live"
NOTHING_TO_PUT_BACK: Final = "nothing_to_put_back"

#: The most rows one inbox list answers. A library with more copies than this
#: waiting on one list has a backlog no screen helps with; the counts say how many.
INBOX_MAX: Final = 500

_TO_FETCH: Final = (PickupState.REQUESTED, PickupState.FETCHING)


class PickupRefused(ValueError):
    """An inbox verb a pickup's state no longer allows: `code` says which, `message` says it to the desk."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def fetch(db: Session, pickup: Pickup) -> None:
    """Mark a requested pickup as being fetched (owner, Q101), so two members never walk to one shelf.

    `PickupRefused` `not_to_fetch` where somebody is fetching it already or it left the list.
    """
    _step(
        db,
        pickup,
        Pickup.state == PickupState.REQUESTED,
        {"state": PickupState.FETCHING},
        PickupRefused(NOT_TO_FETCH, "Somebody is fetching this copy already, or it is no longer to fetch."),
    )


def make_ready(db: Session, pickup: Pickup, now: datetime, until: datetime) -> None:
    """Put a requested or fetched pickup on the counter until `until`, its date fixed now (Q103).

    `until` is the caller's, from `circulation.ready_until`: this module reads
    no calendar. `PickupRefused` `not_to_fetch` where it is no longer to fetch.
    """
    _step(
        db,
        pickup,
        Pickup.state.in_(_TO_FETCH),
        {"state": PickupState.READY, "ready_at": now, "expires_at": until},
        PickupRefused(NOT_TO_FETCH, "This copy is no longer to fetch."),
    )
    tallies.count_copy(db, tallies.Measure.PICKUP_READY, pickup.book, now)
    tallies.count_copy(
        db, tallies.Measure.FETCH_MINUTES, pickup.book, now, by=_minutes(pickup.requested_at, now)
    )
    log_on_commit(db, logger, "Put a pickup on the counter", "pickup.ready", pickup_id=pickup.id)


def cancel_pickup(db: Session, pickup: Pickup, now: datetime, by_user_id: int) -> None:
    """Close a live pickup as cancelled by the desk. Flushed.

    A copy that was on the counter keeps its put back task open (Q104). A
    hold this pickup filled stays filled (843 design, section 3). Its lapse
    is stored first, so a ready row past its date is refused `not_live`
    rather than cancelled after it lapsed.
    """
    store_lapses(db, [pickup.book_id], now)
    _step(
        db,
        pickup,
        _live_pickup(now),
        {"state": PickupState.CANCELLED, "closed_at": now, "closed_by_user_id": by_user_id},
        PickupRefused(NOT_LIVE, "This pickup is already closed."),
    )
    tallies.count_copy(db, tallies.Measure.PICKUP_CANCELLED, pickup.book, now)
    log_on_commit(db, logger, "Cancelled a pickup", "pickup.cancelled", pickup_id=pickup.id)


def not_found(db: Session, pickup: Pickup, now: datetime, by_user_id: int) -> None:
    """Close a pickup whose copy the fetcher did not find on its shelf (Q102).

    The caller passes it on to another copy in (`pass_on`), or else returns
    a hold it filled to the queue (`release_hold`). `PickupRefused`
    `not_to_fetch` where it is no longer to fetch.
    """
    _step(
        db,
        pickup,
        Pickup.state.in_(_TO_FETCH),
        {"state": PickupState.NOT_FOUND, "closed_at": now, "closed_by_user_id": by_user_id},
        PickupRefused(NOT_TO_FETCH, "This copy is no longer to fetch."),
    )
    tallies.count_copy(db, tallies.Measure.PICKUP_NOT_FOUND, pickup.book, now)
    log_on_commit(db, logger, "Closed a pickup as not found", "pickup.not_found", pickup_id=pickup.id)


def pass_on(db: Session, closed: Pickup, book_id: int, now: datetime) -> Pickup | None:
    """File `closed`'s pickup again on `book_id`, or None where that copy is out. Flushed.

    The same borrower, door, request and override, and the same
    `requested_at`, so the new row keeps its place in the walk. A hold the
    closed one filled names the new one. The copy is the caller's to choose
    and to have held (`database.hold_book_ceilings`), for `file_pickup`'s reason.
    """
    pickup = _put_aside(
        db,
        Pickup(
            book_id=book_id,
            loaned_to_user_id=closed.loaned_to_user_id,
            loaned_to_patron_id=closed.loaned_to_patron_id,
            loaned_to_name=closed.loaned_to_name,
            source=closed.source,
            loan_request_id=closed.loan_request_id,
            over_limit_by_user_id=closed.over_limit_by_user_id,
            requested_at=closed.requested_at,
        ),
        now,
    )
    if pickup is not None:
        # The copy changed, so the slip the closed pickup printed names the wrong one.
        printing.slip_filed(db, pickup.id, now)
        db.execute(
            update(Hold)
            .where(Hold.pickup_id == closed.id)
            .values(pickup_id=pickup.id)
            .execution_options(synchronize_session="fetch")
        )
    return pickup


def release_hold(db: Session, pickups: Collection[Pickup], now: datetime) -> list[int]:
    """Return the holds these closed pickups filled to waiting, at their old place, counted; their ids.

    **For a pickup nobody can collect**: not found with no other copy in
    (`circulation.not_found`), or cancelled by an admin's lend of its copy to
    another reader (`routers.loans`, owner, Q322). A copy put aside cannot be trashed (Q229), so
    the trash never reaches here. Left filled, the patron would wait on a pickup that is
    gone, and the queue would never offer them the next copy. The place is
    kept because position is read from `placed_at` (`positions`).
    **Counted returned with the wait its fill counted**, so REQ6 reads one
    fill and one wait once it fills again. One statement per pickup: its
    `requested_at` is the moment it filled the hold (`_put_aside_for`).
    """
    released: list[int] = []
    for pickup in pickups:
        returned = db.execute(
            update(Hold)
            .where(Hold.pickup_id == pickup.id, Hold.state == HoldState.FILLED)
            .values(state=HoldState.WAITING, closed_at=None, closed_by_user_id=None, pickup_id=None)
            .returning(Hold.id, Hold.placed_at)
            .execution_options(synchronize_session="fetch")
        ).all()
        for hold_id, placed_at in returned:
            released.append(hold_id)
            _count_returned(db, _days(placed_at, pickup.requested_at), now)
    return released


def _count_returned(db: Session, waited: int, now: datetime) -> None:
    """Count a hold returned to waiting, and the whole days its fill had counted."""
    tallies.count(db, tallies.Measure.HOLD_RETURNED, now)
    tallies.count(db, tallies.Measure.RETURNED_WAIT_DAYS, now, by=waited)


def put_back(db: Session, pickup: Pickup, now: datetime) -> None:
    """Close the put back task of a copy that reached the counter and was not collected (Q104).

    Its lapse is stored first. `PickupRefused` `nothing_to_put_back` where the
    task is closed, the pickup is still live or never reached the counter, or
    the copy is out again, lent or put aside for somebody else.
    """
    store_lapses(db, [pickup.book_id], now)
    refusal = PickupRefused(NOTHING_TO_PUT_BACK, "This copy has nothing to put back.")
    if pickup.book_id in unavailable_on(db, [pickup.book_id], now):
        raise refusal
    _step(db, pickup, _waits_to_go_back(now), {"put_back_at": now}, refusal)


def _step(
    db: Session,
    pickup: Pickup,
    came_from: ColumnElement[bool],
    values: dict[str, Any],
    refusal: PickupRefused,
) -> None:
    """Write `values` while the row still matches `came_from`, then read it afresh; else raise `refusal`."""
    moved = cast(
        CursorResult[Any],
        db.execute(
            update(Pickup)
            .where(Pickup.id == pickup.id, came_from)
            .values(**values)
            .execution_options(synchronize_session=False)
        ),
    )
    if moved.rowcount != 1:
        raise refusal
    db.refresh(pickup)


def _waits_to_go_back(now: datetime) -> ColumnElement[bool]:
    """Whether a pickup's copy reached the counter, was not collected, and is not yet back on its shelf.

    A ready row past its date counts, before anything stores its lapse.
    """
    closed = Pickup.state.in_((PickupState.CANCELLED, PickupState.LAPSED))
    lapsed = (Pickup.state == PickupState.READY) & (Pickup.expires_at <= now)
    return Pickup.ready_at.is_not(None) & Pickup.put_back_at.is_(None) & (closed | lapsed)


def _on_tab(tab: InboxTab, now: datetime) -> ColumnElement[bool]:
    """The pickups one inbox list holds. To put back leaves out a copy out again.

    **Exhaustive**, so a list added to `InboxTab` fails the type check here
    rather than reading as To put back, and `inbox_counts`, which counts
    every member, cannot count it so either.
    """
    match tab:
        case InboxTab.TO_FETCH:
            return Pickup.state.in_(_TO_FETCH)
        case InboxTab.ON_THE_COUNTER:
            return (Pickup.state == PickupState.READY) & (Pickup.expires_at > now)
        case InboxTab.TO_PUT_BACK:
            return _waits_to_go_back(now) & ~out_now(Book, now)
        case _:
            assert_never(tab)


def _inbox_order(sort: InboxSort) -> tuple[Any, ...]:
    """`sort`'s order; the pickup's id last, so two reads agree."""
    if sort is InboxSort.SHELF:
        return (func.coalesce(ShelfCollection.name, ""), func.coalesce(Book.location, ""), Book.id, Pickup.id)
    surname = func.coalesce(
        Patron.surname_folded, func.lower(Pickup.loaned_to_name), func.lower(User.username), ""
    )
    return (surname, func.coalesce(Patron.given_names_folded, ""), Pickup.requested_at, Pickup.id)


@dataclass(frozen=True, slots=True)
class InboxRow:
    """One pickup as the inbox lists it, with its copy and borrower.

    `patron` is None for a member or a typed name; `username` is the member's.
    """

    pickup: Pickup
    book_id: int
    title: str
    author: str | None
    accession: str | None
    location: str | None
    collection: str | None
    patron: Patron | None
    username: str | None


def inbox(shelf: Shelf, tab: InboxTab, sort: InboxSort, now: datetime) -> list[InboxRow]:
    """One inbox list, in `sort`'s order, at most `INBOX_MAX` rows: one statement.

    **Through the caller's Shelf**, so a copy the viewer may not see, or one
    in the bin, is never listed. The collection is named for a copy the
    viewer sees, which `Shelving`'s rule allows.
    """
    query = _inbox_rows(shelf).filter(_on_tab(tab, now)).order_by(*_inbox_order(sort)).limit(INBOX_MAX)
    return [InboxRow(*row) for row in query.all()]


def slip_rows(shelf: Shelf, pickup_ids: Collection[int]) -> list[InboxRow]:
    """The live pickups among `pickup_ids` as the inbox reads them, by surname: what their slips print.

    Through the caller's Shelf for `inbox`'s reason. A closed pickup is left
    out whatever its date, so a slip is never printed for one nobody fetches.
    In the stack order's input order (Q117): surname, given names, requested at.
    """
    query = (
        _inbox_rows(shelf)
        .filter(Pickup.id.in_(pickup_ids), Pickup.state.in_(LIVE_PICKUP_STATES))
        .order_by(*_inbox_order(InboxSort.SURNAME))
    )
    return [InboxRow(*row) for row in query.all()]


def _inbox_rows(shelf: Shelf) -> Query[Any]:
    """Each pickup on a copy this Shelf holds, with its copy's facts and its borrower."""
    return (
        shelf.select(
            Pickup,
            Book.id,
            Book.title,
            Book.author,
            Book.accession,
            Book.location,
            ShelfCollection.name,
            Patron,
            User.username,
        )
        .join(Pickup, Pickup.book_id == Book.id)
        .outerjoin(ShelfCollection, ShelfCollection.id == Book.collection_id)
        .outerjoin(Patron, Patron.id == Pickup.loaned_to_patron_id)
        .outerjoin(User, User.id == Pickup.loaned_to_user_id)
    )


def patron_of_pickup_code(db: Session, scanned: str) -> int | None:
    """The patron a live pickup carrying the code `scanned` reads as is for; None for anything else.

    What the slip's second barcode opens at the desk (Q113). **A closed
    pickup's code names nobody**, so a slip left in a returned book reads as
    whatever else the scan might be, and so does a member's or a typed name's
    pickup, which has no patron record to open. A scan without a pickup
    code's shape and check costs no query.
    """
    if not accession.is_pickup_code(scanned):
        return None
    code = accession.without_wedge_noise(scanned).upper()
    return db.scalar(
        select(Pickup.loaned_to_patron_id).where(
            Pickup.code == code, Pickup.state.in_(LIVE_PICKUP_STATES), Pickup.loaned_to_patron_id.is_not(None)
        )
    )


def inbox_counts(shelf: Shelf, now: datetime) -> dict[InboxTab, int]:
    """How many pickups each inbox list holds for this Shelf's viewer: one statement per list."""
    counted = shelf.select(func.count(Pickup.id)).join(Pickup, Pickup.book_id == Book.id)
    return {tab: counted.filter(_on_tab(tab, now)).scalar() or 0 for tab in InboxTab}


def count_closed_before(db: Session, cutoff: datetime) -> int:
    """How many loans `prune_closed_before` would delete at this cutoff."""
    closed = _whole_table(db)._query.filter(_came_back_before(cutoff))
    return closed.with_entities(func.count(Loan.id)).scalar() or 0


def oldest_back(db: Session) -> datetime | None:
    """When the loan that came back longest ago, of every loan kept in the library, came back.

    The statistics' age of the oldest loan retention has left (SYS4). No
    `IS NOT NULL`: `min` skips an open loan's NULL on both engines.
    """
    oldest: datetime | None = _whole_table(db)._query.with_entities(func.min(Loan.returned_at)).scalar()
    return oldest


def prune_closed_before(db: Session, cutoff: datetime) -> int:
    """Delete every loan that came back before `cutoff`, count it into its month, and say how many.

    **Every loan in the library, with no viewer**: retention is a rule about the
    table, run by the ticker or an admin. Open loans are never deleted, whatever
    their age: the predicate is `_came_back_before`, shared with the count an
    admin confirms, so the number confirmed is the number deleted. Does not
    commit, so the count and the delete land together or not at all.

    **A private Book's loans are deleted and counted nowhere** (owner,
    2026-11-23): they are a member's own lending, not the library's
    circulation. `shelf.private_among` tells them apart, the bin included. No
    title is written: a live item is named at read time through the Shelf.
    """
    which = _came_back_before(cutoff)
    _unlink_fees(db, which)
    gone = _delete_counting(db, which)
    ids = sorted({book_id for book_id, *_ in gone})
    private: set[int] = set()
    for batch in itertools.batched(ids, _BATCH, strict=False):
        private |= private_among(db, batch)
    _tally(db, [row for row in gone if row[0] not in private])
    return len(gone)


def count_out(db: Session, book: Book) -> None:
    """Delete every loan of a Book about to be purged, counting each into its month. Does not commit.

    `routers/books.py`'s `_purge` calls this before `db.delete`, whose cascade
    would otherwise take the loans with nothing counted. A private Book's loans
    are deleted and counted nowhere, as at a prune. A public Book leaves its
    title on every month it has, the only time a title is stored, so the figure
    still names the item once the Shelf cannot. An open loan counts as issued:
    it was. A fee on one of them stays with the patron and loses the loan.

    **The loans are deleted before the months are written**, the prune's order,
    so a purge racing the ticker over one Book takes its locks in the same
    sequence and neither waits on the other in a cycle.
    """
    which = Loan.book_id == book.id
    _unlink_fees(db, which)
    gone = _delete_counting(db, which)
    # The cascade reloads the collection and finds it empty. Left loaded, it
    # deletes each row a second time and the flush raises on the missing row.
    db.expire(book, ["loans"])
    if not book.is_private:
        _tally(db, gone)
        # Flushed so the title lands on a month this purge has just added too.
        db.flush()
        _name_the_gone(db, book.id, book.title)


def carry_months(db: Session, keeper: Book, losers: Sequence[Book]) -> None:
    """Move the losers' monthly counts onto the keeper a merge leaves. Does not commit.

    `folding._carry_loans` calls this: `circulation_months` has no foreign key,
    so `folding.TRANSFERS`, derived from the children of `books`, never sees
    it, and the loans transfer is the one whose history this is. Without it the
    loser's months stay under a dead id and the keeper's history is split.

    A public keeper takes them, summed into its own month where both have one.
    A private keeper takes nothing, as its own loans count nowhere: each loser
    is then gone as at a purge, and a public loser's months keep its title.

    **The losers' months may move as values read here** only because the caller
    has repointed their loans first, and the flush below writes that UPDATE
    before the read: a prune of those loans then waits on the merge's row locks,
    or the merge on the prune's, and tallies to the keeper. Called before the
    repoint, a prune could add to a loser's month this has already read and
    deleted, and the count would be lost.
    """
    loser_ids = [loser.id for loser in losers]
    if keeper.is_private:
        for loser in losers:
            if not loser.is_private:
                _name_the_gone(db, loser.id, loser.title)
        return
    db.flush()
    moving = [
        row
        for batch in itertools.batched(loser_ids, _BATCH, strict=False)
        for row in db.query(CirculationMonth).filter(CirculationMonth.book_id.in_(batch))
    ]
    counts = [
        ((keeper.id, row.year, row.month), (row.issued, row.renewed, row.returned_late)) for row in moving
    ]
    for row in moving:
        db.delete(row)
    _add_to_months(db, counts)


def _name_the_gone(db: Session, book_id: int, title: str) -> None:
    """Write `title` on every month this item has, once the Shelf can no longer name it."""
    db.query(CirculationMonth).filter(CirculationMonth.book_id == book_id).update(
        {CirculationMonth.title: title}, synchronize_session=False
    )


#: Ids per `IN`, well under SQLite's bound on parameters in one statement.
_BATCH: Final = 500

#: A deleted loan as `_tally` reads it: whose copy, issued when, renewed how
#: often, due and back when. Nothing about the borrower is returned, so
#: nothing about one can reach the count.
_COUNTED: Final = (Loan.book_id, Loan.loaned_at, Loan.renewals, Loan.due_at, Loan.returned_at)

type _Deleted = Row[int, datetime, int, datetime | None, datetime | None]


def _unlink_fees(db: Session, which: ColumnElement[bool]) -> None:
    """Clear `loan_id` on every fee naming a loan `which` is about to delete.

    **An explicit statement before the delete, never `ondelete`**, the order
    `patrons.erase` keeps: the fee is money and stays, its amount and days
    with it, and only the link to a row about to go is cut. Without it the
    delete fails on the foreign key.
    """
    doomed = select(Loan.id).where(which)
    db.execute(
        update(Fee)
        .where(Fee.loan_id.in_(doomed))
        .values(loan_id=None)
        .execution_options(synchronize_session=False)
    )


def _delete_counting(db: Session, which: ColumnElement[bool]) -> Sequence[_Deleted]:
    """Delete the loans `which` selects and return what `_tally` needs of each.

    **Counted from the statement that deletes**, through `RETURNING`, so a row
    is counted exactly when it is removed. A second prune racing this one counts
    none of these: on Postgres its DELETE waits on the row locks and finds the
    rows gone, and SQLite runs one writer at a time.
    """
    statement = delete(Loan).where(which).returning(*_COUNTED)
    return db.execute(statement.execution_options(synchronize_session=False)).all()


def _tally(db: Session, gone: Iterable[_Deleted]) -> None:
    """Add deleted loans to their item's months, each sum made by the database (`_ADD_TO_A_MONTH`)."""
    _add_to_months(db, _by_month(gone).items())


#: Adds to one item's month, creating it first if it has none. Portable as
#: written: SQLite and Postgres both read this `ON CONFLICT` form.
#:
#: **The sum is made by the database, in one statement**, so no two writers to
#: one month lose a count. A sum made in Python from a row read earlier loses
#: whichever commits first, and a merge's carry and a prune's tally over one
#: keeper month do race: they delete disjoint loans, so neither waits on the
#: other's row locks. Here the second writer waits on the month's own row lock
#: and adds to what the first committed (Postgres READ COMMITTED; two inserts of
#: a new month resolve through the conflict clause the same way), and SQLite
#: runs one writer. Replacing this with a read and an assignment brings the lost
#: update back: `tests/test_circulation.py::TestAMonthIsAddedToInTheDatabase`.
_ADD_TO_A_MONTH: Final = text(
    "INSERT INTO circulation_months (book_id, year, month, issued, renewed, returned_late)"
    " VALUES (:book_id, :year, :month, :issued, :renewed, :returned_late)"
    " ON CONFLICT (book_id, year, month) DO UPDATE SET"
    " issued = circulation_months.issued + excluded.issued,"
    " renewed = circulation_months.renewed + excluded.renewed,"
    " returned_late = circulation_months.returned_late + excluded.returned_late"
)


def _add_to_months(db: Session, counts: Iterable[tuple[tuple[int, int, int], tuple[int, int, int]]]) -> None:
    """Add loans, renewals and late returns to each (book, year, month), through `_ADD_TO_A_MONTH`."""
    # A text statement does not autoflush: a month or a delete still pending in
    # the session would otherwise land after the statement that adds to it.
    db.flush()
    rows = [
        {
            "book_id": book_id,
            "year": year,
            "month": month,
            "issued": issued,
            "renewed": renewed,
            "returned_late": late,
        }
        for (book_id, year, month), (issued, renewed, late) in counts
    ]
    # One executemany, not a round trip per month. An empty list is skipped:
    # it would run the statement once with no values bound, and fail.
    if rows:
        db.execute(_ADD_TO_A_MONTH, rows)
    # A month the session already holds was changed under it; read it afresh.
    for held in [row for row in db.identity_map.values() if isinstance(row, CirculationMonth)]:
        db.expire(held)


def _by_month(gone: Iterable[_Deleted]) -> dict[tuple[int, int, int], tuple[int, int, int]]:
    """Loans, renewals and late returns per item and month of issue.

    **Late is back after the due date**, the reading the desk's overdue view
    takes; a loan with no due date is never late, and one still out is not yet.
    """
    counts: dict[tuple[int, int, int], tuple[int, int, int]] = {}
    for book_id, issued, renewals, due, back in gone:
        late = int(due is not None and back is not None and back > due)
        key = (book_id, issued.year, issued.month)
        loans, renewed, overdue = counts.get(key, (0, 0, 0))
        counts[key] = (loans + 1, renewed + renewals, overdue + late)
    return counts


def is_open(loan: Loan) -> bool:
    """Whether this book is still out, read off a row already in hand.

    The Python form of `Loans.open()`, and it exists for the callers that have
    the rows rather than the query: the merge holds loans it has just repointed
    and cannot re-query, because the repointing is not flushed.

    **Nothing outside this module spells the column**, which is the rule
    `tests/test_house_rules.py::TestOnlyTheLendingDeskNamesReturnedAt` holds.
    Its blind spot is stated there and it is this shape: an `ast` pass over an
    attribute cannot tell this function's read from a filter somebody wrote by
    hand, so the rule is that the attribute is not named at all outside here.
    """
    return loan.returned_at is None


def is_overdue(loan: Loan, now: datetime) -> bool:
    """Whether this loan is worth chasing, which is not the same as "was late".

    A returned loan is never overdue, however late it came back. The field
    answers "chase this", and a book back on the shelf is not a book to chase.

    Computed rather than stored, because a stored flag would be wrong from the
    moment the deadline passed until something happened to write to the row,
    which for a forgotten loan is exactly never.

    **There are two other forms of this rule and both are reached from here.**
    `notifications.overdue_clauses` is the SQL form, and it is what
    `Loans.overdue` filters with rather than a third copy. The two must agree:
    `tests/test_lending.py` asserts that every loan that query selects is one
    this function calls overdue, and that no loan it rejects is, over the four
    of its five clauses that a set comparison can reach. A loan claimed
    returned is not chased (ticket 844), so it is not overdue here either.
    """
    return (
        is_open(loan) and loan.due_at is not None and loan.due_at < now and loan.claimed_returned_at is None
    )


def days_overdue(loan: Loan, now: datetime) -> int:
    """How many whole days past its deadline, or 0 when there is no deadline.

    **0 rather than None, and `is_overdue` is what disambiguates it.** A loan
    that went overdue two hours ago is 0 days overdue and a loan with no
    `due_at` at all is also 0, which reads as ambiguous until you notice that
    the only caller that renders a number checks `is_overdue` first. A nullable
    field would have pushed that same check into every caller and into the
    generated client's types.

    `build_digest` has always answered 0 for a loan with no `due_at`, and the
    clause this adds cannot move its output: it is handed unreturned overdue
    loans only, so the returned arm is not reachable from there.

    **No clamp, deliberately, and `days_out` has one.** The gate above is what
    makes the subtraction non negative: `is_overdue` is `due_at < now`, so the
    span is positive whenever this line runs at all. A `max(..., 0)` here was
    unreachable code justified by a real trap belonging to the function below,
    and a test named for the clamp passed with the clamp deleted, because what
    it pinned was the gate.
    """
    if not is_overdue(loan, now) or loan.due_at is None:
        return 0
    return (now - loan.due_at).days


def days_out(loan: Loan, now: datetime) -> int:
    """How long the book has been away, in whole days.

    **It stops at the return, rather than running forever.** A loan that came
    back in three days is three days out and stays three days out. Measuring a
    closed loan against `now` would make every row in the history grow a day
    every day, which is what the value would mean if it were ever rendered.

    **No screen renders it on a closed row today.** `LoanRow` hides the line on
    a returned loan and shows the date it came back instead, so this arm is a
    property of the number rather than of anything on screen. Said plainly
    because the first version of this docstring described the loans list
    showing it, which was never true.

    Independent of `due_at`, which is the point of having it beside
    `days_overdue`: most lending here has no deadline at all, so an
    overdue-only answer leaves the common case with nothing to read.

    **The clamp is reachable and `days_overdue`'s was not.** Nothing gates this
    on `loaned_at` being in the past, and `loaned_at` is a stored column: a
    restore, a MARC import or a hand edit can put it in the future, and
    `timedelta.days` would then answer **-1** for a book that has not left yet.
    Pinned by `tests/test_lending.py`, which writes exactly that row.
    """
    # The column rather than `is_open`, which would be the same question asked
    # in a form mypy cannot see through: the narrowing here is what makes the
    # subtraction type check, and a call returning `bool` narrows nothing.
    end = loan.returned_at if loan.returned_at is not None else now
    return max((end - loan.loaned_at).days, 0)


# ── Holds: a patron waiting for a title whose copies are all out ─────────────
#
# Ticket 843. A hold has no copy until one comes in; placing one where a copy
# is in puts that copy aside at once instead. Every read of whether a hold
# still waits goes through `_waiting`, for `_live_pickup`'s reason.

#: The `code` of each refusal `place_hold`, `cancel_hold` and `set_hold_dates` raise.
NOT_HOLDABLE: Final = "not_holdable"
ALREADY_HAS_IT: Final = "already_has_it"
ALREADY_WAITING: Final = "already_waiting"
REQUEST_LIMIT: Final = "request_limit"
NOT_WAITING: Final = "not_waiting"
DATE_PAST: Final = "date_past"
PAUSE_AFTER_END: Final = "pause_after_end"
#: The one refusal a door answers 422 rather than 409 (owner, Q270).
PAUSE_TOO_LONG: Final = "pause_too_long"
NOTHING_IN: Final = "nothing_in"
#: Answered by the door, not raised here: a place another request's write beat
#: at an index or a foreign key, so asking again reads whichever won.
LOST_RACE: Final = "lost_race"


class HoldRefused(ValueError):
    """A hold a door may not place or close: `code` says which rule, `message` says it to the desk."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def holdable_copies(db: Session, instance_id: int) -> list[Book]:
    """The copies of this title a pickup may bind, in id order, out or in.

    **Held by the library** (`shelf.held_copies_of`: public, owned, not in the
    bin, outside a restricted shelf), **lent rather than asked for**, **not on
    an approval or a reserved shelf**, and **not marked never lent**. A title
    with none is not holdable: no queue forms for a copy nobody can lend, and
    a title with only private copies never names one in a hold.
    """
    return _holdable_copies_of(db, [instance_id])


def _holdable_copies_of(db: Session, instance_ids: Collection[int]) -> list[Book]:
    """`holdable_copies` over several titles at once, in id order.

    Three statements for any number of copies, and one per distinct collection
    `_bindable` reads. **`Loading.PHYSICAL` is what keeps it three**: without
    it `is_requested_not_lent` reads each audiobook's references by itself.
    """
    ids = [copy.id for copy in held_copies_of(db, instance_ids)]
    if not ids:
        return []
    copies = Shelf.seen_by_the_public(db).where(Book.id.in_(ids)).all(Book.id.asc(), load=Loading.PHYSICAL)
    return [book for book in copies if _bindable(book)]


def _bindable(book: Book) -> bool:
    """Whether a held copy is one a pickup may put aside without an admin or an acknowledgement."""
    asks_first = needs_approval(book) or is_reserved(book) or book.lending == LendingWillingness.NEVER
    return not (asks_first or is_requested_not_lent(book))


def _waiting(now: datetime, hold: type[Hold] | AliasedClass[Hold] = Hold) -> ColumnElement[bool]:
    """Whether a hold holds its place at `now`: waiting, and not past its `not_wanted_after`.

    **Expiry is read, not scheduled** (owner, Q204), as a pickup's lapse is:
    a waiting row past its date reads expired here before `store_expiries`
    writes it, so a ticker that stopped could never keep a patron in a queue
    they left. The date is the patron's last day, so it expires the day after.
    """
    current = hold.not_wanted_after.is_(None) | (hold.not_wanted_after >= now.date())
    return (hold.state == HoldState.WAITING) & current


def store_expiries(db: Session, instance_ids: Collection[int], now: datetime) -> None:
    """Store `expired` on every waiting hold on these titles that is past its date.

    The first write touching a queue stores it, so the row stops holding
    `uq_holds_one_waiting_per_patron_title` and the patron may join again.
    Closed by nobody, at `now`. Synchronised by `fetch`, so a row the session
    holds reads `expired` too.
    """
    if not instance_ids:
        return
    expired = cast(
        CursorResult[Any],
        db.execute(
            update(Hold)
            .where(
                Hold.instance_id.in_(frozenset(instance_ids)),
                Hold.state == HoldState.WAITING,
                Hold.not_wanted_after < now.date(),
            )
            .values(state=HoldState.EXPIRED, closed_at=now)
            .execution_options(synchronize_session="fetch")
        ),
    )
    _count_holds(db, tallies.Measure.HOLD_EXPIRED, now, expired.rowcount)


def _count_holds(db: Session, measure: tallies.Measure, now: datetime, closed: int) -> None:
    """Count `closed` holds under `measure`, where there were any.

    With no copy: a hold binds only public copies off the restricted shelves
    (`holdable_copies`), so it counts on the open shelves.
    """
    if closed > 0:
        tallies.count(db, measure, now, by=closed)


def count_limit_hit(db: Session, door: HoldSource, now: datetime) -> None:
    """Count a request refused at the patron's limit of open requests, by its door. Does not commit.

    **The caller has rolled back first**, `count_refusal`'s reason: a refusal
    writes nothing else, and the count must outlive the 409 the route raises.
    No copy and no patron: a whole library count by door (design REQ8).
    """
    tallies.count(db, tallies.Measure.REQUEST_LIMIT_HIT, now, tallies.Dims(detail=door.value))


@dataclass(frozen=True, slots=True)
class RequestLimit:
    """How many requests one patron may hold open, `figure` None for no limit.

    **Built by `circulation.request_limit` alone**, the one reader of the
    patron's terms (ticket 841, phase 5). A type rather than an int so that
    `Placing` and `at_the_request_limit` cannot be handed a figure from
    anywhere else, a forgotten None included: lending cannot read the terms
    itself, since circulation imports lending. A door building one by hand
    has chosen to; nothing here catches it.
    """

    figure: int | None


@dataclass(frozen=True, slots=True)
class Placing:
    """Who a hold is placed for, by which door, and under what limit.

    `limit` is `circulation.request_limit`'s, required, so every door places
    under the patron's figure whatever it counted first; `override_by` the
    admin who may place it past that limit, whose id is stored as the trace
    (owner, Q145 of ticket 825).
    """

    patron_id: int
    source: HoldSource
    pickup_source: PickupSource
    placed_by_user_id: int | None
    limit: RequestLimit
    not_wanted_after: date | None = None
    override_by: int | None = None


def place_hold(db: Session, instance_id: int, placing: Placing, now: datetime) -> Hold | Pickup:
    """Put this patron in the title's queue, or put a copy aside for them where one is in. Flushed.

    **A copy in is put aside at once**, the lowest id first after
    `home_first`, as a `requested` pickup: a queue for a title on the shelf is one nobody stands in.
    Otherwise a waiting `Hold`. Raises `HoldRefused` for a title with no
    copy a pickup may bind, a patron who has the title out or put aside, one
    already waiting, and one at their limit with no admin overriding it.

    **The patron's row is locked first, then the copies are held**
    (`database.hold_book_ceilings`), the order a lend takes them in
    (`routers/loans._refuse_to_lend`): taken the other way, a lend to this
    patron of a copy of this title deadlocks against the place on Postgres.
    The copies are held so a loan and a pickup filed at once see each other.
    A lapsed pickup and an expired hold are stored before anything is read.
    """
    _lock_the_patron(db, placing.patron_id)
    holdable = holdable_copies(db, instance_id)
    copies = [copy.id for copy in holdable]
    # A copy a merge deleted while this waited for the hold reads as no copy.
    if not copies or not hold_book_ceilings(db, *copies):
        raise HoldRefused(NOT_HOLDABLE, "No copy of this title can be lent, so it takes no queue.")
    store_lapses(db, copies, now)
    store_expiries(db, [instance_id], now)
    _refuse_a_second_place(db, instance_id, copies, placing.patron_id, now)
    over_limit_by = _past_the_limit(db, placing, now)
    out = unavailable_on(db, copies, now)
    free = [copy.id for copy in home_first(holdable) if copy.id not in out]
    row: Hold | Pickup
    if free:
        row = Pickup(
            book_id=free[0],
            loaned_to_patron_id=placing.patron_id,
            source=placing.pickup_source,
            requested_at=now,
            over_limit_by_user_id=over_limit_by,
        )
    else:
        row = Hold(
            instance_id=instance_id,
            patron_id=placing.patron_id,
            source=placing.source,
            placed_at=now,
            placed_by_user_id=placing.placed_by_user_id,
            over_limit_by_user_id=over_limit_by,
            not_wanted_after=placing.not_wanted_after,
        )
    db.add(row)
    db.flush()
    _log_placed(db, row, instance_id)
    _count_placed(db, row, now)
    return row


def _count_placed(db: Session, row: Hold | Pickup, now: datetime) -> None:
    """Count a place: a copy put aside under its door, or a hold joining the queue under its own."""
    if isinstance(row, Pickup):
        _filed(db, row, now)
        return
    tallies.count(db, tallies.Measure.HOLD_PLACED, now, tallies.Dims(detail=str(row.source)))


def _log_placed(db: Session, row: Hold | Pickup, instance_id: int) -> None:
    """Log a place: a hold queued, or a copy in put aside for the patron at once."""
    if isinstance(row, Pickup):
        log_on_commit(
            db, logger, "Put a copy aside", "pickup.requested", pickup_id=row.id, book_id=row.book_id
        )
    else:
        log_on_commit(db, logger, "Placed a hold", "hold.placed", hold_id=row.id, instance_id=instance_id)


def _refuse_a_second_place(
    db: Session, instance_id: int, copies: list[int], patron_id: int, now: datetime
) -> None:
    """`HoldRefused` where the patron has a copy of the title out or put aside, or already waits for it.

    Out or put aside over the copies a hold could bind; a loan of a copy
    outside them, a private one, is not this queue's to know. The waiting
    refusal is friendlier than `uq_holds_one_waiting_per_patron_title` and
    never instead of it: the index holds the rule when two places race.
    """
    lent = any(loan.loaned_to_patron_id == patron_id for loan in Loans.open_on(db, copies).values())
    pickups = live_pickups_on(db, copies, now).values()
    held = any(holds_for(pickup, None, patron_id, None) for pickup in pickups)
    if lent or held:
        raise HoldRefused(ALREADY_HAS_IT, "This patron has a copy of this title out or put aside.")
    waits = select(Hold.id).where(Hold.instance_id == instance_id, Hold.patron_id == patron_id, _waiting(now))
    if db.scalar(waits) is not None:
        raise HoldRefused(ALREADY_WAITING, "This patron is already in this title's queue.")


def _past_the_limit(db: Session, placing: Placing, now: datetime) -> int | None:
    """The admin overriding the patron's limit where this place passes it; `HoldRefused` without one.

    **Waiting holds and live pickups both count** (design, section 3): each
    is a copy the patron has asked for and not taken. Counted under
    `_lock_the_patron`, so two places racing count one after the other.
    """
    if not at_the_request_limit(db, placing.patron_id, placing.limit, now):
        return None
    if placing.override_by is None:
        raise HoldRefused(REQUEST_LIMIT, "This patron has as many requests open as their loan terms allow.")
    return placing.override_by


def _lock_the_patron(db: Session, patron_id: int) -> None:
    """Lock the patron's row until this transaction ends, as `routers/loans._held_open` does for a loan.

    An UPDATE writing a column its own value: the row lock on Postgres, the
    write lock on SQLite. Taken whether or not a limit applies, so the lock
    order never depends on the patron's terms.
    """
    db.execute(
        update(Patron)
        .where(Patron.id == patron_id)
        .values(enrolled_at=Patron.enrolled_at)
        .execution_options(synchronize_session=False)
    )


def at_the_request_limit(db: Session, patron_id: int, limit: RequestLimit, now: datetime) -> bool:
    """Whether this patron already holds `limit` requests or more (`open_requests_of`); never with no figure.

    **The one comparison every request door makes** (ticket 841, phase 5):
    `circulation.may_file` for the patron's own, `place_hold` for every
    place, and `routers/loans` for an approval. Counted under the patron's
    row lock the caller took, so two requests racing count each other.
    """
    return limit.figure is not None and open_requests_of(db, patron_id, now) >= limit.figure


def open_requests_of(db: Session, patron_id: int, now: datetime) -> int:
    """How many requests one patron has open: waiting holds and live pickups, over the whole library.

    **No viewer, and a count**, for `open_loans_held_by`'s reason: a limit on
    the patron, never a read of which titles.
    """
    waiting = select(func.count(Hold.id)).where(Hold.patron_id == patron_id, _waiting(now))
    held = select(func.count(Pickup.id)).where(Pickup.loaned_to_patron_id == patron_id, _live_pickup(now))
    return (db.scalar(waiting) or 0) + (db.scalar(held) or 0)


def cancel_hold(db: Session, hold: Hold, now: datetime, by_user_id: int | None) -> None:
    """Close a waiting hold as cancelled; `HoldRefused` where it no longer waits. Flushed.

    A hold past its date is refused as one that no longer waits rather than
    cancelled after it ended (`_change_while_waiting`). `by_user_id` is null
    where the patron cancelled their own.
    """
    _change_while_waiting(
        db, hold, now, state=HoldState.CANCELLED, closed_at=now, closed_by_user_id=by_user_id
    )
    _count_holds(db, tallies.Measure.HOLD_CANCELLED, now, 1)
    log_on_commit(
        db, logger, "Cancelled a hold", "hold.cancelled", hold_id=hold.id, by_staff=by_user_id is not None
    )


def set_hold_dates(
    db: Session, hold: Hold, now: datetime, *, suspended_until: date | None, not_wanted_after: date | None
) -> None:
    """Set the two dates on a waiting hold, each null for none; its place is kept. Flushed.

    The patron's own, and an admin's at the desk (design, section 4).
    **Suspending keeps the place** (owner, Q202): position is read off
    `placed_at`, which this never writes, and `_takeable` skips the hold until
    its `suspended_until` day. `HoldRefused` with `DATE_PAST` for a
    `not_wanted_after` before today, which would end the hold at once:
    leaving is `cancel_hold`'s. A past `suspended_until` suspends nothing,
    so it is let through. `PAUSE_AFTER_END` for a pause running past the not
    wanted after day: capture would pass the hold over until it expired, so
    it could never be filled. `PAUSE_TOO_LONG` for a pause ending more than
    `hold_pause_max_days` after today (owner, Q270): a paused hold keeps
    first place, so an uncapped pause parks the queue behind it.
    `NOT_WAITING` where the hold no longer waits.
    """
    _refuse_long_pause(now.date(), suspended_until, hold_pause_max_days(db))
    _refuse_dates(now.date(), suspended_until, not_wanted_after)
    _change_while_waiting(db, hold, now, suspended_until=suspended_until, not_wanted_after=not_wanted_after)


def hold_pause_max_days(db: Session) -> int:
    """How many days after today a hold's pause may end, an admin's setting (owner, Q270)."""
    return settings_store.get_int(
        db, SettingKey.HOLD_PAUSE_MAX_DAYS, minimum=MIN_HOLD_PAUSE_DAYS, maximum=MAX_HOLD_PAUSE_DAYS
    )


def _refuse_long_pause(today: date, suspended_until: date | None, max_days: int) -> None:
    """Raise `HoldRefused` `PAUSE_TOO_LONG` for a pause ending more than `max_days` after today."""
    # The cap's own day passes: the setting says how long a pause may run.
    if suspended_until is not None and suspended_until > today + timedelta(days=max_days):
        raise HoldRefused(PAUSE_TOO_LONG, f"A hold cannot be paused for more than {max_days} days.")


def _refuse_dates(today: date, suspended_until: date | None, not_wanted_after: date | None) -> None:
    """Raise `HoldRefused` for a pair of dates that would end the hold or leave it never filled."""
    if not_wanted_after is None:
        return
    if not_wanted_after < today:
        raise HoldRefused(DATE_PAST, "A not wanted after date cannot be in the past.")
    # Equal days pass: a pause resumes on its day, the day still wanted.
    if suspended_until is not None and suspended_until > not_wanted_after:
        raise HoldRefused(PAUSE_AFTER_END, "A pause cannot run past the not wanted after date.")


def _change_while_waiting(db: Session, hold: Hold, now: datetime, **values: Any) -> None:
    """Write `values` on a hold that still waits, or raise `HoldRefused` with `NOT_WAITING`.

    Its expiry is stored first, so a hold past its date is refused as one
    that no longer waits. **One UPDATE that still requires waiting**, never a
    read then a write: on Postgres a cancel, or a capture filling the hold,
    that commits while this waits on the row is re-read by the WHERE, so this
    matches nothing and refuses rather than overwriting `filled` or who
    closed it.
    """
    store_expiries(db, [hold.instance_id], now)
    changed = cast(
        CursorResult[Any],
        db.execute(
            update(Hold)
            .where(Hold.id == hold.id, _waiting(now))
            .values(**values)
            .execution_options(synchronize_session=False)
        ),
    )
    if changed.rowcount != 1:
        raise HoldRefused(NOT_WAITING, "This hold no longer waits.")
    db.refresh(hold)


def lent_to_a_waiting_patron(
    db: Session, book: Book, patron_id: int | None, now: datetime, by_user_id: int
) -> None:
    """Close as filled the borrower's waiting hold on this copy's title, where a hold could bind the copy.

    For `routers/loans._lend`, the one construction of a loan. A patron in a
    queue who borrows the title meanwhile, at the desk or from a new copy,
    has it: left waiting, the next copy back would be put aside for them and
    `wanted` would refuse their own renewal. Closed by the lender, with no
    pickup named. **Only a copy a hold could bind**, `_refuse_a_second_place`'s
    rule: a loan of a private copy is not this queue's to know.
    """
    if patron_id is None or not _serves_the_queue(db, book):
        return
    theirs = (Hold.instance_id == book.instance_id, Hold.patron_id == patron_id, _waiting(now))
    # The rows the UPDATE moved, not a SELECT before it: a hold another
    # writer filled in between would count twice on Postgres.
    placed = db.scalars(
        update(Hold)
        .where(*theirs)
        .values(state=HoldState.FILLED, closed_at=now, closed_by_user_id=by_user_id)
        .returning(Hold.placed_at)
        .execution_options(synchronize_session="fetch")
    ).all()
    for placed_at in placed:
        _count_filled(db, placed_at, now)


def _count_filled(db: Session, placed_at: datetime, now: datetime) -> None:
    """Count a hold filled, and the whole days it waited from `placed_at`."""
    tallies.count(db, tallies.Measure.HOLD_FILLED, now)
    tallies.count(db, tallies.Measure.WAIT_DAYS, now, by=_days(placed_at, now))


def _days(start: datetime, end: datetime) -> int:
    """The whole days from `start` to `end`, none where a clock ran back; a fill and its return share it."""
    return max(0, (end - start).days)


def _takeable(now: datetime, library_today: date) -> ColumnElement[bool]:
    """Whether capture may take a hold at `now`: waiting, not suspended, its patron's card valid, unblocked.

    **The skip rule** (owner, Q203): a hold whose patron's card has expired is
    passed over and keeps its place, since the desk would refuse the
    collection and the copy would lapse on the counter while the next in line
    waits. **A patron a stored block holds is passed over the same way**
    (Q408), on the same date, and keeps their place until it ends. A fee
    block or the overdue count is no skip: the patron may pay, or bring a
    book back, at collection. A withdrawn card is no state of a patron, since
    `patrons.change_card` gives them a new number as it withdraws the old.
    **A suspended hold is skipped until its `suspended_until` day** (Q202),
    on which it is taken again, its place kept throughout, on the UTC date as
    `_waiting` reads one. **The card's expiry is read on `library_today`**,
    the library's date that a request refuses an expired card on
    (`circulation.library_today`): read on the UTC date, a return east of UTC
    between the two midnights would put a copy aside for a card the library
    already counts as expired.
    """
    resumed = Hold.suspended_until.is_(None) | (Hold.suspended_until <= now.date())
    expired = (
        select(Patron.id)
        .where(Patron.id == Hold.patron_id, Patron.expires_on < library_today)
        .correlate(Hold)
        .exists()
    )
    blocked = (
        select(PatronBlock.id)
        .where(PatronBlock.patron_id == Hold.patron_id, _blocks_holding(library_today))
        .correlate(Hold)
        .exists()
    )
    return _waiting(now) & resumed & ~expired & ~blocked


def _blocks_holding(library_today: date) -> ColumnElement[bool]:
    """The stored blocks holding on `library_today`: not lifted, and through their last day.

    The SQL form of `circulation.block_holds`, which says why; here because
    circulation imports this module. Change the two together, or the queue
    sets a copy aside for a patron the desk then refuses, or passes over one
    it would lend to.
    """
    return PatronBlock.lifted_at.is_(None) & (
        PatronBlock.ends_on.is_(None) | (PatronBlock.ends_on >= library_today)
    )


def _next_in_line(instance_ids: Collection[int], now: datetime, library_today: date) -> Select[Hold]:
    """The holds capture may take on these titles, first in line first, by `positions`' order."""
    titles = Hold.instance_id.in_(frozenset(instance_ids))
    takeable = select(Hold).where(titles, _takeable(now, library_today))
    return takeable.order_by(Hold.placed_at, Hold.id)


def _somebody_waits(db: Session, instance_id: int, now: datetime, library_today: date) -> bool:
    """Whether capture would take a hold on this title at `now`: one statement."""
    return db.scalar(select(_next_in_line([instance_id], now, library_today).exists())) or False


def _serves_the_queue(db: Session, book: Book) -> bool:
    """Whether this copy is one a hold on its title may bind (`holdable_copies`)."""
    return book.id in {copy.id for copy in holdable_copies(db, book.instance_id)}


def wanted(db: Session, book: Book, now: datetime, *, library_today: date) -> bool:
    """Whether a patron waits for this copy: capture would take a hold were it to come in now.

    **What a renewal is refused on** (design, section 3): a hold capture
    skips, suspended, on an expired card or a blocked patron's, does not stop the borrower
    renewing, and nor does a hold on a title this copy could not serve, a
    private or an approval copy of it. Reads no viewer: the caller holds the
    copy through its own door, and the answer names nobody.
    `library_today` is `_takeable`'s, required so no door reads the UTC date.
    """
    if not _somebody_waits(db, book.instance_id, now, library_today):
        return False
    return _serves_the_queue(db, book)


def capture(db: Session, book: Book, now: datetime, *, library_today: date) -> Pickup | None:
    """Put a copy that came in aside for the first in its title's queue; the pickup filed, else None. Flushed.

    **Where a copy coming in meets the queue** (design, section 2): a return,
    the desk's or the loans page's, a lost copy found, and a Fill. The first
    hold `_next_in_line` names is filled and a `requested` pickup of source
    `hold` names that patron on this copy (owner, Q200: always requested, so
    the desk marks it ready with the book in hand).

    **Nothing for a copy a pickup may not bind**: a private, restricted,
    trashed, approval, reserved or never lent copy, or a file, comes back to
    its shelf whoever waits (`holdable_copies`), so a queue never learns of a
    copy its patrons could not see. Nor for a copy out, lent or put aside, nor
    for a reading room copy while a copy that may go home is in
    (`_offered_as_it_comes_in`): the hold stays waiting for the desk's Fill.

    **Under `database.hold_book_ceilings` on the copy**, as `file_pickup`
    is, so a loan and a capture of one copy cannot both pass. **Each hold is
    claimed by a compare and set** (`_claim`): two copies coming back at once
    each read the same first in line, one claims it and the other matches no
    row and takes the next, so neither patron is given two copies.
    `library_today` is `_takeable`'s, required so no door reads the UTC date.
    """
    # The caller's close is an ORM write and the session does not autoflush:
    # unflushed, the loan just returned still reads open and nothing is captured.
    db.flush()
    if not _comes_in_for_the_queue(db, book, now, library_today):
        return None
    store_expiries(db, [book.instance_id], now)
    for hold in db.scalars(_next_in_line([book.instance_id], now, library_today)).all():
        if _claim(db, hold, now):
            return _put_aside_for(db, hold, book.id, now)
    return None


def _comes_in_for_the_queue(db: Session, book: Book, now: datetime, library_today: date) -> bool:
    """Whether capture may put this copy aside: held, somebody waits, it may be bound, and it is in.

    **The copy is held before the queue is read**, even where nobody waits,
    at one row lock per return. `place_hold` holds every copy of the title
    before it reads whether one is out, so on Postgres a place racing this
    return either waits for it and reads the copy in, filing a pickup, or
    commits first and is read here as waiting. Read before the hold, the
    queue could be empty to this return and the copy out to the place, and
    the hold would wait with the copy on the shelf. A copy a merge deleted
    while this waited for the hold reads as no copy.
    """
    if not hold_book_ceilings(db, book.id):
        return False
    if not _somebody_waits(db, book.instance_id, now, library_today):
        return False
    if not _serves_the_queue(db, book):
        return False
    store_lapses(db, [book.id], now)
    return _offered_as_it_comes_in(db, book, now)


def _offered_as_it_comes_in(db: Session, book: Book, now: datetime) -> bool:
    """Whether this copy is in and is one `home_first` would offer its title's queue.

    **A reading room copy only where no other copy is in** (ticket 848), the
    rule placing, Fill and a request keep. A copy that may go home can stand
    in with its title's hold still waiting, having come in by no return (a
    copy catalogued, restored or refiled, which `fillable_holds` lists).
    Without this, a reading room copy returned then would be put aside for
    the first in line, to be read in the room, while the copy that may go
    home stood on the shelf. Only a reading room copy pays the extra read.
    """
    if book.id in unavailable_on(db, [book.id], now):
        return False
    if not is_reading_room(book):
        return True
    return is_reading_room(_copies_in(db, [book.instance_id], now).get(book.instance_id, book))


def _claim(db: Session, hold: Hold, now: datetime) -> bool:
    """Close this hold as filled if it still waits; whether this request was the one that did.

    **One UPDATE that still requires waiting**, `cancel_hold`'s reason: a
    capture of another copy, or a cancel, that committed while this waited on
    the row is re-read by the WHERE, so this matches nothing and the caller
    tries the next hold rather than filling one twice.
    """
    claimed = cast(
        CursorResult[Any],
        db.execute(
            update(Hold)
            .where(Hold.id == hold.id, _waiting(now))
            .values(state=HoldState.FILLED, closed_at=now)
            .execution_options(synchronize_session=False)
        ),
    )
    return claimed.rowcount == 1


def _put_aside_for(db: Session, hold: Hold, book_id: int, now: datetime) -> Pickup:
    """File the claimed hold's pickup on this copy and name it on the hold. Flushed."""
    pickup = Pickup(
        book_id=book_id, loaned_to_patron_id=hold.patron_id, source=PickupSource.HOLD, requested_at=now
    )
    _taken_from_the_counter(db, book_id, now)
    db.add(pickup)
    db.flush()
    db.execute(
        update(Hold)
        .where(Hold.id == hold.id)
        .values(pickup_id=pickup.id)
        .execution_options(synchronize_session=False)
    )
    db.refresh(hold)
    _filed(db, pickup, now)
    _count_filled(db, hold.placed_at, now)
    log_on_commit(
        db, logger, "Filled a hold", "hold.filled", hold_id=hold.id, pickup_id=pickup.id, book_id=book_id
    )
    return pickup


@dataclass(frozen=True, slots=True)
class Fillable:
    """A hold a Fill would take, and the copy that is in for it."""

    hold: Hold
    copy: Book


def fillable_holds(db: Session, now: datetime, *, library_today: date) -> list[Fillable]:
    """The first in line capture may take on every title with a copy in, first placed first.

    **Every way a copy comes in but a return** (design, section 2): a new copy
    catalogued, a restore from the bin, an ownership, privacy or shelf edit.
    None of them is a write site; this is read at every load, so it cannot
    miss one. The copy is the lowest id in after `home_first`, the order
    `place_hold` binds.
    **No viewer**: the copies are `holdable_copies`, which only the public
    may see, and the desk that reads this serves every patron.
    **At most `INBOX_MAX` titles**, as an inbox list: only the holds on those
    are loaded, so a poll never reads every queue in the library.
    """
    free = _fillable_titles(db, now, library_today)
    if not free:
        return []
    first: dict[int, Hold] = {}
    for hold in db.scalars(_next_in_line(free, now, library_today)):
        first.setdefault(hold.instance_id, hold)
    return [Fillable(hold, free[hold.instance_id]) for hold in first.values()]


def count_fillable(db: Session, now: datetime, *, library_today: date) -> int:
    """How many titles `fillable_holds` lists, at most `INBOX_MAX`, loading no hold: the To fill count."""
    return len(_fillable_titles(db, now, library_today))


def count_waiting(db: Session, now: datetime) -> int:
    """How many holds hold their place at `now`, on any title: the weekly report's figure (ticket 908).

    A count of patrons' places, naming no title and no patron, so it reads no
    shelf: a hold is on an instance a patron could find in the catalogue.
    """
    return db.scalar(select(func.count(Hold.id)).where(_waiting(now))) or 0


def _fillable_titles(db: Session, now: datetime, library_today: date) -> dict[int, Book]:
    """The copy in of each title a hold capture may take waits for, the first `INBOX_MAX` of them.

    Titles by their first hold's place, so the cap keeps the longest waiting.
    One id per title is read for them; the copies of every waiting title are
    read once, as `_copies_in` reads them.
    """
    titles = list(db.scalars(_titles_waited_for(now, library_today)))
    free = _copies_in(db, titles, now)
    picked = [title for title in titles if title in free][:INBOX_MAX]
    return {title: free[title] for title in picked}


def _titles_waited_for(now: datetime, library_today: date) -> Select[int]:
    """Each title capture may take a hold on, once, by its first takeable hold's place: ids only."""
    takeable = select(Hold.instance_id).where(_takeable(now, library_today)).group_by(Hold.instance_id)
    return takeable.order_by(func.min(Hold.placed_at), func.min(Hold.id))


def _copies_in(db: Session, instance_ids: Collection[int], now: datetime) -> dict[int, Book]:
    """The lowest id copy in of each of these titles a pickup may bind, `home_first`, by instance id."""
    copies = _holdable_copies_of(db, instance_ids)
    out = unavailable_on(db, [copy.id for copy in copies], now)
    free: dict[int, Book] = {}
    for copy in home_first(copies):
        if copy.id not in out:
            free.setdefault(copy.instance_id, copy)
    return free


def fill(db: Session, hold: Hold, now: datetime, *, library_today: date) -> Pickup:
    """Capture the lowest copy in of this hold's title for its queue, `home_first`: the desk's Fill. Flushed.

    `HoldRefused` `not_waiting` where the hold no longer waits, so a second
    Fill of one hold files nothing, and `nothing_in` where no copy is in that
    capture would take. **The queue's first in line is filled**, which is
    this hold where `fillable_holds` listed it and the queue has not moved
    since: a Fill never jumps a patron ahead of another.

    **Writes nothing before `capture` holds the copy**: the hold is read
    waiting by `_waiting`, not stored first by `store_expiries`. A return
    holds the copy and then stores the title's expiries, so a Fill storing
    them first and holding the copy second takes the two locks the other way
    round, and Postgres aborts one as a deadlock.
    """
    if db.scalar(select(Hold.id).where(Hold.id == hold.id, _waiting(now))) is None:
        raise HoldRefused(NOT_WAITING, "This hold no longer waits.")
    copy = _copies_in(db, [hold.instance_id], now).get(hold.instance_id)
    pickup = None if copy is None else capture(db, copy, now, library_today=library_today)
    if pickup is None:
        raise HoldRefused(NOTHING_IN, "No copy of this title is in for its queue.")
    return pickup


@dataclass(frozen=True, slots=True)
class Queue:
    """One title somebody waits for now: its waiting holds, and the copies a hold could bind."""

    instance_id: int
    #: The title of its lowest holdable copy, which is public (`holdable_copies`).
    title: str
    waiting: int
    copies: int


def queues(db: Session, now: datetime) -> list[Queue]:
    """Every title with a waiting hold now, the longest queue first, then by id.

    Four statements for any number of copies, and one per distinct collection
    they sit on (`_holdable_copies_of`). **No viewer and no patron**: a count per title, for the statistics. A
    title no hold could bind any more (its copies trashed or made private
    meanwhile) is left out, so a title is named only by a public copy. A
    hold past its date is left out before anything stores it (`_waiting`).
    """
    waiting = dict(
        db.execute(
            select(Hold.instance_id, func.count(Hold.id)).where(_waiting(now)).group_by(Hold.instance_id)
        )
        .tuples()
        .all()
    )
    copies: dict[int, list[Book]] = {}
    for copy in _holdable_copies_of(db, list(waiting)):
        copies.setdefault(copy.instance_id, []).append(copy)
    found = [
        Queue(instance_id, held[0].title, waiting[instance_id], len(held))
        for instance_id, held in copies.items()
    ]
    return sorted(found, key=lambda row: (-row.waiting, row.instance_id))


def queue(db: Session, instance_id: int, now: datetime) -> list[Hold]:
    """The holds waiting for this title, first in line first: its position is its index plus one.

    A suspended hold is listed in its place (owner, Q202). **No viewer**:
    the caller resolved the title from a copy through the Shelf.
    """
    rows = db.scalars(
        select(Hold).where(Hold.instance_id == instance_id, _waiting(now)).order_by(Hold.placed_at, Hold.id)
    )
    return list(rows)


def positions(db: Session, hold_ids: Collection[int], now: datetime) -> dict[int, int]:
    """Each waiting hold's place in its title's queue, by hold id; a closed one is absent.

    One plus the waiting holds on the same title placed earlier, by
    `placed_at` then `id`, so two placed in one instant keep the order they
    were filed in. One statement, none for an empty set.
    """
    ids = frozenset(hold_ids)
    if not ids:
        return {}
    earlier = aliased(Hold, name="earlier")
    ahead = (
        select(func.count(earlier.id))
        .where(
            earlier.instance_id == Hold.instance_id,
            _waiting(now, earlier),
            (earlier.placed_at < Hold.placed_at)
            | ((earlier.placed_at == Hold.placed_at) & (earlier.id < Hold.id)),
        )
        .correlate(Hold)
        .scalar_subquery()
    )
    rows = db.execute(select(Hold.id, ahead + 1).where(Hold.id.in_(ids), _waiting(now)))
    return dict(rows.all())


def awaited_by(db: Session, patron_id: int, now: datetime) -> list[tuple[Hold, Book]]:
    """This patron's waiting holds, first placed first, each with the lowest id copy of its title to name it.

    **For the patron's own Waiting list** (ticket 843, phase 5): the copies
    come off `Shelf.held_for_patron`, so the title shows whatever became of
    them since, and the holds are read for this patron alone, so no other
    patron's place is in it. Two statements, none past the first for nobody.
    """
    holds = db.scalars(
        select(Hold).where(Hold.patron_id == patron_id, _waiting(now)).order_by(Hold.placed_at, Hold.id)
    ).all()
    if not holds:
        return []
    titles = {hold.instance_id for hold in holds}
    named: dict[int, Book] = {}
    for copy in Shelf.held_for_patron(db, patron_id).where(Book.instance_id.in_(titles)).all(Book.id.asc()):
        named.setdefault(copy.instance_id, copy)
    # A title with no copy left was swept with its holds, so every hold is named.
    return [(hold, named[hold.instance_id]) for hold in holds if hold.instance_id in named]


def waits_for(db: Session, patron_id: int, instance_id: int, now: datetime) -> bool:
    """Whether this patron holds a place in this title's queue at `now`: one statement."""
    waits = select(Hold.id).where(Hold.patron_id == patron_id, Hold.instance_id == instance_id, _waiting(now))
    return db.scalar(select(waits.exists())) or False


def withdraw_hold(db: Session, patron_id: int, instance_id: int, now: datetime) -> int:
    """Cancel this patron's own waiting hold on this title, closed by nobody; how many closed: 0 or 1.

    **The patron's withdraw** (`circulation.withdraw_request`), which names a
    title rather than a hold, as the ask that placed it did. One UPDATE that
    still requires waiting, `cancel_hold`'s reason.
    """
    closed = cast(
        CursorResult[Any],
        db.execute(
            update(Hold)
            .where(Hold.patron_id == patron_id, Hold.instance_id == instance_id, _waiting(now))
            .values(state=HoldState.CANCELLED, closed_at=now, closed_by_user_id=None)
            .execution_options(synchronize_session=False)
        ),
    )
    _count_holds(db, tallies.Measure.HOLD_CANCELLED, now, closed.rowcount)
    log_on_commit(
        db, logger, "Withdrew a hold", "hold.withdrawn", instance_id=instance_id, closed=closed.rowcount
    )
    return closed.rowcount


def repoint_holds(db: Session, from_instance_ids: Collection[int], to_instance_id: int) -> None:
    """Move every hold on these titles to `to_instance_id`, keeping one waiting place per patron.

    **The carry of a merge, and of a relink emptying a title**
    (`folding._repoint_holds`): two rows were one edition, or the title waited
    for went away under its last copy, so whoever waited for either waits for
    the survivor. Where one
    patron then waits twice, the earlier placed stays and the later goes,
    deleted before the move so `uq_holds_one_waiting_per_patron_title` never
    sees both. Every stored waiting row counts, a lapsed one too: it still
    holds the index. Ids in, nothing out.
    """
    if not from_instance_ids:
        return
    titles = [to_instance_id, *from_instance_ids]
    rows = db.execute(
        select(Hold.id, Hold.patron_id)
        .where(Hold.instance_id.in_(titles), Hold.state == HoldState.WAITING)
        .order_by(Hold.placed_at, Hold.id)
    )
    seen: set[int] = set()
    later: list[int] = []
    for hold_id, patron_id in rows:
        if patron_id in seen:
            later.append(hold_id)
        seen.add(patron_id)
    if later:
        db.execute(delete(Hold).where(Hold.id.in_(later)).execution_options(synchronize_session=False))
    db.execute(
        update(Hold)
        .where(Hold.instance_id.in_(frozenset(from_instance_ids)))
        .values(instance_id=to_instance_id)
        .execution_options(synchronize_session=False)
    )


def prune_closed_holds_before(db: Session, cutoff: datetime) -> int:
    """Delete every closed hold that closed before `cutoff`, and say how many. Does not commit.

    **By the loan retention** (design, section 7): a closed hold is a reading
    interest with a name on it. **A waiting row past its date counts as closed
    the day after it**, the day `_waiting` stops reading it, though nothing
    may ever store `expired` on a title nobody writes to again. A waiting
    hold still in its place is never pruned, whatever its age.
    """
    lapsed = (Hold.state == HoldState.WAITING) & (Hold.not_wanted_after < cutoff.date() - timedelta(days=1))
    gone = cast(
        CursorResult[Any],
        db.execute(
            delete(Hold)
            .where(((Hold.state != HoldState.WAITING) & (Hold.closed_at < cutoff)) | lapsed)
            .execution_options(synchronize_session=False)
        ),
    )
    return gone.rowcount
