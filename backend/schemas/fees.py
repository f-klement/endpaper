"""What an admin sends and reads about fees: the settings, the patron
categories, the overdue and card fee rules, and settling: payments, waivers, hand charges,
voids, receipts, refunds and the fee log. `routers/fees.py` serves them, admin only and
in library mode alone.

**Every amount is an integer of minor units** (`money.py`): the browser parses
what a person typed and formats what it reads, with the exponent
`FeeSettingsOut` sends beside the code.
"""

from datetime import date
from typing import Annotated, Self

from pydantic import AfterValidator, BaseModel, Field, model_validator

from enums import FeeKind, FeeLogEvent, FeePer, PaymentMethod, ReplacementSource
from models import (
    FEE_AMOUNT_MAX_MINOR,
    FEE_BLOCK_MAX_MINOR,
    FEE_CAP_MAX_MINOR,
    FEE_GRACE_DAYS_MAX,
    FEE_MAX_MINOR,
    PATRON_CATEGORY_NAME_MAX,
    PAYER_NAME_MAX,
    REQUEST_KEY_MAX,
    SETTLEMENT_REASON_MAX,
)
from money import EXPONENTS
from schemas.common import RowIdField, UtcDateTime, one_line_without_invisible_characters


def _a_currency(code: str) -> str:
    if code not in EXPONENTS:
        raise ValueError("Not an ISO 4217 currency this library may charge in.")
    return code


#: The longest delay before the ticker declares a loan lost, ten years (ticket 844).
LOST_AFTER_DAYS_MAX = 3650


class FeeSettingsIn(BaseModel):
    """The library wide fee settings, written whole.

    **Fees switch on only with a currency**, and with the library's time
    zone, which the library profile holds (`schemas.library.LibraryProfileIn`):
    a late day is a calendar date in the library. The route refuses the switch
    while none is stored. `block_at_minor` null is no limit.

    `lost_replacement_minor` is the replacement a lost copy with no price in
    the library's currency is charged, and `lost_processing_minor` the fee
    charged beside every replacement, null for none (ticket 844). **Left out,
    each keeps what is stored** (owner, Q255); sent, null clears it.
    The settings form sends all three lost settings, and clears both
    amounts with the limit on a currency change.

    `lost_after_days` is how many calendar days past due a patron's loan is
    declared lost by the ticker, null for never (owner, Q188); left out, it
    keeps what is stored, as the lost amounts do.
    """

    enabled: bool
    currency: Annotated[str, AfterValidator(_a_currency)] | None = None
    block_at_minor: Annotated[int, Field(ge=1, le=FEE_BLOCK_MAX_MINOR)] | None = None
    lost_replacement_minor: Annotated[int, Field(ge=1, le=FEE_CAP_MAX_MINOR)] | None = None
    lost_processing_minor: Annotated[int, Field(ge=1, le=FEE_CAP_MAX_MINOR)] | None = None
    lost_after_days: Annotated[int, Field(ge=1, le=LOST_AFTER_DAYS_MAX)] | None = None

    @model_validator(mode="after")
    def _on_needs_a_currency(self) -> Self:
        if self.enabled and self.currency is None:
            raise ValueError("Fees switch on only with a currency.")
        return self


class FeeSettingsOut(BaseModel):
    """The settings as stored, and whether anything is charged.

    `currency_exponent` is how many decimals the currency has, so the browser
    formats minor units without a table of its own. `in_force` is
    `fees.in_force`.
    """

    enabled: bool
    currency: str | None
    currency_exponent: int | None
    block_at_minor: int | None
    in_force: bool
    lost_replacement_minor: int | None
    lost_processing_minor: int | None
    lost_after_days: int | None


def _a_name(value: str) -> str:
    cleaned = one_line_without_invisible_characters(value)
    if not cleaned:
        raise ValueError("A category needs a name.")
    return cleaned


class PatronCategoryIn(BaseModel):
    """A category's name, on create and on rename."""

    name: Annotated[str, Field(max_length=PATRON_CATEGORY_NAME_MAX), AfterValidator(_a_name)]


class PatronCategoryOut(BaseModel):
    """A category, retired or not, with how many patrons carry it."""

    id: int
    name: str
    created_at: UtcDateTime
    retired_at: UtcDateTime | None = None
    patron_count: int


