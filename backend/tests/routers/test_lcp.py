"""Tests for routers/lcp.py: the LCP settings an admin edits, and the routes that need them.

What the client asks a server is `tests/test_lcp.py`, against recorded exchanges.
The test route has the client's probe replaced, and the linking routes take
their client through `lcp_client`, replaced by one replaying those exchanges, so
nothing here touches the network.
"""

import base64
import hashlib
import json
from datetime import datetime
from urllib.parse import urlsplit

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.serialization import Encoding
from fastapi.testclient import TestClient

import lcp
import lcp_licences
import routers.lcp as lcp_router
import settings_store
from enums import RightsBasis, SettingKey
from main import app, iter_api_routes
from models import DigitalCopy, DigitalLoan, User
from ratelimit import LOGIN_LIMIT
from tests.conftest import TEST_PASSWORD, forget_any_encryption_key
from tests.helpers import rendered_records
from tests.test_lcp import FIXTURES, Replay
from tests.test_lcp_licences import ENDS, HINT, PASSPHRASE

URL = "/api/lcp"
V1 = {
    "version": "v1",
    "license_server_url": "http://lcp.test:8989/",
    "status_server_url": "http://lsd.test:8990",
    "username": "endpaper",
    "password": "secret",
    "provider_uri": "https://library.example.org",
}

#: Every LCP route but the settings themselves, read off the app, so a route a
#: later phase adds is held to the rule without a line here.
GUARDED = sorted(
    (method.lower(), route.path)
    for route in iter_api_routes(app.routes)
    if route.path.startswith(f"{URL}/") and route.path != f"{URL}/settings"
    for method in route.methods or ()
)


@pytest.fixture
def library_mode(db) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")


def _put(client, admin, **changes):
    return client.put(f"{URL}/settings", json=V1 | changes, headers=admin["headers"])


class TestUnconfigured:
    def test_there_is_a_route_to_hold(self):
        assert ("post", f"{URL}/test") in GUARDED

    @pytest.mark.parametrize(("method", "path"), GUARDED)
    def test_no_route_answers_before_every_setting_is_entered(
        self, client, admin, library_mode, method, path
    ):
        res = getattr(client, method)(path, headers=admin["headers"])
        assert res.status_code == 404

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("get", f"{URL}/settings"),
            ("put", f"{URL}/settings"),
            ("post", f"{URL}/test"),
            ("put", f"{URL}/copies/1"),
            ("delete", f"{URL}/copies/1"),
            ("post", f"{URL}/copies/1/notify"),
            ("get", f"{URL}/passphrase"),
            ("put", f"{URL}/passphrase"),
            ("get", f"{URL}/loans/1/licence"),
        ],
    )
    def test_a_household_is_answered_404(self, client, admin, method, path):
        body = None if method == "get" else V1
        assert client.request(method, path, json=body, headers=admin["headers"]).status_code == 404


class TestTheSettings:
    @pytest.mark.parametrize(
        ("method", "path"), [("get", f"{URL}/settings"), ("put", f"{URL}/settings"), ("post", f"{URL}/test")]
    )
    def test_a_member_is_a_403(self, client, admin, member, library_mode, method, path):
        body = None if method == "get" else V1
        assert client.request(method, path, json=body, headers=member["headers"]).status_code == 403

    def test_the_password_is_stored_and_never_read_back(
        self, client, admin, db, library_mode, encryption_key
    ):
        res = _put(client, admin)
        assert res.status_code == 200, res.text
        body = client.get(f"{URL}/settings", headers=admin["headers"]).json()
        assert "secret" not in str(body)
        assert body["has_password"] is True
        assert body["configured"] is True
        assert settings_store.in_force(db, SettingKey.LCP_CREDENTIAL) == "secret"

    def test_a_write_without_the_password_keeps_it(self, client, admin, db, library_mode, encryption_key):
        _put(client, admin)
        changes = {key: value for key, value in V1.items() if key != "password"}
        client.put(f"{URL}/settings", json=changes, headers=admin["headers"])
        assert settings_store.in_force(db, SettingKey.LCP_CREDENTIAL) == "secret"

    def test_a_password_with_no_key_to_seal_it_is_refused(self, client, admin, db, library_mode):
        assert _put(client, admin).status_code == 409
        assert settings_store.get_raw(db, SettingKey.LCP_LICENSE_SERVER_URL) == ""

    def test_a_trailing_slash_is_dropped(self, client, admin, library_mode, encryption_key):
        assert _put(client, admin).json()["license_server_url"] == "http://lcp.test:8989"

    @pytest.mark.parametrize(
        "changes",
        [
            {"license_server_url": "ftp://lcp.test"},
            {"license_server_url": "http://admin:pw@lcp.test"},
            {"status_server_url": "http://lsd.test/?x=1"},
            {"provider_uri": "not a uri"},
            {"username": "end:paper"},
            {"version": "v2"},
        ],
        ids=["scheme", "userinfo", "query", "provider", "colon", "v2-with-status"],
    )
    def test_an_unusable_value_is_refused(self, client, admin, library_mode, encryption_key, changes):
        assert _put(client, admin, **changes).status_code == 422

    def test_partial_settings_are_stored_but_not_configured(
        self, client, admin, library_mode, encryption_key
    ):
        body = _put(client, admin, provider_uri="").json()
        assert body["license_server_url"] == "http://lcp.test:8989"
        assert body["configured"] is False


