"""Tests for routers/patron.py: a patron joining with the desk's invite, signing in, and a session's reach."""

import dataclasses
import json
import re
from datetime import date, datetime, time, timedelta
from typing import Any, get_args

import pytest
from fastapi import BackgroundTasks
from fastapi.routing import APIRoute, iter_route_contexts
from pydantic import BaseModel
from sqlalchemy import event, func, select, update

import auth_backends
import circulation
import fees
import folding
import lending
import mailer
import main
import notifications
import patron_access
import ratelimit
import routers.auth
import routers.patron
import settings_store
from accounts import now
from auth import LECTERN_HEADER, create_cover_token
from database import engine, hold_book_ceilings
from enums import (
    BookFormat,
    CollectionAccess,
    FeePer,
    HoldSource,
    HoldState,
    LendingWillingness,
    OwnershipStatus,
    PatronBlockKind,
    PaymentMethod,
    PickupSource,
    PickupState,
    ReplacementSource,
    SettingKey,
    SuggestionState,
)
from models import (
    Book,
    CirculationMonth,
    Collection,
    Fee,
    Hold,
    Loan,
    Patron,
    PatronAccount,
    PatronBlock,
    PatronCategory,
    PatronListEntry,
    PatronMessage,
    PatronSession,
    Pickup,
    PurchaseSuggestion,
    RecordReport,
    RecordSet,
    Station,
    TallyMonth,
    User,
)
from ratelimit import RateLimit, SlidingWindowLimiter
from schemas.fees import FeeTermsIn
from tests.helpers import a_minute_ago, a_pickup, a_private_copy_of, licensed, proxy_headers, rendered_records

JOIN = "/api/patron/join"
HTTPS = {"X-Forwarded-Proto": "https"}
GOOD = "lantern-oak-river"


@pytest.fixture
def library(db) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")


@pytest.fixture
def invite(client, admin, db, library) -> str:
    """A live invite for a patron with card C1, printed on a slip."""
    patron = Patron(card_number="C1", surname="Anna Kern")
    db.add(patron)
    db.commit()
    res = client.post(
        f"/api/patrons/{patron.id}/invite", json={"delivery": "slip"}, headers=admin["headers"] | HTTPS
    )
    assert res.status_code == 201, res.text
    return res.json()["invite_code"]


def _join(client, code, username="anna.k", password=GOOD, again=None, headers=HTTPS):
    body = {"code": code, "username": username, "password": password, "password_again": again or password}
    return client.post(JOIN, json=body, headers=headers)


class TestJoining:
    def test_a_live_invite_opens_an_account_under_the_name_lower_cased(self, client, invite):
        res = _join(client, invite, username=" Anna.K ")

        assert res.status_code == 201, res.text
        assert res.json() == {"username": "anna.k"}

    def test_a_bad_code_is_a_403(self, client, invite):
        assert _join(client, "AAAA-BBBB-CCCC").status_code == 403

    def test_a_name_taken_is_a_409_only_beside_a_valid_code(self, client, admin, db, invite):
        _join(client, invite)
        other = Patron(card_number="C2", surname="Ben Roe")
        db.add(other)
        db.commit()
        second = client.post(
            f"/api/patrons/{other.id}/invite", json={"delivery": "slip"}, headers=admin["headers"] | HTTPS
        ).json()["invite_code"]

        assert _join(client, "AAAA-BBBB-CCCC").status_code == 403
        assert _join(client, second).status_code == 409

    @pytest.mark.parametrize(
        ("password", "status"),
        [("short1", 422), ("password1", 400), ("anna.k12", 201), ("c1c1c1c1", 201)],
    )
    def test_a_too_short_and_a_common_password_are_refused(self, client, invite, password, status):
        assert _join(client, invite, password=password).status_code == status

    def test_the_username_is_refused_as_a_password(self, client, invite):
        assert _join(client, invite, username="annakern", password="AnnaKern").status_code == 400

    def test_the_card_number_is_refused_as_a_password(self, client, db, admin, library):
        patron = Patron(card_number="LIB2026X", surname="Cleo Wu")
        db.add(patron)
        db.commit()
        code = client.post(
            f"/api/patrons/{patron.id}/invite", json={"delivery": "slip"}, headers=admin["headers"] | HTTPS
        ).json()["invite_code"]

        res = _join(client, code, password="lib2026x")

        assert res.status_code == 400
        assert res.json()["detail"]["code"] == "is_card_number"

    def test_two_passwords_that_differ_are_a_422(self, client, invite):
        assert _join(client, invite, again="lantern-oak-rivers").status_code == 422

    def test_the_three_hundred_and_first_refused_code_in_an_hour_is_limited(self, client, library):
        codes = [_join(client, f"AAAA-BBBB-{index:04d}").status_code for index in range(301)]
        assert codes == [403] * 300 + [429]

    def test_a_join_and_a_refused_password_spend_nothing_of_the_ceiling(
        self, client, admin, db, invite, monkeypatch
    ):
        two = SlidingWindowLimiter(RateLimit(max_attempts=2, window_seconds=3600))
        monkeypatch.setattr(routers.patron, "patron_code_limiter", two)
        other = Patron(card_number="C2", surname="Ben Roe")
        db.add(other)
        db.commit()
        second = client.post(
            f"/api/patrons/{other.id}/invite", json={"delivery": "slip"}, headers=admin["headers"] | HTTPS
        ).json()["invite_code"]

        answers = [
            _join(client, invite, password="password1").status_code,
            _join(client, invite).status_code,
            _join(client, second, username="benroe12", password="benroe12").status_code,
            _join(client, "AAAA-BBBB-CCCC").status_code,
            _join(client, "AAAA-BBBB-CCCC").status_code,
            _join(client, "AAAA-BBBB-CCCC").status_code,
        ]

        assert answers == [400, 201, 400, 403, 403, 429]


class TestOffIsNotFound:
    def test_outside_library_mode(self, client, invite, db):
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        assert _join(client, invite).status_code == 404

    def test_over_plain_http(self, client, invite):
        assert _join(client, invite, headers={}).status_code == 404

    def test_under_proxy_auth(self, client, library, proxy_mode):
        assert _join(client, "AAAA-BBBB-CCCC", headers=proxy_headers("someone") | HTTPS).status_code == 404


SIGN_IN = "/api/patron/sign-in"
ME = "/api/patron/me"


@pytest.fixture
def joined(client, invite, db) -> int:
    """`anna.k` joined with `GOOD`; the patron's id."""
    assert _join(client, invite).status_code == 201
    return db.scalars(select(PatronAccount.patron_id)).one()


@pytest.fixture
def cheap(monkeypatch) -> None:
    """bcrypt replaced by an equality, for the arms that count fifty guesses."""
    monkeypatch.setattr(patron_access, "verify_password", lambda plain, _hash: plain == GOOD)
    monkeypatch.setattr(patron_access, "spend_a_comparison", lambda _plain: None)


@pytest.fixture
def clock(monkeypatch) -> list[datetime]:
    """The routes' clock, held in a list so an arm can move it on."""
    moment = [now()]
    monkeypatch.setattr(routers.patron, "now", lambda: moment[0])
    return moment


def _sign_in(client, username="anna.k", password=GOOD):
    return client.post(SIGN_IN, json={"username": username, "password": password}, headers=HTTPS)


def _session(client, username="anna.k", password=GOOD) -> dict[str, str]:
    res = _sign_in(client, username, password)
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"} | HTTPS


def _forget_the_process_limiter() -> None:
    """What a restart does to the in process counts."""
    for limiter in vars(ratelimit).values():
        if isinstance(limiter, SlidingWindowLimiter):
            limiter.reset()


def _session_routes() -> list[tuple[str, str]]:
    return [
        (method, route.path)
        for route in routers.patron.session_router.routes
        if isinstance(route, APIRoute)
        for method in route.methods or ()
    ]


class TestSigningIn:
    def test_a_patron_session_names_no_member_and_nothing_the_patron_typed_or_is_called(self, client, joined):
        """A patron is not a member, so nothing is bound (owner, Q284)."""
        with rendered_records() as records:
            client.get(ME, headers=_session(client))

        written = json.dumps(records)
        assert [record for record in records if "member_id" in record] == []
        assert ("anna.k" in written, "Kern" in written, GOOD in written) == (False, False, False)

    def test_a_joined_patron_reads_their_first_name_and_nothing_of_their_contact(self, client, joined):
        res = client.get(ME, headers=_session(client))

        assert res.status_code == 200
        assert res.json()["first_name"] == "Anna"
        assert set(res.json()) == {
            "first_name",
            "surname",
            "given_names",
            "card_last_four",
            "password_set_at",
            "password_set_via",
            "valid_until",
        }

    def test_an_unknown_name_a_wrong_password_and_an_invited_patron_get_one_answer(
        self, client, admin, db, joined
    ):
        waiting = Patron(card_number="C2", surname="Roe", given_names="Ben")
        db.add(waiting)
        db.commit()
        invited = client.post(
            f"/api/patrons/{waiting.id}/invite", json={"delivery": "slip"}, headers=admin["headers"] | HTTPS
        )
        assert invited.status_code == 201

        answers = {
            (res.status_code, res.content)
            for res in (
                _sign_in(client, "nobody.here"),
                _sign_in(client, password="wrong-guess"),
                _sign_in(client, "ben.roe"),
            )
        }

        assert len(answers) == 1
        assert answers.pop()[0] == 401

    @pytest.mark.usefixtures("cheap")
    def test_ten_wrong_rest_a_known_and_an_unknown_name_alike_across_a_restart(self, client, joined):
        for name in ("anna.k", "nobody.here"):
            for _ in range(10):
                _sign_in(client, name, "wrong-guess")
        _forget_the_process_limiter()

        known, unknown = _sign_in(client), _sign_in(client, "nobody.here")

        assert (known.status_code, known.content) == (429, unknown.content)

    @pytest.mark.usefixtures("cheap")
    def test_fifty_wrong_hold_a_known_and_an_unknown_name_alike_across_a_restart(self, client, joined, clock):
        for _ in range(5):
            for name in ("anna.k", "nobody.here"):
                for _ in range(10):
                    _sign_in(client, name, "wrong-guess")
            clock[0] += timedelta(minutes=16)
            _forget_the_process_limiter()

        known, unknown = _sign_in(client), _sign_in(client, "nobody.here")

        assert (known.status_code, known.content) == (429, unknown.content)
        assert known.content != _rested_body(client)

    @pytest.mark.usefixtures("cheap", "library")
    def test_one_address_spraying_names_is_refused_past_its_failures(self, client, monkeypatch):
        two = SlidingWindowLimiter(RateLimit(max_attempts=2, window_seconds=3600))
        monkeypatch.setattr(routers.patron, "patron_sign_in_failure_limiter", two)

        codes = [_sign_in(client, f"name{index}", "x").status_code for index in range(3)]

        assert codes == [401, 401, 429]

    @pytest.mark.usefixtures("cheap")
    def test_sign_ins_that_succeed_spend_nothing_of_the_address(self, client, joined, monkeypatch):
        two = SlidingWindowLimiter(RateLimit(max_attempts=2, window_seconds=3600))
        monkeypatch.setattr(routers.patron, "patron_sign_in_failure_limiter", two)

        codes = [_sign_in(client).status_code for _ in range(3)]
        codes += [_sign_in(client, f"name{index}", "x").status_code for index in range(3)]

        assert codes == [200, 200, 200, 401, 401, 429]

    @pytest.mark.usefixtures("cheap", "library")
    def test_the_hundredth_failure_in_an_hour_pages_the_admins_once(self, client, monkeypatch):
        pages = []

        monkeypatch.setattr(
            notifications, "page_admins_off_the_request", lambda subject, _text: pages.append(subject)
        )
        for index in range(101):
            _sign_in(client, f"name{index}", "x")

        assert len(pages) == 1

    @pytest.mark.usefixtures("cheap", "library")
    @pytest.mark.parametrize(
        ("locale", "subject", "opening"),
        [
            ("en", "Patron sign in: many failures", "At least "),
            ("de", "Anmeldung von Benutzer:innen: viele Fehlversuche", "Mindestens "),
        ],
    )
    def test_the_page_is_in_the_default_language_with_its_numbers_filled(
        self, client, db, monkeypatch, locale, subject, opening
    ):
        settings_store.set_value(db, SettingKey.DEFAULT_LOCALE, locale)
        pages = []
        monkeypatch.setattr(
            notifications, "page_admins_off_the_request", lambda subject, text: pages.append((subject, text))
        )
        for index in range(101):
            _sign_in(client, f"name{index}", "x")

        [(sent_subject, text)] = pages
        assert (sent_subject, text.startswith(f"{opening}{patron_access.PAGE_AFTER} ")) == (subject, True)
        assert (str(patron_access.HOLD_AFTER) in text, "{" in text) == (True, False)

    @pytest.mark.parametrize("mode", ["ldap_mode", "proxy_mode"])
    def test_a_directory_mode_never_reaches_the_member_backends(
        self, client, joined, mode, request, monkeypatch
    ):
        def refuse(*_args):
            raise AssertionError("auth_backends.authenticate was reached for a patron")

        request.getfixturevalue(mode)
        monkeypatch.setattr(auth_backends, "authenticate", refuse)
        monkeypatch.setattr(routers.auth, "authenticate", refuse)

        headers = proxy_headers("someone") | HTTPS if mode == "proxy_mode" else HTTPS
        res = client.post(SIGN_IN, json={"username": "anna.k", "password": GOOD}, headers=headers)

        assert res.status_code == (200 if mode == "ldap_mode" else 404)

    def test_a_patron_the_lifecycle_locked_is_told_so_only_after_the_right_password(self, client, db, joined):
        """Ticket 875: the wrong password is answered as for anybody, so the lock is no roster."""
        db.get(Patron, joined).locked_at = now()
        db.commit()

        wrong, right = _sign_in(client, password="wrong-guess"), _sign_in(client)

        assert (wrong.status_code, right.status_code) == (401, 403)


def _rested_body(client) -> bytes:
    """What a resting name is told, read off a fresh unknown name."""
    for _ in range(10):
        _sign_in(client, "fresh.name", "wrong-guess")
    _forget_the_process_limiter()
    return _sign_in(client, "fresh.name").content


class TestEndingASession:
    def test_sign_out_ends_it_at_once(self, client, joined):
        headers = _session(client)

        assert client.post("/api/patron/sign-out", headers=headers).status_code == 204
        assert client.get(ME, headers=headers).status_code == 401

    def test_a_password_change_ends_another_live_session(self, client, joined):
        this, other = _session(client), _session(client)
        body = {"old_password": GOOD, "password": "a-new-long-one", "password_again": "a-new-long-one"}

        assert client.post("/api/patron/password", json=body, headers=this).status_code == 204
        assert client.get(ME, headers=other).status_code == 401
        assert client.get(ME, headers=this).status_code == 200

    @pytest.mark.parametrize(
        ("old", "new", "code"),
        [
            pytest.param("wrong-guess", "a-new-long-one", "wrong_password", id="a wrong old password"),
            pytest.param(GOOD, "password1", "too_common", id="a common new password"),
        ],
    )
    def test_a_refused_password_change_is_a_400_with_its_code_and_ends_nothing(
        self, client, joined, old, new, code
    ):
        this = _session(client)
        body = {"old_password": old, "password": new, "password_again": new}

        res = client.post("/api/patron/password", json=body, headers=this)

        assert (res.status_code, res.json()["detail"]["code"]) == (400, code)
        assert client.get(ME, headers=this).status_code == 200

    @pytest.mark.usefixtures("cheap")
    def test_a_password_change_under_a_resting_name_is_a_429(self, client, joined):
        this = _session(client)
        for _ in range(10):
            _sign_in(client, "anna.k", "wrong-guess")
        _forget_the_process_limiter()
        body = {"old_password": GOOD, "password": "a-new-long-one", "password_again": "a-new-long-one"}

        res = client.post("/api/patron/password", json=body, headers=this)

        assert (res.status_code, res.content) == (429, _rested_body(client))

    def test_the_desk_closing_the_account_ends_it(self, client, admin, joined):
        headers = _session(client)

        closed = client.delete(f"/api/patrons/{joined}/account", headers=admin["headers"] | HTTPS)

        assert closed.status_code == 204
        assert client.get(ME, headers=headers).status_code == 401

    def test_a_restore_ends_it(self, client, db, joined):
        headers = _session(client)

        settings_store.bump_token_epoch(db)
        db.commit()

        assert client.get(ME, headers=headers).status_code == 401

    def test_erasing_the_patron_ends_it(self, client, admin, joined):
        headers = _session(client)

        assert client.delete(f"/api/patrons/{joined}", headers=admin["headers"] | HTTPS).status_code == 204
        assert client.get(ME, headers=headers).status_code == 401


class TestThePatronTokensReach:
    def test_every_route_outside_the_patron_routes_answers_it_as_it_answers_nobody(self, client, joined):
        headers = _session(client)
        admitted, swept = [], 0
        for context in iter_route_contexts(main.app.routes):
            route = context.original_route
            if not isinstance(route, APIRoute):
                continue
            path_format = context.path_format or route.path_format
            if path_format.startswith("/api/patron/"):
                continue
            path = re.sub(r"\{\w+\}", "1", path_format.replace("{ext}", "jpg"))
            for method in context.methods or route.methods or ():
                swept += 1
                anonymous = client.request(method, path, headers=HTTPS).status_code
                if client.request(method, path, headers=headers).status_code != anonymous:
                    admitted.append((method, path_format))

        assert admitted == []
        assert swept > 100

    def test_its_subject_names_no_member_even_where_a_member_has_that_id(self, client, db, joined):
        headers = _session(client)
        account_id = db.scalars(select(PatronAccount.id)).one()
        assert db.get(User, account_id) is not None

        assert client.get("/auth/me", headers=headers).status_code == 401

    @pytest.mark.parametrize("kind", ["none", "member", "station", "visitor", "cover"])
    def test_every_other_token_is_refused_by_every_session_route(
        self, client, admin, member, db, joined, kind
    ):
        headers = _other_token(client, admin, member, db, kind) | HTTPS
        routes = _session_routes()

        answers = {client.request(method, path, headers=headers).status_code for method, path in routes}

        assert answers == {401}
        assert len(routes) >= 3


