"""The record set routes: an admin's, in library mode, and a load stepped by the page."""

import pytest

import record_sets
from enums import SettingKey
from settings_store import set_value
from tests.test_record_sets import a_record, a_set_file


@pytest.fixture
def library(db) -> None:
    set_value(db, SettingKey.LIBRARY_MODE, "true")


@pytest.fixture
def vendor_id(client, admin, library) -> int:
    res = client.post("/api/record-sets", json={"name": "Ebook Central"}, headers=admin["headers"])
    assert res.status_code == 201
    return res.json()["id"]


def upload(client, headers, record_set_id: int, content: bytes, path: str = "loads", **params):
    return client.post(
        f"/api/record-sets/{record_set_id}/{path}",
        params={"kind": "full"} | params,
        files={"file": ("set.xml", content, "application/xml")},
        headers=headers,
    )


class TestWhoMayUseThem:
    def test_a_member_is_refused(self, client, member, library):
        assert client.get("/api/record-sets", headers=member["headers"]).status_code == 403

    def test_outside_library_mode_an_admin_is_refused(self, client, admin):
        res = client.get("/api/record-sets", headers=admin["headers"])

        assert (res.status_code, res.json()["detail"]) == (403, "Record sets are a library mode feature.")


class TestTheSet:
    def test_sru_with_the_catalogue_switch_off_is_refused(self, client, admin, vendor_id):
        res = client.patch(f"/api/record-sets/{vendor_id}", json={"sru": True}, headers=admin["headers"])

        assert (res.status_code, res.json()["detail"]["code"]) == (400, record_sets.DOORS_NESTED)

    def test_a_name_another_set_holds_is_refused(self, client, admin, vendor_id):
        res = client.post("/api/record-sets", json={"name": "EBOOK central"}, headers=admin["headers"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, record_sets.NAME_TAKEN)

    def test_the_switches_turn_on_together_and_the_vendor_clears(self, client, admin, vendor_id):
        client.patch(f"/api/record-sets/{vendor_id}", json={"vendor": "ProQuest"}, headers=admin["headers"])

        res = client.patch(
            f"/api/record-sets/{vendor_id}",
            json={"published": True, "sru": True, "vendor": None},
            headers=admin["headers"],
        )

        assert {key: res.json()[key] for key in ("published", "sru", "oai", "vendor", "name")} == {
            "published": True,
            "sru": True,
            "oai": False,
            "vendor": None,
            "name": "Ebook Central",
        }

    def test_the_list_counts_books_on_the_shelf_and_withdrawn(self, client, admin, vendor_id):
        upload(client, admin["headers"], vendor_id, a_set_file(a_record("e1"), a_record("e2")))
        upload(client, admin["headers"], vendor_id, a_set_file(a_record("e1")))

        listed = client.get("/api/record-sets", headers=admin["headers"]).json()

        assert [(row["books"], row["withdrawn_books"]) for row in listed] == [(1, 1)]


class TestALoad:
    def test_is_stepped_until_the_page_stops_continuing(self, client, admin, vendor_id, monkeypatch):
        monkeypatch.setattr(record_sets, "CHUNK_RECORDS", 1)
        monkeypatch.setattr(record_sets, "STEP_SECONDS", 0)

        step = upload(client, admin["headers"], vendor_id, a_set_file(a_record("e1"), a_record("e2"))).json()
        while step["truncated"]:
            step = client.post(
                f"/api/record-sets/{vendor_id}/loads/{step['load']['id']}/continue", headers=admin["headers"]
            ).json()

        assert (step["load"]["added"], step["load"]["position"], step["load"]["finished_at"] is not None) == (
            2,
            2,
            True,
        )

    def test_a_second_load_while_one_runs_is_409(self, client, admin, vendor_id):
        with record_sets.one_load(vendor_id):
            res = upload(client, admin["headers"], vendor_id, a_set_file(a_record("e1")))

        assert (res.status_code, res.json()["detail"]["code"]) == (409, record_sets.LOAD_RUNNING)

    def test_continuing_a_load_of_another_set_is_404(self, client, admin, vendor_id):
        step = upload(client, admin["headers"], vendor_id, a_set_file(a_record("e1"))).json()
        other = client.post("/api/record-sets", json={"name": "Other"}, headers=admin["headers"]).json()["id"]

        res = client.post(
            f"/api/record-sets/{other}/loads/{step['load']['id']}/continue", headers=admin["headers"]
        )

        assert res.status_code == 404

    def test_a_file_past_the_ordinary_upload_cap_reaches_the_route(self, client, admin, vendor_id):
        """The middleware's cap for these two routes is the set file's, not the 5 MB one."""
        padding = " " * (6 * 1024 * 1024)
        content = a_set_file(a_record("e1", "Stoner") + padding)

        res = upload(client, admin["headers"], vendor_id, content)

        assert (res.status_code, res.json()["load"]["added"]) == (200, 1)

    def test_neither_a_file_nor_a_folder_file_is_refused(self, client, admin, vendor_id):
        res = client.post(
            f"/api/record-sets/{vendor_id}/loads", params={"kind": "full"}, headers=admin["headers"]
        )

        assert (res.status_code, res.json()["detail"]) == (
            400,
            "Send a file or name one in the record set folder, not both.",
        )

    def test_a_folder_file_is_listed_and_loaded(self, client, admin, vendor_id, tmp_path, monkeypatch):
        monkeypatch.setenv("RECORD_SET_DIR", str(tmp_path))
        (tmp_path / "full.xml").write_bytes(a_set_file(a_record("e1")))

        listed = client.get("/api/record-sets/folder", headers=admin["headers"]).json()
        res = client.post(
            f"/api/record-sets/{vendor_id}/loads",
            params={"kind": "full", "folder_file": "full.xml"},
            headers=admin["headers"],
        )

        assert listed == {"mounted": True, "files": ["full.xml"]}
        assert (res.json()["load"]["source"], res.json()["load"]["added"]) == ("folder", 1)

    def test_a_preview_writes_nothing(self, client, admin, vendor_id):
        res = upload(
            client, admin["headers"], vendor_id, a_set_file(a_record("e1", "Stoner")), path="preview"
        )
        loads = client.get(f"/api/record-sets/{vendor_id}/loads", headers=admin["headers"]).json()

        assert (res.json()["would_add"], res.json()["rows"][0]["title"], loads) == (1, "Stoner", [])


class TestDeletingASet:
    @staticmethod
    def delete(client, admin, record_set_id: int):
        return client.delete(f"/api/record-sets/{record_set_id}", headers=admin["headers"])

    def test_it_is_refused_while_a_book_of_it_is_on_the_shelf(self, client, admin, vendor_id):
        upload(client, admin["headers"], vendor_id, a_set_file(a_record("e1")))

        res = self.delete(client, admin, vendor_id)

        assert (res.status_code, res.json()["detail"]["code"]) == (409, record_sets.SET_HAS_BOOKS)

    def test_it_is_refused_while_a_withdrawn_book_of_it_is_in_the_trash(self, client, admin, vendor_id):
        upload(client, admin["headers"], vendor_id, a_set_file(a_record("e1")))
        client.delete(f"/api/books/record-sets/{vendor_id}", headers=admin["headers"])

        res = self.delete(client, admin, vendor_id)

        assert (res.status_code, res.json()["detail"]["code"]) == (409, record_sets.SET_HAS_BOOKS)

    def test_it_is_refused_while_a_load_of_it_runs(self, client, admin, vendor_id):
        with record_sets.one_load(vendor_id):
            res = self.delete(client, admin, vendor_id)

        assert (res.status_code, res.json()["detail"]["code"]) == (409, record_sets.LOAD_RUNNING)

    def test_it_succeeds_once_its_books_are_withdrawn_and_purged(self, client, admin, vendor_id):
        upload(client, admin["headers"], vendor_id, a_set_file(a_record("e1")))
        client.delete(f"/api/books/record-sets/{vendor_id}", headers=admin["headers"])
        client.delete(f"/api/books/record-sets/{vendor_id}/trash", headers=admin["headers"])

        res = self.delete(client, admin, vendor_id)

        assert (res.status_code, client.get("/api/record-sets", headers=admin["headers"]).json()) == (204, [])

    @staticmethod
    def spooled(load_id: int) -> list[str]:
        """The files a load keeps, read off the one spool directory: no tree is walked."""
        spool = record_sets.SPOOL_DIR.iterdir()
        return [path.name for path in spool if path.name.split(".")[0] == str(load_id)]

    def test_it_takes_the_files_a_load_cut_short_kept(self, client, admin, vendor_id, monkeypatch):
        monkeypatch.setattr(record_sets, "CHUNK_RECORDS", 1)
        monkeypatch.setattr(record_sets, "STEP_SECONDS", 0)
        step = upload(client, admin["headers"], vendor_id, a_set_file(a_record("e1"), a_record("e2"))).json()
        assert step["truncated"]
        assert self.spooled(step["load"]["id"])
        client.delete(f"/api/books/record-sets/{vendor_id}", headers=admin["headers"])
        client.delete(f"/api/books/record-sets/{vendor_id}/trash", headers=admin["headers"])

        self.delete(client, admin, vendor_id)

        assert self.spooled(step["load"]["id"]) == []


def _titles(client, headers, **params) -> list[str]:
    listing = client.get("/api/books", params=params, headers=headers).json()
    return [book["title"] for book in listing["items"]]


class TestHomesListing:
    """Owner Q383: a set's Books stay off Home's listing until the admin lists them there."""

    @pytest.fixture
    def loaded(self, client, admin, vendor_id) -> None:
        upload(client, admin["headers"], vendor_id, a_set_file(a_record("e1", "Licensed")))
        client.post("/api/books", json={"title": "Printed"}, headers=admin["headers"])

    def test_leaves_a_sets_books_out_by_default(self, client, admin, loaded):
        assert _titles(client, admin["headers"]) == ["Printed"]

    def test_lists_them_under_the_licensed_filter(self, client, admin, loaded):
        assert _titles(client, admin["headers"], ownership="licensed") == ["Licensed"]

    def test_lists_them_once_the_admin_turns_the_switch_on(self, client, admin, loaded):
        client.put("/api/settings", json={"home_lists_record_sets": True}, headers=admin["headers"])

        assert _titles(client, admin["headers"]) == ["Licensed", "Printed"]


class TestThePublicRecord:
    def test_of_a_published_sets_book_says_online_and_carries_the_note_and_link(
        self, client, admin, vendor_id, db
    ):
        set_value(db, SettingKey.PUBLIC_CATALOGUE_ENABLED, "true")
        client.patch(
            f"/api/record-sets/{vendor_id}",
            json={"published": True, "public_note": "Sign in with your library card."},
            headers=admin["headers"],
        )
        link = "https://vendor.example.org/e1"
        upload(client, admin["headers"], vendor_id, a_set_file(a_record("e1", url=link)))
        licensed = client.get("/api/books", params={"ownership": "licensed"}, headers=admin["headers"])
        [book] = licensed.json()["items"]

        record = client.get(f"/api/public/books/{book['id']}").json()

        urls = [row["url"] for row in record["online_links"]]
        online = (record["online_only"], record["online_note"], urls)
        assert online == (True, "Sign in with your library card.", [link])

    def test_of_a_printed_book_says_nothing_of_a_set(self, client, admin, library, db):
        set_value(db, SettingKey.PUBLIC_CATALOGUE_ENABLED, "true")
        book = client.post("/api/books", json={"title": "Printed"}, headers=admin["headers"]).json()

        record = client.get(f"/api/public/books/{book['id']}").json()

        assert (record["online_only"], record.get("online_note")) == (False, None)
