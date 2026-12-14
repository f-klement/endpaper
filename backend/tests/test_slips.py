"""Pickup slips: the stack order, the crop ticks, which layouts each format takes, and what is refused."""

import math

import pytest
from reportlab.pdfbase import pdfmetrics

import labels
import slips
from enums import LabelRefusal, SlipFormat, SlipLayout


def _slip(pickup_id: int = 1, surname: str = "Mueller", title: str = "The Name of the Rose") -> slips.Slip:
    return slips.Slip(
        pickup_id=pickup_id,
        title=title,
        author="Eco",
        accession="400123457",
        collection="Fiction",
        shelf="B4",
        surname=surname,
        initial="A",
        card_last_four="4821",
        code="R7K3QX9A",
        ready_until="until 2026-12-06",
        library="Endpaper Library",
    )


def _all_layouts():
    return [(name, layout) for name in SlipFormat for layout in slips.layouts_for(name)]


class TestTheStackOrder:
    @pytest.mark.parametrize("per_sheet", [1, 2, 4, 8])
    def test_the_piles_cut_from_the_stack_laid_one_on_another_run_in_the_order_given(self, per_sheet):
        for count in range(1, 21):
            placed = slips.place(count, per_sheet)
            piles = [
                [index for _, index in sorted((sheet, i) for i, (sheet, at) in enumerate(placed) if at == p)]
                for p in range(per_sheet)
            ]
            assert [index for pile in piles for index in pile] == list(range(count)), (count, per_sheet)


class TestCropTicks:
    @pytest.mark.parametrize("name", [name for name in SlipFormat if slips.FORMATS[name].cut])
    def test_every_tick_lies_on_a_cut_line_within_the_sheets_margin(self, name):
        shape = slips.FORMATS[name]
        cuts_x = {column * shape.slip_width for column in range(1, shape.columns)}
        cuts_y = {row * shape.slip_height for row in range(1, shape.rows)}
        for tick in slips.layout([_slip()], name, slips.layouts_for(name)[0]).ticks:
            cut_x, cut_y = tick.x1 == tick.x2 and tick.x1 in cuts_x, tick.y1 == tick.y2 and tick.y1 in cuts_y
            on_a_cut = cut_x or cut_y
            ends = ((tick.x1, tick.y1), (tick.x2, tick.y2))
            in_the_margin = all(_within_the_margin(shape, x, y) for x, y in ends)
            assert (on_a_cut, in_the_margin) == (True, True), tick

    def test_a_roll_carries_no_tick(self):
        assert slips.layout([_slip()], SlipFormat.ROLL_80, SlipLayout.TAIL).ticks == ()


def _within_the_margin(shape: slips.Format, x: float, y: float) -> bool:
    margin = slips.OUTER_MARGIN
    return min(x, shape.page_width - x) <= margin or min(y, shape.page_height - y) <= margin


class TestWhatIsDrawn:
    @pytest.mark.parametrize(("name", "layout"), _all_layouts())
    def test_every_text_and_code_lies_inside_its_slip_and_off_the_sheets_margin(self, name, layout):
        """Each text's baseline at both ends and each code at every corner, so
        a turned frame drawing outward from a sound anchor is caught too."""
        shape = slips.FORMATS[name]
        plan = slips.layout([_slip(n) for n in range(1, 2 * shape.per_sheet + 1)], name, layout)
        assert plan.refused == ()
        for slip in plan.placed:
            for x, y in _extents(slip):
                inside = slip.x - _EPS <= x <= slip.x + slip.width + _EPS
                inside = inside and slip.y - _EPS <= y <= slip.y + slip.height + _EPS
                assert (inside, _off_the_margin(shape, x, y)) == (True, True), (slip.pickup_id, x, y)

    def test_a_slip_that_cannot_be_drawn_is_refused_and_leaves_no_hole(self):
        plan = slips.layout(
            [_slip(1), _slip(2, surname="אב"), _slip(3)], SlipFormat.A4_FOUR_STRIPS, SlipLayout.TAIL
        )
        assert plan.refused == (slips.Refused(2, LabelRefusal.CANNOT_DRAW),)
        assert [(slip.pickup_id, slip.position) for slip in plan.placed] == [(1, 0), (3, 1)]


#: Floating point slack: a point computed through a turn lands a hair off an edge it sits on.
_EPS = 1e-6


def _turned(x: float, y: float, angle: int, along: float, across: float) -> tuple[float, float]:
    """The sheet point `along` the drawing's own x axis and `across` its y axis from `x`, `y`."""
    cos, sin = round(math.cos(math.radians(angle))), round(math.sin(math.radians(angle)))
    return x + along * cos - across * sin, y + along * sin + across * cos


def _extents(slip: slips.Placed) -> list[tuple[float, float]]:
    """Both ends of every text's baseline and the four corners of every code, as drawn."""
    points = []
    for text in slip.texts:
        width = pdfmetrics.stringWidth(text.text, labels.FONT_NAME, text.size)
        points += [(text.x, text.y), _turned(text.x, text.y, text.angle, width, 0)]
    for code in slip.codes:
        width = labels.barcode(slips.SYMBOLOGY, code.value, code.module, code.height).width
        points += [
            _turned(code.x, code.y, code.angle, along, across)
            for along in (0, width)
            for across in (0, code.height)
        ]
    return points


def _off_the_margin(shape: slips.Format, x: float, y: float) -> bool:
    margin = slips.OUTER_MARGIN
    across = margin - _EPS <= x <= shape.page_width - margin + _EPS
    return across and margin - _EPS <= y <= shape.page_height - margin + _EPS


class TestLayoutsPerFormat:
    @pytest.mark.parametrize("name", [name for name in SlipFormat if slips.FORMATS[name].strip])
    def test_card_is_refused_on_a_strip(self, name):
        with pytest.raises(ValueError, match="card"):
            slips.layout([_slip()], name, SlipLayout.CARD)

    @pytest.mark.parametrize("name", [name for name in SlipFormat if slips.FORMATS[name].strip])
    def test_tail_is_a_strips_default(self, name):
        assert slips.layouts_for(name)[0] is SlipLayout.TAIL
