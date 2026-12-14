"""The print queue's doors: role layouts and holders for an admin, route (a) for a member."""

import io
from datetime import UTC, datetime, timedelta

import pytest
from pypdf import PdfReader
from sqlalchemy import func, select, update

import printing
import settings_store
from enums import PrintRole, SettingKey
from models import Book, Loan, PatronMessage, Pickup, Printer, PrintJobItem, Station, User
from tests.helpers import a_pickup

AT = datetime(2026, 12, 1, 9, 0)
STOCK = "Avery L7651"
ROLES = "/api/print/roles"
SPINE_TIMING = f"{ROLES}/{PrintRole.SPINE_LABEL.value}/timing"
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

    def test_a_slip_format_on_a_label_role_is_refused(self, client, admin):
        body = {"slip_format": "a4_four_strips"}
        res = client.put(f"{ROLES}/spine_label", json=body, headers=admin["headers"])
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

    def test_a_slip_of_a_copy_the_member_may_not_see_is_not_listed_to_them(
        self, client, admin, member, make_book, db, library
    ):
        _hidden_slip(db, admin, make_book)
        assert _listed(client, member) == []

    def test_a_slip_of_a_copy_the_member_may_not_see_is_404_on_their_mark(
        self, client, admin, member, make_book, db, library
    ):
        job_id = _hidden_slip(db, admin, make_book)
        marked = client.post(f"{JOBS}/{job_id}/printed", headers=member["headers"])
        assert (marked.status_code, [job["id"] for job in _listed(client, admin)]) == (404, [job_id])

    def test_the_owner_of_a_private_copy_is_shown_its_slip(self, client, admin, make_book, db, library):
        job_id = _hidden_slip(db, admin, make_book)
        assert [job["id"] for job in _listed(client, admin)] == [job_id]


def _hidden_slip(db, admin, make_book) -> int:
    """A slip job for a pickup on the admin's private copy, which a member's Shelf does not hold."""
    pickup = a_pickup(db, make_book(admin["headers"], is_private=True)["id"])
    job_id = printing.enqueue(db, PrintRole.PICKUP_SLIP, AT, pickup_ids=[pickup.id]).id
    db.commit()
    return job_id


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


def _send(client, account, body: dict):
    return client.post(JOBS, json=body, headers=account["headers"])


