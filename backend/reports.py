"""The scheduled report mail: three reports an admin opts in to, sent on the hourly ticker.

- **Monthly**, over the month closed: the overview tiles beside the month
  before and a year ago, overdue by days late, fees charged and settled, the ten
  public titles lent most, the system's facts.
- **Weekly**, over the week closed: issues and returns; pickups ready,
  holds waiting and overdue now.
- **Yearly**, from 2 January, over the year closed: the yearly return's
  computed lines (`yearly_return`), attached as CSV too, how many lines still
  want a value, and a link to the return's page (owner, Q323).

To each admin who switched it on (Q222) and whose address is verified (Q297),
by mail alone: never Telegram or a webhook. **A report names no patron and no
title the public catalogue cannot see**: its figures are counts, and its one
list of titles reads `Shelf.seen_by_the_public`.

**Each admin gets each period once, and late rather than never** (Q296). A
report goes out on the first run of the period after the one it closes, in the
library's zone, so a day the app or the mail server was down only delays it.
The run claims each recipient in `REPORT_MAIL_SENT`, and commits, before
sending: a send that fails puts that admin back for a later run the same day,
and a crash between the claim and the send loses that admin's report rather
than mailing it twice.

Run by `tick`, which `main.lifespan` hands the ticker as a chore (this module
reads `analytics`, which imports `notifications`), and by
`POST /api/statistics/reports` where the ticker is off.
"""

import csv
import io
import logging
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.orm import InstrumentedAttribute, Session

import analytics
import fees
import lending
import logs
import mail_text
import mailer
import notifications
import settings_store
import tallies
import yearly_return
from enums import (
    InboxTab,
    Locale,
    ReportKind,
    ReturnMark,
    ReturnSheet,
    ReturnUnit,
    SettingKey,
    StatisticsComparison,
    StatisticsMetric,
    StatisticsPeriod,
)
from models import User
from money import exponent
from shelf import Shelf

logger = logging.getLogger("endpaper.reports")

#: The figures each report sets out, in the overview's order.
TILES: Final = analytics.OVERVIEW

#: How many titles the monthly report lists.
TOP_TITLES: Final = 10

#: The file the yearly report attaches, `{year}` filled.
YEARLY_FILE: Final = "library-report-{year}.csv"

#: The yearly return's page, which the yearly report links to with `?year=`. The
#: frontend's route must stay at this path, which `frontend/tests/app/routes.test.tsx` holds.
RETURN_PATH: Final = "/statistics/return"

_MONEY: Final = frozenset(
    metric for metric in StatisticsMetric if analytics.METRICS[metric].privacy is analytics.Privacy.MONEY
)

# Refused at import: a tile the reports would set out under no name.
if _unnamed := sorted(metric for metric in TILES if f"report.tile.{metric.value}" not in mail_text.ENGLISH):
    raise RuntimeError(f"These overview tiles have no name in mail_text: {_unnamed}")

# Refused at import too: a return line the yearly report could set out under no name.
# A line nothing computes is never in the mail, so it needs none.
if _nameless := sorted(
    {
        position.label
        for edition in yearly_return.EDITIONS
        for position in edition.positions
        if not isinstance(position.source, yearly_return.Unavailable)
        and f"report.line.{position.label}" not in mail_text.ENGLISH
    }
):
    raise RuntimeError(f"These yearly return lines have no name in mail_text: {_nameless}")

#: Each report's switch on an account.
SWITCHES: Final[Mapping[ReportKind, InstrumentedAttribute[bool]]] = {
    ReportKind.MONTHLY: User.report_monthly,
    ReportKind.WEEKLY: User.report_weekly,
    ReportKind.YEARLY: User.report_yearly,
}


# ── What each report holds ───────────────────────────────────────────────────


@dataclass(frozen=True)
class Figure:
    """One overview tile: its reading, and each period it is set beside; none for a figure of now."""

    metric: StatisticsMetric
    reading: analytics.Reading
    compared: tuple[analytics.Reading, ...] = ()


