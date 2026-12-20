"""What a reader with no account is shown.

**This module is the column boundary, and it exists because the row filter is
not one.** `Shelf.seen_by_the_public` decides which Books a public reader may
see; it filters **rows**. A Book that is public still carries fields that are
nobody's business: what the household paid for it, which room it is in, who
added it, whether they will lend it, and whether anybody has read it. None of
that stops being private because the Book is public.

So the public payload is a **separate model with its own fields**, not `BookOut`
with an exclusion list. The difference is which way the default falls. An
exclusion list publishes every field somebody forgets to add to it, and a field
is added to `BookOut` about twice a release; a separate model publishes nothing
it was not written to publish, and the cost is that a genuinely public new field
has to be added in two places.

**The rule that decided each field**, so the next one can be decided the same
way rather than by taste: a field is public when it is a fact about the *work*
or about the *object as a catalogue record*, and withheld when it is a fact
about a member, about the household, or about the transaction that brought the
book in. `tests/schemas/test_public.py::TestEveryFieldOnBookOutIsClassified`
is what stops a new field defaulting to either answer: it fails until somebody
puts the field in one of the two lists with a reason.

Applying that rule, three placements are worth their sentence because they are
the ones a reader will query.

* **`location` is withheld from `PublicBookOut`**, and published only by
  `LibraryBookOut`, as the title's `locations`, in library mode (owner, Q32 of
  the onboarding design). The column is shared with household mode, where it
  holds "bedroom", and the switch that publishes the catalogue does not change
  what is in it. Publishing a room list is not a trade this makes on a
  household's behalf, so the field is absent from a household's response, not
  null. A reader in the building also gets it
  on `VisitBookOut`, served only in library mode.
* **`copy_count` is withheld** for a different reason, which is that it cannot
  be computed here. It counts the copies *the caller may see*, so it takes a
  viewer, and a public reader has none.
* **`id` is published, and it discloses more than an identifier.** It is the
  insert order, so the catalogue comes back in acquisition order with no `sort`
  parameter at all, and `max(id)` against the number of rows returned gives the
  count of rows that were withheld: measured on ten rows, three private and one
  trashed, `max(id) - count` is exactly 4. It stays published because it is the
  URL a record is read at, and an opaque public id is a schema change with its
  own ticket rather than a column decision. Recorded in `docs/decisions.md`
  rather than left to be discovered.
* **A locally uploaded `cover_url` is dropped**, which is narrower than
  withholding the field: see `only_a_cover_the_public_can_already_reach`.
"""

from enum import StrEnum

from pydantic import BaseModel, field_validator, model_validator

from authors import split_authors
from categories import split_categories
from enums import (
    BookFormat,
    BookSort,
    HeadingKind,
    LinkRelationship,
    RecordOrigin,
    TagCategory,
)
from schemas.tag import KnownTagKey


class PublicBookSort(StrEnum):
    """How a public reader may order the catalogue.

    **A subset of `BookSort`, declared separately rather than reused**, and for
    the same reason `PublicBookOut` is a separate model rather than an exclusion
    list: an ordering is a read of the column it orders by, and it returns the
    whole ordering in one request where a filter reads the column one query at a
    time. `BookSort.NEWEST` sorts on `added_at`, which is withheld because it
    says when this household acquired the book.

    **That one member is a weaker case than it first looked, and saying so is
    the point of the paragraph.** `id` is published, `id` is the insert order,
    and `order_for` appends `Book.id.asc()` to every ordering, so acquisition
    order already comes back with no `sort` parameter at all. Excluding `NEWEST`
    therefore withholds the `added_at` **column** and not the order it implies.
    What the subset is actually for is the next member: a `BookSort` over a
    price, a condition or a location would be publicly sortable the day it was
    added.

    Declaring the subset means a member added to `BookSort` tomorrow is not
    publicly sortable until somebody puts it here.
    `tests/schemas/test_public.py::TestEveryPublicSortOrdersByAPublishedColumn`
    is the half that decides whether it should be: it compiles the clauses
    `order_for` produces and fails on any column the public payload does not
    carry, so the judgement is made against the model rather than by eye.
    """

    TITLE_ASC = "title_asc"
    TITLE_DESC = "title_desc"
    AUTHOR = "author"
    YEAR_ASC = "year_asc"
    YEAR_DESC = "year_desc"
    SERIES = "series"

    def as_book_sort(self) -> BookSort:
        """The `BookSort` this stands for, so `order_for` needs no second table.

        The member **values** are the same strings, deliberately: the subset is
        a narrowing of one vocabulary rather than a second one, and a mismatch
        would be a `ValueError` at the first request rather than a wrong order.
        """
        return BookSort(self.value)


