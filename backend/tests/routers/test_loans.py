"""Tests for backend/routers/loans.py."""

import ast
import contextlib
import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
import respx
from fastapi import HTTPException
from sqlalchemy import event, select, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

import accession
import circulation
import database
import desk_holds
import fees
import lending
import lifecycle
import notifications
import printing
import settings_store
import tallies
from database import engine
from enums import (
    LIVE_PICKUP_STATES,
    FeePer,
    OwnershipStatus,
    PickupState,
    PrintRole,
    RecordOrigin,
    SettingKey,
    StaffAction,
)
from models import (
    Book,
    CatalogueTarget,
    CirculationMonth,
    Collection,
    DeskHoldCode,
    Fee,
    Hold,
    Loan,
    LoanRequest,
    LoanRule,
    Patron,
    PatronBlock,
    PatronCategory,
    PatronSignInFailure,
    Pickup,
    Printer,
    PrintJob,
    PrintRoleLayout,
    RoleHolder,
    SearchTerm,
    StaffActionEntry,
    Station,
    TallyMonth,
    User,
)
from routers import books as books_module
from routers import loans as loans_module
from routers import printing as print_doors
from schemas import LoanCreate
from schemas.fees import FeeTermsIn
from schemas.printing import PrintTiming
from tests.conftest import _make_account
from tests.helpers import a_minute_ago, a_pickup, items, licensed, rendered_records, selects_for

#: The module tree the `ast` guards in this file read.
BACKEND = Path(__file__).resolve().parent.parent.parent


def library_mode(db, on: bool = True) -> None:
    """The switch itself, set through the store rather than the settings route.

    The route is admin only and carries its own confirmation, neither of which
    is what these tests are about: what is under test is what a **member**
    reads once the mode is on.
    """
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true" if on else "false")


def _terms(**overrides) -> dict:
    """A whole set of loan terms, as the default and category terms routes take one."""
    whole = {
        "loan_period_days": 14,
        "renewals_allowed": 1,
        "max_concurrent_loans": None,
        "max_open_requests": None,
        "pickup_hold_days": 7,
        "renew_not_before_days": None,
        "hard_due_on": None,
        "overdue_block_at": None,
        "suspension_days_per_late_day": None,
        "suspension_max_days": None,
        "auto_renews": False,
    }
    return whole | overrides


def lend_due_then(client, body: dict, headers: dict):
    """`POST /api/loans` with a typed `due_at` that may already have passed: the
    route's clock is held a day before that date for the one request, since a
    date before today is refused there (owner, Q387 of ticket 857). For a test
    that needs a loan already late. A later date lends at the clock as it is.
    The clock in force, a test's held one included, is put back after."""
    typed = datetime.fromisoformat(body["due_at"])
    due = typed if typed.tzinfo is None else typed.astimezone(UTC).replace(tzinfo=None)
    kept = loans_module._now
    held = min(kept(), due - timedelta(days=1))
    loans_module._now = lambda: held
    try:
        return client.post("/api/loans", json=body, headers=headers)
    finally:
        loans_module._now = kept


def lend_between_strangers(client, make_book, password_hash: str, index: int) -> dict:
    """One overdue loan whose adder, lender and borrower are three fresh accounts.

    **A cost test is only a cost test if every relationship on the page names a
    different row.** With one account adding, lending and borrowing everything,
    a dropped `joinedload` resolves out of the session's identity map and costs
    nothing at all. Measured 2026-08-29: on the fixtures these tests used to
    build, each of the four eager load options on `list_loans` and
    `list_overdue` could be deleted on its own with this whole file green, and
    one of the four was a wasted statement nobody had noticed. Three distinct
    parties per loan turn a missing option back into a lazy load per row, which
    is the only shape in which these tests assert anything.

    `_make_account` rather than the account fixtures, because a fixture is one
    account and this needs one per loan.
    """
    adder = _make_account(password_hash, f"adder{index}", is_admin=False)
    lender = _make_account(password_hash, f"lender{index}", is_admin=False)
    borrower = _make_account(password_hash, f"borrower{index}", is_admin=False)
    book = make_book(adder["headers"], title=f"Stranger {index}")
    res = lend_due_then(
        client,
        {
            "book_id": book["id"],
            "loaned_to_user_id": borrower["user"]["id"],
            "due_at": (datetime.now(UTC) - timedelta(days=3)).replace(tzinfo=None).isoformat(),
        },
        lender["headers"],
    )
    assert res.status_code == 201, res.text
    return res.json()


@pytest.fixture
def book(client, admin, make_book) -> dict:
    return make_book(admin["headers"], title="Lendable")


@pytest.fixture
def loan(client, admin, member, book) -> dict:
    res = client.post(
        "/api/loans",
        json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
        headers=admin["headers"],
    )
    assert res.status_code == 201, res.text
    return res.json()


def _a_patron(client, admin, card_number: str = "C1") -> dict:
    """A registered patron, through the route a desk's admin uses."""
    res = client.post(
        "/api/patrons",
        json={"card_number": card_number, "surname": "Lee", "given_names": "Pat"},
        headers=admin["headers"],
    )
    assert res.status_code == 201, res.text
    return res.json()


class TestCreateLoan:
    def test_creates_a_loan(self, loan, member):
        assert loan["loaned_to"]["username"] == "member"
        assert loan["returned_at"] is None

    def test_records_who_lent_it(self, loan):
        assert loan["loaned_by"]["username"] == "admin"

    def test_embeds_the_book(self, loan, book):
        assert loan["book"]["title"] == "Lendable"

    def test_the_book_reports_its_active_loan(self, client, admin, book, loan):
        fetched = client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()
        assert fetched["active_loan"]["id"] == loan["id"]

    def test_lending_an_already_lent_book_is_409(self, client, admin, member, book, loan):
        res = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        )
        assert res.status_code == 409

    def test_unknown_book_is_404(self, client, admin, member):
        res = client.post(
            "/api/loans",
            json={"book_id": 9999, "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        )
        assert res.status_code == 404

    def test_unknown_borrower_is_404(self, client, admin, book):
        res = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": 9999},
            headers=admin["headers"],
        )
        assert res.status_code == 404

    def test_requires_authentication(self, client, book, member):
        res = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
        )
        assert res.status_code == 401


class TestLendingABookMarkedNeverLent:
    """Refused once, then allowed. Neither silent nor forbidden: the reasoning
    is on `create_loan` and in docs/decisions.md."""

    @pytest.fixture
    def never_lent(self, client, admin, make_book) -> dict:
        book = make_book(admin["headers"], title="Signed first edition")
        res = client.patch(
            f"/api/books/{book['id']}",
            json={"lending": "never"},
            headers=admin["headers"],
        )
        assert res.status_code == 200, res.text
        return book

    def lend(self, client, admin, member, book, **extra):
        return client.post(
            "/api/loans",
            json={
                "book_id": book["id"],
                "loaned_to_user_id": member["user"]["id"],
                **extra,
            },
            headers=admin["headers"],
        )

    def test_the_first_attempt_is_refused(self, client, admin, member, never_lent):
        assert self.lend(client, admin, member, never_lent).status_code == 409

    def test_the_refusal_says_why_in_a_form_the_client_can_branch_on(self, client, admin, member, never_lent):
        """A code beside the sentence, because this 409 and the already-lent
        one mean different things and only one of them can be acknowledged."""
        detail = self.lend(client, admin, member, never_lent).json()["detail"]
        assert detail["code"] == "not_lendable"

    def test_nothing_was_recorded_by_the_refusal(self, client, admin, member, never_lent):
        self.lend(client, admin, member, never_lent)
        fetched = client.get(f"/api/books/{never_lent['id']}", headers=admin["headers"]).json()
        assert fetched["active_loan"] is None

    def test_acknowledging_it_lends_the_book(self, client, admin, member, never_lent):
        res = self.lend(client, admin, member, never_lent, acknowledge_not_lendable=True)
        assert res.status_code == 201
        assert res.json()["loaned_to"]["username"] == "member"

    def test_the_acknowledgement_is_not_remembered(self, client, admin, member, never_lent):
        """It is about one request, not about the book. A library that lent
        this once has not changed its mind about lending it in general."""
        loan = self.lend(client, admin, member, never_lent, acknowledge_not_lendable=True).json()
        client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])

        assert self.lend(client, admin, member, never_lent).status_code == 409

    def test_the_book_still_says_it_is_never_lent(self, client, admin, member, never_lent):
        self.lend(client, admin, member, never_lent, acknowledge_not_lendable=True)
        fetched = client.get(f"/api/books/{never_lent['id']}", headers=admin["headers"]).json()
        assert fetched["lending"] == "never"

    def test_the_other_two_values_are_not_checked_at_all(self, client, admin, member, make_book):
        """`in_use` is "come back later", which is a conversation rather than a
        rule, and `happy` is a yes."""
        for value in ("in_use", "happy"):
            book = make_book(admin["headers"], title=f"Book {value}")
            client.patch(
                f"/api/books/{book['id']}",
                json={"lending": value},
                headers=admin["headers"],
            )
            assert self.lend(client, admin, member, book).status_code == 201

    def test_an_unanswered_book_lends_without_a_prompt(self, client, admin, member, book):
        assert self.lend(client, admin, member, book).status_code == 201

    def test_an_acknowledgement_does_not_override_the_already_lent_409(
        self, client, admin, member, never_lent
    ):
        """The two refusals are unrelated, and only one of them has a way past
        it. A book that is out is out."""
        self.lend(client, admin, member, never_lent, acknowledge_not_lendable=True)

        res = self.lend(client, admin, member, never_lent, acknowledge_not_lendable=True)

        assert res.status_code == 409
        assert res.json()["detail"] == {"message": "Book is already loaned out", "code": "already_out"}

    def test_a_lend_losing_a_race_to_the_open_loan_index_answers_already_out(
        self, client, admin, member, book, monkeypatch
    ):
        """The check in `_refuse_to_lend` is blinded once, as a second checkout
        racing the first would find it, so the insert meets
        `uq_loans_one_open_per_book` at the flush."""
        assert self.lend(client, admin, member, book).status_code == 201
        real = lending.Loans.open_on
        calls = []

        def blind_once(db, book_ids):
            calls.append(book_ids)
            return {} if len(calls) == 1 else real(db, book_ids)

        monkeypatch.setattr(lending.Loans, "open_on", blind_once)

        res = self.lend(client, admin, member, book)

        assert res.status_code == 409
        assert res.json()["detail"] == {"message": "Book is already loaned out", "code": "already_out"}


class TestReturnLoan:
    def test_marks_it_returned(self, client, admin, loan):
        res = client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])
        assert res.status_code == 200
        assert res.json()["returned_at"] is not None

    def test_the_book_no_longer_reports_an_active_loan(self, client, admin, book, loan):
        client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])
        fetched = client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()
        assert fetched["active_loan"] is None

    def test_returning_frees_the_book_to_be_lent_again(self, client, admin, member, book, loan):
        client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])
        res = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        )
        assert res.status_code == 201

    def test_returning_twice_is_400(self, client, admin, loan):
        client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])
        res = client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])
        assert res.status_code == 400

    def test_unknown_loan_is_404(self, client, admin):
        assert client.put("/api/loans/9999/return", headers=admin["headers"]).status_code == 404

    def test_anyone_signed_in_may_record_a_return(self, client, member, loan):
        """Returning a book is a shelf action, not an ownership one."""
        res = client.put(f"/api/loans/{loan['id']}/return", headers=member["headers"])
        assert res.status_code == 200


class TestListLoans:
    def test_defaults_to_active_only(self, client, admin, loan):
        client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])
        assert items(client.get("/api/loans", headers=admin["headers"])) == []

    def test_active_only_false_includes_returned_loans(self, client, admin, loan):
        client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])
        listed = items(client.get("/api/loans", params={"active_only": "false"}, headers=admin["headers"]))
        assert len(listed) == 1

    def test_lists_an_active_loan(self, client, admin, loan):
        listed = items(client.get("/api/loans", headers=admin["headers"]))
        assert [item["id"] for item in listed] == [loan["id"]]

    def test_newest_first(self, client, admin, member, make_book):
        """Regression: loans created in the same second used to tie, because
        SQLite's CURRENT_TIMESTAMP has only second resolution. The query
        breaks the tie on id."""
        ids = []
        for title in ("First", "Second"):
            book = make_book(admin["headers"], title=title)
            ids.append(
                client.post(
                    "/api/loans",
                    json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
                    headers=admin["headers"],
                ).json()["id"]
            )
        listed = items(client.get("/api/loans", headers=admin["headers"]))
        assert [item["id"] for item in listed] == list(reversed(ids))

    def test_requires_authentication(self, client):
        assert client.get("/api/loans").status_code == 401


class TestDueDates:
    """A loan with no due date is still a loan.

    Most library lending has no deadline, so the field is optional. It exists so
    that an open loan can be called overdue by something other than a person
    remembering, which is the only reason to record a loan at all.
    """

    def past(self) -> str:
        return (datetime.now(UTC) - timedelta(days=3)).replace(tzinfo=None).isoformat()

    def future(self) -> str:
        return (datetime.now(UTC) + timedelta(days=7)).replace(tzinfo=None).isoformat()

    def lend(self, client, admin, member, book, due_at=None):
        payload = {"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]}
        if due_at is not None:
            return lend_due_then(client, payload | {"due_at": due_at}, admin["headers"])
        return client.post("/api/loans", json=payload, headers=admin["headers"])

    def test_a_loan_needs_no_due_date(self, client, admin, member, make_book):
        book = make_book(admin["headers"])

        res = self.lend(client, admin, member, book)

        assert res.status_code == 201
        assert res.json()["due_at"] is None
        assert res.json()["is_overdue"] is False

    def test_records_a_due_date(self, client, admin, member, make_book):
        book = make_book(admin["headers"])

        res = self.lend(client, admin, member, book, self.future())

        assert res.json()["due_at"] is not None
        assert res.json()["is_overdue"] is False

    def test_a_passed_deadline_is_overdue(self, client, admin, member, make_book):
        book = make_book(admin["headers"])

        self.lend(client, admin, member, book, self.past())

        # Read after the lend: the lend's own answer is at the clock held a
        # day before the date typed (`lend_due_then`).
        res = client.get("/api/loans", headers=admin["headers"])

        assert res.json()["items"][0]["is_overdue"] is True

    def test_a_returned_loan_is_never_overdue(self, client, admin, member, make_book):
        """The field answers "chase this", not "was this late"."""
        book = make_book(admin["headers"])
        loan = self.lend(client, admin, member, book, self.past()).json()

        returned = client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])

        assert returned.json()["is_overdue"] is False

    def test_overdue_only_filters_the_listing(self, client, admin, member, make_book):
        late = make_book(admin["headers"], title="Late")
        fine = make_book(admin["headers"], title="Fine")
        self.lend(client, admin, member, late, self.past())
        self.lend(client, admin, member, fine, self.future())

        res = client.get("/api/loans", params={"overdue_only": True}, headers=admin["headers"])

        assert [item["book"]["title"] for item in res.json()["items"]] == ["Late"]

    def test_overdue_only_reports_an_honest_total(self, client, admin, member, make_book):
        """Filtered in SQL rather than by discarding rows after serialising, or
        `total` and the paging would describe a different set than `items`."""
        late = make_book(admin["headers"], title="Late")
        fine = make_book(admin["headers"], title="Fine")
        self.lend(client, admin, member, late, self.past())
        self.lend(client, admin, member, fine, self.future())

        res = client.get("/api/loans", params={"overdue_only": True}, headers=admin["headers"])

        assert res.json()["total"] == 1

    def test_overdue_only_excludes_a_loan_with_no_deadline(self, client, admin, member, make_book):
        book = make_book(admin["headers"])
        self.lend(client, admin, member, book)

        res = client.get("/api/loans", params={"overdue_only": True}, headers=admin["headers"])

        assert res.json()["total"] == 0

    def test_overdue_only_excludes_a_returned_loan(self, client, admin, member, make_book):
        book = make_book(admin["headers"])
        loan = self.lend(client, admin, member, book, self.past()).json()
        client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])

        res = client.get(
            "/api/loans",
            params={"overdue_only": True, "active_only": False},
            headers=admin["headers"],
        )

        assert res.json()["total"] == 0


class TestTheNestedBook:
    """`LoanOut.book` carries no field that depends on who is asking.

    **It used to, and two routes of three answered them wrongly.** The nested
    book was a `BookOut`, whose per request half a bare `model_validate` cannot
    fill, so the two single loan routes served `my_status: "unread"` and
    `active_loan: null` whatever the reader had done with the book. The list
    route escaped it by running every book through `books_to_out` a second
    time, eight statements to fill twelve fields the only client does not read.

    The type is `BookColumns` now, so the wrong answer is not representable and
    the second pass is gone. These tests pin the absence rather than the values,
    because the values were never the point: a loan is not a reading record.
    """

    #: Everything `ViewerFields` declares, read off the model rather than
    #: listed, so a thirteenth per viewer field is covered by the commit that
    #: adds it rather than by somebody remembering this test.
    def _viewer_fields(self) -> set[str]:
        from schemas.book import ViewerFields

        return set(ViewerFields.model_fields)

    def test_the_nested_book_carries_none_of_them(self, client, admin, member, make_book):
        book = make_book(admin["headers"], title="Dune")
        client.put(
            f"/api/books/{book['id']}/status",
            json={"status": "read"},
            headers=admin["headers"],
        )
        client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        )

        [loan] = client.get("/api/loans", headers=admin["headers"]).json()["items"]

        assert set(loan["book"]) & self._viewer_fields() == set()

    def test_the_single_loan_routes_agree_with_the_listing(self, client, admin, member, make_book):
        """The two that carried the defect, and the reason this asserts they
        match rather than asserting a value on each: one type serves all three,
        so the shapes agreeing is the whole claim."""
        book = make_book(admin["headers"], title="Dune")
        created = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        ).json()

        [listed] = client.get("/api/loans", headers=admin["headers"]).json()["items"]

        assert set(created["book"]) == set(listed["book"])
        assert created["book"]["title"] == "Dune"

    def test_it_still_carries_what_the_row_reading_it_needs(self, client, admin, member, make_book):
        """`LoanRow` renders the title, the author and the cover. Pinned so the
        narrowing above cannot quietly take one of them."""
        book = make_book(admin["headers"], title="Dune", author="Frank Herbert")
        client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        )

        [loan] = client.get("/api/loans", headers=admin["headers"]).json()["items"]

        assert loan["book"]["title"] == "Dune"
        assert loan["book"]["author"] == "Frank Herbert"
        assert "cover_url" in loan["book"]

    def test_a_page_of_loans_costs_the_same_whatever_its_length(
        self, client, admin, make_book, password_hash
    ):
        """It was 53 statements for 25 loans: the N+1 the docs say was fixed.

        **Two lengths, not a ceiling.** This asserted `<= 12` and a smaller
        count is a weaker inequality, so it went on passing with an option
        deleted and the count one below the ceiling. What is claimed is that
        the cost is constant in the number of loans, which two measurements
        decide and one cannot.

        The equality on the number is exact for the same reason: a constant
        statement added **or removed** is then noticed rather than absorbed.
        Moving it is allowed when the change is deliberate and measured.

        **The options are `lending.RENDERED` since 2026-09-17, one plan for both
        loan pages, and both pages keep their own count.** The plan being shared
        is what makes a single assertion tempting, and it is the wrong trade:
        the two routes differ in their ordering and in where their query comes
        from, so what each count pins is that *this* route still applies the
        plan. One assertion would pass a route that stopped, which is measured
        rather than argued: deleting `.options(*lending.RENDERED)` from
        `list_overdue` alone reds that route's count and leaves this one green.

        What it pins, measured 2026-08-29 by deleting each option alone:
        `.joinedload(Book.added_by)` on the loan's Book, +3 and +10, one member
        per loan.
        **`Loan.loaned_to` and `Loan.loaned_by` are load bearing here too**, and
        this docstring said the opposite until 2026-09-17. They were free while
        a second `books_to_out` pass joinedloaded both users over every active
        loan on the page, and that pass went when `LoanOut.book` narrowed to a
        `BookColumns`: `_to_out_many` is a plain comprehension now and nothing
        else populates either relationship. `routers/loans.py` recorded that
        correction on 2026-09-16 and these two docstrings were not read.

        Re-measured 2026-09-17 by deleting `joinedload(Loan.loaned_to)` alone:
        10 at three loans and 17 at ten, against the 7 below at both lengths.
        """
        for index in range(3):
            lend_between_strangers(client, make_book, password_hash, index)
        short_cost, short_total = selects_for(client, admin["headers"], "/api/loans")

        for index in range(3, 10):
            lend_between_strangers(client, make_book, password_hash, index)
        long_cost, long_total = selects_for(client, admin["headers"], "/api/loans")

        # The rows really were built, so a cost met by returning nothing cannot
        # pass, and the two runs really do differ in length.
        assert (short_total, long_total) == (3, 10)

        assert short_cost == long_cost, (
            f"{short_cost} selects for 3 loans and {long_cost} for 10: "
            "the cost moves with the page, which is the N+1 this exists to catch"
        )
        # What makes up the constant is deliberately not enumerated here: this
        # repository has restated that breakdown wrongly twice, both times by
        # editing prose rather than measuring.
        #
        # **12 until 2026-09-16, when the nested book became a `BookColumns`.**
        # The route stopped running every book on the page through
        # `books_to_out` a second time, eight statements, and took three
        # `selectinload`s of its own instead. Measured at both lengths.
        # **7 until 2026-10-15**, when the nested book gained `online_links`
        # and `lending.RENDERED` a fourth collection load.
        assert long_cost == 8, f"{long_cost} selects for 10 loans"

    def test_a_page_of_returned_loans_costs_the_same_whatever_its_length(
        self, client, admin, make_book, password_hash
    ):
        """A page of returned loans costs what a page of open ones costs.

        **It is no longer the only page `Loan.loaned_to` and `Loan.loaned_by`
        are observable on**, which is what this docstring said until
        2026-09-17. They were free on the default page while a second
        `books_to_out` pass fetched every active loan there with both users
        joinedloaded; that pass is gone, so both options are load bearing at
        every `active_only` and the test above pins them too. Measured
        2026-08-29 on this page: deleting either alone costs +3 at three loans
        and +10 at ten.

        What this page still carries alone is the `active_only=false` arm
        itself: a returned loan is in no such fetch by anybody.
        """
        for index in range(10):
            row = lend_between_strangers(client, make_book, password_hash, index)
            client.put(f"/api/loans/{row['id']}/return", headers=admin["headers"])
            if index == 2:
                short_cost, short_total = selects_for(
                    client, admin["headers"], "/api/loans?active_only=false"
                )
        long_cost, long_total = selects_for(client, admin["headers"], "/api/loans?active_only=false")

        assert (short_total, long_total) == (3, 10)

        assert short_cost == long_cost, (
            f"{short_cost} selects for 3 returned loans and {long_cost} for 10: "
            "the cost moves with the page, which is the N+1 this exists to catch"
        )
        assert long_cost == 8, f"{long_cost} selects for 10 returned loans"

    def test_a_page_of_loans_naming_typed_catalogues_costs_what_one_naming_none_does(
        self, client, db, admin, make_book, password_hash, typed_catalogue
    ):
        """The label rides `lending.RENDERED`; lazy, it is one SELECT per catalogue.

        **Two distinct catalogues**, because the lazy load reuses the identity
        map: one catalogue would cost a single statement whatever the page held.
        """
        db.add(
            CatalogueTarget(
                source="added_4567cdef",
                rank=101,
                transport="sru",
                base_url="https://other.example/sru",
                reader="marc_plain",
                answers_lookup=True,
                answers_search=False,
                metered=False,
                needs_key=False,
                sru_version="1.2",
                query_parameter="query",
                record_schema="marcxml",
                isbn_index="bath.isbn",
                lookup_records=1,
                timeout_seconds=5.0,
                is_seeded=False,
                label="Another catalogue",
                added_at=datetime(2026, 11, 25),
            )
        )
        rows = [lend_between_strangers(client, make_book, password_hash, index) for index in range(4)]
        without, _ = selects_for(client, admin["headers"], "/api/loans")

        for row, key in zip(rows, [typed_catalogue, typed_catalogue, "added_4567cdef", None], strict=True):
            instance = db.get(Book, row["book"]["id"]).instance
            instance.record_origin = RecordOrigin.TYPED_CATALOGUE
            instance.record_typed_catalogue = key
        db.commit()
        with_typed, total = selects_for(client, admin["headers"], "/api/loans")
        labels = sorted(
            str(loan["book"]["record_catalogue_label"])
            for loan in client.get("/api/loans", headers=admin["headers"]).json()["items"]
        )

        assert (total, labels) == (
            4,
            ["A regional catalogue", "A regional catalogue", "Another catalogue", "None"],
        ), "no label was read, so this measures nothing"
        assert with_typed == without, f"{with_typed} selects naming two catalogues, {without} naming none"

    @pytest.mark.parametrize("url", ["/api/loans", "/api/loans/overdue"])
    def test_a_loan_page_reads_its_books_from_the_shelf_row_alone(
        self, client, admin, make_book, password_hash, url
    ):
        """The statement listing loans names `books` and `instances` once each,
        the shelf's own joins.

        A `joinedload(Loan.book)` in `lending.RENDERED` joins `books` again as
        an outer join, which SQLite materialises over the whole table on every
        page, and a `joinedload(Book.instance)` joins `instances` again. The
        cost tests above cannot see either: the second join costs no extra
        statement.
        """
        lend_between_strangers(client, make_book, password_hash, 0)
        seen: list[str] = []

        def record(conn, cursor, statement, *rest):
            seen.append(statement)

        engine = database.engine
        event.listen(engine, "before_cursor_execute", record)
        try:
            assert client.get(url, headers=admin["headers"]).json()["total"] == 1
        finally:
            event.remove(engine, "before_cursor_execute", record)

        [listing] = [row for row in seen if "loans.id AS loans_id" in row]
        for table in ("books", "instances"):
            assert len(re.findall(rf"\b(?:FROM|JOIN)\s+\(?\s*{table}\b", listing)) == 1, (table, listing)


class TestOneOpenLoanPerBook:
    """The application enforces this in three places. The database enforces it
    once, so a fourth place cannot get it wrong."""

    def test_the_database_refuses_a_second_open_loan(self, client, admin, member, make_book, db):
        book = make_book(admin["headers"])
        res = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        )
        assert res.status_code == 201, res.text

        db.add(
            Loan(
                book_id=book["id"],
                loaned_to_user_id=admin["user"]["id"],
                loaned_by_user_id=admin["user"]["id"],
            )
        )

        with pytest.raises(IntegrityError):
            db.commit()

    def test_a_returned_loan_does_not_block_the_next_one(self, client, admin, member, make_book):
        """Partial, not plain: a book lent, returned and lent again is two rows
        with the same book_id, and that is the normal case."""
        book = make_book(admin["headers"])
        payload = {"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]}
        loan = client.post("/api/loans", json=payload, headers=admin["headers"]).json()
        client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])

        again = client.post("/api/loans", json=payload, headers=admin["headers"])

        assert again.status_code == 201


class TestLendingToSomeoneWithoutAnAccount:
    """The people most likely to keep a book are the ones who will never have
    an account here. `loaned_to_name` is a free-text borrower; exactly one of
    it and `loaned_to_user_id` is set, in the schema and in the database.
    """

    def test_a_name_is_accepted_instead_of_a_member(self, client, admin, book):
        res = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_name": "the neighbour"},
            headers=admin["headers"],
        )
        assert res.status_code == 201, res.text
        assert res.json()["loaned_to_name"] == "the neighbour"

    def test_the_member_fields_are_empty_for_an_external(self, client, admin, book):
        body = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_name": "the neighbour"},
            headers=admin["headers"],
        ).json()
        assert body["loaned_to"] is None
        assert body["loaned_to_user_id"] is None

    def test_naming_both_is_422(self, client, admin, member, book):
        res = client.post(
            "/api/loans",
            json={
                "book_id": book["id"],
                "loaned_to_user_id": member["user"]["id"],
                "loaned_to_name": "the neighbour",
            },
            headers=admin["headers"],
        )
        assert res.status_code == 422

    def test_naming_neither_is_422(self, client, admin, book):
        res = client.post("/api/loans", json={"book_id": book["id"]}, headers=admin["headers"])
        assert res.status_code == 422

    def test_a_whitespace_name_is_422(self, client, admin, book):
        """It satisfies IS NOT NULL and identifies nobody."""
        res = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_name": "   "},
            headers=admin["headers"],
        )
        assert res.status_code == 422

    def test_a_name_is_trimmed(self, client, admin, book):
        body = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_name": "  Ada  "},
            headers=admin["headers"],
        ).json()
        assert body["loaned_to_name"] == "Ada"

    def test_a_name_carrying_a_nul_is_422(self, client, admin, book):
        """Postgres text cannot hold a NUL, and the insert answered 500 there."""
        res = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_name": "Ada\x00Ada"},
            headers=admin["headers"],
        )
        assert res.status_code == 422

    def test_an_overlong_name_is_422(self, client, admin, book):
        res = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_name": "x" * 121},
            headers=admin["headers"],
        )
        assert res.status_code == 422

    def test_it_still_counts_as_the_book_being_out(self, client, admin, book):
        client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_name": "the neighbour"},
            headers=admin["headers"],
        )
        fetched = client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()
        assert fetched["active_loan"]["loaned_to_name"] == "the neighbour"

    def test_lending_it_again_is_still_409(self, client, admin, member, book):
        client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_name": "the neighbour"},
            headers=admin["headers"],
        )
        res = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        )
        assert res.status_code == 409

    def test_it_can_be_returned(self, client, admin, book):
        loan_id = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_name": "the neighbour"},
            headers=admin["headers"],
        ).json()["id"]

        res = client.put(f"/api/loans/{loan_id}/return", headers=admin["headers"])
        assert res.status_code == 200
        assert res.json()["returned_at"] is not None

    def test_it_appears_in_the_loans_list(self, client, admin, book):
        client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_name": "the neighbour"},
            headers=admin["headers"],
        )
        rows = items(client.get("/api/loans", headers=admin["headers"]))
        assert [row["loaned_to_name"] for row in rows] == ["the neighbour"]

    def test_an_external_loan_of_an_invisible_book_stays_hidden(self, client, admin, member, make_book):
        """The borrower being external changes nothing about the privacy rule."""
        private = make_book(admin["headers"], title="A diary", is_private=True)
        client.post(
            "/api/loans",
            json={"book_id": private["id"], "loaned_to_name": "the neighbour"},
            headers=admin["headers"],
        )
        assert items(client.get("/api/loans", headers=member["headers"])) == []


def _register_patron(client, admin, **overrides) -> dict:
    """A patron registered as the desk registers one, through the patron route."""
    body = {"card_number": "C1", "surname": "Lee", "given_names": "Pat"} | overrides
    res = client.post("/api/patrons", json=body, headers=admin["headers"])
    assert res.status_code == 201, res.text
    return res.json()


def _lend_to_patron(client, headers, book_id: int, patron_id: int):
    return client.post(
        "/api/loans", json={"book_id": book_id, "loaned_to_patron_id": patron_id}, headers=headers
    )


class TestLendingToAPatron:
    """A registered patron is the third kind of borrower: named by an admin, or
    by any member in library mode (Q231)."""

    def test_an_admin_lends_to_a_patron(self, client, admin, book):
        patron = _register_patron(client, admin)

        res = _lend_to_patron(client, admin["headers"], book["id"], patron["id"])

        assert res.status_code == 201, res.text
        assert res.json()["to_patron"] is True

    def test_the_loan_names_neither_a_member_nor_a_typed_name(self, client, db, admin, book):
        patron = _register_patron(client, admin)

        _lend_to_patron(client, admin["headers"], book["id"], patron["id"])

        loan = db.query(Loan).one()
        assert (loan.loaned_to_patron_id, loan.loaned_to_user_id, loan.loaned_to_name) == (
            patron["id"],
            None,
            None,
        )

    def test_the_response_carries_no_patron_id(self, client, admin, book):
        """A flag says a patron has the book; the id would say which one to anybody who sees it."""
        patron = _register_patron(client, admin)

        body = _lend_to_patron(client, admin["headers"], book["id"], patron["id"]).json()

        assert "loaned_to_patron_id" not in body

    def test_the_book_says_a_patron_has_it(self, client, admin, book):
        patron = _register_patron(client, admin)
        _lend_to_patron(client, admin["headers"], book["id"], patron["id"])

        fetched = client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()

        assert fetched["active_loan"]["to_patron"] is True

    def test_a_loan_to_a_member_is_not_to_a_patron(self, loan):
        assert loan["to_patron"] is False

    def test_a_member_naming_a_patron_in_a_household_is_a_403(self, client, admin, member, book):
        patron = _register_patron(client, admin)

        assert _lend_to_patron(client, member["headers"], book["id"], patron["id"]).status_code == 403

    def test_a_member_in_a_household_learns_nothing_about_a_patron_id_that_does_not_exist(
        self, client, member, book
    ):
        """403 before the lookup, as on the patron routes, so no id answers differently."""
        assert _lend_to_patron(client, member["headers"], book["id"], 999).status_code == 403

    def test_a_member_in_library_mode_lends_to_a_patron_by_id(self, client, db, admin, member, book):
        patron = _register_patron(client, admin)
        library_mode(db)

        res = _lend_to_patron(client, member["headers"], book["id"], patron["id"])

        assert (res.status_code, res.json()["to_patron"], res.json()["patron"]) == (201, True, None)

    def test_a_patron_that_does_not_exist_is_a_404_to_a_member_in_library_mode(
        self, client, db, member, book
    ):
        library_mode(db)

        assert _lend_to_patron(client, member["headers"], book["id"], 999).status_code == 404

    def test_a_patron_that_does_not_exist_is_a_404_to_an_admin(self, client, admin, book):
        res = _lend_to_patron(client, admin["headers"], book["id"], 999)

        assert (res.status_code, res.json()["detail"]) == (404, "Patron not found")

    def test_naming_a_patron_and_a_typed_name_is_422(self, client, admin, book):
        patron = _register_patron(client, admin)

        res = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_patron_id": patron["id"], "loaned_to_name": "Pat"},
            headers=admin["headers"],
        )

        assert res.status_code == 422

    def test_naming_a_patron_and_a_member_is_422(self, client, admin, member, book):
        patron = _register_patron(client, admin)

        res = client.post(
            "/api/loans",
            json={
                "book_id": book["id"],
                "loaned_to_patron_id": patron["id"],
                "loaned_to_user_id": member["user"]["id"],
            },
            headers=admin["headers"],
        )

        assert res.status_code == 422

    def test_an_expired_registration_still_lends(self, client, admin, book):
        """No circulation policy: the form shows the expiry and the desk decides."""
        patron = _register_patron(client, admin, expires_on="2001-02-03")

        assert _lend_to_patron(client, admin["headers"], book["id"], patron["id"]).status_code == 201

    def test_lending_twice_to_a_registered_patron_registers_nobody_twice(self, client, db, admin, book):
        """The ticket's flow: register at the first loan, then find and lend again."""
        patron = _register_patron(client, admin)
        first = _lend_to_patron(client, admin["headers"], book["id"], patron["id"]).json()
        client.put(f"/api/loans/{first['id']}/return", headers=admin["headers"])

        again = _lend_to_patron(client, admin["headers"], book["id"], patron["id"])

        assert again.status_code == 201, again.text
        assert (db.query(Patron).count(), db.query(Loan).count()) == (1, 2)


#: A name and a card no other text in a response could contain, so a body
#: holding either is caught by a substring test.
_PATRON = {"given_names": "Quillon", "surname": "Vanderspeck", "card_number": "QV-7731"}


def _loan_on(client, reader, book_id: int, surface: str) -> dict:
    """The patron's loan as one surface serves it to this reader."""
    if surface == "book":
        return client.get(f"/api/books/{book_id}", headers=reader["headers"]).json()["active_loan"]
    path = {"loans": "/api/loans", "overdue": "/api/loans/overdue"}[surface]
    [row] = items(client.get(path, headers=reader["headers"]))
    return row


#: Each surface a member reads a loan on, under each mode it lists one in.
_MEMBER_SURFACES = [("book", False), ("book", True), ("loans", False), ("loans", True), ("overdue", True)]


class TestOnlyAnAdminLearnsWhichPatron:
    """An admin reads the patron's name and card on every loan surface (owner,
    2026-11-20); a member reads that a registered patron has the book, and no more.

    A member's overdue arm runs in library mode alone, the one mode where that
    page lists a loan somebody else made; outside it the page is empty and the
    arm would pass on nothing. The book and the loans list run in both modes,
    since a leak on either mode's path is one.
    """

    @pytest.fixture
    def lent(self, client, admin, book) -> dict:
        patron = _register_patron(client, admin, **_PATRON)
        past = (datetime.now(UTC) - timedelta(days=3)).replace(tzinfo=None).isoformat()
        res = lend_due_then(
            client,
            {"book_id": book["id"], "loaned_to_patron_id": patron["id"], "due_at": past},
            admin["headers"],
        )
        assert res.status_code == 201, res.text
        return res.json()

    def test_the_admin_who_lent_it_reads_the_patron(self, lent):
        assert lent["patron"] == _PATRON

    @pytest.mark.parametrize("surface", ["book", "loans", "overdue"])
    def test_an_admin_reads_the_patron_on_every_surface(self, client, admin, book, lent, surface):
        assert _loan_on(client, admin, book["id"], surface)["patron"] == _PATRON

    @pytest.mark.parametrize(("surface", "library"), _MEMBER_SURFACES)
    def test_a_member_reads_that_a_patron_has_it_and_not_who(
        self, client, db, member, book, lent, surface, library
    ):
        library_mode(db, library)
        loan = _loan_on(client, member, book["id"], surface)

        assert (loan["to_patron"], loan["patron"]) == (True, None)

    @pytest.mark.parametrize(("surface", "library"), _MEMBER_SURFACES)
    def test_no_member_response_carries_the_name_or_the_card(
        self, client, db, member, book, lent, surface, library
    ):
        library_mode(db, library)
        path = {"book": "/api/books/{id}", "loans": "/api/loans", "overdue": "/api/loans/overdue"}[surface]
        res = client.get(path.format(id=book["id"]), headers=member["headers"])

        assert res.status_code == 200, res.text
        # Its own precondition, so the arm does not pass on a body with no loan
        # in it should its sibling ever stop running this surface.
        assert '"to_patron":true' in res.text
        assert [value for value in _PATRON.values() if value in res.text] == []

    def test_a_member_returning_the_book_is_not_told_who_had_it(self, client, member, lent):
        res = client.put(f"/api/loans/{lent['id']}/return", headers=member["headers"])

        assert res.status_code == 200, res.text
        assert [value for value in _PATRON.values() if value in res.text] == []

    @pytest.mark.parametrize("fmt", ["csv", "txt", "html"])
    def test_an_admins_export_names_no_patron(self, client, admin, lent, fmt):
        """The export is the admin's own catalogue, and a loan is not part of it."""
        res = client.get("/api/books/export", params={"format": fmt}, headers=admin["headers"])

        assert res.status_code == 200, res.text
        assert [value for value in _PATRON.values() if value in res.text] == []


class TestOverdueNotify:
    """`POST /api/loans/overdue/notify`: the digest, run by hand.

    The behaviour it drives is pinned in `tests/test_notifications.py`. What is
    here is the route: who may call it, and that "overdue" is not read as a
    loan id.
    """

    def test_a_member_may_not_run_it(self, client, member):
        assert client.post("/api/loans/overdue/notify", headers=member["headers"]).status_code == 403

    def test_it_needs_a_token(self, client):
        assert client.post("/api/loans/overdue/notify").status_code == 401

    def test_it_reports_that_nothing_is_configured(self, client, admin):
        body = client.post("/api/loans/overdue/notify", headers=admin["headers"]).json()
        assert body["sent"] is False
        assert body["loans"] == 0

    def test_the_literal_path_is_not_read_as_a_loan_id(self, client, admin):
        """The route-order rule. A 422 here would mean `overdue` had been
        matched against `{loan_id}`."""
        res = client.post("/api/loans/overdue/notify", headers=admin["headers"])
        assert res.status_code == 200

    def test_a_webhook_port_out_of_range_is_refused_at_the_endpoint(self, client, admin, db):
        """Written by a restore, past the settings check: the send refuses it
        rather than failing inside the connect. The host is passed through so
        the suite's own router cannot answer for the connect. The reason is
        what pins the refusal: any failure inside a sender answers 200 now."""
        settings_store.set_value(db, SettingKey.OVERDUE_WEBHOOK_ENABLED, "true")
        settings_store.set_value(db, SettingKey.OVERDUE_WEBHOOK_URL, "https://127.0.0.1:99999/hooks/t/abcdef")
        book = Book(title="Dune", is_private=False, added_by_user_id=admin["user"]["id"])
        db.add(book)
        db.flush()
        db.add(
            Loan(
                book_id=book.id,
                loaned_to_name="Kim",
                loaned_by_user_id=admin["user"]["id"],
                due_at=(datetime.now(UTC) - timedelta(days=3)).replace(tzinfo=None),
            )
        )
        db.commit()

        with respx.mock(assert_all_called=False) as mock:
            mock.route(host="127.0.0.1").pass_through()
            res = client.post("/api/loans/overdue/notify", headers=admin["headers"])

        assert res.status_code == 200
        assert res.json()["reason"] == "no_url"
        assert res.json()["sent"] is False


class TestMyOverdue:
    """`GET /api/loans/overdue/mine`: the in app reminder (#86).

    Who sees what is pinned in `tests/test_notifications.py`, on
    `overdue_for_viewer`. What is here is the route: that it needs a session and
    not an admin, that the toggle reaches it, and that `overdue` is not read as
    a loan id.
    """

    def past(self) -> str:
        return (datetime.now(UTC) - timedelta(days=3)).replace(tzinfo=None).isoformat()

    def lend(self, client, admin, member, book):
        return lend_due_then(
            client,
            {
                "book_id": book["id"],
                "loaned_to_user_id": member["user"]["id"],
                "due_at": self.past(),
            },
            admin["headers"],
        )

    def test_it_needs_a_token(self, client):
        assert client.get("/api/loans/overdue/mine").status_code == 401

    def test_a_member_may_read_their_own(self, client, admin, member, make_book):
        """Not admin only, and that is the point: it is the channel a household
        with no mailbox, no bot and no receiver still has."""
        book = make_book(admin["headers"])
        self.lend(client, admin, member, book)

        body = client.get("/api/loans/overdue/mine", headers=member["headers"]).json()

        assert body == {"enabled": True, "count": 1}

    def test_it_is_on_without_anybody_configuring_anything(self, client, member):
        """A fresh install, nothing set up. Every other channel answers nothing
        here, which is the complaint #86 was filed about."""
        body = client.get("/api/loans/overdue/mine", headers=member["headers"]).json()
        assert body["enabled"] is True

    def test_switching_it_off_reports_nothing_rather_than_a_count(self, client, admin, member, make_book):
        """A household that turned the banner off should see no banner, and the
        page should not have to read the admin-only settings record to find
        that out."""
        book = make_book(admin["headers"])
        self.lend(client, admin, member, book)
        client.put(
            "/api/settings",
            json={"overdue_in_app_enabled": False},
            headers=admin["headers"],
        )

        body = client.get("/api/loans/overdue/mine", headers=member["headers"]).json()

        assert body == {"enabled": False, "count": 0}

    def test_the_literal_path_is_not_read_as_a_loan_id(self, client, member):
        """The route-order rule. A 422 here would mean `overdue` had been
        matched against a path parameter."""
        assert client.get("/api/loans/overdue/mine", headers=member["headers"]).status_code == 200


class TestListOverdue:
    """`GET /api/loans/overdue`: the list behind the banner (#102).

    Who may read which loan is pinned in `tests/test_notifications.py`, on
    `overdue_for_viewer`. What is here is the route: that it uses that rule
    rather than the loans list's wider one, that the in app switch reaches it,
    and that `overdue` is not read as a loan id.
    """

    def past(self) -> str:
        return (datetime.now(UTC) - timedelta(days=3)).replace(tzinfo=None).isoformat()

    def lend(self, client, headers, book, to_user_id):
        res = lend_due_then(
            client,
            {
                "book_id": book["id"],
                "loaned_to_user_id": to_user_id,
                "due_at": self.past(),
            },
            headers,
        )
        assert res.status_code == 201, res.text
        return res.json()

    def test_it_needs_a_token(self, client):
        assert client.get("/api/loans/overdue").status_code == 401

    def test_the_literal_path_is_not_read_as_a_loan_id(self, client, member):
        """The route-order rule. A 422 here would mean `overdue` had been
        matched against a path parameter."""
        assert client.get("/api/loans/overdue", headers=member["headers"]).status_code == 200

    def test_it_lists_the_loan_a_member_borrowed(self, client, admin, member, make_book):
        book = make_book(admin["headers"], title="Lent out")
        self.lend(client, admin["headers"], book, member["user"]["id"])

        body = client.get("/api/loans/overdue", headers=member["headers"]).json()

        assert body["total"] == 1
        assert [row["book"]["title"] for row in body["items"]] == ["Lent out"]
        assert body["items"][0]["is_overdue"] is True

    def test_a_loan_that_is_not_yet_due_is_absent(self, client, admin, member, make_book):
        book = make_book(admin["headers"], title="Still fine")
        soon = (datetime.now(UTC) + timedelta(days=3)).replace(tzinfo=None).isoformat()
        client.post(
            "/api/loans",
            json={
                "book_id": book["id"],
                "loaned_to_user_id": member["user"]["id"],
                "due_at": soon,
            },
            headers=admin["headers"],
        )

        body = client.get("/api/loans/overdue", headers=member["headers"]).json()

        assert body["total"] == 0

    def test_a_member_does_not_read_a_loan_they_are_not_party_to(
        self, client, admin, member, other_user, make_book
    ):
        """The whole reason this is a new endpoint rather than
        `overdue_only=true` on the loans list. That one is rooted at the Shelf
        and stops there, so it answers with this row; this one applies
        `sees_every_loan` and does not."""
        book = make_book(admin["headers"], title="Somebody else's business")
        self.lend(client, admin["headers"], book, other_user["user"]["id"])

        overdue = client.get("/api/loans/overdue", headers=member["headers"]).json()
        wider = client.get("/api/loans", params={"overdue_only": True}, headers=member["headers"]).json()

        assert overdue["total"] == 0
        assert wider["total"] == 1

    def test_an_admin_reads_every_overdue_loan_on_their_shelf(
        self, client, admin, member, other_user, make_book
    ):
        book = make_book(admin["headers"], title="Staff can see this")
        self.lend(client, admin["headers"], book, other_user["user"]["id"])
        # Lent by the admin, so `loaned_by` alone would have matched. Re-lend
        # through the member so neither party is the admin.
        second = make_book(member["headers"], title="Neither party is the admin")
        self.lend(client, member["headers"], second, other_user["user"]["id"])

        body = client.get("/api/loans/overdue", headers=admin["headers"]).json()

        assert sorted(row["book"]["title"] for row in body["items"]) == [
            "Neither party is the admin",
            "Staff can see this",
        ]

    def test_a_private_book_somebody_else_added_never_appears(
        self, client, admin, member, other_user, make_book
    ):
        """The Shelf, not the loan clauses, is what stops this. An admin is not
        a superuser over another member's private books anywhere else in this
        app and is not made one here."""
        book = make_book(member["headers"], title="Members only", is_private=True)
        self.lend(client, member["headers"], book, other_user["user"]["id"])

        body = client.get("/api/loans/overdue", headers=admin["headers"]).json()

        assert body["total"] == 0

    def test_switching_the_in_app_channel_off_empties_it(self, client, admin, member, make_book):
        """The setting is spelled "show overdue loans in the app", and this page
        is what it shows."""
        book = make_book(admin["headers"], title="Hidden by the switch")
        self.lend(client, admin["headers"], book, member["user"]["id"])
        client.put(
            "/api/settings",
            json={"overdue_in_app_enabled": False},
            headers=admin["headers"],
        )

        body = client.get("/api/loans/overdue", headers=member["headers"]).json()

        assert body == {"items": [], "total": 0, "page": 1, "page_size": 50}

    def test_the_loans_list_is_not_affected_by_that_switch(self, client, admin, member, make_book):
        """A loan list is not the reminder channel. Switching the channel off
        must not hide a household's loans from the loans page."""
        book = make_book(admin["headers"], title="Still on the loans page")
        self.lend(client, admin["headers"], book, member["user"]["id"])
        client.put(
            "/api/settings",
            json={"overdue_in_app_enabled": False},
            headers=admin["headers"],
        )

        body = client.get("/api/loans", params={"overdue_only": True}, headers=member["headers"]).json()

        assert body["total"] == 1

    def test_the_most_overdue_comes_first(self, client, admin, member, make_book):
        """`overdue_for_viewer` orders by `due_at`, and the page is read from
        the top: the book somebody has had longest is the one to chase."""
        older = make_book(admin["headers"], title="Older")
        newer = make_book(admin["headers"], title="Newer")
        for book, days in ((newer, 2), (older, 40)):
            lend_due_then(
                client,
                {
                    "book_id": book["id"],
                    "loaned_to_user_id": member["user"]["id"],
                    "due_at": (datetime.now(UTC) - timedelta(days=days)).replace(tzinfo=None).isoformat(),
                },
                admin["headers"],
            )

        body = client.get("/api/loans/overdue", headers=member["headers"]).json()

        assert [row["book"]["title"] for row in body["items"]] == ["Older", "Newer"]

    def test_a_returned_loan_is_gone_however_late_it_was(self, client, admin, member, make_book):
        book = make_book(admin["headers"], title="Came back")
        loan = self.lend(client, admin["headers"], book, member["user"]["id"])
        client.put(f"/api/loans/{loan['id']}/return", headers=member["headers"])

        body = client.get("/api/loans/overdue", headers=member["headers"]).json()

        assert body["total"] == 0

    def test_the_overdue_page_costs_the_same_whatever_its_length(
        self, client, admin, make_book, password_hash
    ):
        """The eager loads were copied from `list_loans`; this is the test that
        makes them mean something.

        `overdue_for_viewer` deliberately carries no eager loading, because its
        other caller wants a count and no ORM objects. So every join this route
        needs it adds itself, and a route that adds them by copying is a route
        that can be edited back to an N+1 with nothing failing.

        **Measured twice rather than compared with a written down number.** A
        ceiling is the weaker half of the property: a smaller count is a weaker
        inequality, so a bound can stop guarding without ever failing, and this
        repository has recorded exactly that. What is actually being claimed is
        that the cost is **constant in the number of loans**, which two
        measurements at two lengths decide and one measurement cannot.

        **Every party is a different account, and that is what makes it a
        test.** This built its page with one admin adding, lending and
        borrowing everything, so a deleted `joinedload` resolved out of the
        session's identity map: measured 2026-08-29, all four options could be
        deleted one at a time with the file green, and one of them was a
        wasted statement. `lend_between_strangers` is where the reasoning sits.

        **What it pins**: `.joinedload(Book.added_by)` on the loan's Book, at
        +3 and +10 with it deleted. `Loan.loaned_to` and `Loan.loaned_by` cost
        nothing here whatever the page, because this route returns unreturned
        loans only and `books_to_out` fetches exactly those with both users
        joinedloaded. Nothing pins them and nothing can: see the comment beside
        them in the route.

        The number is exact rather than a ceiling so that a constant statement
        added **or removed** is noticed. It is one higher than `list_loans` and
        the one is named: this route reads `overdue_in_app_enabled` first.

        The viewer is an admin because the borrowers are strangers to each
        other: `sees_every_loan` is what puts them all on one page. Who may
        read which loan is pinned in `tests/test_notifications.py`.
        """
        for index in range(3):
            lend_between_strangers(client, make_book, password_hash, index)
        short_cost, short_total = selects_for(client, admin["headers"], "/api/loans/overdue")

        for index in range(3, 10):
            lend_between_strangers(client, make_book, password_hash, index)
        long_cost, long_total = selects_for(client, admin["headers"], "/api/loans/overdue")

        # The rows really were built, so a cost met by returning nothing cannot
        # pass, and the two runs really do differ in length.
        assert (short_total, long_total) == (3, 10)

        assert short_cost == long_cost, (
            f"{short_cost} selects for 3 loans and {long_cost} for 10: "
            "the cost moves with the page, which is the N+1 this exists to catch"
        )
        # 14 rather than `list_loans`'s 12, and the two are named. This route
        # reads the in app channel's switch before it queries anything, and
        # `sees_every_loan` reads the library mode row. The difference between
        # the two is what this comment is for, and the pair moves together: the
        # base moved to 12 when `books_to_out` gained the identifier load, and
        # the number moved in the commit that moved the code, which is the only
        # way a stated cost stays a measurement.
        assert long_cost == 10, f"{long_cost} selects for 10 overdue loans"


class TestLibraryModeAndWhoReadsWhichLoan:
    """Library mode: a Member chases every loan, and never a private book.

    **The relaxation is on the loan's parties, not on the Book**, and the two
    halves of this class are why. `visible_to` has always admitted every non
    private Book, so the loans list was never the thing refusing anything: it
    is rooted at the Shelf, applies no lender-or-borrower arm, and has always
    answered with every loan over a book the reader may see. The refusal a
    volunteer actually hits is the overdue page, which narrows to the loans
    they lent or borrowed unless `sees_every_loan` says otherwise.

    So the mode changes the overdue page and leaves the loans list alone, and
    both are asserted here rather than one being left to be assumed.
    """

    def lend(self, client, headers, book, to_user_id, *, overdue=True) -> dict:
        due = datetime.now(UTC) + timedelta(days=-3 if overdue else 3)
        res = lend_due_then(
            client,
            {
                "book_id": book["id"],
                "loaned_to_user_id": to_user_id,
                "due_at": due.replace(tzinfo=None).isoformat(),
            },
            headers,
        )
        assert res.status_code == 201, res.text
        return res.json()

    def test_a_member_chases_a_loan_they_are_not_party_to(
        self, client, db, admin, member, other_user, make_book
    ):
        """User story 1, at the endpoint the banner links to."""
        library_mode(db)
        book = make_book(admin["headers"], title="Somebody else's business")
        self.lend(client, admin["headers"], book, other_user["user"]["id"])

        body = client.get("/api/loans/overdue", headers=member["headers"]).json()

        assert [row["book"]["title"] for row in body["items"]] == ["Somebody else's business"]

    def test_with_the_mode_off_that_loan_is_still_refused(
        self, client, db, admin, member, other_user, make_book
    ):
        """The unchanged arm, asserted beside the changed one rather than
        trusted to the class two above: a relaxation that turned out to be
        unconditional would pass every other test in this file."""
        library_mode(db, False)
        book = make_book(admin["headers"], title="Somebody else's business")
        self.lend(client, admin["headers"], book, other_user["user"]["id"])

        body = client.get("/api/loans/overdue", headers=member["headers"]).json()

        assert body["total"] == 0

    def test_a_private_book_somebody_else_added_stays_out(
        self, client, db, admin, member, other_user, make_book
    ):
        """**The test the item exists to pass.** The Shelf is applied before
        the party arm and the mode does not touch it, so the relaxation cannot
        become a disclosure. Checked on both lists, because they are two
        queries and only one of them was widened."""
        library_mode(db)
        book = make_book(other_user["headers"], title="Members only", is_private=True)
        self.lend(client, other_user["headers"], book, admin["user"]["id"])

        overdue = client.get("/api/loans/overdue", headers=member["headers"]).json()
        listed = client.get("/api/loans", headers=member["headers"]).json()

        assert (overdue["total"], listed["total"]) == (0, 0)

    def test_a_member_still_reads_their_own_private_book(self, client, db, member, other_user, make_book):
        """The other direction, and the reason the ticket's literal wording was
        not implemented. "Every Book that is not private" is a **subset** of
        what `visible_to` admits, so narrowing to it would have taken a
        member's own private books out of their own loan list."""
        library_mode(db)
        book = make_book(member["headers"], title="Mine and private", is_private=True)
        self.lend(client, member["headers"], book, other_user["user"]["id"])

        overdue = client.get("/api/loans/overdue", headers=member["headers"]).json()
        listed = client.get("/api/loans", headers=member["headers"]).json()

        assert [row["book"]["title"] for row in overdue["items"]] == ["Mine and private"]
        assert [row["book"]["title"] for row in listed["items"]] == ["Mine and private"]

    def test_the_loans_list_answers_the_same_set_in_either_mode(
        self, client, db, admin, member, other_user, make_book
    ):
        """The finding, pinned. Nothing about `list_loans` moved, and a later
        change that quietly made the mode narrow or widen it would be a screen
        disagreeing with itself rather than a failing test anywhere else."""
        book = make_book(admin["headers"], title="Housemates' business")
        self.lend(client, admin["headers"], book, other_user["user"]["id"])

        library_mode(db, False)
        off = items(client.get("/api/loans", headers=member["headers"]))
        library_mode(db, True)
        on = items(client.get("/api/loans", headers=member["headers"]))

        assert [row["id"] for row in off] == [row["id"] for row in on]
        assert len(on) == 1


class TestHowLongItHasBeenOut:
    """`days_out` and `days_overdue` on the serialised loan.

    Computed on the server, in `lending`, and read here through the API. The
    client is not asked to do date arithmetic, and the digest and the loans
    page cannot come to disagree about the same loan, because there is one
    function and both call it.
    """

    def lend_days_ago(self, db, admin, *, out=0, due=None, returned=None) -> Loan:
        """A loan positioned in time, written through the ORM.

        The API stamps `loaned_at` with the database's own clock and offers no
        way to backdate it, which is correct of the API and useless for
        measuring an elapsed span. So the row is written here.
        """
        moment = datetime.now(UTC).replace(tzinfo=None)
        book = Book(title="Dune", added_by_user_id=admin["user"]["id"])
        db.add(book)
        db.flush()
        loan = Loan(
            book_id=book.id,
            loaned_to_name="Kim",
            loaned_by_user_id=admin["user"]["id"],
            loaned_at=moment - timedelta(days=out),
            due_at=None if due is None else moment - timedelta(days=due),
            returned_at=None if returned is None else moment - timedelta(days=returned),
        )
        db.add(loan)
        db.commit()
        db.refresh(loan)
        return loan

    def only(self, client, headers, **params) -> dict:
        listed = items(client.get("/api/loans", params=params, headers=headers))
        assert len(listed) == 1, listed
        return listed[0]

    def test_an_open_loan_reports_the_days_since_it_left(self, client, db, admin):
        self.lend_days_ago(db, admin, out=9)
        assert self.only(client, admin["headers"])["days_out"] == 9

    def test_a_loan_with_no_deadline_still_reports_it(self, client, db, admin):
        """The common case here, and the reason `days_overdue` alone would not
        have answered the story: most lending has no due date at all."""
        self.lend_days_ago(db, admin, out=40, due=None)
        row = self.only(client, admin["headers"])
        assert (row["days_out"], row["due_at"], row["days_overdue"]) == (40, None, 0)

    def test_a_returned_loan_stops_counting_at_the_return(self, client, db, admin):
        """A closed row that grew a day every day would be a lie about a book
        that is back on the shelf."""
        self.lend_days_ago(db, admin, out=30, returned=27)
        row = self.only(client, admin["headers"], active_only="false")
        assert (row["days_out"], row["is_overdue"]) == (3, False)

    def test_an_overdue_loan_reports_how_far_past_its_date_it_is(self, client, db, admin):
        self.lend_days_ago(db, admin, out=40, due=13)
        row = self.only(client, admin["headers"])
        assert (row["is_overdue"], row["days_overdue"], row["days_out"]) == (True, 13, 40)

    def test_it_is_the_number_the_digest_reports_for_the_same_loan(self, client, db, admin):
        """The ticket's rule: one place, not two.

        Asserted against `notifications.build_digest`, which is the existing
        caller, rather than against a second subtraction written here. A copy
        of the arithmetic agrees with a mistake in the arithmetic.
        """
        loan = self.lend_days_ago(db, admin, out=40, due=13)
        moment = datetime.now(UTC).replace(tzinfo=None)

        served = self.only(client, admin["headers"])["days_overdue"]
        digested = notifications.build_digest([loan], moment)["loans"][0]["days_overdue"]

        assert served == digested == lending.days_overdue(loan, moment)

    def test_a_book_payload_carries_a_loan_summary_with_no_clock_facts(self, client, admin, book, member):
        """`serialisation.loan_summary` fills the borrower and nothing dated,
        and it did so before this change: `due_at` and `is_overdue` were
        already absent there. So the two new fields read 0 on a book payload
        for the same reason, and this pins that they are consistently absent
        rather than sometimes wrong.

        Widening that summary is a separate change to a separate screen. What
        would be a defect is one of the four being filled and the others not,
        because a reader would then trust all four.
        """
        client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        )

        active = client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()["active_loan"]

        assert (
            active["due_at"],
            active["is_overdue"],
            active["days_overdue"],
            active["days_out"],
        ) == (None, False, 0, 0)


class TestOneClockPerRequest:
    """`_now` is read once per request, and every row in the response is
    measured against that one instant.

    **Stated in `_now`'s docstring before anything checked it, and false on two
    routes of three.** `list_overdue` read a clock for its query and
    `_to_out_many` read a second for the rows, at a different instant, so a
    mutation back to a per row `lending.is_overdue(loan, _now())` was uncaught.
    Two loans lent in the same second can straddle a midnight between two such
    reads and come back a day apart.

    **Two maps, both asserted total against the router, because one was not
    enough.** The first version derived the route names from `router.routes`
    and then exercised them with seven hand written tests, which delivers "a
    route needs a figure" and not "no route goes unmeasured": measured, a route
    added to the router that reads the clock twice, with its figure added to
    `CLOCK_READS`, left this file green. A figure nothing issues a request for
    is a number in a table.

    So the requests are a map too, and the equality below is three way. That is
    the same defect C1 was raised for, in a guard written to fix C1: a
    docstring claiming the subject is covered while one syntax is.
    """

    #: Calls to `_now` per request, per route handler. Every route that
    #: serialises a loan reads the clock exactly once.
    #:
    #: `notify_overdue` is the one 0 and it is not an exemption: it hands the
    #: whole run to `notifications.run_digest`, which reads its own clock,
    #: because a digest timestamps a delivery rather than a response.
    CLOCK_READS = {
        "list_loans": 1,
        "create_loan": 1,
        "list_overdue": 1,
        "my_overdue": 1,
        "notify_overdue": 0,
        "run_lost": 1,
        "return_loan": 1,
        "edit_due_date": 1,
        "declare_lost": 1,
        "lost_charge": 0,
        "claim_returned": 1,
        "withdraw_claim": 1,
        "desk_book_drop": 1,
        "desk_return": 1,
        "desk_renew": 1,
        "desk_checkout": 1,
        "desk_card": 0,
        "desk_lost": 1,
        "desk_use": 1,
        "record_scan": 1,
        "mint_hold_code": 1,
        "spend_hold_code": 1,
        "held_scan": 1,
        "get_circulation": 1,
        "put_loan_rule": 1,
        "put_retention": 1,
        "get_circulation_statistics": 0,
        "prune_loans": 1,
        "list_loan_requests": 1,
        "approve_loan_request": 1,
        "decline_loan_request": 1,
        "cancel_loan_request": 1,
        "get_category_terms": 0,
        "put_category_terms": 0,
        "delete_category_terms": 0,
        "get_collection_terms": 0,
        "put_collection_terms": 0,
        "delete_collection_terms": 0,
        "get_cell_terms": 0,
        "put_cell_terms": 0,
        "delete_cell_terms": 0,
        "get_member_category": 0,
        "put_member_category": 0,
        "move_off_closed_days": 1,
    }

    #: How to reach each route, so the figure above is measured rather than
    #: declared. A list per route, because one handler can be reached by more
    #: than one request shape and `list_loans` has two that take different
    #: paths through the clock: the plain listing, and `overdue_only`, which is
    #: the one that used to read a second instant for its predicate.
    REQUESTS = {
        "list_loans": [
            lambda ctx: ctx.client.get("/api/loans", headers=ctx.headers),
            lambda ctx: ctx.client.get("/api/loans", params={"overdue_only": True}, headers=ctx.headers),
        ],
        "create_loan": [
            lambda ctx: ctx.client.post(
                "/api/loans",
                json={"book_id": ctx.free_book_id, "loaned_to_user_id": ctx.member_id},
                headers=ctx.headers,
            )
        ],
        "list_overdue": [lambda ctx: ctx.client.get("/api/loans/overdue", headers=ctx.headers)],
        "my_overdue": [lambda ctx: ctx.client.get("/api/loans/overdue/mine", headers=ctx.headers)],
        "notify_overdue": [lambda ctx: ctx.client.post("/api/loans/overdue/notify", headers=ctx.headers)],
        "run_lost": [lambda ctx: ctx.client.post("/api/loans/lost/run", headers=ctx.headers)],
        "return_loan": [lambda ctx: ctx.client.put(f"/api/loans/{ctx.loan_id}/return", headers=ctx.headers)],
        "edit_due_date": [
            lambda ctx: ctx.client.put(
                f"/api/loans/{ctx.loan_id}/due", json={"due_at": "2099-01-01T12:00:00Z"}, headers=ctx.headers
            )
        ],
        "declare_lost": [lambda ctx: ctx.client.post(f"/api/loans/{ctx.loan_id}/lost", headers=ctx.headers)],
        "lost_charge": [
            lambda ctx: ctx.client.get(f"/api/loans/{ctx.loan_id}/replacement", headers=ctx.headers)
        ],
        "claim_returned": [lambda ctx: _claim_request(ctx, "post")],
        "withdraw_claim": [lambda ctx: _claim_request(ctx, "delete")],
        "desk_book_drop": [lambda ctx: ctx.client.get("/api/loans/desk/book-drop", headers=ctx.headers)],
        "desk_return": [
            lambda ctx: ctx.client.post(
                "/api/loans/desk/return", json={"book_id": ctx.loaned_book_id}, headers=ctx.headers
            )
        ],
        "desk_renew": [
            lambda ctx: ctx.client.post(
                "/api/loans/desk/renew", json={"book_id": ctx.loaned_book_id}, headers=ctx.headers
            )
        ],
        "desk_checkout": [
            lambda ctx: ctx.client.post(
                "/api/loans/desk/checkout",
                json={"book_id": ctx.free_book_id, "card_number": ctx.card_number},
                headers=ctx.headers,
            ),
            # A copy still out, returned and lent in one step (ticket 856).
            lambda ctx: ctx.client.post(
                "/api/loans/desk/checkout",
                json={
                    "book_id": ctx.loaned_book_id,
                    "card_number": ctx.card_number,
                    "acknowledge_still_out": True,
                },
                headers=ctx.headers,
            ),
        ],
        "desk_card": [
            lambda ctx: ctx.client.post(
                "/api/loans/desk/card", json={"card_number": ctx.card_number}, headers=ctx.headers
            )
        ],
        "desk_lost": [
            lambda ctx: ctx.client.post(
                "/api/loans/desk/lost", json={"book_id": ctx.loaned_book_id}, headers=ctx.headers
            )
        ],
        "desk_use": [
            lambda ctx: ctx.client.post(
                "/api/loans/desk/use", json={"book_id": ctx.free_book_id}, headers=ctx.headers
            )
        ],
        "record_scan": [
            lambda ctx: ctx.client.post(
                f"/api/loans/desk/patrons/{ctx.patron_id}",
                json={"book_id": ctx.free_book_id},
                headers=ctx.headers,
            )
        ],
        "mint_hold_code": [
            lambda ctx: ctx.client.post(f"/api/loans/desk/patrons/{ctx.patron_id}/hold", headers=ctx.headers)
        ],
        "spend_hold_code": [
            lambda ctx: ctx.client.post(
                "/api/loans/desk/hold", json={"code": _a_hold_code(ctx)}, headers=ctx.headers
            )
        ],
        "held_scan": [
            lambda ctx: ctx.client.post(
                "/api/loans/desk/held",
                json={"hold": _a_hold(ctx), "book_id": ctx.free_book_id},
                headers=ctx.headers,
            )
        ],
        "get_circulation": [lambda ctx: ctx.client.get("/api/loans/circulation", headers=ctx.headers)],
        "put_loan_rule": [
            lambda ctx: ctx.client.put(
                "/api/loans/circulation/rule",
                json=_terms(),
                headers=ctx.headers,
            )
        ],
        "put_retention": [
            lambda ctx: ctx.client.put(
                "/api/loans/circulation/retention", json={"days": None}, headers=ctx.headers
            )
        ],
        "get_circulation_statistics": [
            lambda ctx: ctx.client.get("/api/loans/circulation/statistics", headers=ctx.headers)
        ],
        "prune_loans": [lambda ctx: ctx.client.post("/api/loans/circulation/prune", headers=ctx.headers)],
        "list_loan_requests": [lambda ctx: ctx.client.get("/api/loans/requests", headers=ctx.headers)],
        "approve_loan_request": [
            lambda ctx: ctx.client.post(f"/api/loans/requests/{ctx.request_id}/approve", headers=ctx.headers)
        ],
        "decline_loan_request": [
            lambda ctx: ctx.client.post(f"/api/loans/requests/{ctx.request_id}/decline", headers=ctx.headers)
        ],
        "cancel_loan_request": [
            lambda ctx: ctx.client.post(
                f"/api/loans/requests/{ctx.request_id}/cancel", headers=ctx.member_headers
            )
        ],
        "get_category_terms": [lambda ctx: _category_terms_request(ctx, "get")],
        "put_category_terms": [lambda ctx: _category_terms_request(ctx, "put", json=_terms())],
        "delete_category_terms": [lambda ctx: _category_terms_request(ctx, "delete")],
        "get_collection_terms": [lambda ctx: _shelf_terms_request(ctx, "get")],
        "put_collection_terms": [lambda ctx: _shelf_terms_request(ctx, "put", json=SHELF_TERMS)],
        "delete_collection_terms": [lambda ctx: _shelf_terms_request(ctx, "delete")],
        "get_cell_terms": [lambda ctx: _shelf_terms_request(ctx, "get", cell=True)],
        "put_cell_terms": [lambda ctx: _shelf_terms_request(ctx, "put", cell=True, json=SHELF_TERMS)],
        "delete_cell_terms": [lambda ctx: _shelf_terms_request(ctx, "delete", cell=True)],
        "get_member_category": [lambda ctx: _member_category_request(ctx, "get")],
        "put_member_category": [lambda ctx: _member_category_request(ctx, "put", json={"category_id": None})],
        "move_off_closed_days": [lambda ctx: _closed_days_request(ctx)],
    }

    @pytest.fixture
    def clock(self, monkeypatch) -> list:
        """Every instant `_now` handed out, in order."""
        instants: list = []
        real = loans_module._now

        def counted():
            value = real()
            instants.append(value)
            return value

        monkeypatch.setattr(loans_module, "_now", counted)
        return instants

    @pytest.fixture
    def ctx(self, client, admin, member, make_book, book, loan, db):
        """Everything the request map needs to name a real row.

        `free_book_id` is a second book, because the one `loan` is on already
        has an open loan and a book is out with one person at a time: pointing
        `create_loan` at it answers 409 and reads no clock at all.
        """
        patron = _a_patron(client, admin)
        return SimpleNamespace(
            client=client,
            headers=admin["headers"],
            loan_id=loan["id"],
            member_id=member["user"]["id"],
            free_book_id=make_book(admin["headers"], title="Not yet lent")["id"],
            loaned_book_id=book["id"],
            card_number=patron["card_number"],
            patron_id=patron["id"],
            member_headers=member["headers"],
            request_id=_ask_to_lend(
                client,
                member,
                _on_an_approval_shelf(client, admin, make_book(admin["headers"], title="Asked")),
            )["id"],
            db=db,
        )

    def test_the_maps_cover_every_route_in_the_file(self):
        """Derived from the router in **both** directions, so a route added
        without a figure fails, and a figure with nothing issuing a request for
        it fails too. The second half is the one the first version lacked."""
        declared = {
            route.endpoint.__name__ for route in loans_module.router.routes if hasattr(route, "endpoint")
        }
        assert declared == set(self.CLOCK_READS), (
            "every route in routers/loans.py needs a clock figure: "
            f"missing {sorted(declared - set(self.CLOCK_READS))}, "
            f"stale {sorted(set(self.CLOCK_READS) - declared)}"
        )
        assert declared == set(self.REQUESTS), (
            "every route needs a request that exercises it, or its figure is "
            f"a number nothing measured: missing {sorted(declared - set(self.REQUESTS))}, "
            f"stale {sorted(set(self.REQUESTS) - declared)}"
        )

    @pytest.mark.parametrize(
        ("route", "shape"),
        [(route, shape) for route, calls in REQUESTS.items() for shape in range(len(calls))],
    )
    def test_a_request_reads_the_clock_its_figure_says(self, ctx, clock, route, shape):
        """One case per request shape, generated from the map rather than
        written out, so adding a shape adds a case."""
        response = self.REQUESTS[route][shape](ctx)

        assert response.status_code < 400, response.text
        assert len(clock) == self.CLOCK_READS[route], (
            f"{route} shape {shape} read the clock {len(clock)} times, "
            f"expected {self.CLOCK_READS[route]}: {clock}"
        )


def _claim_request(ctx, method: str):
    """A claim route, which answers only in library mode; a withdrawal needs a
    claim, written to the row so no second request reads the clock."""
    library_mode(ctx.db)
    if method == "delete":
        row = ctx.db.get(Loan, ctx.loan_id)
        row.claimed_returned_at = datetime(2026, 1, 1)
        row.claimed_by_user_id = row.loaned_by_user_id
    ctx.db.commit()
    return ctx.client.request(method.upper(), f"/api/loans/{ctx.loan_id}/claim", headers=ctx.headers)


def _a_hold_code(ctx) -> str:
    """A desk hold code for the context's patron, made without a request, so no request reads the clock."""
    code, _ = desk_holds.mint(ctx.db, ctx.patron_id, datetime.now(UTC).replace(tzinfo=None))
    ctx.db.commit()
    return code


def _a_hold(ctx) -> str:
    """A hold on the context's patron, spent without a request, for `_a_hold_code`'s reason."""
    spent = desk_holds.spend(ctx.db, _a_hold_code(ctx), datetime.now(UTC).replace(tzinfo=None))
    ctx.db.commit()
    assert spent is not None
    return spent[0]


def _closed_days_request(ctx):
    """The closed days route, which answers only in library mode."""
    library_mode(ctx.db)
    ctx.db.commit()
    return ctx.client.post(CLOSED_DAYS, json={"days": ["2026-12-08"]}, headers=ctx.headers)


def _category_terms_request(ctx, method: str, **kwargs):
    """A category terms route, which answers only in library mode and needs a category."""
    library_mode(ctx.db)
    category = PatronCategory(name="Staff", created_at=FEE_NOW)
    ctx.db.add(category)
    ctx.db.commit()
    return getattr(ctx.client, method)(f"{TERMS}/{category.id}", headers=ctx.headers, **kwargs)


def _shelf_terms_request(ctx, method: str, *, cell: bool = False, **kwargs):
    """A collection or a cell terms route, which answers only in library mode and needs a collection."""
    library_mode(ctx.db)
    shelf = ctx.client.post("/api/collections", json={"name": "DVDs"}, headers=ctx.headers).json()
    path = f"{SHELVES}/{shelf['id']}"
    if cell:
        category = PatronCategory(name="Staff", created_at=FEE_NOW)
        ctx.db.add(category)
        ctx.db.commit()
        path = f"{TERMS}/{category.id}/collections/{shelf['id']}"
    return getattr(ctx.client, method)(path, headers=ctx.headers, **kwargs)


def _member_category_request(ctx, method: str, **kwargs):
    """The members' category route, which answers only in library mode."""
    library_mode(ctx.db)
    return getattr(ctx.client, method)(MEMBERS, headers=ctx.headers, **kwargs)


class TestEveryClockInThisFileGoesThroughNow:
    """`_now` is the only place this module reads the wall clock.

    **The rule exists because one site wrote the wrong kind of value and
    nothing could have caught it.** `return_loan` set `returned_at` to an
    **aware** `datetime.now(UTC)` while the column and every comparison in this
    file are naive UTC. It reached the disk correctly only because SQLAlchemy's
    SQLite formatter drops the offset, and read back correctly only because
    `expire_on_commit` refetched the row before anything touched the attribute:
    right by ordering, not by construction. Reverting that line leaves the
    whole suite green, measured, so the fix needed a guard of its own rather
    than a test of its effect.

    **The first version caught one shape of five and said it caught the file.**
    It walked only `FunctionDef` and `AsyncFunctionDef` and matched only `now`,
    so a module level `_BOOT = datetime.now(UTC)` was invisible to it and
    `datetime.utcnow()` and `datetime.today()` both passed. Two of those three
    matter more than the others: a module level clock is read once per process
    and would freeze every comparison in the file at import time, and
    `datetime.today()` is naive **local** time, which is the wrong frame class
    this guard exists over arriving from the other side, and which mypy accepts
    because its type is right. Ruff's selected rules here do not include `DTZ`,
    so nothing else covers either.

    **`time.time()` is out of reach and is named rather than chased.** It
    returns a float, so mypy refuses it anywhere a `datetime` is wanted, which
    is every use this file has for a clock. A guard arm for it would be an arm
    against a shape the type checker already refuses.

    `ast` rather than a text search, so a docstring naming `datetime.now`
    cannot move the answer.
    """

    #: The three spellings that produce a `datetime` from the wall clock.
    #: `today` is here because it is naive **local** time: right type, wrong
    #: frame, and invisible to mypy.
    CLOCK_CALLS = {"now", "utcnow", "today"}

    #: Where a call sits when it is not inside a function at all.
    MODULE_LEVEL = "<module level>"

    def _readers(self, tree: ast.Module) -> set[str]:
        """Which functions read the wall clock, module level included.

        Recursive rather than `ast.walk`, because the answer is *which*
        function a call sits in and `walk` throws the nesting away. The first
        version worked around that by walking each function separately, which
        is what made every call outside one invisible.
        """
        found: set[str] = set()

        def visit(node: ast.AST, owner: str) -> None:
            for child in ast.iter_child_nodes(node):
                if (
                    isinstance(child, ast.Call)
                    and isinstance(child.func, ast.Attribute)
                    and child.func.attr in self.CLOCK_CALLS
                ):
                    found.add(owner)
                inner = child.name if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef) else owner
                visit(child, inner)

        visit(tree, self.MODULE_LEVEL)
        return found

    def test_no_handler_reads_the_wall_clock_directly(self):
        tree = ast.parse((BACKEND / "routers" / "loans.py").read_text())
        readers = self._readers(tree)

        assert readers == {"_now"}, (
            "routers/loans.py reads the wall clock outside `_now`, in "
            f"{sorted(readers - {'_now'})}. One site wrote an aware datetime "
            "into a naive column that way, and the suite stayed green."
        )


class TestTheSingleLoanHelperIsScoped:
    """`_loan_with_relations` applies the privacy rule itself.

    **The two routes that call it cannot reach a loan it would refuse**, which
    is why this drives the helper directly rather than a route. `create_loan`
    resolves the book through the Shelf and then creates the row, and
    `return_loan` reads the loan through `Loans.seen_by` before it gets here,
    so a route level arm can only assert what the callers already decided and
    would stay green with the scope taken off.

    **That is also what made the defect invisible.** The helper was
    `db.query(Loan)` keyed on an id, safe by its callers, and no pass in
    `tests/test_shelf.py` can see it: `loans` carries a user, so the fourth
    pass does not walk it, and the other three ask about `Book`. The register
    those passes stand in front of is prose, and prose reds on nothing.

    A third caller is the case this exists for, and it is the one nobody
    writes a test for when they add it.
    """

    def _private_loan(self, client, make_book, owner, borrower) -> dict:
        """A loan over a book only `owner` can see."""
        book = make_book(owner["headers"], title="A diary")
        assert (
            client.patch(
                f"/api/books/{book['id']}/privacy",
                json={"is_private": True},
                headers=owner["headers"],
            ).status_code
            == 200
        )
        res = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": borrower["user"]["id"]},
            headers=owner["headers"],
        )
        assert res.status_code == 201, res.text
        return res.json()

    def test_it_refuses_a_loan_over_a_book_the_viewer_cannot_see(
        self, client, db, admin, member, other_user, make_book
    ):
        loan = self._private_loan(client, make_book, member, other_user)

        with pytest.raises(HTTPException) as refusal:
            loans_module._loan_with_relations(
                loan["id"], db, db.get(User, admin["user"]["id"]), datetime.now(UTC).replace(tzinfo=None)
            )

        assert refusal.value.status_code == 404

    def test_it_answers_for_a_viewer_who_can_see_the_book(self, client, db, member, other_user, make_book):
        """The other direction, so the arm above cannot be met by refusing
        everybody."""
        loan = self._private_loan(client, make_book, member, other_user)

        out = loans_module._loan_with_relations(
            loan["id"], db, db.get(User, member["user"]["id"]), datetime.now(UTC).replace(tzinfo=None)
        )

        assert out.id == loan["id"]
        assert out.book is not None
        assert out.book.title == "A diary"

    def test_an_absent_loan_id_is_the_same_404(self, client, db, admin):
        """A loan the viewer may not see and a loan that never existed answer
        alike, which is `Loans.with_id`'s rule and is what keeps the refusal
        from confirming the id."""
        with pytest.raises(HTTPException) as refusal:
            loans_module._loan_with_relations(
                999999, db, db.get(User, admin["user"]["id"]), datetime.now(UTC).replace(tzinfo=None)
            )

        assert refusal.value.status_code == 404

    def test_it_loads_through_the_one_plan(self, client, db, member, other_user, make_book):
        """The scope and the load plan are one call, so a refactor that keeps
        the viewer and drops `rendered()` is caught here rather than by a page
        cost test that does not run this route.

        **Five, and it is exact rather than a ceiling**, for the reason the two
        page costs in this file are: a smaller count is a weaker inequality, so
        a bound stops guarding without ever failing. Measured on builder,
        2026-10-15: the loan with its book, uploader and both people joined,
        and one `selectinload` each for the book's tags, classifications,
        identifiers and online links. What a dropped `rendered()` costs on this route is
        deliberately not stated: it is a lazy load per relation `LoanOut`
        reaches and nobody has measured it here, so the arm is the equality
        rather than a comparison with a figure somebody reasoned to.
        """
        loan = self._private_loan(client, make_book, member, other_user)
        db.expire_all()
        now = datetime.now(UTC).replace(tzinfo=None)
        viewer = db.get(User, member["user"]["id"])

        engine = db.get_bind()
        seen: list[str] = []

        def record(conn, cursor, statement, *rest):
            seen.append(statement)

        event.listen(engine, "before_cursor_execute", record)
        try:
            loans_module._loan_with_relations(loan["id"], db, viewer, now)
        finally:
            event.remove(engine, "before_cursor_execute", record)

        assert seen, "nothing was counted, so this arm measured nothing"
        assert len(seen) == 5, (
            f"{len(seen)} statements for one loan: the single loan helper is "
            "lazy loading what `lending.RENDERED` is for"
        )


class TestADigitalCopyIsNotLent:
    """An ebook, or an audiobook carrying a digital reference, is requested instead."""

    def lend(self, client, admin, member, book):
        return client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        )

    def test_a_new_loan_on_an_ebook_is_refused_with_a_code(self, client, admin, member, make_book):
        res = self.lend(client, admin, member, make_book(admin["headers"], format="ebook"))
        assert res.status_code == 409
        assert res.json()["detail"]["code"] == "digital_copy"

    def test_an_audiobook_with_a_file_is_refused(self, client, admin, member, make_book):
        book = make_book(admin["headers"], format="audiobook")
        client.post(
            f"/api/books/{book['id']}/digital-references",
            json={"root_label": "/audio", "relative_path": "a/b.m4b"},
            headers=admin["headers"],
        )
        assert self.lend(client, admin, member, book).status_code == 409

    def test_an_audiobook_with_no_file_is_a_disc_and_lends(self, client, admin, member, make_book):
        """The CSV import folds "audio cd" onto audiobook."""
        book = make_book(admin["headers"], format="audiobook")
        assert self.lend(client, admin, member, book).status_code == 201

    def test_an_open_loan_from_before_the_rule_still_closes(self, client, admin, member, make_book):
        book = make_book(admin["headers"], format="paperback")
        loan = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        ).json()
        client.patch(f"/api/books/{book['id']}", json={"format": "ebook"}, headers=admin["headers"])
        res = client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])
        assert res.status_code == 200


DESK = "/api/loans/desk"
SCANNED_ISBN = "9780306406157"


def _lend_to_a_name(client, admin, book_id: int, name: str = "Kim") -> None:
    res = client.post(
        "/api/loans", json={"book_id": book_id, "loaned_to_name": name}, headers=admin["headers"]
    )
    assert res.status_code == 201, res.text


def _labelled(db, book_id: int) -> str:
    """Give the Book its accession number, as the label printer's assignment does, and return it."""
    code = accession.mint(book_id)
    db.get(Book, book_id).accession = code
    db.commit()
    return code


def _reshelving_for(db) -> None:
    """A library reading a copy as being reshelved for an hour after its return."""
    library_mode(db)
    settings_store.set_value(db, SettingKey.RESHELVING_HOURS, "1")
    db.commit()


def _a_copy_of(isbn: str, book_id: int, db) -> int:
    """Give the Book this ISBN, which another Book's instance may hold too."""
    copy = db.get(Book, book_id)
    copy.isbn = isbn
    db.commit()
    return book_id


class TestTheDeskReturns:
    def test_a_scan_of_an_accession_number_closes_the_open_loan(self, client, admin, book, db):
        _lend_to_a_name(client, admin, book["id"])
        code = _labelled(db, book["id"])
        res = client.post(f"{DESK}/return", json={"scanned": f"{code}\n"}, headers=admin["headers"])
        assert res.status_code == 200, res.text
        assert res.json()["outcome"] == "done"
        assert res.json()["copies"][0]["is_out"] is False
        assert _uses(db) == 0

    def test_a_copy_returned_where_the_library_sets_a_reshelving_time_is_answered_being_reshelved(
        self, client, admin, book, db
    ):
        _reshelving_for(db)
        _lend_to_a_name(client, admin, book["id"])
        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        copy = res.json()["copies"][0]
        assert (copy["is_out"], copy["is_reshelving"]) == (False, True)

    def test_a_copy_withdrawn_since_its_return_is_not_being_reshelved(self, client, admin, book, db):
        """A copy taken out of stock is on no cart, whatever its last loan."""
        _reshelving_for(db)
        _lend_to_a_name(client, admin, book["id"])
        client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        code = _labelled(db, book["id"])
        db.get(Book, book["id"]).ownership = OwnershipStatus.WITHDRAWN
        db.commit()
        res = client.get("/api/books/scanned", params={"code": code}, headers=admin["headers"])
        assert [(c["book_id"], c["is_reshelving"]) for c in res.json()] == [(book["id"], False)]

    def test_a_scan_of_an_isbn_naming_one_copy_closes_its_loan(self, client, admin, make_book):
        book = make_book(admin["headers"], isbn=SCANNED_ISBN)
        _lend_to_a_name(client, admin, book["id"])
        res = client.post(f"{DESK}/return", json={"scanned": SCANNED_ISBN}, headers=admin["headers"])
        assert res.json()["outcome"] == "done"

    def test_a_scan_matching_several_copies_returns_them_and_closes_none(self, client, admin, make_book, db):
        ids = [_a_copy_of(SCANNED_ISBN, make_book(admin["headers"])["id"], db) for _ in range(2)]
        for book_id in ids:
            _lend_to_a_name(client, admin, book_id)
        res = client.post(f"{DESK}/return", json={"scanned": SCANNED_ISBN}, headers=admin["headers"])
        assert res.json()["outcome"] == "choose"
        assert [(copy["book_id"], copy["is_out"]) for copy in res.json()["copies"]] == [
            (i, True) for i in ids
        ]

    def test_a_scan_matching_several_copies_returns_the_one_that_is_out(self, client, admin, make_book, db):
        ids = [_a_copy_of(SCANNED_ISBN, make_book(admin["headers"])["id"], db) for _ in range(2)]
        _lend_to_a_name(client, admin, ids[1])
        res = client.post(f"{DESK}/return", json={"scanned": SCANNED_ISBN}, headers=admin["headers"])
        assert res.json()["outcome"] == "done"
        assert [(copy["book_id"], copy["is_out"]) for copy in res.json()["copies"]] == [(ids[1], False)]

    def test_returns_work_with_no_patron_in_the_database(self, client, member, book, admin, db):
        _lend_to_a_name(client, admin, book["id"])
        assert db.query(Patron).count() == 0
        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=member["headers"])
        assert res.json()["outcome"] == "done"

    def test_the_counter_response_names_no_previous_borrower(self, client, admin, book):
        _lend_to_a_name(client, admin, book["id"], name="Zebedee Quillfeather")
        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert res.status_code == 200
        assert "Zebedee" not in res.text
        assert "loaned_to" not in res.text

    def test_a_copy_on_the_shelf_is_counted_as_a_use_and_answered_used(self, client, admin, book, db):
        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert res.status_code == 200, res.text
        answer = res.json()
        assert (answer["outcome"], [copy["book_id"] for copy in answer["copies"]]) == ("used", [book["id"]])
        assert (_uses(db), db.query(Loan).count()) == (1, 0)

    def test_a_scan_naming_two_copies_on_the_shelf_records_no_use_and_asks_which(
        self, client, admin, make_book, db
    ):
        for _ in range(2):
            _a_copy_of(SCANNED_ISBN, make_book(admin["headers"])["id"], db)
        res = client.post(f"{DESK}/return", json={"scanned": SCANNED_ISBN}, headers=admin["headers"])
        assert (res.json()["outcome"], len(res.json()["copies"])) == ("choose", 2)
        assert _uses(db) == 0

    def test_a_station_records_a_use_of_a_public_copy_on_the_shelf(self, client, admin, book, db):
        library_mode(db)
        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=_station_for(client, admin))
        assert res.json()["outcome"] == "used", res.text
        assert _uses(db) == 1

    def test_a_digital_copy_that_is_not_out_is_still_409_not_out(self, client, admin, make_book, db):
        ebook = make_book(admin["headers"], format="ebook")
        res = client.post(f"{DESK}/return", json={"book_id": ebook["id"]}, headers=admin["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.NOT_OUT)
        assert _uses(db) == 0

    def test_a_return_scanned_again_is_409_not_out_and_counts_no_use(self, client, admin, book, db):
        _lend_to_a_name(client, admin, book["id"])
        first = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert first.json()["outcome"] == "done"
        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.NOT_OUT)
        assert _uses(db) == 0

    def test_a_copy_back_longer_ago_than_the_rescan_window_is_counted_as_a_use(
        self, client, admin, book, db, monkeypatch
    ):
        _lend_to_a_name(client, admin, book["id"])
        client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        later = loans_module._now() + loans_module._RESCAN_WINDOW + timedelta(minutes=1)
        monkeypatch.setattr(loans_module, "_now", lambda: later)
        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert res.json()["outcome"] == "used", res.text
        assert _uses(db) == 1

    def test_a_copy_back_just_inside_the_rescan_window_is_still_409_not_out(
        self, client, admin, book, db, monkeypatch
    ):
        _lend_to_a_name(client, admin, book["id"])
        client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        later = loans_module._now() + loans_module._RESCAN_WINDOW - timedelta(minutes=1)
        monkeypatch.setattr(loans_module, "_now", lambda: later)
        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.NOT_OUT)
        assert _uses(db) == 0

    def test_a_copy_returned_on_the_loans_page_and_scanned_at_the_desk_is_409_not_out(
        self, client, admin, book, db
    ):
        loan = client.post(
            "/api/loans", json={"book_id": book["id"], "loaned_to_name": "Kim"}, headers=admin["headers"]
        ).json()
        client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])
        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.NOT_OUT)
        assert _uses(db) == 0

    def test_a_copy_put_aside_for_a_patron_is_409_not_out_and_stays_put_aside(self, client, admin, book, db):
        pickup = a_pickup(db, book["id"], PickupState.READY)
        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.NOT_OUT)
        db.expire_all()
        assert (_uses(db), db.get(Pickup, pickup.id).state) == (0, PickupState.READY)

    def test_an_unreadable_code_is_a_400(self, client, admin):
        res = client.post(f"{DESK}/return", json={"scanned": "not a code"}, headers=admin["headers"])
        assert res.status_code == 400

    def test_a_copy_private_to_another_member_is_a_404(self, client, admin, member, make_book):
        private = make_book(admin["headers"], is_private=True)
        res = client.post(f"{DESK}/return", json={"book_id": private["id"]}, headers=member["headers"])
        assert (res.status_code, res.json()["detail"]) == (404, "Book not found")


class TestTheDeskChecksOut:
    def test_a_copy_being_reshelved_lends(self, client, admin, book, db):
        """A label, never a lock: Koha's cart and Evergreen's Reshelving lend from the cart."""
        _reshelving_for(db)
        _lend_to_a_name(client, admin, book["id"])
        back = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert back.json()["copies"][0]["is_reshelving"] is True
        patron = _a_patron(client, admin)
        res = client.post(
            f"{DESK}/checkout",
            json={"book_id": book["id"], "card_number": patron["card_number"]},
            headers=admin["headers"],
        )
        assert res.status_code == 200, res.text
        lent = db.query(Loan).filter(Loan.book_id == book["id"], Loan.returned_at.is_(None)).one()
        assert lent.loaned_to_patron_id == patron["id"]

    def test_a_checkout_lends_to_the_card_holder_due_by_the_rule(self, client, admin, book, db):
        patron = _a_patron(client, admin)
        res = client.post(
            f"{DESK}/checkout",
            json={"book_id": book["id"], "card_number": f"{patron['card_number']}\n"},
            headers=admin["headers"],
        )
        assert res.status_code == 200, res.text
        loan = db.query(Loan).filter(Loan.book_id == book["id"]).one()
        assert loan.loaned_to_patron_id == patron["id"]
        assert abs(loan.due_at - loan.loaned_at - timedelta(days=28)) < timedelta(minutes=1)
        assert "Pat Lee" not in res.text

    def test_a_member_may_not_check_out_in_a_household(self, client, member, book):
        res = client.post(
            f"{DESK}/checkout", json={"book_id": book["id"], "card_number": "C1"}, headers=member["headers"]
        )
        assert res.status_code == 403

    def test_an_unknown_card_is_a_404(self, client, admin, book):
        res = client.post(
            f"{DESK}/checkout",
            json={"book_id": book["id"], "card_number": "NOBODY"},
            headers=admin["headers"],
        )
        assert (res.status_code, res.json()["detail"]) == (404, "Patron not found")

    def test_a_card_typed_in_lower_case_lends_to_its_holder(self, client, admin, book, db):
        """A card is stored upper cased, so the desk asks for it upper cased too."""
        patron = _a_patron(client, admin, card_number="AB-12")
        res = client.post(
            f"{DESK}/checkout", json={"book_id": book["id"], "card_number": "ab-12"}, headers=admin["headers"]
        )
        assert res.status_code == 200, res.text
        assert db.query(Loan).filter(Loan.book_id == book["id"]).one().loaned_to_patron_id == patron["id"]

    def test_a_replaced_card_is_a_409_and_its_replacement_lends(self, client, admin, book, db):
        patron = _a_patron(client, admin)
        renewed = client.post(f"/api/patrons/{patron['id']}/card", headers=admin["headers"]).json()

        old = client.post(
            f"{DESK}/checkout", json={"book_id": book["id"], "card_number": "C1"}, headers=admin["headers"]
        )
        new = client.post(
            f"{DESK}/checkout",
            json={"book_id": book["id"], "card_number": renewed["card_number"]},
            headers=admin["headers"],
        )

        assert (old.status_code, old.json()["detail"]["code"]) == (409, "card_withdrawn")
        assert new.status_code == 200, new.text
        assert db.query(Loan).filter(Loan.book_id == book["id"]).one().loaned_to_patron_id == patron["id"]

    def test_a_scan_matching_several_copies_lends_the_one_on_the_shelf(self, client, admin, make_book, db):
        patron = _a_patron(client, admin)
        ids = [_a_copy_of(SCANNED_ISBN, make_book(admin["headers"])["id"], db) for _ in range(2)]
        _lend_to_a_name(client, admin, ids[0])
        res = client.post(
            f"{DESK}/checkout",
            json={"scanned": SCANNED_ISBN, "card_number": patron["card_number"]},
            headers=admin["headers"],
        )
        assert res.json()["outcome"] == "done", res.text
        assert db.query(Loan).filter(Loan.loaned_to_patron_id == patron["id"]).one().book_id == ids[1]

    def test_a_wishlist_book_picked_by_id_is_not_on_the_desk_shelf(self, client, admin, make_book):
        patron = _a_patron(client, admin)
        wanted = make_book(admin["headers"], ownership=OwnershipStatus.NOT_OWNED)
        res = client.post(
            f"{DESK}/checkout",
            json={"book_id": wanted["id"], "card_number": patron["card_number"]},
            headers=admin["headers"],
        )
        assert (res.status_code, res.json()["detail"]) == (404, "Book not found")

    def test_a_withdrawn_copy_scanned_by_its_label_is_not_on_the_desk(self, client, admin, make_book, db):
        patron = _a_patron(client, admin)
        book = make_book(admin["headers"])
        code = _labelled(db, book["id"])
        db.get(Book, book["id"]).ownership = OwnershipStatus.WITHDRAWN
        db.commit()
        res = client.post(
            f"{DESK}/checkout",
            json={"scanned": code, "card_number": patron["card_number"]},
            headers=admin["headers"],
        )
        assert (res.status_code, res.json()["detail"]) == (404, "Book not found")

    def test_a_patron_at_the_rule_limit_is_refused(self, client, admin, make_book):
        patron = _a_patron(client, admin)
        rule = _terms(max_concurrent_loans=1)
        assert (
            client.put("/api/loans/circulation/rule", json=rule, headers=admin["headers"]).status_code == 200
        )
        for expected in (200, 409):
            res = client.post(
                f"{DESK}/checkout",
                json={"book_id": make_book(admin["headers"])["id"], "card_number": patron["card_number"]},
                headers=admin["headers"],
            )
            assert res.status_code == expected
        assert res.json()["detail"]["code"] == loans_module.LOAN_LIMIT


class TestAWithdrawnCopyIsNotLent:
    def test_the_book_page_refuses_it_with_a_code(self, client, admin, make_book, db):
        book = make_book(admin["headers"])
        db.get(Book, book["id"]).ownership = OwnershipStatus.WITHDRAWN
        db.commit()
        res = client.post(
            "/api/loans", json={"book_id": book["id"], "loaned_to_name": "Kim"}, headers=admin["headers"]
        )
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.WITHDRAWN)
        assert db.query(Loan).filter(Loan.book_id == book["id"]).count() == 0


class TestALicensedEbookIsNotLent:
    """Ticket 896, owner Q209: a vendor's licensed ebook is read at its link,
    so the book page refuses its loan by code and the desk finds no copy."""

    def test_the_book_page_refuses_it_with_a_code(self, client, admin, make_book, db):
        book = make_book(admin["headers"])
        licensed(db, book["id"])
        res = client.post(
            "/api/loans", json={"book_id": book["id"], "loaned_to_name": "Kim"}, headers=admin["headers"]
        )
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.LICENSED)
        assert db.query(Loan).filter(Loan.book_id == book["id"]).count() == 0

    def test_the_desk_checkout_finds_no_copy(self, client, admin, make_book, db):
        patron = _a_patron(client, admin)
        book = make_book(admin["headers"])
        licensed(db, book["id"])
        res = client.post(
            f"{DESK}/checkout",
            json={"book_id": book["id"], "card_number": patron["card_number"]},
            headers=admin["headers"],
        )
        assert (res.status_code, res.json()["detail"]) == (404, "Book not found")

    def test_a_scan_on_a_patrons_record_finds_no_copy(self, client, admin, make_book, db):
        library_mode(db)
        db.commit()
        patron = _register_patron(client, admin, card_number=accession.card_code(1))
        book = make_book(admin["headers"])
        licensed(db, book["id"])
        res = _record_scan(client, admin["headers"], patron["id"], book_id=book["id"])
        assert (res.status_code, res.json()["detail"]) == (404, "Book not found")


def _station_for(client, account) -> dict[str, str]:
    """A joined station's headers, enrolled for `account` by that account, an admin."""
    https = {"X-Forwarded-Proto": "https"}
    shown = client.post(
        "/api/stations",
        json={"user_id": account["user"]["id"], "label": "Counter"},
        headers=account["headers"] | https,
    )
    assert shown.status_code == 201, shown.text
    redeemed = client.post("/api/stations/redeem", json={"secret": shown.json()["secret"]}, headers=https)
    assert redeemed.status_code == 200, redeemed.text
    return {"Authorization": f"Bearer {redeemed.json()['access_token']}"}


class TestAStationAndAPrivateCopy:
    """Owner, Q10 of ticket 26: the desk refuses a station a private copy, as
    adding a copy does, by reading it as absent; the member's own session still
    lends it. A station takes its return, which would otherwise strand a lent
    book."""

    #: What the desk answers a station for an id or a label it cannot see.
    ABSENT = (404, {"detail": "Book not found"})

    @pytest.fixture
    def private(self, admin, make_book, db) -> dict:
        book = make_book(admin["headers"], is_private=True)
        book["accession"] = _labelled(db, book["id"])
        return book

    def _checkout(self, client, headers, patron, **named):
        body = {**named, "card_number": patron["card_number"]}
        return client.post(f"{DESK}/checkout", json=body, headers=headers)

    @pytest.mark.parametrize("by", ["id", "label"])
    def test_a_station_does_not_check_it_out(self, client, admin, private, db, by):
        patron = _a_patron(client, admin)
        named = {"book_id": private["id"]} if by == "id" else {"scanned": private["accession"]}
        res = self._checkout(client, _station_for(client, admin), patron, **named)
        assert (res.status_code, res.json()) == self.ABSENT
        assert db.query(Loan).filter(Loan.book_id == private["id"]).count() == 0

    def test_a_station_lends_the_public_copy_beside_it(self, client, admin, make_book, private, db):
        """Narrowed in the query, so a title held privately and publicly lends the public one."""
        patron = _a_patron(client, admin)
        public = make_book(admin["headers"])
        db.get(Book, public["id"]).instance = db.get(Book, private["id"]).instance
        db.commit()
        _a_copy_of(SCANNED_ISBN, public["id"], db)
        res = self._checkout(client, _station_for(client, admin), patron, scanned=SCANNED_ISBN)
        assert res.json()["outcome"] == "done", res.text
        assert db.query(Loan).filter(Loan.loaned_to_patron_id == patron["id"]).one().book_id == public["id"]

    def test_the_members_own_session_checks_it_out(self, client, admin, private):
        patron = _a_patron(client, admin)
        res = self._checkout(client, admin["headers"], patron, book_id=private["id"])
        assert res.json()["outcome"] == "done", res.text

    def test_a_station_does_not_renew_it(self, client, admin, private, db):
        _lend_to_a_name(client, admin, private["id"])
        station = _station_for(client, admin)
        res = client.post(f"{DESK}/renew", json={"book_id": private["id"]}, headers=station)
        assert (res.status_code, res.json()) == self.ABSENT
        assert db.query(Loan).filter(Loan.book_id == private["id"]).one().renewals == 0

    def test_a_station_takes_its_return(self, client, admin, private, db):
        _lend_to_a_name(client, admin, private["id"])
        res = client.post(
            f"{DESK}/return", json={"scanned": private["accession"]}, headers=_station_for(client, admin)
        )
        assert res.json()["outcome"] == "done", res.text
        assert db.query(Loan).filter(Loan.book_id == private["id"]).one().returned_at is not None

    @pytest.mark.parametrize("by", ["id", "label"])
    def test_a_station_answers_404_for_one_on_the_shelf(self, client, admin, private, by):
        """Rather than 409 `not_out`, which would let any id or code be probed for a private copy."""
        named = {"book_id": private["id"]} if by == "id" else {"scanned": private["accession"]}
        res = client.post(f"{DESK}/return", json=named, headers=_station_for(client, admin))
        assert res.status_code == 404, res.text

    def test_a_station_takes_its_return_past_a_public_copy_on_the_shelf(
        self, client, admin, make_book, private, db
    ):
        """Pins behaviour this branch keeps, so it passes without the branch:
        the return reads past the station only when no copy it sees is out, and
        a public copy on the shelf must not strand the private one out."""
        public = make_book(admin["headers"])
        db.get(Book, public["id"]).instance = db.get(Book, private["id"]).instance
        db.commit()
        _a_copy_of(SCANNED_ISBN, public["id"], db)
        _lend_to_a_name(client, admin, private["id"])
        station = _station_for(client, admin)
        res = client.post(f"{DESK}/return", json={"scanned": SCANNED_ISBN}, headers=station)
        assert res.json()["outcome"] == "done", res.text
        assert db.query(Loan).filter(Loan.book_id == private["id"]).one().returned_at is not None

    def test_a_station_returns_a_public_copy_out_beside_it_without_naming_it(
        self, client, admin, make_book, private, db
    ):
        """Rather than a pick between the two, which would name the private copy."""
        public = make_book(admin["headers"])
        db.get(Book, public["id"]).instance = db.get(Book, private["id"]).instance
        db.commit()
        _a_copy_of(SCANNED_ISBN, public["id"], db)
        _lend_to_a_name(client, admin, private["id"])
        _lend_to_a_name(client, admin, public["id"])
        station = _station_for(client, admin)
        res = client.post(f"{DESK}/return", json={"scanned": SCANNED_ISBN}, headers=station)
        assert [copy["book_id"] for copy in res.json()["copies"]] == [public["id"]], res.text
        assert db.query(Loan).filter(Loan.book_id == private["id"]).one().returned_at is None

    def test_a_station_returns_one_of_two_private_copies_out_naming_only_it(
        self, client, admin, make_book, private, db
    ):
        """Rather than a pick naming both. The one whose loan is oldest, here the later copy."""
        second = make_book(admin["headers"], is_private=True)
        db.get(Book, second["id"]).instance = db.get(Book, private["id"]).instance
        db.commit()
        for copy in (private["id"], second["id"]):
            _a_copy_of(SCANNED_ISBN, copy, db)
            _lend_to_a_name(client, admin, copy)
        db.query(Loan).filter(Loan.book_id == second["id"]).one().loaned_at = datetime(2020, 1, 1)
        db.commit()
        station = _station_for(client, admin)
        res = client.post(f"{DESK}/return", json={"scanned": SCANNED_ISBN}, headers=station)
        assert [copy["book_id"] for copy in res.json()["copies"]] == [second["id"]], res.text
        open_loans = db.query(Loan).filter(Loan.returned_at.is_(None)).all()
        assert [loan.book_id for loan in open_loans] == [private["id"]]


class TestTheDeskRenews:
    def test_a_renewal_extends_the_due_date_by_the_period(self, client, admin, loan, book, db):
        res = client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=admin["headers"])
        assert res.status_code == 200, res.text
        assert res.json()["copies"][0]["renewals"] == 1
        assert db.get(Loan, loan["id"]).due_at is not None

    def test_a_member_renews_a_loan_made_to_them(self, client, member, loan, book):
        res = client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=member["headers"])
        assert res.status_code == 200, res.text

    def test_a_member_may_not_renew_a_loan_made_to_somebody_else(self, client, other_user, loan, book, db):
        res = client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=other_user["headers"])
        assert (res.status_code, res.json()) == (403, {"detail": "A member renews only a loan made to them."})
        assert db.get(Loan, loan["id"]).renewals == 0

    def test_a_members_scan_of_two_copies_out_renews_the_one_out_to_them(
        self, client, admin, member, make_book, db
    ):
        ids = [_a_copy_of(SCANNED_ISBN, make_book(admin["headers"])["id"], db) for _ in range(2)]
        _lend_to_a_name(client, admin, ids[0])
        res = client.post(
            "/api/loans",
            json={"book_id": ids[1], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        )
        assert res.status_code == 201, res.text
        res = client.post(f"{DESK}/renew", json={"scanned": SCANNED_ISBN}, headers=member["headers"])
        assert res.json()["outcome"] == "done", res.text
        assert [(copy["book_id"], copy["renewals"]) for copy in res.json()["copies"]] == [(ids[1], 1)]

    def test_a_second_renewal_within_the_repeat_window_is_a_409(self, client, admin, loan, book, db):
        for expected in (200, 409):
            res = client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=admin["headers"])
            assert res.status_code == expected
        assert res.json()["detail"]["code"] == "renewed_just_now"
        assert db.get(Loan, loan["id"]).renewals == 1

    def test_a_renewal_the_rule_does_not_allow_is_a_409(self, client, admin, loan, book):
        rule = _terms(renewals_allowed=0)
        client.put("/api/loans/circulation/rule", json=rule, headers=admin["headers"])
        res = client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=admin["headers"])
        assert res.status_code == 409
        assert res.json()["detail"]["code"] == "renewals_exhausted"


class TestTheRetentionRoute:
    def test_a_period_that_deletes_loans_reports_its_count_until_it_is_sent_back(
        self, client, admin, loan, db
    ):
        client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])
        db.get(Loan, loan["id"]).returned_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=60)
        db.commit()
        url = "/api/loans/circulation/retention"
        first = client.put(url, json={"days": 30}, headers=admin["headers"])
        assert first.status_code == 409
        assert first.json()["detail"] | {"message": ""} == {
            "message": "",
            "code": loans_module.RETENTION_UNCONFIRMED,
            "count": 1,
        }
        assert (
            client.put(url, json={"days": 30, "confirm_count": 1}, headers=admin["headers"]).status_code
            == 200
        )

    @pytest.mark.parametrize("ticker", ["true", "false"])
    def test_the_policy_says_whether_anything_prunes_on_a_schedule(self, client, admin, monkeypatch, ticker):
        monkeypatch.setenv("ENABLE_OVERDUE_TICKER", ticker)
        res = client.get("/api/loans/circulation", headers=admin["headers"])
        assert res.json()["retention"]["scheduled"] is (ticker == "true")

    def test_a_member_may_not_read_the_circulation_policy(self, client, member):
        assert client.get("/api/loans/circulation", headers=member["headers"]).status_code == 403

    def test_the_prune_route_runs_the_patron_access_purge_for_a_cron_deployment(self, client, admin, db):
        two_days_ago = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=2)
        db.add(PatronSignInFailure(key="name:quiet", last_failed_at=two_days_ago))
        db.commit()

        client.post("/api/loans/circulation/prune", headers=admin["headers"])

        db.expire_all()
        assert db.query(PatronSignInFailure).all() == []

    def test_a_patron_lifecycle_that_fails_undoes_none_of_the_prunes(self, client, admin, db, monkeypatch):
        """Ticket 875: the lifecycle runs after the commit, so its failure is its own."""
        two_days_ago = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=2)
        db.add(PatronSignInFailure(key="name:quiet", last_failed_at=two_days_ago))
        db.commit()

        def failed(_db, _at) -> None:
            raise RuntimeError("the lifecycle failed")

        monkeypatch.setattr(lifecycle, "run", failed)
        response = client.post("/api/loans/circulation/prune", headers=admin["headers"])

        db.expire_all()
        assert (response.status_code, db.query(PatronSignInFailure).all()) == (200, [])

    @pytest.mark.parametrize(("age", "kept"), [(13, True), (14, False)])
    def test_the_prune_route_forgets_a_digest_past_its_fortnight_for_a_cron_deployment(
        self, client, admin, db, monkeypatch, age, kept
    ):
        """Q304: a search term typed once is gone in two weeks with the ticker off too."""
        now = datetime(2026, 12, 1, 12)
        monkeypatch.setattr(loans_module, "_now", lambda: now)
        first_day = (now - timedelta(days=age)).date()
        db.add(SearchTerm(digest="d" * 64, term=None, first_day=first_day, last_day=first_day, days=1))
        db.commit()

        client.post("/api/loans/circulation/prune", headers=admin["headers"])

        db.expire_all()
        assert (db.query(SearchTerm).count() == 1) is kept

    @pytest.mark.parametrize(("age", "kept"), [(6, True), (7, False)])
    def test_the_prune_route_deletes_a_print_job_sent_a_week_ago_for_a_cron_deployment(
        self, client, admin, book, db, monkeypatch, age, kept
    ):
        """Q129: a sent print job is gone in a week with the ticker off too."""
        now = datetime(2026, 12, 1, 12)
        monkeypatch.setattr(loans_module, "_now", lambda: now)
        sent_at = now - timedelta(days=age)
        job = printing.enqueue(db, PrintRole.SPINE_LABEL, sent_at, book_ids=[book["id"]])
        db.commit()
        assert printing.printed_by_hand(db, db.get_one(User, admin["user"]["id"]), job.id, sent_at)

        client.post("/api/loans/circulation/prune", headers=admin["headers"])

        db.expire_all()
        assert (db.query(PrintJob).count() == 1) is kept

    @staticmethod
    def _spine_labels_on_a_stock(db, admin, *, holder: bool = False) -> None:
        """Spine labels laid out on a stock of several to a sheet, and an offline holder where `holder`."""
        db.add(PrintRoleLayout(role=PrintRole.SPINE_LABEL.value, stock="Avery L7651"))
        if holder:
            station = Station(
                user_id=admin["user"]["id"],
                label="Desk",
                epoch="e",
                enrolled_at=datetime(2026, 11, 1),
                expires_at=datetime(2027, 2, 1),
            )
            db.add(station)
            db.flush()
            printer = Printer(station_id=station.id, name="Labels", stock="Avery L7651")
            db.add(printer)
            db.flush()
            db.add(RoleHolder(role=PrintRole.SPINE_LABEL.value, printer_id=printer.id))
        db.commit()

    def test_the_prune_route_releases_a_print_batch_that_fell_due_for_a_cron_deployment(
        self, client, admin, book, db, monkeypatch
    ):
        """With the ticker off, a job held for its batch would otherwise never reach a printer."""
        now = datetime(2026, 12, 1, 12)
        monkeypatch.setattr(loans_module, "_now", lambda: now)
        self._spine_labels_on_a_stock(db, admin)
        staff = db.get_one(User, admin["user"]["id"])
        printing.set_timing(db, PrintRole.SPINE_LABEL, PrintTiming(batched=True), staff)
        job = printing.enqueue(db, PrintRole.SPINE_LABEL, now - timedelta(minutes=15), book_ids=[book["id"]])
        db.commit()

        client.post("/api/loans/circulation/prune", headers=admin["headers"])

        db.expire_all()
        assert db.get_one(PrintJob, job.id).state == "due"

    def test_the_prune_route_tells_the_staff_channels_of_a_print_outage_for_a_cron_deployment(
        self, client, admin, book, db, monkeypatch
    ):
        told: list[dict] = []

        async def tell_staff(_db, _subject, _text, *, event, data) -> bool:
            told.append(dict(data))
            return True

        monkeypatch.setattr(notifications, "tell_staff", tell_staff)
        start = datetime(2026, 12, 1, 12)
        self._spine_labels_on_a_stock(db, admin, holder=True)
        printing.enqueue(db, PrintRole.SPINE_LABEL, start, book_ids=[book["id"]])
        db.commit()

        for minutes in (0, 15):
            monkeypatch.setattr(loans_module, "_now", lambda at=start + timedelta(minutes=minutes): at)
            client.post("/api/loans/circulation/prune", headers=admin["headers"])

        assert told == [{"waiting": 1}]

    def test_a_print_pass_the_ticker_raced_does_not_fail_the_prune(self, client, admin, monkeypatch):
        """SQLite answers the later of the two writers SQLITE_BUSY_SNAPSHOT, which
        the busy timeout does not retry; the prune has committed its own work by then."""

        def raced(_db, _at) -> None:
            raise OperationalError("UPDATE print_jobs", {}, Exception("database is locked"))

        monkeypatch.setattr(print_doors, "release_due", raced)
        response = client.post("/api/loans/circulation/prune", headers=admin["headers"])

        assert response.status_code == 200

    def test_the_prune_route_moves_a_copy_off_its_new_shelf_for_a_cron_deployment(
        self, client, admin, book, db, monkeypatch
    ):
        """A New shelf empties itself with the ticker off too."""
        now = datetime(2026, 12, 1, 12)
        monkeypatch.setattr(loans_module, "_now", lambda: now)
        fiction = Collection(name="Fiction")
        db.add(fiction)
        db.flush()
        new = Collection(name="New", moves_after_days=30, moves_to_collection_id=fiction.id)
        db.add(new)
        db.flush()
        row = db.get_one(Book, book["id"])
        row.collection_id = new.id
        row.added_at = now - timedelta(days=30)
        db.commit()

        client.post("/api/loans/circulation/prune", headers=admin["headers"])

        db.expire_all()
        assert db.get_one(Book, book["id"]).collection_id == fiction.id


class TestTheStatisticsRoute:
    def test_a_member_may_not_read_the_statistics(self, client, member):
        assert client.get("/api/loans/circulation/statistics", headers=member["headers"]).status_code == 403

    def test_a_pruned_loan_reads_back_by_year_month_and_item(self, client, admin, loan, book, db):
        client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])
        row = db.get(Loan, loan["id"])
        row.loaned_at = datetime(2024, 6, 3)
        row.returned_at = datetime(2024, 6, 10)
        db.commit()
        thirty_days = {"days": 30, "confirm_count": 1}
        client.put("/api/loans/circulation/retention", json=thirty_days, headers=admin["headers"])
        client.post("/api/loans/circulation/prune", headers=admin["headers"])

        body = client.get("/api/loans/circulation/statistics", headers=admin["headers"]).json()

        counts = {"issued": 1, "renewed": 0, "returned_late": 0}
        assert body == {
            "years": [{"year": 2024, **counts}],
            "year": 2024,
            "months": [{"month": 6, **counts}],
            "items": [{"book_id": book["id"], "title": book["title"], **counts}],
        }

    def test_a_year_outside_the_calendar_is_refused(self, client, admin):
        res = client.get("/api/loans/circulation/statistics?year=0", headers=admin["headers"])
        assert res.status_code == 422


class TestACopyOnAReservedShelf:
    """Ticket 824 phase 1: a copy filed in a reserved collection lends as a
    copy marked never lent does at a member's session, refused once, and a
    station's desk refuses it outright with a code of its own."""

    @pytest.fixture
    def shelf(self, client, admin) -> dict:
        return client.post("/api/collections", json={"name": "Reference"}, headers=admin["headers"]).json()

    @pytest.fixture
    def filed(self, client, admin, make_book, shelf) -> dict:
        book = make_book(admin["headers"], title="Atlas")
        res = client.patch(
            f"/api/books/{book['id']}/collection",
            json={"collection_id": shelf["id"]},
            headers=admin["headers"],
        )
        assert res.status_code == 200, res.text
        return book

    @pytest.fixture
    def reserved(self, client, admin, shelf, filed) -> dict:
        res = client.put(
            f"/api/collections/{shelf['id']}/access", json={"access": "reserved"}, headers=admin["headers"]
        )
        assert res.status_code == 200, res.text
        return filed

    @staticmethod
    def _lend(client, headers, book, **extra):
        return client.post(
            "/api/loans", json={"book_id": book["id"], "loaned_to_name": "Kim", **extra}, headers=headers
        )

    def test_a_copy_in_an_open_collection_lends_as_before(self, client, admin, filed):
        assert self._lend(client, admin["headers"], filed).status_code == 201

    def test_a_member_is_refused_once_with_the_never_lent_code(self, client, member, reserved, db):
        res = self._lend(client, member["headers"], reserved)

        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.NOT_LENDABLE)
        assert db.query(Loan).count() == 0

    def test_a_member_who_acknowledges_it_lends_it(self, client, member, reserved):
        res = self._lend(client, member["headers"], reserved, acknowledge_not_lendable=True)
        assert res.status_code == 201, res.text

    def test_refiling_it_out_of_the_reserved_collection_lends_it_without_asking(
        self, client, admin, reserved
    ):
        client.patch(
            f"/api/books/{reserved['id']}/collection", json={"collection_id": None}, headers=admin["headers"]
        )
        assert self._lend(client, admin["headers"], reserved).status_code == 201

    def test_a_station_is_refused_outright_with_its_own_code(self, client, admin, reserved, db):
        patron = _a_patron(client, admin)
        body = {
            "book_id": reserved["id"],
            "card_number": patron["card_number"],
            "acknowledge_not_lendable": True,
        }

        res = client.post(f"{DESK}/checkout", json=body, headers=_station_for(client, admin))

        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.RESERVED_AT_A_STATION)
        assert db.query(Loan).count() == 0

    def test_the_admins_own_desk_session_is_refused_once_then_lends(self, client, admin, reserved):
        patron = _a_patron(client, admin)
        body = {"book_id": reserved["id"], "card_number": patron["card_number"]}

        refused = client.post(f"{DESK}/checkout", json=body, headers=admin["headers"])
        lent = client.post(
            f"{DESK}/checkout", json=body | {"acknowledge_not_lendable": True}, headers=admin["headers"]
        )

        assert refused.json()["detail"]["code"] == loans_module.NOT_LENDABLE
        assert lent.json()["outcome"] == "done", lent.text

    def test_a_station_lends_a_copy_in_an_open_collection(self, client, admin, filed):
        patron = _a_patron(client, admin)
        body = {"book_id": filed["id"], "card_number": patron["card_number"]}

        res = client.post(f"{DESK}/checkout", json=body, headers=_station_for(client, admin))

        assert res.json()["outcome"] == "done", res.text


class TestACopyOnARestrictedShelf:
    """Ticket 824 phase 2: a copy filed in a restricted collection is never
    lent, by an admin either, and no acknowledgement passes the refusal. The
    loan that predates the mark is read by its parties no more."""

    @pytest.fixture
    def restricted(self, client, admin, make_book) -> dict:
        shelf = client.post("/api/collections", json={"name": "Archive"}, headers=admin["headers"]).json()
        book = make_book(admin["headers"], title="Atlas")
        client.patch(
            f"/api/books/{book['id']}/collection",
            json={"collection_id": shelf["id"]},
            headers=admin["headers"],
        )
        res = client.put(
            f"/api/collections/{shelf['id']}/access", json={"access": "restricted"}, headers=admin["headers"]
        )
        assert res.status_code == 200, res.text
        return book

    def test_an_admin_is_refused_outright_with_its_own_code(self, client, admin, restricted, db):
        res = client.post(
            "/api/loans",
            json={"book_id": restricted["id"], "loaned_to_name": "Kim", "acknowledge_not_lendable": True},
            headers=admin["headers"],
        )

        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.RESTRICTED)
        assert db.query(Loan).count() == 0

    def test_a_member_is_answered_404_as_for_a_book_that_does_not_exist(self, client, member, restricted):
        res = client.post(
            "/api/loans",
            json={"book_id": restricted["id"], "loaned_to_name": "Kim"},
            headers=member["headers"],
        )
        assert res.status_code == 404

    def test_a_loan_from_before_the_mark_leaves_the_members_list(self, client, admin, member, make_book, db):
        """Marking a lent shelf is refused, so the loan is written past it."""
        from models import Collection

        book = make_book(admin["headers"], title="Atlas")
        lent = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        )
        assert lent.status_code == 201, lent.text
        shelf = Collection(name="Archive", name_folded="archive", access="restricted")
        db.add(shelf)
        db.flush()
        db.get(Book, book["id"]).collection_id = shelf.id
        db.commit()

        assert client.get("/api/loans", headers=member["headers"]).json()["items"] == []
        assert len(client.get("/api/loans", headers=admin["headers"]).json()["items"]) == 1


#: The desk's clock for the fee tests: Tuesday 10 March 2026, 13:00 in Vienna.
FEE_NOW = datetime(2026, 3, 10, 12, 0)
#: Five local days before it, so a return at `FEE_NOW` is five days late.
FEE_DUE = FEE_NOW - timedelta(days=5)


class TestALateReturnLeavesAFee:
    """`fees.stamp` at issue and renewal, `fees.freeze` at a return and before a
    late renewal, through the routes that call them (owner, Q70)."""

    @pytest.fixture
    def clock(self, monkeypatch) -> SimpleNamespace:
        held = SimpleNamespace(now=FEE_NOW)
        monkeypatch.setattr(loans_module, "_now", lambda: held.now)
        return held

    @pytest.fixture
    def charging(self, db, admin) -> int:
        """Fees in force and a default rule of 50 a day; the rule's id."""
        for key, value in [
            (SettingKey.LIBRARY_MODE, "true"),
            (SettingKey.FEES_ENABLED, "true"),
            (SettingKey.FEE_CURRENCY, "EUR"),
            (SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna"),
        ]:
            settings_store.set_value(db, key, value)
        return self._rule(db, admin, amount_minor=50)

    @staticmethod
    def _rule(db, admin, key=(None, None), **terms) -> int:
        shape = {"per": FeePer.DAY} if terms.get("amount_minor") else {}
        rule = fees.set_rule(db, key, FeeTermsIn(**(shape | terms)), admin["user"]["id"], FEE_NOW)
        db.commit()
        return rule.id

    @staticmethod
    def _lent(client, admin, book, patron, due=FEE_DUE) -> dict:
        res = lend_due_then(
            client,
            {"book_id": book["id"], "loaned_to_patron_id": patron["id"], "due_at": due.isoformat()},
            admin["headers"],
        )
        assert res.status_code == 201, res.text
        return res.json()

    @staticmethod
    def _fees(db) -> list[tuple[int, int | None, int]]:
        db.expire_all()
        return [(fee.amount_minor, fee.loan_id, fee.late_days) for fee in db.query(Fee).order_by(Fee.id)]

    def test_a_desk_return_of_a_late_loan_writes_one_fee_under_the_stamped_rule(
        self, client, admin, book, db, clock, charging
    ):
        loan = self._lent(client, admin, book, _register_patron(client, admin))
        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert res.status_code == 200, res.text
        assert self._fees(db) == [(250, loan["id"], 5)]
        assert db.query(Fee).one().fee_rule_id == charging

    def test_a_return_on_the_loans_own_page_writes_the_same_fee(
        self, client, admin, book, db, clock, charging
    ):
        loan = self._lent(client, admin, book, _register_patron(client, admin))
        res = client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])
        assert res.status_code == 200, res.text
        assert self._fees(db) == [(250, loan["id"], 5)]

    def test_a_return_on_time_writes_none(self, client, admin, book, db, clock, charging):
        self._lent(client, admin, book, _register_patron(client, admin), due=FEE_NOW + timedelta(days=1))
        client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert self._fees(db) == []

    def test_a_free_stamp_writes_none(self, client, admin, book, db, clock, charging):
        self._rule(db, admin)
        self._lent(client, admin, book, _register_patron(client, admin))
        client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert db.query(Loan).one().fee_rule_id is not None
        assert self._fees(db) == []

    def test_a_renewal_of_a_late_loan_freezes_first_and_the_cap_spans_both_fees(
        self, client, admin, book, db, clock, charging
    ):
        self._rule(db, admin, amount_minor=50, cap_minor=300)
        loan = self._lent(client, admin, book, _register_patron(client, admin))
        res = client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=admin["headers"])
        assert res.status_code == 200, res.text
        assert self._fees(db) == [(250, loan["id"], 5)]
        clock.now = db.get(Loan, loan["id"]).due_at + timedelta(days=4)
        client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert [amount for amount, *_ in self._fees(db)] == [250, 50]

    def test_a_later_due_date_typed_on_a_late_loan_forgives_none_of_the_days_it_was_late(
        self, client, admin, book, db, clock, charging
    ):
        """Ticket 857: the edit freezes first, so a return before the new date still owes the five."""
        loan = self._lent(client, admin, book, _register_patron(client, admin))
        later = (FEE_NOW + timedelta(days=10)).isoformat()
        res = client.put(f"/api/loans/{loan['id']}/due", json={"due_at": later}, headers=admin["headers"])
        assert res.status_code == 200, res.text
        clock.now = FEE_NOW + timedelta(days=1)
        client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert self._fees(db) == [(250, loan["id"], 5)]

    def test_a_refused_renewal_writes_no_fee(self, client, admin, book, db, clock, charging):
        rule = _terms(renewals_allowed=0)
        client.put("/api/loans/circulation/rule", json=rule, headers=admin["headers"])
        self._lent(client, admin, book, _register_patron(client, admin))
        res = client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=admin["headers"])
        assert res.status_code == 409
        assert self._fees(db) == []

    def test_a_late_copy_refused_the_trash_stays_out_and_writes_no_fee(
        self, client, admin, book, db, clock, charging
    ):
        """Q229: the loan is neither closed nor charged; the desk return charges it later."""
        self._lent(client, admin, book, _register_patron(client, admin))
        assert client.delete(f"/api/books/{book['id']}", headers=admin["headers"]).status_code == 409
        assert db.query(Loan).one().returned_at is None
        assert self._fees(db) == []

    def test_a_merge_refused_over_a_late_loser_closes_nothing_and_writes_no_fee(
        self, client, admin, make_book, db, clock, charging
    ):
        kept, folded = make_book(admin["headers"], title="Kept"), make_book(admin["headers"], title="Folded")
        self._lent(client, admin, kept, _register_patron(client, admin, card_number="C1"))
        self._lent(client, admin, folded, _register_patron(client, admin, card_number="C2"))
        res = client.post(
            "/api/books/merge",
            json={"book_ids": [kept["id"], folded["id"]], "keep_id": kept["id"]},
            headers=admin["headers"],
        )
        assert res.status_code == 409, res.text
        assert [loan.returned_at for loan in db.query(Loan)] == [None, None]
        assert self._fees(db) == []

    def test_a_loan_to_a_member_is_never_stamped(self, client, admin, member, book, db, clock, charging):
        res = lend_due_then(
            client,
            {
                "book_id": book["id"],
                "loaned_to_user_id": member["user"]["id"],
                "due_at": FEE_DUE.isoformat(),
            },
            admin["headers"],
        )
        assert res.status_code == 201, res.text
        client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert db.query(Loan).one().fee_rule_id is None
        assert self._fees(db) == []

    def test_a_member_borrowing_under_a_category_with_a_fee_rule_is_never_stamped(
        self, client, admin, member, book, db, clock, charging
    ):
        """Ticket 841: the members' category sets their loan terms, never what they are charged."""
        staff = PatronCategory(name="Staff", created_at=FEE_NOW)
        db.add(staff)
        db.commit()
        self._rule(db, admin, key=(staff.id, None), amount_minor=80)
        circulation.name_member_category(db, staff.id)
        body = {"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]}
        assert client.post("/api/loans", json=body, headers=admin["headers"]).status_code == 201
        assert db.query(Loan).one().fee_rule_id is None

    def test_a_loan_to_a_typed_name_is_never_stamped(self, client, admin, book, db, clock, charging):
        res = lend_due_then(
            client,
            {"book_id": book["id"], "loaned_to_name": "Kim", "due_at": FEE_DUE.isoformat()},
            admin["headers"],
        )
        assert res.status_code == 201, res.text
        assert db.query(Loan).one().fee_rule_id is None

    def test_a_loan_from_before_fees_is_charged_nothing(self, client, admin, book, db, clock, charging):
        settings_store.set_value(db, SettingKey.FEES_ENABLED, "false")
        self._lent(client, admin, book, _register_patron(client, admin))
        settings_store.set_value(db, SettingKey.FEES_ENABLED, "true")
        client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert self._fees(db) == []

    def test_a_rule_change_leaves_the_stamp_and_the_next_renewal_takes_the_new_rule(
        self, client, admin, book, db, clock, charging
    ):
        patron = _register_patron(client, admin)
        loan = self._lent(client, admin, book, patron, due=FEE_NOW + timedelta(days=3))
        newer = self._rule(db, admin, amount_minor=20)
        assert db.get(Loan, loan["id"]).fee_rule_id == charging
        client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=admin["headers"])
        db.expire_all()
        assert db.get(Loan, loan["id"]).fee_rule_id == newer

    def test_a_category_change_leaves_the_stamp_and_the_next_renewal_takes_its_rule(
        self, client, admin, book, db, clock, charging
    ):
        patron = _register_patron(client, admin)
        loan = self._lent(client, admin, book, patron, due=FEE_NOW + timedelta(days=3))
        child = PatronCategory(name="Child", created_at=FEE_NOW)
        db.add(child)
        db.commit()
        childs = self._rule(db, admin, key=(child.id, None), amount_minor=10)
        db.get(Patron, patron["id"]).category_id = child.id
        db.commit()
        assert db.get(Loan, loan["id"]).fee_rule_id == charging
        client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=admin["headers"])
        db.expire_all()
        assert db.get(Loan, loan["id"]).fee_rule_id == childs

    def test_the_mark_leaves_the_stamp_and_the_next_renewal_clears_it(
        self, client, admin, book, db, clock, charging
    ):
        patron = _register_patron(client, admin)
        loan = self._lent(client, admin, book, patron, due=FEE_NOW + timedelta(days=3))
        db.get(Patron, patron["id"]).fee_exempt = True
        db.commit()
        assert db.get(Loan, loan["id"]).fee_rule_id == charging
        client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=admin["headers"])
        db.expire_all()
        assert db.get(Loan, loan["id"]).fee_rule_id is None

    def test_an_admin_reads_what_an_open_late_loan_is_accruing(
        self, client, admin, book, db, clock, charging
    ):
        self._lent(client, admin, book, _register_patron(client, admin))
        rows = client.get("/api/loans", headers=admin["headers"]).json()["items"]
        assert [row["accruing_minor"] for row in rows] == [250]

    def test_a_member_reads_no_accruing_figure(self, client, admin, member, book, db, clock, charging):
        self._lent(client, admin, book, _register_patron(client, admin))
        rows = client.get("/api/loans", headers=member["headers"]).json()["items"]
        assert [row["accruing_minor"] for row in rows] == [None]

    def test_an_erased_patrons_open_loan_reads_no_accruing_figure(
        self, client, admin, book, db, clock, charging
    ):
        """`freeze` never charges a loan naming nobody, so a figure on it is a
        fee the return never writes."""
        patron = _register_patron(client, admin)
        self._lent(client, admin, book, patron)
        assert client.delete(f"/api/patrons/{patron['id']}", headers=admin["headers"]).status_code == 204
        rows = client.get("/api/loans", headers=admin["headers"]).json()["items"]
        assert [row["accruing_minor"] for row in rows] == [None]

    #: When `_lent` lends, by `lend_due_then`'s held clock.
    BEGAN = FEE_DUE - timedelta(days=1)

    def _lent_at_began(self, client, admin, book, db) -> dict:
        """`_lent`, its `loaned_at` stamped `BEGAN`: the column's default is the
        database's clock, not the test's, and a dated return is held to it."""
        loan = self._lent(client, admin, book, _register_patron(client, admin))
        db.get(Loan, loan["id"]).loaned_at = self.BEGAN
        db.commit()
        return loan

    def _dated(self, client, admin, book, day: str):
        return client.post(
            f"{DESK}/return", json={"book_id": book["id"], "returned_on": day}, headers=admin["headers"]
        )

    def test_a_return_dated_to_the_due_day_owes_nothing_and_leaves_no_late_return_in_its_month(
        self, client, admin, book, db, clock, charging
    ):
        """Ticket 852: the fee and the month count both read the day it came back, not the scan."""
        self._lent_at_began(client, admin, book, db)
        assert self._dated(client, admin, book, FEE_DUE.date().isoformat()).status_code == 200
        assert self._fees(db) == []
        later = FEE_NOW + timedelta(days=60)
        circulation.set_retention(db, 30, circulation.removable(db, 30, later), later)
        circulation.prune(db, later)
        db.commit()
        assert db.query(CirculationMonth).one().returned_late == 0

    def test_a_return_dated_before_the_loan_began_closes_at_its_start(
        self, client, admin, book, db, clock, charging
    ):
        loan = self._lent_at_began(client, admin, book, db)
        day = (self.BEGAN - timedelta(days=1)).date().isoformat()
        assert self._dated(client, admin, book, day).status_code == 200
        db.expire_all()
        assert db.get(Loan, loan["id"]).returned_at == self.BEGAN

    @pytest.mark.parametrize("days", [8, -1], ids=["eight days back", "tomorrow"])
    def test_a_return_dated_outside_the_last_week_is_refused_and_takes_nothing_in(
        self, client, admin, book, db, clock, charging, days
    ):
        self._lent(client, admin, book, _register_patron(client, admin))
        res = self._dated(client, admin, book, (FEE_NOW - timedelta(days=days)).date().isoformat())
        refused = (res.status_code, res.json()["detail"][0]["type"])
        assert refused == (422, loans_module.RETURNED_ON_OUT_OF_RANGE)
        db.expire_all()
        assert lending.is_open(db.query(Loan).one())

    def test_a_rescan_of_a_return_dated_earlier_is_the_same_return_rather_than_a_use(
        self, client, admin, book, db, clock, charging
    ):
        self._lent_at_began(client, admin, book, db)
        day = FEE_DUE.date().isoformat()
        assert self._dated(client, admin, book, day).status_code == 200
        res = self._dated(client, admin, book, day)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.NOT_OUT)

    def test_a_dated_scan_of_a_copy_returned_at_the_counter_since_that_day_records_a_use(
        self, client, admin, book, db, clock, charging
    ):
        self._lent_at_began(client, admin, book, db)
        clock.now = FEE_NOW - timedelta(days=2)
        undated = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert undated.status_code == 200
        clock.now = FEE_NOW
        res = self._dated(client, admin, book, (FEE_NOW - timedelta(days=3)).date().isoformat())
        assert res.json()["outcome"] == "used", res.text

    def test_a_return_dated_before_the_loans_last_renewal_closes_at_that_renewal(
        self, client, admin, book, db, clock, charging
    ):
        loan = self._lent_at_began(client, admin, book, db)
        renewed = FEE_DUE + timedelta(days=1)
        db.get(Loan, loan["id"]).renewed_at = renewed
        db.commit()
        assert self._dated(client, admin, book, FEE_DUE.date().isoformat()).status_code == 200
        db.expire_all()
        assert db.get(Loan, loan["id"]).returned_at == renewed

    def test_a_return_of_a_loan_a_restore_put_ahead_of_the_clock_closes_now(
        self, client, admin, book, db, clock, charging
    ):
        loan = self._lent_at_began(client, admin, book, db)
        db.get(Loan, loan["id"]).loaned_at = FEE_NOW + timedelta(days=1)
        db.commit()
        undated = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert undated.status_code == 200
        db.expire_all()
        assert db.get(Loan, loan["id"]).returned_at == FEE_NOW

    def test_a_station_is_refused_a_dated_return_and_takes_nothing_in(
        self, client, admin, book, db, clock, charging
    ):
        """Owner, Q410: at a self service station the borrower could date away their own late fee."""
        self._lent(client, admin, book, _register_patron(client, admin))
        res = client.post(
            f"{DESK}/return",
            json={"book_id": book["id"], "returned_on": FEE_DUE.date().isoformat()},
            headers=_station_for(client, admin),
        )
        assert (res.status_code, type(res.json()["detail"])) == (403, str)
        db.expire_all()
        assert lending.is_open(db.query(Loan).one())

    def test_a_station_does_not_read_the_book_drop_day(self, client, admin, clock, charging):
        res = client.get(f"{DESK}/book-drop", headers=_station_for(client, admin))
        assert res.status_code == 401, res.text

    def test_the_desk_reads_yesterday_as_the_book_drop_day_where_no_hours_are_stored(
        self, client, admin, db, clock, charging
    ):
        res = client.get(f"{DESK}/book-drop", headers=admin["headers"])
        assert res.json() == {"day": "2026-03-09", "earliest": "2026-03-03", "today": "2026-03-10"}


class TestTwoReturnsAtOnceWriteOneFee:
    """`lending.hold_open`: the second of two returns of one late loan, read
    open by both before either wrote, finds it closed. The class is in the
    pipeline's Postgres selection, where READ COMMITTED lets both through."""

    def test_two_concurrent_returns_of_one_late_loan_charge_it_once(
        self, client, admin, book, db, monkeypatch
    ):
        late = TestALateReturnLeavesAFee
        for key, value in [
            (SettingKey.LIBRARY_MODE, "true"),
            (SettingKey.FEES_ENABLED, "true"),
            (SettingKey.FEE_CURRENCY, "EUR"),
            (SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna"),
        ]:
            settings_store.set_value(db, key, value)
        late._rule(db, admin, amount_minor=50)
        loan = late._lent(client, admin, book, _register_patron(client, admin))
        both_read = threading.Barrier(2, timeout=5)

        def read_then_wait() -> datetime:
            # `return_loan` reads the clock after it has read the loan open and
            # before it writes, so each thread passes here holding an open loan.
            with contextlib.suppress(threading.BrokenBarrierError):
                both_read.wait()
            return FEE_NOW

        monkeypatch.setattr(loans_module, "_now", read_then_wait)

        def one() -> int:
            with Session(bind=engine, autoflush=False) as session:
                user = session.get(User, admin["user"]["id"])
                assert user is not None
                try:
                    loans_module.return_loan(loan["id"], session, user)
                except HTTPException as refused:
                    return refused.status_code
                return 200

        with ThreadPoolExecutor(2) as pool:
            answers = sorted(pool.map(lambda _: one(), range(2)))

        assert (answers, late._fees(db)) == ([200, 400], [(250, loan["id"], 5)])


def _on_an_approval_shelf(client, admin, book: dict) -> dict:
    """File `book` on a new collection marked approval, as an admin."""
    name = f"Rare {book['id']}"
    shelf = client.post("/api/collections", json={"name": name}, headers=admin["headers"]).json()
    filed = client.patch(
        f"/api/books/{book['id']}/collection", json={"collection_id": shelf["id"]}, headers=admin["headers"]
    )
    assert filed.status_code == 200, filed.text
    res = client.put(
        f"/api/collections/{shelf['id']}/access", json={"access": "approval"}, headers=admin["headers"]
    )
    assert res.status_code == 200, res.text
    return book


def _ask_to_lend(client, member, book: dict, **body) -> dict:
    """A member's lend of an approval copy, which files a request: its body."""
    res = client.post(
        "/api/loans", json={"book_id": book["id"], "loaned_to_name": "Kim", **body}, headers=member["headers"]
    )
    assert res.status_code == 202, res.text
    return res.json()


class TestACopyOnAnApprovalShelf:
    """Ticket 824 phase 3: a copy filed in an approval collection is lent by an
    admin's own session as any copy is; a member's lend files a request, and a
    station is refused outright."""

    @pytest.fixture
    def approval(self, client, admin, make_book) -> dict:
        return _on_an_approval_shelf(client, admin, make_book(admin["headers"], title="Atlas"))

    @staticmethod
    def _lend(client, headers, book):
        return client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_name": "Kim", "acknowledge_not_lendable": True},
            headers=headers,
        )

    def test_a_members_lend_with_the_acknowledgement_files_a_request_and_lends_nothing(
        self, client, member, approval, db
    ):
        res = self._lend(client, member["headers"], approval)

        assert (res.status_code, res.json()["status"]) == (202, "pending")
        assert db.query(Loan).count() == 0

    def test_a_members_copy_on_the_shelf_stays_public_so_its_adders_lend_files_a_request(
        self, client, admin, member, make_book
    ):
        """Owner, Q163: otherwise the approval is one privacy toggle away for its adder."""
        own = _on_an_approval_shelf(client, admin, make_book(member["headers"], title="Mine"))
        hidden = client.patch(
            f"/api/books/{own['id']}/privacy", json={"is_private": True}, headers=member["headers"]
        )
        assert (hidden.status_code, hidden.json()["detail"]["code"]) == (
            409,
            books_module.APPROVAL_COPY_STAYS_PUBLIC,
        )

        res = self._lend(client, member["headers"], own)

        assert res.status_code == 202, res.text

    def test_a_copy_already_private_when_its_shelf_is_marked_approval_is_lent_by_its_adder(
        self, client, admin, member, make_book
    ):
        """No admin sees it, so an approval it waited on could never come."""
        own = make_book(member["headers"], title="Mine")
        shelf = client.post("/api/collections", json={"name": "Rare"}, headers=admin["headers"]).json()
        # A public copy beside it, so the admin still sees the shelf to mark it.
        for copy in (make_book(admin["headers"], title="Atlas"), own):
            client.patch(
                f"/api/books/{copy['id']}/collection",
                json={"collection_id": shelf["id"]},
                headers=admin["headers"],
            )
        client.patch(f"/api/books/{own['id']}/privacy", json={"is_private": True}, headers=member["headers"])
        marked = client.put(
            f"/api/collections/{shelf['id']}/access", json={"access": "approval"}, headers=admin["headers"]
        )
        assert marked.status_code == 200, marked.text

        res = self._lend(client, member["headers"], own)

        assert res.status_code == 201, res.text

    def test_an_admin_lends_it_without_asking(self, client, admin, approval):
        res = client.post(
            "/api/loans", json={"book_id": approval["id"], "loaned_to_name": "Kim"}, headers=admin["headers"]
        )
        assert res.status_code == 201, res.text

    def test_a_station_is_refused_outright_with_its_own_code(self, client, admin, approval, db):
        patron = _a_patron(client, admin)
        body = {
            "book_id": approval["id"],
            "card_number": patron["card_number"],
            "acknowledge_not_lendable": True,
        }

        res = client.post(f"{DESK}/checkout", json=body, headers=_station_for(client, admin))

        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.APPROVAL_AT_A_STATION)
        assert db.query(Loan).count() == 0

    def test_the_admins_own_desk_session_lends_it(self, client, admin, approval):
        patron = _a_patron(client, admin)
        body = {"book_id": approval["id"], "card_number": patron["card_number"]}

        res = client.post(f"{DESK}/checkout", json=body, headers=admin["headers"])

        assert res.json()["outcome"] == "done", res.text

    def test_a_member_sees_the_copy(self, client, member, approval):
        res = client.get(f"/api/books/{approval['id']}", headers=member["headers"])
        assert res.status_code == 200


class TestARequestToLendAnApprovalCopy:
    """Ticket 824 phase 3, owner Q90 to Q96: a member's lend of an approval
    copy files a request; an admin approves it, putting the copy aside for
    the borrower to collect through `_lend` (ticket 825), or declines it; its
    requester may cancel it."""

    @pytest.fixture
    def approval(self, client, admin, make_book) -> dict:
        return _on_an_approval_shelf(client, admin, make_book(admin["headers"], title="Atlas"))

    @pytest.fixture
    def asked(self, client, member, approval) -> dict:
        return _ask_to_lend(client, member, approval)

    @staticmethod
    def _act(client, account, request_id: int, verb: str):
        return client.post(f"/api/loans/requests/{request_id}/{verb}", headers=account["headers"])

    @staticmethod
    def _collect(client, account, book: dict):
        """The borrower asked for, Kim, collecting the copy at `account`'s session."""
        return client.post(
            "/api/loans", json={"book_id": book["id"], "loaned_to_name": "Kim"}, headers=account["headers"]
        )

    def test_the_request_names_the_borrower_asked_for(self, asked):
        assert (asked["status"], asked["loaned_to_name"], asked["book_title"]) == ("pending", "Kim", "Atlas")

    def test_a_second_lend_while_one_waits_is_refused(self, client, member, approval, asked):
        res = client.post(
            "/api/loans", json={"book_id": approval["id"], "loaned_to_name": "Kim"}, headers=member["headers"]
        )
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.LOAN_ALREADY_REQUESTED)

    def test_the_requester_and_an_admin_see_it_pending_and_another_member_does_not(
        self, client, admin, member, password_hash, asked
    ):
        other = _make_account(password_hash, "other", is_admin=False)
        listing = "/api/loans/requests?pending=true"
        seen = {
            name: [row["id"] for row in client.get(listing, headers=who["headers"]).json()]
            for name, who in (("admin", admin), ("member", member), ("other", other))
        }
        assert seen == {"admin": [asked["id"]], "member": [asked["id"]], "other": []}

    def test_approving_puts_the_copy_aside_for_the_borrower_and_lends_nothing(self, client, admin, asked, db):
        res = self._act(client, admin, asked["id"], "approve")

        assert (res.json()["status"], res.json()["pickup"]) == ("approved", "requested"), res.text
        held = db.query(Pickup).one()
        assert (held.loaned_to_name, held.source, held.loan_request_id) == ("Kim", "approval", asked["id"])
        assert db.query(Loan).count() == 0

    def test_the_requester_reads_the_copy_being_fetched(self, client, admin, member, asked):
        self._act(client, admin, asked["id"], "approve")

        listed = client.get("/api/loans/requests", headers=member["headers"]).json()

        assert [(row["status"], row["pickup"]) for row in listed] == [("approved", "requested")]

    def test_a_pending_request_names_no_pickup(self, asked):
        assert asked["pickup"] is None

    def test_the_requester_collects_it_without_asking_an_admin_again(
        self, client, admin, member, approval, asked, db
    ):
        self._act(client, admin, asked["id"], "approve")

        res = self._collect(client, member, approval)

        assert res.status_code == 201, res.text
        held = db.query(Pickup).one()
        assert (held.state, held.loan_id) == (PickupState.COLLECTED, res.json()["id"])
        assert db.query(LoanRequest).count() == 1

    def test_a_collected_request_reads_as_lent(self, client, admin, member, approval, asked):
        self._act(client, admin, asked["id"], "approve")
        self._collect(client, member, approval)

        listed = client.get("/api/loans/requests", headers=member["headers"]).json()

        assert [row["pickup"] for row in listed] == ["collected"]

    def test_collecting_a_copy_withdrawn_since_approval_is_refused_and_leaves_it_put_aside(
        self, client, admin, member, approval, asked, db
    ):
        self._act(client, admin, asked["id"], "approve")
        db.get(Book, approval["id"]).ownership = OwnershipStatus.WITHDRAWN
        db.commit()

        res = self._collect(client, member, approval)

        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.WITHDRAWN)
        assert db.query(Pickup).one().state == PickupState.REQUESTED

    def test_approving_a_copy_licensed_since_it_was_asked_for_is_refused(
        self, client, admin, approval, asked, db
    ):
        licensed(db, approval["id"])

        res = self._act(client, admin, asked["id"], "approve")

        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.LICENSED)

    def test_collecting_with_no_due_date_asked_takes_the_loan_rules(
        self, client, admin, member, approval, asked, db
    ):
        self._act(client, admin, asked["id"], "approve")
        self._collect(client, member, approval)

        loan = db.query(Loan).one()
        assert abs(loan.due_at - loan.loaned_at - timedelta(days=28)) < timedelta(minutes=1)

    def test_collecting_after_the_asked_due_date_keeps_the_asked_period_from_then(
        self, client, admin, member, approval, db
    ):
        """Review B: a loan born overdue would charge the borrower for the library's wait."""
        due = (datetime.now(UTC) + timedelta(days=14)).replace(tzinfo=None).isoformat()
        asked = _ask_to_lend(client, member, approval, due_at=due)
        row = db.get(LoanRequest, asked["id"])
        row.requested_at -= timedelta(days=15)
        row.due_at -= timedelta(days=15)
        db.commit()
        self._act(client, admin, asked["id"], "approve")

        self._collect(client, member, approval)

        loan = db.query(Loan).one()
        assert abs(loan.due_at - loan.loaned_at - timedelta(days=14)) < timedelta(minutes=1)

    def test_collecting_with_a_typed_due_date_keeps_the_lenders_date(
        self, client, admin, member, approval, asked, db
    ):
        self._act(client, admin, asked["id"], "approve")
        typed = (datetime.now(UTC) + timedelta(days=3)).replace(tzinfo=None, microsecond=0)

        res = client.post(
            "/api/loans",
            json={"book_id": approval["id"], "loaned_to_name": "Kim", "due_at": typed.isoformat()},
            headers=member["headers"],
        )

        assert res.status_code == 201, res.text
        assert db.query(Loan).one().due_at == typed

    def test_an_approval_meeting_a_request_closed_since_it_was_read_is_refused_and_puts_nothing_aside(
        self, client, admin, asked, db, monkeypatch
    ):
        """A decline committing between the approval's read and its write: the later answer must lose."""
        pending_request = loans_module._pending_request

        def declined_meanwhile(request_id, session, viewer, now):
            found = pending_request(request_id, session, viewer, now)
            session.execute(
                update(LoanRequest)
                .where(LoanRequest.id == request_id)
                .values(status="declined", decided_by_user_id=viewer.id, decided_at=now)
                .execution_options(synchronize_session=False)
            )
            session.commit()
            return found

        monkeypatch.setattr(loans_module, "_pending_request", declined_meanwhile)

        res = self._act(client, admin, asked["id"], "approve")

        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.REQUEST_CLOSED)
        db.expire_all()
        assert (db.get_one(LoanRequest, asked["id"]).status, db.query(Pickup).count()) == ("declined", 0)

    def test_approving_a_copy_marked_never_since_it_was_asked_for_asks_the_admin_once(
        self, client, admin, approval, asked
    ):
        client.patch(f"/api/books/{approval['id']}", json={"lending": "never"}, headers=admin["headers"])

        res = self._act(client, admin, asked["id"], "approve")

        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.NOT_LENDABLE)

    def test_approving_with_the_acknowledgement_puts_a_copy_marked_never_aside(
        self, client, admin, approval, asked, db
    ):
        client.patch(f"/api/books/{approval['id']}", json={"lending": "never"}, headers=admin["headers"])

        res = client.post(
            f"/api/loans/requests/{asked['id']}/approve",
            json={"acknowledge_not_lendable": True},
            headers=admin["headers"],
        )

        assert res.json()["status"] == "approved", res.text
        assert (db.query(Pickup).count(), db.query(Loan).count()) == (1, 0)

    def test_another_member_may_not_cancel_it_and_it_stays_pending(self, client, admin, password_hash, asked):
        other = _make_account(password_hash, "other", is_admin=False)

        res = self._act(client, other, asked["id"], "cancel")

        assert res.status_code == 404
        listed = client.get("/api/loans/requests", headers=admin["headers"]).json()
        assert [row["status"] for row in listed] == ["pending"]

    def test_approving_a_copy_lent_meanwhile_is_refused_and_leaves_it_pending(
        self, client, admin, approval, asked
    ):
        _lend_to_a_name(client, admin, approval["id"], "Lee")

        res = self._act(client, admin, asked["id"], "approve")

        assert res.status_code == 409, res.text
        listed = client.get("/api/loans/requests", headers=admin["headers"]).json()
        assert [row["status"] for row in listed] == ["pending"]

    def test_approving_a_copy_put_aside_for_another_meanwhile_is_refused_and_leaves_it_pending(
        self, client, admin, password_hash, approval, asked
    ):
        other = _make_account(password_hash, "other", is_admin=False)
        first = client.post(
            "/api/loans", json={"book_id": approval["id"], "loaned_to_name": "Lee"}, headers=other["headers"]
        ).json()
        self._act(client, admin, first["id"], "approve")

        res = self._act(client, admin, asked["id"], "approve")

        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.HELD_FOR_ANOTHER)
        listed = client.get("/api/loans/requests?pending=true", headers=admin["headers"]).json()
        assert [row["id"] for row in listed] == [asked["id"]]

    def test_approving_a_second_request_for_the_same_borrower_is_refused(
        self, client, admin, password_hash, approval, asked, db
    ):
        """The copy is held for Kim already, so `_held_for` lets it through and the filing door refuses."""
        other = _make_account(password_hash, "other", is_admin=False)
        again = _ask_to_lend(client, other, approval)
        self._act(client, admin, asked["id"], "approve")

        res = self._act(client, admin, again["id"], "approve")

        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.COPY_TAKEN_MEANWHILE)
        assert db.query(Pickup).count() == 1

    def test_a_member_may_not_approve(self, client, member, asked):
        assert self._act(client, member, asked["id"], "approve").status_code == 403

    def test_declining_closes_it_and_changes_no_copy(self, client, admin, approval, asked, db):
        res = self._act(client, admin, asked["id"], "decline")

        assert res.json()["status"] == "declined"
        assert (db.query(Loan).count(), db.query(Pickup).count()) == (0, 0)

    def test_cancelling_closes_it_and_changes_no_copy(self, client, member, approval, asked, db):
        res = self._act(client, member, asked["id"], "cancel")

        assert res.json()["status"] == "cancelled"
        assert (db.query(Loan).count(), db.query(Pickup).count()) == (0, 0)

    def test_an_admin_may_not_cancel_a_members_request(self, client, admin, asked):
        assert self._act(client, admin, asked["id"], "cancel").status_code == 403

    def test_a_closed_request_is_not_approved(self, client, admin, member, asked):
        self._act(client, member, asked["id"], "cancel")

        res = self._act(client, admin, asked["id"], "approve")

        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.REQUEST_CLOSED)


class TestAMemberAtTheDesk:
    """Owner, Q94 of ticket 824: in library mode every member checks out at
    the desk, and a checkout of an approval copy files a request."""

    def test_a_member_checks_out_in_library_mode(self, client, admin, member, book, db):
        library_mode(db)
        patron = _a_patron(client, admin)

        res = client.post(
            f"{DESK}/checkout",
            json={"book_id": book["id"], "card_number": patron["card_number"]},
            headers=member["headers"],
        )

        assert res.json()["outcome"] == "done", res.text

    def test_a_members_station_checks_out_in_library_mode(self, client, admin, member, book, db):
        library_mode(db)
        patron = _a_patron(client, admin)
        https = {"X-Forwarded-Proto": "https"}
        shown = client.post(
            "/api/stations",
            json={"user_id": member["user"]["id"], "label": "Counter"},
            headers=admin["headers"] | https,
        )
        redeemed = client.post("/api/stations/redeem", json={"secret": shown.json()["secret"]}, headers=https)
        station = {"Authorization": f"Bearer {redeemed.json()['access_token']}"}

        res = client.post(
            f"{DESK}/checkout",
            json={"book_id": book["id"], "card_number": patron["card_number"]},
            headers=station,
        )

        assert res.json()["outcome"] == "done", res.text

    def test_a_members_checkout_of_an_approval_copy_files_a_request_due_at_approval(
        self, client, admin, member, book, db
    ):
        library_mode(db)
        patron = _a_patron(client, admin)
        _on_an_approval_shelf(client, admin, book)

        res = client.post(
            f"{DESK}/checkout",
            json={"book_id": book["id"], "card_number": patron["card_number"]},
            headers=member["headers"],
        )

        assert (res.status_code, res.json()["outcome"]) == (202, "requested"), res.text
        assert res.json()["request"]["due_at"] is None

    def test_a_member_lends_an_approval_copy_put_aside_for_the_patron_without_asking_again(
        self, client, admin, member, book, db
    ):
        library_mode(db)
        patron = _a_patron(client, admin)
        _on_an_approval_shelf(client, admin, book)
        body = {"book_id": book["id"], "card_number": patron["card_number"]}
        asked = client.post(f"{DESK}/checkout", json=body, headers=member["headers"]).json()
        client.post(f"/api/loans/requests/{asked['request']['id']}/approve", headers=admin["headers"])

        res = client.post(f"{DESK}/checkout", json=body, headers=member["headers"])

        assert res.json()["outcome"] == "done", res.text
        assert db.query(Pickup).one().state == PickupState.COLLECTED


TERMS = "/api/loans/circulation/categories"
MEMBERS = "/api/loans/circulation/member-category"
SHELVES = "/api/loans/circulation/collections"
#: A collection's or a cell's whole set: the period, the renewals and the wait, no limit.
SHELF_TERMS: dict[str, int | None] = {
    "loan_period_days": 7,
    "renewals_allowed": 0,
    "renew_not_before_days": None,
}


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class TestABorrowerBorrowsUnderTheirCategorysTerms:
    """Ticket 841 phase 1: the desk reads the borrower's category's terms, else the default."""

    @pytest.fixture
    def staff(self, db) -> int:
        library_mode(db)
        category = PatronCategory(name="Staff", created_at=FEE_NOW)
        db.add(category)
        db.commit()
        return category.id

    @staticmethod
    def _terms_for(client, admin, category_id: int, **terms) -> None:
        res = client.put(f"{TERMS}/{category_id}", json=_terms(**terms), headers=admin["headers"])
        assert res.status_code == 200, res.text

    @staticmethod
    def _default(client, admin, **terms) -> None:
        res = client.put("/api/loans/circulation/rule", json=_terms(**terms), headers=admin["headers"])
        assert res.status_code == 200, res.text

    @staticmethod
    def _patron_in(client, admin, db, category_id: int | None, card_number: str = "C1") -> dict:
        patron = _a_patron(client, admin, card_number)
        db.get(Patron, patron["id"]).category_id = category_id
        db.commit()
        return patron

    @staticmethod
    def _checkout(client, admin, make_book, patron):
        body = {"book_id": make_book(admin["headers"])["id"], "card_number": patron["card_number"]}
        return client.post(f"{DESK}/checkout", json=body, headers=admin["headers"])

    def test_a_categorys_period_sets_the_due_date_at_checkout(self, client, admin, make_book, db, staff):
        self._terms_for(client, admin, staff, loan_period_days=90)
        patron = self._patron_in(client, admin, db, staff)
        before = _utc_now()
        assert self._checkout(client, admin, make_book, patron).status_code == 200
        after = _utc_now()
        due = db.query(Loan).filter(Loan.loaned_to_patron_id == patron["id"]).one().due_at
        assert before + timedelta(days=90) <= due <= after + timedelta(days=90)

    def test_a_household_lends_under_the_default_whatever_category_a_patron_kept(
        self, client, admin, make_book, db, staff
    ):
        """A library switched back keeps its patrons' categories; a household cannot reach their terms."""
        self._default(client, admin, loan_period_days=14)
        self._terms_for(client, admin, staff, loan_period_days=90)
        patron = self._patron_in(client, admin, db, staff)
        library_mode(db, False)
        before = _utc_now()
        assert self._checkout(client, admin, make_book, patron).status_code == 200
        after = _utc_now()
        due = db.query(Loan).filter(Loan.loaned_to_patron_id == patron["id"]).one().due_at
        assert before + timedelta(days=14) <= due <= after + timedelta(days=14)

    def test_a_renewal_takes_the_categorys_cap(self, client, admin, make_book, db, staff):
        self._default(client, admin, renewals_allowed=0)
        self._terms_for(client, admin, staff, renewals_allowed=1)
        patron = self._patron_in(client, admin, db, staff)
        res = self._checkout(client, admin, make_book, patron)
        book_id = res.json()["copies"][0]["book_id"]
        res = client.post(f"{DESK}/renew", json={"book_id": book_id}, headers=admin["headers"])
        assert res.json()["outcome"] == "done", res.text

    def test_the_limit_counts_against_the_categorys_maximum(self, client, admin, make_book, db, staff):
        self._default(client, admin, max_concurrent_loans=1)
        self._terms_for(client, admin, staff, max_concurrent_loans=2)
        patron = self._patron_in(client, admin, db, staff)
        answers = [self._checkout(client, admin, make_book, patron).status_code for _ in range(3)]
        assert answers == [200, 200, 409]

    def test_a_loan_to_a_patron_from_the_book_page_is_refused_at_the_limit(self, client, admin, make_book):
        self._default(client, admin, max_concurrent_loans=1)
        patron = _a_patron(client, admin)
        for expected in (201, 409):
            body = {"book_id": make_book(admin["headers"])["id"], "loaned_to_patron_id": patron["id"]}
            res = client.post("/api/loans", json=body, headers=admin["headers"])
            assert res.status_code == expected, res.text
        assert res.json()["detail"]["code"] == loans_module.LOAN_LIMIT


class TestTheCategoryTermsRoutes:
    """`GET`, `PUT` and `DELETE /api/loans/circulation/categories/{id}`."""

    @pytest.fixture
    def staff(self, db) -> int:
        library_mode(db)
        category = PatronCategory(name="Staff", created_at=FEE_NOW)
        db.add(category)
        db.commit()
        return category.id

    def test_a_category_without_terms_of_its_own_reads_the_default(self, client, admin, staff):
        client.put("/api/loans/circulation/rule", json=_terms(loan_period_days=21), headers=admin["headers"])
        res = client.get(f"{TERMS}/{staff}", headers=admin["headers"])
        assert res.json() == {"category_id": staff, "own": False, "rule": _terms(loan_period_days=21)}

    def test_terms_put_are_read_back_as_the_categorys_own(self, client, admin, staff):
        client.put(f"{TERMS}/{staff}", json=_terms(max_open_requests=5), headers=admin["headers"])
        res = client.get(f"{TERMS}/{staff}", headers=admin["headers"])
        assert (res.json()["own"], res.json()["rule"]) == (True, _terms(max_open_requests=5))

    def test_a_category_switched_to_renew_by_itself_reads_back_switched_on(self, client, admin, staff):
        """Ticket 854, Q393: off by default, switched on per category."""
        client.put(f"{TERMS}/{staff}", json=_terms(auto_renews=True), headers=admin["headers"])
        res = client.get(f"{TERMS}/{staff}", headers=admin["headers"])
        assert res.json()["rule"]["auto_renews"] is True

    def test_deleting_its_terms_returns_a_category_to_the_default(self, client, admin, staff):
        client.put(f"{TERMS}/{staff}", json=_terms(loan_period_days=90), headers=admin["headers"])
        assert client.delete(f"{TERMS}/{staff}", headers=admin["headers"]).status_code == 204
        res = client.get(f"{TERMS}/{staff}", headers=admin["headers"])
        assert (res.json()["own"], res.json()["rule"]["loan_period_days"]) == (False, 28)

    def test_a_retired_category_refuses_terms(self, client, admin, staff, db):
        db.get(PatronCategory, staff).retired_at = FEE_NOW
        db.commit()
        res = client.put(f"{TERMS}/{staff}", json=_terms(), headers=admin["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "category_retired")

    def test_an_unknown_category_is_a_404(self, client, admin, staff):
        assert client.get(f"{TERMS}/{staff + 1}", headers=admin["headers"]).status_code == 404

    @pytest.mark.parametrize("method", ["get", "put", "delete"])
    def test_a_member_is_a_403(self, client, member, staff, method):
        kwargs = {"json": _terms()} if method == "put" else {}
        res = getattr(client, method)(f"{TERMS}/{staff}", headers=member["headers"], **kwargs)
        assert res.status_code == 403

    @pytest.mark.parametrize("method", ["get", "put", "delete"])
    def test_an_admin_in_a_household_is_a_404_the_same_call_in_a_library_is_not(
        self, client, admin, staff, db, method
    ):
        kwargs = {"json": _terms()} if method == "put" else {}
        call = getattr(client, method)
        library_mode(db, False)
        assert call(f"{TERMS}/{staff}", headers=admin["headers"], **kwargs).status_code == 404
        library_mode(db, True)
        assert call(f"{TERMS}/{staff}", headers=admin["headers"], **kwargs).status_code < 400


def _filed(client, headers, book_id: int, collection_id: int | None) -> None:
    res = client.patch(
        f"/api/books/{book_id}/collection", json={"collection_id": collection_id}, headers=headers
    )
    assert res.status_code == 200, res.text


class TestALoanFollowsItsShelfsTerms:
    """Ticket 848 phase 1: the copy's collection outranks the borrower's category (owner, Q192)."""

    @pytest.fixture
    def keys(self, client, admin, db) -> tuple[int, int]:
        """A category with 90 days of its own and a collection with 7, in library mode."""
        library_mode(db)
        category = PatronCategory(name="Staff", created_at=FEE_NOW)
        db.add(category)
        db.commit()
        shelf = client.post("/api/collections", json={"name": "DVDs"}, headers=admin["headers"]).json()
        res = client.put(f"{TERMS}/{category.id}", json=_terms(loan_period_days=90), headers=admin["headers"])
        assert res.status_code == 200, res.text
        res = client.put(f"{SHELVES}/{shelf['id']}", json=SHELF_TERMS, headers=admin["headers"])
        assert res.status_code == 200, res.text
        return category.id, shelf["id"]

    @staticmethod
    def _due(client, admin, db, book_id: int, category_id: int) -> datetime:
        """The due date of a desk checkout of `book_id` to a fresh patron in `category_id`."""
        patron = _a_patron(client, admin)
        db.get(Patron, patron["id"]).category_id = category_id
        db.commit()
        body = {"book_id": book_id, "card_number": patron["card_number"]}
        assert client.post(f"{DESK}/checkout", json=body, headers=admin["headers"]).status_code == 200
        due = db.query(Loan).filter(Loan.loaned_to_patron_id == patron["id"]).one().due_at
        assert due is not None
        return due

    def test_a_copy_on_a_shelf_with_terms_is_lent_for_the_shelfs_period(
        self, client, admin, make_book, db, keys
    ):
        book = make_book(admin["headers"])
        _filed(client, admin["headers"], book["id"], keys[1])
        before = _utc_now()
        due = self._due(client, admin, db, book["id"], keys[0])
        assert before + timedelta(days=7) <= due <= _utc_now() + timedelta(days=7)

    def test_a_copy_on_no_shelf_is_lent_for_the_categorys_period(self, client, admin, make_book, db, keys):
        book = make_book(admin["headers"])
        before = _utc_now()
        due = self._due(client, admin, db, book["id"], keys[0])
        assert before + timedelta(days=90) <= due <= _utc_now() + timedelta(days=90)

    def test_a_cell_gives_one_category_its_own_period_on_the_shelf(self, client, admin, make_book, db, keys):
        cell = f"{TERMS}/{keys[0]}/collections/{keys[1]}"
        res = client.put(cell, json={"loan_period_days": 21, "renewals_allowed": 0}, headers=admin["headers"])
        assert res.status_code == 200, res.text
        book = make_book(admin["headers"])
        _filed(client, admin["headers"], book["id"], keys[1])
        before = _utc_now()
        due = self._due(client, admin, db, book["id"], keys[0])
        assert before + timedelta(days=21) <= due <= _utc_now() + timedelta(days=21)

    def test_a_renewal_after_refiling_reads_the_new_shelf(self, client, admin, make_book, db, keys):
        """Lent on no shelf under the category's 90 days, then filed on a shelf
        with no renewals: the renewal reads the copy as filed now (Q70 A)."""
        book = make_book(admin["headers"])
        self._due(client, admin, db, book["id"], keys[0])
        _filed(client, admin["headers"], book["id"], keys[1])
        res = client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=admin["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "renewals_exhausted")

    @staticmethod
    def _due_of(db, book_id: int) -> datetime:
        db.expire_all()
        due = db.query(Loan).filter(Loan.book_id == book_id).one().due_at
        assert due is not None
        return due

    def test_a_member_lent_a_copy_from_the_book_page_gets_the_shelfs_period(
        self, client, admin, member, make_book, db, keys
    ):
        book = make_book(admin["headers"])
        _filed(client, admin["headers"], book["id"], keys[1])
        before = _utc_now()
        body = {"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]}
        res = client.post("/api/loans", json=body, headers=admin["headers"])
        assert res.status_code == 201, res.text
        assert before + timedelta(days=7) <= self._due_of(db, book["id"]) <= _utc_now() + timedelta(days=7)

    def test_an_approved_pickup_for_a_typed_name_is_collected_for_the_shelfs_period(
        self, client, admin, member, make_book, db, keys
    ):
        book = make_book(admin["headers"])
        _filed(client, admin["headers"], book["id"], keys[1])
        res = client.put(
            f"/api/collections/{keys[1]}/access", json={"access": "approval"}, headers=admin["headers"]
        )
        assert res.status_code == 200, res.text
        asked = _ask_to_lend(client, member, book)
        res = client.post(f"/api/loans/requests/{asked['id']}/approve", headers=admin["headers"])
        assert res.status_code == 200, res.text
        before = _utc_now()
        body = {"book_id": book["id"], "loaned_to_name": "Kim"}
        assert client.post("/api/loans", json=body, headers=member["headers"]).status_code == 201
        assert before + timedelta(days=7) <= self._due_of(db, book["id"]) <= _utc_now() + timedelta(days=7)

    def test_a_typed_names_loan_renews_under_the_shelfs_terms(self, client, admin, make_book, keys):
        book = make_book(admin["headers"])
        _filed(client, admin["headers"], book["id"], keys[1])
        body = {"book_id": book["id"], "loaned_to_name": "Kim"}
        assert client.post("/api/loans", json=body, headers=admin["headers"]).status_code == 201
        res = client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=admin["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "renewals_exhausted")


class TestTheShelfTermsRoutes:
    """The collection and cell terms routes under `/api/loans/circulation`."""

    @pytest.fixture
    def keys(self, client, admin, db) -> tuple[int, int]:
        library_mode(db)
        category = PatronCategory(name="Staff", created_at=FEE_NOW)
        db.add(category)
        db.commit()
        shelf = client.post("/api/collections", json={"name": "DVDs"}, headers=admin["headers"]).json()
        return category.id, shelf["id"]

    @staticmethod
    def _paths(keys: tuple[int, int]) -> list[str]:
        return [f"{SHELVES}/{keys[1]}", f"{TERMS}/{keys[0]}/collections/{keys[1]}"]

    def test_a_collection_without_terms_reads_the_default_and_names_it(self, client, admin, keys):
        client.put("/api/loans/circulation/rule", json=_terms(loan_period_days=21), headers=admin["headers"])
        res = client.get(f"{SHELVES}/{keys[1]}", headers=admin["headers"])
        assert res.json() == {
            "category_id": None,
            "collection_id": keys[1],
            "own": False,
            "source": {"category_id": None, "collection_id": None},
            "rule": {"loan_period_days": 21, "renewals_allowed": 1, "renew_not_before_days": None},
        }

    def test_a_cell_without_terms_reads_the_collections_and_names_it(self, client, admin, keys):
        client.put(f"{SHELVES}/{keys[1]}", json=SHELF_TERMS, headers=admin["headers"])
        res = client.get(f"{TERMS}/{keys[0]}/collections/{keys[1]}", headers=admin["headers"]).json()
        assert (res["own"], res["source"], res["rule"]) == (
            False,
            {"category_id": None, "collection_id": keys[1]},
            SHELF_TERMS,
        )

    def test_with_no_rows_the_source_is_the_built_in_terms(self, client, admin, keys):
        res = client.get(f"{SHELVES}/{keys[1]}", headers=admin["headers"]).json()
        assert (res["source"], res["rule"]["loan_period_days"]) == (None, 28)

    @pytest.mark.parametrize("cell", [False, True])
    def test_terms_put_are_read_back_as_the_keys_own(self, client, admin, keys, cell):
        path = self._paths(keys)[cell]
        assert client.put(path, json=SHELF_TERMS, headers=admin["headers"]).status_code == 200
        res = client.get(path, headers=admin["headers"]).json()
        assert (res["own"], res["rule"]) == (True, SHELF_TERMS)

    @pytest.mark.parametrize("cell", [False, True])
    def test_a_limit_in_the_body_is_refused_and_nothing_is_stored(self, client, admin, keys, db, cell):
        """A collection's terms carry no limit (Q194)."""
        body = SHELF_TERMS | {"max_concurrent_loans": 2}
        assert client.put(self._paths(keys)[cell], json=body, headers=admin["headers"]).status_code == 422
        assert db.query(LoanRule).filter(LoanRule.collection_id == keys[1]).count() == 0

    @pytest.mark.parametrize("which", ["default", "category", "collection", "cell"])
    def test_a_first_write_racing_another_for_one_key_is_a_409(self, client, admin, keys, monkeypatch, which):
        """The other write added the key's row between this one's lookup and its commit."""
        path, body = {
            "default": ("/api/loans/circulation/rule", _terms()),
            "category": (f"{TERMS}/{keys[0]}", _terms()),
            "collection": (self._paths(keys)[0], SHELF_TERMS),
            "cell": (self._paths(keys)[1], SHELF_TERMS),
        }[which]
        assert client.put(path, json=body, headers=admin["headers"]).status_code == 200
        monkeypatch.setattr(circulation, "_row", lambda *_: None)
        res = client.put(path, json=body, headers=admin["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "terms_changed_meanwhile")

    @pytest.mark.parametrize("cell", [False, True])
    def test_deleting_returns_the_key_to_its_fallback(self, client, admin, keys, cell):
        path = self._paths(keys)[cell]
        client.put(path, json=SHELF_TERMS, headers=admin["headers"])
        assert client.delete(path, headers=admin["headers"]).status_code == 204
        assert client.get(path, headers=admin["headers"]).json()["own"] is False

    def test_deleting_a_cell_leaves_the_collections_terms(self, client, admin, keys):
        cell, collection = self._paths(keys)[1], self._paths(keys)[0]
        client.put(collection, json=SHELF_TERMS, headers=admin["headers"])
        client.put(cell, json=SHELF_TERMS, headers=admin["headers"])
        client.delete(cell, headers=admin["headers"])
        assert client.get(collection, headers=admin["headers"]).json()["own"] is True

    def test_a_retired_category_refuses_a_cell(self, client, admin, keys, db):
        db.get(PatronCategory, keys[0]).retired_at = FEE_NOW
        db.commit()
        res = client.put(self._paths(keys)[1], json=SHELF_TERMS, headers=admin["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "category_retired")

    def test_retiring_a_category_deletes_its_cells(self, client, admin, keys, db):
        client.put(self._paths(keys)[1], json=SHELF_TERMS, headers=admin["headers"])
        res = client.post(f"/api/fees/categories/{keys[0]}/retire", headers=admin["headers"])
        assert res.status_code == 200, res.text
        assert db.query(LoanRule).filter(LoanRule.collection_id == keys[1]).count() == 0

    def test_an_unknown_collection_is_a_404(self, client, admin, keys):
        assert client.get(f"{SHELVES}/{keys[1] + 1}", headers=admin["headers"]).status_code == 404

    @pytest.mark.parametrize("method", ["get", "put", "delete"])
    @pytest.mark.parametrize("cell", [False, True])
    def test_a_collection_the_admin_may_not_be_told_exists_is_404(
        self, client, admin, member, make_book, keys, method, cell
    ):
        """A collection holding only another member's private book. A bare read
        by id would answer, which tells the admin it exists; `Shelving` is asked."""
        shelf = client.post("/api/collections", json={"name": "Theirs"}, headers=member["headers"]).json()
        book = make_book(member["headers"], title="Theirs", is_private=True)
        _filed(client, member["headers"], book["id"], shelf["id"])
        kwargs = {"json": SHELF_TERMS} if method == "put" else {}
        path = self._paths((keys[0], shelf["id"]))[cell]
        assert getattr(client, method)(path, headers=admin["headers"], **kwargs).status_code == 404

    @pytest.mark.parametrize("method", ["get", "put", "delete"])
    @pytest.mark.parametrize("cell", [False, True])
    def test_a_member_is_a_403(self, client, member, keys, method, cell):
        kwargs = {"json": SHELF_TERMS} if method == "put" else {}
        res = getattr(client, method)(self._paths(keys)[cell], headers=member["headers"], **kwargs)
        assert res.status_code == 403

    @pytest.mark.parametrize("method", ["get", "put", "delete"])
    @pytest.mark.parametrize("cell", [False, True])
    def test_an_admin_in_a_household_is_a_404_the_same_call_in_a_library_is_not(
        self, client, admin, keys, db, method, cell
    ):
        kwargs = {"json": SHELF_TERMS} if method == "put" else {}
        call = getattr(client, method)
        library_mode(db, False)
        assert call(self._paths(keys)[cell], headers=admin["headers"], **kwargs).status_code == 404
        library_mode(db, True)
        assert call(self._paths(keys)[cell], headers=admin["headers"], **kwargs).status_code < 400

    def test_the_circulation_lists_each_collection_and_cell_with_terms(self, client, admin, keys):
        for path in self._paths(keys):
            client.put(path, json=SHELF_TERMS, headers=admin["headers"])
        res = client.get("/api/loans/circulation", headers=admin["headers"]).json()
        assert [(row["category_id"], row["collection_id"], row["own"]) for row in res["collections"]] == [
            (None, keys[1], True)
        ]
        assert [(row["category_id"], row["collection_id"]) for row in res["cells"]] == [keys]

    def test_the_circulation_leaves_out_a_collection_the_admin_may_not_be_told_exists(
        self, client, admin, member, make_book, keys
    ):
        """Set while the collection was empty, which anybody may be told of;
        then a member files a private book in it."""
        hidden = client.post("/api/collections", json={"name": "Theirs"}, headers=member["headers"]).json()
        for shelf_id in (hidden["id"], keys[1]):
            client.put(f"{SHELVES}/{shelf_id}", json=SHELF_TERMS, headers=admin["headers"])
        book = make_book(member["headers"], title="Theirs", is_private=True)
        _filed(client, member["headers"], book["id"], hidden["id"])
        res = client.get("/api/loans/circulation", headers=admin["headers"]).json()
        assert [row["collection_id"] for row in res["collections"]] == [keys[1]]


class TestMembersBorrowUnderTheNamedCategory:
    """Ticket 841 phase 2: in library mode a loan to a member or an admin follows
    the terms of the category `member_loan_category` names, else the default."""

    @pytest.fixture
    def staff(self, db) -> int:
        library_mode(db)
        category = PatronCategory(name="Staff", created_at=FEE_NOW)
        db.add(category)
        db.commit()
        return category.id

    @staticmethod
    def _put(client, admin, path: str, body: dict) -> None:
        res = client.put(path, json=body, headers=admin["headers"])
        assert res.status_code == 200, res.text

    def _staff_terms(self, client, admin, staff: int, **terms) -> None:
        self._put(client, admin, f"{TERMS}/{staff}", _terms(**terms))
        self._put(client, admin, MEMBERS, {"category_id": staff})

    @staticmethod
    def _lend(client, admin, make_book, member, **extra):
        book_id = make_book(admin["headers"])["id"]
        body = {"book_id": book_id, "loaned_to_user_id": member["user"]["id"]} | extra
        return client.post("/api/loans", json=body, headers=admin["headers"])

    @staticmethod
    def _due(client, admin, make_book, member, **extra) -> datetime | None:
        res = TestMembersBorrowUnderTheNamedCategory._lend(client, admin, make_book, member, **extra)
        assert res.status_code == 201, res.text
        due = res.json()["due_at"]
        return None if due is None else datetime.fromisoformat(due).astimezone(UTC).replace(tzinfo=None)

    def test_the_named_categorys_period_fills_an_untyped_date(self, client, admin, member, make_book, staff):
        self._staff_terms(client, admin, staff, loan_period_days=90)
        before = _utc_now()
        due = self._due(client, admin, make_book, member)
        assert due is not None
        assert before + timedelta(days=90) <= due <= _utc_now() + timedelta(days=90)

    def test_a_typed_date_is_kept(self, client, admin, member, make_book, staff):
        self._staff_terms(client, admin, staff, loan_period_days=90)
        typed = (_utc_now() + timedelta(days=3)).replace(microsecond=0)
        assert self._due(client, admin, make_book, member, due_at=typed.isoformat()) == typed

    def test_unset_falls_back_to_the_default(self, client, admin, member, make_book, staff):
        self._put(client, admin, f"{TERMS}/{staff}", _terms(loan_period_days=90))
        self._put(client, admin, "/api/loans/circulation/rule", _terms(loan_period_days=14))
        before = _utc_now()
        due = self._due(client, admin, make_book, member)
        assert due is not None
        assert before + timedelta(days=14) <= due <= _utc_now() + timedelta(days=14)

    def test_the_limit_refuses_a_members_next_loan(self, client, admin, member, make_book, staff):
        self._staff_terms(client, admin, staff, max_concurrent_loans=1)
        answers = [self._lend(client, admin, make_book, member) for _ in range(2)]
        assert [res.status_code for res in answers] == [201, 409]
        assert answers[1].json()["detail"]["code"] == loans_module.LOAN_LIMIT

    def test_a_household_member_loan_has_no_limit_and_only_a_typed_date(
        self, client, admin, member, make_book, db, staff
    ):
        self._put(client, admin, "/api/loans/circulation/rule", _terms(max_concurrent_loans=1))
        self._staff_terms(client, admin, staff, max_concurrent_loans=1)
        library_mode(db, False)
        assert [self._due(client, admin, make_book, member) for _ in range(2)] == [None, None]

    def test_a_renewal_takes_the_named_categorys_cap(self, client, admin, member, make_book, staff):
        self._put(client, admin, "/api/loans/circulation/rule", _terms(renewals_allowed=0))
        self._staff_terms(client, admin, staff, renewals_allowed=1)
        res = self._lend(client, admin, make_book, member)
        res = client.post(f"{DESK}/renew", json={"book_id": res.json()["book_id"]}, headers=admin["headers"])
        assert res.json()["outcome"] == "done", res.text

    def test_a_member_at_their_limit_cannot_lend_to_a_typed_name(
        self, client, admin, member, make_book, staff
    ):
        self._staff_terms(client, admin, staff, max_concurrent_loans=1)
        assert self._lend(client, admin, make_book, member).status_code == 201
        book_id = make_book(member["headers"])["id"]
        res = client.post(
            "/api/loans", json={"book_id": book_id, "loaned_to_name": "me"}, headers=member["headers"]
        )
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.LOAN_LIMIT)

    def test_a_members_typed_name_loans_count_toward_their_limit(
        self, client, admin, member, make_book, staff
    ):
        self._staff_terms(client, admin, staff, max_concurrent_loans=1)
        answers = [
            client.post(
                "/api/loans",
                json={"book_id": make_book(member["headers"])["id"], "loaned_to_name": "a friend"},
                headers=member["headers"],
            ).status_code
            for _ in range(2)
        ]
        assert answers == [201, 409]

    def test_an_admins_typed_name_loans_count_against_nobody(self, client, admin, make_book, staff):
        self._staff_terms(client, admin, staff, max_concurrent_loans=1)
        answers = [
            client.post(
                "/api/loans",
                json={"book_id": make_book(admin["headers"])["id"], "loaned_to_name": "a visitor"},
                headers=admin["headers"],
            ).status_code
            for _ in range(2)
        ]
        assert answers == [201, 201]


class TestTwoLoansAtOnceKeepAMemberWithinTheLimit:
    """`_held_open` locks the borrower before counting: two loans to one member,
    each counted before either wrote, cannot both pass a limit of one. The class
    is in the pipeline's Postgres selection, where READ COMMITTED lets both
    through without the lock."""

    def test_the_second_of_two_concurrent_loans_at_the_limit_is_refused(
        self, client, admin, member, make_book, db, monkeypatch
    ):
        library_mode(db)
        res = client.put(
            "/api/loans/circulation/rule", json=_terms(max_concurrent_loans=1), headers=admin["headers"]
        )
        assert res.status_code == 200, res.text
        books = [make_book(admin["headers"])["id"] for _ in range(2)]
        counted = lending.open_loans_held_by
        both_counted = threading.Barrier(2, timeout=2)

        def count_then_wait(*args, **kwargs) -> int:
            # Each thread passes here having counted. With the lock the second
            # cannot count until the first commits, so the barrier breaks.
            held = counted(*args, **kwargs)
            with contextlib.suppress(threading.BrokenBarrierError):
                both_counted.wait()
            return held

        monkeypatch.setattr(lending, "open_loans_held_by", count_then_wait)

        def one(book_id: int) -> int:
            with Session(bind=engine, autoflush=False) as session:
                user = session.get(User, admin["user"]["id"])
                assert user is not None
                payload = LoanCreate(book_id=book_id, loaned_to_user_id=member["user"]["id"])
                try:
                    loans_module.create_loan(payload, session, user)
                except HTTPException as refused:
                    return refused.status_code
                return 201

        with ThreadPoolExecutor(2) as pool:
            answers = sorted(pool.map(one, books))

        assert answers == [201, 409]


class TestTwoAcknowledgedLoansAtOnceAreEachTraced:
    """The override counts under `_held_open`'s lock too: two acknowledged loans
    to one member at a limit of one both pass, and the second, counted after the
    first committed, carries the trace. In the pipeline's Postgres selection,
    where without the lock both count none open and neither is traced."""

    def test_the_second_of_two_concurrent_acknowledged_loans_is_traced(
        self, client, admin, member, make_book, db, monkeypatch
    ):
        library_mode(db)
        res = client.put(
            "/api/loans/circulation/rule", json=_terms(max_concurrent_loans=1), headers=admin["headers"]
        )
        assert res.status_code == 200, res.text
        books = [make_book(admin["headers"])["id"] for _ in range(2)]
        counted = lending.open_loans_held_by
        both_counted = threading.Barrier(2, timeout=2)

        def count_then_wait(*args, **kwargs) -> int:
            held = counted(*args, **kwargs)
            with contextlib.suppress(threading.BrokenBarrierError):
                both_counted.wait()
            return held

        monkeypatch.setattr(lending, "open_loans_held_by", count_then_wait)

        def one(book_id: int) -> int:
            with Session(bind=engine, autoflush=False) as session:
                user = session.get(User, admin["user"]["id"])
                assert user is not None
                payload = LoanCreate(
                    book_id=book_id, loaned_to_user_id=member["user"]["id"], acknowledge_limit=True
                )
                try:
                    loans_module.create_loan(payload, session, user)
                except HTTPException as refused:
                    return refused.status_code
                return 201

        with ThreadPoolExecutor(2) as pool:
            answers = list(pool.map(one, books))

        assert answers == [201, 201]
        traces = [loan.lent_past_limit_by_user_id for loan in db.query(Loan).order_by(Loan.id)]
        assert traces == [None, admin["user"]["id"]]


class TestAnAdminLendsPastTheLimit:
    """Ticket 841 phase 3: `acknowledge_limit` passes the loan limit for an admin
    alone, and the loan keeps who passed it in `lent_past_limit_by_user_id`."""

    @pytest.fixture
    def limit_of_one(self, client, admin, db) -> None:
        library_mode(db)
        res = client.put(
            "/api/loans/circulation/rule", json=_terms(max_concurrent_loans=1), headers=admin["headers"]
        )
        assert res.status_code == 200, res.text

    @staticmethod
    def _to_patron(client, admin, make_book, patron, **extra):
        body = {"book_id": make_book(admin["headers"])["id"], "loaned_to_patron_id": patron["id"]} | extra
        return client.post("/api/loans", json=body, headers=admin["headers"])

    @staticmethod
    def _to_member(client, lender, make_book, member, **extra):
        body = {"book_id": make_book(lender["headers"])["id"], "loaned_to_user_id": member["user"]["id"]}
        return client.post("/api/loans", json=body | extra, headers=lender["headers"])

    def test_an_admin_lends_past_the_limit_and_the_trace_names_them(
        self, client, admin, make_book, db, limit_of_one
    ):
        patron = _a_patron(client, admin)
        assert self._to_patron(client, admin, make_book, patron).status_code == 201
        res = self._to_patron(client, admin, make_book, patron, acknowledge_limit=True)
        assert res.status_code == 201, res.text
        assert db.get(Loan, res.json()["id"]).lent_past_limit_by_user_id == admin["user"]["id"]
        assert res.json()["past_limit_by"]["id"] == admin["user"]["id"]

    def test_the_desk_lends_past_the_limit_with_the_trace(self, client, admin, make_book, db, limit_of_one):
        patron = _a_patron(client, admin)
        answers = [
            client.post(
                f"{DESK}/checkout",
                json={
                    "book_id": make_book(admin["headers"])["id"],
                    "card_number": patron["card_number"],
                    "acknowledge_limit": True,
                },
                headers=admin["headers"],
            ).status_code
            for _ in range(2)
        ]
        assert answers == [200, 200]
        traces = [loan.lent_past_limit_by_user_id for loan in db.query(Loan).order_by(Loan.id)]
        assert traces == [None, admin["user"]["id"]]

    def test_an_acknowledge_within_the_limit_leaves_no_trace(
        self, client, admin, make_book, db, limit_of_one
    ):
        res = self._to_patron(client, admin, make_book, _a_patron(client, admin), acknowledge_limit=True)
        assert res.status_code == 201, res.text
        assert db.get(Loan, res.json()["id"]).lent_past_limit_by_user_id is None

    def test_a_members_acknowledge_is_403_within_the_limit_too(self, client, member, make_book, limit_of_one):
        body = {"book_id": make_book(member["headers"])["id"], "loaned_to_name": "a friend"}
        res = client.post("/api/loans", json=body | {"acknowledge_limit": True}, headers=member["headers"])
        assert res.status_code == 403

    def test_a_member_cannot_pass_their_own_limit(self, client, member, make_book, db, limit_of_one):
        assert self._to_member(client, member, make_book, member).status_code == 201
        refused = self._to_member(client, member, make_book, member)
        acknowledged = self._to_member(client, member, make_book, member, acknowledge_limit=True)
        assert (refused.status_code, acknowledged.status_code) == (409, 403)
        assert db.query(Loan).count() == 1

    def test_an_admin_lends_a_member_past_the_members_limit(
        self, client, admin, member, make_book, limit_of_one
    ):
        assert self._to_member(client, admin, make_book, member).status_code == 201
        res = self._to_member(client, admin, make_book, member, acknowledge_limit=True)
        assert (res.status_code, res.json()["past_limit_by"]["id"]) == (201, admin["user"]["id"])

    def test_a_loan_lent_past_the_limit_renews_and_keeps_its_trace(
        self, client, admin, make_book, db, limit_of_one
    ):
        patron = _a_patron(client, admin)
        self._to_patron(client, admin, make_book, patron)
        passed = self._to_patron(client, admin, make_book, patron, acknowledge_limit=True).json()
        res = client.post(f"{DESK}/renew", json={"book_id": passed["book_id"]}, headers=admin["headers"])
        assert res.json()["outcome"] == "done", res.text
        db.expire_all()
        assert db.get(Loan, passed["id"]).lent_past_limit_by_user_id == admin["user"]["id"]

    def test_erasing_the_patron_keeps_the_trace(self, client, admin, make_book, db, limit_of_one):
        patron = _a_patron(client, admin)
        self._to_patron(client, admin, make_book, patron)
        passed = self._to_patron(client, admin, make_book, patron, acknowledge_limit=True).json()["id"]
        assert client.delete(f"/api/patrons/{patron['id']}", headers=admin["headers"]).status_code == 204
        db.expire_all()
        loan = db.get(Loan, passed)
        assert (loan.loaned_to_patron_id, loan.lent_past_limit_by_user_id) == (None, admin["user"]["id"])

    def test_a_member_reads_no_trace(self, client, admin, member, make_book, limit_of_one):
        patron = _a_patron(client, admin)
        self._to_patron(client, admin, make_book, patron)
        assert self._to_patron(client, admin, make_book, patron, acknowledge_limit=True).status_code == 201
        rows = client.get("/api/loans", headers=member["headers"]).json()["items"]
        assert [row["past_limit_by"] for row in rows] == [None, None]

    def test_the_trace_served_is_the_traces_own_user_not_the_lender(
        self, client, admin, member, make_book, db, limit_of_one
    ):
        patron = _a_patron(client, admin)
        passed = self._to_patron(client, admin, make_book, patron).json()["id"]
        db.get(Loan, passed).lent_past_limit_by_user_id = member["user"]["id"]
        db.commit()
        rows = client.get("/api/loans", headers=admin["headers"]).json()["items"]
        assert [row["past_limit_by"]["id"] for row in rows] == [member["user"]["id"]]

    def test_a_stations_acknowledge_is_403_though_enrolled_for_an_admin(
        self, client, admin, make_book, db, limit_of_one
    ):
        patron = _a_patron(client, admin)
        assert self._to_patron(client, admin, make_book, patron).status_code == 201
        book = make_book(admin["headers"])
        body = {"book_id": book["id"], "card_number": patron["card_number"], "acknowledge_limit": True}
        res = client.post(f"{DESK}/checkout", json=body, headers=_station_for(client, admin))
        assert res.status_code == 403
        assert db.query(Loan).filter(Loan.book_id == book["id"]).count() == 0

    @pytest.mark.parametrize(
        ("refusal", "answer"),
        [
            ("out", (409, loans_module.ALREADY_OUT)),
            ("withdrawn", (409, loans_module.WITHDRAWN)),
            ("card_withdrawn", (409, loans_module.CARD_WITHDRAWN)),
            ("private_at_a_station", (404, "Book not found")),
        ],
    )
    def test_the_acknowledge_passes_the_limit_and_no_other_refusal(
        self, client, admin, make_book, db, limit_of_one, refusal, answer
    ):
        patron = _a_patron(client, admin)
        assert self._to_patron(client, admin, make_book, patron).status_code == 201
        book = make_book(admin["headers"], is_private=refusal == "private_at_a_station")
        headers = admin["headers"]
        if refusal == "out":
            _lend_to_a_name(client, admin, book["id"])
        elif refusal == "withdrawn":
            db.get(Book, book["id"]).ownership = OwnershipStatus.WITHDRAWN
            db.commit()
        elif refusal == "card_withdrawn":
            client.post(f"/api/patrons/{patron['id']}/card", headers=admin["headers"])
        else:
            headers = _station_for(client, admin)
        before = db.query(Loan).count()
        if refusal == "withdrawn":
            # The desk reads a withdrawn copy as absent before `_lend`; the
            # book page's door reaches `_lend`'s own refusal.
            body = {"book_id": book["id"], "loaned_to_patron_id": patron["id"], "acknowledge_limit": True}
            res = client.post("/api/loans", json=body, headers=headers)
        else:
            body = {"book_id": book["id"], "card_number": patron["card_number"], "acknowledge_limit": True}
            res = client.post(f"{DESK}/checkout", json=body, headers=headers)
        detail = res.json()["detail"]
        assert (res.status_code, detail["code"] if isinstance(detail, dict) else detail) == answer
        assert db.query(Loan).count() == before


class TestTheMemberCategoryRoute:
    """`GET` and `PUT /api/loans/circulation/member-category`."""

    @pytest.fixture
    def staff(self, db) -> int:
        library_mode(db)
        category = PatronCategory(name="Staff", created_at=FEE_NOW)
        db.add(category)
        db.commit()
        return category.id

    def test_a_named_category_is_read_back_and_null_clears_it(self, client, admin, staff):
        named = client.put(MEMBERS, json={"category_id": staff}, headers=admin["headers"]).json()
        cleared = client.put(MEMBERS, json={"category_id": None}, headers=admin["headers"]).json()
        assert (named, cleared) == ({"category_id": staff}, {"category_id": None})
        assert client.get(MEMBERS, headers=admin["headers"]).json() == {"category_id": None}

    def test_an_unknown_category_is_a_404(self, client, admin, staff):
        res = client.put(MEMBERS, json={"category_id": staff + 1}, headers=admin["headers"])
        assert res.status_code == 404

    def test_a_retired_category_is_refused(self, client, admin, staff, db):
        db.get(PatronCategory, staff).retired_at = FEE_NOW
        db.commit()
        res = client.put(MEMBERS, json={"category_id": staff}, headers=admin["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "category_retired")

    @pytest.mark.parametrize("method", ["get", "put"])
    def test_a_member_is_a_403(self, client, member, staff, method):
        kwargs = {"json": {"category_id": None}} if method == "put" else {}
        assert getattr(client, method)(MEMBERS, headers=member["headers"], **kwargs).status_code == 403

    @pytest.mark.parametrize("method", ["get", "put"])
    def test_an_admin_in_a_household_is_a_404(self, client, admin, staff, db, method):
        kwargs = {"json": {"category_id": None}} if method == "put" else {}
        library_mode(db, False)
        assert getattr(client, method)(MEMBERS, headers=admin["headers"], **kwargs).status_code == 404


class TestTheDeskAndFeesDue:
    """The fee block at the desk (ticket 831 phase 5): checkout refuses once at
    the limit, a renewal never, and the card read names nobody."""

    @pytest.fixture
    def owing(self, client, admin, db) -> dict:
        """Fees in force, a limit of 500, and a patron charged 500 by hand."""
        for key, value in [
            (SettingKey.LIBRARY_MODE, "true"),
            (SettingKey.FEES_ENABLED, "true"),
            (SettingKey.FEE_CURRENCY, "EUR"),
            (SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna"),
            (SettingKey.FEE_BLOCK_AT_MINOR, "500"),
        ]:
            settings_store.set_value(db, key, value)
        patron = _a_patron(client, admin)
        self._charge(db, admin, patron, 500)
        return patron

    @staticmethod
    def _charge(db, admin, patron: dict, amount: int) -> None:
        by = db.get(User, admin["user"]["id"])
        fees.charge_by_hand(db, db.get(Patron, patron["id"]), amount, "Lost card", by, FEE_NOW)
        db.commit()

    @staticmethod
    def _checkout(client, headers, book, patron, **extra):
        body = {"book_id": book["id"], "card_number": patron["card_number"]} | extra
        return client.post(f"{DESK}/checkout", json=body, headers=headers)

    @staticmethod
    def _card(client, headers, card_number: str):
        return client.post(f"{DESK}/card", json={"card_number": card_number}, headers=headers)

    def test_at_the_limit_a_checkout_is_a_409_and_lends_nothing(self, client, admin, book, db, owing):
        res = self._checkout(client, admin["headers"], book, owing)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.FEES_DUE)
        assert db.query(Loan).count() == 0

    def test_the_refusal_states_no_amount(self, client, admin, book, owing):
        message = self._checkout(client, admin["headers"], book, owing).json()["detail"]["message"]
        assert not any(digit in message for digit in "0123456789")

    def test_the_acknowledged_resend_lends(self, client, admin, book, db, owing):
        res = self._checkout(client, admin["headers"], book, owing, acknowledge_fees_due=True)
        assert res.status_code == 200, res.text
        assert db.query(Loan).one().loaned_to_patron_id == owing["id"]

    def test_acknowledging_a_copy_not_for_loan_does_not_pass_the_fee_limit(self, client, admin, book, owing):
        res = self._checkout(client, admin["headers"], book, owing, acknowledge_not_lendable=True)
        assert res.json()["detail"]["code"] == loans_module.FEES_DUE

    def test_below_the_limit_a_checkout_lends(self, client, admin, book, db, owing):
        settings_store.set_value(db, SettingKey.FEE_BLOCK_AT_MINOR, "501")
        db.commit()
        assert self._checkout(client, admin["headers"], book, owing).status_code == 200

    def test_with_no_limit_a_checkout_is_never_refused(self, client, admin, book, db, owing):
        settings_store.set_value(db, SettingKey.FEE_BLOCK_AT_MINOR, "")
        db.commit()
        self._charge(db, admin, owing, 100_000)
        assert self._checkout(client, admin["headers"], book, owing).status_code == 200

    def test_an_open_late_loans_estimate_does_not_count_toward_the_limit(
        self, client, admin, make_book, db, owing
    ):
        """500 owed and a limit of 501: a late loan accruing 50 a day would pass it if counted."""
        late, wanted = make_book(admin["headers"]), make_book(admin["headers"])
        settings_store.set_value(db, SettingKey.FEE_BLOCK_AT_MINOR, "501")
        rule = fees.set_rule(
            db, (None, None), FeeTermsIn(amount_minor=50, per=FeePer.DAY), admin["user"]["id"], FEE_NOW
        )
        db.add(
            Loan(
                book_id=late["id"],
                loaned_to_patron_id=owing["id"],
                loaned_by_user_id=admin["user"]["id"],
                loaned_at=FEE_NOW - timedelta(days=60),
                due_at=FEE_NOW - timedelta(days=30),
                fee_rule_id=rule.id,
            )
        )
        db.commit()
        res = self._checkout(client, admin["headers"], wanted, owing)
        assert res.status_code == 200, res.text

    def test_an_admins_renewal_at_the_limit_is_never_refused(self, client, admin, book, db, owing):
        self._checkout(client, admin["headers"], book, owing, acknowledge_fees_due=True)
        self._charge(db, admin, owing, 1_000)
        res = client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=admin["headers"])
        assert res.status_code == 200, res.text
        assert db.query(Loan).one().renewals == 1

    def test_a_replaced_card_still_answers_card_withdrawn_at_the_limit(self, client, admin, book, owing):
        client.post(f"/api/patrons/{owing['id']}/card", headers=admin["headers"])
        checkout = self._checkout(client, admin["headers"], book, owing)
        read = self._card(client, admin["headers"], owing["card_number"])
        codes = [(res.status_code, res.json()["detail"]["code"]) for res in (checkout, read)]
        assert codes == [(409, loans_module.CARD_WITHDRAWN)] * 2

    def test_the_card_read_marks_fees_due_with_an_id_and_nothing_else(self, client, admin, owing):
        res = self._card(client, admin["headers"], f"{owing['card_number'].lower()}\n")
        assert res.status_code == 200, res.text
        assert res.json() == {"patron_id": owing["id"], "fees_due": True}

    def test_the_card_read_names_no_patron(self, client, admin, owing):
        body = self._card(client, admin["headers"], owing["card_number"]).text
        assert "Pat Lee" not in body
        assert owing["card_number"] not in body

    def test_a_settled_card_reads_no_fees_due(self, client, admin, db, owing):
        res = client.post(
            f"/api/patrons/{owing['id']}/payments",
            json={
                "total_minor": 500,
                "method": "cash",
                "request_key": "6a8f3c1e-1d2b-4c5e-9f00-1a2b3c4d5e6f",
            },
            headers=admin["headers"],
        )
        assert res.status_code == 201, res.text
        assert self._card(client, admin["headers"], owing["card_number"]).json()["fees_due"] is False

    def test_an_unknown_card_read_is_a_404(self, client, admin, owing):
        assert self._card(client, admin["headers"], "NOBODY").status_code == 404

    def test_a_member_in_library_mode_settles_a_card_as_the_desks_fee_panel_does(self, client, member, owing):
        """The panel's calls in order (Q231): the mark, the bill, the payment, the mark again."""
        headers = member["headers"]
        marked = self._card(client, headers, owing["card_number"]).json()
        bill = client.get(f"/api/patrons/{marked['patron_id']}/fees", headers=headers).json()
        payment = {"total_minor": bill["owed_minor"], "method": "cash", "request_key": str(uuid4())}
        paid = client.post(f"/api/patrons/{marked['patron_id']}/payments", json=payment, headers=headers)
        again = self._card(client, headers, owing["card_number"]).json()

        assert (marked, paid.status_code, again["fees_due"]) == (
            {"patron_id": owing["id"], "fees_due": True},
            201,
            False,
        )

    def test_a_member_in_a_household_may_not_read_a_card(self, client, db, member, owing):
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        db.commit()

        assert self._card(client, member["headers"], owing["card_number"]).status_code == 403

    def test_a_member_lending_by_id_at_the_limit_is_a_409_and_lends_nothing(
        self, client, db, member, book, owing
    ):
        """The book page has no acknowledgement step, so the desk is where to lend anyway."""
        res = _lend_to_patron(client, member["headers"], book["id"], owing["id"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.FEES_DUE)
        assert db.query(Loan).count() == 0

    def test_a_member_lending_by_id_below_the_limit_lends(self, client, db, member, book, owing):
        settings_store.set_value(db, SettingKey.FEE_BLOCK_AT_MINOR, "501")
        db.commit()
        res = _lend_to_patron(client, member["headers"], book["id"], owing["id"])

        assert res.status_code == 201, res.text

    def test_an_admin_lending_by_id_at_the_limit_lends(self, client, admin, book, owing):
        res = _lend_to_patron(client, admin["headers"], book["id"], owing["id"])

        assert res.status_code == 201, res.text

    def test_the_card_is_read_from_the_body_alone(self, client, admin, owing):
        res = client.post(f"{DESK}/card?card_number={owing['card_number']}", headers=admin["headers"])
        assert res.status_code == 422

    def test_a_station_may_read_a_card(self, client, admin, owing):
        res = self._card(client, _station_for(client, admin), owing["card_number"])
        assert res.json() == {"patron_id": owing["id"], "fees_due": True}

    def test_a_member_loan_and_a_typed_name_loan_still_lend_at_the_limit(
        self, client, admin, member, make_book, owing
    ):
        """The block is the desk checkout's alone, never `_lend`, which both doors share."""
        headers = admin["headers"]
        by_member, by_name = make_book(headers), make_book(headers)
        lent = [
            client.post(
                "/api/loans",
                json={"book_id": by_member["id"], "loaned_to_user_id": member["user"]["id"]},
                headers=headers,
            ),
            client.post(
                "/api/loans", json={"book_id": by_name["id"], "loaned_to_name": "Kim"}, headers=headers
            ),
        ]
        assert [res.status_code for res in lent] == [201, 201]

    def test_acknowledging_the_fee_limit_does_not_pass_a_copy_not_for_loan(
        self, client, admin, make_book, owing
    ):
        headers = admin["headers"]
        shelf = client.post("/api/collections", json={"name": "Reference"}, headers=headers).json()
        atlas = make_book(headers, title="Atlas")
        client.patch(
            f"/api/books/{atlas['id']}/collection", json={"collection_id": shelf["id"]}, headers=headers
        )
        client.put(f"/api/collections/{shelf['id']}/access", json={"access": "reserved"}, headers=headers)
        res = self._checkout(client, headers, atlas, owing, acknowledge_fees_due=True)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.NOT_LENDABLE)


CLOSED_DAYS = "/api/loans/circulation/closed-days"
#: Far enough ahead that no request's own clock reaches it.
CLOSED_DAY = datetime(2036, 12, 9, 10)
ONE_DAY = {"days": [CLOSED_DAY.date().isoformat()]}
EVERY_DAY_OPEN = {
    day: [{"opens": "09:00", "closes": "18:00"}] for day in ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
}


def _closed_on(db, *days: datetime) -> None:
    """Library mode in Vienna, open every day of the week but each of `days`."""
    library_mode(db)
    exceptions = [{"on": day.date().isoformat(), "spans": []} for day in days]
    settings_store.set_json(db, SettingKey.OPENING_HOURS, {"week": EVERY_DAY_OPEN, "exceptions": exceptions})
    settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna")
    db.commit()


def _due_on(db, loan: dict, due: datetime) -> None:
    db.get(Loan, loan["id"]).due_at = due
    db.commit()


class TestARenewalSkipsClosedDays:
    def test_a_renewal_landing_on_a_closed_day_moves_to_the_next_open_one(
        self, client, admin, loan, book, db
    ):
        _closed_on(db, CLOSED_DAY)
        _due_on(db, loan, CLOSED_DAY - timedelta(days=28))
        res = client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=admin["headers"])
        assert res.status_code == 200, res.text
        db.expire_all()
        assert db.get(Loan, loan["id"]).due_at == CLOSED_DAY + timedelta(days=1)

    def test_a_renewal_landing_on_an_open_day_stays(self, client, admin, loan, book, db):
        _closed_on(db)
        _due_on(db, loan, CLOSED_DAY - timedelta(days=28))
        client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=admin["headers"])
        db.expire_all()
        assert db.get(Loan, loan["id"]).due_at == CLOSED_DAY


class TestAnIssuedDueDateSkipsClosedDays:
    """Each door that computes a due date at issue, with the request's clock
    held so the default four weeks land on `CLOSED_DAY`."""

    @pytest.fixture
    def clock(self, monkeypatch) -> SimpleNamespace:
        held = SimpleNamespace(now=CLOSED_DAY - timedelta(days=28))
        monkeypatch.setattr(loans_module, "_now", lambda: held.now)
        return held

    @staticmethod
    def _due(db) -> datetime | None:
        db.expire_all()
        return db.query(Loan).one().due_at

    def test_a_lend_to_a_member(self, client, admin, member, book, db, clock):
        _closed_on(db, CLOSED_DAY)
        body = {"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]}
        res = client.post("/api/loans", json=body, headers=admin["headers"])
        assert res.status_code == 201, res.text
        assert self._due(db) == CLOSED_DAY + timedelta(days=1)

    def test_a_desk_checkout(self, client, admin, book, db, clock):
        _closed_on(db, CLOSED_DAY)
        patron = _a_patron(client, admin)
        body = {"book_id": book["id"], "card_number": patron["card_number"]}
        res = client.post(f"{DESK}/checkout", json=body, headers=admin["headers"])
        assert res.json()["outcome"] == "done", res.text
        assert self._due(db) == CLOSED_DAY + timedelta(days=1)

    @staticmethod
    def _approve_and_collect(client, admin, member, book: dict, request_id: int) -> None:
        """Approval puts the copy aside; the member collects it for Kim, which issues the loan."""
        res = client.post(f"/api/loans/requests/{request_id}/approve", headers=admin["headers"])
        assert res.status_code == 200, res.text
        body = {"book_id": book["id"], "loaned_to_name": "Kim"}
        res = client.post("/api/loans", json=body, headers=member["headers"])
        assert res.status_code == 201, res.text

    def test_a_collection_under_the_loan_rule(self, client, admin, member, book, db, clock):
        shelved = _on_an_approval_shelf(client, admin, book)
        asked = _ask_to_lend(client, member, shelved)
        _closed_on(db, CLOSED_DAY)
        self._approve_and_collect(client, admin, member, shelved, asked["id"])
        assert self._due(db) == CLOSED_DAY + timedelta(days=1)

    def test_a_collection_of_the_period_asked_for(self, client, admin, member, book, db, clock):
        """A week asked for, collected a week before `CLOSED_DAY`."""
        due = (clock.now + timedelta(days=7)).isoformat()
        shelved = _on_an_approval_shelf(client, admin, book)
        asked = _ask_to_lend(client, member, shelved, due_at=due)
        # `requested_at` is the database's clock, not the held one.
        row = db.get(LoanRequest, asked["id"])
        row.due_at = row.requested_at + timedelta(days=7)
        db.commit()
        _closed_on(db, CLOSED_DAY)
        clock.now = CLOSED_DAY - timedelta(days=7)
        self._approve_and_collect(client, admin, member, shelved, asked["id"])
        assert self._due(db) == CLOSED_DAY + timedelta(days=1)


class TestTheClosedDaysRoute:
    def test_an_admin_moves_the_loans_due_on_a_new_closure_and_learns_how_many(self, client, admin, loan, db):
        _closed_on(db, CLOSED_DAY)
        _due_on(db, loan, CLOSED_DAY)
        res = client.post(CLOSED_DAYS, json=ONE_DAY, headers=admin["headers"])
        assert (res.status_code, res.json()) == (200, {"moved": 1})
        db.expire_all()
        assert db.get(Loan, loan["id"]).due_at == CLOSED_DAY + timedelta(days=1)

    def test_a_second_call_moves_nothing(self, client, admin, loan, db):
        _closed_on(db, CLOSED_DAY)
        _due_on(db, loan, CLOSED_DAY)
        client.post(CLOSED_DAYS, json=ONE_DAY, headers=admin["headers"])
        assert client.post(CLOSED_DAYS, json=ONE_DAY, headers=admin["headers"]).json() == {"moved": 0}

    def test_a_member_is_refused(self, client, member, loan, db):
        _closed_on(db, CLOSED_DAY)
        _due_on(db, loan, CLOSED_DAY)
        res = client.post(CLOSED_DAYS, json=ONE_DAY, headers=member["headers"])
        assert res.status_code == 403
        assert db.get(Loan, loan["id"]).due_at == CLOSED_DAY

    def test_a_station_is_refused(self, client, admin, loan, db):
        _closed_on(db, CLOSED_DAY)
        station = _station_for(client, admin)
        _due_on(db, loan, CLOSED_DAY)
        res = client.post(CLOSED_DAYS, json=ONE_DAY, headers=station)
        assert res.status_code == 401
        assert db.get(Loan, loan["id"]).due_at == CLOSED_DAY

    def test_a_household_answers_404(self, client, admin, loan, db):
        _closed_on(db, CLOSED_DAY)
        library_mode(db, on=False)
        db.commit()
        res = client.post(CLOSED_DAYS, json=ONE_DAY, headers=admin["headers"])
        assert res.status_code == 404


class TestACopyPutAsideIsLentToItsBorrowerAlone:
    """`_lend` refuses a copy a live pickup holds for somebody else, at every
    door that lends, and closes the pickup when its own borrower takes it."""

    def test_the_loan_door_refuses_another_borrower(self, client, admin, member, book, db):
        a_pickup(db, book["id"], PickupState.READY)
        res = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        )
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "held_for_another")
        assert db.query(Loan).count() == 0

    def test_the_desk_checkout_refuses_another_card(self, client, admin, book, db):
        holder = _a_patron(client, admin, card_number="C1")
        other = _a_patron(client, admin, card_number="C2")
        a_pickup(db, book["id"], patron_id=holder["id"])
        res = client.post(
            f"{DESK}/checkout",
            json={"book_id": book["id"], "card_number": other["card_number"]},
            headers=admin["headers"],
        )
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "held_for_another")

    def test_the_refusal_names_no_borrower(self, client, admin, member, book, db):
        holder = _a_patron(client, admin, card_number="C1")
        a_pickup(db, book["id"], patron_id=holder["id"])
        res = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        )
        assert res.status_code == 409
        assert not {"Lee", "Pat", "C1"} & set(re.findall(r"\w+", res.text))

    @pytest.mark.parametrize("state", LIVE_PICKUP_STATES, ids=str)
    def test_its_own_borrower_is_lent_it_and_it_closes_as_collected(self, client, admin, book, db, state):
        holder = _a_patron(client, admin)
        held = a_pickup(db, book["id"], state, patron_id=holder["id"])
        res = client.post(
            f"{DESK}/checkout",
            json={"book_id": book["id"], "card_number": holder["card_number"]},
            headers=admin["headers"],
        )
        assert res.status_code == 200, res.text
        loan = db.query(Loan).filter(Loan.book_id == book["id"]).one()
        db.refresh(held)
        assert (held.state, held.loan_id, held.closed_by_user_id) == (
            PickupState.COLLECTED,
            loan.id,
            admin["user"]["id"],
        )
        assert held.closed_at is not None

    def test_a_pickup_past_its_date_holds_nobody_off(self, client, admin, member, book, db):
        a_pickup(db, book["id"], PickupState.READY, expires_at=a_minute_ago())
        res = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        )
        assert res.status_code == 201, res.text

    def _scan_out(self, client, admin, patron) -> dict:
        res = client.post(
            f"{DESK}/checkout",
            json={"scanned": SCANNED_ISBN, "card_number": patron["card_number"]},
            headers=admin["headers"],
        )
        assert res.status_code == 200, res.text
        return res.json()

    def test_a_scan_of_two_copies_lends_the_one_held_for_nobody(self, client, admin, make_book, db):
        patron = _a_patron(client, admin, card_number="C1")
        holder = _a_patron(client, admin, card_number="C2")
        ids = [_a_copy_of(SCANNED_ISBN, make_book(admin["headers"])["id"], db) for _ in range(2)]
        a_pickup(db, ids[0], patron_id=holder["id"])
        assert self._scan_out(client, admin, patron)["outcome"] == "done"
        assert db.query(Loan).filter(Loan.loaned_to_patron_id == patron["id"]).one().book_id == ids[1]

    def test_a_scan_of_two_copies_lends_its_own_borrower_the_held_one(self, client, admin, make_book, db):
        patron = _a_patron(client, admin)
        ids = [_a_copy_of(SCANNED_ISBN, make_book(admin["headers"])["id"], db) for _ in range(2)]
        held = a_pickup(db, ids[1], patron_id=patron["id"])
        assert self._scan_out(client, admin, patron)["outcome"] == "done"
        db.refresh(held)
        lent = db.query(Loan).filter(Loan.loaned_to_patron_id == patron["id"]).one()
        assert (lent.book_id, held.state) == (ids[1], PickupState.COLLECTED)

    def test_a_copy_not_for_loan_held_for_another_is_refused_as_held(self, client, admin, member, book, db):
        client.patch(f"/api/books/{book['id']}", json={"lending": "never"}, headers=admin["headers"])
        a_pickup(db, book["id"])
        res = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        )
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "held_for_another")


def _onto_a_reading_room_shelf(client, admin, book_id: int) -> None:
    """File the copy on a new collection marked reading room, through the routes."""
    headers = admin["headers"]
    shelf = client.post("/api/collections", json={"name": "Study"}, headers=headers).json()
    body = {"collection_id": shelf["id"]}
    filed = client.patch(f"/api/books/{book_id}/collection", json=body, headers=headers)
    assert filed.status_code == 200, filed.text
    access = {"access": "reading_room"}
    marked = client.put(f"/api/collections/{shelf['id']}/access", json=access, headers=headers)
    assert marked.status_code == 200, marked.text


class TestTheHoldsDoors:
    """`POST /api/holds`, `GET /api/holds?book_id=` and `POST /api/holds/{id}/cancel` (ticket 843)."""

    CARD = "C0004321"

    @pytest.fixture
    def out(self, client, db, admin, member, book) -> dict:
        """Library mode on, the title's one copy lent, and a patron to queue."""
        library_mode(db)
        _lend_to_a_name(client, admin, book["id"])
        return _a_patron(client, admin, self.CARD)

    @staticmethod
    def _place(client, headers, book_id: int, patron_id: int, **extra):
        return client.post(
            "/api/holds", json={"book_id": book_id, "patron_id": patron_id} | extra, headers=headers
        )

    def test_a_member_places_a_hold_with_every_copy_out(self, client, member, book, out):
        res = self._place(client, member["headers"], book["id"], out["id"])
        assert res.status_code == 201, res.text
        assert (res.json()["outcome"], res.json()["hold"]["position"]) == ("hold", 1)

    def test_a_copy_in_answers_a_pickup(self, client, db, admin, member, make_book):
        library_mode(db)
        free = make_book(admin["headers"], title="On the shelf")
        patron = _a_patron(client, admin, self.CARD)
        res = self._place(client, member["headers"], free["id"], patron["id"])
        assert res.status_code == 201, res.text
        assert res.json()["outcome"] == "pickup"
        assert db.get(Pickup, res.json()["pickup_id"]).loaned_to_patron_id == patron["id"]

    def test_a_reading_room_copy_in_answers_a_pickup_to_read_in_the_room(
        self, client, db, admin, member, make_book
    ):
        library_mode(db)
        free = make_book(admin["headers"], title="In the study")
        _onto_a_reading_room_shelf(client, admin, free["id"])
        patron = _a_patron(client, admin, self.CARD)
        res = self._place(client, member["headers"], free["id"], patron["id"])
        assert res.status_code == 201, res.text
        assert (res.json()["outcome"], res.json()["in_building"]) == ("pickup", True)

    def test_a_copy_the_caller_cannot_see_is_404(self, client, db, admin, member, make_book, out):
        hidden = make_book(admin["headers"], title="Kept", is_private=True)
        res = self._place(client, member["headers"], hidden["id"], out["id"])
        assert res.status_code == 404
        assert client.get(f"/api/holds?book_id={hidden['id']}", headers=member["headers"]).status_code == 404

    def test_a_second_place_for_one_patron_is_409_already_waiting(self, client, member, book, out):
        self._place(client, member["headers"], book["id"], out["id"])
        res = self._place(client, member["headers"], book["id"], out["id"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, lending.ALREADY_WAITING)

    def test_a_member_sending_the_override_is_403(self, client, member, book, out):
        res = self._place(client, member["headers"], book["id"], out["id"], override_limit=True)
        assert res.status_code == 403

    def test_household_mode_has_no_holds_door(self, client, db, member, book, out):
        library_mode(db, on=False)
        assert self._place(client, member["headers"], book["id"], out["id"]).status_code == 404

    def test_a_member_reads_the_cards_last_four_and_no_whole_card(self, client, member, book, out):
        self._place(client, member["headers"], book["id"], out["id"])
        [entry] = client.get(f"/api/holds?book_id={book['id']}", headers=member["headers"]).json()
        assert (entry["position"], entry["surname"]) == (1, "Lee")
        assert (entry["card_last_four"], entry["card_number"]) == ("4321", None)

    def test_an_admin_reads_the_whole_card(self, client, admin, book, out):
        self._place(client, admin["headers"], book["id"], out["id"])
        [entry] = client.get(f"/api/holds?book_id={book['id']}", headers=admin["headers"]).json()
        assert (entry["card_last_four"], entry["card_number"]) == ("4321", self.CARD)

    def test_an_admins_station_reads_only_the_cards_last_four(self, client, admin, book, out):
        self._place(client, admin["headers"], book["id"], out["id"])
        res = client.get(f"/api/holds?book_id={book['id']}", headers=_station_for(client, admin))
        [entry] = res.json()
        assert (entry["card_last_four"], entry["card_number"]) == ("4321", None)

    def test_cancel_closes_the_hold_and_empties_the_queue(self, client, member, book, out):
        hold = self._place(client, member["headers"], book["id"], out["id"]).json()["hold"]
        res = client.post(f"/api/holds/{hold['id']}/cancel", headers=member["headers"])
        assert (res.status_code, res.json()["state"], res.json()["position"]) == (200, "cancelled", None)
        assert client.get(f"/api/holds?book_id={book['id']}", headers=member["headers"]).json() == []

    def test_a_second_cancel_is_409_not_waiting(self, client, member, book, out):
        hold = self._place(client, member["headers"], book["id"], out["id"]).json()["hold"]
        client.post(f"/api/holds/{hold['id']}/cancel", headers=member["headers"])
        res = client.post(f"/api/holds/{hold['id']}/cancel", headers=member["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, lending.NOT_WAITING)

    def _dates(self, client, headers, hold_id: int, **dates):
        body = {key: value.isoformat() for key, value in dates.items()}
        return client.put(f"/api/holds/{hold_id}/dates", json=body, headers=headers)

    def test_an_admin_pauses_a_hold_and_sets_its_end_keeping_its_place(self, client, admin, book, out):
        hold = self._place(client, admin["headers"], book["id"], out["id"]).json()["hold"]
        pause, end = ((datetime.now(UTC) + timedelta(days=days)).date() for days in (3, 9))
        res = self._dates(client, admin["headers"], hold["id"], suspended_until=pause, not_wanted_after=end)
        assert res.status_code == 200, res.text
        assert (res.json()["suspended_until"], res.json()["not_wanted_after"], res.json()["position"]) == (
            pause.isoformat(),
            end.isoformat(),
            1,
        )

    def test_a_member_setting_a_holds_dates_is_403_and_nothing_changes(self, client, db, member, book, out):
        hold = self._place(client, member["headers"], book["id"], out["id"]).json()["hold"]
        later = (datetime.now(UTC) + timedelta(days=3)).date()
        res = self._dates(client, member["headers"], hold["id"], suspended_until=later)
        assert res.status_code == 403
        assert db.scalar(select(Hold.suspended_until)) is None

    def test_an_admin_is_held_to_the_patrons_bounds_on_the_dates(self, client, admin, book, out):
        hold = self._place(client, admin["headers"], book["id"], out["id"]).json()["hold"]
        today = datetime.now(UTC).date()
        past = self._dates(client, admin["headers"], hold["id"], not_wanted_after=today - timedelta(days=1))
        beyond = self._dates(
            client,
            admin["headers"],
            hold["id"],
            suspended_until=today + timedelta(days=4),
            not_wanted_after=today + timedelta(days=2),
        )
        assert [(res.status_code, res.json()["detail"]["code"]) for res in (past, beyond)] == [
            (409, lending.DATE_PAST),
            (409, lending.PAUSE_AFTER_END),
        ]

    def test_an_admin_setting_the_dates_of_a_closed_hold_is_409_not_waiting(self, client, admin, book, out):
        hold = self._place(client, admin["headers"], book["id"], out["id"]).json()["hold"]
        client.post(f"/api/holds/{hold['id']}/cancel", headers=admin["headers"])
        res = self._dates(client, admin["headers"], hold["id"], suspended_until=datetime.now(UTC).date())
        assert (res.status_code, res.json()["detail"]["code"]) == (409, lending.NOT_WAITING)

    def test_an_admin_setting_the_dates_of_an_unknown_hold_is_the_routes_own_404(self, client, admin, out):
        # The body tells this route's 404 from a path no route answers.
        res = self._dates(client, admin["headers"], 999_999, suspended_until=datetime.now(UTC).date())
        assert (res.status_code, res.json()) == (404, {"detail": "Hold not found"})

    def test_an_admin_pausing_a_hold_past_the_cap_is_422_and_nothing_changes(
        self, client, db, admin, book, out
    ):
        settings_store.set_value(db, SettingKey.HOLD_PAUSE_MAX_DAYS, "10")
        db.commit()
        hold = self._place(client, admin["headers"], book["id"], out["id"]).json()["hold"]
        later = (datetime.now(UTC) + timedelta(days=11)).date()
        res = self._dates(client, admin["headers"], hold["id"], suspended_until=later)
        assert (res.status_code, [entry["type"] for entry in res.json()["detail"]]) == (
            422,
            [lending.PAUSE_TOO_LONG],
        )
        assert db.scalar(select(Hold.suspended_until)) is None

    def test_a_copy_another_patron_took_meanwhile_is_409_lost_race(
        self, client, db, admin, member, make_book, monkeypatch
    ):
        """The pickup index refuses the second patron's pickup, as when the
        first commits between the second's read and its write: the second
        waits for nothing, so `already_waiting` would be false."""
        library_mode(db)
        free = make_book(admin["headers"], title="On the shelf")
        first = self._place(client, member["headers"], free["id"], _a_patron(client, admin, "C1")["id"])
        assert first.json()["outcome"] == "pickup", first.text
        monkeypatch.setattr(lending, "unavailable_on", lambda *_: set())
        res = self._place(client, member["headers"], free["id"], _a_patron(client, admin, "C2")["id"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, lending.LOST_RACE)


class TestTheHoldLimitAtTheDesk:
    """`max_open_requests` at the desk door, and the admin's override (Q145)."""

    @pytest.fixture
    def full(self, client, db, admin, book) -> tuple[int, int]:
        """A patron at a limit of one with a waiting hold, and a second title all out."""
        library_mode(db)
        client.put("/api/loans/circulation/rule", json=_terms(max_open_requests=1), headers=admin["headers"])
        patron = _a_patron(client, admin)["id"]
        _lend_to_a_name(client, admin, book["id"])
        first = client.post(
            "/api/holds", json={"book_id": book["id"], "patron_id": patron}, headers=admin["headers"]
        )
        assert first.status_code == 201, first.text
        return patron, book["id"]

    def _second(self, client, admin, make_book) -> int:
        other = make_book(admin["headers"], title="Also out")
        _lend_to_a_name(client, admin, other["id"], "Ann")
        return other["id"]

    def test_a_place_past_the_limit_is_409_request_limit(self, client, admin, member, make_book, full):
        patron, _ = full
        book_id = self._second(client, admin, make_book)
        res = client.post(
            "/api/holds", json={"book_id": book_id, "patron_id": patron}, headers=member["headers"]
        )
        assert (res.status_code, res.json()["detail"]["code"]) == (409, lending.REQUEST_LIMIT)

    def test_a_place_refused_at_the_limit_is_counted_at_the_desk_and_writes_no_hold(
        self, client, db, admin, member, make_book, full
    ):
        patron, _ = full
        book_id = self._second(client, admin, make_book)
        client.post("/api/holds", json={"book_id": book_id, "patron_id": patron}, headers=member["headers"])
        limit_hits = db.query(TallyMonth).filter_by(measure="request_limit_hit")
        hits = [(row.detail, row.value) for row in limit_hits]
        assert (hits, db.query(Hold).count()) == ([("desk", 1)], 1)

    def test_an_admins_override_places_it_and_stores_who(self, client, db, admin, make_book, full):
        from models import Hold

        patron, _ = full
        book_id = self._second(client, admin, make_book)
        body = {"book_id": book_id, "patron_id": patron, "override_limit": True}
        res = client.post("/api/holds", json=body, headers=admin["headers"])
        assert res.status_code == 201, res.text
        assert db.get(Hold, res.json()["hold"]["id"]).over_limit_by_user_id == admin["user"]["id"]

    def test_with_no_rule_stored_the_desk_holds_a_patron_to_the_patron_doors_five(
        self, client, db, admin, member, make_book
    ):
        """The desk reads `circulation.request_limit`, as the patron's own door does."""
        library_mode(db)
        patron = _a_patron(client, admin)["id"]
        for index in range(5):
            a_pickup(db, make_book(admin["headers"], title=f"Held {index}")["id"], patron_id=patron)
        book_id = self._second(client, admin, make_book)
        res = client.post(
            "/api/holds", json={"book_id": book_id, "patron_id": patron}, headers=member["headers"]
        )
        assert (res.status_code, res.json()["detail"]["code"]) == (409, lending.REQUEST_LIMIT)


class TestAnApprovalAtTheRequestLimit:
    """An admin's approval files a patron's pickup past their request limit
    with the admin's trace, as the desk's override does (Q145)."""

    def _approve_for_a_patron_holding(self, client, db, admin, member, make_book, held: int) -> Pickup:
        """Approve a member's request naming a patron at a limit of one who holds `held` pickups."""
        library_mode(db)
        client.put("/api/loans/circulation/rule", json=_terms(max_open_requests=1), headers=admin["headers"])
        patron = _a_patron(client, admin)["id"]
        for index in range(held):
            a_pickup(db, make_book(admin["headers"], title=f"Held {index}")["id"], patron_id=patron)
        shelved = _on_an_approval_shelf(client, admin, make_book(admin["headers"], title="Asked"))
        asked = _ask_to_lend(client, member, shelved, loaned_to_name=None, loaned_to_patron_id=patron)
        res = client.post(f"/api/loans/requests/{asked['id']}/approve", headers=admin["headers"])
        assert res.status_code == 200, res.text
        db.expire_all()
        return db.scalars(select(Pickup).where(Pickup.loan_request_id == asked["id"])).one()

    def test_an_approval_at_the_limit_stores_the_approving_admin(self, client, db, admin, member, make_book):
        filed = self._approve_for_a_patron_holding(client, db, admin, member, make_book, held=1)
        assert filed.over_limit_by_user_id == admin["user"]["id"]

    def test_an_approval_under_the_limit_stores_no_trace(self, client, db, admin, member, make_book):
        filed = self._approve_for_a_patron_holding(client, db, admin, member, make_book, held=0)
        assert filed.over_limit_by_user_id is None


#: The measures a loan verb counts; a fixture also counts a copy added and a patron enrolled.
_LOAN_MEASURES = frozenset(
    {
        tallies.Measure.ISSUED,
        tallies.Measure.RENEWED,
        tallies.Measure.RENEW_REFUSED,
        tallies.Measure.RETURNED,
        tallies.Measure.RETURNED_LATE,
        tallies.Measure.LOAN_DAYS,
    }
)


class TestEachLoanEventIsCounted:
    """Analytics phase A2, owner Q212 A: each route that issues, renews or
    takes back a loan counts it in the event's transaction, an issue under the
    door it came through."""

    @staticmethod
    def _counted(db) -> list[tuple[str, str, str]]:
        """The loan rows only: the fixtures' copies count as added, their patrons as enrolled."""
        db.expire_all()
        return sorted(
            (row.measure, row.door, row.detail)
            for row in db.query(TallyMonth)
            if row.measure in _LOAN_MEASURES
        )

    def test_a_lend_on_the_book_page_counts_at_the_book_page(self, loan, db):
        assert self._counted(db) == [("issued", "book_page", "")]

    def test_a_checkout_counts_at_the_desk(self, client, admin, book, db):
        patron = _a_patron(client, admin)
        res = client.post(
            f"{DESK}/checkout",
            json={"book_id": book["id"], "card_number": patron["card_number"]},
            headers=admin["headers"],
        )
        assert res.status_code == 200, res.text
        assert self._counted(db) == [("issued", "desk", "")]

    def test_a_checkout_at_a_station_counts_at_the_station(self, client, admin, book, db):
        library_mode(db)
        patron = _a_patron(client, admin)
        res = client.post(
            f"{DESK}/checkout",
            json={"book_id": book["id"], "card_number": patron["card_number"]},
            headers=_station_for(client, admin),
        )
        assert res.status_code == 200, res.text
        assert self._counted(db) == [("issued", "station", "")]

    def test_an_approval_issues_nothing_until_its_pickup_is_collected(
        self, client, admin, member, make_book, db
    ):
        asked = _ask_to_lend(
            client, member, _on_an_approval_shelf(client, admin, make_book(admin["headers"]))
        )
        res = client.post(f"/api/loans/requests/{asked['id']}/approve", headers=admin["headers"])
        assert res.status_code == 200, res.text
        assert self._counted(db) == []

    def test_a_return_counts_the_return_and_its_days(self, client, admin, loan, db):
        res = client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])
        assert res.status_code == 200, res.text
        assert [measure for measure, _, _ in self._counted(db)] == ["issued", "loan_days", "returned"]

    def test_a_return_on_the_loan_counts_at_the_book_page(self, client, admin, loan, db):
        res = client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])
        assert res.status_code == 200, res.text
        assert ("returned", "book_page", "") in self._counted(db)

    def test_a_desk_return_counts_the_return_at_the_desk(self, client, admin, loan, book, db):
        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])
        assert res.status_code == 200, res.text
        assert ("returned", "desk", "") in self._counted(db)

    def test_a_return_at_a_station_counts_at_that_station(self, client, admin, loan, book, db):
        library_mode(db)
        headers = _station_for(client, admin)
        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=headers)
        assert res.status_code == 200, res.text
        db.expire_all()
        returned = db.query(TallyMonth).filter(TallyMonth.measure == "returned").one()
        assert (returned.door, returned.station_id) == ("station", db.query(Station.id).scalar())

    def test_a_renewal_counts_a_renewal_at_the_desk(self, client, admin, loan, book, db):
        res = client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=admin["headers"])
        assert res.status_code == 200, res.text
        assert ("renewed", "desk", "") in self._counted(db)

    def test_a_loan_at_a_station_counts_at_that_station(self, client, admin, book, db):
        library_mode(db)
        patron = _a_patron(client, admin)
        res = client.post(
            f"{DESK}/checkout",
            json={"book_id": book["id"], "card_number": patron["card_number"]},
            headers=_station_for(client, admin),
        )
        assert res.status_code == 200, res.text
        assert self._at(db, "issued") == ("station", db.query(Station.id).scalar())

    def test_a_renewal_at_a_station_counts_at_that_station(self, client, admin, loan, book, db):
        library_mode(db)
        headers = _station_for(client, admin)
        res = client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=headers)
        assert res.status_code == 200, res.text
        assert self._at(db, "renewed") == ("station", db.query(Station.id).scalar())

    @staticmethod
    def _at(db, measure: str) -> tuple[str, int]:
        """The door and station of the one month row counting `measure`."""
        db.expire_all()
        row = db.query(TallyMonth).filter(TallyMonth.measure == measure).one()
        return row.door, row.station_id

    def test_a_refused_renewal_keeps_its_count_under_the_reason_and_renews_nothing(
        self, client, admin, loan, book, db
    ):
        client.put("/api/loans/circulation/rule", json=_terms(renewals_allowed=0), headers=admin["headers"])
        res = client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=admin["headers"])
        assert res.status_code == 409
        assert ("renew_refused", "", "renewals_exhausted") in self._counted(db)
        assert db.get(Loan, loan["id"]).renewals == 0


class TestEachRequestEventIsCounted:
    """Analytics phase A2: a request is counted as filed, then as approved,
    declined or cancelled, and an admin's decision adds its wait."""

    @staticmethod
    def _counted(db) -> list[str]:
        db.expire_all()
        return sorted(
            row.measure for row in db.query(TallyMonth) if row.measure.startswith(("request", "decision"))
        )

    def _asked(self, client, admin, member, make_book) -> dict:
        return _ask_to_lend(client, member, _on_an_approval_shelf(client, admin, make_book(admin["headers"])))

    def test_a_request_filed_is_counted(self, client, admin, member, make_book, db):
        self._asked(client, admin, member, make_book)

        assert self._counted(db) == ["request_filed"]

    def test_an_approval_counts_the_approval_and_the_wait(self, client, admin, member, make_book, db):
        asked = self._asked(client, admin, member, make_book)

        res = client.post(f"/api/loans/requests/{asked['id']}/approve", headers=admin["headers"])

        assert res.status_code == 200, res.text
        assert self._counted(db) == ["decision_minutes", "request_approved", "request_filed"]

    def test_an_approval_the_lend_refuses_counts_nothing_but_the_filing(
        self, client, admin, member, make_book, db
    ):
        """The lend's refusals run before the approval is counted, so a refused one counts nothing."""
        asked = self._asked(client, admin, member, make_book)
        client.patch(f"/api/books/{asked['book_id']}", json={"lending": "never"}, headers=admin["headers"])

        res = client.post(f"/api/loans/requests/{asked['id']}/approve", headers=admin["headers"])

        assert res.status_code == 409, res.text
        assert self._counted(db) == ["request_filed"]

    def test_a_decline_counts_the_decline_and_the_wait(self, client, admin, member, make_book, db):
        asked = self._asked(client, admin, member, make_book)

        res = client.post(f"/api/loans/requests/{asked['id']}/decline", headers=admin["headers"])

        assert res.status_code == 200, res.text
        assert self._counted(db) == ["decision_minutes", "request_declined", "request_filed"]

    def test_a_cancel_counts_the_cancel_and_no_wait(self, client, admin, member, make_book, db):
        asked = self._asked(client, admin, member, make_book)

        res = client.post(f"/api/loans/requests/{asked['id']}/cancel", headers=member["headers"])

        assert res.status_code == 200, res.text
        assert self._counted(db) == ["request_cancelled", "request_filed"]


class TestCaptureAtTheDoors:
    """A copy coming in meets the queue at the doors that take it in (ticket 843, design section 2)."""

    CARD = "C0004321"

    @pytest.fixture
    def queued(self, client, db, admin, book) -> tuple[int, int]:
        """The title's one copy lent to a name, then two patrons placed in its queue; the two ids."""
        library_mode(db)
        client.put("/api/loans/circulation/rule", json=_terms(), headers=admin["headers"])
        _lend_to_a_name(client, admin, book["id"])
        ids = []
        for card in (self.CARD, "C0008765"):
            patron = _a_patron(client, admin, card)
            body = {"book_id": book["id"], "patron_id": patron["id"]}
            assert client.post("/api/holds", json=body, headers=admin["headers"]).status_code == 201
            ids.append(patron["id"])
        return ids[0], ids[1]

    @staticmethod
    def _holds(db) -> dict:
        from models import Hold

        db.expire_all()
        return {hold.patron_id: hold for hold in db.query(Hold)}

    def test_a_desk_return_holds_the_copy_for_the_first_in_line_and_files_none_for_the_second(
        self, client, db, member, book, queued
    ):
        from enums import HoldState, PickupSource

        first, second = queued
        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=member["headers"])
        assert res.status_code == 200, res.text
        [pickup] = db.query(Pickup).all()
        assert (pickup.loaned_to_patron_id, pickup.source, pickup.state) == (
            first,
            PickupSource.HOLD,
            PickupState.REQUESTED,
        )
        holds = self._holds(db)
        assert (holds[first].state, holds[second].state) == (HoldState.FILLED, HoldState.WAITING)
        assert res.json()["outcome"] == "held"

    def test_the_desk_answer_names_surname_and_initial_and_no_card_digit(
        self, client, db, member, book, queued
    ):
        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=member["headers"])
        [pickup] = db.query(Pickup).all()
        assert res.json()["held"] == {
            "pickup_id": pickup.id,
            "surname": "Lee",
            "initial": "P",
            "in_building": False,
        }
        assert not re.search(r"4321|8765|Pat\b", res.text)

    def test_a_reading_room_copy_held_at_the_desk_is_said_to_be_read_in_the_room(
        self, client, admin, member, book, queued
    ):
        _onto_a_reading_room_shelf(client, admin, book["id"])
        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=member["headers"])
        assert (res.json()["outcome"], res.json()["held"]["in_building"]) == ("held", True)

    def test_a_return_nobody_waits_for_is_done_and_holds_nothing(self, client, db, admin, member, book):
        library_mode(db)
        _lend_to_a_name(client, admin, book["id"])
        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=member["headers"])
        assert (res.json()["outcome"], res.json()["held"]) == ("done", None)

    def test_the_loans_page_return_puts_the_copy_aside_for_the_first_in_line(
        self, client, db, member, book, queued
    ):
        loan = db.query(Loan).filter(Loan.book_id == book["id"]).one()
        res = client.put(f"/api/loans/{loan.id}/return", headers=member["headers"])
        assert res.status_code == 200, res.text
        assert [row.loaned_to_patron_id for row in db.query(Pickup)] == [queued[0]]

    def test_the_loans_page_return_says_the_copy_is_held(self, client, db, member, book, queued):
        loan = db.query(Loan).filter(Loan.book_id == book["id"]).one()
        res = client.put(f"/api/loans/{loan.id}/return", headers=member["headers"])
        assert (res.status_code, res.json()["held"]) == (200, True)

    def test_the_loans_page_return_nobody_waits_for_says_not_held(self, client, db, admin, member, book):
        library_mode(db)
        _lend_to_a_name(client, admin, book["id"])
        loan = db.query(Loan).filter(Loan.book_id == book["id"]).one()
        res = client.put(f"/api/loans/{loan.id}/return", headers=member["headers"])
        assert (res.status_code, res.json()["held"]) == (200, False)

    def test_a_lost_copy_found_at_the_desk_is_held_for_the_first_in_line(
        self, client, db, admin, member, book, queued
    ):
        loan = db.query(Loan).filter(Loan.book_id == book["id"]).one()
        assert client.post(f"/api/loans/{loan.id}/lost", headers=admin["headers"]).status_code == 200
        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=member["headers"])
        assert (res.json()["outcome"], res.json()["held"]["surname"]) == ("held", "Lee")
        assert _uses(db) == 0

    def test_a_return_scan_of_a_copy_on_the_shelf_a_patron_waits_for_holds_it_and_counts_the_use(
        self, client, db, admin, member, book, queued
    ):
        # Catalogued after the holds were placed, so it sits on the shelf while they wait.
        twin = Book(instance_id=db.get(Book, book["id"]).instance_id, added_by_user_id=admin["user"]["id"])
        db.add(twin)
        db.commit()
        res = client.post(f"{DESK}/return", json={"book_id": twin.id}, headers=member["headers"])
        assert (res.json()["outcome"], res.json()["held"]["surname"]) == ("held", "Lee"), res.text
        assert [(row.book_id, row.loaned_to_patron_id) for row in db.query(Pickup)] == [(twin.id, queued[0])]
        assert _uses(db) == 1

    def test_a_desk_renewal_is_409_wanted_while_a_patron_waits(self, client, admin, book, queued):
        res = client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=admin["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "wanted")
        assert "Lee" not in res.text

    def test_a_desk_renewal_is_allowed_while_every_waiting_hold_is_suspended(
        self, client, db, admin, book, queued
    ):
        later = (datetime.now(UTC) + timedelta(days=3)).date()
        for hold in self._holds(db).values():
            hold.suspended_until = later
        db.commit()
        res = client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=admin["headers"])
        assert (res.status_code, res.json()["outcome"]) == (200, "done")

    @pytest.fixture
    def new_copy(self, db, admin, book, queued) -> int:
        """A second copy of the held title, catalogued while the first is out."""
        twin = Book(instance_id=db.get(Book, book["id"]).instance_id, added_by_user_id=admin["user"]["id"])
        db.add(twin)
        db.commit()
        return twin.id

    def test_fill_puts_a_new_copy_aside_once(self, client, db, member, queued, new_copy):
        first, _ = queued
        hold = self._holds(db)[first]
        res = client.post(f"/api/holds/{hold.id}/fill", headers=member["headers"])
        assert res.status_code == 200, res.text
        assert (res.json()["surname"], res.json()["initial"]) == ("Lee", "P")
        assert not re.search(r"4321|8765", res.text)
        again = client.post(f"/api/holds/{hold.id}/fill", headers=member["headers"])
        assert (again.status_code, again.json()["detail"]["code"]) == (409, lending.NOT_WAITING)
        assert [(row.book_id, row.loaned_to_patron_id) for row in db.query(Pickup)] == [(new_copy, first)]

    def test_fill_of_an_unknown_hold_is_404(self, client, member, queued):
        assert client.post("/api/holds/999999/fill", headers=member["headers"]).status_code == 404

    def test_trashing_a_copy_in_captures_nothing(self, client, db, admin, queued, new_copy):
        assert client.delete(f"/api/books/{new_copy}", headers=admin["headers"]).status_code == 204
        assert db.query(Pickup).count() == 0
        at = datetime.now(UTC).replace(tzinfo=None)
        assert lending.fillable_holds(db, at, library_today=at.date()) == []

    def test_merging_a_copy_in_captures_nothing(self, client, db, admin, make_book, queued, new_copy):
        other = make_book(admin["headers"], title="Another")
        body = {"book_ids": [new_copy, other["id"]], "keep_id": new_copy}
        res = client.post("/api/books/merge", json=body, headers=admin["headers"])
        assert res.status_code == 200, res.text
        assert db.query(Pickup).count() == 0

    def test_a_patron_lent_a_copy_while_waiting_leaves_the_queue_so_the_next_return_goes_behind(
        self, client, db, admin, member, book, queued, new_copy
    ):
        from enums import HoldState

        first, second = queued
        body = {"book_id": new_copy, "loaned_to_patron_id": first}
        assert client.post("/api/loans", json=body, headers=admin["headers"]).status_code == 201
        hold = self._holds(db)[first]
        assert (hold.state, hold.closed_by_user_id, hold.pickup_id) == (
            HoldState.FILLED,
            admin["user"]["id"],
            None,
        )
        client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=member["headers"])
        assert [row.loaned_to_patron_id for row in db.query(Pickup)] == [second]


#: A Monday the `_closed_on` library is open, 11:00 in Vienna (UTC+1), so the
#: day's closing at 18:00 there is 17:00 UTC.
READING_DAY = datetime(2036, 12, 8, 10)
READING_DAY_CLOSES = datetime(2036, 12, 8, 17)


class TestACopyOnAReadingRoomShelf:
    """Ticket 848 phase 3: a copy on a reading room shelf is lent for the day,
    due at the day's closing, at every door, and is never renewed, charged,
    mailed to its patron or moved off a closed day (owner, Q195 to Q197)."""

    @pytest.fixture
    def clock(self, monkeypatch) -> SimpleNamespace:
        held = SimpleNamespace(now=READING_DAY)
        monkeypatch.setattr(loans_module, "_now", lambda: held.now)
        return held

    @pytest.fixture
    def shelf(self, client, admin, book, db) -> dict:
        _closed_on(db)
        headers = admin["headers"]
        shelf = client.post("/api/collections", json={"name": "Study"}, headers=headers).json()
        client.patch(
            f"/api/books/{book['id']}/collection", json={"collection_id": shelf["id"]}, headers=headers
        )
        res = client.put(
            f"/api/collections/{shelf['id']}/access", json={"access": "reading_room"}, headers=headers
        )
        assert res.status_code == 200, res.text
        return shelf

    @staticmethod
    def _to_member(client, admin, member, book, **extra):
        body = {"book_id": book["id"], "loaned_to_user_id": member["user"]["id"], **extra}
        return client.post("/api/loans", json=body, headers=admin["headers"])

    @staticmethod
    def _checkout(client, headers, book, patron) -> dict:
        body = {"book_id": book["id"], "card_number": patron["card_number"]}
        res = client.post(f"{DESK}/checkout", json=body, headers=headers)
        assert res.status_code == 200, res.text
        return res.json()

    @staticmethod
    def _loan(db) -> Loan:
        db.expire_all()
        return db.query(Loan).one()

    def test_a_lend_is_for_the_day_and_due_at_closing(self, client, admin, member, book, db, clock, shelf):
        res = self._to_member(client, admin, member, book)
        assert res.status_code == 201, res.text
        assert res.json()["in_building"] is True
        assert (self._loan(db).due_at, self._loan(db).in_building) == (READING_DAY_CLOSES, True)

    def test_a_lend_from_an_open_shelf_is_not_in_the_building(self, client, admin, member, book, clock):
        res = self._to_member(client, admin, member, book)
        assert res.json()["in_building"] is False

    @staticmethod
    def _issues_counted(db) -> dict[str, int]:
        db.expire_all()
        measures = {tallies.Measure.ISSUED.value, tallies.Measure.READING_ROOM_ISSUED.value}
        return {row.measure: row.value for row in db.query(TallyMonth) if row.measure in measures}

    def test_a_lend_counts_an_issue_and_a_reading_room_issue(
        self, client, admin, member, book, db, clock, shelf
    ):
        self._to_member(client, admin, member, book)
        assert self._issues_counted(db) == {"issued": 1, "reading_room_issued": 1}

    def test_a_lend_from_an_open_shelf_counts_no_reading_room_issue(
        self, client, admin, member, book, db, clock
    ):
        self._to_member(client, admin, member, book)
        assert self._issues_counted(db) == {"issued": 1}

    def test_a_typed_due_date_is_refused_with_a_422(self, client, admin, member, book, db, clock, shelf):
        later = (READING_DAY + timedelta(days=7)).isoformat()
        res = self._to_member(client, admin, member, book, due_at=later)
        assert res.status_code == 422, res.text
        assert res.json()["detail"][0]["type"] == loans_module.READING_ROOM_DUE
        assert db.query(Loan).count() == 0

    def test_a_station_lends_it_for_the_day(self, client, admin, book, db, clock, shelf):
        result = self._checkout(client, _station_for(client, admin), book, _a_patron(client, admin))
        assert (result["outcome"], result["copies"][0]["in_building"]) == ("done", True)
        assert self._loan(db).due_at == READING_DAY_CLOSES

    def test_the_shelfs_loan_terms_are_never_read_for_it(self, client, admin, book, db, clock, shelf):
        terms = {"loan_period_days": 7, "renewals_allowed": 3}
        res = client.put(
            f"/api/loans/circulation/collections/{shelf['id']}", json=terms, headers=admin["headers"]
        )
        assert res.status_code == 200, res.text
        self._checkout(client, admin["headers"], book, _a_patron(client, admin))
        assert self._loan(db).due_at == READING_DAY_CLOSES

    def test_a_renewal_is_refused_with_its_own_code(self, client, admin, member, book, db, clock, shelf):
        self._to_member(client, admin, member, book)
        res = client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=admin["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, lending.READING_ROOM)
        assert (self._loan(db).due_at, self._loan(db).renewals) == (READING_DAY_CLOSES, 0)

    def test_marking_the_shelf_open_later_leaves_the_loan_unrenewable(
        self, client, admin, member, book, clock, shelf
    ):
        self._to_member(client, admin, member, book)
        headers = admin["headers"]
        client.put(f"/api/collections/{shelf['id']}/access", json={"access": "open"}, headers=headers)
        res = client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=headers)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, lending.READING_ROOM)

    def test_on_a_closed_day_it_is_due_at_the_last_minute_and_not_moved(
        self, client, admin, member, book, db, clock, shelf
    ):
        _closed_on(db, READING_DAY)
        self._to_member(client, admin, member, book)
        assert self._loan(db).due_at == datetime(2036, 12, 8, 22, 59)

    def test_moving_loans_off_the_closure_leaves_it(self, client, admin, member, book, db, clock, shelf):
        _closed_on(db, READING_DAY)
        self._to_member(client, admin, member, book)
        res = client.post(
            CLOSED_DAYS, json={"days": [READING_DAY.date().isoformat()]}, headers=admin["headers"]
        )
        assert (res.status_code, res.json()) == (200, {"moved": 0})
        assert self._loan(db).due_at == datetime(2036, 12, 8, 22, 59)

    def test_no_fee_rule_is_stamped_and_a_late_return_writes_no_fee(
        self, client, admin, book, db, clock, shelf
    ):
        settings_store.set_value(db, SettingKey.FEES_ENABLED, "true")
        settings_store.set_value(db, SettingKey.FEE_CURRENCY, "EUR")
        fees.set_rule(
            db, (None, None), FeeTermsIn(amount_minor=50, per=FeePer.DAY), admin["user"]["id"], clock.now
        )
        db.commit()
        self._checkout(client, admin["headers"], book, _a_patron(client, admin))
        assert self._loan(db).fee_rule_id is None

        clock.now = READING_DAY + timedelta(days=2)
        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])

        assert res.status_code == 200, res.text
        assert db.query(Fee).count() == 0

    def test_after_closing_it_is_on_the_staff_overdue_list_marked_in_the_building(
        self, client, admin, member, book, db, clock, shelf
    ):
        self._to_member(client, admin, member, book)
        self._loan(db).due_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=1)
        db.commit()
        res = client.get("/api/loans/overdue", headers=admin["headers"])
        assert [loan["in_building"] for loan in res.json()["items"]] == [True]


PICKUPS = "/api/pickups"


class TestTheFetchInbox:
    """Ticket 825 devices phase 4: the inbox's routes, in library mode, through the caller's Shelf."""

    @pytest.fixture
    def library(self, db) -> None:
        library_mode(db)
        db.commit()

    @pytest.fixture
    def patron(self, client, admin) -> dict:
        return _a_patron(client, admin, "C123456")

    @pytest.mark.parametrize("path", [PICKUPS, f"{PICKUPS}/counts", "/api/holds/fillable"])
    def test_a_household_is_a_404_the_same_call_in_a_library_is_not(self, client, admin, make_book, db, path):
        a_pickup(db, make_book(admin["headers"])["id"])
        library_mode(db, False)
        assert client.get(path, headers=admin["headers"]).status_code == 404
        library_mode(db, True)
        assert client.get(path, headers=admin["headers"]).status_code == 200

    def test_a_member_reads_the_cards_last_four_and_never_the_whole_card(
        self, client, admin, member, make_book, patron, db, library
    ):
        a_pickup(db, make_book(admin["headers"])["id"], patron_id=patron["id"])
        [entry] = client.get(PICKUPS, headers=member["headers"]).json()
        assert (entry["surname"], entry["given_names"], entry["card_last_four"], entry["card_number"]) == (
            "Lee",
            "Pat",
            "3456",
            None,
        )

    def test_an_admin_reads_the_whole_card(self, client, admin, make_book, patron, db, library):
        a_pickup(db, make_book(admin["headers"])["id"], patron_id=patron["id"])
        [entry] = client.get(PICKUPS, headers=admin["headers"]).json()
        assert entry["card_number"] == "C123456"

    def test_an_admins_station_reads_only_the_cards_last_four(
        self, client, admin, make_book, patron, db, library
    ):
        a_pickup(db, make_book(admin["headers"])["id"], patron_id=patron["id"])
        [entry] = client.get(PICKUPS, headers=_station_for(client, admin)).json()
        assert (entry["card_last_four"], entry["card_number"]) == ("3456", None)

    def test_a_members_own_request_names_the_member(self, client, admin, member, make_book, db, library):
        a_pickup(db, make_book(admin["headers"])["id"], user_id=member["user"]["id"])
        [entry] = client.get(PICKUPS, headers=admin["headers"]).json()
        assert entry["username"] == member["user"]["username"]

    def test_a_pickup_on_a_copy_the_viewer_cannot_see_is_absent_at_every_route(
        self, client, admin, member, make_book, db, library
    ):
        pickup = a_pickup(db, make_book(admin["headers"], is_private=True)["id"])
        headers = member["headers"]
        assert client.get(PICKUPS, headers=headers).json() == []
        assert client.get(f"{PICKUPS}/counts", headers=headers).json()["to_fetch"] == 0
        for verb in ("fetch", "ready", "not-found", "cancel", "put-back"):
            assert client.post(f"{PICKUPS}/{pickup.id}/{verb}", headers=headers).status_code == 404, verb

    def test_the_counter_is_read_by_surname_unless_asked_otherwise(
        self, client, admin, make_book, db, library
    ):
        zed = _a_patron(client, admin, "C2")
        db.get(Patron, zed["id"]).surname = "Zeller"
        db.commit()
        first = a_pickup(
            db, make_book(admin["headers"], location="A")["id"], PickupState.READY, patron_id=zed["id"]
        )
        second = a_pickup(db, make_book(admin["headers"], location="B")["id"], PickupState.READY)
        on_the_counter = f"{PICKUPS}?tab=on_the_counter"
        by_name = [row["id"] for row in client.get(on_the_counter, headers=admin["headers"]).json()]
        by_shelf = [
            row["id"] for row in client.get(f"{on_the_counter}&sort=shelf", headers=admin["headers"]).json()
        ]
        assert (by_name, by_shelf) == ([second.id, first.id], [first.id, second.id])

    def test_the_counts_name_each_list(self, client, admin, make_book, db, library):
        a_pickup(db, make_book(admin["headers"])["id"])
        a_pickup(db, make_book(admin["headers"])["id"], PickupState.READY)
        counts = client.get(f"{PICKUPS}/counts", headers=admin["headers"]).json()
        assert counts == {"to_fetch": 1, "on_the_counter": 1, "to_put_back": 0, "to_fill": 0}

    def test_a_second_fetch_is_refused_with_its_code(self, client, admin, make_book, db, library):
        pickup = a_pickup(db, make_book(admin["headers"])["id"])
        assert (
            client.post(f"{PICKUPS}/{pickup.id}/fetch", headers=admin["headers"]).json()["state"]
            == "fetching"
        )
        again = client.post(f"{PICKUPS}/{pickup.id}/fetch", headers=admin["headers"])
        assert (again.status_code, again.json()["detail"]["code"]) == (409, lending.NOT_TO_FETCH)

    def test_ready_dates_the_copy_and_moves_it_to_the_counter(self, client, admin, make_book, db, library):
        pickup = a_pickup(db, make_book(admin["headers"])["id"])
        body = client.post(f"{PICKUPS}/{pickup.id}/ready", headers=admin["headers"]).json()
        assert body["state"] == "ready"
        assert body["expires_at"] is not None
        assert client.get(f"{PICKUPS}/counts", headers=admin["headers"]).json()["on_the_counter"] == 1

    def test_ready_dates_the_copy_by_the_days_its_rule_names(self, client, admin, make_book, db, library):
        circulation.set_rule(db, circulation.Rule(28, 2, None, None, pickup_hold_days=2))
        db.commit()
        pickup = a_pickup(db, make_book(admin["headers"])["id"])
        body = client.post(f"{PICKUPS}/{pickup.id}/ready", headers=admin["headers"]).json()
        until = datetime.fromisoformat(body["expires_at"]).replace(tzinfo=None)
        days = (until - datetime.now(UTC).replace(tzinfo=None)).days
        assert days in (2, 3)

    def test_not_found_names_the_copy_it_passed_to(self, client, admin, make_book, patron, db, library):
        missing = make_book(admin["headers"])
        other = make_book(admin["headers"])
        db.get(Book, other["id"]).instance = db.get(Book, missing["id"]).instance
        db.commit()
        pickup = a_pickup(db, missing["id"], patron_id=patron["id"])
        body = client.post(f"{PICKUPS}/{pickup.id}/not-found", headers=admin["headers"]).json()
        assert (body["state"], body["passed_on_to_book_id"]) == ("not_found", other["id"])

    def test_a_cancelled_copy_on_the_counter_waits_to_be_put_back_once(
        self, client, admin, make_book, db, library
    ):
        pickup = a_pickup(db, make_book(admin["headers"])["id"])
        headers = admin["headers"]
        client.post(f"{PICKUPS}/{pickup.id}/ready", headers=headers)
        assert client.post(f"{PICKUPS}/{pickup.id}/cancel", headers=headers).json()["state"] == "cancelled"
        assert [row["id"] for row in client.get(f"{PICKUPS}?tab=to_put_back", headers=headers).json()] == [
            pickup.id
        ]
        assert (
            client.post(f"{PICKUPS}/{pickup.id}/put-back", headers=headers).json()["put_back_at"] is not None
        )
        again = client.post(f"{PICKUPS}/{pickup.id}/put-back", headers=headers)
        assert (again.status_code, again.json()["detail"]["code"]) == (409, lending.NOTHING_TO_PUT_BACK)

    def test_a_station_reads_the_inbox(self, client, admin, make_book, db, library):
        a_pickup(db, make_book(admin["headers"])["id"])
        res = client.get(PICKUPS, headers=_station_for(client, admin))
        assert (res.status_code, len(res.json())) == (200, 1)


class TestTheInboxMeetsTheQueue:
    """Ticket 843 phase 3: a put back, a Not found and the To fill list meet the holds queue."""

    FIRST, SECOND = "C0004321", "C0008765"

    @pytest.fixture
    def title(self, client, db, admin, make_book) -> dict:
        """A title whose one copy is put aside for a typed name, and two patrons waiting behind it."""
        library_mode(db)
        db.commit()
        client.put("/api/loans/circulation/rule", json=_terms(), headers=admin["headers"])
        book = make_book(admin["headers"])
        pickup = a_pickup(db, book["id"])
        waiting = []
        for card in (self.FIRST, self.SECOND):
            patron = _a_patron(client, admin, card)
            body = {"book_id": book["id"], "patron_id": patron["id"]}
            assert client.post("/api/holds", json=body, headers=admin["headers"]).json()["outcome"] == "hold"
            waiting.append(patron["id"])
        return {"book_id": book["id"], "pickup_id": pickup.id, "waiting": waiting}

    @staticmethod
    def _to_put_back(client, headers, pickup_id: int) -> None:
        """Make the copy ready, then cancel it, so it waits on the counter to go back."""
        assert client.post(f"{PICKUPS}/{pickup_id}/ready", headers=headers).status_code == 200
        assert client.post(f"{PICKUPS}/{pickup_id}/cancel", headers=headers).status_code == 200

    @staticmethod
    def _second_copy(db, admin, book_id: int) -> int:
        """A copy of the title catalogued while the first is out, which no return brings in."""
        twin = Book(instance_id=db.get(Book, book_id).instance_id, added_by_user_id=admin["user"]["id"])
        db.add(twin)
        db.commit()
        return twin.id

    def test_a_put_back_with_a_patron_waiting_files_their_pickup_and_opens_no_task(
        self, client, db, admin, title
    ):
        from enums import PickupSource

        headers = admin["headers"]
        self._to_put_back(client, headers, title["pickup_id"])
        res = client.post(f"{PICKUPS}/{title['pickup_id']}/put-back", headers=headers)
        assert res.status_code == 200, res.text
        held = res.json()["held_for"]
        filed = db.get(Pickup, held["pickup_id"])
        assert (filed.loaned_to_patron_id, filed.source, filed.state) == (
            title["waiting"][0],
            PickupSource.HOLD,
            PickupState.REQUESTED,
        )
        counts = client.get(f"{PICKUPS}/counts", headers=headers).json()
        assert (counts["to_put_back"], counts["to_fetch"]) == (0, 1)

    def test_the_put_back_answer_names_surname_and_initial_and_no_card_digit(self, client, admin, title):
        self._to_put_back(client, admin["headers"], title["pickup_id"])
        res = client.post(f"{PICKUPS}/{title['pickup_id']}/put-back", headers=admin["headers"])
        assert (res.json()["held_for"]["surname"], res.json()["held_for"]["initial"]) == ("Lee", "P")
        assert not re.search(r"4321|8765", res.text)

    def test_a_put_back_reading_room_copy_waits_while_a_copy_that_may_go_home_is_in(
        self, client, db, admin, title
    ):
        headers = admin["headers"]
        self._second_copy(db, admin, title["book_id"])
        _onto_a_reading_room_shelf(client, admin, title["book_id"])
        self._to_put_back(client, headers, title["pickup_id"])
        res = client.post(f"{PICKUPS}/{title['pickup_id']}/put-back", headers=headers)
        assert (res.status_code, res.json()["held_for"]) == (200, None)

    def test_a_put_back_reading_room_copy_with_no_other_in_is_held_to_be_read_in_the_room(
        self, client, admin, title
    ):
        headers = admin["headers"]
        _onto_a_reading_room_shelf(client, admin, title["book_id"])
        self._to_put_back(client, headers, title["pickup_id"])
        res = client.post(f"{PICKUPS}/{title['pickup_id']}/put-back", headers=headers)
        assert res.json()["held_for"]["in_building"] is True

    def test_to_fill_marks_a_copy_on_a_reading_room_shelf(self, client, db, admin, title):
        twin = self._second_copy(db, admin, title["book_id"])
        _onto_a_reading_room_shelf(client, admin, twin)
        [entry] = client.get("/api/holds/fillable", headers=admin["headers"]).json()
        assert (entry["book_id"], entry["in_building"]) == (twin, True)

    def test_a_put_back_nobody_waits_for_names_nobody(self, client, admin, make_book, db):
        library_mode(db)
        db.commit()
        pickup = a_pickup(db, make_book(admin["headers"])["id"])
        self._to_put_back(client, admin["headers"], pickup.id)
        res = client.post(f"{PICKUPS}/{pickup.id}/put-back", headers=admin["headers"])
        assert (res.status_code, res.json()["held_for"]) == (200, None)

    def test_not_found_with_no_copy_in_puts_the_patron_back_at_their_old_place(self, client, admin, title):
        headers = admin["headers"]
        self._to_put_back(client, headers, title["pickup_id"])
        held = client.post(f"{PICKUPS}/{title['pickup_id']}/put-back", headers=headers).json()["held_for"]
        assert client.post(f"{PICKUPS}/{held['pickup_id']}/not-found", headers=headers).status_code == 200
        queue = client.get(f"/api/holds?book_id={title['book_id']}", headers=headers).json()
        assert [(row["position"], row["card_last_four"]) for row in queue] == [(1, "4321"), (2, "8765")]

    def test_to_fill_lists_a_title_only_once_a_copy_is_in(self, client, db, admin, member, title):
        assert client.get("/api/holds/fillable", headers=member["headers"]).json() == []
        twin = self._second_copy(db, admin, title["book_id"])
        [entry] = client.get("/api/holds/fillable", headers=member["headers"]).json()
        assert (entry["book_id"], entry["card_last_four"], entry["card_number"]) == (twin, "4321", None)
        assert client.get(f"{PICKUPS}/counts", headers=member["headers"]).json()["to_fill"] == 1

    def test_to_fill_neither_lists_nor_counts_a_title_whose_every_hold_an_admin_paused(
        self, client, db, admin, member, title
    ):
        self._second_copy(db, admin, title["book_id"])
        later = (datetime.now(UTC) + timedelta(days=3)).date().isoformat()
        for hold_id in db.scalars(select(Hold.id)).all():
            client.put(
                f"/api/holds/{hold_id}/dates", json={"suspended_until": later}, headers=admin["headers"]
            )
        assert client.get("/api/holds/fillable", headers=member["headers"]).json() == []
        assert client.get(f"{PICKUPS}/counts", headers=member["headers"]).json()["to_fill"] == 0

    def test_to_fill_lists_and_counts_no_more_titles_than_an_inbox_list_holds(
        self, client, db, admin, member, title, monkeypatch
    ):
        self._second_copy(db, admin, title["book_id"])
        monkeypatch.setattr(lending, "INBOX_MAX", 0)
        assert client.get("/api/holds/fillable", headers=member["headers"]).json() == []
        assert client.get(f"{PICKUPS}/counts", headers=member["headers"]).json()["to_fill"] == 0

    def _a_newer_title_waited_for(self, client, db, admin, make_book, title) -> int:
        """A second title, its one copy out, waited for from between the first title's two holds; its copy id.

        The first title's holds are placed an hour either side of this one,
        so the first title leads by its first hold and trails by its last.
        """
        from models import Hold

        book = make_book(admin["headers"], title="Children of Dune", author="Frank Herbert")
        a_pickup(db, book["id"])
        body = {"book_id": book["id"], "patron_id": title["waiting"][0]}
        assert client.post("/api/holds", json=body, headers=admin["headers"]).json()["outcome"] == "hold"
        instance_id = db.get(Book, title["book_id"]).instance_id
        first, last = db.scalars(select(Hold).where(Hold.instance_id == instance_id).order_by(Hold.id)).all()
        newer = db.scalar(select(Hold).where(Hold.instance_id == db.get(Book, book["id"]).instance_id))
        base = first.placed_at
        first.placed_at, newer.placed_at, last.placed_at = (
            base - timedelta(hours=3),
            base - timedelta(hours=2),
            base - timedelta(hours=1),
        )
        db.commit()
        return book["id"]

    def test_to_fill_gives_its_one_slot_to_a_title_with_a_copy_in_over_an_older_one_with_none(
        self, client, db, admin, member, make_book, title, monkeypatch
    ):
        newer = self._a_newer_title_waited_for(client, db, admin, make_book, title)
        twin = self._second_copy(db, admin, newer)
        monkeypatch.setattr(lending, "INBOX_MAX", 1)
        listed = client.get("/api/holds/fillable", headers=member["headers"]).json()
        assert [entry["book_id"] for entry in listed] == [twin]
        assert client.get(f"{PICKUPS}/counts", headers=member["headers"]).json()["to_fill"] == 1

    def test_to_fill_gives_its_one_slot_to_the_title_whose_first_hold_is_oldest(
        self, client, db, admin, member, make_book, title, monkeypatch
    ):
        newer = self._a_newer_title_waited_for(client, db, admin, make_book, title)
        self._second_copy(db, admin, newer)
        older_twin = self._second_copy(db, admin, title["book_id"])
        monkeypatch.setattr(lending, "INBOX_MAX", 1)
        listed = client.get("/api/holds/fillable", headers=member["headers"]).json()
        assert [entry["book_id"] for entry in listed] == [older_twin]

    def test_to_fill_lists_no_title_whose_only_copy_in_is_private(self, client, db, admin, member, title):
        twin = db.get(Book, self._second_copy(db, admin, title["book_id"]))
        twin.is_private = True
        db.commit()
        assert client.get("/api/holds/fillable", headers=member["headers"]).json() == []
        assert client.get(f"{PICKUPS}/counts", headers=member["headers"]).json()["to_fill"] == 0

    def test_to_fill_reads_the_whole_card_for_an_admin(self, client, db, admin, title):
        self._second_copy(db, admin, title["book_id"])
        [entry] = client.get("/api/holds/fillable", headers=admin["headers"]).json()
        assert entry["card_number"] == self.FIRST

    def test_to_fill_reads_only_the_last_four_at_an_admins_station(self, client, db, admin, title):
        self._second_copy(db, admin, title["book_id"])
        [entry] = client.get("/api/holds/fillable", headers=_station_for(client, admin)).json()
        assert (entry["card_last_four"], entry["card_number"]) == ("4321", None)


class TestTheLoanEventsAreLogged:
    """A lend and a return are logged by ids once they commit, and a patron's card
    number and name never reach a record (owner, Q284)."""

    def test_a_lend_to_a_patron_is_logged_by_ids_and_never_by_card_or_name(self, client, admin, book):
        patron = _register_patron(client, admin, card_number="CARD-QX93", surname="Zebulonsky")

        with rendered_records() as records:
            made = _lend_to_patron(client, admin["headers"], book["id"], patron["id"]).json()

        [created] = [record for record in records if record["event"] == "loan.created"]
        assert (created["loan_id"], created["book_id"]) == (made["id"], book["id"])
        assert "CARD-QX93" not in json.dumps(records)
        assert "Zebulonsky" not in json.dumps(records)

    def test_a_return_is_logged_with_whether_it_was_late(self, client, admin, loan):
        with rendered_records() as records:
            client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])

        [returned] = [record for record in records if record["event"] == "loan.returned"]
        assert (returned["loan_id"], returned["late"]) == (loan["id"], False)


class TestAUseRecordedAtTheDesk:
    """`POST /api/loans/desk/use` (analytics A16, INH2): a copy read in the
    building and put back by the desk is counted as a use, with no loan."""

    def test_a_copy_on_the_shelf_is_counted_and_answered_used(self, client, admin, book, db):
        res = client.post(f"{DESK}/use", json={"book_id": book["id"]}, headers=admin["headers"])
        assert res.status_code == 200, res.text
        answer = res.json()
        assert (answer["outcome"], [copy["book_id"] for copy in answer["copies"]]) == ("used", [book["id"]])
        assert (_uses(db), db.query(Loan).count()) == (1, 0)

    def test_any_member_records_a_use(self, client, member, book, db):
        res = client.post(f"{DESK}/use", json={"book_id": book["id"]}, headers=member["headers"])
        assert res.status_code == 200, res.text
        assert _uses(db) == 1

    def test_a_copy_out_on_loan_is_409_already_out_and_counts_nothing(self, client, admin, loan, book, db):
        res = client.post(f"{DESK}/use", json={"book_id": book["id"]}, headers=admin["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.ALREADY_OUT)
        assert _uses(db) == 0

    def test_a_private_copy_is_answered_and_counts_nowhere(self, client, member, make_book, db):
        private = make_book(member["headers"], title="A diary", is_private=True)
        res = client.post(f"{DESK}/use", json={"book_id": private["id"]}, headers=member["headers"])
        assert res.json()["outcome"] == "used"
        assert _uses(db) == 0

    def test_a_station_records_a_use(self, client, admin, book, db):
        library_mode(db)
        res = client.post(f"{DESK}/use", json={"book_id": book["id"]}, headers=_station_for(client, admin))
        assert res.status_code == 200, res.text
        assert _uses(db) == 1

    def test_a_scan_naming_two_copies_on_the_shelf_records_none_and_asks_which(
        self, client, admin, make_book, db
    ):
        for _ in range(2):
            _a_copy_of(SCANNED_ISBN, make_book(admin["headers"])["id"], db)
        res = client.post(f"{DESK}/use", json={"scanned": SCANNED_ISBN}, headers=admin["headers"])
        assert (res.json()["outcome"], len(res.json()["copies"])) == ("choose", 2)
        assert _uses(db) == 0

    def test_a_lost_copy_is_not_on_the_desks_shelf(self, client, admin, book, db):
        db.query(Book).filter(Book.id == book["id"]).update({Book.ownership: OwnershipStatus.LOST})
        db.commit()
        res = client.post(f"{DESK}/use", json={"book_id": book["id"]}, headers=admin["headers"])
        assert res.status_code == 404, res.text
        assert _uses(db) == 0

    def test_a_scan_naming_one_copy_out_and_one_on_the_shelf_counts_the_one_on_the_shelf(
        self, client, admin, make_book, db
    ):
        ids = [_a_copy_of(SCANNED_ISBN, make_book(admin["headers"])["id"], db) for _ in range(2)]
        _lend_to_a_name(client, admin, ids[0])
        res = client.post(f"{DESK}/use", json={"scanned": SCANNED_ISBN}, headers=admin["headers"])
        answer = res.json()
        assert (answer["outcome"], [copy["book_id"] for copy in answer["copies"]]) == ("used", [ids[1]])
        assert _uses(db) == 1

    def test_a_digital_copy_picked_by_id_is_not_on_the_desks_shelf(self, client, admin, make_book, db):
        ebook = make_book(admin["headers"], format="ebook")
        res = client.post(f"{DESK}/use", json={"book_id": ebook["id"]}, headers=admin["headers"])
        assert res.status_code == 404, res.text
        assert _uses(db) == 0


def _uses(db) -> int:
    """The in house uses tallied (`tallies.Measure.USED_HERE`), the figure A16 reads for INH2."""
    db.expire_all()
    rows = db.query(TallyMonth).filter(TallyMonth.measure == tallies.Measure.USED_HERE.value)
    return sum(row.value for row in rows)


def _record_scan(client, headers, patron_id: int, **body):
    return client.post(f"{DESK}/patrons/{patron_id}", json=body, headers=headers)


class TestTheDeskOnTheRecord:
    """A scan on one patron's record (ticket 825 phase 8): returned when it is
    theirs, lent when it is in, refused when it is somebody else's, and another
    card opens that card's record."""

    @pytest.fixture
    def patron(self, client, admin, db) -> dict:
        library_mode(db)
        db.commit()
        return _register_patron(client, admin, card_number=accession.card_code(1))

    def test_a_copy_out_to_this_patron_is_returned(self, client, admin, book, db, patron):
        _lend_to_patron(client, admin["headers"], book["id"], patron["id"])
        res = _record_scan(client, admin["headers"], patron["id"], book_id=book["id"])
        assert (res.status_code, res.json()["outcome"], res.json()["fee"]) == (200, "returned", None)
        assert db.query(Loan).one().returned_at is not None

    def test_a_copy_on_the_shelf_is_lent_to_this_patron(self, client, member, book, db, patron):
        res = _record_scan(client, member["headers"], patron["id"], scanned=_labelled(db, book["id"]))
        assert (res.status_code, res.json()["outcome"]) == (200, "lent")
        assert db.query(Loan).one().loaned_to_patron_id == patron["id"]

    def test_a_copy_ready_for_this_patron_is_lent_and_the_pickup_collected(
        self, client, member, book, db, patron
    ):
        pickup = a_pickup(db, book["id"], PickupState.READY, patron_id=patron["id"])
        res = _record_scan(client, member["headers"], patron["id"], book_id=book["id"])
        assert res.json()["outcome"] == "lent"
        db.expire_all()
        assert db.get(Pickup, pickup.id).state == PickupState.COLLECTED

    def test_a_copy_out_to_another_patron_is_refused_and_stays_out(self, client, admin, book, db, patron):
        other = _register_patron(client, admin, card_number=accession.card_code(2))
        _lend_to_patron(client, admin["headers"], book["id"], other["id"])
        res = _record_scan(client, admin["headers"], patron["id"], book_id=book["id"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.LENT_TO_ANOTHER)
        assert db.query(Loan).one().returned_at is None

    def test_a_copy_held_for_another_is_refused(self, client, admin, book, db, patron):
        a_pickup(db, book["id"], PickupState.READY)
        res = _record_scan(client, admin["headers"], patron["id"], book_id=book["id"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.HELD_FOR_ANOTHER)
        assert db.query(Loan).count() == 0

    def test_an_admin_lends_a_copy_held_for_another_and_cancels_that_pickup(
        self, client, admin, book, db, patron
    ):
        pickup = a_pickup(db, book["id"], PickupState.READY)
        res = _record_scan(
            client, admin["headers"], patron["id"], book_id=book["id"], acknowledge_held_for_another=True
        )
        assert (res.json()["outcome"], res.json()["pickup_cancelled"]) == ("lent", True)
        db.expire_all()
        closed = db.get(Pickup, pickup.id)
        assert (closed.state, closed.closed_by_user_id) == (PickupState.CANCELLED, admin["user"]["id"])

    def test_the_override_puts_the_reader_it_filled_back_at_the_head_of_the_queue(
        self, client, admin, member, book, patron
    ):
        client.put("/api/loans/circulation/rule", json=_terms(), headers=admin["headers"])
        _lend_to_a_name(client, admin, book["id"])
        for card in ("C0004321", "C0008765"):
            body = {"book_id": book["id"], "patron_id": _a_patron(client, admin, card)["id"]}
            assert client.post("/api/holds", json=body, headers=admin["headers"]).status_code == 201
        returned = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=member["headers"])
        assert returned.json()["outcome"] == "held"

        res = _record_scan(
            client, admin["headers"], patron["id"], book_id=book["id"], acknowledge_held_for_another=True
        )

        assert res.json()["pickup_cancelled"] is True
        queue = client.get(f"/api/holds?book_id={book['id']}", headers=admin["headers"]).json()
        assert [(entry["card_number"], entry["position"]) for entry in queue] == [
            ("C0004321", 1),
            ("C0008765", 2),
        ]

    def test_the_override_fills_the_readers_hold_again_from_a_copy_on_the_shelf(
        self, client, admin, member, book, db, patron
    ):
        client.put("/api/loans/circulation/rule", json=_terms(), headers=admin["headers"])
        _lend_to_a_name(client, admin, book["id"])
        reader = _a_patron(client, admin, "C0004321")
        body = {"book_id": book["id"], "patron_id": reader["id"]}
        assert client.post("/api/holds", json=body, headers=admin["headers"]).status_code == 201
        # Catalogued after the hold was placed, so it sits on the shelf with nobody waiting.
        twin = Book(instance_id=db.get(Book, book["id"]).instance_id, added_by_user_id=admin["user"]["id"])
        db.add(twin)
        db.commit()
        returned = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=member["headers"])
        assert returned.json()["outcome"] == "held"

        res = _record_scan(
            client, admin["headers"], patron["id"], book_id=book["id"], acknowledge_held_for_another=True
        )

        assert res.json()["outcome"] == "lent"
        db.expire_all()
        live = db.scalars(select(Pickup).where(Pickup.state.in_(LIVE_PICKUP_STATES))).all()
        assert [(pickup.book_id, pickup.loaned_to_patron_id) for pickup in live] == [(twin.id, reader["id"])]

    def test_a_lost_copy_scanned_on_the_record_is_sent_back_to_the_desk(
        self, client, admin, book, db, patron
    ):
        db.get(Book, book["id"]).ownership = OwnershipStatus.LOST
        db.commit()
        res = _record_scan(client, admin["headers"], patron["id"], book_id=book["id"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.LOST)
        assert db.query(Loan).count() == 0

    def test_an_isbn_naming_a_lost_copy_and_one_in_lends_the_one_in(
        self, client, admin, make_book, db, patron
    ):
        lost, kept = (_a_copy_of(SCANNED_ISBN, make_book(admin["headers"])["id"], db) for _ in range(2))
        db.get(Book, lost).ownership = OwnershipStatus.LOST
        db.commit()
        res = _record_scan(client, admin["headers"], patron["id"], scanned=SCANNED_ISBN)
        assert (res.json()["outcome"], [copy["book_id"] for copy in res.json()["copies"]]) == ("lent", [kept])

    def test_a_member_may_not_lend_a_copy_held_for_another(self, client, member, book, db, patron):
        pickup = a_pickup(db, book["id"], PickupState.READY)
        res = _record_scan(
            client, member["headers"], patron["id"], book_id=book["id"], acknowledge_held_for_another=True
        )
        assert res.status_code == 403
        db.expire_all()
        assert db.get(Pickup, pickup.id).state == PickupState.READY

    def test_a_members_scan_of_an_approval_copy_files_a_request(
        self, client, admin, member, book, db, patron
    ):
        _on_an_approval_shelf(client, admin, book)
        res = _record_scan(client, member["headers"], patron["id"], book_id=book["id"])
        assert (res.status_code, res.json()["outcome"]) == (202, "requested")
        assert db.query(Loan).count() == 0

    def test_an_isbn_naming_two_copies_on_the_shelf_asks_which(self, client, admin, make_book, db, patron):
        for _ in range(2):
            _a_copy_of(SCANNED_ISBN, make_book(admin["headers"])["id"], db)
        res = _record_scan(client, admin["headers"], patron["id"], scanned=SCANNED_ISBN)
        assert (res.json()["outcome"], len(res.json()["copies"])) == ("choose", 2)
        assert db.query(Loan).count() == 0

    def test_an_isbn_returns_this_patrons_copy_before_lending_another(
        self, client, admin, make_book, db, patron
    ):
        ids = [_a_copy_of(SCANNED_ISBN, make_book(admin["headers"])["id"], db) for _ in range(2)]
        _lend_to_patron(client, admin["headers"], ids[1], patron["id"])
        res = _record_scan(client, admin["headers"], patron["id"], scanned=SCANNED_ISBN)
        assert (res.json()["outcome"], res.json()["copies"][0]["book_id"]) == ("returned", ids[1])

    def test_another_card_switches_to_its_holders_record(self, client, member, db, admin, patron):
        other = _register_patron(client, admin, card_number=accession.card_code(2))
        res = _record_scan(client, member["headers"], patron["id"], scanned=f"{other['card_number']}\n")
        assert (res.json()["outcome"], res.json()["patron_id"]) == ("switch", other["id"])

    def test_a_live_pickups_slip_switches_to_its_patrons_record(
        self, client, member, admin, make_book, db, patron
    ):
        other = _register_patron(client, admin, card_number=accession.card_code(2))
        pickup = a_pickup(db, make_book(admin["headers"])["id"], patron_id=other["id"])
        res = _record_scan(client, member["headers"], patron["id"], scanned=pickup.code.lower())
        assert (res.json()["outcome"], res.json()["patron_id"]) == ("switch", other["id"])

    def test_a_closed_pickups_slip_reads_as_unknown(self, client, member, admin, make_book, db, patron):
        other = _register_patron(client, admin, card_number=accession.card_code(2))
        pickup = a_pickup(db, make_book(admin["headers"])["id"], PickupState.CANCELLED, patron_id=other["id"])
        res = _record_scan(client, member["headers"], patron["id"], scanned=pickup.code)
        assert res.status_code == 404

    def test_an_unknown_card_is_a_404(self, client, member, patron):
        res = _record_scan(client, member["headers"], patron["id"], scanned=accession.card_code(9))
        assert (res.status_code, res.json()["detail"]) == (404, "Patron not found")

    def test_an_unknown_patron_is_a_404(self, client, admin, book, patron):
        res = _record_scan(client, admin["headers"], patron["id"] + 1, book_id=book["id"])
        assert (res.status_code, res.json()["detail"]) == (404, "Patron not found")

    def test_a_copy_private_to_another_member_is_a_404(self, client, admin, member, make_book, patron):
        private = make_book(admin["headers"], is_private=True)
        res = _record_scan(client, member["headers"], patron["id"], book_id=private["id"])
        assert (res.status_code, res.json()["detail"]) == (404, "Book not found")

    def test_a_member_in_a_household_is_refused(self, client, admin, member, book, db, patron):
        library_mode(db, on=False)
        db.commit()
        res = _record_scan(client, member["headers"], patron["id"], book_id=book["id"])
        assert res.status_code == 403

    def test_a_station_is_refused(self, client, admin, book, patron):
        res = _record_scan(client, _station_for(client, admin), patron["id"], book_id=book["id"])
        assert res.status_code == 401


class TestThePhoneHandOff:
    """A desk hold code from a patron's record holds that patron on the one
    phone or station that spent it: once, for ten minutes (825 phase 9, Q137)."""

    MINTED_AT = datetime(2026, 12, 11, 10, 0)

    @pytest.fixture
    def patron(self, client, admin, db) -> dict:
        library_mode(db)
        db.commit()
        return _register_patron(client, admin, card_number=accession.card_code(1))

    @pytest.fixture
    def clock(self, monkeypatch) -> list[datetime]:
        """The instant `_now` answers, moved by assigning `clock[0]`."""
        instant = [self.MINTED_AT]
        monkeypatch.setattr(loans_module, "_now", lambda: instant[0])
        return instant

    @staticmethod
    def _code(client, headers, patron_id: int) -> str:
        res = client.post(f"{DESK}/patrons/{patron_id}/hold", headers=headers)
        assert res.status_code == 200, res.text
        return res.json()["code"]

    @staticmethod
    def _spend(client, headers, code: str):
        return client.post(f"{DESK}/hold", json={"code": code}, headers=headers)

    @staticmethod
    def _held_scan(client, headers, hold: str, **body):
        return client.post(f"{DESK}/held", json={"hold": hold, **body}, headers=headers)

    def test_a_phone_holding_the_patron_lends_them_a_copy_on_the_shelf(
        self, client, member, book, db, patron, clock
    ):
        hold = self._spend(client, member["headers"], self._code(client, member["headers"], patron["id"]))
        res = self._held_scan(client, member["headers"], hold.json()["hold"], book_id=book["id"])
        assert (res.status_code, res.json()["outcome"]) == (200, "lent")
        assert db.query(Loan).one().loaned_to_patron_id == patron["id"]

    def test_a_station_holding_the_patron_takes_back_their_copy(self, client, admin, book, db, patron, clock):
        _lend_to_patron(client, admin["headers"], book["id"], patron["id"])
        station = _station_for(client, admin)
        hold = self._spend(client, station, self._code(client, admin["headers"], patron["id"]))
        res = self._held_scan(client, station, hold.json()["hold"], scanned=_labelled(db, book["id"]))
        assert (res.status_code, res.json()["outcome"]) == (200, "returned")
        assert db.query(Loan).one().returned_at is not None

    def test_a_code_is_spent_once_so_a_second_phone_holds_nobody(self, client, member, admin, patron, clock):
        code = self._code(client, member["headers"], patron["id"])
        first = self._spend(client, member["headers"], code)
        second = self._spend(client, admin["headers"], code)
        assert (first.status_code, second.status_code) == (200, 404)

    def test_a_code_spends_until_ten_minutes_and_not_at_ten(self, client, member, admin, patron, clock):
        other = _register_patron(client, admin, card_number=accession.card_code(2))
        late, in_time = (self._code(client, member["headers"], someone["id"]) for someone in (patron, other))
        clock[0] = self.MINTED_AT + desk_holds.HOLD_FOR - timedelta(seconds=1)
        spent_in_time = self._spend(client, member["headers"], in_time).status_code
        clock[0] = self.MINTED_AT + desk_holds.HOLD_FOR
        assert (spent_in_time, self._spend(client, member["headers"], late).status_code) == (200, 404)

    def test_a_hold_with_no_scan_for_ten_minutes_ends(self, client, member, book, db, patron, clock):
        hold = self._spend(client, member["headers"], self._code(client, member["headers"], patron["id"]))
        clock[0] = self.MINTED_AT + desk_holds.HOLD_FOR
        res = self._held_scan(client, member["headers"], hold.json()["hold"], book_id=book["id"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.HOLD_ENDED)
        assert db.query(Loan).count() == 0

    @pytest.mark.parametrize(
        ("later", "status_code"), [(timedelta(minutes=19, seconds=-1), 200), (timedelta(minutes=19), 409)]
    )
    def test_a_scan_at_minute_nine_keeps_the_hold_to_minute_nineteen(
        self, client, member, book, patron, clock, later, status_code
    ):
        hold = self._spend(client, member["headers"], self._code(client, member["headers"], patron["id"]))
        clock[0] = self.MINTED_AT + timedelta(minutes=9)
        lent = self._held_scan(client, member["headers"], hold.json()["hold"], book_id=book["id"])
        clock[0] = self.MINTED_AT + later
        res = self._held_scan(client, member["headers"], hold.json()["hold"], book_id=book["id"])
        assert (lent.status_code, res.status_code) == (200, status_code)

    def test_a_refused_scan_keeps_the_hold_too(self, client, member, admin, book, make_book, patron, clock):
        other = _register_patron(client, admin, card_number=accession.card_code(2))
        _lend_to_patron(client, admin["headers"], book["id"], other["id"])
        free = make_book(admin["headers"])["id"]
        hold = self._spend(client, member["headers"], self._code(client, member["headers"], patron["id"]))
        clock[0] = self.MINTED_AT + timedelta(minutes=9)
        refused = self._held_scan(client, member["headers"], hold.json()["hold"], book_id=book["id"])
        clock[0] = self.MINTED_AT + timedelta(minutes=18)
        kept = self._held_scan(client, member["headers"], hold.json()["hold"], book_id=free)
        assert (refused.status_code, kept.status_code) == (409, 200)

    def test_a_code_spent_at_minute_nine_holds_to_minute_nineteen(self, client, member, book, patron, clock):
        code = self._code(client, member["headers"], patron["id"])
        clock[0] = self.MINTED_AT + timedelta(minutes=9)
        hold = self._spend(client, member["headers"], code)
        clock[0] = self.MINTED_AT + timedelta(minutes=18)
        res = self._held_scan(client, member["headers"], hold.json()["hold"], book_id=book["id"])
        assert (hold.json()["expires_at"][:16], res.status_code) == ("2026-12-11T10:19", 200)

    def test_the_code_itself_holds_nobody_on_a_device_that_read_it(
        self, client, member, book, db, patron, clock
    ):
        code = self._code(client, member["headers"], patron["id"])
        self._spend(client, member["headers"], code)
        res = self._held_scan(client, member["headers"], code, book_id=book["id"])
        body = res.json()["detail"]
        assert (res.status_code, body["code"], db.query(Loan).count()) == (409, loans_module.HOLD_ENDED, 0)

    def test_neither_secret_is_stored_as_sent(self, client, member, db, patron, clock):
        code = self._code(client, member["headers"], patron["id"])
        hold = self._spend(client, member["headers"], code).json()["hold"]
        row = db.scalars(select(DeskHoldCode)).one()
        assert {code, hold} & {row.code_hash, row.hold_hash} == set()

    def test_a_card_scanned_on_a_held_phone_names_nobody(self, client, member, admin, patron, clock):
        other = _register_patron(client, admin, card_number=accession.card_code(2))
        hold = self._spend(client, member["headers"], self._code(client, member["headers"], patron["id"]))
        res = self._held_scan(client, member["headers"], hold.json()["hold"], scanned=other["card_number"])
        assert (res.json()["outcome"], res.json()["patron_id"]) == ("switch", None)

    def test_a_household_mints_no_code_for_a_member(self, client, member, patron, db):
        library_mode(db, on=False)
        db.commit()
        res = client.post(f"{DESK}/patrons/{patron['id']}/hold", headers=member["headers"])
        assert res.status_code == 403

    def test_a_new_code_ends_the_unspent_one_before_it(self, client, member, patron, clock):
        first = self._code(client, member["headers"], patron["id"])
        second = self._code(client, member["headers"], patron["id"])
        spent = (self._spend(client, member["headers"], code).status_code for code in (first, second))
        assert tuple(spent) == (404, 200)

    def test_a_new_code_keeps_the_hold_a_spent_one_gave(self, client, member, book, patron, clock):
        hold = self._spend(client, member["headers"], self._code(client, member["headers"], patron["id"]))
        self._code(client, member["headers"], patron["id"])
        res = self._held_scan(client, member["headers"], hold.json()["hold"], book_id=book["id"])
        assert (res.status_code, res.json()["outcome"]) == (200, "lent")

    def test_a_station_mints_no_code(self, client, admin, patron):
        res = client.post(f"{DESK}/patrons/{patron['id']}/hold", headers=_station_for(client, admin))
        assert res.status_code == 401

    def test_an_admins_station_may_not_lend_a_copy_held_for_another(
        self, client, admin, book, db, patron, clock
    ):
        """Passing another reader's pickup is an admin's own session's (Q106), never a station's."""
        pickup = a_pickup(db, book["id"], PickupState.READY)
        station = _station_for(client, admin)
        hold = self._spend(client, station, self._code(client, admin["headers"], patron["id"]))
        res = self._held_scan(
            client, station, hold.json()["hold"], book_id=book["id"], acknowledge_held_for_another=True
        )
        db.expire_all()
        assert (res.status_code, db.get(Pickup, pickup.id).state, db.query(Loan).count()) == (
            403,
            PickupState.READY,
            0,
        )


class TestTheRecordsFeePopup:
    """A late return on the record answers its fee once, with the new total,
    and the return is never refused or held for it (owner, Q136)."""

    @pytest.fixture
    def clock(self, monkeypatch) -> None:
        monkeypatch.setattr(loans_module, "_now", lambda: FEE_NOW)

    @pytest.fixture
    def patron(self, client, admin, db, clock) -> dict:
        """Fees in force at 50 a day, a limit of 300, and a patron owing 100 by hand."""
        for key, value in [
            (SettingKey.LIBRARY_MODE, "true"),
            (SettingKey.FEES_ENABLED, "true"),
            (SettingKey.FEE_CURRENCY, "EUR"),
            (SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna"),
            (SettingKey.FEE_BLOCK_AT_MINOR, "300"),
        ]:
            settings_store.set_value(db, key, value)
        fees.set_rule(
            db, (None, None), FeeTermsIn(amount_minor=50, per=FeePer.DAY), admin["user"]["id"], FEE_NOW
        )
        db.commit()
        patron = _register_patron(client, admin, card_number=accession.card_code(1))
        by = db.get(User, admin["user"]["id"])
        fees.charge_by_hand(db, db.get(Patron, patron["id"]), 100, "Lost card", by, FEE_NOW)
        db.commit()
        return patron

    @staticmethod
    def _late(client, admin, book, patron) -> None:
        res = lend_due_then(
            client,
            {"book_id": book["id"], "loaned_to_patron_id": patron["id"], "due_at": FEE_DUE.isoformat()},
            admin["headers"],
        )
        assert res.status_code == 201, res.text

    def test_a_late_return_answers_its_fee_and_the_new_total(self, client, admin, member, book, db, patron):
        self._late(client, admin, book, patron)
        res = _record_scan(client, member["headers"], patron["id"], book_id=book["id"])
        fee = db.query(Fee).filter(Fee.loan_id.is_not(None)).one()
        assert res.json()["fee"] == {
            "fee_id": fee.id,
            "patron_id": patron["id"],
            "amount_minor": 250,
            "owed_minor": 350,
            "currency": "EUR",
        }

    @staticmethod
    def _held_return(client, member, device: dict[str, str], book, patron):
        code = client.post(f"{DESK}/patrons/{patron['id']}/hold", headers=member["headers"]).json()["code"]
        hold = client.post(f"{DESK}/hold", json={"code": code}, headers=device).json()["hold"]
        return client.post(f"{DESK}/held", json={"hold": hold, "book_id": book["id"]}, headers=device)

    def test_a_late_return_on_a_phone_holding_the_patron_answers_its_fee(
        self, client, admin, member, book, db, patron
    ):
        self._late(client, admin, book, patron)
        res = self._held_return(client, member, member["headers"], book, patron)
        fee = db.query(Fee).filter(Fee.loan_id.is_not(None)).one()
        answered = (res.json()["outcome"], res.json()["fee"]["fee_id"], res.json()["fee"]["patron_id"])
        assert answered == ("returned", fee.id, patron["id"])

    def test_a_late_return_on_a_station_holding_the_patron_shows_no_amount(
        self, client, admin, member, book, db, patron
    ):
        """The counter's own desk shows no money (Q348): the fee is on the ledger, and the record shows it."""
        self._late(client, admin, book, patron)
        res = self._held_return(client, member, _station_for(client, admin), book, patron)
        charged = db.query(Fee).filter(Fee.loan_id.is_not(None)).count()
        assert (res.json()["outcome"], res.json()["fee"], charged) == ("returned", None, 1)

    def test_a_return_past_the_fee_limit_is_still_done(self, client, admin, member, book, db, patron):
        self._late(client, admin, book, patron)
        res = _record_scan(client, member["headers"], patron["id"], book_id=book["id"])
        assert (res.status_code, res.json()["outcome"]) == (200, "returned")
        assert fees.at_the_limit(db, patron["id"])
        assert db.query(Loan).one().returned_at is not None

    def test_the_fee_is_answered_once(self, client, admin, member, book, db, patron):
        self._late(client, admin, book, patron)
        _record_scan(client, member["headers"], patron["id"], book_id=book["id"])
        again = _record_scan(
            client, member["headers"], patron["id"], book_id=book["id"], acknowledge_fees_due=True
        )
        assert (again.json()["outcome"], again.json()["fee"]) == ("lent", None)

    def test_a_lend_at_the_fee_limit_asks_first(self, client, admin, member, book, db, patron):
        fees.charge_by_hand(
            db, db.get(Patron, patron["id"]), 200, "Damage", db.get(User, admin["user"]["id"]), FEE_NOW
        )
        db.commit()
        res = _record_scan(client, member["headers"], patron["id"], book_id=book["id"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.FEES_DUE)

    def test_a_lend_refused_after_the_override_cancels_no_pickup(self, client, admin, book, db, patron):
        fees.charge_by_hand(
            db, db.get(Patron, patron["id"]), 200, "Damage", db.get(User, admin["user"]["id"]), FEE_NOW
        )
        pickup = a_pickup(db, book["id"], PickupState.READY)
        res = _record_scan(
            client, admin["headers"], patron["id"], book_id=book["id"], acknowledge_held_for_another=True
        )
        assert res.json()["detail"]["code"] == loans_module.FEES_DUE
        db.expire_all()
        assert db.get(Pickup, pickup.id).state == PickupState.READY


class TestTheRenewalRulesOfTicket855:
    """Ticket 855: a renewal waits until the rule's days before the due date
    (Q317), a hard due date shortens a due date rather than refusing (Q318),
    and an overdue loan still renews (Q319). The desk's clock is held."""

    START = datetime(2026, 12, 1, 12)

    @pytest.fixture
    def clock(self, monkeypatch) -> list[datetime]:
        held = [self.START]
        monkeypatch.setattr(loans_module, "_now", lambda: held[0])
        return held

    @pytest.fixture
    def staff(self, db) -> int:
        library_mode(db)
        category = PatronCategory(name="Staff", created_at=FEE_NOW)
        db.add(category)
        db.commit()
        return category.id

    @staticmethod
    def _terms_for(client, admin, category_id: int, **terms) -> None:
        body = _terms(loan_period_days=28, renewals_allowed=2) | terms
        res = client.put(f"{TERMS}/{category_id}", json=body, headers=admin["headers"])
        assert res.status_code == 200, res.text

    @staticmethod
    def _checkout(client, admin, make_book, db, category_id: int, shelf: int | None = None):
        patron = _a_patron(client, admin)
        db.get(Patron, patron["id"]).category_id = category_id
        db.commit()
        book_id = make_book(admin["headers"])["id"]
        if shelf is not None:
            _filed(client, admin["headers"], book_id, shelf)
        body = {"book_id": book_id, "card_number": patron["card_number"]}
        res = client.post(f"{DESK}/checkout", json=body, headers=admin["headers"])
        assert res.status_code == 200, res.text
        return res

    @staticmethod
    def _renew(client, admin, checked_out):
        book_id = checked_out.json()["copies"][0]["book_id"]
        return client.post(f"{DESK}/renew", json={"book_id": book_id}, headers=admin["headers"])

    @staticmethod
    def _due(db) -> datetime:
        db.expire_all()
        return db.query(Loan).one().due_at

    def test_a_renewal_before_the_wait_is_refused_too_soon_and_keeps_its_date(
        self, client, admin, make_book, db, staff, clock
    ):
        self._terms_for(client, admin, staff, renew_not_before_days=7)
        out = self._checkout(client, admin, make_book, db, staff)
        clock[0] = datetime(2026, 12, 21, 23, 59)

        res = self._renew(client, admin, out)

        assert (res.status_code, res.json()["detail"]["code"]) == (409, lending.TOO_SOON)
        assert self._due(db) == self.START + timedelta(days=28)

    def test_a_renewal_once_the_wait_is_over_renews(self, client, admin, make_book, db, staff, clock):
        self._terms_for(client, admin, staff, renew_not_before_days=7)
        out = self._checkout(client, admin, make_book, db, staff)
        clock[0] = self.START + timedelta(days=21)

        assert self._renew(client, admin, out).status_code == 200
        assert self._due(db) == self.START + timedelta(days=56)

    def test_an_overdue_loan_still_renews_under_a_wait(self, client, admin, make_book, db, staff, clock):
        """The ruling of 2026-11-23 stands (Q319)."""
        self._terms_for(client, admin, staff, renew_not_before_days=7)
        out = self._checkout(client, admin, make_book, db, staff)
        clock[0] = self.START + timedelta(days=30)

        assert self._renew(client, admin, out).status_code == 200
        assert self._due(db) == clock[0] + timedelta(days=28)

    def test_terms_with_no_wait_renew_at_once(self, client, admin, make_book, db, staff, clock):
        self._terms_for(client, admin, staff)
        out = self._checkout(client, admin, make_book, db, staff)
        clock[0] = self.START + timedelta(days=1)

        assert self._renew(client, admin, out).status_code == 200

    @pytest.mark.parametrize(
        ("hard", "due", "told"),
        [
            ("2026-12-15", datetime(2026, 12, 15, 23, 59), True),
            ("2027-06-01", datetime(2026, 12, 29, 12), False),
            ("2026-11-30", datetime(2026, 12, 29, 12), False),
        ],
        ids=["shortened to the term end", "a later term end", "a term already ended"],
    )
    def test_a_checkout_is_due_no_later_than_the_hard_due_date_and_the_desk_is_told(
        self, client, admin, make_book, db, staff, clock, hard, due, told
    ):
        self._terms_for(client, admin, staff, hard_due_on=hard)

        res = self._checkout(client, admin, make_book, db, staff)

        assert (self._due(db), res.json()["at_hard_due_date"]) == (due, told)

    def test_a_renewal_past_the_hard_due_date_is_shortened_to_it_not_refused(
        self, client, admin, make_book, db, staff, clock
    ):
        self._terms_for(client, admin, staff, hard_due_on="2027-01-05")
        out = self._checkout(client, admin, make_book, db, staff)
        clock[0] = self.START + timedelta(days=20)

        res = self._renew(client, admin, out)

        assert (res.status_code, res.json()["at_hard_due_date"]) == (200, True)
        assert self._due(db) == datetime(2027, 1, 5, 23, 59)

    def test_a_collections_terms_carry_a_wait_and_refuse_a_hard_due_date(self, client, admin, db):
        library_mode(db)
        shelf = client.post("/api/collections", json={"name": "DVDs"}, headers=admin["headers"]).json()
        url = f"{SHELVES}/{shelf['id']}"
        item = {"loan_period_days": 7, "renewals_allowed": 1}

        refused = client.put(url, json=item | {"hard_due_on": "2027-01-05"}, headers=admin["headers"])
        client.put(url, json=item | {"renew_not_before_days": 3}, headers=admin["headers"])

        assert refused.status_code == 422
        assert client.get(url, headers=admin["headers"]).json()["rule"]["renew_not_before_days"] == 3

    def test_a_collections_wait_outranks_its_categorys(self, client, admin, make_book, db, staff, clock):
        """The wait is on the item half, as the loan period is (Q317)."""
        self._terms_for(client, admin, staff, renew_not_before_days=10)
        shelf = client.post("/api/collections", json={"name": "DVDs"}, headers=admin["headers"]).json()
        item = {"loan_period_days": 28, "renewals_allowed": 2, "renew_not_before_days": 3}
        assert client.put(f"{SHELVES}/{shelf['id']}", json=item, headers=admin["headers"]).status_code == 200
        out = self._checkout(client, admin, make_book, db, staff, shelf["id"])
        clock[0] = datetime(2026, 12, 22)

        res = self._renew(client, admin, out)

        assert (res.status_code, res.json()["detail"]["code"]) == (409, lending.TOO_SOON)

    def test_a_wait_counts_the_librarys_days_across_a_change_of_clocks(
        self, client, admin, make_book, db, staff, clock
    ):
        """Due 13:00 on 30 October in Berlin, after the clocks went back on
        the 25th: a wait of 7 refuses at 23:59 on the 22nd there and renews
        at 00:30 on the 23rd, which is 22:30 UTC on the 22nd."""
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "Europe/Berlin")
        db.commit()
        self._terms_for(client, admin, staff, renew_not_before_days=7)
        clock[0] = datetime(2026, 10, 2, 12)
        out = self._checkout(client, admin, make_book, db, staff)

        clock[0] = datetime(2026, 10, 22, 21, 59)
        early = self._renew(client, admin, out)
        clock[0] = datetime(2026, 10, 22, 22, 30)
        on_the_day = self._renew(client, admin, out)

        assert (early.json()["detail"]["code"], on_the_day.status_code) == (lending.TOO_SOON, 200)

    def test_a_hard_due_date_on_a_closed_day_is_shortened_to_the_last_open_day_before_it(
        self, client, admin, make_book, db, staff, clock
    ):
        """Q318: shortened, never lengthened. Open weekdays 09:00 to 18:00 in
        Berlin; the term ends on Sunday 20 December, so a loan is due at
        Friday's closing, 17:00 UTC."""
        self._open_weekdays_in_berlin(db)
        self._terms_for(client, admin, staff, hard_due_on="2026-12-20")

        res = self._checkout(client, admin, make_book, db, staff)

        assert (self._due(db), res.json()["at_hard_due_date"]) == (datetime(2026, 12, 18, 17), True)

    @staticmethod
    def _open_weekdays_in_berlin(db, *closed: str) -> None:
        """Open weekdays 09:00 to 18:00 in Berlin, but each of `closed`."""
        week = ("mon", "tue", "wed", "thu", "fri")
        weekdays = {day: [{"opens": "09:00", "closes": "18:00"}] for day in week}
        exceptions = [{"on": day, "spans": []} for day in closed]
        settings_store.set_json(db, SettingKey.OPENING_HOURS, {"week": weekdays, "exceptions": exceptions})
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "Europe/Berlin")
        db.commit()

    def test_a_lend_after_the_last_open_day_before_the_hard_due_date_is_due_at_the_date_itself(
        self, client, admin, make_book, db, staff, clock
    ):
        """Friday's closing has passed by Saturday, so the term's own end caps
        rather than a moment already past: Sunday 23:59 in Berlin."""
        self._open_weekdays_in_berlin(db)
        self._terms_for(client, admin, staff, hard_due_on="2026-12-20")
        clock[0] = datetime(2026, 12, 19, 10)

        res = self._checkout(client, admin, make_book, db, staff)

        assert (self._due(db), res.json()["at_hard_due_date"]) == (datetime(2026, 12, 20, 22, 59), True)

    @pytest.mark.parametrize(
        ("hard", "due", "renewals", "told"),
        [
            ("2026-12-15", datetime(2026, 12, 15, 23, 59), 0, True),
            ("2026-11-30", datetime(2027, 1, 26, 12), 1, False),
        ],
        ids=["lent under the date", "lent once the term had ended"],
    )
    def test_a_loan_lent_under_a_hard_due_date_keeps_it_once_the_date_has_passed(
        self, client, admin, make_book, db, staff, clock, hard, due, renewals, told
    ):
        """Renewed on 21 December: a loan due by the date, now overdue, renews to
        nothing, spends nothing and is flagged; one lent after it renews."""
        self._terms_for(client, admin, staff, hard_due_on=hard)
        out = self._checkout(client, admin, make_book, db, staff)
        clock[0] = datetime(2026, 12, 21, 12)

        res = self._renew(client, admin, out)

        db.expire_all()
        loan = db.query(Loan).one()
        assert (res.status_code, res.json()["at_hard_due_date"]) == (200, told)
        assert (loan.due_at, loan.renewals) == (due, renewals)

    def test_a_loan_due_before_a_passed_hard_due_date_renews_to_nothing_and_is_charged_once(
        self, client, admin, make_book, db, staff, clock
    ):
        """Due 1 December under a date of 15 December, renewed on 21 December:
        renewing onto the passed date would spend a renewal and leave the loan
        overdue, and the fee frozen first would be charged again at the return."""
        for key, value in [
            (SettingKey.FEES_ENABLED, "true"),
            (SettingKey.FEE_CURRENCY, "EUR"),
            (SettingKey.LIBRARY_TIME_ZONE, "Europe/Berlin"),
        ]:
            settings_store.set_value(db, key, value)
        fees.set_rule(
            db, (None, None), FeeTermsIn(per=FeePer.DAY, amount_minor=50), admin["user"]["id"], FEE_NOW
        )
        db.commit()
        self._terms_for(client, admin, staff, hard_due_on="2026-12-15")
        out = self._checkout(client, admin, make_book, db, staff)
        db.query(Loan).one().due_at = self.START
        db.commit()
        clock[0] = datetime(2026, 12, 21, 12)

        res = self._renew(client, admin, out)
        db.expire_all()
        loan = db.query(Loan).one()
        assert (res.status_code, res.json()["at_hard_due_date"]) == (200, True)
        assert (loan.due_at, loan.renewals) == (self.START, 0)

        book_id = out.json()["copies"][0]["book_id"]
        client.post(f"{DESK}/return", json={"book_id": book_id}, headers=admin["headers"])
        db.expire_all()
        assert [fee.late_days for fee in db.query(Fee)] == [20]

    def test_a_renewal_of_a_loan_due_after_the_hard_due_date_is_flagged_at_the_desk(
        self, client, admin, make_book, db, staff, clock
    ):
        """Lent before the date was entered, so due after it: the renewal adds
        nothing, and the desk says why rather than answering a bare done."""
        self._terms_for(client, admin, staff)
        out = self._checkout(client, admin, make_book, db, staff)
        self._terms_for(client, admin, staff, hard_due_on="2026-12-15")
        clock[0] = self.START + timedelta(days=1)

        res = self._renew(client, admin, out)

        assert (res.status_code, res.json()["at_hard_due_date"]) == (200, True)
        assert self._due(db) == self.START + timedelta(days=28)

    def test_a_closure_moves_a_loan_due_at_the_hard_due_date_back_to_the_last_open_day_before_it(
        self, client, admin, make_book, db, staff, clock
    ):
        """Due at Friday's closing under a term ending Sunday 20 December;
        Friday is then closed, so the loan falls due on Thursday, not Monday."""
        self._open_weekdays_in_berlin(db)
        self._terms_for(client, admin, staff, hard_due_on="2026-12-20")
        self._checkout(client, admin, make_book, db, staff)
        self._open_weekdays_in_berlin(db, "2026-12-18")

        res = client.post(CLOSED_DAYS, json={"days": ["2026-12-18"]}, headers=admin["headers"])

        assert (res.json()["moved"], self._due(db)) == (1, datetime(2026, 12, 17, 17))


class TestTheDeskChoosesAndEditsADueDate:
    """Ticket 857, owner Q384: whoever may lend at the desk picks the due date
    at the checkout and edits an open loan's, never past the hard due date of
    the borrower's terms; the loan keeps the edit. No hours or zone stored, so
    the hard due date caps at 23:59 UTC on its day. The desk's clock is held."""

    START = datetime(2026, 12, 1, 12)
    HARD = "2026-12-20"

    @pytest.fixture
    def clock(self, monkeypatch) -> list[datetime]:
        held = [self.START]
        monkeypatch.setattr(loans_module, "_now", lambda: held[0])
        return held

    @pytest.fixture
    def patron(self, client, admin, db) -> dict:
        """A patron whose category's terms end on `HARD`."""
        library_mode(db)
        category = PatronCategory(name="Students", created_at=FEE_NOW)
        db.add(category)
        db.commit()
        body = _terms(loan_period_days=28, renewals_allowed=2, hard_due_on=self.HARD)
        assert client.put(f"{TERMS}/{category.id}", json=body, headers=admin["headers"]).status_code == 200
        made = _a_patron(client, admin)
        db.get(Patron, made["id"]).category_id = category.id
        db.commit()
        return made

    @staticmethod
    def _checkout(client, headers, make_book, admin, patron, **due):
        book_id = make_book(admin["headers"])["id"]
        body = {"book_id": book_id, "card_number": patron["card_number"]} | due
        return client.post(f"{DESK}/checkout", json=body, headers=headers)

    @staticmethod
    def _loan(db) -> Loan:
        db.expire_all()
        return db.query(Loan).one()

    def test_a_member_at_the_desk_lends_due_on_the_date_picked(
        self, client, admin, member, make_book, db, patron, clock
    ):
        res = self._checkout(
            client, member["headers"], make_book, admin, patron, due_at="2026-12-10T22:59:59Z"
        )

        assert (res.status_code, self._loan(db).due_at) == (200, datetime(2026, 12, 10, 22, 59, 59))

    def test_a_date_picked_past_the_hard_due_date_is_refused_and_lends_nothing(
        self, client, admin, make_book, db, patron, clock
    ):
        res = self._checkout(
            client, admin["headers"], make_book, admin, patron, due_at="2026-12-21T22:59:59Z"
        )

        assert (res.status_code, res.json()["detail"][0]["type"]) == (422, loans_module.PAST_HARD_DUE_DATE)
        assert db.query(Loan).count() == 0

    def test_a_date_picked_on_the_hard_due_date_is_shortened_to_its_end(
        self, client, admin, make_book, db, patron, clock
    ):
        """The date input sends the day's last second, after the cap."""
        res = self._checkout(
            client, admin["headers"], make_book, admin, patron, due_at="2026-12-20T23:59:59Z"
        )

        assert (res.status_code, self._loan(db).due_at) == (200, datetime(2026, 12, 20, 23, 59))

    @staticmethod
    def _edit(client, headers, loan_id: int, due_at: str):
        return client.put(f"/api/loans/{loan_id}/due", json={"due_at": due_at}, headers=headers)

    @staticmethod
    def _edits(db) -> list[tuple[str | None, str | None, int]]:
        """The due date edits in the staff action log: before, after and who."""
        db.expire_all()
        edits = db.query(StaffActionEntry).filter_by(action=StaffAction.DUE_DATE_EDITED)
        rows = edits.order_by(StaffActionEntry.id)
        return [(row.before, row.after, row.by_user_id) for row in rows]

    def test_an_open_loans_date_is_edited_and_every_edit_is_kept_with_who_made_it(
        self, client, admin, make_book, db, patron, clock
    ):
        self._checkout(client, admin["headers"], make_book, admin, patron)
        loan = self._loan(db)
        before = loan.due_at
        assert before is not None
        clock[0] = self.START + timedelta(days=2)

        first = self._edit(client, admin["headers"], loan.id, "2026-12-08T12:00:00Z")
        second = self._edit(client, admin["headers"], loan.id, "2026-12-09T12:00:00Z")

        assert (first.status_code, second.json()["due_at"][:16]) == (200, "2026-12-09T12:00")
        assert self._edits(db) == [
            (f"{before.isoformat()}Z", "2026-12-08T12:00:00Z", admin["user"]["id"]),
            ("2026-12-08T12:00:00Z", "2026-12-09T12:00:00Z", admin["user"]["id"]),
        ]
        assert (self._loan(db).due_at, self._loan(db).renewals) == (datetime(2026, 12, 9, 12), 0)

    def test_the_loan_retention_prune_leaves_a_loans_edits_in_the_log(
        self, client, admin, make_book, db, patron, clock
    ):
        """Owner, Q404: the log names the loan by id and keeps its own twelve months."""
        self._checkout(client, admin["headers"], make_book, admin, patron)
        loan_id = self._loan(db).id
        self._edit(client, admin["headers"], loan_id, "2026-12-08T12:00:00Z")
        client.put(f"/api/loans/{loan_id}/return", headers=admin["headers"])

        pruned = lending.prune_closed_before(db, clock[0] + timedelta(days=1))
        db.commit()

        on_loans = db.query(StaffActionEntry).filter(StaffActionEntry.loan_id.is_not(None))
        kept = [(row.action, row.loan_id) for row in on_loans.order_by(StaffActionEntry.id)]
        assert (pruned, kept) == (1, [("due_date_edited", loan_id), ("loan_returned", loan_id)])

    def test_a_patron_who_forgets_returned_loans_is_named_by_no_entry_of_that_loan(
        self, client, admin, make_book, db, patron, clock
    ):
        """Q389 and Q406: the log names the loan alone, so forgetting the loan's
        borrower on its return cuts the last link between them."""
        self._checkout(client, admin["headers"], make_book, admin, patron)
        loan_id = self._loan(db).id
        self._edit(client, admin["headers"], loan_id, "2026-12-08T12:00:00Z")
        forget = {"forgets_returned_loans": True}
        res = client.patch(f"/api/patrons/{patron['id']}", json=forget, headers=admin["headers"])
        assert res.status_code == 200, res.text

        assert client.put(f"/api/loans/{loan_id}/return", headers=admin["headers"]).status_code == 200

        db.expire_all()
        named = [(row.patron_id, row.loan_id) for row in db.query(StaffActionEntry) if row.loan_id == loan_id]
        assert (db.get(Loan, loan_id).loaned_to_patron_id, named) == (
            None,
            [(None, loan_id), (None, loan_id)],
        )

    def test_an_edit_on_the_hard_due_date_is_shortened_to_its_end(
        self, client, admin, make_book, db, patron, clock
    ):
        self._checkout(client, admin["headers"], make_book, admin, patron)

        res = self._edit(client, admin["headers"], self._loan(db).id, "2026-12-20T23:59:59Z")

        assert (res.status_code, self._loan(db).due_at) == (200, datetime(2026, 12, 20, 23, 59))

    def test_a_book_page_lend_past_the_hard_due_date_is_refused_and_lends_nothing(
        self, client, admin, make_book, db, patron, clock
    ):
        """Owner, Q386: every typed date is held to it, not the desk's alone."""
        body = {"book_id": make_book(admin["headers"])["id"], "loaned_to_patron_id": patron["id"]}

        res = client.post(
            "/api/loans", json=body | {"due_at": "2026-12-21T22:59:59Z"}, headers=admin["headers"]
        )

        assert (res.status_code, res.json()["detail"][0]["type"]) == (422, loans_module.PAST_HARD_DUE_DATE)
        assert db.query(Loan).count() == 0

    def test_a_book_page_lend_on_the_hard_due_date_is_shortened_to_its_end(
        self, client, admin, make_book, db, patron, clock
    ):
        body = {"book_id": make_book(admin["headers"])["id"], "loaned_to_patron_id": patron["id"]}

        res = client.post(
            "/api/loans", json=body | {"due_at": "2026-12-20T23:59:59Z"}, headers=admin["headers"]
        )

        assert (res.status_code, self._loan(db).due_at) == (201, datetime(2026, 12, 20, 23, 59))

    def test_a_desk_date_before_today_is_refused_and_lends_nothing(
        self, client, admin, make_book, db, patron, clock
    ):
        """Owner, Q387: yesterday's last second, with no zone stored, is a day before today in UTC."""
        res = self._checkout(
            client, admin["headers"], make_book, admin, patron, due_at="2026-11-30T23:59:59Z"
        )

        assert (res.status_code, res.json()["detail"][0]["type"]) == (422, loans_module.DUE_IN_THE_PAST)
        assert db.query(Loan).count() == 0

    def test_a_desk_date_of_today_lends_due_at_its_last_second(
        self, client, admin, make_book, db, patron, clock
    ):
        res = self._checkout(
            client, admin["headers"], make_book, admin, patron, due_at="2026-12-01T23:59:59Z"
        )

        assert (res.status_code, self._loan(db).due_at) == (200, datetime(2026, 12, 1, 23, 59, 59))

    def test_a_book_page_date_before_today_is_refused_and_lends_nothing(
        self, client, admin, make_book, db, patron, clock
    ):
        body = {"book_id": make_book(admin["headers"])["id"], "loaned_to_name": "Kim"}

        res = client.post(
            "/api/loans", json=body | {"due_at": "2025-12-10T12:00:00Z"}, headers=admin["headers"]
        )

        assert (res.status_code, res.json()["detail"][0]["type"]) == (422, loans_module.DUE_IN_THE_PAST)
        assert db.query(Loan).count() == 0

    def test_an_edit_to_a_date_before_today_is_refused_and_keeps_the_date(
        self, client, admin, make_book, db, patron, clock
    ):
        self._checkout(client, admin["headers"], make_book, admin, patron)
        before = self._loan(db).due_at

        res = self._edit(client, admin["headers"], self._loan(db).id, "2025-12-10T12:00:00Z")

        assert (res.status_code, res.json()["detail"][0]["type"]) == (422, loans_module.DUE_IN_THE_PAST)
        assert (self._loan(db).due_at, self._edits(db)) == (before, [])

    def test_a_member_may_not_edit_a_loan_made_to_another(
        self, client, admin, member, make_book, db, patron, clock
    ):
        """Owner, Q388: as the desk's renewal, another member may not change what the patron owes."""
        self._checkout(client, admin["headers"], make_book, admin, patron)

        res = self._edit(client, member["headers"], self._loan(db).id, "2026-12-08T12:00:00Z")

        assert (res.status_code, self._edits(db)) == (403, [])

    def test_a_member_in_library_mode_edits_a_loan_made_to_them(
        self, client, admin, member, make_book, db, patron, clock
    ):
        body = {"book_id": make_book(admin["headers"])["id"], "loaned_to_user_id": member["user"]["id"]}
        assert client.post("/api/loans", json=body, headers=admin["headers"]).status_code == 201

        res = self._edit(client, member["headers"], self._loan(db).id, "2026-12-08T12:00:00Z")

        assert (res.status_code, self._loan(db).due_at) == (200, datetime(2026, 12, 8, 12))

    def test_an_edit_of_a_loan_a_patron_waits_for_is_refused_wanted(
        self, client, admin, make_book, db, patron, clock
    ):
        """Owner, Q388: the queue's one pressure on a loan out holds against an edit too."""
        self._checkout(client, admin["headers"], make_book, admin, patron)
        loan = self._loan(db)
        waiting = _a_patron(client, admin, "C2")
        db.get(Patron, waiting["id"]).category_id = db.get(Patron, patron["id"]).category_id
        db.commit()
        hold = {"book_id": loan.book_id, "patron_id": waiting["id"]}
        assert client.post("/api/holds", json=hold, headers=admin["headers"]).status_code == 201

        res = self._edit(client, admin["headers"], loan.id, "2026-12-08T12:00:00Z")

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "wanted")
        assert self._edits(db) == []

    def test_an_edit_of_a_loan_claimed_returned_is_refused_claimed_returned(
        self, client, admin, make_book, db, patron, clock
    ):
        self._checkout(client, admin["headers"], make_book, admin, patron)
        loan = self._loan(db)
        loan.claimed_returned_at = clock[0]
        loan.claimed_by_user_id = admin["user"]["id"]
        db.commit()

        res = self._edit(client, admin["headers"], loan.id, "2026-12-08T12:00:00Z")

        assert (res.status_code, res.json()["detail"]["code"]) == (409, lending.CLAIMED_RETURNED)
        assert self._edits(db) == []

    def test_an_edit_of_a_loan_with_every_renewal_spent_is_made(
        self, client, admin, make_book, db, patron, clock
    ):
        """Owner, Q388: an edit skips the renewal count, unlike a renewal."""
        self._checkout(client, admin["headers"], make_book, admin, patron)
        loan = self._loan(db)
        loan.renewals = 2
        db.commit()

        res = self._edit(client, admin["headers"], loan.id, "2026-12-08T12:00:00Z")

        assert (res.status_code, self._loan(db).due_at) == (200, datetime(2026, 12, 8, 12))

    def test_a_member_asking_for_an_approval_copy_past_the_hard_due_date_is_refused_and_files_nothing(
        self, client, admin, member, make_book, db, patron, clock
    ):
        """Owner, Q386: a lend that files a request holds its typed date as every lend does."""
        book = _on_an_approval_shelf(client, admin, make_book(admin["headers"]))
        body = {"book_id": book["id"], "card_number": patron["card_number"], "due_at": "2026-12-21T22:59:59Z"}

        res = client.post(f"{DESK}/checkout", json=body, headers=member["headers"])

        assert (res.status_code, res.json()["detail"][0]["type"]) == (422, loans_module.PAST_HARD_DUE_DATE)
        assert db.query(LoanRequest).count() == 0

    def test_a_member_asking_for_an_approval_copy_on_the_hard_due_date_files_it_shortened_to_its_end(
        self, client, admin, member, make_book, db, patron, clock
    ):
        """Owner, Q386: the request asks for the held date, not the one typed."""
        book = _on_an_approval_shelf(client, admin, make_book(admin["headers"]))
        body = {"book_id": book["id"], "card_number": patron["card_number"], "due_at": "2026-12-20T23:59:59Z"}

        res = client.post(f"{DESK}/checkout", json=body, headers=member["headers"])

        assert (res.status_code, db.query(LoanRequest).one().due_at) == (202, datetime(2026, 12, 20, 23, 59))

    def test_a_desk_date_before_today_in_the_librarys_zone_is_refused(
        self, client, admin, make_book, db, patron, clock
    ):
        """Owner, Q387: at 23:30 UTC on 1 December it is 2 December in Berlin,
        so the 1st's last second there is a day before today, though UTC still
        reads it as today."""
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "Europe/Berlin")
        db.commit()
        clock[0] = datetime(2026, 12, 1, 23, 30)

        res = self._checkout(
            client, admin["headers"], make_book, admin, patron, due_at="2026-12-01T22:59:59Z"
        )

        assert (res.status_code, res.json()["detail"][0]["type"]) == (422, loans_module.DUE_IN_THE_PAST)

    def test_an_edit_of_a_reading_room_loan_is_refused_reading_room_due(
        self, client, admin, make_book, db, patron, clock
    ):
        self._checkout(client, admin["headers"], make_book, admin, patron)
        loan = self._loan(db)
        loan.in_building = True
        db.commit()

        res = self._edit(client, admin["headers"], loan.id, "2026-12-08T12:00:00Z")

        assert (res.status_code, res.json()["detail"][0]["type"]) == (422, loans_module.READING_ROOM_DUE)
        assert self._edits(db) == []

    def test_an_edit_of_a_loan_of_a_copy_the_caller_cannot_see_is_404(
        self, client, admin, member, make_book, db, clock
    ):
        library_mode(db)
        book = make_book(member["headers"])
        lent = {"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]}
        assert client.post("/api/loans", json=lent, headers=member["headers"]).status_code == 201
        db.get(Book, book["id"]).is_private = True
        db.commit()

        res = self._edit(client, admin["headers"], self._loan(db).id, "2026-12-08T12:00:00Z")

        assert (res.status_code, self._edits(db)) == (404, [])

    def test_a_date_picked_on_the_record_lends_due_then(self, client, admin, make_book, db, patron, clock):
        book_id = make_book(admin["headers"])["id"]
        body = {"book_id": book_id, "due_at": "2026-12-10T22:59:59Z"}

        res = client.post(f"{DESK}/patrons/{patron['id']}", json=body, headers=admin["headers"])

        assert (res.status_code, self._loan(db).due_at) == (200, datetime(2026, 12, 10, 22, 59, 59))

    def test_a_date_picked_on_a_device_holding_the_patron_lends_due_then(
        self, client, admin, make_book, db, patron, clock
    ):
        code, _ = desk_holds.mint(db, patron["id"], clock[0])
        spent = desk_holds.spend(db, code, clock[0])
        db.commit()
        assert spent is not None
        body = {
            "hold": spent[0],
            "book_id": make_book(admin["headers"])["id"],
            "due_at": "2026-12-10T22:59:59Z",
        }

        res = client.post(f"{DESK}/held", json=body, headers=admin["headers"])

        assert (res.status_code, self._loan(db).due_at) == (200, datetime(2026, 12, 10, 22, 59, 59))

    def test_an_edit_past_the_hard_due_date_is_refused_and_keeps_the_date(
        self, client, admin, make_book, db, patron, clock
    ):
        self._checkout(client, admin["headers"], make_book, admin, patron)
        loan = self._loan(db)
        before = loan.due_at

        res = client.put(
            f"/api/loans/{loan.id}/due", json={"due_at": "2027-01-04T12:00:00Z"}, headers=admin["headers"]
        )

        assert (res.status_code, res.json()["detail"][0]["type"]) == (422, loans_module.PAST_HARD_DUE_DATE)
        assert (self._loan(db).due_at, self._edits(db)) == (before, [])

    def test_a_household_member_may_not_edit_a_due_date(self, client, admin, member, loan):
        res = client.put(
            f"/api/loans/{loan['id']}/due", json={"due_at": "2027-01-04T12:00:00Z"}, headers=member["headers"]
        )

        assert res.status_code == 403

    def test_a_returned_loans_date_is_not_edited(self, client, admin, loan):
        client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])

        res = client.put(
            f"/api/loans/{loan['id']}/due", json={"due_at": "2027-01-04T12:00:00Z"}, headers=admin["headers"]
        )

        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.NOT_OUT)


BLOCKS = "/api/patron-records/{}/blocks"


class TestABlockedPatronBorrowsNothing:
    """A block in force refuses every lend to the patron, 409 `patron_blocked`,
    and nothing passes it (ticket 851, owner Q390); a renewal is never refused."""

    @pytest.fixture
    def patron(self, client, admin, db) -> dict:
        library_mode(db)
        db.commit()
        return _a_patron(client, admin)

    @staticmethod
    def _block(client, admin, patron: dict, **body) -> dict:
        res = client.post(
            BLOCKS.format(patron["id"]), json={"reason": "Damaged two books"} | body, headers=admin["headers"]
        )
        assert res.status_code == 201, res.text
        return res.json()

    @staticmethod
    def _checkout(client, headers, book_id: int, patron: dict, **extra):
        body = {"book_id": book_id, "card_number": patron["card_number"]} | extra
        return client.post(f"{DESK}/checkout", json=body, headers=headers)

    @staticmethod
    def _refused(res) -> tuple[int, str]:
        return res.status_code, res.json()["detail"]["code"]

    def test_a_desk_checkout_is_refused_and_lends_nothing(self, client, admin, book, db, patron):
        self._block(client, admin, patron)

        res = self._checkout(client, admin["headers"], book["id"], patron)

        assert self._refused(res) == (409, loans_module.PATRON_BLOCKED)
        assert db.query(Loan).count() == 0

    def test_no_acknowledgement_passes_it_an_admins_included(self, client, admin, book, patron):
        self._block(client, admin, patron)
        every = {"acknowledge_not_lendable": True, "acknowledge_fees_due": True, "acknowledge_limit": True}

        res = self._checkout(client, admin["headers"], book["id"], patron, **every)

        assert self._refused(res) == (409, loans_module.PATRON_BLOCKED)

    def test_a_self_service_station_is_refused(self, client, admin, book, patron):
        self._block(client, admin, patron)

        res = self._checkout(client, _station_for(client, admin), book["id"], patron)

        assert self._refused(res) == (409, loans_module.PATRON_BLOCKED)

    def test_a_lend_from_the_book_page_is_refused(self, client, admin, book, patron):
        self._block(client, admin, patron)

        body = {"book_id": book["id"], "loaned_to_patron_id": patron["id"]}
        res = client.post("/api/loans", json=body, headers=admin["headers"])

        assert self._refused(res) == (409, loans_module.PATRON_BLOCKED)

    def test_the_refusal_names_neither_the_reason_nor_the_message(self, client, admin, book, patron):
        self._block(client, admin, patron, reason="Shouted at staff", message="Please call us")

        res = self._checkout(client, admin["headers"], book["id"], patron)

        assert self._refused(res) == (409, loans_module.PATRON_BLOCKED)
        assert ("Shouted" in res.text, "Please call" in res.text) == (False, False)

    def test_a_block_past_its_last_day_lends(self, client, admin, book, db, patron):
        self._block(client, admin, patron)
        db.query(PatronBlock).one().ends_on = _utc_now().date() - timedelta(days=2)
        db.commit()

        assert self._checkout(client, admin["headers"], book["id"], patron).status_code == 200

    def test_a_lifted_block_lends(self, client, admin, book, patron):
        placed = self._block(client, admin, patron)
        lifted = client.post(f"{BLOCKS.format(patron['id'])}/{placed['id']}/lift", headers=admin["headers"])

        assert lifted.status_code == 200, lifted.text
        assert self._checkout(client, admin["headers"], book["id"], patron).status_code == 200

    def test_a_copy_put_aside_for_the_patron_is_not_collected(self, client, admin, book, db, patron):
        pickup = a_pickup(db, book["id"], PickupState.READY, patron_id=patron["id"])
        self._block(client, admin, patron)

        res = self._checkout(client, admin["headers"], book["id"], patron)

        assert self._refused(res) == (409, loans_module.PATRON_BLOCKED)
        db.expire_all()
        assert (db.get(Pickup, pickup.id).state, db.query(Loan).count()) == (PickupState.READY, 0)

    def test_a_request_naming_the_patron_is_not_approved(self, client, admin, member, make_book, db, patron):
        shelved = _on_an_approval_shelf(client, admin, make_book(admin["headers"], title="Asked"))
        asked = _ask_to_lend(client, member, shelved, loaned_to_name=None, loaned_to_patron_id=patron["id"])
        self._block(client, admin, patron)

        res = client.post(f"/api/loans/requests/{asked['id']}/approve", headers=admin["headers"])

        assert self._refused(res) == (409, loans_module.PATRON_BLOCKED)
        assert db.query(Pickup).count() == 0

    def test_a_hold_placed_at_the_desk_is_refused_and_writes_none(self, client, admin, book, db, patron):
        _lend_to_a_name(client, admin, book["id"])
        self._block(client, admin, patron)

        body = {"book_id": book["id"], "patron_id": patron["id"]}
        res = client.post("/api/holds", json=body, headers=admin["headers"])

        assert self._refused(res) == (409, loans_module.PATRON_BLOCKED)
        assert db.query(Hold).count() == 0

    def test_a_lifted_block_takes_a_hold(self, client, admin, book, patron):
        _lend_to_a_name(client, admin, book["id"])
        placed = self._block(client, admin, patron)
        client.post(f"{BLOCKS.format(patron['id'])}/{placed['id']}/lift", headers=admin["headers"])

        body = {"book_id": book["id"], "patron_id": patron["id"]}
        res = client.post("/api/holds", json=body, headers=admin["headers"])

        assert res.status_code == 201, res.text

    def test_a_renewal_of_a_loan_already_out_is_not_refused(self, client, admin, book, db, patron):
        assert self._checkout(client, admin["headers"], book["id"], patron).status_code == 200
        self._block(client, admin, patron)

        res = client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=admin["headers"])

        assert res.json()["outcome"] == "done", res.text
        assert db.query(Loan).one().renewals == 1

    def test_a_return_is_not_refused(self, client, admin, book, db, patron):
        assert self._checkout(client, admin["headers"], book["id"], patron).status_code == 200
        self._block(client, admin, patron)

        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])

        assert res.json()["outcome"] == "done", res.text


class TestTheOverdueCountBlock:
    """A category's `overdue_block_at` refuses a lend once the patron holds that
    many overdue loans, off where the terms name none (ticket 851, Q390)."""

    @pytest.fixture
    def staff(self, db) -> int:
        library_mode(db)
        category = PatronCategory(name="Staff", created_at=FEE_NOW)
        db.add(category)
        db.commit()
        return category.id

    @staticmethod
    def _patron_in(client, admin, db, category_id: int | None, card_number: str = "C1") -> dict:
        patron = _a_patron(client, admin, card_number)
        db.get(Patron, patron["id"]).category_id = category_id
        db.commit()
        return patron

    @staticmethod
    def _late(db, admin, make_book, patron: dict, days: int = 3) -> int:
        """A loan to the patron, due `days` ago and still out."""
        book = make_book(admin["headers"], title="Late")
        loan = Loan(
            book_id=book["id"],
            loaned_to_patron_id=patron["id"],
            loaned_by_user_id=admin["user"]["id"],
            loaned_at=_utc_now() - timedelta(days=days + 14),
            due_at=_utc_now() - timedelta(days=days),
        )
        db.add(loan)
        db.commit()
        return book["id"]

    @staticmethod
    def _checkout(client, admin, make_book, patron: dict):
        body = {"book_id": make_book(admin["headers"])["id"], "card_number": patron["card_number"]}
        return client.post(f"{DESK}/checkout", json=body, headers=admin["headers"])

    def _terms_for(self, client, admin, category_id: int, **terms) -> None:
        res = client.put(f"{TERMS}/{category_id}", json=_terms(**terms), headers=admin["headers"])
        assert res.status_code == 200, res.text

    def test_at_the_count_a_checkout_is_refused(self, client, admin, make_book, db, staff):
        self._terms_for(client, admin, staff, overdue_block_at=2)
        patron = self._patron_in(client, admin, db, staff)
        self._late(db, admin, make_book, patron)
        self._late(db, admin, make_book, patron)

        res = self._checkout(client, admin, make_book, patron)

        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.PATRON_BLOCKED)

    def test_below_the_count_a_checkout_lends(self, client, admin, make_book, db, staff):
        self._terms_for(client, admin, staff, overdue_block_at=2)
        patron = self._patron_in(client, admin, db, staff)
        self._late(db, admin, make_book, patron)

        assert self._checkout(client, admin, make_book, patron).status_code == 200

    def test_it_is_off_where_the_terms_name_none(self, client, admin, make_book, db, staff):
        self._terms_for(client, admin, staff)
        patron = self._patron_in(client, admin, db, staff)
        for _ in range(3):
            self._late(db, admin, make_book, patron)

        assert self._checkout(client, admin, make_book, patron).status_code == 200

    def test_the_count_is_the_patrons_own_categorys(self, client, admin, make_book, db, staff):
        """The default blocks at one; the staff category names none, so its patron borrows."""
        client.put("/api/loans/circulation/rule", json=_terms(overdue_block_at=1), headers=admin["headers"])
        self._terms_for(client, admin, staff)
        staffer = self._patron_in(client, admin, db, staff, "C1")
        other = self._patron_in(client, admin, db, None, "C2")
        self._late(db, admin, make_book, staffer)
        self._late(db, admin, make_book, other)

        answers = [self._checkout(client, admin, make_book, p).status_code for p in (staffer, other)]

        assert answers == [200, 409]

    def test_a_loan_coming_back_ends_it(self, client, admin, make_book, db, staff):
        self._terms_for(client, admin, staff, overdue_block_at=1)
        patron = self._patron_in(client, admin, db, staff)
        late = self._late(db, admin, make_book, patron)
        client.post(f"{DESK}/return", json={"book_id": late}, headers=admin["headers"])

        assert self._checkout(client, admin, make_book, patron).status_code == 200

    def test_a_loan_not_yet_due_does_not_count(self, client, admin, make_book, db, staff):
        self._terms_for(client, admin, staff, overdue_block_at=1)
        patron = self._patron_in(client, admin, db, staff)
        assert self._checkout(client, admin, make_book, patron).status_code == 200

        assert self._checkout(client, admin, make_book, patron).status_code == 200

    def test_a_late_loan_of_a_copy_in_the_trash_does_not_count(self, client, admin, make_book, db, staff):
        self._terms_for(client, admin, staff, overdue_block_at=1)
        patron = self._patron_in(client, admin, db, staff)
        db.get(Book, self._late(db, admin, make_book, patron)).deleted_at = _utc_now()
        db.commit()

        assert self._checkout(client, admin, make_book, patron).status_code == 200

    def test_a_late_loan_claimed_returned_does_not_count(self, client, admin, make_book, db, staff):
        self._terms_for(client, admin, staff, overdue_block_at=1)
        patron = self._patron_in(client, admin, db, staff)
        claimed = db.query(Loan).filter_by(book_id=self._late(db, admin, make_book, patron)).one()
        claimed.claimed_returned_at = _utc_now()
        claimed.claimed_by_user_id = admin["user"]["id"]
        db.commit()

        assert self._checkout(client, admin, make_book, patron).status_code == 200

    def test_at_the_count_a_hold_is_still_placed(self, client, admin, make_book, db, staff):
        """The count refuses at the lend only (Q408): the patron may bring a book back by collection."""
        self._terms_for(client, admin, staff, overdue_block_at=1)
        patron = self._patron_in(client, admin, db, staff)
        self._late(db, admin, make_book, patron)
        wanted = make_book(admin["headers"], title="Wanted")
        _lend_to_a_name(client, admin, wanted["id"])

        body = {"book_id": wanted["id"], "patron_id": patron["id"]}
        res = client.post("/api/holds", json=body, headers=admin["headers"])

        assert res.status_code == 201, res.text

    def test_the_terms_read_back_carry_it(self, client, admin, staff):
        self._terms_for(client, admin, staff, overdue_block_at=3)

        res = client.get(f"{TERMS}/{staff}", headers=admin["headers"])

        assert res.json()["rule"]["overdue_block_at"] == 3

    def test_a_count_of_nought_is_refused(self, client, admin, staff):
        res = client.put(f"{TERMS}/{staff}", json=_terms(overdue_block_at=0), headers=admin["headers"])

        assert res.status_code == 422


class TestALateReturnSuspendsInsteadOfCharging:
    """Terms that suspend a late return write a suspension at the return and charge no
    overdue fee, a fee rule in force notwithstanding (ticket 858, Q394)."""

    @pytest.fixture
    def clock(self, monkeypatch) -> SimpleNamespace:
        held = SimpleNamespace(now=FEE_NOW)
        monkeypatch.setattr(loans_module, "_now", lambda: held.now)
        return held

    @pytest.fixture
    def suspending(self, db, admin, client) -> None:
        """Fees in force at 50 a day, and default terms suspending 2 days a day late, at most 7."""
        for key, value in [
            (SettingKey.LIBRARY_MODE, "true"),
            (SettingKey.FEES_ENABLED, "true"),
            (SettingKey.FEE_CURRENCY, "EUR"),
            (SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna"),
        ]:
            settings_store.set_value(db, key, value)
        TestALateReturnLeavesAFee._rule(db, admin, amount_minor=50)
        terms = _terms(suspension_days_per_late_day=2, suspension_max_days=7)
        res = client.put("/api/loans/circulation/rule", json=terms, headers=admin["headers"])
        assert res.status_code == 200, res.text

    @staticmethod
    def _late(client, admin, book) -> tuple[dict, dict]:
        """A patron and a loan to them due five days before `FEE_NOW`."""
        patron = _register_patron(client, admin)
        loan = TestALateReturnLeavesAFee._lent(client, admin, book, patron)
        return patron, loan

    @staticmethod
    def _suspensions(db) -> list[tuple[str, date | None]]:
        db.expire_all()
        return [(str(block.kind), block.ends_on) for block in db.query(PatronBlock)]

    def test_a_late_desk_return_suspends_and_charges_nothing(
        self, client, admin, book, db, clock, suspending
    ):
        self._late(client, admin, book)

        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])

        assert res.status_code == 200, res.text
        assert self._suspensions(db) == [("suspension", FEE_NOW.date() + timedelta(days=6))]
        assert db.query(Fee).count() == 0

    def test_a_suspended_patron_is_refused_the_next_checkout(
        self, client, admin, book, make_book, db, clock, suspending
    ):
        patron, _ = self._late(client, admin, book)
        client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])

        body = {"book_id": make_book(admin["headers"])["id"], "card_number": patron["card_number"]}
        res = client.post(f"{DESK}/checkout", json=body, headers=admin["headers"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, loans_module.PATRON_BLOCKED)

    def test_a_late_return_on_the_loans_own_page_suspends_the_same(
        self, client, admin, book, db, clock, suspending
    ):
        _, loan = self._late(client, admin, book)

        res = client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])

        assert res.status_code == 200, res.text
        assert self._suspensions(db) == [("suspension", FEE_NOW.date() + timedelta(days=6))]

    def test_a_return_on_time_suspends_nobody(self, client, admin, book, db, clock, suspending):
        TestALateReturnLeavesAFee._lent(
            client, admin, book, _register_patron(client, admin), due=FEE_NOW + timedelta(days=1)
        )
        client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])

        assert self._suspensions(db) == []

    def test_a_late_renewal_suspends_for_the_late_days_and_charges_nothing(
        self, client, admin, book, db, clock, suspending
    ):
        """Owner, Q411: the renewal moves the due date past the late days, so it suspends for them
        then, as the freeze charges them under fees; it stamps no fee rule either."""
        self._late(client, admin, book)

        res = client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=admin["headers"])

        assert res.status_code == 200, res.text
        assert self._suspensions(db) == [("suspension", FEE_NOW.date() + timedelta(days=6))]
        assert (db.query(Fee).count(), db.query(Loan).one().fee_rule_id) == (0, None)

    def test_a_refused_late_renewal_suspends_nobody(self, client, admin, book, db, clock, suspending):
        """The refusal rolls the suspension back with the freeze: the loan is still late, and its
        return will suspend for every day."""
        terms = _terms(renewals_allowed=0, suspension_days_per_late_day=2, suspension_max_days=7)
        client.put("/api/loans/circulation/rule", json=terms, headers=admin["headers"])
        self._late(client, admin, book)

        res = client.post(f"{DESK}/renew", json={"book_id": book["id"]}, headers=admin["headers"])

        assert res.status_code == 409
        assert self._suspensions(db) == []

    def test_a_later_due_date_typed_on_a_late_loan_suspends_for_the_days_so_far(
        self, client, admin, book, db, clock, suspending
    ):
        """As a late renewal does (owner, Q411): the edit moves the due date past the late days."""
        _, loan = self._late(client, admin, book)
        later = (FEE_NOW + timedelta(days=10)).isoformat()

        res = client.put(f"/api/loans/{loan['id']}/due", json={"due_at": later}, headers=admin["headers"])

        assert res.status_code == 200, res.text
        assert self._suspensions(db) == [("suspension", FEE_NOW.date() + timedelta(days=6))]

    def test_a_dated_return_suspends_for_the_days_to_the_day_the_book_came_back(
        self, client, admin, book, db, clock, suspending
    ):
        """Ticket 852: a book drop return dated a day after the due date is one day late, not five."""
        _, loan = self._late(client, admin, book)
        db.get(Loan, loan["id"]).loaned_at = FEE_DUE - timedelta(days=1)
        db.commit()
        back = (FEE_DUE.date() + timedelta(days=1)).isoformat()

        body = {"book_id": book["id"], "returned_on": back}
        res = client.post(f"{DESK}/return", json=body, headers=admin["headers"])

        assert res.status_code == 200, res.text
        assert self._suspensions(db) == [("suspension", FEE_NOW.date() + timedelta(days=1))]

    def test_a_declare_lost_suspends_to_the_cap_however_late(
        self, client, admin, book, db, clock, suspending
    ):
        """Owner, Q412: a day late, and the declare suspends for the cap of seven days."""
        loan = TestALateReturnLeavesAFee._lent(
            client, admin, book, _register_patron(client, admin), due=FEE_NOW - timedelta(days=1)
        )

        res = client.post(f"/api/loans/{loan['id']}/lost", headers=admin["headers"])

        assert res.status_code == 200, res.text
        assert self._suspensions(db) == [("suspension", FEE_NOW.date() + timedelta(days=6))]

    def test_the_suspension_names_the_days_late_and_never_the_book(
        self, client, admin, book, db, clock, suspending
    ):
        """The record shows it to staff whose Shelf may hide the copy, and it outlives retention."""
        self._late(client, admin, book)
        client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])

        db.expire_all()
        assert db.query(PatronBlock).one().reason == f"Days late: 5. Due: {FEE_DUE.date().isoformat()}."

    def test_a_category_that_suspends_beside_a_default_that_charges_suspends_only_its_patrons(
        self, client, admin, book, make_book, db, clock, suspending
    ):
        staff = PatronCategory(name="Staff", created_at=FEE_NOW)
        db.add(staff)
        db.commit()
        for path, terms in [
            ("/api/loans/circulation/rule", _terms()),
            (f"{TERMS}/{staff.id}", _terms(suspension_days_per_late_day=2, suspension_max_days=7)),
        ]:
            assert client.put(path, json=terms, headers=admin["headers"]).status_code == 200
        suspended = _register_patron(client, admin, category_id=staff.id)
        charged = _register_patron(client, admin, card_number="C2")
        other = make_book(admin["headers"])
        for copy, patron in [(book, suspended), (other, charged)]:
            TestALateReturnLeavesAFee._lent(client, admin, copy, patron)
            client.post(f"{DESK}/return", json={"book_id": copy["id"]}, headers=admin["headers"])

        db.expire_all()
        assert [block.patron_id for block in db.query(PatronBlock)] == [suspended["id"]]
        assert [fee.patron_id for fee in db.query(Fee)] == [charged["id"]]

    def test_a_loan_lent_under_suspending_terms_and_returned_after_a_switch_to_fees_owes_neither(
        self, client, admin, book, db, clock, suspending
    ):
        """Charging is stamped at the lend and suspending is read at the return, so this one
        direction of a switch while a loan is out leaves the late days unanswered."""
        self._late(client, admin, book)
        switched = client.put("/api/loans/circulation/rule", json=_terms(), headers=admin["headers"])
        assert switched.status_code == 200

        client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])

        assert (db.query(Fee).count(), self._suspensions(db)) == (0, [])

    def test_the_terms_read_back_carry_the_suspension(self, client, admin, db):
        library_mode(db)
        terms = _terms(suspension_days_per_late_day=3, suspension_max_days=30)
        client.put("/api/loans/circulation/rule", json=terms, headers=admin["headers"])

        rule = client.get("/api/loans/circulation", headers=admin["headers"]).json()["rule"]

        assert (rule["suspension_days_per_late_day"], rule["suspension_max_days"]) == (3, 30)

    @pytest.mark.parametrize(
        "half", [{"suspension_days_per_late_day": 2}, {"suspension_max_days": 7}], ids=["no cap", "no rate"]
    )
    def test_half_a_suspension_is_refused(self, client, admin, db, half):
        library_mode(db)

        res = client.put("/api/loans/circulation/rule", json=_terms(**half), headers=admin["headers"])

        assert res.status_code == 422

    def test_a_collections_terms_take_no_suspension(self, client, admin, db):
        library_mode(db)
        shelf = Collection(name="Atlas", name_folded="atlas")
        db.add(shelf)
        db.commit()
        terms = SHELF_TERMS | {"suspension_days_per_late_day": 2, "suspension_max_days": 7}

        res = client.put(f"{SHELVES}/{shelf.id}", json=terms, headers=admin["headers"])

        assert res.status_code == 422


class TestALoanSettingsChangeIsLogged:
    """Owner Q406: a default term or the retention period moved is in the staff
    action log with its values, all numbers; a category's terms by the request."""

    @staticmethod
    def _logged(db) -> list[tuple]:
        db.expire_all()
        changed = db.query(StaffActionEntry).filter_by(action=StaffAction.SETTING_CHANGED)
        return [(row.field, row.before, row.after) for row in changed.order_by(StaffActionEntry.id)]

    def test_a_default_term_moved_is_logged_with_its_values_and_one_saved_again_is_not(
        self, client, admin, db
    ):
        for _ in range(2):
            res = client.put("/api/loans/circulation/rule", json=_terms(), headers=admin["headers"])
            assert res.status_code == 200, res.text

        moved = [
            ("loan_period_days", "28", "14"),
            ("renewals_allowed", "2", "1"),
            ("max_open_requests", "5", None),
        ]
        assert self._logged(db) == moved

    def test_the_retention_period_moved_is_logged_from_for_ever_to_its_days(self, client, admin, db):
        res = client.put("/api/loans/circulation/retention", json={"days": 30}, headers=admin["headers"])

        assert res.status_code == 200, res.text
        assert self._logged(db) == [(loans_module.RETENTION_DAYS, None, "30")]
