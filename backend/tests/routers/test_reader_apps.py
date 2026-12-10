"""The reader apps' OPDS feed over the wire: who signs in, what each document
lists, and a borrow and a download from an app.

What each document says is `tests/test_reader_feed.py`; the lending rules are
`tests/test_digital_loans.py`.
"""

import base64
import io
import json
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

import lcp
import reader_feed
import routers.reader_apps as reader_apps
import settings_store
from dependencies import DbSession
from enums import RightsBasis, SettingKey
from main import app
from models import Book, DigitalCopy, DigitalLoan, TallyMonth
from tests.conftest import TEST_PASSWORD
from tests.helpers import epub_bytes, rendered_records
from tests.routers.test_lcp import CONTENT, LICENCE_TYPE, V1, _recorded_member, _set_passphrase
from tests.test_lcp import Replay
from tests.test_lcp_licences import ENDS


@pytest.fixture
def library_mode(db) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
    db.commit()


def add_file(db, book_id: int, **rights) -> None:
    """A file on `book_id`, attested where `rights` names a basis, as the schema requires."""
    attested = datetime(2026, 11, 29) if rights else None
    db.add(DigitalCopy(book_id=book_id, store_path="a.epub", attested_at=attested, **rights))
    db.commit()


@pytest.fixture
def lendable(db, admin, make_book) -> int:
    """A public ebook whose file lends one copy at a time; its id."""
    book = make_book(admin["headers"], title="Faust", author="Goethe", format="ebook")
    add_file(db, book["id"], rights_basis=RightsBasis.LICENSED, copies_held=1)
    return book["id"]


@pytest.fixture
def shelved(tmp_path, monkeypatch) -> Path:
    """A lending store holding `lendable`'s file as a real EPUB; the store."""
    root = tmp_path / "shelved"
    root.mkdir()
    (root / "a.epub").write_bytes(epub_bytes())
    monkeypatch.setenv("LENDING_STORE_DIR", str(root))
    return root


def basic(username: str, password: str) -> dict[str, str]:
    encoded = base64.b64encode(f"{username}:{password}".encode()).decode()
    return {"Authorization": f"Basic {encoded}"}


def app_of(client, account) -> dict[str, str]:
    """The Basic header a reader app sends for this account, with a fresh sync password."""
    res = client.post("/api/kosync/account/password", headers=account["headers"])
    return basic(account["user"]["username"], res.json()["password"])


def hrefs(links, rel) -> list[str]:
    return [link["href"] for link in links if link["rel"] == rel]


def titles(client, app) -> list[str]:
    body = client.get("/opds/lendable", headers=app).json()
    return [publication["metadata"]["title"] for publication in body["publications"]]


def test_a_household_answers_404_before_any_credential(client):
    assert client.get("/opds").status_code == 404


@pytest.mark.usefixtures("library_mode")
class TestSigningIn:
    def test_no_credential_is_401_with_the_authentication_document(self, client):
        res = client.get("/opds/loans")

        assert (res.status_code, res.headers["content-type"]) == (401, reader_feed.AUTHENTICATION_TYPE)
        assert res.headers["www-authenticate"].startswith("Basic ")
        assert res.json()["authentication"][0]["type"] == "http://opds-spec.org/auth/basic"

    def test_the_sync_password_opens_the_start(self, client, member):
        res = client.get("/opds", headers=app_of(client, member))

        assert res.status_code == 200
        assert [entry["href"] for entry in res.json()["navigation"]] == ["/opds/loans", "/opds/lendable"]

    def test_the_request_record_names_the_member_an_app_signs_in_as(self, client, member):
        app = app_of(client, member)

        with rendered_records() as records:
            client.get("/opds", headers=app)

        (completed,) = [record for record in records if record["event"] == "request.completed"]
        assert completed["member_id"] == member["user"]["id"]

    def test_the_account_password_does_not_sign_in(self, client, member):
        app_of(client, member)
        assert client.get("/opds", headers=basic("member", TEST_PASSWORD)).status_code == 401

    def test_a_session_token_does_not_sign_in(self, client, member):
        assert client.get("/opds", headers=member["headers"]).status_code == 401

    def test_a_revoked_sync_password_is_refused(self, client, member):
        app = app_of(client, member)
        client.delete("/api/kosync/account/password", headers=member["headers"])

        assert client.get("/opds", headers=app).status_code == 401

    def test_the_authentication_document_answers_without_a_credential(self, client):
        assert client.get("/opds/auth").status_code == 200

    def test_a_request_with_no_credential_logs_no_refusal(self, client, caplog):
        with caplog.at_level("WARNING", logger="endpaper.reader_feed"):
            client.get("/opds")
        assert [record for record in caplog.records if record.name == "endpaper.reader_feed"] == []

    def test_a_wrong_credential_logs_a_refusal(self, client, member, caplog):
        with caplog.at_level("WARNING", logger="endpaper.reader_feed"):
            client.get("/opds", headers=basic("member", "wrong"))
        assert len([record for record in caplog.records if record.name == "endpaper.reader_feed"]) == 1

    def test_a_wrong_credential_is_recorded_without_either_half(self, client, member):
        with rendered_records() as records:
            client.get("/opds", headers=basic("READER-NAME-MARKER", "READER-KEY-MARKER"))

        (refused,) = [record for record in records if record["event"] == "device_sign_in.refused"]
        assert refused["door"] == "reader_feed"
        rendered = json.dumps(records)
        assert "READER-NAME-MARKER" not in rendered
        assert "READER-KEY-MARKER" not in rendered

    def test_an_unknown_path_is_404_and_not_the_page(self, client, member):
        res = client.get("/opds/nowhere", headers=app_of(client, member))
        assert (res.status_code, res.headers["content-type"]) == (404, "application/json")


