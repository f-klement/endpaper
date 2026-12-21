"""Tests for backend/models.py: constraints, defaults and relationships.

These exercise the ORM directly rather than through the API, because the
behaviour under test belongs to the schema.
"""

import ast
import itertools
import logging
import os
import re
import sqlite3
import unicodedata
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from sqlalchemy import (
    CheckConstraint,
    String,
    bindparam,
    create_engine,
    delete,
    event,
    insert,
    select,
    text,
    update,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import credentials
import filing
import models
from database import Base, SessionLocal, engine
from enums import (
    LIVE_PICKUP_STATES,
    AuthorityProvenance,
    AuthorityScheme,
    AuthoritySupplier,
    BookFormat,
    CatalogueSource,
    ClassificationScheme,
    HoldState,
    OwnershipStatus,
    PickupState,
    WithdrawalReason,
)
from models import (
    AUTHORITY_IDENTIFIER_MAX,
    CLASSIFICATION_NUMBER_MAX,
    CLASSIFICATION_SORT_KEY_MAX,
    HARVESTED_IS_NOBODYS_AND_PUBLIC_SQL,
    ONE_BORROWER_SQL,
    OPDS_CREDENTIAL_PREFIX,
    AppendOnlyRefused,
    AuthorIdentifier,
    Book,
    CardFeeRule,
    Classification,
    Collection,
    FeeRule,
    Instance,
    Loan,
    Note,
    Patron,
    Quote,
    RecordSet,
    Station,
    Tag,
    User,
    UserBook,
    harvested_is_nobodys_and_public,
    is_switch_target,
    names_exactly_one_borrower,
    new_opds_credential_key,
    note_visible_to,
    switch_targets,
    visible_to,
)

# One walk of the tree, shared, so a rule added here scans the corpus every
# other rule scans. See its docstring for why the exclusion lives there.
from tests.corpus import application_sources, shipped_modules
from tests.helpers import REFUSED_BY_THE_DATABASE, a_pickup, duplicated_key

TREE_GUARDS = {
    "TestAHighlightReadIsNarrowedToItsReader": ("application_sources",),
    "TestANoteReadIsNarrowedToItsReader": ("application_sources",),
    "TestEveryMentionOfAnItemsInstanceIsClassified": ("shipped_modules",),
}

BACKEND = Path(__file__).resolve().parent.parent


@pytest.fixture
def user(db) -> User:
    u = User(username="reader", password_hash="x")
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def book(db) -> Book:
    b = Book(title="A Book")
    db.add(b)
    db.commit()
    db.refresh(b)
    return b


class TestUser:
    def test_username_is_unique(self, db, user):
        db.add(User(username="reader", password_hash="y"))
        with pytest.raises(IntegrityError):
            db.commit()

    def test_is_admin_defaults_to_false(self, db, user):
        assert user.is_admin is False

    def test_created_at_is_populated_by_the_database(self, db, user):
        assert user.created_at is not None

    def test_is_test_account_defaults_to_false(self, db, user):
        """Nothing becomes switchable by being created the ordinary way."""
        assert user.is_test_account is False


class TestIsSwitchTarget:
    """What an admin may exchange a password for a session on.

    The predicate the whole feature turns on. A directory-backed account must
    never satisfy it in any mode: an admin who could mint a session for an LDAP
    or proxy member would be able to read that member's private books.
    """

    @staticmethod
    def _stored(db, **fields) -> User:
        """A committed row, because `auth_source` is a column default: on an
        object that has never been inserted it is still None, and the
        predicate would be answering about a row that does not exist."""
        account = User(**fields)
        db.add(account)
        db.commit()
        db.refresh(account)
        return account

    def test_an_admin_created_test_account_is_one(self, db):
        account = self._stored(db, username="tester", password_hash="x", is_test_account=True)
        assert is_switch_target(account) is True

    def test_nobody_is_not(self):
        assert is_switch_target(None) is False

    def test_an_ordinary_local_account_is_not(self, db, user):
        """It belongs to a real person, and this app is not asked to hold the
        opinion that an admin knows their password."""
        assert is_switch_target(user) is False

    def test_a_directory_account_is_not_even_when_flagged(self, db):
        """The flag alone does not decide it. A row that carries the flag and
        a directory source is not a shape this app writes, so if one exists it
        was hand-edited, and the answer is still no."""
        account = self._stored(
            db,
            username="tester",
            password_hash="x",
            is_test_account=True,
            auth_source="ldap",
        )
        assert is_switch_target(account) is False

    def test_a_test_account_with_no_password_is_not(self, db):
        """There would be nothing to check, which is the whole guarantee."""
        account = self._stored(db, username="tester", password_hash=None, is_test_account=True)
        assert is_switch_target(account) is False

    def test_an_admin_is_not_even_when_flagged(self, db):
        """Nothing writes this row today. If anything ever does, a token that
        overrides the proxy's own header would be an admin session that never
        passes the portal again, for as long as the token lives."""
        account = self._stored(
            db,
            username="tester",
            password_hash="x",
            is_test_account=True,
            is_admin=True,
        )
        assert is_switch_target(account) is False

    def test_the_query_predicate_selects_the_same_rows(self, db):
        """Two spellings of one rule, in two languages, which is a thing that
        drifts. Neither can be dropped, so this is what keeps them equal."""
        # Annotated because the values are of mixed type, which mypy otherwise
        # widens to `object` and then refuses to unpack.
        rows: list[dict[str, Any]] = [
            {"username": "target", "password_hash": "x", "is_test_account": True},
            {"username": "member", "password_hash": "x"},
            {"username": "no-hash", "password_hash": None, "is_test_account": True},
            {"username": "empty-hash", "password_hash": "", "is_test_account": True},
            {
                "username": "directory",
                "password_hash": "x",
                "is_test_account": True,
                "auth_source": "ldap",
            },
            {
                "username": "flagged-admin",
                "password_hash": "x",
                "is_test_account": True,
                "is_admin": True,
            },
        ]
        for fields in rows:
            self._stored(db, **fields)

        by_query = {user.username for user in db.query(User).filter(switch_targets())}
        in_python = {user.username for user in db.query(User) if is_switch_target(user)}

        assert by_query == in_python == {"target"}


class TestQuote:
    """A passage copied out of a book. Shaped after `Note`, plus a page."""

    def test_a_quote_needs_no_page(self, db, user, book):
        """The ordinary case for a line somebody remembers rather than looks up."""
        db.add(Quote(book_id=book.id, user_id=user.id, text="A line"))
        db.commit()
        assert db.query(Quote).one().page is None

    def test_page_zero_is_refused_by_the_database(self, db, user, book):
        """`ck_quotes_page_bounds`, not only `QuoteCreate`. A restore inserts
        through Core and never sees a Pydantic model, which is the same reason
        `ck_reading_progress_bounds` exists."""
        db.add(Quote(book_id=book.id, user_id=user.id, text="A line", page=0))
        with pytest.raises(IntegrityError):
            db.commit()

    def test_a_page_past_the_ceiling_is_refused_by_the_database(self, db, user, book):
        db.add(Quote(book_id=book.id, user_id=user.id, text="A line", page=100_001))
        with pytest.raises(IntegrityError):
            db.commit()

    def test_the_ceiling_is_the_one_the_schema_uses(self):
        """Two spellings of one number, so they cannot drift. A CHECK that
        disagreed with the schema bound would answer 500 for exactly the values
        between them."""
        from models import MAX_PAGE_NUMBER_IN_A_BOOK
        from schemas.progress import MAX_PAGE

        assert MAX_PAGE == MAX_PAGE_NUMBER_IN_A_BOOK

    def test_an_over_long_excerpt_is_refused_by_the_database(self, db, user, book):
        """`ck_quotes_text_bounds`, because `String(2000)` refuses nothing.

        SQLite ignores VARCHAR width: before the CHECK existed, a Core insert
        of 50,000 characters into this column stored 50,000, so the docstrings
        claiming the ceiling was "in the database and not only in the schema"
        described a rule that was not there. Only `backup.restore` reaches this
        table without `QuoteCreate`, so it was a false claim rather than a live
        hole; it is now neither.
        """
        db.add(Quote(book_id=book.id, user_id=user.id, text="x" * 2_001))
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            db.commit()

    def test_an_excerpt_at_the_ceiling_is_stored(self, db, user, book):
        db.add(Quote(book_id=book.id, user_id=user.id, text="x" * 2_000))
        db.commit()
        assert len(db.query(Quote).one().text) == 2_000

    def test_an_over_long_remark_is_refused_by_the_database(self, db, user, book):
        """The same CHECK covers `note`, which is the field an over-long value
        is most likely to reach: it is optional, so nothing else looks at it."""
        db.add(Quote(book_id=book.id, user_id=user.id, text="ok", note="y" * 1_001))
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            db.commit()

    def test_a_null_remark_satisfies_the_length_check(self, db, user, book):
        """`note IS NULL OR length(note) <= n`. Without the null branch the
        CHECK evaluates to NULL, which SQLite treats as passing, so this pins
        the branch rather than the outcome."""
        db.add(Quote(book_id=book.id, user_id=user.id, text="ok", note=None))
        db.commit()
        assert db.query(Quote).one().note is None

    def test_a_nul_carrying_excerpt_cannot_walk_past_the_ceiling(self, db, user, book):
        """The arm the character inequality cannot supply on its own, on the
        schema a deployment runs.

        SQLite's `length()` counts characters **up to the first NUL**, so this
        value reports a length of 1 and carries 8,003 bytes. Pydantic refuses it
        by counting the Python string, which counts past a NUL, and Pydantic is
        exactly what `backup.restore` does not run. That leaves this constraint
        as the only thing between a hand edited archive and an unbounded write.

        **Against the migrated schema, not the model's declaration**, which is
        the distinction `TestTheColumnRefusesWhatTheSchemaWouldHaveRefused`
        states at its own site: editing `models.py` alone fails nothing.
        `f4a1c62d0b97` is the revision this exercises.
        """
        db.add(Quote(book_id=book.id, user_id=user.id, text="a\x00" + "x" * 8_000))
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            db.commit()

    def test_a_nul_carrying_remark_cannot_either(self, db, user, book):
        """The diagonal: the NUL in the second column rather than the first.

        Without this, a byte arm covering `text` alone scores every other case
        in this class, and `note` is the column an over-long value is likelier
        to reach because nothing else looks at it.
        """
        db.add(
            Quote(
                book_id=book.id,
                user_id=user.id,
                text="a line",
                note="a\x00" + "y" * 4_000,
            )
        )
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            db.commit()

    def test_the_schema_admits_a_nul_which_is_why_this_column_bounds_bytes(self):
        """The premise the byte arm rests on, at a rung above prose.

        `f4a1c62d0b97` refuses `instr(text, char(0)) = 0`, which would make the
        character count readable rather than exact, and the whole reason is that
        this schema stores a NUL today: adding that arm would turn an upgrade that cannot fail on
        any row this application wrote into one that fails on a row a member
        could already have pasted in.

        **That reason was recorded and nothing enforced it.** Add a control
        character filter to `QuoteCreate` and the recorded reason silently
        becomes false, so the cheaper arm would be available and nobody would
        know. This is the tripwire: if it goes red, read the revision, because
        the decision it records is open again.

        `min_length` and `max_length` count a Python string, whose `len` counts
        past a NUL, which is separately why no application path can write a row
        the new ceiling refuses.
        """
        from schemas.quote import QuoteCreate

        parsed = QuoteCreate(text="a\x00b")

        assert parsed.text == "a\x00b"

    def test_the_widest_legitimate_excerpt_is_still_stored(self, db, user, book):
        """The other side, without which a constraint refusing everything passes
        the two cases above.

        **Exactly on the boundary.** Four bytes is UTF-8's widest character, so
        an excerpt spending the whole character budget on four byte characters
        is 8,000 bytes and lands on the byte arm rather than under it. One ASCII
        character would leave three bytes of slack, which is room for a mutation
        to shrink the multiplier and stay green.
        """
        db.add(
            Quote(
                book_id=book.id,
                user_id=user.id,
                text="\U0001f600" * 2_000,
                note="\U0001f600" * 1_000,
            )
        )
        db.commit()

        assert len(db.query(Quote).one().text) == 2_000

    def test_the_book_id_index_is_the_composite_and_only_the_composite(self):
        """No standalone `ix_quotes_book_id` beside `ix_quotes_book_page`.

        A composite leading with the same column serves every lookup a
        standalone one would, so shipping both is a second B-tree written on
        every insert for nothing. `reading_progress`, `user_books` and `loans`
        each keep a standalone `book_id` index because their composite leads
        with a different column or is partial; none of those reasons applies
        here, and this is what stops one being added back out of symmetry.
        """
        # From the metadata, not `Quote.__table__`: a declarative class types
        # that attribute as the wider `FromClause`, which has no `indexes`.
        # The same trap `backup.py` and `conftest.py` both document for
        # `insert` and `delete`.
        shapes = {
            tuple(column.name for column in index.columns) for index in Base.metadata.tables["quotes"].indexes
        }
        assert ("book_id", "page") in shapes, shapes
        assert ("book_id",) not in shapes, shapes

    def test_deleting_a_book_takes_its_quotes(self, db, user, book):
        """Cascaded like the notes beside them: a passage has no meaning
        without the book it came out of."""
        db.add(Quote(book_id=book.id, user_id=user.id, text="A line"))
        db.commit()

        db.delete(book)
        db.commit()

        assert db.query(Quote).count() == 0


class TestPickup:
    """`uq_pickups_one_live_per_book`: the database, not a router, refuses a
    second pickup of a copy while one holds it."""

    @pytest.mark.parametrize("state", LIVE_PICKUP_STATES, ids=str)
    def test_a_second_live_pickup_of_a_copy_is_refused(self, db, book, state):
        a_pickup(db, book.id, state)
        with pytest.raises(REFUSED_BY_THE_DATABASE) as refused:
            a_pickup(db, book.id)
        assert duplicated_key(refused.value) == ("pickups.book_id",)

    @pytest.mark.parametrize(
        "state", [PickupState.COLLECTED, PickupState.CANCELLED, PickupState.LAPSED], ids=str
    )
    def test_a_closed_pickup_leaves_room_for_a_live_one(self, db, book, state):
        a_pickup(db, book.id, state)
        a_pickup(db, book.id)
        assert db.query(models.Pickup).filter_by(book_id=book.id).count() == 2

    def test_a_ready_pickup_without_a_date_is_refused(self, db, book):
        db.add(models.Pickup(book_id=book.id, source="desk", state=PickupState.READY, loaned_to_name="Kim"))
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            db.commit()


class TestHold:
    """`uq_holds_one_waiting_per_patron_title`: one place per patron per title,
    held by the database when two places race past `lending.place_hold`."""

    @staticmethod
    def _hold(db, book: Book, patron_id: int, state: HoldState = HoldState.WAITING) -> None:
        closed = None if state is HoldState.WAITING else datetime(2026, 1, 1)
        db.add(
            models.Hold(
                instance_id=book.instance_id,
                patron_id=patron_id,
                source="desk",
                state=state,
                closed_at=closed,
            )
        )
        db.commit()

    @staticmethod
    def _patron(db) -> int:
        patron = models.Patron(card_number="C1", surname="Lee")
        db.add(patron)
        db.commit()
        return patron.id

    def test_a_second_waiting_hold_by_one_patron_on_one_title_is_refused(self, db, book):
        patron = self._patron(db)
        self._hold(db, book, patron)
        with pytest.raises(REFUSED_BY_THE_DATABASE) as refused:
            self._hold(db, book, patron)
        assert duplicated_key(refused.value) == ("holds.instance_id", "holds.patron_id")

    @pytest.mark.parametrize("state", [HoldState.FILLED, HoldState.CANCELLED, HoldState.EXPIRED], ids=str)
    def test_a_closed_hold_leaves_room_for_a_waiting_one(self, db, book, state):
        patron = self._patron(db)
        self._hold(db, book, patron, state)
        self._hold(db, book, patron)
        assert db.query(models.Hold).count() == 2

    def test_a_closed_hold_without_a_date_is_refused(self, db, book):
        db.add(
            models.Hold(
                instance_id=book.instance_id, patron_id=self._patron(db), source="desk", state="cancelled"
            )
        )
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            db.commit()


class TestBook:
    def test_title_is_required(self, db):
        db.add(Book())
        with pytest.raises(IntegrityError):
            db.commit()

    def test_the_database_lets_two_instances_share_an_isbn(self, db):
        """The rule that one ISBN is one Book is the add door's, not an index's:
        the split instances of an all private copy group share its ISBN (owner,
        Q209), and a race past the door lands a duplicate /duplicates offers for
        merge (owner, Q212). The door's refusal is
        `routers/test_books.TestAddBook.test_duplicate_isbn_is_409`. A unique
        index put back makes the second commit raise, and this arm goes red."""
        db.add(Book(title="One", isbn="9780441013593"))
        db.commit()
        db.add(Book(title="Two", isbn="9780441013593"))
        db.commit()
        assert db.scalars(select(Instance.isbn)).all() == ["9780441013593", "9780441013593"]

    def test_several_books_may_have_no_isbn(self, db):
        """The ISBN is nullable: a hand added book carries none."""
        db.add_all([Book(title="One"), Book(title="Two")])
        db.commit()
        assert db.query(Book).count() == 2

    def test_is_private_defaults_to_false(self, db, book):
        assert book.is_private is False

    def test_optional_metadata_starts_empty(self, db, book):
        assert (book.author, book.publisher, book.year, book.description) == (None, None, None, None)


class TestARecordSetBook:
    """A vendor's licensed ebook: licensed exactly when it names a set, keyed,
    and nobody's (ticket 896). Each case breaks one constraint on a row that
    the constraints otherwise store."""

    @pytest.fixture
    def record_set(self, db) -> RecordSet:
        row = RecordSet(name="Ebook Central")
        db.add(row)
        db.commit()
        return row

    @staticmethod
    def _set_book(record_set: RecordSet, **changed: Any) -> Book:
        columns: dict[str, Any] = {
            "title": "Dune",
            "ownership": OwnershipStatus.LICENSED,
            "record_set_id": record_set.id,
            "record_set_key": "v1",
        }
        return Book(**(columns | changed))

    def test_a_licensed_book_of_a_set_is_stored(self, db, record_set):
        db.add(self._set_book(record_set))
        db.commit()
        assert db.scalars(select(Book.ownership)).all() == [OwnershipStatus.LICENSED]

    @pytest.mark.parametrize(
        "changed",
        [
            pytest.param({"record_set_key": None}, id="a set book with no key"),
            pytest.param({"ownership": OwnershipStatus.OWNED}, id="an owned copy inside a set"),
            pytest.param({"record_set_id": None, "record_set_key": None}, id="a licensed book outside a set"),
            pytest.param({"is_private": True}, id="a private set book"),
            pytest.param(
                {"record_set_id": None, "ownership": OwnershipStatus.OWNED}, id="a key outside a set"
            ),
        ],
    )
    def test_a_set_book_breaking_one_rule_is_refused(self, db, record_set, changed):
        db.add(self._set_book(record_set, **changed))
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            db.commit()

    def test_a_set_book_with_an_adder_is_refused(self, db, record_set, user):
        db.add(self._set_book(record_set, added_by_user_id=user.id))
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            db.commit()

    def test_a_trashed_book_keeps_its_key_from_a_second_book_of_the_set(self, db, record_set):
        db.add(self._set_book(record_set, deleted_at=datetime(2026, 12, 1)))
        db.commit()
        db.add(self._set_book(record_set))
        with pytest.raises(IntegrityError):
            db.commit()

    def test_deleting_a_set_that_still_holds_a_book_is_refused(self):
        """`RESTRICT`: a cascade would delete the set's Books, trash and all, with it.

        On a database the models build, since the suite's is the migrations'
        (`test_schema.py` holds the revision to the same).
        """
        fresh = create_engine("sqlite://")
        event.listen(fresh, "connect", lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"))
        Base.metadata.create_all(fresh)
        with Session(fresh) as session:
            record_set = RecordSet(name="Ebook Central")
            session.add(record_set)
            session.flush()
            session.add(self._set_book(record_set))
            session.commit()
            with pytest.raises(IntegrityError):
                session.execute(delete(RecordSet))
            session.rollback()
            assert session.query(Book).count() == 1
        fresh.dispose()

    def test_two_sets_may_hold_the_same_key(self, db, record_set):
        other = RecordSet(name="OverDrive")
        db.add_all([self._set_book(record_set), other])
        db.flush()
        db.add(self._set_book(other))
        db.commit()
        assert db.query(Book).count() == 2

    @pytest.mark.parametrize("door", ["sru", "oai"])
    def test_a_machine_door_is_refused_on_while_the_set_is_unpublished(self, db, door):
        db.add(RecordSet(name="Ebook Central", **{door: True}))
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            db.commit()

    def test_a_name_differing_only_in_case_is_refused(self, db, record_set):
        db.add(RecordSet(name="EBOOK CENTRAL"))
        with pytest.raises(IntegrityError):
            db.commit()


class TestCollection:
    """A collection is a label on the shelf. It groups books and it hides none."""

    def test_the_name_is_unique_case_insensitively(self, db):
        db.add(Collection(name="Ebooks"))
        db.commit()
        db.add(Collection(name="EBOOKS"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    def test_the_name_is_unique_outside_ascii_too(self, db):
        """Issue #77, as the test that failed before `name_folded` existed.

        The index used to be `lower(name)` evaluated by SQLite, which folds the
        26 ASCII letters and leaves every other letter alone, so this pair was
        two shelves while "Ebooks" and "EBOOKS" were one.
        """
        db.add(Collection(name="Ästhetik"))
        db.commit()
        db.add(Collection(name="ästhetik"))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    def test_the_fold_is_stored_beside_the_name(self, db):
        """The name is kept exactly as typed; the fold is what is compared."""
        shelf = Collection(name="Ästhetik")
        db.add(shelf)
        db.commit()

        assert shelf.name == "Ästhetik"
        assert shelf.name_folded == "ästhetik"

    def test_renaming_updates_the_fold(self, db):
        """Without this the validator can be deleted and every route test still
        passes: `create_collection` would keep working and `rename_collection`
        would leave a fold describing the name the shelf used to have."""
        shelf = Collection(name="Ebooks")
        db.add(shelf)
        db.commit()

        shelf.name = "Ästhetik"
        db.commit()

        assert shelf.name_folded == "ästhetik"

    def test_two_different_names_coexist(self, db):
        db.add_all([Collection(name="Ebooks"), Collection(name="Sold")])
        db.commit()
        assert db.query(Collection).count() == 2

    def test_a_book_starts_unfiled(self, db, book):
        assert book.collection_id is None

    def test_deleting_a_collection_unfiles_its_books_rather_than_deleting_them(self, db, book):
        """A shelf label is not the books on it. This is the ORM path, which is
        the one the handler takes; the test below is the database's own rule."""
        shelf = Collection(name="Ebooks")
        db.add(shelf)
        db.commit()
        book.collection_id = shelf.id
        db.commit()

        db.delete(shelf)
        db.commit()
        db.refresh(book)

        assert db.query(Book).count() == 1
        assert book.collection_id is None

    def test_deleting_a_book_leaves_the_collection(self, db, book):
        shelf = Collection(name="Ebooks")
        db.add(shelf)
        db.commit()
        book.collection_id = shelf.id
        db.commit()

        db.delete(book)
        db.commit()

        assert db.query(Collection).count() == 1

    def test_the_database_unfiles_them_even_without_the_orm(self, db, book):
        """`ON DELETE SET NULL`, exercised through Core so the ORM's own
        nulling of loaded children cannot be what passes the test. A restore
        and a hand-run statement both reach the table this way, and a row left
        pointing at a destroyed collection would be a dangling foreign key.

        This is also what makes `PRAGMA foreign_keys=ON` load bearing here: the
        rule is decorative without it.
        """
        shelf = Collection(name="Ebooks")
        db.add(shelf)
        db.commit()
        book.collection_id = shelf.id
        db.commit()
        shelf_id, book_id = shelf.id, book.id
        # Detached before the delete, so the assertion below reads the row back
        # from the database rather than an instance the ORM nulled in memory.
        db.expunge_all()

        db.execute(delete(Collection).where(Collection.id == shelf_id))
        db.commit()

        assert db.get(Book, book_id).collection_id is None

    def test_a_collection_is_not_a_privacy_boundary(self, db, user):
        """The one thing this feature must never become. `visible_to` is not
        given a collection to consult, so filing a book changes nothing about
        who may see it: this pins that the predicate ignores the column."""
        shelf = Collection(name="Ebooks")
        db.add(shelf)
        db.commit()
        db.add(Book(title="Filed", collection_id=shelf.id))
        db.commit()

        assert db.query(Book).filter(visible_to(user.id)).count() == 1


class TestAPatronsNamesAreStoredFolded:
    """`fold_patron_name`, and the two columns the validators keep in step with it."""

    @pytest.mark.parametrize(
        ("name", "folded"),
        [("Müller", "muller"), ("STRAßE", "strasse"), ("Ångström", "angstrom"), ("Søren", "søren")],
        ids=["umlaut", "sharp_s", "ring_and_umlaut", "no_decomposition"],
    )
    def test_case_and_accents_fold_away(self, name, folded):
        assert models.fold_patron_name(name) == folded

    def test_every_code_point_folds_to_a_fixed_point_within_the_columns_width(self):
        """Postgres refuses a fold longer than the column, so the growth is the column's bound.

        A code point the fold leaves alone (already folded for case, already
        decomposed, not a mark) is its own fold, so only the rest are folded.
        """
        moved = [
            character
            for character in map(chr, itertools.chain(range(0xD800), range(0xE000, 0x110000)))
            if character.casefold() != character
            or unicodedata.combining(character)
            or not unicodedata.is_normalized("NFKD", character)
        ]
        folds = [models.fold_patron_name(character) for character in moved]

        assert max(map(len, folds)) <= models.PATRON_NAME_KEY_MAX // models.PATRON_NAME_MAX
        assert [fold for fold in folds if models.fold_patron_name(fold) != fold] == []

    def test_each_write_of_a_name_refolds_its_column(self, db):
        patron = Patron(card_number="C1", surname="Müller", given_names="Zoë")
        db.add(patron)
        db.commit()
        patron.surname, patron.given_names = "Öztürk", None
        db.commit()

        assert (patron.surname_folded, patron.given_names_folded) == ("ozturk", None)

    def test_the_full_name_is_the_given_names_then_the_surname(self):
        named = Patron(card_number="C1", surname="Müller", given_names="Anna")
        mononym = Patron(card_number="C2", surname="Cher")

        assert (named.full_name, mononym.full_name) == ("Anna Müller", "Cher")


class TestARenamedTagStopsBeingASeededOne:
    """The rule the whole bilingual vocabulary rests on, at the ORM.

    A row keeps `key` only while it still carries the seeded name, so a
    household that renamed one is shown their word rather than the curated one.
    The migration applies it to a database being upgraded and
    `backup._repair_seeded_tags` to one being restored; this is the third
    writer, and it exists so that whoever adds a rename route does not have to
    know the rule.

    These run against the **seeded rows the fixture already holds** rather than
    against tags of their own: `uq_tags_key` is unique and the whole vocabulary
    is present, so an invented `Tag(key="fiction", ...)` collides with the real
    Fiction row rather than testing anything. The two insert-order tests delete
    the row first, which is the state `seed_tags()` finds after somebody deletes
    a tag by hand.
    """

    def test_renaming_clears_the_key(self, db):
        tag = db.query(Tag).filter(Tag.name == "Fiction").one()
        assert tag.key == "fiction"

        tag.name = "Stories"
        db.commit()

        assert tag.key is None

    def test_seeding_keeps_the_key_it_was_given(self, db):
        """The insert order this has to survive, measured rather than assumed.

        SQLAlchemy assigns constructor kwargs in the order given and
        `seed_tags()` writes `Tag(key=..., name=...)`, so the key is already
        set when the name is first assigned. A validator without its
        `self.name is not None` clause reads that as a rename and ships the
        whole vocabulary unkeyed.
        """
        db.query(Tag).filter(Tag.name == "Computing").delete()
        db.commit()

        tag = Tag(key="computing", name="Computing", category="genre", is_predefined=True)
        db.add(tag)
        db.commit()

        assert tag.key == "computing"

    def test_the_other_kwarg_order_keeps_it_too(self, db):
        db.query(Tag).filter(Tag.name == "Physics").delete()
        db.commit()

        tag = Tag(name="Physics", category="genre", key="physics", is_predefined=True)
        db.add(tag)
        db.commit()

        assert tag.key == "physics"

    def test_writing_the_same_name_again_is_not_a_rename(self, db):
        """A no-op write must not cost a tag its translation."""
        tag = db.query(Tag).filter(Tag.name == "Fantasy").one()

        tag.name = "Fantasy"
        db.commit()

        assert tag.key == "fantasy"

    def test_renaming_a_tag_the_library_invented_changes_nothing(self, db):
        tag = Tag(name="Holiday reads", category="custom")
        db.add(tag)
        db.commit()

        tag.name = "Beach reads"
        db.commit()

        assert tag.key is None
        assert tag.name == "Beach reads"


class TestTagAssociation:
    def test_a_book_can_carry_several_tags(self, db, book):
        tags = db.query(Tag).limit(2).all()
        book.tags.extend(tags)
        db.commit()
        assert len(book.tags) == 2

    def test_a_tag_can_be_on_several_books(self, db):
        tag = db.query(Tag).first()
        for title in ("One", "Two"):
            b = Book(title=title)
            b.tags.append(tag)
            db.add(b)
        db.commit()
        assert db.query(Book).filter(Book.tags.any(Tag.id == tag.id)).count() == 2

    def test_tag_names_are_unique(self, db):
        db.add(Tag(name="Fantasy", category="genre"))
        with pytest.raises(IntegrityError):
            db.commit()

    def test_deleting_a_book_clears_its_tag_links_not_the_tags(self, db, book):
        tag = db.query(Tag).first()
        book.tags.append(tag)
        db.commit()
        db.delete(book)
        db.commit()
        assert db.get(Tag, tag.id) is not None


class TestCascades:
    def test_deleting_a_book_deletes_its_notes(self, db, book, user):
        db.add(Note(book_id=book.id, user_id=user.id, content="note"))
        db.commit()
        db.delete(book)
        db.commit()
        assert db.query(Note).count() == 0

    def test_deleting_a_book_deletes_its_loans(self, db, book, user):
        db.add(Loan(book_id=book.id, loaned_to_user_id=user.id, loaned_by_user_id=user.id))
        db.commit()
        db.delete(book)
        db.commit()
        assert db.query(Loan).count() == 0

    def test_deleting_a_book_deletes_its_read_statuses(self, db, book, user):
        db.add(UserBook(user_id=user.id, book_id=book.id, status="read"))
        db.commit()
        db.delete(book)
        db.commit()
        assert db.query(UserBook).count() == 0


class TestRelationships:
    def test_a_book_knows_who_added_it(self, db, user):
        b = Book(title="Mine", added_by_user_id=user.id)
        db.add(b)
        db.commit()
        assert b.added_by is not None
        assert b.added_by.username == "reader"

    def test_a_loan_distinguishes_lender_from_borrower(self, db, book):
        lender = User(username="lender", password_hash="x")
        borrower = User(username="borrower", password_hash="x")
        db.add_all([lender, borrower])
        db.commit()
        loan = Loan(book_id=book.id, loaned_by_user_id=lender.id, loaned_to_user_id=borrower.id)
        db.add(loan)
        db.commit()
        assert loan.loaned_by.username == "lender"
        assert loan.loaned_to is not None
        assert loan.loaned_to.username == "borrower"

    def test_a_returned_loan_records_the_return_time(self, db, book, user):
        loan = Loan(book_id=book.id, loaned_to_user_id=user.id, loaned_by_user_id=user.id)
        db.add(loan)
        db.commit()
        assert loan.returned_at is None

    def test_user_book_status_defaults_to_unread(self, db, book, user):
        ub = UserBook(user_id=user.id, book_id=book.id)
        db.add(ub)
        db.commit()
        assert ub.status == "unread"

    def test_a_note_exposes_its_author(self, db, book, user):
        note = Note(book_id=book.id, user_id=user.id, content="hi")
        db.add(note)
        db.commit()
        assert note.author.username == "reader"


class TestTheBorrowerRule:
    """Exactly one of `loaned_to_user_id` and `loaned_to_name` is set.

    In the database rather than only in `LoanCreate`, because the schema guards
    one writer and a restore, an import or the next endpoint added does not go
    through it. Same reasoning as the open-loan index above it.
    """

    def test_a_member_borrower_is_accepted(self, db, book, user):
        db.add(Loan(book_id=book.id, loaned_to_user_id=user.id, loaned_by_user_id=user.id))
        db.commit()
        assert db.query(Loan).count() == 1

    def test_a_named_borrower_is_accepted(self, db, book, user):
        db.add(Loan(book_id=book.id, loaned_to_name="the neighbour", loaned_by_user_id=user.id))
        db.commit()
        assert db.query(Loan).one().loaned_to is None

    def test_naming_both_is_refused(self, db, book, user):
        db.add(
            Loan(
                book_id=book.id,
                loaned_to_user_id=user.id,
                loaned_to_name="the neighbour",
                loaned_by_user_id=user.id,
            )
        )
        with pytest.raises(IntegrityError):
            db.commit()

    def test_naming_neither_is_refused(self, db, book, user):
        db.add(Loan(book_id=book.id, loaned_by_user_id=user.id))
        with pytest.raises(IntegrityError):
            db.commit()

    def test_a_whitespace_name_is_refused_by_the_database(self, db, book, user):
        """`'   '` satisfies IS NOT NULL and identifies nobody, so the loan
        would be a book that is out with nobody to ask for it back.

        `LoanCreate` strips whitespace, and `LoanCreate` is exactly the writer
        this constraint exists because you cannot rely on: a restore and an
        import both write rows without it.
        """
        db.add(Loan(book_id=book.id, loaned_to_name="   ", loaned_by_user_id=user.id))
        with pytest.raises(IntegrityError):
            db.commit()

    def test_an_empty_name_is_refused_by_the_database(self, db, book, user):
        db.add(Loan(book_id=book.id, loaned_to_name="", loaned_by_user_id=user.id))
        with pytest.raises(IntegrityError):
            db.commit()

    def test_a_name_with_spaces_around_it_is_still_accepted(self, db, book, user):
        # Only all-whitespace is refused. Trimming is the schema's job.
        db.add(Loan(book_id=book.id, loaned_to_name=" Ada ", loaned_by_user_id=user.id))
        db.commit()
        assert db.query(Loan).count() == 1


class TestThreeKindsOfBorrower:
    """Exactly one of a member, a patron and a typed name, or none once erased.

    Every combination of the three, with and without `borrower_anonymised_at`,
    written through the ORM to the migrated table and asked of the predicate.
    Sixteen rows rather than the six the ticket names, because the rows nobody
    names are where `<>` chained over three columns would have passed: parity
    admits all three at once.
    """

    COMBINATIONS = [
        (member, patron, named, erased)
        for member in (False, True)
        for patron in (False, True)
        for named in (False, True)
        for erased in (False, True)
    ]

    @staticmethod
    def _expected(member: bool, patron: bool, named: bool, erased: bool) -> bool:
        return member + patron + named == (0 if erased else 1)

    @pytest.mark.parametrize(("member", "patron", "named", "erased"), COMBINATIONS)
    def test_the_database_and_the_predicate_agree_with_the_rule(
        self, db, book, user, member, patron, named, erased
    ):
        card = Patron(card_number="C1", surname="Pat Lee")
        db.add(card)
        db.commit()
        user_id = user.id if member else None
        patron_id = card.id if patron else None
        name = "the neighbour" if named else None
        db.add(
            Loan(
                book_id=book.id,
                loaned_by_user_id=user.id,
                loaned_to_user_id=user_id,
                loaned_to_patron_id=patron_id,
                loaned_to_name=name,
                borrower_anonymised_at=datetime(2026, 11, 20) if erased else None,
            )
        )
        try:
            db.commit()
            stored = True
        except IntegrityError:
            db.rollback()
            stored = False
        predicate = names_exactly_one_borrower(user_id, name, patron_id=patron_id, anonymised=erased)
        assert (stored, predicate) == (self._expected(member, patron, named, erased),) * 2


class TestAHarvestedRowHasOneSpelling:
    """`HARVESTED_IS_NOBODYS_AND_PUBLIC_SQL` and its Python reading agree on every
    row the three columns can make, against a table built from the constant
    through `sqlite3`, for `TestTheBorrowerRuleHasOneSpelling`'s reason."""

    def test_the_two_spellings_agree_on_every_row(self):
        connection = sqlite3.connect(":memory:")
        connection.execute(
            "CREATE TABLE probe (harvest_id INTEGER, added_by_user_id INTEGER, "
            f"is_private BOOLEAN NOT NULL, CHECK ({HARVESTED_IS_NOBODYS_AND_PUBLIC_SQL}))"
        )

        def accepted(row: tuple[int | None, int | None, bool]) -> bool:
            try:
                connection.execute("INSERT INTO probe VALUES (?, ?, ?)", row)
            except sqlite3.IntegrityError:
                return False
            connection.execute("DELETE FROM probe")
            return True

        rows = list(itertools.product((None, 1), (None, 5), (False, True)))
        verdicts = {row: accepted(row) for row in rows}

        assert [row for row in rows if verdicts[row] != harvested_is_nobodys_and_public(*row)] == []
        # Anti vacuity: the constraint refuses the three harvested rows with an
        # adder or private, and stores the rest.
        # A set, because sorting tuples that mix None and int raises TypeError.
        assert {row for row in rows if not verdicts[row]} == {
            (1, None, True),
            (1, 5, False),
            (1, 5, True),
        }


class TestTheBorrowerRuleHasOneSpelling:
    """The rule above, stated twice on purpose, and asked rather than read.

    `models.ONE_BORROWER_SQL` is the SQL and `models.names_exactly_one_borrower`
    is the Python. Everything else that used to state the rule now calls one of
    them: the CHECK constraint is built from the constant, `LoanCreate` applies
    the predicate, and the two documents point at both. What is left is the risk
    that the two spellings mean different things, which no amount of reading
    them side by side settles, because two careful readings are one instrument
    twice.

    So the database is **asked**: every pair below is written through the ORM,
    which applies no borrower rule of its own, and what the constraint did with
    it is compared against what the predicate says.

    **And the database that answers is the migrated one, not the declared one.**
    `main.init_db` runs `upgrade_to_head()` at import and the test session
    imports `main`, so `loans` is Alembic's table by the time
    `Base.metadata.create_all` runs and is skipped as already there. That is
    what makes this the strongest of the three arms rather than a restatement of
    the constraint: it asks what a database somebody actually migrated enforces.
    Measured, by mutating the constant and finding this class still green while
    a fresh in memory database built from the metadata accepted the row.
    `test_the_pairs_are_written_to_a_migrated_database` is what keeps that true.

    **A corpus somebody chose cannot exhibit a disagreement nobody thought of**,
    which is why the pairs below are not the whole of this class. They were all
    made of spaces once, and the two spellings parted on every whitespace
    character that is not one, and then on a name beginning with a NUL, with
    this class green through both. `test_the_two_spellings_agree_over_a_swept_alphabet`
    is the answer to that: an alphabet crossed with itself rather than a list of
    cases a person found interesting. The pairs stay because a named case fails
    with its own name in the report, where a sweep fails with a value.
    """

    #: Every shape a borrower pair can take, as `(is a member, the name)`.
    #:
    #: The whitespace rows are the ones worth having: `''` and `'   '` both
    #: satisfy `IS NOT NULL` and identify nobody, which is a book that is out
    #: with nobody to ask for it back.
    #:
    #: **The last four are whitespace that is not a space**, and they are here
    #: because a corpus made of spaces certified an agreement it could not see.
    #: SQLite's `trim()` strips the space character alone, so a tab is a name to
    #: the constraint; a predicate spelled `strip()` refuses one, and the two
    #: parted on every pair no case here contained. The three NUL rows are the
    #: same lesson one level down: `length()` counts to the first NUL, so
    #: `'\x00Ada'` is empty to SQLite and refused, and `'Ada\x00Ada'` is not.
    #: U+00A0 is in the list
    #: because `str.strip()` is a Unicode property where `trim()` is a
    #: character, so the difference is a category rather than three characters.
    PAIRS = [
        (False, None),
        (True, None),
        (False, "Ada"),
        (True, "Ada"),
        (False, ""),
        (False, "   "),
        (True, ""),
        (True, "   "),
        (False, " Ada "),
        (False, "\t"),
        (False, "\n"),
        (False, "\xa0"),
        (True, "\t"),
        (False, "\x00"),
        (False, "\x00Ada"),
        (False, "Ada\x00Ada"),
    ]

    @staticmethod
    def _database_accepts(db, book, user, member: bool, name: str | None) -> bool:
        """Whether the constraint lets this pair be stored.

        Through the ORM, which has no borrower rule of its own, so what answers
        is SQLite reading the constraint the migrations put on the table. See
        the class docstring for why that is not the same thing as the constant.

        **An accepted row is deleted again before returning**, and that is not
        tidiness: `uq_loans_one_open_per_book` refuses a second open loan of the
        same book, so a caller asking about several pairs in turn would read the
        second refusal onwards as the borrower rule. Measured, on the first run
        of the two tests below: two pairs the constraint accepts were reported
        as pairs it refuses.
        """
        loan = Loan(
            book_id=book.id,
            loaned_to_user_id=user.id if member else None,
            loaned_to_name=name,
            loaned_by_user_id=user.id,
        )
        db.add(loan)
        try:
            db.commit()
        # A NUL in the name is refused by Postgres's text type before the CHECK.
        except REFUSED_BY_THE_DATABASE:
            db.rollback()
            return False
        db.delete(loan)
        db.commit()
        return True

    @staticmethod
    def _askable(db, name: str | None) -> bool:
        """Whether the database can be asked about this name at all.

        Postgres text cannot hold a NUL, so what the CHECK makes of a name
        carrying one is SQLite's question; a request carrying one is refused
        on both, by `dependencies.refuse_a_nul`.
        """
        return db.bind.dialect.name == "sqlite" or "\x00" not in (name or "")

    @pytest.mark.parametrize(("member", "name"), PAIRS)
    def test_the_two_spellings_agree_on_every_pair(self, db, book, user, member, name):
        """One case per pair, so a disagreement names the pair that found it.

        A single case walking the table would pass with every arm but one
        deleted and would never say which pair it was watching.
        """
        if not self._askable(db, name):
            pytest.skip("Postgres text cannot hold a NUL")
        stored = self._database_accepts(db, book, user, member, name)
        predicate = names_exactly_one_borrower(user.id if member else None, name)
        assert stored == predicate

    def test_neither_spelling_is_stricter_than_the_other(self, db, book, user):
        """The same claim as a set, in both directions, and it is not a
        duplicate of the cases above.

        Those are nine independent assertions and this is one sentence about
        all of them: which pairs one accepts and the other refuses. A pair
        appearing on either side is the rule having grown a second meaning,
        which is the state this class was written in and had to be corrected
        out of, and the direction it appears on says which side moved.
        """
        askable = [(member, name) for member, name in self.PAIRS if self._askable(db, name)]
        stricter = [
            (member, name)
            for member, name in askable
            if names_exactly_one_borrower(user.id if member else None, name)
            and not self._database_accepts(db, book, user, member, name)
        ]
        laxer = [
            (member, name)
            for member, name in askable
            if self._database_accepts(db, book, user, member, name)
            and not names_exactly_one_borrower(user.id if member else None, name)
        ]
        assert (stricter, laxer) == ([], [])

    def test_neither_spelling_accepts_everything(self, db, book, user):
        """Anti vacuity. Both assertions above hold over a predicate that
        answers True to everything and a constraint that refuses everything,
        which is what a broken driver looks like."""
        accepted = [pair for pair in self.PAIRS if self._database_accepts(db, book, user, *pair)]
        allowed = [
            (member, name)
            for member, name in self.PAIRS
            if names_exactly_one_borrower(user.id if member else None, name)
        ]
        assert 0 < len(accepted) < len(self.PAIRS)
        assert 0 < len(allowed) < len(self.PAIRS)

    #: What the sweep below crosses with itself.
    #:
    #: One entry per behaviour known to make the two spellings part, with the
    #: reason: a space, because `trim()` strips it; the six other ASCII
    #: whitespace characters and two Unicode ones, because `str.strip()` strips
    #: those and `trim()` does not; a NUL, because `length()` stops there; and
    #: two ordinary names, because a corpus of nothing but edge cases cannot
    #: show a rule that refuses everything.
    #:
    #: **This is the enumeration that is left, and it is stated rather than
    #: claimed closed.** Crossing it to length three finds a defect built from
    #: characters that are in it, which is how both known ones were found and is
    #: strictly more than a list of pairs can do. A fourth SQLite behaviour over
    #: a character nobody has added here would be invisible, and the answer when
    #: one turns up is a row here rather than a case in `PAIRS`.
    ALPHABET = (
        "",
        " ",
        "\t",
        "\n",
        "\r",
        "\x0b",
        "\x0c",
        "\x00",
        "\xa0",
        "\u3000",
        "a",
        "Ada",
    )

    def test_the_two_spellings_agree_over_a_swept_alphabet(self):
        """Every name the alphabet builds up to three pieces long, both arms.

        **A sweep rather than a longer list of pairs**, because the two defects
        this class has been corrected out of were both characters nobody thought
        to write down: a tab, then a leading NUL. A third will be the same
        shape, and a list of cases is exactly the instrument that cannot find
        it.

        Against a table built from `ONE_BORROWER_SQL` through `sqlite3`
        directly, rather than through the ORM: this arm is about the constant
        and wants no foreign key, no open loan index and no fixture between the
        constraint and the answer. The pairs above are what exercise the real
        migrated table.
        """
        connection = sqlite3.connect(":memory:")
        connection.execute(
            "CREATE TABLE probe (loaned_to_user_id INTEGER, loaned_to_name TEXT, "
            f"loaned_to_patron_id INTEGER, borrower_anonymised_at TIMESTAMP, CHECK ({ONE_BORROWER_SQL}))"
        )

        def accepted(user_id: int | None, name: str | None) -> bool:
            # `sqlite3.IntegrityError` and not SQLAlchemy's: this probe is a raw
            # connection, so the ORM's exception can never be raised here and
            # catching it would say the opposite of what the docstring above is
            # at pains to say.
            try:
                connection.execute("INSERT INTO probe VALUES (?, ?, NULL, NULL)", (user_id, name))
            except sqlite3.IntegrityError:
                return False
            connection.execute("DELETE FROM probe")
            return True

        names: set[str | None] = {
            "".join(pieces)
            for length in range(4)
            for pieces in itertools.product(self.ALPHABET, repeat=length)
        }
        names.add(None)
        disagreements = [
            (user_id, name)
            for name in sorted(names, key=lambda value: (value is not None, value or ""))
            for user_id in (None, 5)
            if accepted(user_id, name) != names_exactly_one_borrower(user_id, name)
        ]
        assert not disagreements, (
            f"{len(disagreements)} of {len(names) * 2} pairs: the predicate and "
            f"the constraint answer differently. First few: {disagreements[:5]}"
        )
        # Anti vacuity, both halves. A constraint that refused everything and a
        # predicate that agreed would satisfy the line above, and so would a
        # sweep that built no name carrying the characters it exists for.
        assert any(accepted(None, name) for name in names if name is not None)
        assert any(not accepted(None, name) for name in names if name is not None)
        assert {"\x00", "\t", " ", "\xa0"} <= names

    def test_a_borrower_of_one_tab_is_stored_and_nothing_here_refuses_it(self, db, book, user):
        """The gap both spellings now agree on, pinned rather than left open.

        `trim()` strips the space character alone, so a name of one tab is a
        name to the constraint and the row is stored: a book that is out with
        nobody to ask for it back, which is what the trim clause was written to
        refuse. It is reachable only by a writer that does not go through
        `LoanCreate`, which strips on Python's rule, and those are the restore
        and the importer, which are exactly the writers the constraint exists
        for.

        **Not closed here**, and the reason is the shape of the fix rather than
        its size: SQL's whitespace is a list of characters and Python's is a
        Unicode property, so widening `trim()` to the four ASCII ones would
        close four holes and read as closing a category. It is filed with the
        measurement instead. This test is what stops it being rediscovered, and
        it fails if somebody widens the constraint, which is the point at which
        the record should be rewritten rather than kept.
        """
        assert self._database_accepts(db, book, user, False, "\t")
        assert names_exactly_one_borrower(None, "\t")

    def test_the_pairs_are_written_to_a_migrated_database(self, db):
        """Which of the two schemas the cases above are answered by.

        `create_all` takes `checkfirst`, so whichever of the two ran first owns
        the table and the other is silently a no op. A stamped
        `alembic_version` says the migrations ran, and therefore that the
        constraint under test is the one a real deployment carries. Were this to
        become `create_all`'s table, every case above would still pass and would
        quietly be comparing the declaration with itself.
        """
        stamped = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
        assert stamped, (
            "The schema these cases are written against was not built by the "
            "migrations, so the constraint they exercise is the one declared "
            "in models.py rather than the one a deployment has."
        )

    def test_the_constraint_is_built_from_the_constant(self):
        """Not a copy of it. Reading it off the table is what would notice the
        text being inlined again, which is the state this constant replaced."""
        table = Base.metadata.tables["loans"]
        checks = [
            constraint
            for constraint in table.constraints
            if isinstance(constraint, CheckConstraint) and constraint.name == "ck_loans_one_borrower"
        ]
        assert [str(check.sqltext) for check in checks] == [ONE_BORROWER_SQL]

    @pytest.mark.sqlite_only(reason="reads the DDL SQLite keeps in sqlite_master")
    def test_the_migrated_database_carries_the_constant(self, db):
        """The fourth statement, which cannot call the constant.

        A revision records what was applied on a day, so one that imported a
        constant would change meaning whenever the constant did, and a database
        migrated last year would stop being the same database as one migrated
        tonight. It keeps its own copy for that reason, and the comment beside
        that copy used to assert it was identical to `models.py` with nothing
        behind the claim.

        **What is compared is the constraint the database carries, not the
        revision's source.** Comparing sources forbids the drift the copy exists
        to allow: the first change to the rule would go red, and the ways out
        would be editing a historical revision or deleting this test. The
        effective schema is what has to agree with the constant, and a later
        revision that drops and recreates the constraint is read here without an
        edit.

        Whitespace collapsed, because the DDL SQLite stores keeps the line
        breaks the constraint was written with.
        """
        wanted = " ".join(ONE_BORROWER_SQL.split())
        stored = db.execute(text("SELECT sql FROM sqlite_master WHERE name = 'loans'")).scalar()
        collapsed = " ".join((stored or "").split())
        assert "ck_loans_one_borrower" in collapsed, collapsed
        assert wanted in collapsed, (
            "The constraint this database enforces is not `ONE_BORROWER_SQL`. "
            "The constant and whatever the migrations built have parted, so "
            f"the predicate is checked against a rule nobody stated:\n{collapsed}"
        )


class TestCoversAreStoredOverHttps:
    """Google Books serves its thumbnails over http, which is mixed content on
    an https page: blocked by the browser whatever the CSP says. Six paths
    write this column, so the upgrade lives on the column itself.
    """

    def test_an_http_cover_is_upgraded_on_the_way_in(self, db):
        db.add(Book(title="Dune", cover_url="http://books.google.com/c.jpg"))
        db.commit()
        assert db.query(Book).one().cover_url == "https://books.google.com/c.jpg"

    def test_an_update_is_upgraded_too(self, db, book):
        book.cover_url = "http://books.google.com/c.jpg"
        db.commit()
        assert book.cover_url.startswith("https://")

    def test_an_uppercase_scheme_is_upgraded_too(self, db, book):
        """A scheme is case-insensitive, and the one-shot data migration
        matches with SQLite's LIKE, which is too. A case-sensitive test here
        would leave the two disagreeing about the same row."""
        book.cover_url = "HTTP://books.google.com/c.jpg"
        db.commit()
        assert book.cover_url == "https://books.google.com/c.jpg"

    def test_a_locally_uploaded_cover_is_untouched(self, db, book):
        book.cover_url = "/covers/1.jpg"
        db.commit()
        assert book.cover_url == "/covers/1.jpg"

    def test_no_cover_stays_no_cover(self, db, book):
        book.cover_url = None
        db.commit()
        assert book.cover_url is None

    def test_a_url_no_image_tag_should_load_is_dropped(self, db, book, caplog):
        """The backstop for writers with no schema in front of them: an
        import, a restore. `BookCreate` answers a caller with a 422 instead."""
        with caplog.at_level("WARNING"):
            book.cover_url = "javascript:alert(1)"
            db.commit()

        assert book.cover_url is None
        assert "not renderable" in caplog.text

    def test_a_scheme_relative_url_is_dropped(self, db, book):
        book.cover_url = "//evil.invalid/x.jpg"
        db.commit()
        assert book.cover_url is None


class TestTheAuthorityIdentifierConstraints:
    """Attempted at the database, which is the point.

    `Authorship` refuses a retype and never writes a bad scheme, so every check
    here is an evasion of that module: a restore, a hand edit, or a future
    writer that forgets. A constraint nobody has tried to get past is a comment.

    **Each assertion names the constraint that fired**, not merely that an
    `IntegrityError` was raised. A test that accepts any refusal passes when a
    foreign key or a `NOT NULL` fires instead, which is the difference between
    knowing a mutation was noticed and knowing what noticed it.
    """

    @staticmethod
    def _row(db, **overrides: Any) -> AuthorIdentifier:
        row = AuthorIdentifier(
            **{
                "author_key": "kane sean p",
                "scheme": AuthorityScheme.GND,
                "identifier": "1042243212",
                "provenance": AuthorityProvenance.CATALOGUE,
                "asserted_by": AuthoritySupplier.CATALOGUE,
            }
            | overrides
        )
        db.add(row)
        return row

    def test_a_subject_heading_scheme_is_refused_as_a_persons_identifier(self, db):
        """`ddc` is a `ClassificationScheme` member and will never be an
        `AuthorityScheme` one.

        **This test has now gone vacuous twice, and the third choice is meant to
        end that.** The value was `viaf` until `viaf` became a member on
        2026-08-28, then `blbnb` until `blbnb` became one later the same day.
        Both times it kept passing right up to the commit that made its subject
        legal and then failed loudly, which is the good outcome and an expensive
        way to learn the lesson: **a refusal test whose subject is a plausible
        future member is a countdown, not a guard.**

        `ddc` is neither. It is a Dewey number, and both enums' docstrings say
        why one column may never hold both: `4203576-4` is what a book is about
        and `118181505` is who wrote it, and a store that accepted the first
        here would make a heading and an author the same kind of row. That is a
        design decision rather than a fact about today's supply, so this cannot
        go vacuous without somebody reversing it.
        """
        self._row(db, scheme="ddc")
        with pytest.raises(IntegrityError) as refusal:
            db.commit()

        assert "ck_author_identifiers_scheme" in str(refusal.value)

    def test_every_scheme_the_enum_offers_is_accepted(self, db):
        """The other direction, and the one a widened enum breaks.

        **This runs against the migrations' schema**, like every other test
        taking the `db` fixture, for the reason `tests/conftest.py::_schema_once`
        gives. Measured 2026-08-28: with `'isni'` removed from
        `d5e1b93a7c62._SCHEMES_AFTER`, this test failed alongside the schema one.

        It inherits that schema rather than building it, though, so the guard
        that separates the enum from the migration **by construction** is
        `tests/test_schema.py::TestTheAuthorityIdentifierConstraintsOnAMigratedDatabase
        ::test_every_scheme_the_enum_offers_is_storable`, which rebuilds through
        `upgrade_to_head` itself. This one is here so the refusal above cannot
        be read as "no scheme but GND is storable", which is what it used to
        mean.
        """
        for scheme in AuthorityScheme:
            self._row(db, author_key=f"{scheme.value} person", scheme=scheme)
        db.commit()

        assert db.query(AuthorIdentifier).count() == len(AuthorityScheme)

    def test_the_two_scheme_enums_overlap_on_gnd_and_on_nothing_else(self):
        """What the refusal above now rests on, asserted rather than assumed.

        That test needs a value the closed set will never accept, and it has
        twice picked one that was accepted within the day. `ddc` is safe because
        a shelf notation is not a person, and this is the property that says so.

        **The first version of this asserted the two enums share nothing, and
        the suite refused it**, which is the reason it is worth having. They
        share `gnd`, deliberately: the Gemeinsame Normdatei is one file covering
        both subjects and people, the DNB writes both in the same MARC `$0`, and
        `4203576-4` and `118181505` are both GND numbers. What the two enums
        keep apart is the **column**, not the spelling.

        So the invariant is an exact overlap rather than an empty one, and it
        catches three things: a `ClassificationScheme` value arriving as a
        person's scheme, a person's scheme arriving as a subject one, and `gnd`
        being dropped from either side, which would leave the pair describing a
        split that no longer exists.
        """
        shared = {member.value for member in AuthorityScheme} & {
            member.value for member in ClassificationScheme
        }

        assert shared == {"gnd"}

    def test_a_provenance_that_is_neither_is_refused(self, db):
        # A member supplier, so `ck_author_identifiers_supplier` holds and
        # the provenance CHECK is the only one this row breaks.
        self._row(db, provenance="robot", asserted_by=AuthoritySupplier.MEMBER)
        with pytest.raises(IntegrityError) as refusal:
            db.commit()

        assert "ck_author_identifiers_provenance" in str(refusal.value)

    def test_a_machine_assertion_may_not_name_a_person(self, db, user):
        """`ck_author_identifiers_asserter`. A row that says a catalogue said so
        while naming somebody is the shape an audit cannot read."""
        self._row(db, provenance=AuthorityProvenance.CATALOGUE, created_by_user_id=user.id)
        with pytest.raises(IntegrityError) as refusal:
            db.commit()

        assert "ck_author_identifiers_asserter" in str(refusal.value)

    def test_a_member_assertion_with_no_person_is_allowed(self, db):
        """The other direction is deliberately open, so a row whose author is
        gone still reads `member` rather than becoming a machine's."""
        self._row(
            db,
            provenance=AuthorityProvenance.MEMBER,
            created_by_user_id=None,
            asserted_by=AuthoritySupplier.MEMBER,
        )
        db.commit()

        assert db.query(AuthorIdentifier).count() == 1

    def test_an_empty_identifier_is_refused(self, db):
        self._row(db, identifier="")
        with pytest.raises(IntegrityError) as refusal:
            db.commit()

        assert "ck_author_identifiers_bounds" in str(refusal.value)

    @pytest.mark.sqlite_only(reason="asserts the CHECK refusing what Postgres's column type refuses first")
    def test_an_identifier_past_the_bound_is_refused(self, db):
        """A stored denial of service bound: a catalogue response has no size
        cap anywhere in `metadata.py`."""
        self._row(db, identifier="9" * (AUTHORITY_IDENTIFIER_MAX + 1))
        with pytest.raises(IntegrityError) as refusal:
            db.commit()

        assert "ck_author_identifiers_bounds" in str(refusal.value)

    def test_one_spelling_may_not_carry_two_values_under_one_scheme(self, db):
        """What makes "refuse a retype" enforceable below the application: a
        differing assertion has no second row to land in."""
        self._row(db)
        db.commit()

        self._row(db, identifier="9999")
        with pytest.raises(IntegrityError) as refusal:
            db.commit()

        assert duplicated_key(refusal.value) == ("author_identifiers.author_key", "author_identifiers.scheme")

    def test_two_spellings_may_share_one_identifier(self, db):
        """Not unique on the identifier, because that is exactly the case a
        merge is usually made from."""
        self._row(db)
        db.commit()
        self._row(db, author_key="kane s")
        db.commit()

        assert db.query(AuthorIdentifier).count() == 2


class TestTheShelfKeyFitsItsColumn:
    """`CLASSIFICATION_SORT_KEY_MAX` is wider than the number column, and a
    bound that was not would be a column too narrow for its own values.

    SQLite does not enforce a `VARCHAR` length, so nothing truncates here today
    and nothing would go red on the engine this ships on. That is exactly why
    this is measured rather than left to the schema: the failure would arrive on
    a database that does enforce it, with a key silently cut short and a book
    filed under a class it does not belong to.
    """

    @staticmethod
    def _worst_number() -> str:
        """The longest admissible number whose key is longest.

        `filing.MAX_KEY_GROWTH` is reached by the shortest class prefix the rule
        matches, one letter and one digit, since everything after it is carried
        through verbatim. Padding that out to `CLASSIFICATION_NUMBER_MAX` is the
        longest key the column can be asked to hold.
        """
        return "Q1" + "x" * (CLASSIFICATION_NUMBER_MAX - 2)

    def test_the_widest_key_the_number_column_can_produce_still_fits(self):
        widest = max(len(rule.sort_key(self._worst_number())) for rule in filing.FILING_RULES.values())

        assert widest == CLASSIFICATION_SORT_KEY_MAX

    def test_the_column_is_declared_that_wide(self):
        """So the constant and the column cannot drift apart."""
        column = Base.metadata.tables["classifications"].c.sort_key

        assert isinstance(column.type, String)
        assert column.type.length == CLASSIFICATION_SORT_KEY_MAX

    def test_it_is_wider_than_the_number_it_files(self):
        """The sentence the constant exists for: a key is longer than its
        number, so reusing `CLASSIFICATION_NUMBER_MAX` here would be too
        narrow."""
        assert CLASSIFICATION_SORT_KEY_MAX > CLASSIFICATION_NUMBER_MAX


class TestAnOpdsServerNeverBorrowsACatalogueLogin:
    """`catalogue_credentials.source` holds two key spaces at once: a
    `CatalogueSource` value for a roster row, and an `OpdsServer.credential_key`
    for a household's own machine. If the two could collide, adding a server
    could hand it a catalogue's stored login and send it there.
    """

    def test_no_catalogue_source_is_spelled_with_the_opds_prefix(self):
        assert not [source for source in CatalogueSource if source.value.startswith(OPDS_CREDENTIAL_PREFIX)]

    def test_a_generated_key_carries_the_prefix_and_is_a_safe_source(self):
        """Safe in `credentials.is_safe_source`'s sense, because this value
        becomes `catalogue_credentials.source`, which travels into a URL path."""
        key = new_opds_credential_key()

        assert key.startswith(OPDS_CREDENTIAL_PREFIX)
        assert credentials.is_safe_source(key)

    def test_two_keys_generated_in_a_row_differ(self):
        """Random rather than derived from the row id: SQLite reuses
        `max(rowid) + 1` after a delete, so a derived key would hand a new
        server the login of the one that used to have that id."""
        assert new_opds_credential_key() != new_opds_credential_key()

    def test_the_credential_key_column_refuses_what_is_not_a_source(self, db):
        """`ck_opds_servers_credential_key`, which is
        `ck_catalogue_credentials_source`'s rule over this column's name."""
        with pytest.raises(IntegrityError):
            db.execute(
                text(
                    "INSERT INTO opds_servers (name, base_url, credential_key) "
                    "VALUES ('x', 'http://h/opds', 'opds-../../books/5?')"
                )
            )

    @pytest.mark.parametrize("value", [source.value for source in CatalogueSource])
    def test_the_column_refuses_a_roster_catalogues_key(self, db, value):
        """**The guard above is on the enum and this one is on the column, and
        only the second covers the writer that matters.**

        `backup.restore` re-inserts this table through Core with no validating
        arm, so an archive decides this value. A row naming `bne` beside an
        address of its own makes `credentials.for_request` bind the library's
        sealed BNE login to that address and `header_for` send it: the plaintext
        reaching a host the archive chose, from an archive carrying no key.
        Parametrised over the whole roster rather than one member, so a source
        added later is covered without an arm being remembered.
        """
        with pytest.raises(IntegrityError):
            db.execute(
                text(
                    "INSERT INTO opds_servers (name, base_url, credential_key) "
                    "VALUES ('x', 'http://attacker.example/opds', :key)"
                ),
                {"key": value},
            )

    def test_the_column_admits_the_key_this_application_generates(self, db):
        """The control: a refusal that refused everything would pass the row
        above while making the feature impossible."""
        db.execute(
            text(
                "INSERT INTO opds_servers (name, base_url, credential_key) "
                "VALUES ('x', 'http://library.invalid/opds', :key)"
            ),
            {"key": new_opds_credential_key()},
        )

    @pytest.mark.sqlite_only(reason="builds a NUL with SQLite's char(0), and Postgres text cannot hold one")
    def test_the_credential_key_column_refuses_a_path_hidden_behind_a_nul(self, db):
        """SQLite's `length` and `GLOB` stop at the first NUL, so the clause
        that catches this is `instr(credential_key, char(0)) = 0` and nothing
        else in the constraint sees past it."""
        with pytest.raises(IntegrityError):
            db.execute(
                text(
                    "INSERT INTO opds_servers (name, base_url, credential_key) "
                    "VALUES ('x', 'http://h/opds', 'opds-1' || char(0) || '../../books/5?')"
                )
            )

    @pytest.mark.parametrize("address", ["file:///etc/passwd", "gopher://h/opds", "http://", ""])
    def test_the_address_column_refuses_a_scheme_no_sync_would_fetch(self, db, address):
        """The last line for a write that never came through the route, which is
        what a restore is."""
        with pytest.raises(IntegrityError):
            db.execute(
                text(
                    "INSERT INTO opds_servers (name, base_url, credential_key) VALUES ('x', :url, 'opds-abc')"
                ),
                {"url": address},
            )

    def test_the_name_column_refuses_an_empty_name(self, db):
        with pytest.raises(IntegrityError):
            db.execute(
                text(
                    "INSERT INTO opds_servers (name, base_url, credential_key) "
                    "VALUES ('', 'http://h/opds', 'opds-abc')"
                )
            )


class TestNoteVisibility:
    """`note_visible_to()` as SQL, against rows rather than by reading it."""

    def test_a_shared_note_is_visible_to_a_member_who_did_not_write_it(self, db, user, book):
        author = User(username="author", password_hash="x")
        db.add(author)
        db.flush()
        db.add(Note(book_id=book.id, user_id=author.id, content="shared"))
        db.commit()

        seen = db.query(Note).filter(note_visible_to(user.id)).all()
        assert [note.content for note in seen] == ["shared"]

    def test_a_private_note_is_visible_only_to_its_author(self, db, user, book):
        author = User(username="author", password_hash="x")
        db.add(author)
        db.flush()
        db.add(Note(book_id=book.id, user_id=author.id, content="mine", is_private=True))
        db.commit()

        assert db.query(Note).filter(note_visible_to(user.id)).all() == []
        assert [n.content for n in db.query(Note).filter(note_visible_to(author.id))] == ["mine"]

    def test_a_note_written_through_the_orm_is_shared_by_default(self, db, user, book):
        """The default is what keeps every stored note meaning what it meant:
        a note has always been readable by whoever can see its book."""
        db.add(Note(book_id=book.id, user_id=user.id, content="typed"))
        db.commit()
        assert db.query(Note).one().is_private is False


#: Local names that mean `models.Note`, per module, so a `from models import
#: Note as N` cannot walk out of the rule. The same evasion `test_shelf.py`
#: measured on `visible_to as _v`.
def _note_aliases(tree: ast.AST, model: str = "Note") -> set[str]:
    names = {model}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "models":
            for alias in node.names:
                if alias.name == model and alias.asname:
                    names.add(alias.asname)
    return names


def _own_body(function: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.AST]:
    """Every node inside `function` except its own annotations and anything
    inside a nested function.

    Without the nesting subtraction a helper defined inside a narrowed function
    would lend it its predicate, and a narrowed function defined inside an
    unnarrowed one would lend it back.

    **The annotations come out for a sharper reason.** The population rule below
    asks whether the body names `Note`, and a function's own `-> list[Note]` is
    an `ast.Name` under the same node: leave it in and every function in the
    population satisfies the rule by its own signature, which is a guard that
    has stopped asking anything.

    **Every argument, through `ast.walk` rather than `args.args`.** An
    `ast.arguments` node holds annotations in five buckets, and naming one of
    them made the verdict depend on how an argument was spelled: measured in
    process on one pass-through function, `note: Note` came out of the
    population and `*, note: Note`, `note: Note, /`, `*notes: Note` and
    `**kw: Note` each stayed in it. The direction was a false offender rather
    than a silent pass, so nothing got through, and it is still the enumerating
    shape this rule dropped once already.
    """
    nested = {
        inner
        for node in ast.iter_child_nodes(function)
        for inner in ast.walk(node)
        if isinstance(inner, ast.FunctionDef | ast.AsyncFunctionDef)
    }
    skip = {node for outer in nested for node in ast.walk(outer)}
    annotations = [node.annotation for node in ast.walk(function.args) if isinstance(node, ast.arg)]
    for annotation in [function.returns, *annotations]:
        if annotation is not None:
            skip |= set(ast.walk(annotation))
    return [node for node in ast.walk(function) if node not in skip and node is not function]


def _reads_and_returns_a_note(function: ast.FunctionDef | ast.AsyncFunctionDef, aliases: set[str]) -> bool:
    """Whether this function **reaches for** an existing note and **returns**
    one.

    Two conditions, and the pair is what makes the rule structural instead of a
    list of call sites. `folding.py` reads `Note` and returns nothing, because
    moving every note off a merged book is not a read for a viewer; it
    is out by its own signature rather than by being named here, and a version
    of it that started returning what it moves would walk in on the same day.

    **Reaching is "names `Note` other than to construct one", not a list of
    accessors.** The first draft asked for `query` or `select` by name, which is
    the enumerating shape this repository keeps paying for: `db.get(Note, id)`
    is the idiom used at nine live call sites under `backend/` and is exactly
    `_note_for_reading_back`'s shape, and it satisfied neither name. A function
    that never enters the population cannot move the population assertion
    either, so that hole was invisible from both arms. Constructing is excluded
    because `add_note` writes a `Note` and hands the read-back to a helper that
    is itself in the population; counting the constructor would put a function
    with no read in it and say nothing about the read.
    """
    annotation = function.returns
    if annotation is None:
        return False
    if not any(isinstance(node, ast.Name) and node.id in aliases for node in ast.walk(annotation)):
        return False
    body = _own_body(function)
    constructed = {
        node.func for node in body if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    return any(isinstance(node, ast.Name) and node.id in aliases and node not in constructed for node in body)


def _narrows_to_its_reader(
    function: ast.FunctionDef | ast.AsyncFunctionDef,
    aliases: set[str],
    predicate: str = "note_visible_to",
) -> bool:
    """Whether `note_visible_to` appears in this function's own body.

    **One accepted spelling, and the second one was cut rather than tightened.**
    The first draft also accepted a `Note.user_id` anywhere in the body, on the
    argument that restricting to the caller's own rows is equivalent. It does
    not check what the column is compared against, or that it is compared at
    all: `order_by(Note.user_id)` and `filter(Note.user_id != -1)` both read as
    narrowed. Both critic seats found that independently, and the arm was dead
    on arrival, since all three members of the population narrow with the
    predicate. A rule with one spelling is also the reason the predicate has one
    home: a second accepted way to say it is a second place for it to be said
    wrongly.
    """
    return any(isinstance(node, ast.Name) and node.id == predicate for node in _own_body(function))


class TestAHighlightReadIsNarrowedToItsReader:
    """The note rule below, asked of `Highlight` and `highlight_visible_to`.

    The same shape and the same blind spots, which that class lists; its
    sensitivity arms exercise the helpers both share. What is asked here is
    the one fact a highlight is private by: every function handing highlights
    back says who is reading.
    """

    @staticmethod
    def _population() -> dict[str, bool]:
        found = {}
        for name, source in application_sources().items():
            tree = ast.parse(source)
            aliases = _note_aliases(tree, "Highlight")
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and _reads_and_returns_a_note(
                    node, aliases
                ):
                    found[f"{name}:{node.name}"] = _narrows_to_its_reader(
                        node, aliases, "highlight_visible_to"
                    )
        return found

    def test_every_function_returning_a_highlight_narrows_it(self):
        offenders = sorted(name for name, narrowed in self._population().items() if not narrowed)
        assert offenders == [], (
            "These read highlights and return them without saying who is "
            f"reading, so a private highlight reaches whoever asked: {offenders}"
        )

    def test_the_population_is_not_empty(self):
        assert sorted(self._population()) == [
            "routers/books.py:_highlight_for_sharing",
            "routers/books.py:get_highlights",
        ]

    def test_a_highlight_query_that_forgot_the_predicate_is_reported(self):
        source = (
            "from models import Highlight\n"
            "def get_highlights(db) -> list[Highlight]:\n"
            "    return db.query(Highlight).filter(Highlight.book_id == 1).all()\n"
        )
        tree = ast.parse(source)
        aliases = _note_aliases(tree, "Highlight")
        function = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef))
        assert _reads_and_returns_a_note(function, aliases)
        assert not _narrows_to_its_reader(function, aliases, "highlight_visible_to")


class TestANoteReadIsNarrowedToItsReader:
    """House rule: a function that reads notes out of the database and hands
    them back must say which member is reading.

    **The population is stated as a shape, not as a list of names**: every
    function under `backend/` whose return annotation mentions `Note` and whose
    body names `Note` other than to construct one. That is what a rule about a
    per-row visibility can afford here and a per-**book** one could not:
    `visible_to` is applied by twenty-odd listings and needed `Shelf` to be a
    seam, and this predicate has three call sites in one router.
    `test_the_population_is_not_empty` asserts those three by name, so the
    figure in this sentence is recomputed by a test rather than copied.

    **What it does not see, listed rather than left to be found:**

    * a function returning `Any`, a `dict`, or a Pydantic model built out of
      notes, since the annotation is what puts it in the population;
    * a query built in one function and returned by another whose own
      annotation names nothing, which is the laundering path
      `test_shelf.py` closes for books with a second pass over `.join`;
    * `book.notes`, the relationship, which names no `Note` at all. Measured
      over the tree on 2026-09-10: no module under `backend/` outside the tests
      traverses it, so the rule's corpus is the whole of the live population
      today and this is a hole in what it would catch tomorrow rather than one
      it is standing over now;
    * `backup.py`, which reads every row of every table through a loop
      variable and names no model at a query at all. It is unfiltered on
      purpose and admin only for that reason, which is the same exemption
      `shelf.py`'s docstring already argues for books.
    """

    def test_every_function_returning_a_note_narrows_it(self):
        offenders = []
        for name, source in application_sources().items():
            tree = ast.parse(source)
            aliases = _note_aliases(tree)
            for node in ast.walk(tree):
                if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                    continue
                if not _reads_and_returns_a_note(node, aliases):
                    continue
                if not _narrows_to_its_reader(node, aliases):
                    offenders.append(f"{name}:{node.lineno}:{node.name}")
        assert sorted(offenders) == [], (
            "These functions read notes out of the database and return them "
            "without saying who is reading, so a private note reaches whoever "
            f"asked: {sorted(offenders)}"
        )

    def test_the_population_is_not_empty(self):
        """A rule over a corpus it cannot find passes forever.

        This is the arm that would have caught the guard being pointed at a
        tree where the predicate had been renamed, the router split, or the
        walk's exclusion widened until it reached nothing.
        """
        found = []
        for name, source in application_sources().items():
            tree = ast.parse(source)
            aliases = _note_aliases(tree)
            found += [
                f"{name}:{node.name}"
                for node in ast.walk(tree)
                if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
                and _reads_and_returns_a_note(node, aliases)
            ]
        assert sorted(found) == [
            "routers/books.py:_note_for_edit",
            "routers/books.py:_note_for_reading_back",
            "routers/books.py:get_notes",
        ], sorted(found)

    def test_the_predicate_is_defined_where_this_rule_says_it_is(self):
        """The rule above is a name check, so the name is worth proving real: a
        typo in it would pass over a tree that had dropped the predicate."""
        assert "def note_visible_to(" in (BACKEND / "models.py").read_text()

    def test_a_query_that_forgot_the_predicate_is_reported(self):
        """The rule's own sensitivity check, on source this file owns rather
        than on the tree, so it keeps reporting after the tree is fixed."""
        source = (
            "from models import Note\n"
            "def get_notes(db) -> list[Note]:\n"
            "    return db.query(Note).filter(Note.book_id == 1).all()\n"
        )
        tree = ast.parse(source)
        aliases = _note_aliases(tree)
        function = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef))
        assert _reads_and_returns_a_note(function, aliases)
        assert not _narrows_to_its_reader(function, aliases)

    def test_a_renamed_import_does_not_walk_out_of_the_rule(self):
        source = (
            "from models import Note as N\n"
            "def get_notes(db) -> list[N]:\n"
            "    return db.query(N).filter(N.book_id == 1).all()\n"
        )
        tree = ast.parse(source)
        function = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef))
        assert _reads_and_returns_a_note(function, _note_aliases(tree))

    def test_a_function_that_moves_notes_without_returning_them_is_not_in_it(self):
        """A merge transfer's shape. It reassigns every note on a merged
        book whatever its author, which is right, and it hands none back."""
        source = (
            "from models import Note\n"
            "def _repoint(db, losers) -> None:\n"
            "    for note in db.query(Note).filter(Note.book_id.in_(losers)).all():\n"
            "        note.book_id = 1\n"
        )
        tree = ast.parse(source)
        function = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef))
        assert not _reads_and_returns_a_note(function, _note_aliases(tree))

    def test_a_primary_key_fetch_is_in_the_population(self):
        """`db.get(Note, id)`, which the first draft of the population rule
        could not see. It is the repository's own idiom for a fetch by id and
        it is the shape of the function that reads a note back after a write."""
        source = (
            "from models import Note\n"
            "def read_back(db, note_id) -> Note | None:\n"
            "    return db.get(Note, note_id)\n"
        )
        tree = ast.parse(source)
        function = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef))
        assert _reads_and_returns_a_note(function, _note_aliases(tree))
        assert not _narrows_to_its_reader(function, _note_aliases(tree))

    def test_constructing_a_note_is_not_reaching_for_one(self):
        """`add_note`'s shape. It writes a row and hands the read back to a
        helper that is in the population itself, so counting the constructor
        would put a function with no read into the rule and say nothing about
        the read that follows."""
        source = (
            "from models import Note\n"
            "def add(db, book_id) -> Note | None:\n"
            "    note = Note(book_id=book_id, content='x')\n"
            "    db.add(note)\n"
            "    return read_back(db, note.id)\n"
        )
        tree = ast.parse(source)
        function = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef))
        assert not _reads_and_returns_a_note(function, _note_aliases(tree))

    def test_a_bare_mention_of_the_author_column_is_not_a_narrowing(self):
        """What both critic seats found in the first draft, kept as an arm
        rather than as a paragraph. `Note.user_id` appearing somewhere in a body
        says nothing about what it is compared against, or whether it is
        compared at all."""
        source = (
            "from models import Note\n"
            "def get_notes(db, book_id) -> list[Note]:\n"
            "    return db.query(Note).filter(Note.user_id != -1)"
            ".order_by(Note.user_id).all()\n"
        )
        tree = ast.parse(source)
        function = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef))
        assert _reads_and_returns_a_note(function, _note_aliases(tree))
        assert not _narrows_to_its_reader(function, _note_aliases(tree))

    def test_an_annotation_alone_does_not_satisfy_the_population_rule(self):
        """What `_own_body` dropping the annotations buys. A function whose only
        `Note` is its own return type reaches for nothing."""
        source = "from models import Note\ndef nothing(db) -> list[Note]:\n    return []\n"
        tree = ast.parse(source)
        function = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef))
        assert not _reads_and_returns_a_note(function, _note_aliases(tree))

    @pytest.mark.parametrize(
        "signature",
        [
            "note: Note",
            "*, note: Note",
            "note: Note, /",
            "*notes: Note",
            "**kw: Note",
        ],
    )
    def test_an_argument_annotation_is_not_a_body_mention_however_it_is_spelled(self, signature):
        """An `ast.arguments` node holds annotations in five buckets, and a rule
        naming one of them decides the same function differently depending on
        how its arguments were written. Nothing in this class read an argument
        at all until this arm."""
        source = f"from models import Note\ndef pass_through({signature}) -> Note:\n    return note\n"
        tree = ast.parse(source)
        function = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef))
        assert not _reads_and_returns_a_note(function, _note_aliases(tree))

    def test_a_nested_helper_does_not_lend_its_predicate_to_its_parent(self):
        """What `_own_body` buys. Without it the inner function's call counts
        for the outer one, which is how a rule like this goes quiet."""
        source = (
            "from models import Note\n"
            "from models import note_visible_to\n"
            "def outer(db, viewer) -> list[Note]:\n"
            "    def inner():\n"
            "        return note_visible_to(viewer)\n"
            "    return db.query(Note).all()\n"
        )
        tree = ast.parse(source)
        outer = next(
            node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "outer"
        )
        assert _reads_and_returns_a_note(outer, _note_aliases(tree))
        assert not _narrows_to_its_reader(outer, _note_aliases(tree))


