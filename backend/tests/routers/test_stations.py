"""Joined scanning stations: the code, its redemption, the token's scope and its ends."""

import json
import re
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta

import jwt
import pytest
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, iter_route_contexts
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError, OperationalError

import accounts
import auth
import labels
import main
import settings_store
import stations
import tallies
from accounts import now
from auth import (
    COVER_COOKIE_NAME,
    LECTERN_PASS_DAYS,
    STATION_SCOPE,
    STATION_TOKEN_DAYS,
    VISITOR_SCOPE,
    _encode,
    create_access_token,
    get_current_user,
    get_visit_caller,
    get_visit_importer,
    is_station_route,
)
from enums import PaperSize, SettingKey, StationKind
from models import Book, DeviceAsk, Printer, Station, TallyDay, TallyMonth, User
from ratelimit import DEVICE_ASK_LIMIT
from routers.stations import NOT_A_LIBRARY, UNDER_PROXY
from routers.visit import VISIT_PREFIX
from tests.conftest import TEST_PASSWORD
from tests.helpers import proxy_headers, rendered_records

HTTPS = {"X-Forwarded-Proto": "https"}

#: Every route a station's token may call: the scan page's own calls, the desk's
#: (owner, 2026-11-26) with its holds queue (ticket 843) and its fetch inbox
#: (ticket 825, Q109), the catalogue in the
#: building (ticket 825), `/auth/me` and leaving. Held by equality, so widening
#: the scope fails here first.
STATION_ROUTES = {
    ("GET", "/auth/me"),
    ("GET", "/api/books/tags"),
    ("GET", "/api/books/lookup/catalogues"),
    ("GET", "/api/books/lookup"),
    ("GET", "/api/books/already-held"),
    ("GET", "/api/books/search"),
    ("POST", "/api/books/scan"),
    ("GET", "/api/books/locations"),
    ("GET", "/api/books/digital-references"),
    ("POST", "/api/books/digital-references/sweep"),
    ("POST", "/api/books/file-holders"),
    ("GET", "/api/books/{book_id}/copies"),
    ("POST", "/api/books/{book_id}/copies"),
    ("POST", "/api/books/{book_id}/tags"),
    ("POST", "/api/books/{book_id}/tags/{tag_id}"),
    ("POST", "/api/books/{book_id}/cover"),
    ("POST", "/api/books/{book_id}/digital-references"),
    ("GET", "/api/collections"),
    ("POST", "/api/loans/desk/return"),
    ("POST", "/api/loans/desk/renew"),
    ("POST", "/api/loans/desk/checkout"),
    ("POST", "/api/loans/desk/card"),
    # The station's door to a declare (Q233, ticket 844): a station lists no loans.
    ("POST", "/api/loans/desk/lost"),
    # A use in the building recorded without a loan (analytics A16): a shelf action, as a return is.
    ("POST", "/api/loans/desk/use"),
    # A station in Desk mode spends a desk hold code and scans for the held patron (Q137, Q348).
    ("POST", "/api/loans/desk/hold"),
    ("POST", "/api/loans/desk/held"),
    ("GET", "/api/patrons/{patron_id}/fees"),
    ("POST", "/api/patrons/{patron_id}/payments"),
    ("POST", "/api/patrons/{patron_id}/card-fee"),
    ("POST", "/api/patrons/{patron_id}/refunds"),
    ("GET", "/api/receipts/{receipt_id}"),
    ("POST", "/api/holds"),
    ("GET", "/api/holds"),
    ("POST", "/api/holds/{hold_id}/cancel"),
    ("POST", "/api/holds/{hold_id}/fill"),
    ("GET", "/api/holds/fillable"),
    ("GET", "/api/pickups"),
    ("GET", "/api/pickups/counts"),
    ("POST", "/api/pickups/{pickup_id}/fetch"),
    ("POST", "/api/pickups/{pickup_id}/ready"),
    ("POST", "/api/pickups/{pickup_id}/not-found"),
    ("POST", "/api/pickups/{pickup_id}/cancel"),
    ("POST", "/api/pickups/{pickup_id}/put-back"),
    ("POST", "/api/loans/{loan_id}/lost"),
    # What the declare above would charge, read under the same
    # `_refuse_a_declare_by` (Q187, ticket 844); typing the amount stays 403 (Q254).
    ("GET", "/api/loans/{loan_id}/replacement"),
    # The stocktake's "Return it now" returns the loan the walk saw (ticket 866).
    ("PUT", "/api/loans/{loan_id}/return"),
    ("POST", "/api/stations/leave"),
    ("POST", "/api/stations/report"),
    ("GET", "/api/stocktakes"),
    ("POST", "/api/stocktakes"),
    ("POST", "/api/stocktakes/{stocktake_id}/sightings"),
    ("GET", "/api/stocktakes/{stocktake_id}"),
    ("GET", "/api/stocktakes/{stocktake_id}/copies"),
    ("POST", "/api/stocktakes/{stocktake_id}/ticks"),
    ("POST", "/api/stocktakes/{stocktake_id}/close"),
    ("GET", "/api/visit/books"),
    ("GET", "/api/visit/books/{book_id}"),
}


def _show(client, admin, member, label="Shelf phone"):
    res = client.post(
        "/api/stations",
        json={"user_id": member["user"]["id"], "label": label},
        headers=admin["headers"] | HTTPS,
    )
    assert res.status_code == 201, res.text
    return res.json()


def _show_directly(db, admin, member) -> str:
    """A code's secret, shown through `stations` rather than the API."""
    _, secret = stations.open_enrolment(
        db, db.get(User, member["user"]["id"]), db.get(User, admin["user"]["id"]), "Shelf phone"
    )
    return secret


def _redeem(client, secret):
    return client.post("/api/stations/redeem", json={"secret": secret}, headers=HTTPS)


def _join(client, admin, member) -> dict[str, str]:
    """A joined station's headers, through the API."""
    res = _redeem(client, _show(client, admin, member)["secret"])
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _reaches_get_current_user(dependant: Dependant) -> bool:
    """Whether a route reaches a member identity: `get_current_user`, the
    visit router's caller, which accepts a station on the same marked handlers,
    or the visit import's, which calls `get_current_user` past a counter."""
    return any(
        dep.call in (get_current_user, get_visit_caller, get_visit_importer) or _reaches_get_current_user(dep)
        for dep in dependant.dependencies
    )


def _served_routes() -> Iterator[tuple[APIRoute, str, set[str]]]:
    """Every served route, with its served path and methods."""
    for context in iter_route_contexts(main.app.routes):
        route = context.original_route
        if isinstance(route, APIRoute):
            yield route, context.path_format or route.path_format, set(context.methods or route.methods or ())


def _member_routes() -> Iterator[tuple[APIRoute, str, set[str]]]:
    """Each served route whose dependencies reach the member identity, with its
    served path and methods, since `include_router` adds the prefix and any gate."""
    for context in iter_route_contexts(main.app.routes):
        route = context.original_route
        if isinstance(route, APIRoute) and _reaches_get_current_user(context.dependant):
            yield route, context.path_format or route.path_format, set(context.methods or route.methods or ())


def _marked() -> set[tuple[str, str]]:
    return {
        (method, path)
        for route, path, methods in _member_routes()
        if is_station_route(route.endpoint)
        for method in methods
    }


