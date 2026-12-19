"""Tests for backend/tallies.py: the library statistics' event counts."""

import ast
import hashlib
from collections.abc import Iterator
from datetime import datetime, timedelta

import pytest
from sqlalchemy import event, func
from sqlalchemy.exc import OperationalError

import settings_store
import tallies
from database import engine
from enums import (
    Acquisition,
    BookCondition,
    BookFormat,
    BorrowerKind,
    CollectionAccess,
    LoanDoor,
    OwnershipStatus,
    RecordOrigin,
    SettingKey,
    WithdrawalReason,
)
from models import (
    Book,
    BorrowerYear,
    Collection,
    Loan,
    Patron,
    PatronCategory,
    SearchTerm,
    TallyDay,
    TallyHour,
    TallyMonth,
    User,
)
from tallies import Dims, Measure
from tests.corpus import BACKEND, application_modules
from tests.helpers import a_write_lock_held_elsewhere, licensed

TREE_GUARDS = {
    "TestEveryOwnershipWriteIsCounted": ("application_modules",),
}

#: A Monday, 14:30 UTC.
AT = datetime(2026, 11, 30, 14, 30)


@pytest.fixture
def lender(db) -> User:
    user = User(username="desk", password_hash="x")
    db.add(user)
    db.commit()
    return user


def _copy(db, lender, **fields) -> Book:
    book = Book(title="A copy", added_by_user_id=lender.id, **fields)
    db.add(book)
    db.flush()
    return book


def _collection(db, name: str) -> Collection:
    shelf = Collection(name=name, name_folded=name.lower())
    db.add(shelf)
    db.flush()
    return shelf


def _months(db) -> list[TallyMonth]:
    return db.query(TallyMonth).order_by(TallyMonth.measure, TallyMonth.collection_id).all()


class TestAMonth:
    def test_two_events_under_one_set_of_dimensions_add_to_one_row(self, db):
        dims = Dims(collection_id=3, format="book", door="desk")

        tallies.count(db, Measure.ISSUED, AT, dims)
        tallies.count(db, Measure.ISSUED, AT, dims)

        [row] = _months(db)
        assert (row.year, row.month, row.value) == (2026, 11, 2)

    def test_events_without_a_dimension_share_one_row(self, db):
        tallies.count(db, Measure.RETURNED, AT)
        tallies.count(db, Measure.RETURNED, AT)

        [row] = _months(db)
        assert (row.collection_id, row.format, row.value) == (tallies.NONE_ID, tallies.NONE_CODE, 2)

    def test_events_under_different_dimensions_keep_apart(self, db):
        tallies.count(db, Measure.ISSUED, AT, Dims(collection_id=1))
        tallies.count(db, Measure.ISSUED, AT, Dims(collection_id=2))

        assert [row.value for row in _months(db)] == [1, 1]

    def test_by_adds_that_many(self, db):
        tallies.count(db, Measure.LOAN_DAYS, AT, by=12)

        assert _months(db)[0].value == 12

    def test_the_stored_collection_name_follows_the_latest_event(self, db):
        tallies.count(db, Measure.ISSUED, AT, Dims(collection_id=4, collection_name="Kids"))
        tallies.count(db, Measure.ISSUED, AT, Dims(collection_id=4, collection_name="Children"))

        assert _months(db)[0].collection_name == "Children"

    def test_a_row_the_session_holds_reads_the_new_count(self, db):
        tallies.count(db, Measure.ISSUED, AT)
        held = _months(db)[0]

        tallies.count(db, Measure.ISSUED, AT)

        assert held.value == 2


class TestAPrivateCopy:
    def test_counts_nowhere(self, db, lender):
        tallies.count(db, Measure.ISSUED, AT, book=_copy(db, lender, is_private=True))

        assert (db.query(TallyMonth).count(), db.query(TallyDay).count(), db.query(TallyHour).count()) == (
            0,
            0,
            0,
        )

    def test_a_public_copy_counts(self, db, lender):
        tallies.count(db, Measure.ISSUED, AT, book=_copy(db, lender))

        assert db.query(TallyMonth).count() == 1


def _restricted_copy(db, lender) -> Book:
    shelf = _collection(db, "Archive")
    shelf.access = CollectionAccess.RESTRICTED
    return _copy(db, lender, collection_id=shelf.id)


