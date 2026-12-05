"""The catalogue configuration history: one writer, one reader, and its bound."""

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError

import roster_log
from database import Base
from enums import RosterAction
from models import CatalogueRosterEvent, User


@pytest.fixture
def actor(db, admin) -> User:
    user = db.get(User, admin["user"]["id"])
    assert user is not None
    return user


class TestRecord:
    def test_a_record_carries_its_actor_action_subject_and_both_sides(self, db, actor):
        roster_log.record(
            db,
            actor=actor,
            action=RosterAction.FORK_EDITED,
            subject="dnb",
            before={"timeout_seconds": 4.0},
            after={"timeout_seconds": 6.0},
        )
        db.commit()

        row = db.scalars(select(CatalogueRosterEvent)).one()
        assert (row.actor_user_id, row.actor_name, row.action, row.subject) == (
            actor.id,
            actor.username,
            RosterAction.FORK_EDITED,
            "dnb",
        )
        assert row.before_json == '{"timeout_seconds": 4.0}'
        assert row.after_json == '{"timeout_seconds": 6.0}'
        assert row.changed_at is not None

    def test_a_record_is_left_for_the_caller_to_commit(self, db, actor):
        roster_log.record(
            db, actor=actor, action=RosterAction.LIST_RESET, subject=None, before=None, after=None
        )
        db.rollback()

        assert db.scalars(select(CatalogueRosterEvent)).all() == []

    def test_an_oversize_snapshot_is_refused_and_adds_nothing(self, db, actor):
        wide = {"label": "x" * roster_log.MAX_SNAPSHOT_BYTES}

        with pytest.raises(ValueError, match="after"):
            roster_log.record(
                db, actor=actor, action=RosterAction.ADDED, subject="added_0123abcd", before=None, after=wide
            )
        db.commit()

        assert db.scalars(select(CatalogueRosterEvent)).all() == []


class TestEntries:
    def test_entries_come_back_newest_first_and_limited(self, db, actor):
        for action in (RosterAction.PICKED, RosterAction.DROPPED, RosterAction.PLAN_CHANGED):
            roster_log.record(db, actor=actor, action=action, subject=None, before=None, after=None)
            db.commit()

        newest = [row.action for row in roster_log.entries(db, 2)]

        assert newest == [RosterAction.PLAN_CHANGED, RosterAction.DROPPED]


@pytest.mark.sqlite_only(reason="a lead byte is text SQLite stores and Postgres refuses as encoding")
class TestTheDatabaseBoundsASnapshot:
    """For `backup.restore`, which writes through Core and never calls `record`.
    On the model's own table, on an engine of this test's own."""

    @staticmethod
    def _insert(after: str) -> None:
        throwaway = create_engine("sqlite://")
        Base.metadata.tables["catalogue_roster_events"].create(throwaway)
        with throwaway.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO catalogue_roster_events (actor_name, action, after_json) "
                    f"VALUES ('admin', 'added', {after})"
                )
            )

    def test_a_snapshot_behind_a_lead_byte_is_refused(self):
        """One `x'C0'` and its continuation bytes is one counted character, so
        the byte arm is the only clause facing it."""
        smuggled = b"\xc0" + b"\x80" * roster_log.MAX_SNAPSHOT_BYTES

        with pytest.raises(IntegrityError, match="ck_catalogue_roster_events_snapshots"):
            self._insert(f"CAST(x'{smuggled.hex()}' AS TEXT)")

    def test_the_widest_snapshot_is_stored(self):
        self._insert(f"'{'a' * roster_log.MAX_SNAPSHOT_BYTES}'")
