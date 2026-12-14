"""Naming parts of the shelf, and what a name is allowed to do.

The rule every test here exists to protect is that a collection is **shelving,
and permission only when an admin marks it restricted**. An open or reserved
one groups books and hides none; a restricted one is seen by admins alone
(ticket 824). Either way the counts it serves are filtered by the same
predicate as everything else.
"""

from datetime import datetime

import pytest
from sqlalchemy.exc import IntegrityError

import circulation
from models import Book, Collection, FeeRule, Loan, LoanRule

NOW = datetime(2026, 3, 1, 9, 0)


def make_collection(client, headers, name):
    return client.post("/api/collections", json={"name": name}, headers=headers)


def collections(client, headers):
    return client.get("/api/collections", headers=headers)


def file_book(client, headers, book_id, collection_id):
    return client.patch(
        f"/api/books/{book_id}/collection",
        json={"collection_id": collection_id},
        headers=headers,
    )


class TestMakingOne:
    def test_any_member_can_make_one(self, client, member):
        res = make_collection(client, member["headers"], "Ebooks")

        assert res.status_code == 201, res.text
        assert res.json()["name"] == "Ebooks"

    def test_a_new_collection_holds_nothing(self, client, admin):
        assert make_collection(client, admin["headers"], "Sold").json()["book_count"] == 0

    def test_the_name_is_tidied(self, client, admin):
        assert make_collection(client, admin["headers"], "  Read   twice  ").json()["name"] == "Read twice"

    def test_a_name_of_only_spaces_is_refused(self, client, admin):
        assert make_collection(client, admin["headers"], "   ").status_code == 422

    def test_a_control_character_is_removed_from_the_name(self, client, admin):
        """The name is case-insensitively unique, so an invisible character is
        a second shelf spelled like the first."""
        res = make_collection(client, admin["headers"], "Read\u0001twice")

        assert res.json()["name"] == "Readtwice"

    def test_a_name_of_only_control_characters_is_refused(self, client, admin):
        assert make_collection(client, admin["headers"], "\u0000\u0001").status_code == 422

    def test_a_name_that_already_exists_returns_that_collection(self, client, admin):
        """Somebody typing a name that is there means that shelf, not an error."""
        first = make_collection(client, admin["headers"], "Ebooks").json()

        again = make_collection(client, admin["headers"], "ebooks")

        assert again.status_code == 201
        assert again.json()["id"] == first["id"]
        assert len(collections(client, admin["headers"]).json()) == 1

    def test_the_collision_answers_with_the_stored_spelling(self, client, admin):
        """What the guess buys, pinned rather than described.

        The create hands back the stored row, so a caller who typed `ebooks`
        learns the shelf is called `Ebooks`. The name space is folded and
        globally unique, so that is reachable by guessing, and it is why
        `Shelving`'s "not closed" paragraph names the spelling and not only the
        existence. Returning the typed name instead is **not** the fix: the
        caller asked for that shelf and should see its real name.
        """
        make_collection(client, admin["headers"], "Ebooks")

        again = make_collection(client, admin["headers"], "ebooks")

        assert again.json()["name"] == "Ebooks"

    def test_the_database_refuses_a_case_insensitive_clash(self, db):
        """The handler's check races; `uq_collections_name_folded` does not."""
        db.add(Collection(name="Ebooks"))
        db.commit()
        db.add(Collection(name="EBOOKS"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    def test_a_non_ascii_case_variant_returns_that_collection(self, client, admin):
        """Issue #77. This answered 201 with a second id, and the library then
        held two shelves a picker cannot tell apart. It is the ASCII case above
        with one letter changed, and it behaved differently because SQLite's
        `lower()` folds ASCII and nothing else."""
        first = make_collection(client, admin["headers"], "Ästhetik").json()

        again = make_collection(client, admin["headers"], "ästhetik")

        assert again.status_code == 201
        assert again.json()["id"] == first["id"]
        assert len(collections(client, admin["headers"]).json()) == 1

    def test_an_anonymous_caller_is_refused(self, client):
        assert client.post("/api/collections", json={"name": "Ebooks"}).status_code == 401


class TestListing:
    def test_they_are_ordered_case_insensitively(self, client, admin):
        for name in ("zola", "Ebooks", "apples"):
            make_collection(client, admin["headers"], name)

        assert [row["name"] for row in collections(client, admin["headers"]).json()] == [
            "apples",
            "Ebooks",
            "zola",
        ]

    def test_the_count_is_what_the_caller_can_see(self, client, admin, member, make_book):
        """The count is the leak a collection could carry, so it is filtered."""
        shelf = make_collection(client, admin["headers"], "Ebooks").json()
        mine = make_book(admin["headers"], title="Public", isbn="9780441013593")
        secret = make_book(admin["headers"], title="Secret", is_private=True)
        file_book(client, admin["headers"], mine["id"], shelf["id"])
        file_book(client, admin["headers"], secret["id"], shelf["id"])

        as_admin = collections(client, admin["headers"]).json()[0]
        as_member = collections(client, member["headers"]).json()[0]

        assert as_admin["book_count"] == 2
        assert as_member["book_count"] == 1

    def test_a_trashed_book_stops_counting(self, client, admin, make_book):
        shelf = make_collection(client, admin["headers"], "Ebooks").json()
        book = make_book(admin["headers"], title="Dune")
        file_book(client, admin["headers"], book["id"], shelf["id"])

        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])

        assert collections(client, admin["headers"]).json()[0]["book_count"] == 0


