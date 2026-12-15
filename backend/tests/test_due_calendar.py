"""Tests for due_calendar.py: the iCalendar document a patron's calendar app subscribes to."""

from datetime import date, datetime

import due_calendar
from due_calendar import Due

STAMP = datetime(2026, 12, 14, 9, 30, 5)


def _unfolded(document: str) -> list[str]:
    """The content lines as RFC 5545 section 3.1 unfolds them."""
    return document.replace("\r\n ", "").split("\r\n")[:-1]


def _one(summary: str, on: date = date(2026, 12, 20)) -> str:
    return due_calendar.document([Due(uid="loan-7@endpaper", on=on, summary=summary)], name="", stamp=STAMP)


class TestTheDocument:
    def test_an_event_lasts_its_whole_due_day_across_a_month_end(self):
        lines = _unfolded(_one("Dune", on=date(2027, 1, 31)))

        assert "DTSTART;VALUE=DATE:20270131" in lines
        assert "DTEND;VALUE=DATE:20270201" in lines
        assert "DTSTAMP:20261214T093005Z" in lines

    def test_every_line_ends_in_a_carriage_return_and_a_line_feed(self):
        document = _one("Dune")

        assert document.endswith("END:VCALENDAR\r\n")
        assert "\n" not in document.replace("\r\n", "")

    def test_a_comma_a_semicolon_a_backslash_and_a_line_break_are_escaped(self):
        lines = _unfolded(_one("Salt, Fat; Acid\\Heat\nvol. 2"))

        assert "SUMMARY:Salt\\, Fat\\; Acid\\\\Heat\\nvol. 2" in lines

    def test_a_long_line_is_folded_within_75_octets_and_unfolds_to_itself(self):
        summary = "Die Blechtrommel: fällig am 20. Dezember 2026 " * 3 + "ü" * 40
        document = _one(summary)

        physical = document.split("\r\n")[:-1]
        assert max(len(line.encode()) for line in physical) <= 75
        assert f"SUMMARY:{summary}" in _unfolded(document)

    def test_the_library_names_the_calendar_and_no_name_leaves_it_unnamed(self):
        named = due_calendar.document([], name="Bücherei Lindengasse", stamp=STAMP)

        assert "X-WR-CALNAME:Bücherei Lindengasse" in _unfolded(named)
        assert not any(line.startswith("X-WR-CALNAME") for line in _unfolded(_one("Dune")))
