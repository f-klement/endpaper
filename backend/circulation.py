"""The circulation desk's rules: which copies a scan names, the loan terms, and
how long loan history is kept.

The routes are `routers/loans.py`'s desk and circulation routes; the writes to
a loan row are `lending.py`'s. This module decides what they are asked to do.

## A scan names copies, not a copy

A scanner delivers a string and nothing else, so the desk takes **either** an
accession number or an ISBN from the first request (ticket 25), and
`accession.classify` tells them apart by shape before any lookup. An accession
number names one copy, and so does a copy's existing number, the one it
carried before this app (ticket 830). An ISBN names a title, and a library without a label
printer scans nothing else, so a scan answers every copy it matches and the
desk picks: that is the primary path for an equipment free library, not a
fallback.

## Loan terms follow the shelf, then the borrower's category

A loan's terms split in two by what each is about. **The item half**, the
period, the renewals and how soon before the due date a renewal may come,
comes from the first row found of `(category, collection)`, `(default,
collection)`, `(category, default)`, `(default, default)`: the copy's
collection outranks the borrower's category (owner, Q192), so a short shelf
stays short for a category with terms of its own, and a cell is where an
exception goes. **The borrower half**, the open loan and open request limits
and the hard due date, is the category's alone (Q194): `(category, default)`,
then `(default, default)`. A key the borrower or the copy lacks is skipped.
`_precedence` is the one spelling, and it differs from `fees._precedence` on
purpose: a fee is about who pays, a period about the thing borrowed.

Each half falls back a whole row at a time, never a field at a time (owner,
Q140): a null in a row means "no due date" or "no limit", not "inherit". A
copy of the fallback made at opt in does not follow a later change to it. In
library mode members and admins borrow under the category
`SettingKey.MEMBER_LOAN_CATEGORY` names, else the default. In a household no
category and no collection is read, and a typed name or a member follows no
terms but the renewals cap (design section 3): `borrower_terms`.

## A due date never lands on a closed day

A due date the desk computes, at issue, at a renewal and at an approval, moves to
the next day the library is open (`due_at`, `on_an_open_day`), by the closed
days an overdue fee skips (`OpeningHours.closed_on`), as calendar dates in the
library's zone (`fees.zone`). **Library mode with hours and a zone only**: a
household, a library with no table and one with no zone chosen keep the plain
date. With no zone there is no local date to read, and west of Greenwich the
UTC date turns over before the local one does, so it would move a loan due in
the evening of an open day. A date typed by the lender stays the lender's at issue. When an admin
closes the library on a day, `move_off_closed_days` moves the loans already out
that fall due on it, a typed date included: no column says which date was typed.

## Retention deletes nothing until somebody has read the count

A household keeps loan history; a library keeps it for `LIBRARY_RETENTION_DAYS`
unless an admin chose otherwise. Either way **no loan is deleted until an admin
has applied a period**, so switching library mode on, which says nothing about
deleting data, deletes nothing by itself. **And a period that would delete
loans sooner than the one in force asks for their count first**, every time,
not only the first: `set_retention`.

## What a deleted loan leaves behind

A loan the prune or a purge deletes is counted into its item's month,
`models.CirculationMonth`, from the rows the delete returned and in the same
transaction (`lending._delete_counting`); a private Book's loans are counted
nowhere. `statistics` reads those counts for an admin, years after the loans
are gone.
"""

import logging
from collections.abc import Callable, Collection
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Final, Literal

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import accession
import digital_loans
import fees
import isbn
import lending
import logs
import settings_store
import staff_log
from database import hold_book_ceilings, log_on_commit
from enums import (
    HoldSource,
    LendingWillingness,
    LoanDoor,
    OwnershipStatus,
    PatronBlockKind,
    PickupSource,
    RefusedRequestReason,
    SettingKey,
)
from models import (
    PICKUP_HOLD_DEFAULT_DAYS,
    RETENTION_MAX_DAYS,
    Book,
    Hold,
    Loan,
    LoanRule,
    Patron,
    PatronBlock,
    PatronMessage,
    Pickup,
    RefusedRequest,
    User,
)
from schemas.fees import LOST_AFTER_DAYS_MAX
from schemas.library import EXCEPTIONS_MAX, OpeningHours
from shelf import Shelf, held_copies_of

logger = logging.getLogger(__name__)

#: How many days past a closed one the next open day is looked for. **A year
#: and a day**: a dated exception may open a day of a week that is otherwise
#: closed, and exceptions are entered for the year ahead. Past it, a library
#: closed every day finds none and the due date stands, rather than the search
#: running for ever.
OPEN_DAY_SEARCH_DAYS: Final = 366

#: How many days back a desk return may be dated (owner, Q391 of ticket 852).
BACKDATE_DAYS: Final = 7

#: The most copies one scan answers. A title held in more copies than this is
#: an inventory, not a desk's choice, and the desk scans its label instead.
COPIES_MAX: Final = 50

#: How long a library keeps a returned loan when nobody chose. Short, because a
#: library holds loan history as a liability rather than as memory, and long
#: enough to answer "did this come back?" a quarter later (owner, 2026-11-23).
LIBRARY_RETENTION_DAYS: Final = 90

#: What `SettingKey.LOAN_RETENTION` holds for "keep every loan".
FOREVER: Final = "forever"


@dataclass(frozen=True)
class Rule:
    """One set of loan terms. `models.LoanRule` says what each field means."""

    loan_period_days: int | None
    renewals_allowed: int
    max_concurrent_loans: int | None
    max_open_requests: int | None
    pickup_hold_days: int = PICKUP_HOLD_DEFAULT_DAYS
    renew_not_before_days: int | None = None
    hard_due_on: date | None = None
    overdue_block_at: int | None = None
    suspension_days_per_late_day: int | None = None
    suspension_max_days: int | None = None
    auto_renews: bool = False

    @property
    def suspends(self) -> bool:
        """Whether a late return under these terms is suspended rather than charged (Q394)."""
        return self.suspension_days_per_late_day is not None


#: The rule an empty `loan_rules` table reads as: four weeks, two renewals, no
#: limit on how many loans one patron holds, and five live requests. **The
#: five is a bound, not a preference**: a `requested` pickup never lapses
#: (pickup design of ticket 825, section 1), so with none one patron could put
#: aside the first copy of every title. Migration `f841c5a2d9e7` wrote it on
#: every borrower row that named none; an admin may clear it on the terms screen.
DEFAULT_RULE: Final = Rule(
    loan_period_days=28, renewals_allowed=2, max_concurrent_loans=None, max_open_requests=5
)


class UnreadableCode(ValueError):
    """A scanned string no copy and no book can carry, by its shape alone."""


@dataclass(frozen=True)
class Scan:
    """What a scan read, and the copies it names that this viewer may see."""

    reading: accession.Reading
    copies: list[Book]


def desk_ownerships(*, returning: bool) -> tuple[OwnershipStatus, ...]:
    """The ownerships a desk action resolves: an owned copy, and for a return a
    lost one too, which the return finds (ticket 844). A checkout or a renewal
    never resolves a lost copy, so it is the 404 an absent one is; the record's scan
    resolves one as a return does (`_found_on_the_record`)."""
    if returning:
        return (OwnershipStatus.OWNED, OwnershipStatus.LOST)
    return (OwnershipStatus.OWNED,)


def copies(shelf: Shelf, code: str, *, lendable: bool = True, returning: bool = False) -> Scan:
    """The copies a scanned or typed `code` names, oldest first.

    **Through the Shelf**, so a copy private to somebody else, or in the trash,
    is not found: a scan answers what an id in the path answers. **The desk
    asks for `lendable` copies**, owned and physical: a wishlist row sharing the
    ISBN is not on the shelf to be lent, and a digital copy is requested rather
    than lent (`lending.is_requested_not_lent`). Maintenance asks for every
    copy, because the record it opens is one to correct whatever its status,
    and a copy maintenance cannot reach could never be put right. A desk
    return asks for `returning` as well, so a lost copy is found
    (`desk_ownerships`). The caller passes the Shelf, so the one way past a joined station's
    narrowing is a Shelf built by `Shelf.at_the_desk`, whose callers are
    counted, and never a keyword here.
    """
    reading = accession.classify(code)
    if lendable:
        shelf = shelf.where(Book.ownership.in_(desk_ownerships(returning=returning)))
    found = _named(shelf, code, reading).limited(COPIES_MAX, Book.id.asc())
    if not lendable:
        return Scan(reading=reading, copies=list(found))
    return Scan(reading=reading, copies=[book for book in found if not lending.is_requested_not_lent(book)])


def _named(shelf: Shelf, code: str, reading: accession.Reading) -> Shelf:
    """`shelf` narrowed to what `code` names, or `UnreadableCode` where it names nothing by its shape.

    An ISBN names every copy under any stored form of it. A label, or a code a
    copy may carry as its existing number (`accession.existing_number`), names
    the copy carrying it in either column (`Shelf.labelled`). **Decided by
    shape alone**: an existing number no visible copy carries answers no
    copies rather than 400, so the answer never tells a private copy's number
    from one nobody holds. A card names no copy, and a misread label, card or
    ISBN is unreadable, which is what its check digit is for.
    """
    if reading == "isbn":
        return shelf.where(Book.isbn.in_(_isbn_forms(code)))
    typed = _label_of(code, reading)
    if typed is None:
        raise UnreadableCode(code)
    return shelf.labelled(typed)


def copies_each_names(
    shelf: Shelf, codes: Collection[str], isbn_copies_max: int
) -> dict[str, list[Book] | None]:
    """The copies on `shelf` each of `codes` names, oldest first, by `_named`'s rule, in two statements.

    For a list scanned or pasted to make a selection (ticket 864), so every
    ownership answers, as maintenance's scan does. A code naming nothing
    visible, or unreadable by its shape, names the empty list: the answer never
    tells a private copy's label from one nobody holds. **The ISBNs together
    name at most `isbn_copies_max` copies**, the oldest, since a title's copies
    are unbounded and labels name one copy each. An ISBN whose visible copies
    all fall past that cap names None rather than the empty list, because it
    does name copies: a third statement, run only when the cap is met, tells
    the two apart.
    """
    labels, forms = _read_codes(codes)
    by_label = shelf.labelled(*labels.values()).all(Book.id.asc()) if labels else []
    named: dict[str, list[Book] | None] = {code: [] for code in codes}
    for code, typed in labels.items():
        named[code] = [book for book in by_label if typed in (book.accession, book.existing_number)]
    named.update(_copies_of_isbns(shelf, forms, isbn_copies_max))
    return named


