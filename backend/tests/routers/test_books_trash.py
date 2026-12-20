"""Tests for the trash on backend/routers/books.py.

A delete is one tap away from every book, it is the only action here that
repeating does not undo, and a catalogue is somebody's hours of typing. So
deleting parks the row and `visible_to()` hides it.

Four things are worth pinning and none of them is "a deleted book disappears".

**The reach.** Soft deletion is only safe because every book query already
applies `visible_to()`. A trashed book must therefore be absent from the
listing, the search, the export, the statistics, the duplicate detector, the
series gaps and the loans list, without any of them having been edited. Those
are the tests that would catch someone adding a query that forgets.

**The restore.** Everything comes back, because none of it ever left. A restore
that loses the notes is re-adding the book, not undoing anything.

**The ISBN.** A trashed row still holds the unique ISBN, so deleting a book and
re-scanning it would report "already exists" for a book nobody can see. That is
a worse bug than the one this fixes.

**Privacy.** The trash is not a hole in it. Somebody else's private book is as
invisible in the trash as it is on the shelf, and their trashed book is not
purgeable by anyone else, by scanning its ISBN or from the trash, private or
public.
"""

import re

import pytest

import record_sets
import settings_store
from enums import SettingKey
from models import Book, Instance, OaiTombstone
from routers.books import IN_TRASH
from tests.corpus import REPO
from tests.routers.test_imports import csv_bytes, goodreads_row, newest_batch, upload
from tests.routers.test_record_sets import upload as load_a_set
from tests.test_record_sets import a_record, a_set_file

#: The client module that reads the add door's code, for the Settings cards and
#: the Scan page alike.
IMPORTER = REPO / "frontend/src/lib/fileLanding.ts"


@pytest.fixture
def trashed(client, admin, make_book):
    """A book the admin has deleted."""
    book = make_book(admin["headers"], title="Deleted Book", author="A Writer")
    client.delete(f"/api/books/{book['id']}", headers=admin["headers"])
    return book


class TestTheRowSurvives:
    def test_delete_still_answers_204(self, client, admin, make_book):
        """The contract is unchanged, so nothing calling this has to know."""
        book = make_book(admin["headers"])
        res = client.delete(f"/api/books/{book['id']}", headers=admin["headers"])
        assert res.status_code == 204

    def test_the_row_is_kept_and_stamped(self, client, admin, trashed, db):
        book = db.get(Book, trashed["id"])
        assert book is not None
        assert book.deleted_at is not None

    def test_deleting_twice_keeps_the_original_time(self, client, admin, trashed, db):
        """The second delete is a 404: it is already off the shelf."""
        first = db.get(Book, trashed["id"]).deleted_at
        assert client.delete(f"/api/books/{trashed['id']}", headers=admin["headers"]).status_code == 404
        db.expire_all()
        assert db.get(Book, trashed["id"]).deleted_at == first


class TestItLeavesEveryView:
    """`visible_to()` is the only thing making this true. See models.py."""

    def test_it_is_gone_from_the_listing(self, client, admin, trashed):
        assert client.get("/api/books", headers=admin["headers"]).json()["total"] == 0

    def test_it_is_gone_from_a_search(self, client, admin, trashed):
        res = client.get("/api/books", params={"q": "Deleted"}, headers=admin["headers"])
        assert res.json()["total"] == 0

    def test_it_is_gone_from_the_export(self, client, admin, trashed):
        body = client.get("/api/books/export", headers=admin["headers"]).text
        assert "Deleted Book" not in body

    def test_it_is_gone_from_the_statistics(self, client, admin, trashed):
        assert client.get("/api/stats", headers=admin["headers"]).json()["total"] == 0

    def test_it_is_gone_from_the_duplicate_detector(self, client, admin, make_book, trashed):
        """Otherwise a deleted book is offered as a duplicate of its replacement."""
        make_book(admin["headers"], title="Deleted Book", author="A Writer")
        report = client.get("/api/books/duplicates", headers=admin["headers"]).json()
        assert report["groups"] == []
        assert report["total_groups"] == 0

    def test_it_is_gone_from_the_series_gaps(self, client, admin, make_book):
        book = make_book(admin["headers"], series_name="Discworld", series_index=2)
        make_book(admin["headers"], series_name="Discworld", series_index=1)
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])

        [series] = client.get("/api/books/series", headers=admin["headers"]).json()
        assert series["book_count"] == 1

    def test_it_is_gone_from_the_loans_list(self, client, admin, member, make_book):
        book = make_book(admin["headers"])
        loan = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        ).json()
        client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])

        history = client.get("/api/loans", params={"active_only": False}, headers=admin["headers"])
        assert history.json()["total"] == 0

    def test_fetching_it_directly_is_404(self, client, admin, trashed):
        res = client.get(f"/api/books/{trashed['id']}", headers=admin["headers"])
        assert res.status_code == 404

    def test_it_cannot_be_edited_while_trashed(self, client, admin, trashed):
        res = client.patch(
            f"/api/books/{trashed['id']}",
            json={"title": "Sneaky"},
            headers=admin["headers"],
        )
        assert res.status_code == 404


