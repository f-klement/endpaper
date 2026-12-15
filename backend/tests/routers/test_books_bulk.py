"""One verb applied to a selection of books.

Every verb behind one endpoint, because they share the same three steps:
resolve what the caller may actually touch, apply, and report
updated/unchanged/skipped. The three-way count is the part worth pinning:
reporting a flat success would claim work that did not happen.
"""

from datetime import datetime
from enum import StrEnum
from typing import cast

import pytest
from sqlalchemy import func

import accession
import settings_store
from enums import BulkAction, RightsBasis, SettingKey
from models import Book, DigitalCopy, Tag, TallyMonth
from routers import books as books_router
from tags import MAX_TAGS_PER_BOOK


def bulk(client, headers, book_ids, action, value=None):
    payload: dict = {"book_ids": book_ids, "action": action}
    if value is not None:
        payload["value"] = value
    return client.post("/api/books/bulk", json=payload, headers=headers)


@pytest.fixture
def fiction_id(client, admin) -> int:
    tags = client.get("/api/books/tags", headers=admin["headers"]).json()
    return next(t["id"] for t in tags if t["name"] == "Fiction")


class TestTagging:
    def test_tags_several_books(self, client, admin, make_book, fiction_id):
        first = make_book(admin["headers"], title="A")
        second = make_book(admin["headers"], title="B")

        res = bulk(client, admin["headers"], [first["id"], second["id"]], "add_tag", fiction_id)

        assert res.json() == {"updated": 2, "unchanged": 0, "skipped": 0}

    def test_a_book_that_already_has_it_is_unchanged(self, client, admin, make_book, fiction_id):
        book = make_book(admin["headers"])
        client.post(f"/api/books/{book['id']}/tags/{fiction_id}", headers=admin["headers"])

        res = bulk(client, admin["headers"], [book["id"]], "add_tag", fiction_id)

        assert res.json()["unchanged"] == 1
        assert res.json()["updated"] == 0

    def test_a_book_at_its_ceiling_is_counted_unchanged(self, client, admin, make_book, fiction_id, db):
        """A refusal and "it already had this tag" are different answers and this
        result has three buckets, the third of which the caller computes from the
        permission walk. So a full book is reported as the no change it is, the
        drop is logged, and a fourth bucket is a response shape change nobody has
        asked for."""
        book = make_book(admin["headers"])
        full = db.get(Book, book["id"])
        for index in range(MAX_TAGS_PER_BOOK):
            row = Tag(name=f"filler {index}", category="custom", is_predefined=False)
            db.add(row)
            full.tags.append(row)
        db.commit()

        res = bulk(client, admin["headers"], [book["id"]], "add_tag", fiction_id)

        assert res.json() == {"updated": 0, "unchanged": 1, "skipped": 0}

    def test_removes_a_tag(self, client, admin, make_book, fiction_id):
        book = make_book(admin["headers"])
        client.post(f"/api/books/{book['id']}/tags/{fiction_id}", headers=admin["headers"])

        res = bulk(client, admin["headers"], [book["id"]], "remove_tag", fiction_id)

        assert res.json()["updated"] == 1
        detail = client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()
        assert detail["tags"] == []

    def test_removing_a_tag_the_book_lacks_is_unchanged(self, client, admin, make_book, fiction_id):
        book = make_book(admin["headers"])
        res = bulk(client, admin["headers"], [book["id"]], "remove_tag", fiction_id)
        assert res.json()["unchanged"] == 1

    def test_an_unknown_tag_is_a_400(self, client, admin, make_book):
        """The id is in the body, so it is a 400, as `_checked_collection`
        answers for a collection id; an id in the path answers 404."""
        book = make_book(admin["headers"])
        assert bulk(client, admin["headers"], [book["id"]], "add_tag", 9999).status_code == 400

    def test_a_missing_tag_id_is_a_400(self, client, admin, make_book):
        book = make_book(admin["headers"])
        assert bulk(client, admin["headers"], [book["id"]], "add_tag").status_code == 400


