"""Lending: lending a book, returning it, and the overdue lists and reminders."""

import contextlib
from collections.abc import Callable, Container, Mapping
from datetime import UTC, date, datetime
from typing import Annotated, Any, Final, Literal, cast

import anyio.from_thread
from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import CursorResult, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Query as RowQuery
from sqlalchemy.orm import Session, joinedload

import accession
import ageing
import analytics
import circulation
import config
import desk_holds
import fees
import lending
import lifecycle
import notifications
import patron_access
import patrons
import printing
import serialisation
import settings_store
import staff_log
import tallies
from auth import SettingsAdmin, get_current_user, require_admin, station_route
from database import hold_book_ceilings
from dependencies import CurrentUser, DbSession, Paging, RowId, library_mode_only
from enums import (
    BookCondition,
    HoldSource,
    InboxSort,
    InboxTab,
    LendingWillingness,
    LoanDoor,
    LoanRequestStatus,
    OwnershipStatus,
    PickupSource,
    ReplacementSource,
    SettingKey,
)
from lending import Loans
from models import (
    Book,
    Collection,
    Fee,
    Hold,
    Loan,
    LoanRequest,
    LoanRule,
    Patron,
    PatronCategory,
    Pickup,
    User,
)
from refusals import refuses
from routers import printing as print_doors
from routers.fees import CATEGORY_RETIRED, CategoryById
from schemas import (
    CategoryTermsOut,
    CirculationItemOut,
    CirculationMonthOut,
    CirculationOut,
    CirculationStatisticsOut,
    CirculationYearOut,
    ClosedDaysIn,
    ClosedDaysOut,
    DeskCardIn,
    DeskCardOut,
    DeskCheckoutIn,
    DeskResultOut,
    DeskScanIn,
    FillableHoldOut,
    HeldForOut,
    HoldCreate,
    HoldOut,
    HoldPlacedOut,
    HoldQueueEntryOut,
    LoanCreate,
    LoanOut,
    LoanRequestApproval,
    LoanRequestOut,
    LoanRuleIn,
    MemberCategory,
    MyOverdueOut,
    OverdueNotifyResult,
    Page,
    PatronHoldDates,
    PickupInboxCountsOut,
    PickupInboxEntryOut,
    PickupOut,
    PruneOut,
    RetentionIn,
    RetentionOut,
    ReturnedLoanOut,
    ShelfTermsIn,
    ShelfTermsOut,
    TermsKeyOut,
    UserOut,
)
from schemas.common import MAX_ROW_ID
from schemas.desk import BookDropOut, DeskLendIn, DeskReturnIn
from schemas.loan import DeclareLostIn, DueDateIn, LostRunOut, ReplacementOut
from schemas.patron_record import (
    AccruedFeeOut,
    DeskHoldCodeOut,
    DeskHoldIn,
    DeskHoldOut,
    HeldScanIn,
    RecordScanIn,
    RecordScanOut,
)
from shelf import Shelf, joined_station
from shelving import Shelving

router = APIRouter(prefix="/api/loans", tags=["loans"])


def _now() -> datetime:
    """The clock every loan in one response is measured against.

    Naive UTC, because that is what the three datetime columns hold.

    **Read once per request and threaded down**, which is asserted rather than
    described: `TestOneClockPerRequest` counts the calls on every route in this
    file and every one of them is 1. The sentence was here first and was false
    on two routes of three, because `list_overdue` read a clock for its query
    and `_to_out_many` then read a second for the rows it returned, at a
    different instant. Two loans lent in the same second could straddle a
    midnight between those two reads and come back a day apart, and a mutation
    to a per row clock was uncaught.

    Threading the **query's** clock into the serialisation is the half that is
    easy to lose in a refactor and is worth more than the tidiness: a row
    `due_at < now` selected is then a row `is_overdue` calls overdue, by
    construction rather than by the two instants happening to fall the same
    side of a deadline.
    """
    return datetime.now(UTC).replace(tzinfo=None)


def _to_out_many(loans: list[Loan], now: datetime, db: Session, viewer: User) -> list[LoanOut]:
    """Serialise a page of loans.

    **This used to run every book on the page through `books_to_out` a second
    time**, because the nested book was a `BookOut` and a bare `model_validate`
    could not fill its per request half: every book on the loans page reported
    `my_status: "unread"` and `active_loan: null` whatever the reader had
    actually done with it. That was eight statements to fill twelve fields no
    client reads, and it fixed the list route while the two single loan routes
    kept the defect.

    `LoanOut.book` is a `BookColumns` now, which a Book row answers by itself,
    so there is nothing per request left to fill and no second pass to make.
    The field's docstring carries the reasoning.

    `now` is the caller's, so a page is serialised against the same instant its
    query was filtered with. See `_now`.

    `viewer` decides whether a patron is named: `patrons.named_on_loans`, one
    statement for the page and none for a member.
    It decides `accruing_minor` the same way, through `fees.accruing`, and
    `past_limit_by` through `_traced_by`.
    """
    named = patrons.named_on_loans(db, viewer, loans)
    owed = fees.accruing(db, viewer, loans, now)
    traced = _traced_by(db, viewer, loans)
    return [_to_out(loan, now, named, owed, traced) for loan in loans]


def _to_out(
    loan: Loan,
    now: datetime,
    named: Mapping[int, Patron],
    owed: Mapping[int, int],
    traced: Mapping[int, User],
) -> LoanOut:
    """Serialise a loan, computing the three clock facts rather than reading them.

    A stored flag would be wrong from the moment the deadline passed until
    something happened to write to the row, which for a forgotten loan is
    exactly never. A returned loan is never overdue, however late it was: the
    field answers "chase this", not "was this late".

    All three come from `lending` and none of them is spelled out here, which
    is the point of that module: `is_overdue` was inline in this function and
    `days_overdue` was inline in `notifications.build_digest`, so a badge and a
    digest line could have come to disagree about the same loan.

    `now` is the caller's, so every row on one page is measured against one
    clock. See `_now`.
    """
    out = LoanOut.model_validate(loan)
    out.is_overdue = lending.is_overdue(loan, now)
    out.days_overdue = lending.days_overdue(loan, now)
    out.days_out = lending.days_out(loan, now)
    out.patron = serialisation.loan_patron(loan, named)
    out.accruing_minor = owed.get(loan.id)
    trace = None if loan.lent_past_limit_by_user_id is None else traced.get(loan.lent_past_limit_by_user_id)
    out.past_limit_by = None if trace is None else UserOut.model_validate(trace)
    return out


def _traced_by(db: Session, viewer: User, loans: list[Loan]) -> dict[int, User]:
    """The admins who lent any of `loans` past a limit, by id: one statement, none for a member.

    Who passed a limit is an admin's to read, as the patron is (`LoanOut`), so
    a member gets an empty map and every row serves null. A page with no trace
    on it issues nothing, so the statement counts of the loan pages hold.
    """
    ids = {loan.lent_past_limit_by_user_id for loan in loans if loan.lent_past_limit_by_user_id is not None}
    if not viewer.is_admin or not ids:
        return {}
    return {user.id: user for user in db.query(User).filter(User.id.in_(ids))}


def _loan_with_relations(loan_id: int, db: Session, viewer: User, now: datetime) -> LoanOut:
    """One loan, scoped to the caller and loaded through the one plan.

    **The scope is new and the answers are not.** This was `db.query(Loan)`
    with no viewer on it, and it was safe because both callers resolved first:
    `create_loan` fetches the Book through the Shelf and then creates the row,
    and `return_loan` reads the loan through `Loans.seen_by`. Safe by the
    callers is the shape every privacy pass in this tree is blind to by
    construction, and `tests/test_shelf.py`'s own inventory of reads past a
    viewer did not carry this one. A third caller would have inherited a
    helper that reads any loan in the Library by id.

    **`Loans.seen_by`, so the predicate is on the query**, which makes the 404
    for a loan over a Book the caller cannot see a property of the statement
    rather than of who happens to call this. `with_id` states why that is a
    404 and never a 403.

    **The door's plan, not a third copy of it.** This asked for the book and
    the two people and stopped, so four nested relations of the book, its
    uploader, its tags, its classifications and its identifiers, lazy loaded
    one statement each on a response that renders all of them. The list routes
    have used `lending.RENDERED` since the loan door landed; these two kept the
    hand written trio they had before it, which is the divergence no guard on
    the other side could see.
    """
    loan = Loans.seen_by(db, viewer.id).rendered().with_id(loan_id)
    if loan is None:
        raise HTTPException(status_code=404, detail="Loan not found")
    return _to_out(
        loan,
        now,
        patrons.named_on_loans(db, viewer, [loan]),
        fees.accruing(db, viewer, [loan], now),
        _traced_by(db, viewer, [loan]),
    )


@router.get("", response_model=Page[LoanOut])
def list_loans(
    db: DbSession,
    current_user: CurrentUser,
    paging: Paging,
    active_only: bool = True,
    overdue_only: bool = False,
) -> Page[LoanOut]:
    now = _now()
    # `Loans.seen_by`, which is rooted at the shelf and joined outward to
    # `loans`, so the privacy predicate is on the query by construction. A loan
    # of a book the caller cannot see would otherwise disclose its title and
    # who has it, straight through the loans list.
    #
    # **Library mode changes nothing here, and that is a finding rather than an
    # omission.** The mode was asked to let a member see loans on every book
    # that is not private, and `visible_to` has always admitted every non
    # private book: this list is rooted at the Shelf and applies no
    # lender-or-borrower arm, so it already answers with every loan over one.
    # Narrowing it to exactly "not private" would be the only change available
    # and it is the wrong direction, because it would drop the viewer's **own**
    # private books out of their own loan list. The relaxation the mode really
    # carries is `notifications.sees_every_loan`, which is a clause about the
    # loan's parties and not about the book. See `docs/decisions.md`.
    loans = Loans.seen_by(db, current_user.id)

    if active_only:
        loans = loans.open()

    if overdue_only:
        # Filtered in SQL rather than by serialising the whole list and
        # discarding most of it, so `total` and the paging stay honest.
        # Implies active: a returned loan is closed, whenever it came back, so
        # asking for both costs a redundant clause and nothing else.
        loans = loans.overdue(now)

    # SQLite's CURRENT_TIMESTAMP has only second resolution, so loans recorded
    # in the same second tie on loaned_at. id breaks the tie and keeps both the
    # ordering and the paging stable.
    #
    # The ordering is the argument and the eager loading is not: this route and
    # `list_overdue` differ by exactly this pair of clauses and by nothing
    # else, which is why `lending.RENDERED` could be one plan and this could
    # not. What that plan costs, and the measurement behind each option, is
    # written there.
    rows, total = loans.page(
        paging.offset,
        paging.limit,
        Loan.loaned_at.desc(),
        Loan.id.desc(),
    )

    return Page[LoanOut](
        items=_to_out_many(rows, now, db, current_user),
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


#: The `detail.code` on the 409 a never-lent book answers with.
#:
#: A code beside the sentence rather than the sentence alone, because the
#: client has to *branch* on this one: it puts a confirmation in front of the
#: lend button and resends. Matching on the prose would break the moment the
#: prose was reworded or translated, and the two 409s this endpoint raises
#: (already out, never lent) mean entirely different things to the reader.
NOT_LENDABLE: Final = "not_lendable"


#: The `detail.code` on the 409 a digital copy answers with: such a copy is
#: requested and granted on its book, never lent. Which copies those are is
#: `lending.is_requested_not_lent`.
DIGITAL_COPY: Final = "digital_copy"


#: The `detail.code` on the 409 a withdrawn copy answers with, at every lending
#: door: `OwnershipStatus.WITHDRAWN` is off the shelf and not lent.
WITHDRAWN: Final = "withdrawn"

#: The same for a lost copy (`OwnershipStatus.LOST`, ticket 844): it is not on
#: the shelf, and a desk return finds it rather than a lend.
LOST: Final = "lost"

#: The same for a vendor's licensed ebook (`OwnershipStatus.LICENSED`, ticket
#: 896): there is no copy to lend, only the vendor's link (owner Q209).
LICENSED: Final = "licensed"

#: The `detail.code` on the 409 a copy marked damaged answers with until the
#: lend comes again with `acknowledge_damaged` (ticket 853, owner Q392): a
#: warning the lender confirms, never a refusal. A code, as `NOT_LENDABLE`
#: is, because every lending client branches on it to ask.
DAMAGED: Final = "damaged"

#: What each copy off the shelf is refused a loan with, at every lending door.
_OFF_THE_SHELF: Final = {
    OwnershipStatus.WITHDRAWN: ("A withdrawn copy is not lent.", WITHDRAWN),
    OwnershipStatus.LOST: ("A lost copy is not lent. Scan it back in at the desk once it is found.", LOST),
    OwnershipStatus.LICENSED: ("A licensed ebook is not lent: it is read at the vendor's link.", LICENSED),
}


#: The `detail.code` on the 409 a station's desk answers a reserved copy with.
#: Refused outright, with no acknowledgement to send: a station is a shared
#: device, and the once refusal a session gets is a member's own judgement,
#: which a scanner in somebody else's hands cannot make for them.
RESERVED_AT_A_STATION: Final = "reserved_at_a_station"


#: The `detail.code` on the 409 a copy on a restricted shelf answers with, at
#: every lending door and to an admin as much as anybody: the shelf is the
#: library's own and is never lent (`lending.is_restricted`). Outright, with
#: no acknowledgement to send, since none would make the loan right.
RESTRICTED: Final = "restricted"


#: The `detail.code` on the 409 a member meets lending a copy they already
#: asked an admin to lend, while that request waits.
LOAN_ALREADY_REQUESTED: Final = "loan_already_requested"


#: The `detail.code` on the 409 an approval, a decline or a cancel meets on a
#: request already closed: each closes a pending request and nothing else.
REQUEST_CLOSED: Final = "request_closed"


#: The `detail.code` on the 409 a station's desk answers a copy on an approval
#: shelf with, though the station acts for an admin: the approval is the
#: admin's own judgement, which a scanner in somebody else's hands cannot
#: make for them, as `RESERVED_AT_A_STATION` says.
APPROVAL_AT_A_STATION: Final = "approval_at_a_station"


#: The `detail.code` on the 409 a copy put aside for another borrower's pickup
#: answers with, at every lending door (owner, Q106 of ticket 825): the
#: request is honoured, so a walk in reader cannot take a copy fetched for
#: somebody else. The message names nobody: who it is held for is not the
#: lender's to learn here.
HELD_FOR_ANOTHER: Final = "held_for_another"


#: The `detail.code` on the 409 a copy still out on an open loan answers with,
#: at every lending door: the desk words it rather than showing the general
#: error. A copy put aside for a pickup is never out, so it answers
#: `HELD_FOR_ANOTHER` instead.
ALREADY_OUT: Final = "already_out"


#: The `type` of the 422 a lend of a reading room copy with a typed due date
#: answers with (`_reading_room_due`): the copy is lent for the day, and a
#: later date would send it home under the shelf's mark (ticket 848).
READING_ROOM_DUE: Final = "reading_room_due"

#: The `type` of the 422 a due date typed past the borrower's hard due date
#: answers with, at every lend that takes a typed date and at an edit of an
#: open loan's date (`_typed_due`; owner, Q384 and Q386 of ticket 857).
PAST_HARD_DUE_DATE: Final = "past_hard_due_date"

#: The `type` of the 422 a due date typed on a day before today answers with,
#: at the same doors (`circulation.typed_before_today`; owner, Q387).
DUE_IN_THE_PAST: Final = "due_in_the_past"

#: The `type` of the 422 a desk return dated outside `circulation.book_drop`'s
#: window answers with: more than `circulation.BACKDATE_DAYS` back, or after
#: today (owner, Q391 of ticket 852).
RETURNED_ON_OUT_OF_RANGE: Final = "returned_on_out_of_range"


@router.post(
    "",
    response_model=LoanOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        status.HTTP_202_ACCEPTED: {
            "model": LoanRequestOut,
            "description": "A member's lend of a copy on an approval shelf, filed for an admin to answer.",
        }
    },
)
@refuses(403, 404)
def create_loan(payload: LoanCreate, db: DbSession, current_user: CurrentUser) -> LoanOut | JSONResponse:
    """Record that a book has gone out.

    **A book marked `lending = never` is refused once, not forbidden.** Neither
    extreme is right here. Allowing it silently makes the field decorative, and
    a library that took the trouble to mark a copy would find the app had
    quietly ignored it. Forbidding it outright is worse: the same library
    lends that book to a sibling anyway, and an app that will not let them
    record what actually happened gets a loan kept in somebody's head instead,
    which is the one thing this table exists to replace.

    So the refusal costs one extra deliberate step: a 409 carrying
    `code: not_lendable`, then the same request again with
    `acknowledge_not_lendable`. The other two willingness values are not
    checked at all. `in_use` means "come back later", which is a conversation
    between two people rather than a rule, and `happy` is a yes.

    The flag is not stored: see `LoanCreate.acknowledge_not_lendable`.

    **A copy marked damaged asks the same way**, with `damaged` and
    `acknowledge_damaged`, at every lending door (ticket 853, owner Q392).

    **A member's lend of a copy on an approval shelf answers 202** with the
    `LoanRequestOut` it filed, and lends nothing until an admin approves it.
    """
    book = Shelf.seen_by(db, current_user.id).where(Book.id == payload.book_id).first()
    if book is None:
        raise HTTPException(status_code=404, detail="Book not found")

    _refuse_an_unknown_borrower(payload, db, current_user)
    _refuse_a_members_lend_at_the_fee_limit(payload, db, current_user)
    now = _now()
    lent = _lend(book, payload, db, current_user, now, LoanDoor.BOOK_PAGE)
    if isinstance(lent, LoanRequest):
        filed = _requests_out(db, current_user, [lent], now)[0]
        return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content=jsonable_encoder(filed))
    return _loan_with_relations(lent.id, db, current_user, now)


def _lend(
    book: Book, payload: LoanCreate, db: Session, current_user: User, now: datetime, door: LoanDoor
) -> Loan | LoanRequest:
    """Issue a loan of `book`, resolved through the Shelf, to the borrower `payload` names.

    The one construction of a `Loan`, for `create_loan`, the desk's checkout
    and the collection of a pickup alike, so the refusals of `_refuse_to_lend`
    hold at every door. Commits. The loan is counted as issued at `door`, or
    at a station where the session is one's (`_door`); a pickup's collection
    is counted at the door it is collected at.

    **A member's lend of a copy on an approval shelf files a `LoanRequest`
    instead** and returns it, once every refusal has passed, so a request never
    waits on a copy that is out or withdrawn. Its approval puts the copy aside
    (`approve_loan_request`), and the borrower's collection comes back here
    with the pickup holding it, which asks no admin a second time.

    **A copy on a reading room shelf is lent for the day** (owner, Q195 of
    ticket 848): the loan is marked `in_building` and due at the day's closing
    (`_due_for`), at every door, a station's included.
    """
    terms, held, passed = _refuse_to_lend(book, payload, db, current_user, now)
    if _asks_an_admin(book, held, current_user):
        asked = payload.model_copy(update={"due_at": _requested_due(payload, terms, db, now)})
        return _file_request(book, asked, db, current_user, now)
    # The due date's own refusals (a typed date on a reading room copy, one
    # past the hard due date or before today) come first too.
    due_at = _due_for(book, held, payload, terms, db, now)
    # After every refusal and after a request is filed, so the damage is asked
    # once, of whoever hands the copy over: a confirmation followed by a
    # refusal, or by a request that lends nothing, would be asked again.
    _warn_of_damage_unless_acknowledged(book, payload)

    loan = Loan(
        book_id=book.id,
        loaned_to_user_id=payload.loaned_to_user_id,
        loaned_to_name=payload.loaned_to_name,
        loaned_to_patron_id=payload.loaned_to_patron_id,
        loaned_by_user_id=current_user.id,
        due_at=due_at,
        lent_past_limit_by_user_id=current_user.id if passed else None,
        in_building=lending.is_reading_room(book),
    )
    fees.stamp(db, loan, book, suspends=terms is not None and terms.suspends)
    _issue(db, loan, book, _door(db, door), now)
    lending.lent_to_a_waiting_patron(db, book, payload.loaned_to_patron_id, now, current_user.id)
    _collect(held, loan, db, current_user, now)
    db.commit()
    db.refresh(loan)
    return loan


