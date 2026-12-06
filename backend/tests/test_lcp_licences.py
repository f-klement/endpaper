"""Tests for backend/lcp_licences.py: a member's LCP passphrase, and one licence per loan.

The License Server is the recorded exchanges of `tests/fixtures/lcp/`, replayed
by `tests/test_lcp.py`'s `Replay`, which refuses a request differing from the
recorded one in any field. So a licence issued here was asked for exactly as
the recorder asked: the opaque member id, the digest of the test passphrase,
its hint and the loan's end. The served licence's signature and `key_check`
are `tests/routers/test_lcp.py`. Nothing here touches the network.
"""

import asyncio
import json
import uuid
from datetime import datetime

import pytest
from sqlalchemy import update

import lcp
import lcp_licences
from enums import RightsBasis
from models import DigitalCopy, DigitalLoan, User
from tests.helpers import rendered_records
from tests.test_lcp import V1, Replay, exchange

#: What the licence requests that recorded the fixtures carried.
PASSPHRASE = "endpaper test passphrase"
HINT = "The passphrase set in your profile"
MEMBER_ID = "7d0b4c2e-member-opaque-id"
CONTENT = "6f1c2a9e-3b2d-4c8e-9a41-0d6e5b7f8a10"
#: The recorded licences' end, so a loan ending then asks what was recorded.
ENDS = datetime(2026, 12, 21, 14, 9, 58)
NOW = datetime(2026, 12, 1, 12, 0)


def run(coroutine):
    return asyncio.run(coroutine)


@pytest.fixture
def loan(db, admin, member, make_book):
    """A loan to `member`, of a file linked to the recorded content, ending at `ENDS`."""
    book = make_book(admin["headers"], title="Moby-Dick", format="ebook")["id"]
    copy = DigitalCopy(
        book_id=book,
        store_path="a.epub",
        rights_basis=RightsBasis.LICENSED,
        copies_held=1,
        attested_at=datetime(2026, 11, 30),
        lcp_content_id=CONTENT,
    )
    lent = DigitalLoan(
        book_id=book, borrower_user_id=member["user"]["id"], started_at=datetime(2026, 11, 30), ends_at=ENDS
    )
    db.add_all([copy, lent])
    db.commit()
    return lent


def with_passphrase(db, user: dict) -> User:
    """The account, its passphrase set to the recorder's, under the recorder's member id."""
    member = db.get(User, user["user"]["id"])
    member.lcp_member_id = MEMBER_ID
    lcp_licences.set_passphrase(db, member, PASSPHRASE, HINT)
    db.commit()
    return member


def recorded(name: str) -> dict:
    return exchange(V1, name)["response"]["body"]


class TestThePassphrase:
    def test_only_its_digest_is_stored(self, db, member):
        """Cross checked against the recorder, which took the digest with `sha256sum`."""
        stored = with_passphrase(db, member)
        recorded_key = exchange(V1, "issue")["request"]["body"]["encryption"]["user_key"]
        assert stored.lcp_passphrase_digest == recorded_key["hex_value"]
        assert PASSPHRASE not in json.dumps(
            {c.name: str(getattr(stored, c.name)) for c in User.__table__.columns}
        )

    def test_the_member_id_is_drawn_once_and_kept_by_a_new_passphrase(self, db, member):
        account = db.get(User, member["user"]["id"])
        lcp_licences.set_passphrase(db, account, PASSPHRASE, HINT)
        first = account.lcp_member_id
        lcp_licences.set_passphrase(db, account, "another passphrase", "another hint")
        assert account.lcp_member_id == first

    def test_the_member_id_is_random_and_names_no_account(self, db, member, other_user):
        drawn = []
        for user in (member, other_user):
            account = db.get(User, user["user"]["id"])
            lcp_licences.set_passphrase(db, account, PASSPHRASE, HINT)
            assert account.lcp_member_id not in {str(account.id), account.username}
            drawn.append(uuid.UUID(account.lcp_member_id))
        assert drawn[0] != drawn[1]


