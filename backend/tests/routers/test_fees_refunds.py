"""Tests for backend/routers/fees.py: a found copy's refund, given at the desk
and voided by an admin (ticket 844 phase 3, owner Q186, Q187 and Q233)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

import fees
import patrons
from enums import SettingKey
from models import AppendOnlyRefused, Fee, Receipt, Refund
from tests.routers.test_fees import _station
from tests.routers.test_loans import FEE_NOW, _register_patron
from tests.routers.test_loans_lost_charge import (  # noqa: F401  (fixtures)
    _declare,
    _found,
    _lend,
    _pay,
    _replacement,
    _set,
    charging,
    clock,
    euros,
)


def _refund(client, headers, loan: dict, fee_id: int, amount: int, key: str | None = None, patron=None):
    body = {"fee_id": fee_id, "amount_minor": amount, "method": "cash", "request_key": key or str(uuid4())}
    return client.post(f"/api/patrons/{patron or loan['patron_id']}/refunds", json=body, headers=headers)


def _void(client, headers, refund_id: int):
    return client.post(f"/api/refunds/{refund_id}/void", json={"reason": "Gave too much"}, headers=headers)


def _box(client, admin, loan: dict) -> dict:
    res = client.get(f"/api/patrons/{loan['patron_id']}/fees", headers=admin["headers"])
    assert res.status_code == 200, res.text
    return res.json()


def _due(client, admin, loan: dict) -> int:
    return next(f for f in _box(client, admin, loan)["fees"] if f["kind"] == "replacement")[
        "refund_due_minor"
    ]


@pytest.fixture
def paid_and_found(request, client, admin, make_book, db) -> dict:
    """A lost copy whose replacement of 1234 was paid 1000 and which was then
    found: 1000 is due back. Carries the replacement's id and the receipt's.
    The two shared fixtures are asked by name: a parameter named for an
    imported fixture is a redefinition to ruff (F811)."""
    for name in ("charging", "clock"):
        request.getfixturevalue(name)
    loan = _lend(client, admin, make_book, purchase_price_minor=1234)
    assert _declare(client, admin["headers"], loan).status_code == 200
    fee_id = _replacement(db).id
    receipt = _pay(client, admin, loan, fee_id, 1000)
    assert _found(client, admin, loan).status_code == 200
    return loan | {"fee_id": fee_id, "receipt_id": receipt["id"]}


class TestGivingARefund:
    def test_a_refund_of_what_is_due_leaves_nothing_due_and_no_balance_moved(
        self, client, admin, paid_and_found
    ):
        before = _box(client, admin, paid_and_found)["owed_minor"]
        res = _refund(client, admin["headers"], paid_and_found, paid_and_found["fee_id"], 1000)
        assert (res.status_code, res.json()["amount_minor"]) == (201, 1000), res.text
        assert (_due(client, admin, paid_and_found), _box(client, admin, paid_and_found)["owed_minor"]) == (
            0,
            before,
        )

    def test_a_part_refund_leaves_the_rest_due(self, client, admin, paid_and_found):
        _refund(client, admin["headers"], paid_and_found, paid_and_found["fee_id"], 400)
        assert _due(client, admin, paid_and_found) == 600

    def test_a_refund_above_what_is_due_is_422(self, client, admin, paid_and_found):
        res = _refund(client, admin["headers"], paid_and_found, paid_and_found["fee_id"], 1001)
        assert (res.status_code, res.json()["detail"][0]["type"]) == (422, "over_refund"), res.text

    def test_a_second_refund_past_the_first_is_422(self, client, admin, paid_and_found):
        _refund(client, admin["headers"], paid_and_found, paid_and_found["fee_id"], 700)
        res = _refund(client, admin["headers"], paid_and_found, paid_and_found["fee_id"], 301)
        assert res.status_code == 422, res.text

    @pytest.mark.usefixtures("charging", "clock")
    def test_a_processing_fee_is_never_refunded(self, client, admin, make_book, db):
        _set(db, SettingKey.LOST_PROCESSING_MINOR, "300")
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        _declare(client, admin["headers"], loan)
        processing = db.query(Fee).filter(Fee.kind == "processing").one().id
        _pay(client, admin, loan, processing, 300)
        _found(client, admin, loan)
        assert _refund(client, admin["headers"], loan, processing, 1).status_code == 422

    @pytest.mark.usefixtures("charging", "clock")
    def test_an_unfound_paid_replacement_is_never_refunded(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        _declare(client, admin["headers"], loan)
        _pay(client, admin, loan, _replacement(db).id, 1234)
        assert _refund(client, admin["headers"], loan, _replacement(db).id, 1).status_code == 422

    def test_another_patrons_fee_is_400(self, client, admin, paid_and_found, make_book, db):
        other = _lend(client, admin, make_book, patron=_register_patron(client, admin, card_number="C2"))
        res = _refund(client, admin["headers"], other, paid_and_found["fee_id"], 1)
        assert (res.status_code, res.json()["detail"]["code"]) == (400, "fee_not_refundable"), res.text

    def test_the_same_key_twice_is_one_refund(self, client, admin, paid_and_found, db):
        key = str(uuid4())
        first = _refund(client, admin["headers"], paid_and_found, paid_and_found["fee_id"], 300, key)
        again = _refund(client, admin["headers"], paid_and_found, paid_and_found["fee_id"], 300, key)
        assert (first.status_code, again.status_code, again.json()["id"]) == (201, 200, first.json()["id"])
        assert db.query(Refund).count() == 1

    def test_another_patrons_key_is_409(self, client, admin, paid_and_found, make_book):
        key = str(uuid4())
        _refund(client, admin["headers"], paid_and_found, paid_and_found["fee_id"], 300, key)
        other = _lend(client, admin, make_book, patron=_register_patron(client, admin, card_number="C2"))
        res = _refund(client, admin["headers"], other, paid_and_found["fee_id"], 300, key)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "request_key_taken")


class TestWhoGivesARefund:
    def test_a_station_gives_one_marked_as_given_there(self, client, admin, paid_and_found):
        res = _refund(client, _station(client, admin), paid_and_found, paid_and_found["fee_id"], 1000)
        assert (res.status_code, res.json()["at_station"]) == (201, True), res.text

    def test_a_station_a_member_enrolled_gives_one(self, client, admin, member, paid_and_found):
        """Owner, Q233: any station, whoever enrolled it."""
        station = _station(client, admin, member)
        assert _refund(client, station, paid_and_found, paid_and_found["fee_id"], 1000).status_code == 201

    def test_a_member_in_their_own_session_is_403(self, client, member, paid_and_found, db):
        res = _refund(client, member["headers"], paid_and_found, paid_and_found["fee_id"], 1000)
        assert (res.status_code, db.query(Refund).count()) == (403, 0)

    def test_a_station_reads_the_fee_due_back_though_nothing_is_owed_on_it(
        self, client, admin, member, paid_and_found
    ):
        station = _station(client, admin, member)
        bill = client.get(f"/api/patrons/{paid_and_found['patron_id']}/fees", headers=station).json()
        due = {fee["id"]: fee["refund_due_minor"] for fee in bill["fees"]}
        assert (due[paid_and_found["fee_id"]], bill["refunds"]) == (1000, [])

    def test_a_station_is_refused_a_refund_void(self, client, admin, paid_and_found):
        refund = _refund(client, admin["headers"], paid_and_found, paid_and_found["fee_id"], 1000).json()
        assert _void(client, _station(client, admin), refund["id"]).status_code == 401

    def test_a_member_is_refused_a_refund_void(self, client, admin, member, paid_and_found):
        refund = _refund(client, admin["headers"], paid_and_found, paid_and_found["fee_id"], 1000).json()
        assert _void(client, member["headers"], refund["id"]).status_code == 403


class TestVoidingARefund:
    def test_a_voided_refund_is_due_again(self, client, admin, paid_and_found):
        refund = _refund(client, admin["headers"], paid_and_found, paid_and_found["fee_id"], 1000).json()
        res = _void(client, admin["headers"], refund["id"])
        assert (res.status_code, res.json()["void_reason"]) == (200, "Gave too much"), res.text
        assert _due(client, admin, paid_and_found) == 1000

    def test_a_refund_is_voided_once(self, client, admin, paid_and_found):
        refund = _refund(client, admin["headers"], paid_and_found, paid_and_found["fee_id"], 1000).json()
        _void(client, admin["headers"], refund["id"])
        res = _void(client, admin["headers"], refund["id"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "refund_voided")

    def test_the_admins_bill_lists_the_refund_with_its_void(self, client, admin, paid_and_found):
        refund = _refund(client, admin["headers"], paid_and_found, paid_and_found["fee_id"], 1000).json()
        _void(client, admin["headers"], refund["id"])
        listed = _box(client, admin, paid_and_found)["refunds"]
        assert [(r["id"], r["voided_by"]) for r in listed] == [(refund["id"], admin["user"]["username"])]


class TestAReceiptARefundGaveBack:
    def _void_receipt(self, client, admin, receipt_id: int):
        return client.post(
            f"/api/receipts/{receipt_id}/void", json={"reason": "Card declined"}, headers=admin["headers"]
        )

    def test_its_void_is_refused_409_refunded(self, client, admin, paid_and_found, db):
        _refund(client, admin["headers"], paid_and_found, paid_and_found["fee_id"], 1)
        res = self._void_receipt(client, admin, paid_and_found["receipt_id"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "refunded")
        db.expire_all()
        assert db.get(Receipt, paid_and_found["receipt_id"]).voided_at is None

    def test_its_void_goes_through_once_the_refund_is_voided(self, client, admin, paid_and_found):
        refund = _refund(client, admin["headers"], paid_and_found, paid_and_found["fee_id"], 1).json()
        _void(client, admin["headers"], refund["id"])
        assert self._void_receipt(client, admin, paid_and_found["receipt_id"]).status_code == 200

    @pytest.mark.usefixtures("charging", "clock")
    def test_a_refund_another_receipt_still_covers_does_not_stop_the_void(self, client, admin, make_book, db):
        """Which refund gave back which payment is not recorded, so what stays
        paid on the fee once this receipt stops counting is weighed against
        what was given back."""
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        _declare(client, admin["headers"], loan)
        fee_id = _replacement(db).id
        first = _pay(client, admin, loan, fee_id, 1000)
        second = _pay(client, admin, loan, fee_id, 234)
        _found(client, admin, loan)
        _refund(client, admin["headers"], loan, fee_id, 234)
        assert self._void_receipt(client, admin, second["id"]).status_code == 200
        assert self._void_receipt(client, admin, first["id"]).status_code == 409


class TestTheFeeLog:
    def test_a_refund_and_its_void_are_lines_naming_the_fee(self, client, admin, paid_and_found):
        refund = _refund(client, admin["headers"], paid_and_found, paid_and_found["fee_id"], 1000).json()
        _void(client, admin["headers"], refund["id"])
        items = client.get("/api/fees/log", headers=admin["headers"]).json()["items"]
        lines = {(i["event"], i["fee_id"], i["amount_minor"], i["reason"]) for i in items}
        fee_id = paid_and_found["fee_id"]
        assert {("refund", fee_id, 1000, None), ("refund_void", fee_id, 1000, "Gave too much")} <= lines


class TestTheRetention:
    """`fees.anonymise_settled_before` keeps a found replacement named while
    money is due back on it, and takes a refund's patron with its fee's."""

    def _past_the_cutoff(self, db) -> None:
        """A cutoff after every write: the desk's own routes stamp the real clock."""
        later = datetime.now(UTC).replace(tzinfo=None) + timedelta(days=1)
        fees.anonymise_settled_before(db, later, later)
        db.commit()
        db.expire_all()

    def test_a_paid_found_replacement_with_money_due_back_keeps_its_patron(self, paid_and_found, db):
        self._past_the_cutoff(db)
        assert db.get(Fee, paid_and_found["fee_id"]).patron_id == paid_and_found["patron_id"]

    def test_once_refunded_in_full_it_and_its_refund_lose_the_patron(self, client, admin, paid_and_found, db):
        _refund(client, admin["headers"], paid_and_found, paid_and_found["fee_id"], 1000)
        self._past_the_cutoff(db)
        refund = db.query(Refund).one()
        assert (db.get(Fee, paid_and_found["fee_id"]).patron_id, refund.patron_id) == (None, None)
        assert refund.anonymised_at is not None