class TestShowingACode:
    def test_an_admin_is_shown_a_secret_once(self, client, admin, member):
        body = _show(client, admin, member)
        assert len(body["secret"]) == 43
        assert body["station"]["state"] == "pending"
        assert body["station"]["member"] == "member"
        listed = client.get("/api/stations", headers=admin["headers"]).json()
        assert "secret" not in listed[0]

    def test_a_member_may_not_show_one(self, client, admin, member):
        res = client.post(
            "/api/stations",
            json={"user_id": member["user"]["id"], "label": "x"},
            headers=member["headers"] | HTTPS,
        )
        assert res.status_code == 403

    def test_plain_http_is_refused(self, client, admin, member):
        res = client.post(
            "/api/stations", json={"user_id": member["user"]["id"], "label": "x"}, headers=admin["headers"]
        )
        assert res.status_code == 409

    def test_an_unknown_member_is_404(self, client, admin):
        res = client.post(
            "/api/stations", json={"user_id": 999, "label": "x"}, headers=admin["headers"] | HTTPS
        )
        assert res.status_code == 404

    def test_proxy_auth_is_refused(self, client, admin, member, proxy_mode):
        res = client.post(
            "/api/stations",
            json={"user_id": member["user"]["id"], "label": "x"},
            headers=proxy_headers("admin") | HTTPS,
        )
        assert res.status_code == 409

    @pytest.mark.parametrize("forwarded", ["https,http", "https, http", "HTTPS"])
    def test_a_forwarded_https_is_read_from_a_list_and_in_any_case(self, client, admin, member, forwarded):
        res = client.post(
            "/api/stations",
            json={"user_id": member["user"]["id"], "label": "x"},
            headers=admin["headers"] | {"X-Forwarded-Proto": forwarded},
        )
        assert res.status_code == 201

    def test_a_forwarded_list_naming_http_first_is_plain_http(self, client, admin, member):
        res = client.post(
            "/api/stations",
            json={"user_id": member["user"]["id"], "label": "x"},
            headers=admin["headers"] | {"X-Forwarded-Proto": "http, https"},
        )
        assert res.status_code == 409


class TestRedeemingACode:
    def test_a_code_becomes_a_token_for_the_member(self, client, admin, member):
        headers = _join(client, admin, member)
        assert client.get("/auth/me", headers=headers).json()["username"] == "member"

    def test_a_second_redemption_is_refused(self, client, admin, member):
        secret = _show(client, admin, member)["secret"]
        assert _redeem(client, secret).status_code == 200
        assert _redeem(client, secret).status_code == 403

    def test_an_expired_code_is_refused(self, client, admin, member, db):
        secret = _show(client, admin, member)["secret"]
        db.query(Station).update({"secret_expires_at": now() - timedelta(seconds=1)})
        db.commit()
        assert _redeem(client, secret).status_code == 403

    def test_a_code_from_before_a_restore_is_refused(self, client, admin, member, db):
        secret = _show(client, admin, member)["secret"]
        settings_store.bump_token_epoch(db)
        assert _redeem(client, secret).status_code == 403

    def test_a_withdrawn_code_is_refused(self, client, admin, member):
        shown = _show(client, admin, member)
        client.delete(f"/api/stations/{shown['station']['id']}", headers=admin["headers"])
        assert _redeem(client, shown["secret"]).status_code == 403

    def test_plain_http_is_refused(self, client, admin, member):
        secret = _show(client, admin, member)["secret"]
        assert client.post("/api/stations/redeem", json={"secret": secret}).status_code == 409

    def test_proxy_auth_is_refused_as_proxy_auth_not_as_http(self, client, proxy_mode):
        res = _redeem(client, "x" * 43)
        assert res.status_code == 409
        assert res.json()["detail"]["code"] == UNDER_PROXY

    def test_a_code_spent_between_its_lookup_and_its_update_is_refused(
        self, client, admin, member, db, monkeypatch
    ):
        """The compare and set, under the race the lookup alone cannot see.

        A second device spends the code after this one found the row and
        judged it redeemable. Only the hash in the UPDATE's WHERE refuses it.
        """
        secret = _show_directly(db, admin, member)
        judged = stations._redeemable

        def spent_by_the_other_device(session, station):
            verdict = judged(session, station)
            session.execute(
                update(Station)
                .where(Station.id == station.id)
                .values(secret_hash=None, secret_expires_at=None, enrolled_at=now(), expires_at=now())
            )
            session.commit()
            return verdict

        monkeypatch.setattr(stations, "_redeemable", spent_by_the_other_device)
        assert stations.redeem(db, secret, StationKind.STATION) is None

    def test_it_is_rate_limited(self, client):
        codes = [_redeem(client, "x" * 43).status_code for _ in range(11)]
        assert codes == [403] * 10 + [429]


class TestTheTokensScope:
    def test_every_unmarked_member_route_answers_it_as_it_answers_nobody(self, client, admin, member):
        headers = _join(client, admin, member)
        admitted = []
        swept = 0
        for route, path_format, methods in _member_routes():
            if is_station_route(route.endpoint):
                continue
            path = re.sub(r"\{\w+\}", "1", path_format.replace("{ext}", "jpg"))
            for method in methods:
                swept += 1
                # What a caller with no token gets: 401, or the refusal of a
                # dependency declared before the identity, such as a 404.
                # Over HTTPS: a route refusing plain HTTP before it reads the caller
                # answers both 409, and the pair would be compared on nothing.
                anonymous = client.request(method, path, headers=HTTPS).status_code
                answer = client.request(method, path, headers=headers | HTTPS).status_code
                if answer != anonymous:
                    admitted.append((method, path_format, answer))
        assert admitted == []
        # A walk that found no routes would pass the line above vacuously.
        assert swept > 100

    def test_the_marked_set_is_the_scan_page_the_desk_and_the_stocktake(self, client):
        assert _marked() == STATION_ROUTES

    def test_a_station_may_return_at_the_desk(self, client, admin, member):
        """A 404 for a copy nobody holds, where an unmarked route answers 401."""
        headers = _join(client, admin, member)
        res = client.post("/api/loans/desk/return", json={"scanned": "9780306406157"}, headers=headers)
        assert res.status_code == 404, res.text

    def test_a_scanned_book_is_public_even_when_asked_for_private(self, client, admin, member, db):
        headers = _join(client, admin, member)
        res = client.post(
            "/api/books/scan", json={"title": "T", "author": "A", "is_private": True}, headers=headers
        )
        assert res.status_code == 201, res.text
        assert db.get(Book, res.json()["id"]).is_private is False


ISBN = "9780306406157"
ROOT = "/Calibre Library"


