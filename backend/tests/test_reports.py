"""Tests for backend/reports.py: the scheduled report mail (ticket 908).

`mailer.send` is replaced with a recorder, so what is pinned is what the run
hands the transport: which report, to whom, carrying what. The transport itself
is `tests/test_mailer.py`'s.
"""

from datetime import datetime

import pytest

import mail_text
import mailer
import reports
import settings_store
import tallies
import yearly_return
from database import SessionLocal
from enums import Locale, ReportKind, SettingKey
from models import Setting, TallyMonth, User
from tests.conftest import _make_account

#: A Monday, the 1st of a month: the monthly and the weekly both go out.
FIRST_MONDAY = datetime(2027, 2, 1, 9, 0)
#: A Monday that is not the 1st: the weekly goes out, and a monthly not sent yet.
MONDAY = datetime(2026, 12, 7, 9, 0)
WEEKLY_SUBJECT = "Library week from 30 November 2026"

Sent = list[tuple[tuple[str, ...], str, str, tuple[mailer.Attachment, ...]]]


@pytest.fixture
def mail(db, monkeypatch) -> Sent:
    """A mail server `checked_config` accepts, and every send recorded."""
    settings_store.set_value(db, SettingKey.MAIL_SERVER, "smtp.example.org")
    settings_store.set_value(db, SettingKey.MAIL_PORT, "25")
    settings_store.set_value(db, SettingKey.MAIL_USE_TLS, "false")
    settings_store.set_value(db, SettingKey.MAIL_USE_SSL, "false")
    settings_store.set_value(db, SettingKey.MAIL_DEFAULT_SENDER, "library@example.org")
    sent: Sent = []

    def send(config, subject, body, attachments=()) -> None:
        sent.append((config.recipients, str(subject), str(body), attachments))

    monkeypatch.setattr(mailer, "send", send)
    return sent


def _account(
    db, password_hash, name: str, *, is_admin: bool = True, email: str | None, **switches: bool
) -> User:
    made = _make_account(password_hash, name, is_admin=is_admin)
    user = db.get(User, made["user"]["id"])
    user.email = email
    for kind, on in switches.items():
        setattr(user, f"report_{kind}", on)
    db.commit()
    return user


def _refusing(monkeypatch, mail: Sent, *refused: str) -> None:
    """Make the mail server refuse each of `refused`, and record the rest."""
    recorded = mailer.send

    def send(config, subject, body, attachments=()) -> None:
        if config.recipients[0] in refused:
            raise OSError("connection refused")
        recorded(config, subject, body, attachments)

    monkeypatch.setattr(mailer, "send", send)


def _tallies(db) -> list[tuple[str, str, int]]:
    db.expire_all()
    return sorted((row.measure, row.detail, row.value) for row in db.query(TallyMonth))


def _subjects(mail: Sent) -> list[str]:
    return [subject for _, subject, _, _ in mail]


class TestWhenAReportGoesOut:
    async def test_the_monthly_and_the_weekly_go_out_on_the_first_run_after_their_period(
        self, db, password_hash, mail
    ):
        _account(db, password_hash, "a", email="a@example.org", monthly=True, weekly=True)

        await reports.run(db, FIRST_MONDAY)

        assert _subjects(mail) == ["Library report for January 2027", "Library week from 25 January 2027"]

    async def test_a_report_missed_on_its_day_goes_out_later_in_the_period(self, db, password_hash, mail):
        _account(db, password_hash, "a", email="a@example.org", monthly=True)

        await reports.run(db, datetime(2026, 12, 9, 9, 0))

        assert _subjects(mail) == ["Library report for November 2026"]

    async def test_a_period_sent_is_not_sent_again_that_day_or_later(self, db, password_hash, mail):
        _account(db, password_hash, "a", email="a@example.org", weekly=True)

        for at in (MONDAY, MONDAY.replace(hour=10), datetime(2026, 12, 9, 9, 0)):
            await reports.run(db, at)

        assert _subjects(mail) == [WEEKLY_SUBJECT]

    async def test_the_next_period_goes_out_once_it_closes(self, db, password_hash, mail):
        _account(db, password_hash, "a", email="a@example.org", weekly=True)

        await reports.run(db, MONDAY)
        await reports.run(db, datetime(2026, 12, 14, 9, 0))

        assert _subjects(mail) == [WEEKLY_SUBJECT, "Library week from 7 December 2026"]

    async def test_the_yearly_waits_for_the_second_of_january(self, db, password_hash, mail):
        _account(db, password_hash, "a", email="a@example.org", yearly=True)

        await reports.run(db, datetime(2027, 1, 1, 9, 0))
        on_the_first = _subjects(mail)
        await reports.run(db, datetime(2027, 1, 2, 9, 0))

        assert (on_the_first, _subjects(mail)) == ([], ["Yearly return for 2026"])

    async def test_the_weekly_goes_on_monday_in_the_librarys_zone_while_utc_is_still_sunday(
        self, db, password_hash, mail
    ):
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "Europe/Berlin")
        _account(db, password_hash, "a", email="a@example.org", weekly=True)

        await reports.run(db, datetime(2026, 12, 6, 23, 30))

        assert _subjects(mail) == [WEEKLY_SUBJECT]

    async def test_an_admin_who_switches_a_report_on_after_its_period_went_out_waits_for_the_next(
        self, db, password_hash, mail
    ):
        await reports.run(db, MONDAY)
        _account(db, password_hash, "late", email="late@example.org", weekly=True)

        await reports.run(db, MONDAY.replace(hour=10))

        assert mail == []


