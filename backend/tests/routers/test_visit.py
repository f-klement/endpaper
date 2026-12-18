"""Tests for backend/routers/visit.py: the catalogue in the building (ticket 825).

The rows are the public catalogue's whoever asks, a member's own session
included; the gate is library mode, not the publish switch; and the three
facts on top are counted over public copies alone.
"""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.routing import APIRoute
from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError

import accession
import mailer
import notifications
import ratelimit
import routers.visit
import settings_store
import tallies
from auth import _encode, create_cover_token, is_station_route
from database import engine
from enums import (
    LIVE_PICKUP_STATES,
    BookFormat,
    OwnershipStatus,
    PatronBlockKind,
    PickupSource,
    PickupState,
    SettingKey,
)
from main import app, iter_api_routes
from models import (
    Book,
    DigitalReference,
    Loan,
    Patron,
    PatronBlock,
    PatronMessage,
    Pickup,
    RefusedRequest,
    Station,
    TallyMonth,
)
from ratelimit import RateLimit, SlidingWindowLimiter
from routers.public import PUBLIC_PREFIX
from routers.visit import VISIT_PREFIX, visiting_device
from tests.helpers import a_minute_ago, a_pickup, items, rendered_records

HTTPS = {"X-Forwarded-Proto": "https"}
BOOKS = f"{VISIT_PREFIX}/books"


def _library(db, *, mode: bool = True, published: bool = False) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true" if mode else "false")
    settings_store.set_value(db, SettingKey.PUBLIC_CATALOGUE_ENABLED, "true" if published else "false")


@pytest.fixture
def station(client, admin, member) -> dict[str, str]:
    """A joined station's headers, enrolled for the member, through the API."""
    shown = client.post(
        "/api/stations",
        json={"user_id": member["user"]["id"], "label": "Reading room"},
        headers=admin["headers"] | HTTPS,
    )
    assert shown.status_code == 201, shown.text
    redeemed = client.post("/api/stations/redeem", json={"secret": shown.json()["secret"]}, headers=HTTPS)
    assert redeemed.status_code == 200, redeemed.text
    return {"Authorization": f"Bearer {redeemed.json()['access_token']}"}


@pytest.fixture
def shelf(db, admin, member):
    """A public book, the member's private one, and a trashed one.

    The private Book is the **station's own member's**, so a station or a
    session that read the member's shelf rather than the public one would list it.
    """
    public = Book(title="Public Book", author="A Writer", added_by_user_id=admin["user"]["id"], location="A1")
    private = Book(title="Private Book", added_by_user_id=member["user"]["id"], is_private=True)
    trashed = Book(
        title="Trashed Book",
        added_by_user_id=admin["user"]["id"],
        deleted_at=datetime.now(UTC).replace(tzinfo=None),
    )
    db.add_all([public, private, trashed])
    db.commit()
    return {"public": public.id, "private": private.id, "trashed": trashed.id}


def _copy(db, admin, book_id: int, **columns) -> int:
    original = db.get(Book, book_id)
    copy = Book(instance=original.instance, added_by_user_id=admin["user"]["id"], **columns)
    db.add(copy)
    db.commit()
    return copy.id


def _a_file_audiobook(db, admin, book_id: int) -> int:
    """An audiobook copy that a digital reference says is a file, not a disc."""
    copy = _copy(db, admin, book_id, format=BookFormat.AUDIOBOOK)
    db.add(DigitalReference(book_id=copy, root_label="/audio", relative_path="book.m4b"))
    db.commit()
    return copy


#: The copies the library may own as files rather than objects (owner, Q65).
FILES = ["ebook", "audiobook file"]


def _a_file(db, admin, book_id: int, kind: str) -> int:
    """An owned copy of `book_id`'s title that is an ebook or an audiobook file."""
    if kind == "ebook":
        return _copy(db, admin, book_id, format=BookFormat.EBOOK)
    return _a_file_audiobook(db, admin, book_id)


def _lend(db, admin, book_id: int) -> None:
    moment = datetime.now(UTC).replace(tzinfo=None)
    db.add(
        Loan(
            book_id=book_id,
            loaned_to_name="Kim",
            loaned_by_user_id=admin["user"]["id"],
            loaned_at=moment - timedelta(days=3),
            due_at=moment + timedelta(days=11),
        )
    )
    db.commit()


class TestWhoMayAsk:
    def test_nobody_is_refused(self, client, db, shelf):
        _library(db)
        assert client.get(BOOKS).status_code == 401

    def test_a_cover_token_is_refused(self, client, db, member, shelf):
        _library(db)
        token = create_cover_token(db, member["user"]["id"], member["user"]["username"])
        assert client.get(BOOKS, headers={"Authorization": f"Bearer {token}"}).status_code == 401

    def test_a_joined_station_is_served(self, client, db, station, shelf):
        _library(db)
        assert client.get(BOOKS, headers=station).status_code == 200

    def test_a_station_token_with_no_station_row_is_refused(self, client, db, member, shelf):
        _library(db)
        forged = _encode(
            db, member["user"]["id"], member["user"]["username"], scope="station", claims={"station": 999}
        )
        assert client.get(BOOKS, headers={"Authorization": f"Bearer {forged}"}).status_code == 401

    def test_a_members_session_is_served(self, client, db, member, shelf):
        _library(db)
        assert client.get(BOOKS, headers=member["headers"]).status_code == 200

    def test_a_joined_lectern_is_served(self, client, db, admin, shelf):
        assert client.get(BOOKS, headers=_lectern(client, db, admin)).status_code == 200

    def test_a_members_session_names_the_member_on_the_request_record(self, client, db, member, shelf):
        _library(db)
        with rendered_records() as records:
            client.get(BOOKS, headers=member["headers"])
        (completed,) = [record for record in records if record["event"] == "request.completed"]
        assert completed["member_id"] == member["user"]["id"]


