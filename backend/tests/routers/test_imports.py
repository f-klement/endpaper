"""Tests for backend/routers/imports.py: importing a library export.

The Goodreads shape is used throughout because it is the one most people
arrive with and the one with the awkward parts (formula-wrapped ISBNs, a status
column that is not the tag column). Every other service's shape is covered at
the parser, in `tests/test_csv_import.py`.
"""

import csv
import dataclasses
import io
from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError

import accession
import csv_import
import importing
import settings_store
import tags
from database import SessionLocal
from enums import BookFormat, ReadStatus, SettingKey
from models import Book, User, UserBook
from routers.books import merge_books
from schemas.book import MergeRequest
from tests.helpers import items
from tests.test_errors import postgres_deadlock

HEADER = (
    "Book Id,Title,Author,ISBN,ISBN13,My Rating,Publisher,"
    "Number of Pages,Year Published,Date Read,Bookshelves,Exclusive Shelf\n"
)


def csv_bytes(*rows: str) -> bytes:
    return (HEADER + "".join(row + "\n" for row in rows)).encode()


def goodreads_row(title: str, shelf: str, isbn13: str = '=""') -> str:
    return f'1,"{title}","An Author",="",{isbn13},0,Pub,300,2000,,shelf,{shelf}'


def upload(client, headers, content: bytes, **params):
    return client.post(
        "/api/imports/csv",
        files={"file": ("goodreads_library_export.csv", content, "text/csv")},
        headers=headers,
        params=params,
    )


class TestStatusSync:
    def test_sets_the_status_of_a_matching_book(self, client, admin, make_book, db):
        make_book(admin["headers"], title="Dune", isbn="9780441013593")

        res = upload(
            client,
            admin["headers"],
            csv_bytes(goodreads_row("Dune", "read", '="9780441013593"')),
        )

        assert res.status_code == 200
        assert res.json()["statuses_updated"] == 1
        assert db.query(UserBook).one().status == ReadStatus.READ

    def test_matches_by_title_when_there_is_no_isbn(self, client, admin, make_book):
        make_book(admin["headers"], title="Neuromancer")

        res = upload(client, admin["headers"], csv_bytes(goodreads_row("Neuromancer", "read")))

        assert res.json()["matched"] == 1

    def test_title_matching_ignores_case(self, client, admin, make_book):
        make_book(admin["headers"], title="Neuromancer")

        res = upload(client, admin["headers"], csv_bytes(goodreads_row("NEUROMANCER", "read")))

        assert res.json()["matched"] == 1

    def test_want_to_read_survives_the_round_trip(self, client, admin, make_book, db):
        # The reason ReadStatus has a fourth value at all.
        make_book(admin["headers"], title="Dune")

        upload(client, admin["headers"], csv_bytes(goodreads_row("Dune", "to-read")))

        assert db.query(UserBook).one().status == ReadStatus.WANT_TO_READ

    def test_currently_reading_maps_to_reading(self, client, admin, make_book, db):
        make_book(admin["headers"], title="Dune")

        upload(client, admin["headers"], csv_bytes(goodreads_row("Dune", "currently-reading")))

        assert db.query(UserBook).one().status == ReadStatus.READING

    def test_an_unchanged_status_is_not_counted_as_updated(self, client, admin, make_book):
        book = make_book(admin["headers"], title="Dune")
        client.put(
            f"/api/books/{book['id']}/status",
            json={"status": "read"},
            headers=admin["headers"],
        )

        res = upload(client, admin["headers"], csv_bytes(goodreads_row("Dune", "read")))

        assert res.json()["matched"] == 1
        assert res.json()["statuses_updated"] == 0

    def test_importing_twice_does_not_duplicate_rows(self, client, admin, make_book, db):
        make_book(admin["headers"], title="Dune")
        content = csv_bytes(goodreads_row("Dune", "read"))

        upload(client, admin["headers"], content)
        upload(client, admin["headers"], content)

        assert db.query(UserBook).count() == 1


class TestStatusesArePersonal:
    def test_one_member_importing_does_not_change_another_s_status(self, client, admin, member, make_book):
        """The whole point of a per-member status.

        Two people can import their own shelves for the same shared book
        without overwriting each other.
        """
        book = make_book(admin["headers"], title="Dune")
        client.put(
            f"/api/books/{book['id']}/status",
            json={"status": "reading"},
            headers=admin["headers"],
        )

        upload(client, member["headers"], csv_bytes(goodreads_row("Dune", "read")))

        seen_by_admin = client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()
        seen_by_member = client.get(f"/api/books/{book['id']}", headers=member["headers"]).json()
        assert seen_by_admin["my_status"] == "reading"
        assert seen_by_member["my_status"] == "read"


class TestUnmatched:
    def test_a_book_not_in_the_catalogue_is_reported(self, client, admin):
        res = upload(client, admin["headers"], csv_bytes(goodreads_row("Some Other Book", "read")))

        body = res.json()
        assert body["matched"] == 0
        assert "Some Other Book" in body["unmatched_titles"]

    def test_nothing_is_created_by_default(self, client, admin, db):
        from models import Book

        upload(client, admin["headers"], csv_bytes(goodreads_row("Some Other Book", "read")))

        assert db.query(Book).count() == 0

    def test_create_missing_adds_them(self, client, admin, db):
        from models import Book

        res = upload(
            client,
            admin["headers"],
            csv_bytes(goodreads_row("Some Other Book", "read", '="9780441013593"')),
            create_missing=True,
        )

        assert res.json()["created"] == 1
        created = db.query(Book).one()
        assert created.title == "Some Other Book"
        assert created.isbn == "9780441013593"

    def test_a_shelf_we_do_not_recognise_leaves_the_status_alone(self, client, admin, make_book, db):
        """This used to drop the whole row, and dropping it was wrong.

        A row on a custom shelf is still a book. The status is the part that
        cannot be read, so the status is the part left unset; the book itself
        is matched and reported like any other.
        """
        make_book(admin["headers"], title="Dune")

        res = upload(client, admin["headers"], csv_bytes(goodreads_row("Dune", "borrowed")))

        body = res.json()
        assert body["matched"] == 1
        assert body["skipped"] == 0
        assert db.query(UserBook).count() == 0


