"""Tests for backend/marc.py: MARC21 records in and out.

**The seam is bytes.** The reader takes what an upload holds and the writer
produces what a download carries, so every test here works in those terms and
none of them needs a session. What does need one, the matching and the writing,
is `tests/test_importing.py` and `tests/routers/test_imports_marc.py`.

**The round trip is the strongest assertion available and it is not a
tautology.** The writer is this module's and the fields are read by
`marc_fields.py`, the same reader that takes a live DNB or K10plus answer
apart. So a record surviving the
trip is evidence that what this app exports is a record this app's catalogue
parser accepts, rather than one that merely validates against a schema. The
fields that cannot survive it are asserted too, with the reason, because an
undocumented loss is how an export comes to be trusted for something it does
not do.
"""

import ast
import dataclasses
import inspect
import io
import pathlib
import tracemalloc
import types
from dataclasses import dataclass
from typing import Final
from xml.etree import ElementTree

import pytest
from hypothesis import given
from hypothesis import strategies as st

import iso2709
import marc
import marc_fields
import xml_parse
from catalogue import Heading, Link
from enums import ClassificationScheme, HeadingKind, LinkRelationship, RecordCharset, RecordOrigin
from models import AUTHOR_LINE_MAX
from tests.corpus import application_modules
from tests.strategies import (
    FAR_PAST_ANY_DEPTH,
    PATCHES,
    WIDE,
    Node,
    answer_of,
    declared_encodings,
    depths,
    marc_records,
    patched,
    widths,
    witness,
    xml_of,
)
from tests.test_iso2709 import TitleConverter
from tests.test_iso2709 import record as iso_record

TREE_GUARDS = {
    "TestNoModuleReadsAnotherModulesPrivateNames": ("application_modules",),
}

#: The kinds a stored row can actually declare, driven from the enum.
#:
#: **`SUBJECT` is excluded because the column refuses the word**, which is
#: `models.ck_classifications_kind`: that state is the null, and the null is
#: what every arm not naming a kind already exercises. Derived rather than
#: listed, so a member added to `HeadingKind` arrives in the arm below in the
#: same edit instead of being exported as an ordinary subject with nothing red.
_DECLARABLE_KINDS = [kind for kind in HeadingKind if kind is not HeadingKind.SUBJECT]

#: The application's own directory.
#:
#: **Anchored on this test file, never on `marc.__file__`**, and that distinction
#: cost a red pipeline. `pyproject.toml` declares a `[project]`, so `uv sync`
#: builds the backend and installs it into the virtualenv; in CI `import marc`
#: then resolves to the **copy inside `site-packages`**, and this constant became
#: the venv's `site-packages` directory. The scan below walked it, found
#: `pydantic`, `click`, `pyparsing` and `sqlalchemy` reading each other's private
#: names, and reported them as violations of a rule about this application.
#: Locally the same line resolves to the source tree, so the suite was green and
#: only the pipeline could see it.
#:
#: A test file is never installed, so it is the one anchor that means the same
#: thing in both places. `test_the_anchor_is_the_source_tree` fails loudly if
#: this ever stops being true, because every assertion in this class is about
#: whatever tree it points at.
BACKEND = pathlib.Path(__file__).resolve().parent.parent

MARCXML = "http://www.loc.gov/MARC21/slim"


def a_book(**overrides):
    """A stand-in for a Book, carrying only what the writer reads.

    A plain object rather than a `Book`, and that is the seam being honest: the
    writer touches no session, no relationship loader and no column type, so a
    test that built a real row would be testing SQLAlchemy. `test_importing.py`
    drives real Books through the applier, which is where a real Book matters.
    """
    fields = {
        "id": 1,
        "isbn": None,
        "title": "A Title",
        "subtitle": None,
        "author": None,
        "publisher": None,
        "year": None,
        "description": None,
        "contents_note": None,
        "language": None,
        "page_count": None,
        "series_name": None,
        "series_index": None,
        "classifications": [],
        "online_links": [],
        "digital_references": [],
        "record_origin": None,
    } | overrides
    return types.SimpleNamespace(**fields)


def a_heading(scheme, number, label=None, kind=None):
    """A stand-in for a `Classification` row, carrying only what the writer reads.

    `kind` defaults to the null the column holds for a record that declared
    nothing, which is what every row written before `classifications.kind`
    existed carries. Spelled as a parameter rather than left off the object:
    the writer reads the attribute, so a stub without one would fail with an
    `AttributeError` that says nothing about the record.
    """
    return types.SimpleNamespace(scheme=scheme, number=number, label=label, kind=kind)


def round_trip(**overrides):
    """One Book written and read back, as the record the reader saw."""
    parsed = marc.read(marc.write([a_book(**overrides)]).encode("utf-8"))
    assert parsed.skipped == 0
    return parsed.records[0]


def a_record(*fields: str, leader: str = marc.LEADER) -> bytes:
    """A MARCXML collection holding one record built from raw field XML."""
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<collection xmlns="{MARCXML}"><record>'
        f"<leader>{leader}</leader>{''.join(fields)}"
        f"</record></collection>"
    ).encode()


def datafield(tag: str, *subfields: tuple[str, str], ind1: str = " ", ind2: str = " ") -> str:
    inner = "".join(f'<subfield code="{code}">{value}</subfield>' for code, value in subfields)
    return f'<datafield tag="{tag}" ind1="{ind1}" ind2="{ind2}">{inner}</datafield>'


@dataclass(frozen=True)
class MarcDocument:
    """An upload as a spec: what it holds, how it declares itself, what is wrong.

    Drawn by the property in `TestAnUploadIsReadOrRefusedByName` and rebuilt by
    `marc_document` in every named case it printed, so a counterexample reads
    as a structure rather than as bytes.
    """

    records: tuple[Node, ...]
    #: The encoding the XML declaration names, or None for no declaration.
    declaration: str | None
    #: The prolog item a document type declaration is placed after, or None.
    doctype_after: str | None
    #: Written as UTF-16, the encoding the NUL sniff refuses.
    utf16: bool
    #: How deep a chain of elements inside one extra record goes, 0 for none.
    nest_depth: int
    patches: tuple[tuple[int, int], ...]
    #: How many empty siblings the extra record carries, 0 for none.
    width: int = 0
    #: Which empty element those siblings are: `Node.sibling` says why two.
    sibling: str = "<x/>"


#: What may stand in a prolog before the root, each a place a doctype can follow.
#: **Varied, never only offset zero**: a refusal written as a prefix test would
#: pass at the start and miss the rest.
PROLOG: Final = {"comment": "<!-- a -->", "pi": "<?x y?>", "space": "\n  "}


def marc_document(document: MarcDocument) -> bytes:
    """The bytes of an upload the spec describes."""
    records = list(document.records)
    if document.nest_depth or document.width:
        records.append(
            Node(
                "record",
                nest=document.nest_depth,
                width=document.width,
                sibling=document.sibling,
            )
        )
    body = f'<collection xmlns="{MARCXML}">' + "".join(xml_of(record) for record in records) + "</collection>"
    prolog = ""
    if document.declaration is not None:
        prolog = f'<?xml version="1.0" encoding="{document.declaration}"?>'
    misc = "".join(PROLOG.values())
    if document.doctype_after is not None:
        cut = misc.index(PROLOG[document.doctype_after]) + len(PROLOG[document.doctype_after])
        misc = misc[:cut] + "<!DOCTYPE collection>" + misc[cut:]
    text = prolog + misc + body
    return patched(text.encode("utf-16" if document.utf16 else "utf-8"), document.patches)


class TestEveryFieldMapsBothWays:
    """One test per field the ticket names, each asserting the value survives.

    Written one at a time rather than as a single fat record, because a fat
    record that comes back wrong says only "something is wrong": these say
    which subfield.
    """

    def test_the_isbn_survives(self):
        assert round_trip(isbn="9783446249974").isbn == "9783446249974"

    def test_the_title_survives(self):
        assert round_trip(title="Stoner").title == "Stoner"

    def test_the_subtitle_survives(self):
        record = round_trip(title="Stoner", subtitle="A novel")
        assert (record.title, record.subtitle) == ("Stoner", "A novel")

    def test_one_author_survives(self):
        assert round_trip(author="John Williams").author == "John Williams"

    def test_several_authors_survive_in_order(self):
        assert round_trip(author="Terry Pratchett, Neil Gaiman").author == ("Terry Pratchett, Neil Gaiman")

    def test_the_publisher_survives(self):
        assert round_trip(publisher="Hanser").publisher == "Hanser"

    def test_the_year_survives(self):
        assert round_trip(year=2005).year == 2005

    def test_the_page_count_survives(self):
        assert round_trip(page_count=352).page_count == 352

    def test_the_contents_note_survives(self):
        note = "Stoner ; Butcher's Crossing"
        assert round_trip(contents_note=note).contents_note == note

    def test_the_description_survives(self):
        assert round_trip(description="A summary.").description == "A summary."

    def test_the_language_survives(self):
        assert round_trip(language="de").language == "de"

    def test_a_series_survives_as_the_part_and_its_collective_title(self):
        record = round_trip(title="The Philosopher's Stone", series_name="Harry Potter", series_index=1.0)
        assert (record.title, record.series_name, record.series_index) == (
            "The Philosopher's Stone",
            "Harry Potter",
            1.0,
        )

    def test_a_dewey_number_survives(self):
        record = round_trip(classifications=[a_heading(ClassificationScheme.DDC, "830")])
        assert record.headings == (Heading(ClassificationScheme.DDC, "830", None),)

    def test_a_library_of_congress_call_number_survives(self):
        record = round_trip(classifications=[a_heading(ClassificationScheme.LCC, "PT2663.A67 S8 2005")])
        assert record.headings == (Heading(ClassificationScheme.LCC, "PT2663.A67 S8 2005", None),)

    def test_a_gnd_heading_survives_with_its_caption(self):
        record = round_trip(classifications=[a_heading(ClassificationScheme.GND, "4203576-4", "Schatz")])
        assert record.headings == (Heading(ClassificationScheme.GND, "4203576-4", "Schatz"),)

    def test_a_subject_heading_survives(self):
        record = round_trip(classifications=[a_heading(ClassificationScheme.LCSH, "Treasure troves")])
        assert record.headings == (Heading(ClassificationScheme.LCSH, "Treasure troves", None),)

    #: What each declared kind writes: `(kind, tag, $2)`.
    #:
    #: **Spelled out rather than read off `marc._HEADING_KIND_FIELD`**, which
    #: would make this assert that the table equals itself. The case is part of
    #: the expectation and not incidental: `Subfields.subject_vocabulary` lower
    #: cases what it reads, so a writer shouting `GND-CARRIER` round trips
    #: perfectly through this application and hands every other one a code that
    #: is not on MARC's list.
    WRITTEN_AS = [
        (HeadingKind.CONTENT, "655", "gnd-content"),
        (HeadingKind.CARRIER, "655", "gnd-carrier"),
    ]

    #: What a row whose record declared nothing writes: `(scheme, number,
    #: label, $2)`.
    #:
    #: **The ordinary path carries the same case hazard as `WRITTEN_AS` above,
    #: and for longer.** A shouted `GND` or `LCSH` round trips through this
    #: application intact, because `Subfields.subject_vocabulary` lower cases
    #: what it reads, and hands every other one a code that is not on MARC's
    #: published list. So the codes are spelled here too rather than read off
    #: `marc._SUBJECT_SOURCE`.
    #:
    #: LCSH keeps the heading string in `number` and carries no label, which is
    #: `ClassificationScheme` saying that the authorised string is the only
    #: identifier that vocabulary supplies.
    DECLARED_NOTHING = [
        (ClassificationScheme.GND, "4203576-4", "Schatz", "gnd"),
        (ClassificationScheme.LCSH, "Treasure troves", None, "lcsh"),
    ]

    @pytest.mark.parametrize(("scheme", "number", "label", "code"), DECLARED_NOTHING)
    def test_a_row_declaring_no_kind_is_written_as_an_ordinary_subject(self, scheme, number, label, code):
        """`650`, its two indicators, and the vocabulary's plain code.

        **The indicators are observed by this arm and by the one below, and by
        nothing else in this file.** The reader ignores `ind1` and `ind2`
        entirely, so every round trip arm on this path is blind to both. `ind2`
        `7` is what tells a receiving catalogue that `$2` names the source of the
        heading; without it the code beside it means nothing, and no round trip
        can notice. The tag is a variable in the writer now, so this is also
        what stops the ordinary path being given a field call of its own and
        quietly losing them.
        """
        written = marc.write([a_book(classifications=[a_heading(scheme, number, label)])])
        assert '<datafield tag="650" ind1=" " ind2="7">' in written
        assert 'tag="655"' not in written
        assert f">{code}<" in written

    @pytest.mark.parametrize(("kind", "tag", "code"), WRITTEN_AS)
    def test_a_declared_kind_is_written_as_its_own_field_and_code(self, kind, tag, code):
        """The field and the `$2` together, asserted against the bytes.

        The round trip alone is satisfied by anything this application's own
        reader happens to accept, and the reader accepts a `650` carrying
        `$2 gnd-carrier` perfectly well. What a receiving catalogue does with the
        two spellings is not the same: `650` is what the book is **about**, so a
        disc written there is filed beside a place and a period. The same record
        goes out over SRU to somebody who sent no session, which is why this is
        asserted on what leaves rather than on what comes back.
        """
        written = marc.write(
            [a_book(classifications=[a_heading(ClassificationScheme.GND, "4139307-7", "CD-ROM", kind)])]
        )
        assert f'<datafield tag="{tag}" ind1=" " ind2="7">' in written
        assert 'tag="650"' not in written
        assert f">{code}<" in written

    @pytest.mark.parametrize("kind", _DECLARABLE_KINDS)
    def test_every_kind_a_row_can_declare_survives(self, kind):
        """One GND number, one caption, each kind the column can hold.

        The number and the caption are the same in every case on purpose: the
        kind is the only thing varying, so a failure names the kind rather than
        the row.
        """
        record = round_trip(
            classifications=[a_heading(ClassificationScheme.GND, "4139307-7", "CD-ROM", kind)]
        )
        assert record.headings == (Heading(ClassificationScheme.GND, "4139307-7", "CD-ROM", kind),)

    def test_there_are_kinds_for_the_arm_above_to_drive(self):
        """A `parametrize` over an empty population collects nothing and reports
        green, which is exactly what `_DECLARABLE_KINDS` deriving to nothing
        would look like from the outside."""
        assert len(_DECLARABLE_KINDS) >= 2

    def test_a_whole_record_survives_every_field_at_once(self):
        """The fat record too, because a field that only works alone is not a
        field that works: a writer emitting two `245` fields, or a reader taking
        the second `264`, passes every test above."""
        record = round_trip(
            isbn="9783446249974",
            title="Reisen im Licht der Sterne",
            subtitle="Eine Reise",
            author="Alex Capus",
            publisher="Hanser",
            year=2005,
            description="A summary.",
            language="de",
            page_count=352,
            classifications=[
                a_heading(ClassificationScheme.DDC, "830"),
                a_heading(ClassificationScheme.GND, "4203576-4", "Schatz"),
            ],
        )
        assert (
            record.isbn,
            record.title,
            record.subtitle,
            record.author,
            record.publisher,
            record.year,
            record.description,
            record.language,
            record.page_count,
        ) == (
            "9783446249974",
            "Reisen im Licht der Sterne",
            "Eine Reise",
            "Alex Capus",
            "Hanser",
            2005,
            "A summary.",
            "de",
            352,
        )
        assert len(record.headings) == 2


