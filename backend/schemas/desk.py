"""What the circulation desk sends and reads. `circulation.py` holds the rules.

**No person on any of these, by construction** (ticket 25). The desk faces the
public, so `DeskCopyOut` says whether a copy is out and until when, and never
who has it or had it: there is no field a borrower could be written into.
`DeskCardOut` carries the card holder's row id alone, for the admin's payment
panel, and no field a name or a sum could be written into.
"""

from datetime import date
from typing import Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from models import (
    LOAN_PERIOD_MAX_DAYS,
    PATRON_CARD_NUMBER_MAX,
    PICKUP_HOLD_DEFAULT_DAYS,
    RENEWALS_MAX,
    RETENTION_MAX_DAYS,
)
from schemas.common import MAX_ROW_ID, RowIdField, UtcDateTime, UtcDateTimeIn
from schemas.library import EXCEPTIONS_MAX
from schemas.loan import HeldForOut, LoanRequestOut

#: The longest scanned string the desk reads. Room for an ISBN with hyphens and
#: the wedge's own noise; an accession number is nine.
SCAN_MAX: Final = 64
#: The most suspension days one late day earns: a bound that refuses a typo,
#: not a policy. The cap a category sets is what limits a suspension.
SUSPENSION_RATE_MAX: Final = 30


class DeskCopyOut(BaseModel):
    """One copy as the counter shows it: what it is, where it lives, and whether it is out."""

    book_id: int
    title: str
    author: str | None = None
    accession: str | None = None
    location: str | None = None
    is_out: bool
    #: Back from a loan within the library's reshelving time and neither out
    #: nor put aside since (`lending.reshelving_on`): on its way back to the
    #: shelf. Always false while the time is 0, the default.
    is_reshelving: bool = False
    due_at: UtcDateTime | None = None
    is_overdue: bool = False
    #: Renewals made on the open loan; 0 when the copy is in.
    renewals: int = Field(default=0, ge=0)
    #: The open loan is a reading room loan (`models.Loan.in_building`), due
    #: back by `due_at`, the day's closing; false when the copy is in.
    in_building: bool = False
    #: The copy's alert (`models.Book.alert`), shown with it at every scan, a
    #: station's included (ticket 853, owner Q392); null for none.
    alert: str | None = None
    #: What goes out with the copy (`models.Book.materials`), shown with it at
    #: every scan, a station's included (ticket 853, owner Q392); null for none.
    materials: str | None = None


class DeskScanIn(BaseModel):
    """A scanned or typed code, or the copy the desk picked after a scan named several.

    `scanned` rather than `code`: a property named `code` is a one time
    recovery code to `TestAOneTimeCodeIsServedOnlyWhereItIsNamed`, and a label
    or an ISBN is not a credential.
    """

    scanned: str | None = Field(default=None, min_length=1, max_length=SCAN_MAX)
    book_id: RowIdField | None = None

    @model_validator(mode="after")
    def _a_code_or_a_copy(self) -> Self:
        if (self.scanned is None) == (self.book_id is None):
            raise ValueError("Send a scanned code or the id of the copy picked, not both.")
        return self


class DeskReturnIn(DeskScanIn):
    """A copy to take in, with the day it came back where that was earlier (ticket 852)."""

    #: The day the copy came back, in the library's zone: book drop mode's
    #: day, or one typed. None, or today, is now. At most
    #: `circulation.BACKDATE_DAYS` back and never in the future, else 422
    #: `returned_on_out_of_range`; never before the loan began, to which an
    #: earlier day is held (owner, Q391).
    returned_on: date | None = None


class BookDropOut(BaseModel):
    """The days a desk return may be dated, and the one book drop mode starts on (ticket 852)."""

    #: The last open day before today, by the hours and closed days, else
    #: yesterday; never before `earliest`.
    day: date
    earliest: date
    today: date


class DeskLendIn(DeskScanIn):
    """A copy to lend, with the gestures that pass a refusal the desk asks once.

    Each refusal has its own field, so it is passed only by the gesture that
    answers it. None is stored."""

    #: As `LoanCreate.acknowledge_not_lendable`: the one way past `lending = never`.
    acknowledge_not_lendable: bool = False
    #: As `LoanCreate.acknowledge_damaged`: the one way past a damaged copy.
    acknowledge_damaged: bool = False
    #: The one way past a balance at the fee limit, sent after a 409 `fees_due`.
    acknowledge_fees_due: bool = False
    #: As `LoanCreate.acknowledge_limit`: an admin lending past the patron's loan limit.
    acknowledge_limit: bool = False
    #: As `LoanCreate.due_at`: a due date the lender picked, in place of the
    #: patron's terms (ticket 857). Never past their hard due date: a date on
    #: that day is shortened to it, a later one refused 422
    #: `past_hard_due_date`.
    due_at: UtcDateTimeIn | None = None