class TestWhoReceivesAReport:
    def test_only_an_admin_who_switched_it_on_with_a_verified_address(self, db, password_hash):
        on = _account(db, password_hash, "on", email="on@example.org", monthly=True)
        _account(db, password_hash, "off", email="off@example.org", weekly=True)
        _account(db, password_hash, "member", is_admin=False, email="member@example.org", monthly=True)
        _account(db, password_hash, "nowhere", email=None, monthly=True)
        unverified = _account(db, password_hash, "unverified", email="u@example.org", monthly=True)
        unverified.email_verified_at = None
        db.commit()

        assert reports.recipients(db, ReportKind.MONTHLY) == [(on.id, "on@example.org")]

    async def test_each_admin_who_opted_in_is_mailed_the_report_alone(self, db, password_hash, mail):
        _account(db, password_hash, "a", email="a@example.org", weekly=True)
        _account(db, password_hash, "b", email="b@example.org", weekly=True)
        _account(db, password_hash, "member", is_admin=False, email="m@example.org", weekly=True)

        await reports.run(db, MONDAY)

        assert [(to, subject) for to, subject, _, _ in mail] == [
            (("a@example.org",), WEEKLY_SUBJECT),
            (("b@example.org",), WEEKLY_SUBJECT),
        ]

    async def test_a_failed_send_is_counted_and_the_next_admin_is_still_mailed(
        self, db, password_hash, mail, monkeypatch
    ):
        _account(db, password_hash, "a", email="a@example.org", weekly=True)
        _account(db, password_hash, "b", email="b@example.org", weekly=True)
        _refusing(monkeypatch, mail, "a@example.org")

        await reports.run(db, MONDAY)

        assert [to for to, *_ in mail] == [("b@example.org",)]
        assert _tallies(db) == [("report_failed", "weekly", 1), ("report_sent", "weekly", 1)]

    async def test_a_failed_send_is_retried_later_the_same_day_to_that_admin_alone(
        self, db, password_hash, mail, monkeypatch
    ):
        _account(db, password_hash, "a", email="a@example.org", weekly=True)
        _account(db, password_hash, "b", email="b@example.org", weekly=True)
        recorded = mailer.send
        _refusing(monkeypatch, mail, "a@example.org")
        await reports.run(db, MONDAY)
        monkeypatch.setattr(mailer, "send", recorded)

        await reports.run(db, MONDAY.replace(hour=10))
        await reports.run(db, MONDAY.replace(hour=11))

        assert [to for to, *_ in mail] == [("b@example.org",), ("a@example.org",)]

    async def test_a_failed_send_is_retried_later_the_same_day_when_the_tally_fails(
        self, db, password_hash, mail, monkeypatch
    ):
        _account(db, password_hash, "a", email="a@example.org", weekly=True)
        recorded, count = mailer.send, tallies.count
        _refusing(monkeypatch, mail, "a@example.org")

        def fails_once(*args, **kwargs):
            monkeypatch.setattr(tallies, "count", count)
            raise RuntimeError("the tally failed")

        monkeypatch.setattr(tallies, "count", fails_once)
        with pytest.raises(RuntimeError, match="the tally failed"):
            await reports.run(db, MONDAY)
        monkeypatch.setattr(mailer, "send", recorded)

        await reports.run(db, MONDAY.replace(hour=10))

        assert [to for to, *_ in mail] == [("a@example.org",)]

    async def test_a_failed_send_is_not_retried_on_a_later_day(self, db, password_hash, mail, monkeypatch):
        _account(db, password_hash, "a", email="a@example.org", weekly=True)
        recorded = mailer.send
        _refusing(monkeypatch, mail, "a@example.org")
        await reports.run(db, MONDAY)
        monkeypatch.setattr(mailer, "send", recorded)

        await reports.run(db, datetime(2026, 12, 8, 9, 0))

        assert mail == []