class TestATagIdPastTheDatabasesRangeIsRefused:
    """`BulkRequest.value` is deliberately untyped, so this is the only bound.

    A Python int has no ceiling. `int(str(value))` accepted `2**63`, `db.get`
    raised `OverflowError` from inside the driver, and the member got a
    **500** for a number they typed. The comment on `BulkRequest.value` named
    this handler and `_checked_collection` as both doing the range check;
    only the second one did.

    400 is the answer an id no row can carry deserves, and is what an id that
    merely does not exist already gets: the test above pins 9999.
    """

    #: One past the largest value SQLite stores in an INTEGER column.
    TOO_BIG = 9_223_372_036_854_775_808

    @pytest.mark.parametrize("action", ["add_tag", "remove_tag"])
    def test_a_tag_id_past_the_range_is_a_400_not_a_500(self, client, admin, make_book, action: str):
        """Both verbs reach `_require_tag`, so both had the defect."""
        book = make_book(admin["headers"])

        res = bulk(client, admin["headers"], [book["id"]], action, self.TOO_BIG)

        assert res.status_code == 400, res.text

    def test_a_tag_at_the_largest_id_the_column_holds_is_still_applied(self, client, admin, make_book, db):
        """The boundary itself, and it needs a row to be worth anything.

        The first version of this asserted a refusal for `MAX_ROW_ID` with no such
        tag, which cannot see the bound at all: `<= MAX_ROW_ID` mutated to
        `< MAX_ROW_ID` passed every test in this file, because a refusal and a
        lookup that finds nothing answer with the identical body. A design
        critic caught it. Only a row that exists at the boundary tells the two
        apart, so this inserts one, through the session rather than the API
        because no route lets a caller choose an id.
        """
        from enums import TagCategory
        from models import Tag
        from schemas.common import MAX_ROW_ID

        book = make_book(admin["headers"])
        # `key` stays null: this is a tag the library invented, not a seeded one.
        db.add(Tag(id=MAX_ROW_ID, name="Edge", category=TagCategory.CUSTOM))
        db.commit()

        res = bulk(client, admin["headers"], [book["id"]], "add_tag", MAX_ROW_ID)

        assert res.status_code == 200, res.text
        assert res.json()["updated"] == 1

    def test_an_unused_id_at_the_boundary_is_the_ordinary_400(self, client, admin, make_book):
        """The other side of it: the bound refuses what the column cannot hold
        and nothing else, so the largest id it can hold reaches the lookup and
        gets the answer an unused id gets."""
        from schemas.common import MAX_ROW_ID

        book = make_book(admin["headers"])

        res = bulk(client, admin["headers"], [book["id"]], "add_tag", MAX_ROW_ID)

        assert res.status_code == 400, res.text

    def test_a_real_tag_id_still_works(self, client, admin, make_book, fiction_id):
        """The diagonal: the refusal must not be the only thing the guard does."""
        book = make_book(admin["headers"])

        res = bulk(client, admin["headers"], [book["id"]], "add_tag", fiction_id)

        assert res.status_code == 200, res.text
        assert res.json()["updated"] == 1


class TestStatus:
    def test_marks_several_as_read(self, client, admin, make_book):
        first = make_book(admin["headers"], title="A")
        second = make_book(admin["headers"], title="B")

        res = bulk(client, admin["headers"], [first["id"], second["id"]], "set_status", "read")

        assert res.json()["updated"] == 2

    def test_stamps_the_dates_like_the_single_book_route(self, client, admin, make_book):
        """A bulk "mark read" must produce the same dates as doing it one at a
        time would, or the two paths disagree about history."""
        book = make_book(admin["headers"])

        bulk(client, admin["headers"], [book["id"]], "set_status", "read")

        detail = client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()
        assert detail["my_finished_at"] is not None
        assert detail["my_started_at"] is not None

    def test_a_book_already_in_that_status_is_unchanged(self, client, admin, make_book):
        book = make_book(admin["headers"])
        client.put(f"/api/books/{book['id']}/status", json={"status": "read"}, headers=admin["headers"])

        res = bulk(client, admin["headers"], [book["id"]], "set_status", "read")

        assert res.json()["unchanged"] == 1

    def test_the_status_is_personal(self, client, admin, member, make_book):
        book = make_book(admin["headers"])
        bulk(client, admin["headers"], [book["id"]], "set_status", "read")

        seen_by_member = client.get(f"/api/books/{book['id']}", headers=member["headers"])

        assert seen_by_member.json()["my_status"] == "unread"

    def test_an_unknown_status_is_a_400(self, client, admin, make_book):
        book = make_book(admin["headers"])
        res = bulk(client, admin["headers"], [book["id"]], "set_status", "devoured")
        assert res.status_code == 400


