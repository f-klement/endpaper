"""The accession number: the code that names one physical copy, and its rules.

A Book row is the copy (`docs/data-model.md`, Copies), so the code is a column
on `books`, minted from the row id by `mint` and by nothing else. Pure: no
database, no application import, so `models` can take its width from here and
`frontend/src/lib/accession.ts` can mirror it line for line.
`conformance/cases/accession.json` pins the two to the same answers.

## The shape: nine ASCII digits, `2`, a seven digit serial, a Damm check digit

* **Nine long.** Every length a book or retail barcode carries is excluded: 6
  and 8 (UPC-E, EAN-8, ISSN), 10 (ISBN-10), 12 (UPC-A), 13 (EAN-13). So a
  scanned string is told from an ISBN by its length before any lookup.
* **Lead digit `2`** reserves the minted range. A typed scheme for labels a
  library already has can take another lead digit later and is refused inside
  `2`, so it can never collide with a minted code.
* **The serial is the zero padded row id.** Ids are never reused
  (`sqlite_autoincrement`, revision `0850786d1753`), so a code is unique for
  life with no counter of its own and no lock. **Unique for life holds across a
  restore** (owner, 2026-11-22): a backup archive carries the books counter's
  highest issued id, and a restore onto a fresh database raises the counter to
  it, so a purged copy's code is never minted again. `backup._issued_marks`
  says what an archive taken before that mark existed gives up.
* **Damm, not Luhn.** Damm misses no single digit error and no adjacent
  transposition; Luhn misses `09`/`90`, measured at 289 of 14441
  transpositions over nine digit codes.

**The check digit is the data's, not the symbol's.** A keyboard wedge drops the
barcode's own checksum, and a person keys the digits by hand when a label is
torn; this digit is what refuses a mistyped code at the desk rather than
resolving it to another copy.

**Digits are ASCII only.** Python's `\\d` and `str.isdigit()` admit an Arabic
Indic zero that JavaScript's `[0-9]` refuses; `conformance/README.md` has the
measurement from the ISBN side.

## A library card number: eleven ASCII digits, `4`, nine random digits, a Damm check digit

The card is here because this module says what a scanned string names. An
issued card number is digits, since a keyboard wedge on a German layout swaps
`Y` and `Z` and scrambles punctuation; eleven long, a length no copy and no
book code has; random, so nobody requests in a neighbour's name by adding one
to their own; and checked by Damm, so a mistyped card is refused at the desk
rather than lending to somebody else. `patrons.issue_card_number` draws it. A
number an admin typed in another shape stays a card, and reads only through
the desk's card field.

## A copy's existing number: a code typed in, read as a second label

A library that numbered its books before this app (stamped, or written in from
a card catalogue) records the old number on the copy, and the desk, the scan
routes and the stocktake find the copy by it as by its label (owner, Q44).
`typed_code` is the one spelling of it, stored and looked up alike, and
`existing_number` says which spellings a copy may carry. **One in the shape of
a label, a card or an ISBN is refused, sound check digit or not** (owner Q62's
rule, carried to a misread): a sound one would make a scan read two ways, and
an unsound one is what the check digit exists to refuse at the desk as
unreadable rather than resolve to a copy. The one writer that
puts a label's shape there is a merge, which keeps a dropped copy's number on
the copy kept (`folding._keep_a_dropped_number`); that number is minted, so it
names nothing else for life.

## A pickup code: eight characters, a letter first, a Luhn mod 32 check

What a pickup slip's second barcode carries (ticket 825, Q113): not the card
number, which a visitor types at a Lectern to request in that name, but a
random value drawn for one pickup, which opens nothing without a member's
session and names nobody once the pickup closes
(`lending.patron_of_pickup_code`).
`models.Pickup.code` draws it. The alphabet is the digits and the letters but
`I` and `O`, which read as `1` and `0`, and `Y` and `Z`, which a keyboard
wedge on a German layout swaps; thirty two characters, so the Luhn mod N
check refuses every single character error and every adjacent transposition
but one pair. A letter first, so no code is a copy's, a card's or an ISBN's.

**Not a `Reading`**: a library's existing numbers are letters and digits too,
and `classify` reading this shape would refuse every one of them a library
already stamped in it (`existing_number`). So the doors that take a pickup
code ask `is_pickup_code` first and, where no live pickup carries it, read
the code as they read any other.
"""

