"""Tests for backend/routers/loans.py: a copy's alert and accompanying
materials shown at the desk's scans, and a damaged copy asked about once at
every lend (ticket 853, owner Q392)."""

import pytest

from models import Loan
from routers import loans as loans_module
from tests.routers.test_loans import (
    DESK,
    _a_patron,
    _ask_to_lend,
    _on_an_approval_shelf,
    _onto_a_reading_room_shelf,
    _station_for,
    library_mode,
)


@pytest.fixture
def book(admin, make_book) -> dict:
    return make_book(admin["headers"], title="Atlas")


def _patch(client, headers, book_id: int, **fields):
    return client.patch(f"/api/books/{book_id}", json=fields, headers=headers)


def _checkout(client, headers, book, patron, **extra):
    body = {"book_id": book["id"], "card_number": patron["card_number"]} | extra
    return client.post(f"{DESK}/checkout", json=body, headers=headers)


def _shown(answer) -> tuple:
    copy = answer.json()["copies"][0]
    return copy["alert"], copy["materials"]


class TestRecordingThem:
    def test_each_is_stored_on_one_line(self, client, admin, book):
        res = _patch(
            client, admin["headers"], book["id"], alert=" Map in\nthe pocket ", materials="1 CD,\n1 map"
        )

        assert (res.json()["alert"], res.json()["materials"]) == ("Map in the pocket", "1 CD, 1 map")

    def test_a_blank_clears_them(self, client, admin, book):
        _patch(client, admin["headers"], book["id"], alert="Map", materials="1 CD")

        res = _patch(client, admin["headers"], book["id"], alert=" ", materials="")

        assert (res.json()["alert"], res.json()["materials"]) == (None, None)

    def test_one_wider_than_the_column_is_422(self, client, admin, book):
        assert _patch(client, admin["headers"], book["id"], alert="a" * 201).status_code == 422
        assert _patch(client, admin["headers"], book["id"], materials="a" * 201).status_code == 422

    def test_a_copy_added_beside_another_is_given_its_own(self, client, admin, book):
        headers = admin["headers"]
        _patch(client, headers, book["id"], alert="Map in the pocket")

        res = client.post(f"/api/books/{book['id']}/copies", json={"materials": "1 CD"}, headers=headers)

        assert (res.status_code, res.json()["alert"], res.json()["materials"]) == (201, None, "1 CD")


class TestTheDeskShowsThem:
    def test_a_checkout_answers_them_with_the_copy(self, client, admin, book):
        _patch(client, admin["headers"], book["id"], alert="Map in the pocket", materials="1 CD")
        patron = _a_patron(client, admin)

        res = _checkout(client, admin["headers"], book, patron)

        assert res.status_code == 200, res.text
        assert _shown(res) == ("Map in the pocket", "1 CD")

    def test_a_return_answers_them_with_the_copy(self, client, admin, book):
        _patch(client, admin["headers"], book["id"], alert="Map in the pocket", materials="1 CD")
        _checkout(client, admin["headers"], book, _a_patron(client, admin))

        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=admin["headers"])

        assert res.status_code == 200, res.text
        assert _shown(res) == ("Map in the pocket", "1 CD")

    def test_a_station_return_answers_them_too(self, client, admin, book):
        _patch(client, admin["headers"], book["id"], materials="1 CD")
        _checkout(client, admin["headers"], book, _a_patron(client, admin))

        res = client.post(f"{DESK}/return", json={"book_id": book["id"]}, headers=_station_for(client, admin))

        assert res.status_code == 200, res.text
        assert _shown(res) == (None, "1 CD")


