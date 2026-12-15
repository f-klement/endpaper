"""Spine and item labels and library cards: the refusals, the placement on a sheet, and the PDF."""

import math
import re
from dataclasses import replace

import pytest
from reportlab.lib.units import inch, mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen.canvas import Canvas

import accession
import labels
from enums import FilingRuleName, LabelKind, LabelRefusal, OwnershipStatus
from labels import Card, Copy, Notation, PrinterProfile, SheetScheme
from models import Patron

DDC = SheetScheme("ddc", FilingRuleName.DEWEY)
LCC = SheetScheme("lcc", FilingRuleName.LCC)
SPINE_STOCK = labels.STOCKS["Avery L7651"]
ITEM_STOCK = labels.STOCKS["Avery L7160"]


def _copy(book_id: int, number: str | None = "823.914", **overrides: object) -> Copy:
    notations = (Notation("ddc", number, number),) if number else ()
    fields: dict[str, object] = {
        "book_id": book_id,
        "title": f"Title {book_id}",
        "author": "Ursula K. Le Guin",
        "accession": accession.mint(book_id),
        "ownership": OwnershipStatus.OWNED,
        "classifications": notations,
    }
    return Copy(**(fields | overrides))  # type: ignore[arg-type]


def _texts(placed: labels.Placed) -> list[str]:
    return [line.text for line in placed.lines]


#: Code 39's characters as ISO/IEC 16388 tabulates them: nine elements, bar
#: first, each narrow or wide. Only those a minted code and its start and stop
#: character use.
_CODE_39 = {
    "nnnwwnwnn": "0",
    "wnnwnnnnw": "1",
    "nnwwnnnnw": "2",
    "wnwwnnnnn": "3",
    "nnnwwnnnw": "4",
    "wnnwwnnnn": "5",
    "nnwwwnnnn": "6",
    "nnnwnnwnw": "7",
    "wnnwnnwnn": "8",
    "nnwwnnwnn": "9",
    "nwnnwnwnn": "*",
}


def _drawn_bars(symbology: str, value: str, module: float) -> list[tuple[float, float]]:
    """Each bar ReportLab draws for `value`, as its left edge and width."""
    drawn = labels.barcode(symbology, value, module, 10 * mm)
    bars: list[tuple[float, float]] = []
    drawn.rect = lambda x, y, width, height: bars.append((x, width))
    drawn.draw()
    return bars


def _scanned_code_39(value: str, module: float) -> str:
    """What a reader decodes from the Code 39 bars drawn for `value`, start and
    stop characters included, read through the standard's own table rather than
    ReportLab's."""
    bars = _drawn_bars("code39", value, module)
    elements: list[float] = []
    for (x, width), (next_x, _) in zip(bars, [*bars[1:], (None, None)], strict=True):
        elements.append(width)
        if next_x is not None:
            elements.append(next_x - x - width)
    kinds = "".join("w" if element > 1.5 * module else "n" for element in elements)
    assert all(
        element == pytest.approx(module) or 2 * module <= element <= 3 * module for element in elements
    )
    symbols = [kinds[start : start + 9] for start in range(0, len(kinds), 10)]
    assert all(kinds[start] == "n" for start in range(9, len(kinds), 10))  # the gap between characters
    return "".join(_CODE_39[symbol] for symbol in symbols)


