"""Visits counted at the door: the only writer of `visit_days` and `visit_months`.

**No system here sees a visit** (owner, Q221 B): a loan, a Lectern sign in and a
catalogue search are none, and an estimate from them would be filed as a fact.
So the counts come from outside, typed in by an admin per day or per month, or
read from a door counter's file. `analytics` reads them (HRS5).

**One month is counted one way.** A month typed in whole holds no day row, and
a month holding a day row takes no whole total, so no reader sums a month twice
or has to choose between two answers. The second way is refused, naming the
month, and the admin removes the first. **Every write takes the month's row
before it reads** (`_hold`), so two writers of one month cannot each find the
other's way empty.

**A counter's file is all or nothing**: a malformed line, a day twice, a day
not yet begun or a month counted whole refuses the whole file, naming the line,
and writes nothing. Its size is bounded before it is read, at the door
(`middleware._limit_for`) and again here, and its rows while it is read.
"""

import logging
import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Final

from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session

from analytics import CUSTOM_DAYS_MAX, DAYS
from database import log_on_commit
from enums import VisitSource
from models import VISITS_A_DAY_MAX, VisitDay, VisitMonth

logger = logging.getLogger("endpaper.visits")

#: The largest counter file read. Ten years of `YYYY-MM-DD,visits` lines with a
#: header fit in half of it.
IMPORT_BYTES_MAX: Final = 128 * 1024
#: The most days one file may carry: ten years, the longest period the page reads.
IMPORT_ROWS_MAX: Final = CUSTOM_DAYS_MAX

#: A day as a counter writes it. `date.fromisoformat` alone also takes
#: `20261102` and week dates, which no counter export means.
_DAY: Final = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)
_VISITS: Final = re.compile(r"\d{1,6}", re.ASCII)
#: A counter exports with a comma, a semicolon where the comma is the decimal
#: mark, or a tab.
_SEPARATOR: Final = re.compile(r"[,;\t]")
#: The line ends an editor counts. `str.splitlines` also breaks at a form feed,
#: a vertical tab and five more, so the line a refusal named would not be the
#: line the admin finds.
_LINE_END: Final = re.compile(r"\r\n|\r|\n")
#: A first line is a header only where it does not start with a digit: one that
#: does is a day, and a malformed day is refused rather than passed over.
_DATA: Final = re.compile(r"[0-9]")

#: Takes one month's row, creating it with no total, and holds it to the
#: commit: Postgres holds the inserted row, or the row a conflict updates, and
#: SQLite serialises writers from a transaction's first write. Without it two
#: writers of one month each read the other's table empty and both commit, and
#: the month is summed twice. `DO UPDATE` rather than `DO NOTHING`, which takes
#: no lock on a row already there. Portable as written, like the tally upserts.
_HOLD: Final = text(
    "INSERT INTO visit_months (year, month) VALUES (:year, :month)"
    " ON CONFLICT (year, month) DO UPDATE SET year = excluded.year"
)


class VisitsRefused(ValueError):
    """A counter file this module will not read, or an entry it will not write."""


class MonthCountedWhole(VisitsRefused):
    """A day entered into a month already typed in as one total."""

    def __init__(self, year: int, month: int) -> None:
        super().__init__(f"{year:04d}-{month:02d} is counted as one total; remove it to count its days.")
        self.year, self.month = year, month


class MonthCountedByDay(VisitsRefused):
    """A whole total entered for a month already holding days."""

    def __init__(self, year: int, month: int) -> None:
        super().__init__(f"{year:04d}-{month:02d} is counted by day; remove its days to count it whole.")
        self.year, self.month = year, month


@dataclass(frozen=True)
class Counted:
    """One day's visits as a counter's file gave them."""

    day: date
    visits: int


@dataclass(frozen=True)
class DayEntry:
    """One day's visits as stored, and how they came."""

    day: date
    visits: int
    source: VisitSource


@dataclass(frozen=True)
class MonthEntry:
    """One month's visits as entered: a whole total, or the days counted in it.

    `whole` is None where the month was not typed in whole; `days` is how many
    of its days hold a count, and `counted` their sum.
    """

    month: int
    whole: int | None
    days: int
    counted: int


@dataclass(frozen=True)
class Year:
    """What was entered for one year: each month, and each day counted."""

    year: int
    months: tuple[MonthEntry, ...]
    days: tuple[DayEntry, ...]


# ── Entering by hand ──────────────────────────────────────────────────────────


