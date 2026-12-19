"""The library's name, opening hours and legal pages: the admin's editors and
the public reads.

What a table of hours may hold is `tests/schemas/test_library.py`.
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

import fees
import settings_store
from enums import SettingKey, StaffAction
from models import Book, Loan, StaffActionEntry
from ratelimit import PUBLIC_CATALOGUE_LIMIT
from schemas.library import LIBRARY_NAME_MAX

DAY = [{"opens": "09:00", "closes": "13:00"}, {"opens": "14:00", "closes": "18:00"}]
WEEK = {"mon": DAY, "sat": [{"opens": "10:00", "closes": "12:00"}]}


def profile(**overrides):
    hours = {"week": WEEK, "exceptions": []}
    return {"name": "Stadtbibliothek", "opening_hours": hours, "time_zone": "Europe/Vienna"} | overrides


def put(client, headers, body):
    return client.put("/api/library/profile", json=body, headers=headers)


@pytest.fixture
def library_mode(db) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")


class TestTheAdminWritesTheProfile:
    def test_a_written_profile_reads_back(self, client, admin):
        assert put(client, admin["headers"], profile()).status_code == 200

        body = client.get("/api/library/profile", headers=admin["headers"]).json()

        assert body["name"] == "Stadtbibliothek"
        assert body["opening_hours"]["week"]["mon"] == DAY
        assert body["opening_hours"]["week"]["sun"] == []

    def test_a_new_install_has_no_name_and_no_hours_and_offers_the_servers_zone(
        self, client, admin, monkeypatch
    ):
        monkeypatch.setenv("TZ", "America/Halifax")
        assert client.get("/api/library/profile", headers=admin["headers"]).json() == {
            "name": "",
            "opening_hours": None,
            "time_zone": "America/Halifax",
            "closed_days_due": [],
        }

    def test_the_saved_zone_is_the_one_fees_and_due_dates_read(self, client, admin, db, monkeypatch):
        """Owner, Q239 of ticket 848: the profile is the zone's one writer."""
        monkeypatch.setenv("TZ", "America/Halifax")
        answer = put(client, admin["headers"], profile(time_zone="Asia/Tokyo")).json()
        assert (answer["time_zone"], fees.zone(db)) == ("Asia/Tokyo", ZoneInfo("Asia/Tokyo"))

    @pytest.mark.parametrize("zone", [None, "Mars/Olympus", "../etc/passwd"])
    def test_a_save_without_a_zone_this_server_holds_is_refused(self, client, admin, db, zone):
        body = {key: value for key, value in profile(time_zone=zone).items() if value is not None}
        assert put(client, admin["headers"], body).status_code == 422
        assert fees.zone(db) is None

    def test_null_hours_remove_the_table(self, client, admin):
        put(client, admin["headers"], profile())
        put(client, admin["headers"], profile(opening_hours=None))
        assert client.get("/api/library/profile", headers=admin["headers"]).json()["opening_hours"] is None

    def test_exceptions_past_are_dropped_on_write(self, client, admin):
        hours = {
            "week": WEEK,
            "exceptions": [{"on": "2999-12-24", "spans": []}, {"on": "2000-12-24", "spans": []}],
        }
        answer = put(client, admin["headers"], profile(opening_hours=hours)).json()
        assert [each["on"] for each in answer["opening_hours"]["exceptions"]] == ["2999-12-24"]

    def test_an_exception_last_month_is_kept_and_read_back(self, client, admin):
        """An overdue fee skips the days the library was closed, so a holiday a
        loan was late across must still be in the table a month on."""
        last_month = (date.today() - timedelta(days=30)).isoformat()
        hours = {"week": WEEK, "exceptions": [{"on": last_month, "spans": []}]}
        put(client, admin["headers"], profile(opening_hours=hours))

        body = client.get("/api/library/profile", headers=admin["headers"]).json()

        assert [each["on"] for each in body["opening_hours"]["exceptions"]] == [last_month]

    def test_a_refused_table_writes_nothing(self, client, admin):
        put(client, admin["headers"], profile())
        third = {"week": {"mon": [*DAY, {"opens": "19:00", "closes": "20:00"}]}}
        assert put(client, admin["headers"], profile(name="Other", opening_hours=third)).status_code == 422
        stored = client.get("/api/library/profile", headers=admin["headers"]).json()
        assert stored["name"] == "Stadtbibliothek"

    def test_a_member_may_neither_read_nor_write_it(self, client, member):
        assert client.get("/api/library/profile", headers=member["headers"]).status_code == 403
        assert put(client, member["headers"], profile()).status_code == 403

    def test_a_row_the_schema_no_longer_passes_hides_the_hours(self, client, admin, db):
        settings_store.set_json(db, SettingKey.OPENING_HOURS, {"week": {"mon": "all day"}})
        assert client.get("/api/library/profile", headers=admin["headers"]).json()["opening_hours"] is None