class TestAPrivateBookReadsAsAbsentToAStation:
    """Owner, Q10 of ticket 26: a station is a shared device at a counter, so
    its member's private Books are not listed, counted or named on it."""

    @pytest.fixture
    def station(self, client, admin, member) -> dict[str, str]:
        return _join(client, admin, member)

    @pytest.fixture
    def private(self, member, make_book) -> dict:
        return make_book(member["headers"], title="Diary", author="Me", isbn=ISBN, is_private=True)

    def _reference(self, client, member, book) -> dict:
        res = client.post(
            f"/api/books/{book['id']}/digital-references",
            json={"root_label": ROOT, "relative_path": "diary.epub"},
            headers=member["headers"],
        )
        assert res.status_code == 200, res.text
        return res.json()

    def test_its_copies_leave_a_private_copy_out(self, client, member, make_book, station):
        book = make_book(member["headers"])
        copy = client.post(f"/api/books/{book['id']}/copies", json={}, headers=member["headers"]).json()
        client.patch(f"/api/books/{copy['id']}/privacy", json={"is_private": True}, headers=member["headers"])

        listed = client.get(f"/api/books/{book['id']}/copies", headers=station).json()

        assert [row["id"] for row in listed] == [book["id"]]

    def test_its_copies_count_no_private_copy(self, client, member, make_book, station):
        """Copies share an instance, so the count on the public one is where a private one showed."""
        book = make_book(member["headers"])
        copy = client.post(f"/api/books/{book['id']}/copies", json={}, headers=member["headers"]).json()
        client.patch(f"/api/books/{copy['id']}/privacy", json={"is_private": True}, headers=member["headers"])

        listed = client.get(f"/api/books/{book['id']}/copies", headers=station).json()

        assert [row["copy_count"] for row in listed] == [1]

    @pytest.mark.parametrize(
        ("method", "path", "body"),
        [
            ("GET", "/api/books/{}/copies", None),
            ("POST", "/api/books/{}/copies", {}),
            ("POST", "/api/books/{}/tags", {"name": "Counter"}),
            ("POST", "/api/books/{}/digital-references", {"root_label": ROOT, "relative_path": "x.epub"}),
        ],
    )
    def test_a_route_naming_one_by_id_answers_404(self, client, private, station, method, path, body):
        res = client.request(method, path.format(private["id"]), json=body, headers=station)
        assert res.status_code == 404, res.text

    def test_a_tag_only_it_carries_is_not_listed(self, client, member, private, station):
        client.post(
            f"/api/books/{private['id']}/tags", json={"name": "Hidden word"}, headers=member["headers"]
        )

        names = {tag["name"] for tag in client.get("/api/books/tags", headers=station).json()}

        assert "Hidden word" not in names

    def test_a_tag_only_it_carries_is_not_attached_by_id(self, client, member, make_book, private, station):
        tagged = client.post(
            f"/api/books/{private['id']}/tags", json={"name": "Hidden word"}, headers=member["headers"]
        ).json()
        hidden = next(tag["id"] for tag in tagged["tags"] if tag["name"] == "Hidden word")
        book = make_book(member["headers"])

        res = client.post(f"/api/books/{book['id']}/tags/{hidden}", headers=station)

        assert res.status_code == 404, res.text

    def test_a_location_only_it_holds_is_not_listed(self, client, member, make_book, station):
        make_book(member["headers"], location="Bedside", is_private=True)

        names = {row["name"] for row in client.get("/api/books/locations", headers=station).json()}

        assert "Bedside" not in names

    def test_a_collection_only_it_is_filed_in_is_not_listed(self, client, admin, member, make_book, station):
        shelf = client.post("/api/collections", json={"name": "Keepsakes"}, headers=admin["headers"]).json()
        make_book(member["headers"], collection_id=shelf["id"], is_private=True)

        names = {row["name"] for row in client.get("/api/collections", headers=station).json()}

        assert "Keepsakes" not in names

    def test_already_held_does_not_name_it(self, client, private, station):
        res = client.get("/api/books/already-held", params={"title": "Diary", "isbn": ISBN}, headers=station)
        assert res.json() == {"match": None, "book_ids": []}

    def test_a_scan_of_its_isbn_adds_a_public_book(self, client, private, station):
        res = client.post(
            "/api/books/scan", json={"title": "Diary", "author": "Me", "isbn": ISBN}, headers=station
        )
        assert res.status_code == 201, res.text

    def test_its_file_is_not_listed_under_its_root(self, client, member, private, station):
        self._reference(client, member, private)

        res = client.get("/api/books/digital-references", params={"root_label": ROOT}, headers=station)

        assert res.json()["total"] == 0

    def test_its_file_has_no_holder(self, client, member, private, station):
        self._reference(client, member, private)

        res = client.post(
            "/api/books/file-holders",
            json={"files": [{"root_label": ROOT, "relative_path": "diary.epub"}]},
            headers=station,
        )

        assert res.json()[0]["holders"] == []

    def test_a_sweep_does_not_flag_its_file(self, client, member, private, station):
        reference = self._reference(client, member, private)

        res = client.post(
            "/api/books/digital-references/sweep",
            json={"root_label": ROOT, "seen": [], "missing": [reference["id"]]},
            headers=station,
        )

        assert res.json()["missing"] == []

    def test_its_file_does_not_refuse_a_report_elsewhere(self, client, member, make_book, private, station):
        self._reference(client, member, private)
        book = make_book(member["headers"])

        res = client.post(
            f"/api/books/{book['id']}/digital-references",
            json={"root_label": ROOT, "relative_path": "diary.epub"},
            headers=station,
        )

        assert res.status_code == 200, res.text

    def test_the_members_own_session_still_lists_the_private_copy(self, client, member, make_book):
        """Pins behaviour this branch keeps, so it passes without the branch: the
        station's narrowing reads the Session's mark, and a Shelf that narrowed
        without it would take the member's own private copies away too."""
        book = make_book(member["headers"])
        copy = client.post(f"/api/books/{book['id']}/copies", json={}, headers=member["headers"]).json()
        client.patch(f"/api/books/{copy['id']}/privacy", json={"is_private": True}, headers=member["headers"])

        listed = client.get(f"/api/books/{book['id']}/copies", headers=member["headers"]).json()

        assert [row["id"] for row in listed] == [book["id"], copy["id"]]


