"""Owning two paperbacks of one title, and saying so.

The whole feature is one distinction: a **copy** is deliberate and a
**duplicate** is an accident. Two items of one instance are the first,
two rows that merely name the same book are the second, and every test here is
about keeping the app able to tell them apart.
"""

from datetime import UTC, datetime

import pytest
import respx
from sqlalchemy import func, select, text, update

import cover_store
import covers
import settings_store
from enums import SettingKey
from models import Book, Classification, Instance, Note, OnlineLink, TallyMonth
from routers.books import DESCRIPTION_SHARED, FILING_INTO_A_MARKED_COLLECTION, IN_TRASH
from tallies import Measure
from tests.helpers import DNB, JPEG_BYTES, licensed, silence_catalogues, sru_response
from tests.routers.test_books_accession import both_labels, labels_queued
from tests.routers.test_books_authors import DNB_RECORD_WITH_GND, GERMAN_ISBN, count_selects
from tests.routers.test_books_collections import make_collection


def add_copy(client, headers, book_id, **fields):
    return client.post(f"/api/books/{book_id}/copies", json=fields, headers=headers)


def copies(client, headers, book_id):
    return client.get(f"/api/books/{book_id}/copies", headers=headers)


def _items_of(db, book_id):
    """The ids of every item of the Book's instance, trashed ones included."""
    db.expire_all()
    instance_id = db.get(Book, book_id).instance_id
    return sorted(db.scalars(select(Book.id).where(Book.instance_id == instance_id)))


class TestAddingACopy:
    def test_the_copy_is_an_item_of_the_same_instance(self, client, admin, make_book, db):
        """One description, not two equal ones: the copy names the book's instance."""
        book = make_book(admin["headers"], title="Dune")

        copy = add_copy(client, admin["headers"], book["id"]).json()

        held = dict(
            db.execute(select(Book.id, Book.instance_id).where(Book.id.in_([book["id"], copy["id"]]))).all()
        )
        assert held[copy["id"]] == held[book["id"]]

    def test_an_edit_of_the_title_on_the_copy_is_an_edit_of_the_book(self, client, admin, make_book):
        book = make_book(admin["headers"], title="Dune")
        copy = add_copy(client, admin["headers"], book["id"]).json()

        client.patch(f"/api/books/{copy['id']}", json={"title": "Dune Messiah"}, headers=admin["headers"])

        assert (
            client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()["title"] == "Dune Messiah"
        )

    def test_a_second_copy_is_a_second_book(self, client, admin, make_book):
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")

        res = add_copy(client, admin["headers"], book["id"])

        assert res.status_code == 201, res.text
        assert res.json()["id"] != book["id"]

    def test_the_copy_carries_the_same_work(self, client, admin, make_book):
        book = make_book(admin["headers"], title="Dune", author="Frank Herbert", isbn="9780441013593")

        copy = add_copy(client, admin["headers"], book["id"]).json()

        assert copy["title"] == "Dune"
        assert copy["author"] == "Frank Herbert"
        assert copy["isbn"] == "9780441013593"

    def test_the_copy_carries_where_its_record_came_from(self, client, admin, make_book):
        """The same record about a second object, so the same provenance."""
        book = make_book(admin["headers"], title="Dune", record_origin="dnb")
        client.patch(f"/api/books/{book['id']}", json={"publisher": "Ace"}, headers=admin["headers"])

        copy = add_copy(client, admin["headers"], book["id"]).json()

        assert (copy["record_origin"], copy["record_modified_here"]) == ("dnb", True)

    def test_the_copy_carries_its_own_shelf(self, client, admin, make_book):
        """The point of a row per copy: one can be in the loft and one downstairs."""
        book = make_book(admin["headers"], title="Dune", location="Living room")

        copy = add_copy(client, admin["headers"], book["id"], location="Loft").json()

        assert copy["location"] == "Loft"
        assert (
            client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()["location"]
            == "Living room"
        )

    def test_the_copy_starts_unread(self, client, admin, make_book):
        """Reading is a fact about a person and an object, and this object is new."""
        book = make_book(admin["headers"], title="Dune")
        client.put(f"/api/books/{book['id']}/status", json={"status": "read"}, headers=admin["headers"])

        copy = add_copy(client, admin["headers"], book["id"]).json()

        assert copy["my_status"] == "unread"

    def test_the_copy_inherits_the_tags(self, client, admin, make_book, db):
        book = make_book(admin["headers"], title="Dune")
        tag = client.post("/api/books/tags", json={"name": "Signed"}, headers=admin["headers"]).json()
        client.post(f"/api/books/{book['id']}/tags/{tag['id']}", headers=admin["headers"])

        copy = add_copy(client, admin["headers"], book["id"]).json()

        assert [t["name"] for t in copy["tags"]] == ["Signed"]

    def test_both_rows_report_two_copies(self, client, admin, make_book):
        book = make_book(admin["headers"], title="Dune")
        copy = add_copy(client, admin["headers"], book["id"]).json()

        assert copy["copy_count"] == 2
        again = client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()
        assert again["copy_count"] == 2

    def test_a_book_with_one_copy_counts_one(self, client, admin, make_book):
        book = make_book(admin["headers"], title="Dune")
        assert book["copy_count"] == 1

    def test_a_third_copy_is_an_item_of_the_same_instance(self, client, admin, make_book, db):
        book = make_book(admin["headers"], title="Dune")
        second = add_copy(client, admin["headers"], book["id"]).json()
        third = add_copy(client, admin["headers"], second["id"]).json()

        instances = {db.get(Book, row_id).instance_id for row_id in (book["id"], second["id"], third["id"])}
        assert len(instances) == 1
        assert third["copy_count"] == 3

    def test_a_copy_of_an_invisible_book_is_404(self, client, admin, member, make_book):
        """404 rather than 403, like every other book route: a 403 confirms the id."""
        private = make_book(admin["headers"], title="Diary", is_private=True)

        res = add_copy(client, member["headers"], private["id"])

        assert res.status_code == 404


