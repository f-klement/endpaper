"""The print queue's doors: role layouts and holders for an admin, route (a) for a member."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select

import printing
import settings_store
from enums import PrintRole, SettingKey
from models import Printer, PrintJobItem, Station
from tests.helpers import a_pickup

AT = datetime(2026, 12, 1, 9, 0)
STOCK = "Avery L7651"
ROLES = "/api/print/roles"
JOBS = "/api/print/jobs"


def _printer(db, user_id: int, *, stock: str | None = STOCK, paper: str | None = None) -> int:
    """A printer on a live station acting as `user_id`, written directly: declaring one is tested there."""
    station = Station(
        user_id=user_id,
        label="Desk",
        epoch="e",
        enrolled_at=AT - timedelta(days=1),
        expires_at=AT + timedelta(days=90),
    )
    db.add(station)
    db.flush()
    printer = Printer(station_id=station.id, name="Laser", stock=stock, paper=paper)
    db.add(printer)
    db.commit()
    return printer.id


def _laid_out(client, admin, role: PrintRole, **layout) -> None:
    res = client.put(f"{ROLES}/{role.value}", json=layout or {"stock": STOCK}, headers=admin["headers"])
    assert res.status_code == 200, res.text


def _hold(client, admin, role: PrintRole, printer_id: int):
    return client.put(f"{ROLES}/{role.value}/holders/{printer_id}", headers=admin["headers"])


def _listed(client, account) -> list[dict]:
    res = client.get(JOBS, headers=account["headers"])
    assert res.status_code == 200, res.text
    return res.json()


def _items(db) -> int:
    return db.scalar(select(func.count()).select_from(PrintJobItem))


def _refusal(res) -> str:
    """The `code` of a 409, which the frontend words in the reader's language."""
    assert res.status_code == 409, res.text
    return res.json()["detail"]["code"]


def _patron_id(client, admin) -> int:
    patron = {"card_number": "C1", "surname": "Lee", "given_names": "Pat"}
    res = client.post("/api/patrons", json=patron, headers=admin["headers"])
    assert res.status_code == 201, res.text
    return res.json()["id"]


@pytest.fixture
def library(db) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")


class TestHolders:
    def test_a_printer_loaded_with_the_roles_stock_becomes_a_holder(self, client, admin, db):
        _laid_out(client, admin, PrintRole.SPINE_LABEL)
        printer_id = _printer(db, admin["user"]["id"])
        res = _hold(client, admin, PrintRole.SPINE_LABEL, printer_id)
        spine = next(role for role in res.json() if role["role"] == PrintRole.SPINE_LABEL.value)
        assert [holder["printer_id"] for holder in spine["holders"]] == [printer_id]

    def test_a_printer_loaded_with_another_stock_is_refused(self, client, admin, db):
        _laid_out(client, admin, PrintRole.SPINE_LABEL)
        printer_id = _printer(db, admin["user"]["id"], stock=None, paper="a4")
        assert _refusal(_hold(client, admin, PrintRole.SPINE_LABEL, printer_id)) == "stock_mismatch"

    def test_a_role_with_no_layout_takes_no_holder(self, client, admin, db):
        printer_id = _printer(db, admin["user"]["id"])
        assert _refusal(_hold(client, admin, PrintRole.SPINE_LABEL, printer_id)) == "no_layout"

    def test_the_card_role_reaches_no_volunteers_station(self, client, admin, member, db):
        _laid_out(client, admin, PrintRole.LIBRARY_CARD)
        printer_id = _printer(db, member["user"]["id"])
        assert _refusal(_hold(client, admin, PrintRole.LIBRARY_CARD, printer_id)) == "card_needs_an_admin"

    def test_the_card_role_reaches_an_admins_station(self, client, admin, db):
        _laid_out(client, admin, PrintRole.LIBRARY_CARD)
        printer_id = _printer(db, admin["user"]["id"])
        assert _hold(client, admin, PrintRole.LIBRARY_CARD, printer_id).status_code == 200

    def test_a_layout_change_is_refused_while_a_holder_is_loaded_otherwise(self, client, admin, db):
        _laid_out(client, admin, PrintRole.SPINE_LABEL)
        _hold(client, admin, PrintRole.SPINE_LABEL, _printer(db, admin["user"]["id"]))
        res = client.put(f"{ROLES}/spine_label", json={"stock": "Avery L7160"}, headers=admin["headers"])
        assert _refusal(res) == "holders_differ"

    def test_a_paper_size_on_a_label_role_is_refused(self, client, admin):
        res = client.put(f"{ROLES}/spine_label", json={"paper": "a4"}, headers=admin["headers"])
        assert _refusal(res) == "wrong_kind"

    def test_a_stock_the_library_does_not_have_is_refused(self, client, admin):
        res = client.put(f"{ROLES}/spine_label", json={"stock": "No such stock"}, headers=admin["headers"])
        assert res.status_code == 400

    def test_a_member_may_not_see_the_roles(self, client, member):
        assert client.get(ROLES, headers=member["headers"]).status_code == 403

    def test_letting_go_of_a_role_not_held_is_404(self, client, admin, db):
        printer_id = _printer(db, admin["user"]["id"])
        res = client.delete(f"{ROLES}/spine_label/holders/{printer_id}", headers=admin["headers"])
        assert res.status_code == 404


