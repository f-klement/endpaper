"""The library statistics page's API, in library mode only.

Every member reads the item free figures and an admin every figure
(`analytics.Privacy`); a station and a household are refused, the first by
`get_current_user`, which admits a station only on a marked route, and the
second with the 404 `library_mode_only` answers. What each figure means is
`analytics.py`'s, never this module's; what a snapshot holds is `snapshots.py`'s.
"""

from datetime import UTC, date, datetime
from typing import Annotated, NamedTuple

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import IntegrityError

import analytics
import fees
import settings_store
import snapshots
from auth import get_current_user, require_admin
from dependencies import CurrentUser, DbSession, library_mode_only
from enums import StatisticsComparison, StatisticsPeriod, StatisticsTab, Ticker
from money import EXPONENTS
from schemas.statistics import (
    StatisticsBeatOut,
    StatisticsCashLineOut,
    StatisticsCashUpOut,
    StatisticsCollectionOut,
    StatisticsCollectionsOut,
    StatisticsIdleOut,
    StatisticsLentOut,
    StatisticsMonthOut,
    StatisticsMostLentOut,
    StatisticsOverviewOut,
    StatisticsPartOut,
    StatisticsReadingOut,
    StatisticsRefundLineOut,
    StatisticsSnapshotOut,
    StatisticsSnapshotsOut,
    StatisticsSpanOut,
    StatisticsStocktakesOut,
    StatisticsTileOut,
    StatisticsTillTotalOut,
    StatisticsUncheckedOut,
    StatisticsWalkOut,
    StatisticsWeedingOut,
)

router = APIRouter(
    prefix="/api/statistics",
    tags=["statistics"],
    dependencies=[Depends(get_current_user), Depends(library_mode_only)],
)


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _span(period: analytics.Period) -> StatisticsSpanOut:
    return StatisticsSpanOut(start=period.start, last=period.last)


def _reading(reading: analytics.Reading) -> StatisticsReadingOut:
    return StatisticsReadingOut(
        value=reading.value,
        hidden=reading.value_hidden,
        complete=reading.complete,
        parts=[
            StatisticsPartOut(key=key, value=value, hidden=key in reading.hidden)
            for key, value in reading.parts
        ],
    )


def _tile(tile: analytics.Tile) -> StatisticsTileOut:
    return StatisticsTileOut(
        metric=tile.metric,
        reading=_reading(tile.reading),
        compared=None if tile.compared is None else _reading(tile.compared),
    )


class _Asked(NamedTuple):
    """The period the query names, and the kind it was asked as, which a comparison steps by."""

    kind: StatisticsPeriod
    span: analytics.Period


def _chosen(
    db: DbSession,
    period: StatisticsPeriod = StatisticsPeriod.MONTH,
    on: Annotated[date | None, Query(description="A day inside the period; today when omitted")] = None,
    start: Annotated[date | None, Query(description="A custom period's first day")] = None,
    last: Annotated[date | None, Query(description="A custom period's last day")] = None,
) -> _Asked:
    """The period the query names: 400 for a custom period missing a day, running backwards or
    past `analytics.CUSTOM_DAYS_MAX`, and for a day outside `analytics.DAYS`."""
    try:
        return _Asked(period, analytics.period(period, on or analytics.today(db, _now()), start, last))
    except analytics.PeriodRefused as refused:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(refused)) from None


Chosen = Annotated[_Asked, Depends(_chosen)]


def _answer(db: DbSession, read: analytics.Overview, *, admin: bool) -> StatisticsOverviewOut:
    code = fees.currency(db)
    return StatisticsOverviewOut(
        period=_span(read.chosen),
        comparison=None if read.comparison is None else _span(read.comparison),
        tiles=[_tile(tile) for tile in read.tiles],
        tabs=list(analytics.tabs(admin=admin)),
        currency=code,
        currency_exponent=None if code is None else EXPONENTS[code],
    )


