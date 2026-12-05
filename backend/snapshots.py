"""The month end snapshots: what the library held, who was on its register,
the hours it kept and what it was owed, at each month end.

**The only writer of `stock_months`, `register_months`, `hours_months`,
`balance_months` and their ledger `snapshot_months`**, as `reading.py` is of `user_books`;
`analytics` reads them. The tallies count events as they happen; these record
states, which no event sum gives back.

**Every count of copies starts at `Shelf.of_the_library`**, so a member's
private Book counts nowhere, and a copy on a restricted shelf is written with
`restricted` set so a member's figure can leave it out (`analytics`).

**Catch up.** `catch_up` runs on the hourly ticker (`main.lifespan`) and behind
`POST /api/statistics/snapshots` for a deployment running the ticker from cron.
It takes every month that ended since the last one in the ledger, at most
`CATCH_UP_MONTHS_MAX`. A month taken more than `ON_TIME` after it ended, or
behind a later one, is marked reconstructed: its state was read later, filtered
by the timestamps the rows carry, and a copy trashed or a patron erased since is
missing from it. What was owed is the exception: the fee ledger reads any past
instant back exactly (`fees.outstanding_at`), so a late month's balances are
whole. The first run ever takes the month just ended alone: nothing
before it was watched.

**Kept forever** (owner, Q228): the rows name no person and no copy, and
nothing here or in any prune deletes one.
"""

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from typing import Any, Final, NamedTuple

from sqlalchemy import bindparam, case, exists, func
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

import fees
from enums import CollectionAccess, OwnershipStatus
from models import (
    LOCATION_MAX,
    BalanceMonth,
    Book,
    Collection,
    HoursMonth,
    Patron,
    PatronAccount,
    RegisterMonth,
    SnapshotMonth,
    StockMonth,
    outside_restricted,
)
from schemas.library import OpeningSpan
from shelf import Shelf

#: A key with no value: no collection, no category. The tallies' spelling, so
#: a reader joins the two families on one convention.
NONE_ID: Final = 0
#: A code with no value: no format, no condition, no currency.
NONE_CODE: Final = ""

#: The most months one catch up takes: ten years, the span a comparison across
#: years wants. A clock set decades ahead would otherwise write a row per month
#: in one transaction, on the ticker.
CATCH_UP_MONTHS_MAX: Final = 120

#: How long after a month ends its snapshot still reads as taken at the month
#: end. The ticker beats hourly, so a running server takes it within the hour;
#: a day covers a restart over midnight.
ON_TIME: Final = timedelta(days=1)


class Cut(StrEnum):
    """Which kind of `stock_months` row (`StockMonth`)."""

    #: Every library copy, split by every dimension.
    CELL = "cell"
    #: The owned stock, whole, restricted shelves included: an admin's total.
    HELD = "held"
    #: The owned stock, whole, without the restricted shelves: a member's.
    OPEN = "open"