import re
import secrets
from typing import Final, Literal

import isbn

#: What a minted code starts with. A second scheme takes another digit.
#:
#: **An int, not the one character string.** A module level `"2"` is what
#: `test_house_rules.py::TestOneReaderPerAmbiguousSubfield` refuses, since in
#: MARC it is the subfield code whose meaning depends on its field, and that
#: rule admits no `<module>` site.
LEAD: Final = 2
#: Ten million codes per installation.
SERIAL_DIGITS: Final = 7
#: Where the serial starts in a code, counted from 0: after the lead digit.
SERIAL_START: Final = len(str(LEAD))
#: The width of `books.accession`: lead, serial, check digit.
ACCESSION_LENGTH: Final = SERIAL_START + SERIAL_DIGITS + 1

#: What `classify` drops from either end: ASCII space and every C0 control.
#:
#: **Pinned, not `str.strip()`**, because Python's and JavaScript's sets differ
#: both ways: `strip()` drops U+001C to U+001F and keeps U+FEFF, and `trim()`
#: does the opposite. A keyboard wedge sends U+001D for a Code 128 FNC1, so with
#: either default the server and the browser would classify one scan two ways.
_WEDGE_NOISE: Final = "".join(map(chr, range(ord(" ") + 1)))

#: The symbologies a label may carry, in the conformance case's spelling. Code
#: 128 packs digit pairs and is narrower; Code 39 is what older scanners and
#: many label stocks assume. Which one a label prints is the label stock's
#: (owner, 2026-11-22), so the camera has to read both: `ACCESSION_FORMATS` in
#: `frontend/src/pages/components/BarcodeScanner.tsx` is that set, and
#: both conformance runners hold it and this to the case file. The desk's label
#: reader takes its formats from that set. `labels.py` draws from this too, and
#: refuses at import when the symbologies it can draw differ from it, so the
#: printer and the camera are held to one case file.
LABEL_SYMBOLOGIES: Final[tuple[str, ...]] = ("code128", "code39")

#: Damm's quasigroup of order 10, weakly totally antisymmetric: the table every
#: published Damm implementation uses.
_DAMM: Final[tuple[tuple[int, ...], ...]] = (
    (0, 3, 1, 7, 5, 9, 8, 6, 4, 2),
    (7, 0, 9, 2, 1, 5, 4, 8, 6, 3),
    (4, 2, 0, 6, 8, 7, 1, 3, 5, 9),
    (1, 7, 5, 0, 9, 8, 3, 4, 2, 6),
    (6, 1, 2, 3, 0, 4, 5, 9, 7, 8),
    (3, 6, 7, 4, 2, 0, 9, 5, 8, 1),
    (5, 8, 6, 9, 7, 2, 0, 1, 3, 4),
    (8, 9, 4, 5, 3, 6, 2, 0, 1, 7),
    (9, 4, 3, 8, 6, 1, 7, 2, 0, 5),
    (2, 5, 8, 1, 4, 3, 6, 7, 9, 0),
)

#: `re.ASCII` is what makes `[0-9]` mean what it says here: see the module docstring.
_SHAPE: Final = re.compile(rf"{LEAD}[0-9]{{{ACCESSION_LENGTH - 1}}}", re.ASCII)

#: The largest row id a code can carry.
MAX_SERIAL: Final = 10**SERIAL_DIGITS - 1

#: What an issued library card number starts with. Not `LEAD`, so a card and a
#: copy never share a code, and not 0, which a spreadsheet drops.
CARD_LEAD: Final = 4
#: The random part of a card number: a billion numbers per installation.
CARD_SERIAL_DIGITS: Final = 9
#: The width of an issued card number: lead, serial, check digit. Eleven is a
#: length no book or retail code has and not `ACCESSION_LENGTH`, so `classify`
#: tells a card by its length before any lookup.
CARD_LENGTH: Final = len(str(CARD_LEAD)) + CARD_SERIAL_DIGITS + 1
#: The largest serial `card_code` takes.
CARD_SERIAL_MAX: Final = 10**CARD_SERIAL_DIGITS - 1

