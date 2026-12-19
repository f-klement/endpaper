"""Tests for backend/notifications.py.

The outbound POST is intercepted with respx, so nothing here reaches a real
webhook. What is worth pinning is the three rules that are silent when they
break: private books never leave, a failed delivery retries, and the log
carries the host rather than the URL.
"""

import ast
import asyncio
import dataclasses
import hashlib
import hmac
import json
import logging
import os
import re
import smtplib
import threading
import time
import traceback
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
import respx
from sqlalchemy import select
from sqlalchemy.exc import OperationalError

import circulation
import fees
import lending
import mail_text
import mailer
import notifications
import patrons
import printing
import settings_store
from database import SessionLocal, engine
from enums import (
    FeePer,
    Locale,
    OverdueNotifyReason,
    OverdueSender,
    PickupState,
    PrintRole,
    SettingKey,
    Ticker,
)
from mail_text import Said
from models import (
    Book,
    Loan,
    MailTextOverride,
    Patron,
    PatronMessage,
    Pickup,
    PrintJob,
    PrintJobItem,
    TallyMonth,
    User,
)
from schemas.fees import FeeTermsIn
from tests.conftest import forget_any_encryption_key
from tests.helpers import a_minute_ago, a_pickup, rendered_records

HOOK = "https://hooks.example.org/t/abcdef"

#: The module tree the `ast` guards in this file read.
BACKEND = Path(__file__).resolve().parent.parent


def now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _in_english(digest: dict, **options) -> str:
    """`render_text` in English, the language these tests' expectations are written in."""
    return notifications.render_text(digest, voice=mail_text.Voice(Locale.EN), **options)


def units(text: str) -> int:
    """What Telegram measures a message in.

    Derived from the code points rather than re-encoding. Not calling
    `notifications._utf16_units` is not independence: the codec string is the
    part that can be wrong, and a copy of the expression carries the same one.
    `utf-16` would prepend a BOM and `utf-8` is a different count entirely, and
    a byte-for-byte copy agrees with either mistake.
    """
    return sum(2 if ord(character) > 0xFFFF else 1 for character in text)


@pytest.fixture(autouse=True)
def in_app_off(db):
    """Switch the in app channel off for every test in this file by default.

    **It ships on**, which is the whole of #86: it is the one channel that
    works with nothing configured, so a household that has set nothing up is
    still told. Every test below is about a channel that pushes, and with the
    fourth channel on it would sit first in `senders` and shift every index by
    one, which is a fixture problem dressed up as an assertion failure.

    So it is turned off here and turned back on where it is the subject:
    `TestTheInAppChannel` and `test_every_sender_is_handed_the_same_books`. The
    default itself is asserted in `TestTheInAppChannel`, not assumed.
    """
    settings_store.set_value(db, SettingKey.OVERDUE_IN_APP_ENABLED, "false")
    return db


@pytest.fixture
def in_app_on(db):
    """The shipped default, restored for the tests this channel is about."""
    settings_store.set_value(db, SettingKey.OVERDUE_IN_APP_ENABLED, "true")
    return db


@pytest.fixture
def configured(db, encryption_key):
    """A webhook that is switched on, with no secret."""
    settings_store.set_value(db, SettingKey.OVERDUE_WEBHOOK_ENABLED, "true")
    settings_store.set_value(db, SettingKey.OVERDUE_WEBHOOK_URL, HOOK)
    settings_store.set_value(db, SettingKey.OVERDUE_WEBHOOK_SECRET, "")
    return db


@pytest.fixture
def lend(db, admin):
    """Put a book out, overdue by `days`, and return the loan."""

    def _lend(*, title="Dune", days=3, private=False, borrower="Kim", notified=None):
        book = Book(title=title, is_private=private, added_by_user_id=admin["user"]["id"])
        db.add(book)
        db.flush()
        loan = Loan(
            book_id=book.id,
            loaned_to_name=borrower,
            loaned_by_user_id=admin["user"]["id"],
            due_at=now() - timedelta(days=days),
            notified_at=notified,
        )
        db.add(loan)
        db.commit()
        db.refresh(loan)
        return loan

    return _lend


class TestCheckedUrl:
    def test_accepts_https(self):
        assert notifications.checked_url(HOOK) == HOOK

    def test_accepts_http(self):
        assert notifications.checked_url("http://box.lan/hook") == "http://box.lan/hook"

    @pytest.mark.parametrize(
        "url",
        ["file:///etc/passwd", "gopher://box/1", "javascript:alert(1)", "//box/hook"],
    )
    def test_refuses_anything_else(self, url):
        with pytest.raises(notifications.WebhookRefused):
            notifications.checked_url(url)

    def test_refuses_an_empty_setting(self):
        with pytest.raises(notifications.WebhookRefused):
            notifications.checked_url("")

    @pytest.mark.parametrize(
        "url",
        ["https://[hooks/t/abcdef", "https://127.0.0.1:99999/hooks/t/abcdef"],
    )
    def test_refuses_an_address_the_parser_raises_on_rather_than_raising_too(self, url):
        """A `ValueError` here is not a refusal, and nothing above it catches one.
        The port's range is checked only when `.port` is read, so the second
        row is the one a check that never reads it lets through."""
        with pytest.raises(notifications.WebhookRefused):
            notifications.checked_url(url)


class TestSelection:
    def test_picks_up_an_overdue_loan(self, db, lend):
        lend()
        assert len(notifications.due_for_reminder(db, now(), 7)) == 1

    def test_ignores_a_loan_that_is_not_yet_due(self, db, lend):
        lend(days=-3)
        assert notifications.due_for_reminder(db, now(), 7) == []

    def test_ignores_a_loan_with_no_due_date(self, db, admin):
        book = Book(title="Dune", added_by_user_id=admin["user"]["id"])
        db.add(book)
        db.flush()
        db.add(
            Loan(
                book_id=book.id,
                loaned_to_name="Kim",
                loaned_by_user_id=admin["user"]["id"],
            )
        )
        db.commit()
        assert notifications.due_for_reminder(db, now(), 7) == []

    def test_ignores_a_returned_loan(self, db, lend):
        loan = lend()
        loan.returned_at = now()
        db.commit()
        assert notifications.due_for_reminder(db, now(), 7) == []

    def test_excludes_a_private_book(self, db, lend):
        """A webhook has no member identity and lands in a channel the whole
        library reads."""
        lend(private=True)
        assert notifications.due_for_reminder(db, now(), 7) == []

    def test_counts_what_privacy_held_back(self, db, lend):
        lend(private=True)
        assert notifications.count_private_overdue(db, now()) == 1

    def test_excludes_and_counts_a_copy_on_a_restricted_shelf(self, db, lend):
        """Ticket 824 phase 2: the channel is told of it no more than of a
        private copy, and the count of what was held back includes it."""
        from models import Collection

        loan = lend()
        shelf = Collection(name="Archive", name_folded="archive", access="restricted")
        db.add(shelf)
        db.flush()
        db.get(Book, loan.book_id).collection_id = shelf.id
        db.commit()

        assert notifications.due_for_reminder(db, now(), 7) == []
        assert notifications.count_private_overdue(db, now()) == 1

    def test_a_copy_on_a_reserved_shelf_is_not_held_back(self, db, lend):
        from models import Collection

        loan = lend()
        shelf = Collection(name="Reference", name_folded="reference", access="reserved")
        db.add(shelf)
        db.flush()
        db.get(Book, loan.book_id).collection_id = shelf.id
        db.commit()

        assert len(notifications.due_for_reminder(db, now(), 7)) == 1
        assert notifications.count_private_overdue(db, now()) == 0

    def test_a_reading_room_loan_reaches_the_staff_digest(self, db, lend):
        """Owner, Q197 of ticket 848: overdue for staff, marked on the loan."""
        loan = lend()
        loan.in_building = True
        db.commit()
        assert [each.id for each in notifications.due_for_reminder(db, now(), 7)] == [loan.id]

    def test_the_digest_marks_a_reading_room_loan(self, db, lend):
        """Owner, Q197 of ticket 848: on the digest, marked Reading room."""
        ordinary, in_building = lend(title="Out"), lend(title="Study")
        in_building.in_building = True
        db.commit()
        digest = notifications.build_digest(notifications.due_for_reminder(db, now(), 7), now())
        marks = {entry["loan_id"]: entry["in_building"] for entry in digest["loans"]}
        assert marks == {ordinary.id: False, in_building.id: True}

    def test_the_private_count_ignores_when_a_reminder_last_went_out(self, db, lend):
        """A book that was public when it was chased and was made private
        afterwards is the only way a private loan carries `notified_at` at all.
        Filtering on it hid exactly those for the length of the interval, so the
        count under-reported the thing it exists to report."""
        lend(private=True, notified=now() - timedelta(days=1))
        assert notifications.count_private_overdue(db, now()) == 1

    def test_ignores_a_trashed_book(self, db, lend):
        loan = lend()
        book = db.get(Book, loan.book_id)
        book.deleted_at = now()
        db.commit()
        assert notifications.due_for_reminder(db, now(), 7) == []

    def test_skips_a_loan_reminded_within_the_interval(self, db, lend):
        lend(notified=now() - timedelta(days=2))
        assert notifications.due_for_reminder(db, now(), 7) == []

    def test_picks_it_up_again_once_the_interval_has_passed(self, db, lend):
        lend(notified=now() - timedelta(days=9))
        assert len(notifications.due_for_reminder(db, now(), 7)) == 1


class TestTheDigest:
    def test_names_the_event_and_every_loan(self, db, lend):
        lend(title="Dune", days=4, borrower="Kim")
        digest = notifications.build_digest(notifications.due_for_reminder(db, now(), 7), now())

        assert digest["event"] == "overdue_loans"
        assert digest["count"] == 1
        assert digest["loans"][0]["title"] == "Dune"
        assert digest["loans"][0]["borrower"] == "Kim"
        assert digest["loans"][0]["days_overdue"] == 4

    def test_names_a_member_borrower_by_username(self, db, lend, member):
        loan = lend()
        loan.loaned_to_name = None
        loan.loaned_to_user_id = member["user"]["id"]
        db.commit()

        digest = notifications.build_digest(notifications.due_for_reminder(db, now(), 7), now())
        assert digest["loans"][0]["borrower"] == "member"


class TestSigning:
    def test_the_receiver_can_verify_it(self):
        """Compared with `compare_digest`, which is what a receiver must use."""
        body = b'{"event":"overdue_loans"}'
        header = notifications.sign(body, "s3cret")

        expected = hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
        assert hmac.compare_digest(header, f"sha256={expected}")

    def test_a_different_body_does_not_verify(self):
        header = notifications.sign(b"one", "s3cret")
        assert not hmac.compare_digest(header, notifications.sign(b"two", "s3cret"))


@pytest.mark.asyncio
class TestRunDigest:
    async def test_sends_nothing_while_switched_off(self, db, lend):
        lend()
        result = await notifications.run_digest(db)
        assert result["sent"] is False
        assert result["reason"] is OverdueNotifyReason.DISABLED
        assert "switched off" in result["detail"]

    async def test_sends_nothing_without_a_url(self, db, lend):
        settings_store.set_value(db, SettingKey.OVERDUE_WEBHOOK_ENABLED, "true")
        lend()
        result = await notifications.run_digest(db)
        assert result["sent"] is False
        assert result["reason"] is OverdueNotifyReason.NO_URL

    async def test_a_url_a_restore_wrote_is_refused_before_the_send(self, db, lend):
        """The scheme is checked again here, not only in `SettingsUpdate`: a
        restore writes the settings table through Core."""
        settings_store.set_value(db, SettingKey.OVERDUE_WEBHOOK_ENABLED, "true")
        settings_store.set_value(db, SettingKey.OVERDUE_WEBHOOK_URL, "file:///etc/passwd")
        lend()

        result = await notifications.run_digest(db)

        assert result["reason"] is OverdueNotifyReason.NO_URL

    async def test_an_address_a_restore_wrote_that_cannot_be_parsed_is_refused_too(self, db, lend, caplog):
        """An unclosed IPv6 bracket makes the URL parser raise rather than
        answer. Refused, it names the setting; caught as unexpected, it would
        read as a code defect. The log names no host, because there is none to
        name, and never the URL."""
        settings_store.set_value(db, SettingKey.OVERDUE_WEBHOOK_ENABLED, "true")
        settings_store.set_value(db, SettingKey.OVERDUE_WEBHOOK_URL, "https://[hooks/t/abcdef")
        lend()

        with caplog.at_level(logging.DEBUG):
            result = await notifications.run_digest(db)

        assert result["reason"] is OverdueNotifyReason.NO_URL
        assert "to unknown was refused" in caplog.text
        assert "abcdef" not in caplog.text

    async def test_a_port_out_of_range_is_refused_before_any_connect(self, db, lend):
        """Let through, the connect fails as an `ExceptionGroup` around
        `OverflowError`, which is no refusal and no transport failure, so it
        would read as unexpected rather than as a setting to fix. The host is
        passed through respx deliberately: the suite's own router would
        otherwise answer for the connect and hide the failure this is about."""
        settings_store.set_value(db, SettingKey.OVERDUE_WEBHOOK_ENABLED, "true")
        settings_store.set_value(db, SettingKey.OVERDUE_WEBHOOK_URL, "https://127.0.0.1:99999/hooks/t/abcdef")
        lend()

        with respx.mock(assert_all_called=False) as mock:
            mock.route(host="127.0.0.1").pass_through()
            result = await notifications.run_digest(db)

        assert result["sent"] is False
        assert result["reason"] is OverdueNotifyReason.NO_URL

    async def test_sends_nothing_when_nothing_is_overdue(self, configured):
        result = await notifications.run_digest(configured)
        assert result["sent"] is False
        assert result["reason"] is OverdueNotifyReason.NOTHING_DUE
        assert result["loans"] == 0

    async def test_every_failure_names_a_reason(self, db, lend):
        """`sent: False` on its own made a refused webhook and a quiet week the
        same answer, which is what the button exists to tell apart."""
        lend()
        result = await notifications.run_digest(db)
        assert result["reason"] is not None

    async def test_posts_the_digest(self, configured, lend):
        lend()
        with respx.mock as mock:
            route = mock.post(HOOK).mock(return_value=httpx.Response(200))
            result = await notifications.run_digest(configured)

        assert result["sent"] is True
        # Null exactly when the send succeeded, which is the invariant the
        # client's rendering leans on.
        assert result["reason"] is None
        assert result["loans"] == 1
        body = json.loads(route.calls[0].request.content)
        assert body["event"] == "overdue_loans"

    async def test_a_sent_digest_stamps_the_loan(self, configured, lend):
        loan = lend()
        with respx.mock as mock:
            mock.post(HOOK).mock(return_value=httpx.Response(200))
            await notifications.run_digest(configured)

        configured.refresh(loan)
        assert loan.notified_at is not None

    async def test_the_same_loan_is_not_chased_twice_in_a_row(self, configured, lend):
        lend()
        with respx.mock as mock:
            mock.post(HOOK).mock(return_value=httpx.Response(200))
            await notifications.run_digest(configured)
            second = await notifications.run_digest(configured)

        assert second["sent"] is False

    async def test_a_failure_leaves_the_loan_to_retry(self, configured, lend):
        """The stamp goes on after a delivery that succeeded, never before."""
        loan = lend()
        with respx.mock as mock:
            mock.post(HOOK).mock(return_value=httpx.Response(500))
            result = await notifications.run_digest(configured)

        configured.refresh(loan)
        assert result["sent"] is False
        assert result["reason"] is OverdueNotifyReason.UNREACHABLE
        assert loan.notified_at is None

    async def test_a_transport_error_leaves_the_loan_to_retry(self, configured, lend):
        loan = lend()
        with respx.mock as mock:
            mock.post(HOOK).mock(side_effect=httpx.ConnectError("refused"))
            result = await notifications.run_digest(configured)

        configured.refresh(loan)
        assert result["sent"] is False
        assert loan.notified_at is None

    async def test_a_redirect_is_not_followed(self, configured, lend):
        """A 302 would send the library's book titles somewhere nobody
        approved."""
        lend()
        with respx.mock as mock:
            mock.post(HOOK).mock(
                return_value=httpx.Response(302, headers={"Location": "https://elsewhere.test/x"})
            )
            elsewhere = mock.post("https://elsewhere.test/x").mock(return_value=httpx.Response(200))
            result = await notifications.run_digest(configured)

        assert elsewhere.call_count == 0
        assert result["sent"] is False

    async def test_it_signs_the_body_when_a_secret_is_set(self, configured, lend):
        settings_store.set_value(configured, SettingKey.OVERDUE_WEBHOOK_SECRET, "s3cret")
        lend()
        with respx.mock as mock:
            route = mock.post(HOOK).mock(return_value=httpx.Response(200))
            await notifications.run_digest(configured)

        request = route.calls[0].request
        expected = hmac.new(b"s3cret", request.content, hashlib.sha256).hexdigest()
        assert hmac.compare_digest(request.headers["X-Endpaper-Signature"], f"sha256={expected}")

    async def test_a_secret_no_key_opens_refuses_the_send_rather_than_sending_unsigned(
        self, configured, lend
    ):
        settings_store.set_value(configured, SettingKey.OVERDUE_WEBHOOK_SECRET, "s3cret")
        forget_any_encryption_key()
        lend()
        with respx.mock as mock:
            route = mock.post(HOOK).mock(return_value=httpx.Response(200))
            result = await notifications.run_digest(configured)

        assert route.call_count == 0
        assert result["reason"] is OverdueNotifyReason.MISCONFIGURED

    async def test_it_sends_no_signature_without_a_secret(self, configured, lend):
        lend()
        with respx.mock as mock:
            route = mock.post(HOOK).mock(return_value=httpx.Response(200))
            await notifications.run_digest(configured)

        assert "X-Endpaper-Signature" not in route.calls[0].request.headers

    async def test_a_private_book_never_reaches_the_wire(self, configured, lend):
        lend(title="Public", private=False)
        lend(title="Secret", private=True)
        with respx.mock as mock:
            route = mock.post(HOOK).mock(return_value=httpx.Response(200))
            result = await notifications.run_digest(configured)

        assert b"Secret" not in route.calls[0].request.content
        assert result["skipped_private"] == 1

    async def test_a_failure_logs_the_host_and_not_the_url(self, configured, lend, caplog):
        """The URL may carry a token in its path or query string. Captured at
        DEBUG so no level hides an app line naming it. A connection failure
        means the HTTP library logs no request line at all, so the leak that
        line carried is caught by the success arm below, not by this one."""
        lend()
        with caplog.at_level(logging.DEBUG), respx.mock as mock:
            mock.post(HOOK).mock(side_effect=httpx.ConnectError("refused"))
            await notifications.run_digest(configured)

        logged = caplog.text
        assert "hooks.example.org" in logged
        assert "abcdef" not in logged

    async def test_a_successful_send_never_logs_the_url(self, configured, lend, caplog):
        """A line logged only on success would carry the URL on every send."""
        lend()
        with caplog.at_level(logging.DEBUG), respx.mock as mock:
            mock.post(HOOK).mock(return_value=httpx.Response(200))
            await notifications.run_digest(configured)

        assert "abcdef" not in caplog.text

    async def test_a_failure_is_recorded_by_its_host_and_never_its_url(self, configured, lend):
        lend()
        with rendered_records() as records, respx.mock as mock:
            mock.post(HOOK).mock(side_effect=httpx.ConnectError("refused"))
            await notifications.run_digest(configured)

        (failed,) = [record for record in records if record["event"] == "reminder.failed"]
        assert (failed["sender"], failed["host"]) == (OverdueSender.WEBHOOK.value, "hooks.example.org")
        assert "abcdef" not in json.dumps(records)


class TestTheReplyIsNeverRead:
    """The digest is a send, and a receiver's answer is not data this app wants.

    Two defects, both on an **hourly ticker with no member action involved**, so
    a hostile or broken receiver gets a scheduled attempt at the pod rather than
    a one-off.
    """

    async def test_the_body_of_the_reply_is_not_buffered(self, configured, lend):
        """`client.post` reads the whole reply; `raise_for_status` needs none of it.

        A reply whose body raises on the second chunk, so reading it is the only
        thing that can fail. `client.post` buffers and the `RuntimeError`
        escapes; streaming and never reading finishes cleanly. Asserting on
        respx's `is_stream_consumed` instead does not work: httpx closes the
        stream on the way out of the context manager either way.
        """
        lend()

        async def explodes():
            yield b"x"
            raise RuntimeError("the reply was read")

        with respx.mock(assert_all_called=False) as mock:
            mock.post(HOOK).mock(return_value=httpx.Response(200, stream=explodes()))
            result = await notifications.run_digest(configured)

        assert result["sent"] is True

    async def test_a_receiver_that_never_answers_does_not_stop_the_ticker(
        self, configured, lend, monkeypatch
    ):
        """httpx's timeout is per operation, so it does not bound this at all.

        Measured on httpx 0.28.1: twenty bytes trickled at 0.9s apiece completed
        in 18.0s under a 1.0s timeout. `post_digest` therefore wraps the whole
        request in `asyncio.timeout`, and `_TRANSPORT` names the `TimeoutError`
        that raises, because a slow receiver is the outage the window waits
        out rather than a defect to report at once.
        """
        monkeypatch.setattr(notifications, "TIMEOUT_SECONDS", 0.05)
        lend()

        async def never() -> None:
            await asyncio.sleep(30)

        with respx.mock(assert_all_called=False) as mock:
            mock.post(HOOK).mock(side_effect=lambda request: never())
            started = time.monotonic()
            result = await notifications.run_digest(configured)
            spent = time.monotonic() - started

        assert result["sent"] is False
        assert result["reason"] is OverdueNotifyReason.UNREACHABLE
        assert spent < 5.0

    async def test_a_redirect_naming_an_unusable_host_is_unreachable(self, configured, lend):
        """Redirects are not followed, and httpx still builds the next request.

        `_build_redirect_request` reads `URL.host`, which calls `idna.decode`,
        so a receiver answering 302 with `location: http://xn--a.gov/x` raises
        `idna.IDNAError` out of `client.stream`. That is a `UnicodeError` and
        not an `httpx.HTTPError`: without `_TRANSPORT` naming it, a receiver
        nobody here controls answering badly would read as a defect here.
        """
        loan = lend()
        with respx.mock(assert_all_called=False) as mock:
            mock.post(HOOK).mock(return_value=httpx.Response(302, headers={"location": "http://xn--a.gov/x"}))
            result = await notifications.run_digest(configured)

        assert result["sent"] is False
        assert result["reason"] is OverdueNotifyReason.UNREACHABLE
        configured.refresh(loan)
        assert loan.notified_at is None

    async def test_the_loans_are_left_to_retry_after_a_timeout(self, configured, lend):
        """A digest that timed out did not arrive, so nothing may be stamped."""
        loan = lend()
        monkey = notifications.TIMEOUT_SECONDS
        try:
            notifications.TIMEOUT_SECONDS = 0.05

            async def never() -> None:
                await asyncio.sleep(30)

            with respx.mock(assert_all_called=False) as mock:
                mock.post(HOOK).mock(side_effect=lambda request: never())
                await notifications.run_digest(configured)
        finally:
            notifications.TIMEOUT_SECONDS = monkey

        configured.refresh(loan)
        assert loan.notified_at is None


class TestReminderDays:
    def test_defaults_to_a_week(self, db):
        assert notifications.reminder_days(db) == 7

    def test_reads_the_setting(self, db):
        settings_store.set_value(db, SettingKey.OVERDUE_REMINDER_DAYS, "3")
        assert notifications.reminder_days(db) == 3

    def test_a_nonsense_value_falls_back_rather_than_raising(self, db):
        settings_store.set_value(db, SettingKey.OVERDUE_REMINDER_DAYS, "soon")
        assert notifications.reminder_days(db) == 7

    def test_zero_is_clamped_off_the_resend_every_tick_case(self, db):
        settings_store.set_value(db, SettingKey.OVERDUE_REMINDER_DAYS, "0")
        assert notifications.reminder_days(db) == 1


async def test_a_failed_tick_is_logged_and_the_next_one_still_runs(monkeypatch, caplog):
    """A raise escaping the loop would end the task for the life of the
    container, and nothing in the app would look wrong. The second tick ends
    the loop here with a cancellation, which is what stopping it looks like."""
    ticks: list[int] = []

    async def run(db):
        ticks.append(len(ticks))
        if len(ticks) == 1:
            raise RuntimeError("the first run broke")
        raise asyncio.CancelledError

    monkeypatch.setattr(notifications, "TICK_SECONDS", 0)
    monkeypatch.setattr(notifications, "run_digest", run)
    with caplog.at_level(logging.ERROR), pytest.raises(asyncio.CancelledError):
        await notifications.ticker()

    assert ticks == [0, 1]
    assert "The overdue ticker failed a run" in caplog.text


async def test_a_failed_tick_on_the_database_logs_no_row(monkeypatch, caplog):
    """The ticker's own log line, the other place a database error lands: the
    type and the constraint, never the driver's message."""
    from tests.test_errors import postgres_shaped_error

    ticks: list[int] = []
    # Built away from the raise: the log carries the frames, and a frame's
    # source line is the test's own text, which must not be the marker.
    failure = postgres_shaped_error("TICKER-DETAIL-MARKER")

    async def run(db):
        ticks.append(len(ticks))
        if len(ticks) == 1:
            raise failure
        raise asyncio.CancelledError

    monkeypatch.setattr(notifications, "TICK_SECONDS", 0)
    monkeypatch.setattr(notifications, "run_digest", run)
    with caplog.at_level(logging.DEBUG), pytest.raises(asyncio.CancelledError):
        await notifications.ticker()

    assert "The overdue ticker failed a run: IntegrityError(IntegrityError) on uq_marker_probe" in caplog.text
    assert "TICKER-DETAIL-MARKER" not in caplog.text