class TestEndingAStation:
    def test_a_revoked_station_stops_at_once(self, client, admin, member):
        headers = _join(client, admin, member)
        station_id = client.get("/api/stations", headers=admin["headers"]).json()[0]["id"]
        assert client.delete(f"/api/stations/{station_id}", headers=admin["headers"]).status_code == 204
        assert client.get("/auth/me", headers=headers).status_code == 401

    def test_a_station_that_leaves_stops(self, client, admin, member):
        headers = _join(client, admin, member)
        assert client.post("/api/stations/leave", headers=headers).status_code == 204
        assert client.get("/auth/me", headers=headers).status_code == 401

    def test_a_token_naming_another_members_station_is_refused(self, client, admin, member, db):
        _join(client, admin, member)
        station = db.query(Station).one()
        forged = _encode(
            db,
            admin["user"]["id"],
            "admin",
            scope=STATION_SCOPE,
            lifetime=timedelta(days=1),
            claims={"station": station.id},
        )
        assert client.get("/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401

    def test_a_deleted_stations_id_is_never_handed_out_again(self, client, admin, member, db):
        old = _join(client, admin, member)
        db.query(Station).delete()
        db.commit()
        _join(client, admin, member)
        assert client.get("/auth/me", headers=old).status_code == 401

    def test_a_session_cannot_leave(self, client, admin):
        assert client.post("/api/stations/leave", headers=admin["headers"]).status_code == 409

    def test_a_restore_ends_its_token_and_lists_it_ended(self, client, admin, member, db):
        headers = _join(client, admin, member)
        settings_store.bump_token_epoch(db)
        assert client.get("/auth/me", headers=headers).status_code == 401
        fresh = {"Authorization": f"Bearer {create_access_token(db, admin['user']['id'], 'admin')}"}
        assert [row["state"] for row in client.get("/api/stations", headers=fresh).json()] == ["ended"]

    def test_a_station_joined_now_has_a_pass_of_a_token_lifetime(self, client, admin, member, db):
        _join(client, admin, member)
        station = db.query(Station).one()
        assert station.expires_at - station.enrolled_at == timedelta(days=STATION_TOKEN_DAYS)

    def test_a_station_whose_pass_has_ended_is_refused_at_once(self, client, admin, member, db):
        """Read off the row, so the token's own `exp`, still days away, does not keep it."""
        headers = _join(client, admin, member)
        _end_every_pass(db, now() - timedelta(seconds=1))
        assert client.get("/auth/me", headers=headers).status_code == 401
        listed = client.get("/api/stations", headers=admin["headers"]).json()
        assert [row["state"] for row in listed] == ["ended"]

    def test_a_station_a_day_short_of_its_end_is_listed_enrolled(self, client, admin, member, db):
        headers = _join(client, admin, member)
        _end_every_pass(db, now() + timedelta(days=1))
        assert client.get("/auth/me", headers=headers).status_code == 200
        listed = client.get("/api/stations", headers=admin["headers"]).json()
        assert [row["state"] for row in listed] == ["enrolled"]


def _end_every_pass(db, moment) -> None:
    db.execute(update(Station).values(expires_at=moment))
    db.commit()


def _show_lectern(client, admin, label="Reading room"):
    res = client.post(
        "/api/stations", json={"kind": "visitor", "label": label}, headers=admin["headers"] | HTTPS
    )
    assert res.status_code == 201, res.text
    return res.json()


def _redeem_lectern(client, secret):
    return client.post("/api/visitor-devices/redeem", json={"secret": secret}, headers=HTTPS)


def _join_lectern(client, admin, label="Reading room") -> dict[str, str]:
    """A joined Lectern's headers, through the API. Needs library mode."""
    res = _redeem_lectern(client, _show_lectern(client, admin, label)["secret"])
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


@pytest.fixture
def library(db):
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")


class TestShowingALecternCode:
    def test_it_names_nobody_and_is_listed_as_a_lectern(self, client, admin, library):
        station = _show_lectern(client, admin)["station"]
        assert (station["kind"], station["member"], station["state"]) == ("visitor", None, "pending")

    def test_one_naming_a_member_is_refused(self, client, admin, member, library):
        body = {"kind": "visitor", "user_id": member["user"]["id"], "label": "Hall"}
        assert client.post("/api/stations", json=body, headers=admin["headers"] | HTTPS).status_code == 422

    def test_a_station_code_naming_nobody_is_refused(self, client, admin):
        body = {"kind": "station", "label": "Shelf phone"}
        assert client.post("/api/stations", json=body, headers=admin["headers"] | HTTPS).status_code == 422

    def test_it_is_refused_outside_library_mode(self, client, admin):
        body = {"kind": "visitor", "label": "Hall"}
        assert client.post("/api/stations", json=body, headers=admin["headers"] | HTTPS).status_code == 409

    def test_plain_http_is_refused(self, client, admin, library):
        body = {"kind": "visitor", "label": "Hall"}
        assert client.post("/api/stations", json=body, headers=admin["headers"]).status_code == 409

    def test_proxy_auth_is_refused(self, client, admin, library, proxy_mode):
        body = {"kind": "visitor", "label": "Hall"}
        res = client.post("/api/stations", json=body, headers=proxy_headers("admin") | HTTPS)
        assert res.status_code == 409

    def test_a_member_may_not_show_one(self, client, member, library):
        body = {"kind": "visitor", "label": "Hall"}
        assert client.post("/api/stations", json=body, headers=member["headers"] | HTTPS).status_code == 403


class TestRedeemingALecternCode:
    def test_it_becomes_a_token_naming_no_account(self, client, admin, library):
        res = _redeem_lectern(client, _show_lectern(client, admin)["secret"])
        assert res.status_code == 200
        assert "user" not in res.json()
        claims = jwt.decode(res.json()["access_token"], options={"verify_signature": False})
        assert (claims["scope"], "username" in claims) == (VISITOR_SCOPE, False)

    def test_it_drops_the_cover_cookie_a_staff_sign_in_left_in_this_browser(self, client, admin, library):
        """The code is shown in an ordinary window, often signed in as the admin,
        and the HttpOnly cookie that sign in set is out of the page's reach: left,
        it fetches covers as the admin on a public machine for its day."""
        login = {"username": admin["user"]["username"], "password": TEST_PASSWORD}
        assert client.post("/auth/login", json=login).status_code == 200
        assert COVER_COOKIE_NAME in client.cookies

        _join_lectern(client, admin)

        assert COVER_COOKIE_NAME not in client.cookies

    def test_its_pass_lasts_ninety_days(self, client, admin, library, db):
        _join_lectern(client, admin)
        station = db.query(Station).one()
        assert station.expires_at - station.enrolled_at == timedelta(days=LECTERN_PASS_DAYS)

    def test_a_station_code_is_refused_at_its_door_and_still_joins_a_station(
        self, client, admin, member, library
    ):
        secret = _show(client, admin, member)["secret"]
        assert _redeem_lectern(client, secret).status_code == 403
        assert _redeem(client, secret).status_code == 200

    def test_its_code_is_refused_at_the_station_door_and_still_joins_a_lectern(self, client, admin, library):
        secret = _show_lectern(client, admin)["secret"]
        assert _redeem(client, secret).status_code == 403
        assert _redeem_lectern(client, secret).status_code == 200

    def test_plain_http_is_refused(self, client, admin, library):
        secret = _show_lectern(client, admin)["secret"]
        res = client.post("/api/visitor-devices/redeem", json={"secret": secret})
        assert res.status_code == 409

    def test_proxy_auth_is_refused_as_proxy_auth(self, client, proxy_mode):
        res = _redeem_lectern(client, "x" * 43)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, UNDER_PROXY)

    def test_both_doors_share_one_limit(self, client):
        codes = [_redeem(client, "x" * 43).status_code for _ in range(5)]
        codes += [_redeem_lectern(client, "x" * 43).status_code for _ in range(6)]
        assert codes == [403] * 10 + [429]


class TestALecternsTokenReachesTheVisitRouterAlone:
    def test_every_route_outside_it_answers_the_token_as_it_answers_nobody(self, client, admin, library):
        headers = _join_lectern(client, admin)
        admitted = []
        swept = 0
        for _route, path_format, methods in _served_routes():
            if path_format.startswith(f"{VISIT_PREFIX}/"):
                continue
            path = re.sub(r"\{\w+\}", "1", path_format.replace("{ext}", "jpg"))
            for method in methods:
                swept += 1
                # Over HTTPS: a route refusing plain HTTP before it reads the caller
                # answers both 409, and the pair would be compared on nothing.
                anonymous = client.request(method, path, headers=HTTPS).status_code
                answer = client.request(method, path, headers=headers | HTTPS).status_code
                if answer != anonymous:
                    admitted.append((method, path_format, answer))
        assert admitted == []
        # A walk that found no routes would pass the line above vacuously.
        assert swept > 100

    def test_it_is_refused_at_a_station_route(self, client, admin, library):
        assert client.get("/auth/me", headers=_join_lectern(client, admin)).status_code == 401

    def test_it_is_served_the_catalogue_in_the_building(self, client, admin, library):
        assert client.get(f"{VISIT_PREFIX}/books", headers=_join_lectern(client, admin)).status_code == 200

    def test_it_is_refused_under_proxy_auth(self, client, admin, library, monkeypatch):
        headers = _join_lectern(client, admin)
        monkeypatch.setenv("AUTH_MODE", "proxy")
        assert client.get(f"{VISIT_PREFIX}/books", headers=headers).status_code == 401

    def test_a_station_token_is_refused_at_the_lecterns_own_route(self, client, admin, member, library):
        assert client.get(f"{VISIT_PREFIX}/pass", headers=_join(client, admin, member)).status_code == 401