class TestSendingToTheLabelPrinter:
    """*Send to the label printer* (Q128): one job of the selection, waiting in the queue."""

    def test_a_member_sends_the_spine_labels_of_copies_they_see(self, client, admin, member, make_book):
        book_id = make_book(admin["headers"])["id"]
        res = _send(client, member, {"role": "spine_label", "book_ids": [book_id]})
        assert res.status_code == 201, res.text
        assert [(job["role"], job["items"]) for job in _listed(client, member)] == [("spine_label", 1)]

    def test_a_job_sent_while_its_only_holder_is_offline_says_it_is_stranded_as_the_queue_does(
        self, client, admin, make_book, db
    ):
        _laid_out(client, admin, PrintRole.SPINE_LABEL)
        printer_id = _printer(db, admin["user"]["id"])
        assert _hold(client, admin, PrintRole.SPINE_LABEL, printer_id).status_code == 200
        station = db.get_one(Station, db.get_one(Printer, printer_id).station_id)
        station.last_seen_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=1)
        db.commit()
        res = _send(client, admin, {"role": "spine_label", "book_ids": [make_book(admin["headers"])["id"]]})
        assert (res.status_code, res.json()["stranded"], _listed(client, admin)[0]["stranded"]) == (
            201,
            True,
            True,
        )

    def test_a_copy_the_sender_may_not_see_is_left_out_of_the_job(self, client, admin, member, make_book, db):
        shared = make_book(admin["headers"])["id"]
        private = make_book(admin["headers"], is_private=True)["id"]
        res = client.post(
            JOBS, json={"role": "item_label", "book_ids": [shared, private]}, headers=member["headers"]
        )
        assert (res.status_code, res.json()["items"], _items(db)) == (201, 1, 1)

    def test_a_selection_of_nothing_the_sender_sees_is_404_and_queues_nothing(
        self, client, admin, member, make_book, db
    ):
        """A copy the member sees queues; a selection of a private copy alone adds nothing."""
        shared = make_book(admin["headers"])["id"]
        private = make_book(admin["headers"], is_private=True)["id"]
        seen = _send(client, member, {"role": "spine_label", "book_ids": [shared]})
        assert (seen.status_code, _items(db)) == (201, 1)

        res = _send(client, member, {"role": "spine_label", "book_ids": [private]})
        assert (res.status_code, _items(db)) == (404, 1)

    def test_a_copy_the_library_does_not_hold_is_left_out_of_the_job(self, client, admin, make_book, db):
        """No label door prints a wanted copy (`LabelRefusal.NOT_OWNED`)."""
        owned = make_book(admin["headers"])["id"]
        wanted = make_book(admin["headers"], ownership="not_owned")["id"]
        res = _send(client, admin, {"role": "spine_label", "book_ids": [owned, wanted]})
        assert (res.status_code, res.json()["items"], _items(db)) == (201, 1, 1)

    def test_a_selection_of_wanted_copies_alone_is_404_and_queues_nothing(self, client, admin, make_book, db):
        """An owned copy queues; a selection of a wanted copy alone adds nothing."""
        owned = make_book(admin["headers"])["id"]
        wanted = make_book(admin["headers"], ownership="not_owned")["id"]
        sent = _send(client, admin, {"role": "spine_label", "book_ids": [owned]})
        assert (sent.status_code, _items(db)) == (201, 1)

        res = _send(client, admin, {"role": "spine_label", "book_ids": [wanted]})
        assert (res.status_code, _items(db)) == (404, 1)

    def test_a_copy_with_no_accession_number_gets_a_spine_label_and_no_item_label(
        self, client, admin, make_book, db
    ):
        """Printing never mints (`LabelRefusal.NO_ACCESSION`); a spine carries the call number."""
        book_id = make_book(admin["headers"])["id"]
        db.get(Book, book_id).accession = None
        db.commit()
        spine = _send(client, admin, {"role": "spine_label", "book_ids": [book_id]})
        item = _send(client, admin, {"role": "item_label", "book_ids": [book_id]})
        assert (spine.status_code, item.status_code, _items(db)) == (201, 404, 1)

    def test_a_member_may_not_send_a_card(self, client, admin, member, db):
        patron_id = _patron_id(client, admin)
        res = _send(client, member, {"role": "library_card", "patron_ids": [patron_id]})
        assert (res.status_code, _items(db)) == (403, 0)

    def test_an_admin_sends_a_card(self, client, admin):
        patron_id = _patron_id(client, admin)
        res = _send(client, admin, {"role": "library_card", "patron_ids": [patron_id]})
        assert res.status_code == 201, res.text
        assert [job["role"] for job in _listed(client, admin)] == ["library_card"]

    @pytest.mark.parametrize(
        "body",
        [
            {"role": "pickup_slip", "book_ids": [1]},
            {"role": "spine_label", "patron_ids": [1]},
            {"role": "library_card", "book_ids": [1]},
            {"role": "item_label"},
        ],
        ids=["a slip", "a label of patrons", "a card of copies", "nothing"],
    )
    def test_a_body_naming_the_wrong_kind_of_id_is_422(self, client, admin, body):
        assert client.post(JOBS, json=body, headers=admin["headers"]).status_code == 422


def _slip_role(res) -> dict:
    assert res.status_code == 200, res.text
    return next(role for role in res.json() if role["role"] == PrintRole.PICKUP_SLIP.value)


class TestTheSlipLayout:
    @pytest.mark.parametrize(
        ("slip_format", "default"), [("a4_four_strips", "tail"), ("a4_four", "card")], ids=["strip", "a6"]
    )
    def test_a_format_with_no_layout_named_takes_its_default(self, client, admin, slip_format, default):
        res = client.put(f"{ROLES}/pickup_slip", json={"slip_format": slip_format}, headers=admin["headers"])
        assert _slip_role(res)["slip_layout"] == default

    def test_card_on_a_strip_is_refused(self, client, admin):
        body = {"slip_format": "a4_eight", "slip_layout": "card"}
        res = client.put(f"{ROLES}/pickup_slip", json=body, headers=admin["headers"])
        assert _refusal(res) == "layout_not_offered"


SLIPS = "/api/print/slips/pdf"


def _pdf_text(res) -> str:
    assert (res.status_code, res.headers["content-type"]) == (200, "application/pdf"), res.text
    return "".join(page.extract_text() for page in PdfReader(io.BytesIO(res.content)).pages)