class TestTheStoredPasswordStaysWithItsAddresses:
    """A password is sent only to the addresses it was entered with."""

    @pytest.mark.parametrize(
        "changes",
        [{"license_server_url": "http://elsewhere.test"}, {"status_server_url": "http://elsewhere.test"}],
        ids=["license", "status"],
    )
    def test_a_changed_address_without_the_password_is_refused(
        self, client, admin, db, library_mode, encryption_key, changes
    ):
        _put(client, admin)
        kept = {key: value for key, value in (V1 | changes).items() if key != "password"}
        res = client.put(f"{URL}/settings", json=kept, headers=admin["headers"])
        assert res.status_code == 422
        assert settings_store.get_raw(db, SettingKey.LCP_LICENSE_SERVER_URL) == "http://lcp.test:8989"
        assert settings_store.get_raw(db, SettingKey.LCP_STATUS_SERVER_URL) == "http://lsd.test:8990"

    def test_a_changed_address_with_the_password_entered_again_is_stored(
        self, client, admin, db, library_mode, encryption_key
    ):
        _put(client, admin)
        res = _put(client, admin, license_server_url="http://elsewhere.test", password="another")
        assert res.status_code == 200, res.text
        assert settings_store.in_force(db, SettingKey.LCP_CREDENTIAL) == "another"

    def test_a_v2_server_dropping_its_status_address_keeps_the_password(
        self, client, admin, db, library_mode, encryption_key
    ):
        _put(client, admin)
        kept = {key: value for key, value in V1.items() if key != "password"}
        v2 = kept | {"version": "v2", "status_server_url": ""}
        res = client.put(f"{URL}/settings", json=v2, headers=admin["headers"])
        assert res.status_code == 200, res.text
        assert res.json()["has_password"] is True


class TestAPasswordTheKeyCannotOpen:
    """A restore onto another machine: the card answers, and says to enter it again."""

    @pytest.fixture(autouse=True)
    def _stranded(self, client, admin, library_mode, encryption_key) -> None:
        _put(client, admin)
        forget_any_encryption_key()

    def test_the_settings_answer_and_name_it(self, client, admin):
        res = client.get(f"{URL}/settings", headers=admin["headers"])
        assert res.status_code == 200, res.text
        assert res.json()["password_unreadable"] is True
        assert res.json()["configured"] is False

    def test_the_test_is_not_there_rather_than_a_500(self, client, admin):
        assert client.post(f"{URL}/test", headers=admin["headers"]).status_code == 404


class TestTheTest:
    @pytest.mark.parametrize(
        ("raised", "outcome"),
        [
            (None, "answered"),
            (lcp.Refused, "refused"),
            (lcp.Unreachable, "unreachable"),
            (lcp.Unexpected, "unexpected"),
        ],
    )
    def test_each_answer_is_reported(
        self, client, admin, library_mode, encryption_key, monkeypatch, raised, outcome
    ):
        async def probe(self) -> None:
            if raised is not None:
                raise raised("from the test")

        monkeypatch.setattr(lcp.Client, "probe", probe)
        _put(client, admin)
        res = client.post(f"{URL}/test", headers=admin["headers"])
        assert res.json() == {"outcome": outcome}


