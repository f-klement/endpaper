"""The admin's editor for lendable files: the gates, the refusals and the attestation.

The path rule and the concurrency rule are `tests/test_digital_copies.py`.
"""

import pytest

import settings_store
from enums import SettingKey
from tests.helpers import licensed

OPEN = {"basis": "open_licence", "licence_id": "CC-BY-4.0"}


@pytest.fixture
def library_mode(db) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")


@pytest.fixture
def store(tmp_path, monkeypatch):
    root = tmp_path / "store"
    (root / "pd").mkdir(parents=True)
    (root / "pd" / "faust.epub").write_bytes(b"PK")
    monkeypatch.setenv("LENDING_STORE_DIR", str(root))
    return root


@pytest.fixture
def ebook(make_book, admin):
    return make_book(admin["headers"], title="Faust", format="ebook")


def put(client, headers, book_id, **body):
    body = {"store_path": "pd/faust.epub"} | body
    return client.put(f"/api/digital-copies/{book_id}", json=body, headers=headers)


@pytest.mark.usefixtures("library_mode", "store")
class TestTheAdminRecordsAFile:
    def test_an_open_licence_file_is_lendable_without_limit(self, client, admin, ebook):
        body = put(client, admin["headers"], ebook["id"], rights=OPEN).json()

        assert body["lendable"] is True
        assert body["concurrent_loans"] is None
        assert body["rights"]["attested_by"] == "admin"

    def test_a_file_with_no_basis_is_recorded_and_not_lendable(self, client, admin, ebook):
        body = put(client, admin["headers"], ebook["id"]).json()

        assert (body["lendable"], body["concurrent_loans"], body["rights"]) == (False, 0, None)

    def test_a_licensed_file_lends_one_loan_per_copy_held(self, client, admin, ebook):
        rights = {"basis": "licensed", "copies_held": 3}
        assert put(client, admin["headers"], ebook["id"], rights=rights).json()["concurrent_loans"] == 3

    def test_a_rewritten_path_keeps_the_first_attestation(self, client, admin, ebook):
        first = put(client, admin["headers"], ebook["id"], rights=OPEN).json()["rights"]["attested_at"]
        again = put(client, admin["headers"], ebook["id"], store_path="pd/./faust.epub", rights=OPEN).json()

        assert again["rights"]["attested_at"] == first
        assert again["store_path"] == "pd/faust.epub"

    def test_the_listing_holds_the_recorded_file(self, client, admin, ebook):
        put(client, admin["headers"], ebook["id"], rights=OPEN)
        body = client.get("/api/digital-copies", headers=admin["headers"]).json()
        assert [item["book_id"] for item in body["items"]] == [ebook["id"]]

    def test_a_withdrawn_file_is_gone(self, client, admin, ebook):
        put(client, admin["headers"], ebook["id"], rights=OPEN)
        url = f"/api/digital-copies/{ebook['id']}"
        assert client.delete(url, headers=admin["headers"]).status_code == 204
        assert client.get(f"/api/digital-copies/{ebook['id']}", headers=admin["headers"]).status_code == 404


@pytest.mark.usefixtures("library_mode", "store")
class TestARefusedFileWritesNothing:
    def test_a_path_out_of_the_store_is_refused(self, client, admin, ebook):
        res = put(client, admin["headers"], ebook["id"], store_path="../secret.epub")
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "outside_the_store")
        assert client.get(f"/api/digital-copies/{ebook['id']}", headers=admin["headers"]).status_code == 404

    def test_a_book_that_is_not_an_ebook_is_refused(self, client, admin, make_book):
        paperback = make_book(admin["headers"], format="paperback")
        assert put(client, admin["headers"], paperback["id"]).json()["detail"]["code"] == "not_an_ebook"

    def test_a_basis_without_its_qualifier_is_refused(self, client, admin, ebook):
        assert put(client, admin["headers"], ebook["id"], rights={"basis": "licensed"}).status_code == 422

    @pytest.mark.parametrize(
        "rights",
        [OPEN, {"basis": "licensed", "copies_held": 3}],
        ids=["open_licence", "licensed_rights_basis"],
    )
    def test_a_vendors_licensed_ebook_is_refused_a_file(self, client, admin, ebook, db, rights):
        """A record set's Book is an ebook whose file the vendor holds, so a
        file in the store is refused and nothing written, whatever its rights
        basis: the refusal keys off the Book, never off the basis `licensed`."""
        licensed(db, ebook["id"])

        res = put(client, admin["headers"], ebook["id"], rights=rights)

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "record_set_book")
        assert client.get(f"/api/digital-copies/{ebook['id']}", headers=admin["headers"]).status_code == 404


@pytest.mark.usefixtures("library_mode")
class TestNoStoreNoFile:
    def test_without_a_store_a_file_is_refused(self, client, admin, ebook, monkeypatch):
        monkeypatch.delenv("LENDING_STORE_DIR", raising=False)
        assert put(client, admin["headers"], ebook["id"]).json()["detail"]["code"] == "no_lending_store"
        store = client.get("/api/digital-copies/store", headers=admin["headers"]).json()
        assert store == {"configured": False}


class TestTheGates:
    @pytest.mark.usefixtures("store")
    def test_a_household_has_no_digital_copies(self, client, admin, ebook, db):
        assert put(client, admin["headers"], ebook["id"], rights=OPEN).status_code == 404

        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        assert put(client, admin["headers"], ebook["id"], rights=OPEN).status_code == 200

    @pytest.mark.usefixtures("library_mode", "store")
    def test_a_member_may_not_record_a_file(self, client, member, ebook):
        assert put(client, member["headers"], ebook["id"], rights=OPEN).status_code == 403

    @pytest.mark.usefixtures("library_mode", "store")
    def test_another_members_private_book_is_not_found(self, client, admin, member, make_book):
        hidden = make_book(member["headers"], format="ebook", is_private=True)
        assert put(client, admin["headers"], hidden["id"], rights=OPEN).status_code == 404

        own = make_book(admin["headers"], format="ebook", is_private=True)
        assert put(client, admin["headers"], own["id"], rights=OPEN).status_code == 200
