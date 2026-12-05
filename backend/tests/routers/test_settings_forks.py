"""Tests for the fork, revert, reset and history routes in routers/settings.py,
and the history records the provider list and the registry picks write."""

import pytest

import metadata
import settings_store
import targets
from enums import CatalogueSource, RosterAction, SettingKey
from models import CatalogueRosterEvent
from schemas.settings import TIMEOUT_FLOOR_SECONDS

SOURCES = "/api/settings/catalogue-sources"
HISTORY = "/api/settings/catalogue-history"

#: Every route ticket 130 adds, as (method, path, body).
ROUTES = [
    ("PUT", f"{SOURCES}/dnb/fork", {"timeout_seconds": 9.0}),
    ("DELETE", f"{SOURCES}/dnb/fork", None),
    ("POST", f"{SOURCES}/reset", None),
    ("GET", HISTORY, None),
]
ROUTE_IDS = ["fork", "revert", "reset", "history"]


@pytest.fixture
def library(db) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")


def _row(body: dict, source: str) -> dict:
    return next(row for row in body["catalogue_sources"] if row["source"] == source)


def _history(client, admin) -> list[dict]:
    return client.get(HISTORY, headers=admin["headers"]).json()


@pytest.mark.parametrize(("method", "path", "body"), ROUTES, ids=ROUTE_IDS)
def test_a_household_does_not_have_them(client, admin, method, path, body):
    assert client.request(method, path, json=body, headers=admin["headers"]).status_code == 404


@pytest.mark.usefixtures("library")
@pytest.mark.parametrize(("method", "path", "body"), ROUTES, ids=ROUTE_IDS)
def test_a_member_may_not_use_them(client, member, method, path, body):
    assert client.request(method, path, json=body, headers=member["headers"]).status_code == 403


@pytest.mark.usefixtures("library")
class TestAFork:
    def test_a_forked_row_shows_its_own_bound_beside_the_shipped_one(self, client, admin):
        body = client.put(
            f"{SOURCES}/dnb/fork", json={"timeout_seconds": 9.0}, headers=admin["headers"]
        ).json()

        dnb = _row(body, "dnb")
        assert (dnb["forked"], dnb["timeout"], dnb["shipped_timeout"]) == (
            True,
            9.0,
            targets.SEEDED[CatalogueSource.DNB].timeout_seconds,
        )
        assert body["catalogue_sources_measured"] is False

    @pytest.mark.parametrize("bound", [0, TIMEOUT_FLOOR_SECONDS / 2, targets.TIMEOUT_CEILING_SECONDS + 0.5])
    def test_a_bound_past_either_end_is_refused(self, client, admin, bound):
        res = client.put(f"{SOURCES}/dnb/fork", json={"timeout_seconds": bound}, headers=admin["headers"])
        assert res.status_code == 422

    def test_a_source_this_build_does_not_ship_is_a_404(self, client, admin):
        res = client.put(f"{SOURCES}/elsewhere/fork", json={"timeout_seconds": 4.0}, headers=admin["headers"])
        assert res.status_code == 404

    def test_reverting_puts_the_shipped_bound_back(self, client, admin):
        client.put(f"{SOURCES}/dnb/fork", json={"timeout_seconds": 9.0}, headers=admin["headers"])
        body = client.delete(f"{SOURCES}/dnb/fork", headers=admin["headers"]).json()

        assert _row(body, "dnb")["forked"] is False
        assert body["catalogue_sources_measured"] is True

    def test_a_fork_drops_the_lookup_cache(self, client, admin, monkeypatch):
        # A fork leaves `Plan.lookup_roster`, the cache's key, as it was.
        cleared: list[bool] = []
        monkeypatch.setattr(metadata, "clear_cache", lambda: cleared.append(True))

        client.put(f"{SOURCES}/dnb/fork", json={"timeout_seconds": 9.0}, headers=admin["headers"])

        assert cleared == [True]


