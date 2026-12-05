"""The typed catalogue routes, and a restore switching every typed catalogue off.

The base URLs are address literals or a name the resolver double answers, so no
test here resolves a real name.
"""

import json
from collections.abc import Sequence

import pytest
from sqlalchemy import inspect, select

import fetch
import roster_log
import settings_store
from enums import RosterAction, SettingKey
from models import CatalogueRosterEvent, CatalogueTarget
from settings_store import set_value

BASE = "/api/settings/added-catalogues"

#: A public address literal: it reaches no resolver, and the typed door admits it.
PUBLIC_URL = "https://93.184.216.34/sru"

PAYLOAD = {
    "label": "A regional union catalogue",
    "base_url": PUBLIC_URL,
    "transport": "sru",
    "reader": "marc_plain",
    "timeout_seconds": 5.0,
    "sru_version": "1.2",
    "query_language": "cql",
    "record_schema": "marcxml",
    "isbn_index": "bath.isbn",
}


@pytest.fixture
def offered(db, monkeypatch) -> None:
    monkeypatch.setenv("ALLOW_TYPED_CATALOGUES", "true")
    set_value(db, SettingKey.LIBRARY_MODE, "true")


@pytest.fixture
def answering(monkeypatch) -> list[str]:
    """Make every name resolve to what the returned list holds, read at each lookup; empty, to nothing."""
    answers: list[str] = []

    async def resolver(host: str, port: int) -> Sequence[str]:
        if not answers:
            raise OSError("no such name")
        return tuple(answers)

    monkeypatch.setattr(fetch, "system_resolver", resolver)
    return answers


def an_added(client, admin, **changed: object) -> dict:
    response = client.post(BASE, json=PAYLOAD | changed, headers=admin["headers"])
    assert response.status_code == 201, response.text
    return response.json()


class TestWhereTheRoutesExist:
    def test_the_list_is_404_while_the_flag_is_off(self, client, admin, db, monkeypatch):
        monkeypatch.delenv("ALLOW_TYPED_CATALOGUES", raising=False)
        set_value(db, SettingKey.LIBRARY_MODE, "true")

        assert client.get(BASE, headers=admin["headers"]).status_code == 404

    def test_the_list_is_404_outside_library_mode(self, client, admin, db, monkeypatch):
        monkeypatch.setenv("ALLOW_TYPED_CATALOGUES", "true")
        set_value(db, SettingKey.LIBRARY_MODE, "false")

        assert client.get(BASE, headers=admin["headers"]).status_code == 404

    def test_adding_is_404_while_the_flag_is_off(self, client, admin, db, monkeypatch):
        monkeypatch.delenv("ALLOW_TYPED_CATALOGUES", raising=False)
        set_value(db, SettingKey.LIBRARY_MODE, "true")

        assert client.post(BASE, json=PAYLOAD, headers=admin["headers"]).status_code == 404
        assert db.scalars(select(CatalogueTarget).where(CatalogueTarget.is_seeded.is_(False))).all() == []

    @pytest.mark.usefixtures("offered")
    def test_a_member_is_refused(self, client, member):
        assert client.get(BASE, headers=member["headers"]).status_code == 403


@pytest.mark.usefixtures("offered")
class TestAdding:
    def test_an_added_catalogue_is_listed_switched_on(self, client, admin):
        made = an_added(client, admin)

        listed = client.get(BASE, headers=admin["headers"]).json()

        assert [(each["key"], each["enabled"], each["base_url"]) for each in listed] == [
            (made["key"], True, PUBLIC_URL)
        ]

    @pytest.mark.parametrize(
        ("base_url", "code"),
        [
            ("ftp://93.184.216.34/sru", "scheme"),
            ("https://someone@93.184.216.34/sru", "credentials"),
            ("https://93.184.216.34/sru?x=1", "query"),
            ("https://93.184.216.34:25/sru", "port"),
            ("https://93.184.216.34 /sru", "unparseable"),
            ("http://169.254.169.254/latest", "not_public"),
            ("http://[::ffff:10.0.0.1]/sru", "not_public"),
            ("https://catalogue.example/sru", "unresolvable"),
        ],
    )
    def test_a_refused_address_is_a_400_carrying_its_code(self, client, admin, answering, base_url, code):
        response = client.post(BASE, json=PAYLOAD | {"base_url": base_url}, headers=admin["headers"])

        assert response.status_code == 400
        assert response.json()["detail"]["code"] == code

    def test_a_z3950_catalogue_is_a_400_until_its_probe_is_measured(self, client, admin):
        z3950 = {
            "transport": "z3950",
            "base_url": "z3950://catalogue.example:210/books",
            "sru_version": "",
            "query_language": None,
            "record_schema": "marc21",
            "isbn_index": "",
            "record_charset": "utf8",
        }

        response = client.post(BASE, json=PAYLOAD | z3950, headers=admin["headers"])

        assert (response.status_code, response.json()["detail"]["code"]) == (400, "z3950_unmeasured")

    def test_a_row_no_target_may_carry_is_a_400_coded_row(self, client, admin):
        response = client.post(BASE, json=PAYLOAD | {"reader": "dublin_core"}, headers=admin["headers"])

        assert (response.status_code, response.json()["detail"]["code"]) == (400, "row")

    def test_a_record_schema_outside_the_tables_charset_is_a_422(self, client, admin):
        response = client.post(BASE, json=PAYLOAD | {"record_schema": "marc xml"}, headers=admin["headers"])

        assert response.status_code == 422