# ── Linking a lendable file to its LCP content ────────────────────────────────

CONTENT = "6f1c2a9e-3b2d-4c8e-9a41-0d6e5b7f8a10"
UNKNOWN = "9b1d4c3e-5f6a-4b7c-8d9e-0f1a2b3c4d5e"
V2 = V1 | {"version": "v2", "license_server_url": "http://lcp.test:8999", "status_server_url": ""}
#: The post `lcpencrypt -notify` made, recorded at a listener standing in for Endpaper.
NOTIFIED = json.loads((FIXTURES / "notify.json").read_text())["request"]
BASIC = "Basic " + base64.b64encode(b"endpaper:secret").decode()


@pytest.fixture
def replay():
    """Answers the linking routes' client from recorded exchanges; returns the transport's holder."""
    held: dict[str, Replay] = {}

    def install(*names: str) -> dict[str, Replay]:
        def replayed(servers: lcp_router.Configured) -> lcp.Client:
            held["transport"] = Replay(servers, *names)
            return lcp.Client(servers, held["transport"])

        app.dependency_overrides[lcp_router.lcp_client] = replayed
        return held

    yield install
    app.dependency_overrides.pop(lcp_router.lcp_client, None)


@pytest.fixture
def ebook(db, admin, make_book):
    """An ebook's id, its file recorded with the basis given, or none."""

    def make(basis: RightsBasis | None = RightsBasis.OWN_WORK, headers=None, **book) -> int:
        made = make_book(headers or admin["headers"], format="ebook", **book)["id"]
        attested = None if basis is None else datetime(2026, 11, 30)
        db.add(DigitalCopy(book_id=made, store_path="a.epub", rights_basis=basis, attested_at=attested))
        db.commit()
        return made

    return make


def _linked(client, admin, book_id):
    return client.get(f"/api/digital-copies/{book_id}", headers=admin["headers"]).json()["lcp_content_id"]


@pytest.mark.parametrize("settings", [V1, V2], ids=["v1", "v2"])
class TestLinkingByHand:
    @pytest.fixture(autouse=True)
    def _configured(self, client, admin, library_mode, encryption_key, settings) -> None:
        assert client.put(f"{URL}/settings", json=settings, headers=admin["headers"]).status_code == 200

    def link(self, client, user, book_id, content_id=CONTENT):
        return client.put(f"{URL}/copies/{book_id}", json={"content_id": content_id}, headers=user["headers"])

    def test_content_the_server_holds_is_linked(self, client, admin, ebook, replay, settings):
        book = ebook()
        replay("content")
        assert self.link(client, admin, book).json() == {"book_id": book, "content_id": CONTENT}
        assert _linked(client, admin, book) == CONTENT

    def test_unknown_content_is_refused(self, client, admin, ebook, replay, settings):
        book = ebook()
        replay("content_unknown")
        res = self.link(client, admin, book, UNKNOWN)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "unknown_lcp_content")
        assert _linked(client, admin, book) is None

    def test_a_file_with_no_basis_is_refused_before_the_server_is_asked(
        self, client, admin, ebook, replay, settings
    ):
        book = ebook(basis=None)
        held = replay("content")
        res = self.link(client, admin, book)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "no_rights_basis")
        assert len(held["transport"].exchanges) == 1

    def test_content_another_file_holds_is_refused(self, client, admin, ebook, replay, settings):
        first, second = ebook(), ebook()
        replay("content", "content")
        assert self.link(client, admin, first).status_code == 200
        res = self.link(client, admin, second)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "lcp_content_linked_to_another_file")

    def test_a_server_that_cannot_answer_is_a_502(self, client, admin, ebook, settings, monkeypatch):
        async def unreachable(self, content_id):
            raise lcp.Unreachable("from the test")

        monkeypatch.setattr(lcp.Client, "content", unreachable)
        res = self.link(client, admin, ebook())
        assert (res.status_code, res.json()["detail"]["code"]) == (502, "lcp_unreachable")

    @pytest.mark.answers_500(raises=(AssertionError,))
    def test_a_test_replaying_nothing_looks_up_no_name(self, client, admin, ebook, settings):
        # `conftest.refuse_lcp_lookups`. Without it this asks DNS for `lcp.test` and answers 502.
        assert self.link(client, admin, ebook()).status_code == 500

    def test_a_dot_segment_is_not_an_id(self, client, admin, ebook, settings):
        assert self.link(client, admin, ebook(), "..").status_code == 422

    def test_a_member_is_a_403(self, client, admin, member, ebook, settings):
        assert self.link(client, member, ebook()).status_code == 403

    def test_a_book_with_no_file_is_a_404(self, client, admin, make_book, settings):
        book = make_book(admin["headers"], format="ebook")["id"]
        assert self.link(client, admin, book).status_code == 404

    def test_a_link_is_dropped_once(self, client, admin, ebook, replay, settings):
        book = ebook()
        replay("content")
        self.link(client, admin, book)
        dropped = [
            client.delete(f"{URL}/copies/{book}", headers=admin["headers"]).status_code for _ in range(2)
        ]
        assert dropped == [204, 404]
        assert _linked(client, admin, book) is None