def a_link(url, label=None, relation=None):
    """A stand-in for an `OnlineLink` row, carrying what the writer reads."""
    return types.SimpleNamespace(url=url, label=label, relation=relation)


class TestOnlineLinksMapBothWays:
    """MARC 856: read into links, written back from them and from nothing else."""

    def test_an_856_is_read_with_its_text_and_relation(self):
        parsed = marc.read(
            a_record(
                datafield("245", ("a", "Stoner")),
                datafield(
                    "856",
                    ("u", "https://d-nb.info/1234/04"),
                    ("3", "Inhaltsverzeichnis"),
                    ind1="4",
                    ind2="2",
                ),
                datafield("856", ("u", "http://example.org/a"), ("u", "http://example.org/b")),
            )
        )

        assert parsed.links == (
            (
                Link("https://d-nb.info/1234/04", "Inhaltsverzeichnis", LinkRelationship.RELATED),
                Link("http://example.org/a"),
                Link("http://example.org/b"),
            ),
        )

    def test_link_text_is_y_before_3_before_z(self):
        parsed = marc.read(
            a_record(
                datafield("245", ("a", "Stoner")),
                datafield("856", ("z", "note"), ("3", "part"), ("y", "text"), ("u", "https://a.example/")),
                datafield("856", ("z", "note"), ("3", "part"), ("u", "https://b.example/")),
                datafield("856", ("z", "note"), ("u", "https://c.example/")),
            )
        )

        assert [link.label for link in parsed.links[0]] == ["text", "part", "note"]

    def test_a_url_repeated_across_856_fields_is_one_link(self):
        parsed = marc.read(
            a_record(
                datafield("245", ("a", "Stoner")),
                datafield("856", ("u", "https://a.example/"), ("y", "first")),
                datafield("856", ("u", "https://a.example/"), ("y", "second")),
            )
        )

        assert parsed.links == ((Link("https://a.example/", "first"),),)

    @pytest.mark.parametrize(
        "url",
        [
            "javascript:alert(1)",
            "data:text/html,<b>x</b>",
            "ftp://example.org/file",
            "//example.org/x",
            "https://user:pw@example.org/",
            "https://example.org/" + "a" * 2048,
            # Within the cap as stored and past it as written: `&` escapes to five.
            "https://example.org/?" + "&" * 500,
        ],
    )
    def test_a_url_this_app_will_not_render_is_dropped(self, url):
        escaped = url.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        parsed = marc.read(a_record(datafield("245", ("a", "Stoner")), datafield("856", ("u", escaped))))

        assert parsed.records[0].title == "Stoner"
        assert parsed.links == ((),)

    def test_links_survive_the_round_trip(self):
        book = a_book(
            online_links=[
                a_link("https://a.example/x", "Volltext", LinkRelationship.RESOURCE),
                a_link("https://b.example/y"),
            ]
        )

        parsed = marc.read(marc.write([book]).encode("utf-8"))

        assert parsed.links == (
            (
                Link("https://a.example/x", "Volltext", LinkRelationship.RESOURCE),
                Link("https://b.example/y"),
            ),
        )

    def test_a_stored_url_the_export_would_not_render_is_not_written(self):
        """A restored row reaches the writer past the import's check."""
        book = a_book(online_links=[a_link("javascript:alert(1)"), a_link("https://b.example/y")])

        parsed = marc.read(marc.write([book]).encode("utf-8"))

        assert parsed.links == ((Link("https://b.example/y"),),)
        assert "javascript" not in marc.write([book])

    def test_a_file_reference_is_never_written(self):
        """The owner's ruling: a member's own file path would publish their disk
        layout in a file that leaves the app."""
        reference = types.SimpleNamespace(root_label="Books", relative_path="secret/Stoner.epub")
        written = marc.write([a_book(digital_references=[reference])])

        assert "A Title" in written
        assert "856" not in written
        assert "secret" not in written


class TestWhatTheRoundTripCannotCarry:
    """The losses, asserted rather than left to be discovered.

    Each of these is a property of the format or of a stored column, not a
    defect this writer can fix, and each one is written down so that somebody
    trusting the export for it finds this file instead of finding out later.
    """

    def test_a_fractional_series_index_comes_back_whole(self):
        """`245 $n` is free text and carries `Bd. 3` and `[1]` in real records,
        so the reader takes the first digit run."""
        assert round_trip(title="A", series_name="S", series_index=2.5).series_index == 2.0

    def test_a_gnd_heading_with_no_caption_is_written_and_read_by_nobody(self):
        """A heading with no heading: the field goes out, every reader skips it.

        **Named for what happens rather than for what was claimed.** This arm
        was called `..._is_not_written_at_all` and asserted only the parse, so
        it was green on a field that is written and dropped, and its name
        carried a prohibition the writer does not have. `_datafield` refuses
        only when every subfield is empty.

        So the bytes are pinned here and the parse below it: a round trip cannot
        distinguish a field nobody reads from a field nobody wrote, which is
        exactly the gap the old name papered over. Putting the identifier in
        `$a` instead would print a number where a catalogue prints a phrase.
        """
        written = marc.write([a_book(classifications=[a_heading(ClassificationScheme.GND, "4203576-4")])])
        # **The whole field, not a substring.** `code="a"` appears in the `245`
        # of every record, so asserting its absence across the document is a
        # test of the title rather than of this heading: it failed on the first
        # run for exactly that reason. An exact field pins the tag, both
        # indicators, both subfields and the absence of `$a` at once.
        assert datafield("650", ("0", "(DE-588)4203576-4"), ("2", "gnd"), ind2="7") in written
        assert round_trip(classifications=[a_heading(ClassificationScheme.GND, "4203576-4")]).headings == ()

    def test_a_kind_on_a_vocabulary_that_cannot_spell_one_is_dropped(self):
        """There is no `lcsh-carrier`, and inventing one would be worse.

        `$2` carries a code from MARC's own published source list, and the GND
        issued `gnd-content` and `gnd-carrier` where the Library of Congress
        issued no counterpart for LCSH. So a kind on an LCSH row has nowhere to
        go: writing the heading in `655` with a plain `$2 lcsh` would say
        genre or form without saying which, and `marc._extra_headings` reads
        LCSH out of `650` alone, so the whole heading would be lost rather than
        just the kind. The heading is kept and the kind is not.

        **Reachable rather than hypothetical**, and by one route only:
        `ck_classifications_kind` and `schemas.classification.ClassificationIn`
        both permit the pair, so a client can post it. Nothing in this app
        produces one, because a kind is read from a `$2` and every code that
        carries one is the GND's.
        """
        record = round_trip(
            classifications=[
                a_heading(
                    ClassificationScheme.LCSH,
                    "CD-ROM",
                    kind=HeadingKind.CARRIER,
                )
            ]
        )
        assert record.headings == (Heading(ClassificationScheme.LCSH, "CD-ROM", None, None),)

    def test_a_name_typed_in_catalogue_order_becomes_two_people_in_the_record(self):
        """The cost of `author` being one free text column, and it is a cost to
        the receiving library rather than to this one.

        `Williams, John` is one person typed in catalogue order or two people
        called Williams and John, and nothing in the column says which. The
        writer splits it, so the exported record credits two authors. **The
        round trip cannot see this**, because splitting and rejoining is
        symmetric: the value comes back byte for byte. Only the shape of the
        record shows it, which is why this is asserted against the XML.
        """
        written = marc.write([a_book(author="Williams, John")])
        assert written.count('tag="100"') == 1
        assert written.count('tag="700"') == 1
        assert round_trip(author="Williams, John").author == "Williams, John"

    def test_a_title_carrying_isbd_punctuation_gains_a_subtitle_it_never_had(self):
        """**The one entry here that is a rewrite rather than a loss**, and the
        worst of them.

        `marc_fields.Fields.title_statement` falls back to
        `bibliographic.split_title_statement` whenever
        `245` carries no `$b`, because a record that did not subfield itself
        puts the whole statement in `$a`. A record this app wrote always did
        subfield itself, and there is no way to say so: an empty `$b` is
        stripped to nothing on the way back in.

        The trigger is the ISBD spelling with spaces on both sides, which is
        exactly how a cataloguer writes it. `Dune: Book One` survives.
        """
        record = round_trip(title="Stoner : a novel")
        assert (record.title, record.subtitle) == ("Stoner", "a novel")
        assert round_trip(title="Dune: Book One").title == "Dune: Book One"

    def test_a_title_ending_in_isbd_punctuation_loses_it(self):
        """`bibliographic.strip_isbd_punctuation` drops a trailing `/:;,=` because a
        catalogue ends a subfield with the separator for the next one."""
        assert round_trip(title="Trilogy;").title == "Trilogy"
        assert round_trip(title="Why:").title == "Why"

    def test_a_title_with_a_spaced_elided_article_is_closed_up(self):
        """`marc_fields` closes the gap. MARC puts a space after an elided
        article so sorting can skip it, and it is a filing device rather than
        how the title is printed. A repair rather than a loss, and here because
        the value does change."""
        assert round_trip(title="L' etranger").title == "L'etranger"

    def test_a_series_index_with_no_series_name_is_dropped(self):
        """`245 $n` is the part designation of a collective title, so there is
        nowhere to write a volume number for a book that names no series.
        `schemas/book.py` permits the combination, which is why this is
        reachable rather than hypothetical."""
        assert round_trip(title="A", series_index=3.0).series_index is None

    def test_a_carriage_return_comes_back_as_a_newline(self):
        """XML 1.0 normalises `\\r` to `\\n` on parse and `ElementTree` does not
        write it as `&#13;`, so the character cannot survive. It is legal to
        carry and impossible to round trip, which is the format's rule rather
        than this writer's."""
        assert round_trip(description="One.\rTwo.").description == "One. Two."

    def test_a_description_written_over_several_lines_comes_back_on_one(self):
        """`marc_fields` collapses whitespace, because MARC pads its
        subfields. The words survive and the layout does not."""
        assert round_trip(description="One.\n\nTwo.").description == "One. Two."


