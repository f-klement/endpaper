"""Tests for routers/patron_validation.py: the door a proxy asks, and the admin's switch and callers."""

import pytest

import notifications
import patron_access
import routers.patron_validation
import settings_store
from accounts import now
from auth import hash_password
from enums import PasswordSetVia, SettingKey
from models import Patron, PatronAccount, PatronSignInFailure
from ratelimit import RateLimit, SlidingWindowLimiter

DOOR = "/api/patron-validation/check"
ADMIN = "/api/patron-validation"
HTTPS = {"X-Forwarded-Proto": "https"}
GOOD = "lantern-oak-river"


@pytest.fixture
def library(db) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")


@pytest.fixture
def account(db, library) -> PatronAccount:
    patron = Patron(card_number="C1", surname="Anna Kern", email="anna@example.org")
    db.add(patron)
    db.flush()
    row = PatronAccount(
        patron_id=patron.id,
        username="anna.k",
        password_hash=hash_password(GOOD),
        password_set_at=now(),
        password_set_via=PasswordSetVia.INVITE.value,
        created_at=now(),
    )
    db.add(row)
    db.commit()
    return row


@pytest.fixture
def secret(client, admin, db, library) -> str:
    """The secret of a caller just added, with the door switched on."""
    settings_store.set_value(db, SettingKey.PATRON_VALIDATION_ENABLED, "true")
    return _add(client, admin, "EZproxy").json()["secret"]


def _add(client, admin, name):
    return client.post(f"{ADMIN}/callers", json={"name": name}, headers=admin["headers"])


def _ask(client, secret, user="C1", password=GOOD, headers=HTTPS, ip=None):
    """A form post in the shape EZproxy's external script method sends."""
    data = {"secret": secret, "user": user, "pass": password} | ({"ip": ip} if ip is not None else {})
    return client.post(DOOR, data=data, headers=headers)


def _limit(monkeypatch, name, attempts):
    limiter = SlidingWindowLimiter(RateLimit(max_attempts=attempts, window_seconds=60))
    monkeypatch.setattr(routers.patron_validation, name, limiter)


@pytest.mark.usefixtures("account")
class TestTheDoor:
    def test_the_right_card_and_password_answer_valid_and_nothing_else(self, client, secret):
        res = _ask(client, secret)

        assert res.status_code == 200
        assert res.headers["content-type"].startswith("text/plain")
        assert res.text == "+VALID\n"

    def test_a_wrong_password_answers_invalid_and_nothing_else(self, client, secret):
        res = _ask(client, secret, password="wrong-guess")

        assert res.status_code == 200
        assert res.text == "+INVALID\n"

    def test_a_no_does_not_read_as_a_yes_to_ezproxy(self):
        """EZproxy reads a reply as valid if it holds `+VALID` or `webchkpass`, case folded."""
        no = routers.patron_validation.INVALID.lower()

        assert "+valid" not in no
        assert "webchkpass" not in no

    def test_a_secret_that_is_no_caller_s_is_a_401(self, client, secret):
        assert _ask(client, secret + "x").status_code == 401

    def test_a_removed_caller_s_secret_is_a_401(self, client, admin, secret):
        caller_id = client.get(ADMIN, headers=admin["headers"]).json()["callers"][0]["id"]
        client.delete(f"{ADMIN}/callers/{caller_id}", headers=admin["headers"])

        assert _ask(client, secret).status_code == 401

    def test_the_door_is_a_404_while_its_switch_is_off(self, client, db, secret):
        settings_store.set_value(db, SettingKey.PATRON_VALIDATION_ENABLED, "false")

        assert _ask(client, secret).status_code == 404

    def test_the_door_is_a_404_over_plain_http(self, client, secret):
        assert _ask(client, secret, headers={}).status_code == 404

    def test_the_door_is_a_404_outside_library_mode(self, client, db, secret):
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")

        assert _ask(client, secret).status_code == 404

    def test_a_caller_past_its_minute_is_a_429_and_another_caller_still_answers(
        self, client, admin, secret, monkeypatch
    ):
        monkeypatch.setattr(
            routers.patron_validation,
            "patron_validation_limiter",
            SlidingWindowLimiter(RateLimit(max_attempts=1, window_seconds=60)),
        )
        other = _add(client, admin, "Second proxy").json()["secret"]
        _ask(client, secret)

        assert _ask(client, secret).status_code == 429
        assert _ask(client, other).text == "+VALID\n"

    def test_one_source_past_its_minute_spends_none_of_the_caller_s_and_another_source_answers(
        self, client, secret, monkeypatch
    ):
        _limit(monkeypatch, "patron_validation_source_limiter", 1)
        _limit(monkeypatch, "patron_validation_limiter", 2)
        _ask(client, secret, ip="203.0.113.7")

        assert _ask(client, secret, ip="203.0.113.7").status_code == 429
        assert _ask(client, secret, ip="198.51.100.2").text == "+VALID\n"

    def test_two_addresses_in_one_ipv6_64_are_one_source(self, client, secret, monkeypatch):
        _limit(monkeypatch, "patron_validation_source_limiter", 1)
        _ask(client, secret, ip="2001:db8:1:2::a")

        assert _ask(client, secret, ip="2001:db8:1:2:ffff::b").status_code == 429

    def test_an_ip_that_is_no_address_is_a_400(self, client, secret):
        assert _ask(client, secret, ip="203.0.113.999").status_code == 400

    def test_the_hundredth_failure_in_an_hour_pages_the_admins_from_the_door(
        self, client, db, secret, monkeypatch
    ):
        pages = []
        monkeypatch.setattr(
            notifications, "page_admins_off_the_request", lambda subject, _text: pages.append(subject)
        )
        db.add(
            PatronSignInFailure(
                key=patron_access._DEPLOYMENT_KEY,
                last_failed_at=now(),
                window_started_at=now(),
                in_window=patron_access.PAGE_AFTER - 1,
            )
        )
        db.commit()

        _ask(client, secret, password="wrong-guess")

        assert pages == ["Patron sign in: many failures"]

    def test_a_secret_refused_spends_nothing_of_a_caller_s_minute(self, client, secret, monkeypatch):
        monkeypatch.setattr(
            routers.patron_validation,
            "patron_validation_limiter",
            SlidingWindowLimiter(RateLimit(max_attempts=1, window_seconds=60)),
        )
        _ask(client, "not-a-caller")

        assert _ask(client, secret).text == "+VALID\n"


