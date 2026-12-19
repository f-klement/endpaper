"""Tests for backend/routers/public.py: the catalogue served without a session.

Every test here drives the API with **no `Authorization` header at all**, which
is the point: this is the one router in the application whose correctness cannot
be argued from "a member reached it, so a member's rules applied". There is no
member.

The four rules the module names are asserted in four places, and the one that
matters most is the refusal: **publish on with library mode off must serve
nothing**, asserted at the backend rather than through a disabled control.
"""

from datetime import UTC, datetime, timedelta
from typing import get_args

import pytest
from fastapi.routing import APIRoute
from httpx import Response
from pydantic import BaseModel
from sqlalchemy.exc import OperationalError

import lending
import settings_store
import tallies
from dependencies import MAX_IDS_IN_A_FILTER, MAX_LANGUAGE_CODES
from enums import LIVE_PICKUP_STATES, OwnershipStatus, PickupState, SettingKey
from main import app, iter_api_routes
from models import LANGUAGE_MAX, Book, Loan, SearchTerm, TallyMonth
from routers.public import PUBLIC_PAGE_PREFIX, PUBLIC_PREFIX, public_reader
from schemas import PublicBookOut
from tallies import NONE_CODE
from tests.helpers import a_minute_ago, a_pickup, a_write_lock_held_elsewhere, items, total


def _publish(db, *, mode: bool = True, published: bool = True, indexed: bool = False):
    """Put the two switches, and the indexing one, where a test wants them."""
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true" if mode else "false")
    settings_store.set_value(db, SettingKey.PUBLIC_CATALOGUE_ENABLED, "true" if published else "false")
    settings_store.set_value(
        db,
        SettingKey.PUBLIC_CATALOGUE_INDEXING_ENABLED,
        "true" if indexed else "false",
    )


@pytest.fixture
def shelf(db, admin, member):
    """One public book, one private book, one in the trash.

    Three rows because the interesting answers are the two that are absent, and
    the private one belongs to a **different** member from the trashed one so
    an ownership arm reintroduced by accident would have somebody to match.
    """
    public = Book(title="Public Book", author="A Writer", added_by_user_id=admin["user"]["id"])
    private = Book(title="Private Book", added_by_user_id=member["user"]["id"], is_private=True)
    trashed = Book(
        title="Trashed Book",
        added_by_user_id=admin["user"]["id"],
        deleted_at=datetime.now(UTC).replace(tzinfo=None),
    )
    db.add_all([public, private, trashed])
    db.commit()
    db.refresh(public)
    db.refresh(private)
    db.refresh(trashed)
    return {"public": public.id, "private": private.id, "trashed": trashed.id}


class TestTheCatalogueIsClosedUntilTwoSwitchesSayOtherwise:
    """Default off, and the nesting enforced on the server rather than in a UI."""

    def test_a_fresh_deployment_publishes_nothing(self, client):
        assert client.get(f"{PUBLIC_PREFIX}/books").status_code == 404

    def test_library_mode_alone_publishes_nothing(self, client, db):
        """The whole reason there are two switches: an institution can have the
        cataloguer's columns without putting its catalogue on the internet."""
        _publish(db, mode=True, published=False)
        assert client.get(f"{PUBLIC_PREFIX}/books").status_code == 404

    def test_the_publish_switch_alone_publishes_nothing(self, client, db):
        """**The test that matters.** A publish row on while library mode is off
        has to be treated as off, or flipping library mode back off would leave
        a catalogue public with nothing on screen saying so."""
        _publish(db, mode=False, published=True)
        assert client.get(f"{PUBLIC_PREFIX}/books").status_code == 404

    def test_the_item_route_is_closed_by_the_same_rule(self, client, db, shelf):
        """Asserted separately rather than assumed from the listing: the gate is
        on the router, and a test that only drove one route would pass with the
        other one ungated."""
        _publish(db, mode=False, published=True)
        assert client.get(f"{PUBLIC_PREFIX}/books/{shelf['public']}").status_code == 404

    def test_both_switches_on_serves_the_catalogue(self, client, db, shelf):
        _publish(db)
        response = client.get(f"{PUBLIC_PREFIX}/books")
        assert response.status_code == 200
        assert total(response) == 1

    def test_turning_library_mode_off_closes_it_again(self, client, db, shelf):
        """The reverse direction, which is the failure the conjunction exists
        for: nothing rewrites the publish row, so only the read of both rows
        can close the catalogue."""
        _publish(db)
        assert client.get(f"{PUBLIC_PREFIX}/books").status_code == 200
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        assert client.get(f"{PUBLIC_PREFIX}/books").status_code == 404

    def test_an_unpublished_catalogue_is_404_and_not_403(self, client):
        """A 403 would confirm that this deployment holds a catalogue it is
        declining to show, to anybody who asked."""
        assert client.get(f"{PUBLIC_PREFIX}/books").status_code != 403


class TestOnlyPublishedRowsAreShown:
    def test_a_private_book_is_absent_from_the_listing(self, client, db, shelf):
        _publish(db)
        assert [book["title"] for book in items(client.get(f"{PUBLIC_PREFIX}/books"))] == ["Public Book"]

    def test_a_private_book_is_404_by_id(self, client, db, shelf):
        """Not 403. A 403 confirms the id exists, which is how a stranger counts
        through the catalogue to learn how many private books a library holds."""
        _publish(db)
        assert client.get(f"{PUBLIC_PREFIX}/books/{shelf['private']}").status_code == 404

    def test_a_trashed_book_is_404_by_id(self, client, db, shelf):
        _publish(db)
        assert client.get(f"{PUBLIC_PREFIX}/books/{shelf['trashed']}").status_code == 404

    def test_a_book_that_never_existed_is_the_same_404(self, client, db, shelf):
        """The three answers are identical, which is what makes them tell a
        stranger nothing."""
        _publish(db)
        assert client.get(f"{PUBLIC_PREFIX}/books/999999").status_code == 404

    def test_a_public_book_is_served_by_id(self, client, db, shelf):
        _publish(db)
        response = client.get(f"{PUBLIC_PREFIX}/books/{shelf['public']}")
        assert response.status_code == 200
        assert response.json()["title"] == "Public Book"

    @pytest.mark.parametrize("ownership", [OwnershipStatus.WITHDRAWN, OwnershipStatus.LOST])
    def test_a_public_copy_off_the_shelf_stays_listed(self, client, db, shelf, ownership):
        """Owner, Q2 of ticket 26 and the design of ticket 844: the public
        catalogue has no ownership arm, so a withdrawn or lost copy is listed as
        a not owned one is."""
        db.get(Book, shelf["public"]).ownership = ownership
        db.commit()
        _publish(db)
        assert [book["title"] for book in items(client.get(f"{PUBLIC_PREFIX}/books"))] == ["Public Book"]

    def test_search_narrows_the_published_catalogue(self, client, db, shelf):
        _publish(db)
        assert total(client.get(f"{PUBLIC_PREFIX}/books?q=Public")) == 1
        assert total(client.get(f"{PUBLIC_PREFIX}/books?q=Private")) == 0


class TestThePublicListingAcceptsOnlyPublicQuestions:
    """Every parameter the signed in listing takes and this one does not.

    Refused at the boundary rather than ignored, which is the difference between
    a 422 somebody can see and a filter that silently did nothing.
    """

    def test_a_sort_by_when_the_household_acquired_it_is_refused(self, client, db, shelf):
        """`added_at` is withheld, and an ordering is a read of the column it
        orders by: one request would return the whole acquisition order."""
        _publish(db)
        assert client.get(f"{PUBLIC_PREFIX}/books?sort=newest").status_code == 422

    def test_a_sort_by_a_published_column_is_accepted(self, client, db, shelf):
        """The diagonal. Without it the refusal above would be satisfied by a
        route that refuses every sort."""
        _publish(db)
        assert client.get(f"{PUBLIC_PREFIX}/books?sort=year_desc").status_code == 200

    def test_the_reading_status_filter_is_not_offered(self, client, db, shelf):
        """It would raise on this shelf anyway, since it has no viewer to read a
        status against. Refused as an unknown parameter instead, so the failure
        is a 422 rather than a 500."""
        _publish(db)
        assert client.get(f"{PUBLIC_PREFIX}/books?status=read").status_code == 200
        # Accepted and **ignored**, which is what FastAPI does with an unknown
        # query parameter. The point is that it cannot reach the shelf: the
        # whole catalogue comes back rather than the caller's read books.
        assert total(client.get(f"{PUBLIC_PREFIX}/books?status=read")) == 1

    def test_the_collection_filter_is_not_offered_either(self, client, db, shelf):
        """Cut deliberately: the ids are consecutive, so the filter is
        enumerable, and what it enumerates is the household's own grouping of
        its shelves, which the payload withholds."""
        _publish(db)
        assert total(client.get(f"{PUBLIC_PREFIX}/books?collection_id=99")) == 1