class TestTheWriter:
    def test_the_leader_is_twenty_four_characters(self):
        """A leader of any other length is not a leader, and the positions
        after 04 all shift."""
        assert len(marc.LEADER) == 24

    def test_the_leader_says_the_record_is_abbreviated_rather_than_full(self):
        """Position 17. A record this app writes has no `008` and no notes, and
        coding it full level would tell the receiving cataloguer they need not
        check it."""
        assert marc.LEADER[17] == "3"

    def test_a_book_with_no_publisher_writes_no_publication_field(self):
        """An empty `264` is a publisher whose name is the empty string, to a
        system that stores what it is given."""
        assert 'tag="264"' not in marc.write([a_book()])

    def test_control_characters_are_dropped_so_the_file_stays_parseable(self):
        """One `\\x0c` in a member typed description would otherwise produce a
        download that no XML parser will read, this app's own included, and
        nothing upstream refuses them."""
        written = marc.write([a_book(description="Before\x0cafter")])
        assert "\x0c" not in written
        assert marc.read(written.encode("utf-8")).records[0].description == "Beforeafter"

    def test_german_is_written_as_the_bibliographic_code_marc_uses(self):
        """ISO 639-2 has `ger` and `deu` for German and MARC takes the
        bibliographic one. Both read back as `de`, so the round trip cannot see
        this and a receiving system can."""
        assert '<subfield code="a">ger</subfield>' in marc.write([a_book(language="de")])

    def test_an_added_author_is_marked_as_one_or_the_reader_drops_it(self):
        """`700` without `$4` is a translator or an editor as far as
        `marc_fields.Fields` is concerned, so every author after the first would
        vanish with nothing failing."""
        assert '<subfield code="4">aut</subfield>' in marc.write([a_book(author="One Writer, Two Writer")])


def an_instance_record(*holdings: marc.Holding, control_number: int = 7) -> str:
    """One `InstanceRecord` over `a_book()`, written as a collection."""
    return "".join(marc.stream([[marc.InstanceRecord(a_book(), control_number, holdings)]]))


class TestTheHoldings:
    """An exported record's items, after the description, as MARC 21 embeds them."""

    def test_the_control_number_is_the_records_own_and_not_the_books(self):
        written = an_instance_record(control_number=42)
        assert '<controlfield tag="001">42</controlfield>' in written

    def test_every_item_is_an_876_with_its_id_and_its_label(self):
        written = an_instance_record(
            marc.Holding(3, piece_designation="200047116"), marc.Holding(9, piece_designation=None)
        )
        assert (
            '<datafield tag="876" ind1=" " ind2=" "><subfield code="a">3</subfield>'
            '<subfield code="p">200047116</subfield></datafield>'
        ) in written
        assert '<datafield tag="876" ind1=" " ind2=" "><subfield code="a">9</subfield></datafield>' in written

    def test_an_existing_number_is_the_876_nonpublic_note(self):
        written = an_instance_record(marc.Holding(3, piece_designation="200047116", nonpublic_note="K-12"))
        assert (
            '<subfield code="a">3</subfield><subfield code="p">200047116</subfield>'
            '<subfield code="x">K-12</subfield></datafield>'
        ) in written

    def test_a_location_is_an_852_linked_to_its_item(self):
        """Only the item with a location carries `$8`: a link with no `852` to
        point at is an orphan to a system that follows it."""
        written = an_instance_record(marc.Holding(3), marc.Holding(9, shelving_location="Hall"))
        assert written.count('tag="852"') == 1
        assert (
            '<datafield tag="852" ind1=" " ind2=" "><subfield code="8">2</subfield>'
            '<subfield code="c">Hall</subfield></datafield>'
        ) in written
        assert written.count('<subfield code="8">') == 2
        assert '<subfield code="8">2.1</subfield><subfield code="a">9</subfield>' in written

    def test_a_record_with_holdings_reads_back_as_its_description(self):
        """The holdings are read beside the record and never into it, so the
        description is the same with or without them."""
        bare = marc.read(an_instance_record().encode())
        held = marc.read(an_instance_record(marc.Holding(3, "Hall", "200047116")).encode())
        assert held.records == bare.records
        assert held.skipped == 0

    def test_every_item_written_reads_back_with_its_location_and_numbers(self):
        """The id is the writing system's and is not read: the copy gets its own."""
        held = marc.read(
            an_instance_record(marc.Holding(3, "Hall", "200047116", "K-12"), marc.Holding(9)).encode()
        )
        assert held.holdings == ((marc.Holding(None, "Hall", "200047116", "K-12"), marc.Holding(None)),)

    def test_an_852_no_876_links_to_is_an_item_of_its_own(self):
        parsed = marc.read(
            a_record(
                datafield("245", ("a", "Stoner")),
                datafield("852", ("8", "1"), ("c", "Hall")),
                datafield("876", ("8", "1.1"), ("p", "A1")),
                datafield("852", ("c", "Attic"), ("p", "A2")),
            )
        )
        assert parsed.holdings == ((marc.Holding(None, "Hall", "A1"), marc.Holding(None, "Attic", "A2")),)

    def test_another_librarys_852_with_no_barcode_and_no_location_is_no_item(self):
        """A copy cataloguing file carries its source's `852 $a $b $h`: an
        unlinked `852` is an item only with a `$p` or a `$c`."""
        parsed = marc.read(
            a_record(
                datafield("245", ("a", "Stoner")),
                datafield("852", ("a", "DE-101"), ("b", "Lesesaal"), ("h", "2013 A 1234")),
                datafield("852", ("c", "Attic")),
                datafield("852", ("p", "A2")),
            )
        )
        assert parsed.holdings == ((marc.Holding(None, "Attic"), marc.Holding(None, piece_designation="A2")),)

    def test_the_sru_record_takes_no_holdings_at_all(self):
        """`record_element` is the public door, so no caller can hand it items."""
        assert list(inspect.signature(marc.record_element).parameters) == ["book"]


class TestTheCataloguingSource:
    """`040 $a` names the agency that made the record, and only one that can be cited."""

    @pytest.mark.parametrize(
        ("origin", "code"),
        [
            (RecordOrigin.DNB, "DE-101"),
            (RecordOrigin.OENB, "As"),
            (RecordOrigin.NLG, "GRAtEVE"),
            (RecordOrigin.NKP, "CZ-PrNK"),
            (RecordOrigin.BNF, "FrPBN"),
            (RecordOrigin.LOC, "DLC"),
            (RecordOrigin.BNE, "SpMaBN"),
            (RecordOrigin.BNA, "AR-BaBN"),
            (RecordOrigin.BNU, "UY-MoBN"),
            (RecordOrigin.BN_PL, "PlWaBN"),
        ],
    )
    def test_a_national_librarys_record_names_it_by_its_code(self, origin, code):
        """Written out rather than read off the table, so a typo in it is red."""
        written = marc.write([a_book(record_origin=origin)])

        assert f'<datafield tag="040" ind1=" " ind2=" "><subfield code="a">{code}</subfield>' in written

    @pytest.mark.parametrize(
        "origin",
        [
            RecordOrigin.OPEN_LIBRARY,
            RecordOrigin.K10PLUS,
            RecordOrigin.LIBRIS,
            RecordOrigin.KB_DK,
            RecordOrigin.BIBSYS,
            RecordOrigin.MELINDA,
            RecordOrigin.MANUAL,
            None,
        ],
    )
    def test_an_origin_no_citable_agency_created_writes_no_040(self, origin):
        """An aggregator did not create the record it serves, and this library has no code."""
        assert 'tag="040"' not in marc.write([a_book(record_origin=origin)])