def _read_codes(codes: Collection[str]) -> tuple[dict[str, str], dict[str, set[str]]]:
    """Each code read by shape: the labels as `Shelf.labelled` reads them, and the ISBNs as every stored form.

    A code that is neither is in neither, so it names nothing.
    """
    labels: dict[str, str] = {}
    forms: dict[str, set[str]] = {}
    for code in codes:
        reading = accession.classify(code)
        if reading == "isbn":
            forms[code] = set(_isbn_forms(code))
        elif (typed := _label_of(code, reading)) is not None:
            labels[code] = typed
    return labels, forms


def _copies_of_isbns(
    shelf: Shelf, forms: dict[str, set[str]], isbn_copies_max: int
) -> dict[str, list[Book] | None]:
    """The copies each ISBN in `forms` names, at most `isbn_copies_max` together, oldest first.

    Once the cap is met an ISBN naming nothing inside it may still name copies
    past it, so each such ISBN some visible copy carries answers None, never
    the empty list a caller reports as naming nothing.
    """
    wanted = set().union(*forms.values())
    by_isbn = shelf.where(Book.isbn.in_(wanted)).limited(isbn_copies_max, Book.id.asc()) if wanted else []
    named: dict[str, list[Book] | None] = {
        code: [book for book in by_isbn if book.isbn in spelt] for code, spelt in forms.items()
    }
    if len(by_isbn) < isbn_copies_max:
        return named
    unseen = {code: forms[code] for code, found in named.items() if not found}
    held = {row[0] for row in shelf.where(Book.isbn.in_(set().union(*unseen.values()))).select(Book.isbn)}
    return named | {code: None for code, spelt in unseen.items() if spelt & held}


def _isbn_forms(code: str) -> list[str]:
    """Every stored spelling of the ISBN `code` reads as."""
    return isbn.equivalent_forms(accession.without_wedge_noise(code))


def _label_of(code: str, reading: accession.Reading) -> str | None:
    """`code` as `Shelf.labelled` reads a label or an existing number, or None where no copy may carry it."""
    return accession.without_wedge_noise(code) if reading == "accession" else accession.existing_number(code)


#: One key of the terms: a patron category and a collection, None for the
#: default on either side.
RuleKey = tuple[int | None, int | None]


def terms_for(db: Session, category_id: int | None, collection_id: int | None = None) -> Rule:
    """The loan terms a borrower in `category_id` borrows a copy filed in
    `collection_id` under: the item half and the borrower half, each the first
    row found in its own order (module docstring), else `DEFAULT_RULE`'s.

    A patron with no category and a copy on no shelf pass None; who passes
    what is `borrower_terms`. Every door reads this rather than a row, so the
    order and the fallback have one spelling: `_precedence`.
    """
    rows = _keyed(db, category_id, collection_id)
    item = _first(rows, _precedence(category_id, collection_id))
    limits = _first(rows, _precedence(category_id, None))
    return replace(
        limits[1],
        loan_period_days=item[1].loan_period_days,
        renewals_allowed=item[1].renewals_allowed,
        renew_not_before_days=item[1].renew_not_before_days,
    )


def item_terms(
    db: Session, category_id: int | None, collection_id: int | None
) -> tuple[RuleKey | None, Rule]:
    """The item half for one key and the key it came from, None for
    `DEFAULT_RULE`: what the terms screen shows a key without a row of its own."""
    return _first(_keyed(db, category_id, collection_id), _precedence(category_id, collection_id))


def _keyed(db: Session, category_id: int | None, collection_id: int | None) -> dict[RuleKey, LoanRule]:
    """The rows any key of this pair's two orders names, in one statement."""
    category = LoanRule.category_id.is_(None) | (LoanRule.category_id == category_id)
    shelf = LoanRule.collection_id.is_(None) | (LoanRule.collection_id == collection_id)
    rows = db.scalars(select(LoanRule).where(category, shelf))
    return {(row.category_id, row.collection_id): row for row in rows}


def _precedence(category_id: int | None, collection_id: int | None) -> list[RuleKey]:
    """The keys in the order the item half asks them, each once. **The
    collection before the category** (owner, Q192). With no collection it is
    the borrower half's order; with no category the first is the second."""
    keys: list[RuleKey] = [
        (category_id, collection_id),
        (None, collection_id),
        (category_id, None),
        (None, None),
    ]
    return list(dict.fromkeys(keys))


def _first(rows: dict[RuleKey, LoanRule], order: list[RuleKey]) -> tuple[RuleKey | None, Rule]:
    found = next((key for key in order if key in rows), None)
    return (None, DEFAULT_RULE) if found is None else (found, _as_rule(rows[found]))


def _as_rule(row: LoanRule) -> Rule:
    return Rule(
        loan_period_days=row.loan_period_days,
        renewals_allowed=row.renewals_allowed,
        max_concurrent_loans=row.max_concurrent_loans,
        max_open_requests=row.max_open_requests,
        pickup_hold_days=row.pickup_hold_days,
        renew_not_before_days=row.renew_not_before_days,
        hard_due_on=row.hard_due_on,
        overdue_block_at=row.overdue_block_at,
        suspension_days_per_late_day=row.suspension_days_per_late_day,
        suspension_max_days=row.suspension_max_days,
        auto_renews=row.auto_renews,
    )


def own_terms(db: Session, category_id: int | None, collection_id: int | None = None) -> Rule | None:
    """The terms this key opted in to, or None where it falls back."""
    row = _row(db, category_id, collection_id)
    return None if row is None else _as_rule(row)


def keyed_by_collection(db: Session) -> list[LoanRule]:
    """Every row naming a collection, a collection's own and the cells, by id."""
    return list(db.scalars(select(LoanRule).where(LoanRule.collection_id.is_not(None)).order_by(LoanRule.id)))


def borrower_terms(
    db: Session, patron_id: int | None, user_id: int | None, *, collection_id: int | None
) -> Rule | None:
    """The terms a loan to this borrower of a copy filed in `collection_id`
    follows, as they stand now: a patron id or a user id, the other None. None
    where the loan follows no terms.

    * **A patron**: in library mode, `terms_for` their category and the copy's
      collection. **The default alone in a household**, whatever the patron
      or the shelf carries: a library switched back keeps its patrons'
      categories and its shelves' terms, and a household can neither see nor
      edit either, so lending under them there would follow a row its admin
      cannot reach.
    * **A member or an admin**: in library mode, `terms_for` the category
      `member_category` names and the copy's collection. **None in a
      household**, where members lend to each other and a limit or a filled
      due date would be a regression (design section 3).
    * **A typed name**: None.
    """
    if not settings_store.library_mode(db):
        return None if patron_id is None else terms_for(db, None)
    if patron_id is not None:
        return terms_for(db, _patron_category(db, patron_id), collection_id)
    if user_id is not None:
        return terms_for(db, member_category(db), collection_id)
    return None


@dataclass(frozen=True)
class Restriction:
    """A block in force on a patron's borrowing (ticket 851, owner Q390).

    `kind` is a stored block's `PatronBlockKind`, or `overdue` for the
    computed overdue count block. `ends_on` is the last day it holds, null
    until lifted or, for the overdue block, until a loan comes back.
    `message` is what staff gave the patron to read, null for none.
    """

    kind: str
    ends_on: date | None
    message: str | None


#: The `kind` of the computed block at the overdue count.
OVERDUE_BLOCK: Final = "overdue"


def restriction(db: Session, patron_id: int, now: datetime) -> Restriction | None:
    """The block stopping this patron borrowing at `now`, else None.

    **A stored block first**, the one reaching furthest when several hold,
    since it is the one the patron must wait out; **then the overdue count**:
    at or past their category's `overdue_block_at` (Q390), off where the
    terms name none. Computed at every read, so it ends the moment a book
    comes back, with nothing to lift. The fee block is not one of these: the
    desk asks before passing it (`fees.at_the_limit`), and this refuses.
    """
    return stored_block(db, patron_id, now) or _overdue_block(db, patron_id, now)


def blocks_of(db: Session, patron_id: int) -> list[PatronBlock]:
    """Every stored block on this patron, ended ones included, newest first."""
    return list(
        db.scalars(
            select(PatronBlock)
            .where(PatronBlock.patron_id == patron_id)
            .order_by(PatronBlock.placed_at.desc(), PatronBlock.id.desc())
        )
    )


def block_holds(block: PatronBlock, today: date) -> bool:
    """Whether a stored block holds on `today`, the library's date: through its last day, unless lifted.

    A lift ends it at once whatever its last day (Q407). **The SQL form is
    `lending._blocks_holding`**, which the hold queue's skip reads; change the
    two together, or a copy is set aside for a patron the desk then refuses.
    """
    if block.lifted_at is not None:
        return False
    return block.ends_on is None or block.ends_on >= today


def stored_block(db: Session, patron_id: int, now: datetime) -> Restriction | None:
    """The stored block holding at `now`, the one reaching furthest, else None.

    **What refuses a new hold or request** (Q408) as well as a lend: a manual
    block or a suspension. The overdue count and the fee block refuse at the
    lend only.
    """
    today = library_today(db, now)
    holding = [block for block in blocks_of(db, patron_id) if block_holds(block, today)]
    if not holding:
        return None
    furthest = max(holding, key=_reach)
    return Restriction(kind=str(furthest.kind), ends_on=furthest.ends_on, message=furthest.message)


def _reach(block: PatronBlock) -> tuple[bool, date, int]:
    """How far a block reaches: until lifted beyond any date, then by its last day, then the newest."""
    return (block.ends_on is None, block.ends_on or date.min, block.id)


