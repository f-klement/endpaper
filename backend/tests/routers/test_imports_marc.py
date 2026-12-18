"""Tests for the MARC half of backend/routers/imports.py, and the MARC export.

Both directions of one exchange, in one file, because the assertion that matters
most spans them: a record this app writes is a record this app reads back, and
splitting the two would let the writer and the reader drift with each half green.

The parser itself is `tests/test_marc.py`. What is here is everything that needs
a database or a session: the library mode gate, the matching, what a second
import of the same file does, and what a member may see in an export.
"""

import ast
import inspect
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree
from xml.sax.saxutils import escape

import pytest
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError, NoResultFound

import accession
import importing
import iso2709
import main
import marc
import recognition
import settings_store
import vocabulary_copy
from enums import LinkRelationship, OwnershipStatus, RecordCharset, SettingKey
from models import (
    AUTHOR_LINE_MAX,
    CLASSIFICATION_LABEL_MAX,
    CLASSIFICATION_NUMBER_MAX,
    DESCRIPTION_MAX,
    ISBN_MAX,
    MAX_ONLINE_LINKS_PER_BOOK,
    ONLINE_LINK_LABEL_MAX,
    ONLINE_LINK_URL_MAX_BYTES,
    PUBLISHER_MAX,
    SERIES_NAME_MAX,
    SUBTITLE_MAX,
    TITLE_MAX,
    Book,
    Classification,
    Instance,
    OnlineLink,
    TallyMonth,
)
from routers import books as books_router
from schemas.classification import MAX_CLASSIFICATIONS_PER_BOOK
from tallies import Measure
from tests.corpus import application_modules
from tests.routers.test_books_accession import both_labels, labels_queued
from tests.routers.test_imports import batch_rows
from tests.test_errors import postgres_shaped_error
from tests.test_iso2709 import TitleConverter
from tests.test_iso2709 import record as iso_record
from vocabularies import Entry

TREE_GUARDS = {
    "TestNoProductionModuleWritesAWholeCollection": ("application_modules",),
}

MARCXML = "http://www.loc.gov/MARC21/slim"


