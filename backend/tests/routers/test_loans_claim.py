"""Tests for backend/routers/loans.py: a loan claimed returned, which stays open
and stops the chase and the late days at the claim (ticket 844, owner Q189)."""

from datetime import timedelta
from types import SimpleNamespace

import pytest

import fees
import lending
import settings_store
from enums import FeePer, SettingKey
from models import Book, Fee, Loan, TallyMonth
from routers import loans as loans_module
from schemas.fees import FeeTermsIn
from tests.routers.test_loans import (
    DESK,
    FEE_DUE,
    FEE_NOW,
    _register_patron,
    _station_for,
    lend_due_then,
    library_mode,
)

#: Two days after the due date: a claim here leaves two late days owed.
CLAIMED_AT = FEE_DUE + timedelta(days=2)


@pytest.fixture
def clock(monkeypatch) -> SimpleNamespace:
    held = SimpleNamespace(now=FEE_NOW)
    monkeypatch.setattr(loans_module, "_now", lambda: held.now)
    return held


@pytest.fixture
def charging(db, admin) -> None:
    """Fees in force in library mode, under a default rule of 50 a day.
    Asked for before `loan`, so the loan is stamped with the rule."""
    for key, value in [
        (SettingKey.LIBRARY_MODE, "true"),
        (SettingKey.FEES_ENABLED, "true"),
        (SettingKey.FEE_CURRENCY, "EUR"),
        (SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna"),
    ]:
        settings_store.set_value(db, key, value)
    terms = FeeTermsIn(amount_minor=50, per=FeePer.DAY)
    fees.set_rule(db, (None, None), terms, admin["user"]["id"], FEE_NOW)
    db.commit()


@pytest.fixture
def library(db) -> None:
    library_mode(db)
    db.commit()


@pytest.fixture
def loan(client, admin, make_book, library) -> dict:
    """An open loan to a patron, due at `FEE_DUE`, with the patron's id beside it."""
    book = make_book(admin["headers"], title="Lendable")
    patron = _register_patron(client, admin)
    res = lend_due_then(
        client,
        {"book_id": book["id"], "loaned_to_patron_id": patron["id"], "due_at": FEE_DUE.isoformat()},
        admin["headers"],
    )
    assert res.status_code == 201, res.text
    return res.json() | {"patron_id": patron["id"]}


def _claim(client, headers, loan: dict):
    return client.post(f"/api/loans/{loan['id']}/claim", headers=headers)


def _withdraw(client, headers, loan: dict):
    return client.delete(f"/api/loans/{loan['id']}/claim", headers=headers)


def _return(client, headers, loan: dict):
    return client.put(f"/api/loans/{loan['id']}/return", headers=headers)


def _fees(db) -> list[tuple[int, int]]:
    db.expire_all()
    return [(fee.amount_minor, fee.late_days) for fee in db.query(Fee).order_by(Fee.id)]


def _overdue_ids(client, headers) -> set[int]:
    return {row["id"] for row in client.get("/api/loans/overdue", headers=headers).json()["items"]}


class TestClaimingAReturn:
    def test_the_loan_stays_open_with_the_claim_and_who_made_it(self, client, admin, loan, db, clock):
        clock.now = CLAIMED_AT
        res = _claim(client, admin["headers"], loan)
        assert res.status_code == 200, res.text
        assert (res.json()["returned_at"], res.json()["is_overdue"]) == (None, False)
        db.expire_all()
        row = db.get(Loan, loan["id"])
        assert (row.returned_at, row.claimed_returned_at, row.claimed_by_user_id) == (
            None,
            CLAIMED_AT,
            admin["user"]["id"],
        )

    def test_a_claimed_loan_leaves_the_overdue_list(self, client, admin, loan, clock):
        assert loan["id"] in _overdue_ids(client, admin["headers"])
        assert _claim(client, admin["headers"], loan).status_code == 200
        assert loan["id"] not in _overdue_ids(client, admin["headers"])

    def test_a_second_claim_answers_409_claimed_and_counts_nothing(self, client, admin, loan, db, clock):
        assert _claim(client, admin["headers"], loan).status_code == 200
        res = _claim(client, admin["headers"], loan)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.CLAIMED)
        assert _claims_counted(db) == {"claimed": 1}

    def test_a_claim_on_a_returned_loan_answers_409_not_out(self, client, admin, loan, clock):
        assert _return(client, admin["headers"], loan).status_code == 200
        res = _claim(client, admin["headers"], loan)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.NOT_OUT)

    def test_a_member_is_refused_403(self, client, member, loan, clock):
        assert _claim(client, member["headers"], loan).status_code == 403

    def test_a_household_has_no_claim(self, client, admin, loan, db, clock):
        library_mode(db, on=False)
        db.commit()
        assert _claim(client, admin["headers"], loan).status_code == 404


