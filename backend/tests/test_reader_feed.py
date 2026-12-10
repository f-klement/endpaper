"""What the reader apps' feed says and who it names: the Basic header, the
lendable shelf, availability and paging.

The routes, library mode and the 401 are `tests/routers/test_reader_apps.py`.
"""

import base64
from datetime import datetime, timedelta

import pytest

import accounts
import digital_loans
import kosync
import lcp
import reader_feed
from enums import CollectionAccess, OwnershipStatus, RightsBasis
from models import Book, Collection, DigitalCopy, DigitalLoan, User
from tests.test_lcp import V1 as LCP_SERVERS

NOW = datetime(2026, 11, 29, 12, 0)


@pytest.fixture
def lend(db, admin, make_book):
    """A public ebook carrying a file on `basis`; its id."""

    def _lend(title: str = "Faust", basis: RightsBasis = RightsBasis.LICENSED, copies: int = 1) -> int:
        book = make_book(admin["headers"], title=title, format="ebook")
        held = {"copies_held": copies} if basis is RightsBasis.LICENSED else {}
        db.add(
            DigitalCopy(book_id=book["id"], store_path="a.epub", rights_basis=basis, attested_at=NOW, **held)
        )
        db.commit()
        return book["id"]

    return _lend


@pytest.fixture
def password(db, member) -> str:
    """A sync password minted for `member`."""
    minted = kosync.mint(db.get(User, member["user"]["id"]))
    db.commit()
    return minted


def header(text: str) -> str:
    return f"Basic {base64.b64encode(text.encode()).decode()}"


def account(db, user: dict) -> User:
    return db.get(User, user["user"]["id"])


def titles(db, user: dict, page: int = 1) -> list[str]:
    body = reader_feed.lendable(db, account(db, user), page, NOW)
    return [publication["metadata"]["title"] for publication in body["publications"]]


class TestTheBasicHeader:
    def test_names_the_member_whose_sync_password_it_carries(self, db, member, password):
        named = accounts.device_member(db, *reader_feed.credentials(header(f"member:{password}")))
        assert getattr(named, "username", None) == "member"

    @pytest.mark.parametrize(
        "authorization",
        [
            None,
            "Bearer abc",
            "Basic !!!",
            header("member"),
            "Basic " + base64.b64encode(b"member:\xff").decode(),
            header("member:"),
            header("member:wrong"),
        ],
        ids=["absent", "bearer", "not_base64", "no_colon", "not_utf8", "no_password", "wrong_password"],
    )
    def test_names_nobody_for_any_other(self, db, password, authorization):
        assert accounts.device_member(db, *reader_feed.credentials(authorization)) is None


class TestTheLendableShelf:
    def test_leaves_out_a_withdrawn_copy(self, db, lend, member):
        db.get(Book, lend()).ownership = OwnershipStatus.WITHDRAWN
        db.commit()
        assert titles(db, member) == []

    def test_leaves_out_a_restricted_copy_even_for_an_admin(self, db, lend, admin):
        book_id = lend()  # before the flush below, whose write lock the route's own session would wait on
        shelf = Collection(name="Archive", name_folded="archive", access=CollectionAccess.RESTRICTED)
        db.add(shelf)
        db.flush()
        db.get(Book, book_id).collection_id = shelf.id
        db.commit()

        assert titles(db, admin) == []

    def test_lists_by_title(self, db, lend, member):
        lend("Werther")
        lend("Faust")
        assert titles(db, member) == ["Faust", "Werther"]

    def test_an_open_file_names_no_copy_count(self, db, lend, member):
        lend(basis=RightsBasis.PUBLIC_DOMAIN)
        body = reader_feed.lendable(db, account(db, member), 1, NOW)

        properties = body["publications"][0]["links"][0]["properties"]
        assert ("copies" in properties, properties["availability"]["state"]) == (False, "available")