def _other_token(client, admin, member, db, kind) -> dict[str, str]:
    """A token of `kind`, minted the way its own door mints it; none at all for `none`."""
    if kind == "none":
        return {}
    user = db.get(User, member["user"]["id"])
    if kind == "member":
        return member["headers"]
    if kind == "cover":
        return {"Authorization": f"Bearer {create_cover_token(db, user.id, user.username)}"}
    station = {"user_id": user.id, "label": "Shelf"}
    body = station if kind == "station" else {"kind": "visitor", "label": "Room"}
    secret = client.post("/api/stations", json=body, headers=admin["headers"] | HTTPS).json()["secret"]
    door = "/api/stations/redeem" if kind == "station" else "/api/visitor-devices/redeem"
    token = client.post(door, json={"secret": secret}, headers=HTTPS).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _lectern_token(client, admin, label="Room") -> str:
    """A joined Lectern's own token, minted through its door."""
    body = {"kind": "visitor", "label": label}
    secret = client.post("/api/stations", json=body, headers=admin["headers"] | HTTPS).json()["secret"]
    res = client.post("/api/visitor-devices/redeem", json={"secret": secret}, headers=HTTPS)
    assert res.status_code == 200, res.text
    return res.json()["access_token"]


def _at(lectern: str) -> dict[str, str]:
    return {LECTERN_HEADER: lectern} | HTTPS


def _sign_in_at(client, lectern, username="anna.k", password=GOOD):
    return client.post(SIGN_IN, json={"username": username, "password": password}, headers=_at(lectern))


def _bearer(res) -> dict[str, str]:
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


class TestAtALectern:
    def test_a_session_opened_at_a_lectern_reads_the_card_beside_its_token(self, client, admin, joined):
        hall = _lectern_token(client, admin)

        res = client.get(ME, headers=_bearer(_sign_in_at(client, hall)) | _at(hall))

        assert (res.status_code, res.json()["first_name"]) == (200, "Anna")

    @pytest.mark.parametrize("beside", ["none", "another"])
    def test_its_token_is_refused_by_every_session_route_without_that_lecterns_own(
        self, client, admin, joined, beside
    ):
        hall = _lectern_token(client, admin)
        token = _bearer(_sign_in_at(client, hall))
        headers = token | (HTTPS if beside == "none" else _at(_lectern_token(client, admin, "Stacks")))

        answers = {
            client.request(method, path, headers=headers).status_code for method, path in _session_routes()
        }

        assert answers == {401}

    def test_revoking_the_lectern_ends_it(self, client, admin, db, joined):
        hall = _lectern_token(client, admin)
        token = _bearer(_sign_in_at(client, hall))
        station_id = db.scalars(select(Station.id).where(Station.label == "Room")).one()

        assert (
            client.delete(f"/api/stations/{station_id}", headers=admin["headers"] | HTTPS).status_code == 204
        )
        assert client.get(ME, headers=token | _at(hall)).status_code == 401

    def test_a_sign_in_beside_a_token_naming_no_live_lectern_opens_nothing(self, client, admin, db, joined):
        hall = _lectern_token(client, admin)
        station_id = db.scalars(select(Station.id).where(Station.label == "Room")).one()
        client.delete(f"/api/stations/{station_id}", headers=admin["headers"] | HTTPS)

        refused = {_sign_in_at(client, hall).status_code, _sign_in_at(client, "not-a-token").status_code}

        assert refused == {401}
        assert db.scalars(select(PatronSession)).all() == []

    def test_a_sign_in_beside_a_dead_lectern_token_spends_nothing_of_the_names_minute(self, client, joined):
        for _ in range(ratelimit.LOGIN_LIMIT.max_attempts):
            assert _sign_in_at(client, "not-a-token").status_code == 401

        home = client.post(SIGN_IN, json={"username": "anna.k", "password": GOOD}, headers=HTTPS)

        assert home.status_code == 200

    def test_its_token_lapses_fifteen_minutes_after_the_sign_in(self, client, admin, joined, clock):
        hall = _lectern_token(client, admin)
        headers = _bearer(_sign_in_at(client, hall)) | _at(hall)
        assert client.get(ME, headers=headers).status_code == 200

        clock[0] += timedelta(minutes=15)

        assert client.get(ME, headers=headers).status_code == 401

    @pytest.mark.usefixtures("cheap")
    def test_the_twentieth_failure_in_an_hour_rests_its_sign_in_across_a_restart(self, client, admin, joined):
        hall = _lectern_token(client, admin)
        for index in range(patron_access.LECTERN_REST_AFTER):
            _sign_in_at(client, hall, f"name{index}", "x")
        _forget_the_process_limiter()

        assert _sign_in_at(client, hall).status_code == 429
        assert _sign_in_at(client, _lectern_token(client, admin, "Stacks")).status_code == 200


FORGOT = "/api/patron/reset/request"
RESET = "/api/patron/reset"
NEW = "a-new-long-one"


@pytest.fixture
def mail(db, monkeypatch) -> list[tuple[Any, str, str]]:
    """A mail server set, and every send recorded rather than made."""
    settings_store.set_value(db, SettingKey.MAIL_SERVER, "smtp.example.org")
    settings_store.set_value(db, SettingKey.MAIL_DEFAULT_SENDER, "library@example.org")
    sent: list[tuple[Any, str, str]] = []
    monkeypatch.setattr(mailer, "send", lambda config, subject, body: sent.append((config, subject, body)))
    return sent


@pytest.fixture
def family(client, admin, db, joined) -> None:
    """`anna.k` and `ben.r` share one address; `cara.m` has none on her record."""
    db.get(Patron, joined).email = "family@example.org"
    db.commit()
    for card, name, email, username in (
        ("C2", "Ben Roe", "Family@Example.org", "ben.r"),
        ("C3", "Cara May", None, "cara.m"),
    ):
        patron = Patron(card_number=card, surname=name, email=email)
        db.add(patron)
        db.commit()
        code = client.post(
            f"/api/patrons/{patron.id}/invite", json={"delivery": "slip"}, headers=admin["headers"] | HTTPS
        ).json()["invite_code"]
        assert _join(client, code, username=username).status_code == 201


def _forgot(client, name):
    return client.post(FORGOT, json={"name": name}, headers=HTTPS)


def _code_in(body: str) -> str:
    return body.split("Your reset code is: ")[1].split()[0]


def _reset(client, code, password=NEW):
    body = {"code": code, "password": password, "password_again": password}
    return client.post(RESET, json=body, headers=HTTPS)


def _desk_slip(client, admin, patron_id) -> str:
    headers = admin["headers"] | HTTPS
    res = client.post(f"/api/patrons/{patron_id}/reset", json={"delivery": "slip"}, headers=headers)
    assert res.status_code == 201, res.text
    return res.json()["invite_code"]


@pytest.mark.usefixtures("family")
class TestAForgottenPassword:
    def test_a_name_an_unknown_name_a_shared_address_and_no_address_get_one_answer(self, client, mail):
        answers = {
            (res.status_code, res.content)
            for res in (
                _forgot(client, "anna.k"),
                _forgot(client, "nobody.here"),
                _forgot(client, "family@example.org"),
                _forgot(client, "cara.m"),
            )
        }

        assert answers == {(202, b"")}

    def test_a_shared_address_gets_one_mail_per_account_each_naming_its_username(self, client, mail):
        _forgot(client, "FAMILY@example.org")

        named = {to.recipients: [who for who in ("anna.k", "ben.r") if who in body] for to, _s, body in mail}
        assert len(mail) == 2
        assert named == {("family@example.org",): ["anna.k"], ("Family@Example.org",): ["ben.r"]}

    def test_an_address_with_an_accented_capital_matches_it_typed_in_lower_case(
        self, client, db, joined, mail
    ):
        db.get(Patron, joined).email = "Ärzte@example.org"
        db.commit()

        _forgot(client, "ärzte@example.org")

        assert [to.recipients for to, _s, _b in mail] == [("Ärzte@example.org",)]

    def test_an_account_with_no_address_and_an_unknown_name_mail_nothing(self, client, mail):
        _forgot(client, "cara.m")
        _forgot(client, "nobody.here")

        assert mail == []

    def test_a_second_request_within_fifteen_minutes_mails_nothing(self, client, mail, clock):
        _forgot(client, "anna.k")
        clock[0] += timedelta(minutes=14)
        _forgot(client, "anna.k")
        clock[0] += timedelta(minutes=2)
        _forgot(client, "anna.k")

        assert len(mail) == 2

    def test_the_request_does_the_same_work_and_writes_nothing_whatever_the_name(
        self, client, mail, monkeypatch
    ):
        deferred: list[tuple[Any, ...]] = []
        monkeypatch.setattr(BackgroundTasks, "add_task", lambda _tasks, _job, *args: deferred.append(args))
        _forgot(client, "warm.up")
        work: dict[str, list[str]] = {}
        statements: list[str] = []

        def spy(_conn, _cursor, statement, *_rest) -> None:
            statements.append(statement)

        event.listen(engine, "before_cursor_execute", spy)
        try:
            for name in ("anna.k", "nobody.here", "family@example.org", "cara.m"):
                statements.clear()
                _forgot(client, name)
                work[name] = list(statements)
        finally:
            event.remove(engine, "before_cursor_execute", spy)

        writes = [
            statement
            for each in work.values()
            for statement in each
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
        ]
        assert len({tuple(each) for each in work.values()}) == 1
        assert (writes, [args[0] for args in deferred[1:]]) == ([], list(work))

    def test_a_failure_after_the_response_never_reaches_the_answer(self, client, mail, monkeypatch):
        def broken(*_args: object) -> None:
            raise RuntimeError("the mail settings would not decrypt")

        monkeypatch.setattr(patron_access, "request_reset", broken)

        res = _forgot(client, "anna.k")

        assert (res.status_code, res.content) == (202, b"")

    def test_requests_past_the_addresss_hourly_ceiling_are_limited(self, client, monkeypatch):
        monkeypatch.setattr(patron_access, "request_reset", lambda *_args: patron_access.AskedResets([]))
        limit = ratelimit.PATRON_RESET_REQUEST_LIMIT.max_attempts

        codes = [_forgot(client, f"name{index}").status_code for index in range(limit + 1)]

        assert codes == [202] * limit + [429]

    def test_past_the_installs_hourly_ceiling_no_mail_goes_and_the_admins_are_paged(
        self, client, mail, monkeypatch
    ):
        pages: list[str] = []
        monkeypatch.setattr(patron_access, "RESET_MAIL_CEILING", 1)
        monkeypatch.setattr(
            notifications, "page_admins_off_the_request", lambda subject, _t: pages.append(subject)
        )

        _forgot(client, "family@example.org")

        assert (len(mail), len(pages)) == (1, 1)

    def test_a_strangers_request_leaves_the_desk_slip_live(self, client, admin, joined, mail):
        slip = _desk_slip(client, admin, joined)

        _forgot(client, "anna.k")

        assert len(mail) == 1
        assert _reset(client, slip).status_code == 204

    def test_redeeming_one_reset_ends_the_others(self, client, admin, joined, mail):
        slip = _desk_slip(client, admin, joined)
        _forgot(client, "anna.k")

        _reset(client, slip)

        assert _reset(client, _code_in(mail[0][2]), "another-long-one").status_code == 403

    def test_a_desk_slip_does_not_reopen_the_quiet_between_reset_mails(self, client, admin, joined, mail):
        _forgot(client, "anna.k")
        _desk_slip(client, admin, joined)

        _forgot(client, "anna.k")

        assert len(mail) == 1

    def test_a_reset_code_sets_the_password(self, client, mail):
        _forgot(client, "anna.k")

        assert _reset(client, _code_in(mail[0][2])).status_code == 204
        assert _sign_in(client, password=NEW).status_code == 200
        assert _sign_in(client).status_code == 401

    def test_a_reset_code_dies_after_an_hour(self, client, mail, clock):
        _forgot(client, "anna.k")
        clock[0] += timedelta(hours=1)

        assert _reset(client, _code_in(mail[0][2])).status_code == 403

    def test_a_reset_code_dies_on_use(self, client, mail):
        _forgot(client, "anna.k")
        code = _code_in(mail[0][2])
        _reset(client, code)

        assert _reset(client, code, "another-long-one").status_code == 403

    def test_a_refused_password_is_said_only_beside_a_live_code(self, client, mail):
        _forgot(client, "anna.k")

        assert _reset(client, _code_in(mail[0][2]), "password").json()["detail"]["code"] == "too_common"
        assert _reset(client, "ABCD-EFGH-JKMN", "password").status_code == 403

    def test_redeeming_ends_every_session(self, client, mail):
        sessions = [_session(client), _session(client)]
        _forgot(client, "anna.k")

        _reset(client, _code_in(mail[0][2]))

        assert [client.get(ME, headers=headers).status_code for headers in sessions] == [401, 401]

    @pytest.mark.usefixtures("cheap")
    def test_redeeming_clears_the_hold(self, client, mail, clock):
        for _ in range(5):
            for _ in range(10):
                _sign_in(client, password="wrong-guess")
            clock[0] += timedelta(minutes=16)
            _forget_the_process_limiter()
        assert _sign_in(client).status_code == 429
        _forgot(client, "anna.k")

        _reset(client, _code_in(mail[0][2]), GOOD)

        assert _sign_in(client).status_code == 200

    def test_the_notice_goes_to_the_patrons_address_only(self, client, mail):
        _forgot(client, "family@example.org")
        anna = next(body for _c, _s, body in mail if "anna.k" in body)
        mail.clear()

        _reset(client, _code_in(anna))

        [(config, subject, body)] = mail
        assert (config.recipients, subject) == (("family@example.org",), "Your library password was changed")
        assert "anna.k" in body

    def test_a_password_changed_while_signed_in_sends_the_notice(self, client, mail):
        body = {"old_password": GOOD, "password": NEW, "password_again": NEW}

        client.post("/api/patron/password", json=body, headers=_session(client))

        assert [(config.recipients, subject) for config, subject, _b in mail] == [
            (("family@example.org",), "Your library password was changed")
        ]


CARD = "/api/patron/loans"
FORGETTING = "/api/patron/forgetting"
NOTICES = "/api/patron/notices"
_NOTICE_FIELDS = ("wants_pickup_mail", "wants_due_soon_mail", "wants_expiry_mail", "wants_auto_renewal")

#: What the loans card (`/api/patron/loans`) may never say, of them or of a copy: contact
#: details, the card number, the fee category (ticket 841), where a copy stands, and who
#: charged, took, waived, gave back or voided money, or why (ticket 831, owner Q144);
#: who declared a loan lost or recorded its claim, and where a replacement's
#: figure came from (ticket 844 design section 8).
NEVER_ON_A_CARD = {
    "lost_by_user_id",
    "claimed_by_user_id",
    "replacement_source",
    "email",
    "phone",
    "street",
    "house_number",
    "postcode",
    "city",
    "card_number",
    "category",
    "category_id",
    "category_name",
    "location",
    "collection",
    "collection_id",
    "fee_rule_id",
    "reason",
    "void_reason",
    "charged_by",
    "taken_by",
    "given_by",
    "voided_by",
    "waived_by",
    "at_station",
}


def _patron(client, admin, db, card, name, username=None) -> int:
    """A patron with every contact detail and a fee category, joined as `username` when one is given."""
    category = db.scalars(select(PatronCategory)).first()
    if category is None:
        category = PatronCategory(name="Staff", name_folded="staff", created_at=now())
        db.add(category)
        db.flush()
    patron = Patron(
        card_number=card,
        surname=name,
        email=f"{card.lower()}@example.org",
        phone="+43 664 1234567",
        street="Lindengasse",
        house_number="7",
        postcode="A-1070",
        city="Wien",
        category_id=category.id,
    )
    db.add(patron)
    db.commit()
    if username is not None:
        res = client.post(
            f"/api/patrons/{patron.id}/invite", json={"delivery": "slip"}, headers=admin["headers"] | HTTPS
        )
        assert _join(client, res.json()["invite_code"], username=username).status_code == 201
    return patron.id


def _lend(db, adder_id, patron_id, title, *, book=None, back_days_ago=None, **copy) -> int:
    """A loan to the patron of a new copy titled `title`, or of `book`; back that many days ago if given."""
    if book is None:
        book = Book(title=title, author="A. Writer", added_by_user_id=adder_id, **copy)
        db.add(book)
        db.flush()
    at = now()
    loan = Loan(
        book_id=book.id,
        loaned_to_patron_id=patron_id,
        loaned_by_user_id=adder_id,
        loaned_at=at - timedelta(days=(back_days_ago or 0) + 14),
        due_at=at + timedelta(days=14),
        returned_at=None if back_days_ago is None else at - timedelta(days=back_days_ago),
    )
    db.add(loan)
    db.commit()
    return loan.id


def _rule(period: int | None) -> circulation.Rule:
    return circulation.Rule(
        loan_period_days=period, renewals_allowed=2, max_concurrent_loans=None, max_open_requests=None
    )


def _shelf_rule() -> circulation.Rule:
    """A collection's own terms: ten days and no renewal, and no limit, which a collection never sets."""
    return circulation.Rule(
        loan_period_days=10, renewals_allowed=0, max_concurrent_loans=None, max_open_requests=None
    )


def _titles(card: dict, part: str) -> list[str | None]:
    return [row["title"] for row in card[part]]


@pytest.fixture
def two(client, admin, db, library) -> tuple[int, int]:
    """Two joined patrons, `anna.k` and `ben.o`; their ids."""
    return (
        _patron(client, admin, db, "C1", "Anna Kern", "anna.k"),
        _patron(client, admin, db, "C2", "Ben Ode", "ben.o"),
    )


