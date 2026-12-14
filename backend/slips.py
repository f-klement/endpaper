"""Pickup slips: where each one goes on a sheet, what it carries, and the sheets as a PDF.

A slip goes into the copy fetched for a pickup (ticket 825, first design
section 3): the copy part says which copy and where it stands, the patron
part, at the edge that sticks out of the book, says whose it is. **`Slip` has
no field for an address, an email, a phone or a whole card number**, so none
can reach paper (Q113): a slip is left in a book on an open counter.

**Plain paper cut as a stack** (owner, Q115): a format parts an A4 or A5 sheet
into touching slips, one cut parting two, or prints one slip on a thermal
roll. A layout (Q116) arranges one slip: Tail, Flag and Both ends on strips,
Card on the wider slips, Tail the default. `layouts_for` is the one rule, read
by the settings door that stores a choice and by `layout`.

**The stack order** (Q117): slip i of N, n to a sheet and S = ceil(N / n)
sheets, goes to sheet i mod S at position i div S, positions read left to
right and top to bottom. Cut, pile p holds slips p*S onwards in sheet order,
so laying the piles one on another gives the batch in the order it came in.
The caller hands the slips sorted; `place` only spreads them.

**Crop ticks lie on the cut lines, in the outer margin.** A tick inside a slip
would be a stray line on a bookmark; one on a cut line is cut away with the
line, and no text comes within `OUTER_MARGIN` of the sheet's edge. A roll is
cut by its printer and carries none.

Pure, as `labels.py` is: no database and no request, and its renderer only
draws what `layout` placed. Member text is drawn with `drawString` only, for
`labels.py`'s reason.
"""

import io
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas

import labels
from enums import LabelRefusal, PaperSize, SlipFormat, SlipLayout

#: How far content keeps from the sheet's edge: an office printer leaves 4 to 5 mm unprinted.
OUTER_MARGIN: Final = 6 * mm
#: How far content keeps from a cut line, so a cut a millimetre off clips nothing.
INNER_PADDING: Final = 3 * mm
#: The symbology both codes on a slip are drawn in: it packs digits and letters alike.
SYMBOLOGY: Final = "code128"
BAR_HEIGHT: Final = 8 * mm
#: The space under a bar group, before the next row.
BAR_GAP: Final = 1 * mm
TITLE_SIZE: Final = 10.0
BODY_SIZE: Final = 8.0
SURNAME_SIZE: Final = 14.0
SMALL_SIZE: Final = 6.0
#: The sizes a Flag's turned surname tries, largest first.
FLAG_SIZES: Final = (28.0, 24.0, 20.0, 16.0, 14.0)
#: The share of a strip's height a Flag's turned patron part takes.
FLAG_SHARE: Final = 0.45
#: The space between a slip's copy part and its patron part.
PART_GAP: Final = 4 * mm

#: The default for a library that has chosen nothing: A4 in four long strips.
DEFAULT_FORMAT: Final = SlipFormat.A4_FOUR_STRIPS


@dataclass(frozen=True)
class Format:
    """One way of cutting slips from paper. Lengths are points."""

    name: SlipFormat
    paper: PaperSize
    page_width: float
    page_height: float
    columns: int
    rows: int
    #: A bookmark shaped slip, which takes Tail, Flag or Both ends; any other
    #: is A6 or wider and takes Card (Q116).
    strip: bool

    @property
    def per_sheet(self) -> int:
        return self.columns * self.rows

    @property
    def slip_width(self) -> float:
        return self.page_width / self.columns

    @property
    def slip_height(self) -> float:
        return self.page_height / self.rows

    @property
    def cut(self) -> bool:
        """Whether a sheet is cut into slips by hand, so it carries crop ticks."""
        return self.per_sheet > 1


_A4: Final = (210 * mm, 297 * mm)
_A5: Final = (148 * mm, 210 * mm)
_ROLL_80: Final = (80 * mm, 120 * mm)
_ROLL_58: Final = (58 * mm, 150 * mm)


def _cut(
    name: SlipFormat, paper: PaperSize, size: tuple[float, float], across: int, down: int, *, strip: bool
) -> Format:
    return Format(name, paper, size[0], size[1], across, down, strip=strip)