class TestPaging:
    def test_a_second_page_carries_the_rest_and_a_previous_link(self, db, lend, member, monkeypatch):
        monkeypatch.setattr(reader_feed, "PAGE_SIZE", 1)
        lend("Faust")
        lend("Werther")
        body = reader_feed.lendable(db, account(db, member), 2, NOW)

        rels = [link["rel"] for link in body["links"]]
        assert ([entry["metadata"]["title"] for entry in body["publications"]], "previous" in rels) == (
            ["Werther"],
            True,
        )

    def test_the_first_of_two_pages_links_the_next(self, db, lend, member, monkeypatch):
        monkeypatch.setattr(reader_feed, "PAGE_SIZE", 1)
        lend("Faust")
        lend("Werther")
        links = reader_feed.lendable(db, account(db, member), 1, NOW)["links"]

        assert [link["href"] for link in links if link["rel"] == "next"] == ["/opds/lendable?page=2"]


class TestAPageReadsTheSameStatementsWhateverItHolds:
    """`_metadata` and the link builders read only what the page's own
    statements loaded, so a field that lazy loads per Book shows here as a count
    that grows with the page. Each feed is read once first, so a cache filled on
    the first read cannot make the counts differ."""

    def test_on_the_lendable_feed(self, db, lend, member):
        lend("Faust")
        reader_feed.lendable(db, account(db, member), 1, NOW)
        one = _statements_in(db, lambda: reader_feed.lendable(db, account(db, member), 1, NOW))
        lend("Werther")
        lend("Wahlverwandtschaften")
        three = _statements_in(db, lambda: reader_feed.lendable(db, account(db, member), 1, NOW))
        assert one == three

    def test_on_the_loans_feed(self, db, lend, member):
        # Every Book is made before the session reads, whose lock the route's own session would wait on.
        first, *rest = [lend(title) for title in ("Faust", "Werther", "Wahlverwandtschaften")]
        borrower = account(db, member)
        digital_loans.borrow(db, db.get(Book, first), borrower, NOW)
        db.commit()
        reader_feed.loans(db, borrower, NOW)
        one = _statements_in(db, lambda: reader_feed.loans(db, borrower, NOW))
        for book_id in rest:
            digital_loans.borrow(db, db.get(Book, book_id), borrower, NOW)
        db.commit()
        three = _statements_in(db, lambda: reader_feed.loans(db, borrower, NOW))
        assert one == three


def _statements_in(db, run) -> int:
    """How many statements one call issues, read at the engine, from a session
    holding nothing loaded, so each count starts from the same state."""
    from sqlalchemy import event

    from database import engine

    db.expire_all()
    seen: list[str] = []

    def record(conn, cursor, statement, *rest) -> None:
        seen.append(statement)

    # Removed by the object it was added with: a leaked listener records into
    # a list nobody reads for every later test in the worker.
    event.listen(engine, "before_cursor_execute", record)
    try:
        run()
    finally:
        event.remove(engine, "before_cursor_execute", record)
    return len(seen)


class TestALoansLink:
    def test_is_unavailable_once_its_downloads_are_used(self, db, lend, member):
        book = db.get(Book, lend())
        loan = digital_loans.borrow(db, book, account(db, member), NOW)
        loan.downloads = digital_loans.LINK_DOWNLOADS
        db.commit()

        (link,) = reader_feed.acquisition_links(loan, db.query(DigitalCopy).one(), NOW, lcp_offered=False)
        assert link["properties"]["availability"]["state"] == "unavailable"

    def test_carries_the_loans_dates_as_utc_instants(self, db, lend, member):
        book = db.get(Book, lend())
        loan = digital_loans.borrow(db, book, account(db, member), NOW)
        db.commit()

        (link,) = reader_feed.acquisition_links(
            loan, db.query(DigitalCopy).one(), NOW + timedelta(hours=1), lcp_offered=False
        )
        assert link["properties"]["availability"]["since"] == "2026-11-29T12:00:00Z"


@pytest.fixture
def lcp_ready(db, member, monkeypatch):
    """LCP configured and `member` holding a passphrase: a linked file is offered as a licence."""
    monkeypatch.setattr(lcp, "servers", lambda db: LCP_SERVERS)
    account(db, member).lcp_passphrase_digest = "0" * 64
    db.commit()


def _link_lcp(db, book_id: int, store_path: str = "a.epub") -> None:
    copy = db.query(DigitalCopy).filter(DigitalCopy.book_id == book_id).one()
    copy.lcp_content_id, copy.store_path = "6f1c2a9e-3b2d-4c8e-9a41-0d6e5b7f8a10", store_path
    db.commit()


