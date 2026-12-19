"""What a signed in patron reads of their own loans, and the one switch they set.

**Built field by field in `routers/patron.py`, never off a row**, so nothing
the desk reads about a patron or a copy is one `model_validate` away: no email,
phone, address or card number, no fee category (ticket 841), no shelf or
location of a copy. `tests/routers/test_patron.py` sweeps every model served
under `/api/patron` for those names.
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel

from enums import FeeKind, FeePer, PaymentMethod, RefusedRequestReason
from schemas.common import UtcDateTime


class PatronCardLoanOut(BaseModel):
    """One loan on a patron's card, open or back.

    `title` and `author` are null for a copy since removed from the catalogue,
    which the card names "a removed item" with its dates. `renewals_left` is
    what the loan rule still allows on this loan, 0 when it gives no loan
    period; null on a loan that is back. `in_building` marks a loan lent
    for the day in the reading room (ticket 848), which is never renewed: what
    the loan was, not where the copy stands.

    `lost_at` is set on a loan closed as lost, at the instant `returned_at`
    carries, so the card says lost and never back. `claimed_returned_at` is set
    on an open loan the patron told the desk came back (ticket 844). **The
    dates alone, never who declared or recorded either, nor where a
    replacement charge's figure came from** (844 design section 8).

    `renewable_from` is when an open loan may first be renewed, where its
    rule waits until a number of days before the due date and that moment is
    still ahead (`lending.renewable_from`); null otherwise (ticket 855).

    `at_hard_due_date` is true on an open loan already due at its terms'
    hard due date (`circulation.hard_due`): a renewal could add nothing, so
    the card offers none (ticket 855).
    """

    id: int
    title: str | None
    author: str | None
    loaned_at: UtcDateTime
    due_at: UtcDateTime | None
    returned_at: UtcDateTime | None
    overdue: bool
    renewals_left: int | None
    in_building: bool
    lost_at: UtcDateTime | None = None
    claimed_returned_at: UtcDateTime | None = None
    renewable_from: UtcDateTime | None = None
    at_hard_due_date: bool = False


class RefusedRequestOut(BaseModel):
    """A card typed at a Lectern that filed nothing, as its holder and the desk read it (Q291).

    **The day, the title and why, and nothing else**: never which Lectern,
    never what was typed beyond the title. `refusal` is the code the signed in
    request's 409 carries for the same refusal; not `reason`, which a card
    never carries (`NEVER_ON_A_CARD` in `tests/routers/test_patron.py`).
    `title` is null on the staff record for a title the viewer's Shelf does
    not show, and never on the patron's own card.
    """

    title: str | None
    refusal: RefusedRequestReason
    refused_at: UtcDateTime


class PaidByAnotherOut(BaseModel):
    """A payment another person brought to the desk for this patron (Q161).

    **The amount and the day, and the payer only where they agreed to be
    named**: never the member who took it, nor which fees it settled, so the
    line tells the patron the hatch was used and no more.

    `currency_exponent` is the currency's decimals by ISO 4217: the browser's
    own table differs for some codes, and would tell the patron a multiple
    of the amount.
    """

    currency: str
    currency_exponent: int
    amount_minor: int
    paid_at: UtcDateTime
    payer_name: str | None


class PatronNotices(BaseModel):
    """Which courtesy mails the patron takes (ticket 878): each on until turned off.

    Pickups covers both the ready mail and the reminder before a copy goes
    back; the overdue notice and the account mails have no switch.
    `wants_auto_renewal` is no mail but the patron's opt out of the automatic
    renewal (ticket 854, Q393), chosen with them on the same screen.
    """

    wants_pickup_mail: bool
    wants_due_soon_mail: bool
    wants_expiry_mail: bool
    wants_auto_renewal: bool


class RestrictionOut(BaseModel):
    """The block stopping a patron borrowing now (ticket 851, owner Q390):
    `circulation.Restriction`.

    `kind` is `manual` or `suspension` for a stored block and `overdue` for
    the overdue count; `ends_on` is its last day, null until lifted or until a
    loan comes back; `message` is what staff gave the patron to read. **Never
    the reason staff gave**, which is theirs, nor the overdue figure.
    """

    kind: Literal["manual", "suspension", "overdue"]
    ends_on: date | None
    message: str | None


class PatronCardOut(BaseModel):
    """A patron's loans: those out, and those back that the library still keeps.

    `history` is the newest `routers.patron.CARD_LOANS_MAX` returns, of
    `history_total`, as far back as `history_days` (null: as far as any loan
    is kept). Empty while the patron asks to be forgotten.

    `loan_limit` and `request_limit` are the patron's own terms as they stand
    now: how many loans and how many open requests the card may hold at once,
    null for no limit. The figures alone, never which category set them
    (owner, Q144 of ticket 841).

    `refused_requests` is every request made with this card at a Lectern that
    filed nothing, newest first, as the loan retention keeps them (Q291).

    `paid_by_others` is every payment another person brought to the desk for
    this patron, newest first, a voided one left out (Q161).

    `restriction` is the block stopping them borrowing, null for none, read
    at sign in so the card says it before the desk does.

    `auto_renews` is whether their terms renew a loan by itself before it
    falls due (ticket 854, Q393), so the card offers the opt out only where
    there is something to opt out of. Their own choice is in `notices`.
    """

    open: list[PatronCardLoanOut]
    history: list[PatronCardLoanOut]
    history_total: int
    history_days: int | None
    forgets_returned_loans: bool
    notices: PatronNotices
    loan_limit: int | None
    request_limit: int | None
    refused_requests: list[RefusedRequestOut]
    paid_by_others: list[PaidByAnotherOut]
    restriction: RestrictionOut | None
    auto_renews: bool = False


class PatronHoldOut(BaseModel):
    """One title the patron waits for, as their Waiting list shows it (ticket 843).

    **Their own place as a number and nothing else of the queue** (owner,
    question 4 of the 843 round): no count behind them, no other patron.
    `not_wanted_after` and `suspended_until` are the patron's own dates, null
    where none is set; a suspended hold keeps its place.
    """

    id: int
    title: str
    author: str | None
    placed_at: UtcDateTime
    position: int
    not_wanted_after: date | None
    suspended_until: date | None


class PatronHoldDates(BaseModel):
    """The two dates on a hold, set by its patron or an admin, each null for none (ticket 843, Q202, Q204).

    `suspended_until` passes the hold over at capture until that day, its
    place kept. `not_wanted_after` is the last day the patron still wants the
    title; the hold ends the day after, and a date already past is refused,
    as is a pause running past it.
    Both are written as sent, so a field left out clears its date.
    """

    suspended_until: date | None = None
    not_wanted_after: date | None = None


class PatronHoldsOut(BaseModel):
    """The titles the patron waits for, first placed first. A filled hold is its pickup, not listed."""

    waiting: list[PatronHoldOut]


class PatronListedOut(BaseModel):
    """One title on the patron's own private list (ticket 886): what it is and when they kept it.

    **The title and author alone**, never which copy named it or where one
    stands. Named whatever became of its copies since, as a hold is.
    """

    id: int
    title: str
    author: str | None
    added_at: UtcDateTime


class PatronListOut(BaseModel):
    """The titles on the patron's own private list, the latest kept first."""

    titles: list[PatronListedOut]