class FeeTermsIn(BaseModel):
    """An overdue rule's terms, for one key.

    **`amount_minor` null is a free rule**, which charges nothing and stops the
    lookup; it carries nothing else. A charging rule names its `per`; its
    grace defaults to none and closed days count unless `skip_closed_days`.
    """

    amount_minor: Annotated[int, Field(ge=1, le=FEE_AMOUNT_MAX_MINOR)] | None = None
    per: FeePer | None = None
    grace_days: Annotated[int, Field(ge=0, le=FEE_GRACE_DAYS_MAX)] | None = None
    cap_minor: Annotated[int, Field(ge=1, le=FEE_CAP_MAX_MINOR)] | None = None
    skip_closed_days: bool | None = None

    @model_validator(mode="after")
    def _free_or_charging(self) -> Self:
        if self.amount_minor is None:
            # A form sends every field, so a free rule's zero grace and unticked
            # switch are taken as absent: they are the charging defaults, not terms.
            self.grace_days = self.grace_days or None
            self.skip_closed_days = self.skip_closed_days or None
            carried = [
                name
                for name in ("per", "grace_days", "cap_minor", "skip_closed_days")
                if getattr(self, name) is not None
            ]
            if carried:
                raise ValueError(f"A free rule carries no {', '.join(carried)}.")
            return self
        if self.per is None:
            raise ValueError("A charging rule says whether it charges per day or per week.")
        self.grace_days = self.grace_days or 0
        self.skip_closed_days = bool(self.skip_closed_days)
        return self


class FeeRuleOut(BaseModel):
    """One overdue rule, current or superseded. A null key side is the default."""

    id: int
    category_id: int | None
    collection_id: int | None
    amount_minor: int | None
    per: FeePer | None
    grace_days: int | None
    cap_minor: int | None
    skip_closed_days: bool | None
    created_at: UtcDateTime
    superseded_at: UtcDateTime | None = None
    model_config = {"from_attributes": True}


class CardFeeTermsIn(BaseModel):
    """The yearly card fee for one category or the default. **`amount_minor`
    null is a free rule**, which charges nothing and stops the lookup."""

    amount_minor: Annotated[int, Field(ge=1, le=FEE_AMOUNT_MAX_MINOR)] | None = None


class CardFeeRuleOut(BaseModel):
    """One card fee rule, current or superseded. A null category is the default."""

    id: int
    category_id: int | None
    amount_minor: int | None
    created_at: UtcDateTime
    superseded_at: UtcDateTime | None = None
    model_config = {"from_attributes": True}


# ── Settling ──────────────────────────────────────────────────────────────────

#: The most fees one payment may name. A patron owing more pays oldest first.
FEES_NAMED_MAX = 200


def _a_reason(value: str) -> str:
    cleaned = one_line_without_invisible_characters(value)
    if not cleaned:
        raise ValueError("A reason is required.")
    return cleaned


#: A waiver's, a hand charge's or a void's reason: one line, never blank.
Reason = Annotated[str, Field(max_length=SETTLEMENT_REASON_MAX), AfterValidator(_a_reason)]
#: One settled or charged amount, in minor units.
AmountMinor = Annotated[int, Field(ge=1, le=FEE_MAX_MINOR)]


_CANONICAL_UUID = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"


class PaymentIn(BaseModel):
    """A payment taken at the desk.

    `request_key` is a UUID the payment form makes when it opens; sending it
    twice answers the first receipt. `fee_ids` names the fees paid, oldest
    first among them; absent, the payment goes to the oldest fees first.
    """

    total_minor: AmountMinor
    method: PaymentMethod
    #: Text, not `UUID`: the receipt keeps the key as sent, so a key read
    #: two ways (upper case, braces) would be two receipts. Both payment forms
    #: send the canonical lower case form, which fills the column exactly.
    request_key: str = Field(min_length=REQUEST_KEY_MAX, max_length=REQUEST_KEY_MAX, pattern=_CANONICAL_UUID)
    fee_ids: Annotated[list[RowIdField], Field(min_length=1, max_length=FEES_NAMED_MAX)] | None = None


def _a_payer_name(value: str) -> str | None:
    """A payer's name on one line, or None where nothing is left of it, which names nobody."""
    return one_line_without_invisible_characters(value) or None


class PaymentForAnotherIn(BaseModel):
    """Money another person brought to the desk for this patron (ticket 825, Q160 to Q162).

    `total_minor`, `method` and `request_key` as on `PaymentIn`; the payment
    goes to the oldest fees first, since the payer never sees a fee to name.
    `payer_name` is sent only when the payer agrees to be named: then the
    receipt and the patron's notice name them, else nobody is named.
    """

    total_minor: AmountMinor
    method: PaymentMethod
    request_key: str = Field(min_length=REQUEST_KEY_MAX, max_length=REQUEST_KEY_MAX, pattern=_CANONICAL_UUID)
    payer_name: Annotated[str, Field(max_length=PAYER_NAME_MAX), AfterValidator(_a_payer_name)] | None = None


class PayForAnotherOut(BaseModel):
    """What the person paying for another patron is told (Q160): the open
    total, its currency and how many late items it holds. **Nothing else**:
    no title, no date, no card and no fee line, so a screen turned across
    the counter shows nobody's loans. `fees.late_items` says what is counted."""

    currency: str | None
    currency_exponent: int | None
    owed_minor: int
    late_items: int


class ReceiptForAnotherOut(BaseModel):
    """The payer's receipt: the patron as surname and initial, the amount, the
    date and the library, and the payer's name only where they asked for it.
    **No title, no card digit and no fee line**: the paper leaves the building
    with somebody who is not the patron."""

    id: int
    payee: str
    library: str
    currency: str
    currency_exponent: int
    total_minor: int
    taken_at: UtcDateTime
    payer_name: str | None


