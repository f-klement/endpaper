"""What the library statistics page reads: a tab's tiles over one period, the
stocktake's table, the collection and circulation tables, the weeding list,
the cash up, and which month ends were snapshotted and how the ticker beats."""

from datetime import date

from pydantic import BaseModel, Field

from enums import BookCondition, PaymentMethod, StatisticsMetric, StatisticsTab, Ticker, Till
from schemas.common import UtcDateTime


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
