"""Patron import (ticket 862 phase 2): a CSV of patrons from another library
system, each row registered as the registration form registers one.

**A row is a registration, and nothing more.** It is checked by the same
schema as the form (`schemas.patron.PatronRegister`), so a row the form would
refuse is refused here; its card number is refused by the one rule
(`patrons.card_number_refusal`); it is stored, enrolled and logged by the one
step every registration takes (`patrons.register`), which issues a card
number to a row with none; the issued cards are queued as one job while
`print_card_at_issue` is on (`printing.queue_card`). The import sends no mail
and opens no account: an imported patron is invited at the desk like any
other (`routers/patrons.py` `invite_patron`). Afterwards an imported patron
is any registered one, so the courtesy mails and the expiry notice reach them
as they reach every patron.

**A duplicate card refuses that row alone and the rest imports** (as Q396
settled for a copy's barcode in phase 1): one taken by a patron already here,
withdrawn, shaped like a copy's number or an ISBN, or repeated earlier in the
same file. Each refused row is reported by its spreadsheet row number with
the reason and the fields at fault, so a librarian can fix the file and send
the refused rows again. **A row carrying a card refuses itself on a second
run by that card; a row with none is issued a fresh number each run, so a
second run imports it again**, and lists it as a possible duplicate by name.

**A possible duplicate imports and is listed**, as the form warns and then
registers anyway (ticket 880): a household shares an address, and two people
share a name. It is `patrons.possible_duplicates`' rule, through
`patrons.DuplicateWatch`, which reads the register once for the file rather
than once per row.

**A category column is read through the librarian's mapping** (Q417), in
library mode (Koha's `categorycode` among its headers), so a child or a fee
exempt patron imports under their own fee and loan terms rather than as a
charged adult. `preview` lists each distinct code in the file with its row
count, and the category whose name the code is, case folded, as the dialog's
preselection; the import applies only the mapping it is sent, code to
category id, and refuses one naming a category that does not exist or is
retired (`CategoryRefused`) before reading a row. A blank cell imports with no
category; a code the mapping leaves out refuses its row as `unmapped_category`,
quoting the code, and the rest imports. A household reads no category, as its
form takes none.
"""

import codecs
import csv
import io
import unicodedata
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from itertools import islice
from typing import Final, Literal

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

import fees
import patrons
import printing
import settings_store
from models import PATRON_CARD_NUMBER_MAX, PatronCategory
from schemas.common import one_line_without_invisible_characters
from schemas.patron import PatronRegister

#: The most rows one file imports. A file past it is refused whole rather than
#: cut short, since a silently truncated register is patrons missing.
MAX_ROWS: Final = 20_000

#: The headers each field is read from, compared lower cased with `_`, `-`
#: and runs of spaces as one space. Koha's borrower columns are among them
#: (`cardnumber`, `firstname`, `address`, `streetnumber`, `zipcode`,
#: `dateexpiry`, `categorycode`), so its patron export imports as it stands.
#: `category` holds a code the librarian maps to a category in the dialog
#: (Q417), since Koha's codes (`PT`, `J`) are not the names a library here
#: gives its categories.
COLUMNS: Final[dict[str, tuple[str, ...]]] = {
    "card_number": ("card number", "cardnumber", "card", "library card"),
    "surname": ("surname", "last name", "lastname", "family name"),
    "given_names": ("given names", "given name", "first name", "firstname", "forename", "forenames"),
    "preferred_name": ("preferred name",),
    "email": ("email", "e mail", "email address"),
    "phone": ("phone", "telephone", "mobile"),
    "street": ("street", "address"),
    "house_number": ("house number", "street number", "streetnumber"),
    "postcode": ("postcode", "postal code", "zipcode", "zip"),
    "city": ("city", "town"),
    "expires_on": ("expires on", "expiry", "expiry date", "dateexpiry"),
    "category": ("category", "categorycode", "category code", "patron category"),
}

#: Why a row was not imported. `invalid`: the form would refuse it, as its
#: `fields` say. `taken`, `withdrawn` and `copy_shaped`: `patrons.CardRefusal`.
#: `repeated`: an earlier row of the same file carries the card.
#: `unmapped_category`: the mapping sent names no category for its code.
RowRefusal = Literal["invalid", "taken", "withdrawn", "copy_shaped", "repeated", "unmapped_category"]


#: Why a file as a whole cannot be imported: no table read from it, no surname
#: column, or past `MAX_ROWS`. The dialog words each by this code.
Unreadable = Literal["no_table", "no_surname", "too_many_rows"]


class UnreadableFile(Exception):
    """The file as a whole cannot be imported; `code` says why, and the message
    says it in English for a caller with no catalogue of its own. `count` is
    the bound a `too_many_rows` file is past, so the dialog can name it."""

    def __init__(self, code: Unreadable, message: str, count: int | None = None) -> None:
        super().__init__(message)
        self.code: Unreadable = code
        self.count = count