@router.get("/overview", response_model=StatisticsOverviewOut)
def read_overview(
    db: DbSession,
    user: CurrentUser,
    chosen: Chosen,
    comparison: StatisticsComparison = StatisticsComparison.PREVIOUS,
) -> StatisticsOverviewOut:
    """The overview tiles over one period, beside the comparison asked for, and the tabs the reader may open.

    400 for a period refused (`_chosen`).
    """
    beside = analytics.compared_with(chosen.kind, chosen.span, comparison)
    read = analytics.overview(db, chosen.span, beside, _now(), admin=user.is_admin)
    return _answer(db, read, admin=user.is_admin)


@router.get("/tabs/{tab}", response_model=StatisticsOverviewOut)
def read_tab(
    tab: StatisticsTab,
    db: DbSession,
    user: CurrentUser,
    chosen: Chosen,
    comparison: StatisticsComparison = StatisticsComparison.PREVIOUS,
) -> StatisticsOverviewOut:
    """One tab's tiles over one period, beside the comparison asked for.

    A tab holding nothing the reader may read answers with no tiles rather
    than 403: which figures a member reads is `analytics.readable_by`'s, and
    `tabs` already leaves that tab out. 400 for a period refused (`_chosen`).
    """
    beside = analytics.compared_with(chosen.kind, chosen.span, comparison)
    read = analytics.family(db, tab, chosen.span, beside, _now(), admin=user.is_admin)
    return _answer(db, read, admin=user.is_admin)


@router.get("/stocktakes", response_model=StatisticsStocktakesOut)
def read_stocktakes(db: DbSession, user: CurrentUser, chosen: Chosen) -> StatisticsStocktakesOut:
    """The stocktakes closed in the period, one row each, and the locations no stocktake checked lately.

    Item free, so every member reads it (owner, Q218); the counts leave out
    any copy the reader may not count. 400 for a period refused (`_chosen`).
    """
    now, admin = _now(), user.is_admin
    walks = analytics.walks(db, chosen.span, now, user.id, admin=admin)
    unchecked = analytics.unchecked(db, chosen.span, now, admin=admin)
    return StatisticsStocktakesOut(
        period=_span(chosen.span),
        walks=[StatisticsWalkOut.model_validate(walk, from_attributes=True) for walk in walks],
        unchecked=[StatisticsUncheckedOut.model_validate(row, from_attributes=True) for row in unchecked],
    )


@router.get("/most-lent", response_model=StatisticsMostLentOut)
def read_most_lent(db: DbSession, user: CurrentUser, chosen: Chosen) -> StatisticsMostLentOut:
    """The copies lent most in the period, most first, at most `analytics.ITEMS_MAX`.

    Item free, so every member reads it (owner, Q218), over the copies the
    reader may count. A member reads the whole months inside the period alone,
    and `complete` is false for a period cutting a month. 400 for a period
    refused (`_chosen`).
    """
    found = analytics.most_lent(db, chosen.span, _now(), admin=user.is_admin)
    return StatisticsMostLentOut(
        period=_span(chosen.span),
        complete=found.complete,
        copies=[StatisticsLentOut.model_validate(copy, from_attributes=True) for copy in found.copies],
    )


@router.get("/collections", response_model=StatisticsCollectionsOut)
def read_collections(db: DbSession, user: CurrentUser, chosen: Chosen) -> StatisticsCollectionsOut:
    """Each collection the reader may be told of: copies held, loans in the period, copies idle.

    A collection the reader may not be told of has no row (`analytics.collections_use`).
    Loans are the whole months inside the period, under the collection each was
    issued from. 400 for a period refused (`_chosen`).
    """
    found = analytics.collections_use(db, chosen.span, _now(), user.id, admin=user.is_admin)
    return StatisticsCollectionsOut(
        period=_span(chosen.span),
        complete=found.complete,
        idle_months=analytics.IDLE_DEFAULT,
        collections=[
            StatisticsCollectionOut.model_validate(row, from_attributes=True) for row in found.collections
        ],
    )


