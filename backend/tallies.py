"""The library statistics' event counts: the only writer of the tally tables.

**Counted at the event, in its transaction** (owner, Q212 A), so the current
month is whole on the day and a count outlives the loan, the fee or the patron
it came from. `circulation_months` stays the per copy history, written at
deletion; these rows carry no copy at all.

**The dimensions are the ones in force at the event** (owner, Q213 A): a loan
counts under its copy's collection and format and its patron's category as
they stood then, so a return filed for a past year never changes after it was
filed, and a deleted collection keeps its history under its stored name.

**Three grains, and the finest only where it names nobody** (owner, Q214 B):

| table | key | dimensions |
|---|---|---|
| `tally_months` | year, month | every field of `Dims`, below |
| `tally_days` | day | restricted alone: otherwise a library wide total |
| `tally_hours` | year, month, weekday, hour | restricted alone, and only the measures in `HOURLY` |

**A private Book counts nowhere** (design section 2): `count` refuses it by
the event's own Book row, so a later change of the flag leaves past counts,
which name nothing, where they are. Money is the exception (`count_money`).

**A copy on a restricted shelf counts under `restricted`**, a key of all
three tables, stamped at the event from the copy's collection (Q213 A). A
restricted copy counts for an admin alone (A1, `analytics._for_the_reader`),
and members see the circulation and collection tabs (Q218 B), so a member's
figure reads the rows where it is false; a month row also names its
collection, for a shelf restricted after the event. Without the key the
restricted copies would be summed into the day and hour rows past separating,
and the rows are kept for ever.

**Summed by the database, in one statement per table**, the `circulation_months`
pattern (`lending._ADD_TO_A_MONTH`): two desks counting into one month never
lose a count, because the second writer waits on the row and adds to it.
Replacing a statement with a read and an assignment brings the lost update
back.

**Kept for ever** (owner, Q228 A): the rows are anonymous and small.

**`borrower_years` is the one table keyed by a patron** (owner, Q215 B): one
row per patron per year they borrowed in, no copy and no date, written at the
issue (`count_borrower`) and deleted with the patron (`forget_borrowers`).
"""

import hashlib
import hmac
import logging
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from enum import StrEnum
from typing import Final

from sqlalchemy import Boolean, Date, and_, bindparam, delete, or_, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

import logs
import settings_store
from config import secret_key
from enums import (
    BookCondition,
    BorrowerKind,
    CollectionAccess,
    LoanDoor,
    OwnershipStatus,
    SettingKey,
    WithdrawalReason,
)
from models import (
    SEARCH_TERM_MAX,
    TALLY_CODE_MAX,
    Book,
    BorrowerYear,
    Loan,
    SearchTerm,
    TallyDay,
    TallyHour,
    TallyMonth,
)
from schemas.library import OpeningHours, zone_named

logger = logging.getLogger(__name__)