class TestThePathBoundIsDerivedFromTheFilesystem:
    """`DIGITAL_REFERENCE_PATH_MAX` and `DIGITAL_REFERENCE_MAX_SIZE`, recomputed.

    **Both are derivations rather than choices**, and a test that restated
    either number would be the same number stored twice with nothing checking
    it. Each one below is recomputed from its own source: the first from this
    host's own `pathconf`, the second from the arithmetic that makes a
    JavaScript integer safe.
    """

    def test_the_path_ceiling_is_path_max_less_one_separator(self):
        """A root and the path beneath it, joined, have to be an openable path.

        `PATH_MAX` counts the terminating NUL, so one fewer character is
        usable, and one more goes on the separator between the two halves.
        """
        path_max = os.pathconf("/", "PC_PATH_MAX")
        derived = path_max - 2
        assert derived == models.DIGITAL_REFERENCE_PATH_MAX

    def test_both_path_columns_are_as_wide_as_the_pair_is_allowed_to_be(self):
        """So the column never refuses what the CHECK admits, which is what
        leaves the inequality on the pair as the only thing that binds. Read off
        the table rather than restated."""
        table = Base.metadata.tables["digital_references"]
        for name in ("root_label", "relative_path"):
            kind = table.c[name].type
            assert isinstance(kind, String)
            assert kind.length == models.DIGITAL_REFERENCE_PATH_MAX

    def test_the_size_ceiling_is_the_largest_integer_a_browser_can_send(self):
        """`File.size` arrives as a JSON number, so the bound is the largest
        integer that survives being one.

        The property, not the literal: `N` and `N + 1` are both exactly
        representable as doubles, and that stops being true at `N + 1`.
        """
        ceiling = models.DIGITAL_REFERENCE_MAX_SIZE
        assert int(float(ceiling)) == ceiling
        assert int(float(ceiling + 1)) == ceiling + 1
        assert int(float(ceiling + 2)) != ceiling + 2