#: The ten formats Q115 offers, the first design's F1 to F7 by name. A strip
#: is every slip narrower than A6, and the long A4 half: the bookmarks.
FORMATS: Final[Mapping[SlipFormat, Format]] = MappingProxyType(
    {
        SlipFormat.A4_ONE: _cut(SlipFormat.A4_ONE, PaperSize.A4, _A4, 1, 1, strip=False),
        SlipFormat.A4_TWO_ACROSS: _cut(SlipFormat.A4_TWO_ACROSS, PaperSize.A4, _A4, 1, 2, strip=False),
        SlipFormat.A4_TWO_STRIPS: _cut(SlipFormat.A4_TWO_STRIPS, PaperSize.A4, _A4, 2, 1, strip=True),
        SlipFormat.A4_FOUR_STRIPS: _cut(SlipFormat.A4_FOUR_STRIPS, PaperSize.A4, _A4, 4, 1, strip=True),
        SlipFormat.A4_FOUR: _cut(SlipFormat.A4_FOUR, PaperSize.A4, _A4, 2, 2, strip=False),
        SlipFormat.A4_EIGHT: _cut(SlipFormat.A4_EIGHT, PaperSize.A4, _A4, 4, 2, strip=True),
        SlipFormat.A5_TWO_STRIPS: _cut(SlipFormat.A5_TWO_STRIPS, PaperSize.A5, _A5, 2, 1, strip=True),
        SlipFormat.A5_FOUR: _cut(SlipFormat.A5_FOUR, PaperSize.A5, _A5, 2, 2, strip=True),
        SlipFormat.ROLL_80: _cut(SlipFormat.ROLL_80, PaperSize.ROLL_80, _ROLL_80, 1, 1, strip=True),
        SlipFormat.ROLL_58: _cut(SlipFormat.ROLL_58, PaperSize.ROLL_58, _ROLL_58, 1, 1, strip=True),
    }
)


def layouts_for(slip_format: SlipFormat) -> tuple[SlipLayout, ...]:
    """The layouts `slip_format` takes, its default first: Tail on a strip, Card otherwise (Q116)."""
    if FORMATS[slip_format].strip:
        return (SlipLayout.TAIL, SlipLayout.FLAG, SlipLayout.BOTH_ENDS)
    return (SlipLayout.CARD,)


@dataclass(frozen=True)
class Slip:
    """What one slip is made from. Every field but the id is drawn on it."""

    pickup_id: int
    title: str
    author: str | None
    accession: str | None
    collection: str | None
    shelf: str | None
    #: The patron's surname, or a member's or a typed borrower's name: drawn in capitals.
    surname: str
    #: The first given name's initial, or None.
    initial: str | None
    #: The card's last four characters, or None for a borrower with no card.
    card_last_four: str | None
    #: `models.Pickup.code`, in bars and in characters.
    code: str
    #: The ready until line, worded by the caller in the library's language, or None.
    ready_until: str | None
    library: str


@dataclass(frozen=True)
class Text:
    """One line of text from its baseline's start at `x`, `y`, turned `angle` degrees counterclockwise."""

    text: str
    size: float
    x: float
    y: float
    angle: int = 0


@dataclass(frozen=True)
class Code:
    """A bar group from its quiet zone's foot corner at `x`, `y`, turned `angle` degrees."""

    value: str
    x: float
    y: float
    module: float
    height: float
    angle: int = 0


@dataclass(frozen=True)
class Placed:
    """One slip on one sheet: its cell and everything drawn in it. Zero based, as in `place`."""

    pickup_id: int
    sheet: int
    position: int
    x: float
    y: float
    width: float
    height: float
    texts: tuple[Text, ...]
    codes: tuple[Code, ...]


@dataclass(frozen=True)
class Tick:
    """A crop tick on a cut line, from one point to another, drawn on every sheet."""

    x1: float
    y1: float
    x2: float
    y2: float


@dataclass(frozen=True)
class Refused:
    pickup_id: int
    reason: LabelRefusal


@dataclass(frozen=True)
class Plan:
    """A batch of slips, laid out: what `render_pdf` draws."""

    format: Format
    layout: SlipLayout
    sheets: int
    placed: tuple[Placed, ...]
    ticks: tuple[Tick, ...]
    refused: tuple[Refused, ...]