class TestAddingSeveralCopiesAtOnce:
    """A delivery: `count` copies in one press, each given the same details."""

    def _add_several(self, client, headers, book_id, count, **fields):
        url = f"/api/books/{book_id}/copies"
        return client.post(url, params={"count": count}, json=fields, headers=headers)

    def test_each_new_copy_is_its_own_row_with_the_details_given(self, client, admin, make_book):
        book = make_book(admin["headers"], title="Dune")
        delivery = {"purchase_source": "Hugendubel", "purchase_price_minor": 1299, "purchase_currency": "EUR"}

        res = self._add_several(client, admin["headers"], book["id"], 3, **delivery)

        assert res.status_code == 201
        listed = copies(client, admin["headers"], book["id"]).json()
        added = [row for row in listed if row["id"] != book["id"]]
        assert len(added) == 3
        paid = {
            (row["purchase_source"], row["purchase_price_minor"], row["purchase_currency"]) for row in added
        }
        assert paid == {("Hugendubel", 1299, "EUR")}

    def test_the_answer_is_the_first_copy_added(self, client, admin, make_book):
        book = make_book(admin["headers"], title="Dune")

        first = self._add_several(client, admin["headers"], book["id"], 2).json()

        listed = [row["id"] for row in copies(client, admin["headers"], book["id"]).json()]
        assert (len(listed), listed[1]) == (3, first["id"])
        assert first["copy_count"] == 3

    @pytest.mark.parametrize("count", [0, 101])
    def test_a_count_outside_one_to_a_hundred_adds_nothing(self, client, admin, make_book, count):
        book = make_book(admin["headers"], title="Dune")

        res = self._add_several(client, admin["headers"], book["id"], count)

        assert res.status_code == 422
        assert len(copies(client, admin["headers"], book["id"]).json()) == 1

    def test_each_new_copy_has_its_own_accession_number(self, client, admin, make_book):
        book = make_book(admin["headers"], title="Dune")

        self._add_several(client, admin["headers"], book["id"], 3)

        listed = copies(client, admin["headers"], book["id"]).json()
        numbers = {row["accession"] for row in listed if row["id"] != book["id"]}
        assert len(numbers) == 3
        assert None not in numbers

    def test_the_labels_of_a_delivery_queue_as_one_job_per_label(self, client, db, admin, make_book):
        book = make_book(admin["headers"], title="Dune")
        settings_store.set_value(db, SettingKey.PRINT_LABELS_AT_ACCESSION, "true")

        self._add_several(client, admin["headers"], book["id"], 3)

        listed = copies(client, admin["headers"], book["id"]).json()
        assert labels_queued(db) == both_labels(*[row["id"] for row in listed if row["id"] != book["id"]])

    def test_every_copy_is_counted_as_added(self, client, db, admin, make_book):
        book = make_book(admin["headers"], title="Dune")
        before = self._added(db)

        self._add_several(client, admin["headers"], book["id"], 3)

        assert self._added(db) == before + 3

    def test_a_member_refused_the_collection_gets_none_of_the_copies(self, client, admin, member, make_book):
        book = make_book(admin["headers"], title="Dune")
        shelf = make_collection(client, admin["headers"], "Class sets")["id"]
        reserved = {"access": "reserved"}
        marked = client.put(f"/api/collections/{shelf}/access", json=reserved, headers=admin["headers"])
        assert marked.status_code == 200, marked.text

        res = self._add_several(client, member["headers"], book["id"], 3, collection_id=shelf)

        assert (res.status_code, res.json()["detail"]) == (403, FILING_INTO_A_MARKED_COLLECTION)
        assert len(copies(client, admin["headers"], book["id"]).json()) == 1

    @staticmethod
    def _added(db) -> int:
        """Copies counted as added, over every month and dimension."""
        return db.scalar(select(func.sum(TallyMonth.value)).where(TallyMonth.measure == Measure.ADDED)) or 0


class TestAPrivateCopyEditsTheSharedDescriptionOnlyForItsAdder:
    """The owner's rule (2026-11-23): an edit of the shared description from a
    private item goes through only when every item of the instance is private
    and was added by that member; otherwise 409 and nothing written
    (`docs/data-model.md`, *Instances and items*)."""

    def _pair(self, client, member, make_book):
        book = make_book(member["headers"], title="Dune")
        copy = add_copy(client, member["headers"], book["id"]).json()
        return book["id"], copy["id"]

    def _set(self, db, book_id, **values):
        db.execute(update(Book).where(Book.id == book_id).values(**values))
        db.commit()

    def _retitle(self, client, member, book_id):
        return client.patch(
            f"/api/books/{book_id}", json={"title": "Dune Messiah"}, headers=member["headers"]
        )

    def _title(self, db, book_id):
        db.expire_all()
        return db.scalar(select(Book.title).select_from(Book).join(Book.instance).where(Book.id == book_id))

    def test_an_edit_from_a_public_item_reaches_its_private_sibling(self, client, member, make_book, db):
        book, copy = self._pair(client, member, make_book)
        self._set(db, copy, is_private=True)

        res = self._retitle(client, member, book)

        assert res.status_code == 200, res.text
        assert self._title(db, copy) == "Dune Messiah"

    def test_a_sole_private_item_edits_its_description(self, client, member, make_book, db):
        book = make_book(member["headers"], title="Dune", is_private=True)

        res = self._retitle(client, member, book["id"])

        assert res.status_code == 200, res.text
        assert self._title(db, book["id"]) == "Dune Messiah"

    def test_private_items_of_one_adder_share_the_edit(self, client, member, make_book, db):
        book, copy = self._pair(client, member, make_book)
        self._set(db, book, is_private=True)
        self._set(db, copy, is_private=True)

        res = self._retitle(client, member, copy)

        assert res.status_code == 200, res.text
        assert self._title(db, book) == "Dune Messiah"

    def test_a_private_item_with_a_public_sibling_is_refused(self, client, member, make_book, db):
        book, copy = self._pair(client, member, make_book)
        self._set(db, copy, is_private=True)

        res = self._retitle(client, member, copy)

        assert res.status_code == 409, res.text
        assert self._title(db, book) == "Dune"

    def test_the_refusal_names_its_code_for_the_client_to_word(self, client, member, make_book, db):
        _, copy = self._pair(client, member, make_book)
        self._set(db, copy, is_private=True)

        res = self._retitle(client, member, copy)

        assert res.json()["detail"]["code"] == DESCRIPTION_SHARED

    def test_a_private_item_with_another_adders_private_sibling_is_refused(
        self, client, admin, member, make_book, db
    ):
        book, copy = self._pair(client, member, make_book)
        self._set(db, book, is_private=True, added_by_user_id=admin["user"]["id"])
        self._set(db, copy, is_private=True)

        res = self._retitle(client, member, copy)

        assert res.status_code == 409, res.text
        assert self._title(db, book) == "Dune"

    def test_a_private_item_with_a_private_sibling_nobody_added_is_refused(
        self, client, member, make_book, db
    ):
        """A null adder counts as its own adder, never as the editor."""
        book, copy = self._pair(client, member, make_book)
        self._set(db, book, is_private=True, added_by_user_id=None)
        self._set(db, copy, is_private=True)

        res = self._retitle(client, member, copy)

        assert res.status_code == 409, res.text
        assert self._title(db, book) == "Dune"

    def test_a_refused_item_still_edits_its_own_fields(self, client, member, make_book, db):
        _book, copy = self._pair(client, member, make_book)
        self._set(db, copy, is_private=True)

        res = client.patch(f"/api/books/{copy}", json={"location": "Attic"}, headers=member["headers"])

        assert res.status_code == 200, res.text
        assert res.json()["location"] == "Attic"

    def test_a_picked_edition_on_a_refused_item_writes_nothing(self, client, member, make_book, db):
        """The enrich apply door asks the same question, and its rollback takes
        the whole request, the description included."""
        book, copy = self._pair(client, member, make_book)
        self._set(db, copy, is_private=True)

        res = client.post(
            f"/api/books/{copy}/enrich/apply",
            json={"source": "dnb", "title": "Dune", "author": "Frank Herbert", "publisher": "Ace"},
            headers=member["headers"],
        )

        assert res.status_code == 409, res.text
        db.expire_all()
        assert db.get(Book, book).publisher is None

    def _fetched(self, client, member, make_book, db, ask):
        """A private copy with a public sibling, and a catalogue answering a
        different title for their ISBN."""
        book = make_book(member["headers"], title="Dune", isbn=GERMAN_ISBN)
        copy = add_copy(client, member["headers"], book["id"]).json()["id"]
        self._set(db, copy, is_private=True)
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=DNB).mock(return_value=sru_response(DNB_RECORD_WITH_GND))
            silence_catalogues(mock)
            res = ask(copy)
        return book["id"], res

    def test_a_refresh_of_a_refused_item_writes_nothing(self, client, member, make_book, db):
        book, res = self._fetched(
            client,
            member,
            make_book,
            db,
            lambda copy: client.put(f"/api/books/{copy}/refresh", headers=member["headers"]),
        )

        assert res.status_code == 409, res.text
        assert self._title(db, book) == "Dune"

    def test_an_enrich_of_a_refused_item_writes_nothing(self, client, member, make_book, db):
        book, res = self._fetched(
            client,
            member,
            make_book,
            db,
            lambda copy: client.post(f"/api/books/{copy}/enrich", headers=member["headers"]),
        )

        assert res.status_code == 409, res.text
        assert self._title(db, book) == "Dune"