def _overdue_block(db: Session, patron_id: int, now: datetime) -> Restriction | None:
    # The borrower half, which no shelf sets, so the key with no collection.
    terms = borrower_terms(db, patron_id, None, collection_id=None)
    limit = None if terms is None else terms.overdue_block_at
    if limit is None or lending.overdue_loans_held_by(db, patron_id, now) < limit:
        return None
    return Restriction(kind=OVERDUE_BLOCK, ends_on=None, message=None)


#: A suspension's reason, which names no book: the title would show past the
#: viewer's Shelf on the record, and would outlive retention and a patron's
#: forgetting mark, since a block stays until it is removed. The record's
#: blocks box reads these two shapes back and words them in the viewer's
#: language (`LATE_REASON` and `LOST_REASON` in the frontend's `BlocksBox.tsx`);
#: the admin's export carries them as written. **Reword both sides together**:
#: each tests its own spelling, so a change here alone turns every record's line
#: into raw English with no test red.
SUSPENSION_LATE: Final = "Days late: {late}. Due: {due}."
SUSPENSION_LOST: Final = "Declared lost."


def suspend(
    db: Session, loan: Loan, now: datetime, until: datetime | None = None, *, lost: bool = False
) -> PatronBlock | None:
    """Suspend this loan's patron for its late days up to `until`, or `now`
    when none is given, where their category's terms suspend (owner, Q394
    of ticket 858), and answer the suspension written; else None. Flushed,
    not committed.

    **Called beside `fees.freeze`**: at a return, where `until` is the day a
    dated return says the book came back (ticket 852); before a renewal,
    which moves the due date past the late days so far (owner, Q411); and at
    a declare lost, by hand or by the ticker, with `lost`, which suspends to
    the cap however late the loan is (owner, Q412). **Never both a fee and a
    suspension**: a loan stamped with a fee rule pays and is not suspended,
    and `fees.stamp` stamps none where the terms suspend. Charging is stamped
    at the lend and suspending is read now, so a category switched while a
    loan is out moves it one way only: a loan lent under fees and returned
    under suspending terms pays, and one lent without a fee rule (fees off,
    or suspending terms) and returned after its category switched to fees
    owes neither. A reading room loan is not suspended, as it is not charged.

    The days late are whole calendar dates in the library's zone after the
    due date, closed days counted, to the claim where the borrower claimed
    it back (`fees.late_until`). The suspension is a `PatronBlock` of kind
    `suspension` running from today, the days late times the rate, at most
    the cap. A suspension already holding longer is not extended: the patron
    waits out whichever reaches furthest (`stored_block`).
    """
    terms = _suspending_terms(db, loan)
    if terms is None or loan.loaned_to_patron_id is None:
        return None
    cap = terms.suspension_max_days or 0
    if lost:
        return _place(db, loan.loaned_to_patron_id, cap, SUSPENSION_LOST, now)
    if loan.due_at is None:
        return None
    late, due = _late_days(db, loan, loan.due_at, until, now)
    if late < 1:
        return None
    days = min(late * (terms.suspension_days_per_late_day or 0), cap)
    reason = SUSPENSION_LATE.format(late=late, due=due.isoformat())
    return _place(db, loan.loaned_to_patron_id, days, reason, now)


def _late_days(
    db: Session, loan: Loan, due_at: datetime, until: datetime | None, now: datetime
) -> tuple[int, date]:
    """`suspend`'s days late and the due date they count from, both as dates
    in the library's zone; held apart so `suspend` stays under CRAP 10."""
    zone = fees.zone(db) or UTC
    due = fees.local_date(due_at, zone)
    late = (fees.local_date(fees.late_until(loan, until or now), zone) - due).days
    return late, due


def _place(db: Session, patron_id: int, days: int, reason: str, now: datetime) -> PatronBlock:
    """A suspension of `patron_id` for `days` from today, flushed."""
    block = PatronBlock(
        patron_id=patron_id,
        kind=PatronBlockKind.SUSPENSION,
        reason=reason,
        ends_on=library_today(db, now) + timedelta(days=days - 1),
        placed_at=now,
    )
    db.add(block)
    db.flush()
    return block


def _suspending_terms(db: Session, loan: Loan) -> Rule | None:
    """The borrower's terms where they suspend this loan's late return, else
    None: a patron's loan in library mode, stamped with no fee rule, out of
    the building."""
    if loan.fee_rule_id is not None or loan.in_building or not settings_store.library_mode(db):
        return None
    # The borrower half, which no shelf sets, so the key with no collection.
    terms = borrower_terms(db, loan.loaned_to_patron_id, None, collection_id=None)
    return terms if terms is not None and terms.suspends else None


#: Why a patron may not ask for a title now, as `may_file` answers it: a card
#: past its `expires_on`, a stored block holding, fees at the block, a copy of
#: the title out to them, at the request limit, or already holding a live
#: request for the title.
RequestRefusal = Literal[
    "card_expired",
    "patron_blocked",
    "fee_blocked",
    "already_has_it",
    "request_limit",
    "already_requested",
]


def may_file(db: Session, patron_id: int, instance_id: int, now: datetime) -> RequestRefusal | None:
    """Whether this patron may ask for a copy of this title at `now`; the refusal, else None.

    **One function for every door a patron asks through** (design 2 of ticket
    825, section 8): the signed in request here, the card typed at a Lectern
    later. **The card first**: an expired card, one a stored block holds
    (`stored_block`, Q408) and one at the fee block are
    refused, as section 6 lists them beside the limit, so a request never
    takes a copy off the shelf that the desk would refuse at collection.
    **Then a title out to them**: a copy on loan to the patron is refused
    `already_has_it` whether or not another is in, so the ask never puts a
    second copy aside where `lending.place_hold` would refuse a place.
    **Then the count**: one live request per title, and no more live requests
    than the patron's terms allow (`request_limit`), none where they name
    none. A live request is a live
    pickup holding a copy for them, whichever door filed it
    (`lending.live_pickups_for`), so a lapsed one counts no more, **or a
    waiting hold**, their place in the title's queue
    (`lending.open_requests_of`). The caller holds the patron's row first, so
    two requests at once count each other on Postgres.
    """
    return (
        _card_refusal(db, patron_id, now)
        or _out_to_them(db, patron_id, instance_id)
        or _count_refusal(db, patron_id, instance_id, now)
    )


def _card_refusal(db: Session, patron_id: int, now: datetime) -> RequestRefusal | None:
    """Why the card itself refuses a request, else None.

    `card_expired` past its last day where the library is, `patron_blocked`
    under a stored block (Q408), `fee_blocked` at the fee block.
    """
    if _card_expired(db, patron_id, now):
        return "card_expired"
    if stored_block(db, patron_id, now) is not None:
        return "patron_blocked"
    return "fee_blocked" if fees.at_the_limit(db, patron_id) else None


def _card_expired(db: Session, patron_id: int, now: datetime) -> bool:
    """Whether the patron's card is past its last day where the library is:
    the one reading a request and the automatic renewal share."""
    expires_on = db.scalar(select(Patron.expires_on).where(Patron.id == patron_id))
    return expires_on is not None and expires_on < library_today(db, now)


def _out_to_them(db: Session, patron_id: int, instance_id: int) -> RequestRefusal | None:
    """`already_has_it` where a copy of this title the public sees is on loan to the patron, else None.

    Over the public copies, as `withdraw_request` reads them: a loan of a
    private copy is not the public title's to know, as `lending.place_hold`
    reads only the copies a hold could bind. Without it a patron with the
    title out has a second copy put aside whenever one is in.
    """
    copies = Shelf.seen_by_the_public(db).where(Book.instance_id == instance_id).select(Book.id).all()
    loans = lending.Loans.open_on(db, [row.id for row in copies]).values()
    return "already_has_it" if any(loan.loaned_to_patron_id == patron_id for loan in loans) else None


def library_today(db: Session, now: datetime) -> date:
    """The date at naive UTC `now` where the library is, or in UTC where it names no zone."""
    zone = fees.zone(db)
    return now.date() if zone is None else now.replace(tzinfo=UTC).astimezone(zone).date()


def _count_refusal(db: Session, patron_id: int, instance_id: int, now: datetime) -> RequestRefusal | None:
    """`already_requested` or `request_limit` from the patron's live pickups and waiting holds, else None.

    **A waiting hold is a request** (ticket 843, design section 3): it is the
    patron in the title's queue, so a second ask for the title is refused as
    one, and it counts against the limit as a copy put aside does
    (`lending.open_requests_of`).
    """
    live = lending.live_pickups_for(db, patron_id, now)
    asked = instance_id in _titles_of(db, [pickup.book_id for pickup in live])
    if asked or lending.waits_for(db, patron_id, instance_id, now):
        return "already_requested"
    at_the_limit = lending.at_the_request_limit(db, patron_id, request_limit(db, patron_id), now)
    return "request_limit" if at_the_limit else None


def request_limit(db: Session, patron_id: int) -> lending.RequestLimit:
    """How many live requests this patron may hold: their terms' `max_open_requests`, None for none.

    **Every request door reads the figure here** (ticket 841, phase 5), and
    `lending.Placing` takes nothing else: the patron's own at home or at a
    Lectern and the card typed at one, through `may_file` and `file_request`, the
    desk's through `routers/loans._placing`, so no two doors can hold one
    patron to two figures. **A request names a title, not a copy**, so no
    shelf's terms apply to it.
    """
    terms = borrower_terms(db, patron_id, None, collection_id=None)
    return lending.RequestLimit(None if terms is None else terms.max_open_requests)


def withdraw_request(db: Session, patron_id: int, instance_id: int, now: datetime) -> int:
    """Cancel the patron's own live request for this title, releasing its copy; how many closed. Flushed.

    The patron's bound on what `may_file` lets them hold: a request they no
    longer want frees its copy at once rather than waiting on the inbox. Read
    through the public Shelf, as `copy_to_put_aside` chose the copy. **Their
    place in the title's queue too** (ticket 843), since the same ask placed
    it where no copy was in.
    """
    copies = Shelf.seen_by_the_public(db).where(Book.instance_id == instance_id).select(Book.id).all()
    released = lending.cancel_for_patron(db, patron_id, [row.id for row in copies], now)
    return released + lending.withdraw_hold(db, patron_id, instance_id, now)