class TestTheSlipPdf:
    def test_a_slip_carries_the_surname_the_cards_tail_and_its_code_and_no_contact(
        self, client, admin, member, make_book, db, library
    ):
        patron = {
            "card_number": "CARD99887766",
            "surname": "Lee",
            "given_names": "Pat",
            "email": "pat@example.org",
        }
        patron_id = client.post("/api/patrons", json=patron, headers=admin["headers"]).json()["id"]
        pickup = a_pickup(db, make_book(admin["headers"])["id"], patron_id=patron_id)
        job_id = printing.enqueue(db, PrintRole.PICKUP_SLIP, AT, pickup_ids=[pickup.id]).id
        db.commit()
        text = _pdf_text(client.post(SLIPS, json={"job_ids": [job_id]}, headers=member["headers"]))
        assert ("LEE" in text, "7766" in text, pickup.code in text) == (True, True, True)
        assert ("pat@example.org" in text, "CARD9988" in text) == (False, False)

    def test_a_label_job_prints_no_slip(self, client, admin, make_book, db, library):
        book_id = make_book(admin["headers"])["id"]
        job_id = printing.enqueue(db, PrintRole.SPINE_LABEL, AT, book_ids=[book_id]).id
        db.commit()
        assert client.post(SLIPS, json={"job_ids": [job_id]}, headers=admin["headers"]).status_code == 404

    def test_a_slip_of_a_copy_the_member_may_not_see_is_404_on_its_pdf(
        self, client, admin, member, make_book, db, library
    ):
        job_id = _hidden_slip(db, admin, make_book)
        assert client.post(SLIPS, json={"job_ids": [job_id]}, headers=member["headers"]).status_code == 404

    def test_a_typed_name_prints_its_surname_and_one_initial(self, client, admin, make_book, db, library):
        pickup = a_pickup(db, make_book(admin["headers"])["id"])
        pickup.loaned_to_name = "Anna Maria Josefine Konstanze Lee"
        job_id = printing.enqueue(db, PrintRole.PICKUP_SLIP, AT, pickup_ids=[pickup.id]).id
        db.commit()
        text = _pdf_text(client.post(SLIPS, json={"job_ids": [job_id]}, headers=admin["headers"]))
        assert ("LEE, A." in text, "ANNA" in text, "MARIA" in text) == (True, False, False)

    def test_a_username_that_is_an_email_address_prints_no_address(
        self, client, admin, member, make_book, db, library
    ):
        pickup = a_pickup(db, make_book(admin["headers"])["id"], user_id=member["user"]["id"])
        renamed = update(User).where(User.id == member["user"]["id"]).values(username="anna.lee@example.org")
        db.execute(renamed)
        job_id = printing.enqueue(db, PrintRole.PICKUP_SLIP, AT, pickup_ids=[pickup.id]).id
        db.commit()
        text = _pdf_text(client.post(SLIPS, json={"job_ids": [job_id]}, headers=admin["headers"]))
        assert ("ANNA.LEE" in text, "@" in text, "EXAMPLE" in text.upper()) == (True, False, False)

    def test_a_pickup_with_no_code_is_left_out_and_the_rest_print(
        self, client, admin, make_book, db, library
    ):
        """Only a hand edited restore archive leaves a live pickup with no code."""
        coded, uncoded = (a_pickup(db, make_book(admin["headers"])["id"]) for _ in range(2))
        db.execute(update(Pickup).where(Pickup.id == uncoded.id).values(code=None))
        job_id = printing.enqueue(db, PrintRole.PICKUP_SLIP, AT, pickup_ids=[coded.id, uncoded.id]).id
        db.commit()
        res = client.post(SLIPS, json={"job_ids": [job_id]}, headers=admin["headers"])
        assert coded.code in _pdf_text(res)

    def test_a_typed_borrower_is_filed_under_the_surname_the_slip_prints(
        self, client, admin, make_book, db, library
    ):
        patron = {"card_number": "C2", "surname": "Meyer", "given_names": "Max"}
        patron_id = client.post("/api/patrons", json=patron, headers=admin["headers"]).json()["id"]
        typed = a_pickup(db, make_book(admin["headers"])["id"])
        typed.loaned_to_name = "Zoe Adler"
        meyer = a_pickup(db, make_book(admin["headers"])["id"], patron_id=patron_id)
        job_id = printing.enqueue(db, PrintRole.PICKUP_SLIP, AT, pickup_ids=[meyer.id, typed.id]).id
        db.commit()
        text = _pdf_text(client.post(SLIPS, json={"job_ids": [job_id]}, headers=admin["headers"]))
        assert text.index("ADLER") < text.index("MEYER")

    def test_a_household_has_no_slip_door(self, client, admin, make_book, db):
        pickup = a_pickup(db, make_book(admin["headers"])["id"])
        job_id = printing.enqueue(db, PrintRole.PICKUP_SLIP, AT, pickup_ids=[pickup.id]).id
        db.commit()
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        body = {"job_ids": [job_id]}
        assert client.post(SLIPS, json=body, headers=admin["headers"]).status_code == 404
        assert client.post(SLIPS_PRINTED, json=body, headers=admin["headers"]).status_code == 404
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        assert client.post(SLIPS, json=body, headers=admin["headers"]).status_code == 200