class TestOwnershipAndLocation:
    def test_sets_ownership(self, client, admin, make_book):
        book = make_book(admin["headers"])

        res = bulk(client, admin["headers"], [book["id"]], "set_ownership", "not_owned")

        assert res.json()["updated"] == 1
        detail = client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()
        assert detail["ownership"] == "not_owned"

    def test_a_book_already_in_that_ownership_is_unchanged(self, client, admin, make_book):
        """Otherwise re-running a confirmation reports work it did not do, and
        confirming an imported shelf is exactly a re-run."""
        book = make_book(admin["headers"])

        res = bulk(client, admin["headers"], [book["id"]], "set_ownership", "owned")

        assert res.json() == {"updated": 0, "unchanged": 1, "skipped": 0}

    def test_a_copy_on_loan_is_left_out_of_a_withdrawal(self, client, admin, make_book, db):
        """`set_ownership` refuses the one copy; a selection leaves it and withdraws the rest."""
        out, shelved = make_book(admin["headers"], title="A"), make_book(admin["headers"], title="B")
        lent = {"book_id": out["id"], "loaned_to_name": "Kim"}
        assert client.post("/api/loans", json=lent, headers=admin["headers"]).status_code == 201

        res = bulk(client, admin["headers"], [out["id"], shelved["id"]], "set_ownership", "withdrawn")

        assert res.json() == {"updated": 1, "unchanged": 1, "skipped": 0}
        assert db.get(Book, out["id"]).ownership == "owned"

    def test_an_unknown_ownership_is_a_400(self, client, admin, make_book):
        book = make_book(admin["headers"])
        res = bulk(client, admin["headers"], [book["id"]], "set_ownership", "borrowed")
        assert res.status_code == 400

    def test_sets_a_location(self, client, admin, make_book):
        """The reason this verb exists: unpacking a box of books at once."""
        first = make_book(admin["headers"], title="A")
        second = make_book(admin["headers"], title="B")

        res = bulk(client, admin["headers"], [first["id"], second["id"]], "set_location", "Loft box 2")

        assert res.json()["updated"] == 2
        detail = client.get(f"/api/books/{first['id']}", headers=admin["headers"]).json()
        assert detail["location"] == "Loft box 2"

    def test_an_empty_location_clears_it(self, client, admin, make_book):
        book = make_book(admin["headers"])
        bulk(client, admin["headers"], [book["id"]], "set_location", "Loft")

        bulk(client, admin["headers"], [book["id"]], "set_location", "")

        detail = client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()
        assert detail["location"] is None

    def test_the_same_location_twice_is_unchanged(self, client, admin, make_book):
        book = make_book(admin["headers"])
        bulk(client, admin["headers"], [book["id"]], "set_location", "Loft")

        res = bulk(client, admin["headers"], [book["id"]], "set_location", "Loft")

        assert res.json()["unchanged"] == 1