class TestTheNotification:
    """`lcpencrypt -notify`: basic auth from its address, a JSON body with no content type."""

    @pytest.fixture(autouse=True)
    def _configured(self, client, admin, library_mode, encryption_key) -> None:
        assert _put(client, admin).status_code == 200

    def notify(self, client, book_id, authorization=BASIC, uuid=CONTENT):
        headers = {"authorization": authorization} if authorization else {}
        if NOTIFIED["content_type"]:
            headers["content-type"] = NOTIFIED["content_type"]
        body = json.dumps(NOTIFIED["body"] | {"uuid": uuid}).encode()
        return client.post(f"{URL}/copies/{book_id}/notify", content=body, headers=headers)

    def test_the_recorded_post_is_basic_auth_json_with_the_content_id(self):
        assert (NOTIFIED["method"], NOTIFIED["credentials"]) == ("POST", "yes")
        assert NOTIFIED["body"]["uuid"] == CONTENT

    def test_the_recorded_post_links_the_file(self, client, admin, ebook, replay):
        book = ebook()
        replay("content")
        assert self.notify(client, book).json() == {"book_id": book, "content_id": CONTENT}
        assert _linked(client, admin, book) == CONTENT

    @pytest.mark.parametrize(
        "authorization",
        [
            "Basic " + base64.b64encode(b"endpaper:not-the-password").decode(),
            "Basic " + base64.b64encode(b"someone:secret").decode(),
            "Basic " + base64.b64encode(b"endpaper").decode(),
            "Basic not-base64",
            "",
        ],
        ids=["wrong-password", "wrong-username", "no-colon", "malformed", "none"],
    )
    def test_any_other_credential_is_a_401(self, client, ebook, replay, authorization):
        held = replay("content")
        assert self.notify(client, ebook(), authorization).status_code == 401
        assert len(held["transport"].exchanges) == 1

    def test_failed_credentials_are_counted_as_sign_ins_are(self, client, ebook, replay):
        book = ebook()
        replay("content")
        wrong = "Basic " + base64.b64encode(b"endpaper:guess").decode()
        for _ in range(LOGIN_LIMIT.max_attempts):
            assert self.notify(client, book, wrong).status_code == 401
        assert self.notify(client, book).status_code == 429

    def test_a_wrong_credential_from_another_address_leaves_lcpencrypt_answered(self, client, ebook, replay):
        book = ebook()
        replay("content")
        wrong = "Basic " + base64.b64encode(b"endpaper:guess").decode()
        # No `with`: the fixture's client already ran the app's startup.
        stranger = TestClient(app, client=("192.0.2.7", 50000))
        for _ in range(LOGIN_LIMIT.max_attempts):
            self.notify(stranger, book, wrong)
        refused = self.notify(stranger, book, wrong).status_code
        assert (refused, self.notify(client, book).status_code) == (429, 200)

    def test_a_wrong_user_name_leaves_the_right_one_answered(self, client, ebook, replay):
        book = ebook()
        replay("content")
        wrong = "Basic " + base64.b64encode(b"someone:guess").decode()
        for _ in range(LOGIN_LIMIT.max_attempts):
            assert self.notify(client, book, wrong).status_code == 401
        assert self.notify(client, book).status_code == 200

    @pytest.mark.parametrize("who", ["admin", "member"])
    def test_a_session_is_a_401_asking_for_basic_auth(self, client, ebook, replay, request, who):
        book = ebook()
        replay("content")
        session = request.getfixturevalue(who)["headers"]["Authorization"]
        res = self.notify(client, book, session)
        assert (res.status_code, res.headers["www-authenticate"]) == (401, 'Basic realm="lcp"')

    def test_the_credential_reaches_no_private_book(self, client, admin, ebook, replay):
        book = ebook(is_private=True)
        replay("content")
        assert self.notify(client, book).status_code == 404

    def test_unknown_content_is_refused(self, client, ebook, replay):
        replay("content_unknown")
        res = self.notify(client, ebook(), uuid=UNKNOWN)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "unknown_lcp_content")

    def test_a_file_with_no_basis_is_refused(self, client, ebook, replay):
        replay("content")
        res = self.notify(client, ebook(basis=None))
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "no_rights_basis")

    def test_a_nul_in_the_content_id_is_a_422_asking_nothing_of_the_server(self, client, ebook, replay):
        """`refuse_a_nul` never reads this body, so `ContentId` is what keeps the
        NUL from the column: `test_dependencies.READ_AFTER_THE_CALLER` says why."""
        held = replay("content")
        res = self.notify(client, ebook(), uuid="a\x00b")
        assert (res.status_code, res.json()["detail"][0]["loc"]) == (422, ["body", "uuid"])
        assert len(held["transport"].exchanges) == 1

    def test_a_body_naming_no_content_is_a_422(self, client, ebook):
        res = client.post(f"{URL}/copies/{ebook()}/notify", content=b"{}", headers={"authorization": BASIC})
        assert res.status_code == 422


