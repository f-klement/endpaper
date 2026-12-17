"""What every library statistic means, and the one module that reads them.

**One definition per metric, as data**: `METRICS` holds each one's design code,
the tab it opens, the sources that answer it, the grains and filters it takes and
its privacy class. A metric lacking any of those is refused at import, as
`book_columns.py` refuses a column classified nowhere, so a figure nobody defined
cannot reach a screen. The router asks for a family (`overview`), never a table.

**Every count of copies starts at `Shelf.of_the_library`** or its trashed
twin, so a member's private Book counts nowhere. **A copy on a restricted shelf
counts for an admin alone** (`_for_the_reader`): a restricted collection is a
privacy boundary (decisions.md, *A restricted collection*), and a count a member
reads would give its size back. A figure from patron data is shown to admins
alone (`Privacy.PATRON`, owner, 2026-11-30); members see the item free figures.

**A figure states its completeness.** Loans are kept for the retention period
only (`circulation.retention`), so a live count over a period reaching further
back than that is partial, and says so rather than reading as a quiet drop.
"""

from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable, Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, time, timedelta
from enum import Enum, StrEnum
from itertools import batched
from types import MappingProxyType
from typing import Any, Final, Literal, cast

from sqlalchemy import and_, case, exists, func, or_, select, text, true
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

import authorship
import circulation
import cover_store
import dialect
import digital_copies
import digital_loans
import fees
import identity
import lending
import notifications
import schema
import settings_store
import snapshots
import tallies
from enums import (
    BookCondition,
    BookFormat,
    CollectionAccess,
    FeeKind,
    HeadingKind,
    InboxTab,
    LabelKind,
    LendingWillingness,
    OwnershipStatus,
    PaymentMethod,
    RecordOrigin,
    SettlementKind,
    StationKind,
    StatisticsComparison,
    StatisticsMetric,
    StatisticsPeriod,
    StatisticsTab,
    Till,
    VisitSource,
)
from models import (
    LABEL_PRINTED_AT,
    Book,
    BorrowerYear,
    CirculationMonth,
    Classification,
    Collection,
    DigitalCopy,
    DigitalLoan,
    Fee,
    FeeSettlement,
    HoursMonth,
    Instance,
    Loan,
    Patron,
    PatronAccount,
    PatronCategory,
    PendingHeading,
    Printer,
    Receipt,
    Refund,
    SearchTerm,
    SnapshotMonth,
    Station,
    StockMonth,
    Stocktake,
    TallyDay,
    TallyHour,
    TallyMonth,
    VisitDay,
    VisitMonth,
    outside_restricted,
)
from schemas.library import OpeningHours, OpeningSpan
from schemas.stocktake import StocktakeFrozen, StocktakeFrozenCopy
from shelf import Shelf
from shelving import Shelving


class Source(StrEnum):
    """Where a figure's numbers come from (design section 3)."""

    #: Queries over the operational tables: the "now" figures, and any period
    #: inside the loan retention window.
    LIVE = "live"
    #: Counts written in the transaction of the event.
    TALLY = "tally"
    #: States written at each month end.
    SNAPSHOT = "snapshot"
    #: Figures an admin types in, which no system knows.
    HAND = "hand"


class Grain(StrEnum):
    """How finely a figure may be read. `NOW` alone means it ignores the period."""

    NOW = "now"
    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"
    #: Across years, set against each other.
    ACROSS = "across"


class Filter(StrEnum):
    """What a figure may be narrowed by, on the page's filter bar."""

    COLLECTION = "collection"
    FORMAT = "format"
    LOCATION = "location"
    #: The patron's category, not the copy's: a patron filter.
    PATRON_CATEGORY = "patron_category"
    #: Whether the borrower is a patron or a member: a patron filter.
    BORROWER_KIND = "borrower_kind"
    DOOR = "door"


class Unfiltered(Enum):
    """What a figure nothing narrows declares in place of its filters, a
    database's size or a device count. A type of its own rather than a member
    of `Filter`, so a filter bar listing `Filter` never offers it, and rather
    than an empty set, so an empty set still reads as filters forgotten
    (`unfinished`)."""

    UNFILTERED = "unfiltered"


#: The one value of `Unfiltered`.
UNFILTERED: Final = Unfiltered.UNFILTERED

#: What a figure declares it may be narrowed by.
type Filters = frozenset[Filter] | Literal[Unfiltered.UNFILTERED]


#: The filters that split a figure by patron, which makes it patron data
#: whatever it counts: issues per patron category is a group of patrons. An
#: item free figure taking one is refused at import (`unfinished`), so a member
#: is never sent a patron group unthresholded.
PATRON_FILTERS: Final = frozenset({Filter.PATRON_CATEGORY, Filter.BORROWER_KIND})


class Privacy(StrEnum):
    """Who may read a figure, by what it is computed from (owner, 2026-11-30)."""

    #: No patron in it: copies, loans, the catalogue. Every member.
    ITEM_FREE = "item_free"
    #: Computed from patron data. Admins alone, and no group under
    #: `SMALLEST_GROUP` is shown.
    PATRON = "patron"
    #: Money owed or paid. Admins alone.
    MONEY = "money"
    #: The deployment's own health: its storage and its retention, and the
    #: load at each station. Admins alone, who run it (owner, Q218, Q302).
    SYSTEM = "system"


#: The smallest group a figure from patron data shows (owner, 2026-11-30). A
#: smaller one reads "fewer than" this, with the cell that would give it back
#: hidden too. Nothing on the overview is a group yet; the patron tabs apply it.
SMALLEST_GROUP: Final = 5

#: How much of a postcode a catchment cell keeps (owner, Q216 B).
POSTCODE_AREA: Final = 3

#: The part of patrons in no category, or with no postcode. Empty, so no
#: category an admin names can take it.
NO_GROUP: Final = ""

#: The one part a named figure's hidden groups merge into (owner, Q244), so
#: no key names a hidden category or area. A space: a category's name is
#: trimmed and an area keeps no space, so neither can take it.
HIDDEN_GROUPS: Final = " "

#: PAT4's part: the cards renewed in the period, a library wide total that
#: is never thresholded (owner, Q241).
RENEWED: Final = "renewed"

#: REQ1's part: the mean wait for a decision, in whole minutes.
DECISION_MINUTES: Final = "decision_minutes"

#: The longest custom period, in days: the cost budget of one request. Ten
#: years, the span a yearly comparison wants; a wider one is refused with the
#: limit named rather than run.
CUSTOM_DAYS_MAX: Final = 3660


#: The first and last day a period may touch. A request for year 9999 would step
#: past `date.max` building its month or its comparison, and answer 500 rather
#: than a refusal.
DAYS: Final = (date(1900, 1, 1), date(2999, 12, 31))


@dataclass(frozen=True, kw_only=True)
class Metric:
    """One figure's definition. Every field is required, and none may be empty."""

    #: The design's code, which the yearly return and the docs cite.
    code: str
    tab: StatisticsTab
    sources: frozenset[Source]
    grains: frozenset[Grain]
    filters: Filters
    privacy: Privacy


_STOCK_FILTERS: Final = frozenset({Filter.COLLECTION, Filter.FORMAT, Filter.LOCATION})
#: A record is a title's, not a copy's, so it has no location to narrow by.
_RECORD_FILTERS: Final = frozenset({Filter.COLLECTION, Filter.FORMAT})
_PERIOD_GRAINS: Final = frozenset({Grain.DAY, Grain.WEEK, Grain.MONTH, Grain.QUARTER, Grain.YEAR})
_MONTH_GRAINS: Final = frozenset({Grain.MONTH, Grain.QUARTER, Grain.YEAR})
#: A day's tally names no copy (Q214 B), so nothing narrows it yet: the filter
#: bar reads month rows, which A4 does not.
_TALLY_FILTERS: Final[Filters] = UNFILTERED


def _state_now(
    tab: StatisticsTab,
    code: str,
    filters: Filters,
    *,
    privacy: Privacy = Privacy.ITEM_FREE,
) -> Metric:
    """A live figure of the state now."""
    return Metric(
        code=code,
        tab=tab,
        sources=frozenset({Source.LIVE}),
        grains=frozenset({Grain.NOW}),
        filters=filters,
        privacy=privacy,
    )


def _over_the_period(tab: StatisticsTab, code: str) -> Metric:
    """A live item free figure over the chosen period, narrowed by location: the stocktake's."""
    return Metric(
        code=code,
        tab=tab,
        sources=frozenset({Source.LIVE}),
        grains=_PERIOD_GRAINS,
        filters=frozenset({Filter.LOCATION}),
        privacy=Privacy.ITEM_FREE,
    )


def _loans_over(tab: StatisticsTab, code: str, filters: Filters, *, months: bool = False) -> Metric:
    """An item free figure of loans over the chosen period, from the tallies or the kept loans.

    `months`: read from month rows alone, so it takes no grain finer than the month.
    """
    return Metric(
        code=code,
        tab=tab,
        sources=frozenset({Source.LIVE, Source.TALLY}),
        grains=_MONTH_GRAINS if months else _PERIOD_GRAINS,
        filters=filters,
        privacy=Privacy.ITEM_FREE,
    )


def _patrons_over(code: str, sources: frozenset[Source]) -> Metric:
    """A count of patrons over the chosen period: patron data, so an admin's alone.

    It takes no filter yet: the day rows it sums name no category (Q214 B).
    """
    return Metric(
        code=code,
        tab=StatisticsTab.PATRONS,
        sources=sources,
        grains=_PERIOD_GRAINS,
        filters=_TALLY_FILTERS,
        privacy=Privacy.PATRON,
    )


def _requests_over(code: str, *, months: bool = False) -> Metric:
    """A whole library count of pickups, holds or refused requests over the chosen period, from the tallies.

    Item free: a door or an outcome is no group of patrons, as REQ1's are
    not. `months`: its parts are a month row's detail (Q214 B), so it takes
    no grain finer than the month.
    """
    return Metric(
        code=code,
        tab=StatisticsTab.REQUESTS,
        sources=frozenset({Source.TALLY}),
        grains=_MONTH_GRAINS if months else _PERIOD_GRAINS,
        filters=_TALLY_FILTERS,
        privacy=Privacy.ITEM_FREE,
    )


def _by_door(tab: StatisticsTab, code: str, privacy: Privacy = Privacy.ITEM_FREE) -> Metric:
    """A count of loan events over the whole months of the period, split by
    the door or the station each was counted at (analytics phase A12).

    From the tallies alone: a loan row keeps no door. Its parts are a month
    row's key (Q214 B), so it takes no grain finer than the month.
    """
    return Metric(
        code=code,
        tab=tab,
        sources=frozenset({Source.TALLY}),
        grains=_MONTH_GRAINS,
        filters=_TALLY_FILTERS,
        privacy=privacy,
    )


def _money(code: str, grains: frozenset[Grain]) -> Metric:
    """A figure of money owed or paid, read live from the fee ledger: an admin's alone.

    It takes no filter: a fee is a patron's, and the ledger names no copy a
    collection or a format would narrow by.
    """
    return Metric(
        code=code,
        tab=StatisticsTab.MONEY,
        sources=frozenset({Source.LIVE}),
        grains=grains,
        filters=UNFILTERED,
        privacy=Privacy.MONEY,
    )


def _losses_over(code: str, *, months: bool = False) -> Metric:
    """A whole library count of losses, finds or claims over the chosen period, from the tallies.

    Item free: a lost copy or a claim is the library's, as a return is.
    `months`: its parts are a month row's detail (Q214 B), so it takes no
    grain finer than the month.
    """
    return Metric(
        code=code,
        tab=StatisticsTab.STOCKTAKE,
        sources=frozenset({Source.TALLY}),
        grains=_MONTH_GRAINS if months else _PERIOD_GRAINS,
        filters=_TALLY_FILTERS,
        privacy=Privacy.ITEM_FREE,
    )


def _hours_over(code: str, sources: frozenset[Source]) -> Metric:
    """A figure of the hours and visits over the chosen period: library wide and item free.

    It takes no filter: a door count and an opening hour belong to no
    collection, format or location.
    """
    return Metric(
        code=code,
        tab=StatisticsTab.HOURS,
        sources=sources,
        grains=_PERIOD_GRAINS,
        filters=UNFILTERED,
        privacy=Privacy.ITEM_FREE,
    )


def _discovery(code: str, grains: frozenset[Grain]) -> Metric:
    """A figure of how the catalogue is found and asked, from the tallies (design 4.16, CAT10).

    Item free and unfiltered: a search, a protocol request or a lookup names
    no copy and no reader, so no collection or format narrows it.
    """
    return Metric(
        code=code,
        tab=StatisticsTab.CATALOGUE,
        sources=frozenset({Source.TALLY}),
        grains=grains,
        filters=_TALLY_FILTERS,
        privacy=Privacy.ITEM_FREE,
    )


def _digital(code: str, grains: frozenset[Grain], *sources: Source) -> Metric:
    """A figure of the files lent over the chosen period (design 4.10).

    Item free: a loan of a file is counted with no borrower, as a desk loan
    is. Unfiltered, as the other tally figures are: the day rows name no
    collection or format.
    """
    return Metric(
        code=code,
        tab=StatisticsTab.DIGITAL,
        sources=frozenset(sources),
        grains=grains,
        filters=_TALLY_FILTERS,
        privacy=Privacy.ITEM_FREE,
    )


def _device(code: str, privacy: Privacy, *sources: Source) -> Metric:
    """A figure of the joined devices and their printers over the whole months of the period (design 4.11).

    Its parts are a month row's key, a station or a detail (Q214 B), so it
    takes no grain finer than the month, and nothing narrows it.
    """
    return Metric(
        code=code,
        tab=StatisticsTab.DEVICES,
        sources=frozenset(sources),
        grains=_MONTH_GRAINS,
        filters=_TALLY_FILTERS,
        privacy=privacy,
    )


#: Every figure, by its key. Sources name only what is built: a tally or a
#: snapshot joins a metric's sources with the phase that writes it.
METRICS: Final[Mapping[StatisticsMetric, Metric]] = MappingProxyType(
    {
        StatisticsMetric.COPIES_HELD: Metric(
            code="COL1",
            tab=StatisticsTab.COLLECTION,
            sources=frozenset({Source.LIVE}),
            grains=frozenset({Grain.NOW}),
            filters=_STOCK_FILTERS,
            privacy=Privacy.ITEM_FREE,
        ),
        StatisticsMetric.TITLES_HELD: Metric(
            code="COL2",
            tab=StatisticsTab.COLLECTION,
            sources=frozenset({Source.LIVE}),
            grains=frozenset({Grain.NOW}),
            filters=_STOCK_FILTERS,
            privacy=Privacy.ITEM_FREE,
        ),
        StatisticsMetric.ISSUES: Metric(
            code="CIR1",
            tab=StatisticsTab.CIRCULATION,
            sources=frozenset({Source.LIVE}),
            grains=frozenset({Grain.DAY, Grain.WEEK, Grain.MONTH, Grain.QUARTER, Grain.YEAR}),
            filters=_STOCK_FILTERS | {Filter.DOOR},
            privacy=Privacy.ITEM_FREE,
        ),
        StatisticsMetric.COPIES_PER_TITLE: _state_now(StatisticsTab.COLLECTION, "COL3", _STOCK_FILTERS),
        StatisticsMetric.STOCK_BY_FORMAT: _state_now(StatisticsTab.COLLECTION, "COL4", _STOCK_FILTERS),
        StatisticsMetric.STOCK_AGE: _state_now(StatisticsTab.COLLECTION, "COL6", _STOCK_FILTERS),
        StatisticsMetric.CONDITION: _state_now(StatisticsTab.COLLECTION, "COL7", _STOCK_FILTERS),
        StatisticsMetric.NOT_FOR_LOAN: _state_now(StatisticsTab.COLLECTION, "COL8", _STOCK_FILTERS),
        StatisticsMetric.OWNERSHIP_STATES: _state_now(StatisticsTab.COLLECTION, "COL10", _STOCK_FILTERS),
        StatisticsMetric.TURNOVER: _loans_over(StatisticsTab.COLLECTION, "USE1", _STOCK_FILTERS),
        StatisticsMetric.LOANS_PER_COPY: _loans_over(StatisticsTab.COLLECTION, "USE2", _STOCK_FILTERS),
        StatisticsMetric.NEVER_LENT: _state_now(StatisticsTab.COLLECTION, "USE3", _STOCK_FILTERS),
        StatisticsMetric.DEAD_STOCK: _state_now(StatisticsTab.COLLECTION, "USE5", _STOCK_FILTERS),
        StatisticsMetric.ON_LOAN: _state_now(StatisticsTab.COLLECTION, "USE8", _STOCK_FILTERS),
        StatisticsMetric.RENEWALS: _loans_over(StatisticsTab.CIRCULATION, "CIR2", _TALLY_FILTERS),
        StatisticsMetric.LOANS_WITH_RENEWALS: _loans_over(StatisticsTab.CIRCULATION, "CIR3", _TALLY_FILTERS),
        StatisticsMetric.RETURNS: _loans_over(StatisticsTab.CIRCULATION, "CIR4", _TALLY_FILTERS),
        StatisticsMetric.LATE_RETURNS: _loans_over(StatisticsTab.CIRCULATION, "CIR5", _TALLY_FILTERS),
        StatisticsMetric.LOAN_TIME: _loans_over(StatisticsTab.CIRCULATION, "CIR7", _TALLY_FILTERS),
        StatisticsMetric.RENEWALS_REFUSED: _loans_over(
            StatisticsTab.CIRCULATION, "CIR12", _TALLY_FILTERS, months=True
        ),
        StatisticsMetric.LOANS_BY_DOOR: _by_door(StatisticsTab.CIRCULATION, "CIR8"),
        StatisticsMetric.LOAD_BY_DOOR: _by_door(StatisticsTab.CIRCULATION, "WRK2"),
        # A station is enrolled for one member, so where each person has their
        # own, its load is that person's: an admin's alone (owner, Q302).
        StatisticsMetric.STATION_TRANSACTIONS: _by_door(StatisticsTab.DEVICES, "DEV3", Privacy.SYSTEM),
        StatisticsMetric.READING_ROOM_LOANS: _loans_over(StatisticsTab.CIRCULATION, "INH1", _TALLY_FILTERS),
        StatisticsMetric.USES_HERE: Metric(
            code="INH2",
            tab=StatisticsTab.CIRCULATION,
            sources=frozenset({Source.TALLY}),
            grains=_PERIOD_GRAINS,
            filters=_TALLY_FILTERS,
            privacy=Privacy.ITEM_FREE,
        ),
        StatisticsMetric.USE_WITH_IN_HOUSE: _loans_over(StatisticsTab.CIRCULATION, "INH3", _TALLY_FILTERS),
        StatisticsMetric.OVERDUE_NOW: Metric(
            code="CIR6",
            tab=StatisticsTab.CIRCULATION,
            sources=frozenset({Source.LIVE}),
            grains=frozenset({Grain.NOW}),
            filters=_STOCK_FILTERS,
            privacy=Privacy.ITEM_FREE,
        ),
        StatisticsMetric.VALID_CARDS: Metric(
            code="PAT1",
            tab=StatisticsTab.PATRONS,
            sources=frozenset({Source.LIVE}),
            grains=frozenset({Grain.NOW}),
            filters=frozenset({Filter.PATRON_CATEGORY}),
            privacy=Privacy.PATRON,
        ),
        StatisticsMetric.ACTIVE_BORROWERS: _patrons_over("PAT2", frozenset({Source.LIVE, Source.TALLY})),
        StatisticsMetric.NEW_REGISTRATIONS: _patrons_over("PAT3", frozenset({Source.TALLY})),
        StatisticsMetric.CARDS_LAPSED: _patrons_over("PAT4", frozenset({Source.LIVE, Source.TALLY})),
        StatisticsMetric.ERASURES: _patrons_over("PAT5", frozenset({Source.TALLY})),
        StatisticsMetric.CARDS_BY_CATEGORY: _state_now(
            StatisticsTab.PATRONS, "PAT6", frozenset({Filter.PATRON_CATEGORY}), privacy=Privacy.PATRON
        ),
        StatisticsMetric.CATCHMENT: _state_now(
            StatisticsTab.PATRONS, "PAT7", frozenset({Filter.PATRON_CATEGORY}), privacy=Privacy.PATRON
        ),
        StatisticsMetric.SELF_SERVICE: _state_now(
            StatisticsTab.PATRONS, "PAT8", frozenset({Filter.PATRON_CATEGORY}), privacy=Privacy.PATRON
        ),
        StatisticsMetric.REACHABLE: _state_now(
            StatisticsTab.PATRONS, "PAT9", frozenset({Filter.PATRON_CATEGORY}), privacy=Privacy.PATRON
        ),
        StatisticsMetric.FEE_EXEMPT: _state_now(
            StatisticsTab.PATRONS, "PAT10", frozenset({Filter.PATRON_CATEGORY}), privacy=Privacy.PATRON
        ),
        StatisticsMetric.APPROVAL_REQUESTS: Metric(
            code="REQ1",
            tab=StatisticsTab.REQUESTS,
            sources=frozenset({Source.TALLY}),
            grains=_PERIOD_GRAINS,
            filters=_TALLY_FILTERS,
            privacy=Privacy.ITEM_FREE,
        ),
        StatisticsMetric.PICKUPS_FILED: _requests_over("REQ2", months=True),
        StatisticsMetric.PICKUP_OUTCOMES: _requests_over("REQ3"),
        StatisticsMetric.PICKUP_TIMES: _requests_over("REQ4"),
        StatisticsMetric.PUT_BACK: _state_now(StatisticsTab.REQUESTS, "REQ5", UNFILTERED),
        StatisticsMetric.HOLDS: _requests_over("REQ6"),
        StatisticsMetric.HOLD_QUEUES: _state_now(StatisticsTab.REQUESTS, "REQ7", UNFILTERED),
        StatisticsMetric.REQUEST_LIMIT_HITS: _requests_over("REQ8", months=True),
        StatisticsMetric.DEMAND_PRESSURE: _state_now(StatisticsTab.REQUESTS, "USE9", UNFILTERED),
        StatisticsMetric.BUY_SIGNALS: _state_now(StatisticsTab.REQUESTS, "ACQ8", UNFILTERED),
        StatisticsMetric.PROCESSING_BACKLOG: Metric(
            code="WRK6",
            tab=StatisticsTab.CATALOGUE,
            sources=frozenset({Source.LIVE}),
            grains=frozenset({Grain.NOW}),
            filters=_STOCK_FILTERS,
            privacy=Privacy.ITEM_FREE,
        ),
        StatisticsMetric.MISSING_FIELDS: _state_now(StatisticsTab.CATALOGUE, "CAT1", _RECORD_FILTERS),
        StatisticsMetric.RECORD_ORIGIN: _state_now(StatisticsTab.CATALOGUE, "CAT2", _RECORD_FILTERS),
        StatisticsMetric.EDITED_HERE: _state_now(StatisticsTab.CATALOGUE, "CAT3", _RECORD_FILTERS),
        StatisticsMetric.AUTHORITY_WORK: _state_now(StatisticsTab.CATALOGUE, "CAT4", _RECORD_FILTERS),
        StatisticsMetric.DUPLICATES: _state_now(StatisticsTab.CATALOGUE, "CAT5", _RECORD_FILTERS),
        StatisticsMetric.COPY_IDENTITY: _state_now(StatisticsTab.CATALOGUE, "CAT6", _STOCK_FILTERS),
        StatisticsMetric.CLASSIFICATION_COVERAGE: _state_now(
            StatisticsTab.CATALOGUE, "CAT7", _RECORD_FILTERS
        ),
        StatisticsMetric.LOCATION_HYGIENE: _state_now(StatisticsTab.CATALOGUE, "CAT8", _STOCK_FILTERS),
        StatisticsMetric.CATALOGUE_RECORDS: Metric(
            code="CAT9",
            tab=StatisticsTab.CATALOGUE,
            sources=frozenset({Source.LIVE}),
            grains=_PERIOD_GRAINS,
            filters=_RECORD_FILTERS,
            privacy=Privacy.ITEM_FREE,
        ),
        StatisticsMetric.STOCKTAKES: _over_the_period(StatisticsTab.STOCKTAKE, "STK1"),
        StatisticsMetric.MISSING_AT_STOCKTAKE: _over_the_period(StatisticsTab.STOCKTAKE, "STK2"),
        StatisticsMetric.MISPLACED: _over_the_period(StatisticsTab.STOCKTAKE, "STK3"),
        StatisticsMetric.FOUND_BY_SEARCH: _over_the_period(StatisticsTab.STOCKTAKE, "STK4"),
        StatisticsMetric.UNKNOWN_CODES: _over_the_period(StatisticsTab.STOCKTAKE, "STK5"),
        StatisticsMetric.NOT_CHECKED_LATELY: _state_now(
            StatisticsTab.STOCKTAKE, "STK6", frozenset({Filter.LOCATION})
        ),
        StatisticsMetric.DEVICES: _state_now(StatisticsTab.DEVICES, "DEV1", UNFILTERED),
        StatisticsMetric.LABELS: Metric(
            code="DEV8",
            tab=StatisticsTab.DEVICES,
            sources=frozenset({Source.LIVE}),
            grains=_PERIOD_GRAINS,
            filters=_STOCK_FILTERS,
            privacy=Privacy.ITEM_FREE,
        ),
        StatisticsMetric.STORAGE: _state_now(
            StatisticsTab.SYSTEM, "SYS1", UNFILTERED, privacy=Privacy.SYSTEM
        ),
        StatisticsMetric.RETENTION: _state_now(
            StatisticsTab.SYSTEM, "SYS4", UNFILTERED, privacy=Privacy.SYSTEM
        ),
        StatisticsMetric.FEES_CHARGED: _money("FEE1", _PERIOD_GRAINS),
        StatisticsMetric.FEES_SETTLED: _money("FEE2", _PERIOD_GRAINS),
        StatisticsMetric.FEES_OUTSTANDING: _money("FEE3", _PERIOD_GRAINS),
        StatisticsMetric.FEES_ACCRUING: _money("FEE6", frozenset({Grain.NOW})),
        StatisticsMetric.FEE_COLLECTION_RATE: _money("FEE7", _PERIOD_GRAINS),
        StatisticsMetric.SCHEDULED_HOURS: _hours_over("HRS1", frozenset({Source.LIVE, Source.SNAPSHOT})),
        StatisticsMetric.VISITS: _hours_over("HRS5", frozenset({Source.HAND})),
        StatisticsMetric.LOANS_PER_OPEN_HOUR: _hours_over(
            "HRS6", frozenset({Source.LIVE, Source.TALLY, Source.SNAPSHOT})
        ),
        StatisticsMetric.LOST: _losses_over("LOS1", months=True),
        StatisticsMetric.CLAIMS: _losses_over("LOS2"),
        StatisticsMetric.FOUND_AGAIN: _losses_over("LOS3"),
        # Beside the losses it answers, on their tab; money, so an admin's alone.
        StatisticsMetric.REPLACEMENT_RECOVERED: Metric(
            code="LOS4",
            tab=StatisticsTab.STOCKTAKE,
            sources=frozenset({Source.LIVE}),
            grains=_PERIOD_GRAINS,
            filters=UNFILTERED,
            privacy=Privacy.MONEY,
        ),
        StatisticsMetric.VIRTUAL_VISITS: _hours_over("HRS7", frozenset({Source.TALLY})),
        StatisticsMetric.CATALOGUE_SEARCHES: _discovery("DSC1", _PERIOD_GRAINS),
        StatisticsMetric.EMPTY_SEARCHES: _discovery("DSC2", _PERIOD_GRAINS),
        StatisticsMetric.AVAILABILITY_ASKS: _discovery("DSC3", _PERIOD_GRAINS),
        StatisticsMetric.PROTOCOL_USE: _discovery("DSC4", _PERIOD_GRAINS),
        StatisticsMetric.LOOKUPS: _discovery("CAT10", _MONTH_GRAINS),
        StatisticsMetric.FILE_LOANS: _digital("DIG1", _PERIOD_GRAINS, Source.LIVE, Source.TALLY),
        StatisticsMetric.FILE_TURNAWAYS: _digital("DIG2", _PERIOD_GRAINS, Source.TALLY),
        StatisticsMetric.FILE_SATURATION: _digital("DIG3", _MONTH_GRAINS, Source.LIVE),
        StatisticsMetric.FILE_DELIVERY: _digital("DIG4", _PERIOD_GRAINS, Source.LIVE, Source.TALLY),
        StatisticsMetric.FILE_LOANS_BY_BASIS: _digital("DIG5", _MONTH_GRAINS, Source.TALLY),
        StatisticsMetric.READER_APP_USE: _digital("DIG6", _MONTH_GRAINS, Source.TALLY),
        StatisticsMetric.LCP_LICENCES: _digital("DIG7", _MONTH_GRAINS, Source.TALLY),
        StatisticsMetric.FILES_HELD: _state_now(StatisticsTab.DIGITAL, "DIG8", _RECORD_FILTERS),
        # A station is one member's, so its time online and away is an admin's alone (Q302).
        StatisticsMetric.DEVICE_UPTIME: _device("DEV2", Privacy.SYSTEM, Source.TALLY),
        StatisticsMetric.LECTERN_USE: _device("DEV4", Privacy.ITEM_FREE, Source.TALLY),
        # A job count names no copy, as money's counts do not (`tallies.count_printed`).
        StatisticsMetric.PRINT_VOLUME: _device("DEV5", Privacy.ITEM_FREE, Source.TALLY),
        StatisticsMetric.PRINTER_OFFLINE: _device("DEV6", Privacy.SYSTEM, Source.TALLY, Source.LIVE),
        StatisticsMetric.VISITOR_DEVICES: _device("DEV7", Privacy.ITEM_FREE, Source.TALLY, Source.LIVE),
    }
)