@pytest.mark.usefixtures("offered")
class TestSwitchingAndRemoving:
    def test_switching_on_again_reruns_the_address_checks(self, client, admin, answering):
        answering.append("93.184.216.34")
        made = an_added(client, admin, base_url="https://catalogue.example/sru")
        client.patch(f"{BASE}/{made['key']}", json={"enabled": False}, headers=admin["headers"])
        answering[:] = ["10.0.0.1"]

        response = client.patch(f"{BASE}/{made['key']}", json={"enabled": True}, headers=admin["headers"])

        assert (response.status_code, response.json()["detail"]["code"]) == (400, "not_public")
        assert client.get(BASE, headers=admin["headers"]).json()[0]["enabled"] is False

    def test_a_key_that_is_not_typed_is_404(self, client, admin):
        response = client.patch(f"{BASE}/dnb", json={"enabled": False}, headers=admin["headers"])

        assert response.status_code == 404

    def test_removing_an_unknown_typed_key_is_404(self, client, admin):
        assert client.delete(f"{BASE}/added_00000000", headers=admin["headers"]).status_code == 404

    def test_removing_drops_it_from_the_list(self, client, admin):
        made = an_added(client, admin)

        assert client.delete(f"{BASE}/{made['key']}", headers=admin["headers"]).status_code == 204
        assert client.get(BASE, headers=admin["headers"]).json() == []


class _HistoryRefused(Exception):
    """What a history that cannot take the restore event raises, provoked on purpose."""


class _AfterTheCommit(Exception):
    """What the first step after a restore's commit raises, provoked on purpose."""


@pytest.mark.usefixtures("offered")
class TestARestore:
    def _restored(self, client, admin) -> None:
        archive = client.get("/api/backup", headers=admin["headers"])
        assert archive.status_code == 200
        response = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", archive.content, "application/zip")},
            headers=admin["headers"],
        )
        assert response.status_code == 200, response.text

    def test_a_restored_typed_catalogue_arrives_switched_off(self, client, admin, db):
        made = an_added(client, admin)

        self._restored(client, admin)

        db.expire_all()
        assert db.get(CatalogueTarget, made["key"]).enabled is False

    def test_a_restore_is_recorded_naming_what_it_switched_off(self, client, admin, db):
        made = an_added(client, admin)

        self._restored(client, admin)

        last = db.scalars(select(CatalogueRosterEvent).order_by(CatalogueRosterEvent.id.desc())).first()
        assert (last.action, last.actor_name) == (RosterAction.RESTORED, admin["user"]["username"])
        assert last.after_json == f'{{"disabled": ["{made["key"]}"]}}'

    @pytest.mark.answers_500(raises=(_HistoryRefused,))
    def test_a_history_that_cannot_be_written_rolls_the_whole_restore_back(
        self, client, admin, db, monkeypatch
    ):
        an_added(client, admin)
        archive = client.get("/api/backup", headers=admin["headers"]).content
        later = an_added(client, admin, label="Added after the archive")

        def broken(*_args: object, **_kwargs: object) -> None:
            raise _HistoryRefused

        monkeypatch.setattr(roster_log, "record", broken)
        response = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", archive, "application/zip")},
            headers=admin["headers"],
        )
        assert response.status_code == 500

        # A restore committed before its event would have deleted this row.
        assert db.get(CatalogueTarget, later["key"]).enabled is True

    @pytest.mark.answers_500(raises=(_AfterTheCommit,))
    def test_a_restore_failing_after_its_commit_leaves_its_typed_rows_off(
        self, client, admin, db, monkeypatch
    ):
        made = an_added(client, admin)
        archive = client.get("/api/backup", headers=admin["headers"]).content

        def broken(*_args: object, **_kwargs: object) -> None:
            raise _AfterTheCommit

        # A step after `backup.restore` has committed.
        monkeypatch.setattr(settings_store, "seal_plaintext_secrets", broken)
        response = client.post(
            "/api/backup/restore",
            params={"confirm": True},
            files={"file": ("backup.zip", archive, "application/zip")},
            headers=admin["headers"],
        )
        assert response.status_code == 500

        assert db.get(CatalogueTarget, made["key"]).enabled is False

    def test_a_restore_writes_exactly_one_restored_event(self, client, admin, db):
        an_added(client, admin)

        self._restored(client, admin)

        restored = db.scalars(
            select(CatalogueRosterEvent).where(CatalogueRosterEvent.action == RosterAction.RESTORED)
        ).all()
        assert len(restored) == 1

    def test_an_archive_with_more_typed_rows_than_one_event_names_still_arrives_switched_off(
        self, client, admin, db
    ):
        # 460 keys are past the history's snapshot bound when every one is named.
        made = an_added(client, admin)
        row = db.get(CatalogueTarget, made["key"])
        fields = {column.key: getattr(row, column.key) for column in inspect(CatalogueTarget).column_attrs}
        db.add_all(CatalogueTarget(**(fields | {"source": f"added_{n:08x}"})) for n in range(1, 460))
        db.commit()

        self._restored(client, admin)

        db.expire_all()
        still_on = db.scalars(
            select(CatalogueTarget.source).where(
                CatalogueTarget.is_seeded.is_(False), CatalogueTarget.enabled.is_(True)
            )
        ).all()
        assert still_on == []
        last = db.scalars(select(CatalogueRosterEvent).order_by(CatalogueRosterEvent.id.desc())).first()
        assert last.action == RosterAction.RESTORED
        assert json.loads(last.after_json)["and_more"] == 360