@dataclass(frozen=True)
class Monthly:
    """The monthly report: `month` is the first day of the month closed."""

    month: date
    figures: tuple[Figure, ...]
    currency: str | None
    overdue: analytics.Reading
    charged: analytics.Reading
    settled: analytics.Reading
    #: The public titles lent most, with their loans in the month.
    top: tuple[tuple[str, int], ...]
    archived_at: datetime | None
    #: The ticker's chores whose last run failed.
    failing: tuple[str, ...]
    storage_bytes: int


@dataclass(frozen=True)
class Weekly:
    """The weekly report: `start` is the Monday the week closed began."""

    start: date
    issues: analytics.Reading
    returns: analytics.Reading
    ready: int
    holds: int
    overdue: int


@dataclass(frozen=True)
class Filed:
    """One line of the yearly return holding a computed value, as the yearly report sets it out."""

    position: yearly_return.Position
    value: int
    #: The computed value covers the whole year.
    complete: bool


@dataclass(frozen=True)
class Yearly:
    """The yearly report: the closed year's return as computed, and where an admin completes it."""

    year: int
    #: The lines of both sheets holding a computed value and none typed in, in the forms' order.
    lines: tuple[Filed, ...]
    #: How many lines of the return hold no value at all yet.
    waiting: int
    #: The currency the money lines count whole units of, or None.
    currency: str | None
    #: The return's page for the year, or None where the library set no web address.
    link: mail_text.Link | None


# ── The periods ──────────────────────────────────────────────────────────────


def _closed_month(today: date) -> analytics.Period:
    return analytics.period(StatisticsPeriod.MONTH, today.replace(day=1) - timedelta(days=1), None, None)


def _closed_week(today: date) -> analytics.Period:
    sunday = today - timedelta(days=today.weekday() + 1)
    return analytics.period(StatisticsPeriod.WEEK, sunday, None, None)


def _closed_year(today: date) -> analytics.Period | None:
    """None on 1 January: the year closed is reported from the 2nd, after its last day's snapshot."""
    if (today.month, today.day) == (1, 1):
        return None
    return analytics.period(StatisticsPeriod.YEAR, date(today.year - 1, 1, 1), None, None)


#: The period whose report is owed on `today`: the last one closed, or None.
_CLOSED: Final[Mapping[ReportKind, Callable[[date], analytics.Period | None]]] = {
    ReportKind.MONTHLY: _closed_month,
    ReportKind.WEEKLY: _closed_week,
    ReportKind.YEARLY: _closed_year,
}


# ── Who is owed a report, and the claim ──────────────────────────────────────
# `REPORT_MAIL_SENT` holds, per kind, the period claimed, the day it was
# claimed and the admins whose send failed that day:
# `{"monthly": {"period": "2026-11-01", "day": "2026-12-01", "retry": [4]}}`.


def _record(db: Session, kind: ReportKind) -> Mapping[str, Any]:
    recorded = settings_store.get_json(db, SettingKey.REPORT_MAIL_SENT).get(kind.value)
    return recorded if isinstance(recorded, dict) else {}


def _retrying(record: Mapping[str, Any], today: date) -> frozenset[int]:
    """The admins put back on `today`: none on any later day (owner, Q296)."""
    if record.get("day") != today.isoformat():
        return frozenset()
    return frozenset(record.get("retry", ()))


def _write(db: Session, kind: ReportKind, span: analytics.Period, day: date, retry: Collection[int]) -> None:
    """Record `kind`'s claim, and commit (`settings_store.set_json`)."""
    sent = settings_store.get_json(db, SettingKey.REPORT_MAIL_SENT)
    claim = {"period": span.start.isoformat(), "day": day.isoformat(), "retry": sorted(retry)}
    settings_store.set_json(db, SettingKey.REPORT_MAIL_SENT, {**sent, kind.value: claim})


def owed(db: Session, kind: ReportKind, span: analytics.Period, today: date) -> list[tuple[int, str]]:
    """Whom `kind`'s report over `span` goes to on a run `today`, by id with the address.

    Every recipient while the period is unclaimed; once claimed, those whose
    send failed earlier the same day; nobody after that day.
    """
    record = _record(db, kind)
    if record.get("period") != span.start.isoformat():
        return recipients(db, kind)
    retry = _retrying(record, today)
    return [(user_id, to) for user_id, to in recipients(db, kind) if user_id in retry] if retry else []