class TestTheTrashListing:
    def test_it_holds_what_was_deleted(self, client, admin, trashed):
        body = client.get("/api/books/trash", headers=admin["headers"]).json()
        assert body["total"] == 1
        assert body["items"][0]["title"] == "Deleted Book"

    def test_it_is_empty_before_anything_is_deleted(self, client, admin, make_book):
        make_book(admin["headers"])
        assert client.get("/api/books/trash", headers=admin["headers"]).json()["total"] == 0

    def test_most_recently_deleted_first(self, client, admin, make_book):
        """The trash is read to find something just lost, not to browse."""
        first = make_book(admin["headers"], title="First")
        second = make_book(admin["headers"], title="Second")
        client.delete(f"/api/books/{first['id']}", headers=admin["headers"])
        client.delete(f"/api/books/{second['id']}", headers=admin["headers"])

        items = client.get("/api/books/trash", headers=admin["headers"]).json()["items"]
        assert [book["title"] for book in items] == ["Second", "First"]

    def test_requires_authentication(self, client):
        assert client.get("/api/books/trash").status_code == 401

    def test_trash_is_not_read_as_a_book_id(self, client, admin):
        """Declared before `/{book_id}`, which would otherwise claim the word."""
        assert client.get("/api/books/trash", headers=admin["headers"]).status_code == 200


class TestRestore:
    def test_it_comes_back_to_the_shelf(self, client, admin, trashed):
        res = client.post(f"/api/books/{trashed['id']}/restore", headers=admin["headers"])

        assert res.status_code == 200
        assert client.get("/api/books", headers=admin["headers"]).json()["total"] == 1

    def test_it_leaves_the_trash(self, client, admin, trashed):
        client.post(f"/api/books/{trashed['id']}/restore", headers=admin["headers"])
        assert client.get("/api/books/trash", headers=admin["headers"]).json()["total"] == 0

    def test_the_notes_come_back_with_it(self, client, admin, make_book):
        """A restore that loses these is re-adding the book, not undoing."""
        book = make_book(admin["headers"])
        client.post(
            f"/api/books/{book['id']}/notes",
            json={"content": "Borrowed from Ana"},
            headers=admin["headers"],
        )
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])
        client.post(f"/api/books/{book['id']}/restore", headers=admin["headers"])

        notes = client.get(f"/api/books/{book['id']}/notes", headers=admin["headers"]).json()
        assert [note["content"] for note in notes] == ["Borrowed from Ana"]

    def test_the_reading_status_comes_back_with_it(self, client, admin, make_book):
        book = make_book(admin["headers"])
        client.put(
            f"/api/books/{book['id']}/status",
            json={"status": "read"},
            headers=admin["headers"],
        )
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])
        restored = client.post(f"/api/books/{book['id']}/restore", headers=admin["headers"]).json()

        assert restored["my_status"] == "read"

    def test_the_tags_come_back_with_it(self, client, admin, make_book, db):
        from models import Tag

        book = make_book(admin["headers"])
        tag = db.query(Tag).first()
        client.post(f"/api/books/{book['id']}/tags/{tag.id}", headers=admin["headers"])
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])
        restored = client.post(f"/api/books/{book['id']}/restore", headers=admin["headers"]).json()

        assert [t["id"] for t in restored["tags"]] == [tag.id]

    def test_restoring_a_live_book_is_404(self, client, admin, make_book):
        book = make_book(admin["headers"])
        res = client.post(f"/api/books/{book['id']}/restore", headers=admin["headers"])
        assert res.status_code == 404

    def test_restoring_an_unknown_id_is_404(self, client, admin):
        assert client.post("/api/books/9999/restore", headers=admin["headers"]).status_code == 404


class TestPurge:
    def test_one_book_is_destroyed(self, client, admin, trashed, db):
        res = client.delete(f"/api/books/{trashed['id']}/permanent", headers=admin["headers"])

        assert res.status_code == 204
        assert db.get(Book, trashed["id"]) is None

    def test_purging_a_live_book_is_404(self, client, admin, make_book):
        """Permanent deletion is reachable only through the trash, on purpose."""
        book = make_book(admin["headers"])
        res = client.delete(f"/api/books/{book['id']}/permanent", headers=admin["headers"])
        assert res.status_code == 404

    def test_emptying_reports_what_it_destroyed(self, client, admin, make_book):
        for title in ("One", "Two"):
            book = make_book(admin["headers"], title=title)
            client.delete(f"/api/books/{book['id']}", headers=admin["headers"])

        res = client.delete("/api/books/trash", headers=admin["headers"])

        assert res.status_code == 200
        assert res.json()["purged"] == 2

    def test_emptying_leaves_the_shelf_alone(self, client, admin, make_book, trashed):
        make_book(admin["headers"], title="Still here")

        client.delete("/api/books/trash", headers=admin["headers"])

        assert client.get("/api/books", headers=admin["headers"]).json()["total"] == 1

    def test_emptying_an_empty_trash_is_not_an_error(self, client, admin):
        res = client.delete("/api/books/trash", headers=admin["headers"])
        assert res.status_code == 200
        assert res.json()["purged"] == 0

    def test_the_cover_file_goes_too(self, client, admin, make_book, covers_dir):
        """Covers are named by book id, and an id SQLite can still issue
        again (one freed before revision 0850786d1753, or on a downgraded
        database) would hand a file left behind to the next book.
        """
        from tests.helpers import JPEG_BYTES

        book = make_book(admin["headers"])
        client.post(
            f"/api/books/{book['id']}/cover",
            files={"file": ("c.jpg", JPEG_BYTES, "image/jpeg")},
            headers=admin["headers"],
        )
        assert (covers_dir / f"{book['id']}.jpg").exists()

        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])
        client.delete(f"/api/books/{book['id']}/permanent", headers=admin["headers"])

        assert not (covers_dir / f"{book['id']}.jpg").exists()

    def test_trashing_keeps_the_cover_so_a_restore_still_has_one(self, client, admin, make_book, covers_dir):
        from tests.helpers import JPEG_BYTES

        book = make_book(admin["headers"])
        client.post(
            f"/api/books/{book['id']}/cover",
            files={"file": ("c.jpg", JPEG_BYTES, "image/jpeg")},
            headers=admin["headers"],
        )
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])

        assert (covers_dir / f"{book['id']}.jpg").exists()


