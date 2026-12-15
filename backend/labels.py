"""Spine and item labels and library cards: where each one goes on a sheet, and
the sheet as a PDF.

Two steps with a seam between them. `layout` decides everything a printer is
told: which copies get a label, which are refused and why, the page and slot
each label takes, and every line of text and every bar group at its coordinate
on the page. `render_pdf` only draws what `layout` placed. A thermal printer's
command stream would be a second renderer over the same `Plan`, which is why no
coordinate is decided while drawing.

**A library card is a third label over the same geometry**, laid out by
`layout_cards`: the same stocks, profiles, start position and PDF. It is not a
`LabelKind`, because a print job of labels names copies and a card names a
patron; `Placed.subject_id` is either. A card carries the library's name, the
patron's name, the card number in bars and digits, and an optional valid until
line, and nothing else: `Card` has no field for an address, an email or a
phone, so none can reach the sheet.

**A stock, a printer profile and a start position are three things.** The
stock is the sheet as its manufacturer cut it (`Stock`, a vendored table
refused at import like `registry.ENTRIES`); a profile is how one printer misses
that sheet (`PrinterProfile`); the start position lets a half used sheet be fed
again. Coordinates are PDF points from the page's bottom left corner.

**Refused, never printed wrong.** A copy that cannot carry a correct label is
returned in `Plan.refused` with a `LabelRefusal`, counted, and gets no slot: a blank
spine or a truncated call number shelves a book in the wrong place, and a label
in boxes is one nobody can read. A title is the one text that is shortened
instead, since it is a convenience on a label rather than an address.

**The embedded font is DejaVu Sans** (`fonts/DejaVuSans.ttf`, its licence in
`fonts/LICENSE.txt` and in the image's third party notices). ReportLab's
standard fonts draw Latin 1 only; this one draws Latin, Greek and Cyrillic, and
a text holding a character it has no glyph for refuses the label as
`LabelRefusal.CANNOT_DRAW` rather than printing an empty box. So does right to left
text: the font has Hebrew and Arabic glyphs, but ReportLab has no shaper here
and would lay them out left to right, Arabic unjoined, which reads wrong.

**Member text is drawn with `Canvas.drawString` only**, never through
`Paragraph` or any other ReportLab markup, and nothing here draws an image:
that markup interprets the text it is given, and an `<img>` in a title would
have the server open a file or fetch a URL.

Pure: no database and no request. The caller resolves the copies through
`Shelf`, so nothing here can widen what a member sees.
"""

import io
import math
import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import partial
from pathlib import Path
from types import MappingProxyType
from typing import Final, Protocol

from reportlab.graphics.barcode.code39 import Standard39
from reportlab.graphics.barcode.code128 import Code128
from reportlab.graphics.barcode.common import Barcode
from reportlab.lib.units import inch, mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

import accession
import authors
import filing
from enums import FilingRuleName, LabelKind, LabelRefusal, OwnershipStatus

FONT_NAME: Final = "DejaVuSans"
_FONT: Final = TTFont(FONT_NAME, str(Path(__file__).parent / "fonts" / "DejaVuSans.ttf"))
pdfmetrics.registerFont(_FONT)

#: What a label keeps clear inside its own edge, so a sheet fed a little askew
#: still has every character on the label.
PADDING: Final = 1.5 * mm

#: Line height as a multiple of the type size.
LEADING: Final = 1.2

#: The type sizes a spine label tries, largest first. The smallest is the floor
#: below which a call number is refused rather than printed: six points is about
#: the smallest a reader at arm's length from a shelf can still read.
SPINE_SIZES: Final = tuple(size / 2 for size in range(28, 11, -1))
ITEM_SIZES: Final = tuple(size / 2 for size in range(18, 11, -1))

#: The narrowest bar a label may print, the X dimension. 0.25 mm (10 mil) is
#: what an ordinary office laser holds and an ordinary wedge reads; a label
#: whose code would need a narrower one is refused.
MIN_MODULE: Final = 0.25 * mm
#: The widest: past this a code grows wider without reading any better.
MAX_MODULE: Final = 0.5 * mm
#: The quiet zone either side, in modules: the minimum ISO/IEC 15417 and
#: 16388 set for Code 128 and Code 39. Passed explicitly, because ReportLab's
#: default is at least a quarter inch, which a 38 mm label cannot spare.
QUIET_MODULES: Final = 10
#: The shortest bars an item label prints.
MIN_BAR_HEIGHT: Final = 5 * mm

#: How far a printer profile may move a sheet, either way on either axis. A
#: printer that misses by more than this needs mending rather than a profile.
MAX_OFFSET_MM: Final = 5
MAX_OFFSET: Final = MAX_OFFSET_MM * mm

#: The longest side a stock's page may have: 200 inches, the largest page PDF
#: allows (ISO 32000, Annex C). A stock past it is a typing error. Written in
#: millimetres times `mm`, the conversion a stock typed in millimetres takes,
#: so a page of exactly `MAX_PAGE_MM` is not refused by the last place.
MAX_PAGE_MM: Final = 5080
MAX_PAGE: Final = MAX_PAGE_MM * mm

#: The most labels a stock's sheet may hold. Far past any manufacturer's
#: sheet, so a stock past it is a typing error; it also bounds the outlines a
#: calibration page draws and the start position a print job may carry.
MAX_PER_SHEET: Final = 1000

#: PDF points to a millimetre: the figure `MAX_OFFSET` and the stocks are
#: written in, so a length typed in millimetres converts by it. A second
#: spelling of the same ratio may round differently in the last place, which
#: is enough to refuse an offset of exactly 5 mm.
POINTS_PER_MM: Final[float] = mm