def _claim(
    db: Session, kind: ReportKind, span: analytics.Period, today: date, ids: Iterable[int]
) -> frozenset[int]:
    """Take `ids` for `span`, and commit: those of them no other run has taken.

    **Reread here, with no await between the read and the write**: a run
    started earlier, or the external run beside the ticker, may have claimed
    since `owed` read, and what it took is not this run's to send. An
    unclaimed period is claimed whole, even with no `ids`, so an admin who
    switches a report on later gets the next period's, not this one.
    """
    # The commit expires the record, so the reread reaches the database.
    # Without it, wherever this session still holds the row, `db.get` answers
    # from the identity map, and a claim another session wrote since is not
    # seen: its admins are mailed twice. Nothing is pending: the build only reads.
    db.commit()
    record = _record(db, kind)
    if record.get("period") != span.start.isoformat():
        _write(db, kind, span, today, ())
        return frozenset(ids)
    retry = _retrying(record, today)
    taken = retry.intersection(ids)
    if taken:
        _write(db, kind, span, today, retry - taken)
    return taken


def _put_back(
    db: Session, kind: ReportKind, span: analytics.Period, today: date, failed: frozenset[int]
) -> None:
    """Put the admins whose send failed back for a later run `today`, where the claim is still today's."""
    record = _record(db, kind)
    still = record.get("period") == span.start.isoformat() and record.get("day") == today.isoformat()
    if failed and still:
        _write(db, kind, span, today, _retrying(record, today) | failed)


# ── The figures ──────────────────────────────────────────────────────────────


def _figures(
    db: Session, chosen: analytics.Period, before: tuple[analytics.Period, ...], now: datetime
) -> tuple[Figure, ...]:
    """The overview tiles over `chosen`, each set beside each of `before` as `analytics.overview` sets it.

    The overview's own rule decides which figure has a comparison, so a
    figure of the state now carries none here as on the page.
    """
    views = (analytics.overview(db, chosen, span, now, admin=True).tiles for span in before)
    return tuple(
        Figure(
            tiles[0].metric,
            tiles[0].reading,
            tuple(tile.compared for tile in tiles if tile.compared is not None),
        )
        for tiles in zip(*views, strict=True)
    )


def _failing(db: Session) -> tuple[str, ...]:
    beats = settings_store.heartbeats(db).items()
    return tuple(sorted(ticker.value for ticker, beat in beats if not beat.ok))


def monthly(db: Session, span: analytics.Period, now: datetime) -> Monthly:
    """The monthly report over `span`, a calendar month."""
    before = tuple(
        analytics.compared_with(StatisticsPeriod.MONTH, span, comparison)
        for comparison in (StatisticsComparison.PREVIOUS, StatisticsComparison.LAST_YEAR)
    )
    extra = (StatisticsMetric.FEES_CHARGED, StatisticsMetric.FEES_SETTLED, StatisticsMetric.STORAGE)
    read = analytics.readings(db, span, now, (*extra, StatisticsMetric.OVERDUE_NOW))
    return Monthly(
        month=span.start,
        figures=_figures(db, span, tuple(period for period in before if period is not None), now),
        currency=fees.currency(db),
        overdue=read[StatisticsMetric.OVERDUE_NOW],
        charged=read[StatisticsMetric.FEES_CHARGED],
        settled=read[StatisticsMetric.FEES_SETTLED],
        top=analytics.most_lent_titles(db, span, now, TOP_TITLES),
        archived_at=settings_store.backups(db).archived_at,
        failing=_failing(db),
        storage_bytes=read[StatisticsMetric.STORAGE].value,
    )


def weekly(db: Session, span: analytics.Period, now: datetime) -> Weekly:
    """The weekly report over `span`, a week from Monday: live counts until A13's figures (owner, Q294)."""
    metrics = (StatisticsMetric.ISSUES, StatisticsMetric.RETURNS, StatisticsMetric.OVERDUE_NOW)
    read = analytics.readings(db, span, now, metrics)
    return Weekly(
        start=span.start,
        issues=read[StatisticsMetric.ISSUES],
        returns=read[StatisticsMetric.RETURNS],
        ready=lending.inbox_counts(Shelf.of_the_library(db), now)[InboxTab.ON_THE_COUNTER],
        holds=lending.count_waiting(db, now),
        overdue=read[StatisticsMetric.OVERDUE_NOW].value,
    )