class TestTheLateDaysStopAtTheClaim:
    def test_a_return_after_the_claim_is_charged_only_to_the_claim(
        self, client, admin, charging, loan, db, clock
    ):
        clock.now = CLAIMED_AT
        assert _claim(client, admin["headers"], loan).status_code == 200
        clock.now = FEE_NOW + timedelta(days=20)
        assert _return(client, admin["headers"], loan).status_code == 200
        assert _fees(db) == [(100, 2)]

    def test_what_a_claimed_loan_accrues_stops_rising(self, client, admin, charging, loan, clock):
        clock.now = CLAIMED_AT
        assert _claim(client, admin["headers"], loan).status_code == 200
        clock.now = FEE_NOW + timedelta(days=20)
        rows = client.get("/api/loans", headers=admin["headers"]).json()["items"]
        row = next(row for row in rows if row["id"] == loan["id"])
        assert row["accruing_minor"] == 100

    def test_a_declare_from_a_claim_is_charged_only_to_the_claim(
        self, client, admin, charging, loan, db, clock
    ):
        clock.now = CLAIMED_AT
        assert _claim(client, admin["headers"], loan).status_code == 200
        clock.now = FEE_NOW
        assert client.post(f"/api/loans/{loan['id']}/lost", headers=admin["headers"]).status_code == 200
        assert _fees(db) == [(100, 2)]

    def test_a_desk_return_after_the_claim_is_charged_only_to_the_claim(
        self, client, admin, charging, loan, db, clock
    ):
        clock.now = CLAIMED_AT
        assert _claim(client, admin["headers"], loan).status_code == 200
        clock.now = FEE_NOW
        res = client.post(f"{DESK}/return", json={"book_id": loan["book_id"]}, headers=admin["headers"])
        assert res.status_code == 200, res.text
        assert _fees(db) == [(100, 2)]


class TestWithdrawingAClaim:
    def test_it_clears_the_claim_and_the_loan_is_chased_again(self, client, admin, loan, db, clock):
        assert _claim(client, admin["headers"], loan).status_code == 200
        res = _withdraw(client, admin["headers"], loan)
        assert res.status_code == 200, res.text
        db.expire_all()
        row = db.get(Loan, loan["id"])
        assert (row.claimed_returned_at, row.claimed_by_user_id) == (None, None)
        assert loan["id"] in _overdue_ids(client, admin["headers"])

    def test_the_late_days_count_from_the_due_date_again(self, client, admin, charging, loan, db, clock):
        clock.now = CLAIMED_AT
        assert _claim(client, admin["headers"], loan).status_code == 200
        assert _withdraw(client, admin["headers"], loan).status_code == 200
        clock.now = FEE_NOW
        assert _return(client, admin["headers"], loan).status_code == 200
        assert _fees(db) == [(250, 5)]

    def test_a_loan_with_no_claim_answers_409_not_claimed(self, client, admin, loan, clock):
        res = _withdraw(client, admin["headers"], loan)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.NOT_CLAIMED)

    def test_a_returned_loan_keeps_its_claim_and_answers_409_not_out(self, client, admin, loan, db, clock):
        assert _claim(client, admin["headers"], loan).status_code == 200
        assert _return(client, admin["headers"], loan).status_code == 200
        res = _withdraw(client, admin["headers"], loan)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.NOT_OUT)
        db.expire_all()
        assert db.get(Loan, loan["id"]).claimed_returned_at is not None

    def test_a_member_is_refused_403(self, client, admin, member, loan, clock):
        assert _claim(client, admin["headers"], loan).status_code == 200
        assert _withdraw(client, member["headers"], loan).status_code == 403


class TestThePatronRecord:
    def test_a_claimed_loan_is_still_held_and_the_claims_are_counted(self, client, admin, loan, clock):
        clock.now = CLAIMED_AT
        assert _claim(client, admin["headers"], loan).status_code == 200
        record = client.get(f"/api/patrons/{loan['patron_id']}", headers=admin["headers"]).json()
        assert [(held["id"], held["claimed_returned_at"] is not None) for held in record["open_loans"]] == [
            (loan["id"], True)
        ]
        assert record["claims"] == 1

    def test_a_claim_still_counts_once_the_loan_is_back(self, client, admin, loan, clock):
        assert _claim(client, admin["headers"], loan).status_code == 200
        assert _return(client, admin["headers"], loan).status_code == 200
        record = client.get(f"/api/patrons/{loan['patron_id']}", headers=admin["headers"]).json()
        assert record["claims"] == 1