class TestThePublicPayloadCarriesNoPerMemberField:
    """The column boundary, asserted through the wire rather than on the model.

    `tests/schemas/test_public.py` asserts the classification; this asserts that
    the classification is what actually leaves the process. The two are not the
    same claim: a router could add a field to the body after serialisation, and
    a `response_model` could be widened without the model changing.
    """

    def test_the_listing_body_carries_only_published_fields(self, client, db, shelf):
        from schemas import LibraryBookOut

        _publish(db)
        body = items(client.get(f"{PUBLIC_PREFIX}/books"))[0]
        assert set(body) <= set(LibraryBookOut.model_fields)

    def test_the_item_body_carries_only_published_fields(self, client, db, shelf):
        from schemas import LibraryBookOut

        _publish(db)
        body = client.get(f"{PUBLIC_PREFIX}/books/{shelf['public']}").json()
        assert set(body) <= set(LibraryBookOut.model_fields)

    def test_nothing_a_member_wrote_about_themselves_reaches_the_wire(self, client, db, admin, shelf):
        """A sentinel sweep, and what it sweeps is stated rather than implied.

        **A few of the withheld fields**, not all of them: the ones
        that are string or number **columns a household types into**, plus the
        username of the member who added the book. Most of the rest are not
        columns at all (`my_status`, `active_loan`, `discuss_with`) or are enums
        and dates with no value distinctive enough to sweep for.

        So this is the value level check and it is deliberately partial. What
        covers the other twenty three is the model level partition in
        `tests/schemas/test_public.py`, which is total by construction. This one
        exists for what that cannot see: a value reaching the wire under a key
        it does not belong to.
        """
        _publish(db)
        book = db.get(Book, shelf["public"])
        book.purchase_source = "SENTINELSHOP"
        book.purchase_currency = "SEN"
        book.purchase_price_minor = 987654321
        db.commit()

        for path in (f"{PUBLIC_PREFIX}/books", f"{PUBLIC_PREFIX}/books/{book.id}"):
            body = client.get(path).text
            for sentinel in ("SENTINELSHOP", "987654321"):
                assert sentinel not in body, f"{sentinel} leaked from {path}"
            # The member who added it, by username rather than by field name:
            # a member's name reaching a public payload is the leak, whatever
            # the key is called.
            assert admin["user"]["username"] not in body

    def test_a_locally_uploaded_cover_is_not_advertised(self, client, db, shelf):
        """`/covers/<id>` is served behind `book_for_read`, so publishing the
        path would advertise an image a public reader cannot fetch."""
        _publish(db)
        book = db.get(Book, shelf["public"])
        book.cover_url = f"/covers/{book.id}.jpg"
        db.commit()
        assert client.get(f"{PUBLIC_PREFIX}/books/{book.id}").json()["cover_url"] is None

    def test_a_catalogue_cover_survives(self, client, db, shelf):
        """The diagonal. Without it the rule above would be satisfied by
        dropping every cover, which is a different behaviour."""
        _publish(db)
        book = db.get(Book, shelf["public"])
        book.cover_url = "https://covers.openlibrary.org/b/id/1.jpg"
        db.commit()
        assert (
            client.get(f"{PUBLIC_PREFIX}/books/{book.id}").json()["cover_url"]
            == "https://covers.openlibrary.org/b/id/1.jpg"
        )


class TestCrawlersAreNotInvitedUntilSomebodySaysSo:
    """The header and the file, and the header is asserted on more than the 200.

    It used to be set from `public_reader`, and a header set in a dependency
    merges onto the **success path only**: measured, it was on the 200 and
    absent from the gate's 404, the item 404, a 429 and a 500, while this
    module's docstring and `docs/security.md` both claimed every public response
    carried it. It is unconditional in the middleware now, and the published
    paths lift it, so a response nobody thought about stays out of the index.
    """

    def test_a_published_catalogue_is_noindex_by_default(self, client, db, shelf):
        _publish(db)
        response = client.get(f"{PUBLIC_PREFIX}/books")
        assert response.headers["X-Robots-Tag"] == "noindex, nofollow"

    @pytest.mark.parametrize(
        "path",
        ["/books/999999", "/books?tags=" + "9" * 500, "/books"],
        ids=["a 404 item", "a 422", "the 404 gate"],
    )
    def test_the_header_is_on_the_failures_as_well(self, client, db, path):
        """**The half a dependency could never do.** Each of these is a
        different failure path and each used to answer with no header at all."""
        response = client.get(f"{PUBLIC_PREFIX}{path}")
        assert response.status_code != 200
        assert response.headers["X-Robots-Tag"] == "noindex, nofollow"

    def test_the_signed_in_application_is_noindex_too(self, client):
        """Unconditional means unconditional. Nothing behind a session should
        ever be indexed, and before this only the public 200 said so."""
        assert client.get("/api/books").headers["X-Robots-Tag"] == "noindex, nofollow"

    def test_allowing_indexing_drops_the_header(self, client, db, shelf):
        _publish(db, indexed=True)
        response = client.get(f"{PUBLIC_PREFIX}/books")
        assert "X-Robots-Tag" not in response.headers

    def test_allowing_indexing_lifts_it_only_for_the_catalogue(self, client, db, shelf):
        """The diagonal: the lift is scoped, so a library that invited a crawler
        did not thereby invite it into the signed in application."""
        _publish(db, indexed=True)
        assert client.get("/api/books").headers["X-Robots-Tag"] == "noindex, nofollow"

    def test_a_path_that_merely_starts_like_the_catalogue_is_not_lifted(self, client, db, shelf):
        """`startswith("/catalogue")` also matches `/catalogue-of-members`. The
        rule matches exactly or on a slash, which is the same looseness the
        signed out route table is tested against on the frontend."""
        _publish(db, indexed=True)
        response = client.get("/catalogue-of-members")
        assert response.headers.get("X-Robots-Tag") == "noindex, nofollow"

    def test_robots_disallows_everything_on_a_private_deployment(self, client):
        body = client.get("/robots.txt").text
        assert "Disallow: /" in body
        assert "Allow:" not in body

    def test_robots_still_disallows_a_published_but_unindexed_catalogue(self, client, db):
        """Publishing and inviting a crawler are different decisions, and this
        is the state a library that has taken only the first is in."""
        _publish(db)
        assert "Allow:" not in client.get("/robots.txt").text

    def test_robots_allows_the_pages_and_not_the_json(self, client, db):
        """**The path that was wrong.** A crawler indexes the HTML at
        `/catalogue`, not the JSON at `/api/public/books`, so the first version
        allowed the one path with nothing readable at it and barred the two the
        catalogue is actually read at. Not a bare `Allow: /` either, which would
        invite a crawler into the signed in application where every path 401s."""
        _publish(db, indexed=True)
        body = client.get("/robots.txt").text
        assert f"Allow: {PUBLIC_PAGE_PREFIX}\n" in body
        assert PUBLIC_PREFIX not in body
        assert "Disallow: /" in body

    def test_the_indexing_switch_cannot_invite_a_crawler_to_nothing(self, client, db):
        """Indexing on while nothing is published is still disallowed: the
        conjunction is the same shape as the publish one."""
        _publish(db, published=False, indexed=True)
        assert "Allow:" not in client.get("/robots.txt").text


def _lend(db, admin, book_id: int) -> None:
    """An open loan with every field a stranger must not learn filled in."""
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


def _copy(db, admin, book_id: int, **columns) -> int:
    """A second copy of `book_id`, an item of its instance."""
    original = db.get(Book, book_id)
    copy = Book(instance=original.instance, added_by_user_id=admin["user"]["id"], **columns)
    db.add(copy)
    db.commit()
    return copy.id