#: The type sizes a card tries, largest first, down to the item label's floor.
CARD_SIZES: Final = SPINE_SIZES
#: The lines of type a card keeps room for above its code: the library, the
#: patron, and the valid until line, whether or not the card carries it.
CARD_TEXT_ROWS: Final = 3
#: The tallest bars a card prints. A card has height to spare, and bars taller
#: than a wedge's window read no better.
CARD_BAR_HEIGHT: Final = 12 * mm
#: What a card keeps clear inside its edge, wider than a label's `PADDING`:
#: a card cut by hand a millimetre off still keeps 2 mm round its type, and
#: gLabels gives the business card stocks a 3.2 mm margin.
CARD_PADDING: Final = 3 * mm

#: What a shortened title ends with.
_ELLIPSIS: Final = "\N{HORIZONTAL ELLIPSIS}"


@dataclass(frozen=True)
class Notation:
    """One of a copy's class numbers, as `classifications` stores it."""

    scheme: str
    number: str
    #: `classifications.sort_key`: what `filing.sort_key_under` returned for it.
    sort_key: str


@dataclass(frozen=True)
class Copy:
    """What a label is made from: one Book row and its instance's class numbers."""

    book_id: int
    title: str
    author: str | None
    accession: str | None
    ownership: OwnershipStatus
    location: str | None = None
    classifications: tuple[Notation, ...] = ()
    #: The copy's own call number, printed in place of its class numbers.
    call_number: str | None = None
    #: Its collection's call number prefix, printed before the call number.
    prefix: str | None = None


class CardHolder(Protocol):
    """What a card is made from: `models.Patron`, read by these three alone."""

    @property
    def id(self) -> int: ...
    @property
    def card_number(self) -> str: ...
    @property
    def full_name(self) -> str: ...


@dataclass(frozen=True)
class Card:
    """What a library card is made from. Every field but the id is drawn on it."""

    patron_id: int
    #: What the bars encode, exactly: no prefix and no wrapper, so a wedge
    #: and a camera both hand the desk the stored number.
    number: str
    name: str
    #: The valid until line, worded by the caller in the library's language,
    #: since the sheet is drawn with no locale. None draws nothing and leaves
    #: its row empty (`CARD_TEXT_ROWS`), so turning the line on never moves the
    #: code; a line wider than the other texts may set a smaller type.
    valid_until: str | None = None

    @classmethod
    def of(cls, patron: CardHolder, valid_until: str | None = None) -> Card:
        """The card of `patron`, read through `CardHolder` alone."""
        return cls(patron.id, patron.card_number, patron.full_name, valid_until)


class NoLibraryName(ValueError):
    """`layout_cards` was handed a library name that draws nothing.

    Its own type so a door can answer it as the setting it is, judged by the
    one predicate that also draws the name: a door testing the name itself
    could pass one this refuses, and the job would be a 500.
    """


@dataclass(frozen=True)
class SheetScheme:
    """The one scheme a sheet prints, and the rule its numbers file and break under."""

    code: str
    filing: FilingRuleName


@dataclass(frozen=True)
class Options:
    """What a label carries beyond its kind's one required text."""

    #: A spine's three letter author mark, under the call number.
    author_mark: bool = True
    #: An item label's call number, above the code.
    call_number: bool = False
    #: An item label's shelf location. Off by default: it is prose that changes
    #: when a book moves, and a label outlives the move.
    location: bool = False


@dataclass(frozen=True)
class Stock:
    """One sheet of labels as its manufacturer cut it. Lengths are points.

    Labels run left to right, then top to bottom. `left` and `top` place the
    first label's top left corner; the pitches are from one label's corner to
    the next one's.
    """

    name: str
    #: Where the geometry was read from.
    source: str
    page_width: float
    page_height: float
    columns: int
    rows: int
    label_width: float
    label_height: float
    left: float
    top: float
    pitch_across: float
    pitch_down: float
    #: Only for drawing the label's outline on a preview or calibration page.
    corner_radius: float
    #: How an item label or a card on this stock prints its code: one of
    #: `accession.LABEL_SYMBOLOGIES`.
    symbology: str
    #: Whether the sheet is cut by hand, so each label is printed with a mark
    #: outside each corner (`render_pdf`). A die cut sheet has none: a mark
    #: would print on the backing or the next label.
    cut_marks: bool

    @property
    def per_sheet(self) -> int:
        return self.columns * self.rows


@dataclass(frozen=True)
class PrinterProfile:
    """How far one printer misses a sheet, applied to every label it prints.

    Positive `right` moves the print right and positive `down` moves it down,
    as a member measures the miss on a calibration page.
    """

    name: str
    right: float = 0.0
    down: float = 0.0

    def __post_init__(self) -> None:
        # Written as `not ... <=` so a NaN, which every comparison answers False,
        # is refused too: it would reach the content stream as `nan`.
        if not (abs(self.right) <= MAX_OFFSET and abs(self.down) <= MAX_OFFSET):
            raise ValueError(f"a printer profile moves a sheet by at most {MAX_OFFSET / mm:g} mm")


NO_PROFILE: Final = PrinterProfile("none")


@dataclass(frozen=True)
class Line:
    """One line of text, left aligned at `x` on its baseline `y`."""

    text: str
    size: float
    x: float
    y: float


@dataclass(frozen=True)
class Bars:
    """A code's bar group. `x` is the left edge of its quiet zone, `y` the bars' foot."""

    symbology: str
    value: str
    x: float
    y: float
    module: float
    height: float