class TestPrivacy:
    def test_another_member_s_private_book_is_not_matched(self, client, admin, member, make_book):
        # Matching it would confirm the book exists, and would let someone set
        # a status on a book they cannot see.
        make_book(admin["headers"], title="Diary", is_private=True)

        res = upload(client, member["headers"], csv_bytes(goodreads_row("Diary", "read")))

        assert res.json()["matched"] == 0


class TestThePreview:
    """`POST /api/imports/preview`, which had **no test at all** until
    2026-08-26 while `COVERAGE.md` listed this file as covering the rate limit.

    A column guessed wrong is invisible until after the import, and after the
    import is too late, which is what the endpoint is for.
    """

    def test_it_reports_the_mapping_without_writing(self, client, admin, db):
        res = client.post(
            "/api/imports/preview",
            files={"file": ("export.csv", csv_bytes(goodreads_row("Dune", "read")), "text/csv")},
            headers=admin["headers"],
        )

        assert res.status_code == 200
        assert res.json()["total_rows"] == 1
        assert db.query(Book).count() == 0

    def test_it_honours_an_override(self, client, admin):
        """The same overrides the import will use. Without them a reader who
        corrects a mapping cannot see the corrected result."""
        res = client.post(
            "/api/imports/preview",
            files={"file": ("export.csv", csv_bytes(goodreads_row("Dune", "read")), "text/csv")},
            headers=admin["headers"],
            params={"overrides": "title=Author"},
        )

        assert res.status_code == 200
        assert res.json()["mapping"]["title"] == "Author"

    def test_it_is_rate_limited(self, client, admin):
        """Added with the limiter itself. Parsing is the expensive half, 3.081
        seconds of CPU for a 5.02 MB export, and only the import was limited
        while `docs/security.md` promised `/api/imports/*` at three a minute.

        A limiter nothing exercises is a limiter nobody notices removing.
        """
        content = csv_bytes(goodreads_row("Dune", "read"))
        codes = [
            client.post(
                "/api/imports/preview",
                files={"file": ("export.csv", content, "text/csv")},
                headers=admin["headers"],
            ).status_code
            for _ in range(4)
        ]

        assert codes == [200, 200, 200, 429]

    def test_the_window_is_shared_with_the_import(self, client, admin):
        """Three previews spend the window, so the import that follows is
        refused. The flow the UI produces is one preview and one import, which
        is two of the three."""
        content = csv_bytes(goodreads_row("Dune", "read"))
        for _ in range(3):
            client.post(
                "/api/imports/preview",
                files={"file": ("export.csv", content, "text/csv")},
                headers=admin["headers"],
            )

        assert upload(client, admin["headers"], content).status_code == 429


class TestBadInput:
    def test_a_plain_title_and_author_list_is_now_accepted(self, client, admin):
        """This used to be refused for not being a Goodreads export.

        A title column is the whole requirement. Somebody with a list they
        typed themselves, or an export from a service nobody has heard of, has
        the thing this endpoint is for.
        """
        res = upload(client, admin["headers"], b"Title,Author\nDune,Frank Herbert\n")

        assert res.status_code == 200
        assert res.json()["rows_read"] == 1

    def test_a_file_with_no_title_column_is_refused(self, client, admin):
        res = upload(client, admin["headers"], b"Colour,Weight\nred,3kg\n")

        assert res.status_code == 400
        assert "No title column" in res.json()["detail"]
        # The real headers are named, so the reader can pick one by hand
        # rather than guess what the parser wanted.
        assert "Colour" in res.json()["detail"]

    def test_an_empty_file_is_refused(self, client, admin):
        res = upload(client, admin["headers"], b"")
        assert res.status_code == 400

    def test_a_nul_costs_its_own_character_and_the_cell_keeps_the_rest(self, client, admin, db):
        """Postgres text cannot hold a NUL, so a cell carrying one answered 500
        there, and the request door never reads an uploaded file."""
        res = upload(
            client, admin["headers"], csv_bytes(goodreads_row("Du\x00ne", "read")), create_missing=True
        )

        assert res.status_code == 200, res.text
        assert [book.title for book in db.query(Book)] == ["Dune"]

    def test_requires_authentication(self, client):
        res = client.post(
            "/api/imports/csv",
            files={"file": ("export.csv", csv_bytes(goodreads_row("Dune", "read")), "text/csv")},
        )
        assert res.status_code == 401


class TestSummary:
    def test_counts_add_up(self, client, admin, make_book):
        make_book(admin["headers"], title="Dune")

        res = upload(
            client,
            admin["headers"],
            csv_bytes(
                goodreads_row("Dune", "read"),
                goodreads_row("Missing Book", "to-read"),
                goodreads_row("Ignored", "custom-shelf"),
            ),
        )

        body = res.json()
        # All three rows are books. The custom shelf is not a status we can
        # read, which costs that row its status and nothing else.
        assert body["rows_read"] == 3
        assert body["skipped"] == 0
        assert body["matched"] == 1
        assert len(body["unmatched_titles"]) == 2