def place(count: int, per_sheet: int) -> list[tuple[int, int]]:
    """The sheet and position of each of `count` slips, `per_sheet` to a sheet, in the stack order."""
    sheets = math.ceil(count / per_sheet)
    return [(index % sheets, index // sheets) for index in range(count)]


def layout(slips: Sequence[Slip], slip_format: SlipFormat, slip_layout: SlipLayout) -> Plan:
    """Lay `slips` out, in the order given, on `slip_format` in `slip_layout`.

    Raises on a layout the format does not take: the settings door refuses
    one before it is stored (`layouts_for`). A slip that cannot be drawn is
    refused, never printed wrong, and takes no position. **Whether it fits is
    judged in the narrowest cell**, with the outer margin on every side, so a
    slip refused leaves no hole in the stack order.
    """
    if slip_layout not in layouts_for(slip_format):
        raise ValueError(f"{slip_format.value} does not take the {slip_layout.value} layout")
    shape = FORMATS[slip_format]
    arrange = _ARRANGERS[slip_layout]
    narrowest = (0.0, 0.0, shape.slip_width - 2 * OUTER_MARGIN, shape.slip_height - 2 * OUTER_MARGIN)
    kept: list[Slip] = []
    refused = []
    for slip in slips:
        reason = _refusal(slip, arrange(slip, narrowest) is not None)
        if reason is None:
            kept.append(slip)
        else:
            refused.append(Refused(slip.pickup_id, reason))
    placed = []
    for slip, (sheet, position) in zip(kept, place(len(kept), shape.per_sheet), strict=True):
        cell = _cell(shape, position)
        texts, codes = arrange(slip, _content_box(shape, position, cell)) or ((), ())
        placed.append(Placed(slip.pickup_id, sheet, position, *cell, texts=texts, codes=codes))
    sheets = math.ceil(len(kept) / shape.per_sheet)
    return Plan(shape, slip_layout, sheets, tuple(placed), _ticks(shape), tuple(refused))


def _refusal(slip: Slip, fits: bool) -> LabelRefusal | None:
    texts = (slip.title, slip.author, slip.collection, slip.shelf, slip.surname, slip.initial)
    if not all(labels.can_draw(text or "") for text in (*texts, slip.ready_until, slip.library)):
        return LabelRefusal.CANNOT_DRAW
    return None if fits else LabelRefusal.DOES_NOT_FIT


# ── Geometry ────────────────────────────────────────────────────────────────

_Box = tuple[float, float, float, float]


def _cell(shape: Format, position: int) -> _Box:
    """Where position `position` lies on the sheet: left, bottom, width, height."""
    column, row = position % shape.columns, position // shape.columns
    bottom = shape.page_height - (row + 1) * shape.slip_height
    return column * shape.slip_width, bottom, shape.slip_width, shape.slip_height


def _content_box(shape: Format, position: int, cell: _Box) -> _Box:
    """The cell less `OUTER_MARGIN` at a sheet edge and `INNER_PADDING` at a cut line."""
    column, row = position % shape.columns, position // shape.columns
    left = OUTER_MARGIN if column == 0 else INNER_PADDING
    right = OUTER_MARGIN if column == shape.columns - 1 else INNER_PADDING
    top = OUTER_MARGIN if row == 0 else INNER_PADDING
    bottom = OUTER_MARGIN if row == shape.rows - 1 else INNER_PADDING
    x, y, width, height = cell
    return x + left, y + bottom, width - left - right, height - top - bottom


def _ticks(shape: Format) -> tuple[Tick, ...]:
    """A tick at both ends of every cut line, from the sheet's edge to `OUTER_MARGIN` in."""
    if not shape.cut:
        return ()
    width, height = shape.page_width, shape.page_height
    ticks = []
    for column in range(1, shape.columns):
        x = column * shape.slip_width
        ticks += [Tick(x, 0, x, OUTER_MARGIN), Tick(x, height - OUTER_MARGIN, x, height)]
    for row in range(1, shape.rows):
        y = row * shape.slip_height
        ticks += [Tick(0, y, OUTER_MARGIN, y), Tick(width - OUTER_MARGIN, y, width, y)]
    return tuple(ticks)


# ── What a part carries ─────────────────────────────────────────────────────


@dataclass(frozen=True)
class _Bars:
    """A row drawn as a code in bars."""

    value: str


#: A row of a part: a line of text at a size, or a code in bars.
_Row = tuple[str, float] | _Bars


def _copy_rows(slip: Slip, width: float) -> list[_Row]:
    rows: list[_Row] = [(line, TITLE_SIZE) for line in _title_lines(slip.title, width)]
    mark = labels.author_mark(slip.author)
    if mark:
        rows.append((mark, BODY_SIZE))
    if slip.accession:
        rows += [_Bars(slip.accession), (slip.accession, BODY_SIZE)]
    rows += [(text, BODY_SIZE) for text in (slip.collection, slip.shelf) if text]
    return rows


def _name(slip: Slip) -> str:
    surname = slip.surname.upper()
    return f"{surname}, {slip.initial.upper()}." if slip.initial else surname


def _patron_rows(slip: Slip, *, whole: bool) -> list[_Row]:
    """The patron part; `whole` False for Both ends' turned copy, the name and the code alone."""
    rows: list[_Row] = [(_name(slip), SURNAME_SIZE), _Bars(slip.code)]
    if not whole:
        return rows
    tail = f"  ..{slip.card_last_four}" if slip.card_last_four else ""
    rows.append((slip.code + tail, BODY_SIZE))
    if slip.ready_until:
        rows.append((slip.ready_until, BODY_SIZE))
    rows.append((slip.library, SMALL_SIZE))
    return rows


def _fits(text: str, size: float, width: float) -> bool:
    return labels.shortened(text, size, width) == text


def _title_lines(title: str, width: float) -> list[str]:
    """The title in at most two lines, broken at a space where one fits, the second shortened."""
    words = title.split()
    first = 0
    while first < len(words) and _fits(" ".join(words[: first + 1]), TITLE_SIZE, width):
        first += 1
    if first == 0:
        return [labels.shortened(title, TITLE_SIZE, width)]
    rest = " ".join(words[first:])
    head = " ".join(words[:first])
    return [head, labels.shortened(rest, TITLE_SIZE, width)] if rest else [head]


def _height(rows: Iterable[_Row]) -> float:
    return sum(BAR_HEIGHT + BAR_GAP if isinstance(row, _Bars) else row[1] * labels.LEADING for row in rows)


# ── Arranging a slip ────────────────────────────────────────────────────────

_Drawn = tuple[tuple[Text, ...], tuple[Code, ...]]


@dataclass(frozen=True)
class _Frame:
    """A box drawn in turned `angle` degrees: `width` and `height` are along its own axes."""

    box: _Box
    angle: int

    @property
    def width(self) -> float:
        return self.box[3] if self.angle in (90, 270) else self.box[2]

    @property
    def height(self) -> float:
        return self.box[2] if self.angle in (90, 270) else self.box[3]

    def at(self, x: float, y: float) -> tuple[float, float]:
        """The sheet point of the frame's own point `x`, `y`."""
        left, bottom, width, height = self.box
        if self.angle == 90:
            return left + width - y, bottom + x
        if self.angle == 180:
            return left + width - x, bottom + height - y
        return left + x, bottom + y


def _stacked(rows: Sequence[_Row], frame: _Frame) -> _Drawn | None:
    """`rows` from the frame's top down, every text shortened to its width; None where they overflow."""
    if _height(rows) > frame.height:
        return None
    texts: list[Text] = []
    codes: list[Code] = []
    cursor = frame.height
    for row in rows:
        if isinstance(row, _Bars):
            module = labels.module_for(SYMBOLOGY, row.value, frame.width)
            if module is None:
                return None
            cursor -= BAR_HEIGHT
            codes.append(Code(row.value, *frame.at(0, cursor), module, BAR_HEIGHT, frame.angle))
            cursor -= BAR_GAP
            continue
        text, size = row
        cursor -= size
        texts.append(Text(labels.shortened(text, size, frame.width), size, *frame.at(0, cursor), frame.angle))
        cursor -= size * (labels.LEADING - 1)
    return tuple(texts), tuple(codes)


def _joined(*parts: _Drawn | None) -> _Drawn | None:
    if any(part is None for part in parts):
        return None
    return (
        tuple(text for part in parts if part for text in part[0]),
        tuple(code for part in parts if part for code in part[1]),
    )


def _tail(slip: Slip, box: _Box) -> _Drawn | None:
    """L1: the copy on top, the patron part upright at the bottom."""
    x, y, width, height = box
    patron = _patron_rows(slip, whole=True)
    low = _height(patron)
    return _joined(
        _stacked(_copy_rows(slip, width), _Frame((x, y + low + PART_GAP, width, height - low - PART_GAP), 0)),
        _stacked(patron, _Frame((x, y, width, low), 0)),
    )


def _flag(slip: Slip, box: _Box) -> _Drawn | None:
    """L2: the copy on top, the surname large and turned along the bottom part."""
    x, y, width, height = box
    low = height * FLAG_SHARE
    frame = _Frame((x, y, width, low), 90)
    name = _name(slip)
    size = next((size for size in FLAG_SIZES if _fits(name, size, frame.width)), FLAG_SIZES[-1])
    rows: list[_Row] = [(name, size), *_patron_rows(slip, whole=True)[1:]]
    return _joined(
        _stacked(_copy_rows(slip, width), _Frame((x, y + low + PART_GAP, width, height - low - PART_GAP), 0)),
        _stacked(rows, frame),
    )


def _both_ends(slip: Slip, box: _Box) -> _Drawn | None:
    """L3: Tail, with the name and the code again at the top, turned over."""
    x, y, width, height = box
    turned = _patron_rows(slip, whole=False)
    high = _height(turned)
    return _joined(
        _stacked(turned, _Frame((x, y + height - high, width, high), 180)),
        _tail(slip, (x, y, width, height - high - PART_GAP)),
    )


def _card(slip: Slip, box: _Box) -> _Drawn | None:
    """L4: the copy left, the patron right."""
    x, y, width, height = box
    left = (width - PART_GAP) * 0.55
    right = width - PART_GAP - left
    return _joined(
        _stacked(_copy_rows(slip, left), _Frame((x, y, left, height), 0)),
        _stacked(_patron_rows(slip, whole=True), _Frame((x + left + PART_GAP, y, right, height), 0)),
    )


_ARRANGERS: Final = MappingProxyType(
    {SlipLayout.TAIL: _tail, SlipLayout.FLAG: _flag, SlipLayout.BOTH_ENDS: _both_ends, SlipLayout.CARD: _card}
)


# ── The PDF ─────────────────────────────────────────────────────────────────

#: The stroke of a crop tick, as thin as `labels`' cut marks.
_HAIRLINE: Final = 0.25


def render_pdf(plan: Plan) -> bytes:
    """The plan as a PDF, one page per sheet, the same bytes for the same plan."""
    out = io.BytesIO()
    canvas = Canvas(out, pagesize=(plan.format.page_width, plan.format.page_height), invariant=1)
    by_sheet: dict[int, list[Placed]] = {}
    for slip in plan.placed:
        by_sheet.setdefault(slip.sheet, []).append(slip)
    for sheet in range(plan.sheets):
        for slip in by_sheet.get(sheet, []):
            _draw(canvas, slip)
        canvas.setLineWidth(_HAIRLINE)
        for tick in plan.ticks:
            canvas.line(tick.x1, tick.y1, tick.x2, tick.y2)
        canvas.showPage()
    canvas.save()
    return out.getvalue()


def _draw(canvas: Canvas, slip: Placed) -> None:
    for text in slip.texts:
        canvas.saveState()
        canvas.translate(text.x, text.y)
        canvas.rotate(text.angle)
        canvas.setFont(labels.FONT_NAME, text.size)
        canvas.drawString(0, 0, text.text)
        canvas.restoreState()
    for code in slip.codes:
        canvas.saveState()
        canvas.translate(code.x, code.y)
        canvas.rotate(code.angle)
        labels.barcode(SYMBOLOGY, code.value, code.module, code.height).drawOn(canvas, 0, 0)
        canvas.restoreState()
