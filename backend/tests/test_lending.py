"""Tests for backend/lending.py, the loan clock.

Three functions and one property between them: the Python rule and the SQL
rule for "overdue" must agree, because they are read on the same screen. The
badge on a loans row comes from `lending.is_overdue` and the rows on the
overdue page come from `notifications.overdue_clauses`, so a disagreement is
a page listing a loan whose own badge says it is fine.
"""

import ast
from datetime import UTC, datetime, timedelta
from typing import TypeGuard
from zoneinfo import ZoneInfo

import pytest

import lending
import notifications
import settings_store
from database import Base
from enums import (
    BookFormat,
    LoanDoor,
    LoanRequestStatus,
    OwnershipStatus,
    PickupState,
    SettingKey,
    StaffAction,
)
from models import (
    Book,
    BorrowerYear,
    DigitalReference,
    Hold,
    Loan,
    LoanRequest,
    Patron,
    Pickup,
    StaffActionEntry,
    TallyHour,
    TallyMonth,
)
from shelf import Shelf
from tests.corpus import application_sources
from tests.helpers import a_minute_ago, a_pickup, licensed, rendered_records

TREE_GUARDS = {
    "TestOnlyTheDeskBuildsAScope": ("application_sources",),
    "TestTheWayOutOfTheDoorHasTheCallersItClaims": ("application_sources",),
    "TestOnlyTheLendingDeskReadsWhetherAPickupHolds": ("application_sources",),
}


def now() -> datetime:
    """Naive UTC, which is what the three datetime columns hold."""
    return datetime.now(UTC).replace(tzinfo=None)


def as_is(due: datetime) -> datetime:
    """A renewal's open day rule for a library open every day."""
    return due


def loan(*, loaned=None, due=None, returned=None, book_id=1) -> Loan:
    """A Loan built in memory, never added to a session.

    These three functions read attributes and nothing else, so a row is not
    needed and a flush would only make the test slower and the failure less
    obvious.
    """
    return Loan(
        book_id=book_id,
        loaned_to_name="Kim",
        loaned_by_user_id=1,
        loaned_at=loaned if loaned is not None else now() - timedelta(days=1),
        due_at=due,
        returned_at=returned,
    )


class TestIsOverdue:
    def test_a_loan_past_its_date_is_overdue(self):
        moment = now()
        assert lending.is_overdue(loan(due=moment - timedelta(days=1)), moment) is True

    def test_a_loan_not_yet_due_is_not(self):
        moment = now()
        assert lending.is_overdue(loan(due=moment + timedelta(days=1)), moment) is False

    def test_a_loan_with_no_date_is_never_overdue(self):
        """Most lending here has no deadline, and a loan without one cannot be
        late for anything."""
        assert lending.is_overdue(loan(due=None), now()) is False

    def test_a_returned_loan_is_not_overdue_however_late_it_was(self):
        """The field answers "chase this", not "was this late"."""
        moment = now()
        late = loan(due=moment - timedelta(days=400), returned=moment)
        assert lending.is_overdue(late, moment) is False


class TestDaysOverdue:
    def test_it_counts_whole_days_past_the_date(self):
        moment = now()
        assert lending.days_overdue(loan(due=moment - timedelta(days=14)), moment) == 14

    def test_a_few_hours_late_is_zero_days(self):
        """0 and `is_overdue` true. The pair is what the badge reads, and the
        badge falls back to the date when this is 0."""
        moment = now()
        row = loan(due=moment - timedelta(hours=5))
        assert (lending.is_overdue(row, moment), lending.days_overdue(row, moment)) == (
            True,
            0,
        )

    def test_a_loan_that_is_not_overdue_is_zero(self):
        """**This pins the gate, not a clamp, and it was named for a clamp.**

        `days_overdue` returns 0 here because `is_overdue` is false, and it did
        so with the `max(..., 0)` it used to carry deleted: measured, that
        mutation was uncaught, which is what a clamp behind a gate that already
        excludes negative spans is. The clamp is gone and the reachable one is
        `days_out`'s, two classes below.
        """
        moment = now()
        assert lending.days_overdue(loan(due=moment + timedelta(hours=3)), moment) == 0

    def test_a_loan_with_no_date_is_zero(self):
        assert lending.days_overdue(loan(due=None), now()) == 0

    def test_a_returned_loan_is_zero_however_late_it_came_back(self):
        moment = now()
        late = loan(due=moment - timedelta(days=400), returned=moment)
        assert lending.days_overdue(late, moment) == 0


class TestDaysOut:
    def test_it_counts_whole_days_since_the_book_left(self):
        moment = now()
        assert lending.days_out(loan(loaned=moment - timedelta(days=9)), moment) == 9

    def test_it_needs_no_due_date(self):
        """The reason it exists beside `days_overdue`: most lending here has no
        deadline, so an overdue-only answer leaves the common case blank."""
        moment = now()
        assert lending.days_out(loan(loaned=moment - timedelta(days=9), due=None), moment) == 9

    def test_a_returned_loan_stops_counting_at_the_return(self):
        """A closed row that grew a day every day would make the loans history
        unreadable, and it would be a lie about a book that is back."""
        moment = now()
        row = loan(loaned=moment - timedelta(days=30), returned=moment - timedelta(days=27))
        assert lending.days_out(row, moment) == 3

    def test_a_loan_recorded_this_second_is_zero(self):
        moment = now()
        assert lending.days_out(loan(loaned=moment), moment) == 0

    def test_a_loan_dated_in_the_future_is_zero_rather_than_negative(self):
        """**The clamp that is reachable, and the one `days_overdue` is not.**

        Nothing gates this on `loaned_at` being in the past, and `loaned_at` is
        a stored column a restore, a MARC import or a hand edit can put ahead
        of the clock. `timedelta.days` floors toward negative infinity, so
        without the clamp this row reports **-1** days out for a book that has
        not left yet.
        """
        moment = now()
        assert lending.days_out(loan(loaned=moment + timedelta(hours=3)), moment) == 0


class TestTheSqlRuleAndThePythonRuleAgree:
    """`notifications.overdue_clauses` and `lending.is_overdue` are the same
    sentence in two languages, and only one of them can be read off a row in
    hand.

    Compared as **sets of loan ids**, not as counts: two rules can select the
    same number of different rows. The fixture deliberately holds one loan for
    each arm either rule branches on, so a rule that dropped a clause would
    change the set rather than only its size.

    `Book.deleted_at` is the one clause the Python form does not carry and
    cannot: it is a fact about the book, and `is_overdue` is handed a loan. The
    trashed book is in the fixture anyway, and it is the reason this test
    compares against the query restricted to books on the shelf rather than
    against the whole table.

    **Four of the five clauses are pinned and the fifth cannot be**, and that
    is a diagonal rather than a claim: each clause was deleted in turn against
    `288bf6b` and the failing test named, not a count taken.

    | clause deleted | verdict |
    |---|---|
    | `Loan.returned_at.is_(None)` | caught, `test_the_two_select_the_same_loans` |
    | `Loan.due_at < now` | caught, the same test |
    | `Loan.claimed_returned_at.is_(None)` | caught, the same test |
    | `Book.deleted_at.is_(None)` | caught, that test **and** the trashed one below |
    | `Loan.due_at.isnot(None)` | **uncaught**, 17 passed |

    No fixture can catch the last. SQL's `NULL < :now` evaluates to NULL
    rather than to true, so `Loan.due_at < now` already excludes every row that
    clause was written to exclude. It is redundant in SQL and kept as the
    sentence a reader needs, which makes it documentation this test can read
    and not a predicate it can test.
    """

    @pytest.fixture
    def moment(self) -> datetime:
        return now()

    @pytest.fixture
    def loans(self, db, admin, moment) -> dict[str, Loan]:
        owner = admin["user"]["id"]
        rows: dict[str, Loan] = {}
        for name, private, deleted in (
            ("overdue", False, False),
            ("not yet due", False, False),
            ("no deadline", False, False),
            ("returned", False, False),
            ("claimed", False, False),
            ("trashed book", False, True),
        ):
            book = Book(
                title=name,
                is_private=private,
                added_by_user_id=owner,
                deleted_at=moment if deleted else None,
            )
            db.add(book)
            db.flush()
            due = {
                "overdue": moment - timedelta(days=2),
                "not yet due": moment + timedelta(days=2),
                "no deadline": None,
                "returned": moment - timedelta(days=2),
                "claimed": moment - timedelta(days=2),
                "trashed book": moment - timedelta(days=2),
            }[name]
            row = Loan(
                book_id=book.id,
                loaned_to_name="Kim",
                loaned_by_user_id=owner,
                loaned_at=moment - timedelta(days=10),
                due_at=due,
                returned_at=moment if name == "returned" else None,
                claimed_returned_at=moment - timedelta(days=1) if name == "claimed" else None,
                claimed_by_user_id=owner if name == "claimed" else None,
            )
            db.add(row)
            rows[name] = row
        db.commit()
        for row in rows.values():
            db.refresh(row)
        return rows

    def test_the_two_select_the_same_loans(self, db, loans, moment):
        selected = {
            row.id
            for row in db.query(Loan)
            .join(Book, Loan.book_id == Book.id)
            .filter(*notifications.overdue_clauses(moment))
        }
        judged = {
            row.id
            for name, row in loans.items()
            if name != "trashed book" and lending.is_overdue(row, moment)
        }

        assert selected == judged
        # The fixture really did exercise both answers, so a rule that selected
        # nothing at all cannot pass by agreeing with a rule that judged
        # nothing at all.
        assert selected == {loans["overdue"].id}

    def test_the_trashed_book_is_the_one_clause_only_the_query_has(self, db, loans, moment):
        """Stated in `overdue_clauses`' docstring, and this is what makes the
        sentence checkable. The Python rule calls this loan overdue, because it
        is; the query refuses it, because the book is in the trash."""
        assert lending.is_overdue(loans["trashed book"], moment) is True
        selected = {
            row.id
            for row in db.query(Loan)
            .join(Book, Loan.book_id == Book.id)
            .filter(*notifications.overdue_clauses(moment))
        }
        assert loans["trashed book"].id not in selected


class TestTheDigestReadsTheSameFunction:
    """The ticket's rule: computed in one place, not a second time.

    Asserted through `build_digest` rather than against a copy of the
    arithmetic, because a copy agrees with a mistake.
    """

    def test_the_digest_entry_carries_the_shared_value(self, db, admin):
        moment = now()
        book = Book(title="Dune", added_by_user_id=admin["user"]["id"])
        db.add(book)
        db.flush()
        row = Loan(
            book_id=book.id,
            loaned_to_name="Kim",
            loaned_by_user_id=admin["user"]["id"],
            loaned_at=moment - timedelta(days=40),
            due_at=moment - timedelta(days=13),
        )
        db.add(row)
        db.commit()
        db.refresh(row)

        digest = notifications.build_digest([row], moment)

        assert digest["loans"][0]["days_overdue"] == lending.days_overdue(row, moment) == 13