class DeskCheckoutIn(DeskLendIn):
    """A copy, and the card of the patron it goes to."""

    card_number: str = Field(min_length=1, max_length=PATRON_CARD_NUMBER_MAX + SCAN_MAX)
    #: Sent after a 409 `already_out`: take the copy's open loan back first, as
    #: a desk return does, and lend it in the same transaction (ticket 856).
    #: The previous borrower is charged what that return charges (owner,
    #: Q231). Refused 403 from a station; passes nothing when the copy is in.
    acknowledge_still_out: bool = False


class DeskCardIn(BaseModel):
    """A scanned card, in the body so the number stays out of the access log."""

    card_number: str = Field(min_length=1, max_length=PATRON_CARD_NUMBER_MAX + SCAN_MAX)


class DeskCardOut(BaseModel):
    """What the desk learns from a card: whom to open the payment panel for,
    and whether anything is owed. An id and a mark, **never a name or an
    amount**: the screen faces the queue, and the amount shows only in the
    panel an admin opens."""

    patron_id: int
    fees_due: bool


class DeskResultOut(BaseModel):
    """What a desk action did.

    `done` carries the one copy acted on, as it now stands. `choose` acted on
    nothing: the scan named several copies the action applies to (out, for a
    return or a renewal; on the shelf, for a checkout), each of those is
    listed, and the desk sends the action again with the `book_id` it picked.
    `requested` lent nothing: the copy is on an approval shelf and a member
    checked it out, so `request` is the request an admin now answers.
    `found` is a return scan of a lost copy: no loan closed, the copy is back
    on the shelf, and the lost loan stays lost (ticket 844). `held` is a
    return, or a found copy, that a patron waits for: the copy is put aside
    for the first in its title's queue as a requested pickup, and `held` names
    them, so the desk marks it ready with the book in hand (ticket 843).
    `used` recorded a copy read in the building without a loan, and changed
    nothing about it (analytics INH2).
    """

    outcome: Literal["done", "choose", "requested", "found", "held", "used"]
    copies: list[DeskCopyOut]
    request: LoanRequestOut | None = None
    held: HeldForOut | None = None
    #: A found copy's paid replacement is due back to its patron (ticket 844).
    #: Only the mark: the desk shows no money and no name.
    refund_due: bool = False
    #: The loan a checkout issued or a renewal extended is due at its terms'
    #: hard due date: shortened to it, or landed on it (ticket 855, Q318).
    at_hard_due_date: bool = False


class LoanRuleIn(BaseModel):
    """The loan rule. `models.LoanRule` says what each field means."""

    loan_period_days: int | None = Field(ge=1, le=LOAN_PERIOD_MAX_DAYS)
    renewals_allowed: int = Field(ge=0, le=RENEWALS_MAX)
    max_concurrent_loans: int | None = Field(ge=1, le=RENEWALS_MAX * 10)
    max_open_requests: int | None = Field(ge=1, le=RENEWALS_MAX * 10)
    pickup_hold_days: int = Field(default=PICKUP_HOLD_DEFAULT_DAYS, ge=1, le=LOAN_PERIOD_MAX_DAYS)
    renew_not_before_days: int | None = Field(default=None, ge=1, le=LOAN_PERIOD_MAX_DAYS)
    hard_due_on: date | None = None
    overdue_block_at: int | None = Field(default=None, ge=1, le=RENEWALS_MAX * 10)
    suspension_days_per_late_day: int | None = Field(default=None, ge=1, le=SUSPENSION_RATE_MAX)
    suspension_max_days: int | None = Field(default=None, ge=1, le=LOAN_PERIOD_MAX_DAYS)
    auto_renews: bool = False

    @model_validator(mode="after")
    def _a_suspension_is_capped(self) -> Self:
        # Q394 caps it, and a cap with no rate suspends nobody: refused rather
        # than stored as a half the return could not read.
        if (self.suspension_days_per_late_day is None) != (self.suspension_max_days is None):
            raise ValueError("Give suspension days per day late and their cap together, or neither.")
        return self


class MemberCategory(BaseModel):
    """The patron category members and admins borrow under in library mode,
    null for the default terms (`SettingKey.MEMBER_LOAN_CATEGORY`).

    Required rather than defaulting to null, so the read and the write are one
    schema rather than an Input and an Output pair."""

    category_id: RowIdField | None


