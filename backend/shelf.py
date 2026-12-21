"""Every query that returns or counts many Books, and the only place the privacy
predicate is applied.

A Book is visible to a member when it is on the shelf and either public or one
they added; `models.visible_to()` says that in SQL. **Visibility is applied by
construction here**: there is no way to build a many-Book query through this
module that is not narrowed.

That replaced a rule every listing, search, export, count and index had to
remember, held together by an AST guard with five opt-out comments. The guard was
scar tissue over a missing seam. `dependencies.py` already owned the rule for
**one** Book; nothing owned it for many, which is exactly where the leaks were,
and `list_tags` counted Books unfiltered and disclosed which tags existed only on
somebody's private books.

**`seen_by_the_public` is a constructor with no viewer**, for a reader with no
account, and it is not an exception. It applies a **stricter** predicate than
`seen_by`, with no "or mine" arm at all, so a request routed through it by
mistake sees less rather than more. `TestThePublicShelfHasNoOwnershipArm` pins
that. `seen_over(door)` is the same shelf less the record sets closed at an
SRU or OAI door, a narrowing and never a second rule.

**Some functions here read past a viewer** and they are named at the bottom of
this file rather than left as comments, among them the re-read of rows a caller
already filtered and the set of vocabulary entries some Book carries. The second
answers whether there is anything to disclose at all,
which is a question no viewer can be applied to without changing it into a
different one; `disclosure.Disclosure` is its only caller and says why.

**`Outbound` is the same rule one step past the query.** A `Book` in a list no
longer records whose shelf produced it, so a member's own shelf and the public
one are the same `list[Book]` to every serialiser downstream. `Outbound` carries
that missing fact, and `outbound_page` and `outbound_first` are the two ways to
one: both refuse every shelf but the public one and its door narrowings
(`Shelf._refuse_a_viewer`), a member's and the library's own alike. A private
Book therefore never
reaches a payload addressed to somebody this deployment cannot name, which is
`docs/data-model.md`'s "a private book never leaves the deployment".

**The anchoring fixes the join direction and nothing else.** It does not stop a
caller forgetting the join: measured, both the filtered and the unfiltered
spelling compile to two FROMs and a cartesian product SQLite answers rather than
refuses. `tests/test_shelf.py` pins that limit rather than leaving it to be
discovered.

## What this module does not own

`notifications.py` reads Books through `Loan` with no viewer predicate, because
there is no viewer: the digest runs for the library rather than for a member, and
its two halves **partition** on privacy rather than filter by it. A Shelf would
have to mean both things at once.

`backup.py` reads every row of every table through a loop variable. A backup that
omitted everyone else's private books would restore a library missing rows, which
is the one thing a backup must not do, so it is unfiltered on purpose and admin
only for that reason. It is also **invisible to any rule that reads the arguments
to `query()`**, which is why the house rule asserts it separately.

## The tables that belong only to a Book

`classifications`, `custom_field_values` and `book_tags` carry a Book and no
user, so they have no viewer of their own and their privacy is entirely the
Book's. Reading one outside this module is reading a Book's data without a Book,
which is what the fourth house rule pass exists to report.

**`instances` is the same, from the other side**: a Book's description lives
there, and an instance is visible only through an item somebody may see. So every
shelf joins it by construction (`_shelved`), `Shelf.instances` reads distinct
ones by `EXISTS` over items, and a query over the table alone is what the fourth
pass reports.
"""

import sys
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass, fields
from datetime import UTC, datetime
from enum import Enum
from typing import TYPE_CHECKING, Any, Self

from sqlalchemy import (
    ScalarSelect,
    and_,
    case,
    exists,
    func,
    inspect,
    literal,
    nullsfirst,
    nullslast,
    or_,
    select,
    update,
)
from sqlalchemy.orm import (
    InstrumentedAttribute,
    Query,
    Session,
    aliased,
    contains_eager,
    defaultload,
    joinedload,
    selectinload,
)
from sqlalchemy.orm.util import AliasedClass
from sqlalchemy.sql import visitors
from sqlalchemy.sql.elements import ColumnClause, ColumnElement, UnaryExpression

import classification_schemes
import filing
from enums import (
    BookFormat,
    BookIdentifierScheme,
    BookOrigin,
    BookSort,
    ClassificationScheme,
    LabelKind,
    LendingWillingness,
    OwnershipStatus,
    ReadStatus,
)
from models import (
    LABEL_PRINTED_AT,
    Book,
    BookIdentifier,
    Classification,
    Fee,
    Hold,
    Instance,
    Loan,
    LoanRequest,
    PatronListEntry,
    Pickup,
    RecordSet,
    Tag,
    User,
    UserBook,
    in_trash_for,
    outside_restricted,
    visible_to,
)
from models import Collection as CollectionRow

if TYPE_CHECKING:
    # The type alone: `disclosure` reads Books through this module, so a run
    # time import either way would be a cycle, and this function only reads
    # the attribute the type names.
    from disclosure import Carrier


class PublicDoor(Enum):
    """A machine door the public catalogue's records leave by, each with a shelf of its own.

    **Each door's shelf is the public one narrowed by a vendor's record set's
    switch for that door** (ticket 896, owner Q381), so a set Book reaches SRU
    or OAI only where its set is published and open at that door. The set's
    CHECK (`ck_record_sets_doors_nested`) refuses a door open on an unpublished
    set, so each shelf here is a subset of `seen_by_the_public` and a harvest
    tombstone stays a subset test.
    """

    SRU = "sru"
    OAI = "oai"


def _door_switch(door: PublicDoor) -> InstrumentedAttribute[bool]:
    """The column of `record_sets` opening `door`. A `match` rather than a
    conditional, so mypy refuses a door added without its column instead of
    reading it as the last one."""
    match door:
        case PublicDoor.SRU:
            return RecordSet.sru
        case PublicDoor.OAI:
            return RecordSet.oai


class Loading(Enum):
    """Which relationships to fetch with the rows, rather than per row.

    An enum rather than an options list retyped at each call site: the same
    eager loading pair was once written out six times, and a seventh caller that
    forgot it got the N+1 back with no error anywhere.

    Statement cost, which is the number that matters and which
    `tests/test_shelf.py` pins for each:

    * `NOTHING`: one.
    * `SERIALISED`: one. `added_by` is a many to one and rides on the row.
    * `EXPORTED`: two. `collection` joins; `tags` costs one for the whole page.
    * `PUBLISHED`: four. Three collections, one statement each per page.
    * `LABELLED`: two. The instance rides on the row; its class numbers cost
      one for the whole selection.
    * `PHYSICAL`: two. `digital_references`, which `lending.is_requested_not_lent`
      reads to tell a file from a disc, for every row in one statement.

    **`SERIALISED` deliberately does not load `tags` and `EXPORTED` does.** A Book
    fetched with `SERIALISED` and then serialised goes through `books_to_out`,
    which reads the collection itself, so loading it here is a statement that can
    never do work. The CSV export has no such second reader and reads `book.tags`
    per row, so there the option is the only thing between it and an N+1.

    **The stronger sentence is false**, and it was the one written here until it
    was measured: "everything fetched with `SERIALISED` is serialised by
    `books_to_out`" is falsified by most of the routes reaching `book_for_read`
    or `book_in_trash`. Some serialise a sub-resource and never the book, some
    answer 204 and serialise nothing at all, `add_copy` serialises the copy
    rather than the book it read, and `list_copies` every item of its instance,
    that book among them, as one page.

    **One arm of one route is dearer without the option**, because it reads a
    collection already on the book: 12 statements against 11. The rule stands and
    the absolute does not, which is why this says so rather than claiming nothing
    rose anywhere.
    """

    NOTHING = "nothing"
    SERIALISED = "serialised"
    EXPORTED = "exported"
    PUBLISHED = "published"
    LABELLED = "labelled"
    PHYSICAL = "physical"


_LOADING_OPTIONS: dict[Loading, tuple[Any, ...]] = {
    Loading.NOTHING: (),
    # No `tags`, deliberately: `books_to_out` re-reads every page it serialises
    # with a `selectinload(Book.tags)` of its own, so an option here is a
    # second load of the same collection. See the enum's docstring for the
    # measurement and for why EXPORTED below keeps the option it drops.
    Loading.SERIALISED: (joinedload(Book.added_by),),
    # No `added_by`, and that omission is the point rather than an economy:
    # `PublicBookOut` has no member on it, so loading the User who added a Book
    # would fetch a row nothing may render. Four statements in all: the rows,
    # then one each for the three collections.
    # `defaultload`, never `joinedload`, on `Book.instance`: `_shelved` already
    # fills it by `contains_eager`, and a second strategy on the same path
    # raises `InvalidRequestError` on every published page.
    Loading.PUBLISHED: (
        selectinload(Book.tags),
        defaultload(Book.instance).selectinload(Instance.classifications),
        # `marc._online_links` writes `856` from it on both MARC doors.
        defaultload(Book.instance).selectinload(Instance.online_links),
    ),
    Loading.EXPORTED: (
        joinedload(Book.added_by),
        # `Book.collection` eagerly, because the CSV writes its name per row.
        # A many to one lazy load would be answered from the identity map after
        # the first Book on each shelf, so the cost is small and the reason to
        # state it is that it is not zero and not obvious.
        joinedload(Book.collection),
        selectinload(Book.tags),
    ),
    # A label's call number is read through the copy's instance
    # (`routers/labels.py`), never by a query over `classifications` of its
    # own, so the rows a label may print are the rows this shelf admitted.
    # `defaultload` for the reason `PUBLISHED` gives.
    #
    # `Book.collection` joined, since each label prints its call number prefix
    # (ticket 870); a lazy load would be a statement per shelf on the sheet.
    Loading.LABELLED: (
        defaultload(Book.instance).selectinload(Instance.classifications),
        joinedload(Book.collection),
    ),
    # Without it, sorting a shelf of audiobooks into discs and files costs a
    # statement per audiobook (`routers/stocktakes.py`).
    Loading.PHYSICAL: (selectinload(Book.digital_references),),
}


# Annotated explicitly: without it mypy widens the heterogeneous values to
# `object`, and passing that to order_by() is an error.
_SORT_CLAUSES: dict[BookSort, UnaryExpression[Any]] = {
    BookSort.TITLE_ASC: Book.title.asc(),
    BookSort.TITLE_DESC: Book.title.desc(),
    BookSort.AUTHOR: Book.author.asc(),
    BookSort.YEAR_ASC: Book.year.asc(),
    BookSort.YEAR_DESC: Book.year.desc(),
    BookSort.NEWEST: Book.added_at.desc(),
}

# Series order needs two columns and a null rule, so it does not fit the table
# above. `nullslast` keeps the un-serialised Books together at the end instead
# of scattering them through the list wherever SQLite puts NULL.
_SERIES_ORDER: tuple[UnaryExpression[Any], ...] = (
    nullslast(Book.series_name.asc()),
    nullslast(Book.series_index.asc()),
)


def _like_escaped(text: str) -> str:
    """`text` with LIKE's wildcards and its escape character escaped by `\\`.

    A caller passes `escape="\\"` beside the pattern: SQLite has no default
    escape, and without it `\\%` is a literal backslash and a wildcard.
    """
    for special in ("\\", "%", "_"):
        text = text.replace(special, "\\" + special)
    return text


def _colons_spaced(title: str) -> str:
    """`title` with the white space around each colon made one space after it,
    since a link in may write `:`, `: ` or ` : ` between a title and its subtitle.

    **Split rather than `re.sub(r"\\s*:\\s*", ...)`**, which retries its `\\s*`
    from every space of a run that no colon ends: quadratic in the run. Only
    white space touching a colon goes, so the title's own ends stay as sent.
    """
    parts = title.split(":")
    if len(parts) == 1:
        return title
    middle = (part.strip() for part in parts[1:-1])
    return ": ".join([parts[0].rstrip(), *middle, parts[-1].lstrip()])


