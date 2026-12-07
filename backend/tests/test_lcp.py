"""Tests for backend/lcp.py: the LCP client against recorded exchanges, and the settings it reads.

Every exchange under `tests/fixtures/lcp/` was recorded against the open source
server in its test profile, v1 and v2 each (the `origin` of every file says
which). `Replay` stands behind the `Transport` seam and refuses any request that
differs from the recorded one in server, method, path, query, body or whether it
is private, so a green test here means the client asked exactly what the server
was asked. The one test of `HttpTransport` uses `respx` at an address literal.
Nothing here touches the network.
"""

import asyncio
import base64
import dataclasses
import json
import pathlib
from datetime import UTC, datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlsplit

import httpx
import pytest
import respx
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

import lcp
import settings_store
from enums import LcpServerVersion, SettingKey
from tests.conftest import forget_any_encryption_key

FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures" / "lcp"
V1 = lcp.Servers(
    version=LcpServerVersion.V1,
    license_url="http://lcp.test:8989",
    status_url="http://lsd.test:8990",
    username="endpaper",
    password="not-a-real-password",
    provider="https://library.example.org",
)
V2 = lcp.Servers(
    version=LcpServerVersion.V2,
    license_url="http://lcp.test:8999",
    status_url="http://lcp.test:8999",
    username="endpaper",
    password="not-a-real-password",
    provider="https://library.example.org",
)
BOTH = pytest.mark.parametrize("servers", [V1, V2], ids=["v1", "v2"])


def run(coroutine):
    return asyncio.run(coroutine)


def exchange(servers: lcp.Servers, name: str) -> dict:
    return json.loads((FIXTURES / servers.version.value / f"{name}.json").read_text())


class Replay:
    """A transport answering each request with the next recorded exchange, if it matches."""

    def __init__(self, servers: lcp.Servers, *names: str) -> None:
        self.servers = servers
        self.exchanges = [exchange(servers, name) for name in names]

    async def send(self, request: lcp.Request) -> lcp.Reply:
        recorded = self.exchanges.pop(0)
        wanted = recorded["request"]
        base = self.servers.status_url if wanted["server"] == "status" else self.servers.license_url
        url = urlsplit(request.url)
        assert f"{url.scheme}://{url.netloc}" == base
        assert (request.method, url.path) == (wanted["method"], wanted["path"])
        assert dict(request.query) == dict(parse_qsl(wanted["query"]))
        assert request.body == wanted["body"]
        assert request.authenticated == (wanted["credentials"] != "no")
        response = recorded["response"]
        body = response["body"]
        raw = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        return lcp.Reply(response["status"], raw)


def client(servers: lcp.Servers, *names: str) -> tuple[lcp.Client, Replay]:
    replay = Replay(servers, *names)
    return lcp.Client(servers, replay), replay


def licence_request(servers: lcp.Servers, name: str = "issue") -> lcp.LicenceRequest:
    """The request a fixture recorded, read back into what the client takes."""
    body = exchange(servers, name)["request"]["body"]
    if servers.version is LcpServerVersion.V1:
        content = exchange(servers, name)["request"]["path"].split("/")[2]
        member, key = body["user"]["id"], body["encryption"]["user_key"]
        hint, hashed, end = key["text_hint"], key["hex_value"], body["rights"]["end"]
    else:
        content, member = body["publication_id"], body["user_id"]
        hint, hashed, end = body["text_hint"], body["pass_hash"], body["end"]
    return lcp.LicenceRequest(
        content_id=content,
        member=member,
        passphrase_hash=hashed,
        hint=hint,
        end=datetime.fromisoformat(end).astimezone(UTC),
    )


class TestTheProbe:
    @BOTH
    def test_it_passes_once_every_server_answered(self, servers):
        names = ("probe", "status_server_probe") if servers.version is LcpServerVersion.V1 else ("probe",)
        probing, replay = client(servers, *names)
        run(probing.probe())
        assert replay.exchanges == []

    @BOTH
    def test_credentials_turned_down_are_refused(self, servers):
        probing, _ = client(servers, "probe_wrong_credentials")
        with pytest.raises(lcp.Refused):
            run(probing.probe())


class TestContent:
    @BOTH
    def test_held_content_answers_its_id(self, servers):
        asking, _ = client(servers, "content")
        expected = licence_request(servers).content_id
        assert run(asking.content(expected)) == lcp.Content(expected)

    @BOTH
    def test_unknown_content_answers_none(self, servers):
        asking, _ = client(servers, "content_unknown")
        assert run(asking.content("9b1d4c3e-5f6a-4b7c-8d9e-0f1a2b3c4d5e")) is None

    def test_an_id_stays_one_path_segment(self):
        asking, _ = client(V1)
        seen: list[str] = []

        async def send(request: lcp.Request) -> lcp.Reply:
            seen.append(request.url)
            return lcp.Reply(404, b"")

        asking.transport.send = send  # type: ignore[method-assign]
        run(asking.content("../licenses"))
        assert seen == ["http://lcp.test:8989/contents/..%2Flicenses/info"]

    @pytest.mark.parametrize("dots", ["", ".", ".."], ids=["empty", "dot", "dot-dot"])
    def test_a_dot_segment_is_refused_before_any_request(self, dots):
        """httpx drops dot segments, so `..` would otherwise ask the route above it."""
        asking, replay = client(V1)
        with pytest.raises(lcp.Unexpected):
            run(asking.content(dots))
        assert replay.exchanges == []