class TestALicencePerLoan:
    def test_the_first_fetch_stores_the_servers_licence_on_the_loan(self, db, member, loan):
        with_passphrase(db, member)
        client = lcp.Client(V1, Replay(V1, "issue"))
        document = run(lcp_licences.licence(db, client, loan, NOW))
        db.expire_all()
        stored = db.get(DigitalLoan, loan.id)
        assert json.loads(document) == recorded("issue")
        assert (stored.lcp_licence_id, stored.lcp_licence) == (recorded("issue")["id"], document)

    def test_a_second_fetch_serves_the_same_licence_and_asks_the_server_nothing(self, db, member, loan):
        with_passphrase(db, member)
        first = run(lcp_licences.licence(db, lcp.Client(V1, Replay(V1, "issue")), loan, NOW))
        silent = Replay(V1)
        assert run(lcp_licences.licence(db, lcp.Client(V1, silent), loan, NOW)) == first

    def test_a_fetch_racing_another_keeps_the_first_licence_and_revokes_its_own(self, db, member, loan):
        """Q151: the server is left holding one live licence per loan, whichever fetch won."""
        with_passphrase(db, member)
        winner = json.dumps(recorded("issue"))
        replay = Replay(V1, "issue_third", "revoke_ready")
        answer = replay.send

        async def raced(request: lcp.Request) -> lcp.Reply:
            # The other fetch stores its licence while this one waits on the server.
            if request.method == "POST":
                db.execute(
                    update(DigitalLoan)
                    .where(DigitalLoan.id == loan.id)
                    .values(lcp_licence_id=recorded("issue")["id"], lcp_licence=winner)
                )
                db.commit()
            return await answer(request)

        replay.send = raced  # type: ignore[method-assign]
        assert run(lcp_licences.licence(db, lcp.Client(V1, replay), loan, NOW)) == winner
        assert replay.exchanges == []

    def test_an_ended_loan_is_refused_before_the_server_is_asked(self, db, member, loan):
        with_passphrase(db, member)
        replay = Replay(V1, "issue")
        with pytest.raises(lcp_licences.Refused) as refused:
            run(lcp_licences.licence(db, lcp.Client(V1, replay), loan, ENDS))
        assert refused.value.reason is lcp_licences.Refusal.LOAN_ENDED
        assert len(replay.exchanges) == 1

    def test_a_borrower_with_no_passphrase_is_refused_before_the_server_is_asked(self, db, loan):
        replay = Replay(V1, "issue")
        with pytest.raises(lcp_licences.Refused) as refused:
            run(lcp_licences.licence(db, lcp.Client(V1, replay), loan, NOW))
        assert refused.value.reason is lcp_licences.Refusal.NO_PASSPHRASE
        assert len(replay.exchanges) == 1

    def test_a_surplus_licence_the_server_keeps_is_logged_and_the_kept_one_served(self, db, member, loan):
        with_passphrase(db, member)
        replay = Replay(V1, "issue_third")
        answer = replay.send

        async def raced(request: lcp.Request) -> lcp.Reply:
            if request.method != "POST":
                raise lcp.Unreachable("from the test")
            db.execute(
                update(DigitalLoan)
                .where(DigitalLoan.id == loan.id)
                .values(lcp_licence_id="kept", lcp_licence="{}")
            )
            db.commit()
            return await answer(request)

        replay.send = raced  # type: ignore[method-assign]
        with rendered_records() as records:
            assert run(lcp_licences.licence(db, lcp.Client(V1, replay), loan, NOW)) == "{}"
        kept = [
            (r["digital_loan_id"], r["lcp_licence_id"])
            for r in records
            if r.get("event") == "lcp_licence.surplus_kept"
        ]
        assert kept == [(loan.id, recorded("issue_third")["id"])]

    def test_a_licence_too_long_to_store_is_revoked_and_nothing_stored(self, db, member, loan):
        """Q151: otherwise every retry would leave the server one more licence for the loan."""
        with_passphrase(db, member)
        overlong = "x" * 129
        server = _Overlong(overlong)
        with pytest.raises(lcp.Unexpected):
            run(lcp_licences.licence(db, lcp.Client(V1, server), loan, NOW))
        assert [(method, overlong in url) for method, url in server.sent] == [
            ("POST", False),
            ("PATCH", True),
        ]
        db.expire_all()
        assert db.get(DigitalLoan, loan.id).lcp_licence_id is None


class _Overlong:
    """A License Server issuing the recorded licence under `licence_id`, and revoking anything."""

    def __init__(self, licence_id: str) -> None:
        self.licence_id = licence_id
        self.sent: list[tuple[str, str]] = []

    async def send(self, request: lcp.Request) -> lcp.Reply:
        self.sent.append((request.method, request.url))
        if request.method == "POST":
            return lcp.Reply(201, json.dumps(recorded("issue") | {"id": self.licence_id}).encode())
        return lcp.Reply(200, b"")


def test_no_log_line_carries_the_licence_the_digest_or_the_member_id(db, member, loan):
    with rendered_records() as records:
        with_passphrase(db, member)
        run(lcp_licences.licence(db, lcp.Client(V1, Replay(V1, "issue")), loan, NOW))
    assert {r.get("event") for r in records} >= {"lcp_passphrase.set", "lcp_licence.issued"}
    digest = exchange(V1, "issue")["request"]["body"]["encryption"]["user_key"]["hex_value"]
    written = json.dumps(records)
    for secret in (PASSPHRASE, digest, MEMBER_ID, recorded("issue")["encryption"]["user_key"]["key_check"]):
        assert secret not in written