def _title_and_subtitle(title: str) -> ColumnElement[bool]:
    """True where the stored title and subtitle, joined as `Title: Subtitle`,
    are `title` case aside, whatever spacing `title` puts around its colons."""
    joined = _like_escaped(_colons_spaced(title))
    return (Book.title + ": " + Book.subtitle).ilike(joined, escape="\\")


def _looks_like_a_notation(number: Any) -> ColumnElement[bool]:
    """True where the first three characters are digits, which is what a Dewey
    number opens with and what makes the division projection meaningful.

    **This exists because the projection used to trust a comment.**
    `_division_key` carried "every write path goes through `ddc.notation`", and
    `ddc.notation` is called from nowhere outside `ddc.py`: `POST /api/books`
    with `{"scheme": "ddc", "number": "Hello world"}` stored it, and the facet
    then published a division `He0` whose own filter link matched nothing,
    dropped the token and returned the whole library. Both critic seats found
    that independently on 2026-08-29.

    `ClassificationIn.dewey_numbers_are_notations` now refuses that at the door,
    which is the real fix. This is the read side of it, and it is not
    redundant: a database written before that validator existed still holds
    whatever it was given, and a facet is exactly where such a row surfaces.

    Three `BETWEEN`s rather than `GLOB` or a regex, because those are SQLite's
    and this expression has no reason to know which database it is on.
    """
    return (
        func.substr(number, 1, 1).between("0", "9")
        & func.substr(number, 2, 1).between("0", "9")
        & func.substr(number, 3, 1).between("0", "9")
    )


def _division_key(number: Any) -> Any:
    """The first two digits of a Dewey number, which identify its division.

    **Two characters rather than the division itself**, so nothing has to build
    `"15" || "0"` in SQL to compare against `"150"`. A division's third
    character is always `0` by construction, so the first two carry all of it,
    and a caller comparing against `division[:2]` asks the same question with
    one fewer expression in it.

    Meaningful only on a row `_looks_like_a_notation` admits, and every caller
    here pairs the two. `ddc.division` is the Python side of the same
    projection, and `tests/test_shelf.py::TestTheDivisionProjectionsAgree`
    compares them across all 1,000 three digit numbers rather than trusting
    that they agree.

    **The two positions are rendered into the SQL, not bound**, and
    `_division_counts` is why. It selects and groups by this expression, and
    bound, each copy gets parameters of its own: Postgres then reads
    `substr(number, $1, $2)` and `substr(number, $3, $4)` as two expressions
    and refuses the SELECT for a column outside its GROUP BY. SQLite compares
    the values and never noticed.
    """
    return func.substr(number, literal(1, literal_execute=True), literal(2, literal_execute=True))


def _shelf_order(scheme: ClassificationScheme) -> tuple[UnaryExpression[Any], ...]:
    """This Book's place on a shelf filed under one scheme.

    **As the call number column draws it** (owner, Q354): the shelf's prefix
    first (`_prefix_of_the_shelf`), then the copy's own call number where it
    has one (`books.call_number_key`, `filing.own_number_key`), else the
    title's class number in this scheme. A copy shelved apart under `REF 3`
    sorted among its title's 823s read as broken.

    **The key is the scheme's own, and that is the whole point.** The
    scheme's row names its rule in `filing.py` and this asks it rather than
    deciding. Only a built in scheme reaches here, whose row is locked to
    `classification_schemes.BUILT_IN`, so that table is what is read; before it
    existed there was one order, Dewey's, offered on a column that also draws
    Library of Congress numbers. `BF75` files before `BF575` on a shelf and
    after it in a string comparison, so the old order was wrong exactly where a
    cataloguer would trust it.

    A correlated subquery rather than a join, because a join would multiply the
    listing: a Book carries up to eight classifications, so joining the table to
    order by it returns that Book once per row. The count would follow, and a
    page of 25 would hold fewer than 25 Books.

    `min` because a Book may carry more than one number in one scheme, from more
    than one catalogue, and an ORDER BY needs one value per row. The lowest is
    the one a shelf would file it under. Taken over the **key** rather than over
    the stored number, so "lowest" means lowest on the shelf. For Dewey the two
    differ only on a number carrying MARC's segmentation prime, which
    `filing.DeweyFiling` removes and which `ClassificationIn` lets through, so
    every other row keeps exactly the key it had. Its **position** can still
    move, because a primed row jumping past it changes what sits above it: 53
    of 463 live K10plus 082 values carry a prime, 11.4%, measured 2026-08-23
    and recorded in `ddc.SEGMENTATION_PRIME`. For LCC the two differ on every
    row that has a class number at all.

    **The key is read, not built.** `classifications.sort_key` holds what the
    scheme's rule returned when the row was written, so this reads a column
    where it used to compile a twelve arm `CASE` per classification row. What
    that cost is in `filing.py`, at the constant it was measured against.
    `models.Classification.sort_key` names what writes it.
    Nothing recomputes it here, which is what makes the order cheap and what
    makes a change to `filing.py` a data migration.

    **No index for this, deliberately.** `uq_classifications_instance_scheme_number`
    already leads with `(instance_id, scheme)`, which is exactly what this subquery
    narrows on, and `MAX_CLASSIFICATIONS_PER_BOOK` bounds what is left to eight
    rows. An index carrying the key as well would be a write on every heading
    to save a `min` over at most eight values.

    `nullslast` for the reason `_SERIES_ORDER` has it: a library is mostly
    unclassified until somebody enriches it, and scattering those through the
    list wherever SQLite puts NULL would make the sort look broken rather than
    partial. It covers a Book with no number in **this** scheme too, so a Dewey
    only library asked for the LCC order gets its books in one block rather than
    an error.

    **Refuses a scheme whose rule orders no shelf, at import.** Without this
    `orders_a_shelf` was a field three documents described as the mechanism and
    nothing read: giving GND a `BookSort` member and an entry in `_SHELF_SORTS`
    below would have shipped a shelf ordered by a subject vocabulary under the
    generic rule, with every test green. Two steps rather than one, because
    `BookSort` has no GND member to map; an earlier version of this sentence
    wrote `BookSort.GND` as though it did, which made the illustration an
    `AttributeError` nobody could follow. Both critic seats found the missing
    enforcement independently, and the design seat found the bad example.
    Raising here rather than in the request is deliberate, since this runs once
    while `_MULTI_COLUMN_ORDERS` is built: the failure is a broken import in
    the developer's own gate, not a 500 for a member.
    """
    rule = filing.FILING_RULES[classification_schemes.BUILT_IN[scheme].filing]
    if not rule.orders_a_shelf:
        raise ValueError(
            f"{scheme.value!r} files under the {rule.name} rule, which orders no "
            "shelf. See filing.GenericFiling for why."
        )
    lowest = (
        select(func.min(Classification.sort_key))
        .where(
            Classification.instance_id == Book.instance_id,
            Classification.scheme == scheme,
        )
        .scalar_subquery()
    )
    return (
        nullsfirst(_prefix_of_the_shelf().asc()),
        nullslast(func.coalesce(Book.call_number_key, lowest).asc()),
    )


def _prefix_of_the_shelf() -> ScalarSelect[str | None]:
    """The call number prefix of the collection a Book is filed in, as a
    correlated subquery: null for an unfiled Book and for a shelf with none.

    **Why the shelf orders lead with it** (owner, Q354): the call number
    column draws `REF 920` for a copy on the reference shelf, so it files
    among the other `REF` copies rather than among the 920s. Unprefixed first,
    since that is the main run of the shelves, then each prefix as text.

    Member only, as both shelf sorts are: `PublicBookSort` has neither, since
    the prefix is withheld from the public record. A Book on a restricted shelf
    is off every shelf that may not be told the shelf exists (`visible_to`),
    so its prefix orders nobody's listing who could not see the copy.
    A subquery rather than a join for `_shelf_order`'s reason.

    Also a held copy's call number in library mode (`held_copies_of`, owner,
    Q356): read off `seen_by_the_public`, which holds no copy on a restricted
    shelf, so a restricted shelf's prefix reaches no reader.
    """
    return (
        select(CollectionRow.call_number_prefix)
        .where(CollectionRow.id == Book.collection_id)
        .scalar_subquery()
    )


#: Which `BookSort` value asks for which scheme's shelf order.
#:
#: **Two tables meeting, and the test is what holds them together.**
#: `classification_schemes` says which built in schemes file a shelf and this
#: says how a client asks for one, and neither can derive the other: `BookSort`
#: is the API's vocabulary and a scheme is the catalogue's.
#: `tests/test_shelf.py::TestEverySortHasAnOrdering` pins that this covers
#: `classification_schemes.SHELF_SCHEMES` exactly, so a built in scheme whose
#: rule starts ordering a shelf is a failing test rather than an order nobody
#: can ask for.
_SHELF_SORTS: dict[BookSort, ClassificationScheme] = {
    BookSort.DDC: ClassificationScheme.DDC,
    BookSort.LCC: ClassificationScheme.LCC,
}

#: The sorts that need more than one column. `_SORT_CLAUSES` holds one each;
#: series needs two and a null rule, and a shelf order needs a subquery. A
#: second table rather than a special case in an `if`, so a third one is an
#: entry rather than another branch. The two tables partition `BookSort` between
#: them, which `tests/test_shelf.py` pins: a value in neither raises `KeyError`
#: on a request rather than failing a test.
_MULTI_COLUMN_ORDERS: dict[BookSort, tuple[UnaryExpression[Any], ...]] = {
    BookSort.SERIES: _SERIES_ORDER,
    **{sort: _shelf_order(scheme) for sort, scheme in _SHELF_SORTS.items()},
}


def order_for(sort: BookSort) -> tuple[UnaryExpression[Any], ...]:
    """The ordering one `sort=` value asks for, with the tie broken.

    `Book.id` last so paging is stable: two Books with the same title would
    otherwise be free to swap between pages.
    """
    clauses = _MULTI_COLUMN_ORDERS.get(sort) or (_SORT_CLAUSES[sort],)
    return (*clauses, Book.id.asc())


@dataclass(frozen=True, slots=True)
class BookFilters:
    """What `GET /api/books` was asked to narrow the listing to.

    A value rather than thirteen parameters threaded through, so the filter
    chain can be applied and tested without a router, a request or a session.
    `tests/test_shelf.py` asserts that `matching()` reads every one of them, so
    a field the API accepts and the shelf ignores is a failing test.

    **`author_ids` is resolved by the caller, and that is layering rather than
    laziness.** An author is a name inside a comma separated column, and
    deciding which spellings are one person needs the alias rows, the accent
    and punctuation folding, and the case rules that all live with the author
    code. That is an identity question, not a shelf question. What reaches here
    is its answer: the Book ids that credit line resolved to.
    """

    q: str | None = None
    status: ReadStatus | None = None
    tag_ids: Sequence[int] = ()
    ownership: OwnershipStatus | None = None
    format: BookFormat | None = None
    lending: LendingWillingness | None = None
    series: str | None = None
    #: The record's language as catalogued, any one of these codes matched
    #: whole: one language may be stored as `en` and as `eng`.
    language: Collection[str] | None = None
    author_ids: Collection[int] | None = None
    location: str | None = None
    collection_id: int | None = None
    unfiled: bool = False
    unrated: bool = False
    discuss: bool = False
    #: Harvested Books, or every other. See `BookOrigin`.
    origin: BookOrigin | None = None
    #: One harvest run's Books, `books.harvest_id`. Composes with `origin`,
    #: which it makes redundant beside `harvested` and empty beside `added`.
    harvest_id: int | None = None
    #: Exact headings, each a scheme and that scheme's own identifier.
    #:
    #: A pair rather than a string, because the number alone means nothing:
    #: `004` is computing in Dewey and is not a Library of Congress call number
    #: at all. Parsed at the edge (`dependencies.headings`), so what reaches
    #: here is already a scheme code's shape and a bounded string.
    headings: Sequence[tuple[str, str]] = ()
    #: Dewey divisions, as the three digit strings `ddc.division` produces.
    ddc_divisions: Sequence[str] = ()
    #: Owned copies nobody has confirmed a label of this kind printed for:
    #: the selection that ends a cataloguing session in one print job.
    no_label: LabelKind | None = None
    #: Leave out a vendor record set's licensed Books: Home's default listing
    #: while the admin keeps them off it (owner Q383). `routers/books.list_books`
    #: sets it, and never beside an ownership filter, which asks for itself.
    without_record_sets: bool = False
    #: Only the titles with a copy in now: see `Shelf._with_a_copy_in`.
    copy_in: bool = False

    def narrowed_past_the_term(self) -> bool:
        """Whether anything but `q` narrows the listing, so an empty answer may
        be the filter's doing rather than the term's (`tallies.count_search`).

        Every field but `q` is read, so a filter added later is read too. An
        empty collection reads as unset: a field whose empty value narrows to
        nothing (`author_ids` resolved to no Book) is only ever set by the
        signed in listing, which counts no search.
        """
        return any(getattr(self, each.name) for each in fields(self) if each.name != "q")