class TestImportedBooksAreNotAssumedOwned:
    """A reading history is not evidence of possession.

    This is the distinction the whole bulk-confirmation flow exists for: an
    export says what someone read, which is silent on whether a copy was ever
    in the house.
    """

    def test_created_books_arrive_unverified(self, client, admin, db):
        from models import Book

        upload(
            client,
            admin["headers"],
            csv_bytes(goodreads_row("A Library Book", "read")),
            create_missing=True,
        )

        assert db.query(Book).one().ownership == "unknown"

    def test_they_are_findable_as_a_group_afterwards(self, client, admin, make_book):
        # How the member gets a working list to confirm from.
        make_book(admin["headers"], title="Already On The Shelf")
        upload(
            client,
            admin["headers"],
            csv_bytes(goodreads_row("Imported One", "read"), goodreads_row("Imported Two", "to-read")),
            create_missing=True,
        )

        unverified = client.get(
            "/api/books", params={"ownership": "unknown"}, headers=admin["headers"]
        ).json()["items"]

        assert {book["title"] for book in unverified} == {"Imported One", "Imported Two"}

    def test_confirming_them_in_bulk_completes_the_flow(self, client, admin):
        upload(
            client,
            admin["headers"],
            csv_bytes(goodreads_row("Imported One", "read"), goodreads_row("Imported Two", "read")),
            create_missing=True,
        )
        unverified = client.get(
            "/api/books", params={"ownership": "unknown"}, headers=admin["headers"]
        ).json()["items"]

        res = client.post(
            "/api/books/bulk",
            json={
                "book_ids": [book["id"] for book in unverified],
                "action": "set_ownership",
                "value": "owned",
            },
            headers=admin["headers"],
        )

        assert res.json()["updated"] == 2
        # Nothing left waiting to be confirmed.
        remaining = client.get("/api/books", params={"ownership": "unknown"}, headers=admin["headers"]).json()
        assert remaining["total"] == 0

    def test_an_unconfirmed_book_is_numbered_once_confirmed(self, client, admin):
        """Another institution's record is not a copy held here, until somebody says it is."""
        upload(client, admin["headers"], csv_bytes(goodreads_row("Imported", "read")), create_missing=True)
        (book,) = client.get("/api/books", headers=admin["headers"]).json()["items"]
        assert book["accession"] is None

        client.post(
            "/api/books/bulk",
            json={"book_ids": [book["id"]], "action": "set_ownership", "value": "owned"},
            headers=admin["headers"],
        )

        detail = client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()
        assert detail["accession"] == accession.mint(book["id"])

    def test_matching_an_existing_book_does_not_change_its_ownership(self, client, admin, make_book):
        # The book was already on the shelf; an import must not cast doubt on
        # something that was previously confirmed.
        make_book(admin["headers"], title="Dune")

        upload(client, admin["headers"], csv_bytes(goodreads_row("Dune", "read")))

        listed = client.get("/api/books", headers=admin["headers"]).json()["items"]
        assert listed[0]["ownership"] == "owned"


def library_mode(db, on: bool = True) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true" if on else "false")


class TestTheCopyColumns:
    """A row naming a barcode is a copy the library owns, and in library mode a
    row naming a location too (ticket 862, owner Q395)."""

    def test_a_row_with_a_barcode_and_a_location_arrives_an_owned_copy(self, client, admin, db):
        res = upload(
            client, admin["headers"], b"Title,Barcode,Location\nStoner,K-12,Hall\n", create_missing=True
        )

        book = db.query(Book).one()
        assert (book.ownership, book.existing_number, book.location) == ("owned", "K-12", "Hall")
        assert book.accession == accession.mint(book.id)
        assert res.json()["copies_added"] == 1

    def test_a_barcode_another_copy_carries_is_refused_and_listed(self, client, admin, db, make_book):
        """The rest of the file imports (owner, Q396)."""
        held = make_book(admin["headers"], title="Held")
        db.get(Book, held["id"]).existing_number = "K-12"
        db.commit()

        res = upload(
            client,
            admin["headers"],
            b"Title,Barcode\nStoner,K-12\nAugustus,K-13\n",
            create_missing=True,
        )

        assert (res.json()["copies_refused"], res.json()["copies_refused_barcodes"]) == (1, ["K-12"])
        assert db.query(Book).filter(Book.existing_number == "K-13").one().title == "Augustus"

    def test_an_export_of_two_copies_imported_into_an_empty_library_keeps_both(self, client, admin, db):
        """The export writes a row per item and no barcode, so the second row
        matches the Book the first created and is still that file's copy."""
        first = Book(title="Stoner", added_by_user_id=admin["user"]["id"], location="Hall")
        db.add(first)
        db.flush()
        db.add(Book(instance=first.instance, added_by_user_id=admin["user"]["id"], location="Attic"))
        db.commit()
        library_mode(db)
        exported = client.get("/api/books/export", headers=admin["headers"]).content
        db.query(Book).delete()
        db.commit()

        res = upload(client, admin["headers"], exported, create_missing=True)

        assert (res.json()["created"], res.json()["copies_added"]) == (1, 2)
        copies = db.query(Book).order_by(Book.id).all()
        assert [(copy.location, copy.ownership) for copy in copies] == [("Hall", "owned"), ("Attic", "owned")]
        assert copies[0].instance_id == copies[1].instance_id

    def test_a_location_with_no_barcode_in_personal_mode_stays_unconfirmed(self, client, admin, db):
        """A member's own export names a location on every row it has one for:
        that is no evidence of a copy in the house."""
        res = upload(client, admin["headers"], b"Title,Location\nStoner,Hall\n", create_missing=True)

        book = db.query(Book).one()
        assert (book.ownership, book.accession, res.json()["copies_added"]) == ("unknown", None, 0)

    @pytest.mark.parametrize(("library", "counted"), [(True, 2), (False, 1)], ids=["library", "personal"])
    def test_the_preview_counts_the_rows_naming_a_copy(self, client, admin, db, library, counted):
        """A location alone names a copy only in library mode."""
        library_mode(db, library)
        content = b"Title,Barcode,Location\nStoner,K-12,\nAugustus,,Hall\nButcher's Crossing,,\n"

        res = client.post(
            "/api/imports/preview",
            files={"file": ("export.csv", content, "text/csv")},
            headers=admin["headers"],
        )

        assert res.json()["items"] == counted


