"""The routes over loans of a file: library mode, who reads and returns which
loan, and the refusals as the client reads them.

The lending rules themselves are `tests/test_digital_loans.py`.
"""

import io
import json
import tempfile
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from pypdf import PdfReader

import lcp
import marking
import routers.digital_loans as digital_loans_router
import settings_store
from enums import RightsBasis, SettingKey
from main import app
from models import Book, DigitalCopy, DigitalLoan, TallyMonth, User
from tests.helpers import declaring, epub_bytes, pdf_bytes
from tests.test_lcp import V1, Replay, exchange


@pytest.fixture
def library_mode(db) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
    db.commit()


@pytest.fixture
def lendable(db, admin, make_book) -> int:
    """A public ebook whose file lends one copy at a time; its id."""
    book = make_book(admin["headers"], title="Faust", format="ebook")
    db.add(
        DigitalCopy(
            book_id=book["id"],
            store_path="a.epub",
            rights_basis=RightsBasis.LICENSED,
            copies_held=1,
            attested_at=datetime(2026, 11, 29),
        )
    )
    db.commit()
    return book["id"]


def borrow(client, user, book_id):
    return client.post(f"/api/digital-loans/books/{book_id}", headers=user["headers"])


def ids(client, user, path):
    body = client.get(f"/api/digital-loans{path}", headers=user["headers"]).json()
    return [item["id"] for item in body["items"]]


def test_a_household_lends_no_file(client, member, lendable):
    assert borrow(client, member, lendable).status_code == 404
    assert client.get("/api/digital-loans/mine", headers=member["headers"]).status_code == 404


@pytest.mark.usefixtures("library_mode")
class TestBorrowing:
    def test_a_member_borrows_for_the_loan_period(self, client, member, lendable):
        res = borrow(client, member, lendable)

        assert res.status_code == 201
        body = res.json()
        ends, starts = (datetime.fromisoformat(body[key]) for key in ("ends_at", "started_at"))
        assert (body["status"], body["borrower"], body["title"], (ends - starts).days) == (
            "active",
            "member",
            "Faust",
            14,
        )

    def test_the_last_copy_taken_answers_409_with_its_code(self, client, member, other_user, lendable):
        borrow(client, member, lendable)
        res = borrow(client, other_user, lendable)

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "all_copies_out")

    def test_an_admin_sets_the_loan_period(self, client, admin, member, lendable):
        assert (
            client.put("/api/digital-loans/rule", json={"loan_days": 3}, headers=admin["headers"]).status_code
            == 200
        )
        body = borrow(client, member, lendable).json()

        ends, starts = (datetime.fromisoformat(body[key]) for key in ("ends_at", "started_at"))
        assert (ends - starts).days == 3

    def test_a_member_does_not_set_the_loan_period(self, client, member):
        res = client.put("/api/digital-loans/rule", json={"loan_days": 3}, headers=member["headers"])
        assert res.status_code == 403


@pytest.mark.usefixtures("library_mode")
class TestEachReadsTheLoansTheirRoleAllows:
    def test_a_member_lists_only_their_own(self, client, member, other_user, lendable):
        mine = borrow(client, member, lendable).json()["id"]

        assert (ids(client, member, "/mine"), ids(client, other_user, "/mine")) == ([mine], [])

    def test_the_staff_list_is_an_admins(self, client, admin, member, lendable):
        loan = borrow(client, member, lendable).json()["id"]

        assert ids(client, admin, "") == [loan]
        assert client.get("/api/digital-loans", headers=member["headers"]).status_code == 403

    def test_a_loan_on_a_book_made_private_leaves_every_list(
        self, client, admin, member, other_user, db, lendable
    ):
        """Rooted at the Shelf: once the Book is another member's private one,
        neither its borrower nor an admin is shown it."""
        borrow(client, member, lendable)
        book = db.get(Book, lendable)
        book.is_private, book.added_by_user_id = True, other_user["user"]["id"]
        db.commit()

        assert (ids(client, member, "/mine"), ids(client, admin, "")) == ([], [])