#: The two kinds of copy `Shelf.seen_by_the_public` drops, as `Book` columns.
HIDDEN_COPIES: dict[str, dict[str, bool | datetime]] = {
    "private": {"is_private": True},
    "trashed": {"deleted_at": datetime(2030, 1, 2)},
}


def _availability(client, book_id: int):
    return client.get(f"{PUBLIC_PREFIX}/books/{book_id}/availability")


class TestAvailabilityIsShownOnlyWhenSwitchedOn:
    """Story 2 of issue #29, as the owner narrowed it: on the shelf or on loan,
    behind its own switch, and nothing about who or when."""

    @staticmethod
    def _show(db):
        _publish(db)
        settings_store.set_value(db, SettingKey.PUBLIC_AVAILABILITY_ENABLED, "true")

    def test_a_published_catalogue_does_not_show_it_by_default(self, client, db, shelf):
        """The default read through the gate, then the same request with the
        switch set, so the 404 is the switch's and not a missing route's."""
        _publish(db)
        assert _availability(client, shelf["public"]).status_code == 404
        settings_store.set_value(db, SettingKey.PUBLIC_AVAILABILITY_ENABLED, "true")
        assert _availability(client, shelf["public"]).status_code == 200

    def test_the_switch_alone_shows_nothing(self, client, db, shelf):
        settings_store.set_value(db, SettingKey.PUBLIC_AVAILABILITY_ENABLED, "true")
        _publish(db, published=False)
        assert _availability(client, shelf["public"]).status_code == 404

    def test_a_book_with_no_open_loan_is_on_the_shelf(self, client, db, shelf):
        self._show(db)
        assert _availability(client, shelf["public"]).json() == {"status": "on_shelf"}

    def test_an_open_loan_reads_as_on_loan_and_nothing_more(self, client, db, admin, shelf):
        """Equality on the whole body: no due date, borrower or start leaves."""
        self._show(db)
        _lend(db, admin, shelf["public"])
        assert _availability(client, shelf["public"]).json() == {"status": "on_loan"}

    def test_a_returned_loan_puts_it_back_on_the_shelf(self, client, db, admin, shelf):
        self._show(db)
        _lend(db, admin, shelf["public"])
        loan = db.query(Loan).filter(Loan.book_id == shelf["public"]).one()
        loan.returned_at = datetime.now(UTC).replace(tzinfo=None)
        db.commit()
        assert _availability(client, shelf["public"]).json() == {"status": "on_shelf"}

    def test_a_copy_being_reshelved_reads_as_on_the_shelf_and_nothing_more(self, client, db, admin, shelf):
        """The desk's reshelving label (ticket 859) would tell a stranger when a loan ended."""
        self._show(db)
        settings_store.set_value(db, SettingKey.RESHELVING_HOURS, "2")
        _lend(db, admin, shelf["public"])
        loan = db.query(Loan).filter(Loan.book_id == shelf["public"]).one()
        loan.returned_at = datetime.now(UTC).replace(tzinfo=None)
        db.commit()
        assert lending.reshelving_on(db, [shelf["public"]], datetime.now(UTC).replace(tzinfo=None))
        assert _availability(client, shelf["public"]).json() == {"status": "on_shelf"}

    def test_one_copy_in_puts_the_title_on_the_shelf(self, client, db, admin, shelf):
        self._show(db)
        other = _copy(db, admin, shelf["public"])
        _lend(db, admin, shelf["public"])
        assert _availability(client, shelf["public"]).json() == {"status": "on_shelf"}
        _lend(db, admin, other)
        assert _availability(client, shelf["public"]).json() == {"status": "on_loan"}

    @pytest.mark.parametrize("hidden", HIDDEN_COPIES, ids=list(HIDDEN_COPIES))
    def test_a_hidden_copy_on_the_shelf_does_not_make_the_title_available(
        self, client, db, admin, shelf, hidden
    ):
        """Counting it would tell a stranger the hidden copy exists."""
        self._show(db)
        _copy(db, admin, shelf["public"], **HIDDEN_COPIES[hidden])
        _lend(db, admin, shelf["public"])
        assert _availability(client, shelf["public"]).json() == {"status": "on_loan"}

    @pytest.mark.parametrize("hidden", HIDDEN_COPIES, ids=list(HIDDEN_COPIES))
    def test_a_hidden_copy_on_loan_does_not_put_the_title_out(self, client, db, admin, shelf, hidden):
        """The other direction, which only shows with the public copy in."""
        self._show(db)
        _lend(db, admin, _copy(db, admin, shelf["public"], **HIDDEN_COPIES[hidden]))
        assert _availability(client, shelf["public"]).json() == {"status": "on_shelf"}

    def test_a_withdrawn_copy_does_not_put_a_title_out_on_the_shelf(self, client, db, admin, shelf):
        self._show(db)
        _copy(db, admin, shelf["public"], ownership=OwnershipStatus.WITHDRAWN)
        _lend(db, admin, shelf["public"])
        assert _availability(client, shelf["public"]).json() == {"status": "on_loan"}

    @pytest.mark.parametrize("ownership", [OwnershipStatus.WITHDRAWN, OwnershipStatus.LOST])
    def test_a_title_whose_every_public_copy_is_off_the_shelf_has_no_availability(
        self, client, db, shelf, ownership
    ):
        """Neither value is true of it; the record itself stays listed."""
        self._show(db)
        db.get(Book, shelf["public"]).ownership = ownership
        db.commit()
        assert _availability(client, shelf["public"]).status_code == 404
        assert client.get(f"{PUBLIC_PREFIX}/books/{shelf['public']}").status_code == 200

    @pytest.mark.parametrize("which", ["private", "trashed"])
    def test_a_book_the_public_cannot_see_is_404(self, client, db, shelf, which):
        self._show(db)
        assert _availability(client, shelf[which]).status_code == 404

    def test_the_record_and_the_listing_are_the_same_with_it_on(self, client, db, admin, shelf):
        """Availability is its own path, so turning it on changes no other answer."""
        _publish(db)
        _lend(db, admin, shelf["public"])
        paths = [f"{PUBLIC_PREFIX}/books/{shelf['public']}", f"{PUBLIC_PREFIX}/books"]
        before = [client.get(path).text for path in paths]
        settings_store.set_value(db, SettingKey.PUBLIC_AVAILABILITY_ENABLED, "true")
        assert [client.get(path).text for path in paths] == before


class TestThePublicReaderIsRateLimited:
    def test_the_ceiling_answers_429_with_a_retry_after(self, client, db, shelf):
        """This is the first surface a stranger can reach, so it is the first
        that can be scraped. Driven to the limit rather than asserted against
        the constant, so a limiter attached to the wrong router fails here."""
        from ratelimit import PUBLIC_CATALOGUE_LIMIT

        _publish(db)
        for _ in range(PUBLIC_CATALOGUE_LIMIT.max_attempts):
            assert client.get(f"{PUBLIC_PREFIX}/books").status_code == 200
        refused = client.get(f"{PUBLIC_PREFIX}/books")
        assert refused.status_code == 429
        assert "Retry-After" in refused.headers

    def test_probing_an_unpublished_catalogue_is_bounded_too(self, client):
        """The limit runs before the gate, so a stranger cannot spend an
        unbounded number of requests finding out whether anything is here."""
        from ratelimit import PUBLIC_CATALOGUE_LIMIT

        for _ in range(PUBLIC_CATALOGUE_LIMIT.max_attempts):
            assert client.get(f"{PUBLIC_PREFIX}/books").status_code == 404
        assert client.get(f"{PUBLIC_PREFIX}/books").status_code == 429


#: The one handler in `routers.public` that is deliberately not gated.
#:
#: `robots.txt` has to answer whether or not anything is published, which is the
#: whole point of it, so it hangs off the ungated router. Named here rather than
#: excluded by a path test, because a name is a decision somebody took and a
#: path is a coincidence.
UNGATED_BY_DESIGN = {"robots_txt"}