class TestTheIsbnIsFreedAgain:
    """Mis-scan, delete, re-scan is the most common delete in this app."""

    ISBN = "9780743273565"

    def test_re_adding_the_same_isbn_works(self, client, admin, make_book):
        book = make_book(admin["headers"], isbn=self.ISBN, title="Mis-scanned")
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])

        res = client.post(
            "/api/books",
            json={"isbn": self.ISBN, "title": "Correct"},
            headers=admin["headers"],
        )

        assert res.status_code == 201
        assert res.json()["title"] == "Correct"

    def test_the_trashed_row_is_destroyed_rather_than_restored(self, client, admin, make_book, db):
        """Restoring instead would hand back the record just rejected.

        Asserted on the title and on the trash rather than on the id. Whether
        the replacement takes the purged row's id is the id counter's business,
        not this decision's: at head it never does on SQLite, and on a database
        downgraded below revision 0850786d1753 it does, so checking that the id
        is gone would test the counter.
        """
        book = make_book(admin["headers"], isbn=self.ISBN, title="Mis-scanned")
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])

        client.post(
            "/api/books",
            json={"isbn": self.ISBN, "title": "Correct"},
            headers=admin["headers"],
        )

        db.expire_all()
        titles = [row.title for row in db.query(Book).all()]
        assert titles == ["Correct"]
        assert client.get("/api/books/trash", headers=admin["headers"]).json()["total"] == 0

    def test_a_live_book_still_conflicts(self, client, admin, make_book):
        make_book(admin["headers"], isbn=self.ISBN)
        res = client.post(
            "/api/books",
            json={"isbn": self.ISBN, "title": "Second copy"},
            headers=admin["headers"],
        )
        assert res.status_code == 409

    def test_the_scan_route_frees_it_too(self, client, admin, make_book):
        book = make_book(admin["headers"], isbn=self.ISBN)
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])

        res = client.post(
            "/api/books/scan",
            json={"isbn": self.ISBN, "title": "Rescanned"},
            headers=admin["headers"],
        )
        assert res.status_code == 201


class TestPrivacy:
    def test_another_members_trashed_book_is_invisible(self, client, admin, member, make_book):
        book = make_book(admin["headers"], title="Private", is_private=True)
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])

        assert client.get("/api/books/trash", headers=member["headers"]).json()["total"] == 0

    def test_another_members_trashed_book_cannot_be_restored(self, client, admin, member, make_book):
        book = make_book(admin["headers"], title="Private", is_private=True)
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])

        res = client.post(f"/api/books/{book['id']}/restore", headers=member["headers"])
        assert res.status_code == 404

    def test_emptying_the_trash_does_not_reach_another_members_private_book(
        self, client, admin, member, make_book, db
    ):
        book = make_book(admin["headers"], title="Private", is_private=True)
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])

        client.delete("/api/books/trash", headers=member["headers"])

        assert db.get(Book, book["id"]) is not None

    def test_scanning_an_isbn_cannot_purge_another_members_private_book(
        self, client, admin, member, make_book, db
    ):
        """Purging it would destroy data the member never offered up. It is not
        in the member's trash view, so it refuses nothing either (owner, Q222):
        the member gets their own Book beside it."""
        book = make_book(admin["headers"], isbn="9780743273565", title="Private", is_private=True)
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])

        res = client.post(
            "/api/books",
            json={"isbn": "9780743273565", "title": "Mine"},
            headers=member["headers"],
        )

        assert res.status_code == 201, res.text
        assert db.get(Book, book["id"]) is not None

    def test_your_own_trashed_book_is_purged_beside_a_hidden_book_holding_the_isbn(
        self, client, admin, member, make_book, db
    ):
        """The hidden row decides nothing (owner, Q222): the member's own
        trashed holder is purged and the add creates, as if the hidden row were
        not there. It holds the ISBN-10, as a row written before
        canonicalisation does, and is left alone."""
        mine = make_book(member["headers"], isbn="9780743273565", title="Mine")
        client.delete(f"/api/books/{mine['id']}", headers=member["headers"])
        diary = Book(
            title="A diary",
            isbn="0743273567",
            is_private=True,
            added_by_user_id=admin["user"]["id"],
        )
        db.add(diary)
        db.commit()
        diary_id = diary.id

        res = client.post(
            "/api/books",
            json={"isbn": "9780743273565", "title": "Mine again"},
            headers=member["headers"],
        )

        assert res.status_code == 201, res.text
        assert db.query(Book).filter(Book.id == mine["id"]).count() == 0
        assert db.query(Book).filter(Book.id == diary_id).count() == 1

    def test_a_public_trashed_book_is_shared_like_any_other(self, client, admin, member, make_book):
        """Public books are a shared shelf, in the trash as on it."""
        book = make_book(admin["headers"], title="Shared")
        client.delete(f"/api/books/{book['id']}", headers=member["headers"])

        assert client.get("/api/books/trash", headers=member["headers"]).json()["total"] == 1
        assert client.post(f"/api/books/{book['id']}/restore", headers=member["headers"]).status_code == 200