# ── A member's passphrase and a loan's licence ────────────────────────────────

#: The public test certificate the recorder's servers signed with, from
#: https://github.com/readium/readium-lcp-server/blob/32570b69d029/test/cert/cert-edrlab-test.pem
#: SHA 256 fingerprint
#: 68:A2:B8:18:FC:C9:77:86:5D:09:DF:ED:52:3F:9A:E1:80:B3:A3:D9:CC:F3:B8:0C:E7:73:E7:9D:4B:DD:63:78.
#: Held as DER, which is one certificate and nothing else, so the publish gate's
#: refusal of `*.pem`, a shape that can carry a private key, needs no exception.
TEST_CERTIFICATE = x509.load_der_x509_certificate((FIXTURES / "cert-edrlab-test.der").read_bytes())
LICENCE_TYPE = "application/vnd.readium.lcp.license.v1.0+json"


def _set_passphrase(client, user, passphrase=PASSPHRASE, hint=HINT):
    return client.put(
        f"{URL}/passphrase", json={"passphrase": passphrase, "hint": hint}, headers=user["headers"]
    )


class TestThePassphrase:
    @pytest.fixture(autouse=True)
    def _configured(self, client, admin, library_mode, encryption_key) -> None:
        assert _put(client, admin).status_code == 200

    def test_it_is_never_read_back(self, client, member):
        assert _set_passphrase(client, member).status_code == 200
        body = client.get(f"{URL}/passphrase", headers=member["headers"]).json()
        assert body == {"has_passphrase": True, "hint": HINT}

    @pytest.mark.parametrize(
        ("passphrase", "hint"),
        [("s3cr7", "a hint"), (PASSPHRASE, f"It is {PASSPHRASE.upper()}"), (PASSPHRASE, "  ")],
        ids=["short", "hint-gives-it-away", "blank-hint"],
    )
    def test_a_weak_passphrase_or_a_telling_hint_is_refused(self, client, member, passphrase, hint):
        res = _set_passphrase(client, member, passphrase, hint)
        assert res.status_code == 422
        assert passphrase not in res.text

    @pytest.mark.parametrize("passphrase", [TEST_PASSWORD, "12345678"], ids=["account-password", "common"])
    def test_a_guessable_passphrase_is_refused_and_not_echoed(self, client, member, passphrase):
        res = _set_passphrase(client, member, passphrase)
        assert (res.status_code, passphrase in res.text) == (422, False)
        assert client.get(f"{URL}/passphrase", headers=member["headers"]).json()["has_passphrase"] is False