class TestTheReaderRefusesAWholeFile:
    """`MarcError` is the file being the wrong thing, which is not the same
    answer as a record this reader skipped."""

    def test_a_doctype_is_refused_because_it_unbounds_the_cost(self):
        """`xml.etree` expands internal entities, so the upload cap stops
        bounding the work. `metadata._parsed` has the measurement."""
        bomb = (
            b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY a "aaaaaaaaaa">'
            b'<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]>'
            b'<collection xmlns="http://www.loc.gov/MARC21/slim"><record>'
            b"<leader>&b;</leader></record></collection>"
        )
        with pytest.raises(marc.MarcError, match="document type"):
            marc.read(bomb)

    def test_a_utf16_file_is_refused_rather_than_scanned_blind(self):
        """The doctype check is a byte scan, so it is exact for the ASCII
        compatible encodings and blind to the rest. Refusing the rest is what
        makes the scan a guarantee."""
        with pytest.raises(marc.MarcError, match="UTF-8"):
            marc.read(a_record().decode("utf-8").encode("utf-16"))

    def test_a_utf16_doctype_cannot_slip_past_the_byte_scan(self):
        """The evasion the refusal above exists for, spelled out.

        **This test was written twice, and the first version pinned nothing.**
        It used an empty `<collection/>` and a bare `pytest.raises(MarcError)`,
        so with the NUL check deleted the file parsed, found no record, and
        raised `"That file holds no MARC records."`: green either way. Both
        critic seats found that independently, and `docs/security.md` was citing
        it as the evidence.

        Two things fix it and neither is enough alone. The fixture **references**
        the entity from a real `245 $a`, so a parse that gets this far expands
        it; and `match=` names the refusal, so falling through to any other
        `MarcError` fails. Measured on a mutant with the NUL check removed: 10
        source characters became a 1,000,000 character title.
        """
        bomb = (
            '<?xml version="1.0"?>'
            "<!DOCTYPE lolz ["
            '<!ENTITY a "aaaaaaaaaa">'
            '<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">'
            '<!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">'
            '<!ENTITY d "&c;&c;&c;&c;&c;&c;&c;&c;&c;&c;">'
            '<!ENTITY e "&d;&d;&d;&d;&d;&d;&d;&d;&d;&d;">'
            '<!ENTITY f "&e;&e;&e;&e;&e;&e;&e;&e;&e;&e;">'
            "]>"
            f'<collection xmlns="{MARCXML}"><record>'
            '<datafield tag="245" ind1="1" ind2="0">'
            '<subfield code="a">&f;</subfield>'
            "</datafield></record></collection>"
        ).encode("utf-16")
        # The byte scan cannot see it, which is the whole point of the encoding
        # refusal that runs first.
        assert b"<!DOCTYPE" not in bomb
        with pytest.raises(marc.MarcError, match="UTF-8"):
            marc.read(bomb)

    def test_a_declared_multi_byte_encoding_is_refused_rather_than_a_500(self):
        """`ElementTree.fromstring` raises `ValueError`, not `ParseError`, for
        an XML declaration naming a multi-byte codec, and a `ValueError` walks
        past a handler that catches only the other one. Measured through the
        route before this arm existed: a 92 byte body was a 500 with a
        traceback."""
        body = (
            f'<?xml version="1.0" encoding="EUC-JP"?><collection xmlns="{MARCXML}"><record/></collection>'
        ).encode("ascii")
        with pytest.raises(marc.MarcError, match="multi-byte"):
            marc.read(body)

    def test_a_declared_encoding_python_does_not_know_is_refused_rather_than_a_500(self):
        """`LookupError`, which is neither of the two classes the arm above
        catches, so it was a 500 through the route. The literal the property in
        `TestAnUploadIsReadOrRefusedByName` printed against the tree before the
        fix."""
        document = MarcDocument(
            records=(),
            declaration="A",
            doctype_after=None,
            utf16=False,
            nest_depth=0,
            patches=(),
        )
        with pytest.raises(marc.MarcError, match="unknown encoding: A"):
            marc.read(marc_document(document))

    def test_a_nest_far_past_any_real_document_is_refused_inside_its_bound(self):
        """Was read, at 39.7 times its own bytes by `tracemalloc`, because an
        element costs memory and no character: no answer it gave showed it. The
        literal the property in `TestAnUploadIsReadOrRefusedByName` printed
        against the tree before the depth bound."""
        document = MarcDocument(
            records=(),
            declaration=None,
            doctype_after=None,
            utf16=False,
            nest_depth=FAR_PAST_ANY_DEPTH,
            patches=(),
        )
        data = marc_document(document)
        got = answer_of(marc.read, data, answers=marc.ParsedMarc, refuses=marc.MarcError)
        assert got.refusal is not None
        assert "nested more than" in str(got.refusal)
        assert got.peak <= marc.ALLOCATION_FACTOR * len(data) + xml_parse.ALLOCATION_FLOOR

    def test_a_record_at_the_depth_bound_is_read_and_one_deeper_is_refused(self):
        """The positive control for `xml_parse.MAX_DEPTH` at this door, at the
        bound and one past it. The collection and the record are two levels of
        it, so the nest inside the record may be two fewer."""
        at_the_bound = MarcDocument(
            records=(),
            declaration=None,
            doctype_after=None,
            utf16=False,
            nest_depth=xml_parse.MAX_DEPTH - 2,
            patches=(),
        )
        parsed = marc.read(marc_document(at_the_bound))
        assert (parsed.records, parsed.skipped) == ((), 1)
        one_deeper = dataclasses.replace(at_the_bound, nest_depth=xml_parse.MAX_DEPTH - 1)
        with pytest.raises(marc.MarcError, match="nested more than"):
            marc.read(marc_document(one_deeper))

    def test_a_namespace_at_the_bound_is_read_and_one_byte_longer_is_refused(self):
        """The positive control for `xml_parse.MAX_NAMESPACE` at this door,
        declared on the collection beside MARCXML's own."""

        def declaring(length: int) -> bytes:
            written = marc.write([a_book()]).encode()
            assert written.count(b"<collection ") == 1
            return written.replace(b"<collection ", b'<collection xmlns:x="' + b"u" * length + b'" ')

        parsed = marc.read(declaring(xml_parse.MAX_NAMESPACE))
        assert (len(parsed.records), parsed.skipped) == (1, 0)
        with pytest.raises(marc.MarcError, match="namespace is longer"):
            marc.read(declaring(xml_parse.MAX_NAMESPACE + 1))

    @staticmethod
    def _beside_a_record(declaration: bytes, extra: bytes) -> bytes:
        """A written record, its collection declaring `declaration` and holding `extra`."""
        written = marc.write([a_book()]).encode()
        assert written.count(b"<collection ") == written.count(b"</collection>") == 1
        return written.replace(b"<collection ", b"<collection " + declaration + b" ").replace(
            b"</collection>", extra + b"</collection>"
        )

    def test_an_upload_of_many_distinct_names_is_refused_inside_its_bound(self):
        """**Any member can send this**, and it is the costliest name there is:
        each one new, under the longest namespace `xml_parse.MAX_NAMESPACE`
        admits. Read whole it costs more than this door's factor allows, as
        `xml_parse.MAX_NAMES` records; refused at the name past the bound."""
        data = self._beside_a_record(
            b'xmlns:x="' + b"u" * xml_parse.MAX_NAMESPACE + b'"',
            b"".join(b"<x:n%d/>" % i for i in range(100_000)),
        )
        got = answer_of(marc.read, data, answers=marc.ParsedMarc, refuses=marc.MarcError)
        assert "distinct element and attribute" in str(got.refusal)
        assert got.peak <= marc.ALLOCATION_FACTOR * len(data) + xml_parse.ALLOCATION_FLOOR

    def test_an_upload_with_one_crowded_tag_is_refused_inside_its_bound(self):
        """The same names as attributes of one tag, which expat expands before
        any handler sees the tag: refused by `xml_parse.MAX_ATTRIBUTES` before
        the parse."""
        data = self._beside_a_record(
            b'xmlns:x="' + b"u" * xml_parse.MAX_NAMESPACE + b'"',
            b"<x:e" + b"".join(b' x:n%d=""' % i for i in range(100_000)) + b"/>",
        )
        got = answer_of(marc.read, data, answers=marc.ParsedMarc, refuses=marc.MarcError)
        assert "tag carries more than" in str(got.refusal)
        assert got.peak <= marc.ALLOCATION_FACTOR * len(data) + xml_parse.ALLOCATION_FLOOR

    def test_an_upload_of_one_short_element_repeated_is_refused_inside_its_bound(self):
        """**Any member can send this**: the shortest element carrying an
        attribute, which read whole cost 36.5 times its size, over this door's
        factor. Refused by `xml_parse.BYTES_PER_ATTRIBUTED`."""
        data = self._beside_a_record(b'xmlns:x="u"', b'<e a=""/>' * 100_000)
        got = answer_of(marc.read, data, answers=marc.ParsedMarc, refuses=marc.MarcError)
        assert "carries an attribute" in str(got.refusal)
        assert got.peak <= marc.ALLOCATION_FACTOR * len(data) + xml_parse.ALLOCATION_FLOOR

    def test_the_costliest_shape_found_at_the_bound_is_read_inside_its_bound(self):
        """**The shape `marc.ALLOCATION_FACTOR` is measured on**: an element
        carrying an attribute at the density bound, its value and the tails
        one character outside Latin 1, which costs a string of its own."""
        shape = '<e a="Ā"/>Āb<x/>Ā'.encode()
        assert len(shape) == xml_parse.BYTES_PER_ATTRIBUTED
        data = self._beside_a_record(b'xmlns:x="u"', shape * 50_000)
        got = answer_of(marc.read, data, answers=marc.ParsedMarc, refuses=marc.MarcError)
        assert got.value is not None
        assert got.peak <= marc.ALLOCATION_FACTOR * len(data) + xml_parse.ALLOCATION_FLOOR

    def test_marcxml_of_nothing_but_its_shortest_attributed_element_is_read(self):
        """**`xml_parse.BYTES_PER_ATTRIBUTED` is this grammar's own floor**: an
        empty subfield, 20 bytes, is the shortest element carrying an attribute
        the slim schema allows, so no MARCXML is denser, whatever wrote it.
        Reds when the bound is tightened past it."""
        data = (
            f'<collection xmlns="{marc_fields.NAMESPACE}"><record>'
            '<datafield tag="245" ind1="0" ind2="0"><subfield code="a">T</subfield>'
            + '<subfield code="a"/>' * 10_000
            + "</datafield></record></collection>"
        ).encode()
        assert len(marc.read(data).records) == 1

    def test_the_densest_record_this_writer_makes_is_read_back(self):
        """**The densest document recorded is this writer's**: credits,
        subjects and classifications of one character each, every one a field
        carrying a subfield. 250 credits is what `AUTHOR_LINE_MAX` holds; a
        Book's headings have no cap. Reds when the writer packs elements
        carrying an attribute closer than `xml_parse.BYTES_PER_ATTRIBUTED`.

        **Ten records, because one is short enough for
        `xml_parse.ATTRIBUTED_ALLOWANCE` to admit it** at a bound twice as
        tight: the allowance is about a twentieth of one record's elements."""
        book = a_book(
            title="T",
            author="x," * (AUTHOR_LINE_MAX // 2),
            classifications=[a_heading(ClassificationScheme.LCSH, "x")] * 100
            + [a_heading(ClassificationScheme.DDC, "1")] * 100,
        )
        written = marc.write([book] * 10).encode()
        assert written.count(b'tag="700"') == 10 * (AUTHOR_LINE_MAX // 2 - 1)
        assert written.count(b'tag="650"') == written.count(b'tag="082"') == 10 * 100
        assert len(marc.read(written).records) == 10

    def test_something_that_is_not_xml_is_refused_with_a_reason(self):
        with pytest.raises(marc.MarcError, match="neither MARCXML nor ISO 2709"):
            marc.read(b"Title,Author\nStoner,John Williams\n")

    def test_a_file_with_no_records_is_refused(self):
        with pytest.raises(marc.MarcError, match="no MARC records"):
            marc.read(b'<collection xmlns="http://www.loc.gov/MARC21/slim"/>')

    def test_records_without_the_namespace_are_named_rather_than_reported_empty(self):
        """Several tools write MARCXML without declaring the namespace, and the
        difference is invisible in a text editor."""
        with pytest.raises(marc.MarcError, match="namespace"):
            marc.read(b"<collection><record><leader>x</leader></record></collection>")

    def test_more_records_than_the_cap_aborts_rather_than_truncating(self):
        """**The opposite of `csv_import.MAX_ROWS`, deliberately.** A truncated
        reading history is a partial reading history. A truncated catalogue
        transfer is an institution being told its holdings moved when most of
        them did not, silently."""
        record = f"<record><leader>{marc.LEADER}</leader>{datafield('245', ('a', 'T'))}</record>"
        many = (f'<collection xmlns="{MARCXML}">' + record * (marc.MAX_RECORDS + 1) + "</collection>").encode(
            "utf-8"
        )
        with pytest.raises(marc.MarcError, match="Split it"):
            marc.read(many)


#: The MARC readers' costliest element, as the width atom repeats it: an empty
#: `datafield`, which `marc_fields.Fields` turns into an entry of its own.
MARC_READ_SIBLING: Final = '<datafield tag="245"/>'

MARC_DOCUMENTS: Final = st.builds(
    MarcDocument,
    records=st.lists(marc_records(), max_size=4).map(tuple),
    declaration=st.none() | declared_encodings(),
    doctype_after=st.sampled_from([None, None, None, *sorted(PROLOG)]),
    # Each refusal ahead of the parse is drawn one time in four, so the
    # structure atoms behind it reach the parse on most draws rather than few.
    utf16=st.sampled_from([False, False, False, True]),
    nest_depth=depths(xml_parse.MAX_DEPTH - 2),
    patches=st.just(()) | PATCHES,
    width=widths(),
    sibling=st.sampled_from(["<x/>", MARC_READ_SIBLING]),
)


def _refusal_of(document: MarcDocument) -> marc.MarcError | None:
    """What `marc.read` refused this upload with, or None if it read it."""
    try:
        marc.read(marc_document(document))
    except marc.MarcError as refusal:
        return refusal
    return None


@pytest.mark.property
class TestAnUploadIsReadOrRefusedByName:
    """`marc.read` answers what a file holds or a `MarcError`, and nothing else.

    **The upload is drawn as a spec and built as bytes**: records over the tags
    the readers name, a declaration drawn from the codec registry and from the
    declaration's own grammar, a doctype after each thing a prolog may hold, the
    UTF-16 the NUL sniff refuses, a nest at and around `xml_parse.MAX_DEPTH`
    and far past it, `WIDE` empty siblings no reader reads or `WIDE` empty
    fields the reader does, and a few single byte patches. Raw
    bytes reached nothing past the parse, measured in the design round.
    """

    @given(document=MARC_DOCUMENTS)
    def test_it_answers_records_or_a_marc_error_inside_its_allocation_bound(self, document):
        """**Three oracles, because "it did not throw" is one of the defects.**
        The type of the outcome; the record count, which is the spec's own,
        since an unpatched file read whole holds every record placed in it,
        read or skipped; and the traced peak, held to the door's declared
        factor, which is the only one of the three a nest moves."""
        data = marc_document(document)
        got = answer_of(marc.read, data, answers=marc.ParsedMarc, refuses=marc.MarcError)
        assert got.peak <= marc.ALLOCATION_FACTOR * len(data) + xml_parse.ALLOCATION_FLOOR
        if document.doctype_after is not None or document.utf16:
            assert got.refusal is not None
        if document.nest_depth > xml_parse.MAX_DEPTH - 2:
            assert got.refusal is not None
        if got.value is not None and not document.patches:
            extra = document.nest_depth or document.width
            placed = len(document.records) + (1 if extra else 0)
            assert got.value.total == placed

    def test_the_generator_still_reaches_records_read(self):
        witness(
            MARC_DOCUMENTS,
            lambda document: (
                _refusal_of(document) is None and bool(marc.read(marc_document(document)).records)
            ),
            reaches="an upload read into records",
        )

    def test_the_generator_still_reaches_an_encoding_python_does_not_know(self):
        witness(
            MARC_DOCUMENTS,
            lambda document: isinstance(getattr(_refusal_of(document), "__cause__", None), LookupError),
            reaches="a declaration naming an encoding Python has never heard of",
        )

    def test_the_generator_still_reaches_a_doctype_past_the_start(self):
        witness(
            MARC_DOCUMENTS,
            lambda document: "document type declaration" in str(_refusal_of(document)),
            reaches="a doctype after a comment, an instruction or whitespace",
        )

    def test_the_generator_still_reaches_the_nul_sniff(self):
        witness(
            MARC_DOCUMENTS,
            lambda document: "UTF-8" in str(_refusal_of(document)),
            reaches="a file in an encoding the doctype scan cannot read",
        )

    def test_the_generator_still_reaches_a_wide_record_read(self):
        """The allocation factor's positive control is this shape reaching the
        parse: asked of what the door answered, since a wide record behind a
        doctype is refused before any element is built."""
        witness(
            MARC_DOCUMENTS,
            lambda document: (
                document.width > 0 and document.sibling == "<x/>" and _refusal_of(document) is None
            ),
            reaches="a record of `WIDE` empty siblings, read",
        )

    def test_the_generator_still_reaches_a_wide_record_of_fields_read(self):
        """The reader's positive control: `WIDE` empty `datafield` elements
        reaching `marc_fields.Fields`, asked of what the door answered."""
        witness(
            MARC_DOCUMENTS,
            lambda document: (
                document.width > 0 and document.sibling == MARC_READ_SIBLING and _refusal_of(document) is None
            ),
            reaches="a record of `WIDE` empty fields, read",
        )

    def test_the_width_atom_is_wide_enough_that_the_builder_sets_the_peak(self):
        """**What the witnesses above cannot see: how wide `WIDE` is.** They
        ask only for a width above none, so lowering `WIDE` to speed the
        properties up switches the builder's control off with every arm green:
        measured through the runner, a builder retaining 100 bytes more per
        element reds all three allocation properties at `WIDE`, and at
        `WIDE = 10` passes them. So a record of `WIDE` empty siblings has to
        cost more than twice `xml_parse.ALLOCATION_FLOOR` on its own, which is
        what puts the builder's cost per element, and not the floor, in charge
        of the peak. **Twice, because once was not enough at this door**: at the
        lowest `WIDE` a bar of once the floor admitted, a builder retaining 50
        bytes more per element passed the MARC property while the other two
        reddened, measured.

        **It reads the tree it runs in**, so a builder made costlier lowers the
        width this admits: a lowering and that defect landing in one change
        can pass together, while the lowering alone reds here.

        **It refuses one legitimate change, on purpose**: a faster builder that
        makes such a record cheaper than the bar reds it too. That is the
        control losing its power, and the answer is a wider `WIDE`, never a
        lower bar here.
        """
        document = MarcDocument(
            records=(),
            declaration=None,
            doctype_after=None,
            utf16=False,
            nest_depth=0,
            patches=(),
            width=WIDE,
        )
        got = answer_of(marc.read, marc_document(document), answers=marc.ParsedMarc, refuses=marc.MarcError)
        assert got.value is not None
        assert got.peak > 2 * xml_parse.ALLOCATION_FLOOR

    def test_the_generator_still_reaches_the_depth_bound(self):
        witness(
            MARC_DOCUMENTS,
            lambda document: "nested more than" in str(_refusal_of(document)),
            reaches="a nest past the depth bound",
        )


class TestOneBadRecordCostsOneRecord:
    def test_a_record_with_no_title_is_counted_and_the_rest_complete(self):
        """The ticket's third user story. A catalogue export is the product of
        years and is not uniformly clean."""
        good = f"<record><leader>{marc.LEADER}</leader>{datafield('245', ('a', 'Kept'))}</record>"
        bad = f"<record><leader>{marc.LEADER}</leader>{datafield('020', ('a', '123'))}</record>"
        parsed = marc.read(f'<collection xmlns="{MARCXML}">{bad}{good}{bad}</collection>'.encode())

        assert [record.title for record in parsed.records] == ["Kept"]
        assert parsed.skipped == 2
        assert parsed.total == 3

    def test_a_record_naming_a_volume_slot_is_kept_where_a_lookup_refuses_it(self):
        """`metadata._dnb_record` refuses `[Hauptbd.]` because the DNB's `num=`
        index matches cross references, so the catalogue answers about a
        different object. An upload is a cataloguer's own file: what they wrote
        is what they meant."""
        parsed = marc.read(a_record(datafield("245", ("a", "[Hauptbd.]"))))
        assert [record.title for record in parsed.records] == ["[Hauptbd.]"]

    def test_an_online_resource_is_kept_where_a_lookup_refuses_a_disc(self):
        """Same rule, other refusal."""
        parsed = marc.read(
            a_record(
                datafield("245", ("a", "A Title")),
                datafield("300", ("a", "1 DVD-Video")),
            )
        )
        assert [record.title for record in parsed.records] == ["A Title"]

    def test_an_authority_identifier_is_not_read_off_an_uploaded_record(self):
        """`100 $0` is the same subfield the DNB is read for, and the rule is
        `_k10plus_record`'s: a catalogue is not read for a person's identifier
        until somebody has compared it live. Nobody can compare an arbitrary
        upload."""
        parsed = marc.read(
            a_record(
                datafield("245", ("a", "A Title")),
                datafield("100", ("a", "Williams, John"), ("0", "(DE-588)118181505")),
            )
        )
        assert parsed.records[0].author_identifiers == ()

    def test_the_source_names_the_format_and_never_a_catalogue(self):
        """Writing `dnb` on a record somebody uploaded would attribute a
        stranger's cataloguing to the German National Library."""
        assert marc.read(a_record(datafield("245", ("a", "T")))).records[0].source == "marc"


class AskingConverter(TitleConverter):
    """`TitleConverter` whose every record asks a local copy about one LCSH heading, as a
    K10plus record's `650` with second indicator 0 does."""

    def __call__(self, record: bytes, charset: RecordCharset) -> bytes | None:
        written = super().__call__(record, charset) or b""
        return written.replace(
            b"</record>",
            b'<datafield tag="040" ind1=" " ind2=" "><subfield code="a">DE-627</subfield></datafield>'
            b'<datafield tag="650" ind1=" " ind2="0"><subfield code="a">Psychology</subfield></datafield>'
            b"</record>",
        )


@pytest.fixture
def converter(monkeypatch: pytest.MonkeyPatch) -> TitleConverter:
    """The converter every ISO 2709 file read in the test goes through, in place of libyaz."""
    fake = TitleConverter()
    monkeypatch.setattr(iso2709, "_default_converter", lambda: fake)
    return fake


class TestAnIso2709FileIsReadAsMarcxmlIs:
    def test_its_records_are_read_in_order(self, converter):
        parsed = marc.read(iso_record(title=b"One") + iso_record(title=b"Two"))
        assert [record.title for record in parsed.records] == ["One", "Two"]

    def test_the_charset_given_reaches_every_record(self, converter):
        marc.read(iso_record(leader09=b"a") + iso_record(), charset=RecordCharset.ISO5426)
        assert converter.charsets == [RecordCharset.ISO5426, RecordCharset.ISO5426]

    def test_a_record_the_framing_refuses_is_counted_as_skipped(self, converter):
        broken = iso_record(title=b"Broken")
        broken = broken[:10] + b"3" + broken[11:]
        parsed = marc.read(iso_record(title=b"One") + broken + iso_record(title=b"Three"))
        assert [record.title for record in parsed.records] == ["One", "Three"]
        assert parsed.total == 3

    def test_a_record_converted_to_broken_xml_costs_that_record_alone(self, converter):
        parsed = marc.read(iso_record(title=b"One") + iso_record(title=b"Bad <") + iso_record(title=b"Three"))
        assert [record.title for record in parsed.records] == ["One", "Three"]
        assert parsed.skipped == 1

    def test_records_past_one_chunk_are_all_read_in_order(self, converter, monkeypatch):
        monkeypatch.setattr(marc, "_CHUNK_RECORDS", 2)
        titles = [f"Title {n}" for n in range(5)]
        parsed = marc.read(b"".join(iso_record(title=title.encode()) for title in titles))
        assert [record.title for record in parsed.records] == titles

    def test_each_chunk_asks_its_copy_questions_in_one_call(self, monkeypatch):
        monkeypatch.setattr(iso2709, "_default_converter", AskingConverter)
        monkeypatch.setattr(marc, "_CHUNK_RECORDS", 2)
        calls: list[set[tuple[str, str]]] = []

        def copies(questions: set[tuple[str, str]]) -> frozenset[tuple[str, str]]:
            calls.append(questions)
            return frozenset()

        marc.read(iso_record() * 5, copies)
        assert len(calls) == 3

    def test_a_chunk_ends_at_its_byte_bound_too(self, monkeypatch):
        monkeypatch.setattr(iso2709, "_default_converter", AskingConverter)
        monkeypatch.setattr(marc, "_CHUNK_BYTES", 1)
        calls: list[set[tuple[str, str]]] = []

        def copies(questions: set[tuple[str, str]]) -> frozenset[tuple[str, str]]:
            calls.append(questions)
            return frozenset()

        marc.read(iso_record() * 2, copies)
        assert len(calls) == 2

    def test_more_records_than_the_cap_aborts_rather_than_truncating(self, converter, monkeypatch):
        monkeypatch.setattr(marc, "MAX_RECORDS", 2)
        assert len(marc.read(iso_record() * 2).records) == 2
        with pytest.raises(marc.MarcError, match="Split it"):
            marc.read(iso_record() * 3)

    def test_a_file_over_the_cap_is_refused_before_any_record_is_converted(self, converter, monkeypatch):
        monkeypatch.setattr(marc, "MAX_RECORDS", 2)
        with pytest.raises(marc.MarcError, match="Split it"):
            marc.read(iso_record() * 3)
        assert converter.charsets == []

    def test_a_converter_that_cannot_run_refuses_the_file_naming_no_cause(self, monkeypatch):
        # The cause names the server's paths, which are the install's business: it is logged.
        def unavailable(record: bytes, charset: RecordCharset) -> bytes | None:
            raise iso2709.Unavailable("library /opt/yaz/lib/libyaz.so.5 not loaded")

        monkeypatch.setattr(iso2709, "_default_converter", lambda: unavailable)
        with pytest.raises(marc.MarcError) as refused:
            marc.read(iso_record())
        assert "ISO 2709" in str(refused.value)
        assert "/opt/yaz" not in str(refused.value)


class TestReadingRealCatalogueShapes:
    """Fields as a live catalogue writes them, which is what `marc_fields.py`'s
    readers were measured against and what this reader inherits."""

    def test_isbd_punctuation_introducing_the_next_subfield_is_stripped(self):
        parsed = marc.read(a_record(datafield("245", ("a", "Stoner :"), ("b", "a novel"))))
        assert parsed.records[0].title == "Stoner"

    def test_a_cross_referenced_isbn_is_not_taken_as_this_record_s(self):
        """`020 $q` is a qualifier such as "amerik. Original", and taking it
        returned a Ukrainian translation of Dune for the American ISBN."""
        parsed = marc.read(
            a_record(
                datafield("245", ("a", "T")),
                datafield("020", ("a", "9780441013593"), ("q", "amerik. Original")),
                datafield("020", ("a", "9783446249974")),
            )
        )
        assert parsed.records[0].isbn == "9783446249974"

    def test_a_record_whose_only_isbn_is_qualified_still_carries_it(self):
        """`020 $q` is a binding or a volume, not only a cross reference.

        A Greek or Spanish catalogue file imported by hand used to lose its
        ISBNs here, because this reader shares `marc_fields.Fields.isbn` with the
        lookup path and that rule refused every qualified entry.
        """
        parsed = marc.read(
            a_record(
                datafield("245", ("a", "T")),
                datafield("020", ("a", "9789602118962"), ("q", "(τ.1)")),
            )
        )
        assert parsed.records[0].isbn == "9789602118962"

    def test_a_cancelled_isbn_does_not_hide_the_records_own(self):
        """`020 $z` is a cancelled ISBN and carries no `$q`, so a rule that only
        asked about `$q` counted it as the record's plain identifier and dropped
        the qualified entry that actually names the book."""
        parsed = marc.read(
            a_record(
                datafield("245", ("a", "T")),
                datafield("020", ("z", "9781111111111")),
                datafield("020", ("a", "9789602118962"), ("q", "paperback")),
            )
        )
        assert parsed.records[0].isbn == "9789602118962"

    def test_a_qualifier_printed_inside_the_number_still_leaves_the_isbn(self):
        """The spelling a library that has not moved to `$q` hands over, and
        the one an upload meets most: the ISBN is this importer's primary match
        key, so losing it drops the record to the weaker key silently.

        The rule is `marc_fields.Subfields.stated_isbn`, which
        `tests/test_marc_fields.py` holds. This arm is here because the
        importer is the caller that pays for it.
        """
        parsed = marc.read(
            a_record(
                datafield("245", ("a", "T")),
                datafield("020", ("a", "9783161484100 (pbk.)")),
            )
        )
        assert parsed.records[0].isbn == "9783161484100"

    def test_the_older_260_is_read_where_a_record_has_no_264(self):
        parsed = marc.read(
            a_record(
                datafield("245", ("a", "T")),
                datafield("260", ("b", "Hanser"), ("c", "2005")),
            )
        )
        assert (parsed.records[0].publisher, parsed.records[0].year) == ("Hanser", 2005)

    def test_both_dewey_numbers_of_a_record_that_carries_two_are_kept(self):
        """Two catalogues' answers at different precisions, not a duplicate."""
        parsed = marc.read(
            a_record(
                datafield("245", ("a", "T")),
                datafield("082", ("a", "005.13/3")),
                datafield("082", ("a", "004")),
            )
        )
        assert [heading.number for heading in parsed.records[0].headings] == [
            "005.133",
            "004",
        ]

    def test_a_call_number_split_across_two_subfields_is_read_as_one(self):
        """`050 $a $b` is one shelf position, not two assertions."""
        parsed = marc.read(
            a_record(
                datafield("245", ("a", "T")),
                datafield("050", ("a", "QA76.73.P98"), ("b", "V53 2021")),
            )
        )
        assert parsed.records[0].headings == (
            Heading(ClassificationScheme.LCC, "QA76.73.P98 V53 2021", None),
        )

    def test_a_subject_heading_naming_no_vocabulary_is_not_stored_as_one(self):
        """A `650` with no `$0` and no `$2 lcsh` is somebody's uncontrolled
        word. It feeds the tag suggestion and never the classifications table,
        which is `Fields.controlled_subjects` structurally rather than by a filter."""
        parsed = marc.read(a_record(datafield("245", ("a", "T")), datafield("650", ("a", "Cookery"))))
        assert parsed.records[0].headings == ()
        assert parsed.records[0].subject_labels == ["Cookery"]

    def test_an_uploaded_file_shouting_the_vocabulary_still_gets_its_headings(self):
        """The dependency the case folding actually protects, pinned.

        `_extra_headings` decides an LCSH row by `== "lcsh"`, so a file writing
        `$2 LCSH` loses every one of them, silently, with the record otherwise
        whole. **That, and not the catalogues, is why
        `marc_fields.Subfields.subject_vocabulary` lower cases**: measured
        2026-08-31, 0 of
        the twelve `$2` codes seen live appeared in two cases, and the two upper
        case ones are each written by one catalogue only. So no served record
        motivates the folding and this one line does, which is a reason nothing
        stated until the second round of #134.

        A cataloguer's own export is exactly where the shouted spelling lives,
        because MARC's source codes are conventionally lower case and a hand
        maintained file is under nobody's validator.
        """
        shouted = marc.read(
            a_record(
                datafield("245", ("a", "T")),
                datafield("650", ("a", "Treasure troves"), ("2", "LCSH")),
            )
        )
        quiet = marc.read(
            a_record(
                datafield("245", ("a", "T")),
                datafield("650", ("a", "Treasure troves"), ("2", "lcsh")),
            )
        )

        assert shouted.records[0].headings == (Heading(ClassificationScheme.LCSH, "Treasure troves", None),)
        assert shouted.records[0].headings == quiet.records[0].headings

    #: The LCSH label of `Psychology, Industrial.`: no closing full stop.
    INDUSTRIAL_PSYCHOLOGY: Final = Heading(ClassificationScheme.LCSH, "Psychology, Industrial", None)

    def test_a_heading_a_copy_confirms_is_stored_as_the_label_it_confirmed(self):
        """K10plus closes `$a` with a full stop and LCSH's label has none, so
        the number stored is the form the copy was asked, not `$a` as written."""
        asked: list[tuple[str, str]] = []

        def copies(questions: set[tuple[str, str]]) -> frozenset[tuple[str, str]]:
            asked.extend(questions)
            return frozenset(questions)

        parsed = marc.read(
            a_record(
                datafield("040", ("a", "DE-627")),
                datafield("245", ("a", "T")),
                datafield("650", ("a", "Psychology, Industrial."), ind2="0"),
            ),
            copies,
        )

        assert asked == [("lcsh", "Psychology, Industrial")]
        assert parsed.records[0].headings == (self.INDUSTRIAL_PSYCHOLOGY,)

    def test_a_library_of_congress_heading_is_stored_without_its_closing_full_stop(self):
        """The form the Library of Congress catalogue sends for the same
        heading where it has no subdivision, so a book read from both keeps
        one row."""
        parsed = marc.read(
            a_record(
                datafield("040", ("a", "DLC")),
                datafield("245", ("a", "T")),
                datafield("650", ("a", "Psychology, Industrial."), ind2="0"),
            )
        )

        assert parsed.records[0].headings == (self.INDUSTRIAL_PSYCHOLOGY,)


class TestNoModuleReadsAnotherModulesPrivateNames:
    """No module of ours reaches past another's door, with no exemption at all.

    **`marc.py` was the one exemption and it is gone**, which is what
    `marc_fields.py` was written for: this module composed `metadata.py`'s MARC
    parser by name, 17 names at 21 sites, because an uploaded file is a third
    MARC profile over the same fields and a second parser would be a second set
    of field decisions to keep in step. It composes the same parser through a
    door now, so there is nothing left to admit.

    **Derived with `ast`, never listed, and never counted here either.** A test
    naming the names would be the shape this repository records as wrong on
    every first attempt, a guard that enumerates something open. `_private_reads`
    below is the instrument and `_offenders` is the walk; run either for the set.

    **The two halves are driven separately, because for one round only the
    instrument was.** `_private_reads` answers about a string and `_offenders`
    reads the tree, and an assertion that a set is empty observes neither: three
    single anchor mutations of the walk left every test in this class green with
    the rule reporting nothing. Half of that predates this module, so it is
    stated rather than blamed on the change that found it: the version of this
    class that admitted `marc.py` was disarmable the same way by dropping the
    module stem half of its `ours` filter.

    **The rule is ours and not the standard library's.** `shelf.py` reads
    `sys._getframe`, which is a documented name, so the filter is that the module
    reached into is one of this package's own files rather than a list of names
    to forgive.

    **`mypy` reports a reach in statically, and it now runs in the pipeline.**
    Both halves of this paragraph were false by the time they were read: the type
    check was added to the backend job on 2026-09-26, and the schema comparison
    this sentence listed beside it moved into the suite on 2026-09-27, so the
    build no longer has a step of that name. It is left recorded rather than
    deleted because the reach it describes is still the subject of the arm below.

    The pipeline definition is deliberately not named: it is stripped from the
    published tree, and a published file pointing at a stripped path is what the
    publish gate refuses. This docstring was rejected for exactly that once.
    """

    @staticmethod
    def _private_reads(source: str) -> dict[str, set[str]]:
        """Every `<module>._x` this source reads, keyed by the module.

        **Two import shapes, because one of them was a hole.** The first version
        read only `import x` plus `x._y`, and
        `from metadata import _parsed` walked straight past it: the guard
        could be evaded by changing an import style. That is the same blind spot
        `tests/test_shelf.py` records against its own first version, which
        caught a parenthesised list and sailed past a one line
        `from models import Book, visible_to`. Found by attacking this rule, not
        by reading it.

        **Scoped to names the file actually imported as modules**, which is the
        difference between a rule and a substring match. The version before that
        tested `node.value.id` against every module basename in the package and
        reported `shelf.py` three times, because `shelf` is also an ordinary
        local variable there and `shelf._unrated` is a method on an instance.

        **Three remaining blind spots, stated rather than left to be found.**

        **A private member of a published class is invisible here**, and that is
        new with `marc_fields.py`. This matches `<module>._x` and
        `from X import _y`, so `Fields(node)._isbn_entries()` in another module
        returns nothing: the receiver is a local, not an imported module name.
        Reaching it means deciding whether an attribute chain ends in an
        instance of a class of ours, which is the binding machinery the retired
        `TestEveryBookQueryIsFiltered` was made of and was retired for, and any
        cheaper rule is a list of receiver names, which is the enumeration this
        file refuses everywhere else. Nothing stands in for it, and the
        temptation is to claim something does. Published sites outside this
        module name its private members: three in `test_metadata.py` are the
        `Fields._isbn_entries` spelling this blind spot is about, and two in
        `test_house_rules.py` are reads rather than prose. So neither "no
        published prose points at one" nor "no module of ours reads one" is
        true. What is true is narrower: this walk skips `tests/`, and no module
        it does walk reads one.

        **No total is given, deliberately.** Any total here has to exclude this
        module's own test file and this sentence, which quotes the spelling and
        so counts itself. The narrow claim above is the part that guards; a
        total is the part that rots.

        A file that does `import shelf` *and* binds `shelf` to something else in
        a local scope is reported for the local. Closing that needs the scope
        and binding machinery the retired `TestEveryBookQueryIsFiltered` was
        made of and was retired for. No file in this package takes that shape
        today, and the failure direction is a false report rather than a missed
        one.

        A relative `from .book import _x` inside a sub-package keys under
        `book`, which is not a top level module name, so the "one of ours"
        filter drops it. The failure direction is the other way round, a missed
        read rather than a false one, which is why it is written down here
        rather than left to be discovered.
        """
        tree = ast.parse(source)
        # **Keyed on the module, not on the local binding.** `import metadata as
        # m` binds `m`, and keying on `m` put the read under a name no caller
        # would ever look for, so the "is it one of ours" filter below skipped
        # it: an aliased import was a clean evasion. This is the failure this
        # repository has recorded against a guard before.
        imported = {
            (alias.asname or alias.name.split(".")[0]): alias.name.split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, ast.Import)
            for alias in node.names
        }
        found: dict[str, set[str]] = {}
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id in imported
                and node.attr.startswith("_")
            ):
                found.setdefault(imported[node.value.id], set()).add(node.attr)
            # `from metadata import _parsed` reaches the same name by the
            # other door and used to be invisible here.
            elif isinstance(node, ast.ImportFrom) and node.module:
                private = {alias.name for alias in node.names if alias.name.startswith("_")}
                if private:
                    found.setdefault(node.module.split(".")[0], set()).update(private)
        return found

    def test_the_anchor_is_the_source_tree_and_not_an_installed_copy(self):
        """Every other assertion in this class is about whatever `BACKEND`
        points at, so a wrong anchor makes all of them vacuous while staying
        green.

        **This is not hypothetical, it is what happened.** `BACKEND` was
        `Path(marc.__file__).parent`, which in CI is the installed copy inside
        `site-packages`, so the scan below reported `pydantic`, `click` and
        `sqlalchemy` reading each other's private names. Locally it resolved to
        the source tree and the suite was green.
        """
        assert (BACKEND / "marc.py").is_file(), (
            f"{BACKEND} does not hold marc.py, so this class is scanning the "
            "wrong tree and every assertion in it is vacuous"
        )
        assert "site-packages" not in BACKEND.parts, (
            f"{BACKEND} is inside a virtualenv, so the scan is walking installed "
            "third party packages rather than this application"
        )
        # The source tree, not a build artefact: these two exist only here.
        assert (BACKEND / "tests").is_dir()
        assert (BACKEND / "pyproject.toml").is_file()

    def test_the_instrument_reports_a_reach_in_it_is_shown(self):
        """Both import spellings reach the same answer.

        This observes `_private_reads` and nothing else: it never touches the
        walk, the file collection or the "one of ours" filter, which is why
        `test_a_planted_reach_in_is_reported` exists beside it rather than
        instead of it.
        """
        attribute = "import metadata\n\n\ndef _x(b):\n    return metadata._parsed(b)\n"
        imported = "from metadata import _parsed\n"

        assert self._private_reads(attribute) == {"metadata": {"_parsed"}}
        assert self._private_reads(imported) == {"metadata": {"_parsed"}}

    @classmethod
    def _offenders(cls, root: pathlib.Path) -> dict[str, list[str]]:
        """Every module under `root` reading another's private names, by path.

        **`root` is a parameter for the reason `application_modules` and
        `test_bibliographic._callers` take one**: a walk asserted only against
        this checkout is a walk nobody has watched fail, and the assertion this
        serves is that a set is empty. Three single anchor mutations of the body
        below left every test in this class green while the rule reported
        nothing, because the only test that touched the walk was the one
        asserting the empty set. `test_a_planted_reach_in_is_reported` drives it
        against a tree it builds.
        """
        sources = application_modules(root)
        packages = {
            path.relative_to(root).parts[0] for path in sources if len(path.relative_to(root).parts) > 1
        }

        # Only this application's own modules, so `metadata._parsed` would count
        # and a
        # standard library private does not: `os._exit` is a documented name and
        # nothing here is arguing about the standard library's boundaries.
        #
        # Sub-package names as well as module stems, because `import
        # schemas.book as b` then `b._x` keys under `schemas`, and a namespace
        # package such as `routers` has no `__init__.py` to be recognised by.
        ours = {f.stem for f in sources} | packages

        offenders = {}
        for path in sources:
            found = {
                f"{module}.{attr}"
                for module, attrs in cls._private_reads(path.read_text(encoding="utf-8")).items()
                if module in ours
                for attr in attrs
            }
            if found:
                # **Keyed on the path, not the basename.** The first version
                # keyed on `path.name`, so a failure naming `metadata.py` could
                # not be told from one naming an installed package's own
                # `metadata.py`, and two pipelines were spent guessing where the
                # reported files were.
                offenders[str(path.relative_to(root))] = sorted(found)
        return offenders

    def test_no_module_reaches_into_another(self):
        """Reading another module's private names is a boundary this tree has
        nowhere.

        It was defensible exactly once, for the MARC field knowledge that was
        measured against live catalogues and must not be written twice. That is
        `marc_fields.py` now and the exemption is gone: a second module doing it
        is a second copy of an argument that did not hold twice.
        """
        offenders = self._offenders(BACKEND)

        assert offenders == {}, (
            f"These modules read another module's private names: {offenders}. "
            "This tree admits none: publish what the caller needs, or move the "
            "rule to a module both can read. `marc_fields.py` is the worked "
            "example."
        )

    @staticmethod
    def _plant(root: pathlib.Path, **modules: str) -> pathlib.Path:
        """A tree of the shape the walk expects: top level modules, one package.

        The package is what makes the diagonal below meaningful, since the
        module stem half and the package name half of the "one of ours" filter
        are two terms and a mutation can drop either.
        """
        root.mkdir(parents=True, exist_ok=True)
        (root / "marc.py").write_text("# the anchor test looks for this\n")
        (root / "pyproject.toml").write_text("")
        (root / "tests").mkdir(exist_ok=True)
        package = root / "routers"
        package.mkdir(exist_ok=True)
        (package / "books.py").write_text("import metadata\n")
        for name, source in modules.items():
            (root / f"{name}.py").write_text(source)
        return root

    def test_a_planted_reach_in_is_reported(self, tmp_path):
        """The half this class was missing, and it was missing the whole rule.

        Every other assertion here is that a set is empty or that
        `_private_reads` answers about a string. Neither observes the walk that
        builds the set, so mutating the file collection, the "one of ours"
        filter or the report itself left all of them green with the rule
        reporting nothing. Measured by a critic seat on three separate anchors.
        """
        root = self._plant(
            tmp_path / "backend",
            metadata="def _parsed(body):\n    return body\n",
            intruder="import metadata\n\n\ndef read(b):\n    return metadata._parsed(b)\n",
        )

        assert self._offenders(root) == {"intruder.py": ["metadata._parsed"]}

    def test_a_planted_reach_in_into_a_sub_package_is_reported(self, tmp_path):
        """The other term of the filter, so dropping either half goes red.

        `ours` is the module stems **plus** the package names, because
        `import routers.books as b` then `b._x` keys under `routers`. Keyed on
        stems alone this is invisible; keyed on packages alone the test above
        is.
        """
        root = self._plant(
            tmp_path / "backend",
            intruder="import routers.books as b\n\n\ndef read():\n    return b._helper\n",
        )

        assert self._offenders(root) == {"intruder.py": ["routers._helper"]}

    def test_a_standard_library_private_is_not_reported(self, tmp_path):
        """The other half of the diagonal: it must not report everything.

        `shelf.py` reads `sys._getframe`, which is documented, and a rule that
        reported it would be about Python rather than about this application.
        """
        root = self._plant(
            tmp_path / "backend",
            intruder="import sys\n\n\ndef depth():\n    return sys._getframe(1)\n",
        )

        assert self._offenders(root) == {}


