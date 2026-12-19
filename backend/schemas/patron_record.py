"""The staff record of one patron, its notes, and the admin's export of a patron.

**The record is the desk's column** (Q132): what a member in library mode and
an admin both read. It carries the card's last four and **no contact field at
all**, so contact cannot reach a member by a route that forgets to null it;
an admin reads contact and the full card on `PatronOut`, and every fee line
on the ledger. **Notes are on the record and in the export, nowhere else**
(Q133): no other schema has a field a note could be put in.
"""

from datetime import date
from typing import Annotated, Final, Literal

from pydantic import AfterValidator, BaseModel, Field

from enums import (
    CodeDelivery,
    FeeKind,
    HoldSource,
    HoldState,
    LoanRequestStatus,
    PatronBlockKind,
    PatronCodePurpose,
    PatronMessageKind,
    PaymentMethod,
    PickupSource,
    PickupState,
    SettlementKind,
)
from models import PATRON_BLOCK_TEXT_MAX, PATRON_NOTE_MAX
from patron_data import LEFT_OUT_LINES
from schemas.common import UtcDateTime
from schemas.desk import DeskCopyOut, DeskLendIn
from schemas.loan import HeldForOut, LoanRequestOut
from schemas.patron import PatronOut
from schemas.patron_card import PaidByAnotherOut, RefusedRequestOut, RestrictionOut
from schemas.purchase_suggestion import OwnSuggestionOut
from schemas.record_report import ExportRecordReportOut


def _a_note(value: str) -> str:
    """The text trimmed at both ends, refused where nothing is left."""
    text = value.strip()
    if not text:
        raise ValueError("A note may not be blank.")
    return text


class PatronNoteIn(BaseModel):
    """A note written at the desk, or an admin's correction of one."""

    body: Annotated[str, Field(min_length=1, max_length=PATRON_NOTE_MAX), AfterValidator(_a_note)]


class PatronNoteOut(BaseModel):
    """One staff note, with who wrote it and when."""

    id: int
    body: str
    #: The member who wrote it, by username.
    written_by: str
    written_at: UtcDateTime
    #: When an admin last changed the text; null while it is as written.
    edited_at: UtcDateTime | None = None


def _a_reason(value: str) -> str:
    """The reason trimmed at both ends, refused where nothing is left."""
    text = value.strip()
    if not text:
        raise ValueError("A block needs a reason.")
    return text


def _a_message(value: str | None) -> str | None:
    """The message trimmed at both ends, null where nothing is left."""
    text = (value or "").strip()
    return text or None


class PatronBlockIn(BaseModel):
    """A block staff place at the record (ticket 851): why, what the patron
    reads, and the last day it holds, null until lifted. A last day before
    the library's today is a 422: that block would never hold."""

    reason: Annotated[str, Field(min_length=1, max_length=PATRON_BLOCK_TEXT_MAX), AfterValidator(_a_reason)]
    message: Annotated[str | None, Field(max_length=PATRON_BLOCK_TEXT_MAX), AfterValidator(_a_message)] = None
    ends_on: date | None = None


class PatronBlockOut(BaseModel):
    """One stored block on the record, ended ones included, with who placed it and who lifted it."""

    id: int
    kind: PatronBlockKind
    reason: str
    message: str | None
    ends_on: date | None
    #: Whether it still holds today, in the library's zone.
    holds: bool
    #: The member who placed it, by username; null for a suspension and once they are gone.
    placed_by: str | None
    placed_at: UtcDateTime
    #: When staff lifted it (Q407), null while it was not; a lifted block holds no more.
    lifted_at: UtcDateTime | None
    #: The member who lifted it, by username; null when not lifted and once they are gone.
    lifted_by: str | None