def _lectern(client, db, admin, label: str = "Hall") -> dict[str, str]:
    """A joined Lectern's headers, through the API, in library mode."""
    _library(db)
    shown = client.post(
        "/api/stations", json={"kind": "visitor", "label": label}, headers=admin["headers"] | HTTPS
    )
    assert shown.status_code == 201, shown.text
    redeemed = client.post(
        "/api/visitor-devices/redeem", json={"secret": shown.json()["secret"]}, headers=HTTPS
    )
    assert redeemed.status_code == 200, redeemed.text
    return {"Authorization": f"Bearer {redeemed.json()['access_token']}"}


class TestTheLecternsPass:
    def test_it_answers_the_lecterns_name_and_when_its_pass_ends(self, client, db, admin):
        headers = _lectern(client, db, admin, "Hall")
        ends_at = db.query(Station).one().expires_at.replace(tzinfo=UTC)
        body = client.get(f"{VISIT_PREFIX}/pass", headers=headers).json()
        assert (body["label"], datetime.fromisoformat(body["ends_at"])) == ("Hall", ends_at)

    def test_a_members_session_is_refused(self, client, db, member):
        _library(db)
        assert client.get(f"{VISIT_PREFIX}/pass", headers=member["headers"]).status_code == 401


class TestTheLimitIsPerDevice:
    """Keyed on the device, because a building's terminals share one address."""

    def test_one_lectern_spending_its_limit_leaves_another_served(self, client, db, admin, monkeypatch):
        two = SlidingWindowLimiter(RateLimit(max_attempts=2, window_seconds=60))
        monkeypatch.setattr(routers.visit, "visit_limiter", two)
        first, second = _lectern(client, db, admin, "Hall"), _lectern(client, db, admin, "Stacks")
        answers = [client.get(BOOKS, headers=first).status_code for _ in range(3)]
        assert (answers, client.get(BOOKS, headers=second).status_code) == ([200, 200, 429], 200)


class TestTheGateIsLibraryMode:
    def test_library_mode_off_is_404_for_the_listing(self, client, db, station, shelf):
        _library(db, mode=False)
        assert client.get(BOOKS, headers=station).status_code == 404

    def test_library_mode_off_is_404_for_a_record(self, client, db, station, shelf):
        _library(db, mode=False)
        assert client.get(f"{BOOKS}/{shelf['public']}", headers=station).status_code == 404

    def test_an_unpublished_catalogue_is_still_served(self, client, db, station, shelf):
        """A library that keeps its catalogue off the internet still has a reading room."""
        _library(db, published=False)
        assert [book["title"] for book in items(client.get(BOOKS, headers=station))] == ["Public Book"]


class TestOnlyPublicRowsAreShown:
    @pytest.mark.parametrize("who", ["station", "member"])
    def test_the_listing_holds_the_public_book_alone(self, client, db, station, member, shelf, who):
        """The member's own session too: this is the room's view, not the member's shelf."""
        _library(db)
        headers = station if who == "station" else member["headers"]
        assert [book["title"] for book in items(client.get(BOOKS, headers=headers))] == ["Public Book"]

    @pytest.mark.parametrize("kind", ["private", "trashed"])
    @pytest.mark.parametrize("who", ["station", "member"])
    def test_a_hidden_book_is_404_by_id(self, client, db, station, member, shelf, kind, who):
        _library(db)
        headers = station if who == "station" else member["headers"]
        assert client.get(f"{BOOKS}/{shelf[kind]}", headers=headers).status_code == 404

    def test_a_public_book_is_served_by_id(self, client, db, station, shelf):
        _library(db)
        response = client.get(f"{BOOKS}/{shelf['public']}", headers=station)
        assert response.status_code == 200
        assert response.json()["title"] == "Public Book"


class TestTheSearchFindsABookByItsContentsNote:
    """Owner, Q365: the visit page's search box reads the contents note too."""

    def test_a_title_in_a_public_books_note_finds_it(self, client, db, station, shelf):
        _library(db)
        db.get(Book, shelf["public"]).contents_note = "The gift of the magi ; The ransom of Red Chief"
        db.commit()

        found = items(client.get(BOOKS, params={"q": "ransom of red"}, headers=station))

        assert [book["id"] for book in found] == [shelf["public"]]

    def test_the_station_members_own_private_note_is_not_found(self, client, db, station, shelf):
        """The station's member owns the private book; the room's view is the
        public one all the same."""
        _library(db)
        db.get(Book, shelf["private"]).contents_note = "The secret garden party"
        db.commit()

        assert items(client.get(BOOKS, params={"q": "secret garden"}, headers=station)) == []


