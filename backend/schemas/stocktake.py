"""What a stocktake sends and reads. `stocktaking.py` holds the rules.

**No person on any of these**, like the desk's: a copy out on loan says so and
never to whom.
"""

from typing import Annotated, Final, Self

from pydantic import AfterValidator, BaseModel, Field, model_validator

from accession import without_wedge_noise
from enums import CollectionAccess, OwnershipStatus
from models import LOCATION_MAX, STOCKTAKE_CLIENT_ID_MAX, STOCKTAKE_CODE_MAX
from schemas.common import RowIdField, UtcDateTime, UtcDateTimeIn
from stocktaking import StocktakeMatch

#: The most sightings one push carries. A shelf walked offline is pushed in
#: batches of this many, and ticket 34's queue sends no more.
SIGHTINGS_PER_BATCH_MAX: Final = 200

#: The shape a stocktake closed now freezes. Stored with each report, so a
#: reader tells a report that lacks a field from one where it is empty.
FROZEN_VERSION: Final = 2


def _a_code_as_scanned(value: str) -> str:
    """The code without the wedge's noise at either end, refused when nothing printable is left.

    A control character inside is refused rather than stored, because nothing
    this app prints or a publisher prints carries one and Postgres refuses a NUL.
    """
    code = without_wedge_noise(value)
    if not code or not code.isprintable():
        raise ValueError("A scanned code is printable characters.")
    return code


class StocktakeIn(BaseModel):
    """The shelf to walk: a location, spelt as `GET /api/books/locations` lists it, or a collection.

    Exactly one of the two (ticket 824 phase 4, owner Q257). A collection is
    named by its id from `GET /api/collections`; one the caller may not
    be told of answers as an id no row carries.
    """

    location: str | None = Field(default=None, min_length=1, max_length=LOCATION_MAX)
    collection_id: RowIdField | None = None

    @model_validator(mode="after")
    def _one_shelf(self) -> Self:
        if (self.location is None) == (self.collection_id is None):
            raise ValueError("Name a location or a collection, not both.")
        return self


class StocktakeCollectionOut(BaseModel):
    """The collection a stocktake walks, as its reader may be told of it.

    With its mark, which tells the walker nothing the name did not: Shelving
    withholds a restricted one from a member altogether. The walk offers to
    file copies here by it (owner, Q263 of ticket 824).
    """

    id: int
    name: str
    access: CollectionAccess


class StocktakeFileIn(BaseModel):
    """The copies a walk of a collection files into it: `BulkRequest.book_ids`' cap."""

    book_ids: list[RowIdField] = Field(min_length=1, max_length=500)


class StocktakeSightingIn(BaseModel):
    """One scan: what was read, when, and the device's own name for it."""

    scanned: Annotated[
        str, Field(min_length=1, max_length=STOCKTAKE_CODE_MAX), AfterValidator(_a_code_as_scanned)
    ]
    seen_at: UtcDateTimeIn
    #: Unique within the stocktake, so a batch pushed twice adds nothing. A
    #: device that reuses one, a counter reset by a reinstall, loses the later
    #: scan with a 200, so it names each scan by a UUID.
    client_id: str = Field(min_length=1, max_length=STOCKTAKE_CLIENT_ID_MAX, pattern=r"^[A-Za-z0-9_-]+$")


class StocktakeTickIn(BaseModel):
    """One copy the walker chose from a search (ticket 830), as a scan is sent.

    An owned copy without an accession number is numbered by the tick, so it
    scans on the next walk; a copy that is not owned is refused (owner, Q98).
    """

    book_id: RowIdField
    seen_at: UtcDateTimeIn
    #: As `StocktakeSightingIn.client_id`: a tick sent twice adds nothing.
    client_id: str = Field(min_length=1, max_length=STOCKTAKE_CLIENT_ID_MAX, pattern=r"^[A-Za-z0-9_-]+$")


class StocktakeSightingsIn(BaseModel):
    """A batch of scans, as a device pushes them."""

    sightings: list[StocktakeSightingIn] = Field(min_length=1, max_length=SIGHTINGS_PER_BATCH_MAX)