#: `re.ASCII` for `_SHAPE`'s reason.
_CARD_SHAPE: Final = re.compile(rf"{CARD_LEAD}[0-9]{{{CARD_LENGTH - 1}}}", re.ASCII)

#: What a code typed by a person may look like, a card number or a copy's
#: existing number: letters and digits, with a dot, a slash or a hyphen between
#: them. No space, because a scanner reads none and a padded number would earn
#: a second row beside the unpadded one. ASCII letters alone, so upper casing
#: never changes a value's length.
TYPED_CODE_PATTERN: Final = r"^[0-9A-Za-z]+(?:[./-][0-9A-Za-z]+)*$"
#: The widest existing number a copy carries: `models.Book.existing_number`.
EXISTING_NUMBER_MAX: Final = 32

_TYPED_SHAPE: Final = re.compile(TYPED_CODE_PATTERN, re.ASCII)

#: The characters a pickup code is drawn from: see the module docstring.
PICKUP_ALPHABET: Final = "0123456789ABCDEFGHJKLMNPQRSTUVWX"
#: The letters a pickup code may start with.
_PICKUP_LEADS: Final = "".join(character for character in PICKUP_ALPHABET if character.isalpha())
#: The width of `pickups.code`: a lead letter, six drawn characters, the check.
PICKUP_CODE_LENGTH: Final = 8
_PICKUP_SHAPE: Final = re.compile(
    rf"[{_PICKUP_LEADS}][{PICKUP_ALPHABET}]{{{PICKUP_CODE_LENGTH - 1}}}", re.ASCII
)
#: An ISBN's shape whatever its check, read after `isbn.normalise`: ten
#: characters ending in a digit or `X`, or thirteen digits under a Bookland
#: prefix, the two `isbn.parse` checks.
_ISBN_SHAPE: Final = re.compile(
    rf"[0-9]{{9}}[0-9X]|(?:{'|'.join(isbn.BOOKLAND_PREFIXES)})[0-9]{{10}}", re.ASCII
)

#: What a scanned or typed string is, before any lookup.
Reading = Literal["accession", "isbn", "card", "unreadable"]


def _damm(digits: str) -> int:
    interim = 0
    for digit in digits:
        interim = _DAMM[interim][int(digit)]
    return interim


def mint(book_id: int) -> str:
    """The accession number of the Book with this id.

    Raises past `MAX_SERIAL` rather than widening, because a tenth digit would
    make a code ten long, which is an ISBN-10's length and the one property the
    shape exists for. `routers/books._bulk_assign_accession` skips such a row.
    """
    if not 0 < book_id <= MAX_SERIAL:
        raise ValueError(f"{book_id} is outside the range an accession number can carry")
    body = str(LEAD) + str(book_id).zfill(SERIAL_DIGITS)
    return body + str(_damm(body))


def is_accession(text: str) -> bool:
    """Whether `text` is, exactly, a minted accession number with a sound check digit."""
    return _SHAPE.fullmatch(text) is not None and _damm(text) == 0


def card_code(serial: int) -> str:
    """The library card number carrying this random serial, with its check digit.

    `patrons.issue_card_number` draws the serial and is the one caller in the
    application. Raises outside the serial's range rather than widening,
    because a twelfth digit is a UPC-A's length.
    """
    if not 0 <= serial <= CARD_SERIAL_MAX:
        raise ValueError(f"{serial} is outside the range a card number can carry")
    body = str(CARD_LEAD) + str(serial).zfill(CARD_SERIAL_DIGITS)
    return body + str(_damm(body))


def is_card(text: str) -> bool:
    """Whether `text` is, exactly, an issued library card number with a sound check digit.

    A card number an admin typed in another shape is a card all the same, and
    this answers False for it: only the desk's card field reads one.
    """
    return _CARD_SHAPE.fullmatch(text) is not None and _damm(text) == 0


