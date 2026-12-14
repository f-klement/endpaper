"""What the library statistics page reads: a tab's tiles over one period, the
stocktake's table, the collection and circulation tables, the weeding list,
the cash up, the busy times, the visits entered, the yearly return and its
mappings, and which month ends were snapshotted and how the ticker beats."""

from datetime import date

from pydantic import BaseModel, Field

from enums import (
    BookCondition,
    DbsCategory,
    PaymentMethod,
    ReturnMark,
    ReturnSheet,
    ReturnUnit,
    ReturnWhy,
    StatisticsMetric,
    StatisticsTab,
    Ticker,
    Till,
    VisitSource,
)
from models import LOCATION_MAX, RETURN_VALUE_MAX, VISITS_A_DAY_MAX, VISITS_A_MONTH_MAX
from schemas.common import UtcDateTime
from schemas.library import OpeningSpan


class StatisticsSpanOut(BaseModel):
    """A period as whole days in the library's zone, both ends inside it."""

    start: date
    last: date


class StatisticsPartOut(BaseModel):
    """One part of a figure: an overdue band, or a step of processing."""

    key: str
    value: int = Field(ge=0)
    #: A group too small to show, or the cell that would give one back
    #: (`analytics.suppress`): `value` is then 0 and means nothing. Cards by
    #: category and by catchment send their hidden groups as one such part,
    #: under a key naming none of them (`analytics.HIDDEN_GROUPS`).
    hidden: bool


class StatisticsReadingOut(BaseModel):
    """One figure read once."""

    value: int = Field(ge=0)
    #: The figure repeats a hidden part, or would give back the hidden groups
    #: of cards by category or by catchment, so it is hidden too, and `value` is 0.
    hidden: bool
    #: False where the figure may be short, as a loan count over a period
    #: reaching past the loan retention window; the page marks it.
    complete: bool
    parts: list[StatisticsPartOut]


class StatisticsTileOut(BaseModel):
    """One tile: a figure, and the same figure over the comparison period.

    `compared` is null for a figure of the state now, and when no comparison
    was asked for.
    """

    metric: StatisticsMetric
    reading: StatisticsReadingOut
    compared: StatisticsReadingOut | None


class StatisticsOverviewOut(BaseModel):
    """The overview, or one tab: the period read, the one set beside it, and every tile the reader may see.

    A member is sent no figure computed from patron data and no system figure;
    an admin is sent every one.
    """

    period: StatisticsSpanOut
    comparison: StatisticsSpanOut | None
    tiles: list[StatisticsTileOut]
    #: The tabs holding a figure this reader may read, in the page's order.
    tabs: list[StatisticsTab]
    #: The library's currency, in which every money figure is in minor units,
    #: and how many decimals it has; None where none is chosen.
    currency: str | None
    currency_exponent: int | None


class StatisticsWalkOut(BaseModel):
    """One stocktake closed in the period, counted over the copies the reader may count.

    No person: who walked it is not a statistic. `expected`, `seen` and
    `by_search` are null for a stocktake closed before they were stored.
    A walk of a collection has a null `location`, and its `collection` is null
    where the reader may not be told of it or it was deleted.
    """

    location: str | None
    collection: str | None = None
    started_at: UtcDateTime
    closed_at: UtcDateTime
    expected: int | None = Field(ge=0)
    seen: int | None = Field(ge=0)
    missing: int = Field(ge=0)
    misplaced: int = Field(ge=0)
    unknown: int = Field(ge=0)
    sightings: int = Field(ge=0)
    by_search: int | None = Field(ge=0)


class StatisticsUncheckedOut(BaseModel):
    """A shelf location no stocktake closed at lately; `last_closed` is null where none ever did."""

    location: str
    last_closed: UtcDateTime | None


class StatisticsStocktakesOut(BaseModel):
    """The stocktake tab's table and list: the walks closed in the period, and the locations unchecked."""

    period: StatisticsSpanOut
    walks: list[StatisticsWalkOut]
    unchecked: list[StatisticsUncheckedOut]


class StatisticsMonthOut(BaseModel):
    """One calendar month."""

    year: int
    month: int = Field(ge=1, le=12)


