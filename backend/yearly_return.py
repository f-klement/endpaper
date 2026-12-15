"""The yearly returns: the German library statistics (DBS) and the ISO 2789 core sheet (owner, Q219 B).

**Every position is data** (`EDITIONS`, one per edition of the forms): its sheet, its section, what it
counts and where its value comes from. A position names a figure the system
computes, the positions it sums, the DBS position an ISO row repeats, or why
nothing computes it. A position naming a figure, or a position, that does not
exist is refused at import, so a return cannot ship a row that reads nothing.

**A value an admin enters stands over the computed one**, which the return
still shows beside it (design section 5). Every value is a whole number in
its line's unit (`ReturnUnit`): counts, hours, square metres, money in whole
units of the library's currency, full time equivalents in hundredths, and
1 or 0 on a yes or no line.

**Stock is sorted by two mappings an admin sets once** (owner, Q220 A): each
collection's DBS print category, which the form asks only as children's or
not (owner, Q345), and the locations that are closed stacks. A collection
nobody has marked leaves the children's lines partial, and the return names
it (owner, Q346). A copy's format decides the non print kinds. The stock is the December month
end snapshot (`analytics.year_end`); loans are the month tallies, under the
collection and format the copy had at the loan (owner, Q213 A), and sorted
by today's mapping.

The only writer of `annual_figures`, `dbs_collections` and `closed_stacks`.
Every figure here is an admin's, since the return carries patron and money
figures, except `published`: a closed year's ISO 2789 core lines, which the
public catalogue serves while its own switch is on (ticket 930).
"""

import logging
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from types import MappingProxyType
from typing import Final

from sqlalchemy import delete, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import analytics
import fees
import money
import snapshots
import tallies
from database import log_on_commit
from enums import (
    BookFormat,
    DbsCategory,
    OwnershipStatus,
    PaymentMethod,
    ReturnMark,
    ReturnSheet,
    ReturnUnit,
    ReturnWhy,
    StatisticsMetric,
)
from models import RETURN_KEY_MAX, AnnualFigure, Book, ClosedStack, DbsCollection
from shelf import Shelf
from shelving import Shelving

logger = logging.getLogger("endpaper.yearly_return")


# ── The positions ─────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Computed:
    """The value is the figure of this name (`_figures`)."""

    figure: str


@dataclass(frozen=True)
class Summed:
    """The value sums the values of `of`, entered or computed, less those of `less`.

    DBS 55, what the library's own body pays, is the one line taking
    something away: the total less third party funds and own income.
    """

    of: tuple[str, ...]
    less: tuple[str, ...] = ()

    @property
    def parts(self) -> tuple[str, ...]:
        """Every position the value reads."""
        return (*self.of, *self.less)


@dataclass(frozen=True)
class Same:
    """An ISO row repeating a DBS position, entered value and all. Takes no entry of its own."""

    key: str


@dataclass(frozen=True)
class Unavailable:
    """Nothing here computes the value; an admin enters it."""

    why: ReturnWhy


type Source = Computed | Summed | Same | Unavailable


@dataclass(frozen=True)
class Position:
    """One line of a return."""

    #: The DBS form's number, or the ISO figure's name. Unique over both sheets.
    key: str
    sheet: ReturnSheet
    #: The form's section, I to VI for the DBS; empty on the ISO sheet.
    section: str
    #: What the line counts, as a key the page and the mail translate.
    label: str
    unit: ReturnUnit
    source: Source

    @property
    def enterable(self) -> bool:
        """Whether an admin may type a value in: every line but a repeated one."""
        return not isinstance(self.source, Same)


_HAND: Final = Unavailable(ReturnWhy.BY_HAND)
_NOT_COUNTED: Final = Unavailable(ReturnWhy.NOT_COUNTED)


def _dbs(key: str, section: str, label: str, source: Source, unit: ReturnUnit = ReturnUnit.COUNT) -> Position:
    return Position(key, ReturnSheet.DBS, section, label, unit, source)


def _hand(key: str, section: str, label: str, unit: ReturnUnit = ReturnUnit.COUNT) -> Position:
    return _dbs(key, section, label, _HAND, unit)


def _iso(key: str, source: Source) -> Position:
    return Position(key, ReturnSheet.ISO, "", f"iso_{key}", ReturnUnit.COUNT, source)


def _numbered(first: int, last: int) -> tuple[str, ...]:
    return tuple(str(number) for number in range(first, last + 1))


_HOURS, _MONEY, _AREA = ReturnUnit.HOURS, ReturnUnit.MONEY, ReturnUnit.SQUARE_METRES
_FTE, _YES_NO = ReturnUnit.FTE, ReturnUnit.YES_NO

