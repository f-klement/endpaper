"""An admin's open access run: `/api/open-access/run` and its accept.

Crossref and Unpaywall are answered by respx from the bodies recorded on
2026-12-01, so nothing here leaves the machine. The run is a task on the test
client's event loop; `settle` waits for it there, and `PACE_SECONDS` is zero
so a test never sleeps on Crossref's limit. `tests/test_open_access.py` holds
the run's own rules; these hold who may start it, which Books it asks about,
and what an accept writes.
"""

import json
from pathlib import Path
from typing import Any

import pytest
import respx
from sqlalchemy import insert, select, update

import database
import open_access
import settings_store
from enums import BookIdentifierScheme, SettingKey
from models import Book, BookIdentifier, OnlineLink, User

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "open_access_2026_12_01"
WORKS = "https://api.crossref.org/works"
DOI = "10.11647/obp.0095"
UNPAYWALL = f"https://api.unpaywall.org/v2/{DOI}"
ISBN = "9781783742387"
OTHER_ISBN = "9780140449136"
THIRD_ISBN = "9780306406157"
COPY = "https://doi.org/10.11647/obp.0095"
ADDRESS = "desk@library.invalid"
RUN = "/api/open-access/run"


def recorded(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


@pytest.fixture(autouse=True)
def no_pace(monkeypatch):
    monkeypatch.setattr(open_access, "PACE_SECONDS", 0)


@pytest.fixture
def services(db):
    """Crossref answering the one book DOI and Unpaywall its open copy, with the address set."""
    settings_store.set_value(db, SettingKey.OPEN_ACCESS_EMAIL, ADDRESS)
    db.commit()
    with respx.mock(assert_all_called=False) as mock:
        mock.get(WORKS).respond(200, json=recorded("crossref_book.json"))
        mock.get(UNPAYWALL).respond(200, json=recorded("unpaywall_open.json"))
        yield mock


def settle(client, headers: dict[str, str]) -> dict:
    """Wait for the run on the client's loop, then answer it as the admin's page would read it."""
    client.portal.call(open_access.settled)
    return client.get(RUN, headers=headers).json()


@pytest.fixture
def run_as(admin):
    return admin["headers"]


def crossref_calls(services) -> int:
    return sum(1 for call in services.calls if str(call.request.url).startswith(WORKS))


def recatalogue(book_id: int, isbn: str) -> None:
    """Give the Book another ISBN, as a merge onto another edition would: no route edits one by hand."""
    with database.SessionLocal() as session:
        session.get_one(Book, book_id).isbn = isbn
        session.commit()


def one_edition(db, *book_ids: int) -> None:
    """Make every Book an item of the first one's instance, as two copies of one edition are."""
    shared = db.get_one(Book, book_ids[0]).instance_id
    db.execute(update(Book).where(Book.id.in_(book_ids)).values(instance_id=shared))
    db.commit()


def dois() -> list[str]:
    with database.SessionLocal() as session:
        rows = session.scalars(
            select(BookIdentifier).where(BookIdentifier.scheme == BookIdentifierScheme.DOI)
        )
        return [row.value for row in rows]


def links() -> list[str]:
    with database.SessionLocal() as session:
        return [row.url for row in session.scalars(select(OnlineLink))]


class TestStartingARun:
    def test_a_member_may_not_start_one(self, client, member, services):
        assert client.post(RUN, headers=member["headers"]).status_code == 403

    def test_no_run_since_the_server_started_answers_null(self, client, run_as):
        assert client.get(RUN, headers=run_as).json() is None

    def test_it_asks_about_held_books_with_an_isbn_and_no_doi(self, client, run_as, make_book, services):
        make_book(run_as, isbn=ISBN)
        make_book(run_as, title="No ISBN")
        make_book(run_as, isbn=OTHER_ISBN, ownership="not_owned")
        held_doi = [{"scheme": "doi", "value": "10.1000/held"}]
        make_book(run_as, isbn=THIRD_ISBN, title="Has a DOI", identifiers=held_doi)

        body = client.post(RUN, headers=run_as).json()

        assert body["total"] == 1

    def test_another_members_private_book_is_never_asked_about(
        self, client, run_as, other_user, make_book, services
    ):
        make_book(other_user["headers"], isbn=ISBN, is_private=True)

        client.post(RUN, headers=run_as)
        body = settle(client, run_as)

        assert (body["total"], body["offers"], crossref_calls(services)) == (0, [], 0)

    def test_a_second_run_is_refused_while_one_goes(self, client, run_as, make_book, services, monkeypatch):
        monkeypatch.setattr(open_access, "PACE_SECONDS", 30)
        make_book(run_as, isbn=ISBN)
        make_book(run_as, isbn=OTHER_ISBN)
        client.post(RUN, headers=run_as)

        assert client.post(RUN, headers=run_as).status_code == 409

    def test_one_copy_of_each_edition_is_asked_about(self, client, db, run_as, make_book, services):
        first = make_book(run_as, isbn=ISBN)
        second = make_book(run_as, isbn=OTHER_ISBN)
        one_edition(db, first["id"], second["id"])
        recatalogue(second["id"], ISBN)

        body = client.post(RUN, headers=run_as).json()
        settle(client, run_as)

        assert (body["total"], crossref_calls(services)) == (1, 1)


class TestARun:
    def test_its_offers_are_listed_with_the_title_and_the_copy(self, client, run_as, make_book, services):
        book = make_book(run_as, isbn=ISBN, title="Sesame")

        client.post(RUN, headers=run_as)
        body = settle(client, run_as)

        assert body["state"] == "finished"
        assert (body["done"], body["failed"]) == (1, 0)
        assert [(o["book_id"], o["title"], o["doi"], o["open_copy"]["url"]) for o in body["offers"]] == [
            (book["id"], "Sesame", DOI, COPY)
        ]

    def test_a_stopped_run_never_reaches_its_next_book(
        self, client, run_as, make_book, services, monkeypatch
    ):
        """Thirty seconds of pace, so only the stop can end the wait before the second Book."""
        monkeypatch.setattr(open_access, "PACE_SECONDS", 30)
        make_book(run_as, isbn=ISBN)
        make_book(run_as, isbn=OTHER_ISBN)

        client.post(RUN, headers=run_as)
        client.delete(RUN, headers=run_as)
        body = settle(client, run_as)

        assert (body["state"], body["done"] < 2, crossref_calls(services) < 2) == ("stopped", True, True)

    def test_a_service_refusing_is_counted_and_offers_nothing(self, client, run_as, make_book, services):
        services.get(WORKS).respond(503)
        make_book(run_as, isbn=ISBN)

        client.post(RUN, headers=run_as)
        body = settle(client, run_as)

        assert (body["state"], body["failed"], body["offers"]) == ("finished", 1, [])

    def test_the_poll_reads_the_held_offers_from_one_snapshot(self, client, run_as, make_book, services):
        """The poll runs on a worker thread while the run, on the loop, holds more offers."""
        make_book(run_as, isbn=ISBN)
        client.post(RUN, headers=run_as)
        settle(client, run_as)
        run = open_access.current()
        assert run is not None
        run.found = Growing(run.found)

        assert client.get(RUN, headers=run_as).status_code == 200


class Growing(dict):
    """Held offers that gain one while they are walked key by key, as `_hold` may add one mid poll."""

    def __iter__(self):
        for key in dict.__iter__(self):
            self[-key] = self[key]
            yield key

    def items(self):
        for key in dict.__iter__(self):
            self[-key] = self[key]
            yield key, self[key]


class TestAcceptingFromARun:
    def test_the_doi_and_the_link_are_kept_and_the_offer_leaves_the_list(
        self, client, run_as, make_book, services
    ):
        book = make_book(run_as, isbn=ISBN)
        client.post(RUN, headers=run_as)
        settle(client, run_as)

        answer = client.post(
            f"{RUN}/accept", json={"book_ids": [book["id"]], "doi": True, "link": True}, headers=run_as
        )

        assert answer.json() == {"kept": [book["id"]], "not_kept": []}
        assert (dois(), links()) == ([DOI], [COPY])
        assert settle(client, run_as)["offers"] == []

    def test_an_accept_asks_neither_service_again(self, client, run_as, make_book, services):
        book = make_book(run_as, isbn=ISBN)
        client.post(RUN, headers=run_as)
        settle(client, run_as)
        before = services.calls.call_count

        client.post(
            f"{RUN}/accept", json={"book_ids": [book["id"]], "doi": True, "link": True}, headers=run_as
        )

        assert services.calls.call_count == before

    def test_only_the_halves_named_are_kept(self, client, run_as, make_book, services):
        book = make_book(run_as, isbn=ISBN)
        client.post(RUN, headers=run_as)
        settle(client, run_as)

        client.post(f"{RUN}/accept", json={"book_ids": [book["id"]], "link": True}, headers=run_as)

        assert (dois(), links()) == ([], [COPY])

    def test_a_book_the_run_holds_no_offer_for_is_not_kept(self, client, run_as, make_book, services):
        asked = make_book(run_as, isbn=ISBN)
        client.post(RUN, headers=run_as)
        settle(client, run_as)
        later = make_book(run_as, isbn=OTHER_ISBN)

        answer = client.post(
            f"{RUN}/accept", json={"book_ids": [later["id"], asked["id"]], "doi": True}, headers=run_as
        )

        assert answer.json() == {"kept": [asked["id"]], "not_kept": [later["id"]]}

    def test_a_book_whose_isbn_changed_since_the_run_is_not_kept(self, client, run_as, make_book, services):
        book = make_book(run_as, isbn=ISBN)
        client.post(RUN, headers=run_as)
        settle(client, run_as)
        recatalogue(book["id"], OTHER_ISBN)

        answer = client.post(f"{RUN}/accept", json={"book_ids": [book["id"]], "doi": True}, headers=run_as)

        assert (answer.json()["not_kept"], dois()) == ([book["id"]], [])

    def test_an_offer_kept_in_part_stays_listed_with_the_half_left(self, client, run_as, make_book, services):
        book = make_book(run_as, isbn=ISBN)
        client.post(RUN, headers=run_as)
        settle(client, run_as)

        client.post(f"{RUN}/accept", json={"book_ids": [book["id"]], "doi": True}, headers=run_as)

        offers = settle(client, run_as)["offers"]
        left = [(o["book_id"], o["open_copy"]["url"]) for o in offers]
        assert (dois(), left) == ([DOI], [(book["id"], COPY)])

    def test_a_link_is_not_kept_beside_a_doi_stored_since_the_run(
        self, client, db, run_as, make_book, services
    ):
        book = make_book(run_as, isbn=ISBN)
        client.post(RUN, headers=run_as)
        settle(client, run_as)
        instance_id = db.get_one(Book, book["id"]).instance_id
        db.execute(
            insert(BookIdentifier).values(
                instance_id=instance_id, scheme=BookIdentifierScheme.DOI, value="10.1000/stored"
            )
        )
        db.commit()

        answer = client.post(f"{RUN}/accept", json={"book_ids": [book["id"]], "link": True}, headers=run_as)

        assert (answer.json()["not_kept"], links()) == ([book["id"]], [])

    def test_an_edition_is_asked_and_kept_through_its_public_copy(
        self, client, db, run_as, other_user, make_book, services
    ):
        """The admin's own private copy, lower in id, would answer every accept with a 409."""
        mine = make_book(run_as, isbn=ISBN, is_private=True)
        theirs = make_book(other_user["headers"], isbn=ISBN)
        one_edition(db, theirs["id"], mine["id"])
        client.post(RUN, headers=run_as)
        settle(client, run_as)

        answer = client.post(
            f"{RUN}/accept", json={"book_ids": [theirs["id"]], "doi": True, "link": True}, headers=run_as
        )

        assert (answer.json()["kept"], dois()) == ([theirs["id"]], [DOI])

    def test_a_member_may_not_accept(self, client, member, run_as, make_book, services):
        book = make_book(run_as, isbn=ISBN)
        client.post(RUN, headers=run_as)
        settle(client, run_as)

        answer = client.post(
            f"{RUN}/accept", json={"book_ids": [book["id"]], "doi": True}, headers=member["headers"]
        )

        assert (answer.status_code, dois()) == (403, [])


class TestASecondAdmin:
    """Another admin reads and accepts from the first one's run only what they may see."""

    @pytest.fixture
    def second(self, db, member):
        db.get_one(User, member["user"]["id"]).is_admin = True
        db.commit()
        return member["headers"]

    @pytest.fixture
    def private_offer(self, client, run_as, make_book, services):
        book = make_book(run_as, isbn=ISBN, is_private=True)
        client.post(RUN, headers=run_as)
        settle(client, run_as)
        return book

    def test_the_first_admins_private_book_is_not_listed_to_them(self, client, second, private_offer):
        assert settle(client, second)["offers"] == []

    def test_the_first_admins_private_book_is_not_kept_by_them(self, client, second, private_offer):
        both = {"book_ids": [private_offer["id"]], "doi": True, "link": True}

        answer = client.post(f"{RUN}/accept", json=both, headers=second)

        assert (answer.json()["not_kept"], dois(), links()) == ([private_offer["id"]], [], [])
