"""Tests for routers/patrons.py: the admin's patron register, and the member's
two doors at the desk, the search and the registration."""

import json
import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

import accession
import circulation
import fees
import labels
import lifecycle
import mailer
import patron_access
import patron_data
import patron_import
import routers.patrons as patrons_router
import settings_store
from dependencies import NUL_REFUSED
from enums import (
    FeeKind,
    HoldSource,
    HoldState,
    PatronMessageKind,
    PickupSource,
    PickupState,
    PrintRole,
    SettingKey,
)
from models import (
    PATRON_FIELD_VALUE_MAX,
    PATRON_FIELDS_MAX,
    Book,
    BorrowerYear,
    Fee,
    Hold,
    Loan,
    LoanRequest,
    Patron,
    PatronAccount,
    PatronBlock,
    PatronCategory,
    PatronCode,
    PatronField,
    PatronFieldValue,
    PatronListEntry,
    PatronMessage,
    PatronSession,
    Pickup,
    PrintJob,
    PrintJobItem,
    PurchaseSuggestion,
    RecordReport,
    RefusedRequest,
    TallyMonth,
    User,
    WithdrawnCardNumber,
)
from ratelimit import LABEL_LIMIT, LABEL_PLAN_LIMIT, label_limiter, label_plan_limiter
from schemas.patron import PatronUpdate
from schemas.patron_record import LEFT_OUT, PatronExportOut
from tests.helpers import a_pickup, proxy_headers

#: The guards here a builder runs before each commit, the structural run (`corpus.py`).
STRUCTURAL_GUARDS = ("TestEveryPatronTableIsAccountedFor",)

URL = "/api/patrons"
SEARCH = f"{URL}/search"
PAT = {
    "card_number": "C1",
    "surname": "Lee",
    "given_names": "Pat",
    "email": "pat@example.org",
    "city": "Graz",
}
CARDS = f"{URL}/cards"
CARD_STOCK = "ID-1, A4"
CARD_JOB = {"patron_ids": [1], "stock": CARD_STOCK}

#: Every route the router serves, with a body each would accept.
ROUTES = [
    ("post", SEARCH, {"q": "pat"}),
    ("post", f"{CARDS}/plan", CARD_JOB),
    ("post", f"{CARDS}/pdf", CARD_JOB),
    ("post", URL, PAT),
    ("post", f"{URL}/batch", {"patron_ids": [1], "expires_on": None}),
    ("post", f"{URL}/import/preview", None),
    ("post", f"{URL}/import", None),
    ("get", f"{URL}/fields", None),
    ("post", f"{URL}/fields", {"name": "School"}),
    ("patch", f"{URL}/fields/1", {"name": "Club"}),
    ("delete", f"{URL}/fields/1", None),
    ("get", f"{URL}/actions", None),
    ("get", f"{URL}/1", None),
    ("patch", f"{URL}/1", {"surname": "Roe"}),
    ("post", f"{URL}/1/card", None),
    ("put", f"{URL}/1/guarantor", {"card_number": "C2"}),
    ("delete", f"{URL}/1/guarantor", None),
    ("delete", f"{URL}/1/lock", None),
    ("post", f"{URL}/1/invite", {"delivery": "slip"}),
    ("post", f"{URL}/1/reset", {"delivery": "slip"}),
    ("delete", f"{URL}/1/account", None),
    ("delete", f"{URL}/1", None),
]


def _call(client, method: str, url: str, body, headers=None):
    kwargs = {"headers": headers or {}}
    if body is not None:
        kwargs["json"] = body
    return getattr(client, method)(url, **kwargs)


def _register(client, admin, **overrides) -> dict:
    res = client.post(URL, json=PAT | overrides, headers=admin["headers"])
    assert res.status_code == 201, res.text
    return res.json()


class TestOnlyAnAdminReachesIt:
    @pytest.mark.parametrize(("method", "url", "body"), ROUTES)
    def test_no_session_is_a_401(self, client, admin, method, url, body):
        _register(client, admin)
        assert _call(client, method, url, body).status_code == 401

    @pytest.mark.parametrize(("method", "url", "body"), ROUTES)
    def test_a_member_is_a_403(self, client, admin, member, method, url, body):
        _register(client, admin)
        assert _call(client, method, url, body, member["headers"]).status_code == 403

    def test_a_member_learns_nothing_about_an_id_that_does_not_exist(self, client, member):
        """403 before the lookup, so a missing id answers what an existing one does."""
        assert client.get(f"{URL}/999", headers=member["headers"]).status_code == 403

    def test_every_route_on_the_router_is_in_the_table_above(self):
        """This module's router alone: the ledger's routes share its prefix
        and are pinned by `tests/routers/test_fees.py`'s own table."""
        from main import iter_api_routes
        from routers.patrons import router

        served = {
            (method.lower(), route.path)
            for route in iter_api_routes(router.routes)
            for method in route.methods or ()
        }
        assert served == {
            ("post", SEARCH),
            ("post", f"{CARDS}/plan"),
            ("post", f"{CARDS}/pdf"),
            ("post", URL),
            ("get", f"{URL}/fields"),
            ("post", f"{URL}/fields"),
            ("patch", f"{URL}/fields/{{field_id}}"),
            ("delete", f"{URL}/fields/{{field_id}}"),
            ("get", f"{URL}/actions"),
            ("post", f"{URL}/batch"),
            ("post", f"{URL}/import/preview"),
            ("post", f"{URL}/import"),
            ("get", f"{URL}/{{patron_id}}"),
            ("patch", f"{URL}/{{patron_id}}"),
            ("post", f"{URL}/{{patron_id}}/card"),
            ("put", f"{URL}/{{patron_id}}/guarantor"),
            ("delete", f"{URL}/{{patron_id}}/guarantor"),
            ("delete", f"{URL}/{{patron_id}}/lock"),
            ("delete", f"{URL}/{{patron_id}}"),
            ("post", f"{URL}/{{patron_id}}/invite"),
            ("post", f"{URL}/{{patron_id}}/reset"),
            ("delete", f"{URL}/{{patron_id}}/account"),
        }


class TestTheImportDoor:
    """`patron_import` decides each row (`tests/test_patron_import.py`); the door answers."""

    def _send(self, client, admin, content: bytes, categories: str | None = None, path: str = "/import"):
        files = {"file": ("patrons.csv", content, "text/csv")}
        data = {} if categories is None else {"categories": categories}
        return client.post(f"{URL}{path}", files=files, data=data, headers=admin["headers"])

    def _category(self, db, name: str, retired: bool = False) -> int:
        at = datetime(2026, 12, 19, 9, 0)
        category = PatronCategory(name=name, created_at=at, retired_at=at if retired else None)
        db.add(category)
        db.commit()
        return category.id

    def test_the_answer_reports_the_imported_and_the_refused_rows(self, client, admin):
        _register(client, admin, card_number="C1")

        res = self._send(client, admin, b"surname,card number\nRoe,C1\nDoe,D1\n")

        assert res.status_code == 200, res.text
        assert res.json() == {
            "imported": 1,
            "cards_issued": 0,
            "refused": [
                {"row": 2, "reason": "taken", "card_number": "C1", "fields": [], "category_code": None}
            ],
            "possible_duplicates": [],
            "ignored_columns": [],
        }

    def test_the_preview_lists_each_category_code_with_its_rows_and_the_category_it_names(
        self, client, db, admin, library
    ):
        child = self._category(db, "j")

        text = b"surname,categorycode\nRoe,PT\nDoe,J\nPoe,PT\n"
        res = self._send(client, admin, text, path="/import/preview")

        assert res.status_code == 200, res.text
        assert res.json() == {
            "rows": 3,
            "codes": [
                {"category_code": "PT", "rows": 2, "named_category_id": None},
                {"category_code": "J", "rows": 1, "named_category_id": child},
            ],
        }

    def test_the_import_gives_each_mapped_code_its_category_and_refuses_an_unmapped_one(
        self, client, db, admin, library
    ):
        adult = self._category(db, "Erwachsene")

        text = b"surname,card number,categorycode\nRoe,C1,PT\nDoe,C2,J\n"
        res = self._send(client, admin, text, json.dumps({"PT": adult}))

        assert res.status_code == 200, res.text
        assert res.json()["refused"] == [
            {"row": 3, "reason": "unmapped_category", "card_number": "C2", "fields": [], "category_code": "J"}
        ]
        assert db.scalar(select(Patron.category_id).where(Patron.card_number == "C1")) == adult

    @pytest.mark.parametrize("mapped", ["retired", "unknown", "past the integer range", "not an object"])
    def test_a_mapping_naming_no_current_category_is_a_400_with_a_string_detail_and_stores_nothing(
        self, client, db, admin, library, mapped
    ):
        retired = self._category(db, "Old", retired=True)
        categories = {
            "retired": {"PT": retired},
            "unknown": {"PT": retired + 1},
            "past the integer range": {"PT": 2**63},
        }.get(mapped, ["PT"])

        res = self._send(client, admin, b"surname,categorycode\nRoe,PT\n", json.dumps(categories))

        assert res.status_code == 400
        assert isinstance(res.json()["detail"], str)
        assert db.scalar(select(func.count()).select_from(Patron)) == 0

    def test_a_file_with_no_surname_column_is_a_400_coded_so(self, client, admin):
        res = self._send(client, admin, b"card number\nC1\n")

        assert res.status_code == 400
        assert res.json()["detail"]["code"] == "no_surname"

    def test_the_preview_refuses_a_file_with_no_surname_column_coded_so(self, client, admin):
        res = self._send(client, admin, b"card number\nC1\n", path="/import/preview")

        assert (res.status_code, res.json()["detail"]["code"]) == (400, "no_surname")

    def test_a_file_past_the_row_bound_is_a_400_naming_the_bound(self, client, admin, monkeypatch):
        monkeypatch.setattr(patron_import, "MAX_ROWS", 2)

        res = self._send(client, admin, b"surname\nRoe\nDoe\nPoe\n", path="/import/preview")

        assert res.status_code == 400
        assert (res.json()["detail"]["code"], res.json()["detail"]["count"]) == ("too_many_rows", 2)

    def test_an_empty_file_is_a_400_coded_empty(self, client, admin):
        res = self._send(client, admin, b"")

        assert (res.status_code, res.json()["detail"]["code"]) == (400, "empty")


class TestTheRecord:
    def test_an_admin_registers_and_reads_one(self, client, admin):
        created = _register(client, admin)

        read = client.get(f"{URL}/{created['id']}", headers=admin["headers"]).json()

        assert read == created
        assert {key: read[key] for key in PAT} == PAT

    def test_a_card_number_another_patron_carries_is_a_409(self, client, admin):
        _register(client, admin)

        res = client.post(URL, json=PAT | {"surname": "Roe", "given_names": "Sam"}, headers=admin["headers"])

        assert res.status_code == 409

    def test_a_padded_card_number_is_the_same_card(self, client, admin):
        _register(client, admin)

        assert (
            client.post(URL, json=PAT | {"card_number": " C1 "}, headers=admin["headers"]).status_code == 409
        )

    def test_a_card_number_with_a_space_inside_is_a_422(self, client, admin):
        assert (
            client.post(URL, json=PAT | {"card_number": "C 1"}, headers=admin["headers"]).status_code == 422
        )

    def test_a_blank_surname_is_a_422(self, client, admin):
        assert client.post(URL, json=PAT | {"surname": "   "}, headers=admin["headers"]).status_code == 422

    def test_no_given_names_is_a_patron_known_by_one_name(self, client, admin):
        created = _register(client, admin, given_names="  ")

        assert (created["surname"], created["given_names"]) == ("Lee", None)

    def test_an_edit_changes_what_it_sends_and_clears_a_null(self, client, admin):
        created = _register(client, admin)

        res = client.patch(
            f"{URL}/{created['id']}", json={"surname": "Roe", "city": None}, headers=admin["headers"]
        )

        assert res.status_code == 200
        assert (res.json()["surname"], res.json()["city"], res.json()["email"]) == (
            "Roe",
            None,
            PAT["email"],
        )

    def test_an_edit_may_not_clear_the_surname(self, client, admin):
        created = _register(client, admin)

        res = client.patch(f"{URL}/{created['id']}", json={"surname": None}, headers=admin["headers"])

        assert res.status_code == 422

    def test_an_edit_may_clear_the_given_names(self, client, admin):
        created = _register(client, admin)

        res = client.patch(f"{URL}/{created['id']}", json={"given_names": None}, headers=admin["headers"])

        assert (res.status_code, res.json()["given_names"]) == (200, None)

    def test_an_edit_to_another_patrons_card_number_is_a_409(self, client, admin):
        _register(client, admin)
        second = _register(client, admin, card_number="C2")

        res = client.patch(f"{URL}/{second['id']}", json={"card_number": "C1"}, headers=admin["headers"])

        assert res.status_code == 409

    def test_a_card_number_is_stored_upper_cased(self, client, admin):
        assert _register(client, admin, card_number="ab-12")["card_number"] == "AB-12"

    def test_a_card_number_in_another_case_is_the_same_card(self, client, admin):
        _register(client, admin)

        assert client.post(URL, json=PAT | {"card_number": "c1"}, headers=admin["headers"]).status_code == 409

    def test_an_edit_upper_cases_the_card_number_too(self, client, admin):
        created = _register(client, admin)

        res = client.patch(f"{URL}/{created['id']}", json={"card_number": "c9"}, headers=admin["headers"])

        assert res.json()["card_number"] == "C9"

    def test_an_unknown_id_is_a_404_to_an_admin(self, client, admin):
        assert client.get(f"{URL}/999", headers=admin["headers"]).status_code == 404


