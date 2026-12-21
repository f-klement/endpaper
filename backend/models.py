"""The ORM: every table as a SQLAlchemy model, with the constraints the database holds."""

import logging
import re
import secrets
import unicodedata
from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime
from enum import StrEnum
from functools import partial
from types import MappingProxyType
from typing import Any, Final, TypeGuard, cast

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Select,
    String,
    Table,
    Text,
    UniqueConstraint,
    and_,
    delete,
    event,
    exists,
    func,
    inspect,
    or_,
    select,
    text,
    update,
)
from sqlalchemy.engine import Connection
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import (
    InstanceState,
    Mapped,
    Mapper,
    ORMExecuteState,
    Session,
    SessionTransaction,
    mapped_column,
    object_session,
    relationship,
    validates,
)
from sqlalchemy.orm.attributes import set_committed_value
from sqlalchemy.orm.util import AliasedClass, identity_key
from sqlalchemy.sql.dml import Update
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.types import TypeDecorator

import cover_store
import covers
import filing
import logs
from accession import ACCESSION_LENGTH, EXISTING_NUMBER_MAX, MAX_SERIAL, PICKUP_CODE_LENGTH, mint, pickup_code
from authors import AUTHOR_NAME_MAX
from database import Base, on_commit
from dialect import DialectSQL
from enums import (
    LIVE_PICKUP_STATES,
    AccessStatus,
    Acquisition,
    AuthMode,
    AuthorityProvenance,
    AuthorityScheme,
    AuthoritySupplier,
    BookCondition,
    BookFormat,
    BookIdentifierScheme,
    CodeDelivery,
    CollectionAccess,
    CustomFieldKind,
    DbsCategory,
    FeeKind,
    FeePer,
    FilingRuleName,
    HarvestFormat,
    HeadingKind,
    HighlightSource,
    HoldSource,
    HoldState,
    ImageExtension,
    LabelKind,
    LendingWillingness,
    LinkRelationship,
    LoanRequestStatus,
    MemberLoginService,
    OwnershipStatus,
    PaperSize,
    PasswordSetVia,
    PatronBlockKind,
    PatronCodePurpose,
    PatronMessageKind,
    PaymentMethod,
    PickupSource,
    PickupState,
    PrintJobState,
    PrintRole,
    ReadStatus,
    ReadwiseOutcome,
    RecordCharset,
    RecordOrigin,
    RecordSetLoadKind,
    RecordSetSerialisation,
    RecordSetSource,
    RefusedRequestReason,
    ReplacementSource,
    RightsBasis,
    RosterAction,
    SettlementKind,
    SlipFormat,
    SlipLayout,
    StaffAction,
    StationKind,
    SuggestionState,
    TagCategory,
    Transport,
    VisitSource,
    WithdrawalReason,
    member_or,
)

logger = logging.getLogger("endpaper.models")


class DegradingEnum(TypeDecorator[str]):
    """A `String` column whose stored value is read as an enum member or as a default.

    **The read end of the bargain, applied by the column rather than by each
    reader.** An enum column here is a plain VARCHAR, so the set is kept by a
    `CheckConstraint` or by nothing, and `backup.restore` inserts through Core
    where neither a Pydantic model nor a `@validates` hook fires. A stray value
    then raises in whatever coerces it, which for a listing is
    `BookOut.model_validate` inside the page loop: one bad row 500s the page
    rather than showing one wrong card.

    Per column instead of per reader because the readers are not a list anybody
    can hold. `books.format` alone is read by the listing, the detail route,
    both exports, MARC, OPDS and SRU, and a rule spelled at each of them is a
    rule a seventh reader does not know about. Here the value is a member
    before anything sees it.

    **It does not constrain the write**, deliberately: the DDL is still
    `VARCHAR(n)` and `--autogenerate` sees the impl, so a column can move behind
    this with no revision. That is the whole reason it exists for the enums that
    grow, which cannot afford a CHECK: SQLite cannot ALTER one, so every new
    member would cost a batch table rebuild.

    `enums.member_or` is the rule and is pure; this is the plumbing.
    `tests/test_house_rules.py::TestEveryEnumColumnIsConstrainedOrExemptWithAReason`
    reads for this type by class rather than by column name, so a column that
    loses it goes red.
    """

    impl = String
    cache_ok = True

    def __init__(self, enum: type[StrEnum], length: int, default: StrEnum | None = None):
        super().__init__(length)
        self.enum = enum
        self.default = default

    def process_bind_param(self, value: str | None, dialect: object) -> str | None:
        """Passed through, and the absence of a `str()` here is load bearing.

        A `StrEnum` member **is** a string, so nothing needs coercing, and
        coercing anyway is a loosening rather than a convenience: measured, a
        `String` column refuses a dict and a list through Core with a
        `ProgrammingError`, and `str(value)` stores their repr instead: a forged
        string in the column, which the read end would then log on every page.
        An archive carries both shapes; `backup._refuse_a_structure` refuses them
        before its insert, and this is the column's own refusal for any other
        Core write.

        **That refusal is sqlite3's and not every driver's**, so it is made
        here: pg8000 binds a dict or a list as JSON text, and the column stored
        `{"a": 1}` on Postgres.
        """
        if value is not None and not isinstance(value, str):
            raise TypeError(f"{type(self).__name__} binds a string, not a {type(value).__name__}")
        return value

    def process_result_value(self, value: object, dialect: object) -> StrEnum | None:
        return member_or(self.enum, value, self.default)

    @property
    def python_type(self) -> type[StrEnum]:
        """What a reader gets, which is a member rather than a string.

        **`TypeEngine.python_type` raises rather than answering**, and
        `TypeDecorator` does not override it, so without this the three columns
        behind this type became columns whose type will not say what they hold.
        `tests/test_no_custody.py::test_every_column_says_what_it_carries`
        exists for exactly that: a rule reading column types skips a type that
        cannot answer, and it skips it silently.

        The enum rather than `str`, because that is what comes back, and every
        member is a `str` anyway, so a rule reasoning about strings still gets
        a true answer.
        """
        return self.enum


# Many-to-many association table for books <-> tags
book_tags = Table(
    "book_tags",
    Base.metadata,
    Column("book_id", Integer, ForeignKey("books.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", Integer, ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
    Index("ix_book_tags_tag_id", "tag_id"),
)


#: Longer than a shelf name and shorter than a title. A collection is a heading
#: somebody reads down a list of, so a name that does not fit on one line is
#: already the wrong name.
COLLECTION_NAME_MAX = 80

#: Room for `Collection.name_folded`, which is `name.lower()` and can be longer
#: than the name it came from.
#:
#: Exactly one code point in Unicode grows under `str.lower()`: U+0130, the
#: Turkish dotted capital I, which folds to two code points. Measured by
#: folding every code point from 0 to 0x10FFFF, so twice the name's bound is
#: the worst case rather than a guess. SQLite does not enforce a VARCHAR
#: length, so this documents the column rather than policing it, which is the
#: same job `AUTHOR_KEY_MAX` does for NFKD expansion.
COLLECTION_KEY_MAX = COLLECTION_NAME_MAX * 2

#: The most days a copy stays in a collection before it moves on by itself
#: (`Collection.moves_after_days`): ten years, the longest loan period too.
MOVES_AFTER_DAYS_MAX: Final = 3650

#: The widest call number prefix a collection carries (`Collection.call_number_prefix`):
#: a short mark such as `REF` or `J`, which a spine label prints whole on its top line.
CALL_NUMBER_PREFIX_MAX: Final = 20


def fold_collection_name(name: str) -> str:
    """The value `Collection.name_folded` holds, wherever it is derived.

    Three callers need it and only one of them can use the validator below:
    the ORM write path, `routers/collections._named`, which has to fold the
    incoming name to compare against the stored column, and `backup._parse_row`,
    whose Core insert never fires a validator. A derivation copied into three
    places is a derivation that drifts, and the note on `.lower()` versus
    `.casefold()` in `_fold_the_name` is precisely the change that would
    split them.

    **`.lower()`, not `.casefold()`.** Casefold makes `Straße` and `STRASSE`
    the same shelf, which may even be the better answer, but
    `routers/books.py::create_tag` and `importing.Import` both fold tag names
    with `.lower()`. A library where tags and collections fold differently is
    a worse defect than either rule on its own, so changing this is a decision
    that changes tags too, and it is changed here or nowhere.
    """
    return name.lower()


#: The highest volume number a series is reasoned about up to.
#:
#: Read by the three request bodies that write `books.series_index`
#: (`BookCreate`, `BookMatch`, `BookDetailsUpdate`) **and** by
#: `routers/books.list_series`, which is the reason it is a name here rather
#: than a literal in each. The bound and its consumer have to agree: that
#: handler computes `set(range(1, max(held) + 1))` over the column under
#: `Shelf.seen_by`, so the ceiling on what may be stored is also the ceiling on
#: how much work one stored row can make every member's request do.
#:
#: **Bounding the writers was not enough, and this is the half that covers the
#: rows already written.** Every API path now refuses a larger value, but
#: `backup.restore` inserts through Core, where neither pydantic nor a
#: `@validates` fires, and a deployment upgraded from a release before
#: 2026-09-03 carries whatever its enrichment route stored. Measured on one row
#: at 2,000,000, which is 2,000x this number: `GET /api/books/series` answered
#: **14,888,944 bytes** carrying 1,999,999 missing indexes. So the handler
#: truncates the range at this ceiling, which loses nothing a member could have
#: entered and keeps the gaps below it, rather than answering with a series
#: nobody can read or with nothing at all.
#:
#: 1000 rather than a rounder or tighter number is inherited: it is the `le` the
#: three bodies already carried as a literal, and moving it here changed no
#: value. `tests/schemas/test_book.py` keeps the three from drifting apart and
#: cannot see this fourth reader, which is the second reason for the name.
MAX_SERIES_INDEX = 1000

#: The highest page a book is allowed to have, in the database's own words.
#:
#: The same number `schemas/progress.py` calls `MAX_PAGE` and `BookCreate`
#: bounds `page_count` by. It lives here because `ck_quotes_page_bounds`
#: interpolates it into SQL, and a CHECK constraint that disagreed with the
#: schema would turn a 422 into a 500 for exactly the values in between.
MAX_PAGE_NUMBER_IN_A_BOOK = 100_000

#: The years `books.year` takes. Loose bounds, meant to catch a typo or a scanner
#: misread rather than to adjudicate publishing history.
#:
#: Here rather than in `schemas/book.py`, which bounds its bodies by them, to
#: break an import cycle: `bibliographic.earliest_year` filters by the range, and
#: `schemas.book` imports `bibliographic`, so `bibliographic` cannot import the
#: schema module.
MIN_YEAR = 1
MAX_YEAR = 2200


#: What an enum value may be spelled with, to be interpolated into DDL.
#:
#: **Where the rule is, rather than what it excludes**: `_enum_check` says why
#: this is an allowlist and what breaks without it.
_ENUM_VALUE: Final = re.compile(r"[a-z0-9_-]+")


def _enum_check(
    column: str,
    members: type[StrEnum],
    *,
    nullable: bool = False,
    excluding: tuple[StrEnum, ...] = (),
    only_where: str = "",
    coupled_to: str = "",
) -> str:
    """One column's CHECK expression, as an `IN` list derived from its enum.

    **The one home for how an enum list is spelled in this schema.**
    `tests/test_models.py::TestNoConstraintSpellsAnEnumListOutByHand` is what
    keeps the claim true, by refusing the shape rather than by counting the
    instances. Written out by hand a list says nothing about the enum it came
    from: both copies, the model's and the revision's, agree with each
    other while the enum has moved past them, and that is the state every guard
    here reads as clean. Derived, a member added to the enum moves this text,
    the installed DDL does not move with it, and
    `tests/test_schema.py::TestTheMigrationsAndTheModelsAgree::
    test_every_check_constraint_agrees_on_its_expression` names the revision
    that is missing. A derivation from the **wrong** enum is refused by the same
    comparison, where a hand written list agreeing with a wrong migration is
    refused by nothing.

    **Declaration order, and the order is compared.** That used to be a
    readability property and this docstring said so one guard later: the
    comparison above is an equality over the text, so reordering an enum is a
    schema change from where that test stands and needs a revision beside it,
    which on SQLite is a batch rebuild of the table. Sorting instead would make
    a reorder free and costs a revision **today**, `ck_classifications_kind`
    rendering `('carrier', 'content')` against the `('content', 'carrier')` its
    revision installed. A forgotten member is the live risk and a reorder is
    not, so the free unification wins: declaration order renders every one of
    them exactly as the revision that installed it already spells it.

    **`nullable` writes the `IS NULL` arm** for a column whose null means the
    record never said, and **`excluding` leaves out a member the column must
    never hold**. Both are arms of the constraint rather than of the caller, so
    that "which members may be stored" has one answer per column and the enum
    keeps naming every member the application reads.

    **`only_where` couples the column to a condition on its row**: a member is
    required where the condition holds and NULL is required everywhere else.
    `IS NOT NULL` is written into the required arm because a CHECK passes on
    NULL, and `NULL IN (...)` is NULL.

    **`coupled_to` ties membership to a condition both ways**: the row is a
    member exactly when the condition holds, rendered as an equality of the
    two truths, as `ck_pickups_closed` ties a live state to a null
    `closed_at`.

    **A value outside `[a-z0-9_-]` is refused rather than rendered.** These
    values are source literals and no request reaches them, so this is not an
    injection so much as an edit nobody would see: measured by the security
    seat, a member spelled `a') OR ('1'='1` renders DDL that applies cleanly and
    permits **every** value, constraint gone, with nothing red.

    **The charset rather than the quote, and that pair was argued.** Refusing
    the one character is the enumeration here, because it names one of at least
    two that break the invariant: a value carrying a **space** is the other, and
    it is worse than a wrong constraint. The comparison this derivation rests on
    normalises whitespace on both sides, and `_declared_constraint` states that
    as a precondition of doing so, that no constraint in this schema holds a
    string literal with internal whitespace. This function is the only thing
    that can break that precondition, and it would break it at every site at
    once. A backslash is the third, on Postgres with
    `standard_conforming_strings` off. The set being named is SQL's and that
    guard's rather than one this repository grows, which is what makes it an
    allowlist worth keeping: every value in every enum this renders is inside
    it today, counted rather than assumed.

    The older guard,
    `tests/test_schema.py::TestTheAuthorityIdentifierConstraintsOnAMigratedDatabase
    ::test_every_scheme_the_enum_offers_is_storable`, asks the migrated database
    whether each member is **storable**, which is indifferent to the order and
    is why nothing noticed.
    """
    # `is`, not `in`: two StrEnums with the same value compare equal, so a
    # membership test would drop a member of **this** enum because a member of
    # another one spells its value the same way. Not reachable from the one
    # caller that excludes anything; raised by the security seat, and identity
    # is what the caller means.
    values = [member.value for member in members if not any(member is excluded for excluded in excluding)]
    if unsafe := [value for value in values if not _ENUM_VALUE.fullmatch(value)]:
        raise ValueError(f"an enum value cannot be spelled into DDL: {unsafe}")
    listed = f"{column} IN (" + ", ".join(f"'{value}'" for value in values) + ")"
    if only_where:
        return f"CASE WHEN {only_where} THEN {column} IS NOT NULL AND {listed} ELSE {column} IS NULL END"
    if coupled_to:
        return f"({listed}) = ({coupled_to})"
    return f"{column} IS NULL OR {listed}" if nullable else listed


class Collection(Base):
    """A named part of the library's shelf.

    What it is for is the three splits the field sells it for: physical from
    ebook, kept from sold, one person's shelf from another's. All three are
    **partitions**, which is why a book carries one collection rather than a
    list of them: see `Book.collection_id`.

    **A privacy boundary only when marked restricted** (ticket 824, owner
    Q13 and Q14). Any member may make one and rename it, and filing a book into
    an open or reserved one changes nothing about who can see it. The fear the
    old rule answered, a label any member can rename or refile silently
    widening or narrowing who sees a book, is met for `restricted` by who may
    touch it: only an admin marks one, and only an admin can be told it exists
    (`shelving.Shelving`), so only an admin files a copy in or out, renames it
    or deletes it. `visible_to()` reads it as one arm beside `is_private`,
    never instead of it. `docs/decisions.md` records the argument.

    **The label is not library wide, and that half used to be stated here as
    though it followed.** A collection whose every book is hidden from a member
    is not named to them, because its name is their only evidence that
    somebody's books are filed somewhere. That narrows an axis the row set was
    already on, since the count has always been the caller's own; it adds none.
    `shelving.Shelving` is the rule.

    `created_by_user_id` is provenance and nothing else. No query consults it
    except the archive, which selects every column of every table it takes and
    so reads this one while naming it nowhere, and no schema declares a field
    named for it. That is what keeps the paragraph above true rather than
    merely intended, and it is why the rule is written over books rather than
    over an owner.
    Nullable, so deleting an account does not cascade away the library's
    shelving.
    """

    __tablename__ = "collections"

    # Case-insensitively unique. "Ebooks" and "ebooks" as two separate shelves
    # is a typo rather than an intention, and a library that acquires both has
    # no way to tell them apart in a picker.
    #
    # **On a stored fold, not on `lower(name)`** (issue #77). A functional
    # index avoids storing the name twice, but holds for ASCII and nothing
    # else: SQLite's `lower()` folds the 26 ASCII letters and leaves every
    # other letter alone, so `Ästhetik` and `ästhetik` would be two shelves
    # while `Fiction` and `fiction` are one. `COLLATE NOCASE` is the same 26 letters
    # in different words and fixes nothing: measured,
    # `'Ästhetik' = 'ästhetik' COLLATE NOCASE` is 0. A Unicode aware `lower()`
    # in SQLite needs the ICU extension, which this image does not build.
    #
    # So the fold happens in Python, where it is correct, and is stored. The
    # derivation lives in `fold_collection_name` and nowhere else: the ORM
    # reaches it through `_fold_the_name` below, and the two writers that
    # cannot (`routers/collections._named`, which folds an incoming name to
    # compare, and `backup._parse_row`, whose Core insert fires no validator)
    # call it directly.
    __table_args__ = (
        Index("uq_collections_name_folded", "name_folded", unique=True),
        CheckConstraint(_enum_check("access", CollectionAccess), name="ck_collections_access"),
        CheckConstraint(
            "(moves_after_days IS NULL) = (moves_to_collection_id IS NULL)",
            name="ck_collections_moves_together",
        ),
        CheckConstraint(
            "moves_after_days IS NULL OR "
            f"(moves_after_days >= 1 AND moves_after_days <= {MOVES_AFTER_DAYS_MAX})",
            name="ck_collections_moves_after_days",
        ),
        CheckConstraint(
            "moves_to_collection_id IS NULL OR moves_to_collection_id <> id",
            name="ck_collections_moves_elsewhere",
        ),
        # A deleted collection's id is never given to a new one: superseded
        # `fee_rules` keep it with no foreign key, and a reused id would hand
        # the old shelf's rule history to the new shelf. Postgres never
        # reissues a sequence value.
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(COLLECTION_NAME_MAX), nullable=False)
    # Derived, never typed. `name` stays exactly what somebody wrote, because
    # that is what a picker shows; this is what the database compares.
    name_folded: Mapped[str] = mapped_column(String(COLLECTION_KEY_MAX), nullable=False)
    # Deliberately **not** indexed, like `loans.loaned_by_user_id`: nothing
    # queries by it, and there is no delete-account path whose child check it
    # would speed up. An index is a write cost, and this one would have no read
    # behind it.
    created_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id"),
        nullable=True,
        # **The marker is what the guard reads, and the prose is not.**
        # `tests/test_house_rules.py::TestProvenanceColumnsAreNeverRead`
        # derives its set from this key, so a column is covered because it
        # says so here rather than because it is spelled like its neighbours.
        # Removing the marker removes the protection, loudly: the guard
        # asserts which columns carry it.
        #
        # **Two instruments read this key, and neither sees what the other
        # does.** One walks the source for a read written as a statement; the
        # other walks the Pydantic models for a field named for the column,
        # which is read off the row by the validator with nothing written in
        # the source at all.
        info={"provenance": "models.Collection, docs/decisions.md, docs/data-model.md"},
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    # How the library handles every copy filed here: `CollectionAccess`. The
    # lend doors read it through `lending.is_reserved`, `lending.is_restricted`
    # and `lending.needs_approval`; `visible_to()`, `in_trash_for()` and the public
    # shelf read its restricted value through `outside_restricted`.
    access: Mapped[CollectionAccess] = mapped_column(
        String(20),
        nullable=False,
        default=CollectionAccess.OPEN,
        server_default=CollectionAccess.OPEN.value,
    )
    # A copy filed here moves to `moves_to_collection_id` once this many days
    # have passed since it was added (`Book.added_at`, owner Q351), on the
    # ticker (`ageing.move_aged`): a New shelf that empties itself (ticket 869,
    # Q350). Both or neither, an admin's alone, and the destination is never
    # this collection nor a restricted one (`routers/collections.set_collection_moves`).
    # **No `ondelete`**: deleting the destination clears both here first
    # (`ageing.collection_gone`), since SET NULL would leave the days alone and
    # break `ck_collections_moves_together`.
    moves_after_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    moves_to_collection_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("collections.id", name="fk_collections_moves_to_collection_id"), nullable=True
    )

    # Prepended to the call number of every copy filed here, on its labels and
    # in the call number column (ticket 870, as Evergreen's call number
    # prefixes): `REF` for a reference shelf. Null for none. Any member sets it,
    # as any member renames (`routers/collections.set_collection_prefix`).
    call_number_prefix: Mapped[str | None] = mapped_column(String(CALL_NUMBER_PREFIX_MAX), nullable=True)

    books: Mapped[list[Book]] = relationship("Book", back_populates="collection")

    @validates("name")
    def _fold_the_name(self, _key: str, name: str) -> str:
        """Keep `name_folded` in step with every ORM write of `name`.

        Two callers write this column, `create_collection` and
        `rename_collection`, and a derivation either of them could forget is a
        derivation that will eventually be forgotten. The unique index then
        catches what slips past the ORM, which is the half a Python-only check
        does not have.

        The derivation itself is `fold_collection_name`, which the two writers
        that cannot reach this validator also call.
        """
        self.name_folded = fold_collection_name(name)
        return name


#: The longest key an alias row files a spelling under.
#:
#: `authors.author_key` never lengthens a name except through NFKD (a ligature
#: becomes two letters), and the longest spelling it can be given is the whole
#: of `books.author`, so this is that column's 500 with room for the expansion.
#: `AUTHOR_NAME_MAX` bounds the other end: what somebody may *type* as the name
#: to keep.
AUTHOR_KEY_MAX = 500


class AuthorAlias(Base):
    """One spelling of a name, and the person a member said it means.

    **The whole author feature is derived except for this table.** Authors are
    not rows: `books.author` stays the free text credit line it has always
    been, and an author page is a `GROUP BY` over it, exactly as a series page
    is a `GROUP BY` over `series_name`. What that cannot do is record a
    decision, and "Le Guin, Ursula K. is Ursula K. Le Guin" is a decision:
    there is no spelling difference a machine can be trusted to fold on its
    own, no place to put the answer, and nothing to stop the next import
    splitting the name again. So the decision is stored, and the books are not
    touched. `docs/decisions.md` records the rewrite-the-strings alternative
    and why it was refused.

    **Nothing here is a foreign key, and that is the design rather than an
    omission.** An author has no row to point at. A spelling that no book
    carries any more leaves an alias that matches nothing, which costs a row
    and breaks nothing, and the same alias starts working again by itself the
    day an import re-creates that spelling. That is the property a rewrite of
    `books.author` cannot have: it repairs the split once, and the next import
    of the same file makes it again.

    **One lookup is always enough.** Following a row's `canonical_name` one hop
    further never changes it: the merge handler repoints every row that pointed
    at a name it is folding away, and resolves a name that is itself folded
    before storing it. A row naming **itself** satisfies that too, and is the
    ordinary way a display name is pinned against the most-used-spelling
    default. `authors.resolve_alias_map` still flattens what it is given,
    because a hand-edited database is not bound by a handler, and
    `tests/routers/test_books_authors.py::test_one_lookup_is_always_enough`
    asserts the invariant after three merges in a ring.

    **The mapping is library wide and so are the names in it**: every member
    resolves a spelling to the same person, and `canonical_name` is not
    withheld from anybody. What is filtered is the shelf, not the mapping.

    **A collection's name used to be the comparison here and is no longer
    one.** That label is withheld from a member who can see nothing filed
    under it (`shelving.Shelving`), so the two are now different answers to
    the same question and the simile pointed the wrong way. What holds this
    paragraph up on its own is the sentence after it: a row here proves no
    book exists. An author appears for a member only because that
    member can see a book credited to a spelling resolving to them, so an
    author whose every book is private appears for nobody else, and a row here
    proves no book exists: it outlives the book it was created for.
    """

    __tablename__ = "author_aliases"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)

    # Unique, because a spelling means one person. Re-merging a spelling
    # somewhere else replaces the row rather than adding a second one, which is
    # what keeps a lookup a lookup instead of a decision about which row wins.
    #
    # The key rather than the spelling as written: `authors.author_key` already
    # folds case, accents and punctuation, so storing "Le Guin, Ursula K." as
    # typed would leave "LE GUIN, URSULA K." unfolded on the next import.
    alias_key: Mapped[str] = mapped_column(String(AUTHOR_KEY_MAX), unique=True, nullable=False)

    # The name to show, as a member typed or picked it. Not a key: this is the
    # one string in the feature that is a choice rather than a derivation, and
    # it is what an author page is headed with.
    #
    # It need not be a name any book carries. Merging two fragments into a name
    # that appears nowhere is how a credit line stored in catalogue order gets
    # repaired without editing the book.
    canonical_name: Mapped[str] = mapped_column(String(AUTHOR_NAME_MAX), nullable=False)

    # Provenance, like `Collection.created_by_user_id`, and read by nothing
    # but the archive: `backup.py` selects every column of every table it
    # archives without naming any of them, which is why it is admin only.
    # No schema declares a field reaching it either.
    # Deliberately not indexed: no query consults it and there is no
    # delete-account path whose child check it would speed up.
    created_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id"),
        nullable=True,
        info={"provenance": "models.AuthorAlias"},
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


#: The longest identifier an authority file gives one person.
#:
#: A GND number is at most 11 characters (`118181505`, `4203576-4`). The longest
#: identifier any authority file in scope issues is a **Biblioteca Nacional de
#: Chile control number, 23 digits**: `10000000000000000011923`, measured
#: 2026-08-28 in the VIAF cluster for Clarice Lispector.
#: 60 is far past both and is not a guess about a
#: format: it is a **stored denial of service bound**, the same job
#: `CUSTOM_FIELD_VALUE_MAX` does. A catalogue response has no size cap anywhere
#: in `metadata.py`, so without a bound here a hostile `$0` writes as many bytes
#: into this column as the record holds.
AUTHORITY_IDENTIFIER_MAX = 60


def _scheme_check(members: type[StrEnum]) -> str:
    """`_enum_check` for a `scheme` column, which two tables carry.

    **Any `StrEnum`, not `AuthorityScheme`'s alone**, because two tables derive
    a scheme constraint from an enum and a signature naming one of them would
    have the second author copy the body instead of calling it. The column name
    is fixed here because `TestEverySchemeCheckListsItsOwnEnum` is written about
    that column and reads `scheme IN (...)` out of the text.
    """
    return _enum_check("scheme", members)


class AuthorIdentifier(Base):
    """Which record in an authority file one spelling of a name means.

    **Per spelling, not per person, and that is the design rather than a
    simplification.** Two spellings a member folded into one author may carry
    different GND numbers, and that disagreement is evidence: either the local
    merge is wrong or the upstream cluster is. Storing one row per person would
    have to choose between them at write time, silently, with nothing left to
    look at. So both are stored, `Authorship.listing` reports the conflict, and
    nothing here adjudicates.

    **Not a column on `author_aliases`**, though that table is also keyed on a
    spelling. An alias row is a **decision** somebody made about two names, and
    most spellings have none: an author nobody has ever merged has no alias row,
    so an identifier column there would have nowhere to put the ordinary case
    and would make the DNB's assertion depend on whether a member had happened
    to tidy the name. The two tables answer different questions about the same
    key.

    **Nothing here is a foreign key to an author, for the reason `AuthorAlias`
    gives**: an author has no row to point at. A row whose spelling no book
    carries any more costs a row and breaks nothing, and it starts meaning
    something again by itself the day an import re-creates that spelling.

    **The display name and the identifier have deliberately different
    mutability, and the asymmetry is the whole feature.**
    `author_aliases.canonical_name` is how this Household wants a name to read,
    so a member may overwrite it: a national library is entitled to be overruled
    about spelling. This is a claim about *which record in an external file* an
    author is, which is a fact rather than a preference, so there is no
    operation that changes `identifier` in place. `Authorship` refuses a second,
    differing assertion rather than updating the row, and
    `uq_author_identifiers_key_scheme` makes a second row impossible besides.

    **Removable, though.** An upstream cluster can be wrong, and a fact that
    cannot be corrected is a trap rather than an invariant, so a member may
    delete a row and a later import may write it again. What is refused is
    retyping it to a different value, which is the only operation that can
    launder a guess into a fact.
    """

    __tablename__ = "author_identifiers"

    __table_args__ = (
        # One identifier per spelling per scheme. This is what makes "refuse a
        # retype" enforceable below the application: a differing assertion has
        # no second row to land in, so a writer that forgot to check gets an
        # IntegrityError rather than two answers.
        #
        # Not unique on the identifier alone: two spellings legitimately share
        # one GND number, which is precisely the case a merge is made from.
        Index(
            "uq_author_identifiers_key_scheme",
            "author_key",
            "scheme",
            unique=True,
        ),
        # **Built from the enum rather than written out.** A literal list such
        # as `('gnd')` would let a member added to `AuthorityScheme` be a value
        # the application accepts and the database rejects, with the failure
        # landing as an `IntegrityError` at the first write rather than at
        # import. The migration still spells the list out, because a revision
        # has to say what it did on the day it ran, and
        # `tests/test_schema.py::TestTheAuthorityIdentifierConstraintsOnAMigrated
        # Database::test_every_scheme_the_enum_offers_is_storable` is what keeps
        # the two from separating again: it asks the **migrated** database
        # whether each member is storable, which a model built one cannot,
        # because this function derives that constraint from the same enum and
        # so can only ever agree with itself.
        CheckConstraint(
            _scheme_check(AuthorityScheme),
            name="ck_author_identifiers_scheme",
        ),
        CheckConstraint(
            _enum_check("provenance", AuthorityProvenance),
            name="ck_author_identifiers_provenance",
        ),
        # A machine assertion never names a person. The other direction is
        # deliberately not constrained, so that a member written row whose
        # author is gone still reads `member`: that is the value somebody
        # auditing the list reads, and a stricter check would make the two
        # indistinguishable exactly when the audit matters. Nothing deletes an
        # account today (counted 2026-08-27 over `routers/` and `backend/*.py`:
        # no `db.delete(user)` anywhere), so this is slack for a change not yet
        # made rather than a case in flight.
        CheckConstraint(
            "provenance <> 'catalogue' OR created_by_user_id IS NULL",
            name="ck_author_identifiers_asserter",
        ),
        CheckConstraint(
            _enum_check("asserted_by", AuthoritySupplier),
            name="ck_author_identifiers_asserted_by",
        ),
        # A check is a second file naming the same value. A member is not a
        # file, and `unrecorded` is a gap in the record rather than a checker.
        CheckConstraint(
            _enum_check(
                "checked_by",
                AuthoritySupplier,
                nullable=True,
                excluding=(AuthoritySupplier.MEMBER, AuthoritySupplier.UNRECORDED),
            ),
            name="ck_author_identifiers_checked_by",
        ),
        # A file agreeing with itself is not a check. Without this a writer
        # could stamp one file as both and the row would read as corroborated.
        CheckConstraint(
            "checked_by IS NULL OR checked_by <> asserted_by",
            name="ck_author_identifiers_second_file",
        ),
        # Where provenance and supplier overlap they must agree: a `catalogue`
        # row is supplied by the catalogue, and nothing else is. `unrecorded`
        # is exempt because rows stored before this column were backfilled
        # with it whatever their provenance, which is the owner's call.
        CheckConstraint(
            "asserted_by = 'unrecorded'"
            " OR (provenance = 'catalogue' AND asserted_by = 'catalogue')"
            " OR (provenance <> 'catalogue' AND asserted_by <> 'catalogue')",
            name="ck_author_identifiers_supplier",
        ),
        # The byte arm is what makes the ceiling bind on a Core insert; the
        # floor needs none, because a NUL shortens the count and so makes a
        # floor stricter rather than weaker. See `ck_digital_references_bounds`
        # for the measurement and `TestEveryTextCeilingBindsOnBytesToo` for the
        # rule that stops the next ceiling shipping without one.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    f"length(identifier) > 0 AND length(identifier) <= {AUTHORITY_IDENTIFIER_MAX}"
                    f" AND length(CAST(identifier AS BLOB)) <= {4 * AUTHORITY_IDENTIFIER_MAX}"
                ),
                postgresql=(
                    f"length(identifier) > 0 AND length(identifier) <= {AUTHORITY_IDENTIFIER_MAX}"
                    f" AND octet_length(identifier) <= {4 * AUTHORITY_IDENTIFIER_MAX}"
                ),
            ),
            name="ck_author_identifiers_bounds",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)

    # The key rather than the spelling as written, for the reason
    # `author_aliases.alias_key` gives: `authors.author_key` folds case,
    # accents and punctuation, so the DNB's decomposed `Müller` and a member's
    # composed one are one spelling here.
    #
    # No standalone index: `uq_author_identifiers_key_scheme` leads with this
    # column, and every read of this table is either the whole of it or a
    # lookup by key.
    author_key: Mapped[str] = mapped_column(String(AUTHOR_KEY_MAX), nullable=False)

    scheme: Mapped[AuthorityScheme] = mapped_column(String(20), nullable=False)

    # Stored bare, without MARC's `(DE-588)` wrapper: the scheme is already a
    # column, and keeping the prefix would let one identifier arrive under two
    # spellings that `uq_author_identifiers_key_scheme` cannot collapse. The
    # same rule `marc_fields.Subfields.gnd_identifier` applies to a subject heading.
    identifier: Mapped[str] = mapped_column(String(AUTHORITY_IDENTIFIER_MAX), nullable=False)

    provenance: Mapped[AuthorityProvenance] = mapped_column(String(20), nullable=False)

    # No default, in the model or the database: every writer names the file
    # the value came from, so a new writer that forgets fails at the insert
    # rather than storing `unrecorded` for a row that could have said. The
    # revision that added the column used a server default only to backfill.
    asserted_by: Mapped[AuthoritySupplier] = mapped_column(String(20), nullable=False)

    # Null where no second file named the value. Set at the write or later by
    # a recheck, never changed once set and never touching `identifier`.
    checked_by: Mapped[AuthoritySupplier | None] = mapped_column(String(20), nullable=True)

    # Set only on a `MEMBER` row, and null on a `CATALOGUE` one by check
    # constraint. Deliberately not indexed, like `author_aliases`: no query
    # consults it. The CHECK above is SQL and reads the column in the
    # database; the marker is about Python, which is where a filter, an
    # authorisation clause, or a schema field publishing the id would be
    # written.
    created_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id"),
        nullable=True,
        info={"provenance": "models.AuthorIdentifier, ck_author_identifiers_asserter"},
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Tag(Base):
    __tablename__ = "tags"

    # Declared here and not as `unique=True` on the column, so that the index
    # `create_all` builds is the one migration c1f8a7e3d240 creates, by name.
    # A uniqueness rule that lives only in a revision is absent from every
    # database built from the metadata and `--autogenerate` proposes dropping
    # it: `tests/test_custom_fields.py` records that happening to a CHECK.
    __table_args__ = (Index("uq_tags_key", "key", unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    category: Mapped[TagCategory] = mapped_column(String(50), nullable=False)

    # Which seeded tag this row **is**, independent of what it is called, and
    # the only thing a translated name is looked up by. `TagKey` carries why
    # that is not `name` and not `is_predefined`.
    #
    # Null for a tag the library invented, and null for a seeded row somebody
    # renamed: migration c1f8a7e3d240 sets it only where the name still matched
    # the English seed name exactly, so a renamed row is theirs from then on
    # and is shown as typed. A rename through the ORM clears it, and that is
    # enforced rather than asked for: `_drop_the_key_on_a_rename` below.
    #
    # Typed `str | None` rather than `TagKey | None` on purpose: a row written
    # by a later version carrying a key this one has never heard of must still
    # load. `TagOut` is where an unrecognised value is forgotten, so it costs a
    # translation rather than a 500 on the whole tag list.
    key: Mapped[str | None] = mapped_column(String(50), nullable=True)

    # Whether `seed_tags()` owns this row.
    #
    # A stored flag rather than "is the name in PREDEFINED_TAGS": that test
    # would silently reclassify every tag the moment somebody renamed one in
    # the seed list, and renaming a seeded tag is a thing that has already
    # happened once here (migration 95b6a61d6668).
    #
    # It decides two things. A predefined tag cannot be deleted, because
    # `seed_tags()` would put it back at the next restart and the delete would
    # look like it silently failed. And the picker groups by it, so the
    # library's own tags do not scatter through a curated genre list.
    is_predefined: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")

    @validates("name")
    def _drop_the_key_on_a_rename(self, _key: str, name: str) -> str:
        """A renamed tag stops being a seeded one, enforced rather than asked for.

        The rule this guards is the whole feature: a row keeps its key only
        while it still carries the seeded name, so a household that renamed one
        is shown their word and not the curated one. Migration `c1f8a7e3d240`
        applies it to a database being upgraded and `backup._repair_seeded_tags`
        applies it to one being restored. Nothing renames a tag through the ORM
        today, and this is here so that whoever adds that route does not have to
        know: `Collection._fold_the_name` is the same shape, for the reason its
        docstring gives, that a derivation either writer could forget is a
        derivation that will eventually be forgotten.

        **`self.name is not None` is what makes this safe on an insert, not
        defensive noise.** SQLAlchemy assigns constructor kwargs in the order
        given, and `seed_tags()` writes `Tag(key=..., name=...)`, so the key is
        already set when the name is first assigned. Without that clause this
        validator would clear the key off every seeded row as it was created,
        and the vocabulary would ship unkeyed.

        A Core insert never fires this. Both of them (`backup.restore` and the
        migration) decide the key themselves, which is why that is correct here
        rather than a gap.

        **Three paths skip it, not one, and the other two have no backstop.**
        `Query.update()` and `Session.bulk_update_mappings` write straight to
        the table without instantiating the row, so a bulk rename through either
        would leave a key describing the name the tag used to have, and the
        display would put the seeded word back over the one the member chose.
        `Collection._fold_the_name` has `uq_collections_name_folded` catching
        what slips past it; this has nothing equivalent, because `uq_tags_key`
        enforces one row per key and cannot enforce that the key matches the
        name: that is a fact about `PREDEFINED_TAGS`, which is a list only the
        app has. Neither caller exists today (grepped). Whoever writes the first
        one clears the key in the same statement.
        """
        if self.key is not None and self.name is not None and name != self.name:
            self.key = None
        return name


#: The longest username a local account may hold, in characters.
#:
#: **One home, because the value had six copies and none of them was reachable
#: from here.** `schemas/user.py` wrote the number at six fields,
#: `auth_backends._free_username` truncated against it and
#: `auth_backends._PROXY_USERNAME` bounded its repeat against it, so widening
#: the column would have left every one of them behind with nothing red.
#: `TestEveryTextCeilingComesFromTheColumn` is what reports the schema half
#: now; the other two are structural, deriving from this name rather than
#: repeating its value.
#:
#: A revision installs the literal rather than importing this, for the reason
#: every revision here gives.
USERNAME_MAX = 50

#: SHA-256 written in hex, which is what `users.kosync_key_digest` holds,
#: and `users.lcp_passphrase_digest` too.
KOSYNC_KEY_DIGEST_HEX = 64

#: A UUID in its text form: what `users.lcp_member_id` holds.
LCP_MEMBER_ID_LENGTH = 36

#: The longest hint an LCP passphrase may carry. A reader shows it in a prompt.
LCP_HINT_MAX = 200


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    username: Mapped[str] = mapped_column(String(USERNAME_MAX), unique=True, index=True, nullable=False)
    # Nullable since accounts authenticated by LDAP or by an upstream proxy
    # have no local password. Storing a dummy hash instead would leave a
    # credential that looks usable and is not.
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    # Which backend vouched for this account. Kept so a directory account is
    # never accidentally treated as one with a local password, and so the
    # member list can show where people come from.
    auth_source: Mapped[str] = mapped_column(
        String(20), nullable=False, default=AuthMode.LOCAL, server_default=AuthMode.LOCAL.value
    )
    # An account an admin created for testing, with a password the admin set.
    #
    # Two rules hang off this flag, and neither is expressible any other way.
    # It is the **only** thing an admin may exchange a password for a session
    # on (`is_switch_target`), so a directory-backed member can never be one.
    # And `upsert_directory_user` refuses to adopt a row carrying it: matching
    # on username alone, a directory identity named like a test account would
    # otherwise inherit its books, loans and notes.
    #
    # A column rather than "auth_source is local", because a local account
    # from before this deployment moved to a directory is also local, belongs
    # to a real person, and must not become either of those things.
    is_test_account: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    # Where a reminder addressed to this member would go. Nullable, and NULL is
    # every row on upgrade: no address means the household mailbox, which is the
    # only mode the mail sender has, so the column changes nothing until
    # somebody fills a field in.
    #
    # **Deliberately NOT on `UserOut`**, for the same reason the three
    # appearance columns are not: that schema is served inside every book
    # payload and the member list, so a field on it is disclosed to every member
    # who can see a book. An address reaches the four routes named in
    # `routers/users.py` and nothing else: **not the mailer**, which still takes
    # its recipients from `overdue_mail_to`, so filling this in changes no
    # behaviour. `tests/test_house_rules.py::TestAnAddressIsServedOnlyWhereItIsNamed`
    # is what keeps that true rather than intended, and its reader pass is what
    # would fail the moment the mailer did read it.
    #
    # 320 is the RFC 5321 maximum for a path, and `mailer.MAX_ADDRESS` is the
    # same number. A literal rather than that constant because importing it
    # here is an import cycle: `mailer` imports `settings_store`, which imports
    # this module. So the two are tied by a test instead,
    # `tests/test_schema.py::TestAnAddressPerMember::test_the_column_is_as_wide_as_the_rule_allows`,
    # and SQLite enforces neither: the width is applied before the write, at
    # `schemas/user.py` and `auth_backends._directory_email`.
    #
    # Who owns the value is `auth_backends.directory_owns_email`, not this
    # column: under a directory configured to carry an address the directory
    # writes it on every sign in, exactly as it re-applies `is_admin`. That
    # function is the one place the question is answered; three call sites in
    # two modules ask it.
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)

    # ── Appearance ────────────────────────────────────────────────────────
    # Three columns here rather than a `user_preferences` table. They are a
    # one-to-one with no history, no cardinality and no lifecycle of their
    # own: a side table would buy a join on every read and a nullable row that
    # every account creation path has to remember to make, including the two
    # that create shadow accounts on the fly. Columns default to NULL, so a
    # directory account gets them for free.
    #
    # NULL means "this member has not chosen", not a value. The frontend then
    # follows the system for the mode, uses the default palette, and picks a
    # different wallpaper every visit, which is the behaviour this app had
    # before anything was stored at all.
    #
    # Deliberately NOT on `UserOut`. That schema is served inside book
    # payloads and the member list, so putting appearance on it would show
    # every member what every other member's library looks like.
    appearance_palette: Mapped[str | None] = mapped_column(String(30), nullable=True)
    appearance_mode: Mapped[str | None] = mapped_column(String(10), nullable=True)
    appearance_wallpaper: Mapped[str | None] = mapped_column(String(30), nullable=True)

    # ── Scheduled reports ─────────────────────────────────────────────────
    # Which report mails this account opted in to, one per `ReportKind`
    # (ticket 908). Off until the admin turns one on (owner, Q222): a report is
    # mail nobody asked for until they ask. Columns for the appearance
    # columns' reason. Read for admins alone (`reports.recipients`), so an
    # account that stops being an admin keeps its switches and gets nothing.
    report_monthly: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    report_weekly: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    report_yearly: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")

    # ── Verification ──────────────────────────────────────────────────────
    # That **an** address on this account was shown to belong to whoever holds
    # it, and who said so. Read on the sign in path, which is why the settled
    # answer is a column rather than a join: `settings_store` decides whether
    # the policy applies, and this decides whether this row satisfies it.
    #
    # **Not a claim about the current value of `email`.** The four routes in
    # `routers/users.py` write that column and touch none of these, so a member
    # who confirmed at registration and afterwards typed a different address is
    # still confirmed. That is deliberate: the policy asks somebody opening an
    # account here to prove they hold a mailbox, and clearing the stamp on an
    # edit would lock a member out over a typo, under a rule that says an
    # unconfirmed account may do nothing.
    #
    # **NULL means unverified and every row the migration touched is NOT null.**
    # An account created before the policy existed was made under a policy that
    # asked nothing, and backfilling it as unverified would lock a household out
    # of its own catalogue on an upgrade. The same reasoning stamps an account
    # created while the switch is off: verification is decided when the account
    # is made, so turning the switch on gates new accounts and never strands an
    # existing member. What it therefore cannot do is retroactively require
    # verification of accounts already here, which is stated rather than fixed:
    # the admin override is how an admin acts on one of those.
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # A `VerificationProvenance`. Explicit rather than inferred from which other
    # column is null, for the reason `AuthorityProvenance` gives: the question
    # this exists to answer is whether a checked list has quietly become an
    # asserted one, and it has to be answerable by reading one value.
    email_verification_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # The admin who asserted it, and null for every other provenance. No check
    # constraint pairing the two: adding one to `users` forces a batch rewrite
    # of a table that now carries this self referential foreign key, and a
    # rewrite is a larger risk than the rule is worth. `accounts` is the one
    # writer and `tests/test_accounts.py` is the enforcement.
    email_verified_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=True
    )

    # The live verification code, hashed, and when it stops working. One at a
    # time per account, so these are columns rather than a table: the same
    # argument the appearance columns carry, a one to one with no history and no
    # cardinality. A second request replaces the first, which is what makes
    # "resend" mean resend rather than queue.
    #
    # bcrypt, like a password and unlike a mailed link's token: a code short
    # enough to read down a telephone needs a slow hash, and it is found by the
    # username beside it rather than by an indexed digest.
    verification_code_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    verification_code_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # ── Session revocation, for this account alone ────────────────────────
    #
    # Every token issued before this instant is refused. `SettingKey.TOKEN_EPOCH`
    # is the same idea for the whole library and is what a restore bumps; this is
    # the one account's, because a password reset must not sign the household out.
    #
    # It is the half of an admin confirmed reset that a member cannot miss. A
    # reset that left the member's live session working would be indistinguishable
    # from a quiet takeover until their next sign in, which under a week long
    # token is a week.
    #
    # Compared against the token's `iat`, and **both sides carry sub second
    # precision**: rounded to whole seconds the rule has a hole either way, and
    # `accounts.session_is_live` states which and why rather than the reasoning
    # being restated here.
    sessions_valid_from: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # ── KOReader progress sync ────────────────────────────────────────────
    #
    # The member's sync password, as SHA-256 of what a device sends, and when
    # it was minted. Null when they have none, which refuses every device.
    # `kosync.py` says why a fast hash is enough here and a password's is not.
    #
    # Columns rather than a table for the reason the appearance columns give:
    # one at a time, no history, and minting a second replaces the first.
    # **Deliberately NOT on `UserOut`**, like the address: that schema is
    # served inside every book payload.
    kosync_key_digest: Mapped[str | None] = mapped_column(String(KOSYNC_KEY_DIGEST_HEX), nullable=True)
    kosync_key_set_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # ── Readium LCP (experimental) ────────────────────────────────────────
    #
    # The passphrase a member's LCP licences open with, as the hex SHA 256 the
    # basic profile takes as its user key, and the hint a reader shows beside
    # its prompt (owner, Q166). **The digest opens every licence issued under
    # it**, so it is as secret as the passphrase: never served, never logged,
    # though the admin backup carries it, as it carries every `users` column.
    # `lcp_member_id` is the opaque id a licence names the member by: random,
    # drawn when the first passphrase is set, so the library's License Server
    # never learns an account id. `lcp_licences.py` writes all three, the
    # digest and the hint together. Columns, and **not on `UserOut`**, for the
    # sync password's reasons above.
    lcp_member_id: Mapped[str | None] = mapped_column(
        String(LCP_MEMBER_ID_LENGTH), nullable=True, unique=True, index=True
    )
    lcp_passphrase_digest: Mapped[str | None] = mapped_column(String(KOSYNC_KEY_DIGEST_HEX), nullable=True)
    lcp_passphrase_hint: Mapped[str | None] = mapped_column(String(LCP_HINT_MAX), nullable=True)

    books_added: Mapped[list[Book]] = relationship("Book", back_populates="added_by")
    user_books: Mapped[list[UserBook]] = relationship("UserBook", back_populates="user")
    loans_received: Mapped[list[Loan]] = relationship(
        "Loan", foreign_keys="Loan.loaned_to_user_id", back_populates="loaned_to"
    )
    loans_given: Mapped[list[Loan]] = relationship(
        "Loan", foreign_keys="Loan.loaned_by_user_id", back_populates="loaned_by"
    )


#: How wide each of the Book's own text columns is.
#:
#: Named rather than written as a literal inside `String(...)` because a second
#: module now has to agree with them. `catalogue.Record` bounds what a catalogue
#: asserted against the column that will store it, and a ceiling it derived from
#: a literal it could not see would be a fact stored twice.
#: `tests/test_catalogue.py::TestARecordAgreesWithTheColumnsItFeeds` recomputes
#: each one from `BOOK_COLUMNS` rather than restating it.
#:
#: **`AUTHOR_LINE_MAX` is not `authors.AUTHOR_NAME_MAX`.** That one bounds a
#: single person's name (300); this bounds the whole credit line, which is every
#: person `authors.split_authors` will later separate.
TITLE_MAX = 500
SUBTITLE_MAX = 500
AUTHOR_LINE_MAX = 500
PUBLISHER_MAX = 255
LANGUAGE_MAX = 10
COVER_URL_MAX = 500
SERIES_NAME_MAX = 255
GOOGLE_BOOKS_ID_MAX = 50
ISBN_MAX = 20

#: Three more, added 2026-09-16 because their columns had none and the schema
#: bounded them with bare numbers instead.
#:
#: **`LOCATION_MAX` and `PURCHASE_SOURCE_MAX` are both 120 and are two
#: constants**, because they bound two different facts that happen to agree
#: today. A shelf mark and the name of a shop have nothing to do with each
#: other, and one constant would mean widening either one silently widened the
#: other. `BORROWER_NAME_MAX` below is a third 120 and a third fact.
LOCATION_MAX = 120
PURCHASE_SOURCE_MAX = 120
#: A copy's own call number (`Book.call_number`), as wide as a class number
#: (`CLASSIFICATION_NUMBER_MAX`), since it stands in for one on the label.
CALL_NUMBER_MAX = 120
#: Its stored filing key (`Book.call_number_key`): the number grown by at most
#: what a filing rule adds, as `CLASSIFICATION_SORT_KEY_MAX` is.
CALL_NUMBER_KEY_MAX = CALL_NUMBER_MAX + filing.MAX_KEY_GROWTH
#: Which volume or part a copy is (`Book.volume`): a short mark such as
#: `Bd. 3` or `Disc 2`, never a title, so far narrower than a call number.
VOLUME_MAX = 60
#: The alert on a copy (`Book.alert`): one line the desk reads at the scan,
#: such as `Check the map is in the pocket`, a sentence rather than a note.
ALERT_MAX = 200
#: What goes out with a copy (`Book.materials`): one line such as `1 CD, 1 map`.
MATERIALS_MAX = 200
#: ISO 4217, which is three letters and will not become four. **`_LENGTH`, not
#: `_MAX`**: this is the one of these that bounds both ends, so a field naming it
#: writes `min_length` and `max_length` from it and a `_MAX` name would
#: contradict its own use on the line where the fact is exactness.
CURRENCY_LENGTH = 3
#: A longer name is a paste, not a person. `loans.loaned_to_name` rather than a
#: Book column, and here because this is where a column's width is named: it
#: lived in `schemas/loan.py` documented as matching the ORM, which is 304's
#: direction reversed and is how a schema and a column come to disagree.
BORROWER_NAME_MAX = 120
#: The widths of a patron's columns, each its own fact for the reason
#: `LOCATION_MAX` gives. The surname and the given names are each a borrower's
#: name, so they share that width by naming it rather than by repeating the
#: number, and a single name split in two always fits.
PATRON_NAME_MAX = BORROWER_NAME_MAX
#: Room for `Patron.surname_folded` and `Patron.given_names_folded`, which
#: `fold_patron_name` can lengthen. Over every code point but the surrogates,
#: one grows to at most 18 (U+FDFA, a ligature NFKD spells out as a phrase),
#: which `test_models.py` sweeps for. Postgres enforces a VARCHAR length, so
#: a wider fold would be a 500 there.
PATRON_NAME_KEY_MAX = PATRON_NAME_MAX * 18
#: What a scanner reads off a card, or a person types from one. Koha's
#: `cardnumber` is 32 wide, and nothing a library prints is longer.
PATRON_CARD_NUMBER_MAX = 32
PATRON_PHONE_MAX = 40
PATRON_STREET_MAX = 120
PATRON_HOUSE_NUMBER_MAX = 20
PATRON_POSTCODE_MAX = 20
PATRON_CITY_MAX = 80
#: A patron category's name: "Child", "Reduced, benefit". A label in a picker.
PATRON_CATEGORY_NAME_MAX = 40
#: Room for `PatronCategory.name_folded`: full case folding turns one code
#: point into at most three, so three times the name is the worst case.
PATRON_CATEGORY_KEY_MAX = PATRON_CATEGORY_NAME_MAX * 3
#: A field an admin defines for every patron (ticket 880): "School", "Date
#: of birth". A label beside a box, so a category's width.
PATRON_FIELD_NAME_MAX = PATRON_CATEGORY_NAME_MAX
PATRON_FIELD_KEY_MAX = PATRON_CATEGORY_KEY_MAX
#: One value of such a field: a line, not a note.
PATRON_FIELD_VALUE_MAX = 200
#: How many fields a library defines: a form, not a database of its own.
PATRON_FIELDS_MAX = 30
#: The bounds on an overdue rule, each wide enough for any library and narrow
#: enough to refuse a typo: an amount per period of a thousand euros, a cap of
#: a hundred thousand, a month of grace. Read by `ck_fee_rules_*` and by the
#: schemas, so the route and the column refuse past the same number.
FEE_AMOUNT_MAX_MINOR: Final = 100_000
FEE_CAP_MAX_MINOR: Final = 10_000_000
FEE_GRACE_DAYS_MAX: Final = 30
#: The balance at which the desk is asked first, read from a setting.
FEE_BLOCK_MAX_MINOR: Final = 10_000_000
#: The widths of a harvest run's own columns. The repository address shares
#: `BASE_URL_MAX`'s number, the width every typed address here has, and is its
#: own constant because the settings field that names it is a different door.
HARVEST_BASE_URL_MAX = 255
#: An OAI-PMH `setSpec` is a colon separated path of short labels; no
#: repository the ticket names serves one near this wide.
HARVEST_SET_SPEC_MAX = 255
#: `marcxml` and `oai_dc` are what a harvest asks for. Free text rather than an
#: enum, because a repository names its own formats.
HARVEST_METADATA_PREFIX_MAX = 32
#: An OAI-PMH record identifier is a URI, usually `oai:<host>:<local id>`. One
#: wider is not kept, and its record is then matched as a file's record is.
HARVESTED_IDENTIFIER_MAX = 255
#: A catalogue's key, `catalogue_targets.source`: a `CatalogueSource` value or
#: `added_` plus eight lower hex. Named once because a record's
#: `record_typed_catalogue` names that row and so is that width, and the request
#: that files it is bounded by the same fact.
CATALOGUE_SOURCE_MAX = 32
#: The widest resumption token a run keeps, which `harvester.MAX_TOKEN_LENGTH`
#: names: a wider one is refused while the run reads it, so every token a row
#: stores fits. A real token is an offset or a cursor, a few dozen characters.
HARVEST_RESUMPTION_TOKEN_MAX = 2_000


#: The free text columns of `books` where a blank string and a null would
#: otherwise be two spellings of "nothing here". An ORM write and a restore
#: both store a blank as null (`blank_as_none`), so a clear and a field never
#: set are one value. `title` is not here:
#: its column refuses null, and `min_length` is its rule.
BLANK_IS_NULL: Final[tuple[str, ...]] = (
    "subtitle",
    "author",
    "publisher",
    "description",
    "series_name",
    "contents_note",
)


def blank_as_none[T](value: T) -> T | None:
    """`None` for a string that is empty or whitespace only, anything else unchanged.

    **Only an all whitespace value changes.** A value with text in it keeps its
    surrounding spaces: trimming it would be a second rule nobody asked for, and
    a field a Member typed is theirs to the character.

    Whitespace is `str.strip`'s, so the Alembic revision that nulled the stored
    blanks (`d3f8a1c6b250`) tests the same characters this does. Anything that
    is not a string passes through: the request bodies call this as a
    `mode="before"` validator, where pydantic then refuses it by name.

    Four callers hold one rule: `Book._a_blank_is_null` for every ORM write,
    the request bodies (so a blank wider than the column is null rather than a
    422), `backup._parse_row` for a restore's Core insert, and
    `evidence.is_empty`, so a catalogue record's blank is a gap on the same
    terms as a request's.
    """
    if isinstance(value, str) and not value.strip():
        return None
    return value


#: **A harvested Book is nobody's, and public.** A row naming a harvest has no
#: adder and is never private (owner's decision on issue #177, 2026-11-20).
#:
#: An ownerless private row is seen by nobody, admins included, because
#: `visible_to`'s ownership arm compares a null; so a harvest that wrote one
#: would lose the record without an error. The CHECK is what makes that
#: unstorable by every writer, a restore and the next import included.
#: **At most one, not exactly one**: a Book with neither an adder nor a harvest
#: already exists by design ("A Book with no adder goes to an admin" in
#: `docs/decisions.md`), so a rule refusing both null would refuse those rows.
#:
#: One spelling for both engines: `NOT` over a boolean is a boolean on
#: Postgres and `NOT 0` is `1` on SQLite, where `= 0` would be a type error on
#: the first. `is_private` is `NOT NULL`, so no third value reaches the `NOT`.
HARVESTED_IS_NOBODYS_AND_PUBLIC_SQL = "harvest_id IS NULL OR (added_by_user_id IS NULL AND NOT is_private)"


def harvested_is_nobodys_and_public(
    harvest_id: int | None, added_by_user_id: int | None, is_private: bool
) -> bool:
    """Whether these three columns are a row the constraint above stores.

    The Python reading of `HARVESTED_IS_NOBODYS_AND_PUBLIC_SQL`, clause for
    clause, asserted against it row by row in `tests/test_models.py` rather than
    read beside it, for `names_exactly_one_borrower`'s reason.
    """
    return harvest_id is None or (added_by_user_id is None and not is_private)


def datestamp_now() -> datetime:
    """Now, as naive UTC to the second. Stored to the second so a write's order
    is kept; `oai.py` serves only the day (owner's decision on ticket 176)."""
    return datetime.now(UTC).replace(tzinfo=None, microsecond=0)


class Harvest(Base):
    """One run of the OAI-PMH harvester: which repository, which set, when.

    **What a harvested Book points at instead of an owner.** The run is the
    actor, so the Book says what happened to it: it came from this repository
    on this day. Not a `users` row, because every sign in resolves a `users`
    row by username, so a proxy or LDAP identity of the same name would adopt
    it with every Book it held.
    Nothing here has a username, a hash or a session, so nothing can sign in
    as it.

    `run_by_user_id` is who pressed the button, an audit fact and never an
    owner: no rule reads it to decide who may see or change a Book.
    """

    __tablename__ = "harvests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    base_url: Mapped[str] = mapped_column(String(HARVEST_BASE_URL_MAX), nullable=False)
    set_spec: Mapped[str | None] = mapped_column(String(HARVEST_SET_SPEC_MAX), nullable=True)
    metadata_prefix: Mapped[str] = mapped_column(String(HARVEST_METADATA_PREFIX_MAX), nullable=False)
    # Deliberately not indexed, like `loans.loaned_by_user_id`: nothing queries
    # by it, and there is no delete account path whose child check it would
    # speed up.
    run_by_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    records_seen: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    records_added: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    # Null on a run recorded before the column, which no resume reads: such a
    # run kept no resumption point either.
    metadata_format: Mapped[HarvestFormat | None] = mapped_column(
        DegradingEnum(HarvestFormat, 20), nullable=True
    )
    # **Where the run stopped, kept so the next run can carry on from there.**
    # `resume_skip` is null on a run that read the repository to its end, and
    # set on one a cap, the deadline or a busy repository cut short: the
    # records of the page `resume_token` asks for that this run already read.
    # A null token with a skip is the run's first request, cut inside its first
    # page. `harvester.Resume` is the pair, and `docs/decisions.md`, *A
    # truncated harvest carries on as a new run*, says why a new row.
    resume_token: Mapped[str | None] = mapped_column(String(HARVEST_RESUMPTION_TOKEN_MAX), nullable=True)
    resume_skip: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The run this one carried on from, or null for a run from the start.
    # **No foreign key, deliberately**: `backup.restore` inserts a table's rows
    # in the order the archive holds them, which nothing orders, so a key into
    # this same table could refuse a restore whenever a later run came first.
    # Nothing reads it to decide anything; it is the audit fact that this run's
    # counts start part way through the repository.
    continues_harvest_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class ImportBatch(Base):
    """One CSV or MARC file import that created Books, so an admin can trash them together.

    **Written with the first Book the import creates, never before**, so an
    import that only matched writes no row: there is nothing of it to undo.
    `books.import_batch_id` names it on each created Book and on no matched
    one, since trashing a Book the import only filled gaps in would throw away
    a record that was here before it. A harvest is not a batch: its run is
    `harvests`, which its Books already name.

    `books_added` is the count at the import's commit, an audit fact: a Book of
    the batch trashed or purged since leaves it as it was.
    """

    __tablename__ = "import_batches"
    # Bounded to the two origins a batch is written for, so a restored row
    # holding any other value is refused at the insert rather than read back:
    # the column is not nullable, so a degrade would have nowhere to land.
    # `excluding` names every other member, so a member added to `RecordOrigin`
    # leaves the installed list as it is.
    __table_args__ = (
        CheckConstraint(
            _enum_check(
                "origin",
                RecordOrigin,
                excluding=tuple(
                    member
                    for member in RecordOrigin
                    if member not in (RecordOrigin.CSV_IMPORT, RecordOrigin.MARC_IMPORT)
                ),
            ),
            name="ck_import_batches_origin",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    #: `RecordOrigin.CSV_IMPORT` or `RecordOrigin.MARC_IMPORT`, the value the
    #: batch's Books carry in `record_origin`.
    origin: Mapped[RecordOrigin] = mapped_column(DegradingEnum(RecordOrigin, 20), nullable=False)
    # Not indexed, for `harvests.run_by_user_id`'s reason: nothing queries by it.
    run_by_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    books_added: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


#: A record set's name, as a collection's: a heading read down a list.
RECORD_SET_NAME_MAX: Final = COLLECTION_NAME_MAX
#: Room for `RecordSet.name_folded`, for `COLLECTION_KEY_MAX`'s reason.
RECORD_SET_NAME_KEY_MAX: Final = RECORD_SET_NAME_MAX * 2
#: Who ships the set, as free text: `OverDrive`, `Springer Nature`.
RECORD_SET_VENDOR_MAX: Final = 120
#: What the public record of a set Book says beside its links: who may use it and how.
RECORD_SET_NOTE_MAX: Final = 1000
#: A vendor's control number, `001` as the vendor wrote it (`books.record_set_key`).
RECORD_SET_KEY_MAX: Final = 128
#: A load file's name as it was sent or as it sits in the operator's folder.
RECORD_SET_FILE_NAME_MAX: Final = 255
#: A SHA-256 digest as lower case hex.
SHA256_HEX: Final = 64

#: **A Book is licensed exactly when it belongs to a set** (owner Q325), both
#: ways, so no ownership edit and no restored archive makes a licensed Book
#: outside a set or an owned copy inside one. `licensed` is a literal rather than
#: an `_enum_check` list: one member, compared, not a list of them.
LICENSED_IS_A_SETS_SQL: Final = f"(record_set_id IS NULL) = (ownership <> '{OwnershipStatus.LICENSED.value}')"

#: **A set Book is nobody's, public, and of no harvest or file import**, as a
#: harvested Book is (`HARVESTED_IS_NOBODYS_AND_PUBLIC_SQL`): the set is its
#: actor. Kept apart from an import batch (lead default on ticket 896), so
#: undoing a file import never trashes a vendor's record. Who may see it is the
#: set's switches, read by `Shelf`, never `is_private`.
RECORD_SET_IS_NOBODYS_SQL: Final = (
    "record_set_id IS NULL OR (added_by_user_id IS NULL AND NOT is_private"
    " AND harvest_id IS NULL AND import_batch_id IS NULL)"
)


class RecordSet(Base):
    """A vendor's named set of licensed ebook records (ticket 896, owner Q209).

    **The actor of its Books, as a harvest is of its own**: a set Book names
    its set in `books.record_set_id` and has no adder. Each Book is matched by
    `books.record_set_key`, the record's `001`, within its set only.

    **Three switches, all off by default, and nested** (owner Q381): `published`
    shows the set's Books in the public catalogue, and `sru` and `oai` each
    hand them out at that door only while `published` is on
    (`ck_record_sets_doors_nested`), so no machine door discloses a record the
    library's own catalogue hides.

    The name is unique case insensitively, on a stored fold, for
    `Collection`'s reason; `fold_collection_name` is the one fold.
    """

    __tablename__ = "record_sets"
    __table_args__ = (
        Index("uq_record_sets_name_folded", "name_folded", unique=True),
        CheckConstraint("published OR NOT (sru OR oai)", name="ck_record_sets_doors_nested"),
        # A deleted set's id is never given to another, for `collections`'
        # reason: a load row or an archive naming the old id would name the new set.
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(RECORD_SET_NAME_MAX), nullable=False)
    name_folded: Mapped[str] = mapped_column(String(RECORD_SET_NAME_KEY_MAX), nullable=False)
    vendor: Mapped[str | None] = mapped_column(String(RECORD_SET_VENDOR_MAX), nullable=True)
    published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    sru: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    oai: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    public_note: Mapped[str | None] = mapped_column(String(RECORD_SET_NOTE_MAX), nullable=True)
    # Provenance, like `Collection.created_by_user_id`, and read by nothing but
    # the archive. Marked, so a read added later is refused by
    # `TestProvenanceColumnsAreNeverRead` rather than cleared because the name
    # is shared. Not indexed, for `harvests.run_by_user_id`'s reason: nothing
    # queries by it.
    created_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        info={"provenance": "models.RecordSet"},
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    @validates("name")
    def _fold_the_name(self, _key: str, name: str) -> str:
        """Keep `name_folded` in step with every ORM write of `name`, as
        `Collection._fold_the_name` does; `backup._fold_name` derives it for a
        Core insert, keyed on the column."""
        self.name_folded = fold_collection_name(name)
        return name


class RecordSetLoad(Base):
    """One file read into a record set: its kind, where it came from, how far it got.

    **`position` is the resume point** (owner Q382): a load is applied in
    steps, each committing the records it reached, so a step cut short by its
    time budget or a restart carries on from here. `file_sha256` is what a
    continuation checks, so a changed file is never read on from a position
    measured in another. `finished_at` is null on a load cut short, and such a
    load withdraws nothing.

    `run_by_user_id` is who pressed the button, an audit fact, as on `harvests`.
    """

    __tablename__ = "record_set_loads"
    __table_args__ = (
        CheckConstraint(_enum_check("kind", RecordSetLoadKind), name="ck_record_set_loads_kind"),
        CheckConstraint(
            _enum_check("serialisation", RecordSetSerialisation), name="ck_record_set_loads_serialisation"
        ),
        CheckConstraint(
            _enum_check("charset", RecordCharset, nullable=True), name="ck_record_set_loads_charset"
        ),
        CheckConstraint(_enum_check("source", RecordSetSource), name="ck_record_set_loads_source"),
        CheckConstraint(
            "position >= 0 AND records_seen >= 0 AND added >= 0 AND updated >= 0"
            " AND withdrawn >= 0 AND refused >= 0",
            name="ck_record_set_loads_counts",
        ),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    # Indexed: "the loads of this set" is the set page's list, and the delete's cascade.
    record_set_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("record_sets.id", name="fk_record_set_loads_record_set_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[RecordSetLoadKind] = mapped_column(String(10), nullable=False)
    serialisation: Mapped[RecordSetSerialisation] = mapped_column(String(10), nullable=False)
    # What an ISO 2709 file is converted from; null on MARCXML, whose text is
    # already decoded, and where the leader is trusted.
    charset: Mapped[RecordCharset | None] = mapped_column(String(10), nullable=True)
    source: Mapped[RecordSetSource] = mapped_column(String(10), nullable=False)
    file_name: Mapped[str] = mapped_column(String(RECORD_SET_FILE_NAME_MAX), nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(SHA256_HEX), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    run_by_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    records_seen: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    added: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    updated: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    withdrawn: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    refused: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class Instance(Base):
    """What a Book is a copy of: the description every item of it shares.

    **An item is a `Book` row and this is its instance**: two paperbacks of one
    title are two items of one instance (`docs/data-model.md`, *Instances and
    items*). The columns are the ones `book_columns.DESCRIBED_BY_THE_INSTANCE`
    names, and each stays reachable as `Book.<name>` through `_described`, so a
    writer sets `book.author` and reaches every sibling.

    **No privacy of its own, and no adder.** An instance is visible to whoever
    sees one of its items, which is why every read joins it through `Shelf` and
    the privacy guard in `tests/test_shelf.py` covers this table: a query over
    it alone publishes every private item's description.

    **Never empty.** `_sweep_described_by_nothing` deletes it in the flush that
    takes its last item away; trashing the last item leaves it, so a restore
    from the trash needs nothing.
    """

    __tablename__ = "instances"
    # An instance's id names its cover file on disk and nothing else: every URL
    # names a copy (owner, Q225), so this counter and the Books counter overlap
    # freely and nothing raises one past the other.
    __table_args__ = ({"sqlite_autoincrement": True},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # **Not unique**, and nullable: a hand added book carries none. An all
    # private copy group of several adders split into one instance each at the
    # upgrade, sharing the group's ISBN (owner, Q209), so the rule is the add
    # door's, which refuses an ISBN a Book already holds
    # (`routers/books._free_the_isbn`), and a race past it is accepted (owner,
    # Q212). Indexed because that door looks it up on every add.
    isbn: Mapped[str | None] = mapped_column(String(ISBN_MAX), nullable=True, index=True)
    # Indexed because it is the default sort for every listing and export.
    title: Mapped[str] = mapped_column(String(TITLE_MAX), nullable=False, index=True)
    subtitle: Mapped[str | None] = mapped_column(String(SUBTITLE_MAX), nullable=True)
    author: Mapped[str | None] = mapped_column(String(AUTHOR_LINE_MAX), nullable=True)
    publisher: Mapped[str | None] = mapped_column(String(PUBLISHER_MAX), nullable=True)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: The contents note, MARC `505`: what the volume holds, as one line of text
    #: (`marc_fields.Fields.contents_note`). `Text` and bounded by
    #: `DESCRIPTION_MAX` at the schema, for the reason that constant gives.
    contents_note: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Enrichment fields, filled on demand from Google Books, which carries them
    # far more often than Open Library does. `categories` is the one the
    # ordinary add writes, since `POST /api/books` accepts a subject list. It is
    # deliberately NOT the Tag system, whoever supplied it: tags are a small
    # curated vocabulary the library chooses from, these are whatever a
    # publisher or a member asserted, and nothing is minted from them.
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    language: Mapped[str | None] = mapped_column(String(LANGUAGE_MAX), nullable=True)
    categories: Mapped[str | None] = mapped_column(Text, nullable=True)
    google_books_id: Mapped[str | None] = mapped_column(String(GOOGLE_BOOKS_ID_MAX), nullable=True)

    # Series membership. Two columns rather than a `series` table: a series has
    # no attributes of its own here beyond a name, and the questions asked of it
    # ("what else is in this one", "which numbers are missing") are answered by
    # grouping on the name. Indexed because "everything in this series" is a
    # browse action. `series_index` is a float: omnibus editions and novellas
    # really are numbered 2.5.
    series_name: Mapped[str | None] = mapped_column(String(SERIES_NAME_MAX), nullable=True, index=True)
    series_index: Mapped[float | None] = mapped_column(Float, nullable=True)

    # ── Provenance of the record ─────────────────────────────────────────
    #
    # **Two facts, two columns, and they must not be collapsed into one.**
    # `record_origin` answers where the record came from; `record_modified_here`
    # answers whether anything here has touched it since. MARC21's `040`
    # separates the original cataloguing agency (`$a`) from the modifying one
    # (`$d`) for the same reason: a record pulled from the DNB and then hand
    # corrected here is neither purely the DNB's nor purely this library's.
    #
    # **Who writes which**, and `docs/decisions.md` holds the table per site:
    # every create path sets the origin and clears the flag; every write to a
    # column of `book_columns.WORK_FACTS` afterwards sets the flag and keeps the
    # origin (`evidence.touched`). **A refresh is the one exception**: it
    # replaces the record from the catalogue the Book's own ISBN found, so the
    # origin becomes that catalogue and the flag clears. **A merge keeps the
    # survivor's origin**, and sets its flag when the absorb filled a work fact
    # from a losing row. **A copy shares both**: it is the same record about a
    # second object. Both nullable: every surface renders null as unknown.

    #: Where the record came from. A closed set, `enums.RecordOrigin`, behind
    #: `DegradingEnum` so a stored value nobody can name reads as unknown.
    record_origin: Mapped[RecordOrigin | None] = mapped_column(DegradingEnum(RecordOrigin, 20), nullable=True)
    #: Whether anything here changed the record's description since it arrived.
    #: False at every create, true after the first change, null where unknown.
    record_modified_here: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    #: Which typed catalogue the record came from, where `record_origin` is
    #: `TYPED_CATALOGUE` (owner, Q219), and null for every other origin. A key
    #: rather than a copy of the label, so a renamed catalogue is named as it is
    #: now. **Removing that catalogue nulls this and keeps the record**: its
    #: origin still says a typed catalogue, which a member reads as one since
    #: removed, rather than the record going with the row or a dead key standing
    #: here for a key `added._fresh_key` could draw again.
    record_typed_catalogue: Mapped[str | None] = mapped_column(
        String(CATALOGUE_SOURCE_MAX),
        ForeignKey(
            "catalogue_targets.source", ondelete="SET NULL", name="fk_instances_record_typed_catalogue"
        ),
        nullable=True,
    )
    #: The row it names, read for its label alone, never its address. `select`,
    #: so a null key costs no statement and a page pays one per typed catalogue
    #: the session has not loaded, as `Book.added_by` does.
    typed_catalogue: Mapped[CatalogueTarget | None] = relationship("CatalogueTarget", lazy="select")

    #: The shelf cover every item of this instance shows. A cover this app
    #: holds is the file `<instance id>.<ext>`, stored here as `/covers/<instance
    #: id>.<ext>` and never sent so: each item shows it as `/covers/<book
    #: id>.<ext>` (`covers.for_item`), and the route serves it to a caller who
    #: sees that item (`dependencies.book_for_cover`; owner, Q225). The file goes
    #: when the instance does (`_sweep_described_by_nothing`).
    cover_url: Mapped[str | None] = mapped_column(String(COVER_URL_MAX), nullable=True)

    # ── What describes the work beside the columns ───────────────────────
    #
    # Headings, suggested headings, identifiers and links describe the
    # edition, so every copy reads the same set, and `Book.<name>` reads it
    # through the item (`_through_the_instance`). Cascaded: the sweep that
    # deletes an emptied instance takes them with it. Ordered by id, which is
    # insertion order, so a record read twice lists them the same way twice.
    classifications: Mapped[list[Classification]] = relationship(
        "Classification",
        back_populates="instance",
        cascade="all, delete-orphan",
        order_by="Classification.id",
    )
    # No `back_populates`: `PendingHeading` says why it has no `instance`.
    pending_headings: Mapped[list[PendingHeading]] = relationship(
        "PendingHeading",
        cascade="all, delete-orphan",
        order_by="PendingHeading.id",
    )
    identifiers: Mapped[list[BookIdentifier]] = relationship(
        "BookIdentifier",
        back_populates="instance",
        cascade="all, delete-orphan",
        order_by="BookIdentifier.id",
    )
    online_links: Mapped[list[OnlineLink]] = relationship(
        "OnlineLink",
        back_populates="instance",
        cascade="all, delete-orphan",
        order_by="OnlineLink.id",
    )

    @validates(*BLANK_IS_NULL)
    def _a_blank_is_null(self, _key: str, value: str | None) -> str | None:
        """A blank string is stored as null: see `blank_as_none`.

        Here because the MARC, OPDS and CSV importers build a `Book` from a
        record and pass no request body, and each `Book.<name>` they set lands
        on this row. A Core insert does not fire this, so `backup._parse_row`
        calls `blank_as_none` itself.
        """
        return blank_as_none(value)

    @validates("cover_url")
    def _store_covers_over_https(self, _key: str, url: str | None) -> str | None:
        """Every write of this column passes through here, which is the point.

        Google Books serves `imageLinks.thumbnail` over plain http, and an http
        image on an https page is mixed content: blocked by the browser
        whatever the CSP says, so the book gets a cover that is correct in the
        database and invisible in the app. Five paths write this column
        (adding a book, uploading a cover, refreshing metadata, Google
        enrichment, and a merge absorbing the loser's), and fixing it at one of
        them fixes it at one of them.

        **The sixth does not reach here.** `backup.restore` inserts through
        Core rather than the ORM, and `@validates` does not fire on a Core
        insert, so it calls `covers.storable` itself. Anything else that learns
        to bulk-insert books has to do the same.

        Both rules live in `covers.storable`, in the order they have to run.
        See `covers.https_url` for why the upgrade is safe and
        `covers.is_renderable` for what is refused.

        A value that is neither https nor one of our own uploads is dropped
        rather than stored. Silently, and that is the right trade here: there
        is no caller to tell (`BookCreate` already answers one with a 422), and
        the alternative is a column that reaches an `<img src>` holding
        whatever an archive put in it. Logged at WARNING so it is not
        invisible.
        """
        stored = covers.storable(url)
        if url and stored is None:
            logger.warning(
                "Discarded a cover URL that is not renderable: %s",
                logs.host(url),
                extra=logs.event("cover_url.discarded", host=logs.host(url)),
            )
        return stored


def _described(name: str) -> hybrid_property[Any]:
    """`Book.<name>` for a column of `Instance`, read and written through the item.

    **Why every moved column stays on `Book`**: some hundred and ten class level
    references and every `book.title` keep compiling, and the `setattr` by name
    loops in `evidence`, `folding` and `importing` keep working. The SQL side
    is `Instance.<name>`, so a query naming it must join the instance, which
    `Shelf` does by construction; without the join it is a cartesian product,
    which the pytest configuration turns into an error.

    The setter creates the instance on demand, so `Book(title=...)` builds one;
    a second item of an existing instance passes `instance=` instead, or the
    constructor makes it a second description.
    """

    def read(item: Book) -> Any:
        held: Instance | None = item.instance
        return None if held is None else getattr(held, name)

    def write(item: Book, value: Any) -> None:
        setattr(_instance_of(item), name, value)

    def column(_cls: Any) -> Any:
        return getattr(Instance, name)

    # The attribute's key is the getter's name, which `Book.title.key` reads.
    read.__name__ = name
    return hybrid_property(read, write, expr=column)


def _instance_of(item: Book) -> Instance:
    """The item's instance, created on demand for a Book being built."""
    if item.instance is None:
        item.instance = Instance()
    return item.instance


class Book(Base):
    __tablename__ = "books"

    __table_args__ = (
        # **Unique over every row, trashed ones included**, so a restore can
        # never be refused for a code the button says nothing about. Minted
        # codes cannot collide, since each is its row's id; the index is what makes a future writer that
        # could (a typed code, an item table renumbered from 1) fail loudly.
        Index("uq_books_accession", "accession", unique=True),
        # Unique over every row for the same reason: two copies sharing an old
        # number would make a scan of it name both (owner, ticket 830).
        Index("uq_books_existing_number", "existing_number", unique=True),
        # **The live shelf in instance order, so a page of it is read rather
        # than sorted.** SQLite runs with no statistics and answers the live
        # shelf's `deleted_at IS NULL` through `ix_books_deleted_at`, whose
        # equal keys sit in id order: a page ordered by id stops early, and
        # one ordered by instance sorted the whole shelf, once per page of the
        # MARCXML export. Beside it rather than instead of it, because each
        # serves one order. `ANALYZE` and a partial `ix_books_deleted_at` were
        # measured and each left pages slower: ticket 835.
        Index("ix_books_deleted_at_instance_id", "deleted_at", "instance_id"),
        # `backup.restore` inserts through Core, where no Pydantic model and no
        # `@validates` fires, so an archive decides this value. A value outside
        # the enum then raises in `OwnershipStatus(...)` at every read.
        #
        # Constrained rather than degraded because this enum is **closed**: it
        # answers one question, whether the copy is on the shelf, and grows only
        # when that question gains an answer, as withdrawn did. SQLite cannot
        # ALTER a CHECK, so each such member costs a revision rebuilding the
        # table. `_enum_check` is what makes forgetting it fail: this text moves
        # with the enum and the installed DDL does not, and
        # `test_schema.py::TestTheMigrationsAndTheModelsAgree` compares the two.
        #
        # The other half of the bargain is `DegradingEnum`, which is what
        # `format`, `condition` and `lending` take instead: a stray value reads
        # as the default and is logged rather than raising at every read.
        # `user_books.status`, `classifications.scheme` and `tags.category` have
        # neither yet and are exempt by name in `test_house_rules.py`.
        CheckConstraint(
            _enum_check("ownership", OwnershipStatus),
            name="ck_books_ownership",
        ),
        # `HARVESTED_IS_NOBODYS_AND_PUBLIC_SQL` says why.
        CheckConstraint(HARVESTED_IS_NOBODYS_AND_PUBLIC_SQL, name="ck_books_harvested_is_nobodys_and_public"),
        # A set Book is matched by its key, so it carries one, and only a set Book does.
        CheckConstraint(
            "(record_set_id IS NULL) = (record_set_key IS NULL)", name="ck_books_record_set_keyed"
        ),
        # `LICENSED_IS_A_SETS_SQL` and `RECORD_SET_IS_NOBODYS_SQL` say why.
        CheckConstraint(LICENSED_IS_A_SETS_SQL, name="ck_books_licensed_is_a_sets"),
        CheckConstraint(RECORD_SET_IS_NOBODYS_SQL, name="ck_books_record_set_is_nobodys"),
        # **One Book per record of a set, over every row, trashed included**, so
        # a record the vendor withdrew and licenses again restores the Book it
        # had rather than adding a second. Also the index a set's Books are read by.
        Index("uq_books_record_set_key", "record_set_id", "record_set_key", unique=True),
        # **A deleted Book's id is never given to another Book.** Without it
        # SQLite gives an insert `max(rowid) + 1`, so a merge deleting the
        # highest id Book handed its id to the next Book created, and an import
        # that had matched the deleted one wrote its status there and answered
        # 200. Postgres ignores the keyword: its sequence never moves back.
        # Revision 0850786d1753 rebuilt deployed databases with it.
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    # The description lives on the item's instance: `Instance` and `_described`
    # say why each of these is still a name on `Book`.
    isbn: hybrid_property[str | None] = _described("isbn")
    title: hybrid_property[str] = _described("title")
    subtitle: hybrid_property[str | None] = _described("subtitle")
    author: hybrid_property[str | None] = _described("author")
    publisher: hybrid_property[str | None] = _described("publisher")
    year: hybrid_property[int | None] = _described("year")
    description: hybrid_property[str | None] = _described("description")
    contents_note: hybrid_property[str | None] = _described("contents_note")
    page_count: hybrid_property[int | None] = _described("page_count")
    language: hybrid_property[str | None] = _described("language")
    categories: hybrid_property[str | None] = _described("categories")
    google_books_id: hybrid_property[str | None] = _described("google_books_id")
    series_name: hybrid_property[str | None] = _described("series_name")
    series_index: hybrid_property[float | None] = _described("series_index")
    record_origin: hybrid_property[RecordOrigin | None] = _described("record_origin")
    record_modified_here: hybrid_property[bool | None] = _described("record_modified_here")
    record_typed_catalogue: hybrid_property[str | None] = _described("record_typed_catalogue")

    @property
    def record_catalogue_label(self) -> str | None:
        """The label of the typed catalogue the record came from, null once it is removed.

        The label alone: what `BookOut` shows a member, and never the row's address.
        """
        typed = self.instance.typed_catalogue
        return None if typed is None else typed.label

    # Which instance this item is a copy of. Never null: an item with no
    # description would be a row no listing could title. Indexed because "the
    # other items of this one" is asked by the orphan sweep and by the refusal
    # of a private item's description edit. `lazy="joined"` so a Book loaded
    # anywhere brings its description in the same statement; `Shelf` joins it
    # itself and fills this from its own join. `active_history` so a repoint
    # of an expired item still knows the instance it left: without it the old
    # value is never loaded, `_instances_left_by` answers nothing and the spine
    # stamp outlives the move.
    instance_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("instances.id", name="fk_books_instance_id"),
        nullable=False,
        index=True,
        active_history=True,
    )
    instance: Mapped[Instance] = relationship(lazy="joined", innerjoin=True)

    cover_url: hybrid_property[str | None] = _described("cover_url")

    # Where the copy physically is: "living room shelf 3", "loft box 2".
    # Deliberately free text rather than an enum or a table. Nobody knows their
    # own shelf taxonomy before they start, and a wrong vocabulary imposed up
    # front is worse than a slightly untidy one that grows. Indexed so the
    # filter and the distinct-values list stay cheap.
    location: Mapped[str | None] = mapped_column(String(LOCATION_MAX), nullable=True, index=True)

    # Which named part of the shelf this **object** belongs to, or null while
    # it belongs to none.
    #
    # One collection, not many, and that is a product decision rather than a
    # storage one. The splits collections exist for (physical from ebook, kept
    # from sold, one person's shelf from another's) are partitions: a book is
    # in exactly one of each. A join table would answer "which collection is
    # this in" with a list, which every filter, export cell and sort would then
    # need a rule for, and it would be a second tag system with a worse picker.
    # Tags are already the many-to-many axis, and they are where an overlapping
    # label belongs.
    #
    # Per item rather than per instance, for the same reason `location` is:
    # two copies of one title are two objects, and which shelf each lives on is
    # exactly the kind of fact that differs between them. A library with an
    # Ebooks collection and a physical copy of the same title wants them apart,
    # not together.
    #
    # Nullable, with no default collection invented by the migration. An
    # unfiled book is a real and permanent state, like `format` and `lending`
    # being null: a name chosen for somebody by an upgrade is a name in one
    # language that nobody picked, and every library that never wanted the
    # feature would carry it forever.
    #
    # `SET NULL`, never a cascade. Deleting a shelf label must not delete the
    # books on it, and the database is where that is settled: three delete
    # paths would otherwise each have to remember.
    #
    # Indexed because filtering the library by collection is a browse action
    # over the whole catalogue rather than a search.
    collection_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("collections.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # What kind of object this copy is. Nullable rather than defaulted to
    # paperback: a scan cannot tell, and guessing wrong on every imported book
    # is worse than admitting the answer is not known. Indexed because "have we
    # got this on audio" is a filter, not a search.
    format: Mapped[BookFormat | None] = mapped_column(
        DegradingEnum(BookFormat, 20), nullable=True, index=True
    )

    # Whether the library will lend this copy out, or null while nobody has
    # been asked. A standing intention rather than a state: the open `Loan`
    # answers "is it out", and a book can be marked happy to lend while it is
    # at somebody's house. Storing the answer on the loan would mean it only
    # existed while the book was somewhere else.
    #
    # Nullable rather than defaulted, for the reason `format` is: a guess
    # written into every imported book at once is worse than a blank, because
    # nobody re-checks a field that looks filled in. Indexed because "what
    # could we lend the book club" is a filter over the whole catalogue, which
    # is a browse action rather than a search.
    lending: Mapped[LendingWillingness | None] = mapped_column(
        DegradingEnum(LendingWillingness, 20), nullable=True, index=True
    )

    # ── Collector details ────────────────────────────────────────────────
    #
    # Everything below is about this copy as an object rather than about the
    # work, and none of it is ever filled in by a lookup. They live behind a
    # disclosure in the UI so the ordinary add flow stays four fields long.
    #
    # Goodreads is criticised in review after review for having nowhere to put
    # condition or where a book is; the shelf location was already here, this
    # is the other half.

    condition: Mapped[BookCondition | None] = mapped_column(DegradingEnum(BookCondition, 20), nullable=True)

    # **Minor units** (cents), not a decimal. SQLite has no decimal type, and
    # SQLAlchemy's Numeric over it round-trips through a float, which is how a
    # price becomes 12.989999999999999. An integer count of cents cannot do
    # that. The client divides by 100 to display; nothing else knows.
    purchase_price_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Stored per book rather than as one setting, because a book bought on
    # holiday really does have a different currency, and a single library
    # currency would silently relabel it.
    purchase_currency: Mapped[str | None] = mapped_column(String(CURRENCY_LENGTH), nullable=True)

    # A date, not a datetime: nobody knows what time they bought a book.
    purchased_at: Mapped[date | None] = mapped_column(Date, nullable=True)

    # Free text, like `location`, and for the same reason: "the Oxfam on
    # Cowley Road" is a real answer and no vocabulary chosen up front contains
    # it.
    purchase_source: Mapped[str | None] = mapped_column(String(PURCHASE_SOURCE_MAX), nullable=True)

    # How the copy came here, which says what its price means: a donated copy
    # has none, a deposit is not the library's. Null where nobody said. The
    # statistics read it as an added copy's origin (`tallies._origin_of`).
    acquisition: Mapped[Acquisition | None] = mapped_column(DegradingEnum(Acquisition, 20), nullable=True)

    # The accession number: the code on this object's label, which names the
    # copy rather than the book. `accession.py` holds its shape and is its one
    # minting rule; `take_accession` is its one minter, run when a copy comes to
    # be owned, so null means a row that is not owned, or one added before
    # numbering on adding, until the bulk action numbers it. Withheld from every
    # public surface, since it is how the library handles an object rather than
    # a fact about the work. A copy never inherits it, and a merge fills it but
    # never overwrites it: `book_columns.COPY_IDENTITY`.
    accession: Mapped[str | None] = mapped_column(String(ACCESSION_LENGTH), nullable=True)

    # The number the copy already carried, stamped or written in before this
    # app, read by every scan as a second label (`accession.typed_code` is its
    # spelling). A member types it; a merge fills it with a dropped copy's
    # accession number. Withheld from every public surface, as `accession` is.
    existing_number: Mapped[str | None] = mapped_column(String(EXISTING_NUMBER_MAX), nullable=True)

    # This copy's own call number, which its labels and the call number column
    # show in place of the title's class numbers (ticket 870, as Koha's
    # `itemcallnumber`): the one copy shelved apart from its title. Null, the
    # usual case, shows the title's. `BookSort.ddc` and `BookSort.lcc` file the
    # copy by it, through `call_number_key` (owner, Q354).
    call_number: Mapped[str | None] = mapped_column(String(CALL_NUMBER_MAX), nullable=True)

    # What `filing.own_number_key` returned for `call_number`, null with it.
    # Written by `_file_the_own_number` on every ORM write of `call_number` and
    # by `backup._file_the_own_number` on a restore, never typed: a stale key
    # files the copy where its label no longer says (`shelf._shelf_order`).
    call_number_key: Mapped[str | None] = mapped_column(String(CALL_NUMBER_KEY_MAX), nullable=True)

    # Which volume or part of its title this copy is, as a member writes it on
    # the shelf: `Bd. 3`, `Disc 2` (ticket 867, Koha's `enumchron`, an
    # Evergreen part). Free text, ordering nothing and filing nothing: the copy
    # list and the copy panel show it. Null, the usual case, is the whole work.
    volume: Mapped[str | None] = mapped_column(String(VOLUME_MAX), nullable=True)

    # One free text alert and one line of accompanying materials (ticket 853,
    # owner Q392; Koha's `materials`, an Evergreen copy alert), both shown with
    # the copy at every desk scan, the checkout and the return among them, a
    # station's included. So each is written for whoever stands at the scan,
    # the borrower too: about the object, never about a person. Null shows
    # nothing.
    alert: Mapped[str | None] = mapped_column(String(ALERT_MAX), nullable=True)
    materials: Mapped[str | None] = mapped_column(String(MATERIALS_MAX), nullable=True)

    # When a member last confirmed that this copy's spine label, and its item
    # label, came out of the printer: `POST /api/labels/printed` is the one
    # door that sets either, and null means nobody has said so. Stamped on the
    # member's word rather than when the PDF is made, since a jammed or half
    # used sheet is a PDF that never became a label (owner, Q7, 2026-11-26).
    # Two, because a spine is reprinted on reclassification while the item
    # label, which carries the code, stays: `_forget_the_spines` clears the
    # spine stamp when the class number moves (owner, Q48), and nothing clears
    # the item stamp. `book_columns.LABELS_PRINTED` says what a merge does
    # with each.
    spine_label_printed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    item_label_printed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # When a stocktake last saw this copy, naive UTC, or null until one has
    # (ticket 866, owner Q399, Koha's `datelastseen`). A label or a search tick
    # stamps its copy when scanned; a copy an ISBN scan accounted for is stamped
    # at the close, once the walk is reconciled, and never one recorded out
    # (Q189). `routers/stocktakes.py` writes it; `book_columns.SIGHTED` says
    # what a merge does with it.
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    added_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=True, index=True
    )
    # Indexed for the "Recently Added" sort and the per-month statistic.
    added_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    is_private: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # The harvest run this row came from, or null for every row a person or a
    # file import created. Set only on a row the harvest created, never on a
    # matched one, and then the row has no adder and is public: the CHECK in
    # `__table_args__`. Indexed for "what did this run add".
    harvest_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("harvests.id", name="fk_books_harvest_id"), nullable=True, index=True
    )
    # The CSV or MARC import that created this row, or null. Set only on a row
    # the import created, never on a matched one (`ImportBatch`). Indexed for
    # "trash what this import added".
    import_batch_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("import_batches.id", name="fk_books_import_batch_id"),
        nullable=True,
        index=True,
    )
    # The OAI identifier of the record a harvest created this row from, and
    # null on every other row. **What a re-run matches first**
    # (`importing.HarvestKeys`): a record with no ISBN otherwise matches only
    # on title and author, which a cataloguer may have corrected since.
    # Unique only within its repository, which `harvest_id` names, so it is
    # matched together with the run's address. Indexed for that match.
    harvested_identifier: Mapped[str | None] = mapped_column(
        String(HARVESTED_IDENTIFIER_MAX), nullable=True, index=True
    )
    # The vendor's record set this licensed ebook belongs to, and null on every
    # other row (`RecordSet`). **Restricted on delete**: a set is deleted only
    # once its Books are purged, so a delete never strands a licensed Book
    # outside a set, which `ck_books_licensed_is_a_sets` would refuse anyway.
    # Read through `uq_books_record_set_key`, whose leading column it is.
    record_set_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("record_sets.id", name="fk_books_record_set_id", ondelete="RESTRICT"),
        nullable=True,
    )
    # The record's `001` as the vendor wrote it: what a load matches within the
    # set, and only there, since two vendors' numbers can collide.
    record_set_key: Mapped[str | None] = mapped_column(String(RECORD_SET_KEY_MAX), nullable=True)

    # When this book was moved to the trash, or null while it is on the shelf.
    #
    # A delete is the one action in this app that cannot be undone by repeating
    # it, and it is one tap away from every book. Reviews of every competitor
    # here say the same thing: the app does not say what was deleted and offers
    # no way to put it back. So a delete parks the row instead of dropping it,
    # and `visible_to()` is what keeps it out of everything else.
    #
    # Indexed because the trash listing filters on it and the ordinary case
    # (`IS NULL`) is every other query in the app.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)

    #: When what a harvester reads of this record last changed: the OAI-PMH
    #: datestamp, which selective harvesting filters on.
    #:
    #: **Written by `harvest.py` and by no route**: its flush listener moves it on
    #: every write that changes the published record, a child row's included,
    #: so a write path added later cannot forget it. A write to a withheld
    #: column leaves it alone, since a moving datestamp would tell a harvester
    #: that something it cannot see changed. Indexed for the `from` and `until`
    #: range a harvest asks for.
    oai_datestamp: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
        index=True,
    )

    # Whether a copy is physically here. Defaults to OWNED because the ordinary
    # way a book arrives is somebody scanning the barcode on its back cover,
    # which means they were holding it. Rows created by an import default to
    # UNKNOWN instead, since an export proves nothing about the shelf.
    # Indexed: "show me the ones I have not confirmed yet" is the query the
    # whole bulk-confirmation flow is built around.
    ownership: Mapped[OwnershipStatus] = mapped_column(
        String(20),
        nullable=False,
        default=OwnershipStatus.OWNED,
        server_default=OwnershipStatus.OWNED.value,
        index=True,
    )
    # When and why this copy left stock, set while `ownership` is WITHDRAWN and
    # cleared when it is anything else (`Book.change_ownership`), so a withdrawal
    # undone leaves no stale reason behind. The reason is optional: a desk
    # weeding a shelf need not argue each copy.
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    withdrawal_reason: Mapped[WithdrawalReason | None] = mapped_column(
        DegradingEnum(WithdrawalReason, 20), nullable=True
    )

    added_by: Mapped[User | None] = relationship("User", back_populates="books_added")
    collection: Mapped[Collection | None] = relationship("Collection", back_populates="books")
    user_books: Mapped[list[UserBook]] = relationship(
        "UserBook", back_populates="book", cascade="all, delete-orphan"
    )
    # Cascaded like the rest, so purging a book from the trash takes its
    # progress with it rather than leaving rows pointing at nothing.
    progress: Mapped[list[ReadingProgress]] = relationship(
        "ReadingProgress", back_populates="book", cascade="all, delete-orphan"
    )
    loans: Mapped[list[Loan]] = relationship("Loan", back_populates="book", cascade="all, delete-orphan")
    # Cascaded like the loans: a purged book's requests ask for nothing.
    access_requests: Mapped[list[AccessRequest]] = relationship(
        "AccessRequest", back_populates="book", cascade="all, delete-orphan"
    )
    loan_requests: Mapped[list[LoanRequest]] = relationship(
        "LoanRequest", back_populates="book", cascade="all, delete-orphan"
    )
    # Cascaded like the loans: a purged copy is put aside for nobody.
    pickups: Mapped[list[Pickup]] = relationship(
        "Pickup", back_populates="book", cascade="all, delete-orphan"
    )
    tags: Mapped[list[Tag]] = relationship("Tag", secondary=book_tags)
    notes: Mapped[list[Note]] = relationship("Note", back_populates="book", cascade="all, delete-orphan")
    # Cascaded like the notes beside them: purging a book from the trash takes
    # the passages copied out of it, which have no meaning without it.
    quotes: Mapped[list[Quote]] = relationship("Quote", back_populates="book", cascade="all, delete-orphan")
    # Cascaded like the quotes: a passage marked in a purged book marks nothing.
    highlights: Mapped[list[Highlight]] = relationship(
        "Highlight", back_populates="book", cascade="all, delete-orphan"
    )
    # ── What the instance holds beside the columns ──────────────────────
    #
    # The headings, suggested headings, identifiers and links: the instance's
    # own lists (`Instance.classifications`), read and written through the
    # item. **Plain properties, not relationships**, so `append` and `remove`
    # write the one list every sibling reads, and no second relationship
    # claims the same foreign key. **A query names `Instance.<name>`** for a
    # `.any` or a loader option, joined through `Book.instance`: at class
    # level these are properties and have no SQL. Created on demand like a
    # described column, so a Book being built may take its headings first.

    @validates("call_number")
    def _file_the_own_number(self, _key: str, number: str | None) -> str | None:
        """Keep `call_number_key` in step with every ORM write of `call_number`:
        a member's edit, a new copy and a merge filling it all set the
        attribute. At assignment, unlike `_file_the_numbers`, because the rule
        reads no row: an own number names no scheme. A Core write never fires
        this, which is `backup.restore`, and `backup._file_the_own_number`
        derives the key there."""
        self.call_number_key = filing.own_number_key(number) if number else None
        return number

    @property
    def classifications(self) -> list[Classification]:
        return _instance_of(self).classifications

    @classifications.setter
    def classifications(self, rows: list[Classification]) -> None:
        _instance_of(self).classifications = rows

    @property
    def pending_headings(self) -> list[PendingHeading]:
        return _instance_of(self).pending_headings

    @pending_headings.setter
    def pending_headings(self, rows: list[PendingHeading]) -> None:
        _instance_of(self).pending_headings = rows

    @property
    def identifiers(self) -> list[BookIdentifier]:
        return _instance_of(self).identifiers

    @identifiers.setter
    def identifiers(self, rows: list[BookIdentifier]) -> None:
        _instance_of(self).identifiers = rows

    @property
    def online_links(self) -> list[OnlineLink]:
        return _instance_of(self).online_links

    @online_links.setter
    def online_links(self, rows: list[OnlineLink]) -> None:
        _instance_of(self).online_links = rows

    def take_accession(self) -> bool:
        """Number this copy when it is owned and has no number yet; whether it was numbered.

        Called wherever a copy comes to be held: when it is added owned, when
        an unconfirmed or wanted row is set to owned, and by the bulk action
        over older copies (owner, Q43 and Q46: in both modes). The row is
        flushed first, since the number is minted from its id, and an unflushed
        row raises naming that. **Owned rows only**: a label names an object
        the library holds, so a wanted or harvested record gets none. A merge
        that hands an owned copy's number to such a row makes it owned too
        (`folding._take_the_losers_label`), so the rule holds. A number once
        given is never replaced, so a peeled label is reprinted rather than
        renumbered, and a row past `accession.MAX_SERIAL` stays unnumbered
        rather than raising.
        """
        if self.id is None:
            raise RuntimeError("flush the row before numbering it")
        if self.accession is not None or self.ownership != OwnershipStatus.OWNED:
            return False
        if self.id > MAX_SERIAL:
            return False
        self.accession = mint(self.id)
        return True

    def change_ownership(
        self,
        ownership: OwnershipStatus,
        reason: WithdrawalReason | None,
        at: datetime,
        *,
        was: OwnershipStatus,
    ) -> None:
        """Follow an ownership moved from `was` to `ownership` with its withdrawal and accession.

        **Writes no ownership**: `lending._move` already has, conditionally
        (`lending.edit_ownership`). An ORM write here would overwrite a move
        that committed after the caller read, which is what
        `TestLostMovesOnlyThroughItsVerbs` refuses.

        **Coming to be withdrawn stamps `at` and the reason; any other
        ownership clears both**, so a withdrawal undone carries no stale reason.
        A copy already withdrawn keeps its date, and takes a reason given now.
        Numbers a copy that came to be held (`take_accession`). Counts nothing:
        the caller passes `was` to `tallies.count_holding`.
        """
        if ownership != OwnershipStatus.WITHDRAWN:
            self.withdrawn_at = None
            self.withdrawal_reason = None
        elif was != OwnershipStatus.WITHDRAWN:
            self.withdrawn_at = at
            self.withdrawal_reason = reason
        elif reason is not None:
            self.withdrawal_reason = reason
        self.take_accession()

    # Cascaded like the notes and the quotes, and ordered by the definition
    # rather than by this row: a Book reads its fields in the order the Library
    # defined them, so two Books list the same fields the same way.
    custom_field_values: Mapped[list[CustomFieldValue]] = relationship(
        "CustomFieldValue",
        back_populates="book",
        cascade="all, delete-orphan",
        order_by="CustomFieldValue.field_id",
    )
    # Cascaded like the notes and the quotes: a purged book's file references
    # point at a book nobody holds. Ordered by id, which is insertion order, so
    # a book referenced from two machines reads the same way twice.
    digital_references: Mapped[list[DigitalReference]] = relationship(
        "DigitalReference",
        back_populates="book",
        cascade="all, delete-orphan",
        order_by="DigitalReference.id",
    )
    # Cascaded, and the files go with the row through `_purge`. Ordered by id,
    # which is the order they were added.
    cover_images: Mapped[list[CoverImage]] = relationship(
        "CoverImage",
        back_populates="book",
        cascade="all, delete-orphan",
        order_by="CoverImage.id",
    )
    digital_copy: Mapped[DigitalCopy | None] = relationship(
        "DigitalCopy", back_populates="book", cascade="all, delete-orphan", uselist=False
    )
    # Cascaded like the file: a purged book lends nothing, and its loans with it.
    digital_loans: Mapped[list[DigitalLoan]] = relationship(
        "DigitalLoan", back_populates="book", cascade="all, delete-orphan"
    )


#: Every column a Book has, by name: the item's own, and its instance's, which
#: `_described` keeps reachable as `Book.<name>`. **What a reader of "the
#: columns of `books`" means since the split**, so a width, a nullability or the
#: partition in `book_columns` is read off the column that stores the value.
#: `instances.id` is the instance's, never the Book's: the item names it as
#: `instance_id`, and `books.id` is the Book's own.
BOOK_COLUMNS: Final[dict[str, Column[Any]]] = {
    **{name: column for name, column in cast(Table, Instance.__table__).c.items() if name != "id"},
    **dict(cast(Table, Book.__table__).c.items()),
}

#: The column remembering when a label of each kind was confirmed printed: what
#: `POST /api/labels/printed` stamps and what `Shelf` reads for "no label yet".
LABEL_PRINTED_AT: Final[Mapping[LabelKind, str]] = MappingProxyType(
    {LabelKind.SPINE: "spine_label_printed_at", LabelKind.ITEM: "item_label_printed_at"}
)


def children_of_books(metadata: MetaData) -> set[Table]:
    """Every table with a foreign key to `books`.

    Derived, because a foreign key is a structural fact the schema can answer,
    and asked by two rules that would otherwise each keep a list. The privacy
    pin in `tests/test_shelf.py` classifies each child as scoped by its own
    Member or scoped by the Book; `folding.TRANSFERS` says what becomes of its
    rows when the Book they point at loses a merge. Delete this and both become
    hand written enumerations of the same ten tables.

    Takes a `MetaData` rather than reading `Base` itself so the derivation can
    be driven against a synthetic schema. That test is what says this is a rule
    and not a list.

    Identity against the `books` table object, not its name. A foreign key's
    target is typed `FromClause` because a key can point into a join or a
    subquery, so reading `.name` off it is unsound as well as unchecked.
    Comparing the object is both narrower and stronger: a second table that
    happened to be called "books" in another `MetaData` would not match.
    """
    return _children_of(metadata, "books")


def children_of_instances(metadata: MetaData) -> set[Table]:
    """Every table with a foreign key to `instances`: `books`, and the headings,
    suggested headings, identifiers and links that describe the edition.

    Asked by the privacy pin in `tests/test_shelf.py` for the reason
    `children_of_books` is: an instance is visible only through an item, so a
    child of one carries a description no viewer was asked about.
    """
    return _children_of(metadata, "instances")


def _children_of(metadata: MetaData, name: str) -> set[Table]:
    """Every table other than `name` with a foreign key into it, by identity."""
    parent = metadata.tables.get(name)
    if parent is None:
        return set()
    return {
        table
        for table in metadata.tables.values()
        if table is not parent and any(fk.column.table is parent for fk in table.foreign_keys)
    }


class UserBook(Base):
    """One member's reading status for one book.

    A row only exists once someone sets a status, so **absence means unread**:
    every query that filters on status has to treat a missing row as unread.
    """

    __tablename__ = "user_books"

    # A unique index rather than a UniqueConstraint: SQLite cannot add a
    # constraint to an existing table without rebuilding it, but it can create
    # an index. That lets migrate_schema() apply this to a live database.
    # Nothing enforced one-row-per-(member, book) before, so duplicates were
    # possible and whichever row .first() returned decided the displayed status.
    __table_args__ = (Index("uq_user_books_user_book", "user_id", "book_id", unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    book_id: Mapped[int] = mapped_column(Integer, ForeignKey("books.id"), nullable=False, index=True)
    status: Mapped[ReadStatus] = mapped_column(String(20), default=ReadStatus.UNREAD)

    # 1 to 5, or absent. Per person for the same reason status is: a shared
    # shelf does not mean a shared opinion of what is on it. Goodreads exports
    # carry it, and `importing.py` stores it here.
    rating: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # When this person started and finished. Set from status transitions rather
    # than typed: moving to READING stamps the start, moving to READ stamps the
    # finish. Without them a status is a state with no history, and "what did we
    # read in 2026" cannot be asked at all.
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Indexed: it drives the per-month "books finished" statistic.
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)

    # "Ask me about this book", and the one column on this table meant to be
    # read by other people. The status, the rating and both dates are private
    # to the member who set them and reach the API only as the caller's own
    # `my_*` fields; this one is served as `discuss_with` on every book the
    # caller can see, which is the whole point of the flag. It discloses the
    # usernames and nothing else, in particular not whether those members have
    # read the book.
    #
    # NOT NULL with a default of false rather than nullable, unlike
    # `books.lending`. There is nothing between yes and no here, and absence of
    # the row already means "has not said" for every member who never touched
    # the book, so a nullable column would be a second, weaker spelling of it.
    wants_to_discuss: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")

    user: Mapped[User] = relationship("User", back_populates="user_books")
    book: Mapped[Book] = relationship("Book", back_populates="user_books")


class ReadingProgress(Base):
    """One moment a member recorded where they were in one book.

    **Append-only.** A row is a fact about the past, so nothing updates one;
    recording a new position inserts. That is the difference between this and a
    `current_page` column, which answers "where am I" and destroys the answer
    to "how much did I read in March" every time it is written.

    It is also why a status change does not touch this table, while
    `started_at` and `finished_at` are cleared on the way back to UNREAD. Those
    two are *derived* from the current status and would otherwise claim
    something false about now; these rows claim nothing about now, and a re-read
    is a real thing whose earlier passes are worth keeping.
    """

    __tablename__ = "reading_progress"

    # Two constraints and one index, all three load bearing.
    #
    # The unit rule is a CHECK rather than only a schema validator, for the
    # same reason `ck_loans_one_borrower` is: a restore inserts through Core
    # and never sees a Pydantic model. Exactly one unit per row means no
    # tie-break rule is needed for a row carrying both, and no such rule can
    # therefore be got wrong. An audiobook has no pages, and neither has a book
    # whose `page_count` no provider supplied.
    #
    # The bounds clause exists because `page = 0` and `percent = 140` are both
    # storable otherwise, and both make the derived percent nonsense.
    #
    # The index matches the only question asked of this table: this member,
    # this book, in order.
    __table_args__ = (
        Index("ix_reading_progress_user_book_time", "user_id", "book_id", "recorded_at"),
        CheckConstraint(
            "(page IS NULL) <> (percent IS NULL)",
            name="ck_reading_progress_one_unit",
        ),
        CheckConstraint(
            "(page IS NULL OR page > 0) "
            "AND (percent IS NULL OR (percent >= 0 AND percent <= 100)) "
            "AND (minutes IS NULL OR minutes > 0)",
            name="ck_reading_progress_bounds",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    book_id: Mapped[int] = mapped_column(Integer, ForeignKey("books.id"), nullable=False, index=True)
    #: When the position was recorded. **Deliberately not indexed on its own.**
    #: Nothing filters or orders on it alone: the history reads it under
    #: `(user_id, book_id)` and the per-month statistic reads it under
    #: `user_id`, so the composite above serves both and a second index would
    #: be a write cost on an append-only table for no read.
    recorded_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    #: The page reached, not the pages read. A position can be reconciled with
    #: the book; a delta cannot, so a mistyped delta is uncorrectable and a
    #: re-read looks like twice the reading.
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: 0 to 100, for anything with no page count. Never stored beside a page:
    #: the displayed percent is derived from `page / book.page_count` when that
    #: is known, so storing both would be the same fact twice.
    percent: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: How long this sitting was. Optional, and nothing derives from it.
    minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)

    user: Mapped[User] = relationship("User")
    book: Mapped[Book] = relationship("Book", back_populates="progress")


#: The longest document name a device may push. KOReader sends 32 hex digits
#: under either checksum method; the slack is for other clients of the protocol.
KOSYNC_DOCUMENT_MAX = 64
#: The longest position string. An XPointer is a path through the book's markup,
#: well under this for any book measured; past it is not a position.
KOSYNC_PROGRESS_MAX = 2048
#: The device's name and its opaque id.
KOSYNC_DEVICE_MAX = 255
#: The file name a device sends with `metadata` when the member turned that on.
KOSYNC_FILENAME_MAX = 255


class KosyncDocument(Base):
    """Where one Member's KOReader last was in one document, and which Book it is.

    **The latest state, not a log.** A push replaces the row, so a GET can be
    answered with exactly what the last push said: the position string byte for
    byte and the percentage as the float it arrived as. `reading_progress` is
    the log and cannot do that, `kosync.py` says when a push also writes there.

    **Private to its Member by construction**: every read filters on
    `user_id`, and a document is keyed by member, so two members reading one
    file hold two rows.

    `book_id` is null for a document nobody has linked yet, which is the inbox.
    `SET NULL` rather than a cascade: purging a Book must not lose where the
    device is, and the document returns to the inbox instead.
    """

    __tablename__ = "kosync_documents"

    __table_args__ = (
        Index("uq_kosync_documents_user_document", "user_id", "document", unique=True),
        # The name a GET can route, and nothing wider, because a document a PUT
        # stores and a GET cannot name is a position the device never gets
        # back. `instr` because `GLOB` stops at a NUL.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    f"length(document) BETWEEN 1 AND {KOSYNC_DOCUMENT_MAX} "
                    "AND instr(document, char(0)) = 0 "
                    "AND document NOT GLOB '*[^A-Za-z0-9_]*'"
                ),
                postgresql=(
                    f"length(document) BETWEEN 1 AND {KOSYNC_DOCUMENT_MAX} "
                    "AND (document COLLATE \"C\") !~ '[^A-Za-z0-9_]'"
                ),
            ),
            name="ck_kosync_documents_document",
        ),
        # The byte arm beside each character arm for the reason
        # `ck_digital_references_bounds` gives: `backup.restore` writes through
        # Core and SQLite's `length()` stops at a NUL.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    f"length(progress) <= {KOSYNC_PROGRESS_MAX} "
                    f"AND length(CAST(progress AS BLOB)) <= {4 * KOSYNC_PROGRESS_MAX} "
                    f"AND length(device) <= {KOSYNC_DEVICE_MAX} "
                    f"AND length(CAST(device AS BLOB)) <= {4 * KOSYNC_DEVICE_MAX} "
                    f"AND (device_id IS NULL OR (length(device_id) <= {KOSYNC_DEVICE_MAX} "
                    f"AND length(CAST(device_id AS BLOB)) <= {4 * KOSYNC_DEVICE_MAX})) "
                    f"AND (title IS NULL OR (length(title) <= {TITLE_MAX} "
                    f"AND length(CAST(title AS BLOB)) <= {4 * TITLE_MAX})) "
                    f"AND (authors IS NULL OR (length(authors) <= {AUTHOR_LINE_MAX} "
                    f"AND length(CAST(authors AS BLOB)) <= {4 * AUTHOR_LINE_MAX})) "
                    f"AND (filename IS NULL OR (length(filename) <= {KOSYNC_FILENAME_MAX} "
                    f"AND length(CAST(filename AS BLOB)) <= {4 * KOSYNC_FILENAME_MAX})) "
                    "AND timestamp >= 0"
                ),
                postgresql=(
                    f"length(progress) <= {KOSYNC_PROGRESS_MAX} "
                    f"AND octet_length(progress) <= {4 * KOSYNC_PROGRESS_MAX} "
                    f"AND length(device) <= {KOSYNC_DEVICE_MAX} "
                    f"AND octet_length(device) <= {4 * KOSYNC_DEVICE_MAX} "
                    f"AND (device_id IS NULL OR (length(device_id) <= {KOSYNC_DEVICE_MAX} "
                    f"AND octet_length(device_id) <= {4 * KOSYNC_DEVICE_MAX})) "
                    f"AND (title IS NULL OR (length(title) <= {TITLE_MAX} "
                    f"AND octet_length(title) <= {4 * TITLE_MAX})) "
                    f"AND (authors IS NULL OR (length(authors) <= {AUTHOR_LINE_MAX} "
                    f"AND octet_length(authors) <= {4 * AUTHOR_LINE_MAX})) "
                    f"AND (filename IS NULL OR (length(filename) <= {KOSYNC_FILENAME_MAX} "
                    f"AND octet_length(filename) <= {4 * KOSYNC_FILENAME_MAX})) "
                    "AND timestamp >= 0"
                ),
            ),
            name="ck_kosync_documents_bounds",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    #: What the device names the file by: KOReader's partial MD5 of it, or the
    #: MD5 of its name under the other checksum method.
    document: Mapped[str] = mapped_column(String(KOSYNC_DOCUMENT_MAX), nullable=False)
    #: An XPointer for a reflowable book, a page number as text for a paged one.
    #: Stored and returned as the string it arrived as.
    progress: Mapped[str] = mapped_column(String(KOSYNC_PROGRESS_MAX), nullable=False)
    #: 0 to 1 from KOReader, though the protocol does not bound it.
    percentage: Mapped[float] = mapped_column(Float, nullable=False)
    device: Mapped[str] = mapped_column(String(KOSYNC_DEVICE_MAX), nullable=False)
    #: Null when the device sent none, so a GET omits it as the reference does.
    device_id: Mapped[str | None] = mapped_column(String(KOSYNC_DEVICE_MAX), nullable=True)
    #: Epoch seconds by this server's clock at the push. An integer because
    #: that is what the device compares against its own clock; 64 bits because
    #: PostgreSQL's `integer` runs out in January 2038.
    timestamp: Mapped[int] = mapped_column(BigInteger, nullable=False)
    #: What the device said the file is, kept from the last push that said it,
    #: so the inbox can show something recognisable. Sent only when the member
    #: switched it on in KOReader.
    title: Mapped[str | None] = mapped_column(String(TITLE_MAX), nullable=True)
    authors: Mapped[str | None] = mapped_column(String(AUTHOR_LINE_MAX), nullable=True)
    filename: Mapped[str | None] = mapped_column(String(KOSYNC_FILENAME_MAX), nullable=True)
    book_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("books.id", ondelete="SET NULL"), nullable=True, index=True
    )


#: A loan names exactly one borrower, in SQL.
#:
#: **One rule, because it had four statements that agreed by inspection.**
#: The CHECK constraint below, the migration that created it, `LoanCreate`'s
#: validator and the prose in `docs/data-model.md` all state it, and four
#: statements of one rule are four chances to drift. The constraint and the
#: validator now read this and `names_exactly_one_borrower` beside it, so the
#: two that execute cannot disagree.
#:
#: **The migration keeps its own copy on purpose.** A revision is a record of
#: what was applied on a day, and one that imported a constant would change
#: meaning whenever the constant did, so a database migrated last year and one
#: migrated tonight would no longer be the same database.
#: `tests/test_models.py::TestTheBorrowerRuleHasOneSpelling` compares this
#: against the constraint a migrated database actually carries, which is the
#: comparison that notices them parting without forbidding a later revision
#: from stating a different rule.
#:
#: **The `trim` clause is not decoration.** `''` and `'   '` both satisfy
#: `IS NOT NULL`, so without it a loan can name a run of spaces: a book that is
#: out, with nobody to ask for it back.
#:
#: **SQLite's `trim()` strips the space character and nothing else**, measured:
#: a tab, a newline, a carriage return and U+00A0 all survive it and are stored.
#: So a name of one tab reaches this column through a restore or an import,
#: which are exactly the writers this constraint exists for. Not widened here,
#: because the SQL form of "whitespace" is a list of characters and Python's is
#: a Unicode property, so an ASCII list would close four holes and claim to
#: close a category. `LoanCreate` strips on Python's rule before storing, so no
#: route reaches it, and `tests/test_models.py` pins the gap by name rather than
#: leaving it to be rediscovered.
#:
#: **Three kinds of borrower, and an erased one.** A member, a patron or a
#: typed name: exactly one while `borrower_anonymised_at` is null, and none
#: once it is set. The second half is `patrons.erase`, which takes a patron's
#: name off a loan and keeps the dates, so a right to erasure is not something
#: a loan history can veto. The count is a sum of `CASE` arms rather than a
#: chain of `<>`, because `<>` between three booleans is parity, which admits
#: all three at once.
ONE_BORROWER_SQL = (
    "(CASE WHEN loaned_to_user_id IS NULL THEN 0 ELSE 1 END "
    "+ CASE WHEN loaned_to_patron_id IS NULL THEN 0 ELSE 1 END "
    "+ CASE WHEN loaned_to_name IS NULL THEN 0 ELSE 1 END) "
    "= (CASE WHEN borrower_anonymised_at IS NULL THEN 1 ELSE 0 END) "
    "AND (loaned_to_name IS NULL OR length(trim(loaned_to_name)) > 0)"
)

#: A lost loan is a closed one (ticket 844): `lending.close_as_lost` stamps
#: both at one instant, and a lost loan read as open would strand its copy
#: under `uq_loans_one_open_per_book` while the copy reads lost.
LOST_IS_CLOSED_SQL = "lost_at IS NULL OR returned_at IS NOT NULL"

#: A claim is its date and who recorded it, both or neither (ticket 844), so a
#: half claim never stops the chase with nobody named for it.
WHOLE_CLAIM_SQL = "(claimed_returned_at IS NULL) = (claimed_by_user_id IS NULL)"


def names_exactly_one_borrower(
    user_id: int | None,
    name: str | None,
    *,
    patron_id: int | None = None,
    anonymised: bool = False,
) -> bool:
    r"""Whether this loan's borrower columns are a row the constraint stores.

    The Python reading of `ONE_BORROWER_SQL` above, clause for clause, and the
    two are asserted against each other row by row rather than read side by
    side, because two careful readings are one instrument twice.

    A member, a patron **or** a free-text name, exactly one of the three, and
    a name of nothing but spaces is not a name. An `anonymised` loan names none
    of them, which is what `patrons.erase` leaves behind.

    **It answers what the constraint will accept, not what a person would call
    a name**, and the two questions part on two SQLite behaviours that no
    reading of the SQL out loud would suggest.

    **`strip(" ")` rather than `strip()`**, because SQLite's `trim()` strips the
    space character alone. A predicate using Python's whitespace rule refuses a
    tab that the database stores, and no test corpus made of spaces can show it.

    **`partition("\x00")` because `length()` counts characters up to the first
    NUL**, so a name whose first non space character is a NUL is empty to
    SQLite and the row is refused, however many characters follow. `'\x00a'` is
    refused and `'a\x00b'` is accepted.

    Both were found by sweeping an alphabet against a real constraint rather
    than by reading it, and neither by a list of cases somebody chose.
    `tests/test_models.py::TestTheBorrowerRuleHasOneSpelling` is that sweep and
    carries its own size, which is a number that moves whenever its alphabet
    does. Deciding what is fit to store is `LoanCreate`'s job and it strips on
    Python's rule, so nothing a route stores relies on this being the stricter
    of the two.

    **`is None` and not falsiness, for the same reason.** SQL asks `IS NULL`, so
    `''` beside a member id is a name as far as the constraint is concerned and
    the row is refused for naming two borrowers. A predicate reading `''` as
    "no name" would answer True there and hand a caller a 500 from the database
    in place of the 422 this rule exists to give.

    `tests/test_models.py::TestTheBorrowerRuleHasOneSpelling` drives every pair
    through both, including the whitespace a corpus of spaces cannot show.
    """
    named = sum(value is not None for value in (user_id, patron_id, name))
    return named == (0 if anonymised else 1) and (name is None or bool(name.strip(" ").partition("\x00")[0]))


class Patron(Base):
    """A registered borrower who is not a member: somebody the library can contact.

    **The most sensitive row this application stores.** A real person's name
    and contact details, held by an operator in the EU, so three rules bind on
    it and none is optional:

    * **Only an admin reads the record or writes it.** `routers/patrons.py`
      takes `require_admin` on every route of `router`. Other readers see
      a narrow slice: a loan's `patron`, the names and card alone, which
      `patrons.named_on_loans` fills for an admin and for nobody else; and
      the desk search, `desk` in the same module, where any member in
      library mode reads the names, the card's last four and the expiry.
      A third, the staff record (`records` in the same module, Q132), gives
      such a member the desk's fields, loans, loan history, fees and notes,
      and never contact or the full card.
    * **It never reaches the public catalogue**, not as a field and not as a
      count. Nothing under `routers/public.py`, OAI, OPDS or SRU joins it.
    * **Deletion works whatever the loan history.** `patrons.erase` takes the
      patron off every loan, keeping the dates, then deletes the row.

    `card_number` is what a scanner reads and a person reads off a card, so it
    is human facing, unique and separate from the primary key, which is never
    shown and never reassigned. `expires_on` is when the registration lapses,
    which is what a scheduled erasure would key on.

    `guarantor_id` names another patron who answers for this one, a child
    (ticket 885, owner Q403): the guarantor reads the child's open loans and
    fees in their own account, pays them at the desk, and receives the child's
    notices. **One level only**: a guarantor has no guarantor and a child
    guarantees nobody (`patrons.guarantor_refusal`), so no chain and no cycle
    can form; the CHECK refuses the one cycle a column can see, a patron as
    their own guarantor.
    """

    __tablename__ = "patrons"
    __table_args__ = (
        CheckConstraint("guarantor_id IS NULL OR guarantor_id <> id", name="ck_patrons_not_own_guarantor"),
        # Never reused: the OpenAthens pseudonym is a digest of the id, so a reused
        # id would hand a new patron an erased one's account there (`f916c2a4e6b8`).
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    card_number: Mapped[str] = mapped_column(
        String(PATRON_CARD_NUMBER_MAX), nullable=False, unique=True, index=True
    )
    surname: Mapped[str] = mapped_column(String(PATRON_NAME_MAX), nullable=False)
    #: Null for a patron known by one name alone.
    given_names: Mapped[str | None] = mapped_column(String(PATRON_NAME_MAX), nullable=True)
    # **Stored, not folded in the query**, for `Collection.name_folded`'s
    # reason: SQLite's `lower()` and `ilike` fold the 26 ASCII letters and
    # nothing else, so "muller" would never find "Müller". The validators below
    # keep both in step on every ORM write; `backup` derives them on a Core
    # insert; `patrons` folds the search term with the same `fold_patron_name`.
    surname_folded: Mapped[str] = mapped_column(String(PATRON_NAME_KEY_MAX), nullable=False)
    given_names_folded: Mapped[str | None] = mapped_column(String(PATRON_NAME_KEY_MAX), nullable=True)
    #: The name the patron asks to be called by (ticket 880), shown beside the
    #: registered one wherever staff read the name. Never on a card or a
    #: notice, which carry the name the library registered.
    preferred_name: Mapped[str | None] = mapped_column(String(PATRON_NAME_MAX), nullable=True)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(PATRON_PHONE_MAX), nullable=True)
    street: Mapped[str | None] = mapped_column(String(PATRON_STREET_MAX), nullable=True)
    house_number: Mapped[str | None] = mapped_column(String(PATRON_HOUSE_NUMBER_MAX), nullable=True)
    postcode: Mapped[str | None] = mapped_column(String(PATRON_POSTCODE_MAX), nullable=True)
    city: Mapped[str | None] = mapped_column(String(PATRON_CITY_MAX), nullable=True)
    expires_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    # The `expires_on` the expiry notice last told the patron of, or passed over
    # for want of an address (`notifications.run_expiry_notices`). A date rather
    # than a moment, so a renewal moving `expires_on` makes the new end due a
    # notice of its own.
    expiry_notified_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    enrolled_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    # The patron's fee terms, which only an admin reads like the rest of the
    # record (`fees.terms_for`). The mark exempts the patron from every
    # automatic charge; null category reads the uncategorised rules. No
    # `ondelete`: a category is retired, never deleted, and one in use is not.
    fee_exempt: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    category_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("patron_categories.id", name="fk_patrons_category_id"), nullable=True, index=True
    )
    # On the patron rather than the account, so the desk can set it for a
    # patron who never signs in. While true a loan loses this patron at its
    # return (`lending.close`), and turning it on takes them off every loan
    # already back (`lending.set_forgetting`): the counts keep the loan.
    forgets_returned_loans: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    # Which courtesy mails the patron takes (ticket 878), each on unless they
    # or the desk turned it off. Read by the notice's own selection in
    # `notifications`, so a declined row is never selected, never counted as
    # unaddressed and never stamped: turned back on, a pickup still ready is
    # told. The overdue notice and every account mail (codes, changes) have
    # no switch here: the library chases a late loan, and an account mail is
    # the patron's security.
    wants_pickup_mail: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    wants_due_soon_mail: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )
    wants_expiry_mail: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    # Whether the automatic renewal may renew this patron's loans (ticket 854,
    # Q393): on until the patron or the desk turns it off. Read only where
    # their category's terms switch it on (`LoanRule.auto_renews`).
    wants_auto_renewal: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )
    # No `ondelete`, as `loans.loaned_to_patron_id`: `patrons.erase` clears it
    # on the children first, so a delete that skipped the erasure is refused
    # rather than leaving a child pointing at nobody.
    guarantor_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("patrons.id", name="fk_patrons_guarantor_id"), nullable=True, index=True
    )
    guarantor: Mapped[Patron | None] = relationship("Patron", remote_side=[id], foreign_keys=[guarantor_id])
    # The lifecycle's three stamps (ticket 875, owner Q400). `last_active_at` is
    # the last moment the library saw them: a loan issued to them or brought
    # back (`lending.issue`, `lending.give_back`), or an admin lifting a lock
    # (`lifecycle.unlock`). Kept on the row because the loans are pruned long
    # before the 24 months a lapse is measured over; a moment and no book.
    # `locked_at` refuses their sign in until a loan or an admin clears it
    # (`lifecycle`); `anonymised_at` marks a row with no person left in it,
    # waiting for its deletion (`patrons.anonymise`).
    last_active_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    anonymised_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    @validates("surname")
    def _fold_the_surname(self, _key: str, surname: str) -> str:
        """Keep `surname_folded` in step with every ORM write of `surname`."""
        self.surname_folded = fold_patron_name(surname)
        return surname

    @validates("given_names")
    def _fold_the_given_names(self, _key: str, given_names: str | None) -> str | None:
        """Keep `given_names_folded` in step with every ORM write of `given_names`."""
        self.given_names_folded = None if given_names is None else fold_patron_name(given_names)
        return given_names

    @property
    def full_name(self) -> str:
        """The name as it is said and printed: the given names, then the surname."""
        return f"{self.given_names} {self.surname}" if self.given_names else self.surname


def fold_patron_name(name: str) -> str:
    """What a patron's name and a search term are both compared as.

    Case and accents folded, so "muller" finds "Müller" and "strasse" finds
    "Straße": casefold, decompose (NFKD), drop the combining marks, casefold
    again. **Not `fold_collection_name`**, which keeps accents because it
    decides identity, where `Müller` and `Muller` are two shelves; this decides
    only whether a typed term matches, so losing the accent is the point. A
    letter with no decomposition keeps its own shape: `ø` and `ł` are not `o`
    and `l` to this fold. Every code point folds to a fixed point of this
    function, and the fold works one code point at a time, so a term
    contained in a name stays contained once both are folded.
    `test_models.py` sweeps every code point for the fixed point and the
    growth `PATRON_NAME_KEY_MAX` allows.
    """
    decomposed = unicodedata.normalize("NFKD", name.casefold())
    return "".join(character for character in decomposed if not unicodedata.combining(character)).casefold()


class PatronCategory(Base):
    """A label an admin gives a group of patrons, whose effects are which fee
    rules and which loan terms apply: "Child", "Staff".

    **Admin only, and about a person**: a library may name one after a
    concession ("Reduced, benefit"), so it is read where the patron record is
    and nowhere a patron or the public looks. Nothing is seeded, since a name
    in English would be wrong in a German library, and no row is special: the
    default is a patron with no category.

    **Retired, never deleted**, so a rule's foreign key and the name a past
    fee was charged under survive. `name_folded` is `fold_category_name` of the
    name, unique among the rows not retired, so a retired name may be reused.
    `created_at` and `retired_at` are naive UTC.
    """

    __tablename__ = "patron_categories"
    __table_args__ = (
        Index(
            "uq_patron_categories_current_name",
            "name_folded",
            unique=True,
            sqlite_where=text("retired_at IS NULL"),
            postgresql_where=text("retired_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(PATRON_CATEGORY_NAME_MAX), nullable=False)
    name_folded: Mapped[str] = mapped_column(String(PATRON_CATEGORY_KEY_MAX), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    retired_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    @validates("name")
    def _fold_the_name(self, _key: str, name: str) -> str:
        """Keep `name_folded` in step with every ORM write of `name`."""
        self.name_folded = fold_category_name(name)
        return name


def fold_category_name(name: str) -> str:
    """What two category names are compared by: full case folding, so
    `Straße` and `STRASSE` are one name, which `lower()` would keep apart.
    A patron field's name is compared the same way."""
    return name.casefold()


class PatronField(Base):
    """A field an admin defines for every patron's record (ticket 880): "School".

    **Admin only, as the record is.** Text alone, one line per patron. Deleted
    rather than retired, since nothing but its values names it: deleting it
    deletes every value with it. `name_folded` is `fold_category_name` of the
    name and unique, so the form never shows two boxes under one label.
    """

    __tablename__ = "patron_fields"
    __table_args__ = (UniqueConstraint("name_folded", name="uq_patron_fields_name_folded"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(PATRON_FIELD_NAME_MAX), nullable=False)
    name_folded: Mapped[str] = mapped_column(String(PATRON_FIELD_KEY_MAX), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    @validates("name")
    def _fold_the_name(self, _key: str, name: str) -> str:
        """Keep `name_folded` in step with every ORM write of `name`."""
        self.name_folded = fold_category_name(name)
        return name


class PatronFieldValue(Base):
    """One patron's value of one `PatronField`. A field left empty has no row.

    Part of the record: an admin reads it on `PatronOut.extra_fields`, and the
    export carries it there. Deleted with the patron (`patrons.erase`) and
    with its field (`patrons.delete_field`).
    """

    __tablename__ = "patron_field_values"
    __table_args__ = (UniqueConstraint("patron_id", "field_id", name="uq_patron_field_values_patron_field"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patron_id: Mapped[int] = mapped_column(Integer, ForeignKey("patrons.id"), nullable=False)
    field_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("patron_fields.id", name="fk_patron_field_values_field_id"),
        nullable=False,
        index=True,
    )
    value: Mapped[str] = mapped_column(String(PATRON_FIELD_VALUE_MAX), nullable=False)


class WithdrawnCardNumber(Base):
    """A card number given up when its card was replaced or edited away, refused for good.

    **No patron column**: once nothing links it, a bare number is about nobody,
    so `patrons.erase` has nothing to delete here. The desk answers a withdrawn
    number `card_withdrawn` rather than 404, so the counter keeps a lost card;
    the minter and a typed number both refuse one, so a card in somebody's
    wallet never lends to another patron. `withdrawn_at` is naive UTC.
    """

    __tablename__ = "withdrawn_card_numbers"

    number: Mapped[str] = mapped_column(String(PATRON_CARD_NUMBER_MAX), primary_key=True)
    withdrawn_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


#: The longest staff note about a patron: a few sentences at the counter, not a file.
PATRON_NOTE_MAX: Final = 2000


class PatronNote(Base):
    """A note staff wrote about a patron (Q133): read and added by any member at
    the desk, edited and deleted by an admin.

    **Never on the patron's screen, and never secret from them**: a note about
    a person is personal data the right of access reaches, so the admin's
    export of a patron carries every note (`routers/patrons.py::export_patron`).
    The field says so where it is typed. Only the staff record and that export
    read this table; `patrons.erase` deletes a patron's notes with the row.
    `written_at` and `edited_at` are naive UTC; `edited_at` is null until an
    admin changes the text.
    """

    __tablename__ = "patron_notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patron_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("patrons.id", name="fk_patron_notes_patron_id"), nullable=False, index=True
    )
    body: Mapped[str] = mapped_column(String(PATRON_NOTE_MAX), nullable=False)
    written_by_user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", name="fk_patron_notes_written_by_user_id"), nullable=False
    )
    written_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


#: The longest reason staff give for a block, and the longest message the
#: patron reads with it: a sentence or two at the counter, not a file.
PATRON_BLOCK_TEXT_MAX: Final = 500


class PatronBlock(Base):
    """A stored block on a patron's borrowing (ticket 851, owner Q390).

    **The stored blocks only**: a manual one staff placed at the record, and a
    suspension (ticket 858). The overdue count and the fee blocks are computed
    at the lend (`circulation.restriction`), so they end the moment the books
    come back or the money is paid, with nothing to lift.

    * `reason`: why, for staff; a suspension's names the days late and the
      due date and never the book (`circulation.SUSPENSION_LATE`), which the
      record words. Never on the patron's screen, and in the
      admin's export of the patron, as a note is.
    * `message`: what the patron reads at sign in beside the block, or null
      for the plain line. The station and the counter screen never show it.
    * `ends_on`: the last day the block holds, in the library's zone; null
      holds until lifted. An ended block stays on the record, marked ended,
      until an admin removes it or the patron is erased (`patrons.erase`).
    * `placed_by_user_id`: who placed it; null for a suspension, which no
      person places, and once the member is gone.
    * `lifted_at`, `lifted_by_user_id`: when and by whom staff lifted it
      (Q407). A lifted block ends at once whatever its last day, and stays on
      the record saying who lifted it; only an admin deletes the row, as a
      note. `lifted_by_user_id` is null once the member is gone.
    """

    __tablename__ = "patron_blocks"

    __table_args__ = (
        CheckConstraint(_enum_check("kind", PatronBlockKind), name="ck_patron_blocks_kind"),
        # Ids never reused, for `Pickup`'s reason.
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patron_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("patrons.id", name="fk_patron_blocks_patron_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[PatronBlockKind] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(PATRON_BLOCK_TEXT_MAX), nullable=False)
    message: Mapped[str | None] = mapped_column(String(PATRON_BLOCK_TEXT_MAX), nullable=True)
    ends_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    placed_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", name="fk_patron_blocks_placed_by_user_id", ondelete="SET NULL"),
        nullable=True,
    )
    # Naive UTC, as every timestamp here.
    placed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    lifted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    lifted_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", name="fk_patron_blocks_lifted_by_user_id", ondelete="SET NULL"),
        nullable=True,
    )


#: The longest report of a problem with a record: what is wrong, in a few sentences.
RECORD_REPORT_MAX: Final = 1000


class RecordReport(Base):
    """A signed in patron's report of a problem with a catalogue record (ticket 887).

    **Keyed to the copy the patron reported from**, since every URL names a
    copy and the Maintain page opens a copy's record; a merge carries it to the
    survivor (`folding.TRANSFERS`). Staff read it under the Maintain page,
    oldest first, with the patron named as the fetch inbox names them, and
    Done deletes it (Q357, Q358). No age prune: it lives until Done, the
    copy's purge or the patron's erasure (`patrons.erase`). The patron's own
    words, so the admin's export of the patron carries it.
    """

    __tablename__ = "record_reports"

    __table_args__ = (
        # Ids never reused, for `Pickup`'s reason.
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    book_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("books.id", name="fk_record_reports_book_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    patron_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("patrons.id", name="fk_record_reports_patron_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    body: Mapped[str] = mapped_column(String(RECORD_REPORT_MAX), nullable=False)
    # Naive UTC, as every timestamp here.
    reported_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


#: The longest headline of a news item: one line a reader takes in at a glance.
NEWS_TITLE_MAX: Final = 120
#: The longest text of a news item: a few short paragraphs.
NEWS_BODY_MAX: Final = 2000


class NewsItem(Base):
    """One piece of library news an admin writes (ticket 884).

    **Shown on the public catalogue, and on the Lectern only where
    `on_lectern`** (owner, Q402 amended): off by default, so an item written
    for the internet does not appear in the reading room unasked. The public
    read is behind the catalogue's own publish gate and the Lectern's behind
    library mode; neither reads any other table. No author column: the item
    speaks for the library, not for the member who typed it, and an erased
    member leaves nothing behind in it.
    """

    __tablename__ = "news_items"

    __table_args__ = (
        # Ids never reused, for `Pickup`'s reason.
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(NEWS_TITLE_MAX), nullable=False)
    body: Mapped[str] = mapped_column(String(NEWS_BODY_MAX), nullable=False)
    on_lectern: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    # Naive UTC, as every timestamp here. Written once, at creation: the order
    # the readers see, newest first, so an edit does not move an item.
    published_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


#: The longest note on a purchase suggestion: why, or which edition, in a few
#: sentences. Its author is bounded at `AUTHOR_LINE_MAX`, as a book's, since it
#: may become one.
SUGGESTION_NOTE_MAX: Final = 1000


class PurchaseSuggestion(Base):
    """A signed in patron's suggestion that the library buy a title (ticket 879, Q401).

    **Its own table and never a `Book`**: a title the library does not hold
    would otherwise be a NOT_OWNED book, which the public catalogue publishes.
    So the row is the title and author as typed, a child of no catalogue
    table, and a merge carries nothing. Staff read the undecided and accepted
    ones and set the state; the patron reads their own with its state. No age
    prune: it lives until the patron's erasure (`patrons.erase`), and the
    admin's export of the patron carries it, as the patron's own words.
    """

    __tablename__ = "purchase_suggestions"

    __table_args__ = (
        CheckConstraint(_enum_check("state", SuggestionState), name="ck_purchase_suggestions_state"),
        # Ids never reused, for `Pickup`'s reason.
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patron_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("patrons.id", name="fk_purchase_suggestions_patron_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(TITLE_MAX), nullable=False)
    author: Mapped[str | None] = mapped_column(String(AUTHOR_LINE_MAX), nullable=True)
    note: Mapped[str | None] = mapped_column(String(SUGGESTION_NOTE_MAX), nullable=True)
    state: Mapped[SuggestionState] = mapped_column(
        String(20),
        nullable=False,
        default=SuggestionState.SUGGESTED,
        server_default=SuggestionState.SUGGESTED.value,
    )
    # Naive UTC, as every timestamp here.
    suggested_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    # When staff last set the state; null while nobody has.
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class DeskHoldCode(Base):
    """A code the patron's record shows as a QR code, so one phone or station holds that patron (Q137).

    **Two secrets, never one**, as `DeviceAsk` keeps them. `code_hash` is the
    code on the screen, which anybody facing the counter may read; it is spent
    once, by the first device to send it, which gets the hold secret
    `hold_hash` stores in its place. Every scan the holding device then sends
    carries that secret, so the device that scanned is the only one holding
    the patron, and a second scan of the screen holds nothing.

    **Both are SHA-256**, never bcrypt: each is 100 random bits or more made
    here, so a digest needs no key and no cost, and a stolen table spends
    nothing. `expires_at` ends an unspent code ten minutes after it was made,
    and a hold ten minutes after its last scan (`desk_holds.HOLD_FOR`, Q347);
    nothing has to end either.
    `desk_holds.py` is the only writer apart from `patrons.erase` and a
    restore.
    """

    __tablename__ = "desk_hold_codes"
    __table_args__ = (
        Index("uq_desk_hold_codes_code_hash", "code_hash", unique=True),
        Index("uq_desk_hold_codes_hold_hash", "hold_hash", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patron_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("patrons.id", name="fk_desk_hold_codes_patron_id"), nullable=False, index=True
    )
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # Null until the code is spent; the spending device's secret from then on.
    hold_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class PatronMessage(Base):
    """One mail sent to a patron (ticket 891, owner Q353): which, and when.

    **The kind and the moment, nothing else**: no address, no subject, no body
    and no code, since a body names titles, a private Book's among them, and the
    staff record that reads this is open to every member at the desk. Only a
    send the mail server accepted writes one (`patrons.log_messages`), or a
    printed overdue notice an admin marked printed (ticket 876); a failed
    send is the health row's or the log's to report. Deleted with the patron
    (`patrons.erase`) and by the loan retention (`circulation.prune`), since an
    overdue or due soon notice tells of a loan.
    """

    __tablename__ = "patron_messages"

    __table_args__ = (
        CheckConstraint(_enum_check("kind", PatronMessageKind), name="ck_patron_messages_kind"),
        # Ids never reused, for `Pickup`'s reason.
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patron_id: Mapped[int] = mapped_column(Integer, ForeignKey("patrons.id"), nullable=False, index=True)
    kind: Mapped[PatronMessageKind] = mapped_column(String(20), nullable=False)
    # Naive UTC, as every timestamp here.
    sent_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


#: The shortest and longest username a patron may choose. Short enough to type
#: on a Lectern's screen keyboard; three so a single letter is not a name.
PATRON_USERNAME_MIN: Final = 3
PATRON_USERNAME_MAX: Final = 32


class PatronAccount(Base):
    """A patron's own sign in: a username and a password, never a member account.

    **Its own table, not columns on `patrons`** (owner, Q27): `PatronOut` reads
    the patron row for an admin's every search, so a hash beside that row is
    one schema field from every search result. A missing row is what "no
    account yet" means. `patron_access.py` is the only writer.

    **The username namespace is not `users.username`'s**, and nothing checks
    across the two: a cross check would refuse a patron `anna` because a member
    holds it, which tells a stranger with an invite who the staff are.

    `id` is what a patron's token will name, never a `users.id` or a
    `patrons.id`, so a confusion of tables names nobody. AUTOINCREMENT on
    SQLite for the reason `Station` gives: an id a token names is never handed
    out twice.
    """

    __tablename__ = "patron_accounts"
    __table_args__ = (
        CheckConstraint(_enum_check("password_set_via", PasswordSetVia), name="ck_patron_accounts_set_via"),
        Index("uq_patron_accounts_due_feed_digest", "due_feed_digest", unique=True),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    #: One account per patron. No cascade: `patrons.erase` deletes it through
    #: `patrons.forget_accounts`, so a path that forgets fails on the foreign key.
    patron_id: Mapped[int] = mapped_column(Integer, ForeignKey("patrons.id"), nullable=False, unique=True)
    #: Stored lower case, so `Anna` and `anna` are one name to the unique index.
    username: Mapped[str] = mapped_column(String(PATRON_USERNAME_MAX), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    password_set_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    #: A `PasswordSetVia`.
    password_set_via: Mapped[str] = mapped_column(String(8), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    last_sign_in_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    #: An email address the patron asked to change to, waiting for the code
    #: mailed to it (`patron_access.ask_email_change`). Here and not on
    #: `patron_codes`, whose every reader would otherwise have to skip it: the
    #: desk's Account box and the reset mail's quiet among them. All three null
    #: while no change waits; `patron_access.purge` clears a lapsed one.
    pending_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    #: `patron_access.code_digest` of the code, never the code.
    pending_email_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pending_email_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    #: SHA-256 of the secret in the address of the patron's due dates feed
    #: (`patron_access.open_feed`), or None while they have none. Unkeyed, as
    #: `ValidationCaller.secret_hash` is: the secret is 256 random bits made
    #: here. Cleared by a password change or reset, so a new password also
    #: ends a feed somebody else subscribed to.
    due_feed_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)


class PatronCode(Base):
    """A one time code for a patron: the desk's invite or reset, or a reset the patron asked for.

    **Only an HMAC of the normalised code is stored**, keyed with `SECRET_KEY`
    (`patron_access.code_digest` says why keyed). Not bcrypt, unlike a member's
    reset code: this one is found without a username, so it needs an indexed
    digest, as a station secret does. Sixty bits against the join route's
    limiter and a seven day life is the bound.

    **One live code from the desk per patron**: `patron_access.issue_code`
    deletes the desk's previous unused one before writing a new one. A reset
    the patron asked for ends nothing, and redeeming a reset ends the rest.
    Redeemed by compare and set on `used_at`, so two tabs racing with one code
    open one account.
    """

    __tablename__ = "patron_codes"
    __table_args__ = (
        CheckConstraint(_enum_check("purpose", PatronCodePurpose), name="ck_patron_codes_purpose"),
        CheckConstraint(_enum_check("delivery", CodeDelivery), name="ck_patron_codes_delivery"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    #: No cascade, for `PatronAccount.patron_id`'s reason.
    patron_id: Mapped[int] = mapped_column(Integer, ForeignKey("patrons.id"), nullable=False, index=True)
    #: A `PatronCodePurpose`.
    purpose: Mapped[str] = mapped_column(String(8), nullable=False)
    code_digest: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    #: A `CodeDelivery`.
    delivery: Mapped[str] = mapped_column(String(8), nullable=False)
    #: The admin who issued it, kept as a record so it outlives them.
    issued_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class PatronSession(Base):
    """One signed in patron, read on every request as a station's row is.

    **What makes sign out real**: a token names its row, and a row ended or
    gone ends the token at once, so one copied off a screen is dead once Sign
    out is pressed. `patron_access.live_session` holds the idle and the cap;
    `patrons.forget_accounts` deletes the rows with the account.

    AUTOINCREMENT on SQLite for `Station`'s reason: an id a token names is
    never handed out twice.
    """

    __tablename__ = "patron_sessions"
    __table_args__ = ({"sqlite_autoincrement": True},)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    #: No cascade, for `PatronAccount.patron_id`'s reason.
    account_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("patron_accounts.id"), nullable=False, index=True
    )
    #: The Lectern it was opened at, or None from home. No foreign key: a
    #: device revoked or deleted ends the session by `patron_access`'s check,
    #: and a dangling id names nothing live.
    device_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


#: Longest `patron_sign_in_failures.key`: `name:` or `door:` and a SHA 256 hex
#: digest of the name (`patron_access._name_key` says why a digest).
PATRON_FAILURE_KEY_MAX: Final = 69


class PatronSignInFailure(Base):
    """A count of failed patron sign ins under one key, **in the database**.

    The in process limiter forgets on a restart, and a restart is a reset an
    attacker can ask for, so every count that decides a rest or a hold lives
    here (826 design, section 5). Three kinds of key, written only by
    `patron_access`:

    * `name:<digest>`, a digest of the normalised username, **whether or not
      an account holds it**, so an unknown name rests and is held exactly as a
      known one does and the refusal is no roster. Reads the two running
      counts, which take each guess before its password is compared.
    * `door:<digest>`, the same for the validation door's checks, apart from
      the sign in's row so a stranger at a proxy holds nobody's sign in. It
      never holds; each rest doubles the last, up to a day
      (`patron_access.validate`).
    * `deployment`, one row: the failures in the current hour across sign in,
      join and the door, which pages the admins at a ceiling. Reads the window.
    """

    __tablename__ = "patron_sign_in_failures"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(PATRON_FAILURE_KEY_MAX), nullable=False, unique=True)
    #: Wrong since the last rest began or the last success; a rest zeroes it.
    in_a_row: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    #: Wrong since the last success; reaching the hold ceiling stamps `held_at`.
    since_success: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    resting_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    held_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    window_started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    in_window: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    #: Whether this window has paged the admins already, so it pages once.
    window_paged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    last_failed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class Loan(Base):
    __tablename__ = "loans"

    # A book is in one person's hands at a time. Three code paths had to agree
    # on that (lending, merging two records, trashing one), and one of them
    # historically did not: a merge left both books' open loans open, so the
    # merged book was out with two people at once and the UI showed whichever
    # the query returned first.
    #
    # A partial unique index, which SQLite supports, so the rule holds even if
    # a fourth path is added later and forgets. Partial rather than plain,
    # because a book returned and lent again is two rows with the same
    # `book_id`, and only the open ones are exclusive.
    #
    # The second constraint is the borrower rule, whose one spelling is
    # `ONE_BORROWER_SQL` above. In the database rather than only in
    # `LoanCreate`, for the same reason as the index above: the schema guards
    # one writer, and a restore, an import or the next endpoint added does not
    # go through it. `LoanCreate` is the writer this constraint exists because
    # you cannot rely on.
    __table_args__ = (
        Index(
            "uq_loans_one_open_per_book",
            "book_id",
            unique=True,
            sqlite_where=text("returned_at IS NULL"),
            postgresql_where=text("returned_at IS NULL"),
        ),
        CheckConstraint(ONE_BORROWER_SQL, name="ck_loans_one_borrower"),
        CheckConstraint(LOST_IS_CLOSED_SQL, name="ck_loans_lost_is_closed"),
        CheckConstraint(WHOLE_CLAIM_SQL, name="ck_loans_whole_claim"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    book_id: Mapped[int] = mapped_column(Integer, ForeignKey("books.id"), nullable=False, index=True)
    # Null when the book went to somebody with no account. See loaned_to_name.
    loaned_to_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=True, index=True
    )
    # A borrower who is not a member: a neighbour, a colleague, a book club.
    # The whole point of recording a loan is remembering who has the book, and
    # the people most likely to keep one are exactly those who will never have
    # an account here. Free text, capped, and never joined on.
    loaned_to_name: Mapped[str | None] = mapped_column(String(BORROWER_NAME_MAX), nullable=True)
    # A registered borrower with no account: `Patron`. No `ondelete`, on
    # purpose: a patron leaves through `patrons.erase`, which clears this and
    # stamps `borrower_anonymised_at` first, and the foreign key refuses any
    # other path that would leave a loan pointing at nobody.
    loaned_to_patron_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("patrons.id"), nullable=True, index=True
    )
    # When this loan's borrower was erased, or null. The marker that lets a
    # loan name nobody without being a loan nobody recorded a borrower for:
    # `ck_loans_one_borrower` admits no borrower only beside it.
    borrower_anonymised_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    loaned_by_user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    # Indexed for the library's statistics, which count the loans issued in a
    # period (`analytics._issued_on`): four range reads per overview, each a
    # scan of every loan kept without it.
    loaned_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    returned_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # When this loan was declared lost, or null for a loan that came back or is
    # still out. Stamped with `returned_at` at one instant by
    # `lending.close_as_lost` alone (ticket 844), so a lost loan is closed by
    # the column every open reader already reads, and this is what tells a
    # lost close from a return wherever the loan is shown.
    lost_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Who declared it lost, or null where `lost_at` is or the ticker declared
    # it (`circulation.declare_overdue_lost`). Never served beyond the
    # admin who may read the loan's history; users are never deleted, so the
    # key needs no `ondelete`.
    lost_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", name="fk_loans_lost_by_user_id"), nullable=True
    )

    # When the borrower said they brought this loan back and the copy was not
    # found, or null. **A claim keeps the loan open** (owner, Q189): it stops
    # the chase and the overdue count at this instant, and ends by a return,
    # which counts the late days to it, by a declare lost, or by withdrawing
    # it, which clears both columns. A returned loan keeps it, so the record
    # still says the patron claimed. Written by `lending.claim` and
    # `lending.withdraw_claim` alone; `ck_loans_whole_claim` holds the pair.
    claimed_returned_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # The admin who recorded the claim, or null where `claimed_returned_at` is.
    claimed_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", name="fk_loans_claimed_by_user_id"), nullable=True
    )

    # Optional. A loan with no due date is still a loan, and most library lending
    # has no deadline. It exists so an open loan can be called overdue by
    # something other than a person remembering, which is the only reason to
    # record a loan in the first place.
    due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # How many times the desk has renewed this loan, which `LoanRule` caps.
    # Written by `lending.renew` alone.
    renewals: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    # When the desk last renewed this loan, or null if it never has. Written by
    # `lending.renew` alone, which refuses another renewal within
    # `lending.RENEWAL_REPEAT_WINDOW` of it, so two desks scanning the same
    # copy spend one renewal rather than two.
    renewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # The overdue rule this loan is charged under, or null for nothing charged:
    # `fees.terms_for` taken at issue and again at each renewal, by
    # `fees.stamp` alone (owner, Q70). So a rule, a category or a no fees mark
    # changed while the loan is out moves nothing until it is renewed. A loan
    # to a member or a typed name is never stamped. A rule is superseded and
    # never deleted, so the key never dangles.
    fee_rule_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("fee_rules.id", name="fk_loans_fee_rule_id"), nullable=True, index=True
    )

    # The admin who lent this loan past the borrower's loan limit, or null for
    # a loan within it (ticket 841, design section 5). Written once, at issue,
    # by `routers/loans.py::_lend` alone, and only when an admin sent
    # `acknowledge_limit`. It names the lender and not the borrower, so
    # `patrons.erase` leaves it. Not indexed, like `loaned_by_user_id`:
    # nothing queries by it.
    lent_past_limit_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", name="fk_loans_lent_past_limit_by_user_id"), nullable=True
    )

    # Whether this is a reading room loan: lent for the day inside the building
    # from a shelf marked `CollectionAccess.READING_ROOM` (ticket 848, owner
    # Q195). Written once, at issue, by `routers/loans.py::_lend` alone. **Kept
    # on the loan rather than read off the shelf**, so marking the shelf open
    # later never turns a day loan into one `lending.renew` extends, and every
    # rendering says "Reading room" without reading the collection again. Such
    # a loan is never renewed, stamped with a fee rule, mailed to its patron or
    # moved off a closed day (owner, Q197).
    in_building: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")

    # When the overdue digest last went out on a channel for this loan, or null
    # if it never has. The whole state the digest keeps, and it is what makes the
    # difference between the two ways this feature goes wrong: without it the
    # digest either sends once and forgets a loan that is still out, or repeats
    # the same list into the library's channel every single run.
    #
    # Stamped only on a delivery that succeeded. A failure leaves it alone so
    # the next tick retries, which is why it is a timestamp on the loan rather
    # than a "sent" flag set before the request.
    notified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    # The same, for the patron's own notice (#24): when a mail about this loan
    # last reached the patron holding it. Its own column rather than
    # `notified_at`, so a failure on one audience never silences the other: one
    # stamp for both would let a digest that delivered hold back a patron whose
    # mail failed, for the whole reminder interval (owner, 2026-11-22).
    patron_notified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # When the due soon notice reached the patron (`notifications.due_soon_for_patrons`).
    # Null until then; a renewal after it makes the loan due soon again, once.
    due_soon_notified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # The due date the automatic renewal last tried this loan at (ticket 854,
    # Q393): the date it had before the try, renewed or not. A loan is tried
    # once per due date, so a refusal is mailed once and not every hour; a
    # hand renewal or a redate gives it a date not yet tried.
    auto_renewal_tried_for: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    book: Mapped[Book] = relationship("Book", back_populates="loans")
    loaned_to: Mapped[User | None] = relationship(
        "User", foreign_keys=[loaned_to_user_id], back_populates="loans_received"
    )
    loaned_by: Mapped[User] = relationship(
        "User", foreign_keys=[loaned_by_user_id], back_populates="loans_given"
    )
    loaned_to_patron: Mapped[Patron | None] = relationship("Patron")


#: The widest name of a field or a setting the staff action log keeps: a
#: settings field is named for what it switches, and a settings request by its
#: method and path, which runs past 64 (`staff_log.settings_route`).
STAFF_FIELD_MAX: Final = 128
#: The widest value the staff action log keeps on either side of a change: a
#: date and time, an id or a switch, never free text (`staff_log`).
STAFF_VALUE_MAX: Final = 32


class StaffActionEntry(Base):
    """One staff action, or one field it changed, in the staff action log
    (ticket 890, owner Q404): when, who, what kind, about which patron and
    loan, and the field with its value before and after.

    **One row per field changed**, so an edit of three fields is three rows
    with one `at`; an action that changes no field, an erasure, is one row
    with a null `field`. `before` and `after` are null where the field's value
    is withheld (`staff_log.WITHHELD`: a name, a contact detail, a card
    number) or was empty. Written by `staff_log` alone.

    **The patron and the loan are named by id only, with no foreign key**
    (owner Q404): an erasure or the loan retention deletes the row they name
    and leaves this one, with no person in it, until `staff_log.prune`
    deletes it after `staff_log.KEPT_DAYS`. `by_user_id` names staff, as
    `loaned_by_user_id` does.
    """

    __tablename__ = "staff_actions"

    __table_args__ = (
        # Ids never reused, for `Pickup`'s reason.
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Naive UTC, as every timestamp here. Indexed for the prune and the page.
    at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    by_user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", name="fk_staff_actions_by_user_id"), nullable=False, index=True
    )
    #: `DegradingEnum`, so a kind a newer build recorded reads as None rather
    #: than failing the log's page; nullable so the degrade has somewhere to
    #: land, as `CatalogueRosterEvent.action` is.
    action: Mapped[StaffAction | None] = mapped_column(DegradingEnum(StaffAction, 24), nullable=True)
    patron_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    loan_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    field: Mapped[str | None] = mapped_column(String(STAFF_FIELD_MAX), nullable=True)
    before: Mapped[str | None] = mapped_column(String(STAFF_VALUE_MAX), nullable=True)
    after: Mapped[str | None] = mapped_column(String(STAFF_VALUE_MAX), nullable=True)


#: The most days a loan period may run, and the most renewals a rule may allow:
#: bounds that refuse a typo rather than express a policy.
LOAN_PERIOD_MAX_DAYS: Final = 3650
RENEWALS_MAX: Final = 99
#: The longest an admin may keep a returned loan, in days, before "for ever" is
#: the honest setting. Read by `circulation.retention`.
RETENTION_MAX_DAYS: Final = LOAN_PERIOD_MAX_DAYS * 10
#: How many days a copy made ready waits on the counter where a rule names
#: no other (owner, Q103 of ticket 825).
PICKUP_HOLD_DEFAULT_DAYS: Final = 7
#: A suspension is off (both null) or whole: so many days per day late and a
#: cap, each at least one. A rate with no cap is refused, since Q394 caps it.
#: **Each IS NOT NULL is load bearing**: a CHECK passes on NULL, and `NULL >= 1`
#: is NULL, so without them a rate with no cap would be stored.
LOAN_RULE_SUSPENSION_SQL: Final = (
    "(suspension_days_per_late_day IS NULL AND suspension_max_days IS NULL) "
    "OR (suspension_days_per_late_day IS NOT NULL AND suspension_max_days IS NOT NULL "
    "AND suspension_days_per_late_day >= 1 AND suspension_max_days >= 1)"
)


class LoanRule(Base):
    """What the circulation desk applies to a loan it issues or renews.

    **A row rather than a constant or a setting** (ticket 25, read against
    Koha): a household has one rule, an institution one per patron category
    that opted in to terms of its own (owner, Q139 and Q140), one per
    collection and one per cell of the two (ticket 848, Q192 to Q194). At most
    one row per key, `uq_loan_rules_one_per_key`; `circulation.terms_for` is
    which row each half of a loan's terms follows.

    **Mutable, unlike a fee rule**: a loan copies its due date at issue and
    reads its terms again at each renewal, so no history is needed to explain
    a past loan.

    * `category_id`: null is the default terms, every borrower whose category
      has no row of its own. A retired category's rows are deleted with the
      retirement, since nothing references them.
    * `collection_id`: null is every copy. **No `ondelete`**: the collection
      delete deletes its rows in its own transaction
      (`circulation.collection_gone`), so a statement run past it fails rather
      than leaving a row binding nothing. Collections never reissue an id.
    * `loan_period_days`: the desk's due date, from the day of issue. Null
      issues a loan with no due date, which is how a household lends.
    * `renewals_allowed`: how many times the desk renews one loan.
    * `max_concurrent_loans`: how many open loans one patron may hold. Null is
      no limit. **Null on every row naming a collection**
      (`ck_loan_rules_shelf_sets_no_limits`): a limit is about the borrower,
      so the category's row carries it (Q194).
    * `max_open_requests`: how many live requests one patron may hold. Null is
      no limit. Enforced at every request door, the patron's and the desk's,
      through `circulation.request_limit`.
    * `pickup_hold_days`: how many days a copy made ready for this borrower
      waits on the counter (owner, Q103), counted by `circulation.ready_until`.
      **The borrower half**, like the limits: a row naming a collection
      carries one that nothing reads.
    * `renew_not_before_days`: a renewal is refused until this many days
      before the loan is due (owner, Q317 of ticket 855). Null is off, the
      default. **The item half**, like the period: `lending.renewable_from`.
    * `hard_due_on`: a date no due date the desk computes or a renewal gives
      passes; a later one is shortened to the library's closing that day,
      never refused (owner, Q318). Null is none. **The borrower half, and
      null on every row naming a collection**
      (`ck_loan_rules_shelf_sets_no_hard_due`): it is a patron category's
      term end. `circulation.hard_due`.
    * `overdue_block_at`: how many overdue loans stop this patron borrowing
      until one comes back (owner, Q390 of ticket 851). Null is off, the
      default. **The borrower half, and null on every row naming a
      collection** (`ck_loan_rules_shelf_sets_no_overdue_block`), as a limit
      is. `circulation.restriction`.
    * `suspension_days_per_late_day`, `suspension_max_days`: a late return
      earns this many days without borrowing for each day late, at most the
      second, **instead of an overdue fee** (owner, Q394 of ticket 858): a
      category suspends or charges, never both. Both null is off, the
      default; one without the other is refused (`ck_loan_rules_suspension`).
      **The borrower half, and null on every row naming a collection**
      (`ck_loan_rules_shelf_sets_no_suspension`). `circulation.suspend`.
    * `auto_renews`: whether this category's loans renew by themselves before
      they fall due (owner, Q393 of ticket 854). Off, the default. **The
      borrower half**, like the limits: a row naming a collection carries one
      that nothing reads, and its terms screen sends none.
      `circulation.renew_by_itself`.
    """

    __tablename__ = "loan_rules"
    __table_args__ = (
        # An expression index, which SQLite reflection does not see: a
        # `batch_alter_table("loan_rules")` rebuilds the table without it,
        # silently. A migration rebuilding the table drops and creates it
        # outside the batch, as `f848a2c7d1e3` does, and checks it survives.
        Index(
            "uq_loan_rules_one_per_key",
            text("coalesce(category_id, 0)"),
            text("coalesce(collection_id, 0)"),
            unique=True,
        ),
        CheckConstraint(
            "loan_period_days IS NULL OR "
            f"(loan_period_days >= 1 AND loan_period_days <= {LOAN_PERIOD_MAX_DAYS})",
            name="ck_loan_rules_period",
        ),
        CheckConstraint(
            f"renewals_allowed >= 0 AND renewals_allowed <= {RENEWALS_MAX}", name="ck_loan_rules_renewals"
        ),
        CheckConstraint(
            "max_concurrent_loans IS NULL OR max_concurrent_loans >= 1", name="ck_loan_rules_concurrent"
        ),
        CheckConstraint("max_open_requests IS NULL OR max_open_requests >= 1", name="ck_loan_rules_requests"),
        CheckConstraint(
            f"pickup_hold_days >= 1 AND pickup_hold_days <= {LOAN_PERIOD_MAX_DAYS}",
            name="ck_loan_rules_pickup_hold",
        ),
        CheckConstraint(
            "collection_id IS NULL OR (max_concurrent_loans IS NULL AND max_open_requests IS NULL)",
            name="ck_loan_rules_shelf_sets_no_limits",
        ),
        CheckConstraint(
            "renew_not_before_days IS NULL OR "
            f"(renew_not_before_days >= 1 AND renew_not_before_days <= {LOAN_PERIOD_MAX_DAYS})",
            name="ck_loan_rules_renew_not_before",
        ),
        CheckConstraint(
            "collection_id IS NULL OR hard_due_on IS NULL", name="ck_loan_rules_shelf_sets_no_hard_due"
        ),
        CheckConstraint(
            "overdue_block_at IS NULL OR overdue_block_at >= 1", name="ck_loan_rules_overdue_block"
        ),
        CheckConstraint(
            "collection_id IS NULL OR overdue_block_at IS NULL",
            name="ck_loan_rules_shelf_sets_no_overdue_block",
        ),
        CheckConstraint(LOAN_RULE_SUSPENSION_SQL, name="ck_loan_rules_suspension"),
        CheckConstraint(
            "collection_id IS NULL OR suspension_days_per_late_day IS NULL",
            name="ck_loan_rules_shelf_sets_no_suspension",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("patron_categories.id"), nullable=True
    )
    collection_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("collections.id"), nullable=True)
    loan_period_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    renewals_allowed: Mapped[int] = mapped_column(Integer, nullable=False)
    max_concurrent_loans: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_open_requests: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pickup_hold_days: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=PICKUP_HOLD_DEFAULT_DAYS,
        server_default=str(PICKUP_HOLD_DEFAULT_DAYS),
    )
    renew_not_before_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    hard_due_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    overdue_block_at: Mapped[int | None] = mapped_column(Integer, nullable=True)
    suspension_days_per_late_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    suspension_max_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    auto_renews: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")


#: A free rule carries nothing but its key; a charging rule carries an amount,
#: a period, a grace and the closed days switch, and may carry a cap.
FEE_RULE_SHAPE_SQL: Final = (
    "(amount_minor IS NULL AND grace_days IS NULL AND cap_minor IS NULL AND skip_closed_days IS NULL) "
    "OR (amount_minor IS NOT NULL AND grace_days IS NOT NULL AND skip_closed_days IS NOT NULL)"
)


class FeeRule(Base):
    """What a late loan is charged, for one key of patron category and collection.

    **Append only** (owner, Q70): a change inserts a row and stamps
    `superseded_at` on the one it replaces, in one transaction, and removing a
    key stamps it with no successor. No route updates a rule's fields or
    deletes a row, so which rule charged a fee is a join, never a
    reconstruction. `uq_fee_rules_one_current_per_key` holds one current rule
    per key on both engines; `fees.terms_for` is which key a loan follows.

    * `category_id` null is every patron with no category; `collection_id` null
      is every copy. **`collection_id` carries no foreign key**, like
      `circulation_months` keys a book: deleting a collection supersedes its
      rules (`fees.collection_gone`) and the history keeps the id.
    * `amount_minor` null is a **free rule**, which charges nothing and stops
      the lookup, so "children pay nothing" never reaches a collection's
      charge. It carries no period, grace or cap (`FEE_RULE_SHAPE_SQL`).
    * `per`, `grace_days`, `cap_minor`, `skip_closed_days`: `fees.charge`.

    Timestamps are naive UTC.
    """

    __tablename__ = "fee_rules"
    __table_args__ = (
        Index(
            "uq_fee_rules_one_current_per_key",
            text("coalesce(category_id, 0)"),
            text("coalesce(collection_id, 0)"),
            unique=True,
            sqlite_where=text("superseded_at IS NULL"),
            postgresql_where=text("superseded_at IS NULL"),
        ),
        CheckConstraint(FEE_RULE_SHAPE_SQL, name="ck_fee_rules_shape"),
        CheckConstraint(
            _enum_check("per", FeePer, only_where="amount_minor IS NOT NULL"), name="ck_fee_rules_per"
        ),
        CheckConstraint(
            f"amount_minor IS NULL OR (amount_minor >= 1 AND amount_minor <= {FEE_AMOUNT_MAX_MINOR})",
            name="ck_fee_rules_amount",
        ),
        CheckConstraint(
            f"grace_days IS NULL OR (grace_days >= 0 AND grace_days <= {FEE_GRACE_DAYS_MAX})",
            name="ck_fee_rules_grace",
        ),
        CheckConstraint(
            f"cap_minor IS NULL OR (cap_minor >= 1 AND cap_minor <= {FEE_CAP_MAX_MINOR})",
            name="ck_fee_rules_cap",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("patron_categories.id"), nullable=True, index=True
    )
    collection_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    amount_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    per: Mapped[FeePer | None] = mapped_column(String(10), nullable=True)
    grace_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cap_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    skip_closed_days: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    created_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id"),
        nullable=True,
        info={"provenance": "models.FeeRule, docs/data-model.md"},
    )
    # `active_history` loads the stored value before a write, so a second
    # stamp on a superseded rule is seen as one rather than as a first.
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, active_history=True)


class CardFeeRule(Base):
    """What the yearly card fee is, for one patron category or the default.

    **Append only, as `FeeRule` is**, with one current row per category
    (`uq_card_fee_rules_one_current_per_key`), the default being null. Keyed
    by category alone, since the fee is for the card and no copy is involved.
    `amount_minor` null is a free rule, which charges nothing and stops the
    lookup, so "children pay no card fee" never reaches the default's charge.
    `fees.card_fee_rule_for` is which rule a patron follows. A card fee copies
    the amount when it is charged (`Fee.card_fee_rule_id`), so a later change
    moves no fee already written. Timestamps are naive UTC.
    """

    __tablename__ = "card_fee_rules"
    __table_args__ = (
        Index(
            "uq_card_fee_rules_one_current_per_key",
            text("coalesce(category_id, 0)"),
            unique=True,
            sqlite_where=text("superseded_at IS NULL"),
            postgresql_where=text("superseded_at IS NULL"),
        ),
        CheckConstraint(
            f"amount_minor IS NULL OR (amount_minor >= 1 AND amount_minor <= {FEE_AMOUNT_MAX_MINOR})",
            name="ck_card_fee_rules_amount",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("patron_categories.id"), nullable=True, index=True
    )
    amount_minor: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    created_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id"),
        nullable=True,
        info={"provenance": "models.CardFeeRule, docs/data-model.md"},
    )
    # `active_history` for the reason `FeeRule.superseded_at` gives.
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, active_history=True)


class AppendOnlyRefused(ValueError):
    """An ORM write to a stored fee rule other than its one stamp."""


def _a_rule_is_only_superseded(
    _mapper: Mapper[FeeRule | CardFeeRule], _connection: Connection, rule: FeeRule | CardFeeRule
) -> None:
    """Refuse a flush that changes a stored rule's key or terms, or restamps
    it: without this an edit to `amount_minor` flushes cleanly, and every loan
    stamped with the rule (Q70) names terms that changed under it. The one
    change allowed is `superseded_at` going from null to a time. `fees._supersede`
    writes in bulk, which fires no mapper event, and its criteria keep it to
    current rows."""
    changed = {attribute.key: attribute.history for attribute in inspect(cast(Base, rule)).attrs}
    stamp = changed.pop("superseded_at")
    first_stamp = list(stamp.deleted) == [None] and None not in stamp.added
    restamped = stamp.has_changes() and not first_stamp
    if restamped or any(history.has_changes() for history in changed.values()):
        raise AppendOnlyRefused(f"fee rule {rule.id} is append only: supersede it and insert another")


event.listen(FeeRule, "before_update", _a_rule_is_only_superseded)
event.listen(CardFeeRule, "before_update", _a_rule_is_only_superseded)


#: The most a single fee may be, under the bound of a 32 bit integer column.
#: An uncapped rule at its largest amount passes it only after decades out, so
#: `fees.freeze` writes no more than this rather than failing the return.
FEE_MAX_MINOR: Final = 1_000_000_000
#: How long a hand charge's reason may run, a line on a receipt.
FEE_REASON_MAX: Final = 200

#: Which columns each kind of fee carries. An overdue fee names the rule it
#: was frozen under and the days a receipt states, "6 days late, 2 free"; a hand
#: charge names none of that and requires a reason in their place; a card fee
#: names its card fee rule, and the registration dates once settling moved
#: them, the prior one null where the registration had no end. A lost loan's
#: replacement fee names where its amount came from and, once its copy is
#: found, when; a processing fee names none of it. Only a replacement carries
#: either column (ticket 844).
FEE_KIND_COLUMNS_SQL: Final = (
    f"(kind = '{FeeKind.OVERDUE}' AND fee_rule_id IS NOT NULL AND late_days IS NOT NULL "
    "AND charged_days IS NOT NULL AND reason IS NULL AND card_fee_rule_id IS NULL "
    "AND extends_from IS NULL AND extended_to IS NULL "
    "AND replacement_source IS NULL AND found_at IS NULL) "
    f"OR (kind = '{FeeKind.MANUAL}' AND fee_rule_id IS NULL AND late_days IS NULL "
    "AND charged_days IS NULL AND reason IS NOT NULL AND length(trim(reason)) > 0 "
    "AND card_fee_rule_id IS NULL AND extends_from IS NULL AND extended_to IS NULL "
    "AND replacement_source IS NULL AND found_at IS NULL) "
    f"OR (kind = '{FeeKind.CARD_FEE}' AND fee_rule_id IS NULL AND late_days IS NULL "
    "AND charged_days IS NULL AND reason IS NULL AND card_fee_rule_id IS NOT NULL AND loan_id IS NULL "
    "AND (extends_from IS NULL OR extended_to IS NOT NULL) "
    "AND replacement_source IS NULL AND found_at IS NULL) "
    f"OR (kind = '{FeeKind.REPLACEMENT}' AND fee_rule_id IS NULL AND late_days IS NULL "
    "AND charged_days IS NULL AND reason IS NULL AND card_fee_rule_id IS NULL "
    "AND extends_from IS NULL AND extended_to IS NULL AND replacement_source IS NOT NULL) "
    f"OR (kind = '{FeeKind.PROCESSING}' AND fee_rule_id IS NULL AND late_days IS NULL "
    "AND charged_days IS NULL AND reason IS NULL AND card_fee_rule_id IS NULL "
    "AND extends_from IS NULL AND extended_to IS NULL "
    "AND replacement_source IS NULL AND found_at IS NULL)"
)
#: How long a fee's kind may run: `replacement`, the longest.
FEE_KIND_MAX: Final = 12
#: A fee names its patron until it is anonymised, and then names nobody beside
#: the stamp, as `ck_loans_one_borrower` treats a loan.
FEE_ONE_PATRON_SQL: Final = (
    "(patron_id IS NOT NULL AND anonymised_at IS NULL) OR (patron_id IS NULL AND anonymised_at IS NOT NULL)"
)


class Fee(Base):
    """One charge to one patron: a late loan's fee, a charge by hand, or the
    yearly card fee.

    **Money owed to the library, so a row is never edited away.** An overdue
    fee is written by `fees.freeze` at a return or before a late loan is
    renewed, and nowhere else; its amount, days and rule are what the loan owed
    then and never move. The amount is in minor units of `currency`, the
    library's when it was charged, so a later change of currency never turns
    cents into yen.

    * `patron_id` is cleared, beside `anonymised_at`, when the patron is erased
      (`patrons.erase`) or once the fee is settled and older than the loan
      retention period (`fees.anonymise_settled_before`): the amounts and
      dates stay for the library's accounts and the person goes.
    * `loan_id` is cleared when the loan goes: a purge of the book
      (`lending.count_out`), the retention prune, erasure or that
      anonymising. The prune keeps a loan a fee is still owed on
      (`lending._came_back_before`).

    What is still owed is the amount less its `FeeSettlement` rows, a voided
    receipt's left out (`fees.balance`); nothing stores it.
    * `charged_by_user_id` is the admin who wrote a hand charge or a card fee,
      null for a fee the desk froze.
    * A card fee settled in full moves the patron's `expires_on` on a year and
      keeps both dates (`extends_from`, `extended_to`); a void reopening it
      moves the date back where nobody has edited it since (`fees.void`).
    * A replacement fee is charged at a declare lost with its processing fee
      beside it (`fees.charge_loss`), `charged_by_user_id` null for the
      ticker. `found_at` is stamped once, when its copy is found
      (`fees.found`), and is the one column of a replacement written after
      insert: what was left of it is cancelled then, and what was paid is due
      back (`fees.refund_due`).

    Timestamps are naive UTC.
    """

    __tablename__ = "fees"
    __table_args__ = (
        CheckConstraint(_enum_check("kind", FeeKind), name="ck_fees_kind"),
        CheckConstraint(FEE_KIND_COLUMNS_SQL, name="ck_fees_kind_columns"),
        CheckConstraint(
            _enum_check("replacement_source", ReplacementSource, nullable=True),
            name="ck_fees_replacement_source",
        ),
        CheckConstraint(FEE_ONE_PATRON_SQL, name="ck_fees_one_patron"),
        CheckConstraint(f"amount_minor >= 1 AND amount_minor <= {FEE_MAX_MINOR}", name="ck_fees_amount"),
        CheckConstraint(
            "(late_days IS NULL OR late_days >= 0) AND (charged_days IS NULL OR charged_days >= 0)",
            name="ck_fees_days",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patron_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("patrons.id"), nullable=True, index=True
    )
    anonymised_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    loan_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("loans.id"), nullable=True, index=True)
    kind: Mapped[FeeKind] = mapped_column(String(FEE_KIND_MAX), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    late_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    charged_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fee_rule_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("fee_rules.id"), nullable=True, index=True
    )
    reason: Mapped[str | None] = mapped_column(String(FEE_REASON_MAX), nullable=True)
    card_fee_rule_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("card_fee_rules.id", name="fk_fees_card_fee_rule_id"), nullable=True, index=True
    )
    # Set by `fees` when a card fee is settled in full, and cleared when a void
    # reopens it: what `patrons.expires_on` was, and what it became.
    extends_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    extended_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    charged_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    charged_by_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    replacement_source: Mapped[ReplacementSource | None] = mapped_column(String(10), nullable=True)
    found_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


#: How long a waiver's or a void's reason may run, as a hand charge's.
SETTLEMENT_REASON_MAX: Final = FEE_REASON_MAX
#: How long a payment's `request_key` may run: a UUID in its text form.
REQUEST_KEY_MAX: Final = 36
#: A void names who voided it and why, or none of the three.
RECEIPT_VOID_SQL: Final = (
    "(voided_at IS NULL AND voided_by_user_id IS NULL AND void_reason IS NULL) "
    "OR (voided_at IS NOT NULL AND voided_by_user_id IS NOT NULL AND void_reason IS NOT NULL "
    "AND length(trim(void_reason)) > 0)"
)
#: How long a payer's name may run, as a borrower's name typed at the desk.
PAYER_NAME_MAX: Final = 120
#: A payer is named only on a payment for another patron, and only while the
#: receipt names its patron: the anonymisers clear the payer with the patron.
RECEIPT_PAYER_SQL: Final = (
    "payer_name IS NULL OR (for_another AND patron_id IS NOT NULL AND length(trim(payer_name)) > 0)"
)
#: Which columns each kind of settlement carries: a payment names its receipt
#: and who took it, a waiver who waived it and why, a write off at erasure
#: neither a receipt nor a reason, and a found copy's cancellation who recorded
#: the find and no reason, since finding the copy is the reason.
SETTLEMENT_KIND_COLUMNS_SQL: Final = (
    f"(kind = '{SettlementKind.PAYMENT}' AND receipt_id IS NOT NULL AND reason IS NULL "
    "AND by_user_id IS NOT NULL) "
    f"OR (kind = '{SettlementKind.WAIVER}' AND receipt_id IS NULL AND by_user_id IS NOT NULL "
    "AND reason IS NOT NULL AND length(trim(reason)) > 0) "
    f"OR (kind = '{SettlementKind.WRITE_OFF}' AND receipt_id IS NULL AND reason IS NULL) "
    f"OR (kind = '{SettlementKind.FOUND}' AND receipt_id IS NULL AND reason IS NULL "
    "AND by_user_id IS NOT NULL)"
)


class Receipt(Base):
    """One payment a patron made at the desk; the receipt number is the id.

    **Never edited, and voided rather than deleted.** A void stamps who, when
    and why, once, and its payments then stop counting against the fees they
    settled (`fees.balance`). `request_key` is the key the payment form made
    when it opened, unique, so a double submit is one receipt (`fees.pay`).
    `at_station` says it was taken on a joined station rather than a session.

    `for_another` marks money another person brought to the desk for this
    patron (ticket 825, section 7 of its third design); `taken_by_user_id`
    is the member who took it. `payer_name` is that person's name, kept only
    when they agreed to be named to the patron (Q161).

    `patron_id` is cleared beside `anonymised_at` as a fee's is, and
    `payer_name` with it, when the patron is erased or every fee it paid has
    been anonymised (`fees.anonymise_settled_before`). Timestamps are naive UTC.
    """

    __tablename__ = "receipts"
    __table_args__ = (
        CheckConstraint(_enum_check("method", PaymentMethod), name="ck_receipts_method"),
        CheckConstraint(FEE_ONE_PATRON_SQL, name="ck_receipts_one_patron"),
        CheckConstraint(f"total_minor >= 1 AND total_minor <= {FEE_MAX_MINOR}", name="ck_receipts_total"),
        CheckConstraint(RECEIPT_VOID_SQL, name="ck_receipts_void"),
        CheckConstraint(RECEIPT_PAYER_SQL, name="ck_receipts_payer"),
        UniqueConstraint("request_key", name="uq_receipts_request_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patron_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("patrons.id"), nullable=True, index=True
    )
    anonymised_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    total_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    method: Mapped[PaymentMethod] = mapped_column(String(10), nullable=False)
    taken_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    taken_by_user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    at_station: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    request_key: Mapped[str] = mapped_column(String(REQUEST_KEY_MAX), nullable=False)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    voided_by_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    void_reason: Mapped[str | None] = mapped_column(String(SETTLEMENT_REASON_MAX), nullable=True)
    for_another: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    payer_name: Mapped[str | None] = mapped_column(String(PAYER_NAME_MAX), nullable=True)


class FeeSettlement(Base):
    """One part of one fee settled: paid on a receipt, waived, or written off.

    **Append only**: the audit trail is these rows, each with who and when,
    and nothing updates or deletes one. A payment's row stops counting when
    its receipt is voided; the row itself stays. A write off is what
    `patrons.erase` leaves for the remainder, with nobody named as having
    chosen it. Timestamps are naive UTC.
    """

    __tablename__ = "fee_settlements"
    __table_args__ = (
        CheckConstraint(_enum_check("kind", SettlementKind), name="ck_fee_settlements_kind"),
        CheckConstraint(SETTLEMENT_KIND_COLUMNS_SQL, name="ck_fee_settlements_kind_columns"),
        CheckConstraint(
            f"amount_minor >= 1 AND amount_minor <= {FEE_MAX_MINOR}", name="ck_fee_settlements_amount"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    fee_id: Mapped[int] = mapped_column(Integer, ForeignKey("fees.id"), nullable=False, index=True)
    kind: Mapped[SettlementKind] = mapped_column(String(10), nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    receipt_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("receipts.id"), nullable=True, index=True
    )
    reason: Mapped[str | None] = mapped_column(String(SETTLEMENT_REASON_MAX), nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    by_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)


class Refund(Base):
    """Money given back to a patron on one fee: a found copy's paid replacement
    (ticket 844, owner Q186).

    **Changes no balance**: the fee is settled already, so this records money
    leaving the till and lowers what is due back (`fees.refund_due`), never
    what is owed. **Never edited, and voided rather than deleted**, as a
    receipt is: a void stamps who, when and why, once, and the refund stops
    counting. `request_key` is unique, so a double submit is one refund
    (`fees.give_refund`). `at_station` says a joined station gave it.

    `patron_id` is cleared beside `anonymised_at` as a receipt's is, at
    erasure or once its fee is anonymised (`fees.anonymise_settled_before`).
    Timestamps are naive UTC.
    """

    __tablename__ = "refunds"
    __table_args__ = (
        CheckConstraint(_enum_check("method", PaymentMethod), name="ck_refunds_method"),
        CheckConstraint(FEE_ONE_PATRON_SQL, name="ck_refunds_one_patron"),
        CheckConstraint(f"amount_minor >= 1 AND amount_minor <= {FEE_MAX_MINOR}", name="ck_refunds_amount"),
        CheckConstraint(RECEIPT_VOID_SQL, name="ck_refunds_void"),
        UniqueConstraint("request_key", name="uq_refunds_request_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patron_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("patrons.id"), nullable=True, index=True
    )
    anonymised_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    fee_id: Mapped[int] = mapped_column(Integer, ForeignKey("fees.id"), nullable=False, index=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    method: Mapped[PaymentMethod] = mapped_column(String(10), nullable=False)
    given_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    given_by_user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    at_station: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    request_key: Mapped[str] = mapped_column(String(REQUEST_KEY_MAX), nullable=False)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    voided_by_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    void_reason: Mapped[str | None] = mapped_column(String(SETTLEMENT_REASON_MAX), nullable=True)


#: The one change an ORM flush may make to a stored receipt or refund: its void, once.
_RECEIPT_VOID_COLUMNS: Final = frozenset({"voided_at", "voided_by_user_id", "void_reason"})


def _a_receipt_is_only_voided(
    _mapper: Mapper[Receipt | Refund], _connection: Connection, receipt: Receipt | Refund
) -> None:
    """Refuse a flush that changes a stored receipt or refund other than voiding
    it once. Without this an edit to `total_minor` flushes cleanly and the
    patron's balance moves with no row saying why, and an edit to a refund's
    amount moves what is due back. The anonymiser writes in bulk, which fires
    no mapper event, and its criteria keep it to settled rows."""
    state: InstanceState[Receipt | Refund] = inspect(receipt)
    for attribute in state.attrs:
        history = attribute.history
        if not history.has_changes():
            continue
        if attribute.key not in _RECEIPT_VOID_COLUMNS or any(old is not None for old in history.deleted):
            raise AppendOnlyRefused(f"{receipt.__tablename__} row {receipt.id} is only ever voided, once")


def _a_settlement_never_changes(
    _mapper: Mapper[FeeSettlement], _connection: Connection, settlement: FeeSettlement
) -> None:
    """Refuse every flush that changes a stored settlement: the audit trail is append only."""
    raise AppendOnlyRefused(f"fee settlement {settlement.id} is append only")


def _a_ledger_row_is_never_deleted(
    _mapper: Mapper[Receipt | FeeSettlement | Refund],
    _connection: Connection,
    row: Receipt | FeeSettlement | Refund,
) -> None:
    """Refuse a flush that deletes a stored receipt, settlement or refund: a void and
    the retention are how either stops counting or naming anybody, and a
    deleted payment moves a balance with no row saying why. A bulk delete fires
    no mapper event; `tests/test_fees.py` sweeps the source for one."""
    raise AppendOnlyRefused(f"{row.__tablename__} row {row.id} is never deleted")


def settled_minor(fee: type[Fee] | AliasedClass[Fee]) -> ColumnElement[int]:
    """How much of `fee` is settled, as a scalar subquery correlated to it.

    **The one spelling of what counts**: every settlement but a voided
    receipt's payments. `fees.balance`, the ledger retention and the loan
    prune's "still owed" all read it, so the three never disagree about
    whether a fee is paid. An outer join, so a waiver or a write off, which
    names no receipt, reads a null `voided_at` and counts.
    """
    return (
        select(func.coalesce(func.sum(FeeSettlement.amount_minor), 0))
        .select_from(FeeSettlement)
        .outerjoin(Receipt, Receipt.id == FeeSettlement.receipt_id)
        .where(FeeSettlement.fee_id == fee.id, Receipt.voided_at.is_(None))
        .scalar_subquery()
    )


event.listen(Receipt, "before_update", _a_receipt_is_only_voided)
event.listen(FeeSettlement, "before_update", _a_settlement_never_changes)
event.listen(Receipt, "before_delete", _a_ledger_row_is_never_deleted)
event.listen(FeeSettlement, "before_delete", _a_ledger_row_is_never_deleted)
event.listen(Refund, "before_update", _a_receipt_is_only_voided)
event.listen(Refund, "before_delete", _a_ledger_row_is_never_deleted)


class CirculationMonth(Base):
    """What one item's loans came to in one calendar month, once the loans are gone.

    Written by `lending` from the rows the retention prune or a purge deletes,
    in the transaction that deletes them, and read only by
    `analytics.loan_history` for an admin (owner, 2026-11-23: statistics ten
    years back). A private Book's loans are counted nowhere.

    **Not a loan, and it carries nothing about a borrower**: no patron, no
    member, no patron category and no day. In a small library a day level count
    re-identifies a visit, so the month is the finest grain. The month is the
    month the loan was issued; renewals and late returns count against it too.

    **No foreign key on `book_id`**, as on `OaiTombstone` and for its reason:
    the row outlives the Book, and a key would either take it with the Book or
    block the purge. The id stays meaningful because a Book id is never issued
    twice: `AUTOINCREMENT`, a Postgres sequence, and `harvest.wholesale`
    raising the counter past these rows after a restore. It names the copy,
    the item a split into works and items keeps.

    **`title` is null while the Book exists.** It is written only when a public
    Book is purged, or folded into a private one, so it names only an item that
    is gone; a live item is named at read time through the Shelf.
    """

    __tablename__ = "circulation_months"
    __table_args__ = (
        CheckConstraint("month >= 1 AND month <= 12", name="ck_circulation_months_month"),
        CheckConstraint(
            "issued >= 0 AND renewed >= 0 AND returned_late >= 0", name="ck_circulation_months_counts"
        ),
    )

    book_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    year: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False, index=True)
    month: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    title: Mapped[str | None] = mapped_column(String(TITLE_MAX), nullable=True)
    #: Loans issued that month, renewals made on them, and how many came back
    #: after their due date. Named apart from `loans.renewals` so a write to
    #: one is never read as a write to the other.
    issued: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    renewed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    returned_late: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


#: Widths of the keys a tally row is filed under. Each holds an enum value or a
#: short code, never free text, so a value past its width is a defect upstream.
TALLY_MEASURE_MAX = 32
TALLY_CODE_MAX = 40


class TallyMonth(Base):
    """How often one kind of event happened in one calendar month, under the
    dimensions in force at the event (owner, Q212 A and Q213 A).

    Written by `tallies` alone, in the transaction of the event, and summed in
    the database. **No Book, no patron, no member and no day**: a count per copy
    or per group of patrons finer than the month re-identifies a visit (owner,
    2026-11-23, and Q214 B), and a patron category is a group.

    **Sparse**: a row exists only for a combination that happened. A key the
    event had no value for holds `tallies.NONE_ID` or `tallies.NONE_CODE`,
    never null: the key is a primary key, and `ON CONFLICT` never matches one
    null with another, so every event without a collection would file a row of
    its own.

    **No foreign keys**, as on `CirculationMonth`: a collection, a category or
    a station deleted later keeps its history, and `collection_name`, the name at the
    latest event, names a collection that is gone. The year and month are the
    library's zone (`fees.zone`).

    `amount_minor` sums money in `currency` for the measures that carry an
    amount, and is 0 on every other row.
    """

    __tablename__ = "tally_months"
    __table_args__ = (
        CheckConstraint("month >= 1 AND month <= 12", name="ck_tally_months_month"),
        CheckConstraint("value >= 0", name="ck_tally_months_value"),
    )

    year: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    month: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    measure: Mapped[str] = mapped_column(String(TALLY_MEASURE_MAX), primary_key=True)
    #: The copy was on a restricted shelf at the event (`tallies.count`): a
    #: member's figure reads the rows where it is false.
    restricted: Mapped[bool] = mapped_column(Boolean, primary_key=True, autoincrement=False)
    collection_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    format: Mapped[str] = mapped_column(String(TALLY_CODE_MAX), primary_key=True)
    patron_category_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    borrower_kind: Mapped[str] = mapped_column(String(TALLY_CODE_MAX), primary_key=True)
    door: Mapped[str] = mapped_column(String(TALLY_CODE_MAX), primary_key=True)
    #: The station a loan event happened at (`tallies.Dims.station_id`), by
    #: id alone. A station deleted later keeps its history under its id; the
    #: server default fills the rows written before the column, and an older
    #: archive's on restore.
    station_id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=False, server_default="0"
    )
    #: What kind of the measure it was: a refused renewal's reason, an
    #: addition's origin, a notice's channel.
    detail: Mapped[str] = mapped_column(String(TALLY_CODE_MAX), primary_key=True)
    currency: Mapped[str] = mapped_column(String(CURRENCY_LENGTH), primary_key=True)
    collection_name: Mapped[str | None] = mapped_column(String(COLLECTION_NAME_MAX), nullable=True)
    value: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    amount_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)


class TallyDay(Base):
    """How often one kind of event happened on one day, library wide.

    **No dimension but `restricted`** (owner, Q214 B): a day count naming no
    copy and no group of patrons re-identifies nobody, and the desk and the
    cash up need the day. `restricted` names neither; it keeps a restricted
    shelf's events out of a member's figure (`tallies`). Written by
    `tallies` beside every `TallyMonth` row; the day is the library's zone.
    """

    __tablename__ = "tally_days"
    __table_args__ = (CheckConstraint("value >= 0", name="ck_tally_days_value"),)

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    measure: Mapped[str] = mapped_column(String(TALLY_MEASURE_MAX), primary_key=True)
    #: The copy was on a restricted shelf at the event (`tallies.count`): a
    #: member's figure reads the rows where it is false.
    restricted: Mapped[bool] = mapped_column(Boolean, primary_key=True, autoincrement=False)
    value: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class TallyHour(Base):
    """How often one kind of event happened at one hour of one weekday, summed
    over a month: the busy times (owner, Q214 B).

    **No date inside the month**, so a cell is a habit rather than a visit.
    `weekday` is ISO, Monday 1; the hour is the library's zone.
    """

    __tablename__ = "tally_hours"
    __table_args__ = (
        CheckConstraint("month >= 1 AND month <= 12", name="ck_tally_hours_month"),
        CheckConstraint("weekday >= 1 AND weekday <= 7", name="ck_tally_hours_weekday"),
        CheckConstraint("hour >= 0 AND hour <= 23", name="ck_tally_hours_hour"),
        CheckConstraint("value >= 0", name="ck_tally_hours_value"),
    )

    year: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    month: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    weekday: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    hour: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    measure: Mapped[str] = mapped_column(String(TALLY_MEASURE_MAX), primary_key=True)
    #: The copy was on a restricted shelf at the event (`tallies.count`): a
    #: member's figure reads the rows where it is false.
    restricted: Mapped[bool] = mapped_column(Boolean, primary_key=True, autoincrement=False)
    value: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class BorrowerYear(Base):
    """That one patron borrowed at least once in one calendar year (owner, Q215 B).

    The one analytics table keyed by a patron, so it holds the least that
    answers ISO 2789's active users after the loans themselves are deleted:
    **no copy, no date, no count**. Written by `tallies` alone, at the issue;
    a private copy's loan writes nothing. **Erased with the patron**
    (`tallies.forget_borrowers`, and the foreign key cascades besides), so an
    erased patron leaves the years they borrowed in short by one. The year is
    the library's zone.
    """

    __tablename__ = "borrower_years"

    patron_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("patrons.id", ondelete="CASCADE"), primary_key=True, autoincrement=False
    )
    year: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)


#: The longest search term kept: the public listing's own cap (`routers.public.SEARCH_MAX`).
SEARCH_TERM_MAX = 200
#: A hex HMAC-SHA256.
SEARCH_DIGEST_LENGTH = 64


class SearchTerm(Base):
    """A catalogue search that found nothing, by the days it was typed on (owner, Q227 B).

    **The term itself only once it was typed on `tallies.TERM_DAYS` days**:
    before that the row holds a keyed digest of it, so a name typed into the
    wrong box once is never written down. **No address, no door, no time of
    day.** A row lives `tallies.TERM_KEPT` from its first day and is deleted
    after, so no term is older than that. Written by `tallies` alone.
    """

    __tablename__ = "search_terms"
    __table_args__ = (CheckConstraint("days >= 1", name="ck_search_terms_days"),)

    #: `tallies._digest` of the folded term: what a second day finds the row by.
    digest: Mapped[str] = mapped_column(String(SEARCH_DIGEST_LENGTH), primary_key=True)
    #: The folded term, or None until it recurred on enough days.
    term: Mapped[str | None] = mapped_column(String(SEARCH_TERM_MAX), nullable=True)
    #: The library's day the term first found nothing: the row's age.
    first_day: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    #: The library's day it last found nothing, so a day is counted once.
    last_day: Mapped[date] = mapped_column(Date, nullable=False)
    #: The distinct days it found nothing on.
    days: Mapped[int] = mapped_column(Integer, nullable=False, default=1)


#: The longest code a snapshot key holds: a format, an ownership, a condition,
#: each an enum value, or `snapshots.NONE_CODE`.
SNAPSHOT_CODE_MAX = 20


class SnapshotMonth(Base):
    """That one month end was snapshotted, when, and whether as it stood.

    **The ledger the catch up reads** (`snapshots.catch_up`): a month with a row
    here is never taken again, so a tick and the endpoint racing write it once,
    and the stock and register tables may be sparse (an empty library writes no
    cell) without a missing month reading as an empty one.

    `reconstructed` is true when the month was taken after the day its end
    fell on, or after a later month was due: the state it records is then the
    state of a later day, read back through the timestamps the rows carry, and
    the screen draws it hatched (design principle 6). Kept forever, as every
    snapshot table is (owner, Q228).
    """

    __tablename__ = "snapshot_months"
    __table_args__ = (CheckConstraint("month >= 1 AND month <= 12", name="ck_snapshot_months_month"),)

    year: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    month: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    taken_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    reconstructed: Mapped[bool] = mapped_column(Boolean, nullable=False)


class StockMonth(Base):
    """What the library held at one month end, by the dimensions of a copy.

    Written by `snapshots` alone, from `Shelf.of_the_library`, so a member's
    private Book counts nowhere. **No Book and no title**: a cell is a count.

    Two kinds of row, told apart by `cut` (`snapshots.Cut`). A **cell** splits
    every library copy, of any ownership, by restriction, collection, format,
    folded location, ownership, condition and purchase currency, and sums
    cleanly over any of them. A **whole** row holds the owned stock's copies and
    distinct titles, every dimension empty: titles do not sum over cells, since
    one title held in two collections is one title, so the two totals a reader
    needs are taken whole, once over every owned copy (`held`, an admin's) and
    once without the restricted shelves (`open`, a member's).

    **No foreign keys**, as on `CirculationMonth`: a collection deleted later
    keeps its history, and `collection_name` names it. A key with no value
    holds `snapshots.NONE_ID` or `NONE_CODE`, never null, so the primary key
    holds one row per cell.
    """

    __tablename__ = "stock_months"
    __table_args__ = (
        CheckConstraint("month >= 1 AND month <= 12", name="ck_stock_months_month"),
        CheckConstraint(
            "copies >= 0 AND titles >= 0 AND priced >= 0 AND priced_minor >= 0", name="ck_stock_months_counts"
        ),
    )

    year: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    month: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    cut: Mapped[str] = mapped_column(String(SNAPSHOT_CODE_MAX), primary_key=True)
    #: The copy was on a restricted shelf at the month end: a member's figure
    #: reads the cells where it is false.
    restricted: Mapped[bool] = mapped_column(Boolean, primary_key=True, autoincrement=False)
    collection_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    format: Mapped[str] = mapped_column(String(SNAPSHOT_CODE_MAX), primary_key=True)
    #: `Book.location` folded (`snapshots.location_key`), since it is free text.
    location_key: Mapped[str] = mapped_column(String(LOCATION_MAX), primary_key=True)
    ownership: Mapped[str] = mapped_column(String(SNAPSHOT_CODE_MAX), primary_key=True)
    condition: Mapped[str] = mapped_column(String(SNAPSHOT_CODE_MAX), primary_key=True)
    currency: Mapped[str] = mapped_column(String(CURRENCY_LENGTH), primary_key=True)
    collection_name: Mapped[str | None] = mapped_column(String(COLLECTION_NAME_MAX), nullable=True)
    copies: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: Distinct titles; on a whole row only, 0 on a cell.
    titles: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: Copies with a purchase price, and what those prices sum to in `currency`.
    priced: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    priced_minor: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)


class RegisterMonth(Base):
    """Who was on the patron register at one month end, per patron category.

    Written by `snapshots` alone. **A count over a group, never a patron**, and
    a group is patron data: a reader shows it to an admin alone and hides a
    cell under `analytics.SMALLEST_GROUP` (owner, Q216). `patron_category_id`
    is `snapshots.NONE_ID` for patrons in no category; no foreign key, so a
    category deleted later keeps its history.
    """

    __tablename__ = "register_months"
    __table_args__ = (
        CheckConstraint("month >= 1 AND month <= 12", name="ck_register_months_month"),
        CheckConstraint(
            "registered >= 0 AND valid >= 0 AND with_account >= 0 AND with_email >= 0 AND fee_exempt >= 0",
            name="ck_register_months_counts",
        ),
    )

    year: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    month: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    patron_category_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    registered: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: Cards unset or valid on the month's last day: DBS 9 (PAT1).
    valid: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    with_account: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    with_email: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fee_exempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class HoursMonth(Base):
    """The opening hours one month was scheduled for, from the table in force
    when it was taken (HRS1, HRS2).

    Written by `snapshots` alone, and only where an admin entered hours: no row
    for a month reads as no hours entered, never as a month closed throughout.
    The days are `OpeningHours.spans_on`'s, dated exceptions included.
    """

    __tablename__ = "hours_months"
    __table_args__ = (
        CheckConstraint("month >= 1 AND month <= 12", name="ck_hours_months_month"),
        CheckConstraint(
            "scheduled_minutes >= 0 AND open_days >= 0 AND closed_days >= 0", name="ck_hours_months_counts"
        ),
    )

    year: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    month: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    scheduled_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    open_days: Mapped[int] = mapped_column(Integer, nullable=False)
    closed_days: Mapped[int] = mapped_column(Integer, nullable=False)


class BalanceMonth(Base):
    """What patrons owed the library at one month end, per currency and age band (FEE3).

    Written by `snapshots` alone, from `fees.outstanding_at`: one row per band
    holding anything owed. A month taken before revision f6a1c3e8d052 added this
    table, or restored from an archive older than it, has no row whatever was
    owed, so no row reads as nothing owed only for a month taken after it. A
    reader of an earlier month asks `fees.outstanding_at` at its end, which is
    exact because the ledger is append only. The bands are `fees.OWED_BANDS`, by
    days since each fee was charged. Names no patron and no fee.
    """

    __tablename__ = "balance_months"
    __table_args__ = (
        CheckConstraint("month >= 1 AND month <= 12", name="ck_balance_months_month"),
        CheckConstraint("owed_minor >= 0 AND fees >= 0", name="ck_balance_months_counts"),
    )

    year: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    month: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    currency: Mapped[str] = mapped_column(String(3), primary_key=True)
    band: Mapped[str] = mapped_column(String(20), primary_key=True)
    owed_minor: Mapped[int] = mapped_column(BigInteger, nullable=False)
    fees: Mapped[int] = mapped_column(Integer, nullable=False)


#: The most visits one day may hold: well past any one building's door, so a
#: count this large is a typing slip rather than a busy day.
VISITS_A_DAY_MAX: Final = 100_000
#: The most one month typed in whole may hold.
VISITS_A_MONTH_MAX: Final = 31 * VISITS_A_DAY_MAX


class VisitDay(Base):
    """The visits one day counted at the door (HRS5, owner Q221 B).

    Written by `visits` alone, by hand or from a counter's file. A library wide
    count naming nobody (Q214 B). No row is a day nobody counted, never a day
    nobody came. A month counted whole is a `VisitMonth` with a total and holds
    no day row: `visits` refuses the second way of counting one month, under
    the month's row, so a month is never summed twice.
    """

    __tablename__ = "visit_days"
    __table_args__ = (
        CheckConstraint("visits >= 0", name="ck_visit_days_visits"),
        CheckConstraint(_enum_check("source", VisitSource), name="ck_visit_days_source"),
    )

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    visits: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[VisitSource] = mapped_column(String(20), nullable=False)
    entered_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    #: The admin who typed it or imported the file; null for a door counter's
    #: post, which acts as nobody, and once the account is gone.
    entered_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL", name="fk_visit_days_entered_by_user_id"),
        nullable=True,
    )


class VisitMonth(Base):
    """The visits one month counted at the door, typed in as one total (HRS5, owner Q221 B).

    Written by `visits` alone. A month counted whole has no `VisitDay` row.
    **A row with no total is the month's hold, not a count**: every write of
    a month, by day or whole, takes this row first, so two writers of one
    month wait on each other rather than each reading the other's table empty
    (`visits._hold`). Every reader of a total reads `visits IS NOT NULL`.
    """

    __tablename__ = "visit_months"
    __table_args__ = (
        CheckConstraint("month >= 1 AND month <= 12", name="ck_visit_months_month"),
        CheckConstraint("visits >= 0", name="ck_visit_months_visits"),
        # A total and when it was typed are set and cleared together.
        CheckConstraint("(visits IS NULL) = (entered_at IS NULL)", name="ck_visit_months_entered"),
    )

    year: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    month: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    visits: Mapped[int | None] = mapped_column(Integer, nullable=True)
    entered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    #: The admin who typed it; null once their account is gone.
    entered_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL", name="fk_visit_months_entered_by_user_id"),
        nullable=True,
    )


#: The longest key a yearly return position has: a DBS number such as "50.1",
#: or an ISO 2789 figure's name.
RETURN_KEY_MAX: Final = 20
#: The largest figure typed into a yearly return: past any one library's
#: budget in whole euros, so a larger one is a typing slip.
RETURN_VALUE_MAX: Final = 10**12


class AnnualFigure(Base):
    """One figure an admin typed into a yearly return (design 4.18, owner Q219 B).

    Written by `yearly_return` alone. `key` is a position of the return
    (`yearly_return.edition(year).by_key`); a figure for a position the system
    computes stands over the computed one, which the return still shows beside
    it. A whole number in the line's unit (`enums.ReturnUnit`): hours, square
    metres, money in the library's currency, full time equivalents in hundredths.
    """

    __tablename__ = "annual_figures"
    __table_args__ = (
        CheckConstraint(f"value >= 0 AND value <= {RETURN_VALUE_MAX}", name="ck_annual_figures_value"),
    )

    year: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    key: Mapped[str] = mapped_column(String(RETURN_KEY_MAX), primary_key=True)
    value: Mapped[int] = mapped_column(BigInteger, nullable=False)
    entered_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    #: The admin who typed it; null once their account is gone.
    entered_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL", name="fk_annual_figures_entered_by_user_id"),
        nullable=True,
    )


class DbsCollection(Base):
    """The DBS print category an admin mapped one collection to (owner, Q220 A).

    Written by `yearly_return` alone. **No foreign key**, as on `StockMonth`:
    the stock and loans of a collection deleted later are still sorted by it in
    an earlier year's return. The form asks only whether a collection is for
    children (owner, Q345), so a null category is one marked not for children,
    and **no row is one nobody has marked**, which leaves the children's lines
    partial (owner, Q346). Storing "not for children" as no row would make the
    two one state, and an unanswered collection would count as an answer.
    """

    __tablename__ = "dbs_collections"
    __table_args__ = (
        CheckConstraint(
            _enum_check("category", DbsCategory, nullable=True), name="ck_dbs_collections_category"
        ),
    )

    collection_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    category: Mapped[DbsCategory | None] = mapped_column(String(20), nullable=True)


class ClosedStack(Base):
    """A shelf location an admin marked as closed stacks, for DBS 17 (design COL9).

    Written by `yearly_return` alone. Keyed by the folded location
    (`snapshots.location_key`), which the month end stock carries, since
    `Book.location` is free text. Every other location is open access (DBS 15).
    """

    __tablename__ = "closed_stacks"

    location_key: Mapped[str] = mapped_column(String(LOCATION_MAX), primary_key=True)


#: A request is undecided, or carries all three halves of its decision.
ACCESS_DECISION_SQL = (
    "(granted IS NULL) = (decided_at IS NULL) AND (granted IS NULL) = (decided_by_user_id IS NULL)"
)


class AccessRequest(Base):
    """A member asking the holder of a digital copy for access, and the answer.

    **A digital copy is not lent** (`lending.is_requested_not_lent`): it needs no
    return, so a loan's open state, due date and overdue reminders describe
    nothing about it. What it needs is a request and a decision. A grant is a
    record that access was given, by whom and when; it never expires and is
    never returned.

    **A grant carries no file.** Endpaper holds none, and a `DigitalReference`
    path is on whichever member's machine recorded it, so the hand over happens
    outside the app.

    **A table of its own rather than a kind column on `loans`.** Every rule on
    `loans` is wrong for this row: `uq_loans_one_open_per_book` allows one open
    loan per book where any number of members may hold access at once,
    `ck_loans_one_borrower` admits a borrower with no account where only a
    member can ask, and the overdue digest, the banner and the merge's single
    open loan rule would each need a filter they would one day be missing.

    **The holder is the member who added the book when the request was made**,
    stored on the row and never changed afterwards. Read live from `books`, a
    merge into another member's entry would hand the request to that member, who
    could then read it, or grant their own. Visible to the requester and the
    holder only, and the Book through the Shelf first.

    No uniqueness index: the route refuses a second open request from the same
    member, and a merge may leave two, which the holder answers like any other.
    """

    __tablename__ = "access_requests"

    __table_args__ = (
        CheckConstraint(ACCESS_DECISION_SQL, name="ck_access_requests_decision"),
        # A member never asks themselves: the route refuses it first, and this
        # holds it for a restore.
        CheckConstraint("holder_user_id <> requested_by_user_id", name="ck_access_requests_two_parties"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    book_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("books.id", ondelete="CASCADE"), nullable=False, index=True
    )
    requested_by_user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=False, index=True
    )
    holder_user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    requested_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    # Null while undecided. `ck_access_requests_decision` holds the three
    # together, so a decision is never half recorded.
    granted: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    decided_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=True, index=True
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    book: Mapped[Book] = relationship("Book", back_populates="access_requests")
    requested_by: Mapped[User] = relationship("User", foreign_keys=[requested_by_user_id])
    holder: Mapped[User] = relationship("User", foreign_keys=[holder_user_id])
    decided_by: Mapped[User | None] = relationship("User", foreign_keys=[decided_by_user_id])

    @property
    def status(self) -> AccessStatus:
        """Read off the decision rather than stored beside it."""
        if self.granted is None:
            return AccessStatus.PENDING
        return AccessStatus.GRANTED if self.granted else AccessStatus.DECLINED


#: A request names exactly one borrower, as a loan does, and never an erased one:
#: `patrons.erase` deletes a request naming the patron rather than anonymising it.
LOAN_REQUEST_ONE_BORROWER_SQL = (
    "(CASE WHEN loaned_to_user_id IS NULL THEN 0 ELSE 1 END "
    "+ CASE WHEN loaned_to_patron_id IS NULL THEN 0 ELSE 1 END "
    "+ CASE WHEN loaned_to_name IS NULL THEN 0 ELSE 1 END) = 1"
)

#: A pending request is undecided; any other carries who closed it and when.
LOAN_REQUEST_DECISION_SQL = (
    "(status = 'pending') = (decided_at IS NULL) AND (status = 'pending') = (decided_by_user_id IS NULL)"
)


class LoanRequest(Base):
    """A member asking to lend a copy on an approval shelf, and how it was closed.

    **A copy on an approval shelf is lent only with an admin's say** (owner, Q90
    to Q95 of ticket 824): a member's lend, at the book page or the desk, files
    this row instead, and an admin approves or declines it. Approving puts the
    copy aside in a `Pickup` naming this row (owner, Q96), and the loan issues
    when the borrower collects it, through `routers/loans._lend` with every
    refusal it holds, so the row records a decision and never a loan of its own.

    **Shaped after `AccessRequest`**: its own table rather than a state on
    `loans`, because `uq_loans_one_open_per_book` allows one open loan where any
    number of members may ask, and every loan rule (the overdue digest, the
    banner, the merge's single open loan) would need a filter it would one day
    be missing. Read by its requester and by every admin, and the Book through
    the Shelf first.

    **The borrower and due date are as the member asked**, stored here, since
    collection may come days later; the period from `requested_at` to `due_at`
    is counted again from the collection, so a late answer never issues a loan
    already overdue. A null `due_at` takes the borrower's terms then.
    """

    __tablename__ = "loan_requests"

    __table_args__ = (
        CheckConstraint(_enum_check("status", LoanRequestStatus), name="ck_loan_requests_status"),
        CheckConstraint(LOAN_REQUEST_DECISION_SQL, name="ck_loan_requests_decision"),
        CheckConstraint(LOAN_REQUEST_ONE_BORROWER_SQL, name="ck_loan_requests_one_borrower"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    book_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("books.id", ondelete="CASCADE"), nullable=False, index=True
    )
    requested_by_user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=False, index=True
    )
    loaned_to_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    loaned_to_name: Mapped[str | None] = mapped_column(String(BORROWER_NAME_MAX), nullable=True)
    loaned_to_patron_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("patrons.id"), nullable=True, index=True
    )
    due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    requested_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    status: Mapped[LoanRequestStatus] = mapped_column(
        String(20),
        nullable=False,
        default=LoanRequestStatus.PENDING,
        server_default=LoanRequestStatus.PENDING.value,
    )
    decided_by_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    book: Mapped[Book] = relationship("Book", back_populates="loan_requests")
    requested_by: Mapped[User] = relationship("User", foreign_keys=[requested_by_user_id])
    loaned_to: Mapped[User | None] = relationship("User", foreign_keys=[loaned_to_user_id])
    decided_by: Mapped[User | None] = relationship("User", foreign_keys=[decided_by_user_id])


#: The states that hold a copy, as SQL: the partial index's condition.
#: `ck_pickups_closed` renders the same list from `_PICKUP_CLOSED_STATES`.
_PICKUP_CLOSED_STATES: Final = tuple(state for state in PickupState if state not in LIVE_PICKUP_STATES)
_PICKUP_LIVE_SQL: Final = _enum_check("state", PickupState, excluding=_PICKUP_CLOSED_STATES)


class Pickup(Base):
    """One copy put aside for one borrower, from the shelf to the counter to the loan.

    **A table of its own rather than a state on `loans`** (owner, Q100 of
    ticket 825), for `LoanRequest`'s reason: every loan reader (the overdue
    digest, the banner, fees, retention, the merge) would need a filter telling
    a hold from a loan, and would one day miss it. Nor a column on `books`:
    `book_columns.py` partitions what a copy is about, and a hold is
    circulation.

    **One live row per copy, and the database says so**:
    `uq_pickups_one_live_per_book` is partial over `LIVE_PICKUP_STATES`, so a
    second door filing for a held copy fails at the index rather than at a
    check one door might miss. A `ready` row past `expires_at` still holds the
    index until a write stores `lapsed`; every reader treats it as lapsed
    already (`lending.unavailable_on`), and that is the only module that reads
    this table for whether a copy is in.

    **The copy is chosen when the pickup is filed** (Q102), and the borrower
    is exactly one of a member, a patron or a name, by the rule a loan request
    keeps, so collection hands `_lend` the same borrower. `expires_at` is
    written when the copy is made ready, from the loan rule then, so a later
    change of the setting moves no hold already on the counter (Q103).
    """

    __tablename__ = "pickups"

    __table_args__ = (
        Index(
            "uq_pickups_one_live_per_book",
            "book_id",
            unique=True,
            sqlite_where=text(_PICKUP_LIVE_SQL),
            postgresql_where=text(_PICKUP_LIVE_SQL),
        ),
        Index("uq_pickups_code", "code", unique=True),
        CheckConstraint(_enum_check("state", PickupState), name="ck_pickups_state"),
        CheckConstraint(_enum_check("source", PickupSource), name="ck_pickups_source"),
        CheckConstraint(LOAN_REQUEST_ONE_BORROWER_SQL, name="ck_pickups_one_borrower"),
        # A copy on the counter has a date it goes back.
        CheckConstraint("state <> 'ready' OR expires_at IS NOT NULL", name="ck_pickups_ready_until"),
        # A closed pickup says when, and a live one has not closed.
        CheckConstraint(
            _enum_check(
                "state", PickupState, excluding=_PICKUP_CLOSED_STATES, coupled_to="closed_at IS NULL"
            ),
            name="ck_pickups_closed",
        ),
        # Ids never reused, so a slip or a log naming a closed pickup can never
        # name a later one.
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    book_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("books.id", ondelete="CASCADE"), nullable=False, index=True
    )
    loaned_to_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    loaned_to_name: Mapped[str | None] = mapped_column(String(BORROWER_NAME_MAX), nullable=True)
    loaned_to_patron_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("patrons.id"), nullable=True, index=True
    )
    source: Mapped[PickupSource] = mapped_column(String(20), nullable=False)
    # What the slip's second barcode carries (Q113): random, drawn when the
    # row is made, so every door that files a pickup gives it one. Nullable in
    # the schema only because SQLite adds no NOT NULL column without a default;
    # revision `c825f15a7e20` drew one for every row it found. A clash is the
    # unique index's to refuse, at odds of one in about 10**10 per live code.
    code: Mapped[str] = mapped_column(
        String(PICKUP_CODE_LENGTH),
        nullable=True,
        default=pickup_code,
    )
    # The request an approval filed this from. Set null if the request goes,
    # which only a purge of the copy does, and that takes this row too.
    loan_request_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("loan_requests.id", ondelete="SET NULL"), nullable=True
    )
    state: Mapped[PickupState] = mapped_column(
        String(20),
        nullable=False,
        default=PickupState.REQUESTED,
        server_default=PickupState.REQUESTED.value,
    )
    requested_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    ready_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closed_by_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    # When a lapsed or cancelled copy that had reached the counter went back to
    # its shelf. Null on such a row is the put back task (Q104).
    put_back_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # When the ready notice reached the patron (`notifications.ready_for_patrons`).
    # Null until then, so a failed mail is tried again on the next run.
    patron_notified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # When the lapsing notice reached the patron (`notifications.lapsing_for_patrons`),
    # or when a ready notice sent inside the lapsing lead stood in for it.
    lapsing_notified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # The loan collection issued. Set null when retention deletes that loan.
    loan_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("loans.id", ondelete="SET NULL"), nullable=True
    )
    # The admin who put it aside past the patron's `max_open_requests` (Q145),
    # as `holds.over_limit_by_user_id` records it for a place that waits.
    over_limit_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", name="fk_pickups_over_limit_by_user_id"), nullable=True
    )

    book: Mapped[Book] = relationship("Book", back_populates="pickups")


#: The closed states of a hold: `ck_holds_closed` ties every other to a null `closed_at`.
_HOLD_CLOSED_STATES: Final = (HoldState.FILLED, HoldState.CANCELLED, HoldState.EXPIRED)
_HOLD_WAITING_SQL: Final = _enum_check("state", HoldState, excluding=_HOLD_CLOSED_STATES)


class Hold(Base):
    """One patron waiting for one title whose every copy is out (ticket 843).

    **Not a pickup**: a pickup binds a copy and holds
    `uq_pickups_one_live_per_book`, and a hold has no copy until one comes in.
    When one does, the hold is filled and a `Pickup` of source `hold` names
    the copy; `pickup_id` points at it and the rest is the pickup's. Nor a
    widened `LoanRequest`, which is an admin's approval of one copy.

    **On the edition, the instance** (owner, Q199), so every copy of it
    serves the queue. A child of `instances`: a merge, or a relink emptying
    its title, repoints it (`folding._repoint_holds`), and a swept instance
    takes it by the cascade,
    since nothing is left to lend.

    **Patrons only** (Q198): a member lends to themselves at the desk, and a
    typed name could never learn the copy is ready.

    **The position is computed, never stored**: one plus the waiting holds on
    the title placed earlier, by `placed_at` then `id` (`lending.positions`).
    A suspended hold keeps its place (Q202). Read only through `lending`,
    whose doors resolve the title from a copy through the Shelf, so a hold
    never names a title its patron could not see.
    """

    __tablename__ = "holds"

    __table_args__ = (
        # One place per patron per title; a closed hold leaves room for another.
        Index(
            "uq_holds_one_waiting_per_patron_title",
            "instance_id",
            "patron_id",
            unique=True,
            sqlite_where=text(_HOLD_WAITING_SQL),
            postgresql_where=text(_HOLD_WAITING_SQL),
        ),
        # The walk down a title's queue, in its order.
        Index("ix_holds_walk", "instance_id", "state", "placed_at", "id"),
        CheckConstraint(_enum_check("state", HoldState), name="ck_holds_state"),
        CheckConstraint(_enum_check("source", HoldSource), name="ck_holds_source"),
        # A closed hold says when, and a waiting one has not closed.
        CheckConstraint(
            _enum_check("state", HoldState, excluding=_HOLD_CLOSED_STATES, coupled_to="closed_at IS NULL"),
            name="ck_holds_closed",
        ),
        # Ids never reused, for `Pickup`'s reason.
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instance_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("instances.id", name="fk_holds_instance_id", ondelete="CASCADE"), nullable=False
    )
    patron_id: Mapped[int] = mapped_column(Integer, ForeignKey("patrons.id"), nullable=False, index=True)
    source: Mapped[HoldSource] = mapped_column(String(20), nullable=False)
    state: Mapped[HoldState] = mapped_column(
        String(20),
        nullable=False,
        default=HoldState.WAITING,
        server_default=HoldState.WAITING.value,
    )
    placed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    # The member or admin who placed it at the desk; null for the patron's own.
    placed_by_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    # The admin who placed it past the patron's `max_open_requests` (Q145):
    # the trace an override leaves.
    over_limit_by_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    # The last day the patron still wants it (Q204); none by default.
    not_wanted_after: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Skipped until this day, its place kept (Q202).
    suspended_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Null where the patron closed it, or nobody did.
    closed_by_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    # The pickup that filled it. Set null if that pickup goes, which only a
    # purge of its copy or an erasure does.
    pickup_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("pickups.id", ondelete="SET NULL"), nullable=True
    )


#: How many titles one patron's list keeps. A bound on what any patron may
#: store, well past a reading list; the next title is refused rather than an
#: old one dropped, which the patron did not ask for.
PATRON_LIST_MAX: Final = 500


class PatronListEntry(Base):
    """One title a patron keeps on their own private list (ticket 886).

    **The patron's alone**: no staff route reads it, and only the admin's
    export for a right of access request names it, as the patron's own data
    (Q133). **On the edition, the instance**, as a hold is (Q199), so any copy
    names the same entry: a merge carries it (`folding._repoint_listed`) and a
    swept instance takes it by the cascade. Deleted with the patron
    (`patrons.erase`).
    """

    __tablename__ = "patron_list_entries"

    __table_args__ = (
        UniqueConstraint("patron_id", "instance_id", name="uq_patron_list_entries_patron_instance"),
        # Ids never reused, for `Pickup`'s reason.
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patron_id: Mapped[int] = mapped_column(Integer, ForeignKey("patrons.id"), nullable=False)
    instance_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("instances.id", name="fk_patron_list_entries_instance_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Naive UTC, as every timestamp here.
    added_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class RefusedRequest(Base):
    """A card typed at a Lectern asked for a title, and nothing was filed (Q291).

    Kept so the card's holder reads it on My card and the desk on their record,
    as the mail tells them: **the day, the title and why, and nothing else**,
    never which Lectern and never what was typed beyond the title. Only
    `circulation.refuse_typed_request` inserts one; the signed in request
    answers its refusal on the screen and stores none.

    **The title as it read, not a key to it**: a refusal is a fact about that
    day, and a copy removed or merged since still names it, so the row is a
    child of no catalogue table and a merge carries nothing. Deleted with its
    patron (`patrons.erase`) and by the loan retention (`circulation.prune`),
    as a closed hold is: a reading interest with a name on it.
    """

    __tablename__ = "refused_requests"

    __table_args__ = (
        CheckConstraint(_enum_check("reason", RefusedRequestReason), name="ck_refused_requests_reason"),
        # Ids never reused, for `Pickup`'s reason.
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    patron_id: Mapped[int] = mapped_column(Integer, ForeignKey("patrons.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(TITLE_MAX), nullable=False)
    reason: Mapped[RefusedRequestReason] = mapped_column(String(20), nullable=False)
    # Naive UTC, as every timestamp here.
    refused_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class Note(Base):
    """What one Member thought about one Book, shared or kept to themselves.

    **`user_id` is authorship and `is_private` is visibility, and they are two
    different facts.** Before the second column existed the first was read as
    both: a note was per Member, so a reviewer took it for per Member *access*,
    and `get_notes` filters on the Book alone. `docs/decisions.md` records the
    decision and `note_visible_to()` is the rule.
    """

    __tablename__ = "notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    book_id: Mapped[int] = mapped_column(Integer, ForeignKey("books.id"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)

    # Whether this note is the author's alone. False is what every note written
    # through the API has always been and stays: visible to whoever can see the
    # Book. True is what an import writes, because the column a Member's old app
    # called "private notes" must not become a deployment-visible note under
    # their own name.
    #
    # **Not indexed**, and that is a decision rather than an omission: this
    # predicate only ever rides behind `book_id`, which is indexed, and one Book
    # carries a handful of notes. A second B-tree written on every insert would
    # narrow nothing the first has not already narrowed.
    is_private: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    book: Mapped[Book] = relationship("Book", back_populates="notes")
    author: Mapped[User] = relationship("User")


#: A quote is a **verbatim excerpt of somebody else's copyrighted words**, so
#: the ceiling is lower than `MAX_NOTE_LENGTH` (10,000) on purpose and is the
#: one place that concern has a mechanical consequence. 2,000 characters is
#: roughly 300 words of prose, about one printed page: enough for the longest
#: passage anybody copies out by hand, and short enough that the table cannot
#: be used to hold a chapter. It is also the stored-denial-of-service bound,
#: which is why an unbounded Text column is not the answer. Enforced by
#: `ck_quotes_text_bounds`, not by the column width: SQLite ignores that.
#: The longest description a client may write.
#:
#: **The column is `Text` and stays `Text`**, so this bounds new writes and
#: leaves every stored row readable: a `max_length` on the schema needs no
#: migration and cannot make an existing book uneditable, which a `CheckConstraint`
#: would.
#:
#: It exists because there was no bound at all, and both critic seats found the
#: same hole from opposite ends on 2026-08-30. `description` is on the **list**
#: payload, so one oversized value is paid for on every page of every listing:
#: measured, a single 3,000,256 byte upload through MARC import made
#: `GET /api/books` answer with 3,203,366 bytes. `POST /api/books` accepted a
#: 200,000 character description with a 201, so this was never a MARC hole; the
#: importer honouring the API's contract is what made the contract's absence
#: visible.
#:
#: **10,000 is argued rather than measured, and the arithmetic is the honest
#: half.** No real population was available to measure: the captured catalogue
#: fixtures in this tree hold descriptions of 8 to 23 characters. What the
#: number has to do is bound a page rather than describe a blurb, and 25 books
#: at 10,000 is 250 KB against the 3.2 MB above. Roughly 1,500 words is past any
#: publisher's blurb and past a MARC `520` summary note, which is one paragraph
#: in every record this app has parsed.
DESCRIPTION_MAX = 10_000

QUOTE_TEXT_MAX = 2_000

#: What the member wants to say *about* the passage. Half the excerpt's
#: ceiling, because a remark longer than the thing it remarks on is a note, and
#: notes already exist.
QUOTE_NOTE_MAX = 1_000


class Quote(Base):
    """A passage a member copied out of a book, and optionally why.

    Shaped after `Note`, which is the closest thing here: the same book and
    author columns and the same edit rule. Three things differ, and each was
    decided rather than inherited.

    **The visibility is no longer the same, and the reason is what the row
    holds.** A note carries `is_private`, because a note is the Member's own
    words and an import can arrive carrying words they never meant to publish
    to the shelf. A quote is a transcription of the Book's words, so it stays
    visible to whoever can see the Book: copying a passage out is the library
    saying this is worth reading, which is the whole feature.

    **`text` is verbatim and `note` is not.** BookWyrm keeps the excerpt and
    the commentary in separate columns for this reason and it is the right
    call: fold them together and the one field that is supposed to be a
    faithful transcription is where people put their own words. BookLogr takes
    the other route, a `quote_page` column on its notes table, and pays for it:
    nothing there can tell a quote from a note that happened to remember a
    page.

    The two length ceilings are enforced by `ck_quotes_text_bounds` rather than
    by the `String(n)` widths, because SQLite ignores VARCHAR width: the widths
    generate the DDL and document the intent, the CHECK is the rule.

    **`page` is an integer, not free text.** BookWyrm stores a position as text
    because it also carries percentages and ebook locations. This app has no
    reader and no percentage mode, and an integer is what lets the list come
    back in reading order. The cost is real and accepted: a passage from a
    roman-numbered preface has no page here, and goes in unpaged.

    **It hangs off the book row, not off its instance.** A page number is a
    fact about an edition: page 214 of the paperback is not page 214 of the
    hardback. Everything else per copy already lives this way (notes, loans,
    progress), and `folding.fold` moves these across on a merge exactly as it
    moves notes.

    Deliberately absent, each because a reference implementation has one and
    this app has no use for it: an end position and a position mode (BookWyrm
    needs both for percentages and federated rendering), a per-row visibility
    (BookLogr needs it for its public profile; nothing here is public, and the
    one this app grew sits on `Note` for the reason above), a favourite flag,
    and a title.
    """

    __tablename__ = "quotes"

    __table_args__ = (
        # Both questions asked of this table start with the book: the book page
        # reads its quotes in page order, and the cross-book listing joins on
        # `book_id`. So this is the **only** index on the pair, and `book_id`
        # deliberately carries no `index=True` of its own: a composite leading
        # with the same column already serves every lookup a standalone one
        # would, and shipping both is a second B-tree written on every insert
        # for nothing. `reading_progress`, `user_books` and `loans` each keep a
        # standalone `book_id` index because their composite leads with a
        # different column or is partial; none of those reasons applies here.
        #
        # The listing's own ordering is by `created_at` and is deliberately not
        # indexed: it sorts one page of a library's quotes.
        Index("ix_quotes_book_page", "book_id", "page"),
        # Mirrors `ck_reading_progress_bounds`. The schema bounds `page` too,
        # and both are needed: a restore inserts through Core and never sees a
        # Pydantic model.
        CheckConstraint(
            f"page IS NULL OR (page > 0 AND page <= {MAX_PAGE_NUMBER_IN_A_BOOK})",
            name="ck_quotes_page_bounds",
        ),
        # **`String(n)` is not a bound in SQLite**, which ignores VARCHAR width
        # entirely: a Core insert of 50,000 characters into `text` stores
        # 50,000, measured. So the length rule is stated the only way the
        # database will actually enforce it, beside the page rule and for the
        # same reason. Without this, "the ceiling is in the database" was a
        # false claim about the one column whose ceiling is the argument for
        # the whole table existing separately.
        #
        # **The byte arm is what makes the character arm a bound at all**, for
        # the reason `ck_digital_references_bounds` states in full at its own
        # site: SQLite's `length()` on text counts characters up to the first
        # NUL, so a value of `"a\x00" + "x" * 10000` reports a length of 1 and
        # stores 10,002 bytes. `QuoteCreate` bounds the Python string, whose
        # `len` counts past a NUL, and `backup.restore` is exactly the path that
        # runs no Pydantic model.
        #
        # It **caps** a NUL carrying value at four times the budget rather than
        # refusing it, which is the slack the other site explains and does not
        # take `instr` to close. Four bytes is UTF-8's widest character, so it
        # refuses nothing NUL free the character arm admits.
        #
        # **This copy is a description; the migration is what installs it.**
        # `f4a1c62d0b97` is the revision to change if you are changing a bound,
        # and `tests/test_house_rules.py::TestEveryTextCeilingBindsOnBytesToo`
        # is what stops a new one being written without the byte arm.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    f"length(text) <= {QUOTE_TEXT_MAX} "
                    f"AND length(CAST(text AS BLOB)) <= {4 * QUOTE_TEXT_MAX} "
                    f"AND (note IS NULL OR (length(note) <= {QUOTE_NOTE_MAX} "
                    f"AND length(CAST(note AS BLOB)) <= {4 * QUOTE_NOTE_MAX}))"
                ),
                postgresql=(
                    f"length(text) <= {QUOTE_TEXT_MAX} "
                    f"AND octet_length(text) <= {4 * QUOTE_TEXT_MAX} "
                    f"AND (note IS NULL OR (length(note) <= {QUOTE_NOTE_MAX} "
                    f"AND octet_length(note) <= {4 * QUOTE_NOTE_MAX}))"
                ),
            ),
            name="ck_quotes_text_bounds",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    # No `index=True`: `ix_quotes_book_page` leads with this column. See above.
    book_id: Mapped[int] = mapped_column(Integer, ForeignKey("books.id"), nullable=False)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    # `String(n)` documents the intent and generates the DDL; `ck_quotes_text_bounds`
    # is what actually refuses an over-long value. See the constraint.
    text: Mapped[str] = mapped_column(String(QUOTE_TEXT_MAX), nullable=False)
    # Null is "I did not note the page", which is the ordinary case for
    # somebody typing a line they liked from memory. It is not zero: a book has
    # no page zero, and the CHECK says so.
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    note: Mapped[str | None] = mapped_column(String(QUOTE_NOTE_MAX), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    book: Mapped[Book] = relationship("Book", back_populates="quotes")
    author: Mapped[User] = relationship("User")


#: The longest highlighted passage stored. Far past `QUOTE_TEXT_MAX`, because a
#: reader marks whole paragraphs and an import refused for one long mark would
#: lose the rest. `QUOTE_TEXT_MAX` binds **sharing** instead: see
#: `Highlight.is_shared`.
HIGHLIGHT_TEXT_MAX = 10_000

#: The longest note on a highlight, which is the member's own words and is
#: bounded like a note.
HIGHLIGHT_NOTE_MAX = 10_000

#: The longest chapter title a highlight carries, which is display text only.
HIGHLIGHT_CHAPTER_MAX = 1_000

#: The widest source key. A KOReader key is 64 hex digits; a Readwise id is a
#: decimal integer and far shorter.
HIGHLIGHT_SOURCE_KEY_MAX = 64


class Highlight(Base):
    """A passage one member marked in a book on a reading device, and their note.

    **Private by default, shared per row**: `is_shared` is visibility and
    `user_id` is authorship, the split `Note` records, and
    `highlight_visible_to()` is the rule. It sits inside the Book's own rule,
    so a highlight is read only on a Book the viewer can already see.

    **Not a quote.** A quote is visible to whoever can see the Book, which is
    recorded and argued on `Quote`; a highlight is a private act of marking,
    so it is its own table rather than a flag that would reverse that decision.

    **Identified at its source, never by its text.** `(user_id, source,
    source_key)` is unique, so re-running an import finds the row it wrote
    and updates it. KOReader gives an annotation no id, so its key is derived
    from the file and the creation time: `koreader_highlights.koreader_source_key`
    says how. A Readwise highlight carries Readwise's own id, as decimal text.

    **Per copy**, like quotes and notes: a position is a fact about one file.

    **A member is never deleted**: no path deletes a user, which is why the
    foreign key carries no rule. The day one does, a highlight goes with its
    author, since it is theirs alone until they share it.
    """

    __tablename__ = "highlights"

    __table_args__ = (
        # The book page reads one Book's highlights in page order. `book_id`
        # carries no index of its own for the reason `ix_quotes_book_page`
        # gives.
        Index("ix_highlights_book_page", "book_id", "page"),
        # What makes every import repeatable: one member's mark at one source is
        # one row. Not keyed on the Book, so a merge moves rows without a
        # collision and a re-import that now matches another copy finds the
        # row rather than doubling it.
        Index(
            "uq_highlights_member_source_key",
            "user_id",
            "source",
            "source_key",
            unique=True,
        ),
        CheckConstraint(_enum_check("source", HighlightSource), name="ck_highlights_source"),
        CheckConstraint(
            f"page IS NULL OR (page > 0 AND page <= {MAX_PAGE_NUMBER_IN_A_BOOK})",
            name="ck_highlights_page_bounds",
        ),
        # Every text ceiling with its byte arm, for the reason
        # `ck_quotes_text_bounds` gives at length: `backup.restore` writes
        # through Core and SQLite's `length()` stops at a NUL.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    f"length(text) > 0 AND length(text) <= {HIGHLIGHT_TEXT_MAX} "
                    f"AND length(CAST(text AS BLOB)) <= {4 * HIGHLIGHT_TEXT_MAX} "
                    f"AND (note IS NULL OR (length(note) <= {HIGHLIGHT_NOTE_MAX} "
                    f"AND length(CAST(note AS BLOB)) <= {4 * HIGHLIGHT_NOTE_MAX})) "
                    f"AND (chapter IS NULL OR (length(chapter) <= {HIGHLIGHT_CHAPTER_MAX} "
                    f"AND length(CAST(chapter AS BLOB)) <= {4 * HIGHLIGHT_CHAPTER_MAX})) "
                    f"AND length(source_key) > 0 "
                    f"AND length(source_key) <= {HIGHLIGHT_SOURCE_KEY_MAX} "
                    "AND instr(source_key, char(0)) = 0 "
                    f"AND length(CAST(source_key AS BLOB)) <= {4 * HIGHLIGHT_SOURCE_KEY_MAX}"
                ),
                postgresql=(
                    f"length(text) > 0 AND length(text) <= {HIGHLIGHT_TEXT_MAX} "
                    f"AND octet_length(text) <= {4 * HIGHLIGHT_TEXT_MAX} "
                    f"AND (note IS NULL OR (length(note) <= {HIGHLIGHT_NOTE_MAX} "
                    f"AND octet_length(note) <= {4 * HIGHLIGHT_NOTE_MAX})) "
                    f"AND (chapter IS NULL OR (length(chapter) <= {HIGHLIGHT_CHAPTER_MAX} "
                    f"AND octet_length(chapter) <= {4 * HIGHLIGHT_CHAPTER_MAX})) "
                    f"AND length(source_key) > 0 "
                    f"AND length(source_key) <= {HIGHLIGHT_SOURCE_KEY_MAX} "
                    f"AND octet_length(source_key) <= {4 * HIGHLIGHT_SOURCE_KEY_MAX}"
                ),
            ),
            name="ck_highlights_bounds",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    # No `index=True`: `ix_highlights_book_page` leads with this column.
    book_id: Mapped[int] = mapped_column(Integer, ForeignKey("books.id"), nullable=False)
    # No `index=True`: `uq_highlights_member_source_key` leads with it.
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    source: Mapped[HighlightSource] = mapped_column(String(16), nullable=False)
    source_key: Mapped[str] = mapped_column(String(HIGHLIGHT_SOURCE_KEY_MAX), nullable=False)
    # The book's words, verbatim, apart from the member's own for the reason
    # `Quote` keeps `text` and `note` apart.
    text: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    chapter: Mapped[str | None] = mapped_column(String(HIGHLIGHT_CHAPTER_MAX), nullable=True)
    # The page the device showed, for display and order only: a reflowed book
    # numbers its pages by the device's layout, not by a printed edition.
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: When the mark was made, **on the device's wall clock, with no zone**.
    #:
    #: KOReader writes local time as `%Y-%m-%d %H:%M:%S` and records no zone,
    #: so this column stores those digits as given and is the one `DateTime`
    #: here that is not UTC. Converting would need a zone nothing supplied;
    #: the schema returns it as the same text so no client reads it as UTC.
    #: A Readwise row is the exception: Readwise records a zone, so its value
    #: is converted to UTC and stored to the second.
    highlighted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    #: Whether whoever can see the Book may read this highlight. False is the
    #: owner's rule for every new row. A re-import onto the same Book keeps
    #: it; one that moves the row to another Book clears it, since that Book's
    #: readers were never chosen (`highlights.write`). Only a passage within
    #: `QUOTE_TEXT_MAX` may be shared, the ceiling a passage shown to the shelf
    #: already has: enforced at the route that shares, and by an import, which
    #: makes a row it lengthens past the ceiling private (`highlights.write`).
    is_shared: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    book: Mapped[Book] = relationship("Book", back_populates="highlights")
    author: Mapped[User] = relationship("User")


class DeletedHighlight(Base):
    """A highlight its member deleted here, remembered so an import leaves it
    deleted.

    **An import never deletes, so a deletion is the member's own act on the book
    page**, and a sidecar or a Readwise pull still carrying the mark would
    otherwise bring it back on the next run. The row holds the identity
    `Highlight` is unique on and nothing of the passage: a KOReader key already
    names the file by its fingerprint (`koreader_highlights.koreader_source_key`), and a
    Readwise key is Readwise's own id.

    **Not a child of `books`**: the identity does not name a Book, so a merge
    or a purge leaves it alone and a re-import that now matches another copy is
    still refused. No path deletes a member, for the reason `Highlight` gives.
    """

    __tablename__ = "deleted_highlights"

    __table_args__ = (
        Index(
            "uq_deleted_highlights_member_source_key",
            "user_id",
            "source",
            "source_key",
            unique=True,
        ),
        CheckConstraint(_enum_check("source", HighlightSource), name="ck_deleted_highlights_source"),
        # The byte arm and the NUL clause for the reason `ck_highlights_bounds`
        # carries them: `backup.restore` writes through Core.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    "length(source_key) > 0 "
                    f"AND length(source_key) <= {HIGHLIGHT_SOURCE_KEY_MAX} "
                    "AND instr(source_key, char(0)) = 0 "
                    f"AND length(CAST(source_key AS BLOB)) <= {4 * HIGHLIGHT_SOURCE_KEY_MAX}"
                ),
                postgresql=(
                    "length(source_key) > 0 "
                    f"AND length(source_key) <= {HIGHLIGHT_SOURCE_KEY_MAX} "
                    f"AND octet_length(source_key) <= {4 * HIGHLIGHT_SOURCE_KEY_MAX}"
                ),
            ),
            name="ck_deleted_highlights_bounds",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    # No `index=True`: `uq_deleted_highlights_member_source_key` leads with it.
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    source: Mapped[HighlightSource] = mapped_column(String(16), nullable=False)
    source_key: Mapped[str] = mapped_column(String(HIGHLIGHT_SOURCE_KEY_MAX), nullable=False)
    deleted_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


#: How wide either half of a digital reference's path may be.
#:
#: **Derived from the filesystem rather than chosen.** `getconf PATH_MAX /` on
#: this host answers 4096 and `getconf NAME_MAX /` answers 255. PATH_MAX counts
#: the terminating NUL, so 4095 characters are usable, and a root and the path
#: beneath it are joined by one separator: 4094 for the pair.
#:
#: One constant for both column widths **and** for the CHECK that bounds their
#: sum, so **the column is never the binding constraint**: the inequality on the
#: pair is what refuses a value, and anything it admits always fits the column
#: it lands in. Each half can therefore reach 4093, one short of the budget,
#: because the other half is at least one character. There is no second literal
#: to keep in step.
#: `tests/test_models.py::TestThePathBoundIsDerivedFromTheFilesystem` recomputes
#: it through `os.pathconf` rather than restating the number.
#:
#: **A ceiling, not an equivalence, and the direction matters.** SQLite's
#: `length()` counts characters where PATH_MAX counts bytes, so a 4094 character
#: path of non-ASCII names is past the real limit and this still accepts it.
#: That is the harmless direction: this bound exists to refuse an unbounded
#: write, and the machine that actually holds the file refuses the rest at open
#: time. This server never opens it.
DIGITAL_REFERENCE_PATH_MAX = 4094

#: The largest file size a browser can report here without having already lost it.
#:
#: `File.size` is a JavaScript number and arrives as a JSON number, so anything
#: above `Number.MAX_SAFE_INTEGER` was rounded before it was sent and is not the
#: size of any file. Bounded at the producer's limit rather than at the
#: column's, which is 2**63 and would store the rounded value as though it meant
#: something.
DIGITAL_REFERENCE_MAX_SIZE = 2**53 - 1

#: How many hex digits KOReader's partial MD5 is: an MD5 digest, 16 bytes,
#: written lower case. `DigitalReference.partial_md5` says what it samples.
PARTIAL_MD5_HEX = 32


class DigitalReference(Base):
    """Where a Member says one of their book files is. **Never the file.**

    Endpaper takes no custody of a Member's book file. No bytes reach this
    server on this path, so nothing in a row here was read, opened or checked:
    every row is one browser's account of what it found.

    **The server cannot verify any of it**, and that is a property of the design
    rather than a gap in it. It cannot see the file, so it cannot notice the
    file has moved, cannot re-read it, and cannot tell a real path from a typed
    one. `confirmed_at` is therefore the weakest sentence that is actually true:
    the last time this server was **told**, never the last time anybody looked.
    Anything stronger would be a freshness this application does not have,
    written into a column where it would read as fact.

    **A Member's own browser is not a trusted producer.** "It is our client" is
    the argument that would otherwise be made here, and it is wrong for the same
    reason it is wrong about a catalogue record: what arrives is a payload, the
    sender is whoever holds a session, and the bound applies at the schema and
    again at the column. `ck_digital_references_bounds` is that second half,
    because `backup.restore` inserts through Core and sees no Pydantic model,
    exactly as `ck_quotes_text_bounds` does.

    **Its own table rather than columns on `books`, decided rather than
    discovered.** Koha met this first and paid for it: MARC 856 is repeatable,
    its `biblioitems.url` is one column, and the repeat has nowhere to go. The
    case that turns a column into a table is the same book at two paths on two
    machines, which is the ordinary household case here, so it is a table now
    instead of a migration later.

    **Book owned, with no Member of its own.** A reference is an ordinary field
    on a Book and its visibility is the Book's entirely, so there is no
    `added_by_user_id`. It would be provenance no query consults, and
    `tests/test_shelf.py` records that a column of exactly that shape has
    dropped a table out of the privacy guard before. This table is named in
    `BOOK_OWNED_TABLES` there, which is what puts every read of it in front of a
    person.

    Deliberately absent, each because something already answers it:

    * **A format or media type.** `relative_path`'s suffix carries it and
      `books.format` says what kind of object the row is. Two facts, not three.
    * **Link text, and MARC 856's second indicator** (the resource, or a version
      of it). Both are facts about a URL to an online resource, which is
      different work. A local file's label is its path, and which row carries
      the reference already states the relationship, because `books.format` is
      per row.
    * **Anything naming how the file was reached.** A File System Access handle
      lives in one browser's IndexedDB and cannot be stored here at all;
      measured 2026-09-10, that API has no call site anywhere in this
      repository. Whether a re-check is possible is a property of the browser
      doing it at the moment it does it, not of this row. `root_confirmed` is
      the part that **is** a property of the row, and it is a boolean because
      the row has two answers to give: the structure beneath the root was
      corroborated, or it was not. **If a third ever arrives this becomes a
      migration**, and that is the trade rather than an argument against one:
      an enum naming browser gestures would have shipped a member no code
      writes, for a change nobody has scheduled.
    """

    __tablename__ = "digital_references"

    __table_args__ = (
        # One reference per file per book, and the identity is where the file
        # is rather than a row id. That is what makes re-importing a folder
        # somebody imported last month refresh the rows instead of doubling
        # them, which is the mess this feature would otherwise create at the
        # scale it runs at: a folder pick is hundreds of files at once.
        #
        # `book_id` therefore carries no `index=True` of its own, for the reason
        # `quotes.book_id` does not: a composite leading with the same column
        # serves every lookup a standalone one would, and shipping both writes a
        # second B-tree on every insert for nothing.
        Index(
            "uq_digital_references_location",
            "book_id",
            "root_label",
            "relative_path",
            unique=True,
        ),
        # The bound repeated where a restore can reach it. `backup.restore`
        # inserts through Core, so no Pydantic model and no `@validates` fires
        # and an archive would otherwise decide these widths.
        #
        # **This copy is a description; the migration is what installs it.**
        # `main.py` runs `init_db()` at import and Alembic owns the schema, so
        # nothing anywhere, the suite included, ever builds a table from this
        # expression. Editing it alone changes no behaviour and fails no test
        # except the one written to notice: measured 2026-09-10, a constant
        # false expression here failed nothing.
        # `tests/test_schema.py::TestTheMigratedDatabaseCarriesTheBoundsItPromises`
        # is what holds the two copies together, and the revision is the one to
        # change if you are changing a bound.
        #
        # **The pair, not each column.** Either half may spend the whole path
        # budget; what cannot happen is a root and a path that together name
        # something no filesystem could open. See `DIGITAL_REFERENCE_PATH_MAX`.
        #
        # **The byte arm is what makes the character arm a bound at all, and
        # without it this constraint does not bind on the one path it exists
        # for.** SQLite's `length()` on text counts characters **up to the first
        # NUL**. Measured 2026-09-10: a value of `"a\x00" + "x" * 10000`
        # inserted through Core reports `length()` of 1 and stores 10,002 bytes,
        # so the character inequality passes on a value nothing bounded.
        # Pydantic refuses a NUL, and Pydantic is exactly what a restore does
        # not run.
        #
        # **It caps a NUL carrying value; it does not refuse one**, and the
        # difference is worth stating because the stronger claim is the easy
        # misreading. A value carrying a NUL still passes the
        # character arm on a count it does not have, and what this arm does is
        # bound what it can then store at four times the budget. Measured: a
        # pair of 8,000 bytes behind a NUL is accepted where 16,377 is not. That
        # closes the unbounded write, which is what the constraint is for, and
        # leaves a bounded slack rather than nothing.
        #
        # **Refusing a NUL outright is a tighter arm and is deliberately not
        # taken here.** `instr(x, char(0)) = 0` is what the two credential
        # columns carry, and it tightens the character arm without making it
        # exact: a lead byte is one character and any number of bytes, with no
        # NUL in the value for it to refuse. What makes those two exact is the
        # charset rule standing beside the clause. Neither is available here: a
        # member's own prose is not machine written and is not confined to one
        # charset, and imposing either would be a rule about content rather
        # than a bound on size.
        #
        # What it never refuses is a **NUL free** value the character arm
        # admits, and that is tight rather than merely safe: four bytes is
        # UTF-8's widest character, so the widest legitimate pair is four times
        # the character budget and lands exactly on this bound.
        #
        # `file_modified_at` is deliberately not here, and that is a decision
        # rather than an omission: it arrives typed as a datetime, and the worst
        # a restored absurd value does is display a wrong date. The columns above
        # are the ones where an unchecked value is an unbounded write or a
        # number that means nothing.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    "length(root_label) >= 1 "
                    "AND length(relative_path) >= 1 "
                    f"AND length(root_label) + length(relative_path) <= {DIGITAL_REFERENCE_PATH_MAX} "
                    "AND length(CAST(root_label AS BLOB)) + length(CAST(relative_path AS BLOB)) "
                    f"<= {4 * DIGITAL_REFERENCE_PATH_MAX} "
                    "AND (size_bytes IS NULL OR (size_bytes >= 0 "
                    f"AND size_bytes <= {DIGITAL_REFERENCE_MAX_SIZE}))"
                ),
                postgresql=(
                    "length(root_label) >= 1 "
                    "AND length(relative_path) >= 1 "
                    f"AND length(root_label) + length(relative_path) <= {DIGITAL_REFERENCE_PATH_MAX} "
                    "AND octet_length(root_label) + octet_length(relative_path) "
                    f"<= {4 * DIGITAL_REFERENCE_PATH_MAX} "
                    "AND (size_bytes IS NULL OR (size_bytes >= 0 "
                    f"AND size_bytes <= {DIGITAL_REFERENCE_MAX_SIZE}))"
                ),
            ),
            name="ck_digital_references_bounds",
        ),
        # **Exactly the digest's shape or null**, because the column's only
        # reader is an equality lookup and a value of any other shape matches
        # nothing while looking like it might. A positive pattern of 32 classes
        # rather than a length and a negated class, so there is no `length()`
        # term for a NUL to shorten; `GLOB` still stops at a NUL, which is the
        # `instr` conjunct. On a null both conjuncts are null and the row passes.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    f"instr(partial_md5, char(0)) = 0 AND partial_md5 GLOB '{'[0-9a-f]' * PARTIAL_MD5_HEX}'"
                ),
                postgresql=(f"(partial_md5 COLLATE \"C\") ~ '^[0-9a-f]{{{PARTIAL_MD5_HEX}}}$'"),
            ),
            name="ck_digital_references_partial_md5",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    # No `index=True`: `uq_digital_references_location` leads with this column.
    book_id: Mapped[int] = mapped_column(Integer, ForeignKey("books.id"), nullable=False)

    # ── What the client said ─────────────────────────────────────────────
    #
    # The server checked none of these. They are grouped because the grouping
    # is the point: everything below this line is a claim, and everything under
    # the next heading is this server's own clock. **Deliberately no count
    # here**: this file has already spent five review rounds correcting a
    # stated "exactly N", and the members of a group are the group.

    #: What the Member calls the place the file lives under: "NAS books", or a
    #: path they pasted. **The server never resolves it**, and it is not
    #: required to be a path at all. A browser file picker cannot hand over a
    #: real filesystem path, so this is whatever the Member confirmed and its
    #: only reader is a person.
    root_label: Mapped[str] = mapped_column(String(DIGITAL_REFERENCE_PATH_MAX), nullable=False)

    #: The file beneath that root.
    #:
    #: **The picked directory's own name belongs to `root_label`, not here**,
    #: and the contract says so because nothing here can enforce it. A browser's
    #: `webkitRelativePath` leads with that name, so a client sending it whole
    #: and a client stripping it produce two rows for one file under
    #: `uq_digital_references_location`, which is the doubling this table's
    #: identity exists to prevent. Both spellings are already in this project's
    #: own frontend. The rule is settled the way every other two-homes question
    #: here is: the root's name is in `root_label`, so repeating it as the first
    #: segment would be the same fact stored twice.
    relative_path: Mapped[str] = mapped_column(String(DIGITAL_REFERENCE_PATH_MAX), nullable=False)

    #: Whether a browser corroborated the structure beneath the root, or the
    #: Member supplied all of it.
    #:
    #: **This is the column that says which promise the row makes.** True means
    #: a directory was picked and `webkitRelativePath` gave the path under it,
    #: so going and looking is a thing somebody can do. False means the browser
    #: gave a bare filename, the root is the Member's own guess, and the two
    #: together may name nothing. Without it the two records are identical on
    #: disk and nothing can tell a locatable file from a note to self.
    root_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")

    #: `File.size` as the first look to record a fingerprint saw it, or null
    #: while nobody has said: a later look fills a gap and never replaces it
    #: (`file_references`). Half of the fingerprint a re-check compares against.
    #: `BigInteger` because `DIGITAL_REFERENCE_MAX_SIZE` is past what a four
    #: byte INTEGER holds on Postgres.
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    #: `File.lastModified`, on the size's rule. The other half, and the half
    #: that moves when somebody edits the file's metadata in place.
    file_modified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    #: KOReader's partial MD5 of the file, as this browser computed it at the
    #: pick, or null where it did not.
    #:
    #: **Not a content hash.** KOReader's `util.partialMD5` hashes twelve 1 KiB
    #: windows at offsets 0 and 1024 times 4 to the powers 0 to 10, so two files
    #: agreeing on those windows collide and the file's length is no input. It
    #: is this digest rather than a full one because it is the key KOReader's
    #: progress sync names a document by, and a full hash would match nothing a
    #: device sends.
    #:
    #: **On the reference, not on the Book**: it identifies bytes, and one
    #: Book's copies differ by bytes whenever a tool rewrites the file's
    #: metadata. Indexed because its reader is a lookup by value across the
    #: shelf, which `uq_digital_references_location` cannot serve.
    partial_md5: Mapped[str | None] = mapped_column(String(PARTIAL_MD5_HEX), nullable=True, index=True)

    # ── What this server knows ───────────────────────────────────────────
    #
    # Three columns, all of them this server's own clock, none of them a
    # statement about the file.

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    #: When this server last received a report that the file was there.
    #:
    #: **Not "last seen", and the difference is the whole of this table's
    #: honesty.** The server knows when it was told. It does not know that a
    #: browser looked, that the browser looking was the one that can see this
    #: root, or that what it found was this file. A name promising freshness
    #: would be believed by every reader after it, which is how a reference that
    #: cannot be re-checked becomes a claim that rots.
    confirmed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    #: When this server first received a report that the file did not resolve,
    #: or null while nothing has said so. Cleared by the next report that finds
    #: it.
    #:
    #: **A flag a person reads, never a state the app acts on, and the row is
    #: never deleted for it.** A phone that cannot reach the NAS reports every
    #: file on the NAS missing, and it is telling the truth about what it can
    #: see. Acting on that would let one browser with a drive unplugged erase
    #: the household's record of where its library is. Koha reached the same
    #: answer from the other end: its URL sweep produces a report a cataloguer
    #: acts on and puts no freshness column on the record at all.
    missing_since: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    book: Mapped[Book] = relationship("Book", back_populates="digital_references")


#: The longest path inside the lending store a digital copy may name.
STORE_PATH_MAX = 1024

#: The longest licence id an open licence may carry. SPDX ids run to about forty.
LICENCE_ID_MAX = 64

#: The longest LCP content id a file may be linked to. `lcpencrypt` assigns a
#: UUID, 36 characters, unless the library imposes its own.
LCP_CONTENT_ID_MAX = 128


def _length_arms(column: str, ceiling: int) -> dict[str, str]:
    """A text column's ceiling per engine, with the byte arm `ck_digital_references_bounds` explains."""
    return {
        "sqlite": f"length({column}) > 0 AND length({column}) <= {ceiling}"
        f" AND length(CAST({column} AS BLOB)) <= {4 * ceiling}",
        "postgresql": f"length({column}) > 0 AND length({column}) <= {ceiling}"
        f" AND octet_length({column}) <= {4 * ceiling}",
    }


def _digital_copy_bounds() -> DialectSQL:
    """The text ceilings of `digital_copies` as one constraint.

    **The nullable ones sit inside a top level AND.** Alone, `licence_id IS NULL
    OR (...)` is a disjunction at the top, which
    `tests/test_house_rules.py::TestEveryTextCeilingBindsOnBytesToo` refuses
    because nothing in it binds on every row; `ck_quotes_text_bounds` nests
    `note` the same way.
    """
    path = _length_arms("store_path", STORE_PATH_MAX)
    licence = _length_arms("licence_id", LICENCE_ID_MAX)
    content = _length_arms("lcp_content_id", LCP_CONTENT_ID_MAX)
    return DialectSQL(
        **{
            engine: f"{path[engine]} AND (licence_id IS NULL OR ({licence[engine]}))"
            f" AND (lcp_content_id IS NULL OR ({content[engine]}))"
            for engine in path
        }
    )


class DigitalCopy(Base):
    """A file library mode may lend: where the server reads it, and why it may.

    **The server's own file, unlike `DigitalReference`.** `store_path` is
    relative to the folder the operator mounts (`config.lending_store_dir`),
    and `digital_copies.resolve` checked it named a file inside that folder
    when it was written. Endpaper keeps no copy: a delivery reads the store.

    **One per Book**, because a Book row is one copy and a loan is of a copy.
    An EPUB and a PDF of one edition are two Books of one instance.

    **No basis, not lendable.** A row may record custody before the admin
    attests a basis; `digital_copies.concurrency` answers 0 for it. Every basis
    stamps who attested it and when, so the legal call is a recorded person's.

    **`lcp_content_id` links the file to its encryption** on the library's
    Readium LCP License Server (experimental). `digital_copies.link_lcp` writes
    it, and a file with no basis carries none.

    **Book owned**: its visibility is the Book's, so it is named in
    `BOOK_OWNED_TABLES` in `tests/test_shelf.py`. `attested_by_user_id` is
    provenance no query consults, which is why it does not make this table a
    member's.
    """

    __tablename__ = "digital_copies"

    __table_args__ = (
        # One file per Book, and the lookup every read of this table makes.
        Index("uq_digital_copies_book_id", "book_id", unique=True),
        # One file per encrypted publication: a licence for one Book must not
        # open another Book's file.
        Index("uq_digital_copies_lcp_content_id", "lcp_content_id", unique=True),
        CheckConstraint(_digital_copy_bounds(), name="ck_digital_copies_bounds"),
        CheckConstraint(
            _enum_check("rights_basis", RightsBasis, nullable=True), name="ck_digital_copies_rights_basis"
        ),
        # The basis decides which of the two qualifiers it carries, and a
        # restore runs no schema, so the pairing is held here as well.
        # **`COALESCE` is load bearing**: a CHECK passes on NULL, so a bare
        # `rights_basis = 'licensed'` on a row with no basis makes the whole
        # clause NULL and admits a copy count on a file nobody attested.
        CheckConstraint(
            "(COALESCE(rights_basis, '') = 'open_licence') = (licence_id IS NOT NULL)"
            " AND (COALESCE(rights_basis, '') = 'licensed') = (copies_held IS NOT NULL)"
            " AND COALESCE(copies_held, 1) >= 1"
            " AND (rights_basis IS NULL) = (attested_at IS NULL)"
            # No basis, no LCP link: a licence is never issued for a file
            # nobody attested (owner, Q147), and a restore runs no schema.
            " AND (lcp_content_id IS NULL OR rights_basis IS NOT NULL)",
            name="ck_digital_copies_basis",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    book_id: Mapped[int] = mapped_column(Integer, ForeignKey("books.id", ondelete="CASCADE"), nullable=False)
    store_path: Mapped[str] = mapped_column(String(STORE_PATH_MAX), nullable=False)
    rights_basis: Mapped[RightsBasis | None] = mapped_column(String(20), nullable=True)
    licence_id: Mapped[str | None] = mapped_column(String(LICENCE_ID_MAX), nullable=True)
    copies_held: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Null after the attesting account is deleted; `attested_at` still says a
    # person attested, and when.
    attested_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    attested_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    #: The id the library's License Server holds this file's encryption by.
    lcp_content_id: Mapped[str | None] = mapped_column(String(LCP_CONTENT_ID_MAX), nullable=True)

    book: Mapped[Book] = relationship("Book", back_populates="digital_copy")
    attested_by: Mapped[User | None] = relationship("User")


#: Sixteen hex digits, `secrets.token_hex(8)`: 64 random bits, so no two loans
#: share a mark and nobody guesses another's.
DIGITAL_LOAN_MARK_LENGTH: Final = 16

#: The longest LCP licence id a loan stores. Both servers assign a UUID, 36
#: characters; the bound is the content id's, which a library may choose.
LCP_LICENCE_ID_MAX: Final = 128


class DigitalLoan(Base):
    """A member's loan of a Book's lendable file: from when, until when, and
    whether it came back early.

    **A table of its own rather than a kind of `Loan`**, for the reason
    `AccessRequest` gives: every rule on `loans` is wrong here.
    `uq_loans_one_open_per_book` allows one open loan where a file lends up to
    its concurrency, a loan to a name or a patron has no account to deliver
    to, and the overdue digest, fees and renewals describe a return trip a
    file never makes.

    **A loan ends by itself at `ends_at`**: active means not returned and not
    yet ended, read against the clock (`digital_loans.active`), so nothing
    has to run for a loan to expire. `given_back_at` is an early end only: the
    borrower's return, or the Book or its file leaving lending (`digital_loans.end_all`,
    or `end_every` for a Book going to the trash).

    **`mark` is what the delivered file carries** (`marking.py`, owner Q149):
    random, so nothing outside this row ties a leaked copy to a member, and a
    column rather than a digest of the id, so a mark still finds its loan after
    `SECRET_KEY` is rotated. `downloads` counts the download link's uses
    (`digital_loans.take_download`). `sqlite_autoincrement`, so a reused id
    never names another loan in a log.

    **Book owned and member owned**: the Book through the Shelf first, then
    the borrower, so a member reads their own loans and an admin all of them.
    """

    __tablename__ = "digital_loans"

    __table_args__ = (
        CheckConstraint(
            "ends_at > started_at AND (given_back_at IS NULL OR given_back_at >= started_at)",
            name="ck_digital_loans_period",
        ),
        CheckConstraint("downloads >= 0", name="ck_digital_loans_downloads"),
        Index("uq_digital_loans_mark", "mark", unique=True),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    book_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("books.id", ondelete="CASCADE"), nullable=False, index=True
    )
    borrower_user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    # Not `returned_at`: that name is the lending desk's. The loan house rules find a
    # write to `loans` by a column only `loans` has, and a second table carrying it
    # blinds them to the desk's own return (`test_house_rules.TestOneDeploymentIssuesALoan`).
    given_back_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    mark: Mapped[str] = mapped_column(
        String(DIGITAL_LOAN_MARK_LENGTH), nullable=False, default=lambda: secrets.token_hex(8)
    )
    downloads: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    # The Readium LCP licence issued for this loan (experimental), its id and
    # the document as the License Server signed it, UTF 8 JSON: one per loan, kept
    # so a second fetch serves the same licence rather than issuing another.
    # Written together by one conditional UPDATE (`lcp_licences.licence`).
    lcp_licence_id: Mapped[str | None] = mapped_column(
        String(LCP_LICENCE_ID_MAX), nullable=True, unique=True, index=True
    )
    lcp_licence: Mapped[str | None] = mapped_column(Text, nullable=True)
    # When the licence was last known closed at the server: revoked by Endpaper,
    # or read there as returned, revoked, cancelled, expired or unknown. Until
    # then the hourly poll reads its status (`lcp_licences.poll`); after, never.
    lcp_licence_closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    book: Mapped[Book] = relationship("Book", back_populates="digital_loans")
    borrower: Mapped[User] = relationship("User")


class LcpSurplusLicence(Base):
    """An LCP licence issued for a loan that kept another, whose revoke failed.

    Two fetches of one loan racing each get a licence and one is kept
    (`lcp_licences.licence`); the other is revoked at once. **Where that revoke
    fails the id is kept here**, so the hourly poll revokes it rather than the
    server holding two licences for one loan until the loan ends. A row goes
    once its licence is revoked, and with its loan.
    """

    __tablename__ = "lcp_surplus_licences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    digital_loan_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("digital_loans.id", ondelete="CASCADE"), nullable=False, index=True
    )
    licence_id: Mapped[str] = mapped_column(String(LCP_LICENCE_ID_MAX), nullable=False, unique=True)


#: A classification number, as text. `005.133` and `QA76.73.P98 V53 2021` are
#: both one, so this is a string and not a number.
#:
#: **120 rather than 40, and the widening is LCSH's.** The other three schemes
#: put a notation or an authority number here and none of them approaches 40.
#: LCSH has no identifier in the record at all (measured: no `valueURI` on any
#: of 2,280 `<subject>` elements in 900 live MODS records, 2026-08-24), so its
#: access point is the authorised heading string, subdivisions and all:
#: `University of Nebraska (Lincoln campus). University Galleries --
#: Exhibitions -- Periodicals` is 91 characters. Measured over the 1,559 LCSH
#: headings in those records, a bound of 40 refuses **399 of them, 25.6%**, and
#: it refuses exactly the subdivided ones, which are the informative ones. 80
#: still refuses 5; 100 and 120 refuse none.
#:
#: Widening it costs the row nothing that matters: `CLASSIFICATION_LABEL_MAX`
#: is 200 on the same table, so a heading row was already allowed 240 **characters**
#: of text and is now allowed 320. Characters rather than bytes matters here: an
#: LCSH heading is routinely non-ASCII, so the per book ceiling of 2,560
#: characters can be up to about 10 KB. Against a per book ceiling of eight rows
#: (`MAX_CLASSIFICATIONS_PER_BOOK`) that did not move.
CLASSIFICATION_NUMBER_MAX = 120

#: The caption a catalogue supplied for that number, in whatever language it
#: catalogues in. Longer than a tag name (100) because a DDC caption is a
#: sentence fragment: "Soziale Probleme, Sozialdienste, Versicherungen" is 47
#: characters and is not the longest.
CLASSIFICATION_LABEL_MAX = 200

#: How wide the stored shelf key has to be to hold any number the column takes.
#:
#: **Wider than the number, which is the whole trap.** A filing rule pads, so a
#: key is longer than the value it files: `Q1` is two characters and files as
#: thirteen. `filing.MAX_KEY_GROWTH` is the most a rule can add and is derived
#: from the three widths that add it, so this bound moves when they do rather
#: than being a number somebody remembered to update.
#:
#: SQLite does not enforce a `VARCHAR` length, so nothing truncates here today.
#: `tests/test_models.py::TestTheShelfKeyFitsItsColumn` is the enforcement, and
#: it measures rather than asserts: the longest key the longest admissible
#: number can produce, against this bound.
CLASSIFICATION_SORT_KEY_MAX = CLASSIFICATION_NUMBER_MAX + filing.MAX_KEY_GROWTH


#: The longest code a classification scheme may have, and the width of
#: `classifications.scheme`, which holds one.
CLASSIFICATION_SCHEME_CODE_MAX = 20

#: The longest name a classification scheme may have.
CLASSIFICATION_SCHEME_NAME_MAX = 80


class ClassificationSchemeRow(Base):
    """One classification scheme a `classifications` row may quote.

    **A row rather than an enum member**, so a library shelving by UDC or SuDoc
    adds one rather than waiting for a release. The four this
    code names are seeded and locked: `enums.ClassificationScheme` and
    `classification_schemes.BUILT_IN` say why.

    **`code` is the primary key and the value `classifications.scheme` holds**,
    so the foreign key landed on the existing column and the migration
    rewrote no row. It never changes: a heading's identity is the scheme and
    the number together, so a code that moved would move every heading.

    **What a row costs that an enum did not**, and where each answer is:

    * A book pointing at a row that is gone. `fk_classifications_scheme`
      refuses the delete while any heading quotes the row, and
      `classification_schemes.remove` names how many books that is.
    * The closed union in the generated client. A response's `scheme` is a
      string now, and the client names a scheme it has no row for by its code.
    * The check constraint. `scheme` is a foreign key instead, and
      `backup.restore` adds a row for any code an archive's headings quote
      that its schemes do not.
    """

    __tablename__ = "classification_schemes"

    __table_args__ = (
        CheckConstraint(_enum_check("filing", FilingRuleName), name="ck_classification_schemes_filing"),
    )

    code: Mapped[str] = mapped_column(String(CLASSIFICATION_SCHEME_CODE_MAX), primary_key=True)
    name: Mapped[str] = mapped_column(String(CLASSIFICATION_SCHEME_NAME_MAX), nullable=False)
    # Which rule in `filing.py` files this scheme's numbers. Fixed when the
    # scheme is defined, because every stored key was computed under it.
    filing: Mapped[FilingRuleName] = mapped_column(
        String(20),
        nullable=False,
        default=FilingRuleName.GENERIC,
        server_default=FilingRuleName.GENERIC.value,
    )


class Classification(Base):
    """One published scheme's assertion about what a book is about.

    `GND`, `4203576-4`, `Schatz`: a scheme, a number and the caption that scheme
    gave the number. Three columns rather than the one string
    `"004 Informatik"` a catalogue used to hand over, because that string cannot
    be sorted, cannot be matched across languages and does not say which scheme
    it came from.

    **A Dewey row has no caption at all today**, and that is the shape rather
    than a gap: MARC 082 carries the notation and the printed schedule carries
    the words, and every live supplier of a Dewey number here is MARC.

    **`number` is the scheme's own identifier for the heading**, which is a
    shelf notation in DDC and LCC, an authority record number in GND, and the
    authorised heading string itself in LCSH. What the first three have in
    common is the thing the column exists for: the identifier is stable, and
    the caption is whatever the supplying record wrote. For Dewey that was
    measured across languages in round 1; for GND it is one supplier and German
    captions, so the stability is the identifier's own property rather than
    something this catalogue has seen tested.

    **LCSH is the exception and it is stored as one rather than pretended
    away.** The record carries no identifier for a subject heading (no
    `valueURI` on any of 2,280 live `<subject>` elements, 2026-08-24), so the
    string is the access point and there is no second, stabler half to keep. An
    LCSH row as this parser writes it has `number` and no `label`: putting the same words in
    both would be one fact stored twice, and the unique index has to be on the
    half that identifies. `ClassificationScheme` says what that costs.

    **Not a tag, and not a category.** The three are one store with three jobs,
    and the difference is provenance: a tag is this library's own word, a
    category is whatever the publisher claimed, and a row here is somebody at a
    national library placing the book in a published schedule. Only the last
    means anything to another institution, which is why it is kept whole rather
    than flattened into either of the others.

    **The number is what gets matched, never the label.** `004` is Informatik
    in a German record and Computing in an English one. `ddc.tag_names`
    projects the number onto the library's vocabulary, and that projection is
    a **suggestion** offered at add time: no endpoint writes a tag from it. See
    `serialisation.suggested_tag_ids` for what the client does with it.

    Unique per instance, scheme and number, so selecting the same record twice,
    from one copy or from two, fills nothing in twice. Not unique on the number
    alone: a book carries a DDC and an LCC at once, and often two DDC numbers from two
    catalogues that disagree about how precise to be (K10plus returned both
    `005.133` and `004` for one ISBN, measured 2026-08-23).
    """

    __tablename__ = "classifications"

    __table_args__ = (
        Index(
            "uq_classifications_instance_scheme_number",
            "instance_id",
            "scheme",
            "number",
            unique=True,
        ),
        # **A CHECK here and a foreign key on `scheme` beside it.** A CHECK
        # costs a batch table rebuild every time its enum grows, which is a
        # fair price for an enum that is closed. The schemes are rows a
        # library adds. `HeadingKind` does not grow: it answers whether a
        # record was talking about the work, its form or the object in your
        # hand, and adding a catalogue cannot add a fourth answer.
        #
        # What it buys is the failure `b8e2f4c7a913` was written for.
        # `backup.restore` inserts through Core, where neither a Pydantic model
        # nor a `@validates` hook fires, so an archive decides this value, and
        # `ClassificationOut`, `PublicClassificationOut` and `HeadingFacetOut`
        # all type the field: one unrecognised row 500s the member listing, the
        # facet endpoint and the unauthenticated public catalogue, for good.
        # Measured on the real models, 2026-09-06, 15 of 15 hostile values.
        # **`subject` is not one of the permitted values**, which puts
        # `enums.HeadingKind`'s argument at its strongest rung instead of in a
        # comment: a subject is what a null reads as, so the word would be a
        # second spelling of one state.
        #
        # **Derived through `_enum_check` rather than written out**, and it is
        # the paragraph above that this is bought against: "`HeadingKind` does
        # not grow" was a reason nothing was testing. Written out, a member
        # added to that enum **with a rank in `classifications.KIND_ORDER`**,
        # which is the state an author reaches the moment they make
        # `test_every_kind_has_a_rank` green, is written by every writer and
        # refused by the database at the flush: a 500 on enrichment with
        # nothing naming the constraint. The bare member add was always loud;
        # what was silent is the constraint the author then never visits.
        # `SUBJECT` is the `excluding` arm rather than a filter anywhere
        # downstream, for the reason two paragraphs up, and `_enum_check`
        # carries what the derivation costs when an enum is reordered.
        CheckConstraint(
            _enum_check("kind", HeadingKind, nullable=True, excluding=(HeadingKind.SUBJECT,)),
            name="ck_classifications_kind",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    # No `index=True`: `uq_classifications_instance_scheme_number` leads with
    # this column, so a second index on it would be a write cost with no read
    # behind it. The same reasoning as `quotes.book_id`. **On the instance**: a
    # heading describes the work, so every copy reads the same headings.
    # `active_history` for the item's reason: a heading moved off an instance
    # clears the spines it leaves.
    instance_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("instances.id", name="fk_classifications_instance_id", ondelete="CASCADE"),
        nullable=False,
        active_history=True,
    )
    # A string, not `ClassificationScheme`: any row of `classification_schemes`
    # may be quoted, and the four the enum names are only the seeded ones.
    # `RESTRICT` is the delete refusal the owner chose; see that model.
    scheme: Mapped[str] = mapped_column(
        String(CLASSIFICATION_SCHEME_CODE_MAX),
        ForeignKey("classification_schemes.code", name="fk_classifications_scheme", ondelete="RESTRICT"),
        nullable=False,
    )
    number: Mapped[str] = mapped_column(String(CLASSIFICATION_NUMBER_MAX), nullable=False)
    # Null where the source carries the number alone. MARC 082 is exactly that
    # shape: the field holds the number and the printed schedule holds the
    # words, so there is nothing to store and inventing a caption from our own
    # mapping would put our word in a column that records theirs.
    label: Mapped[str | None] = mapped_column(String(CLASSIFICATION_LABEL_MAX), nullable=True)
    # What the record said it was asserting: a subject, a content type or a
    # carrier. See `enums.HeadingKind`, and `ck_classifications_kind` above for
    # why this one is constrained where `scheme` is not.
    #
    # **Nullable, and the null is load bearing rather than a default nobody got
    # round to**: it means the record never declared. `enums.HeadingKind` is
    # where that argument lives and is not repeated here.
    kind: Mapped[HeadingKind | None] = mapped_column(String(20), nullable=True)
    # Where this number stands on a shelf, under its own scheme's rule. See the
    # class docstring for why it is a column rather than an expression, and
    # `_file_the_numbers` below for what keeps it in step.
    #
    # **NOT NULL and no default, which is the enforcement.** A writer that
    # reached this table without deriving the key would otherwise store a null,
    # and `_shelf_order` puts nulls last, so the row would file at the end of
    # every shelf with nothing red anywhere. As it stands such a write raises
    # `IntegrityError` at the flush.
    sort_key: Mapped[str] = mapped_column(String(CLASSIFICATION_SORT_KEY_MAX), nullable=False)

    instance: Mapped[Instance] = relationship("Instance", back_populates="classifications")


class PendingHeading(Base):
    """A heading a harvested record carries that nobody has confirmed yet.

    **Not a `Classification`**, because ADR 0006 has a heading reach a Book only
    through a door a Member's choice opened, and naming a repository once
    confirms no record. So a harvest raises its record's headings here, and an
    admin confirms or discards a Book's whole set (`pending_headings.py`).

    **A settled row stays, with `settled_at` set, whether it was confirmed or
    discarded**, so the next harvest of the same record does not raise it
    again; a heading the record newly carries is raised. Kept after a confirm
    too, so a heading a Member later removed, or one the ceiling dropped at
    the confirm, is not offered again on every run.

    **Raised only on a Book the record is**: one the harvest created, or one
    it matched by the record's identifier. A Book matched by ISBN or by author
    and title gets none, as before.

    **`scheme` has no foreign key**, unlike `classifications.scheme`: a
    suggestion must not block deleting a scheme. `add_headings` drops one whose
    scheme has gone, at the confirm.

    **No `instance` relationship**: owned by the instance, with no Member of
    its own, read only off `Instance.pending_headings`, so its visibility is
    its items' entirely. Named in `INSTANCE_CHILDREN` in `tests/test_shelf.py`.
    """

    __tablename__ = "pending_headings"

    __table_args__ = (
        # One suggestion per heading per instance, whatever its state, which is
        # what lets a discard be remembered. Leads with `instance_id`, so that
        # column needs no index of its own.
        Index("uq_pending_headings_instance_scheme_number", "instance_id", "scheme", "number", unique=True),
        # `ck_classifications_kind`'s rule, for its reason: `backup.restore`
        # writes through Core, and a confirm hands the value to the schema.
        CheckConstraint(
            _enum_check("kind", HeadingKind, nullable=True, excluding=(HeadingKind.SUBJECT,)),
            name="ck_pending_headings_kind",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    # On the instance, since a suggestion follows the headings it would join.
    instance_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("instances.id", name="fk_pending_headings_instance_id", ondelete="CASCADE"),
        nullable=False,
    )
    # The run that raised it: provenance, never read to decide anything.
    harvest_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("harvests.id", name="fk_pending_headings_harvest_id"), nullable=False
    )
    scheme: Mapped[str] = mapped_column(String(CLASSIFICATION_SCHEME_CODE_MAX), nullable=False)
    number: Mapped[str] = mapped_column(String(CLASSIFICATION_NUMBER_MAX), nullable=False)
    label: Mapped[str | None] = mapped_column(String(CLASSIFICATION_LABEL_MAX), nullable=True)
    kind: Mapped[HeadingKind | None] = mapped_column(String(20), nullable=True)
    # Null while pending. Set by a confirm or a discard and never cleared,
    # which is what remembers a settled heading: see the class docstring.
    settled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


#: Where `_file_the_numbers` keeps a session's filing rules, in `Session.info`.
_FILING_RULES_KEY: Final = "classification_filing_rules"


def filing_rules(session: Session, connection: Connection | None = None) -> dict[str, str]:
    """Every scheme's code and the filing rule it names, read once per session.

    **Once per session rather than once per row**, because a MARC import
    writes a whole file of headings through one session and a statement per
    heading would be the N+1 the cost tests exist to catch. A rule cannot go
    stale inside a session that did not change it: `filing` is fixed when a
    scheme is defined. The one way to change it is to delete the scheme and
    define it again, which needs no heading to quote it; a session that does
    either calls `forget_filing_rules`. **Another session doing so is not
    seen**: a long session that cached the rules before another deleted and
    redefined `x`, or defined it, files later headings under `x` by the rule
    it cached, or the generic one. That needs an admin's redefine racing a
    long write under a library's own scheme, which no reader produces today.

    `connection` is the flush's own, from inside a mapper event, where issuing
    a statement through the session is not allowed.
    """
    rules = session.info.get(_FILING_RULES_KEY)
    if rules is None:
        statement = select(ClassificationSchemeRow.code, ClassificationSchemeRow.filing)
        executed = connection.execute(statement) if connection is not None else session.execute(statement)
        rules = {str(code): str(rule) for code, rule in executed}
        session.info[_FILING_RULES_KEY] = rules
    return rules


def forget_filing_rules(session: Session) -> None:
    """Make the next `filing_rules` on this session read the table again."""
    session.info.pop(_FILING_RULES_KEY, None)


def _file_the_numbers(_mapper: Mapper[Classification], connection: Connection, row: Classification) -> None:
    """Keep `sort_key` in step with every ORM write of the two it derives from.

    **At the flush rather than at assignment**, which is where it used to be,
    as a `@validates` hook. The rule is a column of the scheme's row now, and
    an attribute hook has no session to read it through. A flush has one.

    An update that changed neither `scheme` nor `number` keeps its key, so
    filling in a caption reads no rule. A Core insert never fires this, which
    is `backup.restore`: `backup._parse_row` derives the key there, through the
    same `filing.sort_key_under`.

    A scheme with no row files under the generic rule here, and the foreign
    key refuses the row in the same flush, so no wrong key is stored.
    """
    state = inspect(row)
    if state.persistent and not (
        state.attrs.scheme.history.has_changes() or state.attrs.number.history.has_changes()
    ):
        return
    session = object_session(row)
    rules = filing_rules(session, connection) if session is not None else {}
    row.sort_key = filing.sort_key_under(rules.get(row.scheme), row.number)


event.listen(Classification, "before_insert", _file_the_numbers)
event.listen(Classification, "before_update", _file_the_numbers)


# ── A spine printed under a class number that has since moved ────────────────
#
# **The spine stamp clears when the class number an item reads changes**, so the
# copy is listed again under "no spine label yet" (owner, Q48, 2026-11-27). The
# item stamp never clears: the accession number it vouches for never changes.
#
# **Here rather than at each door, for `_sweep_described_by_nothing`'s reason**:
# headings are written by a lookup, an enrichment, a picked heading, a MARC
# import, a confirmed pending set and a merge, and an item reads another set
# when it is repointed, by a member or by a merge's bulk UPDATE. A door added
# later would forget. Every heading of the instance counts, whatever its
# scheme: a sheet may print any scheme (`labels.SheetScheme`) and the stamp
# does not say which one it was printed under, so a heading the sheet did not
# print clears it too. That errs toward listing a copy whose spine is right,
# never toward hiding one whose spine is stale.
#
# **The same for the rest of what a spine prints** (ticket 870): the copy's own
# call number, and its shelf's call number prefix, whether the prefix changes
# or the copy moves to a shelf with another one. A member's edit, a bulk move,
# a merge's fill and a shelf's deletion all write the item through the ORM, so
# `_an_item_repointed` sees each. A statement given to `Session.execute` is
# seen by `_bulk_writes_forget_the_spines`: one moving `collection_id` clears
# the stamp in the same UPDATE, and one setting `books.call_number` or
# `collections.call_number_prefix` is refused, since neither the shelf key
# nor the shelf's spines can follow it in SQL. No application module writes
# any of the three that way.
#
# What no listener sees is `backup.restore`'s Core insert, which puts back the
# stamps an archive holds; SQL written as text, which `harvest.py` already
# keeps out of the application tree; and `Session.bulk_update_mappings` and
# `bulk_insert_mappings`, which go to the persistence layer with neither a
# mapper event nor `do_orm_execute`. No application module calls either.

#: Where a flush gathers the instances whose headings it wrote, so their
#: spines clear in one UPDATE at its end. Cleared per heading row, a MARC
#: import scanned the session and issued an UPDATE for each of its headings.
_SPINES_TO_FORGET: Final = "spines_to_forget"

#: Where a flush gathers the collections whose call number prefix it changed,
#: so the spines filed there clear at its end (`_a_prefix_changed`).
_SHELVES_TO_FORGET: Final = "shelves_to_forget"

#: Instances inserted in this transaction that no item with a spine stamp
#: reads: a heading written on one has nothing to clear, so it costs no UPDATE.
#: An item stored before the transaction reads one only once repointed, which
#: clears its own stamp (`_an_item_repointed`), and a stamp written on an item
#: of one, by a flush or a bulk statement, takes the instance out. A MARC import
#: flushes each record's new instance before its headings, so without this it
#: issued an UPDATE per record and ran slower than before the stamp existed.
_FRESH_INSTANCES: Final = "instances_no_spine_stamp_reads"

#: The columns of a heading a spine prints, or that move it to other items.
_WHAT_A_SPINE_READS: Final = frozenset({"scheme", "number", "instance_id"})


def _forget_the_spines(session: Session, instance_ids: Iterable[Any]) -> None:
    """Clear the spine stamp of every item of `instance_ids` that prints a heading.

    An item with a stamp of its own pending is left out: that write is the
    member's, and newer, and its own UPDATE may already have run in this
    flush, which the statement here would otherwise undo. The fold relies on
    this until its flush (`folding._keep_the_printed_stamps`): a stamp carried
    from a loser is pending, and the headings it carries over land after that
    flush, so they clear it. So is an item with its own call number, which its
    spine prints in place of any heading (ticket 870).
    """
    _clear_the_spines_by(session, "instance_id", instance_ids, unless_set="call_number")


def _forget_the_shelved_spines(session: Session, collection_ids: Iterable[Any]) -> None:
    """Clear the spine stamp of every item filed in `collection_ids`, whose
    prefix each of their spines prints as its top line (ticket 870). Left out
    as `_forget_the_spines` leaves them out."""
    _clear_the_spines_by(session, "collection_id", collection_ids)


def _clear_the_spines_by(session: Session, column: str, values: Iterable[Any], unless_set: str = "") -> None:
    """Clear the spine stamp of every item whose `column` holds one of `values`,
    but none whose `unless_set` column holds a value.

    One UPDATE through the session (a `Connection` taken from the session
    would pass `harvest.py`'s doors, which `tests/test_harvest.py` refuses),
    and each item the session holds among the rows it cleared is given the
    cleared value as loaded, so a read later in the transaction does not
    answer a stamp the row no longer carries.
    """
    ids = sorted({value for value in values if value is not None})
    if not ids:
        return
    books = cast(Table, Book.__table__)
    kept = [books.c[unless_set].is_(None)] if unless_set else []
    statement = (
        update(books)
        .where(
            books.c[column].in_(ids),
            books.c.spine_label_printed_at.is_not(None),
            books.c.id.not_in(_stamps_pending(session, column, ids)),
            *kept,
        )
        .values(spine_label_printed_at=None)
        .returning(books.c.id)
    )
    for book_id in session.scalars(statement).all():
        if (held := session.identity_map.get(identity_key(Book, book_id))) is not None:
            set_committed_value(held, "spine_label_printed_at", None)


def _stamps_pending(session: Session, column: str, ids: list[int]) -> list[int]:
    """The items whose `column` holds one of `ids` the session is about to give a spine stamp.

    Read off the state's dict, never the attribute: an expired id loaded here
    would be a query in the middle of a flush. `session.new` too, since an
    item inserted earlier in this flush joins the identity map only at its
    end. Only new and modified objects, so the cost is the flush's, not the
    session's. A None in NOT IN makes the whole predicate NULL and clears
    nothing, so ids not yet assigned are dropped.
    """
    states = [inspect(row) for row in (*session.new, *session.dirty)]
    return sorted(
        state.dict["id"]
        for state in states
        if state.class_ is Book
        and state.dict.get(column) in ids
        and state.dict.get("id") is not None
        and state.attrs.spine_label_printed_at.history.added
    )


def _instances_left_by(state: InstanceState[Any]) -> set[int]:
    """The instances a row pointed at before this flush, read off both
    attributes, since a writer may set either."""
    old = {i for i in state.attrs.instance_id.history.deleted if i is not None}
    return old | {i.id for i in state.attrs.instance.history.deleted if i is not None and i.id is not None}


def _note_the_spines(row: Classification, instance_ids: Iterable[int | None]) -> None:
    """Gather what the flush clears at its end (`_a_flush_forgets_the_spines`)."""
    if (session := object_session(row)) is not None:
        session.info.setdefault(_SPINES_TO_FORGET, set()).update(instance_ids)


def _a_heading_added_or_removed(
    _mapper: Mapper[Classification], _connection: Connection, row: Classification
) -> None:
    _note_the_spines(row, [row.instance_id])


def _a_heading_changed(_mapper: Mapper[Classification], _connection: Connection, row: Classification) -> None:
    """A caption or a kind filled in prints nothing new; a scheme, a number or
    a move to another instance does, for the items on both sides."""
    state = inspect(row)
    if any(
        state.attrs[name].history.has_changes() for name in ("scheme", "number", "instance_id", "instance")
    ):
        _note_the_spines(row, [row.instance_id, *_instances_left_by(state)])


def _a_flush_starts(session: Session, _context: Any, _instances: Any) -> None:
    """Drop what a flush that failed gathered, so the next one clears only its own."""
    session.info.pop(_SPINES_TO_FORGET, None)
    session.info.pop(_SHELVES_TO_FORGET, None)


def _a_flush_forgets_the_spines(session: Session, _context: Any) -> None:
    """Clear once for every heading the flush wrote, leaving out the instances
    of this transaction no stamped item reads (`_FRESH_INSTANCES`), and once
    for every shelf whose prefix it changed. `session.new` and each
    attribute's history still hold the flush's writes here, ids assigned."""
    named = session.info.pop(_SPINES_TO_FORGET, set())
    fresh = session.info.setdefault(_FRESH_INSTANCES, set())
    fresh |= {inspect(row).dict.get("id") for row in session.new if isinstance(row, Instance)}
    fresh -= _instances_given_a_stamp(session)
    _forget_the_spines(session, named - fresh)
    _forget_the_shelved_spines(session, session.info.pop(_SHELVES_TO_FORGET, set()))


def _instances_given_a_stamp(session: Session) -> set[Any]:
    """The instances of the items this flush writes a spine stamp on."""
    states = [inspect(row) for row in (*session.new, *session.dirty)]
    return {
        state.dict.get("instance_id")
        for state in states
        if state.class_ is Book and any(state.attrs.spine_label_printed_at.history.added)
    }


def _a_transaction_ends(session: Session, transaction: SessionTransaction) -> None:
    """Forget the fresh instances when their transaction or savepoint ends: an
    id rolled back may be given to another instance, which items do read."""
    if transaction.parent is None or transaction.nested:
        session.info.pop(_FRESH_INSTANCES, None)


def _an_item_repointed(_mapper: Mapper[Book], connection: Connection, item: Book) -> None:
    """An item given another instance reads that instance's headings; one
    given its own call number, or filed under another prefix, prints another
    spine (ticket 870). A merge filling either is the same write. Set on the
    row itself, so it goes in the item's own UPDATE."""
    state = inspect(item)
    if (
        _instances_left_by(state)
        or state.attrs.call_number.history.has_changes()
        or _refiled_under_another_prefix(connection, state)
    ):
        item.spine_label_printed_at = None


def _refiled_under_another_prefix(connection: Connection, state: InstanceState[Book]) -> bool:
    """Whether the item moved between shelves whose prefixes differ, unfiled
    counting as none. Read on the flush's connection, since a session query
    in a mapper event is a query in the middle of a flush. Moving between two
    shelves with no prefix, the usual library, clears nothing.

    An old shelf the session never loaded counts as a move: `collection_id`
    keeps no active history, so an expired old value leaves `deleted` empty
    where a loaded unfiled one leaves `[None]`. Read as unfiled, a copy moved
    off `REF` onto a shelf with no prefix would keep a stamp whose label still
    printed `REF`."""
    history = state.attrs.collection_id.history
    if not history.has_changes():
        return False
    if not history.deleted:
        return True
    left = next((shelf for shelf in history.deleted if shelf is not None), None)
    joined = state.dict.get("collection_id")
    named = [shelf for shelf in (left, joined) if shelf is not None]
    statement = select(Collection.id, Collection.call_number_prefix).where(Collection.id.in_(named))
    rows = connection.execute(statement).all()
    prefixes: dict[int | None, str | None] = {row.id: row.call_number_prefix for row in rows}
    return prefixes.get(left) != prefixes.get(joined)


def _a_prefix_changed(_mapper: Mapper[Collection], _connection: Connection, shelf: Collection) -> None:
    """Every spine filed on the shelf prints its prefix as the top line, so
    each falls due; cleared at the flush's end (`_a_flush_forgets_the_spines`)."""
    session = object_session(shelf)
    if session is not None and inspect(shelf).attrs.call_number_prefix.history.has_changes():
        session.info.setdefault(_SHELVES_TO_FORGET, set()).add(shelf.id)


def _bulk_writes_forget_the_spines(state: ORMExecuteState) -> Any:
    """The same rule for an UPDATE or DELETE given to `Session.execute`, which
    no mapper event sees: `shelf.items_follow`, the merge's repoint, is one."""
    table = getattr(getattr(state.statement, "table", None), "name", None)
    if table == "books":
        _a_bulk_item_write(state)
    if table == Collection.__tablename__ and state.is_update:
        _a_bulk_prefix(state)
    if table == Classification.__tablename__ and _a_write(state):
        return _a_bulk_heading_write(state)
    return None


def _a_write(state: ORMExecuteState) -> bool:
    """An UPDATE, DELETE or INSERT, which is every statement that moves a row."""
    return state.is_update or state.is_delete or state.is_insert


def _a_bulk_item_write(state: ORMExecuteState) -> None:
    """A stamp on any statement against the items, a repoint only on an UPDATE."""
    _a_bulk_stamp(state)
    if state.is_update:
        _a_bulk_repoint(state)


def _a_bulk_stamp(state: ORMExecuteState) -> None:
    """A spine stamp written in bulk may land on an item of a fresh instance,
    which no statement here can tell, so the transaction keeps none."""
    if any(row.get("spine_label_printed_at") is not None for row in _parameter_rows(state)):
        state.session.info.pop(_FRESH_INSTANCES, None)


#: What a spine reads off the item's own row and a bulk UPDATE may set in
#: SQL: the instance whose headings it prints and the shelf whose prefix tops
#: it. Either clears the stamp in the same statement, a refile between two
#: shelves with no prefix included, which errs toward listing.
_A_REPOINT: Final = frozenset({"instance_id", "collection_id"})


def _a_bulk_repoint(state: ORMExecuteState) -> None:
    """Clear the stamp in the statement that repoints, which reaches exactly its
    rows, and under `evaluate` the items the session holds too. A repoint by
    parameters is refused: those rows are named per row, and the statement
    cannot be told to clear them. So is one in `.ordered_values()`, which
    SQLAlchemy lets no `.values()` join.

    An own call number is refused in any form: its `call_number_key` is
    `filing.own_number_key`'s, which no SQL can compute, and without it the
    copy files out of place on both shelf orders with nothing failing."""
    rows = _parameter_rows(state)
    if any("call_number" in row for row in rows):
        raise RuntimeError("Set a copy's own call number through the ORM, so its shelf key is filed with it")
    statement = cast(Update, state.statement)
    values = getattr(statement, "_values", None) or {}
    if _A_REPOINT & {str(getattr(key, "key", key)) for key in values}:
        if getattr(statement, "_maintain_values_ordering", False):
            raise RuntimeError("Repoint items in .values(), so their spine stamps clear with them")
        state.statement = statement.values(spine_label_printed_at=None)
    elif any(_A_REPOINT & row.keys() for row in rows):
        raise RuntimeError("Repoint items in .values(), so their spine stamps clear with them")


def _a_bulk_prefix(state: ORMExecuteState) -> None:
    """A shelf's prefix written in bulk is refused: `_a_prefix_changed` is a
    mapper event, which a statement never fires, so every spine filed there
    would keep a stamp whose top line no longer reads."""
    if any("call_number_prefix" in row for row in _parameter_rows(state)):
        raise RuntimeError("Set a shelf's call number prefix through the ORM, so its spines fall due")


def _a_bulk_heading_write(state: ORMExecuteState) -> Any:
    """Every instance a matched heading held before, and every one the statement
    names after: a row its own WHERE no longer matches once moved is found by
    the value it was moved to. An UPDATE setting none of the columns a spine
    reads clears nothing, as the flush's `_a_heading_changed` does not.

    Refused before it runs where the rows it touches cannot be read: a WHERE
    bound by parameters, or an instance named by anything but a number. Read
    widely instead, either would clear every spine in the library or none."""
    rows = _parameter_rows(state)
    if state.is_update and not _WHAT_A_SPINE_READS & {key for row in rows for key in row}:
        return state.invoke_statement()
    named = [row["instance_id"] for row in rows if "instance_id" in row]
    if not all(isinstance(instance_id, int) for instance_id in named):
        raise RuntimeError("Name the instance a bulk heading write moves to as a number")
    before = [] if state.is_insert else list(state.session.scalars(_headings_matched_by(state)))
    result = state.invoke_statement()
    _forget_the_spines(state.session, [*before, *named])
    return result


def _headings_matched_by(state: ORMExecuteState) -> Select[int]:
    """The instances of the headings a bulk UPDATE or DELETE touches: those its
    own WHERE matches, or those its parameter rows name by `id`, the ORM's bulk
    update by primary key, which carries no WHERE."""
    matched = select(Classification.instance_id)
    where = getattr(state.statement, "whereclause", None)
    parameters = state.parameters
    if not parameters:
        return matched if where is None else matched.where(where)
    if where is None and not isinstance(parameters, Mapping) and all("id" in row for row in parameters):
        return matched.where(Classification.id.in_([row["id"] for row in parameters]))
    raise RuntimeError("Name the headings a bulk write touches in its WHERE, or by id alone")


def _parameter_rows(state: ORMExecuteState) -> list[dict[str, Any]]:
    """What a bulk statement sets, per row: its `.values()` and its parameters."""
    values = getattr(state.statement, "_values", None) or {}
    rows = [{str(getattr(key, "key", key)): getattr(value, "value", value) for key, value in values.items()}]
    parameters = state.parameters
    if isinstance(parameters, Mapping):
        return [*rows, dict(parameters)]
    return rows + [dict(row) for row in parameters or ()]


event.listen(Classification, "after_insert", _a_heading_added_or_removed)
event.listen(Classification, "after_delete", _a_heading_added_or_removed)
event.listen(Classification, "after_update", _a_heading_changed)
event.listen(Session, "before_flush", _a_flush_starts)
event.listen(Session, "after_flush", _a_flush_forgets_the_spines)
event.listen(Session, "after_transaction_end", _a_transaction_ends)
event.listen(Book, "before_update", _an_item_repointed)
event.listen(Collection, "after_update", _a_prefix_changed)
event.listen(Session, "do_orm_execute", _bulk_writes_forget_the_spines)


#: The longest identifier a store gives one Book.
#:
#: An ASIN is 10 characters and a Google Books volume id is 12, so every value
#: this table holds today spends a fifth of it. The number is not a guess about
#: either format: it is a **stored denial of service bound**, the job
#: `AUTHORITY_IDENTIFIER_MAX` does, and it is that constant's number on purpose.
#: Two identifier stores in one schema answering the same question with two
#: numbers is a difference somebody would later have to explain, and there is
#: nothing to explain: neither column knows what the next scheme's identifier
#: looks like, and both are bounding a value read out of somebody else's file.
#:
#: **The headroom is where the next scheme lands**, which is what the number
#: has to be chosen for rather than the two in hand: a UUID is 36 characters and
#: `urn:uuid:` before it makes 45, which is the widest shape a reader of a book
#: file or a device database plausibly hands over.
BOOK_IDENTIFIER_MAX = 60


class BookIdentifier(Base):
    """What a store or a DOI registration agency calls one Book, never its ISBN.

    `asin`, `B00J4YQKHY`: a scheme and the store's own number for the edition a
    member has. **Never an ISBN**, which has a column of its own and a check
    digit behind every path into it. `enums.BookIdentifierScheme` carries why
    widening that column was refused and is not repeated here.

    **A table rather than a column per scheme, and the case that decides it is
    already in the tree.** `POST /api/books/merge` folds up to 20 rows into one
    and `folding.fold` moves their children across, so one Book really
    can end up carrying an ASIN and a Google volume id: two rows for one book
    are commonly two imports of two stores, which is the same argument
    `DigitalReference` makes about two machines. A nullable column would have
    cost nothing today and a migration per store afterwards, and four stores are
    wired.

    **Unique per instance, scheme and value, not per instance and scheme.** The stricter
    key is what `author_identifiers` carries, because there a second differing
    assertion about one name is a conflict somebody has to look at. Here it is
    the ordinary outcome of a merge, and a unique index that refuses it turns a
    merge into an `IntegrityError` rather than into a question. Two ASINs on one
    instance say two Kindle entries were declared the same book, which is true
    and is worth keeping.

    **Instance owned, with no Member of its own**: an identifier names the
    edition every copy shares, and its visibility is its items' entirely, so a
    `added_by_user_id` here would be provenance no query consults, and
    `tests/test_shelf.py` records that a column of exactly that shape has
    dropped a table out of the privacy guard before. This table is named in
    `INSTANCE_CHILDREN` there.

    **Which store said so is deliberately not stored.** It is derivable for
    `asin` and it is not the fact: `google_books` reaches this table from a Play
    Books export today and would reach it from any reader that finds a volume
    id. A column naming the reader would be provenance nothing reads, and the
    one thing provenance buys on `author_identifiers`, telling a machine's
    assertion from a member's, does not arise: every row here came out of a file
    the member picked themselves.

    **Removable and never retyped**, which is `AuthorIdentifier`'s pair of rules
    and is only sound as a pair. `identifiers.add_identifiers` takes the
    refusal to retype one in place, and that refusal is safe only because a
    member may **delete** a row: "a fact that cannot be corrected is a trap
    rather than an invariant". So `DELETE /api/books/{book_id}/identifiers/
    {identifier_id}` removes one, and what stays refused is retyping a row to a
    different value, which is the operation that launders a guess into a fact.
    Whoever may write the Book may remove one, which is the **instance owned**
    paragraph above turned into a route: the row carries no Member of its own,
    so its permission is the Book's, less the refusal every edit of the shared
    description from a private copy meets (`routers.books`, owner, Q207).

    **Nothing re-asserts one on a Book that already exists, where
    `AuthorIdentifier` is re-asserted constantly**, and the difference is the
    number of writers rather than a second rule. That table is written from
    every catalogue record this app fetches, so a deleted row comes back by
    itself. Here `identifiers.add_identifiers` is reached from `_create_book`,
    which `POST /api/books` and `POST /api/books/scan` share and which always
    builds a new Book, and from the open access accept, which writes a DOI only
    when a member asks for it on that Book (`POST /api/books/{id}/open-access`).

    **So the road back is a merge, and this is the one place that says when it
    is open.** Some files must state the road, so the rule is not that nothing
    restates it: **no file states the road without the condition beside it.** A
    reader who meets the road alone believes a promise. Importing the store
    file again offers a second Book, and `folding.fold` moves that Book's
    rows onto this one. It offers nothing when this Book already holds the ISBN
    the file carries, or the `calibre_uuid` row a Calibre library's record carries:
    `_create_book` answers **409** rather than making a second Book, and an
    export carrying both an ISBN and a store identifier is
    the ordinary case rather than a corner, which is what a Play Books Takeout
    is. `backup.restore` reinstates this table with the rest of a database and
    is not a road anybody takes for one row. `schemas/identifier.py` is the
    register of the three writers.

    **What the client may therefore say is nothing about roads**: it asks
    before removing one and says only that the page it is on has no way back.
    The writer that would make this an ordinary refresh, a store import that
    updates a Book it already added, is named in `identifiers.py` and is not
    written.

    **Two readers match on it, both through `recognition`.** The Readwise pull
    links a Readwise book carrying an ASIN to the one Book the member can see
    with that ASIN (`recognition.Source.HIGHLIGHTS`), and writes nothing to a
    Book, only which Book a member's highlights land on. And an add carrying a
    `calibre_uuid`, an ASIN or a Google volume id answers 409 where a Book the
    member can see already carries it (`recognition.Source.CALIBRE` and
    `STORE`), which is how a Calibre record with no file and no ISBN, a Kindle
    book or a Play Books one is recognised on a second import.

    Otherwise what reads it is `BookOut`, which carries it on every Book a
    member fetches, the book detail page, which renders it as text beside the
    ISBN, the archive, which holds it, and the merge, which moves it. What
    deliberately does not: `/duplicates` still groups on a normalised title
    and author, and `PublicBookOut` withholds it, so a public shelf does not
    announce which stores the house buys from. See `docs/decisions.md` for
    what each of those would have cost.

    **Rendered as text and never as a link**, which is a decision about this
    column rather than about that page: an ASIN names an edition on the
    marketplace that issued it, and which store said so is deliberately not
    stored here, so a host in a URL would be a guess.
    """

    __tablename__ = "book_identifiers"

    __table_args__ = (
        # The identity is the assertion, not a row id, so re-importing a library
        # somebody imported last month finds the row instead of doubling it.
        # `instance_id` therefore carries no `index=True` of its own, the reason
        # `quotes.book_id` does not: a composite leading with the same column
        # serves every lookup a standalone one would.
        #
        # **The value is in the key**, and `AuthorIdentifier`'s index is not.
        # See the class docstring: there a second differing assertion is a
        # conflict, here it is what a merge produces.
        Index(
            "uq_book_identifiers_instance_scheme_value",
            "instance_id",
            "scheme",
            "value",
            unique=True,
        ),
        # **The lookup by value**, which the unique index above cannot serve
        # because it leads with `instance_id`: an add carrying a Calibre uuid or a
        # store identifier asks it for each (`recognition.recognise_one`), so
        # an import of nine hundred books asks it up to eighteen hundred times.
        Index("ix_book_identifiers_scheme_value", "scheme", "value"),
        # Built from the enum rather than written out, `ck_author_identifiers_
        # scheme`'s rule: the literal list left a value the application accepts
        # and the database rejects every time the enum grew, and the failure
        # landed as an `IntegrityError` at the first write. The migration still
        # spells the list out, because a revision has to say what it did on the
        # day it ran, and `tests/test_schema.py` asks the **migrated** database
        # whether each member is storable, which a model built one cannot.
        CheckConstraint(
            _scheme_check(BookIdentifierScheme),
            name="ck_book_identifiers_scheme",
        ),
        # **Three arms and three rules, and the character ceiling is the one
        # that bounds nothing on its own.** SQLite's `length()` counts
        # characters up to the first NUL, so the ceiling alone admits a value
        # nothing bounded on a Core insert, which is `backup.restore`. The NUL
        # clause shuts that tail and **does not make the ceiling exact**:
        # `length()` counts one character per lead byte and then skips
        # continuation bytes without limit, so the pair admitted sixty counted
        # characters at 1,000,020 bytes carrying no NUL at all, measured on
        # sqlite 3.46.1 and 3.50.4. The byte budget is the only arm that counts
        # what reaches the disk, and the only one a lead byte cannot walk past.
        #
        # **Four bytes per character is a property of valid UTF-8, not of this
        # column**, which is why the budget is four times the ceiling: every
        # writer binds a Python `str` and an archive's manifest is JSON, so the
        # reachable maximum is 240 and the widest legitimate value lands exactly
        # on the budget. The arm is the last line for a write that never came
        # through this application, which is the reason
        # `ck_opds_servers_base_url` gives for carrying one.
        #
        # **The pair the two credential columns carry is what this column
        # cannot have**: a NUL clause beside a charset rule confining the value
        # to one byte per character, a store's token being whatever the store
        # wrote.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    f"length(value) > 0 AND length(value) <= {BOOK_IDENTIFIER_MAX}"
                    " AND instr(value, char(0)) = 0"
                    f" AND length(CAST(value AS BLOB)) <= {4 * BOOK_IDENTIFIER_MAX}"
                ),
                postgresql=(
                    f"length(value) > 0 AND length(value) <= {BOOK_IDENTIFIER_MAX}"
                    f" AND octet_length(value) <= {4 * BOOK_IDENTIFIER_MAX}"
                ),
            ),
            name="ck_book_identifiers_bounds",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    # No `index=True`: `uq_book_identifiers_instance_scheme_value` leads with
    # it. On the instance: an identifier names the edition every copy is of.
    instance_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("instances.id", name="fk_book_identifiers_instance_id", ondelete="CASCADE"),
        nullable=False,
    )
    scheme: Mapped[BookIdentifierScheme] = mapped_column(String(20), nullable=False)
    # Stored as the store wrote it, case included. **Not folded**, unlike
    # `authors.author_key`: a name is a spelling somebody typed and this is an
    # opaque token, so `zyTCAlFPjgYC` and `ZYTCALFPJGYC` are two different
    # volumes rather than two spellings of one. Folding would collapse them.
    #
    # Indexed with the scheme by `ix_book_identifiers_scheme_value`, for the
    # one lookup by value the class docstring names.
    value: Mapped[str] = mapped_column(String(BOOK_IDENTIFIER_MAX), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    instance: Mapped[Instance] = relationship("Instance", back_populates="identifiers")


#: The most bytes an online link's URL may take as a record writes it,
#: escaped, which is what a page pays: `catalogue.Link.of` on the way in and
#: `ck_online_links_bounds` at the column (`_URL_AS_WRITTEN`). What eight of them
#: cost a page is measured at `marc.EXPORT_PAGE_RECORDS` and in
#: `docs/security.md` §SRU.
ONLINE_LINK_URL_MAX_BYTES = 2048

#: The URL as a MARCXML record writes it: `ElementTree` escapes exactly these
#: three in text, as `xml.sax.saxutils.escape` does. Bounding this rather than
#: the stored bytes makes the column hold what `catalogue.Link.of` holds, so a
#: restored row the export would drop is refused at the insert instead.
_URL_AS_WRITTEN = "replace(replace(replace(url, '&', '&amp;'), '<', '&lt;'), '>', '&gt;')"

#: The longest link text. Cut rather than refused on import: it is a label.
ONLINE_LINK_LABEL_MAX = 200

#: How many links one instance keeps, every copy reading the same ones. MARC
#: repeats `856` freely; past this an import keeps the first ones the record
#: listed.
MAX_ONLINE_LINKS_PER_BOOK = 8


class OnlineLink(Base):
    """A catalogue record's link to an online resource: MARC 856. **Never fetched.**

    **Not a file reference.** `DigitalReference` is where a Member says their
    own file is, and it never leaves this application; a row here is what a
    catalogue said is online, and it is the only thing the MARC export writes
    to `856`. The owner's ruling of 2026-10-15 keeps the two apart.

    **Instance owned, with no Member of its own**, for `BookIdentifier`'s
    reason: its visibility is its items' entirely. Named in `INSTANCE_CHILDREN`
    in `tests/test_shelf.py`.

    **The URL is `http` or `https` with a host, held three times**:
    `custom_fields.web_link` on the way in, `ck_online_links_scheme` for a row
    `backup.restore` writes through Core, and `safeHref` in the browser before
    any of it becomes an `href`.
    """

    __tablename__ = "online_links"

    __table_args__ = (
        # A record listing one URL twice, or a second import of the same file,
        # finds the row instead of doubling it. Leads with `instance_id`, so
        # that column needs no index of its own.
        Index("uq_online_links_instance_url", "instance_id", "url", unique=True),
        CheckConstraint(
            "url LIKE 'http://%' OR url LIKE 'https://%'",
            name="ck_online_links_scheme",
        ),
        CheckConstraint(
            _enum_check("relation", LinkRelationship, nullable=True),
            name="ck_online_links_relation",
        ),
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    f"length(CAST({_URL_AS_WRITTEN} AS BLOB)) <= {ONLINE_LINK_URL_MAX_BYTES} "
                    f"AND (label IS NULL OR (length(label) <= {ONLINE_LINK_LABEL_MAX} "
                    f"AND length(CAST(label AS BLOB)) <= {4 * ONLINE_LINK_LABEL_MAX}))"
                ),
                postgresql=(
                    f"octet_length({_URL_AS_WRITTEN}) <= {ONLINE_LINK_URL_MAX_BYTES} "
                    f"AND (label IS NULL OR (length(label) <= {ONLINE_LINK_LABEL_MAX} "
                    f"AND octet_length(label) <= {4 * ONLINE_LINK_LABEL_MAX}))"
                ),
            ),
            name="ck_online_links_bounds",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    # On the instance: MARC 856 is part of the record every copy shares.
    instance_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("instances.id", name="fk_online_links_instance_id", ondelete="CASCADE"),
        nullable=False,
    )
    url: Mapped[str] = mapped_column(String(ONLINE_LINK_URL_MAX_BYTES), nullable=False)
    label: Mapped[str | None] = mapped_column(String(ONLINE_LINK_LABEL_MAX), nullable=True)
    # Not `relationship`, which would shadow SQLAlchemy's in this class body.
    relation: Mapped[LinkRelationship | None] = mapped_column(String(10), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    instance: Mapped[Instance] = relationship("Instance", back_populates="online_links")


#: How many images a Book keeps beside its shelf cover: a back cover, a spine,
#: a dust jacket variant and room to spare. With the shelf cover that is eight,
#: so one Book holds at most eight times `config.MAX_UPLOAD_BYTES` on disk
#: through the writers that add one. `docs/decisions.md` records why eight.
MAX_COVER_IMAGES_PER_BOOK = 7


class CoverImage(Base):
    """A further image of a Book, kept beside the cover the shelf shows.

    **The shelf cover stays `instances.cover_url`**, so every listing, the OPDS feed
    and the public catalogue read exactly what they read before; a row here is
    only ever shown on the book page. Choosing one as the shelf cover swaps the
    two: `routers/books.shelve_cover_image` says how.

    **Book owned, with no Member of its own**, like `OnlineLink`: an image of a
    Book is the household's evidence of which edition it holds, so its
    visibility is the Book's entirely. Named in `BOOK_OWNED_TABLES` in
    `tests/test_shelf.py`, and read only through `Book.cover_images`.

    **The file is named by this row's id, not the Book's**: see
    `cover_store.write_image_slot`. That is what lets a merge carry a row to
    the survivor without touching the disk.

    **`sqlite_autoincrement`**, because the id is the file's name and a reused
    id on SQLite would hand a new row a cached URL that once served somebody
    else's image. Postgres never reissues a sequence value.
    """

    __tablename__ = "cover_images"

    __table_args__ = (
        # The extensions `cover_store` writes, which are the ones the cover
        # route serves. A row naming another could never be served. Derived,
        # and the migration writes out the set as it stood that day.
        CheckConstraint(_enum_check("extension", ImageExtension), name="ck_cover_images_extension"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    book_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("books.id", ondelete="CASCADE"), nullable=False, index=True
    )
    extension: Mapped[str] = mapped_column(String(4), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    book: Mapped[Book] = relationship("Book", back_populates="cover_images")

    @property
    def url(self) -> str:
        """Where the cover route serves this image, behind the Book's read rule."""
        return covers.image_slot_url(self.book_id, self.id, self.extension)


#: The longest name a Library may give one of its own fields.
#:
#: Shorter than a Tag's 100 because this one is a **label read beside a value**
#: rather than a word in a picker: "Calibre-web" and "Bought from" are the
#: shape, and a name that wraps has already stopped being a label.
CUSTOM_FIELD_NAME_MAX = 60

#: The longest value one may hold.
#:
#: The same 500 `instances.cover_url` takes, and for the same reason: the value
#: this feature exists to store is a URL into another system, and a URL is the
#: longest thing anybody puts in a one-line field. It is a **stored denial of
#: service bound** as much as a display one, which is why the column is not
#: `Text`: see `ck_custom_field_values_bounds`.
CUSTOM_FIELD_VALUE_MAX = 500

#: How many fields the Library may define at all.
#:
#: **This is the only ceiling the feature needs**, and that is worth stating
#: rather than leaving to be re-derived. A Book holds at most one value per
#: definition (`uq_custom_field_values_book_field`), so bounding the
#: definitions bounds every Book's payload, every rename's blast radius and
#: every row this feature can add. Without it a Library could define ten
#: thousand fields and make one Book's page ten thousand rows.
#:
#: 25 rather than a rounder number because it is past what §24 describes (one
#: link to another system, plus whatever else a Household turns out to keep)
#: and small enough that `custom_fields.definitions` can scan the whole table
#: in Python to fold a name, which is what `create_tag` does and why.
MAX_CUSTOM_FIELDS = 25


class CustomField(Base):
    """A fact this Library keeps about Books that the schema does not know.

    The first concrete one, and the reason this table exists: a link to the
    Book in a calibre-web instance. There is nowhere to put that, and a column
    per Household opinion is a schema nobody can migrate.

    **Library wide, like a Tag and unlike a reading record.** Defining one is
    additive and says nothing about any Book; filling it in is the per Book
    half and lives in `CustomFieldValue`.

    **Two tables rather than a JSON column on `books`.** A JSON blob cannot be
    renamed without rewriting every row that mentions the old name, which is
    exactly what user story 5 forbids: the values must survive a rename. Here
    a rename is one UPDATE of one row and no value moves at all.

    **Never a privacy boundary**, unlike a `Collection` marked restricted. A
    field is a shape, not an access rule: what may be read is decided by
    `visible_to()` on the Book the value hangs off, and nothing here is
    consulted by that decision. `created_by_user_id` does not change that and
    is the one place the distinction has to be read carefully: it decides who
    may **relabel** a name, and never which Books a value on it reaches.

    Ordered by `id` wherever it is listed, which is the order the Library
    defined them in. No `position` column: reordering is a feature nobody asked
    for, and insertion order is stable, which is the property a reader needs.
    """

    __tablename__ = "custom_fields"

    # SQLite ignores a VARCHAR width, so the width below documents the column
    # and this enforces it. Measured on `quotes`, not assumed: a Core insert of
    # 50,000 characters into a `String(2000)` stores 50,000. `backup.restore`
    # is the one path that reaches this table without a Pydantic model.
    __table_args__ = (
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    f"length(name) > 0 AND length(name) <= {CUSTOM_FIELD_NAME_MAX}"
                    f" AND length(CAST(name AS BLOB)) <= {4 * CUSTOM_FIELD_NAME_MAX}"
                ),
                postgresql=(
                    f"length(name) > 0 AND length(name) <= {CUSTOM_FIELD_NAME_MAX}"
                    f" AND octet_length(name) <= {4 * CUSTOM_FIELD_NAME_MAX}"
                ),
            ),
            name="ck_custom_fields_name_bounds",
        ),
        # **The enum is a plain VARCHAR, so this is what makes it closed.**
        # `CustomFieldOut.kind` is typed, so a row holding anything else makes
        # Pydantic raise while serialising the Library wide definitions route:
        # one bad row, a 500 on every read of the list, for good. That is the
        # poisoned row shape `custom_fields.link_target` is written against,
        # and the write path cannot close it, because `backup.restore` inserts
        # through Core and sees no Pydantic model and no validator. Refusing
        # the insert here makes a corrupt archive fail loudly at the restore
        # instead of quietly afterwards.
        #
        # **Declared here and not only in the migration**, which is where it
        # spent one round: `Base.metadata.create_all` builds the table from
        # this tuple, so a constraint living only in a revision is absent from
        # every database built that way and `--autogenerate` proposes dropping
        # it. `tests/test_custom_fields.py::
        # test_the_model_carries_the_kind_constraint_the_migration_declares`
        # is what caught it, twice.
        #
        # Interpolated from the enum rather than written out, so adding a kind
        # cannot leave the constraint behind. Through `_enum_check` rather than
        # a `sorted` join of its own, now that every one of these is one rule:
        # the DDL is stable across runs either way, `CustomFieldKind` renders
        # the same text under both, and what a single order buys is that
        # nothing has to decide which the next constraint takes.
        CheckConstraint(
            _enum_check("kind", CustomFieldKind),
            name="ck_custom_fields_kind",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    # Unique **binary**, which is the backstop rather than the rule anybody
    # meets: `custom_fields.define` folds in Python and answers the existing
    # row, because SQLite's `lower()` is ASCII only and would let `Ähnliches`
    # and `ähnliches` both exist. Same pair of mechanisms as `tags.name`, and
    # the same reason, recorded in `docs/decisions.md` under "SQLite folds case
    # in ASCII and Python does not".
    name: Mapped[str] = mapped_column(String(CUSTOM_FIELD_NAME_MAX), unique=True, nullable=False)
    kind: Mapped[CustomFieldKind] = mapped_column(String(20), nullable=False)

    # **The Member who defined it, and this one is read.** It carries no
    # `info={"provenance": ...}` for that reason: the three columns that do
    # are promises that nothing consults them, and this is the opposite, a
    # column added because two questions had no answer without a member axis
    # on the row.
    #
    # **`fields.Fields` is the only reader**, and it reads it off the class in
    # one query rather than off a row, which is what keeps the guard on the
    # other three able to refuse every instance read in the tree. The two
    # questions it answers are that class's fourth arm, a definition its
    # author may always be told about, and `renamable`, which is who may
    # relabel a Library wide name.
    #
    # **A schema field named for it would be a second reader**, and that is
    # the half no walk over source can see: Pydantic populates such a field
    # by reading the attribute off the row, so the column would reach every
    # client with no attribute access written anywhere. `CustomFieldOut`
    # publishes a derived `renamable` instead, and
    # `tests/test_fields.py::TestFieldsIsTheOnlyReaderOfTheAuthorColumn`
    # refuses the declaration as well as the statement.
    #
    # **Nullable, and null is not an error.** Every row defined before this
    # column existed has it, and so does every row from an archive taken
    # before it. Null means the field has no author to ask, which is the
    # state the whole table was in, so it keeps the rule it had: any Member
    # may rename it. A new refusal that applied to those rows would take a
    # working verb away from the library on the morning of the migration.
    #
    # Deliberately not indexed, like the three provenance columns: the table
    # has a ceiling of `MAX_CUSTOM_FIELDS` rows and is read whole.
    created_by_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)

    # **No `values` relationship, deliberately.** It would be a way to read
    # every Book's value for a field from a definition nobody had to be allowed
    # to see, which is the one shape this feature has to not offer, and a lazy
    # relationship is invisible to any rule that reads query shapes. Deleting a
    # definition does not need it: `custom_fields.remove` deletes the rows
    # itself, for the reason `delete_tag` clears its association rows rather
    # than trusting a cascade SQLite only enforces while a pragma is on.


class CustomFieldValue(Base):
    """What one Book holds in one of those fields.

    **A row exists only when there is something in it.** Clearing a value
    deletes the row rather than storing an empty string, which is what makes
    user story 4 structural: a Book with nothing to say about a field has no
    row, so there is nothing to render and nothing to filter out. The CHECK
    below is what keeps an empty string from arriving by another door.

    **Reachable only from a Book somebody already resolved.** `custom_fields.py`
    is the only module that queries this table and every one of its readers
    takes `Book` objects rather than ids, so a caller cannot ask for the values
    on a Book it could not fetch. That is the whole answer to user story 7, and
    it is structural: `visible_to()` is applied where it always was, on the way
    to the Book, and this table needs no second copy of the rule to forget.
    """

    __tablename__ = "custom_field_values"

    __table_args__ = (
        # One value per field per Book. A second row would render twice and
        # make "the value" ambiguous for every writer.
        Index(
            "uq_custom_field_values_book_field",
            "book_id",
            "field_id",
            unique=True,
        ),
        # The byte arm is what makes this a stored denial of service bound
        # rather than a display one: without it a single NUL walks an archive's
        # value past the ceiling. See `ck_digital_references_bounds`.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    f"length(value) > 0 AND length(value) <= {CUSTOM_FIELD_VALUE_MAX}"
                    f" AND length(CAST(value AS BLOB)) <= {4 * CUSTOM_FIELD_VALUE_MAX}"
                ),
                postgresql=(
                    f"length(value) > 0 AND length(value) <= {CUSTOM_FIELD_VALUE_MAX}"
                    f" AND octet_length(value) <= {4 * CUSTOM_FIELD_VALUE_MAX}"
                ),
            ),
            name="ck_custom_field_values_bounds",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    # No standalone index on either column: the composite unique above leads
    # with `book_id`, which is the only lookup this table has, and `field_id`
    # is read only to delete a definition's rows, which is rare and admin only.
    # The same reasoning `quotes.book_id` records.
    book_id: Mapped[int] = mapped_column(Integer, ForeignKey("books.id", ondelete="CASCADE"), nullable=False)
    field_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("custom_fields.id", ondelete="CASCADE"), nullable=False
    )
    value: Mapped[str] = mapped_column(String(CUSTOM_FIELD_VALUE_MAX), nullable=False)

    # `book` and nothing else. The relationship exists so that purging a Book
    # from the trash takes its values with it through the ORM cascade, the same
    # way it takes the notes and the quotes. There is deliberately no `field`
    # to walk in the other direction: see `CustomField`.
    book: Mapped[Book] = relationship("Book", back_populates="custom_field_values")


class OaiTombstone(Base):
    """A record a harvester could have seen and can no longer see.

    `Identify` advertises `deletedRecord` as `persistent` (owner, ticket 176), so
    a Book that leaves the public shelf, by the trash, by being made private, by
    a merge or by any other way, keeps answering as a deleted header forever.
    `harvest.py` writes and removes these rows; nothing else does.

    **Two columns and nothing else about the book**, which is the owner's
    condition: the row outlives the Book it names, so anything more on it would
    be a copy of a record that is no longer public. No foreign key either, for
    the same reason: the Book may be purged, and a key would take the tombstone
    with it.

    `book_id` is safe as the identity because an id is never issued twice:
    `AUTOINCREMENT` and a Postgres sequence never step back at head, and
    `harvest.wholesale` raises the counter past every tombstone after a
    restore, which carries Books but not the counter. A Book back on the public
    shelf has its tombstone removed in the same flush, so one id is never both.
    """

    __tablename__ = "oai_tombstones"

    book_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    #: When the record left the public shelf, stored to the second, served to the day.
    datestamp: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)


class Setting(Base):
    """One admin-editable setting, stored as text.

    A single key/value table rather than a column per setting: these are read
    rarely, written rarely, and adding one should not need a migration. Values
    are text and parsed by `settings_store`, which owns the typing.
    """

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


#: As wide as a `Locale` value and a `mail_text` key, with room for both to grow.
MAIL_TEXT_LOCALE_MAX: Final = 8
MAIL_TEXT_KEY_MAX: Final = 64


class MailTextOverride(Base):
    """The library's own wording for one `mail_text` key in one language (ticket 920).

    Keyed per language and kept whichever language is in force, so a switch of
    the default language leaves the other language's rows dormant rather than
    lost (owner, Q283). No CHECK on either key column: a row for a key or a
    language this build lacks is restored and listed, and `mail_text.voice`
    never sends it. `text` meets `mail_text.refusal` at save and again at every
    load, so a row a release or an archive made unusable is skipped, not sent.

    `shipped` is the shipped text when the row was saved, so the screen can say
    the release changed the sentence under the library's wording. `updated_at`
    is naive UTC; who saved it is kept because a security mail's wording is
    worth knowing the author of.
    """

    __tablename__ = "mail_text_overrides"

    locale: Mapped[str] = mapped_column(String(MAIL_TEXT_LOCALE_MAX), primary_key=True)
    key: Mapped[str] = mapped_column(String(MAIL_TEXT_KEY_MAX), primary_key=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    shipped: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL", name="fk_mail_text_overrides_updated_by_user_id"),
        nullable=True,
    )


class PasswordResetRequest(Base):
    """A member asking to be let back in, and what an admin did about it.

    **A table rather than columns on `users`, unlike the verification code
    beside it, and the difference is that this one has a queue and an
    approver.** An admin reads the pending set as a list, a second person's name
    is on the row, and the row outlives the reset because it is the record the
    member is shown. A verification code has none of those: one per account, no
    reader but its own owner, gone when it is used.

    **Only `accounts.request_password_reset` inserts one, and that function is
    reached from one unauthenticated route.** That is the whole of the asymmetry
    the design rests on: an admin may approve a request, and there is no path by
    which an admin makes one. `tests/test_accounts.py::TestOnlyAMemberStartsAReset`
    is the enforcement, and the residual is stated rather than hidden in
    `docs/decisions.md`: the route takes a username, so an admin can post one.
    What stops that being silent is that the row is kept and the member's
    sessions end.

    Rows are kept after redemption. A dismissal deletes instead, because a
    request an admin declined is not an assertion about anybody and the log line
    is the record of it.
    """

    __tablename__ = "password_reset_requests"
    __table_args__ = (
        # Approval is three columns and they move together.
        #
        # **`code_hash` is deliberately not one of them**: redeeming clears the
        # hash and keeps the approval, so an approved row with no code is the ordinary
        # spent state rather than an error. What the pairing has to say about the
        # code is the other direction, and that is the constraint below.
        CheckConstraint(
            "(code_expires_at IS NULL AND approved_by_user_id IS NULL "
            "AND approved_at IS NULL) "
            "OR (code_expires_at IS NOT NULL AND approved_by_user_id IS NOT NULL "
            "AND approved_at IS NOT NULL)",
            name="ck_password_reset_requests_approval",
        ),
        # A code exists only on a row somebody approved. This is the half that
        # matters: a code nobody granted would be a way in with no approver on
        # it, which is the thing the whole flow is built to prevent.
        CheckConstraint(
            "code_hash IS NULL OR approved_at IS NOT NULL",
            name="ck_password_reset_requests_code",
        ),
        # A request cannot be redeemed without having been approved.
        CheckConstraint(
            "completed_at IS NULL OR approved_at IS NOT NULL",
            name="ck_password_reset_requests_completion",
        ),
        # One live request per account, enforced by the database rather than by
        # the handler that checks first. A partial index, because the completed
        # rows are the history and there may be many of them per account.
        Index(
            "uq_password_reset_requests_live",
            "user_id",
            unique=True,
            sqlite_where=text("completed_at IS NULL"),
            postgresql_where=text("completed_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    #: When an unapproved request stops occupying the admin's queue.
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    #: bcrypt of the code the admin reads out. Never served, at any point: the
    #: plaintext exists once, in the approval response.
    code_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    code_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    approved_by_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    #: Set when the member redeemed the code. Null while the request is live,
    #: which is what the partial unique index above is keyed on.
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


#: The widest name an admin may give a station. Applied by `schemas.station`;
#: the column is the same width so the two cannot drift apart unnoticed.
STATION_LABEL_MAX: Final = 60

#: The longest browser brand and version a device may report of itself.
REPORTED_BROWSER_MAX: Final = 80

#: Longer than any built in label stock's name (`labels.STOCKS`): the bound on
#: a stock's name wherever one is stored, a declared printer's included.
STOCK_NAME_MAX: Final = 80


class Station(Base):
    """A device joined to this deployment as a scanning station, and its enrolment.

    **One row from the moment an admin shows the code to the moment the station
    is revoked.** Pending, it holds the hash of the one time secret the code
    carries and when that secret expires; redeemed, the secret is gone and
    `enrolled_at` is set; revoked, `revoked_at` is. `stations.py` is the only
    writer apart from the member's delete, which cascades, a restore and
    `last_seen_at`, which `auth` stamps; and
    `auth.get_current_user` reads the row on every request a station makes,
    which is what makes revocation immediate rather than at expiry.

    **It acts as a Member, never as a thing** (ticket 33, *Whether a device is a
    Member or a thing*). `user_id` is the person the admin enrolled it for, so a
    Book scanned on it names that person in `added_by_user_id` and provenance
    survives. A shared device account would make that column name a phone.

    **`epoch` is the token epoch the secret was minted under**, and redemption
    refuses a row whose epoch is not the current one. An archive taken while a
    code was showing would otherwise carry a live secret hash through a
    restore. Enrolled rows keep it, which is how the admin's list tells a
    station a restore ended from one still working.

    **`kind` says which device it is** (`enums.StationKind`): a station acting
    as its member, or a Lectern, the catalogue terminal for visitors (ticket
    825), which acts as nobody. A Lectern's `user_id` is the admin who joined
    it, because the column is NOT NULL and the cascade on that admin's delete
    is the sane end for it; its token never acts as that admin.

    **`expires_at` is when an enrolled device's pass ends**, written at
    redemption and read on every request, so a lapse waits on no token's own
    expiry. Null exactly while the row is pending.
    """

    __tablename__ = "stations"
    __table_args__ = (
        # A secret and its expiry are set and cleared together.
        CheckConstraint(
            "(secret_hash IS NULL AND secret_expires_at IS NULL) "
            "OR (secret_hash IS NOT NULL AND secret_expires_at IS NOT NULL)",
            name="ck_stations_secret",
        ),
        # A redeemed code keeps no secret, so a second redemption has nothing
        # to match.
        CheckConstraint("enrolled_at IS NULL OR secret_hash IS NULL", name="ck_stations_enrolment"),
        CheckConstraint(_enum_check("kind", StationKind), name="ck_stations_kind"),
        # An enrolled device has a pass that ends; a pending code has none yet.
        CheckConstraint(
            "(enrolled_at IS NULL AND expires_at IS NULL) "
            "OR (enrolled_at IS NOT NULL AND expires_at IS NOT NULL)",
            name="ck_stations_pass",
        ),
        Index("uq_stations_secret_hash", "secret_hash", unique=True),
        # A token names a station by id, and `_live_device` accepts any live
        # row with that id and member. On SQLite a reissued id lets a deleted
        # volunteer's phone come back as the next station enrolled for a
        # member whose id was reissued too. Postgres never reissues a sequence.
        # Measured: the suite's tables are the migration's, so removing the
        # revision's flag reds `test_a_deleted_stations_id_is_never_handed_out_again`
        # and removing this one leaves it green. This one carries `create_all`
        # from nothing, held by `TestAStationBuiltFromTheModel` in `test_models.py`.
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    #: The member the station acts as. Deleted with them.
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    label: Mapped[str] = mapped_column(String(STATION_LABEL_MAX), nullable=False)
    #: The admin who showed the code. Kept as a record, so it outlives them.
    enrolled_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    epoch: Mapped[str] = mapped_column(String(32), nullable=False)
    #: SHA-256 of the secret, hex. Not bcrypt, unlike the reset code: this
    #: secret is 256 random bits, so a fast hash loses nothing, and the lookup
    #: by hash is what lets redemption find the row without a username.
    secret_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    secret_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    enrolled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    kind: Mapped[str] = mapped_column(String(8), nullable=False, server_default=StationKind.STATION.value)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    #: When the device last made a request its token was accepted on. Written
    #: by `auth` at most once a minute (`auth.SEEN_EVERY`), so a burst of scans
    #: is not a write per scan. What the admin's list calls online.
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    #: What the device last reported of itself (`stations.report`), each
    #: bounded by `schemas.station.StationReport`. Evidence, never detection:
    #: the browser's own brand and version, how many cameras it lists, and when
    #: it last read keyboard wedge input, which a scanner and a fast typist
    #: both produce. All null until the first report.
    reported_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reported_browser: Mapped[str | None] = mapped_column(String(REPORTED_BROWSER_MAX), nullable=True)
    reported_cameras: Mapped[int | None] = mapped_column(Integer, nullable=True)
    wedge_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    #: The USB printers its browser was granted through WebUSB, as
    #: `schemas.station.UsbPrinter` JSON, each report replacing the last; null
    #: where the browser offers no WebUSB. One reported fact, shown and never
    #: queried, so a list in one column rather than a table (ticket 825, Q121).
    reported_usb_printers: Mapped[str | None] = mapped_column(Text, nullable=True)


#: The widest name an admin may give a printer, as a station's own name.
PRINTER_NAME_MAX: Final = STATION_LABEL_MAX


class Printer(Base):
    """A printer an admin declared on a station, and what it is loaded with.

    **Declared, because no browser can list printers** (ticket 825, Q121): a
    station's printer is "the default printer of the browser on that station",
    the only one a browser's own print reaches, and the admin says what it is
    called and what is in its tray. Roles are held by printers rather than by
    devices, so one station may carry several.

    **Loaded with exactly one thing**: a plain paper size or a label stock,
    named as `labels.STOCKS` or the library's own stocks name it, which the
    declaring route checks. A stock the library later deletes leaves the name
    standing; the print queue refuses a printer whose stock does not match its
    role's layout, so a dangling name prints nothing.

    Deleted with its station's row. `stations.py` is the only writer apart
    from that cascade and a restore.
    """

    __tablename__ = "printers"
    __table_args__ = (
        CheckConstraint(
            "(paper IS NULL) <> (stock IS NULL)",
            name="ck_printers_loaded",
        ),
        CheckConstraint(_enum_check("paper", PaperSize, nullable=True), name="ck_printers_paper"),
        UniqueConstraint("station_id", "name", name="uq_printers_station_name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    station_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(PRINTER_NAME_MAX), nullable=False)
    #: A `PaperSize`, or null when the printer holds a label stock.
    paper: Mapped[str | None] = mapped_column(String(8), nullable=True)
    #: A label stock's name, or null when the printer holds plain paper.
    stock: Mapped[str | None] = mapped_column(String(STOCK_NAME_MAX), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class PrintRoleLayout(Base):
    """What a print role is printed on: a plain paper size or a label stock.

    **One layout per role, and every holder is loaded with it.** A holder
    whose printer carries another paper or stock is refused when it is
    assigned and passed over when it claims (`printing.refusal`), so a
    stock the library deleted or a layout changed under a holder prints
    nothing rather than a sheet of labels walking off their die cuts. A pickup
    slip is laid out on paper; labels and cards on a stock.

    **A slip's row also names its format and layout** (Q115, Q116), and its
    paper is the format's, written together by `printing.set_layout`; every
    other role's has neither. `automatic` is the role's switch (Q110): on,
    every pickup filed queues its slip.

    No row until an admin sets one, and a role with no row takes no holder.
    `printing.py` is the only writer apart from a restore.
    """

    __tablename__ = "print_role_layouts"
    __table_args__ = (
        CheckConstraint(_enum_check("role", PrintRole), name="ck_print_role_layouts_role"),
        CheckConstraint("(paper IS NULL) <> (stock IS NULL)", name="ck_print_role_layouts_loaded"),
        CheckConstraint(_enum_check("paper", PaperSize, nullable=True), name="ck_print_role_layouts_paper"),
        CheckConstraint(
            _enum_check("slip_format", SlipFormat, nullable=True), name="ck_print_role_layouts_slip_format"
        ),
        CheckConstraint(
            _enum_check("slip_layout", SlipLayout, nullable=True), name="ck_print_role_layouts_slip_layout"
        ),
        # A format and a layout together, and on paper alone.
        CheckConstraint(
            "(slip_format IS NULL) = (slip_layout IS NULL) AND (slip_format IS NULL OR paper IS NOT NULL)",
            name="ck_print_role_layouts_slip",
        ),
    )

    role: Mapped[str] = mapped_column(String(16), primary_key=True)
    paper: Mapped[str | None] = mapped_column(String(8), nullable=True)
    stock: Mapped[str | None] = mapped_column(String(STOCK_NAME_MAX), nullable=True)
    slip_format: Mapped[str | None] = mapped_column(String(16), nullable=True)
    slip_layout: Mapped[str | None] = mapped_column(String(16), nullable=True)
    automatic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")


class RoleHolder(Base):
    """A printer holding a print role (Q122): one of several, and the first to claim prints.

    Deleted with its printer, and with its role's layout. `printing.py` is the
    only writer apart from those cascades and a restore.
    """

    __tablename__ = "role_holders"
    __table_args__ = (UniqueConstraint("role", "printer_id", name="uq_role_holders_role_printer"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    role: Mapped[str] = mapped_column(
        String(16), ForeignKey("print_role_layouts.role", ondelete="CASCADE"), nullable=False
    )
    printer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("printers.id", ondelete="CASCADE"), nullable=False, index=True
    )


class PrintJob(Base):
    """One job of one role: ids to print, claimed by a holder or printed by hand.

    **Ids, never a document** (ticket 825, second design section 3): what a job
    prints is read from the rows it names when it prints, so a pickup cancelled
    before printing drops out, and no file of names lies anywhere. A job is deleted
    `printing.KEPT_AFTER_SENT` after it was sent (Q129), so a reprint stays
    possible for a week and nothing becomes a history of who wanted which book.

    **A claim is a lease**: `claimed_by_printer_id` and `lease_until` are set
    together by one conditional update, and a claim past its lease reads as
    due, so another holder takes the job (Q123). A printer removed mid claim
    leaves the lease to run out. `printing.py` is the only writer apart from
    the cascades and a restore.
    """

    __tablename__ = "print_jobs"
    __table_args__ = (
        CheckConstraint(_enum_check("role", PrintRole), name="ck_print_jobs_role"),
        CheckConstraint(_enum_check("state", PrintJobState), name="ck_print_jobs_state"),
        CheckConstraint("state <> 'claimed' OR lease_until IS NOT NULL", name="ck_print_jobs_lease"),
        CheckConstraint("(state = 'sent') = (sent_at IS NOT NULL)", name="ck_print_jobs_sent"),
        Index("ix_print_jobs_role_state", "role", "state"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    state: Mapped[str] = mapped_column(String(8), nullable=False, server_default=PrintJobState.DUE.value)
    queued_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    claimed_by_printer_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("printers.id", ondelete="SET NULL"), nullable=True, index=True
    )
    lease_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


#: An item names exactly one thing to print. Frozen in the revision that installs it.
PRINT_JOB_ITEM_ONE_SUBJECT_SQL: Final = (
    "(CASE WHEN pickup_id IS NULL THEN 0 ELSE 1 END "
    "+ CASE WHEN book_id IS NULL THEN 0 ELSE 1 END "
    "+ CASE WHEN patron_id IS NULL THEN 0 ELSE 1 END) = 1"
)


class PrintJobItem(Base):
    """One thing a job prints: a pickup's slip, a copy's label or a patron's card.

    **Exactly one of the three**, and each is deleted with what it names, so
    a patron erased or a copy deleted leaves no item behind
    (`patrons.erase` deletes a patron's items itself, `patron_data`). A closed
    pickup's row is kept by `pickups`, so its item stays here and
    `printing` reads it as gone.
    """

    __tablename__ = "print_job_items"
    __table_args__ = (CheckConstraint(PRINT_JOB_ITEM_ONE_SUBJECT_SQL, name="ck_print_job_items_one_subject"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("print_jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    pickup_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("pickups.id", ondelete="CASCADE"), nullable=True, index=True
    )
    book_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("books.id", ondelete="CASCADE"), nullable=True, index=True
    )
    patron_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("patrons.id", ondelete="CASCADE"), nullable=True, index=True
    )


#: The longest source address a device's ask records. An IPv6 address is 45.
DEVICE_ASK_ADDRESS_MAX: Final = 64


class DeviceAsk(Base):
    """A device asking to be joined, waiting for an admin to type its code.

    **Pending only.** The row lives from the ask to its expiry or its approval:
    approving writes a pending `stations` row whose secret hash is this row's
    `poll_hash` and deletes this one, so the device then redeems through the
    same path a shown code does. `stations.py` is the only writer apart from a
    restore.

    **Two secrets, never one.** `code_hash` is the short code the device shows
    and the admin types; it approves and redeems nothing on its own. `poll_hash`
    is the 256 bit secret the device keeps in memory; it is what becomes a
    station's secret, so a person reading the code off the screen cannot spend
    the approval. Both are SHA-256: the code lives ten minutes and only an
    admin's typing reaches it, behind a limit on wrong tries.

    `kind` is what the device asked to be, a proposal the admin may overrule;
    `address` is where it asked from, shown to the admin as the one thing an
    attacker's ask cannot choose freely; behind a reverse proxy it is the
    proxy's for every ask, and tells the admin nothing. `epoch` is the token
    epoch it was made under, refused once a restore moves it, for
    `Station.epoch`'s reason.
    """

    __tablename__ = "device_asks"
    __table_args__ = (
        CheckConstraint(_enum_check("kind", StationKind), name="ck_device_asks_kind"),
        Index("uq_device_asks_code_hash", "code_hash", unique=True),
        Index("uq_device_asks_poll_hash", "poll_hash", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    poll_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    label: Mapped[str] = mapped_column(String(STATION_LABEL_MAX), nullable=False)
    address: Mapped[str] = mapped_column(String(DEVICE_ASK_ADDRESS_MAX), nullable=False)
    epoch: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


#: The longest name an admin gives a validation caller.
VALIDATION_CALLER_NAME_MAX: Final = 60


class ValidationCaller(Base):
    """An EZproxy server allowed to ask the patron validation door whether a patron is valid.

    One row per caller an admin named (owner, Q206), so each holds its own
    secret and one is withdrawn without the others.
    **The secret is kept as a SHA-256, never sealed**: the door only compares, and
    the secret is 256 random bits made here, so a digest needs no key and no
    bcrypt, as `Station.secret_hash` does. The plaintext exists in the answer to
    the admin who made it and nowhere else. `last_asked_at` is when the caller
    last reached the door with its secret, so an admin can see one go quiet.
    `patron_access.py` is the only writer apart from a restore.
    """

    __tablename__ = "validation_callers"
    __table_args__ = (
        Index("uq_validation_callers_name", "name", unique=True),
        Index("uq_validation_callers_secret_hash", "secret_hash", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(VALIDATION_CALLER_NAME_MAX), nullable=False)
    secret_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    last_asked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


#: The longest code a stocktake sighting stores: the desk's `SCAN_MAX`, which is
#: an ISBN with hyphens and the wedge's noise. Here because models import no schema.
STOCKTAKE_CODE_MAX: Final = 64
#: The longest `client_id` a device names a sighting by. A UUID is 36.
STOCKTAKE_CLIENT_ID_MAX: Final = 64


class Stocktake(Base):
    """One walk of one shelf location, or of one collection, by the member who started it.

    **Its starter's alone**: only they read it or append to it, because what it
    expected is computed under their Shelf. `at_station` says a joined station
    started it, and such a stocktake reads the shelf without the member's private
    copies, as the desk does at a station (owner, Q10 of ticket 26).

    Open, its report is derived on read from the sightings and the catalogue as
    it stands. **Closing freezes the report into `frozen_result`** (owner, Q4 of
    ticket 26) and deletes the sightings, so "this shelf was checked on this date
    and these were missing" stays true however the books move afterwards.
    `stocktaking.py` holds the rules; `routers/stocktakes.py` is the only writer
    apart from the member's delete, which cascades, and a restore.

    **A walk names its location or its collection, never both** (ticket 824
    phase 4, owner Q257). Deleting the collection nulls `collection_id` and
    keeps the row, so a frozen report outlives the shelf it checked: a row
    naming neither is a walk of a collection since deleted.
    """

    __tablename__ = "stocktakes"
    __table_args__ = (
        # Closed and frozen are one fact: a closed stocktake with no result
        # would read as open, and an open one with a result would read stale.
        CheckConstraint(
            "(closed_at IS NULL AND frozen_result IS NULL) "
            "OR (closed_at IS NOT NULL AND frozen_result IS NOT NULL)",
            name="ck_stocktakes_frozen_when_closed",
        ),
        CheckConstraint("location IS NULL OR collection_id IS NULL", name="ck_stocktakes_one_shelf"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_by_user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: Compared by equality with `Book.location`, as `BookFilters.location` is.
    #: Null on a walk of a collection.
    location: Mapped[str | None] = mapped_column(String(LOCATION_MAX), nullable=True)
    #: The collection walked, compared with `Book.collection_id`. Whether its
    #: reader may be told its name is `shelving.Shelving`'s, asked on each read.
    collection_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("collections.id", ondelete="SET NULL", name="fk_stocktakes_collection_id"),
        nullable=True,
    )
    at_station: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    #: The report at close, as `schemas.stocktake.StocktakeFrozen` JSON. Rows outlive
    #: every release, so a field added to that model takes a default.
    frozen_result: Mapped[str | None] = mapped_column(Text, nullable=True)


class StocktakeSighting(Base):
    """One scan during an open stocktake: the code, never a book id.

    **The code rather than the copy**, so a merge, a purge or a restore needs no
    policy here and `folding.py` is untouched: the copies a code names are
    resolved on read. A search tick is stored the same way, as the accession
    number of the copy chosen, minted at the tick when the copy had none
    (owner, Q98 of ticket 830), so the copy scans on the next walk. `client_id`
    is the device's own name for the scan, unique within a stocktake, so a
    batch pushed twice adds nothing the second time.
    """

    __tablename__ = "stocktake_sightings"
    __table_args__ = (Index("uq_stocktake_sightings_client", "stocktake_id", "client_id", unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    stocktake_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("stocktakes.id", ondelete="CASCADE"), nullable=False
    )
    #: As scanned, with the wedge's noise dropped from either end.
    code: Mapped[str] = mapped_column(String(STOCKTAKE_CODE_MAX), nullable=False)
    client_id: Mapped[str] = mapped_column(String(STOCKTAKE_CLIENT_ID_MAX), nullable=False)
    #: When the device read it, which orders a batch pushed late among the rest.
    seen_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    #: The walker chose the copy from a search rather than scanning its code,
    #: so the report says "found by search" (`StocktakeMatch.SEARCH`).
    by_search: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")


def app_holds_the_password(user: User | None) -> TypeGuard[User]:
    """Whether a password this app stores is what signs this account in.

    The question both account recovery flows have to ask before they promise
    anything. A directory backed row has no local credential, so a reset would
    set a password nothing checks and a verification would be an assertion about
    somebody else's authentication.

    **Stated as an exclusion, not an inclusion.** `users.auth_source` carries no
    `CheckConstraint`, which `auth_backends.directory_owns_email` says and relies
    on, so a restored or hand edited row can hold any string. Asking "is it
    local" would answer False for such a row and let it past a gate that fails
    open; asking "is it neither directory" answers True and fails closed. That is
    the opposite stance from `MemberEmailOut.from_directory`, which names the
    directories so an unknown row stays editable, and the two differ because
    being wrong costs a member a text field there and a bypassed account policy
    here.

    A missing hash is not part of the rule. An account being recovered is exactly
    one whose hash is about to be replaced, and a local row that never had one
    (a shadow row from before a deployment moved to local auth) is still this
    app's to hold a password for.
    """
    return user is not None and user.auth_source not in (
        AuthMode.LDAP.value,
        AuthMode.PROXY.value,
    )


def is_switch_target(user: User | None) -> TypeGuard[User]:
    """Whether an admin may exchange a password for a session on this account.

    Four conditions, and all four have to hold, though the first implies the
    other three for every row this app creates. They are checked anyway because
    the cost of being wrong here is one member reading another's private
    books, and a hand-edited row is not a hypothesis worth being relaxed about.

    `is_admin` is in the list for a sharper reason than symmetry. Under proxy
    auth a token that names a switch target overrides the portal's own header,
    so a flagged row that is also an admin would turn a password an admin typed
    once into a seven day admin session that never passes the portal again.
    Nothing writes that row today: `create_test_account` forces the flag off,
    and `upsert_directory_user` renames a flagged row aside rather than
    applying an admin group to it. This is what keeps that true if either ever
    changes.

    **A directory-backed account is never a target, in any mode.** An admin who
    could mint a session for an LDAP or proxy member would be able to read that
    member's private books, and per-book privacy is the single promise the data
    model makes. The password check is not what stops that: the admin knows a
    test account's password because the admin set it, and a directory account
    has no local password to check at all.

    Used twice, which is why it is a function. `routers/auth.py` decides what
    may be switched to, and `auth.py` decides which tokens may override a proxy
    header, and those are the same question: under proxy auth, the only session
    this app issues itself is a switch into a test account.

    `TypeGuard` rather than `bool` so a caller that has asked the question does
    not have to assert the answer to satisfy the type checker, and deliberately
    not `TypeIs`: that one promises the predicate is true *iff* the value is a
    `User`, which is false here for every ordinary member. It would narrow the
    negative branch to `None`, so anybody who later needs to tell "no such row"
    from "exists and is not a test account" would get a bogus error out of a
    tree that passes today. This narrows the branch both callers use and says
    nothing about the other one.
    """
    return (
        user is not None
        and user.is_test_account
        and not user.is_admin
        and user.auth_source == AuthMode.LOCAL.value
        and bool(user.password_hash)
    )


def switch_targets() -> ColumnElement[bool]:
    """The same rule as a query predicate, for asking the database.

    Two spellings of one rule, which is a thing that drifts, so they are kept
    adjacent and `tests/test_models.py` asserts they select the same rows.
    Neither can be the only one: a row already loaded is a Python question,
    while "which rows are these" is a SQL question, and answering the second by
    loading every account and filtering in Python is the shortcut that is fine
    until a library has more than a handful of them.

    `routers/users.py` needs it so the list it offers as switch targets holds
    only accounts that are. `upsert_directory_user` deliberately does **not**:
    see the comment there.
    """
    return and_(
        User.is_test_account.is_(True),
        User.is_admin.is_(False),
        User.auth_source == AuthMode.LOCAL.value,
        # Both halves, because `is_switch_target` reads the hash for its
        # truthiness and an empty string is not NULL. That is the one shape
        # where the two spellings can disagree, and disagreeing here puts a
        # Switch button in front of an admin that `/auth/switch` answers 404
        # to. Nothing writes an empty hash; the equivalence test holds it.
        User.password_hash.is_not(None),
        User.password_hash != "",
    )


def visible_to(user_id: int) -> ColumnElement[bool]:
    """Filter predicate for the books a given account is allowed to see.

    A book is visible when it is **on the shelf** and either public or added by
    this account. Every listing, search, export and statistic must apply this
    or it leaks other people's private books, so it lives here rather than
    being retyped at each call site.

    The trashed check rides along here deliberately. Soft deletion needs the
    same universal reach that privacy does, and every book query in this app
    already calls this function, which is the only reason a delete does not
    have to be chased through twenty call sites. Adding a second rule that
    every query must remember would be the thing that eventually gets
    forgotten. The trash view opts out by using `in_trash_for()` instead.

    **And not filed in a restricted collection, unless this account is an
    admin** (`_on_a_shelf_it_may_see`). Two arms, both must pass, and neither
    reads the other: an admin's own private copy on a restricted shelf is still
    that admin's alone.

    Note the `.is_(False)` rather than `not Book.is_private`: the latter would
    evaluate the Column's Python truthiness and collapse to a constant, quietly
    matching every row.
    """
    return and_(
        Book.deleted_at.is_(None),
        or_(Book.is_private.is_(False), Book.added_by_user_id == user_id),
        _on_a_shelf_it_may_see(user_id),
    )


def outside_restricted(book: type[Book] | AliasedClass[Book] = Book) -> ColumnElement[bool]:
    """Whether a Book is filed nowhere, or in a collection that is not restricted.

    **The restricted arm with no admin in it**: the public shelf's
    (`shelf._public_criteria`), and the digest's partition
    (`notifications.count_private_overdue`). `NOT IN` over a subquery of a NOT
    NULL key, so no null in the list turns the test unknown.
    """
    restricted = select(Collection.id).where(Collection.access == CollectionAccess.RESTRICTED.value)
    return or_(book.collection_id.is_(None), book.collection_id.not_in(restricted))


def _on_a_shelf_it_may_see(user_id: int) -> ColumnElement[bool]:
    """`outside_restricted`, or this account is an admin.

    **The admin test is a subquery on `users`, read in the same statement**, so
    a demotion ends sight on the next query, as `auth._live_user` ends every
    other admin power, and no caller passes a flag it could get wrong. The
    interface stays `visible_to(user_id)`, so no caller of `Shelf.seen_by`
    changes. **The admin test first**: it is read once per statement, so an
    admin's row skips the shelf test. `outside_restricted` stays a `NOT IN`:
    a correlated `NOT EXISTS` measured slower for a member on both engines.
    """
    is_admin = exists().where(User.id == user_id, User.is_admin.is_(True))
    return or_(is_admin, outside_restricted())


def in_trash_for(user_id: int) -> ColumnElement[bool]:
    """The mirror image of `visible_to`: the deleted books this account may see.

    **This account's own trashed books and every account's trashed public
    ones.** That is `visible_to` with the `deleted_at` arm turned over and
    nothing else changed, and it is the set a trash listing is served for.

    **It is not an ownership test, and reading it as one is how a widening
    gets proposed.** Nothing below tests who deleted the row: there is no
    `deleted_by` column, and the only account this predicate names is the one
    being asked. This docstring said "has trashed away" until 2026-09-30, and
    four sentences downstream had copied that, `Shelf.trashed_by` among them.

    Deliberately a separate function rather than a flag on `visible_to`. A
    predicate that sometimes means "on the shelf" and sometimes means "in the
    trash" depending on an argument is one a caller can get backwards, and
    getting it backwards here would show every deleted book in the library.

    The restricted arm rides along exactly as in `visible_to`.
    """
    return and_(
        Book.deleted_at.isnot(None),
        or_(Book.is_private.is_(False), Book.added_by_user_id == user_id),
        _on_a_shelf_it_may_see(user_id),
    )


def note_visible_to(user_id: int) -> ColumnElement[bool]:
    """Filter predicate for the notes a given account is allowed to read.

    A note is visible when it is shared, or when this account wrote it. **This
    is the second access control on content in this schema**, `books.is_private`
    being the first, and it is narrower rather than parallel: it decides who
    reads a note on a Book they can already see. A caller still has to have got
    past `book_for_read` to be asking.

    **It carries no admin arm, deliberately.** An admin may moderate what other
    Members read; a private note is read by nobody, so there is nothing to
    moderate, and somebody else's private note is 404 to an admin exactly as
    somebody else's private Book already is. `backup.py` stays the admin's
    unfiltered route and is admin-only for that reason.

    `.is_(False)` rather than `not Note.is_private`, for the reason
    `visible_to()` states: the latter collapses to a constant and matches
    every row.
    """
    return or_(Note.is_private.is_(False), Note.user_id == user_id)


def highlight_visible_to(user_id: int) -> ColumnElement[bool]:
    """Filter predicate for the highlights a given account is allowed to read.

    Shared, or written by this account: `note_visible_to()` with the flag the
    other way round, and the same two consequences. It decides who reads a
    highlight on a Book they can already see, so a caller has got past
    `book_for_read` first; and it carries **no admin arm**, for the reason that
    function gives.

    `.is_(True)` rather than a truthiness test, for the reason `visible_to()`
    states.
    """
    return or_(Highlight.is_shared.is_(True), Highlight.user_id == user_id)


#: How wide either index name on a catalogue target may be, in **bytes and in
#: characters alike**.
#:
#: **One number in two units, and that is a property of the charset rule beside
#: it rather than of the column.** `ck_catalogue_targets_indexes` confines both
#: columns to `[A-Za-z0-9._]` and refuses a NUL, so `GLOB` reads the whole value
#: and every character it admits is one byte. The bound is therefore written
#: once, on the bytes, which is the unit a lead byte cannot walk past: measured
#: on sqlite 3.46.1 and 3.50.4, one `x'C0'` and its continuation bytes are one
#: character and as many bytes as somebody writes.
#:
#: **That equality rests on the database's text encoding being UTF-8**, which is
#: SQLite's default and which nothing in `backend/` changes. Stated because it is
#: the premise that decides the multiplier rather than a detail: under
#: `PRAGMA encoding='UTF-16le'` a 64 character ASCII name measures 128 bytes and
#: this bound would refuse a legitimate value, measured. A byte budget of four
#: times the width has no such premise, and is the right form on any column whose
#: characters are not confined.
#:
#: **The number is the column's declared width**, so the bound and the
#: declaration say the same thing rather than two things. Measured over the
#: fourteen seeded rows, the widest index name is `bib.anywhere` at 12 characters.
TARGET_INDEX_MAX = 64

#: The widest address a catalogue target may hold, in characters.
#:
#: **`BASE_URL_MAX`'s number on purpose, and a separate constant on purpose**,
#: which is the arrangement `BOOK_IDENTIFIER_MAX` states at its own site: two
#: address columns in one schema answering the same question with two numbers is
#: a difference somebody would later have to explain. They are two constants
#: because that one is also a **route's** bound, imported by `schemas/opds.py`
#: so a long address is a 422 rather than a 500, and this column has no route:
#: `main.seed_catalogue_targets` is its only validating writer. The widest
#: seeded address is 61 characters.
TARGET_BASE_URL_MAX = 255

#: The widest name an admin may give a typed catalogue, in characters. Its
#: bytes are bounded at four times this, the characters being unconfined.
TARGET_LABEL_MAX = 80

#: The widest SRU version a catalogue target may name, in characters.
TARGET_SRU_VERSION_MAX = 8

#: The widest record schema a catalogue target may ask for, in characters. The
#: typed row's CHECK also bounds its bytes at this number, the charset being ASCII.
TARGET_RECORD_SCHEMA_MAX = 32

#: A typed catalogue's key as a `GLOB`: `added_` and eight lower hex digits.
#: `enums.ADDED_KEY` holds the same shape as a regular expression.
_TYPED_KEY_GLOB: Final = "added_" + "[0-9a-f]" * 8


class CatalogueTarget(Base):
    """One catalogue source as a row: its address, transport, indexes and bounds.

    **Two kinds of row, told apart by `is_seeded` and the key, with no kind
    column.** `ck_catalogue_targets_kind` couples the two, so no column can
    claim a kind its contents contradict.

    | Kind | `is_seeded` | Key | Address the runtime asks |
    |---|---|---|---|
    | Seeded | 1 | a `CatalogueSource` value | `targets.SEEDED`; this row is a copy |
    | Typed | 0 | `added_` plus eight lower hex, generated | this row's `base_url` |

    **A seeded row's address is still never read off this table.** `fetch.py`
    and `z3950.py` argue they need no host allowlist because a seeded or
    registry address is a module constant, and that argument holds for those
    rows only. A typed row's address is read here, so it is
    `fetch.Door.TYPED`, which resolves, classifies and pins it on every
    request and follows no redirect; the door is derived
    from the key's type in `targets.Target.door`, never from a column, so no
    row can claim the shipped door.

    A library's edit of a seeded source is not a row here:
    `CatalogueTargetFork` is an overlay holding only the edit, so a seed
    correction in a later release still reaches a forked source.
    """

    __tablename__ = "catalogue_targets"

    __table_args__ = (
        # `= 1` on a boolean is a type error where the column is a real
        # `boolean`, which it is on Postgres and is not on SQLite.
        CheckConstraint(
            DialectSQL(
                sqlite="requires_isbn_claim = 1 OR source = 'dnb'",
                postgresql="requires_isbn_claim OR source = 'dnb'",
            ),
            name="ck_catalogue_targets_isbn_claim",
        ),
        # **The ISBN-10 retry only where this module builds the query**, which
        # is `targets.Target._check_retry` for a restored row: a bespoke
        # adapter builds its own request, and a row answering no lookup has
        # nothing to retry.
        CheckConstraint(
            DialectSQL(
                sqlite="retries_as_isbn10 = 0 OR (answers_lookup = 1 AND transport <> 'bespoke')",
                postgresql="NOT retries_as_isbn10 OR (answers_lookup AND transport <> 'bespoke')",
            ),
            name="ck_catalogue_targets_isbn10_retry",
        ),
        # Every member, now every member has a door: `metadata._DOORS` refuses
        # at import to hold fewer, so a transport this admits is one a request
        # can go out of.
        CheckConstraint(_enum_check("transport", Transport), name="ck_catalogue_targets_transport"),
        # **The charset follows the transport**, as the address does below: a
        # Z39.50 row names one and no other row does, which is what
        # `targets.Target` refuses on both sides, so a restore cannot write a
        # row the dataclass would refuse.
        CheckConstraint(
            _enum_check("record_charset", RecordCharset, only_where="transport = 'z3950'"),
            name="ck_catalogue_targets_record_charset",
        ),
        # **A negative charset GLOB, and a NUL defeats one.** SQLite's `GLOB`
        # is a C string operation and stops at the first NUL, so this rule reads
        # the text up to one and never sees the rest. Measured on sqlite 3.46.1
        # and 3.50.4: `'bath.isbn or 1=1'` is refused, and
        # `'bath.isbn' || char(0) || ' or 1=1'` is stored, nine characters by
        # `length()` and seventeen bytes on disk. `instr(x, char(0)) = 0` closes
        # it, the clause `ck_catalogue_credentials_source` already carries.
        #
        # **Nothing reads these columns yet, which is why the arm is here now
        # rather than later.** The CQL is built from `targets.SEEDED`, so a
        # smuggled index reaches no query today. The change that makes a row
        # editable is the change that makes it reachable, and an arm added then
        # is an arm added after its writer. See this class's docstring.
        #
        # **`main.seed_catalogue_targets` is the only *validating* writer.**
        # This table is in `backup._TABLES`, so `backup.restore` deletes it and
        # re-inserts an archive's rows through Core with no validating arm, and
        # it never overwrites a row naming a source the roster does not carry.
        # That is the writer a CHECK exists for, and it is the same boundary
        # `ck_opds_servers_credential_key` below records moving once already.
        # **The Postgres arm carries no NUL clause and loses nothing**, because
        # `varchar` there cannot hold the byte, so the charset rule is total and
        # the ceiling exact without one. `b7d4e6f01a95` carries why the negation
        # is unanchored and why `COLLATE "C"` is on it.
        #
        # **The charset rule closed the smuggle and left the size**, which is a
        # different rule and was missing altogether: neither column carried a
        # bound of any kind, so a lead byte and its continuation bytes stored a
        # megabyte behind one counted character, `String(64)` refusing nothing
        # in SQLite. Measured on sqlite 3.46.1 and 3.50.4.
        #
        # **Bounded in bytes rather than in characters, once rather than
        # twice.** The charset rule and the NUL clause together make every
        # admitted character one byte, so the two units are the same number on
        # this column, and the byte one is the one that still binds if a later
        # hand weakens either. `TARGET_INDEX_MAX` carries that argument.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    "(isbn_index = '' OR isbn_index NOT GLOB '*[^A-Za-z0-9._]*') "
                    "AND instr(isbn_index, char(0)) = 0 "
                    f"AND length(CAST(isbn_index AS BLOB)) <= {TARGET_INDEX_MAX} "
                    "AND (title_index = '' OR title_index NOT GLOB '*[^A-Za-z0-9._]*') "
                    "AND instr(title_index, char(0)) = 0 "
                    f"AND length(CAST(title_index AS BLOB)) <= {TARGET_INDEX_MAX}"
                ),
                postgresql=(
                    "(isbn_index = '' OR (isbn_index COLLATE \"C\") !~ '[^A-Za-z0-9._]') "
                    f"AND octet_length(isbn_index) <= {TARGET_INDEX_MAX} "
                    "AND (title_index = '' OR (title_index COLLATE \"C\") !~ '[^A-Za-z0-9._]') "
                    f"AND octet_length(title_index) <= {TARGET_INDEX_MAX}"
                ),
            ),
            name="ck_catalogue_targets_indexes",
        ),
        # **The address, which carried no rule at all**, where
        # `ck_opds_servers_base_url` on the sibling column carries four. The
        # asymmetry was the defect: both columns hold an address a request is
        # later built from, both are written by `backup.restore` through Core
        # with no validating arm, and only one of them said so. The arms are
        # that constraint's, for the reasons stated there, and they are not
        # restated here.
        #
        # **What this refuses that nothing refused before**: a `file://` or a
        # `gopher://` address, an address of unbounded length, and a megabyte
        # parked behind one lead byte.
        #
        # **The scheme follows the transport**: a Z39.50 row's address is
        # `z3950://` and nothing else is, so a restore cannot point an SRU row
        # at a Z39.50 port or the other way round. `targets._Z3950_ADDRESS` is
        # the exact grammar; this is the half a Core insert cannot skip.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    "(CASE WHEN transport = 'z3950' THEN base_url GLOB 'z3950://?*' "
                    "ELSE (base_url GLOB 'http://?*' OR base_url GLOB 'https://?*') END) "
                    "AND instr(base_url, char(0)) = 0 "
                    f"AND length(base_url) <= {TARGET_BASE_URL_MAX} "
                    f"AND length(CAST(base_url AS BLOB)) <= {4 * TARGET_BASE_URL_MAX}"
                ),
                postgresql=(
                    "(CASE WHEN transport = 'z3950' THEN base_url ~ '^z3950://.' "
                    "ELSE (base_url ~ '^http://.' OR base_url ~ '^https://.') END) "
                    f"AND length(base_url) <= {TARGET_BASE_URL_MAX} "
                    f"AND octet_length(base_url) <= {4 * TARGET_BASE_URL_MAX}"
                ),
            ),
            name="ck_catalogue_targets_base_url",
        ),
        # **`typeof` has no Postgres arm and must keep its SQLite one.** The
        # column is a real `integer` there, so the type test is the `IN` list's
        # job; here affinity is a preference and this is the only arm refusing
        # `'7 @and @attr 1=4 x'` in a column declared INTEGER.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    "isbn_attribute IS NULL OR (typeof(isbn_attribute) = 'integer' AND isbn_attribute IN (7))"
                ),
                postgresql="isbn_attribute IS NULL OR isbn_attribute IN (7)",
            ),
            name="ck_catalogue_targets_use_attribute",
        ),
        # **The bound `targets.Target._check_timeout` refuses**, so a restore
        # cannot write a row the dataclass would refuse when one is read back.
        # The 10.0 is `targets.TIMEOUT_CEILING_SECONDS` as a literal, which
        # `test_targets.py` holds the two together on. NaN is refused on
        # Postgres because it compares above every number there; SQLite stores
        # it as NULL.
        CheckConstraint(
            "timeout_seconds IS NULL OR (timeout_seconds > 0 AND timeout_seconds <= 10.0)",
            name="ck_catalogue_targets_timeout",
        ),
        # **The kind, from the key and the flag together.** A restored row
        # keyed `dnb` with `is_seeded = 0` is refused, which closes the escape
        # `main.seed_catalogue_targets` names: such a row would otherwise keep
        # whatever an archive put in it, past every boot. A seeded row carries
        # no label, no date and is always enabled, its switch being the stored
        # plan's (Q218 gives a typed row this column instead).
        #
        # **The NUL clause is a top level conjunct** because `GLOB` stops at a
        # NUL, so without it `'added_0123abcd' || char(0) || 'x'` passes the
        # typed arm. The length and charset clauses beside it bound a seeded
        # key too, which the seeded arm's `NOT GLOB` alone does not: every
        # `CatalogueSource` value is lower ASCII, so its characters are its
        # bytes and the 32 is a byte ceiling, as on `ck_catalogue_credentials
        # _source`. `ELSE 0` refuses a stored boolean that is neither 0 nor 1,
        # which SQLite's affinity admits through Core.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    "instr(source, char(0)) = 0 AND length(source) BETWEEN 1 AND 32 "
                    "AND source NOT GLOB '*[^a-z0-9_-]*' AND CASE "
                    "WHEN is_seeded = 1 THEN source NOT GLOB 'added_*' "
                    "AND label IS NULL AND added_at IS NULL AND enabled = 1 "
                    f"WHEN is_seeded = 0 THEN source GLOB '{_TYPED_KEY_GLOB}' "
                    "AND label IS NOT NULL AND added_at IS NOT NULL "
                    "ELSE 0 END"
                ),
                postgresql=(
                    "length(source) BETWEEN 1 AND 32 AND (source COLLATE \"C\") !~ '[^a-z0-9_-]' AND CASE "
                    "WHEN is_seeded THEN (source COLLATE \"C\") !~ '^added_' "
                    "AND label IS NULL AND added_at IS NULL AND enabled "
                    "WHEN NOT is_seeded THEN (source COLLATE \"C\") ~ '^added_[0-9a-f]{8}$' "
                    "AND label IS NOT NULL AND added_at IS NOT NULL "
                    "ELSE false END"
                ),
            ),
            name="ck_catalogue_targets_kind",
        ),
        # **What a typed row may be, which is less than a seeded one**: an ISBN
        # lookup over SRU or Z39.50, with no waiver, no credential, no meter, no
        # search and no author identifiers, bounded in time and in records
        # (`z3950.MAX_RECORDS` is the 5). Everything here is what the add form
        # forces, held again for `backup.restore`, which writes through Core.
        #
        # **`transport <> 'bespoke'` rather than a list of the two**, and the
        # reader is not here at all: `tests/test_models.py::
        # TestNoConstraintSpellsAnEnumListOutByHand` refuses a quoted `IN` list
        # that is not a whole `_enum_check`, and neither column's typed set is
        # an enum. The reader is held at the write by `added.add` and at the
        # read by `metadata.resolve`, which refuses a reader no lookup decodes.
        #
        # **`record_schema` is confined to the index charset** because it
        # reaches an SRU query string, and the label carries a byte arm because
        # nothing confines its characters. Both NUL clauses are top level
        # conjuncts, for the reason the rule above gives; on a seeded row the
        # label is NULL, so its clause is NULL there and passes.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    "instr(record_schema, char(0)) = 0 AND instr(label, char(0)) = 0 AND CASE "
                    "WHEN is_seeded = 0 THEN transport <> 'bespoke' "
                    "AND answers_lookup = 1 AND answers_search = 0 AND metered = 0 "
                    "AND needs_key = 0 AND requires_isbn_claim = 1 "
                    "AND reads_author_identifiers = 0 AND timeout_seconds IS NOT NULL "
                    "AND lookup_records BETWEEN 1 AND 5 AND title_index = '' "
                    "AND title_query_shape IS NULL AND search_multiplier = 0 AND search_cap = 0 "
                    "AND record_schema NOT GLOB '*[^A-Za-z0-9._-]*' "
                    "AND length(CAST(record_schema AS BLOB)) <= 32 "
                    f"AND length(label) BETWEEN 1 AND {TARGET_LABEL_MAX} "
                    f"AND length(CAST(label AS BLOB)) <= {4 * TARGET_LABEL_MAX} "
                    "ELSE 1 END"
                ),
                postgresql=(
                    "CASE "
                    "WHEN NOT is_seeded THEN transport <> 'bespoke' "
                    "AND answers_lookup AND NOT answers_search AND NOT metered "
                    "AND NOT needs_key AND requires_isbn_claim "
                    "AND NOT reads_author_identifiers AND timeout_seconds IS NOT NULL "
                    "AND lookup_records BETWEEN 1 AND 5 AND title_index = '' "
                    "AND title_query_shape IS NULL AND search_multiplier = 0 AND search_cap = 0 "
                    "AND (record_schema COLLATE \"C\") !~ '[^A-Za-z0-9._-]' "
                    "AND octet_length(record_schema) <= 32 "
                    f"AND length(label) BETWEEN 1 AND {TARGET_LABEL_MAX} "
                    f"AND octet_length(label) <= {4 * TARGET_LABEL_MAX} "
                    "ELSE true END"
                ),
            ),
            name="ck_catalogue_targets_typed",
        ),
    )

    #: The row's identity and primary key: a `CatalogueSource` value on a
    #: seeded row, `added_` plus eight lower hex on a typed one. A typed key is
    #: in no `CatalogueSource`, so the seeder never touches a typed row.
    source: Mapped[str] = mapped_column(String(CATALOGUE_SOURCE_MAX), primary_key=True)
    #: Position in `sources.DEFAULT_ORDER` on a seeded row; on a typed row, the
    #: order typed rows are asked in, at the tail after the registry picks.
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    transport: Mapped[str] = mapped_column(String(16), nullable=False)
    base_url: Mapped[str] = mapped_column(String(TARGET_BASE_URL_MAX), nullable=False)
    reader: Mapped[str] = mapped_column(String(32), nullable=False)
    answers_lookup: Mapped[bool] = mapped_column(Boolean, nullable=False)
    answers_search: Mapped[bool] = mapped_column(Boolean, nullable=False)
    metered: Mapped[bool] = mapped_column(Boolean, nullable=False)
    needs_key: Mapped[bool] = mapped_column(Boolean, nullable=False)
    sru_version: Mapped[str] = mapped_column(String(TARGET_SRU_VERSION_MAX), nullable=False, default="")
    query_parameter: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    query_language: Mapped[str | None] = mapped_column(String(8), nullable=True)
    record_schema: Mapped[str] = mapped_column(String(TARGET_RECORD_SCHEMA_MAX), nullable=False, default="")
    #: A Z39.50 row's `enums.RecordCharset`, NULL on every other transport.
    record_charset: Mapped[str | None] = mapped_column(String(16), nullable=True)
    isbn_index: Mapped[str] = mapped_column(String(TARGET_INDEX_MAX), nullable=False, default="")
    isbn_attribute: Mapped[int | None] = mapped_column(Integer, nullable=True)
    title_index: Mapped[str] = mapped_column(String(TARGET_INDEX_MAX), nullable=False, default="")
    title_query_shape: Mapped[str | None] = mapped_column(String(32), nullable=True)
    lookup_records: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    retries_as_isbn10: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    search_multiplier: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    search_cap: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    refuses_component_parts: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    requires_isbn_claim: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    reads_author_identifiers: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: `targets.Target.timeout_seconds`, which says what reads it and why a
    #: Z39.50 row's seed carries an extra second.
    timeout_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    #: Whether this row is the application's (true) or an admin typed it
    #: (false). Never cleared on a seeded row: an edit of a seeded source is a
    #: `CatalogueTargetFork`, so `main.seed_catalogue_targets` keeps
    #: reconciling every seeded row against `targets.SEEDED`.
    is_seeded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    #: The name an admin gave a typed row; NULL on a seeded row.
    label: Mapped[str | None] = mapped_column(String(TARGET_LABEL_MAX), nullable=True)
    #: When an admin added a typed row; NULL on a seeded row.
    added_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    #: A typed row's switch (Q218: a restored one arrives off). Always true on
    #: a seeded row, whose switch is the stored plan's.
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")


class CatalogueTargetFork(Base):
    """A library's own edit of one seeded source, holding only what it changed.

    **An overlay rather than a copy, so it has no address column.** Address,
    transport, indexes and reader are not editable on a fork, so there is
    nowhere to put one, and a restore or a hand edit cannot give a fork an
    address. The overlay applies over the current `targets.SEEDED` row on every
    request, so a seed correction in a later release still reaches a forked
    source, and the fork rides the shipped door.

    **No CHECK on `source` membership, deliberately**: an archive from a release
    knowing a source this one does not must restore, and the read path ignores
    a key `CatalogueSource` does not hold.
    """

    __tablename__ = "catalogue_target_forks"

    __table_args__ = (
        # `ck_catalogue_targets_timeout`'s literal, so the two agree with
        # `targets.TIMEOUT_CEILING_SECONDS` through the test that holds that one.
        # NaN is refused on Postgres because it compares above every number
        # there; SQLite stores it as NULL, which the NOT NULL refuses.
        CheckConstraint(
            "timeout_seconds IS NULL OR (timeout_seconds > 0 AND timeout_seconds <= 10.0)",
            name="ck_catalogue_target_forks_timeout",
        ),
        # **The key's shape, not its membership** (see above): a `String(32)`
        # bounds nothing on SQLite, and a restore writes this through Core. The
        # charset is `ck_catalogue_credentials_source`'s, so the characters are
        # the bytes and the 32 is a byte ceiling.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    "length(source) BETWEEN 1 AND 32 AND instr(source, char(0)) = 0 "
                    "AND source NOT GLOB '*[^a-z0-9_-]*'"
                ),
                postgresql="length(source) BETWEEN 1 AND 32 AND (source COLLATE \"C\") !~ '[^a-z0-9_-]'",
            ),
            name="ck_catalogue_target_forks_source",
        ),
    )

    #: The seeded `CatalogueSource` value. One fork per source by construction.
    source: Mapped[str] = mapped_column(String(CATALOGUE_SOURCE_MAX), primary_key=True)
    #: NOT NULL because a fork with no change is not a fork. A later editable
    #: column arrives nullable, meaning the seed's value.
    timeout_seconds: Mapped[float] = mapped_column(Float, nullable=False)
    #: Display only; who forked is the roster log's.
    forked_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())


#: The widest snapshot one history row holds on either side, in bytes.
#:
#: A snapshot is a JSON object of one catalogue row's fields, so 8 KiB holds a
#: typed row with every address at `TARGET_BASE_URL_MAX` several times over.
#: `roster_log.record` refuses a wider one before it reaches the database.
ROSTER_SNAPSHOT_MAX_BYTES: Final = 8192


class CatalogueRosterEvent(Base):
    """One change to the library's catalogue configuration, append only.

    Owner, Q215: every source configuration change is recorded (forks, the list
    reset, the seeded plan's order and switches, registry picks and drops, typed
    rows, restores), so an institution can justify its configuration to
    somebody else. `roster_log.record` is the one writer and no route updates
    or deletes a row. **`backup.restore` is the exception**: it replaces the
    table with the archive's rows, as it does every table in `backup._TABLES`,
    so the history is only as trustworthy as the archive. A restore appends
    one `RESTORED` event as the record of that, written by the restore route
    once the archive is in.

    **No foreign key on `actor_user_id`**: a deleted account must not erase its
    history, and `backup.restore` must not refuse a row over the order tables
    are inserted in. `actor_name` is the name at the time, for the same reason.

    The column names avoid `at`, `before` and `after`, which are SQL keywords.
    """

    __tablename__ = "catalogue_roster_events"

    __table_args__ = (
        # **Bounded in bytes because a restore writes these through Core**, and
        # an archive is a file somebody was handed. JSON escapes a NUL, so a
        # raw one is never this application's, and refusing it keeps SQLite's
        # `length()` honest. Top level conjuncts with no `OR`, so a NULL side
        # passes (a CHECK fails only on false) and the other is still bound.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    "instr(before_json, char(0)) = 0 "
                    f"AND length(CAST(before_json AS BLOB)) <= {ROSTER_SNAPSHOT_MAX_BYTES} "
                    "AND instr(after_json, char(0)) = 0 "
                    f"AND length(CAST(after_json AS BLOB)) <= {ROSTER_SNAPSHOT_MAX_BYTES}"
                ),
                postgresql=(
                    f"octet_length(before_json) <= {ROSTER_SNAPSHOT_MAX_BYTES} "
                    f"AND octet_length(after_json) <= {ROSTER_SNAPSHOT_MAX_BYTES}"
                ),
            ),
            name="ck_catalogue_roster_events_snapshots",
        ),
        # **The two names the history panel renders**, bounded for the same
        # restore. `actor_name` is a username at the time, so it takes a
        # character arm and a byte arm, as `ck_custom_fields_name_bounds` does;
        # `subject` is a source key, a registry value or a typed key, all lower
        # ASCII, so its charset makes its 32 a byte ceiling. A NULL subject
        # passes, its clauses being NULL.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    "instr(actor_name, char(0)) = 0 "
                    f"AND length(actor_name) BETWEEN 1 AND {USERNAME_MAX} "
                    f"AND length(CAST(actor_name AS BLOB)) <= {4 * USERNAME_MAX} "
                    "AND instr(subject, char(0)) = 0 AND length(subject) BETWEEN 1 AND 32 "
                    "AND subject NOT GLOB '*[^a-z0-9_-]*'"
                ),
                postgresql=(
                    f"length(actor_name) BETWEEN 1 AND {USERNAME_MAX} "
                    f"AND octet_length(actor_name) <= {4 * USERNAME_MAX} "
                    "AND length(subject) BETWEEN 1 AND 32 AND (subject COLLATE \"C\") !~ '[^a-z0-9_-]'"
                ),
            ),
            name="ck_catalogue_roster_events_names",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    changed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    actor_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    actor_name: Mapped[str] = mapped_column(String(USERNAME_MAX), nullable=False)
    #: `DegradingEnum`, so an action a newer build recorded reads as None
    #: rather than failing the history panel. `enums.RosterAction` says why.
    #: **Nullable so the degrade has somewhere to land**: a NULL reads as the
    #: same None, and `roster_log.record` always writes a member.
    #: `tests/test_house_rules.py::TestEveryEnumColumnIsConstrainedOrExemptWithAReason`
    #: refuses a non nullable column behind the degrade.
    action: Mapped[RosterAction | None] = mapped_column(DegradingEnum(RosterAction, 20), nullable=True)
    #: A source key, a registry value or a typed key; NULL for a list action.
    subject: Mapped[str | None] = mapped_column(String(32), nullable=True)
    #: The row's fields before and after the change, as JSON; NULL where there
    #: was none.
    before_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    after_json: Mapped[str | None] = mapped_column(Text, nullable=True)


#: The widest sealed envelope this application can write, in bytes.
#:
#: **Derived from what the two writers can hand `credentials.seal`, not
#: chosen.** An envelope is `<version>.<generation>.<nonce>.<ciphertext>`, every
#: part base64url without padding, so it is ASCII and its bytes are its
#: characters. The widest is the catalogue route's: `SourceCredentialIn` bounds
#: the username at 320 characters and the password at 200, the pair is sealed as
#: `username:password` encoded UTF-8, and four bytes is UTF-8's widest
#: character, so the plaintext reaches 4*320 + 1 + 4*200 = 2,081 bytes. AES-GCM
#: adds a 16 byte tag, base64 of 2,097 bytes is 2,796 characters, and the three
#: separators, `v2` and the eight character generation tag and the sixteen
#: character nonce make 29 more. The OPDS route's 255 and 255 reach 2,772.
#:
#: **Measured rather than only computed**: 2,825 bytes through `credentials.put`'s
#: own call, against a real key, 2026-09-20.
#:
#: **Bounded in bytes rather than in characters** for the reason
#: `TARGET_INDEX_MAX` gives on its own column: an envelope's characters are its
#: bytes, and the byte count is the one a lead byte cannot walk past. This
#: column is `Text` and has no declared width to agree with.
#:
#: `tests/test_schema.py::TestTheBoundsThisRevisionPutOnBytes::test_the_ceiling
#: _is_what_the_two_routes_can_produce` recomputes the figure from the two
#: routes' own bounds, so widening either one fails there rather than at a 500 on
#: a deployment.
CATALOGUE_ENVELOPE_MAX_BYTES = 2825


class CatalogueCredential(Base):
    """A login at one catalogue's server, sealed, and never this deployment's own.

    **Not a settings row, and the distinction is the reason this table exists.**
    Every secret `settings` holds is the app's own: an API key it uses, a mail
    password for its own mailbox. This is an institution's account with a third
    party, held here on its behalf, so the failure mode is leaking somebody
    else's login rather than losing one of ours. Both are sealed with one key;
    `credentials.py` holds the three kinds side by side.

    **Two columns, and the second is the whole record.** The username is sealed
    with the password rather than stored beside it: it is half of a login, this
    table rides in every archive, and a masked username costs one decryption on
    a page an admin opens by hand. Nothing readable is left in the archive.

    **`source` is the target row's identity, not the `CatalogueSource` enum**,
    although every row is one today. Keying on the closed enum would let the
    storage shape decide which rows may carry a credential, which is the tangle
    #180 reversed an earlier decision to undo. A row added by a curated registry,
    or a typed host, gets a credential with no migration.

    **No foreign key into `catalogue_targets`, deliberately.** `backup.restore`
    deletes and reinserts whole tables through Core, so a constraint here would
    let one credential for a source a later release dropped fail an entire
    restore, over a row nobody can see. The write path validates the source
    against the roster instead, and the delete path deliberately does not, so an
    orphan can be removed rather than needing a database edit.

    The check constraints refuse anything that is not an envelope, and any
    source that is not a source: a hand edited archive putting a plaintext
    password in the first, or a path in the second, is rejected at the insert
    rather than sent to a catalogue or into a URL. See `backend/credentials.py`.

    **Neither contradicts the missing foreign key above, and the difference is
    which failures each rejects.** A foreign key would fail on legitimate
    drift, a source a later release dropped, which is a row this application
    wrote in good faith and whose archive it must not refuse. These reject only
    values it could never have written, because every source it stores came
    through a roster-validated write.

    **The evidence is the orphan**: an archive naming
    `a-catalogue-that-went-away` restores, and one naming `../../books/5?` does
    not. So the case the missing foreign key exists to permit still passes.

    This paragraph is here rather than in the migration because the mistake it
    guards against is adding `ForeignKey("catalogue_targets.source")`, and
    somebody is editing **this file** when they are tempted. `docs/decisions.md`
    carries the reasoning at length.
    """

    __tablename__ = "catalogue_credentials"

    __table_args__ = (
        # **Both versions, and the older one is admitted on purpose.** `v2` is
        # what this build writes and the only one `credentials.unseal` opens;
        # `v1` predates a credential being sealed over the address it may be
        # sent to. Refusing `v1` here would fail an entire restore of an archive
        # taken before that change, over logins whose only remedy is to be typed
        # again, which is the failure the missing foreign key above exists to
        # avoid. A `v1` row that lands is reported as needing re-entry rather
        # than opened. The shape check is not a parser: `credentials.unseal` is,
        # and `credentials.KNOWN_VERSIONS` is the set this restates in SQL
        # because this module cannot import that one.
        # `tests/test_credentials.py::TestTheEnvelopeRuleAndItsConstraintAgree`
        # walks the two together.
        # **The ceiling is a byte count, and that is what answers the NUL.**
        # Measured on sqlite 3.46.1 and 3.50.4, this constraint without its
        # third arm stored a valid shape followed by a NUL and 50,000
        # characters whole, 50,048 bytes, with `length()` reporting 47. A NUL
        # clause would not have closed that: the column had no ceiling for one
        # to make readable, and what this column may hold at all was
        # `credentials.unseal`'s question. `CATALOGUE_ENVELOPE_MAX_BYTES`
        # answers it from what the two writers can produce.
        #
        # **So no arm here carries a NUL clause, on either engine, and none
        # needs one.** `length(CAST(envelope AS BLOB))` counts the whole value
        # whatever is in it; the floor reads **shorter** past a NUL and is
        # therefore harder to satisfy rather than easier; and both `GLOB`
        # patterns end in `*`, which absorbs any suffix, so truncation can only
        # make them fail. That is three clauses and three reasons, and it is why
        # this constraint is the one exception to the two rules beside it.
        #
        # **The ceiling caps what a NUL can hide; it does not refuse one.** 47
        # characters of shape, a NUL, and 2,777 bytes behind it is stored, with
        # `length()` reporting 47, which is the accepted outcome rather than an
        # oversight: such a row is an unreadable credential and not a 500,
        # `credentials.unseal` reading the generation tag before it decodes
        # anything and catching `ValueError` after. Pinned by
        # `test_a_nul_carrying_envelope_under_the_ceiling_is_capped_not_refused`
        # so the paragraph above cannot be read as the stronger claim.
        # `tests/test_dialect.py::TestEveryNulArmDroppedOnACharacterColumn::
        # test_the_envelope_keeps_its_asymmetry` is what holds the exception.
        # **Each separator is escaped on the Postgres arm and that is the
        # whole of it.** `GLOB` and a POSIX regex share `*` and part on `.`, so
        # the naive `~ '^v1.*.*.*'` admits `v1XYZ`, with no separator in it at
        # all: measured on PostgreSQL 16.2.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    "(envelope GLOB 'v1.*.*.*' OR envelope GLOB 'v2.*.*.*') "
                    "AND length(envelope) >= 40 "
                    f"AND length(CAST(envelope AS BLOB)) <= {CATALOGUE_ENVELOPE_MAX_BYTES}"
                ),
                postgresql=(
                    r"(envelope ~ '^v1\..*\..*\.' OR envelope ~ '^v2\..*\..*\.') "
                    "AND length(envelope) >= 40 "
                    f"AND octet_length(envelope) <= {CATALOGUE_ENVELOPE_MAX_BYTES}"
                ),
            ),
            name="ck_catalogue_credentials_envelope",
        ),
        # **This column travels, which is why its values are closed.** The
        # settings screen is sent the source of any login it cannot open so
        # that somebody can remove it, and a client puts that value in a URL
        # path. There is no foreign key and `backup.restore` inserts through
        # Core, so an archive decides it. See `credentials.is_safe_source`.
        # `instr(... char(0))` is not decoration: SQLite's `length` and `GLOB`
        # both stop at the first NUL, so without it the constraint reads
        # `bne\0../../books/5?` as `bne` and admits it, where Python's
        # `fullmatch` refuses it. See `credentials.is_safe_source`.
        #
        # **`char(0)` looks like an empty string and is not**, which is worth
        # saying because checking it the obvious way suggests this guard is
        # broken. Measured: `length(char(0))` is 0, and
        # `length(cast(char(0) as blob))` is 1, so the value really is one NUL
        # byte and only `length` stops at it. `char(0) = ''` is false, and
        # `instr('bne', '')` is 1, so were it empty this clause would reject
        # every row rather than none. The asymmetry that caused the bug is what
        # makes `instr` the right instrument for it.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    "length(source) BETWEEN 1 AND 32 AND instr(source, char(0)) = 0 "
                    "AND source NOT GLOB '*[^a-z0-9_-]*'"
                ),
                postgresql=("length(source) BETWEEN 1 AND 32 AND (source COLLATE \"C\") !~ '[^a-z0-9_-]'"),
            ),
            name="ck_catalogue_credentials_source",
        ),
    )

    #: The `catalogue_targets.source` this credential is for.
    source: Mapped[str] = mapped_column(String(CATALOGUE_SOURCE_MAX), primary_key=True)
    #: `<version>.<generation>.<nonce>.<ciphertext>`, base64url without padding.
    #: The version is what this build can open rather than what it recognises;
    #: see `credentials.VERSION` and `credentials.KNOWN_VERSIONS`.
    envelope: Mapped[str] = mapped_column(Text, nullable=False)


#: The widest address an OPDS server row may hold, in characters.
#:
#: **One home, because the number is load bearing in three places**:
#: `ck_opds_servers_base_url` bounds characters by it and bytes by four times
#: it, `String()` below declares it, and `schemas.opds.OpdsServerIn` imports it
#: so the route refuses a longer address with a 422 rather than letting the
#: constraint answer 500. That last failure is the one `OpdsServerIn.name`'s own
#: docstring records having been measured through the route.
#:
#: A revision installs the literal rather than importing this, for the reason
#: every revision here gives.
BASE_URL_MAX = 255


#: The longest name an OPDS server row may hold, in characters.
#:
#: **One home, read by the three places and for the reasons `BASE_URL_MAX`
#: states**, on a different column: `ck_opds_servers_name`, the `String()`
#: below it, and `schemas.opds.OpdsServerIn`.
SERVER_NAME_MAX = 100


#: The prefix every OPDS server's credential key carries.
#:
#: **Not decoration: it is what keeps two key spaces from colliding in one
#: table.** `catalogue_credentials.source` holds a `CatalogueSource` value for a
#: roster row and this value for a household's server, and no member of that
#: enum is spelled with a hyphen. `tests/test_models.py` pins that, because the
#: day one is, a new OPDS server could be handed a catalogue's stored login.
#:
#: **That pin is on the enum and it is not the whole guard.** The column is
#: written by `backup.restore` as well as by this function, and an archive is a
#: file somebody was handed, so `ck_opds_servers_credential_key` requires this
#: prefix too. That constraint's own comment carries what leaving it out
#: admitted.
OPDS_CREDENTIAL_PREFIX = "opds-"


def new_opds_credential_key() -> str:
    """A credential key no deleted server can lend to a new one.

    **Random rather than derived from the row id, and that is a bug this table
    would otherwise ship with.** SQLite reuses `max(rowid) + 1` after a delete
    unless the column is declared `AUTOINCREMENT`, so a key of `opds-<id>` would
    give a newly added server the sealed login of the one that used to have that
    id. Sixteen hex characters cannot be reused.

    **The origin binding narrows that to the case a reused key still reaches,
    and it does not close it.** An envelope is sealed over the address it was
    entered for, so a new server at a **different** address cannot open the old
    one's login. A new server the household points at the **same** address can,
    which is a household's own two rows for one machine and is exactly the
    accident an id derived key produces.

    `OpdsServer.delete` has no hook, so the route forgets the credential as
    well. The two guards are independent on purpose: one stops the reuse and the
    other stops the orphan.
    """
    return f"{OPDS_CREDENTIAL_PREFIX}{secrets.token_hex(8)}"


class OpdsServer(Base):
    """One OPDS catalogue a household runs, as a row.

    **Its own table rather than a row in `catalogue_targets`, and the reason is
    that table's key space rather than its width.** `catalogue_targets.source`
    is the closed `CatalogueSource` enum and is the primary key;
    `sources.Plan.parse` validates a stored settings row against that enum, and
    every door onto the ISBN lookup path is keyed on it. A household's own
    server in that key space is a member's private holdings able to be selected
    as a source answering another member's scan, which is the merge
    `enums.SourceFamily` exists to refuse.

    Two consequences follow and each would have been a rule added to something
    that has one. `main.seed_catalogue_targets` reconciles every seeded row
    against `targets.SEEDED` on each start and would need to learn to skip
    these. And of that table's twenty two columns an OPDS server fills one:
    there is no query grammar, no record schema, no index name, no search cap
    and no reader choice, because `decoders.Reader.OPDS_ATOM` is the only
    parser a row here could ever name.

    **The credential side needed no such decision**, which is evidence the split
    is the shape that was already intended: `CatalogueCredential.source` is
    deliberately not keyed to the enum, so "a row added by a curated registry,
    or a typed host, gets a credential with no migration".

    **No `ForeignKey` from `catalogue_credentials` to `credential_key`**, for
    that table's own stated reason: `backup.restore` deletes and reinserts whole
    tables through Core, and a constraint would let one credential for a server
    an archive no longer carries fail an entire restore.
    """

    __tablename__ = "opds_servers"

    __table_args__ = (
        # The byte arm for the reason the two constraints below carry
        # `instr(..., char(0))`: SQLite's `length` stops at the first NUL, and
        # `backup.restore` writes this column through Core. **It is `instr` that
        # refuses a NUL there and not the charset rule**, which is a `GLOB` and
        # stops at one too: measured, `'opds-1' || char(0) || '../../books/5?'`
        # satisfies `NOT GLOB '*[^a-z0-9_-]*'`. With a NUL refused, that charset
        # rule leaves only ASCII, so those two need no byte arm. A name is free
        # text and gets neither.
        #
        # **Four bytes per character is a property of valid UTF-8**, which
        # `ck_opds_servers_base_url` states below, and the arm does a different
        # job here. That column refuses a NUL; this one admits one on SQLite,
        # PostgreSQL's `text` refusing a NUL outright. So a name's characters
        # are counted only up to its first NUL, and this arm is the only thing
        # bounding what follows.
        # `TestEveryTextCeilingIsInstalledWithItsByteArm` pins that slack in
        # `test_a_nul_carrying_value_under_the_byte_budget_is_stored` rather
        # than closing it, which is where the argument for closing it belongs.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    f"length(name) BETWEEN 1 AND {SERVER_NAME_MAX} "
                    f"AND length(CAST(name AS BLOB)) <= {4 * SERVER_NAME_MAX}"
                ),
                postgresql=(
                    f"length(name) BETWEEN 1 AND {SERVER_NAME_MAX} "
                    f"AND octet_length(name) <= {4 * SERVER_NAME_MAX}"
                ),
            ),
            name="ck_opds_servers_name",
        ),
        # **The same rule as `ck_catalogue_credentials_source`, and it is here
        # for the same reason.** This value becomes that column's value, and
        # `credentials.unreadable_sources` reads that column straight back to a
        # settings screen, where a generated client interpolates it into a URL
        # path. There is no foreign key and `backup.restore` inserts through
        # Core, so an archive decides both columns.
        #
        # `instr(... char(0))` is not decoration: SQLite's `length` and `GLOB`
        # are C string operations and stop at the first NUL, so without it the
        # constraint reads `opds-1\0../../books/5?` as `opds-1` and admits it.
        # **`GLOB 'opds-*'` is the clause that keeps the two key spaces apart,
        # and it is here because the boundary moved.** While this table was not
        # in `backup._TABLES` the column had exactly one writer,
        # `new_opds_credential_key`, and the prefix was a property of that
        # function. Archiving the table made `backup.restore` a second writer:
        # it re-inserts through Core with no validating arm for this table, so
        # an archive decides this value.
        #
        # What that admitted, measured end to end by a critic: a row with
        # `credential_key='bne'` and a `base_url` the archive names passes the
        # charset rule, and `credentials.for_request` then bound the library's
        # sealed BNE login to **that** address and `header_for` sent it. The
        # attacker needs a copy of the archive and not the key, which is exactly
        # the loss sealing was bought to prevent.
        #
        # **That envelope does not open beside an address it was not sealed
        # for**, because `credentials.seal` binds the origin, so this clause is
        # not the only thing between an archive and that plaintext. It
        # stays because it is a different rule: it keeps the two key spaces
        # apart, so a household's server cannot be handed a roster catalogue's
        # row at all, whether or not the envelope would open.
        #
        # The guard above this, that no `CatalogueSource` is spelled with the
        # prefix, is a property of the enum. This is the same rule on the column
        # the boundary actually crosses.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    "length(credential_key) BETWEEN 1 AND 32 "
                    "AND instr(credential_key, char(0)) = 0 "
                    "AND credential_key NOT GLOB '*[^a-z0-9_-]*' "
                    "AND credential_key GLOB 'opds-*'"
                ),
                postgresql=(
                    "length(credential_key) BETWEEN 1 AND 32 "
                    "AND (credential_key COLLATE \"C\") !~ '[^a-z0-9_-]' "
                    "AND credential_key ~ '^opds-'"
                ),
            ),
            name="ck_opds_servers_credential_key",
        ),
        # The scheme rule, in SQL, so a hand edited archive cannot put a
        # `file://` or a `gopher://` address where a sync will read it.
        # `opds.is_fetchable` is the rule in full and runs before every request;
        # this is the last line for a write that never came through it.
        #
        # **A positive prefix GLOB, which a NUL cannot defeat**, so the two arms
        # beside it are here for a different reason than the one
        # `ck_opds_servers_credential_key` states above. Measured on sqlite
        # 3.46.1 and 3.50.4, `'file:///etc/passwd' || char(0) || 'http://x'`,
        # `'ht' || char(0) || 'tp://x'` and `'http://' || char(0)` are all
        # refused: truncation can only shorten the text the prefix is matched
        # against, so it can only make this rule fail.
        #
        # **What the prefix leaves open is everything after it**, which had no
        # rule and no bound: `'http://x' || char(0) || <a megabyte>` stored
        # 1,000,009 bytes in a column every sync walks, with `length()`
        # reporting 8. So the NUL clause is not the fix here, a ceiling is, and
        # the NUL clause is what makes a **character** ceiling readable.
        #
        # **A character ceiling bounds no bytes at all, and that is why the byte
        # arm is not decoration either.** `length()` counts a lead byte and
        # skips continuation bytes without limit, so the same megabyte parked
        # behind one `x'C0'` rather than behind a NUL passes both clauses above:
        # measured on sqlite 3.46.1 and 3.50.4, 1,000,009 bytes stored with
        # `length()` reporting 9. **Four bytes per character is a property of
        # valid UTF-8, not of this column.**
        #
        # **No writer in this application can reach the arm**, which is the point
        # rather than an objection: every one of them binds a Python `str`, and
        # an archive is JSON, so what arrives is valid UTF-8 and the character
        # ceiling already implies four times itself. The arm is the last line for
        # a write that never came through this application at all, which is the
        # reason the scheme rule above gives for existing. 1,020 is four times
        # the character ceiling and no **valid** value of 255 characters can
        # exceed it; the widest valid value is 999 bytes, seven of its
        # characters going on the scheme. The qualifier is the whole of it: an
        # invalid one of 255 characters runs to 2,478 bytes, measured, and
        # refusing that is what this arm is.
        #
        # Three arms and three reasons, none of them the others: the prefix says
        # what an address is, `instr` stops the character count being read off
        # the text before a NUL, and the cast is the only one that counts what
        # is on the disk and the only one a lead byte cannot walk past. **The
        # prefix needs no NUL clause and is not what `instr` is here for**: it
        # ends in `*`, so truncation can only make it fail. Both ceilings are
        # read off `BASE_URL_MAX`, which `schemas/opds.py` imports, so no write
        # through the route can exceed either.
        # **`.` is the Postgres spelling of GLOB's `?`, not `?`.** A regex `?`
        # is a quantifier, so the naive `~ '^http://?*'` quantifies a quantifier
        # and PostgreSQL 16.2 refuses to compile it at all, measured. The NUL
        # arm goes with the engine; both ceilings stay, because neither is about
        # a NUL.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    "(base_url GLOB 'http://?*' OR base_url GLOB 'https://?*') "
                    "AND instr(base_url, char(0)) = 0 "
                    f"AND length(base_url) <= {BASE_URL_MAX} "
                    f"AND length(CAST(base_url AS BLOB)) <= {4 * BASE_URL_MAX}"
                ),
                postgresql=(
                    "(base_url ~ '^http://.' OR base_url ~ '^https://.') "
                    f"AND length(base_url) <= {BASE_URL_MAX} "
                    f"AND octet_length(base_url) <= {4 * BASE_URL_MAX}"
                ),
            ),
            name="ck_opds_servers_base_url",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    #: What the household calls this server. Shown on a screen, never sent
    #: anywhere and never part of an address.
    name: Mapped[str] = mapped_column(String(SERVER_NAME_MAX), nullable=False)
    #: The acquisition feed a sync walks. The origin computed from it is what
    #: every later address in that walk is held to: see `opds._next_page`.
    base_url: Mapped[str] = mapped_column(String(BASE_URL_MAX), nullable=False)
    #: This server's key in `catalogue_credentials`. See
    #: `new_opds_credential_key` for why it is random.
    credential_key: Mapped[str] = mapped_column(
        String(32), nullable=False, unique=True, default=new_opds_credential_key
    )


#: The longest Readwise access token this application will store.
#:
#: Chosen, not measured against Readwise: the tokens it issues are 50
#: characters, and the ceiling is room for a longer format without being an
#: unbounded write. `schemas/readwise.py` bounds the request with it.
READWISE_TOKEN_MAX = 200

#: The longest Readwise page cursor kept to resume a walk. Chosen, not
#: measured: Readwise's cursors are short opaque values, and one longer than
#: this is not kept, so that walk restarts rather than resumes.
READWISE_CURSOR_MAX = 512

#: The widest envelope `credentials.seal_member_login` can write, in bytes.
#:
#: **Derived from the token's bound, not chosen.** A token is ASCII by its
#: request pattern, so at most `READWISE_TOKEN_MAX` bytes of plaintext;
#: AES-GCM adds a 16 byte tag, base64 without padding of 216 bytes is 288
#: characters, and `v2`, the eight character generation tag, the sixteen
#: character nonce and three separators make 29 more.
#: `tests/test_readwise.py` seals a token at the ceiling and measures it.
MEMBER_LOGIN_ENVELOPE_MAX_BYTES = 317


class MemberLogin(Base):
    """A member's own login at a service elsewhere, sealed, and theirs alone.

    **The third kind of secret `credentials.py` names**: not the deployment's
    and not the library's, but one member's account with a third party, held so
    this server can act for them. So it is owned by one member, replaced or
    removed only by that member, never served back once saved, and deleted
    with them: the foreign key cascades, which is the whole of that rule, since
    no path deletes a member today.

    **Its own table rather than a column on `catalogue_credentials`**, for the
    reason `credentials.py` gives: ownership changes the deletion rule, the
    visibility rule and the read path, and one table answering two access
    questions is how the answer to one gets applied to the other. The envelope
    is sealed over associated data naming this kind, the service and the
    member (`credentials.seal_member_login`), so a ciphertext copied onto
    another member's row, or into the catalogue table, fails to open.

    **The pull's own state sits beside the token** (`synced_through`,
    `last_run_at`, `last_outcome`), because it means nothing without it:
    replacing the token clears the cursor, since a new token may be another
    account, and removing it removes both.
    """

    __tablename__ = "member_logins"

    __table_args__ = (
        Index("uq_member_logins_user_service", "user_id", "service", unique=True),
        CheckConstraint(_enum_check("service", MemberLoginService), name="ck_member_logins_service"),
        CheckConstraint(
            _enum_check("last_outcome", ReadwiseOutcome, nullable=True),
            name="ck_member_logins_last_outcome",
        ),
        # The envelope's shape and ceiling. The ceiling is a byte count for the
        # reason `ck_catalogue_credentials_envelope` gives at length, and needs
        # no NUL clause for the same one: `length(CAST(... AS BLOB))` counts the
        # whole value whatever is in it, and the prefix test can only fail on a
        # truncated value. `credentials.unseal_member_login` is the parser.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    "substr(envelope, 1, 3) = 'v2.' AND length(envelope) >= 40 "
                    f"AND length(CAST(envelope AS BLOB)) <= {MEMBER_LOGIN_ENVELOPE_MAX_BYTES}"
                ),
                postgresql=(
                    "substr(envelope, 1, 3) = 'v2.' AND length(envelope) >= 40 "
                    f"AND octet_length(envelope) <= {MEMBER_LOGIN_ENVELOPE_MAX_BYTES}"
                ),
            ),
            name="ck_member_logins_envelope",
        ),
        # The byte arm beside the character arm for the reason
        # `ck_digital_references_bounds` gives. No `IS NULL` arm: a null
        # passes a CHECK already, and a top level OR would bind nothing.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    f"length(resume_cursor) <= {READWISE_CURSOR_MAX} "
                    f"AND length(CAST(resume_cursor AS BLOB)) <= {4 * READWISE_CURSOR_MAX}"
                ),
                postgresql=(
                    f"length(resume_cursor) <= {READWISE_CURSOR_MAX} "
                    f"AND octet_length(resume_cursor) <= {4 * READWISE_CURSOR_MAX}"
                ),
            ),
            name="ck_member_logins_resume_cursor",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # No `index=True`: `uq_member_logins_user_service` leads with it.
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    service: Mapped[MemberLoginService] = mapped_column(String(16), nullable=False)
    envelope: Mapped[str] = mapped_column(Text, nullable=False)
    #: When the member last saved this token.
    set_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    #: What the next pull asks for: changes after this instant, UTC. Null
    #: until a pull has read every page, so the first one reads everything.
    synced_through: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    #: When a pull last started, UTC, whatever its outcome. The daily job
    #: reads it to decide who is due.
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_outcome: Mapped[ReadwiseOutcome | None] = mapped_column(String(16), nullable=True)
    #: Where a walk a bound stopped picks up: Readwise's own page cursor, and
    #: when that walk first started, which becomes the cursor once it ends.
    #: Both null when no walk is part way.
    resume_cursor: Mapped[str | None] = mapped_column(String(READWISE_CURSOR_MAX), nullable=True)
    walk_started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ReadwiseBook(Base):
    """One book in a member's Readwise account, and which Book it is here.

    **Readwise carries no ISBN**, so the link is made by `recognition`: an
    ASIN on exactly one Book the member can see, else exactly one Book with the
    same title and first author. Anything else leaves `book_id` null, and the
    row is what the account page lists as waiting. A row is kept for exactly
    that reason: an incremental pull never sends a book's old highlights
    again, so a book matched later is asked for again by its Readwise id, and
    `whole_pending` holds that debt until it is paid.

    **Private to its member by construction**, keyed by member and Readwise's
    `user_book_id`, like `kosync_documents`. `SET NULL` on the Book for the
    reason that table gives: purging a Book returns the row to waiting.

    Only Readwise's `books` category is stored. An article or a tweet is never
    a Book here, and listing every one as waiting would bury the books.
    """

    __tablename__ = "readwise_books"

    __table_args__ = (
        Index("uq_readwise_books_user_book", "user_id", "user_book_id", unique=True),
        # The byte arm beside each character arm for the reason
        # `ck_digital_references_bounds` gives: `backup.restore` writes through
        # Core and SQLite's `length()` stops at a NUL.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    "user_book_id > 0 "
                    f"AND length(title) <= {TITLE_MAX} "
                    f"AND length(CAST(title AS BLOB)) <= {4 * TITLE_MAX} "
                    f"AND (author IS NULL OR (length(author) <= {AUTHOR_LINE_MAX} "
                    f"AND length(CAST(author AS BLOB)) <= {4 * AUTHOR_LINE_MAX})) "
                    f"AND (asin IS NULL OR (length(asin) <= {BOOK_IDENTIFIER_MAX} "
                    f"AND length(CAST(asin AS BLOB)) <= {4 * BOOK_IDENTIFIER_MAX}))"
                ),
                postgresql=(
                    "user_book_id > 0 "
                    f"AND length(title) <= {TITLE_MAX} "
                    f"AND octet_length(title) <= {4 * TITLE_MAX} "
                    f"AND (author IS NULL OR (length(author) <= {AUTHOR_LINE_MAX} "
                    f"AND octet_length(author) <= {4 * AUTHOR_LINE_MAX})) "
                    f"AND (asin IS NULL OR (length(asin) <= {BOOK_IDENTIFIER_MAX} "
                    f"AND octet_length(asin) <= {4 * BOOK_IDENTIFIER_MAX}))"
                ),
            ),
            name="ck_readwise_books_bounds",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # No `index=True`: `uq_readwise_books_user_book` leads with it.
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    #: Readwise's id for the book in this member's account. 64 bits because
    #: Readwise does not bound it and PostgreSQL's `integer` is 32.
    user_book_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    #: What Readwise calls the book, clipped to the Book's own widths, so the
    #: waiting list is recognisable and a later match reads the same values.
    title: Mapped[str] = mapped_column(String(TITLE_MAX), nullable=False)
    author: Mapped[str | None] = mapped_column(String(AUTHOR_LINE_MAX), nullable=True)
    asin: Mapped[str | None] = mapped_column(String(BOOK_IDENTIFIER_MAX), nullable=True)
    book_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("books.id", ondelete="SET NULL"), nullable=True, index=True
    )
    #: True from the moment a Book is matched on a page that did not carry the
    #: book's whole history until a pull by its id reaches the last page. State
    #: rather than an inference from `book_id`, which is committed first: a pull
    #: stopping between the two would otherwise never ask again.
    whole_pending: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")


# ── The local copy of a subject vocabulary ───────────────────────────────────

#: The longest label a vocabulary copy keeps, in characters: a classification's
#: caption, since a label is what a heading picked from the copy would store
#: there. A longer one is passed over by the load and counted.
VOCABULARY_LABEL_MAX: Final = CLASSIFICATION_LABEL_MAX

#: The longest entry identifier a copy keeps. The two shipped forms are
#: `(DE-588)` and a GND number, and an id.loc.gov URI of about fifty characters.
VOCABULARY_IDENTIFIER_MAX: Final = 120


class VocabularyCopy(Base):
    """What is loaded of one declared vocabulary, and which load is current.

    **One row per vocabulary, written only by the swap** in `vocabulary_copy.py`,
    in the transaction that makes a finished load the one lookups read. So a
    row exists only for a vocabulary that has completed a load at least once,
    and its dates and count describe the rows `generation` names.

    `released` is the source's own date for the release, its `Last-Modified`;
    `fetched_at` is when this application fetched it. Both are naive UTC.
    """

    __tablename__ = "vocabulary_copies"

    scheme: Mapped[str] = mapped_column(String(CLASSIFICATION_SCHEME_CODE_MAX), primary_key=True)
    generation: Mapped[int] = mapped_column(Integer, nullable=False)
    entries: Mapped[int] = mapped_column(Integer, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    released: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class VocabularyLabel(Base):
    """One label of one entry of a vocabulary's local copy.

    **Labels and identifiers, not authority records**: an entry's preferred
    label is one row and each alternate label another, under the same
    `identifier`, so a search for a variant reaches the entry and from it the
    preferred term.

    **Rows of a load in progress sit beside the current ones** under the next
    `generation`, and nothing reads them until `VocabularyCopy.generation` names
    it. A load that stops halfway leaves rows no lookup joins, removed by the
    next load of that vocabulary.
    """

    __tablename__ = "vocabulary_labels"

    __table_args__ = (
        # One label once per entry per load. Leads with what a lookup from a
        # variant to its preferred term filters on.
        Index("uq_vocabulary_labels_entry_label", "scheme", "generation", "identifier", "label", unique=True),
        # The exact label lookup.
        Index("ix_vocabulary_labels_label", "scheme", "generation", "label"),
        # The byte arm beside each character arm for the reason
        # `ck_digital_references_bounds` gives: `backup.restore` writes through
        # Core and SQLite's `length()` stops at a NUL.
        CheckConstraint(
            DialectSQL(
                sqlite=(
                    f"length(label) BETWEEN 1 AND {VOCABULARY_LABEL_MAX} "
                    f"AND length(CAST(label AS BLOB)) <= {4 * VOCABULARY_LABEL_MAX} "
                    f"AND length(identifier) BETWEEN 1 AND {VOCABULARY_IDENTIFIER_MAX} "
                    f"AND length(CAST(identifier AS BLOB)) <= {4 * VOCABULARY_IDENTIFIER_MAX}"
                ),
                postgresql=(
                    f"length(label) BETWEEN 1 AND {VOCABULARY_LABEL_MAX} "
                    f"AND octet_length(label) <= {4 * VOCABULARY_LABEL_MAX} "
                    f"AND length(identifier) BETWEEN 1 AND {VOCABULARY_IDENTIFIER_MAX} "
                    f"AND octet_length(identifier) <= {4 * VOCABULARY_IDENTIFIER_MAX}"
                ),
            ),
            name="ck_vocabulary_labels_bounds",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scheme: Mapped[str] = mapped_column(String(CLASSIFICATION_SCHEME_CODE_MAX), nullable=False)
    generation: Mapped[int] = mapped_column(Integer, nullable=False)
    identifier: Mapped[str] = mapped_column(String(VOCABULARY_IDENTIFIER_MAX), nullable=False)
    label: Mapped[str] = mapped_column(String(VOCABULARY_LABEL_MAX), nullable=False)
    preferred: Mapped[bool] = mapped_column(Boolean, nullable=False)


def _instances_left(session: Session) -> tuple[set[int], set[int], set[int]]:
    """What this flush asks of instances: the ones an item leaves, the items
    leaving them, and the ones a new or changed item points at.

    **Where it points is asked only once an item leaves one**, and off the
    loaded state: reading `item.instance` on an expired Book dirtied after a
    commit is a refresh SELECT per item, in every flush of a loop that commits
    and then writes, though nothing left any instance.
    """
    candidates: set[int] = set()
    leaving: set[int] = set()
    for item in session.deleted:
        if isinstance(item, Book) and item.instance_id is not None:
            candidates.add(item.instance_id)
            leaving.add(item.id)
    changed = [item for item in (*session.new, *session.dirty) if isinstance(item, Book)]
    for item in changed:
        _repointed(item, candidates, leaving)
    if not candidates:
        return candidates, leaving, set()
    return candidates, leaving, {_points_at(item) for item in changed}


def _repointed(item: Book, candidates: set[int], leaving: set[int]) -> None:
    """The instance a dirty item points away from, read off both attributes,
    since a writer may set either."""
    old = _instances_left_by(inspect(item))
    if old:
        candidates.update(old)
        leaving.add(item.id)


def _points_at(item: Book) -> Any:
    """The instance id an item will hold after this flush, None for a new one.

    The id column first where a writer set it, since the relationship then
    still holds the old object until the flush; the relationship otherwise,
    since setting it leaves the id column stale until the flush. Read off the
    loaded state, never the attribute, so an expired item costs no SELECT: one
    whose neither is loaded points where the database says, which
    `shelf.instances_still_held` reads anyway.
    """
    state = inspect(item)
    loaded = state.dict.get("instance")
    if state.attrs.instance_id.history.added or loaded is None:
        return state.dict.get("instance_id")
    return loaded.id


def _its_cover_goes_with_it(session: Session, instance_id: int) -> None:
    """Unlink the deleted instance's cover file once the delete commits.

    **Here rather than at each door**, because the file is named by the
    instance and the instance goes only here. A Book id names no cover file
    since the cover moved to the instance, so a purge removing `<book id>.<ext>`
    would delete another instance's cover of that number. After the commit
    for the reason in `database.on_commit`; an instance id is never issued
    twice, so a late unlink cannot take a newer instance's file.
    """
    on_commit(session, partial(cover_store.remove, instance_id))


def _sweep_described_by_nothing(session: Session, _context: object, _instances: object) -> None:
    """Delete, in this flush, every instance the flush takes its last item from.

    **Why a listener and not each door**: a Book is destroyed by a purge, an
    empty trash, a merge and a repoint, and a door added later would forget.
    Trashing is an UPDATE and leaves the instance, so a restore needs nothing.
    One SELECT, and only in a flush that deletes or repoints an item; the question is
    `shelf.instances_still_held`, which reads past every viewer
    because another member's private item holding an instance must keep it.
    """
    candidates, leaving, pointed = _instances_left(session)
    if not candidates - pointed:
        return
    import shelf

    with session.no_autoflush:
        # No lock here: `harvest._before_flush`, which runs after this listener
        # and before the unit of work, holds every instance a deleted or
        # repointed item names, in the one statement that keeps the lock order.
        held = shelf.instances_still_held(session, candidates, leaving)
        for instance_id in sorted(candidates - pointed - held):
            emptied = session.get(Instance, instance_id)
            if emptied is not None:
                session.delete(emptied)
                _its_cover_goes_with_it(session, instance_id)


def _sweep_after_a_bulk_delete(state: ORMExecuteState) -> Any:
    """The same rule for a DELETE on `books` given to `Session.execute`, which
    no flush sees: every instance left with no item goes after it."""
    if not state.is_delete or getattr(getattr(state.statement, "table", None), "name", None) != "books":
        return None
    result = state.invoke_statement()
    import shelf

    if orphans := shelf.instances_no_item_holds(state.session):
        state.session.execute(delete(Instance).where(Instance.id.in_(orphans)))
        for instance_id in sorted(orphans):
            _its_cover_goes_with_it(state.session, instance_id)
    return result


event.listen(Session, "before_flush", _sweep_described_by_nothing)
event.listen(Session, "do_orm_execute", _sweep_after_a_bulk_delete)


# Last, and for its side effect: the session events that keep `Book.oai_datestamp`
# and `OaiTombstone` true. Here rather than in `main.py` so that any process able
# to name a Book has them, a script or a test that never imports the app
# included. A module import rather than a name, so the cycle it closes is safe:
# `harvest` reads nothing from this module until a session flushes.
import harvest  # noqa: E402, F401
