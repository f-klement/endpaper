"""The accession number through the API: numbering on adding, assigning one in
bulk, finding a copy by it, and what a copy, an edit, the trash and a restore do
to it.

The rules of the code itself are `tests/test_accession.py` and the shared
conformance cases; a merge is `tests/test_folding.py`.
"""

import pytest
from sqlalchemy import select, text

import accession
import settings_store
from enums import PrintRole, SettingKey
from models import Book, PrintJob, PrintJobItem


def assign(client, headers, book_ids):
    return client.post(
        "/api/books/bulk", json={"book_ids": book_ids, "action": "assign_accession"}, headers=headers
    )


def by_accession(client, headers, code):
    return client.get(f"/api/books/accession/{code}", headers=headers)


def unnumbered(db, book_id):
    """Take a row back to before numbering on adding, as every older copy is."""
    db.get(Book, book_id).accession = None
    db.commit()


@pytest.fixture(params=[True, False], ids=["library", "household"])
def mode(request, db):
    """Both modes, since a household numbers on adding too (owner, Q46)."""
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true" if request.param else "false")


class TestNumberedOnAdding:
    def test_a_book_added_by_hand_is_numbered(self, client, admin, make_book, mode):
        book = make_book(admin["headers"])

        assert book["accession"] == accession.mint(book["id"])

    def test_a_book_added_from_a_scan_is_numbered(self, client, admin, mode):
        book = client.post(
            "/api/books/scan", json={"title": "Stoner", "isbn": "9780099561545"}, headers=admin["headers"]
        ).json()

        assert book["accession"] == accession.mint(book["id"])

    def test_a_second_copy_gets_a_number_of_its_own(self, client, admin, make_book, mode):
        """Another object carries another label."""
        book = make_book(admin["headers"])

        copy = client.post(f"/api/books/{book['id']}/copies", json={}, headers=admin["headers"]).json()

        assert copy["accession"] == accession.mint(copy["id"]) != book["accession"]

    def test_a_wanted_book_is_not_numbered(self, client, admin, make_book, mode):
        """A label names an object the library holds."""
        assert make_book(admin["headers"], ownership="not_owned")["accession"] is None

    def test_setting_a_wanted_book_to_owned_numbers_it(self, client, admin, make_book):
        wanted = make_book(admin["headers"], ownership="not_owned")

        res = client.patch(
            f"/api/books/{wanted['id']}/ownership", json={"ownership": "owned"}, headers=admin["headers"]
        )

        assert res.json()["accession"] == accession.mint(wanted["id"])

    def test_confirming_ownership_in_bulk_numbers_the_selection(self, client, admin, make_book):
        wanted = make_book(admin["headers"], ownership="not_owned")

        client.post(
            "/api/books/bulk",
            json={"book_ids": [wanted["id"]], "action": "set_ownership", "value": "owned"},
            headers=admin["headers"],
        )

        detail = client.get(f"/api/books/{wanted['id']}", headers=admin["headers"]).json()
        assert detail["accession"] == accession.mint(wanted["id"])

    def test_withdrawing_a_copy_keeps_its_number(self, client, admin, make_book):
        book = make_book(admin["headers"])

        res = client.patch(
            f"/api/books/{book['id']}/ownership", json={"ownership": "withdrawn"}, headers=admin["headers"]
        )

        assert res.json()["accession"] == book["accession"]

    def test_an_edit_keeps_the_number(self, client, admin, make_book):
        book = make_book(admin["headers"])

        res = client.patch(f"/api/books/{book['id']}", json={"title": "Renamed"}, headers=admin["headers"])

        assert (res.status_code, res.json()["accession"]) == (200, book["accession"])

    def test_a_book_added_past_the_last_serial_is_added_unnumbered(self, client, admin, make_book, db):
        """Every add door numbers, so without the ceiling in `Book.take_accession`
        `accession.mint` raises and every add past it answers 500."""
        make_book(admin["headers"])
        _issue_next(db, accession.MAX_SERIAL + 1)

        book = make_book(admin["headers"])

        assert (book["id"], book["accession"]) == (accession.MAX_SERIAL + 1, None)
        counted = assign(client, admin["headers"], [book["id"]]).json()
        assert counted == {"updated": 0, "unchanged": 1, "skipped": 0}