class TestACopySharesItsInstancesCover:
    """A stored cover is the file named by the instance, and a copy is an item
    of the same instance, so it shows that file under its own id (Q225) and
    writes none of its own."""

    def test_a_copy_shows_the_cover_held_here_and_writes_no_file(
        self, client, admin, make_book, db, covers_dir
    ):
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")
        instance = db.get(Book, book["id"]).instance_id
        (covers_dir / f"{instance}.jpg").write_bytes(JPEG_BYTES)
        db.get(Book, book["id"]).cover_url = covers.local_url(instance, "jpg")
        db.commit()

        copy = add_copy(client, admin["headers"], book["id"]).json()

        assert copy["cover_url"] == f"/covers/{copy['id']}.jpg"
        assert cover_store.files() == [covers_dir / f"{instance}.jpg"]


class TestPrivacy:
    def test_a_copy_of_a_private_book_is_private(self, client, admin, make_book):
        """The one field the caller does not get to choose: a public copy would
        disclose the book the original is hiding."""
        private = make_book(admin["headers"], title="Diary", is_private=True)

        copy = add_copy(client, admin["headers"], private["id"]).json()

        assert copy["is_private"] is True

    def test_another_member_never_sees_the_private_copy(self, client, admin, member, make_book):
        private = make_book(admin["headers"], title="Diary", is_private=True)
        add_copy(client, admin["headers"], private["id"])

        listed = client.get("/api/books", headers=member["headers"]).json()

        assert listed["items"] == []

    def test_the_count_shows_only_what_the_caller_may_see(self, client, admin, member, make_book):
        """A member who makes their own copy private does not thereby announce
        it on everybody else's card."""
        book = make_book(admin["headers"], title="Dune")
        copy = add_copy(client, admin["headers"], book["id"]).json()
        client.patch(
            f"/api/books/{copy['id']}/privacy",
            json={"is_private": True},
            headers=admin["headers"],
        )

        seen = client.get(f"/api/books/{book['id']}", headers=member["headers"]).json()

        assert seen["copy_count"] == 1


class TestListingCopies:
    def test_a_book_with_no_copies_lists_itself(self, client, admin, make_book):
        book = make_book(admin["headers"], title="Dune")

        listed = copies(client, admin["headers"], book["id"]).json()

        assert [row["id"] for row in listed] == [book["id"]]

    def test_every_copy_is_listed_in_the_order_added(self, client, admin, make_book):
        book = make_book(admin["headers"], title="Dune")
        second = add_copy(client, admin["headers"], book["id"]).json()

        listed = copies(client, admin["headers"], book["id"]).json()

        assert [row["id"] for row in listed] == [book["id"], second["id"]]

    def test_a_trashed_copy_is_not_listed(self, client, admin, make_book):
        book = make_book(admin["headers"], title="Dune")
        second = add_copy(client, admin["headers"], book["id"]).json()
        client.delete(f"/api/books/{second['id']}", headers=admin["headers"])

        listed = copies(client, admin["headers"], book["id"]).json()

        assert [row["id"] for row in listed] == [book["id"]]


