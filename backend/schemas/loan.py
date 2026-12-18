from datetime import date
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from enums import HoldSource, HoldState, LoanRequestStatus, PickupSource, PickupState, ReplacementSource
from models import BORROWER_NAME_MAX, FEE_CAP_MAX_MINOR, names_exactly_one_borrower
from schemas.common import RowIdField, UtcDateTime, UtcDateTimeIn
from schemas.patron import LoanPatronOut
from schemas.user import UserOut

if TYPE_CHECKING:
    # See the note in book.py: these two modules reference each other, the
    # unquoted annotation relies on PEP 649 deferred evaluation, and
    # model_rebuild() in __init__ is what resolves it.
    from schemas.book import BookColumns


class LoanCreate(BaseModel):
    book_id: RowIdField
    #: A member of the library...
    loaned_to_user_id: RowIdField | None = None
    #: ...or somebody with no account at all...
    loaned_to_name: str | None = Field(default=None, max_length=BORROWER_NAME_MAX)
    #: ...or a registered patron. Exactly one of the three. Naming one is an
    #: admin's act alone, since the id leads to a person's contact details:
    #: `routers/loans.py::_refuse_an_unknown_borrower`.
    loaned_to_patron_id: RowIdField | None = None
    # Optional. Most library lending has no deadline, and demanding one would
    # make the common case worse to serve the rare one.
    due_at: UtcDateTimeIn | None = None

    #: "Yes, I know, lend it anyway."
    #:
    #: The only way past a book marked `lending = never`. Without it that book
    #: is a 409 rather than a loan. It is a field on the request and not a
    #: separate endpoint because it changes nothing about the loan that is
    #: created: the same row, reached by an extra deliberate step.
    #:
    #: Deliberately **not** stored. It says something about one request, not
    #: about the loan, and a library that lends a never-lent book to a
    #: sibling has not changed its mind about lending it to anybody else.
    acknowledge_not_lendable: bool = False
    #: "I see it is damaged; lend it anyway." The one way past a copy whose
    #: condition is DAMAGED, which is a 409 `damaged` without it (ticket 853,
    #: owner Q392: warned and confirmed, never refused). Not stored, for the
    #: reason `acknowledge_not_lendable` is not.
    acknowledge_damaged: bool = False
    #: "Lend it past the borrower's loan limit." An admin's alone, in their own
    #: session: a member or a station sending it is refused 403 whether or not
    #: the borrower is at the limit, so a member never passes their own (design
    #: section 5) and a station never names an admin who was not there. Not stored as
    #: sent: a loan it passed stores who passed it, in
    #: `Loan.lent_past_limit_by_user_id`, and one within the limit stores nothing.
    acknowledge_limit: bool = False

    @model_validator(mode="after")
    def _exactly_one_borrower(self) -> LoanCreate:
        """Both or neither is a 422, never a loan nobody can be asked about.

        **The rule itself is `models.names_exactly_one_borrower`, called rather
        than restated.** The database says the same thing through
        `models.ONE_BORROWER_SQL`, which is where that constraint's own text
        comes from. This layer exists so the caller gets a 422 naming the field
        rather than a 500 from a constraint violation, which is a different job
        from deciding what the rule is.

        **The strip happens before the question, not after**, because the
        predicate reads `''` the way SQL does: a value, and therefore a second
        borrower beside a member id. Normalising first is what turns a member
        plus an empty name into a member plus no name, which is what the column
        holds and what this route has always accepted. Asking first and
        normalising after would refuse it.

        **`strip()` here and `strip(" ")` in the predicate, deliberately.** This
        line decides what is fit to store and a name of one tab identifies
        nobody; the predicate answers what the constraint will accept, and
        SQLite's `trim()` strips spaces alone. So this layer is the stricter of
        the two on purpose, and a tab reaches the column only through a writer
        that does not come this way.
        """
        self.loaned_to_name = (self.loaned_to_name or "").strip() or None
        if not names_exactly_one_borrower(
            self.loaned_to_user_id, self.loaned_to_name, patron_id=self.loaned_to_patron_id
        ):
            raise ValueError(
                "Name exactly one borrower: loaned_to_user_id, loaned_to_name or loaned_to_patron_id."
            )
        return self