async def _ticks(monkeypatch, *purges, digest_fails: bool = False, passes: int = 1, chores=()) -> None:
    """`passes` whole ticks, ended by the next one's digest cancelling the loop."""
    ticks: list[int] = []

    async def run(db):
        ticks.append(len(ticks))
        if len(ticks) > passes:
            raise asyncio.CancelledError
        if digest_fails:
            raise RuntimeError("the digest broke")

    monkeypatch.setattr(notifications, "TICK_SECONDS", 0)
    monkeypatch.setattr(notifications, "run_digest", run)
    with pytest.raises(asyncio.CancelledError):
        await notifications.ticker(*purges, chores=chores)


async def test_a_tick_beats_for_the_digest_and_the_prune(db, monkeypatch):
    await _ticks(monkeypatch)
    db.expire_all()
    beats = settings_store.heartbeats(db)
    assert (beats[Ticker.OVERDUE].ok, beats[Ticker.PRUNE].ok) == (True, True)


async def test_a_failed_digest_beats_as_failed(db, monkeypatch):
    """A chore failing every hour is a different fault from one that stopped."""
    await _ticks(monkeypatch, digest_fails=True)
    db.expire_all()
    assert settings_store.heartbeats(db)[Ticker.OVERDUE].ok is False


async def test_a_failed_automatic_declare_leaves_the_digest_and_the_prune_running(db, monkeypatch):
    def declare(_db, _now) -> int:
        raise RuntimeError("the declare broke")

    monkeypatch.setattr(circulation, "declare_overdue_lost", declare)
    await _ticks(monkeypatch)
    db.expire_all()
    beats = settings_store.heartbeats(db)
    assert (beats[Ticker.OVERDUE].ok, beats[Ticker.LOST].ok, beats[Ticker.PRUNE].ok) == (True, False, True)


async def test_the_automatic_declare_runs_off_the_event_loop(db, monkeypatch):
    """Up to a batch of declares, each committed, would stall every request on the loop."""
    ran_on: list[int] = []

    def declare(_db, _now) -> int:
        ran_on.append(threading.get_ident())
        return 0

    monkeypatch.setattr(circulation, "declare_overdue_lost", declare)
    await _ticks(monkeypatch)
    db.expire_all()
    (thread,) = ran_on
    assert thread != threading.get_ident()
    assert settings_store.heartbeats(db)[Ticker.LOST].ok is True


async def test_a_purge_beats_under_its_modules_name(db, monkeypatch):
    def purge(_db, _now) -> None:
        raise RuntimeError("the purge broke")

    purge.__module__ = "snapshots"
    await _ticks(monkeypatch, purge)
    db.expire_all()
    assert settings_store.heartbeats(db)[Ticker.SNAPSHOTS].ok is False


async def test_a_purge_runs_off_the_event_loop(db, monkeypatch):
    """A batch of copies moved off a New shelf would stall every request on the loop."""
    ran_on: list[int] = []

    def purge(_db, _now) -> None:
        ran_on.append(threading.get_ident())

    purge.__module__ = "ageing"
    await _ticks(monkeypatch, purge)
    db.expire_all()
    (thread,) = ran_on
    assert thread != threading.get_ident()
    assert settings_store.heartbeats(db)[Ticker.AGEING].ok is True


async def test_a_chore_is_awaited_on_the_tick_and_beats_under_its_modules_name(db, monkeypatch):
    ran: list[str] = []

    async def chore(_db, _now) -> bool:
        await asyncio.sleep(0)
        ran.append("ran")
        return True

    chore.__module__ = "lcp_licences"
    await _ticks(monkeypatch, chores=[chore])
    db.expire_all()
    assert ran == ["ran"]
    assert settings_store.heartbeats(db)[Ticker.LCP_LICENCES].ok is True


async def test_a_failed_chore_beats_as_failed_and_leaves_the_tick_running(db, monkeypatch):
    async def chore(_db, _now) -> None:
        raise RuntimeError("the chore broke")

    chore.__module__ = "lcp_licences"
    await _ticks(monkeypatch, chores=[chore], passes=2)
    db.expire_all()
    beats = settings_store.heartbeats(db)
    assert (beats[Ticker.LCP_LICENCES].ok, beats[Ticker.OVERDUE].ok) == (False, True)


async def test_a_chore_answering_it_failed_beats_as_failed_and_logs_no_traceback(db, monkeypatch, caplog):
    """The chore logged its own failure; a traceback every hour would bury a real one."""

    async def chore(_db, _now) -> bool:
        return False

    chore.__module__ = "lcp_licences"
    with caplog.at_level(logging.DEBUG):
        await _ticks(monkeypatch, chores=[chore])
    db.expire_all()
    assert settings_store.heartbeats(db)[Ticker.LCP_LICENCES].ok is False
    assert [r for r in caplog.records if r.exc_info] == []


async def test_a_failed_tick_is_recorded_under_the_passs_job(db, monkeypatch):
    with rendered_records() as records:
        await _ticks(monkeypatch, digest_fails=True)

    (failed,) = [record for record in records if record["event"] == "overdue_digest.failed"]
    assert failed["job"] == "notice_ticker.pass"
    assert re.fullmatch(r"[0-9a-f]{32}", failed["job_id"])


async def test_each_tick_is_recorded_under_a_job_of_its_own(db, monkeypatch):
    with rendered_records() as records:
        await _ticks(monkeypatch, digest_fails=True, passes=2)

    failed = [record["job_id"] for record in records if record["event"] == "overdue_digest.failed"]
    assert len(failed) == len(set(failed)) == 2


def test_a_beat_under_a_name_no_ticker_has_is_logged_not_raised(caplog):
    with caplog.at_level(logging.ERROR):
        notifications._beat("nowhere", True)
    assert "The heartbeat of nowhere was not recorded" in caplog.text


def test_the_ticker_is_off_under_test():
    """A background task waking on a timer inside a suite that drops every
    table between tests is a source of order-dependent failures."""
    import config

    assert config.overdue_ticker_enabled() is False


def test_a_loan_to_a_member_or_a_typed_name_names_its_borrower(db, lend, admin):
    """`ck_loans_one_borrower` sets one of the two on such a loan, so the
    digest carries it. A patron's loan is the exception, below."""
    lend()
    digest = notifications.build_digest(notifications.due_for_reminder(db, now(), 7), now())
    assert digest["loans"][0]["borrower"]
    assert db.query(User).count() >= 1


#: In every text column of the patron below, so a field the digest picks up
#: from the record, whichever it is, shows as this.
PATRON_MARKER = "Qzpatronmark"


@pytest.fixture
def patron_loan(db, admin):
    """An overdue loan to a patron whose every text column carries the marker."""
    patron = Patron(
        card_number=f"C{PATRON_MARKER}",
        surname=f"Name {PATRON_MARKER}",
        given_names=f"Given {PATRON_MARKER}",
        email=f"{PATRON_MARKER}@example.org",
        phone=f"+43 {PATRON_MARKER}",
        street=f"Street {PATRON_MARKER}",
        house_number=PATRON_MARKER,
        postcode=PATRON_MARKER,
        city=f"City {PATRON_MARKER}",
    )
    book = Book(title="Dune", added_by_user_id=admin["user"]["id"])
    db.add_all([patron, book])
    db.flush()
    loan = Loan(
        book_id=book.id,
        loaned_to_patron_id=patron.id,
        loaned_by_user_id=admin["user"]["id"],
        due_at=now() - timedelta(days=3),
    )
    db.add(loan)
    db.commit()
    return loan


class TestAPatronNeverLeavesForAChannel:
    """A channel is a third party, so a patron's record never reaches one.

    The digest names the borrower from the loan's member or typed name, both
    null on a patron's loan. A fallback to the patron's name would read as a
    helpful fix, and these go red on it.
    """

    def test_the_digest_carries_nothing_of_the_patron(self, db, patron_loan):
        digest = notifications.build_digest(notifications.due_for_reminder(db, now(), 7), now())

        assert digest["count"] == 1
        assert PATRON_MARKER not in json.dumps(digest)

    def test_the_text_says_no_name_was_sent(self, db, patron_loan):
        text = _in_english(notifications.build_digest(notifications.due_for_reminder(db, now(), 7), now()))

        assert PATRON_MARKER not in text
        assert "Dune: no name sent, 3 days overdue" in text

    def test_an_erased_borrower_sends_no_name_either(self, db, patron_loan):
        patrons.erase(db, [patron_loan.loaned_to_patron_id], now())
        db.commit()

        digest = notifications.build_digest(notifications.due_for_reminder(db, now(), 7), now())

        assert digest["loans"][0]["borrower"] is None
        assert "Dune: no name sent" in _in_english(digest)


# ── The two senders added beside the webhook ─────────────────────────────────

#: Shaped like a bot token, because `_TELEGRAM_TOKEN` insists on the shape
#: before the value is put in a URL path, and unmistakably not one.
#:
#: **The bot id is `0`.** A real Telegram bot id is eight to ten digits, so this
#: satisfies `^[0-9]{1,20}:` while no reader and no secret scanner can mistake it
#: for a credential. The previous fixture had a realistic id and a realistic
#: secret half, and GitHub's scanner flagged it on the public mirror: a value
#: that only *looks* like a secret costs exactly as much to triage as one that
#: is, and the mirror is where somebody else has to do that triage.
#:
#: Overridable from the environment for anyone pointing this at a live bot. The
#: default keeps the suite hermetic, which is why nothing in CI sets it.
BOT_TOKEN = os.getenv("TEST_TELEGRAM_BOT_TOKEN", "0:TEST-TOKEN-NOT-A-REAL-CREDENTIAL")
CHAT_ID = "-1001234567890"
TELEGRAM_SEND = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"


@pytest.fixture
def telegram_on(db, encryption_key):
    settings_store.set_value(db, SettingKey.OVERDUE_TELEGRAM_ENABLED, "true")
    settings_store.set_value(db, SettingKey.TELEGRAM_BOT_TOKEN, BOT_TOKEN)
    settings_store.set_value(db, SettingKey.TELEGRAM_CHAT_ID, CHAT_ID)
    return db


@pytest.fixture
def mail_on(db):
    settings_store.set_value(db, SettingKey.OVERDUE_MAIL_ENABLED, "true")
    settings_store.set_value(db, SettingKey.MAIL_SERVER, "smtp.example.org")
    settings_store.set_value(db, SettingKey.MAIL_DEFAULT_SENDER, "library@example.org")
    settings_store.set_value(db, SettingKey.OVERDUE_MAIL_TO, "house@example.org")
    return db


@pytest.fixture
def sent_mail(monkeypatch):
    """`mailer.send` recorded rather than run. `checked_config` still runs."""
    calls: list[tuple] = []

    def record(config, subject, body):
        calls.append((config, subject, body, threading.current_thread().name))

    monkeypatch.setattr(mailer, "send", record)
    return calls


class TestRenderText:
    def test_it_names_every_book_and_borrower(self, db, lend):
        lend(title="Dune", days=4, borrower="Kim")
        text = _in_english(notifications.build_digest(notifications.due_for_reminder(db, now(), 7), now()))
        assert "1 overdue book." in text
        assert "Dune" in text
        assert "Kim" in text
        assert "4 days overdue" in text

    def test_it_pluralises_the_count(self, db, lend):
        lend(title="One")
        lend(title="Two")
        text = _in_english(notifications.build_digest(notifications.due_for_reminder(db, now(), 7), now()))
        assert text.startswith("2 overdue books.")

    def test_a_loan_one_day_overdue_reads_in_the_singular(self, db, lend):
        lend(title="Dune", days=1)
        text = _in_english(notifications.build_digest(notifications.due_for_reminder(db, now(), 7), now()))
        assert "Dune: Kim, 1 day overdue" in text

    @pytest.mark.parametrize(
        ("locale", "line"),
        [
            (Locale.EN, "Dune: Kim, 2 days overdue, Reading room"),
            (Locale.DE, "Dune: Kim, 2 Tage überfällig, Lesesaal"),
        ],
    )
    def test_a_reading_room_loan_reads_marked(self, locale, line):
        entry = {"title": "Dune", "borrower": "Kim", "days_overdue": 2, "in_building": True}
        assert line in notifications.render_text(
            {"count": 1, "loans": [entry]}, voice=mail_text.Voice(locale)
        )

    def test_a_loan_overdue_by_less_than_a_day_reads_in_the_plural(self):
        """Whole days, so a loan overdue by hours is 0 of them, and 0 is plural."""
        digest = {"count": 1, "loans": [{"title": "Dune", "borrower": "Kim", "days_overdue": 0}]}
        assert "Dune: Kim, 0 days overdue" in _in_english(digest)

    def test_a_limit_drops_entries_and_says_how_many(self, db, lend):
        for index in range(20):
            lend(title=f"Book {index}")
        digest = notifications.build_digest(notifications.due_for_reminder(db, now(), 7), now())
        text = _in_english(digest, limit=200)

        assert units(text) <= 200
        assert "more." in text

    def test_the_limit_counts_the_units_telegram_counts(self, db, lend):
        """Telegram's 4096 is **UTF-16 code units**, and a code point outside
        the BMP is two of them, so `len()` under-counts exactly where a title
        carries an emoji: measured, `"\U0001f600" * 2100` is 2100 characters
        and 4200 units. Counting characters accepts a message the API rejects
        with a 400, and member-supplied catalogue content then silently stops
        every household reminder.

        50 titles of 100 emoji each is 5,000 characters and 10,000 units, so a
        renderer counting characters keeps far more of them than fits.
        """
        for _index in range(50):
            lend(title="\U0001f600" * 100)
        digest = notifications.build_digest(notifications.due_for_reminder(db, now(), 7), now())
        text = _in_english(digest, limit=notifications.TELEGRAM_MAX_UNITS)

        assert units(text) <= notifications.TELEGRAM_MAX_UNITS
        # The assertion above is the one that matters; this one says the test
        # would have failed before the fix rather than passing by accident.
        assert len(text) < units(text)

    def test_a_hard_cut_never_splits_a_surrogate_pair(self, db, lend):
        """The cut fires only when the header alone exceeds the limit. Dropping
        a code point at a time cannot land between the halves of a pair, which
        a slice counted in units could."""
        lend(title="\U0001f600" * 40)
        digest = notifications.build_digest(notifications.due_for_reminder(db, now(), 7), now())
        text = _in_english(digest, limit=5)

        assert units(text) <= 5
        # Re-encoding is the check: a lone surrogate cannot round trip.
        assert text.encode("utf-16-le").decode("utf-16-le") == text

    def test_it_leaves_a_short_list_whole(self, db, lend):
        lend(title="Dune")
        digest = notifications.build_digest(notifications.due_for_reminder(db, now(), 7), now())
        assert "more." not in _in_english(digest, limit=4096)

    def test_the_dropped_count_matches_what_was_dropped(self, db, lend):
        for index in range(20):
            lend(title=f"Book {index}")
        digest = notifications.build_digest(notifications.due_for_reminder(db, now(), 7), now())
        text = _in_english(digest, limit=300)

        kept = sum(1 for line in text.splitlines() if "days overdue" in line)
        dropped = int(text.rsplit("and ", 1)[1].split(" ", 1)[0])
        assert kept + dropped == 20

    def test_a_limit_exactly_the_whole_message_keeps_every_entry(self, db, lend):
        """The last entry is measured without a tail, since keeping it drops nothing."""
        for index in range(3):
            lend(title=f"Book {index}")
        digest = notifications.build_digest(notifications.due_for_reminder(db, now(), 7), now())
        whole = _in_english(digest)

        assert _in_english(digest, limit=units(whole)) == whole


class TestTelegram:
    def test_the_host_is_a_constant_no_setting_can_reach(self):
        """Making it configurable would give away the one property this sender
        has that the webhook does not: the app chose the destination."""
        assert notifications.TELEGRAM_API == "https://api.telegram.org"
        assert not [key for key in SettingKey if "telegram_api" in key.value]
        assert notifications.telegram_url(BOT_TOKEN).startswith("https://api.telegram.org/bot")

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "token",
        ["", "nonsense", "../../evil", "123456:short", "123456:AA/../BBbbCCccDDddEEeeFF"],
    )
    async def test_a_token_that_is_not_a_token_is_refused(self, db, token, encryption_key):
        """It becomes a URL **path segment**, so a `/` or a `..` would choose
        the method being called or walk out of `/bot<token>/` entirely."""
        settings_store.set_value(db, SettingKey.TELEGRAM_BOT_TOKEN, token)
        settings_store.set_value(db, SettingKey.TELEGRAM_CHAT_ID, CHAT_ID)
        with pytest.raises(notifications.TelegramRefused):
            await notifications.send_telegram(db, Said("hello"))

    @pytest.mark.asyncio
    @pytest.mark.parametrize("chat", ["", "not a chat", "@a", "12 34"])
    async def test_a_chat_id_that_is_not_one_is_refused(self, db, chat, encryption_key):
        settings_store.set_value(db, SettingKey.TELEGRAM_BOT_TOKEN, BOT_TOKEN)
        settings_store.set_value(db, SettingKey.TELEGRAM_CHAT_ID, chat)
        with pytest.raises(notifications.TelegramRefused):
            await notifications.send_telegram(db, Said("hello"))

    @pytest.mark.asyncio
    async def test_it_sends_plain_text_with_no_parse_mode(self, telegram_on):
        """With a parse mode set, a book called `Kiss & Tell` or `a_b` makes
        Telegram reject the whole send, and the reminder stops for everyone."""
        with respx.mock as mock:
            route = mock.post(TELEGRAM_SEND).mock(return_value=httpx.Response(200))
            await notifications.send_telegram(telegram_on, Said("Kiss & Tell <b> a_b"))

        body = json.loads(route.calls[0].request.content)
        assert "parse_mode" not in body
        assert body["text"] == "Kiss & Tell <b> a_b"
        assert body["chat_id"] == CHAT_ID

    @pytest.mark.asyncio
    async def test_it_disables_the_link_preview(self, telegram_on):
        with respx.mock as mock:
            route = mock.post(TELEGRAM_SEND).mock(return_value=httpx.Response(200))
            await notifications.send_telegram(telegram_on, Said("http://example.org/book"))

        assert json.loads(route.calls[0].request.content)["disable_web_page_preview"]

    @pytest.mark.asyncio
    async def test_a_failure_never_logs_the_token(self, telegram_on, lend, caplog):
        """Telegram takes the token in the URL **path**, so a log line naming
        the request URL is a log line naming the credential.

        Captured at DEBUG, not WARNING, because the line that leaked was the
        HTTP library's own request line at INFO: a capture at WARNING could not
        see it and was green while the token reached the log on every send."""
        lend()
        with caplog.at_level(logging.DEBUG), respx.mock as mock:
            mock.post(TELEGRAM_SEND).mock(return_value=httpx.Response(500))
            await notifications.run_digest(telegram_on)

        assert BOT_TOKEN not in caplog.text
        assert "AAaaBBbb" not in caplog.text
        assert "api.telegram.org" in caplog.text

    @pytest.mark.asyncio
    async def test_a_successful_send_never_logs_the_token(self, telegram_on, lend, caplog):
        """The failure arm above cannot see a line logged only on success, and a
        success happens on every send, so a leak there is a leak every hour."""
        lend()
        with caplog.at_level(logging.DEBUG), respx.mock as mock:
            mock.post(TELEGRAM_SEND).mock(return_value=httpx.Response(200, json={"ok": True}))
            await notifications.run_digest(telegram_on)

        assert BOT_TOKEN not in caplog.text
        assert "AAaaBBbb" not in caplog.text

    @pytest.mark.asyncio
    async def test_a_refusal_never_names_the_token(self, db, lend, encryption_key):
        lend()
        settings_store.set_value(db, SettingKey.OVERDUE_TELEGRAM_ENABLED, "true")
        settings_store.set_value(db, SettingKey.TELEGRAM_BOT_TOKEN, "sekrit-not-a-token")
        result = await notifications.run_digest(db)

        assert result["reason"] is OverdueNotifyReason.MISCONFIGURED
        assert "sekrit" not in result["detail"]

    @pytest.mark.asyncio
    async def test_a_private_book_never_reaches_the_chat(self, telegram_on, lend):
        lend(title="Public")
        lend(title="Secret", private=True)
        with respx.mock as mock:
            route = mock.post(TELEGRAM_SEND).mock(return_value=httpx.Response(200))
            result = await notifications.run_digest(telegram_on)

        assert "Secret" not in route.calls[0].request.content.decode()
        assert result["senders"][0]["skipped_private"] == 1

    @pytest.mark.asyncio
    async def test_a_long_digest_is_one_message_telegram_will_accept(self, telegram_on, lend):
        """One message rather than several: two sends is a run that can half
        succeed, and `run_digest` would then have to decide what that means."""
        for index in range(400):
            lend(title=f"A rather long book title number {index}")
        with respx.mock as mock:
            route = mock.post(TELEGRAM_SEND).mock(return_value=httpx.Response(200))
            await notifications.run_digest(telegram_on)

        assert len(route.calls) == 1
        text = json.loads(route.calls[0].request.content)["text"]
        assert units(text) <= notifications.TELEGRAM_MAX_UNITS


class TestMailSender:
    @pytest.mark.asyncio
    async def test_it_runs_off_the_event_loop(self, mail_on, lend, sent_mail):
        """`smtplib` is blocking and every handler that reaches here is
        `async def`, so calling it inline would stop the event loop for the
        length of an SMTP conversation."""
        lend()
        await notifications.run_digest(mail_on)

        assert sent_mail[0][3] != threading.main_thread().name

    @pytest.mark.asyncio
    async def test_the_body_is_the_same_digest(self, mail_on, lend, sent_mail):
        lend(title="Dune", borrower="Kim", days=4)
        await notifications.run_digest(mail_on)

        _, subject, body, _ = sent_mail[0]
        assert subject == "1 overdue book"
        assert "Dune" in body
        assert "Kim" in body

    @pytest.mark.asyncio
    async def test_attachments_reach_the_transport_beside_the_text(self, mail_on, monkeypatch):
        handed: list[tuple] = []
        monkeypatch.setattr(mailer, "send", lambda *args: handed.append(args[3:]))
        attached = (mailer.Attachment("report.csv", b"a,b\r\n"),)

        await notifications.send_mail(mail_on, Said("s"), Said("t"), to="a@example.org", attachments=attached)

        assert handed == [(attached,)]

    @pytest.mark.asyncio
    async def test_a_private_book_never_reaches_the_mailbox(self, mail_on, lend, sent_mail):
        lend(title="Public")
        lend(title="Secret", private=True)
        result = await notifications.run_digest(mail_on)

        assert "Secret" not in sent_mail[0][2]
        assert result["senders"][0]["skipped_private"] == 1

    @pytest.mark.asyncio
    async def test_a_refused_configuration_is_recorded_not_silently_accepted(self, db, lend):
        settings_store.set_value(db, SettingKey.OVERDUE_MAIL_ENABLED, "true")
        lend()
        result = await notifications.run_digest(db)

        assert result["sent"] is False
        assert result["reason"] is OverdueNotifyReason.MISCONFIGURED
        assert result["senders"][0]["sender"] is OverdueSender.EMAIL

    @pytest.mark.asyncio
    async def test_a_refused_send_leaves_the_loan_to_retry(self, mail_on, lend, monkeypatch):
        loan = lend()

        def refuse(config, subject, body):
            raise smtplib.SMTPRecipientsRefused({"a@example.org": (550, b"no")})

        monkeypatch.setattr(mailer, "send", refuse)
        result = await notifications.run_digest(mail_on)

        mail_on.refresh(loan)
        assert result["reason"] is OverdueNotifyReason.UNREACHABLE
        assert loan.notified_at is None

    @pytest.mark.asyncio
    async def test_a_mail_server_that_stops_answering_does_not_hold_the_ticker(
        self, mail_on, lend, monkeypatch
    ):
        """`asyncio.to_thread` cannot be cancelled, so the deadline bounds this
        coroutine and not the thread. That is the property that matters: the
        hourly run is never held by a server that went quiet."""
        lend()
        monkeypatch.setattr(notifications, "MAIL_DEADLINE_SECONDS", 0.05)
        # Held rather than slept, and read rather than timed: a run that waited for the
        # thread returns only after the send finished. A bound on the run's wall time
        # also timed the digest's own queries, which a loaded node slows.
        let_it_send = threading.Event()
        finished = threading.Event()

        def quiet(*_: object) -> None:
            let_it_send.wait(5.0)
            finished.set()

        monkeypatch.setattr(mailer, "send", quiet)
        try:
            result = await notifications.run_digest(mail_on)
            assert not finished.is_set(), "the run waited for the mail thread"
        finally:
            let_it_send.set()

        assert result["reason"] is OverdueNotifyReason.UNREACHABLE


