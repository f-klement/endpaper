"""Tests for backend/routers/loans.py: a copy still out, scanned at the desk's
checkout and confirmed, returned and lent in one step (ticket 856, owner Q231)."""

from types import SimpleNamespace

import pytest

import fees
import settings_store
from enums import FeePer, HoldState, PickupState, SettingKey, StaffAction
from models import Fee, Hold, Loan, Pickup, StaffActionEntry
from routers import loans as loans_module
from schemas.fees import FeeTermsIn
from tests.routers.test_loans import (
    DESK,
    FEE_DUE,
    FEE_NOW,
    SCANNED_ISBN,
    _a_copy_of,
    _lend_to_a_name,
    _on_an_approval_shelf,
    _register_patron,
    _station_for,
    _terms,
    lend_due_then,
)


@pytest.fixture
def clock(monkeypatch) -> SimpleNamespace:
    held = SimpleNamespace(now=FEE_NOW)
    monkeypatch.setattr(loans_module, "_now", lambda: held.now)
    return held


@pytest.fixture
def charging(db, admin) -> None:
    """Library mode with fees in force, at 50 a day under the default rule."""
    for key, value in [
        (SettingKey.LIBRARY_MODE, "true"),
        (SettingKey.FEES_ENABLED, "true"),
        (SettingKey.FEE_CURRENCY, "EUR"),
        (SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna"),
    ]:
        settings_store.set_value(db, key, value)
    fees.set_rule(db, (None, None), FeeTermsIn(amount_minor=50, per=FeePer.DAY), admin["user"]["id"], FEE_NOW)
    db.commit()


@pytest.fixture
def book(admin, make_book) -> dict:
    return make_book(admin["headers"], title="Lendable")


@pytest.fixture
def out(client, admin, book, charging, clock) -> SimpleNamespace:
    """The copy out to one patron, five days late, and a second patron at the desk with their card."""
    before = _register_patron(client, admin, card_number="C1")
    at_the_desk = _register_patron(client, admin, card_number="C2")
    body = {"book_id": book["id"], "loaned_to_patron_id": before["id"], "due_at": FEE_DUE.isoformat()}
    res = lend_due_then(client, body, admin["headers"])
    assert res.status_code == 201, res.text
    return SimpleNamespace(loan_id=res.json()["id"], before=before["id"], at_the_desk=at_the_desk["id"])


def _checkout(client, headers, book_id: int, card: str = "C2", **acknowledged):
    body = {"book_id": book_id, "card_number": card} | acknowledged
    return client.post(f"{DESK}/checkout", json=body, headers=headers)


def _open_loan(db, book_id: int) -> Loan:
    db.expire_all()
    return db.query(Loan).filter(Loan.book_id == book_id, Loan.returned_at.is_(None)).one()


def _unchanged(db, book_id: int, out: SimpleNamespace) -> None:
    """The old loan still open and charged nothing, and nothing logged as taken back."""
    assert _open_loan(db, book_id).id == out.loan_id
    assert db.query(Fee).count() == 0
    assert db.query(StaffActionEntry).filter_by(action=StaffAction.LOAN_RETURNED).count() == 0


class TestACopyStillOutIsReturnedAndLentInOneStep:
    def test_unconfirmed_it_answers_already_out_and_changes_nothing(self, client, admin, book, db, out):
        res = _checkout(client, admin["headers"], book["id"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.ALREADY_OUT)
        _unchanged(db, book["id"], out)

    def test_confirmed_the_old_loan_closes_and_the_card_holder_borrows_it(self, client, admin, book, db, out):
        res = _checkout(client, admin["headers"], book["id"], acknowledge_still_out=True)
        assert (res.status_code, res.json()["outcome"]) == (200, "done"), res.text
        assert db.get(Loan, out.loan_id).returned_at == FEE_NOW
        assert _open_loan(db, book["id"]).loaned_to_patron_id == out.at_the_desk

    def test_the_previous_borrower_is_charged_the_late_fee_a_desk_return_charges(
        self, client, admin, book, db, out
    ):
        _checkout(client, admin["headers"], book["id"], acknowledge_still_out=True)
        db.expire_all()
        fee = db.query(Fee).one()
        charged = (fee.amount_minor, fee.late_days, fee.loan_id, fee.patron_id)
        assert charged == (250, 5, out.loan_id, out.before)

    def test_the_staff_action_log_names_who_took_it_back(self, client, member, admin, book, db, out):
        res = _checkout(client, member["headers"], book["id"], acknowledge_still_out=True)
        assert res.status_code == 200, res.text
        entry = db.query(StaffActionEntry).filter_by(action=StaffAction.LOAN_RETURNED).one()
        assert (entry.loan_id, entry.by_user_id) == (out.loan_id, member["user"]["id"])

    def test_a_copy_back_since_the_409_lends_as_any_copy_in(self, client, admin, book, db, out):
        back = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert back.status_code == 200, back.text
        res = _checkout(client, admin["headers"], book["id"], acknowledge_still_out=True)
        assert res.status_code == 200, res.text
        assert _open_loan(db, book["id"]).loaned_to_patron_id == out.at_the_desk
        assert db.query(Fee).count() == 1


class TestARefusedLendReturnsNothing:
    def test_a_patron_at_the_loan_limit_leaves_the_old_loan_open_and_uncharged(
        self, client, admin, make_book, book, db, out
    ):
        limit = _terms(max_concurrent_loans=1)
        client.put("/api/loans/circulation/rule", json=limit, headers=admin["headers"])
        other = make_book(admin["headers"])
        assert _checkout(client, admin["headers"], other["id"]).status_code == 200
        res = _checkout(client, admin["headers"], book["id"], acknowledge_still_out=True)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.LOAN_LIMIT)
        _unchanged(db, book["id"], out)

    def test_a_station_is_refused_403_and_returns_nothing(self, client, admin, book, db, out):
        res = _checkout(client, _station_for(client, admin), book["id"], acknowledge_still_out=True)
        assert res.status_code == 403
        assert isinstance(res.json()["detail"], str)
        _unchanged(db, book["id"], out)

    def test_a_members_checkout_of_an_approval_copy_answers_already_out_and_returns_nothing(
        self, client, admin, member, book, db, out
    ):
        _on_an_approval_shelf(client, admin, book)
        res = _checkout(client, member["headers"], book["id"], acknowledge_still_out=True)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.ALREADY_OUT)
        _unchanged(db, book["id"], out)


