"""Tests for backend/snapshots.py: the month end stock, register, hours and balances, and the catch up."""

from datetime import date, datetime, timedelta

import pytest

import settings_store
import snapshots
from enums import BookFormat, FeeKind, OwnershipStatus, SettingKey
from models import (
    BalanceMonth,
    Book,
    Collection,
    Fee,
    HoursMonth,
    Patron,
    PatronAccount,
    PatronCategory,
    RegisterMonth,
    SnapshotMonth,
    StockMonth,
    User,
)
from snapshots import Cut, Month

#: Half an hour after November 2026 ended, in UTC, the zone with none chosen.
NOW = datetime(2026, 12, 1, 0, 30)
NOVEMBER = Month(2026, 11)
BEFORE = datetime(2026, 10, 1)


@pytest.fixture
def adder(db) -> User:
    user = User(username="desk", password_hash="x")
    db.add(user)
    db.commit()
    return user


def _copy(db, adder, **fields) -> Book:
    fields.setdefault("ownership", OwnershipStatus.OWNED)
    fields.setdefault("added_at", BEFORE)
    described = {} if "instance" in fields else {"title": "A copy"}
    book = Book(added_by_user_id=adder.id, **described, **fields)
    db.add(book)
    db.flush()
    return book


def _patron(db, card: str, **fields) -> Patron:
    fields.setdefault("enrolled_at", BEFORE)
    patron = Patron(card_number=card, surname="Lee", **fields)
    db.add(patron)
    db.flush()
    return patron


def _cells(db) -> list[StockMonth]:
    return db.query(StockMonth).filter(StockMonth.cut == Cut.CELL.value).all()


def _whole(db, cut: Cut) -> StockMonth:
    return db.query(StockMonth).filter(StockMonth.cut == cut.value).one()


def _ledger(db) -> list[tuple[int, int, bool]]:
    return [(each.month.year, each.month.month, each.reconstructed) for each in snapshots.ledger(db)]


class TestTheMonths:
    def test_the_month_after_december_is_january(self):
        assert Month(2026, 12).after() == Month(2027, 1)

    def test_a_months_last_day_knows_a_leap_year(self):
        assert Month(2028, 2).last_day() == date(2028, 2, 29)

    def test_in_january_the_last_month_ended_is_december(self, db):
        assert snapshots.last_ended(db, datetime(2027, 1, 15)) == Month(2026, 12)

    def test_the_last_month_ended_is_read_in_the_librarys_zone(self, db):
        """23:30 UTC on 30 November is already 1 December in Berlin."""
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "Europe/Berlin")
        assert snapshots.last_ended(db, datetime(2026, 11, 30, 23, 30)) == NOVEMBER


class TestTheLocationKey:
    def test_case_and_blanks_fold_to_one_place(self):
        assert snapshots.location_key("  Shelf   A ") == snapshots.location_key("shelf a") == "shelf a"

    def test_no_location_is_the_empty_code(self):
        assert snapshots.location_key(None) == snapshots.NONE_CODE