@dataclass(frozen=True)
class Placed:
    """One label on one sheet, with everything drawn on it."""

    #: The copy's book id, or on a card the patron's id; zero on a calibration page.
    subject_id: int
    #: Zero based, as is `slot`, which counts across the sheet from its top left.
    page: int
    slot: int
    x: float
    y: float
    width: float
    height: float
    lines: tuple[Line, ...]
    bars: Bars | None = None


@dataclass(frozen=True)
class Refused:
    #: `Placed.subject_id`.
    subject_id: int
    #: The copy's title, or on a card the patron's name.
    title: str
    reason: LabelRefusal


@dataclass(frozen=True)
class Plan:
    """A print job, laid out: what `render_pdf` draws and the dialog reports."""

    stock: Stock
    pages: int
    placed: tuple[Placed, ...]
    refused: tuple[Refused, ...] = field(default=())


# ── The symbologies ─────────────────────────────────────────────────────────

#: How each symbology `accession.LABEL_SYMBOLOGIES` names is drawn.
#:
#: **Code 39 is drawn with `checksum=0`.** ReportLab's `Standard39` appends a
#: mod 43 check character by default, so a wedge set to read without check
#: verification types ten characters, which `accession.classify` reads as
#: unreadable. The Damm digit is the data's own check. Code 128's check is
#: mandatory and every reader strips it.
SYMBOLOGIES: Final[Mapping[str, Callable[..., Barcode]]] = MappingProxyType(
    {
        "code128": Code128,
        "code39": lambda value, **kwargs: Standard39(value, checksum=0, **kwargs),
    }
)


def barcode(symbology: str, value: str, module: float, height: float) -> Barcode:
    """The ReportLab drawing of `value`, quiet zones included in its width."""
    quiet = QUIET_MODULES * module
    return SYMBOLOGIES[symbology](
        value, barWidth=module, barHeight=height, lquiet=quiet, rquiet=quiet, humanReadable=0
    )


def module_for(symbology: str, value: str, width: float) -> float | None:
    """The widest module up to `MAX_MODULE` at which the code fits `width`, or None.

    The width is linear in the module once the quiet zones scale with it, so
    one drawing at a module of one point measures every module.
    """
    module = min(MAX_MODULE, width / barcode(symbology, value, 1.0, 1.0).width)
    return module if module >= MIN_MODULE else None


def code128_runs(value: str) -> tuple[int, ...]:
    """The widths in modules of `value`'s Code 128 bars and the spaces between them, a bar first.

    For a screen to draw (a patron's card on their phone), from the encoding
    `barcode` prints, so the phone and the printed card scan alike. Read off
    ReportLab's decomposition, where a capital is a bar and a small letter a
    space, `a` one module wide; the quiet zones are the drawer's. The three
    steps are what ReportLab runs before it draws: a fresh code holds none.
    """
    code = Code128(value)
    code.validate()
    code.encode()
    return tuple(ord(part.lower()) - ord("a") + 1 for part in code.decompose())


# ── Text ────────────────────────────────────────────────────────────────────


#: Bidirectional classes drawn right to left (`R`, `AL`, `AN`) and the
#: embedding and isolate controls. Without a shaper they would print reversed.
_RIGHT_TO_LEFT: Final = frozenset(
    {"R", "AL", "AN", "RLE", "RLO", "RLI", "LRE", "LRO", "LRI", "FSI", "PDF", "PDI"}
)


def can_draw(text: str) -> bool:
    """Whether every character of `text` has a glyph and is drawn left to right."""
    glyphs = _FONT.face.charToGlyph
    return all(
        ord(character) in glyphs and unicodedata.bidirectional(character) not in _RIGHT_TO_LEFT
        for character in text
    )


def _width(text: str, size: float) -> float:
    return float(pdfmetrics.stringWidth(text, FONT_NAME, size))


def shortened(text: str, size: float, width: float) -> str:
    """`text`, cut at a character and ended with an ellipsis, so it fits `width`.

    One pass over the glyph widths rather than a measure per dropped character,
    which was quadratic in a title of `TITLE_MAX` and ran for every copy.
    """
    if _width(text, size) <= width:
        return text
    room = width - _width(_ELLIPSIS, size)
    advance = 0.0
    kept = 0
    for index, character in enumerate(text):
        advance += _width(character, size)
        if advance > room:
            break
        if not character.isspace():
            kept = index + 1
    # The sum of single widths and the width of the whole may differ in the
    # last place, so the result is measured as a whole before it is trusted.
    while kept and _width(text[:kept].rstrip() + _ELLIPSIS, size) > width:
        kept -= 1
    return text[:kept].rstrip() + _ELLIPSIS if kept else ""


#: Particles that begin a surname when written with a capital, as in `Le Guin`,
#: `De la Mare` or `Van Dyke`. Written in lower case (`Vincent van Gogh`,
#: `Charles de Gaulle`) the sort name leaves them after the forenames instead.
_PARTICLES: Final = frozenset(
    {"da", "de", "del", "della", "der", "des", "di", "du", "la", "le", "ten", "ter", "van", "von"}
)
#: What follows a name without being part of its sort name.
_SUFFIXES: Final = frozenset({"jr", "sr", "ii", "iii", "iv"})
_ROLE: Final = re.compile(r"\s*[(\[][^)\]]*[)\]]\s*$")


def _sort_words(name: str) -> list[str]:
    """The words of one author's name, without a trailing role or suffix."""
    words = _ROLE.sub("", name).split()
    while len(words) > 1 and words[-1].strip(".").lower() in _SUFFIXES:
        words.pop()
    return words


