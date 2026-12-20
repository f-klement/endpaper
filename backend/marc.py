"""MARC21 records in and out, as pure functions over bytes.

**Field reading is not written here.** `marc_fields.py` already parses MARCXML
for four catalogues, and a second parser would be a second set of field
decisions to keep in step. This module reuses it, through the door rather than
past it: what is left here is the upload's own policy, which refuses a record
with no title and nothing else.

**What the writer reads off a Book is deliberately narrow.** It carries the
bibliographic fields this app stores and nothing about the copy: no shelf mark,
no price, no acquisition source. That is what lets the SRU server reuse it for a
public record, and `tests/test_sru.py` pins the property so reading one fails
there. **The export's holdings are not read off a Book here**: the export route
hands each record its items as `Holding` values it built from the rows its
Shelf returned, and `record_element`, the SRU door, takes none.

**Round tripping is the test and it is the strongest available**: export a book,
import it into an empty catalogue, compare. A field the writer forgets and the
reader ignores is invisible to any other check.

**Nothing here touches the database.** Pure functions over bytes, which is why
both an export and an SRU response can call them.
"""

from __future__ import annotations

import io
import itertools
import logging
import re
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import IO, TYPE_CHECKING, BinaryIO, Final
from xml.etree import ElementTree

import bibliographic
import iso2709
import logs
import marc_fields
import metadata
import xml_parse
from authors import NAME_SEPARATOR
from catalogue import Heading, Link, Record
from enums import ClassificationScheme, HeadingKind, LinkRelationship, RecordCharset, RecordOrigin
from marc_fields import CopyQuestion, Fields, Subfields

if TYPE_CHECKING:  # pragma: no cover
    from models import Book

logger = logging.getLogger("endpaper.marc")


class MarcError(Exception):
    """The upload cannot be read as MARC at all.

    Distinct from a record this reader skipped: one bad record costs one
    record, and this is the whole file being the wrong thing. Mirrors
    `csv_import.ImportError_`, which the route turns into a 400 for the same
    reason: "0 books imported" tells somebody who picked the wrong file
    nothing.
    """


class SetFileChanged(MarcError):
    """A set file a load already counted no longer frames where the count found it whole:
    its bytes changed since. A state the load met, not a file this reader refuses, so a
    caller answers it apart from `MarcError`."""


#: The most records one upload may carry.
#:
#: **Refused past this rather than truncated, which is the opposite of
#: `csv_import.MAX_ROWS` and is deliberate.** A truncated reading history is a
#: partial reading history and the rows that were dropped are still that
#: person's own. A truncated catalogue exchange is an institution being told it
#: transferred its holdings when 20,000 of them arrived and the rest did not,
#: silently. The cataloguer can split the file; nobody can notice a silence.
#:
#: The same 20,000 the CSV reader allows, so one upload cannot become an
#: unbounded import by changing format.
MAX_RECORDS: Final = 20_000

#: This door's half of its allocation bound: a call of `read` peaks, by
#: `tracemalloc`, under this times the bytes uploaded plus
#: `xml_parse.ALLOCATION_FLOOR`, which says what the bound is and what holds it.
#:
#: Measured by `tracemalloc` on the suite pod, CPython 3.14.8 with expat
#: 2.8.5, about 1 MiB of each shape repeated. The costliest found that the
#: bounds in `xml_parse` admit, `'<e a="\u0100"/>\u0100b<x/>\u0100'`, an
#: element carrying an attribute at `xml_parse.BYTES_PER_ATTRIBUTED` and the
#: rest a bare element and tails, peaked at 29.6 times its size; empty
#: `datafield` elements, which this reader turns into entries, at 27.4; and a
#: page of `marc.write`'s densest records at 9.2. A nest past
#: `xml_parse.MAX_DEPTH` is refused within one chunk, and what one costs
#: unrefused is said there.
#:
#: **A value or tail of one character outside Latin 1 is the costliest filler
#: found**: CPython keeps one string for each Latin 1 character, so a tail of
#: `b` costs the tree nothing, while U+0100 costs a string of its own for two
#: bytes of document.
ALLOCATION_FACTOR: Final = 32

#: How many Books the export holds at once.
#:
#: **A bound on the server's memory, not on the size of the shelf**, and that
#: is the whole difference between this and `MAX_RECORDS` above. An upload is
#: volume a stranger chose and the cataloguer can split the file. A shelf is
#: the member's own and there is nothing for them to split, so refusing past a
#: count would take the export away from exactly the deployment library mode
#: exists for: the library in library mode is the deployment with the most
#: books.
#:
#: **100 is a query page, and what it costs at the worst is measured rather
#: than assumed.**
#: `tests/routers/test_imports_marc.py::TestThePageSizeThatBoundsTheExport`
#: builds the widest record a write through the API can produce, reading every
#: bound off its declaration rather than retyping it, and pins the page to the
#: byte:
#:
#: | a record of | one record | a page of 100 |
#: |---|---|---|
#: | `w`, one byte a character | 35,483 B | 3.38 MiB |
#: | `ä`, two | 51,673 B | 4.93 MiB |
#: | `&`, which `ElementTree` writes as five | 100,243 B | 9.56 MiB |
#: | `&` and 250 credited names | 127,379 B | 12.15 MiB |
#:
#: Every row carries `MAX_ONLINE_LINKS_PER_BOOK` `856` fields, each URL at
#: `ONLINE_LINK_URL_MAX_BYTES` as written and each label at its ceiling, which
#: is 25,272 bytes of the last row. The URL cap is on the escaped bytes
#: (`catalogue.Link`), so a URL weighs the same in every fill; the label, cut
#: at 200 characters, does not.
#:
#: **Widest is two questions, and the second is the one that bites.** How wide
#: a field may be is a `max_length`, and a `max_length` counts characters
#: where a page counts bytes, which is the first three rows. **How many fields
#: a record has is not a length at all**: `700` repeats once per credited
#: name, `_credited_names` splits `author` on commas, and nothing bounds the
#: count inside `AUTHOR_LINE_MAX`, so 500 characters is up to 250 names and
#: each one costs its scaffolding rather than its bytes. That is the last row,
#: 27% over the third, which is where a ceiling was once taken, and both critic seats found it
#: independently in the round that had just fixed the first question.
#:
#: **The pin is on the record's shape, not a platform limit.** Nothing
#: enforces it at runtime and no deployment was measured against it. What it
#: does is fail when the widest record's bytes move, which is what a wider
#: bound or a repeated field does, so that the numbers above stop being
#: quietly wrong. **The arm beside it names a field added or removed, by its
#: tag, and only that**: it compares a set, so a repetition and a widened
#: bound move the figure and are named by nothing, measured on the SRU twin at
#: 129,050 bytes moved with no arm red. A field fed by a relation this fixture
#: leaves empty renders nothing and is outside both.
#:
#: **It leaves no room at all, and the room was the defect.** The ceiling once
#: read 12 MiB against what was then a 10,210,803 byte page, and the arm was green on both a
#: small field added to the writer and `SUBTITLE_MAX` widened tenfold, because
#: 2,372,109 bytes of slack absorbed each of them. The pin is an equality now,
#: at `TestThePageSizeThatBoundsTheExport.PAGE_BYTES`.
#:
#: **The page's bytes are not its peak.** Building it holds every record's
#: string and the joined result at once, so the peak is a multiple of the
#: page above. The route table below is a typical page rather than this one,
#: so the worst case for one export is that multiple of the last row plus its
#: page of rows, and it does not move with the shelf, which is the property
#: the paging is for.
#:
#: **A stored row beats all of it, and the bound is on writes.** Two of these
#: numbers are ceilings the API applies and the restore path does not, because
#: `backup.py` inserts through Core: `DESCRIPTION_MAX` is a `max_length` on
#: the schema over a `Text` column, deliberately, so it needs no migration and
#: cannot make a stored book uneditable, and `MAX_CLASSIFICATIONS_PER_BOOK` is
#: checked on every API path and on no restored row. `models.py` records a
#: 3,000,256 byte description that reached the table before its ceiling
#: existed, and 32 classification rows on an otherwise widest record is 13.75
#: MiB a page. Neither is a shape this number defends against, and no count
#: would be.
#:
#: **What paging buys, measured through the route** on one node, single
#: process, real ORM over SQLite, `Loading.PUBLISHED`, `tracemalloc` peak
#: above the baseline, descriptions of 200 characters:
#:
#: | books | whole shelf | paged |
#: |---|---|---|
#: | 10,000 | 55.05 MiB | 1.02 MiB |
#: | 20,000 | 109.67 MiB | 1.03 MiB |
#: | 40,000 | 219.06 MiB | 1.05 MiB |
#:
#: One rises with the shelf and the other does not. **A smaller page costs
#: queries and almost no wall clock**: over 40,000 books, database work only,
#: the walk is 4.19 seconds in pages of 500 and 6.03 in pages of 100, against
#: roughly 32 seconds of serialisation either way.
#:
#: **What it does not bound is the download and the time.** A shelf of any
#: size still serialises in full, because the alternatives are a refusal and a
#: silence. See `docs/decisions.md` §The MARCXML export is paged rather than
#: capped for why that trade was taken and what each of the others would have
#: cost.
EXPORT_PAGE_RECORDS: Final = 100