class TestDelete:
    def test_removes_the_selection(self, client, admin, make_book):
        first = make_book(admin["headers"], title="A")
        second = make_book(admin["headers"], title="B")

        res = bulk(client, admin["headers"], [first["id"], second["id"]], "delete")

        assert res.json()["updated"] == 2
        assert client.get("/api/books", headers=admin["headers"]).json()["total"] == 0

    def test_another_members_private_book_survives(self, client, admin, member, make_book):
        private = make_book(admin["headers"], is_private=True)

        res = bulk(client, member["headers"], [private["id"]], "delete")

        assert res.json() == {"updated": 0, "unchanged": 0, "skipped": 1}
        assert client.get(f"/api/books/{private['id']}", headers=admin["headers"]).status_code == 200

    def test_a_copy_on_loan_is_left_out_of_the_trash_with_its_loan_open(self, client, admin, make_book, db):
        """`delete_book` refuses the one copy; a selection leaves it and trashes the rest."""
        from models import Loan

        out, shelved = make_book(admin["headers"], title="A"), make_book(admin["headers"], title="B")
        lent = {"book_id": out["id"], "loaned_to_name": "Kim"}
        assert client.post("/api/loans", json=lent, headers=admin["headers"]).status_code == 201

        res = bulk(client, admin["headers"], [out["id"], shelved["id"]], "delete")

        assert res.json() == {"updated": 1, "unchanged": 1, "skipped": 0}
        assert db.get(Book, out["id"]).deleted_at is None
        assert db.query(Loan).filter(Loan.book_id == out["id"]).one().returned_at is None

    def test_each_held_copy_trashed_is_counted_and_each_loan_of_its_file_ends_and_no_other(
        self, client, admin, member, make_book, db
    ):
        """The withdrawal count and the file loans' end are made once for the
        whole selection, so a selection of two must reach both Books, and the
        UPDATE must reach no Book outside it. The loans are read after a restore
        because the borrower's list hides a trashed Book's loan, ended or not."""
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        ebooks = [
            make_book(admin["headers"], title=title, format="ebook", ownership="owned") for title in "ABC"
        ]
        for ebook in ebooks:
            db.add(
                DigitalCopy(
                    book_id=ebook["id"],
                    store_path=f"{ebook['title']}.epub",
                    rights_basis=RightsBasis.LICENSED,
                    copies_held=1,
                    attested_at=datetime(2026, 11, 29),
                )
            )
        db.commit()
        loans = [
            client.post(f"/api/digital-loans/books/{ebook['id']}", headers=member["headers"]).json()["id"]
            for ebook in ebooks
        ]

        res = bulk(client, admin["headers"], [ebooks[0]["id"], ebooks[1]["id"]], "delete")

        assert res.json() == {"updated": 2, "unchanged": 0, "skipped": 0}
        db.expire_all()
        withdrawn = db.query(func.sum(TallyMonth.value)).filter(TallyMonth.measure == "withdrawn").scalar()
        for ebook in ebooks[:2]:
            restored = client.post(f"/api/books/{ebook['id']}/restore", headers=admin["headers"])
            assert restored.status_code == 200
        mine = client.get("/api/digital-loans/mine", headers=member["headers"]).json()["items"]
        assert (withdrawn, [item["id"] for item in mine]) == (2, [loans[2]])


def _detail(client, headers, book_id, field):
    return client.get(f"/api/books/{book_id}", headers=headers).json()[field]


class TestCopyDetails:
    """The batch edit of ticket 864: condition, lending, format, purchase source and date."""

    @pytest.mark.parametrize(
        ("action", "field", "value"),
        [
            ("set_condition", "condition", "poor"),
            ("set_lending", "lending", "never"),
            ("set_format", "format", "hardcover"),
            ("set_purchase_source", "purchase_source", "Oxfam, Cowley Road"),
            ("set_purchased_at", "purchased_at", "2024-05-01"),
        ],
    )
    def test_sets_the_detail_on_each_copy_and_counts_the_rest_unchanged(
        self, client, admin, make_book, action, field, value
    ):
        first = make_book(admin["headers"], title="A")
        second = make_book(admin["headers"], title="B")
        assert bulk(client, admin["headers"], [first["id"]], action, value).status_code == 200

        res = bulk(client, admin["headers"], [first["id"], second["id"]], action, value)

        assert res.json() == {"updated": 1, "unchanged": 1, "skipped": 0}
        assert _detail(client, admin["headers"], second["id"], field) == value

    @pytest.mark.parametrize(
        ("action", "field", "value"),
        [
            ("set_condition", "condition", "poor"),
            ("set_lending", "lending", "never"),
            ("set_format", "format", "hardcover"),
            ("set_purchase_source", "purchase_source", "Oxfam"),
            ("set_purchased_at", "purchased_at", "2024-05-01"),
        ],
    )
    def test_an_empty_value_clears_it(self, client, admin, make_book, action, field, value):
        book = make_book(admin["headers"])
        bulk(client, admin["headers"], [book["id"]], action, value)

        res = bulk(client, admin["headers"], [book["id"]], action, "")

        assert res.json()["updated"] == 1
        assert _detail(client, admin["headers"], book["id"], field) is None

    @pytest.mark.parametrize(
        ("action", "value"),
        [
            ("set_condition", "mint"),
            ("set_lending", "sometimes"),
            ("set_format", "scroll"),
            ("set_purchased_at", "2024-13-01"),
            ("set_purchase_source", "x" * 121),
        ],
    )
    def test_a_value_the_detail_cannot_hold_is_a_400(self, client, admin, make_book, action, value):
        book = make_book(admin["headers"])

        res = bulk(client, admin["headers"], [book["id"]], action, value)

        assert res.status_code == 400, res.text