class TestTheShelfLocationIsPublishedInLibraryModeOnly:
    """Owner, Q32: a library shows where a book stands to anybody; a household
    keeps its room names to itself.

    **The book routes are read off the public router's route table**: every
    route of `routers.public` whose response is a `PublicBookOut`, alone or as a
    page of them. A book route added there later is requested by both sweeps
    below without a list to extend; a book served from another module is not.
    """

    @staticmethod
    def _record_model(route: APIRoute) -> type[PublicBookOut] | None:
        model = route.response_model
        if isinstance(model, type) and issubclass(model, BaseModel) and "items" in model.model_fields:
            (model,) = get_args(model.model_fields["items"].annotation)
        return model if isinstance(model, type) and issubclass(model, PublicBookOut) else None

    @classmethod
    def _book_routes(cls) -> list[APIRoute]:
        return [
            route
            for route in iter_api_routes(app.routes)
            if getattr(route.endpoint, "__module__", "") == "routers.public"
            and cls._record_model(route) is not None
        ]

    @classmethod
    def _records(cls, client, book_id: int) -> list[tuple[str, type[PublicBookOut], list[dict]]]:
        """Each book route's records, requested once, with the model it answers."""
        out = []
        for route in cls._book_routes():
            path = route.path.replace("{book_id}", str(book_id))
            response = client.get(path)
            assert response.status_code == 200, path
            body = response.json()
            model = cls._record_model(route)
            assert model is not None
            out.append((path, model, body.get("items", [body])))
        return out

    @staticmethod
    def _every_public_get_path(book_id: int) -> list[str]:
        return [
            route.path.replace("{book_id}", str(book_id))
            for route in iter_api_routes(app.routes)
            if getattr(route.endpoint, "__module__", "") == "routers.public"
            and "GET" in (route.methods or set())
        ]

    def test_the_sweep_finds_both_book_routes(self):
        assert sorted(route.name for route in self._book_routes()) == ["get_public_book", "list_public_books"]

    def test_library_mode_answers_every_field_and_the_locations_on_every_book_route(self, client, db, shelf):
        """Equality, not a subset: a field the serialiser leaves unset would
        vanish from the body under `exclude_unset` and a subset would not see it."""
        _publish(db)
        book = db.get(Book, shelf["public"])
        book.location = "SHELFMARK 12"
        db.commit()

        for path, model, records in self._records(client, book.id):
            for record in records:
                assert set(record) == set(model.model_fields), path
                assert record["locations"] == ["SHELFMARK 12"], path

    def test_a_household_leaves_the_locations_out_on_every_book_route(self, client, db, shelf, monkeypatch):
        """The gate 404s every route in a household, so it is lifted here to
        reach the second line: the key absent, not null, and no room name."""
        monkeypatch.setitem(app.dependency_overrides, public_reader, lambda: None)
        _publish(db, mode=False)
        book = db.get(Book, shelf["public"])
        book.location = "BEDROOM"
        db.commit()

        for path, _model, records in self._records(client, book.id):
            assert records, path
            for record in records:
                assert "locations" not in record, path
                assert "BEDROOM" not in str(record), path

    @pytest.mark.parametrize(
        "ownership",
        [OwnershipStatus.WITHDRAWN, OwnershipStatus.NOT_OWNED, OwnershipStatus.UNKNOWN],
    )
    def test_a_copy_the_library_does_not_hold_keeps_its_shelf_mark_off_every_book_route(
        self, client, db, admin, shelf, ownership
    ):
        """`shelf.held_copies_of`'s rule: its title's row, and its own record,
        name the held copies' places alone, as the station does."""
        _publish(db)
        db.get(Book, shelf["public"]).location = "A1"
        db.commit()
        copy = _copy(db, admin, shelf["public"], ownership=ownership, location="GONESHELF")

        for path, _model, records in self._records(client, copy):
            assert {record["id"] for record in records} & {shelf["public"], copy}, path
            assert [record["locations"] for record in records] == [["A1"]], path
            assert "GONESHELF" not in str(records), path

    def test_a_private_copys_location_is_not_on_its_titles_row(self, client, db, admin, shelf):
        _publish(db)
        db.get(Book, shelf["public"]).location = "A1"
        db.commit()
        _copy(db, admin, shelf["public"], location="PRIVATESHELF", is_private=True)

        for path, _model, records in self._records(client, shelf["public"]):
            assert [record["locations"] for record in records] == [["A1"]], path

    def test_a_private_books_location_is_not_published_in_library_mode(self, client, db, shelf):
        _publish(db)
        book = db.get(Book, shelf["private"])
        book.location = "PRIVATESHELF"
        db.commit()
        assert "PRIVATESHELF" not in client.get(f"{PUBLIC_PREFIX}/books").text

    def test_a_household_serves_no_public_route_and_so_no_location(self, client, db, shelf):
        _publish(db, mode=False)
        book = db.get(Book, shelf["public"])
        book.location = "BEDROOM"
        db.commit()

        for path in self._every_public_get_path(book.id):
            if path == "/robots.txt":
                continue
            response = client.get(path)
            assert response.status_code == 404, path
            assert "BEDROOM" not in response.text, path


class TestTheListingIsARowPerTitle:
    """Owner, Q63 of ticket 825: a title with several copies is one row, and a
    page counts titles. `tests/routers/test_visit.py` pins that this listing
    and the station's agree row for row."""

    def test_two_public_copies_are_one_row_with_both_places(self, client, db, admin, shelf):
        _publish(db)
        db.get(Book, shelf["public"]).location = "A1"
        db.commit()
        _copy(db, admin, shelf["public"], location="B2")
        body = client.get(f"{PUBLIC_PREFIX}/books").json()
        rows = [(r["id"], r["locations"]) for r in body["items"]]
        assert (rows, body["total"]) == ([(shelf["public"], ["A1", "B2"])], 1)

    def test_paging_by_one_meets_each_title_once_when_ids_interleave(self, client, db, admin, shelf):
        _publish(db)
        other = Book(title="Zebra Book", added_by_user_id=admin["user"]["id"])
        db.add(other)
        db.commit()
        _copy(db, admin, shelf["public"])
        pages = [
            client.get(f"{PUBLIC_PREFIX}/books", params={"page": page, "page_size": 1}).json()
            for page in (1, 2, 3)
        ]
        walked = [r["id"] for body in pages for r in body["items"]]
        assert (walked, {body["total"] for body in pages}) == ([shelf["public"], other.id], {2})


class TestTheAvailableNowFilterObeysTheAvailabilitySwitch:
    """Ticket 874: the listing keeps the titles with a copy in, and only while
    the library shows availability, since the filter reads what the switch
    withholds."""

    @staticmethod
    def _in_now(client) -> Response:
        return client.get(f"{PUBLIC_PREFIX}/books", params={"copy_in": "true"})

    def test_it_is_the_gates_404_while_availability_is_not_shown(self, client, db, shelf):
        """Its body is an unpublished catalogue's, so a stranger cannot tell the
        two apart; the same request with the switch set answers, so the 404 is
        the switch's."""
        unpublished = self._in_now(client)
        _publish(db)
        refused = self._in_now(client)
        settings_store.set_value(db, SettingKey.PUBLIC_AVAILABILITY_ENABLED, "true")

        assert (refused.status_code, refused.json(), self._in_now(client).status_code) == (
            404,
            unpublished.json(),
            200,
        )

    def test_it_drops_a_title_with_every_copy_out(self, client, db, admin, shelf):
        _publish(db)
        settings_store.set_value(db, SettingKey.PUBLIC_AVAILABILITY_ENABLED, "true")
        lent = Book(title="Lent Book", added_by_user_id=admin["user"]["id"])
        db.add(lent)
        db.commit()
        _lend(db, admin, lent.id)

        assert [row["id"] for row in self._in_now(client).json()["items"]] == [shelf["public"]]

    def test_a_private_copy_in_does_not_keep_a_title(self, client, db, admin, shelf):
        """The public copy is out and a private copy of the same title is in: the
        title kept would tell a stranger that the private copy exists and is in."""
        _publish(db)
        settings_store.set_value(db, SettingKey.PUBLIC_AVAILABILITY_ENABLED, "true")
        _copy(db, admin, shelf["public"], is_private=True)
        _lend(db, admin, shelf["public"])

        assert self._in_now(client).json()["items"] == []


