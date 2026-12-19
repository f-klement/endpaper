"""The library statistics page's API, in library mode only.

Every member reads the item free figures and an admin every figure
(`analytics.Privacy`); a station and a household are refused, the first by
`get_current_user`, which admits a station only on a marked route, and the
second with the 404 `library_mode_only` answers. What each figure means is
`analytics.py`'s, never this module's; what a snapshot holds is `snapshots.py`'s.
"""

from datetime import UTC, date, datetime
from typing import Annotated, Final, NamedTuple

from fastapi import APIRouter, Depends, File, HTTPException, Path, Query, UploadFile, status
from sqlalchemy.exc import IntegrityError

import analytics
import auth
import fees
import reports
import settings_store
import snapshots
import visits
import yearly_return
from auth import SettingsAdmin, get_current_user, get_visit_importer, require_admin
from config import auth_mode
from dependencies import CurrentUser, DbSession, RowId, library_mode_only
from enums import AuthMode, StatisticsComparison, StatisticsPeriod, StatisticsTab, Ticker
from models import User
from money import EXPONENTS
from schemas.statistics import (
    StatisticsBeatOut,
    StatisticsBusyHourOut,
    StatisticsBusyTimesOut,
    StatisticsCashLineOut,
    StatisticsCashUpOut,
    StatisticsCollectionOut,
    StatisticsCollectionsOut,
    StatisticsCounterIssuedOut,
    StatisticsCounterOut,
    StatisticsDeviceDaysOut,
    StatisticsIdleOut,
    StatisticsLentOut,
    StatisticsMonthOut,
    StatisticsMonthVisitsIn,
    StatisticsMostLentOut,
    StatisticsOverviewOut,
    StatisticsPartOut,
    StatisticsQueueOut,
    StatisticsQueuesOut,
    StatisticsReadingOut,
    StatisticsRefundLineOut,
    StatisticsReturnCategoryIn,
    StatisticsReturnCollectionOut,
    StatisticsReturnFigureIn,
    StatisticsReturnLineOut,
    StatisticsReturnMappingsOut,
    StatisticsReturnOut,
    StatisticsReturnPlaceIn,
    StatisticsReturnPlaceOut,
    StatisticsSaturatedOut,
    StatisticsSaturationOut,
    StatisticsSnapshotOut,
    StatisticsSnapshotsOut,
    StatisticsSpanOut,
    StatisticsStocktakesOut,
    StatisticsSystemOut,
    StatisticsTileOut,
    StatisticsTillTotalOut,
    StatisticsUncheckedOut,
    StatisticsUptimeOut,
    StatisticsVisitDayOut,
    StatisticsVisitMonthOut,
    StatisticsVisitsImportOut,
    StatisticsVisitsIn,
    StatisticsVisitsYearOut,
    StatisticsWalkOut,
    StatisticsWeedingOut,
)

router = APIRouter(
    prefix="/api/statistics",
    tags=["statistics"],
    dependencies=[Depends(get_current_user), Depends(library_mode_only)],
)