class TestEndingALectern:
    def test_a_revoked_lectern_stops_at_once(self, client, admin, library):
        headers = _join_lectern(client, admin)
        lectern_id = client.get("/api/stations", headers=admin["headers"]).json()[0]["id"]
        assert client.delete(f"/api/stations/{lectern_id}", headers=admin["headers"]).status_code == 204
        assert client.get(f"{VISIT_PREFIX}/books", headers=headers).status_code == 401

    def test_a_restore_ends_it_and_lists_it_ended(self, client, admin, library, db):
        headers = _join_lectern(client, admin)
        settings_store.bump_token_epoch(db)
        assert client.get(f"{VISIT_PREFIX}/books", headers=headers).status_code == 401
        fresh = {"Authorization": f"Bearer {create_access_token(db, admin['user']['id'], 'admin')}"}
        assert [row["state"] for row in client.get("/api/stations", headers=fresh).json()] == ["ended"]

    def test_a_lectern_whose_pass_has_ended_is_refused_at_once(self, client, admin, library, db):
        headers = _join_lectern(client, admin)
        _end_every_pass(db, now() - timedelta(seconds=1))
        assert client.get(f"{VISIT_PREFIX}/books", headers=headers).status_code == 401
        listed = client.get("/api/stations", headers=admin["headers"]).json()
        assert [row["state"] for row in listed] == ["ended"]

    def test_a_token_naming_a_station_row_as_a_lectern_is_refused(self, client, admin, member, library, db):
        _join(client, admin, member)
        station = db.query(Station).one()
        forged = _encode(
            db,
            station.user_id,
            None,
            scope=VISITOR_SCOPE,
            lifetime=timedelta(days=1),
            claims={VISITOR_SCOPE: station.id},
        )
        res = client.get(f"{VISIT_PREFIX}/books", headers={"Authorization": f"Bearer {forged}"})
        assert res.status_code == 401


def _ask(client, kind="station", label="Front desk"):
    res = client.post("/api/devices/ask", json={"kind": kind, "label": label}, headers=HTTPS)
    assert res.status_code == 201, res.text
    return res.json()


def _asked_status(client):
    """One ask from the test client's single address, as its status alone."""
    return client.post("/api/devices/ask", json={"label": "x"}, headers=HTTPS).status_code


def _poll(client, secret):
    return client.post("/api/devices/poll", json={"secret": secret}, headers=HTTPS)


def _approve(client, admin, code, kind="station", user_id=None):
    body = {"code": code, "kind": kind, "user_id": user_id}
    return client.post("/api/devices/approve", json=body, headers=admin["headers"] | HTTPS)


def _find(client, admin, code):
    return client.post("/api/devices/waiting", json={"code": code}, headers=admin["headers"] | HTTPS)


class TestADeviceAskingForAnAdmin:
    """Ticket 828 phase 4: a device asks, an admin types its code and approves, the device redeems."""

    def test_the_code_alone_redeems_nothing(self, client, admin, member, library):
        asked = _ask(client)
        assert _approve(client, admin, asked["code"], user_id=member["user"]["id"]).status_code == 201

        assert _redeem(client, asked["code"]).status_code == 403
        assert _redeem_lectern(client, asked["code"]).status_code == 403
        assert _poll(client, asked["code"]).status_code == 403

    def test_polling_before_approval_gets_nothing(self, client):
        asked = _ask(client)

        res = _poll(client, asked["secret"])
        assert (res.status_code, res.json()) == (200, {"approved_as": None})
        assert _redeem(client, asked["secret"]).status_code == 403

    def test_an_approved_station_acts_as_the_member_the_admin_chose(self, client, admin, member):
        asked = _ask(client)
        _approve(client, admin, asked["code"], user_id=member["user"]["id"])

        assert _poll(client, asked["secret"]).json() == {"approved_as": "station"}
        token = _redeem(client, asked["secret"]).json()["access_token"]
        me = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me.json()["username"] == "member"

    def test_the_admins_kind_wins_over_the_asked_one(self, client, admin, member, library):
        asked = _ask(client, kind="visitor")
        _approve(client, admin, asked["code"], kind="station", user_id=member["user"]["id"])

        assert _poll(client, asked["secret"]).json() == {"approved_as": "station"}
        assert _redeem_lectern(client, asked["secret"]).status_code == 403
        assert _redeem(client, asked["secret"]).status_code == 200

    def test_a_station_ask_approved_as_a_lectern_joins_a_lectern(self, client, admin, library):
        asked = _ask(client)
        _approve(client, admin, asked["code"], kind="visitor")

        assert _redeem(client, asked["secret"]).status_code == 403
        assert _redeem_lectern(client, asked["secret"]).status_code == 200

    def test_a_redeemed_approval_stops_the_poll(self, client, admin, member):
        asked = _ask(client)
        _approve(client, admin, asked["code"], user_id=member["user"]["id"])
        _redeem(client, asked["secret"])

        assert _poll(client, asked["secret"]).status_code == 403

    def test_a_wrong_code_approves_nothing_and_is_counted(self, client, admin, member, db):
        asked = _ask(client)

        codes = [
            _approve(client, admin, "ZZZZZZZZ", user_id=member["user"]["id"]).status_code for _ in range(11)
        ]
        assert codes == [404] * 10 + [429]
        assert db.query(Station).count() == 0
        # Counted against the admin, so the right code waits out the window too.
        assert _find(client, admin, asked["code"]).status_code == 429

    def test_a_right_code_is_not_counted(self, client, admin):
        asked = _ask(client)

        assert {_find(client, admin, asked["code"]).status_code for _ in range(11)} == {200}

    def test_a_typed_code_is_read_as_a_person_types_it(self, client, admin):
        code = _ask(client)["code"]
        typed = f"{code[:4]}-{code[4:]}".lower().replace("0", "o").replace("1", "l")

        assert _find(client, admin, typed).status_code == 200

    def test_the_admin_sees_the_name_kind_and_address_and_no_secret(self, client, admin, library):
        asked = _ask(client, kind="visitor", label="Reading room")

        found = _find(client, admin, asked["code"]).json()
        assert (found["label"], found["kind"], found["address"]) == ("Reading room", "visitor", "testclient")
        assert asked["secret"] not in str(found)

    def test_a_member_may_not_approve(self, client, member):
        asked = _ask(client)

        assert _approve(client, member, asked["code"], user_id=member["user"]["id"]).status_code == 403

    def test_an_expired_ask_is_neither_found_nor_polled(self, client, admin, db):
        asked = _ask(client)
        db.execute(update(DeviceAsk).values(expires_at=now() - timedelta(seconds=1)))
        db.commit()

        assert _find(client, admin, asked["code"]).status_code == 404
        assert _poll(client, asked["secret"]).status_code == 403

    def test_an_ask_from_before_a_restore_is_neither_found_nor_polled(self, client, admin, db):
        asked = _ask(client)
        settings_store.bump_token_epoch(db)
        # The restore ends the admin's session too, so the admin signs in again.
        token = create_access_token(db, admin["user"]["id"], "admin")
        fresh = {"headers": {"Authorization": f"Bearer {token}"}}

        assert _find(client, fresh, asked["code"]).status_code == 404
        assert _poll(client, asked["secret"]).status_code == 403

    def test_one_address_can_fill_the_install_cap_and_an_expired_ask_frees_a_slot(self, client, db):
        """Behind a reverse proxy every device asks from one address, so the cap is what binds."""
        codes = [_asked_status(client) for _ in range(stations.MAX_WAITING_ASKS + 1)]
        assert codes == [201] * stations.MAX_WAITING_ASKS + [429]

        oldest = db.scalar(select(func.min(DeviceAsk.id)))
        lapsed = now() - timedelta(seconds=1)
        db.execute(update(DeviceAsk).where(DeviceAsk.id == oldest).values(expires_at=lapsed))
        db.commit()
        assert _asked_status(client) == 201

    def test_asking_is_capped_per_address_past_the_asks_the_cap_admits(self, client, db):
        codes = []
        for _ in range(DEVICE_ASK_LIMIT.max_attempts + 1):
            db.execute(delete(DeviceAsk))
            db.commit()
            codes.append(_asked_status(client))
        assert codes == [201] * DEVICE_ASK_LIMIT.max_attempts + [429]

    def test_the_address_limit_admits_every_ask_the_cap_admits_in_its_window(self):
        """Otherwise one address, the proxy's, meets its limit before the install meets its cap."""
        window = timedelta(seconds=DEVICE_ASK_LIMIT.window_seconds)
        assert DEVICE_ASK_LIMIT.max_attempts >= stations.MAX_WAITING_ASKS * (window / stations.ASK_TTL)

    def test_asking_is_capped_across_the_install(self, client, db):
        for _ in range(stations.MAX_WAITING_ASKS):
            assert stations.ask(db, StationKind.STATION, "x", "elsewhere") is not None

        res = client.post("/api/devices/ask", json={"label": "x"}, headers=HTTPS)
        assert res.status_code == 429

    def test_a_lectern_ask_outside_a_library_is_refused(self, client):
        res = client.post("/api/devices/ask", json={"kind": "visitor", "label": "x"}, headers=HTTPS)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, NOT_A_LIBRARY)

    def test_plain_http_is_refused_at_every_step(self, client, admin):
        asked = _ask(client)
        no_https = admin["headers"]

        assert client.post("/api/devices/ask", json={"label": "x"}).status_code == 409
        assert client.post("/api/devices/poll", json={"secret": asked["secret"]}).status_code == 409
        assert (
            client.post("/api/devices/waiting", json={"code": asked["code"]}, headers=no_https).status_code
            == 409
        )
        body = {"code": asked["code"], "kind": "visitor"}
        assert client.post("/api/devices/approve", json=body, headers=no_https).status_code == 409

    def test_proxy_auth_is_refused_as_proxy_auth(self, client, proxy_mode):
        for path, body in (("/api/devices/ask", {"label": "x"}), ("/api/devices/poll", {"secret": "x" * 43})):
            res = client.post(path, json=body, headers=HTTPS)
            assert (res.status_code, res.json()["detail"]["code"]) == (409, UNDER_PROXY)

    def test_proxy_auth_refuses_the_admins_approval(self, client, proxy_mode):
        body = {"code": "ZZZZZZZZ", "kind": "visitor"}
        res = client.post("/api/devices/approve", json=body, headers=proxy_headers("admin") | HTTPS)
        assert res.status_code == 409

    def test_an_ask_another_admin_took_first_makes_no_station(self, client, admin, member, db):
        """The compare and set: this approval read the ask before another admin's removed it."""
        asked = _ask(client)
        row = stations.waiting(db, asked["code"])
        assert row is not None
        db.execute(delete(DeviceAsk).execution_options(synchronize_session=False))

        approver, joined = db.get(User, admin["user"]["id"]), db.get(User, member["user"]["id"])
        assert stations.approve(db, row, approver, joined, StationKind.STATION) is None
        assert db.query(Station).count() == 0