class TestImportedRatingsAndDates:
    """The two columns the parser always understood and the importer used to
    throw away, because there was nowhere to put them."""

    def csv_with(self, *, rating: str = "4", date_read: str = "2021/03/14", shelf: str = "read") -> bytes:
        header = (
            "Book Id,Title,Author,ISBN,ISBN13,My Rating,Publisher,"
            "Number of Pages,Year Published,Date Read,Bookshelves,Exclusive Shelf\n"
        )
        row = (
            f'1,"Dune","Frank Herbert",="0441013597",="9780441013593",{rating},'
            f"Chilton,412,1965,{date_read},favourites,{shelf}\n"
        )
        return (header + row).encode()

    def upload(self, client, headers, content: bytes, **params):
        return client.post(
            "/api/imports/csv",
            files={"file": ("export.csv", content, "text/csv")},
            params=params,
            headers=headers,
        )

    def test_a_rating_is_imported(self, client, admin, make_book):
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")

        self.upload(client, admin["headers"], self.csv_with(rating="4"))

        detail = client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()
        assert detail["my_rating"] == 4

    def test_a_zero_rating_means_unrated(self, client, admin, make_book):
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")

        self.upload(client, admin["headers"], self.csv_with(rating="0"))

        detail = client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()
        assert detail["my_rating"] is None

    def test_an_existing_local_rating_is_not_overwritten(self, client, admin, make_book):
        """Somebody who has rated a book here has expressed a more recent
        opinion than an export taken from another service."""
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")
        client.patch(f"/api/books/{book['id']}/rating", json={"rating": 2}, headers=admin["headers"])

        self.upload(client, admin["headers"], self.csv_with(rating="5"))

        detail = client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()
        assert detail["my_rating"] == 2

    def test_a_finish_date_is_imported(self, client, admin, make_book):
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")

        self.upload(client, admin["headers"], self.csv_with(date_read="2021/03/14"))

        detail = client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()
        assert detail["my_finished_at"].startswith("2021-03-14")

    def test_a_date_is_ignored_for_a_book_not_finished(self, client, admin, make_book):
        """A date on a currently-reading row would be a finish date for a book
        nobody finished."""
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")

        self.upload(
            client,
            admin["headers"],
            self.csv_with(shelf="currently-reading", date_read="2021/03/14"),
        )

        detail = client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()
        assert detail["my_finished_at"] is None
        assert detail["my_status"] == "reading"

    def test_a_rating_alone_counts_as_a_change(self, client, admin, make_book):
        """The status already matches, so only the rating moved. Reporting zero
        updates would say the import did nothing."""
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")
        client.put(f"/api/books/{book['id']}/status", json={"status": "read"}, headers=admin["headers"])

        res = self.upload(client, admin["headers"], self.csv_with(rating="4", date_read=""))

        assert res.json()["statuses_updated"] == 1

    def test_the_rating_is_personal(self, client, admin, member, make_book):
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")

        self.upload(client, admin["headers"], self.csv_with(rating="4"))

        seen_by_member = client.get(f"/api/books/{book['id']}", headers=member["headers"])
        assert seen_by_member.json()["my_rating"] is None


class TestAnotherMembersPrivateBook:
    """An ISBN only somebody else's private Book holds refuses nothing.

    One ISBN is one Book among the Books a member can see (owner, Q222): the
    import creates the member's own Book, and its answer reads as the answer
    for a row nobody holds, so it is no oracle for "does this house hold this
    ISBN".
    """

    ISBN = "9780441013593"

    def test_the_row_is_created_as_the_members_own_book(self, client, admin, member, make_book, db):
        make_book(admin["headers"], isbn=self.ISBN, title="Diary", is_private=True)

        res = upload(
            client,
            member["headers"],
            csv_bytes(goodreads_row("Something", "read", f'="{self.ISBN}"')),
            create_missing=True,
        )

        assert res.status_code == 200, res.text
        assert (res.json()["created"], res.json()["skipped"]) == (1, 0)
        assert {(book.title, book.added_by_user_id) for book in db.query(Book).all()} == {
            ("Diary", admin["user"]["id"]),
            ("Something", member["user"]["id"]),
        }

    def test_the_answer_names_nothing_of_the_private_book(self, client, admin, member, make_book):
        make_book(admin["headers"], isbn=self.ISBN, title="Diary", is_private=True)

        res = upload(
            client,
            member["headers"],
            csv_bytes(goodreads_row("Something", "read", f'="{self.ISBN}"')),
            create_missing=True,
        )

        assert "Diary" not in res.text
        assert res.json()["unmatched_titles"] == []

    def test_the_private_book_is_untouched(self, client, admin, member, make_book, db):
        holder = make_book(admin["headers"], isbn=self.ISBN, title="Diary", is_private=True)

        upload(
            client,
            member["headers"],
            csv_bytes(goodreads_row("Something", "read", f'="{self.ISBN}"')),
            create_missing=True,
        )

        kept = db.query(Book).filter(Book.id == holder["id"]).one()
        assert (kept.title, kept.is_private) == ("Diary", True)


