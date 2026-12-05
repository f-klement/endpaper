"""A copy's existing number through the API: recording it on the copy, and the
desk, the maintenance scan and the stocktake finding the copy by it.

The spelling is `accession.typed_code` (`tests/test_accession.py` and the
shared conformance cases); which copy `circulation.copies` names is
`tests/test_circulation.py`; a merge is `tests/test_folding.py`.
"""

import pytest

import accession

SHELF = "Shelf A"


def record(client, headers, book_id, value, **extra):
    body = {"existing_number": value} | extra
    return client.patch(f"/api/books/{book_id}", json=body, headers=headers)


def recorded(client, headers, book_id, value) -> None:
    res = record(client, headers, book_id, value)
    assert res.status_code == 200, res.text


def scanned(client, headers, code):
    return client.get("/api/books/scanned", params={"code": code}, headers=headers)


def book_ids(res) -> list[int]:
    return [copy["book_id"] for copy in res.json()]


class TestRecordingIt:
    def test_a_number_is_stored_upper_cased(self, client, admin, make_book):
        book = make_book(admin["headers"])

        res = record(client, admin["headers"], book["id"], " k-12/b ")

        assert (res.status_code, res.json()["existing_number"]) == (200, "K-12/B")

    def test_a_blank_clears_it(self, client, admin, make_book):
        book = make_book(admin["headers"])
        recorded(client, admin["headers"], book["id"], "K-12")

        res = record(client, admin["headers"], book["id"], "  ")

        assert (res.status_code, res.json()["existing_number"]) == (200, None)

    def test_saving_the_copys_own_number_again_is_no_conflict(self, client, admin, make_book):
        book = make_book(admin["headers"])
        recorded(client, admin["headers"], book["id"], "K-12")

        assert record(client, admin["headers"], book["id"], "k-12").status_code == 200

    @pytest.mark.parametrize(
        "value",
        [
            pytest.param(accession.mint(47), id="a label"),
            pytest.param("200000470", id="a label with a wrong check digit"),
            pytest.param(accession.card_code(7), id="a card"),
            pytest.param("9780306406157", id="an isbn 13"),
            pytest.param("0306406152", id="an isbn 10"),
            pytest.param("41234567896", id="a card with a wrong check digit"),
            pytest.param("9780306406158", id="an isbn 13 with a wrong check digit"),
            pytest.param("0-306-40615-3", id="a hyphenated isbn 10 with a wrong check digit"),
            pytest.param("K 12", id="a space inside"),
            pytest.param("K--12", id="two separators together"),
            pytest.param("K" * (accession.EXISTING_NUMBER_MAX + 1), id="too long"),
        ],
    )
    def test_a_number_a_scan_would_misread_or_could_not_carry_is_422(self, client, admin, make_book, value):
        book = make_book(admin["headers"])

        res = record(client, admin["headers"], book["id"], value)

        assert res.status_code == 422, res.text
        stored = client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()
        assert stored["existing_number"] is None

    def test_a_number_another_copy_carries_is_409_and_nothing_is_written(self, client, admin, make_book):
        first = make_book(admin["headers"])
        second = make_book(admin["headers"])
        recorded(client, admin["headers"], first["id"], "K-12")

        res = record(client, admin["headers"], second["id"], "k-12", purchase_source="Changed")

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "existing_number_taken")
        after = client.get(f"/api/books/{second['id']}", headers=admin["headers"]).json()
        assert (after["existing_number"], after["purchase_source"]) == (None, None)

    def test_a_number_another_members_private_copy_carries_is_refused_too(
        self, client, admin, member, make_book
    ):
        """The index holds over every row, so two copies never share one whoever sees them."""
        private = make_book(admin["headers"], is_private=True)
        recorded(client, admin["headers"], private["id"], "K-12")
        mine = make_book(member["headers"])

        assert record(client, member["headers"], mine["id"], "K-12").status_code == 409

    def test_a_trashed_copys_number_is_refused_so_its_restore_never_is(self, client, admin, make_book):
        trashed = make_book(admin["headers"])
        recorded(client, admin["headers"], trashed["id"], "K-12")
        assert client.delete(f"/api/books/{trashed['id']}", headers=admin["headers"]).status_code == 204

        assert record(client, admin["headers"], make_book(admin["headers"])["id"], "K-12").status_code == 409