class TestACopyOnARestrictedShelf:
    """A1 counts a restricted copy for an admin alone, so every grain keeps it apart."""

    def test_counts_under_restricted_in_the_month_the_day_and_the_hour(self, db, lender):
        tallies.count_copy(db, Measure.ISSUED, _restricted_copy(db, lender), AT)

        grains = (db.query(TallyMonth).one(), db.query(TallyDay).one(), db.query(TallyHour).one())
        assert [row.restricted for row in grains] == [True, True, True]

    def test_a_members_figure_leaves_it_out_of_the_day_it_shares(self, db, lender):
        tallies.count_copy(db, Measure.ISSUED, _restricted_copy(db, lender), AT)
        tallies.count_copy(db, Measure.ISSUED, _copy(db, lender), AT)
        tallies.count_copy(db, Measure.ISSUED, _copy(db, lender), AT)

        members = db.query(func.sum(TallyDay.value)).filter(TallyDay.restricted.is_(False)).scalar()
        admins = db.query(func.sum(TallyDay.value)).scalar()
        assert (members, admins) == (2, 3)

    def test_a_copy_filed_nowhere_is_not_restricted(self, db, lender):
        tallies.count_copy(db, Measure.ISSUED, _copy(db, lender), AT)

        assert db.query(TallyMonth).one().restricted is False


class TestTheLibrarysZone:
    def test_a_late_evening_in_utc_counts_in_the_next_local_month_and_day(self, db):
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "Europe/Berlin")

        tallies.count(db, Measure.ISSUED, datetime(2026, 11, 30, 23, 30))

        assert (_months(db)[0].year, _months(db)[0].month) == (2026, 12)
        assert db.query(TallyDay).one().day.isoformat() == "2026-12-01"
        assert db.query(TallyHour).one().hour == 0

    def test_no_zone_chosen_counts_in_utc(self, db):
        tallies.count(db, Measure.ISSUED, datetime(2026, 11, 30, 23, 30))

        assert db.query(TallyDay).one().day.isoformat() == "2026-11-30"


class TestTheOrderRowsAreTaken:
    def test_the_day_row_is_written_before_the_month_row(self, db):
        """On Postgres the day row queues every count of a measure before any month row is locked."""
        written: list[str] = []

        def record(_connection, _cursor, statement, *_rest) -> None:
            written.extend(table for table in ("tally_days", "tally_months") if f"INTO {table}" in statement)

        event.listen(engine, "before_cursor_execute", record)
        try:
            tallies.count(db, Measure.ISSUED, AT)
        finally:
            event.remove(engine, "before_cursor_execute", record)

        assert written == ["tally_days", "tally_months"]


class TestADay:
    def test_a_day_carries_no_dimension_but_restricted(self, db):
        tallies.count(db, Measure.ISSUED, AT, Dims(collection_id=1))
        tallies.count(db, Measure.ISSUED, AT, Dims(collection_id=2))

        [day] = db.query(TallyDay).all()
        assert (day.measure, day.value) == ("issued", 2)


class TestAnHour:
    def test_an_hourly_measure_counts_its_iso_weekday_and_hour(self, db):
        tallies.count(db, Measure.RETURNED, AT)

        hour = db.query(TallyHour).one()
        assert (hour.month, hour.weekday, hour.hour, hour.value) == (11, 1, 14, 1)

    def test_a_measure_that_is_not_hourly_counts_no_hour(self, db):
        tallies.count(db, Measure.WAIVED, AT)

        assert db.query(TallyHour).count() == 0

    def test_the_desk_load_counts_loans_returns_renewals_and_payments(self, db):
        for measure in (Measure.ISSUED, Measure.RETURNED, Measure.RENEWED, Measure.PAID):
            tallies.count(db, measure, AT)

        assert {hour.measure for hour in db.query(TallyHour)} == {"issued", "returned", "renewed", "paid"}