class Measure(StrEnum):
    """What a tally counts. Each member names the writer that counts it."""

    #: A loan issued: `routers.loans._lend`.
    ISSUED = "issued"
    #: A renewal granted: `routers.loans.desk_renew`.
    RENEWED = "renewed"
    #: A renewal refused, the `code` its `lending.RenewalRefused` carries as the detail.
    RENEW_REFUSED = "renew_refused"
    #: A reading room loan issued (`models.Loan.in_building`), counted beside
    #: its `ISSUED` by `lending.issue`: the loan is marked at the event, and the
    #: collection a month row keeps may become a reading room or stop being one.
    READING_ROOM_ISSUED = "reading_room_issued"
    #: A copy read in the building and recorded at the desk without a loan:
    #: `routers.loans.desk_use`, Koha's local use (INH2).
    USED_HERE = "used_here"
    #: A loan back: `lending.give_back`.
    RETURNED = "returned"
    #: A loan back after its due date.
    RETURNED_LATE = "returned_late"
    #: The whole days a returned loan was out, summed: over `RETURNED`, the mean.
    LOAN_DAYS = "loan_days"
    #: A member asked to borrow an approval copy: `routers.loans._file_request`.
    REQUEST_FILED = "request_filed"
    #: An admin approved a request; its loan counts `ISSUED` at the approval door.
    REQUEST_APPROVED = "request_approved"
    #: An admin declined a request.
    REQUEST_DECLINED = "request_declined"
    #: The member who asked withdrew it.
    REQUEST_CANCELLED = "request_cancelled"
    #: The whole minutes from filing to an admin's decision, summed over both
    #: decisions: over `REQUEST_APPROVED` and `REQUEST_DECLINED`, the mean wait.
    DECISION_MINUTES = "decision_minutes"
    #: A fee charged, its `FeeKind` as the detail and its amount: `fees`.
    CHARGED = "charged"
    #: A receipt taken, its `PaymentMethod` as the detail and its total.
    PAID = "paid"
    #: A receipt voided: its total is owed again, so `PAID` less this is kept.
    VOIDED = "voided"
    #: Part or all of a fee forgiven.
    WAIVED = "waived"
    #: What was left of a fee settled at the patron's erasure.
    WRITTEN_OFF = "written_off"
    #: A patron registered: `patrons.enrol`.
    ENROLLED = "enrolled"
    #: A patron erased: `patrons.erase`.
    ERASED = "erased"
    #: A registration's expiry moved later by an edit: `patrons.count_renewal`, from
    #: `update_patron`. A correction moving the date later counts too.
    RENEWED_CARD = "renewed_card"
    #: A patron opened their own account from an invite: `patron_access.redeem`.
    ACCOUNT_CREATED = "account_created"
    #: A copy came to be held: `count_holding`, `count_restored`. The detail is its
    #: `Acquisition`, else its record's origin; `RESTORED_CODE` for a copy back.
    ADDED = "added"
    #: A copy taken out of stock, its `WithdrawalReason` as the detail:
    #: `count_holding`; a held copy trashed counts here as `other` (`count_trashed`).
    WITHDRAWN = "withdrawn"
    #: A copy marked damaged.
    DAMAGED = "damaged"
    #: A copy gone lost, its `Loss` as the detail: `lending.lose`, by `count_lost`.
    LOST = "lost"
    #: A lost copy back on the shelf: `lending.find`.
    FOUND = "found"
    #: A borrower said an open loan came back: `lending.claim`.
    CLAIMED = "claimed"
    #: A claimed loan came back after all: `lending.give_back`.
    CLAIM_RETURNED = "claim_returned"
    #: A claimed loan declared lost: `lending.lose`.
    CLAIM_LOST = "claim_lost"
    #: A claim taken back: `lending.withdraw_claim`.
    CLAIM_WITHDRAWN = "claim_withdrawn"
    #: A notice delivered, an overdue one or a patron notice of ticket 845, its
    #: `OverdueSender` as the detail: `notifications`.
    NOTICE_SENT = "notice_sent"
    #: A notice that failed.
    NOTICE_FAILED = "notice_failed"
    #: A copy put aside for a borrower, its `PickupSource` as the detail:
    #: `lending.file_pickup`, `put_aside_for_patron`, `place_hold` and a hold
    #: filled. A pickup passed on to another copy is the same request, and
    #: is not counted again.
    PICKUP_FILED = "pickup_filed"
    #: A pickup put on the counter: `lending.make_ready`.
    PICKUP_READY = "pickup_ready"
    #: The whole minutes from filing to the counter, summed: over
    #: `PICKUP_READY`, the mean fetch time.
    FETCH_MINUTES = "fetch_minutes"
    #: A pickup its borrower took: `lending.collect`.
    PICKUP_COLLECTED = "pickup_collected"
    #: A pickup taken from the counter, beside `COLLECT_MINUTES`: a copy put
    #: aside may be lent before it reached the counter, which has no wait there.
    COLLECTED_FROM_COUNTER = "collected_from_counter"
    #: The whole minutes a collected pickup stood on the counter, summed: over
    #: `COLLECTED_FROM_COUNTER`, the mean.
    COLLECT_MINUTES = "collect_minutes"
    #: A live pickup cancelled, by the desk or by its patron.
    PICKUP_CANCELLED = "pickup_cancelled"
    #: A ready pickup past its date: `lending.store_lapses`, counted in the
    #: month a write first stores it, never back at its `expires_at` (Q248).
    PICKUP_LAPSED = "pickup_lapsed"
    #: A fetcher did not find the copy: `lending.not_found`. A pickup passed
    #: on counts here and its successor's outcome again, so REQ3's outcomes
    #: are pickups closed and need not sum to REQ2's filings.
    PICKUP_NOT_FOUND = "pickup_not_found"
    #: A patron joined a title's queue, its `HoldSource` as the detail:
    #: `lending.place_hold`. No copy: a hold binds only public copies off the
    #: restricted shelves (`lending.holdable_copies`), so it counts open.
    HOLD_PLACED = "hold_placed"
    #: A hold filled, by a copy put aside for it or by a loan of the title.
    #: A hold returned to the queue counts again when it fills again, so REQ6
    #: reads it net of `HOLD_RETURNED`.
    HOLD_FILLED = "hold_filled"
    #: The whole days from placing to filling, summed: over `HOLD_FILLED`, the mean wait.
    WAIT_DAYS = "wait_days"
    #: A filled hold back to waiting, its pickup not found with no other copy
    #: in: `lending.release_hold`. A tally never goes below zero, so the fill
    #: is not taken back; REQ6 subtracts this from `HOLD_FILLED`.
    HOLD_RETURNED = "hold_returned"
    #: The whole days a returned hold had waited when it filled, summed: what
    #: its first fill added to `WAIT_DAYS`, subtracted from it by REQ6.
    RETURNED_WAIT_DAYS = "returned_wait_days"
    #: A waiting hold ended by its patron or the desk.
    HOLD_CANCELLED = "hold_cancelled"
    #: A waiting hold past its date: `lending.store_expiries`, when a write first stores it.
    HOLD_EXPIRED = "hold_expired"
    #: A request refused at the patron's limit of open requests, its door as
    #: the detail, a `HoldSource`:
    #: `lending.count_limit_hit`.
    REQUEST_LIMIT_HIT = "request_limit_hit"
    #: A scheduled report mailed to one admin, its `ReportKind` as the detail:
    #: `reports`. A measure of its own, so a sum of the notices per channel
    #: never counts a report as an overdue notice.
    REPORT_SENT = "report_sent"
    #: A scheduled report whose send to one admin failed.
    REPORT_FAILED = "report_failed"
    #: A catalogue search typed on the public catalogue or at a Lectern, its
    #: `SearchDoor` as the detail: `count_search`. Its later pages are not counted.
    SEARCH = "search"
    #: A search that found nothing, its door as the detail; its term is kept
    #: by `count_search` under Q227 B.
    SEARCH_EMPTY = "search_empty"
    #: A record opened on the public catalogue or at a Lectern, its door as the detail.
    RECORD_VIEW = "record_view"
    #: An "is it in" answered on the public catalogue: `routers.public.get_public_availability`.
    AVAILABILITY_ASK = "availability_ask"
    #: A browser opened the public catalogue: `routers.public.count_a_visit`, a
    #: virtual visit (DBS 12.1). Counted without an address or a cookie.
    CATALOGUE_SESSION = "catalogue_session"
    #: A request at a protocol door, its `Protocol` as the detail: `count_protocol`.
    PROTOCOL_REQUEST = "protocol_request"
    #: A protocol request answered with a refusal: an SRU diagnostic, an OAI error.
    PROTOCOL_REFUSED = "protocol_refused"
    #: A catalogue asked for an ISBN, its source as the detail: `count_lookup`.
    #: A lookup answered from the cache asked nobody, and counts nothing.
    LOOKUP = "lookup"
    #: A catalogue asked that had the book.
    LOOKUP_FOUND = "lookup_found"
    #: A catalogue asked that could not answer: rate limited or unreachable.
    LOOKUP_FAILED = "lookup_failed"
    #: A file lent, its `RightsBasis` as the detail: `digital_loans.borrow`.
    FILE_LENT = "file_lent"
    #: A file loan ended before its end, its `FileEnd` as the detail: the
    #: borrower's return, a licence given up at the LCP server, or the file
    #: leaving lending. A loan that runs out is no event, and counts nothing.
    FILE_GIVEN_BACK = "file_given_back"
    #: A borrow refused because every place the file's licence grants was
    #: taken, its `RightsBasis` as the detail: `digital_loans.borrow`.
    FILE_TURNAWAY = "file_turnaway"
    #: A lent file downloaded through its link: `digital_loans.deliver`.
    FILE_DOWNLOAD = "file_download"
    #: A Readium LCP licence issued for a loan: `lcp_licences.licence`.
    LCP_ISSUED = "lcp_issued"
    #: An LCP licence known closed, the state it closed in as the detail:
    #: `lcp_licences`. Read no more after, so counted once.
    LCP_CLOSED = "lcp_closed"
    #: A reader app fetched a feed document, its `FeedDocument` as the detail:
    #: `routers.reader_apps`. A borrow and a download count as `FILE_LENT`
    #: and `FILE_DOWNLOAD`, whatever door they came by.
    FEED_REQUEST = "feed_request"
    #: Seconds a joined device was online, under its station: `count_seen`,
    #: from `auth._mark_seen`. A Lectern's carry the day of the month as the
    #: detail, two digits; a member's station's carry no day (owner, Q361).
    DEVICE_ONLINE = "device_online"
    #: Seconds a joined device was away while the library was open, under its
    #: station: `count_seen`. Nothing where no opening hours or zone are set.
    DEVICE_AWAY_OPEN = "device_away_open"
    #: A device joined, its `StationKind` as the detail: `stations.redeem`.
    DEVICE_JOINED = "device_joined"
    #: A joined device revoked, its `StationKind` as the detail: `stations.revoke`.
    DEVICE_REVOKED = "device_revoked"
    #: A print job sent, its `PrintRole` as the detail: `printing`, by a
    #: printer's word or by hand. Counted here because a sent job is deleted.
    PRINTED = "printed"
    #: A print job a member marked sent by hand (route (a)), by `PrintRole`.
    PRINTED_BY_HAND = "printed_by_hand"
    #: The minutes each sent job waited from its queueing, summed, by `PrintRole`.
    PRINT_WAIT_MINUTES = "print_wait_minutes"
    #: A claimed job whose printer never answered inside its lease, by `PrintRole`.
    PRINT_LAPSED = "print_lapsed"
    #: A patron signed in, its `SearchDoor` as the detail: `patron_access.sign_in`.
    SIGN_IN = "sign_in"
    #: A request a patron signed in at a Lectern filed: `routers.patron`. A
    #: card typed at a Lectern counts as `PICKUP_FILED` or `HOLD_PLACED`
    #: under `lectern` already.
    LECTERN_REQUEST = "lectern_request"


