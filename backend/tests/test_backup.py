"""Tests for backend/backup.py.

The CSV export was never a backup: it dropped the notes, the loans, every
member's reading status, the accounts and every cover. So the first thing to
pin is that a round trip actually returns the library, and the second is that a
bad archive changes nothing.

The archive is a zip, and a zip is a security question as much as a container
format: an entry may name any path it likes, including one outside the
directory being written to.
"""

import asyncio
import hashlib
import json
import logging
import lzma
import threading
import zipfile
import zlib
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from typing import Any, Final, NamedTuple

import httpx
import pytest
import respx
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, OperationalError

import accession
import backup
import credentials
import fees
import filing
import settings_store
import targets
import vocabulary_copy
from authors import author_key
from backup import RestoreError
from config import ALLOWED_IMAGE_EXTENSIONS, COVERS_DIR
from database import Base, SessionLocal
from enums import (
    AuthorityProvenance,
    AuthorityScheme,
    AuthoritySupplier,
    BookIdentifierScheme,
    CatalogueSource,
    ClassificationScheme,
    FilingRuleName,
    HarvestFormat,
    OwnershipStatus,
    RightsBasis,
    SettingKey,
    TagCategory,
)
from main import seed_catalogue_targets
from migrations.versions import (
    b7d4e6f01a95_a_catalogue_source_becomes_a_row as a_catalogue_source_becomes_a_row,
)
from migrations.versions.a871c0e5d505_an_instance_holds_its_contents_note import (
    COLUMN as ADDED_WITH_THE_CONTENTS_NOTE,
)
from migrations.versions.b02c2708987e_a_book_is_an_item_of_an_instance import MOVED
from migrations.versions.d2f18f1aa623_the_cover_moves_to_the_instance import MOVED as MOVED_WITH_THE_COVER
from migrations.versions.e5d608a3183d_the_isbn_moves_to_the_instance import MOVED as MOVED_WITH_THE_ISBN
from migrations.versions.e8c4b19a2f6d_a_record_names_the_typed_catalogue_it_came_from import (
    COLUMN as ADDED_WITH_THE_TYPED_CATALOGUE,
)
from migrations.versions.fa51feae1ebc_headings_identifiers_and_links_move_to_the_instance import (
    KEYS as MOVED_TO_THE_INSTANCE,
)
from models import (
    BLANK_IS_NULL,
    AccessRequest,
    AuthorAlias,
    AuthorIdentifier,
    Book,
    BookIdentifier,
    CatalogueCredential,
    CatalogueTarget,
    Classification,
    ClassificationSchemeRow,
    CoverImage,
    DigitalCopy,
    DigitalLoan,
    Harvest,
    Instance,
    Loan,
    Note,
    OnlineLink,
    OpdsServer,
    Patron,
    Quote,
    Tag,
    User,
    UserBook,
    VocabularyCopy,
    VocabularyLabel,
    WithdrawnCardNumber,
    book_tags,
)
from tests.conftest import forget_any_encryption_key
from tests.helpers import (
    JPEG_BYTES,
    PNG_BYTES,
    WEBP_BYTES,
    image_bytes,
    rendered_records,
    sealed_before_the_origin_was_bound,
    store_plaintext,
)
from tests.strategies import PATCHES, answer_of, patched, witness
from uploads import SNIFF_BYTES

#: The roster's address for the source these tests seal a login for.
#:
#: **The roster's own rather than an invented one**, because an envelope is
#: sealed over the origin it may be sent to: a made up address would open
#: nowhere a caller asks about.
BNE_URL = targets.SEEDED[CatalogueSource.BNE].base_url


def read_manifest(data: bytes) -> dict:
    return json.loads(zipfile.ZipFile(BytesIO(data)).read(backup.MANIFEST_NAME))


def rewrite(data: bytes, manifest: dict, covers: dict[str, bytes] | None = None) -> bytes:
    """A new archive with the given manifest, keeping the covers."""
    source = zipfile.ZipFile(BytesIO(data))
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(backup.MANIFEST_NAME, json.dumps(manifest))
        for entry in source.namelist():
            if entry != backup.MANIFEST_NAME:
                archive.writestr(entry, source.read(entry))
        for name, body in (covers or {}).items():
            archive.writestr(name, body)
    return buffer.getvalue()


@pytest.fixture
def library(client, admin, member, make_book, db, covers_dir):
    """A library with something in every table, so a round trip can be checked."""
    from tests.helpers import JPEG_BYTES

    book = make_book(admin["headers"], title="Dune", author="Frank Herbert")
    private = make_book(member["headers"], title="Secret", is_private=True)

    client.put(
        f"/api/books/{book['id']}/status",
        json={"status": "read"},
        headers=admin["headers"],
    )
    client.post(
        f"/api/books/{book['id']}/notes",
        json={"content": "Lent to Ana"},
        headers=admin["headers"],
    )
    client.post(
        "/api/loans",
        json={"book_id": book["id"], "loaned_to_user_id": member["user"]["id"]},
        headers=admin["headers"],
    )
    tag = db.query(Tag).first()
    client.post(f"/api/books/{book['id']}/tags/{tag.id}", headers=admin["headers"])
    client.post(
        f"/api/books/{book['id']}/cover",
        files={"file": ("c.jpg", JPEG_BYTES, "image/jpeg")},
        headers=admin["headers"],
    )
    client.post(
        f"/api/books/{book['id']}/progress",
        json={"page": 64, "minutes": 30},
        headers=admin["headers"],
    )
    client.post(
        f"/api/books/{book['id']}/quotes",
        json={"text": "Fear is the mind-killer", "page": 214},
        headers=admin["headers"],
    )
    # Both custom field tables, definition and value. A definition that
    # restored with every value missing is the shape `author_aliases` failed
    # in: the books look intact and what somebody typed is gone.
    field = client.post(
        "/api/books/custom-fields",
        json={"name": "Calibre-web", "kind": "url"},
        headers=admin["headers"],
    ).json()
    client.put(
        f"/api/books/{book['id']}/custom-fields/{field['id']}",
        json={"value": "https://calibre.example/book/12"},
        headers=admin["headers"],
    )
    return {"book": book, "private": private, "tag_id": tag.id, "field": field}


def _sign_in(client, account) -> dict[str, str]:
    """Authorization header for a session opened now.

    A restore invalidates every token issued before it, so a test that acts
    afterwards has to sign in again rather than reuse the fixture's header.
    """
    res = client.post(
        "/auth/login",
        json={"username": account["user"]["username"], "password": account["password"]},
    )
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


class TestTheArchive:
    def test_holds_every_table(self, client, admin, library):
        """Derived from the metadata, never from a list written by hand.

        **This test was named "every table" and asserted a hand-written subset
        with `<=`.** `author_aliases` was in neither the archive nor the list,
        for as long as the author feature existed, and the symptom was silent:
        a restore produced a library where every merged author had split back
        into its spellings while the books themselves were perfectly intact,
        because a merge never writes to `books`. Nothing errored, and
        `docs/data-model.md` called it "the one stored table in the feature"
        the whole time.

        Equality rather than a subset, so a table added to the schema and
        forgotten here fails, and so does a manifest key naming a table that no
        longer exists.
        """
        data = client.get("/api/backup", headers=admin["headers"]).content
        tables = set(read_manifest(data)["tables"])

        assert tables == set(Base.metadata.tables), (
            "the archive and the schema disagree about which tables exist: "
            f"missing {sorted(set(Base.metadata.tables) - tables)}, "
            f"unexpected {sorted(tables - set(Base.metadata.tables))}"
        )

    def test_records_when_it_was_taken_in_the_frame_its_rows_are_in(
        self, client, admin, library, east_of_greenwich
    ):
        """`created_at` is naive UTC, which is what every `DateTime` column in
        the same manifest holds.

        It was the host's local wall clock, so an archive taken late in the
        evening east of Greenwich carried a header hours ahead of every row it
        describes, in a file that says nothing about which zone either meant.
        Nothing reads this value back, which is why the defect was silent and
        why the arm asserts the frame rather than a consumer.

        **`east_of_greenwich`, and without it this arm is inert.** A local
        frame value and a UTC value are the **same string** on a process at
        UTC, and the pod this suite runs in sets no zone. Driven: the defect
        of record planted back into `build_archive` reddened **nothing** here
        until the fixture was requested, while an offset keeping plant beside
        it reddened by name, so the green was inertness rather than absence.
        The linter does not cover the gap either, because the rule fires on
        the bare call and not on the converted one.

        **Naive and recent, not equal to a clock read here.** An equality
        would be a race; the window is wide enough that a loaded worker cannot
        fail it and narrow enough that a value nine hours out cannot pass.
        """
        data = client.get("/api/backup", headers=admin["headers"]).content
        created_at = read_manifest(data)["created_at"]

        parsed = datetime.fromisoformat(created_at)
        assert parsed.tzinfo is None, (
            f"the manifest timestamp carries an offset, {created_at!r}, where every "
            "row beside it is naive: the two are now in frames a reader cannot compare"
        )
        drift = abs(parsed - datetime.now(UTC).replace(tzinfo=None))
        assert drift < timedelta(minutes=1), (
            f"the manifest says {created_at!r}, which is {drift} from UTC now. A whole "
            "number of hours here is the host's local clock rather than UTC"
        )

    def test_holds_the_book_tag_links(self, client, admin, library):
        """No model of its own, so it is the one that gets forgotten.

        Forgetting it loses every book's tags while looking like a complete
        backup.
        """
        data = client.get("/api/backup", headers=admin["headers"]).content
        assert read_manifest(data)["tables"]["book_tags"]

    def test_holds_the_author_merge_decisions(self, client, admin, library):
        """The one stored table in the author feature, and the one that was
        missing. A merge writes no `books` row, so losing these rows loses the
        decision with nothing else looking wrong."""
        client.post(
            "/api/books/authors/merge",
            json={"keys": [author_key("Frank Herbert")], "keep_name": "F. Herbert"},
            headers=admin["headers"],
        )
        data = client.get("/api/backup", headers=admin["headers"]).content

        aliases = read_manifest(data)["tables"]["author_aliases"]
        assert [row["canonical_name"] for row in aliases] == ["F. Herbert"]

    def test_holds_the_custom_field_values_and_not_only_the_definitions(self, client, admin, library):
        """Two tables, and only one of them looks wrong when the other is
        missing. An archive carrying the definitions alone restores a library
        where every field is defined and every one of them is empty, which is
        exactly how `author_aliases` failed."""
        tables = read_manifest(client.get("/api/backup", headers=admin["headers"]).content)["tables"]

        assert [row["name"] for row in tables["custom_fields"]] == ["Calibre-web"]
        assert [row["value"] for row in tables["custom_field_values"]] == ["https://calibre.example/book/12"]

    def test_holds_the_cover_files(self, client, admin, library):
        data = client.get("/api/backup", headers=admin["headers"]).content
        names = zipfile.ZipFile(BytesIO(data)).namelist()
        assert f"covers/{library['book']['id']}.jpg" in names

    def test_holds_another_members_private_book(self, client, admin, library):
        """A backup is not filtered by visibility.

        Omitting the private books of everyone but the admin taking it would
        restore to a library missing rows, which is the one thing a backup must
        never do. That is why it is admin only.
        """
        data = client.get("/api/backup", headers=admin["headers"]).content
        tables = read_manifest(data)["tables"]
        titles = {row["id"]: row["title"] for row in tables["instances"]}
        assert "Secret" in {titles[book["instance_id"]] for book in tables["books"]}

    def test_is_admin_only(self, client, member, library):
        assert client.get("/api/backup", headers=member["headers"]).status_code == 403

    def test_requires_authentication(self, client):
        assert client.get("/api/backup").status_code == 401

    def test_is_offered_as_a_download(self, client, admin, library):
        res = client.get("/api/backup", headers=admin["headers"])
        assert res.headers["content-type"] == "application/zip"
        assert "attachment" in res.headers["content-disposition"]


class TestRoundTrip:
    def test_the_library_comes_back(self, client, admin, library, db):
        data = client.get("/api/backup", headers=admin["headers"]).content
        client.delete("/api/books/trash", headers=admin["headers"])
        # Per object, not a bulk delete: books carry tag associations, and now
        # that foreign keys are enforced a bulk DELETE leaves them dangling and
        # is refused. Going through the ORM clears the association rows first.
        for book in db.query(Book).all():
            db.delete(book)
        db.commit()

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 200
        assert res.json()["books"] == 2

    def test_the_month_end_snapshots_come_back_with_their_ledger(self, client, admin, library, db):
        """Without the ledger a restored month would be taken again over the
        rows already there, and fail on their key every tick."""
        import settings_store
        import snapshots
        from enums import FeeKind, SettingKey
        from models import BalanceMonth, Fee, HoursMonth, Patron, RegisterMonth, SnapshotMonth, StockMonth

        tables = (SnapshotMonth, StockMonth, RegisterMonth, HoursMonth, BalanceMonth)
        patron = Patron(card_number="R1", surname="Lee", enrolled_at=datetime(2026, 10, 1))
        db.add(patron)
        db.flush()
        owed = {"kind": FeeKind.MANUAL, "currency": "EUR", "amount_minor": 100, "reason": "Lost card"}
        db.add(Fee(patron_id=patron.id, charged_at=datetime(2026, 10, 2), **owed))
        monday = [{"opens": "09:00", "closes": "12:00"}]
        settings_store.set_json(db, SettingKey.OPENING_HOURS, {"week": {"mon": monday}})
        # Far enough ahead that every copy the fixture added is in the month.
        snapshots.catch_up(db, datetime(2099, 1, 1, 0, 30))
        db.commit()
        counts = [db.query(table).count() for table in tables]
        data = client.get("/api/backup", headers=admin["headers"]).content
        for table in tables:
            db.query(table).delete()
        db.commit()

        backup.restore(db, data, _RESTORER)

        db.expire_all()
        assert all(counts), counts
        assert [db.query(table).count() for table in tables] == counts

    def test_the_visits_counted_at_the_door_come_back(self, client, admin, library, db):
        from enums import VisitSource
        from models import VisitDay, VisitMonth

        entered = datetime(2026, 11, 2, 9, 0)
        db.add(VisitDay(day=date(2026, 11, 2), visits=41, source=VisitSource.COUNTER, entered_at=entered))
        db.add(VisitMonth(year=2026, month=10, visits=900, entered_at=entered))
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        db.query(VisitDay).delete()
        db.query(VisitMonth).delete()
        db.commit()

        backup.restore(db, data, _RESTORER)

        db.expire_all()
        day, month = db.query(VisitDay).one(), db.query(VisitMonth).one()
        assert (day.visits, day.source, month.visits) == (41, VisitSource.COUNTER, 900)

    def test_the_author_merges_come_back(self, client, admin, library, db):
        """The bug this table was added for, end to end.

        A merge writes no `books` row, so when the alias table was left out of
        the archive a restore came back looking correct in every visible way
        and quietly split every merged author into its spellings again.
        """
        client.post(
            "/api/books/authors/merge",
            json={"keys": [author_key("Frank Herbert")], "keep_name": "F. Herbert"},
            headers=admin["headers"],
        )
        data = client.get("/api/backup", headers=admin["headers"]).content

        for alias in db.query(AuthorAlias).all():
            db.delete(alias)
        db.commit()
        assert db.query(AuthorAlias).count() == 0

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 200, res.text
        assert res.json()["author_aliases"] == 1
        restored = db.query(AuthorAlias).one()
        assert restored.canonical_name == "F. Herbert"

    @staticmethod
    def _identified(db) -> None:
        db.add(
            AuthorIdentifier(
                author_key=author_key("Frank Herbert"),
                scheme=AuthorityScheme.GND,
                identifier="118549871",
                provenance=AuthorityProvenance.CATALOGUE,
                asserted_by=AuthoritySupplier.CATALOGUE,
                checked_by=AuthoritySupplier.LOBID,
            )
        )
        db.commit()

    def test_an_identifier_keeps_the_supplier_its_archive_names(self, client, admin, library, db):
        self._identified(db)
        data = client.get("/api/backup", headers=admin["headers"]).content

        res = _restore(client, admin, data)

        assert res.status_code == 200, res.text
        restored = db.query(AuthorIdentifier).one()
        assert (restored.asserted_by, restored.checked_by) == (
            AuthoritySupplier.CATALOGUE,
            AuthoritySupplier.LOBID,
        )

    def test_an_archive_written_before_suppliers_restores_them_unrecorded(self, client, admin, library, db):
        """Decided by the key's absence, not guessed from provenance, as the
        revision decides it for rows already stored. Without it the insert
        fails on a column with no default and the whole restore answers 500."""
        self._identified(db)
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        for row in manifest["tables"]["author_identifiers"]:
            del row["asserted_by"], row["checked_by"]

        res = _restore(client, admin, rewrite(data, manifest))

        assert res.status_code == 200, res.text
        restored = db.query(AuthorIdentifier).one()
        assert (restored.asserted_by, restored.checked_by) == (AuthoritySupplier.UNRECORDED, None)

    def test_the_opds_servers_come_back(self, client, admin, library, db):
        """The manifest guard caught the table being absent; this is what the
        absence would have cost.

        A restore brings `catalogue_credentials` back either way, so leaving
        this table out produced an install whose sealed `opds-*` envelopes were
        orphans nothing on a screen could remove and whose configured servers
        were simply gone. Both critic seats found the missing table
        independently, which is why the round trip is pinned rather than only
        the manifest key.
        """
        client.post(
            "/api/opds/servers",
            json={"name": "Home library", "base_url": "http://library.invalid:8083/opds"},
            headers=admin["headers"],
        )
        data = client.get("/api/backup", headers=admin["headers"]).content

        for server in db.query(OpdsServer).all():
            db.delete(server)
        db.commit()
        assert db.query(OpdsServer).count() == 0

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 200, res.text
        restored = db.query(OpdsServer).one()
        assert restored.name == "Home library"
        assert restored.base_url == "http://library.invalid:8083/opds"

    def test_a_household_server_login_is_not_restored(self, client, admin, library, db, encryption_key):
        """**The archive may move a server's address; it may not move its login
        with it.**

        `credentials.for_request` binds a stored credential to the address it is
        asked about, and a sync asks about `opds_servers.base_url`, which
        `restore` writes with no validating arm. So an archive keeping a
        legitimate key and rewriting only the address beside it would send the
        household's own login to a host the archive named, which is exactly what
        `PUT /api/opds/servers/{id}` refuses. The roster catalogues are not
        exposed to this: their address is a module constant.

        The cost is that a same machine restore loses these logins. That is the
        assertion below rather than a caveat.
        """
        server = client.post(
            "/api/opds/servers",
            json={"name": "Home library", "base_url": "http://library.invalid:8083/opds"},
            headers=admin["headers"],
        ).json()
        client.put(
            f"/api/opds/servers/{server['id']}/credential",
            json={"username": "house", "password": "housepw"},
            headers=admin["headers"],
        )
        data = client.get("/api/backup", headers=admin["headers"]).content

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 200, res.text
        assert db.query(OpdsServer).count() == 1, "the server row still comes back"
        assert (
            db.query(CatalogueCredential).filter(CatalogueCredential.source.startswith("opds-")).count() == 0
        )

    def test_a_roster_catalogues_login_still_is_restored(self, client, admin, library, db, encryption_key):
        """The control, and it is the half that says the filter is narrow.

        A rule dropping every credential would pass the row above while
        undoing the table's whole purpose. A roster catalogue's address is a
        module constant, so nothing an archive writes decides where its login is
        sent.
        """
        import credentials

        credentials.put(db, "bne", BNE_URL, "library-account", "librarypw")
        data = client.get("/api/backup", headers=admin["headers"]).content
        credentials.forget(db, "bne")

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        assert credentials.stored_envelope(db, "bne")

    def test_the_notes_come_back(self, client, admin, library, db):
        data = client.get("/api/backup", headers=admin["headers"]).content
        db.query(Note).delete()
        db.commit()

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        db.expire_all()
        assert [note.content for note in db.query(Note).all()] == ["Lent to Ana"]

    def test_the_quotes_come_back(self, client, admin, library, db):
        """With their page numbers. A quote is typed by hand and exists nowhere
        else, which is exactly the class of thing a backup is for."""
        data = client.get("/api/backup", headers=admin["headers"]).content
        db.query(Quote).delete()
        db.commit()

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        db.expire_all()
        assert [(q.text, q.page) for q in db.query(Quote).all()] == [("Fear is the mind-killer", 214)]

    def test_a_granted_access_request_comes_back_with_its_holder(self, client, admin, member, make_book, db):
        ebook = make_book(admin["headers"], title="A file", format="ebook")
        url = f"/api/books/{ebook['id']}/access-requests"
        asked = client.post(url, headers=member["headers"]).json()
        client.put(f"{url}/{asked['id']}", json={"granted": True}, headers=admin["headers"])
        data = client.get("/api/backup", headers=admin["headers"]).content
        db.query(AccessRequest).delete()
        db.commit()

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        db.expire_all()
        assert [(r.holder_user_id, r.granted) for r in db.query(AccessRequest).all()] == [
            (admin["user"]["id"], True)
        ]

    def test_an_archive_from_before_quotes_existed_still_restores(self, client, admin, library):
        """`quotes` is deliberately absent from `_REQUIRED_TABLES`. Adding a
        table to that set would refuse every backup the library already
        holds, which is the trap the set exists to have escaped once."""
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        del manifest["tables"]["quotes"]

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 200
        assert res.json()["quotes"] == 0

    def test_a_members_lcp_passphrase_and_a_loans_licence_come_back(
        self, client, admin, member, make_book, db
    ):
        """Losing the member id but keeping the digest would refuse every later licence fetch."""
        book = make_book(admin["headers"], title="A file", format="ebook")["id"]
        db.add(
            DigitalCopy(
                book_id=book,
                store_path="a.epub",
                rights_basis=RightsBasis.OWN_WORK,
                attested_at=datetime(2026, 11, 30),
                lcp_content_id="c",
            )
        )
        loan = DigitalLoan(
            book_id=book,
            borrower_user_id=member["user"]["id"],
            started_at=datetime(2026, 11, 30),
            ends_at=datetime(2026, 12, 21),
            lcp_licence_id="licence-1",
            lcp_licence='{"id": "licence-1"}',
        )
        db.add(loan)
        account = db.get(User, member["user"]["id"])
        account.lcp_member_id, account.lcp_passphrase_digest, account.lcp_passphrase_hint = (
            "m-1",
            "d" * 64,
            "a hint",
        )
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        loan.lcp_licence_id = loan.lcp_licence = None
        account.lcp_member_id = account.lcp_passphrase_digest = account.lcp_passphrase_hint = None
        db.commit()

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        db.expire_all()
        restored = db.get(User, member["user"]["id"])
        assert (restored.lcp_member_id, restored.lcp_passphrase_digest, restored.lcp_passphrase_hint) == (
            "m-1",
            "d" * 64,
            "a hint",
        )
        assert [(r.lcp_licence_id, r.lcp_licence) for r in db.query(DigitalLoan).all()] == [
            ("licence-1", '{"id": "licence-1"}')
        ]

    def test_the_reading_statuses_come_back(self, client, admin, library, db):
        data = client.get("/api/backup", headers=admin["headers"]).content
        db.query(UserBook).delete()
        db.commit()

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        db.expire_all()
        assert db.query(UserBook).count() == 1

    def test_the_loans_come_back(self, client, admin, library, db):
        data = client.get("/api/backup", headers=admin["headers"]).content
        db.query(Loan).delete()
        db.commit()

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        db.expire_all()
        assert db.query(Loan).count() == 1

    def test_a_lost_loan_and_its_lost_copy_come_back(self, client, admin, library, db):
        moment = datetime(2026, 11, 30, 9, 0)
        loan = db.query(Loan).one()
        loan.returned_at = loan.lost_at = moment
        loan.lost_by_user_id = admin["user"]["id"]
        loan.book.ownership = OwnershipStatus.LOST
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        db.query(Loan).delete()
        db.commit()

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        db.expire_all()
        back = db.query(Loan).one()
        assert (back.returned_at, back.lost_at, back.lost_by_user_id, back.book.ownership) == (
            moment,
            moment,
            admin["user"]["id"],
            OwnershipStatus.LOST,
        )

    def test_a_claim_on_an_open_loan_comes_back(self, client, admin, library, db):
        moment = datetime(2026, 11, 30, 9, 0)
        loan = db.query(Loan).one()
        loan.claimed_returned_at = moment
        loan.claimed_by_user_id = admin["user"]["id"]
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        db.query(Loan).delete()
        db.commit()

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        db.expire_all()
        back = db.query(Loan).one()
        assert (back.returned_at, back.claimed_returned_at, back.claimed_by_user_id) == (
            None,
            moment,
            admin["user"]["id"],
        )

    def test_the_withdrawn_card_numbers_come_back(self, client, admin, library, db):
        """A restore that dropped them would let a lost card lend again at the desk."""
        db.add(WithdrawnCardNumber(number="C1", withdrawn_at=datetime(2026, 11, 27, 9, 0)))
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        db.query(WithdrawnCardNumber).delete()
        db.commit()

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        db.expire_all()
        assert [row.number for row in db.query(WithdrawnCardNumber)] == ["C1"]

    def test_a_child_registered_before_their_guarantor_comes_back_answered_for(
        self, client, admin, library, db
    ):
        """The child holds the lower id, so a plain insert would name a guarantor not yet in (ticket 885)."""
        child = Patron(card_number="C1", surname="Kern", given_names="Lena")
        db.add(child)
        db.flush()
        parent = Patron(card_number="C2", surname="Kern", given_names="Anna")
        db.add(parent)
        db.flush()
        child.guarantor_id = parent.id
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content

        restored = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        db.expire_all()
        kept = {row.card_number: row for row in db.query(Patron)}
        assert (restored.status_code, kept["C1"].guarantor_id) == (200, kept["C2"].id)

    def test_the_tags_on_a_book_come_back(self, client, admin, library, db):
        data = client.get("/api/backup", headers=admin["headers"]).content

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        # A restore ends every pre-restore session, so ask again as somebody
        # signed in afterwards. See TestRestoreEndsLiveSessions.
        book = client.get(f"/api/books/{library['book']['id']}", headers=_sign_in(client, admin)).json()
        assert [tag["id"] for tag in book["tags"]] == [library["tag_id"]]

    def test_the_covers_come_back(self, client, admin, library, covers_dir):
        data = client.get("/api/backup", headers=admin["headers"]).content
        for cover in covers_dir.glob("*.jpg"):
            cover.unlink()

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        assert res.json()["covers"] == 1
        assert list(covers_dir.glob("*.jpg"))

    def test_a_further_image_of_a_book_comes_back(self, client, admin, library, covers_dir):
        """Its file is named by its row, not its book, so the archive carries
        it only because `cover_store.files` lists it and the restore accepts
        the name."""
        [image] = client.post(
            f"/api/books/{library['book']['id']}/cover-images",
            files={"file": ("back.png", PNG_BYTES, "image/png")},
            headers=admin["headers"],
        ).json()
        data = client.get("/api/backup", headers=admin["headers"]).content
        for stored in covers_dir.iterdir():
            stored.unlink()

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        served = client.get(image["url"], headers=_sign_in(client, admin))
        assert served.status_code == 200
        assert served.content == PNG_BYTES

    def test_the_login_background_comes_back_too(self, client, admin, library, covers_dir):
        """It lives in the same directory and belongs to no book. Losing it on a
        restore would leave the one screen every visitor sees looking wrong."""
        from tests.helpers import PNG_BYTES

        client.post(
            "/api/settings/login-image",
            files={"file": ("bg.png", PNG_BYTES, "image/png")},
            headers=admin["headers"],
        )
        data = client.get("/api/backup", headers=admin["headers"]).content
        for image in covers_dir.glob("login_bg.*"):
            image.unlink()

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        assert list(covers_dir.glob("login_bg.*"))

    def test_the_library_name_and_hours_come_back(self, client, admin, library):
        """Each is a settings row, so the archive's `settings` table carries them."""
        written = {
            "name": "Stadtbibliothek",
            "time_zone": "Europe/Vienna",
            "opening_hours": {
                "week": {"mon": [{"opens": "09:00", "closes": "18:00"}]},
                "exceptions": [{"on": "2999-12-24", "spans": []}],
            },
        }
        client.put("/api/library/profile", json=written, headers=admin["headers"])
        before = client.get("/api/library/profile", headers=admin["headers"]).json()
        data = client.get("/api/backup", headers=admin["headers"]).content
        emptied = {"name": "", "opening_hours": None, "time_zone": "Asia/Tokyo"}
        client.put("/api/library/profile", json=emptied, headers=admin["headers"])

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        assert client.get("/api/library/profile", headers=_sign_in(client, admin)).json() == before

    def _welcome_screen(self, client, admin, db) -> dict:
        """A library showing one welcome image, and the screen a terminal reads."""
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        client.post(
            "/api/welcome/images",
            files={"file": ("photo.jpg", image_bytes("JPEG"), "application/octet-stream")},
            data={"fit": "fill", "focus_x": "0.25"},
            headers=admin["headers"],
        )
        return client.get("/api/welcome").json()

    def test_the_welcome_screens_images_and_their_bytes_come_back(
        self, client, admin, library, db, covers_dir
    ):
        """The list is a settings row and the files are covers, so both ride the archive."""
        before = self._welcome_screen(client, admin, db)
        [image] = before["images"]
        stored = client.get(image["url"]).content
        data = client.get("/api/backup", headers=admin["headers"]).content
        for welcome in covers_dir.glob("welcome_*"):
            welcome.unlink()

        _restore(client, admin, data)

        assert client.get("/api/welcome").json() == before
        assert client.get(image["url"]).content == stored

    def test_an_archive_without_the_welcome_files_restores_and_the_screen_leaves_them_out(
        self, client, admin, library, db
    ):
        """So a terminal never asks for an image the restore could not put back."""
        self._welcome_screen(client, admin, db)
        source = zipfile.ZipFile(BytesIO(client.get("/api/backup", headers=admin["headers"]).content))
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for entry in source.namelist():
                if not entry.startswith("covers/welcome_"):
                    archive.writestr(entry, source.read(entry))

        answer = _restore(client, admin, buffer.getvalue())

        assert answer.status_code == 200, answer.text
        assert client.get("/api/welcome").json()["images"] == []

    @staticmethod
    def _typed_record(admin, make_book, key: str) -> dict:
        """A book filed from the typed catalogue `key` names, whose row the archive then holds."""
        return make_book(
            admin["headers"], title="Typed", record_origin="typed_catalogue", record_typed_catalogue=key
        )

    def test_a_record_keeps_the_typed_catalogue_it_came_from(
        self, client, admin, library, make_book, db, typed_catalogue
    ):
        book = self._typed_record(admin, make_book, typed_catalogue)
        data = client.get("/api/backup", headers=admin["headers"]).content

        res = _restore(client, admin, data)

        assert res.status_code == 200, res.text
        db.expire_all()
        assert db.get(Book, book["id"]).record_typed_catalogue == "added_0123abcd"

    def test_a_restored_record_still_shows_its_typed_catalogues_label(
        self, client, admin, library, make_book, db, typed_catalogue
    ):
        """A typed row arrives switched off; the label a member reads does not depend on the switch."""
        book = self._typed_record(admin, make_book, typed_catalogue)
        data = client.get("/api/backup", headers=admin["headers"]).content

        _restore(client, admin, data)

        db.expire_all()
        assert not db.get(CatalogueTarget, typed_catalogue).enabled, "switched on, so this measures nothing"
        res = client.get(f"/api/books/{book['id']}", headers=_sign_in(client, admin))
        assert res.json()["record_catalogue_label"] == "A regional catalogue"

    @pytest.mark.parametrize("edit", ["drop the row", "drop the column"])
    def test_an_archive_without_the_typed_catalogue_restores_the_record_naming_none(
        self, client, admin, library, make_book, db, typed_catalogue, edit
    ):
        book = self._typed_record(admin, make_book, typed_catalogue)
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        if edit == "drop the row":
            manifest["tables"]["catalogue_targets"] = [
                row for row in manifest["tables"]["catalogue_targets"] if row["source"] != "added_0123abcd"
            ]
        else:
            for row in manifest["tables"]["instances"]:
                del row["record_typed_catalogue"]

        res = _restore(client, admin, rewrite(data, manifest))

        assert res.status_code == 200, res.text
        db.expire_all()
        restored = db.get(Book, book["id"])
        assert (restored.record_origin, restored.record_typed_catalogue) == ("typed_catalogue", None)

    @pytest.mark.parametrize(
        ("key", "origin"),
        [
            (["added_0123abcd"], "typed_catalogue"),
            ({"added_0123abcd": 1}, "typed_catalogue"),
            ("dnb", "typed_catalogue"),
            ("added_0123abcd", "dnb"),
        ],
        ids=["a list", "a dict", "a seeded catalogue", "beside another origin"],
    )
    def test_an_archive_naming_what_no_create_would_store_restores_the_record_naming_none(
        self, client, admin, library, make_book, db, typed_catalogue, key, origin
    ):
        """`added.named`'s rule at the restore: a hand edited archive keeps only what a create keeps."""
        seed_catalogue_targets()
        book = self._typed_record(admin, make_book, typed_catalogue)
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        assert {row["source"] for row in manifest["tables"]["catalogue_targets"]} >= {"dnb", typed_catalogue}
        for row in manifest["tables"]["instances"]:
            if row["record_typed_catalogue"] == typed_catalogue:
                row.update(record_typed_catalogue=key, record_origin=origin)

        res = _restore(client, admin, rewrite(data, manifest))

        assert res.status_code == 200, res.text
        db.expire_all()
        restored = db.get(Book, book["id"])
        assert (restored.record_origin, restored.record_typed_catalogue) == (origin, None)

    def test_an_archive_whose_catalogue_key_is_not_text_is_refused_as_a_bad_archive(
        self, client, admin, library, make_book, typed_catalogue
    ):
        """A list where a catalogue's key goes is the 400 a bad archive gets, never a 500.

        Measured without `backup._refuse_a_structure`: 500, sqlite3's
        `ProgrammingError` at the insert.
        """
        self._typed_record(admin, make_book, typed_catalogue)
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        [row] = [row for row in manifest["tables"]["catalogue_targets"] if row["source"] == typed_catalogue]
        manifest["tables"]["catalogue_targets"] = [{**row, "source": ["x"]}]

        res = _restore(client, admin, rewrite(data, manifest))

        assert res.status_code == 400, res.text
        assert "'source'" in res.json()["detail"]

    def test_a_restore_refused_after_its_deletes_leaves_every_row_it_found(
        self, client, admin, library, make_book, typed_catalogue, db
    ):
        """The structure refusal fires once every table is deleted, so only the rollback keeps them."""
        self._typed_record(admin, make_book, typed_catalogue)
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        [row] = [row for row in manifest["tables"]["catalogue_targets"] if row["source"] == typed_catalogue]
        manifest["tables"]["catalogue_targets"] = [{**row, "source": ["x"]}]
        found = _every_row(db)
        db.rollback()

        assert _restore(client, admin, rewrite(data, manifest)).status_code == 400

        assert _every_row(db) == found

    def test_a_typed_row_the_session_already_holds_still_arrives_switched_off(
        self, client, admin, typed_catalogue, db
    ):
        """The restore replaces the row through Core, past what the session holds."""
        data = client.get("/api/backup", headers=admin["headers"]).content
        row = db.get(CatalogueTarget, typed_catalogue)
        row.enabled = False
        db.commit()
        assert row.enabled is False  # loaded again, so the session holds it off

        backup.restore(db, data, _RESTORER)

        with SessionLocal() as fresh:
            restored = fresh.get(CatalogueTarget, typed_catalogue)
            assert restored is not None
            assert restored.enabled is False

    def test_restoring_replaces_rather_than_merges(self, client, admin, library, db):
        """Merging produces a library neither the backup nor the original."""
        data = client.get("/api/backup", headers=admin["headers"]).content
        client.post(
            "/api/books",
            json={"title": "Added after the backup"},
            headers=admin["headers"],
        )

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        db.expire_all()
        titles = {book.title for book in db.query(Book).all()}
        assert "Added after the backup" not in titles