def readable_by(metric: StatisticsMetric, *, admin: bool) -> bool:
    """Whether a member, or an admin, may read this figure."""
    return admin or METRICS[metric].privacy is Privacy.ITEM_FREE


def reads_the_period(metric: StatisticsMetric) -> bool:
    """Whether the figure is over the chosen period, rather than the state now."""
    return METRICS[metric].grains != {Grain.NOW}


# ── Periods ───────────────────────────────────────────────────────────────────


class PeriodRefused(ValueError):
    """A period the request cannot have: an unfinished custom range, or one past the budget."""


@dataclass(frozen=True)
class Period:
    """A span of whole days in the library's zone: `start` and the day after the last."""

    start: date
    end: date

    @property
    def last(self) -> date:
        """The last day inside the period."""
        return self.end - timedelta(days=1)


def _first_of_quarter(day: date) -> date:
    return date(day.year, 3 * ((day.month - 1) // 3) + 1, 1)


def _months_on(day: date, months: int) -> date:
    """The first of the month `months` after `day`'s month."""
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def _calendar(kind: StatisticsPeriod, on: date) -> Period:
    """The calendar span of this kind holding `on`."""
    if kind is StatisticsPeriod.DAY:
        return Period(on, on + timedelta(days=1))
    if kind is StatisticsPeriod.WEEK:
        monday = on - timedelta(days=on.weekday())
        return Period(monday, monday + timedelta(days=7))
    if kind is StatisticsPeriod.MONTH:
        return Period(on.replace(day=1), _months_on(on, 1))
    if kind is StatisticsPeriod.QUARTER:
        first = _first_of_quarter(on)
        return Period(first, _months_on(first, 3))
    return Period(date(on.year, 1, 1), date(on.year + 1, 1, 1))


def period(kind: StatisticsPeriod, on: date, start: date | None, last: date | None) -> Period:
    """The period the bar chose: the span of `kind` holding `on`, or `start` to `last` for custom.

    Raises `PeriodRefused` for a custom range missing a day, running
    backwards, or longer than `CUSTOM_DAYS_MAX`, and for a day outside `DAYS`.
    """
    _refuse_outside_days(on, start, last)
    if kind is not StatisticsPeriod.CUSTOM:
        return _calendar(kind, on)
    if start is None or last is None:
        raise PeriodRefused("A custom period needs its first and its last day.")
    if last < start:
        raise PeriodRefused("A custom period's last day comes before its first.")
    if (last - start).days >= CUSTOM_DAYS_MAX:
        raise PeriodRefused(f"A custom period is at most {CUSTOM_DAYS_MAX} days long.")
    return Period(start, last + timedelta(days=1))


def _refuse_outside_days(*days: date | None) -> None:
    first, final = DAYS
    if any(day is not None and not first <= day <= final for day in days):
        raise PeriodRefused(f"A period lies between {first.isoformat()} and {final.isoformat()}.")


def _a_year_before(day: date) -> date:
    """The same date a year earlier; 29 February becomes the 28th."""
    try:
        return day.replace(year=day.year - 1)
    except ValueError:
        return day.replace(year=day.year - 1, day=28)


def compared_with(kind: StatisticsPeriod, chosen: Period, comparison: StatisticsComparison) -> Period | None:
    """The period `chosen` is set beside, or None.

    **The previous span is a calendar one** for a month, quarter or year, so
    March is set beside February whatever their lengths; a day, a week and a
    custom range step back by their own length. **The same span last year** is
    the ISO week 52 weeks back, so a Monday stays a Monday, and the same dates
    otherwise.
    """
    if comparison is StatisticsComparison.NONE:
        return None
    length = chosen.end - chosen.start
    if comparison is StatisticsComparison.LAST_YEAR:
        if kind is StatisticsPeriod.WEEK:
            return Period(chosen.start - timedelta(weeks=52), chosen.end - timedelta(weeks=52))
        return Period(_a_year_before(chosen.start), _a_year_before(chosen.end))
    if kind in {StatisticsPeriod.MONTH, StatisticsPeriod.QUARTER, StatisticsPeriod.YEAR}:
        return _calendar(kind, chosen.start - timedelta(days=1))
    return Period(chosen.start - length, chosen.start)


def today(db: Session, now: datetime) -> date:
    """`now`, naive UTC, as a date in the library's zone, or in UTC where none is chosen."""
    return now.replace(tzinfo=UTC).astimezone(fees.zone(db) or UTC).date()


def _instant(db: Session, day: date) -> datetime:
    """The start of `day` in the library's zone, as the naive UTC every stored stamp uses."""
    local = datetime.combine(day, time(), tzinfo=fees.zone(db) or UTC)
    return local.astimezone(UTC).replace(tzinfo=None)


def _between(ask: _Ask) -> tuple[datetime, datetime]:
    """The period's first and end instants, naive UTC."""
    return _instant(ask.db, ask.span.start), _instant(ask.db, ask.span.end)


# ── The figures ───────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Reading:
    """One figure read: the number, its parts by key, and whether it is whole."""

    value: int
    parts: tuple[tuple[str, int], ...] = ()
    complete: bool = True
    #: The part whose count `value` repeats, where it is one: a share's
    #: figure is its own part, and hides with it.
    headline: str | None = None
    #: The parts hidden as a small group, or as the cell that would give one
    #: back (`suppress`). A hidden figure is sent as 0.
    hidden: frozenset[str] = frozenset()
    #: Parts that are a whole library count beside the figure rather than a
    #: group of it, so `suppress` never sees them and they are sent as they
    #: are, as a whole library total is (owner, Q240 and Q241).
    totals: frozenset[str] = frozenset()
    #: Parts keyed by a group's own name, a category or a postcode area: the
    #: hidden ones merge into `HIDDEN_GROUPS` (owner, Q244).
    named: bool = False
    #: The value hides though it repeats no part: a named figure's hidden
    #: groups are too few for it to show, which would give them back.
    withheld: bool = False

    @property
    def value_hidden(self) -> bool:
        """Whether `value` is hidden: a hidden part's count, or `withheld`."""
        return self.withheld or (self.headline is not None and self.headline in self.hidden)


@dataclass(frozen=True)
class Tile:
    """One figure on the overview, with its comparison where it reads the period."""

    metric: StatisticsMetric
    reading: Reading
    compared: Reading | None


@dataclass(frozen=True)
class Overview:
    """The overview tab: the period read, the one set beside it, and every tile the reader may see."""

    chosen: Period
    comparison: Period | None
    tiles: tuple[Tile, ...]


@dataclass(frozen=True)
class _Ask:
    """What a reader is handed: the session, the period, the clock, and who reads."""

    db: Session
    span: Period
    now: datetime
    admin: bool
    #: The stocktakes `_walks` read, by period: STK1 to STK5 each read them, so
    #: without it one tab reads and parses every frozen report ten times.
    #: Shared by `replace`, which copies every field it is not handed, and
    #: keyed by the period because a comparison is the one field it changes.
    walked: dict[Period, tuple[Walk, ...]] = field(default_factory=dict, compare=False, repr=False)
    #: `lending.queues` at `now`, by `now`: REQ7, USE9 and ACQ8 each read it,
    #: so without it the requests tab reads every queue three times. Keyed as
    #: `walked` is, so a copy by `replace` shares it.
    queued: dict[datetime, list[lending.Queue]] = field(default_factory=dict, compare=False, repr=False)


def _for_the_reader(ask: _Ask, shelf: Shelf) -> Shelf:
    """`shelf`, less the copies on a restricted shelf unless an admin reads.

    **Every copy figure goes through this**, the item free ones included: a
    member who reads the library's count and their own shelf's has the
    restricted stock by subtraction, and a collection filter would hand it over
    outright. Removing it sends members counts over copies `visible_to` hides
    from them, with nothing red but `TestARestrictedCopy`.
    """
    return shelf if ask.admin else shelf.where(outside_restricted())


def _library(ask: _Ask) -> Shelf:
    """The library's copies this reader may count, of any ownership."""
    return _for_the_reader(ask, Shelf.of_the_library(ask.db))


def _library_trash(ask: _Ask) -> Shelf:
    """The library's trashed copies this reader may count."""
    return _for_the_reader(ask, Shelf.trashed_of_the_library(ask.db))


def _stock(ask: _Ask) -> Shelf:
    """The library's owned copies this reader may count: what stock means (COL1)."""
    return _library(ask).where(Book.ownership == OwnershipStatus.OWNED)


def _copies_held(ask: _Ask) -> Reading:
    return Reading(_stock(ask).count())


def _titles_held(ask: _Ask) -> Reading:
    titles = _stock(ask).select(func.count(func.distinct(Book.instance_id))).scalar()
    return Reading(titles or 0)


def _issued_on(shelf: Shelf, start: datetime, end: datetime, *, reading_room: bool = False) -> int:
    """Loans issued between the two instants over the copies on `shelf`; `reading_room`, those alone."""
    query = (
        shelf.select(func.count(Loan.id))
        .join(Loan, Loan.book_id == Book.id)
        .filter(Loan.loaned_at >= start, Loan.loaned_at < end)
    )
    if reading_room:
        query = query.filter(Loan.in_building.is_(True))
    return query.scalar() or 0


def _kept_since(db: Session, now: datetime) -> datetime | None:
    """The oldest instant every loan is still kept from, or None where every loan is kept."""
    days = circulation.retention(db).days
    return None if days is None else now - timedelta(days=days)


def _issues(ask: _Ask) -> Reading:
    """CIR1: loans issued in the period, from the tallies where they counted all of it.

    Otherwise live, of copies kept or since trashed, and **partial when the
    period reaches past the retention window**, since a returned loan older
    than it may have been deleted.
    """
    counted, whole = _tallied(ask, tallies.Measure.ISSUED)
    if whole:
        return Reading(counted[tallies.Measure.ISSUED])
    start, end = _between(ask)
    issued = _issued_on(_library(ask), start, end) + _issued_on(_library_trash(ask), start, end)
    kept_since = _kept_since(ask.db, ask.now)
    return Reading(issued, complete=kept_since is None or start >= kept_since)


#: The overdue bands, by days past due: each band holds a loan at most this
#: many days late and more than the band before it. The last has no bound.
OVERDUE_BANDS: Final = (("1_7", 7), ("8_30", 30), ("31_90", 90))
OVER_90: Final = "over_90"


def _overdue_now(ask: _Ask) -> Reading:
    """CIR6: open loans past due now, in bands of days late.

    **A sum per band rather than a GROUP BY over a CASE**: the CASE carries
    bound instants, and PostgreSQL refuses a grouped expression whose
    parameters it cannot match to the selected one.
    """
    now = ask.now
    floors = [now - timedelta(days=days) for _, days in OVERDUE_BANDS]
    later = [Loan.due_at < floor for floor in floors]
    bands = [
        ~later[0],
        *(later[index - 1] & ~later[index] for index in range(1, len(later))),
        later[-1],
    ]
    row = (
        _library(ask)
        .select(func.count(Loan.id), *(func.sum(case((band, 1), else_=0)) for band in bands))
        .join(Loan, Loan.book_id == Book.id)
        .filter(*notifications.overdue_clauses(now))
        .one()
    )
    total, *each = row
    keys = [key for key, _ in OVERDUE_BANDS] + [OVER_90]
    return Reading(total or 0, tuple((key, count or 0) for key, count in zip(keys, each, strict=True)))


def _valid_cards(ask: _Ask) -> Reading:
    """PAT1: patrons whose card is unset or valid today.

    `expires_on` is the card's last valid day: the printed card reads "valid
    until" it. So a card running to 31 December counts on 31 December, which is
    the day the yearly return reads.
    """
    valid = ask.db.query(func.count(Patron.id)).filter(_valid_on(today(ask.db, ask.now))).scalar()
    return Reading(valid or 0)


# ── Patrons and registration (design 4.6) ─────────────────────────────────────
#
# Every figure here is patron data (`Privacy.PATRON`): an admin's alone, and
# each one's parts thresholded by `suppress` before it leaves this module.


def _valid_on(on: date) -> ColumnElement[bool]:
    """A card unset, or valid on `on`: its last valid day is `on` or later (PAT1)."""
    return Patron.expires_on.is_(None) | (Patron.expires_on >= on)


def suppress(cells: Mapping[str, int]) -> frozenset[str]:
    """The cells a figure from patron data must hide (owner, Q216 B).

    **Primary**: a cell counting someone but fewer than `SMALLEST_GROUP`. A
    cell of none hides nothing, so it stays while nothing else hides.
    **Secondary**: while the cells hidden are one, or add up to fewer than
    `SMALLEST_GROUP`, the smallest cell still shown hides too, **a cell of none
    included**. Otherwise a total, which the screen shows, less the cells shown
    gives the hidden one back: 3 valid cards less a shown 0 without an email is
    3 with one. Two hidden ones of 1 and 1 are given back by their sum of 2.
    Which cells hid for which reason is not told: a cell known to be large
    would narrow its neighbour down.

    Ties hide the cell whose key sorts first, so a figure hides the same
    cells each time it is read.
    """
    hidden = {key for key, value in cells.items() if 0 < value < SMALLEST_GROUP}
    shown = sorted((value, key) for key, value in cells.items() if key not in hidden)
    while hidden and shown and _recoverable(hidden, cells):
        hidden.add(shown.pop(0)[1])
    return frozenset(hidden)


def _recoverable(hidden: AbstractSet[str], cells: Mapping[str, int]) -> bool:
    return len(hidden) == 1 or sum(cells[key] for key in hidden) < SMALLEST_GROUP


def _thresholded(reading: Reading) -> Reading:
    """`reading` with every hidden part, and its value where it repeats one, sent as 0.

    Its `totals` are left out of `suppress`: a library wide count is no group.
    """
    hidden = suppress({key: value for key, value in reading.parts if key not in reading.totals})
    if reading.named and hidden:
        return _merged(reading, hidden)
    shown = replace(reading, hidden=hidden)
    return replace(
        shown,
        value=0 if shown.value_hidden else reading.value,
        parts=tuple((key, 0 if key in hidden else value) for key, value in reading.parts),
    )


def _merged(reading: Reading, hidden: frozenset[str]) -> Reading:
    """A named figure with its `hidden` groups as one `HIDDEN_GROUPS` part, sent as 0 (owner, Q244).

    A hidden part's own key would say a group of one to four lives in that
    area. Its value hides too where fewer than two groups, or fewer than
    `SMALLEST_GROUP` cards, hide: less the parts shown it would give them back.
    """
    withheld = _recoverable(hidden, dict(reading.parts))
    shown = tuple(part for part in reading.parts if part[0] not in hidden)
    return replace(
        reading,
        value=0 if withheld else reading.value,
        parts=(*shown, (HIDDEN_GROUPS, 0)),
        hidden=frozenset({HIDDEN_GROUPS}),
        withheld=withheld,
    )


def _whole_years(span: Period) -> tuple[int, int] | None:
    """The first and last calendar year of `span`, where it is whole years and nothing else."""
    aligned = (span.start.month, span.start.day, span.end.month, span.end.day) == (1, 1, 1, 1)
    return (span.start.year, span.end.year - 1) if aligned else None


def _borrowers(shelf: Shelf, start: datetime, end: datetime) -> set[int]:
    """The patrons issued a loan between the two instants of a copy on `shelf`."""
    rows = (
        shelf.select(Loan.loaned_to_patron_id)
        .join(Loan, Loan.book_id == Book.id)
        .filter(Loan.loaned_at >= start, Loan.loaned_at < end, Loan.loaned_to_patron_id.is_not(None))
        .distinct()
        .all()
    )
    return {patron_id for (patron_id,) in rows}


def _active_borrowers(ask: _Ask) -> Reading:
    """PAT2: patrons who borrowed in the period (ISO 2789 active users; owner, Q215 B).

    **Whole calendar years read `borrower_years`**, which outlives the loans,
    and are whole where the tallies are. Any other period reads the loans kept,
    and is partial where it reaches past the retention window. A loan to a
    member counts nowhere here: active users are patrons.
    """
    years = _whole_years(ask.span)
    if years is not None and _tallied_whole(ask):
        counted = (
            ask.db.query(func.count(func.distinct(BorrowerYear.patron_id)))
            .filter(BorrowerYear.year.between(*years))
            .scalar()
        )
        return Reading(counted or 0)
    start, end = _between(ask)
    borrowers = _borrowers(_library(ask), start, end) | _borrowers(_library_trash(ask), start, end)
    kept_since = _kept_since(ask.db, ask.now)
    return Reading(len(borrowers), complete=kept_since is None or start >= kept_since)


def _new_registrations(ask: _Ask) -> Reading:
    """PAT3: patrons registered in the period (DBS 11), erased ones still counted."""
    counted, whole = _tallied(ask, tallies.Measure.ENROLLED)
    return Reading(counted[tallies.Measure.ENROLLED], complete=whole)


def _cards_lapsed(ask: _Ask) -> Reading:
    """PAT4: cards whose last valid day fell in the period, beside the cards renewed in it.

    The lapsed are read from the register as it stands, so a patron erased
    since is not among them; the renewals are the tallies'.
    """
    lapsed = (
        ask.db.query(func.count(Patron.id))
        .filter(Patron.expires_on >= ask.span.start, Patron.expires_on < ask.span.end)
        .scalar()
    )
    counted, whole = _tallied(ask, tallies.Measure.RENEWED_CARD)
    renewed = ((RENEWED, counted[tallies.Measure.RENEWED_CARD]),)
    return Reading(lapsed or 0, renewed, complete=whole, totals=frozenset({RENEWED}))


def _erasures(ask: _Ask) -> Reading:
    """PAT5: patrons erased in the period, nobody named."""
    counted, whole = _tallied(ask, tallies.Measure.ERASED)
    return Reading(counted[tallies.Measure.ERASED], complete=whole)


def _cards_by_category(ask: _Ask) -> Reading:
    """PAT6: valid cards by the category they are in, by its name; `NO_GROUP` for none.

    Two categories of one name are one part: the screen could not tell them apart.
    """
    rows = (
        ask.db.query(PatronCategory.name, func.count(Patron.id))
        .select_from(Patron)
        .outerjoin(PatronCategory, PatronCategory.id == Patron.category_id)
        .filter(_valid_on(today(ask.db, ask.now)))
        .group_by(PatronCategory.name)
        .all()
    )
    return _grouped(Counter({name or NO_GROUP: count for name, count in rows}))


def postcode_area(postcode: str | None) -> str:
    """A postcode's first `POSTCODE_AREA` characters, spaces left out, upper case; `NO_GROUP` for none.

    Never the whole postcode: a street's few cards would be a group of one (Q216 B).
    """
    return "".join((postcode or "").split()).upper()[:POSTCODE_AREA] or NO_GROUP


def _catchment(ask: _Ask) -> Reading:
    """PAT7: valid cards by postcode area."""
    rows = (
        ask.db.query(Patron.postcode, func.count(Patron.id))
        .filter(_valid_on(today(ask.db, ask.now)))
        .group_by(Patron.postcode)
        .all()
    )
    areas: Counter[str] = Counter()
    for postcode, count in rows:
        areas[postcode_area(postcode)] += count
    return _grouped(areas)


def _grouped(cells: Counter[str]) -> Reading:
    """Every cell as a part keyed by its group's name, largest first, under their total."""
    return Reading(
        cells.total(), tuple(sorted(cells.items(), key=lambda cell: (-cell[1], cell[0]))), named=True
    )


def _share_of_valid(ask: _Ask, clause: ColumnElement[bool], keys: tuple[str, str]) -> Reading:
    """The valid cards `clause` holds for, as the first part, and the rest as the second."""
    held, valid = (
        ask.db.query(func.coalesce(func.sum(case((clause, 1), else_=0)), 0), func.count(Patron.id))
        .filter(_valid_on(today(ask.db, ask.now)))
        .one()
    )
    return Reading(held, ((keys[0], held), (keys[1], valid - held)), headline=keys[0])


def _self_service(ask: _Ask) -> Reading:
    """PAT8: valid cards whose patron opened an account of their own."""
    account = exists().where(PatronAccount.patron_id == Patron.id)
    return _share_of_valid(ask, account, ("with_account", "without_account"))


def _reachable(ask: _Ask) -> Reading:
    """PAT9: valid cards whose patron gave an email address, which a notice can reach."""
    email = Patron.email.is_not(None) & (Patron.email != "")
    return _share_of_valid(ask, email, ("with_email", "without_email"))


def _fee_exempt(ask: _Ask) -> Reading:
    """PAT10: valid cards exempt from fees."""
    return _share_of_valid(ask, Patron.fee_exempt.is_(True), ("exempt", "liable"))


# ── Requests (design 4.7) ─────────────────────────────────────────────────────


def _approval_requests(ask: _Ask) -> Reading:
    """REQ1: approval requests filed in the period, beside how many were approved,
    declined and cancelled in it, and the mean wait for a decision in whole minutes.

    From the tallies alone, so a period before their epoch reads partial. A
    mean rather than the design's median: the tallies sum the minutes.
    """
    counted, whole = _tallied(ask, *_REQUEST_MEASURES)
    decided = counted[tallies.Measure.REQUEST_APPROVED] + counted[tallies.Measure.REQUEST_DECLINED]
    mean = counted[tallies.Measure.DECISION_MINUTES] // decided if decided else 0
    parts = (*((part, counted[measure]) for part, measure in _REQUEST_PARTS), (DECISION_MINUTES, mean))
    return Reading(counted[tallies.Measure.REQUEST_FILED], parts, complete=whole)


_REQUEST_PARTS: Final = (
    ("approved", tallies.Measure.REQUEST_APPROVED),
    ("declined", tallies.Measure.REQUEST_DECLINED),
    ("cancelled", tallies.Measure.REQUEST_CANCELLED),
)
_REQUEST_MEASURES: Final = (
    tallies.Measure.REQUEST_FILED,
    tallies.Measure.DECISION_MINUTES,
    *(measure for _, measure in _REQUEST_PARTS),
)


def _pickups_filed(ask: _Ask) -> Reading:
    """REQ2: copies put aside in the period, by the door that filed them (`PickupSource`)."""
    return _by_detail(ask, tallies.Measure.PICKUP_FILED)


def _pickup_outcomes(ask: _Ask) -> Reading:
    """REQ3: pickups closed in the period, by how; the screen draws each as a share of the whole.

    A lapse counts in the month a write first stores it (`lending.store_lapses`),
    so a ready copy past its date that nobody has touched yet is not in it,
    and one stored late counts late. **A count of pickups closed, not a
    funnel from REQ2**: a pickup passed on counts `not_found` and its
    successor's outcome too, while the request was filed once.
    """
    counted, whole = _tallied(ask, *(measure for _, measure in _OUTCOME_PARTS))
    parts = tuple((part, counted[measure]) for part, measure in _OUTCOME_PARTS)
    return Reading(sum(value for _, value in parts), parts, complete=whole)


_OUTCOME_PARTS: Final = (
    ("collected", tallies.Measure.PICKUP_COLLECTED),
    ("cancelled", tallies.Measure.PICKUP_CANCELLED),
    ("lapsed", tallies.Measure.PICKUP_LAPSED),
    ("not_found", tallies.Measure.PICKUP_NOT_FOUND),
)

#: REQ4's part: the mean minutes a collected copy stood on the counter.
COLLECT_MINUTES: Final = "collect_minutes"


def _pickup_times(ask: _Ask) -> Reading:
    """REQ4: the mean whole minutes from filing to the counter, beside the mean on the counter.

    Means rather than the design's median and p90, as REQ1's wait: the
    tallies sum the minutes. Each mean is over its own count, so a copy lent
    before it reached the counter adds no wait there.
    """
    counted, whole = _tallied(ask, *_TIME_MEASURES)
    ready = counted[tallies.Measure.PICKUP_READY]
    collected = counted[tallies.Measure.COLLECTED_FROM_COUNTER]
    parts = (
        ("ready", ready),
        (COLLECT_MINUTES, _mean(counted[tallies.Measure.COLLECT_MINUTES], collected)),
        ("collected_from_counter", collected),
    )
    return Reading(_mean(counted[tallies.Measure.FETCH_MINUTES], ready), parts, complete=whole)


_TIME_MEASURES: Final = (
    tallies.Measure.PICKUP_READY,
    tallies.Measure.FETCH_MINUTES,
    tallies.Measure.COLLECTED_FROM_COUNTER,
    tallies.Measure.COLLECT_MINUTES,
)


def _mean(total: int, over: int) -> int:
    """`total` over `over`, rounded down to a whole unit; 0 over nothing."""
    return total // over if over else 0


def _put_back(ask: _Ask) -> Reading:
    """REQ5: copies that reached the counter, were not collected and wait to go back to the shelf, now.

    Beside them the fetch inbox's other two lists, read as the inbox reads
    them, over the copies this reader may count.
    """
    counts = lending.inbox_counts(_library(ask), ask.now)
    parts = (("to_fetch", counts[InboxTab.TO_FETCH]), ("on_the_counter", counts[InboxTab.ON_THE_COUNTER]))
    return Reading(counts[InboxTab.TO_PUT_BACK], parts)


def _holds(ask: _Ask) -> Reading:
    """REQ6: holds placed in the period, beside how many filled, were cancelled and expired in it, and
    the mean whole days a filled one waited.

    **Filled and its wait are net of the holds returned to the queue**
    (`lending.release_hold`), which count again when they fill again. Net
    never below zero: a return in the period whose fill fell before it reads
    as no fill rather than a negative.
    """
    counted, whole = _tallied(ask, *_HOLD_MEASURES)
    filled = _net(counted, tallies.Measure.HOLD_FILLED, tallies.Measure.HOLD_RETURNED)
    waited = _net(counted, tallies.Measure.WAIT_DAYS, tallies.Measure.RETURNED_WAIT_DAYS)
    parts = (
        ("filled", filled),
        *((part, counted[measure]) for part, measure in _HOLD_PARTS),
        (WAIT_DAYS, _mean(waited, filled)),
    )
    return Reading(counted[tallies.Measure.HOLD_PLACED], parts, complete=whole)


def _net(counted: Counter[str], measure: tallies.Measure, less: tallies.Measure) -> int:
    """`measure` less `less`, never below zero."""
    return max(0, counted[measure] - counted[less])


#: REQ6's part: the mean whole days a hold filled in the period waited.
WAIT_DAYS: Final = "wait_days"
_HOLD_PARTS: Final = (
    ("cancelled", tallies.Measure.HOLD_CANCELLED),
    ("expired", tallies.Measure.HOLD_EXPIRED),
)
_HOLD_MEASURES: Final = (
    tallies.Measure.HOLD_PLACED,
    tallies.Measure.HOLD_FILLED,
    tallies.Measure.HOLD_RETURNED,
    tallies.Measure.WAIT_DAYS,
    tallies.Measure.RETURNED_WAIT_DAYS,
    *(measure for _, measure in _HOLD_PARTS),
)


def _lost(ask: _Ask) -> Reading:
    """LOS1: copies gone lost in the period, by how (`tallies.Loss`)."""
    return _by_detail(ask, tallies.Measure.LOST)


def _claims(ask: _Ask) -> Reading:
    """LOS2: claims returned made in the period, beside how many ended in it and how.

    **Not a funnel**: a claim made in one period may end in the next, so the
    parts need not sum to the figure.
    """
    counted, whole = _tallied(ask, tallies.Measure.CLAIMED, *(measure for _, measure in _CLAIM_ENDS))
    parts = tuple((part, counted[measure]) for part, measure in _CLAIM_ENDS)
    return Reading(counted[tallies.Measure.CLAIMED], parts, complete=whole)


_CLAIM_ENDS: Final = (
    ("returned", tallies.Measure.CLAIM_RETURNED),
    ("lost", tallies.Measure.CLAIM_LOST),
    ("withdrawn", tallies.Measure.CLAIM_WITHDRAWN),
)


def _found_again(ask: _Ask) -> Reading:
    """LOS3: lost copies found again in the period, beside the copies lost in it."""
    counted, whole = _tallied(ask, tallies.Measure.FOUND, tallies.Measure.LOST)
    return Reading(counted[tallies.Measure.FOUND], (("lost", counted[tallies.Measure.LOST]),), complete=whole)


def _request_limit_hits(ask: _Ask) -> Reading:
    """REQ8: requests refused at a patron's limit of open requests, by door (`HoldSource`)."""
    return _by_detail(ask, tallies.Measure.REQUEST_LIMIT_HIT)


# ── Digital lending (design 4.10) ─────────────────────────────────────────────
#
# Counted at each event by `digital_loans` and `lcp_licences`, except what no
# event marks: a loan running out, a link closing unused and a file full on a
# day. Those are read from the loans kept, so they are partial where the
# period reaches past the retention window, as CIR1's live reading is.


def _file_loans(ask: _Ask) -> Reading:
    """DIG1: file loans started in the period, beside those ended early and those that ran out in it.

    **Not a funnel**: a loan started in one period may end in the next.
    """
    counted, whole = _tallied(ask, tallies.Measure.FILE_LENT, tallies.Measure.FILE_GIVEN_BACK)
    start, end = _between(ask)
    ran_out = sum(
        _file_loans_on(shelf, DigitalLoan.given_back_at.is_(None), _ended_within(start, min(end, ask.now)))
        for shelf in (_library(ask), _library_trash(ask))
    )
    parts = (("given_back", counted[tallies.Measure.FILE_GIVEN_BACK]), ("ran_out", ran_out))
    return Reading(counted[tallies.Measure.FILE_LENT], parts, complete=whole and _loans_kept(ask))


def _ended_within(start: datetime, end: datetime) -> ColumnElement[bool]:
    return and_(DigitalLoan.ends_at >= start, DigitalLoan.ends_at < end)


def _file_loans_on(shelf: Shelf, *clauses: ColumnElement[bool]) -> int:
    """The kept file loans of the copies on `shelf` meeting `clauses`."""
    count = shelf.select(func.count(DigitalLoan.id)).join(DigitalLoan, DigitalLoan.book_id == Book.id)
    return count.filter(*clauses).scalar() or 0


def _loans_kept(ask: _Ask) -> bool:
    """Whether every loan ended in the period is still kept: `circulation.prune` deletes file loans too."""
    kept_since = _kept_since(ask.db, ask.now)
    return kept_since is None or _between(ask)[0] >= kept_since


def _file_turnaways(ask: _Ask) -> Reading:
    """DIG2: borrows refused in the period because every place a file's licence grants was taken."""
    counted, whole = _tallied(ask, tallies.Measure.FILE_TURNAWAY)
    return Reading(counted[tallies.Measure.FILE_TURNAWAY], complete=whole)


def _file_saturation(ask: _Ask) -> Reading:
    """DIG3: files whose every place was taken at some moment on at least one day of the period.

    Beside it the files with a limit, the days each was full summed, and the
    days each was lendable summed, so a share reads `full_days / file_days`.
    **A file's limit is its rights basis now** (`digital_copies.concurrency`):
    no history of a licence's copies is kept. Days after today are not counted.
    """
    found = _saturation(ask)
    parts = (
        ("files", len(found.limits)),
        ("full_days", sum(found.full.values())),
        ("file_days", len(found.limits) * found.days),
    )
    return Reading(sum(1 for days in found.full.values() if days), parts, complete=_loans_kept(ask))


@dataclass(frozen=True)
class _Saturation:
    """DIG3 read once: each limited file's limit and days full, by its Book, and the days counted."""

    limits: dict[int, int]
    full: dict[int, int]
    days: int


def _saturation(ask: _Ask) -> _Saturation:
    limits = _file_limits(ask)
    days = _day_starts(ask)
    full = _full_days(ask, limits, days) if limits and len(days) > 1 else {}
    counted = {book_id: len(full.get(book_id, ())) for book_id in limits}
    return _Saturation(limits, counted, max(len(days) - 1, 0))


@dataclass(frozen=True)
class SaturatedFile:
    """One file on DIG3's table: its Book, title, the places it grants and the days every one was taken."""

    book_id: int
    title: str
    copies: int
    full_days: int


@dataclass(frozen=True)
class FileSaturation:
    """DIG3's table: the files with a limit, the fullest first, and the days each was counted over.

    `total` counts every such file, past the rows listed.
    """

    days: int
    total: int
    files: tuple[SaturatedFile, ...]
    complete: bool


def file_saturation(db: Session, chosen: Period, now: datetime, *, admin: bool) -> FileSaturation:
    """DIG3 per title (design 4.10): at most `ITEMS_MAX` files the reader may count, the most days full first.

    A file's share is `full_days / days`. **A member reads the whole months
    inside the period alone** (`_per_copy_months`): one file's days full on a
    chosen day say whether somebody borrowed it then, as a copy's loans do.
    The limit is the file's rights basis now, as the tile's is.
    """
    ask = _per_copy_months(_Ask(db, chosen, now, admin))
    if ask is None:
        return FileSaturation(0, 0, (), complete=False)
    found = _saturation(ask)
    top = sorted(found.limits, key=lambda book_id: (-found.full[book_id], book_id))[:ITEMS_MAX]
    titles = _titles(ask, top)
    files = tuple(
        SaturatedFile(book_id, titles.get(book_id, ""), found.limits[book_id], found.full[book_id])
        for book_id in top
    )
    return FileSaturation(found.days, len(found.limits), files, _loans_kept(ask) and ask.span == chosen)


def _file_limits(ask: _Ask) -> dict[int, int]:
    """Each file on the library's shelves that lends a limited number at once, by its Book, with its limit."""
    copies = _library(ask).select(DigitalCopy).join(DigitalCopy, DigitalCopy.book_id == Book.id).all()
    limits = {copy.book_id: digital_copies.concurrency(copy) for copy in copies}
    return {book_id: limit for book_id, limit in limits.items() if limit}


def _day_starts(ask: _Ask) -> list[datetime]:
    """The first instant of each day of the period up to today, and the instant after the last, naive UTC.

    One zone read for every day, rather than `_instant`'s one per day.
    """
    last = min(ask.span.end, today(ask.db, ask.now) + timedelta(days=1))
    zone = fees.zone(ask.db) or UTC
    count = max((last - ask.span.start).days, 0)
    days = [ask.span.start + timedelta(days=offset) for offset in range(count + 1)]
    return [datetime.combine(day, time(), tzinfo=zone).astimezone(UTC).replace(tzinfo=None) for day in days]


def _full_days(ask: _Ask, limits: Mapping[int, int], days: list[datetime]) -> dict[int, set[int]]:
    """For each file, the indexes of the days in `days` on which its loans reached its limit."""
    spans: dict[int, list[tuple[datetime, datetime]]] = {book_id: [] for book_id in limits}
    for ids in batched(limits, _IDS_PER_STATEMENT, strict=False):
        rows = (
            _library(ask)
            .select(DigitalLoan.book_id, DigitalLoan.started_at)
            .add_columns(DigitalLoan.ends_at, DigitalLoan.given_back_at)
            .join(DigitalLoan, DigitalLoan.book_id == Book.id)
            .filter(DigitalLoan.book_id.in_(ids), DigitalLoan.started_at < days[-1])
            .filter(DigitalLoan.ends_at > days[0])
            .filter(or_(DigitalLoan.given_back_at.is_(None), DigitalLoan.given_back_at > days[0]))
            .all()
        )
        for book_id, started, ends, given_back in rows:
            spans[book_id].append((started, ends if given_back is None else min(ends, given_back)))
    full = {book_id: _at_the_limit(spans[book_id], limit) for book_id, limit in limits.items()}
    return {book_id: _days_touched(stretches, days) for book_id, stretches in full.items()}


def _at_the_limit(spans: list[tuple[datetime, datetime]], limit: int) -> list[tuple[datetime, datetime]]:
    """The stretches of time during which at least `limit` of `spans` were open at once.

    **An end sorts before a start at the same instant**: a loan given back as
    the next begins leaves a place free, and is not a moment at the limit.
    """
    edges = sorted([(begun, 1) for begun, _ in spans] + [(ended, -1) for _, ended in spans])
    stretches: list[tuple[datetime, datetime]] = []
    held, since = 0, None
    for instant, step in edges:
        held += step
        if held >= limit and since is None:
            since = instant
        elif held < limit and since is not None:
            if instant > since:
                stretches.append((since, instant))
            since = None
    return stretches


def _days_touched(stretches: list[tuple[datetime, datetime]], days: list[datetime]) -> set[int]:
    """The indexes of the days in `days` that each stretch overlaps."""
    touched: set[int] = set()
    for begun, ended in stretches:
        first = max(bisect_right(days, begun) - 1, 0)
        last = min(bisect_left(days, ended), len(days) - 1)
        touched.update(range(first, last))
    return touched


def _file_delivery(ask: _Ask) -> Reading:
    """DIG4: downloads of lent files in the period, beside the loans started and the links that closed unused.

    A link is unused where nothing was downloaded through it and no LCP
    licence was taken in its place; it closes `LINK_LIFETIME` after the
    borrow, at the loan's end, or when the loan is given back.
    """
    counted, whole = _tallied(ask, tallies.Measure.FILE_DOWNLOAD, tallies.Measure.FILE_LENT)
    parts = (("loans", counted[tallies.Measure.FILE_LENT]), ("unused", _links_unused(ask)))
    return Reading(counted[tallies.Measure.FILE_DOWNLOAD], parts, complete=whole and _loans_kept(ask))


def _links_unused(ask: _Ask) -> int:
    start, end = _between(ask)
    closing_by = min(end, ask.now)
    unused = 0
    for shelf in (_library(ask), _library_trash(ask)):
        loans = (
            shelf.select(DigitalLoan)
            .join(DigitalLoan, DigitalLoan.book_id == Book.id)
            .filter(DigitalLoan.downloads == 0, DigitalLoan.lcp_licence_id.is_(None))
            .filter(DigitalLoan.started_at >= start - digital_loans.LINK_LIFETIME)
            .filter(DigitalLoan.started_at < end)
            .all()
        )
        unused += sum(1 for loan in loans if start <= _link_closed_at(loan) < closing_by)
    return unused


def _link_closed_at(loan: DigitalLoan) -> datetime:
    closes = digital_loans.link_ends_at(loan)
    return closes if loan.given_back_at is None else min(closes, loan.given_back_at)


def _file_loans_by_basis(ask: _Ask) -> Reading:
    """DIG5: file loans started in the period, by the rights basis each was lent on (`RightsBasis`)."""
    return _by_detail(ask, tallies.Measure.FILE_LENT)


def _reader_app_use(ask: _Ask) -> Reading:
    """DIG6: the feed documents reader apps fetched in the period, by document (`tallies.FeedDocument`).

    Reading in the browser is ticket 842's phase 5, not built, so it adds nothing yet.
    """
    return _by_detail(ask, tallies.Measure.FEED_REQUEST)


def _lcp_licences(ask: _Ask) -> Reading:
    """DIG7: LCP licences issued in the period, beside those closed in it, by the state each closed in."""
    issued, complete = _month_sums(ask, TallyMonth.measure, (tallies.Measure.LCP_ISSUED,))
    closed = _by_detail(ask, tallies.Measure.LCP_CLOSED)
    return Reading(sum(value or 0 for _, value in issued), closed.parts, complete=complete)


def _files_held(ask: _Ask) -> Reading:
    """DIG8: the library's lendable files held now, by the rights basis each is lent on (DBS 34)."""
    rows = (
        _stock(ask)
        .select(DigitalCopy.rights_basis, func.count(DigitalCopy.id))
        .join(DigitalCopy, DigitalCopy.book_id == Book.id)
        .filter(DigitalCopy.rights_basis.is_not(None))
        .group_by(DigitalCopy.rights_basis)
        .order_by(DigitalCopy.rights_basis)
        .all()
    )
    parts = tuple((str(basis), count or 0) for basis, count in rows)
    return Reading(sum(count for _, count in parts), parts)


# ── Queues now (design REQ7, USE9, ACQ8) ──────────────────────────────────────
#
# Counts per title, never per patron: a title's queue is an item figure, as
# a copy's loans are (owner, Q216: "loan counts per copy carry no patron and
# need no threshold"), and the book page already shows a member each queue
# whole. Only titles a hold can bind are listed: public copies off the
# restricted shelves (`lending.holdable_copies`), so a member reads them too.

#: Waiting holds per lendable copy at which a title is a buy signal (ACQ8):
#: Koha's default hold ratio.
BUY_RATIO: Final = 3

#: The most titles the queue table lists, the longest queues first.
QUEUES_MAX: Final = 100


@dataclass(frozen=True)
class Queues:
    """The queue table: titles somebody waits for now, the longest first, and how many there are."""

    total: int
    titles: tuple[lending.Queue, ...]


def queues(db: Session, now: datetime) -> Queues:
    """REQ7's table: at most `QUEUES_MAX` titles with waiting holds now, the longest queue first."""
    found = lending.queues(db, now)
    return Queues(len(found), tuple(found[:QUEUES_MAX]))


def buy_signal(queue: lending.Queue) -> bool:
    """Whether a title's waiting holds reach `BUY_RATIO` per copy that could fill them (ACQ8)."""
    return queue.waiting >= BUY_RATIO * queue.copies


def _hold_queues(ask: _Ask) -> Reading:
    """REQ7: holds waiting now, beside the titles they wait for and the longest queue."""
    found = _queues(ask)
    longest = found[0].waiting if found else 0
    return Reading(sum(queue.waiting for queue in found), (("titles", len(found)), ("longest", longest)))


def _demand_pressure(ask: _Ask) -> Reading:
    """USE9: holds waiting now per copy that could fill them, in hundredths, over the titles waited for."""
    found = _queues(ask)
    waiting = sum(queue.waiting for queue in found)
    copies = sum(queue.copies for queue in found)
    return Reading(_mean(waiting * 100, copies), (("waiting", waiting), ("copies", copies)))


def _buy_signals(ask: _Ask) -> Reading:
    """ACQ8: titles whose waiting holds reach `BUY_RATIO` per lendable copy, beside every title waited for."""
    found = _queues(ask)
    return Reading(sum(1 for queue in found if buy_signal(queue)), (("titles", len(found)),))


def _queues(ask: _Ask) -> list[lending.Queue]:
    """`lending.queues` at the ask's `now`, read once per request (`_Ask.queued`)."""
    if ask.now not in ask.queued:
        ask.queued[ask.now] = lending.queues(ask.db, ask.now)
    return ask.queued[ask.now]


def _backlog_steps() -> tuple[tuple[str, ColumnElement[bool]], ...]:
    """Each step of processing an owned copy may still lack, as a clause over the copy."""
    spine = getattr(Book, LABEL_PRINTED_AT[LabelKind.SPINE])
    return (
        ("unnumbered", Book.accession.is_(None) & Book.existing_number.is_(None)),
        ("unlabelled", spine.is_(None)),
        ("unclassified", ~Instance.classifications.any()),
        ("unshelved", func.coalesce(func.trim(Book.location), "") == ""),
    )


#: The formats that may be a file rather than an object on a shelf.
_FILE_FORMATS: Final = (BookFormat.EBOOK, BookFormat.AUDIOBOOK)


def _physical() -> ColumnElement[bool]:
    """Whether a copy is an object on a shelf, which is all processing is about.

    **Physical unless the data says file**: a copy holding a file in the
    lending store (`Book.digital_copy`) is a file whatever its format, and an
    ebook or an audiobook is a file unless its title cites a carrier heading
    (`HeadingKind.CARRIER`, the catalogue's CD or CD-ROM), which makes an
    audiobook on CD physical. Every other format, and none, is physical. Without
    it every ebook reads unlabelled and unshelved for ever.
    """
    on_a_carrier = Instance.classifications.any(Classification.kind == HeadingKind.CARRIER)
    some_object = or_(Book.format.is_(None), Book.format.not_in(_FILE_FORMATS), on_a_carrier)
    return and_(~Book.digital_copy.has(), some_object)


def _processing_backlog(ask: _Ask) -> Reading:
    """WRK6: physical owned copies still lacking a number, a spine label, a heading or a place.

    Physical stock alone (`_physical`): a file is never labelled or shelved.
    The total counts each copy once, however many steps it lacks; the parts
    count each step, so they may sum past it.
    """
    steps = _backlog_steps()
    columns = [func.sum(case((clause, 1), else_=0)) for _, clause in steps]
    any_step = func.sum(case((or_(*(clause for _, clause in steps)), 1), else_=0))
    row = _stock(ask).where(_physical()).select(any_step, *columns).one()
    total, *each = row
    return Reading(total or 0, tuple((key, count or 0) for (key, _), count in zip(steps, each, strict=True)))


# ── Catalogue quality (design 4.14) ───────────────────────────────────────────


def _blank(column: Any) -> ColumnElement[bool]:
    """Whether a text column holds nothing but blanks, or nothing."""
    return func.coalesce(func.trim(column), "") == ""


def _titles_where(clause: ColumnElement[bool]) -> ColumnElement[Any]:
    """The distinct titles among the shelf's copies for which `clause` holds."""
    return func.count(func.distinct(case((clause, Book.instance_id))))


def _copies_where(clause: ColumnElement[bool]) -> ColumnElement[Any]:
    """The shelf's copies for which `clause` holds."""
    return func.sum(case((clause, 1), else_=0))


def _counted(
    shelf: Shelf,
    steps: tuple[tuple[str, ColumnElement[bool]], ...],
    measure: Callable[[ColumnElement[bool]], ColumnElement[Any]],
) -> Reading:
    """One statement: `measure` over any step as the value, and over each step as a part.

    The value counts each row once however many steps it meets, so the parts
    may sum past it.
    """
    columns = [measure(clause) for _, clause in steps]
    total, *each = shelf.select(measure(or_(*(clause for _, clause in steps))), *columns).one()
    return Reading(total or 0, tuple((key, count or 0) for (key, _), count in zip(steps, each, strict=True)))


def _missing_field_steps() -> tuple[tuple[str, ColumnElement[bool]], ...]:
    """Each field a title's record may lack. A subject is a category or any heading."""
    return (
        ("isbn", _blank(Instance.isbn)),
        ("author", _blank(Instance.author)),
        ("year", Instance.year.is_(None)),
        ("language", _blank(Instance.language)),
        ("cover", _blank(Instance.cover_url)),
        ("subject", _blank(Instance.categories) & ~Instance.classifications.any()),
        ("description", _blank(Instance.description)),
    )


def _missing_fields(ask: _Ask) -> Reading:
    """CAT1: the titles held lacking any field, and the titles lacking each."""
    return _counted(_stock(ask), _missing_field_steps(), _titles_where)


#: Every origin that is not a catalogue, by the kind CAT2 sorts it under.
#: Every other origin is a catalogue's (`RecordOrigin`'s own rule), so a
#: registry refresh adding a catalogue needs no line here.
_ORIGIN_KINDS: Final[Mapping[RecordOrigin, str]] = MappingProxyType(
    {
        RecordOrigin.MANUAL: "hand",
        RecordOrigin.FILE: "hand",
        RecordOrigin.CSV_IMPORT: "import",
        RecordOrigin.MARC_IMPORT: "import",
        RecordOrigin.OPDS_IMPORT: "import",
        RecordOrigin.CALIBRE_IMPORT: "import",
        RecordOrigin.STORE_IMPORT: "import",
        RecordOrigin.OAI_HARVEST: "harvest",
        RecordOrigin.TYPED_CATALOGUE: "typed_catalogue",
        RecordOrigin.RECORD_SET: "import",
    }
)


def _origin_kind(origin: RecordOrigin | None) -> str:
    """CAT2's kind for an origin; a record that names none, or one nobody can name, is unknown."""
    if origin is None:
        return "unknown"
    return _ORIGIN_KINDS.get(origin, "catalogue")


def _record_origin(ask: _Ask) -> Reading:
    """CAT2: the titles held, by the kind of place their record came from."""
    rows = (
        _stock(ask)
        .select(Instance.record_origin, func.count(func.distinct(Book.instance_id)))
        .group_by(Instance.record_origin)
        .all()
    )
    kinds: Counter[str] = Counter()
    for origin, titles in rows:
        kinds[_origin_kind(origin)] += titles
    return Reading(sum(kinds.values()), tuple(sorted(kinds.items())))


def _edited_here(ask: _Ask) -> Reading:
    """CAT3: titles held whose record was changed here after it came in, beside every title held."""
    edited, titles = (
        _stock(ask)
        .select(
            _titles_where(Instance.record_modified_here.is_(True)),
            func.count(func.distinct(Book.instance_id)),
        )
        .one()
    )
    return Reading(edited or 0, (("titles", titles or 0),))


def _authority_work(ask: _Ask) -> Reading:
    """CAT4: harvested headings on the titles held that nobody has confirmed, and the titles they sit on;
    beside them, the authors of the titles held and those no authority identifier names.

    The authors stand beside the figure rather than inside it: a heading is not an author.
    """
    headings, titles = (
        _stock(ask)
        .select(
            func.count(func.distinct(PendingHeading.id)),
            func.count(func.distinct(PendingHeading.instance_id)),
        )
        .join(PendingHeading, PendingHeading.instance_id == Book.instance_id)
        .filter(PendingHeading.settled_at.is_(None))
        .one()
    )
    named, unnamed = authorship.unidentified(ask.db, _stock(ask))
    parts = (("titles", titles or 0), ("authors", named), ("unidentified_authors", unnamed))
    return Reading(headings or 0, parts)


def _duplicates(ask: _Ask) -> Reading:
    """CAT5: groups of titles held that look like one work under two records, and the titles in them.

    The Duplicates page's predicate (`identity.work_key`) over one row per
    title, so two copies of one title are never a pair. Counted in groups, as
    that page counts them, rather than in pairs: a group of three is one thing
    to merge. One statement, unbounded as that page's scan is.
    """
    rows = _stock(ask).select(Book.instance_id, Book.title, Book.author).distinct().all()
    groups = Counter(identity.work_key(title, author) for _instance, title, author in rows)
    sizes = [size for size in groups.values() if size > 1]
    return Reading(len(sizes), (("titles", sum(sizes)),))


def _catalogue_records(ask: _Ask) -> Reading:
    """CAT9, the part readable now: titles whose first copy was added in the
    period, by the catalogue their record came from. Kept records, not lookups.

    Each is a lookup that found a record and was kept; a lookup that found
    nothing, or whose answer was not taken, is recorded nowhere until A11's
    tallies. A record replaced since from another catalogue counts under
    that one.

    **The first copy, not any copy**: `Instance` stores no time of its own, so
    the earliest copy is the nearest stored time a record came in. Any copy
    would count a title catalogued years ago again for each copy added since.
    """
    start, end = _between(ask)
    first = func.min(Book.added_at)
    rows = (
        _library(ask)
        .select(Instance.record_origin)
        .group_by(Book.instance_id, Instance.record_origin)
        .having(and_(first >= start, first < end))
        .all()
    )
    found = Counter(origin.value for (origin,) in rows if _from_a_catalogue(origin))
    return Reading(sum(found.values()), tuple(sorted(found.items())))


def _from_a_catalogue(origin: RecordOrigin | None) -> bool:
    return origin is not None and _origin_kind(origin) in {"catalogue", "typed_catalogue"}


def _copy_identity(ask: _Ask) -> Reading:
    """CAT6: physical copies held without an accession: with no number at all, or an existing one only."""
    steps = (
        ("unnumbered", Book.accession.is_(None) & Book.existing_number.is_(None)),
        ("existing_only", Book.accession.is_(None) & Book.existing_number.is_not(None)),
    )
    return _counted(_stock(ask).where(_physical()), steps, _copies_where)


def _classifying() -> ColumnElement[bool]:
    """A heading that classifies the work, which a carrier heading (a CD, a CD-ROM) does not."""
    return or_(Classification.kind.is_(None), Classification.kind != HeadingKind.CARRIER)


def _classification_coverage(ask: _Ask) -> Reading:
    """CAT7: titles held classified under any scheme, and under each.

    Two statements, each started at `_stock`: a query reshaped after it left
    the Shelf is one the Shelf guard cannot tell from a query over every Book.
    """
    schemes = (
        _stock(ask)
        .select(Classification.scheme, func.count(func.distinct(Book.instance_id)))
        .join(Classification, Classification.instance_id == Book.instance_id)
        .filter(_classifying())
        .group_by(Classification.scheme)
        .order_by(Classification.scheme)
        .all()
    )
    anywhere = (
        _stock(ask)
        .select(func.count(func.distinct(Book.instance_id)))
        .filter(Instance.classifications.any(_classifying()))
        .scalar()
    )
    return Reading(anywhere or 0, tuple((scheme, titles) for scheme, titles in schemes))


def _folded(location: str) -> str:
    """A location as a person reads it: case and runs of blanks ignored."""
    return " ".join(location.casefold().split())


def _locations(ask: _Ask) -> list[str]:
    """Every shelf location a physical copy held stands at, as typed."""
    rows = _stock(ask).where(_physical(), ~_blank(Book.location)).select(Book.location).distinct().all()
    return [location for (location,) in rows]


def _location_hygiene(ask: _Ask) -> Reading:
    """CAT8: distinct locations; those another one differs from in case or blanks alone; copies with none.

    `Book.location` is free text, so "Shelf A" and "shelf  a" are two places
    to a stocktake, which compares by equality, and one to the person who typed
    them.
    """
    locations = _locations(ask)
    folds = Counter(_folded(location) for location in locations)
    near = sum(1 for location in locations if folds[_folded(location)] > 1)
    unshelved = _stock(ask).where(_physical(), _blank(Book.location)).count()
    return Reading(len(locations), (("near_duplicates", near), ("unshelved", unshelved)))


# ── Stocktake (design 4.9, STK1 to STK6) ──────────────────────────────────────


@dataclass(frozen=True)
class Walk:
    """One stocktake closed in the period, as its frozen report counts it for this reader.

    **Counted over the copies the reader may count now**: a report lists
    copies by id, and one since made private, or on a restricted shelf a
    member reads, leaves every count, as it leaves the starter's own report.
    `sightings` is the copies seen, each once, and `by_search` those a search
    tick accounted for. `expected`, `seen` and `by_search` are None on a report
    frozen before they were stored (`schemas.stocktake.FROZEN_VERSION`), whose
    `sightings` then counts only the copies seen out of place.

    A walk of a collection has no `location` (ticket 824 phase 4). Its
    `collection` is the name, set by `walks` only where its reader may be told
    of it (`shelving.Shelving`), and None otherwise and on a deleted one.
    """

    location: str | None
    started_at: datetime
    closed_at: datetime
    expected: int | None
    seen: int | None
    missing: int
    misplaced: int
    unknown: int
    sightings: int
    by_search: int | None
    #: The collection walked, by id, never served: `collection` is.
    collection_id: int | None = None
    collection: str | None = None


@dataclass(frozen=True)
class Unchecked:
    """A shelf location with no stocktake closed lately, and when one last closed there, if ever."""

    location: str
    last_closed: datetime | None


#: STK6's "lately": a location no stocktake closed at within this long is listed.
CHECKED_LATELY: Final = timedelta(days=365)


def _listed(frozen: StocktakeFrozen) -> list[StocktakeFrozenCopy]:
    return [*frozen.missing, *frozen.on_loan, *frozen.unexpected, *frozen.seen_while_out]


def _named(frozen: StocktakeFrozen) -> set[int]:
    """Every copy a report names, by id."""
    return {copy.book_id for copy in _listed(frozen)} | set(frozen.seen)


#: Ids bound per statement. Every report closed in a custom period of up to
#: ten years is read at once, and SQLite refuses a statement binding more than
#: 32,766 values with "too many SQL variables" (psycopg past 65,535): one IN
#: list over a library that walks forty thousand copies is a 500 on the tab.
_IDS_PER_STATEMENT: Final = 1000


def _of(shelf: Shelf, ids: set[int]) -> set[int]:
    """Which of `ids` are on `shelf`, `_IDS_PER_STATEMENT` at a time."""
    ordered = sorted(ids)
    found: set[int] = set()
    for at in range(0, len(ordered), _IDS_PER_STATEMENT):
        chunk = ordered[at : at + _IDS_PER_STATEMENT]
        found.update(book_id for (book_id,) in shelf.where(Book.id.in_(chunk)).select(Book.id).all())
    return found


def _countable(ask: _Ask, reports: list[tuple[Stocktake, StocktakeFrozen]]) -> set[int]:
    """The ids the reports name that this reader may count: held or trashed, never private."""
    ids = set().union(*(_named(frozen) for _, frozen in reports))
    return _of(_library(ask), ids) | _of(_library_trash(ask), ids)


def _kept(ids: list[int], countable: set[int]) -> int:
    return sum(1 for book_id in ids if book_id in countable)


def _walk(row: Stocktake, frozen: StocktakeFrozen, countable: set[int]) -> Walk:
    def kept(copies: list[StocktakeFrozenCopy]) -> int:
        return _kept([copy.book_id for copy in copies], countable)

    missing, misplaced = kept(frozen.missing), kept(frozen.unexpected) + kept(frozen.seen_while_out)
    # Recounted rather than read: the stored `sightings` and the ticks count
    # the starter's private copies too, which nobody else's figure may.
    searched = None if frozen.searched is None else _kept(frozen.searched, countable)
    seen = None if searched is None else _kept(frozen.seen, countable)
    return Walk(
        location=row.location,
        started_at=row.started_at,
        # The query asked for closed rows alone.
        closed_at=cast(datetime, row.closed_at),
        expected=None if seen is None else missing + kept(frozen.on_loan) + seen,
        seen=seen,
        missing=missing,
        misplaced=misplaced,
        unknown=len(frozen.unknown),
        sightings=(seen or 0) + misplaced,
        by_search=searched,
        collection_id=row.collection_id,
    )


def _walks(ask: _Ask) -> tuple[Walk, ...]:
    """Every stocktake closed in the period that this reader may know of, oldest first, whoever started it.

    Read once per period per request (`_Ask.walked`).
    """
    if ask.span not in ask.walked:
        ask.walked[ask.span] = _walks_read(ask)
    return ask.walked[ask.span]


def _walks_read(ask: _Ask) -> tuple[Walk, ...]:
    start, end = _between(ask)
    rows = ask.db.scalars(
        select(Stocktake)
        .where(Stocktake.closed_at >= start, Stocktake.closed_at < end)
        .order_by(Stocktake.closed_at, Stocktake.id)
    ).all()
    reports = [(row, StocktakeFrozen.model_validate_json(row.frozen_result or "{}")) for row in rows]
    countable = _countable(ask, reports)
    here = set(_locations(ask)) if reports else set()
    withheld = _restricted_unless_admin(ask) if reports else frozenset()
    return tuple(
        _walk(row, frozen, countable)
        for row, frozen in reports
        if _known_to_the_reader(row, frozen, countable, here, withheld)
    )


def _restricted_unless_admin(ask: _Ask) -> frozenset[int]:
    """The ids of the restricted collections, or none when an admin reads."""
    if ask.admin:
        return frozenset()
    query = select(Collection.id).where(Collection.access == CollectionAccess.RESTRICTED.value)
    return frozenset(ask.db.scalars(query))


def _known_to_the_reader(
    row: Stocktake, frozen: StocktakeFrozen, countable: set[int], here: set[str], withheld: frozenset[int]
) -> bool:
    """Whether a walk names a copy this reader may count, or stood where one stands now.

    **A row carries its location and its dates**, so a member's walk of a
    shelf holding only their private copies, or a restricted shelf a member
    reads, would otherwise name that location to everyone, counts zero. STK1
    and its `locations` part follow this, as STK6 follows `_locations`.

    **A walk of a collection** names a copy the reader may count, on a
    collection that is not restricted to them: an admin's walk of a restricted
    shelf that saw one misfiled public copy is not a member's to know of.
    """
    names = not _named(frozen).isdisjoint(countable)
    if row.location is None:
        return names and row.collection_id not in withheld
    return row.location in here or names


def _stocktakes(ask: _Ask) -> Reading:
    """STK1: stocktakes closed in the period, and the locations they walked.

    A walk of a collection walked none.
    """
    walks = _walks(ask)
    locations = {walk.location for walk in walks if walk.location is not None}
    return Reading(len(walks), (("locations", len(locations)),))


def _missing_at_stocktake(ask: _Ask) -> Reading:
    """STK2: copies missing at the stocktakes closed in the period, beside the copies expected.

    Partial when a report predates the stored count of copies seen, whose
    expected copies are then unknown.
    """
    walks = _walks(ask)
    expected = sum(walk.expected or 0 for walk in walks)
    whole = all(walk.expected is not None for walk in walks)
    return Reading(sum(walk.missing for walk in walks), (("expected", expected),), complete=whole)


def _misplaced(ask: _Ask) -> Reading:
    """STK3: copies seen where they were not expected, or while recorded as out on loan."""
    return Reading(sum(walk.misplaced for walk in _walks(ask)))


def _found_by_search(ask: _Ask) -> Reading:
    """STK4: sightings ticked by search, the copies carrying no code to scan, beside every sighting."""
    walks = _walks(ask)
    whole = all(walk.by_search is not None for walk in walks)
    sightings = sum(walk.sightings for walk in walks)
    return Reading(sum(walk.by_search or 0 for walk in walks), (("sightings", sightings),), complete=whole)


def _unknown_codes(ask: _Ask) -> Reading:
    """STK5: codes read that named no copy."""
    return Reading(sum(walk.unknown for walk in _walks(ask)))


def _unchecked(ask: _Ask) -> tuple[Unchecked, ...]:
    """Every location of a physical copy held with no stocktake closed there within `CHECKED_LATELY`."""
    last = dict(
        ask.db.query(Stocktake.location, func.max(Stocktake.closed_at))
        .filter(Stocktake.closed_at.is_not(None))
        .group_by(Stocktake.location)
        .all()
    )
    since = ask.now - CHECKED_LATELY
    stale = (location for location in _locations(ask) if not _closed_since(last.get(location), since))
    return tuple(Unchecked(location, last.get(location)) for location in sorted(stale, key=str.casefold))


def _closed_since(closed: datetime | None, since: datetime) -> bool:
    """Whether a location last walked at `closed`, or never, was walked at or after `since`."""
    return closed is not None and closed >= since


def _not_checked_lately(ask: _Ask) -> Reading:
    """STK6: the locations no stocktake closed at within `CHECKED_LATELY`."""
    return Reading(len(_unchecked(ask)))


# ── Devices (design 4.11, DEV1 and DEV8) ──────────────────────────────────────


#: DEV1 lists a live pass ending within this long as expiring.
EXPIRING_WITHIN: Final = timedelta(days=14)


def _device_steps(now: datetime) -> tuple[ColumnElement[bool], tuple[tuple[str, ColumnElement[bool]], ...]]:
    """Whether a joined device's pass is live now, and DEV1's parts: each kind live, then the rest."""
    # An enrolled device always has a pass that ends (`ck_stations_pass`).
    live = and_(Station.enrolled_at.is_not(None), Station.revoked_at.is_(None), Station.expires_at > now)
    pending = and_(
        Station.enrolled_at.is_(None), Station.revoked_at.is_(None), Station.secret_expires_at > now
    )
    kinds = tuple((kind.value, live & (Station.kind == kind.value)) for kind in StationKind)
    return live, (
        *kinds,
        ("expiring", live & (Station.expires_at <= now + EXPIRING_WITHIN)),
        ("pending", pending),
        ("revoked", Station.revoked_at.is_not(None)),
    )


def _devices(ask: _Ask) -> Reading:
    """DEV1: joined devices whose pass is live; each kind, those expiring soon, codes showing, revoked."""
    live, steps = _device_steps(ask.now)
    total, *each = ask.db.query(_copies_where(live), *(_copies_where(clause) for _, clause in steps)).one()
    return Reading(total or 0, tuple((key, count or 0) for (key, _), count in zip(steps, each, strict=True)))


def _labels(ask: _Ask) -> Reading:
    """DEV8: labels printed in the period, of each kind, and physical copies held still without one.

    **A reprint replaces the stamp**, so a label printed twice counts once, in
    the period of its last printing. The "without" parts are the state now,
    the same on both sides of a comparison.
    """
    start, end = _between(ask)
    stamps = {kind: getattr(Book, column) for kind, column in LABEL_PRINTED_AT.items()}
    printed = tuple((f"printed_{kind}", (stamp >= start) & (stamp < end)) for kind, stamp in stamps.items())
    without = tuple((f"without_{kind}", stamp.is_(None)) for kind, stamp in stamps.items())
    labelled = _counted(_library(ask), printed, _copies_where)
    unlabelled = _counted(_stock(ask).where(_physical()), without, _copies_where)
    value = sum(count for _, count in labelled.parts)
    return Reading(value, labelled.parts + unlabelled.parts)


# ── System (design 4.17, SYS1 and SYS4) ───────────────────────────────────────


#: The database's own size, by engine.
_DATABASE_BYTES: Final = {
    "sqlite": "SELECT page_count * page_size FROM pragma_page_count(), pragma_page_size()",
    "postgresql": "SELECT pg_database_size(current_database())",
}


def _database_bytes(db: Session) -> int:
    # The dialect comes from the bind, not `db.connection()`: a Connection taken
    # here would pass neither harvest door (test_harvest names every taker).
    return int(db.execute(text(dialect.for_bind(db.get_bind().dialect, **_DATABASE_BYTES))).scalar() or 0)


def _storage(ask: _Ask) -> Reading:
    """SYS1: bytes the database takes now, and the covers as last measured (`cover_store.bytes_used`)."""
    database, covers = _database_bytes(ask.db), cover_store.bytes_used(ask.now)
    return Reading(database + covers, (("database", database), ("covers", covers)))


def _retention(ask: _Ask) -> Reading:
    """SYS4: returned loans the retention in force would delete now, and the oldest one kept, in days."""
    due = circulation.removable(ask.db, circulation.retention(ask.db).days, ask.now)
    oldest = lending.oldest_back(ask.db)
    days = 0 if oldest is None else (ask.now - oldest).days
    return Reading(due, (("oldest_returned_days", days),))


@dataclass(frozen=True)
class System:
    """SYS2 and SYS7: the last archive and restore, and the schema head. An admin's alone.

    No release: the backend knows none, and the page writes the one it was
    built with, which ships in the same image. Nothing here names a path or a
    host, so the page may show all of it.
    """

    schema_head: str | None
    backups: settings_store.Backups


def system(db: Session) -> System:
    """The system tab's facts that are no count (SYS2, SYS7)."""
    return System(schema_head=schema.revision(db), backups=settings_store.backups(db))


# ── Collection and stock (design 4.1) ─────────────────────────────────────────


def _band(value: int, bands: tuple[tuple[str, int], ...]) -> str:
    """The key of the last band whose floor `value` reaches; `bands` rise from their first floor."""
    return next(key for key, floor in reversed(bands) if value >= floor)


#: COL3's bands: a title held in at least this many copies, and fewer than the next band's.
COPIES_PER_TITLE: Final = (("copies_1", 1), ("copies_2", 2), ("copies_3_4", 3), ("copies_5_plus", 5))


def _copies_per_title(ask: _Ask) -> Reading:
    """COL3: titles held, by how many copies of each the library holds."""
    rows = _stock(ask).select(func.count(Book.id)).group_by(Book.instance_id).all()
    banded = Counter(_band(copies, COPIES_PER_TITLE) for (copies,) in rows)
    return Reading(len(rows), tuple((key, banded[key]) for key, _ in COPIES_PER_TITLE))


def _code_of(member: StrEnum | None) -> str:
    """A part's key for an enum column: its value, or `unknown` where the copy names none."""
    return "unknown" if member is None else member.value


def _stock_by_format(ask: _Ask) -> Reading:
    """COL4: copies held, by format."""
    rows = _stock(ask).select(Book.format, func.count(Book.id)).group_by(Book.format).all()
    parts = sorted((_code_of(kind), copies) for kind, copies in rows)
    return Reading(sum(copies for _, copies in parts), tuple(parts))


def _age_steps(on: date, now: datetime) -> tuple[tuple[str, ColumnElement[bool]], ...]:
    """COL6's bands: years since publication, then years since the copy came. Each set covers every copy."""
    year = on.year
    added = [now - timedelta(days=365 * years) for years in (1, 5, 10)]
    return (
        ("published_0_4", Instance.year >= year - 4),
        ("published_5_9", Instance.year.between(year - 9, year - 5)),
        ("published_10_19", Instance.year.between(year - 19, year - 10)),
        ("published_20_plus", Instance.year <= year - 20),
        ("published_unknown", Instance.year.is_(None)),
        ("added_under_1", Book.added_at >= added[0]),
        ("added_1_4", (Book.added_at < added[0]) & (Book.added_at >= added[1])),
        ("added_5_9", (Book.added_at < added[1]) & (Book.added_at >= added[2])),
        ("added_10_plus", Book.added_at < added[2]),
    )


def _stock_age(ask: _Ask) -> Reading:
    """COL6: copies held, by years since their title was published and since they came."""
    return _counted(_stock(ask), _age_steps(today(ask.db, ask.now), ask.now), _copies_where)


def _condition(ask: _Ask) -> Reading:
    """COL7: copies held, by condition; `unknown` where none was recorded."""
    steps = (
        *((member.value, Book.condition == member) for member in BookCondition),
        ("unknown", Book.condition.is_(None)),
    )
    return _counted(_stock(ask), steps, _copies_where)


def _filed_under(access: CollectionAccess) -> ColumnElement[bool]:
    """Whether a copy is filed in a collection carrying this mark."""
    return Book.collection_id.in_(select(Collection.id).where(Collection.access == access.value))


def _not_for_loan(ask: _Ask) -> Reading:
    """COL8: copies held that are not freely lent, by why: never lent, in use, or the shelf's mark.

    A restricted shelf counts for an admin alone (`_for_the_reader`), so a
    member's `restricted` part is always zero.
    """
    steps = (
        ("never", Book.lending == LendingWillingness.NEVER),
        ("in_use", Book.lending == LendingWillingness.IN_USE),
        *(
            (access.value, _filed_under(access))
            for access in (CollectionAccess.RESERVED, CollectionAccess.RESTRICTED, CollectionAccess.APPROVAL)
        ),
    )
    return _counted(_stock(ask), steps, _copies_where)


def _ownership_states(ask: _Ask) -> Reading:
    """COL10: the library's copies of every ownership, by state, trash excluded."""
    steps = tuple((member.value, Book.ownership == member) for member in OwnershipStatus)
    return _counted(_library(ask), steps, _copies_where)


# ── Use of stock (design 4.3) ─────────────────────────────────────────────────


def _month_index(year: int, month: int) -> int:
    """A month as one integer, so months compare and step by arithmetic."""
    return year * 12 + month - 1


def _whole_months(span: Period) -> tuple[int, int] | None:
    """The first and last month index lying wholly inside `span`, or None where none does."""
    first = _month_index(span.start.year, span.start.month) + (span.start.day != 1)
    last = _month_index(span.end.year, span.end.month) - 1
    return None if first > last else (first, last)


def _month_aligned(span: Period) -> bool:
    return span.start.day == 1 and span.end.day == 1


def _loans_per_copy(ask: _Ask, shelf: Shelf) -> Counter[int]:
    """Loans issued in the period per copy on `shelf`: kept loans, and the months deleted ones left.

    **Exact for whole months**: a deleted loan is counted into
    `circulation_months` by its month of issue, so live loans and those rows
    never count one loan twice. A period cutting a month reads only the kept
    loans of that month, which is partial past the retention window.
    """
    start, end = _between(ask)
    lent: Counter[int] = Counter(
        dict(
            shelf.select(Book.id, func.count(Loan.id))
            .join(Loan, Loan.book_id == Book.id)
            .filter(Loan.loaned_at >= start, Loan.loaned_at < end)
            .group_by(Book.id)
            .all()
        )
    )
    months = _whole_months(ask.span)
    if months is not None:
        index = CirculationMonth.year * 12 + CirculationMonth.month - 1
        lent.update(
            dict(
                shelf.select(Book.id, func.sum(CirculationMonth.issued))
                .join(CirculationMonth, CirculationMonth.book_id == Book.id)
                .filter(index.between(*months))
                .group_by(Book.id)
                .all()
            )
        )
    return lent


#: How many copy ids one `IN` list carries: well under SQLite's bound on bound parameters.
_IDS_PER_QUERY: Final = 500


def most_lent_titles(db: Session, span: Period, now: datetime, limit: int) -> tuple[tuple[str, int], ...]:
    """The `limit` titles the public catalogue shows lent most in `span`, with their loans.

    The monthly report's list (`reports`).

    **Through `Shelf.seen_by_the_public`**, so a private copy, a restricted
    shelf's and a trashed one count nowhere here: the mail would otherwise
    name a title the catalogue hides. **Counted by `_loans_per_copy`**, so a
    loan retention deleted still counts by its month: a library keeping loans
    a day would otherwise get an empty list. By edition, every copy together.
    """
    shelf = Shelf.seen_by_the_public(db)
    lent = _loans_per_copy(_Ask(db, span, now, admin=True), shelf)
    editions: Counter[tuple[int, str]] = Counter()
    for ids in batched(sorted(copy for copy, loans in lent.items() if loans), _IDS_PER_QUERY, strict=False):
        rows = shelf.select(Book.id, Book.instance_id, Book.title).filter(Book.id.in_(ids)).all()
        for copy, instance, title in rows:
            editions[(instance, title or "")] += lent[copy]
    ranked = sorted(editions.items(), key=lambda item: (-item[1], item[0][1], item[0][0]))
    return tuple((title, loans) for (_, title), loans in ranked[:limit])


def _per_copy_complete(ask: _Ask) -> bool:
    """Whether per copy loan counts over the period are whole: kept loans reach it, or it is whole months."""
    kept_since = _kept_since(ask.db, ask.now)
    inside = kept_since is None or _instant(ask.db, ask.span.start) >= kept_since
    return inside or _month_aligned(ask.span)


def _turnover(ask: _Ask) -> Reading:
    """USE1: issues in the period over copies held, in hundredths (ISO 11620 A.2.1.1).

    Copies held is the mean of the month ends inside the period that were
    snapshotted (`stock_months`), else the stock now, so a year's turnover is
    not inflated by copies bought in December.
    """
    issues = _issues(ask)
    copies = _mean_stock(ask)
    value = 0 if copies == 0 else round(issues.value * 100 / copies)
    return Reading(value, (("issues", issues.value), ("copies", copies)), complete=issues.complete)


def _mean_stock(ask: _Ask) -> int:
    """The mean owned stock over the month ends snapshotted inside the period, else the stock now."""
    months = _whole_months(ask.span)
    cut = snapshots.Cut.HELD if ask.admin else snapshots.Cut.OPEN
    if months is not None:
        index = StockMonth.year * 12 + StockMonth.month - 1
        held = (
            ask.db.query(func.avg(StockMonth.copies))
            .filter(StockMonth.cut == cut.value, index.between(*months))
            .scalar()
        )
        if held is not None:
            return round(float(held))
    return _stock(ask).count()


#: USE2's bands of loans per copy in the period.
LOANS_PER_COPY: Final = (
    ("loans_0", 0),
    ("loans_1", 1),
    ("loans_2_4", 2),
    ("loans_5_9", 5),
    ("loans_10_plus", 10),
)


def _loans_per_copy_bands(ask: _Ask) -> Reading:
    """USE2: copies held, by how often each was lent in the period."""
    stock = _stock(ask)
    lent = _loans_per_copy(ask, stock)
    banded = Counter(_band(loans, LOANS_PER_COPY) for loans in lent.values() if loans)
    copies = stock.count()
    banded["loans_0"] = copies - sum(banded.values())
    return Reading(
        copies, tuple((key, banded[key]) for key, _ in LOANS_PER_COPY), complete=_per_copy_complete(ask)
    )


#: A copy is not lent "since" a month when it came before it and was not lent
#: in it or after: USE3 to USE5's horizon, by default, and the weeding list's.
IDLE_MONTHS: Final = (12, 24, 36)
#: The horizon USE5's figure and the per collection table read.
IDLE_DEFAULT: Final = 24
#: The longest horizon the weeding list takes: twenty years.
IDLE_MONTHS_MAX: Final = 240


@dataclass(frozen=True)
class Lending:
    """One copy's loans ever, kept and deleted: the month index of the newest, and how many."""

    last: int | None
    loans: int


def _lending(ask: _Ask) -> dict[int, Lending]:
    """Every copy held that was ever lent, by id, with its newest loan's month and its loans in all.

    **Month precision**: a deleted loan keeps only its month
    (`circulation_months`, design principle 4), so a kept one is read to its
    month too and the two compare.
    """
    live = (
        _stock(ask)
        .select(Book.id, func.max(Loan.loaned_at), func.count(Loan.id))
        .join(Loan, Loan.book_id == Book.id)
        .group_by(Book.id)
        .all()
    )
    gone = (
        _stock(ask)
        .select(
            Book.id,
            func.max(CirculationMonth.year * 12 + CirculationMonth.month - 1),
            func.sum(CirculationMonth.issued),
        )
        .join(CirculationMonth, CirculationMonth.book_id == Book.id)
        .group_by(Book.id)
        .all()
    )
    found = {book_id: Lending(_month_index(at.year, at.month), loans) for book_id, at, loans in live}
    for book_id, last, loans in gone:
        found[book_id] = _joined(found.get(book_id), Lending(last, loans or 0))
    return found


def _joined(kept: Lending | None, deleted: Lending) -> Lending:
    if kept is None:
        return deleted
    lasts = [last for last in (kept.last, deleted.last) if last is not None]
    return Lending(max(lasts, default=None), kept.loans + deleted.loans)


def _idle_since(ask: _Ask, months: int) -> int:
    """The month index a copy idle for `months` whole months was last lent before."""
    on = today(ask.db, ask.now)
    return _month_index(on.year, on.month) - months


def _idle(added_at: datetime, lending: Lending | None, since: int) -> bool:
    """Whether a copy came before month `since` and was not lent in it or after."""
    came = _month_index(added_at.year, added_at.month)
    last = None if lending is None else lending.last
    return came < since and (last is None or last < since)


def _held_copies(ask: _Ask) -> list[tuple[int, datetime]]:
    return [(book_id, added_at) for book_id, added_at in _stock(ask).select(Book.id, Book.added_at).all()]


def _never_lent(ask: _Ask) -> Reading:
    """USE3: copies held for at least the shortest idle horizon that were never lent, kept or deleted."""
    lending, since = _lending(ask), _idle_since(ask, IDLE_MONTHS[0])
    held = _held_copies(ask)
    never = sum(1 for book_id, added_at in held if book_id not in lending and _idle(added_at, None, since))
    return Reading(never)


def _dead_stock(ask: _Ask) -> Reading:
    """USE5: copies held not lent in `IDLE_DEFAULT` months, and at each horizon, beside the stock."""
    lending, held = _lending(ask), _held_copies(ask)
    idle = {months: _idle_count(held, lending, _idle_since(ask, months)) for months in IDLE_MONTHS}
    parts = tuple((f"idle_{months}", idle[months]) for months in IDLE_MONTHS)
    return Reading(idle[IDLE_DEFAULT], (*parts, ("copies", len(held))))


def _idle_count(held: list[tuple[int, datetime]], lending: Mapping[int, Lending], since: int) -> int:
    return sum(1 for book_id, added_at in held if _idle(added_at, lending.get(book_id), since))


def _on_loan(ask: _Ask) -> Reading:
    """USE8: copies held out on loan now, beside the copies held that may be lent."""
    out = _stock(ask).where(lending.lent_now(Book)).count()
    lendable = (
        _stock(ask).where(or_(Book.lending.is_(None), Book.lending != LendingWillingness.NEVER)).count()
    )
    return Reading(out or 0, (("lendable", lendable),))


# ── Circulation from the tallies (design 4.4) ─────────────────────────────────


def _tallied(ask: _Ask, *measures: tallies.Measure) -> tuple[Counter[str], bool]:
    """Each measure's day rows summed over the period, and whether the tallies counted all of it.

    **Whole only from the counting epoch on** (`tallies.epoch`): a period
    starting before it reads what was counted since, and says it is partial.
    A member reads the rows of copies off the restricted shelves alone.
    """
    start, end = ask.span.start, ask.span.end
    rows = (
        ask.db.query(TallyDay.measure, func.sum(TallyDay.value))
        .filter(TallyDay.day >= start, TallyDay.day < end)
        .filter(TallyDay.measure.in_([measure.value for measure in measures]))
        .filter(_tally_reader(ask, TallyDay.restricted))
        .group_by(TallyDay.measure)
        .all()
    )
    return Counter({measure: value or 0 for measure, value in rows}), _tallied_whole(ask)


def _tallied_whole(ask: _Ask) -> bool:
    """Whether the tallies counted from the period's first instant on."""
    epoch = tallies.epoch(ask.db)
    return epoch is not None and _instant(ask.db, ask.span.start) >= epoch


def _tally_reader(ask: _Ask, restricted: Any) -> ColumnElement[bool]:
    """The tally rows this reader may sum: every row for an admin, the open shelves' for a member."""
    return true() if ask.admin else restricted.is_(False)


def _renewals(ask: _Ask) -> Reading:
    """CIR2: renewals granted in the period, counted apart from issues (ISO 2789, DBS)."""
    counted, whole = _tallied(ask, tallies.Measure.RENEWED)
    return Reading(counted[tallies.Measure.RENEWED], complete=whole)


def _loans_with_renewals(ask: _Ask) -> Reading:
    """CIR3: issues and renewals together, the DBS and PLS total; issues as CIR1 reads them."""
    issues = _issues(ask)
    renewals = _renewals(ask)
    return Reading(
        issues.value + renewals.value,
        (("issues", issues.value), ("renewals", renewals.value)),
        complete=issues.complete and renewals.complete,
    )


def _returns(ask: _Ask) -> Reading:
    """CIR4: loans returned in the period."""
    counted, whole = _tallied(ask, tallies.Measure.RETURNED)
    return Reading(counted[tallies.Measure.RETURNED], complete=whole)


def _late_returns(ask: _Ask) -> Reading:
    """CIR5: loans returned after their due date in the period, beside every return."""
    counted, whole = _tallied(ask, tallies.Measure.RETURNED_LATE, tallies.Measure.RETURNED)
    returned = counted[tallies.Measure.RETURNED]
    return Reading(counted[tallies.Measure.RETURNED_LATE], (("returned", returned),), complete=whole)


def _loan_time(ask: _Ask) -> Reading:
    """CIR7: the mean whole days a loan returned in the period was out, beside the returns it is over."""
    counted, whole = _tallied(ask, tallies.Measure.LOAN_DAYS, tallies.Measure.RETURNED)
    returned = counted[tallies.Measure.RETURNED]
    mean = 0 if returned == 0 else round(counted[tallies.Measure.LOAN_DAYS] / returned)
    return Reading(mean, (("returned", returned),), complete=whole)


def _reading_room_loans(ask: _Ask) -> Reading:
    """INH1: reading room loans issued in the period, from the tallies where they counted all of it.

    **Whole in the tallies only from the first day they counted one**, not
    from their epoch: the measure is younger than the epoch, so a month before
    its first day row reads 0 there however many were lent. Before that day it
    is read live, from the mark each loan carries (`Loan.in_building`), of
    copies kept or since trashed; that reading loses a purged copy's loans and
    judges a restricted copy by its shelf now, where the tallies judge it at
    the event. Past the retention window it reads the tallies and says it is
    partial, since a loan lent before the first counted day may be gone.
    """
    counted, whole = _tallied(ask, tallies.Measure.READING_ROOM_ISSUED)
    first = _first_counted(ask.db, tallies.Measure.READING_ROOM_ISSUED)
    if whole and first is not None and ask.span.start >= first:
        return Reading(counted[tallies.Measure.READING_ROOM_ISSUED])
    start, end = _between(ask)
    kept_since = _kept_since(ask.db, ask.now)
    if kept_since is None or start >= kept_since:
        issued = _issued_on(_library(ask), start, end, reading_room=True)
        return Reading(issued + _issued_on(_library_trash(ask), start, end, reading_room=True))
    return Reading(counted[tallies.Measure.READING_ROOM_ISSUED], complete=False)


def _first_counted(db: Session, measure: tallies.Measure) -> date | None:
    """The first day `measure` has a day row on any shelf, or None where it has none.

    Over every shelf whoever reads: it dates when counting began, not what this reader may sum.
    """
    first: date | None = db.query(func.min(TallyDay.day)).filter(TallyDay.measure == measure.value).scalar()
    return first


def _uses_here(ask: _Ask) -> Reading:
    """INH2: copies read in the building and recorded at the desk in the period, never lent."""
    counted, whole = _tallied(ask, tallies.Measure.USED_HERE)
    return Reading(counted[tallies.Measure.USED_HERE], complete=whole)


def _use_with_in_house(ask: _Ask) -> Reading:
    """INH3: every use of the stock in the period, the figure ISO 11620's cost per use divides by.

    CIR3's issues and renewals, and the uses recorded at the desk. **A reading
    room loan is not added again**: it is an issue, in CIR1 already, and INH1
    reads it apart. Adding INH1 here would count each one twice.
    """
    loans, uses = _loans_with_renewals(ask), _uses_here(ask)
    return Reading(
        loans.value + uses.value,
        (*loans.parts, ("used_here", uses.value)),
        complete=loans.complete and uses.complete,
    )


def _renewals_refused(ask: _Ask) -> Reading:
    """CIR12: renewals refused, by reason, over the whole months of the period."""
    return _by_detail(ask, tallies.Measure.RENEW_REFUSED)


def _by_detail(ask: _Ask, measure: tallies.Measure) -> Reading:
    """`measure` over the whole months of the period, its parts by the detail it was counted under."""
    return _by_code(ask, TallyMonth.detail, measure)


def _by_code(ask: _Ask, key: Any, *measures: tallies.Measure) -> Reading:
    """`measures` summed over the whole months of the period, its parts by a
    month row's code `key`. An event counted with no code, such as a return
    before doors were counted, is the part `unknown`."""
    rows, complete = _month_sums(ask, key, measures)
    parts = tuple((code or "unknown", value or 0) for code, value in rows)
    return Reading(sum(value for _, value in parts), parts, complete=complete)


def _month_sums(ask: _Ask, key: Any, measures: tuple[tallies.Measure, ...]) -> tuple[list[Any], bool]:
    """`measures` summed by `key` over the whole months of the period, and whether that is all of it.

    The key is a month row's alone (`tallies`, Q214 B), so a period cutting
    a month reads the months wholly inside it and says it is partial.
    """
    months = _whole_months(ask.span)
    rows: list[Any] = []
    if months is not None:
        index = TallyMonth.year * 12 + TallyMonth.month - 1
        rows = (
            ask.db.query(key, func.sum(TallyMonth.value))
            .filter(TallyMonth.measure.in_([measure.value for measure in measures]), index.between(*months))
            .filter(_tally_reader(ask, TallyMonth.restricted))
            .group_by(key)
            .order_by(key)
            .all()
        )
    return rows, _tallied_whole(ask) and _month_aligned(ask.span)


def _loans_by_door(ask: _Ask) -> Reading:
    """CIR8: loans issued in the period, by the door each was issued at (`enums.LoanDoor`)."""
    return _by_code(ask, TallyMonth.door, tallies.Measure.ISSUED)


def _load_by_door(ask: _Ask) -> Reading:
    """WRK2: the desk's loans, returns and renewals in the period, by door.

    **Never by member** (owner, Q217 A): a per person workload table is
    employee monitoring, and the door and the station answer the staffing
    question without naming anybody.
    """
    return _by_code(ask, TallyMonth.door, *BUSY)


#: DEV3's part for a station since deleted: no label an admin types is empty.
REMOVED_STATION: Final = ""


def _station_transactions(ask: _Ask) -> Reading:
    """DEV3: loans, returns and renewals in the period at each station, by its label now.

    The rows keep the station's id alone (`tallies.Dims.station_id`), so a
    renamed station reads under its new label, two stations sharing a label
    read as one, and a station deleted since reads as `REMOVED_STATION`.
    Events at no station are not a part.
    """
    rows, complete = _month_sums(ask, TallyMonth.station_id, BUSY)
    labels = dict(ask.db.query(Station.id, Station.label).all())
    counted: Counter[str] = Counter()
    for station_id, value in rows:
        if station_id != tallies.NONE_ID:
            counted[labels.get(station_id, REMOVED_STATION)] += value or 0
    parts = tuple(sorted(counted.items()))
    return Reading(sum(counted.values()), parts, complete=complete)


def _device_uptime(ask: _Ask) -> Reading:
    """DEV2: the percent of the whole months read each device was online, by its label; the value their mean.

    A device's share is of the time it was joined in those months up to now:
    from its joining to its revocation or the end of its pass. Every device
    joined then is a part, one never seen at 0. Two sharing a label read as
    one, their seconds online over their seconds joined, as DEV3 sums them;
    one deleted since is no part, its joining gone with it.
    """
    rows, complete = _month_sums(ask, TallyMonth.station_id, (tallies.Measure.DEVICE_ONLINE,))
    online = {station_id: value or 0 for station_id, value in rows}
    window = _months_read(ask)
    seconds: dict[str, Counter[str]] = {}
    if window is not None:
        for station in _joined_in(ask, *window):
            summed = seconds.setdefault(station.label, Counter())
            summed.update(online=online.get(station.id, 0), joined=_joined_seconds(station, *window))
    shares = {label: _share(summed["online"], summed["joined"]) for label, summed in seconds.items()}
    value = round(sum(shares.values()) / len(shares)) if shares else 0
    return Reading(value, tuple(sorted(shares.items())), complete=complete)


def _months_read(ask: _Ask) -> tuple[datetime, datetime] | None:
    """The first and end instants of the whole months inside the period, naive UTC, ending by now."""
    months = _whole_months(ask.span)
    if months is None:
        return None
    first, last = months
    return _instant(ask.db, _first_of(first)), min(_instant(ask.db, _first_of(last + 1)), ask.now)


def _joined_in(ask: _Ask, start: datetime, end: datetime) -> list[Station]:
    """The devices joined at some instant between `start` and `end`, by label."""
    return list(
        ask.db.scalars(
            select(Station)
            .where(Station.enrolled_at.is_not(None), Station.enrolled_at < end, Station.expires_at > start)
            .where(or_(Station.revoked_at.is_(None), Station.revoked_at > start))
            .order_by(Station.label, Station.id)
        )
    )


def _joined_seconds(station: Station, start: datetime, end: datetime) -> int:
    """The seconds between `start` and `end` that `station` was joined, its pass live and not revoked."""
    since = max(start, station.enrolled_at or end)
    until = min(end, *(stamp for stamp in (station.revoked_at, station.expires_at) if stamp is not None))
    return max(0, int((until - since).total_seconds()))


def _share(online: int, joined: int) -> int:
    """`online` seconds as a percent of `joined`, at most 100; 0 where it was joined for none."""
    return min(100, round(100 * online / joined)) if joined else 0


@dataclass(frozen=True)
class DeviceDays:
    """One Lectern's share online of each day read, in percent, by its label now and its id."""

    station_id: int
    label: str
    shares: tuple[int, ...]


@dataclass(frozen=True)
class DeviceUptime:
    """DEV2 per Lectern per day: the first day read, and each Lectern's shares from it on."""

    first: date | None
    devices: tuple[DeviceDays, ...]
    complete: bool


def device_uptime(db: Session, chosen: Period, now: datetime) -> DeviceUptime:
    """DEV2 per Lectern per day over the whole months inside `chosen`, up to today (design 4.11's strip).

    **Lecterns alone** (owner, Q361): a Lectern acts as nobody, while a
    member's station is that member's presence, which keeps no day at all
    (`tallies.count_seen`). A day's share is of the time the Lectern was
    joined that day, as the tile's is of the months (`_device_uptime`).
    Admins alone (Q302): the router refuses everybody else, so this reads
    every row.
    """
    ask = _Ask(db, chosen, now, admin=True)
    window = _months_read(ask)
    if window is None:
        return DeviceUptime(None, (), complete=False)
    # The last day is the one holding the window's last instant: today, or a month's last day.
    first, last = today(db, window[0]), today(db, window[1] - timedelta(microseconds=1))
    days = [first + timedelta(days=offset) for offset in range(max((last - first).days + 1, 0))]
    bounds = [min(_instant(db, day), now) for day in [*days, first + timedelta(days=len(days))]]
    online = _online_by_day(ask)
    devices = tuple(
        DeviceDays(
            station.id,
            station.label,
            tuple(
                _share(online[station.id, day], _joined_seconds(station, bounds[at], bounds[at + 1]))
                for at, day in enumerate(days)
            ),
        )
        for station in _joined_in(ask, *window)
        if station.kind == StationKind.VISITOR
    )
    return DeviceUptime(first, devices, _tallied_whole(ask) and _month_aligned(chosen))


def _online_by_day(ask: _Ask) -> Counter[tuple[int, date]]:
    """Each Lectern's seconds online on each day of the whole months read, from the month rows' day detail.

    A member's station's rows carry no day, so they are left out here.
    """
    months = _whole_months(ask.span)
    found: Counter[tuple[int, date]] = Counter()
    if months is None:
        return found
    index = TallyMonth.year * 12 + TallyMonth.month - 1
    keys = (TallyMonth.station_id, TallyMonth.year, TallyMonth.month, TallyMonth.detail)
    rows = (
        ask.db.query(*keys, func.sum(TallyMonth.value))
        .filter(TallyMonth.measure == tallies.Measure.DEVICE_ONLINE.value, index.between(*months))
        .filter(TallyMonth.detail != tallies.NONE_CODE)
        .group_by(*keys)
        .all()
    )
    for station_id, year, month, day, value in rows:
        found[station_id, date(year, month, int(day))] += value or 0
    return found


def _lectern_use(ask: _Ask) -> Reading:
    """DEV4: patrons signed in at a Lectern in the period, beside the searches and the requests made there.

    A request is a card typed at a Lectern (`PICKUP_FILED` and `HOLD_PLACED`
    under `lectern`) or one a patron signed in there filed (`LECTERN_REQUEST`).
    """
    lectern = tallies.SearchDoor.LECTERN.value
    sign_ins, complete = _detail_counts(ask, tallies.Measure.SIGN_IN)
    searches, _ = _detail_counts(ask, tallies.Measure.SEARCH)
    pickups, _ = _detail_counts(ask, tallies.Measure.PICKUP_FILED)
    holds, _ = _detail_counts(ask, tallies.Measure.HOLD_PLACED)
    requests = pickups.get(lectern, 0) + holds.get(lectern, 0)
    requests += _month_total(ask, tallies.Measure.LECTERN_REQUEST)
    parts = (("searches", searches.get(lectern, 0)), ("requests", requests))
    return Reading(sign_ins.get(lectern, 0), parts, complete=complete)


def _detail_counts(ask: _Ask, measure: tallies.Measure) -> tuple[dict[str, int], bool]:
    """`measure` over the whole months of the period by its detail, and whether that is all of it."""
    rows, complete = _month_sums(ask, TallyMonth.detail, (measure,))
    return {code: value or 0 for code, value in rows}, complete


def _month_total(ask: _Ask, measure: tallies.Measure) -> int:
    """`measure` over the whole months of the period, every detail together."""
    return sum(_detail_counts(ask, measure)[0].values())


#: DEV5's parts beside the roles: no `PrintRole` takes one of these names.
PRINT_PARTS: Final = ("by_hand", "lapsed", "wait_minutes")


def _print_volume(ask: _Ask) -> Reading:
    """DEV5: print jobs sent in the period, by role, beside those sent by hand,
    the leases that lapsed, and the mean wait from queueing in whole minutes."""
    printed, complete = _detail_counts(ask, tallies.Measure.PRINTED)
    total = sum(printed.values())
    wait = _month_total(ask, tallies.Measure.PRINT_WAIT_MINUTES)
    by_hand, lapsed, mean = (
        _month_total(ask, tallies.Measure.PRINTED_BY_HAND),
        _month_total(ask, tallies.Measure.PRINT_LAPSED),
        wait // total if total else 0,
    )
    beside = tuple(zip(PRINT_PARTS, (by_hand, lapsed, mean), strict=True))
    return Reading(total, tuple(sorted(printed.items())) + beside, complete=complete)


def _printer_offline(ask: _Ask) -> Reading:
    """DEV6: the minutes each printer's station was away while the library was open, in the whole months read.

    Each printer declared now, as "station label / printer name", on a
    station not revoked. A station away now adds the gap since it was last
    seen, up to the end of its pass, which its next stamp would count
    (`tallies.count_seen`). The value sums the stations, so one with two
    printers counts its minutes once. **No value, marked partial, while no
    opening hours or no zone are set** (owner, Q362): no second can be
    called open then, and none was counted.
    """
    if tallies.opening(ask.db) is None:
        return Reading(0, complete=False, withheld=True)
    rows, complete = _month_sums(ask, TallyMonth.station_id, (tallies.Measure.DEVICE_AWAY_OPEN,))
    away = Counter({station_id: value or 0 for station_id, value in rows})
    window = _months_read(ask)
    minutes: dict[str, int] = {}
    by_station: dict[int, int] = {}
    for printer, station in ask.db.execute(
        select(Printer, Station)
        .join(Station, Printer.station_id == Station.id)
        .where(Station.revoked_at.is_(None))
    ).tuples():
        seconds = away[station.id] + (_away_now(ask, station, *window) if window is not None else 0)
        minutes[f"{station.label} / {printer.name}"] = by_station[station.id] = seconds // 60
    return Reading(sum(by_station.values()), tuple(sorted(minutes.items())), complete=complete)


def _away_now(ask: _Ask, station: Station, start: datetime, end: datetime) -> int:
    """The open seconds between `start` and `end` of the gap `station` is away in now, not yet counted.

    The gap ends with the pass: a station whose pass ran out is never seen
    again (joining again makes a new one), so nothing would settle it.
    """
    seen = station.last_seen_at or station.enrolled_at
    if seen is None:
        return 0
    until = min(end, station.expires_at or end)
    return sum(
        seconds
        for _, seconds in tallies.open_seconds(ask.db, max(start, seen + tallies.ONLINE_WITHIN), until)
    )


def _visitor_devices(ask: _Ask) -> Reading:
    """DEV7: Lecterns joined in the whole months read, beside those revoked and the passes that ran out.

    A pass ran out where it ended in those months, up to now, without being
    revoked first; that is read from the stations now, a revocation since
    leaving it counted. No pass is renewed: a Lectern whose pass ends is
    joined again as a new device, and counts as joined.
    """
    kind = StationKind.VISITOR.value
    joined, complete = _detail_counts(ask, tallies.Measure.DEVICE_JOINED)
    revoked, _ = _detail_counts(ask, tallies.Measure.DEVICE_REVOKED)
    window = _months_read(ask)
    ended = 0
    if window is not None:
        start, end = window
        ended = (
            ask.db.query(func.count(Station.id))
            .filter(Station.kind == kind, Station.expires_at >= start, Station.expires_at < end)
            .filter(or_(Station.revoked_at.is_(None), Station.revoked_at > Station.expires_at))
            .scalar()
        ) or 0
    parts = (("revoked", revoked.get(kind, 0)), ("passes_ended", ended))
    return Reading(joined.get(kind, 0), parts, complete=complete)


# ── Discovery and the lookups (design 4.16, HRS7, CAT10) ──────────────────────


def _virtual_visits(ask: _Ask) -> Reading:
    """HRS7: browsers that opened the public catalogue in the period (DBS 12.1)."""
    counted, whole = _tallied(ask, tallies.Measure.CATALOGUE_SESSION)
    return Reading(counted[tallies.Measure.CATALOGUE_SESSION], complete=whole)


def _catalogue_searches(ask: _Ask) -> Reading:
    """DSC1: searches typed on the public catalogue or at a Lectern in the period,
    beside the records opened."""
    counted, whole = _tallied(ask, tallies.Measure.SEARCH, tallies.Measure.RECORD_VIEW)
    parts = (("record_views", counted[tallies.Measure.RECORD_VIEW]),)
    return Reading(counted[tallies.Measure.SEARCH], parts, complete=whole, totals=frozenset({"record_views"}))


#: The most kept terms DSC2 lists, the most searched first.
TERMS_MAX: Final = 50


def _empty_searches(ask: _Ask) -> Reading:
    """DSC2: searches that found nothing in the period, beside the terms kept now
    (owner, Q227 B), each with the days it found nothing on.

    **The terms are the state now, not the period's**: a term is kept for
    `tallies.TERM_KEPT` from its first day whatever period is chosen, and one
    past it is left out here though no empty search has deleted it yet.
    """
    counted, whole = _tallied(ask, tallies.Measure.SEARCH_EMPTY)
    parts = _kept_terms(ask) if ask.admin else ()
    return Reading(counted[tallies.Measure.SEARCH_EMPTY], parts, complete=whole)


def _kept_terms(ask: _Ask) -> tuple[tuple[str, int], ...]:
    """The terms kept now, each with its days, the most searched first.

    **An admin's alone** (lead, ticket 909): a kept term is what readers typed,
    so it stays with the admins who already read patron data; a member reads
    the count and no term.
    """
    since = today(ask.db, ask.now) - tallies.TERM_KEPT
    # Grouped by the term: a changed `SECRET_KEY` gives a kept term a second
    # digest, and two rows would list it twice.
    most = func.max(SearchTerm.days)
    rows = (
        ask.db.query(SearchTerm.term, most)
        .filter(SearchTerm.term.is_not(None), SearchTerm.first_day > since)
        .group_by(SearchTerm.term)
        .order_by(most.desc(), SearchTerm.term)
        .limit(TERMS_MAX)
        .all()
    )
    return tuple((term or "", days) for term, days in rows)


def _availability_asks(ask: _Ask) -> Reading:
    """DSC3: "is it in" answered on the public catalogue in the period."""
    counted, whole = _tallied(ask, tallies.Measure.AVAILABILITY_ASK)
    return Reading(counted[tallies.Measure.AVAILABILITY_ASK], complete=whole)


def _protocol_use(ask: _Ask) -> Reading:
    """DSC4: requests at the SRU and OAI doors in the period, beside how many were refused."""
    counted, whole = _tallied(ask, tallies.Measure.PROTOCOL_REQUEST, tallies.Measure.PROTOCOL_REFUSED)
    parts = (("refused", counted[tallies.Measure.PROTOCOL_REFUSED]),)
    return Reading(counted[tallies.Measure.PROTOCOL_REQUEST], parts, complete=whole)


def _lookups(ask: _Ask) -> Reading:
    """CAT10: catalogues asked for an ISBN over the whole months of the period,
    each source as a part, and beside it what it found and where it failed.

    By source alone, a month row's detail (Q214 B), so a period cutting a
    month reads the months wholly inside it and says it is partial.
    """
    asked = _by_detail(ask, tallies.Measure.LOOKUP)
    found = dict(_by_detail(ask, tallies.Measure.LOOKUP_FOUND).parts)
    failed = dict(_by_detail(ask, tallies.Measure.LOOKUP_FAILED).parts)
    parts = tuple(
        part
        for source, value in asked.parts
        for part in (
            (source, value),
            (f"{source}.found", found.get(source, 0)),
            (f"{source}.failed", failed.get(source, 0)),
        )
    )
    return Reading(asked.value, parts, complete=asked.complete)


# ── Hours, busy times and visits (design 4.13) ────────────────────────────────


@dataclass(frozen=True)
class _Schedule:
    """The hours a period was scheduled open, and whether every past day of it was kept."""

    minutes: int = 0
    open_days: int = 0
    closed_days: int = 0
    complete: bool = True


def _schedule(ask: _Ask, end: date | None = None) -> _Schedule:
    """The period's scheduled hours: a month end snapshot for each whole month
    holding one, and the table in force now for every other day. `end` stops
    the days read from the table before the period's own end.

    **A past day read from today's table is a reconstruction**, since the
    table may have changed since, so it makes the figure partial; the current
    month and the days to come read today's table as what is planned. A day
    with no table at all counts nothing and is partial too.
    """
    kept = _kept_hours(ask)
    found = _Schedule(
        sum(row.scheduled_minutes for row in kept.values()),
        sum(row.open_days for row in kept.values()),
        sum(row.closed_days for row in kept.values()),
    )
    table = fees.stored_hours(ask.db)
    now = today(ask.db, ask.now)
    current = _month_index(now.year, now.month)
    for day in _days_of(ask.span):
        index = _month_index(day.year, day.month)
        if index not in kept and (end is None or day < end):
            found = _with_the_day(found, table, day, reconstructed=index < current)
    return found


def _kept_hours(ask: _Ask) -> dict[int, HoursMonth]:
    """The month end snapshots of the whole months inside the period, by month index."""
    months = _whole_months(ask.span)
    if months is None:
        return {}
    index = HoursMonth.year * 12 + HoursMonth.month - 1
    rows = ask.db.query(HoursMonth).filter(index.between(*months)).all()
    return {_month_index(row.year, row.month): row for row in rows}


def _days_of(span: Period) -> list[date]:
    return [span.start + timedelta(days=offset) for offset in range((span.end - span.start).days)]


def _with_the_day(
    found: _Schedule, table: OpeningHours | None, day: date, *, reconstructed: bool
) -> _Schedule:
    if table is None:
        return replace(found, complete=False)
    spans = table.spans_on(day)
    return _Schedule(
        found.minutes + sum(span.minutes for span in spans),
        found.open_days + bool(spans),
        found.closed_days + (not spans),
        found.complete and not reconstructed,
    )


def _scheduled_hours(ask: _Ask) -> Reading:
    """HRS1: the minutes scheduled open in the period, beside its open and closed days (DBS 7, 8)."""
    found = _schedule(ask)
    parts = (("open_days", found.open_days), ("closed_days", found.closed_days))
    return Reading(found.minutes, parts, complete=found.complete)


def _loans_per_open_hour(ask: _Ask) -> Reading:
    """HRS6: issues and renewals (CIR3) over the hours scheduled open (HRS1), in hundredths.

    **Over the hours up to the end of today only**: the loans of the days to
    come are not lent yet, and dividing the current month's loans so far by
    its whole month of hours read about a fifth of the rate on the sixth day.
    """
    loans = _loans_with_renewals(ask)
    found = _schedule(ask, today(ask.db, ask.now) + timedelta(days=1))
    per = 0 if found.minutes == 0 else round(loans.value * 6000 / found.minutes)
    parts = (("loans", loans.value), ("open_minutes", found.minutes))
    return Reading(per, parts, complete=loans.complete and found.complete)


def _visits(ask: _Ask) -> Reading:
    """HRS5: visits counted at the door in the period, by a counter or by hand (DBS 12, owner Q221 B).

    A day counts where it lies in the period; a month typed in whole counts
    only where the whole month does, since its days are not known. **Whole only
    where every day owed a count holds one** (`_counted_whole`), by its own row or
    its month's total: no row is a day nobody counted, which must not read as
    nobody coming, and one day counted does not make its month whole.
    """
    days = (
        ask.db.query(VisitDay.day, VisitDay.visits, VisitDay.source)
        .filter(VisitDay.day >= ask.span.start, VisitDay.day < ask.span.end)
        .all()
    )
    months = _visit_months(ask)
    counter = sum(visits for _, visits, source in days if source == VisitSource.COUNTER)
    hand = sum(visits for _, visits, source in days if source != VisitSource.COUNTER) + sum(months.values())
    complete = _counted_whole(ask, {day for day, _, _ in days}, set(months))
    return Reading(counter + hand, (("counter", counter), ("hand", hand)), complete=complete)


def _visit_months(ask: _Ask) -> dict[int, int]:
    """The months typed in whole that lie wholly inside the period, by month index."""
    months = _whole_months(ask.span)
    if months is None:
        return {}
    index = VisitMonth.year * 12 + VisitMonth.month - 1
    rows = (
        ask.db.query(VisitMonth.year, VisitMonth.month, VisitMonth.visits)
        .filter(index.between(*months), VisitMonth.visits.is_not(None))
        .all()
    )
    return {_month_index(year, month): visits or 0 for year, month, visits in rows}


def _counted_whole(ask: _Ask, counted: set[date], whole: AbstractSet[int]) -> bool:
    """Whether every day owed a count holds one, by its own row or its month's total.

    **A month with a month end snapshot owes as many days as the snapshot kept
    open**, since the snapshot keeps how many and not which: read from today's
    table, a weekday opened since would owe days that were closed then, and one
    closed since would forgive days that were open. Every other month owes the
    days `_owed_days` reads from the table.
    """
    kept = _kept_hours(ask)
    per_month = Counter(_month_index(day.year, day.month) for day in counted)
    if not all(index in whole or per_month[index] >= row.open_days for index, row in kept.items()):
        return False
    owed = _owed_days(ask, kept.keys())
    return all(day in counted or _month_index(day.year, day.month) in whole for day in owed)


def _owed_days(ask: _Ask, kept: AbstractSet[int]) -> list[date]:
    """The days of the period a count is owed for, outside the months in `kept`:
    each day before today that the table in force opens, or every day before
    today where none was entered.

    A past day read from today's table, as `_schedule` reads one; a closed day
    owes nothing, and today is not over.
    """
    table = fees.stored_hours(ask.db)
    end = min(ask.span.end, today(ask.db, ask.now))
    owed = [day for day in _days_of(ask.span) if day < end and _month_index(day.year, day.month) not in kept]
    return [day for day in owed if table is None or table.spans_on(day)]


#: What the busy times count for every reader: the desk's loans, returns and
#: renewals (WRK1). An admin's also count payments, which are money (`Privacy.MONEY`).
BUSY: Final = (tallies.Measure.ISSUED, tallies.Measure.RETURNED, tallies.Measure.RENEWED)


@dataclass(frozen=True)
class BusyHour:
    """One cell of the busy times: an ISO weekday, Monday 1, an hour of the library's day, and its count."""

    weekday: int
    hour: int
    value: int


@dataclass(frozen=True)
class BusyTimes:
    """HRS3: the desk's load by weekday and hour over the whole months of a period,
    with the usual week's opening hours to draw it over.

    `week` holds each weekday's spans, Monday first, and is empty where no
    hours were entered. Only cells holding a count are sent.
    """

    cells: tuple[BusyHour, ...]
    week: tuple[tuple[OpeningSpan, ...], ...]
    complete: bool


def busy_times(db: Session, chosen: Period, now: datetime, *, admin: bool) -> BusyTimes:
    """HRS3 for this reader, summed over the whole months inside `chosen`.

    **The hour rows hold no day** (owner, Q214 B), so a period cutting a month
    reads the months wholly inside it and says it is partial; a day or a week
    reads nothing. A member reads the open shelves' rows alone, as every tally.
    """
    ask = _Ask(db, chosen, now, admin)
    months = _whole_months(chosen)
    measures = [*BUSY, tallies.Measure.PAID] if admin else list(BUSY)
    rows: list[Any] = []
    if months is not None:
        index = TallyHour.year * 12 + TallyHour.month - 1
        rows = (
            db.query(TallyHour.weekday, TallyHour.hour, func.sum(TallyHour.value))
            .filter(TallyHour.measure.in_([measure.value for measure in measures]), index.between(*months))
            .filter(_tally_reader(ask, TallyHour.restricted))
            .group_by(TallyHour.weekday, TallyHour.hour)
            .order_by(TallyHour.weekday, TallyHour.hour)
            .all()
        )
    cells = tuple(BusyHour(weekday, hour, value or 0) for weekday, hour, value in rows)
    return BusyTimes(cells, _usual_week(db), _tallied_whole(ask) and _month_aligned(chosen))


def _usual_week(db: Session) -> tuple[tuple[OpeningSpan, ...], ...]:
    table = fees.stored_hours(db)
    if table is None:
        return ()
    week = table.week
    return tuple(tuple(day) for day in (week.mon, week.tue, week.wed, week.thu, week.fri, week.sat, week.sun))


# ── The tables behind the collection and circulation tabs ────────────────────


@dataclass(frozen=True)
class Lent:
    """One copy among the most lent in a period: its id, its title and its loans in the period."""

    book_id: int
    title: str
    loans: int


@dataclass(frozen=True)
class MostLent:
    """USE6: the copies lent most in a period, and whether every loan of it is counted."""

    copies: tuple[Lent, ...]
    complete: bool


def most_lent(db: Session, chosen: Period, now: datetime, *, admin: bool) -> MostLent:
    """USE6: the `ITEMS_MAX` copies this reader may count lent most, trash included.

    **A member reads the whole months inside the period alone** (`_per_copy_months`).
    **A purged copy is left out**: it has no row to say whether this reader
    may count it, and its stored title would name a restricted shelf's copy
    to a member. The per year history (`loan_history`) lists it for an admin.
    """
    ask = _per_copy_months(_Ask(db, chosen, now, admin))
    if ask is None:
        return MostLent((), complete=False)
    lent = _loans_per_copy(ask, _library(ask)) + _loans_per_copy(ask, _library_trash(ask))
    top = sorted(lent.items(), key=lambda item: (-item[1], item[0]))[:ITEMS_MAX]
    titles = _titles(ask, [book_id for book_id, _ in top])
    copies = tuple(Lent(book_id, titles.get(book_id, ""), loans) for book_id, loans in top)
    return MostLent(copies, _per_copy_complete(ask) and ask.span == chosen)


def _per_copy_months(ask: _Ask) -> _Ask | None:
    """`ask` over the whole months inside its period where a member reads, or None where none lies inside.

    **A per copy count stops at the month for a member** (owner, 2026-11-23,
    and Q214 B): a copy's loans on one day name a visit. Removing this hands
    any member which titles went out on a chosen Tuesday.
    """
    if ask.admin:
        return ask
    months = _whole_months(ask.span)
    if months is None:
        return None
    first, last = months
    return replace(ask, span=Period(_first_of(first), _first_of(last + 1)))


def _titles(ask: _Ask, ids: list[int]) -> dict[int, str]:
    """The title of each of these copies this reader may count, held or trashed. `ITEMS_MAX` bounds `ids`."""
    held = _library(ask).where(Book.id.in_(ids)).select(Book.id, Book.title).all()
    trashed = _library_trash(ask).where(Book.id.in_(ids)).select(Book.id, Book.title).all()
    return dict(held) | dict(trashed)


@dataclass(frozen=True)
class CollectionUse:
    """One collection's stock and use: USE1, USE5 and USE7 per collection.

    `collection_id` and `name` are None for the copies filed in no collection.
    """

    collection_id: int | None
    name: str | None
    copies: int
    issues: int
    idle: int


@dataclass(frozen=True)
class CollectionsUse:
    """Every collection this reader may know of, with its stock and its use in the period."""

    collections: tuple[CollectionUse, ...]
    complete: bool


def collections_use(
    db: Session, chosen: Period, now: datetime, viewer_id: int, *, admin: bool
) -> CollectionsUse:
    """Copies held, loans in the period and copies idle for `IDLE_DEFAULT` months, per collection.

    **Only the collections the viewer may be told of** (`shelving.Shelving`):
    a row names its collection and its size, so a collection the viewer may
    not know would be disclosed by its row. Copies filed in one are left out
    of every row rather than shown as filed nowhere. A copy is held and
    idle under the collection it stands in now; **a loan counts under the
    collection it was issued from** (owner, Q213 A), so a copy moved in June
    leaves its spring loans where they were. A deleted collection has no row.
    """
    ask = _Ask(db, chosen, now, admin)
    known = {row.id: row.name for row in Shelving.seen_by(db, viewer_id).listable()}
    held = _stock(ask).select(Book.id, Book.collection_id, Book.added_at).all()
    issued, complete = _issued_by_collection(ask)
    lending, since = _lending(ask), _idle_since(ask, IDLE_DEFAULT)
    rows = {key: [0, issued[key or tallies.NONE_ID], 0] for key in [*known, None]}
    for book_id, collection_id, added_at in held:
        row = rows.get(collection_id)
        if row is not None:
            row[0] += 1
            row[2] += _idle(added_at, lending.get(book_id), since)
    found = tuple(
        CollectionUse(collection_id, known.get(collection_id) if collection_id is not None else None, *counts)
        for collection_id, counts in rows.items()
    )
    return CollectionsUse(found, complete)


def _issued_by_collection(ask: _Ask) -> tuple[Counter[int], bool]:
    """Loans issued over the whole months of the period, by the collection stamped at the issue.

    Read from the month tallies (Q213 A), so the grain is the month for every
    reader, and whole only where the tallies counted all of a month aligned
    period. A member reads the open shelves' rows alone (`_tally_reader`).
    """
    months = _whole_months(ask.span)
    if months is None:
        return Counter(), False
    index = TallyMonth.year * 12 + TallyMonth.month - 1
    rows = (
        ask.db.query(TallyMonth.collection_id, func.sum(TallyMonth.value))
        .filter(TallyMonth.measure == tallies.Measure.ISSUED.value, index.between(*months))
        .filter(_tally_reader(ask, TallyMonth.restricted))
        .group_by(TallyMonth.collection_id)
        .all()
    )
    issued = Counter({collection_id: value or 0 for collection_id, value in rows})
    return issued, _tallied_whole(ask) and _month_aligned(ask.span)


#: The most rows the weeding list answers at once; `Weeding.total` says how many there are.
WEEDING_MAX: Final = 5000


@dataclass(frozen=True)
class Idle:
    """One copy on the weeding list (USE4): what a librarian deciding needs, and no borrower."""

    book_id: int
    title: str
    accession: str | None
    location: str | None
    collection: str | None
    added_at: datetime
    last_lent: date | None
    loans: int
    condition: BookCondition | None


@dataclass(frozen=True)
class Weeding:
    """USE4: copies held not lent in `months` whole months, the longest idle first."""

    months: int
    total: int
    copies: tuple[Idle, ...]


def weeding(db: Session, months: int, now: datetime, viewer_id: int, *, admin: bool) -> Weeding:
    """The weeding list: copies held that came before, and were not lent in, the last `months` months.

    Ordered never lent first, then by the newest loan, then by when the copy
    came, at most `WEEDING_MAX` rows. **A collection is named only where the
    viewer may be told of it** (`shelving.Shelving`).
    """
    ask = _Ask(db, Period(today(db, now), today(db, now)), now, admin)
    lending, since = _lending(ask), _idle_since(ask, months)
    rows = (
        _stock(ask)
        .select(
            Book.id,
            Book.title,
            Book.accession,
            Book.location,
            Book.collection_id,
            Book.added_at,
            Book.condition,
        )
        .all()
    )
    idle = [row for row in rows if _idle(row.added_at, lending.get(row.id), since)]
    idle.sort(key=lambda row: (_last_of(lending.get(row.id)), row.added_at, row.id))
    known = {row.id: row.name for row in Shelving.seen_by(db, viewer_id).listable()}
    copies = tuple(_idle_copy(row, lending.get(row.id), known) for row in idle[:WEEDING_MAX])
    return Weeding(months, len(idle), copies)


def _last_of(lending: Lending | None) -> int:
    """A sort key: never lent before any month."""
    return -1 if lending is None or lending.last is None else lending.last


def _first_of(index: int) -> date:
    """The first day of the month at this index (`_month_index`)."""
    return date(index // 12, index % 12 + 1, 1)


def _idle_copy(row: Any, lending: Lending | None, known: Mapping[int, str]) -> Idle:
    last = None if lending is None or lending.last is None else _first_of(lending.last)
    return Idle(
        book_id=row.id,
        title=row.title,
        accession=row.accession,
        location=row.location,
        collection=known.get(row.collection_id) if row.collection_id is not None else None,
        added_at=row.added_at,
        last_lent=last,
        loans=0 if lending is None else lending.loans,
        condition=row.condition,
    )


# ── Money (design 4.9) ────────────────────────────────────────────────────────
#
# Every figure here is money (`Privacy.MONEY`): an admin's alone. Each reads the
# fee ledger in the library's currency (`fees.currency`), which cannot change
# once a fee exists (`fees.currency_in_use`), so no figure adds two currencies.
#
# **A void counts in the period it was made, as a negative line** (owner,
# Q248), as the cash up shows it: a payment stands in the period it was taken
# whether or not its receipt was voided since, so a closed period never moves.

#: FEE2's part holding the payments voided in the period, as a negative sum.
VOIDED: Final = "voided"
#: FEE2's part holding the money given back in the period, as a negative sum:
#: the refunds given in it less the refunds voided in it, each counted in the
#: period it was made (Q248). Without it a found replacement's payment would
#: stand as collected after a refund gave it back.
REFUNDED: Final = "refunded"
#: FEE2's parts for what was settled other than by paying, each with the
#: settlement kinds it sums. A found replacement's cancelled rest is waived
#: (owner, Q256), as `tallies` counts it, rather than a part of its own.
_SETTLED_OTHERWISE: Final = (
    ("waived", (SettlementKind.WAIVER, SettlementKind.FOUND)),
    ("written_off", (SettlementKind.WRITE_OFF,)),
)


def _in_the_currency(db: Session) -> ColumnElement[bool]:
    """A fee in the library's currency. None chosen matches no fee."""
    return Fee.currency == (fees.currency(db) or "")


def _fees_charged(ask: _Ask) -> Reading:
    """FEE1: the fees charged in the period, by kind."""
    start, end = _between(ask)
    rows = ask.db.execute(
        select(Fee.kind, func.sum(Fee.amount_minor))
        .where(_in_the_currency(ask.db), Fee.charged_at >= start, Fee.charged_at < end)
        .group_by(Fee.kind)
    )
    charged = {kind: int(minor or 0) for kind, minor in rows}
    parts = tuple((kind.value, charged.get(kind, 0)) for kind in FeeKind)
    return Reading(sum(minor for _, minor in parts), parts)


def _fees_settled(ask: _Ask) -> Reading:
    """FEE2: what was settled in the period: paid by each method, less the voids
    made in it and the money given back in it, waived and written off.

    **Grouped by the two columns, never by a CASE folding them**: the CASE
    would carry bound values, which PostgreSQL refuses in a grouped expression
    (`_overdue_now`).
    """
    start, end = _between(ask)
    rows = ask.db.execute(
        select(FeeSettlement.kind, Receipt.method, func.sum(FeeSettlement.amount_minor))
        .join(Fee, Fee.id == FeeSettlement.fee_id)
        .outerjoin(Receipt, Receipt.id == FeeSettlement.receipt_id)
        .where(_in_the_currency(ask.db), FeeSettlement.at >= start, FeeSettlement.at < end)
        .group_by(FeeSettlement.kind, Receipt.method)
    )
    settled = Counter[str]()
    for kind, method, minor in rows:
        settled[method if kind == SettlementKind.PAYMENT else kind] += int(minor or 0)
    paid = tuple((method.value, settled[method]) for method in PaymentMethod)
    otherwise = tuple((name, sum(settled[kind] for kind in kinds)) for name, kinds in _SETTLED_OTHERWISE)
    parts = (
        *paid,
        (VOIDED, -_voided(ask.db, start, end)),
        (REFUNDED, -_refunded(ask.db, start, end)),
        *otherwise,
    )
    return Reading(sum(minor for _, minor in parts), parts)


def _voided(db: Session, start: datetime, end: datetime, *of: ColumnElement[bool]) -> int:
    """The payments on receipts voided between the two instants, whenever each
    was taken, on the fees `of` names, or on every fee."""
    voided = db.execute(
        select(func.sum(FeeSettlement.amount_minor))
        .join(Fee, Fee.id == FeeSettlement.fee_id)
        .join(Receipt, Receipt.id == FeeSettlement.receipt_id)
        .where(
            _in_the_currency(db),
            FeeSettlement.kind == SettlementKind.PAYMENT,
            Receipt.voided_at >= start,
            Receipt.voided_at < end,
            *of,
        )
    ).scalar()
    return int(voided or 0)


def _refunded(db: Session, start: datetime, end: datetime, *of: ColumnElement[bool]) -> int:
    """The money given back between the two instants: the refunds given less
    the refunds voided, whenever each was given (Q248), on the fees `of`
    names, or on every fee."""
    currency = fees.currency(db) or ""
    refunds = select(func.sum(Refund.amount_minor)).join(Fee, Fee.id == Refund.fee_id)
    given = db.scalar(
        refunds.where(Refund.currency == currency, Refund.given_at >= start, Refund.given_at < end, *of)
    )
    undone = db.scalar(
        refunds.where(Refund.currency == currency, Refund.voided_at >= start, Refund.voided_at < end, *of)
    )
    return int(given or 0) - int(undone or 0)


def _paid(db: Session, start: datetime, end: datetime) -> int:
    """The payments taken between the two instants, less those voided and the
    money given back between them (Q248)."""
    taken = _settled_as(db, SettlementKind.PAYMENT, start, end)
    return taken - _voided(db, start, end) - _refunded(db, start, end)


def _settled_as(
    db: Session, kind: SettlementKind, start: datetime, end: datetime, *of: ColumnElement[bool]
) -> int:
    """What was settled as `kind` between the two instants, voids not taken
    off, on the fees `of` names, or on every fee."""
    settled = db.execute(
        select(func.sum(FeeSettlement.amount_minor))
        .join(Fee, Fee.id == FeeSettlement.fee_id)
        .where(
            _in_the_currency(db),
            FeeSettlement.kind == kind,
            FeeSettlement.at >= start,
            FeeSettlement.at < end,
            *of,
        )
    ).scalar()
    return int(settled or 0)


def _replacement_recovered(ask: _Ask) -> Reading:
    """LOS4: what was paid on replacement charges in the period, net of the
    voids and refunds made in it, beside the replacements charged in it and
    what a find cancelled of them in it.

    A period figure, as FEE7 is, rather than the share of a month's charges
    since paid, which would move after the month closed (Q248, Q265). Read
    live: the ledger keeps every fee, anonymised past the retention rather
    than deleted.
    """
    start, end = _between(ask)
    replacement = Fee.kind == FeeKind.REPLACEMENT
    paid = _settled_as(ask.db, SettlementKind.PAYMENT, start, end, replacement)
    voided = _voided(ask.db, start, end, replacement)
    refunded = _refunded(ask.db, start, end, replacement)
    parts = (
        ("charged", dict(_fees_charged(ask).parts)[FeeKind.REPLACEMENT.value]),
        ("paid", paid),
        (VOIDED, -voided),
        (REFUNDED, -refunded),
        ("cancelled_found", _settled_as(ask.db, SettlementKind.FOUND, start, end, replacement)),
    )
    return Reading(paid - voided - refunded, parts)


def _fees_outstanding(ask: _Ask) -> Reading:
    """FEE3: what patrons owed at the period's end, or now where it has not ended, by age band.

    Read back from the ledger, exactly (`fees.outstanding_at`); `snapshots`
    keeps the same figure per month end in `balance_months`.
    """
    at = min(_instant(ask.db, ask.span.end), ask.now)
    code = fees.currency(ask.db)
    owed = {held.band: held.owed_minor for held in fees.outstanding_at(ask.db, at) if held.currency == code}
    bands = [band for band, _ in fees.OWED_BANDS] + [fees.OWED_OLDEST]
    parts = tuple((band, owed.get(band, 0)) for band in bands)
    return Reading(sum(minor for _, minor in parts), parts)


def _fees_accruing(ask: _Ask) -> Reading:
    """FEE6: what the library's open loans would owe if each came back now.

    Each copy the reader may count joined to its open loan alone by
    `lending.open_loan_on`, which keeps the open loan's one spelling, so a
    lent copy's earlier, closed loans never load.
    """
    loans = (
        _library(ask)
        .select(Loan)
        .join(Loan, lending.open_loan_on(Book))
        .filter(Loan.fee_rule_id.is_not(None))
        .all()
    )
    return Reading(fees.accruing_in_all(ask.db, loans, ask.now))


def _fee_collection_rate(ask: _Ask) -> Reading:
    """FEE7, collected against charged this period: the payments of the period,
    net of its voids and refunds, as a whole percent of the fees charged in it, rounded down.

    A period ratio rather than the share of a month's charges since paid, which
    would move after the month closed (Q248, Q265). **Over 100 is a true
    reading**: a payment in the period may settle a fee charged before it.
    Nothing charged reads 0.
    """
    start, end = _between(ask)
    charged = _fees_charged(ask).value
    return Reading(_paid(ask.db, start, end) * 100 // charged if charged else 0)


@dataclass(frozen=True)
class CashLine:
    """One receipt on the cash up: its number, when and how it was taken, at which till, and its void."""

    receipt: int
    taken_at: datetime
    method: PaymentMethod
    total_minor: int
    till: Till
    voided_at: datetime | None


@dataclass(frozen=True)
class TillTotal:
    """What one till took by one method on the day, and what was voided there that day.

    A void is totalled at the till its receipt was taken at, not where the void
    was made: a receipt keeps no station for its void, so a station receipt
    voided at the desk lands on the station's row.
    """

    till: Till
    method: PaymentMethod
    taken_minor: int
    voided_minor: int
    #: The refunds given at this till that day by this method, less the refunds
    #: of this till voided that day: money that left the drawer. Negative on a
    #: day that voided more than it gave.
    refunded_minor: int


@dataclass(frozen=True)
class RefundLine:
    """One refund on the cash up: its number, when and how it was given, at which till, and its void."""

    refund: int
    given_at: datetime
    method: PaymentMethod
    amount_minor: int
    till: Till
    voided_at: datetime | None


@dataclass(frozen=True)
class CashUp:
    """One day's receipts taken and voided and refunds given and voided, with
    their totals per till and method.

    Names no patron and no member (owner, Q217), and no void's reason, which is
    free text a person typed.
    """

    day: date
    currency: str | None
    taken: tuple[CashLine, ...]
    voided: tuple[CashLine, ...]
    totals: tuple[TillTotal, ...]
    refunded: tuple[RefundLine, ...]
    refunds_voided: tuple[RefundLine, ...]


def cash_up(db: Session, day: date) -> CashUp:
    """The cash up of one day in the library's zone, in the library's currency.

    A receipt taken that day is listed taken however it stands now, and one
    voided that day is listed voided whenever it was taken: a void counts on
    the day it was made (owner, Q248). **A refund is money leaving the till**,
    so it counts the same way, on the day given as a negative line and its
    void on the day voided; without it a day with a cash refund overstates
    the drawer by the refund. **The caller is the gate**: money is an admin's
    alone (`Privacy.MONEY`).
    """
    start, end = _instant(db, day), _instant(db, day + timedelta(days=1))
    currency = fees.currency(db)
    taken = _cash_lines(db, currency, Receipt.taken_at, start, end)
    voided = _cash_lines(db, currency, Receipt.voided_at, start, end)
    refunded = _refund_lines(db, currency, Refund.given_at, start, end)
    refunds_voided = _refund_lines(db, currency, Refund.voided_at, start, end)
    totals = _till_totals(taken, voided, _refunded_per_till(refunded, refunds_voided))
    return CashUp(day, currency, taken, voided, totals, refunded, refunds_voided)


def _refund_lines(
    db: Session, currency: str | None, stamp: Any, start: datetime, end: datetime
) -> tuple[RefundLine, ...]:
    refunds = db.scalars(
        select(Refund)
        .where(Refund.currency == (currency or ""), stamp >= start, stamp < end)
        .order_by(stamp, Refund.id)
    )
    return tuple(
        RefundLine(
            refund.id,
            refund.given_at,
            PaymentMethod(refund.method),
            refund.amount_minor,
            Till.STATION if refund.at_station else Till.DESK,
            refund.voided_at,
        )
        for refund in refunds
    )


def _refunded_per_till(
    given: tuple[RefundLine, ...], voided: tuple[RefundLine, ...]
) -> Counter[tuple[Till, PaymentMethod]]:
    """What left each till by each method by refund, net of the refund voids
    of the day, a void totalled at the till its refund was given at."""
    net = Counter[tuple[Till, PaymentMethod]]()
    for line in given:
        net[line.till, line.method] += line.amount_minor
    for line in voided:
        net[line.till, line.method] -= line.amount_minor
    return net


def _cash_lines(
    db: Session, currency: str | None, stamp: Any, start: datetime, end: datetime
) -> tuple[CashLine, ...]:
    receipts = db.scalars(
        select(Receipt)
        .where(Receipt.currency == (currency or ""), stamp >= start, stamp < end)
        .order_by(stamp, Receipt.id)
    )
    return tuple(
        CashLine(
            receipt.id,
            receipt.taken_at,
            PaymentMethod(receipt.method),
            receipt.total_minor,
            Till.STATION if receipt.at_station else Till.DESK,
            receipt.voided_at,
        )
        for receipt in receipts
    )


def _till_totals(
    taken: tuple[CashLine, ...],
    voided: tuple[CashLine, ...],
    refunded: Counter[tuple[Till, PaymentMethod]],
) -> tuple[TillTotal, ...]:
    """Each till and method the day touched, taken, voided and refunded, in the order the enums give."""
    took, undid = Counter[tuple[Till, PaymentMethod]](), Counter[tuple[Till, PaymentMethod]]()
    for line in taken:
        took[line.till, line.method] += line.total_minor
    for line in voided:
        undid[line.till, line.method] += line.total_minor
    touched = took.keys() | undid.keys() | refunded.keys()
    return tuple(
        TillTotal(till, method, took[till, method], undid[till, method], refunded[till, method])
        for till in Till
        for method in PaymentMethod
        if (till, method) in touched
    )


# ── Loan history (the per copy months deleted loans left) ─────────────────────


#: The most items `loan_history` lists for one year, the most loaned first. A
#: year's full list is an inventory, and a screen reads the head of it.
ITEMS_MAX: Final = 100


@dataclass(frozen=True)
class Count:
    """Loans issued, renewals and late returns, summed over some months."""

    issued: int
    renewed: int
    returned_late: int


@dataclass(frozen=True)
class LoanHistory:
    """Every year counted, newest first, and one year by month and by item.

    `year` is None when nothing has been counted yet. An item's `title` is None
    for a Book the public cannot see now and that kept no title: one made
    private, or one in the bin.
    """

    years: list[tuple[int, Count]]
    year: int | None
    months: list[tuple[int, Count]]
    items: list[tuple[int, str | None, Count]]


def loan_history(db: Session, year: int | None) -> LoanHistory:
    """The monthly counts deleted loans left, for an admin. `year` None reads the newest.

    Reads no loan. **An item is named at read time**: a live one through
    `Shelf.seen_by_the_public`, so a Book made private since it was counted
    goes unnamed, and a purged one by the title its purge stored, so a Book
    purged ten years ago still has its line.
    """
    years = [
        (counted, Count(*sums))
        for counted, *sums in db.query(
            CirculationMonth.year,
            func.sum(CirculationMonth.issued),
            func.sum(CirculationMonth.renewed),
            func.sum(CirculationMonth.returned_late),
        )
        .group_by(CirculationMonth.year)
        .order_by(CirculationMonth.year.desc())
    ]
    chosen = year if year is not None else next((counted for counted, _ in years), None)
    months = [
        (month, Count(*sums))
        for month, *sums in db.query(
            CirculationMonth.month,
            func.sum(CirculationMonth.issued),
            func.sum(CirculationMonth.renewed),
            func.sum(CirculationMonth.returned_late),
        )
        .filter(CirculationMonth.year == chosen)
        .group_by(CirculationMonth.month)
        .order_by(CirculationMonth.month)
    ]
    # The sums are spelled out at each read rather than shared: a reading call
    # handed a name is one `test_shelf` cannot see the table of.
    items = [
        (book_id, title, Count(*sums))
        for book_id, title, *sums in db.query(
            CirculationMonth.book_id,
            func.max(CirculationMonth.title),
            func.sum(CirculationMonth.issued),
            func.sum(CirculationMonth.renewed),
            func.sum(CirculationMonth.returned_late),
        )
        .filter(CirculationMonth.year == chosen)
        .group_by(CirculationMonth.book_id)
        .order_by(func.sum(CirculationMonth.issued).desc(), CirculationMonth.book_id)
        .limit(ITEMS_MAX)
    ]
    shown = _public_titles(db, [book_id for book_id, _, _ in items])
    named = [(book_id, shown.get(book_id, stored), count) for book_id, stored, count in items]
    return LoanHistory(years=years, year=chosen, months=months, items=named)


def _public_titles(db: Session, ids: list[int]) -> dict[int, str]:
    """The title of each of these items the public may see now, by id.

    `ITEMS_MAX` bounds `ids`, so one `IN` holds them all.
    """
    public = Shelf.seen_by_the_public(db).where(Book.id.in_(ids))
    return dict(public.select(Book.id, Book.title).all())


# ── The yearly return's figures (design section 5) ────────────────────────────
#
# Read for `yearly_return`, which knows the returns' rules and sorts these
# cells by them: this module reads the tables and knows no DBS category. Every
# figure is an admin's, since the return is (owner, Q218 B).


def year_span(year: int) -> Period:
    """The calendar year `year`, the period every yearly return reports (owner, Q226 A)."""
    return Period(date(year, 1, 1), date(year + 1, 1, 1))


@dataclass(frozen=True)
class HeldCell:
    """Owned copies held at a year's end under one collection, format and folded location."""

    collection_id: int
    format: str
    location_key: str
    copies: int


@dataclass(frozen=True)
class YearEnd:
    """The library's state at 31 December, from that month end's snapshot.

    `taken` is false where the December snapshot does not exist, and every
    count is then 0 rather than the state of some other day. `reconstructed`
    marks a snapshot taken after the day, as the screen marks it hatched.
    """

    taken: bool
    reconstructed: bool
    cells: tuple[HeldCell, ...]


def year_end(db: Session, year: int) -> YearEnd:
    """What the library held at the end of `year`, restricted shelves included."""
    taken = db.get(SnapshotMonth, (year, 12))
    if taken is None:
        return YearEnd(taken=False, reconstructed=False, cells=())
    at_the_end = (StockMonth.year == year, StockMonth.month == 12)
    cells = (
        db.query(
            StockMonth.collection_id, StockMonth.format, StockMonth.location_key, func.sum(StockMonth.copies)
        )
        .filter(*at_the_end, StockMonth.cut == snapshots.Cut.CELL)
        .filter(StockMonth.ownership == OwnershipStatus.OWNED)
        .group_by(StockMonth.collection_id, StockMonth.format, StockMonth.location_key)
        .all()
    )
    return YearEnd(
        taken=True,
        reconstructed=taken.reconstructed,
        cells=tuple(HeldCell(*cell[:3], copies=cell[3] or 0) for cell in cells),
    )


@dataclass(frozen=True)
class LoanCell:
    """Issues and renewals in a year under the collection and format the copy had at each."""

    collection_id: int
    format: str
    loans: int


@dataclass(frozen=True)
class YearCounts:
    """What the tallies counted over one year: loans by the copy's kind, and the stock's changes.

    `whole` is false where the counting epoch began after 1 January, so the
    year holds only what was counted since (`tallies.epoch`).
    """

    loans: tuple[LoanCell, ...]
    issued: int
    renewed: int
    #: Copies that came to be held: DBS 36.
    added: int
    #: Copies withdrawn and copies lost: the ISO withdrawals, since a lost copy leaves the stock.
    left: int
    whole: bool


#: The measures `year_counts` sums whole over the year.
_YEAR_MEASURES: Final = (
    tallies.Measure.ISSUED,
    tallies.Measure.RENEWED,
    tallies.Measure.ADDED,
    tallies.Measure.WITHDRAWN,
    tallies.Measure.LOST,
)


def year_counts(db: Session, year: int, now: datetime) -> YearCounts:
    """The tallies of `year`, restricted shelves included, from the month rows.

    **The month rows, not the day rows**, because only they carry the
    collection and format stamped at the event (owner, Q213 A): a copy moved to
    another collection since keeps last year's loans where they were.
    """
    rows = (
        db.query(TallyMonth.measure, TallyMonth.collection_id, TallyMonth.format, func.sum(TallyMonth.value))
        .filter(
            TallyMonth.year == year, TallyMonth.measure.in_([measure.value for measure in _YEAR_MEASURES])
        )
        .group_by(TallyMonth.measure, TallyMonth.collection_id, TallyMonth.format)
        .all()
    )
    summed = Counter[str]()
    loans = Counter[tuple[int, str]]()
    for measure, collection_id, kind, value in rows:
        summed[measure] += value or 0
        if measure in {tallies.Measure.ISSUED, tallies.Measure.RENEWED}:
            loans[collection_id, kind] += value or 0
    return YearCounts(
        loans=tuple(
            LoanCell(collection_id, kind, count) for (collection_id, kind), count in sorted(loans.items())
        ),
        issued=summed[tallies.Measure.ISSUED],
        renewed=summed[tallies.Measure.RENEWED],
        added=summed[tallies.Measure.ADDED],
        left=summed[tallies.Measure.WITHDRAWN] + summed[tallies.Measure.LOST],
        whole=_tallied_whole(_Ask(db, year_span(year), now, admin=True)),
    )


def year_spend(db: Session, year: int, now: datetime) -> int:
    """What the copies bought in `year` cost, in minor units of the library's currency (ACQ3, DBS 50).

    Trashed copies count: the money was spent. A price in another currency
    counts nowhere rather than summed across currencies; none chosen sums nothing.
    """
    asked = _Ask(db, year_span(year), now, admin=True)
    bought = (
        Book.purchased_at >= date(year, 1, 1),
        Book.purchased_at < date(year + 1, 1, 1),
        Book.purchase_currency == (fees.currency(db) or ""),
    )
    return sum(
        shelf.where(*bought).select(func.sum(Book.purchase_price_minor)).scalar() or 0
        for shelf in (_library(asked), _library_trash(asked))
    )


_READERS: Final[Mapping[StatisticsMetric, Callable[[_Ask], Reading]]] = MappingProxyType(
    {
        StatisticsMetric.COPIES_HELD: _copies_held,
        StatisticsMetric.TITLES_HELD: _titles_held,
        StatisticsMetric.ISSUES: _issues,
        StatisticsMetric.OVERDUE_NOW: _overdue_now,
        StatisticsMetric.COPIES_PER_TITLE: _copies_per_title,
        StatisticsMetric.STOCK_BY_FORMAT: _stock_by_format,
        StatisticsMetric.STOCK_AGE: _stock_age,
        StatisticsMetric.CONDITION: _condition,
        StatisticsMetric.NOT_FOR_LOAN: _not_for_loan,
        StatisticsMetric.OWNERSHIP_STATES: _ownership_states,
        StatisticsMetric.TURNOVER: _turnover,
        StatisticsMetric.LOANS_PER_COPY: _loans_per_copy_bands,
        StatisticsMetric.NEVER_LENT: _never_lent,
        StatisticsMetric.DEAD_STOCK: _dead_stock,
        StatisticsMetric.ON_LOAN: _on_loan,
        StatisticsMetric.RENEWALS: _renewals,
        StatisticsMetric.LOANS_WITH_RENEWALS: _loans_with_renewals,
        StatisticsMetric.RETURNS: _returns,
        StatisticsMetric.LATE_RETURNS: _late_returns,
        StatisticsMetric.LOAN_TIME: _loan_time,
        StatisticsMetric.RENEWALS_REFUSED: _renewals_refused,
        StatisticsMetric.LOANS_BY_DOOR: _loans_by_door,
        StatisticsMetric.LOAD_BY_DOOR: _load_by_door,
        StatisticsMetric.STATION_TRANSACTIONS: _station_transactions,
        StatisticsMetric.READING_ROOM_LOANS: _reading_room_loans,
        StatisticsMetric.USES_HERE: _uses_here,
        StatisticsMetric.USE_WITH_IN_HOUSE: _use_with_in_house,
        StatisticsMetric.VALID_CARDS: _valid_cards,
        StatisticsMetric.ACTIVE_BORROWERS: _active_borrowers,
        StatisticsMetric.NEW_REGISTRATIONS: _new_registrations,
        StatisticsMetric.CARDS_LAPSED: _cards_lapsed,
        StatisticsMetric.ERASURES: _erasures,
        StatisticsMetric.CARDS_BY_CATEGORY: _cards_by_category,
        StatisticsMetric.CATCHMENT: _catchment,
        StatisticsMetric.SELF_SERVICE: _self_service,
        StatisticsMetric.REACHABLE: _reachable,
        StatisticsMetric.FEE_EXEMPT: _fee_exempt,
        StatisticsMetric.APPROVAL_REQUESTS: _approval_requests,
        StatisticsMetric.PICKUPS_FILED: _pickups_filed,
        StatisticsMetric.PICKUP_OUTCOMES: _pickup_outcomes,
        StatisticsMetric.PICKUP_TIMES: _pickup_times,
        StatisticsMetric.PUT_BACK: _put_back,
        StatisticsMetric.HOLDS: _holds,
        StatisticsMetric.HOLD_QUEUES: _hold_queues,
        StatisticsMetric.REQUEST_LIMIT_HITS: _request_limit_hits,
        StatisticsMetric.DEMAND_PRESSURE: _demand_pressure,
        StatisticsMetric.BUY_SIGNALS: _buy_signals,
        StatisticsMetric.PROCESSING_BACKLOG: _processing_backlog,
        StatisticsMetric.MISSING_FIELDS: _missing_fields,
        StatisticsMetric.RECORD_ORIGIN: _record_origin,
        StatisticsMetric.EDITED_HERE: _edited_here,
        StatisticsMetric.AUTHORITY_WORK: _authority_work,
        StatisticsMetric.DUPLICATES: _duplicates,
        StatisticsMetric.COPY_IDENTITY: _copy_identity,
        StatisticsMetric.CLASSIFICATION_COVERAGE: _classification_coverage,
        StatisticsMetric.LOCATION_HYGIENE: _location_hygiene,
        StatisticsMetric.CATALOGUE_RECORDS: _catalogue_records,
        StatisticsMetric.STOCKTAKES: _stocktakes,
        StatisticsMetric.MISSING_AT_STOCKTAKE: _missing_at_stocktake,
        StatisticsMetric.MISPLACED: _misplaced,
        StatisticsMetric.FOUND_BY_SEARCH: _found_by_search,
        StatisticsMetric.UNKNOWN_CODES: _unknown_codes,
        StatisticsMetric.NOT_CHECKED_LATELY: _not_checked_lately,
        StatisticsMetric.DEVICES: _devices,
        StatisticsMetric.LABELS: _labels,
        StatisticsMetric.STORAGE: _storage,
        StatisticsMetric.RETENTION: _retention,
        StatisticsMetric.FEES_CHARGED: _fees_charged,
        StatisticsMetric.FEES_SETTLED: _fees_settled,
        StatisticsMetric.FEES_OUTSTANDING: _fees_outstanding,
        StatisticsMetric.FEES_ACCRUING: _fees_accruing,
        StatisticsMetric.FEE_COLLECTION_RATE: _fee_collection_rate,
        StatisticsMetric.SCHEDULED_HOURS: _scheduled_hours,
        StatisticsMetric.VISITS: _visits,
        StatisticsMetric.LOANS_PER_OPEN_HOUR: _loans_per_open_hour,
        StatisticsMetric.LOST: _lost,
        StatisticsMetric.CLAIMS: _claims,
        StatisticsMetric.FOUND_AGAIN: _found_again,
        StatisticsMetric.REPLACEMENT_RECOVERED: _replacement_recovered,
        StatisticsMetric.VIRTUAL_VISITS: _virtual_visits,
        StatisticsMetric.CATALOGUE_SEARCHES: _catalogue_searches,
        StatisticsMetric.EMPTY_SEARCHES: _empty_searches,
        StatisticsMetric.AVAILABILITY_ASKS: _availability_asks,
        StatisticsMetric.PROTOCOL_USE: _protocol_use,
        StatisticsMetric.LOOKUPS: _lookups,
        StatisticsMetric.FILE_LOANS: _file_loans,
        StatisticsMetric.FILE_TURNAWAYS: _file_turnaways,
        StatisticsMetric.FILE_SATURATION: _file_saturation,
        StatisticsMetric.FILE_DELIVERY: _file_delivery,
        StatisticsMetric.FILE_LOANS_BY_BASIS: _file_loans_by_basis,
        StatisticsMetric.READER_APP_USE: _reader_app_use,
        StatisticsMetric.LCP_LICENCES: _lcp_licences,
        StatisticsMetric.FILES_HELD: _files_held,
        StatisticsMetric.DEVICE_UPTIME: _device_uptime,
        StatisticsMetric.LECTERN_USE: _lectern_use,
        StatisticsMetric.PRINT_VOLUME: _print_volume,
        StatisticsMetric.PRINTER_OFFLINE: _printer_offline,
        StatisticsMetric.VISITOR_DEVICES: _visitor_devices,
    }
)


def unfinished(
    metrics: Mapping[StatisticsMetric, Metric], readers: Mapping[StatisticsMetric, object]
) -> set[str]:
    """Every key defined or read nowhere, every definition lacking a source, a grain or a filter,
    every item free one taking a patron filter, and every one sharing its code.

    Takes both registries rather than reading them, so a test can drive it
    with ones it builds. A key with no definition or no reader is a figure the
    API offers and nothing computes; a definition with no source is one
    nothing can answer, and one with no grain or filter one the page cannot
    place. An item free figure split by patron is patron data sent to members
    (`PATRON_FILTERS`), and two figures under one code are one line of the
    yearly return answered twice.
    """
    missing = {key.value for key in StatisticsMetric if key not in metrics or key not in readers}
    empty = {
        key.value
        for key, metric in metrics.items()
        if not (metric.code and metric.sources and metric.grains and metric.filters)
    }
    return missing | empty | _split_by_patron(metrics) | _sharing_a_code(metrics)


def _split_by_patron(metrics: Mapping[StatisticsMetric, Metric]) -> set[str]:
    return {
        key.value
        for key, metric in metrics.items()
        if metric.privacy is Privacy.ITEM_FREE and _narrowed_by(metric) & PATRON_FILTERS
    }


def _narrowed_by(metric: Metric) -> frozenset[Filter]:
    """The filters `metric` takes: none where it declares `UNFILTERED`."""
    return frozenset() if metric.filters is UNFILTERED else metric.filters


def _sharing_a_code(metrics: Mapping[StatisticsMetric, Metric]) -> set[str]:
    codes = [metric.code for metric in metrics.values()]
    return {key.value for key, metric in metrics.items() if codes.count(metric.code) > 1}


#: Refused at import, for `book_columns._MISFILED`'s reason: it fires on the
#: machine of whoever added the key and stops every test run until it is
#: defined, rather than on somebody's library at the first request.
_UNFINISHED = unfinished(METRICS, _READERS)
if _UNFINISHED:
    raise RuntimeError(
        f"These statistics are not fully defined: {sorted(_UNFINISHED)}. Every "
        "StatisticsMetric needs a Metric in METRICS with a code of its own, a "
        "source, a grain and a filter, no patron filter on an item free figure, "
        "and a reader in _READERS, or the page shows a figure nobody defined."
    )

#: The overview's tiles, in the order the page draws them.
OVERVIEW: Final = (
    StatisticsMetric.COPIES_HELD,
    StatisticsMetric.TITLES_HELD,
    StatisticsMetric.ISSUES,
    StatisticsMetric.OVERDUE_NOW,
    StatisticsMetric.VALID_CARDS,
    StatisticsMetric.PROCESSING_BACKLOG,
    StatisticsMetric.FEES_OUTSTANDING,
    StatisticsMetric.VISITS,
)


def overview(
    db: Session, chosen: Period, comparison: Period | None, now: datetime, *, admin: bool
) -> Overview:
    """The overview tab for a member, or an admin: every tile they may read.

    A tile reading the state now carries no comparison: there is no history
    of states until the month end snapshots exist.
    """
    asked = _Ask(db, chosen, now, admin)
    tiles = tuple(_tile(asked, metric, comparison) for metric in OVERVIEW if readable_by(metric, admin=admin))
    return Overview(chosen, comparison, tiles)


def readings(
    db: Session, chosen: Period, now: datetime, metrics: tuple[StatisticsMetric, ...]
) -> dict[StatisticsMetric, Reading]:
    """These figures over `chosen`, as an admin reads them: the scheduled reports' (ticket 908).

    An admin's because a report goes to admins alone. Thresholded as a screen
    is (`_reader`), so a mail shows no group the page hides.
    """
    asked = _Ask(db, chosen, now, admin=True)
    return {metric: _reader(metric)(asked) for metric in metrics}


def _tile(asked: _Ask, metric: StatisticsMetric, comparison: Period | None) -> Tile:
    read = _reader(metric)
    reading = read(asked)
    if comparison is None or not reads_the_period(metric):
        return Tile(metric, reading, None)
    return Tile(metric, reading, read(replace(asked, span=comparison)))


def _reader(metric: StatisticsMetric) -> Callable[[_Ask], Reading]:
    """The figure's reader, thresholded where it is patron data.

    **The one place `suppress` is applied**, so a patron figure added later
    is thresholded without its reader remembering to be: a reader returns its
    cells whole, and this hides them before any screen, export or mail.

    **A value is shown unthresholded because it is the whole library's**
    (Q240): narrowed by `Filter.PATRON_CATEGORY`, which no route applies yet,
    valid cards in one category is a group, and must pass `suppress` too.
    """
    read = _READERS[metric]
    if METRICS[metric].privacy is not Privacy.PATRON:
        return read
    return lambda asked: _thresholded(read(asked))


def family(
    db: Session, tab: StatisticsTab, chosen: Period, comparison: Period | None, now: datetime, *, admin: bool
) -> Overview:
    """One tab's tiles for a member, or an admin: every figure of the tab they may read, in registry order.

    The overview's rule for a comparison holds: a figure of the state now
    carries none.
    """
    asked = _Ask(db, chosen, now, admin)
    metrics = (key for key, metric in METRICS.items() if metric.tab is tab and readable_by(key, admin=admin))
    return Overview(chosen, comparison, tuple(_tile(asked, metric, comparison) for metric in metrics))


def tabs(*, admin: bool) -> tuple[StatisticsTab, ...]:
    """The tabs holding a figure this reader may read, in the page's order.

    A member reads no system tab: its every figure is an admin's (`Privacy.SYSTEM`).
    """
    held = {metric.tab for key, metric in METRICS.items() if readable_by(key, admin=admin)}
    return tuple(tab for tab in StatisticsTab if tab in held)


def walks(db: Session, chosen: Period, now: datetime, viewer_id: int, *, admin: bool) -> tuple[Walk, ...]:
    """STK1's table: each stocktake closed in the period, counted over what this reader may count.

    A walk of a collection carries its name where `shelving.Shelving` tells
    this viewer of it, as `collections_use` names its rows.
    """
    found = _walks(_Ask(db, chosen, now, admin))
    if all(walk.collection_id is None for walk in found):
        return found
    known = {row.id: row.name for row in Shelving.seen_by(db, viewer_id).listable()}
    return tuple(_with_its_name(walk, known) for walk in found)


def _with_its_name(walk: Walk, known: Mapping[int, str]) -> Walk:
    if walk.collection_id is None:
        return walk
    return replace(walk, collection=known.get(walk.collection_id))


def unchecked(db: Session, chosen: Period, now: datetime, *, admin: bool) -> tuple[Unchecked, ...]:
    """STK6's list: the locations of copies this reader may count that no stocktake checked lately."""
    return _unchecked(_Ask(db, chosen, now, admin))