#: The leader every record this app writes carries, 24 characters.
#:
#: Positions, per the MARC21 Bibliographic specification, "Leader":
#:
#: | 00 to 04 | `00000` | record length, computed by an ISO 2709 writer and meaningless in MARCXML |
#: | 05 | `n` | status: new |
#: | 06 | `a` | type: language material |
#: | 07 | `m` | bibliographic level: monograph |
#: | 08 | space | type of control: none |
#: | 09 | `a` | character coding: Unicode |
#: | 10 | `2` | indicator count |
#: | 11 | `2` | subfield code count |
#: | 12 to 16 | `00000` | base address of data, as 00 to 04 |
#: | 17 | `3` | encoding level: abbreviated |
#: | 18 | space | descriptive cataloguing form: non ISBD |
#: | 19 | space | multipart resource record level: not specified |
#: | 20 to 23 | `4500` | entry map, fixed by the standard |
#:
#: **17 is `3` and that is an honest claim rather than a default.** A record
#: this app writes carries a title, an author, a publisher and a date. It
#: carries no physical description beyond a page count, no notes field, no
#: series statement in `490` and no `008`. That is an abbreviated level record,
#: and coding it as full level (space) would tell the receiving cataloguer they
#: need not check it.
LEADER: Final = "00000nam a22000003  4500"

#: MARCXML's namespace, which `marc_fields` reads and this writes.
#:
#: Written as the default namespace on `<collection>` so a record reads as the
#: specification prints it. Taken from `marc_fields.NAMESPACE` rather than
#: spelled again: a reader and a writer disagreeing about the namespace produce
#: a file this app cannot read back, and the round trip test would be the only
#: thing that noticed.
NAMESPACE: Final = marc_fields.NAMESPACE

#: How a GND number is written back into `$0`, and the scheme name for `$2`.
#:
#: `marc_fields.GND_PREFIX` is the reader's half. Stored bare in
#: `classifications.number`, so the prefix is put back on the way out: `$0`
#: without it names no authority file and the reader drops it.
_GND_PREFIX: Final = marc_fields.GND_PREFIX

#: `$2` values naming the vocabulary a heading came from.
#:
#: Required whenever the second indicator is `7`, which is what "source
#: specified in subfield $2" means. Without it a receiving system has a heading
#: string and no way to know which thesaurus authorised it.
#:
#: **This names the vocabulary and only the vocabulary.** What the citing record
#: was asserting with the heading is `_HEADING_KIND_FIELD` below, because a
#: vocabulary has a code for that only where its own publisher issued one.
_SUBJECT_SOURCE: Final[dict[str, str]] = {
    ClassificationScheme.GND: "gnd",
    ClassificationScheme.LCSH: "lcsh",
}

#: Which field a heading goes in and what its `$2` says, where the record
#: declared what it was asserting.
#:
#: **The tag and the code are one decision, which is why they are one entry.**
#: Choosing them separately is how a carrier comes to be written as a subject:
#: `655 $2 gnd` loses the kind on the way back in, and `650 $2 gnd-carrier`
#: keeps it while filing a disc under what the book is about. Both halves are
#: read here or neither is.
#:
#: `655` is MARC's genre or form field, and it is where the GND's own two
#: segments arrive rather than a choice made here: the captured DNB record in
#: `tests/test_metadata.py` writes `655 #7 $a Fiktionale Darstellung $0
#: (DE-588)1071854844 $2 gnd-content`, and `marc_fields` reads that tag back.
#: **Not `338`**, which is RDA's carrier field and takes an RDA term. The row in
#: hand holds a GND number and a GND caption, so naming the RDA word for it
#: would be the crosswalk `marc_fields` refuses in as many words.
#:
#: **The absences are the rule rather than a short list.** A pair with no entry
#: writes `650` and the vocabulary's plain code, which is what a record that
#: declared nothing says and is the only thing available for a kind the
#: vocabulary cannot spell: there is no `lcsh-carrier`, so an LCSH row carrying
#: a kind exports without it and `tests/test_marc.py` pins that loss. The key
#: admits a null kind so one lookup answers for every row; no entry carries one,
#: because a record that declared nothing has nothing to spell.
_HEADING_KIND_FIELD: Final[dict[tuple[str, HeadingKind | None], tuple[str, str]]] = {
    (ClassificationScheme.GND, HeadingKind.CONTENT): ("655", "gnd-content"),
    (ClassificationScheme.GND, HeadingKind.CARRIER): ("655", "gnd-carrier"),
}


#: The code `040 $a` names each origin's cataloguing agency by.
#:
#: **`$a` is "MARC code or the name of the organization that created the original
#: record"**, per the MARC21 Bibliographic specification for field `040`, which
#: points at the MARC Code List for Organizations. The codes are that list's,
#: looked up 2026-11-14, except the DNB's: Germany assigns its own codes, and
#: the list's introduction says an ISIL "can be used in the same bibliographic
#: and holdings fields that are populated by MARC organization codes", so
#: `DE-101` is the German ISIL registry's entry for the Deutsche
#: Nationalbibliothek. The Polish National Library's `PlWaBN` is record 15546,
#: looked up 2026-11-16; its own records write `WA N` in `040`, which is a
#: Polish union catalogue symbol and not a code on that list.
#:
#: **Every absence is the rule rather than a gap.** An origin with no entry
#: writes no `040`, since a subfield naming an agency nobody can cite is a claim
#: nobody made:
#:
#: - Open Library, Google Books, K10plus, LIBRIS, BIBSYS and Melinda each have a
#:   code, and none of them is the agency that created the record they serve:
#:   the first two aggregate other catalogues' and publishers' records, and the
#:   other four are union catalogues whose records were made by their member
#:   libraries. Naming them in `$a` would be false, and the catalogue that did
#:   create it is not in the answer.
#: - The Royal Danish Library serves records it did not make either: they carry
#:   no `040` and name the Danish national bibliography's record in `035`.
#: - Every origin that is not a catalogue was created by this library or by
#:   whoever wrote the file, and this install has no organization code of its own.
#:
#: **`$d`, the modifying agency, is never written, for two reasons.** It would
#: name this library, which has no code to name it by. And this record is a
#: public surface: the SRU server serves `record_element` with no session, so a
#: `$d` would publish `books.record_modified_here`, which is kept internal. An
#: install code setting answers the first reason and not the second.
#: `tests/routers/test_sru.py::TestTheServiceAnswersARealRequest` holds it. A
#: cataloguer who receives a record with `$a` alone learns who made it and
#: nothing about who changed it, which is less than the column knows and
#: nothing that is untrue.
_CATALOGUING_AGENCY: Final[dict[RecordOrigin, str]] = {
    RecordOrigin.DNB: "DE-101",
    RecordOrigin.OENB: "As",
    RecordOrigin.NLG: "GRAtEVE",
    RecordOrigin.NKP: "CZ-PrNK",
    RecordOrigin.BNF: "FrPBN",
    RecordOrigin.LOC: "DLC",
    RecordOrigin.BNE: "SpMaBN",
    RecordOrigin.BNA: "AR-BaBN",
    RecordOrigin.BNU: "UY-MoBN",
    RecordOrigin.BN_PL: "PlWaBN",
}


def _cataloguing_agency(origin: RecordOrigin | None) -> str | None:
    """The code `040 $a` names for this origin, or None where none is citable."""
    return None if origin is None else _CATALOGUING_AGENCY.get(origin)


