"""The staff action log: what an entry keeps of a change, and how long."""

import contextlib
from datetime import date, datetime

import pytest
from sqlalchemy import delete, select

import circulation
import settings_store
import staff_log
from enums import SettingKey
from models import Loan, Setting, StaffActionEntry, User

NOW = datetime(2026, 12, 17, 9, 0)


@pytest.fixture
def actor(db, admin) -> User:
    user = db.get(User, admin["user"]["id"])
    assert user is not None
    return user


def _entries(db) -> list[tuple]:
    rows = db.scalars(select(StaffActionEntry).order_by(StaffActionEntry.id))
    return [(row.field, row.before, row.after) for row in rows]


def _an_entry_at(db, actor, at: datetime) -> None:
    staff_log.patron_erased(db, 7, actor.id, at)
    db.commit()


class TestPatronEdited:
    def test_a_date_an_id_and_a_switch_are_kept_as_text_and_an_unmoved_field_not_at_all(self, db, actor):
        before = {"expires_on": date(2026, 12, 31), "category_id": None, "fee_exempt": False, "city": "Graz"}
        after = {"expires_on": date(2027, 12, 31), "category_id": 3, "fee_exempt": True, "city": "Graz"}

        staff_log.patron_edited(db, 7, before, after, actor.id, NOW)
        db.commit()

        assert _entries(db) == [
            ("expires_on", "2026-12-31", "2027-12-31"),
            ("category_id", None, "3"),
            ("fee_exempt", "false", "true"),
        ]

    def test_a_contact_detail_and_an_admins_field_are_kept_changed_with_no_value(self, db, actor):
        before = {"email": "pat@example.org", "extra_fields": ((1, "Lindenschule"),)}
        after = {"email": "lee@example.org", "extra_fields": ((1, "Waldschule"),)}

        staff_log.patron_edited(db, 7, before, after, actor.id, NOW)
        db.commit()

        assert _entries(db) == [("email", None, None), ("extra_fields", None, None)]


class TestPrune:
    def test_an_entry_a_year_and_a_day_old_is_pruned_and_one_of_eleven_months_is_kept(self, db, actor):
        """Owner, Q404: twelve months, read off the calendar rather than the constant."""
        _an_entry_at(db, actor, datetime(2025, 12, 16, 9, 0))
        _an_entry_at(db, actor, datetime(2026, 1, 17, 9, 0))

        pruned = staff_log.prune(db, NOW)
        db.commit()

        assert (pruned, [row.at for row in db.scalars(select(StaffActionEntry))]) == (
            1,
            [datetime(2026, 1, 17, 9, 0)],
        )

    def test_the_loan_retention_job_prunes_it_while_loans_are_kept_for_ever(self, db, actor):
        """Owner, Q404: no loan period applied, and still twelve months."""
        _an_entry_at(db, actor, datetime(2025, 12, 16, 9, 0))

        circulation.prune(db, NOW)
        db.commit()

        assert db.scalars(select(StaffActionEntry)).all() == []


class TestALoanNamesNoPatron:
    def test_a_due_date_edit_names_the_loan_and_no_patron(self, db, actor):
        """Q389 and Q406: forgetting a patron's returned loans cuts the link the loan holds."""
        loan = Loan(id=11, loaned_to_patron_id=5, due_at=datetime(2027, 1, 4, 12, 0))

        staff_log.due_date_edited(db, loan, datetime(2027, 1, 18, 12, 0), actor.id, NOW)
        db.commit()

        row = db.scalars(select(StaffActionEntry)).one()
        assert (row.loan_id, row.patron_id, row.before, row.after) == (
            11,
            None,
            "2027-01-04T12:00:00Z",
            "2027-01-18T12:00:00Z",
        )