@pytest.mark.usefixtures("library_mode")
class TestGivingBack:
    def test_the_borrower_returns_early_and_the_copy_is_free(self, client, member, other_user, lendable):
        loan = borrow(client, member, lendable).json()["id"]
        res = client.put(f"/api/digital-loans/{loan}/return", headers=member["headers"])

        assert res.json()["status"] == "returned"
        assert borrow(client, other_user, lendable).status_code == 201

    def test_another_members_loan_is_not_found(self, client, member, other_user, lendable):
        loan = borrow(client, member, lendable).json()["id"]
        res = client.put(f"/api/digital-loans/{loan}/return", headers=other_user["headers"])
        assert res.status_code == 404

    def test_an_admin_ends_any_loan(self, client, admin, member, lendable):
        loan = borrow(client, member, lendable).json()["id"]
        res = client.put(f"/api/digital-loans/{loan}/return", headers=admin["headers"])
        assert res.json()["status"] == "returned"

    def test_a_returned_loan_is_not_returned_twice(self, client, member, lendable):
        loan = borrow(client, member, lendable).json()["id"]
        client.put(f"/api/digital-loans/{loan}/return", headers=member["headers"])
        res = client.put(f"/api/digital-loans/{loan}/return", headers=member["headers"])
        assert res.status_code == 409


#: The licence the recorded v1 revoke names.
REVOKED_LICENCE = exchange(V1, "status_revoked")["response"]["body"]["id"]


@pytest.fixture
def lcp_server():
    """Answers the return route's LCP client with the transport handed in."""

    def install(transport) -> None:
        app.dependency_overrides[digital_loans_router.lcp_client] = lambda: lcp.Client(V1, transport)

    yield install
    app.dependency_overrides.pop(digital_loans_router.lcp_client, None)


def with_licence(db, loan_id: int) -> None:
    """The loan holding the licence the recorded revoke names, as a first fetch stores it."""
    db.get(DigitalLoan, loan_id).lcp_licence_id = REVOKED_LICENCE
    db.commit()


class _Failing:
    async def send(self, request: lcp.Request) -> lcp.Reply:
        return lcp.Reply(500, b"")


class _ReturnedAtTheServer:
    """A Status Server refusing to revoke a licence its reader already returned."""

    async def send(self, request: lcp.Request) -> lcp.Reply:
        if request.method == "PATCH":
            return lcp.Reply(400, b"")
        return lcp.Reply(200, json.dumps({"id": REVOKED_LICENCE, "status": "returned"}).encode())