#: The visit import alone, apart from `router` because a door counter posts to
#: it and holds no session (owner Q289): `get_visit_importer` admits the
#: counter's token or an admin, and nothing else on this page admits the token.
counter_router = APIRouter(
    prefix="/api/statistics",
    tags=["statistics"],
    dependencies=[Depends(get_visit_importer), Depends(library_mode_only)],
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


@router.get("/file-saturation", response_model=StatisticsSaturationOut)
def read_file_saturation(db: DbSession, user: CurrentUser, chosen: Chosen) -> StatisticsSaturationOut:
    """The files lending a limited number at once, the most days with every place taken first (DIG3).

    At most `analytics.ITEMS_MAX` rows. Item free, so every member reads it, as
    the Digital tab's tiles, over the files the reader may count; a member reads
    the whole months inside the period alone. 400 for a period refused (`_chosen`).
    """
    found = analytics.file_saturation(db, chosen.span, _now(), admin=user.is_admin)
    return StatisticsSaturationOut(
        period=_span(chosen.span),
        complete=found.complete,
        days=found.days,
        total=found.total,
        files=[StatisticsSaturatedOut.model_validate(row, from_attributes=True) for row in found.files],
    )


@router.get("/device-uptime", response_model=StatisticsUptimeOut, dependencies=[Depends(require_admin)])
def read_device_uptime(db: DbSession, chosen: Chosen) -> StatisticsUptimeOut:
    """Each joined Lectern's share online per day, over the whole months inside the period (DEV2).

    Admin only, as the DEV2 tile is: a station is one member's (owner, Q302).
    400 for a period refused (`_chosen`).
    """
    found = analytics.device_uptime(db, chosen.span, _now())
    return StatisticsUptimeOut(
        period=_span(chosen.span),
        complete=found.complete,
        first=found.first,
        devices=[
            StatisticsDeviceDaysOut(station_id=row.station_id, label=row.label, shares=list(row.shares))
            for row in found.devices
        ],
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


@router.get("/queues", response_model=StatisticsQueuesOut)
def read_queues(db: DbSession) -> StatisticsQueuesOut:
    """The titles somebody waits for now, the longest queue first, at most `analytics.QUEUES_MAX`.

    Item free, so every member reads it (owner, Q218): a count per title, as
    the book page shows each queue to a member already, and only titles a
    hold can bind, which are public and off the restricted shelves.
    """
    found = analytics.queues(db, _now())
    return StatisticsQueuesOut(
        total=found.total,
        buy_ratio=analytics.BUY_RATIO,
        titles=[
            StatisticsQueueOut(
                instance_id=row.instance_id,
                title=row.title,
                waiting=row.waiting,
                copies=row.copies,
                buy_signal=analytics.buy_signal(row),
            )
            for row in found.titles
        ],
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


@router.get("/system", response_model=StatisticsSystemOut, dependencies=[Depends(require_admin)])
def read_system(db: DbSession) -> StatisticsSystemOut:
    """The schema head, the last archive built and its size, and the last restore.

    Admin only, as every system figure is (owner, Q218).
    """
    found = analytics.system(db)
    return StatisticsSystemOut(
        schema_head=found.schema_head,
        archived_at=found.backups.archived_at,
        archive_bytes=found.backups.archive_bytes,
        restored_at=found.backups.restored_at,
    )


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


@router.post("/reports", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_admin)])
async def send_reports(db: DbSession) -> None:
    """Send each report mail due now, as a tick does (`reports.run`; ticket 908).

    The endpoint an external cron calls where `ENABLE_OVERDUE_TICKER=false`
    turns the hourly ticker off, so it beats as a tick would. A report goes
    out only on its own day and once per period, so a cron calling this every
    hour sends each one once.
    """
    now = _now()
    await reports.run(db, now)
    settings_store.record_beat(db, Ticker.REPORTS, now, ok=True)
    db.commit()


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


@router.get("/busy-times", response_model=StatisticsBusyTimesOut)
def read_busy_times(db: DbSession, user: CurrentUser, chosen: Chosen) -> StatisticsBusyTimesOut:
    """HRS3: the desk's loans, returns and renewals by weekday and hour over the
    whole months of the period, and the usual week's opening hours.

    Item free, so every member reads it; an admin's cells also count payments
    (`analytics.busy_times`). 400 for a period refused (`_chosen`).
    """
    found = analytics.busy_times(db, chosen.span, _now(), admin=user.is_admin)
    return StatisticsBusyTimesOut(
        period=_span(chosen.span),
        complete=found.complete,
        cells=[StatisticsBusyHourOut.model_validate(cell, from_attributes=True) for cell in found.cells],
        week=[list(day) for day in found.week],
    )


# ── Visits counted at the door (HRS5) ─────────────────────────────────────────
#
# Admin only: the hand entry is (design section 7, owner Q218 B). The figure
# itself is item free and on every member's hours tab.

#: A day entered into a month typed in whole, or a whole month into one holding days.
MONTH_COUNTED_WHOLE: Final = "month_counted_whole"
MONTH_COUNTED_BY_DAY: Final = "month_counted_by_day"
#: A door counter's token asked for under proxy auth.
COUNTER_UNDER_PROXY: Final = "counter_under_proxy"

_FIRST_YEAR, _LAST_YEAR = analytics.DAYS[0].year, analytics.DAYS[1].year
Year = Annotated[int, Path(ge=_FIRST_YEAR, le=_LAST_YEAR)]
Month = Annotated[int, Path(ge=1, le=12)]
Admin = Annotated[User, Depends(require_admin)]


def _visits_year(db: DbSession, number: int) -> StatisticsVisitsYearOut:
    found = visits.year(db, number)
    return StatisticsVisitsYearOut(
        year=found.year,
        months=[
            StatisticsVisitMonthOut.model_validate(entry, from_attributes=True) for entry in found.months
        ],
        days=[StatisticsVisitDayOut.model_validate(entry, from_attributes=True) for entry in found.days],
    )


def _refuse_a_day_to_come(db: DbSession, first: date) -> None:
    """400 for a day, or a month starting on `first`, outside `analytics.DAYS` or not yet begun."""
    earliest, latest = analytics.DAYS
    if not earliest <= first <= latest or first > analytics.today(db, _now()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Visits are counted for a day that has begun."
        )


def _conflict(refused: visits.VisitsRefused, code: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"message": str(refused), "code": code})