def _issue(db: Session, loan: Loan, book: Book, door: LoanDoor, now: datetime) -> None:
    """`lending.issue`, or roll back and answer the 409 `ALREADY_OUT` a race loses.

    Two checkouts of one copy at once both pass `_refuse_to_lend`; on SQLite,
    which takes no hold, the loser meets `uq_loans_one_open_per_book` at the
    flush. Without this it answers 500. Any other `IntegrityError` is re raised,
    which is why the open loan is read again after the rollback.
    """
    try:
        lending.issue(db, loan, door, now)
    except IntegrityError:
        db.rollback()
        if not Loans.open_on(db, [book.id]):
            raise
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "Book is already loaned out", "code": ALREADY_OUT},
        ) from None


def _refuse_to_lend(
    book: Book, payload: LoanCreate, db: Session, current_user: User, now: datetime
) -> tuple[circulation.Rule | None, Pickup | None, bool]:
    """Every refusal a lend of `book` to this borrower meets, and the terms and pickup it lends under,
    and whether an admin lent past the borrower's limit (`_refuse_past_the_limit`).

    For `_lend`, and for `approve_loan_request`, which puts the copy aside
    only where it could be lent now, so a pickup never waits on a copy that is
    out or withdrawn. **The copy is held** (`database.hold_book_ceilings`)
    before whether it is out is read, at both doors, so a loan and a pickup
    filed at once see each other on Postgres rather than both passing. Not on
    SQLite, where the hold takes no lock: `lending.file_pickup` says what
    stays open there.
    """
    _refuse_an_acknowledge_not_an_admins_own(payload, db, current_user)
    terms = circulation.borrower_terms(
        db, payload.loaned_to_patron_id, payload.loaned_to_user_id, collection_id=book.collection_id
    )
    # A block before the limit: it holds whatever the count, and whichever copy is scanned.
    _refuse_a_blocked_patron(payload.loaned_to_patron_id, db, now)
    # Then the limit, as the desk always refused it: a borrower at the limit gets the
    # same answer whichever copy is scanned.
    passed = _refuse_past_the_limit(payload, terms, db, current_user)
    # Before the digital check, since a licensed ebook is a file too and its
    # holder is a vendor nobody can ask (ticket 896): without this order it
    # reads `digital_copy`, "request it from its holder". A withdrawn or lost
    # ebook reads its own code for the same reason. Before the willingness
    # check, which would otherwise ask for an acknowledgement that cannot make
    # the loan possible.
    _refuse_off_the_shelf(book)

    # Refused outright, unlike `lending = never`: there is nothing to return,
    # so a loan would stay open for ever. Only a **new** loan is refused; one
    # recorded before this rule still closes through `return_loan`.
    if lending.is_requested_not_lent(book):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": ("A digital copy is not lent. Request access to it from its holder instead."),
                "code": DIGITAL_COPY,
            },
        )

    # A copy on a restricted shelf: refused outright, by anybody and before
    # the once refusal, for `RESTRICTED`'s reason.
    _refuse_restricted(book)

    # A copy on an approval shelf, at a station: refused outright, before the
    # once refusal, as a reserved one is.
    _refuse_approval_at_a_station(book, db)

    # A copy on a reserved shelf, at a station: refused outright, before the
    # once refusal, which would otherwise ask for an acknowledgement a station
    # may not give.
    _refuse_reserved_at_a_station(book, db)

    # After the borrower's row is locked by the limit, as at every lend, so
    # the two locks are always taken in one order.
    if not hold_book_ceilings(db, book.id):
        raise HTTPException(status_code=404, detail="Book not found")

    # A copy put aside for a pickup lends to its own borrower alone. Before the
    # once refusal, which would otherwise ask for an acknowledgement that
    # cannot make this loan possible.
    held = _held_for(book, payload, db, now)

    # A book the library said it does not lend. Refused once, then allowed:
    # see `_refuse_unless_acknowledged`.
    _refuse_unless_acknowledged(book, payload)

    # `Loans.open_on`, which has no viewer and needs none: the book was
    # resolved through the Shelf by every caller, so whether this caller may
    # see it is already answered. The refusal is friendlier than
    # `uq_loans_one_open_per_book` and never instead of it: the index is what
    # holds the rule when two requests race.
    if Loans.open_on(db, [book.id]):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "Book is already loaned out", "code": ALREADY_OUT},
        )
    return terms, held, passed


def _asks_an_admin(book: Book, held: Pickup | None, current_user: User) -> bool:
    """Whether this lend files a request: a member's, of an approval copy, not put aside by an approval.

    A pickup an approval filed carries the admin's answer to the borrower's
    collection (owner, Q96 of ticket 824), so the member at the desk lends it
    rather than asking again.
    """
    if not lending.needs_approval(book) or current_user.is_admin:
        return False
    return held is None or held.source != PickupSource.APPROVAL


def _due_for(
    book: Book,
    held: Pickup | None,
    payload: LoanCreate,
    terms: circulation.Rule | None,
    db: Session,
    now: datetime,
) -> datetime | None:
    """When this loan of `book` is due: the day's closing for a reading room
    copy, else as an approved pickup asked, else `_due`."""
    if lending.is_reading_room(book):
        return _reading_room_due(payload, db, now)
    return _due_on_collection(book, held, payload, terms, db, now) or _due(payload, terms, now, db)


def _reading_room_due(payload: LoanCreate, db: Session, now: datetime) -> datetime:
    """The day's closing (`circulation.reading_room_due`), or a 422 `READING_ROOM_DUE` for a typed date.

    **Refused rather than ignored**: the lender asked for a date the loan
    would not carry. Shaped as the validation error it is, since the schema
    declares a 422's `detail` as an array (`tests/test_errors.py`).
    """
    if payload.due_at is not None:
        raise _due_refused(READING_ROOM_DUE, "A reading room copy is lent for the day and takes no due date.")
    return circulation.reading_room_due(db, now)


def _due_refused(kind: str, message: str) -> RequestValidationError:
    """A typed due date's 422, shaped as the validation error it is, since the
    schema declares a 422's `detail` as an array (`tests/test_errors.py`)."""
    return RequestValidationError([{"type": kind, "loc": ("body", "due_at"), "msg": message}])


def _typed_due(
    typed: datetime, held: datetime | None, current: circulation.Rule | None, db: Session, now: datetime
) -> datetime:
    """A due date staff typed (ticket 857), at every door that takes one:
    refused 422 `DUE_IN_THE_PAST` on a day before today (owner, Q387), else
    held to the borrower's hard due date (`circulation.typed_within_hard_due`;
    owner, Q386) or refused 422 `PAST_HARD_DUE_DATE`. Unheld where the
    borrower follows no terms. `held` is an open loan's due date for an edit,
    None for a lend."""
    if circulation.typed_before_today(db, typed, now):
        raise _due_refused(DUE_IN_THE_PAST, "The date is before today.")
    if current is None:
        return typed
    kept = circulation.typed_within_hard_due(db, typed, held, current, now)
    if kept is None:
        raise _due_refused(PAST_HARD_DUE_DATE, "The date is past the hard due date of the borrower's terms.")
    return kept


def _due_on_collection(
    book: Book,
    held: Pickup | None,
    payload: LoanCreate,
    terms: circulation.Rule | None,
    db: Session,
    now: datetime,
) -> datetime | None:
    """When the loan collecting an approved pickup with no date typed is due: the period asked, from now.

    None for any other lend, which takes `_due`, and for a typed date, which
    stays the lender's there as at every other lend. The request's period is
    counted from the collection, as it was from the approval when approval
    lent at once: a copy collected a week after the asked date would
    otherwise go out overdue. No period asked takes the borrower's `terms`,
    else `circulation.fallback_terms` for the copy (a member in a household).
    """
    if held is None or held.loan_request_id is None or payload.due_at is not None:
        return None
    asked = db.get(LoanRequest, held.loan_request_id)
    if asked is None:
        return None
    return _approved_due_at(asked, now, terms or circulation.fallback_terms(db, book.collection_id), db)


def _held_for(book: Book, payload: LoanCreate, db: Session, now: datetime) -> Pickup | None:
    """The live pickup holding `book` for this payload's borrower; a 409 if it is held for another.

    **Refused for an admin too**, until the desk carries the override the
    owner gave admins (Q106: lend it anyway, cancelling the pickup with a
    trace). No viewer, for `Loans.open_on`'s reason: `book` came through the
    Shelf. The refusal names neither the borrower nor the kind of door.
    """
    held = lending.live_pickups_on(db, [book.id], now).get(book.id)
    if held is None:
        return None
    borrower = (payload.loaned_to_user_id, payload.loaned_to_patron_id, payload.loaned_to_name)
    if not lending.holds_for(held, *borrower):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "This copy is held for another reader.", "code": HELD_FOR_ANOTHER},
        )
    return held


def _collect(held: Pickup | None, loan: Loan, db: Session, current_user: User, now: datetime) -> None:
    """Close the pickup this loan collects, if any, in the loan's own transaction."""
    if held is None:
        return
    db.flush()
    lending.collect(db, held, loan, now, current_user.id)


def _door(db: Session, door: LoanDoor) -> LoanDoor:
    """The door a loan is counted at: a station's session is the station's, whichever route it took."""
    return LoanDoor.STATION if joined_station(db) is not None else door


def _due(payload: LoanCreate, terms: circulation.Rule | None, now: datetime, db: Session) -> datetime | None:
    """The typed due date, which stays the lender's within `_typed_due`'s
    bounds, at the book page and the desk alike (owner, Q386 and Q387 of
    ticket 857); else, for a member or an admin in library mode, the period of
    the terms they borrow under.

    A patron's untyped date stays empty: the desk fills its own, and on the
    book page leaving it empty is the lender's choice, as it was before members
    borrowed under terms (design section 3 names members only).
    """
    if payload.due_at is not None:
        return _typed_due(payload.due_at, None, terms, db, now)
    if terms is None or payload.loaned_to_user_id is None:
        return None
    return circulation.due_at(db, now, terms)


def _refuse_an_unknown_borrower(payload: LoanCreate, db: Session, current_user: User) -> None:
    """A 404 for a member or a patron that does not exist, and a 403 for a patron
    named by a member in a household.

    An external borrower is a name and has nothing to exist. Which of the three
    a payload may carry is `models.names_exactly_one_borrower`, applied by
    `LoanCreate` before this runs and by `ck_loans_one_borrower` after it.

    **The gate comes before the lookup**, as on `routers/patrons.py`, so a
    household member naming a patron id is answered 403 whether it exists or
    not and learns nothing about which ids are taken.

    **A member lends to a patron by id in library mode** (Q231), as Q94 opened
    the desk: the member finds the patron by name (`routers/patrons.py`'s
    `desk`) or registers them, and the loan names the id found. A household
    gains nothing: `_may_lend_to_patrons`.

    **An expired registration still lends.** Nothing in `models.Patron` makes
    `expires_on` a bar to lending, and refusing the person at the desk over a
    date is a circulation policy, which this application does not have. The
    loan form shows the expiry beside the patron instead.
    """
    if payload.loaned_to_user_id is not None and db.get(User, payload.loaned_to_user_id) is None:
        raise HTTPException(status_code=404, detail="User not found")
    if payload.loaned_to_patron_id is None:
        return
    if not _may_lend_to_patrons(db, current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an admin may lend to a patron outside library mode.",
        )
    if db.get(Patron, payload.loaned_to_patron_id) is None:
        raise HTTPException(status_code=404, detail="Patron not found")


def _refuse_off_the_shelf(book: Book) -> None:
    """A 409 for a withdrawn, lost or licensed copy, each with its own code (`_OFF_THE_SHELF`)."""
    refused = _OFF_THE_SHELF.get(book.ownership)
    if refused is not None:
        message, code = refused
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"message": message, "code": code})


def _refuse_a_members_lend_at_the_fee_limit(payload: LoanCreate, db: Session, current_user: User) -> None:
    """A 409 `fees_due` for a member naming a patron whose balance is at the fee limit.

    **Refused outright here, where the desk refuses once** (`_refuse_fees_due`):
    the book page has no acknowledgement step, so a member who means to lend
    anyway does it at the desk's checkout, which asks. Without this, opening
    lending by id to members (Q231) would pass the library's limit with no
    stop at all. An admin's lend by id stays the admin's judgement and is not
    asked, as before Q231.
    """
    if payload.loaned_to_patron_id is None or current_user.is_admin:
        return
    if fees.at_the_limit(db, payload.loaned_to_patron_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": (
                    "This patron owes fees at the library's limit. Lend at the desk, which asks first."
                ),
                "code": FEES_DUE,
            },
        )


def _may_lend_to_patrons(db: Session, lender: User) -> bool:
    """Whether `lender` may name a patron by id: an admin in any mode, any
    member in library mode (Q231)."""
    return lender.is_admin or settings_store.library_mode(db)


def _refuse_a_blocked_patron(patron_id: int | None, db: Session, now: datetime) -> None:
    """A 409 `patron_blocked` for a lend to a patron a block stops (ticket 851, Q390).

    **No acknowledgement passes it, an admin's included**, unlike the fee
    block: a stored block is a decision staff took and lift at the record,
    and the overdue block ends when a book comes back. At every door that
    lends to a patron, since `_refuse_to_lend` is the one each passes. The
    message names no reason and no date: the counter screen faces the queue,
    and the record says why.
    """
    if patron_id is None or circulation.restriction(db, patron_id, now) is None:
        return
    raise _blocked()


def _refuse_a_blocked_place(patron_id: int, db: Session, now: datetime) -> None:
    """A 409 `patron_blocked` for a hold placed for a patron a stored block holds (Q408).

    **A stored block only**: the overdue count and the fee block refuse at
    the lend, so the patron may wait in the queue and settle them by the
    collection.
    """
    if circulation.stored_block(db, patron_id, now) is not None:
        raise _blocked()


def _blocked() -> HTTPException:
    """The refusal of a blocked patron, naming no reason and no date."""
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "message": "This patron is blocked from borrowing. See their record.",
            "code": PATRON_BLOCKED,
        },
    )


def _refuse_restricted(book: Book) -> None:
    """Refuse a loan of a copy on a restricted shelf with a 409 no acknowledgement passes."""
    if lending.is_restricted(book):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "This copy is on a restricted shelf and is not lent.", "code": RESTRICTED},
        )


def _refuse_approval_at_a_station(book: Book, db: Session) -> None:
    """Refuse a station's loan of a copy on an approval shelf, even for an admin's station.

    A station acts for its member but is a shared device: `APPROVAL_AT_A_STATION`.
    """
    if lending.needs_approval(book) and joined_station(db) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "This copy is lent only with an admin's approval and not at a station.",
                "code": APPROVAL_AT_A_STATION,
            },
        )


def _requested_due(
    payload: LoanCreate, terms: circulation.Rule | None, db: Session, now: datetime
) -> datetime | None:
    """The date a request asks for: a typed one held as at every lend (`_typed_due`;
    owner, Q386 and Q387 of ticket 857), so a date the lend would refuse files
    no request; else none, and the approval's period counts from the collection."""
    if payload.due_at is None:
        return None
    return _typed_due(payload.due_at, None, terms, db, now)


def _file_request(
    book: Book, payload: LoanCreate, db: Session, current_user: User, now: datetime
) -> LoanRequest:
    """File a member's lend of an approval copy as a request an admin answers,
    asking for `payload.due_at`, already held by `_requested_due` so no unheld
    date is in reach here. Commits.

    One pending request per member per copy (`LOAN_ALREADY_REQUESTED`); several
    members may each ask, and approving one leaves the copy out for the rest.
    """
    waiting = db.scalar(
        select(LoanRequest.id).where(
            LoanRequest.book_id == book.id,
            LoanRequest.requested_by_user_id == current_user.id,
            LoanRequest.status == LoanRequestStatus.PENDING,
        )
    )
    if waiting is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "You have already asked an admin to lend this copy.",
                "code": LOAN_ALREADY_REQUESTED,
            },
        )
    request = LoanRequest(
        book_id=book.id,
        requested_by_user_id=current_user.id,
        loaned_to_user_id=payload.loaned_to_user_id,
        loaned_to_name=payload.loaned_to_name,
        loaned_to_patron_id=payload.loaned_to_patron_id,
        due_at=payload.due_at,
    )
    db.add(request)
    tallies.count_copy(db, tallies.Measure.REQUEST_FILED, book, now)
    db.commit()
    return request


def _refuse_reserved_at_a_station(book: Book, db: Session) -> None:
    """Refuse a station's loan of a copy on a reserved shelf with a 409 no acknowledgement passes.

    `RESERVED_AT_A_STATION` says why a station and not a session. The same
    copy at a member's own session is refused once, by `_refuse_unless_acknowledged`.
    """
    if joined_station(db) is not None and lending.is_reserved(book):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "This copy is on a reserved shelf and is not lent at a station.",
                "code": RESERVED_AT_A_STATION,
            },
        )


def _refuse_unless_acknowledged(book: Book, payload: LoanCreate) -> None:
    """Refuse a loan of a book not for loan with a 409, unless the request
    acknowledges the mark. Why once and not for ever is `create_loan`'s
    docstring.

    Not for loan is a copy marked `lending = never`, or one filed in a
    reserved collection: the library's mark on the shelf asks the same
    question the copy's own mark does, with the same `NOT_LENDABLE`, so a
    client that already confirms the one confirms the other."""
    if _not_for_loan(book) and not payload.acknowledge_not_lendable:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": ("This book is not for loan. Send acknowledge_not_lendable to lend it anyway."),
                "code": NOT_LENDABLE,
            },
        )


def _warn_of_damage_unless_acknowledged(book: Book, payload: LoanCreate) -> None:
    """A 409 `DAMAGED` for a lend of a copy marked damaged, unless the request
    confirms it (ticket 853, owner Q392). Asked at every door, a station's
    included: whoever lends the copy is the one who should look at it first."""
    if book.condition == BookCondition.DAMAGED and not payload.acknowledge_damaged:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "This copy is marked damaged. Send acknowledge_damaged to lend it anyway.",
                "code": DAMAGED,
            },
        )


def _not_for_loan(book: Book) -> bool:
    """Whether a lend of `book` asks for an acknowledgement first: `_refuse_unless_acknowledged`."""
    return book.lending == LendingWillingness.NEVER or lending.is_reserved(book)