#: How many distinct headings the facet list will offer.
#:
#: A bound on the response rather than on the library: a book keeps every
#: heading it carries and shows them all, and this decides only how many the
#: filter panel offers to pick from. See `Shelf._heading_counts` for the
#: measurement.
#:
#: 500 because the panel is a list of chips and nobody reads a thousand of
#: them, and because at 120 characters a heading that is about 60 KB, which is
#: the same order as the listing payload beside it.
MAX_HEADING_FACETS = 500


@dataclass(frozen=True, slots=True)
class Outbound:
    """Books that may leave this deployment, and the only rows a serialiser for a
    stranger will accept.

    **The rule is "never sent", not "never shown".** A private Book is one this
    household does not publish, and "never shown" would put a copy of that rule
    in every client anybody ever writes against this API, including clients this
    project does not control. "Never sent" is a property of the payload, so it
    can be enforced where the payload is built.

    `Shelf.outbound_page` and `Shelf.outbound_first` are the two ways to a value
    of this type, and both refuse every Shelf but the public one
    (`Shelf._refuse_a_viewer`): a member's, which has a viewer, and the
    library's own, which has none but holds restricted copies. The public one,
    `seen_by_the_public`, has no ownership arm and no restricted copy, so
    **there is no input any caller can supply that puts a private Book in one**.
    That is the same construction argument `seen_by_the_public` makes, one step
    further out: the shelf makes the rows safe, and this makes them stay safe
    after the query has returned.

    **`__post_init__` refuses a caller outside this module, so those two are the
    only two constructions.** A name based rule cannot say that: an *empty* `Outbound` is a
    call away (`outbound_page(0, 0)`), and `dataclasses.replace(empty,
    books=...)`, `copy.replace(...)` and `type(empty)(...)` then mint one holding
    any rows at all, naming the type nowhere. Measured: all three passed mypy and
    both shelf guards, and only the route sweep noticed.

    **The frame is read at depth two, and depth one is the trap.** A dataclass's
    generated `__init__` executes with *this* module's globals whatever calls it,
    so a check one frame up sees `shelf` for every caller and refuses nothing. Two
    frames up is the caller: `shelf` for the two methods below, `dataclasses` for
    both `replace` spellings, and the offender's own module for everything else.
    `tests/test_shelf.py::TestOnlyTheShelfCanMintOne` drives all four.

    CPython only, and this backend is pinned to CPython 3.14. **It refuses
    constructions and nothing else**: `__new__` with `object.__setattr__`,
    `copy.deepcopy` and `pickle` all rebuild an instance without running
    `__init__`, so none of them reaches this check. Named rather than closed,
    which is this module's standard for a way round: none is a shape anybody
    arrives at by accident, and a caller doing it has written the words.

    `tests/test_shelf.py::TestOnlyTheShelfSaysWhatMayLeave` is the second half
    and is not made redundant by this: it fails in CI on a construction that is
    merely *written*, where this one fails only when the line is reached.

    **What the old arrangement accepted.** `books_to_public_out` took a
    `Sequence[Book]`, so `books_to_public_out(Shelf.seen_by(db, alice).all())`
    type checked, ran, and published Alice's private Books through
    `PublicBookOut` with nothing red anywhere. Only a reviewer stood between
    that and a deployment.

    **`marc.stream` deliberately still takes plain records**, because it
    serialises a member's own shelf for that member. This type does not mean
    "serialised", it means "addressed to somebody this deployment cannot name".
    `docs/data-model.md` §A private book never leaves the deployment argues it.

    Iterable and sized, so a caller writes `for book in outbound` and
    `if not outbound` rather than reaching for the tuple.
    """

    books: tuple[Book, ...]

    def __post_init__(self) -> None:
        # Depth two, never one: see the class docstring for what depth one
        # answers and why it refuses nothing. Removing this check makes every
        # sentence above it false and is caught by `TestOnlyTheShelfCanMintOne`.
        # Too shallow a stack raises `ValueError` from `_getframe` rather than
        # returning, which is a refusal too, so both failure modes deny.
        if sys._getframe(2).f_globals.get("__name__") != __name__:
            raise TypeError(
                "An Outbound says its rows came off the public shelf, which "
                "is a fact only this module can establish. Ask "
                "Shelf.seen_by_the_public(db).outbound_page(...) or "
                ".outbound_first() for one."
            )

    def __iter__(self) -> Iterator[Book]:
        return iter(self.books)

    def __len__(self) -> int:
        return len(self.books)


@dataclass(frozen=True, slots=True)
class HeadingCount:
    """One distinct heading on a shelf, and how many Books carry it."""

    #: The code as stored. Any row of `classification_schemes` may be one.
    scheme: str
    number: str
    label: str | None
    #: What this heading asserts, null where no record ever said.
    #:
    #: **`str | None` rather than the enum, because that is what the column
    #: hands back**, as `scheme` beside it is. Coercing here would be the one place that raises on a value
    #: `ck_classifications_kind` did not exist to refuse when the row was
    #: written; `HeadingFacetOut` types the field and is where the coercion
    #: belongs.
    #:
    #: **Not resolved to `subject` here**, though this is a derived view and
    #: could be. The book's own headings go out nullable, so resolving it on
    #: this one endpoint would give one field two shapes and every client two
    #: rules for reading it. The fallback has one home on each side:
    #: `classifications.kind_of` and the client's `headingKind`.
    kind: str | None
    book_count: int


@dataclass(frozen=True, slots=True)
class DivisionCount:
    """One Dewey division on a shelf, and how many Books fall in it."""

    division: str
    book_count: int


@dataclass(frozen=True, slots=True)
class HeldCopy:
    """One copy the library holds: which, of what, where it stands, if anywhere,
    and its call number: its shelf's prefix and its own number, each null for
    none. The call number is a reader's in library mode (owner, Q356), read
    off the same public, held copy as the place, so it tells nobody of a copy
    they could not already see."""

    id: int
    instance_id: int
    location: str | None
    prefix: str | None = None
    call_number: str | None = None


def held_copies_of(db: Session, instance_ids: Collection[int]) -> list[HeldCopy]:
    """The copies of these titles the library holds, in id order.

    **The one answer to "is it in"**, read by both doors a reader meets in
    library mode: `VisitBookOut`'s counts and places, and public availability,
    so the station and the internet cannot tell one reader two things about
    one title. Which copies those are is `_a_held_copy`; the titles the copy
    in filter keeps read the same clause. Open loans are the caller's: a held
    copy on loan is still held. One SELECT, through `seen_by_the_public`.
    """
    rows = (
        Shelf.seen_by_the_public(db)
        .where(Book.instance_id.in_(instance_ids), _a_held_copy())
        .select(
            Book.id, Book.instance_id, Book.location, _prefix_of_the_shelf().label("prefix"), Book.call_number
        )
        .order_by(Book.id)
    )
    return [
        HeldCopy(row.id, row.instance_id, row.location, row.prefix, row.call_number) for row in rows.all()
    ]


def _a_held_copy(copy: type[Book] | AliasedClass[Book] = Book) -> ColumnElement[bool]:
    """Whether a Book is a copy the library holds, as a clause.

    **Public and owned, in any format** (owner, Q65 of ticket 825): a printed
    book, an ebook and an audiobook, a disc or a file, are all stock the
    library lends or hands out. Not `unknown`, which nobody checked, nor
    `not_owned`, a wishlist row or a borrowed book the library does not hold,
    nor `withdrawn`, taken out of stock. Private, so no query outside this
    module composes it: `held_copies_of` and `Shelf._with_a_copy_in` are its
    two readers.

    **Public whoever asks**, so a private copy is neither counted nor placed:
    it would otherwise tell a stranger it exists.
    """
    return and_(*_public_criteria(copy), copy.ownership == OwnershipStatus.OWNED)


def _public_criteria(book: type[Book] | AliasedClass[Book] = Book) -> tuple[ColumnElement[bool], ...]:
    """`Shelf.seen_by_the_public`'s predicate, one home for its builder and
    for `Shelf.public_columns`, and over a copy for `_a_held_copy`.

    Written out rather than composed from `visible_to`, because composing it
    is exactly what cannot be done: this is that predicate with its second
    disjunct removed, not that predicate with an argument. `.is_(False)`,
    never `not Book.is_private`, which evaluates the Column's Python
    truthiness and matches every row.

    **And the restricted arm with its admin branch removed**, the same way:
    a copy on a restricted shelf is never public (`models.outside_restricted`),
    so the Lectern, public availability, SRU, OAI and the channels never count
    or name one.

    **And a vendor's record set only once the library published it** (ticket
    896, owner Q381): a set Book is public and nobody's by its own CHECK, so
    without this arm every licensed record would reach the catalogue the
    moment it was loaded. Staff see it all the same: `visible_to` has no such
    arm.
    """
    return (
        book.deleted_at.is_(None),
        book.is_private.is_(False),
        outside_restricted(book),
        _outside_sets_closed_at(book, RecordSet.published),
    )


def _outside_sets_closed_at(
    book: type[Book] | AliasedClass[Book], switch: InstrumentedAttribute[bool]
) -> ColumnElement[bool]:
    """Whether a Book belongs to no record set, or to one whose `switch` is on.

    `outside_restricted`'s shape: `NOT IN` over a subquery of a NOT NULL key,
    so no null in the list turns the test unknown, and the closed sets are
    few, so the list is short.
    """
    closed = select(RecordSet.id).where(switch.is_(False))
    return or_(book.record_set_id.is_(None), book.record_set_id.not_in(closed))


def _door_criteria(door: PublicDoor) -> tuple[ColumnElement[bool], ...]:
    """`Shelf.seen_over`'s predicate: the public one first, then the set arm
    for `door`, one home for its builder and for `Shelf.public_columns`."""
    return (*_public_criteria(), _outside_sets_closed_at(Book, _door_switch(door)))


#: The key `join_station` leaves on a request's Session.
_STATION = "endpaper_station"


def join_station(db: Session, station_id: int) -> None:
    """Mark `db` as a joined station's: every Shelf built on it from now on
    reads the member's own Private Books as absent.

    **On the Session, not as a keyword at each call site** (owner, Q10 of
    ticket 26: a station is a shared device at a counter). A request has one
    Session, which FastAPI caches across its dependencies, and every Shelf is
    built on it, so a route, a helper three calls deep and a serialiser all
    narrow without being told. A keyword threaded through them leaked the first
    time one was missed: the copy count on every Book a station received.
    `auth._station_user` is the one caller; removed, a station sees every
    Private Book its member does, with a 200.
    """
    db.info[_STATION] = station_id


def joined_station(db: Session) -> int | None:
    """The station `join_station` marked `db` with, or None for a member's own session."""
    station = db.info.get(_STATION)
    return station if isinstance(station, int) else None


def _at_the_station(
    db: Session, criteria: tuple[ColumnElement[bool], ...]
) -> tuple[ColumnElement[bool], ...]:
    """`criteria`, and on a joined station's Session the viewer's own Private Books left out.

    One more criterion rather than a second predicate, so the viewer's rule
    still applies whole: this can only take Books away.
    """
    if joined_station(db) is None:
        return criteria
    return (*criteria, Book.is_private.is_(False))