@pytest.fixture
def lcp_loan(db, admin, make_book, monkeypatch):
    """A loan of a file linked to `content`, to `user`, ending at the recorded licences' end; its id.

    The route's clock stands before that end, so the loan is active.
    """
    monkeypatch.setattr(lcp_router, "_now", lambda: datetime(2026, 12, 1, 12, 0))

    def lend(user, content=CONTENT) -> int:
        book = make_book(admin["headers"], title="Moby-Dick", format="ebook")["id"]
        copy = DigitalCopy(
            book_id=book,
            store_path="a.epub",
            rights_basis=RightsBasis.LICENSED,
            copies_held=1,
            attested_at=datetime(2026, 11, 30),
            lcp_content_id=content,
        )
        loan = DigitalLoan(
            book_id=book, borrower_user_id=user["user"]["id"], started_at=datetime(2026, 11, 30), ends_at=ENDS
        )
        db.add_all([copy, loan])
        db.commit()
        return loan.id

    return lend


class _Failing:
    """A License Server answering every request with a 500."""

    async def send(self, request: lcp.Request) -> lcp.Reply:
        return lcp.Reply(500, b"")


@pytest.fixture
def failing_server():
    def failing(servers: lcp_router.Configured) -> lcp.Client:
        return lcp.Client(servers, _Failing())

    app.dependency_overrides[lcp_router.lcp_client] = failing
    yield
    app.dependency_overrides.pop(lcp_router.lcp_client, None)


def _licence(client, user, loan_id):
    return client.get(f"{URL}/loans/{loan_id}/licence", headers=user["headers"])


def _recorded_member(db, user) -> None:
    """The recorder's opaque member id on this account, so a request matches the recording."""
    db.get(User, user["user"]["id"]).lcp_member_id = "7d0b4c2e-member-opaque-id"
    db.commit()