class CategoryRefused(ValueError):
    """The mapping sent maps a code to a category that does not exist or is
    retired, so no patron may be given it; nothing is read or stored. The
    dialog offers only current categories, so this is a stale dialog or a
    hand made request, answered in English."""


@dataclass(frozen=True)
class Refused:
    """One row not imported: its spreadsheet row number, the header being row 1.
    `category_code` is the code of an `unmapped_category` row."""

    row: int
    reason: RowRefusal
    card_number: str | None = None
    fields: tuple[str, ...] = ()
    category_code: str | None = None


@dataclass
class Imported:
    """What one file did."""

    imported: int = 0
    cards_issued: int = 0
    refused: list[Refused] = field(default_factory=list)
    #: The rows imported that may repeat a patron already registered, or an
    #: earlier row: the same name, or the same email address.
    possible_duplicates: list[int] = field(default_factory=list)
    #: The headers no field is read from, so a librarian sees what was left behind.
    ignored_columns: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class CodeFound:
    """One distinct category code in a file: how many rows carry it, and the
    category whose name it is, case folded, the dialog's preselection; None
    where no current category carries it."""

    category_code: str
    rows: int
    named_category_id: int | None


@dataclass(frozen=True)
class Preview:
    """What a file holds before anything is stored: its rows, and each
    category code in it in the order the file first carries it."""

    rows: int
    codes: list[CodeFound]


def preview(db: Session, content: bytes) -> Preview:
    """Read `content` and store nothing. Raises `UnreadableFile` as the import
    would, so a file that cannot be imported says so before it is sent again.
    No code is listed outside library mode, where the column is not read."""
    headers, rows = _table(content)
    mapping = _mapping(headers)
    column = mapping.get("category") if settings_store.library_mode(db) else None
    counted = Counter(_code(raw.get(column)) for _, raw in rows) if column else Counter[str]()
    del counted[""]
    named = fees.categories_named(db, counted.keys())
    return Preview(len(rows), [CodeFound(code, count, named.get(code)) for code, count in counted.items()])


def import_patrons(
    db: Session, content: bytes, by_user_id: int, at: datetime, categories: Mapping[str, int]
) -> Imported:
    """Register every patron in `content` that the form would, each code of its
    category column given the category `categories` maps it to, refuse the rest
    by row, and commit. Raises `CategoryRefused` where `categories` names a
    category no patron may be given, and `UnreadableFile` where the file is no
    table, has no surname column, or is past `MAX_ROWS`; either stores nothing."""
    mapped = _current(db, categories)
    headers, rows = _table(content)
    mapping = _mapping(headers)
    if not settings_store.library_mode(db):
        # A household has no fee terms, so no category is read, as
        # `routers/patrons._fee_terms` drops one; the column is listed as not read.
        mapping.pop("category", None)
    run = _Run(db, by_user_id, at, patrons.DuplicateWatch.read(db), mapped)
    run.report.ignored_columns = [header for header in headers if header not in mapping.values()]
    for number, raw in rows:
        run.row(number, _fields(raw, mapping))
    if run.issued:
        printing.queue_card(db, run.issued, at)
    run.report.cards_issued = len(run.issued)
    db.commit()
    return run.report


def _current(db: Session, categories: Mapping[str, int]) -> dict[str, int]:
    """`categories` by each code as a cell is read (`_code`), a blank code
    dropped; `CategoryRefused` where one names no category or a retired one.
    Two keys equal after `_code` keep the last, and a code the file does not
    carry maps nothing: the dialog sends only the preview's own codes, so
    either is a hand made request, and its ids are still checked."""
    wanted = set(categories.values())
    found = select(PatronCategory.id, PatronCategory.retired_at).where(PatronCategory.id.in_(wanted))
    retired = {row.id: row.retired_at for row in db.execute(found)}
    for category_id in sorted(wanted):
        if category_id not in retired:
            raise CategoryRefused(f"There is no patron category {category_id}.")
        if retired[category_id] is not None:
            raise CategoryRefused(f"Patron category {category_id} is retired, so no patron can be given it.")
    return {_code(code): category_id for code, category_id in categories.items() if _code(code)}


def _code(cell: str | None) -> str:
    """A category cell as one code: control and format characters (a zero
    width space, a DOS end of file mark) removed and spaces collapsed, so a
    code an older export pads with one is the code it shows and the librarian
    maps. Blank for a blank or missing cell."""
    if not cell:
        return ""
    return one_line_without_invisible_characters("".join(c for c in cell if unicodedata.category(c) != "Cf"))