class TestAnErasure:
    def test_takes_the_erased_patron_out_of_every_guarantor_entry(self, db, actor):
        """Q404: no entry left ties a living patron to one erased, from either side."""
        child, guarantor, other = 21, 22, 23
        staff_log.patron_edited(db, child, {"guarantor_id": None}, {"guarantor_id": guarantor}, actor.id, NOW)
        staff_log.patron_edited(db, other, {"guarantor_id": child}, {"guarantor_id": None}, actor.id, NOW)
        db.commit()

        staff_log.patron_erased(db, child, actor.id, NOW)
        db.commit()

        rows = db.scalars(select(StaffActionEntry).order_by(StaffActionEntry.id))
        assert [(row.patron_id, row.before, row.after) for row in rows] == [
            (child, None, None),
            (other, None, None),
            (child, None, None),
        ]

    def test_leaves_a_guarantor_entry_naming_others_as_it_was(self, db, actor):
        staff_log.patron_edited(db, 31, {"guarantor_id": None}, {"guarantor_id": 32}, actor.id, NOW)
        db.commit()

        staff_log.patron_erased(db, 33, actor.id, NOW)
        db.commit()

        assert _entries(db)[0] == ("guarantor_id", None, "32")


class TestSettingsChanged:
    def test_a_number_moved_is_kept_with_its_values_and_one_unmoved_not_at_all(self, db, actor):
        before = {"loan_period_days": 28, "renewals_allowed": 2}
        after = {"loan_period_days": 21, "renewals_allowed": 2}

        staff_log.settings_changed(db, before, after, actor.id, NOW, with_values=True)
        db.commit()

        assert _entries(db) == [("loan_period_days", "28", "21")]

    def test_a_setting_logged_without_values_keeps_its_name_alone(self, db, actor):
        before = {"oai_admin_email": "old@example.org"}
        after = {"oai_admin_email": "new@example.org"}

        staff_log.settings_changed(db, before, after, actor.id, NOW, with_values=False)
        db.commit()

        assert _entries(db) == [("oai_admin_email", None, None)]