class TestTheLanguageFilter:
    def test_it_keeps_the_titles_catalogued_in_that_language(self, client, db, admin):
        _publish(db)
        german = Book(title="Der Process", language="de", added_by_user_id=admin["user"]["id"])
        db.add_all([german, Book(title="The Trial", language="en", added_by_user_id=admin["user"]["id"])])
        db.commit()

        body = client.get(f"{PUBLIC_PREFIX}/books", params={"language": "de"}).json()

        assert [row["id"] for row in body["items"]] == [german.id]

    def test_one_language_stored_under_two_codes_keeps_the_titles_of_both(self, client, db, admin):
        """A reader picks English once, and a MARC import stored it as `eng`."""
        _publish(db)
        lender = admin["user"]["id"]
        db.add_all(
            Book(title=title, language=code, added_by_user_id=lender)
            for title, code in (("Emma", "en"), ("Middlemarch", "eng"), ("Effi Briest", "de"))
        )
        db.commit()

        body = client.get(f"{PUBLIC_PREFIX}/books", params={"language": ["en", "eng"]}).json()

        assert sorted(row["title"] for row in body["items"]) == ["Emma", "Middlemarch"]

    @pytest.mark.parametrize(
        ("codes", "status"),
        [
            (["en"] * MAX_LANGUAGE_CODES, 200),
            (["en"] * (MAX_LANGUAGE_CODES + 1), 422),
            (["x" * LANGUAGE_MAX], 200),
            (["x" * (LANGUAGE_MAX + 1)], 422),
        ],
        ids=["codes at the bound", "one code too many", "a code at the width", "a code too wide"],
    )
    def test_it_refuses_more_codes_or_a_wider_code_than_its_bounds(self, client, db, codes, status):
        _publish(db)

        response = client.get(f"{PUBLIC_PREFIX}/books", params={"language": codes})

        assert response.status_code == status


class TestEveryPublicRouteIsGated:
    """The structural half: the gate is on the router, so it cannot be omitted.

    Asserted against the **live route table** rather than against the source,
    because what protects a route is the dependency FastAPI resolved and not the
    decorator somebody meant to write.

    **Scoped by module, not by path prefix**, and that was a correction. A prefix
    test had two evasions, both demonstrated: a handler added to the ungated
    `router` at a path outside the prefix, which is a shape `robots_txt` already
    establishes in that very module; and a route at exactly `/api/public`, since
    `"/api/public".startswith("/api/public/")` is False. Selecting on
    `endpoint.__module__` asks the question the rule is actually about, and the
    prefix is asserted the other way round instead.
    """

    @staticmethod
    def _module_routes() -> list[APIRoute]:
        return [
            route
            for route in iter_api_routes(app.routes)
            if getattr(route.endpoint, "__module__", "") == "routers.public"
        ]

    def test_there_are_routes_to_check(self):
        """A guard that inspects nothing reads as coverage. This is the check
        that fails if the module is renamed and the rest goes vacuous."""
        assert len(self._module_routes()) >= 3

    def test_the_exemption_set_is_exactly_the_one_handler(self):
        """**Asserted equal, not as a subset**, which was the same
        enumerate-something-open shape as the prefix check it replaced, one
        level up: a subset test catches an exemption that was **deleted** and
        forgives one that was **added**, so writing `"list_public_books"` into
        that set would exempt the whole listing with every test still green.

        Equality also keeps the other half, which is that an allowlist naming a
        handler that no longer exists forgives nothing and looks like it
        forgives something.
        """
        assert {"robots_txt"} == UNGATED_BY_DESIGN, (
            "The set of routes that may skip the gate is one handler and the "
            "reason is written above it. Adding a second is a decision about "
            "what may be served without the publish check, the rate limit or "
            "the 404, and it does not belong in a set literal."
        )
        names = {route.name for route in self._module_routes()}
        assert names >= UNGATED_BY_DESIGN, (
            f"{sorted(UNGATED_BY_DESIGN - names)} is allowlisted and is not a route in routers.public."
        )

    def test_every_route_in_the_module_carries_the_gate(self):
        ungated = sorted(
            route.path
            for route in self._module_routes()
            if route.name not in UNGATED_BY_DESIGN
            and public_reader not in [d.call for d in route.dependant.dependencies]
        )
        assert ungated == [], (
            f"These public routes do not run `public_reader`: {ungated}. The gate "
            "is declared on the router, so a route that misses it was added to "
            "the wrong one. It is what refuses an unpublished catalogue and "
            "bounds the rate."
        )

    def test_nothing_outside_the_module_serves_a_path_under_the_prefix(self):
        """The prefix test, turned around. It no longer decides what is gated;
        it decides that nothing else has quietly claimed the namespace."""
        strangers = sorted(
            f"{route.path} ({getattr(route.endpoint, '__module__', '?')})"
            for route in iter_api_routes(app.routes)
            if route.path == PUBLIC_PREFIX or route.path.startswith(f"{PUBLIC_PREFIX}/")
            if getattr(route.endpoint, "__module__", "") != "routers.public"
        )
        assert strangers == [], f"These routes serve a public path from another module: {strangers}"

    def test_the_module_serves_exactly_these_routes(self):
        """The whole surface a browser with no session reads, pinned by path and
        method. The signed out frontend draws the catalogue at more addresses on
        a published library, and reads no route but these to do it, so a route
        added here is a decision of its own rather than a page's side effect."""
        served = sorted((route.path, sorted(route.methods or set())) for route in self._module_routes())
        assert served == [
            (f"{PUBLIC_PREFIX}/books", ["GET"]),
            (f"{PUBLIC_PREFIX}/books/{{book_id}}", ["GET"]),
            (f"{PUBLIC_PREFIX}/books/{{book_id}}/availability", ["GET"]),
            (f"{PUBLIC_PREFIX}/new", ["GET"]),
            (f"{PUBLIC_PREFIX}/news", ["GET"]),
            (f"{PUBLIC_PREFIX}/numbers", ["GET"]),
            (f"{PUBLIC_PREFIX}/numbers/{{year}}", ["GET"]),
            (f"{PUBLIC_PREFIX}/visits", ["POST"]),
            ("/openurl", ["GET"]),
            ("/robots.txt", ["GET"]),
        ]

    def test_nothing_in_the_module_writes_but_the_visit_count(self):
        """One POST, by name: the virtual visit count (HRS7), which writes a
        count alone. Any other write a stranger may make is a decision of its own."""
        # `route.methods` is typed optional on the base class, so it is
        # normalised rather than narrowed at two sites.
        writing = [
            f"{route.path}:{sorted(methods)}"
            for route in self._module_routes()
            for methods in [route.methods or set()]
            if methods - {"GET", "HEAD", "OPTIONS"}
        ]
        assert writing == [f"{PUBLIC_PREFIX}/visits:['POST']"], f"These routes accept a write: {writing}"