def select(client, headers, codes):
    return client.post("/api/books/bulk/selection", json={"codes": codes}, headers=headers)


class TestAScannedListBecomesASelection:
    def test_labels_and_isbns_name_their_copies_in_list_order(self, client, admin, make_book):
        labelled = make_book(admin["headers"], ownership="owned")
        by_isbn = make_book(admin["headers"], isbn="9780306406157")

        res = select(client, admin["headers"], ["978-0-306-40615-7", accession.mint(labelled["id"])])

        assert res.json() == {"book_ids": [by_isbn["id"], labelled["id"]], "unknown": []}

    def test_an_existing_number_names_its_copy(self, client, admin, make_book):
        book = make_book(admin["headers"])
        number = {"existing_number": "K12"}
        res = client.patch(f"/api/books/{book['id']}", json=number, headers=admin["headers"])
        assert res.status_code == 200, res.text

        assert select(client, admin["headers"], ["k12"]).json()["book_ids"] == [book["id"]]

    def test_a_code_scanned_twice_selects_its_copy_once(self, client, admin, make_book):
        book = make_book(admin["headers"], ownership="owned")
        code = accession.mint(book["id"])

        res = select(client, admin["headers"], [code, code])

        assert res.json() == {"book_ids": [book["id"]], "unknown": []}

    def test_codes_naming_nothing_are_returned_verbatim_beside_the_rest(self, client, admin, make_book):
        book = make_book(admin["headers"], ownership="owned")

        res = select(client, admin["headers"], ["not a code", accession.mint(book["id"]), "NOBODY1"])

        assert res.json() == {"book_ids": [book["id"]], "unknown": ["not a code", "NOBODY1"]}

    def test_another_members_private_copy_reads_as_unknown(self, client, admin, member, make_book):
        private = make_book(admin["headers"], is_private=True, ownership="owned")
        code = accession.mint(private["id"])
        assert select(client, admin["headers"], [code]).json()["book_ids"] == [private["id"]]

        res = select(client, member["headers"], [code])

        assert res.json() == {"book_ids": [], "unknown": [code]}

    def test_an_isbn_whose_only_copy_is_another_members_private_one_reads_as_unknown(
        self, client, admin, member, make_book
    ):
        make_book(admin["headers"], isbn="9780306406157", is_private=True)

        res = select(client, member["headers"], ["9780306406157"])

        assert res.json() == {"book_ids": [], "unknown": ["9780306406157"]}

    def test_an_isbn_selects_the_visible_copy_and_not_another_members_private_one(
        self, client, admin, member, make_book, db
    ):
        public = make_book(admin["headers"], isbn="9780306406157")
        private = make_book(admin["headers"], is_private=True)
        db.get(Book, private["id"]).instance = db.get(Book, public["id"]).instance
        db.commit()

        res = select(client, member["headers"], ["9780306406157"])

        assert res.json() == {"book_ids": [public["id"]], "unknown": []}

    def test_each_isbn_of_a_list_names_only_its_own_copies(self, client, admin, make_book):
        held = make_book(admin["headers"], isbn="9780306406157")

        res = select(client, admin["headers"], ["9780306406157", "9780141036144"])

        assert res.json() == {"book_ids": [held["id"]], "unknown": ["9780141036144"]}

    def test_a_code_longer_than_any_scan_is_unknown_and_the_rest_still_select(self, client, admin, make_book):
        book = make_book(admin["headers"], ownership="owned")
        code = accession.mint(book["id"])
        run_together = code * 8

        res = select(client, admin["headers"], [run_together, code])

        assert res.json() == {"book_ids": [book["id"]], "unknown": [run_together]}

    def test_an_empty_list_is_rejected(self, client, admin):
        assert select(client, admin["headers"], []).status_code == 422