class TestTheIsbnRule:
    def test_rescanning_a_book_still_conflicts(self, client, admin, make_book):
        """The mis-scan is the common case and stays exactly as hard as it was."""
        make_book(admin["headers"], title="Dune", isbn="9780441013593")

        res = client.post(
            "/api/books/scan",
            json={"title": "Dune", "isbn": "9780441013593"},
            headers=admin["headers"],
        )

        assert res.status_code == 409

    def test_the_conflict_names_the_book_to_copy(self, client, admin, make_book):
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")

        res = client.post(
            "/api/books/scan",
            json={"title": "Dune", "isbn": "9780441013593"},
            headers=admin["headers"],
        )

        assert res.json()["detail"]["book_id"] == book["id"]

    def test_rescanning_still_conflicts_once_copies_exist(self, client, admin, make_book):
        """Copies are no exemption from the check. Two copies must not become
        three because somebody walked past the shelf again. The 409 names the
        instance's lowest id, the original, so the client offers one Book to open."""
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")
        add_copy(client, admin["headers"], book["id"])

        res = client.post(
            "/api/books/scan",
            json={"title": "Dune", "isbn": "9780441013593"},
            headers=admin["headers"],
        )

        assert res.status_code == 409
        assert res.json()["detail"]["book_id"] == book["id"]

    def test_a_copy_of_a_book_with_no_isbn_is_allowed(self, client, admin, make_book):
        """Nothing about this hangs off the ISBN. A hand-typed book has copies too."""
        book = make_book(admin["headers"], title="Grandma's recipes", isbn=None)

        res = add_copy(client, admin["headers"], book["id"])

        assert res.status_code == 201

    def test_a_trashed_copy_does_not_block_re_adding(self, client, admin, make_book, db):
        """The holder lookup prefers a live row, so a trashed copy is only purged
        out of the way when every copy is trashed. Without the ordering this
        added a stray third row beside the instance."""
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")
        second = add_copy(client, admin["headers"], book["id"]).json()
        client.delete(f"/api/books/{second['id']}", headers=admin["headers"])

        res = client.post(
            "/api/books/scan",
            json={"title": "Dune", "isbn": "9780441013593"},
            headers=admin["headers"],
        )

        assert res.status_code == 409
        assert db.get(Book, second["id"]) is not None

    def test_re_adding_when_every_copy_is_trashed(self, client, admin, make_book, db):
        """Every trashed holder is purged, so the add lands as the one Book
        holding the ISBN, alone on its instance. Leaving one trashed copy
        behind once answered 500."""
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")
        second = add_copy(client, admin["headers"], book["id"]).json()
        for row in (book, second):
            client.delete(f"/api/books/{row['id']}", headers=admin["headers"])

        res = client.post(
            "/api/books/scan",
            json={"title": "Dune", "isbn": "9780441013593"},
            headers=admin["headers"],
        )

        assert res.status_code == 201, res.text
        live = db.scalars(select(Book.id).join(Book.instance).where(Book.isbn == "9780441013593")).all()
        assert live == [res.json()["id"]]
        assert res.json()["copy_count"] == 1

    def test_re_adding_when_three_copies_are_trashed(self, client, admin, make_book, db):
        """More than one trashed holder is still every trashed holder. A purge
        of one once left two holding the ISBN beside the new row: **201**, and
        a stray fourth row."""
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")
        rows = [book]
        for _ in range(2):
            rows.append(add_copy(client, admin["headers"], book["id"]).json())
        for row in rows:
            client.delete(f"/api/books/{row['id']}", headers=admin["headers"])

        res = client.post(
            "/api/books/scan",
            json={"title": "Dune", "isbn": "9780441013593"},
            headers=admin["headers"],
        )

        assert res.status_code == 201, res.text
        remaining = db.scalars(select(Book.id).join(Book.instance).where(Book.isbn == "9780441013593")).all()
        assert remaining == [res.json()["id"]]
        assert res.json()["copy_count"] == 1

    def test_a_copy_nobody_may_purge_keeps_the_409(self, client, admin, member, make_book, db):
        """One member's trashed copy of a shared book is theirs. The whole
        instance stays where it is rather than being partly destroyed. The copy
        is public, so it is in the admin's trash view: a private one would not
        be, and would refuse nothing (owner, Q222)."""
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")
        theirs = add_copy(client, member["headers"], book["id"]).json()
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])
        client.delete(f"/api/books/{theirs['id']}", headers=member["headers"])

        res = client.post(
            "/api/books/scan",
            json={"title": "Dune", "isbn": "9780441013593"},
            headers=admin["headers"],
        )

        assert (res.status_code, res.json()["detail"]["code"]) == (409, IN_TRASH)
        assert "book_id" not in res.json()["detail"]
        assert db.get(Book, book["id"]) is not None
        assert db.get(Book, theirs["id"]) is not None

    def test_another_members_trashed_private_copy_lets_the_add_through_and_survives_it(
        self, client, admin, member, make_book, db, covers_dir
    ):
        """The private half of the rule above (owner, Q222): outside the admin's
        trash view, the copy refuses nothing, and the add destroys neither the
        member's Book nor its cover file."""
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")
        theirs = add_copy(client, member["headers"], book["id"]).json()
        client.patch(
            f"/api/books/{theirs['id']}/privacy",
            json={"is_private": True},
            headers=member["headers"],
        )
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])
        client.delete(f"/api/books/{theirs['id']}", headers=member["headers"])
        cover = covers_dir / f"{theirs['id']}.jpg"
        cover.write_bytes(b"not really a jpeg")

        res = client.post(
            "/api/books/scan",
            json={"title": "Dune", "isbn": "9780441013593"},
            headers=admin["headers"],
        )

        assert res.status_code == 201, res.text
        assert db.get(Book, theirs["id"]) is not None
        assert cover.exists()

    def test_an_isbn_only_another_members_trashed_private_copy_holds_adds_as_if_nobody_held_it(
        self, client, admin, member, make_book, db
    ):
        """Owner, Q222, at the add door: the hidden copy changes neither the
        answer nor the statements that make it. The SELECTs are compared with an
        add of an ISBN nobody holds, because `_free_the_isbn` re-reads its
        holders through the caller's trash view: a recognition read past that
        view answers `InTrash` for the hidden copy, the re-read drops it, and
        the 201 alone looks right while the extra read says a holder exists."""
        theirs = make_book(member["headers"], title="Dune", isbn="9780441013593", is_private=True)
        client.delete(f"/api/books/{theirs['id']}", headers=member["headers"])
        # A first add, so a per caller read on the first request is in neither
        # list below.
        make_book(admin["headers"], title="Eric", isbn="9780575046368")

        answers = {}

        def scan(title, isbn):
            answers[isbn] = client.post(
                "/api/books/scan", json={"title": title, "isbn": isbn}, headers=admin["headers"]
            )

        control_selects = count_selects(lambda: scan("Small Gods", "9780552152976"))
        selects = count_selects(lambda: scan("Dune", "9780441013593"))
        control, res = answers["9780552152976"], answers["9780441013593"]

        assert (res.status_code, control.status_code) == (201, 201), res.text
        assert res.json().keys() == control.json().keys()
        assert (res.json()["copy_count"], res.json()["added_by"]["id"]) == (1, admin["user"]["id"])
        assert selects == control_selects
        db.expire_all()
        hidden = db.get(Book, theirs["id"])
        assert (hidden.deleted_at is not None, hidden.is_private, hidden.added_by_user_id) == (
            True,
            True,
            member["user"]["id"],
        )
        assert hidden.instance_id != db.get(Book, res.json()["id"]).instance_id

    def test_a_refused_add_keeps_the_cover_file(self, client, admin, member, make_book, db, covers_dir):
        """The second half of the same bug: `_purge` unlinked the cover before
        the DELETE, so a 409 part way through a group left a book on the shelf
        whose `cover_url` named a file that no longer existed."""
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")
        theirs = add_copy(client, member["headers"], book["id"]).json()
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])
        client.delete(f"/api/books/{theirs['id']}", headers=member["headers"])
        cover = covers_dir / f"{book['id']}.jpg"
        cover.write_bytes(b"not really a jpeg")

        res = client.post(
            "/api/books/scan",
            json={"title": "Dune", "isbn": "9780441013593"},
            headers=admin["headers"],
        )

        assert res.status_code == 409
        assert cover.exists()

    @pytest.mark.sqlite_only(reason="empties sqlite_sequence so that SQLite reuses a deleted rowid")
    def test_a_reused_id_keeps_the_new_book_s_own_cover(
        self, client, admin, make_book, db, covers_dir, monkeypatch
    ):
        """The success path, which the refusal test above cannot reach.

        At head the counter in `sqlite_sequence` stops a purged Book's id going
        to the next Book, so this ordering is never met there. Emptying the
        counter stands in for a `books` that has lost `AUTOINCREMENT`, where
        SQLite gives an insert `max(rowid) + 1`: re-scanning the one book, purged
        out of the way, gives the new row the old row's id. The unlink has to
        happen after the commit and **before** the new book stores its own
        cover: later, and it deletes the cover it just fetched.

        Pinned rather than commented, because this is the second round in which
        the ordering of a cover unlink produced an unrecoverable file loss. A
        comment did not stop the first one.
        """
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")
        stale = covers_dir / f"{book['id']}.jpg"
        stale.write_bytes(b"the purged book's cover")
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])
        # After the trash and before the scan, because the scan's own request
        # purges the trashed row and inserts the new one.
        db.execute(text("DELETE FROM sqlite_sequence"))
        db.commit()

        def store_a_cover(book_id, isbn, supplied, budget=None):
            (covers_dir / f"{book_id}.png").write_bytes(b"the new book's own cover")
            return f"/covers/{book_id}.png"

        # Over the top of the suite-wide "no cover to be had" stub, which would
        # leave nothing for a mis-ordered unlink to destroy.
        monkeypatch.setattr(covers, "resolve_and_store", store_a_cover)

        res = client.post(
            "/api/books/scan",
            json={"title": "Dune", "isbn": "9780441013593"},
            headers=admin["headers"],
        )

        new_id = res.json()["id"]
        assert new_id == book["id"], "this test is about a reused id"
        assert not stale.exists()
        assert (covers_dir / f"{new_id}.png").exists()