#: Characters XML 1.0 cannot carry, whatever the encoding.
#:
#: **A guard on the writer rather than on the column, and it is the file's
#: validity at stake rather than a display glitch.** `ElementTree` serialises a
#: control character verbatim into the output, so one `\x0c` anywhere in a
#: member typed description produces a download no XML parser will read,
#: including this app's own reader. Nothing upstream refuses them: a
#: description is `Text` with no character class, and a catalogue's `520` is
#: whatever that catalogue sent.
#:
#: Tab, newline and carriage return are legal and are left alone. Everything
#: else below U+0020, plus the surrogate and non-character code points, is
#: dropped.
_ILLEGAL_XML: Final = re.compile("[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def xml_text(value: object) -> str:
    """One subfield's value, as MARCXML may carry it. Public because `oai.py`
    writes Dublin Core text under the same rule.

    Normalised to NFC, because `marc_fields` normalises what it reads:
    a round trip through two different normal forms compares unequal while
    rendering identically, which is the defect that measurement records for the
    DNB. Control characters dropped: see `_ILLEGAL_XML`.
    """
    text = "" if value is None else str(value)
    return _ILLEGAL_XML.sub("", unicodedata.normalize("NFC", text))


def _datafield(
    tag: str, ind1: str, ind2: str, subfields: Iterable[tuple[str, object]]
) -> ElementTree.Element | None:
    """One `<datafield>`, or None if every subfield of it is empty.

    A field with no content is not a field. Returning None rather than an empty
    element keeps the caller a flat list of mappings instead of a chain of
    conditionals, and it means a Book with no publisher writes no `264` rather
    than one whose publisher is the empty string.
    """
    written = [(code, xml_text(value)) for code, value in subfields if xml_text(value)]
    if not written:
        return None
    field = ElementTree.Element(
        # A dict rather than keyword arguments: `Element`'s own first parameter
        # is called `tag`, so `tag=` would be the element name and not the
        # attribute MARCXML wants.
        "datafield",
        {"tag": tag, "ind1": ind1, "ind2": ind2},
    )
    for code, value in written:
        ElementTree.SubElement(field, "subfield", {"code": code}).text = value
    return field


def _credited_names(author: str | None) -> list[str]:
    """The `author` column split back into the people it names.

    **The exact inverse of `Fields.authors`**, which joins the names it
    read with `", "`. So a record this app wrote, read back and written again
    names the same people in the same order.

    The ambiguity this cannot resolve is worth stating rather than hiding: the
    column is one free text field, so `"Williams, John"` is either one person
    typed in catalogue order or two people called Williams and John.
    `bibliographic.flip_catalogue_name` has already turned every name **this app
    parsed** into direct order, so a comma in a stored value is the multiple
    author case for everything the app itself wrote. A member who typed a name
    in catalogue order is split, and that is the cost of the column being one
    string rather than a table.

    **Duplicates are kept where `authors.split_authors` drops them**, so a
    stored `"Tolkien, Tolkien"` is one author on a card and two `700` fields
    here. Left as it is: this serialises the column and the column says what
    it says, and a writer quietly disagreeing with the card would be a second
    answer to who wrote the book. It is also what makes the repeated field
    `EXPORT_PAGE_RECORDS` is measured against reachable.
    """
    return [name.strip() for name in (author or "").split(NAME_SEPARATOR) if name.strip()]


@dataclass(frozen=True, slots=True)
class Holding:
    """One item a record names: as the export route read it, or as `_items` read a file.

    **Values rather than the Book**, so this module never reads a copy column:
    `tests/test_sru.py::TestTheRecordCarriesNoColumnThePublicPayloadWithholds`
    walks this file for any attribute named like a column the public payload
    withholds, and the SRU server serves `record_element` with no session.
    **That walk matches names, so it does not cover the holdings**: a field
    called `location` would fail it and `shelving_location` passes. What keeps
    them off the public record is `record_element`'s signature, which takes
    none. The field names are MARC's because they are what each value becomes.
    """

    #: `876 $a`, the internal item number: the item's id.
    item_id: int | None
    #: `852 $c`, the shelving location: where the item stands.
    shelving_location: str | None = None
    #: `876 $p`, the piece designation: the accession number on its label.
    piece_designation: str | None = None
    #: `876 $x`, a nonpublic note: the number the item carried before this app
    #: (`models.Book.existing_number`). Not a second `$p`, which MARC 21 does not
    #: repeat, and not `$r`, which says a number is cancelled where this one
    #: still names the item.
    nonpublic_note: str | None = None


@dataclass(frozen=True, slots=True)
class InstanceRecord:
    """One exported record: an instance's description and the items behind it.

    `book` is any one of the items, since every item of an instance reads the
    same description through it. `control_number` is the lowest id of the
    items the requester sees, which `001` carries. `holdings` are those items,
    and nothing here filters them, for `stream`'s reason.
    """

    book: Book
    control_number: int | None
    holdings: tuple[Holding, ...] = ()


def _holdings(holdings: Sequence[Holding]) -> Iterator[ElementTree.Element | None]:
    """Each item as MARC 21's embedded holdings: `852` and `876`, linked by `$8`.

    `$8` is the field link: the item's place in the record, `n` on its `852`
    and `n.1` on its `876`, so a receiving system tells which location goes
    with which item. **An `852` only where the item has a location**: one
    carrying `$8` alone says nothing. The `876` is always written, so every
    item the requester sees is named by its id, and **it carries `$8` only
    beside an `852`**, since a link to a field that is not there is an orphan
    to a system that follows it. No call number, `852 $h`, until the library
    assigns one.
    """
    for position, holding in enumerate(holdings, start=1):
        link = str(position) if holding.shelving_location else None
        if link:
            yield _datafield("852", " ", " ", [("8", link), ("c", holding.shelving_location)])
        yield _datafield(
            "876",
            " ",
            " ",
            [
                ("8", link and f"{link}.1"),
                ("a", holding.item_id),
                ("p", holding.piece_designation),
                ("x", holding.nonpublic_note),
            ],
        )


def _record_element(
    book: Book, control_number: int | None, holdings: Sequence[Holding] = ()
) -> ElementTree.Element:
    """One Book's description as a `<record>`, with `holdings` after it.

    The mapping, in the order MARC prints it. Every row names the reader that
    takes it back, because a field written with no reader is a field the round
    trip cannot prove and the next person cannot trust.

    | Field | From | Read back by |
    |---|---|---|
    | `001` | `control_number`, an item's id | nothing: it names the record here |
    | `020 $a` | `isbn` | `Fields.isbn` |
    | `040 ## $a` | `record_origin`, through `_CATALOGUING_AGENCY` | nothing: an import is its own origin |
    | `041 0# $a` | `language` | `Fields.language` |
    | `050 #4 $a` | an `lcc` classification | this module's `_classifications` |
    | `082 04 $a` | a `ddc` classification | `Fields.ddc_headings` |
    | `100 0# $a` | the first credited name | `Fields.authors` |
    | `245 10 $a $b $n $p` | `title`, `subtitle`, `series_index`, `series_name` | `Fields.title_statement` |
    | `264 #1 $b $c` | `publisher`, `year` | `Fields.publisher`, `Fields.year` |
    | `300 ## $a` | `page_count` | `bibliographic.pages_from_extent` |
    | `505 0# $a` | `contents_note`, the note whole in one `$a` | `Fields.contents_note` |
    | `520 ## $a` | `description` | `Fields.description` |
    | `650 #7 $a $0 $2` | a `gnd` or `lcsh` subject | `Fields.controlled_subjects`, this module |
    | `655 #7 $a $0 $2` | a `gnd` content or carrier term | `Fields.controlled_subjects` |
    | `700 0# $a $4` | every credited name after the first | `Fields.authors` |
    | `856 4# $u $y` | an `online_links` row, never a file reference | `Fields.online_links` |
    | `852`, `876` | `holdings`, by `_holdings` | `_items`, into `ParsedMarc.holdings` |

    **`100` and `700` carry first indicator `0`, "forename".** That is the
    specification's name for a personal name in direct order, which is what
    `books.author` holds: `bibliographic.flip_catalogue_name` turns
    `Williams, John` into `John Williams` on the way in, and nothing here can
    turn it back without guessing which word is the surname. Coding it `1`,
    "surname", would tell a receiving cataloguer the name is inverted when it
    is not, and their filing would be wrong for every author with more than one
    forename.

    **`700` carries `$4 aut`.** `Fields` reads a `700`
    only when its relator code says the person wrote the thing, since
    translators and editors arrive in the same field. Without `$4` every author
    after the first is dropped on the way back in, and the batch would look
    correct: one author instead of three, with nothing failing.

    **`245` uses `$n` and `$p` for a series, which is what the reader does.**
    `Fields.title_statement` treats `$a` as the collective title and `$p` as the
    part somebody is holding, so a Book with a series writes the series name in
    `$a` and its own title in `$p`. Writing the title in `$a` and the series
    somewhere else would read back as a book whose title is the series.

    **The second indicator of `245` is `0`, not the number of non-filing
    characters.** `marc_fields` strips the non-sorting delimiters on the
    way in, so a stored title begins at its first character and there is nothing
    for a receiving system to skip. A non-zero count here would make it skip
    real letters.
    """
    record = ElementTree.Element("record")
    ElementTree.SubElement(record, "leader").text = LEADER
    ElementTree.SubElement(record, "controlfield", {"tag": "001"}).text = str(control_number)

    names = _credited_names(book.author)
    language = bibliographic.BIBLIOGRAPHIC_CODES.get((book.language or "").lower())

    fields = [
        _datafield("020", " ", " ", [("a", book.isbn)]),
        _datafield("040", " ", " ", [("a", _cataloguing_agency(book.record_origin))]),
        _datafield("041", "0", " ", [("a", language)]),
        *_classifications(book),
        _datafield("100", "0", " ", [("a", names[0] if names else None)]),
        _datafield(
            "245",
            # First indicator 1 whenever a 1XX exists, which is what it means:
            # "the title is also an added entry because the main entry is
            # somebody's name". 0 on a Book with no author at all.
            "1" if names else "0",
            "0",
            (
                [
                    ("a", book.series_name),
                    ("n", _series_number(book.series_index)),
                    ("p", book.title),
                    ("b", book.subtitle),
                ]
                if book.series_name
                else [("a", book.title), ("b", book.subtitle)]
            ),
        ),
        _datafield("264", " ", "1", [("b", book.publisher), ("c", book.year)]),
        _datafield("300", " ", " ", [("a", _extent(book.page_count))]),
        _datafield("505", "0", " ", [("a", book.contents_note)]),
        _datafield("520", " ", " ", [("a", book.description)]),
        *_subject_fields(book),
        *(_datafield("700", "0", " ", [("a", name), ("4", "aut")]) for name in names[1:]),
        *_online_links(book),
        *_holdings(holdings),
    ]
    for field in fields:
        if field is not None:
            record.append(field)
    return record


#: `856`'s second indicator for each relation; a null is blank, no statement.
#: Declaration order is MARC's `0`, `1`, `2`, as `marc_fields` reads it.
_LINK_INDICATORS: Final[dict[LinkRelationship, str]] = {
    relation: str(position) for position, relation in enumerate(LinkRelationship)
}


def _online_links(book: Book) -> Iterator[ElementTree.Element | None]:
    """The Book's catalogue links as `856`, first indicator `4`, HTTP.

    **Only `book.online_links`.** A Member's file references
    (`DigitalReference`) are never written: a path on their disk would leave
    the app in a file anybody may be handed (owner's ruling, 2026-10-15). A
    stored row goes through `Link.of` again, the import's own rule and cap,
    since a restore writes through Core.
    """
    for row in book.online_links:
        relation = LinkRelationship(row.relation) if row.relation else None
        link = Link.of(row.url, row.label, relation)
        if link is None:
            continue
        yield _datafield(
            "856",
            "4",
            _LINK_INDICATORS[relation] if relation else " ",
            [("u", link.url), ("y", link.label)],
        )


def _series_number(index: float | None) -> str | None:
    """A series index as `245 $n` writes it.

    Whole numbers without the decimal point, because `3.0` is not how a volume
    is numbered and `Fields.title_statement` reads the first digit run anyway, so
    `3.5` reads back as 3. **A fractional index does not survive the round
    trip**, and that is a property of `$n` being free text rather than something
    this writer can fix: the field carries `Bd. 3` and `[1]` in real records.
    """
    if index is None:
        return None
    return str(int(index)) if index == int(index) else str(index)


def _extent(page_count: int | None) -> str | None:
    """A page count as `300 $a` writes it.

    `bibliographic.pages_from_extent` requires the unit and takes the digit run
    before it, so the string has to name pages rather than being a bare number:
    a bare number reads back as nothing at all.
    """
    return None if page_count is None else f"{page_count} pages"


def _classifications(book: Book) -> Iterator[ElementTree.Element | None]:
    """The shelf notations: `082` for Dewey, `050` for Library of Congress.

    Separate fields rather than one, because they are separate schedules and a
    receiving system shelves by one of them. Repeatable: a book often carries
    two Dewey numbers at different precisions from two catalogues, and both are
    the catalogues' answers rather than a duplicate.
    """
    for entry in book.classifications:
        # **`==`, never `is`.** A stored row hands back a `str`, and `is`
        # against the enum is False for every row: the export would write no
        # call number at all, with a 200 and nothing in the log. A scheme a
        # library defined matches neither arm and writes no field, since this
        # app knows no MARC tag for it.
        scheme = entry.scheme
        if scheme == ClassificationScheme.DDC:
            # ind1 `0`: full edition. ind2 `4`: assigned by an agency other
            # than the Library of Congress, which is what this app is.
            yield _datafield("082", "0", "4", [("a", entry.number)])
        elif scheme == ClassificationScheme.LCC:
            yield _datafield("050", " ", "4", [("a", entry.number)])


def _subject_fields(book: Book) -> Iterator[ElementTree.Element | None]:
    """The authority controlled headings, with `$2` naming the vocabulary.

    **`650` for a subject and `655` for a content or carrier term**, which is
    `_HEADING_KIND_FIELD` and not a rule of its own.

    **`$a` is the caption and `$0` is the identifier, which is the same split
    the table stores.** A GND row keeps its number in `$0` with the
    `(DE-588)` prefix put back on, because that prefix is how MARC says which
    authority file a number belongs to and `Subfields.gnd_identifier` reads
    nothing without it.

    **What the record was asserting is carried rather than flattened, and the
    reader it goes back to is not the only one that matters.** `sru.py` serves
    this same record to a stranger who sent no session, so a heading written as
    a subject is this catalogue telling another institution that a disc is what
    a book is about, and their ingest has no way to know otherwise.
    `schemas/public.py` states the same choice for the JSON payload, which
    already publishes the kind: these are the two halves of one public server
    agreeing rather than a new position.

    **A row with no caption still writes a field, and that field reaches a
    stranger.** `_datafield` returns None only when *every* subfield is empty, so
    a caption-less row emits the identifier and the vocabulary with no `$a`:
    measured, `<datafield tag="655" ind1=" " ind2="7">` carrying `$0` and `$2`
    alone. Every reader skips it, `Fields.controlled_subjects` included, so no
    round trip can see it, which is why the arm pinning this asserts the bytes
    rather than the parse.

    **This paragraph used to claim such a row writes no field and cannot**, a
    claim that was false of `650` before this and became false of `655` here,
    which is the worse half: a genre or form field with no term is a stranger
    receiving a vocabulary code and an identifier and nothing to print.
    `Classification.label` is nullable and a MARC `082` supplies none, so it is
    reachable rather than hypothetical. **Whether such a field should be emitted
    at all is a behaviour question on a public path and has its own ticket**;
    writing the number into `$a` instead is refused either way, because that puts
    an identifier where a receiving catalogue prints a phrase.
    """
    for entry in book.classifications:
        # A stored scheme is a `str`, which looks up a `StrEnum` key by its
        # value; a scheme a library defined has no entry and writes nothing.
        scheme = entry.scheme
        vocabulary = _SUBJECT_SOURCE.get(scheme)
        if vocabulary is None:
            continue
        # **Coerced although the lookup below would match without it**, which is
        # the opposite direction from `_classifications`'s trap and the reason to
        # say so here: `HeadingKind` is a `StrEnum`, so a stored `"carrier"`
        # hashes and compares equal to the member and the pair would answer
        # correctly anyway. What the coercion buys is that the value is a member
        # from this line on, so an `is` test somebody adds later is not silently
        # False for every stored row, which is the failure the comment above
        # records for `scheme`.
        kind = HeadingKind(entry.kind) if entry.kind is not None else None
        tag, source = _HEADING_KIND_FIELD.get((scheme, kind), ("650", vocabulary))
        # LCSH stores the authorised heading string itself as `number`, since
        # the record carries no identifier for one. So the caption is the
        # number there and the label everywhere else, which is
        # `ClassificationScheme` saying the same thing from the other side.
        caption = entry.number if scheme == ClassificationScheme.LCSH else entry.label
        identifier = f"{_GND_PREFIX}{entry.number}" if scheme == ClassificationScheme.GND else None
        # ind2 `7`: the source of the heading is named in `$2`.
        yield _datafield(tag, " ", "7", [("a", caption), ("0", identifier), ("2", source)])


def record_element(book: Book) -> ElementTree.Element:
    """One Book as a `<record>` that carries its own namespace declaration.

    For a caller embedding a single record in a document of its own, which is
    what `sru.py` does: SRU wraps each record in its own `<recordData>` rather
    than handing over a `<collection>`.

    **The namespace goes on the record and not on the caller's root**, because
    the caller's root is in a different namespace. Written as a plain `xmlns`
    attribute for the reason `write` declares it the same way: everything
    `_record_element` builds carries an unqualified tag, so a parent whose own
    elements are namespace qualified would otherwise swallow the whole MARC
    subtree into the parent's default namespace with nothing failing.

    Nothing here filters, for the same reason nothing in `write` does. The
    caller resolved the Book through the Shelf.

    **One item, by its own id, and no holdings**: the SRU server publishes
    items and serves this with no session, so it takes no `Holding` at all.
    """
    record = _record_element(book, book.id)
    record.set("xmlns", NAMESPACE)
    return record


def _wrapper() -> tuple[str, str]:
    """The two halves of the `<collection>` a streamed export is written into.

    **Cut out of the empty document rather than spelled.** A streaming writer
    never holds the whole element, which is the point of it, so the wrapper has
    to be produced without one. Writing it as a literal would put the XML
    declaration's quoting, the attribute's quoting and the namespace in a
    second place to keep in step with `ElementTree`, and this repository has
    paid repeatedly for a rule that lists the spellings of something it could
    derive. So the empty collection is serialised once, at import, by the same
    call that serialises every record, and split at its closing tag.

    `short_empty_elements=False` is what makes that split exist: without it an
    element with no children is written `<collection ... />` and there is no
    closing tag to cut at. It is also why `write([])` now ends in an explicit
    closing tag where it used to self close. The same document, and the only
    difference this derivation makes to any output.
    """
    empty = ElementTree.tostring(
        ElementTree.Element("collection", {"xmlns": NAMESPACE}),
        encoding="unicode",
        xml_declaration=True,
        short_empty_elements=False,
    )
    cut = empty.rindex("</")
    return empty[:cut], empty[cut:]


_COLLECTION_OPEN, _COLLECTION_CLOSE = _wrapper()


def stream(pages: Iterable[Iterable[InstanceRecord]]) -> Iterator[str]:
    """A shelf as one MARCXML `<collection>`, a page of records at a time.

    Takes records somebody else resolved, which for the export route means
    instances and items through `Shelf.seen_by`. Nothing here filters, and
    nothing here may: a serialiser that decided visibility would be a second
    answer to the question `shelf.py` exists to answer once.

    **No `<collection>` element is ever built**, so the peak is one page of
    XML rather than a tree over the whole shelf, which was the other half of
    the cost: an `Element` tree is several times the size of the string it
    prints to.

    **Pages rather than a flat sequence of Books, because the page is the
    chunk.** One string is yielded per page and not one per record: a
    `StreamingResponse` over a sync iterator hands every chunk to
    `anyio.to_thread.run_sync`, one ASGI `send` and two more hops through this
    app's `SecurityHeadersMiddleware`. Measured over 20,000 records, that
    dispatch is 3,064 ms in total when the chunk is a record against 5.7 ms
    when it is a page. **Nothing here reads a page's length**, so this
    signature asks the caller to have chosen one rather than enforcing a size:
    `write` below hands over the whole shelf as a single page and is right to.

    **Any failure is loud at the receiver, and that is a property of writing
    the closing tag last.** The opening tag is yielded before `pages` is
    touched at all, and a `StreamingResponse` sends its status line before it
    pulls a chunk, so **every** failure from here on answers 200: not only one
    part way through, but the walk's very first query coming back an error.
    What each leaves is a `<collection>` that is never closed, which no XML
    parser accepts, so a half written catalogue exchange is a parse error on
    the cataloguer's side rather than a short file that reads as complete.
    That is the silence `docs/decisions.md` refuses for an oversized upload,
    and it is the trade streaming makes: a clean 500 for a body that cannot be
    mistaken for a whole one. Anything watching this route has to read the
    body rather than the status.

    A record's tags are unqualified and the namespace is declared once on the
    wrapper, so a record serialised on its own here is correct only inside
    that wrapper. `record_element` is the function for a caller that needs a
    record to stand alone.
    """
    yield _COLLECTION_OPEN
    for page in pages:
        yield "".join(
            ElementTree.tostring(
                _record_element(entry.book, entry.control_number, entry.holdings), encoding="unicode"
            )
            for entry in page
        )
    yield _COLLECTION_CLOSE


def write(books: Iterable[Book]) -> str:
    """A shelf as one MARCXML `<collection>`, whole.

    **No production caller, and that is the state of it rather than an
    omission.** The export route reached for this and was the defect: a
    function that materialises a document has no bound, and the shelf it was
    handed had none either. `sru.py` embeds one record at a time through
    `record_element`. What is left is `tests/test_marc.py`, which exports a
    Book and reads it back through the parser that reads live DNB and K10plus
    answers, and needs a document to do it.

    **A route wanting MARCXML wants `stream`.** That is not advice this
    docstring can enforce, so it is enforced next to it:
    `tests/routers/test_imports_marc.py::TestNoProductionModuleWritesAWholeCollection`
    parses every module outside the tests and fails on a call to this.

    One page handed to `stream`, so there is one serialisation of a collection
    here and not two to keep in step. **Each Book is its own record, by its own
    id and with no holdings**, which is all a test of the description needs;
    a test of the holdings hands `stream` an `InstanceRecord`.
    """
    return "".join(stream([[InstanceRecord(book, book.id) for book in books]]))


# ── Reading ───────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class ParsedMarc:
    """What an uploaded file turned out to hold.

    `skipped` is the count of records this reader could not turn into a book,
    which is almost always a record with no `245 $a`. Counted rather than
    dropped silently, so the summary adds up to the number of records in the
    file and a cataloguer can tell "we took 400 of 400" from "we took 400 of
    412".
    """

    records: tuple[Record, ...]
    skipped: int
    #: Each record's `856` links, at the same position as the record. Beside
    #: `Record` rather than on it: links are this upload's to keep on the Book
    #: (owner's ruling, 2026-10-15), and a `Record` field would join every
    #: catalogue merge and fold that never reads one. Empty means none for all.
    links: tuple[tuple[Link, ...], ...] = ()
    #: Each record's items (`_items`), at the same position as the record and
    #: beside it for the links' reason. Empty means none for all.
    holdings: tuple[tuple[Holding, ...], ...] = ()

    def __post_init__(self) -> None:
        if any(len(each) not in (0, len(self.records)) for each in (self.links, self.holdings)):
            raise ValueError("one tuple of links and of holdings per record, or none at all")

    @property
    def total(self) -> int:
        return len(self.records) + self.skipped

    def entries(self) -> Iterator[tuple[Record, tuple[Link, ...], tuple[Holding, ...]]]:
        """Each record with its links and its items."""
        none = ((),) * len(self.records)
        return zip(self.records, self.links or none, self.holdings or none, strict=True)


#: How much of the file is sniffed for the two shapes that are refused outright.
#:
#: A prolog and a doctype are both in the first few hundred bytes of any real
#: file. The scan is over the whole content for the doctype and over this
#: prefix for the encoding check, because the second is about how the bytes are
#: encoded and the answer is decided by the first four of them.
_SNIFF: Final = 1024

#: `metadata.DOCTYPE` as bytes, because an upload is parsed from bytes.
#:
#: **From that constant rather than spelled again.** It is the same construct
#: being refused for the same reason, and two spellings of it would let one be
#: tightened while the other stayed as it was.
_DOCTYPE_BYTES: Final = metadata.DOCTYPE.encode("ascii")

#: A byte order mark, which UTF-8 does not need and some editors write before the prolog.
_UTF8_BOM: Final = b"\xef\xbb\xbf"


def _parsed(content: bytes) -> ElementTree.Element:
    """The upload as an element tree, refusing what makes its size a lie.

    **Parsed from bytes, not from text, and that is load bearing rather than a
    convenience.** `ElementTree.fromstring` raises `ValueError` on a `str`
    carrying an encoding declaration, and every MARCXML file in the world
    carries one, including the ones this module writes. Decoding first and
    parsing the result would fail on the app's own export.

    Three refusals, in this order:

    * **A NUL byte in the first kilobyte.** That is a UTF-16 or UTF-32 file,
      and it is refused rather than supported for one reason: the doctype check
      below is a byte scan, so it is exact for the ASCII compatible encodings
      and blind to the others. Refusing the encodings the scan cannot see is
      what makes the scan a guarantee rather than a guess. No catalogue writes
      MARCXML in UTF-16.
    * **Anything but markup first.** `read` sends ISO 2709 elsewhere before this, so a
      file reaching here that does not open with `<` is neither format, and the
      refusal names both rather than quoting the XML parser's complaint.
    * **A doctype anywhere.** `xml.etree` expands internal entities, so a
      5 MB upload carrying one can define an entity worth a thousand times its
      own bytes, and the upload cap stops bounding the cost. `metadata._parsed`
      records the measurement: ten characters nested six deep expand to a
      million. An upload is a larger surface than a catalogue response, not a
      smaller one, so this is the same refusal applied where it matters more.
    """
    if b"\x00" in content[:_SNIFF]:
        raise MarcError("That file is not text this reader can take. MARCXML is written in UTF-8.")
    if not content.removeprefix(_UTF8_BOM).lstrip().startswith(b"<"):
        raise MarcError("That file is neither MARCXML nor ISO 2709, the two MARC files this reader takes.")
    if _DOCTYPE_BYTES in content:
        raise MarcError("That file carries a document type declaration, which is refused.")
    try:
        parser = ElementTree.XMLParser(target=xml_parse.DepthBoundedTree())  # noqa: S314  doctype refused above, bytes capped, depth bounded
        return xml_parse.fed(parser, content)
    except (ElementTree.ParseError, ValueError, LookupError) as error:
        # **`ValueError` as well as `ParseError`, and it is not defensive.**
        # `ElementTree.fromstring` raises `ValueError("multi-byte encodings are
        # not supported")` for any XML declaration naming one, EUC-JP, Shift_JIS,
        # gb2312, big5 and UTF-7 among them. Measured through the route: without
        # this arm a 92 byte body is a **500** with a traceback, where the
        # documented answer to an encoding this reader refuses is a 400.
        #
        # **`LookupError` for the declaration naming an encoding Python has
        # never heard of**, which is neither of the other two and was the same
        # 500. Found by generating the declaration rather than listing it: the
        # `ValueError` arm covered one member of the class, the multi-byte
        # codecs, and nothing covered the rest. The upload is parsed from
        # bytes, so the declaration is read; the catalogue and feed doors parse
        # text, where a declaration names nothing and this cannot arise.
        raise MarcError(f"That file is not XML this reader can take: {error}") from error


#: The source name a record read out of an uploaded file carries.
#:
#: `Record.source` names the catalogue that made the assertion. Here that is
#: whoever wrote the file, whom this app cannot know, so it names the format
#: instead. It is deliberately not a catalogue name: writing `"dnb"` on a
#: record somebody uploaded would attribute a stranger's cataloguing to the
#: German National Library.
SOURCE: Final = "marc"


def _call_number(entry: Subfields) -> str | None:
    """An `050` field as one Library of Congress call number.

    `$a` is the classification and `$b` the item number, and they are one
    notation split across two subfields rather than two assertions: `QA76.73`
    and `.P98 2021` name a shelf position together and neither means anything
    alone. Joined with a space, which is how the notation is printed and how
    `classifications.number` already holds one.
    """
    parts = [part for part in (entry.get("a"), entry.get("b")) if part]
    return " ".join(parts) or None


def _extra_headings(fields: Fields) -> list[Heading]:
    """The two schemes `marc_fields.py` has no reader for.

    It reads Dewey from `082` and GND from the subject fields, because those are
    what the catalogues it queries send. A file a library hands over carries the
    other two, and this app has columns for both:

    * `050` is the Library of Congress call number, which is the field a MARC
      export exists to carry: it is what the receiving library shelves by.
    * `650` declaring `lcsh` (by `$2`, a `$0` prefix, or second indicator 0 as
      `Subfields.subject_vocabulary` reads it) and carrying no GND number is a
      Library of Congress subject heading.
      `Fields.controlled_subjects` puts its `$a` in `subjects` and writes no
      heading, because it looks for a GND number and there is none. The
      authorised string **is** the identifier for LCSH, which is
      `ClassificationScheme` saying so, so it goes in `number`, in
      `Subfields.heading_label`'s form: the one a local copy confirmed it in.

    **The `$2` reader is `Subfields.subject_vocabulary` since #134**, where this
    module used to hold a second copy called `_uncontrolled_source`. Both lower
    cased and both existed to make one vocabulary one string; two copies of that
    is one rule that can drift, and the case folding is exactly the half a
    reader would quietly leave out of the second copy.

    Ordered call number first, which is `classifications.SCHEME_ORDER`
    saying the same thing: a shelf classification outranks a subject heading
    when a book runs out of room.
    """
    headings = [
        Heading(ClassificationScheme.LCC, number)
        for entry in fields.get("050")
        for number in [_call_number(entry)]
        if number
    ]
    headings += [
        Heading(ClassificationScheme.LCSH, heading)
        for entry in fields.get("650")
        if entry.subject_vocabulary("650") == "lcsh" and entry.gnd_identifier() is None
        for heading in [entry.heading_label()]
        if heading
    ]
    return headings


def _record(fields: Fields) -> Record | None:
    """One MARC record as evidence about a book, or None if it names none.

    **Every scalar is read by `marc_fields.py`**, so a record this app imports
    is read exactly as a record this app looks up is. What is here
    rather than there is the policy that differs, and there are three pieces of
    it.

    **A record with no title is the only thing refused.** `metadata._dnb_record`
    also refuses a title that names a volume slot and refuses a disc, and both
    refusals are right where they are and wrong here. They exist because the
    DNB's `num=` index matches cross references, so the catalogue answers with a
    record about a different object and taking it poisons the entry. An upload
    is a cataloguer handing over their own file. `Bd. 3` may be exactly what
    they catalogued, and a reader that drops rows they will never be told about
    is worse than one that imports a thin record they can see and fix.

    **Author identifiers are not read**, though the field is the same `100 $0`.
    `_k10plus_record` states the rule and `_dnb_record` repeats it: a catalogue
    is not read for a person's identifier until somebody has compared it live.
    Nobody can compare an arbitrary uploaded file, and writing an
    `author_identifiers` entry would put an unverified assertion into the
    authority store where every other entry has been checked.

    **`700` needs `$4 aut` to count as an author**, which is
    `marc_fields.Fields`'s rule and not this reader's. Where nothing
    is credited with writing the book, `Fields.credited_names` names everybody
    the record names, which is what an edited volume looks like in MARC.
    """
    title, subtitle, series_name, series_index = fields.title_statement()
    if not title:
        return None

    subjects, gnd = fields.controlled_subjects()

    # `from_upload`, not `Record(...)`: an over-wide string in a file somebody
    # handed over is cut to the column rather than dropped, because
    # `books.title` is NOT NULL and a dropped title costs the row. The reason in
    # full, and the network path it differs from, are on that classmethod.
    return Record.from_upload(
        source=SOURCE,
        isbn=fields.isbn(),
        title=title,
        subtitle=subtitle,
        author=fields.authors() or fields.credited_names(),
        publisher=fields.publisher(),
        year=fields.year(),
        description=fields.description(),
        contents_note=fields.contents_note(),
        language=fields.language(),
        page_count=bibliographic.pages_from_extent(fields.extent()),
        series_name=series_name,
        series_index=series_index,
        subjects=tuple(subjects),
        headings=tuple(fields.ddc_headings() + _extra_headings(fields) + gnd),
    )


# ── Holdings in ───────────────────────────────────────────────────────────────


def _items(fields: Fields) -> tuple[Holding, ...]:
    """The items a record says its library holds, one `Holding` a field (owner, Q395).

    Read off three shapes, in this order:

    * **Each `876`** is one item: its barcode in `$p`, a number it carried
      before in `$x` (what `_holdings` writes), and its location from the `852`
      its `$8` links to.
    * **Each `852` no `876` links to** is one item of its own, `$c` its
      location and `$p` its barcode, which MARC 21 defines on the `852` too,
      **where it carries either** (`_names_an_item`). An `852` an `876`
      links to is that item's location and no second item.
    * **Each `952`** is one Koha item: `$c` its shelving location, `$p` its
      barcode. Koha writes it on every record it exports with items.

    `item_id` is None on every one: an id names an item in the system that
    wrote the file, and the copy this import makes is given its own. **A
    field carrying no value is no item** (`_carrying`).
    """
    locations = {_link_number(entry): entry for entry in fields.get("852") if entry.get("8")}
    linked: set[str] = set()
    items: list[Holding] = []
    for entry in _carrying(fields, "876"):
        link = _link_number(entry)
        location = locations.get(link) if link else None
        if location is not None:
            linked.add(link)
        items.append(
            Holding(
                None,
                shelving_location=location.get("c") if location is not None else None,
                piece_designation=entry.get("p"),
                nonpublic_note=entry.get("x"),
            )
        )
    items += [
        Holding(None, shelving_location=entry.get("c"), piece_designation=entry.get("p"))
        for entry in _carrying(fields, "852")
        if _link_number(entry) not in linked and _names_an_item(entry)
    ]
    items += [
        Holding(None, shelving_location=entry.get("c"), piece_designation=entry.get("p"))
        for entry in _carrying(fields, "952")
    ]
    return tuple(items)


def _carrying(fields: Fields, tag: str) -> list[Subfields]:
    """Each `tag` field carrying a value. `Fields` keeps an empty datafield as
    an entry, and an empty `952` is forty bytes: read as an item, every one
    would be an owned copy, numbered and labelled."""
    return [entry for entry in fields.get(tag) if any(value.strip() for value in entry.values())]


def _names_an_item(entry: Subfields) -> bool:
    """Whether an unlinked `852` carries a barcode, `$p`, or a location, `$c`.

    A copy cataloguing file carries the record's source library's `852`,
    typically `$a $b $h` (institution, sublocation, call number) and nothing
    else. Read as an item, it would arrive as an owned, labelled copy of a
    book this library does not hold.
    """
    return any((entry.get(code) or "").strip() for code in ("p", "c"))


def _link_number(entry: Subfields) -> str:
    """The linking number of a field's `$8`, the part before its first `.` or `\\`.

    `1.1\\x` on an `876` and `1` on its `852` both answer `1`, which is how an
    item finds its location. Empty where the field carries no `$8`, which links
    nothing: an `852` with none is never taken for a linked one.
    """
    return re.split(r"[.\\]", entry.get("8") or "", maxsplit=1)[0]


#: A local copy's answer to `marc_fields.Fields.copy_questions`: the questions
#: it confirms, asked once for a whole file.
type CopyLookup = Callable[[set[CopyQuestion]], frozenset[CopyQuestion]]


def read(
    content: bytes, copies: CopyLookup | None = None, charset: RecordCharset | None = None
) -> ParsedMarc:
    """An uploaded MARCXML or ISO 2709 file as records, counting what it could not read.

    **ISO 2709 is told apart by its first record** (`iso2709.sniff`) and converted record by
    record to MARCXML, so from there both read the same code. A record the framing or the
    library refuses is counted in `skipped`, as a record with no title is. `charset` reads
    every ISO 2709 record from that set whatever its leader/09 says, and a MARCXML file
    ignores it, since XML declares its own encoding.

    **One unreadable record costs one record.** A file a library hands over is
    the product of years and is not uniformly clean; failing the batch on the
    first record with no `245` would throw away every good one and give the
    cataloguer nothing to act on. This is `csv_import.ParsedFile.skipped`
    applied to a different format for the same reason.

    **The file being the wrong thing entirely is a different answer**, and is
    `MarcError`: neither MARCXML nor ISO 2709, XML that does not parse, a
    doctype, an encoding this reader refuses, no `<record>` element anywhere,
    more records than `MAX_RECORDS`, or an ISO 2709 file on a server whose
    converter cannot run.

    **A scalar is bounded here and a heading is not**, and the two are not one
    rule. `_record` builds through `catalogue.Record.from_upload`, so a title,
    subtitle, author, publisher, description or series name too wide for its
    column is cut to it, and a URL, volume id or language code that a cut would
    rename is dropped instead. `catalogue.Heading` is deliberately unbounded, because a
    400 character heading is a real thing to have parsed and a bad thing to have
    raised on halfway through a file; `classifications.bounded_headings` is
    where an unusable entry is dropped, one layer later, with the whole record
    in hand.

    **`copies` answers every chunk's copy questions in one call**, so an
    upload costs a query per vocabulary per chunk rather than one per subject
    field. A MARCXML file is one chunk; an ISO 2709 file is one per
    `_CHUNK_RECORDS` records or `_CHUNK_BYTES` of MARCXML.
    Without it no second indicator counts outside a Library of Congress record.
    """
    records = []
    links = []
    items = []
    skipped = 0
    refused = 0
    for nodes, unreadable in _chunks(content, charset):
        refused += unreadable
        # Built twice where a lookup is passed: `held` must exist before the
        # records it confirms. Here rather than in a helper, since a function
        # building `Fields` outside the carrier door is what
        # `test_metadata.py::TestTheCarrierTestIsTheOnlyWayIn` refuses.
        asked = (
            {question for node in nodes for question in Fields(node).copy_questions()} if copies else set()
        )
        held = _held(copies, asked)
        for node in nodes:
            fields = Fields(node, held)
            record = _record(fields)
            if record is None:
                skipped += 1
            else:
                records.append(record)
                links.append(tuple(fields.online_links()))
                items.append(_items(fields))
    if skipped:
        logger.info(
            "Skipped %d MARC records with no title",
            skipped,
            extra=logs.event("marc_record.skipped", count=skipped, reason="no_title"),
        )
    return ParsedMarc(
        records=tuple(records), skipped=skipped + refused, links=tuple(links), holdings=tuple(items)
    )


def _held(copies: CopyLookup | None, asked: set[CopyQuestion]) -> frozenset[CopyQuestion]:
    """What `copies` confirms of `asked`, asking nothing where there is no
    lookup or no question."""
    return copies(asked) if copies and asked else frozenset()


#: How many converted ISO 2709 records are parsed into trees before they become `Record`s.
#:
#: **A bound on memory, not on the file**: a tree costs up to `ALLOCATION_FACTOR` times its
#: MARCXML, and ISO 2709 converts to more MARCXML than its own size (a two byte empty
#: subfield is a thirty byte element), so the file's trees are never held at once. Whichever
#: of the two is reached first ends a chunk; a record over the byte figure is a chunk alone.
_CHUNK_RECORDS: Final = 500
_CHUNK_BYTES: Final = 1024 * 1024


def _chunks(content: bytes, charset: RecordCharset | None) -> Iterator[tuple[list[ElementTree.Element], int]]:
    """The file's `<record>` elements in chunks, each with how many records were refused
    before they could become one. A MARCXML file is one chunk, as it is one tree."""
    if not iso2709.sniff(content):
        yield _record_nodes(_parsed(content)), 0
        return
    nodes: list[ElementTree.Element] = []
    refused = size = 0
    for converted in _converted(content, charset):
        node = _record_node(converted)
        if node is None:
            refused += 1
        else:
            nodes.append(node)
            size += len(converted or b"")
        if len(nodes) >= _CHUNK_RECORDS or size >= _CHUNK_BYTES:
            yield nodes, refused
            nodes, refused, size = [], 0, 0
    yield nodes, refused


def _converted(content: bytes, charset: RecordCharset | None) -> Iterator[bytes | None]:
    """`iso2709.converted` over the upload, with more records than `MAX_RECORDS` and a
    converter that cannot run each as `MarcError`.

    **Counted as framed, refusals included, and before any record is converted**, so the cap
    is on what the file holds and costs no library call. **A converter that cannot run is a
    400 rather than a 500**, so the member is told their file was not read; why is the
    install's business and not theirs, so the converter has logged it at error and the member
    is told no path.
    """
    try:
        yield from iso2709.converted(io.BytesIO(content), charset, most=MAX_RECORDS)
    except iso2709.TooManyRecords as error:
        raise MarcError(
            f"That file holds more than {MAX_RECORDS} records. Split it and import the parts."
        ) from error
    except iso2709.Unavailable as error:
        raise MarcError("This server cannot read ISO 2709 files.") from error


def _record_node(converted: bytes | None) -> ElementTree.Element | None:
    """One converted record as its element, or None where it is not one well formed MARCXML
    `<record>`: a character the XML grammar forbids costs that record and not the file."""
    if converted is None:
        return None
    try:
        root = _parsed(converted)
    except MarcError:
        return None
    return root if root.tag == marc_fields.RECORD_TAG else None


def _record_nodes(root: ElementTree.Element) -> list[ElementTree.Element]:
    """Every `<record>` in a parsed file, or `read`'s `MarcError` where there is
    none to read or more than `MAX_RECORDS`."""
    # `iter` rather than `findall`, so a `<record>` reached through a wrapper
    # is found: an SRU response nests them under `<recordData>`, and a
    # cataloguer exporting from their own system may hand over either shape.
    nodes = list(root.iter(marc_fields.RECORD_TAG))
    if not nodes:
        # A bare `<record>` with no namespace is the other real shape, and it
        # is worth naming rather than reporting an empty file: several tools
        # write MARCXML without declaring the namespace, and the difference is
        # invisible in a text editor.
        if root.tag.endswith("record") or any(node.tag.endswith("record") for node in root.iter()):
            raise MarcError(
                f"That file has records but no MARCXML namespace on them. Records must be in {NAMESPACE}."
            )
        raise MarcError("That file holds no MARC records.")

    if len(nodes) > MAX_RECORDS:
        raise MarcError(
            f"That file holds {len(nodes)} records and the limit is "
            f"{MAX_RECORDS}. Split it and import the parts."
        )
    return nodes


# ── Record sets ───────────────────────────────────────────────────────────────
#
# Ticket 896, owner Q329: a vendor's set file is up to 256 MiB and 250,000 records, so it is
# never read whole as `read` reads an upload. It is counted first, then read record by record
# from where its load stopped, and records reach `read_keyed` a chunk at a time.

#: The most records one record set file holds (owner Q329). Counted before a load applies
#: anything (`count_set_records`), so a file past it is refused rather than cut short.
MAX_SET_RECORDS: Final = 250_000

#: How much of a set file is read to tell ISO 2709 from MARCXML: one whole record at
#: `iso2709`'s widest, since `iso2709.sniff` finds the terminator its length names.
_SET_HEAD: Final = 100_000

#: How much of a MARCXML set file is read and fed at once.
_SET_PART: Final = 1024 * 1024


@dataclass(frozen=True, slots=True)
class KeyedRecord:
    """One record of a set file, with what a load matches and withdraws it by.

    `key` is its `001`, stripped, or None where it has none; `withdrawn` is a leader/05 of
    `d`. `record` is None for a record with no title or one that could not be read, which a
    load refuses unless it only withdraws.
    """

    key: str | None
    withdrawn: bool
    record: Record | None
    links: tuple[Link, ...]


class _RecordCutter(xml_parse.DepthBoundedTree):
    """A bounded tree builder that cuts each MARCXML `<record>` from its parent as it ends.

    **What keeps a 256 MiB file one record's tree**: a finished record is handed to the
    reader and the wrapper keeps nothing of it, and **a finished element outside every
    record is dropped from its parent too**. Every record it held was cut already, so what
    is left holds nothing the reader takes; kept, a file of records in no namespace, or of
    large siblings beside them, would build its whole tree before `_cut_records` refused it.
    The parents are tracked here because the builder does not expose its own stack.
    """

    def __init__(self) -> None:
        super().__init__()
        self._open: list[ElementTree.Element] = []
        self._cut: list[ElementTree.Element] = []
        #: How many records are open: inside one, an element is a field and stays.
        self._in_records = 0

    def start(self, tag: str, attrs: dict[str, str], /) -> ElementTree.Element:
        element = super().start(tag, attrs)
        self._open.append(element)
        if tag == marc_fields.RECORD_TAG:
            self._in_records += 1
        return element

    def end(self, tag: str, /) -> ElementTree.Element:
        element = super().end(tag)
        self._open.pop()
        if tag == marc_fields.RECORD_TAG:
            self._in_records -= 1
            self._drop(element)
            self._cut.append(element)
        elif not self._in_records:
            self._drop(element)
        return element

    def _drop(self, element: ElementTree.Element) -> None:
        if self._open:
            self._open[-1].remove(element)

    def taken(self) -> list[ElementTree.Element]:
        """The records finished since the last call."""
        cut, self._cut = self._cut, []
        return cut


@dataclass(frozen=True, slots=True)
class SetMarks:
    """A set file counted, and where in the file a load reads every `every`th record starts.

    `offsets[k]` is where record `k * every` starts, one past the last record included, so
    a load resumes at any position by a seek and fewer than `every` records read past it.
    """

    total: int
    iso2709: bool
    every: int
    offsets: tuple[int, ...]


#: What a MARCXML spool is read inside. Each record in it declares its own namespace, so a
#: reading entered at any record's offset after this opening is well formed.
_SPOOL_OPEN: Final = b"<collection>"
_SPOOL_CLOSE: Final = b"</collection>"


def count_set_records(stream: BinaryIO) -> int:
    """How many records a set file holds, reading it to its end and converting nothing.
    `MarcError` where its MARCXML does not parse, or where its ISO 2709 framing fails."""
    return sum(1 for _ in _counted(_set_entries(stream)))


def mark_set_records(stream: BinaryIO, spool: IO[bytes], every: int) -> SetMarks:
    """Count a set file as `count_set_records` does, marking every `every`th record.

    **What makes a step cost the same wherever it resumes**: an ISO 2709 record is its own
    bytes, so the file itself is marked. A MARCXML record cannot be entered midway, the
    namespaces it reads by being declared above it, so each record is written to `spool`
    standing alone and the spool is marked. `set_records_from` reads from a mark.
    """
    if is_iso2709(stream):
        return _marked(_counted(iso2709.framed(stream)), stream, every, iso=True)
    spool.write(_SPOOL_OPEN)
    standing = _standing_alone(_counted(_cut_records(stream)), spool)
    marks = _marked(standing, spool, every, iso=False)
    spool.write(_SPOOL_CLOSE)
    return marks


def _counted[T](entries: Iterable[T | None]) -> Iterator[T]:
    """Each entry of a set file, `MarcError` at a framing failure.

    **A framing failure refuses the file** rather than counting as one refused record,
    because the framing ends there and nothing after it is read: a full load counted that
    way would sweep every Book whose record lay past the bad length.
    """
    for total, entry in enumerate(entries, start=1):
        if entry is None:
            raise MarcError(
                f"Record {total:,} of that file is not framed as ISO 2709 says, its length or "
                "its terminator wrong, so nothing after it can be read. The file was not loaded."
            )
        yield entry


def _unchanged[T](entries: Iterable[T | None]) -> Iterator[T]:
    """Each entry of a set file a load already counted, `SetFileChanged` at a framing failure.

    **The count proved these bytes frame whole**, so a failure now means the file changed
    since. Passed through as one refused record, it would still count toward the load's
    position, which could then reach the total with records unread, and the full load's
    sweep would withdraw their Books.
    """
    for entry in entries:
        if entry is None:
            raise SetFileChanged(
                "That file changed after the load counted it, so the load stopped. Load it again."
            )
        yield entry


def _marked(entries: Iterable[object], file: IO[bytes], every: int, *, iso: bool) -> SetMarks:
    """Count `entries`, taking `file`'s offset at the start and after every `every`th."""
    offsets = [file.tell()]
    total = 0
    for _ in entries:
        total += 1
        if total % every == 0:
            offsets.append(file.tell())
    return SetMarks(total=total, iso2709=iso, every=every, offsets=tuple(offsets))


def _standing_alone(
    records: Iterable[ElementTree.Element], spool: IO[bytes]
) -> Iterator[ElementTree.Element]:
    """Each record, once written to `spool` declaring its own namespace, with nothing after it."""
    for record in records:
        record.tail = None
        # `tostring` writes a carriage return in text raw, which the step's parse reads back
        # as a line feed; escaped, a field holding `&#13;` reads as the file holds it.
        written = ElementTree.tostring(record, encoding="unicode").replace("\r", "&#13;")
        spool.write(written.encode())
        yield record


def set_records(
    stream: BinaryIO, charset: RecordCharset | None = None, *, skip: int = 0
) -> Iterator[ElementTree.Element | None]:
    """Each record of a set file as its `<record>` element, or None for one refused, after the
    first `skip`, which are framed or parsed and never converted.

    `charset` is `read`'s. `MarcError` for what `read` refuses of a whole file, raised where
    the reading reaches it; a load counts the file first, so it meets them before it writes.
    """
    if is_iso2709(stream):
        yield from _set_nodes(itertools.islice(iso2709.framed(stream), skip, None), charset)
    else:
        yield from itertools.islice(_cut_records(stream), skip, None)


def set_records_from(
    file: BinaryIO, iso: bool, charset: RecordCharset | None, *, offset: int, skip: int
) -> Iterator[ElementTree.Element | None]:
    """`set_records` of a file `mark_set_records` marked, from the record at `offset` and after
    the next `skip`: the set file for ISO 2709, the spool for MARCXML. Nothing before
    `offset` is read, which is what bounds a resumed step."""
    file.seek(offset)
    if iso:
        yield from _set_nodes(itertools.islice(_unchanged(iso2709.framed(file)), skip, None), charset)
        return
    parts = itertools.chain((_SPOOL_OPEN,), iter(lambda: file.read(_SET_PART), b""))
    yield from itertools.islice(_cut_parts(parts), skip, None)


def _set_nodes(
    records: Iterable[bytes | None], charset: RecordCharset | None
) -> Iterator[ElementTree.Element | None]:
    try:
        for converted in iso2709.each_converted(records, charset):
            yield _record_node(converted)
    except iso2709.Unavailable as error:
        raise MarcError("This server cannot read ISO 2709 files.") from error


def read_keyed(
    nodes: Sequence[ElementTree.Element | None], copies: CopyLookup | None = None
) -> list[KeyedRecord]:
    """One chunk of a set file's records, each with its key, at the same positions.

    **Every node answers**, a record with no title included, so a deletes file's record is
    withdrawn by its key whatever else it lacks. `copies` is `read`'s, asked once for the chunk.
    """
    present = [node for node in nodes if node is not None]
    asked = {question for node in present for question in Fields(node).copy_questions()} if copies else set()
    held = _held(copies, asked)
    keyed = []
    for node in nodes:
        if node is None:
            keyed.append(KeyedRecord(key=None, withdrawn=False, record=None, links=()))
            continue
        fields = Fields(node, held)
        keyed.append(
            KeyedRecord(
                key=(node.findtext(_CONTROL_NUMBER) or "").strip() or None,
                withdrawn=(node.findtext(_LEADER) or "")[5:6] == "d",
                record=_record(fields),
                links=tuple(fields.online_links()),
            )
        )
    return keyed


_CONTROL_NUMBER: Final = f"{{{NAMESPACE}}}controlfield[@tag='001']"
_LEADER: Final = f"{{{NAMESPACE}}}leader"


def is_iso2709(stream: BinaryIO) -> bool:
    """Whether a set file opens with an ISO 2709 record, the stream left at its start."""
    head = stream.read(_SET_HEAD)
    stream.seek(0)
    return iso2709.sniff(head)


def _set_entries(stream: BinaryIO) -> Iterator[object]:
    """Each record of a set file, raw: framed ISO 2709 bytes, or a parsed `<record>`."""
    if is_iso2709(stream):
        return iso2709.framed(stream)
    return _cut_records(stream)


def _cut_records(stream: BinaryIO) -> Iterator[ElementTree.Element]:
    """Each `<record>` of a MARCXML set file, parsed a part at a time and cut as it ends.

    `_parsed`'s refusals, each applied to the stream: a NUL byte or anything but markup in
    the first part, a doctype in any part or across two. A file holding no namespaced
    `<record>` is `MarcError`, as `read` answers it.
    """
    found = 0
    for record in _cut_parts(_checked_parts(stream)):
        found += 1
        yield record
    if not found:
        raise MarcError(f"That file holds no MARC records in the MARCXML namespace {NAMESPACE}.")


def _cut_parts(parts: Iterable[bytes]) -> Iterator[ElementTree.Element]:
    """Each `<record>` of a MARCXML document handed over a part at a time, cut as it ends.

    A spool read from a mark goes through here alone: it was written by `_standing_alone`,
    so `_checked_parts`' refusals hold of it already, and a mark at its end holds no record.
    """
    cutter = _RecordCutter()
    parser = ElementTree.XMLParser(target=cutter)  # noqa: S314  doctype refused in a file's parts by _checked_parts, a spool written by tostring holds none, parts bounded, depth bounded
    try:
        for _ in xml_parse.fed_parts(parser, parts):
            yield from cutter.taken()
    except (ElementTree.ParseError, ValueError, LookupError) as error:
        raise MarcError(f"That file is not XML this reader can take: {error}") from error


def _checked_parts(stream: BinaryIO) -> Iterator[bytes]:
    """A MARCXML set file in `_SET_PART` parts, each checked as `_parsed` checks a whole file."""
    first = stream.read(_SET_PART)
    if b"\x00" in first[:_SNIFF]:
        raise MarcError("That file is not text this reader can take. MARCXML is written in UTF-8.")
    if not first.removeprefix(_UTF8_BOM).lstrip().startswith(b"<"):
        raise MarcError("That file is neither MARCXML nor ISO 2709, the two MARC files this reader takes.")
    tail = b""
    part = first
    while part:
        if _DOCTYPE_BYTES in tail + part:
            raise MarcError("That file carries a document type declaration, which is refused.")
        tail = part[-len(_DOCTYPE_BYTES) :]
        yield part
        part = stream.read(_SET_PART)