class TestAScanNamingSeveralCopiesClosesNoLoan:
    def test_two_copies_of_one_isbn_both_out_ask_which_and_stay_out(
        self, client, admin, make_book, book, db, out
    ):
        other = _a_copy_of(SCANNED_ISBN, make_book(admin["headers"])["id"], db)
        _a_copy_of(SCANNED_ISBN, book["id"], db)
        _lend_to_a_name(client, admin, other)
        body = {"scanned": SCANNED_ISBN, "card_number": "C2", "acknowledge_still_out": True}
        res = client.post(f"{DESK}/checkout", json=body, headers=admin["headers"])
        assert res.status_code == 200, res.text
        picked = sorted(copy["book_id"] for copy in res.json()["copies"])
        assert (res.json()["outcome"], picked) == ("choose", sorted([book["id"], other]))
        _unchanged(db, book["id"], out)
        assert _open_loan(db, other).loaned_to_patron_id is None


class TestTheHoldQueueComesFirst:
    @pytest.fixture
    def waiting(self, client, admin, book, out) -> int:
        """A third patron in the title's queue; their id."""
        patron = _register_patron(client, admin, card_number="C3")
        body = {"book_id": book["id"], "patron_id": patron["id"]}
        assert client.post("/api/holds", json=body, headers=admin["headers"]).status_code == 201
        return patron["id"]

    def test_a_copy_another_patron_waits_for_is_refused_and_stays_out(
        self, client, admin, book, db, out, waiting
    ):
        res = _checkout(client, admin["headers"], book["id"], acknowledge_still_out=True)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.HELD_FOR_ANOTHER)
        _unchanged(db, book["id"], out)
        assert db.query(Pickup).count() == 0
        assert db.query(Hold).one().state == HoldState.WAITING

    def test_the_patron_first_in_the_queue_collects_it(self, client, admin, book, db, out, waiting):
        res = _checkout(client, admin["headers"], book["id"], card="C3", acknowledge_still_out=True)
        assert res.status_code == 200, res.text
        assert _open_loan(db, book["id"]).loaned_to_patron_id == waiting
        assert (db.query(Pickup).one().state, db.query(Hold).one().state) == (
            PickupState.COLLECTED,
            HoldState.FILLED,
        )