class TestRefusingABadArchive:
    def test_a_file_that_is_not_a_zip(self, client, admin):
        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("notes.txt", b"hello", "text/plain")},
            headers=admin["headers"],
        )
        assert res.status_code == 400
        assert "not an Endpaper backup" in res.json()["detail"]

    def test_a_zip_with_no_manifest(self, client, admin):
        """Refused as missing its manifest, not as unreadable, which is what
        the blind arm after the `KeyError` one would say."""
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("something.txt", "hello")

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", buffer.getvalue(), "application/zip")},
            headers=admin["headers"],
        )
        assert res.status_code == 400
        assert f"has no {backup.MANIFEST_NAME}" in res.json()["detail"]

    def test_a_format_from_another_version(self, client, admin, library):
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        manifest["format_version"] = 99

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )
        assert res.status_code == 400
        assert "format 99" in res.json()["detail"]

    def test_an_archive_with_no_accounts(self, client, admin, library):
        """It would restore to a library nobody can sign in to."""
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        manifest["tables"]["users"] = []

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )
        assert res.status_code == 400
        assert "no accounts" in res.json()["detail"]

    def test_an_archive_listing_no_tables(self, client, admin, library):
        """Without the shape check the table reads below raise `TypeError`, a 500."""
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        del manifest["tables"]

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )
        assert res.status_code == 400
        assert "lists no tables" in res.json()["detail"]

    def test_a_missing_table(self, client, admin, library):
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        del manifest["tables"]["loans"]

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )
        assert res.status_code == 400
        assert "loans" in res.json()["detail"]

    def test_nothing_is_destroyed_by_a_refused_archive(self, client, admin, library, db):
        """Every check runs before the first row is deleted.

        A restore that fails halfway leaves a library that is neither the
        backup nor what was there before, which is worse than either.
        """
        before = db.query(Book).count()

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("notes.txt", b"not a zip", "text/plain")},
            headers=admin["headers"],
        )

        db.expire_all()
        assert db.query(Book).count() == before


class TestTheConfirmation:
    def test_it_refuses_without_confirm(self, client, admin, library):
        data = client.get("/api/backup", headers=admin["headers"]).content

        res = client.post(
            "/api/backup/restore",
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 400
        assert "replaces every book" in res.json()["detail"]

    def test_it_changes_nothing_without_confirm(self, client, admin, library, db):
        data = client.get("/api/backup", headers=admin["headers"]).content
        client.post("/api/books", json={"title": "Later"}, headers=admin["headers"])

        client.post(
            "/api/backup/restore",
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        db.expire_all()
        assert {book.title for book in db.query(Book).all()} >= {"Later"}

    def test_restoring_is_admin_only(self, client, member, admin, library):
        data = client.get("/api/backup", headers=admin["headers"]).content

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=member["headers"],
        )

        assert res.status_code == 403


class TestZipSafety:
    """A zip entry may name any path it likes, including one outside ours."""

    @pytest.mark.parametrize(
        "entry",
        [
            "covers/../../escaped.jpg",
            "covers/nested/deep.jpg",
            "covers/",
            "elsewhere/1.jpg",
        ],
    )
    def test_a_cover_path_outside_the_directory_is_ignored(self, entry):
        assert backup._safe_cover_name(entry) is None

    def test_an_ordinary_cover_is_accepted(self):
        assert backup._safe_cover_name("covers/12.jpg") == "12.jpg"

    @pytest.mark.parametrize("entry", ["covers/1.exe", "covers/1.svg", "covers/1"])
    def test_a_file_that_is_not_an_image_is_ignored(self, entry):
        # An SVG is an image and also a script host, which is why it is not on
        # the list anywhere else in this app either.
        assert backup._safe_cover_name(entry) is None

    def test_a_traversing_entry_writes_nothing_outside_the_covers_directory(
        self, client, admin, library, covers_dir, tmp_path
    ):
        data = client.get("/api/backup", headers=admin["headers"]).content
        escaped = tmp_path / "escaped.jpg"
        hostile = rewrite(
            data,
            read_manifest(data),
            covers={f"covers/../../{escaped.name}": b"pwned"},
        )

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", hostile, "application/zip")},
            headers=admin["headers"],
        )

        assert not escaped.exists()
        assert not (covers_dir.parent / "escaped.jpg").exists()


class TestReadManifest:
    def test_it_returns_the_manifest_of_a_good_archive(self, client, admin, library):
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = backup.read_manifest(data)
        assert manifest["format_version"] == backup.FORMAT_VERSION

    def test_it_raises_rather_than_returning_none(self):
        with pytest.raises(RestoreError):
            backup.read_manifest(b"not a zip at all")


@dataclass(frozen=True)
class ArchiveSpec:
    """A backup archive as a spec: its manifest, how it is written, what is wrong.

    Drawn by `TestAnArchiveIsReadOrRefusedByName` and rebuilt by `an_archive`
    in every named case it printed.
    """

    #: The manifest's JSON value. A manifest shaped like a backup's, or anything.
    manifest: object
    #: How many arrays the manifest is wrapped in, 0 for none: the depth atom.
    depth: int
    #: The entry's compression method, one of the four `zipfile` writes.
    method: int
    patches: tuple[tuple[int, int], ...]


class _Restorer(NamedTuple):
    """Who a restore called directly names in its `RESTORED` event."""

    id: int
    username: str


_RESTORER: Final = _Restorer(id=1, username="restorer")


#: Every entry's timestamp, so the same spec is the same bytes on every run and a
#: patch printed against one run lands on the same byte in the next.
_EPOCH: Final = (1980, 1, 1, 0, 0, 0)

#: The cover beside the manifest. **Its own bytes, never `tests.helpers.JPEG_BYTES`**:
#: the named cases below patch offsets in the archive this builds, which wrap
#: with its length, so one byte more in the shared fixture moved four of them
#: onto other damage while their ids still named the old cause.
_COVER: Final = b"\xff\xd8\xff" + b"\x00" * 8


def an_archive(spec: ArchiveSpec) -> bytes:
    """The bytes of a backup the spec describes, with a cover beside the manifest."""
    body = json.dumps(spec.manifest)
    manifest = ("[" * spec.depth + body + "]" * spec.depth).encode()
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in ((backup.MANIFEST_NAME, manifest), ("covers/1.jpg", _COVER)):
            entry = zipfile.ZipInfo(name, date_time=_EPOCH)
            # What `writestr` sets for a name given as a string, so the only
            # difference from the archive the property was first run over is
            # the timestamp.
            entry.external_attr = 0o600 << 16
            archive.writestr(entry, data, compress_type=spec.method)
    return patched(buffer.getvalue(), spec.patches)


#: A manifest a backup could have written, with every required table empty and
#: nobody in it, which the shape checks pass and the account check refuses.
_EMPTY_LIBRARY: Final[dict[str, Any]] = {
    "format_version": 1,
    "tables": {
        "books": [],
        "loans": [],
        "notes": [],
        "settings": [],
        "tags": [],
        "user_books": [],
        "users": [],
    },
}


#: A manifest nested this deep, as one named value rather than a drawn integer.
#:
#: **An atom, so a counterexample prints as this number**, and deep enough to
#: pass the parser's stack on any interpreter this runs on: the suite pod's
#: overflowed at under a megabyte of stack, this machine's at about eight. A
#: drawn depth would shrink to wherever one host's stack ends, and the named
#: case would stop reaching the class on the other.
MANIFEST_DEPTH: Final = 400_000

#: A JSON value of any shape, small.
_JSON: Final = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=8),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=6), inner, max_size=3),
    max_leaves=6,
)

#: A manifest as a backup writes one, with every required table and an account
#: or none, plus tables nobody requires; or any JSON value at all.
_MANIFESTS: Final = st.one_of(
    st.builds(
        lambda users, extra: {
            "format_version": backup.FORMAT_VERSION,
            "tables": {**_EMPTY_LIBRARY["tables"], "users": users, **extra},
        },
        st.lists(st.fixed_dictionaries({"id": st.integers(1, 9)}), max_size=2),
        st.dictionaries(st.text(max_size=6), _JSON, max_size=2),
    ),
    _JSON,
)

ARCHIVES: Final = st.builds(
    ArchiveSpec,
    manifest=_MANIFESTS,
    depth=st.just(0) | st.just(MANIFEST_DEPTH),
    method=st.sampled_from([zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA]),
    patches=st.just(()) | PATCHES,
)


def _refusal_of(spec: ArchiveSpec) -> RestoreError | None:
    """What `read_manifest` refused this archive with, or None if it answered."""
    try:
        backup.read_manifest(an_archive(spec))
    except RestoreError as refusal:
        return refusal
    return None


@pytest.mark.property
class TestAnArchiveIsReadOrRefusedByName:
    """`backup.read_manifest` answers a manifest or a `RestoreError`, and nothing
    else, for any archive drawn from a spec.

    **Generated at the upload's seam, as the archive's bytes**, with the
    structure drawn and a few single byte patches beside it: the structure
    reaches the manifest, the patches reach every header and stream no spec
    spells. Thirteen kinds of damage escaped as a 500 the first time this ran;
    they are the named cases in
    `TestAnArchiveTheReaderCannotReadIsRefusedRatherThanA500`.
    """

    @given(spec=ARCHIVES)
    def test_it_answers_the_manifest_or_refuses_by_name(self, spec):
        """**The value is the spec's own**: an undamaged archive answers the
        very manifest written into it, or is refused because that manifest is
        not one a backup writes. "It did not throw" passes a reader that
        returned an empty dict."""
        got = answer_of(backup.read_manifest, an_archive(spec), answers=dict, refuses=RestoreError)
        if spec.patches:
            return
        if got.value is not None:
            assert got.value == spec.manifest
            assert spec.depth == 0
        else:
            assert spec.depth or not _is_a_library(spec.manifest)

    def test_the_generator_still_reaches_an_answer(self):
        witness(ARCHIVES, lambda spec: _refusal_of(spec) is None, reaches="a manifest read")

    def test_the_generator_still_reaches_damage_in_the_entry(self):
        witness(
            ARCHIVES,
            lambda spec: (
                (refusal := _refusal_of(spec)) is not None
                and "could not be read" in str(refusal)
                and not isinstance(refusal.__cause__, json.JSONDecodeError | RecursionError)
            ),
            reaches="an entry the zip reader cannot read",
        )

    def test_the_generator_still_reaches_a_manifest_that_is_not_an_object(self):
        witness(
            ARCHIVES,
            lambda spec: "not the shape" in str(_refusal_of(spec)),
            reaches="valid JSON that is not an object, refused at the manifest step",
        )

    def test_the_generator_still_reaches_a_manifest_past_the_parsers_stack(self):
        """Asked of the refusal's cause, never of the spec: the depth atom
        deflated is refused by the compression ratio before the parser runs,
        and a witness over the spec would call that the class reached."""
        witness(
            ARCHIVES,
            lambda spec: isinstance(getattr(_refusal_of(spec), "__cause__", None), RecursionError),
            reaches="a stored manifest nested past the parser's stack",
        )


def _is_a_library(manifest: object) -> bool:
    """Whether every check after the parse passes this manifest."""
    if not isinstance(manifest, dict) or manifest.get("format_version") != backup.FORMAT_VERSION:
        return False
    tables = manifest.get("tables")
    return (
        isinstance(tables, dict)
        and all(name in tables for name in _EMPTY_LIBRARY["tables"])
        and bool(tables.get("users"))
    )


