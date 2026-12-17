"""Tests for backend/harvest.py: what moves a datestamp, and what writes a tombstone.

Every test puts the datestamp in the past first, by a write the module ignores
(`oai_datestamp` is not a harvested column), so a move is visible at the second
granularity the protocol serves.
"""

import ast
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import event, insert, inspect, literal, select, update

import harvest
import settings_store
from database import engine
from enums import (
    BookFormat,
    ClassificationScheme,
    LinkRelationship,
    OwnershipStatus,
    RecordOrigin,
    SettingKey,
    TagCategory,
)
from models import (
    BOOK_COLUMNS,
    Book,
    Classification,
    Instance,
    OaiTombstone,
    OnlineLink,
    RecordSet,
    Tag,
    book_tags,
)
from schemas.public import PublicBookOut
from tests.corpus import application_sources

TREE_GUARDS = {"TestNothingWritesPastBothDoors": ("application_sources",)}

BACKEND = Path(__file__).resolve().parents[1]
PAST = datetime(2001, 1, 1)

#: A value each harvested column of `books` can take. Keyed rather than derived,
#: and checked against `watched()` below, so a new public column fails here
#: until somebody says what to write into it.
NEW_VALUES = {
    "title": "Another Title",
    "subtitle": "Another Subtitle",
    "author": "Another Author",
    "isbn": "9780306406157",
    "year": 1999,
    "page_count": 321,
    "publisher": "Another Publisher",
    "description": "Another description",
    "contents_note": "Another contents note",
    "categories": "Another category",
    "language": "de",
    "series_name": "Another Series",
    "series_index": 2.5,
    "cover_url": "https://covers.example/another.jpg",
    "format": list(BookFormat)[-1],
    "record_origin": RecordOrigin.DNB,
}


def _age(db, book_id: int) -> None:
    db.execute(update(Book).where(Book.id == book_id).values(oai_datestamp=PAST))
    db.commit()
    db.expire_all()


def _stamp_of(db, book_id: int) -> datetime:
    db.expire_all()
    return db.get(Book, book_id).oai_datestamp


def _instance(db, book_id: int) -> int:
    """The instance a Book's headings and links hang on."""
    return db.get(Book, book_id).instance_id


def _tombstones(db) -> set[int]:
    db.expire_all()
    return {row.book_id for row in db.query(OaiTombstone)}


@contextmanager
def _bind_limit(variables: int) -> Iterator[None]:
    """SQLite's bound variable limit at `variables` on every connection checked
    out meanwhile, and each restored on the way out, the one a session still
    holds included: a pooled connection keeping it fails a later test's setup."""
    lowered: dict[sqlite3.Connection, int] = {}

    def lower(connection, _record, _proxy) -> None:
        lowered.setdefault(connection, connection.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, variables))

    event.listen(engine, "checkout", lower)
    try:
        yield
    finally:
        event.remove(engine, "checkout", lower)
        for connection, before in lowered.items():
            connection.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, before)


@pytest.fixture
def served(db):
    """The provider has answered a request, so a Book leaving is tombstoned."""
    settings_store.record_oai_service(db)


@pytest.fixture
def book(db, admin):
    row = Book(title="Chartreuse Windmill", added_by_user_id=admin["user"]["id"])
    db.add(row)
    db.commit()
    _age(db, row.id)
    return row.id


@pytest.fixture
def tag(db, book):
    row = Tag(name="windmills", category=TagCategory.CUSTOM)
    carrier = db.get(Book, book)
    carrier.tags.append(row)
    db.commit()
    _age(db, book)
    return row.id


class TestTheWatchedSetIsThePublicRecord:
    def test_every_public_field_is_watched(self):
        watch = harvest.watched()
        # A collection the instance holds is watched on its child rows, so it
        # counts here only where the watched set follows that child class.
        on_the_instance = {
            name
            for name, relationship in inspect(Instance).relationships.items()
            if relationship.mapper.class_ in watch.describing
        }
        watched = watch.book_attributes | watch.described | on_the_instance
        assert {harvest._DERIVED.get(name, name) for name in PublicBookOut.model_fields} == set(watched)

    def test_every_watched_column_has_a_value_here(self):
        watch = harvest.watched()
        scalar = {name for name in watch.book_attributes | watch.described if name in BOOK_COLUMNS} - {"id"}
        assert scalar == set(NEW_VALUES)