class TestThreeSendersOneDigest:
    @pytest.mark.asyncio
    async def test_every_sender_is_handed_the_same_books(
        self, configured, telegram_on, mail_on, in_app_on, lend, sent_mail
    ):
        """`build_digest` is the single source of what a reminder says. Three
        formats that decided for themselves is how the channels drift into
        describing different libraries."""
        lend(title="Dune", borrower="Kim")
        with respx.mock as mock:
            hook = mock.post(HOOK).mock(return_value=httpx.Response(200))
            chat = mock.post(TELEGRAM_SEND).mock(return_value=httpx.Response(200))
            result = await notifications.run_digest(configured)

        webhook_body = json.loads(hook.calls[0].request.content)
        chat_text = json.loads(chat.calls[0].request.content)["text"]

        assert [entry["title"] for entry in webhook_body["loans"]] == ["Dune"]
        assert "Dune" in chat_text
        assert "Dune" in sent_mail[0][2]
        # The four on, in app included: it reports what it is showing rather
        # than receiving the digest, and a report missing a switched-on channel
        # is what #82 exists to stop. The patron notices are off here, and
        # never a channel of the digest.
        assert {entry["sender"] for entry in result["senders"]} == set(OverdueSender) - {
            OverdueSender.PATRON_MAIL,
            *notifications._NOTICES,
        }

    @pytest.mark.asyncio
    async def test_the_withheld_count_is_reported_per_sender(
        self, configured, telegram_on, mail_on, lend, sent_mail
    ):
        """Every entry's number is what that sender actually withheld. They
        agree today because all three go to a channel; a single figure at the
        top would be a lie the moment one audience differs."""
        lend(title="Public")
        lend(title="Secret", private=True)
        with respx.mock as mock:
            mock.post(HOOK).mock(return_value=httpx.Response(200))
            mock.post(TELEGRAM_SEND).mock(return_value=httpx.Response(200))
            result = await notifications.run_digest(configured)

        assert [entry["skipped_private"] for entry in result["senders"]] == [1, 1, 1]

    @pytest.mark.asyncio
    async def test_one_broken_sender_does_not_stop_the_others(
        self, configured, telegram_on, mail_on, lend, sent_mail
    ):
        lend()
        with respx.mock as mock:
            mock.post(HOOK).mock(side_effect=httpx.ConnectError("refused"))
            chat = mock.post(TELEGRAM_SEND).mock(return_value=httpx.Response(200))
            result = await notifications.run_digest(configured)

        assert chat.call_count == 1
        assert len(sent_mail) == 1
        assert result["sent"] is True
        failed = [entry for entry in result["senders"] if not entry["sent"]]
        assert [entry["sender"] for entry in failed] == [OverdueSender.WEBHOOK]

    @pytest.mark.asyncio
    async def test_one_delivery_is_enough_to_stamp_the_loan(self, configured, telegram_on, lend):
        """The column records that the loan was chased, and it was. Stamping
        only on a clean sweep would make one broken receiver repeat the same
        list hourly on the channels that work."""
        loan = lend()
        with respx.mock as mock:
            mock.post(HOOK).mock(side_effect=httpx.ConnectError("refused"))
            mock.post(TELEGRAM_SEND).mock(return_value=httpx.Response(200))
            await notifications.run_digest(configured)

        configured.refresh(loan)
        assert loan.notified_at is not None

    @pytest.mark.asyncio
    async def test_nothing_delivered_leaves_every_loan_to_retry(self, configured, telegram_on, lend):
        loan = lend()
        with respx.mock as mock:
            mock.post(HOOK).mock(side_effect=httpx.ConnectError("refused"))
            mock.post(TELEGRAM_SEND).mock(return_value=httpx.Response(500))
            result = await notifications.run_digest(configured)

        configured.refresh(loan)
        assert result["sent"] is False
        assert loan.notified_at is None
        assert all(not entry["sent"] for entry in result["senders"])

    @pytest.mark.asyncio
    async def test_only_the_senders_that_are_on_are_reported(self, configured, lend):
        lend()
        with respx.mock as mock:
            mock.post(HOOK).mock(return_value=httpx.Response(200))
            result = await notifications.run_digest(configured)

        assert [entry["sender"] for entry in result["senders"]] == [OverdueSender.WEBHOOK]

    @pytest.mark.asyncio
    async def test_no_sender_at_all_is_still_a_single_disabled_answer(self, db, lend):
        lend()
        result = await notifications.run_digest(db)

        assert result["reason"] is OverdueNotifyReason.DISABLED
        assert result["senders"] == []

    @pytest.mark.asyncio
    async def test_nothing_overdue_attempts_no_sender(self, configured, telegram_on):
        result = await notifications.run_digest(configured)

        assert result["reason"] is OverdueNotifyReason.NOTHING_DUE
        assert result["senders"] == []


#: A webhook carrying a credential in each place an integration puts one: the
#: userinfo, the path and the query. Each marker is a word no other line in a
#: run carries, so finding one in a log is finding the URL.
SECRET_HOOK = "https://hook-user:PASSMARKER@hooks.example.org/t/PATHMARKER?token=QUERYMARKER"
SECRET_MARKERS = ("PASSMARKER", "PATHMARKER", "QUERYMARKER", BOT_TOKEN)


def carries_no_secret(text: str) -> bool:
    return not any(marker in text for marker in SECRET_MARKERS)


class TestASenderFailingUnexpectedly:
    """A sender raising neither a refusal nor a transport failure.

    It escaped `_run_sender` until the third arm, and on the hourly ticker that
    meant the senders after it never ran, the stamp was skipped for the ones
    before it, and no record or banner appeared. Two causes were fixed one at a
    time; this is the class.

    **Every plant carries the secrets in its message.** A plant raising a word
    with nothing in it passes under `logger.exception` and proves nothing about
    the log, which is the half of this a reader cannot see.
    """

    @pytest.fixture
    def secret_hook(self, configured):
        settings_store.set_value(configured, SettingKey.OVERDUE_WEBHOOK_URL, SECRET_HOOK)
        return configured

    @staticmethod
    def raising(error: BaseException):
        async def refuse_unexpectedly(*args, **kwargs):
            raise error

        return refuse_unexpectedly

    async def test_the_others_still_deliver_and_the_failure_is_recorded(
        self, secret_hook, telegram_on, mail_on, lend, sent_mail, monkeypatch
    ):
        lend()
        monkeypatch.setattr(
            notifications,
            "post_digest",
            self.raising(RuntimeError(f"no route to {SECRET_HOOK} or {TELEGRAM_SEND}")),
        )
        with respx.mock as mock:
            chat = mock.post(TELEGRAM_SEND).mock(return_value=httpx.Response(200))
            result = await notifications.run_digest(secret_hook)

        assert chat.call_count == 1
        assert len(sent_mail) == 1
        assert result["sent"] is True
        [webhook] = [entry for entry in result["senders"] if not entry["sent"]]
        assert webhook["sender"] is OverdueSender.WEBHOOK
        assert webhook["reason"] is OverdueNotifyReason.UNEXPECTED

    async def test_it_is_broken_on_the_first_failure(
        self, secret_hook, mail_on, lend, sent_mail, monkeypatch
    ):
        """Not after the window: beside a channel that works it would wait a
        reminder interval for its second failure, and nothing says it is a
        network that will come back."""
        lend()
        monkeypatch.setattr(notifications, "post_digest", self.raising(RuntimeError(SECRET_HOOK)))

        await notifications.run_digest(secret_hook)

        [webhook] = [
            entry
            for entry in notifications.health(secret_hook, now())
            if entry["sender"] is OverdueSender.WEBHOOK
        ]
        assert webhook["reason"] is OverdueNotifyReason.UNEXPECTED
        assert webhook["broken"] is True

    @pytest.mark.parametrize(
        ("error", "shape"),
        [
            (RuntimeError(f"no route to {SECRET_HOOK} or {TELEGRAM_SEND}"), "RuntimeError"),
            (
                ExceptionGroup("send", [ValueError(f"{SECRET_HOOK} {TELEGRAM_SEND}")]),
                "ExceptionGroup(ValueError)",
            ),
        ],
    )
    async def test_the_log_names_the_type_and_the_frames_and_never_the_message(
        self, secret_hook, mail_on, lend, sent_mail, monkeypatch, caplog, error, shape
    ):
        """Loud, at error, with the type, a group's member types and where it
        was raised. The message is the one thing it may not carry:
        `HTTPStatusError`'s renders the URL with its password and the token."""
        lend()
        monkeypatch.setattr(notifications, "post_digest", self.raising(error))
        with caplog.at_level(logging.DEBUG):
            result = await notifications.run_digest(secret_hook)

        [line] = [
            record
            for record in caplog.records
            if record.name == "endpaper.notifications" and record.levelno == logging.ERROR
        ]
        assert shape in line.getMessage()
        assert "refuse_unexpectedly" in line.getMessage()
        assert carries_no_secret(caplog.text)
        assert carries_no_secret(json.dumps(result, default=str))
        assert carries_no_secret(json.dumps(stored_health(secret_hook)))

    async def test_a_later_sender_raising_still_stamps_what_an_earlier_one_delivered(
        self, mail_on, telegram_on, lend, sent_mail, monkeypatch
    ):
        """Mail goes before Telegram. With the raise escaping, the stamp loop
        was skipped and the mail that did go out went out again every hour."""
        loan = lend()
        monkeypatch.setattr(notifications, "send_telegram", self.raising(RuntimeError(TELEGRAM_SEND)))

        result = await notifications.run_digest(mail_on)

        mail_on.refresh(loan)
        assert len(sent_mail) == 1
        assert result["sent"] is True
        assert loan.notified_at is not None

    @pytest.mark.parametrize(
        "error",
        [
            asyncio.CancelledError(),
            BaseExceptionGroup("send", [asyncio.CancelledError()]),
        ],
    )
    async def test_a_cancellation_still_stops_the_run(self, secret_hook, lend, monkeypatch, error):
        """Stopping the ticker has to stop it mid send, and a group holding the
        cancellation is not an `Exception` either."""
        lend()
        monkeypatch.setattr(notifications, "post_digest", self.raising(error))

        with pytest.raises(type(error)):
            await notifications.run_digest(secret_hook)

    async def test_a_failed_settings_read_does_not_carry_the_send_with_it(
        self, secret_hook, lend, monkeypatch
    ):
        """The destination is read before the send. Read inside a handler, a
        failure there chains the send's exception as `__context__`, and the
        ticker's `logger.exception` renders the chain."""
        lend()

        async def status_error(*args, **kwargs):
            request = httpx.Request("POST", SECRET_HOOK)
            httpx.Response(500, request=request).raise_for_status()

        def unreadable(sender, db):
            raise RuntimeError("the settings row could not be read")

        monkeypatch.setattr(notifications, "post_digest", status_error)
        monkeypatch.setattr(notifications, "_destination", unreadable)

        with pytest.raises(RuntimeError, match="the settings row could not be read") as caught:
            await notifications.run_digest(secret_hook)

        assert carries_no_secret("".join(traceback.format_exception(caught.value)))


class TestARefusedWebhookDoesNotStopTheOthers:
    """The confirmation's gap: each refusal was pinned alone, never beside a
    sender that delivers. The isolation now holds for any exception, so the
    `no_url` is what still tells the refusal from the third arm."""

    @pytest.mark.parametrize(
        "url",
        [
            "https://[hooks/t/PATHMARKER",
            "https://127.0.0.1:99999/hooks/t/PATHMARKER",
        ],
    )
    async def test_mail_still_delivers(self, db, mail_on, lend, sent_mail, caplog, url):
        """The loopback host is passed through for the reason
        `test_a_port_out_of_range_is_refused_before_any_connect` gives."""
        settings_store.set_value(db, SettingKey.OVERDUE_WEBHOOK_ENABLED, "true")
        settings_store.set_value(db, SettingKey.OVERDUE_WEBHOOK_URL, url)
        lend()

        with caplog.at_level(logging.DEBUG), respx.mock(assert_all_called=False) as mock:
            mock.route(host="127.0.0.1").pass_through()
            result = await notifications.run_digest(db)

        assert result["sent"] is True
        assert len(sent_mail) == 1
        [webhook] = [entry for entry in result["senders"] if not entry["sent"]]
        assert webhook["reason"] is OverdueNotifyReason.NO_URL
        assert carries_no_secret(caplog.text)


# ── #86, the in app channel ───────────────────────────────────────────────────


@pytest.fixture
def lend_to(db, admin):
    """Put a book out to a member, overdue, and return the loan.

    `lend` above lends to a free-text name, which is the household case. This
    one names a borrower with an account, which is what the in app channel's
    per member arm is about: a loan concerns the member who borrowed it and the
    member who lent it, and neither of those is a string.
    """

    def _lend_to(*, title="Dune", days=3, owner=None, borrower=None, lender=None, private=False):
        owner_id = owner if owner is not None else admin["user"]["id"]
        book = Book(title=title, is_private=private, added_by_user_id=owner_id)
        db.add(book)
        db.flush()
        loan = Loan(
            book_id=book.id,
            loaned_to_user_id=borrower,
            loaned_to_name=None if borrower else "Kim",
            loaned_by_user_id=lender if lender is not None else admin["user"]["id"],
            due_at=now() - timedelta(days=days),
        )
        db.add(loan)
        db.commit()
        db.refresh(loan)
        return loan

    return _lend_to


class TestTheInAppChannel:
    """#86. The one reminder channel that needs nothing from the household."""

    def test_it_is_the_only_sender_that_ships_switched_on(self):
        """The asymmetry is the feature, so it is asserted rather than assumed.

        The other three send catalogue content somewhere outside this app, so
        they start silent and somebody chooses. This one sends nothing
        anywhere, and a household that configured nothing being told nothing is
        the complaint the channel exists to answer.
        """
        on = {
            sender
            # The automatic renewal digest has no switch: its terms are (ticket 854).
            for sender in notifications._ENABLED_KEY
            if settings_store.DEFAULTS[notifications._ENABLED_KEY[sender]] == "true"
        }
        assert on == {OverdueSender.IN_APP}

    def test_exactly_one_sender_does_not_push_and_it_is_the_in_app_one(self):
        """Counted rather than stated. `pushes_outward` decides both which
        senders `run_digest` attempts and which may stamp `notified_at`, so a
        second non-pushing sender arriving unnoticed would silently stop
        stamping for a channel that does deliver."""
        assert [sender for sender in OverdueSender if not notifications.pushes_outward(sender)] == [
            OverdueSender.IN_APP
        ]

    @pytest.mark.asyncio
    async def test_the_in_app_channel_is_never_handed_to_a_sender(self, db):
        """`_deliver` has an arm for it and that arm must stay unreachable.

        Reaching it would mean `run_digest` had started treating a pull channel
        as a delivery, which stamps `notified_at` on loans nothing chased.
        """
        with pytest.raises(AssertionError, match="does not push"):
            await notifications._deliver(OverdueSender.IN_APP, db, {}, None, voice=mail_text.voice(db))

    def test_a_log_line_about_it_names_the_app_rather_than_raising(self, db):
        """`_destination` runs on the failure path, before a send. A raise there
        would be a second failure carrying the first, so the arm answers."""
        assert notifications._destination(OverdueSender.IN_APP, db) == "the app"

    @pytest.mark.asyncio
    async def test_it_alone_sends_nothing_and_says_so(self, in_app_on, lend):
        """Not `DISABLED`: reminders are on, and every member reads them in the
        app. The two answers read differently on the screen."""
        loan = lend()
        result = await notifications.run_digest(in_app_on)

        assert result["sent"] is False
        assert result["reason"] is OverdueNotifyReason.IN_APP_ONLY
        assert [entry["sender"] for entry in result["senders"]] == [OverdueSender.IN_APP]
        in_app_on.refresh(loan)
        assert loan.notified_at is None

    @pytest.mark.asyncio
    async def test_it_does_not_stamp_a_loan_a_broken_channel_failed_to_send(
        self, configured, in_app_on, lend
    ):
        """The measurement `pushes_outward` exists for.

        With the in app entry counted as a delivery, every run would stamp,
        `due_for_reminder` would then select nothing until the interval expired,
        and a broken webhook would be attempted once a week instead of once an
        hour at the shipped default of seven days.
        """
        loan = lend()
        with respx.mock as mock:
            mock.post(HOOK).mock(side_effect=httpx.ConnectError("refused"))
            result = await notifications.run_digest(configured)

        configured.refresh(loan)
        assert loan.notified_at is None
        assert result["sent"] is False
        assert result["reason"] is OverdueNotifyReason.UNREACHABLE
        # Reported all the same: the member is being told even though the
        # webhook is not.
        assert any(entry["sender"] is OverdueSender.IN_APP for entry in result["senders"])

    @pytest.mark.asyncio
    async def test_a_pushing_sender_still_stamps_beside_it(self, configured, in_app_on, lend):
        loan = lend()
        with respx.mock as mock:
            mock.post(HOOK).mock(return_value=httpx.Response(200))
            await notifications.run_digest(configured)

        configured.refresh(loan)
        assert loan.notified_at is not None

    @pytest.mark.asyncio
    async def test_it_is_reported_on_a_run_with_nothing_overdue(self, in_app_on, configured):
        """ "Is this on" is what a household with no receiver is asking, and a
        quiet week used to answer with an empty list."""
        result = await notifications.run_digest(configured)

        assert result["reason"] is OverdueNotifyReason.NOTHING_DUE
        assert [entry["sender"] for entry in result["senders"]] == [OverdueSender.IN_APP]

    @pytest.mark.asyncio
    async def test_it_withholds_nothing_from_its_audience(self, in_app_on, configured, lend):
        """Zero, not the count the other three report. Its audience is a
        member, and a private book is shown to the member who added it."""
        lend(title="Public")
        lend(title="Secret", private=True)
        with respx.mock as mock:
            mock.post(HOOK).mock(return_value=httpx.Response(200))
            result = await notifications.run_digest(configured)

        by_sender = {entry["sender"]: entry for entry in result["senders"]}
        assert by_sender[OverdueSender.IN_APP]["skipped_private"] == 0
        assert by_sender[OverdueSender.WEBHOOK]["skipped_private"] == 1

    def test_the_household_count_includes_private_books(self, db, lend):
        """What the app is showing, across every member. The digest's own count
        excludes them by construction, so this is a different number."""
        lend(title="Public")
        lend(title="Secret", private=True)
        assert notifications.count_overdue(db, now()) == 2


class TestWhoTheInAppNoticeIsFor:
    """The audience the owner settled: per member, except for staff."""

    def test_a_member_is_told_about_a_loan_they_borrowed(self, db, member, lend_to):
        loan = lend_to(borrower=member["user"]["id"])
        viewer = db.get(User, member["user"]["id"])
        # The row, not the count: a count of one cannot say it is the right one.
        assert [row.id for row in notifications.overdue_for_viewer(db, viewer, now())] == [loan.id]

    def test_a_member_is_told_about_a_loan_they_made(self, db, member, lend_to):
        """They lent it out, so chasing it is theirs to do."""
        loan = lend_to(owner=member["user"]["id"], lender=member["user"]["id"])
        viewer = db.get(User, member["user"]["id"])
        assert [row.id for row in notifications.overdue_for_viewer(db, viewer, now())] == [loan.id]

    def test_a_member_is_not_told_about_somebody_elses_loan(self, db, member, other_user, lend_to):
        """The loans page is the household's ledger and shows every loan the
        viewer may see. This is a nudge, and a nudge about a book you neither
        lent nor borrowed is noise."""
        lend_to(owner=other_user["user"]["id"], lender=other_user["user"]["id"])
        viewer = db.get(User, member["user"]["id"])
        assert notifications.overdue_for_viewer(db, viewer, now()).all() == []

    def test_an_admin_is_told_about_every_loan_on_their_shelf(self, db, admin, other_user, lend_to):
        """Staff read open reminders and outstanding books. `sees_every_loan`
        is the seam library mode widens."""
        loan = lend_to(owner=other_user["user"]["id"], lender=other_user["user"]["id"])
        viewer = db.get(User, admin["user"]["id"])
        assert [row.id for row in notifications.overdue_for_viewer(db, viewer, now())] == [loan.id]

    def test_a_member_is_told_about_their_own_private_book(self, db, member, lend_to):
        """The capability no outward channel can have. `visible_to()` has always
        said a private book is visible to the member who added it, and being
        told about your own book is not a disclosure."""
        loan = lend_to(owner=member["user"]["id"], lender=member["user"]["id"], private=True)
        viewer = db.get(User, member["user"]["id"])
        assert [row.id for row in notifications.overdue_for_viewer(db, viewer, now())] == [loan.id]

    def test_an_admin_is_not_told_about_somebody_elses_private_book(self, db, admin, other_user, lend_to):
        """ "Staff see everything" must not become "an admin is a superuser over
        private books". The Shelf is applied first, on both arms."""
        lend_to(
            owner=other_user["user"]["id"],
            lender=other_user["user"]["id"],
            private=True,
        )
        viewer = db.get(User, admin["user"]["id"])
        assert notifications.overdue_for_viewer(db, viewer, now()).all() == []

    def test_library_mode_lets_a_member_read_a_loan_they_are_not_party_to(
        self, db, member, other_user, lend_to
    ):
        """The refusal the mode lifts, and the reason the item exists.

        A volunteer at an archive is not an admin and still has to chase a book
        somebody else lent out. With the mode off this is the assertion two
        tests above, which answers with nothing.
        """
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        loan = lend_to(owner=other_user["user"]["id"], lender=other_user["user"]["id"])
        viewer = db.get(User, member["user"]["id"])
        assert [row.id for row in notifications.overdue_for_viewer(db, viewer, now())] == [loan.id]

    def test_library_mode_does_not_reach_somebody_elses_private_book(self, db, member, other_user, lend_to):
        """The test the relaxation exists to pass.

        The mode widens the arm about the loan's **parties**. The Shelf is
        applied before it and is untouched, so a private book somebody else
        added is as far out of reach with the mode on as it is with it off,
        exactly as it is for an admin.
        """
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        lend_to(
            owner=other_user["user"]["id"],
            lender=other_user["user"]["id"],
            private=True,
        )
        viewer = db.get(User, member["user"]["id"])
        assert notifications.overdue_for_viewer(db, viewer, now()).all() == []

    def test_a_returned_loan_is_not_chased(self, db, member, lend_to):
        loan = lend_to(borrower=member["user"]["id"])
        loan.returned_at = now()
        db.commit()
        viewer = db.get(User, member["user"]["id"])
        assert notifications.overdue_for_viewer(db, viewer, now()).all() == []

    def test_a_recently_chased_loan_is_still_shown(self, db, member, lend_to):
        """No `notified_at` clause, deliberately: the notice is read rather than
        sent, so quieting it for a week would be the app hiding something it is
        still looking at."""
        loan = lend_to(borrower=member["user"]["id"])
        loan.notified_at = now()
        db.commit()
        viewer = db.get(User, member["user"]["id"])
        assert notifications.overdue_for_viewer(db, viewer, now()).count() == 1

    def test_the_staff_arm_is_decided_in_exactly_one_place(self):
        """A rule with two homes is a rule that drifts, and this one decides
        who reads another member's loans.

        Read with `ast` rather than counted as text, for the reason
        `test_shelf.py` gives: a docstring naming the attribute, or a comment
        arguing about it, would make a text count answer a different question
        every time somebody edits a paragraph.
        """
        tree = ast.parse((BACKEND / "notifications.py").read_text())
        reads = [
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute) and node.attr == "is_admin"
        ]
        assert len(reads) == 1, (
            "`sees_every_loan` is the only place this question is asked. A "
            f"second reader is a second rule: lines {reads}"
        )

    def test_the_mode_arm_is_decided_in_exactly_one_place(self):
        """A guard for the clause library mode added, for the reason its
        sibling exists: two readers of the mode in this module are two rules
        about who may read another member's loans.

        **Not the same guard as `is_admin`'s, and billing it as one is what
        made the first version wrong.** That subject has exactly one door,
        attribute access on a `User`, so matching an attribute matches
        everything. This subject has three, because the mode is a *setting*: it
        is reachable as `settings_store.library_mode(db)`, as
        `settings_store.get_bool(db, SettingKey.LIBRARY_MODE)`, which is what
        `routers/settings.py` and every helper in these tests actually write,
        and as either of those imported to a bare name. The first version
        required an `ast.Call` on an `ast.Attribute` named `library_mode` and
        so was walked past by two of the three, the dominant idiom included.

        So it counts the **subject** rather than one syntax for reaching it:
        every mention of either name, as an attribute or as a bare name,
        wherever it appears. That is structural rather than an arm per
        spelling, which is the shape this repository keeps having to rewrite.
        The baseline is 1 and not 2 because `LIBRARY_MODE` does not appear in
        this module at all: `library_mode()` is the function that names it.

        **An import alias is the subject under another name**, so the local
        names are resolved first, the way `test_shelf.py::_entity_aliases`
        resolves its own. Without that,
        `from settings_store import library_mode as _lm` followed by `_lm(db)`
        read the mode and passed, which is a docstring claiming the subject
        while the code counts two spellings of it: the same defect this guard
        was rewritten to fix, one round later. This repository has been walked
        past by an aliased import before.

        `import settings_store as ss` needs nothing extra: `ss.library_mode`
        is still an attribute named `library_mode`, and the attribute arm
        already sees it.

        `ast` rather than text, so the paragraphs in `sees_every_loan` that
        argue about the mode cannot move the count.
        """
        tree = ast.parse((BACKEND / "notifications.py").read_text())
        subject = {"library_mode", "LIBRARY_MODE"}
        # Local names bound to the subject by an aliased import. The `import
        # x as y` form needs no entry: it renames the module, not the subject,
        # and the attribute keeps its own name.
        subject |= {
            alias.asname
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
            for alias in node.names
            if alias.name in subject and alias.asname
        }
        reads = [
            node.lineno
            for node in ast.walk(tree)
            if (isinstance(node, ast.Attribute) and node.attr in subject)
            or (isinstance(node, ast.Name) and node.id in subject)
        ]
        assert len(reads) == 1, (
            "`sees_every_loan` is the only place this module asks whether the "
            f"library is in library mode: lines {reads}"
        )


# ── #82, a broken channel is visible ──────────────────────────────────────────


def stored_health(db):
    return settings_store.get_json(db, SettingKey.SENDER_HEALTH)


def failure(reason=OverdueNotifyReason.UNREACHABLE, detail="nope"):
    return {"sender": OverdueSender.EMAIL, "sent": False, "reason": reason, "detail": detail}


