"""What a table of opening hours may hold, which exceptions a write keeps,
which days it closes, and what a legal page may hold."""

from datetime import date, datetime, timedelta

import pytest
from pydantic import ValidationError

from schemas.library import (
    CLOSURE_DAYS_MAX,
    CLOSURES_MAX,
    EXCEPTIONS_KEPT_DAYS,
    EXCEPTIONS_MAX,
    LEGAL_TEXT_MAX,
    LIBRARY_NAME_MAX,
    Closure,
    DatedHours,
    LegalPage,
    LegalPages,
    LibraryProfile,
    OpeningHours,
    WeeklyHours,
)


def span(opens, closes):
    return {"opens": opens, "closes": closes}


def week(**days):
    return {"week": days}


class TestADayIsRefused:
    @pytest.mark.parametrize(
        "spans",
        [
            pytest.param([span("13:00", "09:00")], id="closing before it opens"),
            pytest.param([span("09:00", "09:00")], id="closing as it opens"),
            pytest.param([span("22:00", "02:00")], id="running over midnight"),
            pytest.param([span("22:00", "24:00")], id="closing at 24:00"),
            pytest.param([span("9:00", "12:00")], id="an hour of one digit"),
            pytest.param([span("09:00", "12:00"), span("11:00", "14:00")], id="two spans overlapping"),
            pytest.param(
                [span("08:00", "09:00"), span("10:00", "11:00"), span("12:00", "13:00")], id="a third span"
            ),
        ],
    )
    def test_when_its_spans_cannot_be_a_day(self, spans):
        with pytest.raises(ValidationError):
            OpeningHours.model_validate(week(mon=spans))


class TestADayIsAccepted:
    def test_two_spans_given_out_of_order_come_back_in_order(self):
        hours = OpeningHours.model_validate(week(tue=[span("14:00", "18:00"), span("09:00", "13:00")]))
        assert [each.opens for each in hours.week.tue] == ["09:00", "14:00"]

    def test_one_span_may_close_as_the_next_opens(self):
        OpeningHours.model_validate(week(mon=[span("09:00", "13:00"), span("13:00", "18:00")]))


class TestTheExceptions:
    def test_one_past_the_ceiling_is_refused(self):
        start = date(2030, 1, 1)
        days = [{"on": (start + timedelta(days=n)).isoformat()} for n in range(EXCEPTIONS_MAX + 1)]
        with pytest.raises(ValidationError):
            OpeningHours.model_validate({"week": {}, "exceptions": days})

    def test_two_for_one_day_are_refused(self):
        with pytest.raises(ValidationError):
            OpeningHours.model_validate({"week": {}, "exceptions": [{"on": "2030-12-24"}] * 2})

    def test_a_write_keeps_the_last_four_hundred_days_onwards_in_date_order(self):
        today = date(2030, 6, 15)
        oldest_kept = today - timedelta(days=EXCEPTIONS_KEPT_DAYS)
        hours = OpeningHours.model_validate(
            {
                "week": {},
                "exceptions": [
                    {"on": "2030-12-24", "spans": [span("09:00", "12:00")]},
                    {"on": (oldest_kept - timedelta(days=1)).isoformat()},
                    {"on": oldest_kept.isoformat()},
                ],
            }
        )

        kept = hours.kept_from(today)

        assert [each.on for each in kept.exceptions] == [oldest_kept, date(2030, 12, 24)]


class TestTheName:
    def test_one_past_the_bound_is_refused(self):
        with pytest.raises(ValidationError):
            LibraryProfile(name="x" * (LIBRARY_NAME_MAX + 1))

    def test_the_bound_itself_is_accepted(self):
        assert LibraryProfile(name="x" * LIBRARY_NAME_MAX).name == "x" * LIBRARY_NAME_MAX

    def test_it_is_folded_to_one_line_without_control_characters(self):
        assert LibraryProfile(name="Stadt\nbiblio\x00thek").name == "Stadt bibliothek"


OPEN = [{"opens": "09:00", "closes": "18:00"}]


class TestClosedOn:
    def test_a_weekday_with_no_span_is_closed(self):
        hours = OpeningHours(week=WeeklyHours(mon=OPEN))
        assert not hours.closed_on(date(2026, 3, 2))
        assert hours.closed_on(date(2026, 3, 3))

    def test_a_dated_exception_outranks_the_week_both_ways(self):
        hours = OpeningHours(
            week=WeeklyHours(mon=OPEN),
            exceptions=[DatedHours(on=date(2026, 3, 2)), DatedHours(on=date(2026, 3, 3), spans=OPEN)],
        )
        assert hours.closed_on(date(2026, 3, 2))
        assert not hours.closed_on(date(2026, 3, 3))