def yearly(db: Session, span: analytics.Period, now: datetime) -> Yearly:
    """The yearly report over `span`, a calendar year: its return, as `yearly_return.read` reads it."""
    found = yearly_return.read(db, span.start.year, now)
    address = settings_store.get_raw(db, SettingKey.LIBRARY_WEB_ADDRESS).strip()
    return Yearly(
        year=found.year,
        lines=tuple(
            Filed(line.position, line.value, line.complete)
            for line in found.lines
            if line.mark is ReturnMark.COMPUTED and line.value is not None
        ),
        waiting=sum(line.value is None for line in found.lines),
        currency=found.currency,
        link=mail_text.link(f"{address}{RETURN_PATH}?year={found.year}") if address else None,
    )


# ── The words ────────────────────────────────────────────────────────────────

Written = tuple[mail_text.Said, mail_text.Said]


def _number(voice: mail_text.Voice, value: int, currency: str | None) -> mail_text.ReportValue:
    return value if currency is None else mail_text.amount(voice, value, currency)


def _value(voice: mail_text.Voice, reading: analytics.Reading, currency: str | None) -> mail_text.ReportValue:
    """A figure as a field: withheld where it hides a small group, marked where it is partial.

    `currency` is the library's for a money figure, and None otherwise.
    """
    if reading.value_hidden:
        return mail_text.say(voice, "report.withheld")
    shown = _number(voice, reading.value, currency)
    return shown if reading.complete else mail_text.say(voice, "report.partial", value=shown)


def _currency_of(figure: Figure, currency: str | None) -> str | None:
    return currency if figure.metric in _MONEY else None


def _name(voice: mail_text.Voice, figure: Figure) -> mail_text.Said:
    return mail_text.say(voice, f"report.tile.{figure.metric.value}")


def _figure_line(voice: mail_text.Voice, figure: Figure, currency: str | None) -> mail_text.Said:
    """One tile's line: `report.figure` for a figure of the state now, else the monthly comparison."""
    money = _currency_of(figure, currency)
    value = _value(voice, figure.reading, money)
    tile = _name(voice, figure)
    if not figure.compared:
        return mail_text.say(voice, "report.figure", tile=tile, value=value)
    first, *rest = (_value(voice, reading, money) for reading in figure.compared)
    return mail_text.say(
        voice, "report.monthly.compared", tile=tile, value=value, previous=first, year_ago=rest[0]
    )


def _month_name(voice: mail_text.Voice, first: date) -> mail_text.Said:
    month = mail_text.say(voice, f"month.{first.month}")
    return mail_text.say(voice, "report.monthly.month", month=month, year=first.year)


def _overdue_line(voice: mail_text.Voice, overdue: analytics.Reading) -> mail_text.Said:
    band = dict(overdue.parts)
    return mail_text.say(
        voice,
        "report.monthly.overdue",
        days_1_7=band["1_7"],
        days_8_30=band["8_30"],
        days_31_90=band["31_90"],
        days_over_90=band[analytics.OVER_90],
    )


def _fees_line(voice: mail_text.Voice, report: Monthly) -> mail_text.Said:
    charged = _value(voice, report.charged, report.currency)
    settled = _value(voice, report.settled, report.currency)
    return mail_text.say(voice, "report.monthly.fees", charged=charged, settled=settled)


def _top_lines(voice: mail_text.Voice, top: tuple[tuple[str, int], ...]) -> list[mail_text.Line]:
    if not top:
        return [mail_text.say(voice, "report.monthly.noTopTitles")]
    entries = (_top_entry(voice, title, loans) for title, loans in top)
    return [mail_text.say(voice, "report.monthly.topTitles"), *entries]