@router.get("/visits", response_model=StatisticsVisitsYearOut, dependencies=[Depends(require_admin)])
def read_visits(
    db: DbSession,
    year: Annotated[
        int | None, Query(ge=_FIRST_YEAR, le=_LAST_YEAR, description="This year when omitted")
    ] = None,
) -> StatisticsVisitsYearOut:
    """What was entered for one year's visits: every month, and each day counted."""
    return _visits_year(db, year or analytics.today(db, _now()).year)


@router.put("/visits/days/{day}", response_model=StatisticsVisitsYearOut)
def enter_day_visits(
    day: date, payload: StatisticsVisitsIn, db: DbSession, admin: Admin
) -> StatisticsVisitsYearOut:
    """Set one day's visits, typed in, and answer its year.

    400 for a day not yet begun or outside `analytics.DAYS`; 409
    `month_counted_whole` where its month was typed in as one total.
    """
    _refuse_a_day_to_come(db, day)
    try:
        visits.enter_day(db, day, payload.visits, admin.id, _now())
    except visits.MonthCountedWhole as refused:
        raise _conflict(refused, MONTH_COUNTED_WHOLE) from None
    db.commit()
    return _visits_year(db, day.year)


@router.delete("/visits/days/{day}", response_model=StatisticsVisitsYearOut)
def remove_day_visits(day: date, db: DbSession, admin: Admin) -> StatisticsVisitsYearOut:
    """Remove one day's count, typed in or imported, and answer its year. A day holding none is no change.

    400 for a day not yet begun or outside `analytics.DAYS`, as entering one is.
    """
    _refuse_a_day_to_come(db, day)
    visits.forget_day(db, day, admin.id)
    db.commit()
    return _visits_year(db, day.year)


@router.put("/visits/months/{year}/{month}", response_model=StatisticsVisitsYearOut)
def enter_month_visits(
    year: Year, month: Month, payload: StatisticsMonthVisitsIn, db: DbSession, admin: Admin
) -> StatisticsVisitsYearOut:
    """Set one month's visits as one total, and answer its year.

    400 for a month not yet begun; 409 `month_counted_by_day` where a day of it holds a count.
    """
    _refuse_a_day_to_come(db, date(year, month, 1))
    try:
        visits.enter_month(db, year, month, payload.visits, admin.id, _now())
    except visits.MonthCountedByDay as refused:
        raise _conflict(refused, MONTH_COUNTED_BY_DAY) from None
    db.commit()
    return _visits_year(db, year)


@router.delete("/visits/months/{year}/{month}", response_model=StatisticsVisitsYearOut)
def remove_month_visits(year: Year, month: Month, db: DbSession, admin: Admin) -> StatisticsVisitsYearOut:
    """Remove one month's whole total, and answer its year. Its days, if any, stay."""
    visits.forget_month(db, year, month, admin.id)
    db.commit()
    return _visits_year(db, year)