class TestAnArchiveTheReaderCannotReadIsRefusedRatherThanA500:
    """Every case is a literal the property in `TestAnArchiveIsReadOrRefusedByName`
    printed against the tree before the fix, rebuilt by `an_archive`.

    **Each was a 500 through the restore route**, which says the archive is the
    caller's and so a 400. They are one defect, an enumeration of what reading
    a zip raises that was short by every member it was tested against, and
    `read_manifest` now catches the class rather than a longer list.
    """

    @pytest.mark.parametrize(
        ("spec", "refusal", "cause"),
        [
            pytest.param(
                ArchiveSpec(manifest=[], depth=0, method=0, patches=((80925, 1),)),
                "could not be read",
                (NotImplementedError, "compression method"),
                id="NotImplementedError, an unknown compression method",
            ),
            pytest.param(
                ArchiveSpec(manifest=[], depth=0, method=0, patches=((80923, 64),)),
                "could not be read",
                (NotImplementedError, "strong encryption"),
                id="NotImplementedError, strong encryption",
            ),
            pytest.param(
                ArchiveSpec(manifest=[], depth=0, method=0, patches=((80923, 32),)),
                "could not be read",
                (NotImplementedError, "patched data"),
                id="NotImplementedError, patched data",
            ),
            pytest.param(
                ArchiveSpec(manifest=[], depth=0, method=0, patches=((80923, 1),)),
                "could not be read",
                (RuntimeError, "is encrypted"),
                id="RuntimeError, an entry flagged encrypted",
            ),
            pytest.param(
                ArchiveSpec(manifest=[], depth=0, method=0, patches=((80921, 64),)),
                "not an Endpaper backup",
                (NotImplementedError, "zip file version"),
                id="NotImplementedError on open, a zip version from the future",
            ),
            pytest.param(
                ArchiveSpec(manifest=None, depth=0, method=0, patches=((80925, 1),)),
                "could not be read",
                (zipfile.BadZipFile, "Truncated file header"),
                id="BadZipFile, a truncated header",
            ),
            pytest.param(
                ArchiveSpec(manifest=_EMPTY_LIBRARY, depth=0, method=14, patches=((52, 1),)),
                "could not be read",
                (lzma.LZMAError, "Corrupt input data"),
                id="LZMAError, a corrupt LZMA stream",
            ),
            pytest.param(
                ArchiveSpec(manifest=_EMPTY_LIBRARY, depth=0, method=12, patches=((43, 0),)),
                "could not be read",
                (OSError, "Invalid data stream"),
                id="OSError, a corrupt bzip2 stream",
            ),
            pytest.param(
                ArchiveSpec(manifest=_EMPTY_LIBRARY, depth=0, method=8, patches=((43, 0),)),
                "could not be read",
                (zlib.error, "while decompressing"),
                id="zlib.error, a corrupt deflate stream",
            ),
            pytest.param(
                ArchiveSpec(manifest=_EMPTY_LIBRARY, depth=0, method=0, patches=((43, 0),)),
                "could not be read",
                (zipfile.BadZipFile, "Bad CRC-32"),
                id="BadZipFile, a bad checksum",
            ),
            pytest.param(
                ArchiveSpec(manifest=_EMPTY_LIBRARY, depth=0, method=0, patches=((28, 1),)),
                "could not be read",
                (zipfile.BadZipFile, "Overlapped entries"),
                id="BadZipFile, overlapped entries",
            ),
            pytest.param(
                ArchiveSpec(manifest=_EMPTY_LIBRARY, depth=0, method=0, patches=((26, 0),)),
                "could not be read",
                (zipfile.BadZipFile, "differ"),
                id="BadZipFile, a header naming another file",
            ),
            pytest.param(
                ArchiveSpec(manifest=_EMPTY_LIBRARY, depth=0, method=0, patches=((0, 0),)),
                "could not be read",
                (zipfile.BadZipFile, "Bad magic number"),
                id="BadZipFile, a bad magic number",
            ),
        ],
    )
    def test_a_damaged_archive_is_refused_by_name(self, spec, refusal, cause):
        """Each id names what the case raised before, and the refusal now
        carries it as its cause. **The cause is asserted, not only the
        message**: most kinds of damage share one message, so without it a
        case whose patch lands on other damage passes under an id that is no
        longer true. **By its type and a fragment of what it says**, because
        several kinds share a type: two of these swapped would pass on the
        type alone."""
        kind, says = cause
        with pytest.raises(RestoreError, match=refusal) as caught:
            backup.read_manifest(an_archive(spec))
        assert type(caught.value.__cause__) is kind
        assert says in str(caught.value.__cause__)

    def test_a_manifest_that_is_valid_json_and_not_an_object_is_refused(self):
        """Was `AttributeError` on the first `.get`."""
        spec = ArchiveSpec(manifest=None, depth=0, method=0, patches=())
        with pytest.raises(RestoreError, match="not the shape a backup writes"):
            backup.read_manifest(an_archive(spec))

    def test_a_manifest_nested_past_the_parsers_stack_is_refused(self):
        """Was `RecursionError`. **Stored, so its compression ratio is one**:
        deflated, the same manifest is refused earlier by `_reject_a_bomb` and
        never reaches the parser, which is how a first probe missed it."""
        spec = ArchiveSpec(manifest=_EMPTY_LIBRARY, depth=MANIFEST_DEPTH, method=0, patches=())
        with pytest.raises(RestoreError, match="could not be read") as refusal:
            backup.read_manifest(an_archive(spec))
        assert isinstance(refusal.value.__cause__, RecursionError)


class TestRestoringAnOlderArchive:
    """A backup taken before a migration must still restore.

    Refusing it would make every schema change throw away the library's
    backups, so a column the archive does not carry takes its database
    default. One default lies, and that one is repaired explicitly.
    """

    def test_a_tag_column_the_archive_predates_is_repaired(self, client, admin, library, db):
        from models import Tag

        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        # As an archive written before `is_predefined` existed.
        for row in manifest["tables"]["tags"]:
            row.pop("is_predefined", None)

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )

        db.expire_all()
        fiction = db.query(Tag).filter(Tag.name == "Fiction").one()
        assert fiction.is_predefined is True

    def test_a_tag_the_library_invented_stays_deletable(self, client, admin, library, db):
        """The repair must not adopt every restored tag as a built-in one."""
        from models import Tag

        client.post("/api/books/tags", json={"name": "Holiday reads"}, headers=admin["headers"])
        data = client.get("/api/backup", headers=admin["headers"]).content

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        db.expire_all()
        invented = db.query(Tag).filter(Tag.name == "Holiday reads").one()
        assert invented.is_predefined is False
        assert invented.key is None

    def test_the_key_a_pre_key_archive_lacks_is_repaired(self, client, admin, library, db):
        """Without this the whole curated vocabulary restores as invented.

        A null key is how a renamed tag is recorded, so an archive that predates
        the column would leave every seeded tag looking renamed and a German
        library silently back in English.
        """
        from models import Tag

        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        for row in manifest["tables"]["tags"]:
            row.pop("key", None)

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )

        db.expire_all()
        assert db.query(Tag).filter(Tag.name == "Fiction").one().key == "fiction"

    def test_an_archive_claiming_the_same_key_twice_still_restores(self, client, admin, library, db):
        """It answered **500** before `_parse_row` blanked the key.

        `uq_tags_key` refused the INSERT before `_repair_seeded_tags` could
        rewrite anything, and `routers/backup.py` catches only `RestoreError`,
        so a hand-edited archive took down a restore over a column nobody can
        see and whose value was about to be overwritten. This is the collections
        defect of 2026-08-26 in a second table, which is why it ships with a
        test rather than only a fix.
        """
        from models import Tag

        client.post("/api/books/tags", json={"name": "Holiday reads"}, headers=admin["headers"])
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        for row in manifest["tables"]["tags"]:
            if row["name"] == "Holiday reads":
                row["key"] = "fiction"

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 200
        db.expire_all()
        # The key is on the row the **name** says owns it, not the row the
        # archive claimed it for.
        assert db.query(Tag).filter(Tag.name == "Fiction").one().key == "fiction"
        assert db.query(Tag).filter(Tag.name == "Holiday reads").one().key is None

    def test_a_key_on_a_renamed_row_is_cleared(self, client, admin, library, db):
        """The restore applies the migration's rule, not the archive's claim.

        An archive can carry a key on a row whose name is no longer the seeded
        one, whether it was hand-edited or written by a version whose seed list
        differed. Trusting it would put the seeded word back over a name the
        household chose.
        """
        from models import Tag

        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        for row in manifest["tables"]["tags"]:
            if row["name"] == "Fiction":
                row["name"] = "Stories"

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )

        db.expire_all()
        renamed = db.query(Tag).filter(Tag.name == "Stories").one()
        assert renamed.key is None
        assert renamed.is_predefined is False


class TestRestoringPreHttpsCovers:
    """A restore inserts through Core, so the ORM validator never fires.

    Demonstrated before it was fixed: the ORM path stored `https://` and the
    Core insert stored `http://` from the same value. Restoring an archive
    taken before this release therefore put every blocked cover back, after
    the one-shot migration had just cleaned them, with nothing saying so.
    """

    def restore_with_cover(self, client, admin, library, cover: str | None) -> str | None:
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        for row in manifest["tables"]["instances"]:
            row["cover_url"] = cover

        response = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )
        assert response.status_code == 200, response.text

        session = SessionLocal()
        try:
            restored = session.query(Book).first()
            assert restored is not None
            return restored.cover_url
        finally:
            session.close()

    def test_an_http_cover_in_the_archive_is_upgraded(self, client, admin, library):
        assert (
            self.restore_with_cover(client, admin, library, "http://books.google.com/c.jpg")
            == "https://books.google.com/c.jpg"
        )

    def test_an_uploaded_cover_path_is_left_alone(self, client, admin, library):
        assert self.restore_with_cover(client, admin, library, "/covers/1.jpg") == "/covers/1.jpg"

    def test_a_book_with_no_cover_restores_without_one(self, client, admin, library):
        assert self.restore_with_cover(client, admin, library, None) is None

    @pytest.mark.parametrize(
        "cover",
        [
            "javascript:alert(1)",
            "data:image/svg+xml,<svg/>",
            "//evil.invalid/x.jpg",
            "/api/books/export",
            "/covers/../api/books/export",
        ],
    )
    def test_a_cover_no_image_tag_should_load_is_dropped(self, client, admin, library, cover):
        """An archive is admin-supplied, and an admin is not a reason to trust
        a file: it may have come from another deployment or been edited by
        hand. A Core insert fires no validator, so the restore path has to
        repeat the acceptance rule as well as the scheme upgrade.
        """
        assert self.restore_with_cover(client, admin, library, cover) is None

    def test_a_dropped_cover_does_not_fail_the_restore(self, client, admin, library, db):
        """One odd cover is not a reason to lose the rest of the library."""
        self.restore_with_cover(client, admin, library, "javascript:alert(1)")

        db.expire_all()
        assert db.query(Book).count() > 0


class TestRestoringABlankTextColumn:
    """A restore inserts through Core, so `Instance`'s hook that nulls a blank never
    fires. An archive taken before revision d3f8a1c6b250 holds the blanks that
    revision nulled, and restoring it must not put them back.

    **And it must not null anything else.** The first book of the archive gets
    the blank in all six columns and every other book gets text, padded and
    ending in an ideographic space, so a restore that nulls the whole column
    (the one failure a blank only arm cannot see, and a silent loss of every
    author) reddens on the kept values."""

    KEPT = {
        "subtitle": "  A subtitle  ",
        "author": "Frank Herbert",
        "publisher": "Ace\u3000",
        "description": "\n  Two lines\nof text \t",
        "series_name": "\u3000Dune",
        "contents_note": " The Gift ; The Return\u3000",
    }

    @pytest.mark.parametrize("blank", ["", " \t"])
    def test_a_blank_in_the_archive_is_restored_as_null_and_text_is_kept(self, client, admin, library, blank):
        assert tuple(self.KEPT) == BLANK_IS_NULL
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        rows = sorted(manifest["tables"]["instances"], key=lambda row: row["id"])
        assert len(rows) > 1
        rows[0].update(dict.fromkeys(BLANK_IS_NULL, blank))
        for row in rows[1:]:
            row.update(self.KEPT)
        titles = {row["id"]: row["title"] for row in rows}

        response = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )
        assert response.status_code == 200, response.text

        session = SessionLocal()
        try:
            restored = {
                instance.id: (
                    instance.title,
                    {name: getattr(instance, name) for name in BLANK_IS_NULL},
                )
                for instance in session.query(Instance)
            }
        finally:
            session.close()
        assert restored == {
            row["id"]: (
                titles[row["id"]],
                dict.fromkeys(BLANK_IS_NULL) if row is rows[0] else self.KEPT,
            )
            for row in rows
        }


def taken_before_the_split(manifest: dict) -> dict:
    """The manifest as an archive taken before revision b02c2708987e writes it:
    each book carries its instance's columns, there is no `instances`, and its
    headings, identifiers and links name a book, as
    `taken_before_the_children_moved` says."""
    tables = taken_before_the_children_moved(manifest)["tables"]
    instances = {row["id"]: row for row in tables.pop("instances")}
    for row in tables["books"]:
        described = instances[row.pop("instance_id")]
        row.update({name: value for name, value in described.items() if name != "id"})
    return manifest


class TestRestoringAnArchiveTakenBeforeTheSplit:
    """An archive whose books carry their own description is collapsed by the
    upgrade's own rule (owner, Q189: the same rule restores an old backup)."""

    def restore(self, client, admin, data: bytes, manifest: dict):
        return client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )

    def grouped(
        self, client, admin, make_book, *books: tuple[dict, dict, dict]
    ) -> tuple[bytes, dict, list[int]]:
        """Each book made by its account, then the archive taken before the
        split with every one of them in copy group `g` and its row overridden."""
        ids = [make_book(account["headers"], **made)["id"] for account, made, _row in books]
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = taken_before_the_split(read_manifest(data))
        rows = {row["id"]: row for row in manifest["tables"]["books"]}
        for book_id, (_account, _made, row) in zip(ids, books, strict=True):
            rows[book_id].update({"copy_group": "g", **row})
        return data, manifest, ids

    @staticmethod
    def library() -> tuple[
        dict[int, int], dict[int, tuple[str, str | None]], list[tuple[int, int, bool, str]]
    ]:
        """Each item's instance, each instance's title and description, and the notes."""
        session = SessionLocal()
        try:
            items = {book.id: book.instance_id for book in session.query(Book)}
            described = {row.id: (row.title, row.description) for row in session.query(Instance)}
            notes = [
                (note.book_id, note.user_id, note.is_private, note.content)
                for note in session.query(Note).order_by(Note.book_id)
            ]
        finally:
            session.close()
        return items, described, notes

    def test_a_mixed_group_is_one_instance_with_the_public_description_and_a_note_for_the_private_loser(
        self, client, admin, member, make_book
    ):
        data, manifest, (public, private) = self.grouped(
            client,
            admin,
            make_book,
            (admin, {"title": "Dune"}, {"description": "Ours"}),
            (member, {"title": "Dune", "is_private": True}, {"description": "Mine"}),
        )

        response = self.restore(client, admin, data, manifest)

        assert response.status_code == 200, response.text
        items, described, notes = self.library()
        assert items == {public: public, private: public}
        assert described == {public: ("Dune", "Ours")}
        assert [(book, user, kept, content.splitlines()[1:]) for book, user, kept, content in notes] == [
            (private, member["user"]["id"], True, ["Description: Mine"])
        ]

    def test_an_all_private_group_of_two_adders_is_two_instances(self, client, admin, member, make_book):
        data, manifest, (mine, theirs) = self.grouped(
            client,
            admin,
            make_book,
            (admin, {"title": "Jingo", "is_private": True}, {"description": "A"}),
            (member, {"title": "Jingo", "is_private": True}, {"description": "B"}),
        )

        response = self.restore(client, admin, data, manifest)

        assert response.status_code == 200, response.text
        items, described, notes = self.library()
        assert items == {mine: mine, theirs: theirs}
        assert described == {mine: ("Jingo", "A"), theirs: ("Jingo", "B")}
        assert notes == []

    def test_a_losing_value_on_a_book_nobody_added_is_a_note_for_the_lowest_id_admin(
        self, client, admin, member, make_book
    ):
        data, manifest, (_kept, lost) = self.grouped(
            client,
            admin,
            make_book,
            (admin, {"title": "Eric"}, {"author": "Kept"}),
            (member, {"title": "Eric"}, {"author": "Lost", "added_by_user_id": None}),
        )

        response = self.restore(client, admin, data, manifest)

        assert response.status_code == 200, response.text
        _items, _described, notes = self.library()
        assert [(book, user, content.splitlines()[1:]) for book, user, _kept, content in notes] == [
            (lost, admin["user"]["id"], ["Author: Lost"])
        ]

    @pytest.mark.parametrize(
        "forged",
        [{"instance_id": 1}, {"title": None}, {"id": "1"}, {"copy_group": ["g"]}, {"added_by_user_id": "1"}],
        ids=["an item of an instance", "no title", "a text id", "a list group", "a text adder"],
    )
    def test_a_book_the_converter_cannot_read_is_refused_and_the_library_left_as_it_was(
        self, client, admin, make_book, forged
    ):
        data, manifest, (book_id,) = self.grouped(client, admin, make_book, (admin, {"title": "Dune"}, {}))
        manifest["tables"]["books"].append(manifest["tables"]["books"][0] | {"id": book_id + 1} | forged)

        response = self.restore(client, admin, data, manifest)

        assert response.status_code == 400, response.text
        assert "a book in it cannot be read" in response.json()["detail"]
        session = SessionLocal()
        try:
            assert [book.title for book in session.query(Book)] == ["Dune"]
        finally:
            session.close()

    @pytest.mark.parametrize("forged", [7, "instance_id"], ids=["a number", "a string naming the column"])
    def test_a_book_row_that_is_no_object_is_refused_and_the_library_left_as_it_was(
        self, client, admin, make_book, forged
    ):
        """`in` raises on a number and tests a substring of a string. First, so
        no book row before it ends the question of which side of the split it is."""
        data, manifest, _ids = self.grouped(client, admin, make_book, (admin, {"title": "Dune"}, {}))
        manifest["tables"]["books"].insert(0, forged)

        response = self.restore(client, admin, data, manifest)

        assert response.status_code == 400, response.text
        assert "a book in it cannot be read" in response.json()["detail"]
        session = SessionLocal()
        try:
            assert [book.title for book in session.query(Book)] == ["Dune"]
        finally:
            session.close()

    def test_a_kept_value_takes_an_id_above_every_note_the_archive_carries(
        self, client, admin, member, db, make_book
    ):
        """On Postgres the note counter is raised only after the inserts, so a
        kept value it numbered would take the archived note's id and fail."""
        public = make_book(admin["headers"], title="Dune")["id"]
        private = make_book(member["headers"], title="Dune", is_private=True)["id"]
        client.post(f"/api/books/{public}/notes", json={"content": "Lent to Ana"}, headers=admin["headers"])
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = taken_before_the_split(read_manifest(data))
        for row in manifest["tables"]["books"]:
            row.update(copy_group="g", description="Ours" if row["id"] == public else "Mine")
        (archived,) = manifest["tables"]["notes"]
        # The id a forgotten counter issues first, so a kept value left to it collides.
        archived["id"] = 1
        _forget_every_id_counter(db)

        response = self.restore(client, admin, data, manifest)

        assert response.status_code == 200, response.text
        _items, _described, notes = self.library()
        assert [(book, content.splitlines()[-1]) for book, _user, _kept, content in notes] == [
            (public, "Lent to Ana"),
            (private, "Description: Mine"),
        ]

    def test_a_blank_on_the_winner_loses_to_a_value_as_it_did_at_the_upgrade(self, client, admin, make_book):
        """The revisions before the split had nulled every blank, so the
        upgrade never saw one win: cleaned after `collapse`, it would."""
        data, manifest, (first, _second) = self.grouped(
            client,
            admin,
            make_book,
            (admin, {"title": "Mort"}, {"author": "  "}),
            (admin, {"title": "Mort"}, {"author": "Pratchett"}),
        )

        response = self.restore(client, admin, data, manifest)

        assert response.status_code == 200, response.text
        session = SessionLocal()
        try:
            assert [(row.id, row.author) for row in session.query(Instance)] == [(first, "Pratchett")]
            assert session.query(Note).count() == 0
        finally:
            session.close()

    def test_a_book_row_gives_up_exactly_the_columns_the_split_the_isbn_and_the_cover_moved(self):
        """`instances` holds what `collapse`, `move_isbn` and `move_cover` placed there,
        and the columns e8c4b19a2f6d and a871c0e5d505 added, which no book row held, and
        nothing more. Such an archive restores null in both. `copy_group` moved nowhere:
        the instance says it."""
        moved = set(MOVED) | (set(MOVED_WITH_THE_ISBN) - {"copy_group"}) | set(MOVED_WITH_THE_COVER)
        added = {"id", ADDED_WITH_THE_TYPED_CATALOGUE, ADDED_WITH_THE_CONTENTS_NOTE}
        assert set(Instance.__table__.c.keys()) - added == moved, (
            "`instances` gained or lost a column after revision a871c0e5d505. A book row of an"
            " archive taken before d2f18f1aa623 gives up only the `MOVED` of it and of e5d608a3183d and"
            " b02c2708987e, so the revision that changed `instances` must chain its own conversion"
            " after `backup._forget_a_typed_catalogue_the_archive_lacks`, and add its names to this"
            " comparison."
        )


def taken_before_the_isbn_moved(manifest: dict) -> dict:
    """The manifest as an archive taken between revisions b02c2708987e and
    e5d608a3183d writes it: each book carries its instance's ISBN and a
    `copy_group`, no instance carries one, and its headings, identifiers and
    links name a book, as `taken_before_the_children_moved` says."""
    tables = taken_before_the_children_moved(manifest)["tables"]
    isbns = {row["id"]: row.pop("isbn") for row in tables["instances"]}
    for row in tables["books"]:
        row.update(isbn=isbns[row["instance_id"]], copy_group=None)
    return manifest


class TestRestoringAnArchiveTakenBeforeTheIsbnMoved:
    """An archive whose books carry their own ISBN gives it to their instance by
    the upgrade's own `move_isbn` (owner, Q189, as for the split)."""

    def restore(self, client, admin, data: bytes, manifest: dict):
        return client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )

    @staticmethod
    def library() -> tuple[dict[int, str | None], list[tuple[int, int, bool, str]]]:
        """Each instance's ISBN, and the notes."""
        session = SessionLocal()
        try:
            isbns = {row.id: row.isbn for row in session.query(Instance)}
            notes = [
                (note.book_id, note.user_id, note.is_private, note.content)
                for note in session.query(Note).order_by(Note.book_id)
            ]
        finally:
            session.close()
        return isbns, notes

    def test_each_instance_takes_its_items_isbn(self, client, admin, make_book):
        dune = make_book(admin["headers"], title="Dune", isbn="9780441013593")["id"]
        mort = make_book(admin["headers"], title="Mort")["id"]
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = taken_before_the_isbn_moved(read_manifest(data))

        response = self.restore(client, admin, data, manifest)

        assert response.status_code == 200, response.text
        assert self.library() == ({dune: "9780441013593", mort: None}, [])

    def test_a_public_items_isbn_wins_and_a_private_items_own_is_its_adders_note(
        self, client, admin, member, make_book
    ):
        public = make_book(admin["headers"], title="Dune", isbn="9780441013593")["id"]
        copy = client.post(f"/api/books/{public}/copies", json={}, headers=member["headers"]).json()["id"]
        client.patch(f"/api/books/{copy}/privacy", json={"is_private": True}, headers=member["headers"])
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = taken_before_the_isbn_moved(read_manifest(data))
        rows = {row["id"]: row for row in manifest["tables"]["books"]}
        rows[copy]["isbn"] = "9780306406157"

        response = self.restore(client, admin, data, manifest)

        assert response.status_code == 200, response.text
        isbns, notes = self.library()
        assert isbns == {public: "9780441013593"}
        assert [(book, user, kept, content.splitlines()[1:]) for book, user, kept, content in notes] == [
            (copy, member["user"]["id"], True, ["ISBN: 9780306406157"])
        ]

    def test_a_private_items_isbn_never_fills_a_public_instance_that_has_none(
        self, client, admin, member, make_book
    ):
        """The restore twin of the upgrade's audience arm (owner, Q189): the
        private value stays its adder's note and never becomes public."""
        public = make_book(admin["headers"], title="Dune")["id"]
        copy = client.post(f"/api/books/{public}/copies", json={}, headers=member["headers"]).json()["id"]
        client.patch(f"/api/books/{copy}/privacy", json={"is_private": True}, headers=member["headers"])
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = taken_before_the_isbn_moved(read_manifest(data))
        rows = {row["id"]: row for row in manifest["tables"]["books"]}
        rows[copy]["isbn"] = "9780306406157"

        response = self.restore(client, admin, data, manifest)

        assert response.status_code == 200, response.text
        isbns, notes = self.library()
        assert isbns == {public: None}
        assert [(book, user, kept, content.splitlines()[1:]) for book, user, kept, content in notes] == [
            (copy, member["user"]["id"], True, ["ISBN: 9780306406157"])
        ]

    @pytest.mark.parametrize(
        "forged",
        [{"isbn": 7}, {"instance_id": "1"}, {"id": "1"}, {"added_by_user_id": "1"}],
        ids=["a number for an isbn", "a text instance", "a text id", "a text adder"],
    )
    def test_a_book_the_converter_cannot_read_is_refused_and_the_library_left_as_it_was(
        self, client, admin, make_book, forged
    ):
        book_id = make_book(admin["headers"], title="Dune", isbn="9780441013593")["id"]
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = taken_before_the_isbn_moved(read_manifest(data))
        manifest["tables"]["books"][0].update(forged)

        response = self.restore(client, admin, data, manifest)

        assert response.status_code == 400, response.text
        assert "a book in it cannot be read" in response.json()["detail"]
        session = SessionLocal()
        try:
            assert [(book.id, book.isbn) for book in session.query(Book)] == [(book_id, "9780441013593")]
        finally:
            session.close()