def _surname_start(words: list[str]) -> int:
    """Where the sort name begins: the last word, widened over capitalised particles."""
    start = len(words) - 1
    while start > 0 and words[start - 1].lower() in _PARTICLES:
        start -= 1
    while start < len(words) - 1 and not words[start][:1].isupper():
        start += 1
    return start


def author_mark(author: str | None) -> str:
    """The first three letters of the first author's sort name, in capitals.

    `books.author` holds names in display order and no sort name, so the sort
    name is computed: the last word, after a trailing role such as `(ed.)` and
    a suffix such as `Jr.` are dropped, and with the particles before it when
    the first of them is capitalised. `Ursula K. Le Guin` marks `LEG` and
    `Vincent van Gogh` `GOG`. A surname of two words without a particle, as
    `García Márquez` is, cannot be told from a middle name, and marks `MAR`.
    """
    names = authors.split_authors(author)
    if not names:
        return ""
    words = _sort_words(names[0])
    if not words:
        return ""
    start = _surname_start(words)
    letters = [character for word in words[start:] for character in word if character.isalpha()]
    return "".join(letters).upper()[:3]


# ── What each copy prints ───────────────────────────────────────────────────


def _call_number(copy: Copy, scheme: SheetScheme) -> Notation | None:
    """The number this copy's labels print under `scheme`, and the key it is placed by.

    Its own call number where it has one (ticket 870), on any sheet, filed by
    the sheet's rule; otherwise the number `BookSort` files it by under
    `scheme`, its lowest key there.
    """
    if copy.call_number:
        own = copy.call_number
        return Notation(scheme=scheme.code, number=own, sort_key=filing.sort_key_under(scheme.filing, own))
    numbers = [notation for notation in copy.classifications if notation.scheme == scheme.code]
    return min(numbers, key=lambda notation: (notation.sort_key, notation.number), default=None)


@dataclass(frozen=True)
class _Content:
    """A copy's texts before they meet a label, and what orders it on the sheet."""

    order: tuple[str, int]
    #: Texts that must print whole or refuse the label.
    whole: tuple[str, ...]
    #: Texts shortened to fit, above `whole` on an item label.
    shortened: tuple[str, ...] = ()
    #: An item label's accession number; empty on a spine.
    code: str = ""


def _spine_content(copy: Copy, scheme: SheetScheme, options: Options) -> _Content | LabelRefusal:
    notation = _call_number(copy, scheme)
    if notation is None:
        return LabelRefusal.NO_CALL_NUMBER
    lines = filing.rule_named(scheme.filing).spine_lines(_drawn(notation.number))
    if copy.prefix:
        # Its own top line, as Evergreen prints a prefix: `REF` above `155.9`.
        lines = (_drawn(copy.prefix), *lines)
    mark = author_mark(copy.author) if options.author_mark else ""
    return _Content(order=(notation.sort_key, copy.book_id), whole=(*lines, mark) if mark else lines)


def _item_content(copy: Copy, scheme: SheetScheme, options: Options) -> _Content | LabelRefusal:
    if copy.accession is None:
        return LabelRefusal.NO_ACCESSION
    notation = _call_number(copy, scheme) if options.call_number else None
    whole = (_drawn(" ".join(filter(None, (copy.prefix, notation.number)))),) if notation else ()
    shortened: tuple[str, ...] = (_drawn(copy.title),)
    if options.location and copy.location:
        shortened = (*shortened, _drawn(copy.location))
    return _Content(
        order=(copy.accession, copy.book_id), whole=whole, shortened=shortened, code=copy.accession
    )


def _drawn(text: str) -> str:
    """`text` composed, so a letter and its accent stored apart print as one glyph,
    and each run of whitespace one space, so an imported title holding a newline
    or a tab is not refused for a character nobody can see."""
    return " ".join(unicodedata.normalize("NFC", text).split())


# ── Fitting a label ─────────────────────────────────────────────────────────


def _fit_spine(content: _Content, stock: Stock) -> tuple[Line, ...] | None:
    """The spine's lines centred in a label whose bottom left is the origin, or None."""
    width = stock.label_width - 2 * PADDING
    height = stock.label_height - 2 * PADDING
    for size in SPINE_SIZES:
        step = size * LEADING
        if len(content.whole) * step > height or any(_width(text, size) > width for text in content.whole):
            continue
        top = (stock.label_height + len(content.whole) * step) / 2
        return tuple(
            Line(text, size, (stock.label_width - _width(text, size)) / 2, top - step * index - size)
            for index, text in enumerate(content.whole)
        )
    return None


def _fit_item(content: _Content, stock: Stock) -> tuple[tuple[Line, ...], Bars] | None:
    """The item label's texts at its top, its code below them and the digits beneath, or None."""
    rows = len(content.shortened) + len(content.whole) + 1
    return _fit_coded(content, stock, ITEM_SIZES, rows=rows, tallest=math.inf, padding=PADDING)


def _fit_card(content: _Content, stock: Stock) -> tuple[tuple[Line, ...], Bars] | None:
    """A card's texts at its top, its code above the digits at its foot, or None.

    Room for `CARD_TEXT_ROWS` is kept whether or not the card carries its valid
    until line, so the line never moves the code. Every text must fit at one
    size, so a valid until line wider than the others may set a smaller type.
    """
    return _fit_coded(
        content, stock, CARD_SIZES, rows=CARD_TEXT_ROWS + 1, tallest=CARD_BAR_HEIGHT, padding=CARD_PADDING
    )