class StatisticsSnapshotOut(BaseModel):
    """One month end snapshotted (SYS5).

    `reconstructed` is true where it was taken late, from the state of a later
    day: the page draws the month hatched.
    """

    month: StatisticsMonthOut
    taken_at: UtcDateTime
    reconstructed: bool


class StatisticsBeatOut(BaseModel):
    """One chore on the hourly ticker: when it last ran, and whether it succeeded (SYS3)."""

    ticker: Ticker
    at: UtcDateTime
    ok: bool


class StatisticsSnapshotsOut(BaseModel):
    """The snapshot ledger, oldest first, against the latest month that has
    ended, and the ticker's heartbeats. A month after the ledger's first and
    up to `last_ended` that is absent is missing."""

    last_ended: StatisticsMonthOut
    months: list[StatisticsSnapshotOut]
    tickers: list[StatisticsBeatOut]


class StatisticsSystemOut(BaseModel):
    """The system tab's facts that are no count: the schema head the database
    is stamped at (SYS7), and the last archive built, its size, and the last
    restore (SYS2). Each is null where none is recorded. The release is the
    page's own, built into the same image."""

    schema_head: str | None
    archived_at: UtcDateTime | None
    archive_bytes: int | None = Field(ge=0)
    restored_at: UtcDateTime | None


class StatisticsLentOut(BaseModel):
    """One copy among the most lent in the period (USE6), with its loans in it."""

    book_id: int
    title: str
    loans: int = Field(ge=0)


class StatisticsMostLentOut(BaseModel):
    """The copies the reader may count that were lent most in the period, most first.

    `complete` is false where a loan of the period may have been deleted
    uncounted: a period cutting a month, reaching past the loans kept.
    """

    period: StatisticsSpanOut
    complete: bool
    copies: list[StatisticsLentOut]


class StatisticsSaturatedOut(BaseModel):
    """One file with a limit (DIG3): the places it grants, and the days of the period every one was taken."""

    book_id: int
    title: str
    copies: int = Field(ge=1)
    full_days: int = Field(ge=0)


class StatisticsSaturationOut(BaseModel):
    """The files the reader may count that lend a limited number at once, the most days full first (DIG3).

    A file's share is `full_days / days`; `days` counts the period's days up to
    today. `total` counts every such file, past the rows sent. `complete` is
    false where a loan of the period may have been deleted uncounted, or where
    a member asked a period cutting a month and was read the whole months
    inside it.
    """

    period: StatisticsSpanOut
    complete: bool
    days: int = Field(ge=0)
    total: int = Field(ge=0)
    files: list[StatisticsSaturatedOut]


class StatisticsDeviceDaysOut(BaseModel):
    """One joined Lectern's share online of each day read, in percent, the first day first (DEV2).

    `station_id` keys the row, since two devices may share a label.
    """

    station_id: int
    label: str
    shares: list[int]


class StatisticsUptimeOut(BaseModel):
    """Each Lectern joined in the whole months inside the period, its share online per day up to today (DEV2).

    A member's station keeps no day, so it is no row (owner, Q361).

    `first` is the day `shares` start on, null where the period holds no
    whole month. `complete` is false where the tallies began counting inside
    the period, or where it cuts a month and only the whole months were read.
    """

    period: StatisticsSpanOut
    complete: bool
    first: date | None
    devices: list[StatisticsDeviceDaysOut]


class StatisticsCollectionOut(BaseModel):
    """One collection's copies held, loans in the period and copies idle (USE1, USE5, USE7).

    `collection_id` and `name` are null for the copies filed in no collection.
    """

    collection_id: int | None
    name: str | None
    copies: int = Field(ge=0)
    issues: int = Field(ge=0)
    idle: int = Field(ge=0)


class StatisticsCollectionsOut(BaseModel):
    """Every collection the reader may be told of, with its stock and its use.

    `idle` counts copies not lent in `idle_months` months.
    """

    period: StatisticsSpanOut
    complete: bool
    idle_months: int
    collections: list[StatisticsCollectionOut]