class PublicAvailability(StrEnum):
    """Whether a reader with no account could take this title off the shelf.

    Three values and no fourth, and the narrowness is the owner's decision on
    issue #29: a stranger learns whether a copy is out now, never when it is
    due back or who has it. Asking again and again does show when the answer
    changes, which the owner accepted; the due date was the line drawn,
    because it says when a member will have the book at home.
    """

    ON_SHELF = "on_shelf"
    ON_LOAN = "on_loan"
    #: Every copy the library holds of the title stands on a shelf the library
    #: marked reserved (owner, Q60 of ticket 824): reference, display or
    #: closed stacks. Read off the shelf's mark only, never off a copy's
    #: `lending = never`, which is a member's preference and stays off the
    #: public payload.
    NOT_FOR_LOAN = "not_for_loan"


class PublicAvailabilityOut(BaseModel):
    """Whether a published record is on the shelf or on loan, and nothing else.

    **Its own payload at its own path, not a field on `PublicBookOut`**, so
    the item record and the listing stay byte for byte what they were whether
    the switch is on or off; the switch decides whether this path answers at
    all. A field would be `null` on every record with the switch off, which is
    a change to every public answer for a feature that is off by default.

    **For the title, not for this one row.** A copy is a row of its own
    (`docs/data-model.md`, *Copies*), so a record answers `on_shelf` when it
    or any public copy beside it has no open loan, and `on_loan` only when
    every one is out. Not a count either: issue #29 rules a count out beside
    the borrower's name.

    **A private copy counts for nothing either way.** Only the copies
    `Shelf.seen_by_the_public` returns are asked, so a private copy on the
    shelf cannot make a title read as available, and its loan cannot make one
    read as out: either would tell a stranger the private copy exists.

    **Only a copy the library owns counts**, the rule the reading room's
    "n of m in" reads (`shelf.held_copies_of`): printed, ebook or audiobook
    alike, but not a withdrawn copy, a `not_owned` record or an `unknown`
    import. A title with none has no availability to give.

    **`not_for_loan` before either**, when every one of those copies is on a
    reserved shelf, whether or not one is out. A copy on a restricted shelf is
    not public, so it is neither counted nor asked.
    """

    status: PublicAvailability


class PublicNumberYearsOut(BaseModel):
    """The closed years "the library in numbers" publishes, newest first (ticket 930)."""

    years: list[int]


class PublicNumberOut(BaseModel):
    """One published line of a closed year's return: an ISO 2789 core figure.

    `key` names the figure (`yearly_return.PUBLISHED`). `complete` is false
    where the counting did not cover the whole year, so the figure is a floor.
    `fewer_than` is set where the line counts patrons and too few to show
    (`analytics.suppress`): the page says "fewer than" it, and `value` is 0
    and means nothing.
    """

    key: str
    value: int
    complete: bool
    fewer_than: int | None


class PublicNumbersOut(BaseModel):
    """One closed year's totals, and nothing else: no title, no patron, no money.

    A line with no value in the return is left out rather than sent as null.
    """

    year: int
    lines: list[PublicNumberOut]


class PublicOnlineLinkOut(BaseModel):
    """A catalogue's online link, MARC 856: a fact about the object as a record.

    Its own model rather than `OnlineLinkOut`, for `PublicClassificationOut`'s
    reason below: a field added there must not reach a public reader unreviewed.
    """

    model_config = {"from_attributes": True}

    url: str
    label: str | None = None
    relation: LinkRelationship | None = None


