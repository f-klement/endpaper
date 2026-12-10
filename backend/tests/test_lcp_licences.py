"""Tests for backend/lcp_licences.py: a member's LCP passphrase, and one licence per loan.

The License Server is the recorded exchanges of `tests/fixtures/lcp/`, replayed
by `tests/test_lcp.py`'s `Replay`, which refuses a request differing from the
recorded one in any field. So a licence issued here was asked for exactly as
the recorder asked: the opaque member id, the digest of the test passphrase,
its hint and the loan's end. The served licence's signature and `key_check`
are `tests/routers/test_lcp.py`. Nothing here touches the network.
"""

import asyncio
import dataclasses
import json
import uuid
from datetime import datetime

import pytest
import respx
from sqlalchemy import select, update
from sqlalchemy.orm import Session

import digital_loans
import lcp
import lcp_licences
from database import engine
from enums import RightsBasis
from models import DigitalCopy, DigitalLoan, LcpSurplusLicence, TallyMonth, User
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
        with rendered_records() as records:
            assert run(lcp_licences.licence(db, _lost_race_unrevoked(db, loan), loan, NOW)) == "{}"
        kept = [
            (r["digital_loan_id"], r["lcp_licence_id"])
            for r in records
            if r.get("event") == "lcp_licence.surplus_kept"
        ]
        assert kept == [(loan.id, recorded("issue_third")["id"])]

    def test_a_surplus_licence_the_server_keeps_is_kept_for_the_poll_to_revoke(self, db, member, loan):
        with_passphrase(db, member)
        run(lcp_licences.licence(db, _lost_race_unrevoked(db, loan), loan, NOW))
        kept = db.scalars(select(LcpSurplusLicence)).all()
        assert [(row.digital_loan_id, row.licence_id) for row in kept] == [
            (loan.id, recorded("issue_third")["id"])
        ]

    def test_a_file_whose_lcp_link_was_removed_is_refused_as_unlinked(self, db, member, loan):
        """Not as a missing passphrase, which would send the borrower to set one."""
        with_passphrase(db, member)
        loan.book.digital_copy.lcp_content_id = None
        db.commit()
        with pytest.raises(lcp_licences.Refused) as refused:
            run(lcp_licences.licence(db, lcp.Client(V1, Replay(V1)), loan, NOW))
        assert refused.value.reason is lcp_licences.Refusal.NO_CONTENT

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


def _lost_race_unrevoked(db, loan) -> lcp.Client:
    """A License Server issuing `issue_third` while another fetch stores its licence.

    Every revoke fails, so the surplus is the server's to keep.
    """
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
    return lcp.Client(V1, replay)


# ── A licence ending with its loan ────────────────────────────────────────────

#: The licence ids the recorded status and revoke exchanges name.
RETURNED_OR_READY = recorded("status_returned")["id"]
CANCELLED = recorded("status_cancelled")["id"]
REVOKED = recorded("status_revoked")["id"]


def holding(db, loan, licence_id: str) -> DigitalLoan:
    """`loan`, holding the licence `licence_id` as a first fetch would have stored it."""
    loan.lcp_licence_id = licence_id
    loan.lcp_licence = "{}"
    db.commit()
    return loan


def reread(db, loan) -> DigitalLoan:
    db.expire_all()
    return db.get(DigitalLoan, loan.id)


class _Server:
    """A Status Server answering each licence's status from `states`, and revoking any it holds.

    A licence in `failing` is answered with a 500, for both questions. One in
    `refusing` has its revoke refused with a 400, and reads the state it maps
    to after. `document` is added to every status document, `id` included.
    """

    def __init__(
        self,
        states: dict[str, str],
        failing: frozenset[str] = frozenset(),
        refusing: dict[str, str] | None = None,
        document: dict | None = None,
    ) -> None:
        self.states = states
        self.failing = failing
        self.refusing = refusing or {}
        self.document = document or {}
        self.revoked: list[str] = []

    async def send(self, request: lcp.Request) -> lcp.Reply:
        licence_id = request.url.split("/licenses/")[1].split("/")[0]
        if licence_id in self.failing:
            return lcp.Reply(500, b"")
        if licence_id not in self.states:
            return lcp.Reply(404, b"")
        if request.method == "PATCH":
            return self._revoke(licence_id)
        status = {"id": licence_id, "status": self.states[licence_id]} | self.document
        return lcp.Reply(200, json.dumps(status).encode())

    def _revoke(self, licence_id: str) -> lcp.Reply:
        if licence_id in self.refusing:
            self.states[licence_id] = self.refusing[licence_id]
            return lcp.Reply(400, b"")
        self.revoked.append(licence_id)
        self.states[licence_id] = "revoked"
        return lcp.Reply(200, b"")