class TestEveryColumnTheImporterWritesIsBounded:
    """No field of a MARC record may be silently uncovered by the bound.

    **This exists because one was.** `description` sits in a `Text` column,
    which reports no length, and carried no `max_length`, so the value came back
    whole while the docstring said "strings truncate". Both critic seats found
    it independently, from opposite ends.

    The lesson is not that `description` needed a bound, it is that **a field
    added later inherits the absence rather than the guard**. So the tuple the
    importer walks is checked against the tables that decide, and every entry
    has to appear in one of them.

    **It asks `catalogue.py`, because that is what decides.** Every record the
    importer applies has been bounded by `Record.__post_init__`, and every
    uploaded one by `Record.from_upload` first (`marc.py` routes the upload
    through it), both against `_TEXT_CEILINGS` and `_NUMBER_RANGES`. Asking
    `importing.within_bounds` instead, which this did until 2026-09-18, is the
    wrong question in both directions. It reddens for a field bounded at the
    `Record` layer that carries no `BookCreate` `MaxLen` **and sits in a column
    declaring no width**, which is `description`'s own shape: measured over the
    seven text names the importer writes, by stripping each field's `MaxLen` in
    turn, that is 1 of 7, because for the other six the column width is there to
    be read. And it passes a field carrying a `BookCreate` bound that
    `catalogue.py` does not name, measured on `location`, for which the old
    assertion was green.

    **Tested rung, and it stays there rather than becoming self enforcing.** Not
    because the import direction forbids it: `importing.py` reads
    `from catalogue import Record` and `catalogue.py` imports nothing back, so a
    module scope assertion would sit the right way round. What stops it is that
    both tables are private and `TestNoModuleReadsAnotherModulesPrivateNames`
    above forbids a module that is not a test reading another module's private
    name. So the rung is reachable, at the price of publishing the union from
    `catalogue.py` first, and that is the change to argue rather than a fact of
    the layout. It enumerates nothing either way: `_MARC_RECORD_FIELDS` comes
    from the module under test and both tables are read from `catalogue.py`, so
    no field name is written down here.

    **What it still cannot see** is a name moved out of `_TEXT_CEILINGS` and
    into `catalogue._UNBOUNDED` in one gesture, if the name is not one the
    importer writes. `test_catalogue.py::TestWhichScalarsAreBoundedAndWhichAreNamedInstead`
    is where that is pinned, in a literal, for the reason its own docstring
    gives.
    """

    def test_every_field_the_importer_writes_derives_a_bound(self):
        import catalogue
        from importing import _MARC_RECORD_FIELDS

        bounded = set(catalogue._TEXT_CEILINGS) | set(catalogue._NUMBER_RANGES)
        unbounded = [name for name in _MARC_RECORD_FIELDS if name not in bounded]

        assert unbounded == [], (
            f"{unbounded} are written out of every record the importer applies "
            "and nothing bounds them. `Record.__post_init__` bounds a scalar "
            "only where `catalogue._TEXT_CEILINGS` or `catalogue._NUMBER_RANGES` "
            "names it, so a column in neither table is stored at whatever width "
            "a catalogue sent. Give the field an entry in one of those two "
            "tables rather than adding an arm here."
        )

    def test_every_column_the_importer_writes_is_a_work_fact(self):
        """The narrowing that feeds the gap filler has to be a narrowing.

        `_MARC_GAP_FIELDS` is `_MARC_RECORD_FIELDS` filtered through
        `book_columns.WORK_DETAIL`, so a name in the create tuple that is not a
        work fact is written when a record creates a Book and silently skipped
        when one matches an existing Book: `852 $c` is a shelving location and
        adding it here is the plausible way in. Nothing else would notice,
        because both writers would still be walking one list.

        `WORK_FACTS` rather than `WORK_DETAIL`, because `title` is a work fact
        the create path writes and the gap filler deliberately does not.
        """
        import book_columns
        from importing import _MARC_RECORD_FIELDS

        outside = [n for n in _MARC_RECORD_FIELDS if n not in book_columns.WORK_FACTS]

        assert outside == [], (
            f"{outside} are written out of every record the importer applies and "
            "are not facts about the work, so a matched Book never gains them "
            "while a created one does. Either the column is a work fact and "
            "belongs in `book_columns.WORK_DETAIL`, or the importer should not "
            "be writing it."
        )

    def test_the_tuple_the_importer_walks_is_the_one_the_book_has(self):
        """A name in `_MARC_RECORD_FIELDS` that is not a column would be a
        `TypeError` at the first import, and a column missing from it is a field
        the guard never sees."""
        from importing import _MARC_RECORD_FIELDS
        from models import BOOK_COLUMNS

        missing = [name for name in _MARC_RECORD_FIELDS if name not in BOOK_COLUMNS]
        assert missing == [], f"{missing} are not columns of `books`"