class LoanOut(BaseModel):
    id: int
    book_id: int
    # At most one of these two is set: a loan to a patron, or one whose borrower
    # was erased, sets neither. `models.ONE_BORROWER_SQL` is the one place that
    # rule is spelled. `loaned_to` is the member's full record and is None for
    # an external borrower, whose name is all there is.
    loaned_to_user_id: int | None
    loaned_to_name: str | None = None
    #: Read off the row and never served: `to_patron` is what leaves.
    loaned_to_patron_id: int | None = Field(default=None, exclude=True)
    #: Set by `_says_whether_a_patron_has_it` and never by a caller. A patron
    #: is an admin's to read (`models.Patron`), and every member who sees a
    #: book reads its loan, hence a flag rather than the id.
    #:
    #: **A plain field and not a `computed_field`**, which pydantic marks
    #: `readOnly` in the schema; `frontend/tests/committedSchema.ts` refuses a
    #: keyword no reader of the schema models, and this one says nothing a
    #: reader needs. `model_config` below is what keeps it `required`.
    to_patron: bool = Field(
        default=False,
        description=(
            "Whether the borrower is a registered patron. A flag and not the id, so a "
            "member learns that a patron has the book and never which one. Without it "
            "a patron's loan and an erased borrower's would read alike, both naming nobody."
        ),
    )
    #: Who the patron is, for an admin alone and None for everyone else (owner,
    #: 2026-11-20). Filled per viewer by `serialisation.loan_patron`, never off
    #: the row, so a route that forgets it serves nobody's name rather than
    #: somebody's.
    patron: LoanPatronOut | None = None
    #: Named apart from the relationship on purpose, so `from_attributes` never
    #: fills it off the row: `routers/loans.py::_to_out` fills it for an admin
    #: alone, as `patron` is, and a route that forgets it serves nothing. The
    #: trace's own user, not `loaned_by`: the two are one today only because
    #: `_lend` writes the lender, and the name shown should not rest on that.
    past_limit_by: UserOut | None = Field(
        default=None,
        description=(
            "The admin who lent this loan past the borrower's loan limit, for an admin "
            "alone. Null for anybody else and for a loan within the limit."
        ),
    )
    loaned_by_user_id: int
    loaned_at: UtcDateTime
    # None while the book is still out. This is what marks a loan "active";
    # there is at most one such row per book.
    returned_at: UtcDateTime | None
    #: When the loan was declared lost, the same instant as `returned_at`, or
    #: null for a loan that came back or is still out. What tells a lost close
    #: from a return: a client shows "Lost" where it would show "Returned".
    #: Who declared it is not served.
    lost_at: UtcDateTime | None = None
    #: When the borrower said this loan came back and nobody found it, or null
    #: (ticket 844). Set on an open loan, it stops the chase and the overdue
    #: count; kept on a loan that came back since. Who recorded it is not served.
    claimed_returned_at: UtcDateTime | None = None
    # Optional, and only meaningful while the loan is open. `is_overdue` is
    # computed rather than stored: a stored flag would be wrong from the moment
    # the deadline passed until something wrote to the row.
    due_at: UtcDateTime | None = None
    is_overdue: bool = False
    #: A reading room loan: lent for the day inside the building, due at
    #: closing and never renewed (`models.Loan.in_building`). Read off the loan,
    #: never the shelf, so it holds after the shelf's mark changes.
    in_building: bool = False
    #: How many whole days past the deadline, and 0 when there is none.
    #:
    #: Read together with `is_overdue`, which is what tells 0 meaning "not
    #: overdue" apart from 0 meaning "overdue since this morning". A nullable
    #: field would have moved that same check into every caller and into the
    #: generated client's types for no gain.
    days_overdue: int = Field(default=0, ge=0)
    #: How long the book has been away, in whole days, stopping at the return.
    #:
    #: The one number that is meaningful for every loan: most lending here has
    #: no deadline, so a household reading only `days_overdue` has nothing to
    #: go on. Both come from `lending`, which is the only place either is
    #: computed.
    days_out: int = Field(default=0, ge=0)
    #: Filled per viewer by `fees.accruing`, never off the row, so a route that
    #: forgets it serves nothing rather than a figure to the wrong reader.
    accruing_minor: int | None = Field(
        default=None,
        ge=0,
        description=(
            "What this loan would owe if it came back now, in minor units of the "
            "library's currency: for an admin, on an open loan charged under an "
            "overdue rule while fees are in force, and 0 until it is late. Null for "
            "anybody else and for every other loan."
        ),
    )
    #: The book this loan is of, when the caller asked for it.
    #:
    #: **`BookColumns`, not `BookOut`.** A loan payload has no viewer to answer
    #: for, and this was the wider type: `LoanOut.model_validate(loan)` builds
    #: the nested book off the ORM relationship, which cannot answer any of the
    #: twelve per viewer fields, so it took their defaults and every single loan
    #: route served a book reading `my_status: unread`, `copy_count: 1` and an
    #: empty `discuss_with` whoever asked. Nothing was red, because a default
    #: validates.
    #:
    #: The list route did not have that defect, and the way it avoided it is the
    #: argument for this type rather than against it: it ran every book on the
    #: page through `books_to_out` a second time, eight statements, to fill
    #: twelve fields no client reads. The only reader of this object takes
    #: `title`, `author` and `cover_url`.
    #:
    #: `BookOut` cannot be built this way at all now: its per viewer half is
    #: required and `BookOut.seen_by` is the one place it is supplied.
    book: BookColumns | None = None
    loaned_to: UserOut | None = None
    loaned_by: UserOut | None = None
    #: `json_schema_serialization_defaults_required`: the response schema marks
    #: every defaulted field required, which is the truth of a response, since
    #: the server always sends each one. Without it `to_patron` reaches the
    #: client typed optional, and a fixture or a component that omits it type
    #: checks and renders "Loaned to " with nobody after it.
    model_config = {"from_attributes": True, "json_schema_serialization_defaults_required": True}

    @model_validator(mode="after")
    def _says_whether_a_patron_has_it(self) -> LoanOut:
        """`to_patron` off the row's patron id, so no construction site can disagree with it."""
        self.to_patron = self.loaned_to_patron_id is not None
        return self