@router.get("/overdue", response_model=Page[LoanOut])
def list_overdue(db: DbSession, current_user: CurrentUser, paging: Paging) -> Page[LoanOut]:
    """The overdue loans themselves, for the page the banner links to (#102).

    **The same rule as the banner's count, because it is the same audience.**
    `notifications.overdue_for_viewer` is rooted at `Shelf.seen_by`, so a
    private book somebody else added cannot reach here, and `sees_every_loan`
    decides the rest: a member reads the loans they lent or borrowed, staff
    read every overdue loan on their shelf, and **in library mode so does every
    member**, because a volunteer chasing a book somebody else lent out is what
    that mode is for. The widening is about who is party to a loan and never
    about which books exist: the Shelf is applied before either arm.

    **Not `list_loans(overdue_only=True)`, which is a wider set**, though in
    library mode the two sets meet. That one is
    rooted at the Shelf and stops there: it has no lender-or-borrower arm, so a
    member sees every overdue loan over a book they can see, housemates'
    included. Pointing this page at it would list more rows than the banner
    counted, which is the same fact disagreeing with itself on two screens.
    The loans page keeps that endpoint, because a loans list is a list of the
    household's loans by design.

    **Honours the in app channel's switch**, exactly as `my_overdue` does. That
    setting is spelled "show overdue loans in the app", and this page is what
    it shows; a page that went on listing them when the channel was off would
    make the switch a lie about half its surface. The loans page is not
    affected: a loan list is not the reminder channel.

    Declared **before** `/{loan_id}/return`, per the route-order rule: a literal
    first segment declared after a path parameter is a segment the parameter can
    swallow. `/overdue` and `/overdue/mine` cannot collide with each other,
    because they differ in segment count rather than in a parameter's value.

    Eager loading here and none in `overdue_for_viewer`, which is the seam that
    function's docstring describes: it hands out the query so the count caller
    can stay at one statement and no ORM objects, and a caller that renders
    titles adds the loads it needs.
    """
    if not settings_store.get_bool(db, SettingKey.OVERDUE_IN_APP_ENABLED):
        return Page[LoanOut](items=[], total=0, page=paging.page, page_size=paging.page_size)

    now = _now()
    query = notifications.overdue_for_viewer(db, current_user, now)
    # `order_by(None)` before counting: the query carries `due_at, id` for the
    # page below, and SQLite will not accept an ORDER BY over a bare COUNT.
    total = query.with_entities(func.count(Loan.id)).order_by(None).scalar() or 0

    # `lending.RENDERED`, the one load plan, which this route and `list_loans`
    # used to write out separately and which had already drifted by an
    # `order_by`. The measurement behind each option is written there; the
    # exact statement counts at two page lengths, here and on the loans list,
    # are what pin it.
    #
    # Applied to a query rather than through `Loans.page`, and the reason is
    # that `as_query` is one way. `overdue_for_viewer` adds the
    # lender-or-borrower arm, which is a decision about who may read what and is
    # deliberately not behind the door, and once it has done so there is no
    # constructor that takes a narrowed query back: one that did would be a
    # fourth audience with no predicate, which is what
    # `tests/test_lending.py::TestOnlyTheDeskBuildsAScope` refuses. So this
    # route counts and pages by hand, and the count below is the one spelling
    # of that this file still carries.
    loans = query.options(*lending.RENDERED).offset(paging.offset).limit(paging.limit).all()

    return Page[LoanOut](
        items=_to_out_many(loans, now, db, current_user),
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.get("/overdue/mine", response_model=MyOverdueOut)
def my_overdue(db: DbSession, current_user: CurrentUser) -> MyOverdueOut:
    """The in app reminder, for the member asking.

    #86. Every other channel needs something the household has to obtain first:
    a receiver they run, an SMTP account, a bot token. A household with none of
    those was told nothing at all, which is the problem the reminder feature was
    filed to solve. This is the one channel that works on a fresh install with
    nothing configured.

    Declared **before** `/{loan_id}/return`, per the route-order rule: a literal
    first segment declared after a path parameter is a segment the parameter can
    swallow.

    **Not admin only, and that is the point.** It is per member, and what each
    member may see is decided by `notifications.overdue_for_viewer`, which roots
    the query at `Shelf.seen_by`. A member reads the loans they are party to; an
    admin, and later a library's staff, read every overdue loan on their shelf.
    Neither arm can reach another member's private book, because the Shelf
    applies `visible_to` before either clause is added.

    A count and no titles. The banner it feeds says how many and links to
    `GET /api/loans/overdue`, which lists them **through this same function**.

    **It used to say the loans list, and that sentence was wrong on both
    halves.** The loans list is `list_loans`, which is rooted at the Shelf and
    applies no lender-or-borrower arm, so it is a wider set than this counts:
    for any non admin member the banner said one number and the screen it
    opened showed another. #102 moved the link and added the endpoint above,
    which is the one that shares this rule.
    """
    enabled = settings_store.get_bool(db, SettingKey.OVERDUE_IN_APP_ENABLED)
    if not enabled:
        return MyOverdueOut(enabled=False, count=0)
    now = _now()
    # `.count()`, not `len(...all())`. The query is handed out rather than the
    # rows precisely so this can be one statement and no ORM objects: against
    # 500 overdue loans the list form built 500 of them, on every library page
    # visit, to take their length.
    return MyOverdueOut(
        enabled=True,
        count=notifications.overdue_for_viewer(db, current_user, now).count(),
    )


@router.post("/overdue/notify", response_model=OverdueNotifyResult)
async def notify_overdue(
    db: DbSession,
    current_user: Annotated[User, Depends(require_admin)],
) -> OverdueNotifyResult:
    """Run the overdue digest now, and report what it sent.

    Declared **before** `/{loan_id}/return`, per the route-order rule: a
    literal first segment that comes after a path parameter is a segment the
    parameter can swallow. It does not today (the second segment differs, and
    so does the verb), and the ordering is what keeps that true when somebody
    adds `POST /{loan_id}/notify`.

    Admin only, for the same reason the settings behind it are: it posts
    catalogue content to a destination with no session behind it.

    This is what makes the feature testable by a person, and it is the endpoint
    an external cron would call instead of the in-process ticker. Running it by
    hand stamps `notified_at` and `patron_notified_at` exactly as a tick does,
    so a manual run also quiets the next scheduled one for the interval.
    """
    return OverdueNotifyResult(**await notifications.run_digest(db))


@router.post("/lost/run", response_model=LostRunOut)
def run_lost(db: DbSession, current_user: Annotated[User, Depends(require_admin)]) -> LostRunOut:
    """Declare lost now the loans the ticker would, and say how many (ticket 844).

    Beside the digest's "send now", and for its reasons: a person can try the
    delay without waiting an hour, and a deployment that stops the ticker calls
    this from cron. `circulation.declare_overdue_lost` says which loans, what
    they are charged, and that each commits on its own. Nothing where no delay
    is set. Admin only, and refused to a station: it charges patrons nobody at
    the counter chose.
    """
    return LostRunOut(declared=circulation.declare_overdue_lost(db, _now()))


# The circulation desk. Every route below is declared **before**
# `/{loan_id}/return`, for the route order reason `notify_overdue` gives.

#: The `detail.code` on a desk 409, so the counter screen can say which refusal it was.
NOT_OUT: Final = "not_out"
LOAN_LIMIT: Final = "loan_limit"
FEES_DUE: Final = "fees_due"
PATRON_BLOCKED: Final = "patron_blocked"
CARD_WITHDRAWN: Final = patrons.CARD_WITHDRAWN
RETENTION_UNCONFIRMED: Final = "retention_unconfirmed"

# How soon after a copy came back a return scan of it is the same return, a
# wedge's double read or a confirming rescan, rather than a use (ticket 860).
# The owner's figure for a double scan (2026-11-23, `lending.RENEWAL_REPEAT_WINDOW`):
# longer than any double scan, shorter than a patron returning. Without it
# every rescan of a return counts a use nobody made into INH2 and INH3.
_RESCAN_WINDOW: Final = lending.RENEWAL_REPEAT_WINDOW

AdminUser = Annotated[User, Depends(require_admin)]


def _scanned(payload: DeskScanIn, db: Session, viewer: User) -> list[Book]:
    """The copies a desk action names: the one picked by id, or every one its code matches.

    **Through the Shelf either way**, so a copy this viewer may not see is a
    404 like any other id. A pick takes the scan's owned filter too, so a
    wishlist Book is not on the desk's shelf whichever way it is named. An
    unreadable code is a 400 and names nothing.

    **A joined station's Shelf leaves the member's private copies out** (owner,
    Q10 of ticket 26), in the query, so the copies cap never cuts a public copy
    for a private one, and a private copy is the 404 an absent one is, by the
    same path and the same statements. A refusal of its own would let a
    station probe any id or ISBN for a private copy with nothing written.
    """
    return _or_not_found(_found(payload, Shelf.seen_by(db, viewer.id)))


def _returnable(payload: DeskScanIn, db: Session, viewer: User) -> list[Book]:
    """The copies a desk return names, which at a station may be a private copy that is out.

    **A station takes the return of a private copy** (owner, Q10 of ticket 26):
    the loan is one the member already made, and refusing it would strand the
    book out. **Only one that is out, and only when no copy the station sees
    is**, so the return reads nothing else past the station: a private copy on
    the shelf is a 404 as an absent one is, rather than a 409 that would let any
    id or ISBN be probed for one. **And only one**, `_longest_out`, so a scan
    naming two private copies out closes one rather than answering a pick that
    names both. **A copy on loan before a lost one** (ticket 844): a lost copy
    the station sees is found only when no copy the scan names is out, past
    the station included, so a scan of a member's private copy out is not
    taken for its lost public sibling. A private lost copy stays the 404 an
    absent one is, since the fallback past the station reads only copies out.
    """
    found = _found(payload, Shelf.seen_by(db, viewer.id), returning=True)
    if joined_station(db) is None or _on_loan(found, db):
        return _or_not_found(found)
    lent = _longest_out(_found(payload, Shelf.at_the_desk(db, viewer.id)), db)
    return lent or _or_not_found(found)


def _on_loan(books: list[Book], db: Session) -> list[Book]:
    """Those of `books` with an open loan, in one statement."""
    held = Loans.open_on(db, [book.id for book in books])
    return [book for book in books if book.id in held]


def _returns(book: Book, held: Container[int]) -> bool:
    """Whether a return applies to this copy: on loan (its id in `held`), or lost, which it finds."""
    return book.id in held or book.ownership == OwnershipStatus.LOST


def _longest_out(books: list[Book], db: Session) -> list[Book]:
    """The one of `books` whose open loan is the oldest, or none when none is out.

    **One copy at most**, because this answers a station past its Shelf: a
    pick would list every private copy the scan names, which the member's
    station has no business reading. Two copies of one ISBN are the same book
    to an ISBN scan, so either loan is a fair reading of it, and the oldest is
    the one most likely back. Only the copy it closes is named, the cost Q10
    accepted for a single one; a wrong guess closes the member's own loan,
    which they see and can lend again, and a label names exactly one copy, so
    a desk that must close a particular loan scans the label.
    """
    held = Loans.open_on(db, [book.id for book in books])
    lent = [book for book in books if book.id in held]
    return sorted(lent, key=lambda book: (held[book.id].loaned_at, book.id))[:1]


def _or_not_found(found: list[Book]) -> list[Book]:
    """`found`, or a 404 when it is empty."""
    if not found:
        raise HTTPException(status_code=404, detail="Book not found")
    return found


def _found(payload: DeskScanIn, shelf: Shelf, *, returning: bool = False) -> list[Book]:
    """The copies on `shelf` a desk request names, before deciding which refusal an empty answer is.

    `returning` is a desk return's, which names a lost copy too (`circulation.desk_ownerships`).
    """
    if payload.book_id is not None:
        owned = shelf.where(Book.ownership.in_(circulation.desk_ownerships(returning=returning)))
        book = owned.where(Book.id == payload.book_id).first()
        return [] if book is None else [book]
    try:
        scan = circulation.copies(shelf, payload.scanned or "", returning=returning)
    except circulation.UnreadableCode as unreadable:
        raise HTTPException(
            status_code=400,
            detail="That code is no accession number, ISBN or existing number a copy could carry.",
        ) from unreadable
    return scan.copies


def _applicable(
    books: list[Book], db: Session, *, out: bool, renewer: User | None = None, lending_to: int | None = None
) -> list[Book]:
    """The scanned copies this action applies to: those out when `out`, those on the shelf when not.

    **Narrowed before counting** (owner, 2026-11-23), so a title held twice
    with one copy out is returned in one scan rather than a pick. When none
    applies, the first copy stands, so the action's own answer stands, a use
    recorded or already out, rather than a pick among copies none of which fits.
    One statement (two for a checkout), and none for a single copy, which
    needs no narrowing.

    A `renewer` narrows further to the copies that member may renew, those out
    to them unless they are an admin, as `_refuse_another_members_loan` rules:
    without it a member holding one of two copies out would be asked to pick,
    and picking the other copy would be refused.

    A checkout, not `out`, narrows on "is it in" as well, for the patron
    `lending_to`: `_not_held_for_another`. A second statement, so a scan
    naming a copy put aside for another never offers it, which `_lend` would
    refuse once picked.

    A lost copy counts as out, after a copy on loan: `_narrowed` says how.
    """
    if len(books) < 2:
        return books
    held = Loans.open_on(db, [book.id for book in books])
    narrowed = _narrowed(books, held, out=out)
    if renewer is not None and not renewer.is_admin:
        narrowed = [book for book in narrowed if held[book.id].loaned_to_user_id == renewer.id]
    if not out:
        narrowed = _not_held_for_another(narrowed, db, lending_to)
    return narrowed or books[:1]


def _not_held_for_another(books: list[Book], db: Session, patron_id: int | None) -> list[Book]:
    """The copies a checkout to this patron may take: the one held for them, else those held for nobody.

    Theirs first, so a borrower collecting by an ISBN scan collects their own
    pickup rather than taking a free copy and leaving it live on the counter.
    """
    pickups = lending.live_pickups_on(db, [book.id for book in books], _now())
    mine = {held for held, pickup in pickups.items() if lending.holds_for(pickup, None, patron_id, None)}
    return [book for book in books if book.id in mine] or [book for book in books if book.id not in pickups]


def _narrowed(books: list[Book], held: Container[int], *, out: bool) -> list[Book]:
    """The copies of `books` an action applies to, before the renewer's narrowing.

    **Out prefers a copy on loan** (ticket 844): a copy on the shelf and its
    lost sibling, one ISBN, would otherwise find the lost one on a scan meant
    for the other. With none on loan, the lost ones when the scan names nothing
    else, and otherwise every copy, so the desk answers `choose` rather than
    guessing. With none on loan and none lost, nothing, and the first copy
    answers: a return records a use of it (`_used_at_return`).
    """
    if not out:
        return [book for book in books if not _returns(book, held)]
    on_loan = [book for book in books if book.id in held]
    lost = [book for book in books if _returns(book, held)]
    return on_loan or (books if lost and len(lost) < len(books) else lost)


def _choose(books: list[Book], db: Session, now: datetime) -> DeskResultOut:
    """Several copies the action applies to matched, so nothing was done: the desk picks and resends."""
    return DeskResultOut(outcome="choose", copies=serialisation.desk_copies(books, db, now))


def _open_loan_on(book: Book, db: Session) -> Loan:
    """The open loan on this copy, held until the commit, or a 409 saying it
    is not out.

    **Held** (`lending.hold_open`) because both callers may freeze a fee: a
    second scan of one return, or a return racing a renewal, would otherwise
    charge the same late days twice. A loan that came back while this read it
    is not out, so it answers the same 409."""
    loan = _held_open_loan(book, db)
    if loan is None:
        raise _not_out()
    return loan


def _held_open_loan(book: Book, db: Session) -> Loan | None:
    """The open loan on this copy, held until the commit, or None where there
    is none or it closed while this read it: `_open_loan_on`'s read, and
    `_return_first`'s, which finds a copy back since its 409 and lends it."""
    loan = Loans.open_on(db, [book.id]).get(book.id)
    if loan is not None:
        with contextlib.suppress(lending.AlreadyClosed):
            lending.hold_open(db, loan)
            return loan
    return None


def _not_out() -> HTTPException:
    """The desk's 409 `not_out`: a return or a find of a copy that is not out."""
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={"message": "This copy is not out.", "code": NOT_OUT},
    )


def _find(book: Book, db: Session, now: datetime, by: User) -> DeskResultOut:
    """Put a lost copy back on the shelf, from a desk return scan, and say it was found.

    Its replacement is settled as found (`fees.found`). No amount and no name
    in the answer: the desk shows no money, so `refund_due` says only that the
    admin's Fees box holds a refund to give. A second find of one
    copy, racing this one, matches no lost row (`lending.find`) and is the 409
    `not_out`. A found copy a patron waits for is put aside for them, as a
    return is (`lending.capture`).
    """
    try:
        lending.find(db, book, now)
    except lending.OwnershipMoved as moved:
        raise _not_out() from moved
    refund_due = fees.found(db, book, by, now)
    held = lending.capture(db, book, now, library_today=circulation.library_today(db, now))
    db.commit()
    return _came_in("found", book, held, db, now, refund_due=refund_due)


def _came_in(
    outcome: Literal["done", "found", "used"],
    book: Book,
    held: Pickup | None,
    db: Session,
    now: datetime,
    *,
    refund_due: bool = False,
) -> DeskResultOut:
    """The desk's answer to a copy that came back: `held` where capture put it aside for a patron."""
    copies = serialisation.desk_copies([book], db, now)
    if held is None:
        return DeskResultOut(outcome=outcome, copies=copies, refund_due=refund_due)
    return DeskResultOut(outcome="held", copies=copies, held=_held_for_out(held, db), refund_due=refund_due)


def _held_for_out(pickup: Pickup, db: Session) -> HeldForOut:
    """Who a captured copy is held for, in the slip's form: SURNAME and initial, no card digit (Q113)."""
    # One row: capture filed the pickup for this patron in this transaction.
    patron = db.scalars(select(Patron).where(Patron.id == pickup.loaned_to_patron_id)).one()
    given = (patron.given_names or "").strip()
    return HeldForOut(
        pickup_id=pickup.id,
        surname=patron.surname,
        initial=given[:1] or None,
        in_building=lending.is_reading_room(pickup.book),
    )


@router.get("/desk/book-drop", response_model=BookDropOut)
def desk_book_drop(db: DbSession, current_user: CurrentUser) -> BookDropOut:
    """The days a desk return may be dated, and the one book drop mode starts on (ticket 852).

    Read by any member's own session and **not by a station**, which may not
    date a return (`_dated_back`, owner Q410).
    """
    window = circulation.book_drop(db, _now())
    return BookDropOut(day=window.day, earliest=window.earliest, today=window.today)


@router.post("/desk/return", response_model=DeskResultOut)
@refuses(403, 404)
@station_route
def desk_return(payload: DeskReturnIn, db: DbSession, current_user: CurrentUser) -> DeskResultOut:
    """Take the scanned copy in: close its open loan, find it, or record a use.

    A shelf action, as `return_loan` is, so any member may do it, and it
    needs no patron: a library returns books before it registers anybody. A
    scan naming several copies that are out closes none of them (ticket 25).

    **A station takes the return of a private copy that is out**, which
    checkout and renewal refuse it: the loan is one the member already made,
    and refusing its return would strand the book out. `_returnable` says when.

    **A lost copy scanned is found** (ticket 844): back on the shelf as owned,
    answered `found`, and its lost loan stays lost. Any member and a station may
    record it, as a return, of a copy the scanner sees: at a station a private
    lost copy is the 404 an absent one is, as `_returnable` says. A copy on
    loan is preferred to a lost one the same scan names (`_narrowed`).

    **A copy a patron waits for is held** (ticket 843): put aside for the
    first in its title's queue (`lending.capture`) and answered `held`, naming
    them by the slip's form, so the desk taps Ready with the book in hand
    (owner, Q200).

    **A copy on the shelf scanned is a use recorded** (ticket 860, Koha's
    RecordLocalUseOnReturn): counted as `desk_use` counts it and answered
    `used`, or `held` where its title's queue takes it (`lending.capture`).
    A scan naming several on the shelf asks which. **Still the 409
    `not_out`**: a copy a pickup holds, one back within `_RESCAN_WINDOW`
    (the same return scanned again), and a digital copy, since a file is
    never read at a table. A station reaches only a copy it sees here,
    since `_returnable` reads past it only for one that is out.

    **Dated earlier by `returned_on`** (ticket 852): book drop mode's day or
    one typed, by a member's own session and never a station (owner, Q391
    and Q410), which answers 403 before it reads the copy. The loan closes at
    that day's first moment, never before it began or was last renewed, and
    the late fee and the late count both read it (`_give_back_at_the_desk`).
    A lost copy found and a use recorded stay at now: neither closes a loan.
    """
    now = _now()
    back = _dated_back(payload.returned_on, db, now)
    returnable = _returnable(payload, db, current_user)
    books = _applicable(returnable, db, out=True)
    if len(books) > 1:
        return _choose(books, db, now)
    if books[0].ownership == OwnershipStatus.LOST:
        return _find(books[0], db, now, current_user)
    if not lending.is_requested_not_lent(books[0]) and not _on_loan(books, db):
        return _used_at_return(returnable, db, (now, back), current_user)
    held, _ = _give_back_at_the_desk(
        books[0], _open_loan_on(books[0], db), db, now, back=back, by_user_id=current_user.id
    )
    return _came_in("done", books[0], held, db, now)


def _dated_back(day: date | None, db: Session, now: datetime) -> datetime:
    """When a desk return came back: `now`, or the first moment of the day it
    was dated (`circulation.returned_moment`), else 422
    `RETURNED_ON_OUT_OF_RANGE`, shaped as the validation error it is.

    **A station is refused a dated return** (owner, Q410 of ticket 852): at a
    self service station the borrower holds the scanner, and dating their
    own late book back would erase its fee and its late count."""
    if day is None:
        return now
    if joined_station(db) is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A self service station returns a book now; only a desk session dates it earlier.",
        )
    moment = circulation.returned_moment(db, day, now)
    if moment is None:
        raise RequestValidationError(
            [
                {
                    "type": RETURNED_ON_OUT_OF_RANGE,
                    "loc": ("body", "returned_on"),
                    "msg": f"A return is dated today or up to {circulation.BACKDATE_DAYS} days back.",
                }
            ]
        )
    return moment


