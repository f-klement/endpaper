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
| `tally_months` | year, month | restricted, collection, format, category, borrower, door, detail, currency |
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

from dataclasses import dataclass, replace
from datetime import UTC, datetime, tzinfo
from enum import StrEnum
from typing import Final

from sqlalchemy import Boolean, Date, bindparam, delete, text
from sqlalchemy.orm import Session

import settings_store
from enums import (
    BookCondition,
    BorrowerKind,
    CollectionAccess,
    LoanDoor,
    OwnershipStatus,
    SettingKey,
    WithdrawalReason,
)
from models import Book, BorrowerYear, Loan, TallyDay, TallyHour, TallyMonth
from schemas.library import zone_named


class Measure(StrEnum):
    """What a tally counts. Each member names the writer that counts it."""

    #: A loan issued: `routers.loans._lend`.
    ISSUED = "issued"
    #: A renewal granted: `routers.loans.desk_renew`.
    RENEWED = "renewed"
    #: A renewal refused, the `code` its `lending.RenewalRefused` carries as the detail.
    RENEW_REFUSED = "renew_refused"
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


#: The measures also counted by weekday and hour: the desk's load (WRK1), loans,
#: returns, renewals and payments.
HOURLY: Final = frozenset({Measure.ISSUED, Measure.RETURNED, Measure.RENEWED, Measure.PAID})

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


def of_loan(loan: Loan, door: LoanDoor | None = None) -> Dims:
    """A loan's copy, its borrower's kind and, for a patron, the category they are in at the event.

    A member's category is left out: members borrow under the one category
    `circulation.member_category` names, so it would split nothing.
    """
    patron = loan.loaned_to_patron
    return replace(
        of_copy(loan.book),
        patron_category_id=_category_of(patron.category_id if patron is not None else None),
        borrower_kind=_kind_of(loan).value,
        door=door.value if door is not None else NONE_CODE,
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
    " patron_category_id, borrower_kind, door, detail, currency, collection_name, value, amount_minor)"
    " VALUES (:year, :month, :measure, :restricted, :collection_id, :format, :patron_category_id,"
    " :borrower_kind, :door, :detail, :currency, :collection_name, :value, :amount_minor)"
    " ON CONFLICT (year, month, measure, restricted, collection_id, format, patron_category_id,"
    " borrower_kind, door, detail, currency) DO UPDATE SET"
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
) -> None:
    """Add `by` events of `measure` at `at`, naive UTC, under `dims`. Does not commit.

    `book` is the event's own copy, where it has one: **a private one counts
    nowhere**, and **a restricted one counts under `restricted`**; both are
    decided here so no caller can forget them. The month, the day and the
    hour are the library's zone (`fees.zone`), UTC where none is chosen.
    """
    if book is not None and book.is_private:
        return
    local = at.replace(tzinfo=UTC).astimezone(_zone(db))
    restricted = _on_a_restricted_shelf(book)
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
            "detail": dims.detail,
            "currency": dims.currency,
            "collection_name": dims.collection_name,
            "value": by,
            "amount_minor": amount_minor,
        },
    )
    _count_the_hour(db, measure, local, by, restricted=restricted)
    _expire_held(db)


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
    detail: str = NONE_CODE,
    by: int = 1,
) -> None:
    """`count` for an event on a loan: its dimensions are `of_loan`'s, its copy the loan's."""
    count(db, measure, at, replace(of_loan(loan, door), detail=detail), book=loan.book, by=by)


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


def count_trashed(db: Session, book: Book, at: datetime) -> None:
    """Count a copy just moved to the trash: a held one leaves stock, as a
    withdrawal for `other`, and a restore brings it back (`count_restored`).

    A trashed copy leaves the catalogue whatever its ownership says, so the
    stock figure would otherwise keep it for ever, a purge included. A copy
    not held was never in stock and counts nothing.
    """
    if book.ownership == OwnershipStatus.OWNED:
        count_copy(db, Measure.WITHDRAWN, book, at, detail=WithdrawalReason.OTHER.value)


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