def taken_before_the_children_moved(manifest: dict) -> dict:
    """The manifest as an archive taken before revision fa51feae1ebc writes it:
    each heading, suggested heading, identifier and link on every item of its
    instance, naming the Book, as that revision's downgrade puts it. The lowest
    id item keeps the row's id; a copy onto another item takes a new one."""
    tables = manifest["tables"]
    items: dict[int, list[int]] = {}
    for row in sorted(tables["books"], key=lambda row: row["id"]):
        items.setdefault(row["instance_id"], []).append(row["id"])
    for table in MOVED_TO_THE_INSTANCE:
        rows = tables.get(table) or []
        issued = max((row["id"] for row in rows), default=0)
        moved = []
        for row in rows:
            first, *others = items[row.pop("instance_id")]
            moved.append({**row, "book_id": first})
            for offset, other in enumerate(others, start=1):
                moved.append({**row, "id": issued + offset, "book_id": other})
            issued += len(others)
        tables[table] = moved
    return manifest


class TestRestoringAnArchiveTakenBeforeTheChildrenMoved:
    """An archive whose headings, identifiers and links name a book moves them
    to the instance by the upgrade's own `move_children` (owner, Q189, as for
    the split and the ISBN)."""

    def restore(self, client, admin, data: bytes, manifest: dict):
        return client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )

    @staticmethod
    def library() -> tuple[list[tuple[Any, ...]], list[tuple[int, int, bool, list[str]]]]:
        """Each heading, identifier and link as `(id, instance, value)`, and the notes."""
        session = SessionLocal()
        try:
            rows = [
                *((row.id, row.instance_id, row.number) for row in session.query(Classification)),
                *((row.id, row.instance_id, row.value) for row in session.query(BookIdentifier)),
                *((row.id, row.instance_id, row.url) for row in session.query(OnlineLink)),
            ]
            notes = [
                (note.book_id, note.user_id, note.is_private, note.content.splitlines()[1:])
                for note in session.query(Note).order_by(Note.book_id)
            ]
        finally:
            session.close()
        return rows, notes

    @staticmethod
    def describe(db, book_id: int) -> None:
        """A heading, an identifier and a link on the book's instance."""
        instance_id = db.get_one(Book, book_id).instance_id
        db.add(Classification(instance_id=instance_id, scheme=ClassificationScheme.DDC, number="004"))
        db.add(BookIdentifier(instance_id=instance_id, scheme=BookIdentifierScheme.ASIN, value="B00J4YQKHY"))
        db.add(OnlineLink(instance_id=instance_id, url="https://a.example/1"))
        db.commit()

    def test_each_row_returns_to_its_instance_with_its_id(self, client, admin, member, make_book, db):
        """A copy carries its instance's rows in such an archive, so the
        restore folds the repeats back into one."""
        book_id = make_book(admin["headers"], title="Dune")["id"]
        client.post(f"/api/books/{book_id}/copies", json={}, headers=member["headers"])
        self.describe(db, book_id)
        before, _notes = self.library()
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = taken_before_the_children_moved(read_manifest(data))
        assert len(manifest["tables"]["online_links"]) == 2

        response = self.restore(client, admin, data, manifest)

        assert response.status_code == 200, response.text
        assert self.library() == (before, [])

    def test_a_private_copys_own_rows_are_its_adders_note_and_never_reach_the_public_instance(
        self, client, admin, member, make_book, db
    ):
        public = make_book(admin["headers"], title="Dune")["id"]
        copy = client.post(f"/api/books/{public}/copies", json={}, headers=member["headers"]).json()["id"]
        client.patch(f"/api/books/{copy}/privacy", json={"is_private": True}, headers=member["headers"])
        self.describe(db, public)
        before, _notes = self.library()
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = taken_before_the_children_moved(read_manifest(data))
        headings = manifest["tables"]["classifications"]
        headings.append(
            headings[0] | {"id": max(row["id"] for row in headings) + 1, "book_id": copy, "number": "831"}
        )

        response = self.restore(client, admin, data, manifest)

        assert response.status_code == 200, response.text
        assert self.library() == (before, [(copy, member["user"]["id"], True, ["Heading: ddc 831"])])

    @pytest.mark.parametrize(
        "forged",
        [{"book_id": "1"}, {"book_id": 999_999}, {"number": 7}, {"instance_id": 1}, {"id": "1"}],
        ids=[
            "a text book",
            "a book the archive lacks",
            "a number for a number",
            "an instance beside",
            "a text id",
        ],
    )
    def test_a_row_the_converter_cannot_read_is_refused_and_the_library_left_as_it_was(
        self, client, admin, make_book, db, forged
    ):
        book_id = make_book(admin["headers"], title="Dune")["id"]
        self.describe(db, book_id)
        before = self.library()
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = taken_before_the_children_moved(read_manifest(data))
        manifest["tables"]["classifications"][0].update(forged)

        response = self.restore(client, admin, data, manifest)

        assert response.status_code == 400, response.text
        assert "one of them cannot be read" in response.json()["detail"]
        assert self.library() == before


def taken_before_the_cover_moved(manifest: dict, covers: dict[int, str]) -> dict:
    """The manifest as an archive taken before revision d2f18f1aa623 writes it:
    each book carries its own `cover_url`, `covers` or none, and no instance
    carries one. The files go in beside it, named by Book."""
    tables = manifest["tables"]
    for row in tables["instances"]:
        row.pop("cover_url", None)
    for row in tables["books"]:
        row["cover_url"] = covers.get(row["id"])
    return manifest


class TestRestoringAnArchiveTakenBeforeTheCoverMoved:
    """An archive whose books carry their own cover gives it to their instance
    by the upgrade's own `move_cover` (owner, Q189, as for the split), and
    renames each held file from its Book to its instance before writing any."""

    def restore(self, client, admin, data: bytes, manifest: dict, files: dict[str, bytes]):
        archived = {f"{backup.COVERS_PREFIX}{name}": body for name, body in files.items()}
        return client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest, archived), "application/zip")},
            headers=admin["headers"],
        )

    @staticmethod
    def on_disk(covers_dir) -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in sorted(covers_dir.iterdir())}

    @staticmethod
    def covers() -> dict[int, str | None]:
        session = SessionLocal()
        try:
            return {row.id: row.cover_url for row in session.query(Instance)}
        finally:
            session.close()

    def test_a_file_named_by_a_book_whose_id_another_instance_holds_is_restored_under_its_own_instance(
        self, client, admin, member, make_book, covers_dir
    ):
        """Book 2 is a copy in instance 1, and instance 2 is another work whose
        cover is Book 3's: `2.jpg`, Book 2's file in the archive, written under its own
        name would be instance 2's cover."""
        dune = make_book(admin["headers"], title="Dune")
        copy = client.post(f"/api/books/{dune['id']}/copies", json={}, headers=member["headers"]).json()
        mort = make_book(admin["headers"], title="Mort")["id"]
        session = SessionLocal()
        try:
            ids = (copy["id"], mort, session.get_one(Book, mort).instance_id)
        finally:
            session.close()
        assert ids == (2, 3, 2), "the ids this case is about did not arise"
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = taken_before_the_cover_moved(
            read_manifest(data), {1: "/covers/1.jpg", 2: "/covers/2.jpg", 3: "/covers/3.png"}
        )

        response = self.restore(
            client, admin, data, manifest, {"1.jpg": JPEG_BYTES, "2.jpg": JPEG_BYTES, "3.png": PNG_BYTES}
        )

        assert response.status_code == 200, response.text
        assert self.on_disk(covers_dir) == {"1.jpg": JPEG_BYTES, "2.png": PNG_BYTES}
        version = {body: hashlib.sha256(body).hexdigest()[:8] for body in (JPEG_BYTES, PNG_BYTES)}
        assert self.covers() == {
            1: f"/covers/1.jpg?v={version[JPEG_BYTES]}",
            2: f"/covers/2.png?v={version[PNG_BYTES]}",
        }

    def test_a_losing_file_whose_bytes_differ_becomes_a_further_image_of_its_item(
        self, client, admin, member, make_book, covers_dir
    ):
        dune = make_book(admin["headers"], title="Dune")["id"]
        copy = client.post(f"/api/books/{dune}/copies", json={}, headers=member["headers"]).json()["id"]
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = taken_before_the_cover_moved(
            read_manifest(data), {dune: f"/covers/{dune}.jpg", copy: f"/covers/{copy}.png"}
        )

        response = self.restore(
            client, admin, data, manifest, {f"{dune}.jpg": JPEG_BYTES, f"{copy}.png": PNG_BYTES}
        )

        assert response.status_code == 200, response.text
        session = SessionLocal()
        try:
            [image] = session.query(CoverImage).all()
            images = [(image.book_id, image.extension)]
            notes = [(note.book_id, note.content.splitlines()[1:]) for note in session.query(Note)]
        finally:
            session.close()
        assert images == [(copy, "png")]
        assert self.on_disk(covers_dir) == {f"{dune}.jpg": JPEG_BYTES, f"image_{image.id}.png": PNG_BYTES}
        assert notes == [(copy, ["Cover: an uploaded image, kept among this copy's further images"])]

    def test_a_book_naming_another_books_file_takes_none_of_its_bytes(
        self, client, admin, member, make_book, covers_dir
    ):
        """Dune's archived URL names the diary's file, which the route served
        only under the diary's read rule. Dune's instance takes no file and its
        copy keeps no image of it."""
        dune = make_book(admin["headers"], title="Dune")["id"]
        copy = client.post(f"/api/books/{dune}/copies", json={}, headers=admin["headers"]).json()["id"]
        diary = make_book(member["headers"], title="A diary", is_private=True)["id"]
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = taken_before_the_cover_moved(
            read_manifest(data),
            {dune: f"/covers/{diary}.png", copy: f"/covers/{diary}.png", diary: f"/covers/{diary}.png"},
        )

        response = self.restore(client, admin, data, manifest, {f"{diary}.png": PNG_BYTES})

        assert response.status_code == 200, response.text
        session = SessionLocal()
        try:
            dunes = session.get_one(Book, dune).instance_id
            diaries = session.get_one(Book, diary).instance_id
            images = session.query(CoverImage).count()
        finally:
            session.close()
        assert self.covers()[dunes] is None
        assert self.on_disk(covers_dir) == {f"{diaries}.png": PNG_BYTES}
        assert images == 0

    def test_a_book_whose_cover_is_not_text_is_refused_and_the_library_left_as_it_was(
        self, client, admin, make_book
    ):
        make_book(admin["headers"], title="Dune")
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = taken_before_the_cover_moved(read_manifest(data), {})
        manifest["tables"]["books"][0]["cover_url"] = 7

        response = self.restore(client, admin, data, manifest, {})

        assert response.status_code == 400, response.text
        assert "shared one cover" in response.json()["detail"]
        assert self.covers() == {1: None}


class TestRestoringAnInstanceNoItemHolds:
    def test_it_is_swept(self, client, admin, library):
        """Only a hand edited archive carries one; the restore's inserts pass no listener."""
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        rows = manifest["tables"]["instances"]
        orphan = max(row["id"] for row in rows) + 1
        rows.append(rows[0] | {"id": orphan, "title": "Nobody's"})

        response = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )

        assert response.status_code == 200, response.text
        session = SessionLocal()
        try:
            assert session.get(Instance, orphan) is None
        finally:
            session.close()


class TestRestoringABlankCurrency:
    """A write never stores a blank `purchase_currency`, so only an archive brings
    one, and the statistics page would print it as a total with no code rather
    than counting the copy as priced without a currency. A code is kept as it is."""

    @pytest.mark.parametrize("blank", ["", "  "])
    def test_a_blank_currency_is_restored_as_null_and_a_code_is_kept(self, client, admin, library, blank):
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        rows = sorted(manifest["tables"]["books"], key=lambda row: row["id"])
        assert len(rows) > 1
        rows[0]["purchase_currency"] = blank
        for row in rows[1:]:
            row["purchase_currency"] = "EUR"

        response = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )
        assert response.status_code == 200, response.text

        session = SessionLocal()
        try:
            restored = {book.id: book.purchase_currency for book in session.query(Book)}
        finally:
            session.close()
        assert restored == {row["id"]: None if row is rows[0] else "EUR" for row in rows}


class TestRestoringANul:
    """SQLite stores a NUL and Postgres text cannot hold one, so an archive taken
    on SQLite before the request door refused one could not be restored onto
    Postgres at all: the insert failed and the restore answered 500."""

    def test_a_nul_in_the_archive_is_dropped_and_the_text_around_it_kept(self, client, admin, library):
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        book = next(row for row in manifest["tables"]["books"] if row["id"] == library["book"]["id"])
        instance = next(row for row in manifest["tables"]["instances"] if row["id"] == book["instance_id"])
        instance.update(title="Du\x00ne", description="\x00")
        manifest["tables"]["notes"][0]["content"] = "Lent\x00 to Ana"

        response = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )
        assert response.status_code == 200, response.text

        session = SessionLocal()
        try:
            restored = session.get(Book, library["book"]["id"])
            assert restored is not None
            assert (restored.title, restored.description) == ("Dune", None)
            assert [note.content for note in session.query(Note)] == ["Lent to Ana"]
        finally:
            session.close()

    def test_each_drop_is_logged_by_its_column_and_never_its_value(self, client, admin, library, caplog):
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        book = next(row for row in manifest["tables"]["books"] if row["id"] == library["book"]["id"])
        instance = next(row for row in manifest["tables"]["instances"] if row["id"] == book["instance_id"])
        instance["title"] = "Du\x00ne"

        with caplog.at_level(logging.WARNING, logger="endpaper.backup"):
            response = client.post(
                "/api/backup/restore",
                params={"confirm": True},
                files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
                headers=admin["headers"],
            )
        assert response.status_code == 200, response.text

        dropped = [record.getMessage() for record in caplog.records if "NUL" in record.getMessage()]
        assert dropped == ["Dropped a NUL from instances.title in the archive"]


class TestADecompressionBomb:
    """The upload cap bounds the compressed size, and zip compresses.

    Measured: a 1.38 MB archive with a padded manifest and one enormous cover
    entry drove peak memory to 1.8 GB, against a pod limited to 512Mi. That is
    an OOMKill from a file that passes every other check.
    """

    #: Written a megabyte at a time rather than as one `b"\0" * padding`.
    #: `padding` is `MAX_UNCOMPRESSED_BYTES + 1`, a gigabyte, and that literal
    #: was resident in the test process while it was compressed: measured at
    #: +930 MB on the worker that runs this file, which is most of a CI job's
    #: 2Gi and is what OOMKilled `test:backend` on every pipeline from
    #: 2026-08-31. The test that proves a decompression bomb is refused was
    #: itself the bomb. Peak is now the chunk plus the compressed output, both
    #: about a megabyte.
    #:
    #: `archive.open(..., "w")` streams, and `_reject_a_bomb` reads `file_size`
    #: from the central directory, which zipfile fills in from what was actually
    #: written. So the archive this builds still declares the full gigabyte.
    _CHUNK = 1024 * 1024

    def _bomb(self, manifest: dict, padding: int) -> bytes:
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(backup.MANIFEST_NAME, json.dumps(manifest))
            # Zeroes compress to almost nothing and expand to all of it.
            zeroes = b"\0" * self._CHUNK
            whole, rest = divmod(padding, self._CHUNK)
            with archive.open("covers/1.jpg", "w") as entry:
                for _ in range(whole):
                    entry.write(zeroes)
                entry.write(b"\0" * rest)
        return buffer.getvalue()

    def test_an_archive_that_expands_too_far_is_refused(self, client, admin, library):
        data = client.get("/api/backup", headers=admin["headers"]).content
        bomb = self._bomb(read_manifest(data), backup.MAX_UNCOMPRESSED_BYTES + 1)

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", bomb, "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 400
        assert "expands" in res.json()["detail"]

    def test_an_absurd_compression_ratio_is_refused(self, client, admin, library):
        """A real backup of JSON and JPEGs does not compress a hundredfold."""
        data = client.get("/api/backup", headers=admin["headers"]).content
        bomb = self._bomb(read_manifest(data), 50 * 1024 * 1024)

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", bomb, "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 400

    def test_it_is_refused_before_anything_is_read(self, client, admin, library, db):
        """Reading is what costs the memory, so the check precedes it."""
        data = client.get("/api/backup", headers=admin["headers"]).content
        before = db.query(Book).count()
        bomb = self._bomb(read_manifest(data), backup.MAX_UNCOMPRESSED_BYTES + 1)

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", bomb, "application/zip")},
            headers=admin["headers"],
        )

        db.expire_all()
        assert db.query(Book).count() == before

    def test_no_entry_is_opened_before_the_bomb_is_refused(self, monkeypatch):
        """The manifest is an entry too, and opening one is what inflates it.

        The other cases here put the bomb in a cover, so a manifest read moved
        above the check still ends in the same refusal. `ZipFile.read` goes
        through `ZipFile.open`, so spying on `open` sees either spelling.
        """
        bomb = self._bomb({}, 2 * self._CHUNK)
        opened: list[str] = []
        real_open = zipfile.ZipFile.open

        def spy(archive, name, *args, **kwargs):
            opened.append(name if isinstance(name, str) else name.filename)
            return real_open(archive, name, *args, **kwargs)

        monkeypatch.setattr(zipfile.ZipFile, "open", spy)

        with pytest.raises(RestoreError):
            backup.read_manifest(bomb)

        assert opened == []

    def test_an_ordinary_backup_is_not_mistaken_for_one(self, client, admin, library):
        data = client.get("/api/backup", headers=admin["headers"]).content

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 200


class TestRestoreEndsLiveSessions:
    """A restore replaces the users table wholesale, so the id a live token
    names may afterwards belong to somebody else."""

    def test_a_token_issued_before_the_restore_stops_working(self, client, admin, library):
        data = client.get("/api/backup", headers=admin["headers"]).content
        assert client.get("/auth/me", headers=admin["headers"]).status_code == 200

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        assert client.get("/auth/me", headers=admin["headers"]).status_code == 401

    def test_signing_in_again_works(self, client, admin, library):
        """Ending the session must not end the account."""
        data = client.get("/api/backup", headers=admin["headers"]).content
        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        assert client.get("/auth/me", headers=_sign_in(client, admin)).status_code == 200

    def test_the_archives_own_epoch_does_not_win(self, client, admin, library):
        """The settings table is part of the backup, so a restore writes an old
        epoch back. The bump has to land after that, or a pre-restore token
        starts verifying again."""
        data = client.get("/api/backup", headers=admin["headers"]).content
        for _ in range(2):
            client.post(
                "/api/backup/restore",
                params={"confirm": True},
                files={"file": ("backup.zip", data, "application/zip")},
                headers=admin["headers"],
            )
        assert client.get("/auth/me", headers=admin["headers"]).status_code == 401

    def test_an_archive_without_an_epoch_restores_over_a_library_with_one(self, client, admin, library):
        """Every request reads the epoch row into the route's session, and the
        restore replaces `settings` through Core behind it. An archive taken
        before the first restore holds no epoch row, so a bump that trusted the
        held row would update nothing and answer 500. Runs on the Postgres arm
        by this node id too."""
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        manifest["tables"]["settings"] = [
            row for row in manifest["tables"]["settings"] if row["key"] != SettingKey.TOKEN_EPOCH.value
        ]
        data = rewrite(data, manifest)
        assert _restore(client, admin, data).status_code == 200
        signed_in = {**admin, "headers": _sign_in(client, admin)}

        again = _restore(client, signed_in, data)

        assert again.status_code == 200, again.text
        assert client.get("/auth/me", headers=signed_in["headers"]).status_code == 401


class TestCollectionsSurvive:
    """Added after `FORMAT_VERSION` 1, so an archive predating them restores as
    a library with none rather than being refused."""

    def test_a_round_trip_returns_the_collection_and_its_books(self, client, admin, library, db):
        from models import Collection

        shelf = client.post("/api/collections", json={"name": "Ebooks"}, headers=admin["headers"]).json()
        client.patch(
            f"/api/books/{library['book']['id']}/collection",
            json={"collection_id": shelf["id"]},
            headers=admin["headers"],
        )
        data = client.get("/api/backup", headers=admin["headers"]).content

        client.delete(f"/api/collections/{shelf['id']}", headers=admin["headers"])
        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        assert [row.name for row in db.query(Collection).all()] == ["Ebooks"]
        assert db.get(Book, library["book"]["id"]).collection_id is not None

    def test_a_round_trip_keeps_a_reserved_collection_reserved(self, client, admin, db):
        """The column's server default is `open`, so a restore that dropped it
        would reopen every reserved shelf for lending and report a clean run."""
        from models import Collection

        shelf = client.post("/api/collections", json={"name": "Reference"}, headers=admin["headers"]).json()
        mark = f"/api/collections/{shelf['id']}/access"
        client.put(mark, json={"access": "reserved"}, headers=admin["headers"])
        data = client.get("/api/backup", headers=admin["headers"]).content

        client.put(mark, json={"access": "open"}, headers=admin["headers"])
        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        db.expire_all()
        assert [row.access for row in db.query(Collection).all()] == ["reserved"]

    def test_a_round_trip_keeps_a_restricted_collection_restricted(self, client, admin, db):
        """A restore that dropped the mark would show the library's private
        shelf to every member, with a clean report."""
        from models import Collection

        shelf = client.post("/api/collections", json={"name": "Archive"}, headers=admin["headers"]).json()
        mark = f"/api/collections/{shelf['id']}/access"
        client.put(mark, json={"access": "restricted"}, headers=admin["headers"])
        data = client.get("/api/backup", headers=admin["headers"]).content

        client.put(mark, json={"access": "open"}, headers=admin["headers"])
        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        db.expire_all()
        assert [row.access for row in db.query(Collection).all()] == ["restricted"]

    def test_the_report_counts_them(self, client, admin, library):
        """A **non-zero** assertion, deliberately. The sibling test below asks
        for 0 from an archive that has none, and it passed identically whether
        or not the handler wired the field up at all: `RestoreResult.collections`
        defaults to 0, so the endpoint reported a clean restore while dropping
        every shelf label. Only a count that has to arrive can catch that.
        """
        client.post("/api/collections", json={"name": "Ebooks"}, headers=admin["headers"])
        client.post("/api/collections", json={"name": "Sold"}, headers=admin["headers"])
        data = client.get("/api/backup", headers=admin["headers"]).content

        body = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        ).json()

        assert body["collections"] == 2

    def test_an_archive_written_before_collections_existed_still_restores(self, client, admin, library):
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        del manifest["tables"]["collections"]
        for row in manifest["tables"]["books"]:
            row.pop("collection_id", None)

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 200
        assert res.json()["collections"] == 0