class TestALoansDimensions:
    def test_a_patron_loan_carries_the_copy_the_category_the_kind_and_the_door(self, db, lender):
        shelf = _collection(db, "Kids")
        category = PatronCategory(name="Child", created_at=AT)
        db.add(category)
        db.flush()
        patron = Patron(card_number="C1", surname="Lee", category_id=category.id)
        db.add(patron)
        db.flush()
        book = _copy(db, lender, collection_id=shelf.id, format=BookFormat.HARDCOVER)
        loan = Loan(book_id=book.id, loaned_to_patron_id=patron.id, loaned_by_user_id=lender.id)
        db.add(loan)
        db.flush()

        dims = tallies.of_loan(loan, LoanDoor.DESK)

        assert dims == Dims(
            collection_id=shelf.id,
            collection_name="Kids",
            format=BookFormat.HARDCOVER.value,
            patron_category_id=category.id,
            borrower_kind=BorrowerKind.PATRON.value,
            door=LoanDoor.DESK.value,
        )

    def test_a_loan_at_a_station_carries_the_stations_id(self, db, lender):
        loan = Loan(book_id=_copy(db, lender).id, loaned_to_name="Kim", loaned_by_user_id=lender.id)
        db.add(loan)
        db.flush()

        assert tallies.of_loan(loan, LoanDoor.STATION, 7).station_id == 7

    def test_two_stations_count_in_rows_of_their_own(self, db, lender):
        loan = Loan(book_id=_copy(db, lender).id, loaned_to_name="Kim", loaned_by_user_id=lender.id)
        db.add(loan)
        db.flush()

        tallies.count_loan(db, tallies.Measure.ISSUED, loan, AT, door=LoanDoor.STATION, station_id=7)
        tallies.count_loan(db, tallies.Measure.ISSUED, loan, AT, door=LoanDoor.STATION, station_id=8)
        tallies.count_loan(db, tallies.Measure.ISSUED, loan, AT, door=LoanDoor.STATION, station_id=8)

        rows = db.query(TallyMonth.station_id, TallyMonth.value).filter(TallyMonth.measure == "issued")
        assert sorted(rows) == [(7, 1), (8, 2)]

    def test_a_typed_name_is_a_named_borrower_in_no_category(self, db, lender):
        loan = Loan(book_id=_copy(db, lender).id, loaned_to_name="Kim", loaned_by_user_id=lender.id)
        db.add(loan)
        db.flush()

        dims = tallies.of_loan(loan)

        assert (dims.borrower_kind, dims.patron_category_id, dims.door) == ("named", tallies.NONE_ID, "")

    def test_a_member_is_a_member_borrower(self, db, lender):
        loan = Loan(book_id=_copy(db, lender).id, loaned_to_user_id=lender.id, loaned_by_user_id=lender.id)
        db.add(loan)
        db.flush()

        assert tallies.of_loan(loan).borrower_kind == "member"

    def test_count_loan_files_the_detail_beside_the_loans_dimensions(self, db, lender):
        loan = Loan(book_id=_copy(db, lender).id, loaned_to_name="Kim", loaned_by_user_id=lender.id)
        db.add(loan)
        db.flush()

        tallies.count_loan(db, Measure.RENEW_REFUSED, loan, AT, detail="renewals_exhausted")

        [row] = _months(db)
        assert (row.measure, row.borrower_kind, row.detail) == (
            "renew_refused",
            "named",
            "renewals_exhausted",
        )


class TestTheEpoch:
    def test_is_none_before_any_revision_wrote_it(self, db):
        assert tallies.epoch(db) is None

    def test_reads_the_instant_written(self, db):
        settings_store.set_value(db, SettingKey.STATISTICS_EPOCH, "2026-12-01T08:00:00")

        assert tallies.epoch(db) == datetime(2026, 12, 1, 8, 0)


def _measures(db) -> list[tuple[str, str]]:
    return [(row.measure, row.detail) for row in _months(db)]