class TestTheStock:
    def test_a_private_copy_counts_nowhere(self, db, adder):
        _copy(db, adder, is_private=True)
        snapshots.catch_up(db, NOW)
        assert _cells(db) == []
        assert _whole(db, Cut.HELD).copies == 0

    def test_a_copy_added_after_the_month_ended_is_left_out(self, db, adder):
        _copy(db, adder, added_at=datetime(2026, 12, 1, 0, 10))
        snapshots.catch_up(db, NOW)
        assert _whole(db, Cut.HELD).copies == 0

    def test_two_spellings_of_one_location_are_one_cell(self, db, adder):
        _copy(db, adder, location="Shelf A")
        _copy(db, adder, location="shelf  a")
        snapshots.catch_up(db, NOW)
        assert [(cell.location_key, cell.copies) for cell in _cells(db)] == [("shelf a", 2)]

    def test_a_cell_names_its_dimensions_and_sums_its_prices(self, db, adder):
        _copy(db, adder, format=BookFormat.HARDCOVER, purchase_price_minor=1250, purchase_currency="EUR")
        _copy(db, adder, format=BookFormat.HARDCOVER, purchase_price_minor=750, purchase_currency="EUR")
        snapshots.catch_up(db, NOW)
        (cell,) = _cells(db)
        assert (cell.format, cell.ownership, cell.currency, cell.copies, cell.priced, cell.priced_minor) == (
            "hardcover",
            "owned",
            "EUR",
            2,
            2,
            2000,
        )

    def test_a_copy_with_no_collection_is_filed_under_none(self, db, adder):
        _copy(db, adder)
        snapshots.catch_up(db, NOW)
        cells = [(cell.collection_id, cell.collection_name) for cell in _cells(db)]
        assert cells == [(snapshots.NONE_ID, None)]

    def test_a_copy_on_a_restricted_shelf_is_marked_restricted(self, db, adder):
        archive = Collection(name="Archive", name_folded="archive", access="restricted")
        db.add(archive)
        db.flush()
        _copy(db, adder, collection_id=archive.id)
        snapshots.catch_up(db, NOW)
        assert [(cell.restricted, cell.collection_name) for cell in _cells(db)] == [(True, "Archive")]

    def test_the_open_total_leaves_the_restricted_shelf_out(self, db, adder):
        archive = Collection(name="Archive", name_folded="archive", access="restricted")
        db.add(archive)
        db.flush()
        _copy(db, adder, collection_id=archive.id)
        _copy(db, adder)
        snapshots.catch_up(db, NOW)
        assert (_whole(db, Cut.HELD).copies, _whole(db, Cut.OPEN).copies) == (2, 1)

    def test_a_whole_row_counts_a_title_held_twice_once(self, db, adder):
        first = _copy(db, adder, location="Upstairs")
        _copy(db, adder, instance=first.instance, location="Downstairs")
        snapshots.catch_up(db, NOW)
        held = _whole(db, Cut.HELD)
        assert (held.copies, held.titles) == (2, 1)

    def test_a_withdrawn_copy_is_a_cell_but_not_stock(self, db, adder):
        _copy(db, adder, ownership=OwnershipStatus.WITHDRAWN)
        snapshots.catch_up(db, NOW)
        assert [cell.ownership for cell in _cells(db)] == ["withdrawn"]
        assert _whole(db, Cut.HELD).copies == 0


class TestTheRegister:
    def test_a_patron_in_no_category_is_counted_under_none(self, db):
        _patron(db, "C1")
        snapshots.catch_up(db, NOW)
        row = db.query(RegisterMonth).one()
        assert (row.patron_category_id, row.registered) == (snapshots.NONE_ID, 1)

    def test_each_category_is_its_own_row(self, db):
        staff = PatronCategory(name="Staff", created_at=BEFORE)
        db.add(staff)
        db.flush()
        _patron(db, "C1", category_id=staff.id)
        _patron(db, "C2")
        snapshots.catch_up(db, NOW)
        rows = db.query(RegisterMonth).order_by(RegisterMonth.patron_category_id).all()
        assert [(row.patron_category_id, row.registered) for row in rows] == [(0, 1), (staff.id, 1)]

    def test_a_card_valid_on_the_months_last_day_is_valid(self, db):
        _patron(db, "C1", expires_on=date(2026, 11, 30))
        _patron(db, "C2", expires_on=date(2026, 11, 29))
        _patron(db, "C3")
        snapshots.catch_up(db, NOW)
        row = db.query(RegisterMonth).one()
        assert (row.registered, row.valid) == (3, 2)

    def test_a_patron_enrolled_after_the_month_ended_is_left_out(self, db):
        _patron(db, "C1", enrolled_at=datetime(2026, 12, 1, 0, 5))
        snapshots.catch_up(db, NOW)
        assert db.query(RegisterMonth).count() == 0

    def test_an_account_opened_after_the_month_ended_is_not_counted(self, db):
        early, late = _patron(db, "C1"), _patron(db, "C2")
        for patron, opened in ((early, BEFORE), (late, datetime(2026, 12, 1, 0, 5))):
            db.add(
                PatronAccount(
                    patron_id=patron.id,
                    username=patron.card_number,
                    password_hash="unused",
                    password_set_at=opened,
                    password_set_via="invite",
                    created_at=opened,
                )
            )
        db.flush()
        snapshots.catch_up(db, NOW)
        assert db.query(RegisterMonth).one().with_account == 1

    def test_an_email_and_an_exemption_are_counted(self, db):
        _patron(db, "C1", email="lee@example.org", fee_exempt=True)
        _patron(db, "C2", email="")
        snapshots.catch_up(db, NOW)
        row = db.query(RegisterMonth).one()
        assert (row.with_email, row.fee_exempt) == (1, 1)