class TestAWriteToTheRecordMovesItsDatestamp:
    @pytest.mark.parametrize("column", sorted(NEW_VALUES))
    def test_an_orm_write_to_a_harvested_column_moves_it(self, db, book, column):
        setattr(db.get(Book, book), column, NEW_VALUES[column])
        db.commit()
        assert _stamp_of(db, book) > PAST

    def test_a_write_to_the_description_moves_an_item_the_session_does_not_hold(self, db, book):
        """The description is shared, so every copy's record changed. The
        sibling is never loaded, so only the UPDATE on `instance_id` reaches it."""
        sibling = Book(instance=db.get(Book, book).instance)
        db.add(sibling)
        db.commit()
        sibling_id = sibling.id
        _age(db, sibling_id)
        db.expunge_all()

        db.get(Book, book).title = "Another Title"
        db.commit()

        assert (_stamp_of(db, book) > PAST, _stamp_of(db, sibling_id) > PAST) == (True, True)

    def test_a_held_item_is_stamped_on_the_object(self, db, book):
        """Left out of the UPDATE and stamped where the session holds it, so the
        object reads its new datestamp without a reload."""
        sibling = Book(instance=db.get(Book, book).instance)
        db.add(sibling)
        db.commit()
        _age(db, sibling.id)
        held = db.get(Book, sibling.id)
        assert held.oai_datestamp == PAST

        db.get(Book, book).title = "Another Title"
        db.flush()

        assert held.oai_datestamp > PAST

    def test_a_bulk_update_of_a_harvested_column_moves_it(self, db, book):
        """On `instances`, where the description lives: the UPDATE names an
        instance, and every item of it moves."""
        instance_id = db.scalar(select(Book.instance_id).where(Book.id == book))
        db.execute(update(Instance).where(Instance.id == instance_id).values(title="Bulk"))
        db.commit()
        assert _stamp_of(db, book) > PAST

    def test_a_bulk_update_of_a_withheld_described_column_does_not(self, db, book):
        """The volume id is on the instance and not in the public record."""
        instance_id = db.scalar(select(Book.instance_id).where(Book.id == book))
        db.execute(update(Instance).where(Instance.id == instance_id).values(google_books_id="abcdefghijkl"))
        db.commit()
        assert _stamp_of(db, book) == PAST

    def test_a_bulk_repoint_to_another_instance_moves_it(self, db, book):
        """Another instance is another description, every column of it at once."""
        other = Instance(title="Another")
        db.add(other)
        db.flush()
        db.execute(update(Book).where(Book.id == book).values(instance_id=other.id))
        db.commit()
        assert _stamp_of(db, book) > PAST

    def test_a_repoint_through_the_session_moves_it(self, db, book):
        db.get(Book, book).instance = Instance(title="Another")
        db.commit()
        assert _stamp_of(db, book) > PAST

    def test_a_write_to_a_withheld_column_does_not(self, db, book):
        """A moving datestamp would tell a harvester something it cannot see changed."""
        db.get(Book, book).location = "Upstairs"
        db.flush()
        db.execute(update(Book).where(Book.id == book).values(location="Downstairs"))
        db.commit()
        assert _stamp_of(db, book) == PAST

    def test_adding_a_classification_moves_it(self, db, book):
        db.add(Classification(instance_id=_instance(db, book), scheme=ClassificationScheme.DDC, number="004"))
        db.commit()
        assert _stamp_of(db, book) > PAST

    def test_adding_a_classification_moves_every_copy_of_the_title(self, db, admin, book):
        """A heading describes the instance, so the record of every item of it changed."""
        copy = Book(instance=db.get(Book, book).instance, added_by_user_id=admin["user"]["id"])
        db.add(copy)
        db.commit()
        _age(db, copy.id)
        db.add(Classification(instance_id=_instance(db, book), scheme=ClassificationScheme.DDC, number="004"))
        db.commit()
        assert _stamp_of(db, copy.id) > PAST

    def test_a_classification_added_through_its_instance_moves_every_copy(self, db, admin, book):
        """The shape `classifications.add_headings` writes: the relationship set
        and the column not yet, which the flush syncs only after it is read."""
        copy = Book(instance=db.get(Book, book).instance, added_by_user_id=admin["user"]["id"])
        db.add(copy)
        db.commit()
        _age(db, book)
        _age(db, copy.id)
        instance = db.get(Book, book).instance
        db.add(Classification(instance=instance, scheme=ClassificationScheme.DDC, number="004"))
        db.commit()
        assert (_stamp_of(db, book) > PAST, _stamp_of(db, copy.id) > PAST) == (True, True)

    def test_a_link_appended_through_the_book_moves_every_copy(self, db, admin, book):
        """The shape `importing._keep_links` writes: appended to the Book's
        collection, which is its instance's, so only the relationship names it."""
        copy = Book(instance=db.get(Book, book).instance, added_by_user_id=admin["user"]["id"])
        db.add(copy)
        db.commit()
        _age(db, book)
        _age(db, copy.id)
        # Held in a name: the identity map keeps the Book weakly, and a
        # collection appended to through a collected one is an error.
        held = db.get(Book, book)
        held.online_links.append(OnlineLink(url="https://example.org/c", relation=LinkRelationship.RESOURCE))
        db.commit()
        assert (_stamp_of(db, book) > PAST, _stamp_of(db, copy.id) > PAST) == (True, True)

    def test_editing_an_online_link_moves_it(self, db, book):
        link = OnlineLink(
            instance_id=_instance(db, book), url="https://example.org/a", relation=LinkRelationship.RESOURCE
        )
        db.add(link)
        db.commit()
        _age(db, book)
        link.label = "Read online"
        db.commit()
        assert _stamp_of(db, book) > PAST

    def test_renaming_a_tag_moves_every_book_carrying_it(self, db, book, tag):
        db.get(Tag, tag).name = "mills"
        db.commit()
        assert _stamp_of(db, book) > PAST

    def test_a_bulk_delete_of_a_tag_link_moves_it(self, db, book, tag):
        """The shape of `routers/books.delete_tag`, which bypasses the unit of work."""
        db.execute(book_tags.delete().where(book_tags.c.tag_id == tag))
        db.commit()
        assert _stamp_of(db, book) > PAST

    @pytest.mark.parametrize("spelling", ["parameters", "values"])
    def test_a_bulk_insert_into_a_child_table_moves_it(self, db, book, spelling):
        row = {
            "instance_id": _instance(db, book),
            "url": "https://example.org/b",
            "relation": LinkRelationship.RESOURCE,
        }
        if spelling == "values":
            db.execute(insert(OnlineLink).values(**row))
        else:
            db.execute(insert(OnlineLink), [row])
        db.commit()
        assert _stamp_of(db, book) > PAST

    def test_a_bulk_update_moving_a_child_row_moves_the_book_it_joins(self, db, admin, book):
        """Read after the statement: its own WHERE no longer matches the moved row."""
        other = Book(title="Second Windmill", added_by_user_id=admin["user"]["id"])
        db.add(other)
        db.commit()
        _age(db, other.id)
        held = _instance(db, book)
        db.add(Classification(instance_id=held, scheme=ClassificationScheme.DDC, number="004"))
        db.commit()
        moved = update(Classification).where(Classification.instance_id == held)
        db.execute(moved.values(instance_id=other.instance_id))
        db.commit()
        assert _stamp_of(db, other.id) > PAST

    @pytest.mark.parametrize("spelling", ["a value", "an expression"])
    def test_a_bulk_update_moving_a_tag_link_moves_the_book_it_joins(self, db, admin, book, tag, spelling):
        """`book_tags` is keyed by the Book column it moves, so the key read
        before the statement no longer names the moved row after it."""
        other = Book(title="Second Windmill", added_by_user_id=admin["user"]["id"])
        db.add(other)
        db.commit()
        _age(db, other.id)
        target = other.id if spelling == "a value" else book_tags.c.book_id + (other.id - book)
        db.execute(update(book_tags).where(book_tags.c.book_id == book).values(book_id=target))
        db.commit()
        assert _stamp_of(db, other.id) > PAST

    def test_a_bulk_insert_naming_no_book_is_refused(self, db, book):
        """An INSERT from a SELECT: its Books cannot be read off the statement."""
        rows = select(literal(book), literal(ClassificationScheme.DDC.value), literal("1"))
        statement = insert(Classification).from_select(["instance_id", "scheme", "number"], rows)
        with pytest.raises(harvest.BulkInsertRefused):
            db.execute(statement)