class TestTheCard:
    def test_a_patron_registered_without_a_number_is_issued_a_card(self, client, admin):
        body = {key: value for key, value in PAT.items() if key != "card_number"}
        res = client.post(URL, json=body, headers=admin["headers"])

        assert res.status_code == 201, res.text
        assert accession.classify(res.json()["card_number"]) == "card"

    def test_replacing_a_card_issues_a_new_number_and_withdraws_the_old(self, client, db, admin):
        created = _register(client, admin)

        res = client.post(f"{URL}/{created['id']}/card", headers=admin["headers"])

        assert res.status_code == 200, res.text
        assert accession.classify(res.json()["card_number"]) == "card"
        assert db.get(WithdrawnCardNumber, "C1") is not None

    def test_a_replaced_card_keeps_the_books_its_patron_has_out(self, client, admin, make_book):
        created = _register(client, admin)
        book = make_book(admin["headers"])
        _lend(client, admin, book["id"], created["id"])

        res = client.post(f"{URL}/{created['id']}/card", headers=admin["headers"])

        assert [loan["book_id"] for loan in res.json()["open_loans"]] == [book["id"]]

    def test_a_withdrawn_number_typed_onto_a_new_patron_is_a_409(self, client, admin):
        created = _register(client, admin)
        client.post(f"{URL}/{created['id']}/card", headers=admin["headers"])

        res = client.post(URL, json=PAT | {"surname": "Roe", "given_names": "Sam"}, headers=admin["headers"])

        assert res.status_code == 409

    def test_an_edit_to_a_new_number_withdraws_the_old_one(self, client, admin):
        created = _register(client, admin)
        client.patch(f"{URL}/{created['id']}", json={"card_number": "C2"}, headers=admin["headers"])

        res = client.post(URL, json=PAT | {"surname": "Roe", "given_names": "Sam"}, headers=admin["headers"])

        assert res.status_code == 409

    def test_an_edit_sending_the_patrons_own_number_withdraws_nothing(self, client, db, admin):
        created = _register(client, admin)

        res = client.patch(
            f"{URL}/{created['id']}", json={"card_number": "C1", "surname": "Roe"}, headers=admin["headers"]
        )

        assert (res.status_code, db.get(WithdrawnCardNumber, "C1")) == (200, None)

    @pytest.mark.parametrize("number", [accession.mint(7), "9780306406157"])
    def test_a_typed_number_that_reads_as_a_copy_or_an_isbn_is_refused_at_registration(
        self, client, admin, number
    ):
        res = client.post(URL, json=PAT | {"card_number": number}, headers=admin["headers"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "card_copy_shaped")

    @pytest.mark.parametrize("number", [accession.mint(7), "9780306406157"])
    def test_an_edit_to_a_number_that_reads_as_a_copy_or_an_isbn_is_refused(self, client, admin, number):
        created = _register(client, admin)

        res = client.patch(f"{URL}/{created['id']}", json={"card_number": number}, headers=admin["headers"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "card_copy_shaped")

    def test_a_patron_already_carrying_a_copy_shaped_number_can_still_be_renamed(self, client, db, admin):
        """A number typed before the rule stays editable around: only a change of number is asked."""
        patron = Patron(card_number=accession.mint(7), surname="Pat Lee")
        db.add(patron)
        db.commit()

        res = client.patch(
            f"{URL}/{patron.id}",
            json={"card_number": accession.mint(7), "surname": "Roe"},
            headers=admin["headers"],
        )

        assert res.status_code == 200, res.text

    def test_replacing_the_card_of_an_unknown_id_is_a_404(self, client, admin):
        assert client.post(f"{URL}/999/card", headers=admin["headers"]).status_code == 404


#: Slots on `CARD_STOCK`: two cards across, five down.
CARD_SLOTS = 10


@pytest.fixture
def named(db) -> None:
    """A library with a name, which every card prints."""
    settings_store.set_value(db, SettingKey.LIBRARY_NAME, "Graz Town Library")


def _cards(client, admin, door: str, patron_ids: list[int], **overrides):
    body = {"patron_ids": patron_ids, "stock": CARD_STOCK} | overrides
    return client.post(f"{CARDS}/{door}", json=body, headers=admin["headers"])


def _issued(client, admin, **overrides) -> dict:
    """A patron carrying an issued card number, as one registered at the desk does."""
    return _register(client, admin, card_number=None, **overrides)


def _page_count(document: bytes) -> int:
    found = re.search(rb"/Count (\d+)", document)
    assert found is not None
    return int(found.group(1))


@pytest.fixture
def lines(monkeypatch) -> list[str | None]:
    """Each card's valid until line, as the doors hand it to the layout."""
    seen: list[str | None] = []
    layout = labels.layout_cards

    def recording(cards, *args, **kwargs):
        cards = list(cards)
        seen.extend(card.valid_until for card in cards)
        return layout(cards, *args, **kwargs)

    monkeypatch.setattr(labels, "layout_cards", recording)
    return seen


def _cards_queued(db) -> list[int]:
    """The patron each queued card job names, oldest job first."""
    rows = db.execute(
        select(PrintJobItem.patron_id)
        .join(PrintJob, PrintJob.id == PrintJobItem.job_id)
        .where(PrintJob.role == PrintRole.LIBRARY_CARD.value)
        .order_by(PrintJob.id)
    )
    return list(rows.scalars())


class TestACardIssuedIsQueued:
    """Owner, Q128: a card number issued queues its card while the admin's switch is on."""

    @pytest.fixture
    def switched_on(self, db):
        settings_store.set_value(db, SettingKey.PRINT_CARD_AT_ISSUE, "true")

    def test_with_the_switch_off_an_issued_card_queues_nothing(self, client, db, admin):
        """The switch on queues the issued card; turned off, a replacement adds none."""
        settings_store.set_value(db, SettingKey.PRINT_CARD_AT_ISSUE, "true")
        created = _register(client, admin, card_number=None)
        assert _cards_queued(db) == [created["id"]]

        settings_store.set_value(db, SettingKey.PRINT_CARD_AT_ISSUE, "false")
        client.post(f"{URL}/{created['id']}/card", headers=admin["headers"])

        assert _cards_queued(db) == [created["id"]]

    def test_a_patron_issued_a_number_at_registration_has_their_card_queued_once(
        self, client, db, admin, switched_on
    ):
        created = _register(client, admin, card_number=None)

        assert _cards_queued(db) == [created["id"]]

    def test_a_patron_a_member_registers_at_the_desk_has_their_card_queued(
        self, client, db, member, library, switched_on
    ):
        res = _member_registers(client, member, card_number=None)

        assert res.status_code == 201, res.text
        assert _cards_queued(db) == [res.json()["id"]]

    def test_a_typed_number_queues_no_card(self, client, db, admin, switched_on):
        _register(client, admin)

        assert _cards_queued(db) == []

    def test_each_replacement_queues_the_new_card_once(self, client, db, admin, switched_on):
        created = _register(client, admin)
        for _ in range(2):
            client.post(f"{URL}/{created['id']}/card", headers=admin["headers"])

        assert _cards_queued(db) == [created["id"], created["id"]]


class TestTheCardDoors:
    def test_both_doors_place_the_same_sheets(self, client, admin, named):
        """A start in the last slot pushes the second card onto a second sheet."""
        ids = [_issued(client, admin, surname=name, given_names=None)["id"] for name in ("Ada", "Bo")]

        planned = _cards(client, admin, "plan", ids, start_at=CARD_SLOTS - 1).json()
        printed = _cards(client, admin, "pdf", ids, start_at=CARD_SLOTS - 1)

        assert planned["pages"] == _page_count(printed.content) == 2
        assert printed.headers["content-type"] == "application/pdf"
        assert printed.headers["content-disposition"].startswith('attachment; filename="endpaper-cards-')

    def test_a_planned_card_lends_to_its_patron_at_the_desk(self, client, admin, named, make_book, db):
        """The round trip: what the bars encode is what the desk lends on."""
        patron = _issued(client, admin)
        book = make_book(admin["headers"])

        [card] = _cards(client, admin, "plan", [patron["id"]]).json()["cards"]
        res = client.post(
            "/api/loans/desk/checkout",
            json={"book_id": book["id"], "card_number": card["barcode"]},
            headers=admin["headers"],
        )

        assert res.status_code == 200, res.text
        assert db.query(Loan).filter(Loan.book_id == book["id"]).one().loaned_to_patron_id == patron["id"]

    def test_an_id_naming_nobody_is_counted_skipped(self, client, admin, named):
        patron = _issued(client, admin)

        planned = _cards(client, admin, "plan", [patron["id"], 999]).json()

        assert (planned["printable"], planned["skipped"]) == (1, 1)
        assert [card["patron_id"] for card in planned["cards"]] == [patron["id"]]

    def test_a_refused_card_names_its_patron_and_the_reason(self, client, admin, named):
        """DejaVu Sans draws no Han characters, so the card cannot be printed."""
        patron = _issued(client, admin, surname="李小龍", given_names=None)

        planned = _cards(client, admin, "plan", [patron["id"]]).json()

        assert planned["refused"] == [{"patron_id": patron["id"], "name": "李小龍", "reason": "cannot_draw"}]

    def test_a_job_with_no_card_to_place_is_a_409_rather_than_a_blank_pdf(self, client, admin, named):
        assert _cards(client, admin, "pdf", [999]).status_code == 409

    @pytest.mark.parametrize("door", ["plan", "pdf"])
    def test_a_library_with_no_name_is_a_409_naming_the_setting(self, client, admin, door):
        patron = _issued(client, admin)

        res = _cards(client, admin, door, [patron["id"]])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "library_name_missing")

    @pytest.mark.parametrize(
        ("door", "limiter", "limit"),
        [("plan", label_plan_limiter, LABEL_PLAN_LIMIT), ("pdf", label_limiter, LABEL_LIMIT)],
    )
    def test_each_door_is_rationed_on_its_label_counter(self, client, admin, named, door, limiter, limit):
        for _ in range(limit.max_attempts):
            limiter.check("admin")

        assert _cards(client, admin, door, [1]).status_code == 429

    def test_a_card_prints_the_caption_and_the_end_date_while_the_setting_is_on(
        self, client, admin, named, db, lines
    ):
        settings_store.set_value(db, SettingKey.CARD_SHOWS_VALID_UNTIL, "true")
        patron = _issued(client, admin, expires_on="2027-12-31")

        _cards(client, admin, "plan", [patron["id"]], valid_until_caption="Valid until")

        assert lines == ["Valid until 2027-12-31"]

    def test_a_card_prints_no_end_date_while_the_setting_is_off(self, client, admin, named, lines):
        patron = _issued(client, admin, expires_on="2027-12-31")

        _cards(client, admin, "plan", [patron["id"]], valid_until_caption="Valid until")

        assert lines == [None]

    def test_a_card_with_no_registration_end_prints_no_line_while_the_setting_is_on(
        self, client, admin, named, db, lines
    ):
        settings_store.set_value(db, SettingKey.CARD_SHOWS_VALID_UNTIL, "true")
        patron = _issued(client, admin)

        _cards(client, admin, "plan", [patron["id"]], valid_until_caption="Valid until")

        assert lines == [None]

    def test_an_empty_caption_prints_the_end_date_alone(self, client, admin, named, db, lines):
        settings_store.set_value(db, SettingKey.CARD_SHOWS_VALID_UNTIL, "true")
        patron = _issued(client, admin, expires_on="2027-12-31")

        _cards(client, admin, "plan", [patron["id"]], valid_until_caption="")

        assert lines == ["2027-12-31"]

    def test_a_caption_too_wide_for_the_card_refuses_it(self, client, admin, named, db):
        """Forty of the widest letter overrun an ID-1 card even at the smallest type."""
        settings_store.set_value(db, SettingKey.CARD_SHOWS_VALID_UNTIL, "true")
        patron = _issued(client, admin, surname="Ada", given_names=None, expires_on="2027-12-31")

        planned = _cards(client, admin, "plan", [patron["id"]], valid_until_caption="W" * 40).json()

        assert planned["refused"] == [{"patron_id": patron["id"], "name": "Ada", "reason": "does_not_fit"}]


def _search(client, admin, body: dict):
    return client.post(SEARCH, json=body, headers=admin["headers"])


class TestSearch:
    @pytest.mark.parametrize(
        ("field", "term"),
        [("surname", "lee"), ("given_names", "pat"), ("email", "pat@example"), ("card_number", "c1")],
    )
    def test_it_finds_by_each_matched_column(self, client, admin, field, term):
        """One field matched against four columns, each of which alone finds the patron."""
        created = _register(client, admin)
        _register(client, admin, card_number="Z9", surname="Ode", given_names="Kim", email="kim@example.org")

        res = _search(client, admin, {"q": term})

        assert [row[field] for row in res.json()] == [created[field]]

    def test_a_term_is_required(self, client, admin):
        assert _search(client, admin, {}).status_code == 422

    def test_an_empty_term_is_refused_rather_than_matching_everybody(self, client, admin):
        _register(client, admin)

        assert _search(client, admin, {"q": ""}).status_code == 422

    @pytest.mark.parametrize(
        "term",
        ["   ", "\x1c", "\x1f\x1e", "\x07 \x1b", "\u0301", "\u00b4", ","],
        ids=[
            "spaces",
            "one_separator",
            "two_separators",
            "bell_and_escape",
            "a_mark_alone",
            "spacing_acute",
            "comma",
        ],
    )
    def test_a_term_blank_once_cleaned_is_refused_rather_than_matching_everybody(self, client, admin, term):
        """`\\x1c` to `\\x1f` are whitespace no pattern's `\\s` names; a bell or an escape is removed.

        A combining mark folds to nothing, the spacing acute to a space and a
        mark, and a comma leaves both names empty.
        """
        _register(client, admin)

        res = _search(client, admin, {"q": term})

        assert res.status_code == 422
        assert isinstance(res.json()["detail"], list), "a 422 carries the array the schema declares"

    @pytest.mark.parametrize("term", ["P\x07at", "\x1bPat"], ids=["bell_inside", "escape_before"])
    def test_a_term_with_a_control_character_finds_the_name_it_was_cleaned_to(self, client, admin, term):
        """Cleaned as the name was on write, so the term matches what the column holds."""
        created = _register(client, admin)

        res = _search(client, admin, {"q": term})

        assert res.status_code == 200, res.text
        assert [row["id"] for row in res.json()] == [created["id"]]

    @pytest.mark.parametrize("term", ["\x00", "Pat\x00"], ids=["nul_alone", "nul_after_a_name"])
    def test_a_term_carrying_a_nul_is_the_declared_refusal_never_a_500(self, client, admin, term):
        """Postgres refuses a NUL in text, so one reaching `ILIKE` would be a 500 there."""
        _register(client, admin)

        res = _search(client, admin, {"q": term})

        assert res.status_code == 422, res.text
        assert [error["msg"] for error in res.json()["detail"]] == [f"Value error, {NUL_REFUSED}"]

    def test_a_limit_past_the_cap_is_a_422(self, client, admin):
        assert _search(client, admin, {"q": "pat", "limit": 51}).status_code == 422

    def test_a_limit_at_the_cap_is_served(self, client, admin):
        """With the arm above, this pins the cap at 50: refused, never clamped."""
        assert _search(client, admin, {"q": "pat", "limit": 50}).status_code == 200

    def test_no_patron_route_takes_a_query_parameter(self):
        """A query lands in every proxy's and server's request log, where no erasure reaches it.

        Let through: the page and page size of the staff action log alone, which name nobody.
        """
        from main import app

        in_the_query = [
            (path, method, parameter["name"])
            for path, operations in app.openapi()["paths"].items()
            if path.startswith(URL)
            for method, operation in operations.items()
            for parameter in operation.get("parameters", [])
            if parameter["in"] == "query"
            and (path, parameter["name"]) not in {(f"{URL}/actions", "page"), (f"{URL}/actions", "page_size")}
        ]
        assert in_the_query == []


FIND = "/api/patron-search"


def _seat(
    db, card_number: str, surname: str, email: str | None = None, given_names: str | None = None
) -> int:
    """A patron written straight to the register, for searches over many rows."""
    patron = Patron(card_number=card_number, surname=surname, given_names=given_names, email=email)
    db.add(patron)
    db.commit()
    return patron.id


def _find(client, caller, term: str):
    return client.post(FIND, json={"q": term}, headers=caller["headers"])


def _found(client, caller, term: str) -> list[str]:
    res = _find(client, caller, term)
    assert res.status_code == 200, res.text
    return [row["surname"] for row in res.json()["patrons"]]


class TestTheDeskSearch:
    """`POST /api/patron-search`, a member's search for the patron in front of them (Q138)."""

    def test_no_session_is_a_401(self, client, library):
        assert client.post(FIND, json={"q": "pat"}).status_code == 401

    @pytest.mark.parametrize("caller", ["member", "admin"])
    def test_a_household_answers_404_to_anyone_signed_in(self, client, db, request, caller):
        _seat(db, "C1", "Pat Lee")

        assert _find(client, request.getfixturevalue(caller), "pat").status_code == 404

    def test_a_member_finds_a_patron_by_part_of_the_name_in_any_case(self, client, db, member, library):
        _seat(db, "C1", "Pat Lee")
        _seat(db, "C2", "Kim Ode")

        assert _found(client, member, "LE") == ["Pat Lee"]

    @pytest.mark.parametrize(
        "term",
        ["muller", "MÜLLER", "anna mul", "muller an", "Ann"],
        ids=["unaccented", "accented_capitals", "given_then_surname", "surname_then_given", "given_alone"],
    )
    def test_a_name_is_found_folded_for_case_and_accents(self, client, db, member, library, term):
        _seat(db, "C1", "Müller", given_names="Anna")
        _seat(db, "C2", "Kim Ode")

        assert _found(client, member, term) == ["Müller"]

    def test_a_mark_alone_is_refused_at_the_desk_too(self, client, db, member, library):
        _seat(db, "C1", "Müller", given_names="Anna")

        assert _find(client, member, "\u0301").status_code == 422

    def test_a_live_pickups_slip_finds_its_patron_alone(self, client, db, admin, member, make_book, library):
        patron_id = _seat(db, "C1", "Pat Lee")
        _seat(db, "C2", "Kim Ode")
        pickup = a_pickup(db, make_book(admin["headers"])["id"], patron_id=patron_id)

        assert _found(client, member, pickup.code) == ["Pat Lee"]

    @pytest.mark.parametrize(
        "term",
        ["Müller, Anna", "muller,anna", "Mül, An", "Müller,", ", Anna"],
        ids=["as_the_list_shows_it", "unaccented_no_space", "parts_of_both", "surname_alone", "given_alone"],
    )
    def test_a_name_written_surname_first_with_a_comma_is_found(self, client, db, member, library, term):
        _seat(db, "C1", "Müller", given_names="Anna")
        _seat(db, "C2", "Anna", given_names="Müller")

        assert _found(client, member, term) == ["Müller"]

    def test_a_comma_puts_the_surname_first_never_the_given_names(self, client, db, member, library):
        _seat(db, "C1", "Müller", given_names="Anna")

        assert _found(client, member, "Anna, Müller") == []

    def test_a_full_width_wildcard_is_matched_as_written(self, client, db, member, library):
        """NFKD turns U+FF05, a full width `%`, into `%`, so the fold comes before the escape."""
        _seat(db, "C1", "Müller", given_names="Anna")

        assert _found(client, member, "\uff05") == []

    def test_an_accented_term_finds_a_name_written_without_the_accent(self, client, db, member, library):
        _seat(db, "C1", "Muller")

        assert _found(client, member, "Müller") == ["Muller"]

    def test_results_come_in_surname_order_whatever_the_accent(self, client, db, member, library):
        for card, surname in [("C1", "Mutter"), ("C2", "Müller"), ("C3", "Muller")]:
            _seat(db, card, surname)

        assert _found(client, member, "mu") == ["Müller", "Muller", "Mutter"]

    def test_an_email_matches_nothing(self, client, db, member, library):
        _seat(db, "C1", "Pat Lee", email="hidden@example.org")

        assert _found(client, member, "hidden") == []

    @pytest.mark.parametrize(
        "term", ["LIB12345678", "lib12345678", "5678"], ids=["whole", "lower_case", "last_four"]
    )
    def test_a_card_is_found_whole_or_by_its_last_four(self, client, db, member, library, term):
        _seat(db, "LIB12345678", "Pat Lee")

        assert _found(client, member, term) == ["Pat Lee"]

    @pytest.mark.parametrize(
        "term",
        ["LIB1", "LIB1234", "1234", "45678", "LIB1234567"],
        ids=["prefix_four", "prefix", "middle_four", "last_five", "all_but_one"],
    )
    def test_a_card_matched_by_anything_but_its_whole_or_its_last_four_finds_nothing(
        self, client, db, member, library, term
    ):
        _seat(db, "LIB12345678", "Pat Lee")

        assert _found(client, member, term) == []

    def test_a_three_letter_term_that_upper_cases_to_four_is_no_cards_last_four(
        self, client, db, member, library
    ):
        """`ß` upper cases to `SS`, so the length that admits a tail is the typed term's."""
        _seat(db, "LIBASSB", "Pat Lee")

        assert _found(client, member, "aßb") == []

    def test_a_row_carries_the_name_the_cards_last_four_and_its_expiry_alone(
        self, client, db, member, library
    ):
        patron_id = _seat(db, "LIB12345678", "Pat Lee", email="pat@example.org")

        res = _find(client, member, "pat")

        assert res.json() == {
            "patrons": [
                {
                    "id": patron_id,
                    "surname": "Pat Lee",
                    "given_names": None,
                    "preferred_name": None,
                    "card_last_four": "5678",
                    "expires_on": None,
                }
            ],
            "more": False,
        }

    def test_twenty_five_matches_are_served_whole(self, client, db, member, library):
        for n in range(25):
            _seat(db, f"C{n}", f"Pat {n:02}")

        body = _find(client, member, "pat").json()

        assert (len(body["patrons"]), body["more"]) == (25, False)

    def test_a_twenty_sixth_match_is_withheld_and_said_to_exist(self, client, db, member, library):
        for n in range(26):
            _seat(db, f"C{n}", f"Pat {n:02}")

        body = _find(client, member, "pat").json()

        assert [row["surname"] for row in body["patrons"]] == [f"Pat {n:02}" for n in range(25)]
        assert body["more"] is True

    def test_no_page_and_no_limit_can_be_asked_for(self):
        """The body is the term alone, so nothing a caller sends reaches past the cap."""
        from main import app

        schema = app.openapi()["components"]["schemas"]["PatronFind"]
        assert set(schema["properties"]) == {"q"}
        assert app.openapi()["paths"][FIND]["post"].get("parameters", []) == []

    @pytest.mark.parametrize("wildcard", ["%", "_"])
    def test_a_like_wildcard_is_matched_as_the_character_it_is(self, client, db, member, library, wildcard):
        _seat(db, "C1", f"Pat{wildcard}Lee")
        _seat(db, "C2", "Kim Ode")

        assert _found(client, member, wildcard) == [f"Pat{wildcard}Lee"]

    def test_a_wildcard_in_a_last_four_is_literal_too(self, client, db, member, library):
        _seat(db, "LIB12345678", "Pat Lee")

        assert _found(client, member, "%678") == []

    def test_a_blank_term_is_refused_rather_than_matching_everybody(self, client, db, member, library):
        _seat(db, "C1", "Pat Lee")

        assert _find(client, member, "   ").status_code == 422


def _lend(client, admin, book_id: int, patron_id: int) -> dict:
    res = client.post(
        "/api/loans", json={"book_id": book_id, "loaned_to_patron_id": patron_id}, headers=admin["headers"]
    )
    assert res.status_code == 201, res.text
    return res.json()


REGISTER = "/api/patron-registrations"


def _member_registers(client, caller, **overrides):
    return client.post(REGISTER, json=PAT | overrides, headers=caller["headers"])


class TestTheDesksRegistration:
    """`POST /api/patron-registrations`, a member registering a patron at the desk (Q231)."""

    def test_no_session_is_a_401(self, client, library):
        assert client.post(REGISTER, json=PAT).status_code == 401

    @pytest.mark.parametrize("caller", ["member", "admin"])
    def test_a_household_answers_404_to_anyone_signed_in(self, client, db, request, caller):
        assert _member_registers(client, request.getfixturevalue(caller)).status_code == 404
        assert db.query(Patron).count() == 0

    def test_a_member_in_library_mode_registers_a_patron(self, client, db, member, library):
        res = _member_registers(client, member)

        assert res.status_code == 201, res.text
        stored = db.get(Patron, res.json()["id"])
        assert (stored.surname, stored.email, stored.city) == ("Lee", "pat@example.org", "Graz")

    def test_the_answer_is_the_name_the_whole_card_and_the_expiry_alone(self, client, member, library):
        body = _member_registers(client, member, expires_on="2030-01-31").json()

        assert body == {
            "id": body["id"],
            "surname": "Lee",
            "given_names": "Pat",
            "preferred_name": None,
            "card_number": "C1",
            "expires_on": "2030-01-31",
        }

    def test_a_card_left_out_is_issued(self, client, member, library):
        res = _member_registers(client, member, card_number=None)

        assert res.status_code == 201, res.text
        assert res.json()["card_number"] != ""

    def test_a_taken_card_is_refused_as_the_admin_is(self, client, admin, member, library):
        _register(client, admin)

        assert _member_registers(client, member).status_code == 409

    def test_fee_terms_sent_by_a_member_are_not_stored(self, client, db, admin, member, library):
        category = client.post("/api/fees/categories", json={"name": "Staff"}, headers=admin["headers"])
        assert category.status_code == 201, category.text

        res = _member_registers(client, member, category_id=category.json()["id"], fee_exempt=True)

        stored = db.get(Patron, res.json()["id"])
        assert (stored.category_id, stored.fee_exempt) == (None, False)

    def test_a_station_is_a_401_and_registers_nobody(self, client, db, admin, library):
        """Registration carries no `station_route` mark: a shared device writes no personal data."""
        enrol = {"user_id": admin["user"]["id"], "label": "Counter"}
        shown = client.post("/api/stations", json=enrol, headers=admin["headers"] | HTTPS)
        token = client.post("/api/stations/redeem", json={"secret": shown.json()["secret"]}, headers=HTTPS)
        station = {"Authorization": f"Bearer {token.json()['access_token']}"}

        assert client.post(REGISTER, json=PAT, headers=station).status_code == 401
        assert db.query(Patron).count() == 0

    def test_every_route_on_the_router_is_the_one_above(self):
        from main import iter_api_routes
        from routers.patrons import registration

        served = {
            (method.lower(), route.path)
            for route in iter_api_routes(registration.routes)
            for method in route.methods or ()
        }
        assert served == {("post", REGISTER)}


class TestTheRecordListsOpenLoans:
    """What a patron still holds is on their record (owner, 2026-11-20), so the desk can chase it."""

    def test_the_record_lists_a_book_the_patron_has_out(self, client, admin, make_book):
        patron = _register(client, admin)
        book = make_book(admin["headers"], title="Out with Pat")
        loan = _lend(client, admin, book["id"], patron["id"])

        record = client.get(f"{URL}/{patron['id']}", headers=admin["headers"]).json()

        assert [(row["id"], row["book_id"], row["title"]) for row in record["open_loans"]] == [
            (loan["id"], book["id"], "Out with Pat")
        ]

    def test_the_record_names_which_volume_the_patron_has_out(self, client, admin, make_book):
        """Ticket 867: two volumes of one title out read apart, and a copy naming none reads null."""
        patron = _register(client, admin)
        third = make_book(admin["headers"], title="Atlas")
        client.patch(f"/api/books/{third['id']}", json={"volume": "Bd. 3"}, headers=admin["headers"])
        _lend(client, admin, third["id"], patron["id"])
        unnamed = make_book(admin["headers"], title="Atlas")
        _lend(client, admin, unnamed["id"], patron["id"])

        record = client.get(f"{URL}/{patron['id']}", headers=admin["headers"]).json()

        assert {row["book_id"]: row["volume"] for row in record["open_loans"]} == {
            third["id"]: "Bd. 3",
            unnamed["id"]: None,
        }

    def test_the_record_marks_a_reading_room_loan(self, client, admin, db, make_book):
        """Ticket 848: the desk sees which open loan is lent for the day."""
        patron = _register(client, admin)
        loan = _lend(client, admin, make_book(admin["headers"])["id"], patron["id"])
        db.get(Loan, loan["id"]).in_building = True
        db.commit()

        record = client.get(f"{URL}/{patron['id']}", headers=admin["headers"]).json()

        assert [row["in_building"] for row in record["open_loans"]] == [True]

    def test_a_returned_book_leaves_the_record(self, client, admin, make_book):
        patron = _register(client, admin)
        loan = _lend(client, admin, make_book(admin["headers"])["id"], patron["id"])
        client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])

        record = client.get(f"{URL}/{patron['id']}", headers=admin["headers"]).json()

        assert record["open_loans"] == []

    def test_each_search_row_lists_only_its_own_patrons_loans(self, client, admin, make_book):
        holder = _register(client, admin, card_number="C1", surname="Lee")
        _register(client, admin, card_number="C2", surname="Roe")
        _lend(client, admin, make_book(admin["headers"], title="Held")["id"], holder["id"])

        rows = _search(client, admin, {"q": "pat"}).json()

        assert {row["surname"]: [loan["title"] for loan in row["open_loans"]] for row in rows} == {
            "Lee": ["Held"],
            "Roe": [],
        }

    def test_another_admin_reads_the_public_loan_and_not_the_private_one(
        self, client, db, admin, member, make_book
    ):
        """Both halves in one arm: dropping the Shelf scope reaches the diary (a
        500, or a listing if the title read goes unscoped too), and narrowing the
        read to the viewer's own loans drops the atlas."""
        db.get(User, member["user"]["id"]).is_admin = True
        db.commit()
        patron = _register(client, admin)
        diary = make_book(admin["headers"], title="A diary", is_private=True)
        _lend(client, admin, diary["id"], patron["id"])
        _lend(client, admin, make_book(admin["headers"], title="An atlas")["id"], patron["id"])

        res = client.get(f"{URL}/{patron['id']}", headers=member["headers"])

        assert res.status_code == 200, res.text
        assert [loan["title"] for loan in res.json()["open_loans"]] == ["An atlas"]

    def test_an_edit_answers_with_the_loans_still_on_it(self, client, admin, make_book):
        patron = _register(client, admin)
        _lend(client, admin, make_book(admin["headers"], title="Held")["id"], patron["id"])

        res = client.patch(f"{URL}/{patron['id']}", json={"surname": "Roe"}, headers=admin["headers"])

        assert [loan["title"] for loan in res.json()["open_loans"]] == ["Held"]