class TestRestoringTheCollectionFold:
    """`collections.name_folded` is derived, and a restore does not derive it.

    `restore()` inserts through Core, so `Collection._fold_the_name` never
    fires. `_parse_row` recomputes the value instead, which is the same reason
    the `cover_url` block beside it exists.
    """

    def test_an_archive_written_before_the_fold_existed_still_restores(self, client, admin, library, db):
        """The column is NOT NULL, so without the recompute this is an
        `IntegrityError`, which is not `RestoreError`, so the route answers 500
        and the library's older backups become unrestorable."""
        from models import Collection

        client.post("/api/collections", json={"name": "Ästhetik"}, headers=admin["headers"])
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        for row in manifest["tables"]["collections"]:
            row.pop("name_folded", None)

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 200, res.text
        db.expire_all()
        assert db.query(Collection).one().name_folded == "ästhetik"

    def test_a_fold_that_disagrees_with_its_name_is_recomputed(self, client, admin, library, db):
        """The unique index catches two rows folding the same. It can never
        catch one row folding wrongly, and an archive is a file an admin was
        handed rather than a file the app wrote."""
        from models import Collection

        client.post("/api/collections", json={"name": "Ästhetik"}, headers=admin["headers"])
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        for row in manifest["tables"]["collections"]:
            row["name_folded"] = "something else entirely"

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )

        db.expire_all()
        assert db.query(Collection).one().name_folded == "ästhetik"

    def test_a_name_that_is_not_text_is_refused(self, client, admin, library, db):
        """The recompute used to be guarded by `isinstance(name, str)`, so a
        non-string name skipped it and the archive's own fold stood.

        SQLite's TEXT affinity then converts quietly. Measured against the real
        column types: `{"name": 1}` and `{"name": true}` both insert as the
        string `'1'`, so two collections a reader cannot tell apart pass
        `uq_collections_name_folded` while their folds describe no name at all.
        The unique index cannot catch it, because the folds differ. This is the
        sibling of the test above and the one that reaches the guard: that one
        leaves `name` a string, so it never did.
        """
        client.post("/api/collections", json={"name": "Ästhetik"}, headers=admin["headers"])
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        manifest["tables"]["collections"][0]["name"] = 1

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 400, res.text
        assert "not text" in res.json()["detail"]

    def test_two_collections_folding_the_same_are_refused(self, client, admin, library, db):
        """Only an archive taken before `e7b3d02a5c94` can hold such a pair,
        which is the same archive the recompute exists to keep restorable.
        Recomputing keeps the missing column restorable and cannot keep the
        pair restorable: the pair is what the new index forbids.

        Without the check the insert raises `IntegrityError`, which is not
        `RestoreError`, so the route answers 500 rather than the 400 it
        promises and names neither collection.
        """
        client.post("/api/collections", json={"name": "Ästhetik"}, headers=admin["headers"])
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        rows = manifest["tables"]["collections"]
        twin = dict(rows[0])
        twin["id"] = max(int(row["id"]) for row in rows) + 1
        twin["name"] = "ästhetik"
        # Exactly a pre-revision archive: the column the pair predates.
        for row in (*rows, twin):
            row.pop("name_folded", None)
        rows.append(twin)

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 400, res.text
        detail = res.json()["detail"]
        assert "Ästhetik" in detail
        assert "ästhetik" in detail

    def test_two_collections_spelled_identically_are_refused(self, client, admin, library, db):
        """The sibling of the test above, and the one an earlier guard missed.

        That guard compared the stored spelling rather than the fold, so a pair
        differing in case was caught and a pair spelled **identically** was
        waved through. The unique index is on the fold, so the identical pair
        collides just the same, and what came back was a 500 naming neither
        collection: exactly the outcome the refusal exists to replace.

        Reachable because a hand edited archive is not required to be self
        consistent, which is the same assumption
        `test_a_name_that_is_not_text_is_refused` turns on.
        """
        client.post("/api/collections", json={"name": "Fiction"}, headers=admin["headers"])
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        rows = manifest["tables"]["collections"]
        twin = dict(rows[0])
        twin["id"] = max(int(row["id"]) for row in rows) + 1
        rows.append(twin)

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 400, res.text
        assert "Fiction" in res.json()["detail"]

    def test_a_hostile_name_cannot_flood_the_error_body(self, client, admin, library, db):
        """Both refusals quote a name the archive supplied, and `repr` then
        `json.dumps` amplify it about twenty times on the way out. The manifest
        parse is unbounded at 1 GiB, which is pre-existing; this is the
        amplification on top of it, and it costs one slice."""
        client.post("/api/collections", json={"name": "Fiction"}, headers=admin["headers"])
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        rows = manifest["tables"]["collections"]
        twin = dict(rows[0])
        twin["id"] = max(int(row["id"]) for row in rows) + 1
        twin["name"] = "F" * 100_000
        rows[0]["name"] = "F" * 100_000
        rows.append(twin)

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 400, res.text
        # Two names at 120 characters each, plus the sentence around them.
        assert len(res.json()["detail"]) < 500

    def test_a_tag_name_is_left_alone(self, client, admin, library, db):
        """`tags` has a `name` too and no fold. Keyed on the column being in
        the table, not on the row having a name.

        **The two named properties, not the whole row.** This asserted an exact
        dict and so failed the day `tags.key` was added, for a reason that has
        nothing to do with a tag's name being left alone: any column added to
        this table would have broken it, forever, while the thing it is named
        for still held.
        """
        row = backup._parse_row({"name": "Fiction"}, {}, Base.metadata.tables["tags"])

        assert row["name"] == "Fiction"
        assert "name_folded" not in row


class TestTheRestoreReportCannotSilentlyDropATable:
    """The report says a number for every field it declares, and each of those
    numbers has to have been counted.

    The handler builds the result from `RestoreResult.model_fields`, which stops
    a counted table being dropped on the way out. It does **not** stop the
    mirror image: `restored.get(name, 0)` defaults a field the restore never
    counts to 0, and a 0 that was never measured is indistinguishable from a
    table that restored empty. That is the original bug's exact shape, in the
    other direction, and `collections` reported exactly that 0 for a while.

    So the subset is asserted rather than the wiring. Adding a field to the
    schema without teaching `restore()` to count it fails here.
    """

    def test_every_reported_field_is_actually_counted(self, client, admin, library, db):
        from schemas import RestoreResult

        data = client.get("/api/backup", headers=admin["headers"]).content

        counted = backup.restore(db, data, _RESTORER)

        missing = set(RestoreResult.model_fields) - set(counted)
        assert not missing, (
            f"RestoreResult declares {sorted(missing)}, which `backup.restore()` never "
            "counts, so the endpoint reports 0 for them whatever the archive held."
        )


class TestReadingProgressSurvives:
    """The newest table in the archive, and the one an older archive lacks."""

    def test_a_round_trip_returns_the_entries(self, client, admin, library, db):
        from models import ReadingProgress

        data = client.get("/api/backup", headers=admin["headers"]).content
        db.query(ReadingProgress).delete()
        db.commit()

        client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        assert [row.page for row in db.query(ReadingProgress).all()] == [64]

    def test_the_report_counts_them(self, client, admin, library):
        data = client.get("/api/backup", headers=admin["headers"]).content
        body = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        ).json()

        assert body["reading_progress"] == 1
        assert body["user_books"] >= 1

    def test_an_archive_written_before_the_table_existed_still_restores(self, client, admin, library):
        """`FORMAT_VERSION` promises an older archive stays restorable. Making
        every entry in `_TABLES` mandatory would have refused every backup the
        library already holds the moment a table was added.
        """
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        del manifest["tables"]["reading_progress"]

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 200
        assert res.json()["reading_progress"] == 0

    def test_a_missing_baseline_table_is_still_refused(self, client, admin, library):
        """The optional-table rule must not turn the guard off."""
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        del manifest["tables"]["books"]

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 400
        assert "books" in res.json()["detail"]