class SearchDoor(StrEnum):
    """Where a catalogue search or a record view was made, as their detail."""

    PUBLIC = "public"
    LECTERN = "lectern"


class Protocol(StrEnum):
    """A protocol door the catalogue answers at, as `PROTOCOL_REQUEST`'s detail.

    No Z39.50: this app asks that protocol and answers none. No OPDS: the reader
    apps' feed is a member's own, counted with digital lending (DIG6).
    """

    SRU = "sru"
    OAI = "oai"


class LookupAnswer(StrEnum):
    """What one catalogue answered to one ISBN lookup, as `count_lookup` counts it."""

    FOUND = "found"
    #: Asked and had no such book.
    MISSED = "missed"
    #: Rate limited or unreachable: nobody knows yet.
    FAILED = "failed"


class FileEnd(StrEnum):
    """How a file loan ended before its end, as `FILE_GIVEN_BACK`'s detail."""

    #: Its borrower gave it back: `digital_loans.give_back`.
    RETURNED = "returned"
    #: Its LCP licence was returned, revoked or cancelled at the library's
    #: server: `lcp_licences.poll`.
    AT_THE_SERVER = "at_the_server"
    #: Its file left lending (`digital_loans.end_all`), or its Book went to the
    #: trash (`digital_loans.end_every`).
    WITHDRAWN = "withdrawn"


class FeedDocument(StrEnum):
    """Which OPDS document a reader app fetched, as `FEED_REQUEST`'s detail."""

    START = "start"
    LOANS = "loans"
    LENDABLE = "lendable"


#: The measures also counted by weekday and hour: the desk's load (WRK1), loans,
#: returns, renewals and payments.
HOURLY: Final = frozenset({Measure.ISSUED, Measure.RETURNED, Measure.RENEWED, Measure.PAID})

#: How recently a device must have been seen to count as online: twice
#: `auth.SEEN_EVERY`, which is derived from it, so a device that is working
#: never reads as offline in the minute between two stamps. Here rather than in
#: `auth`, since `count_seen` counts by it and `stations` and `analytics` read
#: it, and each of the three imports this module downward.
ONLINE_WITHIN: Final = timedelta(minutes=2)

#: What a key holds where the event had no such dimension (`models.TallyMonth`).
NONE_ID: Final = 0
NONE_CODE: Final = ""
#: `ADDED`'s detail for a copy back in stock (a withdrawal undone, a trash
#: restored) rather than newly come: its acquisition was counted when it first
#: came, and counting it again would add a second purchase or gift. Reserved:
#: neither `Acquisition` nor `RecordOrigin` may take it (`tests/test_tallies.py`).
RESTORED_CODE: Final = "restored"