class TestAnybodyReadsItInLibraryMode:
    def test_a_signed_out_caller_reads_the_name_and_hours(self, client, admin, library_mode):
        put(client, admin["headers"], profile())

        res = client.get("/api/library/public")

        assert res.status_code == 200
        assert res.json()["name"] == "Stadtbibliothek"
        assert res.json()["opening_hours"]["week"]["sat"] == WEEK["sat"]

    def test_a_saved_yearly_closure_reads_back_to_a_signed_out_caller(self, client, admin, library_mode):
        winter = {"first": "2020-12-24", "last": "2021-01-06", "yearly": True}
        hours = {"week": WEEK, "exceptions": [], "closures": [winter]}
        assert put(client, admin["headers"], profile(opening_hours=hours)).status_code == 200

        assert client.get("/api/library/public").json()["opening_hours"]["closures"] == [winter]

    def test_a_household_answers_404(self, client, admin):
        put(client, admin["headers"], profile())
        assert client.get("/api/library/public").status_code == 404
        assert client.get("/api/library/public", headers=admin["headers"]).status_code == 404

    def test_it_answers_the_name_and_the_hours_and_nothing_else(self, client, admin, library_mode):
        put(client, admin["headers"], profile())
        assert set(client.get("/api/library/public").json()) == {"name", "opening_hours"}

    def test_a_stored_name_past_the_bound_reads_cut_to_it(self, client, db, library_mode):
        settings_store.set_value(db, SettingKey.LIBRARY_NAME, "x" * 200)
        assert client.get("/api/library/public").json()["name"] == "x" * LIBRARY_NAME_MAX


class TestAPastExceptionIsNotRead:
    def test_the_editor_never_loads_one(self, client, admin, db):
        """The row keeps it until the next save; the read leaves it out, so it
        neither shows nor counts toward the ceiling."""
        hours = {"week": {}, "exceptions": [{"on": "2000-01-01"}, {"on": "2999-01-01"}]}
        settings_store.set_json(db, SettingKey.OPENING_HOURS, hours)

        body = client.get("/api/library/profile", headers=admin["headers"]).json()

        assert [each["on"] for each in body["opening_hours"]["exceptions"]] == ["2999-01-01"]


class TestThePublicReadIsRationed:
    """The limit runs before the mode check, so probing a household is bounded
    too: the household arm is what pins the order."""

    @pytest.mark.parametrize(
        ("mode", "answer"), [("true", 200), ("false", 404)], ids=["library", "household"]
    )
    def test_past_the_ceiling_it_answers_429(self, client, db, mode, answer):
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, mode)
        for _ in range(PUBLIC_CATALOGUE_LIMIT.max_attempts):
            assert client.get("/api/library/public").status_code == answer
        assert client.get("/api/library/public").status_code == 429


class TestTheEditorReadsTheClosedDaysALoanIsDueOn:
    """`closed_days_due` on the admin's read and the save's answer, which is
    when the hours form offers to move loans; the public read never carries it."""

    CLOSED = "2999-12-24"

    @pytest.fixture
    def due_on_the_closure(self, db, admin, library_mode) -> None:
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna")
        book = Book(title="Out")
        db.add(book)
        db.flush()
        db.add(
            Loan(
                book_id=book.id,
                loaned_to_name="Kim",
                loaned_by_user_id=admin["user"]["id"],
                due_at=datetime(2999, 12, 24, 10),
            )
        )
        db.commit()

    def test_the_save_answers_a_new_closure_a_loan_is_due_on(self, client, admin, due_on_the_closure):
        hours = {"week": WEEK, "exceptions": [{"on": self.CLOSED, "spans": []}]}
        answer = put(client, admin["headers"], profile(opening_hours=hours)).json()
        assert answer["closed_days_due"] == [self.CLOSED]

    def test_the_read_answers_none_once_the_loans_moved(self, client, admin, due_on_the_closure):
        hours = {"week": WEEK, "exceptions": [{"on": self.CLOSED, "spans": []}]}
        put(client, admin["headers"], profile(opening_hours=hours))
        moved = {"days": [self.CLOSED]}
        client.post("/api/loans/circulation/closed-days", json=moved, headers=admin["headers"])
        assert client.get("/api/library/profile", headers=admin["headers"]).json()["closed_days_due"] == []