def _top_entry(voice: mail_text.Voice, title: str, loans: int) -> mail_text.Said:
    named = mail_text.datum(title) if title else mail_text.say(voice, "overdue.untitled")
    return mail_text.say(voice, "report.monthly.topEntry", title=named, loans=loans)


def _system_lines(voice: mail_text.Voice, report: Monthly) -> list[mail_text.Line]:
    failing = (
        [mail_text.say(voice, "report.monthly.failing", chores=mail_text.datum(", ".join(report.failing)))]
        if report.failing
        else []
    )
    megabytes = round(report.storage_bytes / 1_000_000)
    storage = mail_text.say(voice, "report.monthly.storage", megabytes=megabytes)
    return [_archive_line(voice, report.archived_at), *failing, storage]


def _archive_line(voice: mail_text.Voice, archived_at: datetime | None) -> mail_text.Said:
    if archived_at is None:
        return mail_text.say(voice, "report.monthly.noArchive")
    return mail_text.say(voice, "report.monthly.archive", date=mail_text.long_date(voice, archived_at.date()))


def monthly_mail_text(voice: mail_text.Voice, report: Monthly) -> Written:
    """The monthly report's subject and text. The preview writes through this too."""
    month = _month_name(voice, report.month)
    figures = [_figure_line(voice, figure, report.currency) for figure in report.figures]
    body = [
        mail_text.say(voice, "report.monthly.intro", month=month),
        "",
        *figures,
        "",
        _overdue_line(voice, report.overdue),
        _fees_line(voice, report),
        "",
        *_top_lines(voice, report.top),
        "",
        *_system_lines(voice, report),
    ]
    return mail_text.say(voice, "report.monthly.subject", month=month), mail_text.lines(body)


def weekly_mail_text(voice: mail_text.Voice, report: Weekly) -> Written:
    """The weekly report's subject and text. The preview writes through this too."""
    start = mail_text.long_date(voice, report.start)
    body = mail_text.say(
        voice,
        "report.weekly.body",
        start=start,
        last=mail_text.long_date(voice, report.start + timedelta(days=6)),
        issues=_value(voice, report.issues, None),
        returns=_value(voice, report.returns, None),
        ready=report.ready,
        holds=report.holds,
        overdue=report.overdue,
    )
    return mail_text.say(voice, "report.weekly.subject", start=start), body


#: How the CSV names each sheet: the forms' own names, never translated.
_SHEETS: Final[Mapping[ReturnSheet, str]] = {ReturnSheet.DBS: "DBS", ReturnSheet.ISO: "ISO 2789"}


def _line_name(voice: mail_text.Voice, filed: Filed) -> mail_text.Said:
    return mail_text.say(voice, f"report.line.{filed.position.label}")


def _hundredths(voice: mail_text.Voice, value: int) -> str:
    """A full time equivalent, stored in hundredths, to two places with the reader's decimal point.

    Integer arithmetic, so 2.5 posts is never written 2.4999. Without it the
    mail and the CSV give 250 where the form and the page say 2.50.
    """
    whole, part = divmod(value, 100)
    point = "," if voice.locale is Locale.DE else "."
    return f"{whole}{point}{part:02d}"


def _filed_value(voice: mail_text.Voice, filed: Filed, currency: str | None) -> mail_text.ReportValue:
    """A line's value in its unit: whole units of `currency`, posts to two places, marked where partial."""
    shown: mail_text.ReportValue
    if filed.position.unit is ReturnUnit.MONEY and currency is not None:
        minor = filed.value * 10 ** exponent(currency)
        shown = mail_text.amount(voice, minor, currency)
    elif filed.position.unit is ReturnUnit.FTE:
        shown = mail_text.datum(_hundredths(voice, filed.value))
    else:
        shown = filed.value
    return shown if filed.complete else mail_text.say(voice, "report.partial", value=shown)


def _filed_line(voice: mail_text.Voice, filed: Filed, currency: str | None) -> mail_text.Said:
    """A DBS line under its form number; an ISO line by its sheet, whose figures are named, not numbered."""
    tile = _line_name(voice, filed)
    value = _filed_value(voice, filed, currency)
    if filed.position.sheet is ReturnSheet.ISO:
        return mail_text.say(voice, "report.yearly.isoLine", tile=tile, value=value)
    position = mail_text.datum(filed.position.key)
    return mail_text.say(voice, "report.yearly.line", position=position, tile=tile, value=value)


