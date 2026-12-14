"""Printed letters: the overdue notice on paper, one letter from a fresh page each."""

import io

from pypdf import PdfReader

import letters


def _letter(body: tuple[str, ...]) -> letters.Letter:
    return letters.Letter(
        sender="Town Library",
        address=("Ada Lee", "Main Street 4", "1010 Vienna"),
        date="1 December 2026",
        subject="1 overdue book",
        body=body,
    )


def _pages(pdf: bytes) -> list[str]:
    return [page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages]


def test_each_letter_starts_on_a_page_of_its_own():
    pages = _pages(letters.render_pdf([_letter(("Hello Ada,",)), _letter(("Hello Bo,",))]))
    assert [("Hello Ada," in page, "Hello Bo," in page) for page in pages] == [(True, False), (False, True)]


def test_a_body_longer_than_one_page_runs_on_to_the_next():
    pages = _pages(letters.render_pdf([_letter(tuple(f"Line {n}" for n in range(60)))]))
    assert (len(pages), "Line 59" in pages[1]) == (2, True)


def test_the_address_and_the_return_line_are_printed():
    (page,) = _pages(letters.render_pdf([_letter(("Hello Ada,",))]))
    assert all(line in page for line in ("Town Library", "Ada Lee", "Main Street 4", "1010 Vienna"))