class TestACopyComingAndGoing:
    def test_a_new_copy_held_counts_added_under_its_records_origin(self, db, lender):
        book = _copy(db, lender, ownership=OwnershipStatus.OWNED, record_origin=RecordOrigin.MANUAL)

        tallies.count_holding(db, book, None, AT)

        assert _measures(db) == [("added", "manual")]

    def test_a_new_row_not_held_counts_nothing(self, db, lender):
        book = _copy(db, lender, ownership=OwnershipStatus.UNKNOWN)

        tallies.count_holding(db, book, None, AT)

        assert _months(db) == []

    def test_a_licensed_ebook_arriving_counts_nothing(self, db, lender):
        """Ticket 896: a vendor's licensed ebook is never stock, so its arrival adds none."""
        book = licensed(db, _copy(db, lender, record_origin=RecordOrigin.MANUAL).id)

        tallies.count_holding(db, book, None, AT)

        assert _months(db) == []

    def test_a_wanted_copy_confirmed_as_held_counts_added(self, db, lender):
        book = _copy(db, lender, ownership=OwnershipStatus.OWNED)

        tallies.count_holding(db, book, OwnershipStatus.NOT_OWNED, AT)

        assert [measure for measure, _ in _measures(db)] == ["added"]

    def test_a_held_copy_taken_out_of_stock_counts_withdrawn(self, db, lender):
        book = _copy(db, lender, ownership=OwnershipStatus.WITHDRAWN)

        tallies.count_holding(db, book, OwnershipStatus.OWNED, AT)

        assert _measures(db) == [("withdrawn", "")]

    def test_a_new_copy_held_counts_added_under_how_it_was_acquired_before_its_records_origin(
        self, db, lender
    ):
        book = _copy(
            db,
            lender,
            ownership=OwnershipStatus.OWNED,
            record_origin=RecordOrigin.MANUAL,
            acquisition=Acquisition.DONATED,
        )

        tallies.count_holding(db, book, None, AT)

        assert _measures(db) == [("added", "donated")]

    def test_a_copy_withdrawn_with_a_reason_counts_withdrawn_under_it(self, db, lender):
        book = _copy(db, lender, ownership=OwnershipStatus.WITHDRAWN, withdrawal_reason=WithdrawalReason.WORN)

        tallies.count_holding(db, book, OwnershipStatus.OWNED, AT)

        assert _measures(db) == [("withdrawn", "worn")]

    def test_a_withdrawal_undone_counts_added_as_restored_rather_than_as_its_acquisition(self, db, lender):
        book = _copy(db, lender, ownership=OwnershipStatus.OWNED, acquisition=Acquisition.BOUGHT)

        tallies.count_holding(db, book, OwnershipStatus.WITHDRAWN, AT, withdrawn_at=AT)

        assert _measures(db) == [("added", tallies.RESTORED_CODE)]

    def test_a_copy_withdrawn_before_the_epoch_and_restored_after_counts_nothing(self, db, lender):
        settings_store.set_value(db, SettingKey.STATISTICS_EPOCH, AT.isoformat())
        withdrawn = _copy(db, lender, ownership=OwnershipStatus.OWNED)
        trashed = _copy(db, lender, ownership=OwnershipStatus.OWNED)

        before = AT - timedelta(days=1)
        tallies.count_holding(db, withdrawn, OwnershipStatus.WITHDRAWN, AT, withdrawn_at=before)
        tallies.count_restored(db, trashed, before, AT)

        assert _measures(db) == []

    def test_a_held_copy_trashed_counts_withdrawn_for_other(self, db, lender):
        book = _copy(db, lender, ownership=OwnershipStatus.OWNED)

        tallies.count_trashed(db, [book], AT)

        assert _measures(db) == [("withdrawn", WithdrawalReason.OTHER.value)]

    def test_held_copies_trashed_together_count_one_withdrawal_each_under_their_own_collection(
        self, db, lender
    ):
        shelf = _collection(db, "Fiction")
        held = [_copy(db, lender, ownership=OwnershipStatus.OWNED, collection_id=shelf.id) for _ in range(2)]
        held.append(_copy(db, lender, ownership=OwnershipStatus.OWNED))

        tallies.count_trashed(db, [*held, _copy(db, lender, ownership=OwnershipStatus.NOT_OWNED)], AT)

        counted = [(row.collection_id, row.value) for row in _months(db)]
        assert counted == [(tallies.NONE_ID, 1), (shelf.id, 2)]

    def test_a_private_copy_trashed_beside_public_ones_of_its_collection_leaves_their_count_whole(
        self, db, lender
    ):
        shelf = _collection(db, "Fiction")
        held = {"ownership": OwnershipStatus.OWNED, "collection_id": shelf.id}
        private = _copy(db, lender, is_private=True, **held)
        public = [_copy(db, lender, **held) for _ in range(2)]

        tallies.count_trashed(db, [private, *public], AT)

        assert [(row.collection_id, row.value) for row in _months(db)] == [(shelf.id, 2)]

    def test_a_copy_not_held_trashed_counts_nothing(self, db, lender):
        book = _copy(db, lender, ownership=OwnershipStatus.NOT_OWNED)

        tallies.count_trashed(db, [book], AT)

        assert _measures(db) == []

    def test_a_held_copy_restored_from_the_trash_counts_added_as_restored(self, db, lender):
        book = _copy(db, lender, ownership=OwnershipStatus.OWNED, acquisition=Acquisition.DONATED)

        tallies.count_restored(db, book, AT, AT)

        assert _measures(db) == [("added", tallies.RESTORED_CODE)]

    def test_an_added_copys_detail_vocabularies_share_no_code_so_a_row_kept_for_ever_reads_one_way(self):
        acquired = {member.value for member in Acquisition}
        origins = {member.value for member in RecordOrigin}

        assert (acquired & origins, tallies.RESTORED_CODE in acquired | origins) == (set(), False)

    def test_an_unchanged_ownership_counts_nothing(self, db, lender):
        book = _copy(db, lender, ownership=OwnershipStatus.OWNED)

        tallies.count_holding(db, book, OwnershipStatus.OWNED, AT)

        assert _months(db) == []

    def test_a_private_copy_added_counts_nowhere(self, db, lender):
        book = _copy(db, lender, ownership=OwnershipStatus.OWNED, is_private=True)

        tallies.count_holding(db, book, None, AT)

        assert _months(db) == []


class TestACopyMarkedDamaged:
    def test_counts_damaged_from_another_condition(self, db, lender):
        book = _copy(db, lender, condition=BookCondition.DAMAGED)

        tallies.count_condition(db, book, BookCondition.GOOD, AT)

        assert _measures(db) == [("damaged", "")]

    def test_a_copy_damaged_already_counts_nothing(self, db, lender):
        book = _copy(db, lender, condition=BookCondition.DAMAGED)

        tallies.count_condition(db, book, BookCondition.DAMAGED, AT)

        assert _months(db) == []

    def test_another_condition_counts_nothing(self, db, lender):
        book = _copy(db, lender, condition=BookCondition.GOOD)

        tallies.count_condition(db, book, None, AT)

        assert _months(db) == []


class TestMoney:
    def test_an_amount_is_summed_under_its_currency_and_detail(self, db):
        tallies.count_money(db, Measure.PAID, AT, "EUR", 250, detail="cash")
        tallies.count_money(db, Measure.PAID, AT, "EUR", 100, detail="cash")

        [row] = _months(db)
        assert (row.currency, row.detail, row.value, row.amount_minor) == ("EUR", "cash", 2, 350)

    def test_money_is_never_counted_as_restricted(self, db):
        tallies.count_money(db, Measure.PAID, AT, "EUR", 50)

        assert [row.restricted for row in _months(db)] == [False]


