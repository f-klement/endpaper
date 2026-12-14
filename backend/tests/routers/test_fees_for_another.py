"""Tests for backend/routers/fees.py: paying for another patron at the desk
(ticket 825 phase 10, owner Q160 to Q162)."""

import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest

import fees
import mail_text
import mailer
import patrons
import settings_store
from enums import FeeKind, Locale, SettingKey
from models import Fee, Loan, Patron, Receipt
from tests.routers.test_fees import (  # noqa: F401  (fixtures)
    CHARGING,
    PAY_FOR_ANOTHER,
    URL,
    _charge,
    _station,
    desk,
    library_mode,
)
from tests.routers.test_patron import _lectern_token

#: The card number of the owing patron, its tail letters, so a test can look for it
#: where a timestamp's digits could not match it by chance.
CARD = "CARD-QXZW"


@pytest.fixture
def mail(db, monkeypatch) -> list[tuple[Any, str, str]]:
    """A mail server set, and every send recorded rather than made."""
    settings_store.set_value(db, SettingKey.MAIL_SERVER, "smtp.example.org")
    settings_store.set_value(db, SettingKey.MAIL_DEFAULT_SENDER, "library@example.org")
    sent: list[tuple[Any, str, str]] = []
    monkeypatch.setattr(mailer, "send", lambda config, subject, body: sent.append((config, subject, body)))
    return sent


@pytest.fixture
def owing(request, client, admin, member, make_book, db) -> int:
    """Anna Lee, card `CARD`, owing 350 EUR in Vienna: two late fees on one
    loan of "Dune", one on a loan of "Emma", and a hand charge of 200."""
    request.getfixturevalue("desk")
    settings_store.set_value(db, SettingKey.LIBRARY_NAME, "Town Library")
    patron = Patron(card_number=CARD, surname="Lee", given_names="Anna Maria", email="anna@example.org")
    db.add(patron)
    db.commit()
    rule = client.put(f"{URL}/rules/default/default", json=CHARGING, headers=admin["headers"]).json()
    books = [make_book(member["headers"], title=title) for title in ("Dune", "Emma")]
    moment = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=3)
    for book, fees_on_it in zip(books, (2, 1), strict=True):
        loan = Loan(
            book_id=book["id"],
            loaned_to_patron_id=patron.id,
            loaned_by_user_id=member["user"]["id"],
            loaned_at=moment,
            returned_at=moment,
        )
        db.add(loan)
        db.flush()
        for _ in range(fees_on_it):
            db.add(
                Fee(
                    patron_id=patron.id,
                    loan_id=loan.id,
                    kind=FeeKind.OVERDUE,
                    fee_rule_id=rule["id"],
                    late_days=1,
                    charged_days=1,
                    currency="EUR",
                    amount_minor=50,
                    charged_at=moment,
                )
            )
    db.commit()
    _charge(client, admin, patron.id, 200)
    return patron.id


def _pay_for(client, headers, patron_id: int, total: int, key: str | None = None, **extra):
    body = {"total_minor": total, "method": "cash", "request_key": key or str(uuid4())} | extra
    return client.post(PAY_FOR_ANOTHER.format(patron_id=patron_id), json=body, headers=headers)


def _receipts(client, admin, patron_id: int) -> list[dict]:
    return client.get(f"/api/patrons/{patron_id}/fees", headers=admin["headers"]).json()["receipts"]


class TestThePayView:
    def test_it_carries_the_open_total_its_currency_and_the_late_items_and_nothing_else(
        self, client, member, owing
    ):
        res = client.get(PAY_FOR_ANOTHER.format(patron_id=owing), headers=member["headers"])

        assert res.json() == {"currency": "EUR", "currency_exponent": 2, "owed_minor": 350, "late_items": 2}

    def test_a_late_item_paid_off_is_no_longer_counted(self, client, member, owing):
        assert _pay_for(client, member["headers"], owing, 100).status_code == 201

        view = client.get(PAY_FOR_ANOTHER.format(patron_id=owing), headers=member["headers"]).json()

        assert (view["owed_minor"], view["late_items"]) == (250, 1)

    def test_a_station_is_refused_both_doors(self, client, admin, member, owing):
        station = _station(client, admin, member)
        url = PAY_FOR_ANOTHER.format(patron_id=owing)

        assert client.get(url, headers=station).status_code == 401
        assert _pay_for(client, station, owing, 50).status_code == 401

    def test_a_lecterns_token_is_refused_both_doors(self, client, admin, member, owing):
        lectern = {"Authorization": f"Bearer {_lectern_token(client, admin)}"}
        url = PAY_FOR_ANOTHER.format(patron_id=owing)

        assert client.get(url, headers=lectern).status_code == 401
        assert _pay_for(client, lectern, owing, 50).status_code == 401