class TestTheStandingRecord:
    """The ticker used to throw `run_digest`'s result away, so the only record
    of a channel failing hourly was a warning in the container log."""

    def test_a_failure_starts_a_run_of_them(self, db):
        moment = now()
        notifications.record_run(db, {"senders": [failure()]}, moment)

        entry = stored_health(db)["email"]
        assert entry["sent"] is False
        assert entry["failures"] == 1
        assert entry["failing_since"] == moment.isoformat()

    def test_a_second_failure_counts_up_and_keeps_the_start(self, db):
        first = now() - timedelta(hours=5)
        notifications.record_run(db, {"senders": [failure()]}, first)
        notifications.record_run(db, {"senders": [failure()]}, now())

        entry = stored_health(db)["email"]
        assert entry["failures"] == 2
        assert entry["failing_since"] == first.isoformat()

    def test_a_success_clears_the_run(self, db):
        notifications.record_run(db, {"senders": [failure()]}, now())
        notifications.record_run(
            db,
            {"senders": [{"sender": OverdueSender.EMAIL, "sent": True, "reason": None, "detail": None}]},
            now(),
        )

        entry = stored_health(db)["email"]
        assert entry["sent"] is True
        assert entry["failures"] == 0
        assert entry["failing_since"] is None

    def test_a_sender_this_run_did_not_attempt_is_left_alone(self, db):
        """A run with nothing overdue attempts nothing, and overwriting a
        standing failure with silence is how the record comes to say a broken
        channel is fine."""
        notifications.record_run(db, {"senders": [failure()]}, now())
        notifications.record_run(db, {"senders": []}, now())

        assert stored_health(db)["email"]["failures"] == 1

    @pytest.mark.asyncio
    async def test_a_run_records_itself_without_anybody_reading_the_result(self, configured, lend):
        """The whole of #82: `ticker()` discards what `run_digest` returns, and
        the fix is that the run keeps its own record. Nothing here reads the
        return value, exactly as the ticker does not."""
        lend()
        with respx.mock as mock:
            mock.post(HOOK).mock(side_effect=httpx.ConnectError("refused"))
            await notifications.run_digest(configured)

        assert stored_health(configured)["webhook"]["sent"] is False

    @pytest.mark.asyncio
    async def test_a_manual_run_records_it_too(self, configured, lend):
        """The endpoint an admin presses runs the same pass, and if only the
        ticker recorded, "Send now" would leave the panel describing an older
        run. That race is the one the ticket describes."""
        lend()
        with respx.mock as mock:
            mock.post(HOOK).mock(return_value=httpx.Response(200))
            await notifications.run_digest(configured)

        assert stored_health(configured)["webhook"]["sent"] is True


class TestWhenAChannelCountsAsBroken:
    """One failed send is a network. Every send failing for a day is a
    configuration. A design that cannot tell them apart gets switched off."""

    def test_a_refusal_is_broken_at_once(self):
        """Nothing was dialled: `checked_url`, both Telegram regexes and
        `mailer.checked_config` all raise before a socket is opened, so there is
        no outage to wait out and nothing will succeed until a setting changes.
        """
        entry = {
            "sent": False,
            "reason": OverdueNotifyReason.MISCONFIGURED.value,
            "failing_since": now().isoformat(),
            "failures": 1,
        }
        assert notifications._is_broken(entry, now()) is True

    def test_an_unexpected_failure_is_broken_at_once(self):
        """A case the code does not anticipate is not a network to wait out,
        and it is not a refusal either, so it is its own line."""
        entry = {
            "sent": False,
            "reason": OverdueNotifyReason.UNEXPECTED.value,
            "failing_since": now().isoformat(),
            "failures": 1,
        }
        assert notifications._is_broken(entry, now()) is True

    def test_one_transport_failure_is_not(self):
        entry = {
            "sent": False,
            "reason": OverdueNotifyReason.UNREACHABLE.value,
            "failing_since": now().isoformat(),
            "failures": 1,
        }
        assert notifications._is_broken(entry, now()) is False

    def test_a_day_of_them_is(self):
        started = now() - timedelta(hours=notifications.BROKEN_AFTER_HOURS + 1)
        entry = {
            "sent": False,
            "reason": OverdueNotifyReason.UNREACHABLE.value,
            "failing_since": started.isoformat(),
            "failures": 24,
        }
        assert notifications._is_broken(entry, now()) is True

    def test_a_single_failure_that_is_merely_old_is_not(self):
        """The case elapsed time alone gets wrong, and it is the common one: a
        working webhook beside a broken mail server stamps `notified_at`, so
        mail is attempted once per reminder interval. Its one failure would
        otherwise cross the window having failed exactly once."""
        started = now() - timedelta(days=7)
        entry = {
            "sent": False,
            "reason": OverdueNotifyReason.UNREACHABLE.value,
            "failing_since": started.isoformat(),
            "failures": 1,
        }
        assert notifications._is_broken(entry, now()) is False

    def test_a_success_is_never_broken(self):
        assert notifications._is_broken({"sent": True}, now()) is False

    def test_a_channel_that_has_never_run_is_not_broken(self):
        assert notifications._is_broken({}, now()) is False


class TestReadingTheRecord:
    def test_only_switched_on_channels_that_push_are_reported(self, configured, in_app_on):
        """The in app notice is switched on here and absent anyway.

        It hands the digest to nobody, so a row for it could only ever report a
        success: an assertion about a delivery nothing performed, which a reader
        cannot tell from a channel that was actually checked.
        """
        assert [entry["sender"] for entry in notifications.health(configured, now())] == [
            OverdueSender.WEBHOOK
        ]

    def test_the_in_app_channel_is_kept_out_of_the_record_too(self, configured, in_app_on):
        """Not filtered on the way out while being written on the way in: one
        seam, `pushes_outward`, read in both places, so the row does not exist
        rather than existing and being hidden."""
        notifications.record_run(
            configured,
            {
                "senders": [
                    {
                        "sender": OverdueSender.IN_APP,
                        "sent": True,
                        "reason": None,
                        "detail": None,
                    }
                ]
            },
            now(),
        )

        assert stored_health(configured) == {}

    def test_a_channel_that_has_never_run_says_so(self, configured):
        """ "Not yet" and "fine" are the two answers a household most needs to
        tell apart on the day they configure a channel."""
        entry = notifications.health(configured, now())[0]
        assert entry["sender"] is OverdueSender.WEBHOOK
        assert entry["last_run_at"] is None
        assert entry["sent"] is None
        assert entry["broken"] is False

    def test_switching_a_channel_off_and_on_forgets_its_record(self, configured):
        """A household that replaces an expired bot token should not meet a
        banner about the token they replaced."""
        notifications.record_run(
            configured,
            {"senders": [{**failure(), "sender": OverdueSender.WEBHOOK}]},
            now(),
        )
        notifications.forget_health(configured, OverdueSender.WEBHOOK)

        assert notifications.health(configured, now())[0]["last_run_at"] is None

    def test_a_row_a_restore_mangled_degrades_rather_than_raising(self, configured):
        """Read on the hourly ticker, where a raise stops the task for the life
        of the container. The row is settings data, so a restore or a hand edit
        can put anything in it."""
        settings_store.set_value(configured, SettingKey.SENDER_HEALTH, "not json at all")
        assert notifications.health(configured, now()) != []

        settings_store.set_value(configured, SettingKey.SENDER_HEALTH, '["a list"]')
        assert notifications.health(configured, now()) != []

        settings_store.set_value(
            configured, SettingKey.SENDER_HEALTH, '{"webhook": {"sent": false, "at": "nope"}}'
        )
        entry = notifications.health(configured, now())[0]
        assert entry["last_run_at"] is None
        assert entry["broken"] is False

    def test_a_negative_failure_count_reads_as_zero(self, configured):
        settings_store.set_value(
            configured, SettingKey.SENDER_HEALTH, '{"webhook": {"sent": false, "failures": -3}}'
        )
        assert notifications.health(configured, now())[0]["failures"] == 0

    def test_a_timestamp_with_an_offset_does_not_raise(self, configured):
        """The one hostile shape that actually raised, and the one the three
        above missed.

        Everything here stores naive UTC, and `_is_broken` subtracts
        `failing_since` from a `now` of that shape, so an aware timestamp is a
        `TypeError` rather than a wrong answer: a **500** on
        `GET /api/settings/sender-health`. `fromisoformat` parses it happily, so
        nothing before this caught it, and `settings` is in `backup._TABLES` so
        the row crosses a restore.
        """
        settings_store.set_value(
            configured,
            SettingKey.SENDER_HEALTH,
            '{"webhook": {"sent": false, "reason": "unreachable", "failures": 9, '
            '"at": "2020-01-01T00:00:00+00:00", '
            '"failing_since": "2020-01-01T00:00:00+00:00"}}',
        )

        entry = notifications.health(configured, now())[0]

        assert entry["broken"] is True
        assert entry["failing_since"].tzinfo is None

    def test_an_offset_is_converted_rather_than_dropped(self):
        """Stripping `+02:00` would move the timestamp two hours, which is the
        kind of wrong that reads as right: a channel broken since 09:00 local
        would report 09:00 UTC and cross the window an hour early."""
        assert notifications._parsed("2026-08-20T11:00:00+02:00") == datetime(2026, 8, 20, 9, 0, 0)

    def test_the_failure_window_is_a_constant_of_this_module(self):
        """One of two, and the two catch **disjoint** mutations.

        This one pins the property where the value lives: both constants are
        assigned a plain literal, so nothing derives them from the reminder
        interval, from each other, or from anything else. That is the whole of
        "these are two different quantities and must not be read as one number".

        It exists because the sibling below is weak on its own: the mutation
        `BROKEN_AFTER_HOURS = MAX_REMINDER_DAYS * 24`, using a name this module
        already imports, passes a rule that reads the body of `_is_broken`.

        A `next()` rather than a search, so a constant that is deleted or
        renamed raises here instead of leaving the assertion with nothing to
        check.
        """
        tree = ast.parse((BACKEND / "notifications.py").read_text())
        for name in ("BROKEN_AFTER_HOURS", "MIN_FAILURES_TO_INTERRUPT"):
            assigned = next(
                node.value
                for node in tree.body
                if isinstance(node, ast.AnnAssign | ast.Assign)
                and name
                in {
                    target.id
                    for target in ([node.target] if isinstance(node, ast.AnnAssign) else node.targets)
                    if isinstance(target, ast.Name)
                }
            )
            assert isinstance(assigned, ast.Constant), (
                f"{name} is computed from something rather than stated. It bounds "
                "how long a channel may be broken before somebody is interrupted, "
                "which is not a function of how often a loan is chased."
            )

    def test_the_failure_window_is_not_read_from_the_reminder_interval(self):
        """The other of two, and it was deleted for being weak rather than kept
        for being disjoint. That was the mistake this docstring records.

        It reads the body of `_is_broken` and asserts it names neither
        `reminder_days` nor `OVERDUE_REMINDER_DAYS`. Weak **today**, and only
        today, because `_is_broken(entry, now)` takes no `Session` and so cannot
        reach a setting whatever it names. That is precisely what makes it worth
        keeping: it is the tripwire on the signature changing. A future
        `_is_broken(entry, now, db)` computing
        `timedelta(hours=reminder_days(db) * 24)`, with both constants left as
        literals, passes the sibling above and fails here.

        Neither rule is sufficient and neither subsumes the other. Measured
        against the two mutations: `BROKEN_AFTER_HOURS = MAX_REMINDER_DAYS * 24`
        is caught by the sibling and passes this; reading the interval inside the
        body is caught by this and passes the sibling.
        """
        tree = ast.parse((BACKEND / "notifications.py").read_text())
        broken = next(
            node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "_is_broken"
        )
        named = {
            node.id if isinstance(node, ast.Name) else node.attr
            for node in ast.walk(broken)
            if isinstance(node, ast.Name | ast.Attribute)
        }
        assert not named & {"reminder_days", "OVERDUE_REMINDER_DAYS"}, (
            "`_is_broken` reads how often a loan is chased. That is a different "
            "quantity from how long a channel may be broken before somebody is "
            "interrupted, and reading one as the other is what naming them "
            "separately exists to prevent."
        )


class TestEverySenderSettingIsOwned:
    """The guard that replaces a `KeyError` that never existed.

    The ownership table used to live in `routers/settings.py`, keyed on the
    payload field, and its docstring claimed a missing entry was "a `KeyError`
    at import". Nothing indexed it that way: the loop read `.get(field)` and the
    webhook was handled outside the loop entirely, so a fifth sender's toggle
    would have kept a stale health record silently. One of its own four entries
    already broke the stated invariant, `overdue_webhook_enabled` being absent
    from the table it claimed to be checked against, and nothing raised.

    So the invariant is asserted rather than asserted-about. Two halves, because
    a row can be missed in two different places.
    """

    def test_every_settings_row_the_senders_read_belongs_to_one(self):
        """Half one: a new sender setting cannot arrive unclassified.

        Read off the modules that do the sending rather than off a list, so a
        `SettingKey` added for a channel and forgotten in `_CONFIGURED_BY` fails
        here. The exemptions are named with a reason each, which is the house
        shape: an exemption nobody can defend in one line is the query to change.
        """
        not_a_channel = {
            # How often a loan is chased, not whether a channel works.
            SettingKey.OVERDUE_REMINDER_DAYS,
            # The record itself.
            SettingKey.SENDER_HEALTH,
            # When a patron is told, like the reminder interval, not whether a
            # channel works.
            SettingKey.PICKUP_LAPSING_LEAD_DAYS,
            SettingKey.DUE_SOON_DAYS,
            # What the digest says, not whether a channel works (owner, Q247).
            SettingKey.DIGEST_INBOX_LINE_ENABLED,
            # The last desk counts sent, a record like the one above (owner, Q287).
            SettingKey.DESK_LINE_SENT,
            # The print outage last told, the same kind of record (Q123).
            SettingKey.PRINT_OUTAGE_TOLD,
        }
        owned = {key for keys in notifications._CONFIGURED_BY.values() for key in keys}
        read = set()
        # The paths rather than `module.__file__`, which mypy types as
        # `str | None`: a module without one is a builtin, and neither of these
        # is, but a guard that needs an ignore comment to compile is a guard
        # somebody edits into passing.
        for source in (BACKEND / "notifications.py", BACKEND / "mailer.py"):
            tree = ast.parse(source.read_text())
            read |= {
                getattr(SettingKey, node.attr)
                for node in ast.walk(tree)
                if isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "SettingKey"
                and hasattr(SettingKey, node.attr)
            }

        assert read - owned - not_a_channel == set(), (
            "These settings rows are read while sending and belong to no sender, "
            "so writing one leaves that channel's health record describing a "
            "configuration that no longer exists."
        )

    def test_every_sender_owns_at_least_its_own_switch(self):
        """Half two: a sender cannot be added with no rows at all.

        `_ENABLED_KEY` is what `run_digest` reads, so a sender missing from
        `_CONFIGURED_BY` would still send and still never clear its record.
        """
        for sender, key in notifications._ENABLED_KEY.items():
            assert key in notifications._CONFIGURED_BY[sender], sender

    def test_the_mail_settings_are_owned_as_a_group(self):
        """`MAIL_KEYS` is spliced in rather than retyped, so an eighth mail
        setting is owned the day it is added. Retyping the seven is how the
        commonest fix, a corrected server or port, would have been left out."""
        assert set(settings_store.MAIL_KEYS) <= notifications._CONFIGURED_BY[OverdueSender.EMAIL]


class TestTheInAppCountIsCounted:
    def test_the_notice_asks_for_a_number_rather_than_rows(self, db, admin, lend_to):
        """Measured, because the shape is the whole finding.

        `len(query.all())` built one ORM object per overdue loan on every visit
        to the library page, to take their length. The query is handed out
        rather than the rows so the one production caller can say `.count()`.
        """
        from sqlalchemy import event

        for index in range(20):
            lend_to(title=f"Book {index}")
        viewer = db.get(User, admin["user"]["id"])

        statements: list[str] = []

        def record(conn, cursor, statement, *rest):
            statements.append(statement)

        db.expunge_all()
        bind = db.get_bind()
        event.listen(bind, "before_cursor_execute", record)
        try:
            counted = notifications.overdue_for_viewer(db, viewer, now()).count()
        finally:
            event.remove(bind, "before_cursor_execute", record)

        loans_held = [obj for obj in db.identity_map.values() if isinstance(obj, Loan)]

        assert counted == 20
        # Not one Loan in the session. The list form loaded twenty, one per
        # row, to take their length, and that is the whole finding.
        assert loans_held == []
        # **One statement over `loans`**, which is the claim, rather than one
        # statement in the window, which is what this asserted until library
        # mode gave `sees_every_loan` a setting to read. The narrower form is
        # the honest one: a second SELECT over `loans` is the defect, and a row
        # read from `settings` is not, so a bare total would have had to be
        # bumped again by whatever reads a setting next.
        over_loans = [line for line in statements if " loans" in line.lower()]
        assert len(over_loans) == 1, statements
        # The ceiling is kept beside it, so a second settings read cannot
        # arrive unnoticed either: the count is the loan query plus the
        # `library_mode` row `sees_every_loan` asks for.
        assert len(statements) == 2, statements


# ── The patron's own notice (#24) ─────────────────────────────────────────────


@pytest.fixture
def patron_mail_on(db):
    """The patron notice on, over a mail server, with the digest's mailbox set."""
    settings_store.set_value(db, SettingKey.OVERDUE_PATRON_MAIL_ENABLED, "true")
    settings_store.set_value(db, SettingKey.MAIL_SERVER, "smtp.example.org")
    settings_store.set_value(db, SettingKey.MAIL_DEFAULT_SENDER, "library@example.org")
    settings_store.set_value(db, SettingKey.OVERDUE_MAIL_TO, "house@example.org")
    return db


@pytest.fixture
def lend_to_patron(db, admin):
    """Put a book out to a new patron, overdue by three days unless told otherwise, and return the loan."""

    def _lend(*, name: str, email: str | None, title: str, private: bool = False, days_late: int = 3) -> Loan:
        patron = Patron(card_number=f"C-{name}", surname=name, email=email)
        book = Book(title=title, is_private=private, added_by_user_id=admin["user"]["id"])
        db.add_all([patron, book])
        db.flush()
        loan = Loan(
            book_id=book.id,
            loaned_to_patron_id=patron.id,
            loaned_by_user_id=admin["user"]["id"],
            due_at=now() - timedelta(days=days_late),
        )
        db.add(loan)
        db.commit()
        db.refresh(loan)
        return loan

    return _lend


def _patron_entry(result):
    return next(entry for entry in result["senders"] if entry["sender"] is OverdueSender.PATRON_MAIL)


def _posted(db, loan):
    """`loan`, its patron given a postal address a letter can reach."""
    patron = loan.loaned_to_patron
    patron.street, patron.postcode, patron.city = "Main Street", "1010", "Vienna"
    db.commit()
    return loan


def _guaranteed_by(db, loan, *, email: str | None) -> Patron:
    """A guarantor named on `loan`'s patron (ticket 885), surnamed Parent; the guarantor."""
    return _answered_for(db, loan.loaned_to_patron_id, email=email)


def _answered_for(db, patron_id: int, *, email: str | None) -> Patron:
    """A guarantor named on the patron `patron_id` (ticket 885), surnamed Parent; the guarantor."""
    parent = Patron(card_number=f"G-{patron_id}", surname="Parent", email=email)
    db.add(parent)
    db.flush()
    db.get(Patron, patron_id).guarantor_id = parent.id
    db.commit()
    return parent


def _queued_notices(db) -> list[int | None]:
    """The patrons every printed overdue notice job names, in the order they were queued."""
    return list(
        db.scalars(
            select(PrintJobItem.patron_id)
            .join(PrintJob)
            .where(PrintJob.role == PrintRole.OVERDUE_NOTICE)
            .order_by(PrintJobItem.id)
        )
    )


class TestThePrintedNotice:
    """`notice_letters`: what a printed overdue notice says, read as it prints (ticket 876)."""

    def test_a_letter_goes_to_the_postal_address_and_names_what_is_overdue(self, db, admin, lend_to_patron):
        loan = lend_to_patron(name="Lee", email=None, title="Dune")
        patron = loan.loaned_to_patron
        patron.given_names, patron.street, patron.house_number = "Ada", "Main Street", "4"
        patron.postcode, patron.city = "1010", "Vienna"
        db.commit()

        (letter,) = notifications.notice_letters(db, db.get(User, admin["user"]["id"]), [patron.id], now())

        assert letter.address == ("Ada Lee", "Main Street 4", "1010 Vienna")
        assert any("Dune" in line for line in letter.body)

    def test_a_childs_letter_goes_to_their_guarantors_postal_address(self, db, admin, lend_to_patron):
        loan = lend_to_patron(name="Lee", email=None, title="Dune")
        _posted(db, loan)
        parent = _guaranteed_by(db, loan, email=None)
        parent.street, parent.postcode, parent.city = "Hill Road", "8010", "Graz"
        db.commit()

        (letter,) = notifications.notice_letters(
            db, db.get(User, admin["user"]["id"]), [loan.loaned_to_patron_id], now()
        )

        assert letter.address == ("Parent", "Hill Road", "8010 Graz")

    def test_a_part_of_the_address_left_blank_leaves_no_gap(self, db, admin, lend_to_patron):
        loan = lend_to_patron(name="Lee", email=None, title="Dune")
        patron = loan.loaned_to_patron
        patron.street, patron.postcode = "Main Street", "1010"
        db.commit()

        (letter,) = notifications.notice_letters(db, db.get(User, admin["user"]["id"]), [patron.id], now())

        assert letter.address == ("Lee", "Main Street", "1010")

    def test_a_patron_with_nothing_overdue_any_more_gets_no_letter(self, db, admin, lend_to_patron):
        loan = lend_to_patron(name="Lee", email=None, title="Dune")
        loan.returned_at = now()
        db.commit()

        viewer = db.get(User, admin["user"]["id"])
        assert notifications.notice_letters(db, viewer, [loan.loaned_to_patron_id], now()) == []

    def test_a_title_the_printing_admin_may_not_see_prints_as_untitled(
        self, db, admin, member, lend_to_patron
    ):
        loan = lend_to_patron(name="Lee", email=None, title="Diary")
        book = db.get(Book, loan.book_id)
        book.is_private, book.added_by_user_id = True, member["user"]["id"]
        db.commit()

        viewer = db.get(User, admin["user"]["id"])
        (letter,) = notifications.notice_letters(db, viewer, [loan.loaned_to_patron_id], now())

        assert not any("Diary" in line for line in letter.body)
        assert any("Untitled" in line for line in letter.body)