def _fit_coded(
    content: _Content, stock: Stock, sizes: Sequence[float], *, rows: int, tallest: float, padding: float
) -> tuple[tuple[Line, ...], Bars] | None:
    """`content`'s texts at the label's top and its code above the digits at its foot, or None.

    `rows` is the lines of type the label keeps room for, the digits among
    them; the bars take the height left over, up to `tallest`. Everything
    stays `padding` inside the label's edge.
    """
    width = stock.label_width - 2 * padding
    module = module_for(stock.symbology, content.code, width)
    if module is None:
        return None
    for size in sizes:
        step = size * LEADING
        if any(_width(text, size) > width for text in (*content.whole, content.code)):
            continue
        bar_height = min(tallest, stock.label_height - 2 * padding - rows * step)
        if bar_height < MIN_BAR_HEIGHT:
            continue
        texts = [shortened(text, size, width) for text in content.shortened] + list(content.whole)
        top = stock.label_height - padding
        lines = [Line(text, size, padding, top - step * index - size) for index, text in enumerate(texts)]
        centred = (stock.label_width - _width(content.code, size)) / 2
        digits = Line(content.code, size, centred, padding + step - size)
        drawn_width = barcode(stock.symbology, content.code, module, bar_height).width
        bars = Bars(
            stock.symbology,
            content.code,
            (stock.label_width - drawn_width) / 2,
            padding + step,
            module,
            bar_height,
        )
        return (*lines, digits), bars
    return None


def _drawable(content: _Content) -> bool:
    return all(can_draw(text) for text in (*content.whole, *content.shortened))


# ── Layout ──────────────────────────────────────────────────────────────────

#: A label fitted to its own corner: what orders it on the sheet, its lines and its bars.
_Fitting = tuple[tuple[str, int], tuple[Line, ...], Bars | None]


def layout(
    copies: Iterable[Copy],
    kind: LabelKind,
    stock: Stock,
    scheme: SheetScheme,
    *,
    profile: PrinterProfile = NO_PROFILE,
    start_at: int = 0,
    options: Options = Options(),
) -> Plan:
    """Every copy placed on `stock`, or refused with its reason.

    Spines come off the sheet in shelf order under `scheme` and item labels in
    accession order, so a sheet is applied in the order the books stand.
    `start_at` is the first slot used on the first sheet, counted from zero:
    the slots before it stay empty so a half used sheet can be fed again.
    """
    return _sheet(
        ((copy.book_id, copy.title, _fitted(copy, kind, stock, scheme, options)) for copy in copies),
        stock,
        profile,
        start_at,
    )


def layout_cards(
    cards: Iterable[Card],
    library: str,
    stock: Stock,
    *,
    profile: PrinterProfile = NO_PROFILE,
    start_at: int = 0,
) -> Plan:
    """Every card placed on `stock`, or refused with its reason, as `layout` places labels.

    `library` is the library's name, at the top of every card. Raises
    `NoLibraryName` for a blank one: a card without its issuer is a number nobody
    can return. Cards come off the sheet by the patron's name, then id.
    """
    if not _drawn(library):
        raise NoLibraryName("a card needs the library's name")
    return _sheet(
        ((card.patron_id, card.name, _fitted_card(card, library, stock)) for card in cards),
        stock,
        profile,
        start_at,
    )


def _sheet(
    fittings: Iterable[tuple[int, str, _Fitting | LabelRefusal]],
    stock: Stock,
    profile: PrinterProfile,
    start_at: int,
) -> Plan:
    """Each subject's fitted label placed in its order from `start_at`, or listed as refused.

    `fittings` is read only once `start_at` is judged, so a job off the sheet
    fits nothing.
    """
    if not 0 <= start_at < stock.per_sheet:
        raise ValueError(f"start_at must be within the sheet's {stock.per_sheet} slots")
    fitted: list[tuple[tuple[str, int], int, tuple[Line, ...], Bars | None]] = []
    refused: list[Refused] = []
    for subject_id, title, drawn in fittings:
        if isinstance(drawn, LabelRefusal):
            refused.append(Refused(subject_id, title, drawn))
        else:
            fitted.append((drawn[0], subject_id, drawn[1], drawn[2]))
    fitted.sort(key=lambda entry: entry[0])
    placed = tuple(
        _place(subject_id, start_at + index, lines, bars, stock, profile)
        for index, (_, subject_id, lines, bars) in enumerate(fitted)
    )
    pages = (start_at + len(placed) + stock.per_sheet - 1) // stock.per_sheet if placed else 0
    return Plan(stock=stock, pages=pages, placed=placed, refused=tuple(refused))


def _fitted(
    copy: Copy, kind: LabelKind, stock: Stock, scheme: SheetScheme, options: Options
) -> _Fitting | LabelRefusal:
    """One copy's label relative to its own corner, or why it gets none."""
    refusal = _off_the_shelf(copy)
    if refusal is not None:
        return refusal
    content = (_spine_content if kind is LabelKind.SPINE else _item_content)(copy, scheme, options)
    if isinstance(content, LabelRefusal):
        return content
    if not _drawable(content):
        return LabelRefusal.CANNOT_DRAW
    return _fit_copy(content, kind, stock)


def _off_the_shelf(copy: Copy) -> LabelRefusal | None:
    """Why a copy not on the shelf gets no label, or None for one that is."""
    # `==`, not `is`: the column is a String, so a loaded row holds the bare str.
    if copy.ownership == OwnershipStatus.WITHDRAWN:
        return LabelRefusal.WITHDRAWN
    if copy.ownership == OwnershipStatus.LOST:
        return LabelRefusal.LOST
    if copy.ownership != OwnershipStatus.OWNED:
        return LabelRefusal.NOT_OWNED
    return None