#: The DBS public library form of 2025 (owner, Q338), in its numbers' order.
#: 199, the free text remarks, is no figure and is typed on the form itself.
_DBS_2025: Final[tuple[Position, ...]] = (
    # 1 to 5 numbered rather than spelled: a literal "2" reads as the MARC
    # subfield code to `TestOneReaderPerAmbiguousSubfield`, which answers a
    # value that is no subfield by deriving it, never by a `<module>` site.
    *(
        _hand(key, "I", label)
        for key, label in zip(
            _numbered(1, 5), ("population", "libraries", "branches", "mobile", "service_points"), strict=True
        )
    ),
    _hand("6", "I", "floor_area", _AREA),
    _hand("6.1", "I", "main_floor_area", _AREA),
    _dbs("7", "I", "yearly_hours", Computed("scheduled_hours"), _HOURS),
    _hand("7.1", "I", "yearly_hours_open_library", _HOURS),
    _hand("7.2", "I", "click_and_collect", _YES_NO),
    _hand("8", "I", "weekly_hours", _HOURS),
    _hand("8.1", "I", "weekly_hours_open_library", _HOURS),
    _dbs("12", "II", "visits", Computed("visits")),
    # Physical stock is open access (15) and closed stacks (17); open access
    # is print (18) and non print (28), each counted on the open shelves only.
    _dbs("13", "III", "stock", Summed(("15", "17"))),
    _dbs("14", "III", "loans", Summed(("14.1", "35"))),
    _dbs("14.1", "III", "physical_loans", Computed("loans")),
    _dbs("15", "III", "open_access", Summed(("18", "28"))),
    _dbs("16", "III", "open_access_loans", Summed(("19", "29", "35"))),
    _dbs("17", "III", "closed_stacks", Computed("closed_stacks")),
    _dbs("18", "III", "print", Computed("print")),
    _dbs("19", "III", "print_loans", Computed("print_loans")),
    _dbs("24", "III", "children", Computed("children")),
    _dbs("25", "III", "children_loans", Computed("children_loans")),
    _dbs("28", "III", "non_print", Computed("non_print")),
    _dbs("29", "III", "non_print_loans", Computed("non_print_loans")),
    _dbs("34", "III", "e_media", _NOT_COUNTED),
    _dbs("34.1", "III", "e_media_consortium", _NOT_COUNTED),
    _dbs("35", "III", "e_loans", _NOT_COUNTED),
    _dbs("36", "III", "additions", Computed("added")),
    _hand("36.1", "III", "donations"),
    _hand("38", "III", "platforms"),
    _hand("38.3", "III", "virtual_use"),
    _hand("39", "III", "print_subscriptions"),
    _hand("40", "III", "electronic_subscriptions"),
    _hand("41.1", "III", "exchange_stock", _YES_NO),
    _hand("43", "III", "interlibrary_received"),
    _hand("44", "III", "interlibrary_given"),
    _dbs("49", "IV", "running_costs", Summed(("50", "51", "52")), _MONEY),
    _dbs("50", "IV", "acquisitions", Computed("spend"), _MONEY),
    _hand("50.1", "IV", "virtual_acquisitions", _MONEY),
    _hand("51", "IV", "staff_costs", _MONEY),
    _hand("52", "IV", "other_costs", _MONEY),
    _hand("53", "IV", "investment", _MONEY),
    _dbs("54", "IV", "total_costs", Summed(("49", "53")), _MONEY),
    _dbs("55", "IV", "own_funds", Summed(("54",), less=("56", "63")), _MONEY),
    _dbs("56", "IV", "third_party_funds", Summed(_numbered(57, 62)), _MONEY),
    _hand("57", "IV", "funding_eu", _MONEY),
    _hand("58", "IV", "funding_federal", _MONEY),
    _hand("59", "IV", "funding_state", _MONEY),
    _hand("60", "IV", "funding_district", _MONEY),
    _hand("61", "IV", "funding_church", _MONEY),
    _hand("62", "IV", "funding_other", _MONEY),
    _hand("63", "IV", "own_income", _MONEY),
    # No DBS number: what the fees brought in, toward 63 (owner, 2026-12-02).
    _dbs("fees", "IV", "fee_income", Computed("fee_income"), _MONEY),
    _hand("65", "IV", "annual_fee", _YES_NO),
    _hand("66", "V", "posts", _FTE),
    _hand("67", "V", "employed"),
    _dbs("68", "V", "staff_fte", Summed(("69", "70", "72", "74")), _FTE),
    _hand("69", "V", "librarians", _FTE),
    _hand("70", "V", "library_assistants", _FTE),
    _hand("72", "V", "funded_staff", _FTE),
    _hand("74", "V", "other_staff", _FTE),
    _hand("75", "V", "volunteers"),
    _hand("76", "V", "volunteer_fte", _FTE),
    _hand("77", "V", "trainees"),
    _hand("78", "V", "training_hours", _HOURS),
    _hand("80", "VI", "workplaces"),
    _hand("81", "VI", "computer_workplaces"),
    _hand("82", "VI", "internet_terminals"),
    _hand("83", "VI", "homepage", _YES_NO),
    _hand("85", "VI", "web_catalogue", _YES_NO),
    _hand("86", "VI", "interactive_services", _YES_NO),
    _hand("87", "VI", "social_web", _YES_NO),
    _hand("88", "VI", "email_enquiries", _YES_NO),
    _hand("89", "VI", "virtual_stock", _YES_NO),
    _hand("90", "VI", "information_services", _YES_NO),
    _hand("91", "VI", "wifi", _YES_NO),
    _hand("92", "VI", "social_work", _YES_NO),
    _hand("93", "VI", "partners"),
    _hand("93.1", "VI", "written_partnerships"),
    _dbs("94", "VI", "events", Summed(_numbered(95, 99))),
    _hand("94.2", "VI", "online_events"),
    _hand("95", "VI", "introductions"),
    _hand("96", "VI", "children_events"),
    _hand("97", "VI", "adult_events"),
    _hand("98", "VI", "exhibitions"),
    _hand("99", "VI", "other_events"),
    _hand("99.1", "VI", "event_attendance"),
    _hand("99.2", "VI", "online_attendance"),
    _hand("100", "VI", "school_libraries"),
    _hand("101", "VI", "administration_libraries"),
    _hand("102", "VI", "contracted_services"),
    _hand("103", "VI", "rfid", _YES_NO),
    _hand("104", "VI", "mobile_devices", _YES_NO),
    _hand("150", "VI", "friends", _YES_NO),
)