def _shelved(db: Session) -> Query[Book]:
    """Every Book with its instance, joined once, before any predicate.

    **Inner and by construction**, because a Book's description is its
    instance's: `Book.title` compiles to `instances.title`, so a narrowing or a
    sort over it needs this join, and a query without it is a cartesian product
    with a wrong count. `contains_eager` fills `Book.instance` from this join,
    so its own joined load does not add a second one.
    """
    return db.query(Book).join(Book.instance).options(contains_eager(Book.instance))


@dataclass(frozen=True, slots=True)
class Borrower:
    """A patron a shelf is built for: `Shelf.lent_to_patron`'s and `Shelf.held_for_patron`'s viewer.

    **A type of its own, never the patron's id in the member's slot.** A Shelf
    carrying an `int` reads it as a member's id, so a patron's id there would
    narrow by the reading state of whichever member holds the same number. Not
    None either, which is the public's and may mint an `Outbound`.
    """

    patron_id: int


class Shelf:
    """The Books one Member may see, narrowed but not yet read.

    Immutable: every narrowing returns a new Shelf, so a half-built one cannot
    be handed to two callers and mutated by one of them. The viewer is carried
    rather than re-passed, because a narrowing that took a viewer could be
    given a different one than the query was built for.

    **A Shelf may have no viewer at all**, which is what
    `seen_by_the_public` builds, and the library's own two shelves
    (`of_the_library`). `_viewer` rather than `_viewer_id` is what the
    two per-member narrowings read, and it raises rather than returning None:
    see its docstring for what the silent version answered. Only the public
    shelf may hand rows to an outbound payload (`_refuse_a_viewer`), and the
    library's shelves hand out no Book at all, only counts (`_refuse_rows`).
    """

    __slots__ = ("_criteria", "_db", "_joined", "_may_leave", "_query", "_viewer_id")

    def __init__(
        self,
        db: Session,
        query: Query[Book],
        viewer_id: int | Borrower | None,
        criteria: tuple[ColumnElement[bool], ...],
        joined: bool = False,
        *,
        may_leave: bool = False,
    ) -> None:
        # Private by convention and by the absence of any other caller: the
        # class methods below are the only ways in, and they are what
        # applies the predicate. A caller that builds one of these directly has
        # already decided to write its own privacy rule.
        self._db = db
        self._query = query
        # `int | None`, and None means there is no viewer rather than a viewer
        # whose id is unknown. Widened here and nowhere else: `seen_by` and
        # `trashed_by` still take a plain `int`, so no existing call site
        # loosens. See `seen_by_the_public` for why a sentinel id was refused.
        self._viewer_id = viewer_id
        # Kept beside the query rather than read back off it with
        # `Query.whereclause`, which returns the WHERE and **not** the FROM.
        # `select()` rebuilds a query from these, so reading them back would
        # have dropped the outer join `_with_read_status` adds and silently
        # widened the result. `_joined` is why it refuses instead.
        self._criteria = criteria
        self._joined = joined
        # Whether rows off this shelf may leave the deployment: true of
        # `seen_by_the_public` alone, and carried by every narrowing. Not read
        # off `_viewer_id`, because the library's own shelves have no viewer
        # either and hold copies on restricted shelves the public never sees.
        self._may_leave = may_leave

    @classmethod
    def seen_by(cls, db: Session, viewer_id: int) -> Self:
        """The Books on the shelf that this Member may see.

        Public Books, plus their own Private ones, minus anything trashed. **On
        a joined station's Session their own Private ones are left out too**
        (`join_station`).
        """
        criteria = _at_the_station(db, (visible_to(viewer_id),))
        return cls(db, _shelved(db).filter(*criteria), viewer_id, criteria)

    @classmethod
    def at_the_desk(cls, db: Session, viewer_id: int) -> Self:
        """`seen_by` without a joined station's narrowing: the one way past it.

        **For the station's desk return alone** (`routers/loans._returnable`),
        which takes back a private copy the member lent, since refusing it
        would strand the book out (owner, Q10 of ticket 26). A named way in
        rather than a keyword on `seen_by`, so
        `tests/test_shelf.py::test_the_named_ways_past_a_viewer_have_the_callers_they_claim`
        counts its callers and a second one is a decision rather than an edit.
        On a member's own session it is `seen_by`.
        """
        criteria = (visible_to(viewer_id),)
        return cls(db, _shelved(db).filter(*criteria), viewer_id, criteria)

    @classmethod
    def trashed_by(cls, db: Session, viewer_id: int) -> Self:
        """The mirror image: the deleted Books this Member may see.

        **This Member's own trashed Books and every Member's trashed public
        ones**, which is `in_trash_for` and is stated in full there. The name
        reads as an ownership test and is not one: nothing records who deleted
        a row.

        A separate way in rather than a flag, for the reason `in_trash_for` is
        a separate function from `visible_to`: a predicate that sometimes means
        "on the shelf" and sometimes means "in the trash" depending on an
        argument is one a caller can get backwards, and getting it backwards
        here would show every deleted Book in the Library.
        A joined station's Session narrows it as it does `seen_by`.
        """
        criteria = _at_the_station(db, (in_trash_for(viewer_id),))
        return cls(db, _shelved(db).filter(*criteria), viewer_id, criteria)

    @classmethod
    def seen_by_the_public(cls, db: Session) -> Self:
        """The Books a reader with no account may see: on the shelf and public.

        **No ownership arm at all**, and that absence is the whole design.
        `visible_to(viewer_id)` is `deleted_at IS NULL AND (is_private IS false
        OR added_by_user_id = :viewer)`, and a public reader has no id to put
        in that second disjunct. Two other shapes were available and both were
        refused, 2026-08-28:

        * **A sentinel id** (`0`, `-1`). `added_by_user_id == 0` is a real
          comparison against a real column, so it is safe only while no account
          holds that id, and nothing enforces that. The leak is silent and
          answers 200.
        * **`visible_to(user_id: int | None)` with a branch inside it.** That
          loosens the type at every call site to serve one caller, and a `None`
          arriving somewhere by accident becomes a silent mode change.

        This one is safe **by construction** rather than by invariant: there is
        no value any input can take that makes a Private Book match, because
        the clause that could match one is not in the query. It fails safe in
        the other direction too, since an authenticated request wrongly routed
        through here sees **less** than it should, never more.

        It goes through the Shelf, so `TestTheShelfIsTheOnlyWayIn` keeps
        holding with no exemption and no allowlist entry. The property the rest
        of it rests on is pinned separately, by
        `tests/test_shelf.py::TestThePublicShelfHasNoOwnershipArm`.

        Nothing here decides whether the catalogue is published: that is
        `settings_store.public_catalogue_is_published`, and the router is what
        asks. This answers only which rows a public reader may be shown.
        """
        criteria = _public_criteria()
        return cls(db, _shelved(db).filter(*criteria), None, criteria, may_leave=True)

    @classmethod
    def seen_over(cls, db: Session, door: PublicDoor) -> Self:
        """`seen_by_the_public`, less the record sets closed at `door`.

        **What SRU and OAI hand out**, and what a harvest tombstone is settled
        against (`harvest._public_ids`). A narrowing of the public shelf and
        never a second rule beside it: the public criteria come first, so a
        door can only see less than the catalogue. A Book in no set is on
        every door's shelf exactly when it is on the public one.
        """
        criteria = _door_criteria(door)
        return cls(db, _shelved(db).filter(*criteria), None, criteria, may_leave=True)

    @classmethod
    def of_the_library(cls, db: Session) -> Self:
        """Every library copy of any ownership, wanted and withdrawn included, on any shelf; none private.

        **What a library statistic counts** (`analytics.py`), and the one
        viewerless shelf that is not the public one. `seen_by` will not do,
        since it admits its viewer's own private Books, and `seen_by_the_public`
        drops the copies on a restricted shelf, which are the library's stock
        all the same. A count has no reader to apply either to: the month end
        ticker runs for nobody, as the prune does. Whether a member's count
        may include the restricted copies is the caller's
        (`analytics._for_the_reader`).

        **No ownership narrowing**, unlike `_a_held_copy`: a metric that means
        owned stock says so itself.

        **It hands out counts, never a Book.** It holds restricted copies, so
        `all`, `limited`, `first` and `page` refuse it (`_refuse_rows`), as
        `outbound_page` and `outbound_first` do, and the two per member
        narrowings refuse it for having no viewer. **`select` stays open**,
        since every count is built on it, so a caller selecting a column of
        rows off it has written the words. Its callers are counted in
        `tests/test_shelf.py`, so a second reader is a decision rather than an
        edit.
        """
        criteria = (Book.deleted_at.is_(None), Book.is_private.is_(False))
        return cls(db, _shelved(db).filter(*criteria), None, criteria)

    @classmethod
    def trashed_of_the_library(cls, db: Session) -> Self:
        """The mirror image: the library's own copies in the trash, of any ownership.

        For a figure about something that happened to a copy since trashed,
        such as a loan issued in the period: the issue happened whatever became
        of the copy. A separate way in, for `trashed_by`'s reason. A private
        Book is in neither, so it counts nowhere (`circulation_months`' rule).
        """
        criteria = (Book.deleted_at.is_not(None), Book.is_private.is_(False))
        return cls(db, _shelved(db).filter(*criteria), None, criteria)

    @classmethod
    def lent_to_patron(cls, db: Session, patron_id: int) -> Self:
        """The Books lent to this patron and not yet forgotten, for that patron alone.

        **The one way a private title reaches a screen not signed in as its
        member** (ticket 826): a copy in the patron's hands is not disclosed to
        them by its title, as their overdue mail already names it
        (`notifications.due_for_patrons`). So no privacy arm and no trashed arm:
        a copy trashed while out is still on their card, and the caller says
        "a removed item" for it. The rows are the patron's own by the loan,
        which is the whole predicate; a caller joining `loans` must narrow
        the join to this patron too, or it reads the other loans of each copy
        (`lending.Loans.lent_to_patron`).

        Its viewer is a `Borrower`, so neither member narrowing nor an
        `Outbound` can be had from it.
        """
        lent = select(Loan.id).where(Loan.book_id == Book.id, Loan.loaned_to_patron_id == patron_id)
        criteria = (lent.correlate(Book).exists(),)
        return cls(db, _shelved(db).filter(*criteria), Borrower(patron_id), criteria)

    @classmethod
    def held_for_patron(cls, db: Session, patron_id: int) -> Self:
        """The copies of every title this patron holds a place for, open or closed, for that patron alone.

        **What names a title on the patron's Waiting list** (ticket 843,
        design section 7). The patron named the title through a public copy,
        so it stays named whatever later happens to its copies: no privacy arm
        and no trashed arm, as `lent_to_patron` has none. The rows are the
        patron's own by the hold, which is the whole predicate; a caller
        reading `holds` must narrow it to this patron too
        (`lending.awaited_by`), or it reads other patrons' places.

        Its viewer is a `Borrower`, so neither member narrowing nor an
        `Outbound` can be had from it.
        """
        held = select(Hold.id).where(Hold.instance_id == Book.instance_id, Hold.patron_id == patron_id)
        criteria = (held.correlate(Book).exists(),)
        return cls(db, _shelved(db).filter(*criteria), Borrower(patron_id), criteria)

    @classmethod
    def charged_to_patron(cls, db: Session, patron_id: int) -> Self:
        """The copies of the loans this patron's fees are for, for that patron alone.

        **What titles a fee on the patron's own record** (ticket 831, design
        section 8). A fee for a late or lost copy names the copy the patron
        had in hand, private or since trashed, as `lent_to_patron` does, and
        the caller says "a removed item" for a trashed one. A forgotten loan
        stays here while its fee is unsettled, since a settled fee alone loses
        its loan (`lending.forget_settled_fees`). The rows are the patron's own
        by the fee, which is the whole predicate; a caller joining `fees` must
        narrow the join to this patron too, or it reads other patrons' fees on
        the same copy.

        Its viewer is a `Borrower`, so neither member narrowing nor an
        `Outbound` can be had from it.
        """
        charged = (
            select(Fee.id)
            .join(Loan, Loan.id == Fee.loan_id)
            .where(Loan.book_id == Book.id, Fee.patron_id == patron_id)
        )
        criteria = (charged.correlate(Book).exists(),)
        return cls(db, _shelved(db).filter(*criteria), Borrower(patron_id), criteria)

    @staticmethod
    def public_columns(door: PublicDoor) -> tuple[ColumnClause[Any], ...]:
        """The columns deciding whether a Book is on `door`'s shelf (`seen_over`).

        Read off the criteria that build it rather than listed, so a writer
        asking whether a change could move a Book in or out of what a door
        hands out (`harvest.py`, for OAI) never holds a second spelling of the
        rule. A door's criteria hold the public shelf's whole, so a column
        moving a Book in or out of the catalogue is among them. A tuple
        rather than a set: a column's `==` builds an expression. Static, as
        it builds no Shelf: the classmethods are the constructors, and
        `tests/test_shelf.py` classifies every one of them by its viewer. A
        criterion written as text names no column and goes unwatched.

        **Columns of `collections` and `record_sets` too**, read inside the
        restricted arm's and the set arms' subqueries: marking a shelf or
        flipping a set's switch moves every Book on it, and `harvest.watched`
        watches those on the Collection and RecordSet rows.
        """
        return tuple(
            element
            for criterion in _door_criteria(door)
            for element in visitors.iterate(criterion)
            if isinstance(element, ColumnClause)
        )

    @property
    def _viewer(self) -> int:
        """The Member this shelf was built for, or a refusal.

        The two per-member narrowings below read this rather than
        `_viewer_id`, and the difference is not defensiveness. With no viewer,
        `UserBook.user_id == None` compiles to `IS NULL`: the outer join in
        `_with_read_status` then matches nothing, so `status=unread` returns
        the **whole** public catalogue and every other status returns nothing,
        with no error anywhere. A wrong answer, not a failure.
        """
        if self._viewer_id is None or isinstance(self._viewer_id, Borrower):
            raise ValueError(
                "This shelf has no viewer who is a member, so it cannot be narrowed by one "
                "member's reading state. A public reader and a patron have none."
            )
        return self._viewer_id

    def where(self, *criteria: ColumnElement[bool]) -> Shelf:
        """This shelf, narrowed further. The predicate is already on it.

        **Criteria must be over `Book`.** A clause naming another table adds it
        to the FROM of a query that joins nothing, which is the same cartesian
        product `select()` documents, on the more used method:
        `where(UserBook.rating > 3)` compiles to `FROM books, user_books`.
        Anything reaching another table wants `select()` with an explicit join,
        or a correlated exists, which is what `_unrated` and
        `_offered_for_discussion` are.
        """
        return Shelf(
            self._db,
            self._query.filter(*criteria),
            self._viewer_id,
            self._criteria + criteria,
            self._joined,
            may_leave=self._may_leave,
        )

    def matching(self, filters: BookFilters) -> Shelf:
        """This shelf, narrowed by everything `GET /api/books` was asked for.

        The whole chain in one place rather than inlined in a route handler,
        which is where it was and where three of these clauses carried a
        paragraph of reasoning that nothing but that handler could reach.
        """
        shelf = self._narrowed_by_columns(filters)
        if filters.q:
            shelf = shelf._searching(filters.q)
        if filters.copy_in:
            shelf = shelf._with_a_copy_in()
        return shelf._narrowed_by_reading(filters)._narrowed_by_subject(filters)

    def _narrowed_by_columns(self, filters: BookFilters) -> Shelf:
        """Narrowed by the filters that read a column of `books` alone."""
        # A filter that branches goes into a helper beside this one, so the
        # method stays far enough under the CRAP bound that a small drop in
        # its coverage cannot red a merged gate.
        shelf = self._narrowed_by_exact_values(filters)
        if filters.language:
            shelf = shelf.where(Book.language.in_(filters.language))
        if filters.unfiled:
            shelf = shelf.where(Book.collection_id.is_(None))
        shelf = shelf._narrowed_by_origin(filters)
        if filters.no_label is not None:
            # Owned only: the label doors refuse every other copy (`labels.layout`),
            # so a wanted book listed here could never leave the list. An owned copy
            # with no accession number yet stays listed for an item label on
            # purpose: it needs the number first, which the print dialog offers.
            printed_at = getattr(Book, LABEL_PRINTED_AT[filters.no_label])
            shelf = shelf.where(Book.ownership == OwnershipStatus.OWNED, printed_at.is_(None))

        # One id is one bound parameter, and SQLite has a ceiling on those:
        # `SQLITE_LIMIT_VARIABLE_NUMBER`, measured per environment rather than
        # assumed, is **250,000** in the shipped image (SQLite 3.53.2) and in
        # the container the suites run in, which CI and the repository's test
        # runner pin to one digest (3.51.2). Every runtime that runs the suite
        # therefore agrees with production, and the suite can reach the
        # boundary production has.
        #
        # The one place that differs is a bare `uv run` on a developer's
        # machine: SQLite 3.50.4, **32,766**. The suites are not run there
        # anyway, but it is worth the sentence, because a
        # debugging session on this query can raise `OperationalError` at
        # 32,767 rows for a clause neither CI nor production would refuse, and
        # the obvious conclusion from that is the wrong one.
        #
        # Against a Library catalogue of a few thousand Books, of which one
        # author holds a fraction, every one of these numbers is far away. If
        # that stops being true the fix is a temporary table, not a bigger IN.
        if filters.author_ids is not None:
            shelf = shelf.where(Book.id.in_(filters.author_ids))
        return shelf

    def _narrowed_by_exact_values(self, filters: BookFilters) -> Shelf:
        """Narrowed to each column equal to the value asked for, where one was."""
        # `Any` columns: `series_name` and `language` are the instance's, through a hybrid.
        exact: tuple[tuple[Any, object], ...] = (
            (Book.collection_id, filters.collection_id),
            (Book.ownership, filters.ownership),
            (Book.format, filters.format),
            (Book.lending, filters.lending),
            (Book.series_name, filters.series),
            (Book.location, filters.location),
            (Book.harvest_id, filters.harvest_id),
        )
        shelf = self
        for column, value in exact:
            if value is not None:
                shelf = shelf.where(column == value)
        return shelf

    def _narrowed_by_origin(self, filters: BookFilters) -> Shelf:
        """Narrowed to the harvested or the hand added Books, or not at all, and
        without a record set's Books where asked."""
        shelf = self.where(Book.record_set_id.is_(None)) if filters.without_record_sets else self
        if filters.origin is BookOrigin.HARVESTED:
            return shelf.where(Book.harvest_id.is_not(None))
        if filters.origin is BookOrigin.ADDED:
            return shelf.where(Book.harvest_id.is_(None))
        return shelf

    def _searching(self, text: str) -> Shelf:
        """Narrowed to the Books whose title, author, ISBN or contents note
        contains `text`, or, on a member's shelf, a copy's own call number."""
        # **Escaped, and the escape character declared.** A reader searching
        # for `100%` means the four characters, and an unescaped `%` in a
        # LIKE pattern means "anything", so unescaped that search would match
        # every title containing `100`. `_` is the same bug one character wide.
        #
        # SQLite has no default LIKE escape, so `escape=` is not optional
        # here: without it a `\%` in the pattern is a literal backslash
        # followed by a wildcard, which is the bug again with an extra
        # character. `sru.py` states the same rule at `_LIKE_ESCAPE` and
        # this is the same escape, spelled once per module because a shared
        # helper would put a search detail in a module neither owns.
        #
        # Found by the SRU work, which needed the rule for its own masks
        # and noticed this door had never had it. It is a wrong answer
        # rather than a denial of service: measured on SQLite, a pattern of
        # 400 alternating masks over 200 rows costs the same as five.
        like = f"%{_like_escaped(text)}%"
        # The contents note too (owner, Q365): a reader looking for one story
        # in an anthology types it into the one search box. `sru.py`'s bare
        # term searches the same columns, at `sru._ANYWHERE`.
        searched: list[Any] = [Book.title, Book.author, Book.isbn, Book.contents_note]
        # **A member's shelf alone searches a copy's own call number** (owner,
        # Q355). `BookFilters.q` is shared with the public catalogue and the
        # visit page, which show a held copy's number in library mode and
        # nothing else's; a search there would read every public row, wanted,
        # withdrawn and unowned copies included, so a stranger could probe a
        # number those pages never show one query at a time. Keyed on the
        # viewer being a member, so the public shelf, which has none, and a
        # patron's never reach it. `tests/routers/test_public.py` pins the
        # public half.
        if isinstance(self._viewer_id, int):
            searched.append(Book.call_number)
        return self.where(or_(*(column.ilike(like, escape="\\") for column in searched)))

    def _narrowed_by_reading(self, filters: BookFilters) -> Shelf:
        """Narrowed by this viewer's own reading state, rating and offers to talk."""
        shelf = self
        if filters.status is not None:
            shelf = shelf._with_read_status(filters.status)
        if filters.unrated:
            shelf = shelf._unrated()
        if filters.discuss:
            shelf = shelf._offered_for_discussion()
        return shelf

    def _narrowed_by_subject(self, filters: BookFilters) -> Shelf:
        """Narrowed by tags, headings and Dewey divisions."""
        shelf = self
        for tag_id in filters.tag_ids:
            shelf = shelf.where(Book.tags.any(Tag.id == tag_id))

        # **Headings narrow, divisions widen, and the two are deliberately not
        # the same operator.**
        #
        # A heading is ANDed, one clause each, exactly as a tag is: asking for
        # "Mental health" and "Stress management" together means the Books
        # carrying both, and that is what selecting two chips in a filter panel
        # has always meant here.
        #
        # A division is ORed, and the reason is what a division *is*. It is a
        # shelf location, and a Book has essentially one, so ANDing two of them
        # returns only the Books carrying two Dewey numbers that fall in
        # different divisions: a question nobody means to ask. A browse facet
        # whose every multiple selection returns the empty set is worse than one
        # that disagrees with the filter beside it. Argued in
        # `docs/decisions.md`.
        for scheme, number in filters.headings:
            shelf = shelf.where(
                Instance.classifications.any(
                    (Classification.scheme == scheme) & (Classification.number == number)
                )
            )

        if filters.ddc_divisions:
            shelf = shelf.where(
                Instance.classifications.any(
                    (Classification.scheme == ClassificationScheme.DDC)
                    & _looks_like_a_notation(Classification.number)
                    & _division_key(Classification.number).in_(
                        [division[:2] for division in filters.ddc_divisions]
                    )
                )
            )

        return shelf

    def _with_read_status(self, status: ReadStatus) -> Shelf:
        """Narrowed to the Books this viewer has put in one reading state."""
        query = self._query.join(
            UserBook,
            (UserBook.book_id == Book.id) & (UserBook.user_id == self._viewer),
            isouter=True,
        )
        if status is ReadStatus.UNREAD:
            # A Book with no row has never been touched, which is unread.
            query = query.filter(or_(UserBook.status == ReadStatus.UNREAD, UserBook.id.is_(None)))
        else:
            query = query.filter(UserBook.status == status)
        # `joined=True`, which is what makes `select()` refuse rather than
        # rebuild this narrowing without its outer join and quietly return
        # every Book again.
        return Shelf(self._db, query, self._viewer_id, self._criteria, joined=True, may_leave=self._may_leave)

    def _unrated(self) -> Shelf:
        """Narrowed to the Books this viewer has not rated.

        A separate correlated exists rather than reusing the read status join:
        that join is conditional, and depending on it here would make this
        filter silently do nothing whenever no status filter was sent.

        `correlate(Book)` is load bearing. When the status filter **has** added
        its own UserBook join, SQLAlchemy otherwise auto-correlates UserBook
        out of this subquery too, leaving it with no FROM clause at all and
        raising rather than filtering. Naming the one table to correlate
        against keeps UserBook inside the subquery where it belongs.
        """
        rated = (
            self._db.query(UserBook.id)
            .filter(UserBook.book_id == Book.id, UserBook.user_id == self._viewer)
            .filter(UserBook.rating.isnot(None))
            .correlate(Book)
        )
        return self.where(~rated.exists())

    def _offered_for_discussion(self) -> Shelf:
        """Narrowed to the Books somebody has offered to talk about.

        **Anybody's** flag, not the viewer's, which is the same choice
        `discuss_with` on the payload makes and for the same reason: the filter
        has to select exactly the Books that carry the marker the grid draws,
        or pressing it hides half of them.

        `correlate(Book)` for the reason spelled out on `_unrated`: with a
        status filter also in play, SQLAlchemy would otherwise pull UserBook
        out of this subquery and leave it with no FROM clause.
        """
        offered = (
            self._db.query(UserBook.id)
            .filter(UserBook.book_id == Book.id)
            .filter(UserBook.wants_to_discuss.is_(True))
            .correlate(Book)
        )
        return self.where(offered.exists())

    def _with_a_copy_in(self) -> Shelf:
        """Narrowed to the Books whose title has a copy in now.

        **Any copy of the title, not this Book**: a reader asks whether the
        library has the book in, and `VisitBookOut.copies_in` answers the same
        question per row, so the filter keeps exactly the rows showing a
        count above nought. The copy is one `_a_held_copy` counts, the public
        predicate applied to it whoever is viewing, so a private copy never
        keeps a title in the list it would otherwise leave: the filter would
        then say it exists. Neither lent nor put aside for a pickup.

        Whether a copy is out is `lending.out_now`'s, read at this request's
        clock, so lent and put aside keep one home. Imported here, not at the
        top: `lending.py` imports this module.

        `correlate(Book)` for the reason `_unrated` gives: the copy is a
        second `books` in the FROM, and SQLAlchemy would otherwise correlate
        it out of its own subquery.
        """
        from lending import out_now

        now = datetime.now(UTC).replace(tzinfo=None)
        copy = aliased(Book)
        held = (
            select(copy.id)
            .where(copy.instance_id == Book.instance_id, _a_held_copy(copy), ~out_now(copy, now))
            .correlate(Book)
        )
        return self.where(held.exists())

    def one_per_title(self) -> Shelf:
        """Narrowed to one Book per title: of each title's copies on this
        shelf, as narrowed so far, the lowest id the library holds, or the
        lowest id when it holds none.

        **For the catalogue a reader browses** (owner, Q63 of ticket 825): a
        title the library holds five of is one entry, and `count()`, so a
        page's `total`, counts titles. Narrow first: the one chosen is among
        the rows the filters kept, so `format=ebook` answers with the ebook
        copy, and on the public shelf a private copy is never chosen. The
        copies behind the row are the serialiser's (`held_copies_of`).

        **A held copy first** (`_a_held_copy`), because the row shows its own
        format and tags: a withdrawn or wishlist copy with a lower id would
        otherwise list a held ebook as the hardback the library gave away.

        A derived table rather than a correlated `NOT EXISTS` over a lower id
        sibling, because the sibling would have to repeat every criterion on
        this shelf over an alias; `select()` rebuilds them as they stand.
        """
        held_first = func.min(case((_a_held_copy(), Book.id)))
        firsts = (
            self.select(func.coalesce(held_first, func.min(Book.id)).label("id"))
            .group_by(Book.instance_id)
            .subquery()
        )
        return self.where(Book.id.in_(select(firsts.c.id)))

    def classified_under(self, scheme: str) -> Shelf:
        """This shelf, narrowed to the Books carrying a heading in `scheme`.

        What `classification_schemes.remove` counts when it refuses a delete.
        """
        return self.where(Instance.classifications.any(Classification.scheme == scheme))

    def labelled(self, *codes: str) -> Shelf:
        """This shelf, narrowed to the copies whose label or existing number is one of `codes`.

        A narrowing rather than a lookup of its own, so a code on somebody's
        private Book, or on a trashed one, is not found from `seen_by`: a scan
        answers exactly what an id in the path answers. **Both columns**,
        because a copy's existing number is a second label (`accession.py`)
        and a merge may put a minted number there. The codes are not checked
        here; a caller refuses a malformed one and spells the rest by
        `accession.typed_code` before asking.
        """
        return self.where(or_(Book.accession.in_(codes), Book.existing_number.in_(codes)))

    def titled(self, title: str) -> Shelf:
        """This shelf, narrowed to the Books whose title is `title`, case aside,
        or whose title and subtitle are, joined by a colon: a resolver often
        sends `Title: Subtitle` where the book stores the two apart.

        LIKE with every wildcard escaped, so `100%` is the four characters. Case
        is folded as the engine folds it in LIKE: SQLite folds ASCII alone, so
        `Über` and `über` differ there while `Dune` and `DUNE` do not. A Book with
        no subtitle joins to NULL, so only its title alone can match.
        """
        whole = Book.title.ilike(_like_escaped(title), escape="\\")
        return self.where(or_(whole, _title_and_subtitle(title)))

    def carrying(self, scheme: BookIdentifierScheme, value: str) -> Shelf:
        """This shelf, narrowed to the Books whose edition carries the identifier.

        `value` as stored: a DOI lowercased (`bibliographic.as_doi`). A subquery
        rather than a join, so the shelf's FROM stays `books` (`where`).
        """
        editions = select(BookIdentifier.instance_id).where(
            BookIdentifier.scheme == scheme, BookIdentifier.value == value
        )
        return self.where(Book.instance_id.in_(editions))

    def count(self) -> int:
        """How many Books are on this shelf.

        `order_by(None)` because an ORDER BY on a count is work SQLite does and
        throws away, and because a sort clause naming a joined column would
        make the count refuse to run.
        """
        return self._query.with_entities(func.count(Book.id)).order_by(None).scalar() or 0

    def all(
        self,
        *order: UnaryExpression[Any],
        load: Loading = Loading.NOTHING,
    ) -> list[Book]:
        """Every Book on this shelf."""
        self._refuse_rows("all")
        query = self._query.options(*_LOADING_OPTIONS[load])
        if order:
            query = query.order_by(*order)
        return query.all()

    def limited(
        self,
        limit: int,
        *order: UnaryExpression[Any],
        load: Loading = Loading.NOTHING,
    ) -> list[Book]:
        """At most `limit` Books from this shelf, and **no count**.

        `page` beside this takes one, because a client rendering page 3 of 40
        has to be told there are 40. A caller walking the whole shelf to write
        it out has nothing to do with the number and pays for it once per page,
        over the rows still ahead of it, which is quadratic in the shelf.

        Measured on one node, single process, SQLite, `Loading.PUBLISHED`,
        database work only with the rows discarded, **at the page size the
        caller actually walks**, which is 100:

        | books | walk | walk with the discarded count |
        |---|---|---|
        | 40,000 | 6.03s | 12.67s |
        | 100,000 | 15.37s | 58.88s |

        So the count alone is 6.6 seconds at the first and 43.5 at the second:
        six and a half times the cost for two and a half times the rows. At
        pages of 500 the same walk pays 1.5 and 9.2, which is the shape of the
        thing rather than the size of it.

        **No offset either, deliberately.** A caller that wants the next slice
        narrows this shelf by the row it stopped at and asks again. An offset
        over a moving table is the other half of the same defect: it counts
        from the start of a list that has changed, so a row deleted behind the
        cursor puts a book in no page at all.

        **An ordering is required and an empty one is refused.** `all` tolerates
        none because it returns every row and the caller sorts or does not. A
        LIMIT with no ORDER BY is an unspecified subset of the shelf, which is
        a wrong answer rather than an unsorted one, and a walk resuming from
        the last row of it resumes from nowhere.

        **`page` has the same hazard and is not guarded**, which is a fact
        about when each was written rather than an argument that an offset is
        safer. It is left alone because every one of its callers is a client
        asking for a numbered page and passes an ordering, and because that
        method is older than this one and changing it is not this change's to
        make.

        `routers/books.py::_export_pages` is the caller and states the rest.
        """
        self._refuse_rows("limited")
        if not order:
            raise ValueError(
                "limited() needs an ordering: a LIMIT with no ORDER BY is an "
                "unspecified subset of this shelf rather than an unsorted one"
            )
        return self._query.options(*_LOADING_OPTIONS[load]).order_by(*order).limit(limit).all()

    def first(self, *, load: Loading = Loading.NOTHING) -> Book | None:
        """One Book from this shelf, or None.

        Used where the narrowing is an id, which is how `dependencies.py`
        resolves a single Book without writing the predicate itself. **None
        here becomes 404, never 403**: a 403 confirms the id exists, which is
        exactly what privacy withholds.
        """
        self._refuse_rows("first")
        return self._query.options(*_LOADING_OPTIONS[load]).first()

    def page(
        self,
        offset: int,
        limit: int,
        *order: UnaryExpression[Any],
        load: Loading = Loading.NOTHING,
    ) -> tuple[list[Book], int]:
        """One page of this shelf, and how many Books it was cut from.

        Counted before paging: `total` is how many rows match the filters, not
        how many are on this page. Counted from the query **without** the eager
        loading options, so a `selectinload` does not issue its statement for a
        count that discards the rows.
        """
        self._refuse_rows("page")
        total = self.count()
        books = (
            self._query.options(*_LOADING_OPTIONS[load]).order_by(*order).offset(offset).limit(limit).all()
        )
        return books, total

    def _refuse_rows(self, method: str) -> None:
        """Refuse to hand out a Book from a viewerless shelf that may not leave.

        **The library's shelves count and nothing else** (`of_the_library`).
        They name no viewer and hold copies on a restricted shelf, so a row off
        one reaching a member or a stranger would carry a title `visible_to`
        hides from them, with a 200 and nothing red. A shelf with a viewer
        hands that viewer their rows, and the public one hands out public rows.
        """
        if self._viewer_id is None and not self._may_leave:
            raise ValueError(
                f"{method}() hands out Books, and this shelf is the library's "
                "own, which counts and nothing else: it carries copies on a "
                "restricted shelf and names nobody they may be shown to."
            )

    def _refuse_a_viewer(self, method: str) -> None:
        """Refuse to hand rows to an outbound payload unless the shelf is the public one.

        A shelf built for a member carries that member's own private Books by
        design, so it is exactly the wrong source for a payload addressed to
        somebody else. The failure is silent otherwise: the rows are correct
        for the viewer they were fetched for and wrong for the reader they
        reach, and no query, status code or type would say so. **The library's
        shelves are refused too**, though they name nobody: they hold the
        copies on a restricted shelf (`of_the_library`).
        """
        if self._viewer_id is not None:
            raise ValueError(
                f"{method}() is for rows leaving this deployment, and this shelf "
                "was built for one member, so it carries that member's own "
                "private Books. Build it with Shelf.seen_by_the_public()."
            )
        if not self._may_leave:
            raise ValueError(
                f"{method}() is for rows leaving this deployment, and this shelf "
                "is the library's own, so it carries copies on a restricted "
                "shelf. Build it with Shelf.seen_by_the_public()."
            )

    def outbound_page(
        self,
        offset: int,
        limit: int,
        *order: UnaryExpression[Any],
        load: Loading = Loading.NOTHING,
    ) -> tuple[Outbound, int]:
        """One page of this shelf as rows that may leave, and the total.

        `page()` with the audience attached. Everything about the query is the
        same; what differs is that the result carries the fact that it came off
        a shelf with no ownership arm, so a serialiser can demand it.
        """
        self._refuse_a_viewer("outbound_page")
        books, total = self.page(offset, limit, *order, load=load)
        return Outbound(books=tuple(books)), total

    def outbound_first(self, *, load: Loading = Loading.NOTHING) -> Outbound:
        """One Book from this shelf as rows that may leave, or none of them.

        Empty rather than `None`, so the caller's 404 is written against the
        same value the serialiser takes and there is no bare `Book` in between
        for somebody to pass along. **Empty for every reason**: a Book that does
        not exist, one somebody trashed and one a member marked private are the
        same answer here, which is what stops the 404 confirming an id.
        """
        self._refuse_a_viewer("outbound_first")
        book = self.first(load=load)
        return Outbound(books=() if book is None else (book,))

    def classification_facets(self) -> tuple[list[HeadingCount], list[DivisionCount]]:
        """Every heading on this shelf and every Dewey division, each with a count.

        **This is the query the house rule was written for.** The guard in
        `tests/test_shelf.py` names it in so many words: "every DDC number in
        the library, with a count" publishes what is on every member's Private
        Books without returning one of them. `classifications` carries no
        member, so nothing about a row says who may see it, and a facet list
        built with a bare `db.query` would disclose the subject headings of
        other people's private reading. Built through `select()`, so the
        viewer's predicate is applied by construction.

        Two lists rather than two methods, because they are drawn in one panel
        and a caller wanting one always wants the other. Two statements, not
        one: a division count is not derivable from the heading counts, for the
        reason on `_division_counts`.
        """
        return self._heading_counts(), self._division_counts()

    def _heading_counts(self) -> list[HeadingCount]:
        """The most carried headings on this shelf, with how many Books carry each.

        Grouped on scheme and number and **not** on label, with the caption
        picked with `max`. The unique constraint is on book, scheme and number,
        so a caption is per Book rather than per heading: two catalogues can
        supply the same GND number with different words, and grouping on the
        label as well would split one heading into two facet rows carrying one
        Book each. `max` is a representative rather than a judgement, and the
        halves it chooses between are the same assertion.

        **`kind` is `max` for a reason where the label is `max` for want of
        one.** SQL's `max` skips nulls, and a null here means no record ever
        declared, so this returns a declared kind wherever any Book's copy of
        the heading has one. That is what a facet list needs while shipped rows
        are still healing: one Book enriched since `a1e7c93b60df` is enough for
        `CD-ROM` to stop being offered as a subject, and it cannot be grouped on
        without splitting one heading into a corrected row and an uncorrected
        one.

        Two Books whose catalogues **disagree** about a declared kind are the
        one case where this picks, and it picks `content` over `carrier` by
        alphabet. `subject` cannot win by being the last word because the column
        refuses it: `ck_classifications_kind` permits `content`, `carrier` and
        the null, which is the enforcement rather than a convention this reads
        as one.

        A plain `count` rather than a count of distinct Books, because that same
        constraint makes one row per Book per heading already.

        **Capped, unlike `/tags` and `/locations`, and the difference is real
        rather than an oversight.** Those two are bounded by what people write:
        a curated vocabulary of about a hundred tags, and however many shelves a
        house has. This is bounded by what catalogues supply, which is up to
        eight rows per book of up to 120 characters. Against the constants in
        this tree and the per record rates measured on 2026-08-24 (2.03 LCSH per
        Library of Congress record, 2.9 GND per DNB record), a 5,000 book
        library reaches 40,000 rows and roughly 13 MB in one uncached response.
        That is a panel nobody can use as well as a payload nobody should send.

        **Ordered by count to choose what survives the cap**, which is the one
        ordering that makes a truncated facet list still worth having: the
        headings most of the library shares are the ones worth offering as a
        filter, and a heading on one book is reachable from that book. `number`
        breaks the tie so the cap is deterministic rather than SQLite's choice.
        Presentation order is the caller's and the router re-sorts.
        """
        rows = (
            self.select(
                Classification.scheme,
                Classification.number,
                func.max(Classification.label),
                func.max(Classification.kind),
                func.count(Book.id).label("book_count"),
            )
            .join(Classification, Classification.instance_id == Book.instance_id)
            .group_by(Classification.scheme, Classification.number)
            .order_by(func.count(Book.id).desc(), Classification.number)
            .limit(MAX_HEADING_FACETS)
            .all()
        )
        return [
            HeadingCount(
                scheme=scheme,
                number=number,
                label=label,
                kind=kind,
                book_count=count,
            )
            for scheme, number, label, kind, count in rows
        ]

    def _division_counts(self) -> list[DivisionCount]:
        """Dewey divisions on this shelf, with how many Books fall in each.

        **`count(distinct book_id)`, and the distinct is load bearing.** A Book
        classified at both `004` and `005.133` carries two rows that project to
        the same division, and counting the rows would report it as two Books.
        That is also why this cannot be summed out of `_heading_counts`: those
        counts are per heading, and adding them double counts exactly the Books
        a catalogue described most precisely.
        """
        rows = (
            self.select(
                _division_key(Classification.number),
                func.count(func.distinct(Book.id)),
            )
            .join(Classification, Classification.instance_id == Book.instance_id)
            .filter(
                Classification.scheme == ClassificationScheme.DDC,
                _looks_like_a_notation(Classification.number),
            )
            .group_by(_division_key(Classification.number))
            .all()
        )
        return [DivisionCount(division=f"{key}0", book_count=count) for key, count in rows]

    def select(self, *columns: Any) -> Query[Any]:
        """A query over other columns, already narrowed to this shelf.

        For the rows that are not Books: an author index, a location list, a
        series list, a Tag count, a page of Quotes. Every one of those
        publishes a name and a count, which is a disclosure rather than a slow
        query, and which is why they need this rather than a bare `db.query`.

        **The FROM is anchored at `books`**, so a join is written outward from
        Book (`select(...).join(book_tags, book_tags.c.book_id == Book.id)`)
        rather than inward to it.

        That fixes the direction and **not** the presence of the join. A caller
        that names another table and forgets to join it still gets a cartesian
        product: measured, this method with no join compiles to `FROM books,
        tags`, two FROMs, exactly as the bare `db.query(...)` it replaced did.
        Stated because a seam that is silent about its limit gets read as
        having none.

        Ordering, grouping and further filtering are the caller's: they are
        presentation, and there is nothing about them this module knows.

        **Refused on a shelf narrowed by read status**, which is the one
        narrowing that adds a join rather than a clause. Rebuilding from the
        clauses alone would drop that join and hand back every Book on the
        shelf instead of the unread ones, which is a wrong answer rather than
        an error. No caller needs both today; the guard is here so that the
        first one that does gets an exception rather than a listing.
        """
        if self._joined:
            raise ValueError(
                "select() cannot rebuild a shelf narrowed by read status: that "
                "narrowing is a join, and only its clauses are carried here"
            )
        # `cast` because `Session.query` is overloaded per column arity and a
        # `*args` call resolves to the untyped fallback. The rows a caller gets
        # back are therefore `Any`, which is what each tuple reading call site
        # narrows with its own `cast` rather than trusting: `authorship.py`, the author
        # index, and `routers/books.py`, the duplicates scan. **Two, not one**,
        # since the duplicates route stopped hydrating whole Books; the count
        # is not repeated as a figure here because it is the kind that goes
        # stale the moment a third one lands.
        # Joined to the instance for `_shelved`'s reason: a column of the
        # description is a column of `instances`.
        query: Query[Any] = self._db.query(*columns).select_from(Book).join(Book.instance)
        return query.filter(*self._criteria)