@pytest.mark.usefixtures("served")
class TestEveryRouteOutOfThePublicViewLeavesATombstone:
    def test_trashing_a_public_book(self, db, book):
        db.get(Book, book).deleted_at = datetime.now(UTC).replace(tzinfo=None)
        db.commit()
        assert _tombstones(db) == {book}

    def test_making_a_public_book_private(self, db, book):
        db.get(Book, book).is_private = True
        db.commit()
        assert _tombstones(db) == {book}

    def test_making_a_public_book_private_in_bulk(self, db, book):
        db.execute(update(Book).where(Book.id == book).values(is_private=True))
        db.commit()
        assert _tombstones(db) == {book}

    def test_deleting_a_public_book_as_a_merge_does(self, db, book):
        db.delete(db.get(Book, book))
        db.commit()
        assert _tombstones(db) == {book}

    def test_a_book_never_public_leaves_none(self, db, admin):
        """A tombstone for it would publish the id of a private Book."""
        private = Book(title="Diary", is_private=True, added_by_user_id=admin["user"]["id"])
        db.add(private)
        db.commit()
        private.title = "Diary, revised"
        db.commit()
        db.delete(private)
        db.commit()
        assert _tombstones(db) == set()

    def test_a_book_that_returns_loses_its_tombstone_and_moves(self, db, book):
        db.get(Book, book).is_private = True
        db.commit()
        _age(db, book)
        db.get(Book, book).is_private = False
        db.commit()
        assert _tombstones(db) == set()
        assert _stamp_of(db, book) > PAST


