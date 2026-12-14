"""The library's name, its opening hours and its time zone: what an admin
writes, and what anybody reads while library mode is on.

**No time zone on the public read.** A time is a wall clock reading and a date
a calendar day, and the terminal that shows them picks today by its own clock:
it stands in the building, so its local date is the library's. **The server
has no such clock, so the admin's save always carries the zone the hours are
read in** (owner, Q239 of ticket 848): a fee's late days, a due date moved off
a closed day and a reading room loan's closing all read it (`fees.zone`).

**Which days are closed is `OpeningHours.closed_on`, the one copy of that
rule**, over `spans_on`: an overdue fee skips them (`fees`), a due date landing
on one moves to the next open day (`circulation.due_at`), and a month's
scheduled hours are summed from them (`snapshots`).
"""

from collections.abc import Iterator
from contextlib import suppress
from datetime import date, datetime, timedelta
from itertools import pairwise
from typing import Annotated, Any, Final, Self
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AfterValidator, BaseModel, Field, model_validator

from enums import Conformance
from schemas.common import (
    lines_without_invisible_characters,
    one_line_without_any_control_character,
    one_line_without_invisible_characters,
)

#: The longest name a library may give itself.
LIBRARY_NAME_MAX: Final = 80

#: Spans in one day: a morning and an afternoon (owner, Q54).
SPANS_A_DAY_MAX: Final = 2

#: Dated exceptions kept at once: a few dozen holidays and closures a year, for
#: the year ahead and the `EXCEPTIONS_KEPT_DAYS` behind it.
EXCEPTIONS_MAX: Final = 120

#: How long a past exception is kept, in days. **A year and a little**, because
#: an overdue fee skips the days the library was closed
#: (`OpeningHours.closed_on`), and a loan late across last month's holiday must
#: still find it. Older ones are dropped on each write and left out of each read
#: (`OpeningHours.kept_from`).
EXCEPTIONS_KEPT_DAYS: Final = 400

#: Closures kept at once, each a run of days once or every year: the summer
#: break, the week between the years, the public holidays that fall on a date.
CLOSURES_MAX: Final = 60

#: The most days one closure spans, its first and last both counted: a year,
#: so a read of the days it closes stays bounded.
CLOSURE_DAYS_MAX: Final = 366