@dataclass(frozen=True)
class Dims:
    """The dimensions one event is counted under, each `NONE_ID` or `NONE_CODE` where it had none."""

    collection_id: int = NONE_ID
    collection_name: str | None = None
    format: str = NONE_CODE
    patron_category_id: int = NONE_ID
    borrower_kind: str = NONE_CODE
    door: str = NONE_CODE
    #: The station a loan, a renewal or a return was made at: its id alone,
    #: never its label, which an admin may have written as a person's name and
    #: these rows are kept for ever (Q228 A). DEV3 reads the label now.
    station_id: int = NONE_ID
    detail: str = NONE_CODE
    currency: str = NONE_CODE


NO_DIMS: Final = Dims()


def of_copy(book: Book) -> Dims:
    """A copy's collection, by id and by the name it has now, and its format."""
    collection = book.collection
    return Dims(
        collection_id=collection.id if collection is not None else NONE_ID,
        collection_name=collection.name if collection is not None else None,
        format=book.format.value if book.format is not None else NONE_CODE,
    )


def of_loan(loan: Loan, door: LoanDoor | None = None, station_id: int = NONE_ID) -> Dims:
    """A loan's copy, its borrower's kind and, for a patron, the category they
    are in at the event, and the door and station it happened at.

    A member's category is left out: members borrow under the one category
    `circulation.member_category` names, so it would split nothing.
    """
    patron = loan.loaned_to_patron
    return replace(
        of_copy(loan.book),
        patron_category_id=_category_of(patron.category_id if patron is not None else None),
        borrower_kind=_kind_of(loan).value,
        door=door.value if door is not None else NONE_CODE,
        station_id=station_id,
    )


def _category_of(category_id: int | None) -> int:
    return category_id if category_id is not None else NONE_ID


def _kind_of(loan: Loan) -> BorrowerKind:
    if loan.loaned_to_patron_id is not None:
        return BorrowerKind.PATRON
    if loan.loaned_to_user_id is not None:
        return BorrowerKind.MEMBER
    return BorrowerKind.NAMED


#: Adds to one month's row under one set of dimensions, creating it first.
#: Portable as written: SQLite and Postgres both read this `ON CONFLICT` form.
#: The stored collection name follows the latest event, so a renamed
#: collection's rows name it as it is called now and a deleted one's keep the
#: last name it had.
_ADD_TO_A_MONTH: Final = text(
    "INSERT INTO tally_months (year, month, measure, restricted, collection_id, format,"
    " patron_category_id, borrower_kind, door, station_id, detail, currency, collection_name, value,"
    " amount_minor)"
    " VALUES (:year, :month, :measure, :restricted, :collection_id, :format, :patron_category_id,"
    " :borrower_kind, :door, :station_id, :detail, :currency, :collection_name, :value, :amount_minor)"
    " ON CONFLICT (year, month, measure, restricted, collection_id, format, patron_category_id,"
    " borrower_kind, door, station_id, detail, currency) DO UPDATE SET"
    " value = tally_months.value + excluded.value,"
    " amount_minor = tally_months.amount_minor + excluded.amount_minor,"
    " collection_name = excluded.collection_name"
).bindparams(bindparam("restricted", type_=Boolean))

#: The day's library wide row. `day` is bound as a `Date` so SQLite stores the
#: ISO string its own reads compare against, rather than leaning on the
#: driver's deprecated default adapter.
_ADD_TO_A_DAY: Final = text(
    "INSERT INTO tally_days (day, measure, restricted, value) VALUES (:day, :measure, :restricted, :value)"
    " ON CONFLICT (day, measure, restricted) DO UPDATE SET value = tally_days.value + excluded.value"
).bindparams(bindparam("day", type_=Date), bindparam("restricted", type_=Boolean))

_ADD_TO_AN_HOUR: Final = text(
    "INSERT INTO tally_hours (year, month, weekday, hour, measure, restricted, value)"
    " VALUES (:year, :month, :weekday, :hour, :measure, :restricted, :value)"
    " ON CONFLICT (year, month, weekday, hour, measure, restricted) DO UPDATE SET"
    " value = tally_hours.value + excluded.value"
).bindparams(bindparam("restricted", type_=Boolean))


def count(
    db: Session,
    measure: Measure,
    at: datetime,
    dims: Dims = NO_DIMS,
    *,
    book: Book | None = None,
    by: int = 1,
    amount_minor: int = 0,
    restricted: bool = False,
) -> None:
    """Add `by` events of `measure` at `at`, naive UTC, under `dims`. Does not commit.

    `book` is the event's own copy, where it has one: **a private one counts
    nowhere**, and **a restricted one counts under `restricted`**; both are
    decided here so no caller can forget them. `restricted` stamps an event
    with no one copy, such as a print job of several, that holds one. The
    month, the day and the hour are the library's zone (`fees.zone`), UTC
    where none is chosen.
    """
    if book is not None and book.is_private:
        return
    local = at.replace(tzinfo=UTC).astimezone(_zone(db))
    restricted = restricted or _on_a_restricted_shelf(book)
    # A text statement does not autoflush: an event still pending in the
    # session would otherwise land after the statement that counts it.
    db.flush()
    # **The day row first.** It is the one row every count of this measure
    # takes, so on Postgres it queues them before any month row is locked. Month
    # first, one transaction counting a measure under two month keys (a bulk
    # change over two collections, an erasure over two categories) takes month
    # A, the day, month B, and a second taking B first deadlocks with it.
    db.execute(
        _ADD_TO_A_DAY, {"day": local.date(), "measure": measure.value, "restricted": restricted, "value": by}
    )
    _add_to_the_month(db, measure, local, dims, by=by, amount_minor=amount_minor, restricted=restricted)
    _count_the_hour(db, measure, local, by, restricted=restricted)
    _expire_held(db)