def _used_at_return(
    returnable: list[Book], db: Session, clock: tuple[datetime, datetime], viewer: User
) -> DeskResultOut:
    """A return scan of a copy on the shelf, as `desk_return` says. Commits.

    `clock` is now and the moment the return is dated, which is now unless
    the desk dated it earlier.

    **Captured as every return is**, so a copy a patron's hold waits for goes
    to the hold shelf rather than back to its own. **A copy a live pickup
    holds is no use**: counted, the desk would be told to reshelve the
    patron's copy, which the first scan of a return answered `held` for.
    """
    now = clock[0]
    books = _on_the_shelf(returnable, db)
    if len(books) > 1:
        return _choose(books, db, now)
    if _held_or_just_back(books[0], db, clock, viewer):
        raise _not_out()
    tallies.count_copy(db, tallies.Measure.USED_HERE, books[0], now)
    held = lending.capture(db, books[0], now, library_today=circulation.library_today(db, now))
    db.commit()
    return _came_in("used", books[0], held, db, now)


def _held_or_just_back(book: Book, db: Session, clock: tuple[datetime, datetime], viewer: User) -> bool:
    """Whether a live pickup holds `book`, or a loan of it came back within
    `_RESCAN_WINDOW` before now or before the moment this return is dated.

    **Before the dated moment too**: a return dated to yesterday closed its
    loan yesterday, so the rescan of a copy just taken in from the book drop
    is the same return rather than a use. **Only before it**, not every loan
    back since it: a copy returned at the counter between the dated day and
    now is on the shelf, and its scan records a use. A dated return held to
    the loan's start closes between the two and is not seen, so its rescan
    is a use. `clock` is as `_used_at_return` takes it. The loan is read
    through `Loans.seen_by` the viewer, who saw `book` through the Shelf, so
    this reads nothing a station may not.
    """
    now, back = clock
    if lending.live_pickups_on(db, [book.id], now):
        return True
    seen = Loans.seen_by(db, viewer.id)
    return any(
        seen.back_since(moment - _RESCAN_WINDOW, until=moment).holds_a_loan_of(book.id)
        for moment in {now, back}
    )


def _give_back_at_the_desk(
    book: Book, loan: Loan, db: Session, now: datetime, *, back: datetime, by_user_id: int
) -> tuple[Pickup | None, Fee | None]:
    """Close `loan` on `book` at the desk and commit: the pickup a waiting
    patron's queue put it aside for, and the fee the return charged, each if any.

    **Closed at `back`**, now or the moment the desk dated the return, held
    to the loan's start (owner, Q391 of ticket 852) and to its last renewal,
    whose frozen fee would otherwise stand for days the book was already
    back, and never past now, so a `loaned_at` a restore put ahead of the
    clock leaves an undated return at now. The fee and the late count read
    the day the book came back rather than the day it was scanned.
    """
    held, fee = _taken_back(book, loan, db, now, back=back, by_user_id=by_user_id)
    db.commit()
    return held, fee


def _taken_back(
    book: Book, loan: Loan, db: Session, now: datetime, *, back: datetime, by_user_id: int
) -> tuple[Pickup | None, Fee | None]:
    """The return `_give_back_at_the_desk` makes, uncommitted, for a caller
    whose return and next write land together (`_return_first`)."""
    began = max(loan.loaned_at, loan.renewed_at or loan.loaned_at)
    back = min(max(back, began), now)
    # Frozen before the return: `give_back` takes a patron who asked to be
    # forgotten off the loan, and `fees.freeze` charges nobody on a loan that
    # names none, so after it their late return would owe nothing. The
    # suspension is written before it for the same reason, and to the same
    # day (`circulation.suspend`).
    fee = fees.freeze(db, loan, now, until=back)
    circulation.suspend(db, loan, now, until=back)
    lending.give_back(db, loan, now, _door(db, LoanDoor.DESK), back=back, by_user_id=by_user_id)
    held = lending.capture(db, book, now, library_today=circulation.library_today(db, now))
    return held, fee


@router.post("/desk/renew", response_model=DeskResultOut)
@refuses(403, 404)
@station_route
def desk_renew(
    payload: DeskScanIn,
    db: DbSession,
    current_user: CurrentUser,
) -> DeskResultOut:
    """Give the scanned copy's open loan another loan period, as the borrower's terms allow.

    The terms are the borrower's for the copy as filed now (`circulation.borrower_terms`),
    so a category, a shelf or their terms changed while the loan is out apply
    from this renewal (owner, Q70 A); a typed name, and a member in a
    household, renew under `circulation.fallback_terms`.

    **A member renews only a loan made to them; an admin renews any** (owner,
    2026-11-23). Membership may be open to anybody, and a patron's loan is one
    only an admin could have issued, so another member may not change what the
    patron owes. What the rule refuses, and why an overdue loan may be
    renewed, is `lending.renew`'s. A refusal is a 409 carrying the rule's `code`;
    another member's loan is a 403. A station reads a private copy as absent,
    as `_scanned` says. A renewal past the hard due date is shortened to it
    rather than refused (`circulation.settle_due`), and `at_hard_due_date`
    says so.
    """
    now = _now()
    scanned = _scanned(payload, db, current_user)
    books = _applicable(scanned, db, out=True, renewer=current_user)
    if len(books) > 1:
        return _choose(books, db, now)
    loan = _open_loan_on(books[0], db)
    _refuse_another_members_loan(loan, current_user)
    # A reading room loan is refused by `lending.renew` itself, 409
    # `lending.READING_ROOM`, at this door and the patron's alike.
    shelf = books[0].collection_id
    terms = circulation.borrower_terms(
        db, loan.loaned_to_patron_id, loan.loaned_to_user_id, collection_id=shelf
    )
    current = terms or circulation.fallback_terms(db, shelf)
    # Frozen first: the renewal moves the due date past the late days owed. A
    # refusal below raises before the commit, and a renewal that left the due
    # date as it was rolls it back (`circulation.settle_due`), so the fee is
    # written only with a renewal.
    fees.freeze(db, loan, now)
    # Suspended here too under suspending terms, for the late days so far (owner, Q411).
    circulation.suspend(db, loan, now)
    try:
        renewed = circulation.renew_under(
            db, loan, current, now, _door(db, LoanDoor.DESK), by_user_id=current_user.id
        )
    except lending.RenewalRefused as refused:
        _count_the_refusal(db, loan, refused, now)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail={"message": str(refused), "code": refused.code}
        ) from refused
    if renewed:
        db.commit()
    else:
        db.rollback()
    return DeskResultOut(
        outcome="done",
        copies=serialisation.desk_copies(books, db, now),
        at_hard_due_date=circulation.at_hard_due_date(db, loan, current, now),
    )


def _count_the_refusal(db: Session, loan: Loan, refused: lending.RenewalRefused, now: datetime) -> None:
    """Keep the count of a refused renewal, and nothing else the attempt wrote. Commits.

    The fee `desk_renew` froze first is rolled back with the renewal, as the
    refusal always did; the count alone is committed, since the route raises
    and the request's session would otherwise throw it away.
    """
    db.rollback()
    lending.count_refusal(db, loan, refused, now)
    db.commit()


def _refuse_another_members_loan(
    loan: Loan, member: User, detail: str = "A member renews only a loan made to them."
) -> None:
    """A 403 unless this member is an admin or the borrower the loan was made to.

    At the desk's renewal, and at an edit of a due date (owner, Q388 of ticket
    857), whose `detail` says so: another member may not change what the
    patron owes. 403 rather than 404: the copy is one the member may see, and
    the desk has already said it is out, so the refusal discloses nothing
    more. Its `detail` is a string, as `schemas.common.Refusal` declares a
    403's, so it carries no `code`: this is each route's only 403, and the
    desk words it by status.
    """
    if not member.is_admin and loan.loaned_to_user_id != member.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


def _desk_due(
    book: Book,
    requested: bool,
    current: circulation.Rule | None,
    typed: datetime | None,
    db: Session,
    now: datetime,
) -> datetime | None:
    """The due date the desk's checkout hands `_lend`: the date the lender
    picked, which `_lend` refuses or holds to the hard due date as at every
    lend (`_due`, ticket 857) and refuses for a reading room copy; else the
    patron's period from now, or none for a request (due from its
    collection), for no terms, and for a reading room copy, which `_lend`
    makes due at the day's closing."""
    if typed is not None:
        return typed
    if requested or current is None or lending.is_reading_room(book):
        return None
    return circulation.due_at(db, now, current)


def _desk_lender(current_user: CurrentUser, db: DbSession) -> User:
    """Who may check out at the desk: an admin, and in library mode every member.

    **Library mode opens it to staff** (owner, Q94 of ticket 824), who serve the
    counter without an admin account, and so to a station enrolled for any
    member. In a household naming a patron stays an admin's, as on
    `create_loan`.
    """
    if not current_user.is_admin and not settings_store.library_mode(db):
        raise HTTPException(status_code=403, detail="Admin access required")
    return current_user


@router.post(
    "/desk/checkout",
    response_model=DeskResultOut,
    responses={
        status.HTTP_202_ACCEPTED: {
            "model": DeskResultOut,
            "description": (
                "A member's checkout of a copy on an approval shelf, filed for an admin to answer."
            ),
        }
    },
)
@refuses(403, 404)
@station_route
def desk_checkout(
    payload: DeskCheckoutIn,
    db: DbSession,
    response: Response,
    current_user: Annotated[User, Depends(_desk_lender)],
) -> DeskResultOut:
    """Lend the scanned copy to the patron whose card was scanned, due as the patron's terms say.

    **An admin's, and in library mode every member's** (`_desk_lender`). The
    card resolves to an id and no name, so the screen the queue reads shows
    nobody. A member's checkout of a copy on an approval shelf answers 202
    with `outcome: requested`, unless an approval put it aside for this patron,
    when it lends due as the request asked (`_due_on_collection`). The
    loan itself is `_lend`'s, so the loan limit, digital, withdrawn, not for
    loan and already out refusals hold here exactly as at `POST /api/loans`,
    and so does the admin's `acknowledge_limit`, refused 403 from a station
    whoever it was enrolled for. A station
    reads a private copy as absent, as `_scanned` says, and refuses a copy on
    a reserved or an approval shelf outright, as `_refuse_reserved_at_a_station`
    and `_refuse_approval_at_a_station` say. A
    balance at the fee limit is a 409 `fees_due` until the same request comes
    again with `acknowledge_fees_due`, as `_refuse_fees_due` says; a blocked
    patron is a 409 `patron_blocked` nothing passes (`_refuse_a_blocked_patron`). A due date
    past the patron's hard due date is shortened to it (`circulation.capped`),
    and `at_hard_due_date` says so. A date the lender picked (`due_at`, ticket
    857) takes the place of the terms' period, held to that date as `_desk_due` says.

    **A copy still out answers 409 `already_out`**, and the same request with
    `acknowledge_still_out` returns it and lends it in one transaction (ticket
    856), as `_return_first` says. Where the scan named several copies, it
    asks which copy on loan rather than closing one (`_unsettled_relend`).
    """
    now = _now()
    _refuse_a_relend_at_a_station(payload, db)
    scanned = _scanned(payload, db, current_user)
    # The card before the narrowing, which keeps the copy put aside for this
    # patron and drops one put aside for another.
    patron_id = _card_holder(payload.card_number, db)
    books = _applicable(scanned, db, out=False, lending_to=patron_id)
    if len(books) > 1:
        return _choose(books, db, now)
    if still_out := _unsettled_relend(scanned, books[0], payload, db):
        return _choose(still_out, db, now)
    _return_first(books[0], patron_id, payload, db, current_user, now)
    lent = _lend_at_the_desk(books[0], patron_id, payload, db, current_user, now)
    copies = serialisation.desk_copies(books, db, now)
    if isinstance(lent, LoanRequest):
        response.status_code = status.HTTP_202_ACCEPTED
        filed = _requests_out(db, current_user, [lent], now)[0]
        return DeskResultOut(outcome="requested", copies=copies, request=filed)
    current = circulation.borrower_terms(db, patron_id, None, collection_id=books[0].collection_id)
    return DeskResultOut(
        outcome="done",
        copies=copies,
        at_hard_due_date=circulation.at_hard_due_date(db, lent, current, now),
    )


def _refuse_a_relend_at_a_station(payload: DeskCheckoutIn, db: Session) -> None:
    """A 403 for `acknowledge_still_out` from a station, before anything is read.

    Closing a loan the screen never shows is the desk's judgement that the
    copy in hand is the one on loan. At a self service station the borrower
    holds the scanner, and could take another reader's loan off them and
    charge them its late fee, by the reasoning `_dated_back` gives for Q410.
    """
    if payload.acknowledge_still_out and joined_station(db) is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a desk session returns a copy still out to lend it again.",
        )


def _unsettled_relend(scanned: list[Book], book: Book, payload: DeskCheckoutIn, db: Session) -> list[Book]:
    """With `acknowledge_still_out`, the copies on loan a scan naming several
    leaves to pick from, where the copy it settled on is out; else none.

    **A relend closes the loan of the copy in hand, so the scan must name it.**
    With every copy of an ISBN out, `_applicable` falls to the first, and
    returning it would close another reader's loan and charge them while the
    copy in hand stays out. So the desk picks, as a return of several copies
    out does (ticket 25), even from one copy on loan where the scan also named
    copies in. The pick comes back by id and is asked about alone.
    """
    if not payload.acknowledge_still_out or len(scanned) < 2:
        return []
    held = Loans.open_on(db, [copy.id for copy in scanned])
    return [copy for copy in scanned if copy.id in held] if book.id in held else []


def _return_first(
    book: Book, patron_id: int, payload: DeskCheckoutIn, db: Session, by: User, now: datetime
) -> None:
    """With `acknowledge_still_out`, take `book`'s open loan back as a desk
    return does, uncommitted, so `_lend`'s one commit writes both (ticket 856).

    **One transaction, never two**: a lend refused after this return (the
    patron's limit or block, a 409 that asks once, a pickup this return's
    capture filed for somebody first in the title's queue) raises before the
    commit, and the session closes with the return undone, so the copy is
    never back but unlent, nor lent with its old loan open. **The return is
    `_taken_back`, the desk's**, so its fee is frozen on the previous borrower
    (owner, Q231), its suspension written, the staff action log names who
    took it back, and the queue's first patron captures it; a desk patron
    first in that queue then collects the pickup it filed. A copy that came
    back since the 409 lends as any copy in. **A member's checkout of an
    approval copy returns nothing**: it would file a request and commit the
    return with nothing lent, so the copy stays out and answers `already_out`.
    """
    if not payload.acknowledge_still_out or _asks_an_admin(book, None, by):
        return
    # The borrower's row before the loan and the copy, the order every lend
    # takes (`_refuse_to_lend`): the return's capture holds the copy, and
    # without this a plain checkout of the copy to the same patron, holding
    # their row and waiting on the copy, deadlocks with it on Postgres.
    fees.hold_patron(db, patron_id)
    loan = _held_open_loan(book, db)
    if loan is not None:
        _taken_back(book, loan, db, now, back=now, by_user_id=by.id)


def _lend_at_the_desk(
    book: Book, patron_id: int, payload: DeskLendIn, db: Session, current_user: User, now: datetime
) -> Loan | LoanRequest:
    """Lend `book` to the patron as the desk does, due as their terms say: the
    checkout's and the record's one lend, so each refusal holds at both."""
    current = circulation.borrower_terms(db, patron_id, None, collection_id=book.collection_id)
    # A request, or a collection of one approved, is due from its collection,
    # not from this scan.
    requested = lending.needs_approval(book) and not current_user.is_admin
    _refuse_fees_due(patron_id, payload.acknowledge_fees_due, db)
    loan = LoanCreate(
        book_id=book.id,
        loaned_to_patron_id=patron_id,
        due_at=_desk_due(book, requested, current, payload.due_at, db, now),
        acknowledge_not_lendable=payload.acknowledge_not_lendable,
        acknowledge_damaged=payload.acknowledge_damaged,
        acknowledge_limit=payload.acknowledge_limit,
    )
    return _lend(book, loan, db, current_user, now, LoanDoor.DESK)


#: The `detail.code` on the record's 409 for a copy out to anybody else (Q135).
LENT_TO_ANOTHER: Final = "lent_to_another"


@router.post(
    "/desk/patrons/{patron_id}",
    response_model=RecordScanOut,
    responses={
        status.HTTP_202_ACCEPTED: {
            "model": RecordScanOut,
            "description": "A member's lend of a copy on an approval shelf, filed for an admin to answer.",
        }
    },
)
@refuses(403, 404)
def record_scan(
    patron_id: RowId,
    payload: RecordScanIn,
    db: DbSession,
    response: Response,
    current_user: Annotated[User, Depends(_desk_lender)],
) -> RecordScanOut:
    """The desk on one patron's record (ticket 825 phase 8): what a scan does depends on whose copy it is.

    | Scanned | Answer |
    |---|---|
    | another card, or a live pickup's slip | `switch`, its patron's id; nothing done |
    | a copy out to this patron | `returned` (or `held`), with the fee it charged |
    | a copy on the shelf, or put aside for this patron | `lent`, the pickup collected |
    | a copy out to anybody else | 409 `lent_to_another`, nothing credited to the wrong person (Q135) |
    | a lost copy | 409 `lost`: the desk's return finds it, the record does not |
    | held for another | 409 `held_for_another`; an admin passes it, cancelling the pickup (Q106) |
    | several copies that fit | `choose` |

    **Whoever may check out** (`_desk_lender`), in their own session: no
    station mark, since the record is not a station's. A lend meets every
    refusal of the desk's checkout, through the same `_lend_at_the_desk`. **A
    return is never refused or undone for a fee** (owner, Q136): the fee it
    charged comes back with it, once, for the desk's popup, and collecting it
    is a payment on the patron's ledger like any other. The copy is read
    through the viewer's Shelf, so a private copy is the 404 an absent one is.
    """
    _refuse_a_members_override(payload, current_user)
    patron = db.get(Patron, patron_id)
    if patron is None:
        raise HTTPException(status_code=404, detail="Patron not found")
    switch_to = _card_scanned(payload, db)
    if switch_to is not None:
        return RecordScanOut(outcome="switch", copies=[], patron_id=switch_to)
    return _scanned_on_the_record(patron.id, payload, db, response, current_user, _now())


def _refuse_a_members_override(payload: RecordScanIn, current_user: User) -> None:
    """A 403 for a member's lend past another reader's pickup, which is an admin's alone (Q106).

    Called before anything is read, so the refusal says nothing about the
    patron or the copy.
    """
    if payload.acknowledge_held_for_another and not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Only an admin may lend a copy held for another reader.")


def _scanned_on_the_record(
    patron_id: int, payload: RecordScanIn, db: Session, response: Response, current_user: User, now: datetime
) -> RecordScanOut:
    """A copy scanned for this patron, on their record or on a device holding them: returned or lent."""
    theirs, free = _whose(_found_on_the_record(payload, Shelf.seen_by(db, current_user.id)), patron_id, db)
    if theirs:
        return _returned_on_the_record(theirs, patron_id, db, now, current_user.id)
    if not free:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "On loan to another patron: return it at the desk.", "code": LENT_TO_ANOTHER},
        )
    return _lent_on_the_record(free, patron_id, payload, db, response, current_user, now)


#: The `detail.code` on the 404 of a held scan whose hold is over, so the
#: device lets go of the patron rather than words a missing copy.
HOLD_ENDED: Final = "hold_ended"


@router.post("/desk/patrons/{patron_id}/hold", response_model=DeskHoldCodeOut)
@refuses(403, 404)
def mint_hold_code(
    patron_id: RowId, db: DbSession, current_user: Annotated[User, Depends(_desk_lender)]
) -> DeskHoldCodeOut:
    """A desk hold code for this patron (ticket 825 phase 9, Q137), for their record to show as a QR code.

    **Whoever may use the record's desk** (`_desk_lender`), in their own
    session: no station mark, since the record is not a station's. The first
    phone or station to send the code (`POST /desk/hold`) before
    `expires_at`, ten minutes from now, holds the patron. A newer code for this
    patron cancels this one if it is still unspent. The code is in this answer
    and nowhere else: the server keeps its digest.
    """
    if db.get(Patron, patron_id) is None:
        raise HTTPException(status_code=404, detail="Patron not found")
    code, expires_at = desk_holds.mint(db, patron_id, _now())
    db.commit()
    return DeskHoldCodeOut(code=code, expires_at=expires_at)


