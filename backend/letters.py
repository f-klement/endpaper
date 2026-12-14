"""Printed letters: the overdue notice on paper, laid out for a window envelope.

A letter goes to a patron the library has no email address for (ticket 876).
**A4, with the address where DIN 5008 form B puts it**, 20 mm from the left
and 45 mm from the top, so a DL or C5 window envelope shows it without a
second sheet. The library's name rides small at the head of that field as the
return line; the date, the subject and the body follow below it.

**Pure**, as `labels.py` and `slips.py` are: a `Letter` in, PDF bytes out, no
database and no request. What a letter says is the caller's
(`notifications.notice_letters`), so the mail and the paper read alike. Member
and patron text is drawn with `drawString` only, for `labels.py`'s reason, and
in its font, so a character it has no glyph for prints as it would on a label.
"""

import io
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen.canvas import Canvas

import labels

_PAGE_WIDTH, _PAGE_HEIGHT = A4
_LEFT: Final = 25 * mm
_RIGHT: Final = 20 * mm
_TOP: Final = 25 * mm
_BOTTOM: Final = 20 * mm
_TEXT_WIDTH: Final = _PAGE_WIDTH - _LEFT - _RIGHT

#: DIN 5008 form B's address field: its left edge, its top, and its width.
_FIELD_LEFT: Final = 20 * mm
_FIELD_TOP: Final = 45 * mm
_FIELD_WIDTH: Final = 85 * mm
#: The return line sits in the field's first 5 mm, the recipient below its
#: 17.7 mm supplementary zone, at most `_ADDRESS_LINES` of them.
_RETURN_BASELINE: Final = _FIELD_TOP + 4 * mm
_ADDRESS_TOP: Final = _FIELD_TOP + 17.7 * mm
_ADDRESS_LINES: Final = 6
#: The date, right aligned under the field, and the subject below it.
_DATE_BASELINE: Final = 98.4 * mm
_SUBJECT_BASELINE: Final = 110 * mm
_BODY_TOP: Final = 122 * mm

_RETURN_SIZE: Final = 7.0
_TEXT_SIZE: Final = 10.5
_SUBJECT_SIZE: Final = 13.0
_LEADING: Final = 5 * mm


@dataclass(frozen=True, slots=True)
class Letter:
    """One letter: who sends it, to whom, when, about what, and what it says.

    `sender` is the return line, empty for none. `address` is the recipient's
    lines, top to bottom. `body` is its lines, an empty one a paragraph's end;
    a line too long for the page is broken at spaces.
    """

    sender: str
    address: tuple[str, ...]
    date: str
    subject: str
    body: tuple[str, ...]


def render_pdf(letters: Sequence[Letter]) -> bytes:
    """The letters as one PDF, each from a fresh page, the same bytes for the same letters."""
    out = io.BytesIO()
    canvas = Canvas(out, pagesize=A4, invariant=1)
    for letter in letters:
        _draw(canvas, letter)
    canvas.save()
    return out.getvalue()


def _draw(canvas: Canvas, letter: Letter) -> None:
    if letter.sender:
        _text(canvas, (_FIELD_LEFT, _RETURN_BASELINE), _RETURN_SIZE, letter.sender, _FIELD_WIDTH)
    for index, line in enumerate(letter.address[:_ADDRESS_LINES]):
        _text(canvas, (_FIELD_LEFT, _ADDRESS_TOP + index * _LEADING), _TEXT_SIZE, line, _FIELD_WIDTH)
    canvas.setFont(labels.FONT_NAME, _TEXT_SIZE)
    canvas.drawRightString(_PAGE_WIDTH - _RIGHT, _PAGE_HEIGHT - _DATE_BASELINE, letter.date)
    _text(canvas, (_LEFT, _SUBJECT_BASELINE), _SUBJECT_SIZE, letter.subject, _TEXT_WIDTH)
    baseline = _BODY_TOP
    for line in _wrapped(letter.body):
        if baseline > _PAGE_HEIGHT - _BOTTOM:
            canvas.showPage()
            baseline = _TOP
        _text(canvas, (_LEFT, baseline), _TEXT_SIZE, line, _TEXT_WIDTH)
        baseline += _LEADING
    canvas.showPage()


def _wrapped(body: Sequence[str]) -> list[str]:
    """The body's lines broken to the text width; an empty line stays one, a paragraph's end."""
    return [part for line in body for part in (_split(line) or [""])]


def _split(line: str) -> list[str]:
    return list(simpleSplit(line, labels.FONT_NAME, _TEXT_SIZE, _TEXT_WIDTH))


def _text(canvas: Canvas, at: tuple[float, float], size: float, text: str, width: float) -> None:
    """`text` from `at`, its x and its baseline's distance below the page's top edge, shortened to `width`."""
    canvas.setFont(labels.FONT_NAME, size)
    canvas.drawString(at[0], _PAGE_HEIGHT - at[1], labels.shortened(text, size, width))