class TestFindingACopyByIt:
    def test_a_maintenance_scan_finds_the_copy_however_it_is_cased(self, client, admin, make_book):
        book = make_book(admin["headers"])
        recorded(client, admin["headers"], book["id"], "K-12")

        res = scanned(client, admin["headers"], "k-12")

        assert (res.status_code, book_ids(res)) == (200, [book["id"]])

    def test_a_well_shaped_number_nobody_carries_answers_the_empty_list(self, client, admin):
        """Shape decides the 400, never data, so a private copy's number reads as nobody's."""
        res = scanned(client, admin["headers"], "K-12")

        assert (res.status_code, res.json()) == (200, [])

    def test_another_members_private_copy_answers_the_empty_list(self, client, admin, member, make_book):
        private = make_book(admin["headers"], is_private=True)
        recorded(client, admin["headers"], private["id"], "K-12")
        assert book_ids(scanned(client, admin["headers"], "K-12")) == [private["id"]]

        res = scanned(client, member["headers"], "K-12")

        assert (res.status_code, res.json()) == (200, [])

    def test_a_desk_return_scanned_by_it_closes_the_loan(self, client, admin, make_book):
        book = make_book(admin["headers"])
        recorded(client, admin["headers"], book["id"], "K-12")
        lent = client.post(
            "/api/loans", json={"book_id": book["id"], "loaned_to_name": "Kim"}, headers=admin["headers"]
        )
        assert lent.status_code == 201, lent.text

        res = client.post("/api/loans/desk/return", json={"scanned": "k-12\n"}, headers=admin["headers"])

        assert res.status_code == 200, res.text
        assert (res.json()["outcome"], res.json()["copies"][0]["is_out"]) == ("done", False)

    def test_a_stocktake_matches_the_copy_by_it_as_by_its_label(self, client, member, make_book):
        """Filed elsewhere, so the report says how the scan matched it."""
        book = make_book(member["headers"], location="Shelf B")
        recorded(client, member["headers"], book["id"], "K-12")
        started = client.post("/api/stocktakes", json={"location": SHELF}, headers=member["headers"])
        stocktake_id = started.json()["id"]
        sighting = {"scanned": "k-12", "seen_at": "2026-11-27T10:00:00Z", "client_id": "s0"}
        pushed = client.post(
            f"/api/stocktakes/{stocktake_id}/sightings",
            json={"sightings": [sighting]},
            headers=member["headers"],
        )
        assert pushed.status_code == 200, pushed.text

        closed = client.post(f"/api/stocktakes/{stocktake_id}/close", headers=member["headers"])
        report = closed.json()["report"]

        matched = {copy["book_id"]: copy["matched_by"] for copy in report["unexpected"]}
        assert (matched, report["unknown"]) == ({book["id"]: "label"}, [])


#: Codes a scanner misread: a label's, a card's and an ISBN's shape with a wrong
#: check digit. No copy may carry one, so each stays unreadable at the desk.
MISREAD = [
    pytest.param("200000470", id="a label with a wrong check digit"),
    pytest.param("41234567896", id="a card with a wrong check digit"),
    pytest.param("9780306406158", id="an isbn 13 with a wrong check digit"),
    pytest.param("0-306-40615-3", id="a hyphenated isbn 10 with a wrong check digit"),
]


class TestAMisreadCodeStaysUnreadable:
    """The check digit's purpose: a misread code is "scan again", never looked up as an old number."""

    @pytest.mark.parametrize("code", MISREAD)
    def test_a_maintenance_scan_of_it_is_400(self, client, admin, code):
        assert scanned(client, admin["headers"], code).status_code == 400

    @pytest.mark.parametrize("code", MISREAD)
    def test_a_desk_scan_of_it_is_400(self, client, admin, code):
        res = client.post("/api/loans/desk/return", json={"scanned": code}, headers=admin["headers"])

        assert res.status_code == 400