class TestMyCard:
    def test_two_patrons_never_read_each_others_loans_even_of_one_copy(self, client, admin, db, two):
        anna, ben = two
        adder = admin["user"]["id"]
        _lend(db, adder, anna, "Anna's out")
        _lend(db, adder, ben, "Ben's out")
        _lend(db, adder, ben, "Ben's back", back_days_ago=3)
        shared = db.get(Loan, _lend(db, adder, ben, "Shared copy", back_days_ago=1)).book
        _lend(db, adder, anna, "", book=shared)

        card = client.get(CARD, headers=_session(client, "anna.k")).json()
        bens = client.get(CARD, headers=_session(client, "ben.o")).json()

        assert (sorted(_titles(card, "open"), key=str), _titles(card, "history")) == (
            ["Anna's out", "Shared copy"],
            [],
        )
        assert (_titles(bens, "open"), _titles(bens, "history")) == (
            ["Ben's out"],
            ["Shared copy", "Ben's back"],
        )

    @pytest.mark.parametrize("case", ["another patrons", "returned", "of a removed copy"])
    def test_a_loan_that_is_not_this_patrons_to_renew_is_not_found(self, client, admin, db, two, case):
        circulation.set_rule(db, _rule(10))
        whose = two[1] if case == "another patrons" else two[0]
        loan = _lend(db, admin["user"]["id"], whose, "Out", back_days_ago=2 if case == "returned" else None)
        if case == "of a removed copy":
            db.get(Loan, loan).book.deleted_at = now()
        db.commit()

        res = client.post(f"{CARD}/{loan}/renew", headers=_session(client, "anna.k"))

        db.expire_all()
        assert (res.status_code, db.get(Loan, loan).renewals) == (404, 0)

    def test_a_private_copy_lent_to_the_patron_shows_its_title_and_never_its_place(
        self, client, admin, db, two
    ):
        _lend(db, admin["user"]["id"], two[0], "Kept close", is_private=True, location="Study, top shelf")

        res = client.get(CARD, headers=_session(client, "anna.k"))

        assert _titles(res.json(), "open") == ["Kept close"]
        assert "Study" not in res.text

    def test_another_members_private_book_lent_elsewhere_never_appears(self, client, admin, member, db, two):
        _lend(db, member["user"]["id"], two[1], "Member's own", is_private=True)

        res = client.get(CARD, headers=_session(client, "anna.k"))

        assert "Member's own" not in res.text

    def test_a_copy_removed_since_is_listed_without_its_title(self, client, admin, db, two):
        loan = _lend(db, admin["user"]["id"], two[0], "Gone now")
        db.get(Loan, loan).book.deleted_at = now()
        db.commit()

        [row] = client.get(CARD, headers=_session(client, "anna.k")).json()["open"]

        assert (row["id"], row["title"], row["author"]) == (loan, None, None)

    def test_history_stops_at_the_retention_period(self, client, admin, db, two):
        _lend(db, admin["user"]["id"], two[0], "Within", back_days_ago=89)
        _lend(db, admin["user"]["id"], two[0], "Beyond", back_days_ago=91)

        card = client.get(CARD, headers=_session(client, "anna.k")).json()

        assert (_titles(card, "history"), card["history_total"], card["history_days"]) == (["Within"], 1, 90)

    def test_renew_gives_the_rules_period_from_the_later_of_due_and_now(self, client, admin, db, two):
        circulation.set_rule(db, _rule(10))
        db.commit()
        loan = _lend(db, admin["user"]["id"], two[0], "Out")
        due = db.get(Loan, loan).due_at

        res = client.post(f"{CARD}/{loan}/renew", headers=_session(client, "anna.k"))

        db.expire_all()
        assert (res.status_code, res.json()["renewals_left"]) == (200, 1)
        assert db.get(Loan, loan).due_at == due + timedelta(days=10)

    @pytest.mark.parametrize(
        ("period", "renewals", "code"),
        [(None, 0, "no_loan_period"), (10, 2, "renewals_exhausted")],
    )
    def test_renew_is_refused_with_the_desks_code(self, client, admin, db, two, period, renewals, code):
        circulation.set_rule(db, _rule(period))
        loan = _lend(db, admin["user"]["id"], two[0], "Out")
        db.get(Loan, loan).renewals = renewals
        db.commit()

        res = client.post(f"{CARD}/{loan}/renew", headers=_session(client, "anna.k"))

        assert (res.status_code, res.json()["detail"]["code"]) == (409, code)

    def test_a_renewal_before_the_wait_is_refused_too_soon_and_the_card_says_when(
        self, client, admin, db, two
    ):
        """Ticket 855, Q317: the member sees the reason and the date."""
        circulation.set_rule(db, dataclasses.replace(_rule(10), renew_not_before_days=7))
        db.commit()
        loan = _lend(db, admin["user"]["id"], two[0], "Out")
        due = db.get(Loan, loan).due_at
        headers = _session(client, "anna.k")

        res = client.post(f"{CARD}/{loan}/renew", headers=headers)
        [row] = client.get(CARD, headers=headers).json()["open"]

        assert (res.status_code, res.json()["detail"]["code"]) == (409, lending.TOO_SOON)
        shown = datetime.fromisoformat(row["renewable_from"]).replace(tzinfo=None)
        assert shown == datetime.combine((due - timedelta(days=7)).date(), time())

    def test_a_renewal_from_the_card_past_the_hard_due_date_is_shortened_to_it(self, client, admin, db, two):
        """Ticket 855, Q318: shortened to the day's last minute, with no hours or zone stored."""
        hard = (now() + timedelta(days=20)).date()
        circulation.set_rule(db, dataclasses.replace(_rule(10), hard_due_on=hard))
        db.commit()
        loan = _lend(db, admin["user"]["id"], two[0], "Out")

        res = client.post(f"{CARD}/{loan}/renew", headers=_session(client, "anna.k"))

        db.expire_all()
        assert (res.status_code, db.get(Loan, loan).due_at) == (200, datetime.combine(hard, time(23, 59)))

    def test_a_loan_already_due_at_the_hard_due_date_is_marked_on_the_card(self, client, admin, db, two):
        """Ticket 855, Q318: a renewal there would add nothing, so the card offers none."""
        hard = (now() + timedelta(days=5)).date()
        circulation.set_rule(db, dataclasses.replace(_rule(10), hard_due_on=hard))
        loan = _lend(db, admin["user"]["id"], two[0], "Out")
        db.get(Loan, loan).due_at = datetime.combine(hard, time(23, 59))
        db.commit()

        [row] = client.get(CARD, headers=_session(client, "anna.k")).json()["open"]

        assert (row["renewals_left"], row["at_hard_due_date"]) == (2, True)

    def test_a_loan_kept_past_its_hard_due_date_stays_marked_on_the_card(self, client, admin, db, two):
        """Ticket 855, Q318: the date has passed, and a renewal still adds nothing."""
        hard = (now() - timedelta(days=2)).date()
        circulation.set_rule(db, dataclasses.replace(_rule(10), hard_due_on=hard))
        loan = _lend(db, admin["user"]["id"], two[0], "Out")
        db.get(Loan, loan).due_at = datetime.combine(hard, time(23, 59))
        db.commit()

        [row] = client.get(CARD, headers=_session(client, "anna.k")).json()["open"]

        assert row["at_hard_due_date"] is True

    def test_a_due_date_the_desk_edited_is_the_date_on_the_patrons_card(self, client, admin, db, two):
        """Ticket 857: the desk moves the date, and the patron reads the new one."""
        loan = _lend(db, admin["user"]["id"], two[0], "Out")
        edited = (now() + timedelta(days=30)).replace(microsecond=0)

        res = client.put(
            f"/api/loans/{loan}/due", json={"due_at": f"{edited.isoformat()}Z"}, headers=admin["headers"]
        )
        [row] = client.get(CARD, headers=_session(client, "anna.k")).json()["open"]

        assert res.status_code == 200
        assert datetime.fromisoformat(row["due_at"]).replace(tzinfo=None) == edited

    def test_renew_of_a_loan_claimed_returned_is_refused_claimed_returned(self, client, admin, db, two):
        """Owner, Q242 of ticket 844."""
        circulation.set_rule(db, _rule(10))
        loan = _lend(db, admin["user"]["id"], two[0], "Out")
        row = db.get(Loan, loan)
        due = row.due_at
        row.claimed_returned_at, row.claimed_by_user_id = now(), admin["user"]["id"]
        db.commit()

        res = client.post(f"{CARD}/{loan}/renew", headers=_session(client, "anna.k"))

        db.expire_all()
        assert (res.status_code, res.json()["detail"]["code"]) == (409, lending.CLAIMED_RETURNED)
        assert db.get(Loan, loan).due_at == due

    def test_a_renewal_from_the_card_is_counted_at_self_service(self, client, admin, db, two):
        circulation.set_rule(db, _rule(10))
        db.commit()
        loan = _lend(db, admin["user"]["id"], two[0], "Out")

        client.post(f"{CARD}/{loan}/renew", headers=_session(client, "anna.k"))

        db.expire_all()
        assert [row.door for row in db.query(TallyMonth) if row.measure == "renewed"] == ["self_service"]

    def test_a_refused_renewal_from_the_card_keeps_its_count_under_the_reason(self, client, admin, db, two):
        circulation.set_rule(db, _rule(None))
        loan = _lend(db, admin["user"]["id"], two[0], "Out")
        db.commit()

        client.post(f"{CARD}/{loan}/renew", headers=_session(client, "anna.k"))

        db.expire_all()
        refused = [row.detail for row in db.query(TallyMonth) if row.measure == "renew_refused"]
        assert refused == ["no_loan_period"]

    def test_renew_is_refused_wanted_while_another_patron_waits_and_names_nobody(
        self, client, admin, db, two
    ):
        from enums import HoldSource
        from models import Hold

        circulation.set_rule(db, _rule(10))
        loan = _lend(db, admin["user"]["id"], two[0], "Out")
        title = db.get(Loan, loan).book.instance_id
        db.add(Hold(instance_id=title, patron_id=two[1], source=HoldSource.DESK, placed_at=now()))
        db.commit()

        res = client.post(f"{CARD}/{loan}/renew", headers=_session(client, "anna.k"))

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "wanted")
        assert "Ode" not in res.text

    @pytest.fixture
    def no_renewals_shelf(self, db) -> int:
        """A collection whose own terms allow no renewal, under a default allowing two."""
        circulation.set_rule(db, _rule(10))
        shelf = Collection(name="DVDs")
        db.add(shelf)
        db.flush()
        circulation.set_rule(db, _shelf_rule(), collection_id=shelf.id)
        db.commit()
        return shelf.id

    def test_renew_is_refused_where_the_copys_shelf_allows_no_renewal(
        self, client, admin, db, two, no_renewals_shelf
    ):
        loan = _lend(db, admin["user"]["id"], two[0], "Out", collection_id=no_renewals_shelf)

        res = client.post(f"{CARD}/{loan}/renew", headers=_session(client, "anna.k"))

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "renewals_exhausted")

    def test_the_card_counts_renewals_left_by_each_copys_shelf(
        self, client, admin, db, two, no_renewals_shelf
    ):
        _lend(db, admin["user"]["id"], two[0], "Filed", collection_id=no_renewals_shelf)
        _lend(db, admin["user"]["id"], two[0], "Unfiled")

        card = client.get(CARD, headers=_session(client, "anna.k")).json()

        assert {row["title"]: row["renewals_left"] for row in card["open"]} == {"Filed": 0, "Unfiled": 2}

    def test_forgetting_takes_the_patron_off_returned_loans_at_once_and_keeps_open_ones(
        self, client, admin, db, two
    ):
        back = _lend(db, admin["user"]["id"], two[0], "Back", back_days_ago=2)
        _lend(db, admin["user"]["id"], two[0], "Out")

        res = client.put(
            FORGETTING, json={"forgets_returned_loans": True}, headers=_session(client, "anna.k")
        )

        db.expire_all()
        assert (_titles(res.json(), "open"), res.json()["history"]) == (["Out"], [])
        assert res.json()["forgets_returned_loans"] is True
        forgotten = db.get(Loan, back)
        assert (forgotten.loaned_to_patron_id, forgotten.borrower_anonymised_at is not None) == (None, True)

    def test_a_loan_returned_while_forgetting_loses_the_patron_at_return(self, client, admin, db, two):
        loan = _lend(db, admin["user"]["id"], two[0], "Out")
        headers = _session(client, "anna.k")
        client.put(FORGETTING, json={"forgets_returned_loans": True}, headers=headers)

        client.put(f"/api/loans/{loan}/return", headers=admin["headers"])

        db.expire_all()
        assert client.get(CARD, headers=headers).json()["history"] == []
        assert db.get(Loan, loan).loaned_to_patron_id is None

    def test_a_forgotten_loan_is_still_counted(self, client, admin, db, two):
        loan = _lend(db, admin["user"]["id"], two[0], "Back", back_days_ago=2)
        book_id = db.get(Loan, loan).book_id
        client.put(FORGETTING, json={"forgets_returned_loans": True}, headers=_session(client, "anna.k"))

        lending.prune_closed_before(db, now())
        db.commit()

        assert (
            db.scalars(select(CirculationMonth.issued).where(CirculationMonth.book_id == book_id)).one() == 1
        )

    def test_the_desk_sets_the_switch_on_a_patron_without_an_account(self, client, admin, db, library):
        patron = _patron(client, admin, db, "C3", "Cleo Rau")
        loan = _lend(db, admin["user"]["id"], patron, "Back", back_days_ago=2)

        res = client.patch(
            f"/api/patrons/{patron}", json={"forgets_returned_loans": True}, headers=admin["headers"] | HTTPS
        )

        db.expire_all()
        assert (res.status_code, res.json()["forgets_returned_loans"]) == (200, True)
        assert db.get(Loan, loan).loaned_to_patron_id is None

    def test_a_patron_turns_off_a_courtesy_mail_and_the_desk_reads_it(self, client, admin, db, two):
        res = client.put(
            NOTICES,
            json={
                "wants_pickup_mail": True,
                "wants_due_soon_mail": False,
                "wants_expiry_mail": True,
                "wants_auto_renewal": True,
            },
            headers=_session(client, "anna.k"),
        )

        record = client.get(f"/api/patrons/{two[0]}", headers=admin["headers"] | HTTPS).json()
        assert (res.json()["notices"]["wants_due_soon_mail"], record["wants_due_soon_mail"]) == (False, False)

    def test_the_desk_turns_off_a_courtesy_mail_and_the_patron_reads_it(self, client, admin, db, two):
        client.patch(
            f"/api/patrons/{two[0]}", json={"wants_pickup_mail": False}, headers=admin["headers"] | HTTPS
        )

        notices = client.get(CARD, headers=_session(client, "anna.k")).json()["notices"]
        assert notices == {
            "wants_pickup_mail": False,
            "wants_due_soon_mail": True,
            "wants_expiry_mail": True,
            "wants_auto_renewal": True,
        }

    def test_the_card_says_whether_the_patrons_terms_renew_by_themselves(self, client, admin, db, two):
        """Ticket 854, Q393: the card offers the opt out only where there is something to opt out of."""
        headers = _session(client, "anna.k")
        before = client.get(CARD, headers=headers).json()["auto_renews"]
        circulation.set_rule(db, dataclasses.replace(_rule(10), auto_renews=True))
        db.commit()

        assert (before, client.get(CARD, headers=headers).json()["auto_renews"]) == (False, True)

    def test_a_patron_opts_out_of_the_automatic_renewal_and_the_desk_reads_it(self, client, admin, db, two):
        client.put(
            NOTICES,
            json=dict.fromkeys(_NOTICE_FIELDS, True) | {"wants_auto_renewal": False},
            headers=_session(client, "anna.k"),
        )

        record = client.get(f"/api/patrons/{two[0]}", headers=admin["headers"] | HTTPS).json()
        assert record["wants_auto_renewal"] is False

    def test_a_session_opened_at_a_lectern_may_not_change_the_mails(self, client, admin, db, two):
        hall = _lectern_token(client, admin)
        headers = _bearer(_sign_in_at(client, hall)) | _at(hall)

        res = client.put(NOTICES, json=dict.fromkeys(_NOTICE_FIELDS, False), headers=headers)

        db.expire_all()
        patron = db.get(Patron, two[0])
        assert res.status_code == 403
        kept = {field: getattr(patron, field) for field in _NOTICE_FIELDS}
        assert kept == dict.fromkeys(_NOTICE_FIELDS, True)

    def test_no_card_response_carries_contact_card_number_category_or_place(self, client, admin, db, two):
        loan = _lend(db, admin["user"]["id"], two[0], "Out", location="Hall B")
        # The category's own terms, so the card's limits are read through it.
        circulation.set_rule(db, _limits(7, 2), category_id=_category_of(db, two[0]))
        # Longer than its last four, which `/me` serves (825 phase 26): the whole never.
        db.get(Patron, two[0]).card_number = "LIB2026X1"
        db.commit()
        headers = _session(client, "anna.k")
        bodies = [
            client.get(ME, headers=headers).text,
            client.get(CARD, headers=headers).text,
            client.post(f"{CARD}/{loan}/renew", headers=headers).text,
            client.put(FORGETTING, json={"forgets_returned_loans": False}, headers=headers).text,
            client.put(NOTICES, json=dict.fromkeys(_NOTICE_FIELDS, False), headers=headers).text,
        ]

        values = (
            "c1@example.org",
            "+43 664",
            "Lindengasse",
            "A-1070",
            "Wien",
            "LIB2026X1",
            "Staff",
            "Hall B",
        )
        assert [value for value in values if any(value in body for body in bodies)] == []
        assert _fields_served_under_a_session() & NEVER_ON_A_CARD == set()

    def test_the_card_carries_the_limits_of_the_patrons_own_terms_not_the_defaults(self, client, db, two):
        circulation.set_rule(db, _limits(10, 5))
        circulation.set_rule(db, _limits(7, 2), category_id=_category_of(db, two[0]))
        db.commit()

        card = client.get(CARD, headers=_session(client, "anna.k")).json()

        assert (card["loan_limit"], card["request_limit"]) == (7, 2)

    def test_a_limit_the_patrons_own_terms_leave_unset_is_no_limit_rather_than_the_defaults(
        self, client, db, two
    ):
        circulation.set_rule(db, _limits(10, 5))
        circulation.set_rule(db, _limits(None, 3), category_id=_category_of(db, two[0]))
        db.commit()

        card = client.get(CARD, headers=_session(client, "anna.k")).json()

        assert (card["loan_limit"], card["request_limit"]) == (None, 3)


def _limits(loans: int | None, requests: int | None) -> circulation.Rule:
    return dataclasses.replace(
        circulation.DEFAULT_RULE, max_concurrent_loans=loans, max_open_requests=requests
    )


def _category_of(db, patron_id: int) -> int:
    category_id = db.get(Patron, patron_id).category_id
    assert category_id is not None
    return category_id