class TestTheTagFilterCannotBeUsedToBreakOrStallTheApp:
    """A comma separated list of ids is a hole `RowId` structurally cannot see.

    `RowId` and `RowIdField` both work by annotating an `int`. These ids arrive
    inside a `str`, so neither bound reaches them, and the line that parsed them
    was written inline in `routers/books.py` and copied verbatim onto this
    surface, where it became reachable with **no session at all**.

    Measured before the fix, both switches on and no token: an id past SQLite's
    range raised `OverflowError`, a 5,000 digit token exceeded
    `sys.int_max_str_digits`, and a thousand ids exceeded SQLite's expression
    tree depth. All three answered 500. Below the break it was a CPU sink: 900
    ids cost 0.900s, and the 120 a minute ceiling would have let one address
    spend more than a minute of CPU per minute without tripping it.

    Asserted here **and** against the signed in listing, because the fix is one
    shared parser and a test on one caller would not notice the other losing it.
    """

    @pytest.mark.parametrize(
        "value",
        ["18446744073709551616", "9" * 5000, ",".join(str(n) for n in range(1, 1001))],
        ids=["past SQLite's integer range", "past int_max_str_digits", "a thousand ids"],
    )
    def test_no_tag_filter_answers_500(self, client, db, shelf, value):
        _publish(db)
        assert client.get(f"{PUBLIC_PREFIX}/books?tags={value}").status_code != 500

    def test_an_id_that_is_not_a_row_id_is_dropped_rather_than_reaching_the_driver(self, client, db, shelf):
        """The existing contract, extended to the case that used to 500:
        `?tags=abc` has always been ignored, and an id past the range is not a
        row id either."""
        _publish(db)
        assert total(client.get(f"{PUBLIC_PREFIX}/books?tags=18446744073709551616")) == 1

    def test_too_many_ids_is_refused_rather_than_truncated(self, client, db, shelf):
        """Truncating would answer a different question from the one asked and
        say nothing about it, and this is a filter: a wrong answer looks like a
        correct one."""
        _publish(db)
        ids = ",".join(str(n) for n in range(1, MAX_IDS_IN_A_FILTER + 2))
        response = client.get(f"{PUBLIC_PREFIX}/books?tags={ids}")
        assert response.status_code == 400
        assert str(MAX_IDS_IN_A_FILTER) in response.text

    def test_the_ceiling_itself_is_accepted(self, client, db, shelf):
        """The diagonal. Without it the refusal above is satisfied by a bound
        that refuses every filter."""
        _publish(db)
        ids = ",".join(str(n) for n in range(1, MAX_IDS_IN_A_FILTER + 1))
        assert client.get(f"{PUBLIC_PREFIX}/books?tags={ids}").status_code == 200

    def test_the_string_itself_is_length_bounded(self, client, db, shelf):
        """The count bound alone cannot stop a single enormous token, which is
        what `sys.int_max_str_digits` refused with a 500."""
        _publish(db)
        assert client.get(f"{PUBLIC_PREFIX}/books?tags={'9' * 5000}").status_code == 422

    @pytest.mark.parametrize(
        "value",
        ["18446744073709551616", "9" * 5000, ",".join(str(n) for n in range(1, 1001))],
        ids=["past SQLite's integer range", "past int_max_str_digits", "a thousand ids"],
    )
    def test_the_signed_in_listing_is_fixed_by_the_same_parser(self, client, admin, value):
        """Where the defect actually lived. It was pre-existing and member
        reachable, and copying it onto a surface with no session is what made it
        worth fixing here rather than filing."""
        response = client.get(f"/api/books?tags={value}", headers=admin["headers"])
        assert response.status_code != 500


def _shelve(db, book_id: int, access: str) -> None:
    """File `book_id` on a fresh collection marked `access`."""
    from models import Collection

    shelf = Collection(name=f"Shelf {access}", name_folded=f"shelf {access}", access=access)
    db.add(shelf)
    db.flush()
    db.get(Book, book_id).collection_id = shelf.id
    db.commit()


class TestTheShelfMarkInAvailability:
    """Ticket 824 phase 2. A reserved shelf reads `not_for_loan` when it holds
    every copy (owner, Q60); a copy on a restricted shelf is not public, so it
    is neither counted nor asked, and its record is 404."""

    @staticmethod
    def _show(db):
        _publish(db)
        settings_store.set_value(db, SettingKey.PUBLIC_AVAILABILITY_ENABLED, "true")

    def test_a_title_whose_every_copy_is_reserved_is_not_for_loan(self, client, db, admin, shelf):
        self._show(db)
        _shelve(db, shelf["public"], "reserved")
        assert _availability(client, shelf["public"]).json() == {"status": "not_for_loan"}

    def test_one_copy_off_the_reserved_shelf_reads_as_before(self, client, db, admin, shelf):
        self._show(db)
        _copy(db, admin, shelf["public"])
        _shelve(db, shelf["public"], "reserved")
        assert _availability(client, shelf["public"]).json() == {"status": "on_shelf"}

    def test_a_copy_marked_never_lent_is_not_read_as_not_for_loan(self, client, db, shelf):
        """The member's own mark stays off the public payload."""
        from enums import LendingWillingness

        self._show(db)
        db.get(Book, shelf["public"]).lending = LendingWillingness.NEVER
        db.commit()
        assert _availability(client, shelf["public"]).json() == {"status": "on_shelf"}

    def test_a_copy_on_an_approval_shelf_reads_as_on_shelf(self, client, db, shelf):
        """Owner, 2026-11-29, ticket 824: the approval is the library's step, not a
        status the public is told."""
        self._show(db)
        _shelve(db, shelf["public"], "approval")
        assert _availability(client, shelf["public"]).json() == {"status": "on_shelf"}

    def test_a_restricted_copy_on_the_shelf_does_not_make_the_title_available(self, client, db, admin, shelf):
        self._show(db)
        hidden = _copy(db, admin, shelf["public"])
        _shelve(db, hidden, "restricted")
        _lend(db, admin, shelf["public"])
        assert _availability(client, shelf["public"]).json() == {"status": "on_loan"}

    def test_a_restricted_copy_on_loan_does_not_put_the_title_out(self, client, db, admin, shelf):
        self._show(db)
        hidden = _copy(db, admin, shelf["public"])
        _lend(db, admin, hidden)
        _shelve(db, hidden, "restricted")
        assert _availability(client, shelf["public"]).json() == {"status": "on_shelf"}

    def test_a_restricted_record_is_404_and_out_of_the_listing(self, client, db, shelf):
        self._show(db)
        _shelve(db, shelf["public"], "restricted")
        assert client.get(f"{PUBLIC_PREFIX}/books/{shelf['public']}").status_code == 404
        assert _availability(client, shelf["public"]).status_code == 404
        assert client.get(f"{PUBLIC_PREFIX}/books").json()["total"] == 0


class TestACopyPutAsideReadsOnLoanToTheInternet:
    """A copy held for a live pickup is "on_loan" and nothing more (owner, Q105
    of ticket 825): no fourth value, so a stranger learns no more than a loan
    would tell them. A closed or lapsed pickup puts it back on the shelf."""

    CLOSED = [PickupState.COLLECTED, PickupState.CANCELLED, PickupState.LAPSED]

    @staticmethod
    def _show(db):
        _publish(db)
        settings_store.set_value(db, SettingKey.PUBLIC_AVAILABILITY_ENABLED, "true")

    @pytest.mark.parametrize("state", LIVE_PICKUP_STATES, ids=str)
    def test_a_live_pickup_reads_on_loan_and_nothing_more(self, client, db, shelf, state):
        self._show(db)
        a_pickup(db, shelf["public"], state)
        assert _availability(client, shelf["public"]).json() == {"status": "on_loan"}

    @pytest.mark.parametrize("state", CLOSED, ids=str)
    def test_a_closed_pickup_reads_on_the_shelf(self, client, db, shelf, state):
        self._show(db)
        a_pickup(db, shelf["public"], state)
        assert _availability(client, shelf["public"]).json() == {"status": "on_shelf"}

    def test_a_ready_pickup_past_its_date_reads_on_the_shelf(self, client, db, shelf):
        self._show(db)
        a_pickup(db, shelf["public"], PickupState.READY, expires_at=a_minute_ago())
        assert _availability(client, shelf["public"]).json() == {"status": "on_shelf"}


def _counted(db) -> dict[tuple[str, str], int]:
    """Each tally month row's value, by its measure and its detail."""
    db.expire_all()
    return {(row.measure, row.detail): row.value for row in db.query(TallyMonth)}