class TestThePatronsOwnNotice:
    @pytest.mark.asyncio
    async def test_each_patron_is_mailed_their_own_loans_and_no_one_elses(
        self, patron_mail_on, lend_to_patron, sent_mail
    ):
        lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        lend_to_patron(name="Bo", email="bo@example.org", title="Emma")

        await notifications.run_digest(patron_mail_on)

        mailed = {config.recipients: body for config, _subject, body, _thread in sent_mail}
        assert set(mailed) == {("ada@example.org",), ("bo@example.org",)}
        ada, bo = mailed[("ada@example.org",)], mailed[("bo@example.org",)]
        assert ("Dune" in ada, "Emma" in ada) == (True, False)
        assert ("Emma" in bo, "Dune" in bo) == (True, False)

    @pytest.mark.asyncio
    async def test_a_private_book_is_named_to_its_borrower_and_withheld_from_the_digest(
        self, patron_mail_on, mail_on, lend_to_patron, sent_mail
    ):
        """Privacy protects a book from other members, not from the patron holding it
        (owner, 2026-11-22). The service digest still only counts it."""
        lend_to_patron(name="Ada", email="ada@example.org", title="Diary", private=True)

        result = await notifications.run_digest(patron_mail_on)

        mailed = {config.recipients: body for config, _subject, body, _thread in sent_mail}
        assert "Diary" in mailed[("ada@example.org",)]
        assert ("house@example.org",) not in mailed
        assert _patron_entry(result)["skipped_private"] == 0
        assert result["skipped_private"] == 1

    @pytest.mark.asyncio
    async def test_a_digest_that_goes_out_still_withholds_a_patrons_private_book(
        self, patron_mail_on, mail_on, lend, lend_to_patron, sent_mail
    ):
        """The case above sends no digest at all, so it cannot see the patrons'
        selection merged into the channels'. Here the digest has a loan of its own."""
        lend(title="Emma")
        lend_to_patron(name="Ada", email="ada@example.org", title="Diary", private=True)

        await notifications.run_digest(patron_mail_on)

        mailed = {config.recipients: body for config, _subject, body, _thread in sent_mail}
        household = mailed[("house@example.org",)]
        assert ("Emma" in household, "Diary" in household) == (True, False)

    @pytest.mark.asyncio
    async def test_a_patron_who_turned_off_every_courtesy_mail_is_still_mailed_the_overdue_notice(
        self, patron_mail_on, lend_to_patron, sent_mail
    ):
        """The overdue notice has no switch (owner, Q364): the library chases a late loan."""
        loan = lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        patron = patron_mail_on.get(Patron, loan.loaned_to_patron_id)
        patron.wants_pickup_mail = patron.wants_due_soon_mail = patron.wants_expiry_mail = False
        patron_mail_on.commit()

        await notifications.run_digest(patron_mail_on)

        mailed = {config.recipients: body for config, _subject, body, _thread in sent_mail}
        assert "Dune" in mailed[("ada@example.org",)]

    @pytest.mark.asyncio
    async def test_a_childs_overdue_notice_goes_to_their_guarantor_and_not_to_them(
        self, patron_mail_on, lend_to_patron, sent_mail
    ):
        """Notices go to the guarantor (owner, Q403)."""
        loan = lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        _guaranteed_by(patron_mail_on, loan, email="parent@example.org")

        await notifications.run_digest(patron_mail_on)

        mailed = {config.recipients: body for config, _subject, body, _thread in sent_mail}
        assert list(mailed) == [("parent@example.org",)]
        assert "Dune" in mailed[("parent@example.org",)]

    @pytest.mark.asyncio
    async def test_a_child_whose_guarantor_has_no_address_is_reported_and_not_mailed_themselves(
        self, patron_mail_on, lend_to_patron, sent_mail
    ):
        loan = lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        _guaranteed_by(patron_mail_on, loan, email=None)

        result = await notifications.run_digest(patron_mail_on)

        assert sent_mail == []
        assert _patron_entry(result)["reason"] is OverdueNotifyReason.NO_ADDRESS

    @pytest.mark.asyncio
    async def test_a_patron_with_no_address_is_reported_and_left_unstamped(
        self, db, patron_mail_on, lend_to_patron, sent_mail
    ):
        loan = lend_to_patron(name="Ada", email=None, title="Dune", private=True)

        result = await notifications.run_digest(patron_mail_on)

        assert sent_mail == []
        assert _patron_entry(result)["reason"] is OverdueNotifyReason.NO_ADDRESS
        db.refresh(loan)
        assert (loan.notified_at, loan.patron_notified_at) == (None, None)

    @pytest.mark.asyncio
    async def test_a_patron_with_no_address_goes_to_the_print_queue_where_paper_is_asked_for(
        self, db, patron_mail_on, lend_to_patron, sent_mail
    ):
        """Ticket 876: queued as a printed notice, stamped like a patron mailed, and no fault reported."""
        settings_store.set_value(db, SettingKey.PRINT_OVERDUE_NOTICES, "true")
        loan = _posted(db, lend_to_patron(name="Ada", email=None, title="Dune"))

        result = await notifications.run_digest(patron_mail_on)

        db.refresh(loan)
        assert sent_mail == []
        assert _queued_notices(db) == [loan.loaned_to_patron_id]
        assert (_patron_entry(result)["reason"], loan.patron_notified_at is not None) == (None, True)

    @pytest.mark.asyncio
    async def test_a_patron_with_no_postal_address_either_is_still_reported_where_paper_is_asked_for(
        self, db, patron_mail_on, lend_to_patron, sent_mail
    ):
        """A letter with nowhere to go is no notice: the fault stays, so staff add an address."""
        settings_store.set_value(db, SettingKey.PRINT_OVERDUE_NOTICES, "true")
        loan = lend_to_patron(name="Ada", email=None, title="Dune")
        loan.loaned_to_patron.street = "Main Street"
        db.commit()

        result = await notifications.run_digest(patron_mail_on)

        db.refresh(loan)
        assert _queued_notices(db) == []
        reported = (_patron_entry(result)["reason"], loan.patron_notified_at)
        assert reported == (OverdueNotifyReason.NO_ADDRESS, None)

    @pytest.mark.asyncio
    async def test_a_patron_with_an_email_address_is_mailed_and_not_queued_where_paper_is_asked_for(
        self, db, patron_mail_on, lend_to_patron, sent_mail
    ):
        settings_store.set_value(db, SettingKey.PRINT_OVERDUE_NOTICES, "true")
        _posted(db, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"))

        await notifications.run_digest(patron_mail_on)

        mailed = [config.recipients for config, *_ in sent_mail]
        assert (mailed, _queued_notices(db)) == ([("ada@example.org",)], [])

    @pytest.mark.asyncio
    async def test_a_mail_server_failure_does_not_keep_a_later_patron_off_the_paper(
        self, db, patron_mail_on, lend_to_patron, monkeypatch
    ):
        settings_store.set_value(db, SettingKey.PRINT_OVERDUE_NOTICES, "true")
        lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        later = _posted(db, lend_to_patron(name="Bo", email=None, title="Emma"))

        def send(config, subject, body):
            raise smtplib.SMTPServerDisconnected("gone")

        monkeypatch.setattr(mailer, "send", send)
        await notifications.run_digest(patron_mail_on)

        assert _queued_notices(db) == [later.loaned_to_patron_id]

    @pytest.mark.asyncio
    async def test_a_loan_falling_overdue_while_a_notice_waits_is_chased_once_that_notice_is_printed(
        self, db, admin, patron_mail_on, lend_to_patron, sent_mail
    ):
        """The waiting letter may have been drawn already, so the new loan is not stamped as told."""
        settings_store.set_value(db, SettingKey.PRINT_OVERDUE_NOTICES, "true")
        first = _posted(db, lend_to_patron(name="Ada", email=None, title="Dune"))
        await notifications.run_digest(patron_mail_on)
        book = Book(title="Emma", added_by_user_id=admin["user"]["id"])
        db.add(book)
        db.flush()
        later = Loan(
            book_id=book.id,
            loaned_to_patron_id=first.loaned_to_patron_id,
            loaned_by_user_id=admin["user"]["id"],
            due_at=now() - timedelta(days=1),
        )
        db.add(later)
        db.commit()

        waiting = await notifications.run_digest(patron_mail_on)
        db.refresh(later)
        assert (_patron_entry(waiting)["reason"], later.patron_notified_at) == (None, None)

        (job_id,) = db.scalars(select(PrintJob.id))
        assert printing.printed_by_hand(db, db.get(User, admin["user"]["id"]), job_id, now())
        await notifications.run_digest(patron_mail_on)
        db.refresh(later)
        assert later.patron_notified_at is not None

    @pytest.mark.asyncio
    async def test_a_loan_is_mailed_once_per_reminder_interval(
        self, patron_mail_on, lend_to_patron, sent_mail
    ):
        lend_to_patron(name="Ada", email="ada@example.org", title="Dune")

        await notifications.run_digest(patron_mail_on)
        await notifications.run_digest(patron_mail_on)

        assert len(sent_mail) == 1

    @pytest.mark.asyncio
    async def test_a_recipient_the_server_refuses_does_not_hold_back_the_next_patron(
        self, db, patron_mail_on, lend_to_patron, monkeypatch
    ):
        refused = lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        reached = lend_to_patron(name="Bo", email="bo@example.org", title="Emma")

        def send(config, subject, body):
            if config.recipients == ("ada@example.org",):
                raise smtplib.SMTPRecipientsRefused({"ada@example.org": (550, b"no")})

        monkeypatch.setattr(mailer, "send", send)
        result = await notifications.run_digest(patron_mail_on)

        db.refresh(refused)
        db.refresh(reached)
        assert (refused.patron_notified_at, reached.patron_notified_at is not None) == (None, True)
        assert _patron_entry(result)["reason"] is OverdueNotifyReason.UNREACHABLE

    @pytest.mark.asyncio
    async def test_the_patron_is_greeted_by_name_and_asked_for_the_books_back(
        self, patron_mail_on, lend_to_patron, sent_mail
    ):
        loan = lend_to_patron(name="Ada", email="ada@example.org", title="Dune")

        await notifications.run_digest(patron_mail_on)

        [(_config, _subject, body, _thread)] = sent_mail
        assert body.startswith("Hello Ada,")
        due = loan.due_at.date()
        assert f"Dune: due {due.day} {due:%B} {due.year}, 3 days overdue" in body
        assert "Please bring it back" in body
        assert "no name sent" not in body

    @pytest.mark.asyncio
    async def test_two_loans_read_in_the_plural(self, db, patron_mail_on, lend_to_patron, sent_mail):
        first = lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        book = Book(title="Emma", added_by_user_id=first.loaned_by_user_id)
        db.add(book)
        db.flush()
        db.add(
            Loan(
                book_id=book.id,
                loaned_to_patron_id=first.loaned_to_patron_id,
                loaned_by_user_id=first.loaned_by_user_id,
                due_at=first.due_at,
            )
        )
        db.commit()

        await notifications.run_digest(patron_mail_on)

        [(_config, _subject, body, _thread)] = sent_mail
        assert ("these books you borrowed" in body, "bring them back" in body) == (True, True)

    @pytest.mark.asyncio
    async def test_one_loan_a_day_overdue_reads_in_the_singular(
        self, patron_mail_on, lend_to_patron, sent_mail
    ):
        lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=1)

        await notifications.run_digest(patron_mail_on)

        [(_config, _subject, body, _thread)] = sent_mail
        singular = ("1 day overdue", "this book you borrowed", "bring it back")
        assert [phrase for phrase in singular if phrase not in body] == []

    def test_a_mail_server_setting_configures_every_mail_sender(self):
        """A fix to the server has to clear every patron notice's health record too."""
        assert notifications.senders_for(SettingKey.MAIL_SERVER) == (
            OverdueSender.EMAIL,
            OverdueSender.PATRON_MAIL,
            OverdueSender.PICKUP_READY,
            OverdueSender.PICKUP_LAPSING,
            OverdueSender.DUE_SOON,
            OverdueSender.EXPIRY,
            OverdueSender.AUTO_RENEWAL,
        )

    @pytest.mark.asyncio
    async def test_the_patron_notice_never_falls_back_to_the_household_mailbox(self, patron_mail_on):
        with pytest.raises(AssertionError, match="no address"):
            await notifications._deliver(
                OverdueSender.PATRON_MAIL,
                patron_mail_on,
                notifications.build_digest([], now()),
                None,
                voice=mail_text.voice(patron_mail_on),
            )


@pytest.fixture
def charging(db, admin) -> int:
    """Fees in force at 50 cents a late day in EUR, the library's zone UTC; the rule's id."""
    for key, value in [
        (SettingKey.LIBRARY_MODE, "true"),
        (SettingKey.FEES_ENABLED, "true"),
        (SettingKey.FEE_CURRENCY, "EUR"),
        (SettingKey.LIBRARY_TIME_ZONE, "UTC"),
    ]:
        settings_store.set_value(db, key, value)
    terms = FeeTermsIn(amount_minor=50, per=FeePer.DAY)
    rule = fees.set_rule(db, (None, None), terms, admin["user"]["id"], now())
    db.commit()
    return rule.id


def _stamped(db, loan: Loan, rule_id: int) -> None:
    loan.fee_rule_id = rule_id
    db.commit()


def _mailed_to(sent_mail, address: str) -> str:
    (body,) = [body for config, _subject, body, _thread in sent_mail if config.recipients == (address,)]
    return body


