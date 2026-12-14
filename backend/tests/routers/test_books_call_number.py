"""A copy's own call number through the API: recording it, clearing it, a
second copy carrying one, and its spine falling due again.

What a label prints from it is `tests/test_labels.py`.
"""

from datetime import datetime

from models import Book

PRINTED = datetime(2026, 12, 1, 9, 0)


def record(client, headers, book_id, value, **extra):
    return client.patch(f"/api/books/{book_id}", json={"call_number": value} | extra, headers=headers)


class TestRecordingIt:
    def test_a_call_number_is_stored_on_one_line(self, client, admin, make_book):
        book = make_book(admin["headers"])

        res = record(client, admin["headers"], book["id"], "  823.92\nLEG ")

        assert (res.status_code, res.json()["call_number"]) == (200, "823.92 LEG")

    def test_a_blank_clears_it(self, client, admin, make_book):
        book = make_book(admin["headers"])
        record(client, admin["headers"], book["id"], "823.92")

        assert record(client, admin["headers"], book["id"], " ").json()["call_number"] is None

    def test_one_wider_than_the_column_is_422(self, client, admin, make_book):
        book = make_book(admin["headers"])

        assert record(client, admin["headers"], book["id"], "8" * 121).status_code == 422

    def test_a_second_copy_may_carry_its_own(self, client, admin, make_book):
        book = make_book(admin["headers"])

        res = client.post(
            f"/api/books/{book['id']}/copies", json={"call_number": "REF 823.92"}, headers=admin["headers"]
        )

        assert (res.status_code, res.json()["call_number"]) == (201, "REF 823.92")
        assert client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()["call_number"] is None


class TestTheSpineFallsDue:
    def _printed(self, db, book_id: int) -> Book:
        copy = db.get(Book, book_id)
        copy.spine_label_printed_at = copy.item_label_printed_at = PRINTED
        db.commit()
        return copy

    def test_a_new_call_number_clears_the_spine_stamp_and_leaves_the_item_stamp(
        self, client, admin, make_book, db
    ):
        copy = self._printed(db, make_book(admin["headers"])["id"])

        record(client, admin["headers"], copy.id, "823.92")
        db.refresh(copy)

        assert (copy.spine_label_printed_at, copy.item_label_printed_at) == (None, PRINTED)

    def test_saving_the_same_call_number_leaves_the_spine_stamp(self, client, admin, make_book, db):
        book = make_book(admin["headers"])
        record(client, admin["headers"], book["id"], "823.92")
        copy = self._printed(db, book["id"])

        record(client, admin["headers"], copy.id, "823.92", location="Shelf A")
        db.refresh(copy)

        assert copy.spine_label_printed_at == PRINTED


def heading(scheme: str, number: str) -> dict[str, str]:
    return {"scheme": scheme, "number": number}


def shelf_order(client, headers, sort: str) -> list[str]:
    return [
        row["title"]
        for row in client.get("/api/books", params={"sort": sort}, headers=headers).json()["items"]
    ]


class TestTheColumnSortsAsItReads:
    """Owner, Q354: the call number column sorts by what it draws, the shelf's
    prefix first, then the copy's own number, else the title's class number."""

    def test_an_own_number_files_in_place_of_the_class_number(self, client, admin, make_book):
        make_book(admin["headers"], title="Philosophy", classifications=[heading("ddc", "100")])
        apart = make_book(admin["headers"], title="Shelved apart", classifications=[heading("ddc", "900")])
        make_book(admin["headers"], title="Arts", classifications=[heading("ddc", "700")])
        record(client, admin["headers"], apart["id"], "500 APA")

        assert shelf_order(client, admin["headers"], "ddc") == ["Philosophy", "Shelved apart", "Arts"]

    def test_an_own_number_files_by_the_rule_that_recognises_it(self, client, admin, make_book):
        """`BF75` before `BF575` as Library of Congress files them, where text
        would put it after: the own number names no scheme and is filed anyway."""
        make_book(admin["headers"], title="Class BF575", classifications=[heading("lcc", "BF575")])
        apart = make_book(admin["headers"], title="Own BF75", classifications=[heading("lcc", "Z1")])
        record(client, admin["headers"], apart["id"], "BF75")

        assert shelf_order(client, admin["headers"], "lcc") == ["Own BF75", "Class BF575"]

    def test_the_prefix_leads_and_the_unprefixed_run_comes_first(self, client, admin, make_book):
        """`nullsfirst` is what puts the unprefixed run first on Postgres, which
        sorts NULL last on an ascending order; SQLite sorts it first already, so
        there only `nullslast` turns this red. The Postgres suite runs it nightly."""
        shelf = client.post("/api/collections", json={"name": "Reference"}, headers=admin["headers"]).json()
        client.put(
            f"/api/collections/{shelf['id']}/prefix",
            json={"call_number_prefix": "REF"},
            headers=admin["headers"],
        )
        make_book(
            admin["headers"],
            title="REF 100",
            classifications=[heading("ddc", "100")],
            collection_id=shelf["id"],
        )
        make_book(admin["headers"], title="900", classifications=[heading("ddc", "900")])
        make_book(admin["headers"], title="200", classifications=[heading("ddc", "200")])

        assert shelf_order(client, admin["headers"], "ddc") == ["200", "900", "REF 100"]


class TestAMemberSearchesByIt:
    """Owner, Q355: a member's own catalogue finds a copy by its own call
    number. The public catalogue's half is `tests/routers/test_public.py`."""

    def test_a_search_finds_the_copy_carrying_the_number(self, client, admin, make_book):
        apart = make_book(admin["headers"], title="Shelved apart")
        make_book(admin["headers"], title="Elsewhere")
        record(client, admin["headers"], apart["id"], "REF 920 SMI")

        res = client.get("/api/books", params={"q": "920 smi"}, headers=admin["headers"])

        assert [row["title"] for row in res.json()["items"]] == ["Shelved apart"]

    def test_another_members_private_copy_is_not_found_by_it(self, client, admin, member, make_book):
        """Rule 2 holds: the field searched is narrowed by the viewer's shelf."""
        private = make_book(member["headers"], title="Hidden", is_private=True)
        record(client, member["headers"], private["id"], "SECRET 1")

        res = client.get("/api/books", params={"q": "SECRET 1"}, headers=admin["headers"])

        assert res.json()["items"] == []