def a_set_file(*records: str, prolog: str = "") -> io.BytesIO:
    """A MARCXML set file holding raw `<record>` elements, as the stream a load reads."""
    return io.BytesIO(f'{prolog}<collection xmlns="{MARCXML}">{"".join(records)}</collection>'.encode())


def a_set_record(key: str | None, title: str | None = "A Title", *, status: str = "n") -> str:
    """One set record: its `001`, its `245 $a` and leader/05."""
    leader = marc.LEADER[:5] + status + marc.LEADER[6:]
    control = "" if key is None else f'<controlfield tag="001">{key}</controlfield>'
    fields = "" if title is None else datafield("245", ("a", title))
    return f"<record><leader>{leader}</leader>{control}{fields}</record>"


def _keyed(stream: io.BytesIO, skip: int = 0) -> list[marc.KeyedRecord]:
    return marc.read_keyed(list(marc.set_records(stream, skip=skip)))


class TestASetFileIsCounted:
    def test_a_marcxml_file_counts_its_records(self):
        assert marc.count_set_records(a_set_file(a_set_record("1"), a_set_record("2"))) == 2

    def test_an_iso2709_file_counts_its_records_and_converts_none(self, converter):
        assert marc.count_set_records(io.BytesIO(iso_record() * 3)) == 3
        assert converter.charsets == []

    def test_a_framing_refusal_refuses_the_file_naming_the_record(self, converter):
        """The framing ends there, so counting on would hide every record after it."""
        with pytest.raises(marc.MarcError, match="Record 2 of that file"):
            marc.count_set_records(io.BytesIO(iso_record() + b"garbage" + iso_record()))

    def test_a_file_with_no_namespaced_record_is_refused(self):
        with pytest.raises(marc.MarcError, match="no MARC records"):
            marc.count_set_records(io.BytesIO(b"<collection><record/></collection>"))