LEGAL = {
    "address": "Stadtbibliothek\nHauptstr. 1\n12345 Stadt",
    "imprint": {"text": "# Impressum\n\nVerantwortlich: die Stadt", "link": ""},
    "privacy": {"text": "", "link": "https://stadt.example/datenschutz"},
    "accessibility": {"text": "Teilweise barrierefrei.", "link": "", "conformance": "partial"},
}


def put_legal(client, headers, body):
    return client.put("/api/library/legal", json=body, headers=headers)


class TestTheAdminWritesTheLegalPages:
    def test_written_pages_read_back(self, client, admin):
        assert put_legal(client, admin["headers"], LEGAL).status_code == 200
        assert client.get("/api/library/legal", headers=admin["headers"]).json() == LEGAL

    def test_a_new_install_has_no_pages_and_no_address(self, client, admin):
        body = client.get("/api/library/legal", headers=admin["headers"]).json()
        assert body["address"] == ""
        assert body["imprint"] == {"text": "", "link": ""}
        assert body["accessibility"]["conformance"] is None

    def test_a_script_link_is_refused_and_writes_nothing(self, client, admin):
        put_legal(client, admin["headers"], LEGAL)
        bad = LEGAL | {"imprint": {"text": "", "link": "javascript:alert(1)"}}
        assert put_legal(client, admin["headers"], bad).status_code == 422
        assert client.get("/api/library/legal", headers=admin["headers"]).json() == LEGAL

    def test_a_member_may_neither_read_nor_write_them(self, client, member):
        assert client.get("/api/library/legal", headers=member["headers"]).status_code == 403
        assert put_legal(client, member["headers"], LEGAL).status_code == 403

    def test_a_row_the_schema_no_longer_passes_reads_as_no_pages(self, client, admin, db):
        settings_store.set_json(db, SettingKey.LEGAL_PAGES, {"privacy": {"link": "ftp://x"}})
        assert client.get("/api/library/legal", headers=admin["headers"]).json()["privacy"]["link"] == ""


class TestAnybodyReadsTheLegalPagesInLibraryMode:
    def test_a_signed_out_caller_reads_them(self, client, admin, library_mode):
        put_legal(client, admin["headers"], LEGAL)
        res = client.get("/api/library/legal/public")
        assert res.status_code == 200
        assert res.json() == LEGAL

    def test_a_household_answers_404(self, client, admin):
        put_legal(client, admin["headers"], LEGAL)
        assert client.get("/api/library/legal/public").status_code == 404

    def test_past_the_ceiling_it_answers_429(self, client, library_mode):
        for _ in range(PUBLIC_CATALOGUE_LIMIT.max_attempts):
            assert client.get("/api/library/legal/public").status_code == 200
        assert client.get("/api/library/legal/public").status_code == 429


class TestAProfileChangeIsLogged:
    """Owner Q406: each part of the profile moved is in the staff action log by
    its name; the name and the hours are free text, so never their values."""

    def test_the_name_moved_is_logged_by_name_alone_and_the_unmoved_parts_not_at_all(self, client, admin, db):
        put(client, admin["headers"], profile())
        earlier = db.scalar(select(func.count()).select_from(StaffActionEntry))

        res = put(client, admin["headers"], profile(name="Gemeindebibliothek"))

        assert res.status_code == 200, res.text
        db.expire_all()
        rows = db.scalars(select(StaffActionEntry).order_by(StaffActionEntry.id).offset(earlier))
        logged = [(row.action, row.field, row.before, row.after) for row in rows]
        assert logged == [(StaffAction.SETTING_CHANGED, SettingKey.LIBRARY_NAME.value, None, None)]