@counter_router.post("/visits/import", response_model=StatisticsVisitsImportOut)
def import_visits(
    db: DbSession,
    # unbounded ok: set by `get_visit_importer` from the admin's session, never by the caller.
    importer: Annotated[int | None, Depends(get_visit_importer)],
    file: Annotated[UploadFile, File()],
) -> StatisticsVisitsImportOut:
    """Set each day's visits from a door counter's file: one `YYYY-MM-DD` and a
    count a line, split by a comma, a semicolon or a tab, an optional header.
    Posted by an admin, or by the door counter with its own token, which
    reaches this route alone.

    **All or nothing.** 413 for a file over `visits.IMPORT_BYTES_MAX`; 400,
    naming the line, for one `visits.parse` refuses; 409 `month_counted_whole`
    where a day falls in a month typed in as one total. Each day replaces
    what it held, so posting the same file twice changes nothing.
    """
    content = file.file.read(visits.IMPORT_BYTES_MAX + 1)
    if len(content) > visits.IMPORT_BYTES_MAX:
        raise HTTPException(
            status_code=413,
            detail=f"A counter file is at most {visits.IMPORT_BYTES_MAX // 1024} KB.",
        )
    try:
        rows = visits.parse(content, analytics.today(db, _now()))
    except visits.VisitsRefused as refused:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(refused)) from None
    try:
        visits.import_days(db, rows, importer, _now())
    except visits.MonthCountedWhole as refused:
        raise _conflict(refused, MONTH_COUNTED_WHOLE) from None
    db.commit()
    days = [row.day for row in rows]
    return StatisticsVisitsImportOut(days=len(rows), first=min(days), last=max(days))


# ── The door counter's token (owner Q289) ─────────────────────────────────────


def _counter_out(held: auth.CounterToken | None) -> StatisticsCounterOut:
    if held is None:
        return StatisticsCounterOut(issued=False)
    return StatisticsCounterOut(issued=True, issued_at=held.issued_at, ends_at=held.ends_at)


@router.get("/visits/counter", response_model=StatisticsCounterOut, dependencies=[Depends(require_admin)])
def read_counter(db: DbSession) -> StatisticsCounterOut:
    """Whether a door counter's token is in force, and when it was issued and ends. Never the token."""
    return _counter_out(auth.counter_token(db))


@router.post("/visits/counter", response_model=StatisticsCounterIssuedOut)
def issue_counter(db: DbSession, admin: SettingsAdmin) -> StatisticsCounterIssuedOut:
    """Issue the door counter's token, ending any before it, and answer it **once**.

    The counter sends it as a bearer token to `POST /api/statistics/visits/import`,
    the one route it opens. Only its digest is kept, so a lost token is issued again.
    409 `counter_under_proxy` under proxy auth, where the token is refused: the
    upstream owns identity, and a token minted here would walk round it.
    """
    if auth_mode() is AuthMode.PROXY:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "A door counter cannot post where a proxy signs people in.",
                "code": COUNTER_UNDER_PROXY,
            },
        )
    token, held = auth.issue_counter_token(db, admin.id)
    return StatisticsCounterIssuedOut(token=token, counter=_counter_out(held))


@router.delete("/visits/counter", response_model=StatisticsCounterOut)
def revoke_counter(db: DbSession, admin: SettingsAdmin) -> StatisticsCounterOut:
    """End the door counter's token at once. None in force is no change."""
    auth.revoke_counter_token(db, admin.id)
    return _counter_out(None)


# ── The yearly return (A9) ────────────────────────────────────────────────────
#
# Admin only, every route: the return carries patron and money figures.
# `/return/mappings` is declared before `/return/{year}`, which would
# otherwise answer it with a 422.

#: A collection mapped that does not exist.
UNKNOWN_COLLECTION: Final = "Collection not found."
#: A key no line of either return has, or a line repeating another.
NOT_ENTERABLE: Final = "No line of the return takes this value."
#: A value its line cannot hold, such as 2 on a yes or no line.
OUT_OF_RANGE: Final = "The line takes only 1 for yes or 0 for no."