class TestRenaming:
    def test_any_member_can_rename_one(self, client, admin, member):
        shelf = make_collection(client, admin["headers"], "Ebooks").json()

        res = client.patch(
            f"/api/collections/{shelf['id']}",
            json={"name": "E books"},
            headers=member["headers"],
        )

        assert res.status_code == 200, res.text
        assert res.json()["name"] == "E books"

    def test_renaming_onto_an_existing_name_is_refused(self, client, admin):
        """A rename onto an occupied name would silently merge two shelves."""
        make_collection(client, admin["headers"], "Ebooks")
        sold = make_collection(client, admin["headers"], "Sold").json()

        res = client.patch(
            f"/api/collections/{sold['id']}",
            json={"name": "ebooks"},
            headers=admin["headers"],
        )

        assert res.status_code == 409

    def test_renaming_onto_a_non_ascii_case_variant_is_refused(self, client, admin):
        """409 and not 500, which is the distinction that matters here.

        `_named` and the unique index both fold in Python now. Had only the
        check been fixed, it would have found no clash, the insert would have
        hit the index, and the tag version of this bug is exactly that: an
        `IntegrityError` reaching the client as a 500.
        """
        make_collection(client, admin["headers"], "Ästhetik")
        sold = make_collection(client, admin["headers"], "Sold").json()

        res = client.patch(
            f"/api/collections/{sold['id']}",
            json={"name": "ästhetik"},
            headers=admin["headers"],
        )

        assert res.status_code == 409

    def test_renaming_to_its_own_name_is_allowed(self, client, admin):
        shelf = make_collection(client, admin["headers"], "Ebooks").json()

        res = client.patch(
            f"/api/collections/{shelf['id']}",
            json={"name": "EBOOKS"},
            headers=admin["headers"],
        )

        assert res.status_code == 200
        assert res.json()["name"] == "EBOOKS"

    def test_an_unknown_collection_is_404(self, client, admin):
        res = client.patch("/api/collections/999", json={"name": "Ebooks"}, headers=admin["headers"])
        assert res.status_code == 404

    def test_the_books_keep_their_shelf(self, client, admin, make_book):
        shelf = make_collection(client, admin["headers"], "Ebooks").json()
        book = make_book(admin["headers"], title="Dune")
        file_book(client, admin["headers"], book["id"], shelf["id"])

        client.patch(
            f"/api/collections/{shelf['id']}",
            json={"name": "Digital"},
            headers=admin["headers"],
        )

        assert (
            client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()["collection_name"]
            == "Digital"
        )


def set_prefix(client, headers, collection_id, prefix):
    return client.put(
        f"/api/collections/{collection_id}/prefix", json={"call_number_prefix": prefix}, headers=headers
    )


class TestACallNumberPrefix:
    def test_any_member_sets_one_and_the_listing_says_so(self, client, admin, member):
        shelf = make_collection(client, admin["headers"], "Reference").json()

        res = set_prefix(client, member["headers"], shelf["id"], "  REF ")

        assert (res.status_code, res.json()["call_number_prefix"]) == (200, "REF")
        assert collections(client, admin["headers"]).json()[0]["call_number_prefix"] == "REF"

    def test_a_blank_prefix_clears_it(self, client, admin):
        shelf = make_collection(client, admin["headers"], "Reference").json()
        set_prefix(client, admin["headers"], shelf["id"], "REF")

        assert set_prefix(client, admin["headers"], shelf["id"], "  ").json()["call_number_prefix"] is None

    def test_a_restricted_collection_s_prefix_is_404_to_a_member(self, client, admin, member):
        shelf = make_collection(client, admin["headers"], "Archive").json()
        set_access(client, admin["headers"], shelf["id"], "restricted")

        assert set_prefix(client, member["headers"], shelf["id"], "ARC").status_code == 404

    def test_a_copy_filed_there_carries_the_prefix(self, client, admin, make_book):
        shelf = make_collection(client, admin["headers"], "Reference").json()
        set_prefix(client, admin["headers"], shelf["id"], "REF")
        filed = make_book(admin["headers"], collection_id=shelf["id"])
        unfiled = make_book(admin["headers"], title="Elsewhere")

        books = client.get("/api/books", headers=admin["headers"]).json()["items"]

        assert {book["id"]: book["call_number_prefix"] for book in books} == {
            filed["id"]: "REF",
            unfiled["id"]: None,
        }