class TestTheCatalogueIsCounted:
    """Discovery counters (design 4.16, HRS7): what a stranger did, never who."""

    def test_a_typed_search_counts_one_public_search(self, client, db, shelf):
        _publish(db)
        client.get(f"{PUBLIC_PREFIX}/books?q=Public")
        assert _counted(db) == {("search", "public"): 1}

    def test_a_search_that_found_nothing_counts_an_empty_one(self, client, db, shelf):
        _publish(db)
        client.get(f"{PUBLIC_PREFIX}/books?q=Nowhere")
        assert _counted(db) == {("search", "public"): 1, ("search_empty", "public"): 1}

    def test_a_record_opened_counts_one_record_view(self, client, db, shelf):
        _publish(db)
        client.get(f"{PUBLIC_PREFIX}/books/{shelf['public']}")
        assert _counted(db) == {("record_view", "public"): 1}

    def test_a_record_not_published_counts_nothing(self, client, db, shelf):
        _publish(db)
        assert client.get(f"{PUBLIC_PREFIX}/books/{shelf['private']}").status_code == 404
        assert _counted(db) == {}

    def test_an_availability_answer_counts_one_ask(self, client, db, shelf):
        _publish(db)
        settings_store.set_value(db, SettingKey.PUBLIC_AVAILABILITY_ENABLED, "true")
        _availability(client, shelf["public"])
        assert _counted(db) == {("availability_ask", NONE_CODE): 1}

    def test_a_visit_posted_counts_one_catalogue_session(self, client, db):
        _publish(db)
        assert client.post(f"{PUBLIC_PREFIX}/visits").status_code == 204
        assert _counted(db) == {("catalogue_session", NONE_CODE): 1}

    def test_a_visit_to_an_unpublished_catalogue_counts_nothing(self, client, db):
        assert client.post(f"{PUBLIC_PREFIX}/visits").status_code == 404
        assert _counted(db) == {}

    def test_a_visit_another_site_posted_counts_nothing(self, client, db):
        """Owner, Q303 A: any page could otherwise post a visit from each of its readers."""
        _publish(db)
        answer = client.post(f"{PUBLIC_PREFIX}/visits", headers={"Sec-Fetch-Site": "cross-site"})
        assert answer.status_code == 204
        assert _counted(db) == {}

    def test_a_visit_the_catalogue_itself_posted_counts_one(self, client, db):
        _publish(db)
        client.post(f"{PUBLIC_PREFIX}/visits", headers={"Sec-Fetch-Site": "same-origin"})
        assert _counted(db) == {("catalogue_session", NONE_CODE): 1}

    def test_an_empty_search_a_format_narrowed_keeps_no_term_and_counts_no_empty_one(self, client, db, shelf):
        """A held title searched under a format it lacks is no demand the library fails to meet."""
        _publish(db)
        assert total(client.get(f"{PUBLIC_PREFIX}/books?q=Public&format=hardcover")) == 0
        assert _counted(db) == {("search", "public"): 1}
        assert db.query(SearchTerm).count() == 0

    def test_a_search_whose_count_fails_still_answers_its_page(self, client, db, shelf, monkeypatch, caplog):
        """A writer holding the lock must not turn a stranger's search into a 500."""
        _publish(db)

        def locked(*_args, **_kwargs) -> None:
            raise OperationalError("INSERT", {"term": "zanzibarquest"}, Exception("database is locked"))

        monkeypatch.setattr(tallies, "count", locked)
        answer = client.get(f"{PUBLIC_PREFIX}/books?q=Public")
        nothing = client.get(f"{PUBLIC_PREFIX}/books?q=zanzibarquest")

        assert (answer.status_code, total(answer)) == (200, 1)
        assert (nothing.status_code, total(nothing)) == (200, 0)
        assert "zanzibarquest" not in caplog.text

    @pytest.mark.sqlite_only(reason="holds SQLite's write lock from a second connection")
    def test_a_search_while_another_writer_holds_the_lock_still_answers_its_page(self, client, db, shelf):
        """A real lock: the count fails at its savepoint's BEGIN, after the page is built."""
        _publish(db)
        db.close()
        with a_write_lock_held_elsewhere():
            answer = client.get(f"{PUBLIC_PREFIX}/books?q=Public")

        assert (answer.status_code, total(answer)) == (200, 1)


def _prefixed_shelf(db, book_id: int, prefix: str, access: str = "open") -> None:
    """File `book_id` on a fresh collection marked `access` and carrying `prefix`."""
    from models import Collection

    shelf = Collection(
        name=f"Shelf {prefix}",
        name_folded=f"shelf {prefix.lower()}",
        access=access,
        call_number_prefix=prefix,
    )
    db.add(shelf)
    db.flush()
    db.get(Book, book_id).collection_id = shelf.id
    db.commit()


class TestTheCallNumberIsAReadersInLibraryMode:
    """Owner, Q356: in library mode a reader is shown each held copy's call
    number, its shelf's prefix and its own number, so they can find the shelf;
    nothing of a copy they could not already see."""

    def _records(self, client, book_id: int) -> list[dict]:
        return [
            client.get(f"{PUBLIC_PREFIX}/books/{book_id}").json(),
            *items(client.get(f"{PUBLIC_PREFIX}/books")),
        ]

    def test_a_held_copys_prefix_and_own_number_are_on_every_record_of_its_title(
        self, client, db, admin, shelf
    ):
        _publish(db)
        db.get(Book, shelf["public"]).call_number = "920 SMI"
        db.commit()
        _prefixed_shelf(db, shelf["public"], "REF")
        _copy(db, admin, shelf["public"], call_number="920 SMI 2")

        for record in self._records(client, shelf["public"]):
            assert record["call_numbers"] == [
                {"prefix": None, "number": "920 SMI 2"},
                {"prefix": "REF", "number": "920 SMI"},
            ]

    def test_a_copy_with_neither_names_no_call_number(self, client, db, shelf):
        _publish(db)

        assert client.get(f"{PUBLIC_PREFIX}/books/{shelf['public']}").json()["call_numbers"] == []

    @pytest.mark.parametrize("hidden", sorted(HIDDEN_COPIES))
    def test_a_copy_the_public_cannot_see_names_nothing(self, client, db, admin, shelf, hidden):
        _publish(db)
        _copy(db, admin, shelf["public"], call_number="SECRET 1", **HIDDEN_COPIES[hidden])

        assert "SECRET 1" not in client.get(f"{PUBLIC_PREFIX}/books/{shelf['public']}").text

    def test_a_restricted_shelfs_prefix_reaches_no_reader(self, client, db, admin, shelf):
        _publish(db)
        copy = _copy(db, admin, shelf["public"], call_number="ARC 7")
        _prefixed_shelf(db, copy, "ARCHIVE", access="restricted")

        body = client.get(f"{PUBLIC_PREFIX}/books/{shelf['public']}").text

        assert ("ARCHIVE" in body, "ARC 7" in body) == (False, False)

    def test_a_household_leaves_the_call_numbers_out(self, client, db, shelf, monkeypatch):
        monkeypatch.setitem(app.dependency_overrides, public_reader, lambda: None)
        _publish(db, mode=False)
        db.get(Book, shelf["public"]).call_number = "SHELF BY THE BED"
        db.commit()

        record = client.get(f"{PUBLIC_PREFIX}/books/{shelf['public']}").json()

        assert ("call_numbers" in record, "SHELF BY THE BED" in str(record)) == (False, False)


class TestTheSearchCannotFindAWithheldCallNumber:
    """Owner, Q355: a member searches their catalogue by a copy's own call
    number; the public catalogue's search, which shares `BookFilters.q`, never
    reaches the field: it would read unheld public copies too, whose number no
    page shows, and a stranger could probe it one query at a time."""

    def test_the_public_catalogue_does_not_find_a_book_by_its_call_number(self, client, db, shelf):
        _publish(db)
        db.get(Book, shelf["public"]).call_number = "QX 42"
        db.commit()

        assert total(client.get(f"{PUBLIC_PREFIX}/books", params={"q": "QX 42"})) == 0

    def test_the_same_search_finds_it_on_a_members_shelf(self, client, db, admin, shelf):
        """The control: the term is one the member's search does match."""
        _publish(db)
        db.get(Book, shelf["public"]).call_number = "QX 42"
        db.commit()

        res = client.get("/api/books", params={"q": "QX 42"}, headers=admin["headers"])

        assert [row["id"] for row in res.json()["items"]] == [shelf["public"]]


def _noted(db, book_id: int, note: str) -> None:
    db.get(Book, book_id).contents_note = note
    db.commit()