class TestSettingsRoute:
    """`settings_route`, the seam every settings write route takes (Q406)."""

    ROUTE = "PUT /api/fees/settings"

    def test_a_body_that_moves_a_row_is_logged_once_by_its_route(self, db, actor):
        with staff_log.settings_route(db, actor.id, self.ROUTE):
            settings_store.set_value(db, SettingKey.LIBRARY_NAME, "Stadtbibliothek")
            settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna")

        assert _entries(db) == [(self.ROUTE, None, None)]

    def test_a_setting_written_back_with_the_value_it_held_is_not_logged(self, db, actor):
        settings_store.set_value(db, SettingKey.LIBRARY_NAME, "Stadtbibliothek")

        with staff_log.settings_route(db, actor.id, self.ROUTE):
            settings_store.set_value(db, SettingKey.LIBRARY_NAME, "Stadtbibliothek")

        assert _entries(db) == []

    def test_a_bulk_delete_is_a_row_moved(self, db, actor):
        settings_store.set_value(db, SettingKey.LIBRARY_NAME, "Stadtbibliothek")

        with staff_log.settings_route(db, actor.id, self.ROUTE):
            db.execute(delete(Setting).where(Setting.key == SettingKey.LIBRARY_NAME.value))
            db.commit()

        assert _entries(db) == [(self.ROUTE, None, None)]

    def test_a_body_that_names_its_settings_keeps_its_own_entries_alone(self, db, actor):
        with staff_log.settings_route(db, actor.id, self.ROUTE):
            settings_store.set_value(db, SettingKey.LIBRARY_NAME, "Stadtbibliothek")
            named = ({"library_name": ""}, {"library_name": "x"})
            staff_log.settings_changed(db, *named, actor.id, NOW, with_values=False)
            db.commit()

        assert _entries(db) == [("library_name", None, None)]

    def test_a_body_that_commits_and_then_raises_is_logged(self, db, actor):
        def a_failing_body():
            with staff_log.settings_route(db, actor.id, self.ROUTE):
                settings_store.set_value(db, SettingKey.LIBRARY_NAME, "Stadtbibliothek")
                raise RuntimeError("the body failed")

        with pytest.raises(RuntimeError, match="the body failed"):
            a_failing_body()

        assert _entries(db) == [(self.ROUTE, None, None)]

    def test_a_body_that_raises_having_kept_nothing_logs_nothing(self, db, actor):
        def a_failing_body():
            with staff_log.settings_route(db, actor.id, self.ROUTE):
                db.add(Setting(key=SettingKey.LIBRARY_NAME.value, value="Stadtbibliothek"))
                db.flush()
                raise RuntimeError("the body failed")

        with pytest.raises(RuntimeError, match="the body failed"):
            a_failing_body()
        db.rollback()

        assert _entries(db) == []

    @pytest.mark.parametrize(
        "ending", [RuntimeError("the body failed"), None], ids=["then raises", "then returns"]
    )
    def test_a_write_rolled_back_before_a_later_commit_is_not_logged(self, db, actor, ending):
        with contextlib.suppress(RuntimeError), staff_log.settings_route(db, actor.id, self.ROUTE):
            db.add(Setting(key=SettingKey.LIBRARY_NAME.value, value="Stadtbibliothek"))
            db.flush()
            db.rollback()
            db.scalar(select(Setting))
            db.commit()
            if ending is not None:
                raise ending

        assert _entries(db) == []

    def test_a_kept_setting_whose_naming_entry_was_rolled_back_is_logged(self, db, actor):
        def a_body_whose_naming_commit_fails():
            with staff_log.settings_route(db, actor.id, self.ROUTE):
                settings_store.set_value(db, SettingKey.LIBRARY_NAME, "Stadtbibliothek")
                named = ({"library_name": ""}, {"library_name": "Stadtbibliothek"})
                staff_log.settings_changed(db, *named, actor.id, NOW, with_values=False)
                db.flush()
                db.rollback()
                raise RuntimeError("the commit failed")

        with pytest.raises(RuntimeError, match="the commit failed"):
            a_body_whose_naming_commit_fails()

        assert _entries(db) == [(self.ROUTE, None, None)]

    @pytest.mark.parametrize(
        ("savepoint_ends", "outer_commits", "logged"),
        [("released", True, True), ("rolled back", True, False), ("released", False, False)],
        ids=["released then committed", "rolled back then committed", "released then raised"],
    )
    def test_a_write_in_a_savepoint_counts_once_an_outer_commit_carries_it(
        self, db, actor, savepoint_ends, outer_commits, logged
    ):
        with contextlib.suppress(RuntimeError), staff_log.settings_route(db, actor.id, self.ROUTE):
            savepoint = db.begin_nested()
            db.add(Setting(key=SettingKey.LIBRARY_NAME.value, value="Stadtbibliothek"))
            db.flush()
            if savepoint_ends == "released":
                savepoint.commit()
            else:
                savepoint.rollback()
            if not outer_commits:
                raise RuntimeError("the body failed")
            db.commit()
        db.rollback()

        assert _entries(db) == ([(self.ROUTE, None, None)] if logged else [])

    def test_a_write_in_a_savepoint_released_inside_one_rolled_back_is_discarded(self, db, actor):
        with staff_log.settings_route(db, actor.id, self.ROUTE):
            middle = db.begin_nested()
            inner = db.begin_nested()
            db.add(Setting(key=SettingKey.LIBRARY_NAME.value, value="Stadtbibliothek"))
            db.flush()
            inner.commit()
            middle.rollback()
            db.commit()

        assert _entries(db) == []

    def test_a_savepoint_released_does_not_make_a_rolled_back_outer_transaction_kept(self, db, actor):
        with staff_log.settings_route(db, actor.id, self.ROUTE):
            savepoint = db.begin_nested()
            db.add(Setting(key=SettingKey.LIBRARY_NAME.value, value="Stadtbibliothek"))
            db.flush()
            savepoint.commit()
            db.rollback()

        assert _entries(db) == []

    def test_a_write_before_a_savepoint_rolled_back_is_logged_once_committed(self, db, actor):
        with staff_log.settings_route(db, actor.id, self.ROUTE):
            db.add(Setting(key=SettingKey.LIBRARY_NAME.value, value="Stadtbibliothek"))
            db.flush()
            savepoint = db.begin_nested()
            db.add(Setting(key=SettingKey.LIBRARY_TIME_ZONE.value, value="Europe/Vienna"))
            db.flush()
            savepoint.rollback()
            db.commit()

        assert _entries(db) == [(self.ROUTE, None, None)]