@dataclass(frozen=True, order=True)
class Month:
    """One calendar month."""

    year: int
    month: int

    def after(self) -> Month:
        return Month(self.year + self.month // 12, self.month % 12 + 1)

    def first_day(self) -> date:
        return date(self.year, self.month, 1)

    def last_day(self) -> date:
        return self.after().first_day() - timedelta(days=1)


@dataclass(frozen=True)
class Taken:
    """One month in the ledger."""

    month: Month
    taken_at: datetime
    reconstructed: bool


def location_key(location: str | None) -> str:
    """A free text location folded to its key: blanks collapsed, case folded.

    `Book.location` is free text, so "Shelf A" and "shelf  a" are one place.
    Folded here rather than in SQL, whose `lower` folds only ASCII on SQLite.
    """
    return " ".join((location or "").split()).casefold()[:LOCATION_MAX]


def last_ended(db: Session, now: datetime) -> Month:
    """The latest month that has ended at `now`, naive UTC, in the library's zone."""
    today = now.replace(tzinfo=UTC).astimezone(fees.zone(db) or UTC).date()
    this = Month(today.year, today.month)
    return Month(this.year - 1, 12) if this.month == 1 else Month(this.year, this.month - 1)


def ledger(db: Session) -> list[Taken]:
    """Every month taken, oldest first: the coverage SYS5 draws."""
    rows = db.query(SnapshotMonth).order_by(SnapshotMonth.year, SnapshotMonth.month).all()
    return [Taken(Month(row.year, row.month), row.taken_at, row.reconstructed) for row in rows]


def catch_up(db: Session, now: datetime) -> None:
    """Take every month owed at `now`, naive UTC. The caller commits.

    The signature is `notifications.Purge`'s, so the ticker runs it on its beat
    in its own session and its own try. Two writers racing on one month both
    insert its ledger row, and the second fails on the key at flush or commit,
    leaving the first one's rows.
    """
    due = last_ended(db, now)
    for month in _owed(db, due):
        _take(db, month, now, reconstructed=month != due or now - _end_of(db, month) > ON_TIME)
        db.flush()


def _owed(db: Session, due: Month) -> list[Month]:
    """The months after the ledger's latest up to `due`, the latest
    `CATCH_UP_MONTHS_MAX` of them; `due` alone on a first run.

    The latest is read at or before `due`: a row a clock set ahead wrote would
    otherwise stop every snapshot until real time passed it.
    """
    latest = (
        db.query(SnapshotMonth.year, SnapshotMonth.month)
        .filter(
            (SnapshotMonth.year < due.year)
            | ((SnapshotMonth.year == due.year) & (SnapshotMonth.month <= due.month))
        )
        .order_by(SnapshotMonth.year.desc(), SnapshotMonth.month.desc())
        .first()
    )
    first = due if latest is None else Month(latest.year, latest.month).after()
    return list(_months(first, due))[-CATCH_UP_MONTHS_MAX:]


def _months(first: Month, last: Month) -> Iterator[Month]:
    month = first
    while month <= last:
        yield month
        month = month.after()


def _end_of(db: Session, month: Month) -> datetime:
    """The instant `month` ends in the library's zone, as naive UTC."""
    local = datetime.combine(month.after().first_day(), time(), tzinfo=fees.zone(db) or UTC)
    return local.astimezone(UTC).replace(tzinfo=None)


def _take(db: Session, month: Month, now: datetime, *, reconstructed: bool) -> None:
    """Write one month's ledger row and its four snapshots."""
    end = _end_of(db, month)
    db.add(SnapshotMonth(year=month.year, month=month.month, taken_at=now, reconstructed=reconstructed))
    _take_stock(db, month, end)
    _take_register(db, month, end)
    _take_hours(db, month)
    _take_balances(db, month, end)


# ── Stock ─────────────────────────────────────────────────────────────────────


def _take_stock(db: Session, month: Month, end: datetime) -> None:
    """The cells, then the two whole rows. Copies added after `end` are left
    out, so a month taken a day late does not count the next month's additions."""
    shelf = Shelf.of_the_library(db).where(Book.added_at < end)
    for key, values in _cells(shelf).items():
        db.add(StockMonth(year=month.year, month=month.month, **key._asdict(), **values))
    owned = shelf.where(Book.ownership == OwnershipStatus.OWNED)
    for cut, scope in ((Cut.HELD, owned), (Cut.OPEN, owned.where(outside_restricted()))):
        copies, titles = scope.select(func.count(Book.id), func.count(func.distinct(Book.instance_id))).one()
        db.add(StockMonth(year=month.year, month=month.month, **_whole(cut), copies=copies, titles=titles))


_CELL_COLUMNS: Final = (
    Collection.access,
    Book.collection_id,
    Collection.name,
    Book.format,
    Book.location,
    Book.ownership,
    Book.condition,
    Book.purchase_currency,
)


class _Cell(NamedTuple):
    """A cell's key columns, named as `StockMonth`'s."""

    cut: str
    restricted: bool
    collection_id: int
    format: str
    location_key: str
    ownership: str
    condition: str
    currency: str


def _cells(shelf: Shelf) -> dict[_Cell, dict[str, Any]]:
    """Every copy on `shelf` counted into its cell, keyed by the cell's columns.

    Grouped in SQL by the raw location and summed again here once folded, since
    two spellings of one place are one cell.
    """
    rows = (
        shelf.select(
            *_CELL_COLUMNS,
            func.count(Book.id),
            func.count(Book.purchase_price_minor),
            func.coalesce(func.sum(Book.purchase_price_minor), 0),
        )
        .outerjoin(Collection, Collection.id == Book.collection_id)
        .group_by(*_CELL_COLUMNS)
        .all()
    )
    cells: dict[_Cell, dict[str, Any]] = defaultdict(lambda: {"copies": 0, "priced": 0, "priced_minor": 0})
    names: dict[_Cell, str | None] = {}
    for access, collection_id, name, *dims, copies, priced, priced_minor in rows:
        key = _cell_key(access == CollectionAccess.RESTRICTED, collection_id, *dims)
        names[key] = name
        cell = cells[key]
        cell["copies"] += copies
        cell["priced"] += priced
        cell["priced_minor"] += priced_minor
    return {key: {**values, "collection_name": names[key]} for key, values in cells.items()}


def _cell_key(restricted: bool, collection_id: int | None, *dims: Any) -> _Cell:
    """A grouped row's key, each empty value spelled `NONE_ID` or `NONE_CODE`."""
    format_, location, ownership, condition, currency = dims
    return _Cell(
        cut=Cut.CELL.value,
        restricted=restricted,
        collection_id=NONE_ID if collection_id is None else collection_id,
        format=_code(format_),
        location_key=location_key(location),
        ownership=_code(ownership),
        condition=_code(condition),
        currency=currency or NONE_CODE,
    )


def _whole(cut: Cut) -> dict[str, Any]:
    """A whole row's key: every dimension empty."""
    return {
        "cut": cut.value,
        "restricted": cut is Cut.HELD,
        "collection_id": NONE_ID,
        "format": NONE_CODE,
        "location_key": NONE_CODE,
        "ownership": OwnershipStatus.OWNED.value,
        "condition": NONE_CODE,
        "currency": NONE_CODE,
    }


def _code(member: StrEnum | str | None) -> str:
    """A grouped column as its code. A column the ORM types as an enum may come
    back a plain string in a grouped row (`DegradingEnum` hands back what it
    cannot read), and `str` spells both the same."""
    return NONE_CODE if member is None else str(member)


# ── The register ──────────────────────────────────────────────────────────────


def _take_register(db: Session, month: Month, end: datetime) -> None:
    """One row per patron category with anybody enrolled by `end`.

    The query names no local: the month's two instants arrive as bound
    parameters. A local handed to `db.query` is a table the Shelf guard cannot
    see (`PARAMETERISED_READERS` in its tests), and an exemption there covers
    the whole module whose job is counting books.
    """
    rows = (
        db.query(
            func.coalesce(Patron.category_id, NONE_ID),
            func.count(Patron.id),
            _how_many(Patron.expires_on.is_(None) | (Patron.expires_on >= bindparam("last"))),
            _how_many(
                exists().where(
                    PatronAccount.patron_id == Patron.id,
                    PatronAccount.created_at < bindparam("end"),
                )
            ),
            _how_many(Patron.email.is_not(None) & (Patron.email != "")),
            _how_many(Patron.fee_exempt.is_(True)),
        )
        .filter(Patron.enrolled_at < end)
        .group_by(Patron.category_id)
        .params(last=month.last_day(), end=end)
        .all()
    )
    for category_id, registered, valid, with_account, with_email, fee_exempt in rows:
        db.add(
            RegisterMonth(
                year=month.year,
                month=month.month,
                patron_category_id=category_id,
                registered=registered,
                valid=valid,
                with_account=with_account,
                with_email=with_email,
                fee_exempt=fee_exempt,
            )
        )


def _how_many(clause: ColumnElement[bool]) -> ColumnElement[int]:
    """The rows `clause` holds for, as a sum both engines take: PostgreSQL
    sums no boolean."""
    return func.coalesce(func.sum(case((clause, 1), else_=0)), 0)


# ── The hours ─────────────────────────────────────────────────────────────────


def _take_hours(db: Session, month: Month) -> None:
    """The month's scheduled hours under the table in force now. No table, no row."""
    hours = fees.stored_hours(db)
    if hours is None:
        return
    days = _days_of(month)
    open_days = [spans for spans in (hours.spans_on(day) for day in days) if spans]
    db.add(
        HoursMonth(
            year=month.year,
            month=month.month,
            scheduled_minutes=sum(_minutes(span) for spans in open_days for span in spans),
            open_days=len(open_days),
            closed_days=len(days) - len(open_days),
        )
    )


def _days_of(month: Month) -> list[date]:
    first = month.first_day()
    return [first + timedelta(days=offset) for offset in range(month.last_day().day)]


def _minutes(span: OpeningSpan) -> int:
    """A span's length. Both ends are `HH:MM` on one day (`WallClock`)."""
    opens, closes = (int(part[:2]) * 60 + int(part[3:]) for part in (span.opens, span.closes))
    return closes - opens


# ── What was owed ─────────────────────────────────────────────────────────────


def _take_balances(db: Session, month: Month, end: datetime) -> None:
    """What patrons owed at `end`, one row per currency and age band holding anything."""
    for owed in fees.outstanding_at(db, end):
        db.add(
            BalanceMonth(
                year=month.year,
                month=month.month,
                currency=owed.currency,
                band=owed.band,
                owed_minor=owed.owed_minor,
                fees=owed.fees,
            )
        )