class PublicClassificationOut(BaseModel):
    """A published scheme heading: the call number and what it was captioned.

    **Its own model rather than `ClassificationOut`**, which is the rule applied
    to `PublicTagOut` beside it and which the first draft did not apply here. A
    field added to `ClassificationOut` would otherwise reach a public reader
    with nothing failing, and the library mode epic extends classifications
    next.
    `tests/schemas/test_public.py::TestThePublicPayloadIsBuiltOnlyFromPublicModels`
    makes that structural rather than a habit: every model reachable from
    `PublicBookOut` has to be declared in this module.

    Identical to `ClassificationOut` today, and being identical is not an
    argument for sharing it. What differs is who may change it without a review.
    """

    #: The scheme's code, and not its name: a code is what another library's
    #: system can match on, and a name is this library's own wording.
    scheme: str
    number: str
    #: Absent where the source carried the number alone, which is every MARC
    #: 082. A client showing a heading has to be ready for the number by itself.
    label: str | None = None
    #: What this heading asserts, and it is published deliberately rather than
    #: by having been added next door.
    #:
    #: **Withholding it is the disclosing choice here, not the safe one.** The
    #: heading is already public; what the kind adds is that `CD-ROM` is a disc
    #: rather than a claim about what the book is about, so a public record
    #: without it states something untrue about the work. It carries nothing
    #: about a member: it is read from the catalogue record, is the same for
    #: every library holding that edition, and no private book reaches this
    #: model at all.
    kind: HeadingKind | None = None
    model_config = {"from_attributes": True}


class PublicTagOut(BaseModel):
    """A tag as a public reader sees it: the library's own word for the work.

    Narrower than `TagOut`, which also carries `is_predefined` and a
    `book_count`. Neither means anything here: one drives a delete control no
    public reader has, and the other is a count over the whole catalogue that
    would have to be recomputed against the public shelf to be true.
    """

    id: int
    name: str
    category: TagCategory
    #: So the public catalogue can show a seeded tag in the reader's own
    #: language, exactly as the signed in one does. See `TagKey`.
    key: KnownTagKey = None
    model_config = {"from_attributes": True}


class PublicBookOut(BaseModel):
    """One catalogue record, as published.

    Every field here is a fact about the work or about the object as a
    catalogue record. Nothing on it depends on who is asking, which is the
    property that makes a public response cacheable and `BookOut` not: see the
    warning at the top of `serialisation.py`.
    """

    id: int
    isbn: str | None = None
    title: str
    subtitle: str | None = None
    author: str | None = None
    #: The credit line split into the people in it, derived on every
    #: serialisation exactly as on `BookOut`, so a public card can link a name
    #: without reimplementing the separator rule.
    authors: list[str] = []
    publisher: str | None = None
    year: int | None = None
    description: str | None = None
    contents_note: str | None = None
    cover_url: str | None = None
    series_name: str | None = None
    series_index: float | None = None
    language: str | None = None
    page_count: int | None = None
    #: What kind of object the copy is, from `enums.BookFormat` rather than
    #: listed again here. A fact about the object, and the one such fact that
    #: decides whether a patron can use it at all.
    format: BookFormat | None = None
    categories: list[str] = []
    #: This library's own vocabulary for the work.
    tags: list[PublicTagOut] = []
    #: Published scheme headings: the call number and the Classification.
    #: **This is what library mode is for**, so it is the one addition the
    #: public payload makes over a plain bibliographic record.
    classifications: list[PublicClassificationOut] = []
    #: A catalogue's online links: a fact about the object as a catalogue
    #: record, so visible exactly when the Book is.
    online_links: list[PublicOnlineLinkOut] = []
    #: Where the record came from: a catalogue, a file, an import or a person.
    #: Published because a catalogue that hides its sources is not a catalogue
    #: (`docs/decisions.md`). Whether this library changed it since is not.
    record_origin: RecordOrigin | None = None

    model_config = {"from_attributes": True}

    @field_validator("cover_url")
    @classmethod
    def only_a_cover_the_public_can_already_reach(cls, value: str | None) -> str | None:
        """Drop a locally uploaded cover, keep a catalogue's own https URL.

        `cover_url` holds one of two things: an https URL at one of
        `covers.COVER_HOSTS`, which is already on the public internet and
        discloses nothing this response does not, or a held file's URL, which is a
        path into **this** deployment. That path is served by
        `routers/covers.py` behind `book_for_cover`, so a public reader cannot
        fetch it and a public payload that carried it would be advertising a
        broken image.

        Serving those bytes publicly is a new file route with its own
        authorization, and #95 scopes this to search and item detail. So the
        published catalogue shows a cover where a metadata source supplied one
        and none where a member uploaded one. Stated rather than hidden,
        because it is visible on the screen.
        """
        return value if value and value.startswith("https://") else None

    @field_validator("categories", mode="before")
    @classmethod
    def parse_categories(cls, value: object) -> object:
        """The stored "Fiction; Science Fiction" as a list.

        `categories.split_categories` is the rule. Called here rather than
        inherited from `BookColumns.parse_categories`, because this model
        deliberately does not inherit.
        """
        if isinstance(value, str):
            return split_categories(value)
        if value is None:
            return []
        return value

    @model_validator(mode="after")
    def derive_authors(self) -> PublicBookOut:
        """Split the credit line every time, so the two fields cannot disagree.

        Free: a string operation on a column already loaded.
        """
        self.authors = split_authors(self.author)
        return self