class TestTheCopiesOnTheShelves:
    def test_a_lent_copy_is_counted_and_not_in(self, client, db, admin, station, shelf):
        _library(db)
        second = _copy(db, admin, shelf["public"], location="B2")
        _lend(db, admin, second)
        record = client.get(f"{BOOKS}/{shelf['public']}", headers=station).json()
        assert (record["copies"], record["copies_in"], record["locations"]) == (2, 1, ["A1", "B2"])

    def test_every_copy_out_reads_none_in(self, client, db, admin, station, shelf):
        _library(db)
        _lend(db, admin, shelf["public"])
        record = client.get(f"{BOOKS}/{shelf['public']}", headers=station).json()
        assert (record["copies"], record["copies_in"]) == (1, 0)

    def test_a_place_two_copies_share_is_named_once(self, client, db, admin, station, shelf):
        _library(db)
        _copy(db, admin, shelf["public"], location="A1")
        record = client.get(f"{BOOKS}/{shelf['public']}", headers=station).json()
        assert (record["copies"], record["locations"]) == (2, ["A1"])

    def test_a_private_copy_is_neither_counted_nor_placed(self, client, db, admin, member, station, shelf):
        _library(db)
        private = _copy(db, admin, shelf["public"], location="Bedroom")
        db.get(Book, private).is_private = True
        db.commit()
        record = client.get(f"{BOOKS}/{shelf['public']}", headers=station).json()
        assert (record["copies"], record["locations"]) == (1, ["A1"])

    def test_a_private_copys_loan_changes_nothing(self, client, db, admin, station, shelf):
        _library(db)
        private = _copy(db, admin, shelf["public"], is_private=True)
        _lend(db, admin, private)
        record = client.get(f"{BOOKS}/{shelf['public']}", headers=station).json()
        assert (record["copies"], record["copies_in"]) == (1, 1)

    @pytest.mark.parametrize(
        "columns",
        [
            {"ownership": OwnershipStatus.WITHDRAWN},
            {"ownership": OwnershipStatus.LOST},
            {"ownership": OwnershipStatus.NOT_OWNED},
            {"ownership": OwnershipStatus.UNKNOWN},
        ],
        ids=["withdrawn", "lost", "wishlist", "unknown"],
    )
    def test_a_copy_the_library_does_not_own_is_not_counted(self, client, db, admin, station, shelf, columns):
        _library(db)
        _copy(db, admin, shelf["public"], location="Nowhere", **columns)
        record = client.get(f"{BOOKS}/{shelf['public']}", headers=station).json()
        assert (record["copies"], record["locations"]) == (1, ["A1"])

    def test_a_printed_audiobook_is_counted(self, client, db, admin, station, shelf):
        """An audiobook with no digital reference is a disc on a shelf."""
        _library(db)
        _copy(db, admin, shelf["public"], format=BookFormat.AUDIOBOOK)
        record = client.get(f"{BOOKS}/{shelf['public']}", headers=station).json()
        assert record["copies"] == 2

    @pytest.mark.parametrize("kind", FILES)
    def test_an_owned_ebook_or_audiobook_file_is_counted(self, client, db, admin, station, shelf, kind):
        """Owner, Q65 of ticket 825: every copy the library owns counts."""
        _library(db)
        _a_file(db, admin, shelf["public"], kind)
        record = client.get(f"{BOOKS}/{shelf['public']}", headers=station).json()
        assert (record["copies"], record["copies_in"]) == (2, 2)

    def test_the_listing_carries_the_same_counts(self, client, db, admin, station, shelf):
        _library(db)
        _lend(db, admin, _copy(db, admin, shelf["public"], location="B2"))
        records = items(client.get(BOOKS, headers=station))
        assert [(r["copies"], r["copies_in"], r["locations"]) for r in records] == [(2, 1, ["A1", "B2"])]

    def test_never_a_due_date_or_a_borrower(self, client, db, admin, station, shelf):
        _library(db)
        _lend(db, admin, shelf["public"])
        body = client.get(f"{BOOKS}/{shelf['public']}", headers=station).text
        assert "Kim" not in body
        assert "due" not in body


class TestTheCallNumbersOnTheShelves:
    """Owner, Q356: the reader at the Lectern is shown each held copy's call
    number, read by the rule the public catalogue reads (`LibraryBookOut`)."""

    def test_a_copys_prefix_and_own_number_are_shown(self, client, db, admin, station, shelf):
        from models import Collection

        _library(db)
        reference = Collection(name="Reference", name_folded="reference", call_number_prefix="REF")
        db.add(reference)
        db.flush()
        _copy(db, admin, shelf["public"], collection_id=reference.id, call_number="920 SMI")

        record = client.get(f"{BOOKS}/{shelf['public']}", headers=station).json()

        assert record["call_numbers"] == [{"prefix": "REF", "number": "920 SMI"}]

    def test_a_restricted_copys_call_number_is_not_shown(self, client, db, admin, station, shelf):
        _library(db)
        hidden = _copy(db, admin, shelf["public"], call_number="VAULT 9")
        _restrict(db, hidden)

        assert client.get(f"{BOOKS}/{shelf['public']}", headers=station).json()["call_numbers"] == []