def rereading_filtered_rows(db: Session, book_ids: Collection[int]) -> Query[Book]:
    """The Books at these ids, unfiltered, to populate relationships on rows a
    caller already has in hand.

    **Not a visibility question.** These ids came out of a query that applied
    the predicate, and this re-reads the same rows to fill a collection on the
    objects already loaded. Filtering here would answer a question nobody
    asked, and it takes ids rather than arbitrary criteria so it cannot quietly
    become a way to read the table.

    One caller: `serialisation.books_to_out`.
    """
    return db.query(Book).filter(Book.id.in_(book_ids))


def entries_any_book_carries(db: Session, carrier: Carrier) -> frozenset[int]:
    """Every entry id some Book in the library carries, viewer or no viewer.

    **Deliberately unscoped, and it is the one question about Books here that
    has to be.** Every other read in this module asks which Books a Member may
    see. This one asks whether an entry has anything to disclose at all, and
    scoping it would answer "nothing" for an entry carried only by Books the
    Member simply cannot see, which is the case its one caller exists to
    separate from an entry nothing carries. See `disclosure.Disclosure`.

    **Ids, never a count and never a name.** What crosses this boundary is a set
    of the ids that are carried, so nothing about how many hidden Books carry
    one, or whose they are, can leave through it. A caller wanting the count
    would have to write its own query, which is a read this rule can see.

    **The table is chosen by `carrier`, so no rule reading the arguments to
    `query()` sees which one.** `tests/test_shelf.py::_parameterised_reads`
    reports it, and `PARAMETERISED_READERS` records it as unseeable. What
    bounds it is the type: each `Carrier` member names one id column, and
    `tests/test_disclosure.py` pins the member set.

    One caller: `disclosure.Disclosure`. `tests/test_shelf.py::
    test_the_named_ways_past_a_viewer_have_the_callers_they_claim` is what makes
    a second one a decision rather than an edit.
    """
    rows = db.query(carrier.entry).filter(carrier.entry.isnot(None)).distinct()
    return frozenset(row[0] for row in rows if row[0] is not None)