class StatisticsIdleOut(BaseModel):
    """One copy on the weeding list. No borrower; `last_lent` is the first of the month of its newest loan."""

    book_id: int
    title: str
    accession: str | None
    location: str | None
    collection: str | None
    added_at: UtcDateTime
    last_lent: date | None
    loans: int = Field(ge=0)
    condition: BookCondition | None


class StatisticsWeedingOut(BaseModel):
    """The copies held not lent in `months` months (USE4), the longest idle first.

    `total` counts every such copy, past the rows sent.
    """

    months: int
    total: int = Field(ge=0)
    copies: list[StatisticsIdleOut]


class StatisticsQueueOut(BaseModel):
    """One title somebody waits for now (REQ7). Counts alone: no patron, no place in the queue."""

    instance_id: int
    title: str
    waiting: int = Field(ge=1)
    #: The copies a hold could bind: public, held, lent rather than asked for.
    copies: int = Field(ge=1)
    #: Its waiting holds reach `buy_ratio` per copy (ACQ8).
    buy_signal: bool


class StatisticsQueuesOut(BaseModel):
    """The titles with waiting holds now, the longest queue first (REQ7, USE9, ACQ8).

    `total` counts every such title, past the rows sent.
    """

    total: int = Field(ge=0)
    buy_ratio: int
    titles: list[StatisticsQueueOut]


class StatisticsCashLineOut(BaseModel):
    """One receipt on the cash up; its number is its id. Names no patron and no member."""

    receipt: int
    taken_at: UtcDateTime
    method: PaymentMethod
    total_minor: int
    till: Till
    voided_at: UtcDateTime | None


class StatisticsRefundLineOut(BaseModel):
    """One refund on the cash up; its number is its id. Names no patron and no member."""

    refund: int
    given_at: UtcDateTime
    method: PaymentMethod
    amount_minor: int
    till: Till
    voided_at: UtcDateTime | None


class StatisticsTillTotalOut(BaseModel):
    """What one till took by one method on the day, what was voided there that
    day, and what left it by refund that day, net of the refunds voided."""

    till: Till
    method: PaymentMethod
    taken_minor: int
    voided_minor: int
    refunded_minor: int


class StatisticsCashUpOut(BaseModel):
    """One day's cash up: the receipts taken and voided on it, the refunds
    given and voided on it, and their totals.

    A void counts on the day it was made, whenever its receipt was taken; a
    refund on the day it was given, and its void on the day voided.
    """

    day: date
    currency: str | None
    currency_exponent: int | None
    taken: list[StatisticsCashLineOut]
    voided: list[StatisticsCashLineOut]
    refunded: list[StatisticsRefundLineOut]
    refunds_voided: list[StatisticsRefundLineOut]
    totals: list[StatisticsTillTotalOut]


class StatisticsBusyHourOut(BaseModel):
    """One cell of the busy times: the desk's count at one hour of one weekday."""

    #: ISO, Monday 1.
    weekday: int = Field(ge=1, le=7)
    #: The hour of the library's day, 0 to 23.
    hour: int = Field(ge=0, le=23)
    value: int = Field(ge=0)


class StatisticsBusyTimesOut(BaseModel):
    """HRS3: the desk's load by weekday and hour over the whole months of the
    period, and the usual week's opening hours to draw it over."""

    period: StatisticsSpanOut
    #: False where the period cuts a month, or reaches back before counting
    #: began: the hour rows hold no day, so only whole months are read.
    complete: bool
    #: The cells holding a count; a cell left out is none.
    cells: list[StatisticsBusyHourOut]
    #: Each weekday's opening spans, Monday first; empty where no hours were entered.
    week: list[list[OpeningSpan]]


class StatisticsVisitsIn(BaseModel):
    """Visits typed in for one day."""

    visits: int = Field(ge=0, le=VISITS_A_DAY_MAX)


class StatisticsMonthVisitsIn(BaseModel):
    """Visits typed in for one whole month."""

    visits: int = Field(ge=0, le=VISITS_A_MONTH_MAX)