class TestTheCopyInFilter:
    """`copy_in=true` keeps the titles with a copy on the shelves now."""

    def _listed(self, client, station) -> set[int]:
        return {r["id"] for r in items(client.get(BOOKS, params={"copy_in": "true"}, headers=station))}

    def test_a_title_on_the_shelf_is_kept(self, client, db, station, shelf):
        _library(db)
        assert self._listed(client, station) == {shelf["public"]}

    def test_a_title_with_every_copy_out_is_left_out(self, client, db, admin, station, shelf):
        _library(db)
        _lend(db, admin, shelf["public"])
        assert self._listed(client, station) == set()

    def test_without_the_filter_a_title_out_is_still_listed(self, client, db, admin, station, shelf):
        _library(db)
        _lend(db, admin, shelf["public"])
        assert {r["id"] for r in items(client.get(BOOKS, headers=station))} == {shelf["public"]}

    def test_the_copy_out_keeps_its_title_while_a_sibling_is_in(self, client, db, admin, station, shelf):
        """The filter is per title, as `copies_in` is: the title's row stays
        while another copy of it is in, even when the row's own copy is out."""
        _library(db)
        _copy(db, admin, shelf["public"])
        _lend(db, admin, shelf["public"])
        assert self._listed(client, station) == {shelf["public"]}

    def test_a_private_copy_in_does_not_keep_a_title(self, client, db, admin, station, shelf):
        _library(db)
        _copy(db, admin, shelf["public"], is_private=True)
        _lend(db, admin, shelf["public"])
        assert self._listed(client, station) == set()

    @pytest.mark.parametrize(
        "columns",
        [
            {"ownership": OwnershipStatus.WITHDRAWN},
            {"ownership": OwnershipStatus.LOST},
            {"ownership": OwnershipStatus.NOT_OWNED},
            {"ownership": OwnershipStatus.UNKNOWN},
        ],
        ids=["withdrawn", "lost", "wishlist", "unknown"],
    )
    def test_a_copy_the_library_does_not_own_does_not_keep_a_title(
        self, client, db, admin, station, shelf, columns
    ):
        _library(db)
        _copy(db, admin, shelf["public"], **columns)
        _lend(db, admin, shelf["public"])
        assert self._listed(client, station) == set()

    @pytest.mark.parametrize("kind", FILES)
    def test_an_owned_ebook_or_audiobook_file_keeps_a_title(self, client, db, admin, station, shelf, kind):
        _library(db)
        _a_file(db, admin, shelf["public"], kind)
        _lend(db, admin, shelf["public"])
        assert self._listed(client, station) == {shelf["public"]}

    def test_a_returned_loan_leaves_the_copy_in(self, client, db, admin, station, shelf):
        _library(db)
        _lend(db, admin, shelf["public"])
        db.query(Loan).one().returned_at = datetime.now(UTC).replace(tzinfo=None)
        db.commit()
        assert self._listed(client, station) == {shelf["public"]}

    def test_the_rows_kept_are_the_rows_counting_a_copy_in(self, client, db, admin, station, shelf):
        """The filter and `copies_in` read one rule, `shelf._a_held_copy`."""
        _library(db)
        other = Book(title="Other Book", added_by_user_id=admin["user"]["id"])
        db.add(other)
        db.commit()
        _lend(db, admin, other.id)
        _copy(db, admin, shelf["public"], format=BookFormat.AUDIOBOOK)
        counted = {r["id"] for r in items(client.get(BOOKS, headers=station)) if r["copies_in"]}
        assert self._listed(client, station) == counted


class TestBothDoorsSayTheSame:
    """The station's "n of m in" and the internet's availability read one rule
    (`shelf.held_copies_of`), so one reader is never told two things."""

    @pytest.mark.parametrize(
        "columns",
        [
            {"ownership": OwnershipStatus.UNKNOWN},
            {"ownership": OwnershipStatus.NOT_OWNED},
        ],
        ids=["unknown", "wishlist"],
    )
    def test_a_copy_the_library_does_not_own_leaves_the_title_out_at_both(
        self, client, db, admin, station, shelf, columns
    ):
        _library(db, published=True)
        settings_store.set_value(db, SettingKey.PUBLIC_AVAILABILITY_ENABLED, "true")
        _copy(db, admin, shelf["public"], **columns)
        _lend(db, admin, shelf["public"])
        record = client.get(f"{BOOKS}/{shelf['public']}", headers=station).json()
        public = client.get(f"{PUBLIC_PREFIX}/books/{shelf['public']}/availability").json()
        assert (record["copies_in"], public) == (0, {"status": "on_loan"})

    @pytest.mark.parametrize("kind", FILES)
    def test_an_owned_ebook_or_audiobook_file_keeps_the_title_in_at_both(
        self, client, db, admin, station, shelf, kind
    ):
        _library(db, published=True)
        settings_store.set_value(db, SettingKey.PUBLIC_AVAILABILITY_ENABLED, "true")
        _a_file(db, admin, shelf["public"], kind)
        _lend(db, admin, shelf["public"])
        record = client.get(f"{BOOKS}/{shelf['public']}", headers=station).json()
        public = client.get(f"{PUBLIC_PREFIX}/books/{shelf['public']}/availability").json()
        assert (record["copies_in"], public) == (1, {"status": "on_shelf"})

    def test_a_title_the_library_does_not_own_has_no_public_availability(self, client, db, admin, shelf):
        """The station says "No copy on the shelves"; neither value is true of it."""
        _library(db, published=True)
        settings_store.set_value(db, SettingKey.PUBLIC_AVAILABILITY_ENABLED, "true")
        db.get(Book, shelf["public"]).ownership = OwnershipStatus.UNKNOWN
        db.commit()
        assert client.get(f"{PUBLIC_PREFIX}/books/{shelf['public']}/availability").status_code == 404


class TestTheListingIsARowPerTitle:
    """Owner, Q63 of ticket 825: a title the library holds several of is one
    row, at the station and on the internet alike."""

    def test_two_public_copies_are_one_row_with_both_places(self, client, db, admin, station, shelf):
        _library(db)
        _copy(db, admin, shelf["public"], location="B2")
        body = client.get(BOOKS, headers=station).json()
        rows = [(r["id"], r["copies"], r["locations"]) for r in body["items"]]
        assert (rows, body["total"]) == ([(shelf["public"], 2, ["A1", "B2"])], 1)

    def test_a_private_copy_adds_no_count_and_no_place_to_the_row(self, client, db, admin, station, shelf):
        _library(db)
        _copy(db, admin, shelf["public"], location="Bedroom", is_private=True)
        rows = [(r["copies"], r["locations"]) for r in items(client.get(BOOKS, headers=station))]
        assert rows == [(1, ["A1"])]

    def test_paging_by_one_meets_each_title_once_when_ids_interleave(self, client, db, admin, station, shelf):
        _library(db)
        other = Book(title="Zebra Book", added_by_user_id=admin["user"]["id"])
        db.add(other)
        db.commit()
        _copy(db, admin, shelf["public"])
        pages = [
            client.get(BOOKS, params={"page": page, "page_size": 1}, headers=station).json()
            for page in (1, 2, 3)
        ]
        walked = [r["id"] for body in pages for r in body["items"]]
        assert (walked, {body["total"] for body in pages}) == ([shelf["public"], other.id], {2})

    def test_the_row_is_a_copy_the_filters_kept(self, client, db, admin, station, shelf):
        _library(db)
        ebook = _copy(db, admin, shelf["public"], format=BookFormat.EBOOK)
        rows = items(client.get(BOOKS, params={"format": "ebook"}, headers=station))
        assert [(r["id"], r["copies"]) for r in rows] == [(ebook, 2)]

    def test_the_station_and_the_internet_list_the_same_rows_and_places(
        self, client, db, admin, station, shelf
    ):
        _library(db, published=True)
        _copy(db, admin, shelf["public"], location="B2")
        _copy(db, admin, shelf["public"], location="Bedroom", is_private=True)
        _copy(db, admin, shelf["public"], location="Gone", ownership=OwnershipStatus.WITHDRAWN)
        other = Book(title="Zebra Book", added_by_user_id=admin["user"]["id"], location="C3")
        db.add(other)
        db.commit()
        _copy(db, admin, other.id, location="C4")

        def listed(body: dict) -> tuple[list[tuple[int, list[str]]], int]:
            return [(r["id"], r["locations"]) for r in body["items"]], body["total"]

        visit = listed(client.get(BOOKS, headers=station).json())
        public = listed(client.get(f"{PUBLIC_PREFIX}/books").json())
        assert visit == public == ([(shelf["public"], ["A1", "B2"]), (other.id, ["C3", "C4"])], 2)