#: Why a request was not filed: `may_file`'s refusals, `not_holdable` for a
#: title no copy of which may be lent, and `no_copy_in` where a copy or a place
#: was taken by another request at the same moment.
FilingRefusal = RequestRefusal | Literal["not_holdable", "no_copy_in"]


def _hold_refusal(code: str) -> FilingRefusal:
    """A refusal of `lending.place_hold` a filing can meet, as `file_request` words it.

    The limit is worded as `may_file` words it, which counted it first under
    the same lock. Waiting already is the title asked for. **Indexed, never
    read with a default**: a code missing here is an error a test sees, where
    a default would word it as some other refusal. **Built at the call, not
    at import**: `lending` imports this module through `notifications`, so
    its names do not exist yet while this one loads.
    """
    worded: dict[str, FilingRefusal] = {
        lending.NOT_HOLDABLE: "not_holdable",
        lending.ALREADY_HAS_IT: "already_has_it",
        lending.ALREADY_WAITING: "already_requested",
        lending.REQUEST_LIMIT: "request_limit",
    }
    return worded[code]


#: How many copies one request tries, in shelf order, before it joins the
#: queue: the first may be taken by another request while this one waits on
#: its hold, and the next in is then as good. Two, so a request never walks a shelf.
_CHOICES: Final = 2


@dataclass(frozen=True)
class Door:
    """The door a request came through, as its pickup and its place in a queue record it."""

    pickup: PickupSource
    hold: HoldSource


#: A signed in patron, at home or at a Lectern (Q33, Q51).
PATRON_DOOR: Final = Door(PickupSource.PATRON, HoldSource.PATRON)
#: A card number typed at a Lectern (Q131).
LECTERN_DOOR: Final = Door(PickupSource.LECTERN, HoldSource.LECTERN)


def file_request(
    db: Session, patron_id: int, instance_id: int, door: Door, now: datetime
) -> Pickup | Hold | FilingRefusal:
    """File a patron's request for a title: a copy put aside, else their place in its queue, else why not.

    **One filing for every door a patron asks through**, so the signed in
    request and the card typed at a Lectern meet one rule. The patron's row is
    held first (`fees.hold_patron`), so two requests at once count each other
    on Postgres, then `may_file` counts. The copy is the first in by shelf
    (`copy_to_put_aside`), held after the patron's row, the order every lend
    takes them in; **where every copy is out the patron joins the title's
    queue** (ticket 843, Q179). A filing is flushed and the caller's to commit;
    a refusal has rolled the session back, **leaving only the count of an ask
    refused at the request limit** (`_count_a_limit_hit`), which the caller
    commits with its answer.
    """
    fees.hold_patron(db, patron_id)
    refusal = may_file(db, patron_id, instance_id, now)
    filed = _filed(db, patron_id, instance_id, door, now) if refusal is None else refusal
    if isinstance(filed, str):
        db.rollback()
        _count_a_limit_hit(db, filed, door, now)
    return filed


#: The one refusal REQ8 counts. Typed as a `RequestRefusal`, so a rename there
#: fails mypy here; a bare string would silently stop the count.
_AT_THE_LIMIT: Final[RequestRefusal] = "request_limit"


def _count_a_limit_hit(db: Session, refusal: str, door: Door, now: datetime) -> None:
    """Keep the count of an ask refused at the patron's request limit, by door. Does not commit.

    The caller rolled back, and its route answers next, so the commit that
    follows keeps this and nothing else the ask wrote (design REQ8).
    """
    if refusal == _AT_THE_LIMIT:
        lending.count_limit_hit(db, door.hold, now)


def _filed(
    db: Session, patron_id: int, instance_id: int, door: Door, now: datetime
) -> Pickup | Hold | FilingRefusal:
    """A copy put aside, else a place in the queue, flushed; or the refusal the filing met.

    **Every `IntegrityError` reads as a copy or a place taken at the same
    moment**: `uq_pickups_one_live_per_book` refuses the second of two pickups
    racing for one copy on SQLite, where the hold takes no lock. The failed
    flush leaves the session nothing to try a second copy or a queue with.
    """
    try:
        pickup = _first_copy_put_aside(db, patron_id, instance_id, door, now)
        return pickup or lending.place_hold(db, instance_id, _placing(db, patron_id, door), now)
    except IntegrityError:
        return "no_copy_in"
    except lending.HoldRefused as refused:
        return _hold_refusal(refused.code)


def _first_copy_put_aside(
    db: Session, patron_id: int, instance_id: int, door: Door, now: datetime
) -> Pickup | None:
    """Up to `_CHOICES` copies in shelf order, each held then put aside, passing over one taken meanwhile.

    On Postgres a second request for the same copy waits on the first's hold
    (`database.hold_book_ceilings`), then rereads it out
    (`lending.put_aside_for_patron`) and tries the next copy in rather than
    refusing. A copy deleted while this waited holds nothing and is passed over too.
    """
    taken: list[int] = []
    for _ in range(_CHOICES):
        copy = copy_to_put_aside(db, instance_id, now, passing=taken)
        if copy is None:
            return None
        held = hold_book_ceilings(db, copy.id)
        pickup = lending.put_aside_for_patron(db, copy.id, patron_id, now, door.pickup) if held else None
        if pickup is not None:
            return pickup
        taken.append(copy.id)
    return None


def _placing(db: Session, patron_id: int, door: Door) -> lending.Placing:
    """The patron's place in a queue by this door, **under their figure** (`request_limit`).

    `may_file` counted it already under the same row lock, so the count agrees
    and refuses nothing new: `lending.Placing` takes no place without one.
    """
    return lending.Placing(
        patron_id=patron_id,
        source=door.hold,
        pickup_source=door.pickup,
        placed_by_user_id=None,
        limit=request_limit(db, patron_id),
    )


def refuse_typed_request(
    db: Session, patron_id: int, title: str, refusal: FilingRefusal, now: datetime
) -> RefusedRequest:
    """Keep a card typed at a Lectern that filed nothing, for its holder and the desk (Q291).

    After `file_request`'s refusal, whose rollback this follows; flushed and
    the caller's to commit. The signed in door keeps none: its patron reads
    the refusal on the screen they asked from.
    """
    row = RefusedRequest(
        patron_id=patron_id, title=title, reason=RefusedRequestReason(refusal), refused_at=now
    )
    db.add(row)
    db.flush()
    log_on_commit(
        db,
        logger,
        "Refused a typed card request",
        "request.refused",
        refused_id=row.id,
        patron_id=patron_id,
        reason=refusal,
    )
    return row


def refused_requests(db: Session, patron_id: int) -> list[RefusedRequest]:
    """The patron's refused typed card requests, newest first, as the loan retention keeps them."""
    return list(
        db.scalars(
            select(RefusedRequest)
            .where(RefusedRequest.patron_id == patron_id)
            .order_by(RefusedRequest.refused_at.desc(), RefusedRequest.id.desc())
        )
    )


def _titles_of(db: Session, book_ids: list[int]) -> set[int]:
    """The titles these copies are of, read through the public Shelf; empty for no copies."""
    if not book_ids:
        return set()
    rows = Shelf.seen_by_the_public(db).where(Book.id.in_(book_ids)).select(Book.instance_id).all()
    return {row.instance_id for row in rows}


def copy_to_put_aside(
    db: Session, instance_id: int, now: datetime, passing: Collection[int] = ()
) -> Book | None:
    """The copy of this title a patron's request puts aside: the first in, by shelf, that a patron may borrow.

    **Bound at request time** (pickup design, section 1), so the fetcher has a
    shelf to walk to. A held copy (`shelf.held_copies_of`, the one answer to
    "is it in" a reader sees), not out at `now` (`lending.unavailable_on`), in
    shelf order: its place, then its id. **Only a copy a patron's collection
    would end in a loan**: not a file, not a copy the library does not lend or
    keeps reserved, restricted or for approval, since an approval copy waits on
    an admin rather than a fetcher (Q96). **A copy that may go home before a
    reading room one** (`lending.home_first`, ticket 848): a reading room copy
    is offered only where no other copy is in, and is lent for the day once
    collected. None where no copy qualifies.
    `passing` names copies to pass over, as one just taken by another request.
    """
    held = sorted(held_copies_of(db, [instance_id]), key=lambda copy: (copy.location or "", copy.id))
    out = lending.unavailable_on(db, [copy.id for copy in held], now)
    candidates = [copy.id for copy in held if copy.id not in out and copy.id not in passing]
    if not candidates:
        return None
    books = {book.id: book for book in Shelf.seen_by_the_public(db).where(Book.id.in_(candidates)).all()}
    borrowable = [books[i] for i in candidates if i in books and _a_patron_may_borrow(books[i])]
    return next(iter(lending.home_first(borrowable)), None)


def _a_patron_may_borrow(book: Book) -> bool:
    """Whether a lend of this copy to a patron passes with no admin's word and no acknowledgement."""
    if lending.is_requested_not_lent(book) or book.lending == LendingWillingness.NEVER:
        return False
    return not (lending.is_reserved(book) or lending.is_restricted(book) or lending.needs_approval(book))


#: How many copies a Not found tries before it gives up passing a pickup on:
#: each it tries was read in and was taken meanwhile by another request.
_PASS_ON_TRIES: Final = 3


def not_found(db: Session, pickup: Pickup, now: datetime, by_user_id: int) -> Pickup | None:
    """Close a pickup as not found and pass it to the next copy in; the new pickup, else None. Flushed.

    **The next copy in by shelf** (Q102), as the request door binds one
    (`copy_to_put_aside`), held before it is put aside. **An approval's
    pickup is not passed on**: an admin approved that copy, and another one
    would be an approval nobody gave. Where none is passed, a hold the
    pickup filled waits again at its old place (`lending.release_hold`), so
    the next copy back reaches that patron first.
    """
    lending.not_found(db, pickup, now, by_user_id)
    passed = None if pickup.source == PickupSource.APPROVAL else _pass_on(db, pickup, now)
    if passed is None:
        lending.release_hold(db, [pickup], now)
    return passed