def _fields_served_under_a_session() -> set[str]:
    """Every field name of every model a session route answers with, nested models included.

    Less the contact routes' and the library card's, which exist to serve a
    patron their own contact and whole card number at home and are pinned by
    `TestMyContact` and `TestMyCardOnMyPhone`.
    """
    seen: set[str] = set()
    pending = [
        route.response_model
        for route in routers.patron.session_router.routes
        if isinstance(route, APIRoute)
        and route.response_model is not None
        and not route.path.startswith(CONTACT)
        and (route.path, route.methods) != (LIBRARY_CARD, {"GET"})
    ]
    assert len(pending) >= 3
    while pending:
        model = pending.pop()
        for name, field in model.model_fields.items():
            seen.add(name)
            nested = (field.annotation, *get_args(field.annotation))
            pending.extend(arg for arg in nested if isinstance(arg, type) and issubclass(arg, BaseModel))
    return seen


REQUESTS = "/api/patron/requests"


@pytest.fixture
def atlas(client, admin, db, library) -> dict[str, int]:
    """Two held copies of one title: `near` on shelf A, `far` on shelf B; and `other`, a second title.

    In a published catalogue, as a patron's request reads only what it shows.
    """
    settings_store.set_value(db, SettingKey.PUBLIC_CATALOGUE_ENABLED, "true")
    far = Book(
        title="Atlas", ownership=OwnershipStatus.OWNED, location="B", added_by_user_id=admin["user"]["id"]
    )
    other = Book(title="Dune", ownership=OwnershipStatus.OWNED, added_by_user_id=admin["user"]["id"])
    db.add_all([far, other])
    db.commit()
    res = client.post(f"/api/books/{far.id}/copies", json={}, headers=admin["headers"])
    assert res.status_code == 201, res.text
    near: int = res.json()["id"]
    db.execute(update(Book).where(Book.id == near).values(ownership=OwnershipStatus.OWNED, location="A"))
    db.commit()
    return {"near": near, "far": far.id, "other": other.id}


def _ask(client, book_id):
    return client.post(REQUESTS, json={"book_id": book_id}, headers=_session(client))


def _put_aside(db) -> list[tuple[int, int | None, str]]:
    rows = db.execute(select(Pickup.book_id, Pickup.loaned_to_patron_id, Pickup.source).order_by(Pickup.id))
    return [tuple(row) for row in rows]


def _limit(db, requests: int) -> None:
    circulation.set_rule(db, dataclasses.replace(circulation.DEFAULT_RULE, max_open_requests=requests))
    db.commit()


class TestTheCardSaysABlock:
    """The card names the block stopping the patron borrowing, with the message
    staff gave them and never the reason (ticket 851, Q390)."""

    @staticmethod
    def _block(db, patron_id: int, **fields) -> None:
        values = {"reason": "Shouted at staff", "message": None, "ends_on": None} | fields
        db.add(PatronBlock(patron_id=patron_id, kind=PatronBlockKind.MANUAL, placed_at=now(), **values))
        db.commit()

    def test_a_block_reads_with_its_message_and_last_day(self, client, admin, db, two):
        ends = now().date() + timedelta(days=30)
        self._block(db, two[0], message="Please see the desk.", ends_on=ends)

        card = client.get(CARD, headers=_session(client, "anna.k")).json()

        expected = {"kind": "manual", "ends_on": ends.isoformat(), "message": "Please see the desk."}
        assert card["restriction"] == expected

    def test_the_reason_never_reaches_the_card(self, client, admin, db, two):
        self._block(db, two[0])

        res = client.get(CARD, headers=_session(client, "anna.k"))

        assert "Shouted" not in res.text

    def test_another_patrons_block_reads_nothing(self, client, admin, db, two):
        self._block(db, two[1])

        assert client.get(CARD, headers=_session(client, "anna.k")).json()["restriction"] is None

    def test_the_overdue_count_reads_as_its_own_kind(self, client, admin, db, two):
        category = db.get(Patron, two[0]).category_id
        circulation.set_rule(db, dataclasses.replace(_rule(14), overdue_block_at=1), category)
        late = db.get(Loan, _lend(db, admin["user"]["id"], two[0], "Late"))
        late.due_at = now() - timedelta(days=3)
        db.commit()

        card = client.get(CARD, headers=_session(client, "anna.k")).json()

        assert card["restriction"] == {"kind": "overdue", "ends_on": None, "message": None}

    def test_a_blocked_patron_still_renews_on_the_card(self, client, admin, db, two):
        circulation.set_rule(db, _rule(10))
        loan = _lend(db, admin["user"]["id"], two[0], "Out")
        self._block(db, two[0])

        res = client.post(f"{CARD}/{loan}/renew", headers=_session(client, "anna.k"))

        db.expire_all()
        assert (res.status_code, db.get(Loan, loan).renewals) == (200, 1)