def _count_the_month_alone(db: Session, measure: Measure, at: datetime, dims: Dims, by: int) -> None:
    """`count` with no day row and no hour row, for a member's station (owner, Q361). Does not commit.

    Its month rows are keyed by the station, which only that station's own
    stamp writes, so no other transaction takes them and skipping the day
    row first cannot deadlock.
    """
    db.flush()
    local = at.replace(tzinfo=UTC).astimezone(_zone(db))
    _add_to_the_month(db, measure, local, dims, by=by, amount_minor=0, restricted=False)
    _expire_held(db)


def _add_to_the_month(
    db: Session,
    measure: Measure,
    local: datetime,
    dims: Dims,
    *,
    by: int,
    amount_minor: int,
    restricted: bool,
) -> None:
    db.execute(
        _ADD_TO_A_MONTH,
        {
            "year": local.year,
            "month": local.month,
            "measure": measure.value,
            "restricted": restricted,
            "collection_id": dims.collection_id,
            "format": dims.format,
            "patron_category_id": dims.patron_category_id,
            "borrower_kind": dims.borrower_kind,
            "door": dims.door,
            "station_id": dims.station_id,
            "detail": dims.detail,
            "currency": dims.currency,
            "collection_name": dims.collection_name,
            "value": by,
            "amount_minor": amount_minor,
        },
    )


def _on_a_restricted_shelf(book: Book | None) -> bool:
    """Whether the event's copy is filed in a restricted collection at the event."""
    collection = book.collection if book is not None else None
    return collection is not None and collection.access == CollectionAccess.RESTRICTED


def count_loan(
    db: Session,
    measure: Measure,
    loan: Loan,
    at: datetime,
    *,
    door: LoanDoor | None = None,
    station_id: int = NONE_ID,
    detail: str = NONE_CODE,
    by: int = 1,
) -> None:
    """`count` for an event on a loan: its dimensions are `of_loan`'s, its copy the loan's."""
    count(db, measure, at, replace(of_loan(loan, door, station_id), detail=detail), book=loan.book, by=by)


def count_copy(
    db: Session, measure: Measure, book: Book, at: datetime, *, detail: str = NONE_CODE, by: int = 1
) -> None:
    """`count` for an event on a copy: its dimensions are `of_copy`'s, and a private one counts nowhere."""
    count(db, measure, at, replace(of_copy(book), detail=detail), book=book, by=by)


def count_holding(
    db: Session,
    book: Book,
    before: OwnershipStatus | None,
    at: datetime,
    *,
    withdrawn_at: datetime | None = None,
) -> None:
    """Count a copy whose ownership just became what it is from `before`: `None` for a new row.

    **Coming to be held is an addition**, from a new row, a wanted or
    unconfirmed one, or a withdrawal undone, which counts as `RESTORED_CODE`
    only where the withdrawal was counted (`_left_counted`): `withdrawn_at` is
    the copy's `withdrawn_at` as it stood before the change.
    **Leaving stock is a withdrawal**, detail its reason. Any other change, and
    no change, counts nothing, so a reason given to a copy already withdrawn
    corrects the row and not the tally, which keeps the reason given at the
    withdrawal. Call it after the ownership is written, once per change.
    """
    if book.ownership == before:
        return
    if book.ownership == OwnershipStatus.OWNED:
        _count_added(db, book, before, at, withdrawn_at)
    elif book.ownership == OwnershipStatus.WITHDRAWN:
        count_copy(db, Measure.WITHDRAWN, book, at, detail=_code(book.withdrawal_reason))


def count_trashed(db: Session, books: Iterable[Book], at: datetime) -> None:
    """Count copies just moved to the trash: a held one leaves stock, as a
    withdrawal for `other`, and a restore brings it back (`count_restored`).

    A trashed copy leaves the catalogue whatever its ownership says, so the
    stock figure would otherwise keep it for ever, a purge included. A copy
    not held was never in stock and counts nothing.

    **One `count` for each set of copies counted alike**, not one a copy:
    each `count` flushes and walks the session, so one a copy is a statement
    and a walk for each Book of an import undone, which trashes a whole file's
    worth in one request. A group is keyed by everything `count` reads off its
    copy.
    """
    alike: dict[tuple[Dims, bool, bool], list[Book]] = {}
    for book in books:
        if book.ownership == OwnershipStatus.OWNED:
            key = (of_copy(book), book.is_private, _on_a_restricted_shelf(book))
            alike.setdefault(key, []).append(book)
    detail = WithdrawalReason.OTHER.value
    for group in alike.values():
        count_copy(db, Measure.WITHDRAWN, group[0], at, detail=detail, by=len(group))


def count_restored(db: Session, book: Book, trashed_at: datetime | None, at: datetime) -> None:
    """Count a copy just put back from the trash, trashed at `trashed_at`: a
    held one comes back to stock, as a withdrawal undone does (`count_holding`),
    where its trashing was counted (`_left_counted`)."""
    if book.ownership == OwnershipStatus.OWNED and _left_counted(db, trashed_at):
        count_copy(db, Measure.ADDED, book, at, detail=RESTORED_CODE)


def _count_added(
    db: Session, book: Book, before: OwnershipStatus | None, at: datetime, withdrawn_at: datetime | None
) -> None:
    """`ADDED` for a copy come to be held, unless it is back from a withdrawal nothing counted."""
    if before == OwnershipStatus.WITHDRAWN and not _left_counted(db, withdrawn_at):
        return
    count_copy(db, Measure.ADDED, book, at, detail=_added_as(book, before))


