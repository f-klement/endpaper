"""A print job of spine or item labels, asked for by the copies a member chose,
and the sheets and printers a library keeps for it."""

from typing import Annotated, Final

from pydantic import AfterValidator, BaseModel, Field, WithJsonSchema

import labels
import models
from enums import LabelKind, LabelRefusal
from models import CLASSIFICATION_SCHEME_CODE_MAX
from schemas.common import RowIdField, one_line_without_invisible_characters

#: The bound on a name a library gives its own stock or printer profile:
#: `models.STOCK_NAME_MAX`, whose column a declared printer names its stock in.
#: A bound, not a rule: the handler answers 400 to a name it does not know.
STOCK_NAME_MAX: Final = models.STOCK_NAME_MAX

#: The highest slot any stock may have (`labels.MAX_PER_SHEET`). The handler
#: holds `start_at` to the chosen stock's own count; this only bounds the
#: integer the body may carry.
START_AT_MAX: Final = labels.MAX_PER_SHEET - 1

#: How many stocks, and how many printer profiles, a library may keep. Every
#: one is offered in the print dialog, so past a few dozen the list is noise.
OWN_MAX: Final = 50


def _named(value: str) -> str:
    """One line, and a name of nothing refused: it would be an option nobody
    can pick out of the dialog's list."""
    cleaned = one_line_without_invisible_characters(value)
    if not cleaned:
        raise ValueError("A name is needed.")
    return cleaned


LabelName = Annotated[str, Field(min_length=1, max_length=STOCK_NAME_MAX), AfterValidator(_named)]


def _hundredths(value: float) -> float:
    """A length kept to the hundredth of a millimetre the answers give.

    Rounded before anything judges it, so the value checked, stored and
    answered is one number. Kept as typed, a stock fitting its page by less
    than the rounding passes, is answered rounded, and the settings card's
    next save sends the rounded one back, which overflows and refuses the
    whole list.
    """
    return round(value, 2)


#: A length on a sheet. No length on a page may be longer than the longest
#: page, `labels.MAX_PAGE_MM`, the bound `labels.stock_refusals` already
#: holds a page to. Judged after rounding, so the bound sees the number stored.
#:
#: **The schema is stated by hand.** A bound after a validator cannot sit on
#: the float itself, so Pydantic writes it as a bare `le`, which is no JSON
#: Schema keyword: the client would read no ceiling, and the frontend's schema
#: readers refuse it (`refuseUnmodelled` in `frontend/tests/committedSchema.ts`).
SheetLength = Annotated[
    float,
    AfterValidator(_hundredths),
    Field(le=labels.MAX_PAGE_MM),
    WithJsonSchema({"type": "number", "maximum": labels.MAX_PAGE_MM}),
]

#: How far a printer misses, either way: `labels.MAX_OFFSET_MM`, the bound
#: `labels.PrinterProfile` holds. Judged after rounding, as a length is, and
#: its schema stated by hand for the reason `SheetLength` gives.
Offset = Annotated[
    float,
    AfterValidator(_hundredths),
    Field(ge=-labels.MAX_OFFSET_MM, le=labels.MAX_OFFSET_MM),
    WithJsonSchema({"type": "number", "minimum": -labels.MAX_OFFSET_MM, "maximum": labels.MAX_OFFSET_MM}),
]


class LabelRequest(BaseModel):
    """One print job. Both label doors take it, so the plan and the PDF agree.

    The copies are ids the member selected, never a filter for the server to
    walk: a sheet is a list somebody checked, and a filter walked here would
    print rows nobody saw.
    """

    #: The bound `BulkRequest.book_ids` has, for the same selection.
    book_ids: list[RowIdField] = Field(min_length=1, max_length=500)
    kind: LabelKind
    #: A stock's name: built in, or one of the library's own.
    stock: str = Field(min_length=1, max_length=STOCK_NAME_MAX)
    #: A `classification_schemes` code: the one scheme the sheet prints. An
    #: item label reads it only when `call_number` is on.
    scheme: str = Field(min_length=1, max_length=CLASSIFICATION_SCHEME_CODE_MAX)
    #: A printer profile's name, or null to print where the stock says.
    profile: str | None = Field(default=None, min_length=1, max_length=STOCK_NAME_MAX)
    #: The first slot used on the first sheet, from zero, so a half used sheet
    #: can be fed again.
    start_at: int = Field(default=0, ge=0, le=START_AT_MAX)
    #: A spine's three letter author mark under the call number.
    author_mark: bool = True
    #: An item label's call number above the code.
    call_number: bool = False
    #: An item label's shelf location. Off by default: a label outlives a move.
    location: bool = False


class CalibrationRequest(BaseModel):
    """A calibration page: every label's outline on one sheet of `stock`, as
    the printer `profile` names would print it."""

    stock: str = Field(min_length=1, max_length=STOCK_NAME_MAX)
    profile: str | None = Field(default=None, min_length=1, max_length=STOCK_NAME_MAX)


class PlannedLabel(BaseModel):
    """One label that will print, and where."""

    book_id: int
    #: What the dialog names the copy by when it asks which labels came out.
    title: str
    #: Zero based, as is `slot`, which counts across the sheet from its top left.
    page: int = Field(ge=0)
    slot: int = Field(ge=0)
    #: The value the item label's bars encode: what a scan of it reads and what
    #: `GET /api/books/accession/{code}` resolves. Null on a spine label.
    barcode: str | None = None


class LabelRefused(BaseModel):
    """A copy the member may see that gets no label, and why."""

    book_id: int
    title: str
    reason: LabelRefusal


