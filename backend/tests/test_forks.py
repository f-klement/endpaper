"""A library's forks of seeded sources: the overlay, its record, and its gate."""

import dataclasses
import json
from types import MappingProxyType

import pytest
from sqlalchemy import select

import forks
import settings_store
import sources
import targets
from enums import CatalogueSource, RosterAction, SettingKey
from models import CatalogueRosterEvent, CatalogueTargetFork, User

DNB = CatalogueSource.DNB


@pytest.fixture
def actor(db, admin) -> User:
    user = db.get(User, admin["user"]["id"])
    assert user is not None
    return user


@pytest.fixture
def library(db) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")


def _events(db) -> list[tuple[RosterAction | None, str | None, str | None, str | None]]:
    rows = db.scalars(select(CatalogueRosterEvent).order_by(CatalogueRosterEvent.id))
    return [(row.action, row.subject, row.before_json, row.after_json) for row in rows]


@pytest.mark.usefixtures("library")
class TestFork:
    def test_a_fork_changes_the_timeout_and_nothing_else(self, db, actor):
        effective = forks.fork(db, actor, DNB, timeout_seconds=9.5)

        changed = {
            field.name
            for field in dataclasses.fields(targets.Target)
            if getattr(effective, field.name) != getattr(targets.SEEDED[DNB], field.name)
        }
        assert changed == forks.EDITABLE == {"timeout_seconds"}
        assert forks.with_forks(db, sources.DEFAULT_PLAN).target(DNB) == effective

    def test_forking_twice_keeps_one_overlay_and_records_both_changes(self, db, actor):
        forks.fork(db, actor, DNB, timeout_seconds=8.0)
        forks.fork(db, actor, DNB, timeout_seconds=9.0)

        assert [row.timeout_seconds for row in db.scalars(select(CatalogueTargetFork))] == [9.0]
        assert _events(db) == [
            (RosterAction.FORKED, "dnb", None, '{"timeout_seconds": 8.0}'),
            (RosterAction.FORK_EDITED, "dnb", '{"timeout_seconds": 8.0}', '{"timeout_seconds": 9.0}'),
        ]

    @pytest.mark.parametrize("bound", [0.0, -1.0, targets.TIMEOUT_CEILING_SECONDS + 0.5, float("nan")])
    def test_a_bound_the_target_refuses_stores_and_records_nothing(self, db, actor, bound):
        with pytest.raises(ValueError, match="timeout_seconds"):
            forks.fork(db, actor, DNB, timeout_seconds=bound)
        db.rollback()

        assert db.scalars(select(CatalogueTargetFork)).all() == []
        assert _events(db) == []

    def test_the_ceiling_itself_is_admitted(self, db, actor):
        ceiling = targets.TIMEOUT_CEILING_SECONDS
        assert forks.fork(db, actor, DNB, timeout_seconds=ceiling).timeout_seconds == ceiling

    def test_forking_to_the_bound_already_held_records_nothing_more(self, db, actor):
        forks.fork(db, actor, DNB, timeout_seconds=8.0)
        effective = forks.fork(db, actor, DNB, timeout_seconds=8.0)

        assert effective.timeout_seconds == 8.0
        assert [event[0] for event in _events(db)] == [RosterAction.FORKED]


@pytest.mark.usefixtures("library")
class TestRevert:
    def test_reverting_restores_the_seed_and_records_the_dropped_bound(self, db, actor):
        forks.fork(db, actor, DNB, timeout_seconds=9.0)
        forks.revert(db, actor, DNB)

        assert forks.with_forks(db, sources.DEFAULT_PLAN).target(DNB) is targets.SEEDED[DNB]
        assert _events(db)[-1] == (RosterAction.FORK_REVERTED, "dnb", '{"timeout_seconds": 9.0}', None)

    def test_reverting_a_source_never_forked_records_nothing(self, db, actor):
        forks.revert(db, actor, DNB)
        assert _events(db) == []


@pytest.mark.usefixtures("library")
class TestReset:
    def test_a_reset_drops_every_fork_and_records_what_it_replaced(self, db, actor):
        forks.fork(db, actor, DNB, timeout_seconds=9.0)
        stored = sources.from_wire([sources.Preference(DNB, False)], sources.DEFAULT_PLAN)

        forks.reset(db, actor, stored)
        db.commit()

        assert db.scalars(select(CatalogueTargetFork)).all() == []
        action, subject, before, after = _events(db)[-1]
        assert (action, subject) == (RosterAction.LIST_RESET, None)
        assert json.loads(before or "") == {**sources.serialise(stored), "forks": {"dnb": 9.0}}
        assert json.loads(after or "") == {**sources.serialise(sources.DEFAULT_PLAN), "forks": {}}

    def test_a_reset_is_left_for_the_caller_to_commit(self, db, actor):
        forks.fork(db, actor, DNB, timeout_seconds=9.0)
        forks.reset(db, actor, sources.DEFAULT_PLAN)
        db.rollback()

        assert len(db.scalars(select(CatalogueTargetFork)).all()) == 1
        assert [event[0] for event in _events(db)] == [RosterAction.FORKED]

    def test_a_reset_from_the_measured_default_records_nothing(self, db, actor):
        forks.reset(db, actor, sources.DEFAULT_PLAN)
        db.commit()

        assert _events(db) == []

    def test_a_reset_of_a_changed_order_with_no_fork_is_recorded(self, db, actor):
        stored = sources.from_wire([sources.Preference(DNB, False)], sources.DEFAULT_PLAN)

        forks.reset(db, actor, stored)
        db.commit()

        assert [event[0] for event in _events(db)] == [RosterAction.LIST_RESET]


@pytest.mark.usefixtures("library")
class TestWithForks:
    def test_a_corrected_seed_reaches_the_fork(self, db, actor, monkeypatch):
        forks.fork(db, actor, DNB, timeout_seconds=9.0)
        corrected = dataclasses.replace(targets.SEEDED[DNB], base_url="https://corrected.example/sru")
        monkeypatch.setattr(targets, "SEEDED", MappingProxyType({**targets.SEEDED, DNB: corrected}))

        asked = forks.with_forks(db, sources.DEFAULT_PLAN).target(DNB)

        assert (asked.base_url, asked.timeout_seconds) == ("https://corrected.example/sru", 9.0)

    def test_a_row_this_build_cannot_name_is_ignored(self, db):
        db.add(CatalogueTargetFork(source="a_newer_source", timeout_seconds=4.0))
        db.commit()

        assert forks.with_forks(db, sources.DEFAULT_PLAN) == sources.DEFAULT_PLAN


class TestOutsideLibraryMode:
    def test_a_fork_is_refused(self, db, actor):
        with pytest.raises(forks.NotInLibraryMode):
            forks.fork(db, actor, DNB, timeout_seconds=9.0)

    def test_a_stored_fork_is_not_read(self, db):
        db.add(CatalogueTargetFork(source="dnb", timeout_seconds=9.0))
        db.commit()

        assert forks.with_forks(db, sources.DEFAULT_PLAN).target(DNB) is targets.SEEDED[DNB]