class CopyCallNumberOut(BaseModel):
    """One held copy's call number as a reader in library mode is shown it
    (owner, Q356): its shelf's prefix and its own number, each null for none.

    **Never both null**: a copy with neither files under its title's class
    numbers, which the record already carries, so it is left out. A prefix
    with no own number leads the title's class number, as the copy's spine
    label prints it; the client joins the two.
    """

    prefix: str | None = None
    number: str | None = None


class LibraryBookOut(PublicBookOut):
    """The published record in library mode: `PublicBookOut` and where its title stands.

    **The one place `books.location` reaches the internet.** It is a subclass
    rather than a field on `PublicBookOut`, because every other builder of that
    model (`from_attributes` over a `Book`) would then read the column too, and a
    household's room list would be one forgotten builder away from the wire.

    **What keeps a room name off the internet is the gate**: every catalogue
    route answers 404 unless library mode is on. `books_to_catalogue_out` is the
    second line, by convention rather than by a check: it fills `locations` only
    in library mode and only from held copies, and in a household leaves it
    unset, so the routes' `response_model_exclude_unset` omits the key.
    """

    #: Where on the shelves the copies of this title the library holds stand,
    #: each place once, sorted: the places `VisitBookOut.locations` names, read
    #: by the same rule, so the internet and the building agree.
    locations: list[str] = []
    #: The call numbers of those copies that carry a prefix or an own number,
    #: each once, sorted (owner, Q356): what a reader needs to find the shelf
    #: the place names. Library mode only, as `locations` is.
    call_numbers: list[CopyCallNumberOut] = []
    #: A vendor's licensed ebook, a record set's Book: read online through its
    #: links, never on a shelf, so the record shows those in place of
    #: availability, which answers 404 for it (ticket 896). Library mode only,
    #: since no set exists outside it.
    online_only: bool = False
    #: The set's note to readers, such as how to sign in at the vendor: the one
    #: field of the set a reader is shown. Never its name, vendor or key.
    online_note: str | None = None


class VisitBookOut(PublicBookOut):
    """One catalogue record as a reader standing in the library sees it.

    **The public record and four facts about the copies on the shelves**, and
    nothing else (owner, Q19 of ticket 825). It extends `PublicBookOut` rather
    than `BookOut`, so the floor is what the internet is already shown and a
    field added to `BookOut` reaches neither. What the four add, and why each
    is safe, is `tests/schemas/test_public.py::VISIT_ADDS`.

    **For the title, as `PublicAvailabilityOut` is**: every public copy of this
    record's work counts, and a private one counts for nothing either way. A
    copy counts when the library owns it, in any format, so a wishlist row, an
    unchecked import and a withdrawn copy are not copies here.

    **Never a due date or a borrower.** A due date says when a person brings a
    book home and back, which a stranger at a terminal has no business knowing.
    """

    #: How many copies of this title the library owns.
    copies: int = 0
    #: How many of them nobody has out now.
    copies_in: int = 0
    #: Where on the shelves those copies stand, each place once, sorted.
    #: `books.location`, which holds a shelf mark in library mode and a room in
    #: a household; `routers/visit.py` answers 404 outside library mode, so a
    #: room name never reaches this field.
    locations: list[str] = []
    #: The call numbers of those copies, each once, sorted: what
    #: `LibraryBookOut.call_numbers` carries, read by the same rule.
    call_numbers: list[CopyCallNumberOut] = []
