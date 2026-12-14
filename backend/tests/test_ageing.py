"""Tests for backend/ageing.py: a copy leaves a New shelf by itself."""

from datetime import datetime

import ageing
import settings_store
from enums import CollectionAccess, SettingKey
from models import Book, Collection

ADDED = datetime(2026, 3, 1, 10, 0)
#: The 30th day after `ADDED`, the day a 30 day rule moves the copy.
THIRTIETH_DAY = datetime(2026, 3, 31, 0, 0)


def shelves(db, days=30):
    """A New shelf moving its copies to Fiction after `days`, as (new, fiction)."""
    fiction = Collection(name="Fiction")
    db.add(fiction)
    db.flush()
    new = Collection(name="New", moves_after_days=days, moves_to_collection_id=fiction.id)
    db.add(new)
    db.commit()
    return new, fiction


def filed(db, make_book, headers, shelf, added=ADDED, **overrides):
    """A copy filed on `shelf`, added at `added`, as its row."""
    book = db.get(Book, make_book(headers, **overrides)["id"])
    book.collection_id = shelf.id
    book.added_at = added
    db.commit()
    return book


class TestMovingAgedCopies:
    def test_a_copy_moves_on_the_day_its_days_are_up_and_not_the_day_before(self, db, admin, make_book):
        new, fiction = shelves(db)
        book = filed(db, make_book, admin["headers"], new)

        ageing.move_aged(db, datetime(2026, 3, 30, 23, 59))
        db.commit()
        before = book.collection_id
        ageing.move_aged(db, THIRTIETH_DAY)
        db.commit()

        assert (before, book.collection_id) == (new.id, fiction.id)

    def test_a_member_s_private_copy_moves_too(self, db, admin, member, make_book):
        """The rule is the library's, so it reads past every viewer."""
        new, fiction = shelves(db)
        book = filed(db, make_book, member["headers"], new, is_private=True)

        assert ageing.move_aged(db, THIRTIETH_DAY) == 1
        assert book.collection_id == fiction.id

    def test_a_trashed_copy_stays_where_it_is(self, db, client, admin, make_book):
        new, _ = shelves(db)
        book = filed(db, make_book, admin["headers"], new)
        client.delete(f"/api/books/{book.id}", headers=admin["headers"])
        db.expire_all()

        ageing.move_aged(db, THIRTIETH_DAY)

        assert db.get(Book, book.id).collection_id == new.id

    def test_a_shelf_with_no_rule_keeps_its_copies(self, db, admin, make_book):
        plain = Collection(name="Plain")
        db.add(plain)
        db.commit()
        filed(db, make_book, admin["headers"], plain)

        assert ageing.move_aged(db, THIRTIETH_DAY) == 0

    def test_one_tick_moves_at_most_a_batch(self, db, admin, make_book, monkeypatch):
        monkeypatch.setattr(ageing, "MOVE_BATCH", 2)
        new, fiction = shelves(db)
        for title in ("A", "B", "C"):
            filed(db, make_book, admin["headers"], new, title=title)

        ageing.move_aged(db, THIRTIETH_DAY)
        db.commit()

        assert db.query(Book).filter(Book.collection_id == fiction.id).count() == 2

    def test_the_batch_is_shared_across_every_rule(self, db, admin, make_book, monkeypatch):
        """The bound is per tick, not per rule, so a backlog on many shelves stays bounded."""
        monkeypatch.setattr(ageing, "MOVE_BATCH", 2)
        new, fiction = shelves(db)
        second = Collection(name="New nonfiction", moves_after_days=30, moves_to_collection_id=fiction.id)
        db.add(second)
        db.commit()
        for shelf, title in ((new, "A"), (new, "B"), (second, "C")):
            filed(db, make_book, admin["headers"], shelf, title=title)

        ageing.move_aged(db, THIRTIETH_DAY)
        db.commit()

        assert db.query(Book).filter(Book.collection_id == fiction.id).count() == 2

    def test_the_day_is_the_library_zones(self, db, admin, make_book):
        """16:00 UTC on the 30th is already the 31st in Tokyo, so the copy moves there."""
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "Asia/Tokyo")
        new, fiction = shelves(db)
        book = filed(db, make_book, admin["headers"], new)

        ageing.move_aged(db, datetime(2026, 3, 30, 16, 0))

        assert book.collection_id == fiction.id


class TestARuleWithARestrictedEnd:
    """The routes refuse one (the destination by the owner, Q350, the source by
    the same reasoning), but a race or a restored archive can
    still write one, so the ticker checks again."""

    def test_a_restricted_shelf_keeps_its_copies(self, db, admin, make_book):
        new, _ = shelves(db)
        new.access = CollectionAccess.RESTRICTED
        db.commit()
        book = filed(db, make_book, admin["headers"], new)

        ageing.move_aged(db, THIRTIETH_DAY)

        assert book.collection_id == new.id

    def test_no_copy_moves_to_a_restricted_shelf(self, db, admin, make_book):
        new, fiction = shelves(db)
        fiction.access = CollectionAccess.RESTRICTED
        db.commit()
        book = filed(db, make_book, admin["headers"], new)

        ageing.move_aged(db, THIRTIETH_DAY)

        assert book.collection_id == new.id