def _left_counted(db: Session, left_at: datetime | None) -> bool:
    """Whether a copy that left stock at `left_at` was counted leaving: at or after the `epoch`.

    **A copy back counts as added only after a counted departure**, so one
    withdrawn or trashed before the tallies began, or withdrawn with no date,
    and back after, does not raise the stock the tallies sum. With no epoch
    written, every departure is one the tallies saw.
    """
    if left_at is None:
        return False
    began = epoch(db)
    return began is None or left_at >= began


def _added_as(book: Book, before: OwnershipStatus | None) -> str:
    """`ADDED`'s detail: `RESTORED_CODE` for a withdrawal undone, else where the copy came from."""
    return RESTORED_CODE if before == OwnershipStatus.WITHDRAWN else _origin_of(book)


def _origin_of(book: Book) -> str:
    """Where an added copy came from, as `ADDED`'s detail: how it was acquired,
    else the record's origin, else none."""
    return _code(book.acquisition or book.record_origin)


def _code(member: StrEnum | None) -> str:
    """An enum member as a detail code, `NONE_CODE` for none."""
    return member.value if member is not None else NONE_CODE


def count_condition(db: Session, book: Book, before: BookCondition | None, at: datetime) -> None:
    """Count a copy just marked damaged, from any other condition. Any other change counts nothing."""
    if book.condition == BookCondition.DAMAGED and before != BookCondition.DAMAGED:
        count_copy(db, Measure.DAMAGED, book, at)


class Loss(StrEnum):
    """How a copy went lost: `LOST`'s detail (design LOS1)."""

    #: A loan an admin declared lost.
    DECLARED = "declared"
    #: A loan the ticker declared lost, past `LOST_AFTER_DAYS`.
    AUTOMATIC = "automatic"
    #: A copy marked lost with no loan on it: one a stocktake could not find.
    NOT_ON_LOAN = "not_on_loan"


def count_lost(db: Session, book: Book, at: datetime, loan: Loan | None) -> None:
    """Count a copy just gone lost, on `loan` where it was declared lost on one.

    The claim a lost loan ends is lending's to count (`lending.lose`).
    """
    count_copy(db, Measure.LOST, book, at, detail=_loss_of(loan).value)


def _loss_of(loan: Loan | None) -> Loss:
    """`LOST`'s detail: the ticker's declare names nobody (`lending.close_as_lost`)."""
    if loan is None:
        return Loss.NOT_ON_LOAN
    return Loss.DECLARED if loan.lost_by_user_id is not None else Loss.AUTOMATIC


def of_category(category_id: int | None) -> Dims:
    """A patron's event, under the category they are in at it."""
    return Dims(patron_category_id=_category_of(category_id), borrower_kind=BorrowerKind.PATRON.value)


def count_money(
    db: Session,
    measure: Measure,
    at: datetime,
    currency: str,
    amount_minor: int,
    *,
    detail: str = NONE_CODE,
) -> None:
    """`count` one event carrying an amount in `currency`, minor units, under no copy at all.

    **Money counts whatever copy it was over, a private one included.** A
    receipt pays several fees over several copies at once, so it has no copy
    to refuse by, and charges refused where payments are not would leave the
    month's money unable to add up. A money row names no copy, and money is
    an admin's tab (Q218 B).
    """
    count(db, measure, at, Dims(currency=currency, detail=detail), amount_minor=amount_minor)


def _count_the_hour(db: Session, measure: Measure, local: datetime, by: int, *, restricted: bool) -> None:
    if measure not in HOURLY:
        return
    db.execute(
        _ADD_TO_AN_HOUR,
        {
            "year": local.year,
            "month": local.month,
            "weekday": local.isoweekday(),
            "hour": local.hour,
            "measure": measure.value,
            "restricted": restricted,
            "value": by,
        },
    )


#: That a patron borrowed in a year, written once: a second loan that year
#: finds the row and leaves it. Portable as written, like the tally upserts.
_BORROWED_IN: Final = text(
    "INSERT INTO borrower_years (patron_id, year) VALUES (:patron_id, :year)"
    " ON CONFLICT (patron_id, year) DO NOTHING"
)


def count_borrower(db: Session, loan: Loan, at: datetime) -> None:
    """Record that the loan's patron borrowed in the year of `at`, the library's zone. Does not commit.

    A loan to a member or to a name records nothing: active users are
    patrons (Q215). **A private copy's loan records nothing either**, as
    `count` refuses it, so the year a patron borrowed only a member's own book
    is not theirs to count.
    """
    if loan.loaned_to_patron_id is None or loan.book.is_private:
        return
    db.flush()
    year = at.replace(tzinfo=UTC).astimezone(_zone(db)).year
    db.execute(_BORROWED_IN, {"patron_id": loan.loaned_to_patron_id, "year": year})


def forget_borrowers(db: Session, patron_ids: list[int]) -> None:
    """Delete every year these patrons borrowed in, at their erasure. Does not commit.

    Named here as well as cascaded by the foreign key, so the erasure says
    what it deletes.
    """
    db.execute(
        delete(BorrowerYear)
        .where(BorrowerYear.patron_id.in_(patron_ids))
        .execution_options(synchronize_session=False)
    )


#: The distinct days a term must find nothing on before it is kept in clear
#: (owner, Q227 B): recurring, it is demand rather than a person.
TERM_DAYS: Final = 3
#: How long a digest waits for its `TERM_DAYS`, from its first day (owner,
#: Q304 A): a term is kept only if it recurs on three days within a fortnight,
#: so a name typed once is gone in two weeks.
DIGEST_KEPT: Final = timedelta(days=14)
#: How long a kept term's row lives, from its first day (owner, Q227 B). No
#: term is kept longer.
TERM_KEPT: Final = timedelta(days=90)
#: At most this many new digests a day (lead, ticket 909): past it an empty
#: search is still counted and a known digest still gains its day, but no new
#: row is written, so strangers typing cannot grow the table without bound.
NEW_DIGESTS_A_DAY: Final = 500