def _return_out(found: yearly_return.Return) -> StatisticsReturnOut:
    return StatisticsReturnOut(
        year=found.year,
        currency=found.currency,
        ended=found.ended,
        edition=found.edition,
        lines=[
            StatisticsReturnLineOut(
                key=line.position.key,
                sheet=line.position.sheet,
                section=line.position.section,
                label=line.position.label,
                unit=line.position.unit,
                mark=line.mark,
                value=line.value,
                computed=line.computed,
                entered=line.entered,
                complete=line.complete,
                why=line.why,
                enterable=line.position.enterable,
                entered_at=line.entered_at,
            )
            for line in found.lines
        ],
        unmarked=list(found.unmarked),
    )


def _mappings_out(found: yearly_return.Mappings) -> StatisticsReturnMappingsOut:
    return StatisticsReturnMappingsOut(
        collections=[
            StatisticsReturnCollectionOut(
                id=entry.id, name=entry.name, category=entry.category, marked=entry.marked
            )
            for entry in found.collections
        ],
        places=[
            StatisticsReturnPlaceOut(key=place.key, copies=place.copies, closed=place.closed)
            for place in found.places
        ],
    )


@router.get("/return/mappings", response_model=StatisticsReturnMappingsOut)
def read_return_mappings(db: DbSession, admin: Admin) -> StatisticsReturnMappingsOut:
    """Every collection with its DBS print category, and every shelf location, closed stacks or not."""
    return _mappings_out(yearly_return.mappings(db, admin.id))


@router.put("/return/mappings/collections/{collection_id}", response_model=StatisticsReturnMappingsOut)
def map_return_collection(
    collection_id: RowId, payload: StatisticsReturnCategoryIn, db: DbSession, admin: Admin
) -> StatisticsReturnMappingsOut:
    """Map one collection to a DBS print category, or to none, and answer the mappings.

    404 for no such collection.
    """
    try:
        yearly_return.map_collection(db, collection_id, payload.category, admin.id)
    except LookupError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=UNKNOWN_COLLECTION) from None
    db.commit()
    return _mappings_out(yearly_return.mappings(db, admin.id))


@router.put("/return/mappings/places", response_model=StatisticsReturnMappingsOut)
def mark_return_place(
    payload: StatisticsReturnPlaceIn, db: DbSession, admin: Admin
) -> StatisticsReturnMappingsOut:
    """Mark a shelf location closed stacks, or open access again, and answer the mappings.

    400 for a location that folds to nothing, such as one of only spaces.
    """
    try:
        yearly_return.mark_closed(db, payload.location, payload.closed, admin.id)
    except ValueError as refused:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(refused)) from None
    db.commit()
    return _mappings_out(yearly_return.mappings(db, admin.id))


@router.get("/return/{year}", response_model=StatisticsReturnOut, dependencies=[Depends(require_admin)])
def read_return(year: Year, db: DbSession) -> StatisticsReturnOut:
    """Both sheets of one year's return, DBS then ISO 2789, each line with its value and its mark."""
    return _return_out(yearly_return.read(db, year, _now()))


@router.put("/return/{year}/figures/{key}", response_model=StatisticsReturnOut)
def enter_return_figure(
    year: Year, key: str, payload: StatisticsReturnFigureIn, db: DbSession, admin: Admin
) -> StatisticsReturnOut:
    """Type one line's value in, over the computed one, and answer the return.

    404 for a key no line of the year's edition has, or an ISO line repeating
    a DBS one; 400 for a value its line cannot hold, such as 2 on a yes or no line.
    """
    now = _now()
    try:
        yearly_return.enter(db, year, key, payload.value, admin.id, now)
    except yearly_return.NotEnterable:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NOT_ENTERABLE) from None
    except yearly_return.OutOfRange:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=OUT_OF_RANGE) from None
    db.commit()
    return _return_out(yearly_return.read(db, year, now))


@router.delete("/return/{year}/figures/{key}", response_model=StatisticsReturnOut)
def remove_return_figure(year: Year, key: str, db: DbSession, admin: Admin) -> StatisticsReturnOut:
    """Remove one line's typed value, so the computed one stands again, and answer the return.

    None typed is no change; 404 as for entering one.
    """
    try:
        yearly_return.forget(db, year, key, admin.id)
    except yearly_return.NotEnterable:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=NOT_ENTERABLE) from None
    db.commit()
    return _return_out(yearly_return.read(db, year, _now()))