def _issue_next(db, book_id: int) -> None:
    """Move the books id counter so the next row added takes `book_id`."""
    if db.get_bind().dialect.name == "sqlite":
        db.execute(text("UPDATE sqlite_sequence SET seq = :seq WHERE name = 'books'"), {"seq": book_id - 1})
    else:
        db.execute(text("SELECT setval(pg_get_serial_sequence('books', 'id'), :seq)"), {"seq": book_id - 1})
    db.commit()


class TestAssigning:
    def test_an_older_owned_copy_is_numbered_from_its_own_row(self, client, admin, make_book, db):
        book = make_book(admin["headers"])
        unnumbered(db, book["id"])

        res = assign(client, admin["headers"], [book["id"]])

        assert res.json() == {"updated": 1, "unchanged": 0, "skipped": 0}
        detail = client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()
        assert detail["accession"] == accession.mint(book["id"])

    def test_a_copy_numbered_on_adding_is_counted_unchanged(self, client, admin, make_book, db):
        """A peeled label is reprinted with the same number, never renumbered."""
        older = make_book(admin["headers"])
        unnumbered(db, older["id"])
        numbered = make_book(admin["headers"])

        res = assign(client, admin["headers"], [older["id"], numbered["id"]])

        assert res.json() == {"updated": 1, "unchanged": 1, "skipped": 0}
        detail = client.get(f"/api/books/{numbered['id']}", headers=admin["headers"]).json()
        assert detail["accession"] == numbered["accession"]

    def test_a_copy_whose_number_another_row_carries_is_left_unnumbered_and_the_rest_numbered(
        self, client, admin, make_book, db
    ):
        """As the upgrade `e830f2c6b9a3` skips it. Each number has its own
        savepoint, so the unique index refuses that copy alone."""
        clashing = make_book(admin["headers"])
        unnumbered(db, clashing["id"])
        other = make_book(admin["headers"])
        unnumbered(db, other["id"])
        holder = make_book(admin["headers"])
        db.get(Book, holder["id"]).accession = accession.mint(clashing["id"])
        db.commit()

        res = assign(client, admin["headers"], [clashing["id"], other["id"]])

        assert res.json() == {"updated": 1, "unchanged": 1, "skipped": 0}
        db.expire_all()
        assert (db.get(Book, clashing["id"]).accession, db.get(Book, other["id"]).accession) == (
            None,
            accession.mint(other["id"]),
        )

    def test_a_book_the_library_does_not_own_gets_none(self, client, admin, make_book):
        """A label names an object the library holds; a wanted book is not one."""
        wanted = make_book(admin["headers"], ownership="not_owned")

        res = assign(client, admin["headers"], [wanted["id"]])

        assert res.json() == {"updated": 0, "unchanged": 1, "skipped": 0}
        assert client.get(f"/api/books/{wanted['id']}", headers=admin["headers"]).json()["accession"] is None

    def test_another_members_private_book_is_skipped(self, client, admin, member, make_book, db):
        private = make_book(admin["headers"], is_private=True)
        unnumbered(db, private["id"])

        res = assign(client, member["headers"], [private["id"]])

        assert res.json() == {"updated": 0, "unchanged": 0, "skipped": 1}
        assert client.get(f"/api/books/{private['id']}", headers=admin["headers"]).json()["accession"] is None


class TestFindingACopyByItsLabel:
    def test_a_numbered_copy_is_found(self, client, admin, make_book):
        book = make_book(admin["headers"])

        res = by_accession(client, admin["headers"], accession.mint(book["id"]))

        assert (res.status_code, res.json()["id"]) == (200, book["id"])

    def test_a_valid_code_nobody_carries_is_404(self, client, admin, make_book):
        book = make_book(admin["headers"])

        assert by_accession(client, admin["headers"], accession.mint(book["id"] + 1)).status_code == 404

    def test_another_members_private_copy_is_404_not_403(self, client, admin, member, make_book):
        """A 403 would confirm the label exists."""
        private = make_book(admin["headers"], is_private=True)
        code = accession.mint(private["id"])

        assert by_accession(client, admin["headers"], code).status_code == 200
        assert by_accession(client, member["headers"], code).status_code == 404

    def test_a_malformed_code_is_400(self, client, admin):
        """A mistyped check digit says nothing about any Book."""
        assert by_accession(client, admin["headers"], "200047117").status_code == 400

    def test_requires_authentication(self, client):
        assert by_accession(client, {}, accession.mint(1)).status_code == 401