class TestTheFeeSoFar:
    @pytest.mark.asyncio
    async def test_the_patron_notice_names_the_fee_built_up_so_far(
        self, patron_mail_on, charging, lend_to_patron, sent_mail
    ):
        _stamped(patron_mail_on, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"), charging)

        await notifications.run_digest(patron_mail_on)

        body = _mailed_to(sent_mail, "ada@example.org")
        assert "A fee of 1.50 EUR has built up so far." in body

    @pytest.mark.asyncio
    async def test_each_patron_notice_names_that_patrons_fee_alone(
        self, patron_mail_on, charging, lend_to_patron, sent_mail
    ):
        _stamped(patron_mail_on, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"), charging)
        late_five = lend_to_patron(name="Bo", email="bo@example.org", title="Emma", days_late=5)
        _stamped(patron_mail_on, late_five, charging)

        await notifications.run_digest(patron_mail_on)

        ada, bo = _mailed_to(sent_mail, "ada@example.org"), _mailed_to(sent_mail, "bo@example.org")
        assert ("1.50 EUR" in ada, "2.50 EUR" in ada, "4.00 EUR" in ada) == (True, False, False)
        assert ("2.50 EUR" in bo, "1.50 EUR" in bo, "4.00 EUR" in bo) == (True, False, False)

    @pytest.mark.asyncio
    async def test_a_loan_late_inside_its_grace_names_no_fee(
        self, patron_mail_on, admin, charging, lend_to_patron, sent_mail
    ):
        terms = FeeTermsIn(amount_minor=50, per=FeePer.DAY, grace_days=7)
        graced = fees.set_rule(patron_mail_on, (None, None), terms, admin["user"]["id"], now())
        _stamped(patron_mail_on, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"), graced.id)

        await notifications.run_digest(patron_mail_on)

        body = _mailed_to(sent_mail, "ada@example.org")
        assert ("Dune" in body, "fee" in body) == (True, False)

    @pytest.mark.asyncio
    async def test_the_notice_names_no_fee_once_fees_are_switched_off(
        self, patron_mail_on, charging, lend_to_patron, sent_mail
    ):
        _stamped(patron_mail_on, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"), charging)
        settings_store.set_value(patron_mail_on, SettingKey.FEES_ENABLED, "false")
        patron_mail_on.commit()

        await notifications.run_digest(patron_mail_on)

        body = _mailed_to(sent_mail, "ada@example.org")
        assert ("Dune" in body, "fee" in body) == (True, False)

    @pytest.mark.asyncio
    async def test_the_channel_digest_never_names_a_fee(
        self, patron_mail_on, mail_on, charging, lend_to_patron, sent_mail
    ):
        _stamped(patron_mail_on, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"), charging)

        await notifications.run_digest(patron_mail_on)

        mailed = {config.recipients: body for config, _subject, body, _thread in sent_mail}
        house = mailed[("house@example.org",)]
        assert ("Dune" in house, "EUR" in house, "fee" in house.lower()) == (True, False, False)
        assert "1.50 EUR" in mailed[("ada@example.org",)]


def _mail_to(
    monkeypatch, *, failing: tuple[str, ...] = (), error: Exception | None = None
) -> list[tuple[str, ...]]:
    """`mailer.send` recorded per recipient list, raising `error` for each address in `failing`."""
    attempts: list[tuple[str, ...]] = []

    def send(config, subject, body):
        attempts.append(config.recipients)
        if set(config.recipients) & set(failing):
            raise error or OSError("unreachable")

    monkeypatch.setattr(mailer, "send", send)
    return attempts


class TestThePatronNoticeSelection:
    def test_a_loan_to_a_member_or_a_typed_name_is_no_patrons_to_be_mailed(
        self, db, lend_to_patron, lend, lend_to, member
    ):
        """Without the patron clause such a loan joins the selection under no
        patron, and reports a false `no_address` on every run."""
        lend_to(borrower=member["user"]["id"])
        lend(borrower="Kim")
        held = lend_to_patron(name="Ada", email="ada@example.org", title="Dune")

        assert [loan.id for loan in notifications.due_for_patrons(db, now(), 7)] == [held.id]

    def test_a_reading_room_loan_is_never_mailed_to_its_patron(self, db, lend_to_patron):
        """Owner, Q197 of ticket 848: staff check the shelf before anybody is told."""
        held = lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        held.in_building = True
        db.commit()
        assert notifications.due_for_patrons(db, now(), 7) == []


class TestThePatronLoopStops:
    @pytest.mark.asyncio
    async def test_a_server_that_cannot_be_reached_is_tried_once_not_once_per_patron(
        self, patron_mail_on, lend_to_patron, monkeypatch
    ):
        lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        lend_to_patron(name="Bo", email="bo@example.org", title="Emma")
        attempts = _mail_to(monkeypatch, failing=("ada@example.org", "bo@example.org"))

        result = await notifications.run_digest(patron_mail_on)

        assert len(attempts) == 1
        assert _patron_entry(result)["reason"] is OverdueNotifyReason.UNREACHABLE

    @pytest.mark.asyncio
    async def test_a_login_the_server_rejects_is_tried_once_not_once_per_patron(
        self, patron_mail_on, lend_to_patron, monkeypatch
    ):
        """A wrong password tried once per patron an hour is how a provider locks an account."""
        lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        lend_to_patron(name="Bo", email="bo@example.org", title="Emma")
        attempts = _mail_to(
            monkeypatch,
            failing=("ada@example.org", "bo@example.org"),
            error=smtplib.SMTPAuthenticationError(535, b"no"),
        )

        await notifications.run_digest(patron_mail_on)

        assert len(attempts) == 1

    @pytest.mark.asyncio
    async def test_a_refused_configuration_is_reported_once_and_mails_nobody(
        self, db, patron_mail_on, lend_to_patron, monkeypatch
    ):
        lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        lend_to_patron(name="Bo", email="bo@example.org", title="Emma")
        settings_store.set_value(db, SettingKey.MAIL_SERVER, "")
        refusals = []
        real = mailer.checked_config

        def counted(*args, **kwargs):
            refusals.append(kwargs.get("recipients"))
            return real(*args, **kwargs)

        monkeypatch.setattr(mailer, "checked_config", counted)
        attempts = _mail_to(monkeypatch)

        result = await notifications.run_digest(patron_mail_on)

        assert (len(refusals), attempts) == (1, [])
        assert _patron_entry(result)["reason"] is OverdueNotifyReason.MISCONFIGURED

    @pytest.mark.asyncio
    async def test_an_address_the_server_cannot_carry_does_not_hold_back_the_next_patron(
        self, patron_mail_on, lend_to_patron, monkeypatch
    ):
        """`smtplib` raises `SMTPNotSupportedError` for a non ASCII address on a
        server without `SMTPUTF8`: a failure about that patron's address alone."""
        lend_to_patron(name="Jürgen", email="jürgen@example.org", title="Dune")
        lend_to_patron(name="Bo", email="bo@example.org", title="Emma")
        attempts = _mail_to(
            monkeypatch,
            failing=("jürgen@example.org",),
            error=smtplib.SMTPNotSupportedError("SMTPUTF8 not supported by server"),
        )

        await notifications.run_digest(patron_mail_on)

        assert attempts == [("jürgen@example.org",), ("bo@example.org",)]

    @pytest.mark.asyncio
    async def test_a_server_without_starttls_is_tried_once_not_once_per_patron(
        self, patron_mail_on, lend_to_patron, monkeypatch
    ):
        """The same error for an ASCII address is the server's, the same for every patron."""
        lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        lend_to_patron(name="Bo", email="bo@example.org", title="Emma")
        attempts = _mail_to(
            monkeypatch,
            failing=("ada@example.org", "bo@example.org"),
            error=smtplib.SMTPNotSupportedError("STARTTLS extension not supported by server."),
        )

        await notifications.run_digest(patron_mail_on)

        assert len(attempts) == 1


class TestEachAudienceKeepsItsOwnStamp:
    """The digest and the patron notice each stamp their own column, so a
    failure on one audience never silences the other (owner, 2026-11-22)."""

    @pytest.mark.asyncio
    async def test_a_patron_whose_mail_failed_is_chased_again_though_the_digest_delivered(
        self, db, patron_mail_on, mail_on, lend_to_patron, monkeypatch
    ):
        loan = lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        _mail_to(monkeypatch, failing=("ada@example.org",))
        await notifications.run_digest(db)

        attempts = _mail_to(monkeypatch)
        await notifications.run_digest(db)

        db.refresh(loan)
        assert attempts == [("ada@example.org",)]
        assert (loan.notified_at is not None, loan.patron_notified_at is not None) == (True, True)

    @pytest.mark.asyncio
    async def test_the_household_is_chased_again_though_the_patron_was_mailed(
        self, db, patron_mail_on, mail_on, lend_to_patron, monkeypatch
    ):
        loan = lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        _mail_to(monkeypatch, failing=("house@example.org",))
        await notifications.run_digest(db)

        attempts = _mail_to(monkeypatch)
        await notifications.run_digest(db)

        db.refresh(loan)
        assert attempts == [("house@example.org",)]
        assert (loan.notified_at is not None, loan.patron_notified_at is not None) == (True, True)


@pytest.mark.asyncio
async def test_the_patron_notice_alone_reports_no_private_book_left_out(
    patron_mail_on, lend_to_patron, sent_mail
):
    """The private Book went to its borrower; with no channel on, nothing was withheld."""
    lend_to_patron(name="Ada", email="ada@example.org", title="Diary", private=True)

    result = await notifications.run_digest(patron_mail_on)

    assert (result["sent"], result["skipped_private"]) == (True, 0)


class TestAPageToTheAdmins:
    """`page_admins` reaches every channel the digest pushes on, and the patron notice is none of them."""

    async def test_every_pushing_channel_is_paged_and_the_patron_notice_is_not(
        self, configured, telegram_on, mail_on, patron_mail_on, sent_mail, caplog
    ):
        with respx.mock as mock:
            hook = mock.post(HOOK).mock(return_value=httpx.Response(200))
            chat = mock.post(TELEGRAM_SEND).mock(return_value=httpx.Response(200))
            await notifications.page_admins(Said("Sign ins refused"), Said("One hundred in an hour."))

        assert json.loads(hook.calls[0].request.content)["event"] == notifications.PAGE_EVENT_NAME
        assert "One hundred in an hour." in json.loads(chat.calls[0].request.content)["text"]
        # One mail, the household's: the patron notice skipped rather than
        # reaching `_page`, whose last branch would log a failed page for it.
        assert [subject for _config, subject, _body, _thread in sent_mail] == ["Sign ins refused"]
        assert not [record for record in caplog.records if record.levelno >= logging.WARNING]

    async def test_one_failing_channel_does_not_stop_the_others(
        self, configured, telegram_on, sent_mail, caplog
    ):
        with respx.mock as mock:
            mock.post(HOOK).mock(side_effect=httpx.ConnectError("refused"))
            chat = mock.post(TELEGRAM_SEND).mock(return_value=httpx.Response(200))
            await notifications.page_admins(Said("Sign ins refused"), Said("One hundred in an hour."))

        assert chat.call_count == 1
        assert [record.getMessage() for record in caplog.records if record.levelno >= logging.WARNING] == [
            f"The {OverdueSender.WEBHOOK.value} page to the admins failed: ConnectError"
        ]

    async def test_a_failing_channel_is_recorded_under_the_pages_own_job(self, configured, sent_mail):
        """Run on a thread of its own, so no request's context reaches it."""
        with rendered_records() as records, respx.mock as mock:
            mock.post(HOOK).mock(side_effect=httpx.ConnectError("refused"))
            await notifications.page_admins(Said("Sign ins refused"), Said("One hundred in an hour."))

        (failed,) = [record for record in records if record["event"] == "admin_page.failed"]
        assert (failed["job"], failed["sender"], failed["error_type"]) == (
            "admin_page",
            OverdueSender.WEBHOOK.value,
            "ConnectError",
        )


#: The month as a German reader writes it, spelled here rather than read from
#: `mail_text`, so a wrong month in the catalogue is a failure and not an echo.
_GERMAN_MONTHS = [
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
]


class TestTheLibrarysLanguage:
    """Every message here is written in the instance's `default_locale`."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("locale", "subject", "entry"),
        [
            ("en", "1 overdue book", "Dune: Kim, 4 days overdue"),
            ("de", "1 überfälliges Buch", "Dune: Kim, 4 Tage überfällig"),
        ],
    )
    async def test_the_household_digest_mail_is_in_the_default_language(
        self, mail_on, lend, sent_mail, locale, subject, entry
    ):
        settings_store.set_value(mail_on, SettingKey.DEFAULT_LOCALE, locale)
        lend(title="Dune", borrower="Kim", days=4)

        await notifications.run_digest(mail_on)

        [(_config, sent_subject, body, _thread)] = sent_mail
        assert (sent_subject, body.splitlines()[0], entry in body) == (subject, f"{subject}.", True)

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("locale", "greeting", "ask"),
        [
            ("en", "Hello Ada,", "Please bring it back, or ask the library for more time."),
            (
                "de",
                "Guten Tag Ada,",
                "Bitte das Buch zurückbringen oder die Bibliothek um eine Verlängerung bitten.",
            ),
        ],
    )
    async def test_the_patron_notice_is_in_the_default_language(
        self, patron_mail_on, lend_to_patron, sent_mail, locale, greeting, ask
    ):
        settings_store.set_value(patron_mail_on, SettingKey.DEFAULT_LOCALE, locale)
        lend_to_patron(name="Ada", email="ada@example.org", title="Dune")

        await notifications.run_digest(patron_mail_on)

        [(_config, _subject, body, _thread)] = sent_mail
        lines = body.splitlines()
        assert (lines[0], lines[-1]) == (greeting, ask)

    @pytest.mark.asyncio
    async def test_the_patron_notice_opens_with_the_librarys_own_greeting(
        self, patron_mail_on, lend_to_patron, sent_mail
    ):
        patron_mail_on.add(
            MailTextOverride(
                locale="en",
                key="patron.greeting",
                text="Dear {name},",
                shipped=mail_text.ENGLISH["patron.greeting"],
                updated_at=datetime(2026, 12, 5),
            )
        )
        patron_mail_on.commit()
        lend_to_patron(name="Ada", email="ada@example.org", title="Dune")

        await notifications.run_digest(patron_mail_on)

        [(_config, _subject, body, _thread)] = sent_mail
        assert body.splitlines()[0] == "Dear Ada,"

    @pytest.mark.asyncio
    async def test_a_german_patron_notice_writes_the_due_date_out_in_german(
        self, patron_mail_on, lend_to_patron, sent_mail
    ):
        settings_store.set_value(patron_mail_on, SettingKey.DEFAULT_LOCALE, "de")
        loan = lend_to_patron(name="Ada", email="ada@example.org", title="Dune")

        await notifications.run_digest(patron_mail_on)

        due = loan.due_at.date()
        german = f"{due.day}. {_GERMAN_MONTHS[due.month - 1]} {due.year}"
        assert f"Dune: fällig am {german}, 3 Tage überfällig" in sent_mail[0][2]

    def test_a_shortened_german_message_counts_what_it_left_out_in_german(self, db, lend):
        for index in range(10):
            lend(title=f"Book {index}")
        digest = notifications.build_digest(notifications.due_for_reminder(db, now(), 7), now())

        text = notifications.render_text(digest, voice=mail_text.Voice(Locale.DE), limit=120)

        tail = text.splitlines()[-1]
        assert re.fullmatch(r"und \d+ weitere\.", tail), tail

    @pytest.mark.parametrize(("locale", "greeting"), [(Locale.EN, "Hello,"), (Locale.DE, "Guten Tag,")])
    def test_a_patron_notice_with_no_name_greets_nobody_by_name(self, db, lend, locale, greeting):
        lend(title="Dune")
        digest = notifications.build_digest(notifications.due_for_reminder(db, now(), 7), now())

        text = notifications._patron_text({**digest, "patron": None}, mail_text.Voice(locale))

        assert text.splitlines()[0] == greeting

    def test_the_librarys_closing_ends_the_patron_overdue_notice(self, db, lend):
        lend(title="Dune")
        digest = notifications.build_digest(notifications.due_for_reminder(db, now(), 7), now())
        voice = mail_text.Voice(Locale.EN, {"patron.closing": "Your {library}"}, library="Town library")

        text = notifications._patron_text({**digest, "patron": None}, voice)

        assert text.splitlines()[-2:] == ["", "Your Town library"]

    def test_the_librarys_closing_ends_a_pickup_notice(self):
        voice = mail_text.Voice(Locale.EN, {"ready.closing": "Your {library}"}, library="Town library")

        books = [("Dune", date(2026, 5, 1))]

        _subject, text = notifications.notice_mail_text(voice, "ready", "Lovelace", books)

        assert text.splitlines()[-2:] == ["", "Your Town library"]

    @pytest.mark.asyncio
    async def test_the_telegram_digest_is_in_the_default_language(self, telegram_on, lend):
        settings_store.set_value(telegram_on, SettingKey.DEFAULT_LOCALE, "de")
        lend(title="Dune", borrower="Kim", days=4)
        with respx.mock as mock:
            route = mock.post(TELEGRAM_SEND).mock(return_value=httpx.Response(200))
            await notifications.run_digest(telegram_on)

        text = json.loads(route.calls[0].request.content)["text"]
        assert ("1 überfälliges Buch" in text, "Dune: Kim, 4 Tage überfällig" in text) == (True, True)


@pytest.mark.asyncio
class TestEachNoticeIsCounted:
    """Analytics phase A2: each notice attempted is counted, sent or failed, under its sender."""

    @staticmethod
    def _counted(db) -> list[tuple[str, str, int]]:
        db.expire_all()
        return [(row.measure, row.detail, row.value) for row in db.query(TallyMonth)]

    async def test_a_delivered_digest_counts_one_notice_sent_on_its_channel(self, configured, lend):
        lend()
        lend(title="Emma")
        with respx.mock as mock:
            mock.post(HOOK).mock(return_value=httpx.Response(200))
            await notifications.run_digest(configured)

        assert self._counted(configured) == [("notice_sent", "webhook", 1)]

    async def test_a_failed_digest_counts_one_notice_failed_on_its_channel(self, configured, lend):
        lend()
        with respx.mock as mock:
            mock.post(HOOK).mock(return_value=httpx.Response(500))
            await notifications.run_digest(configured)

        assert self._counted(configured) == [("notice_failed", "webhook", 1)]

    @pytest.mark.sqlite_only(
        reason="SQLite takes one write lock for the whole file, which a run holding refuses to the desk"
    )
    async def test_a_desk_write_during_a_notice_run_is_not_refused(
        self, configured, telegram_on, lend, admin
    ):
        lend()
        refused: list[str] = []

        def the_desk_writes(_request: httpx.Request) -> httpx.Response:
            with engine.connect() as connection:
                # No wait: a lock the run holds would refuse at once rather than after `busy_timeout`.
                connection.exec_driver_sql("PRAGMA busy_timeout = 0")
                connection.commit()
                desk = SessionLocal(bind=connection)
                try:
                    desk.add(Book(title="Lent meanwhile", added_by_user_id=admin["user"]["id"]))
                    desk.commit()
                except OperationalError as error:
                    refused.append(str(error.orig))
                finally:
                    desk.close()
                    # The pragma outlives the checkout. Back in the pool, this connection
                    # would turn a later test's wait for a lock into "database is locked".
                    connection.invalidate()
            return httpx.Response(200, json={"ok": True})

        with respx.mock as mock:
            mock.post(HOOK).mock(side_effect=the_desk_writes)
            mock.post(TELEGRAM_SEND).mock(side_effect=the_desk_writes)
            await notifications.run_digest(configured)

        assert (refused, sorted(self._counted(configured))) == (
            [],
            [("notice_sent", "telegram", 1), ("notice_sent", "webhook", 1)],
        )


# ── The ready notice (ticket 845) ────────────────────────────────────────────


@pytest.fixture
def ready_mail_on(db):
    """The ready notice on, over a mail server, with the overdue notice left off."""
    settings_store.set_value(db, SettingKey.PICKUP_PATRON_MAIL_ENABLED, "true")
    settings_store.set_value(db, SettingKey.MAIL_SERVER, "smtp.example.org")
    settings_store.set_value(db, SettingKey.MAIL_DEFAULT_SENDER, "library@example.org")
    return db


@pytest.fixture
def ready_for(db, admin):
    """Put a new copy on the counter for a new patron, collectable for a week unless told otherwise."""

    def _ready(
        *, name: str, email: str | None, title: str, private: bool = False, expires_at: datetime | None = None
    ) -> Pickup:
        patron = Patron(card_number=f"C-{name}", surname=name, email=email)
        book = Book(title=title, is_private=private, added_by_user_id=admin["user"]["id"])
        db.add_all([patron, book])
        db.flush()
        return a_pickup(db, book.id, PickupState.READY, patron_id=patron.id, expires_at=expires_at)

    return _ready


def _ready_mail(sent_mail) -> dict[tuple[str, ...], str]:
    return {config.recipients: body for config, _subject, body, _thread in sent_mail}


class TestTheReadyNotice:
    async def test_each_patron_is_mailed_their_own_ready_copies_and_no_one_elses(
        self, ready_mail_on, ready_for, sent_mail
    ):
        ready_for(name="Ada", email="ada@example.org", title="Dune")
        ready_for(name="Bo", email="bo@example.org", title="Emma")

        await notifications.run_ready_notices(ready_mail_on)

        mailed = _ready_mail(sent_mail)
        assert set(mailed) == {("ada@example.org",), ("bo@example.org",)}
        ada = mailed[("ada@example.org",)]
        assert ("Dune" in ada, "Emma" in ada) == (True, False)

    async def test_a_private_copy_is_named_to_the_patron_it_is_put_aside_for(
        self, ready_mail_on, ready_for, sent_mail
    ):
        ready_for(name="Ada", email="ada@example.org", title="Diary", private=True)

        await notifications.run_ready_notices(ready_mail_on)

        assert "Diary" in _ready_mail(sent_mail)[("ada@example.org",)]

    async def test_a_child_with_an_address_of_their_own_is_mailed_their_pickup_and_not_their_guarantor(
        self, ready_mail_on, ready_for, sent_mail
    ):
        """A pickup names a book held for the child, which the guarantor's view leaves out (owner, Q405)."""
        pickup = ready_for(name="Kim", email="kim@example.org", title="Dune")
        _answered_for(ready_mail_on, pickup.loaned_to_patron_id or 0, email="parent@example.org")

        await notifications.run_ready_notices(ready_mail_on)

        assert list(_ready_mail(sent_mail)) == [("kim@example.org",)]

    async def test_a_childs_pickup_goes_to_their_guarantor_where_the_child_has_no_address(
        self, ready_mail_on, ready_for, sent_mail
    ):
        pickup = ready_for(name="Kim", email=None, title="Dune")
        _answered_for(ready_mail_on, pickup.loaned_to_patron_id or 0, email="parent@example.org")

        await notifications.run_ready_notices(ready_mail_on)

        assert list(_ready_mail(sent_mail)) == [("parent@example.org",)]

    async def test_the_subject_carries_a_count_and_no_title(self, ready_mail_on, ready_for, sent_mail):
        ready_for(name="Ada", email="ada@example.org", title="Dune")

        await notifications.run_ready_notices(ready_mail_on)

        assert [subject for _config, subject, _body, _thread in sent_mail] == ["1 book is ready to collect"]

    async def test_a_mailed_copy_is_stamped_and_not_mailed_again(self, ready_mail_on, ready_for, sent_mail):
        pickup = ready_for(name="Ada", email="ada@example.org", title="Dune")

        assert await notifications.run_ready_notices(ready_mail_on) == 1
        assert await notifications.run_ready_notices(ready_mail_on) == 0

        ready_mail_on.refresh(pickup)
        assert (len(sent_mail), pickup.patron_notified_at is not None) == (1, True)

    async def test_a_failed_mail_leaves_the_copy_to_be_tried_again(
        self, ready_mail_on, ready_for, monkeypatch
    ):
        pickup = ready_for(name="Ada", email="ada@example.org", title="Dune")
        _mail_to(monkeypatch, failing=("ada@example.org",))

        assert await notifications.run_ready_notices(ready_mail_on) == 0

        ready_mail_on.refresh(pickup)
        assert pickup.patron_notified_at is None

    async def test_a_refused_address_goes_on_to_the_next_patron(self, ready_mail_on, ready_for, monkeypatch):
        ready_for(name="Ada", email="ada@example.org", title="Dune")
        ready_for(name="Bo", email="bo@example.org", title="Emma")
        refused = smtplib.SMTPRecipientsRefused({"ada@example.org": (550, b"no")})
        attempts = _mail_to(monkeypatch, failing=("ada@example.org",), error=refused)

        assert await notifications.run_ready_notices(ready_mail_on) == 1
        assert attempts == [("ada@example.org",), ("bo@example.org",)]

    async def test_a_server_that_cannot_be_reached_is_tried_once_not_once_per_patron(
        self, ready_mail_on, ready_for, monkeypatch
    ):
        ready_for(name="Ada", email="ada@example.org", title="Dune")
        ready_for(name="Bo", email="bo@example.org", title="Emma")
        attempts = _mail_to(monkeypatch, failing=("ada@example.org", "bo@example.org"))

        await notifications.run_ready_notices(ready_mail_on)

        assert attempts == [("ada@example.org",)]

    async def test_nothing_is_mailed_while_its_switch_is_off_though_the_overdue_notice_is_on(
        self, patron_mail_on, ready_for, sent_mail
    ):
        """Owner, Q250: the pickup mails have their own switch."""
        ready_for(name="Ada", email="ada@example.org", title="Dune")

        assert await notifications.run_ready_notices(patron_mail_on) == 0
        assert sent_mail == []

    async def test_a_pickup_deleted_during_the_send_leaves_the_others_stamped(
        self, ready_mail_on, ready_for, monkeypatch
    ):
        """An ORM flush of the stamp raises `StaleDataError` on the vanished row
        and loses every stamp, so the next run mails the whole batch again."""
        gone = ready_for(name="Ada", email="ada@example.org", title="Dune").id
        kept = ready_for(name="Bo", email="bo@example.org", title="Emma")

        def send(config, subject, body):
            if config.recipients == ("bo@example.org",):
                with SessionLocal() as other:
                    other.query(Pickup).filter(Pickup.id == gone).delete()
                    other.commit()

        monkeypatch.setattr(mailer, "send", send)

        await notifications.run_ready_notices(ready_mail_on)

        ready_mail_on.expire_all()
        assert ready_mail_on.get(Pickup, kept.id).patron_notified_at is not None

    async def test_a_patron_with_no_usable_address_is_skipped_and_the_next_is_mailed(
        self, ready_mail_on, ready_for, sent_mail
    ):
        ready_for(name="Ada", email="not an address", title="Dune")
        ready_for(name="Bo", email="bo@example.org", title="Emma")

        assert await notifications.run_ready_notices(ready_mail_on) == 1
        assert set(_ready_mail(sent_mail)) == {("bo@example.org",)}


class TestTheReadyNoticeSelection:
    def test_only_a_copy_on_the_counter_for_a_patron_is_selected(self, db, ready_for, admin, member):
        held = ready_for(name="Ada", email="ada@example.org", title="Dune")
        book = Book(title="Emma", added_by_user_id=admin["user"]["id"])
        db.add(book)
        db.flush()
        a_pickup(db, book.id, PickupState.READY, user_id=member["user"]["id"])
        for state in (PickupState.REQUESTED, PickupState.FETCHING):
            ready_for(name=f"To fetch {state}", email="x@example.org", title="Emma").state = state
        db.commit()

        assert [pickup.id for pickup in notifications.ready_for_patrons(db, now())] == [held.id]

    def test_a_copy_past_its_date_is_not_selected_before_its_lapse_is_stored(self, db, ready_for):
        """Telling a patron to collect a copy already back on its shelf sends them to an empty counter."""
        ready_for(name="Ada", email="ada@example.org", title="Dune", expires_at=a_minute_ago())

        assert notifications.ready_for_patrons(db, now()) == []

    def test_a_trashed_copy_is_not_selected(self, db, ready_for):
        pickup = ready_for(name="Ada", email="ada@example.org", title="Dune")
        pickup.book.deleted_at = now()
        db.commit()

        assert notifications.ready_for_patrons(db, now()) == []

    def test_a_patron_who_declined_pickup_mail_is_selected_again_once_they_take_it(self, db, ready_for):
        held = ready_for(name="Ada", email="ada@example.org", title="Dune")
        patron = db.get(Patron, held.loaned_to_patron_id)
        patron.wants_pickup_mail = False
        db.commit()
        declined = notifications.ready_for_patrons(db, now())

        patron.wants_pickup_mail = True
        db.commit()

        assert (declined, [pickup.id for pickup in notifications.ready_for_patrons(db, now())]) == (
            [],
            [held.id],
        )


class TestTheLastDayToCollect:
    def test_a_copy_lapsing_at_midnight_names_the_day_before_it(self):
        """`ready_until` without opening hours lapses at the start of the next day."""
        midnight = datetime(2026, 12, 9, 0, 0)

        assert notifications._last_day(midnight, UTC).isoformat() == "2026-12-08"

    def test_a_copy_lapsing_at_closing_time_names_that_day_where_the_library_is(self):
        # 18:00 in Berlin on 8 December is 17:00 UTC.
        closing = datetime(2026, 12, 8, 17, 0)

        assert notifications._last_day(closing, ZoneInfo("Europe/Berlin")).isoformat() == "2026-12-08"


async def test_a_tick_beats_for_the_ready_notice(db, monkeypatch):
    await _ticks(monkeypatch)
    db.expire_all()
    assert settings_store.heartbeats(db)[Ticker.PICKUP_READY].ok is True


# ── The lapsing notice (ticket 845 phase 2) ───────────────────────────────────


@pytest.fixture
def told_ready(db, ready_for):
    """A copy for a new patron, told ready two days ago, lapsing in `hours` unless told otherwise."""

    def _told(*, name: str = "Ada", title: str = "Dune", hours: int = 12) -> Pickup:
        pickup = ready_for(
            name=name,
            email=f"{name.lower()}@example.org",
            title=title,
            expires_at=now() + timedelta(hours=hours),
        )
        pickup.patron_notified_at = now() - timedelta(days=2)
        db.commit()
        return pickup

    return _told


class TestTheLapsingNotice:
    async def test_a_copy_told_ready_is_reminded_the_day_before_it_lapses(
        self, ready_mail_on, told_ready, sent_mail
    ):
        told_ready(title="Dune")

        assert await notifications.run_lapsing_notices(ready_mail_on) == 1

        [(_config, subject, body, _thread)] = sent_mail
        assert (subject, "Dune: collect by" in body) == (
            "1 book waiting for you goes back on the shelf soon",
            True,
        )

    async def test_a_child_with_an_address_of_their_own_is_reminded_and_not_their_guarantor(
        self, ready_mail_on, told_ready, sent_mail
    ):
        """The reminder names a book held for the child, which the guarantor's view omits (owner, Q405)."""
        pickup = told_ready(name="Kim", title="Dune")
        _answered_for(ready_mail_on, pickup.loaned_to_patron_id or 0, email="parent@example.org")

        await notifications.run_lapsing_notices(ready_mail_on)

        assert list(_ready_mail(sent_mail)) == [("kim@example.org",)]

    async def test_a_reminded_copy_is_stamped_and_not_reminded_again(
        self, ready_mail_on, told_ready, sent_mail
    ):
        pickup = told_ready()

        await notifications.run_lapsing_notices(ready_mail_on)
        assert await notifications.run_lapsing_notices(ready_mail_on) == 0

        ready_mail_on.refresh(pickup)
        assert (len(sent_mail), pickup.lapsing_notified_at is not None) == (1, True)

    async def test_nothing_is_reminded_while_the_pickup_mails_are_off(
        self, patron_mail_on, told_ready, sent_mail
    ):
        """Owner, Q251: the lapsing mail is the pickup mails' second notice, under their switch."""
        told_ready()

        assert await notifications.run_lapsing_notices(patron_mail_on) == 0
        assert sent_mail == []

    async def test_a_ready_mail_sent_inside_the_lead_stands_in_for_the_reminder(
        self, ready_mail_on, ready_for, sent_mail
    ):
        """The ready mail already named the last day; a second mail within the hour repeats it."""
        ready_for(name="Ada", email="ada@example.org", title="Dune", expires_at=now() + timedelta(hours=12))

        await notifications.run_ready_notices(ready_mail_on)

        assert (await notifications.run_lapsing_notices(ready_mail_on), len(sent_mail)) == (0, 1)

    async def test_a_ready_mail_sent_before_the_lead_leaves_the_reminder_to_come(
        self, ready_mail_on, ready_for, sent_mail
    ):
        pickup = ready_for(
            name="Ada", email="ada@example.org", title="Dune", expires_at=now() + timedelta(days=5)
        )

        await notifications.run_ready_notices(ready_mail_on)

        ready_mail_on.refresh(pickup)
        assert (pickup.patron_notified_at is not None, pickup.lapsing_notified_at) == (True, None)


class TestTheLapsingNoticeSelection:
    def test_a_copy_lapsing_past_the_lead_is_not_selected_yet(self, db, told_ready):
        told_ready(hours=36)

        assert notifications.lapsing_for_patrons(db, now(), 1) == []

    def test_a_longer_lead_reaches_a_copy_further_off(self, db, told_ready):
        pickup = told_ready(hours=36)

        assert [row.id for row in notifications.lapsing_for_patrons(db, now(), 2)] == [pickup.id]

    def test_a_copy_never_told_ready_is_not_selected(self, db, ready_for):
        """A reminder about a copy the patron never heard was ready reads as the first notice."""
        ready_for(name="Ada", email="ada@example.org", title="Dune", expires_at=now() + timedelta(hours=12))

        assert notifications.lapsing_for_patrons(db, now(), 1) == []

    def test_a_copy_for_a_patron_who_declined_pickup_mail_is_not_selected(self, db, told_ready):
        pickup = told_ready()
        db.get(Patron, pickup.loaned_to_patron_id).wants_pickup_mail = False
        db.commit()

        assert notifications.lapsing_for_patrons(db, now(), 1) == []

    def test_a_copy_past_its_date_is_not_selected(self, db, told_ready):
        pickup = told_ready()
        pickup.expires_at = a_minute_ago()
        db.commit()

        assert notifications.lapsing_for_patrons(db, now(), 1) == []

    def test_the_lead_is_read_from_the_library_setting(self, db):
        settings_store.set_value(db, SettingKey.PICKUP_LAPSING_LEAD_DAYS, "4")

        assert notifications.lapsing_lead_days(db) == 4


async def test_a_tick_beats_for_the_lapsing_and_the_due_soon_notices(db, monkeypatch):
    await _ticks(monkeypatch)
    db.expire_all()
    beats = settings_store.heartbeats(db)
    assert (beats[Ticker.PICKUP_LAPSING].ok, beats[Ticker.DUE_SOON].ok) == (True, True)


# ── The due soon notice (ticket 845 phase 3) ──────────────────────────────────


@pytest.fixture
def due_soon_on(db):
    """The due soon notice on, over a mail server, with every other notice left off."""
    settings_store.set_value(db, SettingKey.DUE_SOON_PATRON_MAIL_ENABLED, "true")
    settings_store.set_value(db, SettingKey.MAIL_SERVER, "smtp.example.org")
    settings_store.set_value(db, SettingKey.MAIL_DEFAULT_SENDER, "library@example.org")
    return db


class TestTheDueSoonNotice:
    async def test_each_patron_is_mailed_their_own_loans_falling_due(
        self, due_soon_on, lend_to_patron, sent_mail
    ):
        lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=-2)
        lend_to_patron(name="Bo", email="bo@example.org", title="Emma", days_late=-2)

        assert await notifications.run_due_soon_notices(due_soon_on) == 2

        ada = _ready_mail(sent_mail)[("ada@example.org",)]
        assert ("Dune: due" in ada, "Emma" in ada) == (True, False)

    async def test_a_childs_loan_falling_due_goes_to_their_guarantor_though_the_child_has_an_address(
        self, due_soon_on, lend_to_patron, sent_mail
    ):
        """Only a pickup goes to the child's own address (owner, Q405); the guarantor answers for loans."""
        loan = lend_to_patron(name="Kim", email="kim@example.org", title="Dune", days_late=-2)
        _guaranteed_by(due_soon_on, loan, email="parent@example.org")

        await notifications.run_due_soon_notices(due_soon_on)

        assert list(_ready_mail(sent_mail)) == [("parent@example.org",)]

    async def test_the_subject_carries_a_count_and_no_title(self, due_soon_on, lend_to_patron, sent_mail):
        lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=-2)

        await notifications.run_due_soon_notices(due_soon_on)

        assert [subject for _config, subject, _body, _thread in sent_mail] == ["1 book is due back soon"]

    async def test_a_told_loan_is_stamped_and_not_mailed_again(self, due_soon_on, lend_to_patron, sent_mail):
        loan = lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=-2)

        await notifications.run_due_soon_notices(due_soon_on)
        assert await notifications.run_due_soon_notices(due_soon_on) == 0

        due_soon_on.refresh(loan)
        assert (len(sent_mail), loan.due_soon_notified_at is not None) == (1, True)

    async def test_a_patron_who_declined_due_soon_mail_is_passed_over(
        self, due_soon_on, lend_to_patron, sent_mail
    ):
        declined = lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=-2)
        lend_to_patron(name="Bo", email="bo@example.org", title="Emma", days_late=-2)
        due_soon_on.get(Patron, declined.loaned_to_patron_id).wants_due_soon_mail = False
        due_soon_on.commit()

        assert await notifications.run_due_soon_notices(due_soon_on) == 1

        due_soon_on.refresh(declined)
        assert (set(_ready_mail(sent_mail)), declined.due_soon_notified_at) == ({("bo@example.org",)}, None)

    async def test_a_failed_mail_leaves_the_loan_to_be_tried_again(
        self, due_soon_on, lend_to_patron, monkeypatch
    ):
        loan = lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=-2)
        _mail_to(monkeypatch, failing=("ada@example.org",))

        assert await notifications.run_due_soon_notices(due_soon_on) == 0

        due_soon_on.refresh(loan)
        assert loan.due_soon_notified_at is None

    async def test_nothing_is_mailed_while_its_switch_is_off_though_the_overdue_notice_is_on(
        self, patron_mail_on, lend_to_patron, sent_mail
    ):
        """Owner, Q252: the due soon mail has its own switch, off by default."""
        lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=-2)

        assert await notifications.run_due_soon_notices(patron_mail_on) == 0
        assert sent_mail == []


class TestTheDueSoonNoticeSelection:
    def test_a_loan_falling_due_within_the_days_is_selected(self, db, lend_to_patron):
        loan = lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=-2)

        assert [row.id for row in notifications.due_soon_for_patrons(db, now(), 3)] == [loan.id]

    def test_a_loan_falling_due_later_is_not_selected_yet(self, db, lend_to_patron):
        lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=-5)

        assert notifications.due_soon_for_patrons(db, now(), 3) == []

    def test_an_overdue_loan_is_left_to_the_overdue_notice(self, db, lend_to_patron):
        lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=1)

        assert notifications.due_soon_for_patrons(db, now(), 3) == []

    def test_a_reading_room_loan_is_never_selected(self, db, lend_to_patron):
        """Owner, Q252: a reading room loan is for the day, and the desk sees it at closing."""
        loan = lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=-1)
        loan.in_building = True
        db.commit()

        assert notifications.due_soon_for_patrons(db, now(), 3) == []

    def test_a_returned_loan_is_not_selected(self, db, lend_to_patron):
        loan = lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=-2)
        loan.returned_at = now()
        db.commit()

        assert notifications.due_soon_for_patrons(db, now(), 3) == []

    def test_a_loan_claimed_returned_is_not_selected(self, db, lend_to_patron):
        loan = lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=-2)
        loan.claimed_returned_at = now()
        loan.claimed_by_user_id = loan.loaned_by_user_id
        db.commit()

        assert notifications.due_soon_for_patrons(db, now(), 3) == []

    def test_a_loan_on_a_trashed_book_is_not_selected(self, db, lend_to_patron):
        loan = lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=-2)
        loan.book.deleted_at = now()
        db.commit()

        assert notifications.due_soon_for_patrons(db, now(), 3) == []

    def test_a_loan_renewed_since_it_was_told_is_selected_again(self, db, lend_to_patron):
        """The renewal moved the date, so the patron is told the new one."""
        loan = lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=-2)
        loan.due_soon_notified_at = now() - timedelta(days=10)
        loan.renewed_at = now() - timedelta(days=5)
        db.commit()

        assert [row.id for row in notifications.due_soon_for_patrons(db, now(), 3)] == [loan.id]

    def test_a_loan_told_since_its_last_renewal_is_not_selected(self, db, lend_to_patron):
        loan = lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=-2)
        loan.renewed_at = now() - timedelta(days=10)
        loan.due_soon_notified_at = now() - timedelta(days=5)
        db.commit()

        assert notifications.due_soon_for_patrons(db, now(), 3) == []

    def test_the_days_are_read_from_the_library_setting(self, db):
        settings_store.set_value(db, SettingKey.DUE_SOON_DAYS, "5")

        assert notifications.due_soon_days(db) == 5


# ── The patron notices in the library's language (ticket 845) ─────────────────