class TestPayingForAnother:
    def test_more_than_is_owed_is_400_and_takes_nothing(self, client, admin, member, owing):
        res = _pay_for(client, member["headers"], owing, 351)

        assert (res.status_code, res.json()["detail"]["code"]) == (400, "overpaid")
        assert _receipts(client, admin, owing) == []

    def test_a_part_of_the_total_is_taken_and_the_rest_stays_owed(self, client, admin, member, owing):
        assert _pay_for(client, member["headers"], owing, 120).status_code == 201

        bill = client.get(f"/api/patrons/{owing}/fees", headers=admin["headers"]).json()
        assert bill["owed_minor"] == 230

    def test_the_ledger_marks_it_paid_by_another_with_the_member_who_took_it(
        self, client, admin, member, owing
    ):
        _pay_for(client, member["headers"], owing, 100)

        (receipt,) = _receipts(client, admin, owing)
        assert (receipt["for_another"], receipt["taken_by"], receipt["at_station"]) == (
            True,
            member["user"]["username"],
            False,
        )

    def test_the_receipt_names_the_payee_by_surname_and_initial_the_amount_the_date_and_the_library(
        self, client, member, owing
    ):
        res = _pay_for(client, member["headers"], owing, 100)

        body = res.json()
        assert res.status_code == 201
        assert {key: body[key] for key in ("payee", "library", "currency", "total_minor", "payer_name")} == {
            "payee": "Lee, A.",
            "library": "Town Library",
            "currency": "EUR",
            "total_minor": 100,
            "payer_name": None,
        }
        assert set(body) == {
            "id",
            "payee",
            "library",
            "currency",
            "currency_exponent",
            "total_minor",
            "taken_at",
            "payer_name",
        }

    def test_the_receipt_carries_no_title_and_no_digit_of_the_card(self, client, member, owing):
        res = _pay_for(client, member["headers"], owing, 350)

        assert res.status_code == 201
        text = res.text
        assert [word for word in ("Dune", "Emma", CARD[-4:], "Anna") if word in text] == []

    def test_a_payer_who_asks_is_named_on_the_receipt_and_the_ledger(self, client, admin, member, owing):
        res = _pay_for(client, member["headers"], owing, 100, payer_name="  Sam Rivers ")

        assert res.json()["payer_name"] == "Sam Rivers"
        assert _receipts(client, admin, owing)[0]["payer_name"] == "Sam Rivers"

    def test_a_blank_payer_name_names_nobody(self, client, member, owing):
        res = _pay_for(client, member["headers"], owing, 100, payer_name="   ")

        assert (res.status_code, res.json()["payer_name"]) == (201, None)