class TestTheSymbologies:
    def test_the_printer_draws_exactly_the_declared_symbologies(self):
        assert set(labels.SYMBOLOGIES) == set(accession.LABEL_SYMBOLOGIES)

    @pytest.mark.parametrize("symbology", accession.LABEL_SYMBOLOGIES)
    def test_every_declared_symbology_draws_a_minted_code(self, symbology):
        drawn = labels.barcode(symbology, accession.mint(17), labels.MIN_MODULE, 10 * mm)
        assert drawn.width > 0

    def test_code_39_bars_read_back_as_the_code_and_no_check_character(self):
        """ReportLab's default appends a mod 43 character, which the scan page reads as unreadable."""
        code = accession.mint(17)
        assert _scanned_code_39(code, labels.MIN_MODULE) == f"*{code}*"
        assert accession.classify(code) == "accession"

    @pytest.mark.parametrize("symbology", accession.LABEL_SYMBOLOGIES)
    def test_every_symbology_keeps_its_quiet_zone_clear_either_side(self, symbology):
        module = labels.MIN_MODULE
        drawn = labels.barcode(symbology, accession.mint(17), module, 10 * mm)
        bars = _drawn_bars(symbology, accession.mint(17), module)
        quiet = labels.QUIET_MODULES * module
        assert bars[0][0] == pytest.approx(quiet)
        assert drawn.width - (bars[-1][0] + bars[-1][1]) == pytest.approx(quiet)

    @pytest.mark.parametrize("value", ["C1", "LIB04711", "2026-0042/A"])
    def test_the_runs_a_phone_draws_are_the_bars_a_printed_card_carries(self, value):
        """Rebuilt as bar edges off the runs, and compared with what ReportLab draws on paper."""
        runs = labels.code128_runs(value)
        edges: list[tuple[object, object]] = []
        x = float(labels.QUIET_MODULES)
        for index, width in enumerate(runs):
            if index % 2 == 0:
                edges.append((pytest.approx(x), pytest.approx(width)))
            x += width

        assert _drawn_bars("code128", value, 1.0) == edges