@pytest.mark.parametrize("settings", [V1, V2], ids=["v1", "v2"])
class TestTheLicence:
    @pytest.fixture(autouse=True)
    def _configured(self, client, admin, library_mode, encryption_key, settings) -> None:
        assert client.put(f"{URL}/settings", json=settings, headers=admin["headers"]).status_code == 200

    @pytest.fixture
    def served(self, client, db, member, lcp_loan, replay):
        """The licence the borrower is served for a loan ending at the recorded end."""
        _recorded_member(db, member)
        _set_passphrase(client, member)
        replay("issue")
        return _licence(client, member, lcp_loan(member))

    def test_it_is_served_as_an_lcpl_file(self, served):
        assert served.status_code == 200, served.text
        assert served.headers["content-type"] == LICENCE_TYPE
        assert served.headers["content-disposition"].endswith('.lcpl"')

    def test_its_signature_verifies_against_the_test_certificate(self, served):
        document = served.json()
        signature = document.pop("signature")
        assert base64.b64decode(signature["certificate"]) == TEST_CERTIFICATE.public_bytes(Encoding.DER)
        canonical = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
        public_key = TEST_CERTIFICATE.public_key()
        assert isinstance(public_key, rsa.RSAPublicKey)
        public_key.verify(
            base64.b64decode(signature["value"]), canonical, padding.PKCS1v15(), hashes.SHA256()
        )

    def test_it_opens_with_the_members_passphrase(self, served):
        """The basic profile's `key_check` is the licence id, encrypted under the passphrase's SHA 256."""
        document = served.json()
        key = hashlib.sha256(PASSPHRASE.encode()).digest()
        sealed = base64.b64decode(document["encryption"]["user_key"]["key_check"])
        decryptor = Cipher(algorithms.AES(key), modes.CBC(sealed[:16])).decryptor()
        plain = decryptor.update(sealed[16:]) + decryptor.finalize()
        assert plain[: -plain[-1]].decode() == document["id"]

    def test_it_ends_when_the_loan_does(self, served):
        assert served.json()["rights"]["end"] == ENDS.strftime("%Y-%m-%dT%H:%M:%SZ")

    def test_another_members_loan_is_a_404_to_an_admin_as_well(
        self, client, admin, member, other_user, lcp_loan, replay, settings
    ):
        held = replay("issue")
        loan = lcp_loan(other_user)
        assert [_licence(client, user, loan).status_code for user in (admin, member)] == [404, 404]
        assert len(held["transport"].exchanges) == 1

    def test_a_loan_whose_file_has_no_lcp_link_is_a_404(self, client, db, member, lcp_loan, settings):
        loan = lcp_loan(member)
        db.get(DigitalLoan, loan).book.digital_copy.lcp_content_id = None
        db.commit()
        assert _licence(client, member, loan).status_code == 404

    def test_a_borrower_with_no_passphrase_is_a_409(self, client, member, lcp_loan, replay, settings):
        held = replay("issue")
        res = _licence(client, member, lcp_loan(member))
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "no_lcp_passphrase")
        assert len(held["transport"].exchanges) == 1

    def test_an_ended_loan_is_a_410(self, client, member, lcp_loan, monkeypatch, settings):
        loan = lcp_loan(member)
        _set_passphrase(client, member)
        monkeypatch.setattr(lcp_router, "_now", lambda: ENDS)
        res = _licence(client, member, loan)
        assert (res.status_code, res.json()["detail"]["code"]) == (410, "loan_ended")

    def test_a_file_unlinked_while_its_licence_is_asked_for_is_answered_as_never_linked(
        self, client, member, lcp_loan, monkeypatch, settings
    ):
        """An admin removing the link between the route's check and the request reads as never linked."""

        async def unlinked(*_):
            raise lcp_licences.Refused(lcp_licences.Refusal.NO_CONTENT)

        monkeypatch.setattr(lcp_licences, "licence", unlinked)
        _set_passphrase(client, member)
        res = _licence(client, member, lcp_loan(member))
        assert (res.status_code, res.json()) == (404, {"detail": "Loan not found"})

    def test_content_the_server_no_longer_holds_is_a_409(
        self, client, db, member, lcp_loan, replay, settings
    ):
        _recorded_member(db, member)
        _set_passphrase(client, member)
        replay("issue_unknown_content")
        res = _licence(client, member, lcp_loan(member, UNKNOWN))
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "unknown_lcp_content")

    def test_a_server_that_cannot_answer_is_a_502_and_stores_nothing(
        self, client, db, member, lcp_loan, monkeypatch, settings
    ):
        async def unreachable(self, wanted):
            raise lcp.Unreachable("from the test")

        monkeypatch.setattr(lcp.Client, "issue", unreachable)
        _set_passphrase(client, member)
        loan = lcp_loan(member)
        res = _licence(client, member, loan)
        assert (res.status_code, res.json()["detail"]["code"]) == (502, "lcp_unreachable")
        db.expire_all()
        assert db.get(DigitalLoan, loan).lcp_licence_id is None

    @pytest.mark.usefixtures("failing_server")
    def test_a_502_names_no_part_of_the_servers_address(self, client, member, lcp_loan, settings):
        _set_passphrase(client, member)
        address = urlsplit(settings["license_server_url"])
        res = _licence(client, member, lcp_loan(member))
        assert res.status_code == 502
        for part in (address.hostname, str(address.port), address.path.strip("/"), CONTENT, "contents"):
            assert not part or part not in res.text, part

    @pytest.mark.usefixtures("failing_server")
    def test_a_502_is_logged_for_the_admin_with_the_loan_alone(self, client, member, lcp_loan, settings):
        _set_passphrase(client, member)
        loan = lcp_loan(member)
        with rendered_records() as records:
            assert _licence(client, member, loan).status_code == 502
        logged = [r for r in records if r.get("event") == "lcp_licence.not_issued"]
        assert [r["digital_loan_id"] for r in logged] == [loan]
        assert "lcp.test" not in json.dumps(logged)