def is_mistyped_card(text: str) -> bool:
    """Whether `text` has an issued card number's shape and an unsound check digit.

    **The minted shape alone** (owner, Q290): a card typed at a Lectern is
    refused before anything is filed only where it is eleven digits leading
    `4` and fails Damm, nearly every mistype of a real minted card, which would
    otherwise file a request in a stranger's name. Any other typed card,
    legacy included, is no mistype here (Q159); a legacy number that happens
    to have the minted shape and not its digit is the accepted corner, whose
    holder signs in or asks at the desk.
    """
    stripped = without_wedge_noise(text)
    return _CARD_SHAPE.fullmatch(stripped) is not None and _damm(stripped) != 0


def _luhn_32(body: str) -> int:
    """The Luhn mod 32 sum of `body`, whose last character is the check: zero when sound."""
    total = 0
    for position, character in enumerate(reversed(body)):
        value = PICKUP_ALPHABET.index(character) * (2 if position % 2 else 1)
        total += value // len(PICKUP_ALPHABET) + value % len(PICKUP_ALPHABET)
    return total % len(PICKUP_ALPHABET)


def pickup_code() -> str:
    """A fresh pickup code: a random lead letter, six random characters, then the check."""
    body = secrets.choice(_PICKUP_LEADS) + "".join(
        secrets.choice(PICKUP_ALPHABET) for _ in range(PICKUP_CODE_LENGTH - 2)
    )
    check = (len(PICKUP_ALPHABET) - _luhn_32(body + PICKUP_ALPHABET[0])) % len(PICKUP_ALPHABET)
    return body + PICKUP_ALPHABET[check]


def is_pickup_code(text: str) -> bool:
    """Whether `text`, wedge noise dropped and upper cased, has a pickup code's shape and a sound check."""
    code = without_wedge_noise(text).upper()
    return _PICKUP_SHAPE.fullmatch(code) is not None and _luhn_32(code) == 0


def without_wedge_noise(text: str) -> str:
    """`text` with `_WEDGE_NOISE` dropped from either end: the code `classify` read."""
    return text.strip(_WEDGE_NOISE)


def typed_code(text: str) -> str | None:
    """`text` as an existing number is stored and looked up, or None where it cannot be one.

    The wedge's noise dropped and upper cased, so `a12` typed at the desk finds
    the `A12` a member recorded. None for a code with a space or a character
    `TYPED_CODE_PATTERN` does not admit, or longer than `EXISTING_NUMBER_MAX`:
    no copy carries it, so a scan of it is unreadable rather than unknown.
    """
    stripped = without_wedge_noise(text)
    if len(stripped) > EXISTING_NUMBER_MAX or _TYPED_SHAPE.fullmatch(stripped) is None:
        return None
    return stripped.upper()


def existing_number(text: str) -> str | None:
    """`text` as `typed_code` spells it, or None where no copy may carry it as its existing number.

    None where `typed_code` is, and wherever `_misread` holds, which covers
    every code `classify` reads as something. The one rule the write refuses by
    (`schemas.book.ExistingNumber`) and a scan reads by (`circulation.copies`,
    the stocktake), so a code no copy may carry is unreadable at the desk
    rather than looked up and unknown.
    """
    typed = typed_code(text)
    return None if typed is None or _misread(typed) else typed


def _misread(typed: str) -> bool:
    """Whether `typed` has a label's, a card's or an ISBN's shape, whatever its check digit."""
    return any(shape.fullmatch(typed) for shape in (_SHAPE, _CARD_SHAPE)) or bool(
        _ISBN_SHAPE.fullmatch(isbn.normalise(typed))
    )


def classify(text: str) -> Reading:
    """What a scanned or typed string names: a copy, a book by ISBN, a library card, or nothing.

    `_WEDGE_NOISE` is dropped from either end, since a keyboard wedge ends its
    digits with a newline and may open them with a group separator. Nothing
    inside is: a code with a space inside it was not printed by this app. The
    answers cannot overlap, because each has a length the others lack: a copy
    is nine digits, an ISBN ten or thirteen, a card eleven.
    """
    stripped = without_wedge_noise(text)
    if is_accession(stripped):
        return "accession"
    if is_card(stripped):
        return "card"
    if isbn.parse(stripped) is not None:
        return "isbn"
    return "unreadable"