class TestTheColumnRefusesWhatTheSchemaWouldHaveRefused:
    """`ck_digital_references_bounds`, exercised through Core.

    **This is the layer `backup.restore` reaches and Pydantic does not.** A
    restore inserts through Core, so `DigitalReferenceIn` never runs and the
    archive would otherwise decide these widths.

    **The constraint under test is the migration's, not the model's**, and that
    is worth knowing before reading a failure here. `main.py` runs `init_db()`
    at import and its comment says Alembic owns the schema "including creating
    it from nothing"; `conftest` imports `main`, so every table exists before
    `_schema_once` calls `create_all` and that call changes nothing. Editing
    only `models.py`'s `CheckConstraint` therefore fails nothing anywhere,
    measured three ways on 2026-09-10. What holds the two copies together is
    `tests/test_schema.py::TestTheMigratedDatabaseCarriesTheBoundsItPromises`.

    **The paragraph above is prose, which is the weakest rung**, so this class
    asserts it instead: see `test_these_cases_are_answered_by_a_migrated_schema`.
    Copied from `TestTheBorrowerRuleHasOneSpelling`, which got here first and
    already states the trap in the same words.
    """

    def test_these_cases_are_answered_by_a_migrated_schema(self, db):
        """Which of the two schemas every case below is answered by.

        `create_all` takes `checkfirst`, so whichever ran first owns the table
        and the other is silently a no op. A stamped `alembic_version` says the
        migrations ran, and therefore that the constraint these cases exercise
        is the one a deployment carries. Were the import order ever to change,
        every case below would still pass and would quietly be comparing the
        declaration with itself.
        """
        stamped = db.execute(text("SELECT version_num FROM alembic_version")).scalar()
        assert stamped, (
            "The schema these cases are written against was not built by the "
            "migrations, so the constraint they exercise is the one declared "
            "in models.py rather than the one a deployment has."
        )

    def _book(self, db: Any) -> int:
        book = models.Book(title="A book with a file somewhere")
        db.add(book)
        db.commit()
        return book.id

    def _insert(self, db: Any, book_id: int, **fields: Any) -> None:
        db.execute(
            Base.metadata.tables["digital_references"]
            .insert()
            .values(
                book_id=book_id,
                root_label=fields.pop("root_label", "/books"),
                relative_path=fields.pop("relative_path", "a.epub"),
                **fields,
            )
        )
        db.commit()

    def test_a_root_and_a_path_that_together_exceed_path_max_are_refused(self, db):
        """The bound is on the **pair**, which is the half a `max_length` on
        each field cannot express."""
        book = self._book(db)
        half = models.DIGITAL_REFERENCE_PATH_MAX // 2 + 1
        with pytest.raises(IntegrityError):
            self._insert(db, book, root_label="r" * half, relative_path="p" * half)

    def test_a_root_and_a_path_that_together_fit_are_stored(self, db):
        """The other side of the same inequality, so the test above is
        measuring the bound rather than the insert."""
        book = self._book(db)
        half = models.DIGITAL_REFERENCE_PATH_MAX // 2
        self._insert(db, book, root_label="r" * half, relative_path="p" * half)
        assert db.query(models.DigitalReference).count() == 1

    def test_an_empty_root_is_refused(self, db):
        book = self._book(db)
        with pytest.raises(IntegrityError):
            self._insert(db, book, root_label="")

    def test_an_empty_path_is_refused(self, db):
        book = self._book(db)
        with pytest.raises(IntegrityError):
            self._insert(db, book, relative_path="")

    def test_a_null_carrying_value_cannot_walk_past_the_character_bound(self, db):
        """The arm a character inequality cannot supply on its own.

        SQLite's `length()` on text counts characters **up to the first NUL**.
        Measured 2026-09-10: a value of this shape reports a length of 1
        whatever it carries, so the character arm passes on a value nothing
        bounded. Pydantic refuses a NUL, and a restore is exactly the path that
        does not run Pydantic, which is what makes the byte arm the bound
        rather than a belt.

        **Sized past the byte budget rather than merely past the character
        one**, which is four times `DIGITAL_REFERENCE_PATH_MAX`: a first draft
        of this test used 10,002 bytes, passed both arms honestly, and would
        have read as the guard failing.
        """
        book = self._book(db)
        past_the_byte_budget = 4 * models.DIGITAL_REFERENCE_PATH_MAX + 1
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            self._insert(
                db,
                book,
                root_label="a\x00" + "x" * past_the_byte_budget,
                relative_path="p",
            )

    def test_the_byte_arm_refuses_nothing_nul_free_the_character_arm_admits(self, db):
        """The other side, without which the test above is satisfied by a
        constraint that refuses everything.

        **Exactly on the boundary, not near it.** The widest legitimate pair is
        the whole character budget spent on four byte characters in **both**
        halves, which is four times the budget and lands on the bound. A first
        draft left `relative_path` at one ASCII character, three bytes short, and
        three bytes of slack is a place a mutation lives: shrinking the
        multiplier by three left this green while a real all-four-byte path
        started returning 500 where `docs/api.md` promises 422.
        """
        book = self._book(db)
        widest = models.DIGITAL_REFERENCE_PATH_MAX - 1
        self._insert(
            db,
            book,
            root_label="\U0001f600" * widest,
            relative_path="\U0001f600",
        )
        assert db.query(models.DigitalReference).count() == 1

    def test_a_null_in_the_path_cannot_walk_past_it_either(self, db):
        """The diagonal, which every other fixture below Pydantic misses.

        Both NUL fixtures in this tree put the NUL in `root_label`, so zeroing
        the `relative_path` term out of the byte arm leaves them green: the other
        half's byte length still breaks the budget on its own. The arm is a sum
        over two columns and this is the second one.
        """
        book = self._book(db)
        past_the_byte_budget = 4 * models.DIGITAL_REFERENCE_PATH_MAX + 1
        with pytest.raises(REFUSED_BY_THE_DATABASE):
            self._insert(
                db,
                book,
                root_label="r",
                relative_path="a\x00" + "x" * past_the_byte_budget,
            )

    def test_a_size_past_what_a_browser_could_have_reported_is_refused(self, db):
        book = self._book(db)
        with pytest.raises(IntegrityError):
            self._insert(db, book, size_bytes=models.DIGITAL_REFERENCE_MAX_SIZE + 1)

    def test_the_largest_size_a_browser_reports_is_stored(self, db):
        """The accepting side of the ceiling, and on Postgres the column's own
        width: a four byte INTEGER refused every size from 2 GiB up."""
        book = self._book(db)
        self._insert(db, book, size_bytes=models.DIGITAL_REFERENCE_MAX_SIZE)

        assert db.query(models.DigitalReference.size_bytes).scalar() == models.DIGITAL_REFERENCE_MAX_SIZE

    def test_a_negative_size_is_refused(self, db):
        book = self._book(db)
        with pytest.raises(IntegrityError):
            self._insert(db, book, size_bytes=-1)

    def test_one_file_cannot_be_recorded_twice_against_one_book(self, db):
        """`uq_digital_references_location` is what makes re-importing a folder
        refresh rows rather than double them, so it is a constraint rather than
        a convention the route happens to keep."""
        book = self._book(db)
        self._insert(db, book)
        with pytest.raises(IntegrityError):
            self._insert(db, book)

    def test_the_same_file_may_be_recorded_against_two_books(self, db):
        """The uniqueness is per book. Two rows of one title really can be
        catalogued from one file, and refusing that would refuse a copy."""
        first, second = self._book(db), self._book(db)
        self._insert(db, first)
        self._insert(db, second)
        assert db.query(models.DigitalReference).count() == 2