class TestTheClaim:
    async def test_a_report_whose_figures_failed_to_build_goes_out_on_the_next_tick_of_its_day(
        self, db, password_hash, mail, monkeypatch
    ):
        _account(db, password_hash, "a", email="a@example.org", weekly=True)
        build = reports.weekly

        def fails(*args):
            monkeypatch.setattr(reports, "weekly", build)
            raise RuntimeError("a figure failed")

        monkeypatch.setattr(reports, "weekly", fails)
        with pytest.raises(RuntimeError, match="a figure failed"):
            await reports.run(db, MONDAY)
        await reports.run(db, MONDAY.replace(hour=10))

        assert _subjects(mail) == [WEEKLY_SUBJECT]

    async def test_a_report_that_fails_to_build_does_not_hold_back_the_others(
        self, db, password_hash, mail, monkeypatch
    ):
        _account(db, password_hash, "a", email="a@example.org", monthly=True, weekly=True)

        def fails(*args):
            raise RuntimeError("a figure failed")

        monkeypatch.setattr(reports, "monthly", fails)
        with pytest.raises(RuntimeError, match="a figure failed"):
            await reports.run(db, FIRST_MONDAY)

        assert _subjects(mail) == ["Library week from 25 January 2027"]

    async def test_a_report_another_run_claimed_since_it_was_read_is_not_sent_again(
        self, db, password_hash, mail, monkeypatch
    ):
        _account(db, password_hash, "a", email="a@example.org", weekly=True)
        build = reports.weekly

        def claimed_meanwhile(db, span, now):
            claim = {"period": span.start.isoformat(), "day": MONDAY.date().isoformat(), "retry": []}
            sent = settings_store.get_json(db, SettingKey.REPORT_MAIL_SENT)
            settings_store.set_json(db, SettingKey.REPORT_MAIL_SENT, {**sent, "weekly": claim})
            return build(db, span, now)

        monkeypatch.setattr(reports, "weekly", claimed_meanwhile)
        await reports.run(db, MONDAY)

        assert mail == []

    async def test_a_report_another_session_claimed_since_it_was_read_is_not_sent_again(
        self, db, password_hash, mail, monkeypatch
    ):
        _account(db, password_hash, "a", email="a@example.org", weekly=True)
        await reports.run(db, datetime(2026, 11, 30, 9, 0))
        build = reports.weekly
        held: list[Setting | None] = []

        def claimed_elsewhere(db, span, now):
            # The session holds the record, as any read keeping the row would:
            # its identity map is weak, so a row nothing holds is read afresh.
            held.append(db.get(Setting, SettingKey.REPORT_MAIL_SENT.value))
            claim = {"period": span.start.isoformat(), "day": MONDAY.date().isoformat(), "retry": []}
            with SessionLocal() as other:
                sent = settings_store.get_json(other, SettingKey.REPORT_MAIL_SENT)
                settings_store.set_json(other, SettingKey.REPORT_MAIL_SENT, {**sent, "weekly": claim})
            return build(db, span, now)

        monkeypatch.setattr(reports, "weekly", claimed_elsewhere)
        await reports.run(db, MONDAY)

        assert _subjects(mail) == ["Library week from 23 November 2026"]