class TestAPatronsCategory:
    def test_a_patron_event_carries_the_category_and_the_patron_kind(self):
        assert tallies.of_category(7) == Dims(patron_category_id=7, borrower_kind="patron")

    def test_no_category_is_the_none_id(self):
        assert tallies.of_category(None).patron_category_id == tallies.NONE_ID


#: The functions writing a copy's ownership without calling `count_holding`
#: themselves, each with why it may. Anything else that writes one and does not
#: count leaves an addition or a withdrawal out of the stock figures.
_UNCOUNTED_OWNERSHIP_WRITES = {
    (
        "folding.py",
        "_take_the_losers_label",
    ): "a merge lifts the survivor; the loser was counted added already",
    ("importing.py", "_create"): "the CSV and catalogue importers create UNKNOWN, which is not held",
    ("importing.py", "_fill_opds_gaps"): "counts through `_count_held`, beside it",
    ("lending.py", "edit_ownership"): "the conditional ownership edit; both routes calling it count",
}


def _patron_loan(db, lender, **copy) -> Loan:
    patron = Patron(card_number="C1", surname="Lee")
    db.add(patron)
    db.flush()
    book = _copy(db, lender, **copy)
    loan = Loan(book_id=book.id, loaned_to_patron_id=patron.id, loaned_by_user_id=lender.id)
    db.add(loan)
    db.flush()
    return loan


def _years(db) -> list[tuple[int, int]]:
    return [(row.patron_id, row.year) for row in db.query(BorrowerYear).order_by(BorrowerYear.year)]


class TestTheYearsAPatronBorrowed:
    def test_two_loans_in_one_year_record_the_year_once(self, db, lender):
        loan = _patron_loan(db, lender)
        tallies.count_borrower(db, loan, AT)
        tallies.count_borrower(db, loan, AT + timedelta(days=1))
        assert _years(db) == [(loan.loaned_to_patron_id, 2026)]

    def test_a_loan_in_another_year_records_that_year_too(self, db, lender):
        loan = _patron_loan(db, lender)
        tallies.count_borrower(db, loan, AT)
        tallies.count_borrower(db, loan, AT + timedelta(days=40))
        assert [year for _, year in _years(db)] == [2026, 2027]

    def test_the_year_is_the_librarys_zone(self, db, lender):
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "Europe/Berlin")
        loan = _patron_loan(db, lender)
        tallies.count_borrower(db, loan, datetime(2026, 12, 31, 23, 30))
        assert [year for _, year in _years(db)] == [2027]

    def test_a_private_copy_records_no_year(self, db, lender):
        tallies.count_borrower(db, _patron_loan(db, lender, is_private=True), AT)
        assert _years(db) == []

    def test_a_loan_to_a_member_records_no_year(self, db, lender):
        loan = Loan(book_id=_copy(db, lender).id, loaned_to_user_id=lender.id, loaned_by_user_id=lender.id)
        db.add(loan)
        db.flush()
        tallies.count_borrower(db, loan, AT)
        assert _years(db) == []

    def test_forgetting_a_patron_deletes_their_years(self, db, lender):
        loan = _patron_loan(db, lender)
        tallies.count_borrower(db, loan, AT)
        tallies.forget_borrowers(db, [row.patron_id for row in db.query(BorrowerYear)])
        assert _years(db) == []


def _own_nodes(function: ast.AST) -> Iterator[ast.AST]:
    """The nodes of `function`, less any function or class nested in it."""
    stack = list(ast.iter_child_nodes(function))
    while stack:
        node = stack.pop()
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda | ast.ClassDef):
            continue
        yield node
        stack.extend(ast.iter_child_nodes(node))


def _writes_ownership(node: ast.AST) -> bool:
    if isinstance(node, ast.Assign | ast.AugAssign | ast.AnnAssign):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        return any(isinstance(target, ast.Attribute) and target.attr == "ownership" for target in targets)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Book":
        return any(keyword.arg == "ownership" for keyword in node.keywords)
    # A call to the method writing it is a write, so a caller of
    # `change_ownership` is held to count as a direct writer is.
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "change_ownership"
    )


def _uncounted_ownership_writes() -> set[tuple[str, str]]:
    found = set()
    for path in application_modules(BACKEND):
        where = path.relative_to(BACKEND)
        for function in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            nodes = list(_own_nodes(function))
            counts = any(isinstance(node, ast.Attribute) and node.attr == "count_holding" for node in nodes)
            if not counts and any(_writes_ownership(node) for node in nodes):
                found.add((where.as_posix(), function.name))
    return found