class TestTagLimits:
    """Measured: 200 rows of one title created 4032 library wide tags."""

    def _rows(self, count: int, per_row: int = 5) -> bytes:
        rows = []
        for index in range(count):
            tags = ";".join(f"tag{index}-{n}" for n in range(per_row))
            rows.append(f'1,"Book {index}","An Author",="",="",0,Pub,300,2000,,"{tags}",read')
        return csv_bytes(*rows)

    def test_one_file_cannot_invent_unlimited_tags(self, client, admin, db):
        from models import Tag

        before = db.query(Tag).count()

        upload(
            client,
            admin["headers"],
            self._rows(100),
            create_missing=True,
            apply_tags=True,
        )

        db.expire_all()
        invented = db.query(Tag).count() - before
        assert invented <= tags.MAX_NEW_TAGS_PER_IMPORT

    def test_the_books_still_arrive_when_the_cap_is_reached(self, client, admin):
        """The cap stops inventing rather than failing: the books are the point."""
        res = upload(
            client,
            admin["headers"],
            self._rows(100),
            create_missing=True,
            apply_tags=True,
        )
        assert res.json()["created"] == 100

    def test_one_book_cannot_collect_unlimited_tags(self, client, admin):
        many = ";".join(f"tag{n}" for n in range(60))
        upload(
            client,
            admin["headers"],
            csv_bytes(f'1,"Solo","An Author",="",="",0,Pub,300,2000,,"{many}",read'),
            create_missing=True,
            apply_tags=True,
        )

        [book] = items(client.get("/api/books", headers=admin["headers"]))
        assert len(book["tags"]) <= tags.MAX_TAGS_PER_BOOK

    def test_two_tags_sharing_a_long_prefix_do_not_collide(self, client, admin):
        """Truncating at the insert but not at the lookup violated the unique
        index on the second one, and took the whole import with it."""
        long_a = "x" * 99 + "a"
        long_b = "x" * 99 + "b"
        res = upload(
            client,
            admin["headers"],
            csv_bytes(
                f'1,"One","An Author",="",="",0,Pub,300,2000,,"{long_a}",read',
                f'2,"Two","An Author",="",="",0,Pub,300,2000,,"{long_b}",read',
            ),
            create_missing=True,
            apply_tags=True,
        )
        assert res.status_code == 200

    def test_tags_are_left_alone_by_default(self, client, admin, db):
        from models import Tag

        before = db.query(Tag).count()
        upload(client, admin["headers"], self._rows(5), create_missing=True)

        db.expire_all()
        assert db.query(Tag).count() == before


REVIEW_CSV = b'Title,Author,Exclusive Shelf,My Review\nDune,An Author,read,"A desert planet."\n'


class TestImportedReviews:
    def test_a_review_becomes_this_member_s_note(self, client, admin):
        """Parsed all along and thrown away, like the rating used to be."""
        upload(client, admin["headers"], REVIEW_CSV, create_missing=True)

        [book] = items(client.get("/api/books", headers=admin["headers"]))
        notes = client.get(f"/api/books/{book['id']}/notes", headers=admin["headers"]).json()
        assert [note["content"] for note in notes] == ["A desert planet."]

    def test_the_note_it_writes_is_private(self, client, admin):
        """The whole of the owner's decision, in one field. `private notes` is
        one of the header names this review is read from, so the column another
        app called private must not arrive here as a deployment-visible note
        under the importing member's own name."""
        upload(client, admin["headers"], REVIEW_CSV, create_missing=True)

        [book] = items(client.get("/api/books", headers=admin["headers"]))
        notes = client.get(f"/api/books/{book['id']}/notes", headers=admin["headers"]).json()
        assert [note["is_private"] for note in notes] == [True]

    def test_nobody_else_can_read_it(self, client, admin, member):
        """The same claim from the other side, over the wire rather than off a
        field, because the field is only worth what the listing does with it."""
        upload(client, admin["headers"], REVIEW_CSV, create_missing=True)

        [book] = items(client.get("/api/books", headers=member["headers"]))
        notes = client.get(f"/api/books/{book['id']}/notes", headers=member["headers"]).json()
        assert notes == []

    def test_importing_twice_does_not_append_it_again(self, client, admin):
        upload(client, admin["headers"], REVIEW_CSV, create_missing=True)
        upload(client, admin["headers"], REVIEW_CSV, create_missing=True)

        [book] = items(client.get("/api/books", headers=admin["headers"]))
        notes = client.get(f"/api/books/{book['id']}/notes", headers=admin["headers"]).json()
        assert len(notes) == 1


class TestRateLimit:
    def test_a_burst_of_imports_is_refused(self, client, admin):
        """One import holds the single SQLite writer for its whole duration."""
        content = csv_bytes(goodreads_row("Dune", "read"))
        codes = [upload(client, admin["headers"], content).status_code for _ in range(5)]

        assert 429 in codes

    def test_the_refusal_says_when_to_try_again(self, client, admin):
        content = csv_bytes(goodreads_row("Dune", "read"))
        last = None
        for _ in range(5):
            last = upload(client, admin["headers"], content)
        assert last is not None
        if last.status_code == 429:
            assert "Retry-After" in last.headers


class TestUnreadableFile:
    def test_a_field_too_large_is_a_400_not_a_500(self, client, admin):
        """Python's csv module raises past 128k in one field."""
        huge = "x" * 200_000
        res = upload(client, admin["headers"], f'Title,Author\n"{huge}",X\n'.encode())

        assert res.status_code == 400


# ── The round trip ────────────────────────────────────────────────────────────

#: Which importer field each export column fills.
#:
#: Checked against the live export header rather than a fixture, so a column
#: renamed in `routers/books.py` fails here rather than drifting quietly.
_ROUND_TRIPPED: dict[str, str] = {
    "Title": "title",
    "Author": "author",
    "ISBN": "isbn",
    "ISBN13": "isbn13",
    "Publisher": "publisher",
    "Year": "year",
    "Pages": "pages",
    "Tags": "tags",
    "My Status": "status",
    "Rating": "rating",
    "Date Read": "date_read",
    "Format": "format",
    "Location": "location",
}

#: Export columns the importer does not read, and why each one.
#:
#: A reason per column, because "there is no field for this" and "there is a
#: field and this is not it" are different answers, and only the second is a
#: defect waiting to happen.
_NOT_READ_BACK: dict[str, str] = {
    "Description": "the book's blurb. `notes` is the member's own review, not this",
    "Date Added": "when this library got the book, not when anybody read it",
    # **A trust decision rather than a missing field**, and the difference is
    # what stops the next reviewer closing it. `books.added_by_user_id` is the
    # column `visible_to` and `in_trash_for` are built on, so a reader that
    # honoured this column would let any member file a book as owned by another
    # member from a file they uploaded. The header authenticates nothing: "this
    # is our export" is a claim a file makes about itself, exactly as a calibre
    # `opf:scheme` label is. If any entry in this table ever becomes readable,
    # the column needs a third state rather than a direction, and round
    # tripping must not be what a new column inherits.
    "Added By": "who owns the row, and reading it back is a write to `visible_to`",
    "Condition": "no importer field",
    "Collection": "no importer field. `docs/decisions.md`: not an import option",
    "Purchase Price": "no importer field",
    "Purchase Currency": "no importer field",
    "Purchased On": "no importer field",
    "Purchased From": "no importer field",
    "Acquisition": "no importer field",
}