#: One more day for a term that found nothing, on its row as it stands. A
#: second search on its last day adds no day. **Every right hand side reads
#: the row as it was**, on SQLite and Postgres alike, so `days` and `term`
#: both see the old `days`. The term is written only by the update that
#: brings it to `TERM_DAYS`, never by an insert, so a term typed once is held
#: by its digest alone.
_ANOTHER_DAY: Final = (
    " days = search_terms.days + CASE WHEN search_terms.last_day < :day THEN 1 ELSE 0 END,"
    " term = CASE WHEN search_terms.days + CASE WHEN search_terms.last_day < :day THEN 1 ELSE 0 END"
    " >= :needed THEN :term ELSE search_terms.term END,"
    " last_day = :day"
)
#: A new digest, or another day for a known one. S608 is waived: both parts
#: are this module's constants, and every value is a bound parameter.
_ONE_MORE_DAY: Final = text(
    "INSERT INTO search_terms (digest, term, first_day, last_day, days) VALUES (:digest, NULL, :day, :day, 1)"  # noqa: S608
    " ON CONFLICT (digest) DO UPDATE SET" + _ANOTHER_DAY
).bindparams(bindparam("day", type_=Date))
#: Another day for a known digest alone: today's new digests are at their ceiling.
_ONE_MORE_KNOWN_DAY: Final = text(
    "UPDATE search_terms SET" + _ANOTHER_DAY + " WHERE digest = :digest"
).bindparams(bindparam("day", type_=Date))


def fold_term(typed: str | None) -> str:
    """A search term as it is counted and kept: compatibility folded, case
    folded, its blanks run together. Empty for a search that typed nothing."""
    if typed is None:
        return ""
    folded = " ".join(unicodedata.normalize("NFKC", typed).casefold().split())
    return folded[:SEARCH_TERM_MAX]


def count_search(
    db: Session, door: SearchDoor, typed: str | None, *, page: int, found: int, filtered: bool, at: datetime
) -> None:
    """Count a catalogue search at `door` that found `found` titles. Does not commit.

    **Its first page alone, and only a typed term**: a later page is the same
    search read on, and a listing filtered by a tag or a format with nothing
    typed is browsing. One that found nothing counts `SEARCH_EMPTY` and its
    term is kept under Q227 B (`_keep_the_term`), **only where nothing but the
    term narrowed it**: a held title searched under a format it lacks is no
    demand the library fails to meet.
    """
    term = fold_term(typed)
    if not term or page != 1:
        return
    dims = Dims(detail=door.value)
    count(db, Measure.SEARCH, at, dims)
    if found or filtered:
        return
    count(db, Measure.SEARCH_EMPTY, at, dims)
    _keep_the_term(db, term, at)


def _keep_the_term(db: Session, term: str, at: datetime) -> None:
    """Add today to a term that found nothing, after `forget_search_terms`.

    A new digest past `NEW_DIGESTS_A_DAY` today is not written; a known one
    still gains its day.
    """
    day = _day_of(db, at)
    _forget_terms_before(db, day)
    new_today = db.query(SearchTerm).filter(SearchTerm.first_day == day).count()
    statement = _ONE_MORE_DAY if new_today < NEW_DIGESTS_A_DAY else _ONE_MORE_KNOWN_DAY
    db.execute(statement, {"digest": _digest(term), "day": day, "needed": TERM_DAYS, "term": term})


def forget_search_terms(db: Session, now: datetime) -> None:
    """Delete every digest older than `DIGEST_KEPT` and every term older than `TERM_KEPT`. Does not commit.

    **Run on the hourly ticker and by every empty search**: on the ticker
    alone a digest outlives its fortnight between ticks only, and on the
    write alone a library nobody searches in keeps a name typed once for as
    long as it stays quiet. A reader filters kept terms by age as well
    (`analytics`), for a deployment with the ticker off.
    """
    _forget_terms_before(db, _day_of(db, now))


def _forget_terms_before(db: Session, day: date) -> None:
    db.execute(
        delete(SearchTerm)
        .where(
            or_(
                SearchTerm.first_day <= day - TERM_KEPT,
                and_(SearchTerm.term.is_(None), SearchTerm.first_day <= day - DIGEST_KEPT),
            )
        )
        .execution_options(synchronize_session=False)
    )


def _day_of(db: Session, at: datetime) -> date:
    """The library's day of `at`, a naive UTC moment."""
    return at.replace(tzinfo=UTC).astimezone(_zone(db)).date()


def _digest(term: str) -> str:
    """A folded term keyed by the deployment's secret: what finds its row
    without writing the term down. Unkeyed, a list of common names would
    read every digest back."""
    return hmac.new(secret_key().encode(), b"search_term\x00" + term.encode(), hashlib.sha256).hexdigest()


def count_protocol(db: Session, protocol: Protocol, *, refused: bool, at: datetime) -> None:
    """Count one request at a protocol door, and its refusal where it was refused. Does not commit."""
    dims = Dims(detail=protocol.value)
    count(db, Measure.PROTOCOL_REQUEST, at, dims)
    if refused:
        count(db, Measure.PROTOCOL_REFUSED, at, dims)


#: What each answer counts beside `LOOKUP`.
_ANSWERED: Final = {
    LookupAnswer.FOUND: Measure.LOOKUP_FOUND,
    LookupAnswer.FAILED: Measure.LOOKUP_FAILED,
}


def count_lookup(db: Session, answers: Iterable[tuple[str, LookupAnswer]], at: datetime) -> None:
    """Count each catalogue an ISBN lookup asked, under its source, by what it answered. Does not commit.

    No ISBN and no member: a row says a catalogue was asked and how it did.
    """
    for source, answer in answers:
        dims = Dims(detail=source[:TALLY_CODE_MAX])
        count(db, Measure.LOOKUP, at, dims)
        if answer in _ANSWERED:
            count(db, _ANSWERED[answer], at, dims)