def _pass_on(db: Session, closed: Pickup, now: datetime) -> Pickup | None:
    """`closed`'s pickup filed on the first copy still in once held, passing over the one not found."""
    passing = [closed.book_id]
    for _ in range(_PASS_ON_TRIES):
        copy = copy_to_put_aside(db, closed.book.instance_id, now, passing=passing)
        if copy is None:
            return None
        passed = lending.pass_on(db, closed, copy.id, now) if hold_book_ceilings(db, copy.id) else None
        if passed is not None:
            return passed
        passing.append(copy.id)
    return None


def put_back(db: Session, pickup: Pickup, now: datetime) -> Pickup | None:
    """Close a copy's put back task, then put it aside for its queue; the pickup filed, else None. Flushed.

    **The copy meets the queue before it goes to the shelf** (843 design,
    section 2): where a patron waits, `lending.capture` files their pickup on
    it and the desk keeps it in hand for them. **Held before the task is
    read**, as a lend holds its copy before it reads whether it is out, so a
    loan racing the put back cannot also pass. `lending.PickupRefused` where
    there is nothing to put back, having filed nothing.
    """
    hold_book_ceilings(db, pickup.book_id)
    lending.put_back(db, pickup, now)
    return lending.capture(db, pickup.book, now, library_today=library_today(db, now))


def hold_days(db: Session, pickup: Pickup) -> int:
    """How many days `pickup`'s copy waits on the counter once ready: its borrower's terms (owner, Q103).

    `borrower_terms` for a patron or a member, read now and fixed into
    `expires_at` by the caller; the default terms for a typed name, which
    follows none.
    """
    terms = borrower_terms(
        db, pickup.loaned_to_patron_id, pickup.loaned_to_user_id, collection_id=pickup.book.collection_id
    )
    return (terms or terms_for(db, None)).pickup_hold_days


def ready_until(db: Session, ready_at: datetime, days: int) -> datetime:
    """When a copy made ready at `ready_at` lapses: closing time on the last day, moved off closed days.

    **The last day is `days` on, where the library is, or the first open day
    after it** (Q103), so a hold never lapses over a closed weekend; it runs
    to that day's last closing time. Where no hours or no zone are stored, or
    in a household, to the end of the plain day in the library's zone, else
    UTC. Naive UTC in and out, as `Pickup.expires_at` holds it.
    """
    zone = fees.zone(db) or UTC
    last = _local_date(ready_at, zone) + timedelta(days=days)
    calendar = _calendar(db)
    closes = None if calendar is None else _closing_time(calendar[0], last)
    if closes is None:
        local = datetime.combine(last + timedelta(days=1), time(), tzinfo=zone)
    else:
        local = datetime.combine(closes[0], closes[1], tzinfo=zone)
    return local.astimezone(UTC).replace(tzinfo=None)


def _closing_time(hours: OpeningHours, day: date) -> tuple[date, time] | None:
    """The first open day from `day` on and when its last span closes, or None where none is near."""
    open_day = first_open_day(day, hours.closed_on)
    if open_day is None:
        return None
    return open_day, time.fromisoformat(hours.spans_on(open_day)[-1].closes)


def fallback_terms(db: Session, collection_id: int | None) -> Rule:
    """The terms a loan following none (`borrower_terms` None) renews and is
    approved under: the copy's shelf with no category in library mode, the
    default alone in a household, as a patron there reads."""
    return terms_for(db, None, collection_id if settings_store.library_mode(db) else None)


def _patron_category(db: Session, patron_id: int) -> int | None:
    return db.scalar(select(Patron.category_id).where(Patron.id == patron_id))


def member_category(db: Session) -> int | None:
    """The category members and admins borrow under in library mode, or None
    for the default terms. A stored value that is not an id reads as None."""
    stored = settings_store.get_raw(db, SettingKey.MEMBER_LOAN_CATEGORY).strip()
    return int(stored) if stored.isascii() and stored.isdecimal() else None


def name_member_category(db: Session, category_id: int | None) -> None:
    """Name the category members and admins borrow under, None for the default.
    The caller has refused an unknown or a retired category. Commits."""
    stored = None if category_id is None else str(category_id)
    settings_store.set_value(db, SettingKey.MEMBER_LOAN_CATEGORY, stored)


def set_rule(
    db: Session, new: Rule, category_id: int | None = None, collection_id: int | None = None
) -> None:
    """Replace the terms for one key, None being the default on either side.
    Writes the key's one row, creating it the first time. A key naming a
    collection carries no limits (`ck_loan_rules_shelf_sets_no_limits`), so
    the caller passes None for both, for the hard due date and for the
    overdue block. Does not commit."""
    row = _row(db, category_id, collection_id)
    if row is None:
        row = LoanRule(category_id=category_id, collection_id=collection_id)
        db.add(row)
    row.loan_period_days = new.loan_period_days
    row.renewals_allowed = new.renewals_allowed
    row.max_concurrent_loans = new.max_concurrent_loans
    row.max_open_requests = new.max_open_requests
    row.pickup_hold_days = new.pickup_hold_days
    row.renew_not_before_days = new.renew_not_before_days
    row.hard_due_on = new.hard_due_on
    row.overdue_block_at = new.overdue_block_at
    row.suspension_days_per_late_day = new.suspension_days_per_late_day
    row.suspension_max_days = new.suspension_max_days
    row.auto_renews = new.auto_renews


def remove_terms(db: Session, category_id: int | None, collection_id: int | None = None) -> None:
    """Return one key to what it falls back to by deleting its row. Does not commit."""
    row = _row(db, category_id, collection_id)
    if row is not None:
        db.delete(row)


def category_gone(db: Session, category_id: int) -> None:
    """Delete every row naming a category being retired, its cells included,
    in the retirement's transaction. Does not commit."""
    db.execute(delete(LoanRule).where(LoanRule.category_id == category_id))


def collection_gone(db: Session, collection_id: int) -> None:
    """Delete every row naming a collection being deleted, in the delete's
    transaction: `loan_rules.collection_id` deletes nothing by itself, so
    without this the collection's delete fails on the foreign key. Its copies
    then read the category half. Does not commit."""
    db.execute(delete(LoanRule).where(LoanRule.collection_id == collection_id))


def _row(db: Session, category_id: int | None, collection_id: int | None) -> LoanRule | None:
    # The session does not autoflush (`database.SessionLocal`), so a row set
    # earlier in this transaction is flushed before it is looked for. Without
    # it a second `set_rule` for one key adds a second row and `remove_terms`
    # misses the first.
    db.flush()
    return _keyed(db, category_id, collection_id).get((category_id, collection_id))


def due_at(db: Session, issued: datetime, current: Rule) -> datetime | None:
    """When a loan issued at the desk at `issued` is due, or None for no due
    date: the loan period on, then onto an open day (`on_an_open_day`), then
    no later than the hard due date (`capped`)."""
    if current.loan_period_days is None:
        return None
    return capped(db, on_an_open_day(db, issued + timedelta(days=current.loan_period_days)), current, issued)


def hard_due(db: Session, current: Rule, now: datetime) -> datetime | None:
    """The moment no due date issued at `now` under `current` passes: the
    library's last closing on its `hard_due_on`, else 23:59 there, local as
    `reading_room_due` reads it. **Where the hours close that day, the last
    open day before it** (`_last_open_day`), so no loan is made due on a day
    the library is shut: a hard due date shortens, never lengthens (owner, Q318).

    None where the terms set none, **and where the date's own moment is not
    after `now`**: a term that has ended caps no new loan, so a date left
    from last term lends nothing due in the past. Where only the last open
    day before it has passed, as at a lend on the closed days the term ends
    on, the date itself caps, since a cap already past would make the loan
    overdue at the desk. A loan already out reads `_held_cap`. Naive UTC."""
    term = _term(db, current)
    if term is None:
        return None
    end, shortened = term
    if end <= now:
        return None
    return shortened if shortened > now else end


def _term(db: Session, current: Rule) -> tuple[datetime, datetime] | None:
    """The hard due date's own end, the library's last closing on it else
    23:59 there, and the closing of the last open day on or before it, which
    is the end itself where no hours are stored; None where `current` sets
    none. Naive UTC, whatever the time now."""
    if current.hard_due_on is None:
        return None
    calendar = _calendar(db)
    end = _closing_moment(db, calendar, current.hard_due_on)
    if calendar is None:
        return end, end
    return end, _closing_moment(db, calendar, _last_open_day(current.hard_due_on, calendar[0].closed_on))


def _held_cap(db: Session, due: datetime | None, current: Rule, now: datetime) -> datetime | None:
    """The cap a loan already out and due at `due` keeps under `current`.

    **A loan due on or before the hard due date's own end, under the
    borrower's terms as they stand, keeps the closing of the date's last open
    day as its cap**, while that closing is after `now`. **Once it is not, the
    cap is that closing or `due`, whichever is earlier**, so the cap is never
    a moment both past and later than the loan's due date: renewing adds
    nothing and is flagged (`settle_due` holds why). Without it, a student who
    keeps a book past the end of term renews it a whole loan period past that
    end, or onto the passed end itself, still overdue. **A loan due after
    that end**, as one lent once the term ended, reads `hard_due` at `now`,
    so last term's date blocks nothing new. Naive UTC."""
    term = _term(db, current)
    if term is not None and due is not None and due <= term[0]:
        return term[1] if term[1] > now else min(term[1], due)
    return hard_due(db, current, now)


def at_hard_due_date(db: Session, loan: Loan, current: Rule | None, now: datetime) -> bool:
    """Whether `loan` is due at or past the cap it keeps (`_held_cap`), so a
    renewal would add nothing: the one reading the desk's answer and the
    patron's card share."""
    if current is None or loan.due_at is None:
        return False
    cap = _held_cap(db, loan.due_at, current, now)
    return cap is not None and loan.due_at >= cap