def enter_day(db: Session, day: date, visits: int, admin_id: int, now: datetime) -> None:
    """Set one day's visits, typed in. Raises `MonthCountedWhole` where its month is."""
    _hold(db, [day])
    _refuse_counted_whole(db, [day])
    _set_day(db, db.get(VisitDay, day), Counted(day, visits), VisitSource.HAND, admin_id, now)
    log_on_commit(
        db, logger, "Entered a day's visits", "visits.day_entered", day=day.isoformat(), admin_id=admin_id
    )


def enter_month(db: Session, year: int, month: int, visits: int, admin_id: int, now: datetime) -> None:
    """Set one month's visits as one total. Raises `MonthCountedByDay` where a day of it holds a count."""
    first, end = _month_span(year, month)
    _hold(db, [first])
    if _existing(db, first, end, before_end=True):
        raise MonthCountedByDay(year, month)
    db.execute(
        update(VisitMonth)
        .where(VisitMonth.year == year, VisitMonth.month == month)
        .values(visits=visits, entered_at=now, entered_by_user_id=admin_id)
    )
    log_on_commit(
        db,
        logger,
        "Entered a month's visits",
        "visits.month_entered",
        year=year,
        month=month,
        admin_id=admin_id,
    )


def forget_day(db: Session, day: date, admin_id: int) -> None:
    """Remove one day's count, whoever entered it. No row is no change."""
    db.execute(delete(VisitDay).where(VisitDay.day == day))
    log_on_commit(
        db, logger, "Removed a day's visits", "visits.day_removed", day=day.isoformat(), admin_id=admin_id
    )


def forget_month(db: Session, year: int, month: int, admin_id: int) -> None:
    """Remove one month's whole total. Its days, if it has any, stay."""
    db.execute(delete(VisitMonth).where(VisitMonth.year == year, VisitMonth.month == month))
    log_on_commit(
        db,
        logger,
        "Removed a month's visits",
        "visits.month_removed",
        year=year,
        month=month,
        admin_id=admin_id,
    )


# ── A counter's file ──────────────────────────────────────────────────────────


def parse(content: bytes, today: date) -> list[Counted]:
    """The days a counter's file counts, in its order.

    One day a line, `YYYY-MM-DD` and a whole count, split by a comma, a
    semicolon or a tab; blank lines are passed over, and a first line that
    does not start with a digit is read as a header. Raises `VisitsRefused`,
    naming the line, for a file over `IMPORT_BYTES_MAX` or `IMPORT_ROWS_MAX`,
    not UTF-8, a line that is not a day and a count, a count over
    `VISITS_A_DAY_MAX`, a day twice, a day after `today` or outside
    `analytics.DAYS`, and a file with no day at all.
    """
    if len(content) > IMPORT_BYTES_MAX:
        raise VisitsRefused(f"A counter file is at most {IMPORT_BYTES_MAX // 1024} KB.")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise VisitsRefused("A counter file is UTF-8 text.") from None
    counted: list[Counted] = []
    seen: set[date] = set()
    lines = _lines(text)
    first = lines[0][0] if lines else 0
    for number, fields in lines:
        row = _row(number, fields, header_allowed=number == first)
        if row is None:
            continue
        _refuse_the_day(number, row.day, today, seen)
        seen.add(row.day)
        counted.append(row)
        if len(counted) > IMPORT_ROWS_MAX:
            raise VisitsRefused(f"A counter file carries at most {IMPORT_ROWS_MAX} days.")
    if not counted:
        raise VisitsRefused("The file counts no day.")
    return counted


def _lines(text: str) -> list[tuple[int, list[str]]]:
    """Each line that holds anything, by its number from 1, split into its fields."""
    return [
        (number, [field.strip() for field in _SEPARATOR.split(line.strip())])
        for number, line in enumerate(_LINE_END.split(text), start=1)
        if line.strip()
    ]


def _row(number: int, fields: list[str], *, header_allowed: bool) -> Counted | None:
    """The line read as a day and a count, None for a header, else refused."""
    day = _day(fields[0]) if len(fields) == 2 else None
    if day is None and header_allowed and not _DATA.match(fields[0].lstrip('"')):
        return None
    if day is None:
        raise VisitsRefused(f"Line {number} is not a day as YYYY-MM-DD and a count.")
    if not _VISITS.fullmatch(fields[1]) or int(fields[1]) > VISITS_A_DAY_MAX:
        raise VisitsRefused(f"Line {number}: a day's count is a whole number up to {VISITS_A_DAY_MAX}.")
    return Counted(day, int(fields[1]))