class PatronForgetting(BaseModel):
    """The patron's "forget my returned loans" switch, as they set it."""

    forgets_returned_loans: bool


class PatronFeeOut(BaseModel):
    """One fee on the patron's own record, with what has been paid and forgiven on it (ticket 831).

    `title` is the copy the fee is for: null for a fee naming no loan, such as
    the yearly card fee or a hand charge, for a copy since removed, and for a
    settled fee on a loan the patron asked to be forgotten. **Never who
    charged, took or waived, and never a hand charge's reason** (831 design
    section 8): those are written about the patron, and the record is read at
    a Lectern in a public room. `refund_due_minor` is a found copy's money
    still due back.
    """

    id: int
    kind: FeeKind
    title: str | None
    currency: str
    amount_minor: int
    paid_minor: int
    forgiven_minor: int
    owed_minor: int
    late_days: int | None
    charged_days: int | None
    charged_at: UtcDateTime
    refund_due_minor: int


class PatronFeeTermsOut(BaseModel):
    """What a late loan is charged, as its stamped rule's effects alone.

    **Never the category or the shelf the rule is keyed by** (owner, Q144):
    the patron learns what applies, never the library's label for them.
    `amount_minor` per `per`, after `grace_days`, up to `cap_minor`; a free
    rule's amount is null.
    """

    amount_minor: int | None
    per: FeePer | None
    grace_days: int | None
    cap_minor: int | None
    skips_closed_days: bool