@pytest.mark.usefixtures("library_mode")
class TestTheLendableFeed:
    def test_lists_a_lendable_file_with_its_borrow_link_and_free_copies(self, client, member, lendable):
        body = client.get("/opds/lendable", headers=app_of(client, member)).json()

        (publication,) = body["publications"]
        (link,) = publication["links"]
        assert (publication["metadata"]["title"], publication["metadata"]["author"]) == ("Faust", "Goethe")
        assert (link["rel"], link["href"]) == (
            "http://opds-spec.org/acquisition/borrow",
            f"/opds/books/{lendable}/borrow",
        )
        assert link["properties"]["copies"] == {"total": 1, "available": 1}

    def test_leaves_out_a_file_with_no_basis(self, client, db, admin, member, make_book):
        add_file(db, make_book(admin["headers"], title="Unattested", format="ebook")["id"])
        assert titles(client, app_of(client, member)) == []

    def test_leaves_out_another_members_private_book(self, client, db, member, other_user, lendable):
        book = db.get(Book, lendable)
        book.is_private, book.added_by_user_id = True, other_user["user"]["id"]
        db.commit()

        assert titles(client, app_of(client, member)) == []

    def test_shows_every_copy_out_as_unavailable(self, client, member, other_user, lendable):
        client.post(f"/opds/books/{lendable}/borrow", headers=app_of(client, other_user))
        body = client.get("/opds/lendable", headers=app_of(client, member)).json()

        properties = body["publications"][0]["links"][0]["properties"]
        assert (properties["availability"]["state"], properties["copies"]["available"]) == ("unavailable", 0)

    def test_offers_a_held_file_by_its_download_link(self, client, member, lendable):
        app = app_of(client, member)
        client.post(f"/opds/books/{lendable}/borrow", headers=app)
        links = client.get("/opds/lendable", headers=app).json()["publications"][0]["links"]

        assert [link["rel"] for link in links] == ["http://opds-spec.org/acquisition"]