SLIPS_PRINTED = "/api/print/slips/printed"


class TestMarkingSlipsPrinted:
    def test_the_slips_printed_leave_the_list_and_a_label_job_among_them_stays(
        self, client, admin, make_book, db, library
    ):
        pickup = a_pickup(db, make_book(admin["headers"])["id"])
        slip_id = printing.enqueue(db, PrintRole.PICKUP_SLIP, AT, pickup_ids=[pickup.id]).id
        label_id = printing.enqueue(db, PrintRole.SPINE_LABEL, AT, book_ids=[pickup.book_id]).id
        db.commit()
        body = {"job_ids": [slip_id, label_id]}
        assert client.post(SLIPS_PRINTED, json=body, headers=admin["headers"]).status_code == 204
        assert [job["id"] for job in _listed(client, admin)] == [label_id]

    def test_a_slip_the_pdf_left_out_stays_unprinted(self, client, admin, member, make_book, db, library):
        """A title in a script the slip font lacks is listed but never drawn."""
        undrawn = a_pickup(db, make_book(admin["headers"], title="אב")["id"])
        drawn = a_pickup(db, make_book(admin["headers"])["id"])
        undrawn_id = printing.enqueue(db, PrintRole.PICKUP_SLIP, AT, pickup_ids=[undrawn.id]).id
        drawn_id = printing.enqueue(db, PrintRole.PICKUP_SLIP, AT, pickup_ids=[drawn.id]).id
        db.commit()
        body = {"job_ids": [undrawn_id, drawn_id]}
        assert client.post(SLIPS, json=body, headers=member["headers"]).status_code == 200
        assert client.post(SLIPS_PRINTED, json=body, headers=member["headers"]).status_code == 204
        assert [job["id"] for job in _listed(client, member)] == [undrawn_id]

    def test_a_job_the_pdf_drew_only_part_of_stays_unprinted(
        self, client, admin, member, make_book, db, library
    ):
        """One slip drawn of a job's two is not the job printed: the other would be lost."""
        undrawn = a_pickup(db, make_book(admin["headers"], title="אב")["id"])
        drawn = a_pickup(db, make_book(admin["headers"])["id"])
        job_id = printing.enqueue(db, PrintRole.PICKUP_SLIP, AT, pickup_ids=[undrawn.id, drawn.id]).id
        db.commit()
        body = {"job_ids": [job_id]}
        assert client.post(SLIPS, json=body, headers=member["headers"]).status_code == 200
        assert client.post(SLIPS_PRINTED, json=body, headers=member["headers"]).status_code == 204
        assert [job["id"] for job in _listed(client, member)] == [job_id]

    def test_marking_no_slip_job_the_caller_may_print_is_404(self, client, admin, make_book, db, library):
        book_id = make_book(admin["headers"])["id"]
        label_id = printing.enqueue(db, PrintRole.SPINE_LABEL, AT, book_ids=[book_id]).id
        db.commit()
        res = client.post(SLIPS_PRINTED, json={"job_ids": [label_id]}, headers=admin["headers"])
        assert res.status_code == 404


