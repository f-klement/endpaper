"""Tests for backend/schema.py: the Alembic runner and its legacy adoption.

The risky case is not a fresh install, it is a database that has been running
since before Alembic existed. These tests build such a database on purpose and
then check it is adopted without losing data.
"""

import ast
import hashlib
import json
import os
import random
import re
import sqlite3
import subprocess
import sys
import warnings
import zipfile
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from types import ModuleType
from typing import Any, Final, NamedTuple
from zoneinfo import ZoneInfo

import pytest
from alembic.script import ScriptDirectory
from pydantic import BaseModel
from sqlalchemy import CheckConstraint, DateTime, MetaData, String, create_engine, event, inspect, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError, SAWarning
from sqlalchemy.sql.schema import ScalarElementColumnDefault

import accession
import backup
import classification_schemes
import credentials
import filing
import marc_fields
import models  # registers the tables on Base.metadata
import schema
import settings_store
import targets
from database import Base, SessionLocal, engine
from dialect import AddedRule, SwappedRule
from enums import (
    AuthorityScheme,
    AuthoritySupplier,
    BookFormat,
    BookIdentifierScheme,
    CatalogueSource,
    ClassificationScheme,
)
from migrations.versions import (
    a6d3f92c7b14_a_nul_clause_on_two_glob_rules as a_nul_clause_on_two_glob_rules,
)
from migrations.versions import (
    b02c2708987e_a_book_is_an_item_of_an_instance as a_book_is_an_item_of_an_instance,
)
from migrations.versions import (
    b2e94f7c1a03_where_a_book_file_is_said_to_be as where_a_book_file_is_said_to_be,
)
from migrations.versions import (
    b7d4e6f01a95_a_catalogue_source_becomes_a_row as a_catalogue_source_becomes_a_row,
)
from migrations.versions import (
    b8f4c1a7e309_bound_the_bytes_three_columns_never_had as bound_the_bytes,
)
from migrations.versions import (
    c4e19b7d2a06_count_library_events_as_they_happen as count_library_events,
)
from migrations.versions import (
    c7b0a3e5d281_what_a_store_calls_a_book as what_a_store_calls_a_book,
)
from migrations.versions import (
    c2015421927e_an_lcsh_heading_drops_its_closing_full_stop as drops_its_closing_full_stop,
)
from migrations.versions import (
    d2f18f1aa623_the_cover_moves_to_the_instance as the_cover_moves,
)
from migrations.versions import (
    e5d608a3183d_the_isbn_moves_to_the_instance as the_isbn_moves_to_the_instance,
)
from migrations.versions import (
    f1c30ab27d84_store_the_shelf_key_beside_the_number as revision,
)
from migrations.versions import (
    f4a1c62d0b97_bind_every_text_ceiling_on_bytes_too as bind_every_text_ceiling,
)
from migrations.versions import (
    f73ebc9f0436_a_published_catalogue_keeps_its_sru_server as keeps_its_sru_server,
)
from migrations.versions import (
    fa51feae1ebc_headings_identifiers_and_links_move_to_the_instance as the_children_move,
)
from routers.books import _items_after
from routers.oai import OAI_PREFIX
from routers.sru import SRU_PREFIX
from schemas.opds import OpdsServerIn
from tests import sqlite_only
from tests.corpus import BACKEND, application_modules
from tests.helpers import REFUSED_BY_THE_DATABASE, duplicated_key
from tests.test_dialect import ADDED_RULES, SWAP_CHAIN, THE_SWAPS, _swap_rows, first_swap
from tests.test_filing import CORPUS

TREE_GUARDS = {
    "TestTheBoundsThisRevisionPutOnBytes": ("application_modules",),
}


def _built_in_key(scheme: str, number: str) -> str:
    """The key a built in scheme's row stores, under the rule its seed row names."""
    return filing.sort_key_under(classification_schemes.BUILT_IN[ClassificationScheme(scheme)].filing, number)


def drop_everything() -> None:
    """A truly empty database, `alembic_version` included.

    The tables are reflected from the database rather than read off
    Base.metadata, because a test may leave the schema at an older revision
    whose foreign keys the models no longer declare: before revision
    fa51feae1ebc `classifications` references `books`, the models order it
    after `books`, and Postgres refuses `DROP TABLE books` while the old
    constraint stands. Reflection drops `alembic_version` too, which Alembic
    would otherwise read as a schema already at head.
    """
    live = MetaData()
    live.reflect(bind=engine)
    live.drop_all(bind=engine)
    with engine.connect() as connection:
        connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
        connection.commit()


def build_pre_alembic_database() -> None:
    """Recreate the oldest shape still plausibly in the wild.

    Built by migrating to the baseline and then removing `alembic_version`,
    rather than from `Base.metadata`: the metadata describes *today's* schema,
    which has moved on since. Using it would produce a database claiming to be
    pre-Alembic while already carrying every later column, and the migration
    under test would then be asked to add columns that exist.
    """
    # The BASELINE specifically, not head: this is meant to be the schema as it
    # stood before Alembic, which is exactly what the baseline describes.
    at_revision(schema.BASELINE_REVISION)
    with engine.connect() as connection:
        connection.execute(text("DROP TABLE alembic_version"))
        connection.commit()

    with engine.connect() as connection:
        connection.execute(text("DROP INDEX IF EXISTS uq_user_books_user_book"))
        connection.execute(
            text("INSERT INTO users (username, password_hash, is_admin) VALUES ('kim','x',TRUE)")
        )
        connection.execute(text("INSERT INTO books (title) VALUES ('An Old Book')"))
        connection.execute(text("INSERT INTO user_books (user_id, book_id, status) VALUES (1,1,'unread')"))
        connection.execute(text("INSERT INTO user_books (user_id, book_id, status) VALUES (1,1,'read')"))
        connection.commit()


def _insert(connection: Connection, table: str, row: dict[str, Any]) -> int:
    """One row of `row` into `table`, by bound parameter; its id."""
    columns, values = ", ".join(row), ", ".join(f":{column}" for column in row)
    statement = text(f"INSERT INTO {table} ({columns}) VALUES ({values}) RETURNING id")
    return int(connection.execute(statement, row).scalar_one())


def book_at_head(connection: Connection, title: str, **book: Any) -> int:
    """Insert one Book at head and return its id: an instance titled `title`
    first, since `books.instance_id` is not null."""
    instance_id = _insert(connection, "instances", {"title": title})
    return _insert(connection, "books", {"instance_id": instance_id, **book})


class _Restorer(NamedTuple):
    """Who a restore called directly names in its `RESTORED` event."""

    id: int
    username: str


_RESTORER: Final = _Restorer(id=1, username="restorer")

#: A SELECT of `{}` over each Book at head joined to its instance, which holds
#: the title and the work details since b02c2708987e.
AT_HEAD: Final = "SELECT {} FROM books JOIN instances ON instances.id = books.instance_id"
TITLES_AT_HEAD: Final = AT_HEAD.format("instances.title")


#: The database the chain builds at head, copied by `_head_built_once`. None on
#: Postgres, where `at_head` runs the chain instead.
_head: sqlite3.Connection | None = None

#: The database the chain builds up to each revision a case starts from, copied by
#: `_head_built_once` on its way to head. Empty on Postgres.
_at: dict[str, sqlite3.Connection] = {}


def _revisions_cases_start_from() -> list[str]:
    """Every `PREVIOUS` and `REVISION` a test class here names, and the baseline,
    in the order the chain reaches them.

    Read off the classes rather than listed, so a class that adds one is built
    without a second edit; `at_revision` refuses any other. The chain is linear,
    so one walk passes through each of them on its way to head.
    """
    named = {schema.BASELINE_REVISION}
    for value in list(globals().values()):
        if isinstance(value, type) and value.__name__.startswith("Test"):
            named |= {getattr(value, a) for a in ("PREVIOUS", "REVISION") if hasattr(value, a)}
    scripts = list(ScriptDirectory.from_config(schema._alembic_config()).walk_revisions())
    merges = [script.revision for script in scripts if isinstance(script.down_revision, (tuple, list))]
    assert not merges, f"a merge revision makes the walk to head no longer pass through each: {merges}"
    chain = [script.revision for script in reversed(scripts)]
    unknown = named - set(chain)
    assert not unknown, f"named as a starting point, but no revision of the chain: {sorted(unknown)}"
    return [rev for rev in chain if rev in named]


@pytest.fixture(autouse=True, scope="module")
def _head_built_once() -> Iterator[None]:
    """Run the whole chain once in this process and keep a copy of what it built,
    at head and at every revision a case starts from.

    **The copy is the migrations' output, not a second description of it**, so
    `at_head` keeps "The suite's database is the migrations'" in
    `docs/decisions.md` true: what `at_head` restores is what the revisions
    built in this same process.
    `test_a_restored_head_is_the_database_the_chain_builds` checks that the copy
    matches a fresh build, order of statements and of constraint clauses aside,
    and that a restore dumps exactly as the copy does.

    Module scoped, so it runs before any test's `monkeypatch` and a patched
    revision or runner can never be what gets copied. Each xdist worker is its
    own process, so each builds its own.
    """
    global _head
    drop_everything()
    if engine.dialect.name != "sqlite":
        schema.upgrade_to_head()
        yield
        return
    for starting_point in _revisions_cases_start_from():
        schema.upgrade_to(starting_point)
        built = sqlite3.connect(":memory:")
        with _live_file() as live:
            live.backup(built)
        _at[starting_point] = built
    schema.upgrade_to_head()
    copy = sqlite3.connect(":memory:")
    with _live_file() as live:
        live.backup(copy)
    _head = copy
    try:
        yield
    finally:
        _head = None
        copy.close()
        for built in _at.values():
            built.close()
        _at.clear()


def at_head() -> None:
    """The database the chain builds at head, without running the chain again.

    Replaying the chain on every test's teardown was the largest single cost in
    this file. SQLite's backup API copies the pages over the live file through one of the
    engine's own connections, so the pool keeps its connections and every other
    one rereads the schema, because the backup bumps the destination's schema
    cookie. Swapping the file under the pool instead would leave those
    connections on the old inode.

    **For a test whose subject is not the chain.** A test of an upgrade from
    nothing, of a boot, or of one step between two revisions still runs the
    chain, since the replay is what it is checking. So does a test that patches
    a revision or the runner: on SQLite `at_head` restores the unpatched copy
    and would leave the patch unexercised, so such a test calls
    `drop_everything()` and `schema.upgrade_to_head()` itself.
    """
    if _head is None:
        drop_everything()
        schema.upgrade_to_head()
        return
    with _live_file() as live:
        _head.backup(live)


def at_revision(revision: str) -> None:
    """The database the chain builds from nothing up to `revision`, restored
    the way `at_head` restores head.

    Each class building an older database ran the chain from nothing for every
    case. The copy is the chain's output in this same process, taken by the
    module fixture before any case, so a patch inside a case can never be what
    every later case of that revision restores. **A revision the fixture did
    not copy is refused rather than built here**, which is where a patch would
    reach it: name it as the class's `PREVIOUS` or `REVISION`. A case that
    patches a revision or the runner still runs `drop_everything()` and
    `schema.upgrade_to()` itself, for `at_head`'s reason.
    """
    if engine.dialect.name != "sqlite":
        drop_everything()
        schema.upgrade_to(revision)
        return
    built = _at.get(revision)
    if built is None:
        pytest.fail(
            f"{revision} was not copied before the cases ran: name it as a test class's PREVIOUS or REVISION",
            pytrace=False,
        )
    with _live_file() as live:
        built.backup(live)


@contextmanager
def _live_file() -> Iterator[sqlite3.Connection]:
    """One of the engine's own pooled connections, as the driver's object."""
    raw = engine.raw_connection()
    try:
        live = raw.driver_connection
        assert isinstance(live, sqlite3.Connection), type(live)
        yield live
    finally:
        raw.close()


@pytest.fixture(autouse=True)
def restore_schema():
    """Leave the database as the rest of the suite expects to find it."""
    yield
    at_head()


def current_revision() -> str | None:
    with engine.connect() as connection:
        return connection.execute(text("SELECT version_num FROM alembic_version")).scalar()


def table_names() -> set[str]:
    return set(inspect(engine).get_table_names())


class TestEmptyDatabase:
    def test_creates_every_table(self):
        drop_everything()

        schema.upgrade_to_head()

        assert {"books", "users", "tags", "loans", "notes", "user_books", "book_tags"} <= (table_names())

    def test_records_the_revision(self):
        drop_everything()
        schema.upgrade_to_head()
        assert current_revision() is not None


class TestTheChainRunsBothWays:
    def test_every_revision_downgrades_to_an_empty_database(self):
        # The other downgrade tests stop at a named revision, so the oldest
        # downgrades are reached by this one alone.
        from alembic import command

        at_head()

        command.downgrade(schema._alembic_config(), "base")

        assert table_names() == {"alembic_version"}

    def test_a_database_downgraded_to_nothing_upgrades_again(self):
        from alembic import command

        at_head()
        head = current_revision()
        command.downgrade(schema._alembic_config(), "base")

        schema.upgrade_to_head()

        assert current_revision() == head
        assert {"books", "users", "tags", "loans", "notes", "user_books", "book_tags"} <= (table_names())

    def test_rendering_the_chain_as_sql_is_refused_before_a_line_is_printed(self):
        from io import StringIO

        from alembic import command
        from alembic.util import CommandError

        config = schema._alembic_config()
        config.output_buffer = StringIO()

        with pytest.raises(CommandError, match="cannot be rendered offline"):
            command.upgrade(config, "head", sql=True)

        assert config.output_buffer.getvalue() == ""


def _dump(live: sqlite3.Connection) -> list[str]:
    """Every statement that would rebuild the file, schema and rows both."""
    return list(live.iterdump())


def _driver(connection: Connection) -> sqlite3.Connection:
    """The `sqlite3` connection under `connection`. A read through it is no
    statement the guard's listener sees, so a caller is judged here instead."""
    sqlite_only.judge("the sqlite3 driver connection", sys._getframe())
    live = connection.connection.driver_connection
    assert isinstance(live, sqlite3.Connection), type(live)
    return live


#: How a table clause that is not a column begins, in SQLAlchemy's DDL.
_CONSTRAINT_CLAUSES: Final = ("CONSTRAINT", "PRIMARY KEY", "UNIQUE", "CHECK", "FOREIGN KEY")


def _unordered(statements: list[str]) -> Counter[tuple[str, ...]]:
    """A dump with the order of its statements, and of each table's clauses, dropped.

    **Two runs of the chain do not write the same text.** A batch rebuild lists a
    table's constraints and indexes in an order that moves between runs in one
    process, so a byte comparison of two honest builds fails. Columns did not
    move, and their position matters to `SELECT *` and a positional `INSERT`, so
    they stay in order and only the constraint clauses are sorted. The clause
    split follows SQLAlchemy's own layout. A table whose text is not in that
    layout, written by a literal statement or extended by `ADD COLUMN`, splits
    into fewer clauses or none, and the text left unsplit keeps its order.
    """
    shapes: Counter[tuple[str, ...]] = Counter()
    for statement in statements:
        opening, bracket, body = statement.partition(" (\n\t")
        if statement.startswith("CREATE TABLE") and bracket and body.endswith("\n);"):
            clauses = body.removesuffix("\n);").split(", \n\t")
            columns = [c for c in clauses if not c.startswith(_CONSTRAINT_CLAUSES)]
            constraints = sorted(c for c in clauses if c.startswith(_CONSTRAINT_CLAUSES))
            shapes[(opening, *columns, *constraints)] += 1
        else:
            shapes[(statement,)] += 1
    return shapes


#: The settings row each build of the chain writes with its own instant.
_EPOCH_ROW: Final = re.compile(r"""^INSERT INTO "settings" VALUES\('statistics_epoch',.*\);$""")


def _epoch_masked(statements: list[str]) -> list[str]:
    """A dump with the statistics epoch's instant blanked.

    **Two builds of the chain stamp two instants**: the tallies revision writes
    `statistics_epoch` as the moment it ran, value and `updated_at` both, so two
    honest builds differ there and nowhere else. Only the comparison between two
    builds masks it; a restore of one build is still compared exactly.
    """
    return ["<the statistics epoch row>" if _EPOCH_ROW.match(s) else s for s in statements]


class TestTheHeadThisFileRestores:
    @pytest.mark.sqlite_only(reason="compares SQLite's own dump of the file")
    def test_a_restored_head_is_the_database_the_chain_builds(self):
        """What makes `at_head` safe to put where the chain used to run.

        The copy against a build of the chain, for what it holds; then the
        restore against the copy, dumped exactly, read through a connection held
        open across it, so one the backup did not write through has to see the
        new schema as well. Restored twice: from a schema a test edited at head,
        with the stamp still at head, and from a database downgraded to nothing.
        """
        from alembic import command

        assert _head is not None, "the module fixture took no copy on SQLite"
        drop_everything()
        schema.upgrade_to_head()
        with engine.connect() as other:
            assert _unordered(_epoch_masked(_dump(_head))) == _unordered(_epoch_masked(_dump(_driver(other))))
            other.exec_driver_sql("DROP INDEX ix_books_format")
            other.commit()

            at_head()

            assert _dump(_driver(other)) == _dump(_head)
            command.downgrade(schema._alembic_config(), "base")

            at_head()

            assert _dump(_driver(other)) == _dump(_head)

    @pytest.mark.sqlite_only(reason="Postgres builds each revision in place, so nothing is copied to refuse")
    def test_a_revision_no_class_names_is_refused_rather_than_built(self):
        """Every named revision is copied before the cases run, so the refusal
        fires for no case today. Without this, building the miss lazily again
        would pass the suite, and a build inside a case is where a patch reaches
        the copy every later case restores."""
        chain = [s.revision for s in ScriptDirectory.from_config(schema._alembic_config()).walk_revisions()]
        unnamed = next(revision for revision in chain if revision not in _at)

        with pytest.raises(pytest.fail.Exception, match="was not copied before the cases ran"):
            at_revision(unnamed)


class TestAdoptingAPreAlembicDatabase:
    """The migration path for an installation that predates Alembic."""

    def test_is_adopted_and_brought_to_head(self):
        """Stamping at the baseline is the intermediate step, not the result.

        An unmanaged database is recognised, stamped at the revision matching
        its actual shape, and then upgraded the rest of the way like any other.
        """
        build_pre_alembic_database()
        assert "alembic_version" not in table_names()

        schema.upgrade_to_head()

        assert current_revision() is not None
        assert current_revision() != schema.BASELINE_REVISION, (
            "expected the adopted database to be upgraded past the baseline"
        )

    def test_gains_the_columns_added_after_the_baseline(self):
        # Proof the adopted database really did run the later revisions rather
        # than merely being labelled as current.
        build_pre_alembic_database()

        schema.upgrade_to_head()

        # The three moved to `instances` at b02c2708987e, so finding them there
        # proves the later revisions ran, that one included.
        columns = {column["name"] for column in inspect(engine).get_columns("instances")}
        assert {"page_count", "language", "categories"} <= columns
        assert "settings" in table_names()

    def test_keeps_existing_data(self):
        # The whole point. A migration that empties someone's catalogue is
        # worse than no migration.
        build_pre_alembic_database()

        schema.upgrade_to_head()

        with engine.connect() as connection:
            assert connection.execute(text(TITLES_AT_HEAD)).scalar() == "An Old Book"
            assert connection.execute(text("SELECT username FROM users")).scalar() == "kim"

    def test_applies_the_missing_unique_index(self):
        build_pre_alembic_database()

        schema.upgrade_to_head()

        indexes = {index["name"] for index in inspect(engine).get_indexes("user_books")}
        assert "uq_user_books_user_book" in indexes

    def test_collapses_duplicate_status_rows_keeping_the_latest(self):
        # The unique index cannot be created while duplicates remain, and the
        # most recent row is the status the member last chose.
        build_pre_alembic_database()

        schema.upgrade_to_head()

        with engine.connect() as connection:
            assert connection.execute(text("SELECT COUNT(*) FROM user_books")).scalar() == 1
            assert connection.execute(text("SELECT status FROM user_books")).scalar() == "read"


class TestLegacyFixups:
    @pytest.mark.sqlite_only(
        reason="builds a books table from before Alembic, which only a SQLite install ever had"
    )
    def test_adds_is_private_to_a_database_that_predates_it(self):
        drop_everything()
        with engine.connect() as connection:
            connection.execute(
                text("CREATE TABLE books (id INTEGER PRIMARY KEY, title VARCHAR(500) NOT NULL)")
            )
            connection.execute(text("INSERT INTO books (title) VALUES ('Old Book')"))
            connection.commit()

        schema.apply_legacy_fixups()

        columns = {column["name"] for column in inspect(engine).get_columns("books")}
        assert "is_private" in columns

    @pytest.mark.sqlite_only(
        reason="builds a books table from before Alembic, which only a SQLite install ever had"
    )
    def test_existing_rows_default_to_public(self):
        drop_everything()
        with engine.connect() as connection:
            connection.execute(
                text("CREATE TABLE books (id INTEGER PRIMARY KEY, title VARCHAR(500) NOT NULL)")
            )
            connection.execute(text("INSERT INTO books (title) VALUES ('Old Book')"))
            connection.commit()

        schema.apply_legacy_fixups()

        with engine.connect() as connection:
            assert connection.execute(text("SELECT is_private FROM books")).scalar() == 0

    def test_is_idempotent(self):
        build_pre_alembic_database()
        schema.apply_legacy_fixups()
        schema.apply_legacy_fixups()

        indexes = {index["name"] for index in inspect(engine).get_indexes("user_books")}
        assert "uq_user_books_user_book" in indexes

    def test_does_nothing_on_an_empty_database(self):
        drop_everything()
        schema.apply_legacy_fixups()
        assert "books" not in table_names()


class TestRepeatedBoots:
    def test_upgrading_twice_is_a_no_op(self):
        # init_db() runs this on every start, so it has to be safe to repeat.
        drop_everything()
        schema.upgrade_to_head()
        first = current_revision()

        schema.upgrade_to_head()

        assert current_revision() == first

    def test_data_survives_a_second_boot(self):
        drop_everything()
        schema.upgrade_to_head()
        with engine.connect() as connection:
            book_at_head(connection, "Kept")
            connection.commit()

        schema.upgrade_to_head()

        with engine.connect() as connection:
            assert connection.execute(text(TITLES_AT_HEAD)).scalar() == "Kept"


class TestHyphenatingTheAgeTags:
    """Revision 95b6a61d6668, which renames data rather than changing schema.

    The rename is only safe because migrations run before `seed_tags()`. If it
    did not happen, seeding would match on the new name, find nothing, and
    insert a second row beside the old one.
    """

    # Spelled with an escape so this file holds no literal en dash of its own.
    OLD_NAME = "Children (0\u20138)"
    NEW_NAME = "Children (0-8)"
    PREVIOUS = "a7feb2db74ac"

    def build_database_with_old_tag_names(self) -> int:
        """A database one revision back, holding a tagged book. Returns the tag id."""
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(
                text("INSERT INTO tags (name, category) VALUES (:name, 'age')"),
                {"name": self.OLD_NAME},
            )
            tag_id = connection.execute(
                text("SELECT id FROM tags WHERE name = :name"), {"name": self.OLD_NAME}
            ).scalar_one()
            connection.execute(
                text(
                    "INSERT INTO books (title, is_private, added_at, ownership) "
                    "VALUES ('Dune', FALSE, CURRENT_TIMESTAMP, 'owned')"
                )
            )
            book_id = connection.execute(text("SELECT id FROM books")).scalar_one()
            connection.execute(
                text("INSERT INTO book_tags (book_id, tag_id) VALUES (:b, :t)"),
                {"b": book_id, "t": tag_id},
            )
            connection.commit()
        return int(tag_id)

    def tag_names(self) -> list[str]:
        with engine.connect() as connection:
            return [
                row[0] for row in connection.execute(text("SELECT name FROM tags WHERE category = 'age'"))
            ]

    def test_renames_the_existing_row(self):
        self.build_database_with_old_tag_names()

        schema.upgrade_to_head()

        assert self.NEW_NAME in self.tag_names()
        assert self.OLD_NAME not in self.tag_names()

    def test_keeps_the_same_tag_id(self):
        """UPDATE, not delete-and-insert: book_tags references the id."""
        tag_id = self.build_database_with_old_tag_names()

        schema.upgrade_to_head()

        with engine.connect() as connection:
            renamed = connection.execute(
                text("SELECT name FROM tags WHERE id = :id"), {"id": tag_id}
            ).scalar_one()
        assert renamed == self.NEW_NAME

    def test_a_book_keeps_its_tag(self):
        tag_id = self.build_database_with_old_tag_names()

        schema.upgrade_to_head()

        with engine.connect() as connection:
            links = connection.execute(text("SELECT tag_id FROM book_tags")).scalars().all()
        assert links == [tag_id]

    def test_seeding_afterwards_does_not_duplicate_it(self):
        """The whole point of doing this as a migration rather than by hand."""
        import main

        self.build_database_with_old_tag_names()
        schema.upgrade_to_head()

        main.seed_tags()

        assert self.tag_names().count(self.NEW_NAME) == 1

    def test_the_downgrade_puts_the_name_back(self):
        from alembic import command

        self.build_database_with_old_tag_names()
        schema.upgrade_to_head()

        # Alembic directly: schema.py only ever moves forward, because the app
        # has no reason to downgrade itself at startup.
        command.downgrade(schema._alembic_config(), "a7feb2db74ac")

        assert self.OLD_NAME in self.tag_names()


class TestLendingToSomeoneWithoutAnAccount:
    """Revision d5c31b7a09fe, which rewrites the loans table.

    Batch mode rebuilds a SQLite table by reflecting it, and the partial unique
    index on `loans` is the thing most likely to come back subtly wrong: as a
    plain unique index it would forbid ever lending a book twice. So the
    migration drops it first and recreates it, and these tests check both the
    new column and the old rule.
    """

    PREVIOUS = "f2b8d6a03c17"

    def build_database_with_a_loan(self) -> None:
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(
                text("INSERT INTO users (username, password_hash, is_admin) VALUES ('kim','x',TRUE)")
            )
            connection.execute(
                text(
                    "INSERT INTO books (title, is_private, added_at, ownership) "
                    "VALUES ('Dune', FALSE, CURRENT_TIMESTAMP, 'owned')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO loans (book_id, loaned_to_user_id, loaned_by_user_id, "
                    "loaned_at) VALUES (1, 1, 1, CURRENT_TIMESTAMP)"
                )
            )
            connection.commit()

    def test_the_existing_loan_survives(self):
        self.build_database_with_a_loan()

        schema.upgrade_to_head()

        with engine.connect() as connection:
            assert connection.execute(text("SELECT COUNT(*) FROM loans")).scalar() == 1
            assert connection.execute(text("SELECT loaned_to_user_id FROM loans")).scalar() == 1

    def test_the_borrower_name_column_arrives(self):
        self.build_database_with_a_loan()

        schema.upgrade_to_head()

        columns = {column["name"] for column in inspect(engine).get_columns("loans")}
        assert "loaned_to_name" in columns

    def test_a_loan_with_no_member_becomes_possible(self):
        self.build_database_with_a_loan()

        schema.upgrade_to_head()

        with engine.connect() as connection:
            connection.execute(
                text(
                    "INSERT INTO loans (book_id, loaned_to_name, loaned_by_user_id, "
                    "loaned_at, returned_at) "
                    "VALUES (1, 'the neighbour', 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
            connection.commit()
            assert connection.execute(text("SELECT COUNT(*) FROM loans")).scalar() == 2

    def test_naming_both_borrowers_is_refused_by_the_database(self):
        self.build_database_with_a_loan()

        schema.upgrade_to_head()

        with engine.connect() as connection, pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO loans (book_id, loaned_to_user_id, loaned_to_name, "
                    "loaned_by_user_id, loaned_at) "
                    "VALUES (1, 1, 'the neighbour', 1, CURRENT_TIMESTAMP)"
                )
            )

    def test_the_open_loan_index_is_still_partial(self):
        """A plain unique index would make a returned book unlendable for good."""
        self.build_database_with_a_loan()

        schema.upgrade_to_head()

        with engine.connect() as connection:
            connection.execute(text("UPDATE loans SET returned_at = CURRENT_TIMESTAMP WHERE id = 1"))
            connection.execute(
                text(
                    "INSERT INTO loans (book_id, loaned_to_user_id, loaned_by_user_id, "
                    "loaned_at) VALUES (1, 1, 1, CURRENT_TIMESTAMP)"
                )
            )
            connection.commit()
            assert connection.execute(text("SELECT COUNT(*) FROM loans")).scalar() == 2

    def test_two_open_loans_on_one_book_are_still_refused(self):
        self.build_database_with_a_loan()

        schema.upgrade_to_head()

        with engine.connect() as connection, pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO loans (book_id, loaned_to_name, loaned_by_user_id, "
                    "loaned_at) VALUES (1, 'the neighbour', 1, CURRENT_TIMESTAMP)"
                )
            )

    def test_the_downgrade_drops_loans_it_cannot_represent(self):
        from alembic import command

        self.build_database_with_a_loan()
        schema.upgrade_to_head()
        with engine.connect() as connection:
            connection.execute(text("UPDATE loans SET returned_at = CURRENT_TIMESTAMP WHERE id = 1"))
            connection.execute(
                text(
                    "INSERT INTO loans (book_id, loaned_to_name, loaned_by_user_id, "
                    "loaned_at) VALUES (1, 'the neighbour', 1, CURRENT_TIMESTAMP)"
                )
            )
            connection.commit()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            remaining = connection.execute(text("SELECT id FROM loans")).scalars().all()
        assert remaining == [1]


class TestUpgradingStoredCovers:
    """Revision b8e2f04c17aa, which rewrites data rather than schema.

    The column validator applies to new writes, but it fires on a write, and a
    book enriched from Google last month is not going to be written again. Its
    cover would stay blocked by the browser for good.

    The second statement follows the same argument to its end: a legacy
    `data:` or `//host` value is refused on every new write and nothing
    rewrites an old row to find out.

    Each case stops at this revision: the cover later moves to the instance,
    and that move reads a local URL naming no held file as none, which would
    hide what this revision kept.
    """

    PREVIOUS = "d5c31b7a09fe"
    REVISION = "b8e2f04c17aa"

    def build_database_with_covers(self) -> None:
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            for title, cover in (
                ("Insecure", "http://books.google.com/c.jpg"),
                ("Secure", "https://covers.openlibrary.org/b/isbn/1-L.jpg"),
                ("Uploaded", "/covers/3.jpg"),
                ("None", None),
                ("Script", "javascript:alert(1)"),
                ("Data", "data:image/svg+xml,<svg/>"),
                ("SchemeRelative", "//evil.invalid/x.jpg"),
                ("Traversal", "/covers/../api/books/export"),
                ("ShoutedScheme", "HTTPS://covers.openlibrary.org/b/isbn/2-L.jpg"),
            ):
                connection.execute(
                    text(
                        "INSERT INTO books (title, cover_url, is_private, added_at, "
                        "ownership) VALUES (:t, :c, FALSE, CURRENT_TIMESTAMP, 'owned')"
                    ),
                    {"t": title, "c": cover},
                )
            connection.commit()

    def cover_of(self, title: str) -> str | None:
        with engine.connect() as connection:
            return connection.execute(
                text("SELECT cover_url FROM books WHERE title = :t"), {"t": title}
            ).scalar()

    def test_an_http_cover_is_upgraded(self):
        self.build_database_with_covers()

        schema.upgrade_to(self.REVISION)

        assert self.cover_of("Insecure") == "https://books.google.com/c.jpg"

    def test_an_https_cover_is_untouched(self):
        self.build_database_with_covers()

        schema.upgrade_to(self.REVISION)

        assert self.cover_of("Secure") == "https://covers.openlibrary.org/b/isbn/1-L.jpg"

    def test_a_locally_uploaded_cover_is_untouched(self):
        self.build_database_with_covers()

        schema.upgrade_to(self.REVISION)

        assert self.cover_of("Uploaded") == "/covers/3.jpg"

    def test_a_book_with_no_cover_is_untouched(self):
        self.build_database_with_covers()

        schema.upgrade_to(self.REVISION)

        assert self.cover_of("None") is None

    def test_an_uppercase_scheme_is_kept(self):
        """The match is case-insensitive on the scheme, exactly like
        `covers.is_renderable`. The two disagreeing about one row is the whole
        class of bug this release keeps finding."""
        self.build_database_with_covers()

        schema.upgrade_to(self.REVISION)

        assert self.cover_of("ShoutedScheme") is not None

    @pytest.mark.parametrize("title", ["Script", "Data", "SchemeRelative", "Traversal"])
    def test_a_legacy_value_no_image_tag_should_load_is_nulled(self, title):
        """Nothing rewrites these rows, so nothing else would ever refuse them.
        `data:` is still listed in `img-src`, so such a row does not merely
        fail to load: it renders whatever it carries."""
        self.build_database_with_covers()

        schema.upgrade_to(self.REVISION)

        assert self.cover_of(title) is None


class TestCollectionsAndTheIsbnIndexThatSurvivesThem:
    """Revision c2f95a80d417, which rewrites the books table.

    The rewrite is the point of these tests rather than the new column. Batch
    mode rebuilds a SQLite table by reflecting it, and `uq_books_isbn_single_copy`
    is a **partial** unique index: coming back plain, it would forbid a second
    copy of any title on every upgraded database, silently, since nothing else
    in the app would notice.

    `d5c31b7a09fe` had to drop and recreate `uq_loans_one_open_per_book` around
    exactly this step because that reflection was lossy. It is not lossy here on
    alembic 1.19.1 with SQLAlchemy 2.0.52, which is why this migration does no
    such dance, and which is what these tests hold. The suite's schema is the
    migrations', so this revision does run once per worker at session start, and
    it runs against an **empty** `books` table: a partial index coming back
    plain refuses nothing until a second copy of a title is written, so **no
    other test in the suite puts `books` through this migration carrying the
    rows the index exists to permit**, and the dependency bot automerges minor
    and patch releases of both libraries.
    """

    PREVIOUS = "b1e7c94a2d05"
    #: The last revision the partial index lives at: e5d608a3183d drops it with
    #: `books.isbn`, so the two arms that ask it stop there.
    LAST_WITH_THE_INDEX = "b02c2708987e"

    def build_database_with_two_copies(self) -> None:
        """A library holding two paperbacks of one title, before collections.

        Both rows carry the same ISBN and the same `copy_group`, which is the
        state the partial index exists to permit and a plain unique index would
        have refused.
        """
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(
                text("INSERT INTO users (username, password_hash, is_admin) VALUES ('kim','x',TRUE)")
            )
            for _ in range(2):
                connection.execute(
                    text(
                        "INSERT INTO books (title, isbn, copy_group, added_by_user_id) "
                        "VALUES ('Dune', '9780441013593', 'abc123', 1)"
                    )
                )
            connection.commit()

    def test_the_collection_column_arrives(self):
        self.build_database_with_two_copies()

        schema.upgrade_to_head()

        columns = {column["name"] for column in inspect(engine).get_columns("books")}
        assert "collection_id" in columns

    def test_existing_books_are_unfiled_rather_than_given_a_collection(self):
        """No backfill and no invented name: see the migration's docstring."""
        self.build_database_with_two_copies()

        schema.upgrade_to_head()

        with engine.connect() as connection:
            assert (
                connection.execute(
                    text("SELECT COUNT(*) FROM books WHERE collection_id IS NOT NULL")
                ).scalar()
                == 0
            )
            assert connection.execute(text("SELECT COUNT(*) FROM collections")).scalar() == 0

    def test_the_copies_survive_the_table_rewrite(self):
        self.build_database_with_two_copies()

        schema.upgrade_to_head()

        with engine.connect() as connection:
            assert connection.execute(text("SELECT COUNT(*) FROM books")).scalar() == 2

    def test_the_isbn_index_is_still_partial(self):
        """The regression this class exists for. A plain unique index here makes
        a second copy of any title impossible, on every database that upgraded."""
        self.build_database_with_two_copies()

        schema.upgrade_to(self.LAST_WITH_THE_INDEX)

        with engine.connect() as connection:
            # A third item of the instance the two upgraded copies share.
            connection.execute(
                text(
                    "INSERT INTO books (instance_id, isbn, copy_group, added_by_user_id) "
                    "VALUES ((SELECT min(instance_id) FROM books), '9780441013593', 'abc123', 1)"
                )
            )
            connection.commit()
            assert connection.execute(text("SELECT COUNT(*) FROM books")).scalar() == 3

    def test_a_second_uncopied_book_with_one_isbn_is_still_refused(self):
        """The other half, and the reason the index was made partial rather than
        dropped: a re-scan of a book already on the shelf is still a collision."""
        self.build_database_with_two_copies()

        schema.upgrade_to(self.LAST_WITH_THE_INDEX)

        with engine.connect() as connection:
            book_at_head(connection, "Neuromancer", isbn="9780441569595", added_by_user_id=1)
            connection.commit()

        with engine.connect() as connection, pytest.raises(IntegrityError):
            book_at_head(connection, "Neuromancer again", isbn="9780441569595", added_by_user_id=1)

    def test_deleting_a_collection_unfiles_its_books_on_an_upgraded_database(self):
        """`ON DELETE SET NULL` reaches an upgraded database too. The constraint
        is added inside the batch rewrite, which is the step most likely to drop
        it, and `PRAGMA foreign_keys=ON` is what makes it do anything."""
        self.build_database_with_two_copies()

        schema.upgrade_to_head()

        with engine.connect() as connection:
            # Every connection already enforces foreign keys on any other engine.
            if connection.dialect.name == "sqlite":
                connection.execute(text("PRAGMA foreign_keys=ON"))
            # `name_folded` by hand: e7b3d02a5c94 made it NOT NULL, and the
            # `@validates` hook that fills it in only fires through the ORM.
            connection.execute(text("INSERT INTO collections (name, name_folded) VALUES ('Ebooks','ebooks')"))
            connection.execute(text("UPDATE books SET collection_id = 1"))
            connection.execute(text("DELETE FROM collections WHERE id = 1"))
            connection.commit()
            assert connection.execute(text("SELECT COUNT(*) FROM books")).scalar() == 2
            assert (
                connection.execute(
                    text("SELECT COUNT(*) FROM books WHERE collection_id IS NOT NULL")
                ).scalar()
                == 0
            )


class TestWideningTheClassificationNumber:
    """Revision b7d41f0a2c95, which resizes a column rather than adding one.

    SQLite does not enforce a `VARCHAR` length, so nothing here would fail
    without the migration on this engine. What the batch rewrite can still get
    wrong is the table around the column: the unique index that stops
    enrichment depositing a second copy of every heading is rebuilt with it, and
    a rewrite that dropped it would be silent until two identical rows appeared.
    """

    HEADING = "United States -- History -- Civil War, 1861-1865 -- Social aspects -- Juvenile literature"
    PREVIOUS = "e2c74a91b5d8"

    def build_database_with_a_heading(self) -> None:
        """A database one revision back, holding a book and a short heading."""
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(
                text(
                    "INSERT INTO books (title, is_private, added_at, ownership) "
                    "VALUES ('Clean Code', FALSE, CURRENT_TIMESTAMP, 'owned')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO classifications (book_id, scheme, number, label) "
                    "VALUES (1, 'ddc', '005.133', NULL)"
                )
            )
            connection.commit()

    def numbers(self) -> list[str]:
        with engine.connect() as connection:
            return list(connection.execute(text("SELECT number FROM classifications ORDER BY id")).scalars())

    def test_the_column_takes_a_heading_no_call_number_would_reach(self):
        self.build_database_with_a_heading()

        schema.upgrade_to_head()

        with engine.connect() as connection:
            # `sort_key` by hand, because this is raw SQL rather than the ORM:
            # `f1c30ab27d84` made the column NOT NULL and
            # `models._file_the_numbers` is what fills it everywhere else.
            connection.execute(
                text(
                    "INSERT INTO classifications "
                    "(instance_id, scheme, number, label, sort_key) "
                    "VALUES (1, 'lcsh', :number, NULL, :sort_key)"
                ),
                {
                    "number": self.HEADING,
                    "sort_key": _built_in_key("lcsh", self.HEADING),
                },
            )
            connection.commit()
        assert self.HEADING in self.numbers()

    def test_the_heading_already_stored_survives_the_rewrite(self):
        self.build_database_with_a_heading()

        schema.upgrade_to_head()

        assert self.numbers() == ["005.133"]

    def test_the_unique_index_survives_the_rewrite(self):
        """Batch mode rebuilds the table by reflecting it, and losing this index
        would let every re-run of enrichment deposit a second copy of a
        heading."""
        self.build_database_with_a_heading()

        schema.upgrade_to_head()

        with engine.connect() as connection, pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO classifications (instance_id, scheme, number, label) "
                    "VALUES (1, 'ddc', '005.133', NULL)"
                )
            )

    def test_the_downgrade_deletes_a_row_the_narrow_column_could_not_hold(self):
        """A row the schema says cannot exist is worse than a row that is gone:
        narrowing a column with over-long values in it fails outright on a real
        database and keeps them silently on SQLite."""
        from alembic import command

        self.build_database_with_a_heading()
        schema.upgrade_to_head()
        with engine.connect() as connection:
            # `sort_key` by hand, because this is raw SQL rather than the ORM:
            # `f1c30ab27d84` made the column NOT NULL and
            # `models._file_the_numbers` is what fills it everywhere else.
            connection.execute(
                text(
                    "INSERT INTO classifications "
                    "(instance_id, scheme, number, label, sort_key) "
                    "VALUES (1, 'lcsh', :number, NULL, :sort_key)"
                ),
                {
                    "number": self.HEADING,
                    "sort_key": _built_in_key("lcsh", self.HEADING),
                },
            )
            connection.commit()

        command.downgrade(schema._alembic_config(), "e2c74a91b5d8")

        assert self.numbers() == ["005.133"]


class TestFoldingCollectionNamesOutsideAscii:
    """Revision e7b3d02a5c94, which merges rows in a live library.

    Nothing else in this tree deletes somebody's data on an upgrade, so what
    these tests defend is not the new column, it is the merge. The trap is that
    a book missed by the repoint does not fail and does not look wrong: the
    foreign key is off in a migration connection (`PRAGMA foreign_keys` is 0,
    because the `ON` listener lives on `database.engine` and Alembic builds its
    own), so `ON DELETE SET NULL` never fires, the id dangles, and the survivor
    being the lower id means the freed rowid is the one SQLite hands to the
    next collection created. The book then reads as filed under a shelf that
    did not exist when it was filed.
    """

    PREVIOUS = "b7d41f0a2c95"

    @staticmethod
    @contextmanager
    def _with_foreign_keys_off() -> Iterator[Connection]:
        """A connection with `PRAGMA foreign_keys=OFF`, discarded afterwards.

        AUTOCOMMIT because SQLite ignores the pragma inside a transaction, and
        the insert these tests need would then be refused by the very rule they
        are suspending.

        **`invalidate()` is the load bearing half.** `database.py` sets the
        pragmas on the `connect` event, which fires once per *physical*
        connection, not per checkout. A connection handed back to the pool with
        foreign keys off keeps them off for whoever checks it out next, and the
        suite runs `-n 2` with per-test distribution, so whether that next
        caller is `TestSqlitePragmas` is luck. It cost two failures in a full
        run that passed file by file. Invalidating drops the connection instead
        of returning it, so the next checkout is a fresh one the listener
        configures.
        """
        connection = engine.connect().execution_options(isolation_level="AUTOCOMMIT")
        try:
            connection.execute(text("PRAGMA foreign_keys=OFF"))
            yield connection
        finally:
            connection.invalidate()
            connection.close()

    #: Named apart because they are the pair, and because reading `Ästhetik`
    #: twice in an assertion is how a test ends up asserting nothing.
    UPPER = "Ästhetik"
    LOWER = "ästhetik"

    def build_database_with_a_colliding_pair(self) -> None:
        """A library holding both spellings, one book on each, one shelf beside.

        `Fiction` is there to prove the merge is selective: a collection with no
        case variant must come through untouched.

        **`Fiction` is inserted first, and the order is load bearing.** It puts
        the pair on ids 2 and 3, so the merge deletes the **highest** rowid.
        SQLite hands out `max(rowid) + 1`, so only the highest freed id is ever
        reused, and the freed-id test below can observe the reuse it is named
        for only when the loser is that one. With the pair on ids 1 and 2 the
        freed id was 2 while 3 still existed, the next insert took 4, and that
        test passed however the migration behaved.
        """
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(
                text("INSERT INTO users (username, password_hash, is_admin) VALUES ('kim','x',TRUE)")
            )
            for name in ("Fiction", self.UPPER, self.LOWER):
                connection.execute(text("INSERT INTO collections (name) VALUES (:name)"), {"name": name})
            for title, collection_id in (("Other", 1), ("Upper", 2), ("Lower", 3)):
                connection.execute(
                    text(
                        "INSERT INTO books (title, collection_id, added_by_user_id) "
                        "VALUES (:title, :collection_id, 1)"
                    ),
                    {"title": title, "collection_id": collection_id},
                )
            connection.commit()

    def collections(self) -> list[tuple[int, str, str]]:
        with engine.connect() as connection:
            return [
                (row[0], row[1], row[2])
                for row in connection.execute(
                    text("SELECT id, name, name_folded FROM collections ORDER BY id")
                )
            ]

    def names_only(self) -> list[tuple[int, str]]:
        """`collections()` reads `name_folded`, which a refused upgrade has not
        added, so the refusal tests need a query that predates the column."""
        with engine.connect() as connection:
            return [
                (row[0], row[1])
                for row in connection.execute(text("SELECT id, name FROM collections ORDER BY id"))
            ]

    def shelf_of(self, title: str) -> int | None:
        with engine.connect() as connection:
            return connection.execute(
                text(f"{AT_HEAD.format('books.collection_id')} WHERE instances.title = :title"),
                {"title": title},
            ).scalar()

    def dangling_books(self) -> int:
        with engine.connect() as connection:
            return int(
                connection.execute(
                    text(
                        "SELECT COUNT(*) FROM books WHERE collection_id IS NOT NULL "
                        "AND collection_id NOT IN (SELECT id FROM collections)"
                    )
                ).scalar_one()
            )

    def test_the_pair_becomes_one_collection(self):
        self.build_database_with_a_colliding_pair()

        schema.upgrade_to_head()

        assert [name for _id, name, _folded in self.collections()] == ["Fiction", self.UPPER]

    def test_the_lower_id_survives(self):
        """The tie-break, and it is not arbitrary: `_first_wins` in
        `importing.py` and `create_tag` in `routers/books.py` fold the same way
        and keep the same end. Two folding rules disagreeing about the winner
        is the defect `docs/decisions.md` records."""
        self.build_database_with_a_colliding_pair()

        schema.upgrade_to_head()

        assert self.collections()[1][:2] == (2, self.UPPER)

    def test_both_books_end_up_on_the_survivor(self):
        """The assertion the whole revision turns on. An implementation that
        deletes the loser without repointing leaves this book pointing at an id
        that is gone, and nothing raises."""
        self.build_database_with_a_colliding_pair()

        schema.upgrade_to_head()

        assert self.shelf_of("Upper") == 2
        assert self.shelf_of("Lower") == 2

    def test_no_book_points_at_a_collection_that_is_gone(self):
        """The second half of the same defect, and the one the first assertion
        cannot see. A dangling id is not a null: the deleted row is the higher
        rowid, which SQLite gives to the next insert, so the book silently
        joins whatever collection is created next."""
        self.build_database_with_a_colliding_pair()

        schema.upgrade_to_head()

        assert self.dangling_books() == 0

    @pytest.mark.sqlite_only(
        reason="observes SQLite reusing the highest freed rowid, which a sequence never does"
    )
    def test_a_freed_id_is_not_reused_by_a_book_that_should_not_have_it(self):
        """The failure mode above, made visible.

        The merge frees the pair's higher id, which is the highest rowid in the
        table, so the next insert takes it back. A migration that deleted the
        loser without repointing would leave a book on that id, and this
        collection would inherit it. See the note on the fixture: the insertion
        order is what makes the freed id reachable at all.
        """
        self.build_database_with_a_colliding_pair()
        schema.upgrade_to_head()

        with engine.connect() as connection:
            connection.execute(text("INSERT INTO collections (name, name_folded) VALUES ('Later','later')"))
            connection.commit()
            later = connection.execute(text("SELECT id FROM collections WHERE name = 'Later'")).scalar_one()
            # The point of the test: this is the id the merge freed. If it is
            # not, the count below is true for a reason unrelated to the
            # repoint and the test proves nothing.
            assert later == 3
            filed = connection.execute(
                text("SELECT COUNT(*) FROM books WHERE collection_id = :later"),
                {"later": later},
            ).scalar_one()

        assert filed == 0

    def test_a_group_of_more_than_two_merges_in_one_go(self):
        """Reachable, and not obviously so. A pair like "Ästhetik" and
        "ÄSTHETIK" could never coexist, because they differ in ASCII letters
        too and the old index caught that. Two accented letters make four
        spellings that the old index saw as four names and Python folds to one,
        so the repoint has to take a list of losers rather than a single id.
        """
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            for index, name in enumerate(("ÄÖ", "äÖ", "Äö", "äö"), start=1):
                connection.execute(text("INSERT INTO collections (name) VALUES (:name)"), {"name": name})
                connection.execute(
                    text("INSERT INTO books (title, collection_id) VALUES (:title, :collection_id)"),
                    {"title": f"Book {index}", "collection_id": index},
                )
            connection.commit()

        schema.upgrade_to_head()

        assert [name for _id, name, _folded in self.collections()] == ["ÄÖ"]
        assert [self.shelf_of(f"Book {index}") for index in range(1, 5)] == [1, 1, 1, 1]
        assert self.dangling_books() == 0

    def test_a_collection_with_no_variant_is_untouched(self):
        self.build_database_with_a_colliding_pair()

        schema.upgrade_to_head()

        assert self.shelf_of("Other") == 1

    def test_the_fold_is_backfilled(self):
        self.build_database_with_a_colliding_pair()

        schema.upgrade_to_head()

        assert [folded for _id, _name, folded in self.collections()] == [
            "fiction",
            self.LOWER,
        ]

    def test_the_new_index_refuses_a_non_ascii_case_clash(self):
        """The rule is the index rather than the handler's check, which races.
        This is the pair that the old `lower(name)` index allowed."""
        self.build_database_with_a_colliding_pair()
        schema.upgrade_to_head()

        with engine.connect() as connection, pytest.raises(IntegrityError):
            connection.execute(
                text("INSERT INTO collections (name, name_folded) VALUES (:name, :folded)"),
                {"name": "ÄSTHETIK", "folded": self.LOWER},
            )

    def test_the_foreign_key_survives_the_table_rewrite(self):
        """`collections` is rebuilt to make `name_folded` NOT NULL, and it is
        the parent of `books.collection_id`. A rewrite that lost the constraint
        would leave `ON DELETE SET NULL` decorative on every upgraded database,
        which is the same class of regression `d5c31b7a09fe` had to work around
        for a partial index."""
        self.build_database_with_a_colliding_pair()
        schema.upgrade_to_head()

        with engine.connect() as connection:
            # Every connection already enforces foreign keys on any other engine.
            if connection.dialect.name == "sqlite":
                connection.execute(text("PRAGMA foreign_keys=ON"))
            connection.execute(text("DELETE FROM collections WHERE id = 2"))
            connection.commit()

        assert self.shelf_of("Upper") is None
        assert self.shelf_of("Lower") is None

    def test_the_id_index_survives_the_table_rewrite(self):
        self.build_database_with_a_colliding_pair()

        schema.upgrade_to_head()

        names = {index["name"] for index in inspect(engine).get_indexes("collections")}
        assert "ix_collections_id" in names
        assert "uq_collections_name_folded" in names

    @pytest.mark.sqlite_only(reason="builds a dangling reference by switching SQLite's foreign keys off")
    def test_a_book_already_pointing_nowhere_stops_the_upgrade(self):
        """A dangling id cannot be written by the app: the delete route, the
        ORM and `ON DELETE SET NULL` under `PRAGMA foreign_keys=ON` each
        prevent it, which is why this test has to turn the pragma off to build
        one. Arriving with one means the rows were edited by hand, and the
        upgrade reports rather than guessing what they meant."""
        self.build_database_with_a_colliding_pair()
        with self._with_foreign_keys_off() as connection:
            connection.execute(
                text("INSERT INTO books (title, collection_id, added_by_user_id) VALUES ('Nowhere', 9999, 1)")
            )

        with pytest.raises(RuntimeError, match="does not exist"):
            schema.upgrade_to_head()

    @pytest.mark.sqlite_only(reason="builds a dangling reference by switching SQLite's foreign keys off")
    def test_a_refused_upgrade_changes_nothing(self):
        """It has to leave the database exactly as it was found, because a
        failed revision here does not roll back on its own: Alembic's SQLite
        implementation sets `transactional_ddl = False`, so nothing wraps the
        revision, and pysqlite runs DDL outside the transaction it opens for
        DML. That is why both checks run before the first DDL statement.
        """
        self.build_database_with_a_colliding_pair()
        with self._with_foreign_keys_off() as connection:
            connection.execute(
                text("INSERT INTO books (title, collection_id, added_by_user_id) VALUES ('Nowhere', 9999, 1)")
            )

        with pytest.raises(RuntimeError, match="has been stopped and nothing was changed"):
            schema.upgrade_to_head()

        assert current_revision() == self.PREVIOUS
        columns = {column["name"] for column in inspect(engine).get_columns("collections")}
        assert "name_folded" not in columns
        assert [name for _id, name in self.names_only()] == [
            "Fiction",
            self.UPPER,
            self.LOWER,
        ]

    @pytest.mark.sqlite_only(reason="reads the DDL SQLite keeps in sqlite_master")
    def test_the_downgrade_restores_the_old_index_and_cannot_un_merge(self):
        """Schema, not data. The losing rows and the names on them are gone, so
        a downgrade gives back the shape and not the shelves."""
        from alembic import command

        self.build_database_with_a_colliding_pair()
        schema.upgrade_to_head()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            definitions = [
                row[0]
                for row in connection.execute(
                    text("SELECT sql FROM sqlite_master WHERE tbl_name = 'collections' AND sql IS NOT NULL")
                )
            ]
        assert any("lower(name)" in definition for definition in definitions)
        assert not any("name_folded" in definition for definition in definitions)
        assert [name for _id, name in self.names_only()] == ["Fiction", self.UPPER]


class TestCustomFieldsOnABook:
    """Migration `f4a10c92b7d6`, checked as schema rather than as data.

    The suite creates its tables from `Base.metadata`, so nothing else here
    exercises this revision. What is worth pinning is the part of it that is
    not simply "two tables appeared": the uniqueness rule the feature is shaped
    around, and the two CHECKs that are the only thing enforcing a bound on a
    path that never sees a Pydantic model.
    """

    PREVIOUS = "e7b3d02a5c94"

    def _at_head(self) -> None:
        at_head()

    def test_both_tables_arrive(self):
        self._at_head()

        assert {"custom_fields", "custom_field_values"} <= table_names()

    def test_a_book_holds_one_value_per_field(self):
        """The shape of the feature, not an optimisation: without it a second
        row renders twice and no writer knows which one it is updating."""
        self._at_head()

        with engine.connect() as connection:
            connection.execute(text("INSERT INTO custom_fields (name, kind) VALUES ('Calibre', 'url')"))
            book_at_head(connection, "Solaris")
            connection.execute(
                text(
                    "INSERT INTO custom_field_values (book_id, field_id, value) "
                    "VALUES (1, 1, 'https://a.example/1')"
                )
            )
            connection.commit()

            with pytest.raises(IntegrityError):
                connection.execute(
                    text(
                        "INSERT INTO custom_field_values (book_id, field_id, value) "
                        "VALUES (1, 1, 'https://b.example/2')"
                    )
                )

    def test_an_empty_value_is_refused_by_the_database(self):
        """A cleared field is an absent row, and this is what keeps that true
        on the one path with no Pydantic model in front of it: `backup.restore`
        inserts through Core."""
        self._at_head()

        with engine.connect() as connection:
            connection.execute(text("INSERT INTO custom_fields (name, kind) VALUES ('Calibre', 'url')"))
            book_at_head(connection, "Solaris")
            connection.commit()

            with pytest.raises(IntegrityError):
                connection.execute(
                    text("INSERT INTO custom_field_values (book_id, field_id, value) VALUES (1, 1, '')")
                )

    def test_a_value_past_the_bound_is_refused_by_the_database(self):
        """SQLite ignores a VARCHAR width: measured, a Core insert of 50,000
        characters into a `String(500)` stores 50,000. The CHECK is the bound."""
        self._at_head()

        with engine.connect() as connection:
            connection.execute(text("INSERT INTO custom_fields (name, kind) VALUES ('Calibre', 'url')"))
            book_at_head(connection, "Solaris")
            connection.commit()

            with pytest.raises(REFUSED_BY_THE_DATABASE):
                connection.execute(
                    text("INSERT INTO custom_field_values (book_id, field_id, value) VALUES (1, 1, :value)"),
                    {"value": "x" * 501},
                )

    def test_a_kind_nobody_recognises_is_refused_by_the_database(self):
        """The one CHECK here that guards a 500 rather than a bad row.

        `CustomFieldOut.kind` is typed, so a row carrying anything else makes
        Pydantic raise while serialising the library wide definitions route:
        one restored row, and every member's settings page answers 500 for
        good. `backup.restore` inserts through Core and sees no Pydantic model,
        so this is the only place that can refuse it.
        """
        self._at_head()

        with engine.connect() as connection, pytest.raises(IntegrityError):
            connection.execute(text("INSERT INTO custom_fields (name, kind) VALUES ('X', 'link')"))

    def test_two_fields_cannot_share_a_name(self):
        self._at_head()

        with engine.connect() as connection:
            connection.execute(text("INSERT INTO custom_fields (name, kind) VALUES ('Calibre', 'url')"))
            connection.commit()

            with pytest.raises(IntegrityError):
                connection.execute(text("INSERT INTO custom_fields (name, kind) VALUES ('Calibre', 'text')"))

    def test_the_downgrade_drops_both_tables(self):
        """Honest rather than clever: the values live nowhere else, so a
        downgrade destroys them."""
        from alembic import command

        self._at_head()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert not ({"custom_fields", "custom_field_values"} & table_names())


class TestKeyingTheSeededTags:
    """Revision c1f8a7e3d240, which decides which rows are still the seeded ones.

    The rule is one line and the whole feature rests on it: a row is keyed only
    where its name still matches the English seed name exactly. Everything else
    keeps a null key and is shown as typed, which is what stops the upgrade
    putting the curated word back over a name a household chose.
    """

    PREVIOUS = "b8e2f4c7a913"

    def build_database_with_tags(self) -> dict[str, int]:
        """A database one revision back, holding three tags and a tagged book.

        Seeded and untouched, seeded and renamed, and one the library invented.
        Returns the ids by name.
        """
        at_revision(self.PREVIOUS)
        names = {
            "Computing": "genre",
            "Stories": "type",
            "Holiday reads": "custom",
        }
        ids = {}
        with engine.connect() as connection:
            for name, category in names.items():
                connection.execute(
                    text("INSERT INTO tags (name, category) VALUES (:name, :category)"),
                    {"name": name, "category": category},
                )
                ids[name] = int(
                    connection.execute(
                        text("SELECT id FROM tags WHERE name = :name"), {"name": name}
                    ).scalar_one()
                )
            connection.execute(
                text(
                    "INSERT INTO books (title, is_private, added_at, ownership) "
                    "VALUES ('Dune', FALSE, CURRENT_TIMESTAMP, 'owned')"
                )
            )
            book_id = connection.execute(text("SELECT id FROM books")).scalar_one()
            # Tagged with both the keyed row and the renamed one: the second is
            # the case worth pinning, because an upgrade that lost it would
            # take the tag off a book to fix a display problem.
            for tag_id in (ids["Computing"], ids["Stories"]):
                connection.execute(
                    text("INSERT INTO book_tags (book_id, tag_id) VALUES (:b, :t)"),
                    {"b": book_id, "t": tag_id},
                )
            connection.commit()
        return ids

    def keys(self) -> dict[str, str | None]:
        """Every tag's key, by name."""
        with engine.connect() as connection:
            rows = connection.execute(text("SELECT name, key FROM tags")).all()
        return {str(row[0]): row[1] for row in rows}

    def test_a_row_still_carrying_the_seeded_name_is_keyed(self):
        self.build_database_with_tags()

        schema.upgrade_to_head()

        assert self.keys()["Computing"] == "computing"

    def test_a_renamed_row_is_left_unkeyed(self):
        """The decision the ticket turns on: their word, not ours.

        "Stories" is the seeded **Fiction** row after somebody renamed it. It
        matches no seed name, so it gets no key and is an ordinary invented tag
        from here on.
        """
        self.build_database_with_tags()

        schema.upgrade_to_head()

        assert self.keys()["Stories"] is None

    def test_a_tag_the_library_invented_is_left_unkeyed(self):
        self.build_database_with_tags()

        schema.upgrade_to_head()

        assert self.keys()["Holiday reads"] is None

    def test_it_creates_and_deletes_no_row(self):
        """A rename over seeded rows is where a duplicated vocabulary comes
        from, so the count is asserted rather than assumed."""
        self.build_database_with_tags()

        with engine.connect() as connection:
            before = connection.execute(text("SELECT COUNT(*) FROM tags")).scalar_one()

        schema.upgrade_to_head()

        with engine.connect() as connection:
            after = connection.execute(text("SELECT COUNT(*) FROM tags")).scalar_one()
        assert after == before

    def test_a_book_keeps_both_its_tags(self):
        """Including the renamed one, which is the row this migration decides
        to leave alone."""
        ids = self.build_database_with_tags()

        schema.upgrade_to_head()

        with engine.connect() as connection:
            links = connection.execute(text("SELECT tag_id FROM book_tags")).scalars().all()
        assert sorted(links) == sorted([ids["Computing"], ids["Stories"]])

    def test_seeding_afterwards_does_not_duplicate_the_keyed_row(self):
        """The property `95b6a61d6668` exists to protect, restated for the key.

        `seed_tags()` still matches on name, so the keyed row is found and left
        alone. The renamed row is **not** matched, and Fiction is inserted
        beside it: that is the seeded tag coming back, not a duplicate of
        theirs.
        """
        import main

        self.build_database_with_tags()
        schema.upgrade_to_head()

        main.seed_tags()

        keys = self.keys()
        assert keys["Computing"] == "computing"
        assert keys["Stories"] is None
        assert keys["Fiction"] == "fiction"

    def lose_the_name_constraint(self) -> None:
        """Rebuild `tags` without `UNIQUE (name)`, the one thing keeping the
        revision's refusal dead.

        SQLite will not drop a constraint, nor the index behind one, so the
        table is copied out from under it, which is what batch mode does. The
        substitution is asserted to have happened once, so a change to the
        table's shape fails here by name rather than leaving the constraint in
        and the test proving nothing.
        """
        with engine.connect() as connection:
            created = connection.execute(
                text("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'tags'")
            ).scalar_one()
            loose, found = re.subn(r",\s*UNIQUE \(name\)", "", created)
            assert found == 1, created
            connection.execute(text(loose.replace("CREATE TABLE tags", "CREATE TABLE loose", 1)))
            connection.execute(text("INSERT INTO loose SELECT * FROM tags"))
            connection.execute(text("DROP TABLE tags"))
            connection.execute(text("ALTER TABLE loose RENAME TO tags"))
            connection.commit()

    @pytest.mark.sqlite_only(reason="reads the DDL SQLite keeps in sqlite_master")
    def test_two_rows_claiming_one_seeded_key_stop_it_before_anything_changes(self):
        """The check the module docstring expects to be dead, made reachable.

        Only a database that lost the name constraint can hold two rows named
        `Computing`, and that is the database this check exists for. **The
        last two assertions are the point**: the docstring argues the check
        runs before the first DDL statement because SQLite makes the column
        durable at once, and only they see a check moved below it.
        """
        ids = self.build_database_with_tags()
        self.lose_the_name_constraint()
        with engine.connect() as connection:
            connection.execute(text("INSERT INTO tags (name, category) VALUES ('Computing', 'custom')"))
            second = int(
                connection.execute(text("SELECT MAX(id) FROM tags WHERE name = 'Computing'")).scalar_one()
            )
            connection.commit()

        with pytest.raises(
            RuntimeError,
            match=f"tags {ids['Computing']} and {second} both claim the key 'computing'",
        ):
            schema.upgrade_to_head()

        assert "key" not in {column["name"] for column in inspect(engine).get_columns("tags")}
        assert current_revision() == self.PREVIOUS

    def test_two_rows_cannot_share_a_key(self):
        self.build_database_with_tags()
        schema.upgrade_to_head()

        with engine.connect() as connection, pytest.raises(IntegrityError):
            connection.execute(
                text("INSERT INTO tags (name, category, key) VALUES ('Second', 'custom', 'computing')")
            )

    def test_many_rows_may_share_a_null_key(self):
        """Which is the shape every invented tag has, so it is not incidental."""
        self.build_database_with_tags()
        schema.upgrade_to_head()

        with engine.connect() as connection:
            connection.execute(text("INSERT INTO tags (name, category) VALUES ('Beach', 'custom')"))
            connection.execute(text("INSERT INTO tags (name, category) VALUES ('Loft', 'custom')"))
            connection.commit()

        assert self.keys()["Beach"] is None
        assert self.keys()["Loft"] is None

    @pytest.mark.sqlite_only(reason="reads the columns with SQLite's PRAGMA table_info")
    def test_the_downgrade_drops_the_column(self):
        from alembic import command

        self.build_database_with_tags()
        schema.upgrade_to_head()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            columns = {row[1] for row in connection.execute(text("PRAGMA table_info(tags)"))}
        assert "key" not in columns

    def test_a_downgraded_database_upgrades_again(self):
        """The keys are derived, so the round trip has to restore them."""
        from alembic import command

        self.build_database_with_tags()
        schema.upgrade_to_head()
        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        schema.upgrade_to_head()

        assert self.keys()["Computing"] == "computing"


#: Where `_as_the_models_build_it` builds the metadata on a server. Rolled back
#: with the transaction it is created in, so nothing outlives the read.
_MODELS_SCHEMA: Final = "endpaper_models_probe"


def _as_the_models_build_it() -> tuple[dict[str, dict[str, str]], dict[str, tuple[str, str]]]:
    """`create_all` on this server, read back as the chain's tables are read:
    `{table: {column: type}}` and `_installed_checks()`.

    **For a server, which reads back what it was given in its own words.**
    Postgres stores a CHECK as a parse tree and deparses it with casts added,
    `provenance::text <> 'catalogue'::text` for `provenance <> 'catalogue'`,
    and reflects `Float` as `DOUBLE PRECISION` and `DateTime` as `TIMESTAMP`.
    So the metadata's own text never equals what the chain installed there,
    whatever either says. Built by the same server and read by the same
    reflection, the two copies differ only where their declarations do.

    In a schema of its own inside one transaction, rolled back after the read:
    Postgres DDL is transactional, so the suite's tables are never touched.
    """
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text(f"CREATE SCHEMA {_MODELS_SCHEMA}"))
            Base.metadata.create_all(
                connection.execution_options(schema_translate_map={None: _MODELS_SCHEMA})
            )
            inspector = inspect(connection)
            types = {
                table: {
                    column["name"]: str(column["type"])
                    for column in inspector.get_columns(table, schema=_MODELS_SCHEMA)
                }
                for table in inspector.get_table_names(schema=_MODELS_SCHEMA)
            }
            return types, _installed_checks(inspector, _MODELS_SCHEMA)
        finally:
            transaction.rollback()


class TestTheMigrationsAndTheModelsAgree:
    """What the suite builds and what production runs must be one schema.

    **This class exists because the two diverged and nothing could see it.**

    **The suite and a deployment both see the migrations**, for the reason
    `tests/conftest.py::_schema_once` gives. That does not make the two
    declarations one: `models.py` and the revisions are still two files saying
    the same thing, and only a comparison holds them together.

    What survives that correction is this class's whole reason: the two
    declarations are two copies and only a comparison holds them together.
    `author_identifiers.created_at` shipped as `nullable=True`
    in revision `a4c73e0b19d5` against a `Mapped[datetime]` that is NOT NULL,
    and the whole suite was green. It was found by a person reading the two
    files against each other, which is exactly the thing that does not scale.

    Compared per column on the two properties a migration can get wrong while
    still applying cleanly: **nullability** and **type**. Not on server defaults,
    which SQLite reflects as the literal SQL text it was given and which differ
    harmlessly between `func.now()` and `CURRENT_TIMESTAMP`.

    **And per named CHECK, on the expression itself**, which is the property
    that decides what a row is refused for and the one a column comparison
    cannot see at all. Before that arrived the two copies were compared where
    somebody had written a class for the table, `ck_digital_references_bounds`
    here and `ck_loans_one_borrower` in `tests/test_models.py`, or where a token
    scan below picked the constraint up, keyed on `AS BLOB` and on `char(0)`.
    Every enum list in the schema was outside all of them: `test_house_rules.py`
    asks of those only whether each column is bounded on both sides, never
    whether the two lists name the same values.

    **No count of what that left, deliberately.** A coverage figure here would
    be read as current and nothing recomputes it; what the gap was on the day
    this was written is in the commit that closed it.

    **Derived from the metadata and from reflection, so it enumerates nothing**
    and a constraint added to a model is compared the day it exists. What it
    refuses that a behavioural probe does not is any difference at all, on any
    column, with no fixture per table; what a probe refuses and this does not is
    two copies that agree with each other and are both wrong, which is why the
    probes below are not replaced by it.

    **The text comparisons below are not replaced either, and the reason is the
    instrument.** They read the DDL SQLite stored; this reads SQLAlchemy's
    parse of it. Two readings of one artefact are what say a parser that stopped
    recognising a clause is a parser and not a schema change, and no case they
    refuse is accepted here.

    **Still not compared**: indexes, foreign keys, uniqueness and server
    defaults. A revision that builds an index the model does not declare is
    invisible here.
    """

    @staticmethod
    def _reflected() -> dict[str, dict[str, tuple[bool, str]]]:
        """Every table the migrations build, as `{table: {column: (nullable, type)}}`."""
        at_head()
        inspector = inspect(engine)
        return {
            table: {
                column["name"]: (bool(column["nullable"]), str(column["type"]))
                for column in inspector.get_columns(table)
            }
            for table in inspector.get_table_names()
            if table != "alembic_version"
        }

    def test_every_table_has_the_same_columns_in_both(self):
        """**The likelier half of the class, and the first version was blind to
        it.** A forgotten `op.add_column` is a much commoner mistake than a
        forgotten `op.create_table`, and the two property comparisons below
        skip a column the migration never built, because there is nothing to
        compare it against. Driven verbatim against a reflected schema with one
        declared column removed, all three of the original cases passed.

        The `created_at` defect that prompted this class was a **property**
        mismatch, which is the one variant a `continue` cannot hide, so
        validating the guard on it alone made it look sound.

        Symmetric on both axes. A column the migration builds and the model does
        not declare is reported, and so is a **table** in that position: the
        loops walk `Base.metadata.sorted_tables`, so a migrated table nothing
        declares would otherwise be invisible from every direction, and
        `_reflected()` already has the set to compare against.
        """
        migrated = self._reflected()
        wrong: list[str] = []
        if undeclared := sorted(set(migrated) - {table.name for table in Base.metadata.sorted_tables}):
            wrong.append(f"migrated but never declared: {undeclared}")
        for table in Base.metadata.sorted_tables:
            built = migrated.get(table.name)
            if built is None:
                # Reported by `test_the_migrations_build_every_table_the_models_declare`.
                continue
            declared = {column.name for column in table.columns}
            if missing := sorted(declared - set(built)):
                wrong.append(f"{table.name}: declared but never migrated: {missing}")
            if extra := sorted(set(built) - declared):
                wrong.append(f"{table.name}: migrated but never declared: {extra}")

        assert not wrong, "\n".join(wrong)

    def test_every_column_agrees_on_nullability(self):
        """A column absent from one side is `test_every_table_has_the_same_columns_in_both`."""
        migrated = self._reflected()
        wrong: list[str] = []
        for table in Base.metadata.sorted_tables:
            for column in table.columns:
                built = migrated.get(table.name, {}).get(column.name)
                if built is None:
                    continue
                if built[0] != bool(column.nullable):
                    wrong.append(
                        f"{table.name}.{column.name}: migration nullable="
                        f"{built[0]}, model nullable={bool(column.nullable)}"
                    )

        assert not wrong, "\n".join(wrong)

    def test_every_column_agrees_on_type(self):
        """On SQLite against the declared type's own spelling, which is what
        SQLite stores and reflects; on a server against what `create_all`
        builds there (`_as_the_models_build_it` says why)."""
        migrated = self._reflected()
        declared = (
            {
                table.name: {column.name: str(column.type) for column in table.columns}
                for table in Base.metadata.sorted_tables
            }
            if engine.dialect.name == "sqlite"
            else _as_the_models_build_it()[0]
        )
        wrong: list[str] = []
        for table in Base.metadata.sorted_tables:
            for column in table.columns:
                built = migrated.get(table.name, {}).get(column.name)
                if built is None:
                    continue
                model = declared[table.name][column.name]
                if built[1] != model:
                    wrong.append(f"{table.name}.{column.name}: migration {built[1]}, model {model}")

        assert not wrong, "\n".join(wrong)

    def test_the_migrations_build_every_table_the_models_declare(self):
        """A model with no migration is the same defect facing the other way:
        the suite passes and the deployment has no table."""
        migrated = self._reflected()

        missing = {table.name for table in Base.metadata.sorted_tables} - set(migrated)

        assert not missing, f"declared but never migrated: {sorted(missing)}"

    def test_every_check_constraint_is_carried_by_both_copies(self):
        """The names, before the expressions, because the two fail differently.

        A constraint in `models.py` that no revision installs is the declaration
        describing a refusal no deployment makes. One installed that nothing
        declares is `custom_fields.kind` facing the other way: `create_all`
        builds the table without it and `--autogenerate` proposes dropping it.
        `test_house_rules.py` refuses both for an **enum** column; this refuses
        them for every column there is.
        """
        at_head()
        declared = _declared_checks()
        installed = _installed_checks()

        assert not sorted(set(declared) - set(installed)), (
            "models.py declares these and no revision installs them, so the "
            "declaration describes a constraint the deployment does not carry: "
            f"{sorted(set(declared) - set(installed))}"
        )
        assert not sorted(set(installed) - set(declared)), (
            "a revision installs these and models.py declares none of them, so "
            "`create_all` builds the table without them and `--autogenerate` "
            f"proposes dropping them: {sorted(set(installed) - set(declared))}"
        )

    def test_every_check_constraint_agrees_on_its_expression(self):
        """The text, which is the whole of what a CHECK is.

        **An equality, and over the pair rather than over a substring.** The
        containment form two classes below use passes an installed rule that
        appends to the model's, and passed a dropped floor once already:
        `_installed_check` carries that measurement. It also passes a rule
        installed on a different table, which is why the table is compared
        beside the text.

        A revision cannot import a constant, so each of these is a fact stored
        twice on purpose. This is what stands between the copies for all of
        them at once, rather than for the ones somebody wrote a class for.

        **The whitespace normalisation is safe for this schema and not in
        general**: no constraint here holds a string literal with internal
        whitespace, which is the caveat `_declared_constraint` states at its own
        site and this inherits.
        """
        at_head()
        installed = _installed_checks()
        # Postgres deparses a CHECK in its own words, so on a server the
        # model's text is compared as that server deparses it.
        declared = _declared_checks() if engine.dialect.name == "sqlite" else _as_the_models_build_it()[1]

        wrong = [
            f"{name}:\n  model     ({declared[name][0]}): {declared[name][1]}\n"
            f"  installed ({installed[name][0]}): {installed[name][1]}"
            for name in sorted(set(declared) & set(installed))
            if declared[name] != installed[name]
        ]

        assert not wrong, (
            "these are not the constraint any revision installs, so models.py "
            "describes a schema nobody runs:\n" + "\n".join(wrong)
        )

    def test_both_readers_find_a_constraint_to_compare(self):
        """Anti vacuity, and only the case the two rules above cannot cover.

        **One reader going empty is already red**, because the names are
        compared in both directions: an empty `_installed_checks` leaves all 30
        declared names unmatched, and an empty `_declared_checks` leaves all 30
        installed ones. What passes both is the pair going empty together, which
        is one reflection API change away and reads exactly like a clean run.

        **No count, and deliberately not a floor.** A number here would be
        re-read as current and would go stale the first time a constraint is
        legitimately dropped, which is the instrument this tree has already
        recorded going stale in the direction that still passes.
        """
        at_head()

        assert _declared_checks(), "no model in this schema declares a CHECK"
        assert _installed_checks(), "the migrated schema carries no CHECK at all"


#: What a child process reports about the schema it ends up with.
#:
#: **Run as a child and not in this process**, because the thing under test
#: happens at **import** time: a module executing DDL of its own does it once,
#: when the suite's own `conftest` imported the application, and by the time any
#: fixture runs there is nothing left to observe.
#:
#: Written to a file rather than to stdout. `import main` configures logging, and
#: a handler on stdout would put log lines through the same pipe as the report.
#:
#: **The child bounds itself by the CPU it spends and reports where it stood.** Its
#: first lines cap its own CPU seconds, so a spin dies by SIGXCPU, and arm
#: `faulthandler` twice, so that SIGXCPU and the approach of the wall backstop both
#: print every thread's stack to stderr before the child goes. Set in the child
#: rather than in a `preexec_fn`, which runs between fork and exec in a parent
#: holding xdist's threads. The interpreter's own start is counted against the
#: limit but runs before it is set, so it is the only CPU left unbounded, and it
#: is a fraction of a second.
_BOOT_PROBE: Final = """
import faulthandler, json, os, resource, signal, sys
_cpu = int(os.environ["ENDPAPER_PROBE_CPU_SECONDS"])
resource.setrlimit(resource.RLIMIT_CPU, (_cpu, _cpu + 5))
faulthandler.register(signal.SIGXCPU, all_threads=True, chain=True)
faulthandler.dump_traceback_later(float(os.environ["ENDPAPER_PROBE_DUMP_AFTER"]), exit=True)
sys.path.insert(0, os.environ["ENDPAPER_PROBE_BACKEND"])

if sys.argv[1] == "application":
    import main  # noqa: F401  init_db() runs at import, as it does at boot
elif sys.argv[1] == "revisions":
    import schema
    schema.upgrade_to_head()
else:
    # **Not a fall through to the revisions branch**, which is what this was and
    # is the one shape that makes the comparison vacuous: a renamed side would
    # take that branch too, both children would run the same code, and the test
    # would pass having compared a boot with itself.
    raise SystemExit(f"no probe named {sys.argv[1]!r}")

from sqlalchemy import inspect

from database import engine

inspector = inspect(engine)
shape = {
    table: {
        "columns": sorted(column["name"] for column in inspector.get_columns(table)),
        "indexes": sorted(str(index["name"]) for index in inspector.get_indexes(table)),
        "checks": sorted(
            (str(check["name"]), " ".join(str(check["sqltext"]).split()))
            for check in inspector.get_check_constraints(table)
        ),
    }
    for table in sorted(inspector.get_table_names())
}
with open(os.environ["ENDPAPER_PROBE_OUT"], "w") as out:
    json.dump(shape, out)
"""


class TestTheSchemaTheApplicationBootsIsTheRevisions:
    """The premise every comparison between a model and a database rests on.

    **Three arms already state it and a module writing its own DDL is outside
    all three.** `tests/conftest.py::_schema_once` counts tables either side of
    its own `create_all` call, which says what **that call** built and nothing
    about a table built before it. `tests/test_house_rules.py` compares the
    stamp against the script directory's head, which a hand written stamp
    satisfies, and walks the source for a call named `create_all`, which a raw
    `execute` of a `CREATE` is not. Each arm names its own bound; the hole is
    the conjunction's, and it is the one an application acquires by executing
    DDL at import.

    **Asked of the artefact rather than of the source**, which is why it is not
    a fourth scan. A scan for a statement has to enumerate what one looks like,
    a `CREATE TABLE`, an `ALTER`, an `IF NOT EXISTS`, an f-string, and this tree
    has paid for that family repeatedly. Two boots are compared instead: one
    that imports the application the way uvicorn does, and one that runs the
    revisions and nothing else. Anything the application builds beyond migrating
    is a difference, whatever statement built it and whatever module holds it.

    **Both sides are children of this test, on their own SQLite files.** Neither
    touches the ambient database, so the comparison is between two boots rather
    than between a boot and whatever the suite happens to be holding, and it
    does not read a schema that a fixture rebuilt.

    **What it cannot see**, stated because a guard that reads thorough gets
    believed: DDL that leaves no trace in the schema, one issued lazily at
    request time rather than at boot, and a `create_all` or a
    `CREATE TABLE IF NOT EXISTS` that runs **after** the chain and finds every
    table already built. The last is the source arm's, which is why that arm
    covers something this does not and neither replaces the other.
    """

    #: **A child is bounded by the CPU it spends, so a node stall shorter than the
    #: backstop below does not red it and a spin still does.** A child blocked on a
    #: disk spends no CPU, so only `WALL_SECONDS` reads a stall: the
    #: wall clock bound this replaced, 180s, reddened during a node wide write
    #: stall that left the whole job with nothing runnable for over three minutes,
    #: with no hang in the application. The whole test, both children, measured
    #: 4.43s and 6.20s of wall clock on `builder`, which bounds either child's
    #: CPU, so sixty CPU seconds is about ten times the larger.
    CPU_SECONDS: Final = 60

    #: The backstop for a child that waits without spending CPU: a lock, a read
    #: that never returns. Generous, because the stall above has to fit inside it.
    #: The child prints every thread's stack and exits `DUMP_MARGIN` before it, so
    #: a red here says where the child stood.
    WALL_SECONDS: Final = 300
    DUMP_MARGIN: Final = 20

    @staticmethod
    def _booted(how: str, root: Path) -> dict[str, Any]:
        """The schema one boot ends up with, reflected in a child process."""
        directory = root / how
        directory.mkdir()
        report = directory / "shape.json"
        environment = {
            **os.environ,
            "ENDPAPER_PROBE_BACKEND": str(BACKEND),
            "ENDPAPER_PROBE_OUT": str(report),
            "DATA_DIR": str(directory),
            "DATABASE_URL": f"sqlite:///{directory / 'probe.db'}",
            "SQLITE_SYNCHRONOUS": "OFF",
            "SECRET_KEY": "probe-secret-key-at-least-32-characters-long",
            "APP_ENV": "dev",
            "ENABLE_OVERDUE_TICKER": "false",
            # The machine running this may have a real one, and `generate_key`
            # writes. The failing backend is what a container has anyway.
            "PYTHON_KEYRING_BACKEND": "keyring.backends.fail.Keyring",
            "ENDPAPER_PROBE_CPU_SECONDS": str(TestTheSchemaTheApplicationBootsIsTheRevisions.CPU_SECONDS),
            "ENDPAPER_PROBE_DUMP_AFTER": str(
                TestTheSchemaTheApplicationBootsIsTheRevisions.WALL_SECONDS
                - TestTheSchemaTheApplicationBootsIsTheRevisions.DUMP_MARGIN
            ),
        }
        # Both children are SQLite whatever this run is against, so the two
        # shapes are comparable on the engine the image ships with.
        environment.pop("ENDPAPER_TEST_DATABASE_URL", None)

        try:
            finished = subprocess.run(
                [sys.executable, "-c", _BOOT_PROBE, how],
                env=environment,
                capture_output=True,
                text=True,
                timeout=TestTheSchemaTheApplicationBootsIsTheRevisions.WALL_SECONDS,
            )
        except subprocess.TimeoutExpired as expired:
            # Reached only where the child's own dump did not end it first, which is
            # a child that could not even run its watchdog thread.
            # Typed as bytes, and a str under `text=True`.
            raw: object = expired.stderr
            stderr = raw.decode(errors="replace") if isinstance(raw, bytes) else str(raw or "")
            pytest.fail(f"the {how} probe outlived its wall backstop:\n{stderr[-6000:]}")

        assert finished.returncode == 0, (
            f"the {how} probe did not finish, so this rule measured nothing:\n{finished.stderr[-6000:]}"
        )
        return dict(json.loads(report.read_text()))

    # Two children in turn, each backstopped at `WALL_SECONDS`, so the global per
    # test ceiling in `pyproject.toml` would cut the second one short.
    @pytest.mark.timeout(2 * WALL_SECONDS + 60)
    def test_a_boot_builds_nothing_the_revisions_do_not(self, tmp_path: Path):
        """The application's schema against the revisions' own.

        A difference here is a module building part of the schema itself, which
        makes `models.py` and a revision two descriptions of a third thing and
        every comparison between them an agreement about something a deployment
        does not carry.

        **The anti vacuity case is the first assertion rather than its own
        test**, which is the one place in this file that rule is bent and the
        reason is the instrument: two children that reported an empty schema
        would agree perfectly, and asking again costs another boot. `books` is
        named because a schema without it is not this application's, and a count
        is not, for the reason
        `test_both_readers_find_a_constraint_to_compare` gives.
        """
        application = self._booted("application", tmp_path)
        revisions = self._booted("revisions", tmp_path)

        assert "books" in revisions, (
            "the revisions probe reported a schema with no `books` table, so it "
            "reached neither the chain nor anything else this compares"
        )

        assert application.keys() == revisions.keys(), (
            "booting the application and running the revisions do not build the "
            "same tables, so something outside the chain builds part of the "
            f"schema.\n  only the boot: {sorted(set(application) - set(revisions))}"
            f"\n  only the chain: {sorted(set(revisions) - set(application))}"
        )

        differing = [
            f"{table}:\n  boot:  {application[table]}\n  chain: {revisions[table]}"
            for table in sorted(application)
            if application[table] != revisions[table]
        ]

        assert not differing, (
            "booting the application leaves a table in a shape the revisions do "
            "not build:\n" + "\n".join(differing)
        )


class TestTheEnvelopeConstraintOnAMigratedDatabase:
    """Revision `d9c1f47b2a06`, against the schema production runs.

    A batch rebuild on SQLite drops the table and recreates it from what
    SQLAlchemy reflected, so a revision that swaps one CHECK can silently take
    the other with it. `TestTheMigrationsAndTheModelsAgree` compares columns and
    would not see that; `tests/test_credentials.py::TestTheEnvelopeRuleAndIts
    ConstraintAgree` asserts the same refusals against a table it builds from
    `Base.metadata` on a throwaway engine, which is the models' declaration and
    not a database anybody runs. Its docstring says why it goes to that trouble:
    the `db` fixture is the migrations' schema and cannot answer a question
    about the declaration. This is the half a deployment carries.
    """

    @staticmethod
    def _envelope(version: str) -> str:
        """A shape the check admits, for one version, as a SQL literal."""
        return "'" + version + "." + "a" * 40 + ".b.c'"

    @staticmethod
    def _migrated() -> None:
        at_head()

    @staticmethod
    def _insert(source: str, envelope: str) -> str:
        return f"INSERT INTO catalogue_credentials (source, envelope) VALUES ({source}, {envelope})"

    @pytest.mark.parametrize("version", credentials.KNOWN_VERSIONS)
    def test_every_version_this_build_recognises_is_storable(self, version):
        """Derived from the constant, not listed: `v2` is what this build writes
        and the arm that fails on a deployment if the revision is forgotten,
        since the constraint admitted `v1` alone and every write was an
        IntegrityError; `v1` is what an archive taken before the binding
        carries, and refusing it fails a whole restore."""
        self._migrated()

        with engine.connect() as connection:
            connection.execute(text(self._insert("'bne'", self._envelope(version))))
            connection.commit()

        with engine.connect() as connection:
            assert connection.execute(text("SELECT count(*) FROM catalogue_credentials")).scalar() == 1

    def test_a_plaintext_password_is_still_refused(self):
        self._migrated()

        with engine.connect() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(text(self._insert("'bne'", "'hunter2'")))

        assert "ck_catalogue_credentials_envelope" in str(refusal.value)

    def test_the_source_constraint_survived_the_rebuild(self):
        """The half a batch rebuild loses if reflection missed it.

        Both CHECKs are on one table and the revision swaps one of them, so the
        other is only still there because SQLAlchemy read it back out of the
        table's DDL. Nothing else in this suite would notice it gone: the model
        still declares it, and every write in the application comes through a
        validated path.
        """
        self._migrated()

        with engine.connect() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(text(self._insert("'../../books/5?'", self._envelope(credentials.VERSION))))

        assert "ck_catalogue_credentials_source" in str(refusal.value)

    def test_the_upgrade_keeps_a_login_stored_under_the_older_scheme(self):
        """The upgrade path, as a migration rather than as prose.

        **It used to delete this row**, and the owner refused that on
        2026-09-07: a household upgrading may not lose its stored logins. The
        migration widens the constraint and touches no data. Since 2026-11-25
        `credentials.unseal` refuses the row, so it is typed again rather than
        lost to a restore. The revision's docstring carries the argument.

        The asymmetry with the downgrade is deliberate and is stated there: it
        narrows the constraint, so a row the narrowed one cannot hold has to go
        or the whole downgrade fails on the copy.
        """
        from alembic import command

        drop_everything()
        command.upgrade(schema._alembic_config(), "c8b3e5017d4a")
        older = credentials._UNBOUND_VERSION
        with engine.connect() as connection:
            connection.execute(text(self._insert("'bne'", self._envelope(older))))
            connection.commit()

        command.upgrade(schema._alembic_config(), "d9c1f47b2a06")

        with engine.connect() as connection:
            kept = connection.execute(text("SELECT envelope FROM catalogue_credentials")).scalars().all()
        assert len(kept) == 1
        assert kept[0].split(".")[0] == older

    def test_the_downgrade_clears_the_rows_it_narrows_past(self):
        """A `v2` row left in place fails the copy the batch rebuild performs,
        which takes the whole downgrade with it rather than reporting anything.
        A `v1` row must survive: it is what the narrowed constraint still
        admits, and taking it would lose a login the caller did not ask to lose.
        """
        from alembic import command

        self._migrated()
        older = credentials._UNBOUND_VERSION
        with engine.connect() as connection:
            connection.execute(text(self._insert("'bne'", self._envelope(credentials.VERSION))))
            connection.execute(text(self._insert("'dnb'", self._envelope(older))))
            connection.commit()

        command.downgrade(schema._alembic_config(), "c8b3e5017d4a")

        with engine.connect() as connection:
            left = [row[0] for row in connection.execute(text("SELECT source FROM catalogue_credentials"))]

        assert left == ["dnb"]


class TestTheAuthorityIdentifierConstraintsOnAMigratedDatabase:
    """The four CHECKs and the unique index, against the schema production runs.

    `tests/test_models.py` asserts the same refusals against the `db` fixture,
    whose schema is the migrations' as well, so **this is not the other side of
    a pair**: both ask one database. What this adds is that it builds that
    database from nothing inside the test, through every revision in order,
    rather than inheriting what the import at session start left behind.

    `TestTheMigrationsAndTheModelsAgree` compares the two declarations
    structurally. This checks the half a column comparison cannot see: a CHECK
    is not a column property, and a migration that dropped one would still
    match. What holds a CHECK's two copies together for every enum column is
    `tests/test_house_rules.py::TestEveryEnumColumnIsConstrainedOrExemptWith
    AReason`.
    """

    @staticmethod
    def _migrated() -> None:
        at_head()

    @staticmethod
    def _insert(**overrides: object) -> str:
        row = {
            "author_key": "'kane sean p'",
            "scheme": "'gnd'",
            "identifier": "'1042243212'",
            "provenance": "'catalogue'",
            "created_by_user_id": "NULL",
            "asserted_by": "'catalogue'",
        } | dict(overrides)
        return (
            "INSERT INTO author_identifiers "
            f"({', '.join(row)}) VALUES ({', '.join(str(v) for v in row.values())})"
        )

    def test_the_table_exists_at_head(self):
        self._migrated()

        assert "author_identifiers" in table_names()

    def test_a_subject_heading_scheme_is_refused_as_a_persons_identifier(self):
        """`ddc` for the reason its counterpart in `test_models.py` gives: the
        value was `viaf`, then `blbnb`, and both became members. A
        `ClassificationScheme` value cannot, because the two enums exist to keep
        a subject heading and a person apart."""
        self._migrated()

        with engine.connect() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(text(self._insert(scheme="'ddc'")))

        assert "ck_author_identifiers_scheme" in str(refusal.value)

    def test_the_national_scheme_downgrade_clears_the_rows_it_narrows_past(self):
        """Revision c9a5f27b3e41. A row the schema says cannot exist is worse
        than a row that is gone: narrowing a CHECK with rows that violate it
        fails outright on a real database and is accepted on SQLite, so the
        downgrade deletes them first.

        **The four older schemes must survive it**, which is the half a delete
        is easy to get wrong: the revision before this one narrows to `gnd`
        alone, and doing that work here would take rows the caller did not ask
        to lose.
        """
        from alembic import command

        self._migrated()
        with engine.connect() as connection:
            connection.execute(text(self._insert(scheme="'blbnb'", identifier="'000560463'")))
            connection.execute(
                text(
                    self._insert(
                        author_key="'stevenson robert louis'",
                        scheme="'isni'",
                        identifier="'0000000122831567'",
                    )
                )
            )
            connection.commit()

        command.downgrade(schema._alembic_config(), "d5e1b93a7c62")

        with engine.connect() as connection:
            left = [row[0] for row in connection.execute(text("SELECT scheme FROM author_identifiers"))]

        assert left == ["isni"]

    def test_a_provenance_that_is_neither_is_refused(self):
        self._migrated()

        with engine.connect() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(text(self._insert(provenance="'robot'", asserted_by="'member'")))

        assert "ck_author_identifiers_provenance" in str(refusal.value)

    def test_a_machine_assertion_may_not_name_a_person(self):
        self._migrated()

        with engine.connect() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(text(self._insert(created_by_user_id="1")))

        assert "ck_author_identifiers_asserter" in str(refusal.value)

    def test_an_empty_identifier_is_refused(self):
        self._migrated()

        with engine.connect() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(text(self._insert(identifier="''")))

        assert "ck_author_identifiers_bounds" in str(refusal.value)

    def test_one_spelling_may_not_carry_two_values_under_one_scheme(self):
        """The invariant the ÖNB `source` column would have deleted: it is what
        makes "an identifier cannot be retyped" enforceable below the
        application."""
        self._migrated()

        with engine.connect() as connection:
            connection.execute(text(self._insert()))
            connection.commit()
            with pytest.raises(IntegrityError) as refusal:
                connection.execute(text(self._insert(identifier="'9999'")))

        assert duplicated_key(refusal.value) == ("author_identifiers.author_key", "author_identifiers.scheme")

    def test_created_at_is_not_nullable(self):
        """The column that shipped as `nullable=True` against a NOT NULL model
        and that the whole suite was blind to."""
        self._migrated()

        with engine.connect() as connection, pytest.raises(IntegrityError):
            connection.execute(text(self._insert(created_at="NULL")))

    def test_every_scheme_the_enum_offers_is_storable(self):
        """`AuthorityScheme` and `ck_author_identifiers_scheme` cannot separate.

        **The one drift `TestTheMigrationsAndTheModelsAgree` cannot see.** That
        class compares nullability and type per column and takes no view of a
        CHECK, so widening the enum without writing the revision leaves a value
        the application accepts and the deployment rejects, surfacing as an
        `IntegrityError` on somebody's first confirmation rather than as a red
        pipeline. `a4c73e0b19d5` says in prose that "the two have to be read
        against each other by a person"; this is that reading, mechanised for
        one constraint.

        **Driven off the enum rather than a written out list**, so a member
        added tomorrow is covered without anybody remembering this test exists.
        A list here would be the shape `CLAUDE.md` records as failing twice: a
        guard that enumerates something open.

        **Against the migrated database, never the models' declaration.**
        `models._scheme_check` derives its constraint from the same enum this
        test iterates, so asking the declaration whether it admits every member
        is asking the enum about itself. The revision writes its list out, and
        the installed DDL is the only copy that can disagree.

        Attacked rather than read, 2026-08-28. With `'isni'` removed from
        `d5e1b93a7c62._SCHEMES_AFTER` the failing test was this one, named:
        `FAILED tests/test_schema.py::TestTheAuthorityIdentifierConstraintsOn
        AMigratedDatabase::test_every_scheme_the_enum_offers_is_storable`,
        reporting `isni`. With a sixth member added to `AuthorityScheme` and no
        revision written, the same test failed naming that member.
        """
        self._migrated()

        refused: list[str] = []
        for scheme in AuthorityScheme:
            with engine.connect() as connection:
                try:
                    # A distinct key per scheme, so
                    # `uq_author_identifiers_key_scheme` cannot be what refuses
                    # the second row and be read as the CHECK doing it.
                    connection.execute(
                        text(
                            self._insert(
                                author_key=f"'{scheme.value} person'",
                                scheme=f"'{scheme.value}'",
                            )
                        )
                    )
                    connection.commit()
                except IntegrityError as refusal:
                    refused.append(f"{scheme.value}: {refusal}")

        assert not refused, (
            "the migrated ck_author_identifiers_scheme refuses a member "
            "AuthorityScheme offers:\n" + "\n".join(refused)
        )


class TestAnAuthorIdentifierRecordsItsSupplier:
    """Revision bb6650065133: `asserted_by` and `checked_by`, against the
    migrated database, for the reason the class above gives."""

    _insert = staticmethod(TestTheAuthorityIdentifierConstraintsOnAMigratedDatabase._insert)

    #: A row as every writer before the revision stored it: no supplier.
    _UNSUPPLIED = (
        "INSERT INTO author_identifiers (author_key, scheme, identifier, provenance, created_by_user_id)"
        " VALUES ('kane sean p', 'gnd', '1042243212', 'catalogue', NULL)"
    )

    def _refused_by(self, **overrides: object) -> str:
        at_head()
        with engine.connect() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(text(self._insert(**overrides)))
        return str(refusal.value)

    def test_a_row_stored_before_the_revision_reads_unrecorded_and_unchecked(self):
        """The owner's call: never guessed from provenance, even on a
        `catalogue` row that could be."""
        from alembic import command

        drop_everything()
        command.upgrade(schema._alembic_config(), "3091190ff9ad")
        with engine.connect() as connection:
            connection.execute(text(self._UNSUPPLIED))
            connection.commit()

        command.upgrade(schema._alembic_config(), "head")

        with engine.connect() as connection:
            stored = connection.execute(text("SELECT asserted_by, checked_by FROM author_identifiers")).one()
        assert tuple(stored) == ("unrecorded", None)

    def test_a_writer_that_names_no_supplier_is_refused(self):
        """The backfill default is dropped in the same revision, so a new
        writer that forgets fails at the insert rather than storing
        `unrecorded` for a row that could have said."""
        at_head()

        with engine.connect() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(text(self._UNSUPPLIED))

        assert "asserted_by" in str(refusal.value)

    def test_a_supplier_outside_the_enum_is_refused(self):
        assert "ck_author_identifiers_asserted_by" in self._refused_by(
            provenance="'member'", asserted_by="'robot'"
        )

    def test_a_member_is_not_a_checker(self):
        assert "ck_author_identifiers_checked_by" in self._refused_by(checked_by="'member'")

    def test_unrecorded_is_not_a_checker(self):
        assert "ck_author_identifiers_checked_by" in self._refused_by(checked_by="'unrecorded'")

    def test_a_file_does_not_check_its_own_value(self):
        assert "ck_author_identifiers_second_file" in self._refused_by(
            provenance="'member'", asserted_by="'lobid'", checked_by="'lobid'"
        )

    def test_a_catalogue_row_is_supplied_by_nothing_but_the_catalogue(self):
        assert "ck_author_identifiers_supplier" in self._refused_by(asserted_by="'lobid'")

    def test_a_member_row_is_never_supplied_by_the_catalogue(self):
        assert "ck_author_identifiers_supplier" in self._refused_by(provenance="'member'")

    def test_every_supplier_the_enum_offers_is_storable_as_the_asserter(self):
        """Driven off the enum, for the reason
        `test_every_scheme_the_enum_offers_is_storable` gives. Each supplier
        under the provenance `ck_author_identifiers_supplier` pairs it with."""
        at_head()

        refused: list[str] = []
        for supplier in AuthoritySupplier:
            provenance = "catalogue" if supplier is AuthoritySupplier.CATALOGUE else "member"
            with engine.connect() as connection:
                try:
                    connection.execute(
                        text(
                            self._insert(
                                author_key=f"'{supplier.value} person'",
                                provenance=f"'{provenance}'",
                                asserted_by=f"'{supplier.value}'",
                            )
                        )
                    )
                    connection.commit()
                except IntegrityError as refusal:
                    refused.append(f"{supplier.value}: {refusal}")

        assert not refused, "\n".join(refused)

    def test_every_file_the_enum_offers_is_storable_as_the_checker(self):
        """Every supplier but the two that are not files, under a `member`
        asserter so `ck_author_identifiers_second_file` cannot refuse."""
        at_head()

        refused: list[str] = []
        not_files = {AuthoritySupplier.MEMBER, AuthoritySupplier.UNRECORDED}
        for supplier in (member for member in AuthoritySupplier if member not in not_files):
            with engine.connect() as connection:
                try:
                    connection.execute(
                        text(
                            self._insert(
                                author_key=f"'{supplier.value} person'",
                                provenance="'member'",
                                asserted_by="'member'",
                                checked_by=f"'{supplier.value}'",
                            )
                        )
                    )
                    connection.commit()
                except IntegrityError as refusal:
                    refused.append(f"{supplier.value}: {refusal}")

        assert not refused, "\n".join(refused)


class TestAnAddressPerMember:
    """Revision a3f7c1d94e82, which adds `users.email`.

    Nullable and with no fallback written into any row, which is the whole
    promise of it: a library upgrading past this revision must see no behaviour
    change, and a NULL address is what makes the mail sender keep using the
    household mailbox it already used.
    """

    PREVIOUS = "c9a5f27b3e41"

    def build_database_with_a_member(self) -> None:
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(
                text("INSERT INTO users (username, password_hash, is_admin) VALUES ('kim','x',TRUE)")
            )
            connection.commit()

    def test_the_column_arrives(self):
        self.build_database_with_a_member()

        schema.upgrade_to_head()

        columns = {column["name"] for column in inspect(engine).get_columns("users")}
        assert "email" in columns

    def test_it_is_nullable(self):
        """A NOT NULL column here would need a value for every existing row,
        and there is no address that would be right for one."""
        self.build_database_with_a_member()

        schema.upgrade_to_head()

        column = next(item for item in inspect(engine).get_columns("users") if item["name"] == "email")
        assert column["nullable"] is True

    def test_the_column_is_as_wide_as_the_rule_allows(self):
        """The three places that bound an address agree, and nothing else makes
        them.

        `models.User.email` is `String(320)` as a literal, because importing
        `mailer.MAX_ADDRESS` there is an import cycle (`mailer` imports
        `settings_store`, which imports `models`). So the constant claimed to be
        the bound while `grep -rnF MAX_ADDRESS backend/tests/` returned nothing,
        and SQLite enforces no column width, which left three numbers agreeing
        by coincidence. This is the tie: the migrated column, the model, and the
        number the schema and `auth_backends` check against.
        """
        import mailer
        from models import User

        self.build_database_with_a_member()
        schema.upgrade_to_head()

        column = next(item for item in inspect(engine).get_columns("users") if item["name"] == "email")
        # `isinstance` rather than a cast: that the column is a VARCHAR at all
        # is half the claim, and a cast would assert it without checking it.
        migrated = column["type"]
        declared = User.__table__.columns["email"].type
        assert isinstance(migrated, String)
        assert isinstance(declared, String)
        assert migrated.length == mailer.MAX_ADDRESS
        assert declared.length == mailer.MAX_ADDRESS

    def test_the_existing_member_survives_with_no_address(self):
        self.build_database_with_a_member()

        schema.upgrade_to_head()

        with engine.connect() as connection:
            row = connection.execute(text("SELECT username, email FROM users")).one()
        assert row.username == "kim"
        assert row.email is None

    def test_the_downgrade_drops_it(self):
        """Batch mode rebuilds the table to drop a column on SQLite, so this is
        the half of the migration that can silently take the row with it."""
        from alembic import command

        self.build_database_with_a_member()
        schema.upgrade_to_head()

        # Alembic directly: schema.py only ever moves forward, because the app
        # has no reason to downgrade itself at startup.
        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        columns = {column["name"] for column in inspect(engine).get_columns("users")}
        assert "email" not in columns
        with engine.connect() as connection:
            assert connection.execute(text("SELECT COUNT(*) FROM users")).scalar() == 1


@pytest.mark.usefixtures("restore_schema")
class TestTheSeededCatalogueTargetsMatchTheCode:
    """The ten rows the migrations write are the ten constants the code reads.

    **The migration writes literals rather than importing `targets.SEEDED`**,
    which is the rule `c1f8a7e3d240` states: a migration describes the data as it
    was on the day it ran, so a library upgrading in a year does not seed a
    roster that revision never saw. The cost of that rule is that the literal and
    the constant can disagree today, and this is what stops them.

    **So this compares a migrated database's rows against `targets.SEEDED`**,
    and there is no third copy to compare against: `models` describes the table
    and never its contents, and the literals exist nowhere but inside the
    revision, so reading them back out of a database is the only way to see
    them at all.
    """

    @staticmethod
    def _rows() -> dict[str, dict[str, object]]:
        at_head()
        with engine.connect() as connection:
            result = connection.execute(text("SELECT * FROM catalogue_targets"))
            return {row.source: dict(row._mapping) for row in result}

    def test_the_migration_seeds_the_whole_roster_and_nothing_else(self):
        assert set(self._rows()) == {source.value for source in targets.SEEDED}

    def test_every_seeded_row_says_what_the_constant_says(self):
        """Field by field, because a wrong index name is the failure that ships
        plausible MARC for an unrelated book rather than an error."""
        rows = self._rows()
        wrong: list[str] = []
        for source, target in targets.SEEDED.items():
            row = rows[source.value]
            expected: dict[str, object] = {
                "rank": target.rank,
                "transport": target.transport.value,
                "base_url": target.base_url,
                "reader": target.reader.value,
                "answers_lookup": target.answers_lookup,
                "answers_search": target.answers_search,
                "metered": target.metered,
                "needs_key": target.needs_key,
                "sru_version": target.sru_version,
                "query_parameter": target.query_parameter,
                "query_language": (target.query_language.value if target.query_language else None),
                "record_schema": target.record_schema,
                "record_charset": (target.record_charset.value if target.record_charset else None),
                "isbn_index": target.isbn_index,
                "isbn_attribute": target.isbn_attribute,
                "title_index": target.title_index,
                "title_query_shape": (target.title_query_shape.value if target.title_query_shape else None),
                "lookup_records": target.lookup_records,
                "retries_as_isbn10": target.retries_as_isbn10,
                "search_multiplier": target.search_multiplier,
                "search_cap": target.search_cap,
                "refuses_component_parts": target.refuses_component_parts,
                "requires_isbn_claim": target.requires_isbn_claim,
                "reads_author_identifiers": target.reads_author_identifiers,
                "timeout_seconds": target.timeout_seconds,
                "is_seeded": True,
            }
            for field, value in expected.items():
                stored = row[field]
                if isinstance(value, bool):
                    stored = bool(stored)
                if stored != value:
                    wrong.append(f"{source.value}.{field}: {stored!r} not {value!r}")
        assert not wrong, wrong

    def test_the_columns_the_migration_writes_are_every_column_there_is(self):
        """A column added to the model and not to the seed would be silently
        default filled, which is how a row comes to disagree with the code it was
        copied from."""
        row = next(iter(self._rows().values()))
        assert set(row) == {column.name for column in Base.metadata.tables["catalogue_targets"].columns}

    @pytest.mark.parametrize(
        ("column", "value"),
        [
            ("requires_isbn_claim", False),
            # A transport no member is, which `ck_catalogue_targets_transport`
            # refuses; and a Z39.50 transport on an `https` row, and an SRU row
            # at a `z3950://` address, which only the address rule's coupling to
            # the transport refuses now that the transport list holds `z3950`.
            ("transport", "ftp"),
            ("transport", "z3950"),
            ("base_url", "z3950://catalogue.example:210/db"),
            ("record_charset", "latin1"),
            # A charset on an SRU row, which only the charset rule's coupling to
            # the transport refuses: `utf8` is a member.
            ("record_charset", "utf8"),
            ("isbn_index", "num=1 or num"),
            ("title_index", "a b"),
            # **These three discriminate and the four above do not**, which a
            # critic established by mutation rather than by reading: reverting
            # the index constraint to the ten character denylist it replaced
            # leaves `num=1 or num` and `a b` refused, so both fixtures were
            # cases the older version also caught. That is the shape this
            # repository names, a guard whose own test picked the covered case.
            #
            # A tab and a NBSP are CQL token separators the denylist never named,
            # so `dc.title<TAB>and<TAB>dc.title` is a two clause boolean written
            # through the column whose constraint exists to refuse exactly that.
            # Two spellings of the separator class, because one is a spelling and
            # two are a class.
            ("title_index", "dc.title\tand\tdc.title"),
            ("title_index", "dc.title\xa0and"),
            # `ck_catalogue_targets_use_attribute` had no SQL fixture at all:
            # `test_targets.py` covers this value, but only through
            # `__post_init__`, which is the arm a Core insert skips. Deleting the
            # constraint failed nothing.
            # On another engine the integer column refuses the text itself, so
            # the constraint this case drives exists for SQLite's typing alone.
            pytest.param(
                "isbn_attribute",
                "7 @and @attr 1=4 anything",
                marks=pytest.mark.sqlite_only(
                    reason="stores text in an INTEGER column, which only SQLite allows"
                ),
            ),
        ],
    )
    def test_a_restore_cannot_write_a_row_the_dataclass_would_refuse(self, column, value):
        """`backup.restore` writes through Core, where no validator and no
        `__post_init__` fires, so these are CHECK constraints or they are
        nothing. The ÖNB row is the subject because a mistyped index there
        answers HTTP 200 with the whole catalogue rather than with an error.
        """
        self._rows()
        with engine.connect() as connection, pytest.raises(IntegrityError):
            connection.execute(
                text(
                    # The interpolation is a column name chosen by this loop, never a request value.
                    f"UPDATE catalogue_targets SET {column} = :value WHERE source = 'oenb'"
                ),
                {"value": value},
            )

    def test_a_restore_cannot_write_a_z3950_row_with_no_charset(self):
        """The other half of the charset's coupling: a Z39.50 row names one.

        Two columns at once, so it is not a case of the arm above. The address
        moves with the transport so that only the charset rule is left to refuse.
        """
        self._rows()
        with engine.connect() as connection, pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "UPDATE catalogue_targets SET transport = 'z3950', "
                    "base_url = 'z3950://catalogue.example:210/db' WHERE source = 'oenb'"
                )
            )

    def test_the_same_row_naming_its_charset_is_written(self):
        """The control for the arm above, so its refusal is the charset rule's."""
        self._rows()
        with engine.connect() as connection:
            connection.execute(
                text(
                    "UPDATE catalogue_targets SET transport = 'z3950', record_charset = 'utf8', "
                    "base_url = 'z3950://catalogue.example:210/db' WHERE source = 'oenb'"
                )
            )
            connection.commit()

    def test_the_dnb_may_waive_the_isbn_claim_and_only_the_dnb(self):
        """The other half of the diagonal above: the constraint states one
        measured exception rather than refusing the column outright."""
        self._rows()
        with engine.connect() as connection:
            connection.execute(
                text("UPDATE catalogue_targets SET requires_isbn_claim = FALSE WHERE source = 'dnb'")
            )
            connection.commit()


class TestEachCatalogueCarriesItsOwnBound:
    """Revision `e59cee46d754`: the seeded bounds, and the rule a restored row meets.

    The class is in the pipeline's Postgres selection, because it is the one
    test that upgrades this revision over existing rows on that engine."""

    PREVIOUS = "8a7989a3fab0"
    REVISION = "e59cee46d754"

    @staticmethod
    def _bound(source: str) -> object:
        with engine.connect() as connection:
            return connection.execute(
                text("SELECT timeout_seconds FROM catalogue_targets WHERE source = :source"),
                {"source": source},
            ).scalar()

    @pytest.mark.parametrize("seconds", [0.0, -1.0, 10.5])
    def test_a_restore_cannot_write_a_bound_the_dataclass_would_refuse(self, seconds: float) -> None:
        at_head()
        with engine.connect() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(
                text("UPDATE catalogue_targets SET timeout_seconds = :seconds WHERE source = 'oenb'"),
                {"seconds": seconds},
            )

        assert "ck_catalogue_targets_timeout" in str(refusal.value)

    @pytest.mark.parametrize("seconds", [10.0, None])
    def test_the_ceiling_and_no_bound_are_written(self, seconds: float | None) -> None:
        """The control for the arm above, so a rule refusing every value fails here."""
        at_head()
        with engine.connect() as connection:
            connection.execute(
                text("UPDATE catalogue_targets SET timeout_seconds = :seconds WHERE source = 'oenb'"),
                {"seconds": seconds},
            )
            connection.commit()

        assert self._bound("oenb") == seconds

    def test_the_upgrade_clears_a_bound_out_of_range_rather_than_failing_on_it(self) -> None:
        """A hand edited archive restored before this revision does not stop the upgrade.

        The DNB because its seed is NULL, so what it ends with is the clear's
        work and not a seed written over it. Without the clear, adding the rule
        refuses the row on both engines and the boot fails.
        """
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(
                text("UPDATE catalogue_targets SET timeout_seconds = 30.0 WHERE source = 'dnb'")
            )
            connection.commit()

        schema.upgrade_to(self.REVISION)

        assert self._bound("dnb") is None

    def test_the_upgrade_writes_the_seed_over_whatever_a_row_held(self) -> None:
        """By source alone, so a restored row and the constant agree before the first boot."""
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(
                text("UPDATE catalogue_targets SET timeout_seconds = 9.0 WHERE source = 'loc'")
            )
            connection.commit()

        schema.upgrade_to(self.REVISION)

        seeded = targets.SEEDED[CatalogueSource.LOC].timeout_seconds
        assert seeded != 9.0
        assert self._bound("loc") == seeded

    def test_the_downgrade_clears_every_bound_and_drops_the_rule(self) -> None:
        from alembic import command

        at_revision(self.REVISION)
        command.downgrade(schema._alembic_config(), self.PREVIOUS)
        with engine.connect() as connection:
            bounds = connection.execute(text("SELECT timeout_seconds FROM catalogue_targets")).scalars().all()
            connection.execute(
                text("UPDATE catalogue_targets SET timeout_seconds = 30.0 WHERE source = 'oenb'")
            )
            connection.commit()

        assert set(bounds) == {None}
        assert self._bound("oenb") == 30.0


class TestAPublishedCatalogueKeepsItsSruServer:
    """Revision `f73ebc9f0436`: a deployment publishing its catalogue before the
    SRU switch existed keeps answering on `/sru`; any other stays at the default.

    The class is in the pipeline's Postgres selection, because it is the one
    test that upgrades this revision over existing rows on that engine."""

    PREVIOUS = "e59cee46d754"
    REVISION = "f73ebc9f0436"

    @staticmethod
    def _write(rows: dict[str, str]) -> None:
        with engine.connect() as connection:
            for key, value in rows.items():
                connection.execute(
                    text("INSERT INTO settings (key, value) VALUES (:key, :value)"),
                    {"key": key, "value": value},
                )
            connection.commit()

    @staticmethod
    def _switch() -> object:
        with engine.connect() as connection:
            return connection.execute(
                text("SELECT value FROM settings WHERE key = 'sru_server_enabled'")
            ).scalar()

    def _upgrade_over(self, rows: dict[str, str]) -> None:
        at_revision(self.PREVIOUS)
        self._write(rows)
        schema.upgrade_to(self.REVISION)

    @pytest.mark.parametrize("truthy", ["true", "1", " Yes\n", "ON"])
    def test_a_published_deployment_upgrading_still_answers_on_sru(self, client, truthy: str) -> None:
        """Every spelling `settings_store` reads as true, so a row stored as `1`
        reads published here as it does in the app."""
        self._upgrade_over({"library_mode": truthy, "public_catalogue_enabled": truthy})

        assert client.get(SRU_PREFIX).status_code == 200

    @pytest.mark.parametrize(
        "rows",
        [
            {},
            {"library_mode": "true", "public_catalogue_enabled": "false"},
            {"library_mode": "false", "public_catalogue_enabled": "true"},
            {"public_catalogue_enabled": "true"},
            {"library_mode": "true", "public_catalogue_enabled": "maybe"},
        ],
        ids=["nothing", "unpublished", "library-mode-off", "library-mode-default", "not-a-truthy-value"],
    )
    def test_an_unpublished_deployment_upgrading_gets_no_switch(self, rows: dict[str, str]) -> None:
        self._upgrade_over(rows)

        assert self._switch() is None

    def test_a_fresh_install_that_publishes_serves_no_sru(self, client) -> None:
        at_head()
        self._write({"library_mode": "true", "public_catalogue_enabled": "true"})

        assert client.get(SRU_PREFIX).status_code == 404

    def test_a_row_an_admin_already_wrote_is_untouched(self, client) -> None:
        self._upgrade_over(
            {"library_mode": "true", "public_catalogue_enabled": "true", "sru_server_enabled": "false"}
        )

        assert self._switch() == "false"
        assert client.get(SRU_PREFIX).status_code == 404

    def test_the_downgrade_removes_the_written_row_and_keeps_an_admins_off(self) -> None:
        from alembic import command

        self._upgrade_over({"library_mode": "true", "public_catalogue_enabled": "true"})
        command.downgrade(schema._alembic_config(), self.PREVIOUS)
        removed = self._switch()
        self._write({"sru_server_enabled": "false"})
        schema.upgrade_to(self.REVISION)
        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert removed is None
        assert self._switch() == "false"

    def test_the_revision_reads_true_as_the_settings_store_does_at_head(self) -> None:
        assert keeps_its_sru_server._TRUE_VALUES == settings_store._TRUE_VALUES


class TestAHarvestedRecordHasADatestamp:
    """Revision `205abd150aeb`: every existing Book gets the one datestamp of the
    upgrade, never its `added_at`, and the OAI-PMH switch is written by nobody, so a
    published deployment upgrading serves no OAI-PMH until an admin says so.

    In the pipeline's Postgres selection: the one test that upgrades this
    revision over existing rows on that engine."""

    PREVIOUS = "f73ebc9f0436"
    REVISION = "205abd150aeb"

    def test_no_existing_book_is_stamped_with_when_it_was_added(self) -> None:
        """`added_at` is withheld from the public catalogue, and a header would
        publish it."""
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            for title, added in (("Solaris", "2003-04-05 06:07:08"), ("Ubik", "1999-09-09 09:09:09")):
                connection.execute(
                    text("INSERT INTO books (title, added_at) VALUES (:title, :added)"),
                    {"title": title, "added": added},
                )
            connection.commit()
        schema.upgrade_to(self.REVISION)
        with engine.connect() as connection:
            stamped = {
                str(value) for value in connection.execute(text("SELECT oai_datestamp FROM books")).scalars()
            }

        assert len(stamped) == 1
        assert not any(value.startswith(("2003-04-05", "1999-09-09")) for value in stamped)

    def test_a_published_deployment_upgrading_serves_no_oai(self, client) -> None:
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            for key in ("library_mode", "public_catalogue_enabled"):
                connection.execute(
                    text("INSERT INTO settings (key, value) VALUES (:key, 'true')"), {"key": key}
                )
            connection.commit()
        schema.upgrade_to(self.REVISION)

        assert client.get(f"{OAI_PREFIX}?verb=Identify").status_code == 404

    def test_the_downgrade_removes_the_column_and_the_table(self) -> None:
        from alembic import command

        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        command.downgrade(schema._alembic_config(), self.PREVIOUS)
        inspector = inspect(engine)

        assert "oai_datestamp" not in {column["name"] for column in inspector.get_columns("books")}
        assert "oai_tombstones" not in inspector.get_table_names()


class TestClassificationSchemesBecomeRows:
    """Revision 8cfb39d1d900, which adds `classification_schemes` and points
    `classifications.scheme` at it."""

    PREVIOUS = "205abd150aeb"
    REVISION = "8cfb39d1d900"

    def test_the_seeded_rows_are_the_built_in_table(self) -> None:
        """The revision's frozen copy against `classification_schemes.BUILT_IN`."""
        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        with engine.connect() as connection:
            seeded = set(connection.execute(text("SELECT code, name, filing FROM classification_schemes")))

        assert seeded == {
            (row["code"], row["name"], row["filing"]) for row in classification_schemes.seed_rows()
        }

    def test_a_code_already_stored_gets_a_row_of_its_own(self) -> None:
        """Without it the foreign key would refuse the upgrade over a heading
        `backup.restore` let in."""
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(text("INSERT INTO books (title) VALUES ('Docker')"))
            connection.execute(
                text(
                    "INSERT INTO classifications (book_id, scheme, number, sort_key) "
                    "VALUES (1, 'udc', '004', '004')"
                )
            )
            connection.commit()
        schema.upgrade_to(self.REVISION)
        with engine.connect() as connection:
            row = connection.execute(
                text("SELECT name, filing FROM classification_schemes WHERE code = 'udc'")
            ).one()

        assert tuple(row) == ("udc", "generic")


class TestAPatronIsAThirdKindOfBorrower:
    """Revision f009f139047c, which adds `patrons` and rewrites `ck_loans_one_borrower`."""

    PREVIOUS = "c2015421927e"
    REVISION = "f009f139047c"

    _COLUMNS = (
        "id, book_id, loaned_to_user_id, loaned_to_name, loaned_by_user_id, "
        "loaned_at, returned_at, due_at, notified_at"
    )

    def _with_two_loans(self) -> None:
        """A returned loan to a member and an open one to a typed name, every date set."""
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(
                text("INSERT INTO users (username, password_hash, is_admin) VALUES ('kim', 'x', TRUE)")
            )
            connection.execute(text("INSERT INTO books (title) VALUES ('Dune'), ('Emma')"))
            connection.execute(
                text(
                    "INSERT INTO loans (book_id, loaned_to_user_id, loaned_by_user_id, loaned_at, "
                    "returned_at, due_at, notified_at) VALUES (1, 1, 1, '2026-01-02 03:04:05', "
                    "'2026-02-03 04:05:06', '2026-01-30 00:00:00', '2026-01-31 08:00:00')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO loans (book_id, loaned_to_name, loaned_by_user_id, loaned_at, due_at) "
                    "VALUES (2, 'the neighbour', 1, '2026-03-04 05:06:07', '2026-04-01 00:00:00')"
                )
            )
            connection.commit()

    def _loans(self) -> list[tuple]:
        with engine.connect() as connection:
            return [
                tuple(row)
                for row in connection.execute(text(f"SELECT {self._COLUMNS} FROM loans ORDER BY id"))
            ]

    def test_existing_loans_survive_unchanged(self) -> None:
        self._with_two_loans()
        before = self._loans()

        schema.upgrade_to(self.REVISION)

        assert self._loans() == before
        with engine.connect() as connection:
            added = connection.execute(
                text("SELECT loaned_to_patron_id, borrower_anonymised_at FROM loans")
            ).all()
        assert [tuple(row) for row in added] == [(None, None), (None, None)]

    def test_the_downgrade_drops_the_loans_it_cannot_represent(self) -> None:
        from alembic import command

        self._with_two_loans()
        schema.upgrade_to(self.REVISION)
        with engine.connect() as connection:
            connection.execute(text("INSERT INTO patrons (card_number, name) VALUES ('C1', 'Pat')"))
            connection.execute(text("UPDATE loans SET returned_at = '2026-03-05 00:00:00' WHERE id = 2"))
            connection.execute(
                text(
                    "INSERT INTO loans (book_id, loaned_to_patron_id, loaned_by_user_id, loaned_at) "
                    "VALUES (2, 1, 1, '2026-04-04 00:00:00')"
                )
            )
            connection.commit()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            remaining = connection.execute(text("SELECT id FROM loans ORDER BY id")).scalars().all()
        assert remaining == [1, 2]


class TestAHarvestedBookIsNobodysAndPublic:
    """Revision 4121a6f9c8d7, which adds `harvests` and `books.harvest_id` under
    `ck_books_harvested_is_nobodys_and_public`.

    Engine neutral, so the gate runs it under `backend-pg` as well: the CHECK
    is one spelling, and these arms are where it is seen holding on each engine.
    """

    PREVIOUS = "f009f139047c"
    REVISION = "4121a6f9c8d7"

    _COLUMNS = "id, title, added_by_user_id, is_private"

    def _with_three_books(self) -> None:
        """A member's private Book, a member's public one and an ownerless one."""
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(
                text("INSERT INTO users (username, password_hash, is_admin) VALUES ('kim', 'x', TRUE)")
            )
            connection.execute(
                text(
                    "INSERT INTO books (title, added_by_user_id, is_private) VALUES "
                    "('Dune', 1, TRUE), ('Emma', 1, FALSE), ('Kim', NULL, FALSE)"
                )
            )
            connection.commit()

    def _books(self) -> list[tuple]:
        with engine.connect() as connection:
            return [
                tuple(row)
                for row in connection.execute(text(f"SELECT {self._COLUMNS} FROM books ORDER BY id"))
            ]

    def _a_harvest(self) -> None:
        with engine.connect() as connection:
            connection.execute(
                text(
                    "INSERT INTO harvests (base_url, metadata_prefix) "
                    "VALUES ('http://10.0.0.10/oai', 'marc21')"
                )
            )
            connection.commit()

    def _insert_harvested(self, owner: str, private: str) -> None:
        with engine.connect() as connection:
            connection.execute(
                text(
                    "INSERT INTO books (title, added_by_user_id, is_private, harvest_id) "
                    f"VALUES ('Harvested', {owner}, {private}, 1)"
                )
            )
            connection.commit()

    def test_existing_books_survive_unchanged(self) -> None:
        self._with_three_books()
        before = self._books()

        schema.upgrade_to(self.REVISION)

        assert self._books() == before
        with engine.connect() as connection:
            added = connection.execute(text("SELECT harvest_id FROM books")).scalars().all()
        assert added == [None, None, None]

    def test_an_ownerless_public_book_may_name_its_harvest(self) -> None:
        """The anti vacuity arm: the refusals below are the CHECK, not a
        harvested row being refused whatever it holds."""
        self._with_three_books()
        schema.upgrade_to(self.REVISION)
        self._a_harvest()

        self._insert_harvested("NULL", "FALSE")

        with engine.connect() as connection:
            harvested = connection.execute(text("SELECT harvest_id FROM books WHERE id = 4")).scalar_one()
        assert harvested == 1

    @pytest.mark.parametrize(
        ("owner", "private"),
        [("NULL", "TRUE"), ("1", "FALSE"), ("1", "TRUE")],
        ids=["private", "owned", "owned-and-private"],
    )
    def test_the_check_refuses_a_harvested_book_with_an_owner_or_privacy(self, owner, private) -> None:
        self._with_three_books()
        schema.upgrade_to(self.REVISION)
        self._a_harvest()

        with pytest.raises(IntegrityError, match=r"ck_books_harvested_is_nobodys_and_public"):
            self._insert_harvested(owner, private)

    def test_the_downgrade_keeps_a_harvested_book_as_an_ownerless_public_one(self) -> None:
        from alembic import command

        self._with_three_books()
        schema.upgrade_to(self.REVISION)
        self._a_harvest()
        self._insert_harvested("NULL", "FALSE")

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert self._books()[-1] == (4, "Harvested", None, False)
        tables = inspect(engine).get_table_names()
        assert "harvests" not in tables
        assert "harvest_id" not in {column["name"] for column in inspect(engine).get_columns("books")}


class TestAHarvestedBookKeepsItsRecordIdentifier:
    """Revision 6dac941f868b, which adds `books.harvested_identifier`.

    Engine neutral, so the gate runs it under `backend-pg` as well.
    """

    PREVIOUS = "4121a6f9c8d7"
    REVISION = "6dac941f868b"

    def _with_a_harvested_book(self) -> None:
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(
                text(
                    "INSERT INTO harvests (base_url, metadata_prefix) "
                    "VALUES ('http://10.0.0.10/oai', 'marc21')"
                )
            )
            connection.execute(
                text("INSERT INTO books (title, is_private, harvest_id) VALUES ('Kim', FALSE, 1)")
            )
            connection.commit()

    def _rows(self) -> list[tuple]:
        with engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text("SELECT id, title, harvest_id FROM books"))]

    def test_an_existing_book_survives_with_no_identifier(self) -> None:
        self._with_a_harvested_book()
        before = self._rows()

        schema.upgrade_to(self.REVISION)

        assert self._rows() == before
        with engine.connect() as connection:
            kept = connection.execute(text("SELECT harvested_identifier FROM books")).scalars().all()
        assert kept == [None]
        assert "ix_books_harvested_identifier" in {
            index["name"] for index in inspect(engine).get_indexes("books")
        }

    def test_the_downgrade_drops_the_identifier_and_keeps_the_book(self) -> None:
        from alembic import command

        self._with_a_harvested_book()
        schema.upgrade_to(self.REVISION)
        with engine.connect() as connection:
            connection.execute(text("UPDATE books SET harvested_identifier = 'oai:x:1'"))
            connection.commit()
        before = self._rows()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert self._rows() == before
        assert "harvested_identifier" not in {
            column["name"] for column in inspect(engine).get_columns("books")
        }


class TestTheStoredShelfKey:
    """Revision f1c30ab27d84, which adds `classifications.sort_key` and fills it.

    Two things can go wrong and only one of them is loud. The loud one is the
    NOT NULL: a row the backfill missed fails the rebuild. The quiet one is a
    key that is filled in **wrongly**, because the revision carries its own copy
    of the filing rule rather than importing `filing`, which is the rule
    `a4c73e0b19d5`, `c9a5f27b3e41`, `c1f8a7e3d240` and `b7d4e6f01a95` each state:
    a migration describes the data as it was on the day it ran.

    The cost of that rule is a second statement of one rule, and this is what
    holds the two together today, exactly as
    `TestTheSeededCatalogueTargetsMatchTheCode` does for the seeded roster. The
    corpus is `tests/test_filing.py::CORPUS`, which reaches all twelve class
    shapes twice over: a shape it did not reach would be a shape the copy could
    get wrong in silence.
    """

    PREVIOUS = "b7d4e6f01a95"

    #: Numbers whose keys differ from the numbers, so a backfill that copied the
    #: number across would fail rather than pass. `BF75` pads to `BF 0075...`
    #: and `005.13/3` loses the segmentation prime.
    FILED = [
        ("lcc", "BF75"),
        ("lcc", "BF575.S75 E64 2022"),
        ("ddc", "005.13/3"),
        ("gnd", "4026894-9"),
    ]

    def build_database_one_revision_back(self) -> None:
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(
                text(
                    "INSERT INTO books (title, is_private, added_at, ownership) "
                    "VALUES ('Clean Code', FALSE, CURRENT_TIMESTAMP, 'owned')"
                )
            )
            for scheme, number in self.FILED:
                connection.execute(
                    text(
                        "INSERT INTO classifications (book_id, scheme, number, label) "
                        "VALUES (1, :scheme, :number, NULL)"
                    ),
                    {"scheme": scheme, "number": number},
                )
            connection.commit()

    @staticmethod
    def stored() -> list[tuple[str, str, str]]:
        with engine.connect() as connection:
            return [
                (row.scheme, row.number, row.sort_key)
                for row in connection.execute(
                    text("SELECT scheme, number, sort_key FROM classifications ORDER BY id")
                )
            ]

    def test_a_row_written_before_the_column_existed_is_backfilled(self):
        """Not left null. A null files last under `nullslast`, so the book would
        stand at the end of every shelf order with nothing to see."""
        self.build_database_one_revision_back()

        schema.upgrade_to_head()

        assert self.stored() == [
            (scheme, number, _built_in_key(scheme, number)) for scheme, number in self.FILED
        ]

    def test_the_column_refuses_a_row_with_no_key(self):
        """The rebuild's whole point. Without NOT NULL a writer that skipped the
        derivation would store a null and nothing would say so."""
        self.build_database_one_revision_back()
        schema.upgrade_to_head()

        with engine.connect() as connection, pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO classifications (instance_id, scheme, number, label) "
                    "VALUES (1, 'lcc', 'QA76', NULL)"
                )
            )

    def test_the_unique_index_survives_the_rewrite(self):
        """Batch mode rebuilds the table by reflecting it, and losing this index
        would let every re-run of enrichment deposit a second copy of a
        heading. `b7d41f0a2c95` pins the same property for its own rewrite."""
        self.build_database_one_revision_back()
        schema.upgrade_to_head()

        with engine.connect() as connection, pytest.raises(IntegrityError):
            connection.execute(
                text(
                    "INSERT INTO classifications "
                    "(instance_id, scheme, number, label, sort_key) "
                    "VALUES (1, 'lcc', 'BF75', NULL, 'x')"
                )
            )

    def test_the_downgrade_takes_the_column_away_and_keeps_the_rows(self):
        """Nothing is lost by dropping it: every value in it is derived from the
        two columns beside it."""
        from alembic import command

        self.build_database_one_revision_back()
        schema.upgrade_to_head()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            numbers = list(
                connection.execute(text("SELECT number FROM classifications ORDER BY id")).scalars()
            )
            columns = {column["name"] for column in inspect(engine).get_columns("classifications")}
        assert numbers == [number for _scheme, number in self.FILED]
        assert "sort_key" not in columns

    @pytest.mark.parametrize("scheme", [scheme.value for scheme in ClassificationScheme])
    def test_the_revisions_copy_of_the_rule_says_what_filing_says(self, scheme):
        """Over the corpus, which is where the copy can go wrong quietly.

        Parametrised over the enum rather than over the three schemes the copy
        names, so a fifth scheme is compared on the day it is added: the copy
        answers a scheme it does not name with the generic key, and this is what
        would notice if that stopped being right.
        """
        mismatches = [
            (number, revision._sort_key(scheme, number), _built_in_key(scheme, number))
            for number in CORPUS
            if revision._sort_key(scheme, number) != _built_in_key(scheme, number)
        ]

        assert mismatches == []

    def test_the_copy_and_the_rule_agree_on_a_generated_corpus(self):
        """So the hand written list cannot be the only evidence.

        Drawn from an alphabet of the characters that decide a branch: letters
        in both cases, digits, the point, the space and the segmentation prime.
        400 values, seeded, against the Library of Congress rule, which is the
        only one of the three with any branching to get wrong.
        """
        generator = random.Random(137)
        alphabet = "AZaz09. /"
        values = [
            "".join(generator.choice(alphabet) for _ in range(generator.randint(0, 14))) for _ in range(400)
        ]

        mismatches = [
            value for value in values if revision._sort_key("lcc", value) != _built_in_key("lcc", value)
        ]

        assert mismatches == []


class TestAnLcshHeadingDropsItsClosingFullStop:
    """Revision c2015421927e, which rewrites every stored LCSH number into
    `Subfields.heading_label`'s form and merges the twins that makes."""

    PREVIOUS = "ae3dd7d65835"
    REVISION = "c2015421927e"
    STAMPED = datetime(2001, 2, 3, 4, 5, 6)

    @staticmethod
    def _store(*rows: tuple[int, str, str, str | None, str | None]) -> None:
        """Two books stamped `STAMPED`, then each `(book_id, scheme, number,
        label, kind)` in order."""
        at_revision(TestAnLcshHeadingDropsItsClosingFullStop.PREVIOUS)
        with engine.connect() as connection:
            for title in ("Docker", "Stoner"):
                connection.execute(
                    text(
                        "INSERT INTO books (title, is_private, added_at, ownership, oai_datestamp) "
                        "VALUES (:title, FALSE, CURRENT_TIMESTAMP, 'owned', :stamped)"
                    ).bindparams(stamped=TestAnLcshHeadingDropsItsClosingFullStop.STAMPED),
                    {"title": title},
                )
            for book_id, scheme, number, label, kind in rows:
                connection.execute(
                    text(
                        "INSERT INTO classifications (book_id, scheme, number, label, kind, sort_key) "
                        "VALUES (:book_id, :scheme, :number, :label, :kind, :number)"
                    ),
                    {"book_id": book_id, "scheme": scheme, "number": number, "label": label, "kind": kind},
                )
            connection.commit()
        schema.upgrade_to(TestAnLcshHeadingDropsItsClosingFullStop.REVISION)

    @staticmethod
    def _stored() -> list[tuple[Any, ...]]:
        with engine.connect() as connection:
            return [
                tuple(row)
                for row in connection.execute(
                    text(
                        "SELECT id, book_id, scheme, number, label, kind, sort_key "
                        "FROM classifications ORDER BY id"
                    )
                )
            ]

    @staticmethod
    def _stamps() -> list[datetime]:
        with engine.connect() as connection:
            return list(
                connection.execute(
                    text("SELECT oai_datestamp FROM books ORDER BY id").columns(oai_datestamp=DateTime)
                ).scalars()
            )

    @pytest.mark.parametrize(
        "first",
        [
            pytest.param([(1, "lcsh", "Toxicology.", None, None)], id="rewritten"),
            pytest.param(
                [(1, "lcsh", "Toxicology", None, None), (1, "lcsh", "Toxicology.", None, None)], id="merged"
            ),
        ],
    )
    def test_a_book_whose_headings_changed_is_restamped_and_one_left_alone_is_not(
        self, first: list[tuple[int, str, str, str | None, str | None]]
    ) -> None:
        """A harvester asking `from` reads the new headings only if the stamp
        moves, and a stamp moved for nothing tells it something changed. The
        second book's own `Toxicology` is already in the form."""
        before = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
        self._store(*first, (2, "lcsh", "Toxicology", None, None))
        after = datetime.now(UTC).replace(tzinfo=None, microsecond=0)

        restamped, kept = self._stamps()

        assert before <= restamped <= after
        assert kept == self.STAMPED

    def test_a_heading_stored_with_its_full_stop_loses_it_and_files_by_the_new_number(self) -> None:
        self._store((1, "lcsh", "Psychology, Industrial.", None, None))

        heading = "Psychology, Industrial"

        assert self._stored() == [(1, 1, "lcsh", heading, None, None, _built_in_key("lcsh", heading))]

    def test_two_forms_of_one_heading_on_one_book_become_the_first_row_with_what_the_second_filled_in(
        self,
    ) -> None:
        """Without the merge the update meets the unique index; without the
        absorb the caption and the kind go with the deleted row."""
        self._store(
            (1, "lcsh", "Psychology, Industrial.", None, None),
            (1, "lcsh", "Psychology, Industrial", "Industrial psychology", "content"),
        )

        heading = "Psychology, Industrial"

        assert self._stored() == [(1, 1, "lcsh", heading, "Industrial psychology", "content", heading)]

    def test_one_heading_on_two_books_stays_one_row_each(self) -> None:
        self._store((1, "lcsh", "Toxicology.", None, None), (2, "lcsh", "Toxicology", None, None))

        assert [(row[1], row[3]) for row in self._stored()] == [(1, "Toxicology"), (2, "Toxicology")]

    def test_another_scheme_and_a_heading_the_transform_would_empty_are_left_alone(self) -> None:
        self._store((1, "gnd", "Toxikologie.", None, None), (1, "lcsh", ".", None, None))

        assert [row[3] for row in self._stored()] == ["Toxikologie.", "."]

    def test_the_frozen_transform_is_heading_label_today(self) -> None:
        """The revision's copy against `Subfields.heading_label`, over values
        built from the characters the expression strips and some it keeps."""
        generator = random.Random(1964)
        alphabet = "Aa .,;:/=-()"
        values = [
            "".join(generator.choice(alphabet) for _ in range(generator.randint(0, 12))) for _ in range(400)
        ]

        mismatches = [
            value
            for value in values
            if drops_its_closing_full_stop.heading_label(value)
            != marc_fields.Subfields([("a", value)]).heading_label()
        ]

        assert mismatches == []


@pytest.mark.usefixtures("restore_schema")
class TestTheBookFormatColumnOnAMigratedDatabase:
    """`BookFormat` is closed in Python and open in the database, asserted.

    The enum's docstring says a new member needs no migration, and that claim
    is about the schema a deployment has rather than about `models.py`. So it
    is checked against a database built by `upgrade_to_head`, which is the one
    instrument that can see a check constraint a revision added and the model
    never declared.

    **Every case recomputes from `BookFormat` itself**, so a seventh member is
    covered the moment somebody writes it and a stale count cannot pass here.
    """

    @staticmethod
    def _migrated() -> None:
        at_head()

    @staticmethod
    def _format_column():
        return next(column for column in inspect(engine).get_columns("books") if column["name"] == "format")

    def test_no_check_constraint_governs_the_column(self):
        """The whole of the claim. A migration adding one would make a new
        member a schema change, and the failure would land on a member's import
        rather than here."""
        self._migrated()

        governing = [
            constraint
            for constraint in inspect(engine).get_check_constraints("books")
            if "format" in str(constraint.get("sqltext", ""))
        ]

        assert governing == []

    def test_every_member_fits_the_width_the_column_declares(self):
        """Read off the migrated column rather than off the literal `20`.

        SQLite does not enforce a `VARCHAR` width, so nothing else in this file
        would notice a member too long for the column until the same schema ran
        on a database that does.
        """
        width = self._format_column()["type"].length
        assert width, "the column declares no width, so this asserts nothing"

        assert [one for one in BookFormat if len(one.value) > width] == []

    def test_every_member_the_enum_offers_is_storable(self):
        """The behavioural half, and the one a narrowed column breaks."""
        self._migrated()

        with engine.connect() as connection:
            for one in BookFormat:
                book_at_head(connection, f"a book on {one.value}", format=one.value)
            connection.commit()
            stored = {row[0] for row in connection.execute(text("SELECT format FROM books")).fetchall()}

        assert stored == {one.value for one in BookFormat}


class TestANoteCarriesItsOwnVisibility:
    """Migration `a3d7f1b09c25`, as schema and as what it did to stored rows.

    Every revision runs once per worker at session start, so this one's effect
    on an **empty** `notes` table is exercised whether these tests exist or not.
    What nothing else reaches is its effect on stored rows: that a note written
    before the column existed still means what it meant, and that the
    downgrade's loss is the one the docstring admits to.
    """

    PREVIOUS = "d9c1f47b2a06"

    def _a_database_with_a_note(self) -> None:
        at_head()
        from alembic import command

        command.downgrade(schema._alembic_config(), self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(
                text("INSERT INTO users (username, password_hash, is_admin) VALUES ('reader', 'x', FALSE)")
            )
            connection.execute(text("INSERT INTO books (title) VALUES ('Dune')"))
            connection.execute(
                text(
                    "INSERT INTO notes (book_id, user_id, content) "
                    "VALUES (1, 1, 'written before the column existed')"
                )
            )
            connection.commit()

    def test_a_note_that_predates_the_column_stays_shared(self):
        """The migration's own claim: no stored row changes meaning. A note
        written into a shared library has been readable by the other members
        since it was saved, and running this must not take it off their
        screens."""
        self._a_database_with_a_note()

        schema.upgrade_to_head()

        with engine.connect() as connection:
            stored = [tuple(row) for row in connection.execute(text("SELECT content, is_private FROM notes"))]
        assert stored == [("written before the column existed", 0)]

    def test_the_downgrade_loses_the_distinction_and_not_the_notes(self):
        """Stated in the revision rather than worked around: there is no second
        place the flag lives, so going back to a schema without the column
        makes every private note readable again."""
        from alembic import command

        at_head()
        with engine.connect() as connection:
            connection.execute(
                text("INSERT INTO users (username, password_hash, is_admin) VALUES ('reader', 'x', FALSE)")
            )
            book_at_head(connection, "Dune")
            connection.execute(
                text(
                    "INSERT INTO notes (book_id, user_id, content, is_private) "
                    "VALUES (1, 1, 'what I actually thought', TRUE)"
                )
            )
            connection.commit()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        columns = {column["name"] for column in inspect(engine).get_columns("notes")}
        assert "is_private" not in columns
        with engine.connect() as connection:
            stored = [tuple(row) for row in connection.execute(text("SELECT content FROM notes"))]
        assert stored == [("what I actually thought",)]


class TestTheMigratedDatabaseCarriesTheBoundsItPromises:
    """Revision `b2e94f7c1a03`, and whether the model still describes it.

    **The migration is the schema everywhere, tests included, and that is the
    fact this class was first written with backwards.** `main.py` calls
    `init_db()` at **import** time and its comment says why: "Alembic owns the
    schema, including creating it from nothing. There is no create_all() here on
    purpose: two things that both create tables is how a database ends up in a
    shape no migration accounts for." `conftest` imports `main`, so the
    migrations have run before any fixture, and `_schema_once`'s `create_all`
    then finds every table already present and does nothing.

    So a `CheckConstraint` in `models.py` is by default a **description** of the
    revision rather than a second enforcement of it. Measured 2026-09-10, three
    ways: replacing this table's whole CHECK with a constant false expression in
    `models.py` alone failed **nothing**, and neither did zeroing one of its
    terms nor shrinking its byte budget. The imported model carried the mutation
    and the installed DDL did not.

    **By default, because a test can opt out of the ambient schema**, and one
    does: `test_credentials.py::TestTheEnvelopeRuleAndItsConstraintAgree`
    creates the model's own table on a throwaway `sqlite://` engine and probes
    it, so the models' declaration is enforced there rather than described.
    `test_the_model_declares_a_constraint_that_enforces_the_bound` below is that
    shape applied here, and it is what makes this table's model side a rule.

    That is the hole this class closes, and it is not the one the first draft
    thought it was. `TestTheMigrationsAndTheModelsAgree` compares columns,
    nullability and type, so a column **width** is covered there. Nothing
    compared **this** constraint's two copies, and there are two copies because
    a migration must not import a constant it would then change meaning with.
    """

    @staticmethod
    def _migrated() -> int:
        at_head()
        with engine.connect() as connection:
            book_at_head(connection, "A book", ownership="owned")
            connection.commit()
            book_id = connection.execute(text("SELECT id FROM books")).scalar()
        assert isinstance(book_id, int)
        return book_id

    @staticmethod
    def _insert(book_id: int, root: str, path: str) -> None:
        with engine.connect() as connection:
            connection.execute(
                text(
                    "INSERT INTO digital_references (book_id, root_label, relative_path)"
                    " VALUES (:book, :root, :path)"
                ),
                {"book": book_id, "root": root, "path": path},
            )
            connection.commit()

    def test_the_pair_bound_survived_into_the_migration(self):
        book = self._migrated()
        half = models.DIGITAL_REFERENCE_PATH_MAX // 2 + 1

        with pytest.raises(IntegrityError) as refusal:
            self._insert(book, "r" * half, "p" * half)

        assert "ck_digital_references_bounds" in str(refusal.value)

    @pytest.mark.sqlite_only(reason="asserts the CHECK refusing what Postgres's column type refuses first")
    def test_a_null_carrying_value_cannot_walk_past_the_character_bound(self):
        """The arm the character inequality cannot supply on its own.

        SQLite's `length()` counts characters **up to the first NUL**, so this
        value reports a length of 1 and carries 10,002 bytes. Pydantic refuses a
        NUL and Pydantic is exactly what a restore does not run, which is what
        makes the byte arm the thing standing between an archive and an
        unbounded write.
        """
        book = self._migrated()
        past_the_byte_budget = 4 * models.DIGITAL_REFERENCE_PATH_MAX + 1

        with pytest.raises(IntegrityError) as refusal:
            self._insert(book, "a\x00" + "x" * past_the_byte_budget, "p")

        assert "ck_digital_references_bounds" in str(refusal.value)

    def test_the_byte_arm_refuses_nothing_nul_free_the_character_arm_admits(self):
        """The other side, without which the test above is satisfied by a
        constraint that refuses everything.

        **Exactly on the boundary.** The widest legitimate pair spends the whole
        character budget on four byte characters in **both** halves, which is
        four times the budget. One ASCII character on the right leaves three
        bytes of slack, which is enough room for a mutation to shrink the
        multiplier and stay green.
        """
        book = self._migrated()
        widest = models.DIGITAL_REFERENCE_PATH_MAX - 1

        self._insert(book, "\U0001f600" * widest, "\U0001f600")

        with engine.connect() as connection:
            assert connection.execute(text("SELECT count(*) FROM digital_references")).scalar() == 1

    def test_the_location_is_unique_in_the_migration_too(self):
        """The index that makes a re-import a refresh rather than a doubling.
        Declared `unique=True` on the model; only this says the revision creates
        it that way."""
        book = self._migrated()
        self._insert(book, "/books", "a.epub")

        with pytest.raises(IntegrityError) as refusal:
            self._insert(book, "/books", "a.epub")

        # SQLite names the **columns** in a UNIQUE failure and not the index,
        # so this asserts the three that make up the location. Asserting the
        # index name instead passes on any unique index over any columns, which
        # is what a first draft of this did.
        assert duplicated_key(refusal.value) == (
            "digital_references.book_id",
            "digital_references.root_label",
            "digital_references.relative_path",
        )

    def test_the_model_declares_a_constraint_that_enforces_the_bound(self):
        """The models' own table, built on a throwaway engine and probed.

        **This is the difference between the model's CHECK being a rule and
        being a comment.** Nothing in the ambient suite runs against the models'
        DDL, so a `CheckConstraint` there can say anything; a table created on an
        engine of this test's own cannot. The shape is
        `test_credentials.py::TestTheEnvelopeRuleAndItsConstraintAgree._accepted`,
        which got here first and states the reason at its own site.

        **Behaviour, where the comparison below is text**, and that is why both
        exist. This one closes the family a containment substring accepts, an
        installed constraint that appends to the model's and refuses nothing:
        such a constraint fails here at the first insert. The comparison closes
        what behaviour cannot see, a model and a revision that both enforce
        something sane and different.

        Through `Base.metadata.tables` rather than `__table__`, which the ORM
        types as a `FromClause`. Same object, and the name comes off the model.
        No `books` table is created beside it: SQLite checks a foreign key only
        with `PRAGMA foreign_keys` on, and this engine has it off.
        """
        engine = create_engine("sqlite://")
        Base.metadata.tables["digital_references"].create(engine)
        insert = text(
            "INSERT INTO digital_references (book_id, root_label, relative_path) VALUES (1, :root, :path)"
        )
        widest = models.DIGITAL_REFERENCE_PATH_MAX - 1

        over_the_byte_budget = {
            "root": "a\x00" + "x" * (4 * models.DIGITAL_REFERENCE_PATH_MAX),
            "path": "p",
        }
        with engine.connect() as connection, pytest.raises(IntegrityError):
            connection.execute(insert, over_the_byte_budget)

        with engine.connect() as connection:
            connection.execute(
                insert,
                {"root": "\U0001f600" * widest, "path": "\U0001f600"},
            )
            assert connection.execute(text("SELECT count(*) FROM digital_references")).scalar() == 1

    @pytest.mark.sqlite_only(reason="reads the DDL SQLite keeps in sqlite_master")
    def test_the_model_still_describes_the_constraint_the_revision_installs(self):
        """The two copies of the CHECK, compared as text.

        This is what holds `ck_digital_references_bounds`'s two copies together.
        Without it the model's copy can say anything, because everything else
        runs on the revision's DDL: a constant false expression there fails
        nothing, measured.

        **Not the only such comparison in the tree**, and an earlier draft of
        this line claimed it was. `test_models.py::TestTheBorrowerRuleHasOneSpelling`
        reaches the same place for `loans` in two hops, pinning `ONE_BORROWER_SQL`
        to the model's `CheckConstraint` and then finding it in `sqlite_master`.
        That is the shape to copy, and it got here first.

        Compared against the DDL SQLite actually holds rather than against the
        revision's source, because that is the artefact both halves are supposed
        to describe and it cannot drift from what a deployment runs.

        **Containment, not equality, and here is what that accepts.** An
        installed constraint that appends to the model's text, `(<model> OR
        1=1)`, contains it and refuses nothing.

        **What closes that family here is the three behavioural probes above,
        not the plausibility of the accident.** A constraint refusing nothing
        fails `test_the_pair_bound_survived_into_the_migration` and
        `test_a_null_carrying_value_cannot_walk_past_the_character_bound` at
        once. The distinction is load bearing because this test is the obvious
        template for the other constraints, and one copied to a constraint with
        no behavioural sibling keeps the containment and loses the thing that
        was doing the work.

        **The whitespace normalisation is safe here and not in general**: this
        CHECK holds no string literal with internal whitespace, and the same
        generalisation inherits that caveat too.
        """
        self._migrated()
        table = Base.metadata.tables["digital_references"]
        declared = next(
            (
                " ".join(str(constraint.sqltext).split())
                for constraint in table.constraints
                if isinstance(constraint, CheckConstraint)
                and constraint.name == "ck_digital_references_bounds"
            ),
            None,
        )
        assert declared is not None, (
            "`models.DigitalReference` no longer declares "
            "`ck_digital_references_bounds`, so there is nothing to compare "
            "against the revision."
        )

        with engine.connect() as connection:
            installed = connection.execute(
                text("SELECT sql FROM sqlite_master WHERE name='digital_references'")
            ).scalar()

        assert declared in " ".join(str(installed).split()), (
            "`models.DigitalReference`'s CHECK is not the one the revision "
            "installs, so the model is describing a schema nobody runs.\n"
            f"  model:     {declared}\n"
            f"  installed: {installed}"
        )

    def test_the_revisions_bounds_are_the_models_bounds(self):
        """The two literals the revision keeps "in step with" `models.py`.

        A migration must not import a constant, because it describes the schema
        at one moment and would change meaning when the constant is retuned. The
        cost of that rule is a fact stored twice, and this is what stands
        between the copies.
        """
        assert where_a_book_file_is_said_to_be._PATH_MAX == (models.DIGITAL_REFERENCE_PATH_MAX)
        assert where_a_book_file_is_said_to_be._MAX_SIZE == (models.DIGITAL_REFERENCE_MAX_SIZE)


#: Every ceiling `f4a1c62d0b97` gave a byte arm, as `(table, column, others)`.
#:
#: **The character budget is deliberately not in this table.** It is read off
#: the column's own `String(n)` width, which is a different instrument from the
#: constraint text these cases are about: a probe built from the number the
#: constraint states would agree with a constraint that had drifted. Every one of
#: these columns is declared at exactly its ceiling, and
#: `test_the_column_width_is_the_ceiling` is what says so rather than leaving it
#: as the reason for a subtraction.
#:
#: `others` is what a bare insert needs beside the column under test: enough to
#: satisfy the table's other constraints and nothing more. Foreign keys are not
#: among them, because these run on an engine that has them off.
_TEXT_CEILINGS: tuple[tuple[str, str, dict[str, object]], ...] = (
    ("quotes", "text", {"book_id": 1, "user_id": 1}),
    ("quotes", "note", {"book_id": 1, "user_id": 1, "text": "a line"}),
    (
        "author_identifiers",
        "identifier",
        {
            "author_key": "borges-jorge-luis",
            "scheme": "gnd",
            "provenance": "catalogue",
            "asserted_by": "catalogue",
        },
    ),
    ("custom_fields", "name", {"kind": "text"}),
    ("custom_field_values", "value", {"book_id": 1, "field_id": 1}),
    (
        "opds_servers",
        "name",
        {
            "base_url": "https://books.example/opds",
            "credential_key": "opds-0123456789abcdef",
        },
    ),
    # The chapter, because it is the one `String(n)` column the constraint
    # bounds without a NUL clause; `text` and `note` are `Text` and carry no
    # width to probe against.
    (
        "highlights",
        "chapter",
        {
            "book_id": 1,
            "user_id": 1,
            "source": "koreader",
            "source_key": "k",
            "text": "a line",
        },
    ),
    (
        "kosync_documents",
        "progress",
        {"user_id": 1, "document": "a", "percentage": 0.5, "device": "d", "timestamp": 0},
    ),
    ("readwise_books", "title", {"user_id": 1, "user_book_id": 1}),
    ("online_links", "label", {"instance_id": 1, "url": "https://a.example/"}),
    # Both columns of the one constraint: a vocabulary label and its entry's
    # identifier each carry a byte arm.
    (
        "vocabulary_labels",
        "label",
        {"scheme": "gnd", "generation": 1, "identifier": "(DE-588)1", "preferred": True},
    ),
    (
        "vocabulary_labels",
        "identifier",
        {"scheme": "gnd", "generation": 1, "label": "Abfall", "preferred": True},
    ),
    (
        "member_logins",
        "resume_cursor",
        {"user_id": 1, "service": "readwise", "envelope": "v2." + "a" * 40},
    ),
    # Both columns of the one constraint. The licence id needs the basis that
    # carries one, or `ck_digital_copies_basis` refuses the row first.
    ("digital_copies", "store_path", {"book_id": 1}),
    (
        "digital_copies",
        "licence_id",
        {
            "book_id": 1,
            "store_path": "a.epub",
            "rights_basis": "open_licence",
            "attested_at": datetime(2026, 11, 29, tzinfo=UTC).replace(tzinfo=None),
        },
    ),
)

#: Which constraint each of those columns is bounded by.
#:
#: Two entries share one, which is why this is keyed on the column rather than
#: folded into the table above.
_CEILING_CONSTRAINTS: dict[tuple[str, str], str] = {
    ("quotes", "text"): "ck_quotes_text_bounds",
    ("quotes", "note"): "ck_quotes_text_bounds",
    ("author_identifiers", "identifier"): "ck_author_identifiers_bounds",
    ("custom_fields", "name"): "ck_custom_fields_name_bounds",
    ("custom_field_values", "value"): "ck_custom_field_values_bounds",
    ("opds_servers", "name"): "ck_opds_servers_name",
    ("highlights", "chapter"): "ck_highlights_bounds",
    ("kosync_documents", "progress"): "ck_kosync_documents_bounds",
    ("readwise_books", "title"): "ck_readwise_books_bounds",
    ("online_links", "label"): "ck_online_links_bounds",
    ("member_logins", "resume_cursor"): "ck_member_logins_resume_cursor",
    ("vocabulary_labels", "label"): "ck_vocabulary_labels_bounds",
    ("vocabulary_labels", "identifier"): "ck_vocabulary_labels_bounds",
    ("digital_copies", "store_path"): "ck_digital_copies_bounds",
    ("digital_copies", "licence_id"): "ck_digital_copies_bounds",
}


#: A byte arm, and a NUL clause, whatever case or spacing they are written in.
#:
#: **Folded, because SQL folds a function name and this file does not.** A scan
#: for `char(0)` never reaches `CHAR(0)` or `char (0)`, so a constraint spelled
#: that way would be in **neither** of the two sets below and the pair would
#: quietly stop covering it: measured, `INSTR(s, CHAR(0))` landed in neither.
#: The house rule in `test_house_rules.py` folds the same five names for the
#: same reason and records the measurement that found it.
_A_BYTE_ARM: Final = re.compile(r"\bas\s+blob\b", re.IGNORECASE)
_A_NUL_CLAUSE: Final = re.compile(r"\bchar\s*\(\s*0\s*\)", re.IGNORECASE)


def _declared_checks() -> dict[str, tuple[str, str]]:
    """Every named CHECK in `Base.metadata`, as `name -> (table, text)`."""
    declared: dict[str, tuple[str, str]] = {}
    for table in Base.metadata.tables.values():
        for constraint in table.constraints:
            if isinstance(constraint, CheckConstraint) and isinstance(constraint.name, str):
                declared[constraint.name] = (
                    table.name,
                    " ".join(str(constraint.sqltext).split()),
                )
    return declared


def _installed_checks(inspector: Any = None, schema: str | None = None) -> dict[str, tuple[str, str]]:
    """Every named CHECK the database in front of us carries, in the same shape.

    The other copy of `_declared_checks`, and deliberately the same return type:
    the comparison in `TestTheMigrationsAndTheModelsAgree` is then two dicts
    rather than a walk that could quietly visit one side only.

    **Read by reflection rather than off `sqlite_master`**, which is the other
    instrument in this file and is kept for the downgrade cases that need a
    clause and not a set. Reflection resolves a quoted constraint name, where the
    scan in `TestEveryTextCeilingIsInstalledWithItsByteArm._installed_check`
    keys on the bare word and would read a legitimately quoted name as an absent
    constraint. Measured 2026-09-20 on the head schema: the two instruments
    return the same 30 clauses, which is an agreement between readers rather
    than a coverage figure, and is why both are kept.

    **An unnamed CHECK is refused below rather than skipped**, because
    `_declared_checks` skips one too and it would then be in neither copy.

    **Every table, not the ones a caller names**, so a constraint on a table
    nobody thought to list is compared rather than missed, and a constraint
    installed on a table that does not declare it is visible from this side.
    """
    inspector = inspector or inspect(engine)
    installed: dict[str, tuple[str, str]] = {}
    for table in inspector.get_table_names(schema=schema):
        for constraint in inspector.get_check_constraints(table, schema=schema):
            name = constraint.get("name")
            # **Refused rather than skipped**, because `_declared_checks` skips
            # an unnamed CHECK too: a constraint with no name would be in
            # neither dict and would be the one thing this rule cannot see. The
            # schema has none, and this is what stops the first one arriving
            # unexamined rather than being reported as a bound in a comment.
            assert isinstance(name, str), (
                f"{table} carries a CHECK with no name, which neither copy of "
                f"this comparison can address: {constraint['sqltext']}"
            )
            # A name is unique across this schema by convention, `ck_<table>_*`,
            # and `_declared_checks` is keyed the same way. Were two tables to
            # carry one name, that function would keep one of the two and the
            # comparison would pass over the other; this is where that shows.
            assert name not in installed, (
                f"`{name}` is installed on both {installed[name][0]} and {table}, "
                "so a comparison keyed on the name reads one of them only"
            )
            installed[name] = (table, " ".join(str(constraint["sqltext"]).split()))
    return installed


def _declared_constraint(table_name: str, constraint: str) -> str:
    """One CHECK as `models.py` declares it, whitespace normalised.

    Safe to normalise for every constraint in this schema: none holds a string
    literal with internal whitespace.

    **One copy, because there were three.** Two classes carried this expression
    verbatim and a third inlined it, which is the shape a name change goes stale
    against one caller at a time.
    """
    return " ".join(
        str(
            next(
                one
                for one in Base.metadata.tables[table_name].constraints
                if isinstance(one, CheckConstraint) and one.name == constraint
            ).sqltext
        ).split()
    )


def _byte_armed_constraints() -> dict[str, str]:
    """Every CHECK in `Base.metadata` carrying a byte arm, by name.

    **Derived rather than listed**, so a ceiling given a byte arm later is
    covered by the two rules below with no edit here, and one given a byte arm
    that no revision installs fails rather than passing unexamined.
    """
    return {
        name: declared for name, (_, declared) in _declared_checks().items() if _A_BYTE_ARM.search(declared)
    }


class TestEveryTextCeilingIsInstalledWithItsByteArm:
    """`f4a1c62d0b97`, and whether every copy of it says the same thing.

    SQLite's `length()` on text counts characters up to the first NUL, so a
    ceiling written as a character inequality alone is not a ceiling on the one
    path it exists for: `backup.restore` inserts through Core and runs no
    Pydantic model. The arm that closes it is a byte budget of four times the
    character budget, four bytes being UTF-8's widest character.

    **Three rules, because no one of them is the guard.** The model's copy is a
    description of the revision and enforces nothing in the ambient suite, so
    `test_the_model_is_the_constraint_the_revision_installs` holds it against the
    installed DDL. Containment accepts an installed constraint that appends to
    the model's and refuses nothing, so
    `test_a_nul_carrying_value_is_refused` probes behaviour. And a constraint
    refusing everything passes that, so
    `test_the_widest_legitimate_value_is_stored` is the other side.

    **The behavioural pair runs on a throwaway engine**, which is what makes the
    model's own declaration a rule rather than a comment; the shape is
    `test_credentials.py::TestTheEnvelopeRuleAndItsConstraintAgree`, which got
    here first. Foreign keys are off on such an engine, which is why the tables
    these columns hang off are not created beside them.
    """

    @staticmethod
    def _probe(table_name: str) -> Connection:
        """This table alone, on an engine of this test's own, ready for a row."""
        throwaway = create_engine("sqlite://")
        Base.metadata.tables[table_name].create(throwaway)
        return throwaway.connect()

    @staticmethod
    def _ceiling(table_name: str, column: str) -> int:
        width = Base.metadata.tables[table_name].c[column].type
        assert isinstance(width, String)
        assert width.length
        return width.length

    @pytest.mark.parametrize(("table_name", "column", "others"), _TEXT_CEILINGS)
    def test_the_column_width_is_the_ceiling(
        self, table_name: str, column: str, others: dict[str, object]
    ) -> None:
        """The two cases below read the budget off the width, so this is what
        says the width is the budget.

        A `String(n)` refuses nothing in SQLite and is there to document the
        column; where the two disagree, the probes would be aimed at a number
        the constraint does not use and would pass against a drifted bound.
        """
        declared = _byte_armed_constraints()[_CEILING_CONSTRAINTS[table_name, column]]

        assert f"length({column}) <= {self._ceiling(table_name, column)}" in declared or (
            f"length({column}) BETWEEN 1 AND {self._ceiling(table_name, column)}" in declared
        ), f"{table_name}.{column} is declared wider or narrower than it is bounded"

    @pytest.mark.parametrize(("table_name", "column", "others"), _TEXT_CEILINGS)
    def test_a_nul_carrying_value_past_the_byte_budget_is_refused(
        self, table_name: str, column: str, others: dict[str, object]
    ) -> None:
        """The class the character arm admits: `length()` reports 1 for this.

        **Named for what it actually pins.** The arm caps a NUL carrying value
        at the byte budget rather than refusing one, and a name saying otherwise
        is how the claim got into three docstrings before a critic measured it;
        `test_a_nul_carrying_value_under_the_byte_budget_is_stored` is the other
        side of that boundary.

        Sized off the byte budget rather than off some large number, so a
        mutation shrinking the multiplier is still refused here and has to be
        caught by the acceptance case instead. Both directions are wanted.

        **The refusal is checked by name**, because `pytest.raises(IntegrityError)`
        alone passes when the insert fails for an unrelated reason, such as a
        column this row forgot. The acceptance case sharing the same `others`
        closes that too, and one of the two should not be load bearing alone.
        """
        ceiling = self._ceiling(table_name, column)
        insert = Base.metadata.tables[table_name].insert()

        with (
            self._probe(table_name) as connection,
            pytest.raises(IntegrityError) as refusal,
        ):
            connection.execute(insert.values(**others, **{column: "a\x00" + "x" * (4 * ceiling)}))

        assert _CEILING_CONSTRAINTS[table_name, column] in str(refusal.value)

    @pytest.mark.parametrize(("table_name", "column", "others"), _TEXT_CEILINGS)
    def test_a_nul_carrying_value_under_the_byte_budget_is_stored(
        self, table_name: str, column: str, others: dict[str, object]
    ) -> None:
        """The boundary the docstrings now claim, asserted rather than described.

        A NUL carrying value reports a `length()` of 1 whatever it holds, so what
        stands between it and the disk is the byte arm alone: this one is exactly
        at the budget and is **stored**. That is the slack `models.py` records as
        accepted rather than closed with `instr(x, char(0)) = 0`, and it is
        pinned here so the prose cannot drift back to the stronger claim without
        something going red.

        **It is not an endorsement of the slack.** Closing it is a behaviour
        change with a migration of its own, and this case is what would have to
        be deleted to make that change, which is where the argument belongs.
        """
        ceiling = self._ceiling(table_name, column)
        table = Base.metadata.tables[table_name]
        at_the_budget = "a\x00" + "x" * (4 * ceiling - 2)

        with self._probe(table_name) as connection:
            connection.execute(table.insert().values(**others, **{column: at_the_budget}))

            assert connection.execute(text(f"SELECT count(*) FROM {table_name}")).scalar() == 1

    @pytest.mark.parametrize(("table_name", "column", "others"), _TEXT_CEILINGS)
    def test_the_widest_legitimate_value_is_stored(
        self, table_name: str, column: str, others: dict[str, object]
    ) -> None:
        """The other side, without which a constraint refusing everything passes.

        **Exactly on the boundary.** The widest legitimate value spends the whole
        character budget on four byte characters, which is four times the budget
        and lands on the byte arm rather than under it. One ASCII character would
        leave three bytes of slack, which is room for a mutation to shrink the
        multiplier and stay green.
        """
        ceiling = self._ceiling(table_name, column)
        table = Base.metadata.tables[table_name]

        with self._probe(table_name) as connection:
            connection.execute(table.insert().values(**others, **{column: "\U0001f600" * ceiling}))

            assert connection.execute(text(f"SELECT count(*) FROM {table_name}")).scalar() == 1

    @pytest.mark.parametrize("name", sorted(_byte_armed_constraints()))
    @pytest.mark.sqlite_only(reason="reads the DDL SQLite keeps in sqlite_master")
    def test_the_model_is_the_constraint_the_revision_installs(self, name: str) -> None:
        """The two copies, compared against the DDL a migrated database holds.

        Against `sqlite_master` rather than against the revision's source,
        because that is the artefact both copies describe and it cannot drift
        from what a deployment runs.

        **Containment, not equality**, and what that accepts is an installed
        constraint appending to the model's. The behavioural pair above is what
        closes that family, which is why this is not the only rule here.

        **The whitespace normalisation is safe for these and not in general**:
        none of these constraints holds a string literal with internal
        whitespace.
        """
        at_head()
        declared = _byte_armed_constraints()[name]

        installed = self._installed()

        assert declared in installed, (
            f"`{name}` in models.py is not the constraint any revision installs, "
            f"so the model is describing a schema nobody runs.\n  model: {declared}"
        )

    def test_every_byte_armed_constraint_has_a_behavioural_case(self) -> None:
        """A ceiling given a byte arm and no probe would be held by containment
        alone, which an appending constraint satisfies.

        The whole set at once, so a new one has to be given a row in
        `_TEXT_CEILINGS` rather than inheriting a rule that cannot see it.
        `ck_digital_references_bounds` is probed by
        `TestTheMigratedDatabaseCarriesTheBoundsItPromises` instead, and is named
        here because that is where its cases live.

        **This is load bearing for a second reason, and a docstring giving one
        of two is the shape where a reviewer agrees with the comment and the hole
        survives.** The house rule in `test_house_rules.py` clears a ceiling when
        it finds a byte arm **anywhere** in the constraint's text, so an arm
        wrapped in a disjunction that binds on no row clears it there: measured,
        `(page IS NULL OR length(CAST(text AS BLOB)) <= 8000)` leaves that rule
        green. What refuses it is this side, because the constraint still carries
        `AS BLOB`, so it is still forced into a probe and the probe still inserts
        a value past the budget. The rule's `instr` branch has no such backstop,
        which is why that one had to be tightened to a top level conjunct instead.
        """
        probed = set(_CEILING_CONSTRAINTS.values()) | {
            "ck_digital_references_bounds",
            # Probed by `TestTheGlobRulesThatLearnedAboutNul` instead, and named
            # here because that is where its cases live. It is not in
            # `_TEXT_CEILINGS` because that table's cases require a column that
            # **admits** a NUL, and this one refuses one outright.
            "ck_opds_servers_base_url",
            # The four `b8f4c1a7e309` armed, probed by
            # `TestTheBoundsThisRevisionPutOnBytes`. None of them can be a row
            # in `_TEXT_CEILINGS` either: three refuse a NUL outright and the
            # fourth, `ck_catalogue_credentials_envelope`, has no `String(n)`
            # for that table to read a budget off. Their probe is a **lead
            # byte** rather than a NUL, which is the better instrument anyway:
            # it is the value the character arm cannot see at all.
            "ck_book_identifiers_bounds",
            "ck_catalogue_credentials_envelope",
            "ck_catalogue_targets_base_url",
            "ck_catalogue_targets_indexes",
            # No `String(n)` to read a budget off either, for the catalogue
            # envelope's reason. Probed with a lead byte by
            # `tests/test_readwise.py::TestTheEnvelopeCeilingIsOnBytes`.
            "ck_member_logins_envelope",
            # Its one column refuses a NUL outright, so it cannot be a row in
            # `_TEXT_CEILINGS`. Probed with a lead byte by
            # `tests/test_highlights.py::TestTheRememberedKeyIsBoundedInBytes`.
            "ck_deleted_highlights_bounds",
            # Both refuse a NUL outright. Probed with a lead byte by
            # `TestALibraryForksAndTypesItsCatalogues` below and by
            # `tests/test_roster_log.py::TestTheDatabaseBoundsASnapshot`.
            "ck_catalogue_targets_typed",
            "ck_catalogue_roster_events_snapshots",
            # Refuses a NUL outright. Probed with a lead byte in `actor_name` by
            # `TestALibraryForksAndTypesItsCatalogues` below.
            "ck_catalogue_roster_events_names",
        }

        assert set(_byte_armed_constraints()) == probed, (
            f"these carry a byte arm that nothing probes: {sorted(set(_byte_armed_constraints()) - probed)}"
        )

    PREVIOUS = "b2e94f7c1a03"

    @staticmethod
    def _installed() -> str:
        with engine.connect() as connection:
            return " ".join(
                " ".join(str(row[0]).split())
                for row in connection.execute(text("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL"))
            )

    @classmethod
    def _installed_check(cls, name: str) -> str:
        """One named CHECK's expression, as the database holds it.

        **A whole clause rather than a substring, and that distinction caught a
        mutation the substring form did not.** Dropping the floor from a
        revision's `before`, leaving `length(identifier) <= 60`, is still
        contained in the installed `length(identifier) > 0 AND
        length(identifier) <= 60`, so a containment check passed on a downgrade
        that would have left the column accepting an empty identifier. Reading
        the constraint's own parentheses is what makes the comparison an
        equality.
        """
        sql = cls._installed()
        marker = f"CONSTRAINT {name} CHECK ("
        assert marker in sql, f"the migrated schema carries no {name}"
        start = sql.index(marker) + len(marker)
        depth = 1
        for position in range(start, len(sql)):
            if sql[position] == "(":
                depth += 1
            elif sql[position] == ")":
                depth -= 1
                if depth == 0:
                    return " ".join(sql[start:position].split())
        raise AssertionError(f"{name}'s CHECK is unbalanced in sqlite_master")

    @pytest.mark.parametrize("rule", bind_every_text_ceiling._CEILINGS, ids=lambda rule: rule.constraint)
    @pytest.mark.sqlite_only(reason="reads the DDL SQLite keeps in sqlite_master")
    def test_the_downgrade_puts_each_ceiling_back(self, rule: SwappedRule) -> None:
        """`downgrade()`, run rather than read, and `before` checked against a
        schema this revision did not write.

        **The order of these three assertions is the whole test.** A first
        version ran the downgrade and compared the result with `before`, which is
        a tautology: `downgrade()` installs `before`, so any value is
        self-consistent and both a wrong ceiling and a dropped floor scored 42
        passed. What breaks the circle is asking the **previous** schema, built
        by other revisions entirely, whether `before` is what this one found.

        **And the comparison is an equality, which a second version was not.**
        With `before` matched as a substring the wrong ceiling failed and the
        dropped floor still passed, because `length(identifier) <= 60` is
        contained in `length(identifier) > 0 AND length(identifier) <= 60`. See
        `_installed_check`.

        `before` is load bearing and nothing else touches it. `drop_constraint`
        takes a name, so the upgrade never reads it and a wrong one breaks only
        the way back, in the one situation nobody is watching.

        Per constraint rather than in total, so a revision that put four back and
        lost the fifth fails here.
        """
        from alembic import command

        at_revision(self.PREVIOUS)

        # The independent half: this schema is what the previous revisions
        # installed, so it is evidence about `before` rather than an echo of it.
        assert self._installed_check(rule.constraint) == " ".join(rule.before.split())

        schema.upgrade_to_head()
        assert self._installed_check(rule.constraint) == " ".join(rule.after.split())

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert self._installed_check(rule.constraint) == " ".join(rule.before.split())

    @pytest.mark.sqlite_only(reason="asserts the CHECK refusing what Postgres's column type refuses first")
    def test_the_upgrade_refuses_a_row_the_new_ceiling_cannot_hold(self) -> None:
        """The revision's own account of what it does to existing rows.

        It says "nothing, or it refuses to run", and that is a claim about a
        batch rebuild being `INSERT INTO new SELECT FROM old` with the new CHECK
        applied to the copy. Prose is the weakest rung, so this runs it: a value
        that `b2e94f7c1a03` accepts is planted, and the upgrade fails on it by
        name.

        **The row is one no application path can write**, which is the other half
        of that paragraph and is why refusing is the right answer rather than a
        hazard: `QuoteCreate` bounds the Python string, whose `len` counts past a
        NUL and reads 10,002 here.
        """
        at_revision(self.PREVIOUS)
        tables = Base.metadata.tables
        with engine.connect() as connection:
            # `quotes` through its `Table`, so the model's own column defaults
            # apply, and it has not changed since. `books` and `users` by hand,
            # because today's models describe columns this revision lacks:
            # b02c2708987e moved the title to `instances`, and the report mail
            # switches came later, so the `Table` would insert into a column
            # that is not there yet. The three `users` columns named are its NOT
            # NULL ones the model fills.
            book = connection.execute(
                text("INSERT INTO books (title, ownership) VALUES ('A book', 'owned') RETURNING id")
            ).scalar_one()
            member = connection.execute(
                text(
                    "INSERT INTO users (username, is_admin, auth_source, is_test_account)"
                    " VALUES ('a-member', 0, 'local', 0) RETURNING id"
                )
            ).scalar_one()
            connection.execute(
                tables["quotes"].insert().values(book_id=book, user_id=member, text="a\x00" + "x" * 10_000)
            )
            connection.commit()

        with pytest.raises(IntegrityError) as refusal:
            schema.upgrade_to_head()

        assert "ck_quotes_text_bounds" in str(refusal.value)

        # **A failed batch rebuild leaves its scratch table behind**, and this
        # test found that rather than assuming it: without this line the next
        # case in this module dies on "table _alembic_tmp_quotes already
        # exists", because `drop_everything` works from `Base.metadata` and that
        # table is in no model. An operator retrying the upgrade meets the same
        # thing, which is why the revision's docstring now says so.
        with engine.connect() as connection:
            connection.execute(text("DROP TABLE IF EXISTS _alembic_tmp_quotes"))
            connection.commit()

    @pytest.mark.parametrize("rule", bind_every_text_ceiling._CEILINGS, ids=lambda rule: rule.constraint)
    def test_the_revisions_text_is_the_models_text(self, rule: SwappedRule) -> None:
        """The revision writes its SQL out rather than importing a constant, so
        the two copies are a fact stored twice and this is what stands between
        them.

        The `before` half is not compared: it describes the schema the revision
        found, which by definition is no longer the one `models.py` declares.
        `test_the_model_is_the_constraint_the_revision_installs` covers the
        `after` half against a database rather than against a string, and this
        covers it against the model, so a revision editing one table's text and
        not the other's fails one of the two.
        """
        declared = " ".join(
            str(
                next(
                    one
                    for one in Base.metadata.tables[rule.table].constraints
                    if isinstance(one, CheckConstraint) and one.name == rule.constraint
                ).sqltext
            ).split()
        )

        assert " ".join(rule.after.split()) == declared


class TestTheIdentifierBoundsSurvivedIntoTheMigration:
    """Revision `c7b0a3e5d281`, against the schema production runs.

    **The migration is the schema everywhere, tests included**, which is the
    fact `TestTheMigratedDatabaseCarriesTheBoundsItPromises` was first written
    with backwards and states in full. `main.py` calls `init_db()` at import,
    `conftest` imports `main`, and `create_all` then finds every table already
    there and does nothing. So the `CheckConstraint` in `models.py` is a
    **description** of this revision unless something reads the installed DDL,
    and this is what reads it.

    `TestTheMigrationsAndTheModelsAgree` compares columns, nullability and type.
    A CHECK is none of those, and neither is a unique index's key, so a
    revision that dropped either would still match there.
    """

    @staticmethod
    def _migrated() -> int:
        at_head()
        with engine.connect() as connection:
            book_at_head(connection, "A book", ownership="owned")
            connection.commit()
            instance_id = connection.execute(text("SELECT instance_id FROM books")).scalar()
        assert isinstance(instance_id, int)
        return instance_id

    @staticmethod
    def _insert(instance_id: int, scheme: str, value: str) -> None:
        with engine.connect() as connection:
            connection.execute(
                text(
                    "INSERT INTO book_identifiers (instance_id, scheme, value) "
                    "VALUES (:instance, :scheme, :value)"
                ),
                {"instance": instance_id, "scheme": scheme, "value": value},
            )
            connection.commit()

    def test_the_table_exists_at_head(self):
        self._migrated()

        assert "book_identifiers" in table_names()

    def test_the_migration_and_the_model_agree_about_the_width(self):
        """Two copies of one number, because a revision must not import a
        constant it would then change meaning with. This is what stands between
        them."""
        assert what_a_store_calls_a_book._VALUE_MAX == models.BOOK_IDENTIFIER_MAX

    @pytest.mark.sqlite_only(reason="asserts the CHECK refusing what Postgres's column type refuses first")
    def test_a_value_past_the_ceiling_is_refused(self):
        book = self._migrated()

        with pytest.raises(IntegrityError) as refusal:
            self._insert(book, "asin", "B" * (models.BOOK_IDENTIFIER_MAX + 1))

        assert "ck_book_identifiers_bounds" in str(refusal.value)

    @pytest.mark.sqlite_only(reason="asserts the CHECK refusing what Postgres's column type refuses first")
    def test_a_null_carrying_value_cannot_walk_past_the_character_bound(self):
        """The arm the character inequality cannot supply on its own.

        SQLite's `length()` counts characters **up to the first NUL**, so this
        value reports a length of 1 and carries 10,002 bytes. Pydantic refuses a
        NUL and Pydantic is exactly what a restore does not run, which is what
        makes this arm the thing standing between an archive and an unbounded
        write.

        **Refused outright rather than capped at a byte budget**, which is where
        this column parts company with `digital_references`: every value here is
        a token a machine wrote, so a NUL is never legitimate.

        **That refusal is tighter and it is not a byte bound.** With this arm and
        the character ceiling alone the constraint admitted 60 counted characters
        at 1,000,020 bytes, because a lead byte counts one and its continuation
        bytes count nothing. `b8f4c1a7e309` closed that with a budget of 240 and
        `TestTheBoundsThisRevisionPutOnBytes` is where the lead byte is refused;
        this case is still the NUL's own, which that budget caps rather than
        refuses on every other column that carries one.
        """
        book = self._migrated()

        with pytest.raises(IntegrityError) as refusal:
            self._insert(book, "asin", "a\x00" + "x" * 10000)

        assert "ck_book_identifiers_bounds" in str(refusal.value)

    def test_a_nul_free_value_on_the_boundary_is_taken(self):
        """The other side, without which the two tests above are satisfied by a
        constraint that refuses everything.

        **Four byte characters throughout, because the ceiling counts code
        points and SQLite's `length()` counts them too.** An earlier version of
        this sentence claimed the value would also have failed a byte budget:
        60 four byte characters is 240 bytes and `4 * BOOK_IDENTIFIER_MAX` is
        240, so it passes one exactly. Since `b8f4c1a7e309` the column carries
        that budget, and this case is therefore the acceptance side of it as
        well: tightening the arm by one byte reddens here, which is why
        `TestTheBoundsThisRevisionPutOnBytes` probes the refusal and leaves the
        acceptance where it already was.
        """
        book = self._migrated()

        self._insert(book, "asin", "\U0001f4d6" * models.BOOK_IDENTIFIER_MAX)

        with engine.connect() as connection:
            assert connection.execute(text("SELECT count(*) FROM book_identifiers")).scalar() == 1

    def test_an_empty_value_is_refused(self):
        book = self._migrated()

        with pytest.raises(IntegrityError) as refusal:
            self._insert(book, "asin", "")

        assert "ck_book_identifiers_bounds" in str(refusal.value)

    def test_every_scheme_the_enum_offers_is_storable(self):
        """`BookIdentifierScheme` and `ck_book_identifiers_scheme` cannot
        separate.

        The drift `TestTheMigrationsAndTheModelsAgree` cannot see, and its
        counterpart for the authority schemes states the argument in full: a
        member added without a revision is a value the application accepts and
        the deployment rejects, surfacing as an `IntegrityError` on somebody's
        first import rather than as a red pipeline.

        **Driven off the enum rather than a written out list**, so a member
        added tomorrow is covered without anybody remembering this test exists.

        **Against the migrated database, never the model's.** `models._scheme_
        check` derives the same constraint from the same enum, so a model built
        check can only ever agree with itself.
        """
        book = self._migrated()

        refused: list[str] = []
        for scheme in BookIdentifierScheme:
            try:
                # A distinct value per scheme, so
                # `uq_book_identifiers_instance_scheme_value` cannot be what refuses
                # the second row and be read as the CHECK doing it.
                self._insert(book, scheme.value, f"V{scheme.value}")
            except IntegrityError:
                refused.append(scheme.value)

        assert refused == [], (
            "These members of BookIdentifierScheme are not storable on a "
            f"migrated database: {refused}. Write the revision that widens "
            "ck_book_identifiers_scheme."
        )

    def test_a_scheme_the_enum_does_not_offer_is_refused(self):
        """The other side of the derivation above, which alone is satisfied by
        a constraint that admits everything."""
        book = self._migrated()

        with pytest.raises(IntegrityError) as refusal:
            self._insert(book, "kobo", "abc")

        assert "ck_book_identifiers_scheme" in str(refusal.value)

    def test_the_unique_key_carries_the_value_and_not_only_the_scheme(self):
        """The half a column comparison cannot see, and the half a merge
        depends on: two differing ASINs on one book are what folding two Kindle
        entries produces, and an index keyed on the scheme alone would answer
        that with an `IntegrityError`."""
        book = self._migrated()

        self._insert(book, "asin", "B00J4YQKHY")
        self._insert(book, "asin", "B00OTHER01")

        with engine.connect() as connection:
            assert connection.execute(text("SELECT count(*) FROM book_identifiers")).scalar() == 2

    def test_the_same_assertion_twice_is_refused(self):
        book = self._migrated()

        self._insert(book, "asin", "B00J4YQKHY")

        with pytest.raises(IntegrityError) as refusal:
            self._insert(book, "asin", "B00J4YQKHY")

        # The columns rather than the index name: SQLite names the key's
        # columns in a UNIQUE violation and never the index that declared it,
        # so asserting the name here passes on any `IntegrityError` at all.
        assert duplicated_key(refusal.value) == (
            "book_identifiers.instance_id",
            "book_identifiers.scheme",
            "book_identifiers.value",
        )

    def test_the_downgrade_takes_the_table_and_nothing_else(self):
        """The table is the only place an identifier lives, so a downgrade can
        do nothing else. What it must not do is take the books with it."""
        from alembic import command

        book = self._migrated()
        self._insert(book, "asin", "B00J4YQKHY")

        command.downgrade(schema._alembic_config(), "f4a1c62d0b97")

        assert "book_identifiers" not in table_names()
        with engine.connect() as connection:
            assert connection.execute(text("SELECT count(*) FROM books")).scalar() == 1


class TestABookKeepsItsDoi:
    """Revision `2640d3b6fcb5`, which widens `ck_book_identifiers_scheme` for `doi`.

    The upgrade is read by `test_every_scheme_the_enum_offers_is_storable`
    above; the downgrade is read here, since nothing else runs it with a row.
    """

    #: Not `PREVIOUS`, which the module fixture would build a copy of: this
    #: class only downgrades to it.
    BEFORE = "a7d3e91c5b28"

    def test_the_downgrade_removes_each_doi_and_keeps_every_other_identifier(self):
        from alembic import command

        instance_id = TestTheIdentifierBoundsSurvivedIntoTheMigration._migrated()
        TestTheIdentifierBoundsSurvivedIntoTheMigration._insert(instance_id, "doi", "10.11647/obp.0095")
        TestTheIdentifierBoundsSurvivedIntoTheMigration._insert(instance_id, "asin", "B00J4YQKHY")

        command.downgrade(schema._alembic_config(), self.BEFORE)

        with engine.connect() as connection:
            kept = connection.execute(text("SELECT scheme FROM book_identifiers")).scalars().all()
        assert kept == ["asin"]


class TestTheGlobRulesThatLearnedAboutNul:
    """`a6d3f92c7b14`, and the distinction it exists to keep.

    SQLite's `GLOB` stops at the first NUL, exactly as `length()` does. Five
    CHECKs in this schema rest on `GLOB`; **three carried no NUL clause beside
    them, and only one of those three is defeated by that**. So the cases here
    are per constraint rather than parametrised over a class: a rule treating the
    three as one is the failure the revision was written to prevent.

    **`ck_catalogue_targets_indexes` is defeated**, because a negative charset
    rule reads the text up to the NUL and never sees the rest.
    **`ck_opds_servers_base_url` is not**, because a positive prefix can only
    fail under truncation; its defect was that nothing bounded the text after
    the prefix, and the ceiling is the fix that the NUL clause makes readable.
    **`ck_catalogue_credentials_envelope` is not defeated and is untouched.**
    Both its patterns end in `*`, which absorbs any suffix, so the clause matches
    the whole value whenever it matches the prefix before a NUL and truncation
    can only make it fail. Its other conjunct is a floor rather than a ceiling,
    and a NUL makes `length()` read shorter, so that is harder to satisfy rather
    than easier. `TestEveryGlobRuleIsToldAboutTheNul` derives that answer from
    the pattern, so the next `GLOB` constraint is not decided by whoever writes
    it.

    **Against the migrated schema, and the model's declaration is held to it** by
    `test_the_model_is_the_rule_a_migrated_database_carries` rather than probed
    separately. The migration is the schema everywhere, this suite included:
    `main.py` calls `init_db()` at import and `conftest` imports `main` first, so
    the `create_all` after it builds nothing and a `CheckConstraint` in
    `models.py` is installed by no run at all.
    """

    PREVIOUS = "c7b0a3e5d281"

    #: The revision these cases are about.
    #:
    #: **Named rather than reached with `upgrade_to_head`**, which is what the
    #: `after` comparisons here used to do and what went red the day a later
    #: revision rewrote one of these two constraints: `b8f4c1a7e309` gave
    #: `ck_catalogue_targets_indexes` a byte bound, so head stopped being this
    #: revision's `after` and the class was asserting that no revision had
    #: followed it. What each revision installed is its own question; the
    #: model's current text is held against head below.
    REVISION = "a6d3f92c7b14"

    @staticmethod
    def _migrated() -> None:
        """This revision's schema, which is no longer head.

        The behavioural cases below store values this revision's rules admit, so
        they run where those rules are the last word. A later revision narrowing
        one is that revision's case to move, which is what `b8f4c1a7e309` did to
        the envelope case at the foot of this class.
        """
        at_revision(TestTheGlobRulesThatLearnedAboutNul.REVISION)

    @staticmethod
    def _at_previous() -> None:
        at_revision(TestTheGlobRulesThatLearnedAboutNul.PREVIOUS)

    @staticmethod
    def _server(url: str, key: str = "opds-0123456789abcdef") -> tuple[str, dict[str, str]]:
        return (
            "INSERT INTO opds_servers (name, base_url, credential_key) VALUES ('a server', :url, :key)",
            {"url": url, "key": key},
        )

    @pytest.mark.parametrize(
        "rule",
        a_nul_clause_on_two_glob_rules._GLOB_RULES,
        ids=lambda rule: rule.constraint,
    )
    @pytest.mark.sqlite_only(reason="reads the DDL SQLite keeps in sqlite_master")
    def test_the_revisions_text_is_the_schema_it_installs(self, rule: SwappedRule) -> None:
        """`after` against the DDL a database **at this revision** carries.

        **Against a database rather than against `models.py`**, which is what
        this compared until a later revision rewrote one of these two
        constraints. The model is the newest revision's text by definition, so a
        comparison with it was really an assertion that this revision is still
        the last word, which is a fact about the chain rather than about these
        rules. `TestTheBoundsThisRevisionPutOnBytes` holds the model against
        head, and `test_dialect.py` holds the same chain on the other engine.

        The `before` half is not compared here: it describes the schema this
        revision found, and `test_the_downgrade_puts_each_rule_back` is what
        holds it, against a database built by other revisions entirely.
        """
        self._migrated()

        installed = TestEveryTextCeilingIsInstalledWithItsByteArm._installed_check(rule.constraint)

        assert installed == " ".join(rule.after.split())

    _declared = staticmethod(_declared_constraint)

    @pytest.mark.parametrize(
        "rule",
        a_nul_clause_on_two_glob_rules._GLOB_RULES,
        ids=lambda rule: rule.constraint,
    )
    @pytest.mark.sqlite_only(reason="reads the DDL SQLite keeps in sqlite_master")
    def test_the_model_is_the_rule_a_migrated_database_carries(self, rule: SwappedRule) -> None:
        """The model's copy against the DDL, as an equality rather than a
        containment.

        **The model's declaration is installed by nothing**, so without this it is
        a comment: see this class's docstring for why `create_all` never runs.
        `_installed_check` is reused rather than copied because it is the only
        reading of `sqlite_master` here that is an equality: a containment passes
        a constraint appending to the model's, and it passed a dropped floor once
        already. See its own docstring.

        **At head rather than at this revision**, which is the opposite of the
        case above and is why the two are separate: the model is whatever the
        newest revision installed, so a revision that rewrites one of these
        constraints keeps this green and moves that one.
        """
        at_head()

        installed = TestEveryTextCeilingIsInstalledWithItsByteArm._installed_check(rule.constraint)

        assert installed == self._declared(rule.table, rule.constraint)

    @pytest.mark.parametrize(
        "rule",
        a_nul_clause_on_two_glob_rules._GLOB_RULES,
        ids=lambda rule: rule.constraint,
    )
    @pytest.mark.sqlite_only(reason="reads the DDL SQLite keeps in sqlite_master")
    def test_the_downgrade_puts_each_rule_back(self, rule: SwappedRule) -> None:
        """`downgrade()` run rather than read, with `before` checked against a
        schema this revision did not write.

        **The order of the assertions is the test.** Running the downgrade and
        comparing the result with `before` is a tautology, since `downgrade()`
        installs `before`. What breaks the circle is asking the **previous**
        schema whether `before` is what this revision found. The shape is
        `TestEveryTextCeilingIsInstalledWithItsByteArm::test_the_downgrade_puts
        _each_ceiling_back`, which records why it is written this way.

        Per rule rather than in total, so a revision that put one back and lost
        the other fails here.
        """
        from alembic import command

        self._at_previous()
        installed = TestEveryTextCeilingIsInstalledWithItsByteArm._installed_check

        assert installed(rule.constraint) == " ".join(rule.before.split())

        schema.upgrade_to(self.REVISION)
        assert installed(rule.constraint) == " ".join(rule.after.split())

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert installed(rule.constraint) == " ".join(rule.before.split())

    #: A NUL's position in the smuggled value, and the bytes that value holds.
    #:
    #: **Two positions, because `instr` is one based and `= 0` is what says
    #: "absent".** With only an embedded NUL in the population, `= 0` and
    #: `<= 1` are the same rule, and the second admits a value whose **first**
    #: byte is the NUL. A critic found that by mutation rather than by reading:
    #: the weakened constraint passed all sixteen cases here.
    SMUGGLED: Final = (
        ("embedded", "'bath.isbn' || char(0) || ' or 1=1'", 17),
        ("leading", "char(0) || 'bath.isbn or 1=1'", 17),
    )

    @pytest.mark.parametrize("column", ["isbn_index", "title_index"])
    @pytest.mark.parametrize(("where", "value", "bytes_stored"), SMUGGLED)
    @pytest.mark.sqlite_only(reason="builds a NUL with SQLite's char(0), and Postgres text cannot hold one")
    def test_the_previous_schema_stored_a_smuggled_index_and_this_one_refuses_it(
        self, column: str, where: str, value: str, bytes_stored: int
    ) -> None:
        """The diagonal, and the only case that says the NUL is what was hiding
        the rest of the value.

        A refusal at head alone would pass on a constraint that refuses the same
        text without a NUL, which this one already did: `'bath.isbn or 1=1'` is
        refused by the rule as it stood. So the previous schema is asked the same
        question first, and it stores the row.

        Both columns and both positions: one spelling is a spelling, two are the
        rule. The value is a CQL boolean because that is what `sru.py` would
        build from it the day a row is read.
        """
        smuggled = (
            # The interpolation is a column name chosen by this loop, never a request value.
            f"UPDATE catalogue_targets SET {column} = {value} WHERE source = 'oenb'"
        )

        self._at_previous()
        with engine.connect() as connection:
            connection.execute(text(smuggled))
            connection.commit()
            stored = connection.execute(
                # The interpolation is a column name chosen by this loop, never a request value.
                text(f"SELECT length(CAST({column} AS BLOB)) FROM catalogue_targets WHERE source = 'oenb'")
            ).scalar()
        assert stored == bytes_stored

        self._migrated()
        with engine.connect() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(text(smuggled))

        assert "ck_catalogue_targets_indexes" in str(refusal.value)

    def test_a_legitimate_index_and_the_empty_one_are_still_stored(self) -> None:
        """The other side, without which a constraint refusing everything passes.

        The empty string specifically: `instr('', char(0))` is 0, and a NUL
        clause written so that it was not would refuse every unused index in the
        roster.
        """
        self._migrated()

        with engine.connect() as connection:
            connection.execute(
                text(
                    "UPDATE catalogue_targets SET isbn_index = 'bath.isbn', "
                    "title_index = '' WHERE source = 'oenb'"
                )
            )
            connection.commit()

            assert (
                connection.execute(
                    text("SELECT title_index FROM catalogue_targets WHERE source = 'oenb'")
                ).scalar()
                == ""
            )

    @pytest.mark.sqlite_only(reason="builds a NUL with SQLite's char(0), and Postgres text cannot hold one")
    def test_the_upgrade_refuses_a_row_carrying_a_smuggled_index(self) -> None:
        """The revision's "nothing, or it refuses to run" claim, run.

        A batch rebuild is `INSERT INTO new SELECT FROM old` with the new CHECK
        applied to the copy, so a row the previous schema accepted stops the
        upgrade by name rather than being silently carried or dropped. No seeded
        row can be this one: `targets._INDEX.fullmatch` validates every value
        `main.seed_catalogue_targets` writes.
        """
        self._at_previous()
        with engine.connect() as connection:
            connection.execute(
                text(
                    "UPDATE catalogue_targets SET isbn_index = "
                    "'bath.isbn' || char(0) || ' or 1=1' WHERE source = 'oenb'"
                )
            )
            connection.commit()

        with pytest.raises(IntegrityError) as refusal:
            schema.upgrade_to_head()

        assert "ck_catalogue_targets_indexes" in str(refusal.value)

        # A failed batch rebuild leaves its scratch table behind, and
        # `drop_everything` works from `Base.metadata`, which does not carry it.
        # Without this the next case dies on "table already exists", which reads
        # like a different fault.
        with engine.connect() as connection:
            connection.execute(text("DROP TABLE IF EXISTS _alembic_tmp_catalogue_targets"))
            connection.commit()

    @pytest.mark.sqlite_only(reason="plants what only SQLite stores: too long, behind a NUL, or raw bytes")
    def test_the_previous_schema_stored_a_megabyte_behind_a_nul(self) -> None:
        """The defect that is **not** truncation, measured rather than argued.

        A positive prefix GLOB cannot be defeated by a NUL, so this address
        satisfied the rule as it stood and the rule said nothing at all about the
        rest of it. `length()` reports 8 for the value stored here, which is why
        no character ceiling would have caught it either.
        """
        self._at_previous()
        statement, parameters = self._server("http://x\x00" + "y" * 1_000_000)

        with engine.connect() as connection:
            connection.execute(text(statement), parameters)
            connection.commit()
            characters, stored = connection.execute(
                text("SELECT length(base_url), length(CAST(base_url AS BLOB)) FROM opds_servers")
            ).one()

        assert (characters, stored) == (8, 1_000_009)

    @pytest.mark.sqlite_only(reason="asserts the CHECK refusing what Postgres's column type refuses first")
    def test_an_address_hiding_a_payload_behind_a_nul_is_refused(self) -> None:
        """The same address against the migrated schema."""
        self._migrated()
        statement, parameters = self._server("http://x\x00" + "y" * 1_000_000)

        with engine.connect() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(text(statement), parameters)

        assert "ck_opds_servers_base_url" in str(refusal.value)

    @pytest.mark.sqlite_only(reason="asserts the CHECK refusing what Postgres's column type refuses first")
    def test_an_address_past_the_column_width_is_refused(self) -> None:
        """256 characters, one past `models.BASE_URL_MAX`, which is the width
        `String()` declares and the length the route's own model refuses beyond.
        A `String(n)` refuses nothing in SQLite, so this bound is the CHECK or it
        is nothing."""
        self._migrated()
        statement, parameters = self._server("http://x" + "y" * 248)

        with engine.connect() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(text(statement), parameters)

        assert "ck_opds_servers_base_url" in str(refusal.value)

    @pytest.mark.sqlite_only(reason="measures stored bytes with SQLite's CAST(... AS BLOB)")
    def test_the_widest_address_the_route_can_send_is_stored(self) -> None:
        """The other side of the byte arm, without which a constraint refusing
        everything would pass every case above.

        **Spent on four byte characters**, which is the widest a value of 255
        characters can be while still being the UTF-8 every writer here produces:
        999 bytes, under the byte arm rather than on it, because seven of the 255
        go on the scheme. An address of ASCII would leave three bytes of slack
        per character for a mutation to shrink the character ceiling into.

        `test_the_shipped_rule_stores_a_value_exactly_on_the_budget` is what sits
        on the byte arm; no value this column can legitimately hold does.
        """
        self._migrated()
        widest = "http://" + "\U0001f600" * 248
        statement, parameters = self._server(widest)
        assert len(widest) == 255

        with engine.connect() as connection:
            connection.execute(text(statement), parameters)
            connection.commit()
            characters, stored = connection.execute(
                text("SELECT length(base_url), length(CAST(base_url AS BLOB)) FROM opds_servers")
            ).one()

        assert (characters, stored) == (255, 999)

    @staticmethod
    def _behind_a_lead_byte(total: int) -> bytes:
        """An address of exactly `total` bytes that `length()` reads as 9.

        `x'C0'` starts a sequence SQLite counts as one character and then skips
        every continuation byte after it, however many there are, so the
        character ceiling and the NUL clause both pass whatever `total` is and
        the byte arm is the only thing left facing it.
        """
        return b"http://x\xc0" + b"\x80" * (total - 9)

    def test_a_character_ceiling_alone_would_store_a_megabyte(self) -> None:
        """Why the byte arm is here, measured rather than argued.

        **`length()` skips continuation bytes without limit**, so a character
        ceiling bounds no bytes at all once the text is not valid UTF-8, and four
        bytes per character is a property of UTF-8 rather than of this column.

        **The instrument is the shipped rule with its byte arm removed, built
        from the revision's own text rather than typed out**, which is what keeps
        it the shipped rule: a hand written copy stops being one the day another
        arm is added, and then this pair goes on passing while saying nothing
        about the byte arm. Measured by a critic: a fourth arm added to both
        copies left every case here green.
        """
        after = next(
            rule.after
            for rule in a_nul_clause_on_two_glob_rules._GLOB_RULES
            if rule.constraint == "ck_opds_servers_base_url"
        )
        arm = f"AND length(CAST(base_url AS BLOB)) <= {4 * models.BASE_URL_MAX}"
        assert after.count(arm) == 1, "the byte arm is not the text this removes"
        without_the_arm = after.replace(" " + arm, "")
        # Both directions, so the name of this case is true by construction: the
        # byte arm is gone, and the character ceiling it is about is still here.
        # Without the second, dropping that ceiling from both copies leaves this
        # green under a name and a docstring about a rule nothing carries.
        assert "AS BLOB" not in without_the_arm
        assert f"length(base_url) <= {models.BASE_URL_MAX}" in without_the_arm

        probe = create_engine("sqlite://")
        with probe.connect() as connection:
            connection.execute(
                # The interpolation is a constraint text read off the live schema, never a request value.
                text(f"CREATE TABLE probe (base_url TEXT CHECK ({without_the_arm}))")
            )
            connection.execute(
                text("INSERT INTO probe VALUES (CAST(:raw AS TEXT))"),
                {"raw": self._behind_a_lead_byte(1_000_009)},
            )

            assert connection.execute(
                text("SELECT length(base_url), length(CAST(base_url AS BLOB)) FROM probe")
            ).one() == (9, 1_000_009)

    @pytest.mark.sqlite_only(reason="asserts the CHECK refusing what Postgres's column type refuses first")
    def test_the_shipped_rule_refuses_one_byte_past_the_budget(self) -> None:
        """The boundary, so the budget is pinned rather than merely exceeded.

        **Sized off `BASE_URL_MAX` rather than written down.** A megabyte here
        would leave the number free: a critic widened the budget ninety eight
        fold in both copies and nothing went red, because anything between 1,021
        and 1,000,008 bytes was untested. This is the first value the arm
        refuses, and `test_the_widest_address_the_route_can_send_is_stored` is
        the other side.
        """
        self._migrated()
        statement, parameters = self._server("placeholder")

        with engine.connect() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(
                text(statement.replace(":url", "CAST(:url AS TEXT)")),
                {
                    **parameters,
                    "url": self._behind_a_lead_byte(4 * models.BASE_URL_MAX + 1),
                },
            )

        assert "ck_opds_servers_base_url" in str(refusal.value)

    @pytest.mark.sqlite_only(reason="plants what only SQLite stores: too long, behind a NUL, or raw bytes")
    def test_the_shipped_rule_stores_a_value_exactly_on_the_budget(self) -> None:
        """The other half of that boundary, which is what makes it one.

        Exactly `4 * BASE_URL_MAX` bytes and nine characters, so the byte arm is
        the only clause it is near, and it is **stored**. Without this the arm
        could be tightened to any number at all and only the case above would
        have to move.
        """
        self._migrated()
        statement, parameters = self._server("placeholder")

        with engine.connect() as connection:
            connection.execute(
                text(statement.replace(":url", "CAST(:url AS TEXT)")),
                {**parameters, "url": self._behind_a_lead_byte(4 * models.BASE_URL_MAX)},
            )
            connection.commit()

            assert connection.execute(
                text("SELECT length(base_url), length(CAST(base_url AS BLOB)) FROM opds_servers")
            ).one() == (9, 4 * models.BASE_URL_MAX)

    def test_the_other_rules_on_these_tables_survived_the_rebuild(self) -> None:
        """The half a batch rebuild loses if reflection missed it.

        Both tables carry rules this revision does not name, and they are only
        still there because SQLAlchemy read them back out of the DDL: the three
        siblings on `catalogue_targets`, and on `opds_servers` the credential
        key's own constraint and the UNIQUE that stops two servers sharing a
        login.

        **The `opds_servers` pair is what this case is for.** Nothing else probes
        either against a migrated database, where
        `TestTheSeededCatalogueTargetsMatchTheCode::test_a_restore_cannot_write
        _a_row_the_dataclass_would_refuse` already covers the `catalogue_targets`
        side and fails alongside this one. Measured by a critic: deleting the
        transport CHECK from its revision reddens both.
        """
        self._migrated()
        statement, parameters = self._server("https://books.example/opds")

        with engine.connect() as connection:
            connection.execute(text(statement), parameters)
            connection.commit()

        with engine.connect() as connection, pytest.raises(IntegrityError) as reused:
            connection.execute(text(statement), parameters)
        assert duplicated_key(reused.value) == ("opds_servers.credential_key",)

        with engine.connect() as connection, pytest.raises(IntegrityError) as borrowed:
            connection.execute(
                text(
                    "INSERT INTO opds_servers (name, base_url, credential_key) "
                    "VALUES ('x', 'https://books.example/opds', 'bne')"
                )
            )
        assert "ck_opds_servers_credential_key" in str(borrowed.value)

        with engine.connect() as connection, pytest.raises(IntegrityError) as transport:
            connection.execute(text("UPDATE catalogue_targets SET transport = 'ftp' WHERE source = 'oenb'"))
        assert "ck_catalogue_targets_transport" in str(transport.value)

    @pytest.mark.sqlite_only(reason="plants what only SQLite stores: too long, behind a NUL, or raw bytes")
    def test_the_envelope_rule_is_deliberately_untouched(self) -> None:
        """The third GLOB rule, and the one this revision leaves alone.

        **A NUL clause on it would bound nothing**, because at this revision
        `envelope` is `Text` with no ceiling: the value below goes to disk whole
        while the constraint reads 47 characters of it, and refusing the NUL is a
        separate call about what may be in that column at all.

        **That exclusion was the right call and was not the end of it.**
        `b8f4c1a7e309` answered the separate call with a byte ceiling derived
        from what the two routes can seal, and
        `TestTheBoundsThisRevisionPutOnBytes` is where this value is refused. So
        this case runs at its own revision rather than at head, which is what
        `_migrated` is for, and it is still the thing that would have to be
        deleted to claim a NUL clause was ever the instrument here.

        **The byte figure is derived from the value rather than written down**,
        which is not a tautology: it says SQLite stored every byte of a value it
        measured as 47 characters. A literal here was wrong on its first
        writing, at twice the true figure, because the shape it was measured
        against held 100,000 characters and this one holds 50,000.
        """
        self._migrated()
        envelope = "v2." + "a" * 40 + ".b.c\x00" + "x" * 50_000

        with engine.connect() as connection:
            connection.execute(
                text("INSERT INTO catalogue_credentials (source, envelope) VALUES ('bne', :envelope)"),
                {"envelope": envelope},
            )
            connection.commit()
            characters, stored = connection.execute(
                text("SELECT length(envelope), length(CAST(envelope AS BLOB)) FROM catalogue_credentials")
            ).one()

        assert (characters, stored) == (47, len(envelope.encode()))
        assert stored == 50_048


#: The AES-GCM authentication tag, in bytes.
#:
#: A property of the algorithm rather than of this application, which is why it
#: is the one number here that is written down: `cryptography`'s `AESGCM.encrypt`
#: appends a 128 bit tag and exposes no constant for it.
_GCM_TAG_BYTES: Final = 16


def _payloads_that_reach_credential_put() -> list[type[BaseModel]]:
    """Every request body a route hands to `credentials.put`, found rather than
    listed.

    **Derived, because a list here would be the one thing the ceiling below
    cannot afford to be wrong about.** A third route sealing a pair would not be
    in a tuple, the derived ceiling would stay where it is, and the symptom is a
    500 on somebody's deployment: exactly the failure this whole derivation
    exists to prevent. So the routers are read for the call and the call's
    enclosing handler is read for its annotated body, the shape
    `test_shelf.py`'s four passes use.

    **Two refusals rather than a filter.** A handler reaching `credentials.put`
    through a helper of its own is invisible to this and is reported by
    `test_the_walk_finds_a_call_in_every_router_that_makes_one`, which counts the
    call sites off the text; and a body this cannot resolve to a Pydantic model
    with both halves of a login is reported rather than skipped, the third answer
    every reader in this tree keeps.
    """
    import ast
    import importlib
    from pathlib import Path

    found: list[type[BaseModel]] = []
    routers = Path(__file__).resolve().parent.parent / "routers"
    for path in sorted(routers.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        module = importlib.import_module(f"routers.{path.stem}")
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            if not any(
                isinstance(call, ast.Call)
                and isinstance(call.func, ast.Attribute)
                and call.func.attr == "put"
                and isinstance(call.func.value, ast.Name)
                and call.func.value.id == "credentials"
                for call in ast.walk(node)
            ):
                continue
            for argument in (*node.args.args, *node.args.kwonlyargs):
                annotation = argument.annotation
                if not isinstance(annotation, ast.Name):
                    continue
                declared = getattr(module, annotation.id, None)
                if (
                    isinstance(declared, type)
                    and issubclass(declared, BaseModel)
                    and {"username", "password"} <= set(declared.model_fields)
                ):
                    found.append(declared)
    return found


def _credential_api_bounds() -> list[tuple[int, int]]:
    """Each of those bodies as its `(username, password)` character bounds.

    **Read off `model_fields` rather than off the source text**, the rule
    `_opds_api_bounds` states, so a bound reintroduced as a literal in any
    spelling is still the number this compares. **The smallest where a field
    carries several**, because that is the one a request meets.
    """
    bounds: list[tuple[int, int]] = []
    for schema_model in _payloads_that_reach_credential_put():
        pair: dict[str, int] = {}
        for field, info in schema_model.model_fields.items():
            for meta in info.metadata:
                ceiling = getattr(meta, "max_length", None)
                if ceiling is not None:
                    pair[field] = min(pair.get(field, ceiling), ceiling)
        bounds.append((pair["username"], pair["password"]))
    return bounds


def _widest_envelope_this_application_writes() -> int:
    """The widest `credentials.seal` can return, in bytes, recomputed.

    **Every term read off the code that produces it**, so this is a derivation
    rather than a second copy of the number: the two routes' own bounds, the
    version string, the generation tag's width in hex, the nonce's width after
    base64url, and the ciphertext's. Only the GCM tag is a literal, and it is the
    one term that belongs to the cipher rather than to this application.

    **Four bytes per character is UTF-8's widest**, and the pair is sealed as
    `username:password` encoded, so the plaintext is bounded by the characters
    the routes accept rather than by their count.
    """
    plaintext = max(4 * username + len(":") + 4 * password for username, password in _credential_api_bounds())
    ciphertext = plaintext + _GCM_TAG_BYTES
    separators = 3
    return (
        len(credentials.VERSION)
        + 2 * credentials._GENERATION_BYTES
        + len(credentials._b64(bytes(credentials._NONCE_BYTES)))
        + len(credentials._b64(bytes(ciphertext)))
        + separators
    )


#: Both walks are **imported rather than called again here**, so this file and
#: `test_dialect.py` parametrise over one object. A second call built a second
#: chain, and `test_a_revision_declares_one_to_compare` below holds `THE_SWAPS`
#: against the walk in the *other* file: measured by narrowing this file's own
#: binding, a case vanished from both selections with nothing red, and the same
#: payload one level up in `_swap_chain` reds in both. It also drops **two**
#: Alembic chain builds at collection, each re-executing every revision file,
#: since both walks build one. The Python imports were never the cost: they are
#: `sys.modules` hits. See the note beside `ADDED_RULES` for the measurement.


def _the_one_predecessor_of(revision: ModuleType) -> str:
    """A revision's `down_revision`, refused unless it is a single one.

    **Read off the revision rather than written down beside it.** A literal
    predecessor is a second copy of a fact the module already states, and a
    rebase moves the module's copy in silence: the cases would then stand the
    database up at a revision that is not this one's predecessor and compare
    `before` against a schema it never described.

    **Refused at import rather than at the first case that trips over it**,
    because `down_revision` is typed to allow a merge revision's tuple and a
    class that stands one database up at one revision has nothing to do with
    that. The narrowing is a return type rather than an assertion at the use
    site so the refusal happens once.
    """
    previous = revision.down_revision
    assert isinstance(previous, str), (
        f"{revision.revision} has no single predecessor, so a case cannot "
        f"stand the database up at one: {previous!r}"
    )
    return previous


_BOUND_THE_BYTES_PREVIOUS: Final = _the_one_predecessor_of(bound_the_bytes)


class TestEveryRuleARevisionAddsIsTheModelsRule:
    """Every `AddedRule` any revision declares, against what `models.py` says.

    **The SQLite half.** `test_dialect.py` holds the Postgres one, which is the
    division those two files have had since the second engine arrived: a
    revision writes its SQL out rather than importing a constant, so each rule
    is a fact stored twice, and these are what stand between the copies.

    **Outside `TestTheBoundsThisRevisionPutOnBytes`, and that placement is the
    whole of this class.** That class owns one revision's downgrade, so
    reaching that revision's rule table by name belongs there and stays. Not
    because every case in it is about that revision, which is true of three of
    the twenty six and is corrected at its own site. This comparison is about
    no revision in particular, and reaching by name meant that for any other
    revision **no test read an added rule's text at all**.

    **No database.** Both sides are text: the revision's `sqlite` literal, and
    what `_declared_constraint` gets out of `models.py` through `str()`, which
    `dialect.py` answers with the SQLite arm. What the migrated
    schema actually carries is `TestTheMigrationsAndTheModelsAgree`, per named
    CHECK and derived over the whole schema, and that is what stood behind the
    gap on this engine: a second revision's wrong text would have shown there
    as a wrong schema, once the revision ran, rather than here as a wrong
    literal at the line that holds it.

    **An addition a later revision swaps is a link, not an endpoint**: it is
    compared with that swap's `before` rather than with the model, by
    `test_dialect.first_swap`, which both engines' comparisons read.
    """

    @pytest.mark.parametrize(
        "added",
        [rule for _, rule in ADDED_RULES],
        ids=[f"{revision}-{rule.constraint}" for revision, rule in ADDED_RULES],
    )
    def test_the_added_rules_text_is_the_models_text(self, added: AddedRule) -> None:
        """A constraint added rather than swapped has no `before` at all, which
        is why it is a second shape and why its only text is the one being
        installed."""
        swapped = first_swap(added.constraint)
        expected = (
            " ".join(swapped.before.split())
            if swapped is not None
            else _declared_constraint(added.table, added.constraint)
        )
        assert " ".join(added.sqlite.split()) == expected

    @pytest.mark.parametrize("constraint", sorted(SWAP_CHAIN), ids=lambda constraint: constraint)
    def test_the_last_revision_to_swap_a_rule_wrote_the_models_text(self, constraint: str) -> None:
        """The swapped side of the same comparison, over every revision rather
        than one.

        **The last text in the chain and not every text**, which is the whole
        difference between this and an addition: an earlier `after` describes
        a schema the model has since moved past, and comparing it would refuse
        a correct revision. `test_dialect.py` holds the links that cover the
        earlier texts on the other engine.

        **Here because a fourth revision carrying swapped rules would
        otherwise get no SQLite comparison at all**, silently, which is the
        gap this branch closed for the added shape and left open beside it.
        The reason that was written for leaving it, that widening is a second
        ticket, is an argument about effort, and the paragraph two classes
        down now says why that is the kind of reason that does not survive.
        """
        _, rule = SWAP_CHAIN[constraint][-1]

        assert " ".join(rule.after.split()) == _declared_constraint(rule.table, rule.constraint)

    def test_a_revision_declares_one_to_compare(self) -> None:
        """Anti vacuity. The parametrisation above is over a derived
        population, and an empty one takes its cases with it: measured, by
        emptying it, pytest puts a **skip** where the case was and nothing
        fails, so the comparison stops existing rather than starts failing.

        **Which revisions the walk reaches is not armed here.** That is
        `test_dialect.py::TestTheTwoWalksOverTheRevisionsAgree`, beside the
        walk, and which added rules it finds is
        `::test_these_are_the_rules_the_revisions_add` beside the same walk.

        **The swaps are held against the same written list that file holds
        them against**, because a targeted run of one file is what this
        repository recommends while implementing, and an exact list in that
        file alone is green on exactly the narrowing it exists to catch
        whenever this is the file being run. One literal, `THE_SWAPS`, with
        an arm on each side of the import rather than a copy on each side.
        """
        assert ADDED_RULES, (
            "no revision was found to add a constraint, so the comparison "
            "above collected no cases and asserted nothing"
        )
        assert _swap_rows() == THE_SWAPS, (
            "the swaps this file is parametrised over are not the ones "
            "written down, so a case above is missing rather than failing"
        )


@pytest.mark.usefixtures("restore_schema")
class TestTheBoundsThisRevisionPutOnBytes:
    """`b8f4c1a7e309`, and the four holes it closes, which are four holes.

    Three columns had no bound on what reaches the disk and one address column
    had no rule at all. **The cases here are per constraint rather than
    parametrised over the four**, because what each arm is the last line for
    differs: on `book_identifiers` and `catalogue_credentials` the byte arm is
    the only clause a lead byte cannot walk past; on `catalogue_targets`' two
    index columns the charset rule refuses a lead byte already and the new arm
    is a bound on **size**, which nothing stated; and on
    `catalogue_targets.base_url` every arm is new.

    **Saying that plainly is the point.** A probe pushing a lead byte at the
    index columns would be refused by the charset rule and would read as
    evidence about an arm it never reached, which is the shape
    `TestTheGlobRulesThatLearnedAboutNul` was written to avoid: a refusal at head
    alone says nothing about which clause did the refusing.

    **Against the migrated schema**, which is the copy that refuses a row:
    `main.py` calls `init_db()` at import and `conftest` imports it first, so
    `create_all` builds nothing and a `CheckConstraint` in `models.py` is
    installed by no run at all.

    **This revision's rule tables are reached by name here, and the reason is
    per case rather than per class.** A first version of this paragraph said
    every case in the class is about this revision, which is true of three of
    the twenty six: most stand the database up at head and probe a column, and
    eight touch no database at all. What the by name reach has to be justified
    for is the five places that read `_SWAPPED` or `_ADDED`, and they do not
    share one reason:

    * `test_the_downgrade_puts_each_rule_back` and
      `test_the_downgrade_takes_the_added_rule_away` stand the database up at
      `PREVIOUS`, this revision's own predecessor, and run this `downgrade()`.
      A downgrade has no meaning away from the revision that owns it, and a
      walk would hand these rules no run in scope installs.
    * `test_the_model_is_the_rule_a_migrated_database_carries` runs at head,
      where `TestTheMigrationsAndTheModelsAgree` already compares every named
      CHECK over the whole schema, so its reason is not the revision at all:
      it is **the instrument**. It reads the DDL SQLite stored, where the
      derived comparison reads SQLAlchemy's parse of it, and two readings of
      one artefact are what say a parser that stopped recognising a clause is
      a parser and not a schema change.
    * `_drop_the_scratch_tables` cleans up after this class's own failed
      rebuild, so the tables it must drop are this revision's.
    * `test_the_revisions_text_is_the_models_text` is this revision's own
      witness that its `after` is what the model declares. The general form of
      it, over every revision's chain, is
      `TestEveryRuleARevisionAddsIsTheModelsRule::test_the_last_revision_to_swap_a_rule_wrote_the_models_text`
      above, which is where a fourth revision carrying swapped rules is picked
      up. This one stays because it is keyed on the revision rather than on the
      chain, and it reds if this revision stops being the last to touch its own
      three.

    The comparisons that are about no revision in particular walk instead:
    `TestEveryRuleARevisionAddsIsTheModelsRule` above for the added text on
    this engine, and `test_dialect.py` for the Postgres texts.
    """

    #: Read off the revision rather than written down. `down_revision` is the
    #: fact every case here depends on, and a literal beside it is a second
    #: copy that a rebase moves in silence: the cases would then stand the
    #: database up at a revision that is not this one's predecessor and compare
    #: `before` against a schema it never described.
    PREVIOUS: Final = _BOUND_THE_BYTES_PREVIOUS

    @staticmethod
    def _migrated() -> None:
        at_head()

    @staticmethod
    def _at_previous() -> None:
        at_revision(TestTheBoundsThisRevisionPutOnBytes.PREVIOUS)

    @staticmethod
    def _behind_a_lead_byte(prefix: bytes, total: int) -> bytes:
        """`prefix`, then a value of exactly `total` bytes that `length()` reads
        as `prefix` plus one.

        `x'C0'` starts a sequence SQLite counts as one character and then skips
        every continuation byte after it, however many there are, so every
        character arm in the constraint passes whatever `total` is and the byte
        arm is the only thing left facing it.
        """
        return prefix + b"\xc0" + b"\x80" * (total - len(prefix) - 1)

    @staticmethod
    def _drop_the_scratch_tables() -> None:
        """What a failed upgrade leaves behind, removed.

        **The scratch table a failed rebuild leaves is not the one that
        failed.** Measured 2026-09-20: a row that stops this revision's **last**
        operation leaves `_alembic_tmp_book_identifiers`, from its **first**. A
        first version of this dropped the failing table's alone and nine cases
        later in this module died on "table already exists", which reads like a
        different fault: `drop_everything` works from `Base.metadata` and no
        scratch table is in a model. An operator retrying the upgrade meets the
        same thing, which is why the revision says to drop it.

        **Derived from the revision rather than named**, because which one is
        left is an artefact of where the transaction ends rather than a rule:
        naming a table here would be a guess that was already wrong once.

        **In a `finally`**, because a failed assertion would otherwise leak the
        table and poison every later case in the module, which is the confusion
        this exists to prevent rather than to cause.
        """
        rebuilt = {rule.table for rule in bound_the_bytes._SWAPPED} | {
            added.table for added in bound_the_bytes._ADDED
        }
        with engine.connect() as connection:
            for table_name in sorted(rebuilt):
                connection.execute(text(f"DROP TABLE IF EXISTS _alembic_tmp_{table_name}"))
            connection.commit()

    @staticmethod
    def _raw(statement: str, value: bytes, **other: object) -> None:
        """One insert or update whose bound value is raw bytes rather than text.

        The probes below are not Python strings: they are not valid UTF-8, which
        is the whole of the point, so they go in as `CAST(x'...' AS TEXT)`.
        """
        with engine.connect() as connection:
            connection.execute(
                text(statement.replace(":raw", f"CAST(x'{value.hex()}' AS TEXT)")),
                other,
            )
            connection.commit()

    # ── the two copies of each rule ────────────────────────────────────────

    @pytest.mark.parametrize("rule", bound_the_bytes._SWAPPED, ids=lambda rule: rule.constraint)
    def test_the_revisions_text_is_the_models_text(self, rule: SwappedRule) -> None:
        """The revision writes its SQL out rather than importing from `models`,
        so the two copies are a fact stored twice and this is what stands
        between them.

        The `before` half is not compared: it describes the schema the revision
        found, which by definition is no longer the one `models.py` declares.
        `test_the_downgrade_puts_each_rule_back` is what holds that half.
        """
        assert " ".join(rule.after.split()) == self._declared(rule.table, rule.constraint)

    _declared = staticmethod(_declared_constraint)

    @pytest.mark.parametrize(
        ("table_name", "constraint"),
        [(rule.table, rule.constraint) for rule in bound_the_bytes._SWAPPED]
        + [(added.table, added.constraint) for added in bound_the_bytes._ADDED],
        ids=lambda value: value,
    )
    @pytest.mark.sqlite_only(reason="reads the DDL SQLite keeps in sqlite_master")
    def test_the_model_is_the_rule_a_migrated_database_carries(
        self, table_name: str, constraint: str
    ) -> None:
        """The model's copy against the DDL, as an equality rather than a
        containment.

        `_installed_check` is reused rather than copied because it reads the
        constraint's own parentheses: a containment passes an installed rule
        that appends to the model's, and it passed a dropped floor once already.
        """
        self._migrated()

        installed = TestEveryTextCeilingIsInstalledWithItsByteArm._installed_check(constraint)

        assert installed == self._declared(table_name, constraint)

    @pytest.mark.parametrize("rule", bound_the_bytes._SWAPPED, ids=lambda rule: rule.constraint)
    @pytest.mark.sqlite_only(reason="reads the DDL SQLite keeps in sqlite_master")
    def test_the_downgrade_puts_each_rule_back(self, rule: SwappedRule) -> None:
        """`downgrade()` run rather than read, with `before` checked against a
        schema this revision did not write.

        **The order of the assertions is the test.** Running the downgrade and
        comparing the result with `before` is a tautology, since `downgrade()`
        installs `before`. What breaks the circle is asking the **previous**
        schema whether `before` is what this revision found.
        """
        from alembic import command

        self._at_previous()
        installed = TestEveryTextCeilingIsInstalledWithItsByteArm._installed_check

        assert installed(rule.constraint) == " ".join(rule.before.split())

        schema.upgrade_to_head()
        assert installed(rule.constraint) == " ".join(rule.after.split())

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert installed(rule.constraint) == " ".join(rule.before.split())

    @pytest.mark.parametrize("added", bound_the_bytes._ADDED, ids=lambda added: added.constraint)
    @pytest.mark.sqlite_only(reason="reads the DDL SQLite keeps in sqlite_master")
    def test_the_downgrade_takes_the_added_rule_away(self, added: AddedRule) -> None:
        """The other direction of an addition, which is a removal rather than a
        narrower rule. A downgrade leaving it behind would hand a rolled back
        deployment a constraint from a release it no longer runs."""
        from alembic import command

        self._at_previous()
        constraint = added.constraint
        assert f"CONSTRAINT {constraint} CHECK (" not in (
            TestEveryTextCeilingIsInstalledWithItsByteArm._installed()
        )

        schema.upgrade_to_head()
        assert TestEveryTextCeilingIsInstalledWithItsByteArm._installed_check(constraint)

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert f"CONSTRAINT {constraint} CHECK (" not in (
            TestEveryTextCeilingIsInstalledWithItsByteArm._installed()
        )

    # ── book_identifiers.value: the budget that makes the ceiling exact ────

    @staticmethod
    def _an_instance() -> int:
        with engine.connect() as connection:
            book_at_head(connection, "A book", ownership="owned")
            connection.commit()
            instance_id = connection.execute(text("SELECT instance_id FROM books")).scalar()
        assert isinstance(instance_id, int)
        return instance_id

    @pytest.mark.sqlite_only(reason="asserts the CHECK refusing what Postgres's column type refuses first")
    def test_an_identifier_behind_a_lead_byte_is_refused_at_the_budget(self) -> None:
        """The class the character ceiling and the NUL clause both admit.

        One `x'C0'` and its continuation bytes are one counted character and as
        many bytes as somebody writes, and there is no NUL for `instr` to find,
        so this value satisfies every clause on the column except the one this
        revision added. **Sized at one byte past the budget rather than at some
        large number**, so a mutation shrinking the multiplier is still refused
        here and has to be caught by the acceptance case instead.
        """
        self._migrated()
        instance = self._an_instance()
        budget = 4 * models.BOOK_IDENTIFIER_MAX

        with pytest.raises(IntegrityError) as refusal:
            self._raw(
                "INSERT INTO book_identifiers (instance_id, scheme, value) VALUES (:instance, 'asin', :raw)",
                self._behind_a_lead_byte(b"", budget + 1),
                instance=instance,
            )

        assert "ck_book_identifiers_bounds" in str(refusal.value)

    # **The acceptance side of this budget is not here**, and copying it would
    # be the same fact in a second home:
    # `TestTheIdentifierBoundsSurvivedIntoTheMigration::test_a_nul_free_value_on
    # _the_boundary_is_taken` already stores sixty four byte characters at head,
    # which is 240 bytes and exactly the budget, so tightening the arm by one
    # byte reddens there.

    # ── catalogue_targets: two index columns and an address ────────────────

    @pytest.mark.sqlite_only(reason="asserts the CHECK refusing what Postgres's column type refuses first")
    @pytest.mark.parametrize("column", ["isbn_index", "title_index"])
    def test_an_index_name_past_the_bound_is_refused(self, column: str) -> None:
        """**ASCII rather than a lead byte, and the reason is this class's
        docstring.** The charset rule refuses anything outside `[A-Za-z0-9._]`
        already, so a wide value would be refused by a clause that was always
        there and would say nothing about this one. What was missing on these two
        columns was any bound on size at all, and this is the first value the new
        one refuses.
        """
        self._migrated()

        with engine.connect() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(
                text(f"UPDATE catalogue_targets SET {column} = :value WHERE source = 'oenb'"),
                {"value": "a" * (models.TARGET_INDEX_MAX + 1)},
            )

        assert "ck_catalogue_targets_indexes" in str(refusal.value)

    @pytest.mark.parametrize("column", ["isbn_index", "title_index"])
    @pytest.mark.sqlite_only(reason="measures stored bytes with SQLite's CAST(... AS BLOB)")
    def test_an_index_name_exactly_on_the_bound_is_stored(self, column: str) -> None:
        """The other side, and the measurement that says the two units are one
        number on this column: the charset rule admits only characters SQLite
        stores in one byte, so a value at the bound in characters is at the bound
        in bytes."""
        self._migrated()
        widest = "a" * models.TARGET_INDEX_MAX

        with engine.connect() as connection:
            connection.execute(
                text(f"UPDATE catalogue_targets SET {column} = :value WHERE source = 'oenb'"),
                {"value": widest},
            )
            connection.commit()
            counted, stored = connection.execute(
                text(
                    f"SELECT length({column}), length(CAST({column} AS BLOB)) "
                    "FROM catalogue_targets WHERE source = 'oenb'"
                )
            ).one()

        assert (counted, stored) == (models.TARGET_INDEX_MAX, models.TARGET_INDEX_MAX)

    @pytest.mark.sqlite_only(reason="asserts the CHECK refusing what Postgres's column type refuses first")
    @pytest.mark.parametrize(
        ("value", "why"),
        [
            ("file:///etc/passwd", "a scheme no sync may fetch"),
            ("gopher://example.invalid/0", "a scheme no sync may fetch"),
            ("https://", "a prefix with nothing after it"),
            ("x" * 300, "no scheme at all"),
            # **The only case that reaches the character ceiling.** The row
            # above fails the scheme rule first, so without this one deleting
            # `length(base_url) <= 255` from both copies left the whole suite
            # green: measured before this row existed. 258 characters, 258
            # bytes, a scheme the rule admits and no NUL, so the ceiling is the
            # only clause facing it.
            ("https://" + "x" * 250, "past the character ceiling, scheme and all"),
        ],
    )
    def test_an_address_this_column_never_had_a_rule_for_is_refused(self, value: str, why: str) -> None:
        """The address rule, which this table carried none of.

        The sibling column has refused these since `b7d4e6f01a95`; this one
        accepted every row an archive named. Each case is a different clause, so
        deleting any one of the four reddens a named row rather than a count.
        """
        self._migrated()

        with engine.connect() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(
                text("UPDATE catalogue_targets SET base_url = :value WHERE source = 'oenb'"),
                {"value": value},
            )

        assert "ck_catalogue_targets_base_url" in str(refusal.value), why

    @pytest.mark.sqlite_only(reason="asserts the CHECK refusing what Postgres's column type refuses first")
    def test_an_address_hiding_a_payload_behind_a_nul_is_refused(self) -> None:
        """`instr` is what makes the character ceiling readable here, exactly as
        on the sibling column: without it `length()` stops at the NUL and the
        ceiling is a rule about the prefix."""
        self._migrated()

        with engine.connect() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(
                text("UPDATE catalogue_targets SET base_url = :value WHERE source = 'oenb'"),
                {"value": "http://x\x00" + "y" * 5_000},
            )

        assert "ck_catalogue_targets_base_url" in str(refusal.value)

    @pytest.mark.sqlite_only(reason="asserts the CHECK refusing what Postgres's column type refuses first")
    def test_an_address_behind_a_lead_byte_is_refused_at_the_budget(self) -> None:
        """The value neither the prefix nor the character ceiling can see.

        `length()` reads 9 whatever follows the lead byte and there is no NUL for
        `instr` to find, so the byte arm is the only clause facing it. Sized off
        `TARGET_BASE_URL_MAX` rather than written down: anything between the
        budget and a megabyte would otherwise be untested, which is the hole a
        critic drove a ninety eight fold widening through on the sibling column.
        """
        self._migrated()
        budget = 4 * models.TARGET_BASE_URL_MAX

        with pytest.raises(IntegrityError) as refusal:
            self._raw(
                "UPDATE catalogue_targets SET base_url = :raw WHERE source = 'oenb'",
                self._behind_a_lead_byte(b"http://x", budget + 1),
            )

        assert "ck_catalogue_targets_base_url" in str(refusal.value)

    @pytest.mark.sqlite_only(reason="plants what only SQLite stores: too long, behind a NUL, or raw bytes")
    def test_an_address_exactly_on_the_byte_budget_is_stored(self) -> None:
        """The other half of that boundary, which is what makes it one. Without
        it the arm could be tightened to any number at all and only the case
        above would have to move."""
        self._migrated()
        budget = 4 * models.TARGET_BASE_URL_MAX

        self._raw(
            "UPDATE catalogue_targets SET base_url = :raw WHERE source = 'oenb'",
            self._behind_a_lead_byte(b"http://x", budget),
        )

        with engine.connect() as connection:
            assert connection.execute(
                text(
                    "SELECT length(base_url), length(CAST(base_url AS BLOB)) "
                    "FROM catalogue_targets WHERE source = 'oenb'"
                )
            ).one() == (9, budget)

    @pytest.mark.sqlite_only(reason="measures stored bytes with SQLite's CAST(... AS BLOB)")
    def test_the_widest_address_the_roster_can_hold_is_stored(self) -> None:
        """The acceptance side in characters, which the lead byte cases are not.

        255 characters of four bytes behind the scheme is the widest **valid**
        address the ceiling admits, and it is 999 bytes rather than 1,020: seven
        of its characters go on `http://` and are one byte each. So this holds
        the character ceiling from below and the case above holds the byte
        budget, and neither number can be moved without one of them going red.
        This is the pair `ck_opds_servers_base_url` carries on the sibling
        column.

        **That the eleven seeded rows pass is not asserted here.**
        `TestTheSeededCatalogueTargetsMatchTheCode::test_every_seeded_row_says
        _what_the_constant_says` compares every field of all eleven against a
        migrated head, so a seeded address this rule refused would fail the boot
        that writes it.
        """
        self._migrated()
        widest = "http://" + "\U0001f600" * 248
        assert len(widest) == models.TARGET_BASE_URL_MAX

        with engine.connect() as connection:
            connection.execute(
                text("UPDATE catalogue_targets SET base_url = :value WHERE source = 'oenb'"),
                {"value": widest},
            )
            connection.commit()

            assert connection.execute(
                text(
                    "SELECT length(base_url), length(CAST(base_url AS BLOB)) "
                    "FROM catalogue_targets WHERE source = 'oenb'"
                )
            ).one() == (models.TARGET_BASE_URL_MAX, 999)

    # ── catalogue_credentials.envelope: the ceiling, derived ───────────────

    def test_the_ceiling_is_what_the_two_routes_can_produce(self) -> None:
        """The constant against a derivation of it, so widening a route's bound
        fails here rather than at a 500 on somebody's deployment.

        **This is the rule that keeps the number honest.** `models.py` cannot
        import `schemas/settings.py`, so the ceiling is a literal there with its
        arithmetic in a comment, and a comment does not fail. Every term of the
        derivation is read off the code that produces it: see
        `_widest_envelope_this_application_writes`.
        """
        assert _widest_envelope_this_application_writes() == (models.CATALOGUE_ENVELOPE_MAX_BYTES)

    def test_the_derivation_is_what_seal_actually_returns(self) -> None:
        """The arithmetic against the function, rather than against itself.

        **Without this the helper and the constant agree and both can be
        wrong**: the helper rebuilds `seal`'s layout by hand, so a field added to
        an envelope would move the real width and neither number. This calls
        `credentials.seal` with the widest pair the routes admit and the key
        material directly, which needs no key source and no fixture.

        The four part shape is asserted beside the total, because a total alone
        passes on two errors that cancel.

        **`key=len`, because a bare `max` over strings is lexicographic**, which
        is not the criterion the helper uses and is not the criterion this is
        about. It picks the right pair today by accident, measured, and the two
        part company the moment a route's pair changes shape.
        """
        widest = max(
            (
                "\U0001f600" * username + ":" + "\U0001f600" * password
                for username, password in _credential_api_bounds()
            ),
            key=len,
        )

        envelope = credentials.seal(b"\x01" * 32, "dnb", "https://services.dnb.de/sru/dnb", widest)

        assert len(envelope.encode()) == models.CATALOGUE_ENVELOPE_MAX_BYTES
        assert [len(part) for part in envelope.split(".")] == [
            len(credentials.VERSION),
            2 * credentials._GENERATION_BYTES,
            len(credentials._b64(bytes(credentials._NONCE_BYTES))),
            models.CATALOGUE_ENVELOPE_MAX_BYTES
            - len(credentials.VERSION)
            - 2 * credentials._GENERATION_BYTES
            - len(credentials._b64(bytes(credentials._NONCE_BYTES)))
            - len("..."),
        ]

    def test_the_walk_finds_a_call_in_every_router_that_makes_one(self) -> None:
        """The premise `_payloads_that_reach_credential_put` rests on.

        It reads a handler's own annotated body, so a route that sealed a pair
        through a helper of its own would be invisible to it and the ceiling
        would go on being derived from one route fewer. This counts the call
        sites off the text and asks for a payload from each.

        **Counted rather than named**, because a list of route names is the
        enumeration this repository keeps replacing; what has to hold is that
        every call the routers make was reached.
        """
        import ast
        from pathlib import Path

        routers = Path(__file__).resolve().parent.parent / "routers"
        call_sites = sum(
            1
            for path in routers.glob("*.py")
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "put"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "credentials"
        )

        assert call_sites, "no router calls `credentials.put`, so this walk is vacuous"
        assert len(_payloads_that_reach_credential_put()) == call_sites

    def test_no_router_reaches_the_module_by_a_name_this_walk_cannot_see(
        self,
    ) -> None:
        """The hole the count above cannot cover, closed as a rule.

        **Both halves key on the spelling `credentials.put`**, so an import that
        renames it hides a route from the resolver **and** from the counter at
        once and the count passes `0 == 0`. Measured by a critic against mutated
        copies of a router: `Annotated[...]` and a helper are both caught, and
        `from credentials import put` and `import credentials as creds` are both
        silent. The ceiling comparison is only a partial backstop, catching a
        hidden route when it is the **widest** one and not when it is narrower.

        **A rule rather than another pattern**, which is this repository's own
        answer to a guard that needs one more spelling: a router may reach this
        module as `import credentials` and no other way. `routers/opds.py`
        already imports `Credential` and `origin_of` by name, so what is refused
        is `put` among them, and any aliasing of the module itself.
        """
        import ast
        from pathlib import Path

        routers = Path(__file__).resolve().parent.parent / "routers"
        offenders: list[str] = []
        for path in sorted(routers.glob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom) and node.module == "credentials":
                    offenders += [
                        f"{path.name}: `from credentials import {alias.name}`"
                        for alias in node.names
                        if alias.name == "put"
                    ]
                if isinstance(node, ast.Import):
                    offenders += [
                        f"{path.name}: `import credentials as {alias.asname}`"
                        for alias in node.names
                        if alias.name == "credentials" and alias.asname
                    ]

        assert not offenders, (
            "the ceiling on `catalogue_credentials.envelope` is derived from the "
            "routes that call `credentials.put`, and this walk finds them by that "
            "spelling. A router reaching the module by another name is a route "
            f"the ceiling is not derived from: {offenders}"
        )

    def test_nothing_outside_the_routers_seals_a_pair(self) -> None:
        """The other premise: the walk looks in `routers/` only.

        The counter above reads the same directory, so neither can tell you the
        walk is looking in the wrong place. A `credentials.put` in `backup.py` or
        `settings_store.py` would be invisible to both, and its pair would be
        bounded by nothing at all.

        `credentials.py` itself is excluded, being where the function lives.

        **`application_modules()` rather than a walk of this file's own**, which is
        the rule `test_house_rules.py` owns and which a first version of this
        broke: a module that recurses `backend/` and decides for itself what
        vendored means reads the pipeline's dependency cache as ours, green where
        it is written and red where it is trusted. That walk already drops the
        tests and the migrations, so this only has to drop the routers.
        """
        import ast

        elsewhere: list[str] = []
        for path in application_modules():
            if path.parent.name == "routers" or path.name == "credentials.py":
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "put"
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "credentials"
                ):
                    elsewhere.append(str(path.relative_to(BACKEND)))

        assert elsewhere == [], (
            "these seal a credential outside the routers, where the walk that "
            f"derives the envelope ceiling does not look: {sorted(set(elsewhere))}"
        )

    def test_the_two_address_columns_answer_with_the_same_number(self) -> None:
        """`TARGET_BASE_URL_MAX`'s whole argument, which was prose until now.

        It says the two address columns in this schema must not answer the same
        question with two numbers, then writes the number a second time three
        hundred lines from the first. A docstring cannot fail; this can.
        """
        assert models.TARGET_BASE_URL_MAX == models.BASE_URL_MAX

    @pytest.mark.parametrize("column", ["isbn_index", "title_index"])
    def test_the_index_bound_is_the_declared_width(self, column: str) -> None:
        """The one mutation that can part the declared width from the bound.

        **Narrow, and named rather than dressed up.** The column is declared
        `String(TARGET_INDEX_MAX)` and the constraint is built from the same
        constant, so the two are one number by construction; what this catches is
        a literal re-introduced in the column declaration, which is how
        `base_url` was written until this change. It is not evidence that the
        constraint says 64, which is
        `test_the_revisions_text_is_the_models_text`'s job.

        **These two are bounded in bytes and not in characters**, so the house
        rule over character ceilings never sees them, and the alternative was
        measured: adding `length(col) <= 64` beside the byte arm puts the
        constraint back in that rule's class and the rule then demands a budget
        of **256**, four times the true bound, because it cannot read a
        confinement wrapped in `(col = '' OR ...)`. `docs/decisions.md` carries
        the measurement.
        """
        declared = Base.metadata.tables["catalogue_targets"].c[column].type
        assert isinstance(declared, String)

        assert declared.length == models.TARGET_INDEX_MAX

    @pytest.mark.sqlite_only(reason="measures stored bytes with SQLite's CAST(... AS BLOB)")
    def test_the_widest_envelope_the_routes_can_write_is_stored(self) -> None:
        """The acceptance side, at exactly the ceiling rather than under it.

        Built in the shape `credentials.seal` returns, `<version>.<generation>.
        <nonce>.<ciphertext>`, at the width that derivation gives, so a bound
        tightened by one byte refuses a credential an admin could have typed and
        this goes red.
        """
        self._migrated()
        # Everything but the ciphertext, built from the same terms the
        # derivation reads rather than from its total: a literal for the header's
        # width here would be the one number in this file nobody could re-derive.
        header = ".".join(
            (
                credentials.VERSION,
                "a" * (2 * credentials._GENERATION_BYTES),
                credentials._b64(bytes(credentials._NONCE_BYTES)),
            )
        )
        ciphertext = models.CATALOGUE_ENVELOPE_MAX_BYTES - len(header) - len(".")
        widest = f"{header}.{'c' * ciphertext}"
        assert len(widest.encode()) == models.CATALOGUE_ENVELOPE_MAX_BYTES

        with engine.connect() as connection:
            connection.execute(
                text("INSERT INTO catalogue_credentials (source, envelope) VALUES ('bne', :envelope)"),
                {"envelope": widest},
            )
            connection.commit()

            assert (
                connection.execute(
                    text("SELECT length(CAST(envelope AS BLOB)) FROM catalogue_credentials")
                ).scalar()
                == models.CATALOGUE_ENVELOPE_MAX_BYTES
            )

    def test_an_envelope_behind_a_lead_byte_is_refused_at_the_ceiling(self) -> None:
        """One byte past the ceiling, in the shape that satisfies every other
        clause this constraint carries.

        The prefix keeps `length()` at 48, which clears the floor of 40, and the
        two dots after it keep the shape `GLOB` matches, so the byte arm is the
        only clause left. **That matters more here than elsewhere**: the floor and
        the shape share this constraint's name, so a refusal by name would
        otherwise be evidence about whichever clause happened to fire.
        """
        self._migrated()
        prefix = b"v2." + b"a" * 40 + b".b.c"

        with pytest.raises(IntegrityError) as refusal:
            self._raw(
                "INSERT INTO catalogue_credentials (source, envelope) VALUES ('bne', :raw)",
                self._behind_a_lead_byte(prefix, models.CATALOGUE_ENVELOPE_MAX_BYTES + 1),
            )

        assert "ck_catalogue_credentials_envelope" in str(refusal.value)

    @pytest.mark.sqlite_only(reason="asserts the CHECK refusing what Postgres's column type refuses first")
    def test_the_value_the_previous_revision_stored_whole_is_now_refused(
        self,
    ) -> None:
        """The exact value `a6d3f92c7b14` recorded going to disk, at head.

        `TestTheGlobRulesThatLearnedAboutNul::test_the_envelope_rule_is
        _deliberately_untouched` stores it at that revision, 50,048 bytes with
        `length()` reporting 47, and names this class as where it stops. Without
        this case that sentence pointed at nothing: the boundary pair below is a
        different shape at 2,826 bytes, and a reader would have taken a promise.
        """
        self._migrated()
        envelope = "v2." + "a" * 40 + ".b.c\x00" + "x" * 50_000

        with engine.connect() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(
                text("INSERT INTO catalogue_credentials (source, envelope) VALUES ('bne', :envelope)"),
                {"envelope": envelope},
            )

        assert "ck_catalogue_credentials_envelope" in str(refusal.value)

    @pytest.mark.sqlite_only(reason="plants what only SQLite stores: too long, behind a NUL, or raw bytes")
    def test_a_nul_carrying_envelope_under_the_ceiling_is_capped_not_refused(
        self,
    ) -> None:
        """What the ceiling does to a NUL, pinned rather than described.

        **It bounds what a NUL can hide; it does not stop the hiding.** This
        value is 2,825 bytes with `length()` reporting 47 and it is **stored**,
        so a reader who takes "the byte count answers the NUL" to mean the column
        refuses a smuggled payload is wrong, and this is what says so.

        **That is the accepted outcome rather than an oversight.** Refusing the
        byte here would be a new rule about the column's contents, and a row
        carrying one is already inert. **By the generation tag rather than by the
        base64, on this value**: `unseal` reads the tag before it decodes
        anything and this one is forty `a`, so it raises `WrongKeyGeneration`. A
        row that got past the tag would be caught one step later, `unseal`
        catching `ValueError` and `binascii.Error` being one. Either way it is an
        unreadable credential and not a 500. This is
        `TestEveryTextCeilingIsInstalledWithItsByteArm::test_a_nul_carrying
        _value_under_the_byte_budget_is_stored`'s rule on a second column.
        """
        self._migrated()
        prefix = "v2." + "a" * 40 + ".b.c\x00"
        smuggled = prefix + "x" * (models.CATALOGUE_ENVELOPE_MAX_BYTES - len(prefix))

        with engine.connect() as connection:
            connection.execute(
                text("INSERT INTO catalogue_credentials (source, envelope) VALUES ('bne', :envelope)"),
                {"envelope": smuggled},
            )
            connection.commit()

            assert connection.execute(
                text("SELECT length(envelope), length(CAST(envelope AS BLOB)) FROM catalogue_credentials")
            ).one() == (47, models.CATALOGUE_ENVELOPE_MAX_BYTES)

    @pytest.mark.sqlite_only(reason="asserts the CHECK refusing what Postgres's column type refuses first")
    def test_a_blob_walks_every_glob_rule_and_not_the_byte_arm(self) -> None:
        """The storage class the charset rules cannot see, and the arm that can.

        **`GLOB` with a BLOB left operand never matches**, measured on sqlite
        3.46.1 and 3.50.4, so a refusal written `NOT GLOB` is satisfied by any
        blob at all and the confinement on these index columns is a claim about
        the TEXT storage class rather than about the column. `length()` on a blob
        counts bytes, so the arm this revision added is the one clause that still
        binds, and it is what refuses this value.

        **Nothing can write one today** and that is a fact about the writer:
        `backup.restore` binds `_parse_row`'s output from a strictly parsed JSON
        manifest, so every value it inserts is a `str`. Recorded here because the
        rule that clears these ceilings reads the charset clause, and what that
        clause is worth depends on a storage class nothing else states.
        """
        self._migrated()
        blob = b" " * (models.TARGET_INDEX_MAX + 1)

        with engine.connect() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(
                text(f"UPDATE catalogue_targets SET isbn_index = x'{blob.hex()}' WHERE source = 'oenb'")
            )

        assert "ck_catalogue_targets_indexes" in str(refusal.value)

    @pytest.mark.sqlite_only(reason="plants what only SQLite stores: too long, behind a NUL, or raw bytes")
    def test_the_same_shape_one_byte_under_the_ceiling_is_stored(self) -> None:
        """The boundary from below, and the case that says the refusal above is
        the byte arm and not the shape or the floor: the two values differ by one
        continuation byte and by nothing else."""
        self._migrated()
        prefix = b"v2." + b"a" * 40 + b".b.c"

        self._raw(
            "INSERT INTO catalogue_credentials (source, envelope) VALUES ('bne', :raw)",
            self._behind_a_lead_byte(prefix, models.CATALOGUE_ENVELOPE_MAX_BYTES),
        )

        with engine.connect() as connection:
            assert connection.execute(
                text("SELECT length(envelope), length(CAST(envelope AS BLOB)) FROM catalogue_credentials")
            ).one() == (48, models.CATALOGUE_ENVELOPE_MAX_BYTES)

    # ── what the upgrade does to a row that is already there ───────────────

    def test_the_upgrade_refuses_a_row_the_new_rule_cannot_hold(self) -> None:
        """The revision's own account of what it does to existing rows.

        It says "nothing, or it refuses to run", which is a claim about a batch
        rebuild being `INSERT INTO new SELECT FROM old` with the new CHECK
        applied to the copy. Prose is the weakest rung, so this runs it: an
        address `a6d3f92c7b14` accepts is planted, and the upgrade fails on it by
        name.

        **The row is one no application path can write**, which is why refusing
        is right rather than a hazard: `main.seed_catalogue_targets` writes
        `targets.SEEDED`, whose eleven addresses are all `http` or `https`, and
        the only other writer is a restore of an archive somebody edited by hand.
        """
        self._at_previous()
        with engine.connect() as connection:
            connection.execute(
                text("UPDATE catalogue_targets SET base_url = 'file:///etc/passwd' WHERE source = 'oenb'")
            )
            connection.commit()

        try:
            with pytest.raises(IntegrityError) as refusal:
                schema.upgrade_to_head()

            assert "ck_catalogue_targets_base_url" in str(refusal.value)
        finally:
            self._drop_the_scratch_tables()


def _confinement_armed_constraints() -> dict[str, str]:
    """Every CHECK in `Base.metadata` that names a NUL and carries no byte arm.

    **The complement of `_byte_armed_constraints`, derived from the same two
    tokens**, so between them the two functions cover every constraint in this
    schema that says anything about how a value is encoded, and neither can be
    the one that quietly holds none.

    A ceiling cleared by a **byte arm** is held three times: by
    `test_the_model_is_the_constraint_the_revision_installs` and
    `test_every_byte_armed_constraint_has_a_behavioural_case`, both of which key
    on `AS BLOB`, and by the expression comparison in
    `TestTheMigrationsAndTheModelsAgree`, which keys on nothing and reads every
    constraint there is.
    A ceiling cleared by the other arm the house rule accepts, a
    NUL clause beside a charset rule confining the value to one byte per
    character, carries no `AS BLOB` and got neither: `ck_catalogue_credentials
    _source` and `ck_opds_servers_credential_key`, the two columns holding a
    sealed credential's key, rested on text alone.
    """
    return {
        name: declared
        for name, (_, declared) in _declared_checks().items()
        if _A_NUL_CLAUSE.search(declared) and not _A_BYTE_ARM.search(declared)
    }


#: One row per confinement armed constraint: the table, the column the arm is
#: about, what a row needs beside it, what the probe value must start with, and
#: the prefix a legitimate value at the ceiling is padded out from.
#:
#: **Fixtures rather than a register.** Which constraints are in the class is
#: derived above; what an insert into that table needs is not derivable, so it is
#: written out and the equality in
#: `test_every_confinement_armed_constraint_has_a_behavioural_case` is what stops
#: a new one inheriting a rule that cannot see it.
#:
#: **The widest value is built rather than written**, the rule `_TEXT_CEILINGS`
#: states at its own site: a probe carrying the number the constraint states
#: would agree with a constraint that had drifted. The pad is read off the
#: column's `String(n)`, so widening either column moves the boundary case with
#: it rather than leaving it short.
#:
#: **The prefix is what makes the refusal attributable**, and it is the column's
#: other rules rather than decoration. Both constraints name one column and
#: several clauses, so a refusal by constraint name says nothing about which
#: clause fired: a bare lead byte at `opds_servers.credential_key` fails
#: `GLOB 'opds-*'` as well as the charset rule, and would have read as evidence
#: about an arm it never reached. `opds-` in front of it satisfies every clause
#: but the one under test. `catalogue_credentials.source` has no prefix rule and
#: takes an empty one, which is the difference stated rather than a column left
#: blank.
def _as_core_writes_it(table_name: str, row: dict[str, object]) -> dict[str, object]:
    """`row` with every scalar Python side default a Core insert would add.

    A raw `INSERT` gets only the server defaults, so a row that lands through
    `Table.insert()` can fail a raw one on a NOT NULL column for a reason that is
    not the clause under test.
    """
    defaults = {
        column.name: column.default.arg
        for column in Base.metadata.tables[table_name].columns
        if isinstance(column.default, ScalarElementColumnDefault)
    }
    return defaults | row


_CONFINEMENT_PROBES: Final[tuple[tuple[str, str, str, dict[str, object], bytes, str], ...]] = (
    (
        "ck_catalogue_credentials_source",
        "catalogue_credentials",
        "source",
        {"envelope": "v2." + "a" * 40 + ".b.c"},
        b"",
        "",
    ),
    (
        "ck_opds_servers_credential_key",
        "opds_servers",
        "credential_key",
        {"name": "The study", "base_url": "https://books.example/opds"},
        b"opds-",
        "opds-",
    ),
    (
        "ck_digital_references_partial_md5",
        "digital_references",
        "partial_md5",
        {"book_id": 1, "root_label": "Books", "relative_path": "a.epub"},
        b"",
        "",
    ),
    (
        "ck_kosync_documents_document",
        "kosync_documents",
        "document",
        {"user_id": 1, "progress": "p", "percentage": 0.5, "device": "d", "timestamp": 0},
        b"",
        "",
    ),
    # A seeded row, whose arm is the one the charset rule alone confines: a
    # typed key's `GLOB` would refuse the lead byte as well, and say nothing
    # about the top level clause.
    (
        "ck_catalogue_targets_kind",
        "catalogue_targets",
        "source",
        _as_core_writes_it(
            "catalogue_targets",
            {
                name: value
                for name, value in a_catalogue_source_becomes_a_row._SEEDED_ROWS[1].items()
                if name != "source"
            },
        ),
        b"",
        "",
    ),
    (
        "ck_catalogue_target_forks_source",
        "catalogue_target_forks",
        "source",
        {"timeout_seconds": 5.0},
        b"",
        "",
    ),
)


class TestEveryConfinementArmedConstraintIsProbedToo:
    """The arm that clears a ceiling without a byte budget, and what holds it.

    `TestEveryTextCeilingBindsOnBytesToo` clears a character ceiling on a byte
    arm **or** on a NUL clause beside a charset rule confining the value to one
    byte per character. The first has two backstops and both key on `AS BLOB`.
    The second had none: nothing compared either constraint against the DDL a
    migrated database carries, and `create_all` never runs, so the model's
    declaration installed nothing at all.

    **A gap rather than a live hole when it was found**, and saying which it was
    matters: both revisions were read by hand and each installed the model's text
    character for character. What was missing was anything that would have said
    so the day one of them stopped.

    **The probe is a lead byte rather than a NUL**, and on these two columns that
    is the value the arm exists to refuse: the charset rule is what makes the
    character ceiling a byte ceiling, so a value carrying one counted character
    and a thousand bytes is exactly what it must not admit. It is not a Python
    string, so it goes in as `CAST(x'...' AS TEXT)` in raw SQL.
    """

    @staticmethod
    def _probe(table_name: str) -> Connection:
        """This table alone, on an engine of this test's own, ready for a row."""
        throwaway = create_engine("sqlite://")
        Base.metadata.tables[table_name].create(throwaway)
        return throwaway.connect()

    def test_every_confinement_armed_constraint_has_a_behavioural_case(self) -> None:
        """The whole set at once, so a constraint that joins the class has to be
        given a row rather than inheriting a rule that cannot see it."""
        probed = {name for name, *_ in _CONFINEMENT_PROBES}

        assert set(_confinement_armed_constraints()) == probed, (
            "these rest on a NUL clause and a charset rule with no byte arm, and "
            "nothing probes them: "
            f"{sorted(set(_confinement_armed_constraints()) - probed)}"
        )

    @pytest.mark.parametrize(
        ("constraint", "table_name"),
        [(row[0], row[1]) for row in _CONFINEMENT_PROBES],
        ids=lambda value: value,
    )
    @pytest.mark.sqlite_only(reason="reads the DDL SQLite keeps in sqlite_master")
    def test_the_model_is_the_constraint_the_revision_installs(
        self, constraint: str, table_name: str
    ) -> None:
        """The two copies, compared against the DDL a migrated database holds.

        An equality rather than a containment, for the reason `_installed_check`
        gives: a containment passes an installed rule that appends to the
        model's, and it passed a dropped floor once already.

        Two of the six fixture columns rather than all six, because the other
        four are the probe's and this case inserts nothing.
        """
        at_head()

        installed = TestEveryTextCeilingIsInstalledWithItsByteArm._installed_check(constraint)

        assert installed == _declared_constraint(table_name, constraint)

    @pytest.mark.parametrize(
        ("constraint", "table_name", "column", "others", "prefix", "widest"),
        _CONFINEMENT_PROBES,
        ids=lambda value: value if isinstance(value, str) else "row",
    )
    def test_a_lead_byte_is_refused_however_many_bytes_follow_it(
        self,
        constraint: str,
        table_name: str,
        column: str,
        others: dict[str, object],
        prefix: bytes,
        widest: str,
    ) -> None:
        """The behavioural half, which nothing asked of these two.

        One `x'C0'` and a thousand continuation bytes is one counted character,
        so every `length()` term on the column passes and the charset rule is the
        only clause facing it. That is the arm the house rule clears the ceiling
        on, asked of the engine rather than read off the text.

        **Behind this column's own prefix**, so the refusal is that clause's and
        not some other one's. See `_CONFINEMENT_PROBES`.
        """
        smuggled = prefix + b"\xc0" + b"\xbf" * 1_000
        columns = ", ".join([column, *others])
        placeholders = (f":{name}" for name in others)
        values = ", ".join([f"CAST(x'{smuggled.hex()}' AS TEXT)", *placeholders])

        with (
            self._probe(table_name) as connection,
            pytest.raises(IntegrityError) as refusal,
        ):
            connection.execute(
                text(f"INSERT INTO {table_name} ({columns}) VALUES ({values})"),
                others,
            )

        assert constraint in str(refusal.value)

    @pytest.mark.parametrize(
        ("constraint", "table_name", "column", "others", "prefix", "widest"),
        _CONFINEMENT_PROBES,
        ids=lambda value: value if isinstance(value, str) else "row",
    )
    def test_the_widest_legitimate_value_is_stored(
        self,
        constraint: str,
        table_name: str,
        column: str,
        others: dict[str, object],
        prefix: bytes,
        widest: str,
    ) -> None:
        """The other side, without which a constraint refusing everything passes.

        At the ceiling rather than under it, and every character of it inside the
        charset the rule names, so the value is exactly what the pair is supposed
        to admit and its bytes are its characters. The width comes off the
        column, never off the constraint: see `_CONFINEMENT_PROBES`.
        """
        table = Base.metadata.tables[table_name]
        declared = table.c[column].type
        assert isinstance(declared, String)
        assert declared.length
        at_the_ceiling = widest + "a" * (declared.length - len(widest))

        with self._probe(table_name) as connection:
            connection.execute(table.insert().values(**others, **{column: at_the_ceiling}))

            counted, stored = connection.execute(
                text(f"SELECT length({column}), length(CAST({column} AS BLOB)) FROM {table_name}")
            ).one()

        assert (counted, stored) == (declared.length, declared.length)


def _opds_api_bounds() -> dict[str, int]:
    """Every `OpdsServerIn` field that names a column of `opds_servers`, and the
    length the API refuses past.

    **Read off `model_fields` and off the table**, never off the source text, so
    a bound reintroduced as a literal in any spelling is still the number this
    compares.

    **The smallest where a field carries several**, because that is the one a
    request meets. Taking the last would probe the looser of two annotations and
    the acceptance case would pass while testing nothing.
    """
    columns = Base.metadata.tables["opds_servers"].c
    bounds: dict[str, int] = {}
    for field, info in OpdsServerIn.model_fields.items():
        if field not in columns:
            continue
        for meta in info.metadata:
            ceiling = getattr(meta, "max_length", None)
            if ceiling is not None:
                bounds[field] = min(bounds.get(field, ceiling), ceiling)
    return bounds


class TestTheApiBoundIsTheCeilingAMigratedDatabaseInstalls:
    """What the route refuses past, against what the column refuses past.

    Each of these bounds is one number in three spellings: a constant in
    `models.py`, the CHECK a revision wrote out, and the `StringConstraints`
    the route validates with. The constant is the one home and a revision
    cannot import it, so something has to stand between them.

    **Behavioural, and against the migrated database.** Comparing the constant
    with itself proves nothing, and comparing constraint text only refuses the
    spellings it enumerates. These insert the widest value the route accepts
    and the first one it refuses, so a bound moved at either end goes red.

    **Sized off `model_fields` and off nothing else, which is what makes these
    not the duplicates they resemble.** Two classes above probe the same two
    columns and size every case off the constant or off the column width:
    `TestEveryTextCeilingIsInstalledWithItsByteArm` and
    `TestTheGlobRulesThatLearnedAboutNul`. So a bound moved in `schemas/opds.py`
    alone leaves every one of their cases green. Measured:
    `max_length=SERVER_NAME_MAX - 1` reddens the refusal case here and nothing
    else in either class.

    **Both bounded fields, walked rather than listed**, so a third bounded
    column on this table arrives at a red tripwire asking for its lead rather
    than passing unexamined.
    """

    #: What each field must start with for the column's **other** rules to pass,
    #: so length is the only thing under test. `base_url` has a scheme rule;
    #: a name is free text.
    LEADS: Final[dict[str, str]] = {"name": "", "base_url": "http://"}

    @staticmethod
    def _migrated() -> None:
        at_head()

    @classmethod
    def _row(cls, field: str, length: int) -> tuple[str, dict[str, str]]:
        """One insertable row with `field` at exactly `length` characters."""
        lead = cls.LEADS[field]
        values = {
            "name": "a server",
            "base_url": "http://books.example/opds",
            "credential_key": "opds-0123456789abcdef",
            field: lead + "x" * (length - len(lead)),
        }
        assert len(values[field]) == length
        return (
            "INSERT INTO opds_servers (name, base_url, credential_key) "
            "VALUES (:name, :base_url, :credential_key)",
            values,
        )

    def test_the_walk_finds_both_bounded_fields(self) -> None:
        """A tripwire. A walk that read `metadata` on a field carrying its
        ceiling elsewhere would collect no cases below at all, which says
        nothing on any tree and reads exactly like a clean run. The second
        assertion is what makes a field arriving without a lead red here rather
        than silently unprobed."""
        assert set(_opds_api_bounds()) == {"name", "base_url"}
        assert set(self.LEADS) == set(_opds_api_bounds())

    @pytest.mark.parametrize("field", sorted(_opds_api_bounds()))
    def test_the_widest_value_the_route_accepts_is_stored(self, field: str) -> None:
        """The API bound is at most the column's. Without this, a constant
        raised with no revision behind it leaves the route accepting a value
        every write then refuses with a 500."""
        self._migrated()
        statement, values = self._row(field, _opds_api_bounds()[field])

        with engine.connect() as connection:
            connection.execute(text(statement), values)
            connection.commit()

            assert (
                connection.execute(
                    # The interpolation is a column name off this table, never a
                    # request value.
                    text(f"SELECT length({field}) FROM opds_servers")
                ).scalar()
                == _opds_api_bounds()[field]
            )

    @pytest.mark.sqlite_only(reason="asserts the CHECK refusing what Postgres's column type refuses first")
    @pytest.mark.parametrize("field", sorted(_opds_api_bounds()))
    def test_one_character_past_it_is_refused_by_this_columns_own_rule(self, field: str) -> None:
        """The other side, and the half a bound alone is not: without it the API
        could be narrowed to anything and the case above would still pass.

        **The refusal is checked by name**, derived from the column rather than
        listed, because `pytest.raises(IntegrityError)` alone passes when the
        insert fails for an unrelated reason.
        """
        self._migrated()
        statement, values = self._row(field, _opds_api_bounds()[field] + 1)

        with engine.connect() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(text(statement), values)

        assert f"ck_opds_servers_{field}" in str(refusal.value)


class TestACustomFieldRecordsWhoDefinedIt:
    """Revision c7b41e92f80a, and the half worth testing is the downgrade.

    The upgrade is one `ALTER TABLE ... ADD COLUMN ... REFERENCES`, in place,
    for the reason `a7c41d9e6b28` gives: SQLite does that without a rewrite
    whenever the new column's default is NULL, and alembic will not emit it
    because `add_column` carrying a `ForeignKey` routes through
    `add_constraint`, which the SQLite dialect refuses.

    **Dropping a column is the operation SQLite cannot do in place**, so the
    downgrade goes through the batch context and rebuilds `custom_fields`.
    That table is the parent of `custom_field_values`, so a rebuild is the
    shape that orphans child rows or leaves a foreign key pointing at the
    temporary table batch mode renames. Neither happens on alembic 1.19.1 with
    SQLAlchemy 2.0.52, which is what these hold, and the dependency bot
    automerges minor and patch releases of both.

    **No other test puts this table through either step carrying rows.** The
    suite builds its schema from the migrations once per worker, against an
    empty database.
    """

    PREVIOUS = "b8f4c1a7e309"

    def build_database_with_a_filled_field(self) -> None:
        """A library with one definition and one value under it, before the
        column."""
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(
                text("INSERT INTO users (username, password_hash, is_admin) VALUES ('kim','x',TRUE)")
            )
            connection.execute(text("INSERT INTO books (title, added_by_user_id) VALUES ('Dune', 1)"))
            connection.execute(text("INSERT INTO custom_fields (name, kind) VALUES ('Bought from', 'text')"))
            connection.execute(
                text("INSERT INTO custom_field_values (book_id, field_id, value) VALUES (1, 1, 'Oxfam')")
            )
            connection.commit()

    def test_the_column_arrives(self):
        self.build_database_with_a_filled_field()

        schema.upgrade_to_head()

        columns = {column["name"] for column in inspect(engine).get_columns("custom_fields")}
        assert "created_by_user_id" in columns

    def test_every_existing_field_has_no_author(self):
        """The case that bites on day one. A backfill would invent an owner for
        a name somebody else typed, and a refusal on a null would take the
        rename away from the whole existing vocabulary: `fields.Fields.renamable`
        reads null as "no author to ask" instead."""
        self.build_database_with_a_filled_field()

        schema.upgrade_to_head()

        with engine.connect() as connection:
            assert (
                connection.execute(
                    text("SELECT COUNT(*) FROM custom_fields WHERE created_by_user_id IS NOT NULL")
                ).scalar()
                == 0
            )

    def test_the_values_survive_the_upgrade(self):
        self.build_database_with_a_filled_field()

        schema.upgrade_to_head()

        with engine.connect() as connection:
            assert connection.execute(text("SELECT value FROM custom_field_values")).scalar() == "Oxfam"

    def test_the_downgrade_drops_the_column_and_keeps_both_tables(self):
        """The rebuild. A batch `drop_column` recreates `custom_fields`, which
        is the parent of `custom_field_values`."""
        from alembic import command

        self.build_database_with_a_filled_field()
        schema.upgrade_to_head()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        columns = {column["name"] for column in inspect(engine).get_columns("custom_fields")}
        assert "created_by_user_id" not in columns
        with engine.connect() as connection:
            assert connection.execute(text("SELECT name FROM custom_fields")).scalar() == "Bought from"
            assert connection.execute(text("SELECT value FROM custom_field_values")).scalar() == "Oxfam"

    def test_the_child_still_points_at_the_rebuilt_parent(self):
        """The failure a row count cannot see: a rebuild that leaves
        `custom_field_values.field_id` referencing the temporary table batch
        mode renamed, so the foreign key names something that is gone and
        refuses nothing afterwards."""
        from alembic import command

        self.build_database_with_a_filled_field()
        schema.upgrade_to_head()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        keys = inspect(engine).get_foreign_keys("custom_field_values")
        assert {key["referred_table"] for key in keys} == {"books", "custom_fields"}


class TestABlankTextColumnIsNull:
    """Revision d3f8a1c6b250, which rewrites data rather than schema.

    The request bodies store a blank as null from now on, but that fires on a
    write, and a row already holding `""` is not going to be written again.
    Each row below carries one value in all five columns, so every column is
    read against every shape.

    **Engine neutral SQL on purpose**: the revision's `trim(value, characters)`
    is `btrim` on PostgreSQL and could disagree with SQLite's about a character
    outside ASCII. CI runs this class on PostgreSQL 18 in the nightly whole
    suite run; the `test:postgres` selection on the release paths does not
    include this class.
    """

    PREVIOUS = "c7b41e92f80a"
    #: Where the upgrade arms stop: b02c2708987e moves all five columns and the
    #: title that `columns_of` finds a row by to `instances`.
    REVISION = "d3f8a1c6b250"
    COLUMNS: Final = ("subtitle", "author", "publisher", "description", "series_name")

    #: Title to the value each of its five columns holds before the upgrade.
    BLANK: Final = {
        "Empty": "",
        "Spaces": "   ",
        "Breaks": "\t\r\n",
        "Ideographic": "　",
        "NoBreak": "  ",
    }
    KEPT: Final = {"Text": "Dune", "Padded": "  Dune  ", "Null": None}

    #: Every character `str.isspace` admits, one row each and doubled, titled by
    #: code point. Derived as the revision derives its set, so what it measures is
    #: the engine's `trim` against Python's, not the set against a list.
    EVERY_WHITESPACE: Final = {
        f"U+{ord(c):04X}": c * 2 for c in map(chr, range(sys.maxunicode + 1)) if c.isspace()
    }
    #: Characters that look blank and are not whitespace to `str.isspace`: zero
    #: width space, the Hangul filler, the byte order mark, and the Mongolian vowel
    #: separator, which left the whitespace set in Unicode 6.3.
    LOOKALIKES: Final = {f"U+{code:04X}": chr(code) for code in (0x200B, 0x3164, 0xFEFF, 0x180E)}

    def build_database_with_blanks(self, rows: dict[str, str | None] | None = None) -> None:
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            for title, value in (rows or {**self.BLANK, **self.KEPT}).items():
                connection.execute(
                    text(
                        "INSERT INTO books (title, subtitle, author, publisher, "
                        "description, series_name) VALUES (:t, :v, :v, :v, :v, :v)"
                    ),
                    {"t": title, "v": value},
                )
            connection.commit()

    def columns_of(self, title: str) -> tuple[str | None, ...]:
        with engine.connect() as connection:
            row = connection.execute(
                text(
                    "SELECT subtitle, author, publisher, description, series_name FROM books WHERE title = :t"
                ),
                {"t": title},
            ).one()
        return tuple(row)

    @pytest.mark.parametrize("title", sorted(BLANK))
    def test_a_blank_becomes_null_in_every_column(self, title):
        self.build_database_with_blanks()

        schema.upgrade_to(self.REVISION)

        assert self.columns_of(title) == (None,) * len(self.COLUMNS)

    @pytest.mark.parametrize("title", sorted(KEPT))
    def test_a_value_with_text_or_a_null_is_untouched(self, title):
        """`Padded` is the one that would catch a trim: only an all whitespace
        value changes, the rule the request bodies follow."""
        self.build_database_with_blanks()

        schema.upgrade_to(self.REVISION)

        assert self.columns_of(title) == (self.KEPT[title],) * len(self.COLUMNS)

    def test_every_whitespace_character_is_null_and_a_lookalike_is_kept(self):
        """One build for all of them rather than one per character: each build
        runs the whole chain, and this is the arm worth running on `backend-pg`."""
        self.build_database_with_blanks({**self.EVERY_WHITESPACE, **self.LOOKALIKES})

        schema.upgrade_to(self.REVISION)

        assert {title: self.columns_of(title) for title in self.EVERY_WHITESPACE} == (
            dict.fromkeys(self.EVERY_WHITESPACE, (None,) * len(self.COLUMNS))
        )
        assert {title: self.columns_of(title) for title in self.LOOKALIKES} == {
            title: (value,) * len(self.COLUMNS) for title, value in self.LOOKALIKES.items()
        }

    def test_the_fixture_agrees_with_the_request_bodies_rule(self):
        """The fixture's blanks are blanks to `blank_as_none` and its kept values
        are not, so the arms above hold the revision to the rule the request
        bodies and `Book` store by, over the same columns."""
        from models import BLANK_IS_NULL, blank_as_none

        # `contents_note` came after the revision, so no row ever stored a blank in it.
        assert (*self.COLUMNS, "contents_note") == BLANK_IS_NULL
        for blank in [*self.BLANK.values(), *self.EVERY_WHITESPACE.values()]:
            assert blank_as_none(blank) is None
        for kept in [*self.KEPT.values(), *self.LOOKALIKES.values()]:
            assert blank_as_none(kept) == kept

    def test_the_downgrade_leaves_the_nulls(self):
        """Nothing records which rows held a blank, and nothing read one
        differently from a null, so there is nothing to put back."""
        from alembic import command

        self.build_database_with_blanks()
        schema.upgrade_to_head()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert self.columns_of("Empty") == (None,) * len(self.COLUMNS)
        assert self.columns_of("Text") == ("Dune",) * len(self.COLUMNS)


class TestADeletedBooksIdIsNeverReused:
    """Revision 0850786d1753, which rebuilds `books` with `AUTOINCREMENT`.

    The suite's schema runs this revision over an empty `books`, so the counter
    the rebuild seeds from the ids it copies, and the rows it copies, are
    exercised here alone.
    """

    PREVIOUS = "e6c2a9d41f73"

    def build_database_with_three_books(self) -> None:
        """Three Books, a reading status on the first, and the highest id free
        of children so that deleting it needs no cascade."""
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(
                text("INSERT INTO users (username, password_hash, is_admin) VALUES ('kim','x',TRUE)")
            )
            for title in ("Mort", "Small Gods", "Pyramids"):
                connection.execute(
                    text("INSERT INTO books (title, added_by_user_id) VALUES (:title, 1)"),
                    {"title": title},
                )
            connection.execute(
                text("INSERT INTO user_books (user_id, book_id, status) VALUES (1, 1, 'read')")
            )
            connection.commit()

    @staticmethod
    def books_shape() -> dict[str, Any]:
        """Every CHECK, index and foreign key on `books`, each keyed by what
        names it, so a difference reads as the one entry that moved.

        The batch rebuild learns the table by reflection, so reflection alone
        would agree with it about a constraint neither can see. The count of
        CHECK keywords and each index's statement are read off `sqlite_master`
        instead, which holds what SQLite enforces."""
        inspector = inspect(engine)
        shape: dict[str, Any] = {}
        for check in inspector.get_check_constraints("books"):
            shape[f"check {check['name']}"] = check["sqltext"]
        for key in inspector.get_foreign_keys("books"):
            shape[f"foreign key {key['constrained_columns']}"] = key
        with engine.connect() as connection:
            table = connection.execute(
                text("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'books'")
            ).scalar_one()
            indexes = connection.execute(
                text(
                    "SELECT name, sql FROM sqlite_master "
                    "WHERE type = 'index' AND tbl_name = 'books' AND sql IS NOT NULL"
                )
            ).all()
        shape["CHECK keywords in the table"] = table.upper().count("CHECK")
        for name, statement in indexes:
            shape[f"index {name}"] = statement
        return shape

    @staticmethod
    def books_statement(bind: Any) -> str:
        with bind.connect() as connection:
            return str(
                connection.execute(
                    text("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'books'")
                ).scalar_one()
            )

    @pytest.mark.sqlite_only(reason="reads the DDL SQLite keeps in sqlite_master")
    def test_the_model_and_the_migrations_both_declare_autoincrement(self):
        """The suite's schema is the migrations', so the model's keyword is
        read only by `create_all` and `--autogenerate`, and neither compares
        it: without this, dropping it from `Book` leaves every test green while
        a schema built from the model reuses ids again."""
        fresh = create_engine("sqlite://")
        Base.metadata.create_all(fresh)
        at_head()

        assert "AUTOINCREMENT" in self.books_statement(fresh).upper()
        assert "AUTOINCREMENT" in self.books_statement(engine).upper()

    def test_the_highest_id_deleted_after_the_upgrade_goes_to_no_later_book(self):
        self.build_database_with_three_books()
        schema.upgrade_to_head()

        with engine.connect() as connection:
            connection.execute(text("DELETE FROM books WHERE id = 3"))
            eric = book_at_head(connection, "Eric", added_by_user_id=1)
            connection.commit()

        assert eric == 4

    def test_the_books_and_their_reading_status_survive_the_rebuild(self):
        self.build_database_with_three_books()

        schema.upgrade_to_head()

        with engine.connect() as connection:
            books = connection.execute(
                text(f"{AT_HEAD.format('books.id, instances.title')} ORDER BY books.id")
            ).all()
            statuses = connection.execute(text("SELECT book_id FROM user_books")).all()
        assert [tuple(book) for book in books] == [(1, "Mort"), (2, "Small Gods"), (3, "Pyramids")]
        assert [tuple(status) for status in statuses] == [(1,)]

    @pytest.mark.sqlite_only(reason="reads the DDL SQLite keeps in sqlite_master")
    def test_the_rebuild_keeps_every_check_index_and_foreign_key(self):
        self.build_database_with_three_books()
        before = self.books_shape()

        # To the rebuild and no further: a later revision adding an index to
        # `books` is a change of shape this test is not about.
        schema.upgrade_to("0850786d1753")

        assert self.books_shape() == before


class TestABookIsAnItemOfAnInstance:
    """Revision b02c2708987e, which moves a Book's description to `instances`.

    The suite's schema runs it over an empty `books`, so the collapse of
    stored copies, the notes it writes and the id counter it raises are
    exercised here alone. `docs/data-model.md`, *Instances and items*, holds
    the rulings each case reads back.
    """

    PREVIOUS = "dd1182f3cbee"
    REVISION = "b02c2708987e"

    def build(self, *books: dict[str, Any], admin: bool = True) -> None:
        """Members 1 (`kim`) and 2 (`lu`, an admin unless `admin` is false),
        then each Book, at the revision before."""
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(
                text(
                    "INSERT INTO users (username, password_hash, is_admin) "
                    "VALUES ('kim', 'x', FALSE), ('lu', 'x', :admin)"
                ),
                {"admin": admin},
            )
            for book in books:
                row = {"author": None, "publisher": None, "copy_group": None, "deleted_at": None, **book}
                connection.execute(
                    text(
                        "INSERT INTO books (id, title, author, publisher, added_by_user_id, is_private, "
                        "copy_group, deleted_at) VALUES (:id, :title, :author, :publisher, :adder, "
                        ":private, :copy_group, :deleted_at)"
                    ),
                    row,
                )
            connection.commit()
        schema.upgrade_to(self.REVISION)

    @staticmethod
    def read(statement: str) -> list[tuple[Any, ...]]:
        with engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text(statement))]

    def instances(self) -> list[tuple[Any, ...]]:
        return self.read("SELECT id, title, author, publisher FROM instances ORDER BY id")

    def items(self) -> dict[int, int]:
        return dict(self.read("SELECT id, instance_id FROM books ORDER BY id"))

    def notes(self) -> list[tuple[Any, ...]]:
        return [
            (book, user, bool(private), content.splitlines()[1:])
            for book, user, private, content in self.read(
                "SELECT book_id, user_id, is_private, content FROM notes ORDER BY book_id"
            )
        ]

    def test_a_book_with_no_copies_is_its_own_instance_under_its_own_id(self):
        self.build({"id": 4, "title": "Mort", "author": "Pratchett", "adder": 1, "private": False})

        assert self.instances() == [(4, "Mort", "Pratchett", None)]
        assert self.items() == {4: 4}
        assert self.notes() == []

    def test_a_group_with_a_public_copy_takes_the_public_copys_description(self):
        """Public before private, whichever is older: a private row's text
        must not reach an instance the public sees."""
        self.build(
            {
                "id": 1,
                "title": "Small Gods",
                "author": "Mine",
                "adder": 1,
                "private": True,
                "copy_group": "g",
            },
            {
                "id": 2,
                "title": "Small Gods",
                "author": "Ours",
                "adder": 2,
                "private": False,
                "copy_group": "g",
            },
        )

        assert self.instances() == [(1, "Small Gods", "Ours", None)]
        assert self.items() == {1: 1, 2: 1}

    def test_a_gap_is_never_filled_from_a_less_visible_copy(self):
        self.build(
            {"id": 1, "title": "Eric", "adder": 1, "private": False, "copy_group": "g"},
            {"id": 2, "title": "Eric", "publisher": "Secret", "adder": 1, "private": True, "copy_group": "g"},
        )

        assert self.instances() == [(1, "Eric", None, None)]

    def test_a_live_copy_wins_over_a_trashed_one_of_the_same_audience(self):
        """And the trashed one still fills a gap the live one leaves."""
        self.build(
            {
                "id": 1,
                "title": "Old",
                "publisher": "Kept",
                "adder": 1,
                "private": False,
                "copy_group": "g",
                "deleted_at": "2026-01-01 00:00:00",
            },
            {"id": 2, "title": "New", "adder": 1, "private": False, "copy_group": "g"},
        )

        assert self.instances() == [(1, "New", None, "Kept")]

    def test_every_losing_value_is_a_private_note_for_its_own_copys_adder(self):
        self.build(
            {"id": 1, "title": "Pyramids", "author": "TP", "adder": 2, "private": False, "copy_group": "g"},
            {
                "id": 2,
                "title": "Pyramids!",
                "author": "T. P.",
                "adder": 1,
                "private": True,
                "copy_group": "g",
            },
        )

        assert self.notes() == [(2, 1, True, ["Title: Pyramids!", "Author: T. P."])]

    def test_an_all_private_group_of_two_adders_splits_per_adder(self):
        """Those rows never shared an audience, so neither describes the other."""
        self.build(
            {"id": 1, "title": "Jingo", "author": "A", "adder": 1, "private": True, "copy_group": "g"},
            {"id": 2, "title": "Jingo", "author": "B", "adder": 2, "private": True, "copy_group": "g"},
            {"id": 3, "title": "Jingo", "author": "C", "adder": None, "private": True, "copy_group": "g"},
            {"id": 4, "title": "Jingo", "adder": 1, "private": True, "copy_group": "g"},
        )

        assert self.instances() == [(1, "Jingo", "A", None), (2, "Jingo", "B", None), (3, "Jingo", "C", None)]
        assert self.items() == {1: 1, 2: 2, 3: 3, 4: 1}
        assert self.notes() == []

    def test_a_losing_value_on_a_copy_with_no_adder_goes_to_the_lowest_id_admin(self):
        """Owner, 2026-11-23: dropped only where the install has no admin."""
        self.build(
            {"id": 1, "title": "Eric", "author": "Kept", "adder": 1, "private": False, "copy_group": "g"},
            {"id": 2, "title": "Eric", "author": "Lost", "adder": None, "private": False, "copy_group": "g"},
        )

        assert self.notes() == [(2, 2, True, ["Author: Lost"])]

    def test_a_losing_value_on_a_copy_with_no_adder_is_dropped_without_an_admin(self):
        self.build(
            {"id": 1, "title": "Eric", "author": "Kept", "adder": 1, "private": False, "copy_group": "g"},
            {"id": 2, "title": "Eric", "author": "Lost", "adder": None, "private": False, "copy_group": "g"},
            admin=False,
        )

        assert self.notes() == []

    def test_no_later_instance_takes_an_id_a_book_held_at_the_upgrade(self):
        """An instance takes its lowest item's id, which can sit below a later
        Book's: the counter starts above every Book id instead."""
        self.build(
            {"id": 3, "title": "Mort", "adder": 1, "private": False},
            {"id": 9, "title": "Mort", "adder": 1, "private": False, "copy_group": "g"},
            {"id": 5, "title": "Mort", "adder": 1, "private": False, "copy_group": "g"},
        )

        with engine.connect() as connection:
            issued = connection.execute(
                text("INSERT INTO instances (title) VALUES ('Eric') RETURNING id")
            ).scalar_one()
            connection.commit()
        assert issued == 10

    def test_a_restore_of_an_archive_of_the_same_rows_builds_the_same_library(self):
        """Owner, Q189: the same rule restores an old backup. `collapse` is one
        function, so what this holds is each side's reading of it: the restore
        reads JSON (a text timestamp, the admin off the archive's users, notes
        numbered above the archive's) where the upgrade reads the table."""
        books = (
            {"id": 1, "title": "Pyramids", "author": "TP", "adder": 2, "private": False, "copy_group": "a"},
            {
                "id": 2,
                "title": "Pyramids!",
                "author": "T. P.",
                "adder": 1,
                "private": True,
                "copy_group": "a",
            },
            {
                "id": 3,
                "title": "Pyramids",
                "publisher": "Old",
                "adder": 1,
                "private": False,
                "copy_group": "a",
                "deleted_at": "2026-01-01 00:00:00",
            },
            {"id": 4, "title": "Jingo", "author": "A", "adder": 1, "private": True, "copy_group": "b"},
            {"id": 5, "title": "Jingo", "author": "B", "adder": 2, "private": True, "copy_group": "b"},
            {"id": 6, "title": "Eric", "author": "Kept", "adder": 1, "private": False, "copy_group": "c"},
            {"id": 7, "title": "Eric", "author": "Lost", "adder": None, "private": False, "copy_group": "c"},
            {"id": 8, "title": "Mort", "adder": 1, "private": False},
        )
        self.build(*books)
        upgraded = (self.instances(), self.items(), self.notes())
        assert upgraded[2], "the upgrade wrote no note, so this compares nothing a note decides"
        schema.upgrade_to_head()
        session = SessionLocal()
        try:
            data = backup.build_archive(session)
            manifest = json.loads(zipfile.ZipFile(BytesIO(data)).read(backup.MANIFEST_NAME))
            tables = manifest["tables"]
            del tables["instances"]
            tables["notes"] = []
            # `copy_group` too: an archive of this era carries it, and it is
            # what `collapse` groups by.
            moved = ("title", "author", "publisher", "copy_group")
            for row in tables["books"]:
                del row["instance_id"]
                row.update({name: books[row["id"] - 1].get(name) for name in moved})
            backup.restore(session, self.with_manifest(data, manifest), _RESTORER)
        finally:
            session.close()

        assert (self.instances(), self.items(), self.notes()) == upgraded

    def test_the_revision_imports_only_the_standard_library_sqlalchemy_and_alembic(self):
        """`backup.py` restores an archive taken before the split through this
        revision's `collapse`, so an application module it imported could change
        the rule under both the upgrade and the restore."""
        tree = ast.parse(Path(a_book_is_an_item_of_an_instance.__file__).read_text())
        imported = {
            ("." * node.level + (node.module or "")).split(".")[0] or "."
            if isinstance(node, ast.ImportFrom)
            else alias.name.split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, ast.Import | ast.ImportFrom)
            for alias in node.names
        }

        assert {"sqlalchemy", "alembic"} <= imported, "the walk found none of the revision's own imports"
        assert imported - sys.stdlib_module_names - {"sqlalchemy", "alembic"} == set()

    @staticmethod
    def with_manifest(data: bytes, manifest: dict[str, Any]) -> bytes:
        out = BytesIO()
        with zipfile.ZipFile(BytesIO(data)) as source, zipfile.ZipFile(out, "w") as target:
            for entry in source.infolist():
                body = source.read(entry)
                if entry.filename == backup.MANIFEST_NAME:
                    body = json.dumps(manifest).encode()
                target.writestr(entry, body)
        return out.getvalue()

    def test_the_downgrade_writes_the_description_back_onto_every_copy(self):
        from alembic import command

        self.build(
            {"id": 1, "title": "Sourcery", "author": "TP", "adder": 1, "private": False, "copy_group": "g"},
            {
                "id": 2,
                "title": "Sourcery",
                "author": "Other",
                "adder": 1,
                "private": False,
                "copy_group": "g",
            },
        )

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert self.read("SELECT id, title, author FROM books ORDER BY id") == [
            (1, "Sourcery", "TP"),
            (2, "Sourcery", "TP"),
        ]
        assert "instances" not in inspect(engine).get_table_names()
        assert len(self.notes()) == 1

    @pytest.mark.sqlite_only(reason="reads the DDL SQLite keeps in sqlite_master")
    def test_the_model_and_the_migration_both_declare_autoincrement_on_instances(self):
        """`TestADeletedBooksIdIsNeverReused` says why the model's keyword needs
        its own arm."""
        fresh = create_engine("sqlite://")
        Base.metadata.create_all(fresh)
        at_head()
        statement = "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'instances'"
        with fresh.connect() as built, engine.connect() as migrated:
            assert "AUTOINCREMENT" in built.execute(text(statement)).scalar_one().upper()
            assert "AUTOINCREMENT" in migrated.execute(text(statement)).scalar_one().upper()


class TestTheIsbnMovesToTheInstance:
    """Revision e5d608a3183d, which moves the ISBN to `instances` and drops
    `copy_group` with the partial index it kept.

    The suite's schema runs it over an empty `books`, so which ISBN an
    instance takes, the notes a losing one leaves and what the downgrade
    tokens are exercised here alone. `docs/data-model.md`, *Copies*, holds the
    rule each case reads back.
    """

    PREVIOUS = "b02c2708987e"
    REVISION = "e5d608a3183d"

    def build(self, *books: dict[str, Any], admin: bool = True) -> None:
        """Members 1 (`kim`) and 2 (`lu`, an admin unless `admin` is false), an
        instance per distinct `instance`, then each Book, at the revision before."""
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(
                text(
                    "INSERT INTO users (username, password_hash, is_admin) "
                    "VALUES ('kim', 'x', FALSE), ('lu', 'x', :admin)"
                ),
                {"admin": admin},
            )
            for instance in sorted({book["instance"] for book in books}):
                connection.execute(
                    text("INSERT INTO instances (id, title) VALUES (:id, 'Dune')"), {"id": instance}
                )
            for book in books:
                row = {"isbn": None, "copy_group": None, "deleted_at": None, "private": False, **book}
                connection.execute(
                    text(
                        "INSERT INTO books (id, instance_id, isbn, copy_group, added_by_user_id, "
                        "is_private, deleted_at) VALUES (:id, :instance, :isbn, :copy_group, :adder, "
                        ":private, :deleted_at)"
                    ),
                    row,
                )
            connection.commit()
        schema.upgrade_to(self.REVISION)

    @staticmethod
    def read(statement: str) -> list[tuple[Any, ...]]:
        with engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text(statement))]

    def isbns(self) -> dict[int, str | None]:
        return dict(self.read("SELECT id, isbn FROM instances ORDER BY id"))

    def notes(self) -> list[tuple[Any, ...]]:
        return [
            (book, user, bool(private), content.splitlines()[1:])
            for book, user, private, content in self.read(
                "SELECT book_id, user_id, is_private, content FROM notes ORDER BY book_id"
            )
        ]

    def test_an_instance_takes_the_isbn_of_its_item(self):
        self.build({"id": 1, "instance": 1, "isbn": "9780441013593", "adder": 1})

        assert self.isbns() == {1: "9780441013593"}
        assert self.notes() == []

    def test_a_public_items_isbn_wins_over_an_older_private_one(self):
        """Public before private, whichever is older: a private row's ISBN
        must not reach an instance the public sees."""
        self.build(
            {"id": 1, "instance": 1, "isbn": "9780306406157", "adder": 1, "private": True, "copy_group": "g"},
            {"id": 2, "instance": 1, "isbn": "9780441013593", "adder": 2, "copy_group": "g"},
        )

        assert self.isbns() == {1: "9780441013593"}
        assert self.notes() == [(1, 1, True, ["ISBN: 9780306406157"])]

    def test_a_private_items_isbn_never_fills_a_public_winner_that_has_none(self):
        """Gaps are filled only from the same or a wider audience (owner,
        Q189). The arm above cannot see this: its public row has an ISBN, so
        the first ISBN in rank order is public whatever the audience check."""
        self.build(
            {"id": 1, "instance": 1, "isbn": "9780306406157", "adder": 1, "private": True, "copy_group": "g"},
            {"id": 2, "instance": 1, "adder": 2, "copy_group": "g"},
        )

        assert self.isbns() == {1: None}
        assert self.notes() == [(1, 1, True, ["ISBN: 9780306406157"])]

    def test_a_live_items_isbn_wins_over_a_trashed_one(self):
        self.build(
            {
                "id": 1,
                "instance": 1,
                "isbn": "9780306406157",
                "adder": 1,
                "copy_group": "g",
                "deleted_at": "2026-01-01 00:00:00",
            },
            {"id": 2, "instance": 1, "isbn": "9780441013593", "adder": 1, "copy_group": "g"},
        )

        assert self.isbns() == {1: "9780441013593"}
        assert self.notes() == [(1, 1, True, ["ISBN: 9780306406157"])]

    def test_an_item_with_no_isbn_takes_its_instances_and_leaves_no_note(self):
        self.build(
            {"id": 1, "instance": 1, "adder": 1, "copy_group": "g"},
            {"id": 2, "instance": 1, "isbn": "9780441013593", "adder": 1, "copy_group": "g"},
        )

        assert self.isbns() == {1: "9780441013593"}
        assert self.notes() == []

    def test_a_losing_isbn_on_an_item_with_no_adder_goes_to_the_lowest_id_admin(self):
        self.build(
            {"id": 1, "instance": 1, "isbn": "9780441013593", "adder": 1, "copy_group": "g"},
            {"id": 2, "instance": 1, "isbn": "9780306406157", "adder": None, "copy_group": "g"},
        )

        assert self.notes() == [(2, 2, True, ["ISBN: 9780306406157"])]

    def test_a_losing_isbn_on_an_item_with_no_adder_is_dropped_without_an_admin(self):
        self.build(
            {"id": 1, "instance": 1, "isbn": "9780441013593", "adder": 1, "copy_group": "g"},
            {"id": 2, "instance": 1, "isbn": "9780306406157", "adder": None, "copy_group": "g"},
            admin=False,
        )

        assert self.isbns() == {1: "9780441013593"}
        assert self.notes() == []

    def test_instances_a_split_left_keep_the_isbn_they_share(self):
        """Owner, Q209: an all private group of two adders became two instances
        at the revision before. Both keep the group's ISBN, which no index
        refuses now: the add door is the rule."""
        self.build(
            {"id": 1, "instance": 1, "isbn": "9780441013593", "adder": 1, "private": True, "copy_group": "g"},
            {"id": 2, "instance": 2, "isbn": "9780441013593", "adder": 2, "private": True, "copy_group": "g"},
        )

        assert self.isbns() == {1: "9780441013593", 2: "9780441013593"}
        assert self.notes() == []

    def test_the_book_columns_and_the_partial_index_are_gone(self):
        self.build({"id": 1, "instance": 1, "isbn": "9780441013593", "adder": 1})
        inspector = inspect(engine)

        assert {"isbn", "copy_group"} & {column["name"] for column in inspector.get_columns("books")} == set()
        assert {index["name"] for index in inspector.get_indexes("books")} & {
            "uq_books_isbn_single_copy",
            "ix_books_isbn",
            "ix_books_copy_group",
        } == set()
        [lookup] = [
            index for index in inspector.get_indexes("instances") if index["name"] == "ix_instances_isbn"
        ]
        assert (lookup["column_names"], bool(lookup["unique"])) == (["isbn"], False)

    def test_the_downgrade_gives_every_item_its_instances_isbn_and_the_index_back(self):
        """A token for each instance of several items or sharing its ISBN, so
        the rebuilt partial index holds what the revision allowed; a lone
        instance with its own ISBN takes none and is under the index again."""
        from alembic import command

        self.build(
            {"id": 1, "instance": 1, "isbn": "9780441013593", "adder": 1, "private": True, "copy_group": "g"},
            {"id": 2, "instance": 2, "isbn": "9780441013593", "adder": 2, "private": True, "copy_group": "g"},
            {"id": 3, "instance": 3, "isbn": "9780306406157", "adder": 1, "copy_group": "h"},
            {"id": 4, "instance": 3, "adder": 1, "copy_group": "h"},
            {"id": 5, "instance": 5, "isbn": "9780441569595", "adder": 1},
        )

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        rows = {
            book: (isbn, token) for book, isbn, token in self.read("SELECT id, isbn, copy_group FROM books")
        }
        assert {book: isbn for book, (isbn, _token) in rows.items()} == {
            1: "9780441013593",
            2: "9780441013593",
            3: "9780306406157",
            4: "9780306406157",
            5: "9780441569595",
        }
        tokens = {book: token for book, (_isbn, token) in rows.items()}
        assert None not in (tokens[1], tokens[2], tokens[3])
        assert tokens[5] is None
        assert tokens[1] != tokens[2]
        assert tokens[3] == tokens[4]
        assert "isbn" not in {column["name"] for column in inspect(engine).get_columns("instances")}
        insert = text("INSERT INTO books (id, instance_id, isbn) VALUES (:id, 5, :isbn)")
        with engine.connect() as connection:
            # The same row under an ISBN nobody holds lands, so the refusal
            # below is the index's and not some other column's.
            connection.execute(insert, {"id": 8, "isbn": "9780000000019"})
            connection.commit()
        with engine.connect() as connection, pytest.raises(IntegrityError):
            connection.execute(insert, {"id": 9, "isbn": "9780441569595"})

    def test_a_restore_of_an_archive_of_the_same_rows_builds_the_same_library(self):
        """Owner, Q189: the same rule restores an old backup, through the one
        `move_isbn`; what this holds is each side's reading of it."""
        books = (
            {"id": 1, "instance": 1, "isbn": "9780306406157", "adder": 1, "private": True, "copy_group": "g"},
            {"id": 2, "instance": 1, "isbn": "9780441013593", "adder": 2, "copy_group": "g"},
            {"id": 3, "instance": 3, "isbn": "9780441569595", "adder": None, "copy_group": "h"},
            {"id": 4, "instance": 3, "isbn": "9780000000019", "adder": None, "copy_group": "h"},
        )
        self.build(*books)
        upgraded = (self.isbns(), self.notes())
        assert upgraded[1], "the upgrade wrote no note, so this compares nothing a note decides"
        schema.upgrade_to_head()
        session = SessionLocal()
        try:
            data = backup.build_archive(session)
            manifest = json.loads(zipfile.ZipFile(BytesIO(data)).read(backup.MANIFEST_NAME))
            tables = manifest["tables"]
            tables["notes"] = []
            for instance in tables["instances"]:
                del instance["isbn"]
            for row in tables["books"]:
                book = books[row["id"] - 1]
                row.update(isbn=book.get("isbn"), copy_group=book.get("copy_group"))
            backup.restore(session, TestABookIsAnItemOfAnInstance.with_manifest(data, manifest), _RESTORER)
        finally:
            session.close()

        assert (self.isbns(), self.notes()) == upgraded

    def test_the_revision_imports_only_the_standard_library_sqlalchemy_and_alembic(self):
        """`backup.py` restores an archive taken before this revision through its
        `move_isbn`, for `TestABookIsAnItemOfAnInstance`'s reason."""
        tree = ast.parse(Path(the_isbn_moves_to_the_instance.__file__).read_text())
        imported = {
            ("." * node.level + (node.module or "")).split(".")[0] or "."
            if isinstance(node, ast.ImportFrom)
            else alias.name.split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, ast.Import | ast.ImportFrom)
            for alias in node.names
        }

        assert {"sqlalchemy", "alembic"} <= imported, "the walk found none of the revision's own imports"
        assert imported - sys.stdlib_module_names - {"sqlalchemy", "alembic"} == set()


#: A child row as `TestTheHeadingsIdentifiersAndLinksMoveToTheInstance` writes
#: it: its table, the Book it names, and its unique key beside that Book.
_Child = tuple[str, int, tuple[str, ...]]


class TestTheHeadingsIdentifiersAndLinksMoveToTheInstance:
    """Revision fa51feae1ebc, which moves the headings, suggested headings,
    identifiers and links from the Book to its instance.

    The suite's schema runs it over empty tables, so which rows an instance
    keeps and the notes a private copy's rows leave are exercised here alone.
    """

    PREVIOUS = "e5d608a3183d"
    REVISION = "fa51feae1ebc"

    def build(self, books: list[dict[str, Any]], children: list[_Child], admin: bool = True) -> list[int]:
        """Members 1 (`kim`) and 2 (`lu`, an admin unless `admin` is false),
        an instance per distinct `instance`, each Book and each child row at
        the revision before, then the upgrade. The child rows' ids, in order."""
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(
                text(
                    "INSERT INTO users (username, password_hash, is_admin) "
                    "VALUES ('kim', 'x', FALSE), ('lu', 'x', :admin)"
                ),
                {"admin": admin},
            )
            harvest = _insert(
                connection, "harvests", {"base_url": "https://a.example/oai", "metadata_prefix": "marc21"}
            )
            for instance in sorted({book["instance"] for book in books}):
                connection.execute(
                    text("INSERT INTO instances (id, title) VALUES (:id, 'Dune')"), {"id": instance}
                )
            for book in books:
                row = {"deleted_at": None, "private": False, "adder": 1, **book}
                connection.execute(
                    text(
                        "INSERT INTO books (id, instance_id, added_by_user_id, is_private, deleted_at) "
                        "VALUES (:id, :instance, :adder, :private, :deleted_at)"
                    ),
                    row,
                )
            ids = [
                _insert(connection, table, self._row(table, book, key, harvest))
                for table, book, key in children
            ]
            connection.commit()
        schema.upgrade_to(self.REVISION)
        return ids

    @staticmethod
    def _row(table: str, book: int, key: tuple[str, ...], harvest: int) -> dict[str, Any]:
        row: dict[str, Any] = {"book_id": book, **dict(zip(the_children_move.KEYS[table], key, strict=True))}
        if table == "classifications":
            row["sort_key"] = row["number"]
        if table == "pending_headings":
            row["harvest_id"] = harvest
        return row

    @staticmethod
    def read(statement: str) -> list[tuple[Any, ...]]:
        with engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text(statement))]

    def rows(self) -> dict[str, list[tuple[Any, ...]]]:
        """Each table's rows as `(id, instance_id, *key)`, by id."""
        return {
            table: self.read(f"SELECT id, instance_id, {', '.join(key)} FROM {table} ORDER BY id")
            for table, key in the_children_move.KEYS.items()
        }

    def notes(self) -> list[tuple[Any, ...]]:
        return [
            (book, user, bool(private), content.splitlines()[1:])
            for book, user, private, content in self.read(
                "SELECT book_id, user_id, is_private, content FROM notes ORDER BY book_id"
            )
        ]

    def test_each_row_moves_to_its_books_instance_and_keeps_its_id(self):
        ids = self.build(
            [{"id": 1, "instance": 1}],
            [
                ("classifications", 1, ("ddc", "004")),
                ("pending_headings", 1, ("ddc", "005")),
                ("book_identifiers", 1, ("asin", "B00J4YQKHY")),
                ("online_links", 1, ("https://a.example/1",)),
            ],
        )

        assert self.rows() == {
            "classifications": [(ids[0], 1, "ddc", "004")],
            "pending_headings": [(ids[1], 1, "ddc", "005")],
            "book_identifiers": [(ids[2], 1, "asin", "B00J4YQKHY")],
            "online_links": [(ids[3], 1, "https://a.example/1")],
        }
        assert self.notes() == []

    def test_copies_of_one_audience_share_the_union_of_their_rows(self):
        """A union of one audience's rows discloses nothing that audience had
        not seen (owner, Q189, applied to a set)."""
        ids = self.build(
            [{"id": 1, "instance": 1}, {"id": 2, "instance": 1, "adder": 2}],
            [("classifications", 1, ("ddc", "004")), ("classifications", 2, ("lcc", "QA76"))],
        )

        assert self.rows()["classifications"] == [(ids[0], 1, "ddc", "004"), (ids[1], 1, "lcc", "QA76")]
        assert self.notes() == []

    def test_a_repeated_key_keeps_the_row_of_the_first_item_in_rank_whatever_its_row_id(self):
        """Live before trashed: the trashed older copy's row is dropped, though it
        is the older row, and leaves no note, since the instance carries its key."""
        ids = self.build(
            [
                {"id": 1, "instance": 1, "deleted_at": "2026-01-01 00:00:00"},
                {"id": 2, "instance": 1},
            ],
            [
                ("book_identifiers", 1, ("asin", "B00J4YQKHY")),
                ("book_identifiers", 2, ("asin", "B00J4YQKHY")),
            ],
        )

        assert self.rows()["book_identifiers"] == [(ids[1], 1, "asin", "B00J4YQKHY")]
        assert self.notes() == []

    def test_a_private_copys_rows_never_reach_a_public_instance_and_are_its_adders_note(self):
        """The `book_tags` leak the plan names, closed by Q189's own rule. A row
        whose key the instance carries anyway is no line of the note."""
        ids = self.build(
            [{"id": 1, "instance": 1, "adder": 2}, {"id": 2, "instance": 1, "private": True}],
            [
                ("classifications", 1, ("ddc", "004")),
                ("classifications", 2, ("ddc", "004")),
                ("classifications", 2, ("ddc", "831")),
                ("book_identifiers", 2, ("asin", "B00J4YQKHY")),
                ("online_links", 2, ("https://a.example/private",)),
            ],
        )

        rows = self.rows()
        assert rows["classifications"] == [(ids[0], 1, "ddc", "004")]
        assert rows["book_identifiers"] == rows["online_links"] == []
        assert self.notes() == [
            (
                2,
                1,
                True,
                ["Heading: ddc 831", "Identifier: asin B00J4YQKHY", "Link: https://a.example/private"],
            )
        ]

    def test_a_private_instances_own_rows_stay_on_it(self):
        """Under Q209 an all private instance has one adder, so its union is
        that member's own rows."""
        ids = self.build(
            [{"id": 1, "instance": 1, "private": True}, {"id": 2, "instance": 1, "private": True}],
            [("online_links", 1, ("https://a.example/1",)), ("online_links", 2, ("https://a.example/2",))],
        )

        assert self.rows()["online_links"] == [
            (ids[0], 1, "https://a.example/1"),
            (ids[1], 1, "https://a.example/2"),
        ]
        assert self.notes() == []

    def test_a_private_copys_rows_with_no_adder_go_to_the_lowest_id_admin(self):
        self.build(
            [{"id": 1, "instance": 1}, {"id": 2, "instance": 1, "private": True, "adder": None}],
            [("classifications", 2, ("ddc", "831"))],
        )

        assert self.notes() == [(2, 2, True, ["Heading: ddc 831"])]

    def test_a_private_copys_rows_with_no_adder_are_dropped_without_an_admin(self):
        self.build(
            [{"id": 1, "instance": 1}, {"id": 2, "instance": 1, "private": True, "adder": None}],
            [("classifications", 2, ("ddc", "831"))],
            admin=False,
        )

        assert self.rows()["classifications"] == []
        assert self.notes() == []

    #: Each table's unique index at the revision, written out rather than
    #: derived from the revision's own names, which are what is under test.
    UNIQUE: Final = {
        "classifications": "uq_classifications_instance_scheme_number",
        "pending_headings": "uq_pending_headings_instance_scheme_number",
        "book_identifiers": "uq_book_identifiers_instance_scheme_value",
        "online_links": "uq_online_links_instance_url",
    }

    def test_each_table_is_keyed_on_the_instance_and_no_longer_names_a_book(self):
        self.build([{"id": 1, "instance": 1}], [])
        inspector = inspect(engine)

        for table, key in the_children_move.KEYS.items():
            columns = {column["name"]: column for column in inspector.get_columns(table)}
            assert "book_id" not in columns, table
            assert columns["instance_id"]["nullable"] is False, table
            unique = {
                index["name"]: index["column_names"]
                for index in inspector.get_indexes(table)
                if index["unique"]
            }
            assert unique == {self.UNIQUE[table]: ["instance_id", *key]}, table
            assert [
                (foreign["name"], foreign["referred_table"], foreign["options"].get("ondelete"))
                for foreign in inspector.get_foreign_keys(table)
                if foreign["constrained_columns"] == ["instance_id"]
            ] == [(f"fk_{table}_instance_id", "instances", "CASCADE")], table
            referred = {foreign["referred_table"] for foreign in inspector.get_foreign_keys(table)}
            assert "books" not in referred, table

    def test_the_downgrade_puts_each_row_on_every_item_and_the_lowest_id_item_keeps_its_id(self):
        from alembic import command

        ids = self.build(
            [{"id": 1, "instance": 1}, {"id": 2, "instance": 1}],
            [("online_links", 2, ("https://a.example/1",))],
        )

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        rows = self.read("SELECT id, book_id, url FROM online_links ORDER BY book_id")
        assert [(book, url) for _id, book, url in rows] == [
            (1, "https://a.example/1"),
            (2, "https://a.example/1"),
        ]
        assert rows[0][0] == ids[0]
        assert "instance_id" not in {column["name"] for column in inspect(engine).get_columns("online_links")}
        with engine.connect() as connection, pytest.raises(IntegrityError):
            connection.execute(
                text("INSERT INTO online_links (book_id, url) VALUES (1, 'https://a.example/1')")
            )

    def test_a_restore_of_an_archive_of_the_same_rows_builds_the_same_library(self):
        """Owner, Q189: the same rule restores an old backup, through the one
        `move_children`; what this holds is each side's reading of it."""
        children: list[_Child] = [
            ("classifications", 1, ("ddc", "004")),
            ("classifications", 2, ("ddc", "004")),
            ("classifications", 2, ("ddc", "831")),
            ("online_links", 1, ("https://a.example/1",)),
            ("online_links", 2, ("https://a.example/private",)),
            ("book_identifiers", 3, ("asin", "B00J4YQKHY")),
        ]
        ids = self.build(
            [
                {"id": 1, "instance": 1, "adder": 2},
                {"id": 2, "instance": 1, "private": True},
                {"id": 3, "instance": 3, "adder": None},
            ],
            children,
        )
        upgraded = (self.rows(), self.notes())
        assert upgraded[1], "the upgrade wrote no note, so this compares nothing a note decides"
        schema.upgrade_to_head()
        session = SessionLocal()
        try:
            data = backup.build_archive(session)
            manifest = json.loads(zipfile.ZipFile(BytesIO(data)).read(backup.MANIFEST_NAME))
            tables = manifest["tables"]
            tables["notes"] = []
            for table in the_children_move.KEYS:
                archived = {row["id"]: row for row in tables[table]}
                tables[table] = [
                    self._archived_before(archived, row_id, book, key, the_children_move.KEYS[table])
                    for row_id, (child_table, book, key) in zip(ids, children, strict=True)
                    if child_table == table
                ]
            backup.restore(session, TestABookIsAnItemOfAnInstance.with_manifest(data, manifest), _RESTORER)
        finally:
            session.close()

        assert (self.rows(), self.notes()) == upgraded

    @staticmethod
    def _archived_before(
        archived: dict[int, dict[str, Any]],
        row_id: int,
        book: int,
        key: tuple[str, ...],
        names: tuple[str, ...],
    ) -> dict[str, Any]:
        """The row as an archive taken before the revision holds it: the
        archived row, or one shaped after it where the upgrade dropped it."""
        row = dict(archived.get(row_id) or next(iter(archived.values())))
        row.pop("instance_id")
        return {**row, "id": row_id, "book_id": book, **dict(zip(names, key, strict=True))}

    def test_the_revision_imports_only_the_standard_library_sqlalchemy_and_alembic(self):
        """`backup.py` restores an archive taken before this revision through its
        `move_children`, for `TestABookIsAnItemOfAnInstance`'s reason."""
        tree = ast.parse(Path(the_children_move.__file__).read_text())
        imported = {
            ("." * node.level + (node.module or "")).split(".")[0] or "."
            if isinstance(node, ast.ImportFrom)
            else alias.name.split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, ast.Import | ast.ImportFrom)
            for alias in node.names
        }

        assert {"sqlalchemy", "alembic"} <= imported, "the walk found none of the revision's own imports"
        assert imported - sys.stdlib_module_names - {"sqlalchemy", "alembic"} == set()


#: Two covers whose bytes differ, both images a sniff would accept.
_COVER_A: Final = b"\xff\xd8\xff" + b"A" * 8
_COVER_B: Final = b"\x89PNG\r\n\x1a\n" + b"B" * 8


def _version(data: bytes) -> str:
    """The `?v=` a URL written by revision d2f18f1aa623 carries for `data`."""
    return hashlib.sha256(data).hexdigest()[:8]


class TestTheCoverMovesToTheInstance:
    """Revision d2f18f1aa623, which moves the shelf cover and its file from the
    Book to its instance.

    The suite's schema runs it over empty tables and an empty directory, so
    which cover an instance takes, what a losing one leaves and where each file
    lands are exercised here alone.
    """

    PREVIOUS: Final = "6fb3d106f322"
    REVISION: Final = "d2f18f1aa623"

    def build(self, books: list[dict[str, Any]], files: dict[str, bytes], covers_dir: Path) -> None:
        """Members 1 (`kim`) and 2 (`lu`, an admin), an instance per distinct
        `instance`, each Book and each file at the revision before, then the
        upgrade."""
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(
                text(
                    "INSERT INTO users (username, password_hash, is_admin) "
                    "VALUES ('kim', 'x', FALSE), ('lu', 'x', TRUE)"
                )
            )
            for instance in sorted({book["instance"] for book in books}):
                connection.execute(
                    text("INSERT INTO instances (id, title) VALUES (:id, 'Dune')"), {"id": instance}
                )
            for book in books:
                row = {"deleted_at": None, "private": False, "adder": 1, "cover": None, **book}
                connection.execute(
                    text(
                        "INSERT INTO books"
                        " (id, instance_id, added_by_user_id, is_private, deleted_at, cover_url) "
                        "VALUES (:id, :instance, :adder, :private, :deleted_at, :cover)"
                    ),
                    row,
                )
            connection.commit()
        for name, data in files.items():
            (covers_dir / name).write_bytes(data)
        schema.upgrade_to(self.REVISION)

    @staticmethod
    def read(statement: str) -> list[tuple[Any, ...]]:
        with engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text(statement))]

    def covers(self) -> dict[int, str | None]:
        return dict(self.read("SELECT id, cover_url FROM instances ORDER BY id"))

    def notes(self) -> list[tuple[Any, ...]]:
        return [
            (book, user, bool(private), content.splitlines()[1:])
            for book, user, private, content in self.read(
                "SELECT book_id, user_id, is_private, content FROM notes ORDER BY book_id"
            )
        ]

    @staticmethod
    def on_disk(covers_dir: Path) -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in sorted(covers_dir.iterdir())}

    def test_a_held_cover_becomes_its_instances_file_and_the_book_loses_the_column(self, covers_dir):
        self.build([{"id": 1, "instance": 1, "cover": "/covers/1.jpg"}], {"1.jpg": _COVER_A}, covers_dir)

        assert self.covers() == {1: f"/covers/1.jpg?v={_version(_COVER_A)}"}
        assert self.on_disk(covers_dir) == {"1.jpg": _COVER_A}
        assert "cover_url" not in {column["name"] for column in inspect(engine).get_columns("books")}
        assert self.notes() == []

    def test_a_file_named_by_a_book_whose_id_another_instance_takes_is_read_before_it_is_overwritten(
        self, covers_dir
    ):
        """Book 102 is a copy in instance 101, and instance 102 is another work
        whose cover is Book 100's: `102.jpg` is one move's source and another's
        target, and Book 100 is moved first."""
        self.build(
            [
                {"id": 100, "instance": 102, "cover": "/covers/100.jpg"},
                {"id": 101, "instance": 101},
                {"id": 102, "instance": 101, "cover": "/covers/102.jpg"},
            ],
            {"100.jpg": _COVER_B, "102.jpg": _COVER_A},
            covers_dir,
        )

        assert self.on_disk(covers_dir) == {"101.jpg": _COVER_A, "102.jpg": _COVER_B}
        assert self.covers() == {
            101: f"/covers/101.jpg?v={_version(_COVER_A)}",
            102: f"/covers/102.jpg?v={_version(_COVER_B)}",
        }

    def test_a_losing_remote_cover_is_its_items_private_note(self, covers_dir):
        self.build(
            [
                {"id": 1, "instance": 1, "adder": 2, "cover": "https://a.example/1.jpg"},
                {"id": 2, "instance": 1, "cover": "https://a.example/2.jpg"},
            ],
            {},
            covers_dir,
        )

        assert self.covers() == {1: "https://a.example/1.jpg"}
        assert self.notes() == [(2, 1, True, ["Cover: https://a.example/2.jpg"])]

    def test_a_private_copys_cover_never_reaches_a_public_instance_that_has_none(self, covers_dir):
        """Owner, Q189: a gap is filled only from the winner's audience."""
        self.build(
            [
                {"id": 1, "instance": 1, "adder": 2},
                {"id": 2, "instance": 1, "private": True, "cover": "https://a.example/2.jpg"},
            ],
            {},
            covers_dir,
        )

        assert self.covers() == {1: None}
        assert self.notes() == [(2, 1, True, ["Cover: https://a.example/2.jpg"])]

    def test_a_losing_file_whose_bytes_differ_becomes_a_further_image_of_its_item(self, covers_dir):
        self.build(
            [
                {"id": 1, "instance": 1, "cover": "/covers/1.jpg"},
                {"id": 2, "instance": 1, "cover": "/covers/2.png"},
            ],
            {"1.jpg": _COVER_A, "2.png": _COVER_B},
            covers_dir,
        )

        [(image, book, extension)] = self.read("SELECT id, book_id, extension FROM cover_images")
        assert (book, extension) == (2, "png")
        assert self.on_disk(covers_dir) == {"1.jpg": _COVER_A, f"image_{image}.png": _COVER_B}
        assert self.notes() == [
            (2, 1, True, ["Cover: an uploaded image, kept among this copy's further images"])
        ]

    def test_a_losing_file_with_the_winners_bytes_leaves_nothing(self, covers_dir):
        """`add_copy` duplicated its original's file, so this is the common case."""
        self.build(
            [
                {"id": 1, "instance": 1, "cover": "/covers/1.jpg"},
                {"id": 2, "instance": 1, "cover": "/covers/2.jpg"},
            ],
            {"1.jpg": _COVER_A, "2.jpg": _COVER_A},
            covers_dir,
        )

        assert self.on_disk(covers_dir) == {"1.jpg": _COVER_A}
        assert self.read("SELECT id FROM cover_images") == []
        assert self.notes() == []

    def test_a_held_url_whose_file_is_missing_reads_as_no_cover(self, covers_dir):
        self.build(
            [
                {"id": 1, "instance": 1, "cover": "/covers/1.jpg"},
                {"id": 2, "instance": 1, "cover": "https://a.example/2.jpg"},
            ],
            {},
            covers_dir,
        )

        assert self.covers() == {1: "https://a.example/2.jpg"}
        assert self.notes() == []

    def test_a_winning_url_naming_another_books_file_takes_no_file(self, covers_dir):
        """Book 1's URL names private Book 2's file, which the route served
        only under Book 2's read rule. Taken, Book 2's bytes would show under
        instance 1."""
        self.build(
            [
                {"id": 1, "instance": 1, "cover": "/covers/2.png"},
                {"id": 2, "instance": 2, "private": True, "cover": "/covers/2.png"},
            ],
            {"2.png": _COVER_B},
            covers_dir,
        )

        assert self.covers() == {1: None, 2: f"/covers/2.png?v={_version(_COVER_B)}"}
        assert self.on_disk(covers_dir) == {"2.png": _COVER_B}

    def test_a_losing_url_naming_another_books_file_leaves_no_image(self, covers_dir):
        """The same URL on a copy that loses: kept, it would be a further image
        of Book 3 holding Book 2's bytes."""
        self.build(
            [
                {"id": 1, "instance": 1, "cover": "/covers/1.jpg"},
                {"id": 2, "instance": 2, "private": True, "cover": "/covers/2.png"},
                {"id": 3, "instance": 1, "cover": "/covers/2.png"},
            ],
            {"1.jpg": _COVER_A, "2.png": _COVER_B},
            covers_dir,
        )

        assert self.read("SELECT id FROM cover_images") == []
        assert self.on_disk(covers_dir) == {"1.jpg": _COVER_A, "2.png": _COVER_B}

    def test_a_staging_directory_an_earlier_attempt_left_is_emptied_first(self, covers_dir):
        """A copy that ran out of disk leaves staged files behind, and a rerun
        draws other image ids. Reused, the leftover failed the final removal
        after every file was placed."""
        staging = covers_dir / "staging-d2f18f1aa623"
        staging.mkdir()
        (staging / "image_999.png").write_bytes(_COVER_B)

        self.build([{"id": 1, "instance": 1, "cover": "/covers/1.jpg"}], {"1.jpg": _COVER_A}, covers_dir)

        assert self.on_disk(covers_dir) == {"1.jpg": _COVER_A}

    def test_the_downgrade_gives_every_item_its_instances_cover_staged_the_same_way(self, covers_dir):
        """After the upgrade `101.jpg` is instance 101's and `102.jpg` instance
        102's, and the downgrade writes Book 102's cover over `102.jpg`."""
        from alembic import command

        self.build(
            [
                {"id": 100, "instance": 102, "cover": "/covers/100.jpg"},
                {"id": 101, "instance": 101},
                {"id": 102, "instance": 101, "cover": "/covers/102.jpg"},
            ],
            {"100.jpg": _COVER_B, "102.jpg": _COVER_A},
            covers_dir,
        )

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert self.on_disk(covers_dir) == {"100.jpg": _COVER_B, "101.jpg": _COVER_A, "102.jpg": _COVER_A}
        assert self.read("SELECT id, cover_url FROM books ORDER BY id") == [
            (100, f"/covers/100.jpg?v={_version(_COVER_B)}"),
            (101, f"/covers/101.jpg?v={_version(_COVER_A)}"),
            (102, f"/covers/102.jpg?v={_version(_COVER_A)}"),
        ]
        assert "cover_url" not in {column["name"] for column in inspect(engine).get_columns("instances")}

    def test_the_revision_imports_only_the_standard_library_sqlalchemy_alembic_and_config(self):
        """`backup.py` restores an archive taken before this revision through its
        `move_cover`, for `TestABookIsAnItemOfAnInstance`'s reason. `config` is
        read for the covers directory alone, inside `_covers_dir`."""
        tree = ast.parse(Path(the_cover_moves.__file__).read_text())
        imported = {
            ("." * node.level + (node.module or "")).split(".")[0] or "."
            if isinstance(node, ast.ImportFrom)
            else alias.name.split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, ast.Import | ast.ImportFrom)
            for alias in node.names
        }

        assert {"sqlalchemy", "alembic"} <= imported, "the walk found none of the revision's own imports"
        assert imported - sys.stdlib_module_names - {"sqlalchemy", "alembic", "config"} == set()


class TestEachRevisionCommitsOnItsOwn:
    """`env.py` passes `transaction_per_migration`, so a revision that fails
    leaves every revision before it in the same run committed and stamped.

    Without it Postgres ran the whole chain as one transaction and rolled back
    6fb3d106f322 with d2f18f1aa623. SQLite commits per revision either way, so
    only the Postgres arm is red without it. d2f18f1aa623 is failed at its last
    step, the staging directory, by a file holding the name."""

    PREVIOUS: Final = "fa51feae1ebc"
    REVISION: Final = "d2f18f1aa623"

    def test_a_failed_revision_keeps_the_one_before_it_committed(self, covers_dir):
        at_revision(self.PREVIOUS)
        (covers_dir / "1.jpg").write_bytes(_COVER_A)
        blocker = covers_dir / "staging-d2f18f1aa623"
        blocker.write_bytes(b"")
        try:
            with pytest.raises(FileExistsError):
                schema.upgrade_to(self.REVISION)
        finally:
            # Before the teardown rebuilds head, which runs this revision again.
            blocker.unlink()

        assert current_revision() == "6fb3d106f322"


def _past_its_width(constraint: str) -> set[str]:
    """What refuses a value longer than its column's declared `String(n)`.

    The width is the rule, and both engines refuse the write. Postgres refuses
    it at the `varchar(n)` itself, before any CHECK runs, so the CHECK's name is
    never in its message; SQLite ignores a declared width, so there the CHECK's
    length arm, `constraint`, is what holds it.
    """
    return {constraint} if engine.dialect.name == "sqlite" else {"value too long for type character varying"}


#: A typed row the add form would write, as a Core insert writes it.
_TYPED_ROW: Final[dict[str, object]] = {
    "source": "added_0123abcd",
    "rank": 100,
    "transport": "sru",
    "base_url": "https://catalogue.example/sru",
    "reader": "marc_plain",
    "answers_lookup": True,
    "answers_search": False,
    "metered": False,
    "needs_key": False,
    "sru_version": "1.2",
    "query_parameter": "query",
    "record_schema": "marcxml",
    "isbn_index": "bath.isbn",
    "lookup_records": 1,
    "requires_isbn_claim": True,
    "timeout_seconds": 5.0,
    "is_seeded": False,
    "label": "A regional catalogue",
    "added_at": datetime(2026, 11, 25),
    "enabled": True,
}


class TestALibraryForksAndTypesItsCatalogues:
    """`6fb3d106f322`: the kind rule, the typed rule, the fork overlay's bound,
    and the upgrade reconciling an archive that predates them. Run on whichever
    engine the suite points at, against the migrated schema."""

    PREVIOUS: Final = "fa51feae1ebc"
    REVISION: Final = "6fb3d106f322"

    @staticmethod
    def _insert(table: str, row: dict[str, object]) -> None:
        with engine.begin() as connection:
            connection.execute(Base.metadata.tables[table].insert(), row)

    def test_a_typed_row_the_add_form_writes_lands(self):
        at_head()
        self._insert("catalogue_targets", _TYPED_ROW)

    KIND: Final = "ck_catalogue_targets_kind"
    TYPED: Final = "ck_catalogue_targets_typed"

    @pytest.mark.parametrize(
        ("overrides", "refused_by"),
        [
            ({"source": "dnb"}, {KIND}),
            ({"source": "added_0123ABCD"}, {KIND}),
            ({"source": "added_0123abc"}, {KIND}),
            ({"is_seeded": True}, {KIND}),
            ({"label": None}, {KIND}),
            ({"label": ""}, {TYPED}),
            ({"label": "x" * 81}, _past_its_width(TYPED)),
            ({"added_at": None}, {KIND}),
            ({"transport": "bespoke"}, {TYPED}),
            ({"answers_lookup": False}, {TYPED}),
            ({"answers_search": True}, {TYPED}),
            ({"metered": True}, {TYPED}),
            ({"needs_key": True}, {TYPED}),
            # `ck_catalogue_targets_isbn_claim` refuses it too, so either may
            # report it: the typed clause is witnessed alone below.
            ({"requires_isbn_claim": False}, {TYPED, "ck_catalogue_targets_isbn_claim"}),
            ({"reads_author_identifiers": True}, {TYPED}),
            ({"timeout_seconds": None}, {TYPED}),
            ({"lookup_records": 0}, {TYPED}),
            ({"lookup_records": 6}, {TYPED}),
            ({"title_index": "dc.title"}, {TYPED}),
            ({"title_query_shape": "anded_terms"}, {TYPED}),
            ({"search_multiplier": 1}, {TYPED}),
            ({"search_cap": 1}, {TYPED}),
            ({"record_schema": "marc xml"}, {TYPED}),
            ({"record_schema": "info:srw/schema/1/marcxml"}, {TYPED}),
            # Inside the charset, one byte over: the byte arm alone refuses it.
            ({"record_schema": "m" * 33}, _past_its_width(TYPED)),
        ],
        ids=lambda value: (
            ",".join(f"{k}={v!r:.20}" for k, v in value.items()) if isinstance(value, dict) else ""
        ),
    )
    def test_a_typed_row_outside_the_rule_is_refused(
        self, overrides: dict[str, object], refused_by: set[str]
    ):
        at_head()
        with pytest.raises(REFUSED_BY_THE_DATABASE) as refusal:
            self._insert("catalogue_targets", _TYPED_ROW | overrides)
        assert any(name in str(refusal.value) for name in refused_by), str(refusal.value)[:300]

    @pytest.mark.parametrize(
        "overrides",
        [{"enabled": False}, {"added_at": datetime(2026, 11, 25)}],
        ids=["switched-off", "dated"],
    )
    def test_a_seeded_row_carrying_a_typed_rows_field_is_refused(self, overrides: dict[str, object]):
        at_head()
        seeded = dict(a_catalogue_source_becomes_a_row._SEEDED_ROWS[1]) | overrides
        with pytest.raises(REFUSED_BY_THE_DATABASE) as refusal:
            self._insert("catalogue_targets", seeded)
        assert self.KIND in str(refusal.value)

    @pytest.mark.sqlite_only(reason="Postgres text holds no NUL, and a boolean column no 2")
    @pytest.mark.parametrize(
        ("column", "value", "constraint"),
        [
            # `GLOB` stops at a NUL, so only the top level clause sees past it.
            ("source", b"added_0123abcd\x00x", KIND),
            ("record_schema", b"marc\x00xml", TYPED),
            ("label", b"A\x00regional catalogue", TYPED),
            # Neither 0 nor 1, which SQLite's affinity admits: the `ELSE 0` arm.
            ("is_seeded", 2, KIND),
        ],
        ids=["nul-in-the-key", "nul-in-the-schema", "nul-in-the-label", "a-third-kind"],
    )
    def test_a_value_only_a_top_level_or_else_clause_sees_is_refused(
        self, column: str, value: object, constraint: str
    ):
        at_head()
        row = _as_core_writes_it("catalogue_targets", _TYPED_ROW)
        values = ", ".join(
            f"CAST(x'{value.hex()}' AS TEXT)" if name == column and isinstance(value, bytes) else f":{name}"
            for name in row
        )
        bound = row | ({} if isinstance(value, bytes) else {column: value})
        with engine.begin() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(
                text(f"INSERT INTO catalogue_targets ({', '.join(row)}) VALUES ({values})"), bound
            )

        assert constraint in str(refusal.value)

    @pytest.mark.sqlite_only(reason="builds the table alone on a SQLite engine of its own")
    def test_the_typed_rule_refuses_a_row_claiming_no_isbn_on_its_own(self):
        """`ck_catalogue_targets_isbn_claim` refuses the same row, so in the
        migrated table it masks this clause; here it is not installed, and the
        typed rule is the only one left to refuse."""
        alone = MetaData()
        table = Base.metadata.tables["catalogue_targets"].to_metadata(alone)
        for constraint in list(table.constraints):
            if isinstance(constraint, CheckConstraint) and constraint.name not in {self.KIND, self.TYPED}:
                table.constraints.discard(constraint)
        throwaway = create_engine("sqlite://")
        alone.create_all(throwaway)

        with throwaway.begin() as connection:
            connection.execute(table.insert(), _TYPED_ROW)
        with throwaway.begin() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(
                table.insert(), _TYPED_ROW | {"source": "added_0123abce", "requires_isbn_claim": False}
            )

        assert self.TYPED in str(refusal.value)

    @pytest.mark.sqlite_only(reason="a lead byte is text SQLite stores and Postgres refuses as encoding")
    def test_an_actor_name_behind_a_lead_byte_is_refused(self):
        """One counted character and two hundred bytes: the byte arm alone faces it."""
        at_head()
        smuggled = b"k" + b"\xc0" + b"\x80" * (4 * models.USERNAME_MAX)
        with engine.begin() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(
                text(
                    "INSERT INTO catalogue_roster_events (actor_name, action) "
                    f"VALUES (CAST(x'{smuggled.hex()}' AS TEXT), 'forked')"
                )
            )

        assert "ck_catalogue_roster_events_names" in str(refusal.value)

    NAMES: Final = "ck_catalogue_roster_events_names"

    @pytest.mark.parametrize(
        ("overrides", "refused_by"),
        [
            ({"actor_name": ""}, {NAMES}),
            ({"actor_name": "k" * 51}, _past_its_width(NAMES)),
            ({"subject": ""}, {NAMES}),
            ({"subject": "DNB"}, {NAMES}),
            ({"subject": "x" * 33}, _past_its_width(NAMES)),
        ],
        ids=[
            "no-actor",
            "a-long-actor",
            "an-empty-subject",
            "a-subject-outside-the-charset",
            "a-long-subject",
        ],
    )
    def test_a_history_row_outside_its_names_is_refused(
        self, overrides: dict[str, object], refused_by: set[str]
    ):
        at_head()
        row = {"actor_name": "kim", "action": "forked", "subject": "dnb"} | overrides
        with pytest.raises(REFUSED_BY_THE_DATABASE) as refusal:
            self._insert("catalogue_roster_events", row)
        assert any(name in str(refusal.value) for name in refused_by), str(refusal.value)[:300]

    @pytest.mark.sqlite_only(reason="Postgres text holds no NUL")
    @pytest.mark.parametrize(
        ("column", "value"),
        # `length` and `GLOB` stop at the NUL, so the NUL clause alone sees past it.
        [("actor_name", b"kim\x00" + b"k" * 60), ("subject", b"dnb\x00DNB")],
        ids=["nul-in-the-actor", "nul-in-the-subject"],
    )
    def test_a_history_name_carrying_a_nul_is_refused(self, column: str, value: bytes):
        at_head()
        row = {"actor_name": "kim", "action": "forked", "subject": "dnb"}
        values = ", ".join(
            f"CAST(x'{value.hex()}' AS TEXT)" if name == column else f":{name}" for name in row
        )
        with engine.begin() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(
                text(f"INSERT INTO catalogue_roster_events ({', '.join(row)}) VALUES ({values})"), row
            )

        assert self.NAMES in str(refusal.value)

    def test_a_seeded_row_carrying_a_label_is_refused(self):
        at_head()
        seeded = dict(a_catalogue_source_becomes_a_row._SEEDED_ROWS[1]) | {"label": "Mine"}
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            self._insert("catalogue_targets", seeded)

    @pytest.mark.sqlite_only(reason="a lead byte is text SQLite stores and Postgres refuses as encoding")
    def test_a_label_behind_a_lead_byte_is_refused(self):
        """One `x'C0'` and its continuation bytes is one counted character, so
        the byte arm is the only clause facing it."""
        at_head()
        smuggled = b"A" + b"\xc0" + b"\x80" * (4 * models.TARGET_LABEL_MAX)
        row = _as_core_writes_it("catalogue_targets", _TYPED_ROW | {"label": None})
        columns = ", ".join(row)
        values = ", ".join(
            f"CAST(x'{smuggled.hex()}' AS TEXT)" if name == "label" else f":{name}" for name in row
        )
        with engine.begin() as connection, pytest.raises(IntegrityError) as refusal:
            connection.execute(text(f"INSERT INTO catalogue_targets ({columns}) VALUES ({values})"), row)

        assert "ck_catalogue_targets_typed" in str(refusal.value)

    @pytest.mark.parametrize("timeout", [0.0, 10.5, float("nan")])
    def test_a_fork_timeout_outside_the_bound_is_refused(self, timeout: float):
        at_head()
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            self._insert("catalogue_target_forks", {"source": "dnb", "timeout_seconds": timeout})

    def test_the_upgrade_seeds_every_row_and_drops_an_archived_typed_key(self):
        from alembic import command

        at_revision(self.PREVIOUS)
        seeded = dict(a_catalogue_source_becomes_a_row._SEEDED_ROWS[1])
        # The columns as they stood at `PREVIOUS`, which is the shape an
        # archive written then carries: the model's table already has three more.
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM catalogue_targets"))
            for row in (seeded | {"is_seeded": False}, seeded | {"source": "added_0123abcd"}):
                connection.execute(
                    text(
                        f"INSERT INTO catalogue_targets ({', '.join(row)}) "
                        f"VALUES ({', '.join(f':{column}' for column in row)})"
                    ),
                    row,
                )

        command.upgrade(schema._alembic_config(), self.REVISION)

        with engine.connect() as connection:
            rows = connection.execute(text("SELECT source, is_seeded, enabled FROM catalogue_targets")).all()
        reconciled = [(source, bool(flag), bool(on)) for source, flag, on in rows]
        assert reconciled == [(seeded["source"], True, True)]

    def test_the_downgrade_drops_typed_rows_and_both_tables(self):
        from alembic import command

        at_head()
        self._insert("catalogue_targets", _TYPED_ROW)

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            typed = connection.execute(
                text("SELECT count(*) FROM catalogue_targets WHERE source = 'added_0123abcd'")
            ).scalar()
        assert typed == 0
        assert {"catalogue_target_forks", "catalogue_roster_events"}.isdisjoint(table_names())
        assert {"label", "added_at", "enabled"}.isdisjoint(
            column["name"] for column in inspect(engine).get_columns("catalogue_targets")
        )
        assert {self.KIND, self.TYPED}.isdisjoint(
            check["name"] for check in inspect(engine).get_check_constraints("catalogue_targets")
        )


class TestACopyCanBeWithdrawn:
    """`3c7e1a9d5b20`: `ck_books_ownership` admits `withdrawn`, and the downgrade
    narrows it again without leaving a row the narrower list refuses. Run on
    whichever engine the suite points at."""

    PREVIOUS: Final = "e8c4b19a2f6d"
    REVISION: Final = "3c7e1a9d5b20"

    @staticmethod
    def _copy(ownership: str, condition: str | None = None) -> None:
        with engine.begin() as connection:
            instance = connection.execute(
                text("INSERT INTO instances (title) VALUES ('Dune') RETURNING id")
            ).scalar_one()
            connection.execute(
                text(
                    "INSERT INTO books (instance_id, is_private, ownership, condition) "
                    "VALUES (:instance, FALSE, :ownership, :condition)"
                ),
                {"instance": instance, "ownership": ownership, "condition": condition},
            )

    @staticmethod
    def _copies() -> list[tuple[str, str | None]]:
        with engine.connect() as connection:
            rows = connection.execute(text("SELECT ownership, condition FROM books ORDER BY id")).all()
        return [(str(ownership), condition) for ownership, condition in rows]

    def test_the_upgrade_admits_a_withdrawn_copy(self):
        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)

        self._copy("withdrawn")

        assert self._copies() == [("withdrawn", None)]

    def test_an_ownership_outside_the_enum_is_still_refused(self):
        at_head()
        with pytest.raises(REFUSED_BY_THE_DATABASE) as refusal:
            self._copy("borrowed")
        assert "ck_books_ownership" in str(refusal.value)

    def test_the_downgrade_writes_withdrawn_back_as_not_owned_and_damaged_as_poor(self):
        from alembic import command

        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        self._copy("withdrawn", "damaged")

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert self._copies() == [("not_owned", "poor")]

    def test_the_downgrade_refuses_a_withdrawn_copy_again(self):
        from alembic import command

        at_head()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with pytest.raises(REFUSED_BY_THE_DATABASE):
            self._copy("withdrawn")


class TestARecordNamesItsTypedCatalogue:
    """`e8c4b19a2f6d`: `instances.record_typed_catalogue`, a key of
    `catalogue_targets` that removing the row nulls. Run on whichever engine the
    suite points at, so the `SET NULL` is the server's own on Postgres."""

    PREVIOUS: Final = "d2f18f1aa623"
    REVISION: Final = "e8c4b19a2f6d"
    FOREIGN_KEY: Final = "fk_instances_record_typed_catalogue"

    @staticmethod
    def _named() -> list[tuple[int, str | None]]:
        with engine.connect() as connection:
            rows = connection.execute(text("SELECT id, record_typed_catalogue FROM instances ORDER BY id"))
            return [(id_, key) for id_, key in rows]

    def test_the_upgrade_keeps_every_instance_naming_none(self):
        at_revision(self.PREVIOUS)
        with engine.begin() as connection:
            connection.execute(text("INSERT INTO instances (id, title) VALUES (7, 'Dune')"))

        schema.upgrade_to(self.REVISION)

        assert self._named() == [(7, None)]

    def test_removing_the_typed_catalogue_nulls_the_key_and_keeps_the_instance(self):
        at_revision(self.REVISION)
        with engine.begin() as connection:
            connection.execute(Base.metadata.tables["catalogue_targets"].insert(), _TYPED_ROW)
            connection.execute(
                text("INSERT INTO instances (id, title, record_typed_catalogue) VALUES (7, 'Dune', :key)"),
                {"key": _TYPED_ROW["source"]},
            )
        assert self._named() == [(7, _TYPED_ROW["source"])], "nothing named it, so this measures nothing"

        with engine.begin() as connection:
            connection.execute(
                text("DELETE FROM catalogue_targets WHERE source = :key"), {"key": _TYPED_ROW["source"]}
            )

        assert self._named() == [(7, None)]

    def test_the_downgrade_drops_the_column_and_its_key_and_keeps_the_instance(self):
        from alembic import command

        at_revision(self.REVISION)
        with engine.begin() as connection:
            connection.execute(Base.metadata.tables["catalogue_targets"].insert(), _TYPED_ROW)
            connection.execute(
                text("INSERT INTO instances (id, title, record_typed_catalogue) VALUES (7, 'Dune', :key)"),
                {"key": _TYPED_ROW["source"]},
            )

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        columns = {column["name"] for column in inspect(engine).get_columns("instances")}
        assert "record_typed_catalogue" not in columns
        assert self.FOREIGN_KEY not in {key["name"] for key in inspect(engine).get_foreign_keys("instances")}
        with engine.connect() as connection:
            assert connection.execute(text("SELECT id FROM instances")).scalars().all() == [7]


class TestACollectionCanBeReserved:
    """`da7068a44e9c`: `collections.access`, open for every collection that was
    there, closed by `ck_collections_access`, and dropped again by the
    downgrade. Run on whichever engine the suite points at."""

    PREVIOUS: Final = "c4e9a2f71d38"
    REVISION: Final = "da7068a44e9c"

    @staticmethod
    def _shelf(access: str | None = None) -> None:
        """A collection named Reference, with `access` when given and the column's default otherwise."""
        statement = (
            "INSERT INTO collections (name, name_folded) VALUES ('Reference', 'reference')"
            if access is None
            else "INSERT INTO collections (name, name_folded, access) "
            "VALUES ('Reference', 'reference', :access)"
        )
        with engine.begin() as connection:
            connection.execute(text(statement), {} if access is None else {"access": access})

    def test_the_upgrade_reads_every_existing_collection_as_open(self):
        at_revision(self.PREVIOUS)
        self._shelf()

        schema.upgrade_to(self.REVISION)

        with engine.connect() as connection:
            assert connection.execute(text("SELECT name, access FROM collections")).all() == [
                ("Reference", "open")
            ]

    def test_an_access_outside_the_enum_is_refused(self):
        at_head()
        with pytest.raises(REFUSED_BY_THE_DATABASE) as refusal:
            self._shelf(access="secret")
        assert "ck_collections_access" in str(refusal.value)

    def test_the_downgrade_drops_the_column_and_keeps_the_collection(self):
        from alembic import command

        at_revision(self.REVISION)
        self._shelf(access="reserved")

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert "access" not in {column["name"] for column in inspect(engine).get_columns("collections")}
        with engine.connect() as connection:
            assert connection.execute(text("SELECT name FROM collections")).scalars().all() == ["Reference"]


class TestACollectionCanBeRestricted:
    """`b3d71e5a9c20`: `ck_collections_access` widens to `restricted`, and the
    downgrade refuses while a collection carries it, since the revision before
    would show that shelf to every member. Run on whichever engine the suite
    points at."""

    PREVIOUS: Final = "262cc5ac8939"
    REVISION: Final = "b3d71e5a9c20"

    @staticmethod
    def _shelf(access: str) -> None:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO collections (name, name_folded, access) "
                    "VALUES ('Archive', 'archive', :access)"
                ),
                {"access": access},
            )

    def test_the_upgrade_admits_a_restricted_collection(self):
        at_revision(self.PREVIOUS)
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            self._shelf("restricted")

        schema.upgrade_to(self.REVISION)
        self._shelf("restricted")

        with engine.connect() as connection:
            accesses = connection.execute(text("SELECT access FROM collections")).scalars().all()
        assert accesses == ["restricted"]

    def test_the_downgrade_narrows_the_check_when_nothing_is_restricted(self):
        from alembic import command

        at_revision(self.REVISION)
        self._shelf("reserved")

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            accesses = connection.execute(text("SELECT access FROM collections")).scalars().all()
        assert accesses == ["reserved"]
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            self._shelf("restricted")

    def test_the_downgrade_refuses_while_a_collection_is_restricted(self):
        from alembic import command

        at_revision(self.REVISION)
        self._shelf("restricted")

        with pytest.raises(RuntimeError, match="restricted"):
            command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            accesses = connection.execute(text("SELECT access FROM collections")).scalars().all()
        assert accesses == ["restricted"]


class TestAHouseholdAlreadyRunningHasChosen:
    """`a828e1f04c7d`: an install with users and no `library_mode` row gains
    `false`, so a household upgrading never meets the first run screen; an
    empty install gains nothing, and a stored answer is left as it is."""

    PREVIOUS: Final = "c831d5e2a9f4"
    REVISION: Final = "a828e1f04c7d"

    @staticmethod
    def _stored() -> object:
        with engine.connect() as connection:
            return connection.execute(text("SELECT value FROM settings WHERE key = 'library_mode'")).scalar()

    @staticmethod
    def _upgrade_over(*, users: bool, library_mode: str | None = None, null_row: bool = False) -> object:
        """The `library_mode` row after upgrading an install shaped as given:
        a row holding `library_mode`, or NULL with `null_row`, or none."""
        at_revision(TestAHouseholdAlreadyRunningHasChosen.PREVIOUS)
        with engine.begin() as connection:
            if users:
                connection.execute(
                    text("INSERT INTO users (username, password_hash, is_admin) VALUES ('kim','x',TRUE)")
                )
            if library_mode is not None or null_row:
                connection.execute(
                    text("INSERT INTO settings (key, value) VALUES ('library_mode', :value)"),
                    {"value": library_mode},
                )
        schema.upgrade_to(TestAHouseholdAlreadyRunningHasChosen.REVISION)
        return TestAHouseholdAlreadyRunningHasChosen._stored()

    def test_an_install_with_users_and_no_row_gains_false(self):
        assert self._upgrade_over(users=True) == "false"

    def test_an_empty_install_gains_nothing(self):
        assert self._upgrade_over(users=False) is None

    def test_a_stored_true_is_untouched(self):
        assert self._upgrade_over(users=True, library_mode="true") == "true"

    def test_a_null_row_is_filled(self):
        assert self._upgrade_over(users=True, null_row=True) == "false"

    def test_a_downgrade_keeps_a_stored_true(self):
        from alembic import command

        self._upgrade_over(users=True, library_mode="true")
        # Alembic directly: schema.py only ever moves forward.
        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert self._stored() == "true"

    def test_a_downgrade_takes_back_the_false_it_wrote(self):
        from alembic import command

        self._upgrade_over(users=True)
        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert self._stored() is None


def _export_page_plan() -> list[str]:
    """The SQLite plan of the MARCXML export's page read, as the driver received it."""
    issued: list[tuple[str, Any]] = []

    def record(_conn: Any, _cursor: Any, statement: str, parameters: Any, *_rest: Any) -> None:
        issued.append((statement, parameters))

    session = SessionLocal()
    event.listen(engine, "before_cursor_execute", record)
    try:
        # The route's own helper, so the plan is of the query the export runs.
        _items_after(session, 1, 0, 100)
    finally:
        event.remove(engine, "before_cursor_execute", record)
        session.close()
    # The page read itself: a connect pragma or an autobegin statement routed
    # through the listener would otherwise be planned in its place.
    statement, parameters = next(
        (statement, parameters)
        for statement, parameters in issued
        if statement.lstrip().upper().startswith("SELECT") and "FROM books" in statement
    )
    with engine.connect() as connection:
        plan = connection.exec_driver_sql(f"EXPLAIN QUERY PLAN {statement}", parameters).all()
    return [str(row[-1]) for row in plan]


class TestTheExportReadsThePageItAsksFor:
    """Revision ad3a0a53bd15 and `models.Book`'s `ix_books_deleted_at_instance_id`.

    SQLite runs with no statistics, so a plan does not depend on the rows and an
    empty database shows the plan a full one gets. The two reflection arms are
    engine neutral, so the gate runs them under `backend-pg` as well.
    """

    PREVIOUS = "d825b2a7c4e1"
    REVISION = "ad3a0a53bd15"
    SORTED = "USE TEMP B-TREE FOR ORDER BY"

    @staticmethod
    def _indexes() -> dict[str, list[str | None]]:
        return {str(index["name"]): index["column_names"] for index in inspect(engine).get_indexes("books")}

    def test_the_upgrade_adds_the_instance_order_index_beside_the_plain_one(self):
        at_revision(self.PREVIOUS)

        schema.upgrade_to(self.REVISION)

        indexes = self._indexes()
        assert indexes["ix_books_deleted_at_instance_id"] == ["deleted_at", "instance_id"]
        assert indexes["ix_books_deleted_at"] == ["deleted_at"]

    def test_the_model_declares_the_index_the_revision_builds(self):
        """`TestTheMigrationsAndTheModelsAgree` compares no indexes, and a
        `metadata.create_all` database is built from the model alone."""
        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)

        books = Base.metadata.tables["books"]
        declared = {str(index.name): [column.name for column in index.columns] for index in books.indexes}

        for name in ("ix_books_deleted_at_instance_id", "ix_books_deleted_at"):
            assert declared[name] == self._indexes()[name]

    def test_the_downgrade_drops_the_instance_order_index_and_keeps_the_plain_one(self):
        from alembic import command

        at_revision(self.REVISION)

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        indexes = self._indexes()
        assert "ix_books_deleted_at_instance_id" not in indexes
        assert indexes["ix_books_deleted_at"] == ["deleted_at"]

    @pytest.mark.sqlite_only(reason="reads SQLite's query plan")
    def test_without_the_index_each_page_sorts_the_shelf(self):
        """The arm that says the check can see a sort at all.

        Taken at head with the index dropped, not at `PREVIOUS`: the head ORM
        selects every column a later revision adds, which `PREVIOUS` lacks.
        """
        at_head()
        with engine.begin() as connection:
            connection.exec_driver_sql("DROP INDEX ix_books_deleted_at_instance_id")

        assert self.SORTED in _export_page_plan()

    @pytest.mark.sqlite_only(reason="reads SQLite's query plan")
    def test_after_the_upgrade_a_page_is_read_in_instance_order(self):
        at_head()

        plan = _export_page_plan()

        assert self.SORTED not in plan
        assert any("ix_books_deleted_at_instance_id" in line for line in plan)


class TestEveryOlderOwnedCopyIsNumbered:
    """`e830f2c6b9a3`: every owned copy without an accession number gets the one
    `accession.mint` gives its id, and every other row is left as it was. Run on
    whichever engine the suite points at."""

    PREVIOUS: Final = "d830b4e1a7c2"
    REVISION: Final = "e830f2c6b9a3"

    @staticmethod
    def _copy(ownership: str = "owned", **book: Any) -> int:
        with engine.begin() as connection:
            return book_at_head(connection, "Dune", is_private=False, ownership=ownership, **book)

    @staticmethod
    def _numbers() -> dict[int, str | None]:
        with engine.connect() as connection:
            rows = connection.execute(text("SELECT id, accession FROM books")).all()
        return {int(book_id): number for book_id, number in rows}

    def test_an_owned_copy_gets_the_number_minted_from_its_id(self):
        import accession

        at_revision(self.PREVIOUS)
        book_id = self._copy()

        schema.upgrade_to(self.REVISION)

        assert self._numbers() == {book_id: accession.mint(book_id)}

    def test_a_copy_that_is_not_owned_stays_unnumbered(self):
        at_revision(self.PREVIOUS)
        book_id = self._copy("unknown")

        schema.upgrade_to(self.REVISION)

        assert self._numbers() == {book_id: None}

    def test_an_id_whose_code_another_copy_holds_stays_unnumbered(self):
        import accession

        at_revision(self.PREVIOUS)
        unnumbered = self._copy()
        holder = self._copy(accession=accession.mint(unnumbered))

        schema.upgrade_to(self.REVISION)

        assert self._numbers() == {unnumbered: None, holder: accession.mint(unnumbered)}

    def test_an_id_past_what_a_number_carries_stays_unnumbered(self):
        import accession

        at_revision(self.PREVIOUS)
        book_id = self._copy(id=accession.MAX_SERIAL + 1)

        schema.upgrade_to(self.REVISION)

        assert self._numbers() == {book_id: None}

    def test_several_copies_are_each_numbered_and_a_numbered_copy_keeps_its_own(self):
        import accession

        at_revision(self.PREVIOUS)
        unnumbered = [self._copy() for _ in range(3)]
        numbered = self._copy(accession=accession.mint(accession.MAX_SERIAL))
        unknown = self._copy("unknown")

        schema.upgrade_to(self.REVISION)

        assert self._numbers() == {
            **{book_id: accession.mint(book_id) for book_id in unnumbered},
            numbered: accession.mint(accession.MAX_SERIAL),
            unknown: None,
        }


class TestACollectionCanAskForApproval:
    """`a7c2e5f19b84`: `ck_collections_access` widens to `approval`, and the
    downgrade refuses while a collection carries it, since the revision before
    would let any member lend from that shelf. Run on whichever engine the
    suite points at, save the arm reading SQLite's own DDL."""

    PREVIOUS: Final = "e830f2c6b9a3"
    REVISION: Final = "a7c2e5f19b84"

    @staticmethod
    def _shelf(access: str) -> None:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO collections (name, name_folded, access) "
                    "VALUES ('Rare books', 'rare books', :access)"
                ),
                {"access": access},
            )

    def test_the_upgrade_admits_an_approval_collection(self):
        at_revision(self.PREVIOUS)
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            self._shelf("approval")

        schema.upgrade_to(self.REVISION)
        self._shelf("approval")

        with engine.connect() as connection:
            accesses = connection.execute(text("SELECT access FROM collections")).scalars().all()
        assert accesses == ["approval"]

    @pytest.mark.sqlite_only(reason="reads the DDL SQLite keeps in sqlite_master")
    def test_the_upgrade_keeps_the_collections_autoincrement(self):
        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)

        with engine.connect() as connection:
            statement = connection.execute(
                text("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'collections'")
            ).scalar_one()
        assert "AUTOINCREMENT" in statement.upper()

    def test_the_downgrade_refuses_while_a_collection_asks_for_approval(self):
        from alembic import command

        at_revision(self.REVISION)
        self._shelf("approval")

        with pytest.raises(RuntimeError, match="approval"):
            command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            accesses = connection.execute(text("SELECT access FROM collections")).scalars().all()
        assert accesses == ["approval"]


class TestLoanTermsPerPatronCategory:
    """`e841a3c9b2d7`: `loan_rules.category_id` and `max_open_requests`. The
    row that was there becomes the default terms with its values, and the
    downgrade keeps only that row. Run on whichever engine the suite points at."""

    PREVIOUS: Final = "b3e8d1a6f2c7"
    REVISION: Final = "e841a3c9b2d7"

    @staticmethod
    def _rules() -> list[tuple]:
        with engine.connect() as connection:
            return [
                tuple(row)
                for row in connection.execute(
                    text("SELECT loan_period_days, renewals_allowed, max_concurrent_loans FROM loan_rules")
                )
            ]

    def test_the_upgrade_keeps_the_existing_rule_as_the_default(self):
        at_revision(self.PREVIOUS)
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO loan_rules (loan_period_days, renewals_allowed, max_concurrent_loans) "
                    "VALUES (21, 3, 4)"
                )
            )

        schema.upgrade_to(self.REVISION)

        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    "SELECT category_id, loan_period_days, renewals_allowed, max_concurrent_loans, "
                    "max_open_requests FROM loan_rules"
                )
            ).all()
        assert [tuple(row) for row in rows] == [(None, 21, 3, 4, None)]

    def test_the_upgrade_keeps_only_the_lowest_id_the_desk_read(self):
        """The higher id goes in first, so neither insertion order nor the highest id passes."""
        at_revision(self.PREVIOUS)
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO loan_rules (id, loan_period_days, renewals_allowed, max_concurrent_loans) "
                    "VALUES (5, 7, 1, 2)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO loan_rules (id, loan_period_days, renewals_allowed, max_concurrent_loans) "
                    "VALUES (2, 21, 3, 4)"
                )
            )

        schema.upgrade_to(self.REVISION)

        assert self._rules() == [(21, 3, 4)]

    def test_the_downgrade_drops_a_categorys_terms_and_keeps_the_default(self):
        from alembic import command

        at_revision(self.REVISION)
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO patron_categories (id, name, name_folded, created_at) "
                    "VALUES (1, 'Staff', 'staff', '2026-11-29 12:00:00')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO loan_rules (category_id, loan_period_days, renewals_allowed) "
                    "VALUES (NULL, 21, 3), (1, 90, 9)"
                )
            )

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert "category_id" not in {column["name"] for column in inspect(engine).get_columns("loan_rules")}
        assert self._rules() == [(21, 3, None)]


class TestLoanTermsFollowTheShelf:
    """`f848a2c7d1e3`: `loan_rules.collection_id`, the no limits CHECK, and
    `uq_loan_rules_one_per_key` over both keys, built outside the batch since
    SQLite reflection does not see an expression index. Run on whichever
    engine the suite points at."""

    PREVIOUS: Final = "f844a1c0d2b7"
    REVISION: Final = "f848a2c7d1e3"

    @staticmethod
    def _shelf_and_category() -> None:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO patron_categories (id, name, name_folded, created_at) "
                    "VALUES (1, 'Staff', 'staff', '2026-11-29 12:00:00')"
                )
            )
            connection.execute(
                text("INSERT INTO collections (id, name, name_folded) VALUES (1, 'DVDs', 'dvds')")
            )

    def test_the_upgrade_keeps_every_row_on_no_collection(self):
        at_revision(self.PREVIOUS)
        self._shelf_and_category()
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO loan_rules (category_id, loan_period_days, renewals_allowed) "
                    "VALUES (NULL, 21, 3), (1, 90, 9)"
                )
            )

        schema.upgrade_to(self.REVISION)

        with engine.connect() as connection:
            rows = connection.execute(
                text("SELECT category_id, collection_id, loan_period_days FROM loan_rules ORDER BY id")
            ).all()
        assert [tuple(row) for row in rows] == [(None, None, 21), (1, None, 90)]

    @pytest.mark.parametrize("category", ["NULL", "1"])
    def test_after_the_upgrade_two_rows_for_one_collection_key_are_refused(self, category):
        """The index survives the rebuild: a second row for the key fails."""
        at_revision(self.PREVIOUS)
        self._shelf_and_category()
        schema.upgrade_to(self.REVISION)
        insert = text(
            f"INSERT INTO loan_rules (category_id, collection_id, renewals_allowed) VALUES ({category}, 1, 0)"
        )
        with engine.begin() as connection:
            connection.execute(insert)
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(insert)

    def test_after_the_upgrade_a_collection_row_with_a_limit_is_refused(self):
        at_revision(self.PREVIOUS)
        self._shelf_and_category()
        schema.upgrade_to(self.REVISION)
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO loan_rules (collection_id, renewals_allowed, max_concurrent_loans) "
                    "VALUES (1, 0, 2)"
                )
            )

    def test_the_downgrade_refuses_while_a_collection_has_terms(self):
        from alembic import command

        at_revision(self.REVISION)
        self._shelf_and_category()
        with engine.begin() as connection:
            connection.execute(text("INSERT INTO loan_rules (collection_id, renewals_allowed) VALUES (1, 0)"))

        with pytest.raises(RuntimeError, match="loan terms of its own"):
            command.downgrade(schema._alembic_config(), self.PREVIOUS)

    def test_the_downgrade_with_no_collection_row_keeps_one_row_per_category(self):
        from alembic import command

        at_revision(self.REVISION)
        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert "collection_id" not in {column["name"] for column in inspect(engine).get_columns("loan_rules")}
        insert = text("INSERT INTO loan_rules (category_id, renewals_allowed) VALUES (NULL, 0)")
        with engine.begin() as connection:
            connection.execute(insert)
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(insert)


class TestAPatronHasASurnameAndGivenNames:
    """`c5a2e9f17d34`: `patrons.name` split by `split_name` into the two names,
    each folded, and joined again by the downgrade. Run on whichever engine the
    suite points at."""

    PREVIOUS: Final = "c826b3d1e7a5"
    REVISION: Final = "c5a2e9f17d34"

    @staticmethod
    def _names() -> list[tuple[Any, ...]]:
        with engine.connect() as connection:
            return [
                tuple(row)
                for row in connection.execute(
                    text(
                        "SELECT surname, given_names, surname_folded, given_names_folded"
                        " FROM patrons ORDER BY id"
                    )
                )
            ]

    def test_the_upgrade_splits_each_name_and_folds_both_halves(self):
        at_revision(self.PREVIOUS)
        with engine.begin() as connection:
            for card, name in [
                ("C1", "Anna Müller"),
                ("C2", "Ursula K. Le Guin"),
                ("C3", "Søren"),
                ("C4", "Öz, Ece"),
                ("C5", "Martin Luther King, Jr."),
                ("C6", "Ito, JR"),
            ]:
                connection.execute(
                    text("INSERT INTO patrons (card_number, name) VALUES (:card, :name)"),
                    {"card": card, "name": name},
                )

        schema.upgrade_to(self.REVISION)

        assert self._names() == [
            ("Müller", "Anna", "muller", "anna"),
            ("Le Guin", "Ursula K.", "le guin", "ursula k."),
            ("Søren", None, "søren", None),
            ("Öz", "Ece", "oz", "ece"),
            ("King Jr.", "Martin Luther", "king jr.", "martin luther"),
            ("Ito", "JR", "ito", "jr"),
        ]

    def test_the_downgrade_joins_the_names_given_names_first(self):
        from alembic import command

        at_revision(self.REVISION)
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO patrons (card_number, surname, given_names, surname_folded) "
                    "VALUES ('C1', 'Müller', 'Anna', 'muller'), ('C2', 'Cher', NULL, 'cher')"
                )
            )

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            assert connection.execute(text("SELECT name FROM patrons ORDER BY id")).scalars().all() == [
                "Anna Müller",
                "Cher",
            ]


class TestAFeeIsPaidOrWaivedAtTheDesk:
    """Revision e831b4c7d2f6, which adds `receipts` and `fee_settlements`.

    The CHECKs are the models' and `TestTheMigrationsAndTheModelsAgree`
    compares them; what is pinned here is the key a repeated payment is
    answered by, and that the downgrade leaves the fees it settled."""

    PREVIOUS = "f842b7c3e9d1"

    _RECEIPT = text(
        "INSERT INTO receipts (patron_id, currency, total_minor, method, taken_at, "
        "taken_by_user_id, at_station, request_key) "
        "VALUES (1, 'EUR', 100, 'cash', '2026-03-01 09:00:00', 1, FALSE, 'k-1')"
    )

    def _with_a_fee(self) -> None:
        at_head()
        with engine.connect() as connection:
            connection.execute(
                text("INSERT INTO users (username, password_hash, is_admin) VALUES ('kim', 'x', TRUE)")
            )
            connection.execute(
                text(
                    "INSERT INTO patrons (card_number, surname, given_names, surname_folded) "
                    "VALUES ('C1', 'Lee', 'Pat', 'lee')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO fees (patron_id, kind, currency, amount_minor, reason, charged_at) "
                    "VALUES (1, 'manual', 'EUR', 300, 'Lost card', '2026-03-01 09:00:00')"
                )
            )
            connection.commit()

    def test_a_request_key_is_taken_once(self):
        self._with_a_fee()

        with engine.connect() as connection:
            connection.execute(self._RECEIPT)
            connection.commit()
            with pytest.raises(IntegrityError, match="request_key"):
                connection.execute(self._RECEIPT)

    def test_the_downgrade_drops_both_tables_and_keeps_the_fees(self):
        from alembic import command

        self._with_a_fee()

        assert {"receipts", "fee_settlements"} <= table_names()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert not ({"receipts", "fee_settlements"} & table_names())
        with engine.connect() as connection:
            assert connection.execute(text("SELECT amount_minor FROM fees")).scalars().all() == [300]


class TestALoanLentPastTheLimitKeepsATrace:
    """`f841b6d2e4a9`: `loans.lent_past_limit_by_user_id`, nullable, so a loan
    out before it carries no trace. Run on whichever engine the suite points at."""

    PREVIOUS: Final = "e831b4c7d2f6"
    REVISION: Final = "f841b6d2e4a9"

    @staticmethod
    def _loan_columns() -> set[str]:
        return {column["name"] for column in inspect(engine).get_columns("loans")}

    def test_the_upgrade_adds_the_trace_and_the_downgrade_drops_it(self):
        from alembic import command

        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        assert "lent_past_limit_by_user_id" in self._loan_columns()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert "lent_past_limit_by_user_id" not in self._loan_columns()


class TestALoanKeepsEveryDueDateEdit:
    """`f857b2d4c6e1`: `loan_due_edits`, empty, so a loan out before it
    carries no edit. Run on whichever engine the suite points at."""

    PREVIOUS: Final = "c866e1a4f5b2"
    REVISION: Final = "f857b2d4c6e1"

    def test_the_upgrade_adds_the_edits_and_the_downgrade_drops_them(self):
        from alembic import command

        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        assert "loan_due_edits" in table_names()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert "loan_due_edits" not in table_names()


class TestTheStaffActionLogKeepsEveryDueDateEdit:
    """`b890d4e2a6c1`: every `loan_due_edits` row becomes a `due_date_edited`
    entry of `staff_actions` naming no patron, and the downgrade copies them
    back. Run on whichever engine the suite points at."""

    PREVIOUS: Final = "e854b6d2a9c4"
    REVISION: Final = "b890d4e2a6c1"

    #: Two edits of one loan: the first from a loan due never.
    EDITS: Final = (
        (datetime(2026, 3, 1, 9, 0), None, datetime(2026, 3, 20, 0, 0)),
        (datetime(2026, 3, 5, 10, 30, 15), datetime(2026, 3, 20, 0, 0), datetime(2026, 4, 2, 0, 0)),
    )
    #: Distinct, so a migration reading one id for another is caught: the loan
    #: is the first, the patron the third, and the edits' author the second user.
    LOAN, PATRON, EDITOR = 1, 3, 2

    def _with_a_loan_edited_twice(self) -> None:
        at_revision(self.PREVIOUS)
        with engine.begin() as connection:
            for name in ("kim", "lou"):
                connection.execute(
                    text("INSERT INTO users (username, password_hash, is_admin) VALUES (:n, 'x', TRUE)"),
                    {"n": name},
                )
            instance = connection.execute(
                text("INSERT INTO instances (title) VALUES ('Dune') RETURNING id")
            ).scalar_one()
            connection.execute(text("INSERT INTO books (instance_id) VALUES (:i)"), {"i": instance})
            for card in ("C1", "C2", "C3"):
                connection.execute(
                    text(
                        "INSERT INTO patrons (card_number, surname, surname_folded) VALUES (:c, 'Lee', 'lee')"
                    ),
                    {"c": card},
                )
            connection.execute(
                text(
                    "INSERT INTO loans (book_id, loaned_to_patron_id, loaned_by_user_id, loaned_at, due_at) "
                    "VALUES (1, :patron, 1, '2026-02-01 09:00:00', '2026-04-02 00:00:00')"
                ),
                {"patron": self.PATRON},
            )
            for at, due_from, due_to in self.EDITS:
                connection.execute(
                    text(
                        "INSERT INTO loan_due_edits (loan_id, at, due_from, due_to, by_user_id) "
                        "VALUES (:loan, :at, :due_from, :due_to, :by)"
                    ),
                    {"loan": self.LOAN, "at": at, "due_from": due_from, "due_to": due_to, "by": self.EDITOR},
                )

    def test_the_upgrade_logs_every_edit_with_its_loan_and_no_patron(self):
        self._with_a_loan_edited_twice()

        schema.upgrade_to(self.REVISION)

        with engine.connect() as connection:
            entries = connection.execute(
                text(
                    "SELECT at, by_user_id, action, patron_id, loan_id, field, before, after "
                    "FROM staff_actions ORDER BY id"
                ).columns(at=DateTime)
            ).all()
        assert [tuple(entry) for entry in entries] == [
            (
                datetime(2026, 3, 1, 9, 0),
                2,
                "due_date_edited",
                None,
                1,
                "due_at",
                None,
                "2026-03-20T00:00:00Z",
            ),
            (
                datetime(2026, 3, 5, 10, 30, 15),
                2,
                "due_date_edited",
                None,
                1,
                "due_at",
                "2026-03-20T00:00:00Z",
                "2026-04-02T00:00:00Z",
            ),
        ]
        assert "loan_due_edits" not in table_names()

    def test_the_downgrade_gives_every_edit_back(self):
        from alembic import command

        self._with_a_loan_edited_twice()
        schema.upgrade_to(self.REVISION)

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            edits = connection.execute(
                text(
                    "SELECT loan_id, by_user_id, at, due_from, due_to FROM loan_due_edits ORDER BY at"
                ).columns(at=DateTime, due_from=DateTime, due_to=DateTime)
            ).all()
        assert [tuple(edit) for edit in edits] == [(1, 2, *edit) for edit in self.EDITS]
        assert "staff_actions" not in table_names()


class TestAPaidCardFeeExtendsTheRegistration:
    """Revision f831c6e4b2a9, which adds `card_fee_rules` and the card fee
    kind. Its CHECKs are the models' and `TestTheMigrationsAndTheModelsAgree`
    compares them; what is pinned here is that the downgrade refuses to drop
    a card fee and passes where none is stored."""

    PREVIOUS = "f841b6d2e4a9"

    def _with_a_card_fee_rule(self) -> None:
        at_head()
        with engine.connect() as connection:
            connection.execute(
                text(
                    "INSERT INTO patrons (card_number, surname, given_names, surname_folded) "
                    "VALUES ('C1', 'Lee', 'Pat', 'lee')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO card_fee_rules (category_id, amount_minor, created_at) "
                    "VALUES (NULL, 2000, '2026-03-01 09:00:00')"
                )
            )
            connection.commit()

    def test_the_downgrade_refuses_while_a_card_fee_is_stored(self):
        from alembic import command

        self._with_a_card_fee_rule()
        with engine.connect() as connection:
            connection.execute(
                text(
                    "INSERT INTO fees (patron_id, kind, currency, amount_minor, card_fee_rule_id, "
                    "charged_at) "
                    "VALUES (1, 'card_fee', 'EUR', 2000, 1, '2026-03-01 09:00:00')"
                )
            )
            connection.commit()

        with pytest.raises(RuntimeError, match="A card fee is stored"):
            command.downgrade(schema._alembic_config(), self.PREVIOUS)
        assert "card_fee_rules" in table_names()

    def test_the_downgrade_drops_the_rules_where_no_card_fee_is_stored(self):
        from alembic import command

        self._with_a_card_fee_rule()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert "card_fee_rules" not in table_names()


class TestAPatronCarriesStaffNotes:
    """`d4e8b2a61c57`: `patron_notes`, a new table, so there is nothing to
    backfill. Run on whichever engine the suite points at."""

    PREVIOUS: Final = "a842e6d2c4f1"
    REVISION: Final = "d4e8b2a61c57"

    def test_the_upgrade_adds_the_table_and_the_downgrade_drops_it(self):
        from alembic import command

        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        assert "patron_notes" in table_names()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert "patron_notes" not in table_names()


class TestASignedInPatronAsksForAPickup:
    """`c825f27a1b3e`: `ck_pickups_source` widens to `patron`, the rebuild keeps
    the partial live index and never reuses an id, and the downgrade relabels a
    patron's pickup `lectern`. Run on whichever engine the suite points at."""

    PREVIOUS: Final = "d4e8b2a61c57"
    REVISION: Final = "c825f27a1b3e"

    @staticmethod
    def _copy() -> int:
        with engine.begin() as connection:
            instance = connection.execute(
                text("INSERT INTO instances (title) VALUES ('Atlas') RETURNING id")
            ).scalar_one()
            copy: int = connection.execute(
                text("INSERT INTO books (instance_id, is_private) VALUES (:instance, FALSE) RETURNING id"),
                {"instance": instance},
            ).scalar_one()
        return copy

    @staticmethod
    def _pickup(book: int, source: str) -> int:
        with engine.begin() as connection:
            pickup: int = connection.execute(
                text(
                    "INSERT INTO pickups (book_id, loaned_to_name, source) "
                    "VALUES (:book, 'Kim', :source) RETURNING id"
                ),
                {"book": book, "source": source},
            ).scalar_one()
        return pickup

    @staticmethod
    def _sources() -> list[str]:
        with engine.connect() as connection:
            return list(connection.execute(text("SELECT source FROM pickups ORDER BY id")).scalars())

    def test_the_upgrade_admits_a_patrons_pickup(self):
        at_revision(self.PREVIOUS)
        book = self._copy()
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            self._pickup(book, "patron")

        schema.upgrade_to(self.REVISION)
        self._pickup(book, "patron")

        assert self._sources() == ["patron"]

    def test_the_rebuild_keeps_the_live_index_partial(self):
        """A closed pickup and then a live one on one copy are both admitted, and a
        second live one is not: a full unique index refuses the second row, the
        partial one only the third."""
        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        book = self._copy()
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO pickups (book_id, loaned_to_name, source, state, closed_at) "
                    "VALUES (:book, 'Kim', 'desk', 'cancelled', CURRENT_TIMESTAMP)"
                ),
                {"book": book},
            )
        self._pickup(book, "desk")

        with pytest.raises(IntegrityError):
            self._pickup(book, "patron")

    def test_the_rebuild_never_reuses_an_id(self):
        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        first = self._pickup(self._copy(), "patron")
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM pickups"))

        assert self._pickup(self._copy(), "patron") > first

    def test_the_downgrade_relabels_a_patrons_pickup_lectern(self):
        from alembic import command

        at_revision(self.REVISION)
        self._pickup(self._copy(), "patron")

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert self._sources() == ["lectern"]


class TestAPatronWaitsForATitle:
    """`d843b6e1a7c4`: the `holds` table, and `ck_pickups_source` widened to a
    pickup a hold filed. The downgrade refuses while either names a patron's
    place. Run on whichever engine the suite points at."""

    PREVIOUS: Final = "c825f27a1b3e"
    REVISION: Final = "d843b6e1a7c4"

    @staticmethod
    def _a_copy_and_a_patron() -> tuple[int, int, int]:
        """An instance, a copy of it and a patron, by SQL: their ids."""
        with engine.begin() as connection:
            instance = connection.execute(
                text("INSERT INTO instances (title) VALUES ('Dune') RETURNING id")
            ).scalar_one()
            book = connection.execute(
                text("INSERT INTO books (instance_id) VALUES (:instance) RETURNING id"),
                {"instance": instance},
            ).scalar_one()
            patron = connection.execute(
                text(
                    "INSERT INTO patrons (card_number, surname, surname_folded) "
                    "VALUES ('C1', 'Lee', 'lee') RETURNING id"
                )
            ).scalar_one()
        return instance, book, patron

    @staticmethod
    def _pickup_by_a_hold(book: int, patron: int) -> None:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO pickups (book_id, source, loaned_to_patron_id) "
                    "VALUES (:book, 'hold', :patron)"
                ),
                {"book": book, "patron": patron},
            )

    def test_the_upgrade_admits_a_pickup_a_hold_filed(self):
        at_revision(self.PREVIOUS)
        _, book, patron = self._a_copy_and_a_patron()
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            self._pickup_by_a_hold(book, patron)

        schema.upgrade_to(self.REVISION)
        self._pickup_by_a_hold(book, patron)

        with engine.connect() as connection:
            assert connection.execute(text("SELECT source FROM pickups")).scalars().all() == ["hold"]

    @pytest.mark.sqlite_only(reason="reads the DDL SQLite keeps in sqlite_master")
    @pytest.mark.parametrize("table", ["pickups", "holds"])
    def test_the_upgrade_declares_autoincrement(self, table):
        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)

        with engine.connect() as connection:
            statement = connection.execute(
                text("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = :table"), {"table": table}
            ).scalar_one()
        assert "AUTOINCREMENT" in statement.upper()

    @pytest.mark.parametrize("by_a_pickup", [False, True], ids=["a hold", "a pickup of source hold"])
    def test_the_downgrade_refuses_while_a_patron_holds_a_place(self, by_a_pickup):
        from alembic import command

        at_revision(self.REVISION)
        instance, book, patron = self._a_copy_and_a_patron()
        if by_a_pickup:
            self._pickup_by_a_hold(book, patron)
        else:
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO holds (instance_id, patron_id, source) "
                        "VALUES (:instance, :patron, 'desk')"
                    ),
                    {"instance": instance, "patron": patron},
                )

        with pytest.raises(RuntimeError, match="queue"):
            command.downgrade(schema._alembic_config(), self.PREVIOUS)

    def test_an_empty_queue_downgrades_and_drops_the_table(self):
        from alembic import command

        at_revision(self.REVISION)

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert "holds" not in inspect(engine).get_table_names()

    def test_a_pickup_gains_the_admin_who_put_it_aside_past_the_limit_and_loses_it_on_the_way_down(self):
        from alembic import command

        def columns() -> set[str]:
            return {column["name"] for column in inspect(engine).get_columns("pickups")}

        def foreign_keys() -> set[str | None]:
            return {key["name"] for key in inspect(engine).get_foreign_keys("pickups")}

        at_revision(self.PREVIOUS)
        assert "over_limit_by_user_id" not in columns()
        schema.upgrade_to(self.REVISION)
        assert "over_limit_by_user_id" in columns()
        assert "fk_pickups_over_limit_by_user_id" in foreign_keys()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert "over_limit_by_user_id" not in columns()


class TestACopyCanBeLost:
    """`f844a1c0d2b7`: `ck_books_ownership` admits `lost`, `loans` gains
    `lost_at`, and the downgrade writes a lost copy back as withdrawn. The
    `loans` rebuild is what could turn `uq_loans_one_open_per_book` plain, so
    one arm drives it with rows. Run on whichever engine the suite points at."""

    PREVIOUS: Final = "d843b6e1a7c4"
    REVISION: Final = "f844a1c0d2b7"

    @staticmethod
    def _copy(ownership: str) -> int:
        with engine.begin() as connection:
            connection.execute(
                text("INSERT INTO users (username, password_hash, is_admin) VALUES ('kim', 'x', TRUE)")
            )
            instance = connection.execute(
                text("INSERT INTO instances (title) VALUES ('Dune') RETURNING id")
            ).scalar_one()
            return connection.execute(
                text(
                    "INSERT INTO books (instance_id, is_private, ownership) "
                    "VALUES (:instance, FALSE, :ownership) RETURNING id"
                ),
                {"instance": instance, "ownership": ownership},
            ).scalar_one()

    @staticmethod
    def _lend(book_id: int, returned: bool) -> None:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO loans (book_id, loaned_to_name, loaned_by_user_id, loaned_at, returned_at) "
                    "VALUES (:book, 'Kim', (SELECT MIN(id) FROM users), :at, :returned)"
                ),
                {"book": book_id, "at": "2026-01-01", "returned": "2026-01-02" if returned else None},
            )

    def test_the_upgrade_admits_a_lost_copy(self):
        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)

        self._copy("lost")

        with engine.connect() as connection:
            assert connection.execute(text("SELECT ownership FROM books")).scalars().all() == ["lost"]

    def test_the_rebuilt_loans_table_still_refuses_only_a_second_open_loan(self):
        at_revision(self.PREVIOUS)
        book_id = self._copy("owned")
        self._lend(book_id, returned=True)
        schema.upgrade_to(self.REVISION)

        self._lend(book_id, returned=True)
        self._lend(book_id, returned=False)
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            self._lend(book_id, returned=False)

    def test_the_downgrade_writes_a_lost_copy_back_as_withdrawn_and_drops_the_columns(self):
        from alembic import command

        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        self._copy("lost")

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            assert connection.execute(text("SELECT ownership FROM books")).scalars().all() == ["withdrawn"]
        columns = {column["name"] for column in inspect(engine).get_columns("loans")}
        assert not {"lost_at", "lost_by_user_id"} & columns


class TestAPatronMaySayItCameBack:
    """`e844b2d6f1a3`: `loans` gains the claim columns, and two checks: a claim
    is whole or absent, and a lost loan is closed. Driven with rows, on
    whichever engine the suite points at."""

    PREVIOUS: Final = "c825b7e2d4a6"
    REVISION: Final = "e844b2d6f1a3"
    #: Stands for the one user's id, which the engine numbers.
    KIM: Final = "kim"

    @staticmethod
    def _loan(**columns: object) -> None:
        names = "".join(f", {name}" for name in columns)
        values = "".join(f", :{name}" for name in columns)
        with engine.begin() as connection:
            if connection.execute(text("SELECT COUNT(*) FROM users")).scalar_one() == 0:
                connection.execute(
                    text("INSERT INTO users (username, password_hash, is_admin) VALUES ('kim', 'x', TRUE)")
                )
            kim = connection.execute(text("SELECT MIN(id) FROM users")).scalar_one()
            kept = TestAPatronMaySayItCameBack.KIM
            bound = {name: kim if value == kept else value for name, value in columns.items()}
            instance = connection.execute(
                text("INSERT INTO instances (title) VALUES ('Dune') RETURNING id")
            ).scalar_one()
            book = connection.execute(
                text("INSERT INTO books (instance_id, is_private) VALUES (:instance, FALSE) RETURNING id"),
                {"instance": instance},
            ).scalar_one()
            connection.execute(
                text(
                    f"INSERT INTO loans (book_id, loaned_to_name, loaned_by_user_id, loaned_at{names}) "
                    f"VALUES (:book, 'Kim', :kim, '2026-01-01'{values})"
                ),
                {"book": book, "kim": kim, **bound},
            )

    def test_a_whole_claim_is_admitted(self):
        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        self._loan()
        self._loan(claimed_returned_at="2026-01-03", claimed_by_user_id=self.KIM)

    @pytest.mark.parametrize(
        "half", [{"claimed_returned_at": "2026-01-03"}, {"claimed_by_user_id": "kim"}], ids=["date", "who"]
    )
    def test_half_a_claim_is_refused(self, half):
        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        self._loan()
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            self._loan(**half)

    def test_a_lost_loan_that_is_open_is_refused(self):
        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        self._loan(lost_at="2026-01-03", returned_at="2026-01-03")
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            self._loan(lost_at="2026-01-03")

    def test_the_rebuilt_loans_table_still_refuses_only_a_second_open_loan(self):
        """The rebuild is what could turn `uq_loans_one_open_per_book` plain."""
        lost = TestACopyCanBeLost
        at_revision(self.PREVIOUS)
        book_id = lost._copy("owned")
        lost._lend(book_id, returned=True)
        schema.upgrade_to(self.REVISION)

        lost._lend(book_id, returned=True)
        lost._lend(book_id, returned=False)
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            lost._lend(book_id, returned=False)

    def test_the_downgrade_drops_the_columns(self):
        from alembic import command

        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        command.downgrade(schema._alembic_config(), self.PREVIOUS)
        columns = {column["name"] for column in inspect(engine).get_columns("loans")}
        assert not {"claimed_returned_at", "claimed_by_user_id"} & columns


class TestWhenALoanWasIssuedIsIndexed:
    """`a2356bc99f9c`: `ix_loans_loaned_at`, which the library's statistics read
    four times per overview (`analytics._issued_on`). Run on whichever engine the
    suite points at."""

    PREVIOUS: Final = "2640d3b6fcb5"
    REVISION: Final = "a2356bc99f9c"

    @staticmethod
    def _indexes() -> dict[str, list[str | None]]:
        return {str(index["name"]): index["column_names"] for index in inspect(engine).get_indexes("loans")}

    def test_the_upgrade_adds_the_index_and_the_downgrade_drops_it(self):
        from alembic import command

        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        assert self._indexes()["ix_loans_loaned_at"] == ["loaned_at"]

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert "ix_loans_loaned_at" not in self._indexes()

    def test_the_model_declares_the_index_the_revision_builds(self):
        """`TestTheMigrationsAndTheModelsAgree` compares no indexes, and a
        `metadata.create_all` database is built from the model alone."""
        at_revision(self.REVISION)

        loans = Base.metadata.tables["loans"]
        declared = {str(index.name): [column.name for column in index.columns] for index in loans.indexes}

        assert declared["ix_loans_loaned_at"] == self._indexes()["ix_loans_loaned_at"]


class TestTheTallyTablesAndTheirBackfill:
    """`c4e19b7d2a06`: the three tally tables, the statistics epoch, and the
    months before it reconstructed from `circulation_months` and the loans
    still kept. Run on whichever engine the suite points at."""

    PREVIOUS: Final = "a2356bc99f9c"
    REVISION: Final = "c4e19b7d2a06"

    def test_the_upgrade_writes_the_epoch_and_the_downgrade_drops_it_and_the_tables(self):
        from alembic import command

        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        with engine.connect() as connection:
            written = connection.execute(
                text("SELECT value FROM settings WHERE key = 'statistics_epoch'")
            ).scalar()
        assert datetime.fromisoformat(str(written)) <= datetime.now(UTC).replace(tzinfo=None)

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            left = connection.execute(
                text("SELECT count(*) FROM settings WHERE key = 'statistics_epoch'")
            ).scalar()
        assert left == 0
        assert {"tally_months", "tally_days", "tally_hours"}.isdisjoint(table_names())

    def test_a_month_a_gone_copy_left_is_counted_under_no_collection(self):
        from alembic import command

        at_revision(self.PREVIOUS)
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO circulation_months (book_id, year, month, issued, renewed, returned_late)"
                    " VALUES (987654, 2020, 3, 4, 1, 0)"
                )
            )

        command.upgrade(schema._alembic_config(), self.REVISION)

        with engine.connect() as connection:
            rows = connection.execute(
                text("SELECT measure, collection_id, format, value FROM tally_months ORDER BY measure")
            ).all()
        assert [tuple(row) for row in rows] == [("issued", 0, "", 4), ("renewed", 0, "", 1)]

    def test_a_kept_loan_counts_its_issue_its_return_its_days_and_its_lateness(self):
        loan = (
            datetime(2026, 10, 1, 9),
            datetime(2026, 10, 15, 9),
            "2026-11-02 10:00:00",
            1,
            7,
            None,
            3,
            2,
            "hardcover",
        )

        counts = count_library_events.reconstructed([], [loan], UTC)

        dims = (False, 2, "hardcover", 3, "patron")
        assert dict(counts) == {
            (2026, 10, "issued", *dims): 1,
            (2026, 10, "renewed", *dims): 1,
            (2026, 11, "returned", *dims): 1,
            (2026, 11, "loan_days", *dims): 32,
            (2026, 11, "returned_late", *dims): 1,
        }

    def test_a_month_of_a_copy_private_now_counts_nowhere(self):
        counts = count_library_events.reconstructed([(2020, 3, 4, 0, 0, 1, None, 1)], [], UTC)

        assert not counts

    def test_a_kept_loan_on_a_restricted_shelf_is_counted_as_restricted(self):
        loan = (datetime(2026, 10, 1, 9), None, None, 0, None, 5, None, 2, None)

        counts = count_library_events.reconstructed([], [loan], UTC, restricted=frozenset({2}))

        assert {key[3] for key, value in counts.items() if value} == {True}

    def test_a_held_copy_is_counted_added_in_the_month_it_was_added(self):
        copies = [("2025-12-31 23:30:00", None, "hardcover"), (datetime(2026, 1, 5, 9), 2, None)]

        counts = count_library_events.reconstructed(
            [], [], ZoneInfo("Europe/Berlin"), restricted=frozenset({2}), copies=copies
        )

        assert dict(counts) == {
            (2026, 1, "added", False, 0, "hardcover", 0, ""): 1,
            (2026, 1, "added", True, 2, "", 0, ""): 1,
        }

    def test_a_loan_still_out_counts_only_its_issue_and_renewals(self):
        loan = (datetime(2026, 10, 1, 9), None, None, 0, None, 5, None, None, None)

        counts = count_library_events.reconstructed([], [loan], UTC)

        assert {key[2]: value for key, value in counts.items() if value} == {"issued": 1}


class TestACopyRecordsHowItCameAndWhyItLeft:
    """`d5a2e8c1f374`: `acquisition`, `withdrawn_at` and `withdrawal_reason` on `books`."""

    PREVIOUS: Final = "c4e19b7d2a06"
    REVISION: Final = "d5a2e8c1f374"
    ADDED: Final = {"acquisition", "withdrawn_at", "withdrawal_reason"}

    @staticmethod
    def _book_columns() -> set[str]:
        return {column["name"] for column in inspect(engine).get_columns("books")}

    def test_the_upgrade_adds_the_three_columns(self):
        at_revision(self.PREVIOUS)

        schema.upgrade_to(self.REVISION)

        assert self._book_columns() >= self.ADDED

    def test_the_downgrade_drops_them(self):
        from alembic import command

        at_revision(self.REVISION)

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert self.ADDED.isdisjoint(self._book_columns())


class TestAShelfReadInTheBuilding:
    """`f848c3a1b5d7`: `ck_collections_access` widens to `reading_room`, `loans`
    gains `in_building`, false on every loan already there, and the downgrade
    writes a reading room shelf back as reserved. Run on whichever engine the
    suite points at."""

    PREVIOUS: Final = "a2356bc99f9c"
    REVISION: Final = "f848c3a1b5d7"

    @staticmethod
    def _shelf(access: str) -> None:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO collections (name, name_folded, access) VALUES ('Study', 'study', :access)"
                ),
                {"access": access},
            )

    @staticmethod
    def _accesses() -> list[str]:
        with engine.connect() as connection:
            return list(connection.execute(text("SELECT access FROM collections")).scalars().all())

    def test_the_upgrade_admits_a_reading_room_collection(self):
        at_revision(self.PREVIOUS)
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            self._shelf("reading_room")

        schema.upgrade_to(self.REVISION)
        self._shelf("reading_room")

        assert self._accesses() == ["reading_room"]

    def test_a_loan_already_out_is_not_in_the_building(self):
        at_revision(self.PREVIOUS)
        TestACopyCanBeLost._lend(TestACopyCanBeLost._copy("owned"), returned=False)

        schema.upgrade_to(self.REVISION)

        with engine.connect() as connection:
            assert connection.execute(text("SELECT in_building FROM loans")).scalars().all() == [False]

    @pytest.mark.sqlite_only(reason="reads the DDL SQLite keeps in sqlite_master")
    def test_the_upgrade_keeps_the_collections_autoincrement(self):
        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)

        with engine.connect() as connection:
            statement = connection.execute(
                text("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'collections'")
            ).scalar_one()
        assert "AUTOINCREMENT" in statement.upper()

    def test_the_downgrade_writes_a_reading_room_back_as_reserved_and_drops_the_column(self):
        from alembic import command

        at_revision(self.REVISION)
        self._shelf("reading_room")

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert self._accesses() == ["reserved"]
        assert "in_building" not in {column["name"] for column in inspect(engine).get_columns("loans")}


class TestTheHoursCarryTheirZone:
    """`b848e2d4c6f1`: where hours are stored and no zone is, the server's zone
    becomes the library's (owner, Q239 of ticket 848); a stored zone and an
    install with no hours are left as they are."""

    PREVIOUS: Final = "f848c3a1b5d7"
    REVISION: Final = "b848e2d4c6f1"

    HOURS: Final = '{"week": {"mon": [{"opens": "09:00", "closes": "18:00"}]}, "exceptions": []}'

    @staticmethod
    def _store(key: str, value: str) -> None:
        with engine.begin() as connection:
            statement = text("INSERT INTO settings (key, value) VALUES (:key, :value)")
            connection.execute(statement, {"key": key, "value": value})

    @staticmethod
    def _zone() -> list[str]:
        with engine.connect() as connection:
            statement = text("SELECT value FROM settings WHERE key = 'library_time_zone'")
            return list(connection.execute(statement).scalars().all())

    def test_stored_hours_gain_the_servers_zone(self, monkeypatch):
        at_revision(self.PREVIOUS)
        self._store("opening_hours", self.HOURS)
        monkeypatch.setenv("TZ", "Europe/Vienna")

        schema.upgrade_to(self.REVISION)

        assert self._zone() == ["Europe/Vienna"]

    def test_a_zone_already_chosen_is_left(self, monkeypatch):
        at_revision(self.PREVIOUS)
        self._store("opening_hours", self.HOURS)
        self._store("library_time_zone", "Asia/Tokyo")
        monkeypatch.setenv("TZ", "Europe/Vienna")

        schema.upgrade_to(self.REVISION)

        assert self._zone() == ["Asia/Tokyo"]

    def test_an_install_with_no_hours_gains_no_zone(self, monkeypatch):
        at_revision(self.PREVIOUS)
        self._store("opening_hours", "{}")
        monkeypatch.setenv("TZ", "Europe/Vienna")

        schema.upgrade_to(self.REVISION)

        assert self._zone() == []


class TestAFetcherMayNotFindACopy:
    """`c825e4a7b9d1`: `ck_pickups_state` widens to `not_found`, and the
    downgrade stores `cancelled` on every such row, the closed word the
    revision before has. Run on whichever engine the suite points at."""

    PREVIOUS: Final = "b848e2d4c6f1"
    REVISION: Final = "c825e4a7b9d1"

    @staticmethod
    def _missed() -> None:
        with engine.begin() as connection:
            instance = connection.execute(
                text("INSERT INTO instances (title) VALUES ('Atlas') RETURNING id")
            ).scalar_one()
            book = connection.execute(
                text("INSERT INTO books (instance_id, is_private) VALUES (:instance, FALSE) RETURNING id"),
                {"instance": instance},
            ).scalar_one()
            connection.execute(
                text(
                    "INSERT INTO pickups (book_id, loaned_to_name, source, state, closed_at) "
                    "VALUES (:book, 'Kim', 'desk', 'not_found', CURRENT_TIMESTAMP)"
                ),
                {"book": book},
            )

    def test_the_downgrade_closes_a_copy_not_found_as_cancelled(self):
        from alembic import command

        at_revision(self.REVISION)
        self._missed()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            states = connection.execute(text("SELECT state FROM pickups")).scalars().all()
        assert states == ["cancelled"]


class TestACopyWaitsOnTheCounterAsItsRuleSays:
    """`c825b7e2d4a6`: `loan_rules.pickup_hold_days`, seven on every row there (Q103)."""

    PREVIOUS: Final = "c825e4a7b9d1"
    REVISION: Final = "c825b7e2d4a6"

    def test_the_upgrade_gives_every_rule_seven_days_and_keeps_one_row_per_key(self):
        at_revision(self.PREVIOUS)
        with engine.begin() as connection:
            connection.execute(
                text("INSERT INTO loan_rules (loan_period_days, renewals_allowed) VALUES (21, 3)")
            )

        schema.upgrade_to(self.REVISION)

        with engine.connect() as connection:
            days = connection.execute(text("SELECT pickup_hold_days FROM loan_rules")).scalars().all()
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(
                text("INSERT INTO loan_rules (loan_period_days, renewals_allowed) VALUES (7, 0)")
            )
        assert days == [7]


class TestARenewalWaitsAndATermEnds:
    """`f855c3a7d2e9`: a renewal's wait and a hard due date on `loan_rules`, off on every row there."""

    PREVIOUS: Final = "d825e14a6b31"
    REVISION: Final = "f855c3a7d2e9"

    def test_the_upgrade_turns_both_off_and_refuses_a_hard_due_date_on_a_collection(self):
        at_revision(self.PREVIOUS)
        with engine.begin() as connection:
            connection.execute(
                text("INSERT INTO loan_rules (loan_period_days, renewals_allowed) VALUES (21, 3)")
            )
            shelf = connection.execute(
                text("INSERT INTO collections (name, name_folded) VALUES ('DVDs', 'dvds') RETURNING id")
            ).scalar_one()

        schema.upgrade_to(self.REVISION)

        with engine.connect() as connection:
            rows = connection.execute(text("SELECT renew_not_before_days, hard_due_on FROM loan_rules")).all()
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO loan_rules (collection_id, loan_period_days, renewals_allowed, hard_due_on) "
                    "VALUES (:shelf, 7, 0, '2027-01-31')"
                ),
                {"shelf": shelf},
            )
        assert [tuple(row) for row in rows] == [(None, None)]


class TestAPatronIsBlocked:
    """`e851a4c7b2d3`: `patron_blocks`, a new table, and `overdue_block_at`,
    off on every `loan_rules` row there and refused on a collection's."""

    PREVIOUS: Final = "b885c2e4a1d7"
    REVISION: Final = "e851a4c7b2d3"

    def test_the_upgrade_turns_the_overdue_block_off_and_refuses_it_on_a_collection(self):
        at_revision(self.PREVIOUS)
        with engine.begin() as connection:
            connection.execute(
                text("INSERT INTO loan_rules (loan_period_days, renewals_allowed) VALUES (21, 3)")
            )
            shelf = connection.execute(
                text("INSERT INTO collections (name, name_folded) VALUES ('DVDs', 'dvds') RETURNING id")
            ).scalar_one()

        schema.upgrade_to(self.REVISION)

        with engine.connect() as connection:
            blocks_at = connection.execute(text("SELECT overdue_block_at FROM loan_rules")).scalars().all()
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO loan_rules (collection_id, loan_period_days, renewals_allowed, "
                    "overdue_block_at) VALUES (:shelf, 7, 0, 2)"
                ),
                {"shelf": shelf},
            )
        assert blocks_at == [None]

    def test_the_downgrade_drops_the_table(self):
        from alembic import command

        at_revision(self.REVISION)
        assert "patron_blocks" in table_names()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert "patron_blocks" not in table_names()

    def test_a_blocked_refusal_is_kept_and_the_downgrade_drops_it_alone(self):
        """Q408 widens the reason check; the narrower one a downgrade restores could not hold it."""
        from alembic import command

        at_revision(self.REVISION)
        with engine.begin() as connection:
            connection.execute(
                text("INSERT INTO patrons (card_number, surname, surname_folded) VALUES ('C1', 'Lee', 'lee')")
            )
            for reason in ("patron_blocked", "card_expired"):
                connection.execute(
                    text(
                        "INSERT INTO refused_requests (patron_id, title, reason, refused_at) "
                        "VALUES (1, 'Dune', :reason, '2026-12-01 09:00:00')"
                    ),
                    {"reason": reason},
                )

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            kept = connection.execute(text("SELECT reason FROM refused_requests")).scalars().all()
        assert kept == ["card_expired"]


class TestALateReturnSuspends:
    """`c858e2a4b6d1`: the suspension's rate and cap on `loan_rules`, off on
    every row there, refused as a half and refused on a collection's."""

    PREVIOUS: Final = "c853a7e2d4f1"
    REVISION: Final = "c858e2a4b6d1"

    def test_the_upgrade_turns_suspension_off_on_every_row(self):
        at_revision(self.PREVIOUS)
        with engine.begin() as connection:
            connection.execute(
                text("INSERT INTO loan_rules (loan_period_days, renewals_allowed) VALUES (21, 3)")
            )

        schema.upgrade_to(self.REVISION)

        with engine.connect() as connection:
            rows = connection.execute(
                text("SELECT suspension_days_per_late_day, suspension_max_days FROM loan_rules")
            ).all()
        assert [tuple(row) for row in rows] == [(None, None)]

    def test_a_rate_with_no_cap_is_refused(self):
        at_revision(self.REVISION)
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO loan_rules (loan_period_days, renewals_allowed, "
                    "suspension_days_per_late_day) VALUES (21, 3, 2)"
                )
            )

    def test_a_collections_row_takes_no_suspension(self):
        at_revision(self.REVISION)
        with engine.begin() as connection:
            shelf = connection.execute(
                text("INSERT INTO collections (name, name_folded) VALUES ('DVDs', 'dvds') RETURNING id")
            ).scalar_one()
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO loan_rules (collection_id, loan_period_days, renewals_allowed, "
                    "suspension_days_per_late_day, suspension_max_days) VALUES (:shelf, 7, 0, 2, 7)"
                ),
                {"shelf": shelf},
            )

    def test_the_downgrade_keeps_the_suspensions_written(self):
        from alembic import command

        at_revision(self.REVISION)
        with engine.begin() as connection:
            connection.execute(
                text("INSERT INTO patrons (card_number, surname, surname_folded) VALUES ('C1', 'Lee', 'lee')")
            )
            connection.execute(
                text(
                    "INSERT INTO patron_blocks (patron_id, kind, reason, ends_on, placed_at) "
                    "VALUES (1, 'suspension', 'Dune', '2026-12-20', '2026-12-18 09:00:00')"
                )
            )

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            kinds = connection.execute(text("SELECT kind FROM patron_blocks")).scalars().all()
        assert kinds == ["suspension"]


class TestALoanRenewsByItself:
    """`e854b6d2a9c4`: `loan_rules.auto_renews`, off on every row there, the
    patrons' opt out, on for each, and the digest's message kind."""

    PREVIOUS: Final = "c858e2a4b6d1"
    REVISION: Final = "e854b6d2a9c4"

    def test_the_upgrade_leaves_every_rule_off_and_every_patron_opted_in(self):
        at_revision(self.PREVIOUS)
        with engine.begin() as connection:
            connection.execute(
                text("INSERT INTO loan_rules (loan_period_days, renewals_allowed) VALUES (21, 3)")
            )
            connection.execute(
                text("INSERT INTO patrons (card_number, surname, surname_folded) VALUES ('C1', 'Lee', 'lee')")
            )

        schema.upgrade_to(self.REVISION)

        with engine.connect() as connection:
            renews = connection.execute(text("SELECT auto_renews FROM loan_rules")).scalars().all()
            wants = connection.execute(text("SELECT wants_auto_renewal FROM patrons")).scalars().all()
        assert (renews, wants) == ([False], [True])

    def test_the_downgrade_drops_the_digests_log_rows_alone(self):
        """The narrower kind check a downgrade restores could not hold them."""
        from alembic import command

        at_revision(self.REVISION)
        with engine.begin() as connection:
            connection.execute(
                text("INSERT INTO patrons (card_number, surname, surname_folded) VALUES ('C1', 'Lee', 'lee')")
            )
            for kind in ("auto_renewal", "due_soon"):
                connection.execute(
                    text(
                        "INSERT INTO patron_messages (patron_id, kind, sent_at) "
                        "VALUES (1, :kind, '2026-12-01 09:00:00')"
                    ),
                    {"kind": kind},
                )

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            kept = connection.execute(text("SELECT kind FROM patron_messages")).scalars().all()
        assert kept == ["due_soon"]


class TestAPrintJobWaitsForItsBatch:
    """`d825f16c3a52`: a print job may wait for its batch, and a downgrade releases it."""

    PREVIOUS: Final = "c825f15a7e20"
    REVISION: Final = "d825f16c3a52"

    def test_a_job_waits_after_the_upgrade_and_is_due_after_the_downgrade(self):
        from alembic import command

        at_revision(self.REVISION)
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO print_jobs (role, state, queued_at) "
                    "VALUES ('spine_label', 'waiting', '2026-12-01 09:00:00')"
                )
            )

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            states = connection.execute(text("SELECT state FROM print_jobs")).scalars().all()
        assert states == ["due"]


class TestADeskHoldCodeHoldsAPatron:
    """`e9c4a7d1b350`: `desk_hold_codes`, a new table, so there is nothing to
    backfill. Run on whichever engine the suite points at."""

    PREVIOUS: Final = "d825f16c3a52"
    REVISION: Final = "e9c4a7d1b350"

    def test_the_upgrade_adds_the_table_and_the_downgrade_drops_it(self):
        from alembic import command

        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        assert "desk_hold_codes" in table_names()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert "desk_hold_codes" not in table_names()


class TestACopyLeavesTheNewShelfByItself:
    """`f869a2d4c7e1`: a collection's move rule, off on every existing row."""

    PREVIOUS: Final = "f877a4c2e5b9"
    REVISION: Final = "f869a2d4c7e1"

    def test_the_upgrade_turns_the_rule_off_and_refuses_days_without_a_destination(self):
        at_revision(self.PREVIOUS)
        with engine.begin() as connection:
            connection.execute(text("INSERT INTO collections (name, name_folded) VALUES ('New', 'new')"))

        schema.upgrade_to(self.REVISION)

        with engine.connect() as connection:
            rows = connection.execute(
                text("SELECT moves_after_days, moves_to_collection_id FROM collections")
            ).all()
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(text("UPDATE collections SET moves_after_days = 30"))
        assert [tuple(row) for row in rows] == [(None, None)]


class TestACallNumberPrefixAndACopysOwnNumber:
    """`f870b3c5d1a7`: a collection's prefix and a copy's own call number, null on every existing row."""

    PREVIOUS: Final = "f891b2d4c6a8"
    REVISION: Final = "f870b3c5d1a7"

    def test_the_upgrade_leaves_every_row_with_neither(self):
        at_revision(self.PREVIOUS)
        with engine.begin() as connection:
            connection.execute(
                text("INSERT INTO collections (name, name_folded) VALUES ('Reference', 'reference')")
            )
            instance = connection.execute(
                text("INSERT INTO instances (title) VALUES ('Atlas') RETURNING id")
            ).scalar_one()
            connection.execute(
                text("INSERT INTO books (instance_id, is_private) VALUES (:instance, FALSE)"),
                {"instance": instance},
            )

        schema.upgrade_to(self.REVISION)

        with engine.connect() as connection:
            prefixes = connection.execute(text("SELECT call_number_prefix FROM collections")).all()
            numbers = connection.execute(text("SELECT call_number FROM books")).all()
        assert ([tuple(row) for row in prefixes], [tuple(row) for row in numbers]) == ([(None,)], [(None,)])


class TestACopyNamesItsVolume:
    """`f867d3a1b5c9`: which volume or part a copy is, null on every existing row."""

    PREVIOUS: Final = "f876a1c3d5e7"
    REVISION: Final = "f867d3a1b5c9"

    def test_the_upgrade_names_no_volume_on_an_existing_copy(self):
        at_revision(self.PREVIOUS)
        with engine.begin() as connection:
            instance = connection.execute(
                text("INSERT INTO instances (title) VALUES ('Atlas') RETURNING id")
            ).scalar_one()
            connection.execute(
                text("INSERT INTO books (instance_id, is_private) VALUES (:instance, FALSE)"),
                {"instance": instance},
            )

        schema.upgrade_to(self.REVISION)

        with engine.connect() as connection:
            volumes = connection.execute(text("SELECT volume FROM books")).all()
        assert [tuple(row) for row in volumes] == [(None,)]


class TestALostLoanIsCharged:
    """`a844c5e7b3d9`: the replacement and processing fees and the found settlement (ticket 844)."""

    PREVIOUS: Final = "0eaf66830619"
    REVISION: Final = "a844c5e7b3d9"

    @staticmethod
    def _a_patron() -> None:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO patrons (card_number, surname, given_names, surname_folded) "
                    "VALUES ('C1', 'Lee', 'Pat', 'lee')"
                )
            )

    def test_the_downgrade_refuses_while_a_replacement_is_charged(self):
        from alembic import command

        at_revision(self.REVISION)
        self._a_patron()
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO fees "
                    "(patron_id, kind, currency, amount_minor, replacement_source, charged_at) "
                    "VALUES (1, 'replacement', 'EUR', 1200, 'price', '2026-03-01 09:00:00')"
                )
            )

        with pytest.raises(RuntimeError, match="lost loan's charge"):
            command.downgrade(schema._alembic_config(), self.PREVIOUS)

    def test_with_no_lost_charge_the_downgrade_drops_the_columns(self):
        from alembic import command

        at_revision(self.REVISION)

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        columns = {column["name"] for column in inspect(engine).get_columns("fees")}
        assert not columns & {"replacement_source", "found_at"}


class TestAFoundCopyIsRefunded:
    """`d844f2a6c1e8`: the `refunds` ledger table (ticket 844)."""

    PREVIOUS: Final = "f845b2e4d8a1"
    REVISION: Final = "d844f2a6c1e8"

    def test_the_downgrade_refuses_while_a_refund_is_stored(self):
        from alembic import command

        at_revision(self.REVISION)
        with engine.begin() as connection:
            for statement in (
                "INSERT INTO users (username, password_hash, is_admin) VALUES ('kim','x',TRUE)",
                "INSERT INTO patrons (card_number, surname, given_names, surname_folded) "
                "VALUES ('C1', 'Lee', 'Pat', 'lee')",
                "INSERT INTO fees (patron_id, kind, currency, amount_minor, replacement_source, charged_at) "
                "VALUES (1, 'replacement', 'EUR', 1200, 'price', '2026-03-01 09:00:00')",
                "INSERT INTO refunds (patron_id, fee_id, currency, amount_minor, method, given_at, "
                "given_by_user_id, at_station, request_key) VALUES (1, 1, 'EUR', 500, 'cash', "
                "'2026-03-02 09:00:00', 1, FALSE, '00000000-0000-4000-8000-000000000000')",
            ):
                connection.execute(text(statement))

        with pytest.raises(RuntimeError, match="A refund is stored"):
            command.downgrade(schema._alembic_config(), self.PREVIOUS)

    def test_with_no_refund_the_downgrade_drops_the_table(self):
        from alembic import command

        at_revision(self.REVISION)

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert "refunds" not in inspect(engine).get_table_names()


class TestLoanTermsBoundRequests:
    """`f841c5a2d9e7`: every row keyed by no collection that named no request
    limit takes the five the patron's door held it to; a typed figure and a
    collection's row are left alone. Run on whichever engine the suite points at."""

    PREVIOUS: Final = "d844f2a6c1e8"
    REVISION: Final = "f841c5a2d9e7"

    def test_the_upgrade_writes_five_only_where_a_borrower_row_named_none(self):
        at_revision(self.PREVIOUS)
        with engine.begin() as connection:
            for statement in (
                "INSERT INTO patron_categories (id, name, name_folded, created_at) VALUES "
                "(1, 'Staff', 'staff', '2026-03-01 09:00:00'), (2, 'Child', 'child', '2026-03-01 09:00:00')",
                "INSERT INTO collections (id, name, name_folded, access) VALUES (1, 'Ref', 'ref', 'open')",
                "INSERT INTO loan_rules (id, category_id, collection_id, renewals_allowed, "
                "max_open_requests) VALUES (1, NULL, NULL, 2, NULL), (2, 1, NULL, 2, NULL), "
                "(3, 2, NULL, 2, 9), (4, NULL, 1, 2, NULL)",
            ):
                connection.execute(text(statement))

        schema.upgrade_to(self.REVISION)

        with engine.connect() as connection:
            rows = connection.execute(text("SELECT id, max_open_requests FROM loan_rules ORDER BY id")).all()
        assert [tuple(row) for row in rows] == [(1, 5), (2, 5), (3, 9), (4, None)]


class TestAStocktakeMayWalkACollection:
    """`c824d4a1b7e9`: `stocktakes.collection_id` and a nullable `location`.
    A walk of a location reads as it did, a row naming both is refused, and the
    downgrade refuses while a walk of a collection is kept, since the revision
    before needs a location on every row."""

    PREVIOUS: Final = "a844c5e7b3d9"
    REVISION: Final = "c824d4a1b7e9"

    @staticmethod
    def _walker() -> None:
        with engine.begin() as connection:
            connection.execute(
                text("INSERT INTO users (id, username, password_hash, is_admin) VALUES (1, 'kim', 'x', TRUE)")
            )
            connection.execute(
                text(
                    "INSERT INTO collections (id, name, name_folded, access) VALUES (1, 'Ref', 'ref', 'open')"
                )
            )

    @staticmethod
    def _walk(location: str | None, collection_id: int | None) -> None:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO stocktakes (started_by_user_id, location, collection_id) "
                    "VALUES (1, :location, :collection_id)"
                ),
                {"location": location, "collection_id": collection_id},
            )

    def test_the_upgrade_keeps_a_walk_of_a_location(self):
        at_revision(self.PREVIOUS)
        self._walker()
        with engine.begin() as connection:
            connection.execute(text("INSERT INTO stocktakes (started_by_user_id, location) VALUES (1, 'A')"))

        schema.upgrade_to(self.REVISION)

        with engine.connect() as connection:
            rows = connection.execute(text("SELECT location, collection_id FROM stocktakes")).all()
        assert [tuple(row) for row in rows] == [("A", None)]

    def test_a_walk_naming_a_location_and_a_collection_is_refused(self):
        at_revision(self.REVISION)
        self._walker()
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            self._walk("A", 1)

    def test_the_downgrade_refuses_while_a_walk_of_a_collection_is_kept(self):
        from alembic import command

        at_revision(self.REVISION)
        self._walker()
        self._walk(None, 1)

        with pytest.raises(RuntimeError, match="collection"):
            command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            kept = connection.execute(text("SELECT collection_id FROM stocktakes")).scalars().all()
        assert kept == [1]


class TestTheLibraryWordsItsOwnMail:
    """`e920a3c5d7f1`: `mail_text_overrides`, a new table, so there is nothing to
    backfill. Run on whichever engine the suite points at."""

    PREVIOUS: Final = "f841c5a2d9e7"
    REVISION: Final = "e920a3c5d7f1"

    def test_the_upgrade_adds_the_table_and_the_downgrade_drops_it(self):
        from alembic import command

        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        assert "mail_text_overrides" in table_names()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert "mail_text_overrides" not in table_names()


class TestARefusedTypedCardRequestIsKept:
    """`b825d1f4a6c3`: `refused_requests`, a new table, so there is nothing to
    backfill. Run on whichever engine the suite points at."""

    PREVIOUS: Final = "c842d5e8a2b6"
    REVISION: Final = "b825d1f4a6c3"

    def test_the_upgrade_adds_the_table_and_the_downgrade_drops_it(self):
        from alembic import command

        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        assert "refused_requests" in table_names()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert "refused_requests" not in table_names()


class TestAMessageLogPerPatron:
    """`f891b2d4c6a8`: `patron_messages`, a new table, so there is nothing to
    backfill. Run on whichever engine the suite points at."""

    PREVIOUS: Final = "f869a2d4c7e1"
    REVISION: Final = "f891b2d4c6a8"

    def test_the_upgrade_adds_the_table_and_the_downgrade_drops_it(self):
        from alembic import command

        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        assert "patron_messages" in table_names()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert "patron_messages" not in table_names()


class TestALoanEventNamesItsStation:
    """`a12d5c7e9f30`: `tally_months.station_id`, a key column. Run on
    whichever engine the suite points at, since each engine takes its own
    path to a wider primary key."""

    PREVIOUS: Final = "f3a9c1e07b52"
    REVISION: Final = "a12d5c7e9f30"
    _COLUMNS: Final = (
        "year, month, measure, restricted, collection_id, format, patron_category_id,"
        " borrower_kind, door, detail, currency, value, amount_minor"
    )

    def _row(self, connection: Connection, *, value: int, station: int | None = None) -> None:
        """One issue at a station door; `station` None writes no station, as before the revision."""
        columns, values = (
            self._COLUMNS,
            f"2026, 12, 'issued', false, 0, '', 0, 'patron', 'station', '', '', {value}, 0",
        )
        if station is not None:
            columns, values = f"{columns}, station_id", f"{values}, {station}"
        connection.execute(text(f"INSERT INTO tally_months ({columns}) VALUES ({values})"))

    @staticmethod
    def _counts() -> list[tuple[int, int]]:
        with engine.connect() as connection:
            rows = connection.execute(text("SELECT station_id, value FROM tally_months ORDER BY station_id"))
            return [tuple(row) for row in rows]

    def test_a_count_from_before_the_revision_reads_at_no_station(self):
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            self._row(connection, value=3)
            connection.commit()

        schema.upgrade_to(self.REVISION)

        assert self._counts() == [(0, 3)]

    def test_two_stations_count_apart_under_otherwise_equal_keys(self):
        at_revision(self.REVISION)
        with engine.connect() as connection:
            self._row(connection, value=1, station=4)
            self._row(connection, value=2, station=5)
            connection.commit()

        assert self._counts() == [(4, 1), (5, 2)]

    def test_the_downgrade_folds_each_station_into_the_count_at_no_station(self):
        from alembic import command

        at_revision(self.REVISION)
        with engine.connect() as connection:
            self._row(connection, value=3, station=0)
            self._row(connection, value=1, station=4)
            self._row(connection, value=2, station=5)
            connection.commit()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            assert connection.execute(text("SELECT value FROM tally_months")).scalars().all() == [6]

    def test_the_downgrade_keeps_a_count_made_only_at_stations(self):
        from alembic import command

        at_revision(self.REVISION)
        with engine.connect() as connection:
            self._row(connection, value=1, station=4)
            self._row(connection, value=2, station=5)
            connection.commit()

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            assert connection.execute(text("SELECT value FROM tally_months")).scalars().all() == [3]

    def test_the_upgrade_widens_the_key_without_a_warning(self):
        """SQLAlchemy says a key disagreeing with its columns' flags may become an error.

        The filter is on the upgrade alone, not a mark: a mark also covers the module
        fixture building the chain, whose unrelated reflection warnings then fail setup.
        """
        at_revision(self.PREVIOUS)

        with warnings.catch_warnings():
            warnings.simplefilter("error", SAWarning)
            schema.upgrade_to(self.REVISION)

        assert "station_id" in inspect(engine).get_pk_constraint("tally_months")["constrained_columns"]


class TestASearchThatFoundNothingIsKeptByItsDays:
    """`d1a7c3e95b20`: `search_terms`, a new table, so there is nothing to
    backfill. Run on whichever engine the suite points at."""

    PREVIOUS: Final = "a12d5c7e9f30"
    REVISION: Final = "d1a7c3e95b20"

    def test_the_upgrade_adds_the_table_and_its_age_index_and_the_downgrade_drops_it(self):
        from alembic import command

        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        indexes = {index["name"] for index in inspect(engine).get_indexes("search_terms")}
        assert "ix_search_terms_first_day" in indexes

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        assert "search_terms" not in table_names()

    def test_a_row_counting_no_day_is_refused(self):
        at_revision(self.REVISION)
        with pytest.raises(REFUSED_BY_THE_DATABASE), engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO search_terms (digest, first_day, last_day, days)"
                    " VALUES ('d', '2026-12-01', '2026-12-01', 0)"
                )
            )


class TestAPickupFiledBeforeCodesGetsOne:
    """Revision c825f15a7e20, which draws a slip code for every pickup there is."""

    PREVIOUS = "f855c3a7d2e9"
    REVISION = "c825f15a7e20"

    def test_each_pickup_upgraded_carries_a_code_of_its_own_the_desk_reads_as_one(self) -> None:
        """The revision's frozen check digit against `accession`'s, so a slip printed for
        an upgraded pickup is not refused as noise when its barcode is scanned."""
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(text("INSERT INTO instances (title) VALUES ('Dune')"))
            connection.execute(text("INSERT INTO books (instance_id) VALUES (1), (1)"))
            connection.execute(
                text(
                    "INSERT INTO pickups (book_id, loaned_to_name, source) "
                    "VALUES (1, 'Kim', 'desk'), (2, 'Lee', 'desk')"
                )
            )
            connection.commit()
        schema.upgrade_to(self.REVISION)
        with engine.connect() as connection:
            codes = connection.execute(text("SELECT code FROM pickups")).scalars().all()

        assert len(set(codes)) == 2
        assert all(accession.is_pickup_code(code) for code in codes)


class TestALicensedEbookBelongsToARecordSet:
    """`f896b2c4d6e8`: record sets, their loads, and `licensed` (ticket 896).

    The `books` rebuild swaps `ck_books_ownership` and adds three checks beside
    it, so an existing copy must come through as it was; the downgrade refuses
    while a set still holds a Book rather than rewriting the vendor's records.
    """

    PREVIOUS: Final = "a871c0e5d505"
    REVISION: Final = "f896b2c4d6e8"

    @classmethod
    def _a_set_book(cls, connection: Connection) -> int:
        """A set holding one Book keyed `v1`: the set's id."""
        set_id = connection.execute(
            text("INSERT INTO record_sets (name, name_folded) VALUES ('Ebooks', 'ebooks') RETURNING id")
        ).scalar_one()
        cls._a_book_in(connection, set_id, "v1")
        return set_id

    @staticmethod
    def _a_book_in(connection: Connection, set_id: int, key: str) -> None:
        instance = connection.execute(
            text("INSERT INTO instances (title) VALUES ('Dune') RETURNING id")
        ).scalar_one()
        connection.execute(
            text(
                "INSERT INTO books (instance_id, is_private, ownership, record_set_id, record_set_key)"
                " VALUES (:instance, FALSE, 'licensed', :set, :key)"
            ),
            {"instance": instance, "set": set_id, "key": key},
        )

    @staticmethod
    def _a_book(connection: Connection, ownership: str) -> None:
        instance = connection.execute(
            text("INSERT INTO instances (title) VALUES ('Atlas') RETURNING id")
        ).scalar_one()
        connection.execute(
            text("INSERT INTO books (instance_id, is_private, ownership) VALUES (:instance, FALSE, :owned)"),
            {"instance": instance, "owned": ownership},
        )

    def test_the_upgrade_keeps_an_owned_copy_and_admits_a_set_book(self):
        at_revision(self.PREVIOUS)
        with engine.begin() as connection:
            self._a_book(connection, "owned")

        schema.upgrade_to(self.REVISION)
        with engine.begin() as connection:
            self._a_set_book(connection)

        with engine.connect() as connection:
            rows = connection.execute(text("SELECT ownership, record_set_key FROM books ORDER BY id")).all()
        assert [tuple(row) for row in rows] == [("owned", None), ("licensed", "v1")]

    def test_a_licensed_book_outside_a_set_is_refused(self):
        at_revision(self.REVISION)
        with engine.connect() as connection, pytest.raises(REFUSED_BY_THE_DATABASE):
            self._a_book(connection, "licensed")

    @pytest.mark.parametrize("door", ["sru", "oai"])
    def test_a_door_open_on_an_unpublished_set_is_refused(self, door):
        """Owner Q381: no machine door hands out a record the library's own catalogue hides."""
        at_revision(self.REVISION)
        with engine.connect() as connection, pytest.raises(REFUSED_BY_THE_DATABASE):
            connection.execute(
                text(
                    f"INSERT INTO record_sets (name, name_folded, published, {door})"
                    " VALUES ('E', 'e', FALSE, TRUE)"
                )
            )

    def test_a_door_open_on_a_published_set_is_admitted(self):
        at_revision(self.REVISION)
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO record_sets (name, name_folded, published, sru, oai)"
                    " VALUES ('E', 'e', TRUE, TRUE, TRUE)"
                )
            )
        with engine.connect() as connection:
            assert connection.execute(text("SELECT count(*) FROM record_sets")).scalar_one() == 1

    def test_a_second_book_under_a_key_its_set_already_holds_is_refused(self):
        """The vendor's key names one record of its set, so a reload updates rather than duplicates."""
        at_revision(self.REVISION)
        with engine.begin() as connection:
            set_id = self._a_set_book(connection)
        with engine.connect() as connection, pytest.raises(REFUSED_BY_THE_DATABASE):
            self._a_book_in(connection, set_id, "v1")

    def test_deleting_a_set_that_still_holds_a_book_is_refused_and_keeps_the_book(self):
        """`RESTRICT`: a cascade would delete the set's Books, trash and all, with it."""
        at_revision(self.REVISION)
        with engine.begin() as connection:
            set_id = self._a_set_book(connection)
        # The connection closes even when nothing is refused: left open, it holds SQLite's
        # write lock, and the next test's migration waits on it until the run's bound.
        with engine.connect() as connection, pytest.raises(REFUSED_BY_THE_DATABASE):
            connection.execute(text("DELETE FROM record_sets WHERE id = :set"), {"set": set_id})
        with engine.connect() as connection:
            held = connection.execute(text("SELECT count(*) FROM books WHERE record_set_id IS NOT NULL"))
            assert held.scalar_one() == 1

    def test_the_downgrade_refuses_while_a_set_holds_a_book(self):
        from alembic import command

        at_revision(self.REVISION)
        with engine.begin() as connection:
            self._a_set_book(connection)

        with pytest.raises(RuntimeError, match="Record sets still hold Books"):
            command.downgrade(schema._alembic_config(), self.PREVIOUS)

    def test_the_downgrade_with_no_set_book_drops_both_tables_and_both_columns(self):
        from alembic import command

        at_revision(self.REVISION)

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        columns = {column["name"] for column in inspect(engine).get_columns("books")}
        tables = {"record_sets", "record_set_loads"} & table_names()
        left = ({"record_set_id", "record_set_key"} & columns, tables)
        assert left == (set(), set())


class TestAnErasedPatronsIdIsNeverReused:
    """`f916c2a4e6b8`, which rebuilds `patrons` with `AUTOINCREMENT` on SQLite
    and leaves Postgres as it was. Run on whichever engine the suite points at."""

    PREVIOUS: Final = "f896b2c4d6e8"
    REVISION: Final = "f916c2a4e6b8"

    @staticmethod
    def _patron(card: str) -> int:
        with engine.begin() as connection:
            patron: int = connection.execute(
                text(
                    "INSERT INTO patrons (card_number, surname, surname_folded) "
                    "VALUES (:card, 'Lee', 'lee') RETURNING id"
                ),
                {"card": card},
            ).scalar_one()
        return patron

    @staticmethod
    def _shape() -> dict[str, Any]:
        """Every column, CHECK, index and foreign key on `patrons`, and the
        `patrons` foreign keys of every other table. Indexes and CHECKs are read
        off the database's own catalogue where reflection could agree with the
        batch rebuild about something neither sees."""
        inspector = inspect(engine)
        shape: dict[str, Any] = {
            "columns": [
                (column["name"], str(column["type"]), column["nullable"], column.get("default"))
                for column in inspector.get_columns("patrons")
            ],
            "checks": sorted(str(check["sqltext"]) for check in inspector.get_check_constraints("patrons")),
            "foreign keys": sorted(str(key) for key in inspector.get_foreign_keys("patrons")),
            "unique": sorted(
                str(unique["column_names"]) for unique in inspector.get_unique_constraints("patrons")
            ),
            "indexes": sorted(
                (index["name"], str(index["column_names"]), index["unique"])
                for index in inspector.get_indexes("patrons")
            ),
            "referenced by": sorted(
                f"{table}.{key['constrained_columns']} {key.get('options')}"
                for table in inspector.get_table_names()
                for key in inspector.get_foreign_keys(table)
                if key["referred_table"] == "patrons"
            ),
        }
        if engine.dialect.name == "sqlite":
            with engine.connect() as connection:
                table = connection.execute(
                    text("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'patrons'")
                ).scalar_one()
                shape["sqlite indexes"] = sorted(
                    connection.execute(
                        text(
                            "SELECT sql FROM sqlite_master "
                            "WHERE type = 'index' AND tbl_name = 'patrons' AND sql IS NOT NULL"
                        )
                    ).scalars()
                )
            shape["CHECK keywords"] = table.upper().count("CHECK")
        return shape

    @pytest.mark.sqlite_only(reason="reads the DDL SQLite keeps in sqlite_master")
    def test_the_model_and_the_migration_both_declare_autoincrement(self):
        """The suite's schema is the migrations', so without this dropping the
        keyword from `Patron` leaves every test green while a schema built from
        the model reuses ids again."""
        fresh = create_engine("sqlite://")
        Base.metadata.create_all(fresh)
        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        statement = "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'patrons'"

        with fresh.connect() as built, engine.connect() as migrated:
            assert "AUTOINCREMENT" in built.execute(text(statement)).scalar_one().upper()
            assert "AUTOINCREMENT" in migrated.execute(text(statement)).scalar_one().upper()

    @pytest.mark.sqlite_only(reason="reads the DDL SQLite keeps in sqlite_master")
    def test_every_later_batch_on_patrons_keeps_the_keyword(self):
        """A later revision's batch rebuilds `patrons` on SQLite, and
        reflection cannot see the keyword: one that forgets `table_kwargs`
        drops it at head while this revision's own tests stay green."""
        at_head()

        with engine.connect() as connection:
            statement = connection.execute(
                text("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'patrons'")
            ).scalar_one()
        assert "AUTOINCREMENT" in statement.upper()

    def test_the_newest_patron_erased_after_the_upgrade_leaves_their_id_to_nobody(self):
        at_revision(self.PREVIOUS)
        schema.upgrade_to(self.REVISION)
        erased = self._patron("C1")
        with engine.begin() as connection:
            connection.execute(text("DELETE FROM patrons WHERE id = :id"), {"id": erased})

        assert self._patron("C2") > erased

    def test_the_rebuild_keeps_every_patron_and_every_constraint(self):
        at_revision(self.PREVIOUS)
        first, second = self._patron("C1"), self._patron("C2")
        before = self._shape()

        schema.upgrade_to(self.REVISION)

        with engine.connect() as connection:
            kept = connection.execute(text("SELECT id, card_number FROM patrons ORDER BY id")).all()
        assert [tuple(row) for row in kept] == [(first, "C1"), (second, "C2")]
        assert self._shape() == before
        # Matched, since a lost NOT NULL default raises IntegrityError as well.
        with pytest.raises(IntegrityError, match=r"(?i)unique"):
            self._patron("C1")

    def test_the_downgrade_keeps_every_patron(self):
        from alembic import command

        at_revision(self.REVISION)
        patron = self._patron("C1")

        command.downgrade(schema._alembic_config(), self.PREVIOUS)

        with engine.connect() as connection:
            assert connection.execute(text("SELECT id FROM patrons")).scalars().all() == [patron]


class TestALapsedPatronsLastActivityIsBackfilled:
    """Revision c875a4d2e6b1, which stamps `patrons.last_active_at` from the
    loans and the years each patron borrowed in, so a library switching the
    lifecycle on does not lock everybody whose loans the retention pruned."""

    PREVIOUS: Final = "e851a4c7b2d3"
    REVISION: Final = "c875a4d2e6b1"

    def test_the_stamp_is_the_later_of_the_latest_loan_and_the_end_of_the_latest_year(self) -> None:
        at_revision(self.PREVIOUS)
        with engine.connect() as connection:
            connection.execute(
                text(
                    "INSERT INTO patrons (card_number, surname, surname_folded) "
                    "VALUES ('C1', 'Lee', 'lee'), ('C2', 'Kim', 'kim'), ('C3', 'Ray', 'ray')"
                )
            )
            connection.execute(text("INSERT INTO instances (title) VALUES ('Dune')"))
            connection.execute(text("INSERT INTO books (instance_id) VALUES (1), (1)"))
            connection.execute(
                text("INSERT INTO users (username, password_hash, is_admin) VALUES ('kim','x',TRUE)")
            )
            # The first patron: a loan back after the end of their latest year.
            # The second: an old loan and a later year whose loans were pruned.
            connection.execute(
                text(
                    "INSERT INTO loans"
                    " (book_id, loaned_to_patron_id, loaned_by_user_id, loaned_at, returned_at) "
                    "VALUES (1, 1, 1, '2020-03-01 10:00:00', '2020-04-02 11:00:00'), "
                    "(2, 1, 1, '2018-05-01 10:00:00', '2018-05-20 10:00:00'), "
                    "(2, 2, 1, '2017-01-01 10:00:00', '2017-01-10 10:00:00')"
                )
            )
            connection.execute(
                text("INSERT INTO borrower_years (patron_id, year) VALUES (1, 2019), (2, 2017), (2, 2021)")
            )
            connection.commit()

        schema.upgrade_to(self.REVISION)

        with engine.connect() as connection:
            stamps = connection.execute(text("SELECT id, last_active_at FROM patrons ORDER BY id")).all()
        assert [(patron, _naive(at)) for patron, at in stamps] == [
            (1, datetime(2020, 4, 2, 11)),
            (2, datetime(2021, 12, 31, 23, 59, 59)),
            (3, None),
        ]


def _naive(at: object) -> datetime | None:
    """A DateTime as either engine answers it: SQLite through `text()` gives its stored text."""
    if at is None or isinstance(at, datetime):
        return at
    return datetime.fromisoformat(str(at))


class TestACopyCarriesAnAlertAndItsMaterials:
    """`c853a7e2d4f1`: a copy's alert and accompanying materials, null on every existing row."""

    PREVIOUS: Final = "c875a4d2e6b1"
    REVISION: Final = "c853a7e2d4f1"

    def test_the_upgrade_shows_nothing_on_an_existing_copy(self):
        at_revision(self.PREVIOUS)
        with engine.begin() as connection:
            instance = connection.execute(
                text("INSERT INTO instances (title) VALUES ('Atlas') RETURNING id")
            ).scalar_one()
            connection.execute(
                text("INSERT INTO books (instance_id, is_private) VALUES (:instance, FALSE)"),
                {"instance": instance},
            )

        schema.upgrade_to(self.REVISION)

        with engine.connect() as connection:
            shown = connection.execute(text("SELECT alert, materials FROM books")).all()
        assert [tuple(row) for row in shown] == [(None, None)]