@pytest.mark.usefixtures("library_mode")
class TestGivingBackALoanHoldingAnLcpLicence:
    def test_its_licence_is_revoked_and_the_copy_is_free(
        self, client, db, member, other_user, lendable, lcp_server
    ):
        loan = borrow(client, member, lendable).json()["id"]
        with_licence(db, loan)
        replay = Replay(V1, "revoke")
        lcp_server(replay)
        res = client.put(f"/api/digital-loans/{loan}/return", headers=member["headers"])
        assert res.json()["status"] == "returned"
        assert replay.exchanges == []
        assert borrow(client, other_user, lendable).status_code == 201

    def test_a_revoke_that_fails_leaves_the_loan_open(
        self, client, db, member, other_user, lendable, lcp_server
    ):
        loan = borrow(client, member, lendable).json()["id"]
        with_licence(db, loan)
        lcp_server(_Failing())
        res = client.put(f"/api/digital-loans/{loan}/return", headers=member["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (502, "lcp_not_revoked")
        assert borrow(client, other_user, lendable).status_code == 409

    def test_a_licence_returned_at_the_server_whose_revoke_is_refused_ends_the_loan(
        self, client, db, member, other_user, lendable, lcp_server
    ):
        """Otherwise the borrower who returned it in the reading app reads 502 until the hourly poll."""
        loan = borrow(client, member, lendable).json()["id"]
        with_licence(db, loan)
        lcp_server(_ReturnedAtTheServer())
        res = client.put(f"/api/digital-loans/{loan}/return", headers=member["headers"])
        assert res.json()["status"] == "returned"
        assert borrow(client, other_user, lendable).status_code == 201

    def test_with_lcp_no_longer_configured_the_loan_stays_open(self, client, db, member, lendable):
        loan = borrow(client, member, lendable).json()["id"]
        with_licence(db, loan)
        res = client.put(f"/api/digital-loans/{loan}/return", headers=member["headers"])
        assert res.status_code == 502
        db.expire_all()
        assert db.get(DigitalLoan, loan).given_back_at is None


@pytest.fixture
def store(tmp_path, monkeypatch) -> None:
    """The lending store holding `lendable`'s file, so an admin can rewrite its record."""
    (tmp_path / "a.epub").write_bytes(epub_bytes())
    monkeypatch.setenv("LENDING_STORE_DIR", str(tmp_path))


def put_copy(client, admin, book_id, rights):
    body = {"store_path": "a.epub", "rights": rights}
    return client.put(f"/api/digital-copies/{book_id}", json=body, headers=admin["headers"])


@pytest.mark.usefixtures("library_mode")
class TestALoanEndsWhenItsFileLeavesLending:
    def test_a_trashed_and_restored_book_brings_no_loan_back(
        self, client, admin, member, other_user, lendable
    ):
        borrow(client, member, lendable)
        assert client.delete(f"/api/books/{lendable}", headers=admin["headers"]).status_code == 204
        assert client.post(f"/api/books/{lendable}/restore", headers=admin["headers"]).status_code == 200

        assert ids(client, member, "/mine") == []
        assert borrow(client, other_user, lendable).status_code == 201

    def test_a_withdrawn_file_ends_its_loan(self, client, admin, member, lendable):
        borrow(client, member, lendable)
        assert client.delete(f"/api/digital-copies/{lendable}", headers=admin["headers"]).status_code == 204

        assert ids(client, member, "/mine") == []

    @pytest.mark.usefixtures("store")
    def test_a_file_left_with_no_basis_ends_its_loan(self, client, admin, member, lendable):
        borrow(client, member, lendable)
        assert put_copy(client, admin, lendable, None).status_code == 200

        assert ids(client, member, "/mine") == []

    @pytest.mark.usefixtures("store")
    def test_a_file_rewritten_with_its_basis_keeps_its_loan(self, client, admin, member, lendable):
        loan = borrow(client, member, lendable).json()["id"]
        assert put_copy(client, admin, lendable, {"basis": "licensed", "copies_held": 1}).status_code == 200

        assert ids(client, member, "/mine") == [loan]


@pytest.fixture
def shelved(tmp_path, monkeypatch) -> Path:
    """A lending store holding `lendable`'s file as a real EPUB; the store."""
    root = tmp_path / "shelved"
    root.mkdir()
    (root / "a.epub").write_bytes(epub_bytes())
    monkeypatch.setenv("LENDING_STORE_DIR", str(root))
    return root


def download_path(client, user, book_id) -> str:
    return borrow(client, user, book_id).json()["download_path"]


def refused(res) -> tuple[int, str]:
    return res.status_code, res.json()["detail"]["code"]


@pytest.mark.usefixtures("library_mode", "shelved")
class TestTheBorrowerDownloadsAMarkedFile:
    def test_the_file_carries_both_marks_and_no_personal_data(self, client, db, member, lendable):
        db.get(User, member["user"]["id"]).email = "reader@example.org"
        db.commit()
        path = download_path(client, member, lendable)
        res = client.get(path, headers=member["headers"])

        assert (res.status_code, res.headers["content-type"]) == (200, "application/epub+zip")
        mark = db.query(DigitalLoan).one().mark
        archive = zipfile.ZipFile(io.BytesIO(res.content))
        assert f'content="{mark}"' in archive.read("OEBPS/content.opf").decode()
        assert mark in archive.read("OEBPS/endpaper-loan-mark.xhtml").decode()
        served = b"".join(archive.read(name) for name in archive.namelist())
        assert (b"member" in served, b"reader@example.org" in served) == (False, False)

    def test_each_download_is_counted_and_a_refused_one_is_not(self, client, db, member, lendable):
        path = download_path(client, member, lendable)
        for _ in range(2):
            assert client.get(path, headers=member["headers"]).status_code == 200
        assert client.get(path[:-4] + "AAAA", headers=member["headers"]).status_code == 410

        downloads = db.query(TallyMonth).filter(TallyMonth.measure == "file_download")
        assert sum(row.value for row in downloads) == 2

    def test_the_saved_file_is_named_by_its_mark_and_never_cached(self, client, db, member, lendable):
        res = client.get(download_path(client, member, lendable), headers=member["headers"])

        mark = db.query(DigitalLoan).one().mark
        assert (res.headers["content-disposition"], res.headers["cache-control"]) == (
            f'attachment; filename="loan-{mark}.epub"',
            "private, no-store",
        )

    def test_the_stream_writes_nothing_to_disk(
        self, client, member, lendable, shelved, tmp_path, monkeypatch
    ):
        spare = tmp_path / "spare"
        spare.mkdir()
        monkeypatch.setattr(tempfile, "tempdir", str(spare))
        # One directory: the store holds one file and no folder, so a file
        # written anywhere under it adds an entry here.
        before = sorted((p, p.stat().st_mtime_ns) for p in shelved.iterdir())

        assert (
            client.get(download_path(client, member, lendable), headers=member["headers"]).status_code == 200
        )
        assert sorted((p, p.stat().st_mtime_ns) for p in shelved.iterdir()) == before
        assert list(spare.iterdir()) == []

    def test_only_the_borrower_is_shown_the_link(self, client, admin, member, lendable):
        borrow(client, member, lendable)

        mine = client.get("/api/digital-loans/mine", headers=member["headers"]).json()["items"][0]
        staff = client.get("/api/digital-loans", headers=admin["headers"]).json()["items"][0]
        assert (mine["downloads_left"], mine["download_path"] is not None) == (3, True)
        assert (staff["downloads_left"], staff["download_path"]) == (0, None)

    def test_a_file_whose_licence_forbids_adaptation_has_no_page(self, client, db, member, lendable):
        copy = db.query(DigitalCopy).one()
        copy.rights_basis, copy.licence_id, copy.copies_held = RightsBasis.OPEN_LICENCE, "CC-BY-ND-4.0", None
        db.commit()

        archive = zipfile.ZipFile(
            io.BytesIO(client.get(download_path(client, member, lendable), headers=member["headers"]).content)
        )
        assert "OEBPS/endpaper-loan-mark.xhtml" not in archive.namelist()
        assert db.query(DigitalLoan).one().mark in archive.read("OEBPS/content.opf").decode()


@pytest.mark.usefixtures("library_mode", "shelved")
class TestALinkIsRefused:
    def test_a_fourth_download(self, client, member, lendable):
        path = download_path(client, member, lendable)
        for _ in range(3):
            assert client.get(path, headers=member["headers"]).status_code == 200

        assert refused(client.get(path, headers=member["headers"])) == (410, "downloads_used")

    def test_a_link_past_48_hours(self, client, db, member, lendable):
        path = download_path(client, member, lendable)
        loan = db.query(DigitalLoan).one()
        loan.started_at -= timedelta(hours=48, minutes=1)
        db.commit()

        assert refused(client.get(path, headers=member["headers"])) == (410, "link_expired")

    def test_a_returned_loan(self, client, member, lendable):
        loan = borrow(client, member, lendable).json()
        client.put(f"/api/digital-loans/{loan['id']}/return", headers=member["headers"])

        assert refused(client.get(loan["download_path"], headers=member["headers"])) == (410, "loan_ended")

    def test_another_members_link(self, client, db, member, other_user, lendable):
        path = download_path(client, member, lendable)

        assert client.get(path, headers=other_user["headers"]).status_code == 404
        assert db.query(DigitalLoan).one().downloads == 0
        assert client.get(path, headers=member["headers"]).status_code == 200

    def test_a_forged_signature_counts_nothing(self, client, db, member, lendable):
        path = download_path(client, member, lendable)

        assert refused(client.get(path[:-4] + "AAAA", headers=member["headers"])) == (410, "loan_ended")
        assert db.query(DigitalLoan).one().downloads == 0

    @pytest.mark.parametrize("head", ["\u00b21", "\u0661"])
    def test_a_token_with_a_digit_from_another_script_is_not_found(self, client, member, lendable, head):
        borrow(client, member, lendable)

        res = client.get(f"/api/digital-loans/download/{head}.x", headers=member["headers"])
        assert res.status_code == 404

    def test_a_signature_in_another_script_is_forged(self, client, db, member, lendable):
        loan = borrow(client, member, lendable).json()

        res = client.get(f"/api/digital-loans/download/{loan['id']}.\u00e9", headers=member["headers"])
        assert refused(res) == (410, "loan_ended")
        assert db.query(DigitalLoan).one().downloads == 0

    def test_an_entry_in_a_method_zipfile_cannot_read_counts_nothing(
        self, client, db, member, lendable, shelved
    ):
        path = download_path(client, member, lendable)
        (shelved / "a.epub").write_bytes(declaring(epub_bytes(), "OEBPS/c1.xhtml", method=9))

        assert refused(client.get(path, headers=member["headers"])) == (409, "cannot_be_marked")
        assert db.query(DigitalLoan).one().downloads == 0

    def test_a_household_install(self, client, db, member, lendable):
        path = download_path(client, member, lendable)
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        db.commit()

        assert client.get(path, headers=member["headers"]).status_code == 404


@pytest.fixture
def a_pdf(db, lendable, shelved) -> Path:
    """`lendable`'s file as a real PDF in the store; its path."""
    db.query(DigitalCopy).one().store_path = "a.pdf"
    db.commit()
    path = shelved / "a.pdf"
    path.write_bytes(pdf_bytes(pages=3))
    return path


@pytest.mark.usefixtures("library_mode")
class TestALentPdf:
    def test_carries_the_footer_and_both_metadata_marks_and_no_personal_data(
        self, client, db, member, lendable, a_pdf
    ):
        db.get(User, member["user"]["id"]).email = "reader@example.org"
        db.commit()
        res = client.get(download_path(client, member, lendable), headers=member["headers"])

        mark = db.query(DigitalLoan).one().mark
        assert (res.status_code, res.headers["content-type"]) == (200, "application/pdf")
        assert res.headers["content-disposition"] == f'attachment; filename="loan-{mark}.pdf"'
        reader = PdfReader(io.BytesIO(res.content))
        footer = f"Loan {mark}".encode()
        contents = [page.get_contents() for page in reader.pages]
        stamped = [part is not None and footer in part.get_data() for part in contents]
        assert stamped == [True, True, True]
        assert reader.metadata is not None
        assert reader.metadata["/EndpaperLoan"] == mark
        assert reader.xmp_metadata is not None
        assert f"<endpaper:loan>{mark}</endpaper:loan>" in reader.xmp_metadata.stream.get_data().decode()
        username = member["user"]["username"].encode()
        assert (username in res.content, b"reader@example.org" in res.content) == (False, False)

    @pytest.mark.parametrize(
        "content",
        [
            pytest.param(pdf_bytes(password="owner"), id="encrypted"),
            pytest.param(b"%PDF-1.7\n1 0 obj << /Type /Catalog", id="malformed"),
            pytest.param(
                pdf_bytes(pages=1).replace(
                    b"trailer\n<<\n", b"trailer\n<<\n/Encrypt << /Filter /Adobe.PubSec >>\n"
                ),
                id="encrypted by a handler pypdf does not implement",
            ),
        ],
    )
    def test_that_cannot_be_marked_is_refused_at_the_borrow(
        self, client, db, member, lendable, a_pdf, content
    ):
        a_pdf.write_bytes(content)

        assert refused(borrow(client, member, lendable)) == (409, "cannot_be_marked")
        assert db.query(DigitalLoan).count() == 0

    def test_past_the_size_bound_is_refused_at_the_borrow(
        self, client, db, member, lendable, a_pdf, monkeypatch
    ):
        monkeypatch.setattr("marking._MAX_PDF", a_pdf.stat().st_size - 1)

        assert refused(borrow(client, member, lendable)) == (409, "cannot_be_marked")
        assert db.query(DigitalLoan).count() == 0

    def test_changed_in_the_store_after_the_borrow_counts_nothing(self, client, db, member, lendable, a_pdf):
        path = download_path(client, member, lendable)
        a_pdf.write_bytes(pdf_bytes(password="owner"))

        assert refused(client.get(path, headers=member["headers"])) == (409, "cannot_be_marked")
        assert db.query(DigitalLoan).one().downloads == 0

    def test_whose_file_is_replaced_between_the_check_and_the_stream_counts_nothing(
        self, client, db, member, lendable, a_pdf, monkeypatch
    ):
        path = download_path(client, member, lendable)
        monkeypatch.setattr("marking.check", lambda *_args, **_kwargs: None)
        a_pdf.write_bytes(b"%PDF-1.7\n")

        assert refused(client.get(path, headers=member["headers"])) == (409, "cannot_be_marked")
        assert db.query(DigitalLoan).one().downloads == 0

    def test_is_rewritten_only_for_a_download_counted(self, client, member, lendable, a_pdf, monkeypatch):
        rewrites = []
        rewrite = marking._marked_pdf

        def counted(*args, **kwargs):
            rewrites.append(1)
            return rewrite(*args, **kwargs)

        monkeypatch.setattr(marking, "_marked_pdf", counted)
        path = download_path(client, member, lendable)
        answers = [client.get(path, headers=member["headers"]).status_code for _ in range(4)]

        assert (answers, borrow(client, member, lendable).status_code) == ([200, 200, 200, 410], 409)
        assert len(rewrites) == 3

    def test_is_streamed_with_nothing_written_to_disk(
        self, client, member, lendable, a_pdf, shelved, tmp_path, monkeypatch
    ):
        spare = tmp_path / "spare"
        spare.mkdir()
        monkeypatch.setattr(tempfile, "tempdir", str(spare))
        before = sorted((p, p.stat().st_mtime_ns) for p in shelved.iterdir())

        res = client.get(download_path(client, member, lendable), headers=member["headers"])

        assert (res.status_code, res.content[:5]) == (200, b"%PDF-")
        assert sorted((p, p.stat().st_mtime_ns) for p in shelved.iterdir()) == before
        assert list(spare.iterdir()) == []