#: The ISO 2789 core sheet, which no edition of the DBS changes.
_ISO_2789: Final[tuple[Position, ...]] = (
    _iso("loans", Computed("issues")),
    _iso("renewals", Computed("renewals")),
    _iso("active_users", Computed("active_users")),
    _iso("visits", Same("12")),
    _iso("in_house_use", _NOT_COUNTED),
    _iso("additions", Same("36")),
    _iso("withdrawals", Computed("left")),
    _iso("stock", Same("13")),
)


@dataclass(frozen=True)
class Edition:
    """One edition of the forms: every line a return files from `first_year` on.

    **A new edition of the DBS form is a new entry in `EDITIONS`, never an
    edit of one** (owner, Q338): a year already filed keeps the lines it was
    filed under, and the values typed into them, which are keyed by position.

    **That holds only while a new edition's `first_year` is a year no figure
    has been typed for yet.** `annual_figures` stores no edition: a year's
    figures are read under whatever `edition(year)` answers now. So an edition
    begun at a year that already has drafts drops the values under a key it no
    longer has, silently, and misreads one whose key it renumbered; and an
    edition older than the first moves every earlier year, which falls back to
    the first today. Nothing refuses either.
    """

    first_year: int
    positions: tuple[Position, ...]
    by_key: Mapping[str, Position] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "by_key", MappingProxyType({line.key: line for line in self.positions}))


#: Every edition, oldest first. A year before the first files the first.
EDITIONS: Final[tuple[Edition, ...]] = (Edition(2025, (*_DBS_2025, *_ISO_2789)),)


def edition(year: int) -> Edition:
    """The edition `year`'s return files: the latest begun by then, else the first."""
    begun = [entry for entry in EDITIONS if entry.first_year <= year]
    return begun[-1] if begun else EDITIONS[0]


_CATEGORIES: Final = tuple(category.value for category in DbsCategory)

#: What a copy of each non print format counts as. Every other format, and
#: none, is print (DBS 18), sorted by its collection.
_NON_PRINT: Final[Mapping[str, str]] = MappingProxyType(
    {BookFormat.AUDIOBOOK: "audio", BookFormat.EBOOK: "electronic", BookFormat.OTHER: "other"}
)
_KINDS: Final = ("print", *dict.fromkeys(_NON_PRINT.values()))

#: Every figure `_figures` computes, which a `Computed` position may name.
FIGURES: Final = frozenset(
    {
        "scheduled_hours",
        "visits",
        "active_users",
        "closed_stacks",
        "non_print",
        *_KINDS,
        *_CATEGORIES,
        "loans",
        "issues",
        "renewals",
        "non_print_loans",
        *(f"{kind}_loans" for kind in _KINDS),
        *(f"{category}_loans" for category in _CATEGORIES),
        "added",
        "left",
        "spend",
        "fee_income",
    }
)