def _fit_copy(content: _Content, kind: LabelKind, stock: Stock) -> _Fitting | LabelRefusal:
    """A drawable copy's content fitted to one label of `kind`, or `DOES_NOT_FIT`."""
    if kind is LabelKind.SPINE:
        lines = _fit_spine(content, stock)
        return LabelRefusal.DOES_NOT_FIT if lines is None else (content.order, lines, None)
    item = _fit_item(content, stock)
    return LabelRefusal.DOES_NOT_FIT if item is None else (content.order, *item)


def _fitted_card(card: Card, library: str, stock: Stock) -> _Fitting | LabelRefusal:
    """One card relative to its own corner, or why it gets none.

    Every text prints whole or refuses the card: a shortened name on an
    identity card reads as an error.
    """
    name = _drawn(card.name)
    valid_until = (_drawn(card.valid_until),) if card.valid_until else ()
    content = _Content(
        order=(name.casefold(), card.patron_id), whole=(_drawn(library), name, *valid_until), code=card.number
    )
    if not _drawable(content):
        return LabelRefusal.CANNOT_DRAW
    fitted = _fit_card(content, stock)
    return LabelRefusal.DOES_NOT_FIT if fitted is None else (content.order, *fitted)


def _place(
    subject_id: int,
    position: int,
    lines: Sequence[Line],
    bars: Bars | None,
    stock: Stock,
    profile: PrinterProfile,
) -> Placed:
    """A fitted label moved to its slot, and by the printer's miss."""
    page, slot = divmod(position, stock.per_sheet)
    row, column = divmod(slot, stock.columns)
    x = stock.left + column * stock.pitch_across + profile.right
    y = stock.page_height - (stock.top + row * stock.pitch_down) - stock.label_height - profile.down
    return Placed(
        subject_id=subject_id,
        page=page,
        slot=slot,
        x=x,
        y=y,
        width=stock.label_width,
        height=stock.label_height,
        lines=tuple(replace(line, x=line.x + x, y=line.y + y) for line in lines),
        bars=None if bars is None else replace(bars, x=bars.x + x, y=bars.y + y),
    )


# ── The PDF ─────────────────────────────────────────────────────────────────


#: How far a cut mark stands off its corner, so a cut along it leaves no ink
#: on the card, and how long it is.
CUT_MARK_GAP: Final = 1 * mm
CUT_MARK_LENGTH: Final = 3 * mm

#: The stroke of a cut mark and of a calibration outline: thin, so a half
#: millimetre miss shows.
_HAIRLINE: Final = 0.25


def render_pdf(plan: Plan) -> bytes:
    """The plan as a PDF, one page per sheet, with cut marks where the stock has them."""
    return _rendered(plan, partial(_draw_label, cut_marks=plan.stock.cut_marks))


def _rendered(plan: Plan, draw: Callable[[Canvas, Placed], None]) -> bytes:
    """Each sheet of `plan` as a PDF page, every placed label drawn by `draw`.

    **`invariant=1`**, which drops the creation date and the random document id
    ReportLab writes otherwise, so the same plan is the same bytes and a test
    can pin it.
    """
    out = io.BytesIO()
    canvas = Canvas(out, pagesize=(plan.stock.page_width, plan.stock.page_height), invariant=1)
    by_page: dict[int, list[Placed]] = {}
    for label in plan.placed:
        by_page.setdefault(label.page, []).append(label)
    for page in range(plan.pages):
        for label in by_page.get(page, []):
            draw(canvas, label)
        canvas.showPage()
    canvas.save()
    return out.getvalue()


def _draw_label(canvas: Canvas, label: Placed, *, cut_marks: bool) -> None:
    for line in label.lines:
        canvas.setFont(FONT_NAME, line.size)
        canvas.drawString(line.x, line.y, line.text)
    if label.bars is not None:
        bars = label.bars
        barcode(bars.symbology, bars.value, bars.module, bars.height).drawOn(canvas, bars.x, bars.y)
    if cut_marks:
        _draw_cut_marks(canvas, label)


def _draw_cut_marks(canvas: Canvas, label: Placed) -> None:
    """Both edges at each corner carried outward past it, `CUT_MARK_GAP` off.

    Where the labels on a sheet touch, a mark at an inner corner lies on the
    line between two of them, so the cut that parts them takes it away.
    """
    canvas.setLineWidth(_HAIRLINE)
    near, far = CUT_MARK_GAP, CUT_MARK_GAP + CUT_MARK_LENGTH
    for x, outward_x in ((label.x, -1), (label.x + label.width, 1)):
        for y, outward_y in ((label.y, -1), (label.y + label.height, 1)):
            canvas.line(x + outward_x * near, y, x + outward_x * far, y)
            canvas.line(x, y + outward_y * near, x, y + outward_y * far)


# ── The calibration page ────────────────────────────────────────────────────

#: How far each arm of a corner's crosshair reaches past the corner.
CROSSHAIR: Final = 2 * mm


def calibration(stock: Stock, profile: PrinterProfile) -> Plan:
    """One sheet with every slot placed and nothing on its labels.

    Placed by `_place`, the function that places a print job's labels, so an
    outline `render_calibration` draws is where that printer prints a label.
    Every `Placed.subject_id` is zero: a calibration page labels nothing.
    """
    placed = tuple(_place(0, slot, (), None, stock, profile) for slot in range(stock.per_sheet))
    return Plan(stock=stock, pages=1, placed=placed)


def render_calibration(plan: Plan) -> bytes:
    """Each placed label's outline, and a crosshair on each of its corners.

    Printed on the stock itself, the lines show how far the printer misses
    the die cut, which is what a profile's two offsets correct: a member
    measures the miss on the sheet and enters it.
    """
    return _rendered(plan, partial(_draw_outline, radius=plan.stock.corner_radius))