class RecordLoanOut(BaseModel):
    """One loan on the record, open or returned.

    **`title` and `book_id` are null together for a copy the viewer may not
    see** (Q132): the row says the patron had a copy, and its dates, and not
    which. `in_building` marks a reading room loan (ticket 848), and is false
    on such a row, which names no shelf either.
    """

    id: int
    book_id: int | None = None
    title: str | None = None
    loaned_at: UtcDateTime
    due_at: UtcDateTime | None = None
    returned_at: UtcDateTime | None = None
    #: Set on a loan closed as lost (ticket 844): `returned_at` carries the same
    #: instant, and this is what tells the history to say lost, not back.
    lost_at: UtcDateTime | None = None
    #: Set on an open loan the borrower says came back (ticket 844).
    claimed_returned_at: UtcDateTime | None = None
    overdue: bool = False
    in_building: bool = False


class RecordFeeOut(BaseModel):
    """One fee with something still owed on it, as the desk collects it."""

    id: int
    kind: FeeKind
    owed_minor: int
    charged_at: UtcDateTime
    #: The book it was charged on, titled as the record's loans are; null for a
    #: hand charge, a copy the viewer may not see, or a loan retention removed.
    title: str | None = None


class PatronMessageOut(BaseModel):
    """One mail sent to the patron that the mail server accepted (ticket 891, owner Q353).

    Which mail and when, and nothing else: `models.PatronMessage` says why.
    """

    kind: PatronMessageKind
    sent_at: UtcDateTime


class PatronRecordOut(BaseModel):
    """One patron as staff at the desk read them: a member in library mode, or an admin."""

    id: int
    surname: str
    given_names: str | None = None
    preferred_name: str | None = None
    card_last_four: str
    expires_on: date | None = None
    #: Whether staff may renew the registration for a year with no fee
    #: (`fees.free_renewal_refused`, ticket 877): an end within `CARD_FEE_DUE_DAYS`
    #: or passed, no card fee charged and none unsettled.
    renews_free: bool
    #: The category's name, null for none; and the fee mark, so the desk knows
    #: why nothing is owed. Both null in a household, where fees do not exist.
    category: str | None = None
    fee_exempt: bool | None = None
    #: Whether the patron has an account of their own. An admin reads the rest
    #: of it on `PatronOut.account`.
    has_account: bool
    open_loans: list[RecordLoanOut]
    #: The returned loans retention still keeps, newest first, at most
    #: `HISTORY_SHOWN` of them; `history_more` says that more are kept.
    history: list[RecordLoanOut]
    history_more: bool
    #: What is left on every fee, in `currency`: the fees' own, else the
    #: library's, and null only where the library has none.
    currency: str | None = None
    owed_minor: int
    #: Whether the balance reaches the fee block, so the desk asks before the next loan.
    blocks_lending: bool
    open_fees: list[RecordFeeOut]
    #: The block stopping the patron borrowing now, stored or computed, null
    #: for none (ticket 851); `blocks` is every stored one, ended ones included.
    restriction: RestrictionOut | None
    blocks: list[PatronBlockOut]
    notes: list[PatronNoteOut]
    #: The requests made with the card at a Lectern that filed nothing, newest
    #: first, as the patron reads them on My card (Q291).
    refused_requests: list[RefusedRequestOut]
    #: The payments another person brought to the desk for the patron, newest
    #: first, as the patron reads them on My card (Q161). Empty to a member:
    #: receipts are the patron's history, an admin's (Q132).
    paid_by_others: list[PaidByAnotherOut]
    #: The mails sent to the patron that retention keeps, newest first, at
    #: most `HISTORY_SHOWN` of them; `messages_more` says that more are kept.
    messages: list[PatronMessageOut]
    messages_more: bool


#: The most returned loans, and the most mails sent, the record lists. The export carries every one.
HISTORY_SHOWN: Final = 100


class RecordScanIn(DeskLendIn):
    """A code scanned on one patron's record: a copy to lend or return, or another card."""

    #: An admin's lend of a copy put aside for another reader, which cancels
    #: that pickup with a trace (owner, Q106 of ticket 825). Refused 403 to a member.
    acknowledge_held_for_another: bool = False