class TestIssuing:
    @BOTH
    def test_a_licence_is_the_servers_document_unchanged(self, servers):
        issuing, _ = client(servers, "issue")
        licence = run(issuing.issue(licence_request(servers)))
        recorded = exchange(servers, "issue")["response"]["body"]
        assert licence.id == recorded["id"]
        assert json.loads(licence.document) == recorded

    @BOTH
    def test_unknown_content_is_refused(self, servers):
        issuing, _ = client(servers, "issue_unknown_content")
        with pytest.raises(lcp.UnknownContent):
            run(issuing.issue(licence_request(servers, "issue_unknown_content")))

    @BOTH
    def test_the_licence_opens_with_the_members_passphrase(self, servers):
        """The basic profile's `key_check` is the licence id, encrypted with the SHA 256 of the passphrase."""
        document = exchange(servers, "issue")["response"]["body"]
        key = bytes.fromhex(licence_request(servers).passphrase_hash)
        sealed = base64.b64decode(document["encryption"]["user_key"]["key_check"])
        decryptor = Cipher(algorithms.AES(key), modes.CBC(sealed[:16])).decryptor()
        plain = decryptor.update(sealed[16:]) + decryptor.finalize()
        assert plain[: -plain[-1]].decode() == document["id"]

    def test_an_end_in_another_zone_is_sent_as_its_utc_instant(self):
        seen: list[lcp.Request] = []

        async def send(request: lcp.Request) -> lcp.Reply:
            seen.append(request)
            return lcp.Reply(500, b"")

        issuing, _ = client(V2)
        issuing.transport.send = send  # type: ignore[method-assign]
        wanted = licence_request(V2)
        in_vienna = datetime(2030, 1, 1, 13, 0, tzinfo=timezone(timedelta(hours=1)))
        with pytest.raises(lcp.LcpError):
            run(issuing.issue(dataclasses.replace(wanted, end=in_vienna)))
        assert seen[0].body is not None
        assert seen[0].body["end"] == "2030-01-01T12:00:00Z"

    def test_a_naive_end_is_refused(self):
        issuing, _ = client(V2)
        wanted = dataclasses.replace(licence_request(V2), end=datetime(2030, 1, 1, 12, 0))
        with pytest.raises(ValueError, match="time zone"):
            run(issuing.issue(wanted))


class TestStatus:
    @BOTH
    @pytest.mark.parametrize(
        ("name", "state"),
        [
            ("status_ready", lcp.LicenceState.READY),
            ("status_active", lcp.LicenceState.ACTIVE),
            ("status_returned", lcp.LicenceState.RETURNED),
            ("status_revoked", lcp.LicenceState.REVOKED),
            ("status_cancelled", lcp.LicenceState.CANCELLED),
        ],
    )
    def test_each_recorded_state_is_read(self, servers, name, state):
        recorded = exchange(servers, name)["response"]["body"]["id"]
        asking, _ = client(servers, name)
        assert run(asking.status(recorded)) == lcp.Status(recorded, state)

    @BOTH
    def test_an_unknown_licence_is_refused(self, servers):
        asking, _ = client(servers, "status_unknown")
        with pytest.raises(lcp.UnknownLicence):
            run(asking.status("9b1d4c3e-5f6a-4b7c-8d9e-0f1a2b3c4d5e"))


class TestRevoking:
    @BOTH
    @pytest.mark.parametrize("name", ["revoke", "revoke_ready"])
    def test_the_servers_own_request_revokes(self, servers, name):
        licence = exchange(servers, name)["request"]["path"].split("/")[2]
        revoking, replay = client(servers, name)
        run(revoking.revoke(licence))
        assert replay.exchanges == []