#: Importer fields the export writes no column for.
#:
#: `notes` is refused rather than missing: a `Note` row carries
#: `note_visible_to`, and the writer holds no viewer predicate, so a `Notes`
#: column would be this export answering a question it cannot ask. The
#: importer maps the field, and that is not a reason to fill it. `barcode` is missing: see its reason.
_NOT_EXPORTED: dict[str, str] = {
    "notes": "a note has its own visibility and the writer has no viewer",
    "barcode": "a copy's old number. The MARC export carries it, as `876 $x`; this one writes none",
}


class TestEndpapersOwnExportSurvivesItsOwnImporter:
    """The join between `GET /api/books/export` and this router.

    Both halves are in this repository, both were tested, and the pair was not,
    so each was free to be individually correct and jointly lossy. It was: the
    export wrote `My Status`, no candidate named it, and a library exported and
    imported back came home unread.

    The three tables above are the half that stops it returning. Every column
    of the live export is in exactly one of the first two, and every field of
    `COLUMN_GUESSES` is in exactly one of the first and third, so a column or a
    field added to either side fails here until somebody says which it is.
    """

    ISBN = "9780156027601"

    def _library(self, client, headers, make_book) -> dict:
        """One book with every column of the export filled in."""
        book = make_book(
            headers,
            title="Solaris",
            author="Stanislaw Lem",
            isbn=self.ISBN,
            publisher="Harcourt",
            year=1970,
            page_count=204,
            description="An ocean that thinks.",
            format="paperback",
            location="Shelf 2",
        )
        collection = client.post("/api/collections", json={"name": "Ebooks"}, headers=headers).json()
        client.patch(
            f"/api/books/{book['id']}/collection",
            json={"collection_id": collection["id"]},
            headers=headers,
        )
        for name in ("sci-fi", "translated"):
            tag = client.post("/api/books/tags", json={"name": name}, headers=headers)
            client.post(f"/api/books/{book['id']}/tags/{tag.json()['id']}", headers=headers)
        client.patch(
            f"/api/books/{book['id']}",
            json={
                "condition": "good",
                "purchase_price_minor": 1200,
                "purchase_currency": "EUR",
                "purchased_at": "2026-01-05",
                "purchase_source": "a shop",
            },
            headers=headers,
        )
        client.put(f"/api/books/{book['id']}/status", json={"status": "read"}, headers=headers)
        # Marking it read is what stamps `finished_at`, and the rating is a
        # separate act on a separate route. Both are on the member's own
        # `UserBook` row rather than on the Book, which is why the export reads
        # them off the batch it already loaded.
        client.patch(f"/api/books/{book['id']}/rating", json={"rating": 4}, headers=headers)
        return book

    def _export(self, client, headers) -> bytes:
        res = client.get("/api/books/export", headers=headers)
        assert res.status_code == 200, res.text
        return res.content

    def test_every_export_column_is_read_back_or_named_as_not_read(self, client, admin, make_book):
        make_book(admin["headers"])
        export = self._export(client, admin["headers"])
        header = next(csv.reader(io.StringIO(export.decode())))

        assert not set(_ROUND_TRIPPED) & set(_NOT_READ_BACK)
        assert sorted(header) == sorted(set(_ROUND_TRIPPED) | set(_NOT_READ_BACK))

    def test_the_importer_reads_each_column_into_the_field_named_here(self, client, admin, make_book):
        """The pairing, which the partition above does not check.

        That one compares a set of column names against a set of field names,
        so two rows of `_ROUND_TRIPPED` could swap their fields and stay green.
        This asks the parser what it actually did with the live header row.
        """
        make_book(admin["headers"])
        export = self._export(client, admin["headers"])

        mapping = csv_import.parse(export).mapping

        assert {header: field for field, header in mapping.items() if header} == (_ROUND_TRIPPED)

    def test_every_importer_field_is_filled_by_the_export_or_named_as_absent(self):
        filled = list(_ROUND_TRIPPED.values())

        assert sorted(filled) == sorted(set(filled))
        assert sorted(field for field, _ in csv_import.COLUMN_GUESSES) == sorted(
            set(filled) | set(_NOT_EXPORTED)
        )

    def test_a_book_carrying_every_exported_field_comes_back_unchanged(self, client, admin, make_book):
        """One assertion over the whole row, so a field that quietly stops
        arriving cannot hide behind the ones that still do."""
        self._library(client, admin["headers"], make_book)

        [row] = csv_import.parse(self._export(client, admin["headers"])).rows

        assert dataclasses.replace(row, tags=sorted(row.tags)) == csv_import.ImportRow(
            title="Solaris",
            author="Stanislaw Lem",
            isbn=self.ISBN,
            status=ReadStatus.READ,
            rating=4,
            # Stamped by the status write above, so it is today by
            # construction rather than by a fixture date. UTC, because
            # `reading._stamp_reading_dates` writes `datetime.now(UTC)`, and
            # `date.today()` is the runner's local day: on a positive offset
            # the two disagree for the first hours of it.
            date_read=datetime.now(UTC).date(),
            publisher="Harcourt",
            year=1970,
            pages=204,
            format=BookFormat.PAPERBACK,
            tags=["sci-fi", "translated"],
            notes=None,
            location="Shelf 2",
        )

    def test_a_title_a_spreadsheet_would_run_comes_back_neutralised(self, client, admin, make_book):
        """The one cell the export deliberately does not round trip.

        `_csv_safe` prefixes an apostrophe to anything a spreadsheet would
        execute, so for these titles the round trip is not an identity and must
        not become one: an importer that stripped the apostrophe to make this
        test prettier would hand the formula straight back. Asserted here
        rather than avoided, because the equality test above uses a title that
        never reaches the guard.
        """
        make_book(admin["headers"], title='=HYPERLINK("http://evil.test","ok")')

        [row] = csv_import.parse(self._export(client, admin["headers"])).rows

        assert row.title == '\'=HYPERLINK("http://evil.test","ok")'

    def test_the_guard_applied_to_its_own_output_does_not_grow_the_cell(self, client, admin, make_book):
        """Otherwise a shelf exported and imported often enough grows a margin
        of apostrophes."""
        make_book(admin["headers"], title="'=already quoted")

        [row] = csv_import.parse(self._export(client, admin["headers"])).rows

        assert row.title == "'=already quoted"

    def test_a_status_crosses_both_routes_and_lands_on_the_importers_shelf(
        self, client, admin, member, make_book, db
    ):
        """The parser is not the deliverable. Both routes are, end to end."""
        book = self._library(client, admin["headers"], make_book)

        res = upload(client, member["headers"], self._export(client, admin["headers"]))

        assert res.status_code == 200, res.text
        mine = (
            db.query(UserBook)
            .filter(
                UserBook.book_id == book["id"],
                UserBook.user_id == member["user"]["id"],
            )
            .one()
        )
        assert mine.status == ReadStatus.READ