def _seen(db) -> datetime | None:
    db.expire_all()
    return db.scalar(select(Station.last_seen_at))


def _seen_ago(db, ago: timedelta) -> None:
    db.execute(update(Station).values(last_seen_at=now() - ago))
    db.commit()


class TestWhenADeviceWasLastSeen:
    def test_a_stations_accepted_request_stamps_it_and_lists_it_online(self, client, admin, member, db):
        headers = _join(client, admin, member)
        assert client.get("/auth/me", headers=headers).status_code == 200
        assert _seen(db) is not None
        listed = client.get("/api/stations", headers=admin["headers"]).json()[0]
        assert (listed["online"], listed["last_seen_at"] is not None) == (True, True)

    def test_a_request_within_the_minute_writes_nothing(self, client, admin, member, db):
        headers = _join(client, admin, member)
        _seen_ago(db, timedelta(seconds=30))
        before = _seen(db)
        assert client.get("/auth/me", headers=headers).status_code == 200
        assert _seen(db) == before

    def test_a_request_past_the_minute_moves_it(self, client, admin, member, db):
        headers = _join(client, admin, member)
        _seen_ago(db, timedelta(seconds=61))
        before = _seen(db)
        assert client.get("/auth/me", headers=headers).status_code == 200
        after = _seen(db)
        assert before is not None
        assert after is not None
        assert after > before

    def test_a_device_seen_three_minutes_ago_is_offline(self, client, admin, member, db):
        _join(client, admin, member)
        _seen_ago(db, timedelta(minutes=3))
        assert client.get("/api/stations", headers=admin["headers"]).json()[0]["online"] is False

    def test_the_list_says_when_the_server_judged_it(self, client, admin, member, db):
        _join(client, admin, member)
        _seen_ago(db, timedelta(minutes=3))
        listed = client.get("/api/stations", headers=admin["headers"]).json()[0]
        gap = datetime.fromisoformat(listed["judged_at"]) - datetime.fromisoformat(listed["last_seen_at"])
        assert timedelta(minutes=3) <= gap < timedelta(minutes=4)

    def test_a_token_refused_outside_its_scope_stamps_nothing(self, client, admin, member, db):
        headers = _join(client, admin, member)
        assert client.get("/api/stations", headers=headers).status_code == 401
        assert _seen(db) is None

    def test_a_lecterns_visit_stamps_it(self, client, admin, library, db):
        assert client.get(f"{VISIT_PREFIX}/books", headers=_join_lectern(client, admin)).status_code == 200
        assert _seen(db) is not None


def _tallied(db) -> dict[str, int]:
    """Each measure's month rows summed, whatever their detail."""
    rows = db.query(TallyMonth.measure, func.sum(TallyMonth.value)).group_by(TallyMonth.measure)
    return dict(rows.all())


class TestWhatADeviceCounts:
    """DEV2, DEV6 and DEV7: the tallies a device's stamps, joining and revocation write."""

    @staticmethod
    def _stale(db, monkeypatch) -> datetime:
        """Mark every station last seen ten minutes before a fixed now, and return that now."""
        stamp = now()
        db.execute(update(Station).values(last_seen_at=stamp - timedelta(minutes=10)))
        db.commit()
        monkeypatch.setattr(accounts, "now", lambda: stamp)
        return stamp

    def test_a_members_station_counts_the_online_window_by_the_month_alone(
        self, client, admin, member, db, monkeypatch
    ):
        headers = _join(client, admin, member)
        self._stale(db, monkeypatch)
        assert client.get("/auth/me", headers=headers).status_code == 200
        online = TallyMonth.measure == "device_online"
        rows = db.query(TallyMonth.detail, TallyMonth.value).filter(online).all()
        assert [tuple(row) for row in rows] == [("", 120)]
        assert db.query(TallyDay).filter(TallyDay.measure == "device_online").count() == 0

    def test_a_failing_count_leaves_the_request_answered_and_the_stamp_written(
        self, client, admin, member, db, monkeypatch
    ):
        def failing(*args, **kwargs) -> None:
            raise OperationalError("INSERT", {}, Exception("database is locked"))

        headers = _join(client, admin, member)
        stamp = self._stale(db, monkeypatch)
        monkeypatch.setattr(tallies, "count_seen", failing)
        assert client.get("/auth/me", headers=headers).status_code == 200
        db.expire_all()
        assert db.scalars(select(Station.last_seen_at)).one() == stamp

    def test_two_stamps_racing_past_the_same_stale_read_count_the_gap_once(
        self, client, admin, member, db, monkeypatch
    ):
        _join(client, admin, member)
        self._stale(db, monkeypatch)
        row = db.scalars(select(Station)).one()
        # Two requests that both read the stale stamp before either wrote.
        racers = [
            Station(id=row.id, kind=row.kind, enrolled_at=row.enrolled_at, last_seen_at=row.last_seen_at)
            for _ in range(2)
        ]
        db.expunge(row)
        for racer in racers:
            auth._mark_seen(db, racer)
        assert _tallied(db)["device_online"] == 120

    def test_joining_counts_a_device_joined(self, client, admin, member, db):
        _join(client, admin, member)
        assert _tallied(db)["device_joined"] == 1

    def test_revoking_a_device_twice_counts_it_revoked_once(self, client, admin, member, db):
        _join(client, admin, member)
        station = db.scalars(select(Station)).one()
        stations.revoke(db, station, None)
        stations.revoke(db, station, None)
        assert _tallied(db)["device_revoked"] == 1


