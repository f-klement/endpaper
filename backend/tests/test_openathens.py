"""Tests for openathens.py: what a session request says about a patron, and how an answer is read.

The client is driven through a recorded transport shaped as OpenAthens'
documentation gives the exchange. The one test of `HttpTransport` uses `respx`
with a resolver double. Nothing here touches the network.
"""

import asyncio
import json
from collections.abc import Mapping
from typing import Any

import pytest
import respx

import openathens
import settings_store
from enums import SettingKey

URI = "https://login.openathens.net/api/v1/example.org/organisation/12345/local-auth/session"
KEY = bytes(range(32))
FOUND = openathens.Connection(URI, "conn-1", "oa-api-key", KEY)


def run(coroutine):
    return asyncio.run(coroutine)


class Recorded:
    """A transport answering one reply and keeping what it was asked."""

    def __init__(self, status: int = 201, body: Any = None) -> None:
        document = {"sessionInitiatorUrl": "https://login.openathens.net/saml/go", "expiry": "2026-12-15"}
        self.reply = openathens.Reply(status, json.dumps(document if body is None else body).encode())
        self.asked: list[tuple[str, Mapping[str, Any], str]] = []

    async def post(self, url: str, body: Mapping[str, Any], api_key: str) -> openathens.Reply:
        self.asked.append((url, body, api_key))
        return self.reply


def _start(transport, *, patron_id=7, category="Child"):
    return run(
        openathens.start_session(
            FOUND, transport, patron_id=patron_id, category=category, return_data="opaque-packet"
        )
    )


class TestWhatIsSent:
    def test_a_patron_is_a_pseudonym_and_a_category_and_nothing_else(self):
        transport = Recorded()
        _start(transport)
        url, body, api_key = transport.asked[0]
        assert (url, api_key) == (URI, "oa-api-key")
        name = openathens.pseudonym(KEY, 7)
        assert body == {
            "connectionID": "conn-1",
            "uniqueUserIdentifier": name,
            "displayName": name,
            "returnData": "opaque-packet",
            "attributes": {"category": "Child"},
        }

    def test_a_patron_with_no_category_is_sent_no_attribute(self):
        transport = Recorded()
        _start(transport, category=None)
        assert transport.asked[0][1]["attributes"] == {}

    def test_the_pseudonym_holds_across_sessions_and_differs_by_patron_and_by_key(self):
        assert openathens.pseudonym(KEY, 7) == openathens.pseudonym(KEY, 7)
        assert openathens.pseudonym(KEY, 7) != openathens.pseudonym(KEY, 8)
        assert openathens.pseudonym(KEY, 7) != openathens.pseudonym(bytes(32), 7)

    def test_the_pseudonym_is_no_plain_digest_of_the_id(self):
        """A keyless digest of a small integer is reversed by counting."""
        import hashlib

        assert openathens.pseudonym(KEY, 7) != hashlib.sha256(b"7").hexdigest()

    def test_two_drawn_pseudonym_keys_differ(self):
        assert openathens.draw_pseudonym_key() != openathens.draw_pseudonym_key()


class TestHowAnAnswerIsRead:
    def test_the_session_initiator_is_answered(self):
        assert _start(Recorded()) == "https://login.openathens.net/saml/go"

    @pytest.mark.parametrize("status", [400, 401, 403])
    def test_a_refusal_is_refused(self, status):
        with pytest.raises(openathens.Refused):
            _start(Recorded(status, {"message": "bad key"}))

    @pytest.mark.parametrize("status", [302, 404, 500, 503])
    def test_any_other_status_is_unreachable(self, status):
        with pytest.raises(openathens.Unreachable):
            _start(Recorded(status, {}))

    @pytest.mark.parametrize(
        "body",
        [
            {"sessionInitiatorUrl": "javascript:alert(1)"},
            {"sessionInitiatorUrl": "http://login.openathens.net/go"},
            {"sessionInitiatorUrl": "https://"},
            {"sessionInitiatorUrl": 5},
            {},
            ["https://login.openathens.net/go"],
        ],
    )
    def test_an_answer_without_an_https_initiator_is_unreachable(self, body):
        with pytest.raises(openathens.Unreachable):
            _start(Recorded(201, body))

    def test_a_body_that_is_not_json_is_unreachable(self):
        transport = Recorded()
        transport.reply = openathens.Reply(201, b"<html>")
        with pytest.raises(openathens.Unreachable):
            _start(transport)


class _Public:
    async def __call__(self, host: str, port: int) -> tuple[str, ...]:
        return ("93.184.216.34",)


class TestTheHttpTransport:
    def test_the_key_and_the_media_type_go_on_the_request(self):
        transport = openathens.HttpTransport(resolver=_Public())
        with respx.mock(assert_all_called=True) as mock:
            route = mock.post(url__regex=r".*/local-auth/session$").respond(201, json={})
            run(transport.post(URI, {"a": 1}, "oa-api-key"))
        request = route.calls.last.request
        assert request.headers["authorization"] == "OAApiKey oa-api-key"
        assert request.headers["content-type"] == openathens.REQUEST_MEDIA_TYPE
        assert json.loads(request.content) == {"a": 1}

    def test_a_private_address_is_refused_before_any_request(self):
        transport = openathens.HttpTransport()
        with respx.mock(assert_all_called=False) as mock:
            route = mock.post(url__startswith="https://10.0.0.5").respond(201, json={})
            with pytest.raises(openathens.Unreachable):
                run(transport.post("https://10.0.0.5/local-auth/session", {}, "oa-api-key"))
        assert route.call_count == 0


class TestTheConnectionInForce:
    @pytest.fixture
    def stored(self, db, encryption_key):
        for key, value in (
            (SettingKey.LIBRARY_MODE, "true"),
            (SettingKey.OPENATHENS_CONNECTION_URI, URI),
            (SettingKey.OPENATHENS_CONNECTION_ID, "conn-1"),
            (SettingKey.OPENATHENS_API_KEY, "oa-api-key"),
            (SettingKey.OPENATHENS_PSEUDONYM_KEY, KEY.hex()),
        ):
            settings_store.set_value(db, key, value)

    def test_every_setting_in_library_mode_is_a_connection(self, db, stored):
        assert openathens.connection_in_force(db) == FOUND

    @pytest.mark.parametrize(
        "key",
        [
            SettingKey.OPENATHENS_CONNECTION_URI,
            SettingKey.OPENATHENS_CONNECTION_ID,
            SettingKey.OPENATHENS_API_KEY,
            SettingKey.OPENATHENS_PSEUDONYM_KEY,
        ],
    )
    def test_any_setting_missing_is_none(self, db, stored, key):
        settings_store.set_value(db, key, "")
        assert openathens.connection_in_force(db) is None

    def test_a_household_is_none(self, db, stored):
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        assert openathens.connection_in_force(db) is None

    def test_a_uri_stored_off_openathens_session_address_is_none(self, db, stored):
        """Written past the admin's PUT, by a restore or a direct write: the key goes nowhere."""
        off_host = "https://login-openathens.net/api/v1/example.org/organisation/12345/local-auth/session"
        settings_store.set_value(db, SettingKey.OPENATHENS_CONNECTION_URI, off_host)
        assert openathens.connection_in_force(db) is None