@router.post("/desk/hold", response_model=DeskHoldOut)
@refuses(403, 404)
@station_route
def spend_hold_code(
    payload: DeskHoldIn, db: DbSession, current_user: Annotated[User, Depends(_desk_lender)]
) -> DeskHoldOut:
    """Spend a desk hold code read off a patron's record: this device now holds that patron (Q137).

    **Once**: the first device to send the code gets the hold secret, and the
    code is spent. The hold ends at `expires_at`, ten minutes from now, unless
    a scan under it starts the ten minutes again (Q347). A code never made,
    spent already or past its ten minutes is the same 404, so a refusal tells
    a guesser nothing. The answer names nobody, since a station's screen faces
    the queue.
    """
    spent = desk_holds.spend(db, payload.code, _now())
    if spent is None:
        raise HTTPException(status_code=404, detail="No such code, or it was used or has run out.")
    db.commit()
    hold, expires_at = spent
    return DeskHoldOut(hold=hold, expires_at=expires_at)


@router.post(
    "/desk/held",
    response_model=RecordScanOut,
    responses={
        status.HTTP_202_ACCEPTED: {
            "model": RecordScanOut,
            "description": "A member's lend of a copy on an approval shelf, filed for an admin to answer.",
        }
    },
)
@refuses(403, 404)
@station_route
def held_scan(
    payload: HeldScanIn,
    db: DbSession,
    response: Response,
    current_user: Annotated[User, Depends(_desk_lender)],
) -> RecordScanOut:
    """A scan on a phone or station holding a patron by a spent desk hold code (Q137).

    **What the record's desk does** (`record_scan`): a copy out to the patron
    is returned, one on the shelf lent to them, with each of its refusals,
    read through this device's Shelf, so a station meets a station's, and a
    member's phone answers a return's fee once as the record does (Q348).
    Two differences, both for a screen that may face the queue: a card
    answers `switch` with no `patron_id`, so the device lets go and holds
    that card as the desk does; and a station sends no `fee`, since the
    counter's own desk shows no money. An admin's lend past another reader's
    pickup is refused at a station, as passing a limit is. A hold that is
    over, or never was, is a 409 coded `hold_ended`. **Every other scan keeps
    the hold ten more minutes** (Q347), a refused one too, so the extension
    is committed before the scan is read.
    """
    _refuse_a_members_override(payload, current_user)
    at_a_station = joined_station(db) is not None
    if payload.acknowledge_held_for_another and at_a_station:
        raise HTTPException(status_code=403, detail="Only an admin may lend a copy held for another reader.")
    now = _now()
    patron_id = desk_holds.held(db, payload.hold, now)
    if patron_id is None:
        raise HTTPException(
            status_code=409, detail={"message": "This device no longer holds a patron.", "code": HOLD_ENDED}
        )
    db.commit()
    if payload.scanned is not None and accession.classify(payload.scanned) == "card":
        return RecordScanOut(outcome="switch", copies=[])
    answer = _scanned_on_the_record(patron_id, payload, db, response, current_user, now)
    return answer.model_copy(update={"fee": None}) if at_a_station else answer


def _card_scanned(payload: RecordScanIn, db: Session) -> int | None:
    """The patron the record's scan names, a card or a live pickup's slip, or None where it names neither.

    A slip's pickup code is read first, and only a live one names anybody
    (`lending.patron_of_pickup_code`), so a closed pickup's code falls through
    to the copy lookup and reads as unknown, as any code naming no copy does.
    """
    if payload.scanned is None:
        return None
    coded = lending.patron_of_pickup_code(db, payload.scanned)
    if coded is not None:
        return coded
    if accession.classify(payload.scanned) != "card":
        return None
    return _card_holder(payload.scanned, db)


def _found_on_the_record(payload: RecordScanIn, shelf: Shelf) -> list[Book]:
    """The copies on `shelf` the record's scan names, a 404 where none.

    **Resolved as a return resolves**, lost copies included, so a lost copy
    scanned on the record reaches the lend and meets its coded 409 `lost`
    (`_refuse_off_the_shelf`) rather than being the 404 an absent copy is.
    Where another copy the scan names is in, `_applicable` narrows to it and
    the lost one is never offered for a pick.
    """
    return _or_not_found(_found(payload, shelf, returning=True))


def _whose(found: list[Book], patron_id: int, db: Session) -> tuple[list[Book], list[Book]]:
    """Of `found`, those out to this patron and those on the shelf, in one statement."""
    out = Loans.open_on(db, [book.id for book in found])
    theirs = [book for book in found if book.id in out and out[book.id].loaned_to_patron_id == patron_id]
    return theirs, [book for book in found if book.id not in out]


def _returned_on_the_record(
    books: list[Book], patron_id: int, db: Session, now: datetime, by_user_id: int
) -> RecordScanOut:
    """Return this patron's one copy of `books`, or ask which, with the fee the return charged."""
    if len(books) > 1:
        return RecordScanOut(outcome="choose", copies=serialisation.desk_copies(books, db, now))
    held, fee = _give_back_at_the_desk(
        books[0], _open_loan_on(books[0], db), db, now, back=now, by_user_id=by_user_id
    )
    copies = serialisation.desk_copies(books, db, now)
    accrued = None
    if fee is not None:
        owed = fees.total_owed(fees.balance(db, patron_id))
        accrued = AccruedFeeOut(
            fee_id=fee.id,
            patron_id=patron_id,
            amount_minor=fee.amount_minor,
            owed_minor=owed,
            currency=fee.currency,
        )
    if held is None:
        return RecordScanOut(outcome="returned", copies=copies, fee=accrued)
    return RecordScanOut(outcome="held", copies=copies, held=_held_for_out(held, db), fee=accrued)


def _lent_on_the_record(
    books: list[Book],
    patron_id: int,
    payload: RecordScanIn,
    db: Session,
    response: Response,
    current_user: User,
    now: datetime,
) -> RecordScanOut:
    """Lend one of `books`, all on the shelf, to this patron, or ask which."""
    books = _applicable(books, db, out=False, lending_to=patron_id)
    if len(books) > 1:
        return RecordScanOut(outcome="choose", copies=serialisation.desk_copies(books, db, now))
    released = _cancel_held_for_another(books[0], patron_id, payload, db, current_user, now)
    lent = _lend_at_the_desk(books[0], patron_id, payload, db, current_user, now)
    copies = serialisation.desk_copies(books, db, now)
    if isinstance(lent, LoanRequest):
        response.status_code = status.HTTP_202_ACCEPTED
        filed = _requests_out(db, current_user, [lent], now)[0]
        return RecordScanOut(outcome="requested", copies=copies, request=filed)
    if released is not None:
        _fill_again(released, db, now)
    return RecordScanOut(outcome="lent", copies=copies, pickup_cancelled=released is not None)


def _cancel_held_for_another(
    book: Book, patron_id: int, payload: RecordScanIn, db: Session, current_user: User, now: datetime
) -> list[int] | None:
    """Cancel the pickup holding `book` for another reader, where an admin sent
    `acknowledge_held_for_another` (owner, Q106): the ids of the holds it had
    filled, or None where no pickup was cancelled.

    `record_scan` has already refused the flag to anybody but an admin. The
    pickup closes as the desk's cancel closes one, with the admin as
    `closed_by_user_id`: that is the trace. **A hold it filled waits again at
    its old place** (owner, Q322), rather than staying filled as the desk's
    cancel leaves one: the reader lost the copy to nothing they did.
    `_fill_again` then offers it a copy that is in. Flushed, not committed,
    so a refusal the lend then meets cancels nothing.
    """
    if not payload.acknowledge_held_for_another:
        return None
    held = lending.live_pickups_on(db, [book.id], now).get(book.id)
    if held is None or lending.holds_for(held, None, patron_id, None):
        return None
    lending.cancel_pickup(db, held, now, current_user.id)
    return lending.release_hold(db, [held], now)


def _fill_again(released: list[int], db: Session, now: datetime) -> None:
    """Fill the holds an override released from a copy of the title that is in, as the desk's Fill does.

    **After the lend**, so the copy just lent is out and never the one taken.
    Without this, a reader whose pickup was cancelled would wait at the head
    of the queue with another copy on the shelf, until some copy came back
    (owner, Q322). `lending.fill` fills the title's first in line, which is
    the released hold unless an earlier placed one waits too, so nobody is
    jumped. Where no copy is in, the hold waits at its place for the next
    copy back. **Committed here**: the lend committed its own transaction
    (`_lend`), so a fill left to the request's end would be rolled back.
    """
    today = circulation.library_today(db, now)
    for hold_id in released:
        try:
            lending.fill(db, db.get_one(Hold, hold_id), now, library_today=today)
        except lending.HoldRefused:
            break
    db.commit()


@router.post("/desk/card", response_model=DeskCardOut)
@refuses(403, 404)
@station_route
def desk_card(
    payload: DeskCardIn, db: DbSession, current_user: Annotated[User, Depends(_desk_lender)]
) -> DeskCardOut:
    """Read a scanned card: whose it is, as an id, and whether they owe fees.

    **Whoever may check out** (`_desk_lender`): an admin, and in library mode
    every member, who takes a fee at the desk (Q231) and so needs the mark that
    opens the payment panel; a station may, since a station takes payments. A
    member already reads the id at the desk search and the balance on the
    bill. The card is in the body and never a path or a query, so the number
    stays out of the access log. The answer names nobody and states no amount
    (`DeskCardOut`). **403** for a member in a household, **404** for an
    unknown card, **409** `card_withdrawn` for a replaced one, as at checkout.
    """
    patron_id = _card_holder(payload.card_number, db)
    return DeskCardOut(patron_id=patron_id, fees_due=fees.owes(db, patron_id))


@router.post("/desk/lost", response_model=DeskResultOut)
@refuses(403, 404)
@station_route
def desk_lost(payload: DeskScanIn, db: DbSession, current_user: CurrentUser) -> DeskResultOut:
    """Declare the scanned copy's open loan lost, at the desk (ticket 844).

    **The station's door to a declare** (owner, Q233: any joined station may
    declare): a station lists no loans and the desk names no borrower, so the
    copy is named by a typed or scanned code, as a renewal's is, and the loan
    is the copy's open one. Who may is `_refuse_a_declare_by`'s, as at
    `POST /api/loans/{id}/lost`; **no amount is taken**, so the computed
    replacement is charged (Q254: typing one is an admin's in their own
    session, on the loan's own route). A scan naming several copies on loan
    declares none and answers `choose`. A lost copy is not on the desk's shelf
    and a station reads a private copy as absent, both as `_scanned` says.
    """
    _refuse_a_member_s_own_desk_declare(current_user, db)
    now = _now()
    books = _applicable(_scanned(payload, db, current_user), db, out=True)
    if len(books) > 1:
        return _choose(books, db, now)
    loan = _open_loan_on(books[0], db)
    _refuse_a_declare_by(loan, current_user, db)
    _declare(db, loan, now, current_user, None)
    db.commit()
    return DeskResultOut(outcome="done", copies=serialisation.desk_copies(books, db, now))


@router.post("/desk/use", response_model=DeskResultOut)
@refuses(404)
@station_route
def desk_use(payload: DeskScanIn, db: DbSession, current_user: CurrentUser) -> DeskResultOut:
    """Record that the scanned copy was read in the building without a loan
    (analytics INH2, Koha's local use): a copy left on a table, put back by the desk.

    A shelf action, as a return is, so any member and a station may record
    it, and it names no borrower. Counted at the event and item free
    (`tallies.Measure.USED_HERE`): a private copy counts nowhere. Answered
    `used`, and nothing about the copy changes.

    **Only a copy on the shelf.** One out on loan, a reading room loan
    included, is its borrower's to read and its loan is counted already, so
    the scan is the 409 `already_out` a checkout answers. A scan naming
    several copies on the shelf records none and answers `choose`. A lost copy
    is not on the desk's shelf, and a station reads a private copy as absent,
    both as `_scanned` says: a return scan finds a lost one. **A digital copy
    is the 404 an absent one is**, picked by id as a scan already answers
    (`circulation.copies`): a file is asked for, never read at a table.
    A return scan of a copy that is not out records the same use (ticket 860),
    save the 409 exceptions `desk_return` names.
    """
    now = _now()
    books = _on_the_shelf(_scanned(payload, db, current_user), db)
    if len(books) > 1:
        return _choose(books, db, now)
    tallies.count_copy(db, tallies.Measure.USED_HERE, books[0], now)
    db.commit()
    return DeskResultOut(outcome="used", copies=serialisation.desk_copies(books, db, now))


def _on_the_shelf(scanned: list[Book], db: Session) -> list[Book]:
    """The physical copies of `scanned` a use applies to, as `desk_use` says:
    several for a pick, else one; a 409 `already_out` for one on loan."""
    physical = [book for book in scanned if not lending.is_requested_not_lent(book)]
    books = _applicable(_or_not_found(physical), db, out=False)
    if len(books) == 1 and _on_loan(books, db):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "Book is already loaned out", "code": ALREADY_OUT},
        )
    return books


def _card_holder(card_number: str, db: Session) -> int:
    """The patron a scanned card names, read by `patrons.scanned_card_holder`,
    or a 404, or a 409 for a replaced card."""
    patron_id = patrons.scanned_card_holder(db, card_number)
    if patron_id == "withdrawn":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "This card was replaced: keep it and ask for the current one.",
                "code": CARD_WITHDRAWN,
            },
        )
    if isinstance(patron_id, str):
        raise HTTPException(status_code=404, detail="Patron not found")
    return patron_id


def _refuse_an_acknowledge_not_an_admins_own(payload: LoanCreate, db: Session, current_user: User) -> None:
    """A 403 for `acknowledge_limit` from anybody but an admin in their own session, at the limit or not.

    Before the count, so the answer does not say whether the borrower is at
    their limit. Admin only, not anybody at the desk, because desk
    operators are members who borrow under limits themselves, and a member
    who could acknowledge would pass their own (design section 5).

    **A joined station is refused whoever it was enrolled for.** Passing a
    limit is a person's decision (Q145), and the trace names them; at a
    station `current_user` is the member it was enrolled for, not whoever
    holds the scanner, so a pass there would name an admin who was not
    present. As `RESERVED_AT_A_STATION` reasons.
    """
    if payload.acknowledge_limit and (not current_user.is_admin or joined_station(db) is not None):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an admin, in their own session, may lend past a loan limit.",
        )


def _refuse_past_the_limit(
    payload: LoanCreate, terms: circulation.Rule | None, db: Session, current_user: User
) -> bool:
    """A 409 once this borrower holds as many loans as their terms allow,
    unless an admin acknowledged it; whether that acknowledgement passed it.

    No terms (a member in a household) and no limit refuse nothing. A member
    lending to themselves is refused as any member is, and cannot acknowledge:
    `_refuse_an_acknowledge_not_an_admins_own`. An acknowledgement within the limit passes
    nothing, so the loan carries no trace.

    **The override counts under the same lock as the refusal**, `_held_open`'s,
    so whether the loan was past the limit is read after any racing loan for
    the borrower committed, and the trace is never missed.

    **A loan a member records to a typed name counts against the member**, in
    library mode, and is refused at the member's own limit: a typed name has
    no terms, so without it a member at their limit lends the next copy to a
    name of their choosing, their own included. An admin's typed name loans
    are the desk's and count against nobody.
    """
    if payload.loaned_to_name is not None:
        if current_user.is_admin:
            return False
        # The limit alone is read, and no shelf sets one (Q194).
        terms = circulation.borrower_terms(db, None, current_user.id, collection_id=None)
    limit = None if terms is None else terms.max_concurrent_loans
    if limit is None or _held_open(db, payload, current_user) < limit:
        return False
    # The admin check again, though `_lend` refused a member's first: without
    # it, a later edit that moves that refusal lets a member pass their own limit.
    if not (payload.acknowledge_limit and current_user.is_admin):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "This borrower holds as many loans as their loan terms allow.",
                "code": LOAN_LIMIT,
            },
        )
    return True


def _held_open(db: Session, payload: LoanCreate, current_user: User) -> int:
    """The open loans the limit counts, read after the borrower's row is locked.

    **The lock is what holds the limit when two loans race.** Without it two
    requests for one borrower, each for a different copy, both count one under
    the limit under READ COMMITTED and both commit. An UPDATE that writes a
    column its own value takes the row lock on Postgres and the write lock on
    SQLite, as `lending.hold_open` does for a loan, so the second request
    counts after the first has committed. The borrower is the patron, the
    member, or, for a typed name, the member recording it.
    """
    if payload.loaned_to_patron_id is not None:
        db.execute(
            update(Patron)
            .where(Patron.id == payload.loaned_to_patron_id)
            .values(enrolled_at=Patron.enrolled_at)
            .execution_options(synchronize_session=False)
        )
        return lending.open_loans_held_by(db, patron_id=payload.loaned_to_patron_id)
    user_id = current_user.id if payload.loaned_to_user_id is None else payload.loaned_to_user_id
    db.execute(
        update(User)
        .where(User.id == user_id)
        .values(created_at=User.created_at)
        .execution_options(synchronize_session=False)
    )
    borrower = db.get(User, user_id)
    recorded = borrower is not None and not borrower.is_admin
    return lending.open_loans_held_by(db, user_id=user_id, recorded=recorded)


def _refuse_fees_due(patron_id: int, acknowledged: bool, db: Session) -> None:
    """A 409 `fees_due` while this patron's balance is at the fee limit, unless acknowledged.

    **Refused once, then allowed**, the `not_lendable` pattern (owner, ticket
    831 Q68): a library that set a limit wants the desk to stop and ask, and a
    librarian who has asked may still lend. The message carries no amount,
    since the counter screen shows it to the queue. Only checkout asks; a
    member's lend by id is refused outright instead
    (`_refuse_a_members_lend_at_the_fee_limit`), and a renewal at the desk is
    never refused for fees (`fees` module docstring).
    """
    if not acknowledged and fees.at_the_limit(db, patron_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": (
                    "This patron owes fees at the library's limit. Send acknowledge_fees_due to lend anyway."
                ),
                "code": FEES_DUE,
            },
        )


# ── Requests to lend a copy on an approval shelf ──────────────────────────────
#
# A member's lend of a copy on an approval shelf files a `LoanRequest`
# (`_file_request`). Its requester and every admin read it, and only on a Book
# the Shelf already lets them see; an admin approves or declines it and its
# requester may cancel it, each closing a pending request and nothing else.

#: The most requests one listing returns, newest first. A queue is answered as
#: it comes, so a long one is a backlog and not a page anybody reads to the end.
REQUESTS_LISTED: Final = 200


def _requests(db: Session, viewer: User) -> RowQuery[LoanRequest]:
    """The requests this viewer is party to: their own, or every one for an admin.

    Not yet narrowed to the Shelf: `_requests_out` drops the ones on a Book
    the viewer cannot see, so a request outlives its copy turning private
    without disclosing it.
    """
    query = db.query(LoanRequest).options(
        joinedload(LoanRequest.requested_by),
        joinedload(LoanRequest.loaned_to),
        joinedload(LoanRequest.decided_by),
    )
    if not viewer.is_admin:
        query = query.filter(LoanRequest.requested_by_user_id == viewer.id)
    return query


def _requests_out(db: Session, viewer: User, rows: list[LoanRequest], now: datetime) -> list[LoanRequestOut]:
    """Serialise requests, dropping any on a Book the Shelf does not show this viewer.

    Two statements for the page, a third for an admin when a patron is named
    and a fourth when one is approved: the titles through the Shelf, the
    patrons through `patrons.named_on_loans`, which names nobody to a member,
    and where each approved one's pickup stands at `now`.
    """
    ids = {row.book_id for row in rows}
    shelf = Shelf.seen_by(db, viewer.id).where(Book.id.in_(ids))
    titles = dict(shelf.select(Book.id, Book.title)) if ids else {}
    named = patrons.named_on_loans(db, viewer, rows)
    approved = [row.id for row in rows if row.status == LoanRequestStatus.APPROVED and row.book_id in titles]
    fetched = lending.pickups_filed_by(db, approved, now)
    out = []
    for row in rows:
        if row.book_id not in titles:
            continue
        item = LoanRequestOut.model_validate(row)
        item.book_title = titles[row.book_id]
        item.patron = serialisation.loan_patron(row, named)
        item.pickup = fetched.get(row.id)
        out.append(item)
    return out