def _guarantor(client, admin, child: dict, card: str):
    return client.put(f"{URL}/{child['id']}/guarantor", json={"card_number": card}, headers=admin["headers"])


class TestLiftingTheLifecyclesLock:
    """An admin lifts the lock the patron lifecycle set (ticket 875, owner Q400)."""

    def test_the_record_reads_unlocked_and_the_next_tick_does_not_lock_them_again(self, client, admin, db):
        patron = _register(client, admin)
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        settings_store.set_value(db, SettingKey.PATRON_LIFECYCLE_ENABLED, "true")
        row = db.get(Patron, patron["id"])
        long_ago = datetime(2020, 1, 1)
        row.enrolled_at, row.locked_at = long_ago, long_ago
        db.commit()

        res = client.delete(f"{URL}/{patron['id']}/lock", headers=admin["headers"])
        lifecycle.run(db, datetime.now(UTC).replace(tzinfo=None))
        db.commit()

        assert (res.status_code, res.json()["locked_at"]) == (200, None)
        assert db.get(Patron, patron["id"]).locked_at is None

    def test_an_anonymised_patron_is_not_unlocked_and_their_deletion_is_not_put_off(self, client, admin, db):
        patron = _register(client, admin)
        row = db.get(Patron, patron["id"])
        long_ago = datetime(2020, 1, 1)
        row.locked_at, row.anonymised_at, row.last_active_at = long_ago, long_ago, long_ago
        db.commit()

        res = client.delete(f"{URL}/{patron['id']}/lock", headers=admin["headers"])
        db.expire_all()

        assert res.status_code == 409
        assert db.get(Patron, patron["id"]).last_active_at == long_ago


class TestTheGuarantor:
    """An admin names the patron who answers for a child (ticket 885, owner Q403)."""

    def test_the_childs_record_names_the_guarantor_and_the_guarantors_lists_the_child(self, client, admin):
        parent = _register(client, admin, card_number="P1", surname="Roe", email="roe@example.org")
        child = _register(client, admin, card_number="K1", surname="Roe", given_names="Kim", email=None)

        res = _guarantor(client, admin, child, "p1")
        theirs = client.get(f"{URL}/{parent['id']}", headers=admin["headers"]).json()

        assert res.status_code == 200
        assert res.json()["guaranteed_by"] == {
            "id": parent["id"],
            "surname": "Roe",
            "given_names": "Pat",
            "card_number": "P1",
        }
        assert [kin["id"] for kin in theirs["guarantees"]] == [child["id"]]

    def test_a_card_nobody_carries_is_refused(self, client, admin):
        child = _register(client, admin)

        res = _guarantor(client, admin, child, "NOBODY")

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "guarantor_unknown")

    def test_a_card_scanned_with_the_wedges_noise_names_its_holder(self, client, admin):
        parent = _register(client, admin, card_number="P1", email=None)
        child = _register(client, admin, card_number="K1", email=None)

        res = _guarantor(client, admin, child, "\x02p1\x03")

        assert res.status_code == 200, res.text
        assert res.json()["guaranteed_by"]["id"] == parent["id"]

    def test_a_replaced_card_is_refused_as_withdrawn_and_not_as_nobodys(self, client, admin):
        parent = _register(client, admin, card_number="P1", email=None)
        child = _register(client, admin, card_number="K1", email=None)
        client.post(f"{URL}/{parent['id']}/card", headers=admin["headers"])

        res = _guarantor(client, admin, child, "P1")

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "card_withdrawn")

    def test_a_search_finding_both_lists_the_child_under_the_guarantor_alone(self, client, admin):
        parent = _register(client, admin, card_number="P1", surname="Roe", email=None)
        child = _register(client, admin, card_number="K1", surname="Roe", given_names="Kim", email=None)
        _guarantor(client, admin, child, "P1")

        found = _search(client, admin, {"q": "Roe"}).json()

        kin = {row["id"]: [them["id"] for them in row["guarantees"]] for row in found}
        assert kin == {parent["id"]: [child["id"]], child["id"]: []}

    def test_a_patron_cannot_answer_for_themselves(self, client, admin):
        child = _register(client, admin)

        res = _guarantor(client, admin, child, "C1")

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "own_guarantor")

    def test_a_child_cannot_answer_for_another_child(self, client, admin):
        """No chain: a grandparent would read loans the ruling never gave them."""
        _register(client, admin, card_number="P1", email=None)
        first = _register(client, admin, card_number="K1", email=None)
        second = _register(client, admin, card_number="K2", email=None)
        _guarantor(client, admin, first, "P1")

        res = _guarantor(client, admin, second, "K1")

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "guarantor_has_a_guarantor")

    def test_a_guarantor_cannot_be_given_a_guarantor(self, client, admin):
        """No chain from below: whoever answered for the guarantor would read the child's loans too."""
        parent = _register(client, admin, card_number="P1", email=None)
        child = _register(client, admin, card_number="K1", email=None)
        _register(client, admin, card_number="G1", email=None)
        _guarantor(client, admin, child, "P1")

        res = _guarantor(client, admin, parent, "G1")

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "child_guarantees_others")

    def test_two_patrons_never_answer_for_each_other(self, client, admin):
        """No cycle: a pair naming each other would send each one's notices to the other."""
        parent = _register(client, admin, card_number="P1", email=None)
        child = _register(client, admin, card_number="K1", email=None)
        _guarantor(client, admin, child, "P1")

        res = _guarantor(client, admin, parent, "K1")

        assert res.status_code == 409

    def test_clearing_the_guarantor_leaves_the_child_alone(self, client, admin):
        parent = _register(client, admin, card_number="P1", email=None)
        child = _register(client, admin, card_number="K1", email=None)
        _guarantor(client, admin, child, "P1")

        res = client.delete(f"{URL}/{child['id']}/guarantor", headers=admin["headers"])
        theirs = client.get(f"{URL}/{parent['id']}", headers=admin["headers"]).json()

        assert (res.status_code, res.json()["guaranteed_by"], theirs["guarantees"]) == (200, None, [])