def _draw_outline(canvas: Canvas, label: Placed, radius: float) -> None:
    canvas.setLineWidth(_HAIRLINE)
    canvas.roundRect(label.x, label.y, label.width, label.height, radius)
    for x in (label.x, label.x + label.width):
        for y in (label.y, label.y + label.height):
            canvas.line(x - CROSSHAIR, y, x + CROSSHAIR, y)
            canvas.line(x, y - CROSSHAIR, x, y + CROSSHAIR)


# ── The built in stocks ─────────────────────────────────────────────────────

#: Every Avery figure is read from the gLabels template database, which transcribes
#: the manufacturers' template sheets: `templates/avery-iso-templates.xml` and
#: `templates/avery-us-templates.xml` at github.com/jimevins/glabels-qt, commit
#: 37901c15, entered in the unit that file gives. L7651 is listed there as
#: equivalent to Avery 8651 and L7160 to Avery 7160.
_GLABELS: Final = "gLabels templates, glabels-qt 37901c15"

#: A card to cut from a plain sheet is ISO/IEC 7810 ID-1, the size of a bank
#: card (CR80), so it fits a wallet and a card sleeve and laminates in a pouch
#: made for it. Its corner radius is drawn on the calibration page only.
_ID_1: Final = "ISO/IEC 7810 ID-1, 85.60 by 53.98 mm, corner radius 3.18 mm"
_ID_1_WIDTH: Final = 85.60 * mm
_ID_1_HEIGHT: Final = 53.98 * mm
_ID_1_RADIUS: Final = 3.18 * mm


def _cards_to_cut(name: str, page_width: float, page_height: float, rows: int) -> Stock:
    """Two columns of `rows` ID-1 cards touching each other, centred on the page.

    Touching, so one cut parts two cards and the marks at the grid's edge show
    every cut line.
    """
    return Stock(
        name=name,
        source=f"{_ID_1}, centred",
        page_width=page_width,
        page_height=page_height,
        columns=2,
        rows=rows,
        label_width=_ID_1_WIDTH,
        label_height=_ID_1_HEIGHT,
        left=(page_width - 2 * _ID_1_WIDTH) / 2,
        top=(page_height - rows * _ID_1_HEIGHT) / 2,
        pitch_across=_ID_1_WIDTH,
        pitch_down=_ID_1_HEIGHT,
        corner_radius=_ID_1_RADIUS,
        symbology="code128",
        cut_marks=True,
    )


STOCKS: Final[Mapping[str, Stock]] = MappingProxyType(
    {
        stock.name: stock
        for stock in (
            # A4, 65 to a sheet, 38.1 by 21.2 mm: the spine stock.
            Stock(
                name="Avery L7651",
                source=f"{_GLABELS}, avery-iso-templates.xml, part 8651",
                page_width=210 * mm,
                page_height=297 * mm,
                columns=5,
                rows=13,
                label_width=108,
                label_height=60.09,
                left=13.32,
                top=30.90,
                pitch_across=115.09,
                pitch_down=60.09,
                corner_radius=5,
                symbology="code128",
                cut_marks=False,
            ),
            # A4, 21 to a sheet, 63.5 by 38.1 mm: the item stock.
            Stock(
                name="Avery L7160",
                source=f"{_GLABELS}, avery-iso-templates.xml, part 7160",
                page_width=210 * mm,
                page_height=297 * mm,
                columns=3,
                rows=7,
                label_width=181.4,
                label_height=108.0,
                left=21.2,
                top=43.9,
                pitch_across=187.2,
                pitch_down=108.0,
                corner_radius=5,
                symbology="code39",
                cut_marks=False,
            ),
            # Letter, 60 to a sheet, 1.75 by 0.666 in: the item stock. Too short for a
            # spine: an LCC number and its mark are six lines, which need 0.72 in at
            # the smallest type.
            Stock(
                name="Avery 8195",
                source=f"{_GLABELS}, avery-us-templates.xml, part 8195",
                page_width=8.5 * inch,
                page_height=11 * inch,
                columns=4,
                rows=15,
                label_width=1.75 * inch,
                label_height=0.666 * inch,
                left=0.297 * inch,
                top=0.531 * inch,
                pitch_across=2.031 * inch,
                pitch_down=0.666 * inch,
                corner_radius=0.063 * inch,
                symbology="code128",
                cut_marks=False,
            ),
            # Letter, 30 to a sheet, 2.625 by 1 in: the spine stock.
            Stock(
                name="Avery 5160",
                source=f"{_GLABELS}, avery-us-templates.xml, part 5160",
                page_width=8.5 * inch,
                page_height=11 * inch,
                columns=3,
                rows=10,
                label_width=2.625 * inch,
                label_height=1 * inch,
                left=0.15625 * inch,
                top=0.5 * inch,
                pitch_across=2.78125 * inch,
                pitch_down=1 * inch,
                corner_radius=0.0625 * inch,
                symbology="code39",
                cut_marks=False,
            ),
            # A4, 10 to a sheet, 80 by 50 mm name badge labels: a sticker put on a
            # blank card. Of the adhesive labels in that file no larger than ID-1,
            # the largest, 5.6 mm narrower and 4 mm shorter.
            Stock(
                name="Avery L4785",
                source=f"{_GLABELS}, avery-iso-templates.xml, part L4785",
                page_width=210 * mm,
                page_height=297 * mm,
                columns=2,
                rows=5,
                label_width=80 * mm,
                label_height=50 * mm,
                left=18 * mm,
                top=13 * mm,
                pitch_across=95 * mm,
                pitch_down=55 * mm,
                corner_radius=4 * mm,
                symbology="code128",
                cut_marks=False,
            ),
            # Letter, 10 to a sheet, 220 by 133 pt (77.6 by 46.9 mm) video tape face
            # labels: the sticker for Letter, chosen as L4785 is on A4.
            Stock(
                name="Avery 5997-Face",
                source=f"{_GLABELS}, avery-us-templates.xml, part 5997-Face",
                page_width=8.5 * inch,
                page_height=11 * inch,
                columns=2,
                rows=5,
                label_width=220,
                label_height=133,
                left=80,
                top=60.5,
                pitch_across=236,
                pitch_down=133,
                corner_radius=5,
                symbology="code128",
                cut_marks=False,
            ),
            # A4, 10 to a sheet, 85 by 54 mm business cards: the card itself, printed,
            # parted along the perforation and laminated. Of the card stock in that
            # file, the nearest to ID-1 with 32015, 0.6 mm narrower.
            Stock(
                name="Avery C32011-10",
                source=f"{_GLABELS}, avery-iso-templates.xml, part C32011-10",
                page_width=210 * mm,
                page_height=297 * mm,
                columns=2,
                rows=5,
                label_width=85 * mm,
                label_height=54 * mm,
                left=15 * mm,
                top=13.5 * mm,
                pitch_across=95 * mm,
                pitch_down=54 * mm,
                corner_radius=0,
                symbology="code128",
                cut_marks=False,
            ),
            # Letter, 10 to a sheet, 3.5 by 2 in business cards, as C32011-10 is on
            # A4. Of the card stock in that file, the nearest to ID-1 with 8373, by its
            # larger miss: 3.3 mm wider and 3.2 mm shorter.
            Stock(
                name="Avery 5371",
                source=f"{_GLABELS}, avery-us-templates.xml, part 5371",
                page_width=8.5 * inch,
                page_height=11 * inch,
                columns=2,
                rows=5,
                label_width=3.5 * inch,
                label_height=2 * inch,
                left=0.75 * inch,
                top=0.5 * inch,
                pitch_across=3.5 * inch,
                pitch_down=2 * inch,
                corner_radius=0,
                symbology="code128",
                cut_marks=False,
            ),
            # A built in name is a stored key and is shown untranslated, so it is a
            # part number or a size, never a phrase in one language.
            _cards_to_cut("ID-1, A4", 210 * mm, 297 * mm, rows=5),
            # Four rows, because five would leave 4.75 mm above and below, inside
            # most printers' unprintable margin.
            _cards_to_cut("ID-1, Letter", 8.5 * inch, 11 * inch, rows=4),
        )
    }
)