class TestAPatronAsksForATitle:
    """A signed in patron's request (ticket 825 phase 27): the first copy in by
    shelf is put aside for them, under `circulation.may_file`'s two rules."""

    def test_a_request_from_a_session_at_a_lectern_counts_as_made_there(
        self, client, admin, db, joined, atlas
    ):
        hall = _lectern_token(client, admin)
        headers = _bearer(_sign_in_at(client, hall)) | _at(hall)

        res = client.post(REQUESTS, json={"book_id": atlas["far"]}, headers=headers)

        assert res.status_code == 201, res.text
        made = db.scalars(select(TallyMonth.value).where(TallyMonth.measure == "lectern_request")).all()
        signed_in = db.scalars(select(TallyMonth.detail).where(TallyMonth.measure == "sign_in")).all()
        assert (made, signed_in) == ([1], ["lectern"])

    def test_a_request_from_home_counts_nothing_made_at_a_lectern(self, client, db, joined, atlas):
        assert _ask(client, atlas["far"]).status_code == 201
        assert db.scalars(select(TallyMonth).where(TallyMonth.measure == "lectern_request")).all() == []

    def test_the_first_copy_in_by_shelf_is_put_aside_whichever_copy_was_named(
        self, client, db, joined, atlas
    ):
        res = _ask(client, atlas["far"])

        assert res.status_code == 201, res.text
        assert _put_aside(db) == [(atlas["near"], joined, PickupSource.PATRON)]

    def test_a_copy_put_aside_answers_no_place_in_a_queue(self, client, joined, atlas):
        res = _ask(client, atlas["far"])

        assert (res.json()["outcome"], res.json()["position"]) == ("pickup", None)

    def test_a_copy_already_put_aside_is_passed_over(self, client, db, joined, atlas):
        a_pickup(db, atlas["near"])

        assert _ask(client, atlas["far"]).status_code == 201
        assert _put_aside(db)[-1] == (atlas["far"], joined, PickupSource.PATRON)

    def test_a_copy_the_library_does_not_lend_is_passed_over(self, client, db, joined, atlas):
        db.execute(update(Book).where(Book.id == atlas["near"]).values(lending=LendingWillingness.NEVER))
        db.commit()

        assert _ask(client, atlas["near"]).status_code == 201
        assert _put_aside(db) == [(atlas["far"], joined, PickupSource.PATRON)]

    def test_every_copy_out_queues_the_patron_and_puts_nothing_aside(self, client, db, joined, atlas):
        a_pickup(db, atlas["near"])
        a_pickup(db, atlas["far"])

        res = _ask(client, atlas["far"])

        assert (res.status_code, res.json()["outcome"], res.json()["position"]) == (201, "hold", 1)
        assert len(_put_aside(db)) == 2
        assert _waiting(db) == [(joined, HoldSource.PATRON)]

    def test_a_second_request_for_the_title_is_refused_by_either_copy(self, client, db, joined, atlas):
        assert _ask(client, atlas["near"]).status_code == 201

        res = _ask(client, atlas["far"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "already_requested")
        assert len(_put_aside(db)) == 1

    def test_the_terms_request_limit_refuses_the_next_title(self, client, db, joined, atlas):
        _limit(db, 1)
        assert _ask(client, atlas["near"]).status_code == 201

        res = _ask(client, atlas["other"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "request_limit")

    def test_a_request_refused_at_the_limit_is_counted_and_nothing_else_kept(self, client, db, joined, atlas):
        _limit(db, 1)
        assert _ask(client, atlas["near"]).status_code == 201

        assert _ask(client, atlas["other"]).status_code == 409

        limit_hits = db.query(TallyMonth).filter_by(measure="request_limit_hit")
        hits = [(row.detail, row.value) for row in limit_hits]
        assert (hits, len(_put_aside(db))) == ([("patron", 1)], 1)

    def test_a_lapsed_pickup_counts_no_more_against_the_limit(self, client, db, joined, atlas):
        _limit(db, 1)
        a_pickup(db, atlas["other"], PickupState.READY, expires_at=a_minute_ago(), patron_id=joined)

        assert _ask(client, atlas["near"]).status_code == 201

    def test_a_private_copy_is_a_404(self, client, admin, db, joined, atlas):
        private = a_private_copy_of(client, admin["headers"], db, atlas["other"])

        assert _ask(client, private).status_code == 404
        assert _put_aside(db) == []

    def test_a_private_copy_first_on_the_shelf_is_never_put_aside(self, client, admin, db, joined, atlas):
        private = a_private_copy_of(client, admin["headers"], db, atlas["near"])
        first = {"ownership": OwnershipStatus.OWNED, "location": "0"}
        db.execute(update(Book).where(Book.id == private).values(**first))
        db.commit()
        a_pickup(db, atlas["near"])
        a_pickup(db, atlas["far"])

        res = _ask(client, atlas["near"])

        assert (res.status_code, res.json()["outcome"]) == (201, "hold")
        assert [row for row in _put_aside(db) if row[0] == private] == []

    @pytest.mark.parametrize("mark", ["reserved", "approval", "file"])
    def test_a_copy_a_patron_could_not_collect_is_passed_over(self, client, db, joined, atlas, mark):
        _mark(db, atlas["near"], mark)

        assert _ask(client, atlas["far"]).status_code == 201
        assert _put_aside(db) == [(atlas["far"], joined, PickupSource.PATRON)]

    def test_a_copy_that_may_go_home_is_put_aside_before_a_reading_room_copy_first_by_shelf(
        self, client, db, joined, atlas
    ):
        _mark(db, atlas["near"], "reading_room")

        res = _ask(client, atlas["near"])

        assert (res.status_code, res.json()["in_building"]) == (201, False)
        assert _put_aside(db) == [(atlas["far"], joined, PickupSource.PATRON)]

    def test_a_reading_room_copy_alone_in_is_offered_to_read_in_the_room(self, client, db, joined, atlas):
        _mark(db, atlas["near"], "reading_room")
        a_pickup(db, atlas["far"])

        res = _ask(client, atlas["far"])

        assert (res.status_code, res.json()["in_building"]) == (201, True)
        assert _put_aside(db)[-1] == (atlas["near"], joined, PickupSource.PATRON)

    def test_an_unpublished_catalogue_is_a_404_for_a_public_copy(self, client, db, joined, atlas):
        settings_store.set_value(db, SettingKey.PUBLIC_CATALOGUE_ENABLED, "false")
        db.commit()

        assert _ask(client, atlas["near"]).status_code == 404
        assert _put_aside(db) == []

    def test_an_expired_card_is_refused(self, client, db, joined, atlas):
        yesterday = datetime.now().date() - timedelta(days=2)
        db.execute(update(Patron).where(Patron.id == joined).values(expires_on=yesterday))
        db.commit()

        res = _ask(client, atlas["near"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "card_expired")
        assert _put_aside(db) == []

    def test_a_patron_at_the_fee_block_is_refused(self, client, admin, db, joined, atlas):
        for key, value in [
            (SettingKey.FEES_ENABLED, "true"),
            (SettingKey.FEE_CURRENCY, "EUR"),
            (SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna"),
            (SettingKey.FEE_BLOCK_AT_MINOR, "500"),
        ]:
            settings_store.set_value(db, key, value)
        by = db.get(User, admin["user"]["id"])
        fees.charge_by_hand(db, db.get(Patron, joined), 500, "Lost card", by, now())
        db.commit()

        res = _ask(client, atlas["near"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "fee_blocked")
        assert _put_aside(db) == []

    def test_a_patron_a_block_holds_is_refused(self, client, db, joined, atlas):
        """Q408: a stored block refuses a request, not the lend alone."""
        db.add(
            PatronBlock(
                patron_id=joined,
                kind=PatronBlockKind.MANUAL,
                reason="Damaged two books",
                placed_at=now() - timedelta(days=1),
            )
        )
        db.commit()

        res = _ask(client, atlas["near"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "patron_blocked")
        assert _put_aside(db) == []

    @staticmethod
    def _five_held(db, patron_id: int) -> None:
        for index in range(5):
            book = Book(title=f"Held {index}", ownership=OwnershipStatus.OWNED)
            db.add(book)
            db.commit()
            a_pickup(db, book.id, patron_id=patron_id)

    def test_the_default_terms_hold_five_live_requests(self, client, db, joined, atlas):
        self._five_held(db, joined)

        res = _ask(client, atlas["near"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "request_limit")

    def test_terms_naming_no_request_limit_refuse_no_request(self, client, db, joined, atlas):
        circulation.set_rule(db, dataclasses.replace(circulation.DEFAULT_RULE, max_open_requests=None))
        db.commit()
        self._five_held(db, joined)

        assert _ask(client, atlas["near"]).status_code == 201

    def test_asks_past_the_hourly_ceiling_are_refused(self, client, joined, atlas, monkeypatch):
        two = SlidingWindowLimiter(RateLimit(max_attempts=2, window_seconds=3600))
        monkeypatch.setattr(routers.patron, "patron_request_limiter", two)
        headers = _session(client)

        ask = {"book_id": atlas["other"]}
        codes = [client.post(REQUESTS, json=ask, headers=headers).status_code for _ in range(3)]

        assert codes == [201, 409, 429]

    def test_a_copy_taken_while_waiting_on_its_hold_passes_to_the_next_copy_in(
        self, client, db, joined, atlas, monkeypatch
    ):
        def taken_first(session, book_id):
            if book_id == atlas["near"]:
                taken = Pickup(
                    book_id=book_id, loaned_to_name="Kim", source=PickupSource.DESK, requested_at=now()
                )
                session.add(taken)
                session.flush()
            return hold_book_ceilings(session, book_id)

        monkeypatch.setattr(circulation, "hold_book_ceilings", taken_first)

        assert _ask(client, atlas["near"]).status_code == 201
        assert _put_aside(db)[-1] == (atlas["far"], joined, PickupSource.PATRON)

    def test_a_copy_gone_while_waiting_on_its_hold_passes_to_the_next_copy_in(
        self, client, db, joined, atlas, monkeypatch
    ):
        """A merge that deleted the copy releases the hold with no row: `hold_book_ceilings` answers False."""

        def gone_first(session, book_id):
            return book_id != atlas["near"] and hold_book_ceilings(session, book_id)

        monkeypatch.setattr(circulation, "hold_book_ceilings", gone_first)

        assert _ask(client, atlas["near"]).status_code == 201
        assert _put_aside(db)[-1] == (atlas["far"], joined, PickupSource.PATRON)


def _mark(db, book_id: int, mark: str) -> None:
    """File the copy on a shelf carrying this mark, or make it a file."""
    if mark == "file":
        db.execute(update(Book).where(Book.id == book_id).values(format=BookFormat.EBOOK))
    else:
        shelf = Collection(name=mark, access=CollectionAccess(mark))
        db.add(shelf)
        db.flush()
        db.execute(update(Book).where(Book.id == book_id).values(collection_id=shelf.id))
    db.commit()


def _waiting(db) -> list[tuple[int, str]]:
    rows = db.execute(
        select(Hold.patron_id, Hold.source).where(Hold.state == HoldState.WAITING).order_by(Hold.id)
    )
    return [tuple(row) for row in rows]


def _all_out(db, atlas) -> None:
    """Both copies of Atlas put aside for somebody else, so an ask for it queues."""
    a_pickup(db, atlas["near"])
    a_pickup(db, atlas["far"])


HOLDS = "/api/patron/holds"


class TestAPatronWaitsForATitle:
    """The patron door's queue (ticket 843 phase 5): every copy out, the ask
    is a place in the title's queue, and My card lists it with the place."""

    def test_a_second_patron_is_told_they_are_second(self, client, db, two, atlas):
        _all_out(db, atlas)
        assert _ask_as(client, "anna.k", atlas["near"]).json()["position"] == 1

        res = _ask_as(client, "ben.o", atlas["far"])

        assert (res.status_code, res.json()["position"]) == (201, 2)

    def test_two_patrons_never_read_each_others_hold_or_name(self, client, db, two, atlas):
        _all_out(db, atlas)
        a_pickup(db, atlas["other"])
        _ask_as(client, "anna.k", atlas["near"])
        _ask_as(client, "ben.o", atlas["other"])

        annas = client.get(HOLDS, headers=_session(client, "anna.k")).text
        bens = client.get(HOLDS, headers=_session(client, "ben.o")).text

        assert ("Atlas" in annas, "Dune" in annas) == (True, False)
        assert ("Dune" in bens, "Atlas" in bens) == (True, False)
        assert [name for name in ("Anna", "Kern", "Ben", "Ode") if name in annas + bens] == []

    def test_the_list_names_the_title_and_the_place_as_a_number_and_nothing_else(
        self, client, db, two, atlas
    ):
        _all_out(db, atlas)
        _ask_as(client, "ben.o", atlas["near"])
        _ask_as(client, "anna.k", atlas["near"])

        waiting = client.get(HOLDS, headers=_session(client, "anna.k")).json()["waiting"]

        assert [(row["title"], row["position"]) for row in waiting] == [("Atlas", 2)]
        assert set(waiting[0]) == {
            "id",
            "title",
            "author",
            "placed_at",
            "position",
            "not_wanted_after",
            "suspended_until",
        }

    def test_a_title_whose_copies_turned_private_since_stays_named(self, client, db, joined, atlas):
        _all_out(db, atlas)
        _ask(client, atlas["near"])
        db.execute(update(Book).where(Book.id.in_([atlas["near"], atlas["far"]])).values(is_private=True))
        db.commit()

        waiting = client.get(HOLDS, headers=_session(client)).json()["waiting"]

        assert [row["title"] for row in waiting] == ["Atlas"]

    def test_a_filled_or_cancelled_hold_is_not_listed(self, client, db, joined, atlas):
        _all_out(db, atlas)
        _ask(client, atlas["near"])
        db.execute(update(Hold).values(state=HoldState.CANCELLED, closed_at=now()))
        db.commit()

        assert client.get(HOLDS, headers=_session(client)).json() == {"waiting": []}

    def test_cancelling_leaves_the_queue_closed_by_nobody(self, client, db, joined, atlas):
        _all_out(db, atlas)
        _ask(client, atlas["near"])
        hold = db.scalars(select(Hold.id)).one()

        res = client.delete(f"{HOLDS}/{hold}", headers=_session(client))

        assert res.status_code == 204
        row = db.execute(select(Hold.state, Hold.closed_by_user_id)).one()
        assert tuple(row) == (HoldState.CANCELLED, None)

    @pytest.mark.parametrize("case", ["another patrons", "no longer waiting", "unknown"])
    def test_cancelling_a_hold_that_is_not_this_patrons_to_cancel_is_not_found(
        self, client, db, two, atlas, case
    ):
        _all_out(db, atlas)
        _ask_as(client, "ben.o" if case == "another patrons" else "anna.k", atlas["near"])
        hold = db.scalars(select(Hold.id)).one()
        if case == "no longer waiting":
            db.execute(update(Hold).values(state=HoldState.CANCELLED, closed_at=now()))
            db.commit()

        target = hold + 1 if case == "unknown" else hold
        res = client.delete(f"{HOLDS}/{target}", headers=_session(client, "anna.k"))

        assert res.status_code == 404
        assert db.scalar(select(Hold.closed_by_user_id)) is None

    def test_another_patrons_hold_stays_waiting_after_a_refused_cancel(self, client, db, two, atlas):
        _all_out(db, atlas)
        _ask_as(client, "ben.o", atlas["near"])
        hold = db.scalars(select(Hold.id)).one()

        client.delete(f"{HOLDS}/{hold}", headers=_session(client, "anna.k"))

        assert db.scalar(select(Hold.state)) == HoldState.WAITING

    def test_a_second_ask_while_waiting_is_refused_as_already_requested(self, client, db, joined, atlas):
        _all_out(db, atlas)
        _ask(client, atlas["near"])

        res = _ask(client, atlas["far"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "already_requested")

    def test_an_ask_while_waiting_is_refused_once_a_copy_is_back_in(self, client, db, joined, atlas):
        # The queue's refusal (`lending.place_hold`) is reached only with every
        # copy out; a copy back in before the desk fills the queue is put aside
        # first, so only `circulation.may_file` reading the waiting hold refuses.
        _all_out(db, atlas)
        _ask(client, atlas["near"])
        back_in = {"state": PickupState.CANCELLED, "closed_at": now()}
        db.execute(update(Pickup).where(Pickup.book_id == atlas["near"]).values(**back_in))
        db.commit()

        res = _ask(client, atlas["far"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "already_requested")

    def test_a_waiting_hold_counts_against_the_request_limit(self, client, db, joined, atlas):
        _limit(db, 1)
        _all_out(db, atlas)
        _ask(client, atlas["near"])

        res = _ask(client, atlas["other"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "request_limit")

    def test_withdrawing_by_a_copy_leaves_the_queue(self, client, db, joined, atlas):
        _all_out(db, atlas)
        headers = _session(client)
        client.post(REQUESTS, json={"book_id": atlas["near"]}, headers=headers)

        res = client.post(WITHDRAW, json={"book_id": atlas["far"]}, headers=headers)

        assert res.status_code == 204
        assert _waiting(db) == []

    def test_a_title_no_copy_of_which_is_lent_is_refused_as_not_holdable(self, client, db, joined, atlas):
        never = {"lending": LendingWillingness.NEVER}
        db.execute(update(Book).where(Book.id.in_([atlas["near"], atlas["far"]])).values(**never))
        db.commit()

        res = _ask(client, atlas["near"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "not_holdable")
        assert _waiting(db) == []

    def test_a_patron_with_the_title_out_is_refused_as_already_having_it(
        self, client, admin, db, joined, atlas
    ):
        _lend(db, admin["user"]["id"], joined, "", book=db.get(Book, atlas["near"]))
        a_pickup(db, atlas["far"])

        res = _ask(client, atlas["far"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "already_has_it")

    def test_a_patron_with_the_title_out_has_no_second_copy_put_aside_while_one_is_in(
        self, client, admin, db, joined, atlas
    ):
        _lend(db, admin["user"]["id"], joined, "", book=db.get(Book, atlas["near"]))

        res = _ask(client, atlas["far"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "already_has_it")
        assert _put_aside(db) == []


class TestAPatronSetsTheDatesOfTheirHold:
    """`PUT /api/patron/holds/{id}` (ticket 843): the patron suspends a hold
    until a date and sets the last day they still want the title, their place
    kept; and what a reader with no session sees of a queue."""

    def test_a_suspended_hold_keeps_its_place_and_is_passed_over_when_a_copy_comes_in(
        self, client, db, two, atlas
    ):
        _all_out(db, atlas)
        _ask_as(client, "ben.o", atlas["near"])
        _ask_as(client, "anna.k", atlas["near"])
        bens = _session(client, "ben.o")
        held = db.scalar(select(Hold.id).where(Hold.patron_id == two[1]))
        until = (now() + timedelta(days=10)).date()

        res = client.put(f"{HOLDS}/{held}", json={"suspended_until": until.isoformat()}, headers=bens)
        _back_in_and_captured(db, atlas["near"])

        assert res.status_code == 200
        assert [(row["position"], row["suspended_until"]) for row in res.json()["waiting"]] == [
            (1, until.isoformat())
        ]
        assert client.get(HOLDS, headers=_session(client, "anna.k")).json() == {"waiting": []}
        assert [row["position"] for row in client.get(HOLDS, headers=bens).json()["waiting"]] == [1]

    def test_the_dates_are_written_as_sent_so_a_null_clears_one(self, client, db, joined, atlas):
        _all_out(db, atlas)
        _ask(client, atlas["near"])
        held = db.scalar(select(Hold.id))
        later = (now() + timedelta(days=30)).date().isoformat()
        client.put(
            f"{HOLDS}/{held}",
            json={"suspended_until": later, "not_wanted_after": later},
            headers=_session(client),
        )

        res = client.put(f"{HOLDS}/{held}", json={"not_wanted_after": later}, headers=_session(client))

        assert [(row["suspended_until"], row["not_wanted_after"]) for row in res.json()["waiting"]] == [
            (None, later)
        ]

    def test_a_not_wanted_after_date_already_past_is_refused_and_the_hold_waits_on(
        self, client, db, joined, atlas
    ):
        _all_out(db, atlas)
        _ask(client, atlas["near"])
        held = db.scalar(select(Hold.id))
        yesterday = (now() - timedelta(days=1)).date().isoformat()

        res = client.put(f"{HOLDS}/{held}", json={"not_wanted_after": yesterday}, headers=_session(client))

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "date_past")
        assert db.execute(select(Hold.state, Hold.not_wanted_after)).one() == (HoldState.WAITING, None)

    def test_a_pause_running_past_the_not_wanted_after_date_is_refused(self, client, db, joined, atlas):
        _all_out(db, atlas)
        _ask(client, atlas["near"])
        held = db.scalar(select(Hold.id))
        end = (now() + timedelta(days=5)).date()
        dates = {
            "suspended_until": (end + timedelta(days=1)).isoformat(),
            "not_wanted_after": end.isoformat(),
        }

        res = client.put(f"{HOLDS}/{held}", json=dates, headers=_session(client))

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "pause_after_end")
        assert db.execute(select(Hold.suspended_until, Hold.not_wanted_after)).one() == (None, None)

    def test_a_pause_ending_on_the_not_wanted_after_date_is_kept(self, client, db, joined, atlas):
        _all_out(db, atlas)
        _ask(client, atlas["near"])
        held = db.scalar(select(Hold.id))
        end = (now() + timedelta(days=5)).date().isoformat()

        res = client.put(
            f"{HOLDS}/{held}",
            json={"suspended_until": end, "not_wanted_after": end},
            headers=_session(client),
        )

        assert [(row["suspended_until"], row["not_wanted_after"]) for row in res.json()["waiting"]] == [
            (end, end)
        ]

    @pytest.mark.parametrize("case", ["another patrons", "no longer waiting", "unknown"])
    def test_setting_the_dates_of_a_hold_that_is_not_this_patrons_is_not_found(
        self, client, db, two, atlas, case
    ):
        _all_out(db, atlas)
        _ask_as(client, "ben.o" if case == "another patrons" else "anna.k", atlas["near"])
        held = db.scalar(select(Hold.id))
        if case == "no longer waiting":
            db.execute(update(Hold).values(state=HoldState.CANCELLED, closed_at=now()))
            db.commit()
        later = (now() + timedelta(days=5)).date().isoformat()

        target = held + 1 if case == "unknown" else held
        res = client.put(
            f"{HOLDS}/{target}", json={"suspended_until": later}, headers=_session(client, "anna.k")
        )

        # The body tells this route's 404 from a path no route answers.
        assert (res.status_code, res.json()) == (404, {"detail": "Hold not found"})
        assert db.scalar(select(Hold.suspended_until)) is None

    def test_a_pause_past_the_cap_an_admin_set_is_refused_422_and_the_hold_waits_unpaused(
        self, client, db, joined, atlas
    ):
        settings_store.set_value(db, SettingKey.HOLD_PAUSE_MAX_DAYS, "10")
        db.commit()
        _all_out(db, atlas)
        _ask(client, atlas["near"])
        held = db.scalar(select(Hold.id))
        later = (now() + timedelta(days=11)).date().isoformat()

        res = client.put(f"{HOLDS}/{held}", json={"suspended_until": later}, headers=_session(client))

        assert (res.status_code, [entry["type"] for entry in res.json()["detail"]]) == (
            422,
            [lending.PAUSE_TOO_LONG],
        )
        assert db.execute(select(Hold.state, Hold.suspended_until)).one() == (HoldState.WAITING, None)

    def test_with_no_cap_set_a_pause_may_end_ninety_days_ahead_and_no_later(self, client, db, joined, atlas):
        _all_out(db, atlas)
        _ask(client, atlas["near"])
        held = db.scalar(select(Hold.id))
        today = now().date()

        answers = [
            client.put(
                f"{HOLDS}/{held}",
                json={"suspended_until": (today + timedelta(days=days)).isoformat()},
                headers=_session(client),
            ).status_code
            for days in (90, 91)
        ]

        assert answers == [200, 422]

    def test_a_reader_with_no_session_reads_only_on_loan_of_a_title_with_a_queue(
        self, client, db, joined, atlas
    ):
        settings_store.set_value(db, SettingKey.PUBLIC_AVAILABILITY_ENABLED, "true")
        db.commit()
        _all_out(db, atlas)
        _ask(client, atlas["near"])

        res = client.get(f"/api/public/books/{atlas['near']}/availability")

        assert res.json() == {"status": "on_loan"}


def _back_in_and_captured(db, book_id) -> None:
    """The somebody else's pickup on this copy cancelled, and the copy offered to its title's queue."""
    db.execute(
        update(Pickup).where(Pickup.book_id == book_id).values(state=PickupState.CANCELLED, closed_at=now())
    )
    lending.capture(db, db.get(Book, book_id), now(), library_today=now().date())
    db.commit()


def _ask_as(client, username, book_id):
    return client.post(REQUESTS, json={"book_id": book_id}, headers=_session(client, username))


WITHDRAW = "/api/patron/requests/withdraw"


class TestAPatronWithdrawsARequest:
    """The patron's own bound on a copy put aside: withdrawing frees it at once."""

    def test_withdrawing_frees_the_copy_for_the_next_ask(self, client, db, joined, atlas):
        headers = _session(client)
        assert client.post(REQUESTS, json={"book_id": atlas["far"]}, headers=headers).status_code == 201

        assert client.post(WITHDRAW, json={"book_id": atlas["far"]}, headers=headers).status_code == 204
        assert client.post(REQUESTS, json={"book_id": atlas["far"]}, headers=headers).status_code == 201
        assert db.scalars(select(Pickup.state).order_by(Pickup.id)).all() == [
            PickupState.CANCELLED,
            PickupState.REQUESTED,
        ]

    def test_a_pickup_the_desk_filed_is_not_the_patrons_to_withdraw(self, client, db, joined, atlas):
        a_pickup(db, atlas["near"], patron_id=joined)

        res = client.post(WITHDRAW, json={"book_id": atlas["near"]}, headers=_session(client))

        assert res.status_code == 404
        assert db.scalars(select(Pickup.state)).all() == [PickupState.REQUESTED]


LIST = "/api/patron/list"


def _keep_as(client, username, book_id):
    return client.post(LIST, json={"book_id": book_id}, headers=_session(client, username))


def _list_of(client, username="anna.k") -> list[dict[str, Any]]:
    res = client.get(LIST, headers=_session(client, username))
    assert res.status_code == 200, res.text
    titles: list[dict[str, Any]] = res.json()["titles"]
    return titles


class TestAPatronsPrivateList:
    """A signed in patron keeps titles on a list of their own (ticket 886)."""

    def test_a_vendors_record_is_kept_only_once_its_set_is_published(self, client, db, joined, atlas):
        """Ticket 896, owner Q381: the patron's catalogue is the public one, so
        an unpublished set's record is not found, the same 404 as a private copy."""
        record_set_id = licensed(db, atlas["other"]).record_set_id

        hidden = _keep_as(client, "anna.k", atlas["other"])
        db.get(RecordSet, record_set_id).published = True
        db.commit()
        shown = _keep_as(client, "anna.k", atlas["other"])

        assert (hidden.status_code, shown.status_code) == (404, 200)

    def test_either_copy_of_a_title_keeps_one_entry_named_by_title_and_author_alone(
        self, client, joined, atlas
    ):
        first = _keep_as(client, "anna.k", atlas["near"])
        again = _keep_as(client, "anna.k", atlas["far"])

        assert (first.status_code, again.json()["id"]) == (200, first.json()["id"])
        listed = _list_of(client)
        assert [row["title"] for row in listed] == ["Atlas"]
        assert set(listed[0]) == {"id", "title", "author", "added_at"}

    def test_the_latest_kept_is_listed_first(self, client, joined, atlas, clock):
        _keep_as(client, "anna.k", atlas["near"])
        clock[0] += timedelta(minutes=1)
        _keep_as(client, "anna.k", atlas["other"])

        assert [row["title"] for row in _list_of(client)] == ["Dune", "Atlas"]

    def test_two_patrons_never_read_or_remove_each_others_titles(self, client, two, atlas):
        """Ben keeps Atlas too, so a read of every patron's rows would show anna his entry."""
        kept = _keep_as(client, "anna.k", atlas["near"]).json()["id"]
        _keep_as(client, "ben.o", atlas["other"])
        _keep_as(client, "ben.o", atlas["far"])

        removed = client.delete(f"{LIST}/{kept}", headers=_session(client, "ben.o"))

        assert removed.status_code == 404
        assert [row["id"] for row in _list_of(client, "anna.k")] == [kept]
        assert sorted(row["title"] for row in _list_of(client, "ben.o")) == ["Atlas", "Dune"]

    def test_a_copy_the_public_catalogue_does_not_show_is_not_found_and_keeps_nothing(
        self, client, db, joined, atlas
    ):
        db.execute(update(Book).where(Book.id == atlas["other"]).values(is_private=True))
        db.commit()

        res = _keep_as(client, "anna.k", atlas["other"])

        assert res.status_code == 404
        assert _list_of(client) == []

    def test_removing_a_title_takes_it_off_the_list(self, client, joined, atlas):
        kept = _keep_as(client, "anna.k", atlas["near"]).json()["id"]

        res = client.delete(f"{LIST}/{kept}", headers=_session(client))

        assert (res.status_code, _list_of(client)) == (204, [])

    @staticmethod
    def _atlas_set(db, atlas, **values: Any) -> None:
        db.execute(update(Book).where(Book.id.in_([atlas["near"], atlas["far"]])).values(**values))
        db.commit()

    def test_a_title_whose_copies_turned_private_is_not_listed_and_is_listed_again_once_public(
        self, client, db, joined, atlas
    ):
        _keep_as(client, "anna.k", atlas["near"])
        _keep_as(client, "anna.k", atlas["other"])

        self._atlas_set(db, atlas, is_private=True)
        hidden = [row["title"] for row in _list_of(client)]
        self._atlas_set(db, atlas, is_private=False)

        assert (hidden, [row["title"] for row in _list_of(client)]) == (["Dune"], ["Dune", "Atlas"])

    def test_a_title_whose_copies_were_trashed_is_not_listed(self, client, db, joined, atlas):
        _keep_as(client, "anna.k", atlas["near"])
        _keep_as(client, "anna.k", atlas["other"])

        self._atlas_set(db, atlas, deleted_at=now())

        assert [row["title"] for row in _list_of(client)] == ["Dune"]

    def test_no_title_is_listed_while_the_catalogue_is_unpublished(self, client, db, joined, atlas):
        _keep_as(client, "anna.k", atlas["near"])
        settings_store.set_value(db, SettingKey.PUBLIC_CATALOGUE_ENABLED, "false")
        db.commit()

        assert _list_of(client) == []

    def test_a_title_a_merge_moved_onto_a_private_keeper_is_not_listed(
        self, client, db, admin, joined, atlas
    ):
        _keep_as(client, "anna.k", atlas["near"])
        _keep_as(client, "anna.k", atlas["other"])
        keeper = Book(title="Dune", added_by_user_id=admin["user"]["id"], is_private=True)
        db.add(keeper)
        db.commit()
        loser = db.get(Book, atlas["other"])

        folding.fold(db, keeper, [loser])
        db.delete(loser)
        db.commit()

        assert [row["title"] for row in _list_of(client)] == ["Atlas"]

    def test_a_title_kept_twice_at_once_answers_the_entry_the_first_wrote(
        self, client, joined, atlas, monkeypatch
    ):
        first = _keep_as(client, "anna.k", atlas["near"]).json()["id"]
        looked_up = routers.patron._entry_for
        calls: list[int] = []

        def not_yet_written(*args: Any) -> PatronListEntry | None:
            # The first lookup misses as it would for a tap racing the first,
            # so the insert meets the unique index.
            calls.append(1)
            return None if len(calls) == 1 else looked_up(*args)

        monkeypatch.setattr(routers.patron, "_entry_for", not_yet_written)
        again = _keep_as(client, "anna.k", atlas["far"])

        assert (again.status_code, again.json()["id"]) == (200, first)
        assert [row["title"] for row in _list_of(client)] == ["Atlas"]

    def test_the_bound_counts_only_this_patrons_own_titles(self, client, two, atlas, monkeypatch):
        monkeypatch.setattr(routers.patron, "PATRON_LIST_MAX", 1)
        _keep_as(client, "ben.o", atlas["other"])

        assert _keep_as(client, "anna.k", atlas["near"]).status_code == 200

    def test_a_title_the_catalogue_hides_does_not_count_against_the_bound(
        self, client, db, joined, atlas, monkeypatch
    ):
        monkeypatch.setattr(routers.patron, "PATRON_LIST_MAX", 1)
        _keep_as(client, "anna.k", atlas["near"])
        self._atlas_set(db, atlas, is_private=True)

        assert _keep_as(client, "anna.k", atlas["other"]).status_code == 200

    def test_adds_past_the_hourly_ceiling_are_refused(self, client, joined, atlas, monkeypatch):
        two = SlidingWindowLimiter(RateLimit(max_attempts=2, window_seconds=3600))
        monkeypatch.setattr(routers.patron, "patron_list_limiter", two)

        codes = [_keep_as(client, "anna.k", atlas["near"]).status_code for _ in range(3)]

        assert codes == [200, 200, 429]

    def test_a_full_list_refuses_the_next_title_and_keeps_the_ones_there(
        self, client, joined, atlas, monkeypatch
    ):
        monkeypatch.setattr(routers.patron, "PATRON_LIST_MAX", 1)
        _keep_as(client, "anna.k", atlas["near"])

        res = _keep_as(client, "anna.k", atlas["other"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "list_full")
        assert [row["title"] for row in _list_of(client)] == ["Atlas"]


REPORTS = "/api/patron/reports"


def _reports(db) -> list[tuple[int, int, str]]:
    columns = (RecordReport.book_id, RecordReport.patron_id, RecordReport.body)
    rows = db.execute(select(*columns).order_by(RecordReport.id))
    return [tuple(row) for row in rows]


class TestAPatronReportsAProblemWithARecord:
    """Ticket 887: a signed in patron's report is stored for staff, by the copy it names."""

    def test_a_report_on_a_copy_the_catalogue_shows_is_stored_with_its_patron_trimmed(
        self, client, db, joined, atlas
    ):
        body = {"book_id": atlas["far"], "body": "  Wrong year. "}

        res = client.post(REPORTS, json=body, headers=_session(client))

        assert res.status_code == 204, res.text
        assert _reports(db) == [(atlas["far"], joined, "Wrong year.")]

    def test_a_private_copy_is_a_404_and_stores_nothing(self, client, admin, db, joined, atlas):
        private = a_private_copy_of(client, admin["headers"], db, atlas["other"])

        res = client.post(REPORTS, json={"book_id": private, "body": "Wrong year."}, headers=_session(client))

        assert (res.status_code, _reports(db)) == (404, [])

    @pytest.mark.parametrize("body", ["   ", "x" * 1001])
    def test_a_blank_or_overlong_report_is_refused(self, client, db, joined, atlas, body):
        res = client.post(REPORTS, json={"book_id": atlas["far"], "body": body}, headers=_session(client))

        assert (res.status_code, _reports(db)) == (422, [])

    def test_the_sixth_report_in_an_hour_is_a_429(self, client, db, joined, atlas):
        headers = _session(client)
        bodies = [{"book_id": atlas["far"], "body": f"Fault {n}"} for n in range(6)]
        sent = [client.post(REPORTS, json=body, headers=headers).status_code for body in bodies]

        assert (sent, len(_reports(db))) == ([204] * 5 + [429], 5)

    def test_a_refused_report_counts_against_the_hour_as_well(self, client, admin, db, joined, atlas):
        headers = _session(client)
        private = a_private_copy_of(client, admin["headers"], db, atlas["other"])
        refused = [
            client.post(REPORTS, json={"book_id": private, "body": f"Fault {n}"}, headers=headers).status_code
            for n in range(5)
        ]

        res = client.post(REPORTS, json={"book_id": atlas["far"], "body": "Wrong year."}, headers=headers)

        assert (refused, res.status_code, _reports(db)) == ([404] * 5, 429, [])


SUGGESTIONS = "/api/patron/suggestions"


@pytest.fixture
def taking(db, library) -> None:
    """Purchase suggestions switched on."""
    settings_store.set_value(db, SettingKey.PURCHASE_SUGGESTIONS_ENABLED, "true")
    db.commit()


class TestAPatronSuggestsATitleToBuy:
    """Ticket 879, Q401: a suggestion is stored as typed, never as a book, and read back with its state."""

    def test_a_suggestion_is_stored_trimmed_and_never_as_a_book(self, client, db, joined, taking):
        books = db.scalar(select(func.count()).select_from(Book))
        body = {"title": "  Middlemarch ", "author": " ", "note": "For the reading group."}

        res = client.post(SUGGESTIONS, json=body, headers=_session(client))

        assert res.status_code == 201, res.text
        columns = (PurchaseSuggestion.patron_id, PurchaseSuggestion.title, PurchaseSuggestion.author)
        stored = db.execute(select(*columns))
        assert (stored.all(), db.scalar(select(func.count()).select_from(Book))) == (
            [(joined, "Middlemarch", None)],
            books,
        )

    def test_the_patron_reads_their_suggestions_latest_first_with_the_state_staff_set(
        self, client, db, joined, taking
    ):
        headers = _session(client)
        first = client.post(SUGGESTIONS, json={"title": "Middlemarch"}, headers=headers).json()
        client.post(SUGGESTIONS, json={"title": "Bleak House"}, headers=headers)
        db.get(PurchaseSuggestion, first["id"]).state = SuggestionState.ORDERED
        db.commit()

        listed = client.get(SUGGESTIONS, headers=headers).json()["suggestions"]

        assert [(row["title"], row["state"]) for row in listed] == [
            ("Bleak House", "suggested"),
            ("Middlemarch", "ordered"),
        ]

    def test_another_patrons_suggestion_is_not_listed(self, client, db, joined, taking):
        other = Patron(card_number="C9", surname="Roe")
        db.add(other)
        db.flush()
        db.add(PurchaseSuggestion(patron_id=other.id, title="Not mine", suggested_at=now()))
        db.commit()

        assert client.get(SUGGESTIONS, headers=_session(client)).json() == {"suggestions": []}

    def test_with_the_switch_off_both_routes_are_404_and_nothing_is_stored(self, client, db, joined):
        headers = _session(client)

        answers = (
            client.get(SUGGESTIONS, headers=headers).status_code,
            client.post(SUGGESTIONS, json={"title": "Middlemarch"}, headers=headers).status_code,
        )

        assert (answers, db.scalars(select(PurchaseSuggestion)).all()) == ((404, 404), [])

    @pytest.mark.parametrize("title", ["   ", "x" * 501])
    def test_a_blank_or_overlong_title_is_refused(self, client, db, joined, taking, title):
        res = client.post(SUGGESTIONS, json={"title": title}, headers=_session(client))

        assert (res.status_code, db.scalars(select(PurchaseSuggestion)).all()) == (422, [])

    @pytest.mark.parametrize(("field", "size"), [("author", 501), ("note", 1001)])
    def test_an_overlong_author_or_note_is_refused(self, client, db, joined, taking, field, size):
        body = {"title": "Middlemarch", field: "x" * size}

        res = client.post(SUGGESTIONS, json=body, headers=_session(client))

        assert (res.status_code, db.scalars(select(PurchaseSuggestion)).all()) == (422, [])

    def test_control_characters_leave_the_title_and_author_on_one_line_and_the_note_keeps_its_lines(
        self, client, db, joined, taking
    ):
        body = {
            "title": "Middle\x01march\nVol. 1",
            "author": "George\x1b Eliot\r\n",
            "note": "Two\x07\r\nlines",
        }

        res = client.post(SUGGESTIONS, json=body, headers=_session(client))

        assert res.status_code == 201, res.text
        columns = (PurchaseSuggestion.title, PurchaseSuggestion.author, PurchaseSuggestion.note)
        assert db.execute(select(*columns)).all() == [("Middlemarch Vol. 1", "George Eliot", "Two\nlines")]

    def test_both_routes_are_a_403_to_a_session_opened_at_a_lectern(self, client, admin, db, joined, taking):
        hall = _lectern_token(client, admin)
        headers = _bearer(_sign_in_at(client, hall)) | _at(hall)

        answers = (
            client.get(SUGGESTIONS, headers=headers).status_code,
            client.post(SUGGESTIONS, json={"title": "Middlemarch"}, headers=headers).status_code,
        )

        assert (answers, db.scalars(select(PurchaseSuggestion)).all()) == ((403, 403), [])

    def test_the_sixth_suggestion_in_an_hour_is_a_429(self, client, db, joined, taking):
        headers = _session(client)
        bodies = [{"title": f"Title {n}"} for n in range(6)]
        sent = [client.post(SUGGESTIONS, json=body, headers=headers).status_code for body in bodies]

        assert (sent, len(db.scalars(select(PurchaseSuggestion)).all())) == ([201] * 5 + [429], 5)


FEES = "/api/patron/fees"


@pytest.fixture
def charging(db, admin, two) -> int:
    """Fees in force at 50 cents a late day for everybody, with no limit; the rule's id.

    A ten day loan period with two renewals, so a renewal from the card is allowed.
    """
    circulation.set_rule(db, _rule(10))
    for key, value in [
        (SettingKey.FEES_ENABLED, "true"),
        (SettingKey.FEE_CURRENCY, "EUR"),
        (SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna"),
    ]:
        settings_store.set_value(db, key, value)
    rule = fees.set_rule(
        db, (None, None), FeeTermsIn(amount_minor=50, per=FeePer.DAY), admin["user"]["id"], now()
    )
    db.commit()
    return rule.id


def _late(db, adder_id, patron_id, rule_id, title, *, days=5, book=None, **copy) -> int:
    """An open loan of `title` to the patron, `days` past due and stamped with `rule_id`."""
    loan_id = _lend(db, adder_id, patron_id, title, book=book, **copy)
    loan = db.get(Loan, loan_id)
    loan.due_at = now() - timedelta(days=days)
    loan.fee_rule_id = rule_id
    db.commit()
    return loan_id


def _returned_late(client, admin, db, patron_id, rule_id, title, **copy) -> int:
    """A late loan of `title` brought back at the desk, so its fee is frozen; the loan's id."""
    loan = _late(db, admin["user"]["id"], patron_id, rule_id, title, **copy)
    assert client.put(f"/api/loans/{loan}/return", headers=admin["headers"]).status_code == 200
    db.expire_all()
    return loan


def _pay(db, admin, patron_id, fee_id, amount) -> None:
    payment = fees.Payment(
        total_minor=amount, method=PaymentMethod.CASH, request_key=f"k{fee_id}", fee_ids=[fee_id]
    )
    fees.pay(db, patron_id, payment, db.get(User, admin["user"]["id"]), False, now())
    db.commit()


def _fee_on(db, loan_id) -> Fee:
    return db.scalars(select(Fee).where(Fee.loan_id == loan_id)).one()


def _block_at(db, minor: int) -> None:
    settings_store.set_value(db, SettingKey.FEE_BLOCK_AT_MINOR, str(minor))
    db.commit()


class TestALateSelfRenewalSuspends:
    """A patron renewing their own late loan under suspending terms is suspended for the late
    days so far, as the fee is frozen under fees (owner, Q411 of ticket 858), and no fee rule
    is stamped on the loan, so its return charges nothing."""

    @pytest.fixture
    def late(self, db, admin, two, charging) -> int:
        """Fees in force and terms suspending a day a late day, at most 30; a loan three days late."""
        circulation.set_rule(
            db, dataclasses.replace(_rule(10), suspension_days_per_late_day=1, suspension_max_days=30)
        )
        db.commit()
        return _late(db, admin["user"]["id"], two[0], None, "Kept long", days=3)

    @staticmethod
    def _suspensions(db) -> list[str]:
        db.expire_all()
        return [block.reason for block in db.query(PatronBlock) if block.kind == PatronBlockKind.SUSPENSION]

    def test_the_renewal_suspends_for_the_late_days_and_stamps_no_fee_rule(self, client, db, late):
        res = client.post(f"{CARD}/{late}/renew", headers=_session(client, "anna.k"))

        assert res.status_code == 200, res.text
        [reason] = self._suspensions(db)
        assert reason.startswith("Days late: 3.")
        assert db.get(Loan, late).fee_rule_id is None

    def test_the_return_after_the_renewal_charges_nothing_and_suspends_no_more(self, client, admin, db, late):
        client.post(f"{CARD}/{late}/renew", headers=_session(client, "anna.k"))

        assert client.put(f"/api/loans/{late}/return", headers=admin["headers"]).status_code == 200

        assert (len(self._suspensions(db)), db.query(Fee).count()) == (1, 0)


class TestMyFees:
    """The patron's own money on their record (ticket 831 phase 7)."""

    def test_two_patrons_never_see_each_others_fees_on_one_copy(self, client, admin, db, two, charging):
        anna = _returned_late(client, admin, db, two[0], charging, "Shared")
        book = db.get(Book, db.get(Loan, anna).book_id)
        ben = _late(db, admin["user"]["id"], two[1], charging, "Shared", book=book, days=2)
        client.put(f"/api/loans/{ben}/return", headers=admin["headers"])

        mine = client.get(FEES, headers=_session(client, "anna.k")).json()

        assert [fee["id"] for fee in mine["fees"]] == [_fee_on(db, anna).id]
        assert mine["owed_minor"] == _fee_on(db, anna).amount_minor

    def test_two_patrons_charged_on_different_copies_each_read_only_their_own_fee_and_title(
        self, client, admin, db, two, charging
    ):
        _returned_late(client, admin, db, two[0], charging, "Anna's late")
        _returned_late(client, admin, db, two[1], charging, "Ben's late")

        bodies = {
            name: client.get(FEES, headers=_session(client, name)).json() for name in ("anna.k", "ben.o")
        }

        seen = {name: [fee["title"] for fee in body["fees"]] for name, body in bodies.items()}

        assert seen == {"anna.k": ["Anna's late"], "ben.o": ["Ben's late"]}

    def test_a_fee_on_a_copy_since_removed_names_no_title(self, client, admin, db, two, charging):
        gone = _returned_late(client, admin, db, two[0], charging, "Removed")
        _returned_late(client, admin, db, two[0], charging, "Kept")
        db.get(Loan, gone).book.deleted_at = now()
        db.commit()

        body = client.get(FEES, headers=_session(client, "anna.k")).json()

        assert sorted((fee["title"] or "") for fee in body["fees"]) == ["", "Kept"]

    def test_a_private_copys_title_shows_to_its_borrower_and_never_its_location(
        self, client, admin, db, two, charging
    ):
        _returned_late(client, admin, db, two[0], charging, "Diary", is_private=True, location="Hall B")
        _late(db, admin["user"]["id"], two[0], charging, "Journal", is_private=True, location="Hall B")

        res = client.get(FEES, headers=_session(client, "anna.k"))

        body = res.json()
        assert ([fee["title"] for fee in body["fees"]], [late["title"] for late in body["late"]]) == (
            ["Diary"],
            ["Journal"],
        )
        assert "Hall B" not in res.text

    def test_no_fees_response_names_a_category_or_who_took_or_waived(self, client, admin, db, two, charging):
        """Charged under a rule keyed to the patron's own category, so its name is there to leak."""
        staff = db.get(Patron, two[0]).category_id
        rule = fees.set_rule(
            db, (staff, None), FeeTermsIn(amount_minor=50, per=FeePer.DAY), admin["user"]["id"], now()
        )
        db.commit()
        loan = _returned_late(client, admin, db, two[0], rule.id, "Paid")
        _pay(db, admin, two[0], _fee_on(db, loan).id, 50)
        fees.waive(db, _fee_on(db, loan), None, "Hardship benefit", db.get(User, admin["user"]["id"]), now())
        db.commit()

        res = client.get(FEES, headers=_session(client, "anna.k"))

        # The paid and waived fee is in the answer, so an absence below is the
        # fields' and not an empty or refused response's.
        (fee,) = res.json()["fees"]
        assert (fee["paid_minor"], fee["forgiven_minor"] > 0) == (50, True)
        named = ("Staff", admin["user"]["username"], "Hardship")
        assert [value for value in named if value in res.text] == []

    def test_a_late_loan_shows_its_estimate_and_terms_and_the_balance_leaves_it_out(
        self, client, admin, db, two, charging
    ):
        _late(db, admin["user"]["id"], two[0], charging, "Out", days=5)

        body = client.get(FEES, headers=_session(client, "anna.k")).json()

        (late,) = body["late"]
        assert (late["so_far_minor"] > 0, late["terms"]["amount_minor"], late["terms"]["per"]) == (
            True,
            50,
            "day",
        )
        assert (body["owed_minor"], body["fees"], body["blocked"]) == (0, [], False)

    def test_receipts_and_refunds_show_with_no_one_who_took_or_gave_them(
        self, client, admin, db, two, charging
    ):
        till = db.get(User, admin["user"]["id"])
        patron = db.get(Patron, two[0])
        loan = _lend(db, till.id, patron.id, "Lost")
        (fee,) = fees.charge_loss(
            db, db.get(Loan, loan), fees.Replacement(900, ReplacementSource.TYPED), till.id, now()
        )
        db.commit()
        _pay(db, admin, patron.id, fee.id, 900)
        fees.found(db, db.get(Loan, loan).book, till, now())
        refunding = fees.Refunding(
            fee_id=fee.id, amount_minor=900, method=PaymentMethod.CASH, request_key="r1"
        )
        fees.give_refund(db, patron.id, refunding, till, False, now())
        db.commit()

        body = client.get(FEES, headers=_session(client, "anna.k")).json()

        (receipt,) = body["receipts"]
        (refund,) = body["refunds"]
        assert (receipt["lines"], refund["fee_id"], refund["amount_minor"]) == (
            [{"fee_id": fee.id, "amount_minor": 900}],
            fee.id,
            900,
        )

    def test_a_forgetting_patrons_late_return_is_charged_and_keeps_its_title(
        self, client, admin, db, two, charging
    ):
        client.put(FORGETTING, json={"forgets_returned_loans": True}, headers=_session(client, "anna.k"))

        loan = _returned_late(client, admin, db, two[0], charging, "Late")

        body = client.get(FEES, headers=_session(client, "anna.k")).json()
        assert db.get(Loan, loan).loaned_to_patron_id is None
        assert [(fee["title"], fee["owed_minor"] > 0) for fee in body["fees"]] == [("Late", True)]

    def test_forget_keeps_an_unsettled_fees_title_and_clears_a_settled_ones(
        self, client, admin, db, two, charging
    ):
        owed = _returned_late(client, admin, db, two[0], charging, "Owed")
        paid = _returned_late(client, admin, db, two[0], charging, "Paid")
        _pay(db, admin, two[0], _fee_on(db, paid).id, _fee_on(db, paid).amount_minor)
        headers = _session(client, "anna.k")

        client.put(FORGETTING, json={"forgets_returned_loans": True}, headers=headers)

        body = client.get(FEES, headers=headers).json()
        assert {fee["id"]: fee["title"] for fee in body["fees"]} == {
            _fee_on(db, owed).id: "Owed",
            db.scalars(select(Fee.id).where(Fee.patron_id == two[0], Fee.loan_id.is_(None))).one(): None,
        }

    def test_paying_off_a_forgotten_loans_fee_clears_its_title(self, client, admin, db, two, charging):
        client.put(FORGETTING, json={"forgets_returned_loans": True}, headers=_session(client, "anna.k"))
        loan = _returned_late(client, admin, db, two[0], charging, "Late")
        fee = _fee_on(db, loan)

        _pay(db, admin, two[0], fee.id, fee.amount_minor)

        db.expire_all()
        assert db.get(Fee, fee.id).loan_id is None

    def test_waiving_a_forgotten_loans_fee_clears_its_title(self, client, admin, db, two, charging):
        client.put(FORGETTING, json={"forgets_returned_loans": True}, headers=_session(client, "anna.k"))
        loan = _returned_late(client, admin, db, two[0], charging, "Late")
        fee = _fee_on(db, loan)

        fees.waive(db, fee, None, "Goodwill", db.get(User, admin["user"]["id"]), now())
        db.commit()

        db.expire_all()
        assert db.get(Fee, fee.id).loan_id is None

    def test_a_fee_paid_while_the_loan_is_out_loses_its_title_at_a_forgetting_return(
        self, client, admin, db, two, charging
    ):
        headers = _session(client, "anna.k")
        client.put(FORGETTING, json={"forgets_returned_loans": True}, headers=headers)
        loan = _late(db, admin["user"]["id"], two[0], charging, "Out", days=5)
        assert client.post(f"{CARD}/{loan}/renew", headers=headers).status_code == 200
        fee = _fee_on(db, loan)
        _pay(db, admin, two[0], fee.id, fee.amount_minor)

        assert client.put(f"/api/loans/{loan}/return", headers=admin["headers"]).status_code == 200

        db.expire_all()
        assert db.get(Fee, fee.id).loan_id is None

    def test_a_paid_replacement_not_yet_found_keeps_its_loan_when_forgotten(
        self, client, admin, db, two, charging
    ):
        till = db.get(User, admin["user"]["id"])
        loan = _lend(db, till.id, two[0], "Lost")
        (fee,) = fees.charge_loss(
            db, db.get(Loan, loan), fees.Replacement(900, ReplacementSource.TYPED), till.id, now()
        )
        lending.close_as_lost(db.get(Loan, loan), now(), till.id)
        db.commit()
        _pay(db, admin, two[0], fee.id, 900)
        # A paid late fee forgotten in the same switch, which loses its loan:
        # the replacement keeping its own is the exception, not a forget that
        # cuts nothing.
        late = _fee_on(db, _returned_late(client, admin, db, two[0], charging, "Late"))
        _pay(db, admin, two[0], late.id, late.amount_minor)

        client.put(FORGETTING, json={"forgets_returned_loans": True}, headers=_session(client, "anna.k"))

        db.expire_all()
        assert (db.get(Fee, fee.id).loan_id, db.get(Fee, late.id).loan_id) == (loan, None)

    def test_the_patrons_renew_of_a_late_loan_freezes_first(self, client, admin, db, two, charging):
        loan = _late(db, admin["user"]["id"], two[0], charging, "Out", days=5)

        headers = _session(client, "anna.k")

        assert client.post(f"{CARD}/{loan}/renew", headers=headers).status_code == 200

        # Read back through the patron's own fees: frozen before the due date
        # moved, so the late days are owed and the loan is late no longer.
        body = client.get(FEES, headers=headers).json()
        assert ([fee["late_days"] for fee in body["fees"]], body["late"]) == ([5], [])

    def test_the_patrons_renew_held_at_a_passed_hard_due_date_freezes_no_fee(
        self, client, admin, db, two, charging
    ):
        """Ticket 855, Q318: the due date stays, so a fee frozen now would be
        charged again at the return."""
        circulation.set_rule(
            db, dataclasses.replace(_rule(10), hard_due_on=(now() - timedelta(days=2)).date())
        )
        db.commit()
        loan = _late(db, admin["user"]["id"], two[0], charging, "Out", days=5)
        headers = _session(client, "anna.k")

        res = client.post(f"{CARD}/{loan}/renew", headers=headers)

        body = client.get(FEES, headers=headers).json()
        assert (res.json()["at_hard_due_date"], body["fees"]) == (True, [])

    def test_the_patrons_renew_at_the_limit_is_fee_blocked_and_writes_nothing(
        self, client, admin, db, two, charging
    ):
        _block_at(db, 100)
        loan = _late(db, admin["user"]["id"], two[0], charging, "Out", days=5)

        res = client.post(f"{CARD}/{loan}/renew", headers=_session(client, "anna.k"))

        db.expire_all()
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "fee_blocked")
        assert (db.scalars(select(Fee)).all(), db.get(Loan, loan).renewals) == ([], 0)

    def test_the_patrons_renew_stamps_the_terms_they_borrow_under_now(self, client, admin, db, two, charging):
        loan = _lend(db, admin["user"]["id"], two[0], "Out")
        later = fees.set_rule(
            db, (None, None), FeeTermsIn(amount_minor=80, per=FeePer.DAY), admin["user"]["id"], now()
        )
        db.commit()

        client.post(f"{CARD}/{loan}/renew", headers=_session(client, "anna.k"))

        db.expire_all()
        assert db.get(Loan, loan).fee_rule_id == later.id

    def test_a_place_in_a_queue_is_refused_at_the_limit(self, client, admin, db, joined, atlas):
        _all_out(db, atlas)
        for key, value in [
            (SettingKey.FEES_ENABLED, "true"),
            (SettingKey.FEE_CURRENCY, "EUR"),
            (SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna"),
            (SettingKey.FEE_BLOCK_AT_MINOR, "500"),
        ]:
            settings_store.set_value(db, key, value)
        fees.charge_by_hand(
            db, db.get(Patron, joined), 500, "Lost card", db.get(User, admin["user"]["id"]), now()
        )
        db.commit()

        res = _ask(client, atlas["near"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "fee_blocked")
        assert _waiting(db) == []


def _declare_lost(client, admin, loan_id: int, amount_minor: int | None = None) -> None:
    """Declared lost at the desk by the admin, typing the replacement when `amount_minor` is given."""
    body = None if amount_minor is None else {"amount_minor": amount_minor}
    res = client.post(f"/api/loans/{loan_id}/lost", json=body, headers=admin["headers"])
    assert res.status_code == 200, res.text


GUARANTEED = "/api/patron/guaranteed"


def _child_of(db, guarantor_id: int, client, admin) -> int:
    """A patron with no account, Kim Kern, whom `guarantor_id` answers for (ticket 885); their id."""
    kim = _patron(client, admin, db, "K1", "Kim Kern")
    db.get(Patron, kim).guarantor_id = guarantor_id
    db.commit()
    return kim


class TestWhatAGuarantorReads:
    """The guarantor sees the child's loans and fees (owner, Q403), and nothing else of them."""

    def test_the_guarantor_reads_the_childs_open_loan_and_fee_and_nobody_else_does(
        self, client, admin, db, two, charging
    ):
        kim = _child_of(db, two[0], client, admin)
        _lend(db, admin["user"]["id"], kim, "Out")
        back = _returned_late(client, admin, db, kim, charging, "Back late")

        theirs = client.get(GUARANTEED, headers=_session(client, "anna.k")).json()
        others = client.get(GUARANTEED, headers=_session(client, "ben.o")).json()

        (child,) = theirs["guaranteed"]
        assert (child["name"], _titles(child, "loans")) == ("Kim", ["Out"])
        assert [fee["title"] for fee in child["fees"]] == ["Back late"]
        assert child["owed_minor"] == _fee_on(db, back).amount_minor
        assert others["guaranteed"] == []

    def test_a_fee_paid_off_is_not_shown_to_the_guarantor(self, client, admin, db, two, charging):
        kim = _child_of(db, two[0], client, admin)
        fee = _fee_on(db, _returned_late(client, admin, db, kim, charging, "Back late"))
        _pay(db, admin, kim, fee.id, fee.amount_minor)

        (child,) = client.get(GUARANTEED, headers=_session(client, "anna.k")).json()["guaranteed"]

        assert (child["fees"], child["owed_minor"], child["loans"]) == ([], 0, [])

    def test_the_guarantor_is_served_the_childs_name_loans_and_fees_and_no_patron_id(
        self, client, admin, db, two
    ):
        _child_of(db, two[0], client, admin)

        (child,) = client.get(GUARANTEED, headers=_session(client, "anna.k")).json()["guaranteed"]

        assert set(child) == {"name", "loans", "fees", "owed_minor"}

    def test_a_private_copy_lent_to_the_child_reads_to_the_guarantor_as_on_the_childs_card(
        self, client, admin, member, db, two
    ):
        """Q405: the guarantor answers for the loan, so it is titled as the child reads it, never placed."""
        kim = _child_of(db, two[0], client, admin)
        _lend(db, member["user"]["id"], kim, "Kept close", is_private=True, location="Study, top shelf")

        res = client.get(GUARANTEED, headers=_session(client, "anna.k"))

        (child,) = res.json()["guaranteed"]
        assert _titles(child, "loans") == ["Kept close"]
        assert "Study" not in res.text

    def test_a_session_opened_at_a_lectern_reads_nothing_of_the_child(self, client, admin, db, two):
        """A Lectern stands in a public room, and the child's debt is not the room's to read."""
        _child_of(db, two[0], client, admin)
        hall = _lectern_token(client, admin)

        res = client.get(GUARANTEED, headers=_bearer(_sign_in_at(client, hall)) | _at(hall))

        assert (res.status_code, "Kim" in res.text) == (403, False)


def _claim(client, admin, loan_id: int) -> None:
    res = client.post(f"/api/loans/{loan_id}/claim", headers=admin["headers"])
    assert res.status_code == 200, res.text


class TestLostAndClaimedOnMyCard:
    """A loan declared lost or claimed returned, as its patron reads it (ticket 844 phase 7)."""

    def test_a_lost_loan_shows_under_history_as_lost_on_its_patrons_card_alone(self, client, admin, db, two):
        loan = _lend(db, admin["user"]["id"], two[0], "Gone")
        _declare_lost(client, admin, loan)

        annas = client.get(CARD, headers=_session(client, "anna.k")).json()
        bens = client.get(CARD, headers=_session(client, "ben.o")).json()

        (row,) = annas["history"]
        assert (row["title"], row["lost_at"] is not None, row["lost_at"] == row["returned_at"]) == (
            "Gone",
            True,
            True,
        )
        assert (annas["open"], bens["open"], bens["history"]) == ([], [], [])

    def test_a_loan_back_on_the_shelf_carries_no_lost_date(self, client, admin, db, two):
        _lend(db, admin["user"]["id"], two[0], "Back", back_days_ago=2)

        card = client.get(CARD, headers=_session(client, "anna.k")).json()

        assert [row["lost_at"] for row in card["history"]] == [None]

    def test_a_claimed_loan_stays_out_with_its_claim_date_and_is_no_longer_overdue(
        self, client, admin, db, two
    ):
        loan = _lend(db, admin["user"]["id"], two[0], "Said back")
        db.get(Loan, loan).due_at = now() - timedelta(days=3)
        db.commit()
        _claim(client, admin, loan)

        card = client.get(CARD, headers=_session(client, "anna.k")).json()

        (row,) = card["open"]
        assert (row["title"], row["claimed_returned_at"] is not None, row["overdue"]) == (
            "Said back",
            True,
            False,
        )

    def test_a_lost_private_copy_shows_its_title_to_its_borrower_and_never_its_location(
        self, client, admin, db, two
    ):
        loan = _lend(db, admin["user"]["id"], two[0], "Diary", is_private=True, location="Hall B")
        _declare_lost(client, admin, loan)

        res = client.get(CARD, headers=_session(client, "anna.k"))

        assert _titles(res.json(), "history") == ["Diary"]
        assert "Hall B" not in res.text

    def test_no_card_or_fees_answer_names_who_declared_or_claimed_or_where_a_charge_came_from(
        self, client, admin, db, two, charging
    ):
        lost = _lend(db, admin["user"]["id"], two[0], "Gone")
        claimed = _lend(db, admin["user"]["id"], two[0], "Said back")
        _declare_lost(client, admin, lost, amount_minor=900)
        _claim(client, admin, claimed)
        headers = _session(client, "anna.k")

        card = client.get(CARD, headers=headers)
        fees_answer = client.get(FEES, headers=headers)

        # The lost loan, its claimed sibling and the typed charge are all in the
        # answers, so an absence below is the fields' and not an empty answer's.
        assert (_titles(card.json(), "history"), _titles(card.json(), "open")) == (["Gone"], ["Said back"])
        assert [(fee["kind"], fee["amount_minor"]) for fee in fees_answer.json()["fees"]] == [
            ("replacement", 900)
        ]
        named = (admin["user"]["username"], "typed", "lost_by", "claimed_by", "replacement_source")
        assert [value for value in named if value in card.text + fees_answer.text] == []

    def test_a_forgetting_patrons_lost_loan_keeps_its_title_on_an_unsettled_charge(
        self, client, admin, db, two, charging
    ):
        headers = _session(client, "anna.k")
        client.put(FORGETTING, json={"forgets_returned_loans": True}, headers=headers)
        loan = _lend(db, admin["user"]["id"], two[0], "Gone")
        _declare_lost(client, admin, loan, amount_minor=900)

        card = client.get(CARD, headers=headers).json()
        body = client.get(FEES, headers=headers).json()

        assert card["history"] == []
        assert [(fee["kind"], fee["title"], fee["owed_minor"]) for fee in body["fees"]] == [
            ("replacement", "Gone", 900)
        ]


class TestValidUntil:
    """Q57: the registration's end on the patron's own screen only where cards print it."""

    def _expiring(self, db, patron_id) -> None:
        db.get(Patron, patron_id).expires_on = date(2027, 6, 30)
        db.commit()

    def test_valid_until_is_absent_with_the_setting_off(self, client, db, two):
        self._expiring(db, two[0])

        assert client.get(ME, headers=_session(client, "anna.k")).json()["valid_until"] is None

    def test_valid_until_is_the_registrations_end_with_the_setting_on(self, client, db, two):
        self._expiring(db, two[0])
        settings_store.set_value(db, SettingKey.CARD_SHOWS_VALID_UNTIL, "true")
        db.commit()

        assert client.get(ME, headers=_session(client, "anna.k")).json()["valid_until"] == "2027-06-30"


class TestMyCardListsARefusedTypedCardRequest:
    """A card typed at a Lectern that filed nothing reaches its holder's card (Q291)."""

    def test_the_holders_card_lists_the_title_and_why(self, client, db, joined):
        circulation.refuse_typed_request(db, joined, "Dune", "request_limit", now())
        db.commit()

        listed = client.get(CARD, headers=_session(client)).json()["refused_requests"]

        assert [(row["title"], row["refusal"]) for row in listed] == [("Dune", "request_limit")]

    def test_another_patrons_refusal_is_not_listed(self, client, db, joined):
        other = Patron(card_number="C9", surname="Ben Roe")
        db.add(other)
        db.flush()
        circulation.refuse_typed_request(db, other.id, "Dune", "request_limit", now())
        db.commit()

        assert client.get(CARD, headers=_session(client)).json()["refused_requests"] == []


CONTACT = "/api/patron/contact"
EMAIL = f"{CONTACT}/email"
CONFIRM = f"{EMAIL}/confirm"


@pytest.fixture
def anna(db, joined) -> int:
    """`anna.k`'s record with every contact detail on it; the patron's id."""
    patron = db.get(Patron, joined)
    patron.email, patron.phone, patron.city = "anna@example.org", "+43 664 1", "Wien"
    db.commit()
    return joined


def _code_mailed(body: str) -> str:
    return body.split("Your code is: ")[1].split()[0]


def _ask_for(client, headers, address="new@example.org", password=GOOD):
    return client.post(EMAIL, json={"email": address, "password": password}, headers=headers)


def _contact_routes() -> list[tuple[str, str]]:
    return [(method, path) for method, path in _session_routes() if path.startswith(CONTACT)]


@pytest.mark.usefixtures("anna")
class TestMyContact:
    def test_a_patron_at_home_reads_their_own_contact(self, client):
        res = client.get(CONTACT, headers=_session(client))

        assert res.status_code == 200, res.text
        assert res.json() == {
            "email": "anna@example.org",
            "phone": "+43 664 1",
            "street": None,
            "house_number": None,
            "postcode": None,
            "city": "Wien",
            "pending_email": None,
            "email_by_code": False,
        }

    def test_every_contact_route_is_a_403_to_a_session_opened_at_a_lectern(self, client, admin):
        hall = _lectern_token(client, admin)
        headers = _bearer(_sign_in_at(client, hall)) | _at(hall)
        bodies = {
            "PATCH": {"phone": "+1"},
            "POST": {"email": "x@example.org", "password": GOOD, "code": "AAAA"},
        }

        answers = {
            client.request(method, path, json=bodies.get(method), headers=headers).status_code
            for method, path in _contact_routes()
        }

        assert answers == {403}
        assert _contact_routes()

    def test_the_me_answer_names_the_patron_and_the_cards_last_four_and_no_contact(self, client, db, anna):
        db.get(Patron, anna).card_number = "LIB04711"
        db.commit()

        res = client.get(ME, headers=_session(client))

        body = res.json()
        assert (body["surname"], body["given_names"], body["card_last_four"]) == ("Anna Kern", None, "4711")
        assert "anna@example.org" not in res.text
        assert "LIB0" not in res.text

    @pytest.mark.parametrize("card", ["C1", "LIB2026"])
    def test_the_me_answer_sends_no_last_four_of_a_card_under_eight_characters(self, client, db, anna, card):
        db.get(Patron, anna).card_number = card
        db.commit()

        res = client.get(ME, headers=_session(client))

        assert res.json()["card_last_four"] is None

    def test_a_patron_sets_their_phone_and_address(self, client, db, anna, mail):
        res = client.patch(
            CONTACT,
            json={"phone": "+43 1 234", "street": "Lindengasse", "city": None},
            headers=_session(client),
        )

        assert res.status_code == 200, res.text
        patron = db.get(Patron, anna)
        db.refresh(patron)
        assert (patron.phone, patron.street, patron.city, patron.email) == (
            "+43 1 234",
            "Lindengasse",
            None,
            "anna@example.org",
        )

    def test_the_address_on_file_is_told_which_fields_changed_and_never_their_values(
        self, client, anna, mail
    ):
        client.patch(CONTACT, json={"phone": "+43 1 234", "street": "Lindengasse"}, headers=_session(client))

        [(to, _subject, body)] = mail
        assert to.recipients == ("anna@example.org",)
        named = ("phone number" in body, "postal address" in body, "email address" in body)
        assert named == (True, True, False)
        assert ("+43 1 234" in body, "Lindengasse" in body) == (False, False)

    @pytest.mark.parametrize("column", patron_access.OWN_CONTACT_COLUMNS)
    def test_every_contact_column_but_the_email_is_the_patrons_to_set(self, client, db, anna, column):
        res = client.patch(CONTACT, json={column: "1010"}, headers=_session(client))

        db.expire_all()
        assert (res.status_code, getattr(db.get(Patron, anna), column)) == (200, "1010")

    @pytest.mark.parametrize("field", ["email", "surname", "card_number", "category_id"])
    def test_any_field_but_phone_and_address_is_a_422_and_changes_nothing(self, client, db, anna, field):
        res = client.patch(CONTACT, json={"phone": "+1", field: "x"}, headers=_session(client))

        db.expire_all()
        assert (res.status_code, db.get(Patron, anna).phone) == (422, "+43 664 1")

    def test_an_email_change_mails_a_code_to_the_new_address_alone_and_keeps_the_old(
        self, client, db, anna, mail
    ):
        headers = _session(client)

        res = _ask_for(client, headers)

        db.expire_all()
        assert res.status_code == 202, res.text
        assert [config.recipients for config, _s, _b in mail] == [("new@example.org",)]
        assert db.get(Patron, anna).email == "anna@example.org"
        shown = client.get(CONTACT, headers=headers).json()
        assert (shown["email"], shown["pending_email"]) == ("anna@example.org", "new@example.org")

    @pytest.mark.usefixtures("cheap")
    def test_an_email_change_asked_with_a_wrong_password_mails_nothing_and_counts(
        self, client, db, anna, mail
    ):
        headers = _session(client)

        answers = [_ask_for(client, headers, password="wrong-guess") for _ in range(10)]
        _forget_the_process_limiter()

        assert {(res.status_code, res.json()["detail"]["code"]) for res in answers} == {
            (400, "wrong_password")
        }
        assert mail == []
        assert client.get(CONTACT, headers=headers).json()["pending_email"] is None
        assert _sign_in(client).status_code == 429

    def test_the_code_makes_the_address_theirs_and_the_old_one_is_told_without_the_new(
        self, client, db, anna, mail
    ):
        headers = _session(client)
        _ask_for(client, headers)

        res = client.post(CONFIRM, json={"code": _code_mailed(mail[0][2])}, headers=headers)

        db.expire_all()
        assert (res.status_code, res.json()["email"], res.json()["pending_email"]) == (
            200,
            "new@example.org",
            None,
        )
        assert db.get(Patron, anna).email == "new@example.org"
        (to, subject, body) = mail[1]
        assert (to.recipients, subject) == (
            ("anna@example.org",),
            "Your email address at the library was changed",
        )
        assert "new@example.org" not in body

    def test_a_wrong_code_is_a_400_and_the_old_address_stays(self, client, db, anna, mail):
        headers = _session(client)
        _ask_for(client, headers)

        res = client.post(CONFIRM, json={"code": "AAAA-BBBB-CCCC"}, headers=headers)

        db.expire_all()
        assert (res.status_code, db.get(Patron, anna).email) == (400, "anna@example.org")
        assert len(mail) == 1

    def test_a_code_an_hour_old_confirms_nothing(self, client, db, anna, mail, clock):
        headers = _session(client)
        _ask_for(client, headers)
        clock[0] += patron_access.EMAIL_CODE_TTL

        res = client.post(CONFIRM, json={"code": _code_mailed(mail[0][2])}, headers=_session(client))

        db.expire_all()
        assert (res.status_code, db.get(Patron, anna).email) == (400, "anna@example.org")

    def test_a_second_ask_ends_the_first_code(self, client, db, anna, mail):
        headers = _session(client)
        _ask_for(client, headers, "first@example.org")
        _ask_for(client, headers, "second@example.org")

        first = client.post(CONFIRM, json={"code": _code_mailed(mail[0][2])}, headers=headers)
        second = client.post(CONFIRM, json={"code": _code_mailed(mail[1][2])}, headers=headers)

        assert (first.status_code, second.status_code, second.json()["email"]) == (
            400,
            200,
            "second@example.org",
        )

    def test_an_admins_email_edit_ends_the_patrons_waiting_code(self, client, db, admin, anna, mail):
        headers = _session(client)
        _ask_for(client, headers)
        desk = client.patch(
            f"/api/patrons/{anna}", json={"email": "desk@example.org"}, headers=admin["headers"] | HTTPS
        )

        res = client.post(CONFIRM, json={"code": _code_mailed(mail[0][2])}, headers=headers)

        db.expire_all()
        assert (desk.status_code, res.status_code, db.get(Patron, anna).email) == (
            200,
            400,
            "desk@example.org",
        )

    def test_a_confirmed_email_change_ends_a_reset_code_mailed_to_the_old_address(self, client, anna, mail):
        _forgot(client, "anna.k")
        reset_code = _code_in(mail[0][2])
        headers = _session(client)
        _ask_for(client, headers)
        client.post(CONFIRM, json={"code": _code_mailed(mail[1][2])}, headers=headers)

        assert _reset(client, reset_code).status_code == 403

    def test_an_admins_email_edit_ends_a_reset_code_mailed_to_the_old_address(
        self, client, admin, anna, mail
    ):
        _forgot(client, "anna.k")
        reset_code = _code_in(mail[0][2])
        client.patch(
            f"/api/patrons/{anna}", json={"email": "desk@example.org"}, headers=admin["headers"] | HTTPS
        )

        assert _reset(client, reset_code).status_code == 403

    def test_a_code_confirms_once(self, client, anna, mail):
        headers = _session(client)
        _ask_for(client, headers)
        code = _code_mailed(mail[0][2])
        client.post(CONFIRM, json={"code": code}, headers=headers)

        assert client.post(CONFIRM, json={"code": code}, headers=headers).status_code == 400

    def test_without_a_mail_server_the_address_is_read_only_to_the_patron(self, client, db, anna):
        headers = _session(client)

        res = _ask_for(client, headers)

        db.expire_all()
        assert (res.status_code, db.get(Patron, anna).email) == (409, "anna@example.org")
        assert client.get(CONTACT, headers=headers).json()["email_by_code"] is False

    def test_a_patron_with_no_address_before_is_mailed_only_the_code(self, client, db, anna, mail):
        db.get(Patron, anna).email = None
        db.commit()
        headers = _session(client)
        _ask_for(client, headers)

        client.post(CONFIRM, json={"code": _code_mailed(mail[0][2])}, headers=headers)

        assert [config.recipients for config, _s, _b in mail] == [("new@example.org",)]

    def test_the_eleventh_ask_in_an_hour_is_a_429(self, client, anna, mail):
        headers = _session(client)
        answers = [_ask_for(client, headers).status_code for _ in range(11)]

        assert answers == [202] * 10 + [429]


def _logged(db) -> list[tuple[int, str]]:
    db.expire_all()
    return [(row.patron_id, row.kind) for row in db.query(PatronMessage).order_by(PatronMessage.id)]


class TestTheMessageLog:
    """Every mail sent to a patron is logged on their record once the server took it (ticket 891, Q353)."""

    def test_a_forgotten_password_mail_is_logged_as_a_reset_code(self, client, db, anna, mail):
        _forgot(client, "anna.k")

        assert _logged(db) == [(anna, "reset_code")]

    def test_a_reset_redeemed_logs_the_password_changed_notice(self, client, db, anna, mail):
        _forgot(client, "anna.k")

        _reset(client, _code_in(mail[0][2]))

        assert _logged(db) == [(anna, "reset_code"), (anna, "password_changed")]

    def test_a_password_changed_while_signed_in_logs_its_notice(self, client, db, anna, mail):
        body = {"old_password": GOOD, "password": NEW, "password_again": NEW}

        client.post("/api/patron/password", json=body, headers=_session(client))

        assert _logged(db) == [(anna, "password_changed")]

    def test_a_patrons_own_phone_change_logs_the_contact_notice(self, client, db, anna, mail):
        client.patch(CONTACT, json={"phone": "+43 1 234"}, headers=_session(client))

        assert _logged(db) == [(anna, "contact_changed")]

    def test_a_change_of_address_logs_its_code_and_then_the_old_address_told(self, client, db, anna, mail):
        headers = _session(client)
        _ask_for(client, headers)

        client.post(CONFIRM, json={"code": _code_mailed(mail[0][2])}, headers=headers)

        assert _logged(db) == [(anna, "email_code"), (anna, "email_changed")]

    def test_a_forgotten_password_mail_the_server_refused_is_not_logged(
        self, client, db, anna, mail, monkeypatch
    ):
        def refused(*_args: object) -> None:
            raise OSError("unreachable")

        monkeypatch.setattr(mailer, "send", refused)

        _forgot(client, "anna.k")

        assert _logged(db) == []


LIBRARY_CARD = "/api/patron/library-card"
FEED = "/api/patron/due-dates-feed"
DUE_DATES = "/api/patron/due-dates"
CHANGE = {"old_password": GOOD, "password": NEW, "password_again": NEW}


def _home_only_routes() -> list[tuple[str, str]]:
    return [(method, path) for method, path in _session_routes() if path in {LIBRARY_CARD, FEED}]


def _subscribe(client, headers) -> str:
    res = client.post(FEED, headers=headers)
    assert res.status_code == 200, res.text
    return res.json()["path"]


def _events(client, path) -> list[tuple[str, str]]:
    """The feed at `path` as each event's day and summary, fetched as a calendar app does: no session."""
    res = client.get(path, headers=HTTPS)
    assert (res.status_code, res.headers["content-type"].split(";")[0]) == (200, "text/calendar"), res.text
    lines = res.text.replace("\r\n ", "").split("\r\n")
    days = [line.removeprefix("DTSTART;VALUE=DATE:") for line in lines if line.startswith("DTSTART;")]
    summaries = [line.removeprefix("SUMMARY:") for line in lines if line.startswith("SUMMARY:")]
    return list(zip(days, summaries, strict=True))


def _due(when: datetime) -> tuple[str, str]:
    """A day as the feed names it and as the English due soon line writes it."""
    return when.strftime("%Y%m%d"), f"{when.day} {when:%B} {when.year}"


class TestMyCardOnMyPhone:
    def test_a_patron_at_home_reads_their_whole_card_and_its_bars(self, client, joined):
        res = client.get(LIBRARY_CARD, headers=_session(client))

        # Code 128 B for `C1`, a bar first: the start, `C`, `1`, the check symbol, the stop.
        start, c, one, check = [2, 1, 1, 2, 1, 4], [1, 3, 1, 3, 2, 1], [1, 2, 3, 2, 2, 1], [1, 1, 2, 4, 1, 2]
        stop = [2, 3, 3, 1, 1, 1, 2]
        assert res.json() == {"card_number": "C1", "bars": start + c + one + check + stop}

    def test_the_card_and_the_feed_routes_are_a_403_to_a_session_opened_at_a_lectern(
        self, client, admin, db, joined
    ):
        hall = _lectern_token(client, admin)
        headers = _bearer(_sign_in_at(client, hall)) | _at(hall)

        routes = _home_only_routes()

        answers = {client.request(method, path, headers=headers).status_code for method, path in routes}

        assert answers == {403}
        assert {method for method, _ in routes} == {"GET", "POST", "DELETE"}
        assert db.scalars(select(PatronAccount.due_feed_digest)).one() is None


class TestMyDueDatesFeed:
    def test_the_feed_lists_the_patrons_own_open_loans_on_their_due_days(self, client, admin, db, two):
        adder = admin["user"]["id"]
        due = db.get(Loan, _lend(db, adder, two[0], "Anna's out")).due_at
        _lend(db, adder, two[0], "Anna's back", back_days_ago=2)
        _lend(db, adder, two[1], "Ben's out")
        day, written = _due(due)

        events = _events(client, _subscribe(client, _session(client, "anna.k")))

        assert events == [(day, f"Anna's out: due {written}")]

    def test_two_subscribed_patrons_each_read_only_their_own_loans(self, client, admin, db, library):
        adder = admin["user"]["id"]
        # A patron with no account first, so no patron's id equals its account's.
        walk_in = _patron(client, admin, db, "C0", "Walk In")
        anna = _patron(client, admin, db, "C1", "Anna Kern", "anna.k")
        ben = _patron(client, admin, db, "C2", "Ben Ode", "ben.o")
        _lend(db, adder, walk_in, "Walk in's out")
        _lend(db, adder, ben, "Ben's out")
        day, written = _due(db.get(Loan, _lend(db, adder, anna, "Anna's out")).due_at)
        paths = [_subscribe(client, _session(client, name)) for name in ("anna.k", "ben.o")]

        feeds = [_events(client, path) for path in paths]

        assert feeds == [[(day, f"Anna's out: due {written}")], [(day, f"Ben's out: due {written}")]]

    def test_a_copy_removed_since_is_listed_untitled(self, client, admin, db, two):
        loan = db.get(Loan, _lend(db, admin["user"]["id"], two[0], "Gone now"))
        loan.book.deleted_at = now()
        db.commit()
        day, written = _due(loan.due_at)

        events = _events(client, _subscribe(client, _session(client, "anna.k")))

        assert events == [(day, f"Untitled: due {written}")]

    def test_the_address_is_answered_once_and_the_state_never_names_it(self, client, joined):
        headers = _session(client)
        before = client.get(FEED, headers=headers).json()
        path = _subscribe(client, headers)

        after = client.get(FEED, headers=headers)

        assert (before, after.json()) == ({"on": False, "path": None}, {"on": True, "path": None})
        assert path.rsplit("/", 1)[1] not in after.text

    def test_a_new_address_ends_the_one_before(self, client, joined):
        headers = _session(client)
        first = _subscribe(client, headers)
        second = _subscribe(client, headers)

        answers = [client.get(path, headers=HTTPS).status_code for path in (first, second)]

        assert answers == [404, 200]

    def test_stopping_the_feed_ends_its_address(self, client, joined):
        headers = _session(client)
        path = _subscribe(client, headers)

        assert client.delete(FEED, headers=headers).status_code == 204
        assert client.get(path, headers=HTTPS).status_code == 404
        assert client.get(FEED, headers=headers).json()["on"] is False

    def test_a_password_change_ends_the_feed(self, client, joined):
        headers = _session(client)
        path = _subscribe(client, headers)

        assert client.post("/api/patron/password", json=CHANGE, headers=headers).status_code == 204
        assert client.get(path, headers=HTTPS).status_code == 404

    def test_a_reset_ends_the_feed(self, client, admin, joined, mail):
        path = _subscribe(client, _session(client))

        assert _reset(client, _desk_slip(client, admin, joined)).status_code == 204
        assert client.get(path, headers=HTTPS).status_code == 404

    def test_the_stored_digest_opens_nothing(self, client, db, joined):
        path = _subscribe(client, _session(client))
        stored = db.scalars(select(PatronAccount.due_feed_digest)).one()

        assert client.get(f"{DUE_DATES}/{stored}", headers=HTTPS).status_code == 404
        assert client.get(path, headers=HTTPS).status_code == 200

    def test_the_feed_is_never_kept_by_a_cache(self, client, joined):
        path = _subscribe(client, _session(client))

        assert client.get(path, headers=HTTPS).headers["cache-control"] == "private, no-store"

    def test_outside_library_mode_the_address_is_not_found(self, client, db, joined):
        path = _subscribe(client, _session(client))
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")

        assert client.get(path, headers=HTTPS).status_code == 404

    def test_misses_count_nowhere_so_a_stranger_never_holds_a_live_feed_shut(
        self, client, joined, monkeypatch
    ):
        two = SlidingWindowLimiter(RateLimit(max_attempts=2, window_seconds=3600))
        monkeypatch.setattr(routers.patron, "due_feed_limiter", two)
        path = _subscribe(client, _session(client))

        nothing = [f"{DUE_DATES}/nothing{index}" for index in range(3)]

        codes = [client.get(where, headers=HTTPS).status_code for where in [*nothing, path]]

        assert codes == [404, 404, 404, 200]

    def test_a_live_feed_is_limited_per_feed(self, client, joined, monkeypatch):
        two = SlidingWindowLimiter(RateLimit(max_attempts=2, window_seconds=3600))
        monkeypatch.setattr(routers.patron, "due_feed_limiter", two)
        path = _subscribe(client, _session(client))

        codes = [client.get(where, headers=HTTPS).status_code for where in (path, path, f"{path}x", path)]

        assert codes == [200, 200, 404, 429]