class StatisticsVisitDayOut(BaseModel):
    """One day's visits as stored, and whether they were typed in or imported."""

    day: date
    visits: int = Field(ge=0)
    source: VisitSource


class StatisticsVisitMonthOut(BaseModel):
    """One month's visits as entered: a whole total, or its days."""

    month: int = Field(ge=1, le=12)
    #: The month typed in as one total, or null.
    whole: int | None = Field(ge=0)
    #: How many of its days hold a count, and their sum.
    days: int = Field(ge=0)
    counted: int = Field(ge=0)


class StatisticsVisitsYearOut(BaseModel):
    """What was entered for one year's visits: every month, and each day counted."""

    year: int
    months: list[StatisticsVisitMonthOut]
    days: list[StatisticsVisitDayOut]


class StatisticsVisitsImportOut(BaseModel):
    """What a counter's file set: how many days, from the first to the last."""

    days: int = Field(ge=1)
    first: date
    last: date


class StatisticsCounterOut(BaseModel):
    """Whether a door counter's token is in force, and when it was issued and ends. Never the token."""

    issued: bool
    issued_at: UtcDateTime | None = None
    ends_at: UtcDateTime | None = None


class StatisticsCounterIssuedOut(BaseModel):
    """A door counter's token, answered once: only its digest is kept."""

    token: str
    counter: StatisticsCounterOut


class StatisticsReturnLineOut(BaseModel):
    """One position of a yearly return, as read for one year (`yearly_return.Line`)."""

    key: str
    sheet: ReturnSheet
    #: The DBS form's section, I to VI; empty on the ISO sheet.
    section: str
    #: What the line counts, as a key the page translates.
    label: str
    unit: ReturnUnit
    mark: ReturnMark
    #: What the return files: the entered value, else the computed one; null for neither.
    value: int | None = Field(ge=0)
    computed: int | None = Field(ge=0)
    entered: int | None = Field(ge=0)
    #: The computed value covers the whole year; an entered one always does.
    complete: bool
    why: ReturnWhy | None
    #: Whether an admin may type a value in: an ISO line repeating a DBS one may not.
    enterable: bool
    entered_at: UtcDateTime | None


class StatisticsReturnOut(BaseModel):
    """Both sheets of one year's return, DBS then ISO 2789, each in its form's order."""

    year: int
    #: The currency money lines count whole units of, or null where none is chosen.
    currency: str | None
    #: Whether the year has ended in the library's zone; before, the return is a draft.
    ended: bool
    #: The first year of the edition of the forms the return files, such as 2025.
    edition: int
    lines: list[StatisticsReturnLineOut]
    #: The collections whose print the year counts and nobody has marked children's or
    #: not, by id: why DBS 24 and 25 read partial (`yearly_return.Return.unmarked`).
    unmarked: list[int]


class StatisticsReturnFigureIn(BaseModel):
    """One value typed into a yearly return, in the line's whole units.

    A full time equivalent counts hundredths (250 is 2.5); a yes or no line takes 1 or 0.
    """

    value: int = Field(ge=0, le=RETURN_VALUE_MAX)


class StatisticsReturnCollectionOut(BaseModel):
    """A collection and the DBS print category it is mapped to, or null."""

    id: int
    name: str
    category: DbsCategory | None
    #: Whether an admin has answered children's or not: a null category marked is
    #: "not for children", and one never marked leaves the return partial.
    marked: bool


class StatisticsReturnPlaceOut(BaseModel):
    """A folded shelf location, the owned copies on it now, and whether it is closed stacks."""

    key: str
    copies: int = Field(ge=0)
    closed: bool


class StatisticsReturnMappingsOut(BaseModel):
    """What the yearly return sorts the stock by (owner, Q220 A)."""

    collections: list[StatisticsReturnCollectionOut]
    places: list[StatisticsReturnPlaceOut]


class StatisticsReturnCategoryIn(BaseModel):
    """A collection's DBS print category, or null for none."""

    category: DbsCategory | None


class StatisticsReturnPlaceIn(BaseModel):
    """A shelf location as typed or listed, and whether it is closed stacks."""

    location: str = Field(min_length=1, max_length=LOCATION_MAX)
    closed: bool
