"""`GET /api/books/scanned`: what a maintenance scan resolves a code to.

The resolution itself is `circulation.copies`, tested in `tests/test_circulation.py`;
these pin what the route adds: the Shelf's privacy on the way out, every copy
whatever its ownership, and the 400.
"""

import accession
from enums import OwnershipStatus


def scanned(client, headers, code):
    return client.get("/api/books/scanned", params={"code": code}, headers=headers)


def label(client, headers, book_id):
    """The code on the copy's label: it was numbered when it was added owned."""
    return accession.mint(book_id)


def book_ids(res):
    return [copy["book_id"] for copy in res.json()]


class TestResolvingAScan:
    def test_a_label_answers_its_copy(self, client, admin, make_book):
        book = make_book(admin["headers"])
        code = label(client, admin["headers"], book["id"])

        res = scanned(client, admin["headers"], code)

        assert res.status_code == 200
        assert book_ids(res) == [book["id"]]

    def test_an_isbn_answers_its_copy(self, client, admin, make_book):
        book = make_book(admin["headers"], isbn="9780306406157")

        res = scanned(client, admin["headers"], "978-0-306-40615-7")

        assert book_ids(res) == [book["id"]]

    def test_a_copy_the_desk_cannot_lend_still_answers(self, client, admin, make_book):
        """Maintenance corrects a record whatever its status, unlike the desk."""
        book = make_book(admin["headers"], isbn="9780306406157", ownership=OwnershipStatus.NOT_OWNED)

        res = scanned(client, admin["headers"], "9780306406157")

        assert book_ids(res) == [book["id"]]

    def test_a_withdrawn_copy_still_answers_its_label(self, client, admin, make_book):
        """Withdrawn is reversible, so maintenance must reach the copy to reinstate it."""
        book = make_book(admin["headers"])
        code = label(client, admin["headers"], book["id"])
        withdraw = {"ownership": "withdrawn"}
        res = client.patch(f"/api/books/{book['id']}/ownership", json=withdraw, headers=admin["headers"])
        assert res.status_code == 200

        res = scanned(client, admin["headers"], code)

        assert book_ids(res) == [book["id"]]

    def test_another_members_private_copy_answers_the_empty_list(self, client, admin, member, make_book):
        """The same answer as a label nobody carries, so the scan confirms nothing.

        The owner's own scan answers the copy first, so the empty list below is
        the Shelf hiding it and not a label that was never assigned.
        """
        private = make_book(admin["headers"], is_private=True)
        code = label(client, admin["headers"], private["id"])
        assert book_ids(scanned(client, admin["headers"], code)) == [private["id"]]

        res = scanned(client, member["headers"], code)

        assert (res.status_code, res.json()) == (200, [])

    def test_an_unreadable_code_is_400(self, client, admin):
        assert scanned(client, admin["headers"], "not a code").status_code == 400
