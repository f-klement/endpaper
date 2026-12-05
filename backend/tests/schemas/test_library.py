"""What a table of opening hours may hold, which exceptions a write keeps,
which days it closes, and what a legal page may hold."""

from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from schemas.library import (
    EXCEPTIONS_KEPT_DAYS,
    EXCEPTIONS_MAX,
    LEGAL_TEXT_MAX,
    LIBRARY_NAME_MAX,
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
