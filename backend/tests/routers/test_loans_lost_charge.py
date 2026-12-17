"""Tests for backend/routers/loans.py and routers/books.py: a lost loan's
replacement and processing fees, charged at the declare, and the settlement a
found copy makes (ticket 844 phase 3, owner Q183 to Q186 and Q190)."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

import fees
import settings_store
from enums import FeeKind, FeePer, ReplacementSource, SettingKey, SettlementKind
from models import FEE_CAP_MAX_MINOR, Fee, FeeSettlement, Loan, Patron, TallyMonth
from routers import loans as loans_module
from schemas.fees import FeeTermsIn
from tests.routers.test_loans import (
    DESK,
    FEE_DUE,
    FEE_NOW,
    _labelled,
    _register_patron,
    _station_for,
    lend_due_then,
    library_mode,
)


@pytest.fixture
def clock(monkeypatch) -> SimpleNamespace:
    held = SimpleNamespace(now=FEE_NOW)
    monkeypatch.setattr(loans_module, "_now", lambda: held.now)
    return held


@pytest.fixture
def euros(db) -> None:
    """Fees in force in library mode, in euros, with no rule written."""
    for key, value in [
        (SettingKey.LIBRARY_MODE, "true"),
        (SettingKey.FEES_ENABLED, "true"),
        (SettingKey.FEE_CURRENCY, "EUR"),
        (SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna"),
    ]:
        settings_store.set_value(db, key, value)
    db.commit()


@pytest.fixture
def charging(db, admin, euros) -> None:
    """As `euros`, under a default rule of 50 a day, so a late loan owes an overdue fee too."""
    fees.set_rule(db, (None, None), FeeTermsIn(amount_minor=50, per=FeePer.DAY), admin["user"]["id"], FEE_NOW)
    db.commit()


def _set(db, key: SettingKey, value: str) -> None:
    settings_store.set_value(db, key, value)
    db.commit()


def _lend(client, admin, make_book, *, patron: dict | None = None, **book) -> dict:
    """A loan of a new copy to a patron, due at `FEE_DUE`, with the patron's and the copy's ids.

    The copy's price is written by an edit, since a new book takes none."""
    copy = make_book(admin["headers"], title="Lendable")
    if book:
        edited = client.patch(f"/api/books/{copy['id']}", json=book, headers=admin["headers"])
        assert edited.status_code == 200, edited.text
    patron = patron or _register_patron(client, admin)
    res = lend_due_then(
        client,
        {"book_id": copy["id"], "loaned_to_patron_id": patron["id"], "due_at": FEE_DUE.isoformat()},
        admin["headers"],
    )
    assert res.status_code == 201, res.text
    return res.json() | {"patron_id": patron["id"], "book_id": copy["id"]}


def _declare(client, headers, loan: dict, **body):
    if body:
        return client.post(f"/api/loans/{loan['id']}/lost", json=body, headers=headers)
    return client.post(f"/api/loans/{loan['id']}/lost", headers=headers)


def _lost_fees(db) -> list[tuple]:
    """Each replacement and processing fee: its kind, amount and source."""
    db.expire_all()
    return [
        (fee.kind, fee.amount_minor, fee.replacement_source)
        for fee in db.query(Fee).filter(Fee.kind != FeeKind.OVERDUE).order_by(Fee.id)
    ]


def _replacement(db) -> Fee:
    db.expire_all()
    return db.query(Fee).filter(Fee.kind == FeeKind.REPLACEMENT).one()


def _box(client, admin, loan: dict) -> dict:
    res = client.get(f"/api/patrons/{loan['patron_id']}/fees", headers=admin["headers"])
    assert res.status_code == 200, res.text
    return res.json()


def _pay(client, admin, loan: dict, fee_id: int, total: int):
    body = {"total_minor": total, "method": "cash", "request_key": str(uuid4()), "fee_ids": [fee_id]}
    res = client.post(f"/api/patrons/{loan['patron_id']}/payments", json=body, headers=admin["headers"])
    assert res.status_code == 201, res.text
    return res.json()


def _waived_found(db) -> tuple[int, int]:
    """Events and minor units tallied as waived with detail `found`, over every month."""
    db.expire_all()
    rows = db.query(TallyMonth).filter(TallyMonth.measure == "waived", TallyMonth.detail == "found").all()
    return sum(row.value for row in rows), sum(row.amount_minor for row in rows)


