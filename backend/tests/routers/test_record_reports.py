"""Patrons' reports of a problem with a record, as staff read and clear them (ticket 887)."""

from datetime import timedelta

import pytest
from sqlalchemy import select

import settings_store
from accounts import now
from enums import SettingKey
from models import Patron, RecordReport

URL = "/api/record-reports"


@pytest.fixture
def library(db) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
    db.commit()


@pytest.fixture
def patron(db) -> Patron:
    row = Patron(card_number="20000001234", surname="Kern", given_names="Anna")
    db.add(row)
    db.commit()
    return row


def _report(db, book_id: int, patron: Patron, minutes_ago: int = 0) -> int:
    row = RecordReport(
        book_id=book_id,
        patron_id=patron.id,
        body="Wrong year.",
        reported_at=now() - timedelta(minutes=minutes_ago),
    )
    db.add(row)
    db.commit()
    return row.id


def _held(db) -> list[int]:
    return list(db.scalars(select(RecordReport.id).order_by(RecordReport.id)))


class TestTheListUnderTheMaintainPage:
    def test_reports_are_listed_oldest_first_naming_the_patron_by_the_cards_last_four(
        self, client, admin, member, make_book, db, library, patron
    ):
        book = make_book(admin["headers"], title="Atlas")
        newer = _report(db, book["id"], patron, minutes_ago=1)
        older = _report(db, book["id"], patron, minutes_ago=5)

        listed = client.get(URL, headers=member["headers"]).json()

        keys = ("id", "title", "surname", "card_last_four", "card_number")
        named = [tuple(row[key] for key in keys) for row in listed]

        assert named == [
            (older, "Atlas", "Kern", "1234", None),
            (newer, "Atlas", "Kern", "1234", None),
        ]

    def test_an_admin_reads_the_whole_card(self, client, admin, make_book, db, library, patron):
        book = make_book(admin["headers"], title="Atlas")
        _report(db, book["id"], patron)

        [row] = client.get(URL, headers=admin["headers"]).json()

        assert row["card_number"] == "20000001234"

    def test_done_deletes_the_report(self, client, admin, member, make_book, db, library, patron):
        book = make_book(admin["headers"], title="Atlas")
        report = _report(db, book["id"], patron)

        res = client.delete(f"{URL}/{report}", headers=member["headers"])

        assert (res.status_code, _held(db)) == (204, [])

    def test_a_report_on_a_copy_the_member_may_not_see_is_neither_listed_nor_cleared(
        self, client, admin, member, make_book, db, library, patron
    ):
        private = make_book(admin["headers"], title="Diary", is_private=True)
        report = _report(db, private["id"], patron)

        listed = client.get(URL, headers=member["headers"]).json()
        done = client.delete(f"{URL}/{report}", headers=member["headers"])

        assert (listed, done.status_code, _held(db)) == ([], 404, [report])

    def test_a_household_is_answered_404(self, client, member):
        assert client.get(URL, headers=member["headers"]).status_code == 404