class TestTiming:
    def test_a_role_timed_in_batches_reads_back_so(self, client, admin):
        timing = {"batched": True, "sheets": 2, "wait_open_minutes": 30, "wait_closed_hours": 8}
        res = client.put(SPINE_TIMING, json=timing, headers=admin["headers"])
        assert res.status_code == 200, res.text
        spine = next(role for role in res.json() if role["role"] == PrintRole.SPINE_LABEL.value)
        assert spine["timing"] == timing

    def test_a_batch_of_no_sheets_is_refused(self, client, admin):
        timing = {"batched": True, "sheets": 0}
        res = client.put(SPINE_TIMING, json=timing, headers=admin["headers"])
        assert res.status_code == 422

    def test_a_member_may_not_time_a_role(self, client, member):
        res = client.put(SPINE_TIMING, json={}, headers=member["headers"])
        assert res.status_code == 403

    def test_a_label_stock_places_several_to_a_sheet_and_a_slip_one(self, client, admin):
        _laid_out(client, admin, PrintRole.SPINE_LABEL)
        _laid_out(client, admin, PrintRole.PICKUP_SLIP, slip_format="a4_four_strips")
        listed = client.get(ROLES, headers=admin["headers"]).json()
        roles = {role["role"]: role["per_sheet"] for role in listed}
        assert (roles[PrintRole.SPINE_LABEL.value] > 1, roles[PrintRole.PICKUP_SLIP.value]) == (True, 1)

    def test_a_job_of_a_role_timed_in_batches_waits(self, client, admin, make_book, db):
        client.put(SPINE_TIMING, json={"batched": True}, headers=admin["headers"])
        printing.enqueue(db, PrintRole.SPINE_LABEL, AT, book_ids=[make_book(admin["headers"])["id"]])
        db.commit()
        assert [job["state"] for job in _listed(client, admin)] == ["waiting"]


class TestStranded:
    def _stranded(self, client, admin, make_book, db, seen_ago: timedelta | None) -> bool:
        """Whether the queue calls a label job stranded, its holder seen `seen_ago` ago, or no holder."""
        _laid_out(client, admin, PrintRole.SPINE_LABEL)
        if seen_ago is not None:
            printer_id = _printer(db, admin["user"]["id"])
            assert _hold(client, admin, PrintRole.SPINE_LABEL, printer_id).status_code == 200
            station = db.get_one(Station, db.get_one(Printer, printer_id).station_id)
            station.last_seen_at = datetime.now(UTC).replace(tzinfo=None) - seen_ago
        printing.enqueue(db, PrintRole.SPINE_LABEL, AT, book_ids=[make_book(admin["headers"])["id"]])
        db.commit()
        return _listed(client, admin)[0]["stranded"]

    def test_a_job_is_not_stranded_while_a_holder_was_seen_just_now(self, client, admin, make_book, db):
        assert not self._stranded(client, admin, make_book, db, timedelta(seconds=0))

    def test_a_job_is_stranded_when_every_holder_was_seen_an_hour_ago(self, client, admin, make_book, db):
        assert self._stranded(client, admin, make_book, db, timedelta(hours=1))

    def test_a_job_of_a_role_nobody_holds_is_not_stranded(self, client, admin, make_book, db):
        """The library prints that role by hand by choice, so the queue raises no alarm for it."""
        assert not self._stranded(client, admin, make_book, db, None)


NOTICES = "/api/print/notices/pdf"


def _overdue_notice(db, client, admin, make_book, *, days_late: int = 3) -> int:
    """A notice job for a patron holding a copy `days_late` days overdue, written directly."""
    patron_id = _patron_id(client, admin)
    due = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=days_late)
    book_id = make_book(admin["headers"], title="Dune")["id"]
    lender = admin["user"]["id"]
    db.add(Loan(book_id=book_id, loaned_to_patron_id=patron_id, loaned_by_user_id=lender, due_at=due))
    job_id = printing.enqueue(db, PrintRole.OVERDUE_NOTICE, AT, patron_ids=[patron_id]).id
    db.commit()
    return job_id