class TestAPrefixPutsTheShelfsSpinesDue:
    """Every spine filed on the shelf prints the prefix as its top line, so a
    change lists each again under "no spine label yet" (`models._a_prefix_changed`)."""

    @staticmethod
    def _stamped(db, *book_ids: int) -> list[Book]:
        copies = [db.get(Book, book_id) for book_id in book_ids]
        for copy in copies:
            copy.spine_label_printed_at = copy.item_label_printed_at = NOW
        db.commit()
        return copies

    @staticmethod
    def _stamps(db, copies: list[Book]) -> list[tuple[datetime | None, datetime | None]]:
        db.expire_all()
        return [(copy.spine_label_printed_at, copy.item_label_printed_at) for copy in copies]

    def test_a_changed_prefix_clears_the_spine_stamps_filed_there_and_no_others(
        self, client, admin, make_book, db
    ):
        shelf = make_collection(client, admin["headers"], "Reference").json()
        other = make_collection(client, admin["headers"], "Fiction").json()
        copies = self._stamped(
            db,
            make_book(admin["headers"], collection_id=shelf["id"])["id"],
            make_book(admin["headers"], title="Elsewhere", collection_id=other["id"])["id"],
        )

        set_prefix(client, admin["headers"], shelf["id"], "REF")

        assert self._stamps(db, copies) == [(None, NOW), (NOW, NOW)]

    def test_saving_the_same_prefix_leaves_the_spine_stamps(self, client, admin, make_book, db):
        shelf = make_collection(client, admin["headers"], "Reference").json()
        set_prefix(client, admin["headers"], shelf["id"], "REF")
        copies = self._stamped(db, make_book(admin["headers"], collection_id=shelf["id"])["id"])

        set_prefix(client, admin["headers"], shelf["id"], "REF")

        assert self._stamps(db, copies) == [(NOW, NOW)]

    def test_refiling_under_another_prefix_clears_the_spine_stamp(self, client, admin, make_book, db):
        shelf = make_collection(client, admin["headers"], "Reference").json()
        set_prefix(client, admin["headers"], shelf["id"], "REF")
        copies = self._stamped(db, make_book(admin["headers"])["id"])

        file_book(client, admin["headers"], copies[0].id, shelf["id"])

        assert self._stamps(db, copies) == [(None, NOW)]

    def test_moving_off_a_prefixed_shelf_onto_one_without_clears_the_spine_stamp(
        self, client, admin, make_book, db
    ):
        """The label still prints the old shelf's prefix as its top line."""
        shelf = make_collection(client, admin["headers"], "Reference").json()
        plain = make_collection(client, admin["headers"], "Fiction").json()
        set_prefix(client, admin["headers"], shelf["id"], "REF")
        copies = self._stamped(db, make_book(admin["headers"], collection_id=shelf["id"])["id"])

        file_book(client, admin["headers"], copies[0].id, plain["id"])

        assert self._stamps(db, copies) == [(None, NOW)]

    def test_filing_on_a_shelf_without_a_prefix_leaves_the_spine_stamp(self, client, admin, make_book, db):
        shelf = make_collection(client, admin["headers"], "Fiction").json()
        copies = self._stamped(db, make_book(admin["headers"])["id"])

        file_book(client, admin["headers"], copies[0].id, shelf["id"])

        assert self._stamps(db, copies) == [(NOW, NOW)]

    def test_deleting_a_prefixed_shelf_clears_the_spine_stamps_it_held(self, client, admin, make_book, db):
        shelf = make_collection(client, admin["headers"], "Reference").json()
        set_prefix(client, admin["headers"], shelf["id"], "REF")
        copies = self._stamped(db, make_book(admin["headers"], collection_id=shelf["id"])["id"])

        client.delete(f"/api/collections/{shelf['id']}", headers=admin["headers"])

        assert self._stamps(db, copies) == [(None, NOW)]


class TestDeleting:
    def test_only_an_admin_may_delete_one(self, client, admin, member):
        """Same asymmetry as tags: creating is undone by deleting, and deleting
        empties a label off every book in the house at once."""
        shelf = make_collection(client, member["headers"], "Ebooks").json()

        assert client.delete(f"/api/collections/{shelf['id']}", headers=member["headers"]).status_code == 403
        assert client.delete(f"/api/collections/{shelf['id']}", headers=admin["headers"]).status_code == 204

    def test_the_books_survive_and_are_unfiled(self, client, admin, make_book, db):
        shelf = make_collection(client, admin["headers"], "Ebooks").json()
        book = make_book(admin["headers"], title="Dune")
        file_book(client, admin["headers"], book["id"], shelf["id"])

        client.delete(f"/api/collections/{shelf['id']}", headers=admin["headers"])

        survivor = client.get(f"/api/books/{book['id']}", headers=admin["headers"])
        assert survivor.status_code == 200
        assert survivor.json()["collection_id"] is None
        assert db.query(Book).count() == 1

    def test_somebody_elses_private_book_is_unfiled_too(self, client, admin, member, make_book, db):
        """The unfiling is the database's rule, so it reaches rows the deleting
        admin cannot see. A row left pointing at a destroyed collection would
        be a dangling foreign key."""
        shelf = make_collection(client, admin["headers"], "Ebooks").json()
        hidden = make_book(member["headers"], title="Theirs", is_private=True)
        file_book(client, member["headers"], hidden["id"], shelf["id"])

        client.delete(f"/api/collections/{shelf['id']}", headers=admin["headers"])

        assert db.get(Book, hidden["id"]).collection_id is None

    def test_an_unknown_collection_is_404(self, client, admin):
        assert client.delete("/api/collections/999", headers=admin["headers"]).status_code == 404

    def test_its_overdue_fee_rules_are_superseded_with_it(self, client, admin, db):
        """`fee_rules.collection_id` carries no foreign key, so the delete is
        what stops a rule outliving its shelf."""
        shelf = make_collection(client, admin["headers"], "Reference").json()
        db.add_all([FeeRule(collection_id=shelf["id"], created_at=NOW), FeeRule(created_at=NOW)])
        db.commit()

        client.delete(f"/api/collections/{shelf['id']}", headers=admin["headers"])

        db.expire_all()
        current = db.query(FeeRule).filter(FeeRule.superseded_at.is_(None)).all()
        assert [rule.collection_id for rule in current] == [None]

    def test_its_loan_terms_are_deleted_with_it_and_its_copies_fall_back(self, client, admin, db):
        """`loan_rules.collection_id` deletes nothing by itself, so without
        `circulation.collection_gone` the delete fails on the foreign key."""
        shelf = make_collection(client, admin["headers"], "DVDs").json()
        db.add_all([LoanRule(collection_id=shelf["id"], renewals_allowed=0), LoanRule(renewals_allowed=3)])
        db.commit()

        assert client.delete(f"/api/collections/{shelf['id']}", headers=admin["headers"]).status_code == 204

        db.expire_all()
        assert [rule.collection_id for rule in db.query(LoanRule).all()] == [None]
        assert circulation.terms_for(db, None, shelf["id"]).renewals_allowed == 3

    def test_the_highest_ones_id_goes_to_no_later_collection(self, client, admin):
        """A superseded fee rule keeps the deleted id with no foreign key, so a
        reissued id would hand the old shelf's rule history to the new one."""
        make_collection(client, admin["headers"], "Ebooks")
        highest = make_collection(client, admin["headers"], "Reference").json()["id"]
        client.delete(f"/api/collections/{highest}", headers=admin["headers"])

        assert make_collection(client, admin["headers"], "Atlases").json()["id"] > highest