class AccruedFeeOut(BaseModel):
    """The fee a return on the record just wrote, for the desk's popup (Q136).

    On the record, and on a member's phone holding the patron (Q348), since
    the member there may see what is owed: the counter's own desk, a
    station's included, shows no money. `patron_id` is whom the popup's
    payment is for, which a holding phone is told nowhere else."""

    fee_id: int
    patron_id: int
    amount_minor: int
    #: What the patron owes now, this fee included, in `currency`.
    owed_minor: int
    currency: str


class RecordScanOut(BaseModel):
    """What a scan on the record did.

    `returned` closed this patron's loan on the copy, and `fee` is what the
    return charged, if anything; `held` is a return a waiting patron's queue
    took, as at the desk. `lent` lent the copy to this patron. `requested`
    lent nothing and filed `request`, as the desk's checkout of an approval
    copy by a member does. `choose` acted on nothing: several copies fit, and
    the desk sends again with the `book_id` picked. `switch` acted on
    nothing: the code was another card, and `patron_id` is whose record to
    open. `pickup_cancelled`: an admin's lend cancelled a pickup for another.
    """

    outcome: Literal["returned", "held", "lent", "requested", "choose", "switch"]
    copies: list[DeskCopyOut]
    request: LoanRequestOut | None = None
    held: HeldForOut | None = None
    fee: AccruedFeeOut | None = None
    patron_id: int | None = None
    pickup_cancelled: bool = False


#: The longest code or hold secret a desk hold route reads; both are far shorter.
DESK_HOLD_SECRET_MAX: Final = 64


class DeskHoldCodeOut(BaseModel):
    """A desk hold code for one patron (Q137), shown on their record as a QR code.

    Spent once, by the first phone or station to send it before
    `expires_at`.
    """

    code: str
    expires_at: UtcDateTime


class DeskHoldIn(BaseModel):
    """A desk hold code a phone or station read off a patron's record."""

    code: str = Field(max_length=DESK_HOLD_SECRET_MAX)


class DeskHoldOut(BaseModel):
    """The hold a spent code gave this device: sent with every scan, and ended at `expires_at`.

    Each scan under the hold moves its end to ten minutes from that scan
    (Q347). Nothing naming the patron, since the device's screen may face the
    queue.
    """

    hold: str
    expires_at: UtcDateTime


class HeldScanIn(RecordScanIn):
    """A scan on a device holding a patron: the record's scan, with the device's hold."""

    hold: str = Field(max_length=DESK_HOLD_SECRET_MAX)


class ExportSettlementOut(BaseModel):
    """One part of a fee settled: paid on a receipt, waived, or written off at erasure."""

    kind: SettlementKind
    amount_minor: int
    at: UtcDateTime
    #: Who took the payment or waived it, by username; null for a write off.
    by: str | None = None
    #: Why it was waived; null for a payment and a write off.
    reason: str | None = None
    #: The receipt a payment was taken on.
    receipt_id: int | None = None


class ExportFeeOut(BaseModel):
    """One fee in the export, settled or not, with every settlement made on it."""

    id: int
    kind: FeeKind
    currency: str
    amount_minor: int
    owed_minor: int
    late_days: int | None = None
    charged_days: int | None = None
    charged_at: UtcDateTime
    reason: str | None = None
    title: str | None = None
    settlements: list[ExportSettlementOut]


class ExportReceiptOut(BaseModel):
    """One receipt the patron was given, voided ones included; the receipt number is `id`.
    What it paid on each fee is under that fee's `settlements`. `for_another` marks money
    another person brought for the patron, `payer_name` naming them where they agreed."""

    id: int
    currency: str
    total_minor: int
    method: PaymentMethod
    taken_at: UtcDateTime
    taken_by: str
    at_station: bool
    voided_at: UtcDateTime | None = None
    voided_by: str | None = None
    void_reason: str | None = None
    for_another: bool = False
    payer_name: str | None = None