class TestTheSortIsThePublicOne:
    def test_newest_is_refused(self, client, db, station, shelf):
        _library(db)
        assert client.get(BOOKS, params={"sort": "newest"}, headers=station).status_code == 422


class TestTheLanguageFilter:
    def test_it_keeps_the_titles_catalogued_in_that_language(self, client, db, admin, station):
        _library(db)
        german = Book(title="Der Process", language="de", added_by_user_id=admin["user"]["id"])
        db.add_all([german, Book(title="The Trial", language="en", added_by_user_id=admin["user"]["id"])])
        db.commit()

        found = items(client.get(BOOKS, params={"language": "de"}, headers=station))

        assert [row["id"] for row in found] == [german.id]


class TestEveryVisitRouteIsGated:
    @staticmethod
    def _module_routes() -> list[APIRoute]:
        return [
            route
            for route in iter_api_routes(app.routes)
            if getattr(route.endpoint, "__module__", "") == "routers.visit"
        ]

    def test_there_are_routes_to_check(self):
        assert len(self._module_routes()) == 5

    def test_every_route_carries_the_gate(self):
        ungated = [
            route.path
            for route in self._module_routes()
            if visiting_device not in [d.call for d in route.dependant.dependencies]
        ]
        assert ungated == []

    def test_every_route_but_the_lecterns_own_three_is_one_a_station_may_call(self):
        """The news is the Lectern's own screen (owner, Q402 amended): it serves
        the items marked for the Lectern, and a station's catalogue never shows it,
        so a station's token is answered 401 there as at the pass."""
        unmarked = [route.path for route in self._module_routes() if not is_station_route(route.endpoint)]
        assert unmarked == [f"{VISIT_PREFIX}/pass", f"{VISIT_PREFIX}/news", f"{VISIT_PREFIX}/requests"]

    def test_the_one_write_is_the_typed_card_request(self):
        writing = [
            route.path
            for route in self._module_routes()
            if (route.methods or set()) - {"GET", "HEAD", "OPTIONS"}
        ]
        assert writing == [f"{VISIT_PREFIX}/requests"]

    def test_nothing_outside_the_module_serves_a_path_under_the_prefix(self):
        strangers = [
            route.path
            for route in iter_api_routes(app.routes)
            if route.path.startswith(f"{VISIT_PREFIX}/") or route.path == VISIT_PREFIX
            if getattr(route.endpoint, "__module__", "") != "routers.visit"
        ]
        assert strangers == []


def _restrict(db, book_id: int) -> None:
    """File `book_id` on a collection the library marked admins only."""
    from models import Collection

    shelf = Collection(name="Archive", name_folded="archive", access="restricted")
    db.add(shelf)
    db.flush()
    db.get(Book, book_id).collection_id = shelf.id
    db.commit()


class TestAnAdminsOnlyCopyAtTheLectern:
    """Ticket 824 phase 2, left for it by 825: a copy on a restricted shelf is
    never counted, placed or listed at the Lectern, whoever holds the device."""

    def test_it_is_neither_counted_nor_placed(self, client, db, admin, station, shelf):
        _library(db)
        hidden = _copy(db, admin, shelf["public"], location="Vault")
        _restrict(db, hidden)
        record = client.get(f"{BOOKS}/{shelf['public']}", headers=station).json()
        assert (record["copies"], record["copies_in"], record["locations"]) == (1, 1, ["A1"])

    def test_its_loan_changes_nothing(self, client, db, admin, station, shelf):
        _library(db)
        hidden = _copy(db, admin, shelf["public"])
        _lend(db, admin, hidden)
        _restrict(db, hidden)
        record = client.get(f"{BOOKS}/{shelf['public']}", headers=station).json()
        assert (record["copies"], record["copies_in"]) == (1, 1)

    def test_it_does_not_keep_a_title_in_the_copy_in_filter(self, client, db, admin, station, shelf):
        _library(db)
        hidden = _copy(db, admin, shelf["public"])
        _restrict(db, hidden)
        _lend(db, admin, shelf["public"])
        listed = {r["id"] for r in items(client.get(BOOKS, params={"copy_in": "true"}, headers=station))}
        assert listed == set()

    def test_a_record_on_it_is_404_by_id(self, client, db, station, shelf):
        _library(db)
        _restrict(db, shelf["public"])
        assert client.get(f"{BOOKS}/{shelf['public']}", headers=station).status_code == 404
        assert items(client.get(BOOKS, headers=station)) == []


