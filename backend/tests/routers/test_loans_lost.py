"""Tests for backend/routers/loans.py: a loan declared lost, and a lost copy at
every door that lends or returns one (ticket 844)."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import cast

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

import fees
import settings_store
from database import engine
from enums import FeePer, OwnershipStatus, SettingKey
from models import Book, Fee, Loan, TallyMonth, User
from routers import loans as loans_module
from schemas.fees import FeeTermsIn
from tests.routers.test_loans import (
    DESK,
    FEE_DUE,
    FEE_NOW,
    SCANNED_ISBN,
    _a_copy_of,
    _a_patron,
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
def charging(db, admin) -> None:
    """Fees in force in library mode, under a default rule of 50 a day."""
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
def book(admin, make_book) -> dict:
    return make_book(admin["headers"], title="Lendable")


def _lend(client, headers, book: dict, patron: dict, due: datetime = FEE_DUE) -> dict:
    res = lend_due_then(
        client,
        {"book_id": book["id"], "loaned_to_patron_id": patron["id"], "due_at": due.isoformat()},
        headers,
    )
    assert res.status_code == 201, res.text
    return res.json()


def _declare(client, headers, loan: dict):
    return client.post(f"/api/loans/{loan['id']}/lost", headers=headers)


def _lose(db, book_id: int) -> None:
    """Make the copy lost in the row, as a declare or a mark leaves it."""
    db.get(Book, book_id).ownership = OwnershipStatus.LOST
    db.commit()


def _fees(db) -> list[tuple[int, int | None, int]]:
    db.expire_all()
    return [(fee.amount_minor, fee.loan_id, fee.late_days) for fee in db.query(Fee).order_by(Fee.id)]


class TestDeclaringALoanLost:
    def test_it_closes_the_loan_as_lost_at_one_instant_and_the_copy_is_lost(
        self, client, admin, book, db, clock
    ):
        loan = _lend(client, admin["headers"], book, _register_patron(client, admin))
        res = _declare(client, admin["headers"], loan)
        assert res.status_code == 200, res.text
        db.expire_all()
        row = db.get(Loan, loan["id"])
        assert (row.returned_at, row.lost_at, row.lost_by_user_id, row.book.ownership) == (
            FEE_NOW,
            FEE_NOW,
            admin["user"]["id"],
            OwnershipStatus.LOST,
        )

    def test_a_second_declare_answers_409_not_out(self, client, admin, book, clock):
        loan = _lend(client, admin["headers"], book, _register_patron(client, admin))
        assert _declare(client, admin["headers"], loan).status_code == 200
        res = _declare(client, admin["headers"], loan)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.NOT_OUT)

    def test_a_return_after_it_answers_400(self, client, admin, book, clock):
        loan = _lend(client, admin["headers"], book, _register_patron(client, admin))
        assert _declare(client, admin["headers"], loan).status_code == 200
        assert client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"]).status_code == 400

    def test_the_overdue_fee_is_frozen_at_the_declare_and_none_written_after(
        self, client, admin, book, db, clock, charging
    ):
        loan = _lend(client, admin["headers"], book, _register_patron(client, admin))
        assert _declare(client, admin["headers"], loan).status_code == 200
        clock.now = FEE_NOW + timedelta(days=4)
        client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])
        client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert _fees(db) == [(250, loan["id"], 5)]


class TestADeclareRacingAReturn:
    """`lending.hold_open`: of a declare and a return that both read the loan
    open, the second finds it closed. **Ordered**, one arm per winner: the
    loser reads the loan open and holds at `_now` until the winner has
    committed, so each arm proves its loser's own hold on every run rather
    than whichever ran second. In the pipeline's Postgres selection, where
    READ COMMITTED lets the loser through to its write."""

    @staticmethod
    def _race(admin, loan: dict, monkeypatch, *, winner, loser) -> tuple[int, int]:
        loser_read = threading.Event()
        winner_done = threading.Event()
        role = threading.local()

        def now() -> datetime:
            # Both routes read the clock after reading the loan open and before writing.
            if getattr(role, "loses", False):
                loser_read.set()
                assert winner_done.wait(10), "the winner never committed"
            return FEE_NOW

        monkeypatch.setattr(loans_module, "_now", now)

        def one(route, loses: bool) -> int:
            role.loses = loses
            if not loses:
                assert loser_read.wait(10), "the loser never read the loan"
            with Session(bind=engine, autoflush=False) as session:
                user = session.get(User, admin["user"]["id"])
                assert user is not None
                try:
                    route(loan["id"], session, user)
                except HTTPException as refused:
                    return refused.status_code
                finally:
                    if not loses:
                        winner_done.set()
                return 200

        with ThreadPoolExecutor(2) as pool:
            lost = pool.submit(one, loser, True)
            won = pool.submit(one, winner, False)
            return won.result(timeout=30), lost.result(timeout=30)

    def test_a_return_that_read_the_loan_open_before_a_declare_committed_answers_400(
        self, client, admin, book, db, monkeypatch, charging
    ):
        loan = _lend(client, admin["headers"], book, _register_patron(client, admin))
        answers = self._race(
            admin, loan, monkeypatch, winner=loans_module.declare_lost, loser=loans_module.return_loan
        )
        db.expire_all()
        row = db.get(Loan, loan["id"])
        assert (answers, row.lost_at, row.book.ownership) == ((200, 400), FEE_NOW, OwnershipStatus.LOST)
        assert _fees(db) == [(250, loan["id"], 5)]

    def test_a_declare_that_read_the_loan_open_before_a_return_committed_answers_409(
        self, client, admin, book, db, monkeypatch, charging
    ):
        loan = _lend(client, admin["headers"], book, _register_patron(client, admin))
        answers = self._race(
            admin, loan, monkeypatch, winner=loans_module.return_loan, loser=loans_module.declare_lost
        )
        db.expire_all()
        row = db.get(Loan, loan["id"])
        assert (answers, row.lost_at, row.book.ownership) == ((200, 409), None, OwnershipStatus.OWNED)
        assert _fees(db) == [(250, loan["id"], 5)]
        assert _losses_counted(db) == {}


class TestWhoMayDeclare:
    def test_a_member_is_refused_in_library_mode_on_a_loan_they_made(self, client, member, make_book, db):
        book = make_book(member["headers"])
        loan = client.post(
            "/api/loans", json={"book_id": book["id"], "loaned_to_name": "Kim"}, headers=member["headers"]
        ).json()
        library_mode(db)
        assert _declare(client, member["headers"], loan).status_code == 403

    def test_a_station_acting_for_an_admin_may_declare(self, client, admin, book, db):
        """Owner, Q187 of ticket 844."""
        library_mode(db)
        loan = _lend(client, admin["headers"], book, _a_patron(client, admin))
        assert _declare(client, _station_for(client, admin), loan).status_code == 200

    def test_a_station_a_member_enrolled_may_declare(self, client, admin, member, book, db):
        """Owner, Q233 of ticket 844: any station, whoever enrolled it."""
        library_mode(db)
        loan = _lend(client, admin["headers"], book, _a_patron(client, admin))
        https = {"X-Forwarded-Proto": "https"}
        shown = client.post(
            "/api/stations",
            json={"user_id": member["user"]["id"], "label": "Counter"},
            headers=admin["headers"] | https,
        )
        redeemed = client.post("/api/stations/redeem", json={"secret": shown.json()["secret"]}, headers=https)
        station = {"Authorization": f"Bearer {redeemed.json()['access_token']}"}
        assert _declare(client, station, loan).status_code == 200

    def test_in_a_household_the_member_who_lent_it_may_declare(self, client, admin, member, book):
        """Owner, Q191 of ticket 844."""
        loan = client.post(
            "/api/loans", json={"book_id": book["id"], "loaned_to_name": "Kim"}, headers=member["headers"]
        ).json()
        assert _declare(client, member["headers"], loan).status_code == 200

    def test_in_a_household_a_member_who_did_not_lend_it_is_refused(self, client, admin, member, book):
        loan = client.post(
            "/api/loans", json={"book_id": book["id"], "loaned_to_name": "Kim"}, headers=admin["headers"]
        ).json()
        assert _declare(client, member["headers"], loan).status_code == 403


class TestALostCopyIsNotLent:
    @pytest.fixture
    def lost(self, book, db) -> dict:
        book["accession"] = _labelled(db, book["id"])
        db.get(Book, book["id"]).ownership = OwnershipStatus.LOST
        db.commit()
        return book

    def test_the_book_page_refuses_it_with_code_lost(self, client, admin, lost, db):
        res = client.post(
            "/api/loans", json={"book_id": lost["id"], "loaned_to_name": "Kim"}, headers=admin["headers"]
        )
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.LOST)
        assert db.query(Loan).count() == 0

    def test_a_checkout_scan_does_not_resolve_it(self, client, admin, lost):
        patron = _a_patron(client, admin)
        res = client.post(
            f"{DESK}/checkout",
            json={"scanned": lost["accession"], "card_number": patron["card_number"]},
            headers=admin["headers"],
        )
        assert (res.status_code, res.json()["detail"]) == (404, "Book not found")

    def test_a_return_scan_finds_it_and_puts_it_back_on_the_shelf(self, client, admin, lost, db):
        res = client.post(f"{DESK}/return", json={"scanned": lost["accession"]}, headers=admin["headers"])
        assert (res.status_code, res.json()["outcome"]) == (200, "found")
        db.expire_all()
        assert db.get(Book, lost["id"]).ownership == OwnershipStatus.OWNED

    def test_a_found_copy_keeps_its_loan_lost(self, client, admin, book, db, clock):
        loan = _lend(client, admin["headers"], book, _register_patron(client, admin))
        assert _declare(client, admin["headers"], loan).status_code == 200
        client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        db.expire_all()
        assert db.get(Loan, loan["id"]).lost_at == FEE_NOW


class TestAReturnScanPrefersACopyOnLoan:
    """A desk return by ISBN finds a lost copy only when the scan names no
    copy on loan, and no other copy at all; otherwise the desk picks."""

    @pytest.fixture
    def two(self, admin, make_book, db) -> list[int]:
        return [_a_copy_of(SCANNED_ISBN, make_book(admin["headers"])["id"], db) for _ in range(2)]

    def _return(self, client, headers):
        return client.post(f"{DESK}/return", json={"scanned": SCANNED_ISBN}, headers=headers)

    def test_a_copy_on_the_shelf_beside_a_lost_one_answers_choose_and_finds_neither(
        self, client, admin, two, db
    ):
        _lose(db, two[1])
        res = self._return(client, admin["headers"])
        assert (res.status_code, res.json()["outcome"]) == (200, "choose"), res.text
        db.expire_all()
        assert db.get(Book, two[1]).ownership == OwnershipStatus.LOST

    def test_a_copy_on_loan_beside_a_lost_one_is_the_one_returned(self, client, admin, two, db):
        lent = {"book_id": two[0], "loaned_to_name": "Kim"}
        assert client.post("/api/loans", json=lent, headers=admin["headers"]).status_code == 201
        _lose(db, two[1])
        res = self._return(client, admin["headers"])
        assert (res.status_code, res.json()["outcome"]) == (200, "done"), res.text
        db.expire_all()
        assert db.get(Book, two[1]).ownership == OwnershipStatus.LOST

    def test_a_scan_naming_only_a_lost_copy_finds_it(self, client, admin, make_book, db):
        lost = _a_copy_of(SCANNED_ISBN, make_book(admin["headers"])["id"], db)
        _lose(db, lost)
        res = self._return(client, admin["headers"])
        assert (res.status_code, res.json()["outcome"]) == (200, "found"), res.text


class TestAStationAndALostCopy:
    def test_a_station_finds_a_public_lost_copy(self, client, admin, book, db):
        code = _labelled(db, book["id"])
        _lose(db, book["id"])
        res = client.post(f"{DESK}/return", json={"scanned": code}, headers=_station_for(client, admin))
        assert (res.status_code, res.json()["outcome"]) == (200, "found"), res.text

    def test_a_private_copy_out_is_returned_before_a_public_lost_sibling(self, client, admin, make_book, db):
        private = _a_copy_of(SCANNED_ISBN, make_book(admin["headers"], is_private=True)["id"], db)
        public = _a_copy_of(SCANNED_ISBN, make_book(admin["headers"])["id"], db)
        lent = {"book_id": private, "loaned_to_name": "Kim"}
        assert client.post("/api/loans", json=lent, headers=admin["headers"]).status_code == 201
        _lose(db, public)
        station = _station_for(client, admin)
        res = client.post(f"{DESK}/return", json={"scanned": SCANNED_ISBN}, headers=station)
        assert (res.status_code, res.json()["outcome"]) == (200, "done"), res.text
        db.expire_all()
        assert db.get(Book, public).ownership == OwnershipStatus.LOST


class TestASecondFindAtTheDesk:
    def test_a_find_that_read_the_copy_lost_after_another_found_it_answers_409_not_out(
        self, client, admin, book, db
    ):
        _lose(db, book["id"])
        with Session(bind=engine, autoflush=False) as session:
            stale = session.get(Book, book["id"])
            by = session.get(User, admin["user"]["id"])
            assert stale is not None
            assert by is not None
            first = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
            assert first.json()["outcome"] == "found"
            with pytest.raises(HTTPException) as refused:
                loans_module._find(stale, session, FEE_NOW, by)
        detail = cast(dict[str, str], refused.value.detail)
        assert (refused.value.status_code, detail["code"]) == (409, loans_module.NOT_OUT)


class TestALostLoanReadsLost:
    def test_the_staff_record_lists_it_lost_at_the_declare(self, client, admin, book, db, clock):
        library_mode(db)
        db.commit()
        patron = _register_patron(client, admin)
        loan = _lend(client, admin["headers"], book, patron)
        assert _declare(client, admin["headers"], loan).status_code == 200
        record = client.get(f"/api/patron-records/{patron['id']}", headers=admin["headers"]).json()
        assert [(gone["id"], gone["lost_at"]) for gone in record["history"]] == [
            (loan["id"], f"{FEE_NOW.isoformat()}Z")
        ]

    def test_a_fee_on_it_names_the_lost_date(self, client, admin, book, clock, charging):
        patron = _register_patron(client, admin)
        loan = _lend(client, admin["headers"], book, patron)
        assert _declare(client, admin["headers"], loan).status_code == 200
        owed = client.get(f"/api/patrons/{patron['id']}/fees", headers=admin["headers"]).json()
        assert {fee["loan"]["lost_at"] for fee in owed["fees"]} == {f"{FEE_NOW.isoformat()}Z"}


class TestDeclaringAtTheDesk:
    """`POST /api/loans/desk/lost`: the copy named by a scan, its open loan
    declared, at a station as at an admin's desk (owner, Q233)."""

    @staticmethod
    def _scan(client, headers, scanned: str):
        return client.post(f"{DESK}/lost", json={"scanned": scanned}, headers=headers)

    def test_a_scanned_label_declares_the_copy_s_open_loan_lost(self, client, admin, book, db, clock):
        code = _labelled(db, book["id"])
        loan = _lend(client, admin["headers"], book, _register_patron(client, admin))
        res = self._scan(client, admin["headers"], code)
        assert (res.status_code, res.json()["outcome"]) == (200, "done"), res.text
        db.expire_all()
        row = db.get(Loan, loan["id"])
        assert (row.lost_at, row.lost_by_user_id, row.book.ownership) == (
            FEE_NOW,
            admin["user"]["id"],
            OwnershipStatus.LOST,
        )

    def test_it_charges_the_computed_replacement(self, client, admin, book, db, clock, charging):
        settings_store.set_value(db, SettingKey.LOST_REPLACEMENT_MINOR, "2500")
        db.commit()
        code = _labelled(db, book["id"])
        _lend(client, admin["headers"], book, _register_patron(client, admin))
        assert self._scan(client, admin["headers"], code).status_code == 200
        db.expire_all()
        replacements = db.query(Fee).filter(Fee.replacement_source.is_not(None))
        assert [fee.amount_minor for fee in replacements] == [2500]

    def test_a_station_a_member_enrolled_may_declare(self, client, admin, member, book, db):
        """Owner, Q233 of ticket 844: the desk is the station's door to it."""
        code = _labelled(db, book["id"])
        library_mode(db)
        loan = _lend(client, admin["headers"], book, _a_patron(client, admin))
        https = {"X-Forwarded-Proto": "https"}
        shown = client.post(
            "/api/stations",
            json={"user_id": member["user"]["id"], "label": "Counter"},
            headers=admin["headers"] | https,
        )
        redeemed = client.post("/api/stations/redeem", json={"secret": shown.json()["secret"]}, headers=https)
        station = {"Authorization": f"Bearer {redeemed.json()['access_token']}"}
        assert self._scan(client, station, code).status_code == 200
        db.expire_all()
        assert db.get(Loan, loan["id"]).lost_at is not None

    def test_a_member_in_library_mode_is_refused_and_nothing_changes(self, client, admin, member, book, db):
        code = _labelled(db, book["id"])
        library_mode(db)
        loan = _lend(client, admin["headers"], book, _a_patron(client, admin))
        assert self._scan(client, member["headers"], code).status_code == 403
        db.expire_all()
        assert db.get(Loan, loan["id"]).lost_at is None

    def test_a_copy_on_the_shelf_answers_409_not_out(self, client, admin, book, db):
        code = _labelled(db, book["id"])
        res = self._scan(client, admin["headers"], code)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.NOT_OUT)

    def test_a_scan_naming_two_copies_on_loan_answers_choose_and_declares_neither(
        self, client, admin, make_book, db
    ):
        for _ in range(2):
            copy = _a_copy_of(SCANNED_ISBN, make_book(admin["headers"])["id"], db)
            lent = {"book_id": copy, "loaned_to_name": "Kim"}
            assert client.post("/api/loans", json=lent, headers=admin["headers"]).status_code == 201
        res = self._scan(client, admin["headers"], SCANNED_ISBN)
        assert (res.status_code, res.json()["outcome"]) == (200, "choose"), res.text
        assert db.query(Loan).filter(Loan.lost_at.is_not(None)).count() == 0

    def test_a_scan_naming_only_lost_copies_finds_nothing_to_declare(self, client, admin, make_book, db):
        for _ in range(2):
            _lose(db, _a_copy_of(SCANNED_ISBN, make_book(admin["headers"])["id"], db))
        res = self._scan(client, admin["headers"], SCANNED_ISBN)
        assert res.status_code == 404, res.text

    def test_a_station_reads_a_private_copy_out_as_absent(self, client, admin, make_book, db):
        private = make_book(admin["headers"], is_private=True)
        code = _labelled(db, private["id"])
        lent = {"book_id": private["id"], "loaned_to_name": "Kim"}
        assert client.post("/api/loans", json=lent, headers=admin["headers"]).status_code == 201
        res = self._scan(client, _station_for(client, admin), code)
        assert res.status_code == 404

    def test_a_member_in_library_mode_is_refused_before_the_scan_is_read(self, client, member, db):
        """Refused alike whatever the code names, so the answer says nothing of the copy."""
        library_mode(db)
        res = self._scan(client, member["headers"], SCANNED_ISBN)
        assert res.status_code == 403, res.text

    def test_in_a_household_the_member_who_lent_it_may_declare(self, client, member, book, db):
        """Owner, Q191 of ticket 844, at the desk as on the loan's own route."""
        code = _labelled(db, book["id"])
        lent = {"book_id": book["id"], "loaned_to_name": "Kim"}
        loan = client.post("/api/loans", json=lent, headers=member["headers"]).json()
        assert self._scan(client, member["headers"], code).status_code == 200
        db.expire_all()
        assert db.get(Loan, loan["id"]).lost_at is not None

    def test_in_a_household_a_member_who_did_not_lend_it_is_refused(self, client, admin, member, book, db):
        code = _labelled(db, book["id"])
        lent = {"book_id": book["id"], "loaned_to_name": "Kim"}
        loan = client.post("/api/loans", json=lent, headers=admin["headers"]).json()
        assert self._scan(client, member["headers"], code).status_code == 403
        db.expire_all()
        assert db.get(Loan, loan["id"]).lost_at is None


def _losses_counted(db) -> dict[tuple[str, str], int]:
    db.expire_all()
    rows = db.query(TallyMonth).filter(TallyMonth.measure.in_(["lost", "found"]))
    return {(row.measure, row.detail): row.value for row in rows}


class TestTheLossesCounted:
    def test_a_declare_counts_the_copy_lost_as_declared(self, client, admin, book, db, clock):
        loan = _lend(client, admin["headers"], book, _register_patron(client, admin))
        assert _declare(client, admin["headers"], loan).status_code == 200
        assert _losses_counted(db) == {("lost", "declared"): 1}

    def test_a_return_scan_finding_a_lost_copy_counts_it_found(self, client, admin, book, db, clock):
        loan = _lend(client, admin["headers"], book, _register_patron(client, admin))
        assert _declare(client, admin["headers"], loan).status_code == 200
        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert (res.status_code, res.json()["outcome"]) == (200, "found")
        assert _losses_counted(db) == {("lost", "declared"): 1, ("found", ""): 1}