def typed_within_hard_due(
    db: Session, typed: datetime, held: datetime | None, current: Rule, now: datetime
) -> datetime | None:
    """A due date staff typed (ticket 857), held to the hard due date (owner,
    Q384): `typed` where it is no later than the cap, the cap where `typed`
    falls on the hard due date's own day in the library's zone, else None,
    which the caller refuses. **The day, not the moment**: a date picked on
    the term's last day arrives at its last second, after the closing the cap
    is. `held` is the loan's due date for an edit, None for a lend, so an edit
    keeps the cap a renewal would (`_held_cap`). Naive UTC in and out."""
    cap = _held_cap(db, held, current, now)
    if cap is None or typed <= cap:
        return typed
    day = _local_date(typed, fees.zone(db) or UTC)
    on_the_day = current.hard_due_on is not None and day <= current.hard_due_on
    return cap if on_the_day else None


def typed_before_today(db: Session, typed: datetime, now: datetime) -> bool:
    """Whether a due date staff typed (ticket 857) falls on a day before today
    in the library's zone, else UTC (owner, Q387), which every door refuses:
    a mistyped year would lend a copy, or move an open loan, a year overdue
    and charge the late days back to it. Today itself is a day, not a moment
    already past. Naive UTC in."""
    return _local_date(typed, fees.zone(db) or UTC) < library_today(db, now)


def _closing_moment(db: Session, calendar: tuple[OpeningHours, tzinfo] | None, day: date) -> datetime:
    """`_closing_on` that day in the library's zone, else UTC, as naive UTC."""
    closes = datetime.combine(day, _closing_on(calendar, day), tzinfo=fees.zone(db) or UTC)
    return closes.astimezone(UTC).replace(tzinfo=None)


@dataclass(frozen=True)
class BookDrop:
    """The days a desk return may be dated (ticket 852): `earliest` to
    `today`, in the library's zone, else UTC, and the one book drop mode
    starts on."""

    day: date
    earliest: date
    today: date


def book_drop(db: Session, now: datetime) -> BookDrop:
    """The window a desk return may be dated in, and the day book drop mode
    starts on: **the last open day before today** by the stored hours and
    closed days, where `_calendar` reads them, else yesterday (owner, Q391).
    A book in the drop came in after that day's closing at the earliest, so
    it is dated to the day it would have been taken in on. **Never before
    `BACKDATE_DAYS` back**, the furthest a return may be dated: a library
    closed a fortnight starts on the window's first day."""
    today = library_today(db, now)
    earliest = today - timedelta(days=BACKDATE_DAYS)
    calendar = _calendar(db)
    yesterday = today - timedelta(days=1)
    last = yesterday if calendar is None else _last_open_day(yesterday, calendar[0].closed_on)
    return BookDrop(day=max(last, earliest), earliest=earliest, today=today)


def returned_moment(db: Session, day: date, now: datetime) -> datetime | None:
    """The moment a desk return dated `day` came back, as naive UTC, or None
    where the day is outside `book_drop`'s window (owner, Q391).

    **Today is `now`**, an undated return. **An earlier day is its first
    moment** in the library's zone, else UTC, so a loan due on that day is
    back on time, as a book left in the drop that evening was. The caller
    holds it to the loan's own start, which a day's first moment may precede.
    """
    window = book_drop(db, now)
    if not window.earliest <= day <= window.today:
        return None
    if day == window.today:
        return now
    first = datetime.combine(day, time(), tzinfo=fees.zone(db) or UTC)
    return first.astimezone(UTC).replace(tzinfo=None)


def _last_open_day(day: date, closed: Callable[[date], bool]) -> date:
    """`day` when the library is open on it, else the last open day before
    it, within `OPEN_DAY_SEARCH_DAYS`; `day` itself when there is none that near."""
    for back in range(OPEN_DAY_SEARCH_DAYS + 1):
        candidate = day - timedelta(days=back)
        if not closed(candidate):
            return candidate
    return day


def renewal_wait(db: Session, current: Rule) -> lending.Wait | None:
    """`current`'s `renew_not_before_days` counted in the library's days, in
    its zone else UTC, as `library_today` reads the day; None for no wait.
    What both doors that renew and the patron's card pass `lending`."""
    days = current.renew_not_before_days
    return None if days is None else lending.Wait(days, fees.zone(db) or UTC)


def capped(db: Session, due: datetime, current: Rule, now: datetime) -> datetime:
    """`due`, shortened to `hard_due` where it would pass it (owner, Q318 of
    ticket 855): shortened, never refused. Naive UTC in and out."""
    return _no_later(due, hard_due(db, current, now))


def settle_due(db: Session, loan: Loan, current: Rule, now: datetime) -> Callable[[datetime], datetime]:
    """What a renewal of `loan` at `now` under `current` does to the due date
    it computed: onto an open day, then no later than the cap the loan keeps
    (`_held_cap`). `renew_under` passes it to `lending.extend` for every door, so
    none renews past a hard due date, before the date or after it.

    **A renewal never sets a due date that is not later than both `now` and
    the loan's current due date** (owner, Q318). Where the settled date would
    not be, the renewal changes nothing, spends no renewal, charges nothing
    twice, and is flagged at the hard due date on the card and the desk. It
    holds here because every cap `_held_cap` answers is either after `now` or
    no later than the due date, and the renewal starts from the later of the
    two: so the settled date is later than both, or no later than the due
    date, which `lending.renew` answers as no renewal. `at_hard_due_date`
    reads the same cap, so the flag and the no renewal cannot part. Both doors
    roll back the late fee they froze first where `lending.extend` answers
    False, since the due date it was frozen against stays and the return
    charges those days again."""
    cap = _held_cap(db, loan.due_at, current, now)
    return lambda due: _no_later(on_an_open_day(db, due), cap)


def _no_later(due: datetime, cap: datetime | None) -> datetime:
    return due if cap is None or due <= cap else cap


def renew_under(
    db: Session, loan: Loan, current: Rule, now: datetime, door: LoanDoor, *, by_user_id: int | None
) -> bool:
    """Renew `loan` under `current` at `door`, and whether it renewed: the one
    call every door that renews makes, the desk, the patron's card and the
    automatic renewal. Does not commit.

    `lending.extend` refuses a loan someone waits for (`lending.wanted`), one
    out of renewals or too soon (`renewal_wait`), raising `RenewalRefused`, and
    `settle_due` holds it to the hard due date: False where that left the due
    date as it was. A renewal stamps the terms the borrower renews under now
    (`fees.stamp`). `by_user_id` is the staff member renewing, for the staff
    action log (`lending.extend`), None where a patron or the automatic run
    renews. One home, so an argument the chain gains reaches every door.
    """
    renewed = lending.extend(
        db,
        loan,
        now,
        current.loan_period_days,
        current.renewals_allowed,
        settle_due(db, loan, current, now),
        wanted=lending.wanted(db, loan.book, now, library_today=library_today(db, now)),
        wait=renewal_wait(db, current),
        door=door,
        by_user_id=by_user_id,
    )
    if renewed:
        fees.stamp(db, loan, loan.book, suspends=current.suspends)
    return renewed


#: The codes an automatic renewal is refused with beyond `lending.renew`'s
#: own (ticket 854): a card past its last day and a patron the lifecycle
#: locked (owner, Q413), a block `restriction` finds, the fee block, and a
#: loan already due at its hard due date, where a renewal would add nothing.
AUTO_EXPIRED: Final = "card_expired"
AUTO_LOCKED: Final = "patron_locked"
AUTO_BLOCKED: Final = "patron_blocked"
AUTO_FEE_BLOCKED: Final = "fee_blocked"
AT_HARD_DUE_DATE: Final = "at_hard_due_date"


def auto_renewal_terms(db: Session, loan: Loan) -> Rule | None:
    """The terms a patron's `loan` renews by itself under, None where their
    category's terms leave the automatic renewal off (owner, Q393), the default.

    The borrower half switches it on, as a limit, and the copy's collection
    gives the period and the renewals, as at the desk (`borrower_terms`).
    **None outside library mode** (lead ruling): a household has no
    categories, and a default row left switched on from library mode would
    otherwise renew its loans unasked.
    """
    if not settings_store.library_mode(db):
        return None
    terms = borrower_terms(db, loan.loaned_to_patron_id, None, collection_id=loan.book.collection_id)
    return terms if terms is not None and terms.auto_renews else None


def auto_renews_anywhere(db: Session) -> bool:
    """Whether any terms switch the automatic renewal on: in library mode, a
    row naming no collection, the borrower half `auto_renewal_terms` reads it from."""
    if not settings_store.library_mode(db):
        return False
    on = select(LoanRule.id).where(LoanRule.collection_id.is_(None), LoanRule.auto_renews.is_(True))
    return db.scalar(on.limit(1)) is not None


def renew_by_itself(db: Session, loan: Loan, current: Rule, now: datetime) -> str | None:
    """Renew a patron's `loan` under `current` as the patron's own card would;
    None where it renewed, else the code it was refused with. Does not commit.

    **A renewal stamps the due date it was tried at** (`auto_renewal_tried_for`),
    the date the loan had, so the loan is tried again at its new due date.
    **Except a renewal the hard due date capped** (lead ruling): its new due
    date is stamped as tried, since another try there could only be refused,
    so one digest says renewed and nothing follows. **A refusal is not
    stamped here**: the run stamps it once its digest is delivered (owner,
    Q414), so a digest lost to a mail outage is written again next hour.

    **The hand renewal's chain, not a restatement of it** (`renew_under`). The
    card is read first, since it is about the patron, not the copy: a card
    past its last day (the reading a request makes) and a locked patron
    (owner, Q413), then a block, stored or by the overdue count
    (`restriction`), which never refuses a hand renewal (ticket 851): a hand
    renewal is the patron asking, this one the library acting unasked, and a
    blocked card is one the library wants to see at the desk. The fee block
    refuses it as it refuses the card's renewal. The patron may still renew by hand.
    """
    tried_at = loan.due_at
    refused = _refused_by_itself(db, loan, current, now)
    if refused is None:
        loan.auto_renewal_tried_for = loan.due_at if at_hard_due_date(db, loan, current, now) else tried_at
    return refused