class TestACopyPutAsideIsNotIn:
    """A copy held for a live pickup reads as out at the Lectern, in its count
    and in the copy in filter; one whose pickup closed or lapsed reads as in.
    One rule, `lending.unavailable_on`, with `out_now` its SQL form."""

    @staticmethod
    def _seen(client, station, book_id: int) -> tuple[int, bool]:
        count = client.get(f"{BOOKS}/{book_id}", headers=station).json()["copies_in"]
        listed = {r["id"] for r in items(client.get(BOOKS, params={"copy_in": "true"}, headers=station))}
        return count, book_id in listed

    @pytest.mark.parametrize("state", LIVE_PICKUP_STATES, ids=str)
    def test_a_live_pickup_counts_it_out_and_the_filter_drops_it(self, client, db, station, shelf, state):
        _library(db)
        a_pickup(db, shelf["public"], state)
        assert self._seen(client, station, shelf["public"]) == (0, False)

    @pytest.mark.parametrize("state", [PickupState.CANCELLED, PickupState.LAPSED], ids=str)
    def test_a_closed_pickup_leaves_the_copy_in(self, client, db, station, shelf, state):
        _library(db)
        a_pickup(db, shelf["public"], state)
        assert self._seen(client, station, shelf["public"]) == (1, True)

    def test_a_ready_pickup_past_its_date_reads_in_unstored(self, client, db, station, shelf):
        _library(db)
        a_pickup(db, shelf["public"], PickupState.READY, expires_at=a_minute_ago())
        assert self._seen(client, station, shelf["public"]) == (1, True)

    def test_the_holders_name_never_reaches_the_lectern(self, client, db, station, shelf):
        _library(db)
        a_pickup(db, shelf["public"], PickupState.READY)
        assert "Kim" not in client.get(f"{BOOKS}/{shelf['public']}", headers=station).text

    def test_a_search_counts_a_held_copy_out(self, client, db, station, shelf):
        _library(db)
        a_pickup(db, shelf["public"], PickupState.READY)
        found = items(client.get(BOOKS, params={"q": "Public"}, headers=station))
        assert [(row["id"], row["copies"], row["copies_in"]) for row in found] == [(shelf["public"], 1, 0)]

    def test_a_page_with_one_held_costs_what_one_title_costs(self, client, db, admin, station, shelf):
        _library(db)
        a_pickup(db, shelf["public"], PickupState.READY)
        # The station's first request after it joins stamps it as seen and
        # counts its time online (`auth._mark_seen`), which the later ones skip.
        # Spent here, so both measured listings are a stamped device's.
        client.get(BOOKS, headers=station)
        alone = _selects(client, station)
        lender = admin["user"]["id"]
        db.add_all([Book(title=title, added_by_user_id=lender, location="A2") for title in ("Two", "Three")])
        db.commit()
        assert (len(items(client.get(BOOKS, headers=station))), _selects(client, station)) == (3, alone)


def _selects(client, headers) -> int:
    """How many SELECTs one Lectern listing issues."""
    statements: list[str] = []

    def record(conn, cursor, statement, *rest) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        assert client.get(BOOKS, headers=headers).status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", record)
    return sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))


REQUESTS = f"{VISIT_PREFIX}/requests"
CARD = "C1"


@pytest.fixture
def mail(db, monkeypatch) -> list[tuple[Any, str, str]]:
    """A mail server set, and every send recorded rather than made."""
    settings_store.set_value(db, SettingKey.MAIL_SERVER, "smtp.example.org")
    settings_store.set_value(db, SettingKey.MAIL_DEFAULT_SENDER, "library@example.org")
    sent: list[tuple[Any, str, str]] = []
    monkeypatch.setattr(mailer, "send", lambda config, subject, body: sent.append((config, subject, body)))
    return sent


@pytest.fixture
def pages(monkeypatch) -> list[str]:
    """Every admin page recorded by subject rather than sent."""
    paged: list[str] = []
    monkeypatch.setattr(
        notifications, "page_admins_off_the_request", lambda subject, _t: paged.append(subject)
    )
    return paged


@pytest.fixture
def holder(db) -> int:
    """The patron carrying `CARD`, with an address for the mail."""
    patron = Patron(card_number=CARD, surname="Anna Kern", email="anna@example.org")
    db.add(patron)
    db.commit()
    return patron.id


@pytest.fixture
def lectern(client, db, admin) -> dict[str, str]:
    return _lectern(client, db, admin)


@pytest.fixture
def title(db, admin) -> int:
    """A public copy the library owns and lends."""
    book = Book(
        title="Dune", ownership=OwnershipStatus.OWNED, added_by_user_id=admin["user"]["id"], location="A"
    )
    db.add(book)
    db.commit()
    return book.id


def _type(client, headers, book_id: int, card: str = CARD):
    return client.post(REQUESTS, json={"book_id": book_id, "card_number": card}, headers=headers)


def _put_aside(db) -> list[tuple[int, int | None, str]]:
    db.expire_all()
    rows = db.execute(select(Pickup.book_id, Pickup.loaned_to_patron_id, Pickup.source).order_by(Pickup.id))
    return [tuple(row) for row in rows]