class TestLoans:
    def test_each_copy_lends_separately(self, client, admin, member, make_book):
        """One open loan per book row, and a copy is a book row. This is the
        sentence the whole rows-versus-a-count decision was made for."""
        book = make_book(admin["headers"], title="Dune")
        copy = add_copy(client, admin["headers"], book["id"]).json()

        first = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        )
        second = client.post(
            "/api/loans",
            json={"book_id": copy["id"], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        )

        assert first.status_code == 201, first.text
        assert second.status_code == 201, second.text

    def test_one_copy_out_leaves_the_other_on_the_shelf(self, client, admin, member, make_book):
        book = make_book(admin["headers"], title="Dune")
        copy = add_copy(client, admin["headers"], book["id"]).json()
        client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        )

        listed = copies(client, admin["headers"], book["id"]).json()

        out = {row["id"]: row["active_loan"] is not None for row in listed}
        assert out == {book["id"]: True, copy["id"]: False}

    def test_the_same_copy_cannot_go_to_two_people(self, client, admin, member, make_book):
        book = make_book(admin["headers"], title="Dune")
        client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        )

        again = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_name": "Anna"},
            headers=admin["headers"],
        )

        assert again.status_code == 409


class TestDuplicatesLeaveCopiesAlone:
    def test_two_copies_are_not_offered_as_duplicates(self, client, admin, make_book):
        """They are the strongest possible title-and-author match, and merging
        them would destroy a book the library holds."""
        book = make_book(admin["headers"], title="Dune", author="Frank Herbert")
        add_copy(client, admin["headers"], book["id"])

        body = client.get("/api/books/duplicates", headers=admin["headers"]).json()
        assert body["groups"] == []

    def test_a_real_duplicate_beside_a_copy_is_still_found(self, client, admin, make_book):
        book = make_book(admin["headers"], title="Dune", author="Frank Herbert")
        add_copy(client, admin["headers"], book["id"])
        stray = make_book(admin["headers"], title="dune", author="frank herbert")

        body = client.get("/api/books/duplicates", headers=admin["headers"]).json()
        [group] = body["groups"]

        ids = {row["id"] for row in group["books"]}
        assert stray["id"] in ids
        assert len(ids) == 2


class TestMerging:
    def test_merging_two_copies_leaves_one_ordinary_book(self, client, admin, make_book, db):
        """A member saying they were never two objects: the survivor is the one
        item left on its instance."""
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")
        copy = add_copy(client, admin["headers"], book["id"]).json()

        res = client.post(
            "/api/books/merge",
            json={"book_ids": [book["id"], copy["id"]], "keep_id": book["id"]},
            headers=admin["headers"],
        )

        assert res.status_code == 200, res.text
        assert _items_of(db, book["id"]) == [book["id"]]
        assert res.json()["copy_count"] == 1

    def test_merging_a_stray_into_a_copy_keeps_the_copies_on_one_instance(self, client, admin, make_book, db):
        book = make_book(admin["headers"], title="Dune", author="Frank Herbert")
        copy = add_copy(client, admin["headers"], book["id"]).json()
        stray = make_book(admin["headers"], title="dune", author="frank herbert")

        client.post(
            "/api/books/merge",
            json={"book_ids": [copy["id"], stray["id"]], "keep_id": copy["id"]},
            headers=admin["headers"],
        )

        assert _items_of(db, copy["id"]) == sorted([book["id"], copy["id"]])

    def test_a_keeper_with_no_isbn_takes_the_losers_and_its_copy_follows(self, client, admin, make_book, db):
        """The ISBN is the instance's, so the loser's copy follows it onto the
        keeper's instance and the keeper's gap fills from the same audience."""
        book = make_book(admin["headers"], title="Dune", author="Frank Herbert", isbn="9780441013593")
        copy = add_copy(client, admin["headers"], book["id"]).json()
        stray = make_book(admin["headers"], title="dune", author="frank herbert")

        res = client.post(
            "/api/books/merge",
            json={"book_ids": [stray["id"], copy["id"]], "keep_id": stray["id"]},
            headers=admin["headers"],
        )

        assert res.status_code == 200, res.text
        db.expire_all()
        assert db.get(Book, stray["id"]).isbn == "9780441013593"
        assert _items_of(db, stray["id"]) == sorted([book["id"], stray["id"]])