class TestAMarcxmlSetFileIsHeldARecordAtATime:
    def test_siblings_outside_every_record_are_not_kept_while_it_is_read(self):
        """Memory is the property, so it is measured: kept, 300,000 empty siblings of the
        record are some tens of MiB of elements; dropped as each ends, the peak is the parts
        fed and one record."""
        siblings = "<x/>" * 300_000
        stream = a_set_file(siblings + a_set_record("1"))
        tracemalloc.start()
        try:
            count = marc.count_set_records(stream)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()

        assert (count, peak < 8 * 1024 * 1024) == (1, True), f"peak {peak:,} bytes"


class TestASetFileIsReadFromWhereItsLoadStopped:
    def test_marcxml_records_before_the_skip_are_not_answered(self):
        stream = a_set_file(a_set_record("1"), a_set_record("2"), a_set_record("3"))
        assert [record.key for record in _keyed(stream, skip=1)] == ["2", "3"]

    def test_iso2709_records_before_the_skip_are_never_converted(self, converter):
        stream = io.BytesIO(iso_record(title=b"One") + iso_record(title=b"Two") + iso_record(title=b"Three"))
        assert [record.record.title for record in _keyed(stream, skip=2) if record.record] == ["Three"]
        assert len(converter.charsets) == 1

    def test_a_framing_refusal_answers_none_in_its_place(self, converter):
        assert list(marc.set_records(io.BytesIO(iso_record() + b"garbage")))[1:] == [None]