class TestRenamingADevice:
    def test_an_admin_renames_a_joined_station(self, client, admin, member):
        _join(client, admin, member)
        station_id = client.get("/api/stations", headers=admin["headers"]).json()[0]["id"]
        body = {"label": "Entry desk"}
        res = client.patch(f"/api/stations/{station_id}", json=body, headers=admin["headers"])
        assert (res.status_code, res.json()["label"]) == (200, "Entry desk")
        assert client.get("/api/stations", headers=admin["headers"]).json()[0]["label"] == "Entry desk"

    def test_a_rename_is_logged_without_either_label(self, client, admin, member):
        """An admin types a label, and one may name a person."""
        _join(client, admin, member)
        listed = client.get("/api/stations", headers=admin["headers"]).json()[0]
        with rendered_records() as records:
            res = client.patch(
                f"/api/stations/{listed['id']}", json={"label": "Anna Kern"}, headers=admin["headers"]
            )

        written = json.dumps(records)
        assert res.status_code == 200
        assert ("Anna Kern" in written, listed["label"] in written) == (False, False)
        assert [r["station_id"] for r in records if r.get("event") == "station.renamed"] == [listed["id"]]

    def test_a_member_may_not_rename_one(self, client, admin, member):
        station_id = _show(client, admin, member)["station"]["id"]
        res = client.patch(f"/api/stations/{station_id}", json={"label": "Mine"}, headers=member["headers"])
        assert res.status_code == 403

    def test_a_revoked_one_is_404(self, client, admin, member):
        station_id = _show(client, admin, member)["station"]["id"]
        client.delete(f"/api/stations/{station_id}", headers=admin["headers"])
        res = client.patch(f"/api/stations/{station_id}", json={"label": "Back"}, headers=admin["headers"])
        assert res.status_code == 404

    def test_a_name_of_only_spaces_is_refused(self, client, admin, member):
        station_id = _show(client, admin, member)["station"]["id"]
        res = client.patch(f"/api/stations/{station_id}", json={"label": "   "}, headers=admin["headers"])
        assert res.status_code == 422


class TestWhatAStationReports:
    def test_it_is_listed_with_the_servers_clock_on_the_wedge_input(self, client, admin, member):
        headers = _join(client, admin, member)
        body = {"browser": "Chromium 131", "cameras": 2, "wedge_input": True}
        assert client.post("/api/stations/report", json=body, headers=headers).status_code == 204
        listed = client.get("/api/stations", headers=admin["headers"]).json()[0]
        assert (listed["reported_browser"], listed["reported_cameras"]) == ("Chromium 131", 2)
        assert listed["wedge_seen_at"] is not None
        assert listed["reported_at"] is not None

    def test_a_report_without_wedge_input_keeps_when_it_was_last_seen(self, client, admin, member):
        headers = _join(client, admin, member)
        client.post("/api/stations/report", json={"wedge_input": True}, headers=headers)
        first = client.get("/api/stations", headers=admin["headers"]).json()[0]["wedge_seen_at"]
        client.post("/api/stations/report", json={"cameras": 0}, headers=headers)
        assert client.get("/api/stations", headers=admin["headers"]).json()[0]["wedge_seen_at"] == first

    def test_its_usb_printers_are_listed_as_the_last_report_names_them(self, client, admin, member):
        headers = _join(client, admin, member)
        granted = [{"vendor_id": 0x04B8, "product_id": 0x0202, "name": "TM-T88V"}]

        def listed():
            return client.get("/api/stations", headers=admin["headers"]).json()[0]["reported_usb_printers"]

        client.post("/api/stations/report", json={"usb_printers": granted}, headers=headers)
        assert listed() == granted
        client.post("/api/stations/report", json={}, headers=headers)
        assert listed() is None

    def test_a_usb_name_with_a_lone_surrogate_is_refused_not_failed(self, client, admin, member):
        # The browser replaces it before sending (`lib/station.ts`), so this is a client that does not.
        headers = _join(client, admin, member)
        body = b'{"usb_printers": [{"vendor_id": 1, "product_id": 1, "name": "\\ud800x"}]}'

        sent = {**headers, "Content-Type": "application/json"}
        res = client.post("/api/stations/report", content=body, headers=sent)

        assert res.status_code == 422

    @pytest.mark.parametrize(
        ("said", "listed"),
        [("TM\x07-T88\n", "TM-T88"), ("  \t ", None)],
        ids=["control characters removed", "a blank name is none"],
    )
    def test_a_usb_name_is_tidied_as_a_browsers_is(self, client, admin, member, said, listed):
        headers = _join(client, admin, member)
        body = {"usb_printers": [{"vendor_id": 1, "product_id": 1, "name": said}]}
        client.post("/api/stations/report", json=body, headers=headers)
        shown = client.get("/api/stations", headers=admin["headers"]).json()[0]["reported_usb_printers"]
        assert shown == [{"vendor_id": 1, "product_id": 1, "name": listed}]

    def test_a_stored_list_past_a_later_bound_reads_as_not_said_rather_than_failing_the_list(
        self, client, admin, member, db
    ):
        _join(client, admin, member)
        stored = json.dumps([{"vendor_id": 1, "product_id": n, "name": "x" * 200} for n in range(20)])
        db.execute(update(Station).values(reported_usb_printers=stored))
        db.commit()

        res = client.get("/api/stations", headers=admin["headers"])

        assert res.status_code == 200
        assert res.json()[0]["reported_usb_printers"] is None

    @pytest.mark.parametrize(
        "body",
        [
            {"cameras": 17},
            {"cameras": -1},
            {"browser": "x" * 81},
            {"usb_printers": [{"vendor_id": 1, "product_id": n} for n in range(9)]},
            {"usb_printers": [{"vendor_id": 0x10000, "product_id": 1}]},
            {"usb_printers": [{"vendor_id": 1, "product_id": 1, "name": "x" * 81}]},
        ],
        ids=[
            "too many cameras",
            "fewer than none",
            "a browser past its bound",
            "more usb printers than a desk holds",
            "a vendor id past 16 bits",
            "a usb name past its bound",
        ],
    )
    def test_a_report_past_its_bounds_is_refused(self, client, admin, member, body):
        headers = _join(client, admin, member)
        assert client.post("/api/stations/report", json=body, headers=headers).status_code == 422

    def test_a_session_cannot_report(self, client, admin):
        assert client.post("/api/stations/report", json={}, headers=admin["headers"]).status_code == 409

    def test_a_lecterns_token_cannot_report(self, client, admin, library):
        headers = _join_lectern(client, admin)
        assert client.post("/api/stations/report", json={}, headers=headers).status_code == 401