def set_access(client, headers, collection_id, access):
    return client.put(f"/api/collections/{collection_id}/access", json={"access": access}, headers=headers)


class TestMarkingOneReserved:
    """Ticket 824 phase 1: an admin marks a collection reserved, which hides
    nothing. Filing into it is an admin's (owner, Q266)."""

    def test_a_new_collection_is_open(self, client, member):
        assert make_collection(client, member["headers"], "Ebooks").json()["access"] == "open"

    def test_an_admin_marks_one_reserved_and_the_listing_says_so(self, client, admin):
        shelf = make_collection(client, admin["headers"], "Reference").json()

        res = set_access(client, admin["headers"], shelf["id"], "reserved")

        assert (res.status_code, res.json()["access"]) == (200, "reserved")
        assert [row["access"] for row in collections(client, admin["headers"]).json()] == ["reserved"]

    def test_a_member_setting_access_is_403(self, client, member, db):
        shelf = make_collection(client, member["headers"], "Reference").json()

        res = set_access(client, member["headers"], shelf["id"], "reserved")

        assert res.status_code == 403
        assert db.get(Collection, shelf["id"]).access == "open"

    def test_a_value_outside_the_enum_is_422(self, client, admin):
        shelf = make_collection(client, admin["headers"], "Reference").json()
        assert set_access(client, admin["headers"], shelf["id"], "secret").status_code == 422

    def test_an_unknown_collection_is_404(self, client, admin):
        assert set_access(client, admin["headers"], 999, "reserved").status_code == 404

    def test_a_member_no_longer_files_a_book_into_a_reserved_collection(
        self, client, admin, member, make_book
    ):
        """Owner, Q266 of ticket 824; every door is in `test_books_collections.py`."""
        shelf = make_collection(client, admin["headers"], "Reference").json()
        set_access(client, admin["headers"], shelf["id"], "reserved")
        book = make_book(member["headers"], title="Dune")

        assert file_book(client, member["headers"], book["id"], shelf["id"]).status_code == 403

    def test_a_reserved_collection_hides_nothing_from_a_member(self, client, admin, member, make_book):
        shelf = make_collection(client, admin["headers"], "Reference").json()
        set_access(client, admin["headers"], shelf["id"], "reserved")
        book = make_book(admin["headers"], title="Dune")
        file_book(client, admin["headers"], book["id"], shelf["id"])

        assert client.get(f"/api/books/{book['id']}", headers=member["headers"]).status_code == 200
        assert [row["book_count"] for row in collections(client, member["headers"]).json()] == [1]