class TestThePayeeIsTold:
    def test_the_patron_is_mailed_the_amount_and_the_day_and_never_a_title(self, client, member, owing, mail):
        _pay_for(client, member["headers"], owing, 120)

        ((config, subject, body),) = mail
        assert config.recipients == ("anna@example.org",)
        assert "1.20 EUR" in body
        never = ("Dune", "Emma", CARD[-4:], member["user"]["username"])
        assert [word for word in never if word in subject + body] == []

    def test_the_payer_is_named_in_the_mail_only_when_they_asked(self, client, member, owing, mail):
        _pay_for(client, member["headers"], owing, 100)
        _pay_for(client, member["headers"], owing, 100, payer_name="Sam Rivers")

        assert ["Sam Rivers" in body for _, _, body in mail] == [False, True]

    def test_an_unnamed_payer_is_told_in_the_sentence_that_names_nobody(self, client, member, owing, mail):
        _pay_for(client, member["headers"], owing, 100)

        ((_, _, body),) = mail
        shipped = re.escape(mail_text.shipped(Locale.EN, "paidForYou.body"))
        sentence = shipped.replace(r"\{amount\}", ".+").replace(r"\{date\}", ".+")
        assert [line for line in body.splitlines() if re.fullmatch(sentence, line)] != []

    def test_a_payment_sent_twice_mails_once(self, client, member, owing, mail):
        key = str(uuid4())
        first = _pay_for(client, member["headers"], owing, 100, key=key)
        again = _pay_for(client, member["headers"], owing, 100, key=key)

        assert (first.status_code, again.status_code, len(mail)) == (201, 200, 1)

    def test_the_patrons_record_lists_the_amount_the_day_and_the_payer_who_asked_to_an_admin(
        self, client, admin, member, owing
    ):
        _pay_for(client, member["headers"], owing, 100, payer_name="Sam Rivers")

        record = client.get(f"/api/patron-records/{owing}", headers=admin["headers"]).json()
        (line,) = record["paid_by_others"]
        assert (line["currency"], line["currency_exponent"], line["amount_minor"], line["payer_name"]) == (
            "EUR",
            2,
            100,
            "Sam Rivers",
        )
        assert line["paid_at"] is not None

    def test_a_member_reads_no_payment_by_another_on_the_record(self, client, member, owing):
        """Receipts are the patron's history with the library, an admin's (Q132)."""
        _pay_for(client, member["headers"], owing, 100, payer_name="Sam Rivers")

        record = client.get(f"/api/patron-records/{owing}", headers=member["headers"]).json()
        assert record["paid_by_others"] == []

    def test_a_payment_the_patron_made_themselves_is_no_line(self, client, admin, member, owing):
        body = {"total_minor": 100, "method": "cash", "request_key": str(uuid4())}
        paid = client.post(f"/api/patrons/{owing}/payments", json=body, headers=member["headers"])
        assert paid.status_code == 201

        record = client.get(f"/api/patron-records/{owing}", headers=admin["headers"]).json()
        assert record["paid_by_others"] == []

    def test_a_voided_payment_by_another_is_no_line(self, client, admin, member, owing):
        voided = _pay_for(client, member["headers"], owing, 100, payer_name="Sam Rivers").json()["id"]
        void = {"reason": "Wrong patron"}
        res = client.post(f"/api/receipts/{voided}/void", json=void, headers=admin["headers"])
        assert res.status_code == 200, res.text

        record = client.get(f"/api/patron-records/{owing}", headers=admin["headers"]).json()
        assert record["paid_by_others"] == []


@pytest.fixture
def owing_yen(request, client, admin, db) -> int:
    """A patron owing 500 JPY, a currency with no decimals."""
    request.getfixturevalue("desk")
    res = client.put(f"{URL}/settings", json={"enabled": True, "currency": "JPY"}, headers=admin["headers"])
    assert res.status_code == 200, res.text
    patron = Patron(card_number="CARD-YEN", surname="Sato", given_names="Ken", email="ken@example.org")
    db.add(patron)
    db.commit()
    _charge(client, admin, patron.id, 500)
    return patron.id


class TestACurrencyWithoutDecimals:
    def test_the_pay_view_the_receipt_and_the_record_line_each_say_it_has_none(
        self, client, admin, member, owing_yen
    ):
        view = client.get(PAY_FOR_ANOTHER.format(patron_id=owing_yen), headers=member["headers"]).json()
        receipt = _pay_for(client, member["headers"], owing_yen, 200).json()
        record = client.get(f"/api/patron-records/{owing_yen}", headers=admin["headers"]).json()

        (line,) = record["paid_by_others"]
        told = [(part["currency"], part["currency_exponent"]) for part in (view, receipt, line)]
        assert told == [("JPY", 0)] * 3


class TestErasure:
    def test_erasing_the_patron_forgets_the_payers_name(self, client, member, owing, db):
        receipt_id = _pay_for(client, member["headers"], owing, 100, payer_name="Sam Rivers").json()["id"]

        patrons.erase(db, [owing], datetime.now(UTC).replace(tzinfo=None))
        db.commit()

        db.expire_all()
        assert db.get(Receipt, receipt_id).payer_name is None

    def test_anonymising_a_settled_payment_forgets_the_payers_name(self, client, member, owing, db):
        receipt_id = _pay_for(client, member["headers"], owing, 350, payer_name="Sam Rivers").json()["id"]

        later = datetime.now(UTC).replace(tzinfo=None) + timedelta(days=1)
        fees.anonymise_settled_before(db, later, later)
        db.commit()

        db.expire_all()
        receipt = db.get(Receipt, receipt_id)
        assert (receipt.patron_id, receipt.payer_name) == (None, None)