class TestADegradingEnumColumnReadsAStrayValue:
    """`books.format`, `books.condition` and `books.lending` hold an enum in a
    plain VARCHAR with no CHECK, so what keeps the set is what happens at the
    read. Before this, nothing did.

    **Poisoned through Core**, which is the door the hazard actually comes
    through: `backup.restore` inserts that way, so no Pydantic model and no
    `@validates` hook fires and an archive older than an enum member decides the
    value. A test writing through the ORM would be testing the binder.
    """

    def _poison(self, db, column: str, value: str) -> int:
        book = Book(title="Poisoned")
        db.add(book)
        db.commit()
        book_id = book.id
        db.execute(
            text(f"UPDATE books SET {column} = :value WHERE id = :id"),
            {"value": value, "id": book_id},
        )
        db.commit()
        db.expunge_all()
        return book_id

    @pytest.mark.parametrize("column", ["format", "condition", "lending"])
    def test_a_value_outside_the_enum_reads_as_null_rather_than_raising(self, db, column: str) -> None:
        book_id = self._poison(db, column, "vinyl")

        book = db.get(Book, book_id)

        assert getattr(book, column) is None

    @pytest.mark.parametrize("column", ["format", "condition", "lending"])
    def test_it_says_which_value_it_could_not_read(self, db, column: str, caplog) -> None:
        """The degrade is data loss nobody can see. A restore goes quiet, and
        without this nothing afterwards says which rows changed their reading.
        """
        book_id = self._poison(db, column, "vinyl")

        with caplog.at_level(logging.WARNING, logger="endpaper.enums"):
            db.get(Book, book_id)

        assert any("vinyl" in record.getMessage() for record in caplog.records)

    def test_a_good_value_is_read_as_its_member_and_not_touched(self, db) -> None:
        """A degrade that also rewrote valid values would be invisible in the
        same way and worse. Every member, derived from the enum, so a new one is
        covered by the commit that adds it."""
        for member in BookFormat:
            book_id = self._poison(db, "format", member.value)

            assert db.get(Book, book_id).format is member

    def test_it_round_trips_a_member_written_through_the_orm(self, db) -> None:
        """The bind half. A type that read correctly and stored the repr of an
        enum would pass every test above and break every query filtering on the
        column."""
        book = Book(title="Sound", format=BookFormat.AUDIOBOOK)
        db.add(book)
        db.commit()

        stored = db.execute(text("SELECT format FROM books WHERE id = :id"), {"id": book.id}).scalar_one()

        assert stored == "audiobook"

    def test_a_query_on_the_column_still_matches(self, db) -> None:
        """What a wrong bind would break, asserted rather than assumed: every
        format filter in the app is this comparison."""
        db.add(Book(title="Sound", format=BookFormat.AUDIOBOOK))
        db.add(Book(title="Paper", format=BookFormat.PAPERBACK))
        db.commit()

        found = db.scalars(select(Book).where(Book.format == BookFormat.AUDIOBOOK)).all()

        assert [book.title for book in found] == ["Sound"]

    def test_the_column_is_still_a_plain_varchar(self, db) -> None:
        """**The degrade costs no revision**, which is the whole reason it is
        available to an enum that grows. A type that changed the DDL would need
        one, and `--autogenerate` would propose it on the next unrelated
        migration.
        """
        column = Book.__table__.c.format
        assert isinstance(column.type, models.DegradingEnum)
        assert column.type.compile(engine.dialect) == "VARCHAR(20)"