#: Amazon's Kindle document listing, header quoted in `tests/test_csv_import.py`
#: from a real 2022 export. One row the member deleted at the source and one
#: they did not, so every assertion below is on the flag rather than on a count.
KINDLE = (
    b"DocumentId,Title,DocumentProvider,HasBeenDeleted,EntryCreationDate\n"
    b"AAAA,Solaris,Stanislaw Lem,true,2019-01-01\n"
    b"BBBB,Roadside Picnic,Arkady Strugatsky,false,2019-01-02\n"
)


class TestATitleTheMemberDeletedAtTheSourceDoesNotComeBack:
    """The half of the import that changes what a member sees.

    A row exclusion names no field, so it cannot be a candidate header name
    under any spelling, and the mapping's only row filter was: no title, so
    skip. Left unread, `HasBeenDeleted` did nothing, and the book was then
    created **visible to everyone on the deployment**, because nothing on this
    path sets `is_private` and `Book.is_private` defaults to false.

    **It is the generic mapping's rule and no reader's**, so nothing here rests
    on recognising whose export this is.

    Tested through the route rather than at the parser, because that sentence
    about visibility is about a row in the database and not about a parsed row.
    """

    def test_no_book_is_created_for_it(self, client, admin, db):
        res = client.post(
            "/api/imports/csv",
            files={"file": ("Kindle.KindleDocs.DocumentMetadata.csv", KINDLE, "text/csv")},
            headers=admin["headers"],
            params={"create_missing": True},
        )

        assert res.status_code == 200, res.text
        assert [book.title for book in db.query(Book).all()] == ["Roadside Picnic"]

    def test_and_it_is_absent_rather_than_private(self, client, admin, db):
        """The narrower fix would have been to create it and hide it, and it is
        not what the member said. They deleted it.

        Asserted as a count over the whole table, so a Book created private
        would fail here as loudly as a Book created visible.
        """
        client.post(
            "/api/imports/csv",
            files={"file": ("Kindle.KindleDocs.DocumentMetadata.csv", KINDLE, "text/csv")},
            headers=admin["headers"],
            params={"create_missing": True},
        )

        assert db.query(Book).join(Book.instance).filter(Book.title == "Solaris").count() == 0

    def test_the_result_says_how_many_rows_the_file_itself_refused(self, client, admin):
        """A member who exported 400 titles and imported 380 is owed the other
        twenty, and this number is read off their own upload, so unlike
        `skipped` it discloses nothing about the deployment."""
        res = client.post(
            "/api/imports/csv",
            files={"file": ("Kindle.KindleDocs.DocumentMetadata.csv", KINDLE, "text/csv")},
            headers=admin["headers"],
            params={"create_missing": True},
        )

        body = res.json()
        assert (body["excluded"], body["created"], body["skipped"]) == (1, 1, 0)

    def test_the_preview_says_it_before_anything_is_written(self, client, admin, db):
        """Which reader ran and what it will drop, both on the screen that
        exists so a wrong reading is caught before the write."""
        res = client.post(
            "/api/imports/preview",
            files={"file": ("Kindle.KindleDocs.DocumentMetadata.csv", KINDLE, "text/csv")},
            headers=admin["headers"],
        )

        body = res.json()
        assert (body["reader"], body["excluded"], body["total_rows"]) == ("generic", 1, 1)
        assert body["exclusion_column"] == "HasBeenDeleted"
        assert db.query(Book).count() == 0

    def test_an_ordinary_export_is_read_generically_and_excludes_nothing(self, client, admin):
        """The other half of the diagonal: the assertions above pass on a route
        that answered `excluded` for every file."""
        res = client.post(
            "/api/imports/preview",
            files={"file": ("goodreads.csv", csv_bytes(goodreads_row("Dune", "read")), "text/csv")},
            headers=admin["headers"],
        )

        body = res.json()
        assert (body["reader"], body["excluded"]) == ("generic", 0)
        assert body["exclusion_column"] is None


class TestADeadlockedImportAsksForTheFileAgain:
    def test_an_import_postgres_aborted_for_a_deadlock_answers_409(self, client, admin, monkeypatch):
        """The import commits once, so the abort left nothing of it behind."""

        def deadlocked(*args, **kwargs):
            raise postgres_deadlock()

        monkeypatch.setattr(importing.Import, "apply", deadlocked)

        res = upload(client, admin["headers"], csv_bytes(goodreads_row("Stoner", "read")))

        assert res.status_code == 409