class WaiverIn(BaseModel):
    """A waiver of one fee: all that is left of it, or `amount_minor` of it, and why."""

    amount_minor: AmountMinor | None = None
    reason: Reason


class HandChargeIn(BaseModel):
    """A charge an admin writes by hand, in the library's currency, and why."""

    amount_minor: AmountMinor
    reason: Reason


class RefundIn(BaseModel):
    """Money given back on one fee, a found copy's paid replacement: how much,
    how, and under which key. `request_key` is made when the refund form
    opens, as a payment's is; sending it twice answers the first refund."""

    fee_id: RowIdField
    amount_minor: AmountMinor
    method: PaymentMethod
    request_key: str = Field(min_length=REQUEST_KEY_MAX, max_length=REQUEST_KEY_MAX, pattern=_CANONICAL_UUID)


class VoidIn(BaseModel):
    """Why a receipt or a refund is voided."""

    reason: Reason


class FeeLoanOut(BaseModel):
    """The loan a fee is for, as far as this admin may see it.

    **`withheld` is a copy not shown to this admin**: a private Book's loan,
    named by no title, id or date. Absent altogether (`FeeOut.loan` null) for
    a hand charge, or a loan the retention or a purge has since removed.
    """

    withheld: bool
    book_id: int | None = None
    title: str | None = None
    loaned_at: UtcDateTime | None = None
    due_at: UtcDateTime | None = None
    returned_at: UtcDateTime | None = None
    #: Set on a loan closed as lost, at the instant `returned_at` carries (ticket 844).
    lost_at: UtcDateTime | None = None


class FeeOut(BaseModel):
    """One fee, with what has been paid and forgiven on it and what is left.
    `reason` is a hand charge's, and null at a station. `extends_from` and
    `extended_to` are the registration dates a settled card fee moved, the
    first null where the registration had no end; both null at a station.
    A lost loan's replacement names where its amount came from
    (`replacement_source`) and, once its copy is found, when (`found_at`);
    `refund_due_minor` is what was paid on it and not yet given back
    (`fees.refund_due`), zero on every other fee."""

    id: int
    kind: FeeKind
    currency: str
    amount_minor: int
    paid_minor: int
    forgiven_minor: int
    owed_minor: int
    late_days: int | None
    charged_days: int | None
    reason: str | None
    charged_at: UtcDateTime
    loan: FeeLoanOut | None = None
    extends_from: date | None = None
    extended_to: date | None = None
    replacement_source: ReplacementSource | None = None
    found_at: UtcDateTime | None = None
    refund_due_minor: int = 0


class ReceiptLineOut(BaseModel):
    """What one receipt paid on one fee."""

    fee_id: int
    amount_minor: int
    fee: FeeOut


class ReceiptOut(BaseModel):
    """One receipt, to show and to print; the receipt number is `id`.

    `patron_name` and `card_number` are null once the receipt is anonymised,
    and they and `void_reason` are null at a station. `taken_by` and `voided_by` are usernames.
    `for_another` marks money another person brought for the patron, and
    `payer_name` names them where they agreed to be named; null at a station.
    """

    id: int
    patron_id: int | None
    patron_name: str | None
    card_number: str | None
    currency: str
    total_minor: int
    method: PaymentMethod
    taken_at: UtcDateTime
    taken_by: str
    at_station: bool
    voided_at: UtcDateTime | None
    voided_by: str | None
    void_reason: str | None
    lines: list[ReceiptLineOut]
    for_another: bool = False
    payer_name: str | None = None


class RefundOut(BaseModel):
    """One refund: money given back on one fee. `given_by` and `voided_by`
    are usernames; `void_reason` is null at a station."""

    id: int
    patron_id: int | None
    fee_id: int
    currency: str
    amount_minor: int
    method: PaymentMethod
    given_at: UtcDateTime
    given_by: str
    at_station: bool
    voided_at: UtcDateTime | None
    voided_by: str | None
    void_reason: str | None


class PatronFeesOut(BaseModel):
    """A patron's ledger: every fee oldest first, what is left in all, and
    every receipt and refund newest first. A member and a station read the fees
    still owed or with money due back alone, and no receipt or refund.
    `currency` is the library's, or null where none is chosen; each fee,
    receipt and refund carries its own."""

    currency: str | None
    currency_exponent: int | None
    owed_minor: int
    fees: list[FeeOut]
    receipts: list[ReceiptOut]
    refunds: list[RefundOut]


class FeeLogEntryOut(BaseModel):
    """One line of the fee log, newest first: who did what to which fee,
    receipt or rule, and when. A refund's line names its fee. `by` is a username, null for a write off at
    erasure and on every rule line, since who set a rule is kept and never
    served."""

    at: UtcDateTime
    event: FeeLogEvent
    by: str | None
    patron_id: int | None
    fee_id: int | None
    receipt_id: int | None
    rule_id: int | None
    currency: str | None
    amount_minor: int | None
    reason: str | None