class TestAnEnumValueIsRefusedBeforeItReachesTheDDL:
    """`models._enum_check` interpolates an enum's values into constraint text.

    **Not an injection: these values are source literals and no request reaches
    them.** What the refusal stops is an edit nobody would see. A value that
    closes the string literal renders DDL that applies cleanly and permits every
    value, so the constraint is gone with nothing red; the loud spelling, which
    breaks the parse, needs no guard because the migration fails. Measured by
    the security seat on SQLAlchemy and SQLite: a member closing the literal
    left `subject` and `nonsense` both storable.

    **The hostile member is second, and that is the whole shape of these
    arms.** With one member a fixture cannot tell "checks every value" from
    "checks the first", and the security seat evaded exactly that: the shipped
    check reduced to `values[0]` passed a one member fixture and rendered the
    constraint destroying DDL for an enum whose hostile value came second.
    """

    class _Hostile(StrEnum):
        ORDINARY = "content"
        CLOSES_THE_LITERAL = "a') OR ('1'='1"

    class _Spaced(StrEnum):
        ORDINARY = "content"
        CARRIES_A_SPACE = "not owned"

    class _Ordinary(StrEnum):
        MEMBER = "not_owned"

    @pytest.mark.parametrize("members", [_Hostile, _Spaced])
    def test_a_value_outside_the_charset_is_refused(self, members) -> None:
        """Two characters, because refusing the quote alone was the
        enumeration: a space survives it and defeats the whitespace
        normalisation `test_every_check_constraint_agrees_on_its_expression`
        compares with, at every site this function renders."""
        with pytest.raises(ValueError, match="cannot be spelled into DDL"):
            models._enum_check("kind", members)

    def test_an_ordinary_value_still_renders(self) -> None:
        """Anti vacuity: a refusal that refused everything would pass the arms
        above and take every constraint this renders with it."""
        assert models._enum_check("kind", self._Ordinary) == "kind IN ('not_owned')"