class TestWhoMayBeToldACollectionExists:
    """The list is what the caller may be told about, not what the library has.

    The rule is `shelving.Shelving` and its docstring carries the arms, the
    non monotonicity and the case that stays uncovered. What is pinned here is
    the behaviour a member sees, written before the module existed so the
    module is checked against the spec rather than the spec against the module.

    **Three of these arms were already in this file under other names**, which
    is what made the naive port of the tag rule red before anybody ran it:
    `test_they_are_ordered_case_insensitively` lists three empty collections,
    and `test_a_trashed_book_stops_counting` indexes `json()[0]` after trashing
    the only book. Neither was written for this rule. They are left where they
    are; these say the same things as sentences.
    """

    def test_a_collection_holding_only_a_hidden_book_is_not_listed(self, client, admin, member, make_book):
        """The disclosure the ticket measured. The name was the evidence that
        somebody's books are filed somewhere, served on every page load."""
        shelf = make_collection(client, admin["headers"], "Divorce paperwork").json()
        secret = make_book(admin["headers"], title="Secret", is_private=True)
        file_book(client, admin["headers"], secret["id"], shelf["id"])

        assert collections(client, member["headers"]).json() == []
        assert [row["name"] for row in collections(client, admin["headers"]).json()] == ["Divorce paperwork"]

    def test_a_collection_holding_a_visible_book_is_listed(self, client, admin, member, make_book):
        """The arm that proves the rule does not over withhold."""
        shelf = make_collection(client, admin["headers"], "Ebooks").json()
        book = make_book(admin["headers"], title="Dune")
        file_book(client, admin["headers"], book["id"], shelf["id"])

        assert [row["name"] for row in collections(client, member["headers"]).json()] == ["Ebooks"]

    def test_an_empty_collection_is_listed_for_everybody(self, client, admin, member):
        """A collection naming no book discloses no book, so withholding it
        buys nothing and costs the page it is made on."""
        make_collection(client, admin["headers"], "Sold")

        assert [row["name"] for row in collections(client, member["headers"]).json()] == ["Sold"]

    def test_the_member_who_just_made_one_can_still_see_it(self, client, member):
        """The false refusal a count based rule ships, and it is a loop rather
        than a recoverable state: the create answers 201, the list refetches
        and shows nothing, and retyping the name reproduces it exactly."""
        make_collection(client, member["headers"], "Mine")

        assert [row["name"] for row in collections(client, member["headers"]).json()] == ["Mine"]

    def test_a_collection_only_your_own_trash_carries_stays_listed(self, client, admin, make_book):
        """Trashing the last book on a shelf must not destroy your own access
        to the shelf that book comes back into when it is restored."""
        shelf = make_collection(client, admin["headers"], "Ebooks").json()
        book = make_book(admin["headers"], title="Dune")
        file_book(client, admin["headers"], book["id"], shelf["id"])

        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])

        listed = collections(client, admin["headers"]).json()
        assert [row["name"] for row in listed] == ["Ebooks"]
        assert listed[0]["book_count"] == 0

    def test_a_private_book_in_another_members_trash_does_not_carry_it_for_you(
        self, client, admin, member, make_book
    ):
        """The trash arm reaches exactly as far as the shelf does, no further:
        a private book stays private after it is deleted, so the collection
        holding it stays withheld.

        **Named for the private case, because that is the only case it
        covers.** It was called "somebody else's trash does not carry it for
        you", which is false for a public book and is the sentence the
        companion below was written against: a fixture that only ever agreed
        with the implementation.
        """
        shelf = make_collection(client, admin["headers"], "Ebooks").json()
        secret = make_book(admin["headers"], title="Secret", is_private=True)
        file_book(client, admin["headers"], secret["id"], shelf["id"])
        client.delete(f"/api/books/{secret['id']}", headers=admin["headers"])

        assert collections(client, member["headers"]).json() == []

    def test_a_public_book_in_another_members_trash_does_keep_it_listed(
        self, client, admin, member, make_book
    ):
        """The other direction of the same arm, and what the pair is for.

        `in_trash_for` is trashed **and visible**, never trashed **and
        theirs**, so a public book the admin deleted is in the member's trash
        too and keeps the shelf it was filed on listed for them. **Arm 3
        cannot explain this**: a book carries the collection, so the listing
        comes from the trash arm or from nowhere.
        """
        shelf = make_collection(client, admin["headers"], "Ebooks").json()
        book = make_book(admin["headers"], title="Dune")
        file_book(client, admin["headers"], book["id"], shelf["id"])
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])

        listed = collections(client, member["headers"]).json()
        assert [row["name"] for row in listed] == ["Ebooks"]
        assert listed[0]["book_count"] == 0

    def test_destroying_the_hidden_book_gives_the_collection_back(self, client, admin, member, make_book):
        """The non monotonic transition, which is the behaviour most likely to
        be read as a bug and "fixed".

        Hidden while it holds one invisible book, public again once that book
        is gone, because the rule tracks what there is to disclose. The
        transition is itself observable and no bound on that is claimed here or
        at the site.
        """
        shelf = make_collection(client, admin["headers"], "Sold").json()
        secret = make_book(admin["headers"], title="Secret", is_private=True)
        file_book(client, admin["headers"], secret["id"], shelf["id"])
        assert collections(client, member["headers"]).json() == []

        client.delete(f"/api/books/{secret['id']}", headers=admin["headers"])
        client.delete(f"/api/books/{secret['id']}/permanent", headers=admin["headers"])

        assert [row["name"] for row in collections(client, member["headers"]).json()] == ["Sold"]

    def test_a_zero_count_no_longer_means_books_you_cannot_see(self, client, admin, member, make_book):
        """What the fix buys a reader rather than what it withholds.

        `book_count: 0` used to mean "empty, or holding books hidden from you",
        so the filtered count was readable against the unfiltered row set. The
        rows that made it readable are gone.
        """
        hidden = make_collection(client, admin["headers"], "Hidden").json()
        secret = make_book(admin["headers"], title="Secret", is_private=True)
        file_book(client, admin["headers"], secret["id"], hidden["id"])
        make_collection(client, admin["headers"], "Empty")

        rows = collections(client, member["headers"]).json()

        assert [(row["name"], row["book_count"]) for row in rows] == [("Empty", 0)]

    @pytest.mark.sqlite_only(reason="counts rows through sqlite3's row_factory, which no other driver has")
    def test_the_list_costs_three_statements_whatever_it_holds(self, client, admin, member, make_book):
        """Three arms, three grouped statements, none of them per row.

        Exact and not a ceiling: a smaller count is a weaker inequality, so a
        ceiling goes on passing with the batching deleted. The fourth statement
        is the table read itself; the rest of a request's SELECTs are the
        session lookup, which is why this counts the arms rather than the
        request.
        """
        from tests.helpers import rows_at_the_engine

        for name in ("One", "Two", "Three"):
            shelf = make_collection(client, admin["headers"], name).json()
            book = make_book(admin["headers"], title=f"Book {name}", is_private=True)
            file_book(client, admin["headers"], book["id"], shelf["id"])

        with rows_at_the_engine() as seen:
            collections(client, member["headers"])

        # A Book statement names `collections` too, inside the restricted arm's
        # subquery (ticket 824), so the table read is the one that is not a
        # Book statement.
        on_books = [row for row in seen if "FROM books" in row.sql]
        on_collections = [
            row
            for row in seen
            if (" collections" in row.sql or "\nFROM collections" in row.sql) and row not in on_books
        ]
        assert len(on_collections) == 1, [row.sql for row in on_collections]
        assert len(on_books) == 3, [row.sql for row in on_books]