class TestEveryOwnershipWriteIsCounted:
    """A copy's stock changes are counted by hand at each site, so this names them.

    Blind to `Book(**fields)`, `setattr` and a Core `update()`: a write spelled
    so is invisible here, and `_create_book` is one, counted at its site.
    """

    def test_every_function_writing_a_copys_ownership_counts_it_or_says_why_not(self):
        assert _uncounted_ownership_writes() == set(_UNCOUNTED_OWNERSHIP_WRITES)

    def test_a_call_to_change_ownership_is_a_write_its_caller_must_count(self):
        call = ast.parse("book.change_ownership(OwnershipStatus.WITHDRAWN, None, at)", mode="eval").body

        assert _writes_ownership(call)


class TestACopyGoneLost:
    def test_a_copy_lost_with_no_loan_counts_lost_not_on_loan(self, db, lender):
        tallies.count_lost(db, _copy(db, lender), AT, None)

        assert _measures(db) == [("lost", "not_on_loan")]

    def test_a_loan_declared_by_a_member_counts_lost_declared(self, db, lender):
        loan = _patron_loan(db, lender)
        loan.lost_by_user_id = lender.id

        tallies.count_lost(db, loan.book, AT, loan)

        assert _measures(db) == [("lost", "declared")]

    def test_a_loan_the_ticker_declared_counts_lost_automatic(self, db, lender):
        loan = _patron_loan(db, lender)

        tallies.count_lost(db, loan.book, AT, loan)

        assert _measures(db) == [("lost", "automatic")]

    def test_a_private_copy_lost_counts_nothing(self, db, lender):
        tallies.count_lost(db, _copy(db, lender, is_private=True), AT, None)

        assert _months(db) == []


def _counted(db) -> dict[tuple[str, str], int]:
    """Each month row's value, by its measure and its detail."""
    return {(row.measure, row.detail): row.value for row in db.query(TallyMonth)}


def _searched_empty(db, typed: str, *days: datetime) -> SearchTerm:
    for day in days:
        tallies.count_search(db, tallies.SearchDoor.PUBLIC, typed, page=1, found=0, filtered=False, at=day)
    db.flush()
    db.expire_all()
    return db.query(SearchTerm).filter(SearchTerm.digest == tallies._digest(tallies.fold_term(typed))).one()


def _kept(db) -> dict[str | None, int]:
    """Each row's term, or None for a digest alone, and its days."""
    db.flush()
    db.expire_all()
    return {row.term: row.days for row in db.query(SearchTerm)}


def _on(day: int) -> datetime:
    """A moment on the given day after `AT`."""
    return AT + timedelta(days=day)


class TestASearch:
    def test_a_first_page_with_a_typed_term_counts_one_search_at_its_door(self, db):
        tallies.count_search(db, tallies.SearchDoor.LECTERN, "moby", page=1, found=4, filtered=False, at=AT)
        assert _counted(db) == {("search", "lectern"): 1}

    def test_a_later_page_of_the_same_search_counts_nothing(self, db):
        tallies.count_search(db, tallies.SearchDoor.PUBLIC, "moby", page=2, found=40, filtered=False, at=AT)
        assert _counted(db) == {}

    def test_a_listing_with_nothing_typed_counts_nothing(self, db):
        tallies.count_search(db, tallies.SearchDoor.PUBLIC, "   ", page=1, found=0, filtered=False, at=AT)
        assert _counted(db) == {}

    def test_a_search_that_found_nothing_counts_a_search_and_an_empty_one(self, db):
        tallies.count_search(db, tallies.SearchDoor.PUBLIC, "moby", page=1, found=0, filtered=False, at=AT)
        assert _counted(db) == {("search", "public"): 1, ("search_empty", "public"): 1}

    def test_a_search_that_found_something_keeps_no_term(self, db):
        tallies.count_search(db, tallies.SearchDoor.PUBLIC, "moby", page=1, found=1, filtered=False, at=AT)
        assert db.query(SearchTerm).count() == 0

    def test_an_empty_search_another_filter_narrowed_counts_a_search_and_keeps_nothing(self, db):
        tallies.count_search(db, tallies.SearchDoor.PUBLIC, "moby", page=1, found=0, filtered=True, at=AT)
        assert _counted(db) == {("search", "public"): 1}
        assert db.query(SearchTerm).count() == 0