def count_seen(db: Session, station_id: int, previous: datetime, at: datetime, *, daily: bool) -> None:
    """Count what a device seen at `at`, last seen at `previous`, did between. Does not commit.

    Online for the gap up to `ONLINE_WITHIN`, which is how long a stamp keeps
    a device online on the register (DEV2); away after that, of which the
    opening hours' part counts on each day it fell (DEV6). **Only a Lectern's
    counts are `daily`**: its online seconds carry the day of `at` as their
    detail, so a gap over midnight lands a minute or two on the later day. A
    member's station is a person's presence, so its counts keep the month
    alone, with no day row and no day in the detail (owner, Q361).
    """
    online = int(min(at - previous, ONLINE_WITHIN).total_seconds())
    dims = Dims(station_id=station_id)
    if online > 0:
        local = at.replace(tzinfo=UTC).astimezone(_zone(db))
        day = replace(dims, detail=f"{local.day:02d}") if daily else dims
        _count_at_a_station(db, Measure.DEVICE_ONLINE, at, day, online, daily=daily)
    for noon, seconds in open_seconds(db, previous + ONLINE_WITHIN, at):
        _count_at_a_station(db, Measure.DEVICE_AWAY_OPEN, noon, dims, seconds, daily=daily)


def _count_at_a_station(
    db: Session, measure: Measure, at: datetime, dims: Dims, by: int, *, daily: bool
) -> None:
    if daily:
        count(db, measure, at, dims, by=by)
    else:
        _count_the_month_alone(db, measure, at, dims, by)


def opening(db: Session) -> tuple[OpeningHours, tzinfo] | None:
    """The library's opening hours and its zone, or None where either is not set."""
    zone = zone_named(settings_store.get_raw(db, SettingKey.LIBRARY_TIME_ZONE))
    hours = OpeningHours.stored(settings_store.get_json(db, SettingKey.OPENING_HOURS))
    return None if hours is None or zone is None else (hours, zone)


def open_seconds(db: Session, start: datetime, end: datetime) -> list[tuple[datetime, int]]:
    """Each day between `start` and `end`, naive UTC, with the seconds of it
    the library was open, and an instant inside that day to count it at.

    **No day at all where no hours or no zone are set** (`opening`), unlike
    `printing.open_at`, which then reads every second as open: here that
    would count every night as a printer away (owner, Q362). A day with no
    open second is left out.
    """
    known = opening(db)
    if known is None or end <= start:
        return []
    hours, zone = known
    local_start, local_end = (
        moment.replace(tzinfo=UTC).astimezone(zone).replace(tzinfo=None) for moment in (start, end)
    )
    return [(_noon(day, zone), seconds) for day, seconds in hours.open_seconds(local_start, local_end)]


def _noon(day: date, zone: tzinfo) -> datetime:
    """Noon of `day` on the library's clock, naive UTC: a count at it lands on that day and month."""
    return datetime.combine(day, time(12), tzinfo=zone).astimezone(UTC).replace(tzinfo=None)


def count_printed(
    db: Session,
    role: str,
    queued_at: datetime,
    at: datetime,
    *,
    by_hand: bool,
    lapsed: bool,
    restricted: bool,
) -> None:
    """Count one print job sent at `at`: its wait from `queued_at`, whether by
    hand, and whether a printer's lease on it had lapsed. Does not commit.

    A job may hold several copies, so `count` cannot decide from one: the
    caller leaves out a job holding a private copy, which counts nowhere, and
    says whether it holds a restricted one (`printing._count_sent`).
    """
    dims = Dims(detail=role)
    count(db, Measure.PRINTED, at, dims, restricted=restricted)
    wait = max(0, int((at - queued_at).total_seconds()) // 60)
    count(db, Measure.PRINT_WAIT_MINUTES, at, dims, by=wait, restricted=restricted)
    if by_hand:
        count(db, Measure.PRINTED_BY_HAND, at, dims, restricted=restricted)
    if lapsed:
        count(db, Measure.PRINT_LAPSED, at, dims, restricted=restricted)


def counted(db: Session, counting: Callable[[], object]) -> None:
    """Run `counting` in a savepoint and commit, **never failing the read it
    counts**: every caller has built its answer before it counts.

    A database error (a writer holding SQLite's lock past its timeout, a table
    an upgrade has not made yet) is rolled back and logged by its type alone,
    since the statement's parameters may carry a search term. Without this a
    busy import turns a public search into a 500, and a hostile SRU query a
    traceback. The commit is here too, so a count is never left for a caller
    to forget.
    """
    try:
        with db.begin_nested():
            counting()
        db.commit()
    except SQLAlchemyError as error:
        db.rollback()
        logger.warning(
            "A count was dropped: %s",
            type(error).__name__,
            extra=logs.event("tallies.count_dropped", error=type(error).__name__),
        )


def _zone(db: Session) -> tzinfo:
    """The library's zone (`fees.zone`'s reading, without importing `fees`, which counts here), else UTC."""
    return zone_named(settings_store.get_raw(db, SettingKey.LIBRARY_TIME_ZONE)) or UTC


def _expire_held(db: Session) -> None:
    """A tally row the session already holds was changed under it; read it afresh."""
    for held in [
        row for row in db.identity_map.values() if isinstance(row, TallyMonth | TallyDay | TallyHour)
    ]:
        db.expire(held)


def epoch(db: Session) -> datetime | None:
    """The first instant tallies counted, naive UTC, or None where no revision has written it.

    A month before it is reconstructed (the revision's backfill) or empty,
    and a figure over it says so (design section 2, principle 6).
    """
    raw = settings_store.get_raw(db, SettingKey.STATISTICS_EPOCH)
    return datetime.fromisoformat(raw) if raw else None