class LabelPlanOut(BaseModel):
    """What the PDF for the same request will hold.

    `skipped` is one bucket for an id that names no copy and one the member may
    not see, another member's private copy or one in the trash: telling them
    apart would say which it was.
    """

    pages: int = Field(ge=0)
    printable: int = Field(ge=0)
    skipped: int = Field(ge=0)
    labels: list[PlannedLabel]
    refused: list[LabelRefused]


#: Longer than "Valid until" in any language the app speaks; the line refuses
#: `does_not_fit` on a card it is too wide for, so this bounds the body alone.
VALID_UNTIL_CAPTION_MAX: Final = 40


class CardRequest(BaseModel):
    """One print job of library cards. Both card doors take it, so the plan and
    the PDF agree.

    The patrons are ids the admin selected, as `LabelRequest.book_ids` are.
    """

    #: The bound `LabelRequest.book_ids` has, for the same reason.
    patron_ids: list[RowIdField] = Field(min_length=1, max_length=500)
    stock: str = Field(min_length=1, max_length=STOCK_NAME_MAX)
    profile: str | None = Field(default=None, min_length=1, max_length=STOCK_NAME_MAX)
    start_at: int = Field(default=0, ge=0, le=START_AT_MAX)
    #: The words before the date on the valid until line, in the reader's
    #: language, since the sheet is drawn with no locale. Read only while
    #: `card_shows_valid_until` is on; empty prints the date alone.
    valid_until_caption: Annotated[
        str, Field(max_length=VALID_UNTIL_CAPTION_MAX), AfterValidator(one_line_without_invisible_characters)
    ] = ""


class PlannedCard(BaseModel):
    """One card that will print, and where."""

    patron_id: int
    #: Zero based, as is `slot`; `PlannedLabel` counts them the same way.
    page: int = Field(ge=0)
    slot: int = Field(ge=0)
    #: The value the bars encode: the patron's card number exactly, which the
    #: desk lends on. Typed as `PlannedLabel.barcode` is; a placed card always
    #: carries one.
    barcode: str | None = None


class CardRefused(BaseModel):
    """A patron who gets no card, and why."""

    patron_id: int
    name: str
    reason: LabelRefusal


class CardPlanOut(BaseModel):
    """What the PDF for the same request will hold. `skipped` counts the ids
    that name no patron."""

    pages: int = Field(ge=0)
    printable: int = Field(ge=0)
    skipped: int = Field(ge=0)
    cards: list[PlannedCard]
    refused: list[CardRefused]


class LabelsPrinted(BaseModel):
    """The copies whose labels of one kind a member saw come out of the printer.

    Sent after printing, never with the print job: a jammed or half used sheet
    is a PDF that never became a label, and only the member knows which.
    """

    #: The bound `LabelRequest.book_ids` has, since it is a subset of one job.
    book_ids: list[RowIdField] = Field(min_length=1, max_length=500)
    kind: LabelKind


class LabelsPrintedOut(BaseModel):
    """How many copies were stamped. `skipped` is `LabelPlanOut.skipped`'s one
    bucket, plus a copy whose label of this kind the doors would refuse."""

    stamped: int = Field(ge=0)
    skipped: int = Field(ge=0)


class LabelStockIn(BaseModel):
    """One sheet of a library's own, as its manufacturer's template gives it.

    Lengths are millimetres. Labels run left to right, then top to bottom;
    `left_mm` and `top_mm` place the first label's top left corner, and the
    pitches run from one label's corner to the next one's. Whether the grid
    fits its page and a label holds a code is judged by `labels.stock_refusals`,
    the check every built in stock passes, and a stock it refuses is a 400; a
    length past `labels.MAX_PAGE_MM` is a 422 before it is judged.
    """

    name: LabelName
    page_width_mm: SheetLength
    page_height_mm: SheetLength
    #: Bounded only so the integer is; `labels.MAX_PER_SHEET` bounds the grid.
    columns: int = Field(ge=0, le=labels.MAX_PER_SHEET)
    rows: int = Field(ge=0, le=labels.MAX_PER_SHEET)
    label_width_mm: SheetLength
    label_height_mm: SheetLength
    left_mm: SheetLength
    top_mm: SheetLength
    pitch_across_mm: SheetLength
    pitch_down_mm: SheetLength
    #: Drawn on the calibration page only.
    corner_radius_mm: SheetLength = 0
    #: How an item label on this stock prints its code: one of `accession.LABEL_SYMBOLOGIES`.
    symbology: str = Field(min_length=1, max_length=20)
    #: A plain sheet cut by hand, so each label prints with a mark outside each
    #: corner. Off for a die cut sheet, where a mark would land on the backing.
    cut_marks: bool = False


class LabelStockOut(LabelStockIn):
    """One sheet a print job may name, as the dialog and the settings offer it.

    Lengths are rounded to a hundredth of a millimetre, far below what a
    printer holds.
    """

    #: How many labels a sheet holds: one more than the highest `start_at`.
    per_sheet: int = Field(ge=1)
    #: Shipped with the app rather than entered by an admin, so not editable.
    built_in: bool


class PrinterProfileIn(BaseModel):
    """How far one printer misses a sheet, in millimetres, measured on a
    calibration page: positive `right_mm` moves the print right and positive
    `down_mm` moves it down. Each is bounded by `labels.MAX_OFFSET_MM`
    either way, and an offset past it is a 422."""

    name: LabelName
    right_mm: Offset = 0
    down_mm: Offset = 0


class PrinterProfileOut(PrinterProfileIn):
    """A printer profile a print job may name."""


#: The library's own stocks, replaced whole by an admin.
LabelStocksIn = Annotated[list[LabelStockIn], Field(max_length=OWN_MAX)]
#: The library's printer profiles, replaced whole by an admin.
PrinterProfilesIn = Annotated[list[PrinterProfileIn], Field(max_length=OWN_MAX)]
