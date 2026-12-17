"""Tests for backend/routers/books.py: a copy marked lost or found on the book
page, and the ownership edits that refuse lost (ticket 844) or licensed (ticket 896)."""

from collections.abc import Callable, Iterator
from typing import cast

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

import fees
from database import engine
from enums import OwnershipStatus
from models import Book, TallyMonth, User
from routers import books as books_module
from schemas.book import OwnershipUpdate
from tests.helpers import licensed
from tests.routers.test_books_bulk import bulk
from tests.routers.test_loans import library_mode


def _lost(db, book: dict) -> None:
    db.get(Book, book["id"]).ownership = OwnershipStatus.LOST
    db.commit()


def _ownership(db, book: dict) -> OwnershipStatus:
    db.expire_all()
    return db.get(Book, book["id"]).ownership


class TestMarkingACopyLost:
    def test_a_copy_on_the_shelf_is_marked_lost(self, client, admin, make_book, db):
        book = make_book(admin["headers"])
        res = client.post(f"/api/books/{book['id']}/lost", headers=admin["headers"])
        assert (res.status_code, res.json()["ownership"]) == (200, "lost")

    def test_a_copy_on_loan_answers_409_copy_on_loan(self, client, admin, make_book, db):
        book = make_book(admin["headers"])
        lent = {"book_id": book["id"], "loaned_to_name": "Kim"}
        assert client.post("/api/loans", json=lent, headers=admin["headers"]).status_code == 201
        res = client.post(f"/api/books/{book['id']}/lost", headers=admin["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, books_module.COPY_ON_LOAN)
        assert _ownership(db, book) == OwnershipStatus.OWNED

    def test_a_copy_not_owned_answers_409_not_on_the_shelf(self, client, admin, make_book, db):
        book = make_book(admin["headers"], ownership=OwnershipStatus.NOT_OWNED)
        res = client.post(f"/api/books/{book['id']}/lost", headers=admin["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, books_module.NOT_ON_THE_SHELF)


class TestFindingACopy:
    def test_a_lost_copy_found_is_owned_again(self, client, admin, make_book, db):
        book = make_book(admin["headers"])
        _lost(db, book)
        res = client.post(f"/api/books/{book['id']}/found", headers=admin["headers"])
        assert (res.status_code, res.json()["ownership"]) == (200, "owned")

    def test_a_copy_not_lost_answers_409_not_lost(self, client, admin, make_book):
        book = make_book(admin["headers"])
        res = client.post(f"/api/books/{book['id']}/found", headers=admin["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, books_module.NOT_LOST)


class TestWhoMayMarkAndFind:
    @pytest.mark.parametrize("verb", ["lost", "found"])
    def test_a_member_is_refused_in_library_mode_even_on_a_copy_they_added(
        self, client, member, make_book, db, verb
    ):
        book = make_book(member["headers"])
        if verb == "found":
            _lost(db, book)
        library_mode(db)
        res = client.post(f"/api/books/{book['id']}/{verb}", headers=member["headers"])
        assert res.status_code == 403

    @pytest.mark.parametrize("verb", ["lost", "found"])
    def test_in_a_household_the_member_who_added_it_may(self, client, member, make_book, db, verb):
        """Owner, Q191 of ticket 844."""
        book = make_book(member["headers"])
        if verb == "found":
            _lost(db, book)
        res = client.post(f"/api/books/{book['id']}/{verb}", headers=member["headers"])
        assert res.status_code == 200, res.text

    def test_in_a_household_another_member_is_refused(self, client, admin, member, make_book):
        book = make_book(admin["headers"])
        res = client.post(f"/api/books/{book['id']}/lost", headers=member["headers"])
        assert res.status_code == 403


class TestAnOwnershipEditRefusesLost:
    @pytest.mark.parametrize("wanted", ["owned", "not_owned", "unknown"])
    def test_the_book_page_does_not_clear_lost_save_by_withdrawing(
        self, client, admin, make_book, db, wanted
    ):
        book = make_book(admin["headers"])
        _lost(db, book)
        res = client.patch(
            f"/api/books/{book['id']}/ownership", json={"ownership": wanted}, headers=admin["headers"]
        )
        assert (res.status_code, res.json()["detail"]["code"]) == (409, books_module.LOST_BY_VERB)
        assert _ownership(db, book) == OwnershipStatus.LOST

    def test_the_book_page_does_not_set_lost(self, client, admin, make_book, db):
        book = make_book(admin["headers"])
        res = client.patch(
            f"/api/books/{book['id']}/ownership", json={"ownership": "lost"}, headers=admin["headers"]
        )
        assert (res.status_code, res.json()["detail"]["code"]) == (409, books_module.LOST_BY_VERB)
        assert _ownership(db, book) == OwnershipStatus.OWNED

    def test_a_lost_copy_may_be_withdrawn(self, client, admin, make_book, db):
        book = make_book(admin["headers"])
        _lost(db, book)
        res = client.patch(
            f"/api/books/{book['id']}/ownership", json={"ownership": "withdrawn"}, headers=admin["headers"]
        )
        assert (res.status_code, res.json()["ownership"]) == (200, "withdrawn")

    def test_the_bulk_verb_does_not_set_lost(self, client, admin, make_book, db):
        book = make_book(admin["headers"])
        res = bulk(client, admin["headers"], [book["id"]], "set_ownership", "lost")
        assert (res.status_code, res.json()["detail"]["code"]) == (409, books_module.LOST_BY_VERB)
        assert _ownership(db, book) == OwnershipStatus.OWNED

    def test_the_bulk_verb_refuses_a_selection_holding_a_lost_copy_and_writes_none(
        self, client, admin, make_book, db
    ):
        shelved = make_book(admin["headers"])
        lost = make_book(admin["headers"])
        _lost(db, lost)
        res = bulk(client, admin["headers"], [shelved["id"], lost["id"]], "set_ownership", "not_owned")
        assert (res.status_code, res.json()["detail"]["code"]) == (409, books_module.LOST_BY_VERB)
        assert (_ownership(db, shelved), _ownership(db, lost)) == (
            OwnershipStatus.OWNED,
            OwnershipStatus.LOST,
        )


class TestAnOwnershipEditRefusesLicensed:
    """Ticket 896, owner Q325: a Book is licensed exactly when it belongs to a
    record set, so no ownership edit sets or clears it."""

    def _patch(self, client, admin, book: dict, wanted: str):
        return client.patch(
            f"/api/books/{book['id']}/ownership", json={"ownership": wanted}, headers=admin["headers"]
        )

    def test_the_book_page_does_not_set_licensed(self, client, admin, make_book, db):
        book = make_book(admin["headers"])
        res = self._patch(client, admin, book, "licensed")
        assert (res.status_code, res.json()["detail"]["code"]) == (409, books_module.LICENSED_BY_LOAD)
        assert _ownership(db, book) == OwnershipStatus.OWNED

    @pytest.mark.parametrize("wanted", ["owned", "not_owned", "unknown", "withdrawn"])
    def test_the_book_page_does_not_clear_licensed(self, client, admin, make_book, db, wanted):
        book = make_book(admin["headers"])
        licensed(db, book["id"])
        res = self._patch(client, admin, book, wanted)
        assert (res.status_code, res.json()["detail"]["code"]) == (409, books_module.LICENSED_BY_LOAD)
        assert _ownership(db, book) == OwnershipStatus.LICENSED

    def test_the_bulk_verb_does_not_set_licensed(self, client, admin, make_book, db):
        book = make_book(admin["headers"])
        res = bulk(client, admin["headers"], [book["id"]], "set_ownership", "licensed")
        assert (res.status_code, res.json()["detail"]["code"]) == (409, books_module.LICENSED_BY_LOAD)
        assert _ownership(db, book) == OwnershipStatus.OWNED

    def test_the_bulk_verb_refuses_a_selection_holding_a_licensed_copy_and_writes_none(
        self, client, admin, make_book, db
    ):
        shelved = make_book(admin["headers"])
        vendors = make_book(admin["headers"])
        licensed(db, vendors["id"])
        res = bulk(client, admin["headers"], [shelved["id"], vendors["id"]], "set_ownership", "not_owned")
        assert (res.status_code, res.json()["detail"]["code"]) == (409, books_module.LICENSED_BY_LOAD)
        assert (_ownership(db, shelved), _ownership(db, vendors)) == (
            OwnershipStatus.OWNED,
            OwnershipStatus.LICENSED,
        )


class TestAMoveThatReadAStaleOwnership:
    """Every ownership write is conditional on the ownership its request read
    (`lending._move`), so a declare, a mark, a find or an edit committing in
    between is neither overwritten nor done twice."""

    @pytest.fixture
    def stale(self, admin, make_book) -> Iterator[Callable[[dict], tuple[Book, Session, User]]]:
        sessions: list[Session] = []

        def read(book: dict) -> tuple[Book, Session, User]:
            session = Session(bind=engine, autoflush=False)
            sessions.append(session)
            row, user = session.get(Book, book["id"]), session.get(User, admin["user"]["id"])
            assert row is not None
            assert user is not None
            return row, session, user

        yield read
        for session in sessions:
            session.close()

    @staticmethod
    def _refused(call) -> tuple[int, str]:
        with pytest.raises(HTTPException) as refused:
            call()
        return refused.value.status_code, cast(dict[str, str], refused.value.detail)["code"]

    def test_an_edit_that_read_the_copy_owned_before_a_mark_committed_answers_409(
        self, client, admin, make_book, db, stale
    ):
        book = make_book(admin["headers"])
        row, session, user = stale(book)
        assert client.post(f"/api/books/{book['id']}/lost", headers=admin["headers"]).status_code == 200
        edit = OwnershipUpdate(ownership=OwnershipStatus.NOT_OWNED)
        refused = self._refused(lambda: books_module.set_ownership(edit, row, session, user))
        assert (refused, _ownership(db, book)) == ((409, books_module.OWNERSHIP_MOVED), OwnershipStatus.LOST)

    def test_a_bulk_edit_that_read_the_copy_owned_before_a_mark_committed_answers_409(
        self, client, admin, make_book, db, stale
    ):
        book = make_book(admin["headers"])
        row, session, user = stale(book)
        assert client.post(f"/api/books/{book['id']}/lost", headers=admin["headers"]).status_code == 200
        refused = self._refused(lambda: books_module._bulk_set_ownership(session, [row], "not_owned", user))
        assert (refused, _ownership(db, book)) == ((409, books_module.OWNERSHIP_MOVED), OwnershipStatus.LOST)

    def test_a_second_mark_that_read_the_copy_owned_answers_409_not_on_the_shelf(
        self, client, admin, make_book, stale
    ):
        book = make_book(admin["headers"])
        row, session, user = stale(book)
        assert client.post(f"/api/books/{book['id']}/lost", headers=admin["headers"]).status_code == 200
        refused = self._refused(lambda: books_module.mark_lost(row, session, user))
        assert refused == (409, books_module.NOT_ON_THE_SHELF)

    def test_a_second_find_that_read_the_copy_lost_answers_409_not_lost(
        self, client, admin, make_book, db, stale
    ):
        book = make_book(admin["headers"])
        _lost(db, book)
        row, session, user = stale(book)
        assert client.post(f"/api/books/{book['id']}/found", headers=admin["headers"]).status_code == 200
        refused = self._refused(lambda: books_module.mark_found(row, session, user))
        assert refused == (409, books_module.NOT_LOST)


class TestAFoundCopyMeetsTheQueue:
    def test_a_lost_copy_found_on_the_book_page_is_put_aside_for_the_patron_waiting(
        self, client, admin, make_book, db
    ):
        """The book page's find captures as the desk's does (`lending.capture`, ticket 843)."""
        from datetime import UTC, datetime

        from enums import HoldSource, PickupSource
        from models import Hold, Patron, Pickup

        library_mode(db)
        book = make_book(admin["headers"])
        _lost(db, book)
        patron = Patron(card_number="C1", surname="Lee")
        db.add(patron)
        db.flush()
        instance_id = db.get(Book, book["id"]).instance_id
        placed = datetime.now(UTC).replace(tzinfo=None)
        db.add(Hold(instance_id=instance_id, patron_id=patron.id, source=HoldSource.DESK, placed_at=placed))
        db.commit()
        res = client.post(f"/api/books/{book['id']}/found", headers=admin["headers"])
        assert res.status_code == 200, res.text
        assert [(row.book_id, row.loaned_to_patron_id, row.source) for row in db.query(Pickup)] == [
            (book["id"], patron.id, PickupSource.HOLD)
        ]


class _FeeStepFailed(Exception):
    """What a find's fee step raises, provoked on purpose."""


def _losses_counted(db) -> dict[tuple[str, str], int]:
    db.expire_all()
    rows = db.query(TallyMonth).filter(TallyMonth.measure.in_(["lost", "found"]))
    return {(row.measure, row.detail): row.value for row in rows}


class TestTheBookPageCountsTheLoss:
    def test_a_copy_marked_lost_counts_lost_not_on_loan(self, client, admin, make_book, db):
        book = make_book(admin["headers"])
        assert client.post(f"/api/books/{book['id']}/lost", headers=admin["headers"]).status_code == 200
        assert _losses_counted(db) == {("lost", "not_on_loan"): 1}

    def test_a_copy_found_counts_found(self, client, admin, make_book, db):
        book = make_book(admin["headers"])
        assert client.post(f"/api/books/{book['id']}/lost", headers=admin["headers"]).status_code == 200
        assert client.post(f"/api/books/{book['id']}/found", headers=admin["headers"]).status_code == 200
        assert _losses_counted(db) == {("lost", "not_on_loan"): 1, ("found", ""): 1}

    @pytest.mark.answers_500(raises=(_FeeStepFailed,))
    def test_a_find_whose_fee_step_raises_counts_nothing_found(
        self, client, admin, make_book, db, monkeypatch
    ):
        book = make_book(admin["headers"])
        assert client.post(f"/api/books/{book['id']}/lost", headers=admin["headers"]).status_code == 200

        def broken(*_args: object, **_kwargs: object) -> None:
            raise _FeeStepFailed

        monkeypatch.setattr(fees, "found", broken)
        assert client.post(f"/api/books/{book['id']}/found", headers=admin["headers"]).status_code == 500
        counted = {("lost", "not_on_loan"): 1}
        assert (_ownership(db, book), _losses_counted(db)) == (OwnershipStatus.LOST, counted)