class TestMergingAcrossInstances:
    """A merge says two rows were one object, so every copy of the losing
    instance follows the loser onto one description, chosen by the collapse
    rule (owner, Q211): public before private, then live before trashed, then
    the keeper's, then the oldest. A gap fills only from a description of the
    same audience, and a private copy whose description lost keeps its values
    as a private note. Copies all private keep Q209's split."""

    def _merge(self, client, headers, keep, lose):
        res = client.post(
            "/api/books/merge", json={"book_ids": [keep, lose], "keep_id": keep}, headers=headers
        )
        assert res.status_code == 200, res.text

    def _instance_of(self, db, book_id):
        db.expire_all()
        return db.get(Book, book_id).instance_id

    def _set(self, db, *book_ids, **values):
        db.execute(update(Book).where(Book.id.in_(book_ids)).values(**values))
        db.commit()

    def _notes_on(self, db, book_id):
        db.expire_all()
        return db.query(Note).filter(Note.book_id == book_id).all()

    def test_the_losers_copies_become_items_of_the_keepers_instance(self, client, admin, make_book, db):
        book = make_book(admin["headers"], title="Dune")
        copy = add_copy(client, admin["headers"], book["id"]).json()
        stray = make_book(admin["headers"], title="dune")
        losing = self._instance_of(db, copy["id"])

        self._merge(client, admin["headers"], stray["id"], copy["id"])

        assert self._instance_of(db, book["id"]) == self._instance_of(db, stray["id"])
        assert db.get(Instance, losing) is None

    def test_a_private_keeper_takes_a_public_losers_description(self, client, admin, make_book, db):
        keeper = make_book(admin["headers"], title="My Dune", is_private=True)
        loser = make_book(admin["headers"], title="Dune")

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        db.expire_all()
        assert db.get(Book, keeper["id"]).title == "Dune"

    def test_a_private_keepers_own_text_becomes_a_private_note_for_its_adder(
        self, client, admin, make_book, db
    ):
        keeper = make_book(admin["headers"], title="My Dune", is_private=True)
        loser = make_book(admin["headers"], title="Dune")

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        [note] = self._notes_on(db, keeper["id"])
        assert (note.user_id, note.is_private) == (admin["user"]["id"], True)
        assert "Title: My Dune" in note.content

    def test_a_private_keeper_takes_a_public_losers_isbn_and_notes_its_own(
        self, client, admin, make_book, db
    ):
        """The ISBN is the instance's description, so Q211's collapse takes it
        like the title: the public one, and the keeper's own kept privately."""
        keeper = make_book(admin["headers"], title="Dune", isbn="9780441013593", is_private=True)
        loser = make_book(admin["headers"], title="Dune", isbn="9780306406157")

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        db.expire_all()
        assert db.get(Book, keeper["id"]).isbn == "9780306406157"
        [note] = self._notes_on(db, keeper["id"])
        assert (note.user_id, note.is_private) == (admin["user"]["id"], True)
        assert "ISBN: 9780441013593" in note.content

    def test_a_private_losers_isbn_does_not_fill_a_public_keeper(self, client, admin, make_book, db):
        keeper = make_book(admin["headers"], title="Dune")
        loser = make_book(admin["headers"], title="Dune", isbn="9780441013593", is_private=True)

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        db.expire_all()
        assert db.get(Book, keeper["id"]).isbn is None

    def test_a_private_losers_isbn_becomes_a_private_note_on_the_keeper_for_its_adder(
        self, client, member, make_book, db
    ):
        """The loser's item is deleted, and the ISBN is the key a rescan
        recognises a book by, so its adder keeps it (owner, Q189 and Q210)."""
        keeper = make_book(member["headers"], title="Dune")
        loser = make_book(member["headers"], title="Dune", isbn="9780441013593", is_private=True)

        self._merge(client, member["headers"], keeper["id"], loser["id"])

        [note] = self._notes_on(db, keeper["id"])
        assert (note.user_id, note.is_private) == (member["user"]["id"], True)
        assert note.content.splitlines()[1:] == ["ISBN: 9780441013593"]

    def test_a_private_losers_differing_isbn_becomes_a_note_when_the_keeper_is_private_too(
        self, client, member, make_book, db
    ):
        """Owner, Q223: a fold of private copies keeps the loser's ISBN for its
        adder, as a fold toward a public keeper does."""
        keeper = make_book(member["headers"], title="Dune", isbn="9780306406157", is_private=True)
        loser = make_book(member["headers"], title="Dune", isbn="9780441013593", is_private=True)

        self._merge(client, member["headers"], keeper["id"], loser["id"])

        db.expire_all()
        assert db.get(Book, keeper["id"]).isbn == "9780306406157"
        [note] = self._notes_on(db, keeper["id"])
        assert (note.user_id, note.is_private) == (member["user"]["id"], True)
        assert note.content.splitlines()[1:] == ["ISBN: 9780441013593"]

    def test_a_private_losers_isbn_filling_a_private_keepers_gap_leaves_no_note(
        self, client, member, make_book, db
    ):
        keeper = make_book(member["headers"], title="Dune", is_private=True)
        loser = make_book(member["headers"], title="Dune", isbn="9780441013593", is_private=True)

        self._merge(client, member["headers"], keeper["id"], loser["id"])

        db.expire_all()
        assert db.get(Book, keeper["id"]).isbn == "9780441013593"
        assert self._notes_on(db, keeper["id"]) == []

    def test_a_private_losers_isbn_the_keeper_carries_leaves_no_note(self, client, member, make_book, db):
        keeper = make_book(member["headers"], title="Dune", isbn="9780441013593")
        loser = make_book(member["headers"], title="Dune", is_private=True)
        # The door refuses a second holder, so the loser's ISBN is written past it.
        db.execute(
            update(Instance)
            .where(Instance.id == self._instance_of(db, loser["id"]))
            .values(isbn="9780441013593")
        )
        db.commit()

        self._merge(client, member["headers"], keeper["id"], loser["id"])

        assert self._notes_on(db, keeper["id"]) == []

    def test_two_private_copies_of_one_loser_leave_one_isbn_note(self, client, member, make_book, db):
        """Every item of one instance carries its one ISBN, so the note is one
        per instance, not one per item that leaves."""
        keeper = make_book(member["headers"], title="Dune")
        loser = make_book(member["headers"], title="Dune", isbn="9780441013593", is_private=True)
        copy = add_copy(client, member["headers"], loser["id"]).json()

        res = client.post(
            "/api/books/merge",
            json={"book_ids": [keeper["id"], loser["id"], copy["id"]], "keep_id": keeper["id"]},
            headers=member["headers"],
        )
        assert res.status_code == 200, res.text

        [note] = self._notes_on(db, keeper["id"])
        assert note.content.splitlines()[1:] == ["ISBN: 9780441013593"]

    def test_a_staying_private_copys_isbn_leaves_no_note_on_the_keeper(
        self, client, admin, member, make_book, db
    ):
        """The copy that stays keeps the ISBN in its own note, on its own item."""
        keeper = make_book(admin["headers"], title="Dune", isbn="9780441013593")
        loser = make_book(admin["headers"], title="Dune", isbn="9780306406157")
        copy = add_copy(client, admin["headers"], loser["id"]).json()
        self._set(db, copy["id"], is_private=True, added_by_user_id=member["user"]["id"])

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        assert self._notes_on(db, keeper["id"]) == []
        [note] = self._notes_on(db, copy["id"])
        assert "ISBN: 9780306406157" in note.content

    def test_a_public_losers_isbn_leaves_no_note_on_the_keeper(self, client, admin, make_book, db):
        keeper = make_book(admin["headers"], title="Dune", isbn="9780441013593")
        loser = make_book(admin["headers"], title="Dune", isbn="9780306406157")

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        assert self._notes_on(db, keeper["id"]) == []

    def test_a_public_copy_of_the_loser_follows_onto_the_public_description(
        self, client, admin, make_book, db
    ):
        book = make_book(admin["headers"], title="Dune")
        copy = add_copy(client, admin["headers"], book["id"]).json()
        stray = make_book(admin["headers"], title="My Dune", is_private=True)

        self._merge(client, admin["headers"], stray["id"], book["id"])

        assert self._instance_of(db, copy["id"]) == self._instance_of(db, stray["id"])
        assert db.get(Book, copy["id"]).title == "Dune"

    def test_a_public_keeper_keeps_its_description_over_an_older_public_loser(
        self, client, admin, make_book, db
    ):
        """The keeper's ranks before the oldest: the member chose it."""
        loser = make_book(admin["headers"], title="Dune")
        keeper = make_book(admin["headers"], title="Dune: Deluxe")

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        db.expire_all()
        assert db.get(Book, keeper["id"]).title == "Dune: Deluxe"

    def test_a_private_losers_text_does_not_fill_a_public_keeper(self, client, admin, make_book, db):
        keeper = make_book(admin["headers"], title="Dune")
        loser = make_book(admin["headers"], title="Dune", publisher="Secret Press", is_private=True)

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        assert db.get(Book, keeper["id"]).publisher is None

    def test_a_public_losers_text_fills_a_public_keepers_gap(self, client, admin, make_book, db):
        keeper = make_book(admin["headers"], title="Dune")
        loser = make_book(admin["headers"], title="Dune", publisher="Ace")

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        db.expire_all()
        assert db.get(Book, keeper["id"]).publisher == "Ace"

    def test_a_private_losers_text_fills_a_private_keeper_of_its_adder(self, client, admin, make_book, db):
        keeper = make_book(admin["headers"], title="Dune", is_private=True)
        loser = make_book(admin["headers"], title="Dune", publisher="Ace", is_private=True)

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        db.expire_all()
        assert db.get(Book, keeper["id"]).publisher == "Ace"

    def test_a_private_losers_text_does_not_fill_a_private_keeper_with_a_public_copy(
        self, client, admin, make_book, db
    ):
        """The keeper is private, but its description is also its public copy's."""
        keeper = make_book(admin["headers"], title="Dune")
        public_copy = add_copy(client, admin["headers"], keeper["id"]).json()
        self._set(db, keeper["id"], is_private=True)
        loser = make_book(admin["headers"], title="Dune", publisher="Secret Press", is_private=True)

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        db.expire_all()
        assert db.get(Book, public_copy["id"]).publisher is None

    def test_a_private_copy_of_the_loser_keeps_its_lost_text_as_its_adders_note(
        self, client, admin, member, make_book, db
    ):
        keeper = make_book(admin["headers"], title="Dune", publisher="Chilton")
        loser = make_book(admin["headers"], title="Dune", publisher="Ace")
        copy = add_copy(client, admin["headers"], loser["id"]).json()
        self._set(db, copy["id"], is_private=True, added_by_user_id=member["user"]["id"])

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        [note] = self._notes_on(db, copy["id"])
        assert (note.user_id, note.is_private) == (member["user"]["id"], True)
        assert "Publisher: Ace" in note.content
        assert db.get(Book, copy["id"]).publisher == "Chilton"

    def test_a_note_holds_only_the_values_that_differ(self, client, admin, member, make_book, db):
        keeper = make_book(admin["headers"], title="Dune", publisher="Chilton")
        loser = make_book(admin["headers"], title="Dune", publisher="Ace")
        copy = add_copy(client, admin["headers"], loser["id"]).json()
        self._set(db, copy["id"], is_private=True, added_by_user_id=member["user"]["id"])

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        [note] = self._notes_on(db, copy["id"])
        assert "Title:" not in note.content

    def test_a_private_copy_with_no_adder_leaves_its_note_to_the_lowest_id_admin(
        self, client, admin, member, make_book, db
    ):
        """Owner, Q210: the lowest id admin holds it, as at the upgrade."""
        keeper = make_book(admin["headers"], title="Dune", publisher="Chilton")
        loser = make_book(admin["headers"], title="Dune", publisher="Ace")
        copy = add_copy(client, admin["headers"], loser["id"]).json()
        self._set(db, copy["id"], is_private=True, added_by_user_id=None)

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        [note] = self._notes_on(db, copy["id"])
        assert note.user_id == admin["user"]["id"]

    def test_a_copy_that_follows_onto_the_same_text_gets_no_note(self, client, admin, member, make_book, db):
        keeper = make_book(admin["headers"], title="Dune")
        loser = make_book(admin["headers"], title="Dune")
        copy = add_copy(client, admin["headers"], loser["id"]).json()
        self._set(db, copy["id"], is_private=True, added_by_user_id=member["user"]["id"])

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        assert self._notes_on(db, copy["id"]) == []

    def test_another_adders_private_copy_keeps_its_instance_when_every_copy_is_private(
        self, client, admin, member, make_book, db
    ):
        """Q209's split: two private copies of two members never shared an audience."""
        keeper = make_book(admin["headers"], title="Dune", is_private=True)
        loser = make_book(admin["headers"], title="Dune")
        copy = add_copy(client, admin["headers"], loser["id"]).json()
        self._set(db, loser["id"], is_private=True)
        self._set(db, copy["id"], is_private=True, added_by_user_id=member["user"]["id"])
        losing = self._instance_of(db, copy["id"])

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        assert self._instance_of(db, copy["id"]) == losing

    def test_the_keepers_adders_private_copy_follows_when_every_copy_is_private(
        self, client, admin, make_book, db
    ):
        keeper = make_book(admin["headers"], title="Dune", is_private=True)
        loser = make_book(admin["headers"], title="Dune", is_private=True)
        copy = add_copy(client, admin["headers"], loser["id"]).json()

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        assert self._instance_of(db, copy["id"]) == self._instance_of(db, keeper["id"])