class TestOnlyTheMemberWhoAddedABookPurgesIt:
    """The owner's rulings of 2026-10-22 and 2026-10-24: a trashed Book is
    destroyed only by the member who added it, or, through the two purge
    routes, by an admin when nobody is recorded as adding it. The admin is the
    caller wherever the Book is somebody else's, because the exception
    `book_for_owner` makes for an admin is the one a copy of it would bring
    here, and a member caller cannot see it. Where nobody added the Book, a
    member caller is pinned on every path too, because there the member is the
    one refused."""

    ISBN = "9780743273565"

    @pytest.fixture
    def members_trashed(self, client, member, make_book):
        """A public Book the member added and trashed."""
        book = make_book(member["headers"], isbn=self.ISBN, title="Theirs")
        client.delete(f"/api/books/{book['id']}", headers=member["headers"])
        return book

    @pytest.fixture
    def adderless(self, members_trashed, db):
        """A trashed public Book with no adder, as a row written outside the
        application leaves it."""
        db.get(Book, members_trashed["id"]).added_by_user_id = None
        db.commit()
        return members_trashed

    def test_an_admin_purging_a_book_a_member_added_is_refused_and_keeps_it(
        self, client, admin, members_trashed, db
    ):
        res = client.delete(f"/api/books/{members_trashed['id']}/permanent", headers=admin["headers"])

        assert res.status_code == 409
        assert db.get(Book, members_trashed["id"]) is not None

    def test_an_admin_emptying_the_trash_skips_a_book_a_member_added_and_counts_only_its_own(
        self, client, admin, members_trashed, trashed, db
    ):
        res = client.delete("/api/books/trash", headers=admin["headers"])

        assert res.json()["purged"] == 1
        assert db.get(Book, trashed["id"]) is None
        assert db.get(Book, members_trashed["id"]) is not None

    def test_an_admin_adding_the_isbn_of_a_book_a_member_added_is_refused_and_keeps_it(
        self, client, admin, members_trashed, db
    ):
        res = client.post(
            "/api/books/scan", json={"isbn": self.ISBN, "title": "Mine"}, headers=admin["headers"]
        )

        assert (res.status_code, res.json()["detail"]["code"]) == (409, IN_TRASH)
        assert db.get(Book, members_trashed["id"]) is not None

    def test_an_admin_purges_a_book_with_no_adder(self, client, admin, adderless, db):
        res = client.delete(f"/api/books/{adderless['id']}/permanent", headers=admin["headers"])

        assert res.status_code == 204
        assert db.get(Book, adderless["id"]) is None

    def test_a_member_purging_a_book_with_no_adder_is_refused(self, client, member, adderless, db):
        res = client.delete(f"/api/books/{adderless['id']}/permanent", headers=member["headers"])

        assert res.status_code == 409
        assert db.get(Book, adderless["id"]) is not None

    def test_an_admin_emptying_the_trash_purges_a_book_with_no_adder(self, client, admin, adderless, db):
        res = client.delete("/api/books/trash", headers=admin["headers"])

        assert res.json()["purged"] == 1
        assert db.get(Book, adderless["id"]) is None

    def test_a_member_emptying_the_trash_keeps_a_book_with_no_adder(self, client, member, adderless, db):
        res = client.delete("/api/books/trash", headers=member["headers"])

        assert res.json()["purged"] == 0
        assert db.get(Book, adderless["id"]) is not None

    def test_an_admin_adding_the_isbn_of_a_book_with_no_adder_is_refused_and_keeps_it(
        self, client, admin, adderless, db
    ):
        """The admin's exception is for deleting such a Book on purpose. The
        add door purges only the caller's own, admin or not."""
        res = client.post(
            "/api/books/scan", json={"isbn": self.ISBN, "title": "Mine"}, headers=admin["headers"]
        )

        assert (res.status_code, res.json()["detail"]["code"]) == (409, IN_TRASH)
        assert db.get(Book, adderless["id"]) is not None

    def test_a_member_adding_the_isbn_of_a_book_with_no_adder_is_refused_and_keeps_it(
        self, client, member, adderless, db
    ):
        res = client.post(
            "/api/books/scan", json={"isbn": self.ISBN, "title": "Mine"}, headers=member["headers"]
        )

        assert (res.status_code, res.json()["detail"]["code"]) == (409, IN_TRASH)
        assert db.get(Book, adderless["id"]) is not None