def private_among(db: Session, book_ids: Collection[int]) -> frozenset[int]:
    """Which of these Book ids are private, trashed or not, viewer or no viewer.

    **The retention prune's question, and no viewer can be applied to it.** A
    private Book's loans leave nothing behind in `circulation_months` (owner,
    2026-11-23), so the prune, which the ticker runs with no viewer at
    all, has to tell a private Book from a public one across the whole table,
    the bin included: a trashed public Book's loans are library circulation
    and still count. Every Shelf drops one of those two arms.

    **Ids in, ids out, never a title and never a count**, for the reason
    `entries_any_book_carries` gives: what crosses back is a subset of what
    the caller already holds, so nothing about a Book it did not name can leave
    through it.

    Two callers: `lending.prune_closed_before`, and `printing._how_each_counts`,
    whose print job counts nowhere where it holds a private copy (design
    principle 2) and which, counting at the event, has no viewer either.
    `tests/test_shelf.py::test_the_named_ways_past_a_viewer_have_the_callers_they_claim`
    is what makes a third one a decision rather than an edit.
    """
    rows = db.query(Book.id).filter(Book.id.in_(book_ids), Book.is_private.is_(True))
    return frozenset(book_id for (book_id,) in rows)


def still_stored(db: Session, book_ids: Collection[int]) -> frozenset[int]:
    """Which of these Book ids still have a row, trashed or not, viewer or no viewer.

    **A closed stocktake's question** (`routers/stocktakes._withholding`): its
    starter's own copy stays listed once gone for good, and leaves the report
    while it stands on a shelf the starter may no longer see. Every Shelf hides
    the second as it hides the first, so only the row itself tells them apart.

    Ids in, ids out, for `private_among`'s reason: nothing about a Book the
    caller did not name can leave through it.
    """
    return frozenset(book_id for (book_id,) in db.query(Book.id).filter(Book.id.in_(book_ids)))