class TestDelete:
    def test_deleting_a_patron_anonymises_their_loans(self, client, db, admin, make_book):
        created = _register(client, admin)
        book = make_book(admin["headers"])
        db.add(
            Loan(book_id=book["id"], loaned_to_patron_id=created["id"], loaned_by_user_id=admin["user"]["id"])
        )
        db.commit()

        res = client.delete(f"{URL}/{created['id']}", headers=admin["headers"])

        db.expire_all()
        loan = db.query(Loan).one()
        assert res.status_code == 204
        assert (loan.loaned_to_patron_id, loan.borrower_anonymised_at is not None) == (None, True)
        assert db.get(Patron, created["id"]) is None


HTTPS = {"X-Forwarded-Proto": "https"}
GOOD = "lantern-oak-river"


@pytest.fixture
def library(db) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")


@pytest.fixture
def mail(db, monkeypatch) -> list[tuple[Any, str, str]]:
    """A mail server set, and every send recorded rather than made."""
    settings_store.set_value(db, SettingKey.MAIL_SERVER, "smtp.example.org")
    settings_store.set_value(db, SettingKey.MAIL_DEFAULT_SENDER, "library@example.org")
    sent: list[tuple[Any, str, str]] = []
    monkeypatch.setattr(mailer, "send", lambda config, subject, body: sent.append((config, subject, body)))
    return sent


def _invite(client, admin, patron_id: int, delivery: str = "slip", headers=None):
    return client.post(
        f"{URL}/{patron_id}/invite",
        json={"delivery": delivery},
        headers=(headers or admin["headers"]) | HTTPS,
    )


def _record(client, admin, patron_id: int) -> dict:
    return client.get(f"{URL}/{patron_id}", headers=admin["headers"]).json()


class TestTheAccountBox:
    def test_a_slip_carries_the_code_and_no_later_response_does(self, client, admin, library):
        created = _register(client, admin)

        issued = _invite(client, admin, created["id"], headers=admin["headers"] | {"Host": "evil.example"})
        record = client.get(f"{URL}/{created['id']}", headers=admin["headers"]).text
        found = client.post(SEARCH, json={"q": "pat"}, headers=admin["headers"]).text

        code = issued.json()["invite_code"]
        assert issued.status_code == 201
        assert len(code) == 14
        assert issued.json()["join_link"] is None
        assert code not in record
        assert code not in found
        assert _record(client, admin, created["id"])["live_code"]["delivery"] == "slip"

    def test_a_joined_patron_shows_their_account_and_no_waiting_code(self, client, admin, library):
        created = _register(client, admin)
        code = _invite(client, admin, created["id"]).json()["invite_code"]
        body = {"code": code, "username": "pat", "password": GOOD, "password_again": GOOD}
        assert client.post("/api/patron/join", json=body, headers=HTTPS).status_code == 201

        record = _record(client, admin, created["id"])

        assert (record["account"]["username"], record["account"]["password_set_via"]) == ("pat", "invite")
        assert record["live_code"] is None
        assert _invite(client, admin, created["id"]).status_code == 409

    def test_closing_takes_the_account_and_keeps_the_patron(self, client, admin, library):
        created = _register(client, admin)
        _invite(client, admin, created["id"])

        closed = client.delete(f"{URL}/{created['id']}/account", headers=admin["headers"] | HTTPS)

        assert closed.status_code == 204
        assert _record(client, admin, created["id"])["live_code"] is None
        assert (
            client.delete(f"{URL}/{created['id']}/account", headers=admin["headers"] | HTTPS).status_code
            == 404
        )


class TestAnInviteByMail:
    def test_it_is_offered_only_with_an_address_and_mail_configured(self, client, admin, library, db):
        with_address = _register(client, admin)
        without = _register(client, admin, card_number="C2", email=None)
        assert _record(client, admin, with_address["id"])["invite_by_mail"] is False
        assert _invite(client, admin, with_address["id"], "mail").status_code == 409

        settings_store.set_value(db, SettingKey.MAIL_SERVER, "smtp.example.org")
        settings_store.set_value(db, SettingKey.MAIL_DEFAULT_SENDER, "library@example.org")

        assert _record(client, admin, with_address["id"])["invite_by_mail"] is True
        assert _record(client, admin, without["id"])["invite_by_mail"] is False
        assert _invite(client, admin, without["id"], "mail").status_code == 409

    def test_the_mail_carries_the_code_and_the_desk_is_not_shown_it(self, client, admin, library, mail):
        created = _register(client, admin)

        res = _invite(client, admin, created["id"], "mail")

        [(config, _subject, body)] = mail
        assert res.status_code == 201
        assert (res.json()["invite_code"], res.json()["join_link"]) == (None, None)
        assert config.recipients == ("pat@example.org",)
        assert "-" in body.split("Your invite code is: ")[1].split()[0]
        assert "http" not in body

    def test_the_link_is_built_from_the_address_an_admin_set(self, client, admin, library, mail, db):
        settings_store.set_value(db, SettingKey.LIBRARY_WEB_ADDRESS, "https://library.example.org")
        created = _register(client, admin)

        _invite(client, admin, created["id"], "mail")

        [(_config, _subject, body)] = mail
        code = body.split("Your invite code is: ")[1].split()[0]
        assert f"https://library.example.org/patron/join#code={code}" in body


class TestNoLogLineCarriesASecret:
    def test_a_slip_a_mail_and_a_join_log_no_code_name_or_password(
        self, client, admin, library, mail, caplog
    ):
        """Every logger of the application's own, at its most verbose; SQL echo is not one."""
        caplog.set_level(logging.DEBUG, logger="endpaper")
        by_mail = _register(client, admin)
        by_slip = _register(client, admin, card_number="C2", email=None)

        _invite(client, admin, by_mail["id"], "mail")
        slip = _invite(client, admin, by_slip["id"]).json()["invite_code"]
        body = {"code": slip, "username": "quillfeather", "password": GOOD, "password_again": GOOD}
        joined = client.post("/api/patron/join", json=body, headers=HTTPS)

        [(_config, _subject, mailed)] = mail
        secrets = [slip, mailed.split("Your invite code is: ")[1].split()[0], "quillfeather", GOOD]
        logged = "\n".join(record.getMessage() for record in caplog.records)
        assert joined.status_code == 201
        assert "joined" in logged
        assert [secret for secret in secrets if secret.lower() in logged.lower()] == []


class TestInvitingIsOffWhereAccountsAre:
    def test_outside_library_mode(self, client, admin):
        created = _register(client, admin)
        assert _invite(client, admin, created["id"]).status_code == 404

    def test_over_plain_http(self, client, admin, library):
        created = _register(client, admin)
        res = client.post(
            f"{URL}/{created['id']}/invite", json={"delivery": "slip"}, headers=admin["headers"]
        )
        assert res.status_code == 404

    def test_under_proxy_auth(self, client, admin, library, proxy_mode):
        headers = proxy_headers("admin")
        created = client.post(URL, json=PAT, headers=headers).json()
        assert _invite(client, admin, created["id"], headers=headers).status_code == 404


class TestTheFeeTerms:
    """A patron's category and no fees mark, admin only like the record, and
    absent in a household, where fees do not exist."""

    @pytest.fixture
    def library_mode(self, db) -> None:
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")

    @staticmethod
    def _category(client, admin, name: str = "Child") -> int:
        res = client.post("/api/fees/categories", json={"name": name}, headers=admin["headers"])
        assert res.status_code == 201, res.text
        return res.json()["id"]

    def test_a_patron_is_registered_in_a_category_with_the_mark(self, client, admin, library_mode):
        child = self._category(client, admin)
        created = _register(client, admin, category_id=child, fee_exempt=True)
        read = client.get(f"{URL}/{created['id']}", headers=admin["headers"]).json()
        assert (read["category_id"], read["fee_exempt"]) == (child, True)

    def test_a_patron_registered_without_either_is_uncategorised_and_charged(
        self, client, admin, library_mode
    ):
        created = _register(client, admin)
        assert (created["category_id"], created["fee_exempt"]) == (None, False)

    def test_null_moves_a_patron_back_to_no_category(self, client, admin, library_mode):
        created = _register(client, admin, category_id=self._category(client, admin))
        res = client.patch(f"{URL}/{created['id']}", json={"category_id": None}, headers=admin["headers"])
        assert res.json()["category_id"] is None

    @pytest.mark.parametrize("via", ["create", "update"])
    def test_a_retired_category_cannot_be_given(self, client, admin, library_mode, via):
        child = self._category(client, admin)
        client.post(f"/api/fees/categories/{child}/retire", headers=admin["headers"])
        if via == "create":
            res = client.post(URL, json=PAT | {"category_id": child}, headers=admin["headers"])
        else:
            patron = _register(client, admin)
            res = client.patch(f"{URL}/{patron['id']}", json={"category_id": child}, headers=admin["headers"])
        assert res.status_code == 409
        assert res.json()["detail"]["code"] == "category_unavailable"

    def test_a_category_that_does_not_exist_cannot_be_given(self, client, admin, library_mode):
        res = client.post(URL, json=PAT | {"category_id": 999}, headers=admin["headers"])
        assert res.json()["detail"]["code"] == "category_unavailable"

    def test_a_household_drops_both_on_write_and_reads_neither(self, client, admin, db):
        created = _register(client, admin, category_id=999, fee_exempt=True)
        assert (created["category_id"], created["fee_exempt"]) == (None, None)
        stored = db.get(Patron, created["id"])
        assert (stored.category_id, stored.fee_exempt) == (None, False)


BATCH = f"{URL}/batch"


class TestTheBatchEdit:
    """One category and one expiry set on many patrons at once (ticket 882)."""

    @staticmethod
    def _two(client, admin) -> tuple[dict, dict]:
        return (
            _register(client, admin, expires_on="2026-12-31"),
            _register(client, admin, card_number="C2", surname="Kim", expires_on="2026-12-31"),
        )

    def test_every_patron_selected_takes_the_category_and_the_expiry(self, client, admin, library, db):
        child = TestTheFeeTerms._category(client, admin)
        first, second = self._two(client, admin)
        body = {"patron_ids": [first["id"], second["id"]], "category_id": child, "expires_on": "2027-12-31"}
        res = client.post(BATCH, json=body, headers=admin["headers"])
        assert res.json() == {"updated": 2, "unchanged": 0, "skipped": 0}
        stored = [db.get(Patron, patron["id"]) for patron in (first, second)]
        assert {(row.category_id, row.expires_on.isoformat()) for row in stored} == {(child, "2027-12-31")}

    def test_a_field_left_out_is_left_alone(self, client, admin, library, db):
        child = TestTheFeeTerms._category(client, admin)
        first = _register(client, admin, category_id=child)
        body = {"patron_ids": [first["id"]], "expires_on": "2027-12-31"}
        client.post(BATCH, json=body, headers=admin["headers"])
        stored = db.get(Patron, first["id"])
        assert (stored.category_id, stored.expires_on.isoformat()) == (child, "2027-12-31")

    def test_a_patron_already_holding_it_is_unchanged_and_a_missing_id_skipped(self, client, admin):
        first, second = self._two(client, admin)
        client.patch(f"{URL}/{second['id']}", json={"expires_on": "2027-12-31"}, headers=admin["headers"])
        body = {"patron_ids": [first["id"], second["id"], 999], "expires_on": "2027-12-31"}
        res = client.post(BATCH, json=body, headers=admin["headers"])
        assert res.json() == {"updated": 1, "unchanged": 1, "skipped": 1}

    def test_a_retired_category_refuses_the_whole_batch(self, client, admin, library, db):
        child = TestTheFeeTerms._category(client, admin)
        client.post(f"/api/fees/categories/{child}/retire", headers=admin["headers"])
        first, _ = self._two(client, admin)
        body = {"patron_ids": [first["id"]], "category_id": child, "expires_on": "2027-12-31"}
        res = client.post(BATCH, json=body, headers=admin["headers"])
        assert res.json()["detail"]["code"] == "category_unavailable"
        db.expire_all()
        assert db.get(Patron, first["id"]).expires_on.isoformat() == "2026-12-31"

    def test_an_expiry_moved_later_counts_a_renewal_per_patron(self, client, admin, db):
        first, second = self._two(client, admin)
        body = {"patron_ids": [first["id"], second["id"]], "expires_on": "2027-12-31"}
        client.post(BATCH, json=body, headers=admin["headers"])
        counted = sum(row.value for row in db.query(TallyMonth).filter(TallyMonth.measure == "renewed_card"))
        assert counted == 2

    def test_a_batch_changing_nothing_is_a_422(self, client, admin):
        first, _ = self._two(client, admin)
        res = client.post(BATCH, json={"patron_ids": [first["id"]]}, headers=admin["headers"])
        assert res.status_code == 422

    def test_five_hundred_ids_are_taken_and_five_hundred_and_one_refused(self, client, admin):
        def sent(count: int) -> int:
            body = {"patron_ids": list(range(1, count + 1)), "expires_on": "2027-12-31"}
            return client.post(BATCH, json=body, headers=admin["headers"]).status_code

        assert (sent(500), sent(501)) == (200, 422)

    def test_null_clears_the_expiry_and_the_category(self, client, admin, library, db):
        child = TestTheFeeTerms._category(client, admin)
        first = _register(client, admin, category_id=child, expires_on="2026-12-31")
        body = {"patron_ids": [first["id"]], "category_id": None, "expires_on": None}
        res = client.post(BATCH, json=body, headers=admin["headers"])
        assert res.json()["updated"] == 1
        stored = db.get(Patron, first["id"])
        assert (stored.category_id, stored.expires_on) == (None, None)

    def test_a_household_sets_the_expiry_and_drops_the_category_as_one_edit_does(self, client, admin, db):
        first, _ = self._two(client, admin)
        body = {"patron_ids": [first["id"]], "category_id": 999, "expires_on": "2027-12-31"}
        res = client.post(BATCH, json=body, headers=admin["headers"])
        assert res.json() == {"updated": 1, "unchanged": 0, "skipped": 0}
        stored = db.get(Patron, first["id"])
        assert (stored.category_id, stored.expires_on.isoformat()) == (None, "2027-12-31")

    def test_each_renewal_counts_under_its_patrons_own_category(self, client, admin, library, db):
        child = TestTheFeeTerms._category(client, admin)
        adult = TestTheFeeTerms._category(client, admin, name="Adult")
        ids = [
            _register(client, admin, card_number=f"R{n}", category_id=category, expires_on="2026-12-31")["id"]
            for n, category in enumerate([child, child, adult])
        ]
        client.post(BATCH, json={"patron_ids": ids, "expires_on": "2027-12-31"}, headers=admin["headers"])
        rows = db.query(TallyMonth).filter(TallyMonth.measure == "renewed_card")
        assert {row.patron_category_id: row.value for row in rows} == {child: 2, adult: 1}


def _joined(client, admin, **overrides) -> dict:
    """A patron registered and joined as `pat` with `GOOD`; their record."""
    created = _register(client, admin, **overrides)
    code = _invite(client, admin, created["id"]).json()["invite_code"]
    body = {"code": code, "username": "pat", "password": GOOD, "password_again": GOOD}
    assert client.post("/api/patron/join", json=body, headers=HTTPS).status_code == 201
    return created