#: A wall clock time on the 24 hour clock, always two digits each side, so that
#: comparing two as strings compares them as times. `24:00` is not one: no span
#: runs over midnight, so a library open until midnight closes at `23:59`.
WallClock = Annotated[str, Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")]


def _library_name(value: str) -> str:
    """One line; empty is allowed and hides the line that would show it."""
    return one_line_without_invisible_characters(value)


class OpeningSpan(BaseModel):
    """One stretch of a day the library is open."""

    opens: WallClock
    closes: WallClock

    @model_validator(mode="after")
    def _closes_after_it_opens(self) -> Self:
        if self.closes <= self.opens:
            raise ValueError("A span closes after it opens, on the same day.")
        return self

    @property
    def minutes(self) -> int:
        """How long the span is open. Both ends are `HH:MM` on one day (`WallClock`)."""
        opens, closes = (int(clock[:2]) * 60 + int(clock[3:]) for clock in (self.opens, self.closes))
        return closes - opens


def _clock(wall_clock: str) -> timedelta:
    """A `WallClock` as the time since midnight."""
    return timedelta(hours=int(wall_clock[:2]), minutes=int(wall_clock[3:]))


def _overlap(start: datetime, end: datetime, midnight: datetime, span: OpeningSpan) -> int:
    """The whole seconds `span`, on the day starting at `midnight`, lies between `start` and `end`."""
    since = max(start, midnight + _clock(span.opens))
    until = min(end, midnight + _clock(span.closes))
    return max(0, int((until - since).total_seconds()))


def _in_order(spans: list[OpeningSpan]) -> list[OpeningSpan]:
    """Sorted, and refused where two overlap, so a reader may print them as
    they come."""
    ordered = sorted(spans, key=lambda span: span.opens)
    for earlier, later in pairwise(ordered):
        if later.opens < earlier.closes:
            raise ValueError("Two spans of one day overlap.")
    return ordered


#: One day's spans; empty means closed that day.
DayHours = Annotated[list[OpeningSpan], Field(max_length=SPANS_A_DAY_MAX), AfterValidator(_in_order)]


class WeeklyHours(BaseModel):
    """The usual week. A day left out is closed."""

    mon: DayHours = []
    tue: DayHours = []
    wed: DayHours = []
    thu: DayHours = []
    fri: DayHours = []
    sat: DayHours = []
    sun: DayHours = []


class DatedHours(BaseModel):
    """One day that differs from the usual week: a holiday, a closure, a
    shortened day. Empty `spans` means closed."""

    on: date
    spans: DayHours = []


class Closure(BaseModel):
    """Days the library is closed, `first` to `last` inclusive: once, or
    where `yearly` on the same dates every year from `first`'s year on. No
    `last` is the one day. A yearly closure may run over New Year, Christmas
    to Epiphany. **One from 29 February closes only in a leap year**, since
    other years have no such day to start on."""

    first: date
    last: date | None = None
    yearly: bool = False

    @model_validator(mode="after")
    def _a_run_of_days(self) -> Self:
        if not 0 <= (self.end - self.first).days < CLOSURE_DAYS_MAX:
            raise ValueError(f"A closure ends on or after its first day, within {CLOSURE_DAYS_MAX} days.")
        return self

    @property
    def end(self) -> date:
        """The last day of the closure's first turn."""
        return self.first if self.last is None else self.last

    def closes(self, day: date) -> bool:
        """Whether this closure closes `day`. At most two turns are read, so a
        reader looping it per day (`OpeningHours.closed_on`) stays cheap."""
        return any(first <= day <= last for first, last in self._turns(day.year - 1, day.year))

    def days_within(self, start: date, end: date) -> Iterator[date]:
        """Each day from `start` to `end` inclusive this closure closes."""
        for first, last in self._turns(start.year - 1, end.year):
            since, until = max(first, start), min(last, end)
            yield from (since + timedelta(days=n) for n in range((until - since).days + 1))

    def _turns(self, low: int, high: int) -> Iterator[tuple[date, date]]:
        """The first and last day of each turn starting in a year from `low`
        to `high`; the one turn where the closure does not repeat. A turn from
        the year before `start`'s is asked for because it may run over New
        Year.

        **A turn ends on `last`'s date moved by the same years, never on
        `first` plus the first turn's length**: a run over the end of February
        is a day longer in a leap year, and counting days would shift its last
        day in every other year. A last day of 29 February ends on 28 February
        where the year has none."""
        if not self.yearly:
            yield self.first, self.end
            return
        over = self.end.year - self.first.year
        for year in range(max(low, self.first.year), high + 1):
            with suppress(ValueError):
                yield self.first.replace(year=year), _same_date_in(self.end, year + over)


def _same_date_in(day: date, year: int) -> date:
    """`day`'s month and day in `year`, 28 February for 29 February where
    `year` is not a leap year. ValueError past `date.max`'s year."""
    try:
        return day.replace(year=year)
    except ValueError:
        return date(year, 2, 28)


class OpeningHours(BaseModel):
    """The weekly table, the days that differ from it (owner, Q54) and the
    closures over a run of days or every year (ticket 889).

    **A dated exception outranks a closure, which outranks the week**, so one
    dated day may open inside a closure: a day's own entry is the most
    specific thing said about it, as in Koha's calendar."""

    week: WeeklyHours
    exceptions: Annotated[list[DatedHours], Field(max_length=EXCEPTIONS_MAX)] = []
    closures: Annotated[list[Closure], Field(max_length=CLOSURES_MAX)] = []

    @model_validator(mode="after")
    def _one_exception_a_day(self) -> Self:
        days = [exception.on for exception in self.exceptions]
        if len(set(days)) != len(days):
            raise ValueError("A day has two exceptions.")
        return self

    @classmethod
    def stored(cls, raw: dict[str, Any]) -> OpeningHours | None:
        """The hours a settings row holds, or None where none were entered or
        the row no longer passes the schema: the degrade rule
        `settings_store.get_json` gives, so a row a restore or a hand edit
        broke hides the line, or charges every late day, rather than raising."""
        if not raw:
            return None
        try:
            return cls.model_validate(raw)
        except ValueError:
            return None

    def kept_from(self, today: date) -> OpeningHours:
        """These hours less every exception dated, and every closure that
        does not repeat ending, more than `EXCEPTIONS_KEPT_DAYS` before
        `today`, the exceptions in date order."""
        cutoff = today - timedelta(days=EXCEPTIONS_KEPT_DAYS)
        kept = sorted((each for each in self.exceptions if each.on >= cutoff), key=lambda each: each.on)
        closures = [each for each in self.closures if each.yearly or each.end >= cutoff]
        return OpeningHours(week=self.week, exceptions=kept, closures=closures)

    def spans_on(self, day: date) -> list[OpeningSpan]:
        """When the library is open on `day`: a dated exception's spans, or
        else none where a closure closes it, or else its weekday's. Empty
        means closed."""
        dated = next((each.spans for each in self.exceptions if each.on == day), None)
        if dated is not None:
            return dated
        if any(each.closes(day) for each in self.closures):
            return []
        week = self.week
        return (week.mon, week.tue, week.wed, week.thu, week.fri, week.sat, week.sun)[day.weekday()]

    def closed_on(self, day: date) -> bool:
        """Whether the library is closed on `day`: a dated exception with no
        span, or else a closure, or else a weekday with none."""
        return not self.spans_on(day)

    def open_at(self, wall_clock: datetime) -> bool:
        """Whether the library is open at `wall_clock`, a reading of the clock
        where the library is: inside a span of its day, open at the minute it
        opens and closed at the minute it closes. The caller reads the moment
        in the library's zone (`printing.open_at`)."""
        clock = wall_clock.strftime("%H:%M")
        return any(span.opens <= clock < span.closes for span in self.spans_on(wall_clock.date()))

    def open_seconds(self, start: datetime, end: datetime) -> list[tuple[date, int]]:
        """Each day the library was open between `start` and `end`, naive
        readings of its own clock, with the seconds of it inside its spans.
        What a device away from `start` to `end` missed of opening hours (DEV6).

        Read on the wall clock, so a night the clocks change counts its spans
        as written. A day with no open second is left out."""
        found: list[tuple[date, int]] = []
        day = start.date()
        while day <= end.date():
            midnight = datetime.combine(day, datetime.min.time())
            seconds = sum(_overlap(start, end, midnight, span) for span in self.spans_on(day))
            if seconds:
                found.append((day, seconds))
            day += timedelta(days=1)
        return found

    def closed_apart_from_the_week(self, today: date) -> set[date]:
        """The days from `today` on that a dated exception or a closure
        closes: what a due date computed before they were entered may land on
        (`circulation.closed_days_due`). A yearly closure's days are read
        through the `CLOSURE_DAYS_MAX` ahead, since a loan is rarely due
        further out, and a day a dated exception opens is not one.

        **Every day a closure yields is closed unless a dated exception opens
        it**, so only that is asked, not `closed_on`: at the bounds that is
        `CLOSURES_MAX` times `CLOSURE_DAYS_MAX` days, on every editor read."""
        dated = {each.on for each in self.exceptions if each.on >= today and not each.spans}
        opened = {each.on for each in self.exceptions if each.spans}
        ahead = today + timedelta(days=CLOSURE_DAYS_MAX)
        closed = {
            day
            for each in self.closures
            for day in each.days_within(today, ahead if each.yearly else each.end)
            if day not in opened
        }
        return dated | closed

    def closing_on(self, day: date) -> str | None:
        """The wall clock time the library last closes on `day`, or None
        where it is closed that day. What a reading room loan is due by
        (`circulation.reading_room_due`)."""
        spans = self.spans_on(day)
        return spans[-1].closes if spans else None


class LibraryProfile(BaseModel):
    """What the library says about itself. An empty name and absent hours each
    hide the line that would show them."""

    name: Annotated[str, Field(max_length=LIBRARY_NAME_MAX), AfterValidator(_library_name)] = ""
    opening_hours: OpeningHours | None = None


#: The longest IANA zone name accepted. The longest in the database is about
#: thirty characters; a longer one is a paste.
ZONE_NAME_MAX: Final = 64


def zone_named(name: str) -> ZoneInfo | None:
    """The zone `name` names, or None where it is empty or no zone this image
    holds. `zoneinfo` refuses a path such as `../etc` itself, as a ValueError."""
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError, ValueError:
        return None


def _a_zone(name: str) -> str:
    if zone_named(name) is None:
        raise ValueError("Not a time zone this server knows.")
    return name


#: A zone this server holds, by its IANA name.
ZoneName = Annotated[str, Field(max_length=ZONE_NAME_MAX), AfterValidator(_a_zone)]


class LibraryProfileIn(LibraryProfile):
    """The profile as the admin saves it: **always with the zone its hours are
    read in**, so no install stores hours it cannot read (owner, Q239 of
    ticket 848). The editor offers the stored zone, else the server's."""

    time_zone: ZoneName


class LibraryEditorOut(LibraryProfile):
    """The profile as the admin's editor reads it: the public profile, its
    zone, and the closed days ahead it offers to move loans off.

    **Never the public read's model**: which days still have a loan due says
    something about who borrows, so only the admin's routes answer it."""

    #: The zone stored, else the server's, which the editor offers to save
    #: (`fees.server_zone`).
    time_zone: str

    #: The days from today on closed by a dated exception or a closure that a
    #: loan out is still due on, the earliest first, at most `EXCEPTIONS_MAX`
    #: (`circulation.closed_days_due`). **Empty with no library time zone
    #: chosen**, since no due date moves without one.
    closed_days_due: Annotated[list[date], Field(max_length=EXCEPTIONS_MAX)] = []


#: The longest text one legal page may hold. A privacy notice runs to a few
#: thousand words; this is room for several times that, and a bound on what a
#: stranger's read may cost.
LEGAL_TEXT_MAX: Final = 50_000

#: The longest link to a page the library hosts elsewhere.
LEGAL_LINK_MAX: Final = 2_000

#: The longest postal address: a handful of lines.
ADDRESS_MAX: Final = 500


def _web_link(value: str) -> str:
    """Empty, or an absolute http(s) URL. Anything else is refused rather than
    guessed at: the link is drawn as an anchor on public pages, and a
    `javascript:` one would run in a stranger's browser."""
    link = one_line_without_any_control_character(value)
    if not link:
        return ""
    parsed = urlparse(link)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or " " in link:
        raise ValueError("A link starts with http:// or https://.")
    return link


#: A page's text: markdown or plain, stored as written. The client draws it as
#: text, never as HTML (`frontend/src/lib/legalText.ts`).
PageText = Annotated[
    str, Field(max_length=LEGAL_TEXT_MAX), AfterValidator(lines_without_invisible_characters)
]
WebLink = Annotated[str, Field(max_length=LEGAL_LINK_MAX), AfterValidator(_web_link)]


class LegalPage(BaseModel):
    """One legal page: its text, a link to where the library hosts it
    instead, or both. With both, the link wins, since a library that hosts it
    elsewhere keeps that copy current. Neither hides the page."""

    text: PageText = ""
    link: WebLink = ""


class AccessibilityStatement(LegalPage):
    """The accessibility statement, which must state its conformance status
    (owner, Q232). None until an admin chooses one."""

    conformance: Conformance | None = None


class LegalPages(BaseModel):
    """The library's legal pages and its postal address (ticket 872)."""

    address: Annotated[
        str, Field(max_length=ADDRESS_MAX), AfterValidator(lines_without_invisible_characters)
    ] = ""
    imprint: LegalPage = Field(default_factory=LegalPage)
    privacy: LegalPage = Field(default_factory=LegalPage)
    accessibility: AccessibilityStatement = Field(default_factory=AccessibilityStatement)

    @classmethod
    def stored(cls, raw: dict[str, Any]) -> LegalPages:
        """The pages a settings row holds, or none where the row no longer
        passes the schema: the degrade rule `OpeningHours.stored` gives, so a
        row a restore broke hides the links rather than raising on a public
        read."""
        try:
            return cls.model_validate(raw)
        except ValueError:
            return cls()