class TestAnotherMembersTrashedHolderRefusesTheAdd:
    """The owner's ruling of 2026-10-17: the add door purges only the caller's
    own trashed Book. The trash view holds every member's trashed public Books,
    and an import posting each book here used to destroy them."""

    ISBN = "9780743273565"

    def test_another_members_trashed_book_answers_in_trash_and_is_kept(
        self, client, admin, member, make_book, db
    ):
        book = make_book(admin["headers"], isbn=self.ISBN, title="Theirs")
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])

        res = client.post(
            "/api/books/scan",
            json={"isbn": self.ISBN, "title": "Mine"},
            headers=member["headers"],
        )

        assert (res.status_code, res.json()["detail"]["code"]) == (409, IN_TRASH)
        assert "book_id" not in res.json()["detail"]
        assert db.get(Book, book["id"]) is not None

    def test_a_trashed_group_holding_one_of_each_is_refused_whole(self, client, admin, member, make_book, db):
        """Purging only the caller's copy would leave the ISBN held, so one
        holder that is not theirs refuses the add and their own is kept too."""
        theirs = make_book(admin["headers"], isbn=self.ISBN, title="Theirs")
        mine = client.post(f"/api/books/{theirs['id']}/copies", json={}, headers=member["headers"]).json()
        deletes = [
            client.delete(f"/api/books/{row['id']}", headers=member["headers"]).status_code
            for row in (theirs, mine)
        ]

        res = client.post(
            "/api/books/scan",
            json={"isbn": self.ISBN, "title": "Mine again"},
            headers=member["headers"],
        )

        # A delete that failed would leave a live holder, whose own 409 would
        # pass every assertion below but the code.
        assert deletes == [204, 204]
        assert (res.status_code, res.json()["detail"]["code"]) == (409, IN_TRASH)
        assert db.get(Book, theirs["id"]) is not None
        assert db.get(Book, mine["id"]) is not None

    def test_the_client_reads_the_code_as_the_route_spells_it(self):
        """The client's vitest stubs spell the code by hand, so a code respelt
        on the route alone stays green there while every door reads the refusal
        as a tie or a failure. This compares the value the client declares its
        `IN_TRASH` with, not a quoted literal anywhere in the file, because the
        file also spells the landing kind `"in-trash"`. It holds the
        declaration, not the comparison that reads it."""
        declared = re.findall(
            # The optional annotation is the typed constant this tree writes at
            # six sites; without it an unchanged value would read as a respelling.
            r'\bconst IN_TRASH\b(?:\s*:[^=]*)?\s*=\s*"([^"]*)"',
            IMPORTER.read_text(encoding="utf-8"),
        )

        assert declared == [IN_TRASH]


class TestALentBookGoingToTheTrash:
    """A copy that is out is refused the trash (owner, Q229), as a withdrawal is.

    Trashed, its loan could be neither returned nor charged: the return 404s
    on a Book nobody can see.
    """

    def _lend(self, client, admin, member, book):
        lent = {"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]}
        return client.post("/api/loans", json=lent, headers=admin["headers"]).json()

    def test_it_is_refused_and_its_loan_stays_open(self, client, admin, member, make_book, db):
        from models import Loan
        from routers.books import COPY_ON_LOAN

        book = make_book(admin["headers"])
        self._lend(client, admin, member, book)

        res = client.delete(f"/api/books/{book['id']}", headers=admin["headers"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, COPY_ON_LOAN)
        db.expire_all()
        assert db.get(Book, book["id"]).deleted_at is None
        assert db.query(Loan).filter(Loan.book_id == book["id"]).one().returned_at is None

    def test_once_back_it_goes_and_returns_with_its_loan_history(self, client, admin, member, make_book):
        book = make_book(admin["headers"])
        loan = self._lend(client, admin, member, book)
        client.put(f"/api/loans/{loan['id']}/return", headers=admin["headers"])

        assert client.delete(f"/api/books/{book['id']}", headers=admin["headers"]).status_code == 204
        client.post(f"/api/books/{book['id']}/restore", headers=admin["headers"])

        history = client.get("/api/loans", params={"active_only": False}, headers=admin["headers"]).json()
        assert [row["id"] for row in history["items"]] == [loan["id"]]


class TestAPurgedBookLeavesItsLoanCounts:
    """A purge cascades the loans away, so it counts them into their months first."""

    @classmethod
    def _lend_and_purge(cls, client, admin, member, book) -> None:
        cls._lend(client, admin, member, book)
        cls._purge(client, admin, book)

    @staticmethod
    def _lend(client, admin, member, book) -> None:
        lent = client.post(
            "/api/loans",
            json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
            headers=admin["headers"],
        )
        assert lent.status_code == 201
        # Back at once: a copy that is out is refused the trash.
        client.put(f"/api/loans/{lent.json()['id']}/return", headers=admin["headers"])

    @staticmethod
    def _purge(client, admin, book) -> None:
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])
        purged = client.delete(f"/api/books/{book['id']}/permanent", headers=admin["headers"])
        assert purged.status_code == 204

    def test_the_count_and_the_title_outlive_the_book(self, client, admin, member, make_book, db):
        from models import CirculationMonth, Loan

        book = make_book(admin["headers"], title="Weeded")
        self._lend_and_purge(client, admin, member, book)

        db.expire_all()
        assert db.query(Loan).filter(Loan.book_id == book["id"]).count() == 0
        assert [(row.book_id, row.title, row.issued) for row in db.query(CirculationMonth)] == [
            (book["id"], "Weeded", 1)
        ]

    def test_a_private_books_loans_go_with_it_and_add_no_row_and_no_total(
        self, client, admin, member, make_book, db
    ):
        from models import CirculationMonth, Loan

        book = make_book(admin["headers"], title="Diary", is_private=True)
        self._lend_and_purge(client, admin, member, book)

        db.expire_all()
        assert db.query(Loan).filter(Loan.book_id == book["id"]).count() == 0
        assert db.query(CirculationMonth).count() == 0
        statistics = client.get("/api/loans/circulation/statistics", headers=admin["headers"]).json()
        assert (statistics["years"], statistics["items"]) == ([], [])

    def test_a_book_made_private_after_lending_leaves_no_row(self, client, admin, member, make_book, db):
        from models import Book, CirculationMonth

        book = make_book(admin["headers"], title="Diary")
        self._lend(client, admin, member, book)
        db.get(Book, book["id"]).is_private = True
        db.commit()
        self._purge(client, admin, book)

        db.expire_all()
        assert db.query(CirculationMonth).count() == 0

    def test_a_book_made_public_after_lending_leaves_its_titled_row(
        self, client, admin, member, make_book, db
    ):
        from models import Book, CirculationMonth

        book = make_book(admin["headers"], title="Shared", is_private=True)
        self._lend(client, admin, member, book)
        db.get(Book, book["id"]).is_private = False
        db.commit()
        self._purge(client, admin, book)

        db.expire_all()
        assert [(row.book_id, row.title, row.issued) for row in db.query(CirculationMonth)] == [
            (book["id"], "Shared", 1)
        ]


