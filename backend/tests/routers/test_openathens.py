"""Tests for routers/openathens.py: the admin's settings, and a patron's session.

The patron's route takes its transport through `openathens_transport`,
replaced here by a recorded one, so nothing touches the network.
"""

import logging
from datetime import date, datetime

import pytest

import openathens
import routers.openathens as openathens_router
import settings_store
from enums import SettingKey
from main import app
from models import Patron, PatronCategory
from ratelimit import RateLimit, SlidingWindowLimiter
from tests.conftest import forget_any_encryption_key
from tests.routers.test_patron import HTTPS, _join, _session
from tests.test_openathens import URI, Recorded

URL = "/api/openathens/settings"
SESSION = "/api/patron/openathens/session"
SETTINGS = {"connection_uri": URI, "connection_id": "conn-1", "api_key": "oa-api-key"}


@pytest.fixture
def library(db) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")


@pytest.fixture
def configured(client, admin, library, encryption_key) -> None:
    assert client.put(URL, json=SETTINGS, headers=admin["headers"]).status_code == 200


@pytest.fixture
def transport():
    recorded = Recorded()
    app.dependency_overrides[openathens_router.openathens_transport] = lambda: recorded
    yield recorded
    app.dependency_overrides.pop(openathens_router.openathens_transport, None)


@pytest.fixture
def patron(client, admin, db, library) -> Patron:
    """A patron of category Child, joined and signed in as `anna.k`."""
    child = PatronCategory(name="Child", created_at=datetime(2026, 1, 1))
    db.add(child)
    db.flush()
    patron = Patron(card_number="C1", surname="Anna Kern", category_id=child.id)
    db.add(patron)
    db.commit()
    res = client.post(
        f"/api/patrons/{patron.id}/invite", json={"delivery": "slip"}, headers=admin["headers"] | HTTPS
    )
    assert _join(client, res.json()["invite_code"]).status_code == 201
    return patron


def _start(client):
    return client.post(SESSION, json={"return_data": "opaque-packet"}, headers=_session(client))


class TestTheSettings:
    def test_the_api_key_is_stored_sealed_and_never_read_back(self, client, admin, db, configured):
        body = client.get(URL, headers=admin["headers"]).json()
        assert body == {
            "connection_uri": URI,
            "connection_id": "conn-1",
            "has_api_key": True,
            "api_key_unreadable": False,
            "pseudonym_key_unreadable": False,
            "configured": True,
        }
        assert settings_store.in_force(db, SettingKey.OPENATHENS_API_KEY) == "oa-api-key"
        assert "oa-api-key" not in settings_store.get_raw(db, SettingKey.OPENATHENS_API_KEY)

    def test_the_pseudonym_key_is_drawn_once_and_kept_when_the_api_key_changes(
        self, client, admin, db, configured
    ):
        drawn = settings_store.in_force(db, SettingKey.OPENATHENS_PSEUDONYM_KEY)
        client.put(URL, json=SETTINGS | {"api_key": "another"}, headers=admin["headers"])
        assert len(bytes.fromhex(drawn)) == openathens.PSEUDONYM_KEY_BYTES
        assert settings_store.in_force(db, SettingKey.OPENATHENS_PSEUDONYM_KEY) == drawn

    def test_no_response_names_the_pseudonym_key(self, client, admin, db, configured):
        drawn = settings_store.in_force(db, SettingKey.OPENATHENS_PSEUDONYM_KEY)
        answers = [
            client.get(URL, headers=admin["headers"]).text,
            client.get("/api/settings", headers=admin["headers"]).text,
        ]
        assert [text for text in answers if drawn in text] == []

    def test_the_api_key_is_kept_when_not_sent(self, client, admin, db, configured):
        settings = {"connection_uri": URI, "connection_id": "conn-2"}
        assert client.put(URL, json=settings, headers=admin["headers"]).json()["configured"] is True
        assert settings_store.in_force(db, SettingKey.OPENATHENS_API_KEY) == "oa-api-key"

    @pytest.mark.parametrize(
        "uri",
        [
            "https://evil.example.org/api/v1/example.org/organisation/12345/local-auth/session",
            "http://login.openathens.net/api/v1/example.org/organisation/12345/local-auth/session",
            "https://login.openathens.net.example.org/api/v1/a/organisation/1/local-auth/session",
            "https://user:@login.openathens.net/api/v1/a/organisation/1/local-auth/session",
            "https://login-openathens.net/api/v1/a/organisation/1/local-auth/session",
            "https://login.openathens.net/api/v1/a/organisation/1/local-auth/session/elsewhere",
        ],
    )
    def test_a_connection_uri_off_openathens_session_address_is_refused(
        self, client, admin, db, library, encryption_key, uri
    ):
        res = client.put(URL, json=SETTINGS | {"connection_uri": uri}, headers=admin["headers"])
        assert res.status_code == 422
        assert settings_store.get_raw(db, SettingKey.OPENATHENS_API_KEY) == ""

    def test_an_api_key_with_no_encryption_key_is_a_conflict_and_writes_nothing(
        self, client, admin, db, library
    ):
        assert client.put(URL, json=SETTINGS, headers=admin["headers"]).status_code == 409
        assert settings_store.get_raw(db, SettingKey.OPENATHENS_CONNECTION_URI) == ""

    def test_an_api_key_sealed_under_a_lost_key_reads_unconfigured(self, client, admin, configured):
        forget_any_encryption_key()
        body = client.get(URL, headers=admin["headers"]).json()
        assert (body["has_api_key"], body["api_key_unreadable"], body["configured"]) == (True, True, False)

    def test_a_pseudonym_key_sealed_under_a_lost_key_is_said_before_a_save_draws_another(
        self, client, admin, configured
    ):
        forget_any_encryption_key()
        assert client.get(URL, headers=admin["headers"]).json()["pseudonym_key_unreadable"] is True

    def test_a_household_is_answered_404(self, client, admin):
        assert client.get(URL, headers=admin["headers"]).status_code == 404

    def test_a_member_is_refused(self, client, admin, member, library):
        assert client.get(URL, headers=member["headers"]).status_code == 403


