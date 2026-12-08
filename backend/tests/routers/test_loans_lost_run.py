"""Tests for backend/routers/loans.py's `POST /api/loans/lost/run`, the automatic
declare it shares with the ticker in circulation.py, and the delay before it in
routers/fees.py (ticket 844 phase 4, owner Q188)."""

from datetime import timedelta
from types import SimpleNamespace

import pytest

import circulation
import lending
import settings_store
from enums import FeeKind, OwnershipStatus, ReplacementSource, SettingKey
from models import Book, Fee, Loan, TallyMonth
from routers import loans as loans_module
from tests.helpers import rendered_records
from tests.routers.test_loans import FEE_DUE, FEE_NOW, _register_patron, _station_for

RUN = "/api/loans/lost/run"


@pytest.fixture
def clock(monkeypatch) -> SimpleNamespace:
    held = SimpleNamespace(now=FEE_NOW)
    monkeypatch.setattr(loans_module, "_now", lambda: held.now)
    return held


@pytest.fixture
def euros(db) -> None:
    """Fees in force in library mode, in euros, in Vienna, with no rule written."""
    for key, value in [
        (SettingKey.LIBRARY_MODE, "true"),
        (SettingKey.FEES_ENABLED, "true"),
        (SettingKey.FEE_CURRENCY, "EUR"),
        (SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna"),
    ]:
        settings_store.set_value(db, key, value)
    db.commit()


def _after(db, days: int | str) -> None:
    settings_store.set_value(db, SettingKey.LOST_AFTER_DAYS, str(days))
    db.commit()


def _lend(client, admin, make_book, *, due=FEE_DUE, to: dict | None = None, **book) -> dict:
    """A loan of a new copy, due at `due`, to a new patron unless `to` names the borrower."""
    copy = make_book(admin["headers"], title="Lendable")
    if book:
        edited = client.patch(f"/api/books/{copy['id']}", json=book, headers=admin["headers"])
        assert edited.status_code == 200, edited.text
    if to is None:
        to = {"loaned_to_patron_id": _register_patron(client, admin, card_number=f"C{copy['id']}")["id"]}
    body = {"book_id": copy["id"], "due_at": due.isoformat()} | to
    res = client.post("/api/loans", json=body, headers=admin["headers"])
    assert res.status_code == 201, res.text
    return res.json()


def _run(client, admin) -> int:
    res = client.post(RUN, headers=admin["headers"])
    assert res.status_code == 200, res.text
    return res.json()["declared"]


def _loan(db, loan: dict) -> Loan:
    db.expire_all()
    return db.get_one(Loan, loan["id"])


def _selected_anyway(monkeypatch, loan: dict) -> None:
    """Put `loan` into the run's selection whatever its row says now: what a
    selection taken just before a change to the row would hold."""
    selected = lending.to_declare_lost
    monkeypatch.setattr(
        lending, "to_declare_lost", lambda db, *_: [db.get_one(Loan, loan["id"]), *selected(db, *_)]
    )


def _first_of_a_batch_of_one(monkeypatch, client, admin, make_book) -> None:
    """Shrink the batch to one and lend a loan to declare after the one already
    lent: a selection that took the first and skipped it would declare nothing,
    and every later run would stall behind it."""
    monkeypatch.setattr(circulation, "LOST_BATCH", 1)
    _lend(client, admin, make_book)


def _replacements(db) -> int:
    return db.query(Fee).filter(Fee.kind == FeeKind.REPLACEMENT).count()


def _losses_and_claims(db) -> dict[str, int]:
    db.expire_all()
    rows = db.query(TallyMonth).filter(TallyMonth.measure.in_(["lost", "claimed", "claim_lost"]))
    return {row.measure: row.value for row in rows}


@pytest.mark.usefixtures("euros", "clock")
class TestWhichLoansAreDeclared:
    def test_no_delay_set_declares_nothing(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book)
        assert _run(client, admin) == 0
        assert _loan(db, loan).lost_at is None

    def test_a_loan_the_delay_past_due_is_declared(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book)
        _after(db, 5)
        assert _run(client, admin) == 1
        assert _loan(db, loan).lost_at == FEE_NOW

    def test_a_loan_a_day_short_of_the_delay_is_not(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book)
        _after(db, 6)
        assert _run(client, admin) == 0
        assert _loan(db, loan).lost_at is None

    def test_the_days_are_counted_in_the_librarys_zone(self, client, admin, make_book, db):
        """Due at 23:30 UTC, already the next day in Vienna: six UTC dates back, five local ones."""
        due = (FEE_NOW - timedelta(days=6)).replace(hour=23, minute=30)
        loan = _lend(client, admin, make_book, due=due)
        _after(db, 6)
        assert _run(client, admin) == 0
        assert _loan(db, loan).lost_at is None

    def test_a_claimed_loan_is_never_declared(self, client, admin, make_book, db, monkeypatch):
        loan = _lend(client, admin, make_book)
        assert client.post(f"/api/loans/{loan['id']}/claim", headers=admin["headers"]).status_code == 200
        _first_of_a_batch_of_one(monkeypatch, client, admin, make_book)
        _after(db, 1)
        assert (_run(client, admin), _loan(db, loan).lost_at) == (1, None)

    def test_a_members_loan_is_never_declared(self, client, admin, member, make_book, db, monkeypatch):
        loan = _lend(client, admin, make_book, to={"loaned_to_user_id": member["user"]["id"]})
        _first_of_a_batch_of_one(monkeypatch, client, admin, make_book)
        _after(db, 1)
        assert (_run(client, admin), _loan(db, loan).lost_at) == (1, None)

    def test_a_loan_to_a_typed_name_is_never_declared(self, client, admin, make_book, db, monkeypatch):
        loan = _lend(client, admin, make_book, to={"loaned_to_name": "Kim"})
        _first_of_a_batch_of_one(monkeypatch, client, admin, make_book)
        _after(db, 1)
        assert (_run(client, admin), _loan(db, loan).lost_at) == (1, None)

    def test_a_loan_with_no_due_date_is_never_declared(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book)
        _loan(db, loan).due_at = None
        db.commit()
        _after(db, 1)
        assert _run(client, admin) == 0

    def test_a_trashed_copy_is_never_declared(self, client, admin, make_book, db):
        """A trash refuses a lent copy (Q229), so the row is trashed by hand, as an older one could be."""
        loan = _lend(client, admin, make_book)
        db.get_one(Book, loan["book_id"]).deleted_at = FEE_NOW
        db.commit()
        _after(db, 1)
        assert _run(client, admin) == 0

    def test_a_patrons_loan_of_a_private_copy_is_declared(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book)
        private = {"is_private": True}
        made = client.patch(f"/api/books/{loan['book_id']}/privacy", json=private, headers=admin["headers"])
        assert made.status_code == 200, made.text
        _after(db, 1)
        assert _run(client, admin) == 1
        assert _loan(db, loan).lost_at == FEE_NOW

    def test_a_reading_room_loan_is_never_declared(self, client, admin, make_book, db, monkeypatch):
        loan = _lend(client, admin, make_book)
        _loan(db, loan).in_building = True
        db.commit()
        _first_of_a_batch_of_one(monkeypatch, client, admin, make_book)
        _after(db, 1)
        assert (_run(client, admin), _loan(db, loan).lost_at) == (1, None)

    def test_nothing_is_declared_in_a_household(self, client, admin, make_book, db):
        _lend(client, admin, make_book)
        _after(db, 1)
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        db.commit()
        assert _run(client, admin) == 0

    def test_one_run_declares_no_more_than_a_batch(self, client, admin, make_book, db, monkeypatch):
        monkeypatch.setattr(circulation, "LOST_BATCH", 1)
        _lend(client, admin, make_book)
        _lend(client, admin, make_book)
        _after(db, 1)
        assert (_run(client, admin), _run(client, admin), _run(client, admin)) == (1, 1, 0)


@pytest.mark.usefixtures("euros", "clock")
class TestWhatADeclareWrites:
    def test_the_copy_is_charged_its_price_with_nobody_named(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book, purchase_price_minor=1234, purchase_currency="EUR")
        _after(db, 1)
        _run(client, admin)
        db.expire_all()
        fee = db.query(Fee).filter(Fee.kind == FeeKind.REPLACEMENT).one()
        row = db.get_one(Loan, loan["id"])
        assert (fee.amount_minor, fee.replacement_source, fee.charged_by_user_id, fee.loan_id) == (
            1234,
            ReplacementSource.PRICE,
            None,
            loan["id"],
        )
        lost = (row.lost_by_user_id, row.returned_at, row.book.ownership)
        assert lost == (None, FEE_NOW, OwnershipStatus.LOST)

    def test_a_second_run_declares_and_charges_nothing_again(self, client, admin, make_book, db):
        _lend(client, admin, make_book, purchase_price_minor=1234, purchase_currency="EUR")
        _after(db, 1)
        assert (_run(client, admin), _run(client, admin)) == (1, 0)
        assert db.query(Fee).filter(Fee.kind == FeeKind.REPLACEMENT).count() == 1

    def test_a_loan_returned_after_the_selection_is_skipped_and_the_rest_stand(
        self, client, admin, make_book, db, monkeypatch
    ):
        back = _lend(client, admin, make_book, purchase_price_minor=500, purchase_currency="EUR")
        out = _lend(client, admin, make_book)
        returned = client.put(f"/api/loans/{back['id']}/return", headers=admin["headers"])
        assert returned.status_code == 200, returned.text
        selected = lending.to_declare_lost
        monkeypatch.setattr(
            lending, "to_declare_lost", lambda db, *_: [db.get_one(Loan, back["id"]), *selected(db, *_)]
        )
        _after(db, 1)
        assert _run(client, admin) == 1
        assert (_loan(db, back).lost_at, _loan(db, out).lost_at) == (None, FEE_NOW)
        assert db.query(Fee).filter(Fee.kind == FeeKind.REPLACEMENT).count() == 0

    def test_a_loan_claimed_after_the_selection_is_skipped(self, client, admin, make_book, db, monkeypatch):
        loan = _lend(client, admin, make_book, purchase_price_minor=500, purchase_currency="EUR")
        assert client.post(f"/api/loans/{loan['id']}/claim", headers=admin["headers"]).status_code == 200
        _selected_anyway(monkeypatch, loan)
        _after(db, 1)
        assert _run(client, admin) == 0
        assert (_loan(db, loan).lost_at, _replacements(db)) == (None, 0)
        assert _losses_and_claims(db) == {"claimed": 1}

    def test_a_loan_renewed_after_the_selection_is_skipped(self, client, admin, make_book, db, monkeypatch):
        loan = _lend(client, admin, make_book, purchase_price_minor=500, purchase_currency="EUR")
        _loan(db, loan).due_at = FEE_NOW + timedelta(days=14)
        db.commit()
        _selected_anyway(monkeypatch, loan)
        _after(db, 1)
        assert _run(client, admin) == 0
        assert (_loan(db, loan).lost_at, _replacements(db)) == (None, 0)

    def test_a_loan_moved_to_the_reading_room_after_the_selection_is_skipped(
        self, client, admin, make_book, db, monkeypatch
    ):
        loan = _lend(client, admin, make_book, purchase_price_minor=500, purchase_currency="EUR")
        _loan(db, loan).in_building = True
        db.commit()
        _selected_anyway(monkeypatch, loan)
        _after(db, 1)
        assert _run(client, admin) == 0
        assert (_loan(db, loan).lost_at, _replacements(db)) == (None, 0)

    def test_a_declare_is_logged_by_its_ids(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book)
        _after(db, 1)
        with rendered_records() as records:
            _run(client, admin)
        (lost,) = [record for record in records if record["event"] == "loan.lost"]
        assert (lost["loan_id"], lost["book_id"]) == (loan["id"], loan["book_id"])


@pytest.mark.usefixtures("euros", "clock")
class TestWhoMayRunIt:
    def test_a_member_is_refused(self, client, member):
        assert client.post(RUN, headers=member["headers"]).status_code == 403

    def test_a_station_is_refused(self, client, admin):
        assert client.post(RUN, headers=_station_for(client, admin)).status_code == 401


@pytest.mark.usefixtures("euros")
class TestTheDelaySetting:
    def _put(self, client, admin, **body):
        body = {"enabled": True, "currency": "EUR"} | body
        return client.put("/api/fees/settings", json=body, headers=admin["headers"])

    def test_a_delay_is_stored_and_answered(self, client, admin):
        assert self._put(client, admin, lost_after_days=30).json()["lost_after_days"] == 30
        assert client.get("/api/fees/settings", headers=admin["headers"]).json()["lost_after_days"] == 30

    def test_a_delay_left_out_is_kept(self, client, admin):
        self._put(client, admin, lost_after_days=30)
        assert self._put(client, admin).json()["lost_after_days"] == 30

    def test_null_clears_the_delay(self, client, admin):
        self._put(client, admin, lost_after_days=30)
        assert self._put(client, admin, lost_after_days=None).json()["lost_after_days"] is None

    def test_a_stored_delay_of_other_digits_reads_as_never(self, db):
        """A superscript two passes `isdigit()` and `int()` raises on it."""
        _after(db, "\N{SUPERSCRIPT TWO}")
        assert circulation.lost_after_days(db) is None

    @pytest.mark.parametrize("days", [0, 3651])
    def test_a_delay_out_of_bounds_is_refused(self, client, admin, days):
        assert self._put(client, admin, lost_after_days=days).status_code == 422