def instances_still_held(
    db: Session, instance_ids: Collection[int], leaving: Collection[int]
) -> frozenset[int]:
    """Which of these instances keep an item once the items in `leaving` go.

    **The orphan sweep's question** (`models._sweep_described_by_nothing`), and
    no viewer applies: an instance another member's private item still
    describes is held, and deleting it would take that item's description.

    **Ids in, ids out, never a title and never a count**, for the reason
    `entries_any_book_carries` gives. Two callers: the sweep, and the relink
    (`folding.relink`), which asks it first so the queue of a title it empties
    moves before the sweep's cascade would take it.
    """
    rows = db.query(Book.instance_id).filter(Book.instance_id.in_(instance_ids), Book.id.not_in(leaving))
    return frozenset(instance_id for (instance_id,) in rows.distinct())


def instances_no_item_holds(db: Session) -> frozenset[int]:
    """Every instance with no item at all, trashed items counting as items.

    **The orphan sweep's question after a bulk DELETE on `books`**
    (`models._sweep_after_a_bulk_delete`), which no flush sees, so the items
    that left cannot be named. Ids out, never a title. Two callers: that
    listener, and `backup._sweep_restored_instances`, whose Core inserts no
    listener follows.
    """
    held = select(Book.id).where(Book.instance_id == Instance.id).exists()
    return frozenset(db.scalars(select(Instance.id).where(~held)))