def _send_reset(client, admin, patron_id: int, delivery: str = "slip"):
    headers = admin["headers"] | HTTPS
    return client.post(f"{URL}/{patron_id}/reset", json={"delivery": delivery}, headers=headers)


class TestTheDesksReset:
    def test_a_slip_carries_a_reset_code_that_sets_the_password_at_the_desk(self, client, admin, library, db):
        settings_store.set_value(db, SettingKey.LIBRARY_WEB_ADDRESS, "https://library.example.org")
        created = _joined(client, admin)

        slip = _send_reset(client, admin, created["id"]).json()
        body = {"code": slip["invite_code"], "password": "a-new-long-one", "password_again": "a-new-long-one"}

        assert (slip["purpose"], slip["join_link"]) == (
            "reset",
            f"https://library.example.org/patron/reset#code={slip['invite_code']}",
        )
        assert client.post("/api/patron/reset", json=body, headers=HTTPS).status_code == 204
        assert _record(client, admin, created["id"])["account"]["password_set_via"] == "desk"

    def test_a_reset_from_the_desk_lives_seven_days(self, client, admin, library):
        created = _joined(client, admin)

        slip = _send_reset(client, admin, created["id"]).json()

        assert _record(client, admin, created["id"])["live_code"] == {
            "purpose": "reset",
            "delivery": "slip",
            "expires_at": slip["expires_at"],
        }
        assert datetime.fromisoformat(slip["expires_at"]) - datetime.now(UTC) > timedelta(days=6)

    def test_a_patron_without_an_account_is_a_409(self, client, admin, library):
        created = _register(client, admin)

        assert _send_reset(client, admin, created["id"]).status_code == 409

    def test_a_mailed_reset_names_the_username_and_hides_the_code(self, client, admin, library, mail):
        created = _joined(client, admin)

        res = _send_reset(client, admin, created["id"], "mail")

        [(config, _subject, body)] = mail
        assert (res.status_code, res.json()["invite_code"]) == (201, None)
        assert config.recipients == ("pat@example.org",)
        assert "library account, pat." in body
        assert "Your reset code is: " in body

    def test_a_mailed_reset_needs_an_address(self, client, admin, library, mail):
        created = _joined(client, admin, email=None)

        assert _send_reset(client, admin, created["id"], "mail").status_code == 409


class TestTheCardFeeDue:
    """The record tells the desk to ask for the yearly card fee from 30 days
    before the registration ends, `fees.card_fees_due` being the rule."""

    @pytest.fixture
    def card_fee(self, client, admin, db) -> None:
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna")
        on = {"enabled": True, "currency": "EUR"}
        assert client.put("/api/fees/settings", json=on, headers=admin["headers"]).status_code == 200
        body = {"amount_minor": 2000}
        rule = client.put("/api/fees/card-rules/default", json=body, headers=admin["headers"])
        assert rule.status_code == 200, rule.text

    def _due(self, client, admin, days: int, card: str) -> bool | None:
        today = datetime.now(ZoneInfo("Europe/Vienna")).date()
        created = _register(client, admin, card_number=card, expires_on=str(today + timedelta(days=days)))
        return _record(client, admin, created["id"])["card_fee_due"]

    def test_it_shows_at_30_days_and_not_at_31(self, client, admin, card_fee):
        assert [self._due(client, admin, 30, "C1"), self._due(client, admin, 31, "C2")] == [True, False]

    def test_a_household_reads_null(self, client, admin, card_fee, db):
        created = _register(client, admin, expires_on="2020-01-01")
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        assert _record(client, admin, created["id"])["card_fee_due"] is None


RECORDS = "/api/patron-records"
#: A registration end ten days off, inside the renewal's 30 days in any zone; and a year on from it.
_ENDS_ON = datetime.now(UTC).date() + timedelta(days=10)
ENDS, RENEWED = _ENDS_ON.isoformat(), fees.a_year_after(_ENDS_ON).isoformat()
CONTACT = {
    "card_number": "C7654321",
    "email": "pat@example.org",
    "phone": "+43 316 000111",
    "street": "Sackstrasse",
    "house_number": "12a",
    "postcode": "8010",
    "city": "Graz",
}


def _staff_record(client, caller, patron_id: int):
    return client.get(f"{RECORDS}/{patron_id}", headers=caller["headers"])


def _returned(client, admin, book_id: int, patron_id: int) -> dict:
    loan = _lend(client, admin, book_id, patron_id)
    res = client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])
    assert res.status_code == 200, res.text
    return loan


def _note(client, caller, patron_id: int, body: str):
    return client.post(f"{RECORDS}/{patron_id}/notes", json={"body": body}, headers=caller["headers"])


def _export(client, caller, patron_id: int):
    res = client.get(f"{RECORDS}/{patron_id}/export", headers=caller["headers"])
    assert res.status_code == 200, res.text
    return res


def _fees_in_force(client, admin) -> None:
    """Fees in EUR, the zone saved on the library profile first, its one writer."""
    zone = {"name": "", "opening_hours": None, "time_zone": "Europe/Vienna"}
    assert client.put("/api/library/profile", json=zone, headers=admin["headers"]).status_code == 200
    body = {"enabled": True, "currency": "EUR"}
    res = client.put("/api/fees/settings", json=body, headers=admin["headers"])
    assert res.status_code == 200, res.text


def _charge(client, admin, patron_id: int, amount: int) -> dict:
    body = {"amount_minor": amount, "reason": "Lost card"}
    res = client.post(f"/api/patrons/{patron_id}/charges", json=body, headers=admin["headers"])
    assert res.status_code == 201, res.text
    return res.json()


def _pay(client, admin, patron_id: int, total: int) -> dict:
    body = {"total_minor": total, "method": "cash", "request_key": "00000000-0000-4000-8000-000000000001"}
    res = client.post(f"/api/patrons/{patron_id}/payments", json=body, headers=admin["headers"])
    assert res.status_code == 201, res.text
    return res.json()


def _damage_fee(patron_id: int, loan_id: int) -> Fee:
    """A hand charge of 50 for damage to the copy on this loan."""
    return Fee(
        patron_id=patron_id,
        loan_id=loan_id,
        kind=FeeKind.MANUAL,
        reason="Water damage",
        currency="EUR",
        amount_minor=50,
        charged_at=datetime(2026, 11, 2, 9, 30),
    )


class TestTheStaffRecordsViewers:
    """`GET /api/patron-records/{id}`: the desk's column, for a member in library mode and an admin (Q132)."""

    def test_no_session_is_a_401(self, client, admin, library):
        patron = _register(client, admin)

        assert client.get(f"{RECORDS}/{patron['id']}").status_code == 401

    def test_a_member_in_a_household_is_a_404(self, client, admin, member):
        patron = _register(client, admin)

        assert _staff_record(client, member, patron["id"]).status_code == 404

    def test_an_admin_reads_it_in_a_household_too(self, client, admin):
        patron = _register(client, admin)

        assert _staff_record(client, admin, patron["id"]).status_code == 200

    def test_a_member_reads_the_desks_fields_and_the_cards_last_four(self, client, admin, member, library):
        patron = _register(client, admin, **CONTACT)

        record = _staff_record(client, member, patron["id"]).json()

        assert (record["surname"], record["given_names"], record["card_last_four"]) == ("Lee", "Pat", "4321")
        assert record["has_account"] is False
        assert record["fee_exempt"] is False

    @pytest.mark.parametrize("caller", ["member", "admin"])
    def test_contact_and_the_full_card_never_reach_the_record(self, client, admin, library, request, caller):
        patron = _register(client, admin, **CONTACT)

        res = _staff_record(client, request.getfixturevalue(caller), patron["id"])

        assert res.status_code == 200, res.text
        assert [value for value in CONTACT.values() if value in res.text] == []

    def test_a_member_is_refused_the_admins_record_with_its_contact(self, client, admin, member, library):
        patron = _register(client, admin, **CONTACT)

        assert client.get(f"{URL}/{patron['id']}", headers=member["headers"]).status_code == 403

    def test_a_patron_that_does_not_exist_is_a_404(self, client, member, library):
        assert _staff_record(client, member, 999).status_code == 404


def _renew(client, headers: dict, patron: dict):
    body = {"expires_on": patron["expires_on"]}
    return client.post(f"{RECORDS}/{patron['id']}/renewal", json=body, headers=headers)


class TestTheFreeRenewal:
    """`POST /api/patron-records/{id}/renewal` (ticket 877): staff renew a patron
    no card fee is charged to for a year in one action."""

    def test_it_moves_the_end_a_year_on_and_answers_the_record(self, client, admin):
        created = _register(client, admin, expires_on=ENDS)

        res = _renew(client, admin["headers"], created)

        assert (res.status_code, res.json()["expires_on"]) == (200, RENEWED)

    def test_a_second_click_with_the_old_end_moves_nothing(self, client, admin):
        created = _register(client, admin, expires_on=ENDS)
        _renew(client, admin["headers"], created)

        res = _renew(client, admin["headers"], created)

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "registration_moved")
        assert _record(client, admin, created["id"])["expires_on"] == RENEWED

    def test_a_patron_a_card_fee_is_charged_to_is_refused_and_not_offered(self, client, admin, library):
        _fees_in_force(client, admin)
        body = {"amount_minor": 2000}
        rule = client.put("/api/fees/card-rules/default", json=body, headers=admin["headers"])
        assert rule.status_code == 200, rule.text
        created = _register(client, admin, expires_on=ENDS)

        res = _renew(client, admin["headers"], created)

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "card_fee_charges")
        assert _staff_record(client, admin, created["id"]).json()["renews_free"] is False

    def test_a_free_patron_is_offered_the_renewal(self, client, admin):
        created = _register(client, admin, expires_on=ENDS)

        assert _staff_record(client, admin, created["id"]).json()["renews_free"] is True

    def test_an_end_more_than_30_days_off_is_refused_and_not_offered(self, client, admin):
        """So a misclick, or a run of them, moves no end years ahead."""
        far = (datetime.now(UTC).date() + timedelta(days=60)).isoformat()
        created = _register(client, admin, expires_on=far)

        res = _renew(client, admin["headers"], created)

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "not_due")
        assert _staff_record(client, admin, created["id"]).json()["renews_free"] is False


class TestWhoMayRenew:
    """An admin in either mode, and any member in library mode, as a member
    registers a patron (Q231) and charges the card fee (Q267). Nobody else."""

    def test_a_member_in_library_mode_renews(self, client, admin, member, library):
        created = _register(client, admin, expires_on=ENDS)

        res = _renew(client, member["headers"], created)

        assert (res.status_code, res.json()["expires_on"]) == (200, RENEWED)

    def test_an_admin_renews_in_a_household(self, client, admin):
        created = _register(client, admin, expires_on=ENDS)

        assert _renew(client, admin["headers"], created).status_code == 200

    def test_a_member_in_a_household_is_a_404_and_moves_nothing(self, client, admin, member):
        created = _register(client, admin, expires_on=ENDS)

        assert _renew(client, member["headers"], created).status_code == 404
        assert _record(client, admin, created["id"])["expires_on"] == ENDS

    def test_no_session_is_a_401(self, client, admin, library):
        created = _register(client, admin, expires_on=ENDS)

        assert _renew(client, {}, created).status_code == 401

    def test_a_station_is_a_401_and_moves_nothing(self, client, admin, library):
        """The renewal carries no `station_route` mark, as registration carries none."""
        created = _register(client, admin, expires_on=ENDS)
        enrol = {"user_id": admin["user"]["id"], "label": "Counter"}
        shown = client.post("/api/stations", json=enrol, headers=admin["headers"] | HTTPS)
        token = client.post("/api/stations/redeem", json={"secret": shown.json()["secret"]}, headers=HTTPS)
        station = {"Authorization": f"Bearer {token.json()['access_token']}"}

        assert _renew(client, station, created).status_code == 401
        assert _record(client, admin, created["id"])["expires_on"] == ENDS


class TestTheStaffRecordsLoans:
    def test_a_member_reads_the_loan_history_retention_keeps(self, client, admin, member, make_book, library):
        patron = _register(client, admin)
        book = make_book(admin["headers"], title="Back again")
        loan = _returned(client, admin, book["id"], patron["id"])

        record = _staff_record(client, member, patron["id"]).json()

        assert [(row["id"], row["book_id"], row["title"]) for row in record["history"]] == [
            (loan["id"], book["id"], "Back again")
        ]
        assert record["open_loans"] == []

    def test_a_private_copy_in_history_shows_a_member_no_title_and_no_book(
        self, client, admin, member, make_book, library
    ):
        patron = _register(client, admin)
        diary = make_book(admin["headers"], title="A diary", is_private=True)
        _returned(client, admin, diary["id"], patron["id"])

        member_sees = _staff_record(client, member, patron["id"])
        admin_sees = _staff_record(client, admin, patron["id"]).json()

        assert [(row["book_id"], row["title"]) for row in member_sees.json()["history"]] == [(None, None)]
        assert "A diary" not in member_sees.text
        assert [row["title"] for row in admin_sees["history"]] == ["A diary"]

    def test_an_open_loan_of_a_private_copy_shows_a_member_no_title(
        self, client, admin, member, make_book, library
    ):
        patron = _register(client, admin)
        diary = make_book(admin["headers"], title="A diary", is_private=True)
        _lend(client, admin, diary["id"], patron["id"])
        _lend(client, admin, make_book(admin["headers"], title="An atlas")["id"], patron["id"])

        record = _staff_record(client, member, patron["id"]).json()

        assert [row["title"] for row in record["open_loans"]] == [None, "An atlas"]

    def test_another_patrons_loans_are_not_on_the_record(self, client, admin, member, make_book, library):
        patron = _register(client, admin, card_number="C1")
        other = _register(client, admin, card_number="C2")
        _returned(client, admin, make_book(admin["headers"])["id"], other["id"])

        record = _staff_record(client, member, patron["id"]).json()

        assert (record["open_loans"], record["history"]) == ([], [])

    def test_an_open_fee_on_a_private_copy_shows_a_member_no_title(
        self, client, db, admin, member, make_book, library
    ):
        patron = _register(client, admin)
        diary = make_book(admin["headers"], title="A diary", is_private=True)
        loan = _returned(client, admin, diary["id"], patron["id"])
        db.add(_damage_fee(patron["id"], loan["id"]))
        db.commit()

        record = _staff_record(client, member, patron["id"])

        assert [(fee["owed_minor"], fee["title"]) for fee in record.json()["open_fees"]] == [(50, None)]
        assert "A diary" not in record.text


class TestTheStaffNotes:
    """Members read and add notes, admins also edit and delete them (Q133)."""

    def test_a_member_adds_a_note_and_reads_it_on_the_record(self, client, admin, member, library):
        patron = _register(client, admin)

        added = _note(client, member, patron["id"], "  Prefers large print.  ")
        record = _staff_record(client, member, patron["id"]).json()

        assert added.status_code == 201, added.text
        assert [(note["body"], note["written_by"]) for note in record["notes"]] == [
            ("Prefers large print.", member["user"]["username"])
        ]

    def test_a_blank_note_is_refused(self, client, admin, member, library):
        patron = _register(client, admin)

        assert _note(client, member, patron["id"], "   ").status_code == 422

    @pytest.mark.parametrize(
        ("method", "body"), [("patch", {"body": "Changed."}), ("delete", None)], ids=["edit", "delete"]
    )
    def test_a_member_may_not_edit_or_delete_a_note(self, client, admin, member, library, method, body):
        patron = _register(client, admin)
        note = _note(client, member, patron["id"], "As written.").json()

        res = _call(client, method, f"{RECORDS}/{patron['id']}/notes/{note['id']}", body, member["headers"])

        assert res.status_code == 403
        assert [row["body"] for row in _staff_record(client, admin, patron["id"]).json()["notes"]] == [
            "As written."
        ]

    def test_an_admin_corrects_a_note_and_the_writer_stays(self, client, admin, member, library):
        patron = _register(client, admin)
        note = _note(client, member, patron["id"], "As written.").json()

        url = f"{RECORDS}/{patron['id']}/notes/{note['id']}"
        res = client.patch(url, json={"body": "Corrected."}, headers=admin["headers"])

        assert res.status_code == 200, res.text
        edited = res.json()
        assert (edited["body"], edited["written_by"]) == ("Corrected.", member["user"]["username"])
        assert edited["edited_at"] is not None

    def test_an_admin_deletes_a_note(self, client, admin, library):
        patron = _register(client, admin)
        note = _note(client, admin, patron["id"], "Gone soon.").json()

        res = client.delete(f"{RECORDS}/{patron['id']}/notes/{note['id']}", headers=admin["headers"])

        assert res.status_code == 204
        assert _staff_record(client, admin, patron["id"]).json()["notes"] == []

    def test_a_note_is_not_reached_through_another_patron(self, client, admin, library):
        patron = _register(client, admin, card_number="C1")
        other = _register(client, admin, card_number="C2")
        note = _note(client, admin, patron["id"], "About Pat.").json()

        res = client.delete(f"{RECORDS}/{other['id']}/notes/{note['id']}", headers=admin["headers"])

        assert res.status_code == 404

    def test_a_note_reaches_no_other_payload(self, client, admin, member, make_book, library):
        patron = _register(client, admin)
        _lend(client, admin, make_book(admin["headers"])["id"], patron["id"])
        _note(client, member, patron["id"], "Zebra crossing remark")

        answers = [
            _search(client, admin, {"q": "pat"}),
            client.get(f"{URL}/{patron['id']}", headers=admin["headers"]),
            client.patch(f"{URL}/{patron['id']}", json={"surname": "Lee"}, headers=admin["headers"]),
            _find(client, member, "pat"),
            client.get("/api/loans", headers=admin["headers"]),
        ]

        assert [res.status_code for res in answers] == [200] * len(answers)
        assert [res.request.url.path for res in answers if "Zebra" in res.text] == []