class TestWhatAReportHolds:
    async def test_the_yearly_links_to_the_return_and_attaches_its_lines(self, db, password_hash, mail):
        _account(db, password_hash, "a", email="a@example.org", yearly=True)
        settings_store.set_value(db, SettingKey.LIBRARY_WEB_ADDRESS, "https://library.example.org")

        await reports.run(db, datetime(2027, 1, 2, 9, 0))

        ((_, subject, body, (attached,)),) = mail
        assert (subject, attached.filename) == ("Yearly return for 2026", "library-report-2026.csv")
        assert "https://library.example.org/statistics/return?year=2026" in body.splitlines()
        assert attached.content.decode().splitlines()[0] == "﻿Sheet,Position,Line,Value,Currency,Note"

    async def test_the_yearly_without_a_web_address_says_where_the_return_is(self, db, password_hash, mail):
        _account(db, password_hash, "a", email="a@example.org", yearly=True)

        await reports.run(db, datetime(2027, 1, 2, 9, 0))

        ((_, _, body, _),) = mail
        assert body.splitlines()[-1] == (
            "Check the return and type in the rest under Statistics, Yearly return."
        )

    async def test_the_yearly_lists_computed_lines_and_none_typed_in(self, db, password_hash, mail):
        _account(db, password_hash, "a", email="a@example.org", yearly=True)
        a = db.query(User).filter(User.username == "a").one()
        yearly_return.enter(db, 2026, "36", 12, a.id, datetime(2027, 1, 2))
        db.commit()

        await reports.run(db, datetime(2027, 1, 2, 9, 0))

        ((_, _, body, _),) = mail
        lines = body.splitlines()
        assert any(line.startswith("DBS 14.1, Loans of physical media: 0") for line in lines)
        assert not any(line.startswith("DBS 36,") for line in lines)

    async def test_the_monthly_names_the_month_closed_and_attaches_nothing(self, db, password_hash, mail):
        _account(db, password_hash, "a", email="a@example.org", monthly=True)

        await reports.run(db, datetime(2026, 12, 1, 9, 0))

        ((_, subject, body, attachments),) = mail
        assert (subject, attachments) == ("Library report for November 2026", ())
        assert "No title the public catalogue shows was lent in the month." in body.splitlines()


def _filed(key: str, value: int, *, complete: bool = True) -> reports.Filed:
    return reports.Filed(yearly_return.edition(2026).by_key[key], value, complete)


def _yearly(*lines: reports.Filed, currency: str | None = "EUR") -> reports.Yearly:
    return reports.Yearly(2026, lines, waiting=3, currency=currency, link=None)


class TestTheYearlyMail:
    def test_a_money_line_reads_in_the_currency_and_a_partial_one_is_marked(self):
        voice = mail_text.Voice(Locale.EN)

        filed = _yearly(_filed("50", 1234), _filed("14.1", 9, complete=False))

        _, body = reports.yearly_mail_text(voice, filed)

        assert body.splitlines()[2:4] == [
            "DBS 50, Acquisitions spend: 1234.00 EUR",
            "DBS 14.1, Loans of physical media: 9 (partial)",
        ]

    def test_a_full_time_equivalent_reads_in_posts_to_two_places(self):
        _, body = reports.yearly_mail_text(mail_text.Voice(Locale.EN), _yearly(_filed("68", 250)))

        assert "DBS 68, Staff in full time equivalents: 2.50" in body.splitlines()

    def test_an_iso_line_is_named_by_its_sheet_alone(self):
        _, body = reports.yearly_mail_text(mail_text.Voice(Locale.EN), _yearly(_filed("renewals", 4)))

        assert "ISO 2789, Renewals: 4" in body.splitlines()

    def test_it_counts_the_lines_still_waiting_for_a_value(self):
        _, body = reports.yearly_mail_text(mail_text.Voice(Locale.EN), _yearly())

        assert "Lines still without a value: 3" in body.splitlines()


class TestTheYearlyCsv:
    def test_german_takes_semicolons_and_a_byte_order_mark(self):
        written = reports.yearly_csv(mail_text.Voice(Locale.DE), _yearly(_filed("50", 1234))).decode()

        assert written.split("\r\n")[:2] == [
            "﻿Bogen;Position;Zeile;Wert;Währung;Hinweis",
            "DBS;50;Ausgaben für Erwerbung;1234;EUR;",
        ]

    def test_a_count_takes_no_currency_and_a_partial_line_its_note(self):
        written = reports.yearly_csv(mail_text.Voice(Locale.EN), _yearly(_filed("13", 7, complete=False)))

        assert written.decode().split("\r\n")[1] == "DBS,13,Physical stock,7,,partial"

    def test_a_full_time_equivalent_is_written_in_posts_with_the_readers_decimal_point(self):
        english = reports.yearly_csv(mail_text.Voice(Locale.EN), _yearly(_filed("68", 205))).decode()
        german = reports.yearly_csv(mail_text.Voice(Locale.DE), _yearly(_filed("68", 205))).decode()

        assert english.split("\r\n")[1] == "DBS,68,Staff in full time equivalents,2.05,,"
        assert german.split("\r\n")[1] == "DBS;68;Personal in Vollzeitäquivalenten;2,05;;"

    def test_a_name_a_spreadsheet_would_run_as_a_formula_is_made_inert(self):
        voice = mail_text.Voice(Locale.EN, overrides={"report.line.stock": "=HYPERLINK(1)"})

        written = reports.yearly_csv(voice, _yearly(_filed("13", 3))).decode()

        assert written.split("\r\n")[1].startswith("DBS,13,'=HYPERLINK(1)")