#: The longest code a stock must hold: every minted code is this long, and a
#: Code 128 run of digits is widest at an odd length, which nine is.
_PROBE: Final = accession.mint(accession.MAX_SERIAL)


def stock_refusals(stock: Stock) -> list[str]:
    """What is wrong with a stock: the check a built in one passes at import.

    A library's own stock is held to the same function, so one shipped and one
    entered in settings cannot be judged by two rules.
    """
    lengths = (
        stock.page_width,
        stock.page_height,
        stock.label_width,
        stock.label_height,
        stock.left,
        stock.top,
        stock.pitch_across,
        stock.pitch_down,
        stock.corner_radius,
    )
    if not all(math.isfinite(length) for length in lengths):
        # Every check below is a comparison, which a NaN answers False to, so
        # a NaN stock would pass them all and print `nan` into the PDF.
        return ["a length is not a finite number"]
    checks = {
        "page is larger than a PDF page may be": max(stock.page_width, stock.page_height) > MAX_PAGE,
        "symbology is not one a label may carry": stock.symbology not in accession.LABEL_SYMBOLOGIES,
        "grid is empty": stock.columns < 1 or stock.rows < 1,
        f"sheet holds more than {MAX_PER_SHEET} labels": stock.per_sheet > MAX_PER_SHEET,
        "a length is not positive": (
            min(stock.label_width, stock.label_height, stock.page_width, stock.page_height) <= 0
        ),
        # Drawn on a calibration page, where a radius past half the label's
        # shorter side would draw a shape no die cut has.
        "corner radius does not fit the label": not (
            0 <= 2 * stock.corner_radius <= min(stock.label_width, stock.label_height)
        ),
        "first label starts off the page": stock.left < 0 or stock.top < 0,
        "labels overlap across": stock.pitch_across < stock.label_width,
        "labels overlap down": stock.pitch_down < stock.label_height,
        "grid overflows the page across": (
            stock.left + (stock.columns - 1) * stock.pitch_across + stock.label_width > stock.page_width
        ),
        "grid overflows the page down": (
            stock.top + (stock.rows - 1) * stock.pitch_down + stock.label_height > stock.page_height
        ),
    }
    found = [problem for problem, broken in checks.items() if broken]
    probe = _Content(order=("", 0), whole=(), shortened=("",), code=_PROBE)
    if not found and _fit_item(probe, stock) is None:
        found.append(f"cannot hold a nine digit code at {MIN_MODULE / mm:g} mm a module")
    return found


def _refusals() -> list[str]:
    found: list[str] = []
    if set(SYMBOLOGIES) != set(accession.LABEL_SYMBOLOGIES):
        # What makes the printer read the constant the camera is held to.
        differ = set(SYMBOLOGIES) ^ set(accession.LABEL_SYMBOLOGIES)
        found.append(f"symbologies drawn and declared differ: {differ}")
    for name, stock in STOCKS.items():
        found.extend(f"{name}: {problem}" for problem in stock_refusals(stock))
    return found


if _broken := _refusals():
    raise RuntimeError(f"label stocks refused: {_broken}")