class TestATypedCardRequest:
    """`POST /api/visit/requests`, a card number typed at a Lectern (Q131)."""

    def test_a_holders_card_puts_a_copy_aside_for_them_by_the_lecterns_door(
        self, client, db, lectern, holder, title, mail
    ):
        res = _type(client, lectern, title)

        assert (res.status_code, res.content) == (202, b"")
        assert _put_aside(db) == [(title, holder, PickupSource.LECTERN)]

    def test_the_holder_is_mailed_what_was_filed(self, client, lectern, holder, title, mail):
        _type(client, lectern, title)

        assert [(config.recipients, subject) for config, subject, _body in mail] == [
            (("anna@example.org",), "A request made with your library card")
        ]
        assert "ready to collect" in mail[0][2]

    def test_the_mail_to_the_holder_is_logged_on_their_record(self, client, db, lectern, holder, title, mail):
        _type(client, lectern, title)

        db.expire_all()
        assert [(row.patron_id, row.kind) for row in db.query(PatronMessage)] == [(holder, "typed_request")]

    def test_a_mail_the_server_refused_is_not_logged_on_their_record(
        self, client, db, lectern, holder, title, mail, monkeypatch
    ):
        def refuse(*_args):
            raise mailer.MailRefused("the server said no")

        monkeypatch.setattr(mailer, "send", refuse)

        assert _type(client, lectern, title).status_code == 202

        db.expire_all()
        assert db.query(PatronMessage).count() == 0

    def test_a_number_nobody_carries_is_answered_as_a_holders_is(
        self, client, db, lectern, holder, title, mail
    ):
        known = _type(client, lectern, title)
        unknown = _type(client, lectern, title, "C2")

        assert (unknown.status_code, unknown.content, unknown.headers.get("content-length")) == (
            known.status_code,
            known.content,
            known.headers.get("content-length"),
        )
        assert len(_put_aside(db)) == 1

    def test_a_refusal_is_answered_alike_kept_and_mailed(self, client, db, lectern, holder, title, mail):
        _type(client, lectern, title)

        res = _type(client, lectern, title)

        db.expire_all()
        assert (res.status_code, res.content) == (202, b"")
        kept = [(row.title, row.reason) for row in db.query(RefusedRequest)]
        assert kept == [("Dune", "already_requested")]
        assert "could not be filed" in mail[-1][2]

    def test_a_blocked_holders_card_files_nothing_and_keeps_the_refusal(
        self, client, db, lectern, holder, title, mail
    ):
        """Q408: a stored block refuses a request at every door, the Lectern's included."""
        db.add(
            PatronBlock(
                patron_id=holder,
                kind=PatronBlockKind.MANUAL,
                reason="Damaged two books",
                placed_at=datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1),
            )
        )
        db.commit()

        res = _type(client, lectern, title)

        db.expire_all()
        assert res.status_code == 202
        kept = [(row.title, row.reason) for row in db.query(RefusedRequest)]
        assert (kept, _put_aside(db)) == ([("Dune", "patron_blocked")], [])

    def test_a_private_copy_files_nothing_and_mails_nobody(
        self, client, db, admin, member, lectern, holder, mail
    ):
        private = Book(title="Diary", added_by_user_id=member["user"]["id"], is_private=True)
        db.add(private)
        db.commit()

        assert _type(client, lectern, private.id).status_code == 202
        assert (_put_aside(db), mail) == ([], [])

    def test_a_stations_token_is_refused_as_on_every_route_not_marked_for_one(
        self, client, db, station, holder, title
    ):
        _library(db)
        assert _type(client, station, title).status_code == 401

    def test_a_members_session_is_a_404(self, client, db, member, holder, title):
        _library(db)
        assert _type(client, member["headers"], title).status_code == 404

    def test_a_minted_card_with_a_wrong_check_digit_is_a_422(self, client, lectern, title):
        issued = accession.card_code(7)
        mistyped = issued[:-1] + str((int(issued[-1]) + 1) % 10)

        assert _type(client, lectern, title, mistyped).status_code == 422

    def test_no_log_record_carries_a_typed_number_or_the_title(self, client, lectern, holder, title, mail):
        with rendered_records() as records:
            _type(client, lectern, title)
            _type(client, lectern, title)  # refused: already requested
            _type(client, lectern, title, "C2")

        said = ("Dune", CARD, "C2")
        assert [record for record in records if any(word in str(record) for word in said)] == []


def _door(monkeypatch, unknown: int = 10, filings: int = 20) -> None:
    """The typed door at these counts over ten minutes, so a limiter's own `Retry-After` is not the door's."""
    monkeypatch.setattr(
        ratelimit, "lectern_unknown_card_limiter", SlidingWindowLimiter(RateLimit(unknown, 600))
    )
    monkeypatch.setattr(
        ratelimit, "lectern_typed_filing_limiter", SlidingWindowLimiter(RateLimit(filings, 600))
    )