class TestTheStocks:
    def test_a_grid_that_overflows_its_page_down_is_refused(self):
        assert labels.stock_refusals(SPINE_STOCK) == []
        assert labels.stock_refusals(replace(SPINE_STOCK, rows=SPINE_STOCK.rows + 1)) != []

    def test_a_grid_that_overflows_its_page_across_is_refused(self):
        assert labels.stock_refusals(replace(ITEM_STOCK, columns=ITEM_STOCK.columns + 1)) != []

    def test_a_label_too_narrow_for_a_code_at_the_minimum_module_is_refused(self):
        narrow = replace(ITEM_STOCK, label_width=20 * mm)
        assert labels.stock_refusals(narrow) != []

    def test_a_symbology_nobody_declared_is_refused(self):
        assert labels.stock_refusals(replace(ITEM_STOCK, symbology="qr")) != []

    @pytest.mark.parametrize("length", [math.nan, math.inf])
    @pytest.mark.parametrize("name", ["label_width", "left", "page_height"])
    def test_a_length_that_is_not_a_finite_number_is_refused(self, name, length):
        assert labels.stock_refusals(replace(ITEM_STOCK, **{name: length})) != []

    def test_a_page_larger_than_pdf_allows_is_refused(self):
        page = labels.MAX_PAGE + 1
        assert labels.stock_refusals(replace(ITEM_STOCK, page_width=page, page_height=page)) != []

    def test_a_sheet_of_more_labels_than_a_job_may_number_is_refused(self):
        """Tall enough that only the count is wrong, so the count is what refuses it."""
        columns = SPINE_STOCK.columns
        tall = replace(SPINE_STOCK, page_height=labels.MAX_PAGE)
        assert labels.stock_refusals(replace(tall, rows=labels.MAX_PER_SHEET // columns)) == []
        assert labels.stock_refusals(replace(tall, rows=labels.MAX_PER_SHEET // columns + 1)) != []

    @pytest.mark.parametrize("radius", [-1.0, ITEM_STOCK.label_height / 2 + 1])
    def test_a_corner_radius_the_label_cannot_have_is_refused(self, radius):
        assert labels.stock_refusals(replace(ITEM_STOCK, corner_radius=ITEM_STOCK.label_height / 2)) == []
        assert labels.stock_refusals(replace(ITEM_STOCK, corner_radius=radius)) != []


class TestPlacement:
    def test_two_stocks_place_the_same_copy_at_each_one_s_own_corner(self):
        letter = labels.STOCKS["Avery 5160"]
        corners = []
        for stock in (SPINE_STOCK, letter):
            [placed] = labels.layout([_copy(1)], LabelKind.SPINE, stock, DDC).placed
            assert (placed.x, placed.y) == (
                stock.left,
                stock.page_height - stock.top - stock.label_height,
            )
            corners.append((placed.x, placed.y))
        assert corners[0] != corners[1]

    def test_the_next_slot_is_one_pitch_across_then_one_pitch_down(self):
        copies = [_copy(n) for n in range(1, SPINE_STOCK.columns + 2)]
        placed = labels.layout(copies, LabelKind.SPINE, SPINE_STOCK, DDC).placed
        assert placed[1].x - placed[0].x == pytest.approx(SPINE_STOCK.pitch_across)
        below = placed[SPINE_STOCK.columns]
        assert (below.x, placed[0].y - below.y) == pytest.approx((placed[0].x, SPINE_STOCK.pitch_down))

    def test_a_profile_moves_every_label_and_everything_on_it_by_its_offset(self):
        copies = [_copy(n) for n in range(1, 8)]
        profile = PrinterProfile("laser", right=2 * mm, down=-1.5 * mm)
        plain = labels.layout(copies, LabelKind.ITEM, ITEM_STOCK, DDC).placed
        moved = labels.layout(copies, LabelKind.ITEM, ITEM_STOCK, DDC, profile=profile).placed
        for before, after in zip(plain, moved, strict=True):
            assert after.x - before.x == pytest.approx(profile.right)
            assert after.y - before.y == pytest.approx(-profile.down)
            for line_before, line_after in zip(before.lines, after.lines, strict=True):
                assert line_after.x - line_before.x == pytest.approx(profile.right)
                assert line_after.y - line_before.y == pytest.approx(-profile.down)
            assert before.bars is not None
            assert after.bars is not None
            assert after.bars.x - before.bars.x == pytest.approx(profile.right)
            assert after.bars.y - before.bars.y == pytest.approx(-profile.down)

    def test_a_profile_past_its_bound_is_refused(self):
        with pytest.raises(ValueError, match="at most"):
            PrinterProfile("off", right=labels.MAX_OFFSET + 0.1)

    @pytest.mark.parametrize("offset", [math.nan, -math.inf])
    def test_a_profile_offset_that_is_not_a_finite_number_is_refused(self, offset):
        with pytest.raises(ValueError, match="at most"):
            PrinterProfile("off", down=offset)

    def test_start_at_leaves_the_earlier_slots_empty(self):
        plan = labels.layout([_copy(1), _copy(2)], LabelKind.SPINE, SPINE_STOCK, DDC, start_at=3)
        assert [(placed.page, placed.slot) for placed in plan.placed] == [(0, 3), (0, 4)]
        assert plan.pages == 1

    def test_a_job_past_the_last_slot_continues_on_a_second_sheet(self):
        last = SPINE_STOCK.per_sheet - 1
        plan = labels.layout([_copy(1), _copy(2)], LabelKind.SPINE, SPINE_STOCK, DDC, start_at=last)
        assert [(placed.page, placed.slot) for placed in plan.placed] == [(0, last), (1, 0)]
        assert plan.pages == 2

    def test_a_start_position_off_the_sheet_is_refused(self):
        with pytest.raises(ValueError, match="start_at"):
            labels.layout([_copy(1)], LabelKind.SPINE, SPINE_STOCK, DDC, start_at=SPINE_STOCK.per_sheet)

    def test_spines_come_off_the_sheet_in_shelf_order(self):
        copies = [
            _copy(1, classifications=(Notation("lcc", "BF575.S75", "BF 0575000000.S75"),)),
            _copy(2, classifications=(Notation("lcc", "BF75.A1", "BF 0075000000.A1"),)),
        ]
        placed = labels.layout(copies, LabelKind.SPINE, SPINE_STOCK, LCC).placed
        assert [label.subject_id for label in placed] == [2, 1]

    def test_item_labels_come_off_the_sheet_in_accession_order(self):
        placed = labels.layout([_copy(9), _copy(3)], LabelKind.ITEM, ITEM_STOCK, DDC).placed
        assert [label.subject_id for label in placed] == [3, 9]


class TestRefusals:
    def _refused(self, copy: Copy, kind: LabelKind = LabelKind.SPINE, **options: bool) -> list[LabelRefusal]:
        stock = SPINE_STOCK if kind is LabelKind.SPINE else ITEM_STOCK
        plan = labels.layout([copy], kind, stock, DDC, options=labels.Options(**options))
        assert len(plan.placed) + len(plan.refused) == 1
        return [refused.reason for refused in plan.refused]

    def test_a_copy_with_no_number_in_the_sheet_s_scheme_is_refused_not_printed_blank(self):
        elsewhere = _copy(1, classifications=(Notation("lcc", "PR6068.O93", "PR 6068000000.O93"),))
        assert self._refused(elsewhere) == [LabelRefusal.NO_CALL_NUMBER]

    def test_a_copy_nobody_owns_gets_no_label(self):
        assert self._refused(_copy(1, ownership=OwnershipStatus.NOT_OWNED)) == [LabelRefusal.NOT_OWNED]

    @pytest.mark.parametrize(
        ("ownership", "reason"),
        [
            (OwnershipStatus.UNKNOWN, LabelRefusal.NOT_OWNED),
            (OwnershipStatus.WITHDRAWN, LabelRefusal.WITHDRAWN),
            (OwnershipStatus.LOST, LabelRefusal.LOST),
        ],
    )
    def test_a_copy_off_the_shelf_is_refused_for_the_way_it_left(self, ownership, reason):
        assert self._refused(_copy(1, ownership=ownership)) == [reason]

    def test_a_copy_with_no_accession_number_gets_no_item_label(self):
        assert self._refused(_copy(1, accession=None), LabelKind.ITEM) == [LabelRefusal.NO_ACCESSION]

    def test_a_call_number_wider_than_the_label_at_the_smallest_type_is_refused(self):
        long_number = "823.9" + "1234567890" * 4
        assert self._refused(_copy(1, number=long_number)) == [LabelRefusal.DOES_NOT_FIT]

    def test_a_title_the_font_cannot_draw_refuses_the_label(self):
        assert self._refused(_copy(1, title="漢字の本"), LabelKind.ITEM) == [LabelRefusal.CANNOT_DRAW]

    def test_a_greek_or_cyrillic_title_prints(self):
        assert self._refused(_copy(1, title="Ωμέγα и Привет"), LabelKind.ITEM) == []

    @pytest.mark.parametrize("title", ["ספר הדקדוק", "كتاب النحو"])
    def test_a_right_to_left_title_refuses_the_label_rather_than_printing_it_reversed(self, title):
        assert self._refused(_copy(1, title=title), LabelKind.ITEM) == [LabelRefusal.CANNOT_DRAW]

    def test_a_title_holding_a_newline_or_a_tab_prints_on_one_line(self):
        copy = _copy(1, title="The\nLeft Hand\tof Darkness")
        [placed] = labels.layout([copy], LabelKind.ITEM, ITEM_STOCK, DDC).placed
        assert _texts(placed)[0] == "The Left Hand of Darkness"

    def test_a_call_number_the_font_cannot_draw_refuses_the_spine(self):
        assert self._refused(_copy(1, number="漢字")) == [LabelRefusal.CANNOT_DRAW]

    def test_refused_copies_are_listed_beside_the_placed_ones(self):
        plan = labels.layout(
            [_copy(1), _copy(2, ownership=OwnershipStatus.UNKNOWN)], LabelKind.SPINE, SPINE_STOCK, DDC
        )
        assert [label.subject_id for label in plan.placed] == [1]
        assert plan.refused == (labels.Refused(2, "Title 2", LabelRefusal.NOT_OWNED),)


class TestWhatALabelCarries:
    def test_a_spine_prints_its_call_number_as_the_rule_breaks_it_then_the_author_mark(self):
        [placed] = labels.layout([_copy(1)], LabelKind.SPINE, SPINE_STOCK, DDC).placed
        assert _texts(placed) == ["823", ".914", "LEG"]

    def test_the_author_mark_is_behind_a_switch(self):
        options = labels.Options(author_mark=False)
        [placed] = labels.layout([_copy(1)], LabelKind.SPINE, SPINE_STOCK, DDC, options=options).placed
        assert _texts(placed) == ["823", ".914"]

    def test_the_number_printed_is_the_one_that_files_first_in_the_scheme(self):
        both = (Notation("ddc", "941.5", "941.5"), Notation("ddc", "823.914", "823.914"))
        [placed] = labels.layout([_copy(1, classifications=both)], LabelKind.SPINE, SPINE_STOCK, DDC).placed
        assert _texts(placed)[:2] == ["823", ".914"]

    def test_a_copy_s_own_call_number_prints_in_place_of_its_class_number(self):
        [placed] = labels.layout([_copy(1, call_number="823.92")], LabelKind.SPINE, SPINE_STOCK, DDC).placed
        assert _texts(placed) == ["823", ".92", "LEG"]

    def test_a_copy_with_its_own_call_number_prints_on_a_sheet_of_a_scheme_it_has_no_number_in(self):
        copy = _copy(1, number=None, call_number="PR6062")
        [placed] = labels.layout([copy], LabelKind.SPINE, SPINE_STOCK, DDC).placed
        assert _texts(placed)[0] == "PR6062"

    def test_the_collection_s_prefix_is_the_spine_s_top_line(self):
        [placed] = labels.layout([_copy(1, prefix="REF")], LabelKind.SPINE, SPINE_STOCK, DDC).placed
        assert _texts(placed) == ["REF", "823", ".914", "LEG"]

    def test_an_item_label_prints_the_prefix_before_its_call_number(self):
        options = labels.Options(call_number=True)
        copy = _copy(1, prefix="REF")
        [placed] = labels.layout([copy], LabelKind.ITEM, ITEM_STOCK, DDC, options=options).placed
        assert "REF 823.914" in _texts(placed)

    def test_a_long_title_is_shortened_to_the_label_s_width(self):
        title = "A Very Long Title " * 20
        [placed] = labels.layout([_copy(1, title=title)], LabelKind.ITEM, ITEM_STOCK, DDC).placed
        first = placed.lines[0]
        assert first.text.endswith("\N{HORIZONTAL ELLIPSIS}")
        assert title.startswith(first.text[:-1].rstrip())
        width = pdfmetrics.stringWidth(first.text, labels.FONT_NAME, first.size)
        assert width <= ITEM_STOCK.label_width - 2 * labels.PADDING

    def test_an_item_label_prints_the_code_in_bars_and_in_digits(self):
        [placed] = labels.layout([_copy(17)], LabelKind.ITEM, ITEM_STOCK, DDC).placed
        code = accession.mint(17)
        assert placed.bars is not None
        assert (placed.bars.symbology, placed.bars.value) == (ITEM_STOCK.symbology, code)
        assert placed.bars.module >= labels.MIN_MODULE
        assert _texts(placed)[-1] == code

    @pytest.mark.parametrize(
        ("author", "mark"),
        [
            ("Ursula K. Le Guin", "LEG"),
            ("Walter De la Mare", "DEL"),
            ("Vincent van Gogh", "GOG"),
            ("Jürgen Habermas, Ann Goldstein", "HAB"),
            ("Jane Smith (ed.)", "SMI"),
            ("Martin Luther King Jr.", "KIN"),
            ("Ng", "NG"),
            (None, ""),
        ],
    )
    def test_the_author_mark_is_the_first_author_s_sort_name_in_capitals(self, author, mark):
        assert labels.author_mark(author) == mark


class TestThePdf:
    def _plan(self) -> labels.Plan:
        copies = [_copy(n, title=f"Ωμέγα {n}") for n in range(1, ITEM_STOCK.per_sheet + 2)]
        return labels.layout(copies, LabelKind.ITEM, ITEM_STOCK, DDC)

    def test_the_same_plan_renders_the_same_bytes(self):
        assert labels.render_pdf(self._plan()) == labels.render_pdf(self._plan())

    def test_a_plan_renders_one_page_per_sheet_with_the_font_embedded(self):
        pdf = labels.render_pdf(self._plan())
        assert pdf.startswith(b"%PDF")
        assert b"/Count 2" in pdf
        assert b"DejaVuSans" in pdf


class TestTheCalibrationPage:
    def test_it_outlines_every_label_where_a_job_on_that_printer_places_it(self, monkeypatch):
        """Through the drawing, not only the plan: each outline drawn is a full
        sheet's placed label, under the same profile."""
        profile = PrinterProfile("skewed", right=1.5 * mm, down=-2 * mm)
        sheet = [_copy(n) for n in range(1, SPINE_STOCK.per_sheet + 1)]
        job = labels.layout(sheet, LabelKind.SPINE, SPINE_STOCK, DDC, profile=profile)
        outlined: list[tuple[float, float, float, float]] = []

        class Recording(Canvas):  # type: ignore[misc]  # ReportLab ships no types
            def roundRect(self, x, y, width, height, radius, stroke=1, fill=0):
                outlined.append((x, y, width, height))
                super().roundRect(x, y, width, height, radius, stroke, fill)

        monkeypatch.setattr(labels, "Canvas", Recording)
        pdf = labels.render_calibration(labels.calibration(SPINE_STOCK, profile))

        assert sorted(outlined) == sorted((one.x, one.y, one.width, one.height) for one in job.placed)
        assert b"/Count 1" in pdf


LIBRARY = "Stadtbücherei Musterstadt"
CUT_A4 = labels.STOCKS["ID-1, A4"]
STICKER_STOCKS = ("Avery L4785", "Avery 5997-Face")
CARD_STOCKS = (*STICKER_STOCKS, "Avery C32011-10", "Avery 5371", "ID-1, A4", "ID-1, Letter")
#: What a sum of float lengths may miss an edge by.
_EPSILON = 1e-6


def _card(patron_id: int, name: str = "Ada Lovelace", **overrides: str) -> Card:
    return Card(patron_id, accession.card_code(100_000 + patron_id), name, **overrides)


def _on(placed: labels.Placed, x: float, y: float, *, margin: float) -> bool:
    """Whether the point is on `placed` and at least `margin` in from its edge,
    give or take the last places of a sum of lengths."""
    across = placed.x + margin - _EPSILON <= x <= placed.x + placed.width - margin + _EPSILON
    down = placed.y + margin - _EPSILON <= y <= placed.y + placed.height - margin + _EPSILON
    return across and down


def _cards(cards: list[Card], stock: labels.Stock = CUT_A4, **kwargs: object) -> labels.Plan:
    return labels.layout_cards(cards, LIBRARY, stock, **kwargs)  # type: ignore[arg-type]


@pytest.fixture
def drawn(monkeypatch: pytest.MonkeyPatch) -> dict[str, list]:
    """Every string and every line the PDF draws, recorded off the canvas."""
    record: dict[str, list] = {"text": [], "lines": []}

    class Recording(Canvas):  # type: ignore[misc]  # ReportLab ships no types
        def drawString(self, x, y, text, *args, **kwargs):
            record["text"].append(text)
            super().drawString(x, y, text, *args, **kwargs)

        def line(self, x1, y1, x2, y2):
            record["lines"].append((x1, y1, x2, y2))
            super().line(x1, y1, x2, y2)

    monkeypatch.setattr(labels, "Canvas", Recording)
    return record


class TestCards:
    def test_a_card_places_the_library_the_patron_the_bars_and_the_digits_inside_it(self):
        card = _card(1)
        [placed] = _cards([card]).placed
        bars = placed.bars
        assert bars is not None
        assert _texts(placed) == [LIBRARY, "Ada Lovelace", card.number]
        library, name, digits = placed.lines
        assert library.y > name.y > bars.y + bars.height > bars.y > digits.y
        for line in placed.lines:
            width = pdfmetrics.stringWidth(line.text, labels.FONT_NAME, line.size)
            assert _on(placed, line.x, line.y, margin=labels.CARD_PADDING), line.text
            assert _on(placed, line.x + width, line.y + line.size, margin=labels.CARD_PADDING), line.text
        drawn_width = labels.barcode(bars.symbology, bars.value, bars.module, bars.height).width
        assert _on(placed, bars.x, bars.y, margin=labels.CARD_PADDING)
        assert _on(placed, bars.x + drawn_width, bars.y + bars.height, margin=labels.CARD_PADDING)

    def test_a_name_too_long_at_the_smallest_type_refuses_the_card_rather_than_shortening_it(self):
        name = "Wolfgang " * 12
        assert _cards([_card(1, name)]).refused == (labels.Refused(1, name, LabelRefusal.DOES_NOT_FIT),)

    def test_a_name_the_font_cannot_draw_refuses_the_card(self):
        refused = _cards([_card(1, "李小龍")]).refused
        assert refused == (labels.Refused(1, "李小龍", LabelRefusal.CANNOT_DRAW),)

    def test_the_bars_encode_the_card_number_exactly(self):
        card = _card(1)
        [placed] = _cards([card], replace(CUT_A4, symbology="code39")).placed
        assert placed.bars is not None
        assert placed.bars.value == card.number
        assert _scanned_code_39(placed.bars.value, placed.bars.module) == f"*{card.number}*"

    def test_a_card_without_its_valid_until_line_draws_none_and_keeps_its_room(self):
        """On a card short enough that the room kept decides the type size."""
        short = replace(CUT_A4, label_height=30 * mm)
        [plain] = _cards([_card(1)], short).placed
        [dated] = _cards([_card(1, valid_until="Valid until 31.12.2027")], short).placed
        assert _texts(plain) == [LIBRARY, "Ada Lovelace", _card(1).number]
        assert _texts(dated)[2] == "Valid until 31.12.2027"
        assert plain.bars == dated.bars
        assert (plain.lines[:2], plain.lines[-1]) == (dated.lines[:2], dated.lines[-1])

    def test_cards_come_off_the_sheet_by_name_then_id(self):
        cards = [_card(3, "bea Brandt"), _card(2, "Ada Lovelace"), _card(1, "Bea Brandt")]
        assert [placed.subject_id for placed in _cards(cards).placed] == [2, 1, 3]

    def test_a_blank_library_name_prints_no_card(self):
        with pytest.raises(labels.NoLibraryName):
            labels.layout_cards([_card(1)], " \n", CUT_A4)

    def test_a_profile_moves_every_card_and_everything_on_it_by_its_offset(self):
        cards = [_card(n) for n in range(1, 5)]
        profile = PrinterProfile("laser", right=2 * mm, down=-1.5 * mm)
        shift = pytest.approx((profile.right, -profile.down))
        moved = _cards(cards, profile=profile).placed
        for before, after in zip(_cards(cards).placed, moved, strict=True):
            assert (after.x - before.x, after.y - before.y) == shift
            for line_before, line_after in zip(before.lines, after.lines, strict=True):
                assert (line_after.x - line_before.x, line_after.y - line_before.y) == shift
            assert before.bars is not None
            assert after.bars is not None
            assert (after.bars.x - before.bars.x, after.bars.y - before.bars.y) == shift

    def test_the_same_cards_render_the_same_bytes(self):
        cards = [_card(n, f"Ωμέγα {n}") for n in range(1, CUT_A4.per_sheet + 2)]
        assert labels.render_pdf(_cards(cards)) == labels.render_pdf(_cards(cards))

    @pytest.mark.parametrize("name", CARD_STOCKS)
    def test_each_card_stock_passes_the_stock_check_and_holds_a_sheet_of_cards(self, name):
        stock = labels.STOCKS[name]
        plan = _cards([_card(n) for n in range(1, stock.per_sheet + 1)], stock)
        assert labels.stock_refusals(stock) == []
        assert (len(plan.placed), plan.refused, plan.pages) == (stock.per_sheet, (), 1)
        assert stock.cut_marks is name.startswith("ID-1")

    @pytest.mark.parametrize("name", STICKER_STOCKS)
    def test_a_sticker_stock_s_label_fits_on_a_blank_card(self, name):
        stock = labels.STOCKS[name]
        assert stock.label_width <= CUT_A4.label_width
        assert stock.label_height <= CUT_A4.label_height

    def test_every_built_in_stock_is_named_by_its_part_or_its_card_size_never_in_a_language(self):
        """A built in name is a stored key and is shown untranslated."""
        paper = {(210 * mm, 297 * mm): "A4", (8.5 * inch, 11 * inch): "Letter"}
        for name, stock in labels.STOCKS.items():
            sized = f"ID-1, {paper[stock.page_width, stock.page_height]}"
            assert re.fullmatch(r"Avery [A-Z]*[0-9][0-9A-Za-z-]*", name) or name == sized, name

    def test_a_cut_sheet_marks_each_corner_outside_the_card_and_a_die_cut_sheet_none(self, drawn):
        labels.render_pdf(_cards([_card(1)], labels.STOCKS["Avery C32011-10"]))
        assert drawn["lines"] == []

        plan = _cards([_card(1)])
        labels.render_pdf(plan)
        [placed] = plan.placed
        assert len(drawn["lines"]) == 8
        # A figure of its own, not the constants: a mark farther off than this no
        # longer shows where its corner is, and a bound read off them moves with them.
        reach = 5 * mm
        across, down = (placed.x, placed.x + placed.width), (placed.y, placed.y + placed.height)
        corners = [(x, y) for x in across for y in down]
        for x1, y1, x2, y2 in drawn["lines"]:
            for x, y in ((x1, y1), (x2, y2)):
                assert not _on(placed, x, y, margin=0)
                assert any(math.dist((x, y), corner) <= reach for corner in corners)

    def test_a_card_prints_the_registered_name_and_never_the_preferred_one(self, drawn):
        patron = Patron(
            id=6,
            card_number=accession.card_code(6),
            surname="Lovelace",
            given_names="Augusta Ada",
            preferred_name="Robin",
        )

        labels.render_pdf(_cards([Card.of(patron)]))

        assert "Augusta Ada Lovelace" in drawn["text"]
        assert [text for text in drawn["text"] if "Robin" in text] == []

    def test_the_pdf_holds_no_address_email_or_phone_of_a_patron_who_has_all_three(self, drawn):
        patron = Patron(
            id=5,
            card_number=accession.card_code(5),
            surname="Lovelace",
            given_names="Ada",
            email="ada@example.org",
            phone="+44 20 7946 0000",
            street="St James's Square",
            house_number="7b",
            postcode="SW1Y 4JH",
            city="London",
        )
        contact = [
            patron.email,
            patron.phone,
            patron.street,
            patron.house_number,
            patron.postcode,
            patron.city,
        ]

        card = Card.of(patron)
        plan = _cards([card])
        assert labels.render_pdf(plan).startswith(b"%PDF")

        assert card.number == patron.card_number
        [placed] = plan.placed
        assert placed.bars is not None
        assert accession.classify(placed.bars.value) == "card"

        assert "Ada Lovelace" in drawn["text"]
        assert [text for text in drawn["text"] if any(part in text for part in contact)] == []