def _refused_by_itself(db: Session, loan: Loan, current: Rule, now: datetime) -> str | None:
    # Every loan the run selects names a patron, so `or 0` only types it.
    patron_id = loan.loaned_to_patron_id or 0
    refused = _card_refuses_by_itself(db, patron_id, now)
    if refused is not None:
        return refused
    try:
        renewed = renew_under(db, loan, current, now, LoanDoor.AUTOMATIC, by_user_id=None)
    except lending.RenewalRefused as refusal:
        return refusal.code
    return None if renewed else AT_HARD_DUE_DATE


def _card_refuses_by_itself(db: Session, patron_id: int, now: datetime) -> str | None:
    """Why the patron's card refuses an automatic renewal, else None, in
    `renew_by_itself`'s order."""
    if _card_expired(db, patron_id, now):
        return AUTO_EXPIRED
    if locked(db, patron_id):
        return AUTO_LOCKED
    if restriction(db, patron_id, now) is not None:
        return AUTO_BLOCKED
    return AUTO_FEE_BLOCKED if fees.at_the_limit(db, patron_id) else None


def locked(db: Session, patron_id: int) -> bool:
    """Whether the patron lifecycle locked this patron (ticket 875): the web
    sign in and the door refuse them, only after the right password, and the
    automatic renewal refuses their loans (owner, Q413)."""
    return db.scalar(select(Patron.locked_at).where(Patron.id == patron_id)) is not None


#: When a reading room loan is due where the hours give no closing that is
#: still ahead: the day's last minute, local (owner, Q196 of ticket 848).
_LAST_MINUTE: Final = time(23, 59)


def reading_room_due(db: Session, now: datetime) -> datetime:
    """When a reading room loan issued at `now` is due: the library's last
    closing that day in its zone, else 23:59 local (owner, Q196 of ticket 848).

    **23:59 where the day is closed, where no hours are stored, in a household,
    and where the last closing has already passed**: staff may lend on a
    closed day or after hours. **And never before `now`**: a lend in the day's
    last minute is due as it is issued, not before, so no loan is overdue at
    the desk. **The hours are read only as `_calendar` reads them**, with the
    zone the library profile saves beside them (owner, Q239); with no zone
    stored, 23:59 UTC. **Never moved by `on_an_open_day`**: it is due today by definition.
    Naive UTC in and out, as `Loan.due_at` holds it.
    """
    zone = fees.zone(db)
    local = now.replace(tzinfo=UTC).astimezone(zone or UTC)
    due = datetime.combine(local.date(), _closing_on(_calendar(db), local.date()), tzinfo=local.tzinfo)
    if due <= local:
        due = datetime.combine(local.date(), _LAST_MINUTE, tzinfo=local.tzinfo)
    return max(due.astimezone(UTC).replace(tzinfo=None), now)


def _closing_on(calendar: tuple[OpeningHours, tzinfo] | None, day: date) -> time:
    """The calendar's last closing on `day`, or `_LAST_MINUTE` where it gives
    none: no calendar (`_calendar`), or a closed day."""
    closes = None if calendar is None else calendar[0].closing_on(day)
    return _LAST_MINUTE if closes is None else time.fromisoformat(closes)


def on_an_open_day(db: Session, due: datetime) -> datetime:
    """`due`, or where its date is a closed day the same hour on the next open
    one. Naive UTC in and out, as `Loan.due_at` holds it."""
    calendar = _calendar(db)
    if calendar is None:
        return due
    hours, zone = calendar
    return _onto_open_day(due, hours.closed_on, zone)


def move_off_closed_days(db: Session, admin: User, days: Collection[date], now: datetime) -> int:
    """Move each open loan this admin sees, due from `now` on and on one of
    `days` the library is closed, onto the next open day; how many moved.

    **Only a closed day moves a loan**, read from the hours as stored, so the
    closure form calls this after its save and a second call moves nothing.
    A loan already overdue keeps its date: moving it would cancel the fee it
    accrues. A date the lender typed moves like a computed one; a reading room
    loan never moves (`_due_on`). **A loan of a
    member's private copy keeps its date**, since the loans are read through
    the Shelf and the admin does not see it; the count answered leaves it out.
    **Never past the hard due date of the borrower's terms as they stand**
    (`_within_term`).
    Does not commit.
    """
    calendar = _calendar(db)
    if calendar is None:
        return 0
    hours, zone = calendar
    moved = 0
    for loan, due in _due_on(db, admin, {day for day in days if hours.closed_on(day)}, now, zone):
        later = _within_term(db, loan, due, _onto_open_day(due, hours.closed_on, zone), now)
        if later != due:
            lending.reschedule(loan, later)
            moved += 1
    return moved


def _within_term(db: Session, loan: Loan, due: datetime, later: datetime, now: datetime) -> datetime:
    """`later`, the open day a closure moves `loan` to from `due`, held to
    the cap the loan keeps (`_held_cap`) under a hard due date: moved back to
    the last open day on or before the date, as the hours now read, rather
    than past it (owner, Q318). **The terms are the ones a renewal reads**,
    `fallback_terms` where `borrower_terms` answers None, as for a typed
    name, so a move never carries a loan past the date its renewal stops at.
    **`due` itself where that closing is not after `now`**, since a move into
    the past would make the loan overdue; it then stays on its closed day,
    inside the term. A loan due after the date's end moves as any other."""
    shelf = loan.book.collection_id
    current = borrower_terms(
        db, loan.loaned_to_patron_id, loan.loaned_to_user_id, collection_id=shelf
    ) or fallback_terms(db, shelf)
    term = _term(db, current)
    if term is None or due > term[0] or later <= term[1]:
        return later
    return term[1] if term[1] > now else due


def closed_days_due(db: Session, admin: User, now: datetime) -> list[date]:
    """The days from today on that the stored hours close by a dated exception
    or a closure (`OpeningHours.closed_apart_from_the_week`) and on which a
    loan out this admin sees is still due, in date order: what the hours form
    offers to move (`move_off_closed_days`).

    **Empty wherever no due date moves** (`_calendar`): a household, no hours,
    or no zone chosen, so the form never offers a move that could only answer
    0. A day drops out once its loans have moved, so the offer ends with the
    move. A day closed only by the week is not one: a due date computed since
    the hours were entered never lands on it. **The earliest `EXCEPTIONS_MAX`
    only**, the ceiling of the answer and of the move's request, since a long
    closure may hold more; the rest are offered once those have moved.
    """
    calendar = _calendar(db)
    if calendar is None:
        return []
    hours, zone = calendar
    ahead = hours.closed_apart_from_the_week(_local_date(now, zone))
    days = sorted({_local_date(due, zone) for _, due in _due_on(db, admin, ahead, now, zone)})
    return days[:EXCEPTIONS_MAX]


def _due_on(
    db: Session, admin: User, shut: set[date], now: datetime, zone: tzinfo
) -> list[tuple[Loan, datetime]]:
    """Each open loan this admin sees, due from `now` on and on one of `shut`
    as a date in `zone`, with its due date. **Through `lending.Loans.seen_by`**,
    so a loan of a member's private copy is neither offered nor moved. **Never
    a reading room loan** (`Loan.in_building`): it is due the day it was lent,
    whether the library opened that day or not."""
    if not shut:
        return []
    # A day wider each side, since a local date is at most a day off its UTC
    # one; the local date is what decides, below.
    start = max(now, datetime.combine(min(shut) - timedelta(days=1), time()))
    end = datetime.combine(max(shut) + timedelta(days=2), time())
    found = lending.Loans.seen_by(db, admin.id).open().due_within(start, end)
    return [
        (loan, loan.due_at)
        for loan in found
        if loan.due_at is not None and not loan.in_building and _local_date(loan.due_at, zone) in shut
    ]


def _calendar(db: Session) -> tuple[OpeningHours, tzinfo] | None:
    """The stored hours and the zone their dates are read in, or None where no
    due date moves: a household, no hours entered, or no zone chosen."""
    if not settings_store.library_mode(db):
        return None
    hours, zone = fees.stored_hours(db), fees.zone(db)
    if hours is None or zone is None:
        return None
    return hours, zone


def first_open_day(day: date, closed: Callable[[date], bool]) -> date | None:
    """`day` when the library is open on it, else the first open day after it,
    within `OPEN_DAY_SEARCH_DAYS`; None when there is none that near."""
    for ahead in range(OPEN_DAY_SEARCH_DAYS + 1):
        candidate = day + timedelta(days=ahead)
        if not closed(candidate):
            return candidate
    return None


def _local_date(moment: datetime, zone: tzinfo) -> date:
    return moment.replace(tzinfo=UTC).astimezone(zone).date()


def _onto_open_day(due: datetime, closed: Callable[[date], bool], zone: tzinfo) -> datetime:
    """`due` moved whole days onto the first open day, at the same wall clock
    time. **The plain date where none is found within `OPEN_DAY_SEARCH_DAYS`**,
    logged: a library closed every day has no open day to move to."""
    local = due.replace(tzinfo=UTC).astimezone(zone)
    found = first_open_day(local.date(), closed)
    if found is None:
        logger.warning(
            "No open day within %d days of a due date on %s; the due date stands.",
            OPEN_DAY_SEARCH_DAYS,
            local.date().isoformat(),
            extra=logs.event("due_date.not_moved", searched_days=OPEN_DAY_SEARCH_DAYS, due_on=local.date()),
        )
        return due
    moved = local + timedelta(days=(found - local.date()).days)
    return moved.astimezone(UTC).replace(tzinfo=None)


@dataclass(frozen=True)
class Retention:
    """How long a returned loan is kept, and whether pruning may run.

    `days` is None for "keep every loan". `chosen` is False while the mode's
    default reads. `confirmed` says an admin has applied a period, which is
    what lets `prune` delete anything: a mode's default never deletes.
    """

    days: int | None
    chosen: bool
    confirmed: bool