class TestARenewalOfAClaim:
    def test_the_desk_refuses_it_claimed_returned_and_the_loan_keeps_its_due_date(
        self, client, admin, loan, db, clock
    ):
        """Owner, Q242: a renewal says the patron has the copy, which the claim denies."""
        assert _claim(client, admin["headers"], loan).status_code == 200
        res = client.post(f"{DESK}/renew", json={"book_id": loan["book_id"]}, headers=admin["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, lending.CLAIMED_RETURNED)
        db.expire_all()
        row = db.get(Loan, loan["id"])
        assert (row.renewals, row.due_at) == (0, FEE_DUE)


class TestAStationTakesNoClaim:
    """Owner, Q243: claims returned are taken from a staff session, never a station."""

    def test_a_station_enrolled_for_an_admin_may_not_claim(self, client, admin, loan, db, clock):
        res = _claim(client, _station_for(client, admin), loan)
        assert res.status_code == 401
        db.expire_all()
        assert db.get(Loan, loan["id"]).claimed_returned_at is None

    def test_a_station_enrolled_for_an_admin_may_not_withdraw_a_claim(self, client, admin, loan, db, clock):
        assert _claim(client, admin["headers"], loan).status_code == 200
        res = _withdraw(client, _station_for(client, admin), loan)
        assert res.status_code == 401
        db.expire_all()
        assert db.get(Loan, loan["id"]).claimed_returned_at is not None


class TestAClaimOnACopyTheAdminCannotSee:
    """`Loans.claims_of` and the claim routes start at `Loans.seen_by`: another
    member's private copy lent to the patron is neither counted nor claimable."""

    @staticmethod
    def _private_loan_to(db, member, patron_id: int, *, claimed: bool) -> int:
        book = Book(title="Members only", is_private=True, added_by_user_id=member["user"]["id"])
        db.add(book)
        db.flush()
        row = Loan(
            book_id=book.id,
            loaned_to_patron_id=patron_id,
            loaned_by_user_id=member["user"]["id"],
            loaned_at=FEE_NOW - timedelta(days=20),
            due_at=FEE_DUE,
            claimed_returned_at=CLAIMED_AT if claimed else None,
            claimed_by_user_id=member["user"]["id"] if claimed else None,
        )
        db.add(row)
        db.commit()
        return row.id

    def test_its_claim_is_not_counted_on_the_patron_record(self, client, admin, member, loan, db, clock):
        self._private_loan_to(db, member, loan["patron_id"], claimed=True)
        record = client.get(f"/api/patrons/{loan['patron_id']}", headers=admin["headers"]).json()
        assert record["claims"] == 0

    def test_a_claim_on_it_answers_404(self, client, admin, member, loan, db, clock):
        hidden = self._private_loan_to(db, member, loan["patron_id"], claimed=False)
        assert _claim(client, admin["headers"], {"id": hidden}).status_code == 404
        db.expire_all()
        assert db.get(Loan, hidden).claimed_returned_at is None


class TestTheStaffRecord:
    def test_an_open_loan_carries_its_claim_date(self, client, admin, loan, clock):
        clock.now = CLAIMED_AT
        assert _claim(client, admin["headers"], loan).status_code == 200
        record = client.get(f"/api/patron-records/{loan['patron_id']}", headers=admin["headers"]).json()
        assert [held["claimed_returned_at"] for held in record["open_loans"]] == [
            f"{CLAIMED_AT.isoformat()}Z"
        ]


def _claims_counted(db) -> dict[str, int]:
    db.expire_all()
    return {row.measure: row.value for row in db.query(TallyMonth) if row.measure.startswith("claim")}


class TestTheClaimsCounted:
    def test_a_claim_counts_once(self, client, admin, loan, db, clock):
        assert _claim(client, admin["headers"], loan).status_code == 200
        assert _claims_counted(db) == {"claimed": 1}

    def test_a_withdrawal_counts_the_claim_withdrawn(self, client, admin, loan, db, clock):
        assert _claim(client, admin["headers"], loan).status_code == 200
        assert _withdraw(client, admin["headers"], loan).status_code == 200
        assert _claims_counted(db) == {"claimed": 1, "claim_withdrawn": 1}