def closure(first: str, last: str | None = None, *, yearly: bool = False) -> Closure:
    return Closure(first=date.fromisoformat(first), last=last and date.fromisoformat(last), yearly=yearly)


CHRISTMAS = closure("2026-12-24", "2027-01-06", yearly=True)
WORKING_WEEK = WeeklyHours(mon=OPEN, tue=OPEN, wed=OPEN, thu=OPEN, fri=OPEN)


class TestAClosure:
    def test_one_over_a_run_of_days_closes_each_of_them_and_neither_side(self):
        march = closure("2026-03-03", "2026-03-09")
        hours = OpeningHours(week=WeeklyHours(mon=OPEN, tue=OPEN), closures=[march])
        assert hours.closed_on(date(2026, 3, 3))
        assert hours.closed_on(date(2026, 3, 9))
        assert not hours.closed_on(date(2026, 3, 2))
        assert not hours.closed_on(date(2026, 3, 10))

    def test_a_yearly_one_over_new_year_closes_its_dates_in_a_later_year(self):
        hours = OpeningHours(week=WORKING_WEEK, closures=[CHRISTMAS])
        assert hours.closed_on(date(2030, 1, 3))
        assert hours.closed_on(date(2030, 12, 24))
        assert not hours.closed_on(date(2030, 1, 7))
        assert not hours.closed_on(date(2030, 12, 23))

    def test_a_yearly_one_does_not_close_a_year_before_its_first(self):
        assert not CHRISTMAS.closes(date(2026, 1, 2))

    def test_a_yearly_one_from_the_twenty_ninth_of_february_closes_only_in_a_leap_year(self):
        leap = closure("2028-02-29", yearly=True)
        assert leap.closes(date(2032, 2, 29))
        assert not any(leap.closes(day) for day in (date(2029, 2, 28), date(2029, 3, 1)))

    def test_a_yearly_one_over_the_end_of_february_entered_in_a_leap_year_ends_on_its_date(self):
        spring = closure("2024-02-20", "2024-03-05", yearly=True)
        assert spring.closes(date(2025, 3, 5))
        assert not spring.closes(date(2025, 3, 6))

    def test_a_yearly_one_over_the_end_of_february_ends_on_its_date_in_a_leap_year(self):
        winter = closure("2025-12-01", "2026-03-01", yearly=True)
        assert winter.closes(date(2028, 3, 1))
        assert not winter.closes(date(2028, 3, 2))

    def test_a_yearly_one_ending_on_the_twenty_ninth_of_february_ends_on_the_twenty_eighth_otherwise(self):
        february = closure("2024-02-20", "2024-02-29", yearly=True)
        assert february.closes(date(2025, 2, 28))
        assert not february.closes(date(2025, 3, 1))
        assert february.closes(date(2028, 2, 29))

    def test_a_dated_exception_opens_a_day_inside_it(self):
        hours = OpeningHours(
            week=WeeklyHours(mon=OPEN),
            exceptions=[DatedHours(on=date(2026, 3, 9), spans=OPEN)],
            closures=[closure("2026-03-02", "2026-03-16")],
        )
        assert not hours.closed_on(date(2026, 3, 9))
        assert hours.closed_on(date(2026, 3, 16))

    @pytest.mark.parametrize(
        ("first", "last"),
        [
            pytest.param("2026-03-09", "2026-03-08", id="ending before it starts"),
            pytest.param("2026-01-01", "2027-01-02", id="spanning a day past the bound"),
        ],
    )
    def test_is_refused(self, first, last):
        with pytest.raises(ValidationError):
            OpeningHours.model_validate({"week": {}, "closures": [{"first": first, "last": last}]})

    def test_the_bound_itself_is_accepted(self):
        first = date(2026, 1, 1)
        last = first + timedelta(days=CLOSURE_DAYS_MAX - 1)
        assert Closure(first=first, last=last).end == last

    def test_more_than_the_most_closures_are_refused(self):
        first = date(2026, 1, 1)
        days = [{"first": (first + timedelta(days=n)).isoformat()} for n in range(CLOSURES_MAX + 1)]
        assert len(OpeningHours.model_validate({"week": {}, "closures": days[:-1]}).closures) == CLOSURES_MAX
        with pytest.raises(ValidationError):
            OpeningHours.model_validate({"week": {}, "closures": days})

    def test_a_write_drops_one_that_ended_past_the_kept_days_and_keeps_a_yearly_one(self):
        today = date(2030, 6, 15)
        cutoff = today - timedelta(days=EXCEPTIONS_KEPT_DAYS)
        old = closure((cutoff - timedelta(days=10)).isoformat(), (cutoff - timedelta(days=1)).isoformat())
        kept = closure(cutoff.isoformat())
        hours = OpeningHours(week=WeeklyHours(), closures=[old, kept, CHRISTMAS])
        assert hours.kept_from(today).closures == [kept, CHRISTMAS]