def _pending_request(request_id: int, db: Session, viewer: User, now: datetime) -> LoanRequest:
    """One request this viewer may act on, still pending: a 404 otherwise, or a 409 once closed."""
    found = _requests(db, viewer).filter(LoanRequest.id == request_id).first()
    if found is None or not _requests_out(db, viewer, [found], now):
        raise HTTPException(status_code=404, detail="Request not found")
    if found.status != LoanRequestStatus.PENDING:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "This request has already been closed.", "code": REQUEST_CLOSED},
        )
    return found


def _close(
    found: LoanRequest, outcome: LoanRequestStatus, db: Session, viewer: User, now: datetime
) -> LoanRequestOut:
    _decide(found, outcome, db, viewer, now)
    _count_the_close(db, found, outcome, now)
    db.commit()
    return _requests_out(db, viewer, [found], now)[0]


def _decide(found: LoanRequest, outcome: LoanRequestStatus, db: Session, viewer: User, now: datetime) -> None:
    """Close `found` as `outcome`, or roll back and answer 409 `request_closed` if another answer closed it.

    **An UPDATE that still requires `pending`**, as `lending.hold_open` does
    for a loan. Two answers racing, an approval and a decline or the
    requester's cancel, both read it pending in `_pending_request`; written
    by key alone the later commit won, and a declined request kept the live
    pickup its approval filed, which any member then lends without an admin.
    The write takes the row lock on Postgres and the write lock on SQLite, so
    the later answer finds it closed. Expired, so the caller reads it afresh.
    """
    decided = db.execute(
        update(LoanRequest)
        .where(LoanRequest.id == found.id, LoanRequest.status == LoanRequestStatus.PENDING)
        .values(status=outcome, decided_by_user_id=viewer.id, decided_at=now)
        .execution_options(synchronize_session=False)
    )
    if cast(CursorResult[Any], decided).rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "This request has already been closed.", "code": REQUEST_CLOSED},
        )
    db.expire(found)


#: What each way a request closes is counted as. An approval is not here: it
#: is counted in `approve_loan_request`, beside the pickup it files.
_CLOSED_AS: Final = {
    LoanRequestStatus.DECLINED: tallies.Measure.REQUEST_DECLINED,
    LoanRequestStatus.CANCELLED: tallies.Measure.REQUEST_CANCELLED,
}


def _count_the_close(db: Session, found: LoanRequest, outcome: LoanRequestStatus, at: datetime) -> None:
    """Count a request closed as `outcome` at its `decided_at`, and an admin's decision's wait.

    A cancel is the member's own, so it adds no minutes to the decisions' wait.
    """
    tallies.count_copy(db, _CLOSED_AS[outcome], found.book, at)
    if outcome == LoanRequestStatus.DECLINED:
        _count_the_wait(db, found, at)


def _count_the_wait(db: Session, found: LoanRequest, at: datetime) -> None:
    """Add the whole minutes `found` waited for an admin's decision at `at` to `DECISION_MINUTES`."""
    minutes = max(0, int((at - found.requested_at).total_seconds() // 60))
    tallies.count(
        db, tallies.Measure.DECISION_MINUTES, at, tallies.of_copy(found.book), book=found.book, by=minutes
    )


@router.get("/requests", response_model=list[LoanRequestOut])
def list_loan_requests(
    db: DbSession,
    current_user: CurrentUser,
    book_id: Annotated[int | None, Query(ge=1, le=MAX_ROW_ID)] = None,
    pending: bool = False,
) -> list[LoanRequestOut]:
    """The requests to lend an approval copy the caller is party to, newest first.

    A member reads their own; an admin reads every one. `book_id` narrows to
    one copy, `pending` to the ones still waiting.
    """
    query = _requests(db, current_user)
    if book_id is not None:
        query = query.filter(LoanRequest.book_id == book_id)
    if pending:
        query = query.filter(LoanRequest.status == LoanRequestStatus.PENDING)
    rows = query.order_by(LoanRequest.requested_at.desc(), LoanRequest.id.desc()).limit(REQUESTS_LISTED).all()
    return _requests_out(db, current_user, rows, _now())


def _approved_due_at(
    found: LoanRequest, now: datetime, current: circulation.Rule, db: Session
) -> datetime | None:
    """When a request's loan issued at `now` is due: the period asked for, from
    now and onto an open day, else the loan rule's; either no later than the
    hard due date (`circulation.capped`)."""
    if found.due_at is not None and found.due_at > found.requested_at:
        asked = circulation.on_an_open_day(db, now + (found.due_at - found.requested_at))
        return circulation.capped(db, asked, current, now)
    return circulation.due_at(db, now, current)


#: The `code` of the 409 an approval answers when its copy went out, or was
#: put aside for another pickup, while the request waited. The request stays
#: pending.
COPY_TAKEN_MEANWHILE: Final = "copy_taken_meanwhile"


@router.post("/requests/{request_id}/approve", response_model=LoanRequestOut)
@refuses(403, 404)
def approve_loan_request(
    request_id: RowId,
    db: DbSession,
    current_user: AdminUser,
    payload: LoanRequestApproval | None = None,
) -> LoanRequestOut:
    """Approve a pending request, putting its copy aside for the borrower asked for.

    **Approval files a pickup and lends nothing** (owner, Q96 of ticket 824,
    replacing Q91's loan at once): the copy waits to be fetched, and the loan
    is issued when the borrower collects it, through `_lend` with every
    refusal checked again then and, unless the lender types a date, the
    period asked for counted from that day (`_due_on_collection`).

    **Refused where the lend would be refused now** (`_refuse_to_lend`, as
    this admin): out, put aside for another, withdrawn, digital, restricted.
    So a pickup never waits on a copy nobody could lend. The loan limit is
    the exception: it counts open loans and no pickup, and it counts a typed
    name against this admin, who counts against nobody, where the member's
    own lend counted it against the member; collection counts it again.
    **A `lending = never` copy asks this admin once**, with `not_lendable`,
    and `payload` carries the acknowledgement: an owner may mark it never
    while the request waits. **A patron at their request limit is never
    refused here**: the pickup stores this admin as its trace
    (`_past_the_request_limit`).
    """
    now = _now()
    found = _pending_request(request_id, db, current_user, now)
    book = Shelf.seen_by(db, current_user.id).where(Book.id == found.book_id).first()
    if book is None:
        raise HTTPException(status_code=404, detail="Request not found")
    over_limit_by = _past_the_request_limit(found, db, current_user, now)
    asked = LoanCreate(
        book_id=book.id,
        loaned_to_user_id=found.loaned_to_user_id,
        loaned_to_name=found.loaned_to_name,
        loaned_to_patron_id=found.loaned_to_patron_id,
        acknowledge_not_lendable=payload is not None and payload.acknowledge_not_lendable,
    )
    _refuse_to_lend(book, asked, db, current_user, now)
    _decide(found, LoanRequestStatus.APPROVED, db, current_user, now)
    tallies.count_copy(db, tallies.Measure.REQUEST_APPROVED, book, now)
    _count_the_wait(db, found, now)
    _file_the_pickup(found, db, now, over_limit_by)
    db.commit()
    return _requests_out(db, current_user, [found], now)[0]


def _past_the_request_limit(found: LoanRequest, db: Session, current_user: User, now: datetime) -> int | None:
    """This admin's id where the patron `found` names is at their request limit, as the trace; else None.

    **Never a refusal**: only an admin approves, and an admin files past the
    limit with a trace (owner, Q145 of ticket 825), as the desk's override
    does (`lending.place_hold`). Without it a patron holds a sixth live pickup
    that no `over_limit_by_user_id` accounts for. A member or a typed name
    has no request limit.

    **The patron's row is locked before `_refuse_to_lend` holds the copy**,
    the order `lending.place_hold` takes them in: taken the other way, an
    approval and a desk's place for this patron deadlock on Postgres. Under
    the lock an approval and the patron's own ask count each other.
    """
    patron_id = found.loaned_to_patron_id
    if patron_id is None:
        return None
    fees.hold_patron(db, patron_id)
    limit = circulation.request_limit(db, patron_id)
    return current_user.id if lending.at_the_request_limit(db, patron_id, limit, now) else None


def _file_the_pickup(found: LoanRequest, db: Session, now: datetime, over_limit_by: int | None) -> None:
    """Put the copy aside for `found`, or roll back and answer 409 `COPY_TAKEN_MEANWHILE`.

    The 409 covers both the check under the hold and the index behind it,
    which a second pickup filed at once on SQLite meets at the flush. Every
    `IntegrityError` reads as that race: the borrower and the request it
    names are copied from a request that holds the same constraints.
    """
    try:
        filed = lending.file_pickup(db, found, now, over_limit_by)
    except IntegrityError:
        filed = None
    if filed is None:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "The copy is out or put aside for another pickup.",
                "code": COPY_TAKEN_MEANWHILE,
            },
        )


@router.post("/requests/{request_id}/decline", response_model=LoanRequestOut)
@refuses(403, 404)
def decline_loan_request(request_id: RowId, db: DbSession, current_user: AdminUser) -> LoanRequestOut:
    """Decline a pending request. Nothing is lent and the copy is unchanged."""
    now = _now()
    request = _pending_request(request_id, db, current_user, now)
    return _close(request, LoanRequestStatus.DECLINED, db, current_user, now)


@router.post("/requests/{request_id}/cancel", response_model=LoanRequestOut)
@refuses(403, 404)
def cancel_loan_request(request_id: RowId, db: DbSession, current_user: CurrentUser) -> LoanRequestOut:
    """Withdraw a pending request, by the member who asked alone.

    404 for another member, who reads only their own requests (`_requests`), so
    an id probe learns nothing; 403 for an admin, who reads every one.
    """
    now = _now()
    found = _pending_request(request_id, db, current_user, now)
    if found.requested_by_user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the member who asked cancels a request.")
    return _close(found, LoanRequestStatus.CANCELLED, db, current_user, now)


@router.get("/circulation", response_model=CirculationOut)
def get_circulation(db: DbSession, current_user: AdminUser) -> CirculationOut:
    """The default loan terms and the retention in force, with how many loans the
    retention would delete now."""
    return _circulation_out(db, _now(), current_user)


def _circulation_out(db: Session, now: datetime, admin: User) -> CirculationOut:
    kept = circulation.retention(db)
    keyed = _shelf_rows_told(db, admin)
    return CirculationOut(
        rule=_rule_out(circulation.terms_for(db, None)),
        collections=[_own_shelf_terms(row) for row in keyed if row.category_id is None],
        cells=[_own_shelf_terms(row) for row in keyed if row.category_id is not None],
        retention=RetentionOut(
            days=kept.days,
            chosen=kept.chosen,
            confirmed=kept.confirmed,
            removable=circulation.removable(db, kept.days, now),
            scheduled=config.overdue_ticker_enabled(),
            library_default_days=circulation.LIBRARY_RETENTION_DAYS,
        ),
    )


def _rule_out(terms: circulation.Rule) -> LoanRuleIn:
    return LoanRuleIn(
        loan_period_days=terms.loan_period_days,
        renewals_allowed=terms.renewals_allowed,
        max_concurrent_loans=terms.max_concurrent_loans,
        max_open_requests=terms.max_open_requests,
        pickup_hold_days=terms.pickup_hold_days,
        renew_not_before_days=terms.renew_not_before_days,
        hard_due_on=terms.hard_due_on,
        overdue_block_at=terms.overdue_block_at,
        suspension_days_per_late_day=terms.suspension_days_per_late_day,
        suspension_max_days=terms.suspension_max_days,
        auto_renews=terms.auto_renews,
    )


def _rule_in(payload: LoanRuleIn) -> circulation.Rule:
    return circulation.Rule(
        loan_period_days=payload.loan_period_days,
        renewals_allowed=payload.renewals_allowed,
        max_concurrent_loans=payload.max_concurrent_loans,
        max_open_requests=payload.max_open_requests,
        pickup_hold_days=payload.pickup_hold_days,
        renew_not_before_days=payload.renew_not_before_days,
        hard_due_on=payload.hard_due_on,
        overdue_block_at=payload.overdue_block_at,
        suspension_days_per_late_day=payload.suspension_days_per_late_day,
        suspension_max_days=payload.suspension_max_days,
        auto_renews=payload.auto_renews,
    )


@router.put("/circulation/rule", response_model=CirculationOut)
def put_loan_rule(payload: LoanRuleIn, db: DbSession, current_user: SettingsAdmin) -> CirculationOut:
    """Replace the default loan terms, which every borrower whose category has
    no terms of its own borrows under. Loans already out keep the due date
    they were issued with. Each term moved is kept in the staff action log
    with its values, all numbers and dates (`staff_log.settings_changed`)."""
    now = _now()
    new = _rule_in(payload)
    before = vars(circulation.terms_for(db, None))
    staff_log.settings_changed(db, before, vars(new), current_user.id, now, with_values=True)
    circulation.set_rule(db, new)
    _commit_terms(db)
    return _circulation_out(db, now, current_user)


#: The gates on every category terms route: admin only, then library mode
#: only (`dependencies.library_mode_only`, the fees router's gate too, so a
#: household is 404 as on every patron category surface). A member is 403 in
#: either mode. A route's own `dependencies` run before its parameters', so
#: neither mode answers whether a category exists.
_TERMS_GATES: Final = [Depends(require_admin), Depends(library_mode_only)]

#: The `code` of the 409 a terms write answers when another write of the same
#: key, or the collection's delete, landed first.
TERMS_CHANGED_MEANWHILE: Final = "terms_changed_meanwhile"


def _commit_terms(db: Session) -> None:
    """Commit one key's terms, or roll back and answer 409 `TERMS_CHANGED_MEANWHILE`.

    Two first writes of one key both find no row and both add one
    (`circulation.set_rule`), and the second meets `uq_loan_rules_one_per_key`
    at its commit; a collection deleted meanwhile meets the foreign key there.
    Without this either is a 500. Retrying is the client's: its write lost to
    one it has not read.
    """
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "These terms were changed meanwhile. Reload them and try again.",
                "code": TERMS_CHANGED_MEANWHILE,
            },
        ) from None


def _category_terms_out(db: Session, category: PatronCategory) -> CategoryTermsOut:
    own = circulation.own_terms(db, category.id)
    return CategoryTermsOut(
        category_id=category.id,
        own=own is not None,
        rule=_rule_out(own or circulation.terms_for(db, None)),
    )


@router.get(
    "/circulation/categories/{category_id}", response_model=CategoryTermsOut, dependencies=_TERMS_GATES
)
def get_category_terms(category: CategoryById, db: DbSession) -> CategoryTermsOut:
    """The terms one category borrows under: its own, or the default it falls back to."""
    return _category_terms_out(db, category)


@router.put(
    "/circulation/categories/{category_id}", response_model=CategoryTermsOut, dependencies=_TERMS_GATES
)
def put_category_terms(
    category: CategoryById, payload: LoanRuleIn, db: DbSession, _admin: SettingsAdmin
) -> CategoryTermsOut:
    """Give a category terms of its own, a whole set, replacing any it had.

    **409** `category_retired` for a retired category, whose patrons have all
    moved and whose row retirement deleted. A loan already out keeps its due
    date and takes the new renewals cap at its next renewal.
    """
    if category.retired_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "This category is retired.", "code": CATEGORY_RETIRED},
        )
    circulation.set_rule(db, _rule_in(payload), category.id)
    _commit_terms(db)
    return _category_terms_out(db, category)


@router.delete(
    "/circulation/categories/{category_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=_TERMS_GATES
)
def delete_category_terms(category: CategoryById, db: DbSession, _admin: SettingsAdmin) -> Response:
    """Return a category to the default terms. A category with none of its own answers 204 too."""
    circulation.remove_terms(db, category.id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@refuses(status.HTTP_404_NOT_FOUND)
def _told_collection(collection_id: RowId, db: DbSession, admin: AdminUser) -> Collection:
    """The collection a terms path names, or 404.

    **Asked of `Shelving`, never read by id**, as `routers/fees._rule_key`
    asks: an admin has no privilege over another member's private books, so a
    bare read would answer 404 or not for a collection holding only those,
    and that answer is the existence `Shelving` withholds."""
    found = Shelving.seen_by(db, admin.id).resolve(collection_id)
    if found is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Collection not found.")
    return found


CollectionById = Annotated[Collection, Depends(_told_collection)]


def _shelf_rows_told(db: Session, admin: User) -> list[LoanRule]:
    """Every row naming a collection, less those on one this admin may not be told exists."""
    rows = circulation.keyed_by_collection(db)
    named = {row.collection_id for row in rows if row.collection_id is not None}
    withheld = Shelving.seen_by(db, admin.id).withheld(named)
    return [row for row in rows if row.collection_id not in withheld]


def _shelf_rule(source: LoanRule | circulation.Rule) -> ShelfTermsIn:
    """The item half of a row or a rule, as a collection's terms carry it."""
    return ShelfTermsIn(
        loan_period_days=source.loan_period_days,
        renewals_allowed=source.renewals_allowed,
        renew_not_before_days=source.renew_not_before_days,
    )


def _own_shelf_terms(row: LoanRule) -> ShelfTermsOut:
    key = TermsKeyOut(category_id=row.category_id, collection_id=row.collection_id)
    return ShelfTermsOut(
        category_id=row.category_id,
        collection_id=cast(int, row.collection_id),
        own=True,
        source=key,
        rule=_shelf_rule(row),
    )


def _shelf_terms_out(db: Session, category_id: int | None, collection: Collection) -> ShelfTermsOut:
    source, rule = circulation.item_terms(db, category_id, collection.id)
    return ShelfTermsOut(
        category_id=category_id,
        collection_id=collection.id,
        own=source == (category_id, collection.id),
        source=None if source is None else TermsKeyOut(category_id=source[0], collection_id=source[1]),
        rule=_shelf_rule(rule),
    )


def _set_shelf_terms(
    db: Session, category_id: int | None, collection: Collection, payload: ShelfTermsIn
) -> ShelfTermsOut:
    # No limits and no hard due date: a row naming a collection carries none
    # (Q194, Q318), and `ck_loan_rules_shelf_sets_no_limits` and
    # `ck_loan_rules_shelf_sets_no_hard_due` refuse one that does.
    rule = circulation.Rule(
        payload.loan_period_days,
        payload.renewals_allowed,
        None,
        None,
        renew_not_before_days=payload.renew_not_before_days,
    )
    circulation.set_rule(db, rule, category_id, collection.id)
    _commit_terms(db)
    return _shelf_terms_out(db, category_id, collection)


_SHELF: Final = "/circulation/collections/{collection_id}"


@router.get(_SHELF, response_model=ShelfTermsOut, dependencies=_TERMS_GATES)
def get_collection_terms(collection: CollectionById, db: DbSession) -> ShelfTermsOut:
    """The period and renewals a copy on this collection is lent under, for a
    borrower with no category terms and no cell here: its own, or what it falls back to."""
    return _shelf_terms_out(db, None, collection)


@router.put(_SHELF, response_model=ShelfTermsOut, dependencies=_TERMS_GATES)
def put_collection_terms(
    collection: CollectionById, payload: ShelfTermsIn, db: DbSession, _admin: SettingsAdmin
) -> ShelfTermsOut:
    """Give a collection a period and renewals of its own, a whole set,
    outranking every category's (owner, Q192). A loan already out keeps its
    due date and takes the new renewals cap at its next renewal."""
    return _set_shelf_terms(db, None, collection, payload)


@router.delete(_SHELF, status_code=status.HTTP_204_NO_CONTENT, dependencies=_TERMS_GATES)
def delete_collection_terms(collection: CollectionById, db: DbSession, _admin: SettingsAdmin) -> Response:
    """Return a collection to what it falls back to. One with none of its own answers 204 too."""
    circulation.remove_terms(db, None, collection.id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


_CELL: Final = "/circulation/categories/{category_id}/collections/{collection_id}"


@router.get(_CELL, response_model=ShelfTermsOut, dependencies=_TERMS_GATES)
def get_cell_terms(category: CategoryById, collection: CollectionById, db: DbSession) -> ShelfTermsOut:
    """The period and renewals a borrower in this category is lent a copy on
    this collection under: the cell's own, or what it falls back to."""
    return _shelf_terms_out(db, category.id, collection)


@router.put(_CELL, response_model=ShelfTermsOut, dependencies=_TERMS_GATES)
def put_cell_terms(
    category: CategoryById,
    collection: CollectionById,
    payload: ShelfTermsIn,
    db: DbSession,
    _admin: SettingsAdmin,
) -> ShelfTermsOut:
    """Give one category a period and renewals of its own on one collection,
    the first key a loan asks. **409** `category_retired` for a retired category."""
    _refuse_a_retired_or_unknown(db, category.id)
    return _set_shelf_terms(db, category.id, collection, payload)


@router.delete(_CELL, status_code=status.HTTP_204_NO_CONTENT, dependencies=_TERMS_GATES)
def delete_cell_terms(
    category: CategoryById, collection: CollectionById, db: DbSession, _admin: SettingsAdmin
) -> Response:
    """Return a cell to what it falls back to. A cell with none of its own answers 204 too."""
    circulation.remove_terms(db, category.id, collection.id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/circulation/member-category", response_model=MemberCategory, dependencies=_TERMS_GATES)
def get_member_category(db: DbSession) -> MemberCategory:
    """The category members and admins borrow under in library mode; null for the default terms."""
    return MemberCategory(category_id=circulation.member_category(db))


@router.put("/circulation/member-category", response_model=MemberCategory, dependencies=_TERMS_GATES)
@refuses(404)
def put_member_category(payload: MemberCategory, db: DbSession, _admin: SettingsAdmin) -> MemberCategory:
    """Name the category members and admins borrow under in library mode, or
    null to return them to the default terms. A loan already out keeps its due
    date and takes the category's renewals cap at its next renewal.

    **404** for an unknown category, **409** `category_retired` for a retired one.
    While named, the category cannot be retired (`routers/fees.py`).
    """
    if payload.category_id is not None:
        _refuse_a_retired_or_unknown(db, payload.category_id)
    circulation.name_member_category(db, payload.category_id)
    return MemberCategory(category_id=circulation.member_category(db))


def _refuse_a_retired_or_unknown(db: Session, category_id: int) -> None:
    category = db.get(PatronCategory, category_id)
    if category is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")
    if category.retired_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "This category is retired.", "code": CATEGORY_RETIRED},
        )


#: The name a retention period moved is logged under (`staff_log`).
RETENTION_DAYS: Final = "loan_retention_days"


@router.put("/circulation/retention", response_model=CirculationOut)
def put_retention(payload: RetentionIn, db: DbSession, current_user: SettingsAdmin) -> CirculationOut:
    """Keep returned loans for `days`, or for ever when null.

    **A period shorter than the one in force that would delete loans is refused
    with a 409 carrying `code: retention_unconfirmed` and the `count` it would
    delete**, until it is sent again with that count as `confirm_count`:
    `circulation.set_retention`. Setting a period deletes nothing by itself;
    the ticker or `POST /circulation/prune` does. A period moved is kept in
    the staff action log, null for ever (`staff_log.settings_changed`).
    """
    now = _now()
    kept = circulation.retention(db).days
    try:
        circulation.set_retention(db, payload.days, payload.confirm_count, now)
    except circulation.RetentionUnconfirmed as unconfirmed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": str(unconfirmed), "code": RETENTION_UNCONFIRMED, "count": unconfirmed.count},
        ) from unconfirmed
    moved = {RETENTION_DAYS: payload.days}
    staff_log.settings_changed(db, {RETENTION_DAYS: kept}, moved, current_user.id, now, with_values=True)
    db.commit()
    return _circulation_out(db, now, current_user)