@pytest.mark.usefixtures("library_mode")
class TestBorrowingFromAnApp:
    def test_answers_201_with_the_download_link(self, client, member, lendable):
        res = client.post(f"/opds/books/{lendable}/borrow", headers=app_of(client, member))

        assert (res.status_code, res.headers["content-type"]) == (201, reader_feed.PUBLICATION_TYPE)
        (link,) = res.json()["links"]
        assert link["href"].startswith("/opds/download/")
        assert link["properties"]["availability"]["state"] == "ready"

    def test_the_last_copy_taken_answers_the_apps_409(self, client, member, other_user, lendable):
        client.post(f"/opds/books/{lendable}/borrow", headers=app_of(client, other_user))
        res = client.post(f"/opds/books/{lendable}/borrow", headers=app_of(client, member))

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "all_copies_out")

    def test_a_get_borrows_as_the_app_follows_the_link(self, client, db, member, lendable):
        res = client.get(f"/opds/books/{lendable}/borrow", headers=app_of(client, member))
        assert (res.status_code, res.headers["content-type"], db.query(DigitalLoan).count()) == (
            201,
            reader_feed.PUBLICATION_TYPE,
            1,
        )

    @pytest.mark.parametrize("method", ["GET", "POST"])
    @pytest.mark.parametrize("site", ["cross-site", "same-site"])
    def test_a_borrow_another_site_sent_is_404(self, client, db, member, lendable, method, site):
        headers = {**app_of(client, member), "Sec-Fetch-Site": site}
        res = client.request(method, f"/opds/books/{lendable}/borrow", headers=headers)
        assert (res.status_code, db.query(DigitalLoan).count()) == (404, 0)

    def test_a_book_the_member_cannot_see_is_404(self, client, db, member, other_user, lendable):
        book = db.get(Book, lendable)
        book.is_private, book.added_by_user_id = True, other_user["user"]["id"]
        db.commit()

        res = client.post(f"/opds/books/{lendable}/borrow", headers=app_of(client, member))
        assert (res.status_code, db.query(DigitalLoan).count()) == (404, 0)


@pytest.mark.usefixtures("library_mode")
class TestTheLoansFeed:
    def test_lists_the_members_own_loans_and_nobody_elses(self, client, member, other_user, lendable):
        client.post(f"/opds/books/{lendable}/borrow", headers=app_of(client, member))

        mine = client.get("/opds/loans", headers=app_of(client, member)).json()["publications"]
        theirs = client.get("/opds/loans", headers=app_of(client, other_user)).json()["publications"]
        assert ([entry["metadata"]["title"] for entry in mine], theirs) == (["Faust"], [])

    def test_leaves_out_a_returned_loan(self, client, member, lendable):
        app = app_of(client, member)
        client.post(f"/opds/books/{lendable}/borrow", headers=app)
        loan = client.get("/api/digital-loans/mine", headers=member["headers"]).json()["items"][0]["id"]
        client.put(f"/api/digital-loans/{loan}/return", headers=member["headers"])

        assert client.get("/opds/loans", headers=app).json()["publications"] == []


@pytest.mark.usefixtures("library_mode", "shelved")
class TestDownloadingFromAnApp:
    def test_serves_the_marked_file_and_counts_it(self, client, db, member, lendable):
        app = app_of(client, member)
        href = client.post(f"/opds/books/{lendable}/borrow", headers=app).json()["links"][0]["href"]
        res = client.get(href, headers=app)

        loan = db.query(DigitalLoan).one()
        archive = zipfile.ZipFile(io.BytesIO(res.content))
        assert (res.status_code, loan.downloads) == (200, 1)
        assert f'content="{loan.mark}"' in archive.read("OEBPS/content.opf").decode()

    def test_another_members_link_is_404(self, client, member, other_user, lendable):
        borrowed = client.post(f"/opds/books/{lendable}/borrow", headers=app_of(client, member))
        res = client.get(borrowed.json()["links"][0]["href"], headers=app_of(client, other_user))

        assert res.status_code == 404


@pytest.fixture
def lcp_servers(client, admin, library_mode, encryption_key) -> None:
    """The library's LCP servers configured, as the recorded v1 exchanges name them."""
    assert client.put("/api/lcp/settings", json=V1, headers=admin["headers"]).status_code == 200


@pytest.fixture
def lcp_lent(db, admin, make_book, monkeypatch):
    """A loan to `user` of a file linked to the recorded content, ending with the recorded licence; its id.

    The route's clock stands inside the loan.
    """
    monkeypatch.setattr(reader_apps, "_now", lambda: datetime(2026, 12, 1, 12, 0))

    def lend(user) -> int:
        book = make_book(admin["headers"], title="Moby-Dick", format="ebook")["id"]
        add_file(db, book, rights_basis=RightsBasis.LICENSED, copies_held=1, lcp_content_id=CONTENT)
        loan = DigitalLoan(
            book_id=book, borrower_user_id=user["user"]["id"], started_at=datetime(2026, 11, 30), ends_at=ENDS
        )
        db.add(loan)
        db.commit()
        return loan.id

    return lend