class _Dark:
    """A Status Server that never answers, as the transport reports a timeout."""

    def __init__(self) -> None:
        self.asked = 0

    async def send(self, request: lcp.Request) -> lcp.Reply:
        self.asked += 1
        raise lcp.Unanswered("ConnectTimeout from the test")


def lending(db, loan, borrower: dict, licence_id: str) -> DigitalLoan:
    """A second loan of `loan`'s Book, to `borrower`, holding `licence_id`."""
    other = DigitalLoan(
        book_id=loan.book_id,
        borrower_user_id=borrower["user"]["id"],
        started_at=loan.started_at,
        ends_at=loan.ends_at,
        lcp_licence_id=licence_id,
        lcp_licence="{}",
    )
    db.add(other)
    db.commit()
    return other


def closed_states(records) -> list[str]:
    return [r["state"] for r in records if r.get("event") == "lcp_licence.closed"]


class TestThePoll:
    @pytest.mark.parametrize(
        ("exchange_name", "licence_id"),
        [
            ("status_returned", RETURNED_OR_READY),
            ("status_cancelled", CANCELLED),
            ("status_revoked", REVOKED),
        ],
        ids=["returned", "cancelled", "revoked"],
    )
    def test_a_licence_given_up_at_the_server_ends_its_loan(self, db, loan, exchange_name, licence_id):
        holding(db, loan, licence_id)
        replay = Replay(V1, exchange_name)
        run(lcp_licences.poll(db, NOW, lcp.Client(V1, replay)))
        polled = reread(db, loan)
        assert (polled.given_back_at, polled.lcp_licence_closed_at) == (NOW, NOW)
        assert replay.exchanges == []

    def test_an_active_licence_of_an_active_loan_is_left_as_it_is(self, db, loan):
        holding(db, loan, RETURNED_OR_READY)
        run(lcp_licences.poll(db, NOW, lcp.Client(V1, Replay(V1, "status_active"))))
        polled = reread(db, loan)
        assert (polled.given_back_at, polled.lcp_licence_closed_at) == (None, None)

    def test_a_licence_still_open_after_its_loan_ran_out_is_revoked(self, db, loan):
        holding(db, loan, RETURNED_OR_READY)
        server = _Server({RETURNED_OR_READY: "active"})
        run(lcp_licences.poll(db, ENDS, lcp.Client(V1, server)))
        assert server.revoked == [RETURNED_OR_READY]
        assert reread(db, loan).lcp_licence_closed_at == ENDS

    def test_a_licence_renewed_at_the_server_is_revoked_at_its_loans_end_which_stays(self, db, loan):
        """Q295: file loans do not renew, whatever end the status document now shows."""
        holding(db, loan, RETURNED_OR_READY)
        renewed = {
            "updated": {"license": "2026-12-20T09:00:00Z", "status": "2026-12-20T09:00:00Z"},
            "potential_rights": {"end": "2027-02-19T14:09:58Z"},
            "events": [{"type": "renew", "timestamp": "2026-12-20T09:00:00Z", "id": "device-1"}],
        }
        server = _Server({RETURNED_OR_READY: "active"}, document=renewed)
        after = datetime(2026, 12, 21, 15, 0)
        run(lcp_licences.poll(db, after, lcp.Client(V1, server)))
        polled = reread(db, loan)
        assert server.revoked == [RETURNED_OR_READY]
        assert (polled.ends_at, polled.lcp_licence_closed_at) == (ENDS, after)

    def test_a_licence_still_open_after_its_loan_was_given_back_is_revoked(self, db, loan):
        """As `digital_loans.end_all` leaves one, when a Book or its file leaves lending."""
        holding(db, loan, RETURNED_OR_READY)
        loan.given_back_at = NOW
        db.commit()
        server = _Server({RETURNED_OR_READY: "ready"})
        run(lcp_licences.poll(db, NOW, lcp.Client(V1, server)))
        assert server.revoked == [RETURNED_OR_READY]

    def test_an_ended_loans_licence_whose_revoke_is_refused_but_reads_returned_is_closed(self, db, loan):
        """Otherwise the poll would retry the revoke every hour until the loan is pruned."""
        holding(db, loan, RETURNED_OR_READY)
        server = _Server({RETURNED_OR_READY: "active"}, refusing={RETURNED_OR_READY: "returned"})
        with rendered_records() as records:
            assert run(lcp_licences.poll(db, ENDS, lcp.Client(V1, server))) is True
        assert reread(db, loan).lcp_licence_closed_at == ENDS
        assert closed_states(records) == ["returned"]

    def test_an_ended_loans_licence_whose_revoke_is_refused_and_still_opens_is_asked_again(self, db, loan):
        holding(db, loan, RETURNED_OR_READY)
        server = _Server({RETURNED_OR_READY: "active"}, refusing={RETURNED_OR_READY: "active"})
        assert run(lcp_licences.poll(db, ENDS, lcp.Client(V1, server))) is False
        assert reread(db, loan).lcp_licence_closed_at is None

    def test_an_expired_licence_of_an_ended_loan_is_closed_and_not_revoked(self, db, loan):
        holding(db, loan, RETURNED_OR_READY)
        server = _Server({RETURNED_OR_READY: "expired"})
        run(lcp_licences.poll(db, ENDS, lcp.Client(V1, server)))
        assert server.revoked == []
        assert reread(db, loan).lcp_licence_closed_at == ENDS

    def test_a_closed_licence_is_never_asked_after(self, db, loan):
        holding(db, loan, RETURNED_OR_READY)
        run(lcp_licences.poll(db, NOW, lcp.Client(V1, Replay(V1, "status_returned"))))
        silent = Replay(V1)
        run(lcp_licences.poll(db, NOW, lcp.Client(V1, silent)))
        assert silent.exchanges == []

    def test_a_status_naming_another_licence_is_not_acted_on(self, db, loan):
        """Q151: ending the loan would free its place while its reader still holds a working licence."""
        holding(db, loan, RETURNED_OR_READY)
        server = _Server({RETURNED_OR_READY: "returned"}, document={"id": CANCELLED})
        assert run(lcp_licences.poll(db, NOW, lcp.Client(V1, server))) is False
        polled = reread(db, loan)
        assert (polled.given_back_at, polled.lcp_licence_closed_at) == (None, None)

    def test_one_licence_the_server_fails_leaves_the_rest_polled_and_fails_the_pass(
        self, db, loan, other_user
    ):
        """The pass's failure is what makes the chore's heartbeat say so."""
        holding(db, loan, RETURNED_OR_READY)
        other = lending(db, loan, other_user, CANCELLED)
        server = _Server({CANCELLED: "cancelled"}, failing=frozenset({RETURNED_OR_READY}))
        assert run(lcp_licences.poll(db, NOW, lcp.Client(V1, server))) is False
        assert reread(db, other).given_back_at == NOW
        assert reread(db, loan).lcp_licence_closed_at is None

    def test_a_status_over_the_cap_leaves_the_rest_polled(self, db, loan, other_user):
        """Through the real transport: the cap is refused at once, so it is not a dark server."""
        holding(db, loan, RETURNED_OR_READY)
        other = lending(db, loan, other_user, CANCELLED)
        servers = dataclasses.replace(V1, status_url="http://10.0.0.5:8990")
        with respx.mock() as mock:
            mock.get(f"http://10.0.0.5:8990/licenses/{RETURNED_OR_READY}/status").respond(
                content=b"x" * (lcp.MAX_REPLY_BYTES + 1)
            )
            mock.get(f"http://10.0.0.5:8990/licenses/{CANCELLED}/status").respond(
                json={"id": CANCELLED, "status": "cancelled"}
            )
            assert run(lcp_licences.poll(db, NOW, lcp.Client(servers))) is False
        assert reread(db, other).given_back_at == NOW
        assert reread(db, loan).lcp_licence_closed_at is None

    def test_an_unanswered_server_is_asked_once_a_pass(self, db, loan, other_user):
        """Each unanswered request waits out the timeout, and the ticker's next digest waits on the pass."""
        holding(db, loan, RETURNED_OR_READY)
        lending(db, loan, other_user, CANCELLED)
        db.add(LcpSurplusLicence(digital_loan_id=loan.id, licence_id=REVOKED))
        db.commit()
        dark = _Dark()
        with rendered_records() as records:
            assert run(lcp_licences.poll(db, NOW, lcp.Client(V1, dark))) is False
        assert dark.asked == 1
        assert [r["unread"] for r in records if r.get("event") == "lcp_licence.poll_stopped"] == [3]

    def test_an_unanswered_server_is_asked_once_for_kept_surplus_licences(self, db, loan):
        db.add_all(
            [
                LcpSurplusLicence(digital_loan_id=loan.id, licence_id=licence)
                for licence in (REVOKED, CANCELLED)
            ]
        )
        db.commit()
        dark = _Dark()
        assert run(lcp_licences.poll(db, NOW, lcp.Client(V1, dark))) is False
        assert dark.asked == 1

    def test_nothing_is_asked_while_lcp_is_not_configured(self, db, loan):
        holding(db, loan, RETURNED_OR_READY)
        run(lcp_licences.poll(db, NOW))
        assert reread(db, loan).lcp_licence_closed_at is None

    def test_a_kept_surplus_licence_is_revoked_and_forgotten(self, db, loan):
        db.add(LcpSurplusLicence(digital_loan_id=loan.id, licence_id=REVOKED))
        db.commit()
        replay = Replay(V1, "revoke")
        run(lcp_licences.poll(db, NOW, lcp.Client(V1, replay)))
        assert replay.exchanges == []
        assert db.scalars(select(LcpSurplusLicence)).all() == []

    def test_a_surplus_licence_the_server_still_fails_is_kept_for_the_next_pass(self, db, loan):
        db.add(LcpSurplusLicence(digital_loan_id=loan.id, licence_id=REVOKED))
        db.commit()
        server = _Server({}, failing=frozenset({REVOKED}))
        assert run(lcp_licences.poll(db, NOW, lcp.Client(V1, server))) is False
        assert [row.licence_id for row in db.scalars(select(LcpSurplusLicence))] == [REVOKED]

    def test_a_surplus_licence_whose_revoke_is_refused_but_reads_cancelled_is_forgotten(self, db, loan):
        db.add(LcpSurplusLicence(digital_loan_id=loan.id, licence_id=REVOKED))
        db.commit()
        server = _Server({REVOKED: "cancelled"}, refusing={REVOKED: "cancelled"})
        assert run(lcp_licences.poll(db, NOW, lcp.Client(V1, server))) is True
        assert db.scalars(select(LcpSurplusLicence)).all() == []