class TestACopyPutAsideStaysOutOfTheTrash:
    """A copy put aside for a reader is out (Q100), and trash refuses a copy that is out (Q229)."""

    @staticmethod
    def _put_aside(db, book_id: int):
        from enums import PickupState
        from models import Patron
        from tests.helpers import a_pickup

        patron = Patron(card_number="T1", surname="Lee")
        db.add(patron)
        db.commit()
        return a_pickup(db, book_id, PickupState.READY, patron_id=patron.id)

    def test_a_delete_is_refused_and_the_pickup_stays_ready(self, client, admin, make_book, db):
        from enums import PickupState
        from models import Pickup

        book = make_book(admin["headers"])
        pickup = self._put_aside(db, book["id"])

        response = client.delete(f"/api/books/{book['id']}", headers=admin["headers"])

        db.expire_all()
        assert (response.status_code, response.json()["detail"]["code"], db.get(Pickup, pickup.id).state) == (
            409,
            "copy_on_loan",
            PickupState.READY,
        )

    def test_a_bulk_delete_leaves_it_where_it_was(self, client, admin, make_book, db):
        book = make_book(admin["headers"])
        other = make_book(admin["headers"])
        self._put_aside(db, book["id"])

        response = client.post(
            "/api/books/bulk",
            json={"book_ids": [book["id"], other["id"]], "action": "delete"},
            headers=admin["headers"],
        )

        db.expire_all()
        counted = (response.json()["updated"], response.json()["unchanged"])
        assert (counted, db.get(Book, book["id"]).deleted_at) == ((1, 1), None)


class TestTrashingAnImportBatch:
    """`DELETE /api/books/import-batches/{id}`: the undo of an import."""

    @staticmethod
    def imported(client, headers, admin, *titles: str) -> int:
        """Import `titles` as new Books as `headers`; the batch the admin's list names."""
        rows = [goodreads_row(title, "read") for title in titles]
        assert upload(client, headers, csv_bytes(*rows), create_missing=True).status_code == 200
        return newest_batch(client, admin["headers"])

    @staticmethod
    def on_the_shelf(client, headers) -> list[str]:
        return sorted(book["title"] for book in client.get("/api/books", headers=headers).json()["items"])

    def test_it_trashes_what_the_import_added_and_leaves_what_it_matched(self, client, admin, make_book, db):
        make_book(admin["headers"], title="Dune")
        make_book(admin["headers"], title="Hyperion")
        upload(
            client,
            admin["headers"],
            csv_bytes(
                goodreads_row("Dune", "read"), goodreads_row("Mort", "read"), goodreads_row("Eric", "read")
            ),
            create_missing=True,
        )
        batch = newest_batch(client, admin["headers"])

        res = client.delete(f"/api/books/import-batches/{batch}", headers=admin["headers"])

        assert res.json() == {"updated": 2, "unchanged": 0, "skipped": 0}
        assert self.on_the_shelf(client, admin["headers"]) == ["Dune", "Hyperion"]

    def test_a_trashed_book_of_the_batch_comes_back_by_the_restore(self, client, admin, db):
        batch = self.imported(client, admin["headers"], admin, "Mort")
        client.delete(f"/api/books/import-batches/{batch}", headers=admin["headers"])
        mort = db.query(Book).one()

        client.post(f"/api/books/{mort.id}/restore", headers=admin["headers"])

        assert self.on_the_shelf(client, admin["headers"]) == ["Mort"]

    def test_trashing_it_again_trashes_nothing_more(self, client, admin, db):
        batch = self.imported(client, admin["headers"], admin, "Mort")
        client.delete(f"/api/books/import-batches/{batch}", headers=admin["headers"])

        res = client.delete(f"/api/books/import-batches/{batch}", headers=admin["headers"])

        assert res.json() == {"updated": 0, "unchanged": 0, "skipped": 0}

    def test_another_member_s_private_book_of_the_batch_stays(self, client, admin, member, db):
        batch = self.imported(client, member["headers"], admin, "Mort", "Eric")
        mort = next(book for book in db.query(Book).all() if book.title == "Mort")
        client.patch(f"/api/books/{mort.id}/privacy", json={"is_private": True}, headers=member["headers"])

        client.delete(f"/api/books/import-batches/{batch}", headers=admin["headers"])

        assert self.on_the_shelf(client, member["headers"]) == ["Mort"]

    def test_a_copy_that_is_out_stays_and_is_counted_unchanged(self, client, admin, member, db):
        batch = self.imported(client, admin["headers"], admin, "Mort", "Eric")
        mort = next(book for book in db.query(Book).all() if book.title == "Mort")
        lent = {"book_id": mort.id, "loaned_to_user_id": member["user"]["id"]}
        assert client.post("/api/loans", json=lent, headers=admin["headers"]).status_code == 201

        res = client.delete(f"/api/books/import-batches/{batch}", headers=admin["headers"])

        assert res.json() == {"updated": 1, "unchanged": 1, "skipped": 0}
        assert self.on_the_shelf(client, admin["headers"]) == ["Mort"]

    def test_a_merge_survivor_holding_an_older_record_stays(self, client, admin, make_book, db):
        older = make_book(admin["headers"], title="Sourcery")
        batch = self.imported(client, admin["headers"], admin, "Mort")
        mort = next(book for book in db.query(Book).all() if book.title == "Mort")
        merged = client.post(
            "/api/books/merge",
            json={"book_ids": [mort.id, older["id"]], "keep_id": mort.id},
            headers=admin["headers"],
        )
        assert merged.status_code == 200, merged.text

        client.delete(f"/api/books/import-batches/{batch}", headers=admin["headers"])

        assert self.on_the_shelf(client, admin["headers"]) == ["Mort"]

    def test_a_copy_added_by_hand_to_a_book_of_the_batch_stays(self, client, admin, db):
        batch = self.imported(client, admin["headers"], admin, "Mort")
        mort = db.query(Book).one()
        copy = client.post(f"/api/books/{mort.id}/copies", json={}, headers=admin["headers"]).json()

        client.delete(f"/api/books/import-batches/{batch}", headers=admin["headers"])

        copies = client.get(f"/api/books/{copy['id']}/copies", headers=admin["headers"]).json()
        assert [book["id"] for book in copies] == [copy["id"]]

    def test_a_member_may_not_trash_a_batch(self, client, admin, member, db):
        batch = self.imported(client, admin["headers"], admin, "Mort")

        res = client.delete(f"/api/books/import-batches/{batch}", headers=member["headers"])

        assert res.status_code == 403
        assert self.on_the_shelf(client, admin["headers"]) == ["Mort"]

    def test_an_unknown_batch_is_404(self, client, admin):
        assert client.delete("/api/books/import-batches/99", headers=admin["headers"]).status_code == 404