class ReturnedLoanOut(LoanOut):
    """The loan a return closed, and whether the copy came in for a hold.

    Its own type rather than a field of `LoanOut`, which every loan route
    answers and none of the others could fill truthfully."""

    held: bool = Field(
        description=(
            "Whether this return put the copy aside for the first patron in its title's "
            "queue, so whoever holds it takes it to the hold desk rather than the shelf."
        ),
    )


class MyOverdueOut(BaseModel):
    """What the in app reminder tells one member, which is a number.

    **A count and no titles, and that is a design decision rather than a
    shortcut.** The banner it feeds says how many and links onward, which is the
    shape `UnconfirmedBanner` already uses on the same page. Titles would put
    catalogue content, including the reader's own private books, into a second
    response for no gain: the list one click away already renders them, already
    through the Shelf, and already knows how to page.

    **The list is `GET /api/loans/overdue`, not the loans list.** Both were once
    called the same thing here, and they are two different sets: only the first
    applies `overdue_for_viewer`, which is what this number is counted with.

    `enabled` is here so a household that switched the channel off sees nothing
    rather than a banner it cannot explain, and so the frontend does not have to
    read the admin-only settings record to find out.
    """

    enabled: bool
    count: int = Field(default=0, ge=0)


class LoanRequestOut(BaseModel):
    """One request to lend a copy on an approval shelf, as its requester or an admin reads it.

    The borrower as the member asked, read the way `LoanOut` reads it: a
    member or a free name, or `to_patron` with the patron named for an admin
    alone (`patron`, filled by `routers/loans._requests_out`).
    """

    id: int
    book_id: int
    #: The copy's title, so the queue names what is asked for. Filled by
    #: `routers/loans._requests_out` off the Shelf, never off the row.
    book_title: str = ""
    status: LoanRequestStatus
    requested_by: UserOut
    loaned_to: UserOut | None = None
    loaned_to_name: str | None = None
    #: Read off the row and never served, for `LoanOut.loaned_to_patron_id`'s reason.
    loaned_to_patron_id: int | None = Field(default=None, exclude=True)
    to_patron: bool = False
    patron: LoanPatronOut | None = None
    due_at: UtcDateTime | None = None
    requested_at: UtcDateTime
    decided_by: UserOut | None = None
    decided_at: UtcDateTime | None = None
    #: Where the pickup an approval filed stands: `requested` or `fetching`
    #: while the copy is being fetched, `ready` on the counter, `collected` once
    #: lent, `cancelled`, or `lapsed` once a ready copy was not collected in
    #: time. Null while pending or closed unapproved, and for a request approved
    #: before approval filed pickups, whose loan issued at once. Filled by
    #: `routers/loans._requests_out`.
    pickup: PickupState | None = None
    model_config = {"from_attributes": True, "json_schema_serialization_defaults_required": True}

    @model_validator(mode="after")
    def _says_whether_a_patron_has_it(self) -> LoanRequestOut:
        """`to_patron` off the row's patron id, as `LoanOut` reads it."""
        self.to_patron = self.loaned_to_patron_id is not None
        return self