def unfinished(positions: tuple[Position, ...]) -> list[str]:
    """Why each position is refused, or nothing: a key twice or too long, a
    figure nobody computes, or a sum or a repeat naming no position, a repeat
    naming a line off the DBS, or a sum naming itself through others."""
    keys = Counter(position.key for position in positions)
    refused = [f"{key}: twice" for key, seen in keys.items() if seen > 1]
    refused += [f"{key}: longer than {RETURN_KEY_MAX}" for key in keys if len(key) > RETURN_KEY_MAX]
    lines = {position.key: position for position in positions}
    for position in positions:
        refused += _refused(position, lines)
    return refused


def _refused(position: Position, lines: Mapping[str, Position]) -> list[str]:
    source = position.source
    if isinstance(source, Computed) and source.figure not in FIGURES:
        return [f"{position.key}: computes no figure {source.figure!r}"]
    if isinstance(source, Same):
        return _repeat_refused(position.key, source, lines)
    if isinstance(source, Summed):
        return _sum_refused(position, source, lines)
    return []


def _repeat_refused(key: str, source: Same, lines: Mapping[str, Position]) -> list[str]:
    target = lines.get(source.key)
    if target is None or target.sheet is not ReturnSheet.DBS or not target.enterable:
        return [f"{key}: repeats no DBS line {source.key!r}"]
    return []


def _sum_refused(position: Position, source: Summed, lines: Mapping[str, Position]) -> list[str]:
    missing = [key for key in source.parts if key not in lines]
    if missing:
        return [f"{position.key}: sums no position {key!r}" for key in missing]
    if position.key in _summed_through(position, lines, ()):
        return [f"{position.key}: sums itself"]
    return []


def _summed_through(position: Position, lines: Mapping[str, Position], seen: tuple[str, ...]) -> set[str]:
    """Every key a sum reaches through the sums it names."""
    source = position.source
    if not isinstance(source, Summed) or position.key in seen:
        return set()
    reached = set(source.parts)
    for key in source.parts:
        if key in lines:
            reached |= _summed_through(lines[key], lines, (*seen, position.key))
    return reached


def _misordered(editions: tuple[Edition, ...]) -> list[str]:
    """Why the editions are refused: none, or two not strictly in order of their first year."""
    years = [entry.first_year for entry in editions]
    return [] if years and years == sorted(set(years)) else [f"editions out of order: {years}"]


_REFUSED: Final = _misordered(EDITIONS) + [
    f"{entry.first_year} {why}" for entry in EDITIONS for why in unfinished(entry.positions)
]
if _REFUSED:
    raise RuntimeError(f"Yearly return positions refused: {_REFUSED}")


# ── Reading a return ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Value:
    """A computed figure, and whether it covers the whole year."""

    value: int
    complete: bool = True


@dataclass(frozen=True)
class Line:
    """One position of a return, as read for one year."""

    position: Position
    mark: ReturnMark
    #: What the return files: the entered value, else the computed one.
    value: int | None
    computed: int | None
    entered: int | None
    #: The computed value covers the whole year. An entered one is the admin's word.
    complete: bool
    #: Why nothing computes the line, where nothing does.
    why: ReturnWhy | None
    entered_at: datetime | None


@dataclass(frozen=True)
class Return:
    """Both sheets of one year's return."""

    year: int
    #: The currency money lines are in, or None where the library chose none.
    currency: str | None
    #: The first year of the edition of the forms the return files.
    edition: int
    #: Whether the year has ended in the library's zone. Before, it is a draft.
    ended: bool
    lines: tuple[Line, ...]
    #: The collections whose print copies or loans the year counts and nobody has
    #: marked children's or not, by id, ascending: why DBS 24 and 25 read partial.
    unmarked: tuple[int, ...]


#: The analytics figures a return reads whole, as an admin reads them.
_READ: Final = (
    StatisticsMetric.SCHEDULED_HOURS,
    StatisticsMetric.VISITS,
    StatisticsMetric.ACTIVE_BORROWERS,
    StatisticsMetric.FEES_SETTLED,
)

#: What FEE2's parts hold that is income: each payment method, less the voids and refunds.
_INCOME: Final = frozenset(
    {*(method.value for method in PaymentMethod), analytics.VOIDED, analytics.REFUNDED}
)


def read(db: Session, year: int, now: datetime) -> Return:
    """Both sheets of `year`'s return, every line with its value and its mark."""
    figures, unmarked = _figures(db, year, now)
    entered = {row.key: row for row in db.query(AnnualFigure).filter(AnnualFigure.year == year)}
    form = edition(year)
    lines: dict[str, Line] = {}
    for position in form.positions:
        _line(position, form, figures, entered, lines)
    return Return(
        year=year,
        currency=fees.currency(db),
        ended=analytics.today(db, now).year > year,
        edition=form.first_year,
        lines=tuple(lines[position.key] for position in form.positions),
        unmarked=tuple(sorted(unmarked)),
    )