def retention(db: Session) -> Retention:
    """The retention in force.

    A stored value this release cannot read degrades to the mode's default
    rather than raising, as `settings_store.get_int` does: the ticker reads it,
    and a raise there would stop it.
    """
    confirmed = settings_store.get_bool(db, SettingKey.LOAN_RETENTION_CONFIRMED)
    raw = settings_store.get_raw(db, SettingKey.LOAN_RETENTION).strip()
    if raw == FOREVER:
        return Retention(days=None, chosen=True, confirmed=confirmed)
    if raw.isascii() and raw.isdigit() and 1 <= int(raw) <= RETENTION_MAX_DAYS:
        return Retention(days=int(raw), chosen=True, confirmed=confirmed)
    default = LIBRARY_RETENTION_DAYS if settings_store.library_mode(db) else None
    return Retention(days=default, chosen=False, confirmed=confirmed)


def removable(db: Session, days: int | None, now: datetime) -> int:
    """How many loans a retention of `days` would delete at `now`. None deletes none.

    The desk's returned loans and the file loans that ended, since `prune` deletes both.
    """
    if days is None:
        return 0
    cutoff = now - timedelta(days=days)
    return lending.count_closed_before(db, cutoff) + digital_loans.count_ended_before(db, cutoff)


class RetentionUnconfirmed(ValueError):
    """A period that deletes sooner, sent without the count it would delete."""

    def __init__(self, count: int) -> None:
        super().__init__(f"This retention period deletes {count} returned loans. Confirm the count.")
        self.count = count


def set_retention(db: Session, days: int | None, confirmed_count: int | None, now: datetime) -> None:
    """Keep returned loans for `days`, or for ever when None. Does not commit.

    **A period shorter than the one in force must carry the count it deletes**,
    read by the admin from `removable`, whenever that count is not zero: each
    such change is a moment history is lost (owner, 2026-11-23). A period that
    deletes nothing applies without one, so a first period of ten years cannot
    use up a confirmation the next one of a day needed. A count that no longer
    matches, because a loan crossed the cutoff in between, is refused with the
    new one.
    """
    if days is not None:
        _refuse_an_unread_loss(db, days, confirmed_count, now)
        settings_store.set_value(db, SettingKey.LOAN_RETENTION_CONFIRMED, "true")
    settings_store.set_value(db, SettingKey.LOAN_RETENTION, FOREVER if days is None else str(days))


def _refuse_an_unread_loss(db: Session, days: int, confirmed_count: int | None, now: datetime) -> None:
    """Raise `RetentionUnconfirmed` unless `days` deletes nothing sooner than now, or its count was read.

    **The period in force is the one pruning applies**, so an unconfirmed
    default is no period at all: it has deleted nothing, and the first period
    applied after it is the one that would.
    """
    current = retention(db)
    if current.confirmed and current.days is not None and days >= current.days:
        return
    count = removable(db, days, now)
    if count and confirmed_count != count:
        raise RetentionUnconfirmed(count)


def prune(db: Session, now: datetime) -> int:
    """Delete the returned loans the retention in force no longer keeps. Does not commit.

    The ledger goes with it: fees settled before the same cutoff, and their
    receipts, stop naming the patron (`fees.anonymise_settled_before`), so one
    period and one confirmation govern both. Returns the loans deleted, file
    loans among them.

    Nothing at all until an admin has applied a period, whatever the mode's
    default says, **save the staff action log**, which keeps its own twelve
    months whatever the loans' period (`staff_log.prune`, owner Q404).
    The ticker in `notifications.ticker` runs this on its schedule, and `POST
    /api/loans/circulation/prune` runs it now, as the overdue digest is run:
    one mechanism, not a second scheduler.

    **The file loans that ended go by the same period**
    (`digital_loans.prune_ended_before`): a member's history of borrowed files
    is loan history like any other.
    """
    # Before the return below, which stops a library keeping its loans for
    # ever: the log's twelve months hold there too.
    staff_log.prune(db, now)
    current = retention(db)
    if current.days is None or not current.confirmed:
        return 0
    cutoff = now - timedelta(days=current.days)
    fees.anonymise_settled_before(db, cutoff, now)
    # Closed holds go by the same period and count nowhere: the figure is the
    # loans the admin confirmed (`removable`).
    lending.prune_closed_holds_before(db, cutoff)
    # A typed card request refused is a reading interest with a name on it too.
    db.execute(
        delete(RefusedRequest)
        .where(RefusedRequest.refused_at < cutoff)
        .execution_options(synchronize_session=False)
    )
    # A notice mailed tells of a loan, so it goes by the loans' period.
    db.execute(
        delete(PatronMessage)
        .where(PatronMessage.sent_at < cutoff)
        .execution_options(synchronize_session=False)
    )
    return lending.prune_closed_before(db, cutoff) + digital_loans.prune_ended_before(db, cutoff)


# ── Lost loans (ticket 844) ───────────────────────────────────────────────────

#: The most loans one automatic declare closes: a library switching the delay
#: on over years of old loans spreads them over ticks rather than holding the
#: desk's write lock for all of them at once (design section 6).
LOST_BATCH: Final = 500


@dataclass(frozen=True)
class Typed:
    """The replacement an admin chose at a declare: an amount, or None for none."""

    chosen: fees.Replacement | None


def declare_lost(
    db: Session, loan: Loan, now: datetime, by_user_id: int | None, typed: Typed | None = None
) -> None:
    """Declare this open loan lost: freeze its overdue fee, or suspend the
    patron to the cap under suspending terms (owner, Q412), charge its loss,
    close it as lost and move its copy to lost. Flushed, not committed.

    **The one declare**, for the desk's `POST /api/loans/{id}/lost` and the
    ticker's `declare_overdue_lost` alike, so an automatic declare charges and
    records exactly what a hand one does. `typed` is the amount an admin
    chose; None charges the computed replacement (`fees.replacement_for`).
    `by_user_id` is None for the ticker.

    **Under `lending.hold_open`**, so a return racing it runs first or second,
    never beside it. **Charged before the close**: the close takes a patron who
    asked to be forgotten off the loan, and a charge after it would find nobody
    to name. Raises `lending.AlreadyClosed` for a loan that came back,
    `lending.OwnershipMoved` for a copy an edit moved meanwhile, and
    `fees.Conflict` for a typed amount nobody can owe.
    """
    lending.hold_open(db, loan)
    fees.freeze(db, loan, now)
    suspend(db, loan, now, lost=True)
    replacement = fees.replacement_for(db, loan) if typed is None else typed.chosen
    fees.charge_loss(db, loan, replacement, by_user_id, now)
    lending.close_as_lost(loan, now, by_user_id)
    lending.lose(db, loan.book, now, loan)


def lost_after_days(db: Session) -> int | None:
    """How many calendar days past due a patron's loan is declared lost by the
    ticker, or None for never (owner, Q188), and for a row no route could have
    written."""
    raw = settings_store.get_raw(db, SettingKey.LOST_AFTER_DAYS)
    if not (raw.isascii() and raw.isdigit()):
        return None
    days = int(raw)
    return days if 1 <= days <= LOST_AFTER_DAYS_MAX else None


def declare_overdue_lost(db: Session, now: datetime) -> int:
    """Declare lost every patron's loan `lost_after_days` calendar days past due
    in the library's zone, `LOST_BATCH` at most, and say how many. Commits each.

    The ticker runs it after the digest, and `POST /api/loans/lost/run` runs it
    now. **Each through `declare_lost`**, with the computed charge and nobody
    named as declaring it; no mail is sent, since the overdue mail stops by
    itself once the loan is closed. Which loans is `lending.to_declare_lost`'s.

    **One commit per loan**, so a loan returned or edited between the
    selection and its declare is rolled back alone and skipped, its fee and its
    log line with it, while the others stand. A second run finds the declared
    loans closed and declares nothing again. Nothing in a household, which
    keeps the stored delay but lends to no patron.
    """
    days = lost_after_days(db)
    if days is None or not settings_store.library_mode(db):
        return 0
    due_before = _lost_before(db, now, days)
    declared = 0
    for loan in lending.to_declare_lost(db, due_before, LOST_BATCH):
        declared += _declare_one(db, loan, now, due_before)
    return declared


def _lost_before(db: Session, now: datetime, days: int) -> datetime:
    """The naive UTC instant a loan due before is `days` calendar days late:
    the start, in the library's zone, of the day after the last due date that
    is. A late day is a date after the due date, as `fees.charge` counts one,
    in UTC where the library names no zone."""
    zone = fees.zone(db) or UTC
    first_too_recent = library_today(db, now) - timedelta(days=days - 1)
    return datetime.combine(first_too_recent, time(), zone).astimezone(UTC).replace(tzinfo=None)


def _declare_one(db: Session, loan: Loan, now: datetime, due_before: datetime) -> int:
    """Declare one loan and commit it, or roll it back and skip it: 1 or 0.

    **Held and read afresh before anything is written**, then declared only if
    the held row still meets `lending.to_declare_lost`'s terms: a claim, a
    renewal or a move to the reading room landing between the selection and
    this loan's turn in the batch would otherwise be declared and charged
    regardless. The desk's declare skips this check on purpose, since a claim
    may end by a declare (Q189); the ticker's must not. The copy's trash is not
    re-read: a lent copy cannot be trashed (Q229).
    """
    try:
        lending.hold_open(db, loan)
        if not _still_to_declare(loan, due_before):
            db.rollback()
            return 0
        declare_lost(db, loan, now, None)
    except lending.AlreadyClosed, lending.OwnershipMoved:
        db.rollback()
        return 0
    db.commit()
    return 1


def _still_to_declare(loan: Loan, due_before: datetime) -> bool:
    """Whether a held, refreshed loan still meets `lending.to_declare_lost`'s
    own terms on the loan row."""
    return (
        loan.claimed_returned_at is None
        and loan.loaned_to_patron_id is not None
        and not loan.in_building
        and loan.due_at is not None
        and loan.due_at < due_before
    )