class TestMergingTheRowsThatDescribeTheEdition:
    """The headings, identifiers and links are the instance's, so a merge
    carries them by the collapse rule (owner, Q189 and Q211): onto the kept
    instance only from an instance of the winner's audience, and a row of a
    narrower one is kept as a private note for its holder, never published."""

    def _merge(self, client, headers, keep, lose):
        res = client.post(
            "/api/books/merge", json={"book_ids": [keep, lose], "keep_id": keep}, headers=headers
        )
        assert res.status_code == 200, res.text

    def _instance_of(self, db, book_id):
        db.expire_all()
        return db.get(Book, book_id).instance_id

    def _notes_on(self, db, book_id):
        db.expire_all()
        return db.query(Note).filter(Note.book_id == book_id).all()

    def _headings_of(self, db, book_id):
        db.expire_all()
        return sorted(row.number for row in db.get(Book, book_id).classifications)

    @staticmethod
    def _ddc(*numbers):
        return [{"scheme": "ddc", "number": number} for number in numbers]

    def test_a_public_losers_headings_join_a_public_keepers(self, client, admin, make_book, db):
        keeper = make_book(admin["headers"], title="Dune", classifications=self._ddc("813"))
        loser = make_book(admin["headers"], title="Dune", classifications=self._ddc("004"))

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        assert self._headings_of(db, keeper["id"]) == ["004", "813"]

    def test_a_private_losers_heading_does_not_reach_a_public_keeper(self, client, admin, make_book, db):
        keeper = make_book(admin["headers"], title="Dune")
        loser = make_book(admin["headers"], title="Dune", is_private=True, classifications=self._ddc("004"))

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        assert self._headings_of(db, keeper["id"]) == []

    def test_a_private_losers_heading_becomes_a_private_note_on_the_keeper_for_its_adder(
        self, client, member, make_book, db
    ):
        keeper = make_book(member["headers"], title="Dune")
        loser = make_book(member["headers"], title="Dune", is_private=True, classifications=self._ddc("004"))

        self._merge(client, member["headers"], keeper["id"], loser["id"])

        [note] = self._notes_on(db, keeper["id"])
        assert (note.user_id, note.is_private) == (member["user"]["id"], True)
        assert note.content.splitlines()[1:] == ["Heading: ddc 004"]

    def test_a_private_losers_identifier_is_noted_rather_than_carried(self, client, member, make_book, db):
        keeper = make_book(member["headers"], title="Dune")
        loser = make_book(
            member["headers"],
            title="Dune",
            is_private=True,
            identifiers=[{"scheme": "asin", "value": "B00J4YQKHY"}],
        )

        self._merge(client, member["headers"], keeper["id"], loser["id"])

        db.expire_all()
        assert db.get(Book, keeper["id"]).identifiers == []
        [note] = self._notes_on(db, keeper["id"])
        assert note.content.splitlines()[1:] == ["Identifier: asin B00J4YQKHY"]

    def test_a_private_losers_link_does_not_reach_a_public_keeper(self, client, admin, make_book, db):
        keeper = make_book(admin["headers"], title="Dune")
        loser = make_book(admin["headers"], title="Dune", is_private=True)
        db.add(OnlineLink(instance_id=self._instance_of(db, loser["id"]), url="https://example.org/secret"))
        db.commit()

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        db.expire_all()
        assert db.get(Book, keeper["id"]).online_links == []

    def test_a_private_keepers_headings_give_way_to_the_public_losers(self, client, admin, make_book, db):
        """The kept instance takes the public description, and its own private
        rows would otherwise be published on it."""
        keeper = make_book(admin["headers"], title="Dune", is_private=True, classifications=self._ddc("813"))
        loser = make_book(admin["headers"], title="Dune", classifications=self._ddc("004"))

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        assert self._headings_of(db, keeper["id"]) == ["004"]

    def test_a_private_keepers_lost_heading_becomes_its_adders_note(self, client, member, make_book, db):
        keeper = make_book(member["headers"], title="Dune", is_private=True, classifications=self._ddc("813"))
        loser = make_book(member["headers"], title="Dune", classifications=self._ddc("004"))

        self._merge(client, member["headers"], keeper["id"], loser["id"])

        [note] = self._notes_on(db, keeper["id"])
        assert (note.user_id, note.is_private) == (member["user"]["id"], True)
        assert note.content.splitlines()[1:] == ["Heading: ddc 813"]

    def test_a_heading_both_instances_hold_is_kept_once(self, client, admin, make_book, db):
        """`uq_classifications_instance_scheme_number` refuses a second row."""
        keeper = make_book(admin["headers"], title="Dune", classifications=self._ddc("813"))
        loser = make_book(admin["headers"], title="Dune", classifications=self._ddc("813"))

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        assert self._headings_of(db, keeper["id"]) == ["813"]

    def test_merging_two_copies_of_one_instance_leaves_its_headings_as_they_were(
        self, client, admin, make_book, db
    ):
        keeper = make_book(admin["headers"], title="Dune", classifications=self._ddc("813"))
        copy = add_copy(client, admin["headers"], keeper["id"]).json()

        self._merge(client, admin["headers"], keeper["id"], copy["id"])

        assert self._headings_of(db, keeper["id"]) == ["813"]

    def test_the_losing_instances_headings_go_when_its_last_item_does(self, client, admin, make_book, db):
        """Copied rather than repointed, so the sweep's cascade takes the originals."""
        keeper = make_book(admin["headers"], title="Dune")
        loser = make_book(admin["headers"], title="Dune", classifications=self._ddc("004"))
        losing = self._instance_of(db, loser["id"])

        self._merge(client, admin["headers"], keeper["id"], loser["id"])

        assert db.query(Classification).filter(Classification.instance_id == losing).all() == []