def _held_links(db, lend, member, store_path: str = "a.epub") -> tuple[int, list[dict]]:
    """A loan of a linked file to `member`; its id and the loans feed's links for it."""
    book_id = lend()
    _link_lcp(db, book_id, store_path)
    loan = digital_loans.borrow(db, db.get(Book, book_id), account(db, member), NOW)
    db.commit()
    (publication,) = reader_feed.loans(db, account(db, member), NOW)["publications"]
    return loan.id, publication["links"]


class TestALicenceLink:
    @pytest.mark.usefixtures("lcp_ready")
    def test_a_linked_file_is_offered_as_a_licence_beside_the_marked_file(self, db, lend, member):
        loan_id, (marked, licence) = _held_links(db, lend, member)

        assert marked["type"] == "application/epub+zip"
        assert (licence["href"], licence["type"]) == (
            f"/opds/loans/{loan_id}/licence",
            "application/vnd.readium.lcp.license.v1.0+json",
        )
        assert licence["properties"]["indirectAcquisition"] == [{"type": "application/epub+zip"}]
        assert licence["properties"]["availability"]["state"] == "ready"

    @pytest.mark.usefixtures("lcp_ready")
    def test_stays_ready_once_the_marked_files_downloads_are_used(self, db, lend, member):
        loan_id, _ = _held_links(db, lend, member)
        db.get(DigitalLoan, loan_id).downloads = digital_loans.LINK_DOWNLOADS
        db.commit()

        (publication,) = reader_feed.loans(db, account(db, member), NOW)["publications"]
        states = [link["properties"]["availability"]["state"] for link in publication["links"]]
        assert states == ["unavailable", "ready"]

    @pytest.mark.usefixtures("lcp_ready")
    def test_a_protected_pdf_is_named_as_one(self, db, lend, member):
        _, (_, licence) = _held_links(db, lend, member, store_path="a.pdf")
        assert licence["properties"]["indirectAcquisition"] == [{"type": "application/pdf+lcp"}]

    def test_is_not_offered_to_a_member_with_no_passphrase(self, db, lend, member, monkeypatch):
        monkeypatch.setattr(lcp, "servers", lambda db: LCP_SERVERS)
        _, links = _held_links(db, lend, member)
        assert [link["type"] for link in links] == ["application/epub+zip"]

    def test_is_not_offered_while_lcp_is_unconfigured(self, db, lend, member):
        account(db, member).lcp_passphrase_digest = "0" * 64
        db.commit()
        _, links = _held_links(db, lend, member)
        assert [link["type"] for link in links] == ["application/epub+zip"]

    @pytest.mark.usefixtures("lcp_ready")
    def test_a_file_with_no_lcp_link_is_offered_as_the_marked_file_alone(self, db, lend, member):
        digital_loans.borrow(db, db.get(Book, lend()), account(db, member), NOW)
        db.commit()
        (publication,) = reader_feed.loans(db, account(db, member), NOW)["publications"]
        assert [link["type"] for link in publication["links"]] == ["application/epub+zip"]

    @pytest.mark.usefixtures("lcp_ready")
    def test_a_borrows_answer_carries_the_licence_link(self, db, lend, member):
        book_id = lend()
        _link_lcp(db, book_id)
        loan = digital_loans.borrow(db, db.get(Book, book_id), account(db, member), NOW)
        db.commit()

        links = reader_feed.borrowed(db, account(db, member), loan, NOW)["links"]
        assert [link["href"] for link in links][1:] == [f"/opds/loans/{loan.id}/licence"]

    @pytest.mark.usefixtures("lcp_ready")
    def test_a_borrow_link_names_the_licence_a_borrow_yields(self, db, lend, member):
        _link_lcp(db, lend())
        (publication,) = reader_feed.lendable(db, account(db, member), 1, NOW)["publications"]
        (borrow,) = publication["links"]
        assert borrow["properties"]["indirectAcquisition"] == [
            {"type": "application/epub+zip"},
            {
                "type": "application/vnd.readium.lcp.license.v1.0+json",
                "child": [{"type": "application/epub+zip"}],
            },
        ]