class TestNoConstraintSpellsAnEnumListOutByHand:
    """The class behind the three constraints this branch derived, rather than
    those three.

    **Nothing else asks how a constraint's text was produced.**
    `test_house_rules.py::TestEveryEnumColumnIsConstrainedOrExemptWithAReason`
    asks whether a constraint exists on both copies;
    `TestEverySchemeCheckListsItsOwnEnum` reads `scheme IN (...)` and covers
    that one column name; and
    `test_schema.py::TestTheMigrationsAndTheModelsAgree` catches an enum that
    moved **after** a revision installed the text, never a seventh constraint
    whose literal and whose fresh revision are written to agree on the same
    day. So a hand written list was accepted by everything, which is how three
    of them accumulated.

    **The question is asked of the rendered text and answered at the call site,
    and asking it of the argument's spelling instead is what this shape is
    bought against.** A rule reading `args[0]` for a string holding a quoted
    list enumerates one way of writing a constraint: measured against such a
    predicate, it catches a positional literal and an implicit concatenation
    and is evaded by `sqltext=`, an f string, `str.format`, an explicit `+` and
    a call written `sa.CheckConstraint`. Two of those are live in `models.py`,
    an f string at `ck_quotes_page_bounds` and a hoisted constant at
    `ck_loans_one_borrower`, and such a rule reads a quarter of the schema's
    constraints while reporting as though over all of them.

    So nothing about the argument's spelling matters here. Every call carries a
    `name=`, so the call sites join to `Base.metadata` on the name; the text
    comes from what SQLAlchemy renders; and the only closed set left is the two
    helpers, which live in the file being walked. A constraint whose rendered
    text carries a quoted `IN` list has to have been handed one of them.

    **On the shape rather than on a count.** This walk names no number and
    counts no instances: it refuses the spelling, which is what lets
    `_enum_check`'s docstring say "every enum list in this schema" without a
    figure beside it that nothing recomputes.

    **What it does not cover, stated here rather than left to be found.** The
    population is what an enum list **renders** as, a quoted `IN` list, so a
    membership test written as a disjunction, `provenance = 'catalogue' OR
    provenance = 'member'`, is outside this rule. Nothing in this schema is
    written that way and a two member enum is where somebody would, which is
    why it is worth saying. Both critic seats reached that edge independently,
    so it is the rule's boundary rather than an oversight in one version of it.
    """

    #: The two helpers that derive a list from an enum. A closed set this rule
    #: may hold, unlike a set of spellings: both are defined in the file it
    #: walks, so a third arrives in the same edit as its callers.
    _DERIVATIONS = frozenset({"_enum_check", "_scheme_check"})

    #: An `IN` list of **quoted** values, which is what an enum list renders as.
    #: `ck_catalogue_targets_isbn_claim` renders `isbn_attribute IN (7)` and is
    #: not one: a number is not a member of anything this schema derives.
    _A_QUOTED_IN_LIST = re.compile(r"\bIN\s*\(\s*'", re.IGNORECASE)

    @staticmethod
    def _rendered() -> dict[str, str]:
        """Every named CHECK the models declare, as the text SQLAlchemy renders.

        `str(sqltext)` compiles against SQLAlchemy's stringifier, which
        `dialect.DialectSQL` answers with its SQLite arm, and that is how every
        reader of a constraint's text in this tree asks what a bound says.
        """
        return {
            constraint.name: str(constraint.sqltext)
            for table in Base.metadata.tables.values()
            for constraint in table.constraints
            if isinstance(constraint, CheckConstraint) and isinstance(constraint.name, str)
        }

    @staticmethod
    def _call_sites() -> dict[str, ast.expr]:
        """Every `CheckConstraint(...)` in `models.py`, keyed on the name it is
        given, holding the expression it was handed.

        The name is what joins this to `Base.metadata`, and taking it rather
        than the argument's shape is the whole correction: a call written
        `sa.CheckConstraint` or handed `sqltext=` is read here exactly as a bare
        one is.
        """
        source = Path(models.__file__).read_text(encoding="utf-8")
        sites: dict[str, ast.expr] = {}
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            if called != "CheckConstraint":
                continue
            name = next(
                (
                    keyword.value.value
                    for keyword in node.keywords
                    if keyword.arg == "name"
                    and isinstance(keyword.value, ast.Constant)
                    and isinstance(keyword.value.value, str)
                ),
                None,
            )
            expression = next(
                (keyword.value for keyword in node.keywords if keyword.arg == "sqltext"),
                node.args[0] if node.args else None,
            )
            if name is not None and expression is not None:
                sites[name] = expression
        return sites

    @classmethod
    def _lists_an_enum(cls) -> dict[str, str]:
        """The population this rule reads: every named CHECK whose rendered text
        carries a quoted `IN` list."""
        return {name: text for name, text in cls._rendered().items() if cls._A_QUOTED_IN_LIST.search(text)}

    @classmethod
    def _derived(cls, name: str, sites: dict[str, ast.expr]) -> bool:
        """Whether this constraint was handed a call to one of the helpers.

        **`func.id` alone, so a call written `models._enum_check` is reported
        as hand written.** That is a false positive rather than a miss, which
        is the direction to fail in, and the asymmetry with `_call_sites`
        reading `func.attr` is on purpose: there a missed call leaves a
        constraint out of the population, here it only makes a red that a
        person resolves.
        """
        handed = sites.get(name)
        return isinstance(handed, ast.Call) and getattr(handed.func, "id", "") in cls._DERIVATIONS

    def test_every_quoted_in_list_is_derived_from_its_enum(self) -> None:
        sites = self._call_sites()
        wrong = [
            f"{name}: spells its values out"
            for name in sorted(self._lists_an_enum())
            if not self._derived(name, sites)
        ]

        assert wrong == [], (
            "a constraint listing an enum's values by hand says nothing about "
            "the enum it came from, and both copies of it agree with each "
            "other while the enum moves past them. Call `_enum_check`:\n" + "\n".join(wrong)
        )

    def test_the_rule_reads_the_population_it_reports_on(self) -> None:
        """Anti vacuity, pointed at what the rule inspects rather than at what
        the walk finds.

        **Those are two different populations and the difference is the whole
        of this arm.** An arm counting the `CheckConstraint` calls a walk finds
        says nothing about how many of them the rule then reads: the inspected
        set can fall to zero with such an arm green. And a count bounded by a
        literal is the shape this tree has already watched keep passing while
        the constant moved, a smaller count being a weaker inequality. So
        nothing here is a literal or an inequality: the two readings of the
        schema are compared to each other, and the population the rule reads is
        asserted non empty.
        """
        declared = set(self._rendered())
        walked = set(self._call_sites())

        assert declared == walked, (
            "the source walk and `Base.metadata` disagree about which named "
            "CHECKs exist, so the rule is joining on a name one side does not "
            f"have: {sorted(declared ^ walked)}"
        )
        assert self._lists_an_enum(), "no CHECK in this schema renders a quoted IN list"