def restrict(client, admin, name="Archive"):
    """A collection marked restricted by an admin, as its row."""
    shelf = make_collection(client, admin["headers"], name).json()
    res = set_access(client, admin["headers"], shelf["id"], "restricted")
    assert res.status_code == 200, res.text
    return shelf


def promote(db, account):
    """Make an account an admin, read live by every request after."""
    from models import User

    db.get(User, account["user"]["id"]).is_admin = True
    db.commit()


def book_ids(client, headers, **params):
    res = client.get("/api/books", params=params, headers=headers)
    assert res.status_code == 200, res.text
    return [book["id"] for book in res.json()["items"]]


class TestMarkingOneRestricted:
    """Ticket 824 phase 2: a restricted collection is seen by admins only
    (owner, Q14). Its copies answer a member 404, and every list and count a
    member reads leaves them out; an admin reads them as any other."""

    @pytest.fixture
    def filed(self, client, admin, make_book):
        shelf = restrict(client, admin)
        book = make_book(admin["headers"], title="Chartreuse Windmill")
        res = file_book(client, admin["headers"], book["id"], shelf["id"])
        assert res.status_code == 200, res.text
        return {"shelf": shelf, "book": book}

    def test_an_admin_marks_one_restricted_and_the_listing_says_so(self, client, admin):
        restrict(client, admin)
        assert [row["access"] for row in collections(client, admin["headers"]).json()] == ["restricted"]

    def test_an_empty_restricted_collection_is_not_named_to_a_member(self, client, admin, member):
        restrict(client, admin)
        assert collections(client, member["headers"]).json() == []

    def test_a_member_creating_its_name_is_answered_as_a_clash(self, client, admin, member):
        restrict(client, admin, "Archive")
        res = make_collection(client, member["headers"], "archive")
        assert res.status_code == 409
        assert "Archive" not in res.text

    def test_a_member_renaming_it_is_404(self, client, admin, member):
        shelf = restrict(client, admin)
        res = client.patch(
            f"/api/collections/{shelf['id']}", json={"name": "Mine"}, headers=member["headers"]
        )
        assert res.status_code == 404

    def test_a_member_filing_into_it_is_400_as_for_an_unknown_id(self, client, admin, member, make_book):
        shelf = restrict(client, admin)
        book = make_book(member["headers"], title="Dune")
        assert file_book(client, member["headers"], book["id"], shelf["id"]).status_code == 400

    def test_a_copy_on_it_is_404_to_a_member(self, client, member, filed):
        assert client.get(f"/api/books/{filed['book']['id']}", headers=member["headers"]).status_code == 404

    def test_a_copy_on_it_is_absent_from_a_members_list_and_search(self, client, member, filed):
        assert book_ids(client, member["headers"]) == []
        assert book_ids(client, member["headers"], q="Chartreuse") == []

    def test_an_admin_sees_a_copy_on_it(self, client, admin, filed):
        assert book_ids(client, admin["headers"], q="Chartreuse") == [filed["book"]["id"]]

    def test_another_admin_sees_a_public_copy_on_it(self, client, other_user, filed, db):
        promote(db, other_user)
        assert book_ids(client, other_user["headers"]) == [filed["book"]["id"]]

    def test_a_demoted_admin_stops_seeing_it_at_once(self, client, other_user, filed, db):
        from models import User

        promote(db, other_user)
        db.get(User, other_user["user"]["id"]).is_admin = False
        db.commit()

        assert book_ids(client, other_user["headers"]) == []

    def test_an_admins_own_private_copy_on_it_stays_invisible_to_another_admin(
        self, client, admin, other_user, filed, make_book, db
    ):
        promote(db, other_user)
        mine = make_book(admin["headers"], title="Diary", is_private=True)
        file_book(client, admin["headers"], mine["id"], filed["shelf"]["id"])

        assert client.get(f"/api/books/{mine['id']}", headers=other_user["headers"]).status_code == 404
        assert mine["id"] in book_ids(client, admin["headers"])

    def test_a_members_copy_filed_on_it_by_an_admin_leaves_that_members_shelf(
        self, client, admin, member, make_book
    ):
        shelf = restrict(client, admin)
        book = make_book(member["headers"], title="Dune")

        assert file_book(client, admin["headers"], book["id"], shelf["id"]).status_code == 200

        assert client.get(f"/api/books/{book['id']}", headers=member["headers"]).status_code == 404
        assert book_ids(client, member["headers"]) == []

    def test_a_copy_on_it_is_absent_from_a_members_trash(self, client, admin, member, make_book):
        shelf = restrict(client, admin)
        book = make_book(member["headers"], title="Dune")
        file_book(client, admin["headers"], book["id"], shelf["id"])
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])

        trash = client.get("/api/books/trash", headers=member["headers"]).json()
        assert (trash["items"], trash["total"]) == ([], 0)

    def test_a_copy_on_it_is_absent_from_a_members_marc_export(
        self, client, admin, member, filed, make_book, db
    ):
        import settings_store
        from enums import SettingKey

        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        make_book(admin["headers"], title="Vermilion Sawmill")

        body = client.get("/api/books/export", params={"format": "marcxml"}, headers=member["headers"]).text

        assert "Vermilion Sawmill" in body
        assert "Chartreuse Windmill" not in body

    def test_opening_it_again_shows_its_copies_to_a_member(self, client, admin, member, filed):
        set_access(client, admin["headers"], filed["shelf"]["id"], "open")
        assert book_ids(client, member["headers"]) == [filed["book"]["id"]]