class ShelfTermsIn(BaseModel):
    """A collection's or a cell's loan terms: the period, the renewals and how
    soon a renewal may come, and no limit and no hard due date, since those
    are about the borrower (owner, Q194, Q318). `models.LoanRule` says what
    each field means. **A limit or a hard due date sent is refused with 422**
    rather than dropped, so a client believing it set one learns it did not."""

    model_config = ConfigDict(extra="forbid")

    loan_period_days: int | None = Field(ge=1, le=LOAN_PERIOD_MAX_DAYS)
    renewals_allowed: int = Field(ge=0, le=RENEWALS_MAX)
    renew_not_before_days: int | None = Field(default=None, ge=1, le=LOAN_PERIOD_MAX_DAYS)


class TermsKeyOut(BaseModel):
    """One key of the loan terms; null is the default on that side."""

    category_id: int | None
    collection_id: int | None


class ShelfTermsOut(BaseModel):
    """The loan period and renewals a copy on one collection is lent under,
    for one key: the collection itself (`category_id` null) or a cell of it
    and a patron category.

    `own` is whether the key has terms of its own. When it has not, `rule` is
    what it falls back to, which is also what an opt in is prefilled from,
    and `source` is the key that came from, null for the built in terms
    (`circulation.terms_for` says the order).
    """

    category_id: int | None
    collection_id: int
    own: bool
    source: TermsKeyOut | None
    rule: ShelfTermsIn


class CategoryTermsOut(BaseModel):
    """The loan terms one patron category borrows under, for the terms screen.

    `own` is whether the category opted in to terms of its own; when it has
    not, `rule` is the default terms it falls back to, which is also what an
    opt in is prefilled from (owner, Q140).
    """

    category_id: int
    own: bool
    rule: LoanRuleIn


class RetentionOut(BaseModel):
    """How long returned loans are kept. `circulation.Retention` says what each field means."""

    days: int | None
    chosen: bool
    confirmed: bool
    #: How many returned loans the period in force would delete now. Pruning
    #: deletes them only once `confirmed` is true.
    removable: int = Field(ge=0)
    #: Whether anything prunes on a schedule here: the overdue ticker carries
    #: the prune, so `ENABLE_OVERDUE_TICKER=false` leaves only `POST
    #: /api/loans/circulation/prune`.
    scheduled: bool
    #: A library's period when nobody chose one, for the screen to name.
    library_default_days: int


class RetentionIn(BaseModel):
    """A retention period in days, or null to keep every loan.

    `confirm_count` is the number of loans the admin was shown, needed by a
    period that shortens the one in force and would delete loans, and ignored
    otherwise: `circulation.set_retention`. Bounded by `MAX_ROW_ID`, since no
    count of rows can pass the largest row id.
    """

    days: int | None = Field(ge=1, le=RETENTION_MAX_DAYS)
    confirm_count: int | None = Field(default=None, ge=0, le=MAX_ROW_ID)


class CirculationOut(BaseModel):
    """The desk's policy: the loan rule and the retention, for the settings screen.

    `collections` and `cells` are every key naming a collection that has terms
    of its own, a collection's alone and a category's on one, less a
    collection the admin may not be told exists (`Shelving`)."""

    rule: LoanRuleIn
    collections: list[ShelfTermsOut]
    cells: list[ShelfTermsOut]
    retention: RetentionOut


class PruneOut(BaseModel):
    """How many returned loans a prune deleted."""

    removed: int = Field(ge=0)


class ClosedDaysIn(BaseModel):
    """Days ahead the library is closed on, as dated exceptions saved with no span."""

    days: list[date] = Field(min_length=1, max_length=EXCEPTIONS_MAX)


class ClosedDaysOut(BaseModel):
    """How many loans out moved their due date off those days."""

    moved: int = Field(ge=0)


class CirculationCountOut(BaseModel):
    """Loans issued, renewals and late returns, summed over some months."""

    issued: int = Field(ge=0)
    renewed: int = Field(ge=0)
    returned_late: int = Field(ge=0)


class CirculationYearOut(CirculationCountOut):
    """One year's counts."""

    year: int


class CirculationMonthOut(CirculationCountOut):
    """One month's counts, 1 for January."""

    month: int = Field(ge=1, le=12)


class CirculationItemOut(CirculationCountOut):
    """One item's counts for the year.

    `title` is null for a copy the public cannot see now and that kept no
    title: one made private since it was counted, or one in the bin.
    """

    book_id: int
    title: str | None = None


class CirculationStatisticsOut(BaseModel):
    """What deleted loans left behind: `models.CirculationMonth`, summed.

    **No borrower and no day on any of these**, by construction. `years` is
    every year counted, newest first; `months` and `items` are `year`'s, and
    `items` holds at most `analytics.ITEMS_MAX`, the most loaned first.
    """

    years: list[CirculationYearOut]
    year: int | None = None
    months: list[CirculationMonthOut]
    items: list[CirculationItemOut]