class TestASetFileIsReadFromAMark:
    """`mark_set_records` then `set_records_from`: each mark answers the records from it on."""

    def test_each_marcxml_mark_answers_the_records_from_it(self):
        keys = [str(n) for n in range(7)]
        spool = io.BytesIO()
        marks = marc.mark_set_records(a_set_file(*map(a_set_record, keys)), spool, 3)

        read = [
            [record.key for record in marc.read_keyed(self._from(spool, marks, offset))]
            for offset in marks.offsets
        ]

        assert (marks.total, read) == (7, [keys, keys[3:], keys[6:]])

    def test_each_iso2709_mark_answers_the_records_from_it(self, converter):
        titles = [b"One", b"Two", b"Three", b"Four"]
        stream = io.BytesIO(b"\r\n".join(iso_record(title=title) for title in titles))
        marks = marc.mark_set_records(stream, io.BytesIO(), 2)

        read = [len(list(self._from(stream, marks, offset))) for offset in marks.offsets]

        assert (marks.total, read, len(converter.charsets)) == (4, [4, 2, 0], 6)

    def test_a_carriage_return_in_a_field_reads_from_the_spool_as_from_the_file(self):
        stream = a_set_file(a_set_record("1", title="Line&#13;Break"))
        spool = io.BytesIO()
        marks = marc.mark_set_records(stream, spool, 3)

        (record,) = self._from(spool, marks, marks.offsets[0])

        assert record is not None
        assert [node.text for node in record.iter(f"{{{MARCXML}}}subfield")] == ["Line\rBreak"]

    def test_a_marked_file_is_refused_as_its_count_refuses_it(self):
        with pytest.raises(marc.MarcError, match="no MARC records"):
            marc.mark_set_records(io.BytesIO(b"<collection><record/></collection>"), io.BytesIO(), 3)

    @staticmethod
    def _from(file: io.BytesIO, marks: marc.SetMarks, offset: int) -> list[ElementTree.Element | None]:
        return list(marc.set_records_from(file, marks.iso2709, None, offset=offset, skip=0))


class TestASetRecordIsKeyed:
    def test_it_is_keyed_by_its_001_stripped(self):
        assert [record.key for record in _keyed(a_set_file(a_set_record("  ebk-7 \n")))] == ["ebk-7"]

    def test_a_record_with_no_001_has_no_key(self):
        assert _keyed(a_set_file(a_set_record(None)))[0].key is None

    def test_a_leader_05_of_d_marks_it_withdrawn(self):
        keyed = _keyed(a_set_file(a_set_record("1", status="d"), a_set_record("2")))
        assert [record.withdrawn for record in keyed] == [True, False]

    def test_a_record_with_no_title_keeps_its_key_and_no_record(self):
        """A deletes file's record is withdrawn by its key whatever else it lacks."""
        keyed = _keyed(a_set_file(a_set_record("9", title=None, status="d")))
        assert (keyed[0].key, keyed[0].withdrawn, keyed[0].record) == ("9", True, None)

    def test_a_refused_node_answers_in_its_place_with_nothing(self):
        assert marc.read_keyed([None]) == [marc.KeyedRecord(key=None, withdrawn=False, record=None, links=())]

    def test_its_online_links_are_read(self):
        node = a_set_record("1").replace(
            "</record>", datafield("856", ("u", "https://example.org/e")) + "</record>"
        )
        assert [link.url for link in _keyed(a_set_file(node))[0].links] == ["https://example.org/e"]


class TestAMarcxmlSetFileIsRefusedAsAnUploadIs:
    """`_parsed`'s whole file refusals, applied a part at a time to a file too large to hold."""

    def test_a_doctype_in_a_later_part_is_refused(self, monkeypatch):
        monkeypatch.setattr(marc, "_SET_PART", 64)
        stream = a_set_file(a_set_record("1"), a_set_record("2") + "<!DOCTYPE collection>")
        with pytest.raises(marc.MarcError, match="document type declaration"):
            marc.count_set_records(stream)

    def test_a_doctype_cut_by_a_part_boundary_is_refused(self, monkeypatch):
        content = a_set_file(prolog="<!-- a -->" + "<!DOCTYPE collection>").getvalue()
        monkeypatch.setattr(marc, "_SET_PART", content.index(b"<!DOCTYPE") + 4)
        with pytest.raises(marc.MarcError, match="document type declaration"):
            marc.count_set_records(io.BytesIO(content))

    def test_a_file_in_utf16_is_refused(self):
        content = f'<collection xmlns="{MARCXML}">{a_set_record("1")}</collection>'.encode("utf-16")
        with pytest.raises(marc.MarcError, match="UTF-8"):
            marc.count_set_records(io.BytesIO(content))

    def test_a_doctype_in_an_encoding_the_byte_scan_cannot_read_is_refused(self):
        """The scan is exact only for encodings that write markup as ASCII does; an EBCDIC
        doctype passes it, so the parser must refuse the encoding before it reads one."""
        doctype = '<!DOCTYPE collection [<!ENTITY e "x">]>'
        body = f'{doctype}<collection xmlns="{MARCXML}">{a_set_record("&e;")}</collection>'
        content = b'<?xml version="1.0" encoding="cp037"?>' + body.encode("cp037")
        with pytest.raises(marc.MarcError, match="not XML this reader can take"):
            marc.count_set_records(io.BytesIO(content))

    def test_a_file_that_is_neither_format_is_refused_naming_both(self):
        with pytest.raises(marc.MarcError, match="neither MARCXML nor ISO 2709"):
            marc.count_set_records(io.BytesIO(b"just some text"))

    def test_xml_that_does_not_parse_is_refused(self):
        with pytest.raises(marc.MarcError, match="not XML"):
            marc.count_set_records(io.BytesIO(f'<collection xmlns="{MARCXML}"><record>'.encode()))


@pytest.mark.property
class TestASetFileIsCountedOrRefusedByName:
    """`marc.count_set_records` streams a MARCXML set file through `_cut_records`, the byte
    door, and answers a count or a `MarcError`, and nothing else.

    Drawn from the upload property's own generator, so every shape an upload's door is
    held to reaches this one: a doctype after each prolog item, UTF-16, a nest at and past
    `xml_parse.MAX_DEPTH`, `WIDE` siblings, patches.
    """

    @given(document=MARC_DOCUMENTS)
    def test_it_answers_a_count_or_a_marc_error_inside_its_allocation_bound(self, document):
        """`answer_of` calls the door twice with one stream. The second call's sniff reads
        from where the first stopped and rewinds before it reads, so for a file that does
        not open as ISO 2709 both calls read the whole file from its start."""
        data = marc_document(document)
        got = answer_of(marc.count_set_records, io.BytesIO(data), answers=int, refuses=marc.MarcError)
        assert got.peak <= marc.ALLOCATION_FACTOR * len(data) + xml_parse.ALLOCATION_FLOOR
        if document.doctype_after is not None or document.utf16:
            assert got.refusal is not None
        if document.nest_depth > xml_parse.MAX_DEPTH - 2:
            assert got.refusal is not None
        if got.value is not None and not document.patches:
            extra = document.nest_depth or document.width
            assert got.value == len(document.records) + (1 if extra else 0)

    def test_the_generator_still_reaches_a_file_counted(self):
        witness(
            MARC_DOCUMENTS,
            lambda document: _set_count_of(document) is not None,
            reaches="a set file counted",
        )

    def test_the_generator_still_reaches_a_wide_record_counted(self):
        witness(
            MARC_DOCUMENTS,
            lambda document: document.width > 0 and _set_count_of(document) is not None,
            reaches="a record of `WIDE` empty siblings, counted",
        )


def _set_count_of(document: MarcDocument) -> int | None:
    """What `marc.count_set_records` counted of this file, or None where it refused it."""
    try:
        return marc.count_set_records(io.BytesIO(marc_document(document)))
    except marc.MarcError:
        return None