def _line(
    position: Position,
    form: Edition,
    figures: Mapping[str, Value | ReturnWhy],
    entered: Mapping[str, AnnualFigure],
    lines: dict[str, Line],
) -> Line:
    """The line of `position`, read once and kept in `lines`, which a sum reads its parts from."""
    if position.key in lines:
        return lines[position.key]
    source = position.source
    if isinstance(source, Same):
        repeated = _line(form.by_key[source.key], form, figures, entered, lines)
        line = replace(repeated, position=position)
    else:
        computed = _computed(source, form, figures, entered, lines)
        line = _marked(position, computed, entered.get(position.key))
    lines[position.key] = line
    return line


def _computed(
    source: Computed | Summed | Unavailable,
    form: Edition,
    figures: Mapping[str, Value | ReturnWhy],
    entered: Mapping[str, AnnualFigure],
    lines: dict[str, Line],
) -> Value | ReturnWhy:
    """What the system makes of a line, or why it makes nothing.

    **A sum of lines partly known reads the known ones and is partial**, so
    DBS 14 shows the physical loans before an admin types the e loans in.
    **A difference below nothing reads 0 and partial**: the lines it reads
    disagree, which the admin settles, and a return files no negative.
    """
    if isinstance(source, Computed):
        return figures[source.figure]
    if isinstance(source, Unavailable):
        return source.why
    added = [_line(form.by_key[key], form, figures, entered, lines) for key in source.of]
    taken = [_line(form.by_key[key], form, figures, entered, lines) for key in source.less]
    known = [part.value for part in added if part.value is not None]
    if not known:
        return ReturnWhy.BY_HAND
    total = sum(known) - sum(part.value for part in taken if part.value is not None)
    whole = all(part.value is not None and part.complete for part in (*added, *taken))
    return Value(max(0, total), whole and total >= 0)


def _marked(position: Position, computed: Value | ReturnWhy, typed: AnnualFigure | None) -> Line:
    line = _as_computed(position, computed)
    if typed is None:
        return line
    return replace(
        line,
        mark=ReturnMark.ENTERED,
        value=typed.value,
        entered=typed.value,
        complete=True,
        entered_at=typed.entered_at,
    )


def _as_computed(position: Position, computed: Value | ReturnWhy) -> Line:
    """The line as the system reads it, before any value an admin typed."""
    if isinstance(computed, ReturnWhy):
        return Line(
            position=position,
            mark=ReturnMark.NOT_AVAILABLE,
            value=None,
            computed=None,
            entered=None,
            complete=False,
            why=computed,
            entered_at=None,
        )
    return Line(
        position=position,
        mark=ReturnMark.COMPUTED,
        value=computed.value,
        computed=computed.value,
        entered=None,
        complete=computed.complete,
        why=None,
        entered_at=None,
    )