class TestAPatronSession:
    def test_the_patron_is_sent_on_to_openathens_as_a_pseudonym_and_a_category(
        self, client, db, configured, transport, patron
    ):
        res = _start(client)
        assert res.status_code == 200, res.text
        assert res.json() == {"session_initiator_url": "https://login.openathens.net/saml/go"}
        _, body, _ = transport.asked[0]
        key = bytes.fromhex(settings_store.in_force(db, SettingKey.OPENATHENS_PSEUDONYM_KEY))
        assert body["uniqueUserIdentifier"] == openathens.pseudonym(key, patron.id)
        assert body["attributes"] == {"category": "Child"}
        assert "C1" not in str(body)
        assert "Kern" not in str(body)

    def test_an_expired_card_is_refused_and_nothing_is_sent(self, client, db, configured, transport, patron):
        patron.expires_on = date(2000, 1, 1)
        db.commit()
        res = _start(client)
        assert res.status_code == 403
        assert isinstance(res.json()["detail"], str)
        assert transport.asked == []

    def test_a_refusal_by_openathens_is_a_502(self, client, configured, transport, patron):
        transport.reply = openathens.Reply(403, b"{}")
        assert _start(client).status_code == 502

    def test_an_unconfigured_library_is_answered_404(self, client, library, transport, patron):
        assert _start(client).status_code == 404
        assert transport.asked == []

    def test_no_patron_session_is_a_401(self, client, configured, transport):
        res = client.post(SESSION, json={"return_data": "x"}, headers=HTTPS)
        assert res.status_code == 401

    def test_a_patron_registered_after_the_newest_is_erased_is_another_account_at_openathens(
        self, client, admin, configured, transport, patron
    ):
        """On SQLite a table without `AUTOINCREMENT` hands the erased id to the
        next patron, and the pseudonym is a digest of the id."""
        assert _start(client).status_code == 200
        assert client.delete(f"/api/patrons/{patron.id}", headers=admin["headers"]).status_code == 204
        newcomer = {"card_number": "C2", "surname": "Ott", "given_names": "Ben"}
        res = client.post("/api/patrons", json=newcomer, headers=admin["headers"])
        assert res.status_code == 201, res.text
        invite = client.post(
            f"/api/patrons/{res.json()['id']}/invite",
            json={"delivery": "slip"},
            headers=admin["headers"] | HTTPS,
        )
        assert _join(client, invite.json()["invite_code"], username="ben.o").status_code == 201

        sent = client.post(SESSION, json={"return_data": "opaque-packet"}, headers=_session(client, "ben.o"))

        assert sent.status_code == 200, sent.text
        erased, registered = (body["uniqueUserIdentifier"] for _, body, _ in transport.asked)
        assert registered != erased

    def test_asks_past_the_hourly_ceiling_are_refused_before_openathens_is_asked(
        self, client, configured, transport, patron, monkeypatch
    ):
        two = SlidingWindowLimiter(RateLimit(max_attempts=2, window_seconds=3600))
        monkeypatch.setattr(openathens_router, "openathens_session_limiter", two)
        headers = _session(client)

        codes = [
            client.post(SESSION, json={"return_data": "p"}, headers=headers).status_code for _ in range(3)
        ]

        assert codes == [200, 200, 429]
        assert len(transport.asked) == 2

    def test_one_patrons_ceiling_never_refuses_another_patron(
        self, client, admin, configured, transport, patron, monkeypatch
    ):
        one = SlidingWindowLimiter(RateLimit(max_attempts=1, window_seconds=3600))
        monkeypatch.setattr(openathens_router, "openathens_session_limiter", one)
        assert [_start(client).status_code for _ in range(2)] == [200, 429]
        other = {"card_number": "C2", "surname": "Ott", "given_names": "Ben"}
        res = client.post("/api/patrons", json=other, headers=admin["headers"])
        invite = client.post(
            f"/api/patrons/{res.json()['id']}/invite",
            json={"delivery": "slip"},
            headers=admin["headers"] | HTTPS,
        )
        assert _join(client, invite.json()["invite_code"], username="ben.o").status_code == 201

        sent = client.post(SESSION, json={"return_data": "p"}, headers=_session(client, "ben.o"))

        assert sent.status_code == 200, sent.text

    def test_a_refusal_logs_neither_the_api_key_nor_the_pseudonym(
        self, client, db, configured, transport, patron, caplog
    ):
        transport.reply = openathens.Reply(403, b"{}")
        with caplog.at_level(logging.WARNING, logger="endpaper.openathens"):
            assert _start(client).status_code == 502
        key = bytes.fromhex(settings_store.in_force(db, SettingKey.OPENATHENS_PSEUDONYM_KEY))
        logged = " ".join(
            f"{record.getMessage()} {vars(record)}"
            for record in caplog.records
            if record.name == "endpaper.openathens"
        )

        assert "openathens.session_refused" in logged
        assert "oa-api-key" not in logged
        assert openathens.pseudonym(key, patron.id) not in logged