class TestEachPatronNoticeIsRecordedLikeTheOverdueNotice:
    """Ticket 845 phase 4, owner Q253: a health row and a tally per patron notice."""

    @staticmethod
    def _row(db, sender: OverdueSender) -> dict:
        return next(entry for entry in notifications.health(db, now()) if entry["sender"] is sender)

    async def test_a_delivered_ready_notice_counts_one_notice_sent_under_its_sender(
        self, ready_mail_on, ready_for, sent_mail
    ):
        ready_for(name="Ada", email="ada@example.org", title="Dune")

        await notifications.run_ready_notices(ready_mail_on)

        assert TestEachNoticeIsCounted._counted(ready_mail_on) == [("notice_sent", "pickup_ready", 1)]

    async def test_a_failed_due_soon_notice_counts_one_notice_failed_under_its_sender(
        self, due_soon_on, lend_to_patron, monkeypatch
    ):
        lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=-2)
        _mail_to(monkeypatch, failing=("ada@example.org",))

        await notifications.run_due_soon_notices(due_soon_on)

        assert TestEachNoticeIsCounted._counted(due_soon_on) == [("notice_failed", "due_soon", 1)]

    async def test_a_delivered_lapsing_notice_reads_as_working_in_its_health_row(
        self, ready_mail_on, told_ready, sent_mail
    ):
        told_ready()

        await notifications.run_lapsing_notices(ready_mail_on)

        row = self._row(ready_mail_on, OverdueSender.PICKUP_LAPSING)
        assert (row["sent"], row["last_run_at"] is not None) == (True, True)

    async def test_an_unreachable_server_is_recorded_against_the_notice_that_tried_it(
        self, due_soon_on, lend_to_patron, monkeypatch
    ):
        lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=-2)
        _mail_to(monkeypatch, failing=("ada@example.org",))

        await notifications.run_due_soon_notices(due_soon_on)

        row = self._row(due_soon_on, OverdueSender.DUE_SOON)
        assert (row["reason"], row["failures"]) == (OverdueNotifyReason.UNREACHABLE, 1)

    async def test_a_patron_with_no_usable_address_breaks_the_ready_row_at_once(
        self, ready_mail_on, ready_for, sent_mail
    ):
        """As the overdue notice reports one: a configuration fault an admin can fix."""
        ready_for(name="Ada", email="not an address", title="Dune")

        await notifications.run_ready_notices(ready_mail_on)

        row = self._row(ready_mail_on, OverdueSender.PICKUP_READY)
        assert (row["reason"], row["broken"]) == (OverdueNotifyReason.NO_ADDRESS, True)

    async def test_a_run_with_nothing_to_send_leaves_the_record_alone(self, ready_mail_on):
        await notifications.run_ready_notices(ready_mail_on)

        assert self._row(ready_mail_on, OverdueSender.PICKUP_READY)["last_run_at"] is None

    async def test_a_no_address_row_clears_once_its_pickup_leaves_the_selection(
        self, ready_mail_on, ready_for, sent_mail
    ):
        """The unaddressed patron's copy lapses; nothing else names the row fixed."""
        pickup = ready_for(name="Ada", email="not an address", title="Dune")
        await notifications.run_ready_notices(ready_mail_on)
        ready_mail_on.delete(pickup)
        ready_mail_on.commit()

        await notifications.run_ready_notices(ready_mail_on)

        assert self._row(ready_mail_on, OverdueSender.PICKUP_READY)["sent"] is None

    async def test_an_unreachable_server_stays_recorded_through_a_run_with_nothing_to_send(
        self, due_soon_on, lend_to_patron, monkeypatch
    ):
        loan = lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=-2)
        _mail_to(monkeypatch, failing=("ada@example.org",))
        await notifications.run_due_soon_notices(due_soon_on)
        due_soon_on.delete(loan)
        due_soon_on.commit()

        await notifications.run_due_soon_notices(due_soon_on)

        assert self._row(due_soon_on, OverdueSender.DUE_SOON)["reason"] == OverdueNotifyReason.UNREACHABLE

    def test_the_pickup_switch_owns_the_ready_and_the_lapsing_record(self):
        assert notifications.senders_for(SettingKey.PICKUP_PATRON_MAIL_ENABLED) == (
            OverdueSender.PICKUP_READY,
            OverdueSender.PICKUP_LAPSING,
        )

    def test_no_patron_notice_is_ever_a_channel_of_the_digest(self, ready_mail_on, due_soon_on):
        """Handed to `run_digest`, one would be sent the household's overdue digest."""
        assert set(notifications._enabled(ready_mail_on)) & notifications._NOTICES == set()


class TestThePatronNoticesInGerman:
    """Each notice in German, read whole, since the catalogue tests check keys and placeholders only."""

    async def test_the_ready_notice_is_written_in_german(self, ready_mail_on, ready_for, sent_mail):
        settings_store.set_value(ready_mail_on, SettingKey.DEFAULT_LOCALE, "de")
        ready_for(name="Ada", email="ada@example.org", title="Dune", expires_at=datetime(2030, 12, 9, 12))

        await notifications.run_ready_notices(ready_mail_on)

        [(_config, subject, body, _thread)] = sent_mail
        assert (subject, body.splitlines()) == (
            "1 Buch liegt zur Abholung bereit",
            [
                "Guten Tag Ada,",
                "",
                "Die Bibliothek hat dieses Buch zur Abholung zurückgelegt:",
                "",
                "Dune: abholbar bis 9. Dezember 2030",
                "",
                "Bitte das Buch an der Ausleihe abholen. Nach diesem Tag geht es zurück ins Regal.",
            ],
        )

    async def test_the_lapsing_notice_is_written_in_german(self, ready_mail_on, told_ready, sent_mail):
        settings_store.set_value(ready_mail_on, SettingKey.DEFAULT_LOCALE, "de")
        told_ready(title="Dune")

        await notifications.run_lapsing_notices(ready_mail_on)

        [(_config, subject, body, _thread)] = sent_mail
        lines = body.splitlines()
        assert (subject, lines[2], lines[-1]) == (
            "1 zurückgelegtes Buch geht bald zurück ins Regal",
            "Zur Erinnerung: Dieses zurückgelegte Buch wurde noch nicht abgeholt:",
            "Bitte das Buch bis zu diesem Tag an der Ausleihe abholen, sonst geht es zurück ins Regal.",
        )

    async def test_the_due_soon_notice_is_written_in_german(self, due_soon_on, lend_to_patron, sent_mail):
        settings_store.set_value(due_soon_on, SettingKey.DEFAULT_LOCALE, "de")
        loan = lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=-2)
        loan.due_at = datetime.combine(now().date() + timedelta(days=2), datetime.min.time()) + timedelta(
            hours=12
        )
        due_soon_on.commit()

        await notifications.run_due_soon_notices(due_soon_on)

        [(_config, subject, body, _thread)] = sent_mail
        lines = body.splitlines()
        due = mail_text.long_date(mail_text.Voice(Locale.DE), loan.due_at.date())
        assert (subject, lines[2], lines[4], lines[-1]) == (
            "1 Buch ist bald fällig",
            "Zur Erinnerung: Dieses ausgeliehene Buch ist bald fällig:",
            f"Dune: fällig am {due}",
            "Bitte das Buch bis dahin zurückbringen oder die Bibliothek um eine Verlängerung bitten.",
        )


class TestTheSendWritesWhatThePreviewShows:
    """The overdue mails send the text of the functions the admin's preview calls."""

    @pytest.fixture
    def late_subject(self, db):
        db.add(
            MailTextOverride(
                locale="en",
                key="overdue.subject.one",
                text="{count} book is late",
                shipped=mail_text.ENGLISH["overdue.subject.one"],
                updated_at=datetime(2026, 12, 5),
            )
        )
        db.commit()

    @pytest.mark.asyncio
    async def test_the_staff_digest_mail_is_the_previews_text(self, mail_on, lend, late_subject, sent_mail):
        loan = lend()
        at = now()

        await notifications._run_digest(mail_on, at)

        [(_config, subject, body, _thread)] = sent_mail
        digest = notifications.build_digest([loan], at)
        assert (subject, body) == notifications.digest_mail_text(mail_text.voice(mail_on), digest)

    @pytest.mark.asyncio
    async def test_the_patron_notice_is_the_previews_text(
        self, patron_mail_on, lend_to_patron, late_subject, sent_mail
    ):
        loan = lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        at = now()

        await notifications._run_digest(patron_mail_on, at)

        [(_config, subject, body, _thread)] = sent_mail
        digest = notifications._patron_digest(patron_mail_on, [loan], at)
        assert (subject, body) == notifications.patron_mail_text(mail_text.voice(patron_mail_on), digest)


@pytest.fixture
def inbox_line_on(db):
    """Library mode, with the digest's inbox line asked for (owner, Q247)."""
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
    settings_store.set_value(db, SettingKey.DIGEST_INBOX_LINE_ENABLED, "true")
    return db


@pytest.fixture
def at_the_desk(db, admin):
    """`to_fetch` pickups to fetch and `to_fill` titles with a new copy in for a waiting hold."""
    from enums import HoldSource
    from models import Hold

    owner = admin["user"]["id"]

    def _at_the_desk(*, to_fetch=0, to_fill=0, private=False):
        for _ in range(to_fetch):
            book = Book(title="Asked for", is_private=private, added_by_user_id=owner)
            db.add(book)
            db.commit()
            a_pickup(db, book.id)
        for _ in range(to_fill):
            out = Book(title="Waited for", added_by_user_id=owner)
            db.add(out)
            db.flush()
            db.add(Loan(book_id=out.id, loaned_to_name="Ann", loaned_by_user_id=owner))
            patron = Patron(card_number=f"Q{db.query(Patron).count()}", surname="Lee")
            db.add(patron)
            db.flush()
            db.add(
                Hold(
                    instance_id=out.instance_id, patron_id=patron.id, source=HoldSource.DESK, placed_at=now()
                )
            )
            db.add(Book(instance_id=out.instance_id, added_by_user_id=owner))
            db.commit()

    return _at_the_desk


class TestTheInboxLine:
    """One line in the overdue digest naming the desk's two counts (owner, Q247)."""

    async def test_the_digest_mail_says_how_many_are_to_fetch_and_to_fill(
        self, inbox_line_on, mail_on, lend, at_the_desk, sent_mail
    ):
        lend()
        at_the_desk(to_fetch=2, to_fill=1)
        await notifications.run_digest(inbox_line_on)
        [(_config, _subject, body, _thread)] = sent_mail
        assert body.splitlines()[:3] == ["1 overdue book.", "", "At the desk: 2 to fetch, 1 to fill."]

    async def test_the_webhook_carries_the_two_counts(self, inbox_line_on, configured, lend, at_the_desk):
        lend()
        at_the_desk(to_fill=1)
        with respx.mock as mock:
            route = mock.post(HOOK).mock(return_value=httpx.Response(200))
            await notifications.run_digest(configured)
        assert json.loads(route.calls[0].request.content)["inbox"] == {"to_fetch": 0, "to_fill": 1}

    async def test_the_line_is_left_out_while_the_setting_is_off(
        self, db, mail_on, lend, at_the_desk, sent_mail
    ):
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        lend()
        at_the_desk(to_fetch=1, to_fill=1)
        await notifications.run_digest(db)
        assert "At the desk" not in sent_mail[0][2]

    async def test_the_line_is_left_out_in_a_household(
        self, inbox_line_on, mail_on, lend, at_the_desk, sent_mail
    ):
        settings_store.set_value(inbox_line_on, SettingKey.LIBRARY_MODE, "false")
        lend()
        at_the_desk(to_fetch=1)
        await notifications.run_digest(inbox_line_on)
        assert "At the desk" not in sent_mail[0][2]

    async def test_the_line_is_left_out_while_both_counts_are_zero(
        self, inbox_line_on, mail_on, lend, sent_mail
    ):
        lend()
        await notifications.run_digest(inbox_line_on)
        assert "At the desk" not in sent_mail[0][2]

    async def test_a_pickup_of_a_private_book_is_not_counted(
        self, inbox_line_on, mail_on, lend, at_the_desk, sent_mail
    ):
        """The digest goes to a channel, so it counts over the public shelf as its loans are chosen."""
        lend()
        at_the_desk(to_fetch=1, private=True)
        await notifications.run_digest(inbox_line_on)
        assert "At the desk" not in sent_mail[0][2]

    async def test_the_line_alone_sends_no_digest(self, inbox_line_on, mail_on, at_the_desk, sent_mail):
        at_the_desk(to_fetch=1)
        await notifications.run_digest(inbox_line_on)
        assert sent_mail == []


class TestTheInboxLineIsCheap:
    def test_the_counts_take_as_many_statements_for_many_as_for_one(self, inbox_line_on, at_the_desk):
        from sqlalchemy import event

        def statements() -> int:
            seen: list[str] = []

            def record(_conn, _cursor, statement, *_rest):
                seen.append(statement)

            event.listen(engine, "before_cursor_execute", record)
            try:
                notifications._inbox(inbox_line_on, now())
            finally:
                event.remove(engine, "before_cursor_execute", record)
            return len(seen)

        at_the_desk(to_fetch=1, to_fill=1)
        one = statements()
        at_the_desk(to_fetch=3, to_fill=3)
        assert statements() == one


class TestTheInboxLineIsWritten:
    @pytest.mark.parametrize(
        ("locale", "line"),
        [
            (Locale.EN, "At the desk: 3 to fetch, 0 to fill."),
            (Locale.DE, "An der Ausleihtheke: 3 zu holen, 0 zu bedienen."),
        ],
    )
    def test_in_the_librarys_language(self, locale, line):
        digest = {"count": 0, "loans": [], "inbox": {"to_fetch": 3, "to_fill": 0}}
        assert line in notifications.render_text(digest, voice=mail_text.Voice(locale))

    def test_telegrams_ceiling_drops_a_loan_before_the_line(self):
        entry = {"title": "T" * 200, "borrower": "Kim", "days_overdue": 2, "in_building": False}
        digest = {"count": 3, "loans": [entry] * 3, "inbox": {"to_fetch": 1, "to_fill": 2}}
        text = _in_english(digest, limit=300)
        assert "At the desk: 1 to fetch, 2 to fill." in text
        assert "more." in text


class TestTheDeskLineAlone:
    """The desk's counts sent by themselves on the hourly tick when they change (owner, Q287)."""

    async def test_the_hourly_tick_sends_the_line_while_nothing_is_overdue(
        self, inbox_line_on, mail_on, at_the_desk, sent_mail
    ):
        at_the_desk(to_fetch=2, to_fill=1)
        assert await notifications._digest_once()
        [(_config, subject, body, _thread)] = sent_mail
        assert (subject, body) == ("2 to fetch, 1 to fill", "At the desk: 2 to fetch, 1 to fill.")

    async def test_nothing_is_sent_while_the_setting_is_off(self, db, mail_on, at_the_desk, sent_mail):
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        at_the_desk(to_fetch=1)
        await notifications.run_desk_line(db)
        assert sent_mail == []

    async def test_nothing_is_sent_while_both_counts_are_zero(self, inbox_line_on, mail_on, sent_mail):
        await notifications.run_desk_line(inbox_line_on)
        assert sent_mail == []

    async def test_unchanged_counts_are_not_sent_again(self, inbox_line_on, mail_on, at_the_desk, sent_mail):
        at_the_desk(to_fetch=1)
        await notifications.run_desk_line(inbox_line_on)
        await notifications.run_desk_line(inbox_line_on)
        assert len(sent_mail) == 1

    async def test_changed_counts_are_sent_again(self, inbox_line_on, mail_on, at_the_desk, sent_mail):
        at_the_desk(to_fetch=1)
        await notifications.run_desk_line(inbox_line_on)
        at_the_desk(to_fill=1)
        await notifications.run_desk_line(inbox_line_on)
        assert [body for _config, _subject, body, _thread in sent_mail] == [
            "At the desk: 1 to fetch, 0 to fill.",
            "At the desk: 1 to fetch, 1 to fill.",
        ]

    async def test_counts_back_from_zero_are_news_though_they_match_the_last_sent(
        self, inbox_line_on, mail_on, at_the_desk, sent_mail
    ):
        at_the_desk(to_fetch=1)
        await notifications.run_desk_line(inbox_line_on)
        inbox_line_on.query(Pickup).delete()
        inbox_line_on.commit()
        await notifications.run_desk_line(inbox_line_on)
        at_the_desk(to_fetch=1)
        await notifications.run_desk_line(inbox_line_on)
        assert len(sent_mail) == 2

    async def test_a_tick_whose_digest_carries_the_line_sends_it_once(
        self, inbox_line_on, mail_on, lend, at_the_desk, sent_mail
    ):
        lend()
        at_the_desk(to_fetch=1)
        assert await notifications._digest_once()
        assert [subject for _config, subject, _body, _thread in sent_mail] == ["1 overdue book"]
        assert "At the desk: 1 to fetch, 0 to fill." in sent_mail[0][2]

    async def test_a_failed_send_is_retried_on_the_next_tick(
        self, inbox_line_on, mail_on, at_the_desk, monkeypatch
    ):
        bodies: list[str] = []

        def refuse_once(config, subject, body):
            bodies.append(body)
            if len(bodies) == 1:
                raise smtplib.SMTPServerDisconnected("gone")

        monkeypatch.setattr(mailer, "send", refuse_once)
        at_the_desk(to_fetch=1)
        await notifications.run_desk_line(inbox_line_on)
        await notifications.run_desk_line(inbox_line_on)
        await notifications.run_desk_line(inbox_line_on)
        assert len(bodies) == 2

    async def test_the_webhook_is_told_the_counts_under_their_own_event(
        self, inbox_line_on, configured, at_the_desk
    ):
        at_the_desk(to_fill=1)
        with respx.mock as mock:
            route = mock.post(HOOK).mock(return_value=httpx.Response(200))
            await notifications.run_desk_line(configured)
        payload = json.loads(route.calls[0].request.content)
        assert (payload["event"], payload["inbox"]) == ("desk_counts", {"to_fetch": 0, "to_fill": 1})


class TestThePrintOutageLine:
    """Ticket 825, Q123: the staff channels hear once per outage, with a count alone."""

    AT = datetime(2026, 12, 1, 9, 0)

    @pytest.fixture
    def told(self, monkeypatch) -> list[dict]:
        """What `tell_staff` was handed; a channel takes the line unless `self.refused` says not."""
        said: list[dict] = []
        self.refused = False

        async def tell_staff(_db, _subject, _text, *, event, data) -> bool:
            if self.refused:
                return False
            said.append({"event": event, "data": dict(data)})
            return True

        monkeypatch.setattr(notifications, "tell_staff", tell_staff)
        return said

    async def _stranded(self, db, minutes: int, count: int = 1) -> None:
        await notifications.run_print_outage_line(db, self.AT + timedelta(minutes=minutes), count)

    async def test_the_channels_hear_once_after_a_quarter_hour_with_the_count_alone(self, db, told):
        for minutes in (0, 14, 15, 16, 60):
            await self._stranded(db, minutes, count=3)
        assert told == [{"event": "print_outage", "data": {"waiting": 3}}]

    async def test_fourteen_minutes_into_an_outage_nobody_has_heard(self, db, told):
        for minutes in (0, 14):
            await self._stranded(db, minutes)
        assert told == []

    async def test_the_mail_says_how_many_things_wait(self, db, mail_on, sent_mail):
        for minutes in (0, 15):
            await self._stranded(db, minutes, count=3)
        [(_config, subject, body, _thread)] = sent_mail
        assert (subject, "3 things to print have waited" in body) == (
            "Print jobs waiting, no printer online",
            True,
        )

    async def test_a_channel_that_failed_does_not_send_the_line_again_where_another_took_it(
        self, configured, mail_on, monkeypatch
    ):
        def refuse(_config, _subject, _body):
            raise smtplib.SMTPServerDisconnected("gone")

        monkeypatch.setattr(mailer, "send", refuse)
        with respx.mock as mock:
            route = mock.post(HOOK).mock(return_value=httpx.Response(200))
            for minutes in (0, 15, 16):
                await self._stranded(configured, minutes, count=2)
        payload = json.loads(route.calls[0].request.content)
        assert (route.call_count, payload["event"], payload["waiting"]) == (1, "print_outage", 2)

    async def test_an_outage_ended_and_begun_again_is_told_again(self, db, told):
        for minutes, count in ((0, 1), (15, 1), (16, 0), (20, 1), (35, 1)):
            await self._stranded(db, minutes, count)
        assert len(told) == 2

    async def test_a_line_no_channel_took_is_tried_again_on_the_next_tick(self, db, told):
        await self._stranded(db, 0)
        self.refused = True
        await self._stranded(db, 15)
        self.refused = False
        await self._stranded(db, 16)
        assert len(told) == 1

    async def test_a_send_that_raised_after_the_claim_is_sent_on_the_next_tick(self, db, told, monkeypatch):
        real = notifications.print_outage_text

        def broken(_voice, _stranded):
            raise RuntimeError("the text broke")

        await self._stranded(db, 0)
        monkeypatch.setattr(notifications, "print_outage_text", broken)
        with pytest.raises(RuntimeError, match="the text broke"):
            await self._stranded(db, 15)
        monkeypatch.setattr(notifications, "print_outage_text", real)
        await self._stranded(db, 16)
        await self._stranded(db, 17)
        assert len(told) == 1

    async def test_a_send_cancelled_after_the_claim_is_sent_on_the_next_tick(self, db, monkeypatch):
        """A container stopping on the tick cancels the send while it is parked."""
        said: list[int] = []
        parked = asyncio.Event()

        async def tell_staff(_db, _subject, _text, *, event, data) -> bool:
            if not parked.is_set():
                parked.set()
                await asyncio.Event().wait()
            said.append(data["waiting"])
            return True

        monkeypatch.setattr(notifications, "tell_staff", tell_staff)
        await self._stranded(db, 0)
        send = asyncio.create_task(self._stranded(db, 15))
        await parked.wait()
        send.cancel()
        with pytest.raises(asyncio.CancelledError):
            await send
        await self._stranded(db, 16)
        await self._stranded(db, 17)
        assert said == [1]

    async def test_two_callers_at_once_send_the_line_once(self, db, monkeypatch):
        """The ticker and the circulation prune both run the line on the loop:
        one landing while the other's send is in flight must not send again."""
        said: list[int] = []
        delivered = asyncio.Event()

        async def tell_staff(_db, _subject, _text, *, event, data) -> bool:
            said.append(data["waiting"])
            if len(said) == 1:
                await delivered.wait()
            return True

        monkeypatch.setattr(notifications, "tell_staff", tell_staff)
        await self._stranded(db, 0)
        at = self.AT + timedelta(minutes=15)
        first = asyncio.create_task(notifications.run_print_outage_line(db, at, 1))
        for _ in range(100):
            if said:
                break
            await asyncio.sleep(0)
        with SessionLocal() as other:
            await notifications.run_print_outage_line(other, at, 1)
        delivered.set()
        await first

        assert said == [1]


class TestThePrintTicker:
    async def test_a_failed_pass_is_logged_and_the_next_pass_runs(self, db, monkeypatch):
        """A raise would end the task silently for the life of the container."""
        passes: list[str] = []

        def release(_db, _at) -> None:
            passes.append("release")
            if passes.count("release") == 1:
                raise RuntimeError("the release broke")
            if passes.count("release") == 3:
                raise asyncio.CancelledError

        def stranded(_db, _at) -> int:
            passes.append("stranded")
            return 0

        monkeypatch.setattr(notifications, "PRINT_TICK_SECONDS", 0)
        with rendered_records() as records, pytest.raises(asyncio.CancelledError):
            await notifications.print_ticker(release, stranded)

        assert passes == ["release", "release", "stranded", "release"]
        assert sum(record.get("event") == "print_ticker.failed" for record in records) == 1


# ── The expiry notice (ticket 877) ────────────────────────────────────────────


@pytest.fixture
def expiry_on(db):
    """The expiry notice on, over a mail server, with every other notice left off."""
    settings_store.set_value(db, SettingKey.EXPIRY_PATRON_MAIL_ENABLED, "true")
    settings_store.set_value(db, SettingKey.MAIL_SERVER, "smtp.example.org")
    settings_store.set_value(db, SettingKey.MAIL_DEFAULT_SENDER, "library@example.org")
    return db


@pytest.fixture
def ending_in(db):
    """A new patron whose registration ends this many days from today, in UTC."""

    def _patron(days: int | None, *, name: str = "Ada", email: str | None = "ada@example.org") -> Patron:
        ends = None if days is None else now().date() + timedelta(days=days)
        patron = Patron(card_number=f"C-{name}", surname=name, email=email, expires_on=ends)
        db.add(patron)
        db.commit()
        db.refresh(patron)
        return patron

    return _patron


class TestTheExpiryNotice:
    async def test_a_patron_whose_registration_ends_soon_is_mailed_its_end(
        self, expiry_on, ending_in, sent_mail
    ):
        patron = ending_in(10)

        assert await notifications.run_expiry_notices(expiry_on) == 1

        [(config, subject, body, _thread)] = sent_mail
        ends = mail_text.long_date(mail_text.voice(expiry_on), patron.expires_on)
        assert (config.recipients, subject, ends in body) == (
            ("ada@example.org",),
            "Your library registration ends soon",
            True,
        )

    async def test_a_patron_who_declined_expiry_mail_is_neither_mailed_nor_stamped(
        self, expiry_on, ending_in, sent_mail
    ):
        patron = ending_in(10)
        patron.wants_expiry_mail = False
        expiry_on.commit()

        assert await notifications.run_expiry_notices(expiry_on) == 0

        expiry_on.refresh(patron)
        assert (sent_mail, patron.expiry_notified_on) == ([], None)

    async def test_an_end_told_is_not_mailed_again(self, expiry_on, ending_in, sent_mail):
        ending_in(10)

        await notifications.run_expiry_notices(expiry_on)
        assert await notifications.run_expiry_notices(expiry_on) == 0
        assert len(sent_mail) == 1

    async def test_a_renewal_that_moves_the_end_is_told_again_when_it_nears(
        self, expiry_on, ending_in, sent_mail
    ):
        patron = ending_in(10)
        await notifications.run_expiry_notices(expiry_on)

        renewed = now().date() + timedelta(days=20)
        patron.expires_on = renewed
        expiry_on.commit()

        assert await notifications.run_expiry_notices(expiry_on) == 1
        assert mail_text.long_date(mail_text.voice(expiry_on), renewed) in sent_mail[-1][2]

    async def test_nothing_is_mailed_while_its_switch_is_off(self, patron_mail_on, ending_in, sent_mail):
        ending_in(10)

        assert await notifications.run_expiry_notices(patron_mail_on) == 0
        assert sent_mail == []

    def test_only_an_end_within_the_days_and_not_yet_passed_is_selected(self, db, ending_in):
        within = ending_in(30, name="Ada")
        ending_in(31, name="Bo")
        ending_in(-1, name="Cy")
        ending_in(None, name="Di")

        assert notifications.expiring_for_patrons(db, now().date(), fees.CARD_FEE_DUE_DAYS) == [within]

    def test_an_end_of_today_is_selected(self, db, ending_in):
        today = ending_in(0)

        assert notifications.expiring_for_patrons(db, now().date(), fees.CARD_FEE_DUE_DAYS) == [today]

    async def test_a_patron_with_no_address_is_passed_over_for_that_end_and_the_row_stays_sound(
        self, expiry_on, ending_in, sent_mail
    ):
        """Email is optional on a patron, so a paper only one must not hold the row red for a month."""
        unaddressed = ending_in(10, name="Ada", email=None)
        ending_in(10, name="Bo", email="bo@example.org")

        with rendered_records() as records:
            assert await notifications.run_expiry_notices(expiry_on) == 1

        expiry_on.refresh(unaddressed)
        [(config, _subject, _body, _thread)] = sent_mail
        [passed_over] = [record for record in records if record["event"] == "reminder.unaddressed"]
        assert config.recipients == ("bo@example.org",)
        assert unaddressed.expiry_notified_on == unaddressed.expires_on
        assert (passed_over["sender"], passed_over["count"]) == (OverdueSender.EXPIRY.value, 1)
        assert stored_health(expiry_on)[OverdueSender.EXPIRY.value]["sent"] is True

    async def test_a_patron_whose_end_moves_while_the_mails_go_out_is_not_stamped(
        self, expiry_on, ending_in, sent_mail, monkeypatch
    ):
        """Stamped with the old end, the new one would never be told."""
        patron = ending_in(10)
        post = notifications._post_letters

        async def renewed_meanwhile(db, *args):
            delivered = await post(db, *args)
            patron.expires_on = now().date() + timedelta(days=20)
            db.flush()
            return delivered

        monkeypatch.setattr(notifications, "_post_letters", renewed_meanwhile)

        assert await notifications.run_expiry_notices(expiry_on) == 1
        expiry_on.refresh(patron)
        assert patron.expiry_notified_on is None

    async def test_the_day_is_the_librarys_not_utcs(self, expiry_on, sent_mail, monkeypatch):
        """At 22:00 UTC on 10 March it is already 11 March in Auckland."""
        instant = datetime(2026, 3, 10, 22, 0, tzinfo=UTC)

        class _Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return instant.astimezone(tz) if tz is not None else instant.replace(tzinfo=None)

        monkeypatch.setattr(notifications, "datetime", _Clock)
        settings_store.set_value(expiry_on, SettingKey.LIBRARY_TIME_ZONE, "Pacific/Auckland")
        for name, ends in [("Ada", date(2026, 3, 10)), ("Bo", date(2026, 4, 10))]:
            email = f"{name.lower()}@example.org"
            expiry_on.add(Patron(card_number=f"C-{name}", surname=name, email=email, expires_on=ends))
        expiry_on.commit()

        await notifications.run_expiry_notices(expiry_on)

        assert [config.recipients for config, *_ in sent_mail] == [("bo@example.org",)]