def tallied(db) -> dict[tuple[str, str], int]:
    """Every month count of a licence or a loan written, by measure and detail, summed over the rest."""
    counted: dict[tuple[str, str], int] = {}
    measures = ("lcp_issued", "lcp_closed", "file_given_back")
    for row in db.query(TallyMonth).filter(TallyMonth.measure.in_(measures)):
        counted[(row.measure, row.detail)] = counted.get((row.measure, row.detail), 0) + row.value
    return counted


class TestEachLicenceEventIsCounted:
    """Design DIG7, and DIG1's loans given up at the server."""

    def test_a_licence_issued_and_served_again_counts_once(self, db, member, loan):
        with_passphrase(db, member)
        run(lcp_licences.licence(db, lcp.Client(V1, Replay(V1, "issue")), loan, NOW))
        run(lcp_licences.licence(db, lcp.Client(V1, Replay(V1)), loan, NOW))
        assert tallied(db) == {("lcp_issued", ""): 1}

    def test_a_licence_revoked_at_the_server_counts_its_loan_ended_there_and_its_close(self, db, loan):
        holding(db, loan, REVOKED)
        run(lcp_licences.poll(db, NOW, lcp.Client(V1, Replay(V1, "status_revoked"))))
        assert tallied(db) == {("file_given_back", "at_the_server"): 1, ("lcp_closed", "revoked"): 1}

    def test_a_licence_closed_after_its_loan_was_given_back_counts_no_second_end(self, db, loan):
        holding(db, loan, RETURNED_OR_READY)
        loan.given_back_at = NOW
        db.commit()
        run(lcp_licences.poll(db, NOW, lcp.Client(V1, _Server({RETURNED_OR_READY: "ready"}))))
        assert [measure for measure, _ in tallied(db)] == ["lcp_closed"]

    def test_an_early_return_racing_the_poll_counts_one_end_and_one_close(self, db, loan):
        """The poll ends the loan while the return awaits its revoke, from the row it read open."""
        holding(db, loan, REVOKED)
        assert loan.lcp_licence_closed_at is None
        with Session(bind=engine) as polling:
            run(lcp_licences.poll(polling, NOW, lcp.Client(V1, Replay(V1, "status_revoked"))))

        run(lcp_licences.withdraw(db, lcp.Client(V1, Replay(V1, "revoke")), loan, NOW))
        with pytest.raises(digital_loans.AlreadyEnded):
            digital_loans.give_back(db, loan, NOW)
        db.commit()
        assert tallied(db) == {("file_given_back", "at_the_server"): 1, ("lcp_closed", "revoked"): 1}

    def test_a_return_made_while_the_poll_asks_the_server_is_the_only_end_counted(self, db, loan):
        """The poll read the loan active; the borrower's end stands, counted as theirs alone."""
        holding(db, loan, REVOKED)
        with Session(bind=engine) as polling:
            server = _ReturnedWhileAsked(db, loan, Replay(V1, "status_revoked"))
            run(lcp_licences.poll(polling, NOW, lcp.Client(V1, server)))
        assert tallied(db) == {("file_given_back", "returned"): 1, ("lcp_closed", "revoked"): 1}