class TestARecordSetsSwitchesSettleItsBooks:
    """Ticket 896: a set Book is harvested while its set is published and open
    to OAI, so flipping either switch off tombstones it and on again restamps it."""

    @staticmethod
    def _vendored(db, *, published: bool, oai: bool, sru: bool = False) -> tuple[int, int]:
        """A set Book under these switches, aged, with the provider already serving."""
        record_set = RecordSet(name="Ebook Central", published=published, sru=sru, oai=oai)
        db.add(record_set)
        db.flush()
        book_id = TestARecordSetsSwitchesSettleItsBooks._licensed(db, record_set.id, key="ebc0001")
        settings_store.record_oai_service(db)
        return record_set.id, book_id

    @staticmethod
    def _licensed(db, set_id: int, *, key: str) -> int:
        """One more aged Book of the set."""
        book = Book(
            title="Licensed",
            format=BookFormat.EBOOK,
            ownership=OwnershipStatus.LICENSED,
            record_set_id=set_id,
            record_set_key=key,
        )
        db.add(book)
        db.commit()
        _age(db, book.id)
        return book.id

    def test_unpublishing_the_set_tombstones_its_books(self, db):
        set_id, book_id = self._vendored(db, published=True, oai=True)
        record_set = db.get(RecordSet, set_id)
        record_set.published, record_set.oai = False, False
        db.commit()
        assert _tombstones(db) == {book_id}

    def test_closing_oai_alone_tombstones_them_too(self, db):
        set_id, book_id = self._vendored(db, published=True, oai=True)
        db.get(RecordSet, set_id).oai = False
        db.commit()
        assert _tombstones(db) == {book_id}

    def test_publishing_again_clears_the_tombstone_and_restamps(self, db):
        set_id, book_id = self._vendored(db, published=True, oai=True)
        record_set = db.get(RecordSet, set_id)
        record_set.published, record_set.oai = False, False
        db.commit()
        _age(db, book_id)
        record_set = db.get(RecordSet, set_id)
        record_set.published, record_set.oai = True, True
        db.commit()
        assert _tombstones(db) == set()
        assert _stamp_of(db, book_id) > PAST

    def test_a_set_never_open_to_oai_leaves_no_tombstone(self, db):
        """Published to the catalogue alone and then withdrawn: no harvester
        could have seen it, so a tombstone would publish its id."""
        set_id, book_id = self._vendored(db, published=True, oai=False)
        db.get(RecordSet, set_id).published = False
        db.commit()
        assert _tombstones(db) == set()
        assert _stamp_of(db, book_id) == PAST

    @pytest.mark.sqlite_only(reason="lowers the sqlite3 driver's bound variable limit")
    def test_a_set_larger_than_the_bind_limit_unpublishes_and_publishes_again(self, db, monkeypatch):
        """Q329 admits 250,000 Books a set, past either engine's bind limit.
        Both are scaled down here, the limit below the set and the statement
        size below the limit, so a flip binding one list per Book is refused."""
        set_id, first = self._vendored(db, published=True, oai=True)
        books = {first} | {self._licensed(db, set_id, key=f"ebc{n:04}") for n in range(2, 41)}
        monkeypatch.setattr(harvest, "_IDS_PER_STATEMENT", 10)
        db.commit()  # gives back the connection taken before the limit, which would keep none
        with _bind_limit(20):
            record_set = db.get(RecordSet, set_id)
            record_set.published, record_set.oai = False, False
            db.commit()
            unpublished = _tombstones(db)
            for book_id in books:
                _age(db, book_id)
            record_set = db.get(RecordSet, set_id)
            record_set.published, record_set.oai = True, True
            db.commit()
            assert (unpublished, _tombstones(db)) == (books, set())
            assert min(_stamp_of(db, book_id) for book_id in books) > PAST

    def test_closing_sru_alone_moves_nothing_in_oai(self, db):
        set_id, book_id = self._vendored(db, published=True, oai=True, sru=True)
        db.get(RecordSet, set_id).sru = False
        db.commit()
        assert (_tombstones(db), _stamp_of(db, book_id)) == (set(), PAST)

    def test_renaming_the_set_moves_nothing(self, db):
        set_id, book_id = self._vendored(db, published=True, oai=True)
        db.get(RecordSet, set_id).name = "Ebook Central, renamed"
        db.commit()
        assert (_tombstones(db), _stamp_of(db, book_id)) == (set(), PAST)