class TestFeesSurvive:
    """`fees` is carried after `loans`, so a fee keeps its loan, and an
    anonymised fee keeps its amount and names nobody."""

    @staticmethod
    def _fees(db) -> list[tuple]:
        from models import Fee

        return [
            (fee.patron_id, fee.loan_id, fee.anonymised_at, fee.amount_minor, fee.fee_rule_id)
            for fee in db.query(Fee).order_by(Fee.amount_minor)
        ]

    def test_a_round_trip_returns_a_named_and_an_anonymised_fee(self, client, admin, library, db):
        from enums import FeeKind, FeePer
        from models import Fee, Loan, Patron
        from schemas.fees import FeeTermsIn

        moment = datetime(2026, 3, 10, 12, 0)
        patron = Patron(card_number="C1", surname="Lee", given_names="Pat")
        db.add(patron)
        db.flush()
        loan = Loan(
            book_id=library["book"]["id"],
            loaned_to_patron_id=patron.id,
            loaned_by_user_id=admin["user"]["id"],
            loaned_at=moment - timedelta(days=20),
            due_at=moment - timedelta(days=6),
            returned_at=moment,
        )
        db.add(loan)
        db.flush()
        terms = FeeTermsIn(amount_minor=50, per=FeePer.DAY)
        rule = fees.set_rule(db, (None, None), terms, admin["user"]["id"], moment)
        overdue = {"kind": FeeKind.OVERDUE, "currency": "EUR", "fee_rule_id": rule.id, "charged_at": moment}
        named = {"patron_id": patron.id, "loan_id": loan.id}
        db.add(Fee(**named, amount_minor=300, late_days=6, charged_days=6, **overdue))
        nobody = {"patron_id": None, "anonymised_at": moment}
        db.add(Fee(**nobody, amount_minor=100, late_days=2, charged_days=2, **overdue))
        db.commit()
        wanted = self._fees(db)
        data = client.get("/api/backup", headers=admin["headers"]).content
        db.query(Fee).delete()
        db.commit()

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 200, res.text
        db.expire_all()
        assert self._fees(db) == wanted

    @staticmethod
    def _ledger(db) -> list[tuple]:
        from models import FeeSettlement, Receipt

        receipts = [
            (r.patron_id, r.total_minor, r.request_key, r.voided_by_user_id, r.void_reason)
            for r in db.query(Receipt).order_by(Receipt.id)
        ]
        settled = [
            (s.fee_id, s.receipt_id, s.kind, s.amount_minor, s.reason)
            for s in db.query(FeeSettlement).order_by(FeeSettlement.id)
        ]
        return receipts + settled

    def test_a_round_trip_returns_a_voided_receipt_and_a_waiver(self, client, admin, db):
        from enums import PaymentMethod, SettingKey
        from models import Fee, FeeSettlement, Patron, Receipt, User

        for key, value in [
            (SettingKey.LIBRARY_MODE, "true"),
            (SettingKey.FEES_ENABLED, "true"),
            (SettingKey.FEE_CURRENCY, "EUR"),
            (SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna"),
        ]:
            settings_store.set_value(db, key, value)
        desk = db.get(User, admin["user"]["id"])
        moment = datetime(2026, 3, 10, 12, 0)
        patron = Patron(card_number="C1", surname="Lee", given_names="Pat")
        db.add(patron)
        db.flush()
        fee = fees.charge_by_hand(db, patron, 300, "Lost card", desk, moment)
        payment = fees.Payment(total_minor=100, method=PaymentMethod.CASH, request_key="k-1", fee_ids=None)
        receipt, _new = fees.pay(db, patron.id, payment, desk, False, moment)
        fees.void(db, receipt, "Wrong patron", desk, moment)
        fees.waive(db, fee, 50, "Hardship", desk, moment)
        db.commit()
        wanted = self._ledger(db)
        data = client.get("/api/backup", headers=admin["headers"]).content
        db.query(FeeSettlement).delete()
        db.query(Receipt).delete()
        db.query(Fee).delete()
        db.commit()

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 200, res.text
        db.expire_all()
        assert self._ledger(db) == wanted
        assert len(wanted) == 3

    def test_a_round_trip_returns_a_moved_card_fee_and_a_superseded_card_rule(self, client, admin, db):
        from enums import PaymentMethod, SettingKey
        from models import CardFeeRule, Fee, FeeSettlement, Patron, Receipt, User
        from schemas.fees import CardFeeTermsIn

        for key, value in [
            (SettingKey.LIBRARY_MODE, "true"),
            (SettingKey.FEES_ENABLED, "true"),
            (SettingKey.FEE_CURRENCY, "EUR"),
            (SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna"),
        ]:
            settings_store.set_value(db, key, value)
        desk = db.get(User, admin["user"]["id"])
        moment = datetime(2026, 3, 10, 12, 0)
        patron = Patron(card_number="C1", surname="Lee", given_names="Pat", expires_on=date(2026, 6, 30))
        db.add(patron)
        db.flush()
        for amount in (1500, 2000):
            fees.set_card_rule(db, None, CardFeeTermsIn(amount_minor=amount), desk.id, moment)
        fees.charge_card_fee(db, patron, desk, moment)
        payment = fees.Payment(total_minor=2000, method=PaymentMethod.CASH, request_key="k-1", fee_ids=None)
        fees.pay(db, patron.id, payment, desk, False, moment)
        db.commit()

        def kept() -> list[tuple]:
            ordered = db.query(CardFeeRule).order_by(CardFeeRule.id)
            rules = [(r.amount_minor, r.superseded_at) for r in ordered]
            moved = [
                (f.amount_minor, f.card_fee_rule_id, f.extends_from, f.extended_to) for f in db.query(Fee)
            ]
            return rules + moved

        wanted = kept()
        data = client.get("/api/backup", headers=admin["headers"]).content
        for table in (FeeSettlement, Receipt, Fee, CardFeeRule):
            db.query(table).delete()
        db.commit()

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 200, res.text
        db.expire_all()
        assert kept() == wanted
        assert wanted[2][2:] == (date(2026, 6, 30), date(2027, 6, 30))

    def test_a_round_trip_returns_a_found_replacement_its_settlement_and_a_voided_refund(
        self, client, admin, library, db
    ):
        from enums import FeeKind, PaymentMethod, ReplacementSource, SettlementKind
        from models import Fee, FeeSettlement, Loan, Patron, Refund

        moment = datetime(2026, 3, 10, 12, 0)
        patron = Patron(card_number="C1", surname="Lee", given_names="Pat")
        db.add(patron)
        db.flush()
        loan = Loan(
            book_id=library["book"]["id"],
            loaned_to_patron_id=patron.id,
            loaned_by_user_id=admin["user"]["id"],
            loaned_at=moment - timedelta(days=20),
            returned_at=moment,
            lost_at=moment,
            lost_by_user_id=admin["user"]["id"],
        )
        db.add(loan)
        db.flush()
        fee = Fee(
            patron_id=patron.id,
            loan_id=loan.id,
            kind=FeeKind.REPLACEMENT,
            currency="EUR",
            amount_minor=1234,
            replacement_source=ReplacementSource.PRICE,
            charged_at=moment,
            found_at=moment + timedelta(days=3),
        )
        db.add(fee)
        db.flush()
        db.add(
            FeeSettlement(
                fee_id=fee.id,
                kind=SettlementKind.FOUND,
                amount_minor=1234,
                at=moment,
                by_user_id=admin["user"]["id"],
            )
        )
        db.add(
            Refund(
                patron_id=patron.id,
                fee_id=fee.id,
                currency="EUR",
                amount_minor=500,
                method=PaymentMethod.CASH,
                given_at=moment + timedelta(days=4),
                given_by_user_id=admin["user"]["id"],
                at_station=True,
                request_key="00000000-0000-4000-8000-000000000000",
                voided_at=moment + timedelta(days=5),
                voided_by_user_id=admin["user"]["id"],
                void_reason="Gave too much",
            )
        )
        db.commit()

        def kept() -> list[tuple]:
            fee = db.query(Fee).filter(Fee.kind == FeeKind.REPLACEMENT).one()
            settlement = db.query(FeeSettlement).filter(FeeSettlement.kind == SettlementKind.FOUND).one()
            refund = db.query(Refund).one()
            return [
                (fee.kind, fee.replacement_source, fee.found_at),
                (settlement.kind, settlement.amount_minor),
                (refund.amount_minor, refund.at_station, refund.voided_at, refund.void_reason),
            ]

        wanted = kept()
        data = client.get("/api/backup", headers=admin["headers"]).content
        for table in (Refund, FeeSettlement, Fee):
            db.query(table).delete()
        db.commit()

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 200, res.text
        db.expire_all()
        assert kept() == wanted


class TestLoanTermsSurvive:
    """`loan_rules` is carried after `patron_categories`, so a category's own
    terms keep their category."""

    def test_a_round_trip_returns_the_default_and_a_categorys_terms(self, client, admin, db):
        import circulation
        from models import LoanRule, PatronCategory

        staff = PatronCategory(name="Staff", created_at=datetime(2026, 3, 10, 12, 0))
        db.add(staff)
        db.flush()
        circulation.set_rule(db, circulation.Rule(14, 1, 5, None))
        circulation.set_rule(db, circulation.Rule(90, 9, None, 10), staff.id)
        db.commit()
        wanted = {None: circulation.terms_for(db, None), staff.id: circulation.terms_for(db, staff.id)}
        data = client.get("/api/backup", headers=admin["headers"]).content
        db.query(LoanRule).delete()
        db.commit()

        res = _restore(client, admin, data)

        assert res.status_code == 200, res.text
        db.expire_all()
        assert {key: circulation.terms_for(db, key) for key in wanted} == wanted
        assert db.query(LoanRule).count() == 2

    def test_a_round_trip_returns_a_collections_terms_and_a_cell(self, client, admin, db):
        """`collections` is carried before `loan_rules`, so a row keeps its shelf."""
        import circulation
        from models import Collection, LoanRule, PatronCategory

        staff = PatronCategory(name="Staff", created_at=datetime(2026, 3, 10, 12, 0))
        shelf = Collection(name="DVDs")
        db.add_all([staff, shelf])
        db.flush()
        circulation.set_rule(db, circulation.Rule(7, 0, None, None), None, shelf.id)
        circulation.set_rule(db, circulation.Rule(21, 1, None, None), staff.id, shelf.id)
        db.commit()
        keys = [(None, shelf.id), (staff.id, shelf.id)]
        wanted = [circulation.own_terms(db, *key) for key in keys]
        data = client.get("/api/backup", headers=admin["headers"]).content
        db.query(LoanRule).delete()
        db.commit()

        res = _restore(client, admin, data)

        assert res.status_code == 200, res.text
        db.expire_all()
        assert [circulation.own_terms(db, *key) for key in keys] == wanted

    @staticmethod
    def _restored_request_limits(client, admin, db, written_before_one_figure: bool) -> dict:
        """A default and a category row naming no request limit, restored: each row's figure by category.

        `written_before_one_figure` drops the manifest's key, as an archive
        taken before `f841c5a2d9e7` lacks it. A collection's row rides along.
        """
        import circulation
        from models import Collection, LoanRule, PatronCategory

        staff = PatronCategory(name="Staff", created_at=datetime(2026, 3, 10, 12, 0))
        shelf = Collection(name="DVDs")
        db.add_all([staff, shelf])
        db.flush()
        circulation.set_rule(db, circulation.Rule(14, 1, None, None))
        circulation.set_rule(db, circulation.Rule(90, 9, None, None), staff.id)
        circulation.set_rule(db, circulation.Rule(7, 0, None, None), None, shelf.id)
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        if written_before_one_figure:
            del manifest["null_request_limit_is_none"]
        db.query(LoanRule).delete()
        db.commit()

        res = _restore(client, admin, rewrite(data, manifest))

        assert res.status_code == 200, res.text
        db.expire_all()
        return {(row.category_id, row.collection_id): row.max_open_requests for row in db.query(LoanRule)}

    def test_an_archive_from_before_one_figure_restores_a_borrower_rows_null_as_five(self, client, admin, db):
        """Its null meant five at the patron's door, as `f841c5a2d9e7` reads it."""
        limits = self._restored_request_limits(client, admin, db, written_before_one_figure=True)
        assert sorted(limit for (_, shelf), limit in limits.items() if shelf is None) == [5, 5]

    def test_an_archive_from_before_one_figure_leaves_a_collections_row_without_a_limit(
        self, client, admin, db
    ):
        limits = self._restored_request_limits(client, admin, db, written_before_one_figure=True)
        assert [limit for (_, shelf), limit in limits.items() if shelf is not None] == [None]

    def test_an_archive_written_now_restores_null_as_no_limit(self, client, admin, db):
        limits = self._restored_request_limits(client, admin, db, written_before_one_figure=False)
        assert set(limits.values()) == {None}

    @pytest.mark.parametrize(
        "edit",
        [
            {"max_concurrent_loans": 2},
            {"overdue_block_at": 2},
            {"suspension_days_per_late_day": 2, "suspension_max_days": 7},
            {"suspension_max_days": 7},
            {"hard_due_on": "2027-01-31"},
            {"collection_id": 999},
        ],
    )
    def test_a_hand_edited_collections_terms_row_is_refused_with_a_400(self, client, admin, db, edit):
        """A limit or a hard due date on a collection's row, or a collection the archive lacks."""
        import circulation
        from models import Collection

        shelf = Collection(name="DVDs")
        db.add(shelf)
        db.flush()
        circulation.set_rule(db, circulation.Rule(7, 0, None, None), None, shelf.id)
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        [row] = [row for row in manifest["tables"]["loan_rules"] if row["collection_id"] is not None]
        row.update(edit)

        res = _restore(client, admin, rewrite(data, manifest))

        assert res.status_code == 400, res.text

    @pytest.mark.parametrize("half", [{"suspension_days_per_late_day": 2}, {"suspension_max_days": 7}])
    def test_a_hand_edited_borrowers_row_with_half_a_suspension_is_refused_with_a_400(
        self, client, admin, db, half
    ):
        import circulation

        circulation.set_rule(db, circulation.Rule(14, 1, None, None))
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        [row] = manifest["tables"]["loan_rules"]
        row.update(half)

        res = _restore(client, admin, rewrite(data, manifest))

        assert res.status_code == 400, res.text
        assert "half a suspension" in res.json()["detail"]


class TestAReadingRoomSurvives:
    """Ticket 848 phase 3: a reading room shelf and a loan lent from it come
    back as they were, and an archive written before `in_building` existed
    restores every loan as an ordinary one."""

    @staticmethod
    def _lent_in_the_building(db, admin) -> None:
        from models import Collection, Loan

        shelf = Collection(name="Study", access="reading_room")
        db.add(shelf)
        db.flush()
        book = Book(title="Atlas", added_by_user_id=admin["user"]["id"], collection_id=shelf.id)
        db.add(book)
        db.flush()
        db.add(
            Loan(
                book_id=book.id, loaned_to_name="Kim", loaned_by_user_id=admin["user"]["id"], in_building=True
            )
        )
        db.commit()

    @staticmethod
    def _kept(db) -> tuple[list[str], list[bool]]:
        from models import Collection, Loan

        db.expire_all()
        return [shelf.access for shelf in db.query(Collection)], [loan.in_building for loan in db.query(Loan)]

    def test_a_round_trip_returns_the_shelfs_mark_and_the_loans(self, client, admin, db):
        self._lent_in_the_building(db, admin)
        data = client.get("/api/backup", headers=admin["headers"]).content

        res = _restore(client, admin, data)

        assert res.status_code == 200, res.text
        assert self._kept(db) == (["reading_room"], [True])

    def test_an_archive_before_the_column_restores_an_ordinary_loan(self, client, admin, db):
        self._lent_in_the_building(db, admin)
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        for row in manifest["tables"]["loans"]:
            row.pop("in_building", None)

        res = _restore(client, admin, rewrite(data, manifest))

        assert res.status_code == 200, res.text
        assert self._kept(db)[1] == [False]


class TestAMoveRuleSurvives:
    """Ticket 869: a New shelf made before the shelf it moves to names a higher
    id, which the restore must take after every row is in."""

    def test_a_round_trip_returns_a_rule_naming_a_later_shelf(self, client, admin, db):
        from models import Collection

        new = Collection(name="New")
        db.add(new)
        db.flush()
        fiction = Collection(name="Fiction")
        db.add(fiction)
        db.flush()
        new.moves_after_days, new.moves_to_collection_id = 30, fiction.id
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content

        res = _restore(client, admin, data)

        assert res.status_code == 200, res.text
        db.expire_all()
        kept = {row.name: (row.moves_after_days, row.moves_to_collection_id) for row in db.query(Collection)}
        assert kept["New"] == (30, db.query(Collection).filter_by(name="Fiction").one().id)


class TestARecordSetSurvives:
    """Ticket 896: a vendor's set comes back with its switches, its load and its
    licensed Book still keyed to it."""

    def test_a_round_trip_returns_the_set_its_load_and_its_book(self, client, admin, db):
        from models import RecordSet, RecordSetLoad

        record_set = RecordSet(name="Ebook Central", vendor="ProQuest", published=True, oai=True)
        db.add(record_set)
        db.flush()
        db.add(
            RecordSetLoad(
                record_set_id=record_set.id,
                kind="full",
                serialisation="iso2709",
                charset="marc8",
                source="upload",
                file_name="ebc.mrc",
                file_sha256="0" * 64,
                position=1,
            )
        )
        db.add(Book(title="Dune", ownership="licensed", record_set_id=record_set.id, record_set_key="EBC1"))
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content

        res = _restore(client, admin, data)

        assert res.status_code == 200, res.text
        db.expire_all()
        restored = db.query(RecordSet).one()
        book = db.query(Book).filter(Book.record_set_id.is_not(None)).one()
        assert (
            (restored.name_folded, restored.published, restored.sru, restored.oai),
            [(load.kind, load.position) for load in db.query(RecordSetLoad)],
            (book.ownership, book.record_set_id, book.record_set_key),
        ) == (
            ("ebook central", True, False, True),
            [("full", 1)],
            ("licensed", restored.id, "EBC1"),
        )


class TestTheLibrarysMailTextsSurvive:
    """Ticket 920: the library's wording of its mail comes back with who saved it,
    and an archive taken before the table existed restores with none."""

    @staticmethod
    def _worded(db, admin) -> None:
        from models import MailTextOverride

        db.add(
            MailTextOverride(
                locale="de",
                key="verify.subject",
                text="Ist das Ihre Adresse?",
                shipped="Adresse bestätigen",
                updated_at=datetime(2026, 12, 5),
                updated_by_user_id=admin["user"]["id"],
            )
        )
        db.commit()

    @staticmethod
    def _kept(db) -> list[tuple[str, str, str, int | None]]:
        from models import MailTextOverride

        db.expire_all()
        return [(r.locale, r.key, r.text, r.updated_by_user_id) for r in db.query(MailTextOverride)]

    def test_a_round_trip_returns_the_text_and_who_saved_it(self, client, admin, db):
        self._worded(db, admin)
        data = client.get("/api/backup", headers=admin["headers"]).content
        from models import MailTextOverride

        # Gone before the restore, so only the archive can bring it back.
        db.query(MailTextOverride).delete()
        db.commit()

        res = _restore(client, admin, data)

        assert res.status_code == 200, res.text
        assert self._kept(db) == [("de", "verify.subject", "Ist das Ihre Adresse?", admin["user"]["id"])]

    def test_an_archive_without_the_table_restores_the_shipped_texts(self, client, admin, db):
        self._worded(db, admin)
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        del manifest["tables"]["mail_text_overrides"]

        res = _restore(client, admin, rewrite(data, manifest))

        assert res.status_code == 200, res.text
        assert self._kept(db) == []


class TestRestoringACopysOwnNumberKey:
    """`books.call_number_key` is derived, by an ORM hook a restore's Core
    insert never fires (`backup._file_the_own_number`). A wrong key files the
    copy out of place on both shelf orders with nothing else to see."""

    NUMBER = "BF75"

    def test_a_key_that_disagrees_with_its_number_is_recomputed(self, client, admin, library, db):
        db.add(Book(title="Shelved apart", added_by_user_id=None, call_number=self.NUMBER))
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        for row in manifest["tables"]["books"]:
            row["call_number_key"] = "aaa"

        res = TestRestoringTheShelfKey._restore(client, admin, data, manifest)

        assert res.status_code == 200, res.text
        db.expire_all()
        restored = db.query(Book).filter(Book.call_number == self.NUMBER).one()
        assert restored.call_number_key == filing.LIBRARY_OF_CONGRESS.sort_key(self.NUMBER)


class TestRestoringTheShelfKey:
    """`classifications.sort_key` is derived, and a restore does not derive it.

    `restore()` inserts through Core, so `models._file_the_numbers` never
    fires. `_parse_row` recomputes the value instead, which is the same reason
    the `name_folded` and `cover_url` blocks beside it exist.

    **This one's failure is the quietest of the three.** A wrong cover URL shows
    a placeholder and a wrong fold trips a unique index. A wrong shelf key shows
    nothing at all: the row is there, the number is right, and the book stands
    in the wrong place on one shelf order.
    """

    NUMBER = "BF75"

    def _archive(self, client, admin, db) -> bytes:
        book = Book(title="Filed", added_by_user_id=None)
        db.add(book)
        db.flush()
        db.add(
            Classification(instance_id=book.instance_id, scheme=ClassificationScheme.LCC, number=self.NUMBER)
        )
        db.commit()
        return client.get("/api/backup", headers=admin["headers"]).content

    @staticmethod
    def _restore(client, admin, data, manifest) -> Any:
        return client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", rewrite(data, manifest), "application/zip")},
            headers=admin["headers"],
        )

    def test_an_archive_written_before_the_column_existed_still_restores(self, client, admin, library, db):
        """The column is NOT NULL, so without the recompute this is an
        `IntegrityError`, which is not `RestoreError`, so the route answers 500
        and the library's older backups become unrestorable. That is the promise
        `FORMAT_VERSION` makes."""
        data = self._archive(client, admin, db)
        manifest = read_manifest(data)
        for row in manifest["tables"]["classifications"]:
            row.pop("sort_key", None)

        res = self._restore(client, admin, data, manifest)

        assert res.status_code == 200, res.text
        db.expire_all()
        assert db.query(Classification).one().sort_key == filing.LIBRARY_OF_CONGRESS.sort_key(self.NUMBER)

    def test_a_key_that_disagrees_with_its_number_is_recomputed(self, client, admin, library, db):
        """No index can catch this one: any string is a valid key, and the row
        it mis-files is a row that looks completely ordinary. An archive is a
        file an admin was handed rather than a file this app wrote."""
        data = self._archive(client, admin, db)
        manifest = read_manifest(data)
        for row in manifest["tables"]["classifications"]:
            row["sort_key"] = "aaa"

        self._restore(client, admin, data, manifest)

        db.expire_all()
        assert db.query(Classification).one().sort_key == filing.LIBRARY_OF_CONGRESS.sort_key(self.NUMBER)

    @pytest.mark.parametrize("scheme", ["lcc", "gnd"])
    def test_a_number_that_is_not_text_is_refused(self, client, admin, library, db, scheme):
        """The sibling of the `name_folded` case, and the two arms are refused
        for two different reasons.

        `lcc` raises inside the derivation, so without the check the route
        answers 500 where it promises 400. `gnd` files under the generic rule,
        which hands the int straight back, and SQLite's TEXT affinity then
        converts it into `sort_key` exactly as into `number`: that row would
        have restored with the **right** key. It is refused for consistency
        with `name_folded` rather than because anything would be wrong, and
        `backup._parse_row` carries the whole measurement.

        Both arms are kept because they pin different behaviour, and the second
        is the one that would silently start restoring again if somebody
        narrowed the check to the schemes that raise.
        """
        data = self._archive(client, admin, db)
        manifest = read_manifest(data)
        manifest["tables"]["classifications"][0]["scheme"] = scheme
        manifest["tables"]["classifications"][0]["number"] = 100

        res = self._restore(client, admin, data, manifest)

        assert res.status_code == 400, res.text
        assert "not text" in res.json()["detail"]

    def test_a_scheme_this_app_cannot_name_restores_under_the_generic_rule(self, client, admin, library, db):
        """Rather than failing the restore of a whole library over one row. The
        `scheme` column is a plain `VARCHAR(20)` and this path has no validator,
        so an archive may carry a scheme from a deployment this one has never
        heard of."""
        data = self._archive(client, admin, db)
        manifest = read_manifest(data)
        manifest["tables"]["classifications"][0]["scheme"] = "udc"

        res = self._restore(client, admin, data, manifest)

        assert res.status_code == 200, res.text
        db.expire_all()
        assert db.query(Classification).one().sort_key == self.NUMBER

    def test_a_library_s_own_scheme_restores_with_its_rule_and_its_key(self, client, admin, library, db):
        """`rvk` filed like the Library of Congress, through export and restore:
        the row keeps its name and rule, and its heading's key is recomputed
        under that rule (`backup._insert_rows` threads it). The generic rule
        would give another key, the silent misfiling `_file_classification`
        warns about."""
        db.add(
            ClassificationSchemeRow(
                code="rvk", name="Regensburger Verbundklassifikation", filing=FilingRuleName.LCC
            )
        )
        db.flush()
        book = Book(title="Filed", added_by_user_id=None)
        db.add(book)
        db.flush()
        db.add(Classification(instance_id=book.instance_id, scheme="rvk", number=self.NUMBER))
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        for row in manifest["tables"]["classifications"]:
            row["sort_key"] = "aaa"

        res = self._restore(client, admin, data, manifest)

        assert res.status_code == 200, res.text
        db.expire_all()
        restored = db.get(ClassificationSchemeRow, "rvk")
        assert (restored.name, restored.filing) == ("Regensburger Verbundklassifikation", FilingRuleName.LCC)
        key = filing.LIBRARY_OF_CONGRESS.sort_key(self.NUMBER)
        assert key != filing.GENERIC.sort_key(self.NUMBER)
        assert db.query(Classification).one().sort_key == key


class TestTheArchiveCarriesACatalogueLoginAndNotItsPlaintext:
    """The property that makes a runtime credential affordable rather than reckless.

    The archive is admin downloadable and travels; the key never enters the
    database, so what travels is useless without something the zip does not
    contain. The same property is the trap on a machine nobody administers: a
    restore onto a new machine brings these rows back unreadable unless the
    person kept the recovery phrase, which is why there is one.
    """

    @pytest.fixture
    def stored(self, client, admin, db):
        credentials.generate_key(db)
        credentials.put(db, "bne", BNE_URL, "alice", "hunter2")
        return client.get("/api/backup", headers=admin["headers"]).content

    def test_the_row_is_in_the_manifest(self, stored):
        rows = read_manifest(stored)["tables"]["catalogue_credentials"]
        assert [row["source"] for row in rows] == ["bne"]

    def test_and_neither_half_of_the_login_is_anywhere_in_it(self, stored):
        assert b"hunter2" not in stored
        assert b"alice" not in stored

    def test_what_it_carries_is_an_envelope(self, stored):
        rows = read_manifest(stored)["tables"]["catalogue_credentials"]
        assert rows[0]["envelope"].startswith(f"{credentials.VERSION}.")

    def test_a_restore_brings_it_back_openable_under_the_same_key(self, client, admin, db, stored):
        credentials.forget(db, "bne")
        assert credentials.stored_envelope(db, "bne") == ""
        response = client.post(
            "/api/backup/restore",
            files={"file": ("backup.zip", stored, "application/zip")},
            params={"confirm": True},
            headers=admin["headers"],
        )
        assert response.status_code == 200, response.text
        assert response.json()["catalogue_credentials"] == 1
        db.expire_all()
        assert credentials.stored(db, "bne", BNE_URL) == ("alice", "hunter2")

    def test_a_restore_under_a_different_key_says_so_rather_than_returning_nonsense(
        self, client, admin, db, stored
    ):
        """The generation tag, and the whole reason it is written down."""
        credentials.store_key(credentials.generate_phrase())
        response = client.post(
            "/api/backup/restore",
            files={"file": ("backup.zip", stored, "application/zip")},
            params={"confirm": True},
            headers=admin["headers"],
        )
        assert response.status_code == 200, response.text
        db.expire_all()
        with pytest.raises(credentials.WrongKeyGeneration):
            credentials.stored(db, "bne", BNE_URL)
        assert credentials.view(db, "bne", targets.SEEDED[CatalogueSource.BNE].base_url).unreadable is True

    def test_an_archive_taken_before_the_origin_was_bound_still_restores(self, client, admin, db, stored):
        """The reason `ck_catalogue_credentials_envelope` still admits `v1`.

        `backup._parse_row` asks `credentials.generation_of` whether a row is an
        envelope at all, and the constraint asks the same question in SQL.
        Narrowing either to the version this build writes would fail an entire
        restore over logins whose only remedy is to be typed again, which is
        what the missing foreign key on this table exists to avoid.
        """
        material = credentials.key_material()
        assert material is not None
        manifest = read_manifest(stored)
        manifest["tables"]["catalogue_credentials"] = [
            {
                "source": "bne",
                "envelope": sealed_before_the_origin_was_bound(material, "bne", "alice:hunter2"),
            }
        ]

        response = client.post(
            "/api/backup/restore",
            files={"file": ("backup.zip", rewrite(stored, manifest), "application/zip")},
            params={"confirm": True},
            headers=admin["headers"],
        )

        assert response.status_code == 200, response.text
        db.expire_all()

        # **Restored, and refused at the read.** Owner's decision, 2026-11-25:
        # a login sealed before the binding is typed again, so the row lands,
        # reports itself unreadable, and stays as the archive carried it.
        with pytest.raises(credentials.UnboundCredential):
            credentials.stored(db, "bne", BNE_URL)
        assert credentials.view(db, "bne", BNE_URL).unreadable is True
        assert credentials.stored_envelope(db, "bne").split(".")[0] == credentials._UNBOUND_VERSION

    def test_an_archive_naming_a_source_shaped_like_a_path_is_refused(self, client, admin, stored):
        """The archive picks this value, and the screen now hands it to a client.

        A login the key cannot open is listed with a remove button, and the
        generated client interpolates the source into a URL path unencoded. A
        source of `../../books/5?` turned that button into
        `DELETE /api/books/5` under the admin's own token, from a page telling
        them they were tidying up.
        """
        manifest = read_manifest(stored)
        row = dict(manifest["tables"]["catalogue_credentials"][0])
        row["source"] = "../../books/5?"
        manifest["tables"]["catalogue_credentials"] = [row]
        response = client.post(
            "/api/backup/restore",
            files={"file": ("backup.zip", rewrite(stored, manifest), "application/zip")},
            params={"confirm": True},
            headers=admin["headers"],
        )
        assert response.status_code == 400
        assert "not a catalogue" in response.json()["detail"]

    def test_an_archive_carrying_a_plaintext_password_is_refused(self, client, admin, stored):
        """The CHECK constraint, and what stands between a hand edit and a send."""
        manifest = read_manifest(stored)
        manifest["tables"]["catalogue_credentials"] = [{"source": "bne", "envelope": "alice:hunter2"}]
        response = client.post(
            "/api/backup/restore",
            files={"file": ("backup.zip", rewrite(stored, manifest), "application/zip")},
            params={"confirm": True},
            headers=admin["headers"],
        )
        assert response.status_code != 200


class TestARestoreDoesNotConfirmAnAccountTheArchiveLeftUnconfirmed:
    """The narrow rule, and the wide one it was first written as.

    An archive older than `a7c41d9e6b28` carries no `email_verified_at` at all,
    so its accounts come back unconfirmed and turning the account policy on
    afterwards would refuse every one of them, the library's only admin
    included. Those are stamped.

    **A current archive carries the key with an explicit null** for exactly the
    accounts the policy refuses: the ones that registered while it was on and
    never confirmed. The first version of this decided from the value, so
    restoring today's backup admitted all of them. Both critics found it
    independently, which is why the two cases are pinned here rather than the
    one that was wrong.
    """

    def _archive(self, client, admin) -> bytes:
        data = client.get("/api/backup", headers=admin["headers"]).content
        assert data
        return data

    def test_an_explicit_null_stays_unconfirmed(self, client, admin, db):
        from models import User

        db.add(User(username="waiting", password_hash="x"))
        db.commit()
        data = self._archive(client, admin)
        manifest = read_manifest(data)
        rows = manifest["tables"]["users"]
        assert any("email_verified_at" in row for row in rows), (
            "the archive stopped carrying the column, so this test now checks nothing"
        )

        backup.restore(db, data, _RESTORER)

        restored = db.query(User).filter(User.username == "waiting").one()
        assert restored.email_verified_at is None

    def test_an_archive_written_before_the_column_is_stamped(self, client, admin, db):
        from enums import VerificationProvenance
        from models import User

        data = self._archive(client, admin)
        manifest = read_manifest(data)
        for row in manifest["tables"]["users"]:
            row.pop("email_verified_at", None)
            row.pop("email_verification_source", None)

        backup.restore(db, rewrite(data, manifest), _RESTORER)

        restored = db.query(User).filter(User.username == "admin").one()
        assert restored.email_verified_at is not None
        assert restored.email_verification_source == VerificationProvenance.NOT_REQUIRED.value

    def test_a_settle_that_fails_rolls_the_whole_restore_back(self, client, admin, db, monkeypatch):
        """The settle is inside the epoch's commit, so it cannot fail with the library replaced."""
        data = self._archive(client, admin)
        manifest = read_manifest(data)
        for row in manifest["tables"]["users"]:
            row.pop("email_verified_at", None)
            row.pop("email_verification_source", None)
        db.add(Book(title="Added after the archive"))
        db.commit()

        def broken(_db: object) -> None:
            raise _SettleRefused

        monkeypatch.setattr(backup, "_settle_restored_accounts", broken)
        with pytest.raises(_SettleRefused):
            backup.restore(db, rewrite(data, manifest), _RESTORER)
        db.rollback()

        assert db.scalars(select(Book.title).where(Book.title == "Added after the archive")).all() != []


class _SettleRefused(Exception):
    """Raised in place of the settle, to fail a restore inside it."""


class TestARestoreWritesOnlyAnImage:
    """The bytes decide whether an entry is written, not the suffix.

    Restore was the one writer into `COVERS_DIR` that stored whatever an archive
    named a cover. Every other writer sniffs, so this is the equality being put
    back rather than a new rule.

    **Not about script execution.** Measured: HTML stored as `1.jpg` is served
    `content-type: image/jpeg` with `X-Content-Type-Options: nosniff`, so a
    browser will not render it as a document, and no served type is scriptable.
    What these pin is what may land on disk.

    **Two bounds this file cannot see.** Whether
    `uploads.sniff_image_extension` is a sufficient test of an image: it is the
    magic bytes and nothing more, so a valid header followed by rubbish passes
    here exactly as it passes an upload. That equality is deliberate, and it is
    the bound: these pin that restore applies the **same** test, never that the
    test is a decoder. And whether a browser renders a mislabelled image: no
    browser runs in this suite, so
    `test_a_real_image_under_another_formats_name_is_kept` states the reason it
    is kept rather than demonstrating the rendering.
    """

    def _restored_with(self, client, admin, library, covers: dict[str, bytes]):
        data = client.get("/api/backup", headers=admin["headers"]).content
        source = zipfile.ZipFile(BytesIO(data))
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for entry in source.namelist():
                if not entry.startswith(backup.COVERS_PREFIX):
                    archive.writestr(entry, source.read(entry))
            for name, body in covers.items():
                archive.writestr(name, body)
        response = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", buffer.getvalue(), "application/zip")},
            headers=admin["headers"],
        )
        assert response.status_code == 200, response.text
        return response.json()

    def test_a_damaged_cover_entry_is_declined_and_the_rest_restore(self, client, admin, library, covers_dir):
        """**The cover loop runs after the commit and after the directory was
        emptied**, so a raise there is a 500 on a library whose rows are
        restored and whose covers are gone. The loop declined what it wrote and
        not what it read: one byte of a stored cover's data flipped fails its
        checksum inside `_cover_bytes`, which sat outside the arm. Found while
        registering `backup.py::restore` as a byte door, by reading rather than
        by a property: none reaches past the manifest yet."""
        marker = JPEG_BYTES + b"damaged-cover-marker"
        data = client.get("/api/backup", headers=admin["headers"]).content
        source = zipfile.ZipFile(BytesIO(data))
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for entry in source.namelist():
                if not entry.startswith(backup.COVERS_PREFIX):
                    archive.writestr(entry, source.read(entry))
            archive.writestr("covers/1.jpg", marker)
            archive.writestr("covers/2.jpg", JPEG_BYTES)
        damaged = bytearray(buffer.getvalue())
        damaged[damaged.index(b"damaged-cover-marker")] ^= 0xFF

        response = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", bytes(damaged), "application/zip")},
            headers=admin["headers"],
        )

        assert response.status_code == 200, response.text
        assert [path.name for path in COVERS_DIR.glob("*")] == ["2.jpg"]
        assert response.json()["covers"] == 1

    @pytest.mark.parametrize(
        ("name", "body"),
        [
            ("covers/1.jpg", b"<!doctype html><script>alert(1)</script>"),
            ("covers/1.jpeg", b'<svg xmlns="http://www.w3.org/2000/svg"/>'),
            ("covers/1.png", b"not an image at all"),
            ("covers/1.webp", b"%PDF-1.4 not a cover either"),
            ("covers/1.jpg", b""),
            ("covers/1.jpg", b"RIFF\x00\x00\x00\x00NOPE"),
        ],
    )
    def test_an_entry_that_is_not_an_image_is_not_written(
        self, client, admin, library, covers_dir, name, body
    ):
        restored = self._restored_with(client, admin, library, {name: body})

        assert list(COVERS_DIR.glob("*")) == []
        assert restored["covers"] == 0

    @pytest.mark.parametrize(
        ("name", "body"),
        [
            ("covers/1.jpg", JPEG_BYTES),
            ("covers/1.jpeg", JPEG_BYTES),
            ("covers/1.png", PNG_BYTES),
            ("covers/1.webp", WEBP_BYTES),
            # Longer than `SNIFF_BYTES`, which every constant above is not: the
            # header is read separately from the rest, so a body that fits
            # inside the window never exercises the join.
            ("covers/1.jpg", JPEG_BYTES + bytes(range(256)) * 40),
        ],
    )
    def test_a_cover_this_app_would_have_accepted_on_upload_is_written(
        self, client, admin, library, covers_dir, name, body
    ):
        """The half that stops this refusing the app's own backup.

        Every one of these is what `uploads.read_image_upload` stores for that
        format, so an archive of covers this deployment wrote restores whole, byte
        for byte.
        """
        restored = self._restored_with(client, admin, library, {name: body})

        stored = {p.name: p.read_bytes() for p in COVERS_DIR.glob("*")}
        assert stored == {name[len(backup.COVERS_PREFIX) :]: body}
        assert restored["covers"] == 1

    @pytest.mark.parametrize(
        ("name", "body"),
        [
            ("covers/1.jpg", PNG_BYTES),
            ("covers/1.png", JPEG_BYTES),
            ("covers/1.webp", PNG_BYTES),
            ("covers/1.jpeg", WEBP_BYTES),
        ],
    )
    def test_a_real_image_under_another_formats_name_is_kept(
        self, client, admin, library, covers_dir, name, body
    ):
        """Kept, deliberately, and this is the test that would be easiest to
        write the other way round.

        An `<img>` decodes by magic number, so each of these displays today
        whatever the route labelled it. Requiring the name to agree with the
        bytes would delete a working cover from a legacy library to correct a
        label nothing reads, and the only signal would be a line in a log.
        Correcting the name means renaming the file and repairing the row that
        points at it, which is a different change.
        """
        restored = self._restored_with(client, admin, library, {name: body})

        stored = {p.name: p.read_bytes() for p in COVERS_DIR.glob("*")}
        assert stored == {name[len(backup.COVERS_PREFIX) :]: body}
        assert restored["covers"] == 1

    def test_the_good_covers_survive_the_bad_ones(self, client, admin, library, covers_dir):
        """One declined entry does not cost the others, or the rows.

        The cover loop runs after the commit, so refusing the whole restore here
        would leave a library that is neither the backup nor what was there
        before. Skipping keeps every row and every real image.
        """
        restored = self._restored_with(
            client,
            admin,
            library,
            {
                "covers/1.jpg": JPEG_BYTES,
                "covers/2.jpg": b"<script>alert(1)</script>",
                "covers/3.png": PNG_BYTES,
            },
        )

        assert sorted(p.name for p in COVERS_DIR.glob("*")) == ["1.jpg", "3.png"]
        assert restored["covers"] == 2
        assert restored["books"] >= 1

    def test_the_count_ignores_a_file_that_is_not_a_cover(self, client, admin, library, covers_dir):
        """The count is read off the directory, so it has to filter it.

        The clear loop before the write only unlinks files with a cover suffix,
        so anything else already in there survives a restore. Without the filter
        such a file is reported as a restored cover, which is a count that lies
        in the one direction nobody checks.
        """
        (COVERS_DIR / "notes.txt").write_bytes(b"not a cover")

        restored = self._restored_with(client, admin, library, {"covers/1.jpg": JPEG_BYTES})

        assert restored["covers"] == 1
        assert (COVERS_DIR / "notes.txt").is_file()

    def test_a_declined_entry_is_named_in_the_log(self, client, admin, library, covers_dir, caplog):
        """A count alone is not actionable. `RestoreResult` is the OpenAPI
        contract, so the admin's only signal is this line."""
        with caplog.at_level("WARNING", logger="endpaper.backup"):
            self._restored_with(client, admin, library, {"covers/9.jpg": b"nope"})

        assert "9.jpg" in caplog.text

    def test_an_entry_that_is_not_a_cover_is_passed_over_rather_than_declined(
        self, client, admin, library, covers_dir, caplog
    ):
        """The manifest and a stray file are not covers, so no decline names them."""
        with caplog.at_level("WARNING", logger="endpaper.backup"):
            self._restored_with(client, admin, library, {"notes.txt": b"hello"})

        assert not [r for r in caplog.records if r.name == "endpaper.backup"]

    def test_a_declined_name_cannot_write_its_own_line_into_the_log(
        self, client, admin, library, covers_dir, caplog
    ):
        """A zip name field holds 64 KB and may contain a newline.

        Logged through `%r` per name, so a crafted archive cannot forge a line
        that reads as this application's own.
        """
        with caplog.at_level("WARNING", logger="endpaper.backup"):
            self._restored_with(
                client,
                admin,
                library,
                {"covers/a\nWARNING forged line b.jpg": b"nope"},
            )

        warnings = [r for r in caplog.records if r.name == "endpaper.backup"]
        assert warnings
        assert all("\n" not in record.getMessage() for record in warnings)

    def test_a_declined_entry_is_read_by_its_header_not_its_length(self, client, admin, library, covers_dir):
        """A refusal costs a fixed window, not the entry's `file_size`.

        `_reject_a_bomb` lets an archive declare up to `MAX_UNCOMPRESSED_BYTES`,
        so materialising every declined entry to decide about it is the cost
        this guard exists to avoid. Asserted on the bytes pulled from that
        entry's stream rather than on a timing.

        **What it does not measure**: bytes decompressed. `zipfile.ZipExtFile`
        inflates in blocks of `MIN_READ_SIZE`, so a `read(12)` on a deflated
        entry produces 4096 bytes inside the decompressor. Both are constants
        and neither is `file_size`, which is the property that matters, but the
        window is not the whole story and the docstring may not imply it is.
        """
        read_sizes: list[int] = []
        original = zipfile.ZipExtFile.read

        def counting_read(self, n=-1):
            data = original(self, n)
            # Only the cover entry. The manifest is read whole by design and
            # would be the maximum of every read in the archive.
            if self.name.startswith(backup.COVERS_PREFIX):
                read_sizes.append(len(data))
            return data

        entry = b"not an image" + b"\x00" * (2 * 1024 * 1024)
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(zipfile.ZipExtFile, "read", counting_read)
            self._restored_with(client, admin, library, {"covers/9.jpg": entry})

        assert max(read_sizes) <= SNIFF_BYTES

    def test_the_suffixes_archived_are_the_extensions_the_app_serves(self):
        """One home for the format list, not a second literal.

        A format added to `ALLOWED_IMAGE_EXTENSIONS`, to the sniffer and to the
        route, and forgotten here, would make `create` stop archiving those
        covers and `restore` stop writing them, with nothing failing.
        """
        assert {suffix.removeprefix(".") for suffix in backup._COVER_SUFFIXES} == set(
            ALLOWED_IMAGE_EXTENSIONS
        )

    def test_an_uppercase_suffix_restores_to_a_name_the_route_can_serve(
        self, client, admin, library, covers_dir
    ):
        """`_safe_cover_name` accepts `1.JPG`; the route only ever looks for a
        lowercased extension, so writing the name as given restored a file
        nothing could serve on a case sensitive filesystem."""
        restored = self._restored_with(client, admin, library, {"covers/1.JPG": JPEG_BYTES})

        assert [p.name for p in COVERS_DIR.glob("*")] == ["1.jpg"]
        assert restored["covers"] == 1

    def test_a_name_the_filesystem_refuses_is_declined_not_raised(
        self, client, admin, library, covers_dir, caplog
    ):
        """An overlong name raises `OSError`, which is not `RestoreError`.

        So before this it escaped as a 500 from a loop that runs after
        `db.commit()` and after the directory was emptied: rows restored, covers
        gone, the state this route promises never to produce. A full disk part
        way through the loop is the same shape and the same answer.
        `_safe_cover_name` admits the name, because containment is about
        separators and says nothing about what a filesystem will accept.

        **A NUL byte is deliberately not a case here**, though it raises
        `ValueError` at the same site. Measured on CPython 3.14: `zipfile`
        truncates a member name at the first NUL on the way in, both through
        `writestr` and through a hand patched central directory, so
        `covers/1\\x00.jpg` reaches this code as `covers/1` and is refused for
        having no suffix. A test written for it passes without ever reaching the
        guard.
        """
        with caplog.at_level("WARNING", logger="endpaper.backup"):
            restored = self._restored_with(client, admin, library, {f"covers/{'n' * 300}.jpg": JPEG_BYTES})

        assert restored["covers"] == 0
        # **The count alone does not say the write was reached.** Zero covers is
        # equally what an entry refused by `_safe_cover_name` upstream produces,
        # so a length check added there later would leave this green and
        # covering nothing. The log line is the proof, and the body is
        # `JPEG_BYTES`, so the sniff cannot be the reason for the decline.
        # 120 because the warning truncates each name at that.
        assert "n" * 120 in caplog.text

    @pytest.mark.parametrize("order", [("1.jpg", "1.png"), ("1.png", "1.jpg")])
    def test_two_entries_sharing_a_base_both_survive(self, client, admin, library, covers_dir, order):
        """Restore reproduces the directory the archive describes.

        A sweep here would delete a cover somebody can see. The route resolves a
        cover by the extension in the row's `cover_url`, never by looking for
        whatever is on disk, so for a library holding both the row names one of
        them and removing the loser 404s that row while the count still says it
        was restored. `uploads.write_image` is `replace_image` without the sweep
        for exactly this reason.

        **Parametrised over both orders, and that is the point**: an assertion on
        how many files remain passes whichever one is deleted. Reversing the
        archive's order must not change the answer.
        """
        first, second = order
        bodies = {"1.jpg": JPEG_BYTES, "1.png": PNG_BYTES}
        restored = self._restored_with(
            client,
            admin,
            library,
            {f"covers/{first}": bodies[first], f"covers/{second}": bodies[second]},
        )

        assert {p.name: p.read_bytes() for p in COVERS_DIR.glob("1.*")} == bodies
        assert restored["covers"] == 2