class TestAnEmptySearchsTerm:
    def test_a_term_found_nothing_on_two_days_is_held_without_the_term(self, db):
        row = _searched_empty(db, "Anna Schmidt", AT, _on(1))
        assert (row.term, row.days) == (None, 2)

    def test_a_term_found_nothing_on_three_days_is_kept_folded(self, db):
        row = _searched_empty(db, "  Moby   DICK ", AT, _on(1), _on(2))
        assert (row.term, row.days) == ("moby dick", 3)

    def test_two_searches_on_one_day_count_one_day(self, db):
        row = _searched_empty(db, "moby", AT, AT + timedelta(hours=1), _on(1))
        assert (row.term, row.days) == (None, 2)

    def test_the_held_row_names_the_term_nowhere(self, db):
        row = _searched_empty(db, "anna schmidt", AT)
        assert "anna" not in row.digest

    def test_the_digest_is_keyed_by_the_secret(self, monkeypatch):
        """Unkeyed, anybody holding a backup could test a list of names against it."""
        first = tallies._digest("anna schmidt")
        monkeypatch.setattr(tallies, "secret_key", lambda: "another deployment's key")

        assert tallies._digest("anna schmidt") != first
        assert first != hashlib.sha256(b"anna schmidt").hexdigest()

    def test_terms_spelled_alike_after_folding_share_one_row(self, db):
        _searched_empty(db, "Moby", AT)
        row = _searched_empty(db, "MOBY", _on(1))
        assert row.days == 2

    def test_a_term_recurring_on_its_third_day_within_a_fortnight_is_kept(self, db):
        row = _searched_empty(db, "moby", AT, _on(1), _on(13))
        assert (row.term, row.days) == ("moby", 3)

    def test_a_term_recurring_on_its_third_day_after_a_fortnight_starts_again(self, db):
        """The fortnight's digest was deleted, so day 14 is a first day."""
        row = _searched_empty(db, "moby", AT, _on(1), _on(14))
        assert (row.term, row.days, row.first_day) == (None, 1, _on(14).date())

    def test_a_kept_term_past_its_window_is_deleted_by_the_next_empty_search(self, db):
        _searched_empty(db, "old", AT, _on(1), _on(2))
        _searched_empty(db, "new", AT + tallies.TERM_KEPT)
        assert _kept(db) == {None: 1}

    def test_a_kept_term_inside_its_window_survives_the_next_empty_search(self, db):
        _searched_empty(db, "old", AT, _on(1), _on(2))
        _searched_empty(db, "new", AT + tallies.TERM_KEPT - timedelta(days=1))
        assert _kept(db) == {"old": 3, None: 1}


class TestTheHourlyPrune:
    def test_a_digest_is_deleted_on_its_fourteenth_day(self, db):
        _searched_empty(db, "anna schmidt", AT)
        tallies.forget_search_terms(db, _on(14))
        assert _kept(db) == {}

    def test_a_digest_is_kept_on_its_thirteenth_day(self, db):
        _searched_empty(db, "anna schmidt", AT)
        tallies.forget_search_terms(db, _on(13))
        assert _kept(db) == {None: 1}

    def test_a_kept_term_outlives_the_fortnight(self, db):
        _searched_empty(db, "moby", AT, _on(1), _on(2))
        tallies.forget_search_terms(db, _on(14))
        assert _kept(db) == {"moby": 3}


class TestTheDailyCeilingOnNewDigests:
    @pytest.fixture(autouse=True)
    def _two_a_day(self, monkeypatch):
        monkeypatch.setattr(tallies, "NEW_DIGESTS_A_DAY", 2)

    def test_a_digest_past_the_ceiling_is_not_written_and_its_search_is_counted(self, db):
        for typed in ("one", "two", "three"):
            tallies.count_search(db, tallies.SearchDoor.PUBLIC, typed, page=1, found=0, filtered=False, at=AT)

        assert db.query(SearchTerm).count() == 2
        assert _counted(db)[("search_empty", "public")] == 3

    def test_a_known_digest_past_the_ceiling_still_gains_its_day(self, db):
        _searched_empty(db, "known", AT)
        for typed in ("one", "two"):
            _searched_empty(db, typed, _on(1))

        assert _searched_empty(db, "known", _on(1)).days == 2


class TestACountThatFails:
    def test_is_dropped_and_logged_by_its_type_alone(self, db, caplog):
        def failing() -> None:
            raise OperationalError("INSERT INTO search_terms", {"term": "anna schmidt"}, Exception("locked"))

        tallies.counted(db, failing)

        assert [record.getMessage() for record in caplog.records if record.name == "tallies"] == [
            "A count was dropped: OperationalError"
        ]
        assert "anna" not in caplog.text

    def test_leaves_the_session_usable(self, db):
        def failing() -> None:
            raise OperationalError("INSERT", {}, Exception("locked"))

        tallies.counted(db, failing)
        tallies.counted(db, lambda: tallies.count_protocol(db, tallies.Protocol.SRU, refused=False, at=AT))

        assert _counted(db) == {("protocol_request", "sru"): 1}

    @pytest.mark.sqlite_only(reason="holds SQLite's write lock from a second connection")
    def test_is_dropped_when_another_writer_holds_the_lock_and_counts_again_once_it_lets_go(self, db, caplog):
        """A real lock, which fails at the savepoint's BEGIN rather than inside `counting`."""

        def count() -> None:
            tallies.count_protocol(db, tallies.Protocol.SRU, refused=False, at=AT)

        with a_write_lock_held_elsewhere():
            tallies.counted(db, count)
        tallies.counted(db, count)

        assert [record.getMessage() for record in caplog.records if record.name == "tallies"] == [
            "A count was dropped: OperationalError"
        ]
        assert _counted(db) == {("protocol_request", "sru"): 1}