class TestADamagedCopy:
    def test_a_desk_checkout_is_a_409_and_lends_nothing(self, client, admin, book, db):
        _patch(client, admin["headers"], book["id"], condition="damaged")

        res = _checkout(client, admin["headers"], book, _a_patron(client, admin))

        # The literal, not the constant: every client branches on this string,
        # so a renamed constant must fail here rather than pass with them.
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "damaged")
        assert db.query(Loan).count() == 0

    def test_the_confirmed_checkout_lends(self, client, admin, book, db):
        _patch(client, admin["headers"], book["id"], condition="damaged")
        patron = _a_patron(client, admin)

        res = _checkout(client, admin["headers"], book, patron, acknowledge_damaged=True)

        assert res.status_code == 200, res.text
        assert db.query(Loan).one().loaned_to_patron_id == patron["id"]

    def test_confirming_a_copy_not_for_loan_does_not_pass_the_damage(self, client, admin, book):
        _patch(client, admin["headers"], book["id"], condition="damaged")

        res = _checkout(
            client, admin["headers"], book, _a_patron(client, admin), acknowledge_not_lendable=True
        )

        assert res.json()["detail"]["code"] == loans_module.DAMAGED

    def test_a_station_asks_and_lends_once_confirmed(self, client, admin, book):
        _patch(client, admin["headers"], book["id"], condition="damaged")
        patron = _a_patron(client, admin)
        station = _station_for(client, admin)

        asked = _checkout(client, station, book, patron)
        lent = _checkout(client, station, book, patron, acknowledge_damaged=True)

        assert (asked.status_code, asked.json()["detail"]["code"]) == (409, loans_module.DAMAGED)
        assert lent.status_code == 200, lent.text

    def test_the_lend_on_the_patrons_record_asks_too(self, client, admin, book):
        _patch(client, admin["headers"], book["id"], condition="damaged")
        patron = _a_patron(client, admin)
        url = f"{DESK}/patrons/{patron['id']}"

        asked = client.post(url, json={"book_id": book["id"]}, headers=admin["headers"])
        lent = client.post(
            url, json={"book_id": book["id"], "acknowledge_damaged": True}, headers=admin["headers"]
        )

        assert (asked.status_code, asked.json()["detail"]["code"]) == (409, loans_module.DAMAGED)
        assert lent.json()["outcome"] == "lent"

    def test_the_lend_on_the_copy_page_asks_too(self, client, admin, member, book):
        _patch(client, admin["headers"], book["id"], condition="damaged")
        body = {"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]}

        asked = client.post("/api/loans", json=body, headers=admin["headers"])
        lent = client.post("/api/loans", json=body | {"acknowledge_damaged": True}, headers=admin["headers"])

        assert (asked.status_code, asked.json()["detail"]["code"]) == (409, loans_module.DAMAGED)
        assert lent.status_code == 201, lent.text

    def test_one_already_out_answers_that_it_is_out_rather_than_asking(self, client, admin, book):
        _checkout(client, admin["headers"], book, _a_patron(client, admin))
        _patch(client, admin["headers"], book["id"], condition="damaged")

        res = _checkout(client, admin["headers"], book, _a_patron(client, admin, "C2"))

        assert res.json()["detail"]["code"] == loans_module.ALREADY_OUT

    def test_a_date_typed_for_a_reading_room_copy_is_refused_before_the_damage_is_asked(
        self, client, admin, book, db
    ):
        """A confirmation followed by the date's refusal would be asked again,
        since the rescan carries no flag."""
        _patch(client, admin["headers"], book["id"], condition="damaged")
        _onto_a_reading_room_shelf(client, admin, book["id"])

        patron = _a_patron(client, admin)

        res = _checkout(client, admin["headers"], book, patron, due_at="2036-12-10T22:59:59Z")

        assert (res.status_code, res.json()["detail"][0]["type"]) == (422, loans_module.READING_ROOM_DUE)
        assert db.query(Loan).count() == 0

    def test_a_scan_on_a_held_patron_asks_too(self, client, admin, book, db):
        library_mode(db)
        db.commit()
        _patch(client, admin["headers"], book["id"], condition="damaged")
        patron = _a_patron(client, admin)
        code = client.post(f"{DESK}/patrons/{patron['id']}/hold", headers=admin["headers"]).json()["code"]
        hold = client.post(f"{DESK}/hold", json={"code": code}, headers=admin["headers"]).json()["hold"]
        body = {"hold": hold, "book_id": book["id"]}

        asked = client.post(f"{DESK}/held", json=body, headers=admin["headers"])
        confirmed = body | {"acknowledge_damaged": True}
        lent = client.post(f"{DESK}/held", json=confirmed, headers=admin["headers"])

        assert (asked.status_code, asked.json()["detail"]["code"]) == (409, loans_module.DAMAGED)
        assert lent.json()["outcome"] == "lent", lent.text


class TestADamagedCopyOnAnApprovalShelf:
    """The damage is asked once, of whoever hands the copy over: never at the
    member's lend that files the request, nor at its approval, which lend
    nothing."""

    @pytest.fixture
    def approval(self, client, admin, book) -> dict:
        _patch(client, admin["headers"], book["id"], condition="damaged")
        return _on_an_approval_shelf(client, admin, book)

    def test_a_members_lend_files_the_request_without_asking(self, client, member, approval):
        assert _ask_to_lend(client, member, approval)["status"] == "pending"

    def test_the_approval_does_not_ask(self, client, admin, member, approval):
        asked = _ask_to_lend(client, member, approval)

        res = client.post(f"/api/loans/requests/{asked['id']}/approve", headers=admin["headers"])

        assert res.status_code == 200, res.text

    def test_the_collection_asks_and_lends_once_confirmed(self, client, admin, member, approval):
        asked = _ask_to_lend(client, member, approval)
        client.post(f"/api/loans/requests/{asked['id']}/approve", headers=admin["headers"])
        body = {"book_id": approval["id"], "loaned_to_name": "Kim"}

        refused = client.post("/api/loans", json=body, headers=member["headers"])
        lent = client.post("/api/loans", json=body | {"acknowledge_damaged": True}, headers=member["headers"])

        assert (refused.status_code, refused.json()["detail"]["code"]) == (409, loans_module.DAMAGED)
        assert lent.status_code == 201, lent.text
