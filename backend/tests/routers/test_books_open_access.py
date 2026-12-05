"""The open access offer and its acceptance: `GET` and `POST /api/books/{id}/open-access`.

Crossref and Unpaywall are answered by respx from the bodies recorded on
2026-12-01 under `fixtures/open_access_2026_12_01/`, so nothing here leaves
the machine. `test_open_access.py` holds the lookup's own rules; these hold
what the routes add: who may ask, what is stored, and what is never asked.
"""

import json
from pathlib import Path
from typing import Any

import pytest
import respx
from sqlalchemy import insert, select, update

import database
import ratelimit
import settings_store
from enums import BookIdentifierScheme, SettingKey
from models import MAX_ONLINE_LINKS_PER_BOOK, Book, BookIdentifier, OnlineLink
from routers.books import keep_open_access

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "open_access_2026_12_01"
WORKS = "https://api.crossref.org/works"
DOI = "10.11647/obp.0095"
UNPAYWALL = f"https://api.unpaywall.org/v2/{DOI}"
ISBN = "9781783742387"
COPY = "https://doi.org/10.11647/obp.0095"
ADDRESS = "desk@library.invalid"


def recorded(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


@pytest.fixture
def services():
    """Crossref answering the one book DOI and Unpaywall its open copy."""
    with respx.mock(assert_all_called=False) as mock:
        mock.get(WORKS).respond(200, json=recorded("crossref_book.json"))
        mock.get(UNPAYWALL).respond(200, json=recorded("unpaywall_open.json"))
        yield mock


@pytest.fixture
def an_address(db):
    settings_store.set_value(db, SettingKey.OPEN_ACCESS_EMAIL, ADDRESS)
    db.commit()


def offer(client, book_id: int, headers: dict[str, str]):
    return client.get(f"/api/books/{book_id}/open-access", headers=headers)


def accept(client, book_id: int, headers: dict[str, str], **halves: bool):
    return client.post(f"/api/books/{book_id}/open-access", json=halves, headers=headers)


def asked(services, url: str) -> int:
    return sum(1 for call in services.calls if str(call.request.url).startswith(url))


def charged(member: dict) -> int:
    """How many lookups the member's budget has spent."""
    return len(ratelimit.metadata_limiter._hits.get(member["user"]["username"], ()))


class TestTheOffer:
    def test_a_book_with_an_isbn_is_offered_its_doi_and_its_free_copy(
        self, client, member, make_book, services, an_address
    ):
        book = make_book(member["headers"], isbn=ISBN)

        body = offer(client, book["id"], member["headers"]).json()

        assert body["doi"] == DOI
        assert body["open_copy"] == {
            "url": COPY,
            "license": "cc-by",
            "host_type": "publisher",
            "version": "publishedVersion",
        }
        assert (body["doi_stored"], body["link_stored"], body["copy_asked"]) == (False, False, True)

    def test_without_a_contact_address_unpaywall_is_not_asked(self, client, member, make_book, services):
        book = make_book(member["headers"], isbn=ISBN)

        body = offer(client, book["id"], member["headers"]).json()

        assert (body["doi"], body["open_copy"], body["copy_asked"]) == (DOI, None, False)
        assert asked(services, "https://api.unpaywall.org") == 0

    def test_the_contact_address_reaches_both_services(self, client, member, make_book, services, an_address):
        book = make_book(member["headers"], isbn=ISBN)

        offer(client, book["id"], member["headers"])

        params = [call.request.url.params for call in services.calls]
        assert [p.get("mailto") or p.get("email") for p in params] == [ADDRESS, ADDRESS]

    def test_a_book_with_no_isbn_and_no_doi_asks_nobody(
        self, client, member, make_book, services, an_address
    ):
        book = make_book(member["headers"])

        body = offer(client, book["id"], member["headers"]).json()

        assert (body["doi"], body["open_copy"]) == (None, None)
        assert services.calls.call_count == 0

    def test_a_book_carrying_its_doi_is_not_asked_of_crossref(
        self, client, member, make_book, services, an_address
    ):
        book = make_book(member["headers"], identifiers=[{"scheme": "doi", "value": DOI}])

        body = offer(client, book["id"], member["headers"]).json()

        assert (body["doi"], body["doi_stored"]) == (DOI, True)
        assert asked(services, WORKS) == 0

    def test_a_book_with_no_isbn_and_no_doi_spends_none_of_the_members_budget(
        self, client, member, make_book, services, an_address
    ):
        book = make_book(member["headers"])

        offer(client, book["id"], member["headers"])

        assert charged(member) == 0

    def test_a_book_carrying_its_doi_and_an_isbn_is_not_asked_of_crossref(
        self, client, member, make_book, services, an_address
    ):
        book = make_book(member["headers"], isbn=ISBN, identifiers=[{"scheme": "doi", "value": DOI}])

        offer(client, book["id"], member["headers"])

        assert asked(services, WORKS) == 0

    def test_another_members_private_book_is_404_and_nobody_is_asked(
        self, client, member, other_user, make_book, services, an_address
    ):
        book = make_book(other_user["headers"], isbn=ISBN, is_private=True)

        res = offer(client, book["id"], member["headers"])

        assert res.status_code == 404
        assert services.calls.call_count == 0

    def test_a_service_that_fails_answers_503(self, client, member, make_book, an_address):
        book = make_book(member["headers"], isbn=ISBN)

        with respx.mock(assert_all_called=False) as mock:
            mock.get(WORKS).respond(500)
            res = offer(client, book["id"], member["headers"])

        assert res.status_code == 503

    def test_with_no_doi_from_crossref_unpaywall_is_not_asked(self, client, member, make_book, an_address):
        book = make_book(member["headers"], isbn=ISBN)

        with respx.mock(assert_all_called=False) as mock:
            mock.get(WORKS).respond(200, json=recorded("crossref_none.json"))
            body = offer(client, book["id"], member["headers"]).json()

        assert (body["doi"], body["copy_asked"]) == (None, False)
        assert asked(mock, "https://api.unpaywall.org") == 0

    def test_an_offer_spends_one_lookup_of_the_members_budget(self, client, member, make_book, services):
        book = make_book(member["headers"], isbn=ISBN)

        offer(client, book["id"], member["headers"])

        assert charged(member) == 1

    def test_unpaywall_refusing_the_address_says_an_admin_sets_it(
        self, client, member, make_book, an_address
    ):
        book = make_book(member["headers"], isbn=ISBN)

        with respx.mock(assert_all_called=False) as mock:
            mock.get(WORKS).respond(200, json=recorded("crossref_book.json"))
            mock.get(UNPAYWALL).respond(422)
            res = offer(client, book["id"], member["headers"])

        assert res.status_code == 503
        assert "An admin sets" in res.json()["detail"]


class TestAcceptingTheOffer:
    def test_both_halves_store_the_doi_and_a_version_link(
        self, client, member, make_book, services, an_address
    ):
        book = make_book(member["headers"], isbn=ISBN)

        body = accept(client, book["id"], member["headers"], doi=True, link=True).json()

        assert [(row["scheme"], row["value"]) for row in body["identifiers"]] == [("doi", DOI)]
        assert [(row["url"], row["relation"], row["label"]) for row in body["online_links"]] == [
            (COPY, "version", None)
        ]

    def test_the_doi_alone_stores_no_link(self, client, member, make_book, services, an_address):
        book = make_book(member["headers"], isbn=ISBN)

        body = accept(client, book["id"], member["headers"], doi=True).json()

        assert [row["value"] for row in body["identifiers"]] == [DOI]
        assert body["online_links"] == []

    def test_accepting_twice_stores_each_row_once(self, client, member, make_book, services, an_address):
        book = make_book(member["headers"], isbn=ISBN)
        accept(client, book["id"], member["headers"], doi=True, link=True)

        body = accept(client, book["id"], member["headers"], doi=True, link=True).json()

        assert (len(body["identifiers"]), len(body["online_links"])) == (1, 1)

    def test_a_link_past_the_per_book_cap_is_not_stored(
        self, client, db, member, make_book, services, an_address
    ):
        book = make_book(member["headers"], isbn=ISBN)
        instance_id = db.get(Book, book["id"]).instance_id
        db.add_all(
            OnlineLink(instance_id=instance_id, url=f"https://held.example/{n}")
            for n in range(MAX_ONLINE_LINKS_PER_BOOK)
        )
        db.commit()

        body = accept(client, book["id"], member["headers"], link=True).json()

        assert COPY not in [row["url"] for row in body["online_links"]]

    def test_another_members_private_book_is_404_and_nothing_is_stored(
        self, client, db, member, other_user, make_book, services, an_address
    ):
        book = make_book(other_user["headers"], isbn=ISBN, is_private=True)

        res = accept(client, book["id"], member["headers"], doi=True, link=True)

        assert res.status_code == 404
        assert db.get(Book, book["id"]).identifiers == []

    def test_a_private_copy_sharing_its_instance_with_a_public_one_is_refused(
        self, client, db, member, other_user, make_book, services, an_address
    ):
        mine = make_book(member["headers"], isbn=ISBN, is_private=True)
        theirs = make_book(other_user["headers"], isbn=ISBN)
        shared = db.get(Book, theirs["id"]).instance_id
        db.execute(update(Book).where(Book.id == mine["id"]).values(instance_id=shared))
        db.commit()

        res = accept(client, mine["id"], member["headers"], doi=True, link=True)

        assert res.status_code == 409
        db.expire_all()
        assert (db.get(Book, theirs["id"]).identifiers, db.get(Book, theirs["id"]).online_links) == ([], [])

    def test_an_accept_spends_one_lookup_of_the_members_budget(
        self, client, member, make_book, services, an_address
    ):
        book = make_book(member["headers"], isbn=ISBN)

        accept(client, book["id"], member["headers"], doi=True)

        assert charged(member) == 1

    def test_another_members_public_book_may_be_kept_on(
        self, client, member, other_user, make_book, services, an_address
    ):
        book = make_book(other_user["headers"], isbn=ISBN)

        res = accept(client, book["id"], member["headers"], doi=True)

        assert res.status_code == 200
        assert [row["value"] for row in res.json()["identifiers"]] == [DOI]

    def test_a_book_carrying_its_doi_keeps_the_link_without_asking_crossref(
        self, client, member, make_book, services, an_address
    ):
        book = make_book(member["headers"], identifiers=[{"scheme": "doi", "value": DOI}])

        body = accept(client, book["id"], member["headers"], link=True).json()

        assert asked(services, WORKS) == 0
        assert [row["url"] for row in body["online_links"]] == [COPY]

    def test_a_service_that_fails_answers_503_and_stores_nothing(
        self, client, db, member, make_book, an_address
    ):
        book = make_book(member["headers"], isbn=ISBN)

        with respx.mock(assert_all_called=False) as mock:
            mock.get(WORKS).respond(200, json=recorded("crossref_book.json"))
            mock.get(UNPAYWALL).respond(500)
            res = accept(client, book["id"], member["headers"], doi=True, link=True)

        assert res.status_code == 503
        db.expire_all()
        assert (db.get(Book, book["id"]).identifiers, db.get(Book, book["id"]).online_links) == ([], [])

    def test_a_doi_a_merge_landed_while_waiting_is_not_joined_by_a_second(
        self, client, db, member, make_book, services, an_address, monkeypatch
    ):
        book = make_book(member["headers"], isbn=ISBN)

        monkeypatch.setattr("routers.books.hold_book_ceilings", landed_then_hold("10.1000/merged"))

        body = accept(client, book["id"], member["headers"], doi=True).json()

        assert [row["value"] for row in body["identifiers"]] == ["10.1000/merged"]


class TestTheOneWriter:
    def test_nothing_written_ends_the_transaction_and_so_the_hold(self, db, member, make_book, monkeypatch):
        """Held past the answer, the Book's lock is kept while a run's accept takes the next one's."""
        made = make_book(member["headers"], isbn=ISBN)
        book = db.get_one(Book, made["id"])
        assert book.identifiers == []
        monkeypatch.setattr("routers.books.hold_book_ceilings", landed_then_hold(DOI))

        written = keep_open_access(book, DOI, None, db)

        assert (written, db.in_transaction()) == (False, False)


def landed_then_hold(doi: str):
    """`hold_book_ceilings` once another transaction's merge carried `doi` onto the instance."""

    def hold(session, book_id):
        instance_id = session.scalar(select(Book.instance_id).where(Book.id == book_id))
        session.execute(
            insert(BookIdentifier).values(instance_id=instance_id, scheme=BookIdentifierScheme.DOI, value=doi)
        )
        session.commit()
        return database.hold_book_ceilings(session, book_id)

    return hold