class LoanRequestApproval(BaseModel):
    """An admin's approval of a request, with the once acknowledgement `LoanCreate` carries."""

    #: For a copy marked `lending = never` at approval: a 409 `not_lendable`
    #: without it, as at `POST /api/loans`. Not stored, for `LoanCreate`'s reason.
    acknowledge_not_lendable: bool = False


class HoldCreate(BaseModel):
    """The desk placing a patron in a title's queue (ticket 843).

    **A copy, never a bare title id**: the door resolves `book_id` through
    the Shelf and takes its title, so a hold never names a title the desk
    could not see.
    """

    book_id: RowIdField
    patron_id: RowIdField
    #: The patron's last day of wanting it (owner, Q204); none by default.
    not_wanted_after: date | None = None
    #: An admin's say that the patron may pass their limit of open requests,
    #: stored on the hold as the trace (Q145). A member sending it is refused.
    override_limit: bool = False


class HoldOut(BaseModel):
    """One hold, as the desk that placed it reads it."""

    id: int
    state: HoldState
    placed_at: UtcDateTime
    not_wanted_after: date | None = None
    suspended_until: date | None = None
    #: Its place in the title's queue while it waits, else null.
    position: int | None = None
    model_config = {"from_attributes": True, "json_schema_serialization_defaults_required": True}


class HoldPlacedOut(BaseModel):
    """What placing a hold did: queued the patron, or put a copy that was in aside for them."""

    outcome: Literal["hold", "pickup"]
    #: The waiting hold, where the outcome is `hold`.
    hold: HoldOut | None = None
    #: The pickup filed, where the outcome is `pickup`.
    pickup_id: int | None = None
    #: The copy put aside stands on a reading room shelf, so collected it is
    #: lent for the day (ticket 848); false where the outcome is `hold`.
    in_building: bool = False
    model_config = {"json_schema_serialization_defaults_required": True}


class HeldForOut(BaseModel):
    """A copy put aside for the first in its title's queue, as the desk is told it (ticket 843).

    **The slip's name form** (owner, Q113 of ticket 825): the surname and the
    initial of the given names, for "Held for SURNAME, I.", and **no card
    digit**, so a screen turned to the counter names the patron no further.
    `initial` is null for a patron known by one name alone. `in_building`:
    the copy stands on a reading room shelf, so collected it is lent for the
    day (ticket 848), and the slip says it is to be read in the room.
    """

    pickup_id: int
    surname: str
    initial: str | None = None
    in_building: bool = False
    model_config = {"json_schema_serialization_defaults_required": True}


class HoldQueueEntryOut(BaseModel):
    """One place in a title's queue, as the desk reads it.

    **Names by Q107**: a member reads the surname, the given names and the
    card's last four; `card_number` is an admin's alone, null for a member.
    No address and no contact: the record one click away has them.
    """

    id: int
    position: int
    source: HoldSource
    placed_at: UtcDateTime
    not_wanted_after: date | None = None
    suspended_until: date | None = None
    surname: str
    given_names: str | None = None
    card_last_four: str
    card_number: str | None = None
    model_config = {"json_schema_serialization_defaults_required": True}