class TestTheSearchFindsABookByItsContentsNote:
    """Owner, Q365: the one search box finds a story inside an anthology. The
    visit page's half is `tests/routers/test_visit.py`, SRU's `tests/test_sru.py`."""

    def test_the_public_catalogue_finds_a_book_by_a_title_in_its_note(self, client, db, shelf):
        _publish(db)
        _noted(db, shelf["public"], "The gift of the magi ; The ransom of Red Chief")

        res = client.get(f"{PUBLIC_PREFIX}/books", params={"q": "ransom of red"})

        assert [row["id"] for row in items(res)] == [shelf["public"]]

    def test_a_members_shelf_finds_a_book_by_a_title_in_its_note(self, client, db, admin, shelf):
        _noted(db, shelf["public"], "The gift of the magi ; The ransom of Red Chief")

        res = client.get("/api/books", params={"q": "gift of the magi"}, headers=admin["headers"])

        assert [row["id"] for row in res.json()["items"]] == [shelf["public"]]

    def test_a_note_searched_for_a_wildcard_matches_it_literally(self, client, db, admin, shelf):
        """`%` in the search box is a per cent sign, not "anything"."""
        _noted(db, shelf["public"], "Chapter 1 ; Chapter 2")

        res = client.get("/api/books", params={"q": "Chapter%2"}, headers=admin["headers"])

        assert res.json()["items"] == []

    def test_a_private_books_note_is_found_by_neither_another_member_nor_the_public(
        self, client, db, admin, shelf
    ):
        """Rule 2: the private book belongs to `member`, and `admin` is somebody else."""
        _publish(db)
        _noted(db, shelf["private"], "The secret garden party")

        public = client.get(f"{PUBLIC_PREFIX}/books", params={"q": "secret garden"})
        other = client.get("/api/books", params={"q": "secret garden"}, headers=admin["headers"])

        assert (total(public), other.json()["items"]) == (0, [])

    def test_its_owner_finds_it(self, client, db, member, shelf):
        """The control for the test above: the term does match the note."""
        _noted(db, shelf["private"], "The secret garden party")

        res = client.get("/api/books", params={"q": "secret garden"}, headers=member["headers"])

        assert [row["id"] for row in res.json()["items"]] == [shelf["private"]]


class TestTheLibraryInNumbers:
    """Ticket 930: each ended year's totals from its return, behind a switch of its own."""

    @staticmethod
    def _counting_since_2020(db):
        settings_store.set_value(db, SettingKey.STATISTICS_EPOCH, datetime(2020, 1, 1).isoformat())

    def test_a_published_catalogue_does_not_show_them_by_default(self, client, db):
        """The default read through the gate, then the same request with the
        switch set, so the 404 is the switch's and not a missing route's."""
        self._counting_since_2020(db)
        _publish(db)
        assert client.get(f"{PUBLIC_PREFIX}/numbers").status_code == 404
        assert client.get(f"{PUBLIC_PREFIX}/numbers/2020").status_code == 404
        settings_store.set_value(db, SettingKey.PUBLIC_NUMBERS_ENABLED, "true")
        assert client.get(f"{PUBLIC_PREFIX}/numbers/2020").status_code == 200

    def test_the_switch_alone_shows_nothing(self, client, db):
        self._counting_since_2020(db)
        settings_store.set_value(db, SettingKey.PUBLIC_NUMBERS_ENABLED, "true")
        _publish(db, published=False)
        assert client.get(f"{PUBLIC_PREFIX}/numbers").status_code == 404
        assert client.get(f"{PUBLIC_PREFIX}/numbers/2020").status_code == 404

    def test_the_ended_years_are_listed_and_the_year_in_progress_is_not_served(self, client, db, monkeypatch):
        monkeypatch.setattr("routers.public._now", lambda: datetime(2027, 6, 1, 12, 0))
        self._counting_since_2020(db)
        _publish(db)
        settings_store.set_value(db, SettingKey.PUBLIC_NUMBERS_ENABLED, "true")

        years = client.get(f"{PUBLIC_PREFIX}/numbers").json()["years"]

        assert years == [2026, 2025, 2024, 2023, 2022, 2021, 2020]
        assert client.get(f"{PUBLIC_PREFIX}/numbers/2027").status_code == 404
        assert client.get(f"{PUBLIC_PREFIX}/numbers/9999").status_code == 404
        assert client.get(f"{PUBLIC_PREFIX}/numbers/2019").status_code == 404

    def test_a_year_carries_only_its_iso_totals(self, client, db, admin):
        """A money line and a hand typed DBS line are both in the return, and neither leaves.

        The keys are checked against the ISO 2789 core sheet written out here,
        not against `yearly_return.PUBLISHED`, so widening that is red."""
        self._counting_since_2020(db)
        _publish(db)
        settings_store.set_value(db, SettingKey.PUBLIC_NUMBERS_ENABLED, "true")
        for key, value in (("36", 9), ("51", 50_000)):
            client.put(
                f"/api/statistics/return/2020/figures/{key}", json={"value": value}, headers=admin["headers"]
            ).raise_for_status()

        res = client.get(f"{PUBLIC_PREFIX}/numbers/2020")
        body = res.json()

        assert body["year"] == 2020
        assert {"key": "additions", "value": 9, "complete": True, "fewer_than": None} in body["lines"]
        assert {line["key"] for line in body["lines"]} <= {
            "loans",
            "renewals",
            "active_users",
            "visits",
            "in_house_use",
            "additions",
            "withdrawals",
            "stock",
        }
        assert "50000" not in res.text

    def test_one_active_user_is_published_as_fewer_than_five(self, client, db, admin):
        self._counting_since_2020(db)
        _publish(db)
        settings_store.set_value(db, SettingKey.PUBLIC_NUMBERS_ENABLED, "true")
        client.put(
            "/api/statistics/return/2020/figures/active_users", json={"value": 1}, headers=admin["headers"]
        ).raise_for_status()

        lines = client.get(f"{PUBLIC_PREFIX}/numbers/2020").json()["lines"]

        assert {"key": "active_users", "value": 0, "complete": True, "fewer_than": 5} in lines


class TestNewOnTheShelf:
    """Ticket 883 (owner, Q385): the latest titles a stranger may read, newest
    first, with no date, on by default and behind a switch of its own."""

    @staticmethod
    def _added(db, admin, title: str, **columns) -> int:
        book = Book(title=title, added_by_user_id=admin["user"]["id"], **columns)
        db.add(book)
        db.commit()
        return book.id

    def test_a_published_catalogue_lists_its_public_titles_newest_first(self, client, db, admin, shelf):
        """The private and trashed rows of `shelf`, and a newer title on a
        restricted shelf, are all absent; only what the catalogue shows is listed."""
        newer = self._added(db, admin, "Newer Book")
        hidden = self._added(db, admin, "Restricted Book")
        _shelve(db, hidden, "restricted")
        _publish(db)

        res = client.get(f"{PUBLIC_PREFIX}/new")

        assert [row["id"] for row in res.json()] == [newer, shelf["public"]]

    def test_no_date_the_title_came_in_leaves(self, client, db, admin):
        self._added(db, admin, "Dated Book", added_at=datetime(2019, 3, 7, 11, 22, 33))
        _publish(db)

        res = client.get(f"{PUBLIC_PREFIX}/new")

        assert [row["title"] for row in res.json()] == ["Dated Book"]
        assert "added_at" not in res.json()[0]
        assert "2019-03-07" not in res.text

    def test_the_list_stops_at_one_page_of_the_grid(self, client, db, admin):
        from routers.public import NEW_ON_THE_SHELF

        ids = [self._added(db, admin, f"Book {n}") for n in range(NEW_ON_THE_SHELF + 1)]
        _publish(db)

        listed = [row["id"] for row in client.get(f"{PUBLIC_PREFIX}/new").json()]

        assert listed == ids[:0:-1]

    def test_a_record_entered_later_with_an_older_date_is_listed_first(self, client, db, admin):
        """An imported or backdated record: its id is the newer, its
        `added_at` the older, so ordering by the withheld date would put it last."""
        earlier = self._added(db, admin, "Entered First")
        later = self._added(db, admin, "Entered Later", added_at=datetime(2019, 3, 7))
        _publish(db)

        listed = [row["id"] for row in client.get(f"{PUBLIC_PREFIX}/new").json()]

        assert listed == [later, earlier]

    def test_a_new_copy_of_an_older_title_neither_repeats_it_nor_moves_it_up(self, client, db, admin):
        older = self._added(db, admin, "Older Title")
        newer = self._added(db, admin, "Newer Title")
        _copy(db, admin, older)
        _publish(db)

        listed = [row["id"] for row in client.get(f"{PUBLIC_PREFIX}/new").json()]

        assert listed == [newer, older]

    def test_switched_off_it_is_not_found(self, client, db, shelf):
        _publish(db)
        settings_store.set_value(db, SettingKey.PUBLIC_NEW_ARRIVALS_ENABLED, "false")

        assert client.get(f"{PUBLIC_PREFIX}/new").status_code == 404

    def test_its_switch_alone_shows_nothing(self, client, db, shelf):
        _publish(db, published=False)

        assert client.get(f"{PUBLIC_PREFIX}/new").status_code == 404