def _block(client, caller, patron_id: int, **body):
    return client.post(
        f"{RECORDS}/{patron_id}/blocks",
        json={"reason": "Damaged two books"} | body,
        headers=caller["headers"],
    )


class TestThePatronBlocks:
    """Staff place and lift a block at the record, any member in library mode as
    with notes, and only an admin deletes one (Q407); the reason is staff's, the
    message the patron's (ticket 851, Q390)."""

    def test_a_member_places_a_block_and_reads_it_on_the_record(self, client, admin, member, library):
        patron = _register(client, admin)
        ends = (datetime.now(UTC).date() + timedelta(days=30)).isoformat()

        placed = _block(client, member, patron["id"], message="  Please see the desk.  ", ends_on=ends)
        record = _staff_record(client, member, patron["id"]).json()

        assert placed.status_code == 201, placed.text
        assert [
            (row["reason"], row["message"], row["ends_on"], row["holds"], row["placed_by"])
            for row in record["blocks"]
        ] == [("Damaged two books", "Please see the desk.", ends, True, member["user"]["username"])]
        assert record["restriction"] == {"kind": "manual", "ends_on": ends, "message": "Please see the desk."}

    def test_a_blank_message_is_stored_as_none(self, client, admin, library):
        patron = _register(client, admin)

        assert _block(client, admin, patron["id"], message="   ").json()["message"] is None

    def test_a_blank_reason_is_refused(self, client, admin, library):
        patron = _register(client, admin)

        assert _block(client, admin, patron["id"], reason="   ").status_code == 422

    def test_a_last_day_before_today_is_refused_as_block_ended(self, client, admin, library):
        patron = _register(client, admin)
        yesterday = (datetime.now(UTC).date() - timedelta(days=2)).isoformat()

        res = _block(client, admin, patron["id"], ends_on=yesterday)

        assert (res.status_code, res.json()["detail"][0]["type"]) == (422, patrons_router.BLOCK_ENDED)
        assert _staff_record(client, admin, patron["id"]).json()["blocks"] == []

    def test_a_member_lifts_a_block_which_ends_and_stays_on_the_record(self, client, admin, member, library):
        patron = _register(client, admin)
        placed = _block(client, admin, patron["id"]).json()

        res = client.post(f"{RECORDS}/{patron['id']}/blocks/{placed['id']}/lift", headers=member["headers"])
        record = _staff_record(client, member, patron["id"]).json()

        assert res.status_code == 200, res.text
        assert [(row["holds"], row["lifted_by"]) for row in record["blocks"]] == [
            (False, member["user"]["username"])
        ]
        assert record["blocks"][0]["lifted_at"] is not None
        assert record["restriction"] is None

    def test_a_second_lift_keeps_the_first_stamp(self, client, admin, member, library):
        patron = _register(client, admin)
        placed = _block(client, admin, patron["id"]).json()
        lift = f"{RECORDS}/{patron['id']}/blocks/{placed['id']}/lift"

        first = client.post(lift, headers=member["headers"]).json()
        second = client.post(lift, headers=admin["headers"]).json()

        assert (second["lifted_by"], second["lifted_at"]) == (first["lifted_by"], first["lifted_at"])

    def test_a_member_may_not_delete_a_block(self, client, admin, member, library):
        patron = _register(client, admin)
        placed = _block(client, admin, patron["id"]).json()

        res = client.delete(f"{RECORDS}/{patron['id']}/blocks/{placed['id']}", headers=member["headers"])

        assert res.status_code == 403
        assert len(_staff_record(client, admin, patron["id"]).json()["blocks"]) == 1

    def test_an_admin_deletes_a_block_off_the_record(self, client, admin, library):
        patron = _register(client, admin)
        placed = _block(client, admin, patron["id"]).json()

        res = client.delete(f"{RECORDS}/{patron['id']}/blocks/{placed['id']}", headers=admin["headers"])
        record = _staff_record(client, admin, patron["id"]).json()

        assert res.status_code == 204
        assert (record["blocks"], record["restriction"]) == ([], None)

    def test_a_block_is_not_reached_through_another_patron(self, client, admin, library):
        patron = _register(client, admin, card_number="C1")
        other = _register(client, admin, card_number="C2")
        placed = _block(client, admin, patron["id"]).json()

        res = client.delete(f"{RECORDS}/{other['id']}/blocks/{placed['id']}", headers=admin["headers"])

        assert res.status_code == 404
        assert len(_staff_record(client, admin, patron["id"]).json()["blocks"]) == 1

    def test_a_member_in_a_household_may_neither_place_nor_lift_one(self, client, admin, member, db):
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        db.commit()
        patron = _register(client, admin)
        placed = _block(client, admin, patron["id"]).json()
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        db.commit()

        answers = [
            _block(client, member, patron["id"]).status_code,
            client.post(
                f"{RECORDS}/{patron['id']}/blocks/{placed['id']}/lift", headers=member["headers"]
            ).status_code,
        ]

        assert answers == [404, 404]

    def test_no_session_may_place_one(self, client, admin, library):
        patron = _register(client, admin)

        res = client.post(f"{RECORDS}/{patron['id']}/blocks", json={"reason": "Any"})

        assert res.status_code == 401

    def test_an_ended_block_stays_listed_and_holds_nothing(self, client, admin, db, library):
        patron = _register(client, admin)
        _block(client, admin, patron["id"])
        db.scalars(select(PatronBlock)).one().ends_on = datetime.now(UTC).date() - timedelta(days=2)
        db.commit()

        record = _staff_record(client, admin, patron["id"]).json()

        assert ([row["holds"] for row in record["blocks"]], record["restriction"]) == ([False], None)

    def test_the_export_carries_each_block_with_its_reason(self, client, admin, library):
        patron = _register(client, admin)
        _block(client, admin, patron["id"], reason="Shouted at staff")

        blocks = _export(client, admin, patron["id"]).json()["blocks"]

        assert [row["reason"] for row in blocks] == ["Shouted at staff"]

    def test_the_reason_reaches_no_other_payload(self, client, admin, member, library):
        patron = _register(client, admin)
        _block(client, member, patron["id"], reason="Zebra crossing remark")

        answers = [
            _search(client, admin, {"q": "pat"}),
            client.get(f"{URL}/{patron['id']}", headers=admin["headers"]),
            _find(client, member, "pat"),
        ]

        assert [res.status_code for res in answers] == [200] * len(answers)
        assert [res.request.url.path for res in answers if "Zebra" in res.text] == []