class PatronLateLoanOut(BaseModel):
    """One open loan past its due date, and what it would owe if it came back now.

    `so_far_minor` is computed and never stored: the fee is written at the
    return or the renewal, and may differ by the days between. Null `title`
    for a copy since removed.
    """

    loan_id: int
    title: str | None
    due_at: UtcDateTime
    so_far_minor: int
    terms: PatronFeeTermsOut


class PatronReceiptLineOut(BaseModel):
    """What one payment put toward one fee."""

    fee_id: int
    amount_minor: int


class PatronReceiptOut(BaseModel):
    """One payment the patron made, newest first. Never who took it or why one was voided."""

    id: int
    currency: str
    total_minor: int
    method: PaymentMethod
    taken_at: UtcDateTime
    voided_at: UtcDateTime | None
    lines: list[PatronReceiptLineOut]


class PatronRefundOut(BaseModel):
    """Money the library gave back on a found copy's replacement. Never who gave it."""

    id: int
    fee_id: int
    currency: str
    amount_minor: int
    method: PaymentMethod
    given_at: UtcDateTime
    voided_at: UtcDateTime | None


class PatronOwnFeesOut(BaseModel):
    """The patron's own money with the library, as their record and a Lectern show it (ticket 831).

    `owed_minor` is what is left of every fee; `late` is each open late loan's
    estimate, which `owed_minor` never counts. `blocked` says the balance is
    at the library's limit, so a renewal and a request are refused until the
    desk is seen; the limit itself is never told. `currency` and
    `currency_exponent` are the library's, null where none is set. Receipts
    and refunds reach back as far as the ledger keeps them by name.
    """

    currency: str | None
    currency_exponent: int | None
    owed_minor: int
    blocked: bool
    fees: list[PatronFeeOut]
    late: list[PatronLateLoanOut]
    receipts: list[PatronReceiptOut]
    refunds: list[PatronRefundOut]


class PatronGuaranteedOut(BaseModel):
    """One patron the signed in patron answers for (ticket 885, owner Q403):
    their first name, their open loans and their open fees.

    **Nothing else of them**: no loan history, holds, list, contact, card or
    receipts, and no switch. The guarantor answers for the debt and the books
    out, which is what the owner gave them, and a child's reading past that is
    the child's own. `owed_minor` is what is left of every fee listed. No patron id: the
    primary key is never shown (`models.Patron`), so the screen keys a row on
    its place in the list.
    """

    name: str
    loans: list[PatronCardLoanOut]
    fees: list[PatronFeeOut]
    owed_minor: int


class PatronGuaranteedListOut(BaseModel):
    """Everyone the signed in patron answers for, by surname; empty for a patron
    who answers for nobody. `currency` and `currency_exponent` are the
    library's, null where none is set."""

    currency: str | None
    currency_exponent: int | None
    guaranteed: list[PatronGuaranteedOut]