def _figures(db: Session, year: int, now: datetime) -> tuple[dict[str, Value | ReturnWhy], frozenset[int]]:
    """Every figure a `Computed` position may name, for `year`, and the
    collections nobody has marked that they count (`Return.unmarked`)."""
    readings = analytics.readings(db, analytics.year_span(year), now, _READ)
    counts = analytics.year_counts(db, year, now)
    categories = dict(db.query(DbsCollection.collection_id, DbsCollection.category).all())
    hours = readings[StatisticsMetric.SCHEDULED_HOURS]
    loans = {(cell.collection_id, cell.format): cell.loans for cell in counts.loans}
    stock, shelved = _stock(db, year, categories)
    figures: dict[str, Value | ReturnWhy] = {
        "scheduled_hours": Value((hours.value + 30) // 60, hours.complete),
        "visits": _whole(readings[StatisticsMetric.VISITS]),
        "active_users": _whole(readings[StatisticsMetric.ACTIVE_BORROWERS]),
        "issues": Value(counts.issued, counts.whole),
        "renewals": Value(counts.renewed, counts.whole),
        "loans": Value(counts.issued + counts.renewed, counts.whole),
        "added": Value(counts.added, counts.whole),
        "left": Value(counts.left, counts.whole),
        **_money(db, year, now, readings[StatisticsMetric.FEES_SETTLED]),
        **_sorted(loans, categories, counts.whole, suffix="_loans"),
        **stock,
    }
    return figures, _unmarked(loans, categories) | _unmarked(shelved, categories)


def _whole(reading: analytics.Reading) -> Value:
    return Value(reading.value, reading.complete)


def _money(db: Session, year: int, now: datetime, settled: analytics.Reading) -> dict[str, Value | ReturnWhy]:
    """DBS 50 from what the year's copies cost, and the fees paid, in whole units of the currency."""
    code = fees.currency(db)
    if code is None:
        return {"spend": ReturnWhy.BY_HAND, "fee_income": ReturnWhy.BY_HAND}
    unit = 10 ** money.exponent(code)
    income = sum(minor for name, minor in settled.parts if name in _INCOME)
    return {
        "spend": Value(_in_units(analytics.year_spend(db, year, now), unit)),
        "fee_income": Value(_in_units(income, unit), settled.complete),
    }


def _in_units(minor: int, unit: int) -> int:
    """Minor units as whole ones, half up; a net refund reads 0, since a return files no negative."""
    return max(0, (minor + unit // 2) // unit)


def _stock(
    db: Session, year: int, categories: Mapping[int, DbsCategory | None]
) -> tuple[dict[str, Value | ReturnWhy], Mapping[tuple[int, str], int]]:
    """The stock lines at 31 December: the closed stacks, and the open shelves
    by kind; and the open shelves' copies by (collection, format), which the
    kinds were summed from.

    **A kind counts the open shelves only**: DBS 18 and 28 make 15, open
    access, and 15 and 17, closed stacks, make 13.
    """
    end = analytics.year_end(db, year)
    stock_names = ("closed_stacks", "non_print", *_KINDS, *_CATEGORIES)
    if not end.taken:
        return dict.fromkeys(stock_names, ReturnWhy.NO_YEAR_END), {}
    whole = not end.reconstructed
    closed = {key for (key,) in db.query(ClosedStack.location_key)}
    stacks = 0
    shelved: Counter[tuple[int, str]] = Counter()
    for cell in end.cells:
        if cell.location_key in closed:
            stacks += cell.copies
        else:
            shelved[cell.collection_id, cell.format] += cell.copies
    return {
        "closed_stacks": Value(stacks, whole),
        **_sorted(shelved, categories, whole, suffix=""),
    }, shelved


def _sorted(
    counted: Mapping[tuple[int, str], int],
    categories: Mapping[int, DbsCategory | None],
    whole: bool,
    *,
    suffix: str,
) -> dict[str, Value | ReturnWhy]:
    """Copies or loans by (collection, format), summed into the DBS kinds, each name ending `suffix`.

    **A print copy in a collection marked not for children** counts in print
    and in none of its categories: the mapping asks only whether a collection
    is for children (owner, Q345). The stored category keeps the other three
    for an edition that asks again.

    **A print copy in a collection nobody has marked leaves the children's
    figure partial** (owner, Q346): it may be a children's book, so the figure
    is a floor, and the return names the collection (`_unmarked`).
    """
    kinds: Counter[str] = Counter()
    for (collection_id, kind), count in counted.items():
        named = _NON_PRINT.get(kind, "print")
        kinds[named] += count
        if named == "print":
            kinds[categories.get(collection_id) or ""] += count
    found: dict[str, Value | ReturnWhy] = {f"{kind}{suffix}": Value(kinds[kind], whole) for kind in _KINDS}
    found[f"non_print{suffix}"] = Value(sum(kinds[kind] for kind in _NON_PRINT.values()), whole)
    found.update({f"{category}{suffix}": Value(kinds[category], whole) for category in _CATEGORIES})
    children = DbsCategory.CHILDREN.value
    found[f"{children}{suffix}"] = Value(kinds[children], whole and not _unmarked(counted, categories))
    return found


def _unmarked(
    counted: Mapping[tuple[int, str], int], categories: Mapping[int, DbsCategory | None]
) -> frozenset[int]:
    """The collections holding print in `counted` that nobody has marked children's or not.

    A collection marked under any category, or under none, is an answer. Copies
    filed in no collection (`snapshots.NONE_ID`) have none to mark, so they
    count as not for children and leave nothing partial.
    """
    return frozenset(
        collection_id
        for (collection_id, kind), count in counted.items()
        if count
        and kind not in _NON_PRINT
        and collection_id != snapshots.NONE_ID
        and collection_id not in categories
    )


# ── Publishing (ticket 930) ───────────────────────────────────────────────────

#: The lines "the library in numbers" publishes (owner, Q225 B): the ISO 2789
#: core sheet, by key. **Written out, not derived from `_ISO_2789`**: a line a
#: later edition adds to that sheet, such as an expenditure, reaches the public
#: only by an edit here. Refused at import unless each is on the sheet.
PUBLISHED: Final = (
    "loans",
    "renewals",
    "active_users",
    "visits",
    "in_house_use",
    "additions",
    "withdrawals",
    "stock",
)

#: The published lines counted from patron data (`analytics.Privacy.PATRON`).
#: Below `analytics.SMALLEST_GROUP` each reads "fewer than" it, through
#: `analytics.suppress` (owner, Q5): "1 active user, 12 loans" names a person.
_FROM_PATRONS: Final = frozenset({"active_users"})

_OFF_THE_SHEET: Final = (set(PUBLISHED) - {position.key for position in _ISO_2789}) | (
    _FROM_PATRONS - set(PUBLISHED)
)
if _OFF_THE_SHEET:
    raise RuntimeError(
        f"Published lines off the ISO 2789 sheet, or from patrons and not published: {sorted(_OFF_THE_SHEET)}"
    )


@dataclass(frozen=True)
class Published:
    """One published line of a closed year: its key, what the return files, and whether it is whole.

    `fewer_than` is set where the line counts patrons and too few to show:
    `value` is then 0 and means nothing.
    """

    key: str
    value: int
    complete: bool
    fewer_than: int | None = None


def closed_years(db: Session, now: datetime) -> tuple[int, ...]:
    """The years whose return the public may read, newest first: every ended year
    from the first one anything counted, by the tallies or by an admin's hand.

    **Never the year in progress**, whose return is a draft (`Return.ended`).
    """
    first = [analytics.today(db, began).year] if (began := tallies.epoch(db)) else []
    typed = db.query(func.min(AnnualFigure.year)).scalar()
    if typed is not None:
        first.append(typed)
    if not first:
        return ()
    return tuple(range(analytics.today(db, now).year - 1, min(first) - 1, -1))


#: How long a closed year's published lines are served before `read` runs again.
#: **Without it every anonymous request is a whole `read`**, bounded only by a
#: limiter per address, which many addresses multiply. **A lifetime, not an
#: invalidation key**: an ended year still moves when an admin types a figure or
#: a visit month, when the year end snapshot is taken late, or when the epoch or
#: the zone changes, and a staff screen, not this page, is where it is checked.
_KEPT_FOR: Final = timedelta(seconds=300)

#: Each closed year's published lines, by year, with when they were read.
_kept: dict[int, tuple[datetime, tuple[Published, ...]]] = {}


def published(db: Session, year: int, now: datetime) -> tuple[Published, ...] | None:
    """`PUBLISHED`'s lines of `year`'s return, in its order, leaving out a line
    with no value; None for a year `closed_years` does not name. A line from
    patron data `analytics.suppress` hides is sent as `fewer_than`.

    Kept for `_KEPT_FOR` after `closed_years` is asked, so the year in progress
    still answers None at once.
    """
    if year not in closed_years(db, now):
        return None
    kept = _kept.get(year)
    if kept is not None and kept[0] <= now < kept[0] + _KEPT_FOR:
        return kept[1]
    lines = _published(db, year, now)
    _kept[year] = (now, lines)
    return lines


def forget_published() -> None:
    """Drop every kept year: the tests empty the database under it."""
    _kept.clear()


def _published(db: Session, year: int, now: datetime) -> tuple[Published, ...]:
    filed = {
        line.position.key: (line.value, line.complete)
        for line in read(db, year, now).lines
        if line.position.sheet is ReturnSheet.ISO
        and line.position.key in PUBLISHED
        and line.value is not None
    }
    hidden = analytics.suppress({key: value for key, (value, _) in filed.items() if key in _FROM_PATRONS})
    return tuple(
        Published(key, 0, complete, analytics.SMALLEST_GROUP)
        if key in hidden
        else Published(key, value, complete)
        for key, (value, complete) in filed.items()
        # A partial count is a floor, so "fewer than" it would be false for a
        # year that had more: a hidden one is left out, as a line with no value is.
        if complete or key not in hidden
    )


# ── Writing ───────────────────────────────────────────────────────────────────


class NotEnterable(LookupError):
    """A key that is no position of the year's edition of either return, or a line repeating another."""


class OutOfRange(ValueError):
    """A value its line cannot hold: a yes or no line takes only 1 or 0."""


def enter(db: Session, year: int, key: str, value: int, admin_id: int, now: datetime) -> None:
    """Set one line's value for `year`, over the computed one where there is one."""
    if _enterable(year, key).unit is ReturnUnit.YES_NO and value > 1:
        raise OutOfRange(value)
    row = db.get(AnnualFigure, (year, key))
    if row is None:
        try:
            with db.begin_nested():
                db.add(
                    AnnualFigure(year=year, key=key, value=value, entered_at=now, entered_by_user_id=admin_id)
                )
                db.flush()
        except IntegrityError:
            # Another admin entered the line between the read and the insert: theirs is replaced.
            row = db.get(AnnualFigure, (year, key))
    if row is not None:
        row.value, row.entered_at, row.entered_by_user_id = value, now, admin_id
    log_on_commit(
        db,
        logger,
        "Entered a yearly return figure",
        "return.figure_entered",
        year=year,
        key=key,
        admin_id=admin_id,
    )


def forget(db: Session, year: int, key: str, admin_id: int) -> None:
    """Remove one line's entered value, so the computed one stands again. None entered is no change."""
    _enterable(year, key)
    db.execute(delete(AnnualFigure).where(AnnualFigure.year == year, AnnualFigure.key == key))
    log_on_commit(
        db,
        logger,
        "Removed a yearly return figure",
        "return.figure_removed",
        year=year,
        key=key,
        admin_id=admin_id,
    )


def _enterable(year: int, key: str) -> Position:
    position = edition(year).by_key.get(key)
    if position is None or not position.enterable:
        raise NotEnterable(key)
    return position


# ── The mappings (owner, Q220 A) ──────────────────────────────────────────────


@dataclass(frozen=True)
class MappedCollection:
    """A collection, the DBS print category it is mapped to or None, and whether anybody has marked it.

    `marked` tells "not for children" (None, marked) from never asked (None, not
    marked), which the return reads as partial (owner, Q346).
    """

    id: int
    name: str
    category: DbsCategory | None
    marked: bool


@dataclass(frozen=True)
class Place:
    """A folded shelf location, the owned copies on it now, and whether it is closed stacks."""

    key: str
    copies: int
    closed: bool


@dataclass(frozen=True)
class Mappings:
    """What the return sorts the stock by."""

    collections: tuple[MappedCollection, ...]
    places: tuple[Place, ...]


def mappings(db: Session, admin_id: int) -> Mappings:
    """Every collection the admin may be told of with its category, and every
    location the library's copies stand at now.

    **The collections through `Shelving`**, as every reader naming one asks:
    a shelf holding only another member's private copies is named to nobody,
    an admin included, and holds no library stock to map anyway.

    A location marked closed that no copy stands at any more is listed too,
    with no copies, so it can be unmarked.
    """
    categories = dict(db.query(DbsCollection.collection_id, DbsCollection.category).all())
    collections = tuple(
        MappedCollection(shelf.id, shelf.name, categories.get(shelf.id), shelf.id in categories)
        for shelf in Shelving.seen_by(db, admin_id).listable()
    )
    standing: Counter[str] = Counter()
    # Owned copies only, as the stock lines count them (`analytics.year_end`): a lost
    # or withdrawn copy on a location would make the page disagree with the return.
    owned = Shelf.of_the_library(db).where(Book.ownership == OwnershipStatus.OWNED)
    rows = owned.select(Book.location, func.count(Book.id)).group_by(Book.location).all()
    for location, copies in rows:
        standing[snapshots.location_key(location)] += copies
    closed = {key for (key,) in db.query(ClosedStack.location_key)}
    keys = sorted((set(standing) | closed) - {""})
    return Mappings(collections, tuple(Place(key, standing[key], key in closed) for key in keys))


def map_collection(db: Session, collection_id: int, category: DbsCategory | None, admin_id: int) -> None:
    """Map one collection to a DBS print category, or mark it under none: not for children.

    **None still writes a row**, since no row is a collection nobody has marked
    (`models.DbsCollection`).

    Raises `LookupError` for no such collection and for one `Shelving` does not
    tell this admin of, alike, so the answer confirms nothing `mappings` withholds.
    """
    if Shelving.seen_by(db, admin_id).resolve(collection_id) is None:
        raise LookupError(collection_id)
    db.execute(delete(DbsCollection).where(DbsCollection.collection_id == collection_id))
    _insert_once(db, DbsCollection(collection_id=collection_id, category=category))
    log_on_commit(
        db,
        logger,
        "Mapped a collection for the yearly return",
        "return.collection_mapped",
        collection_id=collection_id,
        category=category,
        admin_id=admin_id,
    )


def mark_closed(db: Session, location: str, closed: bool, admin_id: int) -> str:
    """Mark a location closed stacks, or open access again; its folded key.

    Raises `ValueError` for a location that folds to nothing.
    """
    key = snapshots.location_key(location)
    if not key:
        raise ValueError("A location is named.")
    db.execute(delete(ClosedStack).where(ClosedStack.location_key == key))
    if closed:
        _insert_once(db, ClosedStack(location_key=key))
    log_on_commit(
        db,
        logger,
        "Marked a location for the yearly return",
        "return.location_marked",
        closed=closed,
        admin_id=admin_id,
    )
    return key


def _insert_once(db: Session, row: DbsCollection | ClosedStack) -> None:
    """Insert a mapping row the caller just deleted, inside a savepoint.

    Two admins mapping one key at once each delete, then each insert; the
    second insert meets the first's row, which says the same or the newer
    thing, so it is dropped rather than answered with a 500.
    """
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError:
        logger.debug("A mapping row was written by another request first; kept theirs")