@pytest.mark.usefixtures("library")
class TestTheNoticePdf:
    """Ticket 876: the printed overdue notice, by hand and by an admin alone."""

    def test_a_notice_names_the_patron_and_what_is_overdue(self, client, admin, make_book, db):
        job_id = _overdue_notice(db, client, admin, make_book)
        text = _pdf_text(client.post(NOTICES, json={"job_ids": [job_id]}, headers=admin["headers"]))
        assert ("Pat Lee" in text, "Dune" in text) == (True, True)

    def test_a_member_may_not_print_a_notice(self, client, admin, member, make_book, db):
        job_id = _overdue_notice(db, client, admin, make_book)
        assert client.post(NOTICES, json={"job_ids": [job_id]}, headers=member["headers"]).status_code == 403

    def test_a_notice_whose_loans_are_no_longer_overdue_is_409(self, client, admin, make_book, db):
        job_id = _overdue_notice(db, client, admin, make_book, days_late=-3)
        assert client.post(NOTICES, json={"job_ids": [job_id]}, headers=admin["headers"]).status_code == 409

    def test_a_notice_already_marked_printed_is_404(self, client, admin, make_book, db):
        job_id = _overdue_notice(db, client, admin, make_book)
        assert client.post(f"{JOBS}/{job_id}/printed", headers=admin["headers"]).status_code == 204
        assert client.post(NOTICES, json={"job_ids": [job_id]}, headers=admin["headers"]).status_code == 404

    def test_marking_a_notice_printed_logs_no_letter_for_a_patron_it_drew_none_for(
        self, client, admin, make_book, db
    ):
        """Meyer's loan is not overdue, so the PDF draws Lee's letter alone."""
        lee = _patron_id(client, admin)
        patron = {"card_number": "C2", "surname": "Meyer", "given_names": "Max"}
        meyer = client.post("/api/patrons", json=patron, headers=admin["headers"]).json()["id"]
        today = datetime.now(UTC).replace(tzinfo=None)
        lender = admin["user"]["id"]
        for patron_id, due in ((lee, today - timedelta(days=3)), (meyer, today + timedelta(days=3))):
            book_id = make_book(admin["headers"])["id"]
            db.add(Loan(book_id=book_id, loaned_to_patron_id=patron_id, loaned_by_user_id=lender, due_at=due))
        job_id = printing.enqueue(db, PrintRole.OVERDUE_NOTICE, AT, patron_ids=[lee, meyer]).id
        db.commit()
        assert client.post(f"{JOBS}/{job_id}/printed", headers=admin["headers"]).status_code == 204
        assert list(db.scalars(select(PatronMessage.patron_id))) == [lee]

    def test_the_letters_of_several_jobs_come_in_queue_order(self, client, admin, make_book, db):
        later = _overdue_notice(db, client, admin, make_book)
        patron = {"card_number": "C2", "surname": "Meyer", "given_names": "Max"}
        meyer = client.post("/api/patrons", json=patron, headers=admin["headers"]).json()["id"]
        due = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=3)
        book_id = make_book(admin["headers"], title="Emma")["id"]
        lender = admin["user"]["id"]
        db.add(Loan(book_id=book_id, loaned_to_patron_id=meyer, loaned_by_user_id=lender, due_at=due))
        queued = AT - timedelta(days=1)
        earlier = printing.enqueue(db, PrintRole.OVERDUE_NOTICE, queued, patron_ids=[meyer]).id
        db.commit()
        text = _pdf_text(client.post(NOTICES, json={"job_ids": [later, earlier]}, headers=admin["headers"]))
        assert text.index("Max Meyer") < text.index("Pat Lee")

    def test_a_household_has_no_notice_door(self, client, admin, make_book, db):
        job_id = _overdue_notice(db, client, admin, make_book)
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        assert client.post(NOTICES, json={"job_ids": [job_id]}, headers=admin["headers"]).status_code == 404

    def test_a_slip_job_prints_no_notice(self, client, admin, make_book, db):
        pickup = a_pickup(db, make_book(admin["headers"])["id"])
        job_id = printing.enqueue(db, PrintRole.PICKUP_SLIP, AT, pickup_ids=[pickup.id]).id
        db.commit()
        assert client.post(NOTICES, json={"job_ids": [job_id]}, headers=admin["headers"]).status_code == 404

    def test_the_roles_offer_no_layout_for_the_notice(self, client, admin):
        roles = client.get(ROLES, headers=admin["headers"]).json()
        assert PrintRole.OVERDUE_NOTICE.value not in {role["role"] for role in roles}

    def test_a_notice_is_not_sent_from_the_label_dialog(self, client, admin):
        body = {"role": PrintRole.OVERDUE_NOTICE.value, "patron_ids": [_patron_id(client, admin)]}
        assert _send(client, admin, body).status_code == 422