class TestTheExport:
    """`GET /api/patron-records/{id}/export`: what is held about a patron, for an access request."""

    def test_the_export_carries_the_notes(self, client, admin, member, library):
        patron = _register(client, admin)
        _note(client, member, patron["id"], "Prefers large print.")

        res = client.get(f"{RECORDS}/{patron['id']}/export", headers=admin["headers"])

        assert res.status_code == 200, res.text
        assert [note["body"] for note in res.json()["notes"]] == ["Prefers large print."]

    def test_the_export_carries_no_staff_action(self, client, admin, library):
        """The staff action log names a patron by id with no foreign key (Q404), so
        `patron_data`'s import check, which finds a patron's tables by their key,
        cannot see it: this is what keeps it out of the export."""
        patron = _register(client, admin)
        client.patch(f"{URL}/{patron['id']}", json={"wants_due_soon_mail": False}, headers=admin["headers"])

        res = client.get(f"{RECORDS}/{patron['id']}/export", headers=admin["headers"])

        assert res.status_code == 200, res.text
        assert ("patron_edited" in res.text, "wants_due_soon_mail" in res.text) == (False, True)

    def test_the_export_carries_contact_and_every_loan(self, client, admin, make_book, library):
        patron = _register(client, admin, **CONTACT)
        _returned(client, admin, make_book(admin["headers"], title="Back again")["id"], patron["id"])
        _lend(client, admin, make_book(admin["headers"], title="Still out")["id"], patron["id"])

        export = client.get(f"{RECORDS}/{patron['id']}/export", headers=admin["headers"]).json()

        assert (export["record"]["email"], export["record"]["card_number"]) == (
            CONTACT["email"],
            CONTACT["card_number"],
        )
        assert sorted(loan["title"] for loan in export["loans"]) == ["Back again", "Still out"]

    def test_neither_party_of_a_guarantee_exports_the_others_card_number(self, client, admin, library):
        """Each file names the other party, but a whole card lends at a self service station (ticket 885)."""
        parent = _register(client, admin, card_number="P1", surname="Roe", email=None)
        child = _register(client, admin, card_number="K1", surname="Roe", given_names="Kim", email=None)
        _guarantor(client, admin, child, "P1")

        childs = client.get(f"{RECORDS}/{child['id']}/export", headers=admin["headers"])
        parents = client.get(f"{RECORDS}/{parent['id']}/export", headers=admin["headers"])

        assert (childs.json()["record"]["guaranteed_by"]["surname"], "P1" in childs.text) == ("Roe", False)
        kin = parents.json()["record"]["guarantees"]
        assert ([them["given_names"] for them in kin], "K1" in parents.text) == (["Kim"], False)

    def test_the_export_saves_as_a_file_named_by_id_and_is_not_cached(self, client, admin, library):
        patron = _register(client, admin)

        res = client.get(f"{RECORDS}/{patron['id']}/export", headers=admin["headers"])

        named = f'attachment; filename="endpaper-patron-{patron["id"]}-'
        assert res.headers["content-disposition"].startswith(named)
        assert res.headers["cache-control"] == "no-store"

    def test_a_member_may_not_export_a_patron(self, client, admin, member, library):
        patron = _register(client, admin)

        assert client.get(f"{RECORDS}/{patron['id']}/export", headers=member["headers"]).status_code == 403

    def test_the_export_titles_the_patrons_own_loan_of_a_private_book(
        self, client, db, admin, member, make_book, library
    ):
        """The exporting admin does not own the diary, and the patron borrowed
        it, so their own export names it (owner, Q234)."""
        db.get(User, member["user"]["id"]).is_admin = True
        db.commit()
        patron = _register(client, admin)
        diary = make_book(admin["headers"], title="A diary", is_private=True)
        _returned(client, admin, diary["id"], patron["id"])

        loans = _export(client, member, patron["id"]).json()["loans"]

        assert [(loan["book_id"], loan["title"]) for loan in loans] == [(diary["id"], "A diary")]

    def test_the_export_titles_a_private_book_on_the_patrons_request_and_its_pickup(
        self, client, db, admin, member, make_book, library
    ):
        """The exporting admin does not own the diary, and the patron asked for
        it, so their own export names it on the request and on the pickup filed
        from it, as their loans are (owner, Q238)."""
        db.get(User, member["user"]["id"]).is_admin = True
        db.commit()
        patron = _register(client, admin)
        diary = make_book(admin["headers"], title="A diary", is_private=True)
        request = LoanRequest(
            book_id=diary["id"], requested_by_user_id=admin["user"]["id"], loaned_to_patron_id=patron["id"]
        )
        db.add(request)
        db.flush()
        db.add(
            Pickup(
                book_id=diary["id"],
                loaned_to_patron_id=patron["id"],
                source=PickupSource.APPROVAL,
                loan_request_id=request.id,
            )
        )
        db.commit()

        export = _export(client, member, patron["id"]).json()

        titled = [row["title"] for row in export["requests"]], [row["title"] for row in export["pickups"]]
        assert titled == (["A diary"], ["A diary"])

    def test_another_patrons_request_is_not_in_the_export(self, client, db, admin, make_book, library):
        patron = _register(client, admin)
        other = _register(client, admin, card_number="C2", surname="Roe")
        diary = make_book(admin["headers"], title="Their diary", is_private=True)
        asker, asked_for = admin["user"]["id"], other["id"]
        db.add(LoanRequest(book_id=diary["id"], requested_by_user_id=asker, loaned_to_patron_id=asked_for))
        db.commit()

        res = _export(client, admin, patron["id"])

        assert res.json()["requests"] == []
        assert "Their diary" not in res.text

    def test_the_export_titles_a_private_book_put_aside_for_the_patron(
        self, client, db, admin, member, make_book, library
    ):
        """The exporting admin does not own the diary, and it was put aside for
        the patron, so their own export names it, as their loans are (Q234)."""
        db.get(User, member["user"]["id"]).is_admin = True
        db.commit()
        patron = _register(client, admin)
        diary = make_book(admin["headers"], title="A diary", is_private=True)
        db.add(Pickup(book_id=diary["id"], loaned_to_patron_id=patron["id"], source=PickupSource.DESK))
        db.commit()

        pickups = _export(client, member, patron["id"]).json()["pickups"]

        assert [(row["title"], row["state"]) for row in pickups] == [("A diary", PickupState.REQUESTED)]

    def test_another_patrons_pickup_is_not_in_the_export(self, client, db, admin, make_book, library):
        patron = _register(client, admin)
        other = _register(client, admin, card_number="C2", surname="Roe")
        diary = make_book(admin["headers"], title="Their diary", is_private=True)
        db.add(Pickup(book_id=diary["id"], loaned_to_patron_id=other["id"], source=PickupSource.DESK))
        db.commit()

        res = _export(client, admin, patron["id"])

        assert res.json()["pickups"] == []
        assert "Their diary" not in res.text

    def test_the_export_titles_a_private_title_the_patron_waited_for(
        self, client, db, admin, member, make_book, library
    ):
        """The exporting admin does not own the diary, and the patron held a
        place for it, so their own export names it, as their loans are (Q234)."""
        db.get(User, member["user"]["id"]).is_admin = True
        db.commit()
        patron = _register(client, admin)
        diary = make_book(admin["headers"], title="A diary", is_private=True)
        instance_id = db.get(Book, diary["id"]).instance_id
        db.add(Hold(instance_id=instance_id, patron_id=patron["id"], source=HoldSource.PATRON))
        db.commit()

        holds = _export(client, member, patron["id"]).json()["holds"]

        assert [(row["title"], row["state"]) for row in holds] == [("A diary", HoldState.WAITING)]

    def test_another_patrons_hold_is_not_in_the_export(self, client, db, admin, make_book, library):
        patron = _register(client, admin)
        other = _register(client, admin, card_number="C2", surname="Roe")
        diary = make_book(admin["headers"], title="Their diary", is_private=True)
        instance_id = db.get(Book, diary["id"]).instance_id
        db.add(Hold(instance_id=instance_id, patron_id=other["id"], source=HoldSource.PATRON))
        db.commit()

        res = _export(client, admin, patron["id"])

        assert res.json()["holds"] == []
        assert "Their diary" not in res.text

    def _listed(self, client, db, admin, member, make_book, entries) -> tuple[int, dict[str, Any]]:
        """Export a patron after `entries(patron, other, keep)` kept titles; the patron's id and the file.

        `keep` makes a book titled `title` and keeps its title, or keeps the title `instance_id`
        when given; it returns the title's instance id.
        """
        db.get(User, member["user"]["id"]).is_admin = True
        settings_store.set_value(db, SettingKey.PUBLIC_CATALOGUE_ENABLED, "true")
        db.commit()
        patron = _register(client, admin)
        other = _register(client, admin, card_number="C2", surname="Roe")

        def keep(who: dict[str, Any], title: str = "", instance_id: int | None = None, **book: Any) -> int:
            if instance_id is None:
                made = make_book(admin["headers"], title=title, **book)
                instance_id = db.get(Book, made["id"]).instance_id
            at = datetime(2026, 1, 1)
            db.add(PatronListEntry(patron_id=who["id"], instance_id=instance_id, added_at=at))
            db.commit()
            return instance_id

        entries(patron, other, keep)
        return patron["id"], _export(client, member, patron["id"]).json()

    def test_the_export_lists_the_patrons_own_private_list_and_no_other_patrons(
        self, client, db, admin, member, make_book, library
    ):
        """The other patron keeps the patron's title too, so a read of every patron's rows lists it twice."""

        def entries(patron, other, keep):
            novel = keep(patron, "A novel")
            keep(other, "Their novel")
            keep(other, instance_id=novel)

        _, exported = self._listed(client, db, admin, member, make_book, entries)

        assert [row["title"] for row in exported["listed"]] == ["A novel"]
        assert "Their novel" not in str(exported)

    def test_the_export_names_no_listed_title_the_public_catalogue_hides(
        self, client, db, admin, member, make_book, library
    ):
        """Titled through the public shelf, as the patron's own list is (ticket 886, CLAUDE.md rule 2)."""

        def entries(patron, other, keep):
            keep(patron, "A novel")
            keep(patron, "A diary", is_private=True)

        patron_id, exported = self._listed(client, db, admin, member, make_book, entries)

        assert [row["title"] for row in exported["listed"]] == ["A novel"]
        assert "A diary" not in str(exported)
        assert db.scalar(select(func.count()).where(PatronListEntry.patron_id == patron_id)) == 2

    def test_the_export_names_no_listed_title_while_the_catalogue_is_unpublished(
        self, client, db, admin, member, make_book, library
    ):
        def entries(patron, other, keep):
            keep(patron, "A novel")
            settings_store.set_value(db, SettingKey.PUBLIC_CATALOGUE_ENABLED, "false")
            db.commit()

        _, exported = self._listed(client, db, admin, member, make_book, entries)

        assert exported["listed"] == []

    def test_the_export_names_who_closed_or_overrode_a_pickup_and_a_hold(
        self, client, db, admin, member, make_book, library
    ):
        patron = _register(client, admin)
        book = make_book(admin["headers"], title="Dune")
        at = datetime(2026, 11, 2, 9, 30)
        staff = {"closed_by_user_id": member["user"]["id"], "over_limit_by_user_id": admin["user"]["id"]}
        db.add(
            Pickup(
                book_id=book["id"],
                loaned_to_patron_id=patron["id"],
                source=PickupSource.DESK,
                state=PickupState.CANCELLED,
                closed_at=at,
                put_back_at=at,
                **staff,
            )
        )
        db.add(
            Hold(
                instance_id=db.get(Book, book["id"]).instance_id,
                patron_id=patron["id"],
                source=HoldSource.DESK,
                state=HoldState.CANCELLED,
                closed_at=at,
                **staff,
            )
        )
        db.commit()

        export = _export(client, admin, patron["id"]).json()

        names = (member["user"]["username"], admin["user"]["username"])
        pickup, hold = export["pickups"][0], export["holds"][0]
        assert (pickup["closed_by"], pickup["over_limit_by"]) == names
        assert pickup["put_back_at"] is not None
        assert (hold["closed_by"], hold["over_limit_by"]) == names

    def test_the_export_carries_every_receipt_with_its_void(self, client, admin, library):
        patron = _register(client, admin)
        _fees_in_force(client, admin)
        _charge(client, admin, patron["id"], 300)
        receipt = _pay(client, admin, patron["id"], 100)
        voided = client.post(
            f"/api/receipts/{receipt['id']}/void", json={"reason": "Wrong patron"}, headers=admin["headers"]
        )
        assert voided.status_code == 200, voided.text

        receipts = _export(client, admin, patron["id"]).json()["receipts"]

        assert [(row["id"], row["total_minor"], row["void_reason"]) for row in receipts] == [
            (receipt["id"], 100, "Wrong patron")
        ]
        assert receipts[0]["taken_by"] == admin["user"]["username"]

    def test_the_export_carries_each_settlement_with_a_waivers_reason(self, client, admin, library):
        patron = _register(client, admin)
        _fees_in_force(client, admin)
        fee = _charge(client, admin, patron["id"], 300)
        receipt = _pay(client, admin, patron["id"], 100)
        waived = client.post(
            f"/api/fees/{fee['id']}/waive", json={"reason": "Hardship"}, headers=admin["headers"]
        )
        assert waived.status_code == 200, waived.text

        (exported,) = _export(client, admin, patron["id"]).json()["fees"]

        settled = [(row["kind"], row["amount_minor"], row["reason"]) for row in exported["settlements"]]
        receipts = [row["receipt_id"] for row in exported["settlements"]]
        assert settled == [("payment", 100, None), ("waiver", 200, "Hardship")]
        assert receipts == [receipt["id"], None]

    def test_the_export_carries_sessions_and_codes_and_no_secret(self, client, db, admin, library):
        patron = _register(client, admin)
        at = datetime(2026, 11, 2, 9, 30)
        account = PatronAccount(
            patron_id=patron["id"],
            username="pat",
            password_hash="HASH-NEVER-EXPORTED",
            password_set_at=at,
            password_set_via="invite",
            created_at=at,
        )
        db.add(account)
        db.flush()
        db.add(PatronSession(account_id=account.id, device_id=7, started_at=at, last_seen_at=at))
        db.add(
            PatronCode(
                patron_id=patron["id"],
                purpose="invite",
                code_digest="DIGEST-NEVER-EXPORTED",
                delivery="slip",
                issued_by_user_id=admin["user"]["id"],
                created_at=at,
                expires_at=at + timedelta(days=7),
                used_at=at,
            )
        )
        db.commit()

        res = _export(client, admin, patron["id"])

        export = res.json()
        assert [(row["device_id"], row["ended_at"]) for row in export["sessions"]] == [(7, None)]
        assert [(row["purpose"], row["issued_by"]) for row in export["codes"]] == [
            ("invite", admin["user"]["username"])
        ]
        assert [secret for secret in ("HASH-NEVER", "DIGEST-NEVER") if secret in res.text] == []

    def test_the_export_carries_the_years_the_patron_borrowed_in_and_no_other_patrons(
        self, client, db, admin, library
    ):
        patron = _register(client, admin)
        other = _register(client, admin, card_number="C2", surname="Roe")
        db.add_all(
            [
                BorrowerYear(patron_id=patron["id"], year=2026),
                BorrowerYear(patron_id=patron["id"], year=2024),
                BorrowerYear(patron_id=other["id"], year=2025),
            ]
        )
        db.commit()

        assert _export(client, admin, patron["id"]).json()["borrower_years"] == [2024, 2026]

    def test_the_export_carries_the_patrons_own_reports_of_a_problem_with_a_record(
        self, client, db, admin, make_book, library
    ):
        patron = _register(client, admin)
        other = _register(client, admin, card_number="C2", surname="Roe")
        book = make_book(admin["headers"], title="Atlas")
        for who, body in ((patron, "Wrong year."), (other, "Not mine.")):
            at = datetime(2026, 12, 1)
            db.add(RecordReport(book_id=book["id"], patron_id=who["id"], body=body, reported_at=at))
        db.commit()

        reports = _export(client, admin, patron["id"]).json()["record_reports"]

        assert [(row["book_id"], row["body"]) for row in reports] == [(book["id"], "Wrong year.")]

    def test_the_export_carries_the_patrons_own_purchase_suggestions_with_their_state(
        self, client, db, admin, library
    ):
        patron = _register(client, admin)
        other = _register(client, admin, card_number="C2", surname="Roe")
        for who, title in ((patron, "Middlemarch"), (other, "Not mine")):
            db.add(PurchaseSuggestion(patron_id=who["id"], title=title, suggested_at=datetime(2026, 12, 1)))
        db.commit()

        listed = _export(client, admin, patron["id"]).json()["purchase_suggestions"]

        assert [(row["title"], row["state"]) for row in listed] == [("Middlemarch", "suggested")]

    def test_the_export_says_in_the_file_what_it_leaves_out(self, client, admin, library):
        patron = _register(client, admin)

        left_out = _export(client, admin, patron["id"]).json()["left_out"]

        assert left_out == list(LEFT_OUT)


class TestEveryPatronTableIsAccountedFor:
    """`patron_data.PATRON_TABLES` against the export: each table about a patron
    is a field of `PatronExportOut`, or a line of `LEFT_OUT` naming it.

    That every such table is declared is refused at import, in `patron_data`.
    Columns are not read, so a new column on a table already declared needs a
    reader.
    """

    def test_each_declared_table_is_a_field_of_the_export_or_a_line_left_out(self):
        unaccounted = [
            declared.table.name
            for declared in patron_data.PATRON_TABLES
            if declared.exported_as not in PatronExportOut.model_fields
            or (
                declared.exported_as == patron_data.LEFT_OUT_FIELD
                and not any(declared.table.name in line for line in LEFT_OUT)
            )
        ]

        assert unaccounted == []


class TestTheContactNotice:
    """An admin's edit to a patron's contact details mails the patron which
    fields changed and when, never the values (825 phase 11, Q134)."""

    def _edit(self, client, admin, patron_id: int, **fields):
        res = client.patch(f"{URL}/{patron_id}", json=fields, headers=admin["headers"])
        assert res.status_code == 200, res.text
        return res.json()

    def test_a_phone_change_mails_the_field_by_name_and_never_its_value(self, client, admin, mail):
        created = _register(client, admin)

        answer = self._edit(client, admin, created["id"], phone="0316 555 0199")

        [(config, _, body)] = mail
        assert (answer["contact_notice"], config.recipients, "phone number" in body, "555" in body) == (
            "sent",
            (PAT["email"],),
            True,
            False,
        )

    def test_an_email_change_mails_the_old_and_the_new_address_one_mail_each(self, client, admin, mail):
        created = _register(client, admin)

        self._edit(client, admin, created["id"], email="lee@example.net")

        assert sorted(config.recipients for config, _, _ in mail) == [("lee@example.net",), (PAT["email"],)]

    def test_neither_mail_names_either_address_in_its_text(self, client, admin, mail):
        created = _register(client, admin)

        self._edit(client, admin, created["id"], email="lee@example.net")

        assert [address in subject + body for _, subject, body in mail for address in ("lee@", "pat@")] == [
            False
        ] * 4

    def test_the_four_parts_of_an_address_are_named_once_as_the_postal_address(self, client, admin, mail):
        created = _register(client, admin)

        self._edit(client, admin, created["id"], street="Main Street", house_number="4", city="Linz")

        [(_, _, body)] = mail
        assert (body.count("postal address"), "Linz" in body, "Main" in body) == (1, False, False)

    def test_a_postcode_change_alone_is_named_as_the_postal_address(self, client, admin, mail):
        created = _register(client, admin)

        self._edit(client, admin, created["id"], postcode="8010")

        [(_, _, body)] = mail
        assert (body.count("postal address"), "8010" in body) == (1, False)

    def test_every_field_the_edit_takes_is_a_contact_column_or_named_as_none(self):
        # A contact field added to the form and not to CONTACT_COLUMNS would change silently.
        not_contact = {
            "card_number",
            "surname",
            "preferred_name",
            "given_names",
            "expires_on",
            "category_id",
            "fee_exempt",
            "forgets_returned_loans",
            "extra_fields",
            "wants_pickup_mail",
            "wants_due_soon_mail",
            "wants_expiry_mail",
            "wants_auto_renewal",
        }

        assert set(PatronUpdate.model_fields) - not_contact == set(patron_access.CONTACT_COLUMNS)

    def test_a_form_sending_every_field_back_unchanged_mails_nothing(self, client, admin, mail):
        created = _register(client, admin)
        # What `patronBody` sends on the frontend: every field, an empty one as null.
        form = {
            field: created[field]
            for field in (
                "card_number",
                "surname",
                "given_names",
                "email",
                "phone",
                "street",
                "house_number",
                "postcode",
                "city",
                "expires_on",
                "category_id",
            )
        } | {"fee_exempt": created["fee_exempt"] or False}

        answer = self._edit(client, admin, created["id"], **form | {"surname": "Roe"})

        assert (answer["contact_notice"], mail) == (None, [])

    def test_without_a_mail_server_the_edit_saves_and_says_no_notice_went(self, client, admin):
        created = _register(client, admin)

        answer = self._edit(client, admin, created["id"], phone="0316 555 0199")

        assert (answer["contact_notice"], answer["phone"]) == ("no_mail", "0316 555 0199")

    def test_a_patron_with_no_address_before_or_after_is_told_nothing_and_the_screen_says_so(
        self, client, admin, mail
    ):
        created = _register(client, admin, email=None)

        answer = self._edit(client, admin, created["id"], phone="0316 555 0199")

        assert (answer["contact_notice"], mail) == ("no_address", [])

    def test_an_address_cleared_is_still_told_at_the_address_it_was(self, client, admin, mail):
        created = _register(client, admin)

        self._edit(client, admin, created["id"], email=None)

        assert [config.recipients for config, _, _ in mail] == [(PAT["email"],)]

    def test_the_notice_is_logged_by_the_patrons_id_and_never_an_address(self, client, admin, mail, caplog):
        created = _register(client, admin)
        caplog.set_level(logging.INFO, logger="endpaper.auth")

        self._edit(client, admin, created["id"], email="lee@example.net")

        [record] = [r for r in caplog.records if getattr(r, "event", None) == "patron.contact_notice"]
        assert (record.fields, "example" in record.getMessage()) == (
            {"patron_id": created["id"], "notice": "sent"},
            False,
        )


def _a_refusal(db, patron_id: int, title: str = "Dune") -> None:
    """A card typed at a Lectern that filed nothing, as the visit router keeps it."""
    circulation.refuse_typed_request(
        db, patron_id, title, "already_requested", datetime.now(UTC).replace(tzinfo=None)
    )
    db.commit()


class TestARefusedTypedCardRequest:
    """Kept for the holder and the desk (Q291): on the staff record, in the export, gone with the patron."""

    def test_the_staff_record_lists_it_with_its_title_and_why(self, client, db, admin, member, library):
        patron = _register(client, admin)
        db.add(Book(title="Dune", added_by_user_id=admin["user"]["id"]))
        _a_refusal(db, patron["id"])

        listed = _staff_record(client, member, patron["id"]).json()["refused_requests"]

        assert [(row["title"], row["refusal"]) for row in listed] == [("Dune", "already_requested")]

    def test_the_staff_record_lists_a_title_the_viewer_cannot_see_with_no_title(
        self, client, db, admin, member, library
    ):
        patron = _register(client, admin)
        db.add(Book(title="Diary", added_by_user_id=admin["user"]["id"], is_private=True))
        _a_refusal(db, patron["id"], "Diary")

        listed = _staff_record(client, member, patron["id"]).json()["refused_requests"]

        assert [(row["title"], row["refusal"]) for row in listed] == [(None, "already_requested")]

    def test_the_export_carries_it(self, client, db, admin, library):
        patron = _register(client, admin)
        _a_refusal(db, patron["id"])

        export = _export(client, admin, patron["id"]).json()

        assert [row["title"] for row in export["refused_requests"]] == ["Dune"]

    def test_deleting_the_patron_deletes_it(self, client, db, admin):
        patron = _register(client, admin)
        _a_refusal(db, patron["id"])

        assert client.delete(f"{URL}/{patron['id']}", headers=admin["headers"]).status_code == 204

        db.expire_all()
        assert db.query(RefusedRequest).count() == 0


def _a_notice(db, patron_id: int, kind: PatronMessageKind, days_ago: int = 0) -> None:
    sent = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=days_ago)
    db.add(PatronMessage(patron_id=patron_id, kind=kind, sent_at=sent))
    db.commit()