class TestAMergeBetweenTheIndexAndTheFirstWriteIsAVanishedMatch:
    """On SQLite the import reads its index outside any transaction, because
    the driver opens one at the first write, so a merge on another connection
    commits in between without waiting. The Book it deletes must not lend its
    id to the Book the import creates next."""

    def test_the_import_answers_409_and_writes_no_status(self, client, admin, db, monkeypatch):
        """The matched Book is the highest id, which is the one SQLite would
        hand out again without `AUTOINCREMENT`; the import then wrote its row's
        status onto the created Mort and answered 200."""
        owner = admin["user"]["id"]
        keeper = Book(title="Guards! Guards!", added_by_user_id=owner)
        db.add(keeper)
        db.flush()
        matched = Book(title="Small Gods", isbn="9780552152976", added_by_user_id=owner)
        db.add(matched)
        db.commit()
        merge = MergeRequest(book_ids=[keeper.id, matched.id], keep_id=keeper.id)
        build = importing._CatalogueIndex.build

        def build_then_merge(session, user_id):
            index = build(session, user_id)
            other = SessionLocal()
            try:
                merge_books(merge, other, other.get_one(User, owner))
            finally:
                other.close()
            return index

        monkeypatch.setattr(importing._CatalogueIndex, "build", build_then_merge)

        res = upload(
            client,
            admin["headers"],
            csv_bytes(
                goodreads_row("Mort", "to-read"),
                goodreads_row("Small Gods", "read", '="9780552152976"'),
            ),
            create_missing=True,
        )

        assert res.status_code == 409
        assert db.query(UserBook).count() == 0


class TestAFailureAfterARowMatchedABookThisImportCreatedAnswers500:
    """A later row naming a Book this import created matches it, and the
    rollback after a failure takes that Book back. It was not on the shelf when
    the import began, so it is no vanished match, and a resend fails the same
    way: a 409 would ask for the file again on every send."""

    @pytest.mark.answers_500(raises=(IntegrityError,))
    def test_an_unrelated_failure_on_the_matching_row_answers_500(self, client, admin, monkeypatch):
        def unrelated(*args):
            raise IntegrityError("planted", {}, Exception("planted"))

        monkeypatch.setattr(importing, "_fill_gaps", unrelated)
        mort = goodreads_row("Mort", "read", '="9780552131063"')

        res = upload(client, admin["headers"], csv_bytes(mort, mort), create_missing=True)

        assert res.status_code == 500


def batch_rows(client, admin_headers) -> list[tuple[str, str | None, int, int]]:
    """The admin's batch list, newest first: origin, who ran it, added, on the shelf."""
    res = client.get("/api/imports/batches", headers=admin_headers)
    assert res.status_code == 200, res.text
    return [(row["origin"], row["run_by"], row["books_added"], row["books_on_shelf"]) for row in res.json()]


def newest_batch(client, admin_headers) -> int:
    """The id of the import batch the admin's list names first."""
    return client.get("/api/imports/batches", headers=admin_headers).json()[0]["id"]


class TestAnImportIsABatch:
    """The Books one import creates are one batch in the admin's list; a Book it
    only matched was here before it and is not counted."""

    def test_the_books_an_import_creates_are_one_batch_and_a_matched_one_is_not_in_it(
        self, client, admin, make_book
    ):
        make_book(admin["headers"], title="Dune")

        upload(
            client,
            admin["headers"],
            csv_bytes(
                goodreads_row("Dune", "read"), goodreads_row("Mort", "read"), goodreads_row("Eric", "read")
            ),
            create_missing=True,
        )

        assert batch_rows(client, admin["headers"]) == [("csv_import", "admin", 2, 2)]

    def test_an_import_that_creates_nothing_records_no_batch(self, client, admin, make_book):
        make_book(admin["headers"], title="Dune")

        upload(client, admin["headers"], csv_bytes(goodreads_row("Dune", "read")), create_missing=True)

        assert batch_rows(client, admin["headers"]) == []

    def test_two_imports_are_two_batches(self, client, admin):
        upload(client, admin["headers"], csv_bytes(goodreads_row("Mort", "read")), create_missing=True)
        upload(client, admin["headers"], csv_bytes(goodreads_row("Eric", "read")), create_missing=True)

        assert batch_rows(client, admin["headers"]) == [("csv_import", "admin", 1, 1)] * 2


class TestTheBatchesAreListed:
    def test_newest_first_with_who_ran_it_and_what_is_still_on_the_shelf(self, client, admin, member, db):
        upload(
            client,
            member["headers"],
            csv_bytes(goodreads_row("Mort", "read"), goodreads_row("Eric", "read")),
            create_missing=True,
        )
        upload(client, admin["headers"], csv_bytes(goodreads_row("Sourcery", "read")), create_missing=True)
        mort = next(book for book in db.query(Book).all() if book.title == "Mort")
        client.delete(f"/api/books/{mort.id}", headers=admin["headers"])

        assert batch_rows(client, admin["headers"]) == [
            ("csv_import", "admin", 1, 1),
            ("csv_import", "member", 2, 1),
        ]

    def test_another_member_s_private_book_is_not_counted_on_the_shelf(self, client, admin, member, db):
        upload(
            client,
            member["headers"],
            csv_bytes(goodreads_row("Mort", "read"), goodreads_row("Eric", "read")),
            create_missing=True,
        )
        mort = next(book for book in db.query(Book).all() if book.title == "Mort")
        client.patch(f"/api/books/{mort.id}/privacy", json={"is_private": True}, headers=member["headers"])

        assert batch_rows(client, admin["headers"]) == [("csv_import", "member", 2, 1)]

    def test_a_member_may_not_list_them(self, client, member):
        assert client.get("/api/imports/batches", headers=member["headers"]).status_code == 403