class TestPurging:
    def test_purging_a_copy_frees_the_survivor(self, client, admin, make_book, db):
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")
        copy = add_copy(client, admin["headers"], book["id"]).json()
        client.delete(f"/api/books/{copy['id']}", headers=admin["headers"])
        client.delete(f"/api/books/{copy['id']}/permanent", headers=admin["headers"])

        assert _items_of(db, book["id"]) == [book["id"]]

    def test_trashing_a_copy_keeps_it_on_the_instance(self, client, admin, make_book, db):
        """A trashed copy can be restored, and it comes back as a copy: the
        restore is a button that has nothing to do with copies."""
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")
        copy = add_copy(client, admin["headers"], book["id"]).json()

        client.delete(f"/api/books/{copy['id']}", headers=admin["headers"])

        assert _items_of(db, book["id"]) == sorted([book["id"], copy["id"]])
        restored = client.post(f"/api/books/{copy['id']}/restore", headers=admin["headers"])
        assert restored.status_code == 200, restored.text
        assert restored.json()["copy_count"] == 2

    def test_purging_one_of_three_keeps_the_other_two_on_the_instance(self, client, admin, make_book, db):
        book = make_book(admin["headers"], title="Dune")
        second = add_copy(client, admin["headers"], book["id"]).json()
        third = add_copy(client, admin["headers"], book["id"]).json()
        client.delete(f"/api/books/{third['id']}", headers=admin["headers"])
        client.delete(f"/api/books/{third['id']}/permanent", headers=admin["headers"])

        assert _items_of(db, book["id"]) == sorted([book["id"], second["id"]])


#: A print ISBN a vendor's ebook record lists in its `020`, and so holds as its own.
PRINT_ISBN = "9780441013593"


class TestAVendorsEbookSharesNoInstance:
    """A record set's Book never shares an instance with the library's own copy
    (owner, Q330): a vendor update rewrites its description."""

    def test_a_copy_of_it_is_refused_and_nothing_is_added(self, client, admin, make_book, db):
        book = make_book(admin["headers"], title="Dune")
        licensed(db, book["id"])

        res = add_copy(client, admin["headers"], book["id"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "record_set_book")
        assert _items_of(db, book["id"]) == [book["id"]]

    def test_scanning_a_print_isbn_it_lists_adds_the_paperback_as_its_own_book(
        self, client, admin, make_book, db
    ):
        vendors = make_book(admin["headers"], title="Dune", isbn=PRINT_ISBN)
        licensed(db, vendors["id"])

        res = client.post(
            "/api/books/scan", json={"title": "Dune", "isbn": PRINT_ISBN}, headers=admin["headers"]
        )

        assert res.status_code == 201, res.text
        assert _items_of(db, res.json()["id"]) == [res.json()["id"]]
        assert _items_of(db, vendors["id"]) == [vendors["id"]]

    def test_a_withdrawn_one_holding_the_isbn_is_kept_for_its_reload(self, client, admin, make_book, db):
        """The add purges the caller's trashed holders of an ISBN; a set Book in
        the trash is the vendor's withdrawn record, which a reload restores by key."""
        vendors = make_book(admin["headers"], title="Dune", isbn=PRINT_ISBN)
        licensed(db, vendors["id"])
        db.get(Book, vendors["id"]).deleted_at = datetime.now(UTC).replace(tzinfo=None)
        db.commit()

        res = client.post(
            "/api/books/scan", json={"title": "Dune", "isbn": PRINT_ISBN}, headers=admin["headers"]
        )

        assert res.status_code == 201, res.text
        db.expire_all()
        assert db.get(Book, vendors["id"]) is not None