class TestATypedCardRequestIsCounted:
    """Four counts, every one spent before the lookup (`ratelimit`)."""

    def test_the_lecterns_asks_past_its_count_are_a_429(self, client, lectern, title, monkeypatch):
        two = SlidingWindowLimiter(RateLimit(max_attempts=2, window_seconds=60))
        monkeypatch.setattr(routers.visit, "lectern_request_limiter", two)

        answers = [_type(client, lectern, title, f"C{n}").status_code for n in range(3)]

        assert answers == [202, 202, 429]

    def test_one_numbers_asks_past_its_count_are_a_429_at_any_lectern(
        self, client, db, admin, title, monkeypatch
    ):
        two = SlidingWindowLimiter(RateLimit(max_attempts=2, window_seconds=60))
        monkeypatch.setattr(routers.visit, "typed_card_limiter", two)
        first, second = _lectern(client, db, admin, "Hall"), _lectern(client, db, admin, "Stacks")

        answers = [_type(client, headers, title).status_code for headers in (first, second, second)]

        assert answers == [202, 202, 429]

    def test_unknown_numbers_past_their_count_close_the_lectern_to_any_number(
        self, client, lectern, holder, title, mail, pages, monkeypatch
    ):
        _door(monkeypatch, unknown=2)
        for n in (2, 3):
            assert _type(client, lectern, title, f"C{n}").status_code == 202

        assert _type(client, lectern, title).status_code == 429

    def test_the_unknown_number_that_closes_the_lectern_pages_once(
        self, client, lectern, title, pages, monkeypatch
    ):
        _door(monkeypatch, unknown=2)

        answers = [_type(client, lectern, title, f"C{n}").status_code for n in (2, 3, 4)]

        assert (answers, pages) == ([202, 202, 429], ["A Lectern refused unknown card numbers"])

    def test_a_number_a_patron_carries_is_given_back_to_the_unknown_count(
        self, client, db, lectern, holder, title, mail, pages, monkeypatch
    ):
        _door(monkeypatch, unknown=2)
        db.add(Patron(card_number="C9", surname="Ben Ode"))
        db.commit()

        answers = [_type(client, lectern, title, card).status_code for card in (CARD, "C9", "C2", "C3")]

        assert (answers, pages) == ([202, 202, 202, 202], ["A Lectern refused unknown card numbers"])

    def test_the_filing_that_fills_the_lecterns_cap_closes_it_and_pages_once(
        self, client, db, lectern, holder, title, mail, pages, monkeypatch
    ):
        _door(monkeypatch, filings=2)
        db.add(Patron(card_number="C9", surname="Ben Ode"))
        db.commit()

        answers = [_type(client, lectern, title, card).status_code for card in (CARD, "C9", "C2")]

        paged = ["A Lectern reached its typed card requests for the day"]
        assert (answers, pages) == ([202, 202, 429], paged)

    def test_the_closing_filing_logs_which_lectern_closed_and_by_which_count(
        self, client, db, lectern, holder, title, mail, pages, monkeypatch
    ):
        _door(monkeypatch, filings=2)
        db.add(Patron(card_number="C9", surname="Ben Ode"))
        db.commit()

        with rendered_records() as records:
            for card in (CARD, "C9"):
                _type(client, lectern, title, card)

        closed = [
            (record["lectern_id"], record["count"])
            for record in records
            if record.get("event") == "typed_request.door_closed"
        ]
        assert closed == [(db.query(Station).one().id, "filings")]

    def test_a_number_nobody_carries_is_given_back_to_the_filing_cap(
        self, client, lectern, holder, title, mail, pages, monkeypatch
    ):
        _door(monkeypatch, filings=2)

        answers = [_type(client, lectern, title, card).status_code for card in ("C2", "C3", CARD)]

        assert (answers, pages) == ([202, 202, 202], [])

    @pytest.mark.parametrize(
        ("count", "closing"),
        [("unknown", ("C2", "C3")), ("filings", (CARD, "C9"))],
        ids=["unknown", "filings"],
    )
    def test_the_closed_door_answers_one_retry_after_whatever_was_typed(
        self, client, db, lectern, holder, title, mail, pages, monkeypatch, count, closing
    ):
        _door(monkeypatch, **{count: 2})
        db.add(Patron(card_number="C9", surname="Ben Ode"))
        db.commit()
        for card in closing:
            _type(client, lectern, title, card)

        refused = [_type(client, lectern, title, card) for card in (CARD, "C4")]

        assert [(res.status_code, res.content, res.headers["retry-after"]) for res in refused] == [
            (429, refused[0].content, "3600")
        ] * 2

    def test_the_closed_door_spends_nothing_of_the_lecterns_asks(
        self, client, lectern, title, pages, monkeypatch
    ):
        _door(monkeypatch, unknown=1)
        asks = SlidingWindowLimiter(RateLimit(max_attempts=3, window_seconds=60))
        monkeypatch.setattr(routers.visit, "lectern_request_limiter", asks)
        _type(client, lectern, title, "C2")
        closed = [_type(client, lectern, title, "C3").status_code for _ in range(3)]
        ratelimit.lectern_unknown_card_limiter.reset()

        assert (closed, _type(client, lectern, title, "C3").status_code) == ([429] * 3, 202)


def _searches(db) -> dict[tuple[str, str], int]:
    """Each search and record view tally month row's value, by its measure and its detail.

    Only the two demand measures: the fixture that joins the device counts a
    device join, and its requests count time online, neither of which is a
    reader's demand.
    """
    db.expire_all()
    demand = [tallies.Measure.SEARCH.value, tallies.Measure.RECORD_VIEW.value]
    rows = db.query(TallyMonth).filter(TallyMonth.measure.in_(demand))
    return {(row.measure, row.detail): row.value for row in rows}


class TestALecternsSearchIsCounted:
    """DSC1: a reader's demand at a Lectern counts; staff looking a title up does not."""

    def test_a_typed_search_at_a_lectern_counts_one_lectern_search(self, client, db, lectern, shelf):
        client.get(BOOKS, params={"q": "Public"}, headers=lectern)
        assert _searches(db) == {("search", "lectern"): 1}

    def test_a_record_opened_at_a_lectern_counts_one_lectern_view(self, client, db, lectern, shelf):
        client.get(f"{BOOKS}/{shelf['public']}", headers=lectern)
        assert _searches(db) == {("record_view", "lectern"): 1}

    @pytest.mark.parametrize("who", ["station", "member"])
    def test_a_station_or_a_members_search_and_view_count_nothing(
        self, client, db, station, member, shelf, who
    ):
        _library(db)
        headers = station if who == "station" else member["headers"]
        client.get(BOOKS, params={"q": "Public"}, headers=headers)
        client.get(f"{BOOKS}/{shelf['public']}", headers=headers)
        assert _searches(db) == {}

    def test_a_lectern_search_whose_count_fails_still_answers(self, client, db, lectern, shelf, monkeypatch):
        def locked(*_args, **_kwargs) -> None:
            raise OperationalError("INSERT", {}, Exception("database is locked"))

        monkeypatch.setattr(tallies, "count", locked)
        answer = client.get(BOOKS, params={"q": "Public"}, headers=lectern)

        assert answer.status_code == 200
        assert answer.json()["total"] == 1