class TestTrash:
    def test_a_trashed_copy_is_not_found_and_keeps_its_number(self, client, admin, make_book):
        """The unique index covers trashed rows, so a restore can never be refused for it."""
        book = make_book(admin["headers"])
        code = accession.mint(book["id"])
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])

        assert by_accession(client, admin["headers"], code).status_code == 404

        restored = client.post(f"/api/books/{book['id']}/restore", headers=admin["headers"]).json()
        assert restored["accession"] == code


def labels_queued(db) -> list[tuple[str, list[int]]]:
    """Each queued job's role and the copies it names, oldest job first."""
    jobs: dict[int, tuple[str, list[int]]] = {}
    rows = db.execute(
        select(PrintJob.id, PrintJob.role, PrintJobItem.book_id)
        .join(PrintJobItem, PrintJobItem.job_id == PrintJob.id)
        .order_by(PrintJob.id, PrintJobItem.book_id)
    )
    for job_id, role, book_id in rows:
        jobs.setdefault(job_id, (role, []))[1].append(book_id)
    return list(jobs.values())


def both_labels(*book_ids: int) -> list[tuple[str, list[int]]]:
    return [(PrintRole.SPINE_LABEL.value, list(book_ids)), (PrintRole.ITEM_LABEL.value, list(book_ids))]


@pytest.fixture
def labels_at_accession(db):
    settings_store.set_value(db, SettingKey.PRINT_LABELS_AT_ACCESSION, "true")


class TestLabelsQueuedAtAccession:
    """Owner, Q128: a copy given its number queues a spine and an item label while the switch is on."""

    def test_with_the_switch_off_a_copy_numbered_queues_nothing(self, client, db, admin, make_book):
        """The switch on queues the first copy's labels; turned off, the second copy adds none."""
        settings_store.set_value(db, SettingKey.PRINT_LABELS_AT_ACCESSION, "true")
        book = make_book(admin["headers"])
        assert labels_queued(db) == both_labels(book["id"])

        settings_store.set_value(db, SettingKey.PRINT_LABELS_AT_ACCESSION, "false")
        client.post(f"/api/books/{book['id']}/copies", json={}, headers=admin["headers"])

        assert labels_queued(db) == both_labels(book["id"])

    def test_a_copy_added_queues_both_its_labels(self, db, admin, make_book, labels_at_accession):
        book = make_book(admin["headers"])

        assert labels_queued(db) == both_labels(book["id"])

    def test_a_second_copy_queues_its_own_labels(self, client, db, admin, make_book, labels_at_accession):
        book = make_book(admin["headers"])
        copy = client.post(f"/api/books/{book['id']}/copies", json={}, headers=admin["headers"]).json()

        assert labels_queued(db) == both_labels(book["id"]) + both_labels(copy["id"])

    def test_a_wanted_book_queues_nothing(self, db, admin, make_book, labels_at_accession):
        make_book(admin["headers"], ownership="not_owned")

        assert labels_queued(db) == []

    def test_a_copy_coming_to_be_owned_queues_its_labels_once(
        self, client, db, admin, make_book, labels_at_accession
    ):
        """Owned, withdrawn and owned again: the number is given once, so the labels are queued once."""
        wanted = make_book(admin["headers"], ownership="not_owned")
        for ownership in ("owned", "withdrawn", "owned"):
            res = client.patch(
                f"/api/books/{wanted['id']}/ownership",
                json={"ownership": ownership},
                headers=admin["headers"],
            )
            assert res.status_code == 200, res.text

        assert labels_queued(db) == both_labels(wanted["id"])

    def test_numbering_in_bulk_queues_one_job_per_label_for_the_copies_it_numbered(
        self, client, db, admin, make_book
    ):
        first, second, numbered = (make_book(admin["headers"], title=title)["id"] for title in "ABC")
        unnumbered(db, first)
        unnumbered(db, second)
        settings_store.set_value(db, SettingKey.PRINT_LABELS_AT_ACCESSION, "true")

        assign(client, admin["headers"], [first, second, numbered])

        assert labels_queued(db) == both_labels(first, second)

    def test_owning_in_bulk_queues_one_job_per_label_for_the_copies_it_numbered(
        self, client, db, admin, make_book, labels_at_accession
    ):
        """One sheet for the selection, not one per copy: each copy is numbered by its own edit."""
        wanted = [make_book(admin["headers"], title=title, ownership="not_owned")["id"] for title in "ABC"]

        res = client.post(
            "/api/books/bulk",
            json={"book_ids": wanted, "action": "set_ownership", "value": "owned"},
            headers=admin["headers"],
        )

        assert res.status_code == 200, res.text
        assert labels_queued(db) == both_labels(*sorted(wanted))
