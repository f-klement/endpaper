"""The print queue: each role's layout and holders, and the jobs a member may print by hand."""

from typing import Annotated, Final, Self

from pydantic import AfterValidator, BaseModel, Field, model_validator

from enums import PaperSize, PrintJobState, PrintRole, SlipFormat, SlipLayout
from models import PRINTER_NAME_MAX, STATION_LABEL_MAX, STOCK_NAME_MAX
from schemas.common import RowIdField, UtcDateTime, one_line_without_invisible_characters
from schemas.labels import VALID_UNTIL_CAPTION_MAX

#: The most sheets one batch may wait to fill.
BATCH_SHEETS_MAX: Final = 50

#: The longest open wait, in minutes: a working day.
WAIT_OPEN_MAX_MINUTES: Final = 8 * 60

#: The longest closed wait, in hours: a long weekend.
WAIT_CLOSED_MAX_HOURS: Final = 96


class PrintTiming(BaseModel):
    """When a role's jobs reach a printer (second design section 4, Q127): at once, or in batches.

    **A batch only on a layout with more than one per sheet**: a one per page
    slip is always at once, whatever this says (`printing.due`). A batch is due
    once its waiting items fill `sheets` sheets, or once the oldest has waited
    `wait_open_minutes` while the library is open, or `wait_closed_hours`
    while it is closed. The defaults are at once, one sheet, 15 minutes and 12
    hours.
    """

    batched: bool = False
    sheets: int = Field(default=1, ge=1, le=BATCH_SHEETS_MAX)
    wait_open_minutes: int = Field(default=15, ge=1, le=WAIT_OPEN_MAX_MINUTES)
    wait_closed_hours: int = Field(default=12, ge=1, le=WAIT_CLOSED_MAX_HOURS)


class PrintLayoutIn(BaseModel):
    """What a role prints on: a slip format for a slip, a label stock for anything else.

    **Exactly one of the two.** A slip's layout defaults to its format's first
    (Tail on a strip, Card on a wider slip), and `automatic` is the slip's
    switch: on, every pickup filed queues its slip (Q110). Which one a role
    takes, whether the format takes the layout, and whether the stock exists
    are the route's to check.
    """

    stock: str | None = Field(default=None, min_length=1, max_length=STOCK_NAME_MAX)
    slip_format: SlipFormat | None = None
    slip_layout: SlipLayout | None = None
    automatic: bool = False

    @model_validator(mode="after")
    def laid_out_on_one_thing(self) -> Self:
        """Neither or both is a 422, and so is a layout or the switch without a format."""
        if (self.slip_format is None) == (self.stock is None):
            raise ValueError("A role is laid out as a slip format or on a label stock, not both.")
        if self.slip_format is None and (self.slip_layout is not None or self.automatic):
            raise ValueError("A slip layout and the switch go with a slip format.")
        return self


class PrintSendIn(BaseModel):
    """What *Send to the label printer* queues: a label role and copies, or the card role and patrons.

    **The ids of the role's kind alone**, at least one: copies for a label,
    patrons for a card. A pickup slip and an overdue notice are not sent from
    here: each is queued by what it is about. The bound is the label dialog's
    selection's (`LabelRequest.book_ids`).
    """

    role: PrintRole
    book_ids: list[RowIdField] = Field(default_factory=list, max_length=500)
    patron_ids: list[RowIdField] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def ids_of_the_roles_kind(self) -> Self:
        """A slip, a notice, ids of the other kind, or none at all, is a 422."""
        if self.role in (PrintRole.PICKUP_SLIP, PrintRole.OVERDUE_NOTICE):
            raise ValueError("A pickup slip or an overdue notice is not sent from here.")
        cards = self.role is PrintRole.LIBRARY_CARD
        wanted, other = (self.patron_ids, self.book_ids) if cards else (self.book_ids, self.patron_ids)
        if not wanted or other:
            raise ValueError("A label prints copies and a card patrons, at least one.")
        return self


class RoleHolderOut(BaseModel):
    """One printer holding a role, and the device it is declared on."""

    printer_id: int
    name: str = Field(max_length=PRINTER_NAME_MAX)
    station_id: int
    station: str = Field(max_length=STATION_LABEL_MAX)
    online: bool


class PrintRoleOut(BaseModel):
    """One role as the settings show it: its layout, its holders and how many jobs wait.

    `paper` and `stock` are both null until an admin lays the role out, and a
    slip also names its format, its layout and its switch (null and false on
    every other role). A role with no layout takes no holder. `waiting`
    counts jobs with something left to print, and `online` how many holders
    could claim one now. `per_sheet` is how many items the layout places on
    one sheet, which says whether `timing` may batch at all.
    """

    role: PrintRole
    paper: PaperSize | None
    stock: str | None
    slip_format: SlipFormat | None
    slip_layout: SlipLayout | None
    automatic: bool
    #: The layouts the slip's format takes, its default first: what the settings offer.
    slip_layouts: list[SlipLayout]
    holders: list[RoleHolderOut]
    waiting: int
    online: int
    timing: PrintTiming
    per_sheet: int


class PrintJobOut(BaseModel):
    """A job a member may print by hand: its role, when it was queued, how many items are left, and
    whether it is stranded with no printer online.

    Names nobody: what the job prints is the PDF's, rendered at delivery.
    """

    id: int
    role: PrintRole
    state: PrintJobState
    queued_at: UtcDateTime
    items: int
    #: Whether a printer holds its role, none is online, and a holder would
    #: claim it now (`printing.stranded`). False where nobody holds the role,
    #: whose jobs a member prints by hand by the library's choice, and for a
    #: job held for its batch.
    stranded: bool


#: The most slip jobs one PDF prints: a busy evening's pickups, and a bound on the render.
SLIP_JOBS_MAX: Final = 200


class SlipsPdfIn(BaseModel):
    """The slip jobs to print by hand as one PDF, and the caption of its ready until line.

    `until_caption` is the caller's word for "until" in the library's
    language, since the sheet is drawn with no locale, as a card's valid until
    caption is; the date follows it in ISO 8601. Empty prints the date alone.
    """

    job_ids: list[RowIdField] = Field(min_length=1, max_length=SLIP_JOBS_MAX)
    until_caption: Annotated[
        str, Field(max_length=VALID_UNTIL_CAPTION_MAX), AfterValidator(one_line_without_invisible_characters)
    ] = ""


class SlipsPrintedIn(SlipsPdfIn):
    """The body a slips PDF was drawn from, marked sent once the member says the paper came out.

    The PDF's own body, caption included, since whether a slip fits depends on
    its text: the mark redraws the same plan and marks only what it placed.
    """


#: The most notice jobs one PDF prints. One run queues one job, so this is
#: weeks of notices nobody printed, and a bound on the render.
NOTICE_JOBS_MAX: Final = 50


class NoticesPdfIn(BaseModel):
    """The overdue notice jobs to print by hand as one PDF, a letter per patron (ticket 876)."""

    job_ids: list[RowIdField] = Field(min_length=1, max_length=NOTICE_JOBS_MAX)