# ── Every value this schema exists to refuse, on whichever engine is running ──


class Refusal(NamedTuple):
    """One hostile value, the column it goes in, and why it must not land."""

    table: str
    column: str
    value: object
    why: str


#: A valid `catalogue_targets` row, taken from the revision that seeded the
#: table rather than typed out here, so a column added to that table arrives in
#: this baseline instead of turning every case below into a NOT NULL failure
#: wearing the name of a CHECK.
CATALOGUE_TARGET: dict[str, object] = dict(a_catalogue_source_becomes_a_row._SEEDED_ROWS[1])

#: The four tables whose CHECK constraints are security bounds, each with a row
#: that **must** land. Without these the corpus below passes on a baseline that
#: is broken for some other reason: every insert raises, every case is green,
#: and nothing has been asked about any constraint at all.
VALID_ROWS: dict[str, dict[str, object]] = {
    "catalogue_targets": CATALOGUE_TARGET,
    "catalogue_credentials": {"source": "bne", "envelope": "v1." + "a" * 40 + ".b.c"},
    "opds_servers": {
        "name": "The study",
        "base_url": "http://192.0.2.10:8083/opds",
        "credential_key": "opds-aa00",
    },
    "book_identifiers": {"instance_id": None, "scheme": "asin", "value": "B000123456"},
    "online_links": {"instance_id": None, "url": "https://d-nb.info/1234/04", "label": "Volltext"},
}

#: A NUL, spelled once. Every case using it is a value the tree records.
NUL = "\x00"

REFUSED: tuple[Refusal, ...] = (
    # ── catalogue_targets: the index columns reach a CQL query unquoted ──
    Refusal(
        "catalogue_targets",
        "isbn_index",
        "bath.isbn or 1=1",
        "the substitution the charset rule exists for",
    ),
    Refusal(
        "catalogue_targets",
        "isbn_index",
        "bath isbn",
        "a space alone, which is what a repertoire widened by [:space:] on one "
        "engine would admit and no legitimate index name carries",
    ),
    Refusal(
        "catalogue_targets",
        "isbn_index",
        f"bath.isbn{NUL} or 1=1",
        "the NUL concatenation the tree records: nine characters by SQLite's "
        "length() and seventeen bytes on disk",
    ),
    Refusal(
        "catalogue_targets",
        "isbn_index",
        "café",
        "one non ASCII letter, which a collation this deployment did not choose "
        "could otherwise fold into A-Za-z",
    ),
    Refusal(
        "catalogue_targets",
        "title_index",
        f"WOE{NUL} or 1=1",
        "the second index column, stated rather than assumed to follow",
    ),
    Refusal(
        "catalogue_targets",
        "title_index",
        "dc title",
        "the second index column's charset rule",
    ),
    Refusal(
        "catalogue_targets",
        "isbn_attribute",
        "7 @and @attr 1=4 x",
        "a string in a column declared INTEGER, which SQLite's affinity permits "
        "and only the typeof arm refuses there",
    ),
    Refusal(
        "catalogue_targets",
        "isbn_attribute",
        4,
        "a use attribute outside the one this schema knows",
    ),
    # ── catalogue_credentials.source: it travels into a URL path ──
    Refusal(
        "catalogue_credentials",
        "source",
        f"bne{NUL}../../books/5?",
        "the payload that steered an admin's own authenticated DELETE at /api/books/5",
    ),
    Refusal("catalogue_credentials", "source", "../../books/5?", "the same payload, plain"),
    Refusal("catalogue_credentials", "source", "BNE", "outside the repertoire"),
    Refusal("catalogue_credentials", "source", "café", "one non ASCII letter"),
    Refusal("catalogue_credentials", "source", "", "the floor"),
    Refusal("catalogue_credentials", "source", "x" * 33, "the ceiling"),
    # ── catalogue_credentials.envelope: the shape that is not a password ──
    Refusal(
        "catalogue_credentials",
        "envelope",
        "v1XYZ" + "z" * 40,
        "no separator at all, which is what a regex spelled ^v1.*.*.* admits and GLOB 'v1.*.*.*' never did",
    ),
    Refusal(
        "catalogue_credentials",
        "envelope",
        "hunter2hunter2hunter2hunter2hunter2hunter2",
        "a plaintext password written in by a hand edited archive",
    ),
    Refusal(
        "catalogue_credentials",
        "envelope",
        "xv1." + "a" * 40 + ".b.c",
        "a valid shape with a character in front of it, which is what an unanchored version pattern admits",
    ),
    Refusal("catalogue_credentials", "envelope", "v1.a.b.c", "shorter than any envelope this build writes"),
    Refusal(
        "catalogue_credentials",
        "envelope",
        "v1." + "a" * 40 + ".b",
        "two separators where the shape wants three",
    ),
    # ── opds_servers.credential_key: the two key spaces stay apart ──
    Refusal(
        "opds_servers",
        "credential_key",
        "bne",
        "a roster catalogue's key space, which is the row that had the "
        "library's sealed BNE login sent to an address the archive named",
    ),
    Refusal(
        "opds_servers",
        "credential_key",
        f"opds-1{NUL}../../books/5?",
        "the NUL concatenation the tree records for this column",
    ),
    Refusal(
        "opds_servers",
        "credential_key",
        "xopds-1",
        "the prefix off the front, which is the whole of what an anchor is: it "
        "passes every other arm, and an unanchored `~ 'opds-'` admits it",
    ),
    Refusal("opds_servers", "credential_key", "OPDS-1", "outside the repertoire"),
    Refusal("opds_servers", "credential_key", "opds.1", "a dot is not in the repertoire"),
    # ── opds_servers.base_url: a sync fetches it ──
    Refusal(
        "opds_servers",
        "base_url",
        "http:/",
        "one slash, which is what a regex spelled ^http://?* would admit if it compiled at all",
    ),
    Refusal("opds_servers", "base_url", "http://", "a scheme and no host"),
    Refusal(
        "opds_servers",
        "base_url",
        "ftp://http://x",
        "an http prefix that is not the prefix, which an unanchored pattern "
        "admits and a sync would then fetch over ftp",
    ),
    Refusal("opds_servers", "base_url", "file:///etc/passwd", "the wrong scheme entirely"),
    Refusal(
        "opds_servers",
        "base_url",
        f"http://x{NUL}" + "y" * 100_000,
        "the megabyte parked behind a NUL, which length() reported as 8",
    ),
    Refusal("opds_servers", "base_url", "http://" + "x" * 300, "the character ceiling"),
    # ── opds_servers.name ──
    Refusal("opds_servers", "name", "", "the floor"),
    Refusal("opds_servers", "name", "n" * 101, "the ceiling"),
    # ── book_identifiers.value: a token a machine wrote ──
    Refusal(
        "book_identifiers",
        "value",
        f"B0{NUL}" + "x" * 10_000,
        "the value a character ceiling alone admits on a Core insert",
    ),
    Refusal("book_identifiers", "value", "", "the floor"),
    Refusal("book_identifiers", "value", "x" * 61, "the ceiling"),
    Refusal("book_identifiers", "scheme", "kindle", "a scheme this release does not have"),
    # ── online_links.url: rendered as an href on the book page ──
    Refusal("online_links", "url", "javascript:alert(1)", "a scheme that runs code"),
    Refusal("online_links", "url", "data:text/html,x", "a scheme that carries a page"),
    Refusal("online_links", "url", "https://a.example/" + "x" * 2031, "one byte past the cap"),
    Refusal(
        "online_links",
        "url",
        "https://a.example/?" + "&" * 406,
        "425 bytes stored and 2,049 written, which the export would drop",
    ),
    Refusal("online_links", "relation", "mirror", "a relation this release does not have"),
)


def attempt(table_name: str, overrides: dict[str, object], instance_id: int | None) -> None:
    """One Core insert into one table, exactly as `restore` performs it.

    **Through Core and not through a model**, which is the whole point: `restore`
    inserts with `table.insert()`, so `@validates` never fires, no Pydantic model
    runs and no dataclass is constructed. Whatever refuses the row here is the
    database, and the database is all that stands between a hand edited archive
    and these columns.

    Its own session, committed, because a CHECK is enforced at the statement on
    SQLite and at the statement on Postgres but surfaces through the commit on
    some drivers. Rolling back in `finally` leaves nothing for the next case.
    """
    table = Base.metadata.tables[table_name]
    row = dict(VALID_ROWS[table_name]) | overrides
    if row.get("instance_id") is None and "instance_id" in row:
        row["instance_id"] = instance_id
    session = SessionLocal()
    try:
        session.execute(table.insert(), row)
        session.commit()
    finally:
        session.rollback()
        session.close()


def row_count(table_name: str) -> int:
    session = SessionLocal()
    try:
        return session.execute(
            select(func.count()).select_from(Base.metadata.tables[table_name])
        ).scalar_one()
    finally:
        session.close()


class TestTheSchemaRefusesEveryRecordedHostileValue:
    """The corpus, run against whichever engine the suite is pointed at.

    **Here rather than in `test_schema.py`, because `restore` is the writer
    every one of these constraints exists for.** It deletes and re-inserts whole
    tables through Core, so it is the one path into these columns with no
    validating arm on it, and an archive is a file somebody was handed.

    **It asserts that the value does not land, not which constraint refused it**,
    and that is what makes one corpus serve two engines. A NUL in a `varchar` is
    refused by a CHECK on SQLite and by the server's own encoding rule on
    Postgres, with different SQLSTATEs and different exception messages; what
    both engines owe this application is that the row is not there afterwards.

    **The positive controls are load bearing.** Without them a baseline row
    broken for any unrelated reason, a column added to a table, a NOT NULL nobody
    filled, makes every case below raise and every case below pass, and the
    corpus then says nothing about any constraint at all.
    """

    @pytest.fixture
    def an_instance_id(self, client, admin, make_book) -> int:
        """`book_identifiers.instance_id` is a foreign key, so its cases need a
        real instance or they fail on the reference rather than on the value."""
        book_id = make_book(admin["headers"], title="A book to hang an identifier on")["id"]
        session = SessionLocal()
        try:
            return session.get_one(Book, book_id).instance_id
        finally:
            session.close()

    @pytest.mark.parametrize("table_name", sorted(VALID_ROWS), ids=lambda name: name)
    def test_the_valid_row_lands(self, table_name, an_instance_id):
        """The control. Each baseline row is a row this application would write,
        so a corpus whose refusals are all really NOT NULL failures fails here
        first."""
        attempt(table_name, {}, an_instance_id)

        assert row_count(table_name) == 1

    @pytest.mark.parametrize(
        "case", REFUSED, ids=lambda case: f"{case.table}.{case.column}={case.value!r:.40}"
    )
    def test_the_value_is_refused(self, case: Refusal, an_instance_id):
        """Attempted, not reasoned about, and the table checked afterwards.

        The second assertion is not redundant with the first: a driver that
        raises after the row is committed, or a constraint silently dropped on
        one engine while the insert fails for an unrelated reason, are both
        green on `pytest.raises` alone.
        """
        with pytest.raises(DBAPIError):
            attempt(case.table, {case.column: case.value}, an_instance_id)

        assert row_count(case.table) == 0, case.why


class TestTheAppsOwnSecretsTravelSealed:
    """The four settings secrets in the archive, as `catalogue_credentials` travels: sealed,
    the key never with them, restored with the same key."""

    def _restore(self, client, admin, archive):
        response = client.post(
            "/api/backup/restore",
            files={"file": ("backup.zip", archive, "application/zip")},
            params={"confirm": True},
            headers=admin["headers"],
        )
        assert response.status_code == 200, response.text

    def test_the_archive_carries_no_secret_in_the_clear(self, client, admin, db, encryption_key):
        """Read inside the manifest: the archive is deflated, so its bytes hide plaintext too."""
        settings_store.set_value(db, SettingKey.MAIL_PASSWORD, "hunter2-plain")
        archive = client.get("/api/backup", headers=admin["headers"]).content
        with zipfile.ZipFile(BytesIO(archive)) as opened:
            manifest = opened.read(backup.MANIFEST_NAME).decode("utf-8")
        assert "mail_password" in manifest
        assert "hunter2-plain" not in manifest

    def test_a_restore_under_the_same_key_opens_it(self, client, admin, db, encryption_key):
        settings_store.set_value(db, SettingKey.MAIL_PASSWORD, "hunter2")
        archive = client.get("/api/backup", headers=admin["headers"]).content
        settings_store.set_value(db, SettingKey.MAIL_PASSWORD, "")
        self._restore(client, admin, archive)
        db.expire_all()
        assert settings_store.in_force(db, SettingKey.MAIL_PASSWORD) == "hunter2"

    def test_a_restore_under_another_key_leaves_it_to_be_entered_again(
        self, client, admin, db, encryption_key
    ):
        settings_store.set_value(db, SettingKey.MAIL_PASSWORD, "hunter2")
        archive = client.get("/api/backup", headers=admin["headers"]).content
        forget_any_encryption_key()
        credentials.store_key(credentials.generate_phrase())
        self._restore(client, admin, archive)
        db.expire_all()
        assert settings_store.unreadable_secrets(db) == ["mail_password"]

    def test_a_plaintext_secret_from_an_older_archive_is_sealed_on_restore(self, client, admin, db):
        store_plaintext(db, SettingKey.MAIL_PASSWORD, "hunter2")
        archive = client.get("/api/backup", headers=admin["headers"]).content
        credentials.store_key(credentials.generate_phrase())
        self._restore(client, admin, archive)
        db.expire_all()
        assert credentials.is_sealed(settings_store.get_raw(db, SettingKey.MAIL_PASSWORD))
        assert settings_store.in_force(db, SettingKey.MAIL_PASSWORD) == "hunter2"


class TestARestoreKeepsTheHarvestHonest:
    """A restore replaces every record a harvester reads, so it is settled as a
    whole by `harvest.wholesale`: tombstones travel, and a public record the
    archive does not hold answers as deleted afterwards."""

    def test_a_tombstone_survives_a_round_trip(self, client, admin, library, db):
        from models import OaiTombstone

        db.add(OaiTombstone(book_id=9999, datestamp=datetime(2020, 1, 1)))
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        backup.restore(db, data, _RESTORER)

        assert {row.book_id for row in db.query(OaiTombstone)} == {9999}

    def test_a_public_book_the_archive_lacks_is_tombstoned(self, client, admin, library, db, make_book):
        from models import OaiTombstone

        settings_store.record_oai_service(db)
        data = client.get("/api/backup", headers=admin["headers"]).content
        vanished = make_book(admin["headers"], title="Added after the backup")
        backup.restore(db, data, _RESTORER)

        assert {row.book_id for row in db.query(OaiTombstone)} == {vanished["id"]}

    def test_the_first_service_here_outlives_an_archive_from_before_it(self, client, admin, library, db):
        """Harvesters here saw what was public before the restore, so a later
        departure is still theirs to be told about."""
        data = client.get("/api/backup", headers=admin["headers"]).content
        settings_store.set_value(db, SettingKey.OAI_FIRST_SERVED, "2026-01-02T03:04:05")
        backup.restore(db, data, _RESTORER)

        db.expire_all()
        assert settings_store.get_raw(db, SettingKey.OAI_FIRST_SERVED) == "2026-01-02T03:04:05"

    def test_no_book_created_after_a_restore_takes_a_tombstoned_id(
        self, client, admin, library, db, make_book
    ):
        """On a fresh database the archive's Books set the id counter, and a
        record purged at head before the backup sits above every one of them."""
        from models import OaiTombstone

        kept = make_book(admin["headers"], title="Kept")
        purged = kept["id"] + 1
        db.add(OaiTombstone(book_id=purged, datestamp=datetime(2020, 1, 1)))
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        _forget_the_book_id_counter(db)
        backup.restore(db, data, _RESTORER)
        # Through the session: a restore ends every session issued before it.
        created = Book(title="After the restore", added_by_user_id=admin["user"]["id"])
        db.add(created)
        db.commit()

        assert created.id > purged
        db.expire_all()
        assert purged in {row.book_id for row in db.query(OaiTombstone)}

    def test_no_book_created_after_a_restore_takes_an_id_a_loan_count_names(
        self, client, admin, library, db, make_book
    ):
        """A purged item's monthly loan counts outlive it by id, so a reissued
        id would hand ten years of figures to a different item."""
        from models import CirculationMonth

        kept = make_book(admin["headers"], title="Kept")
        purged = kept["id"] + 1
        db.add(CirculationMonth(book_id=purged, year=2020, month=1, issued=1, renewed=0, returned_late=0))
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        _forget_the_book_id_counter(db)
        backup.restore(db, data, _RESTORER)
        created = Book(title="After the restore", added_by_user_id=admin["user"]["id"])
        db.add(created)
        db.commit()

        assert created.id > purged
        db.expire_all()
        assert {row.book_id for row in db.query(CirculationMonth)} == {purged}


class TestARestoreOntoAFreshDatabaseIssuesFreshIds:
    """An archive brings every row with its id and no table's id counter, so on
    a fresh Postgres database every sequence still stands below the restored
    rows. SQLite issues above the highest row by itself."""

    def test_a_tag_created_after_the_restore_takes_a_fresh_id(self, client, admin, library, db):
        data = client.get("/api/backup", headers=admin["headers"]).content
        _forget_every_id_counter(db)
        backup.restore(db, data, _RESTORER)
        highest = max(row.id for row in db.query(Tag))
        created = Tag(name="Added after the restore", category=TagCategory.CUSTOM)
        db.add(created)
        db.commit()

        assert created.id > highest

    def test_a_book_created_after_the_restore_never_mints_a_code_a_merge_carried(
        self, client, admin, db, make_book
    ):
        """A merge moves a deleted copy's code onto its keeper, so the archive
        holds a code minted from an id above every restored Book. A new Book
        given that id would mint it again, and its bulk assign would fail the
        unique index."""
        keeper = db.get(Book, make_book(admin["headers"], title="Keeper")["id"])
        carried_from = keeper.id + 3
        keeper.accession = accession.mint(carried_from)
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        _forget_the_book_id_counter(db)
        backup.restore(db, data, _RESTORER)
        # Through the session: a restore ends every session issued before it.
        created = Book(title="After the restore", added_by_user_id=admin["user"]["id"])
        db.add(created)
        db.commit()

        assert created.id > carried_from

    def test_a_book_created_after_the_restore_never_mints_a_code_a_merge_kept_as_an_existing_number(
        self, client, admin, db, make_book
    ):
        """A merge may keep a dropped copy's label as the survivor's existing number instead."""
        keeper = db.get(Book, make_book(admin["headers"], title="Keeper")["id"])
        carried_from = keeper.id + 3
        keeper.existing_number = accession.mint(carried_from)
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        _forget_the_book_id_counter(db)
        backup.restore(db, data, _RESTORER)
        created = Book(title="After the restore", added_by_user_id=admin["user"]["id"])
        db.add(created)
        db.commit()

        assert created.id > carried_from

    def test_a_copys_existing_number_survives_the_round_trip(self, client, admin, db, make_book):
        book_id = make_book(admin["headers"], title="Stamped")["id"]
        db.get(Book, book_id).existing_number = "K-12"
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        db.get(Book, book_id).existing_number = None
        db.commit()
        backup.restore(db, data, _RESTORER)
        db.expire_all()

        assert db.get(Book, book_id).existing_number == "K-12"

    @pytest.mark.parametrize("another_copy_stays", [True, False], ids=["weeded", "the last copy"])
    def test_a_book_created_after_the_restore_never_mints_a_purged_copys_code(
        self, client, admin, db, make_book, another_copy_stays
    ):
        """A purged copy leaves no row and no code in the archive, so only the
        counter's mark it carries keeps that id from being issued again. With
        no Book left, SQLite has no counter row for the restore to raise."""
        if another_copy_stays:
            make_book(admin["headers"], title="Keeper")
        purged_id = make_book(admin["headers"], title="Weeded")["id"]
        db.get(Book, purged_id).accession = accession.mint(purged_id)
        db.commit()
        client.delete(f"/api/books/{purged_id}", headers=admin["headers"])
        assert client.delete(f"/api/books/{purged_id}/permanent", headers=admin["headers"]).status_code == 204
        data = client.get("/api/backup", headers=admin["headers"]).content
        _forget_the_book_id_counter(db)
        backup.restore(db, data, _RESTORER)
        created = Book(title="After the restore", added_by_user_id=admin["user"]["id"])
        db.add(created)
        db.commit()

        assert created.id > purged_id

    def test_a_patron_registered_after_the_restore_never_takes_an_erased_patrons_id(self, client, admin, db):
        """The OpenAthens pseudonym is a digest of the id, so the newest patron
        erased before the backup, whose id no restored row carries, would reach
        OpenAthens as the next patron registered."""
        from models import Patron

        db.add(Patron(card_number="C1", surname="Lee"))
        erased = Patron(card_number="C2", surname="Ott")
        db.add(erased)
        db.commit()
        erased_id = erased.id
        db.delete(erased)
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        _forget_every_id_counter(db)
        backup.restore(db, data, _RESTORER)
        created = Patron(card_number="C3", surname="Kay")
        db.add(created)
        db.commit()

        assert created.id > erased_id

    def test_an_archive_without_the_mark_still_restores(self, client, admin, db, make_book):
        """An archive taken before the mark existed restores, its counter
        raised past its highest row as before."""
        book_id = make_book(admin["headers"], title="Kept")["id"]
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = backup.read_manifest(data)
        del manifest["highest_issued"]
        _forget_the_book_id_counter(db)
        backup.restore(db, _with_entry(data, backup.MANIFEST_NAME, json.dumps(manifest).encode()), _RESTORER)
        created = Book(title="After the restore", added_by_user_id=admin["user"]["id"])
        db.add(created)
        db.commit()

        assert created.id > book_id

    @pytest.mark.parametrize(
        "mark", [{"books": -1}, {"books": "12"}, {"books": True}, {"books": 2**31}, [["books", 3]]]
    )
    def test_a_malformed_mark_is_refused_before_anything_is_deleted(self, client, admin, db, make_book, mark):
        make_book(admin["headers"], title="Kept")
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = backup.read_manifest(data)
        manifest["highest_issued"] = mark
        forged = _with_entry(data, backup.MANIFEST_NAME, json.dumps(manifest).encode())

        with pytest.raises(backup.RestoreError):
            backup.restore(db, forged, _RESTORER)
        assert db.query(Book).count() == 1