class TestTheAdminSide:
    def test_a_caller_s_secret_is_answered_once_and_never_listed(self, client, admin, library):
        added = _add(client, admin, "EZproxy")
        listed = client.get(ADMIN, headers=admin["headers"]).json()

        assert added.status_code == 201
        assert len(added.json()["secret"]) >= 43
        assert listed["callers"] == [{key: value for key, value in added.json().items() if key != "secret"}]

    def test_a_name_another_caller_has_is_a_409(self, client, admin, library):
        _add(client, admin, "EZproxy")

        res = _add(client, admin, "EZproxy")

        assert res.status_code == 409
        assert res.json()["detail"]["code"] == "caller_name_taken"

    def test_the_switch_is_stored_and_answered_off_by_default(self, client, admin, library):
        before = client.get(ADMIN, headers=admin["headers"]).json()["enabled"]
        body = {"enabled": True, "sip2_enabled": False}
        after = client.put(ADMIN, json=body, headers=admin["headers"]).json()["enabled"]

        assert (before, after) == (False, True)

    def test_the_sip2_switch_is_stored_apart_and_answered_off_by_default(self, client, admin, library):
        before = client.get(ADMIN, headers=admin["headers"]).json()
        body = {"enabled": False, "sip2_enabled": True}
        after = client.put(ADMIN, json=body, headers=admin["headers"]).json()

        assert (before["sip2_enabled"], after["sip2_enabled"], after["enabled"]) == (False, True, False)

    def test_another_admins_sip2_change_survives_the_door_switch_sent_alone(self, client, admin, library):
        """The screen read SIP2 off; another admin turned it on since; the screen sends its own switch.

        SIP2 is on when the lone switch arrives, so a write of the absent switch as off shows.
        """
        client.put(ADMIN, json={"enabled": False, "sip2_enabled": False}, headers=admin["headers"])
        client.put(ADMIN, json={"sip2_enabled": True}, headers=admin["headers"])

        after = client.put(ADMIN, json={"enabled": True}, headers=admin["headers"]).json()

        assert (after["enabled"], after["sip2_enabled"]) == (True, True)

    def test_removing_a_caller_that_is_not_there_is_a_404(self, client, admin, library):
        assert client.delete(f"{ADMIN}/callers/999", headers=admin["headers"]).status_code == 404

    def test_a_member_is_a_403(self, client, member, library):
        assert client.get(ADMIN, headers=member["headers"]).status_code == 403

    def test_an_admin_in_a_household_is_a_404(self, client, admin):
        assert client.get(ADMIN, headers=admin["headers"]).status_code == 404