class ExportRefundOut(BaseModel):
    """One refund the patron was given on a found copy's replacement, voided ones
    included; the refund's number is `id` and its fee is `fee_id`."""

    id: int
    fee_id: int
    currency: str
    amount_minor: int
    method: PaymentMethod
    given_at: UtcDateTime
    given_by: str
    at_station: bool
    voided_at: UtcDateTime | None = None
    voided_by: str | None = None
    void_reason: str | None = None


class ExportSessionOut(BaseModel):
    """One sign in to the patron's own account, as kept until `patron_access.purge`
    removes it. Never its token."""

    started_at: UtcDateTime
    last_seen_at: UtcDateTime
    ended_at: UtcDateTime | None = None
    #: The Lectern it was opened at; null from home.
    device_id: int | None = None


class ExportCodeOut(BaseModel):
    """One invite or reset code issued to the patron, as kept until
    `patron_access.purge` removes it. Never the code or its digest."""

    purpose: PatronCodePurpose
    delivery: CodeDelivery
    created_at: UtcDateTime
    expires_at: UtcDateTime
    used_at: UtcDateTime | None = None
    #: The admin who issued it, by username; null for a reset the patron asked for.
    issued_by: str | None = None


class ExportRequestOut(BaseModel):
    """One loan request filed for the patron, in the export, titled whoever owns the copy (Q238)."""

    id: int
    title: str | None = None
    requested_at: UtcDateTime
    status: LoanRequestStatus
    due_at: UtcDateTime | None = None
    decided_at: UtcDateTime | None = None


class ExportPickupOut(BaseModel):
    """One copy put aside for the patron, live or closed, in the export.

    Titled whoever owns the copy, as the patron's own loans are (Q234): the
    hold was theirs. `state` is as stored, so a `ready` row past `expires_at`
    reads `ready` until a write stores `lapsed`.
    """

    id: int
    title: str | None = None
    source: PickupSource
    state: PickupState
    requested_at: UtcDateTime
    ready_at: UtcDateTime | None = None
    expires_at: UtcDateTime | None = None
    closed_at: UtcDateTime | None = None
    #: Who closed it, by username; null where nobody at the desk did.
    closed_by: str | None = None
    #: When a copy that lapsed or was cancelled at the counter went back to its shelf.
    put_back_at: UtcDateTime | None = None
    #: The admin who put it aside past the patron's limit (Q145), by username.
    over_limit_by: str | None = None
    #: The loan collection issued; null until collected, or once retention removed it.
    loan_id: int | None = None


class ExportHoldOut(BaseModel):
    """One place the patron held in a title's queue, waiting or closed, in the export.

    Titled whoever owns the copies, as their loans are (Q234). `state` is as
    stored, so a `waiting` row past `not_wanted_after` reads `waiting` until a
    write stores `expired`. Its place in the queue is computed, never kept, so
    it is not here.
    """

    id: int
    title: str | None = None
    source: HoldSource
    state: HoldState
    placed_at: UtcDateTime
    #: Who placed it at the desk, by username; null for the patron's own.
    placed_by: str | None = None
    #: The admin who placed it past the patron's limit (Q145), by username.
    over_limit_by: str | None = None
    not_wanted_after: date | None = None
    suspended_until: date | None = None
    closed_at: UtcDateTime | None = None
    #: Who closed it, by username; null where the patron or nobody did.
    closed_by: str | None = None
    #: The pickup a copy coming in filed for it; null until filled.
    pickup_id: int | None = None


class ExportListedOut(BaseModel):
    """One title on the patron's own private list, in the export (ticket 886).

    Titled whoever owns the copies, as a hold is (Q234): the patron named it
    through a public copy.
    """

    id: int
    title: str
    author: str | None = None
    added_at: UtcDateTime