class TestWithdrawingARecordSet:
    """`DELETE /api/books/record-sets/{id}` trashes a vendor set's Books, and
    `DELETE /api/books/record-sets/{id}/trash` purges its withdrawn (owner Q328)."""

    @staticmethod
    def a_set(client, admin, db, name: str = "Ebook Central", *, harvested: bool = True) -> int:
        """A set in the catalogue, open to OAI where `harvested`."""
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        body = {"name": name, "published": True, "oai": harvested}
        res = client.post("/api/record-sets", json=body, headers=admin["headers"])
        assert res.status_code == 201, res.text
        return res.json()["id"]

    @staticmethod
    def load(client, admin, record_set_id: int, *keys: str) -> None:
        content = a_set_file(*(a_record(key, title=key) for key in keys))
        res = load_a_set(client, admin["headers"], record_set_id, content)
        assert res.status_code == 200, res.text

    @staticmethod
    def withdraw(client, admin, record_set_id: int):
        return client.delete(f"/api/books/record-sets/{record_set_id}", headers=admin["headers"])

    @staticmethod
    def purge(client, admin, record_set_id: int):
        return client.delete(f"/api/books/record-sets/{record_set_id}/trash", headers=admin["headers"])

    @staticmethod
    def keys(db, *, trashed: bool) -> set[str | None]:
        db.expire_all()
        books = db.query(Book).all()
        return {book.record_set_key for book in books if (book.deleted_at is not None) == trashed}

    def test_it_trashes_every_live_book_of_the_set(self, client, admin, db):
        vendor = self.a_set(client, admin, db)
        self.load(client, admin, vendor, "e1", "e2")

        res = self.withdraw(client, admin, vendor)

        assert res.json() == {"updated": 2, "unchanged": 0, "skipped": 0, "truncated": False}
        assert self.keys(db, trashed=False) == set()

    def test_it_tombstones_the_books_a_harvester_could_see(self, client, admin, db):
        vendor = self.a_set(client, admin, db)
        unharvested = self.a_set(client, admin, db, "Catalogue only", harvested=False)
        self.load(client, admin, vendor, "e1")
        self.load(client, admin, unharvested, "c1")
        settings_store.record_oai_service(db)
        db.commit()

        self.withdraw(client, admin, vendor)
        self.withdraw(client, admin, unharvested)

        harvested = db.query(Book).filter(Book.record_set_id == vendor).one()
        assert {row.book_id for row in db.query(OaiTombstone).all()} == {harvested.id}

    def test_a_reload_after_it_restores_each_book_by_its_key(self, client, admin, db):
        vendor = self.a_set(client, admin, db)
        self.load(client, admin, vendor, "e1")
        before = db.query(Book).one().id
        self.withdraw(client, admin, vendor)
        withdrawn = self.keys(db, trashed=True)

        self.load(client, admin, vendor, "e1")

        db.expire_all()
        book = db.query(Book).one()
        assert (withdrawn, book.id, book.deleted_at) == ({"e1"}, before, None)

    @staticmethod
    def one_book_a_step(monkeypatch) -> None:
        monkeypatch.setattr("routers.books._SLICE", 1)
        monkeypatch.setattr(record_sets, "STEP_SECONDS", 0)

    def test_a_withdraw_cut_at_its_budget_leaves_the_rest_to_a_repeat(self, client, admin, db, monkeypatch):
        vendor = self.a_set(client, admin, db)
        self.load(client, admin, vendor, "e1", "e2")
        self.one_book_a_step(monkeypatch)

        cut = self.withdraw(client, admin, vendor).json()
        left = self.keys(db, trashed=False)
        repeat = self.withdraw(client, admin, vendor).json()

        assert (cut["truncated"], left, repeat["truncated"], self.keys(db, trashed=False)) == (
            True,
            {"e2"},
            False,
            set(),
        )

    def test_a_purge_cut_at_its_budget_leaves_the_rest_to_a_repeat(self, client, admin, db, monkeypatch):
        vendor = self.a_set(client, admin, db)
        self.load(client, admin, vendor, "e1", "e2")
        self.withdraw(client, admin, vendor)
        self.one_book_a_step(monkeypatch)

        cut = self.purge(client, admin, vendor).json()
        left = self.keys(db, trashed=True)
        repeat = self.purge(client, admin, vendor).json()

        assert (cut, left, repeat, self.keys(db, trashed=True)) == (
            {"purged": 1, "truncated": True},
            {"e2"},
            {"purged": 1, "truncated": False},
            set(),
        )

    def test_emptying_the_trash_cut_at_its_budget_leaves_the_rest_to_a_repeat(
        self, client, admin, db, monkeypatch
    ):
        vendor = self.a_set(client, admin, db)
        self.load(client, admin, vendor, "e1", "e2")
        self.withdraw(client, admin, vendor)
        self.one_book_a_step(monkeypatch)

        cut = client.delete("/api/books/trash", headers=admin["headers"]).json()
        left = self.keys(db, trashed=True)
        repeat = client.delete("/api/books/trash", headers=admin["headers"]).json()

        assert (cut, left, repeat, self.keys(db, trashed=True)) == (
            {"purged": 1, "truncated": True},
            {"e2"},
            {"purged": 1, "truncated": False},
            set(),
        )

    def test_a_member_s_cut_empty_trash_steps_past_the_set_s_books_to_their_own(
        self, client, admin, member, make_book, db, monkeypatch
    ):
        """A withdrawn set's Books sit in every member's trash and are not theirs to
        destroy, so each step must reach the member's own Books rather than walk the
        set's again and stop having purged nothing."""
        vendor = self.a_set(client, admin, db)
        self.load(client, admin, vendor, "e1", "e2")
        self.withdraw(client, admin, vendor)
        own = make_book(member["headers"], title="Mine")
        client.delete(f"/api/books/{own['id']}", headers=member["headers"])
        self.one_book_a_step(monkeypatch)

        res = client.delete("/api/books/trash", headers=member["headers"]).json()

        db.expire_all()
        assert (res, db.get(Book, own["id"]), self.keys(db, trashed=True)) == (
            {"purged": 1, "truncated": False},
            None,
            {"e1", "e2"},
        )

    def test_purging_deletes_only_the_set_s_withdrawn_books(self, client, admin, db):
        vendor = self.a_set(client, admin, db)
        other = self.a_set(client, admin, db, "Other vendor")
        self.load(client, admin, vendor, "e1", "e2")
        self.load(client, admin, other, "o1")
        self.withdraw(client, admin, vendor)
        self.withdraw(client, admin, other)
        self.load(client, admin, vendor, "e1")

        res = self.purge(client, admin, vendor)

        assert (res.json(), self.keys(db, trashed=False), self.keys(db, trashed=True)) == (
            {"purged": 1, "truncated": False},
            {"e1"},
            {"o1"},
        )

    def test_purging_leaves_no_instance_without_a_book(self, client, admin, db):
        TestTrashingAnImportBatch.imported(client, admin["headers"], admin, "Mort")
        vendor = self.a_set(client, admin, db)
        self.load(client, admin, vendor, "e1", "e2")
        self.withdraw(client, admin, vendor)

        self.purge(client, admin, vendor)

        db.expire_all()
        books = db.query(Book).all()
        held = {book.instance_id for book in books}
        instances = {row.id for row in db.query(Instance).all()}
        assert ({book.record_set_key for book in books}, instances) == ({None}, held)

    def test_neither_touches_a_book_an_import_added(self, client, admin, db):
        vendor = self.a_set(client, admin, db)
        TestTrashingAnImportBatch.imported(client, admin["headers"], admin, "Mort", "Eric")
        eric = next(book for book in db.query(Book).all() if book.title == "Eric")
        client.delete(f"/api/books/{eric.id}", headers=admin["headers"])
        self.load(client, admin, vendor, "e1")

        self.withdraw(client, admin, vendor)
        self.purge(client, admin, vendor)

        db.expire_all()
        imported = {book.title: book.deleted_at is not None for book in db.query(Book).all()}
        assert imported == {"Mort": False, "Eric": True}

    @pytest.mark.parametrize("path", ["", "/trash"])
    def test_a_member_may_not_withdraw_or_purge_a_set(self, client, admin, member, db, path):
        vendor = self.a_set(client, admin, db)
        self.load(client, admin, vendor, "e1")
        if path:
            self.withdraw(client, admin, vendor)

        res = client.delete(f"/api/books/record-sets/{vendor}{path}", headers=member["headers"])

        assert (res.status_code, self.keys(db, trashed=bool(path))) == (403, {"e1"})

    @pytest.mark.parametrize("path", ["", "/trash"])
    def test_an_unknown_set_is_404(self, client, admin, path):
        res = client.delete(f"/api/books/record-sets/99{path}", headers=admin["headers"])

        assert (res.status_code, res.json()["detail"]) == (404, "No record set has that id.")