# ── The message log per patron (ticket 891) ──────────────────────────────────


def _logged(db) -> list[tuple[int, str]]:
    return [(row.patron_id, row.kind) for row in db.query(PatronMessage).order_by(PatronMessage.id)]


class TestTheMessageLog:
    async def test_a_delivered_overdue_notice_is_logged_for_its_patron(
        self, patron_mail_on, lend_to_patron, sent_mail
    ):
        loan = lend_to_patron(name="Ada", email="ada@example.org", title="Dune")

        await notifications.run_digest(patron_mail_on)

        assert _logged(patron_mail_on) == [(loan.loaned_to_patron_id, "patron_mail")]

    async def test_each_patron_a_run_reached_is_logged_once(self, patron_mail_on, lend_to_patron, sent_mail):
        """Two rows in one statement: the Postgres arm binds the select's parameters per row."""
        ada = lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        bo = lend_to_patron(name="Bo", email="bo@example.org", title="Emma")

        await notifications.run_digest(patron_mail_on)

        assert sorted(_logged(patron_mail_on)) == sorted(
            [(ada.loaned_to_patron_id, "patron_mail"), (bo.loaned_to_patron_id, "patron_mail")]
        )

    async def test_an_overdue_notice_the_server_refused_is_not_logged(
        self, patron_mail_on, lend_to_patron, monkeypatch
    ):
        ada = lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        lend_to_patron(name="Bo", email="bo@example.org", title="Emma")
        _mail_to(monkeypatch, failing=("bo@example.org",), error=smtplib.SMTPRecipientsRefused({}))

        await notifications.run_digest(patron_mail_on)

        assert _logged(patron_mail_on) == [(ada.loaned_to_patron_id, "patron_mail")]

    async def test_a_due_soon_notice_is_logged_as_its_own_kind(self, due_soon_on, lend_to_patron, sent_mail):
        loan = lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=-2)

        await notifications.run_due_soon_notices(due_soon_on)

        assert _logged(due_soon_on) == [(loan.loaned_to_patron_id, "due_soon")]

    async def test_an_expiry_notice_is_logged_as_its_own_kind(self, expiry_on, ending_in, sent_mail):
        patron = ending_in(10)

        await notifications.run_expiry_notices(expiry_on)

        assert _logged(expiry_on) == [(patron.id, "expiry")]

    async def test_a_ready_notice_is_logged_only_for_the_patron_it_reached(
        self, ready_mail_on, ready_for, monkeypatch
    ):
        ada = ready_for(name="Ada", email="ada@example.org", title="Dune")
        ready_for(name="Bo", email="bo@example.org", title="Emma")
        _mail_to(monkeypatch, failing=("bo@example.org",), error=smtplib.SMTPRecipientsRefused({}))

        await notifications.run_ready_notices(ready_mail_on)

        assert _logged(ready_mail_on) == [(ada.loaned_to_patron_id, "pickup_ready")]

    async def test_a_patron_erased_while_the_mails_went_out_is_logged_nothing(
        self, ready_mail_on, ready_for, monkeypatch
    ):
        """Logged as an object, the row would fail the foreign key at the commit."""
        patron_id = ready_for(name="Ada", email="ada@example.org", title="Dune").loaned_to_patron_id
        post = notifications._post_letters

        async def erased_meanwhile(db, *args):
            patrons.erase(db, [patron_id], now())
            return await post(db, *args)

        monkeypatch.setattr(notifications, "_post_letters", erased_meanwhile)
        _mail_to(monkeypatch)

        await notifications.run_ready_notices(ready_mail_on)

        assert _logged(ready_mail_on) == []


# ── The automatic renewal (ticket 854, owner Q393) ────────────────────────────


@pytest.fixture
def auto_renewing(db):
    """The default terms renewing by themselves in library mode, over a mail server."""
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
    circulation.set_rule(db, dataclasses.replace(circulation.DEFAULT_RULE, auto_renews=True))
    settings_store.set_value(db, SettingKey.MAIL_SERVER, "smtp.example.org")
    settings_store.set_value(db, SettingKey.MAIL_DEFAULT_SENDER, "library@example.org")
    db.commit()
    return db


def _falling_due(db, loan: Loan, hours: int = 12) -> Loan:
    """`loan`, due `hours` from now."""
    loan.due_at = now() + timedelta(hours=hours)
    db.commit()
    return loan


class TestTheAutomaticRenewalSelection:
    def test_a_loan_falling_due_within_a_day_is_selected(self, db, lend_to_patron):
        loan = _falling_due(db, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"))

        assert [row.id for row in notifications.due_for_auto_renewal(db, now())] == [loan.id]

    def test_a_loan_falling_due_later_is_not_selected_yet(self, db, lend_to_patron):
        _falling_due(db, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"), hours=36)

        assert notifications.due_for_auto_renewal(db, now()) == []

    def test_an_overdue_loan_is_not_selected(self, db, lend_to_patron):
        lend_to_patron(name="Ada", email="ada@example.org", title="Dune", days_late=1)

        assert notifications.due_for_auto_renewal(db, now()) == []

    def test_a_patron_who_opted_out_is_passed_over(self, db, lend_to_patron):
        loan = _falling_due(db, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"))
        db.get(Patron, loan.loaned_to_patron_id).wants_auto_renewal = False
        db.commit()

        assert notifications.due_for_auto_renewal(db, now()) == []

    def test_a_reading_room_loan_is_never_selected(self, db, lend_to_patron):
        loan = _falling_due(db, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"))
        loan.in_building = True
        db.commit()

        assert notifications.due_for_auto_renewal(db, now()) == []

    def test_a_loan_tried_at_its_due_date_is_not_tried_again(self, db, lend_to_patron):
        loan = _falling_due(db, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"))
        loan.auto_renewal_tried_for = loan.due_at
        db.commit()

        assert notifications.due_for_auto_renewal(db, now()) == []

    def test_a_loan_tried_at_an_earlier_due_date_is_selected_again(self, db, lend_to_patron):
        """A hand renewal or a redate moved the date since the run tried it."""
        loan = _falling_due(db, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"))
        assert loan.due_at is not None
        loan.auto_renewal_tried_for = loan.due_at - timedelta(days=14)
        db.commit()

        assert [row.id for row in notifications.due_for_auto_renewal(db, now())] == [loan.id]


class TestTheAutomaticRenewal:
    async def test_each_patron_is_mailed_one_digest_of_their_own_loans(
        self, auto_renewing, lend_to_patron, sent_mail
    ):
        _falling_due(auto_renewing, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"))
        _falling_due(auto_renewing, lend_to_patron(name="Bo", email="bo@example.org", title="Emma"))

        assert await notifications.run_auto_renewals(auto_renewing) == 2

        ada = _ready_mail(sent_mail)[("ada@example.org",)]
        assert (len(sent_mail), "Dune: renewed" in ada, "Emma" in ada) == (2, True, False)

    async def test_the_digest_names_what_renewed_and_what_did_not(
        self, auto_renewing, lend_to_patron, sent_mail
    ):
        ada = lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        renewed = _falling_due(auto_renewing, ada)
        emma = Book(title="Emma", added_by_user_id=renewed.loaned_by_user_id)
        auto_renewing.add(emma)
        auto_renewing.flush()
        auto_renewing.add(
            Loan(
                book_id=emma.id,
                loaned_to_patron_id=renewed.loaned_to_patron_id,
                loaned_by_user_id=renewed.loaned_by_user_id,
                due_at=now() + timedelta(hours=6),
                renewals=2,
            )
        )
        auto_renewing.commit()

        await notifications.run_auto_renewals(auto_renewing)

        body = _ready_mail(sent_mail)[("ada@example.org",)]
        spent = "Emma: not renewed, as it was renewed as often as allowed"
        assert ("Dune: renewed" in body, spent in body) == (True, True)

    async def test_a_loan_renewed_by_itself_is_tried_again_at_its_new_due_date(
        self, auto_renewing, lend_to_patron, sent_mail
    ):
        loan = _falling_due(auto_renewing, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"))

        await notifications.run_auto_renewals(auto_renewing)

        auto_renewing.refresh(loan)
        assert loan.due_at is not None
        later = notifications.due_for_auto_renewal(auto_renewing, loan.due_at - timedelta(hours=12))
        assert [row.id for row in later] == [loan.id]

    async def test_a_second_run_at_the_same_due_date_mails_nothing_more(
        self, auto_renewing, lend_to_patron, sent_mail
    ):
        loan = _falling_due(auto_renewing, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"))
        loan.renewals = 2
        auto_renewing.commit()

        await notifications.run_auto_renewals(auto_renewing)

        assert (await notifications.run_auto_renewals(auto_renewing), len(sent_mail)) == (0, 1)

    async def test_terms_left_off_renew_nothing_and_mail_nothing(self, db, lend_to_patron, sent_mail):
        loan = _falling_due(db, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"))
        due = loan.due_at

        assert await notifications.run_auto_renewals(db) == 0

        db.refresh(loan)
        assert (loan.due_at, loan.auto_renewal_tried_for, sent_mail) == (due, None, [])

    async def test_a_patron_with_no_address_is_renewed_all_the_same(
        self, auto_renewing, lend_to_patron, sent_mail
    ):
        loan = _falling_due(auto_renewing, lend_to_patron(name="Ada", email=None, title="Dune"))

        await notifications.run_auto_renewals(auto_renewing)

        auto_renewing.refresh(loan)
        assert (loan.renewals, sent_mail) == (1, [])

    async def test_a_child_s_digest_goes_to_the_guarantor_alone(
        self, auto_renewing, lend_to_patron, sent_mail
    ):
        """Owner, Q405: only a pickup notice tries the child's own address first."""
        loan = _falling_due(auto_renewing, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"))
        guarantor = Patron(card_number="C-Mo", surname="Mo", email="mo@example.org")
        auto_renewing.add(guarantor)
        auto_renewing.flush()
        auto_renewing.get(Patron, loan.loaned_to_patron_id).guarantor_id = guarantor.id
        auto_renewing.commit()

        await notifications.run_auto_renewals(auto_renewing)

        assert [config.recipients for config, *_ in sent_mail] == [("mo@example.org",)]

    async def test_a_digest_where_every_loan_renewed_asks_for_nothing_back(
        self, auto_renewing, lend_to_patron, sent_mail
    ):
        _falling_due(auto_renewing, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"))

        await notifications.run_auto_renewals(auto_renewing)

        assert "bring" not in _ready_mail(sent_mail)[("ada@example.org",)]

    async def test_a_digest_naming_a_refusal_asks_for_that_book_back(
        self, auto_renewing, lend_to_patron, sent_mail
    ):
        loan = _falling_due(auto_renewing, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"))
        loan.renewals = 2
        auto_renewing.commit()

        await notifications.run_auto_renewals(auto_renewing)

        ask = "Please bring the book not renewed back by its date."
        assert ask in _ready_mail(sent_mail)[("ada@example.org",)]

    async def test_a_refusal_whose_digest_was_lost_is_mailed_again_and_a_renewal_is_not(
        self, auto_renewing, lend_to_patron, monkeypatch
    ):
        """Owner, Q414: the refusal stays unstamped until its digest is delivered."""
        ada = lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        renewed = _falling_due(auto_renewing, ada)
        emma = Book(title="Emma", added_by_user_id=renewed.loaned_by_user_id)
        auto_renewing.add(emma)
        auto_renewing.flush()
        auto_renewing.add(
            Loan(
                book_id=emma.id,
                loaned_to_patron_id=renewed.loaned_to_patron_id,
                loaned_by_user_id=renewed.loaned_by_user_id,
                due_at=now() + timedelta(hours=6),
                renewals=2,
            )
        )
        auto_renewing.commit()
        _mail_to(monkeypatch, failing=("ada@example.org",))
        await notifications.run_auto_renewals(auto_renewing)
        bodies: list[str] = []
        monkeypatch.setattr(mailer, "send", lambda _config, _subject, body: bodies.append(body))

        await notifications.run_auto_renewals(auto_renewing)

        assert [("Emma" in body, "Dune" in body) for body in bodies] == [(True, False)]

    async def test_a_loan_that_fails_is_passed_over_and_not_tried_again(
        self, auto_renewing, lend_to_patron, sent_mail, monkeypatch
    ):
        ada = lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        broken = _falling_due(auto_renewing, ada)
        fine = _falling_due(auto_renewing, lend_to_patron(name="Bo", email="bo@example.org", title="Emma"))
        renew = circulation.renew_by_itself

        def failing_for_one(db, loan, terms, at):
            if loan.id == broken.id:
                raise RuntimeError("a bad row")
            return renew(db, loan, terms, at)

        monkeypatch.setattr(circulation, "renew_by_itself", failing_for_one)

        await notifications.run_auto_renewals(auto_renewing)

        auto_renewing.refresh(broken)
        auto_renewing.refresh(fine)
        stamped = broken.auto_renewal_tried_for == broken.due_at
        assert (broken.renewals, stamped, fine.renewals) == (0, True, 1)
        assert [config.recipients for config, *_ in sent_mail] == [("bo@example.org",)]

    async def test_a_loan_failing_on_the_database_is_passed_over_and_logged_without_its_row(
        self, auto_renewing, lend_to_patron, sent_mail, monkeypatch, caplog
    ):
        from tests.test_errors import postgres_shaped_error

        ada = lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        broken = _falling_due(auto_renewing, ada)
        fine = _falling_due(auto_renewing, lend_to_patron(name="Bo", email="bo@example.org", title="Emma"))
        renew = circulation.renew_by_itself
        # Built away from the raise: the log carries the frames, and a frame's
        # source line is the test's own text, which must not be the marker.
        failure = postgres_shaped_error("RENEWAL-DETAIL-MARKER")

        def failing_for_one(db, loan, terms, at):
            if loan.id == broken.id:
                raise failure
            return renew(db, loan, terms, at)

        monkeypatch.setattr(circulation, "renew_by_itself", failing_for_one)

        with caplog.at_level(logging.DEBUG):
            await notifications.run_auto_renewals(auto_renewing)

        auto_renewing.refresh(broken)
        auto_renewing.refresh(fine)
        stamped = broken.auto_renewal_tried_for == broken.due_at
        assert (broken.renewals, stamped, fine.renewals) == (0, True, 1)
        assert "An automatic renewal failed: IntegrityError(IntegrityError) on uq_marker_probe" in caplog.text
        assert "RENEWAL-DETAIL-MARKER" not in caplog.text

    async def test_a_run_with_nothing_switched_on_reads_no_loan(
        self, db, lend_to_patron, sent_mail, monkeypatch
    ):
        """Off everywhere, the default: the hourly run selects nothing at all."""
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        db.commit()
        _falling_due(db, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"))
        selected: list[datetime] = []
        select_due = notifications.due_for_auto_renewal

        def spying(session, at):
            selected.append(at)
            return select_due(session, at)

        monkeypatch.setattr(notifications, "due_for_auto_renewal", spying)

        assert (await notifications.run_auto_renewals(db), selected, sent_mail) == (0, [], [])

    async def test_a_loan_reached_before_its_wait_opens_is_neither_stamped_nor_mailed(
        self, auto_renewing, lend_to_patron, sent_mail, monkeypatch
    ):
        """A daylight saving night can bring a loan into the lead before
        `renewable_from`: the next hourly run tries it again."""
        loan = _falling_due(auto_renewing, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"))
        monkeypatch.setattr(circulation, "renew_by_itself", lambda *_args: lending.TOO_SOON)

        await notifications.run_auto_renewals(auto_renewing)

        auto_renewing.refresh(loan)
        assert (loan.auto_renewal_tried_for, sent_mail) == (None, [])

    async def test_outside_library_mode_nothing_renews_by_itself(self, db, lend_to_patron, sent_mail):
        """Lead ruling: a default row left switched on from library mode renews no household loan."""
        circulation.set_rule(db, dataclasses.replace(circulation.DEFAULT_RULE, auto_renews=True))
        db.commit()
        loan = _falling_due(db, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"))

        assert await notifications.run_auto_renewals(db) == 0

        db.refresh(loan)
        assert (loan.renewals, sent_mail) == (0, [])

    async def test_the_renewals_run_off_the_event_loop(
        self, auto_renewing, lend_to_patron, sent_mail, monkeypatch
    ):
        """On the loop, a run renewing a busy day's loans would stall every request until its last."""
        _falling_due(auto_renewing, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"))
        on_the_loop: list[bool] = []
        terms = circulation.auto_renewal_terms

        def noting_the_loop(db, loan):
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                on_the_loop.append(False)
            else:
                on_the_loop.append(True)
            return terms(db, loan)

        monkeypatch.setattr(circulation, "auto_renewal_terms", noting_the_loop)

        await notifications.run_auto_renewals(auto_renewing)

        assert on_the_loop == [False]

    async def test_a_patron_s_renewal_is_seen_at_the_desk_before_the_next_patron_s_turn(
        self, auto_renewing, lend_to_patron, sent_mail, monkeypatch
    ):
        """Committed patron by patron, so the write lock is never held for the whole run."""
        ada = _falling_due(auto_renewing, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"))
        bo = _falling_due(auto_renewing, lend_to_patron(name="Bo", email="bo@example.org", title="Emma"))
        ada_id, bo_id = ada.id, bo.id
        seen: list[int] = []
        terms = circulation.auto_renewal_terms

        def reading_ada_s_at_bo_s_turn(db, loan):
            if loan.id == bo_id:
                with SessionLocal() as desk:
                    seen.append(desk.get_one(Loan, ada_id).renewals)
            return terms(db, loan)

        monkeypatch.setattr(circulation, "auto_renewal_terms", reading_ada_s_at_bo_s_turn)

        await notifications.run_auto_renewals(auto_renewing)

        assert seen == [1]

    async def test_a_loan_returned_between_two_patrons_turns_is_neither_mailed_nor_logged_as_failed(
        self, auto_renewing, lend_to_patron, sent_mail, monkeypatch, caplog
    ):
        """Returned after Ada's commit and before Bo's turn, where a real desk write
        lands, since the worker holds no transaction there. Inside Ada's savepoint
        the write would pass only while a released savepoint commits."""
        _falling_due(auto_renewing, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"))
        bo = lend_to_patron(name="Bo", email="bo@example.org", title="Emma")
        returned_id = _falling_due(auto_renewing, bo).id
        renew_one = notifications._renew_one

        def returned_at_the_desk_before_bo_s_turn(db, loan_id, *args):
            if loan_id == returned_id:
                with SessionLocal() as desk:
                    desk.get_one(Loan, returned_id).returned_at = now()
                    desk.commit()
            return renew_one(db, loan_id, *args)

        monkeypatch.setattr(notifications, "_renew_one", returned_at_the_desk_before_bo_s_turn)

        with caplog.at_level(logging.DEBUG):
            assert await notifications.run_auto_renewals(auto_renewing) == 1

        assert [config.recipients for config, *_ in sent_mail] == [("ada@example.org",)]
        assert "An automatic renewal failed" not in caplog.text

    async def test_a_loan_returned_after_the_selection_is_left_out_at_the_first_patron_s_turn(
        self, auto_renewing, lend_to_patron, sent_mail, monkeypatch, caplog
    ):
        """The selection's commit expires what it read, so the first patron's loan is
        re-read too, and left out: neither mailed nor tried and failed."""
        returned_id = _falling_due(
            auto_renewing, lend_to_patron(name="Ada", email="ada@example.org", title="Dune")
        ).id
        renew_one = notifications._renew_one

        def returned_at_the_desk_first(db, loan_id, *args):
            with SessionLocal() as desk:
                desk.get_one(Loan, returned_id).returned_at = now()
                desk.commit()
            return renew_one(db, loan_id, *args)

        monkeypatch.setattr(notifications, "_renew_one", returned_at_the_desk_first)

        with caplog.at_level(logging.DEBUG):
            assert (await notifications.run_auto_renewals(auto_renewing), sent_mail) == (0, [])

        assert "An automatic renewal failed" not in caplog.text

    async def test_a_database_failure_at_a_patron_s_commit_still_mails_those_renewed_before(
        self, auto_renewing, lend_to_patron, sent_mail, monkeypatch, caplog
    ):
        """A locked database refusing one patron's commit ends the run and undoes
        that patron's renewal, and what was committed before it is still mailed:
        the patron learns of it."""
        _falling_due(auto_renewing, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"))
        bo = lend_to_patron(name="Bo", email="bo@example.org", title="Emma")
        bo_id = _falling_due(auto_renewing, bo).id
        renew_one = notifications._renew_one
        # Aimed by what the run has done, not by counting its commits: the first
        # commit once Bo's loan has been tried is Bo's, however many came before.
        bo_tried: list[bool] = []
        refused: list[bool] = []

        def noting_bo_s_turn(db, loan_id, *args):
            if loan_id == bo_id:
                bo_tried.append(True)
            return renew_one(db, loan_id, *args)

        def locked_at_bo_s_commit():
            session = SessionLocal()
            commit = session.commit

            def locked_once_bo_is_tried():
                if bo_tried and not refused:
                    refused.append(True)
                    raise OperationalError("COMMIT", {}, Exception("database is locked"))
                commit()

            monkeypatch.setattr(session, "commit", locked_once_bo_is_tried)
            return session

        monkeypatch.setattr(notifications, "_renew_one", noting_bo_s_turn)
        monkeypatch.setattr(notifications, "SessionLocal", locked_at_bo_s_commit)

        with caplog.at_level(logging.DEBUG):
            assert await notifications.run_auto_renewals(auto_renewing) == 1

        assert [config.recipients for config, *_ in sent_mail] == [("ada@example.org",)]
        assert "An automatic renewal failed: OperationalError" in caplog.text
        with SessionLocal() as fresh:
            bo = fresh.get_one(Loan, bo_id)
            assert (bo.renewals, bo.auto_renewal_tried_for) == (0, None)

    async def test_a_refusal_is_not_stamped_at_a_due_date_a_hand_renewal_set_meanwhile(
        self, auto_renewing, lend_to_patron, sent_mail, monkeypatch
    ):
        """Renewed by hand while the digests went out, the loan is tried again at its new date."""
        loan = _falling_due(auto_renewing, lend_to_patron(name="Ada", email="ada@example.org", title="Dune"))
        loan.renewals = 2
        auto_renewing.commit()
        post = notifications._post_letters

        async def renewed_by_hand_meanwhile(db, *args):
            db.get(Loan, loan.id).due_at = now() + timedelta(days=14)
            db.flush()
            return await post(db, *args)

        monkeypatch.setattr(notifications, "_post_letters", renewed_by_hand_meanwhile)

        await notifications.run_auto_renewals(auto_renewing)

        auto_renewing.refresh(loan)
        assert loan.auto_renewal_tried_for is None

    async def test_a_refusal_for_a_patron_with_no_address_is_not_tried_every_hour(
        self, auto_renewing, lend_to_patron, sent_mail
    ):
        """Its digest will never be delivered, so it is stamped as a delivered one is."""
        loan = _falling_due(auto_renewing, lend_to_patron(name="Ada", email=None, title="Dune"))
        loan.renewals = 2
        auto_renewing.commit()

        await notifications.run_auto_renewals(auto_renewing)

        assert notifications.due_for_auto_renewal(auto_renewing, now()) == []


class TestTheAutomaticRenewalHealthRow:
    def test_no_row_while_no_terms_renew_by_themselves(self, db):
        senders = [entry["sender"] for entry in notifications.health(db, now())]

        assert OverdueSender.AUTO_RENEWAL not in senders

    def test_a_row_once_terms_renew_by_themselves(self, auto_renewing):
        senders = [entry["sender"] for entry in notifications.health(auto_renewing, now())]

        assert OverdueSender.AUTO_RENEWAL in senders