class TestPrintingByHand:
    def test_a_member_is_not_shown_a_card_job(self, client, admin, member, db):
        printing.enqueue(db, PrintRole.LIBRARY_CARD, AT, patron_ids=[_patron_id(client, admin)])
        db.commit()
        assert _listed(client, member) == []

    def test_an_admin_is_shown_a_card_job(self, client, admin, db):
        printing.enqueue(db, PrintRole.LIBRARY_CARD, AT, patron_ids=[_patron_id(client, admin)])
        db.commit()
        assert [job["role"] for job in _listed(client, admin)] == [PrintRole.LIBRARY_CARD.value]

    def test_a_member_may_not_mark_a_card_job_printed(self, client, admin, member, db):
        job_id = printing.enqueue(db, PrintRole.LIBRARY_CARD, AT, patron_ids=[_patron_id(client, admin)]).id
        db.commit()
        assert client.post(f"{JOBS}/{job_id}/printed", headers=member["headers"]).status_code == 404

    def test_a_job_marked_printed_leaves_the_list(self, client, admin, make_book, db):
        book_id = make_book(admin["headers"])["id"]
        job_id = printing.enqueue(db, PrintRole.SPINE_LABEL, AT, book_ids=[book_id]).id
        db.commit()
        assert client.post(f"{JOBS}/{job_id}/printed", headers=admin["headers"]).status_code == 204
        assert _listed(client, admin) == []

    def test_a_label_job_naming_a_copy_the_member_may_not_see_is_neither_listed_nor_closed_by_them(
        self, client, admin, member, make_book, db
    ):
        shared = make_book(admin["headers"])["id"]
        private = make_book(admin["headers"], is_private=True)["id"]
        job_id = printing.enqueue(db, PrintRole.SPINE_LABEL, AT, book_ids=[shared, private]).id
        db.commit()
        marked = client.post(f"{JOBS}/{job_id}/printed", headers=member["headers"])
        listed = (_listed(client, member), [job["items"] for job in _listed(client, admin)])
        assert (marked.status_code, listed) == (404, ([], [2]))


class TestWhatIsLeftOfAJob:
    def test_a_cancelled_pickup_leaves_its_job(self, client, admin, make_book, db, library):
        first = a_pickup(db, make_book(admin["headers"])["id"])
        second = a_pickup(db, make_book(admin["headers"], title="Another")["id"])
        printing.enqueue(db, PrintRole.PICKUP_SLIP, AT, pickup_ids=[first.id, second.id])
        db.commit()
        res = client.post(f"/api/pickups/{first.id}/cancel", headers=admin["headers"])
        assert res.status_code == 200, res.text
        assert [job["items"] for job in _listed(client, admin)] == [1]

    def test_a_job_whose_every_pickup_was_cancelled_cannot_be_marked_printed(
        self, client, admin, make_book, db, library
    ):
        pickup = a_pickup(db, make_book(admin["headers"])["id"])
        job_id = printing.enqueue(db, PrintRole.PICKUP_SLIP, AT, pickup_ids=[pickup.id]).id
        db.commit()
        client.post(f"/api/pickups/{pickup.id}/cancel", headers=admin["headers"])
        marked = client.post(f"{JOBS}/{job_id}/printed", headers=admin["headers"])
        assert (_listed(client, admin), marked.status_code) == ([], 404)

    def test_an_erased_patron_leaves_no_item(self, client, admin, make_book, db, library):
        patron_id = _patron_id(client, admin)
        pickup = a_pickup(db, make_book(admin["headers"])["id"], patron_id=patron_id)
        printing.enqueue(db, PrintRole.LIBRARY_CARD, AT, patron_ids=[patron_id])
        printing.enqueue(db, PrintRole.PICKUP_SLIP, AT, pickup_ids=[pickup.id])
        db.commit()
        assert client.delete(f"/api/patrons/{patron_id}", headers=admin["headers"]).status_code == 204
        assert (_items(db), _listed(client, admin)) == (0, [])