def _hours(db, **table) -> None:
    settings_store.set_json(db, SettingKey.OPENING_HOURS, table)


class TestTheHours:
    def test_no_hours_entered_writes_no_row(self, db):
        snapshots.catch_up(db, NOW)
        assert db.query(HoursMonth).count() == 0

    def test_a_month_sums_its_open_days_spans(self, db):
        """November 2026 has five Mondays."""
        monday = [{"opens": "09:00", "closes": "12:00"}, {"opens": "14:00", "closes": "16:30"}]
        _hours(db, week={"mon": monday})
        snapshots.catch_up(db, NOW)
        row = db.query(HoursMonth).one()
        assert (row.scheduled_minutes, row.open_days, row.closed_days) == (5 * 330, 5, 25)

    def test_a_dated_closure_takes_its_day_off(self, db):
        _hours(
            db,
            week={"mon": [{"opens": "09:00", "closes": "12:00"}]},
            exceptions=[{"on": "2026-11-02", "spans": []}],
        )
        snapshots.catch_up(db, NOW)
        row = db.query(HoursMonth).one()
        assert (row.scheduled_minutes, row.open_days) == (4 * 180, 4)


class TestWhatWasOwed:
    def test_a_month_taken_writes_what_was_owed_at_its_end_by_band(self, db, adder):
        patron = _patron(db, "C1")
        for charged_at in (datetime(2026, 11, 20), datetime(2026, 12, 1, 0, 10)):
            db.add(
                Fee(
                    patron_id=patron.id,
                    kind=FeeKind.MANUAL,
                    currency="EUR",
                    amount_minor=250,
                    reason="Lost card",
                    charged_at=charged_at,
                    charged_by_user_id=adder.id,
                )
            )
        db.flush()
        snapshots.catch_up(db, NOW)
        row = db.query(BalanceMonth).one()
        assert (row.year, row.month, row.currency, row.band, row.owed_minor, row.fees) == (
            2026,
            11,
            "EUR",
            "0_30",
            250,
            1,
        )


class TestTheCatchUp:
    def test_a_first_run_takes_the_month_just_ended_alone(self, db):
        snapshots.catch_up(db, NOW)
        assert _ledger(db) == [(2026, 11, False)]

    def test_a_month_in_the_ledger_is_not_taken_again(self, db, adder):
        snapshots.catch_up(db, NOW)
        _copy(db, adder)
        snapshots.catch_up(db, NOW + timedelta(hours=1))
        assert _whole(db, Cut.HELD).copies == 0

    def test_a_month_taken_more_than_a_day_late_is_reconstructed(self, db):
        snapshots.catch_up(db, NOW + snapshots.ON_TIME)
        assert _ledger(db) == [(2026, 11, True)]

    def test_months_missed_while_down_are_taken_and_marked_reconstructed(self, db):
        db.add(SnapshotMonth(year=2026, month=8, taken_at=datetime(2026, 9, 1), reconstructed=False))
        db.flush()
        snapshots.catch_up(db, NOW)
        assert _ledger(db) == [(2026, 8, False), (2026, 9, True), (2026, 10, True), (2026, 11, False)]

    def test_a_gap_wider_than_the_cap_takes_the_latest_months(self, db):
        db.add(SnapshotMonth(year=1990, month=1, taken_at=datetime(1990, 2, 1), reconstructed=False))
        db.flush()
        snapshots.catch_up(db, NOW)
        taken = [each[:2] for each in _ledger(db)[1:]]
        assert (len(taken), taken[0], taken[-1]) == (snapshots.CATCH_UP_MONTHS_MAX, (2016, 12), (2026, 11))

    def test_a_month_a_clock_set_ahead_wrote_does_not_stop_the_months_owed(self, db):
        db.add(SnapshotMonth(year=2040, month=3, taken_at=datetime(2040, 4, 1), reconstructed=False))
        db.flush()
        snapshots.catch_up(db, NOW)
        assert _ledger(db) == [(2026, 11, False), (2040, 3, False)]

    def test_the_current_month_is_never_taken(self, db):
        snapshots.catch_up(db, NOW)
        assert db.query(SnapshotMonth).filter(SnapshotMonth.month == 12).count() == 0