class TestPermissionsAndCounts:
    def test_an_unknown_id_is_skipped_not_an_error(self, client, admin, make_book):
        book = make_book(admin["headers"])

        res = bulk(client, admin["headers"], [book["id"], 9999], "set_ownership", "owned")

        assert res.json()["skipped"] == 1

    def test_skipped_does_not_distinguish_absent_from_forbidden(self, client, admin, member, make_book):
        """Reporting which of the two it was would disclose that a private book
        with that id exists."""
        private = make_book(admin["headers"], is_private=True)

        absent = bulk(client, member["headers"], [9999], "set_ownership", "owned").json()
        forbidden = bulk(client, member["headers"], [private["id"]], "set_ownership", "owned").json()

        assert absent == forbidden

    def test_any_member_may_act_on_a_public_book(self, client, admin, member, make_book):
        book = make_book(admin["headers"])
        res = bulk(client, member["headers"], [book["id"]], "set_ownership", "not_owned")
        assert res.json()["updated"] == 1

    def test_an_empty_selection_is_rejected(self, client, admin):
        assert bulk(client, admin["headers"], [], "delete").status_code == 422

    def test_too_many_ids_are_rejected(self, client, admin):
        assert bulk(client, admin["headers"], list(range(1, 502)), "delete").status_code == 422

    def test_an_unknown_action_is_rejected(self, client, admin, make_book):
        book = make_book(admin["headers"])
        assert bulk(client, admin["headers"], [book["id"]], "incinerate").status_code == 422

    def test_requires_authentication(self, client):
        assert client.post("/api/books/bulk", json={"book_ids": [1], "action": "delete"}).status_code == 401

    def test_the_path_is_not_read_as_a_book_id(self, client, admin, make_book):
        book = make_book(admin["headers"])
        res = bulk(client, admin["headers"], [book["id"]], "set_ownership", "owned")
        assert res.status_code == 200


class TestEveryVerbHasAHandler:
    """The dispatch table against the enum, which mypy will not pair by itself.

    `_BULK_HANDLERS[payload.action]` is a bare subscript over a dict literal,
    and mypy exhaustiveness checks a `match` rather than a dict. `_dispatch_table`
    refuses to build a table that disagrees with the enum; these are the rule it
    applies, driven with a synthetic enum so both directions are visible.
    """

    def test_the_table_and_the_enum_agree(self):
        """The live pairing, red the day a member lands without one."""
        assert set(books_router._BULK_HANDLERS) == set(BulkAction)

    def test_a_verb_with_no_handler_is_reported(self):
        """The arm that matters: the member is a 500 to anybody who picks it."""

        class Verb(StrEnum):
            KEPT = "kept"
            ADDED = "added"

        assert books_router._undispatched({Verb.KEPT}, set(Verb)) == {Verb.ADDED}

    def test_a_handler_for_a_verb_that_is_gone_is_reported(self):
        """The other arm, which a containment check would pass. A handler no
        member reaches is a claim about a verb nobody can call."""

        class Verb(StrEnum):
            KEPT = "kept"
            REMOVED = "removed"

        assert books_router._undispatched(set(Verb), {Verb.KEPT}) == {Verb.REMOVED}

    def test_nothing_is_reported_when_the_two_agree(self):
        """The baseline. Without it both arms above score a pass they did not
        earn, because a check reporting everything reports those too."""

        class Verb(StrEnum):
            KEPT = "kept"

        assert books_router._undispatched(set(Verb), set(Verb)) == set()


def _verbs_plus_one() -> type[StrEnum]:
    """Every real verb, and one more. Built here, never routed.

    Derived from `BulkAction` rather than spelled out, so it is the shape of the
    day somebody adds a verb rather than a list that goes stale beside the enum.
    """
    members = {member.name: member.value for member in BulkAction}
    # `cast` because mypy reads the functional Enum API as a constructor call and
    # types the result as a member rather than as the class.
    return cast(type[StrEnum], StrEnum("VerbPlusOne", members | {"SET_SHELF_MARK": "set_shelf_mark"}))