#: What the export leaves out, and why, written into every file so that the
#: admin answering an access request knows what else to say. **Each line names
#: a field or table that exists.** A table's line is its `TRANSIENT`
#: declaration's in `patron_data.PATRON_TABLES`, which also says that every
#: other table about a patron is a field of the export.
LEFT_OUT: Final = (
    "Secrets: the account's password hash, each code's digest and each payment's request key. "
    "A session's token is never stored. None of them says anything about the patron, and each "
    "would let its holder act as the patron or the desk.",
    "Failed sign ins: they are counted under a digest of the name typed, never under a patron, "
    "so none can be found for one patron, and each count lapses on its own.",
    "Loans, fees, receipts and refunds no longer linked to the patron: the retention period or an "
    "erasure removed the loans and cleared the patron from the fees, receipts and refunds.",
    "Which loan request a pickup was filed from: the request is listed under `requests` with its "
    "own dates, and the link is the desk's bookkeeping, saying nothing the two rows do not.",
    *LEFT_OUT_LINES,
    "The notice stamps: a loan's `patron_notified_at`, `due_soon_notified_at` and "
    "`auto_renewal_tried_for`, a pickup's "
    "`patron_notified_at` and `lapsing_notified_at`, and the registration's `expiry_notified_on`, "
    "when each notice reached the patron or, for the last, passed over one with no address. They are "
    "the mailer's bookkeeping, so one notice goes once, and say only that a mail went out about a "
    "loan, a pickup or an end the file lists already.",
    "In `record`, `open_loans` lists only the copies the exporting admin may see; `loans` lists every loan.",
    "In `record`, the guarantor in `guaranteed_by` and each patron in `guarantees` are named without "
    "their card number: the card is theirs, and a whole number lends at a self service station.",
    "In `listed`, only the titles the public catalogue shows now, as the patron's own list does: an "
    "entry whose title it no longer shows, or every entry while it is unpublished, is kept but not named.",
)


class PatronExportOut(BaseModel):
    """What this application holds about one patron, for a right of access request (Q133).

    The register's record with its contact, account and waiting code; every
    loan retention keeps; every fee with its settlements, every receipt and
    refund, every loan request, pickup and hold, every title on their private
    list the public catalogue shows, and every typed card request
    refused; the account's sessions and codes, never a secret; the calendar
    years the patron borrowed in, which the statistics keep after the loans
    are gone; every mail sent to them (ticket 891); every report of a problem
    with a record not yet marked done (ticket 887); every title they suggested
    the library buy (ticket 879); every block on them, with its reason
    (ticket 851); and **every staff note**, which
    the patron never sees on a screen but may ask to read. A loan, a fee on
    one, a loan request, a pickup and a hold are titled even where the copy is
    another member's private book (Q234, Q238).
    `left_out` says in the file what is not here, and why.
    """

    exported_at: UtcDateTime
    record: PatronOut
    category: str | None = None
    loans: list[RecordLoanOut]
    fees: list[ExportFeeOut]
    receipts: list[ExportReceiptOut]
    refunds: list[ExportRefundOut]
    requests: list[ExportRequestOut]
    pickups: list[ExportPickupOut]
    holds: list[ExportHoldOut]
    #: The titles on the patron's own private list, the latest kept first.
    listed: list[ExportListedOut]
    refused_requests: list[RefusedRequestOut]
    sessions: list[ExportSessionOut]
    codes: list[ExportCodeOut]
    #: The calendar years, in the library's zone, the patron borrowed in at
    #: least once, oldest first: no copy, no date and no count is kept.
    borrower_years: list[int]
    notes: list[PatronNoteOut]
    #: Every block stored on the patron, ended ones included, with its reason (ticket 851).
    blocks: list[PatronBlockOut]
    #: Every mail sent to the patron that retention keeps, newest first.
    messages: list[PatronMessageOut]
    #: Every problem with a record the patron reported that staff have not yet
    #: marked done, oldest first (ticket 887): the patron's own words.
    record_reports: list[ExportRecordReportOut]
    #: Every title the patron suggested the library buy, with its state, the
    #: latest first (ticket 879): the patron's own words.
    purchase_suggestions: list[OwnSuggestionOut]
    left_out: list[str]