def _table(content: bytes) -> tuple[list[str], list[tuple[int, dict[str, str]]]]:
    """The headers, and each row by its spreadsheet row number; comma,
    semicolon or tab separated, UTF-8 or else cp1252."""
    text = _decoded(content.removeprefix(codecs.BOM_UTF8))
    header_line = text.split("\n", 1)[0]
    delimiter = max(",;\t", key=header_line.count)
    records = csv.reader(io.StringIO(text), delimiter=delimiter)
    # Inside the `try`: the reader parses as it is iterated, so a file broken
    # on any line would otherwise be a 500.
    try:
        headers = [header.strip() for header in next(records, [])]
        rows = list(islice(_numbered(records, headers), MAX_ROWS + 1))
    except csv.Error as error:
        raise UnreadableFile("no_table", "That file could not be read as a table.") from error
    if len(rows) > MAX_ROWS:
        raise UnreadableFile(
            "too_many_rows",
            f"That file holds more than {MAX_ROWS} patrons. Split it and import each part.",
            MAX_ROWS,
        )
    return headers, rows


def _numbered(records: Iterable[list[str]], headers: list[str]) -> Iterator[tuple[int, dict[str, str]]]:
    """Each row's cells by header, numbered as a spreadsheet numbers it, the
    header being row 1. A blank line is skipped and still counted, so the
    numbers after it are still the spreadsheet's."""
    for number, record in enumerate(records, start=2):
        if record:
            yield number, dict(zip(headers, record, strict=False))


def _decoded(body: bytes) -> str:
    """UTF-8, or cp1252 whole where it is not: an older system's export is one or the other."""
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError:
        return body.decode("cp1252", errors="replace")


def _normalised(header: str) -> str:
    """A header as `COLUMNS` spells its aliases."""
    return one_line_without_invisible_characters(header.lower().replace("_", " ").replace("-", " "))


def _mapping(headers: list[str]) -> dict[str, str]:
    """Each field to the first header naming it. No surname column refuses the file."""
    by_name: dict[str, str] = {}
    for header in headers:
        by_name.setdefault(_normalised(header), header)
    mapping = {
        name: next(by_name[alias] for alias in aliases if alias in by_name)
        for name, aliases in COLUMNS.items()
        if any(alias in by_name for alias in aliases)
    }
    if "surname" not in mapping:
        raise UnreadableFile(
            "no_surname", "That file has no surname column, so no patron in it can be registered."
        )
    return mapping


def _fields(raw: dict[str, str], mapping: dict[str, str]) -> dict[str, str]:
    """The row's cells by field, a blank cell left out so it reads as nothing typed.
    A short row's missing cells read as `None`, whatever the type says."""
    cells = {name: raw.get(header) for name, header in mapping.items()}
    return {name: value.strip() for name, value in cells.items() if value and value.strip()}


@dataclass
class _Run:
    """One file's import under way: who imports it, when, and what it has done."""

    db: Session
    by_user_id: int
    at: datetime
    duplicates: patrons.DuplicateWatch
    #: Each category code the librarian mapped, by `_code`, to its category's id.
    categories: dict[str, int]
    report: Imported = field(default_factory=Imported)
    #: The cards let through so far, so a later row repeating one is refused.
    cards: set[str] = field(default_factory=set)
    #: The ids of the patrons issued a card number, whose cards are queued together.
    issued: list[int] = field(default_factory=list)

    def row(self, number: int, cells: dict[str, str]) -> None:
        """Register this row's patron, or add its refusal to the report."""
        try:
            patron = PatronRegister.model_validate(cells)
        except ValidationError as error:
            self.report.refused.append(_invalid(number, cells, error))
            return
        code = _code(cells.get("category"))
        if code and code not in self.categories:
            refused = Refused(number, "unmapped_category", patron.card_number, category_code=code)
            self.report.refused.append(refused)
            return
        refusal = self._card_refusal(patron.card_number)
        if refusal is not None:
            self.report.refused.append(Refused(number, refusal, patron.card_number))
            return
        category_id = self.categories.get(code)
        fields = patron.model_dump(exclude={"warn_of_duplicates"}) | {"category_id": category_id}
        if self.duplicates.repeats(fields["surname"], fields["given_names"], fields["email"]):
            self.report.possible_duplicates.append(number)
        registered = patrons.register(self.db, fields, self.by_user_id, self.at)
        if patron.card_number is None:
            self.issued.append(registered.id)
        self.report.imported += 1

    def _card_refusal(self, card_number: str | None) -> RowRefusal | None:
        """Why this card may not be registered, or None; a card let through is remembered."""
        if card_number is None:
            return None
        if card_number in self.cards:
            return "repeated"
        refusal = patrons.card_number_refusal(self.db, card_number)
        if refusal is None:
            self.cards.add(card_number)
        return refusal


def _invalid(number: int, cells: dict[str, str], error: ValidationError) -> Refused:
    """The refusal of a row the form would refuse, naming its fields at fault.
    The card is quoted to its column's length, so a cell of a whole file is not echoed back."""
    names = sorted({str(problem["loc"][0]) for problem in error.errors() if problem["loc"]})
    card = cells.get("card_number")
    return Refused(number, "invalid", card[:PATRON_CARD_NUMBER_MAX] if card else None, tuple(names))