class TestTheLedgerRow:
    def test_erasure_takes_the_patron_off_a_refund(self, client, admin, paid_and_found, db):
        _refund(client, admin["headers"], paid_and_found, paid_and_found["fee_id"], 1000)
        patrons.erase(db, [paid_and_found["patron_id"]], FEE_NOW)
        db.commit()
        db.expire_all()
        assert db.query(Refund).one().patron_id is None

    def test_a_stored_refund_is_never_edited(self, client, admin, paid_and_found, db):
        _refund(client, admin["headers"], paid_and_found, paid_and_found["fee_id"], 1000)
        refund = db.query(Refund).one()
        refund.amount_minor = 1
        with pytest.raises(AppendOnlyRefused):
            db.flush()
        db.rollback()

    def test_a_stored_refund_is_never_deleted(self, client, admin, paid_and_found, db):
        _refund(client, admin["headers"], paid_and_found, paid_and_found["fee_id"], 1000)
        db.delete(db.query(Refund).one())
        with pytest.raises(AppendOnlyRefused):
            db.flush()
        db.rollback()


class TestTheRightOfAccessExport:
    def test_a_patron_given_a_refund_finds_it_with_its_void_in_the_export(
        self, client, admin, paid_and_found
    ):
        refund = _refund(client, admin["headers"], paid_and_found, paid_and_found["fee_id"], 1000).json()
        _void(client, admin["headers"], refund["id"])
        res = client.get(
            f"/api/patron-records/{paid_and_found['patron_id']}/export", headers=admin["headers"]
        )
        assert res.status_code == 200, res.text
        assert [
            (r["id"], r["fee_id"], r["amount_minor"], r["void_reason"]) for r in res.json()["refunds"]
        ] == [(refund["id"], paid_and_found["fee_id"], 1000, "Gave too much")]