class TestTheHttpTransport:
    def test_only_a_private_route_carries_the_credentials(self):
        transport = lcp.HttpTransport("endpaper", "secret")
        with respx.mock(assert_all_called=True) as mock:
            private = mock.get("http://10.0.0.5:8989/licensecount").respond(json={})
            public = mock.get("http://10.0.0.5:8990/licenses/a/status").respond(json={})
            run(transport.send(lcp.Request("GET", "http://10.0.0.5:8989/licensecount")))
            run(
                transport.send(
                    lcp.Request("GET", "http://10.0.0.5:8990/licenses/a/status", authenticated=False)
                )
            )
        expected = "Basic " + base64.b64encode(b"endpaper:secret").decode()
        assert private.calls.last.request.headers["authorization"] == expected
        assert "authorization" not in public.calls.last.request.headers

    def test_a_link_local_server_is_refused_before_any_request(self):
        transport = lcp.HttpTransport("endpaper", "secret")
        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(url__startswith="http://169.254.169.254").respond(json={})
            with pytest.raises(lcp.Unreachable):
                run(transport.send(lcp.Request("GET", "http://169.254.169.254/licensecount")))
        assert route.call_count == 0

    def test_a_redirect_is_not_followed(self):
        transport = lcp.HttpTransport("endpaper", "secret")
        with respx.mock(assert_all_called=False) as mock:
            moved = {"location": "http://10.0.0.6/x"}
            mock.get("http://10.0.0.5:8989/licensecount").respond(302, headers=moved)
            elsewhere = mock.get("http://10.0.0.6/x").respond(json={})
            reply = run(transport.send(lcp.Request("GET", "http://10.0.0.5:8989/licensecount")))
        assert reply.status == 302
        assert elsewhere.call_count == 0

    def test_a_reply_over_the_cap_is_unreachable_but_not_unanswered(self):
        """It came back at once, so the licence poll goes on past it."""
        transport = lcp.HttpTransport("endpaper", "secret")
        with respx.mock() as mock:
            mock.get("http://10.0.0.5:8989/licensecount").respond(content=b"x" * (lcp.MAX_REPLY_BYTES + 1))
            with pytest.raises(lcp.Unreachable) as raised:
                run(transport.send(lcp.Request("GET", "http://10.0.0.5:8989/licensecount")))
        assert not isinstance(raised.value, lcp.Unanswered)

    def test_a_request_that_timed_out_is_unanswered(self):
        """Apart from a server error: the licence poll stops its pass at this one alone."""
        transport = lcp.HttpTransport("endpaper", "secret")
        with respx.mock() as mock:
            mock.get("http://10.0.0.5:8989/licensecount").mock(side_effect=httpx.ConnectTimeout("slow"))
            with pytest.raises(lcp.Unanswered):
                run(transport.send(lcp.Request("GET", "http://10.0.0.5:8989/licensecount")))

    @pytest.mark.parametrize(
        ("address", "error"),
        [("http://169.254.169.254", lcp.Unreachable), ("http://10.0.0.5:8989", lcp.Refused)],
        ids=["refused-address", "refused-credentials"],
    )
    def test_no_error_carries_the_password(self, address, error):
        servers = dataclasses.replace(V1, license_url=address, status_url=address)
        with respx.mock(assert_all_called=False) as mock:
            mock.route().respond(401)
            with pytest.raises(error) as raised:
                run(lcp.Client(servers).probe())
        assert servers.password not in str(raised.value)


def configure(db, version: str = "v1", **overrides: str) -> None:
    values = {
        SettingKey.LCP_SERVER_VERSION: version,
        SettingKey.LCP_LICENSE_SERVER_URL: "http://lcp.test:8989",
        SettingKey.LCP_STATUS_SERVER_URL: "http://lsd.test:8990" if version == "v1" else "",
        SettingKey.LCP_USERNAME: "endpaper",
        SettingKey.LCP_CREDENTIAL: "secret",
        SettingKey.LCP_PROVIDER_URI: "https://library.example.org",
    }
    for key, value in values.items():
        settings_store.set_value(db, key, overrides.get(key.value, value))


class TestTheServersInForce:
    @pytest.fixture(autouse=True)
    def _library(self, db, encryption_key) -> None:
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")

    def test_every_setting_filled_answers_the_servers(self, db):
        configure(db)
        assert lcp.servers(db) == lcp.Servers(
            version=LcpServerVersion.V1,
            license_url="http://lcp.test:8989",
            status_url="http://lsd.test:8990",
            username="endpaper",
            password="secret",
            provider="https://library.example.org",
        )

    @pytest.mark.parametrize(
        "missing", ["lcp_server_version", "lcp_license_server_url", "lcp_status_server_url", "lcp_password"]
    )
    def test_a_missing_setting_answers_none(self, db, missing):
        configure(db, **{missing: ""})
        assert lcp.servers(db) is None

    def test_a_v2_server_answers_status_at_its_own_address(self, db):
        configure(db, "v2")
        servers = lcp.servers(db)
        assert servers is not None
        assert servers.status_url == servers.license_url

    def test_a_household_answers_none(self, db):
        configure(db)
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        assert lcp.servers(db) is None

    def test_a_password_the_key_cannot_open_answers_none(self, db):
        configure(db)
        forget_any_encryption_key()
        assert lcp.servers(db) is None