class TestAStationBuiltFromTheModel:
    """The model's `sqlite_autoincrement` on `Station`, which the suite never reads.

    The suite's schema is the migrations', and `create_all` then finds
    `stations` built, so `test_a_deleted_stations_id_is_never_handed_out_again`
    goes red without the revision's flag and stays green without the model's.
    The model's flag carries a schema `create_all` builds from nothing, as
    `test_sru.py` and `test_dialect.py` build theirs, and the `create_table` a
    future `--autogenerate` writes. The application itself only migrates.
    """

    def test_never_hands_a_deleted_stations_id_out_again(self):
        fresh = create_engine("sqlite://")
        Base.metadata.create_all(fresh)
        with Session(fresh) as session:
            first = Station(user_id=1, label="Desk", epoch="e")
            session.add(first)
            session.flush()
            deleted = first.id
            session.execute(delete(Station))
            second = Station(user_id=1, label="Desk", epoch="e")
            session.add(second)
            session.flush()
            assert second.id != deleted
        fresh.dispose()


class TestACollectionBuiltFromTheModel:
    """The model's `sqlite_autoincrement` on `Collection`, for the reason on
    `TestAStationBuiltFromTheModel`; the revision's is
    `test_the_highest_ones_id_goes_to_no_later_collection` in `test_collections.py`."""

    def test_never_hands_a_deleted_collections_id_out_again(self):
        fresh = create_engine("sqlite://")
        Base.metadata.create_all(fresh)
        with Session(fresh) as session:
            first = Collection(name="Reference")
            session.add(first)
            session.flush()
            deleted = first.id
            session.execute(delete(Collection))
            second = Collection(name="Atlases")
            session.add(second)
            session.flush()
            assert second.id != deleted
        fresh.dispose()


class TestAFeeRuleIsAppendOnly:
    """A stored rule of either kind takes one change, its stamp, so a loan or
    a card fee naming it keeps the terms it was charged under (Q70)."""

    @pytest.fixture(params=["fee", "card fee"])
    def rule(self, db, request) -> FeeRule | CardFeeRule:
        terms = {"amount_minor": 50, "per": "day", "grace_days": 0, "skip_closed_days": False}
        stored: FeeRule | CardFeeRule = (
            FeeRule(**terms, created_at=datetime(2026, 11, 28))
            if request.param == "fee"
            else CardFeeRule(amount_minor=50, created_at=datetime(2026, 11, 28))
        )
        db.add(stored)
        db.commit()
        return stored

    def test_an_edit_to_its_terms_is_refused_at_the_flush(self, db, rule):
        rule.amount_minor = 100
        with pytest.raises(AppendOnlyRefused):
            db.flush()

    def test_it_may_be_stamped_superseded_once(self, db, rule):
        rule.superseded_at = datetime(2026, 11, 29)
        db.commit()

        rule.superseded_at = datetime(2027, 1, 1)
        with pytest.raises(AppendOnlyRefused):
            db.flush()


def _instances_held(db, *ids: int) -> set[int]:
    """Which of `ids` are still rows of `instances`, read in SQL so no object
    the session still holds can answer for a row the flush deleted."""
    return set(db.scalars(select(Instance.id).where(Instance.id.in_(ids))))


class TestAnInstanceNeverStandsEmpty:
    """The sweep in `models.py`: an instance goes in the flush that takes its
    last item, and only then. Each arm is one way an item leaves."""

    def test_destroying_the_last_item_destroys_its_instance(self, db, book):
        held = book.instance_id

        db.delete(book)
        db.commit()

        assert _instances_held(db, held) == set()

    def test_a_sibling_keeps_the_instance(self, db, book):
        sibling = Book(instance=book.instance)
        db.add(sibling)
        db.commit()
        held = book.instance_id

        db.delete(book)
        db.commit()

        assert _instances_held(db, held) == {held}
        assert sibling.title == "A Book"

    def test_trashing_the_last_item_keeps_its_instance(self, db, book):
        """Trashing is an UPDATE, so a restore from the trash finds the
        description where it left it."""
        book.deleted_at = datetime.now()
        db.commit()

        assert _instances_held(db, book.instance_id) == {book.instance_id}

    def test_repointing_the_last_item_by_its_relationship_empties_the_old_instance(self, db, book):
        other = Book(title="Another Book")
        db.add(other)
        db.commit()
        old, new = book.instance_id, other.instance_id

        book.instance = other.instance
        db.commit()

        assert _instances_held(db, old, new) == {new}

    def test_repointing_the_last_item_by_its_id_empties_the_old_instance(self, db, book):
        """The other spelling of the same write: the column, with the
        relationship still holding the old object until the flush."""
        other = Book(title="Another Book")
        db.add(other)
        db.commit()
        old, new = book.instance_id, other.instance_id

        book.instance_id = new
        db.commit()

        assert _instances_held(db, old, new) == {new}

    def test_a_new_item_taking_the_instance_in_the_same_flush_keeps_it(self, db, book):
        held = book.instance_id
        successor = Book(instance=book.instance)

        db.delete(book)
        db.add(successor)
        db.commit()

        assert _instances_held(db, held) == {held}

    def test_a_bulk_delete_sweeps_the_instances_it_empties(self, db, book):
        """`Session.execute(delete(Book))` is seen by no flush, so the
        listener on statements is what removes the emptied instance."""
        sibling = Book(instance=book.instance)
        alone = Book(title="Another Book")
        db.add_all([sibling, alone])
        db.commit()
        shared, emptied = book.instance_id, alone.instance_id

        db.execute(delete(Book).where(Book.id.in_([book.id, alone.id])))
        db.commit()

        assert _instances_held(db, shared, emptied) == {shared}


class TestASpineStampClearsWhenTheClassNumberMoves:
    """`models._forget_the_spines` (owner, Q48): a heading of the item's
    instance added, removed or renumbered, or the item given another instance,
    lists it again under "no spine label yet". Each arm is one kind of write;
    the doors that make them are tested at their own modules."""

    PRINTED = datetime(2026, 11, 1)

    @pytest.fixture
    def stamped(self, db, book) -> Book:
        """`book` with both stamps, a DDC heading on its instance, committed."""
        book.spine_label_printed_at = book.item_label_printed_at = self.PRINTED
        book.instance.classifications.append(Classification(scheme="ddc", number="004"))
        db.commit()
        return book

    def _stamps(self, db, *books: Book) -> list[tuple[Any, ...]]:
        """As stored, read past the session."""
        rows = db.execute(
            select(Book.spine_label_printed_at, Book.item_label_printed_at)
            .where(Book.id.in_([book.id for book in books]))
            .order_by(Book.id)
        )
        return [tuple(row) for row in rows]

    def test_a_heading_added_clears_the_spine_of_every_item_and_keeps_the_item_stamp(self, db, stamped):
        sibling = Book(instance=stamped.instance, spine_label_printed_at=self.PRINTED)
        db.add(sibling)
        db.commit()

        stamped.instance.classifications.append(Classification(scheme="lcc", number="QA76"))
        db.commit()

        assert self._stamps(db, stamped, sibling) == [(None, self.PRINTED), (None, None)]

    def test_a_heading_added_keeps_the_spine_of_an_item_printing_its_own_call_number(self, db, stamped):
        """Its spine prints that number in place of any heading (ticket 870)."""
        stamped.call_number = "REF 823.92"
        db.commit()
        stamped.spine_label_printed_at = self.PRINTED
        db.commit()

        stamped.instance.classifications.append(Classification(scheme="lcc", number="QA76"))
        db.commit()

        assert self._stamps(db, stamped) == [(self.PRINTED, self.PRINTED)]

    def test_a_heading_removed_clears_the_spine(self, db, stamped):
        stamped.instance.classifications.clear()
        db.commit()

        assert self._stamps(db, stamped) == [(None, self.PRINTED)]

    def test_a_heading_renumbered_clears_the_spine(self, db, stamped):
        stamped.instance.classifications[0].number = "005"
        db.commit()

        assert self._stamps(db, stamped) == [(None, self.PRINTED)]

    def test_a_caption_filled_in_keeps_the_spine(self, db, stamped):
        """The spine prints the number, never the caption."""
        stamped.instance.classifications[0].label = "Informatik"
        db.commit()

        assert self._stamps(db, stamped) == [(self.PRINTED, self.PRINTED)]

    def test_another_instances_heading_keeps_the_spine(self, db, stamped):
        other = Book(title="Another Book", spine_label_printed_at=self.PRINTED)
        db.add(other)
        db.commit()

        other.instance.classifications.append(Classification(scheme="ddc", number="510"))
        db.commit()

        assert self._stamps(db, stamped, other) == [(self.PRINTED, self.PRINTED), (None, None)]

    def test_the_session_reads_the_cleared_stamp_without_a_refresh(self, db, stamped):
        stamped.instance.classifications.append(Classification(scheme="lcc", number="QA76"))
        db.flush()

        assert stamped.spine_label_printed_at is None

    @pytest.mark.parametrize("attribute", ["instance", "instance_id"])
    def test_an_item_repointed_clears_its_spine(self, db, stamped, attribute):
        other = Book(title="Another Book")
        db.add(other)
        db.commit()

        setattr(stamped, attribute, getattr(other, attribute))
        db.commit()

        assert self._stamps(db, stamped) == [(None, self.PRINTED)]

    def test_a_bulk_repoint_clears_the_spine(self, db, stamped):
        """`shelf.items_follow`'s shape, seen by no flush."""
        other = Book(title="Another Book")
        db.add(other)
        db.commit()

        db.execute(update(Book).where(Book.id == stamped.id).values(instance_id=other.instance_id))
        db.commit()

        assert self._stamps(db, stamped) == [(None, self.PRINTED)]

    def test_a_bulk_heading_update_clears_the_spine(self, db, stamped):
        db.execute(update(Classification).where(Classification.number == "004").values(number="005"))
        db.commit()

        assert self._stamps(db, stamped) == [(None, self.PRINTED)]

    def test_a_bulk_heading_moved_clears_the_spine_where_it_lands(self, db, stamped):
        """Its own WHERE no longer matches once moved, so the value names it."""
        other = Book(title="Another Book", spine_label_printed_at=self.PRINTED)
        db.add(other)
        db.commit()
        held = stamped.instance_id

        db.execute(
            update(Classification)
            .where(Classification.instance_id == held)
            .values(instance_id=other.instance_id)
        )
        db.commit()

        assert self._stamps(db, stamped, other) == [(None, self.PRINTED), (None, None)]

    def test_a_bulk_heading_delete_clears_the_spine(self, db, stamped):
        db.execute(delete(Classification).where(Classification.instance_id == stamped.instance_id))
        db.commit()

        assert self._stamps(db, stamped) == [(None, self.PRINTED)]

    @staticmethod
    def _spine_clears(db, write) -> int:
        """How many UPDATEs clearing spine stamps `write` issues. Another UPDATE of
        `books` may move the datestamp of an item whose headings changed."""
        statements: list[str] = []

        def record(_conn, _cursor, statement, *_rest) -> None:
            statements.append(statement)

        event.listen(engine, "before_cursor_execute", record)
        try:
            write()
        finally:
            event.remove(engine, "before_cursor_execute", record)
        return sum(
            statement.startswith("UPDATE books SET spine_label_printed_at=") for statement in statements
        )

    def test_headings_of_a_new_instance_issue_no_spine_clear(self, db):
        """A MARC import creates an instance per record: no stored item can read it.

        Passes without the spine clear, which issued none at all: it pins the
        clear's cost, so a clear that read every heading fails it."""
        fresh = Book(title="Fresh")
        fresh.instance.classifications.extend(
            [Classification(scheme="ddc", number="004"), Classification(scheme="lcc", number="QA76")]
        )
        db.add(fresh)

        assert self._spine_clears(db, db.flush) == 0

    def test_headings_of_an_instance_made_earlier_in_the_transaction_issue_no_spine_clear(self, db):
        """The MARC import's shape: the record's book is flushed for its id first.

        Passes without the spine clear, which issued none at all: it pins the
        clear's cost, so a clear that read every heading fails it."""
        fresh = Book(title="Fresh")
        db.add(fresh)
        db.flush()
        fresh.instance.classifications.append(Classification(scheme="ddc", number="004"))

        assert self._spine_clears(db, db.flush) == 0

    def test_a_stamp_on_an_item_of_a_fresh_instance_clears_under_a_later_heading(self, db):
        fresh = Book(title="Fresh")
        db.add(fresh)
        db.flush()
        fresh.spine_label_printed_at = self.PRINTED
        db.flush()

        fresh.instance.classifications.append(Classification(scheme="ddc", number="004"))
        db.commit()

        assert self._stamps(db, fresh) == [(None, None)]

    def test_a_bulk_stamp_on_an_item_of_a_fresh_instance_clears_under_a_later_heading(self, db):
        fresh = Book(title="Fresh")
        db.add(fresh)
        db.flush()
        db.execute(update(Book).where(Book.id == fresh.id).values(spine_label_printed_at=self.PRINTED))

        fresh.instance.classifications.append(Classification(scheme="ddc", number="004"))
        db.commit()

        assert self._stamps(db, fresh) == [(None, None)]

    def test_an_instance_rolled_back_is_not_fresh_under_the_id_it_freed(self, db):
        """SQLite gives a rolled back id to the next row, here one another
        session stamps, which this session's flushes never see."""
        db.add(Book(title="Gone"))
        db.flush()
        db.rollback()
        with SessionLocal() as other:
            stored = Book(title="Kept", spine_label_printed_at=self.PRINTED)
            other.add(stored)
            other.commit()
            kept_id = stored.id
        kept = db.get_one(Book, kept_id)

        kept.instance.classifications.append(Classification(scheme="ddc", number="004"))
        db.commit()

        assert self._stamps(db, kept) == [(None, None)]

    def test_headings_written_in_one_flush_clear_in_one_update(self, db, stamped):
        stamped.instance.classifications.extend(
            [Classification(scheme="lcc", number="QA76"), Classification(scheme="ddc", number="510")]
        )
        stamped.instance.classifications[0].number = "005"

        assert self._spine_clears(db, db.commit) == 1
        assert self._stamps(db, stamped) == [(None, self.PRINTED)]

    def test_a_bulk_heading_update_by_primary_key_clears_only_the_rows_it_names(self, db, stamped):
        """The ORM's bulk update by primary key carries no WHERE of its own."""
        other = Book(title="Another Book", spine_label_printed_at=self.PRINTED)
        other.instance.classifications.append(Classification(scheme="ddc", number="510"))
        db.add(other)
        db.commit()

        db.execute(update(Classification), [{"id": stamped.instance.classifications[0].id, "number": "005"}])
        db.commit()

        assert self._stamps(db, stamped, other) == [(None, self.PRINTED), (self.PRINTED, None)]

    def test_a_bulk_heading_write_bound_by_parameters_is_refused_before_it_runs(self, db, stamped):
        heading = stamped.instance.classifications[0].id

        with pytest.raises(RuntimeError, match="WHERE"):
            db.execute(delete(Classification).where(Classification.id == bindparam("cid")), {"cid": heading})
        db.rollback()

        assert db.scalar(select(Classification.id).where(Classification.id == heading)) == heading

    def test_a_bulk_heading_moved_by_an_expression_is_refused_before_it_runs(self, db, stamped):
        held = stamped.instance_id

        with pytest.raises(RuntimeError, match="as a number"):
            db.execute(update(Classification).values(instance_id=Classification.instance_id + 0))
        db.rollback()

        assert self._stamps(db, stamped) == [(self.PRINTED, self.PRINTED)]
        assert db.scalars(select(Classification.instance_id)).all() == [held]

    def test_a_bulk_caption_update_keeps_the_spine(self, db, stamped):
        """As the flush does: the spine prints the number, never the caption."""
        db.execute(update(Classification).values(label="Informatik"))
        db.commit()

        assert self._stamps(db, stamped) == [(self.PRINTED, self.PRINTED)]

    def test_a_bulk_repoint_in_ordered_values_is_refused(self, db, stamped):
        other = Book(title="Another Book")
        db.add(other)
        db.commit()

        with pytest.raises(RuntimeError, match=r"\.values\(\)"):
            db.execute(
                update(Book)
                .where(Book.id == stamped.id)
                .ordered_values((Book.instance_id, other.instance_id))
            )

    @pytest.fixture
    def shelves(self, db, stamped) -> tuple[Collection, Collection]:
        """A `REF` shelf holding `stamped`, its spine stamp kept, and a shelf
        with no prefix."""
        shelf, plain = Collection(name="Reference", call_number_prefix="REF"), Collection(name="Fiction")
        db.add_all([shelf, plain])
        db.flush()
        stamped.collection_id = shelf.id
        db.commit()
        stamped.spine_label_printed_at = self.PRINTED
        db.commit()
        return shelf, plain

    def test_a_move_off_a_shelf_the_session_never_read_clears_the_spine(self, db, stamped, shelves):
        """Its old shelf unknown, the move counts: read as unfiled, a copy moved
        off `REF` onto a shelf with no prefix would keep a label printing `REF`."""
        db.expire(stamped, ["collection_id"])
        stamped.collection_id = shelves[1].id
        db.commit()

        assert self._stamps(db, stamped) == [(None, self.PRINTED)]

    def test_a_bulk_refile_clears_the_spine(self, db, stamped, shelves):
        db.execute(update(Book).where(Book.id == stamped.id).values(collection_id=shelves[1].id))
        db.commit()

        assert self._stamps(db, stamped) == [(None, self.PRINTED)]

    def test_a_bulk_own_call_number_is_refused_before_it_runs(self, db, stamped):
        """Its shelf key is `filing.own_number_key`'s, which no SQL computes."""
        with pytest.raises(RuntimeError, match="through the ORM"):
            db.execute(update(Book).where(Book.id == stamped.id).values(call_number="REF 1"))
        db.rollback()

        assert db.scalar(select(Book.call_number).where(Book.id == stamped.id)) is None

    def test_a_bulk_prefix_is_refused_before_it_runs(self, db, shelves):
        with pytest.raises(RuntimeError, match="through the ORM"):
            db.execute(update(Collection).values(call_number_prefix="REF2"))
        db.rollback()

        prefixes = db.scalars(select(Collection.call_number_prefix).order_by(Collection.id)).all()
        assert prefixes == ["REF", None]