class TestAProtocolRequest:
    def test_an_answered_request_counts_a_request_at_its_door(self, db):
        tallies.count_protocol(db, tallies.Protocol.SRU, refused=False, at=AT)
        assert _counted(db) == {("protocol_request", "sru"): 1}

    def test_a_refused_request_counts_a_request_and_a_refusal(self, db):
        tallies.count_protocol(db, tallies.Protocol.OAI, refused=True, at=AT)
        assert _counted(db) == {("protocol_request", "oai"): 1, ("protocol_refused", "oai"): 1}


class TestALookup:
    def test_each_catalogue_asked_counts_under_its_source_by_what_it_answered(self, db):
        answers = [
            ("dnb", tallies.LookupAnswer.FOUND),
            ("openlibrary", tallies.LookupAnswer.MISSED),
            ("google", tallies.LookupAnswer.FAILED),
        ]
        tallies.count_lookup(db, answers, AT)
        assert _counted(db) == {
            ("lookup", "dnb"): 1,
            ("lookup_found", "dnb"): 1,
            ("lookup", "openlibrary"): 1,
            ("lookup", "google"): 1,
            ("lookup_failed", "google"): 1,
        }


MONDAY_MORNINGS = {"week": {"mon": [{"opens": "09:00", "closes": "12:00"}]}}


class TestADeviceSeen:
    """DEV2 and DEV6: what a device's stamp counts of the gap since its last one."""

    @pytest.fixture
    def opening_hours(self, db):
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "Europe/Berlin")
        settings_store.set_json(db, SettingKey.OPENING_HOURS, MONDAY_MORNINGS)

    def test_a_lectern_counts_online_by_the_day_and_away_in_opening_hours(self, db, opening_hours):
        tallies.count_seen(db, 7, datetime(2026, 11, 30, 7, 0), AT, daily=True)

        assert _counted(db) == {("device_online", "30"): 120, ("device_away_open", ""): 3 * 3600}
        assert {row.station_id for row in db.query(TallyMonth)} == {7}
        assert {row.measure for row in db.query(TallyDay)} == {"device_online", "device_away_open"}

    def test_a_members_station_keeps_the_month_alone(self, db, opening_hours):
        tallies.count_seen(db, 7, datetime(2026, 11, 30, 7, 0), AT, daily=False)

        assert _counted(db) == {("device_online", ""): 120, ("device_away_open", ""): 3 * 3600}
        assert db.query(TallyDay).count() == 0
        assert db.query(TallyHour).count() == 0

    def test_a_gap_starting_while_open_counts_away_only_after_the_online_window(self, db, opening_hours):
        """09:30 to 10:10 in Berlin, both inside the morning's hours: the
        first two minutes are online, so 38 are away, not 40."""
        tallies.count_seen(db, 7, datetime(2026, 11, 30, 8, 30), datetime(2026, 11, 30, 9, 10), daily=True)

        assert _counted(db) == {("device_online", "30"): 120, ("device_away_open", ""): 38 * 60}

    def test_with_no_opening_hours_no_time_away_counts(self, db):
        tallies.count_seen(db, 7, AT - timedelta(minutes=10), AT, daily=True)

        assert _counted(db) == {("device_online", "30"): 120}

    def test_a_gap_inside_the_window_counts_online_alone(self, db):
        tallies.count_seen(db, 7, AT - timedelta(seconds=70), AT, daily=True)

        assert _counted(db) == {("device_online", "30"): 70}

    def test_a_gap_over_the_turn_of_a_month_counts_online_on_the_later_day(self, db):
        tallies.count_seen(db, 7, datetime(2026, 11, 30, 23, 59), datetime(2026, 12, 1, 0, 0, 30), daily=True)

        assert {(row.month, row.detail): row.value for row in db.query(TallyMonth)} == {(12, "01"): 90}


class TestAPrintJobSent:
    def test_a_job_counts_its_role_its_wait_and_whether_by_hand(self, db):
        sent = AT - timedelta(minutes=7, seconds=30)
        tallies.count_printed(db, "pickup_slip", sent, AT, by_hand=True, lapsed=False, restricted=False)

        assert _counted(db) == {
            ("printed", "pickup_slip"): 1,
            ("print_wait_minutes", "pickup_slip"): 7,
            ("printed_by_hand", "pickup_slip"): 1,
        }

    def test_a_job_holding_a_restricted_copy_counts_restricted(self, db):
        tallies.count_printed(db, "spine_label", AT, AT, by_hand=False, lapsed=True, restricted=True)

        assert {(row.measure, row.restricted) for row in db.query(TallyMonth)} == {
            ("printed", True),
            ("print_wait_minutes", True),
            ("print_lapsed", True),
        }