def _book_with_a_loan(
    db,
    owner_id: int,
    *,
    title: str,
    private: bool = False,
    due: datetime | None = None,
    returned: datetime | None = None,
    borrower_id: int | None = None,
) -> Loan:
    """A Book on the shelf and one Loan over it, committed."""
    book = Book(title=title, is_private=private, added_by_user_id=owner_id)
    db.add(book)
    db.flush()
    row = Loan(
        book_id=book.id,
        loaned_to_user_id=borrower_id,
        loaned_to_name=None if borrower_id else "Kim",
        loaned_by_user_id=owner_id,
        loaned_at=now() - timedelta(days=10),
        due_at=due,
        returned_at=returned,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _statements_of(run) -> list[str]:
    """Every statement one call issues, so "one statement" is measured."""
    from sqlalchemy import event

    from database import engine

    seen: list[str] = []

    def record(conn, cursor, statement, *rest) -> None:
        seen.append(statement)

    # The listener is removed by the same object it was added with. A lambda
    # here and `seen.append` there removes nothing, and the leak is silent:
    # every later test in the worker records into a list nobody reads.
    event.listen(engine, "before_cursor_execute", record)
    try:
        run()
    finally:
        event.remove(engine, "before_cursor_execute", record)
    return seen


class TestTheAudienceIsChosenByAConstructor:
    """Three constructors, three audiences, and the difference between two of
    them is the whole reason there are three.

    `seen_by` is the Shelf, which admits the viewer's **own** private Books.
    `for_a_channel` has no viewer at all and admits no private Book from
    anybody. A door with only the first makes `Loans.seen_by(db, <an admin>)`
    the obvious way to build a digest, and that posts the admin's private
    titles to whatever the channel is.
    """

    def test_a_member_reads_a_loan_over_a_public_book_somebody_else_added(self, db, admin, member):
        _book_with_a_loan(db, admin["user"]["id"], title="Dune")

        rows, total = lending.Loans.seen_by(db, member["user"]["id"]).page(0, 10)

        assert total == 1
        assert [row.book.title for row in rows] == ["Dune"]

    def test_a_member_does_not_read_a_loan_over_somebody_elses_private_book(self, db, admin, member):
        _book_with_a_loan(db, admin["user"]["id"], title="Secret", private=True)

        _, total = lending.Loans.seen_by(db, member["user"]["id"]).page(0, 10)

        assert total == 0

    def test_a_member_reads_a_loan_over_their_own_private_book(self, db, admin):
        _book_with_a_loan(db, admin["user"]["id"], title="Secret", private=True)

        _, total = lending.Loans.seen_by(db, admin["user"]["id"]).page(0, 10)

        assert total == 1

    def test_a_channel_is_told_about_a_public_book(self, db, admin):
        _book_with_a_loan(db, admin["user"]["id"], title="Dune")

        rows, _ = lending.Loans.for_a_channel(db).page(0, 10)

        assert [row.book.title for row in rows] == ["Dune"]

    def test_a_channel_is_not_told_about_a_loan_over_a_trashed_book(self, db, admin):
        """The clause this constructor was rewritten to inherit.

        It was `Book.is_private.is_(False)` on a bare query, which answered
        loans over Books in the trash, and was safe only because every caller
        chained `.overdue(now)` and picked `deleted_at` up from there. Measured
        by both critic seats on 2026-09-17: with the old body in place this
        total is 1, and reverting it moved **no** behaviour test, only two
        source reading guards. That is what this arm is for.
        """
        book = Book(
            title="Gone",
            is_private=False,
            added_by_user_id=admin["user"]["id"],
            deleted_at=now(),
        )
        db.add(book)
        db.flush()
        db.add(
            Loan(
                book_id=book.id,
                loaned_to_name="Kim",
                loaned_by_user_id=admin["user"]["id"],
                loaned_at=now() - timedelta(days=10),
            )
        )
        db.commit()

        _, total = lending.Loans.for_a_channel(db).page(0, 10)

        assert total == 0

    def test_a_channel_is_not_told_about_the_private_book_of_the_member_who_added_it(self, db, admin):
        """The one the second constructor exists for. `seen_by` answers this
        loan for that same member, because it is their own Book; a channel has
        no member, so `is_private IS false` is the whole predicate."""
        _book_with_a_loan(db, admin["user"]["id"], title="Secret", private=True)

        _, channel_total = lending.Loans.for_a_channel(db).page(0, 10)
        _, viewer_total = lending.Loans.seen_by(db, admin["user"]["id"]).page(0, 10)

        assert (channel_total, viewer_total) == (0, 1)

    def test_loans_by_id_leave_out_one_over_a_book_the_viewer_may_not_see(self, db, admin, member):
        shown = _book_with_a_loan(db, admin["user"]["id"], title="Dune")
        hidden = _book_with_a_loan(db, admin["user"]["id"], title="Secret", private=True)

        found = lending.Loans.seen_by(db, member["user"]["id"]).with_ids([shown.id, hidden.id])

        assert list(found) == [shown.id]


class TestWhatOpenMeans:
    def test_an_unreturned_loan_is_open(self, db, admin):
        _book_with_a_loan(db, admin["user"]["id"], title="Out")

        _, total = lending.Loans.seen_by(db, admin["user"]["id"]).open().page(0, 10)

        assert total == 1

    def test_a_returned_loan_is_not(self, db, admin):
        _book_with_a_loan(db, admin["user"]["id"], title="Back", returned=now())

        scope = lending.Loans.seen_by(db, admin["user"]["id"])
        _, open_total = scope.open().page(0, 10)
        _, every_total = scope.page(0, 10)

        assert (open_total, every_total) == (0, 1)

    def test_the_python_form_answers_the_same_question(self, db, admin):
        """`is_open` is what the callers holding rows read, and a second idea of
        what open means is how a merge and a query come to disagree."""
        out = _book_with_a_loan(db, admin["user"]["id"], title="Out")
        back = _book_with_a_loan(db, admin["user"]["id"], title="Back", returned=now())

        assert (lending.is_open(out), lending.is_open(back)) == (True, False)

    def test_narrowing_does_not_mutate_the_scope_it_narrowed(self, db, admin):
        """Immutable, like the Shelf: a half built scope handed to two callers
        cannot be narrowed by one of them under the other."""
        _book_with_a_loan(db, admin["user"]["id"], title="Back", returned=now())
        scope = lending.Loans.seen_by(db, admin["user"]["id"])

        scope.open()

        _, total = scope.page(0, 10)
        assert total == 1


class TestTheOpenLoanOnAPageOfBooks:
    """`open_on` is plural because its caller is a page.

    `serialisation.books_to_out` needs the open loan for every Book on a
    listing, and a singular door turns that into one SELECT per row, which is
    the N+1 that function exists to prevent.
    """

    def test_it_answers_one_loan_per_book(self, db, admin):
        first = _book_with_a_loan(db, admin["user"]["id"], title="One")
        second = _book_with_a_loan(db, admin["user"]["id"], title="Two")

        found = lending.Loans.open_on(db, [first.book_id, second.book_id])

        assert found == {first.book_id: first, second.book_id: second}

    def test_a_returned_loan_is_not_on_the_page(self, db, admin):
        back = _book_with_a_loan(db, admin["user"]["id"], title="Back", returned=now())

        assert lending.Loans.open_on(db, [back.book_id]) == {}

    def test_a_page_of_books_costs_one_statement(self, db, admin):
        ids = [
            _book_with_a_loan(db, admin["user"]["id"], title=f"Book {index}").book_id for index in range(5)
        ]

        statements = _statements_of(lambda: lending.Loans.open_on(db, ids))

        assert len(statements) == 1, statements

    def test_an_empty_page_costs_none(self, db):
        """The guard three call sites would otherwise each write as
        `if book_ids:`, and the reason `Reading.of` has the same one."""
        assert _statements_of(lambda: lending.Loans.open_on(db, [])) == []


class TestClosingALoan:
    def test_it_stamps_the_clock_it_was_given(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Out")
        moment = now()

        lending.close(row, moment)

        assert row.returned_at == moment

    def test_the_stamp_is_naive_so_the_clock_arithmetic_works(self, db, admin):
        """An aware value read back before the session expires it makes
        `days_out` subtract a naive datetime from an aware one and raise. It
        reached the disk correctly once only because SQLAlchemy's SQLite
        formatter drops the offset."""
        row = _book_with_a_loan(db, admin["user"]["id"], title="Out")

        lending.close(row, now())

        assert row.returned_at is not None
        assert row.returned_at.tzinfo is None
        assert lending.days_out(row, now()) >= 0

    def test_closing_a_loan_that_already_came_back_is_refused(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Out")
        first = now() - timedelta(days=3)
        lending.close(row, first)

        with pytest.raises(lending.AlreadyClosed):
            lending.close(row, now())

        assert row.returned_at == first

    def test_the_refusal_is_above_the_index_and_not_instead_of_it(self, db, admin):
        """`uq_loans_one_open_per_book` is what holds "at most one open loan per
        Book" across three code paths that once disagreed, and a friendlier
        refusal in Python is exactly the thing somebody drops it for.

        **The partial clause is asserted, not only the name.** The same index
        without its `WHERE` is unique over `book_id` alone, which forbids a
        second loan of a book **ever**: a stricter index that passes a test
        reading the name, and a library that can lend each book once.
        """
        index = next(
            candidate
            for candidate in Base.metadata.tables["loans"].indexes
            if candidate.name == "uq_loans_one_open_per_book"
        )

        assert index.unique
        assert [column.name for column in index.columns] == ["book_id"]
        assert {str(clause) for clause in index.dialect_kwargs.values()} == {"returned_at IS NULL"}


class TestTheWayOutOfTheDoorHasTheCallersItClaims:
    """`as_query` is the named exit, and the counting is what stops it growing
    quietly.

    The same arrangement `shelf.rereading_filtered_rows` has, and for the
    same reason: "I need the query itself" is what somebody writes just before
    filtering it on `returned_at` again. Growing this list is allowed; growing
    it without saying so here is not.
    """

    def test_only_the_two_argued_callers_reach_past_the_door(self):
        found = [
            f"{name}:{node.lineno}"
            for name, source in application_sources().items()
            for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "as_query"
        ]

        # Call sites, not modules: both of these are in one file, so a set of
        # module names counts nothing and a third call added beside them would
        # pass green.
        assert len(found) == 2, found
        assert {name.split(":")[0] for name in found} == {"notifications.py"}, found


def _reaches_around_the_door(source: str) -> list[str]:
    """Every construction of a `Loans` and every read of its private query.

    Two spellings of one hole. `Loans.__init__` takes any query and applies no
    predicate, so `Loans(db.query(Loan))` is a fourth audience with no argument
    behind it; `Loans.seen_by(db, viewer)._query` is the same thing reached the
    other way, and neither is reported by any other rule over this module: a
    direct construction names no `Book`, no `returned_at` and no `as_query`.

    The callee is compared on its last dotted segment, so `Loans(...)`,
    `lending.Loans(...)` and any module alias are one case. A classmethod call
    ends in the method's name and is not reported.

    **`self._query` is not reported and every other receiver is.** A class
    reading its own private attribute is the owner doing so: `shelf.py` and
    `sru.py` each hold a `_query` of their own, and of the 16 times the
    attribute is named outside `tests/` they account for 9, of the 14 reads
    among those they account for 8, and **all 16 are through `self`**.
    Reaching into one from outside is the hole, and the receiver is what tells
    them apart, rather than a list of which classes have such an attribute.
    Counted 2026-09-17 by `ast` and by `grep -ro`, which agree on the 16.
    """
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and ast.unparse(node.func).split(".")[-1] == "Loans":
            found.append(f"{node.lineno}: {ast.unparse(node)}")
        if (
            isinstance(node, ast.Attribute)
            and node.attr == "_query"
            and not (isinstance(node.value, ast.Name) and node.value.id == "self")
        ):
            found.append(f"{node.lineno}: {ast.unparse(node)}")
    return found


class TestOnlyTheDeskBuildsAScope:
    """A `Loans` is built by a constructor that chose an audience, or not at all.

    Held by "no other caller" and by nothing else until 2026-09-17, which is the
    `stated` rung. `Loans(db.query(Loan))` compiles, reads like every other
    construction in the tree, and answers every loan in the library with every
    private Book included, while `TestTheShelfIsTheOnlyWayIn`,
    `TestOnlyTheLendingDeskNamesReturnedAt` and the `as_query` count all stay
    green: measured on a three loan library, three titles against the two that
    member may see.

    **What this cannot see**: a scope built inside `lending.py`, which is where
    the constructors are and where a fourth would be added; a query reached
    through `vars(scope)` or `getattr(scope, "_query")`, which is the string
    shape every rule of this kind shares; and a `self._query` read, which is
    what makes the second arm cheap enough to have.
    """

    def test_nothing_outside_the_desk_builds_a_scope_or_opens_its_query(self):
        offences = [
            f"{name}:{site}"
            for name, source in application_sources().items()
            if name != "lending.py"
            for site in _reaches_around_the_door(source)
        ]
        assert offences == [], (
            f"{offences} build a `Loans` or read its query directly. A scope "
            "carries the audience its constructor chose; one built from a bare "
            "query carries none, and `Loans.seen_by`, `Loans.for_a_channel` and "
            "`Loans.open_on` are the three audiences there are."
        )

    @pytest.mark.parametrize(
        "spelling",
        [
            "scope = Loans(db.query(Loan))\n",
            "scope = lending.Loans(db.query(Loan))\n",
            "rows = Loans.seen_by(db, viewer)._query.all()\n",
            "rows = scope._query.all()\n",
        ],
        ids=[
            "constructed",
            "constructed through the module",
            "the private query off a call",
            "the private query off a local",
        ],
    )
    def test_reaching_around_the_door_is_reported(self, spelling):
        """The diagonal, one mutation each. A sample carrying two spellings
        passes with either arm deleted and never says which arm caught it."""
        assert _reaches_around_the_door(spelling) != []

    def test_a_constructor_is_not_a_construction(self):
        """The other side. A rule that reported `Loans.seen_by(...)` would be
        one somebody deletes, since it would report every correct caller."""
        assert _reaches_around_the_door("scope = Loans.seen_by(db, viewer)\n") == []
        assert _reaches_around_the_door("rows = Loans.open_on(db, ids)\n") == []
        # The receiver arm, which is what keeps `shelf.py` and `sru.py` off the
        # list without either of them being named anywhere.
        assert _reaches_around_the_door("rows = self._query.all()\n") == []


class TestWhichCopiesAreAskedForRatherThanLent:
    def test_every_format_with_and_without_a_file(self):
        """The same table as the frontend's `pages/BookDetail/types.test.ts`
        walks for `isRequestedNotLent`; the two are held together by agreeing
        with it."""
        requested = []
        for format in BookFormat:
            for has_file in (False, True):
                book = Book(title="t", format=format)
                if has_file:
                    book.digital_references.append(DigitalReference(root_label="/r", relative_path="f"))
                if lending.is_requested_not_lent(book):
                    requested.append(f"{format.value}:{str(has_file).lower()}")
        assert requested == ["ebook:false", "ebook:true", "audiobook:true"]

    def test_the_criterion_keeps_exactly_the_copies_the_rule_lends(self, db, member, make_book):
        """`lent_rather_than_requested` against `is_requested_not_lent`, over
        every format with and without a file, and no format at all."""
        for format in [*BookFormat, None]:
            for has_file in (False, True):
                book = db.get(Book, make_book(member["headers"])["id"])
                book.format = format
                if has_file:
                    reference = DigitalReference(root_label="/r", relative_path=str(book.id))
                    book.digital_references.append(reference)
        db.commit()
        shelf = Shelf.seen_by(db, member["user"]["id"])
        lent = {book.id for book in shelf.all() if not lending.is_requested_not_lent(book)}
        assert {book.id for book in shelf.where(lending.lent_rather_than_requested()).all()} == lent


class TestRenew:
    """`lending.renew`: another loan period, from the later of the due date and now."""

    @staticmethod
    def renewable(due: datetime | None, renewals: int = 0) -> Loan:
        """An open loan with its renewal count set, which a row read back from the table carries."""
        out = loan(due=due)
        out.renewals = renewals
        return out

    def test_an_early_renewal_adds_the_period_to_the_due_date(self):
        clock = now()
        held = self.renewable(clock + timedelta(days=3))
        lending.renew(held, clock, 14, 2, as_is, wanted=False, wait=None)
        assert held.due_at == clock + timedelta(days=17)
        assert held.renewals == 1

    def test_an_overdue_renewal_runs_from_now(self):
        clock = now()
        held = self.renewable(clock - timedelta(days=5))
        lending.renew(held, clock, 14, 2, as_is, wanted=False, wait=None)
        assert held.due_at == clock + timedelta(days=14)

    def test_a_renewal_past_the_rule_is_refused(self):
        held = self.renewable(now(), renewals=2)
        with pytest.raises(lending.RenewalRefused) as refused:
            lending.renew(held, now(), 14, 2, as_is, wanted=False, wait=None)
        assert refused.value.code == "renewals_exhausted"

    def test_a_renewal_within_the_repeat_window_of_the_last_is_refused(self):
        clock = now()
        held = self.renewable(clock)
        lending.renew(held, clock, 14, 5, as_is, wanted=False, wait=None)
        with pytest.raises(lending.RenewalRefused) as refused:
            lending.renew(
                held,
                clock + lending.RENEWAL_REPEAT_WINDOW - timedelta(seconds=1),
                14,
                5,
                as_is,
                wanted=False,
                wait=None,
            )
        assert (refused.value.code, held.renewals) == ("renewed_just_now", 1)

    def test_a_renewal_just_past_the_repeat_window_is_allowed(self):
        clock = now()
        held = self.renewable(clock)
        lending.renew(held, clock, 14, 5, as_is, wanted=False, wait=None)
        later = clock + lending.RENEWAL_REPEAT_WINDOW + timedelta(seconds=1)
        lending.renew(held, later, 14, 5, as_is, wanted=False, wait=None)
        assert (held.renewals, held.renewed_at) == (2, later)

    def test_the_repeat_window_is_five_minutes(self):
        assert timedelta(minutes=5) == lending.RENEWAL_REPEAT_WINDOW

    def test_a_rule_with_no_loan_period_renews_nothing(self):
        held = self.renewable(None)
        with pytest.raises(lending.RenewalRefused) as refused:
            lending.renew(held, now(), None, 2, as_is, wanted=False, wait=None)
        assert refused.value.code == "no_loan_period"

    def test_a_loan_a_patron_waits_for_is_refused_wanted_and_keeps_its_date(self):
        clock = now()
        held = self.renewable(clock)
        with pytest.raises(lending.RenewalRefused) as refused:
            lending.renew(held, clock, 14, 2, as_is, wanted=True, wait=None)
        assert (refused.value.code, held.renewals, held.due_at) == ("wanted", 0, clock)

    def test_a_returned_loan_is_not_renewed(self):
        held = self.renewable(now())
        held.returned_at = now()
        with pytest.raises(lending.AlreadyClosed):
            lending.renew(held, now(), 14, 2, as_is, wanted=False, wait=None)

    def test_a_reading_room_loan_is_not_renewed(self):
        held = self.renewable(now())
        held.in_building = True
        with pytest.raises(lending.RenewalRefused) as refused:
            lending.renew(held, now(), 14, 2, as_is, wanted=False, wait=None)
        assert (refused.value.code, held.renewals) == (lending.READING_ROOM, 0)

    def test_a_loan_claimed_returned_is_refused_claimed_returned_and_keeps_its_date(self):
        clock = now()
        held = self.renewable(clock)
        held.claimed_returned_at = clock
        with pytest.raises(lending.RenewalRefused) as refused:
            lending.renew(held, clock, 14, 2, as_is, wanted=False, wait=None)
        assert (refused.value.code, held.renewals, held.due_at) == (lending.CLAIMED_RETURNED, 0, clock)

    def test_a_wait_opens_at_midnight_where_the_library_is_starting_its_first_day(self):
        """Library days, not 24 hour steps from the due moment: due 23:59 on
        30 October in Berlin, after the clocks went back on the 25th, a wait
        of 7 opens at midnight starting 23 October there, 22:00 UTC."""
        held = self.renewable(datetime(2026, 10, 30, 22, 59))
        wait = lending.Wait(7, ZoneInfo("Europe/Berlin"))

        assert lending.renewable_from(held, datetime(2026, 10, 22, 21), wait) == datetime(2026, 10, 22, 22)
        assert lending.renewable_from(held, datetime(2026, 10, 23, 7), wait) is None

    def test_a_reading_room_loan_has_no_renewals_left(self):
        held = self.renewable(now())
        held.in_building = True
        assert lending.renewals_left(held, 14, 2) == 0

    def test_a_loan_claimed_returned_has_no_renewals_left(self):
        held = self.renewable(now())
        held.claimed_returned_at = now()
        assert lending.renewals_left(held, 14, 2) == 0

    def test_another_loan_has_the_rules_renewals_left(self):
        held = self.renewable(now(), renewals=1)
        assert lending.renewals_left(held, 14, 2) == 1


def _a_copy(db, owner_id: int) -> int:
    book = Book(title="Held", added_by_user_id=owner_id)
    db.add(book)
    db.commit()
    return book.id


def _out_by_sql(db, book_id: int, moment: datetime) -> bool:
    """`out_now` as the copy in filter reads it: a clause narrowing a query over Books."""
    from sqlalchemy import select

    return db.scalar(select(Book.id).where(Book.id == book_id, lending.out_now(Book, moment))) is not None


LIVE = [PickupState.REQUESTED, PickupState.FETCHING, PickupState.READY]
CLOSED = [state for state in PickupState if state not in LIVE]


class TestIsItIn:
    """Is it in: an open loan or a live pickup says no (ticket 825, Q100 and Q101).

    `unavailable_on` answers it for ids in hand and `out_now` inside SQL; a
    reader on one and a filter on the other must never disagree about a copy.
    """

    @pytest.mark.parametrize("state", LIVE, ids=str)
    def test_a_live_pickup_holds_its_copy_out_by_both_forms(self, db, admin, state):
        copy = _a_copy(db, admin["user"]["id"])
        a_pickup(db, copy, state)
        moment = now()
        assert lending.unavailable_on(db, [copy], moment) == {copy}
        assert _out_by_sql(db, copy, moment) is True

    @pytest.mark.parametrize("state", CLOSED, ids=str)
    def test_a_closed_pickup_leaves_its_copy_in_by_both_forms(self, db, admin, state):
        copy = _a_copy(db, admin["user"]["id"])
        a_pickup(db, copy, state)
        moment = now()
        assert lending.unavailable_on(db, [copy], moment) == frozenset()
        assert _out_by_sql(db, copy, moment) is False

    def test_a_ready_pickup_past_its_date_reads_lapsed_before_anything_stores_it(self, db, admin):
        copy = _a_copy(db, admin["user"]["id"])
        moment = now()
        a_pickup(db, copy, PickupState.READY, expires_at=moment - timedelta(minutes=1))
        assert lending.unavailable_on(db, [copy], moment) == frozenset()
        assert _out_by_sql(db, copy, moment) is False
        assert lending.live_pickups_on(db, [copy], moment) == {}

    def test_an_open_loan_is_out_with_no_pickup(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Lent")
        moment = now()
        assert lending.unavailable_on(db, [row.book_id], moment) == {row.book_id}
        assert _out_by_sql(db, row.book_id, moment) is True

    def test_an_empty_set_asks_the_database_nothing(self, db):
        assert _statements_of(lambda: lending.unavailable_on(db, [], now())) == []

    def test_storing_a_lapse_frees_the_copy_for_a_fresh_pickup(self, db, admin):
        copy = _a_copy(db, admin["user"]["id"])
        moment = now()
        expired = moment - timedelta(minutes=1)
        old = a_pickup(db, copy, PickupState.READY, expires_at=expired)

        lending.store_lapses(db, [copy], moment)
        db.commit()
        a_pickup(db, copy)

        db.refresh(old)
        assert (old.state, old.closed_at, old.put_back_at) == (PickupState.LAPSED, expired, None)

    def test_storing_a_lapse_leaves_a_pickup_still_on_the_counter(self, db, admin):
        copy = _a_copy(db, admin["user"]["id"])
        moment = now()
        held = a_pickup(db, copy, PickupState.READY, expires_at=moment + timedelta(minutes=1))

        lending.store_lapses(db, [copy], moment)
        db.commit()

        db.refresh(held)
        assert held.state == PickupState.READY


def _reshelving_for(db, hours: int, *, library: bool = True) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true" if library else "false")
    settings_store.set_value(db, SettingKey.RESHELVING_HOURS, str(hours))
    db.commit()


class TestBeingReshelved:
    """A returned copy reads as being reshelved for the library's set hours (ticket 859)."""

    def test_a_copy_back_within_the_time_is_being_reshelved(self, db, admin):
        _reshelving_for(db, 2)
        moment = now()
        row = _book_with_a_loan(db, admin["user"]["id"], title="Back", returned=moment - timedelta(hours=1))
        assert lending.reshelving_on(db, [row.book_id], moment) == {row.book_id}

    def test_a_copy_back_longer_ago_than_the_time_is_on_the_shelf(self, db, admin):
        _reshelving_for(db, 2)
        moment = now()
        row = _book_with_a_loan(db, admin["user"]["id"], title="Back", returned=moment - timedelta(hours=3))
        assert lending.reshelving_on(db, [row.book_id], moment) == frozenset()

    def test_nothing_is_being_reshelved_while_the_time_is_left_at_its_default(self, db, admin):
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        db.commit()
        moment = now()
        row = _book_with_a_loan(db, admin["user"]["id"], title="Back", returned=moment - timedelta(minutes=1))
        assert lending.reshelving_on(db, [row.book_id], moment) == frozenset()

    def test_a_loan_closed_as_lost_is_no_return(self, db, admin):
        _reshelving_for(db, 2)
        moment = now()
        row = _book_with_a_loan(db, admin["user"]["id"], title="Gone", returned=moment - timedelta(hours=1))
        row.lost_at = row.returned_at
        db.commit()
        assert lending.reshelving_on(db, [row.book_id], moment) == frozenset()

    def test_a_copy_put_aside_since_its_return_is_not_being_reshelved(self, db, admin):
        _reshelving_for(db, 2)
        moment = now()
        row = _book_with_a_loan(db, admin["user"]["id"], title="Held", returned=moment - timedelta(hours=1))
        a_pickup(db, row.book_id, PickupState.READY)
        assert lending.reshelving_on(db, [row.book_id], moment) == frozenset()

    def test_nothing_is_being_reshelved_outside_library_mode(self, db, admin):
        """The field is drawn in library mode only, so a household could not turn it off."""
        _reshelving_for(db, 2, library=False)
        moment = now()
        row = _book_with_a_loan(db, admin["user"]["id"], title="Back", returned=moment - timedelta(hours=1))
        assert lending.reshelving_on(db, [row.book_id], moment) == frozenset()


class TestWhereARequestsPickupStands:
    """A request whose pickup passed to another copy carries a closed row and a live one."""

    def test_the_live_pickup_is_read_over_a_closed_one_filed_after_it(self, db, admin):
        """Filed in this order so the newest row is the closed one, which a last row wins read reports."""
        owner = admin["user"]["id"]
        asked = LoanRequest(
            book_id=_a_copy(db, owner),
            requested_by_user_id=owner,
            loaned_to_name="Kim",
            status=LoanRequestStatus.APPROVED,
            decided_by_user_id=owner,
            decided_at=now(),
        )
        db.add(asked)
        db.commit()
        for state in (PickupState.REQUESTED, PickupState.CANCELLED):
            a_pickup(db, _a_copy(db, owner), state).loan_request_id = asked.id
        db.commit()

        assert lending.pickups_filed_by(db, [asked.id], now()) == {asked.id: PickupState.REQUESTED}


#: The columns that say whether a pickup still holds its copy. `closed_at` is
#: one too: null exactly while the state is live (`ck_pickups_closed`), so
#: `closed_at IS NULL` reads a `ready` row past its date as held.
_HOLDING_COLUMNS = frozenset({"state", "expires_at", "closed_at"})


def _names_pickup(node: ast.expr) -> bool:
    """Whether `node` is `Pickup` itself or an attribute ending in it, as `models.Pickup` is."""
    if isinstance(node, ast.Name):
        return node.id == Pickup.__name__
    return isinstance(node, ast.Attribute) and node.attr == Pickup.__name__


def _reads_whether_a_pickup_holds(source: str) -> list[str]:
    """Every read of a pickup's state, date or close as a class attribute or a `filter_by` keyword.

    Those columns are what decides "is it in", and `lending._live_pickup` is
    their one reading. A `filter_by` counts when its receiver names `Pickup`
    anywhere, as `select(Pickup).filter_by(state=...)` does. **What this cannot
    see**: an alias (`aliased(Pickup)` or `P = Pickup`), a loaded row's
    `.state`, and SQL text naming `pickups`.
    """
    sites = [node for node in ast.walk(ast.parse(source)) if _reads_holding(node)]
    return [f"{node.lineno}: {ast.unparse(node)}" for node in sites]


def _reads_holding(node: ast.AST) -> TypeGuard[ast.expr]:
    """Whether `node` is one read `_reads_whether_a_pickup_holds` reports."""
    if isinstance(node, ast.Attribute):
        return node.attr in _HOLDING_COLUMNS and _names_pickup(node.value)
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "filter_by"
        and any(keyword.arg in _HOLDING_COLUMNS for keyword in node.keywords)
        and any(_names_pickup(part) for part in ast.walk(node.func.value) if isinstance(part, ast.expr))
    )


class TestOnlyTheLendingDeskReadsWhetherAPickupHolds:
    """No module but `lending.py` reads a pickup's state, date or close.

    A second reading is how one reader comes to count a ready copy past its
    date as held while another counts it in, and a stranger is told "on loan"
    about a copy the member's own search offers. **Every pickup query reads
    them**, a list of the fetch inbox's tabs as much as an availability, so
    each such query lives in `lending.py` beside `_live_pickup`.
    """

    def test_no_module_but_lending_reads_a_pickups_state_or_date(self):
        offences = [
            f"{name}:{site}"
            for name, source in application_sources().items()
            if name != "lending.py"
            for site in _reads_whether_a_pickup_holds(source)
        ]
        assert offences == [], (
            f"{offences} read whether a pickup holds its copy. Ask "
            "`lending.unavailable_on`, `out_now` or `live_pickups_on` instead."
        )

    @pytest.mark.parametrize(
        "spelling",
        [
            "Pickup.state == 'ready'",
            "x = Pickup.expires_at <= now",
            "Pickup.closed_at.is_(None)",
            "models.Pickup.state == 'ready'",
            "select(Pickup).filter_by(state='ready')",
            "db.query(models.Pickup).filter_by(closed_at=None)",
        ],
    )
    def test_the_rule_sees_each_spelling(self, spelling):
        assert _reads_whether_a_pickup_holds(spelling) != []

    def test_lending_itself_is_seen_so_the_exemption_is_load_bearing(self):
        assert _reads_whether_a_pickup_holds(application_sources()["lending.py"]) != []

    @pytest.mark.parametrize(
        "spelling",
        [
            "Pickup.book_id == 3",
            "select(Pickup).filter_by(book_id=3)",
            "select(Station).filter_by(state='ready')",
            "Loan.closed_at.is_(None)",
        ],
    )
    def test_a_column_that_does_not_decide_holding_is_let_through(self, spelling):
        assert _reads_whether_a_pickup_holds(spelling) == []


# ── Holds (ticket 843) ────────────────────────────────────────────────────────


def _a_patron(db, card: str = "C1") -> int:
    from models import Patron

    patron = Patron(card_number=card, surname="Lee")
    db.add(patron)
    db.commit()
    return patron.id


def _a_title(db, owner_id: int, copies: int = 1) -> tuple[int, list[int]]:
    """A title with `copies` held copies; its instance and the copies' ids."""
    first = db.get(Book, _a_copy(db, owner_id))
    ids = [first.id]
    for _ in range(copies - 1):
        twin = Book(instance_id=first.instance_id, added_by_user_id=owner_id)
        db.add(twin)
        db.commit()
        ids.append(twin.id)
    return first.instance_id, ids


def _lent_out(db, owner_id: int, book_ids: list[int]) -> None:
    for book_id in book_ids:
        db.add(Loan(book_id=book_id, loaned_to_name="Ann", loaned_by_user_id=owner_id))
    db.commit()


def _placing(patron_id: int, limit: int | None = None, **overrides) -> lending.Placing:
    from enums import HoldSource, PickupSource

    fields = {"source": HoldSource.DESK, "pickup_source": PickupSource.DESK, "placed_by_user_id": None}
    return lending.Placing(patron_id=patron_id, limit=lending.RequestLimit(limit), **(fields | overrides))


def _waiting_hold(db, instance_id: int, patron_id: int, placed_at: datetime, **columns):
    from enums import HoldSource

    hold = Hold(
        instance_id=instance_id, patron_id=patron_id, source=HoldSource.DESK, placed_at=placed_at, **columns
    )
    db.add(hold)
    db.commit()
    return hold


class TestPlacingAHold:
    """`place_hold`: a copy in is put aside, every copy out joins the queue (design, section 1)."""

    def test_a_queued_hold_is_logged_on_commit_by_its_ids(self, db, admin):
        owner = admin["user"]["id"]
        title, copies = _a_title(db, owner)
        _lent_out(db, owner, copies)
        patron = _a_patron(db)

        with rendered_records() as records:
            row = lending.place_hold(db, title, _placing(patron), now())
            hold_id = row.id
            written_before = list(records)
            db.commit()

        placed = [(r["hold_id"], r["instance_id"]) for r in records if r["event"] == "hold.placed"]
        assert (written_before, placed) == ([], [(hold_id, title)])

    def test_a_copy_put_aside_is_logged_as_a_requested_pickup(self, db, admin):
        owner = admin["user"]["id"]
        title, copies = _a_title(db, owner)
        patron = _a_patron(db)

        with rendered_records() as records:
            lending.place_hold(db, title, _placing(patron), now())
            db.commit()

        assert [r["book_id"] for r in records if r["event"] == "pickup.requested"] == [copies[0]]

    def test_a_hold_rolled_back_is_never_logged(self, db, admin):
        owner = admin["user"]["id"]
        title, copies = _a_title(db, owner)
        _lent_out(db, owner, copies)
        patron = _a_patron(db)

        with rendered_records() as records:
            lending.place_hold(db, title, _placing(patron), now())
            db.rollback()
            db.commit()

        assert [r for r in records if r["event"] == "hold.placed"] == []

    def test_every_copy_out_writes_a_waiting_hold_and_no_pickup(self, db, admin):
        from enums import HoldState

        owner = admin["user"]["id"]
        title, copies = _a_title(db, owner, copies=2)
        _lent_out(db, owner, copies)
        row = lending.place_hold(db, title, _placing(_a_patron(db)), now())
        db.commit()
        assert isinstance(row, Hold)
        assert (row.instance_id, row.state) == (title, HoldState.WAITING)
        assert db.query(Pickup).count() == 0

    def test_a_copy_in_writes_a_pickup_on_the_lowest_free_id_and_no_hold(self, db, admin):
        owner = admin["user"]["id"]
        title, copies = _a_title(db, owner, copies=3)
        _lent_out(db, owner, copies[:1])
        patron = _a_patron(db)
        row = lending.place_hold(db, title, _placing(patron), now())
        db.commit()
        assert isinstance(row, Pickup)
        assert (row.book_id, row.loaned_to_patron_id, row.state) == (copies[1], patron, PickupState.REQUESTED)
        assert db.query(Hold).count() == 0

    def test_a_patron_already_waiting_is_refused_before_the_index(self, db, admin):
        owner = admin["user"]["id"]
        title, copies = _a_title(db, owner)
        _lent_out(db, owner, copies)
        patron = _a_patron(db)
        lending.place_hold(db, title, _placing(patron), now())
        db.commit()
        with pytest.raises(lending.HoldRefused) as refused:
            lending.place_hold(db, title, _placing(patron), now())
        assert refused.value.code == lending.ALREADY_WAITING

    def test_a_patron_with_a_copy_of_the_title_out_is_refused(self, db, admin):
        owner = admin["user"]["id"]
        title, copies = _a_title(db, owner, copies=2)
        patron = _a_patron(db)
        db.add(Loan(book_id=copies[0], loaned_to_patron_id=patron, loaned_by_user_id=owner))
        db.commit()
        with pytest.raises(lending.HoldRefused) as refused:
            lending.place_hold(db, title, _placing(patron), now())
        assert refused.value.code == lending.ALREADY_HAS_IT

    def test_a_patron_with_a_live_pickup_of_the_title_is_refused(self, db, admin):
        owner = admin["user"]["id"]
        title, copies = _a_title(db, owner, copies=2)
        patron = _a_patron(db)
        a_pickup(db, copies[1], patron_id=patron)
        with pytest.raises(lending.HoldRefused) as refused:
            lending.place_hold(db, title, _placing(patron), now())
        assert refused.value.code == lending.ALREADY_HAS_IT

    def test_a_title_with_only_private_copies_is_not_holdable(self, db, admin):
        owner = admin["user"]["id"]
        title, copies = _a_title(db, owner)
        db.get(Book, copies[0]).is_private = True
        db.commit()
        with pytest.raises(lending.HoldRefused) as refused:
            lending.place_hold(db, title, _placing(_a_patron(db)), now())
        assert refused.value.code == lending.NOT_HOLDABLE

    def test_a_title_whose_only_copy_is_an_ebook_is_not_holdable(self, db, admin):
        owner = admin["user"]["id"]
        title, copies = _a_title(db, owner)
        db.get(Book, copies[0]).format = BookFormat.EBOOK
        db.commit()
        with pytest.raises(lending.HoldRefused) as refused:
            lending.place_hold(db, title, _placing(_a_patron(db)), now())
        assert refused.value.code == lending.NOT_HOLDABLE


def _on_a_reading_room_shelf(db, book_id: int) -> None:
    from models import Collection

    shelf = Collection(name="Study", name_folded="study", access="reading_room")
    db.add(shelf)
    db.flush()
    db.get(Book, book_id).collection_id = shelf.id
    db.commit()


class TestAHoldIsOfferedAReadingRoomCopyLast:
    """Ticket 848 phase 4: a copy that may go home is put aside before one read
    in the room, and a reading room copy only where no other is in."""

    def test_a_reading_room_copy_sorts_after_the_others_keeping_their_order(self, db, admin):
        _, copies = _a_title(db, admin["user"]["id"], copies=3)
        _on_a_reading_room_shelf(db, copies[0])
        books = [db.get(Book, book_id) for book_id in copies]
        assert [book.id for book in lending.home_first(books)] == [copies[1], copies[2], copies[0]]

    def test_placing_puts_aside_a_copy_that_may_go_home_before_a_lower_reading_room_one(self, db, admin):
        title, copies = _a_title(db, admin["user"]["id"], copies=2)
        _on_a_reading_room_shelf(db, copies[0])
        row = lending.place_hold(db, title, _placing(_a_patron(db)), now())
        assert isinstance(row, Pickup)
        assert row.book_id == copies[1]

    def test_placing_puts_aside_the_reading_room_copy_where_no_other_is_in(self, db, admin):
        owner = admin["user"]["id"]
        title, copies = _a_title(db, owner, copies=2)
        _on_a_reading_room_shelf(db, copies[0])
        _lent_out(db, owner, copies[1:])
        row = lending.place_hold(db, title, _placing(_a_patron(db)), now())
        assert isinstance(row, Pickup)
        assert row.book_id == copies[0]

    def test_the_fill_list_names_a_copy_that_may_go_home_first(self, db, admin):
        owner = admin["user"]["id"]
        title, copies = _a_title(db, owner, copies=3)
        _lent_out(db, owner, copies[:1])
        hold = _waiting_hold(db, title, _a_patron(db), now())
        _on_a_reading_room_shelf(db, copies[1])
        [fillable] = lending.fillable_holds(db, now(), library_today=now().date())
        assert (fillable.hold.id, fillable.copy.id) == (hold.id, copies[2])

    def test_a_fill_puts_aside_a_copy_that_may_go_home_first(self, db, admin):
        owner = admin["user"]["id"]
        title, copies = _a_title(db, owner, copies=3)
        _lent_out(db, owner, copies[:1])
        hold = _waiting_hold(db, title, _a_patron(db), now())
        _on_a_reading_room_shelf(db, copies[1])
        pickup = lending.fill(db, hold, now(), library_today=now().date())
        assert pickup.book_id == copies[2]

    def test_a_reading_room_copy_returned_while_another_is_in_is_not_put_aside(self, db, admin):
        owner = admin["user"]["id"]
        title, copies = _a_title(db, owner, copies=2)
        _lent_out(db, owner, copies)
        hold = _waiting_hold(db, title, _a_patron(db), now())
        _on_a_reading_room_shelf(db, copies[0])
        TestCapture._back(db, copies[1])
        returned = TestCapture._back(db, copies[0])
        assert lending.capture(db, returned, now(), library_today=now().date()) is None
        [fillable] = lending.fillable_holds(db, now(), library_today=now().date())
        assert (fillable.hold.id, fillable.copy.id) == (hold.id, copies[1])

    def test_a_reading_room_copy_returned_while_no_other_is_in_is_put_aside(self, db, admin):
        owner = admin["user"]["id"]
        title, copies = _a_title(db, owner, copies=2)
        _lent_out(db, owner, copies)
        _waiting_hold(db, title, _a_patron(db), now())
        _on_a_reading_room_shelf(db, copies[0])
        pickup = lending.capture(db, TestCapture._back(db, copies[0]), now(), library_today=now().date())
        assert pickup is not None
        assert pickup.book_id == copies[0]


class TestALicensedEbookIsNotHoldable:
    """Ticket 896: a vendor's licensed ebook is never lent, so a hold binds no copy of it."""

    def test_a_title_whose_only_copy_is_licensed_has_no_holdable_copy(self, db, admin):
        title, copies = _a_title(db, admin["user"]["id"])
        licensed(db, copies[0])
        assert lending.holdable_copies(db, title) == []


class TestTheRequestLimit:
    """`max_open_requests` counts waiting holds and live pickups; an admin may pass it (Q145)."""

    def _at_the_limit(self, db, admin) -> tuple[int, int]:
        """A patron with one waiting hold and one live pickup, and a fresh title all out."""
        owner = admin["user"]["id"]
        patron = _a_patron(db)
        waited, _ = _a_title(db, owner)
        _waiting_hold(db, waited, patron, now())
        _, held = _a_title(db, owner)
        a_pickup(db, held[0], patron_id=patron)
        title, copies = _a_title(db, owner)
        _lent_out(db, owner, copies)
        return patron, title

    def test_holds_and_pickups_both_count_toward_the_limit(self, db, admin):
        patron, _ = self._at_the_limit(db, admin)
        assert lending.open_requests_of(db, patron, now()) == 2

    def test_a_patron_with_no_limit_is_never_at_it(self, db, admin):
        patron, _ = self._at_the_limit(db, admin)
        assert not lending.at_the_request_limit(db, patron, lending.RequestLimit(None), now())

    def test_a_place_at_the_limit_is_refused(self, db, admin):
        patron, title = self._at_the_limit(db, admin)
        with pytest.raises(lending.HoldRefused) as refused:
            lending.place_hold(db, title, _placing(patron, limit=2), now())
        assert refused.value.code == lending.REQUEST_LIMIT

    def test_an_admins_override_places_it_and_stores_the_trace(self, db, admin):
        patron, title = self._at_the_limit(db, admin)
        overrider = admin["user"]["id"]
        hold = lending.place_hold(db, title, _placing(patron, limit=2, override_by=overrider), now())
        db.commit()
        assert isinstance(hold, Hold)
        assert hold.over_limit_by_user_id == overrider

    def test_an_admins_override_with_a_copy_in_stores_the_trace_on_the_pickup(self, db, admin):
        patron, _ = self._at_the_limit(db, admin)
        overrider = admin["user"]["id"]
        title, _ = _a_title(db, overrider)
        pickup = lending.place_hold(db, title, _placing(patron, limit=2, override_by=overrider), now())
        db.commit()
        assert isinstance(pickup, Pickup)
        assert pickup.over_limit_by_user_id == overrider

    def test_a_place_under_the_limit_stores_no_trace(self, db, admin):
        patron, title = self._at_the_limit(db, admin)
        hold = lending.place_hold(
            db, title, _placing(patron, limit=3, override_by=admin["user"]["id"]), now()
        )
        db.commit()
        assert isinstance(hold, Hold)
        assert hold.over_limit_by_user_id is None


class TestTheQueue:
    """Position is computed: one plus the waiting holds placed earlier (design, section 1)."""

    def test_position_counts_earlier_waiting_holds_and_ignores_closed_ones(self, db, admin):
        from enums import HoldState

        title, _ = _a_title(db, admin["user"]["id"])
        start = now()
        first = _waiting_hold(db, title, _a_patron(db, "C1"), start)
        _waiting_hold(
            db,
            title,
            _a_patron(db, "C2"),
            start + timedelta(seconds=1),
            state=HoldState.CANCELLED,
            closed_at=start,
        )
        third = _waiting_hold(db, title, _a_patron(db, "C3"), start + timedelta(seconds=2))
        assert lending.positions(db, [first.id, third.id], now()) == {first.id: 1, third.id: 2}

    def test_two_placed_in_one_instant_keep_the_order_they_were_filed_in(self, db, admin):
        title, _ = _a_title(db, admin["user"]["id"])
        moment = now()
        first = _waiting_hold(db, title, _a_patron(db, "C1"), moment)
        second = _waiting_hold(db, title, _a_patron(db, "C2"), moment)
        assert lending.positions(db, [second.id, first.id], now()) == {first.id: 1, second.id: 2}

    def test_a_hold_past_its_date_reads_expired_before_anything_stores_it(self, db, admin):
        from enums import HoldState

        title, _ = _a_title(db, admin["user"]["id"])
        yesterday = (now() - timedelta(days=1)).date()
        gone = _waiting_hold(db, title, _a_patron(db, "C1"), now(), not_wanted_after=yesterday)
        kept = _waiting_hold(db, title, _a_patron(db, "C2"), now())
        assert lending.queue(db, title, now()) == [kept]
        assert lending.positions(db, [gone.id, kept.id], now()) == {kept.id: 1}
        db.refresh(gone)
        assert gone.state == HoldState.WAITING

    def test_the_last_wanted_day_still_holds_its_place(self, db, admin):
        title, _ = _a_title(db, admin["user"]["id"])
        hold = _waiting_hold(db, title, _a_patron(db), now(), not_wanted_after=now().date())
        assert lending.queue(db, title, now()) == [hold]

    def test_the_next_place_on_the_title_stores_the_expiry(self, db, admin):
        from enums import HoldState

        owner = admin["user"]["id"]
        title, copies = _a_title(db, owner)
        _lent_out(db, owner, copies)
        patron = _a_patron(db, "C1")
        gone = _waiting_hold(db, title, patron, now(), not_wanted_after=(now() - timedelta(days=1)).date())
        lending.place_hold(db, title, _placing(_a_patron(db, "C2")), now())
        db.commit()
        db.refresh(gone)
        assert (gone.state, gone.closed_at is not None) == (HoldState.EXPIRED, True)

    def test_an_expired_hold_lets_its_patron_join_again(self, db, admin):
        owner = admin["user"]["id"]
        title, copies = _a_title(db, owner)
        _lent_out(db, owner, copies)
        patron = _a_patron(db)
        _waiting_hold(db, title, patron, now(), not_wanted_after=(now() - timedelta(days=1)).date())
        again = lending.place_hold(db, title, _placing(patron), now())
        db.commit()
        assert lending.queue(db, title, now()) == [again]

    def test_an_empty_set_of_positions_asks_the_database_nothing(self, db):
        assert _statements_of(lambda: lending.positions(db, [], now())) == []


class TestCancellingAHold:
    def test_a_waiting_hold_is_cancelled_by_whoever_closed_it(self, db, admin):
        from enums import HoldState

        title, _ = _a_title(db, admin["user"]["id"])
        hold = _waiting_hold(db, title, _a_patron(db), now())
        lending.cancel_hold(db, hold, now(), admin["user"]["id"])
        db.commit()
        assert (hold.state, hold.closed_by_user_id) == (HoldState.CANCELLED, admin["user"]["id"])

    def test_a_hold_past_its_date_is_refused_as_no_longer_waiting(self, db, admin):
        title, _ = _a_title(db, admin["user"]["id"])
        hold = _waiting_hold(
            db, title, _a_patron(db), now(), not_wanted_after=(now() - timedelta(days=1)).date()
        )
        with pytest.raises(lending.HoldRefused) as refused:
            lending.cancel_hold(db, hold, now(), None)
        assert refused.value.code == lending.NOT_WAITING


class TestRepointingHolds:
    """The merge's carry: one patron waiting on both titles keeps the earlier place."""

    def test_the_losers_queue_joins_the_keepers(self, db, admin):
        owner = admin["user"]["id"]
        keeper, _ = _a_title(db, owner)
        loser, _ = _a_title(db, owner)
        hold = _waiting_hold(db, loser, _a_patron(db), now())
        lending.repoint_holds(db, [loser], keeper)
        db.commit()
        db.refresh(hold)
        assert hold.instance_id == keeper

    @pytest.mark.parametrize("earlier_on_the_loser", [True, False], ids=["loser earlier", "keeper earlier"])
    def test_a_patron_waiting_on_both_keeps_the_earlier_place(self, db, admin, earlier_on_the_loser):
        owner = admin["user"]["id"]
        keeper, _ = _a_title(db, owner)
        loser, _ = _a_title(db, owner)
        patron = _a_patron(db)
        start = now()
        first, second = (loser, keeper) if earlier_on_the_loser else (keeper, loser)
        earlier = _waiting_hold(db, first, patron, start)
        _waiting_hold(db, second, patron, start + timedelta(seconds=1))
        lending.repoint_holds(db, [loser], keeper)
        db.commit()
        assert [(row.id, row.instance_id) for row in db.query(Hold)] == [(earlier.id, keeper)]


class TestPruningClosedHolds:
    def test_a_closed_hold_past_the_cutoff_goes_and_a_waiting_one_stays(self, db, admin):
        from enums import HoldState

        title, _ = _a_title(db, admin["user"]["id"])
        old = now() - timedelta(days=400)
        _waiting_hold(db, title, _a_patron(db, "C1"), old, state=HoldState.CANCELLED, closed_at=old)
        kept = _waiting_hold(db, title, _a_patron(db, "C2"), old)
        assert lending.prune_closed_holds_before(db, now() - timedelta(days=30)) == 1
        db.commit()
        assert [row.id for row in db.query(Hold)] == [kept.id]

    def test_a_waiting_hold_past_its_date_by_the_period_goes_and_one_inside_it_stays(self, db, admin):
        """Nothing stores `expired` on a title nobody writes to again, so the
        prune reads the date rather than the state."""
        title, _ = _a_title(db, admin["user"]["id"])
        cutoff = now() - timedelta(days=30)
        _waiting_hold(
            db, title, _a_patron(db, "C1"), now(), not_wanted_after=(cutoff - timedelta(days=2)).date()
        )
        kept = _waiting_hold(db, title, _a_patron(db, "C2"), now(), not_wanted_after=cutoff.date())
        assert lending.prune_closed_holds_before(db, cutoff) == 1
        db.commit()
        assert [row.id for row in db.query(Hold)] == [kept.id]


class TestTheCountedVerbs:
    """`issue`, `extend` and `give_back` count each loan event in its own
    transaction (owner, Q212 A); the bare verbs count nothing."""

    @staticmethod
    def _counted(db) -> dict[str, int]:
        return {row.measure: row.value for row in db.query(TallyMonth)}

    def test_issue_adds_the_loan_and_counts_it_at_its_door(self, db, admin):
        book = Book(title="Out", added_by_user_id=admin["user"]["id"])
        db.add(book)
        db.flush()
        row = Loan(book_id=book.id, loaned_to_name="Kim", loaned_by_user_id=admin["user"]["id"])

        lending.issue(db, row, LoanDoor.DESK, now())

        counted = db.query(TallyMonth).one()
        assert (row.id is not None, counted.measure, counted.door) == (True, "issued", "desk")

    def test_issue_to_a_patron_records_the_year_they_borrowed_in(self, db, admin):
        book = Book(title="Out", added_by_user_id=admin["user"]["id"])
        patron = Patron(card_number="C1", surname="Lee")
        db.add_all([book, patron])
        db.flush()
        row = Loan(book_id=book.id, loaned_to_patron_id=patron.id, loaned_by_user_id=admin["user"]["id"])

        lending.issue(db, row, LoanDoor.DESK, now())

        assert db.query(BorrowerYear.patron_id).all() == [(patron.id,)]

    def test_extend_counts_a_renewal_at_its_door(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Out", due=now() + timedelta(days=2))

        lending.extend(
            db, row, now(), 14, 2, as_is, wanted=False, wait=None, door=LoanDoor.SELF_SERVICE, by_user_id=None
        )

        counted = db.query(TallyMonth).one()
        assert (counted.measure, counted.door, counted.value) == ("renewed", "self_service", 1)

    def test_a_refused_extend_counts_nothing(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Out", due=now())

        with pytest.raises(lending.RenewalRefused):
            lending.extend(
                db, row, now(), None, 2, as_is, wanted=False, wait=None, door=LoanDoor.DESK, by_user_id=None
            )

        assert self._counted(db) == {}

    def test_a_renewal_the_hard_due_date_leaves_unchanged_spends_and_counts_nothing(self, db, admin):
        """A hard due date shortens a renewal, never the loan (Q318), and one
        that adds nothing is no renewal: the patron keeps it, the year's
        figures do not count it."""
        due = now() + timedelta(days=3)
        earlier = due - timedelta(days=2)
        row = _book_with_a_loan(db, admin["user"]["id"], title="Out", due=due)

        lending.extend(
            db,
            row,
            now(),
            14,
            2,
            lambda _: earlier,
            wanted=False,
            wait=None,
            door=LoanDoor.DESK,
            by_user_id=None,
        )

        assert (row.due_at, row.renewals, row.renewed_at, self._counted(db)) == (due, 0, None, {})

    def test_count_refusal_counts_under_the_reason(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Out")

        lending.count_refusal(db, row, lending.RenewalRefused("renewals_exhausted", "No."), now())

        assert db.query(TallyMonth).one().detail == "renewals_exhausted"

    def test_give_back_counts_the_return_and_its_days_out(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Out", due=now() + timedelta(days=4))

        lending.give_back(db, row, now(), LoanDoor.DESK, by_user_id=admin["user"]["id"])

        assert (row.returned_at is not None, self._counted(db)) == (True, {"returned": 1, "loan_days": 10})

    def test_give_back_counts_every_part_of_a_late_return_at_its_door(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Out", due=now() - timedelta(days=1))

        lending.give_back(db, row, now(), LoanDoor.STOCKTAKE, by_user_id=admin["user"]["id"])

        doors = {row.measure: row.door for row in db.query(TallyMonth)}
        assert doors == {"returned": "stocktake", "loan_days": "stocktake", "returned_late": "stocktake"}

    def test_a_return_on_a_stations_session_counts_at_that_station(self, db, admin):
        from shelf import join_station

        row = _book_with_a_loan(db, admin["user"]["id"], title="Out", due=now() + timedelta(days=4))
        join_station(db, 7)

        lending.give_back(db, row, now(), LoanDoor.STATION, by_user_id=admin["user"]["id"])

        assert {row.station_id for row in db.query(TallyMonth)} == {7}

    def test_a_return_on_a_members_own_session_counts_at_no_station(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Out", due=now() + timedelta(days=4))

        lending.give_back(db, row, now(), LoanDoor.DESK, by_user_id=admin["user"]["id"])

        assert {row.station_id for row in db.query(TallyMonth)} == {0}

    def test_give_back_after_the_due_date_counts_a_late_return(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Out", due=now() - timedelta(days=1))

        lending.give_back(db, row, now(), LoanDoor.DESK, by_user_id=admin["user"]["id"])

        assert self._counted(db)["returned_late"] == 1

    def test_a_return_dated_earlier_is_late_and_out_until_then_and_counted_as_desk_work_at_the_scan(
        self, db, admin
    ):
        """Ticket 852: due Monday evening, dated Monday's first moment, scanned
        Wednesday morning, with no zone chosen (UTC)."""
        monday = datetime(2026, 3, 2)
        wednesday_morning = monday + timedelta(days=2, hours=10)
        row = _book_with_a_loan(db, admin["user"]["id"], title="Out", due=monday + timedelta(hours=18))
        row.loaned_at = monday - timedelta(days=7)

        lending.give_back(
            db, row, wednesday_morning, LoanDoor.DESK, back=monday, by_user_id=admin["user"]["id"]
        )

        hours = {(row.measure, row.weekday, row.hour) for row in db.query(TallyHour)}
        assert (self._counted(db), hours) == ({"returned": 1, "loan_days": 7}, {("returned", 3, 10)})

    def test_a_renewal_by_staff_is_logged_with_its_due_dates_and_no_patron(self, db, admin):
        due = datetime(2026, 3, 2, 12, 0)
        row = _book_with_a_loan(db, admin["user"]["id"], title="Out", due=due)
        row.loaned_to_name, row.loaned_to_patron_id = None, _a_patron(db)

        lending.extend(
            db,
            row,
            due,
            14,
            2,
            as_is,
            wanted=False,
            wait=None,
            door=LoanDoor.DESK,
            by_user_id=admin["user"]["id"],
        )

        got = db.query(StaffActionEntry).one()
        assert (got.action, got.loan_id, got.patron_id, got.by_user_id, got.before, got.after) == (
            StaffAction.LOAN_RENEWED,
            row.id,
            None,
            admin["user"]["id"],
            "2026-03-02T12:00:00Z",
            "2026-03-16T12:00:00Z",
        )

    def test_a_patrons_own_renewal_is_not_in_the_staff_log(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Out", due=now() + timedelta(days=2))

        lending.extend(
            db, row, now(), 14, 2, as_is, wanted=False, wait=None, door=LoanDoor.SELF_SERVICE, by_user_id=None
        )

        assert (row.renewals, db.query(StaffActionEntry).count()) == (1, 0)

    def test_a_return_is_logged_by_who_took_it_back_naming_the_loan_and_no_patron(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Out", due=now() + timedelta(days=4))
        row.loaned_to_name, row.loaned_to_patron_id = None, _a_patron(db)

        lending.give_back(db, row, now(), LoanDoor.DESK, by_user_id=admin["user"]["id"])

        logged = db.query(StaffActionEntry).one()
        assert (logged.action, logged.loan_id, logged.patron_id, logged.by_user_id) == (
            StaffAction.LOAN_RETURNED,
            row.id,
            None,
            admin["user"]["id"],
        )

    def test_close_alone_counts_nothing(self, db, admin):
        """`close_as_lost` closes a loan through it, and that is no return."""
        row = _book_with_a_loan(db, admin["user"]["id"], title="Out")

        lending.close(row, now())

        assert self._counted(db) == {}


class TestTheLossesCounted:
    """`lose`, `find`, `claim`, `withdraw_claim` and the return of a claimed
    loan each count once (LOS1 to LOS3)."""

    def test_lose_counts_the_copy_lost(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Gone")

        lending.lose(db, row.book, now())

        assert _tallied(db) == {("lost", "not_on_loan"): 1}

    def test_lose_on_a_loan_declared_lost_counts_it_declared(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Gone")
        lending.close_as_lost(row, now(), admin["user"]["id"])

        lending.lose(db, row.book, now(), row)

        assert _tallied(db) == {("lost", "declared"): 1}

    def test_lose_on_a_claimed_loan_declared_lost_also_ends_its_claim_as_lost(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Gone")
        lending.claim(db, row, now(), admin["user"]["id"])
        lending.close_as_lost(row, now(), None)

        lending.lose(db, row.book, now(), row)

        assert _measures(db) == {"claimed": 1, "lost": 1, "claim_lost": 1}

    def test_lose_on_a_loan_not_closed_as_lost_raises_and_counts_nothing(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Out")

        with pytest.raises(ValueError, match="not closed as lost"):
            lending.lose(db, row.book, now(), row)

        assert (row.book.ownership == OwnershipStatus.LOST, _measures(db)) == (False, {})

    def test_find_counts_the_copy_found_and_not_added(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Gone")
        lending.lose(db, row.book, now())

        lending.find(db, row.book, now())

        assert _measures(db) == {"lost": 1, "found": 1}

    def test_a_lose_of_a_copy_another_request_moved_raises_and_counts_nothing(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Gone")
        _ownership_moved_behind(db, row.book, OwnershipStatus.NOT_OWNED)

        with pytest.raises(lending.OwnershipMoved):
            lending.lose(db, row.book, now())

        assert _measures(db) == {}

    def test_a_find_of_a_copy_another_request_found_raises_and_counts_nothing(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Gone")
        lending.lose(db, row.book, now())
        _ownership_moved_behind(db, row.book, OwnershipStatus.OWNED)

        with pytest.raises(lending.OwnershipMoved):
            lending.find(db, row.book, now())

        assert _measures(db) == {"lost": 1}

    def test_claim_counts_the_claim(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Out")

        lending.claim(db, row, now(), admin["user"]["id"])

        assert _measures(db) == {"claimed": 1}

    def test_a_second_claim_raises_and_counts_once(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Out")
        lending.claim(db, row, now(), admin["user"]["id"])

        with pytest.raises(lending.ClaimRefused):
            lending.claim(db, row, now(), admin["user"]["id"])

        assert _measures(db) == {"claimed": 1}

    def test_withdraw_claim_counts_the_claim_withdrawn(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Out")
        lending.claim(db, row, now(), admin["user"]["id"])

        lending.withdraw_claim(db, row, now())

        assert _measures(db) == {"claimed": 1, "claim_withdrawn": 1}

    def test_give_back_of_a_claimed_loan_counts_the_claim_returned(self, db, admin):
        row = _book_with_a_loan(db, admin["user"]["id"], title="Out", due=now() + timedelta(days=4))
        lending.claim(db, row, now(), admin["user"]["id"])

        lending.give_back(db, row, now(), LoanDoor.DESK, by_user_id=admin["user"]["id"])

        assert _measures(db)["claim_returned"] == 1


class TestCapture:
    """`capture`: a copy coming in is put aside for the first in its title's queue (design, section 2)."""

    @pytest.fixture
    def title(self, db, admin) -> tuple[int, list[int]]:
        """A title of two held copies, both lent out."""
        owner = admin["user"]["id"]
        instance_id, copies = _a_title(db, owner, copies=2)
        _lent_out(db, owner, copies)
        return instance_id, copies

    @staticmethod
    def _back(db, book_id: int) -> Book:
        """Return the copy's open loan, as a return route does before it captures."""
        db.query(Loan).filter(Loan.book_id == book_id, Loan.returned_at.is_(None)).one().returned_at = now()
        return db.get(Book, book_id)

    def test_a_hold_a_return_fills_is_logged_on_commit_by_its_ids(self, db, title):
        instance_id, copies = title
        hold = _waiting_hold(db, instance_id, _a_patron(db), now() - timedelta(hours=1))
        with rendered_records() as records:
            pickup = lending.capture(db, self._back(db, copies[0]), now(), library_today=now().date())
            written_before = list(records)
            db.commit()
        assert pickup is not None
        filled = [
            (r["hold_id"], r["pickup_id"], r["book_id"]) for r in records if r["event"] == "hold.filled"
        ]
        assert (written_before, filled) == ([], [(hold.id, pickup.id, copies[0])])

    def test_a_return_files_a_requested_pickup_for_the_first_in_line_and_none_for_the_second(self, db, title):
        from enums import HoldState, PickupSource

        instance_id, copies = title
        first = _waiting_hold(db, instance_id, _a_patron(db, "C1"), now() - timedelta(hours=2))
        second = _waiting_hold(db, instance_id, _a_patron(db, "C2"), now() - timedelta(hours=1))
        pickup = lending.capture(db, self._back(db, copies[0]), now(), library_today=now().date())
        db.commit()
        assert pickup is not None
        assert (pickup.book_id, pickup.loaned_to_patron_id, pickup.state, pickup.source) == (
            copies[0],
            first.patron_id,
            PickupState.REQUESTED,
            PickupSource.HOLD,
        )
        db.refresh(first)
        db.refresh(second)
        assert (first.state, first.pickup_id, second.state) == (
            HoldState.FILLED,
            pickup.id,
            HoldState.WAITING,
        )
        assert db.query(Pickup).count() == 1

    def test_two_copies_coming_back_fill_two_different_holds(self, db, title):
        instance_id, copies = title
        first = _waiting_hold(db, instance_id, _a_patron(db, "C1"), now() - timedelta(hours=2))
        second = _waiting_hold(db, instance_id, _a_patron(db, "C2"), now() - timedelta(hours=1))
        one = lending.capture(db, self._back(db, copies[0]), now(), library_today=now().date())
        two = lending.capture(db, self._back(db, copies[1]), now(), library_today=now().date())
        db.commit()
        assert one is not None
        assert two is not None
        assert {one.loaned_to_patron_id, two.loaned_to_patron_id} == {first.patron_id, second.patron_id}

    def test_a_hold_another_return_filled_meanwhile_is_passed_for_the_next(self, db, title, monkeypatch):
        """The compare and set: this return read the first in line as waiting
        before another return's commit filled it, so its claim matches no row."""
        from sqlalchemy import select, update

        from enums import HoldState

        instance_id, copies = title
        first = _waiting_hold(db, instance_id, _a_patron(db, "C1"), now() - timedelta(hours=2))
        second = _waiting_hold(db, instance_id, _a_patron(db, "C2"), now() - timedelta(hours=1))
        db.execute(update(Hold).where(Hold.id == first.id).values(state=HoldState.FILLED, closed_at=now()))
        stale = select(Hold).where(Hold.instance_id == instance_id).order_by(Hold.placed_at, Hold.id)
        monkeypatch.setattr(lending, "_next_in_line", lambda *_: stale)
        pickup = lending.capture(db, self._back(db, copies[0]), now(), library_today=now().date())
        assert pickup is not None
        assert pickup.loaned_to_patron_id == second.patron_id

    def test_a_copy_still_out_captures_nothing(self, db, title):
        instance_id, copies = title
        _waiting_hold(db, instance_id, _a_patron(db), now())
        assert lending.capture(db, db.get(Book, copies[0]), now(), library_today=now().date()) is None
        assert db.query(Pickup).count() == 0

    @pytest.mark.parametrize("change", ["private", "restricted", "trashed", "approval", "ebook"])
    def test_a_copy_no_pickup_may_bind_captures_nothing(self, db, title, change):
        from enums import CollectionAccess, HoldState
        from models import Collection

        instance_id, copies = title
        hold = _waiting_hold(db, instance_id, _a_patron(db), now())
        book = self._back(db, copies[0])
        if change == "private":
            book.is_private = True
        elif change == "trashed":
            book.deleted_at = now()
        elif change == "ebook":
            book.format = BookFormat.EBOOK
        else:
            shelf = Collection(name=change, access=CollectionAccess(change))
            db.add(shelf)
            db.flush()
            book.collection_id = shelf.id
        db.commit()
        db.refresh(book)
        assert lending.capture(db, book, now(), library_today=now().date()) is None
        db.refresh(hold)
        assert (hold.state, db.query(Pickup).count()) == (HoldState.WAITING, 0)

    def test_a_suspended_hold_is_skipped_and_keeps_its_place(self, db, title):
        instance_id, copies = title
        away = _waiting_hold(
            db,
            instance_id,
            _a_patron(db, "C1"),
            now() - timedelta(hours=2),
            suspended_until=(now() + timedelta(days=3)).date(),
        )
        here = _waiting_hold(db, instance_id, _a_patron(db, "C2"), now() - timedelta(hours=1))
        pickup = lending.capture(db, self._back(db, copies[0]), now(), library_today=now().date())
        assert pickup is not None
        assert pickup.loaned_to_patron_id == here.patron_id
        assert lending.positions(db, [away.id], now()) == {away.id: 1}

    def test_a_hold_whose_suspension_ends_today_is_taken(self, db, title):
        instance_id, copies = title
        back = _waiting_hold(db, instance_id, _a_patron(db), now(), suspended_until=now().date())
        pickup = lending.capture(db, self._back(db, copies[0]), now(), library_today=now().date())
        assert pickup is not None
        assert pickup.loaned_to_patron_id == back.patron_id

    def test_a_patron_whose_card_expired_is_skipped_and_keeps_their_place(self, db, title):
        from models import Patron

        instance_id, copies = title
        lapsed = _waiting_hold(db, instance_id, _a_patron(db, "C1"), now() - timedelta(hours=2))
        db.get(Patron, lapsed.patron_id).expires_on = (now() - timedelta(days=1)).date()
        here = _waiting_hold(db, instance_id, _a_patron(db, "C2"), now() - timedelta(hours=1))
        pickup = lending.capture(db, self._back(db, copies[0]), now(), library_today=now().date())
        assert pickup is not None
        assert pickup.loaned_to_patron_id == here.patron_id
        assert lending.positions(db, [lapsed.id], now()) == {lapsed.id: 1}

    @staticmethod
    def _blocked(db, patron_id: int, **stamp) -> None:
        """A manual block on the patron, with no last day unless `stamp` gives one; `stamp` may lift it."""
        from enums import PatronBlockKind
        from models import PatronBlock

        db.add(
            PatronBlock(
                patron_id=patron_id,
                kind=PatronBlockKind.MANUAL,
                reason="Damaged two books",
                placed_at=now() - timedelta(days=1),
                **stamp,
            )
        )
        db.commit()

    def test_a_patron_a_block_holds_is_skipped_and_keeps_their_place(self, db, title):
        """Q408: the desk would refuse the collection, so the copy goes to the next in line."""
        instance_id, copies = title
        blocked = _waiting_hold(db, instance_id, _a_patron(db, "C1"), now() - timedelta(hours=2))
        self._blocked(db, blocked.patron_id)
        here = _waiting_hold(db, instance_id, _a_patron(db, "C2"), now() - timedelta(hours=1))
        pickup = lending.capture(db, self._back(db, copies[0]), now(), library_today=now().date())
        assert pickup is not None
        assert pickup.loaned_to_patron_id == here.patron_id
        assert lending.positions(db, [blocked.id], now()) == {blocked.id: 1}

    def test_a_patron_whose_block_was_lifted_is_taken(self, db, title):
        instance_id, copies = title
        hold = _waiting_hold(db, instance_id, _a_patron(db), now())
        self._blocked(db, hold.patron_id, lifted_at=now() - timedelta(hours=1))
        pickup = lending.capture(db, self._back(db, copies[0]), now(), library_today=now().date())
        assert pickup is not None
        assert pickup.loaned_to_patron_id == hold.patron_id

    def test_a_patron_whose_block_ended_yesterday_is_taken(self, db, title):
        instance_id, copies = title
        hold = _waiting_hold(db, instance_id, _a_patron(db), now())
        self._blocked(db, hold.patron_id, ends_on=now().date() - timedelta(days=1))
        pickup = lending.capture(db, self._back(db, copies[0]), now(), library_today=now().date())
        assert pickup is not None
        assert pickup.loaned_to_patron_id == hold.patron_id

    def test_a_patron_whose_block_ends_today_is_skipped(self, db, title):
        """A block holds through its last day, as the desk's `circulation.block_holds` reads it."""
        instance_id, copies = title
        blocked = _waiting_hold(db, instance_id, _a_patron(db, "C1"), now() - timedelta(hours=2))
        self._blocked(db, blocked.patron_id, ends_on=now().date())
        here = _waiting_hold(db, instance_id, _a_patron(db, "C2"), now() - timedelta(hours=1))
        pickup = lending.capture(db, self._back(db, copies[0]), now(), library_today=now().date())
        assert pickup is not None
        assert pickup.loaned_to_patron_id == here.patron_id

    def test_a_patron_whose_card_runs_to_today_is_taken(self, db, title):
        from models import Patron

        instance_id, copies = title
        hold = _waiting_hold(db, instance_id, _a_patron(db), now())
        db.get(Patron, hold.patron_id).expires_on = now().date()
        pickup = lending.capture(db, self._back(db, copies[0]), now(), library_today=now().date())
        assert pickup is not None
        assert pickup.loaned_to_patron_id == hold.patron_id

    def test_a_card_that_ran_out_yesterday_where_the_library_is_is_skipped_on_the_utc_day_it_runs_to(
        self, db, title
    ):
        """East of UTC the library's date is a day ahead; the desk refuses the card on that date."""
        from models import Patron

        instance_id, copies = title
        hold = _waiting_hold(db, instance_id, _a_patron(db), now())
        db.get(Patron, hold.patron_id).expires_on = now().date()
        ahead = now().date() + timedelta(days=1)
        assert lending.capture(db, self._back(db, copies[0]), now(), library_today=ahead) is None


class TestWanted:
    """`wanted`: whether a renewal of this copy is refused for the queue."""

    def test_a_copy_of_a_title_with_a_capturable_hold_is_wanted(self, db, admin):
        owner = admin["user"]["id"]
        instance_id, copies = _a_title(db, owner)
        _lent_out(db, owner, copies)
        _waiting_hold(db, instance_id, _a_patron(db), now())
        assert lending.wanted(db, db.get(Book, copies[0]), now(), library_today=now().date())

    @pytest.mark.parametrize("column", ["suspended_until", "expired_card"])
    def test_a_title_whose_only_hold_capture_skips_is_not_wanted(self, db, admin, column):
        from models import Patron

        owner = admin["user"]["id"]
        instance_id, copies = _a_title(db, owner)
        _lent_out(db, owner, copies)
        later = (now() + timedelta(days=3)).date()
        hold = _waiting_hold(
            db,
            instance_id,
            _a_patron(db),
            now(),
            **({"suspended_until": later} if column != "expired_card" else {}),
        )
        if column == "expired_card":
            db.get(Patron, hold.patron_id).expires_on = (now() - timedelta(days=1)).date()
            db.commit()
        assert not lending.wanted(db, db.get(Book, copies[0]), now(), library_today=now().date())

    def test_a_private_copy_of_a_held_title_is_not_wanted(self, db, admin):
        owner = admin["user"]["id"]
        instance_id, copies = _a_title(db, owner, copies=2)
        _lent_out(db, owner, copies)
        _waiting_hold(db, instance_id, _a_patron(db), now())
        db.get(Book, copies[1]).is_private = True
        db.commit()
        assert not lending.wanted(db, db.get(Book, copies[1]), now(), library_today=now().date())


class TestFilling:
    """`fillable_holds` and `fill`: a copy that came in by no return (design, section 2)."""

    @pytest.fixture
    def held(self, db, admin) -> tuple[Hold, int]:
        """A waiting hold on a title whose one copy is out, then a new copy catalogued."""
        owner = admin["user"]["id"]
        instance_id, copies = _a_title(db, owner)
        _lent_out(db, owner, copies)
        hold = _waiting_hold(db, instance_id, _a_patron(db), now())
        new = Book(instance_id=instance_id, added_by_user_id=owner)
        db.add(new)
        db.commit()
        return hold, new.id

    def test_a_new_copy_of_a_held_title_lists_the_hold_as_fillable(self, db, held):
        hold, new = held
        [fillable] = lending.fillable_holds(db, now(), library_today=now().date())
        assert (fillable.hold.id, fillable.copy.id) == (hold.id, new)

    def test_a_title_with_no_copy_in_is_not_fillable(self, db, admin):
        owner = admin["user"]["id"]
        instance_id, copies = _a_title(db, owner)
        _lent_out(db, owner, copies)
        _waiting_hold(db, instance_id, _a_patron(db), now())
        assert lending.fillable_holds(db, now(), library_today=now().date()) == []

    def test_fill_puts_the_new_copy_aside_once(self, db, held):
        from enums import HoldState

        hold, new = held
        pickup = lending.fill(db, hold, now(), library_today=now().date())
        db.commit()
        assert (pickup.book_id, pickup.loaned_to_patron_id, hold.state) == (
            new,
            hold.patron_id,
            HoldState.FILLED,
        )
        with pytest.raises(lending.HoldRefused) as refused:
            lending.fill(db, hold, now(), library_today=now().date())
        assert refused.value.code == lending.NOT_WAITING
        assert db.query(Pickup).count() == 1
        assert lending.fillable_holds(db, now(), library_today=now().date()) == []

    def test_fill_with_no_copy_in_is_refused_nothing_in(self, db, admin):
        owner = admin["user"]["id"]
        instance_id, copies = _a_title(db, owner)
        _lent_out(db, owner, copies)
        hold = _waiting_hold(db, instance_id, _a_patron(db), now())
        with pytest.raises(lending.HoldRefused) as refused:
            lending.fill(db, hold, now(), library_today=now().date())
        assert refused.value.code == lending.NOTHING_IN

    def test_fill_of_a_hold_past_its_date_is_refused_and_writes_nothing(self, db, held):
        """Nothing is stored before capture holds the copy, which a return holds first."""
        from enums import HoldState

        hold, _ = held
        hold.not_wanted_after = (now() - timedelta(days=1)).date()
        db.commit()
        with pytest.raises(lending.HoldRefused) as refused:
            lending.fill(db, hold, now(), library_today=now().date())
        assert refused.value.code == lending.NOT_WAITING
        db.refresh(hold)
        assert hold.state == HoldState.WAITING


def _filled_by(db, pickup: Pickup, placed_at: datetime) -> Hold:
    """A hold that `pickup` filled, placed at `placed_at`, for the pickup's own patron."""
    from enums import HoldState

    book = db.get(Book, pickup.book_id)
    assert pickup.loaned_to_patron_id is not None
    return _waiting_hold(
        db,
        book.instance_id,
        pickup.loaned_to_patron_id,
        placed_at,
        state=HoldState.FILLED,
        closed_at=now(),
        pickup_id=pickup.id,
    )


def _moved_behind(db, pickup: Pickup, state: PickupState, **columns) -> None:
    """Another member's write: the row moves while this session still holds it as it was."""
    from sqlalchemy import update

    db.execute(
        update(Pickup)
        .where(Pickup.id == pickup.id)
        .values(state=state, **columns)
        .execution_options(synchronize_session=False)
    )


class TestTheInboxVerbs:
    """Ticket 825 devices phase 4: each verb moves one state, and refuses a row another member moved first."""

    @pytest.fixture
    def copy(self, db, admin) -> int:
        return _a_copy(db, admin["user"]["id"])

    def test_fetch_marks_a_requested_pickup_as_being_fetched(self, db, copy):
        pickup = a_pickup(db, copy)
        lending.fetch(db, pickup)
        assert pickup.state == PickupState.FETCHING

    def test_a_fetch_another_member_started_first_is_refused(self, db, copy):
        pickup = a_pickup(db, copy)
        _moved_behind(db, pickup, PickupState.FETCHING)
        with pytest.raises(lending.PickupRefused) as refused:
            lending.fetch(db, pickup)
        assert refused.value.code == lending.NOT_TO_FETCH

    @pytest.mark.parametrize("state", [PickupState.REQUESTED, PickupState.FETCHING], ids=str)
    def test_make_ready_puts_a_pickup_on_the_counter_until_its_date(self, db, copy, state):
        pickup = a_pickup(db, copy, state)
        until = now() + timedelta(days=7)
        lending.make_ready(db, pickup, now(), until)
        assert (pickup.state, pickup.expires_at) == (PickupState.READY, until)
        assert pickup.ready_at is not None

    def test_make_ready_is_logged_on_commit_by_the_pickup(self, db, copy):
        pickup = a_pickup(db, copy)
        with rendered_records() as records:
            lending.make_ready(db, pickup, now(), now() + timedelta(days=7))
            written_before = list(records)
            db.commit()
        ready = [r["pickup_id"] for r in records if r["event"] == "pickup.ready"]
        assert (written_before, ready) == ([], [pickup.id])

    def test_make_ready_of_a_pickup_already_on_the_counter_is_refused(self, db, copy):
        pickup = a_pickup(db, copy)
        _moved_behind(db, pickup, PickupState.READY, expires_at=now() + timedelta(days=7))
        with pytest.raises(lending.PickupRefused) as refused:
            lending.make_ready(db, pickup, now(), now() + timedelta(days=7))
        assert refused.value.code == lending.NOT_TO_FETCH

    def test_cancel_closes_a_live_pickup_and_leaves_the_hold_it_filled_filled(self, db, admin, copy):
        from enums import HoldState

        pickup = a_pickup(db, copy, patron_id=_a_patron(db))
        hold = _filled_by(db, pickup, now() - timedelta(days=3))
        lending.cancel_pickup(db, pickup, now(), admin["user"]["id"])
        db.refresh(hold)
        assert (pickup.state, pickup.closed_by_user_id, hold.state) == (
            PickupState.CANCELLED,
            admin["user"]["id"],
            HoldState.FILLED,
        )

    def test_cancel_of_a_ready_pickup_past_its_date_is_refused_as_closed(self, db, admin, copy):
        """Its lapse is stored first, so it is not cancelled after it lapsed."""
        pickup = a_pickup(db, copy, PickupState.READY, expires_at=a_minute_ago())
        with pytest.raises(lending.PickupRefused) as refused:
            lending.cancel_pickup(db, pickup, now(), admin["user"]["id"])
        assert refused.value.code == lending.NOT_LIVE
        db.refresh(pickup)
        assert pickup.state == PickupState.LAPSED

    def test_not_found_closes_a_pickup_being_fetched(self, db, admin, copy):
        pickup = a_pickup(db, copy, PickupState.FETCHING)
        lending.not_found(db, pickup, now(), admin["user"]["id"])
        assert (pickup.state, pickup.closed_by_user_id) == (PickupState.NOT_FOUND, admin["user"]["id"])

    def test_not_found_is_logged_on_commit_by_the_pickup(self, db, admin, copy):
        pickup = a_pickup(db, copy, PickupState.FETCHING)
        with rendered_records() as records:
            lending.not_found(db, pickup, now(), admin["user"]["id"])
            written_before = list(records)
            db.commit()
        closed = [r["pickup_id"] for r in records if r["event"] == "pickup.not_found"]
        assert (written_before, closed) == ([], [pickup.id])

    def test_not_found_on_the_counter_is_refused(self, db, admin, copy):
        pickup = a_pickup(db, copy, PickupState.READY)
        with pytest.raises(lending.PickupRefused) as refused:
            lending.not_found(db, pickup, now(), admin["user"]["id"])
        assert refused.value.code == lending.NOT_TO_FETCH

    def test_pass_on_files_the_same_borrower_on_another_copy_and_repoints_its_hold(self, db, admin):
        _instance_id, (first, second) = _a_title(db, admin["user"]["id"], copies=2)
        closed = a_pickup(db, first, patron_id=_a_patron(db))
        hold = _filled_by(db, closed, now() - timedelta(days=1))
        lending.not_found(db, closed, now(), admin["user"]["id"])
        passed = lending.pass_on(db, closed, second, now())
        db.commit()
        db.refresh(hold)
        assert passed is not None
        assert (passed.book_id, passed.loaned_to_patron_id, passed.requested_at, passed.state) == (
            second,
            closed.loaned_to_patron_id,
            closed.requested_at,
            PickupState.REQUESTED,
        )
        assert hold.pickup_id == passed.id

    def test_pass_on_to_a_copy_out_files_nothing(self, db, admin):
        owner = admin["user"]["id"]
        _, (first, second) = _a_title(db, owner, copies=2)
        _lent_out(db, owner, [second])
        closed = a_pickup(db, first)
        lending.not_found(db, closed, now(), owner)
        assert lending.pass_on(db, closed, second, now()) is None
        assert db.query(Pickup).filter(Pickup.book_id == second).count() == 0

    def test_release_hold_returns_a_filled_hold_to_waiting_at_its_place(self, db, admin, copy):
        from enums import HoldState

        placed = now() - timedelta(days=5)
        pickup = a_pickup(db, copy, patron_id=_a_patron(db))
        hold = _filled_by(db, pickup, placed)
        lending.not_found(db, pickup, now(), admin["user"]["id"])
        lending.release_hold(db, [pickup], now())
        db.commit()
        db.refresh(hold)
        assert (hold.state, hold.closed_at, hold.pickup_id, hold.placed_at) == (
            HoldState.WAITING,
            None,
            None,
            placed,
        )

    @pytest.mark.parametrize("closed_as", ["cancelled", "expired"])
    def test_release_hold_leaves_a_hold_that_is_not_filled_closed(self, db, admin, copy, closed_as):
        from enums import HoldState

        pickup = a_pickup(db, copy, patron_id=_a_patron(db))
        hold = _waiting_hold(
            db,
            db.get(Book, pickup.book_id).instance_id,
            pickup.loaned_to_patron_id,
            now() - timedelta(days=5),
            state=HoldState(closed_as),
            closed_at=now(),
            pickup_id=pickup.id,
        )
        lending.not_found(db, pickup, now(), admin["user"]["id"])
        assert lending.release_hold(db, [pickup], now()) == []
        db.commit()
        db.refresh(hold)
        assert (hold.state, hold.pickup_id) == (HoldState(closed_as), pickup.id)

    @pytest.mark.parametrize("closing", [PickupState.CANCELLED, PickupState.LAPSED], ids=str)
    def test_put_back_closes_the_task_of_a_copy_that_reached_the_counter(self, db, copy, closing):
        pickup = a_pickup(db, copy, closing)
        pickup.ready_at = now() - timedelta(days=8)
        db.commit()
        lending.put_back(db, pickup, now())
        assert pickup.put_back_at is not None

    def test_put_back_twice_is_refused(self, db, copy):
        pickup = a_pickup(db, copy, PickupState.CANCELLED)
        pickup.ready_at = now() - timedelta(days=1)
        db.commit()
        lending.put_back(db, pickup, now())
        with pytest.raises(lending.PickupRefused) as refused:
            lending.put_back(db, pickup, now())
        assert refused.value.code == lending.NOTHING_TO_PUT_BACK

    def test_put_back_of_a_copy_never_on_the_counter_is_refused(self, db, copy):
        pickup = a_pickup(db, copy, PickupState.CANCELLED)
        with pytest.raises(lending.PickupRefused) as refused:
            lending.put_back(db, pickup, now())
        assert refused.value.code == lending.NOTHING_TO_PUT_BACK

    def test_put_back_of_a_copy_lent_again_is_refused(self, db, admin, copy):
        pickup = a_pickup(db, copy, PickupState.CANCELLED)
        pickup.ready_at = now() - timedelta(days=1)
        db.commit()
        _lent_out(db, admin["user"]["id"], [copy])
        with pytest.raises(lending.PickupRefused) as refused:
            lending.put_back(db, pickup, now())
        assert refused.value.code == lending.NOTHING_TO_PUT_BACK


class TestTheInboxLists:
    """`inbox` and `inbox_counts`: three lists, read through the caller's Shelf."""

    @staticmethod
    def _ids(db, viewer: int, tab, sort=None) -> list[int]:
        from enums import InboxSort

        rows = lending.inbox(Shelf.seen_by(db, viewer), tab, sort or InboxSort.SHELF, now())
        return [row.pickup.id for row in rows]

    @staticmethod
    def _shelved(db, owner: int, location: str, **columns) -> int:
        book = Book(title="Held", added_by_user_id=owner, location=location, **columns)
        db.add(book)
        db.commit()
        return book.id

    def test_each_pickup_stands_on_its_own_list(self, db, admin):
        from enums import InboxTab

        owner = admin["user"]["id"]
        fetching = a_pickup(db, self._shelved(db, owner, "A"), PickupState.FETCHING)
        ready = a_pickup(db, self._shelved(db, owner, "B"), PickupState.READY)
        lapsed = a_pickup(db, self._shelved(db, owner, "C"), PickupState.READY, expires_at=a_minute_ago())
        lapsed.ready_at = now() - timedelta(days=7)
        db.commit()
        assert [self._ids(db, owner, tab) for tab in InboxTab] == [[fetching.id], [ready.id], [lapsed.id]]
        assert lending.inbox_counts(Shelf.seen_by(db, owner), now()) == dict.fromkeys(InboxTab, 1)

    def test_a_copy_lent_again_leaves_to_put_back(self, db, admin):
        from enums import InboxTab

        owner = admin["user"]["id"]
        copy = self._shelved(db, owner, "A")
        cancelled = a_pickup(db, copy, PickupState.CANCELLED)
        cancelled.ready_at = now() - timedelta(days=1)
        db.commit()
        _lent_out(db, owner, [copy])
        assert self._ids(db, owner, InboxTab.TO_PUT_BACK) == []

    @staticmethod
    def _lapsed_on(db, copy: int) -> None:
        """A ready pickup past its date that reached the counter: without `ready_at` it waits on no list."""
        lapsed = a_pickup(
            db, copy, PickupState.READY, patron_id=_a_patron(db, "LAPSED"), expires_at=a_minute_ago()
        )
        lapsed.ready_at = now() - timedelta(days=7)
        db.commit()

    def test_a_lapsed_copy_lent_and_returned_has_nothing_to_put_back(self, db, admin):
        from enums import InboxTab, LoanDoor

        owner = admin["user"]["id"]
        copy = self._shelved(db, owner, "A")
        self._lapsed_on(db, copy)
        lent = Loan(book_id=copy, loaned_to_name="Ann", loaned_by_user_id=owner)
        lending.issue(db, lent, LoanDoor.DESK, now())
        lending.close(lent, now())
        db.commit()
        assert self._ids(db, owner, InboxTab.TO_PUT_BACK) == []

    def test_a_lapsed_copy_requested_again_has_nothing_to_put_back_once_that_closes(self, db, admin):
        from enums import InboxTab

        owner = admin["user"]["id"]
        copy = self._shelved(db, owner, "A")
        self._lapsed_on(db, copy)
        again = lending.put_aside_for_patron(db, copy, _a_patron(db, "AGAIN"), now())
        assert again is not None
        lending.cancel_pickup(db, again, now(), owner)
        db.commit()
        assert self._ids(db, owner, InboxTab.TO_PUT_BACK) == []

    def test_a_lapsed_copy_a_hold_takes_has_nothing_to_put_back_once_that_closes(self, db, admin):
        from enums import InboxTab

        owner = admin["user"]["id"]
        instance_id, [copy] = _a_title(db, owner)
        self._lapsed_on(db, copy)
        hold = _waiting_hold(db, instance_id, _a_patron(db, "HOLD"), now() - timedelta(days=1))
        taken = lending.fill(db, hold, now(), library_today=now().date())
        lending.cancel_pickup(db, taken, now(), owner)
        db.commit()
        assert self._ids(db, owner, InboxTab.TO_PUT_BACK) == []

    def test_another_members_private_copy_is_neither_listed_nor_counted(self, db, admin, member):
        from enums import InboxTab

        a_pickup(db, self._shelved(db, admin["user"]["id"], "A", is_private=True))
        viewer = member["user"]["id"]
        assert self._ids(db, viewer, InboxTab.TO_FETCH) == []
        assert lending.inbox_counts(Shelf.seen_by(db, viewer), now())[InboxTab.TO_FETCH] == 0

    def test_a_copy_in_the_bin_is_not_listed(self, db, admin):
        from enums import InboxTab

        owner = admin["user"]["id"]
        a_pickup(db, self._shelved(db, owner, "A", deleted_at=now()))
        assert self._ids(db, owner, InboxTab.TO_FETCH) == []

    def test_the_shelf_sort_walks_the_locations(self, db, admin):
        from enums import InboxTab

        owner = admin["user"]["id"]
        later = a_pickup(db, self._shelved(db, owner, "B"))
        first = a_pickup(db, self._shelved(db, owner, "A"))
        assert self._ids(db, owner, InboxTab.TO_FETCH) == [first.id, later.id]

    def test_the_surname_sort_reads_patrons_and_typed_names_together(self, db, admin):
        from enums import InboxSort, InboxTab
        from models import Patron

        owner = admin["user"]["id"]
        zeller = Patron(card_number="Z1", surname="Zeller", given_names="Ann")
        db.add(zeller)
        db.commit()
        last = a_pickup(db, self._shelved(db, owner, "A"), PickupState.READY, patron_id=zeller.id)
        kim = a_pickup(db, self._shelved(db, owner, "B"), PickupState.READY)
        assert self._ids(db, owner, InboxTab.ON_THE_COUNTER, InboxSort.SURNAME) == [kim.id, last.id]


# ── Pickups and holds counted (ticket 898 A13) ────────────────────────────────


def _tallied(db) -> dict[tuple[str, str], int]:
    """Every month count written, by measure and detail, summed over the other dimensions."""
    counted: dict[tuple[str, str], int] = {}
    for row in db.query(TallyMonth):
        key = (row.measure, row.detail)
        counted[key] = counted.get(key, 0) + row.value
    return counted


def _ownership_moved_behind(db, book: Book, to: OwnershipStatus) -> None:
    """Another request's move: the row changes while this session still holds the copy as it was."""
    from sqlalchemy import update

    db.execute(
        update(Book)
        .where(Book.id == book.id)
        .values(ownership=to)
        .execution_options(synchronize_session=False)
    )


def _measures(db) -> dict[str, int]:
    """Every month count written, by measure alone."""
    counted: dict[str, int] = {}
    for (measure, _), value in _tallied(db).items():
        counted[measure] = counted.get(measure, 0) + value
    return counted


def _filed_at(db, book_id: int, requested_at: datetime, **columns) -> Pickup:
    """A live pickup of `book_id` asked for at `requested_at`, for the name "Kim"."""
    from enums import PickupSource

    row = Pickup(
        book_id=book_id, loaned_to_name="Kim", source=PickupSource.DESK, requested_at=requested_at, **columns
    )
    db.add(row)
    db.commit()
    return row


class TestThePickupsCounted:
    """Each pickup verb counts its event once, on the copy (design REQ2 to REQ4)."""

    def test_a_copy_put_aside_for_a_patron_is_counted_filed_at_the_patron_door(self, db, admin):
        copy = _a_copy(db, admin["user"]["id"])
        lending.put_aside_for_patron(db, copy, _a_patron(db), now())
        assert _tallied(db) == {("pickup_filed", "patron"): 1}

    def test_an_approved_request_is_counted_filed_at_the_approval_door(self, db, admin):
        owner = admin["user"]["id"]
        asked = LoanRequest(
            book_id=_a_copy(db, owner),
            requested_by_user_id=owner,
            loaned_to_name="Kim",
            status=LoanRequestStatus.APPROVED,
            decided_by_user_id=owner,
            decided_at=now(),
        )
        db.add(asked)
        db.commit()
        lending.file_pickup(db, asked, now(), None)
        assert _tallied(db) == {("pickup_filed", "approval"): 1}

    def test_a_copy_out_put_aside_for_nobody_counts_nothing(self, db, admin):
        owner = admin["user"]["id"]
        copy = _a_copy(db, owner)
        _lent_out(db, owner, [copy])
        assert lending.put_aside_for_patron(db, copy, _a_patron(db), now()) is None
        assert _tallied(db) == {}

    def test_a_pickup_passed_on_to_another_copy_is_not_counted_filed_again(self, db, admin):
        owner = admin["user"]["id"]
        _, (first, second) = _a_title(db, owner, copies=2)
        closed = a_pickup(db, first)
        lending.not_found(db, closed, now(), owner)
        lending.pass_on(db, closed, second, now())
        assert _tallied(db) == {("pickup_not_found", ""): 1}

    def test_make_ready_counts_the_copy_ready_and_the_minutes_since_it_was_asked_for(self, db, admin):
        moment = now()
        pickup = _filed_at(db, _a_copy(db, admin["user"]["id"]), moment - timedelta(minutes=90, seconds=30))
        lending.make_ready(db, pickup, moment, moment + timedelta(days=7))
        assert _measures(db) == {"pickup_ready": 1, "fetch_minutes": 90}

    def test_a_copy_collected_from_the_counter_counts_the_minutes_it_stood_there(self, db, admin):
        owner = admin["user"]["id"]
        moment = now()
        copy = _a_copy(db, owner)
        pickup = _filed_at(
            db,
            copy,
            moment - timedelta(hours=2),
            state=PickupState.READY,
            ready_at=moment - timedelta(minutes=30),
            expires_at=moment + timedelta(days=7),
        )
        lent = Loan(book_id=copy, loaned_to_name="Kim", loaned_by_user_id=owner)
        db.add(lent)
        db.flush()
        lending.collect(db, pickup, lent, moment, owner)
        assert _measures(db) == {"pickup_collected": 1, "collected_from_counter": 1, "collect_minutes": 30}

    def test_a_copy_lent_before_it_reached_the_counter_counts_no_wait_there(self, db, admin):
        owner = admin["user"]["id"]
        copy = _a_copy(db, owner)
        pickup = a_pickup(db, copy)
        lent = Loan(book_id=copy, loaned_to_name="Kim", loaned_by_user_id=owner)
        db.add(lent)
        db.flush()
        lending.collect(db, pickup, lent, now(), owner)
        assert _measures(db) == {"pickup_collected": 1}

    def test_the_desk_cancelling_a_pickup_counts_it_cancelled(self, db, admin):
        owner = admin["user"]["id"]
        lending.cancel_pickup(db, a_pickup(db, _a_copy(db, owner)), now(), owner)
        assert _measures(db) == {"pickup_cancelled": 1}

    def test_a_patron_cancelling_their_request_counts_it_cancelled(self, db, admin):
        copy = _a_copy(db, admin["user"]["id"])
        patron = _a_patron(db)
        lending.put_aside_for_patron(db, copy, patron, now())
        assert lending.cancel_for_patron(db, patron, [copy], now()) == 1
        assert _measures(db) == {"pickup_filed": 1, "pickup_cancelled": 1}

    def test_a_copy_not_found_is_counted_not_found(self, db, admin):
        owner = admin["user"]["id"]
        lending.not_found(db, a_pickup(db, _a_copy(db, owner)), now(), owner)
        assert _measures(db) == {"pickup_not_found": 1}

    def test_a_lapse_stored_after_its_month_ended_counts_once_in_the_month_it_was_stored(self, db, admin):
        """Never back at its `expires_at`: that month may be closed (Q248)."""
        copy = _a_copy(db, admin["user"]["id"])
        stored = now().replace(day=15, hour=12)
        a_pickup(db, copy, PickupState.READY, expires_at=stored - timedelta(days=62))
        lending.store_lapses(db, [copy], stored)
        lending.store_lapses(db, [copy], stored)
        counted = db.query(TallyMonth).one()
        assert (counted.measure, counted.year, counted.month, counted.value) == (
            "pickup_lapsed",
            stored.year,
            stored.month,
            1,
        )

    def test_a_ready_copy_still_inside_its_date_counts_no_lapse(self, db, admin):
        copy = _a_copy(db, admin["user"]["id"])
        a_pickup(db, copy, PickupState.READY, expires_at=now() + timedelta(minutes=1))
        lending.store_lapses(db, [copy], now())
        assert _tallied(db) == {}


class TestTheHoldsCounted:
    """Each hold verb counts its event once, with no copy (design REQ6, REQ8)."""

    def test_a_hold_joining_the_queue_is_counted_placed_at_its_door(self, db, admin):
        from enums import HoldSource

        owner = admin["user"]["id"]
        title, copies = _a_title(db, owner)
        _lent_out(db, owner, copies)
        lending.place_hold(db, title, _placing(_a_patron(db), source=HoldSource.LECTERN), now())
        assert _tallied(db) == {("hold_placed", "lectern"): 1}

    def test_a_hold_on_a_copy_in_is_counted_a_pickup_filed_and_no_hold(self, db, admin):
        title, _ = _a_title(db, admin["user"]["id"])
        lending.place_hold(db, title, _placing(_a_patron(db)), now())
        assert _tallied(db) == {("pickup_filed", "desk"): 1}

    def test_a_hold_filled_by_a_copy_put_aside_counts_the_days_it_waited(self, db, admin):
        owner = admin["user"]["id"]
        instance_id, copies = _a_title(db, owner)
        _lent_out(db, owner, copies)
        hold = _waiting_hold(db, instance_id, _a_patron(db), now() - timedelta(days=5, hours=3))
        db.add(Book(instance_id=instance_id, added_by_user_id=owner))
        db.commit()
        lending.fill(db, hold, now(), library_today=now().date())
        assert _tallied(db) == {("pickup_filed", "hold"): 1, ("hold_filled", ""): 1, ("wait_days", ""): 5}

    def test_a_hold_filled_by_a_loan_of_the_title_counts_the_days_it_waited(self, db, admin):
        owner = admin["user"]["id"]
        instance_id, copies = _a_title(db, owner)
        patron = _a_patron(db)
        _waiting_hold(db, instance_id, patron, now() - timedelta(days=4))
        lending.lent_to_a_waiting_patron(db, db.get(Book, copies[0]), patron, now(), owner)
        assert _measures(db) == {"hold_filled": 1, "wait_days": 4}

    def test_a_hold_returned_by_a_not_found_counts_back_its_fill_and_its_wait(self, db, admin):
        """Returned with the five days its fill counted, though found missing three days later,
        so a refill reads one fill and one wait."""
        owner = admin["user"]["id"]
        instance_id, copies = _a_title(db, owner)
        _lent_out(db, owner, copies)
        hold = _waiting_hold(db, instance_id, _a_patron(db), now() - timedelta(days=5, hours=3))
        db.add(Book(instance_id=instance_id, added_by_user_id=owner))
        db.commit()
        pickup = lending.fill(db, hold, now(), library_today=now().date())
        later = now() + timedelta(days=3)
        lending.not_found(db, pickup, later, owner)
        lending.release_hold(db, [pickup], later)
        counted = _measures(db)
        assert (counted["hold_filled"] - counted["hold_returned"], counted["returned_wait_days"]) == (0, 5)

    def test_a_loan_to_a_patron_with_no_hold_counts_nothing(self, db, admin):
        owner = admin["user"]["id"]
        _, copies = _a_title(db, owner)
        lending.lent_to_a_waiting_patron(db, db.get(Book, copies[0]), _a_patron(db), now(), owner)
        assert _tallied(db) == {}

    def test_cancelling_a_hold_counts_it_cancelled(self, db, admin):
        owner = admin["user"]["id"]
        title, _ = _a_title(db, owner)
        hold = _waiting_hold(db, title, _a_patron(db), now())
        lending.cancel_hold(db, hold, now(), owner)
        assert _measures(db) == {"hold_cancelled": 1}

    def test_a_patron_withdrawing_a_hold_counts_it_cancelled(self, db, admin):
        title, _ = _a_title(db, admin["user"]["id"])
        patron = _a_patron(db)
        _waiting_hold(db, title, patron, now())
        assert lending.withdraw_hold(db, patron, title, now()) == 1
        assert _measures(db) == {"hold_cancelled": 1}

    def test_withdrawing_with_no_hold_waiting_counts_nothing(self, db, admin):
        title, _ = _a_title(db, admin["user"]["id"])
        assert lending.withdraw_hold(db, _a_patron(db), title, now()) == 0
        assert _tallied(db) == {}

    def test_storing_expiries_counts_each_hold_past_its_date_once(self, db, admin):
        title, _ = _a_title(db, admin["user"]["id"])
        gone = (now() - timedelta(days=2)).date()
        for card in ("C1", "C2"):
            _waiting_hold(db, title, _a_patron(db, card), now(), not_wanted_after=gone)
        _waiting_hold(db, title, _a_patron(db, "C3"), now())
        lending.store_expiries(db, [title], now())
        lending.store_expiries(db, [title], now())
        assert _measures(db) == {"hold_expired": 2}

    def test_a_request_refused_at_the_limit_is_counted_under_its_door(self, db):
        from enums import HoldSource

        lending.count_limit_hit(db, HoldSource.PATRON, now())
        assert _tallied(db) == {("request_limit_hit", "patron"): 1}


class TestTheQueues:
    """`queues`: a count per title, never a patron, over the titles a hold can bind."""

    def test_the_longest_queue_comes_first_with_its_holdable_copies(self, db, admin):
        owner = admin["user"]["id"]
        short, _ = _a_title(db, owner)
        long, _ = _a_title(db, owner, copies=2)
        _waiting_hold(db, short, _a_patron(db, "C1"), now())
        for card in ("C2", "C3"):
            _waiting_hold(db, long, _a_patron(db, card), now())
        found = [(row.instance_id, row.waiting, row.copies) for row in lending.queues(db, now())]
        assert found == [(long, 2, 2), (short, 1, 1)]

    def test_a_title_whose_copies_were_made_private_is_left_out(self, db, admin):
        title, copies = _a_title(db, admin["user"]["id"])
        _waiting_hold(db, title, _a_patron(db), now())
        db.get(Book, copies[0]).is_private = True
        db.commit()
        assert lending.queues(db, now()) == []

    def test_a_title_whose_only_copy_is_on_a_restricted_shelf_is_left_out(self, db, admin):
        from enums import CollectionAccess
        from models import Collection

        title, copies = _a_title(db, admin["user"]["id"])
        _waiting_hold(db, title, _a_patron(db), now())
        shelf = Collection(name="restricted", access=CollectionAccess.RESTRICTED)
        db.add(shelf)
        db.flush()
        db.get(Book, copies[0]).collection_id = shelf.id
        db.commit()
        assert lending.queues(db, now()) == []

    def test_a_second_audiobook_copy_costs_no_statement(self, db, admin):
        """`_bindable` reads each audiobook's references; loaded for every copy at once,
        the statements stay the same however many copies the title has."""
        from sqlalchemy import event

        owner = admin["user"]["id"]
        title, copies = _a_title(db, owner)
        _waiting_hold(db, title, _a_patron(db), now())

        def statements() -> int:
            for copy in copies:
                db.get(Book, copy).format = BookFormat.AUDIOBOOK
            db.commit()
            db.expunge_all()
            seen: list[str] = []

            def record(conn, cursor, statement, *rest):
                seen.append(statement)

            event.listen(db.get_bind(), "before_cursor_execute", record)
            try:
                assert [row.copies for row in lending.queues(db, now())] == [len(copies)]
            finally:
                event.remove(db.get_bind(), "before_cursor_execute", record)
            return len(seen)

        one = statements()
        twin = Book(instance_id=title, added_by_user_id=owner)
        db.add(twin)
        db.commit()
        copies.append(twin.id)
        assert statements() == one

    def test_a_hold_past_its_date_is_not_in_a_queue_before_it_is_stored(self, db, admin):
        title, _ = _a_title(db, admin["user"]["id"])
        _waiting_hold(db, title, _a_patron(db), now(), not_wanted_after=(now() - timedelta(days=1)).date())
        assert lending.queues(db, now()) == []