@router.get("/circulation/statistics", response_model=CirculationStatisticsOut)
def get_circulation_statistics(
    db: DbSession, current_user: AdminUser, year: Annotated[int | None, Query(ge=1, le=9999)] = None
) -> CirculationStatisticsOut:
    """What deleted loans left behind, by year, by month and by item. Admin only.

    `year` picks the year the months and items are for; absent, the newest
    counted. `analytics.loan_history` says what is counted and what is not.
    """
    found = analytics.loan_history(db, year)
    return CirculationStatisticsOut(
        years=[CirculationYearOut(year=counted, **vars(count)) for counted, count in found.years],
        year=found.year,
        months=[CirculationMonthOut(month=month, **vars(count)) for month, count in found.months],
        items=[
            CirculationItemOut(book_id=book_id, title=title, **vars(count))
            for book_id, title, count in found.items
        ],
    )


@router.post("/circulation/prune", response_model=PruneOut)
def prune_loans(db: DbSession, current_user: AdminUser) -> PruneOut:
    """Delete now the returned loans the retention no longer keeps, as the ticker would.

    Deletes nothing until an admin has applied a period: a mode's default never
    deletes. The one prune left where `ENABLE_OVERDUE_TICKER=false` stops the
    ticker, which carries the scheduled one. **It runs the ticker's patron
    access purge too** (`patron_access.purge`), so a cron deployment calling it
    drops spent codes and lets a name's quiet failure count lapse, as the
    ticker would, **and its search term prune** (`tallies.forget_search_terms`),
    so a search term typed once is gone in two weeks there too. `removed`
    counts loans alone.
    """
    at = _now()
    removed = circulation.prune(db, at)
    patron_access.purge(db, at)
    tallies.forget_search_terms(db, at)
    # The copies past their New shelf's days move on here as on the ticker
    # (ticket 869), so a cron deployment empties one too. Outside the docstring
    # for the reason the print jobs below give.
    ageing.move_aged(db, at)
    # The print jobs past their week (Q129) go here as on the ticker, so a cron
    # deployment keeps no sent job, with its pickup and patron ids, for ever.
    # Outside the docstring, which the committed API schema carries.
    printing.purge(db, at)
    db.commit()
    # The lapsed patrons locked, anonymised and deleted as on the ticker (ticket
    # 875), so a cron deployment with the lifecycle on runs it too. **After the
    # commit and apart**: a failure there is logged and rolled back alone, and
    # never undoes the prunes above.
    if not notifications.run_purge(db, lifecycle.run, at):
        db.rollback()
    # And the print ticker's pass, so batches are released and an outage told
    # there too; without it a batched job waits for ever. Awaited on the loop
    # from this worker thread, as the ticker awaits it; it never raises, so a
    # race with the ticker cannot answer 500 for the prune committed above.
    anyio.from_thread.run(
        notifications.run_print_pass, db, at, print_doors.release_due, print_doors.stranded_count
    )
    return PruneOut(removed=removed)


@router.post("/circulation/closed-days", response_model=ClosedDaysOut, dependencies=_TERMS_GATES)
def move_off_closed_days(payload: ClosedDaysIn, db: DbSession, current_user: AdminUser) -> ClosedDaysOut:
    """Move the loans out that fall due on days the library is closed on
    to the next open day, and answer how many moved.

    **Called by the hours form for the closed days ahead**: only a day closed in
    the hours as stored moves a loan, so a second call moves nothing. An overdue
    loan keeps its date, and so does a loan of a member's private copy, which the
    admin does not see. Admin only, and refused to a station; 404 in a household.
    `circulation.move_off_closed_days` has the rule.
    """
    moved = circulation.move_off_closed_days(db, current_user, payload.days, _now())
    db.commit()
    return ClosedDaysOut(moved=moved)


@router.put("/{loan_id}/return", response_model=ReturnedLoanOut)
@refuses(404)
@station_route
def return_loan(loan_id: RowId, db: DbSession, current_user: CurrentUser) -> ReturnedLoanOut:
    """Recording a return is a shelf action, not an ownership one, so any member
    may do it, for any book they can see.

    **A station may**, for the stocktake's "Return it now" (ticket 866), which
    returns the very loan the walk saw rather than whatever is open on the copy
    when it is pressed. It grants a station nothing the desk return does not:
    that takes any copy it sees by id, and this only a loan over a copy its
    narrowed Shelf shows.

    A copy a patron waits for is put aside for the first in its title's queue
    (`lending.capture`, ticket 843). The answer is the loan's and says
    `held`, so a stocktake walker holding the copy takes it to the hold desk
    rather than back to its shelf. It names nobody: the pickup waits to be
    fetched there."""
    loan = Loans.seen_by(db, current_user.id).with_id(loan_id)
    if loan is None:
        raise HTTPException(status_code=404, detail="Loan not found")

    now = _now()
    # `lending.give_back` through `lending.close`, which owns the naive UTC frame this line got wrong once
    # and refuses a loan that has already come back rather than moving the date
    # it came back on. Its docstring carries both.
    try:
        lending.hold_open(db, loan)
        # Frozen before the return, for `desk_return`'s reason.
        fees.freeze(db, loan, now)
        circulation.suspend(db, loan, now)
        lending.give_back(db, loan, now, _door(db, LoanDoor.BOOK_PAGE), by_user_id=current_user.id)
    except lending.AlreadyClosed as closed:
        raise HTTPException(status_code=400, detail="Loan already returned") from closed
    pickup = lending.capture(db, loan.book, now, library_today=circulation.library_today(db, now))
    db.commit()
    # The same instant the return was stamped with, so `days_out` on the row
    # this answers with counts to the return rather than to a clock read a
    # moment later. One call per request, which `TestOneClockPerRequest` pins.
    out = _loan_with_relations(loan.id, db, current_user, now)
    # `dict`, not `model_dump`: a dump drops `loaned_to_patron_id`, which is
    # excluded from the answer, and `to_patron` would be recomputed as False.
    return ReturnedLoanOut.model_validate({**dict(out), "held": pickup is not None})


@router.put("/{loan_id}/due", response_model=LoanOut)
@refuses(403, 404)
def edit_due_date(
    loan_id: RowId,
    payload: DueDateIn,
    db: DbSession,
    current_user: Annotated[User, Depends(_desk_lender)],
) -> LoanOut:
    """Give an open loan the due date staff typed (ticket 857).

    **Whoever may lend at the desk** (`_desk_lender`; owner, Q384), for a loan
    of a copy they can see: 404 for any other. **A member edits only a loan
    made to them**, as the desk's renewal rules (`_refuse_another_members_loan`;
    owner, Q388): 403. **A day before today is refused** 422
    `due_in_the_past`, and **a date past the hard due date of the borrower's
    terms as they stand** 422 `past_hard_due_date`, read as a renewal reads
    it, while a date on that day is shortened to it (`_typed_due`). A reading
    room loan is refused 422 `reading_room_due`, as at the lend; a loan that
    came back, 409 `not_out`; one claimed returned, 409 `claimed_returned`,
    and one a patron waits for, 409 `wanted`, as a renewal is (Q388). The
    renewal count and the too soon window do not apply. The late days owed
    so far are frozen first, as before a renewal, so a later date forgives
    none of them, and under suspending terms they suspend the patron, as a
    late renewal does. Every edit is kept (`lending.redate`).
    """
    loan = Loans.seen_by(db, current_user.id).with_id(loan_id)
    if loan is None:
        raise HTTPException(status_code=404, detail="Loan not found")
    _refuse_another_members_loan(
        loan, current_user, "A member changes the due date only of a loan made to them."
    )
    if loan.in_building:
        raise _due_refused(READING_ROOM_DUE, "A reading room loan is due at closing and takes no other date.")
    now = _now()
    shelf = loan.book.collection_id
    terms = circulation.borrower_terms(
        db, loan.loaned_to_patron_id, loan.loaned_to_user_id, collection_id=shelf
    )
    current = terms or circulation.fallback_terms(db, shelf)
    try:
        # Held and read afresh before the cap is read off its due date, as
        # every write that may freeze is: a renewal landing meanwhile would
        # otherwise leave the cap computed from the date it replaced.
        lending.hold_open(db, loan)
        due = _typed_due(payload.due_at, loan.due_at, current, db, now)
        fees.freeze(db, loan, now)
        # Suspended for the late days so far under suspending terms, as a renewal is (owner, Q411).
        circulation.suspend(db, loan, now)
        wanted = lending.wanted(db, loan.book, now, library_today=circulation.library_today(db, now))
        lending.redate(db, loan, due, now, current_user.id, wanted=wanted)
    except lending.AlreadyClosed as closed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "This loan is closed already.", "code": NOT_OUT},
        ) from closed
    except lending.RenewalRefused as refused:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail={"message": str(refused), "code": refused.code}
        ) from refused
    db.commit()
    return _loan_with_relations(loan.id, db, current_user, now)


@router.get("/{loan_id}/replacement", response_model=ReplacementOut)
@refuses(403, 404)
@station_route
def lost_charge(loan_id: RowId, db: DbSession, current_user: CurrentUser) -> ReplacementOut:
    """What declaring this loan lost would charge with no amount typed: the
    replacement, where its figure comes from, and the processing fee beside it
    (ticket 844). Read by whoever may declare it (`_refuse_a_declare_by`);
    nothing is written."""
    loan = Loans.seen_by(db, current_user.id).with_id(loan_id)
    if loan is None:
        raise HTTPException(status_code=404, detail="Loan not found")
    _refuse_a_declare_by(loan, current_user, db)
    replacement = fees.replacement_for(db, loan)
    return ReplacementOut(
        amount_minor=None if replacement is None else replacement.amount_minor,
        source=None if replacement is None else replacement.source,
        processing_minor=fees.processing_for(db, loan),
    )


@router.post("/{loan_id}/lost", response_model=LoanOut)
@refuses(403, 404)
@station_route
def declare_lost(
    loan_id: RowId,
    db: DbSession,
    current_user: CurrentUser,
    payload: Annotated[DeclareLostIn | None, Body()] = None,
) -> LoanOut:
    """Declare an open loan lost: the loan closes as lost and its copy leaves the shelf.

    **One transaction, through `circulation.declare_lost`**, the declare the
    ticker's automatic one shares, under `lending.hold_open`: a return racing
    the declare runs second and finds the loan closed, and the declare racing a
    return answers 409 `not_out`. The overdue fee is frozen at the declare
    first and kept (owner, Q185); nothing accrues after it, since the loan is
    closed. The copy becomes `lost` until a desk return or the book page finds it.

    **A patron's loan is charged its replacement** and the processing fee
    beside it (`fees.charge_loss`, owner Q183 and Q184): the computed amount,
    or the one an admin typed or cleared in the body (`DeclareLostIn`). 409
    `fees_not_in_force` for a typed amount that nobody can owe.
    An admin's, and any joined station's whoever enrolled it (owner, Q187 and
    Q233); in a household, also the member's who lent it (owner, Q191).
    `_refuse_a_declare_by` says so.

    **The copy moves by `lending.lose`**, conditional on the ownership read, so
    an ownership edit committing between the read and the write answers the
    same 409 rather than being overwritten.
    """
    loan = Loans.seen_by(db, current_user.id).with_id(loan_id)
    if loan is None:
        raise HTTPException(status_code=404, detail="Loan not found")
    _refuse_a_declare_by(loan, current_user, db)
    typed = _typed_replacement(payload, current_user, db)
    now = _now()
    _declare(db, loan, now, current_user, typed)
    db.commit()
    return _loan_with_relations(loan.id, db, current_user, now)


def _declare(db: Session, loan: Loan, now: datetime, user: User, typed: circulation.Typed | None) -> None:
    """`circulation.declare_lost`, its refusals as the 409s both declare doors answer."""
    try:
        circulation.declare_lost(db, loan, now, user.id, typed)
    except (lending.AlreadyClosed, lending.OwnershipMoved) as closed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "This loan is closed already, or its copy changed.", "code": NOT_OUT},
        ) from closed
    except fees.Conflict as refused:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail={"message": str(refused), "code": refused.code}
        ) from refused


def _typed_replacement(payload: DeclareLostIn | None, user: User, db: Session) -> circulation.Typed | None:
    """The replacement the body chose, or None where it chose nothing and the
    computed amount stands. **Only an admin in their own session chooses**:
    a typed or cleared amount is a judgement against a person, as a hand
    charge is, so a station and a household's lender are 403 (owner, Q187
    gives a station the declare, and 831 kept judgements off stations)."""
    if payload is None or "amount_minor" not in payload.model_fields_set:
        return None
    if not user.is_admin or joined_station(db) is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Only an admin in their own session sets the amount"
        )
    amount = payload.amount_minor
    return circulation.Typed(None if amount is None else fees.Replacement(amount, ReplacementSource.TYPED))


def _refuse_a_declare_by(loan: Loan, user: User, db: Session) -> None:
    """403 unless `user` may declare this loan lost: an admin, any joined
    station whatever its member's role (owner, Q233: in a library nearly every
    desk is a member's station), or in a household the member who lent it. A
    member in their own browser in library mode stays refused."""
    if user.is_admin or joined_station(db) is not None or _lent_it_in_a_household(loan, user, db):
        return
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only an admin can declare a loan lost")


def _lent_it_in_a_household(loan: Loan, user: User, db: Session) -> bool:
    """Whether `user` lent this loan, in household mode (owner, Q191)."""
    return not settings_store.library_mode(db) and loan.loaned_by_user_id == user.id


def _refuse_a_member_s_own_desk_declare(user: User, db: Session) -> None:
    """403 before a desk declare reads the scan, for a member in their own
    session in library mode, whom `_refuse_a_declare_by` refuses whatever the
    copy. Read first, the scan would answer 404 or 409 by the copy's state and
    hold its row before the refusal."""
    if settings_store.library_mode(db) and not user.is_admin and joined_station(db) is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Only an admin can declare a loan lost"
        )


#: The `detail.code` of a claim's 409s beside `NOT_OUT` (ticket 844).
CLAIMED: Final = "claimed"
NOT_CLAIMED: Final = "not_claimed"

#: Claims returned is an admin's judgement and a library's (owner, Q189 and
#: Q191): a household has no claim, and a station none (Q243: a staff session
#: only), so the routes are unmarked for stations and 404 in a household.
_CLAIM_GATES: Final = [Depends(library_mode_only)]


@router.post("/{loan_id}/claim", response_model=LoanOut, dependencies=_CLAIM_GATES)
@refuses(404)
def claim_returned(loan_id: RowId, db: DbSession, current_user: AdminUser) -> LoanOut:
    """Record that the borrower says this open loan came back, which nobody found.

    **The loan stays open** (owner, Q189): it leaves the overdue list, the
    digest and the patron's mail, and its late days stop at the claim, but it
    still counts toward the borrower's open loans. A return ends it, counted to
    the claim date; so do a declare lost and withdrawing the claim.

    409 `not_out` for a loan that came back, `claimed` for one already claimed.
    Under `lending.hold_open`, so a return racing the claim runs first or second
    and never beside it.
    """
    loan = _claimable(loan_id, db, current_user)
    now = _now()
    try:
        lending.claim(db, loan, now, current_user.id)
    except lending.ClaimRefused as refused:
        raise _claim_conflict("This loan is claimed returned already.", CLAIMED) from refused
    db.commit()
    return _loan_with_relations(loan.id, db, current_user, now)


@router.delete("/{loan_id}/claim", response_model=LoanOut, dependencies=_CLAIM_GATES)
@refuses(404)
def withdraw_claim(loan_id: RowId, db: DbSession, current_user: AdminUser) -> LoanOut:
    """Take back a claim on an open loan: the chase and the late days resume
    from the due date, as though it was never made (owner, Q189).

    409 `not_out` for a loan that came back, whose claim is now its record, and
    `not_claimed` for one with no claim.
    """
    loan = _claimable(loan_id, db, current_user)
    now = _now()
    try:
        lending.withdraw_claim(db, loan, now)
    except lending.ClaimRefused as refused:
        raise _claim_conflict("This loan carries no claim.", NOT_CLAIMED) from refused
    db.commit()
    return _loan_with_relations(loan.id, db, current_user, now)


def _claimable(loan_id: int, db: Session, admin: User) -> Loan:
    """The loan `admin` may see, held open until the commit: 404 for none, 409
    `not_out` for one that came back."""
    loan = Loans.seen_by(db, admin.id).with_id(loan_id)
    if loan is None:
        raise HTTPException(status_code=404, detail="Loan not found")
    try:
        lending.hold_open(db, loan)
    except lending.AlreadyClosed as closed:
        raise _claim_conflict("This loan is closed already.", NOT_OUT) from closed
    return loan