def _day(field: str) -> date | None:
    if not _DAY.fullmatch(field):
        return None
    try:
        return date.fromisoformat(field)
    except ValueError:
        return None


def _refuse_the_day(number: int, day: date, today: date, seen: set[date]) -> None:
    first, final = DAYS
    if not first <= day <= final:
        raise VisitsRefused(f"Line {number}: a day lies between {first.isoformat()} and {final.isoformat()}.")
    if day > today:
        raise VisitsRefused(f"Line {number}: {day.isoformat()} has not come yet.")
    if day in seen:
        raise VisitsRefused(f"Line {number}: {day.isoformat()} is counted twice in the file.")


def import_days(db: Session, rows: list[Counted], admin_id: int | None, now: datetime) -> None:
    """Set each day's visits from a counter's file, replacing what a day held.

    `admin_id` is None where the door counter posted it. Raises
    `MonthCountedWhole`, writing nothing, where any day falls in a month typed
    in whole.
    """
    days = [row.day for row in rows]
    _hold(db, days)
    _refuse_counted_whole(db, days)
    held = {entry.day: entry for entry in _existing(db, min(days), max(days))}
    for row in rows:
        _set_day(db, held.get(row.day), row, VisitSource.COUNTER, admin_id, now)
    log_on_commit(
        db,
        logger,
        "Imported a counter's visits",
        "visits.imported",
        days=len(rows),
        first=min(days).isoformat(),
        last=max(days).isoformat(),
        admin_id=admin_id,
    )


# ── Reading back what was entered ─────────────────────────────────────────────


def year(db: Session, number: int) -> Year:
    """What was entered for one year, for the form that enters it: every month, and each day counted."""
    first, end = date(number, 1, 1), date(number + 1, 1, 1)
    days = tuple(
        DayEntry(row.day, row.visits, row.source) for row in _existing(db, first, end, before_end=True)
    )
    whole = {
        row.month: row.visits
        for row in db.scalars(
            select(VisitMonth).where(VisitMonth.year == number, VisitMonth.visits.is_not(None))
        ).all()
    }
    months = tuple(_month_entry(month, whole.get(month), days) for month in range(1, 13))
    return Year(number, months, days)


def _month_entry(month: int, whole: int | None, days: tuple[DayEntry, ...]) -> MonthEntry:
    inside = [entry.visits for entry in days if entry.day.month == month]
    return MonthEntry(month, whole, len(inside), sum(inside))


# ── Private helpers ───────────────────────────────────────────────────────────


def _month_span(year: int, month: int) -> tuple[date, date]:
    """The month's first day and the first day after it."""
    index = year * 12 + month
    return date(year, month, 1), date(index // 12, index % 12 + 1, 1)


def _hold(db: Session, days: list[date]) -> None:
    """Take the row of each month `days` fall in, in one order, before anything is read.

    Ascending, so two writers holding several months cannot each hold one the
    other waits on. **First, before any read**: SQLite serialises from the
    first write, so a read before it could still find the other writer's way
    empty.
    """
    months = sorted({(day.year, day.month) for day in days})
    db.execute(_HOLD, [{"year": year, "month": month} for year, month in months])


def _existing(db: Session, first: date, last: date, *, before_end: bool = False) -> list[VisitDay]:
    """The day rows from `first` to `last`, inclusive, or to the day before it with `before_end`."""
    upper = VisitDay.day < last if before_end else VisitDay.day <= last
    return list(db.scalars(select(VisitDay).where(VisitDay.day >= first, upper).order_by(VisitDay.day)).all())


def _refuse_counted_whole(db: Session, days: list[date]) -> None:
    """Raise `MonthCountedWhole` for the first month of `days` typed in as one total."""
    wanted = sorted({day.year * 12 + day.month for day in days})
    clash = db.execute(
        select(VisitMonth.year, VisitMonth.month)
        .where((VisitMonth.year * 12 + VisitMonth.month).in_(wanted), VisitMonth.visits.is_not(None))
        .order_by(VisitMonth.year, VisitMonth.month)
        .limit(1)
    ).first()
    if clash is not None:
        raise MonthCountedWhole(clash.year, clash.month)


def _set_day(
    db: Session,
    row: VisitDay | None,
    counted: Counted,
    source: VisitSource,
    admin_id: int | None,
    now: datetime,
) -> None:
    if row is None:
        row = VisitDay(day=counted.day)
        db.add(row)
    row.visits, row.source, row.entered_at, row.entered_by_user_id = counted.visits, source, now, admin_id