@router.get("/weeding", response_model=StatisticsWeedingOut)
def read_weeding(
    db: DbSession,
    user: CurrentUser,
    months: Annotated[int, Query(ge=1, le=analytics.IDLE_MONTHS_MAX)] = analytics.IDLE_DEFAULT,
) -> StatisticsWeedingOut:
    """The weeding list: copies held that came before, and were not lent in, the last `months` months.

    At most `analytics.WEEDING_MAX` rows, the longest idle first; `total`
    counts them all. Item free and naming no borrower, so every member reads
    it (owner, Q218), over the copies the reader may count.
    """
    found = analytics.weeding(db, months, _now(), user.id, admin=user.is_admin)
    return StatisticsWeedingOut(
        months=found.months,
        total=found.total,
        copies=[StatisticsIdleOut.model_validate(copy, from_attributes=True) for copy in found.copies],
    )


def _month(month: snapshots.Month) -> StatisticsMonthOut:
    return StatisticsMonthOut(year=month.year, month=month.month)


def _taken(taken: snapshots.Taken) -> StatisticsSnapshotOut:
    return StatisticsSnapshotOut(
        month=_month(taken.month), taken_at=taken.taken_at, reconstructed=taken.reconstructed
    )


def _snapshots(db: DbSession) -> StatisticsSnapshotsOut:
    beats = sorted(settings_store.heartbeats(db).items())
    return StatisticsSnapshotsOut(
        last_ended=_month(snapshots.last_ended(db, _now())),
        months=[_taken(taken) for taken in snapshots.ledger(db)],
        tickers=[StatisticsBeatOut(ticker=ticker, at=beat.at, ok=beat.ok) for ticker, beat in beats],
    )


@router.get("/snapshots", response_model=StatisticsSnapshotsOut, dependencies=[Depends(require_admin)])
def read_snapshots(db: DbSession) -> StatisticsSnapshotsOut:
    """Which month ends were snapshotted, and when each ticker chore last ran.

    Admin only: the system figures are not among the tabs a member reads
    (owner, Q218).
    """
    return _snapshots(db)


@router.post("/snapshots", response_model=StatisticsSnapshotsOut, dependencies=[Depends(require_admin)])
def take_snapshots(db: DbSession) -> StatisticsSnapshotsOut:
    """Take every month end owed now, as a tick does, and answer the ledger.

    The endpoint an external cron calls where `ENABLE_OVERDUE_TICKER=false`
    turns the hourly ticker off, so it beats as a tick would. A second caller
    racing a tick on one month loses on the ledger's key and is answered the
    ledger the winner wrote.
    """
    now = _now()
    try:
        snapshots.catch_up(db, now)
        settings_store.record_beat(db, Ticker.SNAPSHOTS, now, ok=True)
        db.commit()
    except IntegrityError:
        db.rollback()
    return _snapshots(db)


def _cash_line(line: analytics.CashLine) -> StatisticsCashLineOut:
    return StatisticsCashLineOut.model_validate(line, from_attributes=True)


def _refund_line(line: analytics.RefundLine) -> StatisticsRefundLineOut:
    return StatisticsRefundLineOut.model_validate(line, from_attributes=True)


@router.get("/cash-up", response_model=StatisticsCashUpOut, dependencies=[Depends(require_admin)])
def read_cash_up(
    db: DbSession,
    day: Annotated[date | None, Query(description="The day to cash up; today when omitted")] = None,
) -> StatisticsCashUpOut:
    """One day's receipts taken and voided and refunds given and voided, with
    their totals per till and method.

    Admin only: money is (`analytics.Privacy.MONEY`). 400 for a day outside
    `analytics.DAYS`.
    """
    try:
        span = analytics.period(StatisticsPeriod.DAY, day or analytics.today(db, _now()), None, None)
    except analytics.PeriodRefused as refused:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(refused)) from None
    found = analytics.cash_up(db, span.start)
    return StatisticsCashUpOut(
        day=found.day,
        currency=found.currency,
        currency_exponent=None if found.currency is None else EXPONENTS[found.currency],
        taken=[_cash_line(line) for line in found.taken],
        voided=[_cash_line(line) for line in found.voided],
        refunded=[_refund_line(line) for line in found.refunded],
        refunds_voided=[_refund_line(line) for line in found.refunds_voided],
        totals=[StatisticsTillTotalOut.model_validate(total, from_attributes=True) for total in found.totals],
    )