class _ReturnedWhileAsked:
    """A transport whose borrower gives `loan` back, committed, before the server answers."""

    def __init__(self, db: Session, loan: DigitalLoan, answering: Replay) -> None:
        self.db = db
        self.loan = loan
        self.answering = answering

    async def send(self, request: lcp.Request) -> lcp.Reply:
        digital_loans.give_back(self.db, self.loan, NOW)
        self.db.commit()
        return await self.answering.send(request)


class TestAnEarlyReturnWithdrawsTheLicence:
    def test_the_open_licence_is_revoked_and_closed(self, db, loan):
        holding(db, loan, REVOKED)
        replay = Replay(V1, "revoke")
        run(lcp_licences.withdraw(db, lcp.Client(V1, replay), loan, NOW))
        db.commit()
        assert replay.exchanges == []
        assert reread(db, loan).lcp_licence_closed_at == NOW

    def test_a_licence_the_server_no_longer_holds_needs_no_revoke(self, db, loan):
        holding(db, loan, REVOKED)
        run(lcp_licences.withdraw(db, lcp.Client(V1, _Server({})), loan, NOW))
        db.commit()
        assert reread(db, loan).lcp_licence_closed_at == NOW

    def test_a_licence_the_server_no_longer_holds_is_logged_as_unknown(self, db, loan):
        """Not as revoked by Endpaper: no revoke happened."""
        holding(db, loan, REVOKED)
        with rendered_records() as records:
            run(lcp_licences.withdraw(db, lcp.Client(V1, _Server({})), loan, NOW))
            db.commit()
        assert closed_states(records) == ["unknown"]

    def test_a_licence_returned_at_the_server_whose_revoke_is_refused_is_closed(self, db, loan):
        """Otherwise the borrower's return would answer 502 until the hourly poll."""
        holding(db, loan, REVOKED)
        server = _Server({REVOKED: "returned"}, refusing={REVOKED: "returned"})
        run(lcp_licences.withdraw(db, lcp.Client(V1, server), loan, NOW))
        db.commit()
        assert reread(db, loan).lcp_licence_closed_at == NOW

    def test_a_licence_is_not_withdrawn_while_lcp_is_not_configured(self, db, loan):
        holding(db, loan, REVOKED)
        with pytest.raises(lcp.LcpError):
            run(lcp_licences.withdraw(db, None, loan, NOW))

    def test_a_loan_holding_no_licence_asks_nothing(self, db, loan):
        run(lcp_licences.withdraw(db, None, loan, NOW))
        assert reread(db, loan).lcp_licence_closed_at is None