def lent_from(db: Session, collection_id: int) -> bool:
    """Whether any copy filed in this collection is out on loan, whoever may see it.

    **The refusal of marking a shelf restricted** (design section 4 of ticket
    824): the mark takes every copy on the shelf out of every member's sight,
    a member's own private copy included, so a loan of one would leave its
    borrower's and its lender's lists with no error. Every Shelf drops some of
    those copies, so this reads past a viewer; a trashed copy counts, since a
    restore brings it back. **A boolean, never an id or a count**, for the
    reason `describes_beyond_its_adder` gives. One caller:
    `routers/collections.set_collection_access`.

    Whether a copy is lent is `lending.lent_now`'s, imported here for the
    reason `_with_a_copy_in` gives. Lent, not out: a copy put aside for a
    pickup is on no borrower's list.
    """
    from lending import lent_now

    lent = select(Book.id).where(Book.collection_id == collection_id, lent_now(Book)).exists()
    return bool(db.scalar(select(lent)))


def aged_in(db: Session, collection_id: int, added_before: datetime, limit: int) -> list[Book]:
    """The copies filed in this collection and added before `added_before`,
    oldest first, `limit` at most, whoever may see them.

    **The ticker's move of a copy out of a New shelf** (ticket 869): an admin's
    rule moves every copy filed there, a member's private one included, so this
    reads past a viewer. Nothing it returns is served. A trashed copy is left
    where it is (Q3 of 869): a restore brings it back to the shelf it was
    trashed from, and the next tick moves it then. One caller:
    `ageing.move_aged`.
    """
    query = (
        select(Book)
        .where(Book.collection_id == collection_id, Book.added_at < added_before, Book.deleted_at.is_(None))
        .order_by(Book.added_at, Book.id)
        .limit(limit)
    )
    return list(db.scalars(query))


def titles_lent_or_held_for(db: Session, patron_id: int) -> dict[int, str]:
    """The title of every Book lent, put aside or asked for this patron, by Book id, whoever may see it.

    **The patron's own right of access** (owner, Q234, Q238): the admin's
    export of one patron names each book that patron borrowed, another
    member's private copy included, because which book they borrowed is the
    patron's own data. A copy put aside for them on a pickup, and a copy a
    loan request asked for them, are theirs by the same reasoning: they asked
    for it or were handed it. **Only the Books on this patron's own loans,
    pickups and loan requests**, so no other patron's and no other private
    Book can reach the export through it. A trashed copy counts, since the
    loan or the request happened. One caller: `routers/patrons.export_patron`;
    the staff record titles through the viewer's Shelf as every other screen
    does.
    """
    lent = select(Loan.book_id).where(Loan.loaned_to_patron_id == patron_id)
    held = select(Pickup.book_id).where(Pickup.loaned_to_patron_id == patron_id)
    asked = select(LoanRequest.book_id).where(LoanRequest.loaned_to_patron_id == patron_id)
    ids = lent.union(held, asked).scalar_subquery()
    rows = db.execute(select(Book.id, Book.title).join(Book.instance).where(Book.id.in_(ids)))
    return dict(rows.tuples().all())


def titles_awaited_by(db: Session, patron_id: int) -> dict[int, str]:
    """The title of every instance this patron holds a place for, by instance id, whoever may see it.

    **A hold is the patron's own, as a loan is** (owner, Q234, Q238): which
    title they waited for is their data, so the admin's export names it even
    where every copy is another member's private book. **Only the instances on
    this patron's own holds**, so no other patron's wait and no other title
    reaches the export through it. One caller: `routers/patrons._export_holds`.
    """
    awaited = select(Hold.instance_id).where(Hold.patron_id == patron_id).scalar_subquery()
    rows = db.execute(select(Instance.id, Instance.title).where(Instance.id.in_(awaited)))
    return dict(rows.tuples().all())


def titles_listed_by(db: Session, patron_id: int) -> dict[int, tuple[str, str | None]]:
    """The title and author of every instance on this patron's own list that the public catalogue shows.

    **Through `Shelf.seen_by_the_public`** (CLAUDE.md rule 2), narrowed to the
    instances on this patron's own list: a title whose every copy turned
    private or was trashed, or that a merge moved onto a private keeper, is
    left out, though its entry is kept and is named again once a copy is
    public again. A list entry has no end, unlike a hold, so it may not go on
    naming a title the catalogue no longer shows. **The caller asks the
    publish switch** (`settings_store.public_catalogue_is_published`), as the
    public shelf leaves it to the router. Callers: `routers/patron`, for the
    list and its bound, and `routers/patrons._export_listed`.
    """
    listed = select(PatronListEntry.instance_id).where(PatronListEntry.patron_id == patron_id)
    rows = (
        Shelf.seen_by_the_public(db)
        .where(Book.instance_id.in_(listed.scalar_subquery()))
        .select(Instance.id, Instance.title, Instance.author)
        .distinct()
    )
    return {instance_id: (title, author) for instance_id, title, author in rows}


def describes_beyond_its_adder(db: Session, item: Book) -> bool:
    """Whether an edit of this item's description would reach somebody else.

    **The owner's rule (2026-11-23), and it reads past a viewer on purpose.** An
    edit of the shared description from a **private** item goes through only
    when every item of its instance is private and was added by the same member,
    a null adder counting as its own. Otherwise the private item's adder would
    publish their text on a public sibling, or show it to the member holding
    another private one, and neither sibling is on the editor's shelf: a Shelf
    would answer "nobody else" for exactly the case this refuses.

    A public item is never refused: its text is already as wide as any sibling.
    **A boolean, never an id or a count**, so nothing about a sibling the editor
    cannot see leaves through it. Two callers: `routers/books.py`, at each door
    that writes the description from a member's request, and `importing.py`,
    whose gap fill skips the description where this answers yes.
    """
    if not item.is_private:
        return False
    other = (
        db.query(Book.id)
        .filter(
            Book.instance_id == item.instance_id,
            Book.id != item.id,
            or_(Book.is_private.is_(False), Book.added_by_user_id.is_distinct_from(item.added_by_user_id)),
        )
        .first()
    )
    return other is not None


def joining_widens(db: Session, item: Book, instance_id: int) -> bool:
    """Whether making `item` an item of `instance_id` would show that instance's
    description to somebody it does not reach now.

    **The relink's refusal** (`folding.relink`), the mirror of
    `describes_beyond_its_adder`, and it reads past a viewer for that reason:
    the description is held by items the relinking member may not see. An
    instance with a public item is already as wide as any item; one whose
    items are all private reaches their adders alone, so it takes only a
    private item of the one adder they share, a null adder counting as its own.
    Otherwise a public copy would publish private text the title holds.

    **The private arm widens nothing any route reaches today**, and stays as
    defence in depth. It mirrors the function above, whose private arm does
    refuse a reachable edit. A private copy moves only at its adder's hand
    (`BookForOwner` hides it from everybody else, an admin included), and the
    target passes `Shelf.seen_by`, so it is public, which the first arm
    settles, or the mover's own private copy, through which the mover already
    reads the description. So today it refuses only moves that
    show the text to nobody new; it is what stops a door that lets a member act
    on a copy it did not add from showing that member another's private text.

    **A boolean, never an id or a count**, as the function above. One caller.
    The boolean is the one bit the function above also lets out: refused on a
    title of the member's own, it tells them another member holds a private
    copy of it, and nothing about which.
    """
    siblings = db.query(Book.id).filter(Book.instance_id == instance_id, Book.id != item.id)
    if siblings.filter(Book.is_private.is_(False)).first() is not None:
        return False
    if not item.is_private:
        return True
    other = siblings.filter(Book.added_by_user_id.is_distinct_from(item.added_by_user_id)).first()
    return other is not None


def described_beyond_its_adder() -> ColumnElement[bool]:
    """`describes_beyond_its_adder` as a clause over `Book`, for a bulk door
    that picks its Books by a query rather than holding one.

    **A correlated EXISTS over another item of the same instance**, so
    `Shelf.where` takes it as a clause over `books` alone, and it reads past
    the viewer for the reason the function above does. A boolean per row,
    never a sibling. One caller: the identifier backfill, which leaves such a
    Book out of its candidates rather than withholding its write, since a
    withheld Book would stay a candidate and cost a metered request on every
    press.
    """
    sibling = aliased(Book)
    return Book.is_private.is_(True) & exists().where(
        sibling.instance_id == Book.instance_id,
        sibling.id != Book.id,
        or_(sibling.is_private.is_(False), sibling.added_by_user_id.is_distinct_from(Book.added_by_user_id)),
    )


@dataclass(frozen=True)
class Standing:
    """One item of an instance a merge folds, as the collapse rule ranks it.

    Ids and flags, never a title: the merge reads another member's private
    item through this, to know how wide the audience of its description is.
    """

    item_id: int
    instance_id: int
    is_private: bool
    live: bool
    adder: int | None
    #: Who holds a note the merge keeps for this item: its adder, or the lowest
    #: id admin where it has none (owner, Q210), and None with no admin at all.
    note_holder: int | None


def standings_of(db: Session, instance_ids: Collection[int]) -> list[Standing]:
    """Every item of these instances, trashed ones and the merge's losers included.

    **The merge's census** (`folding._collapse`), and it reads past every viewer
    on purpose: the widest audience of a description is set by every item that
    shows it, another member's private copy and a trashed one among them, or
    the collapse would pick by what the merging member happens to see. One
    SELECT, in item id order, the lowest admin a subquery of it, so the merge
    reads no account table of its own. One caller.
    """
    lowest_admin = select(func.min(User.id)).where(User.is_admin.is_(True)).scalar_subquery()
    rows = (
        db.query(
            Book.id,
            Book.instance_id,
            Book.is_private,
            Book.deleted_at,
            Book.added_by_user_id,
            func.coalesce(Book.added_by_user_id, lowest_admin),
        )
        .filter(Book.instance_id.in_(instance_ids))
        .order_by(Book.id)
    )
    return [
        Standing(item_id, instance_id, bool(private), deleted_at is None, adder, holder)
        for item_id, instance_id, private, deleted_at, adder, holder in rows
    ]


def items_follow(
    db: Session, keeper: Book, instance_ids: Collection[int], leaving: Collection[int], *, adder_only: bool
) -> None:
    """Make every item of `instance_ids` but `leaving` an item of the keeper's instance.

    **The merge's repoint** (`folding._repoint_items`), and it reads past every
    viewer on purpose: another member's copy of the losing book follows it too,
    or it would be left describing a book the merge said was another.
    `adder_only` keeps it to the private items of the keeper's adder, a null
    adder its own: the folding of copies all private, where another adder's
    copy keeps its own instance (owner, Q209 at migration, Q211 at a merge).

    One UPDATE and no read: `evaluate` sets `instance_id` on the items the
    session holds without a SELECT. **It does not move their `instance`**, so
    each held item that moved has it expired here: otherwise it reads, and a
    write through it lands on, the losing instance the sweep deletes. Ids in,
    nothing out. One caller.
    """
    if not instance_ids:
        return
    moving: list[ColumnElement[bool]] = [Book.instance_id.in_(instance_ids), Book.id.not_in(leaving)]
    if adder_only:
        adder = keeper.added_by_user_id
        moving += [
            Book.is_private.is_(True),
            Book.added_by_user_id.is_(None) if adder is None else Book.added_by_user_id == adder,
        ]
    held = _held_items(db, instance_ids, leaving)
    db.execute(
        update(Book).where(*moving).values(instance_id=keeper.instance_id),
        execution_options={"synchronize_session": "evaluate"},
    )
    for item in held:
        if inspect(item).dict.get("instance_id") == keeper.instance_id:
            db.expire(item, ["instance"])


def _held_items(db: Session, instance_ids: Collection[int], leaving: Collection[int]) -> list[Book]:
    """The items of `instance_ids` the session holds, off their loaded state:
    reading the attribute of an expired one would cost a SELECT."""
    return [
        row
        for row in db.identity_map.values()
        if isinstance(row, Book)
        and inspect(row).dict.get("instance_id") in instance_ids
        and inspect(row).dict.get("id") not in leaving
    ]