class TestARestoreNeverLowersACounter:
    """The common restore is onto the same database: back up, label and purge a
    copy, restore. The archive's mark then stands below the live counter, and a
    counter lowered to it issues the purged copy's id, and its code, again."""

    def test_a_book_created_after_the_restore_never_takes_an_id_purged_after_the_backup(
        self, client, admin, db, make_book
    ):
        make_book(admin["headers"], title="Kept")
        data = client.get("/api/backup", headers=admin["headers"]).content
        purged_id = make_book(admin["headers"], title="Weeded after the backup")["id"]
        db.get(Book, purged_id).accession = accession.mint(purged_id)
        db.commit()
        client.delete(f"/api/books/{purged_id}", headers=admin["headers"])
        assert client.delete(f"/api/books/{purged_id}/permanent", headers=admin["headers"]).status_code == 204
        # Without this the test proves only "raised": the mark must stand below the live counter.
        assert backup.read_manifest(data)["highest_issued"]["books"] < purged_id
        backup.restore(db, data, _RESTORER)
        created = Book(title="After the restore", added_by_user_id=admin["user"]["id"])
        db.add(created)
        db.commit()

        assert created.id > purged_id


class TestTheMarkBoundsEveryRowTheArchiveRead:
    """The rows are read one table after another, and a copy can be created and
    purged in between. A mark read before them stands below that copy's id, and
    a restore onto a fresh database issues the id, and its code, again."""

    def test_a_copy_created_and_purged_while_the_tables_are_read_is_under_the_mark(
        self, db, admin, monkeypatch
    ):
        read_a_table = backup._stored_values
        purged: list[int] = []

        def read_after_a_purge(session, table):
            if not purged:
                book = Book(title="Weeded mid backup", added_by_user_id=admin["user"]["id"])
                session.add(book)
                session.commit()
                purged.append(book.id)
                session.delete(book)
                session.commit()
            return read_a_table(session, table)

        monkeypatch.setattr(backup, "_stored_values", read_after_a_purge)
        data = backup.build_archive(db)

        assert backup.read_manifest(data)["highest_issued"].get("books", 0) >= purged[0]


def _forget_every_id_counter(db) -> None:
    """Every counter as a fresh installation has it."""
    if db.get_bind().dialect.name == "sqlite":
        db.execute(text("DELETE FROM sqlite_sequence"))
    else:
        for table in Base.metadata.sorted_tables:
            if table.autoincrement_column is not None:
                db.execute(
                    text("SELECT setval(pg_get_serial_sequence(:table, :column), 1, false)"),
                    {"table": table.name, "column": table.autoincrement_column.name},
                )
    db.commit()


def _forget_the_book_id_counter(db) -> None:
    """The counter as a fresh installation has it, which a restore never carries."""
    if db.get_bind().dialect.name == "sqlite":
        db.execute(text("DELETE FROM sqlite_sequence WHERE name = 'books'"))
    else:
        db.execute(text("SELECT setval(pg_get_serial_sequence('books', 'id'), 1, false)"))
    db.commit()


def _with_entry(data: bytes, name: str, body: bytes) -> bytes:
    """The archive with entry `name` holding `body`, every other entry kept."""
    source = zipfile.ZipFile(BytesIO(data))
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for entry in source.namelist():
            archive.writestr(entry, body if entry == name else source.read(entry))
    return buffer.getvalue()


def _every_row(db) -> dict[str, list[Any]]:
    """Every row of every table a restore deletes, by table and in key order."""
    tables = [table for _name, _model, table in backup._TABLES] + [book_tags]
    return {
        table.name: [tuple(row) for row in db.execute(select(table).order_by(*table.primary_key.columns))]
        for table in tables
    }


def _restore(client, admin, data: bytes):
    return client.post(
        "/api/backup/restore",
        params={"confirm": True},
        files={"file": ("backup.zip", data, "application/zip")},
        headers=admin["headers"],
    )


LABELS_ENTRY = backup._LINES["vocabulary_labels"]


@pytest.fixture
def vocabulary(db):
    """A loaded copy of three labels, the table `_LINES` exists for."""
    db.add(VocabularyCopy(scheme="gnd", generation=1, entries=2, fetched_at=datetime(2026, 11, 20)))
    db.add_all(
        VocabularyLabel(scheme="gnd", generation=1, identifier=identifier, label=label, preferred=preferred)
        for identifier, label, preferred in (
            ("(DE-588)1", "Abfall", True),
            ("(DE-588)1", "Müll", False),
            ("(DE-588)2", "Bank <Möbel>", True),
        )
    )
    db.commit()


def _labels(db) -> list[tuple[str, str]]:
    db.expire_all()
    return sorted((row.identifier, row.label) for row in db.execute(select(VocabularyLabel)).scalars())


class TestATableTooLargeToHoldWholeRidesAsLines:
    """`vocabulary_labels` is an entry of JSON Lines that the manifest names,
    so neither the backup nor the restore holds a million rows at once."""

    def test_a_vocabulary_copy_comes_back_from_its_own_entry(self, client, admin, library, vocabulary, db):
        before = _labels(db)
        data = client.get("/api/backup", headers=admin["headers"]).content
        db.query(VocabularyLabel).delete()
        db.commit()

        assert read_manifest(data)["tables"]["vocabulary_labels"] == {"lines": LABELS_ENTRY}
        assert _restore(client, admin, data).status_code == 200
        assert _labels(db) == before

    def test_a_manifest_naming_another_entry_is_refused_before_anything_is_deleted(
        self, client, admin, library, vocabulary, db
    ):
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        manifest["tables"]["vocabulary_labels"] = {"lines": backup.MANIFEST_NAME}
        before = _labels(db)

        assert _restore(client, admin, rewrite(data, manifest)).status_code == 400
        assert _labels(db) == before

    def test_a_manifest_naming_an_entry_the_archive_lacks_is_refused_before_anything_is_deleted(
        self, client, admin, library, vocabulary, db
    ):
        """The other arm, which checks the entry is there before the deletes."""
        data = client.get("/api/backup", headers=admin["headers"]).content
        source = zipfile.ZipFile(BytesIO(data))
        buffer = BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for entry in source.namelist():
                if entry != LABELS_ENTRY:
                    archive.writestr(entry, source.read(entry))
        before = _labels(db)

        assert _restore(client, admin, buffer.getvalue()).status_code == 400
        assert _labels(db) == before

    @pytest.mark.parametrize(
        "body", [b"[1]\n", b"{not json\n", b"\n"], ids=["not a row", "not json", "blank"]
    )
    def test_a_line_that_is_not_a_row_refuses_the_whole_restore(
        self, client, admin, library, vocabulary, db, body
    ):
        """Refused part way through the inserts, so what stands is what was there."""
        data = client.get("/api/backup", headers=admin["headers"]).content
        good = zipfile.ZipFile(BytesIO(data)).read(LABELS_ENTRY)
        before = _labels(db)

        assert _restore(client, admin, _with_entry(data, LABELS_ENTRY, good + body)).status_code == 400
        assert _labels(db) == before

    def test_a_line_past_the_longest_is_refused_rather_than_buffered(
        self, client, admin, library, vocabulary, db, monkeypatch
    ):
        data = client.get("/api/backup", headers=admin["headers"]).content
        monkeypatch.setattr(backup, "_LINE_MAX", 40)

        assert _restore(client, admin, data).status_code == 400


class TestARestoreWaitsForNoVocabularyDownload:
    def test_a_restore_while_a_download_runs_is_a_409_and_changes_nothing(
        self, client, admin, library, vocabulary, db, tmp_path, monkeypatch
    ):
        """The restore empties the table the load is writing, and the load's
        swap would then make current a generation the restore had cut."""
        monkeypatch.setattr(vocabulary_copy, "_PROGRESS", {})
        monkeypatch.setattr(vocabulary_copy, "_THREADS", {})
        data = client.get("/api/backup", headers=admin["headers"]).content
        begun, held = threading.Event(), threading.Event()

        def answer(_request: httpx.Request) -> httpx.Response:
            begun.set()
            held.wait(30)
            return httpx.Response(503)

        with respx.mock:
            respx.get(vocabulary_copy.scheme("gnd").origin or "").mock(side_effect=answer)
            load = vocabulary_copy.start("gnd", tmp_path)
            try:
                assert begun.wait(30)
                res = _restore(client, admin, data)
            finally:
                held.set()
                load.join(timeout=30)

        assert res.status_code == 409
        assert _restore(client, admin, data).status_code == 200

    def test_a_restore_while_another_runs_is_a_409_naming_the_restore(self, client, admin, library):
        """The second restore is refused by the same lock a download takes, and
        must not be told that a download is running."""
        data = client.get("/api/backup", headers=admin["headers"]).content

        with vocabulary_copy.no_load():
            res = _restore(client, admin, data)

        assert res.status_code == 409
        assert res.json()["detail"] == "Not now: another restore is under way. Restore once it ends."


class TestARestoreLeavesTheEventLoopFree:
    def test_the_restore_runs_where_no_event_loop_is_running(self, client, admin, library, monkeypatch):
        """With both vocabularies loaded a restore takes minutes at the pod's
        CPU limit, and run on the loop it starves the liveness probe."""
        data = client.get("/api/backup", headers=admin["headers"]).content
        where: list[str] = []
        restore = backup.restore

        def watched(db, archive, actor):
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                where.append("off the loop")
            else:
                where.append("on the loop")
            return restore(db, archive, actor)

        monkeypatch.setattr(backup, "restore", watched)

        assert _restore(client, admin, data).status_code == 200
        assert where == ["off the loop"]


class TestAHarvestRunComesBack:
    """`harvests` goes back through a Core insert, so its `DegradingEnum`
    column is bound from the archive's string, and an archive written before
    a run kept where it stopped has rows without those keys."""

    @staticmethod
    def _runs(db) -> list[tuple]:
        db.expire_all()
        return [
            (run.id, run.metadata_format, run.resume_token, run.resume_skip, run.continues_harvest_id)
            for run in db.scalars(select(Harvest).order_by(Harvest.id))
        ]

    def test_a_truncated_run_and_the_run_carrying_it_on_come_back(self, client, admin, library, db):
        cut = Harvest(
            base_url="http://10.0.9.9:8080/oai",
            metadata_prefix="marcxml",
            metadata_format=HarvestFormat.MARCXML,
            resume_token="t1",
            resume_skip=3,
        )
        db.add(cut)
        db.flush()
        db.add(
            Harvest(
                base_url=cut.base_url,
                metadata_prefix="oai_dc",
                metadata_format=HarvestFormat.DUBLIN_CORE,
                resume_token="t2",
                resume_skip=0,
                continues_harvest_id=cut.id,
            )
        )
        db.commit()
        before = self._runs(db)
        data = client.get("/api/backup", headers=admin["headers"]).content

        backup.restore(db, data, _RESTORER)

        assert self._runs(db) == before
        assert [row[1] for row in before] == [HarvestFormat.MARCXML, HarvestFormat.DUBLIN_CORE]

    def test_an_archive_from_before_a_run_kept_where_it_stopped_still_restores(
        self, client, admin, library, db
    ):
        db.add(Harvest(base_url="http://10.0.9.9:8080/oai", metadata_prefix="marcxml"))
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        new = {"metadata_format", "resume_token", "resume_skip", "continues_harvest_id"}
        rows = manifest["tables"]["harvests"]
        manifest["tables"]["harvests"] = [{k: v for k, v in row.items() if k not in new} for row in rows]

        backup.restore(db, rewrite(data, manifest), _RESTORER)

        assert [row[1:] for row in self._runs(db)] == [(None, None, None, None)]


class TestAPatronAccountRidesTheArchive:
    def test_an_account_and_a_waiting_code_come_back_from_a_restore(self, client, admin, library, db):
        import patron_access
        from accounts import now as utc_now
        from enums import CodeDelivery, PatronCodePurpose
        from models import Patron, PatronAccount, PatronCode, User

        patron = Patron(card_number="C1", surname="Anna Kern")
        db.add(patron)
        db.commit()
        desk = db.get(User, admin["user"]["id"])
        assert desk is not None
        _row, code = patron_access.issue_code(
            db, patron, PatronCodePurpose.INVITE, CodeDelivery.SLIP, desk, utc_now()
        )
        db.commit()
        patron_access.redeem(db, code, "anna", "lantern-oak-river", utc_now())
        patron_access.issue_code(db, patron, PatronCodePurpose.RESET, CodeDelivery.SLIP, desk, utc_now())
        db.commit()
        before = _every_row(db)
        data = client.get("/api/backup", headers=admin["headers"]).content

        assert _restore(client, admin, data).status_code == 200

        db.expire_all()
        after = _every_row(db)
        assert after["patron_accounts"] == before["patron_accounts"] != []
        assert after["patron_codes"] == before["patron_codes"] != []
        assert db.scalars(select(PatronAccount)).one().username == "anna"
        assert len(db.scalars(select(PatronCode)).all()) == 2


class TestAPatronsNamesComeBackFolded:
    """`_fold_patron_names`: an older archive's one name split, and the folds derived rather than trusted."""

    @staticmethod
    def _archive_with(client, admin, db, **row: Any) -> bytes:
        from models import Patron

        db.add(Patron(card_number="C1", surname="Müller", given_names="Anna"))
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        [patron] = manifest["tables"]["patrons"]
        for key in ("surname", "given_names", "surname_folded", "given_names_folded"):
            patron.pop(key)
        patron.update(row)
        return rewrite(data, manifest)

    def _restored(self, client, admin, db, **row: Any) -> tuple[str, str | None, str, str | None]:
        from models import Patron

        res = _restore(client, admin, self._archive_with(client, admin, db, **row))
        assert res.status_code == 200, res.text
        db.expire_all()
        patron = db.scalars(select(Patron)).one()
        return patron.surname, patron.given_names, patron.surname_folded, patron.given_names_folded

    def test_an_archive_from_before_the_split_restores_split_and_folded(self, client, admin, library, db):
        assert self._restored(client, admin, db, name="Anna Müller") == ("Müller", "Anna", "muller", "anna")

    def test_a_fold_the_archive_carries_is_recomputed(self, client, admin, library, db):
        restored = self._restored(
            client, admin, db, surname="Müller", given_names=None, surname_folded="nobody"
        )

        assert restored == ("Müller", None, "muller", None)

    def test_a_surname_that_is_not_text_is_refused(self, client, admin, library, db):
        res = _restore(client, admin, self._archive_with(client, admin, db, surname=1))

        assert res.status_code == 400, res.text


class TestHoldsSurvive:
    """A patron's place in a title's queue is circulation the library promised
    (ticket 843): a restore that dropped it would put them back at the end."""

    def test_a_round_trip_returns_every_state_of_hold_and_the_pickup_a_filled_one_names(
        self, client, admin, library, make_book, db
    ):
        """Design, section 9: a waiting, a suspended, a filled and an expired
        hold, the filled one's pickup restored before it with the admin who
        put it aside past the limit."""
        from enums import HoldState, PickupSource
        from models import Book, Hold, Patron, Pickup

        book = db.get(Book, make_book(admin["headers"], title="Waited for")["id"])
        patrons = [Patron(card_number=f"C{index}", surname="Lee") for index in range(4)]
        db.add_all(patrons)
        db.commit()
        placed, closed = datetime(2026, 11, 2, 9, 0), datetime(2026, 11, 9, 9, 0)
        pickup = Pickup(
            book_id=book.id,
            loaned_to_patron_id=patrons[2].id,
            source=PickupSource.HOLD,
            requested_at=closed,
            over_limit_by_user_id=admin["user"]["id"],
        )
        db.add(pickup)
        db.flush()
        shapes: list[dict[str, Any]] = [
            {"not_wanted_after": date(2027, 1, 8)},
            {"suspended_until": date(2026, 12, 24)},
            {"state": HoldState.FILLED, "closed_at": closed, "pickup_id": pickup.id},
            {"state": HoldState.EXPIRED, "closed_at": closed, "not_wanted_after": date(2026, 11, 8)},
        ]
        for patron, shape in zip(patrons, shapes, strict=True):
            db.add(
                Hold(
                    instance_id=book.instance_id,
                    patron_id=patron.id,
                    source="desk",
                    placed_at=placed,
                    **shape,
                )
            )
        db.commit()

        def stored() -> list[tuple]:
            holds = [
                (
                    row.patron_id,
                    row.state,
                    row.not_wanted_after,
                    row.suspended_until,
                    row.closed_at,
                    row.pickup_id,
                )
                for row in db.query(Hold).order_by(Hold.id)
            ]
            pickups = [(row.id, row.over_limit_by_user_id) for row in db.query(Pickup)]
            return holds + pickups

        before = stored()
        data = client.get("/api/backup", headers=admin["headers"]).content
        db.query(Hold).delete()
        db.query(Pickup).delete()
        db.commit()

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 200, res.text
        db.expire_all()
        assert stored() == before
        assert before[-1] == (pickup.id, admin["user"]["id"])


class TestPickupsSurvive:
    """A copy put aside for a borrower is circulation the library promised, so
    a restore that dropped it would offer the copy to the next reader."""

    def test_a_round_trip_returns_a_pickup_with_its_state_borrower_and_date(
        self, client, admin, library, make_book, db
    ):
        from enums import PickupState
        from models import Pickup
        from tests.helpers import a_pickup

        held = make_book(admin["headers"], title="Held")["id"]
        until = datetime(2027, 1, 8, 17, 0)
        a_pickup(db, held, PickupState.READY, expires_at=until, user_id=admin["user"]["id"])
        data = client.get("/api/backup", headers=admin["headers"]).content
        db.query(Pickup).delete()
        db.commit()

        res = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", data, "application/zip")},
            headers=admin["headers"],
        )

        assert res.status_code == 200, res.text
        db.expire_all()
        rows = [(row.book_id, row.state, row.loaned_to_user_id, row.expires_at) for row in db.query(Pickup)]
        assert rows == [(held, PickupState.READY, admin["user"]["id"], until)]


class TestTheTalliesRestore:
    """Analytics A2: the tally rows travel, and counting resumes with an epoch."""

    def test_a_tally_row_survives_a_round_trip(self, client, admin, library, db):
        import tallies
        from models import TallyDay

        tallies.count(db, tallies.Measure.ISSUED, datetime(2026, 11, 30, 14, 30))
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        backup.restore(db, data, _RESTORER)

        # The library fixture counts its own copies and loan today; the row this test wrote is its day.
        day = db.query(TallyDay).filter(TallyDay.day == date(2026, 11, 30))
        assert [(row.measure, row.restricted, row.value) for row in day] == [("issued", False, 1)]

    def test_a_stations_count_survives_a_round_trip(self, client, admin, library, db):
        import tallies
        from models import TallyMonth

        tallies.count(db, tallies.Measure.RENEWED, datetime(2026, 11, 30, 14, 30), tallies.Dims(station_id=7))
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        backup.restore(db, data, _RESTORER)

        renewed = db.query(TallyMonth).filter(TallyMonth.measure == "renewed")
        assert [(row.station_id, row.value) for row in renewed] == [(7, 1)]

    def test_an_archive_from_before_stations_were_counted_restores_at_no_station(
        self, client, admin, library, db
    ):
        """Analytics A12: `station_id` is a key, and an older archive carries none."""
        from models import TallyMonth

        manifest = read_manifest(client.get("/api/backup", headers=admin["headers"]).content)
        for row in manifest["tables"]["tally_months"]:
            del row["station_id"]
        backup.restore(
            db, rewrite(client.get("/api/backup", headers=admin["headers"]).content, manifest), _RESTORER
        )

        db.expire_all()
        assert {row.station_id for row in db.query(TallyMonth)} == {0}

    def test_an_archive_with_no_epoch_restores_with_the_restore_instant(self, client, admin, library, db):
        import tallies

        manifest = read_manifest(client.get("/api/backup", headers=admin["headers"]).content)
        manifest["tables"]["settings"] = [
            row for row in manifest["tables"]["settings"] if row["key"] != SettingKey.STATISTICS_EPOCH.value
        ]
        data = rewrite(client.get("/api/backup", headers=admin["headers"]).content, manifest)
        before = datetime.now(UTC).replace(tzinfo=None)
        backup.restore(db, data, _RESTORER)

        db.expire_all()
        assert (tallies.epoch(db) or datetime.min) >= before

    def test_an_archive_carrying_an_epoch_keeps_it(self, client, admin, library, db):
        import tallies

        settings_store.set_value(db, SettingKey.STATISTICS_EPOCH, "2026-01-02T03:04:05")
        data = client.get("/api/backup", headers=admin["headers"]).content
        settings_store.set_value(db, SettingKey.STATISTICS_EPOCH, "2026-06-01T00:00:00")
        backup.restore(db, data, _RESTORER)

        db.expire_all()
        assert tallies.epoch(db) == datetime(2026, 1, 2, 3, 4, 5)

    def test_a_kept_search_term_survives_a_round_trip(self, client, admin, library, db):
        from models import SearchTerm

        kept = date(2026, 11, 2)
        db.add(SearchTerm(digest="d" * 64, term="moby dick", first_day=kept, last_day=kept, days=3))
        db.commit()
        data = client.get("/api/backup", headers=admin["headers"]).content
        backup.restore(db, data, _RESTORER)

        db.expire_all()
        assert [(row.term, row.days) for row in db.query(SearchTerm)] == [("moby dick", 3)]


class TestARestoreIsLoggedAsItsJob:
    def test_a_dropped_cover_url_is_recorded_by_its_host_under_the_restorers_job(
        self, client, admin, library, db
    ):
        data = client.get("/api/backup", headers=admin["headers"]).content
        manifest = read_manifest(data)
        book = next(row for row in manifest["tables"]["books"] if row["id"] == library["book"]["id"])
        instance = next(row for row in manifest["tables"]["instances"] if row["id"] == book["instance_id"])
        instance["cover_url"] = "//evil.invalid/x.jpg?token=QZ7SECRET"

        with rendered_records() as records:
            backup.restore(db, rewrite(data, manifest), _RESTORER)

        [dropped] = [r for r in records if r["event"] == "archive_cover_url.dropped"]
        assert (dropped["host"], dropped["job"], dropped["member_id"]) == (
            "evil.invalid",
            "backup.restore",
            _RESTORER.id,
        )
        assert "QZ7SECRET" not in json.dumps(records)


class TestTheBackupRecord:
    def test_building_an_archive_records_its_size(self, client, admin, library):
        data = client.get("/api/backup", headers=admin["headers"]).content
        with SessionLocal() as fresh:
            assert settings_store.backups(fresh).archive_bytes == len(data)

    def test_an_archive_whose_record_cannot_be_written_is_still_answered(
        self, admin, library, db, monkeypatch
    ):
        def refuse() -> None:
            raise OperationalError("COMMIT", {}, Exception("database is locked"))

        monkeypatch.setattr(db, "commit", refuse)
        data = backup.build_archive(db)
        monkeypatch.undo()

        assert backup.read_manifest(data)["tables"]
        assert settings_store.backups(db) == settings_store.Backups(None, None, None)

    def test_restoring_an_older_archive_keeps_the_later_build_and_stamps_the_restore(
        self, client, admin, library, db
    ):
        older = client.get("/api/backup", headers=admin["headers"]).content
        client.get("/api/backup", headers=admin["headers"])
        with SessionLocal() as fresh:
            later = settings_store.backups(fresh)

        backup.restore(db, older, _RESTORER)

        with SessionLocal() as fresh:
            found = settings_store.backups(fresh)
        assert (found.archived_at, found.archive_bytes) == (later.archived_at, later.archive_bytes)
        assert found.restored_at is not None