class TestTheTableRefusesToBuild:
    """The refusal itself, which the pairing above cannot see.

    The table is built through `_dispatch_table`, so a check standing beside it
    is not what is being tested: these pin that the call raises rather than
    returning, and that the message names the member. Without them, deleting the
    `raise` inside `_dispatch_table` leaves the whole backend suite green, which
    is measured rather than supposed.
    """

    def test_it_builds_the_real_table(self):
        """The baseline arm. A function that raised whatever it was handed would
        pass the arms below and say nothing."""
        built = books_router._dispatch_table(dict(books_router._BULK_HANDLERS), set(BulkAction))

        assert built == books_router._BULK_HANDLERS

    def test_it_refuses_a_verb_with_no_handler_and_names_it(self):
        """The arm that matters: the member is a `KeyError` and a 500 to whoever
        picks it, and a refusal that does not say which member is one somebody
        deletes rather than answers."""
        verbs = _verbs_plus_one()
        handlers = {
            verb: books_router._BULK_HANDLERS[BulkAction(verb.value)]
            for verb in verbs
            if verb.value != "set_shelf_mark"
        }

        with pytest.raises(RuntimeError, match="set_shelf_mark"):
            books_router._dispatch_table(handlers, set(verbs))

    def test_it_refuses_a_handler_no_verb_reaches(self):
        """The other direction, which a containment check would pass. One member
        short on the other side, so the message can only name the one removed."""
        verbs = _verbs_plus_one()
        real = {verb for verb in verbs if verb.value != "set_shelf_mark"}
        handlers = {verb: books_router._BULK_HANDLERS[BulkAction(verb.value)] for verb in real}
        # `min` rather than a named verb: any member does, and naming one here
        # would put a verb literal in a class written not to hold any.
        gone = min(real)

        with pytest.raises(RuntimeError, match=gone.value):
            books_router._dispatch_table(handlers, real - {gone})

    def test_the_refusal_says_what_to_do_about_it(self):
        """A refusal naming a member and nothing else leaves the reader to guess
        which of the two files to edit."""
        verbs = _verbs_plus_one()
        handlers = {
            verb: books_router._BULK_HANDLERS[BulkAction(verb.value)]
            for verb in verbs
            if verb.value != "set_shelf_mark"
        }

        with pytest.raises(RuntimeError, match="BulkAction and the bulk dispatch table disagree") as raised:
            books_router._dispatch_table(handlers, set(verbs))

        assert "_BULK_HANDLERS" in str(raised.value)


#: Values a member can type that must not reach a driver, a column or a `db.get`
#: unexamined. Hostile in several directions rather than in bulk: one past what
#: the column holds, one below the first row id, one past every length bound,
#: one that parses as no id at all, and none at all.
_HOSTILE = [
    pytest.param(9_223_372_036_854_775_808, id="one_past_the_column"),
    pytest.param(-1, id="below_the_first_row_id"),
    pytest.param("x" * 1000, id="a_long_string"),
    pytest.param("", id="empty"),
    pytest.param(None, id="absent"),
]


class TestNoVerbTurnsAValueIntoA500:
    """Every verb against a hostile `value`, parametrised over `BulkAction`.

    **Driven off the enum, so it enumerates nothing.** An eighth verb is covered
    the day it is added, and that is the whole point: the completeness guards
    above see a member with no handler, and they cannot see a member added to
    both sides that reads `value` its own way with no bound. That is how
    `_require_tag` answered `2**63` with a 500 for months, recorded in
    `docs/decisions.md` under the guard that named two enforcers and had one.

    The assertion is `< 500` rather than a status per verb, because the verbs
    answer differently by design and each answer has a reason recorded at its
    own site. Pinning those here would copy every one of those decisions to one
    more place, and a landscape written out per verb goes stale the day a verb
    moves: the first draft of this docstring named six of them and got four
    wrong. What is pinned here is the exclusion, that none of the answers is a
    500.
    """

    @pytest.mark.parametrize("value", _HOSTILE)
    @pytest.mark.parametrize("action", list(BulkAction), ids=lambda action: action.value)
    def test_a_hostile_value_is_never_a_500(self, client, admin, make_book, action: BulkAction, value):
        book = make_book(admin["headers"])

        res = bulk(client, admin["headers"], [book["id"]], action.value, value)

        assert res.status_code < 500, res.text