def yearly_mail_text(voice: mail_text.Voice, report: Yearly) -> Written:
    """The yearly report's subject and text; its CSV is `yearly_csv`. The preview writes through this too."""
    figures = [_filed_line(voice, filed, report.currency) for filed in report.lines]
    where = (
        mail_text.say(voice, "report.yearly.whereLink", link=report.link)
        if report.link is not None
        else mail_text.say(voice, "report.yearly.whereNoLink")
    )
    body: list[mail_text.Line] = [
        mail_text.say(voice, "report.yearly.intro", year=report.year),
        "",
        *figures,
        "",
        mail_text.say(voice, "report.yearly.waiting", count=report.waiting),
        where,
    ]
    return mail_text.say(voice, "report.yearly.subject", year=report.year), mail_text.lines(body)


# ── The yearly CSV ───────────────────────────────────────────────────────────

#: Characters a spreadsheet reads at the start of a cell as a formula. A line's
#: name is the library's own text, which an admin may write.
_FORMULA_LEADS: Final = frozenset("=+-@\t\r")


def _inert(text: str) -> str:
    return f"'{text}" if text[:1] in _FORMULA_LEADS else text


def _row(voice: mail_text.Voice, filed: Filed, currency: str | None) -> list[str]:
    money = currency if filed.position.unit is ReturnUnit.MONEY else None
    return [
        _SHEETS[filed.position.sheet],
        filed.position.key,
        _inert(_line_name(voice, filed)),
        _hundredths(voice, filed.value) if filed.position.unit is ReturnUnit.FTE else str(filed.value),
        money or "",
        "" if filed.complete else _inert(mail_text.say(voice, "report.yearly.csvPartial")),
    ]


def yearly_csv(voice: mail_text.Voice, report: Yearly) -> bytes:
    """The yearly report's computed lines as CSV a spreadsheet opens as it is, in the forms' order.

    **German gets semicolons**, which is what Excel there opens, and a byte
    order mark leads, or Excel reads UTF 8 as the machine's old code page: the
    frontend's `lib/csv.ts` rule. Every value is a whole number, money in
    whole units of the currency, except a full time equivalent, which is
    written to two places with the reader's decimal point: a comma in German,
    which the semicolons leave free.
    """
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";" if voice.locale is Locale.DE else ",", lineterminator="\r\n")
    header = ("csvSheet", "csvPosition", "csvLine", "csvValue", "csvCurrency", "csvNote")
    writer.writerow([_inert(mail_text.say(voice, f"report.yearly.{name}")) for name in header])
    writer.writerows(_row(voice, filed, report.currency) for filed in report.lines)
    return ("\ufeff" + out.getvalue()).encode()


# ── The run ──────────────────────────────────────────────────────────────────

Sendable = tuple[mail_text.Said, mail_text.Said, tuple[mailer.Attachment, ...]]


def _monthly_mail(db: Session, voice: mail_text.Voice, span: analytics.Period, now: datetime) -> Sendable:
    return (*monthly_mail_text(voice, monthly(db, span, now)), ())


def _weekly_mail(db: Session, voice: mail_text.Voice, span: analytics.Period, now: datetime) -> Sendable:
    return (*weekly_mail_text(voice, weekly(db, span, now)), ())


def _yearly_mail(db: Session, voice: mail_text.Voice, span: analytics.Period, now: datetime) -> Sendable:
    report = yearly(db, span, now)
    attached = mailer.Attachment(YEARLY_FILE.format(year=report.year), yearly_csv(voice, report))
    return (*yearly_mail_text(voice, report), (attached,))


Mailing = Callable[[Session, mail_text.Voice, analytics.Period, datetime], Sendable]

_MAILS: Final[Mapping[ReportKind, Mailing]] = {
    ReportKind.MONTHLY: _monthly_mail,
    ReportKind.WEEKLY: _weekly_mail,
    ReportKind.YEARLY: _yearly_mail,
}