class TestNothingOutOnLoanIsHiddenByTheMark:
    """Marking a shelf restricted, or filing a copy onto one, would take a loan
    out of its borrower's and its lender's lists; both are refused with a 409
    while a copy is out."""

    @staticmethod
    def _lent(client, admin, make_book):
        book = make_book(admin["headers"], title="Atlas")
        res = client.post(
            "/api/loans", json={"book_id": book["id"], "loaned_to_name": "Kim"}, headers=admin["headers"]
        )
        assert res.status_code == 201, res.text
        return book

    def test_marking_a_shelf_holding_a_lent_copy_is_409(self, client, admin, make_book, db):
        shelf = make_collection(client, admin["headers"], "Archive").json()
        book = self._lent(client, admin, make_book)
        file_book(client, admin["headers"], book["id"], shelf["id"])

        res = set_access(client, admin["headers"], shelf["id"], "restricted")

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "lent_from")
        assert db.get(Collection, shelf["id"]).access == "open"

    def test_marking_a_shelf_holding_a_lent_copy_reserved_still_works(self, client, admin, make_book):
        shelf = make_collection(client, admin["headers"], "Reference").json()
        book = self._lent(client, admin, make_book)
        file_book(client, admin["headers"], book["id"], shelf["id"])

        assert set_access(client, admin["headers"], shelf["id"], "reserved").status_code == 200

    def test_filing_a_lent_copy_onto_a_restricted_shelf_is_409(self, client, admin, make_book, db):
        shelf = restrict(client, admin)
        book = self._lent(client, admin, make_book)

        res = file_book(client, admin["headers"], book["id"], shelf["id"])

        assert res.status_code == 409
        assert db.get(Book, book["id"]).collection_id is None

    def test_the_bulk_door_refuses_a_lent_copy_and_files_nothing(self, client, admin, make_book, db):
        shelf = restrict(client, admin)
        lent = self._lent(client, admin, make_book)
        idle = make_book(admin["headers"], title="Dune")

        res = client.post(
            "/api/books/bulk",
            json={"book_ids": [idle["id"], lent["id"]], "action": "set_collection", "value": shelf["id"]},
            headers=admin["headers"],
        )

        assert res.status_code == 409
        db.expire_all()
        assert {db.get(Book, idle["id"]).collection_id, db.get(Book, lent["id"]).collection_id} == {None}

    def test_filing_a_copy_that_is_not_out_onto_a_restricted_shelf_works(self, client, admin, make_book):
        shelf = restrict(client, admin)
        book = make_book(admin["headers"], title="Dune")
        assert file_book(client, admin["headers"], book["id"], shelf["id"]).status_code == 200

    @staticmethod
    def _merge(client, admin, keeper, loser):
        return client.post(
            "/api/books/merge",
            json={"book_ids": [keeper["id"], loser["id"]], "keep_id": keeper["id"]},
            headers=admin["headers"],
        )

    def test_merging_a_lent_copy_into_one_on_a_restricted_shelf_is_409(self, client, admin, make_book, db):
        shelf = restrict(client, admin)
        keeper = make_book(admin["headers"], title="Atlas")
        file_book(client, admin["headers"], keeper["id"], shelf["id"])
        lent = self._lent(client, admin, make_book)

        res = self._merge(client, admin, keeper, lent)

        assert res.status_code == 409, res.text
        db.expire_all()
        assert [loan.book_id for loan in db.query(Loan).all()] == [lent["id"]]

    def test_a_restricted_copy_merged_away_never_files_its_keeper_there(self, client, admin, make_book, db):
        shelf = restrict(client, admin)
        keeper = self._lent(client, admin, make_book)
        loser = make_book(admin["headers"], title="Atlas ")
        file_book(client, admin["headers"], loser["id"], shelf["id"])

        res = self._merge(client, admin, keeper, loser)

        assert res.status_code == 200, res.text
        assert res.json()["collection_id"] is None


def set_moves(client, headers, collection_id, days, destination_id):
    return client.put(
        f"/api/collections/{collection_id}/moves",
        json={"moves_after_days": days, "moves_to_collection_id": destination_id},
        headers=headers,
    )