@pytest.mark.usefixtures("library")
class TestTheReset:
    def test_a_reset_restores_the_shipped_list_and_keeps_a_pick(self, client, admin):
        shipped = [
            row["source"]
            for row in client.get("/api/settings", headers=admin["headers"]).json()["catalogue_sources"]
        ]
        client.put(
            "/api/settings",
            json={"catalogue_sources": [{"source": "oenb", "enabled": False}]},
            headers=admin["headers"],
        )
        client.put(f"{SOURCES}/dnb/fork", json={"timeout_seconds": 9.0}, headers=admin["headers"])
        client.put("/api/settings/catalogue-registry/csic", headers=admin["headers"])

        body = client.post(f"{SOURCES}/reset", headers=admin["headers"]).json()

        assert [row["source"] for row in body["catalogue_sources"]] == shipped
        assert all(row["enabled"] and not row["forked"] for row in body["catalogue_sources"])
        assert body["catalogue_sources_measured"] is True
        assert _history(client, admin)[0]["action"] == "list_reset"
        registry = client.get("/api/settings/catalogue-registry", headers=admin["headers"]).json()
        assert [entry["source"] for entry in registry["entries"] if entry["picked"]] == ["csic"]


@pytest.mark.usefixtures("library")
class TestTheHistory:
    def test_it_reads_newest_first_with_who_and_both_sides(self, client, admin):
        client.put(f"{SOURCES}/dnb/fork", json={"timeout_seconds": 8.0}, headers=admin["headers"])
        client.put(f"{SOURCES}/dnb/fork", json={"timeout_seconds": 9.0}, headers=admin["headers"])

        newest = _history(client, admin)[0]

        assert (newest["action"], newest["subject"], newest["actor_name"]) == (
            "fork_edited",
            "dnb",
            admin["user"]["username"],
        )
        assert (newest["before"], newest["after"]) == ({"timeout_seconds": 8.0}, {"timeout_seconds": 9.0})

    def test_a_reorder_is_recorded_once_and_an_unchanged_save_not_at_all(self, client, admin):
        moved = {"catalogue_sources": [{"source": "oenb", "enabled": True}]}
        client.put("/api/settings", json=moved, headers=admin["headers"])
        client.put("/api/settings", json=moved, headers=admin["headers"])

        assert [event["action"] for event in _history(client, admin)] == ["plan_changed"]

    def test_a_pick_and_a_drop_are_recorded_once_each_with_the_address(self, client, admin):
        for _ in range(2):
            client.put("/api/settings/catalogue-registry/csic", headers=admin["headers"])
        for _ in range(2):
            client.delete("/api/settings/catalogue-registry/csic", headers=admin["headers"])

        dropped, picked = _history(client, admin)
        assert (picked["action"], dropped["action"]) == ("picked", "dropped")
        assert picked["after"] == dropped["before"]
        assert set(picked["after"]) == {"name", "base_url"}

    @pytest.mark.parametrize(
        "stored",
        [
            pytest.param("not json", id="not JSON"),
            pytest.param("[1, 2]", id="a list"),
            pytest.param("[" * 8191, id="nested as deep as the column admits"),
        ],
    )
    def test_a_restored_side_it_cannot_read_as_an_object_is_drawn_as_none(self, client, admin, db, stored):
        db.add(
            CatalogueRosterEvent(
                actor_name="restored",
                action=RosterAction.FORKED,
                subject="dnb",
                before_json=stored,
                after_json='{"timeout_seconds": 9.0}',
            )
        )
        db.commit()

        res = client.get(HISTORY, headers=admin["headers"])

        assert res.status_code == 200
        assert (res.json()[0]["before"], res.json()[0]["after"]) == (None, {"timeout_seconds": 9.0})


def test_a_typed_key_this_library_does_not_hold_is_a_404_at_the_test(client, admin):
    res = client.post(f"{SOURCES}/added_0123abcd/test", json={}, headers=admin["headers"])
    assert res.status_code == 404