def _claim_conflict(message: str, code: str) -> HTTPException:
    """A claim's 409, its code beside its message."""
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"message": message, "code": code})


# ── Holds: a patron waiting for a title whose copies are all out ──────────────
#
# Ticket 843. The desk's doors: place for a patron, read a title's queue,
# cancel. The patron's own door is 825's request door (phase 27). Under a
# prefix of their own and gated there, as `routers/patrons.desk` is, so the
# admin gate on `/api/patrons` stays whole: a member places a hold for the
# patron in front of them, and that router is the admin's register.

holds = APIRouter(
    prefix="/api/holds",
    tags=["holds"],
    dependencies=[Depends(get_current_user), Depends(library_mode_only)],
)


def _refused(refusal: lending.HoldRefused) -> HTTPException:
    """The 409 a `HoldRefused` answers with, its code beside its message."""
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={"message": refusal.message, "code": refusal.code},
    )


def _dates_refused(refusal: lending.HoldRefused) -> Exception:
    """`_refused`, but a pause past the cap (owner, Q270) a 422 validation entry on
    `suspended_until`, as the patron's door answers it: the schema types a 422
    `detail` as an array (`routers.fees._refused`), so not a dict."""
    if refusal.code != lending.PAUSE_TOO_LONG:
        return _refused(refusal)
    return RequestValidationError(
        [{"type": refusal.code, "loc": ("body", "suspended_until"), "msg": refusal.message}]
    )


@holds.post("", response_model=HoldPlacedOut, status_code=status.HTTP_201_CREATED)
@refuses(403, 404)
@station_route
def place_hold(payload: HoldCreate, db: DbSession, current_user: CurrentUser) -> HoldPlacedOut:
    """Put a patron in the queue for the title of `book_id`, or put a copy that is in aside for them.

    **A member's, an admin's and a station's** (design, section 4). Patrons
    only (owner, Q198). The copy resolves through the caller's Shelf, so an
    unseen one is 404 and its title is the one the hold names. 409 with
    `lending.HoldRefused`'s code for a title no copy of which may be lent,
    a patron who has it out or put aside or already waits, and a patron at
    `max_open_requests`, which an admin passes with `override_limit`,
    leaving their id on the hold. 409 `patron_blocked` for a patron a stored
    block holds (`_refuse_a_blocked_place`, Q408), which nothing passes.
    """
    book = Shelf.seen_by(db, current_user.id).where(Book.id == payload.book_id).first()
    if book is None:
        raise HTTPException(status_code=404, detail="Book not found")
    if db.get(Patron, payload.patron_id) is None:
        raise HTTPException(status_code=404, detail="Patron not found")
    if payload.override_limit and not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Only an admin places a hold past the limit.")
    now = _now()
    _refuse_a_blocked_place(payload.patron_id, db, now)
    placed = _placed(db, book.instance_id, _placing(payload, db, current_user), now)
    db.commit()
    if isinstance(placed, Pickup):
        reading_room = lending.is_reading_room(placed.book)
        return HoldPlacedOut(outcome="pickup", pickup_id=placed.id, in_building=reading_room)
    hold = HoldOut.model_validate(placed)
    hold.position = lending.positions(db, [placed.id], now).get(placed.id)
    return HoldPlacedOut(outcome="hold", hold=hold)


def _placing(payload: HoldCreate, db: Session, current_user: User) -> lending.Placing:
    """Who the desk places a hold for, under the patron's request limit as it stands now."""
    return lending.Placing(
        patron_id=payload.patron_id,
        source=HoldSource.DESK,
        pickup_source=PickupSource.DESK,
        placed_by_user_id=current_user.id,
        not_wanted_after=payload.not_wanted_after,
        limit=circulation.request_limit(db, payload.patron_id),
        override_by=current_user.id if payload.override_limit else None,
    )


def _placed(db: Session, instance_id: int, placing: lending.Placing, now: datetime) -> Hold | Pickup:
    """`lending.place_hold`, its refusals as 409s.

    **An `IntegrityError` is a place lost to a race**: a second waiting hold
    for the patron at `uq_holds_one_waiting_per_patron_title`, a copy put
    aside meanwhile for anybody at `uq_pickups_one_live_per_book`, or a title
    a merge swept at the hold's foreign key. Rolled back and answered
    `lost_race` rather than `already_waiting`, which would tell the desk the
    patron waits where they may hold nothing; asking again reads whichever
    won.
    """
    try:
        return lending.place_hold(db, instance_id, placing, now)
    except lending.HoldRefused as refusal:
        db.rollback()
        _count_a_limit_hit(db, refusal, placing, now)
        raise _refused(refusal) from refusal
    except IntegrityError as lost:
        db.rollback()
        raise _refused(
            lending.HoldRefused(lending.LOST_RACE, "Another request changed this title meanwhile. Ask again.")
        ) from lost


def _count_a_limit_hit(
    db: Session, refusal: lending.HoldRefused, placing: lending.Placing, now: datetime
) -> None:
    """Keep the count of a place refused at the patron's request limit, and nothing else it wrote. Commits.

    The caller rolled back; the route raises next, and its session would
    otherwise throw the count away (design REQ8).
    """
    if refusal.code != lending.REQUEST_LIMIT:
        return
    lending.count_limit_hit(db, placing.source, now)
    db.commit()


@holds.get("", response_model=list[HoldQueueEntryOut])
@refuses(404)
@station_route
def list_queue(
    book_id: Annotated[int, Query(ge=1, le=MAX_ROW_ID)], db: DbSession, current_user: CurrentUser
) -> list[HoldQueueEntryOut]:
    """The queue for the title of `book_id`, first in line first.

    **Names by Q107**: a member reads the surname, the given names and the
    card's last four, an admin the full card too, and a station the last four
    whoever it is enrolled for (`_reads_whole_cards`). The copy resolves through
    the caller's Shelf, so an unseen one is 404. A hold past its date is left
    out before anything stores it.
    """
    book = Shelf.seen_by(db, current_user.id).where(Book.id == book_id).first()
    if book is None:
        raise HTTPException(status_code=404, detail="Book not found")
    waiting = lending.queue(db, book.instance_id, _now())
    named = _patrons_named(db, {hold.patron_id for hold in waiting})
    whole = _reads_whole_cards(db, current_user)
    return [_queue_entry(hold, place, named[hold.patron_id], whole) for place, hold in enumerate(waiting, 1)]


def _patrons_named(db: Session, patron_ids: set[int]) -> dict[int, Patron]:
    """These patrons by id: one statement however many."""
    return {row.id: row for row in db.scalars(select(Patron).where(Patron.id.in_(patron_ids)))}


def _queue_entry(hold: Hold, position: int, patron: Patron, whole_card: bool) -> HoldQueueEntryOut:
    """One place in the queue, the card whole where `whole_card` and its tail otherwise."""
    return HoldQueueEntryOut(
        id=hold.id,
        position=position,
        source=hold.source,
        placed_at=hold.placed_at,
        not_wanted_after=hold.not_wanted_after,
        suspended_until=hold.suspended_until,
        surname=patron.surname,
        given_names=patron.given_names,
        card_last_four=patron.card_number[-patrons.CARD_TAIL :],
        card_number=patron.card_number if whole_card else None,
    )


@holds.post("/{hold_id}/cancel", response_model=HoldOut)
@refuses(404)
@station_route
def cancel_hold(hold_id: RowId, db: DbSession, current_user: CurrentUser) -> HoldOut:
    """End a waiting hold at the desk: 409 `not_waiting` where it was filled, cancelled or expired.

    **Any member's, as any loan's return is**: the desk serves the patron in
    front of it. Stamps who closed it.
    """
    hold = db.get(Hold, hold_id)
    if hold is None:
        raise HTTPException(status_code=404, detail="Hold not found")
    try:
        lending.cancel_hold(db, hold, _now(), current_user.id)
    except lending.HoldRefused as refusal:
        db.rollback()
        raise _refused(refusal) from refusal
    db.commit()
    return HoldOut.model_validate(hold)


@holds.put("/{hold_id}/dates", response_model=HoldOut)
@refuses(403, 404)
def set_hold_dates(
    hold_id: RowId, payload: PatronHoldDates, db: DbSession, current_user: AdminUser
) -> HoldOut:
    """Set a waiting hold's pause and not wanted after day for its patron, both as sent; the place is kept.

    **An admin's only** (design, section 4; owner, Q202 and Q204), never a
    member's or a station's: the patron's own door is `PUT
    /api/patron/holds/{hold_id}`. The same rule as there, `lending.set_hold_dates`,
    so the same refusals: 409 `date_past`, `pause_after_end` or `not_waiting`,
    and 422 `pause_too_long` past the cap (owner, Q270), each code beside its
    message. Answers the hold with its place in line.
    """
    hold = db.get(Hold, hold_id)
    if hold is None:
        raise HTTPException(status_code=404, detail="Hold not found")
    now = _now()
    try:
        lending.set_hold_dates(
            db, hold, now, suspended_until=payload.suspended_until, not_wanted_after=payload.not_wanted_after
        )
    except lending.HoldRefused as refusal:
        db.rollback()
        raise _dates_refused(refusal) from refusal
    db.commit()
    out = HoldOut.model_validate(hold)
    out.position = lending.positions(db, [hold.id], now).get(hold.id)
    return out


@holds.post("/{hold_id}/fill", response_model=HeldForOut)
@refuses(404)
@station_route
def fill_hold(hold_id: RowId, db: DbSession, current_user: CurrentUser) -> HeldForOut:
    """Put a copy that is in aside for this hold's title's queue: the To fill list's Fill.

    **For a copy that came in by no return** (design, section 2): a new copy,
    a restore, an edit (`lending.fillable_holds`). The first in line capture
    may take is filled, on the lowest copy in. 409 `not_waiting` where the
    hold no longer waits, so a second Fill files nothing, and `nothing_in`
    where no copy is in for the queue. Any member's and a station's, as the
    desk's cancel is; the answer names the patron by the slip's form.
    """
    hold = db.get(Hold, hold_id)
    if hold is None:
        raise HTTPException(status_code=404, detail="Hold not found")
    now = _now()
    try:
        pickup = lending.fill(db, hold, now, library_today=circulation.library_today(db, now))
    except lending.HoldRefused as refusal:
        db.rollback()
        raise _refused(refusal) from refusal
    db.commit()
    return _held_for_out(pickup, db)


@holds.get("/fillable", response_model=list[FillableHoldOut])
@refuses(404)
@station_route
def list_fillable(db: DbSession, current_user: CurrentUser) -> list[FillableHoldOut]:
    """The To fill list: each title with a copy in and a patron waiting, first placed first.

    **For a copy that came in by no return** (`lending.fillable_holds`), so
    the desk puts it aside by Fill. Names by Q107 as the queue does. The
    copies are ones the public may see, so no member reads a title here that
    their own Shelf would hide. At most `lending.INBOX_MAX` titles.
    """
    now = _now()
    fillable = lending.fillable_holds(db, now, library_today=circulation.library_today(db, now))
    named = _patrons_named(db, {row.hold.patron_id for row in fillable})
    shelves = _collection_names(db, {row.copy.collection_id for row in fillable})
    whole = _reads_whole_cards(db, current_user)
    return [_fillable_entry(row, named[row.hold.patron_id], shelves, whole) for row in fillable]


def _collection_names(db: Session, collection_ids: set[int | None]) -> dict[int, str]:
    """These collections' names by id: one statement however many."""
    rows = db.execute(select(Collection.id, Collection.name).where(Collection.id.in_(collection_ids)))
    return {row.id: row.name for row in rows}


def _fillable_entry(
    row: lending.Fillable, patron: Patron, shelves: Mapping[int, str], whole_card: bool
) -> FillableHoldOut:
    """One title to fill, the card whole where `whole_card` and its tail otherwise."""
    copy = row.copy
    return FillableHoldOut(
        hold_id=row.hold.id,
        placed_at=row.hold.placed_at,
        book_id=copy.id,
        title=copy.title,
        author=copy.author,
        accession=copy.accession,
        location=copy.location,
        collection=None if copy.collection_id is None else shelves.get(copy.collection_id),
        surname=patron.surname,
        given_names=patron.given_names,
        card_last_four=patron.card_number[-patrons.CARD_TAIL :],
        card_number=patron.card_number if whole_card else None,
        # No statement: `fillable_holds` read each copy's shelf through `home_first`.
        in_building=lending.is_reading_room(copy),
    )


# ── The fetch inbox: from the shelf to the counter, and back ─────────────────
#
# Ticket 825, devices design 2 phase 4. Every member's in library mode and a
# station's (owner, Q109); a household has no inbox, and is answered 404.
# The rows read through the caller's Shelf; a pickup on a copy it cannot see
# is 404 at every verb.

pickups = APIRouter(
    prefix="/api/pickups",
    tags=["pickups"],
    dependencies=[Depends(get_current_user), Depends(library_mode_only)],
)


def _pickup_refused(refusal: lending.PickupRefused) -> HTTPException:
    """The 409 a `PickupRefused` answers with, its code beside its message."""
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={"message": refusal.message, "code": refusal.code},
    )


@pickups.get("", response_model=list[PickupInboxEntryOut])
@refuses(404)
@station_route
def list_pickups(
    db: DbSession,
    current_user: CurrentUser,
    tab: InboxTab = InboxTab.TO_FETCH,
    sort: InboxSort | None = None,
) -> list[PickupInboxEntryOut]:
    """One fetch inbox list, at most `lending.INBOX_MAX` rows.

    **The walk by default on To fetch and To put back, and the surname on the
    counter**, the order the copies stand in there; `sort` overrides it.
    Names by Q107: a member reads the card's last four, an admin the whole card,
    and a station the last four whoever it is enrolled for.
    """
    order = sort or (InboxSort.SURNAME if tab is InboxTab.ON_THE_COUNTER else InboxSort.SHELF)
    rows = lending.inbox(Shelf.seen_by(db, current_user.id), tab, order, _now())
    whole = _reads_whole_cards(db, current_user)
    return [_inbox_entry(row, whole) for row in rows]


def _reads_whole_cards(db: Session, viewer: User) -> bool:
    """Whether the inbox shows a whole card: an admin's own session, never a station.

    **A station is a shared screen at the counter**, so it reads the last four
    even when enrolled for an admin, as a receipt read at a counter names no
    card (`routers.fees._at_a_counter`). Keyed on the Session's station mark,
    as the Shelf reads it, not on the viewer: without it a patron at the
    counter reads another's whole card, the number that lends at the desk.
    """
    return viewer.is_admin and joined_station(db) is None


def _inbox_entry(row: lending.InboxRow, whole_card: bool) -> PickupInboxEntryOut:
    """One row, the card whole where `whole_card` and its tail otherwise."""
    pickup, patron = row.pickup, row.patron
    card = None if patron is None else patron.card_number
    return PickupInboxEntryOut(
        id=pickup.id,
        state=pickup.state,
        source=pickup.source,
        book_id=row.book_id,
        title=row.title,
        author=row.author,
        accession=row.accession,
        location=row.location,
        collection=row.collection,
        requested_at=pickup.requested_at,
        ready_at=pickup.ready_at,
        expires_at=pickup.expires_at,
        surname=None if patron is None else patron.surname,
        given_names=None if patron is None else patron.given_names,
        card_last_four=None if card is None else card[-patrons.CARD_TAIL :],
        card_number=card if whole_card else None,
        name=pickup.loaned_to_name,
        username=row.username,
    )


@pickups.get("/counts", response_model=PickupInboxCountsOut)
@refuses(404)
@station_route
def count_pickups(db: DbSession, current_user: CurrentUser) -> PickupInboxCountsOut:
    """How many wait on each list: the Desk entry's number and the tabs'.

    To fill counts the titles `list_fillable` lists, read with no viewer as it is.
    """
    now = _now()
    counts = lending.inbox_counts(Shelf.seen_by(db, current_user.id), now)
    to_fill = lending.count_fillable(db, now, library_today=circulation.library_today(db, now))
    return PickupInboxCountsOut(**{tab.value: count for tab, count in counts.items()}, to_fill=to_fill)


def _seen_pickup(db: Session, pickup_id: int, viewer: User) -> Pickup:
    """The pickup, where the viewer sees its copy; else 404, as for no pickup at all."""
    pickup = db.get(Pickup, pickup_id)
    if pickup is None or Shelf.seen_by(db, viewer.id).where(Book.id == pickup.book_id).first() is None:
        raise HTTPException(status_code=404, detail="Pickup not found")
    return pickup


def _committed(db: Session, step: Callable[[], Pickup | None]) -> Pickup | None:
    """Run one inbox verb and commit, answering the pickup it filed; its refusal as a 409 after a rollback."""
    try:
        filed = step()
    except lending.PickupRefused as refusal:
        db.rollback()
        raise _pickup_refused(refusal) from refusal
    db.commit()
    return filed


def _stepped(db: Session, step: Callable[[], Pickup | None], pickup: Pickup) -> PickupOut:
    """Run one inbox verb and commit; `passed_on_to_book_id` names the copy a pickup it filed is on."""
    passed = _committed(db, step)
    out = PickupOut.model_validate(pickup)
    out.passed_on_to_book_id = None if passed is None else passed.book_id
    return out


@pickups.post("/{pickup_id}/fetch", response_model=PickupOut)
@refuses(404)
@station_route
def fetch_pickup(pickup_id: RowId, db: DbSession, current_user: CurrentUser) -> PickupOut:
    """Say a member is walking to the shelf for it (Q101). 409 `not_to_fetch` where somebody already is."""
    pickup = _seen_pickup(db, pickup_id, current_user)
    return _stepped(db, lambda: lending.fetch(db, pickup), pickup)


@pickups.post("/{pickup_id}/ready", response_model=PickupOut)
@refuses(404)
@station_route
def ready_pickup(pickup_id: RowId, db: DbSession, current_user: CurrentUser) -> PickupOut:
    """Put the copy on the counter until its date, fixed now from its borrower's terms (Q103).

    From to fetch or being fetched; 409 `not_to_fetch` otherwise.
    """
    pickup = _seen_pickup(db, pickup_id, current_user)
    now = _now()
    until = circulation.ready_until(db, now, circulation.hold_days(db, pickup))
    return _stepped(db, lambda: lending.make_ready(db, pickup, now, until), pickup)


@pickups.post("/{pickup_id}/not-found", response_model=PickupOut)
@refuses(404)
@station_route
def pickup_not_found(pickup_id: RowId, db: DbSession, current_user: CurrentUser) -> PickupOut:
    """Close it as not found on the shelf, and pass it to the next copy in (Q102).

    `passed_on_to_book_id` names that copy, null where none is in; then a
    hold it filled waits again. 409 `not_to_fetch` where it is no longer to fetch.
    """
    pickup = _seen_pickup(db, pickup_id, current_user)
    return _stepped(db, lambda: circulation.not_found(db, pickup, _now(), current_user.id), pickup)


@pickups.post("/{pickup_id}/cancel", response_model=PickupOut)
@refuses(404)
@station_route
def cancel_pickup(pickup_id: RowId, db: DbSession, current_user: CurrentUser) -> PickupOut:
    """Cancel a live pickup at the desk; a copy on the counter goes to To put back. 409 `not_live`."""
    pickup = _seen_pickup(db, pickup_id, current_user)
    return _stepped(db, lambda: lending.cancel_pickup(db, pickup, _now(), current_user.id), pickup)


@pickups.post("/{pickup_id}/put-back", response_model=PickupOut)
@refuses(404)
@station_route
def put_back_pickup(pickup_id: RowId, db: DbSession, current_user: CurrentUser) -> PickupOut:
    """Say a copy that lapsed or was cancelled on the counter is back on its shelf (Q104).

    **Or kept in hand for the next reader**: where a patron waits for its
    title, the copy is put aside for them instead (`circulation.put_back`),
    and `held_for` names them in the slip's form, no card digit (Q113).
    409 `nothing_to_put_back` where there is no such task, or the copy is out again.
    """
    pickup = _seen_pickup(db, pickup_id, current_user)
    held = _committed(db, lambda: circulation.put_back(db, pickup, _now()))
    out = PickupOut.model_validate(pickup)
    out.held_for = None if held is None else _held_for_out(held, db)
    return out