class TestAMoveRule:
    """A New shelf names where its copies move by themselves (ticket 869, Q350)."""

    def test_an_admin_sets_one_and_reads_it_back(self, client, admin):
        new = make_collection(client, admin["headers"], "New").json()
        fiction = make_collection(client, admin["headers"], "Fiction").json()

        set_moves(client, admin["headers"], new["id"], 30, fiction["id"])

        listed = {row["id"]: row for row in collections(client, admin["headers"]).json()}
        assert (listed[new["id"]]["moves_after_days"], listed[new["id"]]["moves_to_collection_id"]) == (
            30,
            fiction["id"],
        )

    def test_a_member_may_not_set_one(self, client, member):
        new = make_collection(client, member["headers"], "New").json()
        fiction = make_collection(client, member["headers"], "Fiction").json()

        assert set_moves(client, member["headers"], new["id"], 30, fiction["id"]).status_code == 403

    def test_a_member_is_not_told_where_the_copies_move(self, client, admin, member):
        """The destination's id names a shelf the member may not be told about."""
        new = make_collection(client, admin["headers"], "New").json()
        fiction = make_collection(client, admin["headers"], "Fiction").json()
        set_moves(client, admin["headers"], new["id"], 30, fiction["id"])

        listed = {row["id"]: row for row in collections(client, member["headers"]).json()}
        row = listed[new["id"]]
        assert (row["moves_after_days"], row["moves_to_collection_id"]) == (None, None)

    def test_days_without_a_destination_are_refused(self, client, admin):
        new = make_collection(client, admin["headers"], "New").json()

        assert set_moves(client, admin["headers"], new["id"], 30, None).status_code == 422

    def test_both_null_stops_the_move(self, client, admin):
        new = make_collection(client, admin["headers"], "New").json()
        fiction = make_collection(client, admin["headers"], "Fiction").json()
        set_moves(client, admin["headers"], new["id"], 30, fiction["id"])

        res = set_moves(client, admin["headers"], new["id"], None, None)

        assert (res.json()["moves_after_days"], res.json()["moves_to_collection_id"]) == (None, None)

    def test_a_collection_may_not_move_its_copies_to_itself(self, client, admin):
        new = make_collection(client, admin["headers"], "New").json()

        res = set_moves(client, admin["headers"], new["id"], 30, new["id"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "moves_to_itself")

    def test_a_restricted_destination_is_refused(self, client, admin):
        new = make_collection(client, admin["headers"], "New").json()
        archive = restrict(client, admin)

        res = set_moves(client, admin["headers"], new["id"], 30, archive["id"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "moves_to_restricted")

    def test_a_destination_whose_rule_leads_back_is_refused(self, client, admin):
        new = make_collection(client, admin["headers"], "New").json()
        recent = make_collection(client, admin["headers"], "Recent").json()
        set_moves(client, admin["headers"], recent["id"], 90, new["id"])

        res = set_moves(client, admin["headers"], new["id"], 30, recent["id"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "moves_in_a_loop")

    def test_a_destination_may_not_be_marked_restricted(self, client, admin):
        new = make_collection(client, admin["headers"], "New").json()
        fiction = make_collection(client, admin["headers"], "Fiction").json()
        set_moves(client, admin["headers"], new["id"], 30, fiction["id"])

        res = set_access(client, admin["headers"], fiction["id"], "restricted")

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "moved_to")

    def test_deleting_the_destination_clears_the_rule(self, client, admin, db):
        new = make_collection(client, admin["headers"], "New").json()
        fiction = make_collection(client, admin["headers"], "Fiction").json()
        set_moves(client, admin["headers"], new["id"], 30, fiction["id"])

        assert client.delete(f"/api/collections/{fiction['id']}", headers=admin["headers"]).status_code == 204

        db.expire_all()
        row = db.get(Collection, new["id"])
        assert (row.moves_after_days, row.moves_to_collection_id) == (None, None)

    def test_a_destination_that_does_not_exist_is_not_found(self, client, admin):
        new = make_collection(client, admin["headers"], "New").json()

        assert set_moves(client, admin["headers"], new["id"], 30, 999_999).status_code == 404

    def test_a_restricted_source_is_refused(self, client, admin):
        """The ticker would show every member copies an admin kept from them, the
        reasoning of the owner's Q350 for the destination."""
        archive = restrict(client, admin)
        fiction = make_collection(client, admin["headers"], "Fiction").json()

        res = set_moves(client, admin["headers"], archive["id"], 30, fiction["id"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "moves_from_restricted")

    def test_a_shelf_that_moves_its_copies_on_may_not_be_marked_restricted(self, client, admin):
        new = make_collection(client, admin["headers"], "New").json()
        fiction = make_collection(client, admin["headers"], "Fiction").json()
        set_moves(client, admin["headers"], new["id"], 30, fiction["id"])

        res = set_access(client, admin["headers"], new["id"], "restricted")

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "moves_on")

    def test_a_shelf_that_moves_its_copies_on_may_still_be_marked_reserved(self, client, admin):
        new = make_collection(client, admin["headers"], "New").json()
        fiction = make_collection(client, admin["headers"], "Fiction").json()
        set_moves(client, admin["headers"], new["id"], 30, fiction["id"])

        res = set_access(client, admin["headers"], new["id"], "reserved")

        assert res.status_code == 200