def _a_station_id(client, admin, member) -> int:
    return _show(client, admin, member)["station"]["id"]


def _declare(client, admin, station_id, **body):
    return client.post(f"/api/stations/{station_id}/printers", json=body, headers=admin["headers"])


class TestDeclaringAPrinter:
    def test_a_printer_loaded_with_paper_is_listed_on_its_station(self, client, admin, member):
        station_id = _a_station_id(client, admin, member)
        res = _declare(client, admin, station_id, name="Entry desk laser", paper="a4")
        assert res.status_code == 201
        assert [(p["name"], p["paper"], p["stock"]) for p in res.json()["printers"]] == [
            ("Entry desk laser", "a4", None)
        ]

    def test_a_printer_loaded_with_a_built_in_stock_is_accepted(self, client, admin, member):
        stock = next(iter(labels.STOCKS))
        res = _declare(client, admin, _a_station_id(client, admin, member), name="Labels", stock=stock)
        assert res.json()["printers"][0]["stock"] == stock

    def test_a_stock_the_library_does_not_have_is_refused(self, client, admin, member):
        station_id = _a_station_id(client, admin, member)
        res = _declare(client, admin, station_id, name="Labels", stock="No such sheet")
        assert res.status_code == 400

    @pytest.mark.parametrize(
        "loaded", [{}, {"paper": "a4", "stock": "x"}], ids=["neither paper nor stock", "both"]
    )
    def test_a_printer_loaded_with_neither_or_both_is_refused(self, client, admin, member, loaded):
        res = _declare(client, admin, _a_station_id(client, admin, member), name="Laser", **loaded)
        assert res.status_code == 422

    def test_a_lectern_carries_no_printer(self, client, admin, library):
        lectern_id = _show_lectern(client, admin)["station"]["id"]
        assert _declare(client, admin, lectern_id, name="Hall", paper="a4").status_code == 409

    def test_a_second_printer_of_the_same_name_is_refused(self, client, admin, member):
        station_id = _a_station_id(client, admin, member)
        _declare(client, admin, station_id, name="Laser", paper="a4")
        assert _declare(client, admin, station_id, name="Laser", paper="a5").status_code == 409

    def test_a_station_past_its_printers_is_refused(self, client, admin, member):
        station_id = _a_station_id(client, admin, member)
        for n in range(stations.PRINTERS_PER_STATION):
            assert _declare(client, admin, station_id, name=f"Printer {n}", paper="a4").status_code == 201
        assert _declare(client, admin, station_id, name="One more", paper="a4").status_code == 409

    def test_a_member_may_not_declare_one(self, client, admin, member):
        res = client.post(
            f"/api/stations/{_a_station_id(client, admin, member)}/printers",
            json={"name": "Laser", "paper": "a4"},
            headers=member["headers"],
        )
        assert res.status_code == 403

    def test_a_removed_printer_leaves_its_station(self, client, admin, member):
        station_id = _a_station_id(client, admin, member)
        printer_id = _declare(client, admin, station_id, name="Laser", paper="a4").json()["printers"][0]["id"]
        url = f"/api/stations/{station_id}/printers/{printer_id}"
        assert client.delete(url, headers=admin["headers"]).status_code == 204
        assert client.get("/api/stations", headers=admin["headers"]).json()[0]["printers"] == []

    def test_a_printer_named_through_another_station_is_404(self, client, admin, member):
        first = _a_station_id(client, admin, member)
        second = _a_station_id(client, admin, member)
        printer_id = _declare(client, admin, first, name="Laser", paper="a4").json()["printers"][0]["id"]
        url = f"/api/stations/{second}/printers/{printer_id}"
        assert client.delete(url, headers=admin["headers"]).status_code == 404

    def test_a_deleted_station_takes_its_printers(self, client, admin, member, db):
        station_id = _a_station_id(client, admin, member)
        _declare(client, admin, station_id, name="Laser", paper="a4")
        db.execute(delete(Station))
        db.commit()
        assert db.scalar(select(func.count()).select_from(Printer)) == 0

    def test_a_name_taken_between_the_check_and_the_commit_is_still_name_taken(
        self, client, admin, member, db, monkeypatch
    ):
        station = db.get(Station, _a_station_id(client, admin, member))
        db.add(Printer(station_id=station.id, name="Laser", paper=PaperSize.A4))
        db.commit()
        checked = stations._refuse_a_printer
        asked: list[tuple[object, ...]] = []

        def blind_first(*args):
            """The race: the first check runs before the other printer was written."""
            asked.append(args)
            return None if len(asked) == 1 else checked(*args)

        monkeypatch.setattr(stations, "_refuse_a_printer", blind_first)
        assert stations.declare_printer(db, station, "Laser", PaperSize.A5, None) == "name_taken"

    def test_a_commit_refused_for_another_reason_is_raised_not_called_a_name_clash(
        self, client, admin, member, db
    ):
        station = db.get(Station, _a_station_id(client, admin, member))
        with pytest.raises(IntegrityError):
            stations.declare_printer(db, station, "Laser", None, None)


MARK = "zqmark"


def _shown(db, member: User, admin: User) -> tuple[Station, str]:
    return stations.open_enrolment(db, member, admin, f"{MARK} shelf")


def _asked(db) -> DeviceAsk:
    asked = stations.ask(db, StationKind.STATION, f"{MARK} shelf", "192.0.2.7")
    assert asked is not None
    return asked[0]


def _show_a_code(db, member: User, admin: User) -> None:
    _shown(db, member, admin)


def _redeem_the_code(db, member: User, admin: User) -> None:
    stations.redeem(db, _shown(db, member, admin)[1], StationKind.STATION)


def _revoke(db, member: User, admin: User) -> None:
    stations.revoke(db, _shown(db, member, admin)[0], admin)


def _ask_to_join(db, member: User, admin: User) -> None:
    _asked(db)


def _approve_the_ask(db, member: User, admin: User) -> None:
    stations.approve(db, _asked(db), admin, member, StationKind.STATION)


def _rename(db, member: User, admin: User) -> None:
    stations.rename(db, _shown(db, member, admin)[0], f"{MARK} desk", admin)


_EVERY_STATION_LINE: list[tuple[str, Callable[[object, User, User], None]]] = [
    ("station_code.shown", _show_a_code),
    ("station.joined", _redeem_the_code),
    ("station.revoked", _revoke),
    ("station.asked", _ask_to_join),
    ("station.approved", _approve_the_ask),
    ("station.renamed", _rename),
]


class TestNoStationRecordNamesAPerson:
    """Every line this module writes names accounts and devices by id, never by a username or a label.

    A label is typed by an admin or a device and may name a person. Read off the JSON
    rendering, so the message, every field and any exception text are seen.
    """

    @pytest.mark.parametrize(
        ("event", "drive"),
        _EVERY_STATION_LINE,
        ids=["code-shown", "joined", "revoked", "asked", "approved", "renamed"],
    )
    def test_the_record_carries_neither_username_nor_the_label(self, db, password_hash, event, drive):
        member = User(username=f"{MARK}-member", password_hash=password_hash)
        admin = User(username=f"{MARK}-admin", password_hash=password_hash, is_admin=True)
        db.add_all([member, admin])
        db.commit()

        with rendered_records() as records:
            drive(db, member, admin)

        naming = [record for record in records if MARK in json.dumps(record).lower()]
        assert (event in [record.get("event") for record in records], naming) == (True, [])