class TestNoTombstoneBeforeTheFirstRequestServed:
    """Owner's decision on issue #176: a record that left before any harvester
    could have seen it publishes neither its id nor the day it left."""

    def test_a_book_leaving_before_the_provider_served_leaves_none(self, db, book):
        db.get(Book, book).is_private = True
        db.commit()
        assert _tombstones(db) == set()

    def test_a_book_leaving_after_it_leaves_one_with_the_switch_off(self, db, book, served):
        assert settings_store.get_bool(db, SettingKey.OAI_PROVIDER_ENABLED) is False
        db.get(Book, book).is_private = True
        db.commit()
        assert _tombstones(db) == {book}


class TestNothingWritesPastBothDoors:
    """The residual: text SQL and a bare `Connection` are invisible to the events.
    Read off the application modules, which leave out tests and migrations (a
    migration runs before any harvest).

    What these let through: a `Connection` reached under another name than the
    calls `connection()` and `connect()`, such as `engine.begin()` or
    `session.bind`, and text SQL built from a variable rather than a literal."""

    WATCHED = harvest.watched().tables

    #: Modules allowed a `Connection` of their own, and why.
    CONNECTION_TAKERS = {
        # The one writer past both doors, by design: it writes the two columns
        # the doors exist to keep, and must not trigger itself.
        "harvest.py": "the harvest's own statements",
        # The migration runner, which runs before any session exists and writes
        # through Alembic, which follows nothing.
        "schema.py": "Alembic and the legacy fixups",
        # Creates and checks the Postgres database; writes no table.
        "scripts/postgres_database.py": "the database itself, before any table",
    }

    def test_no_application_module_writes_these_tables_as_text(self):
        """Read as the call `text(...)` with a literal argument, so a docstring
        naming an UPDATE is not one."""
        verbs = ("UPDATE ", "INSERT INTO ", "DELETE FROM ")
        found = []
        for name, source in application_sources().items():
            for node in ast.walk(ast.parse(source, name)):
                if not (
                    isinstance(node, ast.Call)
                    and getattr(node.func, "attr", getattr(node.func, "id", "")) == "text"
                ):
                    continue
                literal = " ".join(
                    arg.value
                    for arg in ast.walk(node)
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
                ).upper()
                if any(f"{verb}{table.upper()}" in literal for verb in verbs for table in self.WATCHED):
                    found.append(f"{name}:{node.lineno}")
        assert found == []

    def test_no_application_module_updates_record_sets_in_bulk(self):
        """`_reswitched_sets` reads a set's switches off the unit of work, so a
        bulk `update(RecordSet)` would flip one with no tombstone and no
        restamp. Read as the call with `RecordSet` as its argument; a
        `Query.update` or the table reached under another name passes."""
        found = [
            f"{name}:{node.lineno}"
            for name, source in application_sources().items()
            for node in ast.walk(ast.parse(source, name))
            if isinstance(node, ast.Call)
            and getattr(node.func, "attr", getattr(node.func, "id", "")) == "update"
            and any(isinstance(arg, ast.Name) and arg.id == "RecordSet" for arg in node.args)
        ]
        assert found == []

    def test_no_application_module_runs_driver_sql(self):
        assert [name for name, source in application_sources().items() if "exec_driver_sql" in source] == []

    def test_no_application_module_takes_a_connection_of_its_own(self):
        """`session.connection()` or `engine.connect()`: a statement executed on
        either passes neither door."""
        found = []
        for name, source in application_sources().items():
            if name in self.CONNECTION_TAKERS:
                continue
            for node in ast.walk(ast.parse(source, name)):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and (node.func.attr == "connection" or (node.func.attr == "connect" and not node.args))
                ):
                    found.append(f"{name}:{node.lineno}")
        assert found == []


def test_importing_models_alone_registers_the_events():
    """Any process that can name a Book has the listeners, a migration script or a
    one off job included, because `models.py` imports this module at its foot."""
    probe = (
        "import sys, models; from sqlalchemy import event; from sqlalchemy.orm import Session; "
        "h = sys.modules['harvest']; "
        "assert event.contains(Session, 'before_flush', h._before_flush); "
        "assert event.contains(Session, 'do_orm_execute', h._on_execute)"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe], cwd=BACKEND, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