def recipients(db: Session, kind: ReportKind) -> list[tuple[int, str]]:
    """Each admin who switched `kind` on and has a verified address, by id: who the report goes to.

    **Admins alone** (design section 6): a report carries money and patron
    counts no member reads on the page. **Verified alone** (owner, Q297): the
    same figures sent to a mailbox nobody showed is theirs. An address that is
    no address is left out rather than refused at the server.
    """
    rows = db.execute(
        select(User.id, User.email)
        .where(
            User.is_admin.is_(True),
            SWITCHES[kind].is_(True),
            User.email.is_not(None),
            User.email_verified_at.is_not(None),
        )
        .order_by(User.id)
    )
    return [(user_id, email) for user_id, email in rows if email and mailer.looks_like_address(email)]


async def _send(db: Session, kind: ReportKind, user_id: int, to: str, mail: Sendable) -> bool:
    """Send one report to one admin through `notifications.send_mail`, and whether it went.

    Never raises but for a cancellation. **The error's type alone is
    logged**, for `notifications._run_sender`'s reason: an SMTP refusal
    carries the address.
    """
    subject, text, attachments = mail
    try:
        await notifications.send_mail(db, subject, text, to=to, attachments=attachments)
    except Exception as error:  # noqa: BLE001  one admin's failure is not the others'
        reason = type(error).__name__
        logger.warning(
            "The %s report did not reach an admin: %s",
            kind.value,
            reason,
            extra=logs.event("report_mail.failed", report=kind, user_id=user_id, error_type=reason),
        )
        return False
    sent = logs.event("report_mail.sent", report=kind, user_id=user_id)
    logger.info("Sent the %s report", kind.value, extra=sent)
    return True


def _count(db: Session, kind: ReportKind, sent: Iterable[bool], now: datetime) -> None:
    """Count each report sent or failed after every send, its kind as the detail."""
    detail = tallies.Dims(detail=kind.value)
    for went in sent:
        tallies.count(db, tallies.Measure.REPORT_SENT if went else tallies.Measure.REPORT_FAILED, now, detail)


async def send_report(
    db: Session, kind: ReportKind, span: analytics.Period, today: date, now: datetime
) -> None:
    """Mail `kind`'s report over `span` to each admin it is `owed` to on `today`, and count the sends.

    **Built, then claimed, then sent.** A build that raises claims nothing, so
    the next run builds it again; the build has no side effect, so building
    first keeps every admin to one copy. Written once, in the library's
    language, for every recipient, and built only where somebody receives it.
    """
    to = owed(db, kind, span, today)
    mail = _MAILS[kind](db, mail_text.voice(db), span, now) if to else None
    taken = _claim(db, kind, span, today, (user_id for user_id, _ in to))
    if mail is None or not taken:
        return
    went = {
        user_id: await _send(db, kind, user_id, address, mail) for user_id, address in to if user_id in taken
    }
    # Put back first, since `_put_back` commits: a tally that raises after it
    # then loses only the counts, never the failed admins' retry.
    _put_back(db, kind, span, today, frozenset(user_id for user_id, ok in went.items() if not ok))
    _count(db, kind, went.values(), now)
    db.commit()


async def run(db: Session, now: datetime) -> None:
    """Send each report owed at `now`, naive UTC, on its day in the library's zone.

    **A report that raises leaves the others to go out**, then the first
    error is raised for the ticker to log: a build that fails every time would
    otherwise hold back every report after it, since nothing it raised was
    claimed.
    """
    today = analytics.today(db, now)
    failures: list[Exception] = []
    for kind, close in _CLOSED.items():
        span = close(today)
        if span is None:
            continue
        try:
            await send_report(db, kind, span, today, now)
        except Exception as error:  # noqa: BLE001  raised below, after the other reports
            db.rollback()
            failures.append(error)
    if failures:
        raise failures[0]


async def tick(db: Session, now: datetime) -> bool:
    """One run on the ticker's beat, as a chore (`notifications.Chore`), and whether it succeeded.

    The ticker hands it a session and commits after it; a run that raises is
    logged there and beats as failed, so nothing is caught here.
    """
    await run(db, now)
    return True