class PickupInboxEntryOut(BaseModel):
    """One pickup on a fetch inbox list: the copy, where it stands, and who it is for.

    **Names by Q107**, as `HoldQueueEntryOut`: a patron's surname, given names
    and the card's last four for a member; `card_number` is an admin's alone,
    and never a station's, a screen shared at the counter.
    `name` is a typed borrower's, `username` a member's.
    No address and no contact.
    """

    id: int
    state: PickupState
    source: PickupSource
    book_id: int
    title: str
    author: str | None = None
    accession: str | None = None
    location: str | None = None
    collection: str | None = None
    requested_at: UtcDateTime
    ready_at: UtcDateTime | None = None
    expires_at: UtcDateTime | None = None
    surname: str | None = None
    given_names: str | None = None
    card_last_four: str | None = None
    card_number: str | None = None
    name: str | None = None
    username: str | None = None
    model_config = {"json_schema_serialization_defaults_required": True}


class PickupInboxCountsOut(BaseModel):
    """How many pickups wait on each fetch inbox list, for the viewer."""

    to_fetch: int
    on_the_counter: int
    to_put_back: int
    to_fill: int


class PickupOut(BaseModel):
    """A pickup after an inbox verb.

    `passed_on_to_book_id` is the copy a Not found passed it to, if any.
    `held_for` names who a put back copy was kept for instead, as the desk
    return names it (ticket 843): the copy stays in hand rather than going
    to its shelf.
    """

    id: int
    book_id: int
    state: PickupState
    ready_at: UtcDateTime | None = None
    expires_at: UtcDateTime | None = None
    put_back_at: UtcDateTime | None = None
    passed_on_to_book_id: int | None = None
    held_for: HeldForOut | None = None
    model_config = {"from_attributes": True, "json_schema_serialization_defaults_required": True}


class FillableHoldOut(BaseModel):
    """A title on the To fill list: the first in its queue, and the copy in for them (ticket 843).

    **Names by Q107**, as `HoldQueueEntryOut`: the card's last four for a
    member; `card_number` is an admin's alone, and never a station's.
    `book_id` and the shelf fields name the copy a Fill puts aside.
    `in_building`: the copy stands on a reading room shelf, so collected it is
    lent for the day (ticket 848), as `HeldForOut` says once it is filled.
    """

    hold_id: int
    placed_at: UtcDateTime
    book_id: int
    title: str
    author: str | None = None
    accession: str | None = None
    location: str | None = None
    collection: str | None = None
    surname: str
    given_names: str | None = None
    card_last_four: str
    card_number: str | None = None
    in_building: bool = False
    model_config = {"json_schema_serialization_defaults_required": True}


class DeclareLostIn(BaseModel):
    """What a declare lost charges as the replacement (ticket 844, owner Q183).

    **Left out, the computed amount** (`fees.replacement_for`): the copy's
    price in the library's currency, else the library's default, else none.
    Sent, it is an admin's judgement, as a hand charge is: a number charges
    that amount, recorded as typed, and null charges no replacement. Only an
    admin in their own session may send it; the no fees mark never stops it.

    **An unknown key is refused with 422** rather than dropped: `{"amount": 500}`
    read as nothing sent would charge the computed amount the admin meant to
    replace.
    """

    model_config = ConfigDict(extra="forbid")

    amount_minor: int | None = Field(default=None, ge=1, le=FEE_CAP_MAX_MINOR)


class DueDateIn(BaseModel):
    """The due date staff type on an open loan (ticket 857, owner Q384)."""

    model_config = ConfigDict(extra="forbid")

    due_at: UtcDateTimeIn


class LostRunOut(BaseModel):
    """How many loans an automatic declare lost closed (ticket 844)."""

    declared: int = Field(ge=0)


class ReplacementOut(BaseModel):
    """What a declare lost of this loan would charge with no amount typed, so
    the dialog can prefill it and name where it came from. All null where
    nothing would be charged: fees off, a loan to no patron, the no fees mark,
    or no price and no default."""

    amount_minor: int | None
    source: ReplacementSource | None
    processing_minor: int | None