class TestTheDaysClosedApartFromTheWeek:
    def test_are_the_dated_and_closed_days_ahead_less_any_a_dated_exception_opens(self):
        hours = OpeningHours(
            week=WORKING_WEEK,
            exceptions=[
                DatedHours(on=date(2026, 12, 1)),
                DatedHours(on=date(2026, 12, 30), spans=OPEN),
                DatedHours(on=date(2026, 11, 30)),
            ],
            closures=[closure("2026-12-29", "2026-12-31"), closure("2026-11-20", "2026-12-02")],
        )
        assert hours.closed_apart_from_the_week(date(2026, 12, 1)) == {
            date(2026, 12, 1),
            date(2026, 12, 2),
            date(2026, 12, 29),
            date(2026, 12, 31),
        }

    def test_hold_a_yearly_closures_days_in_the_year_ahead(self):
        hours = OpeningHours(week=WORKING_WEEK, closures=[CHRISTMAS])
        closed = hours.closed_apart_from_the_week(date(2027, 1, 5))
        assert {date(2027, 1, 5), date(2027, 12, 24), date(2028, 1, 4)} <= closed
        assert date(2028, 12, 24) not in closed


class TestSpansOn:
    def test_a_dated_exceptions_spans_replace_the_weeks(self):
        short = [{"opens": "10:00", "closes": "12:00"}]
        dated = DatedHours(on=date(2026, 3, 2), spans=short)
        hours = OpeningHours(week=WeeklyHours(mon=OPEN), exceptions=[dated])
        spans = hours.spans_on(date(2026, 3, 2))
        assert [(span.opens, span.closes) for span in spans] == [("10:00", "12:00")]


class TestClosingOn:
    def test_it_is_the_last_span_closing_whatever_order_the_spans_came_in(self):
        afternoon, morning = {"opens": "14:00", "closes": "19:30"}, {"opens": "09:00", "closes": "12:00"}
        hours = OpeningHours(week=WeeklyHours(mon=[afternoon, morning]))
        assert hours.closing_on(date(2026, 3, 2)) == "19:30"

    def test_a_closed_day_has_none(self):
        assert OpeningHours(week=WeeklyHours(mon=OPEN)).closing_on(date(2026, 3, 3)) is None

    def test_a_dated_exception_outranks_the_week(self):
        short = [{"opens": "09:00", "closes": "13:00"}]
        hours = OpeningHours(
            week=WeeklyHours(mon=OPEN), exceptions=[DatedHours(on=date(2026, 3, 2), spans=short)]
        )
        assert hours.closing_on(date(2026, 3, 2)) == "13:00"


class TestOpenAt:
    def test_open_from_the_minute_it_opens_and_closed_from_the_minute_it_closes(self):
        hours = OpeningHours(week=WeeklyHours(mon=[span("09:00", "12:00"), span("14:00", "17:00")]))
        monday = datetime(2026, 3, 2)
        times = ((8, 59), (9, 0), (11, 59), (12, 0), (14, 0))
        moments = [monday.replace(hour=hour, minute=minute) for hour, minute in times]
        assert [hours.open_at(moment) for moment in moments] == [False, True, True, False, True]


class TestALegalPageLink:
    @pytest.mark.parametrize(
        "link",
        [
            pytest.param("javascript:alert(1)", id="script"),
            pytest.param("data:text/html,<b>x</b>", id="data"),
            pytest.param("www.example.org/impressum", id="no scheme"),
            pytest.param("https://", id="no host"),
            pytest.param("https://example.org/a page", id="a space"),
        ],
    )
    def test_anything_but_an_absolute_web_address_is_refused(self, link):
        with pytest.raises(ValidationError):
            LegalPage(link=link)

    def test_an_https_address_is_kept(self):
        assert LegalPage(link=" https://example.org/impressum ").link == "https://example.org/impressum"

    def test_an_empty_link_is_no_link(self):
        assert LegalPage(link="  ").link == ""


class TestALegalPageText:
    def test_its_lines_are_kept(self):
        assert LegalPage(text="# Impressum\n\nStadt").text == "# Impressum\n\nStadt"

    def test_a_text_past_the_bound_is_refused(self):
        with pytest.raises(ValidationError):
            LegalPage(text="x" * (LEGAL_TEXT_MAX + 1))


class TestStoredLegalPages:
    def test_an_empty_row_is_no_pages(self):
        assert LegalPages.stored({}) == LegalPages()

    def test_a_row_the_schema_no_longer_passes_is_no_pages(self):
        assert LegalPages.stored({"imprint": {"link": "javascript:x"}}) == LegalPages()

    def test_an_unknown_conformance_is_refused(self):
        with pytest.raises(ValidationError):
            LegalPages.model_validate({"accessibility": {"conformance": "mostly"}})