class StocktakeCopyOut(BaseModel):
    """One copy in a stocktake's report: what it is and where it is recorded as living.

    `matched_by` is how a scan named a seen copy: `label`, its own accession
    label or existing number; `isbn`, which may be another copy of the title; or
    `search`, chosen by the walker from a search. None on a copy not seen, and
    on every copy of a report frozen without it.
    """

    book_id: int
    title: str
    author: str | None = None
    accession: str | None = None
    isbn: str | None = None
    location: str | None = None
    matched_by: StocktakeMatch | None = None
    #: The copy's ownership when the report was read, or as it stood at close
    #: on a frozen report, and null on one frozen without it: a lost copy
    #: listed unexpected is one the walker found (ticket 844).
    ownership: OwnershipStatus | None = None
    #: On a copy seen while out whose own label or a search tick named it, the
    #: open loan the walk saw, and only while that loan is still open: the one
    #: "Return it now" returns (ticket 866). Null on every other copy. An ISBN
    #: names a title (owner, Q189), so a copy it named carries none.
    loan_id: int | None = Field(
        default=None,
        description=(
            "On a copy seen while out and named by its own label or a search tick, the loan "
            "the walk saw it out on, while that loan is still open; null otherwise."
        ),
    )


class StocktakeCandidateOut(BaseModel):
    """A copy a walker's search found, with what tells it from another copy of the title.

    The number, its existing number and where it is recorded, so the walker
    chooses the exact copy in their hand (ticket 830).
    """

    book_id: int
    title: str
    author: str | None = None
    accession: str | None = None
    existing_number: str | None = None
    location: str | None = None


class StocktakeReportOut(BaseModel):
    """What a stocktake found. Each copy is in at most one of the four copy lists.

    `missing` is expected here, not seen and not on loan; `on_loan` is expected
    and out; `unexpected` was seen here and is recorded elsewhere; `seen_while_out`
    was seen though recorded as out, a return never recorded. `unknown` holds
    the codes no copy was left to account for, in scan order; none of them
    created a Book.
    """

    sightings: int = Field(ge=0)
    missing: list[StocktakeCopyOut]
    on_loan: list[StocktakeCopyOut]
    unexpected: list[StocktakeCopyOut]
    seen_while_out: list[StocktakeCopyOut]
    unknown: list[str]


class StocktakeOut(BaseModel):
    """A stocktake and its report: derived on read while open, frozen at close."""

    id: int
    #: The location walked; null on a walk of a collection.
    location: str | None = None
    #: The collection walked, while its reader may be told of it: null on a
    #: walk of a location, and on one of a collection since deleted or hidden.
    collection: StocktakeCollectionOut | None = None
    started_at: UtcDateTime
    closed_at: UtcDateTime | None = None
    report: StocktakeReportOut


class StocktakeSightingsOut(BaseModel):
    """What a push did. The report is `GET /api/stocktakes/{id}`'s, not every push's."""

    id: int
    #: The scans the stocktake holds now.
    sightings: int = Field(ge=0)
    #: The scans this batch added: a repeated `client_id` adds none.
    added: int = Field(ge=0)


class StocktakeStartedOut(BaseModel):
    """An open stocktake, as the caller's list names it, so a device that lost the id resumes."""

    id: int
    location: str | None = None
    collection: StocktakeCollectionOut | None = None
    started_at: UtcDateTime


class StocktakeFrozenCopy(BaseModel):
    """A copy as a closed stocktake stores it.

    **Separate from `StocktakeCopyOut`, and every field added here takes a
    default**: frozen rows outlive every release, so a required field added
    later fails every stocktake closed before it with a 500.
    """

    book_id: int
    title: str
    author: str | None = None
    accession: str | None = None
    isbn: str | None = None
    location: str | None = None
    #: Its ownership at the time, so a lost copy seen can be found (ticket 844).
    ownership: OwnershipStatus | None = None
    #: The starter added it, so it stays listed after they delete it.
    own: bool = False
    #: How a scan named it; None when unseen, and on a row frozen without it.
    matched_by: StocktakeMatch | None = None
    #: The open loan the walk saw on a copy seen while out that a label or a
    #: search tick named (`StocktakeCopyOut.loan_id`); None otherwise.
    loan_id: int | None = None


class StocktakeFrozen(BaseModel):
    """The report as a closed stocktake stores it in `frozen_result`. Defaults as `StocktakeFrozenCopy`.

    **`seen` and `searched` arrived with version 2** for the library
    statistics (`analytics`): the expected copies seen, and the copies a search
    tick accounted for. **Ids, never counts**: the statistics recount each over
    the copies their reader may count, so a starter's private copy ticked on
    their own walk counts in nobody else's figure (design 8). A version 1
    report has neither, and the figures read from it say they are partial
    rather than reading zero.
    """

    version: int = FROZEN_VERSION
    sightings: int = 0
    missing: list[StocktakeFrozenCopy] = []
    on_loan: list[StocktakeFrozenCopy] = []
    unexpected: list[StocktakeFrozenCopy] = []
    seen_while_out: list[StocktakeFrozenCopy] = []
    unknown: list[str] = []
    #: The expected copies seen, by id. Empty on a version 1 report.
    seen: list[int] = []
    #: The copies a search tick accounted for, by id. None on a version 1 report.
    searched: list[int] | None = None