def widest_links(fill: str) -> list[OnlineLink]:
    """`MAX_ONLINE_LINKS_PER_BOOK` links, each URL at its byte cap as a record
    writes it (escaped, `catalogue.Link`) and each label at its ceiling.

    The fill goes in the query, which `web_link` leaves as it is, after a
    serial that keeps the URLs distinct for `uq_online_links_instance_url`.
    """
    rows = []
    for serial in range(MAX_ONLINE_LINKS_PER_BOOK):
        prefix = f"https://a.example/?{serial}"
        room = ONLINE_LINK_URL_MAX_BYTES - len(prefix.encode())
        width = len(escape(fill).encode())
        # Padded with `w` to the byte, so every URL writes exactly the cap.
        url = prefix + fill * (room // width) + "w" * (room % width)
        rows.append(
            OnlineLink(url=url, label=fill * ONLINE_LINK_LABEL_MAX, relation=LinkRelationship.RELATED)
        )
    return rows


def library_mode(db, on: bool = True) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true" if on else "false")


def record(*fields: str) -> str:
    return f"<record><leader>00000nam a22000003  4500</leader>{''.join(fields)}</record>"


def field(tag: str, *subfields: tuple[str, str]) -> str:
    inner = "".join(f'<subfield code="{c}">{v}</subfield>' for c, v in subfields)
    return f'<datafield tag="{tag}" ind1=" " ind2=" ">{inner}</datafield>'


def collection(*records: str) -> bytes:
    return f'<collection xmlns="{MARCXML}">{"".join(records)}</collection>'.encode()


def a_marc_book(title: str, author: str = "An Author", isbn: str | None = None) -> str:
    fields = [field("245", ("a", title)), field("100", ("a", author))]
    if isbn:
        fields.append(field("020", ("a", isbn)))
    return record(*fields)


def upload(client, headers, content: bytes, path: str = "/api/imports/marc", **params):
    return client.post(
        path,
        files={"file": ("catalogue.xml", content, "application/marcxml+xml")},
        headers=headers,
        params=params,
    )


class TestLibraryModeGatesEverySurface:
    """**Enforced on the server, not by hiding a control.** `routers/public.py`
    states the rule: disabling a button in the browser is advice to one
    client."""

    def test_the_export_refuses_marcxml_with_library_mode_off(self, client, admin, db):
        library_mode(db, False)
        res = client.get("/api/books/export", params={"format": "marcxml"}, headers=admin["headers"])
        assert res.status_code == 403

    def test_the_export_still_serves_csv_with_library_mode_off(self, client, admin, db):
        """The gate is on the format, not on the route. A household exporting a
        spreadsheet is not doing library work."""
        library_mode(db, False)
        res = client.get("/api/books/export", headers=admin["headers"])
        assert res.status_code == 200

    def test_the_import_refuses_with_library_mode_off(self, client, admin, db):
        library_mode(db, False)
        assert upload(client, admin["headers"], collection(a_marc_book("T"))).status_code == 403

    def test_the_preview_refuses_with_library_mode_off(self, client, admin, db):
        library_mode(db, False)
        res = upload(
            client,
            admin["headers"],
            collection(a_marc_book("T")),
            path="/api/imports/marc/preview",
        )
        assert res.status_code == 403

    def test_the_gate_is_checked_before_the_file_is_parsed(self, client, admin, db):
        """A refused caller must not be able to spend the server's CPU on a
        parse. The evidence is that a file which would be a 400 is a 403."""
        library_mode(db, False)
        res = upload(client, admin["headers"], b"not xml at all")
        assert res.status_code == 403

    def test_every_member_may_export_marc_not_only_an_admin(self, client, member, db):
        """Library mode is a property of the deployment. A cataloguer is not
        necessarily the account that installed it."""
        library_mode(db)
        res = client.get("/api/books/export", params={"format": "marcxml"}, headers=member["headers"])
        assert res.status_code == 200


class TestTheExport:
    def test_it_answers_marcxml_with_a_filename_a_cataloguer_can_open(self, client, admin, db, make_book):
        library_mode(db)
        make_book(admin["headers"], title="Stoner")

        res = client.get("/api/books/export", params={"format": "marcxml"}, headers=admin["headers"])

        assert res.status_code == 200
        assert res.headers["content-type"].startswith("application/marcxml+xml")
        # `.xml`, not `.marcxml`: nothing is registered for the latter.
        assert res.headers["content-disposition"].endswith('.xml"')
        assert MARCXML in res.text

    def test_it_carries_the_classifications_a_marc_record_exists_for(self, client, admin, db, make_book):
        """The ticket's own argument: the call number is the classifications
        table rather than a string, and it is the half another institution
        shelves by.

        **Through a real stored row, which `tests/test_marc.py` cannot do.**
        That file drives the writer with a stand-in carrying real enum members,
        and `classifications.scheme` is a plain `String(20)` column, so a stored
        row hands back a `str`. This test is what caught `is` against the enum
        being False for every row: the export answered 200 and carried no call
        number.
        """
        library_mode(db)
        make_book(
            admin["headers"],
            title="Stoner",
            classifications=[{"scheme": "ddc", "number": "813.54"}],
        )

        res = client.get("/api/books/export", params={"format": "marcxml"}, headers=admin["headers"])

        assert '<subfield code="a">813.54</subfield>' in res.text
        assert 'tag="082"' in res.text

    def test_another_members_private_book_is_not_in_the_export(self, client, admin, member, db, make_book):
        """The rule no child of the epic may relax. Asserted here rather than
        argued from `Shelf.seen_by` being called, because an export is the
        shape that publishes a whole shelf at once."""
        library_mode(db)
        make_book(admin["headers"], title="Secret", is_private=True)
        make_book(member["headers"], title="Shared")

        res = client.get("/api/books/export", params={"format": "marcxml"}, headers=member["headers"])

        assert "Shared" in res.text
        assert "Secret" not in res.text

    def test_an_empty_shelf_is_an_empty_collection_and_not_an_error(self, client, member, db):
        library_mode(db)
        res = client.get("/api/books/export", params={"format": "marcxml"}, headers=member["headers"])
        assert res.status_code == 200
        assert "<collection" in res.text


def exported_records(client, headers) -> list[ElementTree.Element]:
    """The `<record>` elements of a MARCXML export, as `headers` sees it."""
    res = client.get("/api/books/export", params={"format": "marcxml"}, headers=headers)
    assert res.status_code == 200
    return ElementTree.fromstring(res.content).findall(f"{{{MARCXML}}}record")


def subfields_of(record: ElementTree.Element, tag: str) -> list[dict[str, str]]:
    """Each `tag` field of `record` as its subfields, code to value."""
    return [
        {sub.get("code", ""): sub.text or "" for sub in datafield}
        for datafield in record.findall(f"{{{MARCXML}}}datafield")
        if datafield.get("tag") == tag
    ]


def control_numbers(record: ElementTree.Element) -> list[str | None]:
    """The `001` of `record`, as a list so a missing or doubled one shows."""
    return [field.text for field in record.findall(f"{{{MARCXML}}}controlfield") if field.get("tag") == "001"]


class TestTheExportIsOneRecordPerInstance:
    """Ticket 27 after the split: the description once, each item a holding.

    The privacy half is the rule no export may relax, applied per item: a
    record names only the items its requester sees, and an instance none of
    whose items they see is not in the file.
    """

    @pytest.fixture
    def mixed(self, db, admin, member):
        """One instance held twice: the admin's public copy, and the member's
        private copy on a shelf and with a label the admin must not learn."""
        library_mode(db)
        public = Book(
            title="Stoner",
            isbn="9780099561545",
            added_by_user_id=admin["user"]["id"],
            location="Hall",
            accession="200047116",
        )
        db.add(public)
        db.flush()
        private = Book(
            instance=public.instance,
            added_by_user_id=member["user"]["id"],
            is_private=True,
            location="Bedside drawer",
            accession="200000018",
        )
        db.add(private)
        db.commit()
        return public, private

    def test_two_copies_are_one_record_naming_both_items(self, client, member, mixed):
        public, private = mixed

        (record,) = exported_records(client, member["headers"])

        assert [held["a"] for held in subfields_of(record, "876")] == [str(public.id), str(private.id)]
        assert [held["p"] for held in subfields_of(record, "876")] == ["200047116", "200000018"]
        assert [held["c"] for held in subfields_of(record, "852")] == ["Hall", "Bedside drawer"]

    def test_the_record_is_numbered_by_the_lowest_item_the_requester_sees(self, client, admin, member, db):
        """A migrated instance took its lowest item's id, here another member's
        private copy: numbering the record by the instance would name that copy."""
        library_mode(db)
        instance = Instance(id=900, title="Stoner")
        private = Book(id=900, instance=instance, added_by_user_id=member["user"]["id"], is_private=True)
        public = Book(id=901, instance=instance, added_by_user_id=admin["user"]["id"])
        db.add_all([instance, private, public])
        db.commit()

        (record,) = exported_records(client, admin["headers"])

        assert control_numbers(record) == ["901"]

    def test_a_title_added_after_another_s_copy_is_numbered_by_its_own_item(self, client, admin, db):
        """The instance and Book counters move apart once a copy is added, so a
        later title's instance id can be the copy's item id."""
        library_mode(db)
        first = client.post("/api/books", json={"title": "First"}, headers=admin["headers"]).json()
        client.post(f"/api/books/{first['id']}/copies", json={}, headers=admin["headers"])
        second = client.post("/api/books", json={"title": "Second"}, headers=admin["headers"]).json()

        first_record, second_record = exported_records(client, admin["headers"])

        assert control_numbers(first_record) == [str(first["id"])]
        assert control_numbers(second_record) == [str(second["id"])]

    def test_each_location_is_linked_to_its_item(self, client, member, mixed):
        """`$8` is what tells a receiving system which `852` goes with which
        `876`; without it two locations and two items are four loose facts."""
        (record,) = exported_records(client, member["headers"])

        assert [held["8"] for held in subfields_of(record, "852")] == ["1", "2"]
        assert [held["8"] for held in subfields_of(record, "876")] == ["1.1", "2.1"]

    def test_another_members_private_copy_is_not_among_the_holdings(self, client, admin, mixed):
        public, _ = mixed

        res = client.get("/api/books/export", params={"format": "marcxml"}, headers=admin["headers"])
        (record,) = ElementTree.fromstring(res.content).findall(f"{{{MARCXML}}}record")

        assert [held["a"] for held in subfields_of(record, "876")] == [str(public.id)]
        assert "Bedside drawer" not in res.text
        assert "200000018" not in res.text

    def test_an_instance_of_only_private_copies_is_not_exported(self, client, admin, member, db, mixed):
        """The instance level of the rule: nothing of it is selected, so its
        description is not in the file either."""
        hidden = Book(title="Diary", added_by_user_id=member["user"]["id"], is_private=True)
        db.add(hidden)
        db.commit()

        res = client.get("/api/books/export", params={"format": "marcxml"}, headers=admin["headers"])

        assert "Diary" not in res.text
        assert res.text.count("<record>") == 1

    @pytest.mark.parametrize(
        "ownership",
        [OwnershipStatus.WITHDRAWN, OwnershipStatus.LOST, OwnershipStatus.NOT_OWNED, OwnershipStatus.UNKNOWN],
    )
    def test_only_an_owned_item_is_a_holding(self, client, admin, db, ownership):
        """Stock gone, wanted or unconfirmed is not carried into the next system
        as held, where an import would read it back as owned; the title still is."""
        library_mode(db)
        kept = Book(title="Stoner", added_by_user_id=admin["user"]["id"])
        db.add(kept)
        db.flush()
        db.add(Book(instance=kept.instance, added_by_user_id=admin["user"]["id"], ownership=ownership))
        db.commit()

        (record,) = exported_records(client, admin["headers"])

        assert [held["a"] for held in subfields_of(record, "876")] == [str(kept.id)]

    def test_an_item_with_no_location_writes_no_location_field(self, client, admin, db):
        library_mode(db)
        db.add(Book(title="Unshelved", added_by_user_id=admin["user"]["id"]))
        db.commit()

        (record,) = exported_records(client, admin["headers"])

        assert subfields_of(record, "852") == []
        assert len(subfields_of(record, "876")) == 1

    def test_an_export_imported_into_an_empty_catalogue_keeps_every_copy(
        self, client, admin, member, db, mixed
    ):
        """The round trip (ticket 862): the description once, and each item a copy of it
        the library owns, on its shelf. A label of this app's own is no number the
        next catalogue keeps, so each copy is numbered afresh and the old one listed."""
        exported = client.get("/api/books/export", params={"format": "marcxml"}, headers=member["headers"])
        db.query(Book).delete()
        db.commit()

        res = upload(client, admin["headers"], exported.content)

        assert (res.json()["created"], res.json()["copies_added"]) == (1, 2)
        assert res.json()["dropped_barcodes"] == ["200047116", "200000018"]
        copies = db.query(Book).order_by(Book.id).all()
        assert [(copy.title, copy.location, copy.ownership) for copy in copies] == [
            ("Stoner", "Hall", OwnershipStatus.OWNED),
            ("Stoner", "Bedside drawer", OwnershipStatus.OWNED),
        ]
        assert copies[0].instance_id == copies[1].instance_id
        assert [copy.accession for copy in copies] == [accession.mint(copy.id) for copy in copies]


class TestTheExportIsPagedRatherThanWhole:
    """The shelf is never in memory whole, and the file is complete anyway.

    The route used to ask a `Shelf` for every visible Book at once and hand the
    list to a writer that built one `Element` tree over all of it. Nothing
    bounded either, and the library in library mode is the instance with the
    most books: this arm materialised every one of them for an ordinary
    account, and so did the CSV and txt arms beside it. What replaced it walks
    the shelf a page at a time, and **that walk is now the one every arm
    uses**, so what is covered here through the MARCXML route is the shared
    behaviour rather than one format's. **It is not the whole of it**: these
    arms drive one format, and
    `tests/routers/test_books.py::TestNoExportArmResolvesMoreBooksThanAPage`
    is what holds the walk against every member of `ExportFormat`. Measured:
    a walk resolving the shelf once and slicing it reddens four arms there and
    none here. What these tests are about is the two
    things paging can get wrong: a book that falls between two pages while the
    shelf moves under the walk, and a page that quietly holds the whole shelf
    again.
    """

    #: A page a test can build a shelf around. Every test here that uses it
    #: patches the constant rather than building a production sized shelf,
    #: because what is under test is that there is a page boundary and where
    #: it is, not the number. `TestThePageSizeThatBoundsTheExport` is what
    #: holds the number itself.
    PAGE = 3

    @pytest.fixture
    def small_pages(self, monkeypatch):
        monkeypatch.setattr(marc, "EXPORT_PAGE_RECORDS", self.PAGE)
        return self.PAGE

    def a_shelf(self, db, owner, count: int, title=None) -> list[str]:
        """`count` public books, and the ISBNs that name them in the file.

        The ISBN rather than the title, because the titles are deliberately
        allowed to collide unless a test asks otherwise: the walk resumes on
        the primary key and a shelf whose titles are all one string is what
        shows it does not read the title at all.
        """
        isbns = [f"978000000{n:04d}" for n in range(count)]
        db.add_all(
            Book(
                title=title(n) if title else "Ambiguous Title",
                author="Ada Example",
                isbn=isbns[n],
                added_by_user_id=owner["user"]["id"],
            )
            for n in range(count)
        )
        db.commit()
        return isbns

    def export(self, client, headers):
        return client.get("/api/books/export", params={"format": "marcxml"}, headers=headers)

    def test_every_book_is_written_exactly_once_when_the_shelf_outruns_a_page(
        self, client, admin, db, small_pages
    ):
        """Seven books over pages of three, all sharing one title.

        Exactly once is the assertion and not merely present: a walk that
        resumes in the wrong place repeats a book as readily as it drops one,
        and a MARCXML collection with a record twice is a catalogue exchange
        that silently double counts.
        """
        library_mode(db)
        isbns = self.a_shelf(db, admin, small_pages * 2 + 1)

        text = self.export(client, admin["headers"]).text

        for isbn in isbns:
            assert text.count(f">{isbn}<") == 1, isbn
        assert text.count("<record>") == len(isbns)

    def test_the_writer_is_never_handed_more_than_one_page_of_books(
        self, client, admin, db, monkeypatch, small_pages
    ):
        """The bound itself, watched at the seam it is applied on.

        Counting the pages the route feeds the writer is what fails if the
        route ever goes back to resolving the whole shelf and passing it as one
        page: that reads identically from the outside, answers 200, and is the
        defect this change exists for.
        """
        library_mode(db)
        isbns = self.a_shelf(db, admin, small_pages * 2 + 1)
        sizes: list[int] = []
        chunks: list[str] = []
        whole = marc.stream

        def recording(pages):
            def counted():
                for page in pages:
                    page = list(page)
                    sizes.append(len(page))
                    yield page

            for chunk in whole(counted()):
                chunks.append(chunk)
                yield chunk

        monkeypatch.setattr(marc, "stream", recording)

        assert self.export(client, admin["headers"]).status_code == 200
        assert sum(sizes) == len(isbns)
        assert max(sizes) <= marc.EXPORT_PAGE_RECORDS
        # One chunk per page, plus the two halves of the wrapper. That is a
        # property of `marc.stream` and it is the dispatch cost this pins: one
        # threadpool hop and one ASGI send a page rather than a record.
        assert len(chunks) == len(sizes) + 2

    def test_the_response_is_handed_a_walk_that_has_not_run(
        self, client, admin, db, monkeypatch, small_pages
    ):
        """What reaches the transport, which is the half the counting misses.

        A route that paged the query and then joined the pages into one string
        satisfies every assertion above: the writer still saw pages, and the
        chunks were still pulled one a page. The defect is what is handed over,
        so that is what this reads.

        **The walk is watched and not only the serialiser**, because the
        serialiser's own state does not answer the question:
        `marc.stream(list(_marcxml_pages(...)))` runs the whole walk, holds
        every Book, and still hands over an unstarted generator. So the state
        of the page generator is what is asserted, at the moment the response
        is built. `GEN_CREATED` on it means not one page had been fetched.
        """
        library_mode(db)
        self.a_shelf(db, admin, small_pages * 2 + 1)
        walks: list[object] = []
        states: list[tuple[str | None, str | None]] = []
        pages = books_router._marcxml_pages

        def watched(*args, **kwargs):
            walk = pages(*args, **kwargs)
            walks.append(walk)
            return walk

        def state(value: object) -> str | None:
            # `None` is what a list or a string reports, which is the shape a
            # route that materialised the walk would hand over.
            return inspect.getgeneratorstate(value) if inspect.isgenerator(value) else None

        def recording(content, *args, **kwargs):
            # Read at the moment it is handed over, not afterwards: by the end
            # of the request both generators are closed and say nothing about
            # when they ran.
            states.append((state(content), state(walks[-1]) if walks else None))
            return StreamingResponse(content, *args, **kwargs)

        # By name: both are module level names in that module rather than part
        # of its declared surface, which mypy refuses to reach through.
        monkeypatch.setattr("routers.books._marcxml_pages", watched)
        monkeypatch.setattr("routers.books.StreamingResponse", recording)

        assert self.export(client, admin["headers"]).status_code == 200
        assert states == [(inspect.GEN_CREATED, inspect.GEN_CREATED)]

    def test_an_instance_cut_by_the_page_limit_is_one_whole_record(self, client, admin, db, small_pages):
        """A full page may end part way through an instance's items. That
        instance is read again whole, so its copies are one record, not two.
        The reread keeps them in id order, which is what numbers the record
        by its lowest copy (Q224)."""
        library_mode(db)
        self.a_shelf(db, admin, small_pages - 1)
        first = Book(title="Straddling", added_by_user_id=admin["user"]["id"])
        db.add(first)
        db.flush()
        copies = [Book(instance=first.instance, added_by_user_id=admin["user"]["id"]) for _ in range(2)]
        db.add_all(copies)
        db.commit()

        text = self.export(client, admin["headers"]).text
        (record,) = [
            record
            for record in exported_records(client, admin["headers"])
            if any(title["a"].startswith("Straddling") for title in subfields_of(record, "245"))
        ]

        assert text.count("Straddling") == 1
        assert text.count('tag="876"') == small_pages - 1 + 3
        assert control_numbers(record) == [str(first.id)]
        held = [str(item.id) for item in [first, *copies]]
        assert [field["a"] for field in subfields_of(record, "876")] == held

    def test_a_book_deleted_behind_the_walk_does_not_take_a_later_one_with_it(self, db, admin, small_pages):
        """What an offset would have lost, and the reason the walk uses a key.

        Pages of one export are separate reads: pysqlite leaves a `SELECT`
        outside any transaction, so nothing holds a snapshot across them. Delete
        a book that has already been written and every later row shifts one
        place towards the start, so an offset of three lands one row past where
        it left off and the book in between is in no page at all. Driving the
        generator directly rather than through the route is what lets the
        deletion happen between two pages.
        """
        expected = [f"Book {n:02d}" for n in range(small_pages * 2)]
        self.a_shelf(db, admin, len(expected), title=lambda n: f"Book {n:02d}")

        pages = books_router._marcxml_pages(db, admin["user"]["id"])
        first = next(pages)
        written = [record.book.title for record in first]
        db.delete(db.get(Book, first[0].book.id))
        db.commit()
        written += [record.book.title for page in pages for record in page]

        assert written == expected

    def test_an_empty_shelf_yields_no_pages_at_all(self, db, admin, small_pages):
        """The `if not books` arm, which the route level test cannot separate
        from the wrapper being written for an empty collection. It says nothing
        about how many times the walk asked."""
        assert list(books_router._marcxml_pages(db, admin["user"]["id"])) == []

    def test_a_shelf_of_exactly_one_page_yields_no_empty_page_after_it(self, db, admin, small_pages):
        """A last page that is exactly full is indistinguishable from a full
        page with more behind it, so the walk asks again and the answer is
        empty. What this pins is that the empty answer is not handed on as a
        page: `marc.stream` would write an empty chunk for it, and a caller
        counting chunks would see one page too many.
        """
        self.a_shelf(db, admin, small_pages)

        pages = list(books_router._marcxml_pages(db, admin["user"]["id"]))

        assert [len(page) for page in pages] == [small_pages]

    def test_a_book_retitled_behind_the_walk_is_still_written(self, db, admin, small_pages):
        """What a walk resuming on the title would have lost.

        `PATCH /api/books/{book_id}` can retitle a book, so a title is a key
        that moves. Retitle a book that has not been written yet so that it
        sorts before everything already written, and a walk asking for the
        rows after that title skips it for good, silently and with a 200. The
        primary key cannot move, so this is a book in the file.
        """
        expected = [f"Book {n:02d}" for n in range(small_pages * 2)]
        self.a_shelf(db, admin, len(expected), title=lambda n: f"Book {n:02d}")

        pages = books_router._marcxml_pages(db, admin["user"]["id"])
        written = [record.book.title for record in next(pages)]
        later = db.query(Book).join(Book.instance).filter(Book.title == expected[-1]).one()
        later.title = "Aardvark"
        db.commit()
        written += [record.book.title for page in pages for record in page]

        assert sorted(written) == sorted([*expected[:-1], "Aardvark"])

    @pytest.mark.answers_500(raises=(RuntimeError,))
    def test_a_failure_part_way_through_leaves_a_document_no_parser_accepts(
        self, admin, db, monkeypatch, small_pages
    ):
        """The one thing streaming gives up, and what is left in its place.

        The status line goes out before the first record, so a writer that
        raises on page two cannot answer 500 any more. What it leaves instead
        is a `<collection>` that is never closed, and no XML parser accepts
        that, so a half written catalogue exchange is an error on the
        cataloguer's side rather than a short file that reads as complete. That
        is the silence `docs/decisions.md` refuses for an oversized upload,
        answered on the export side.

        Its own client, because the shared one re-raises a server exception
        instead of handing back the bytes that reached the wire.
        """
        library_mode(db)
        self.a_shelf(db, admin, small_pages * 2)
        written = marc._record_element
        calls = {"n": 0}

        def failing(*args):
            calls["n"] += 1
            if calls["n"] > small_pages:
                raise RuntimeError("the writer gave out")
            return written(*args)

        monkeypatch.setattr(marc, "_record_element", failing)

        with TestClient(main.app, raise_server_exceptions=False) as client:
            res = self.export(client, admin["headers"])

        # The records that did reach the wire, and no closing tag: an empty
        # body would fail to parse too and would say nothing about truncation.
        assert res.text.count("<record>") == small_pages
        assert "</collection>" not in res.text
        with pytest.raises(ElementTree.ParseError):
            ElementTree.fromstring(res.content)

    @pytest.mark.answers_500(raises=(RuntimeError,))
    def test_a_failure_before_the_first_page_is_also_a_200(self, admin, db, monkeypatch, small_pages):
        """The half of that property a failure on page two does not reach.

        The opening tag is yielded before the walk is touched, so the status
        line is already sent when the first query runs. There is no page to be
        part of the way through: a database error on the very first one
        answers 200 with a `<collection>` and nothing else, where before this
        change it was a clean 500. Pinned rather than reasoned, because it is
        the part of the trade that is easiest to assume away.
        """
        library_mode(db)
        self.a_shelf(db, admin, small_pages)

        def refusing(*_args, **_kwargs):
            raise RuntimeError("the shelf could not be read")
            # Unreachable, and it is what makes this a generator function
            # rather than one that raises when it is called. The route has to
            # get its walk and fail on the first `next`, which is where a
            # failing query lands: a call that raised would be a 500 and would
            # prove the opposite of what this test is for. Not a
            # `# pragma: no cover`, which this tree treats as giving up on
            # covering a line rather than as saying why one cannot run.
            yield

        monkeypatch.setattr("routers.books._marcxml_pages", refusing)

        with TestClient(main.app, raise_server_exceptions=False) as client:
            res = self.export(client, admin["headers"])

        assert res.status_code == 200
        # The opening tag **present**, first: without it every assertion below
        # passes on an empty body, and an empty body is what a `stream` that
        # pulled the first page before yielding the wrapper would produce,
        # which is the arrangement this test exists to say is not the one.
        assert "<collection" in res.text
        assert "<record>" not in res.text
        assert "</collection>" not in res.text
        with pytest.raises(ElementTree.ParseError):
            ElementTree.fromstring(res.content)

    def test_a_shelf_smaller_than_a_page_is_still_one_document(
        self, client, admin, db, make_book, small_pages
    ):
        """The wrapper is no longer serialised from a `<collection>` element,
        so what it produces is re-derived from `ElementTree` here rather than
        described in a comment."""
        library_mode(db)
        make_book(admin["headers"], title="Stoner")

        res = self.export(client, admin["headers"])

        probe = ElementTree.tostring(ElementTree.Element("probe"), encoding="unicode", xml_declaration=True)
        assert res.text.startswith(probe[: probe.index("<probe")])
        # Parsed from bytes: `ElementTree` refuses a `str` carrying an encoding
        # declaration, which is the declaration asserted one line above.
        assert ElementTree.fromstring(res.content).tag == f"{{{MARCXML}}}collection"


class TestThePageSizeThatBoundsTheExport:
    """What one page weighs at the widest a write through the API can produce.

    This is what says whether `EXPORT_PAGE_RECORDS` is a page or the whole
    shelf arriving under another name.
    `tests/test_sru.py::TestTheCostOfTheWidestLegalResponseIsBounded` does the
    same job for the unauthenticated door and is **not** built the same way,
    which is worth saying because the difference runs against this class.
    **It derives its columns by rendering a record full of sentinels; this one
    retypes its seven.** So a column the writer starts emitting joins that
    fixture on its own and does not join this one, and this class has no arm
    that would say so. Porting the derivation is a change to a file the export
    door trio is live in rather than a small fix, so it is stated here rather
    than taken.

    **It also stores its page where this one does not**, so it meets a
    uniqueness this fixture never meets and prices the serial that costs.

    **Widest is two questions and this class exists because the second one was
    missed twice.** The first is how wide a field may be, which is a
    `max_length`, read here off its declaration rather than retyped, the way
    `importing.within_bounds` reads every column it checks. The fill character
    is the other half of that question: a `max_length` counts characters and a
    page counts bytes, and `ElementTree` writes `&` as five of them.

    **The second is how many fields a record has, and no length answers it.**
    `700` repeats once per credited name, `marc._credited_names` splits
    `author` on commas, and nothing bounds the count inside
    `AUTHOR_LINE_MAX`, so the same 500 characters is one name or 250 of them
    and each extra one costs its scaffolding rather than its bytes. A fixture
    with one long name produces the fewest `700` fields there can be, which is
    none, and the real worst case is 27% over it.

    **The line this fixture draws is what a write through the API can produce,
    and it is drawn once.** `language`, `year`, `page_count` and
    `series_index` are validated for shape as well as length, so filling them
    would measure a record the API refuses; they carry a real value.
    Everything bounded only by length is filled.

    **What a restore can produce is wider, and it is outside that line on
    purpose.** `backup.py` inserts through Core, so `@validates` never fires
    and no schema bound applies: a restored archive can hold a description
    past `DESCRIPTION_MAX`, an `isbn` of any 20 characters, and more than
    `MAX_CLASSIFICATIONS_PER_BOOK` rows on one book. Measured, 32
    classification rows on the otherwise widest record is 144,155 bytes, a
    page of 13.75 MiB, past the ceiling below. None of it is built in here,
    because a restore beats any number this class could name and the ceiling
    is a claim about the writer's shape rather than a platform limit.
    `models.py` records a 3,000,256 byte description that arrived that way.

    **`isbn` is the one filled field that crosses the line**, and it is
    deliberate: it costs 87 bytes of the widest record, it is the cheapest
    demonstration that the two rules differ, and leaving it short would make
    the ceiling read as if the restore path had been forgotten.

    Driven against the writer, and the Books are never saved: bytes per record
    is the writer's property alone, and a page of rows through the API would
    be measuring the fixtures.

    **Each record here holds no item, and that is a limit rather than the worst
    case.** A record carries an `852` and an `876` for each item of its
    instance the requester sees, and nothing bounds how many copies one title
    has, so no fixture is the widest record. This figure is the description's
    shape; `TestTheExportIsOneRecordPerInstance` holds the holdings'.
    """

    #: What a full page of the widest records weighs, to the byte.
    #:
    #: 127,379 bytes for one such record and 103 for the wrapper. **A tripwire
    #: on the record's shape and not a platform limit**: nothing enforces it at
    #: runtime and no deployment was measured against it.
    #:
    #: **Named for what it is rather than for a ceiling, because after the
    #: repair below it is not one.** It refuses a page that is **different**,
    #: not a page that is large, and nothing here refuses a page of any size
    #: at all. The class is still called what `marc.EXPORT_PAGE_RECORDS`
    #: points at, so the name stays and this says what it means.
    #:
    #: **No headroom, and the assertion is equality, because the headroom was
    #: the defect.** This was twelve mebibytes against the same measured page,
    #: 2,372,109 bytes of slack, and the docstring above claimed the arm fails
    #: when a field is added to the writer or given a wider bound. Measured, it
    #: failed on neither: a `500 $a` carrying the subtitle, and `SUBTITLE_MAX`
    #: widened tenfold, both left it green, because a hundred records of the
    #: extra width fit inside the slack. A bound with slack in it is a number
    #: nobody can re-derive, which is `docs/decisions.md` §The envelope's
    #: ceiling is derived from the two routes that can fill it, applied here.
    #:
    #: **And equality records what slack used to hide, which is a passenger
    #: rather than a measurement.** These Books are never saved, so `book.id`
    #: is `None` and `001` carries the four characters `None` in every record:
    #: 400 of the bytes below. Correcting that would read as a regression
    #: here, so it is named rather than left for somebody to discover through
    #: this arm. It is the **second** difference from the SRU page's own
    #: figure, which stores its rows; the serial is the first.
    PAGE_BYTES = 12_738_003

    #: The fills, and what each is here to show. `w` is the number a careless
    #: version of this class would have taken; `&` is what escaping does to the
    #: same declared maximum.
    FILLS = ("w", "ä", "&")

    #: The most credited names `AUTHOR_LINE_MAX` characters can hold, as
    #: `x,x,x,...`: one character a name and one separator.
    MOST_CREDITS = AUTHOR_LINE_MAX // 2

    #: Every MARC field the widest record carries, by tag.
    #:
    #: **The byte figure above cannot name a field and this can**, for a
    #: field **the widest record renders**. Read off the rendered document
    #: rather than off the writer's source, so how the value was reached does
    #: not matter.
    #:
    #: **What it does not reach**, because every arm here reads one record: a
    #: field fed by a relation this fixture leaves empty renders nothing,
    #: moves no bytes and is named by nothing in this class. Measured on the
    #: SRU twin, a `590` fed from `book.tags` reddens neither class.
    #:
    #: **A set, so a field repeating an existing tag does not change it**, and
    #: neither does a widened bound: both move the figure above and are named
    #: by no arm. The credited names arm below is the one shape of repetition
    #: that is covered.
    FIELD_TAGS = (
        "001",
        "020",
        "041",
        "100",
        "245",
        "264",
        "300",
        "520",
        "650",
        "700",
        "856",
    )

    def widest_book(self, fill: str, credits: int = 1, links: bool = True) -> Book:
        """Every length bounded field at its maximum, and `credits` names.

        `credits` is separate from the fill because the two answer the two
        questions this class is about, and a fixture that could not vary them
        apart is the one that missed the second.

        **Two values, and a third is refused rather than clamped.** The author
        column is at its declared maximum at either end, 500 characters as one
        name or as 250 of them, and nothing in between is: `x,` repeated three
        times is six characters, so a fixture asked for three credits would
        quietly measure a narrow record while reading as a wide one.
        """
        if credits not in (1, self.MOST_CREDITS):
            raise ValueError(
                f"credits is 1 or {self.MOST_CREDITS}: those are the two that "
                "fill AUTHOR_LINE_MAX, and anything between them measures a "
                "record narrower than this fixture claims to build"
            )
        author = fill * AUTHOR_LINE_MAX if credits == 1 else (fill + ",") * self.MOST_CREDITS
        book = Book(
            title=fill * TITLE_MAX,
            subtitle=fill * SUBTITLE_MAX,
            author=author,
            publisher=fill * PUBLISHER_MAX,
            year=1974,
            language="de",
            page_count=412,
            isbn=fill * ISBN_MAX,
            description=fill * DESCRIPTION_MAX,
            series_name=fill * SERIES_NAME_MAX,
            series_index=1.0,
        )
        book.classifications = [
            Classification(
                scheme="gnd",
                number=fill * CLASSIFICATION_NUMBER_MAX,
                label=fill * CLASSIFICATION_LABEL_MAX,
            )
            for _ in range(MAX_CLASSIFICATIONS_PER_BOOK)
        ]
        book.online_links = widest_links(fill) if links else []
        return book

    def page_bytes(self, fill: str, credits: int = 1, links: bool = True) -> int:
        page = [self.widest_book(fill, credits, links) for _ in range(marc.EXPORT_PAGE_RECORDS)]
        written = "".join(marc.stream([[marc.InstanceRecord(book, book.id) for book in page]]))
        assert written.count("<record>") == marc.EXPORT_PAGE_RECORDS
        return len(written.encode())

    def test_a_full_page_of_the_widest_records_is_what_the_constant_says(self):
        """The assertion is on the finished page, which is not the peak.

        Building it holds every record's string and the joined result at once,
        so the peak is a multiple of this figure. The route
        level table at `marc.EXPORT_PAGE_RECORDS` is a typical page rather
        than this one, so it is the shelf independence it demonstrates and not
        the worst case. What this number bounds is the record's shape.

        **Equality rather than an inequality**: see `PAGE_BYTES`, which carries
        what the inequality cost and what the equality now records.

        **This arm cannot say what changed**, because it is one number against
        another, so its message does not instruct a repair it has no way to
        know is the right one."""
        measured = self.page_bytes("&", self.MOST_CREDITS)
        assert measured == self.PAGE_BYTES, (
            f"a full page weighs {measured} bytes against the "
            f"{self.PAGE_BYTES} this figure was measured at, a change of "
            f"{measured - self.PAGE_BYTES}. What moved is not in this number: "
            "the table at `marc.EXPORT_PAGE_RECORDS` is what the figure feeds, "
            "and the two arms below separate a width from a field count."
        )

    def test_the_record_carries_the_fields_this_page_was_measured_over(self):
        """The arm that names a field the widest record renders.

        Read off the rendered document rather than off the writer's source, so
        how the value was reached does not matter. **What it reaches is one
        record**, so a field fed by a relation this fixture leaves empty
        renders nothing and is named by nothing here; the constant's own
        comment has that and the measurement behind it. For
        `classifications`, the one relation the fixture populates, a field is
        named.
        """
        record = marc.record_element(self.widest_book("&", self.MOST_CREDITS))
        # The walrus is what narrows `Element.get` from `str | None` for the
        # type checker; a truthiness filter in the comprehension does not.
        tags = {tag for field in record if (tag := field.get("tag")) is not None}
        assert tags == set(self.FIELD_TAGS), (
            "the widest record's fields are not the ones this page was "
            f"measured over. Gained {sorted(tags - set(self.FIELD_TAGS))}, "
            f"lost {sorted(set(self.FIELD_TAGS) - tags)}."
        )

    def test_the_fill_character_is_part_of_what_decides_the_page(self):
        """The first of the two questions: a `max_length` is characters.

        **Without the links.** Their URLs are bounded in written bytes, so a URL
        weighs the same in every fill and only dilutes the ratio this arm is
        about, which is the one `max_length` columns owe.
        """
        one_byte, two_byte, escaped = (self.page_bytes(fill, links=False) for fill in self.FILLS)

        assert one_byte < two_byte < escaped
        assert escaped > 4 * one_byte

    #: What one extra credited name costs a record, **net**.
    #:
    #: The `700` datafield and its two subfields are 114 bytes; the same name
    #: leaving `100` takes that field from the whole 500 character fill down
    #: to one, so the record gains 109. Measured at the widest fill. 100 is
    #: the conservative figure the assertion uses, and neither number moves
    #: when another field's bound does, which is the point of asserting the
    #: difference rather than a ratio.
    SCAFFOLDING_PER_CREDIT = 100

    def test_the_number_of_credited_names_is_the_other_half(self):
        """The second question, and the one a fixture of one long name cannot
        see: same column, same declared length, more fields.

        **Asserted as the difference the names are responsible for, not as a
        ratio.** A ratio has the one name page underneath it, and that page
        grows with every other bound in the record, so the ratio falls as the
        description widens and the test fails with nothing wrong: measured,
        the margin is gone by `DESCRIPTION_MAX` 13,200. The scaffolding a
        `700` field costs does not move when another field does.
        """
        one_name = self.page_bytes("&")
        many_names = self.page_bytes("&", self.MOST_CREDITS)

        extra_names = self.MOST_CREDITS - 1
        assert many_names - one_name > (marc.EXPORT_PAGE_RECORDS * extra_names * self.SCAFFOLDING_PER_CREDIT)


class TestNoProductionModuleWritesAWholeCollection:
    """`marc.write` materialises a document, so no route may reach for it.

    That is how this ticket's defect was written: the export called it with a
    shelf nothing bounded. The docstring on `write` says so and a docstring
    stops nobody, so the rule is parsed rather than stated. `marc.stream` is
    what a route wants.

    **The corpus is `corpus.application_modules`** and not a walk of this
    module's own. Two private walks went wrong before it, in two ways: one
    spelled `"tests" not in path.parts and ".venv" not in path.parts` missed
    the cache the pipeline builds under `backend/`, and one asked absolutely
    returned nothing at all from a checkout under a directory called `tests`.
    Both are this repository's standing rule about enumerating the spellings of
    something derivable, and importing the walk is how a rule stops writing its
    own.

    **What it catches is a call to `write` and not the property behind it.**
    Both names a module member can have, the attribute on the imported module
    and the bare name an `import from` binds, read off the parse so that a
    mention in prose is not a finding. It does not catch `import marc as m`,
    `getattr`, or a route joining `marc.stream` into one string itself. The
    property, that this route holds no whole document, is pinned behaviourally
    by `TestTheExportIsPagedRatherThanWhole` instead.
    """

    #: The one module the rule cannot apply to, by resolved path rather than by
    #: basename: a later `routers/marc.py` would otherwise be exempt too.
    THE_WRITER = Path(marc.__file__).resolve()

    def production_modules(self, root: Path | None = None) -> list[Path]:
        """Every module the rule applies to: the app, minus the writer itself."""
        sources = application_modules(root) if root is not None else application_modules()
        return [path for path in sources if path.resolve() != self.THE_WRITER]

    def calls_to_write(self, root: Path | None = None) -> list[str]:
        offenders: list[str] = []
        for path in self.production_modules(root):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            bound = {
                alias.asname or alias.name
                for node in ast.walk(tree)
                if isinstance(node, ast.ImportFrom) and node.module == "marc"
                for alias in node.names
                if alias.name == "write"
            }
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                called = node.func
                if (
                    isinstance(called, ast.Attribute)
                    and called.attr == "write"
                    and isinstance(called.value, ast.Name)
                    and called.value.id == "marc"
                ) or (isinstance(called, ast.Name) and called.id in bound):
                    offenders.append(f"{path.name}:{node.lineno}")
        return offenders

    def test_it_reads_the_modules_it_is_meant_to(self):
        """A walk that stopped matching would report nothing, forever."""
        names = {path.name for path in self.production_modules()}
        assert {"sru.py", "shelf.py", "books.py"} <= names
        assert "test_imports_marc.py" not in names
        # **The exemption is live rather than dead.** Asserting the writer is
        # absent from the filtered list only restates the filter. What can go
        # wrong is the walk ceasing to return it, and then the exemption
        # quietly guards nothing and this test still passes.
        assert self.THE_WRITER in {path.resolve() for path in application_modules()}

    def test_a_planted_call_is_reported_in_both_spellings(self, tmp_path):
        """The detector, driven against a tree built for it.

        A rule asserted only against this checkout is a rule nobody has watched
        fail, which `tests/test_marc.py` records paying for: three single anchor
        mutations left every test in its class green while the rule reported
        nothing. So the corpus takes a root and this plants both spellings in
        one.
        """
        (tmp_path / "attribute_form.py").write_text(
            "import marc\n\n\ndef go(books):\n    return marc.write(books)\n"
        )
        (tmp_path / "import_form.py").write_text(
            "from marc import write\n\n\ndef go(books):\n    return write(books)\n"
        )
        (tmp_path / "innocent.py").write_text(
            "import marc\n\n\ndef go(pages):\n    return marc.stream(pages)\n"
        )

        reported = self.calls_to_write(tmp_path)

        assert sorted(reported) == ["attribute_form.py:5", "import_form.py:5"]

    def test_nothing_outside_marc_py_calls_write(self):
        offenders = self.calls_to_write()
        assert not offenders, (
            "marc.write materialises the whole document and no production "
            f"module may call it; use marc.stream: {offenders}"
        )


class TestTheImport:
    def test_it_creates_the_records_the_catalogue_does_not_hold(self, client, admin, db):
        library_mode(db)

        res = upload(
            client,
            admin["headers"],
            collection(a_marc_book("Stoner", "John Williams", "9780099561545")),
        )

        assert res.status_code == 200, res.text
        assert res.json()["created"] == 1
        book = db.query(Book).join(Book.instance).filter(Book.title == "Stoner").one()
        assert (book.author, book.isbn) == ("John Williams", "9780099561545")

    def test_a_created_book_arrives_unconfirmed(self, client, admin, db):
        """Another institution's record says that institution holds the book."""
        library_mode(db)
        upload(client, admin["headers"], collection(a_marc_book("Stoner")))

        assert db.query(Book).join(Book.instance).filter(Book.title == "Stoner").one().ownership == "unknown"

    def test_it_writes_the_classifications_a_cataloguer_would_have_retyped(self, client, admin, db):
        library_mode(db)

        upload(
            client,
            admin["headers"],
            collection(
                record(
                    field("245", ("a", "Stoner")),
                    field("082", ("a", "813.54")),
                    field("650", ("a", "Schatz"), ("0", "(DE-588)4203576-4")),
                )
            ),
        )

        book = db.query(Book).join(Book.instance).filter(Book.title == "Stoner").one()
        assert sorted((c.scheme, c.number) for c in book.classifications) == [
            ("ddc", "813.54"),
            ("gnd", "4203576-4"),
        ]

    def test_a_heading_the_local_lcsh_copy_confirms_is_written_as_lcsh(self, client, admin, db):
        """Option AC on an OENB record from a medical library: indicator `0`
        counts because the loaded LCSH copy holds `Toxicology`."""
        library_mode(db)
        lcsh = Entry(
            id="http://id.loc.gov/authorities/subjects/sh1", scheme="lcsh", subject="Toxicology", synonyms=()
        )
        vocabulary_copy.load(db, "lcsh", iter([lcsh]), datetime(2026, 11, 20), None)

        upload(
            client,
            admin["headers"],
            collection(
                record(
                    field("040", ("a", "UBG")),
                    field("245", ("a", "Gifte")),
                    field("650", ("a", "Toxicology")).replace('ind2=" "', 'ind2="0"'),
                )
            ),
        )

        book = db.query(Book).join(Book.instance).filter(Book.title == "Gifte").one()
        assert [(c.scheme, c.number) for c in book.classifications] == [("lcsh", "Toxicology")]

    def test_nothing_personal_is_written(self, client, admin, db):
        """A catalogue record carries no reading history, so `MarcImport` never
        touches a `user_books` row and the count comes back zero for that reason
        rather than because nothing needed changing."""
        library_mode(db)
        res = upload(client, admin["headers"], collection(a_marc_book("Stoner")))
        assert res.json()["statuses_updated"] == 0

    def test_a_record_with_no_title_is_reported_and_the_rest_complete(self, client, admin, db):
        """The ticket's third user story, through the route."""
        library_mode(db)

        res = upload(
            client,
            admin["headers"],
            collection(
                record(field("020", ("a", "9780099561545"))),
                a_marc_book("Kept"),
            ),
        )

        assert res.json()["created"] == 1
        assert res.json()["skipped"] == 1

    def test_create_missing_off_reports_what_it_did_not_add(self, client, admin, db):
        library_mode(db)

        res = upload(
            client,
            admin["headers"],
            collection(a_marc_book("Stoner")),
            create_missing=False,
        )

        assert res.json()["unmatched_titles"] == ["Stoner"]
        assert res.json()["created"] == 0
        assert db.query(Book).join(Book.instance).filter(Book.title == "Stoner").count() == 0

    def test_a_file_that_is_not_marc_is_a_400_with_a_reason(self, client, admin, db):
        """ "0 books imported" tells somebody who picked the wrong file
        nothing."""
        library_mode(db)
        res = upload(client, admin["headers"], b"Title,Author\nStoner,John Williams\n")
        assert res.status_code == 400
        assert "neither MARCXML nor ISO 2709" in res.json()["detail"]

    def test_an_empty_file_is_refused(self, client, admin, db):
        library_mode(db)
        assert upload(client, admin["headers"], b"").status_code == 400


@pytest.fixture
def converter(monkeypatch: pytest.MonkeyPatch) -> TitleConverter:
    """The converter every ISO 2709 upload in the test goes through, in place of libyaz."""
    fake = TitleConverter()
    monkeypatch.setattr(iso2709, "_default_converter", lambda: fake)
    return fake


class TestAnIso2709Upload:
    def test_it_is_previewed(self, client, admin, db, converter):
        library_mode(db)
        res = upload(
            client,
            admin["headers"],
            iso_record(title=b"Stoner") + iso_record(title=b"Butcher's Crossing"),
            path="/api/imports/marc/preview",
        )
        assert res.status_code == 200, res.text
        assert (res.json()["total_records"], res.json()["readable"]) == (2, 2)
        assert db.query(Book).count() == 0

    def test_it_is_imported(self, client, admin, db, converter):
        library_mode(db)
        res = upload(client, admin["headers"], iso_record(title=b"Stoner"))
        assert res.status_code == 200, res.text
        assert db.query(Book).join(Book.instance).filter(Book.title == "Stoner").count() == 1

    def test_the_charset_asked_for_reads_every_record(self, client, admin, db, converter):
        library_mode(db)
        res = upload(client, admin["headers"], iso_record(), path="/api/imports/marc/preview", charset="utf8")
        assert res.status_code == 200, res.text
        assert converter.charsets == [RecordCharset.UTF8]

    def test_a_charset_that_is_not_one_is_a_422(self, client, admin, db, converter):
        library_mode(db)
        res = upload(
            client, admin["headers"], iso_record(), path="/api/imports/marc/preview", charset="latin1"
        )
        assert res.status_code == 422


def link_field(url: str, text: str | None = None, ind2: str = " ") -> str:
    inner = f'<subfield code="u">{url}</subfield>'
    if text:
        inner += f'<subfield code="y">{text}</subfield>'
    return f'<datafield tag="856" ind1="4" ind2="{ind2}">{inner}</datafield>'


class TestAnOnlineLinkIsKeptOnTheBook:
    """MARC 856 on import becomes a link on the Book (owner's ruling, 2026-10-15)."""

    def test_the_link_is_served_on_the_book(self, client, admin, db):
        library_mode(db)
        upload(
            client,
            admin["headers"],
            collection(
                record(field("245", ("a", "Stoner")), link_field("https://a.example/x", "Volltext", "0"))
            ),
        )
        book = db.query(Book).join(Book.instance).filter(Book.title == "Stoner").one()

        res = client.get(f"/api/books/{book.id}", headers=admin["headers"])

        [served] = res.json()["online_links"]
        assert served == {
            "id": book.online_links[0].id,
            "url": "https://a.example/x",
            "label": "Volltext",
            "relation": "resource",
        }

    def test_a_matched_book_gains_a_link_it_lacked_and_no_repeat(self, client, admin, db):
        library_mode(db)
        first = record(field("245", ("a", "Stoner")), link_field("https://a.example/x"))
        second = record(
            field("245", ("a", "Stoner")),
            link_field("https://a.example/x"),
            link_field("https://b.example/y"),
        )

        upload(client, admin["headers"], collection(first))
        upload(client, admin["headers"], collection(second))

        book = db.query(Book).join(Book.instance).filter(Book.title == "Stoner").one()
        assert [link.url for link in book.online_links] == [
            "https://a.example/x",
            "https://b.example/y",
        ]

    def test_a_record_past_the_cap_keeps_the_first_eight(self, client, admin, db):
        library_mode(db)
        urls = [f"https://a{n}.example/" for n in range(MAX_ONLINE_LINKS_PER_BOOK + 2)]
        upload(
            client,
            admin["headers"],
            collection(record(field("245", ("a", "Stoner")), *(link_field(url) for url in urls))),
        )

        book = db.query(Book).join(Book.instance).filter(Book.title == "Stoner").one()
        assert [link.url for link in book.online_links] == urls[:MAX_ONLINE_LINKS_PER_BOOK]

    def test_the_export_writes_the_stored_link_back(self, client, admin, db):
        library_mode(db)
        upload(
            client,
            admin["headers"],
            collection(record(field("245", ("a", "Stoner")), link_field("https://a.example/x"))),
        )

        exported = client.get(
            "/api/books/export", params={"format": "marcxml"}, headers=admin["headers"]
        ).text

        assert marc.read(exported.encode("utf-8")).links[0][0].url == "https://a.example/x"


class TestImportingTwiceDoesNotDoubleTheCatalogue:
    """The ticket's fourth user story, and the reason the preview reports
    `already_held`."""

    def test_the_same_file_twice_creates_nothing_the_second_time(self, client, admin, db):
        library_mode(db)
        payload = collection(a_marc_book("Stoner", "John Williams", "9780099561545"))

        first = upload(client, admin["headers"], payload).json()
        second = upload(client, admin["headers"], payload).json()

        assert (first["created"], first["matched"]) == (1, 0)
        assert (second["created"], second["matched"]) == (0, 1)
        assert db.query(Book).join(Book.instance).filter(Book.title == "Stoner").count() == 1

    def test_one_file_naming_the_same_work_twice_creates_it_once(self, client, admin, db):
        """A freshly created Book has to be findable by later records of the
        same file, or the second one raises on the ISBN index and takes the
        whole transfer with it."""
        library_mode(db)
        one = a_marc_book("Stoner", "John Williams", "9780099561545")

        res = upload(client, admin["headers"], collection(one, one))

        assert res.status_code == 200, res.text
        assert db.query(Book).join(Book.instance).filter(Book.title == "Stoner").count() == 1

    def test_a_record_matching_on_author_and_title_is_not_created_again(self, client, admin, db, make_book):
        """No ISBN on either side, so the match is the identity key."""
        library_mode(db)
        make_book(admin["headers"], title="The Stoner", author="John Williams")

        res = upload(client, admin["headers"], collection(a_marc_book("Stoner", "John Williams")))

        assert res.json()["matched"] == 1
        assert db.query(Book).count() == 1

    def test_the_same_title_by_a_different_author_is_a_different_book(self, client, admin, db, make_book):
        """**The reason matching is not on title alone.** Every library holds
        more than one *Selected poems*, and folding them is discovered months
        later with no record of what was lost."""
        library_mode(db)
        make_book(admin["headers"], title="Selected poems", author="Sylvia Plath")

        res = upload(
            client,
            admin["headers"],
            collection(a_marc_book("Selected poems", "Ted Hughes")),
        )

        assert res.json()["created"] == 1
        assert db.query(Book).count() == 2

    def test_a_matched_book_gains_the_fields_it_lacked_and_keeps_the_ones_it_had(
        self, client, admin, db, make_book
    ):
        library_mode(db)
        make_book(admin["headers"], title="Stoner", author="John Williams", publisher="Vintage")

        upload(
            client,
            admin["headers"],
            collection(
                record(
                    field("245", ("a", "Stoner")),
                    field("100", ("a", "John Williams")),
                    field("264", ("b", "NYRB"), ("c", "1965")),
                    field("300", ("a", "288 pages")),
                )
            ),
        )

        book = db.query(Book).join(Book.instance).filter(Book.title == "Stoner").one()
        assert book.publisher == "Vintage"
        assert (book.year, book.page_count) == (1965, 288)


class TestThePreview:
    def test_it_writes_nothing(self, client, admin, db):
        library_mode(db)

        res = upload(
            client,
            admin["headers"],
            collection(a_marc_book("Stoner")),
            path="/api/imports/marc/preview",
        )

        assert res.status_code == 200, res.text
        assert db.query(Book).count() == 0

    def test_it_counts_what_is_already_held_before_anything_is_written(self, client, admin, db, make_book):
        """The question this endpoint exists for: will importing this double my
        catalogue."""
        library_mode(db)
        make_book(admin["headers"], title="Stoner", author="John Williams")

        res = upload(
            client,
            admin["headers"],
            collection(a_marc_book("Stoner", "John Williams"), a_marc_book("New Book")),
            path="/api/imports/marc/preview",
        )

        body = res.json()
        assert (body["total_records"], body["readable"], body["already_held"]) == (2, 2, 1)

    def test_it_shows_the_classifications_so_a_bad_082_is_visible_first(self, client, admin, db):
        library_mode(db)

        res = upload(
            client,
            admin["headers"],
            collection(record(field("245", ("a", "Stoner")), field("082", ("a", "813.54")))),
            path="/api/imports/marc/preview",
        )

        assert res.json()["rows"][0]["classifications"] == ["ddc:813.54"]


class TestTheRoundTripThroughTheApi:
    def test_a_book_exported_and_imported_into_an_empty_catalogue_comes_back(
        self, client, admin, member, db, make_book
    ):
        """The ticket's first testing decision, end to end: export a Book,
        import it, compare the Book.

        Imported as a **different member**, which is what makes it a transfer
        rather than a no-op: the same account would match its own book on the
        ISBN and create nothing.
        """
        library_mode(db)
        make_book(
            admin["headers"],
            title="Stoner",
            author="John Williams",
            isbn="9780099561545",
            publisher="Vintage",
            year=1965,
        )
        exported = client.get(
            "/api/books/export", params={"format": "marcxml"}, headers=admin["headers"]
        ).text

        # The original is removed, so what comes back is built from the file
        # rather than found.
        db.query(Book).delete()
        db.commit()

        res = upload(client, member["headers"], exported.encode("utf-8"))

        assert res.json()["created"] == 1
        book = db.query(Book).one()
        assert (book.title, book.author, book.isbn, book.publisher, book.year) == (
            "Stoner",
            "John Williams",
            "9780099561545",
            "Vintage",
            1965,
        )

    def test_a_contents_note_comes_back_through_export_and_import(self, client, admin, member, db, make_book):
        library_mode(db)
        make_book(admin["headers"], title="Erzählungen", contents_note="Die Verwandlung ; Ein Landarzt")
        params = {"format": "marcxml"}
        exported = client.get("/api/books/export", params=params, headers=admin["headers"]).text
        db.query(Book).delete()
        db.commit()

        upload(client, member["headers"], exported.encode("utf-8"))

        book_id = db.query(Book).one().id
        res = client.get(f"/api/books/{book_id}", headers=member["headers"])
        assert res.json()["contents_note"] == "Die Verwandlung ; Ein Landarzt"


class TestWhatAnUploadedRecordMayStore:
    """The bounds every other writer of these columns applies, applied here.

    `POST /api/books` refuses an over-long value with a 422 and the CSV importer
    truncates it. This path had neither, and the cost was measured rather than
    imagined: one 3.7 MB upload of a single record stored a 3,000,000 character
    title into a `String(500)` column, and `GET /api/books` then answered with
    3.8 MB. SQLite does not enforce a `VARCHAR` length, so nothing failed.
    """

    def test_an_over_long_title_is_cut_to_the_column(self, client, admin, db):
        library_mode(db)

        upload(client, admin["headers"], collection(a_marc_book("T" * 600)))

        assert len(db.query(Book).one().title) == 500

    def test_an_over_long_author_and_publisher_are_cut_too(self, client, admin, db):
        """Not the title alone. A guard proved on one field and trusted for the
        fields beside it is the shape this repository keeps finding."""
        library_mode(db)

        upload(
            client,
            admin["headers"],
            collection(
                record(
                    field("245", ("a", "Stoner")),
                    field("100", ("a", "A" * 600)),
                    field("264", ("b", "P" * 400), ("c", "1965")),
                )
            ),
        )

        book = db.query(Book).one()
        assert (len(book.author), len(book.publisher)) == (500, 255)

    def test_an_open_ended_marc_date_is_stored_as_no_date(self, client, admin, db):
        """`9999` is MARC's own date for a continuing resource and
        `POST /api/books` bounds `year` at 2200. Dropped rather than clamped:
        storing 2200 would assert a date nobody supplied."""
        library_mode(db)

        upload(
            client,
            admin["headers"],
            collection(record(field("245", ("a", "Stoner")), field("264", ("c", "9999")))),
        )

        assert db.query(Book).one().year is None

    def test_a_series_number_past_the_ceiling_is_dropped(self, client, admin, db):
        """**This is the one that takes the container down, not just the row.**
        `series_index` is `le=1000` on every API path. A ten character `245 $n`
        stores `1e9`, and `GET /api/books/series` then computes
        `set(range(1, max(held) + 1))`, which at a measured 70.5 bytes and 0.624
        seconds per million elements is roughly 70 GB and ten minutes, again on
        every request until the row is found."""
        library_mode(db)

        upload(
            client,
            admin["headers"],
            collection(
                record(
                    field("245", ("a", "Harry Potter"), ("n", "1000000000"), ("p", "The Stone")),
                )
            ),
        )

        book = db.query(Book).one()
        assert book.series_index is None
        # The series view still answers, which is the property the bound exists
        # for rather than the stored value.
        assert client.get("/api/books/series", headers=admin["headers"]).status_code == 200

    def test_a_matched_book_takes_a_bounded_value_too(self, client, admin, db, make_book):
        """The gap filler writes the same columns from the same record."""
        library_mode(db)
        make_book(admin["headers"], title="Stoner", author="John Williams")

        upload(
            client,
            admin["headers"],
            collection(
                record(
                    field("245", ("a", "Stoner")),
                    field("100", ("a", "John Williams")),
                    field("264", ("b", "P" * 400), ("c", "1965")),
                )
            ),
        )

        assert len(db.query(Book).one().publisher) == 255


class TestTruncationDoesNotBreakMatching:
    """**The bound and the idempotence have to agree, and at first they did
    not.**

    The identity key is built from a title and an author, the column holds the
    truncated value, and the index is keyed on what is stored. Bounding after
    matching meant a record with a 600 character title never matched itself:
    importing the same file twice created the Book twice and the preview
    reported nothing already held, which is the one number that screen exists
    for.
    """

    def test_an_over_long_record_imported_twice_is_one_book(self, client, admin, db):
        library_mode(db)
        payload = collection(a_marc_book("T" * 600, "A" * 600))

        first = upload(client, admin["headers"], payload).json()
        second = upload(client, admin["headers"], payload).json()

        assert (first["created"], first["matched"]) == (1, 0)
        assert (second["created"], second["matched"]) == (0, 1)
        assert db.query(Book).count() == 1

    def test_the_preview_sees_an_over_long_record_it_already_holds(self, client, admin, db):
        """`already_held` was 0 for exactly the records the bound acts on."""
        library_mode(db)
        payload = collection(a_marc_book("T" * 600, "A" * 600))
        upload(client, admin["headers"], payload)

        body = upload(client, admin["headers"], payload, path="/api/imports/marc/preview").json()

        assert body["already_held"] == 1

    def test_two_titles_agreeing_for_500_characters_merge_and_lose_an_isbn(self, client, admin, db):
        """The cost of matching on the truncated key, named rather than glossed.

        Two titles agreeing for 500 characters are byte identical in the column,
        so creating both would make two Books the duplicate finder flags as one.
        **What the merge costs is the second record's identifiers**, which is
        the half the first version of this test claimed the catalogue could not
        hold: `isbn`, `year` and `publisher` are columns, the two records differ in
        them, and `_fill_marc_gaps` fills only where the Book has nothing.

        Asserted rather than argued, so nobody has to take the docstring's word
        for what is dropped.
        """
        library_mode(db)

        res = upload(
            client,
            admin["headers"],
            collection(
                a_marc_book("X" * 500 + "AAA", "One Author", "9780099561545"),
                a_marc_book("X" * 500 + "BBB", "One Author", "9780345339683"),
            ),
        )

        assert (res.json()["created"], res.json()["matched"]) == (1, 1)
        assert db.query(Book).count() == 1
        # The first record's ISBN survives and the second's is nowhere.
        book = db.query(Book).one()
        assert book.isbn == "9780099561545"
        assert db.query(Book).join(Book.instance).filter(Book.isbn == "9780345339683").count() == 0

    def test_an_over_long_description_is_cut_to_the_bound(self, client, admin, db):
        """`description` had no bound on either path, so the importer honouring
        the API's contract stored it whole: measured, a 3,000,256 byte upload
        made `GET /api/books` answer with 3,203,366 bytes, and it is on the list
        payload so every page pays. `models.DESCRIPTION_MAX` closes it on
        `POST /api/books` too, which is where the absence really was."""
        library_mode(db)

        upload(
            client,
            admin["headers"],
            collection(record(field("245", ("a", "Stoner")), field("520", ("a", "D" * 20_000)))),
        )

        assert len(db.query(Book).one().description) == 10_000


class TestAMatchedBookNeverGainsAnIsbn:
    """The one column the gap filler must not write, and why.

    A record whose title and author match a Book the member can see is
    **matched**, whatever its ISBN. If `isbn` were in `_MARC_GAP_FIELDS` the
    filler would write a stranger's ISBN onto that Book on a title match
    alone, and every copy of its instance would carry it
    (`book_columns.WORK_IDENTITY`). The incoming ISBN is dropped instead,
    which is the cheaper loss.

    Nothing else would notice the tuple gaining one entry, which is the whole
    reason this exists.
    """

    def test_isbn_is_in_neither_tuple_the_writers_walk(self):
        from importing import _MARC_GAP_FIELDS, _MARC_RECORD_FIELDS

        assert "isbn" not in _MARC_GAP_FIELDS
        assert "isbn" not in _MARC_RECORD_FIELDS

    def test_the_gap_filter_drops_an_isbn_the_create_path_grew(self):
        """The arm above reads today's tuples, so it goes red only after the
        create path has already gained the name. This one asks the filter what
        it would do with one: `book_columns.WORK_DETAIL` holds neither `isbn`
        nor `title`, so the gap filler cannot inherit either however the
        importer's own tuple grows. A filter naming `title` alone returns the
        `isbn` here."""
        from importing import _gap_fields

        assert _gap_fields(("isbn", "title", "author", "publisher")) == (
            "author",
            "publisher",
        )

    def test_a_record_matching_on_title_keeps_its_isbn_out_of_the_catalogue(
        self, client, admin, member, db, make_book
    ):
        """The shape in full: the collision is never reached, so the transfer
        completes and the private book is untouched."""
        library_mode(db)
        make_book(admin["headers"], title="Hidden", isbn="9780099561545", is_private=True)
        make_book(member["headers"], title="Stoner", author="John Williams")

        res = upload(
            client,
            member["headers"],
            collection(a_marc_book("Stoner", "John Williams", "9780099561545")),
        )

        assert res.status_code == 200, res.text
        assert (res.json()["matched"], res.json()["created"]) == (1, 0)
        # The visible Book did not take the private one's ISBN, so nothing
        # collided and nothing was disclosed.
        assert db.query(Book).join(Book.instance).filter(Book.title == "Stoner").one().isbn is None
        assert db.query(Book).join(Book.instance).filter(Book.isbn == "9780099561545").count() == 1


class TestTheWholeFileBeingWrong:
    def test_a_declared_multi_byte_encoding_is_a_400_and_not_a_500(self, client, admin, db):
        """`ElementTree.fromstring` raises `ValueError` rather than
        `ParseError` for one of these, and a handler catching only the second
        answered 500 with a traceback on a 92 byte body."""
        library_mode(db)
        body = (
            f'<?xml version="1.0" encoding="EUC-JP"?><collection xmlns="{MARCXML}"><record/></collection>'
        ).encode("ascii")

        res = upload(client, admin["headers"], body)

        assert res.status_code == 400
        assert "multi-byte" in res.json()["detail"]

    def test_a_body_declaring_more_than_the_cap_never_reaches_the_parser(self, client, admin, db):
        """The ticket's "an oversized file aborts the read rather than being
        parsed", at the layer that can actually promise it: the body size
        middleware answers on the declared length, before Starlette spools a
        byte of it to disk."""
        library_mode(db)

        res = client.post(
            "/api/imports/marc",
            headers=admin["headers"] | {"content-length": str(50 * 1024 * 1024)},
            content=b"",
        )

        assert res.status_code == 413


class TestAHiddenHolderCountsAsNobody:
    """Owner, Q222: a record whose ISBN only a Book the member cannot see
    holds is created as their own, and the preview counts it as it counts a
    record nobody holds."""

    def test_the_preview_reads_as_for_an_isbn_nobody_holds(self, client, admin, member, db, make_book):
        library_mode(db)
        make_book(admin["headers"], title="Secret", isbn="9780099561545", is_private=True)

        def preview(isbn: str) -> dict:
            body = collection(a_marc_book("Something else", "An Author", isbn))
            res = upload(client, member["headers"], body, path="/api/imports/marc/preview")
            return {key: value for key, value in res.json().items() if key != "rows"}

        assert preview("9780099561545") == preview("9780441013593")
        assert "blocked" not in preview("9780099561545")

    def test_the_import_creates_it_and_names_nothing_of_the_hidden_one(
        self, client, admin, member, db, make_book
    ):
        library_mode(db)
        make_book(admin["headers"], title="Secret", isbn="9780099561545", is_private=True)

        res = upload(
            client,
            member["headers"],
            collection(a_marc_book("Something else", "An Author", "9780099561545")),
        )

        assert (res.json()["created"], res.json()["skipped"]) == (1, 0)
        assert "Secret" not in res.text


class TestOnlyALostRaceAsksForTheFileAgain:
    """A deadlock answers 409 "import the file again", because Postgres rolled
    the whole import back and a second send meets the catalogue the other side
    left. Another database error is not one a second send fixes. The deadlock
    itself is driven in `test_database_ceilings_on_a_real_server.py`."""

    @pytest.mark.answers_500(raises=(IntegrityError,))
    def test_a_unique_violation_is_not_answered_as_a_deadlock(self, client, admin, db, monkeypatch):
        library_mode(db)

        def violates(*args, **kwargs):
            raise postgres_shaped_error("NOT-A-DEADLOCK")

        monkeypatch.setattr(importing.MarcImport, "apply", violates)

        res = upload(client, admin["headers"], collection(a_marc_book("Stoner")))

        assert res.status_code == 500


class TestAMatchedBookDeletedMidImportAsksForTheFileAgain:
    """A merge can delete a Book the import's index matched, with no lock cycle
    between them, and the import then answers the deadlock's 409. Only a
    matched Book that is gone is answered so; any other error, a missing row
    included, is raised unchanged. The interleavings with a real merge are
    driven in `test_database_ceilings_on_a_real_server.py`."""

    def test_the_import_answers_409_and_keeps_nothing(self, client, admin, db, monkeypatch):
        """The import commits once, at its end, so the Book it created for the
        record before the vanished one is rolled back with the rest. The
        matched Book is the highest id, and the created one does not take it."""
        library_mode(db)
        owner = admin["user"]["id"]
        matched = Book(title="Small Gods", isbn="9780552152976", added_by_user_id=owner)
        db.add(matched)
        db.commit()
        matched_id = matched.id
        build = recognition.Index.build

        def build_then_delete(session, *args):
            index = build(session, *args)
            session.execute(delete(Book).where(Book.id == matched_id))
            session.commit()
            return index

        monkeypatch.setattr(recognition.Index, "build", build_then_delete)

        res = upload(
            client,
            admin["headers"],
            collection(a_marc_book("Mort"), a_marc_book("Small Gods", isbn="9780552152976")),
        )

        db.expire_all()
        assert res.status_code == 409
        assert db.query(Book).join(Book.instance).filter(Book.title == "Mort").count() == 0

    @pytest.mark.answers_500(raises=(NoResultFound,))
    def test_an_unrelated_missing_row_in_the_gap_fill_answers_500(self, client, admin, db, monkeypatch):
        """The matched Book is still present, so the missing row is not a race
        a second send would win."""
        library_mode(db)
        db.add(Book(title="Small Gods", isbn="9780552152976", added_by_user_id=admin["user"]["id"]))
        db.commit()

        def missing(*args):
            raise NoResultFound

        monkeypatch.setattr(importing, "_fill_marc_gaps", missing)

        res = upload(client, admin["headers"], collection(a_marc_book("Small Gods", isbn="9780552152976")))

        assert res.status_code == 500


class TestAFailureAfterARecordMatchedABookThisImportCreatedAnswers500:
    """A later record naming a Book this import created matches it, and the
    rollback after a failure takes that Book back. It was not on the shelf when
    the import began, so it is no vanished match, and a resend fails the same
    way: a 409 would ask for the file again on every send."""

    @pytest.mark.answers_500(raises=(IntegrityError,))
    def test_an_unrelated_failure_on_the_matching_record_answers_500(self, client, admin, db, monkeypatch):
        library_mode(db)

        def unrelated(*args):
            raise IntegrityError("planted", {}, Exception("planted"))

        monkeypatch.setattr(importing, "_fill_marc_gaps", unrelated)
        mort = a_marc_book("Mort", isbn="9780552131063")

        res = upload(client, admin["headers"], collection(mort, mort))

        assert res.status_code == 500


class TestAMarcImportIsABatch:
    def test_the_books_it_creates_are_one_marc_batch_and_a_matched_one_is_not_in_it(
        self, client, admin, make_book, db
    ):
        library_mode(db)
        make_book(admin["headers"], title="Dune", author="Frank Herbert")

        upload(
            client,
            admin["headers"],
            collection(a_marc_book("Dune", "Frank Herbert"), a_marc_book("Mort"), a_marc_book("Eric")),
        )

        assert batch_rows(client, admin["headers"]) == [("marc_import", "admin", 2, 2)]


def a_koha_book(title: str, *items: tuple[str, str]) -> str:
    """A Koha record with one `952` an item: its barcode in `$p`, its location in `$c`."""
    return record(
        field("245", ("a", title)), *(field("952", ("p", barcode), ("c", shelf)) for barcode, shelf in items)
    )


class TestAMigrationKeepsEveryCopy:
    """Ticket 862, owner Q395 to Q397: each item a file names is a copy the
    library owns, its barcode its existing number, and a barcode another copy
    carries refuses that copy alone."""

    def test_each_koha_item_is_an_owned_copy_by_its_barcode(self, client, admin, db):
        library_mode(db)

        res = upload(
            client, admin["headers"], collection(a_koha_book("Stoner", ("K-12", "Hall"), ("K-13", "Attic")))
        )

        assert (res.json()["created"], res.json()["copies_added"]) == (1, 2)
        copies = db.query(Book).order_by(Book.id).all()
        assert [(copy.existing_number, copy.location, copy.ownership) for copy in copies] == [
            ("K-12", "Hall", OwnershipStatus.OWNED),
            ("K-13", "Attic", OwnershipStatus.OWNED),
        ]

    def test_a_duplicate_barcode_is_listed_and_the_rest_imports(self, client, admin, db, make_book):
        library_mode(db)
        held = make_book(admin["headers"], title="Held")
        db.get(Book, held["id"]).existing_number = "K-12"
        db.commit()

        res = upload(
            client,
            admin["headers"],
            collection(
                a_koha_book("Stoner", ("K-12", "Hall"), ("K-13", "Attic")),
                a_koha_book("Mort", ("K-14", "Hall")),
            ),
        )

        assert (res.json()["copies_refused"], res.json()["copies_refused_barcodes"]) == (1, ["K-12"])
        numbered = db.query(Book).filter(Book.existing_number.is_not(None)).order_by(Book.id).all()
        assert [(copy.title, copy.existing_number) for copy in numbered] == [
            ("Held", "K-12"),
            ("Stoner", "K-13"),
            ("Mort", "K-14"),
        ]
        # The created Stoner took K-13 once K-12 was refused, so no unconfirmed
        # description is left beside its copy.
        assert db.query(Book).filter(Book.ownership == OwnershipStatus.UNKNOWN).count() == 0

    def test_importing_the_file_twice_adds_no_copy(self, client, admin, db):
        """The ordinary accident: every numbered item is a duplicate the second time."""
        library_mode(db)
        file = collection(a_koha_book("Stoner", ("K-12", "Hall"), ("K-13", "Attic")))
        upload(client, admin["headers"], file)

        res = upload(client, admin["headers"], file)

        assert (res.json()["matched"], res.json()["copies_refused"]) == (1, 2)
        assert db.query(Book).count() == 2

    def test_an_existing_number_comes_back_through_export_and_import(
        self, client, admin, member, db, make_book
    ):
        library_mode(db)
        book = make_book(admin["headers"], title="Stoner")
        db.get(Book, book["id"]).existing_number = "K-12"
        db.commit()
        exported = client.get("/api/books/export", params={"format": "marcxml"}, headers=admin["headers"])
        db.query(Book).delete()
        db.commit()

        res = upload(client, member["headers"], exported.content)

        assert res.json()["dropped_barcodes"] == []
        assert db.query(Book).one().existing_number == "K-12"

    def test_a_barcode_in_an_isbn_shape_is_dropped_and_the_copy_kept(self, client, admin, db):
        """Owner Q72: an ISBN's shape would make a scan of it read two ways."""
        library_mode(db)

        res = upload(client, admin["headers"], collection(a_koha_book("Stoner", ("9780099561545", "Hall"))))

        assert res.json()["dropped_barcodes"] == ["9780099561545"]
        copy = db.query(Book).one()
        assert (copy.existing_number, copy.location, copy.ownership) == (None, "Hall", OwnershipStatus.OWNED)

    def test_a_barcode_twice_in_one_file_is_refused_the_second_time_and_listed(self, client, admin, db):
        library_mode(db)

        res = upload(
            client, admin["headers"], collection(a_koha_book("Stoner", ("K-12", "Hall"), ("K-12", "Attic")))
        )

        assert (res.json()["copies_added"], res.json()["copies_refused_barcodes"]) == (1, ["K-12"])
        assert db.query(Book).one().location == "Hall"

    def test_an_item_of_a_matched_book_with_no_barcode_is_counted_and_not_added(
        self, client, admin, db, make_book
    ):
        library_mode(db)
        make_book(admin["headers"], title="Stoner", author="An Author")

        stoner = record(
            field("245", ("a", "Stoner")), field("100", ("a", "An Author")), field("952", ("c", "Hall"))
        )

        res = upload(client, admin["headers"], collection(stoner))

        assert (res.json()["matched"], res.json()["copies_not_added"]) == (1, 1)
        assert db.query(Book).count() == 1

    def test_this_apps_own_export_imported_twice_adds_nothing_the_second_time(
        self, client, admin, db, make_book
    ):
        """Its holdings carry this app's labels, which no copy keeps, so the
        second run's items are unnumbered items of a matched Book."""
        library_mode(db)
        book = make_book(admin["headers"], title="Stoner")
        client.post(f"/api/books/{book['id']}/copies", json={}, headers=admin["headers"])
        exported = client.get("/api/books/export", params={"format": "marcxml"}, headers=admin["headers"])
        db.query(Book).delete()
        db.commit()
        upload(client, admin["headers"], exported.content)

        res = upload(client, admin["headers"], exported.content)

        assert (res.json()["copies_added"], res.json()["copies_not_added"]) == (0, 2)
        assert db.query(Book).count() == 2

    def test_a_wanted_item_exported_comes_back_as_no_copy(self, client, admin, db):
        library_mode(db)
        owned = Book(title="Stoner", added_by_user_id=admin["user"]["id"], location="Hall")
        db.add(owned)
        db.flush()
        db.add(
            Book(
                instance=owned.instance,
                added_by_user_id=admin["user"]["id"],
                ownership=OwnershipStatus.NOT_OWNED,
            )
        )
        db.commit()
        exported = client.get("/api/books/export", params={"format": "marcxml"}, headers=admin["headers"])
        db.query(Book).delete()
        db.commit()

        res = upload(client, admin["headers"], exported.content)

        assert res.json()["copies_added"] == 1
        assert [(copy.location, copy.ownership) for copy in db.query(Book)] == [
            ("Hall", OwnershipStatus.OWNED)
        ]

    def test_an_empty_item_field_makes_no_copy(self, client, admin, db):
        """An empty `952` is forty bytes; read as an item, a file of them is an unbounded write."""
        library_mode(db)

        res = upload(
            client, admin["headers"], collection(record(field("245", ("a", "Stoner")), field("952")))
        )

        assert (res.json()["created"], res.json()["copies_added"]) == (1, 0)
        assert db.query(Book).one().ownership == OwnershipStatus.UNKNOWN

    def test_a_record_past_the_cap_adds_the_cap_and_counts_the_rest(self, client, admin, db, monkeypatch):
        library_mode(db)
        monkeypatch.setattr(importing, "MAX_ITEMS_PER_RECORD", 2)

        res = upload(
            client,
            admin["headers"],
            collection(a_koha_book("Stoner", ("K-12", "Hall"), ("K-13", "Hall"), ("K-14", "Hall"))),
        )

        assert (res.json()["copies_added"], res.json()["copies_over_the_cap"]) == (2, 1)
        assert db.query(Book).count() == 2

    def test_a_file_past_the_cap_adds_the_cap_and_counts_the_rest(self, client, admin, db, monkeypatch):
        library_mode(db)
        monkeypatch.setattr(importing, "MAX_ITEMS_PER_FILE", 3)

        res = upload(
            client,
            admin["headers"],
            collection(
                a_koha_book("Stoner", ("K-12", "Hall"), ("K-13", "Hall")),
                a_koha_book("Mort", ("K-14", "Hall"), ("K-15", "Hall")),
            ),
        )

        assert (res.json()["copies_added"], res.json()["copies_over_the_cap"]) == (3, 1)

    def test_a_note_beside_a_barcode_is_never_the_number(self, client, admin, db):
        """`876 $x` is a nonpublic note outside this app's export."""
        library_mode(db)

        upload(
            client,
            admin["headers"],
            collection(record(field("245", ("a", "Stoner")), field("876", ("p", "K-12"), ("x", "K-99")))),
        )

        assert db.query(Book).one().existing_number == "K-12"

    def test_a_note_beside_a_refused_barcode_is_not_kept_and_the_barcode_is_listed(self, client, admin, db):
        """Read as a number, the second `GIFT` would refuse its copy as a duplicate."""
        library_mode(db)
        item = field("876", ("p", "9780099561545"), ("x", "GIFT"))

        res = upload(client, admin["headers"], collection(record(field("245", ("a", "Stoner")), item, item)))

        assert (res.json()["copies_added"], res.json()["copies_refused"]) == (2, 0)
        assert res.json()["dropped_barcodes"] == ["9780099561545", "9780099561545"]
        assert [copy.existing_number for copy in db.query(Book)] == [None, None]

    def test_each_copy_is_labelled_stamped_with_the_batch_and_counted_as_added(self, client, admin, db):
        library_mode(db)
        settings_store.set_value(db, SettingKey.PRINT_LABELS_AT_ACCESSION, "true")
        db.commit()

        upload(
            client, admin["headers"], collection(a_koha_book("Stoner", ("K-12", "Hall"), ("K-13", "Attic")))
        )

        ids = [copy.id for copy in db.query(Book).order_by(Book.id)]
        assert labels_queued(db) == both_labels(*ids)
        assert batch_rows(client, admin["headers"]) == [("marc_import", "admin", 2, 2)]
        added = db.scalar(select(func.sum(TallyMonth.value)).where(TallyMonth.measure == Measure.ADDED))
        assert added == 2

    def test_the_preview_counts_the_items(self, client, admin, db):
        library_mode(db)

        res = upload(
            client,
            admin["headers"],
            collection(a_koha_book("Stoner", ("K-12", "Hall"), ("K-13", "Attic")), a_marc_book("Mort")),
            path="/api/imports/marc/preview",
        )

        assert res.json()["items"] == 2