def _found(client, admin, loan: dict):
    return client.post(f"/api/books/{loan['book_id']}/found", headers=admin["headers"])


PRICE = ReplacementSource.PRICE
DEFAULT = ReplacementSource.DEFAULT
TYPED = ReplacementSource.TYPED
REPLACEMENT = FeeKind.REPLACEMENT
PROCESSING = FeeKind.PROCESSING


@pytest.mark.usefixtures("charging", "clock")
class TestTheReplacementCharged:
    def test_a_price_in_the_library_currency_is_charged(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book, purchase_price_minor=1234, purchase_currency="EUR")
        assert _declare(client, admin["headers"], loan).status_code == 200
        assert _lost_fees(db) == [(REPLACEMENT, 1234, PRICE)]

    def test_a_price_with_no_currency_is_read_as_the_library_currency(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book, purchase_price_minor=990)
        _declare(client, admin["headers"], loan)
        assert _lost_fees(db) == [(REPLACEMENT, 990, PRICE)]

    def test_a_foreign_price_falls_to_the_default(self, client, admin, make_book, db):
        _set(db, SettingKey.LOST_REPLACEMENT_MINOR, "2500")
        loan = _lend(client, admin, make_book, purchase_price_minor=1234, purchase_currency="USD")
        _declare(client, admin["headers"], loan)
        assert _lost_fees(db) == [(REPLACEMENT, 2500, DEFAULT)]

    def test_a_price_the_currency_cannot_hold_falls_to_the_default(self, client, admin, make_book, db):
        _set(db, SettingKey.FEE_CURRENCY, "JPY")
        _set(db, SettingKey.LOST_REPLACEMENT_MINOR, "2000")
        loan = _lend(client, admin, make_book, purchase_price_minor=1234, purchase_currency="JPY")
        _declare(client, admin["headers"], loan)
        assert _lost_fees(db) == [(REPLACEMENT, 2000, DEFAULT)]

    def test_a_whole_price_is_scaled_to_the_currency(self, client, admin, make_book, db):
        _set(db, SettingKey.FEE_CURRENCY, "JPY")
        loan = _lend(client, admin, make_book, purchase_price_minor=150000, purchase_currency="JPY")
        _declare(client, admin["headers"], loan)
        assert _lost_fees(db) == [(REPLACEMENT, 1500, PRICE)]

    def test_no_price_and_no_default_charges_nothing_and_still_closes_the_loan(
        self, client, admin, make_book, db
    ):
        loan = _lend(client, admin, make_book)
        res = _declare(client, admin["headers"], loan)
        assert (res.status_code, res.json()["lost_at"] is not None, _lost_fees(db)) == (200, True, [])

    def test_a_typed_amount_wins_and_is_stored_as_typed(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        _declare(client, admin["headers"], loan, amount_minor=800)
        assert _lost_fees(db) == [(REPLACEMENT, 800, TYPED)]

    def test_a_cleared_amount_charges_no_replacement(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        assert _declare(client, admin["headers"], loan, amount_minor=None).status_code == 200
        assert _lost_fees(db) == []

    def test_the_no_fees_mark_stops_the_computed_charge(self, client, admin, make_book, db):
        exempt = _register_patron(client, admin, fee_exempt=True)
        loan = _lend(client, admin, make_book, patron=exempt, purchase_price_minor=1234)
        _declare(client, admin["headers"], loan)
        assert _lost_fees(db) == []

    def test_the_no_fees_mark_does_not_stop_a_typed_amount(self, client, admin, make_book, db):
        _set(db, SettingKey.LOST_PROCESSING_MINOR, "300")
        exempt = _register_patron(client, admin, fee_exempt=True)
        loan = _lend(client, admin, make_book, patron=exempt)
        _declare(client, admin["headers"], loan, amount_minor=800)
        assert _lost_fees(db) == [(REPLACEMENT, 800, TYPED)]

    def test_the_processing_fee_is_charged_beside_a_replacement_when_set(self, client, admin, make_book, db):
        _set(db, SettingKey.LOST_PROCESSING_MINOR, "300")
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        _declare(client, admin["headers"], loan)
        assert _lost_fees(db) == [(REPLACEMENT, 1234, PRICE), (PROCESSING, 300, None)]

    def test_no_processing_fee_is_charged_while_none_is_set(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        _declare(client, admin["headers"], loan)
        assert [kind for kind, _, _ in _lost_fees(db)] == [REPLACEMENT]

    def test_the_charge_names_the_loan_and_who_declared_it(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        _declare(client, admin["headers"], loan)
        fee = _replacement(db)
        assert (fee.patron_id, fee.loan_id, fee.charged_by_user_id, fee.charged_at) == (
            loan["patron_id"],
            loan["id"],
            admin["user"]["id"],
            FEE_NOW,
        )

    def test_a_forgetting_patrons_loan_is_declared_lost_and_charged(self, client, admin, make_book, db):
        """The close takes a forgetting patron off the loan, so the charge comes before it."""
        _set(db, SettingKey.LOST_REPLACEMENT_MINOR, "2500")
        loan = _lend(client, admin, make_book)
        db.get(Patron, loan["patron_id"]).forgets_returned_loans = True
        db.commit()
        res = _declare(client, admin["headers"], loan)
        fee = _replacement(db)
        assert (res.status_code, fee.patron_id, fee.amount_minor, fee.loan_id) == (
            200,
            loan["patron_id"],
            2500,
            loan["id"],
        )

    def test_a_typed_amount_on_a_loan_to_a_typed_name_is_refused(self, client, admin, make_book, db):
        copy = make_book(admin["headers"], title="Lent by name")
        lent = client.post(
            "/api/loans", json={"book_id": copy["id"], "loaned_to_name": "Kim"}, headers=admin["headers"]
        )
        res = _declare(client, admin["headers"], lent.json(), amount_minor=800)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "fees_not_in_force")
        db.expire_all()
        assert db.get(Loan, lent.json()["id"]).returned_at is None

    def test_a_typed_amount_above_the_fee_cap_bound_is_refused_with_422(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book)
        res = _declare(client, admin["headers"], loan, amount_minor=FEE_CAP_MAX_MINOR + 1)
        assert (res.status_code, _lost_fees(db), db.get(Loan, loan["id"]).returned_at) == (422, [], None)

    def test_an_unknown_key_is_refused_with_422_rather_than_charging_the_computed_amount(
        self, client, admin, make_book, db
    ):
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        res = _declare(client, admin["headers"], loan, amount=500)
        assert (res.status_code, _lost_fees(db), db.get(Loan, loan["id"]).returned_at) == (422, [], None)

    def test_a_price_above_what_an_admin_may_type_falls_to_the_default(self, client, admin, make_book, db):
        _set(db, SettingKey.LOST_REPLACEMENT_MINOR, "2500")
        loan = _lend(client, admin, make_book, purchase_price_minor=FEE_CAP_MAX_MINOR + 1)
        _declare(client, admin["headers"], loan)
        assert _lost_fees(db) == [(REPLACEMENT, 2500, DEFAULT)]

    def test_a_second_declare_answers_409_and_charges_nothing_more(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        _declare(client, admin["headers"], loan)
        res = _declare(client, admin["headers"], loan)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "not_out")
        assert _lost_fees(db) == [(REPLACEMENT, 1234, PRICE)]


@pytest.mark.usefixtures("clock")
class TestAHouseholdLender:
    def test_may_not_type_the_amount(self, client, admin, member, make_book, db):
        """Fees are not in force in a household, but the typed amount is refused before that is read."""
        book = make_book(admin["headers"], title="Lent at home")
        lent = client.post(
            "/api/loans", json={"book_id": book["id"], "loaned_to_name": "Kim"}, headers=member["headers"]
        ).json()
        res = _declare(client, member["headers"], lent, amount_minor=800)
        db.expire_all()
        assert (res.status_code, db.get(Loan, lent["id"]).returned_at) == (403, None)


@pytest.mark.usefixtures("charging", "clock")
class TestAStationDeclares:
    def test_a_station_charges_the_computed_amount(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        assert _declare(client, _station_for(client, admin), loan).status_code == 200
        assert _lost_fees(db) == [(REPLACEMENT, 1234, PRICE)]

    def test_a_station_may_not_type_the_amount(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        res = _declare(client, _station_for(client, admin), loan, amount_minor=1)
        assert (res.status_code, _lost_fees(db), db.get(Loan, loan["id"]).returned_at) == (403, [], None)


@pytest.mark.usefixtures("charging", "clock")
class TestWhatADeclareWouldCharge:
    def test_the_prefill_names_the_amount_its_source_and_the_processing_fee(
        self, client, admin, make_book, db
    ):
        _set(db, SettingKey.LOST_PROCESSING_MINOR, "300")
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        res = client.get(f"/api/loans/{loan['id']}/replacement", headers=admin["headers"])
        assert res.json() == {"amount_minor": 1234, "source": "price", "processing_minor": 300}

    def test_the_prefill_writes_nothing(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        client.get(f"/api/loans/{loan['id']}/replacement", headers=admin["headers"])
        assert (_lost_fees(db), db.get(Loan, loan["id"]).returned_at) == ([], None)


class TestWhoMayReadThePrefill:
    def test_a_member_in_their_own_browser_in_library_mode_is_refused(self, client, member, make_book, db):
        book = make_book(member["headers"], title="Lent by a member")
        lent = client.post(
            "/api/loans", json={"book_id": book["id"], "loaned_to_name": "Kim"}, headers=member["headers"]
        ).json()
        library_mode(db)
        db.commit()
        res = client.get(f"/api/loans/{lent['id']}/replacement", headers=member["headers"])
        assert res.status_code == 403

    def test_a_loan_the_reader_cannot_see_is_404(self, client, admin, member, make_book):
        private = make_book(admin["headers"], title="A diary", is_private=True)
        lent = client.post(
            "/api/loans", json={"book_id": private["id"], "loaned_to_name": "Kim"}, headers=admin["headers"]
        ).json()
        res = client.get(f"/api/loans/{lent['id']}/replacement", headers=member["headers"])
        assert res.status_code == 404


@pytest.mark.usefixtures("charging", "clock")
class TestAFoundCopy:
    def test_found_settles_the_unpaid_replacement_and_nothing_is_owed_on_it(
        self, client, admin, make_book, db
    ):
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        _declare(client, admin["headers"], loan)
        assert _found(client, admin, loan).status_code == 200
        fee = _replacement(db)
        settled = db.query(FeeSettlement).filter(FeeSettlement.fee_id == fee.id).one()
        assert (settled.kind, settled.amount_minor, settled.by_user_id) == (
            SettlementKind.FOUND,
            1234,
            admin["user"]["id"],
        )
        assert (fee.found_at is not None, fees.owing_of(db, [fee.id])[fee.id].owed_minor) == (True, 0)

    def test_a_found_replacement_leaves_the_block(self, client, admin, make_book, db):
        _set(db, SettingKey.FEE_BLOCK_AT_MINOR, "1000")
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        _declare(client, admin["headers"], loan)
        assert fees.at_the_limit(db, loan["patron_id"])
        _found(client, admin, loan)
        db.expire_all()
        assert not fees.at_the_limit(db, loan["patron_id"])

    def test_found_tallies_what_it_settled_as_waived_with_detail_found(self, client, admin, make_book, db):
        """Owner, Q256."""
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        _declare(client, admin["headers"], loan)
        _pay(client, admin, loan, _replacement(db).id, 1000)
        _found(client, admin, loan)
        assert _waived_found(db) == (1, 234)

    def test_a_void_after_found_tallies_the_reopened_part_as_waived_found(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        _declare(client, admin["headers"], loan)
        receipt = _pay(client, admin, loan, _replacement(db).id, 1234)
        _found(client, admin, loan)
        client.post(
            f"/api/receipts/{receipt['id']}/void", json={"reason": "Card declined"}, headers=admin["headers"]
        )
        assert _waived_found(db) == (1, 1234)

    def test_a_paid_replacement_shows_its_refund_due(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        _declare(client, admin["headers"], loan)
        _pay(client, admin, loan, _replacement(db).id, 1000)
        _found(client, admin, loan)
        replacement = next(fee for fee in _box(client, admin, loan)["fees"] if fee["kind"] == "replacement")
        assert (replacement["refund_due_minor"], replacement["owed_minor"]) == (1000, 0)

    def test_a_voided_payment_lowers_the_refund_due_and_owes_nothing(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        _declare(client, admin["headers"], loan)
        receipt = _pay(client, admin, loan, _replacement(db).id, 1234)
        _found(client, admin, loan)
        voided = client.post(
            f"/api/receipts/{receipt['id']}/void", json={"reason": "Card declined"}, headers=admin["headers"]
        )
        assert voided.status_code == 200, voided.text
        replacement = next(fee for fee in _box(client, admin, loan)["fees"] if fee["kind"] == "replacement")
        assert (replacement["refund_due_minor"], replacement["owed_minor"]) == (0, 0)

    def test_the_processing_and_overdue_fees_are_still_owed_after_found(self, client, admin, make_book, db):
        _set(db, SettingKey.LOST_PROCESSING_MINOR, "300")
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        _declare(client, admin["headers"], loan)
        _found(client, admin, loan)
        left = {
            fee["kind"]: (fee["owed_minor"], fee["refund_due_minor"])
            for fee in _box(client, admin, loan)["fees"]
        }
        assert left == {"overdue": (250, 0), "processing": (300, 0), "replacement": (0, 0)}

    def test_a_found_whose_lost_loan_was_pruned_moves_no_money(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        _declare(client, admin["headers"], loan)
        fee = _replacement(db)
        fee.loan_id = None
        db.commit()
        assert _found(client, admin, loan).status_code == 200
        db.expire_all()
        assert (db.query(FeeSettlement).count(), db.get(Fee, fee.id).found_at) == (0, None)

    def test_a_desk_scan_of_a_paid_lost_copy_says_a_refund_is_due_and_no_figure(
        self, client, admin, make_book, db
    ):
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        code = _labelled(db, loan["book_id"])
        _declare(client, admin["headers"], loan)
        _pay(client, admin, loan, _replacement(db).id, 500)
        res = client.post(f"{DESK}/return", json={"scanned": code}, headers=_station_for(client, admin))
        body = res.json()
        assert (res.status_code, body["outcome"], body["refund_due"]) == (200, "found", True), res.text
        assert "1234" not in res.text
        assert "500" not in res.text

    def test_a_desk_scan_of_an_unpaid_lost_copy_owes_no_refund(self, client, admin, make_book, db):
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        code = _labelled(db, loan["book_id"])
        _declare(client, admin["headers"], loan)
        res = client.post(f"{DESK}/return", json={"scanned": code}, headers=admin["headers"])
        assert (res.json()["outcome"], res.json()["refund_due"]) == ("found", False)


@pytest.mark.usefixtures("charging", "clock")
class TestTheFeeLog:
    def test_the_log_lists_the_lost_charges_and_the_found(self, client, admin, make_book, db):
        _set(db, SettingKey.LOST_PROCESSING_MINOR, "300")
        loan = _lend(client, admin, make_book, purchase_price_minor=1234)
        _declare(client, admin["headers"], loan)
        _found(client, admin, loan)
        lines = client.get("/api/fees/log", headers=admin["headers"]).json()["items"]
        events = sorted(
            (line["event"], line["amount_minor"])
            for line in lines
            if line["event"] in {"lost_charge", "found"}
        )
        assert events == [("found", 1234), ("lost_charge", 300), ("lost_charge", 1234)]


@pytest.mark.usefixtures("euros")
class TestTheLostSettings:
    def _put(self, client, admin, **lost):
        body = {"enabled": True, "currency": "EUR"} | lost
        return client.put("/api/fees/settings", json=body, headers=admin["headers"])

    def test_the_lost_amounts_are_stored_and_answered(self, client, admin):
        res = self._put(client, admin, lost_replacement_minor=2500, lost_processing_minor=300)
        assert (res.json()["lost_replacement_minor"], res.json()["lost_processing_minor"]) == (2500, 300)

    def test_a_write_leaving_the_lost_amounts_out_keeps_them(self, client, admin):
        self._put(client, admin, lost_replacement_minor=2500, lost_processing_minor=300)
        res = self._put(client, admin)
        assert (res.json()["lost_replacement_minor"], res.json()["lost_processing_minor"]) == (2500, 300)

    def test_a_null_clears_a_lost_amount(self, client, admin):
        self._put(client, admin, lost_replacement_minor=2500)
        assert self._put(client, admin, lost_replacement_minor=None).json()["lost_replacement_minor"] is None

    def test_a_lost_amount_keeps_the_currency(self, client, admin):
        self._put(client, admin, lost_processing_minor=300)
        res = client.put(
            "/api/fees/settings", json={"enabled": True, "currency": "USD"}, headers=admin["headers"]
        )
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "currency_in_use")