@pytest.fixture
def replayed_licence():
    """The licence route's client answers from the recorded v1 issue."""
    held: dict[str, Replay] = {}

    def replayed(db: DbSession) -> lcp.Client:
        servers = lcp.servers(db)
        assert servers is not None
        held["transport"] = Replay(servers, "issue")
        return lcp.Client(servers, held["transport"])

    app.dependency_overrides[reader_apps.reader_feed_lcp_client] = replayed
    yield held
    app.dependency_overrides.pop(reader_apps.reader_feed_lcp_client, None)


@pytest.mark.usefixtures("lcp_servers")
class TestTheLicenceFromAnApp:
    def test_serves_the_borrowers_licence_as_the_apps_route_does(
        self, client, db, member, lcp_lent, replayed_licence
    ):
        _recorded_member(db, member)
        _set_passphrase(client, member)
        loan, app = lcp_lent(member), app_of(client, member)
        (publication,) = client.get("/opds/loans", headers=app).json()["publications"]
        (_, href) = hrefs(publication["links"], "http://opds-spec.org/acquisition")
        assert href == f"/opds/loans/{loan}/licence"
        res = client.get(href, headers=app)

        assert (res.status_code, res.headers["content-type"]) == (200, LICENCE_TYPE), res.text
        assert res.headers["content-disposition"].endswith('.lcpl"')

    def test_another_members_loan_is_404(self, client, member, other_user, lcp_lent, replayed_licence):
        _set_passphrase(client, member)
        res = client.get(f"/opds/loans/{lcp_lent(other_user)}/licence", headers=app_of(client, member))
        assert (res.status_code, len(replayed_licence["transport"].exchanges)) == (404, 1)

    @pytest.mark.parametrize("sent", ["nothing", "the web session", "the account password"])
    def test_anything_but_the_borrowers_sync_password_is_401_without_asking_the_server(
        self, client, member, lcp_lent, replayed_licence, sent
    ):
        _set_passphrase(client, member)
        headers = {
            "nothing": {},
            "the web session": member["headers"],
            "the account password": basic(member["user"]["username"], TEST_PASSWORD),
        }[sent]
        res = client.get(f"/opds/loans/{lcp_lent(member)}/licence", headers=headers)
        assert (res.status_code, "transport" in replayed_licence) == (401, False)

    def test_a_borrower_with_no_passphrase_answers_the_apps_409(
        self, client, member, lcp_lent, replayed_licence
    ):
        res = client.get(f"/opds/loans/{lcp_lent(member)}/licence", headers=app_of(client, member))
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "no_lcp_passphrase")

    def test_a_loan_whose_file_has_no_lcp_link_is_404_without_asking_the_server(
        self, client, db, member, lcp_lent, replayed_licence
    ):
        _set_passphrase(client, member)
        loan = lcp_lent(member)
        db.query(DigitalCopy).one().lcp_content_id = None
        db.commit()
        res = client.get(f"/opds/loans/{loan}/licence", headers=app_of(client, member))
        assert (res.status_code, len(replayed_licence["transport"].exchanges)) == (404, 1)


@pytest.mark.usefixtures("library_mode")
def test_unconfigured_lcp_is_404_to_a_signed_in_app_and_401_before(client, member, lcp_lent):
    loan = lcp_lent(member)
    signed_in = client.get(f"/opds/loans/{loan}/licence", headers=app_of(client, member))
    anonymous = client.get(f"/opds/loans/{loan}/licence")
    assert (signed_in.status_code, anonymous.status_code) == (404, 401)


@pytest.mark.usefixtures("library_mode")
class TestEachFeedFetchIsCounted:
    """Design DIG6: what reader apps ask of the feed, by document."""

    def test_a_signed_in_fetch_counts_under_its_document(self, client, db, member):
        app = app_of(client, member)
        for path in ("/opds", "/opds/loans", "/opds/lendable", "/opds/lendable"):
            assert client.get(path, headers=app).status_code == 200

        assert fetches(db) == {"start": 1, "loans": 1, "lendable": 2}

    def test_a_fetch_with_no_credential_counts_nothing(self, client, db):
        assert client.get("/opds/loans").status_code == 401
        assert client.get("/opds/auth").status_code == 200
        assert fetches(db) == {}


def fetches(db) -> dict[str, int]:
    rows = db.query(TallyMonth).filter(TallyMonth.measure == "feed_request")
    counted: dict[str, int] = {}
    for row in rows:
        counted[row.detail] = counted.get(row.detail, 0) + row.value
    return counted