class TestTheMessageLog:
    """Which mail reached the patron and when (ticket 891): on the record, in the export, gone with them."""

    def test_the_staff_record_lists_the_notices_newest_first(self, client, db, admin, member, library):
        patron = _register(client, admin)
        _a_notice(db, patron["id"], PatronMessageKind.PICKUP_READY, days_ago=2)
        _a_notice(db, patron["id"], PatronMessageKind.PATRON_MAIL)

        record = _staff_record(client, member, patron["id"]).json()

        assert ([row["kind"] for row in record["messages"]], record["messages_more"]) == (
            ["patron_mail", "pickup_ready"],
            False,
        )

    def test_another_patrons_notices_are_not_on_the_record(self, client, db, admin, member, library):
        patron, other = _register(client, admin), _register(client, admin, card_number="C1112223")
        _a_notice(db, other["id"], PatronMessageKind.DUE_SOON)

        assert _staff_record(client, member, patron["id"]).json()["messages"] == []

    def test_the_export_carries_them(self, client, db, admin, library):
        patron = _register(client, admin)
        _a_notice(db, patron["id"], PatronMessageKind.EXPIRY)

        export = _export(client, admin, patron["id"]).json()

        assert [row["kind"] for row in export["messages"]] == ["expiry"]

    def test_deleting_the_patron_deletes_them(self, client, db, admin):
        patron = _register(client, admin)
        _a_notice(db, patron["id"], PatronMessageKind.DUE_SOON)

        assert client.delete(f"{URL}/{patron['id']}", headers=admin["headers"]).status_code == 204

        db.expire_all()
        assert db.query(PatronMessage).count() == 0

    def test_the_record_lists_the_latest_and_says_that_more_are_kept(
        self, client, db, admin, member, library, monkeypatch
    ):
        monkeypatch.setattr(patrons_router, "HISTORY_SHOWN", 2)
        patron = _register(client, admin)
        for days_ago in (3, 2, 1):
            _a_notice(db, patron["id"], PatronMessageKind.DUE_SOON, days_ago=days_ago)

        record = _staff_record(client, member, patron["id"]).json()

        assert (len(record["messages"]), record["messages_more"]) == (2, True)

    def test_a_mailed_invite_is_logged_as_an_invite_code(self, client, db, admin, library, mail):
        patron = _register(client, admin)

        _invite(client, admin, patron["id"], "mail")

        assert _logged(db) == [(patron["id"], "invite_code")]

    def test_a_mailed_reset_from_the_desk_is_logged_as_a_reset_code(self, client, db, admin, library, mail):
        patron = _joined(client, admin)

        _send_reset(client, admin, patron["id"], "mail")

        assert _logged(db) == [(patron["id"], "reset_code")]

    def test_a_contact_notice_is_logged_once_for_each_address_it_reached(self, client, db, admin, mail):
        patron = _register(client, admin)

        res = client.patch(
            f"{URL}/{patron['id']}", json={"email": "lee@example.net"}, headers=admin["headers"]
        )

        assert (res.status_code, _logged(db)) == (
            200,
            [(patron["id"], "contact_changed"), (patron["id"], "contact_changed")],
        )

    def test_a_mail_the_server_refused_is_not_logged(self, client, db, admin, library, mail, monkeypatch):
        def refused(*_args: object) -> None:
            raise OSError("unreachable")

        monkeypatch.setattr(mailer, "send", refused)
        patron = _register(client, admin)

        assert _invite(client, admin, patron["id"], "mail").status_code == 201
        assert _logged(db) == []


def _logged(db) -> list[tuple[int, str]]:
    db.expire_all()
    return [(row.patron_id, row.kind) for row in db.query(PatronMessage).order_by(PatronMessage.id)]


class TestThePreferredName:
    """The name a patron asks to be called by (ticket 880), beside the registered one."""

    def test_the_admin_record_reads_it_back(self, client, admin):
        created = _register(client, admin, preferred_name="  Robin ")

        record = client.get(f"{URL}/{created['id']}", headers=admin["headers"]).json()

        assert record["preferred_name"] == "Robin"

    def test_the_desk_reads_it_on_a_found_row(self, client, admin, member, library):
        _register(client, admin, preferred_name="Robin")

        [row] = _find(client, member, "lee").json()["patrons"]

        assert row["preferred_name"] == "Robin"

    def test_null_clears_it(self, client, admin):
        created = _register(client, admin, preferred_name="Robin")

        res = client.patch(f"{URL}/{created['id']}", json={"preferred_name": None}, headers=admin["headers"])

        assert res.json()["preferred_name"] is None


WARNED = {"warn_of_duplicates": True}


class TestTheDuplicateWarning:
    """A registration asking for it is warned of a patron it may repeat (ticket 880)."""

    def test_the_same_name_folded_is_a_409_naming_how_many(self, client, db, admin):
        _register(client, admin, surname="Müller", given_names="Pat")

        res = client.post(
            URL,
            json=PAT | {"card_number": "C2", "surname": "MULLER", "warn_of_duplicates": True},
            headers=admin["headers"],
        )

        _says_only_how_many(res, PAT | {"surname": "Müller"})
        assert db.query(Patron).count() == 1

    def test_the_same_body_without_the_warning_registers(self, client, db, admin):
        _register(client, admin)

        _register(client, admin, card_number="C2")

        assert db.query(Patron).count() == 2

    def test_other_given_names_are_no_duplicate(self, client, admin):
        _register(client, admin, email=None)

        _register(client, admin, card_number="C2", given_names="Sam", email=None, warn_of_duplicates=True)

    def test_the_admin_is_warned_of_the_same_email_under_another_name(self, client, admin):
        _register(client, admin)

        res = client.post(
            URL,
            json=PAT | {"card_number": "C2", "surname": "Roe", "email": "PAT@example.org"} | WARNED,
            headers=admin["headers"],
        )

        assert res.status_code == 409, res.text

    def test_an_address_with_an_accented_letter_in_another_case_is_the_same_email(self, client, admin):
        """SQLite's `lower()` folds ASCII only, so a fold in SQL misses `Ä`."""
        _register(client, admin, email="ärzte@example.org")

        res = client.post(
            URL,
            json=PAT | {"card_number": "C2", "surname": "Roe", "email": "ÄRZTE@example.org"} | WARNED,
            headers=admin["headers"],
        )

        assert res.status_code == 409, res.text

    def test_a_member_is_never_warned_by_an_email_address(self, client, admin, member, library):
        """A match on the address alone would tell the member who uses it."""
        _register(client, admin)

        res = _member_registers(client, member, card_number="C2", surname="Roe", warn_of_duplicates=True)

        assert res.status_code == 201, res.text

    def test_a_member_is_warned_by_the_name(self, client, admin, member, library):
        _register(client, admin)

        res = _member_registers(client, member, card_number="C2", warn_of_duplicates=True)

        _says_only_how_many(res, PAT)


def _says_only_how_many(res, held: dict) -> None:
    """The 409 carries the code and how many were found, and names none of them.

    Every key but the message is pinned, so an id or a name added beside the
    count goes red; the message is read only for the held patron's details.
    """
    detail = res.json()["detail"]
    assert (res.status_code, detail | {"message": ""}) == (
        409,
        {"message": "", "code": "possible_duplicate", "count": 1},
    )
    named = [held[key] for key in ("surname", "given_names", "email") if held[key] in detail["message"]]
    assert named == []


FIELDS = f"{URL}/fields"


def _define(client, admin, name: str = "School") -> int:
    res = client.post(FIELDS, json={"name": name}, headers=admin["headers"])
    assert res.status_code == 201, res.text
    return res.json()["id"]


class TestPatronFields:
    """Fields an admin defines for every patron's record (ticket 880)."""

    def test_a_value_given_at_registration_is_on_the_record(self, client, admin):
        field_id = _define(client, admin)

        created = _register(client, admin, extra_fields=[{"field_id": field_id, "value": "North"}])

        assert created["extra_fields"] == [{"field_id": field_id, "name": "School", "value": "North"}]

    def test_an_edit_changes_one_value_and_null_clears_another(self, client, admin):
        school, year = _define(client, admin), _define(client, admin, "Year")
        created = _register(
            client,
            admin,
            extra_fields=[{"field_id": school, "value": "North"}, {"field_id": year, "value": "3"}],
        )

        res = client.patch(
            f"{URL}/{created['id']}",
            json={"extra_fields": [{"field_id": school, "value": "South"}, {"field_id": year}]},
            headers=admin["headers"],
        )

        assert res.json()["extra_fields"] == [{"field_id": school, "name": "School", "value": "South"}]

    def test_a_field_that_does_not_exist_is_a_409_and_stores_nothing(self, client, db, admin):
        res = client.post(
            URL, json=PAT | {"extra_fields": [{"field_id": 99, "value": "North"}]}, headers=admin["headers"]
        )

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "field_unavailable")
        assert db.query(Patron).count() == 0

    def test_a_name_another_field_carries_in_any_case_is_a_409(self, client, admin):
        _define(client, admin)

        res = client.post(FIELDS, json={"name": "SCHOOL"}, headers=admin["headers"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "field_name_taken")

    def test_a_rename_is_read_on_every_record(self, client, admin):
        field_id = _define(client, admin)
        created = _register(client, admin, extra_fields=[{"field_id": field_id, "value": "North"}])

        client.patch(f"{FIELDS}/{field_id}", json={"name": "Club"}, headers=admin["headers"])

        record = client.get(f"{URL}/{created['id']}", headers=admin["headers"]).json()
        assert record["extra_fields"] == [{"field_id": field_id, "name": "Club", "value": "North"}]

    def test_deleting_a_field_deletes_every_value_of_it(self, client, db, admin):
        field_id = _define(client, admin)
        _register(client, admin, extra_fields=[{"field_id": field_id, "value": "North"}])

        res = client.delete(f"{FIELDS}/{field_id}", headers=admin["headers"])

        assert (res.status_code, db.query(PatronFieldValue).count()) == (204, 0)

    def test_the_list_is_by_name(self, client, admin):
        _define(client, admin, "Year")
        _define(client, admin, "club")

        names = [row["name"] for row in client.get(FIELDS, headers=admin["headers"]).json()]

        assert names == ["club", "Year"]

    def test_a_member_registering_cannot_set_a_value(self, client, db, admin, member, library):
        field_id = _define(client, admin)

        _member_registers(client, member, extra_fields=[{"field_id": field_id, "value": "North"}])

        assert db.query(PatronFieldValue).count() == 0

    def test_one_field_past_the_bound_is_a_409_and_stores_nothing(self, client, db, admin):
        for n in range(PATRON_FIELDS_MAX):
            _define(client, admin, f"Detail {n}")

        res = client.post(FIELDS, json={"name": "One more"}, headers=admin["headers"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "fields_full")
        assert db.query(PatronField).count() == PATRON_FIELDS_MAX

    def test_more_values_than_the_bound_is_a_422(self, client, db, admin):
        field_id = _define(client, admin)
        values = [{"field_id": field_id, "value": "North"}] * (PATRON_FIELDS_MAX + 1)

        res = client.post(URL, json=PAT | {"extra_fields": values}, headers=admin["headers"])

        assert (res.status_code, db.query(Patron).count()) == (422, 0)

    @pytest.mark.parametrize(
        ("length", "stored"), [(PATRON_FIELD_VALUE_MAX, True), (PATRON_FIELD_VALUE_MAX + 1, False)]
    )
    def test_a_value_is_stored_up_to_its_bound_and_refused_past_it(self, client, db, admin, length, stored):
        field_id = _define(client, admin)

        res = client.post(
            URL,
            json=PAT | {"extra_fields": [{"field_id": field_id, "value": "x" * length}]},
            headers=admin["headers"],
        )

        assert (res.status_code, db.query(PatronFieldValue).count()) == ((201, 1) if stored else (422, 0))


class TestTheStaffActionLog:
    """`GET /api/patrons/actions` (ticket 890, Q404): who changed which field of
    a patron and when, newest first, a name withheld."""

    @staticmethod
    def _log(client, admin) -> list[tuple]:
        res = client.get(f"{URL}/actions", headers=admin["headers"])
        assert res.status_code == 200, res.text
        return [
            tuple(row[key] for key in ("action", "patron_id", "field", "before", "after", "withheld", "by"))
            for row in res.json()["items"]
        ]

    def test_an_edit_lists_each_field_it_moved_newest_first_with_a_name_withheld(self, client, admin):
        created = _register(client, admin)
        client.patch(f"{URL}/{created['id']}", json={"surname": "Roe"}, headers=admin["headers"])

        client.patch(f"{URL}/{created['id']}", json={"wants_due_soon_mail": False}, headers=admin["headers"])

        assert self._log(client, admin) == [
            ("patron_edited", created["id"], "wants_due_soon_mail", "true", "false", False, "admin"),
            ("patron_edited", created["id"], "surname", None, None, True, "admin"),
            ("patron_created", created["id"], None, None, None, False, "admin"),
        ]

    def test_an_edit_that_moves_nothing_lists_nothing(self, client, admin):
        created = _register(client, admin)

        client.patch(f"{URL}/{created['id']}", json={"city": PAT["city"]}, headers=admin["headers"])

        assert [row[0] for row in self._log(client, admin)] == ["patron_created"]

    def test_an_erasure_stays_in_the_log_under_the_patrons_id_alone(self, client, db, admin):
        created = _register(client, admin)

        assert client.delete(f"{URL}/{created['id']}", headers=admin["headers"]).status_code == 204

        assert (self._log(client, admin)[0], db.get(Patron, created["id"])) == (
            ("patron_erased", created["id"], None, None, None, False, "admin"),
            None,
        )

    def test_a_member_registering_a_patron_at_the_desk_is_logged(self, client, admin, member, library):
        res = _member_registers(client, member)
        assert res.status_code == 201, res.text

        assert self._log(client, admin) == [
            ("patron_created", res.json()["id"], None, None, None, False, member["user"]["username"])
        ]

    def test_a_batch_edit_lists_the_expiry_it_moved(self, client, admin):
        created = _register(client, admin, expires_on=ENDS)

        body = {"patron_ids": [created["id"]], "expires_on": RENEWED}
        assert client.post(f"{URL}/batch", json=body, headers=admin["headers"]).status_code == 200

        assert self._log(client, admin)[0] == (
            "patron_edited",
            created["id"],
            "expires_on",
            ENDS,
            RENEWED,
            False,
            "admin",
        )

    def test_a_replaced_card_is_listed_with_its_number_withheld(self, client, admin):
        created = _register(client, admin)

        assert client.post(f"{URL}/{created['id']}/card", headers=admin["headers"]).status_code == 200

        assert self._log(client, admin)[0] == (
            "patron_edited",
            created["id"],
            "card_number",
            None,
            None,
            True,
            "admin",
        )

    def test_a_guarantor_named_is_listed_by_id(self, client, admin):
        child = _register(client, admin)
        guarantor = _register(client, admin, card_number="C2")

        assert _guarantor(client, admin, child, "C2").status_code == 200

        assert self._log(client, admin)[0] == (
            "patron_edited",
            child["id"],
            "guarantor_id",
            None,
            str(guarantor["id"]),
            False,
            "admin",
        )

    def test_a_field_an_admin_defined_moved_by_an_edit_is_listed_withheld(self, client, admin):
        created = _register(client, admin)
        body = {"extra_fields": [{"field_id": _define(client, admin), "value": "Lindenschule"}]}

        assert client.patch(f"{URL}/{created['id']}", json=body, headers=admin["headers"]).status_code == 200

        assert self._log(client, admin)[0] == (
            "patron_edited",
            created["id"],
            "extra_fields",
            None,
            None,
            True,
            "admin",
        )

    def test_the_renew_button_lists_the_end_it_moved(self, client, admin):
        created = _register(client, admin, expires_on=ENDS)

        assert _renew(client, admin["headers"], created).status_code == 200

        assert self._log(client, admin)[0] == (
            "patron_edited",
            created["id"],
            "expires_on",
            ENDS,
            RENEWED,
            False,
            "admin",
        )

    def test_closing_an_account_is_listed(self, client, admin, library):
        created = _register(client, admin)
        _invite(client, admin, created["id"])

        closed = client.delete(f"{URL}/{created['id']}/account", headers=admin["headers"] | HTTPS)
        assert closed.status_code == 204

        assert self._log(client, admin)[0] == (
            "account_closed",
            created["id"],
            None,
            None,
            None,
            False,
            "admin",
        )