class TestADigitalCopysBasisCarriesItsOwnQualifier:
    """`ck_digital_copies_basis` on the migrated table, the one a restore meets."""

    @pytest.fixture
    def book_id(self, make_book, admin) -> int:
        return make_book(admin["headers"], format="ebook")["id"]

    def insert(self, db, book_id, **row):
        db.execute(insert(models.DigitalCopy).values(book_id=book_id, store_path="a.epub", **row))
        db.commit()

    def test_a_copy_count_on_a_file_with_no_basis_is_refused(self, db, book_id):
        """A CHECK passes on NULL: without `COALESCE` this row is admitted."""
        with pytest.raises(IntegrityError):
            self.insert(db, book_id, copies_held=3)

    def test_a_basis_nobody_attested_is_refused(self, db, book_id):
        with pytest.raises(IntegrityError):
            self.insert(db, book_id, rights_basis="own_work")

    def test_an_attested_licensed_file_is_stored(self, db, book_id):
        self.insert(db, book_id, rights_basis="licensed", copies_held=1, attested_at=datetime(2026, 11, 29))

    def test_an_lcp_link_on_a_file_with_no_basis_is_refused(self, db, book_id):
        """A licence would be issued for a file nobody attested (owner, Q147)."""
        with pytest.raises(IntegrityError):
            self.insert(db, book_id, lcp_content_id="content-1")

    def test_one_lcp_content_links_one_file(self, db, book_id, make_book, admin):
        other = make_book(admin["headers"], format="ebook")["id"]
        attested = {"rights_basis": "own_work", "attested_at": datetime(2026, 11, 30), "lcp_content_id": "c"}
        self.insert(db, book_id, **attested)
        with pytest.raises(IntegrityError):
            self.insert(db, other, **attested)


class TestChangingACopysOwnership:
    """`Book.change_ownership`: a withdrawal's date and reason go with it."""

    AT = datetime(2026, 12, 1, 9)

    @staticmethod
    def _held(db) -> Book:
        book = Book(title="A copy", ownership=OwnershipStatus.OWNED)
        db.add(book)
        db.flush()
        return book

    @staticmethod
    def _move(book: Book, to: OwnershipStatus, reason: WithdrawalReason | None, at: datetime) -> None:
        """Stand in for `lending._move`, which writes the ownership, then follow it."""
        was = book.ownership
        book.ownership = to
        book.change_ownership(to, reason, at, was=was)

    def test_a_withdrawal_stamps_its_date_and_reason(self, db):
        book = self._held(db)

        self._move(book, OwnershipStatus.WITHDRAWN, WithdrawalReason.LOST, self.AT)

        assert (book.ownership, book.withdrawn_at, book.withdrawal_reason) == (
            OwnershipStatus.WITHDRAWN,
            self.AT,
            WithdrawalReason.LOST,
        )

    def test_a_withdrawal_undone_clears_its_date_and_reason(self, db):
        book = self._held(db)
        self._move(book, OwnershipStatus.WITHDRAWN, WithdrawalReason.LOST, self.AT)

        self._move(book, OwnershipStatus.OWNED, None, self.AT)

        assert (book.withdrawn_at, book.withdrawal_reason) == (None, None)

    def test_a_copy_already_withdrawn_keeps_its_date_and_takes_a_new_reason(self, db):
        book = self._held(db)
        self._move(book, OwnershipStatus.WITHDRAWN, None, self.AT)

        self._move(book, OwnershipStatus.WITHDRAWN, WithdrawalReason.WORN, datetime(2027, 1, 1))

        assert (book.withdrawn_at, book.withdrawal_reason) == (self.AT, WithdrawalReason.WORN)

    def test_a_copy_already_withdrawn_keeps_its_reason_when_none_is_given(self, db):
        book = self._held(db)
        self._move(book, OwnershipStatus.WITHDRAWN, WithdrawalReason.DUPLICATE, self.AT)

        self._move(book, OwnershipStatus.WITHDRAWN, None, self.AT)

        assert book.withdrawal_reason == WithdrawalReason.DUPLICATE


#: The column, in any identifier or string: `Book.instance_id`, `"instance_id"`,
#: `instance_id=`, `"books.instance_id"` in SQL text. A longer name such as
#: `to_instance_id` is a variable, not the column.
_THE_COLUMN = re.compile(r"\binstance_id\b")


def _mentions_in(node: ast.AST) -> int:
    """How many of `node`'s own fields name the column, or its relationship
    `instance` other than as a local name: an attribute, a keyword or a string."""
    return sum(
        1
        for _field, value in ast.iter_fields(node)
        if isinstance(value, str)
        and (_THE_COLUMN.search(value) or (value == "instance" and not isinstance(node, ast.Name | ast.arg)))
    )


def _instance_mentions(sources: dict[str, str]) -> dict[str, int]:
    """Each module of `sources` mentioning the instance column, with how many
    times. A docstring is prose and counts nothing."""
    found: dict[str, int] = {}
    for name, source in sources.items():
        tree = ast.parse(source)
        prose = {
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
        }
        count = sum(_mentions_in(node) for node in ast.walk(tree) if node not in prose)
        if count:
            found[name] = count
    return found


class _Reads(NamedTuple):
    """A module whose mentions read a Book's instance and write none."""

    mentions: int
    note: str = ""


class _Writes(NamedTuple):
    """A module that puts a Book on an instance, and what keeps a set Book alone there."""

    mentions: int
    refusal: str


class TestEveryMentionOfAnItemsInstanceIsClassified:
    """Every backend module outside the tests that mentions `instance_id` or
    the `instance` relationship, by how many times, each a reader or a writer
    with what keeps a record set's Book off another's instance (owner, Q330,
    ticket 896): a set Book's description is the vendor's, rewritten by a load.

    A mention is counted, not a write recognised, so a new one reds in any
    spelling until its module's row is reread. What it lets through: a name
    built at run time, and a write added to a module in the same change as a
    read of the column leaves it, which keeps the count. A write naming
    neither the column nor the relationship also goes unseen: columns
    enumerated off the table, or a call to another module's writer.
    """

    #: Each module, its mentions, and whether it writes a Book's instance.
    EXPECTED: dict[str, _Reads | _Writes] = {
        "analytics.py": _Reads(15),
        "backup.py": _Writes(
            6,
            "`restore` writes an archive's rows, taken from a database these writers kept; an old "
            "archive's book row takes its own item's instance",
        ),
        "book_columns.py": _Reads(1),
        "circulation.py": _Reads(26),
        "classifications.py": _Reads(5, "writes a heading's instance_id, the Book's own"),
        "cover_store.py": _Reads(20),
        "covers.py": _Reads(21),
        # One of the four is `exc.DBAPIError.instance`, SQLAlchemy's wrapper, not a Book's.
        "database.py": _Reads(4),
        # `relink` reads the copy's and the target's instance and writes the
        # copy onto the target's (`copy.instance =`).
        "folding.py": _Writes(
            48,
            "`relink` puts a copy on the target's instance behind `_refuse_a_set_book`, the "
            "`ASetBook` refusal it shares with `fold`, which writes child rows onto the keeper's",
        ),
        "harvest.py": _Reads(4),
        "identifiers.py": _Reads(2, "writes an identifier's instance_id, the Book's own"),
        "importing.py": _Writes(
            6,
            "`_another_copy` puts a further copy on the instance of a Book this run settled, and "
            "`recognition` answers no record set's Book (`_OUTSIDE_EVERY_SET`); `SetImport` reads "
            "a set Book's own instance to tell whether the vendor's record changed it",
        ),
        "lending.py": _Reads(69, "writes a hold's instance_id"),
        "migrations/versions/ad3a0a53bd15_the_live_shelf_is_indexed_in_instance_order.py": _Reads(1),
        "migrations/versions/b02c2708987e_a_book_is_an_item_of_an_instance.py": _Writes(
            12, "puts each Book on its own instance, run before record sets existed"
        ),
        "migrations/versions/d2f18f1aa623_the_cover_moves_to_the_instance.py": _Reads(10),
        "migrations/versions/d843b6e1a7c4_a_patron_waits_for_a_title.py": _Reads(4),
        "migrations/versions/e5d608a3183d_the_isbn_moves_to_the_instance.py": _Reads(10),
        "migrations/versions/f886c4a2e7b1_a_patrons_private_list.py": _Reads(4),
        "migrations/versions/fa51feae1ebc_headings_identifiers_and_links_move_to_the_instance.py": _Reads(
            22, "writes the child tables' instance_id"
        ),
        "models.py": _Writes(
            50, "`_instance_of` gives a Book being built a fresh instance, which shares nothing"
        ),
        "patron_access.py": _Reads(1),
        "patrons.py": _Reads(3, "writes a list entry's instance_id"),
        "recognition.py": _Reads(5),
        # `relink_copy` reads whether the copy is already of the target title;
        # the write is `folding.relink`'s.
        "routers/books.py": _Writes(50, "`add_copy`: `_refuse_a_copy_of_a_set_book`, 409 `record_set_book`"),
        "routers/covers.py": _Reads(1),
        "routers/loans.py": _Reads(4),
        "routers/open_access.py": _Reads(5),
        "routers/patron.py": _Reads(13, "writes a list entry's instance_id"),
        "routers/patrons.py": _Reads(4),
        "routers/public.py": _Reads(2),
        "routers/statistics.py": _Reads(2),
        "schemas/statistics.py": _Reads(1),
        "serialisation.py": _Reads(23),
        # `joining_widens`, the relink's refusal, reads the target instance's items.
        "shelf.py": _Writes(
            53,
            "`items_follow`, the merge's repoint, reached only from `folding.fold`, which raises "
            "`ASetBook` for a set Book on either side",
        ),
        "snapshots.py": _Reads(1),
    }

    def test_each_mention_is_classified(self):
        sources = {path.relative_to(BACKEND).as_posix(): path.read_text() for path in shipped_modules()}
        found = _instance_mentions(sources)
        assert found == {name: row.mentions for name, row in self.EXPECTED.items()}, (
            "a module's mentions of a Book's instance changed. Reread them: a new "
            "writer refuses a record set's Book, then its row is a _Writes naming "
            f"the refusal; a reader's row takes the new count. Found: {sorted(found.items())}"
        )

    @pytest.mark.parametrize(
        "source",
        [
            "def f(db, to):\n"
            "    books = cast(Table, Book.__table__)\n"
            "    db.execute(update(books).values(instance_id=to))\n",
            "def f(db, to):\n    db.execute(update(Book), [{'id': to, 'instance_id': to}])\n",
            "def f(b, other):\n    b.instance = other.instance\n",
            "def f(db):\n    db.execute(text('UPDATE books SET instance_id = 1'))\n",
        ],
        ids=["table_update", "bulk_mapping", "relationship", "sql_text"],
    )
    def test_a_write_in_any_spelling_is_a_mention(self, source):
        assert _instance_mentions({"planted.py": source})["planted.py"] >= 1

    def test_a_docstring_and_a_local_named_instance_are_no_mention(self):
        source = 'def f(instance):\n    """Moves `instance_id`."""\n    instance = 1\n    return instance\n'

        assert _instance_mentions({"planted.py": source}) == {}
