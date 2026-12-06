"""Tests for backend/visits.py: visits typed in per day or month, and a door counter's file."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from typing import Any

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

import visits
from database import engine
from enums import VisitSource
from models import VISITS_A_DAY_MAX, User, VisitDay, VisitMonth

NOW = datetime(2026, 11, 30, 12, 0)
TODAY = NOW.date()


@pytest.fixture
def admin(db) -> User:
    user = User(username="admin", password_hash="x", is_admin=True)
    db.add(user)
    db.commit()
    return user


def _refusal(content: str) -> str:
    with pytest.raises(visits.VisitsRefused) as refused:
        visits.parse(content.encode(), TODAY)
    return str(refused.value)


class TestReadingACounterFile:
    def test_a_line_carries_a_day_and_its_count(self):
        assert visits.parse(b"2026-11-02,41\n2026-11-03,17\n", TODAY) == [
            visits.Counted(date(2026, 11, 2), 41),
            visits.Counted(date(2026, 11, 3), 17),
        ]

    def test_a_header_on_the_first_line_is_passed_over(self):
        assert visits.parse(b"day,visits\n2026-11-02,41\n", TODAY) == [visits.Counted(date(2026, 11, 2), 41)]

    def test_a_semicolon_a_tab_and_blank_lines_are_read(self):
        rows = visits.parse(b"\n2026-11-02;41\n\n2026-11-03\t17\n", TODAY)
        assert [row.visits for row in rows] == [41, 17]

    def test_a_byte_order_mark_is_passed_over(self):
        assert visits.parse("﻿2026-11-02,41".encode(), TODAY)[0].visits == 41

    def test_a_line_after_the_first_that_is_not_a_day_is_refused_by_its_number(self):
        assert _refusal("2026-11-02,41\nTotal,41\n").startswith("Line 2 ")

    def test_a_first_line_starting_with_a_digit_is_a_day_refused_by_its_number(self):
        assert _refusal("2026-02-30,40\n2026-11-02,41\n").startswith("Line 1 ")

    def test_a_digit_of_another_script_is_refused(self):
        assert _refusal("2026-11-02,41\n2026-11-03,\u0664\u0661\n").startswith("Line 2:")

    def test_a_line_is_numbered_as_an_editor_numbers_it(self):
        assert _refusal("2026-11-02,41\n2026-11-03,4\x0c\n2026-11-04,x\n").startswith("Line 3:")

    def test_a_header_anywhere_but_the_first_line_is_refused(self):
        assert _refusal("day,visits\n2026-11-02,41\nday,visits\n").startswith("Line 3 ")

    def test_a_quoted_day_on_the_first_line_is_refused_not_passed_over_as_a_header(self):
        assert _refusal('"2026-11-02",41\n2026-11-03,17\n').startswith("Line 1 ")

    def test_a_day_written_another_way_is_refused(self):
        assert _refusal("2026-11-02,1\n20261103,41\n").startswith("Line 2 ")

    def test_a_count_that_is_not_a_whole_number_is_refused(self):
        assert _refusal("2026-11-02,4.5\n").startswith("Line 1:")

    def test_a_count_over_the_most_a_day_holds_is_refused(self):
        assert _refusal(f"2026-11-02,{VISITS_A_DAY_MAX + 1}\n").startswith("Line 1:")

    def test_the_most_a_day_holds_is_read(self):
        assert visits.parse(f"2026-11-02,{VISITS_A_DAY_MAX}".encode(), TODAY)[0].visits == VISITS_A_DAY_MAX

    def test_a_day_counted_twice_is_refused_at_its_second_line(self):
        assert _refusal("2026-11-02,4\n2026-11-03,5\n2026-11-02,6\n") == (
            "Line 3: 2026-11-02 is counted twice in the file."
        )

    def test_a_day_to_come_is_refused(self):
        assert _refusal("2026-12-01,4\n") == "Line 1: 2026-12-01 has not come yet."

    def test_today_is_read(self):
        assert visits.parse(b"2026-11-30,4", TODAY)[0].day == TODAY

    def test_a_day_before_the_days_the_page_reads_is_refused(self):
        assert _refusal("1899-12-31,4\n").startswith("Line 1: a day lies between")

    def test_a_file_counting_no_day_is_refused(self):
        assert _refusal("day,visits\n\n") == "The file counts no day."

    def test_a_file_that_is_not_utf8_is_refused(self):
        with pytest.raises(visits.VisitsRefused, match="UTF-8"):
            visits.parse(b"2026-11-02,4\n\xff\xfe", TODAY)

    def test_a_file_over_the_size_bound_is_refused_before_it_is_read(self):
        with pytest.raises(visits.VisitsRefused, match="at most 128 KB"):
            visits.parse(b"x" * (visits.IMPORT_BYTES_MAX + 1), TODAY)

    def test_a_file_over_the_days_bound_is_refused(self, monkeypatch):
        monkeypatch.setattr(visits, "IMPORT_ROWS_MAX", 2)
        with pytest.raises(visits.VisitsRefused, match="at most 2 days"):
            visits.parse(b"2026-11-01,1\n2026-11-02,1\n2026-11-03,1\n", TODAY)


class TestEnteringByHand:
    def test_a_day_typed_in_is_kept_as_typed_by_its_admin(self, db, admin):
        visits.enter_day(db, date(2026, 11, 2), 41, admin.id, NOW)
        db.commit()
        row = db.get(VisitDay, date(2026, 11, 2))
        assert (row.visits, row.source, row.entered_by_user_id) == (41, VisitSource.HAND, admin.id)

    def test_a_day_typed_in_again_replaces_its_count(self, db, admin):
        visits.enter_day(db, date(2026, 11, 2), 41, admin.id, NOW)
        db.commit()
        visits.enter_day(db, date(2026, 11, 2), 12, admin.id, NOW)
        db.commit()
        assert db.get(VisitDay, date(2026, 11, 2)).visits == 12

    def test_a_day_in_a_month_typed_in_whole_is_refused(self, db, admin):
        visits.enter_month(db, 2026, 10, 900, admin.id, NOW)
        with pytest.raises(visits.MonthCountedWhole, match="2026-10"):
            visits.enter_day(db, date(2026, 10, 2), 41, admin.id, NOW)

    def test_a_whole_month_holding_a_day_is_refused(self, db, admin):
        visits.enter_day(db, date(2026, 10, 31), 41, admin.id, NOW)
        db.commit()
        with pytest.raises(visits.MonthCountedByDay, match="2026-10"):
            visits.enter_month(db, 2026, 10, 900, admin.id, NOW)

    def test_a_whole_december_ignores_the_next_januarys_days(self, db, admin):
        visits.enter_day(db, date(2026, 1, 1), 41, admin.id, NOW)
        visits.enter_month(db, 2025, 12, 900, admin.id, NOW)
        db.commit()
        assert db.get(VisitMonth, (2025, 12)).visits == 900

    def test_a_month_removed_takes_days_again(self, db, admin):
        visits.enter_month(db, 2026, 10, 900, admin.id, NOW)
        visits.forget_month(db, 2026, 10, admin.id)
        visits.enter_day(db, date(2026, 10, 2), 41, admin.id, NOW)
        db.commit()
        assert db.get(VisitMonth, (2026, 10)).visits is None

    def test_a_day_removed_is_gone(self, db, admin):
        visits.enter_day(db, date(2026, 11, 2), 41, admin.id, NOW)
        db.commit()
        visits.forget_day(db, date(2026, 11, 2), admin.id)
        db.commit()
        assert db.get(VisitDay, date(2026, 11, 2)) is None


class TestImportingAFile:
    def test_each_day_is_set_as_counted_and_replaces_what_it_held(self, db, admin):
        visits.enter_day(db, date(2026, 11, 2), 5, admin.id, NOW)
        db.commit()
        visits.import_days(db, visits.parse(b"2026-11-02,41\n2026-11-03,17", TODAY), admin.id, NOW)
        db.commit()
        rows = {row.day: (row.visits, row.source) for row in db.query(VisitDay)}
        assert rows == {
            date(2026, 11, 2): (41, VisitSource.COUNTER),
            date(2026, 11, 3): (17, VisitSource.COUNTER),
        }

    def test_a_file_reaching_a_month_typed_in_whole_writes_nothing(self, db, admin):
        visits.enter_month(db, 2026, 10, 900, admin.id, NOW)
        db.commit()
        rows = visits.parse(b"2026-09-30,4\n2026-10-31,5\n", TODAY)
        with pytest.raises(visits.MonthCountedWhole):
            visits.import_days(db, rows, admin.id, NOW)
        assert db.query(VisitDay).count() == 0


class TestTheYear:
    def test_each_month_shows_its_whole_total_or_its_days(self, db, admin):
        visits.enter_month(db, 2026, 3, 900, admin.id, NOW)
        visits.enter_day(db, date(2026, 4, 1), 40, admin.id, NOW)
        visits.enter_day(db, date(2026, 4, 2), 2, admin.id, NOW)
        visits.enter_day(db, date(2025, 4, 2), 7, admin.id, NOW)
        db.commit()
        found = visits.year(db, 2026)
        assert (found.months[2], found.months[3], len(found.months), len(found.days)) == (
            visits.MonthEntry(3, 900, 0, 0),
            visits.MonthEntry(4, None, 2, 42),
            12,
            2,
        )


class TestTwoWritersOfOneMonth:
    """Each way of counting a month reads the other's table before it writes,
    so two writers racing on one month would each find it empty. Runs on both
    engines: SQLite serialises from the first write, Postgres holds the row."""

    def test_a_day_entered_while_its_month_is_typed_in_whole_is_refused(self, db, admin):
        """The month is typed in and held uncommitted until the day's writer
        has either begun taking the month's row or finished its first
        statement, whichever is first; then it commits. No clock is read.

        Held back by the month's row, the day's first statement is that take,
        which waits for the commit, so its read comes after and it is refused.
        Not held back, its first statement is the read, which finds no total
        before the commit is allowed, and both writers commit."""
        admin_id = admin.id
        typed, reached = threading.Event(), threading.Event()
        day_thread: list[int] = []

        def taking(_conn: Any, _cursor: Any, statement: str, *_rest: Any) -> None:
            if threading.get_ident() in day_thread and "INSERT INTO visit_months" in statement:
                reached.set()

        def finished(_conn: Any, _cursor: Any, statement: str, *_rest: Any) -> None:
            if threading.get_ident() in day_thread and "visit_months" in statement:
                reached.set()

        def whole() -> None:
            with Session(bind=engine, autoflush=False) as session:
                visits.enter_month(session, 2026, 10, 900, admin_id, NOW)
                typed.set()
                assert reached.wait(timeout=30)
                session.commit()

        def day() -> str:
            assert typed.wait(timeout=30)
            day_thread.append(threading.get_ident())
            try:
                with Session(bind=engine, autoflush=False) as session:
                    visits.enter_day(session, date(2026, 10, 2), 41, admin_id, NOW)
                    session.commit()
                    return "written"
            except visits.MonthCountedWhole:
                return "refused"
            finally:
                reached.set()

        event.listen(engine, "before_cursor_execute", taking)
        event.listen(engine, "after_cursor_execute", finished)
        try:
            with ThreadPoolExecutor(2) as pool:
                typing, entering = pool.submit(whole), pool.submit(day)
                typing.result()
                answer = entering.result()
        finally:
            event.remove(engine, "before_cursor_execute", taking)
            event.remove(engine, "after_cursor_execute", finished)
        assert (answer, db.query(VisitDay).count()) == ("refused", 0)


class TestACounterPosting:
    def test_a_file_the_counter_posted_names_no_admin(self, db):
        visits.import_days(db, visits.parse(b"2026-11-02,41", TODAY), None, NOW)
        db.commit()
        assert db.get(VisitDay, date(2026, 11, 2)).entered_by_user_id is None
