"""How MARC21 spells a bibliographic value, and nothing about where it came from.

**A closed vocabulary with three readers.** `metadata._dnb_record` and
`metadata._k10plus_record` are two catalogue profiles and `marc._record` is a
third for a file somebody uploads; all three read the same fields and must not
drift. Before this module they could not share without one reaching past the
other's door: `marc.py` read 17 private names of `metadata.py` at 21 sites, the
only module to module private read in the backend.

**The membership test is one sentence: a rule about how MARC21 writes a value.**
What that value **means** once it is out of the serialisation is
`bibliographic.py`, which this module reads and does not own: an extent's page
count, whether a title is a placeholder, how a catalogue orders a personal name.
What a **source** does with a record, which profile refuses a volume slot and
which ranks a digitisation below a print, is `metadata.py`. What this app's own
records look like on the way **out**, and what an uploaded file is allowed to
cost, is `marc.py`.

**Six names, where a straight move would have published twenty two.** Two of
the six are the values: `Fields` is one record's datafields and `Subfields` is
one field's subfields, so a reader is a question asked of the thing that answers
it rather than a name a caller has to learn. The other four are `NAMESPACE`,
`RECORD_TAG`, `GND_PREFIX` and `is_component_part`, which is a free function
because it reads the leader to decide whether a record is worth parsing at all.
`marc.py` names five of the six. `Fields` carries the record node as well as
its datafields, because the leader and the control fields answer whether the
record is a book at all and a caller holding the two separately is a caller who
can pass one record's node beside another's fields.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Final
from xml.etree import ElementTree

import ddc
from authors import credited_name, join_authors
from bibliographic import (
    LANGUAGES,
    flip_catalogue_name,
    is_physical_book,
    split_title_statement,
    strip_isbd_punctuation,
)
from catalogue import AuthorityAssertion, Heading, Link, Subject
from enums import AuthorityScheme, ClassificationScheme, HeadingKind, LinkRelationship
from isbn import parse as parse_isbn

#: MARCXML's namespace, defined once for the reader and the writer.
#:
#: **One definition and not two.** `marc.py` writes this as the default
#: namespace on `<collection>` and reads records back through `RECORD_TAG`; a
#: reader and a writer disagreeing about it produce a file this app cannot read
#: back, and the round trip test would be the only thing that noticed.
NAMESPACE: Final = "http://www.loc.gov/MARC21/slim"

#: The qualified `record` element, which is the only qualified tag anybody
#: outside this module needs: everything below it is read here.
RECORD_TAG: Final = f"{{{NAMESPACE}}}record"

#: Every other element is read here, so the prefix stays private.
_MARC: Final = f"{{{NAMESPACE}}}"


#: The GND's code in MARC's `$0`, which is what says the identifier beside it
#: is a GND number rather than some other authority file's.
GND_PREFIX: Final = "(DE-588)"


#: Subject fields whose headings are authority controlled, in the order they
#: are read.
#:
#: **689 is the RSWK chain and restates what the others said**, so reading all
#: five double counts by design and the repeats are folded by `catalogue.Record`
#: rather than chosen between. Choosing would lose headings either way: measured
#: over 85 live records, 10 of the 13 600 fields carry a heading no other field
#: carries, and 3 of the 13 689 chains do.
_DNB_SUBJECT_TAGS: Final = ("650", "651", "655", "689", "600")

#: The vocabulary a subject field's second indicator names where it carries no
#: `$2`, as the MARC 21 bibliographic format defines the indicator on `600`,
#: `650`, `651` and `655`. `4` (source not specified) and `7` (source in `$2`)
#: name nothing here. `1` is `lcshac`, which the source code list now marks
#: deprecated for `cyac`: it is what LC's MODS writes and what
#: `metadata.py`'s MODS reader reads, so the two readers agree.
#:
#: **Read as given only on a record the Library of Congress catalogued**
#: (`_INDICATOR_TRUSTING_AGENCIES`), owner's ruling 2026-11-20, and elsewhere
#: only where a local copy confirms the heading (`_SUBDIVISION_FORMS`). Other catalogues
#: write the indicator wrongly: of 21 `650` fields with indicator `0` and no `$2`
#: in 150 live OENB records (2026-11-20), at least 10 were MeSH from Austrian
#: medical libraries, which an upload would store as LCSH classifications and
#: `sru.py` would republish as `$2 lcsh`.
#:
#: **`689` is left out because its second indicator is not a thesaurus**: it
#: numbers the heading inside an RSWK chain, so its `0` is the first link and
#: reading it here would file every chain's first heading under LCSH. A Library
#: of Congress record writes LCSH as `650 #0` with no `$2`: 117 of 117 LCSH
#: fields in 100 LC MARCXML records measured 2026-11-20.
#:
#: Keyed from one string rather than six literals, as `_LINK_RELATIONS` is
#: derived: an indicator `"2"` spelled at module level reads as the `$2` code to
#: `test_house_rules.py::TestOneReaderPerAmbiguousSubfield`.
_THESAURUS_TAGS: Final = frozenset({"600", "650", "651", "655"})
_VOCABULARY_BY_SECOND_INDICATOR: Final[dict[str, str]] = dict(
    zip("012356", ("lcsh", "lcshac", "mesh", "nal", "cash", "rvm"), strict=True)
)

#: The cataloguing agencies (`040 $a`) whose records' subject field second
#: indicator is read as `_VOCABULARY_BY_SECOND_INDICATOR` says. On any other
#: record the indicator counts only where a local copy confirms it
#: (`_SUBDIVISION_FORMS`).
_INDICATOR_TRUSTING_AGENCIES: Final = frozenset({"DLC"})

#: A `$0` that names its authority file, and the vocabulary code that file is,
#: matched at the start of the value with any URL scheme and `www.` removed.
#: Read where a field carries no `$2`, before the second indicator: a link to
#: an authority record says which vocabulary the heading is from, whatever the
#: indicator claims (owner's ruling 2026-11-20, option AC).
_VOCABULARY_BY_AUTHORITY_LINK: Final = (
    (GND_PREFIX, "gnd"),
    ("d-nb.info/gnd/", "gnd"),
    ("(DNLM)", "mesh"),
    ("id.nlm.nih.gov/mesh/", "mesh"),
    ("id.loc.gov/authorities/subjects/", "lcsh"),
    ("(IDREF)", "rameau"),
    ("idref.fr/", "rameau"),
    ("(OCoLC)fst", "fast"),
)


#: A `(vocabulary, label)` pair: the vocabulary a subject field's second
#: indicator names and the field's `$a`, put to that vocabulary's local copy.
type CopyQuestion = tuple[str, str]


def _capitalised(subdivisions: list[str]) -> bool:
    """Whether no subdivision opens lower case, as no LCSH subdivision does.
    A MeSH qualifier does (`history`), so this keeps a MeSH heading under
    indicator `0` from being confirmed by its main heading alone."""
    return not any(part.strip()[:1].islower() for part in subdivisions)


#: The vocabularies a second indicator may name on a record outside
#: `_INDICATOR_TRUSTING_AGENCIES`, each with the subdivision form a heading of
#: it takes. Such a field is that vocabulary only where `$a` is an exact
#: preferred label in its local copy and the subdivisions fit the form
#: (owner's ruling 2026-11-20, option AC). A vocabulary missing here is never
#: asked, so its indicator declares nothing: MeSH joins with its own form when
#: a MeSH copy exists.
_SUBDIVISION_FORMS: Final[dict[str, Callable[[list[str]], bool]]] = {"lcsh": _capitalised}

#: Trailing punctuation a question's label sheds, a final full stop included:
#: a MARC heading ends with one (`Psychology, Industrial.`) and a preferred
#: label does not.
_TRAILING_PUNCTUATION: Final = re.compile(r"[\s.,;:/=]+$")


#: The `$2` codes that say a field is asserting something other than a subject.
#:
#: **Only those two, and the omissions are the rule rather than a short list.**
#: A code this map does not name leaves `Heading.kind` null, and a null reads as
#: a subject, so `gnd` and `lcsh` are deliberately absent. `enums.HeadingKind`
#: says why writing the word costs something rather than merely being
#: redundant; `ck_classifications_kind` is what refuses it.
#:
#: **This is not a second `ClassificationScheme`.** It maps a code onto what the
#: record was doing, never onto a vocabulary: `gnd`, `gnd-content` and
#: `gnd-carrier` are all the GND, so all three still write `scheme=gnd`. Twelve
#: distinct `$2` codes turned up in one day's sampling of four catalogues
#: against a MARC source code list holding hundreds, and reading any of the rest
#: as a kind would be the crosswalk #134 refuses. `catalogue.Subject` carries
#: the code itself for anybody who wants to read it.
_KIND_BY_VOCABULARY: Final[dict[str, HeadingKind]] = {
    "gnd-content": HeadingKind.CONTENT,
    "gnd-carrier": HeadingKind.CARRIER,
}


#: MARC relator codes for somebody who wrote the thing. Translators (`trl`) and
#: editors (`edt`) arrive in the same field and must not become the author.
#:
#: **A `700` stating no role at all is not an author either, and that is a
#: measurement rather than a default.** 28 of 581 live `700` fields carry no
#: `$4`, measured 2026-09-06 over 624 records from the five MARC sources. The 9
#: distinct records pairing such a field with a `100` name an illustrator, a
#: translator or an editor in 7 of them and a co-author in 2, so admitting a
#: bare `700` trades a credit line that is short for one that is wrong. Where a
#: record credits nobody with writing it, `Fields.credited_names` still names
#: everybody the record names, which is the case that fallback exists for.
_AUTHOR_RELATORS: Final = ("aut", "cre")


#: MARC's non-sorting delimiters. A record brackets a leading article with
#: these so a catalogue can file `Die Deutschen und die USA` under D.
#:
#: **Two spellings of one convention, because the catalogues do not agree on
#: which characters to use.** The DNB writes U+0098 and U+009C, which is what
#: MARC21 specifies. ÖNB writes `<<` and `>>`, and writes U+0098 nowhere at
#: all. Measured over live 245 `$a` values on 2026-08-27: 21 of 189 DNB carry
#: U+0098 and 0 carry `<<`; 21 of 150 ÖNB carry `<<` and 0 carry U+0098;
#: K10plus carries neither in 200.
#:
#: **Stripped wherever they appear rather than only at the front**, which is
#: how the MARC characters were already treated and is also what the data
#: needs: 28 of the 111 bracketed runs in 21,760 live ÖNB subfields are not at
#: the start, because the same device marks a nobiliary particle inside a
#: personal name (`Einem, Gottfried <<von>>`). So this reaches `100 $a`, 21
#: occurrences, as well as `245 $a`, 52.
#:
#: **Safe to apply to every source rather than to ÖNB alone**, and that is a
#: measurement rather than a hope: `<<` and `>>` appear in 0 of 32,038 live DNB
#: subfields and 0 of 45,710 K10plus subfields. Scoping it to one parser would
#: mean `_marc_text` doing different things depending on who called it, which
#: is the invisible kind of rule this function exists to avoid.
_NON_SORTING: Final = ("\x98", "\x9c", "<<", ">>")


#: Where the qualifying information printed inside `020 $a` begins. The legacy
#: spelling of what subfield `$q` carries today.
#:
#: **A position rather than a vocabulary.** `$a` is the number followed by
#: optional qualifying information, and both the cataloguing that predates `$q`
#: and the UNIMARC 010 crosswalk parenthesise that information. So everything
#: from the first opener is the qualifier whatever it says: `(pbk.)`,
#: `(pbk. : alk. paper)` and the Greek for paperback are one shape and none of
#: them is a word this module knows. A list of binding words is the enumerating
#: guard `Fields.isbn` already refuses in as many words, one language at a time
#: forever.
#:
#: **This says where the number ends. It is not the whole of what qualifies**,
#: because a bracket that is not this one leaves the number where it is and
#: `_normalise_would_drop_an_alphanumeric` is what notices.
#:
#: **Three shapes it deliberately does not reach**, each of which would need a
#: rule about what may surround a number rather than about where the qualifier
#: starts: a trailer with no parenthesis, `9783161484100 pbk.`; a label in
#: front of the number, `ISBN 9783161484100`; and a second identifier in the
#: same subfield. MARC defines none of the three, and `tests/test_marc_fields.py`
#: has an arm for each, so widening the rule is a decision somebody takes rather
#: than one that happens.
_ISBN_QUALIFIER_OPENER: Final = "("


def _normalise_would_drop_an_alphanumeric(text: str) -> bool:
    """Whether `isbn.normalise` would silently delete a letter or digit here.

    **The other half of what qualifies an `020 $a`, and it is the half that
    does the damage.** `normalise` keeps ASCII alphanumerics and drops
    everything else, so a qualifier written in a bracket this module does not
    open leaves a **residue that parses**, and the entry then reads as one
    plainly stating that number. Measured 2026-09-30 on
    `9780441013593 <qualifier>` beside a record's own plain ISBN, where the
    qualifier is the Greek for "American edition":

    | bracket | without this test | with it |
    |---|---|---|
    | `( )` | the record's own number | unchanged |
    | `[ ]` | **the cross reference, claimed** | the record's own number |
    | full width `( )` | **the cross reference, claimed** | the record's own number |
    | lenticular | **the cross reference, claimed** | the record's own number |

    **The two properties are correlated, which is why an opener list would not
    have done.** Full width parentheses are what CJK cataloguing prints, and a
    CJK qualifier is exactly the kind whose characters `normalise` deletes. A
    list of brackets is an enumeration; this is the property that causes the
    harm.

    **What is left outside it is bounded rather than open.** For a residue to
    parse, the qualifier must contribute no ASCII alphanumeric at all, so the
    only shape this misses is a qualifier made entirely of ASCII punctuation,
    such as `[-]`, which deletes nothing from the number and carries no word.

    **What it newly calls qualified**, stated and not bounded: an `$a` carrying
    an alphanumeric `normalise` deletes **beside a complete ASCII number**, the
    shape `conformance/cases/isbn.json` pins as
    `parse-strips-a-trailing-non-ascii-digit`. Such an entry still states its
    number and is read when it is alone, and now loses to a sibling stating a
    plain one. An `$a` whose digits are **themselves** not ASCII states nothing,
    before this and after, because the deletion shortens the candidate past
    every length test.
    """
    return any(character.isalnum() and not character.isascii() for character in text)


def _isbn_parts(text: str) -> tuple[str, bool]:
    """`020 $a` cut at its qualifying information, and whether it carried any.

    One split read by both `020` readers, so where the number ends and where
    the qualifier begins cannot become two answers.
    """
    head, opener, _ = text.partition(_ISBN_QUALIFIER_OPENER)
    return head, bool(opener)


def _marc_text(raw: str | None) -> str:
    """One subfield's text, as a person would write it.

    Three repairs, all measured against the live DNB on 2026-08-24, and none
    needed under Dublin Core because that crosswalk had already done them.
    **All three are invisible in a terminal**, which is why they are done here
    for every subfield rather than field by field where somebody would
    eventually read a diff and see nothing wrong.

    * **The non-sorting delimiters are stripped**, in both the spellings
      `_NON_SORTING` lists. They are a filing device and not part of the title,
      and they carry through into whatever is stored: 28 of 85 live DNB records
      hold at least one, and one live ÖNB title in seven.
    * **Internal whitespace is collapsed.** MARC pads subfields, which
      `ClassificationIn.tidy_number` already says and already fixes for one
      column. `245 $a` on the reference record 9783446249974 reads
      `Reisen im  Licht der Sterne`, a real double space, where that record's
      own `776 $t` spells it with one.
    * **The text is normalised to NFC.** The DNB serves MARC21 decomposed and
      Dublin Core composed, so `Müller` arrives as `u` plus a combining
      diaeresis: 83 of the same 85 records are affected. It renders identically
      and compares unequal, which is enough to store two spellings of one
      author. `identity.fold_title` composes to NFC before it folds, so this is
      what keeps the second spelling out of the column rather than the only
      thing standing between it and a duplicate Book. Not enough to duplicate a
      classification: `uq_classifications_instance_scheme_number` is on `number`,
      which is digits in DDC and digits and hyphens in GND.
    """
    text = raw or ""
    for delimiter in _NON_SORTING:
        text = text.replace(delimiter, "")
    return " ".join(unicodedata.normalize("NFC", text).split())


def _fix_non_filing_space(title: str) -> str:
    """`L' étranger` becomes `L'étranger`.

    MARC records put the space after an elided article so that sorting can skip
    it. It is a filing device, not how the title is printed.
    """
    return re.sub(r"(\w')\s+(\w)", r"\1\2", title)


def _subject_kind(vocabulary: str | None) -> HeadingKind | None:
    """What a `$2` says the field asserts, or None where it says nothing this reads.

    Takes the lower cased code `Subfields.subject_vocabulary` already produced
    rather than the field, so the case folding is not spelled twice and this
    cannot be handed an `082` whose `$2` is a Dewey edition.
    """
    return _KIND_BY_VOCABULARY.get(vocabulary) if vocabulary else None


def _linked_vocabulary(value: str) -> str | None:
    """The vocabulary one `$0` names by its prefix (`_VOCABULARY_BY_AUTHORITY_LINK`), or None."""
    bare = value.strip().split("://", 1)[-1].removeprefix("www.")
    return next((code for marker, code in _VOCABULARY_BY_AUTHORITY_LINK if bare.startswith(marker)), None)


@dataclass(frozen=True, slots=True)
class _Indicator:
    """A field's second indicator, and what licenses reading it as a thesaurus:
    `trusted` where the record's agency is in `_INDICATOR_TRUSTING_AGENCIES`,
    else only the questions in `held`, which a local copy confirmed.
    `Fields` builds it, since only it sees `040`."""

    value: str
    trusted: bool
    held: frozenset[CopyQuestion]


class Subfields(dict[str, str]):
    """One MARC field's subfields: the first value per code, repeats kept.

    Indexing gives the first occurrence, because a scalar read wants one value
    and MARC writes the primary one first. `all()` gives every occurrence, and
    the reads below need it. **Remove it and every one of them goes quiet rather
    than failing**, which is why it is a type rather than a call at each site.

    * `082 $a` repeats. The DNB puts the Dewey number and its own Sachgruppe
      letter in one field, `$a=830 $a=B`, in 10 of 85 live records measured
      2026-08-24. Keeping the last value reads the number as `B`,
      `ddc.notation` refuses it, and the record stores no classification at all.
    * `$0` repeats wherever a heading is authority controlled. The DNB writes
      `(DE-588)118181505`, then `https://d-nb.info/gnd/118181505`, then
      `(DE-101)118181505`, so keeping the last takes one library's house number
      where the GND identifier is the point.
    * `$4` repeats where one person had two roles: `$4=edt $4=aut` is an editor
      who also wrote a chapter, and keeping the first drops them from the credit
      line. `_relator_codes` carries the count.

    A `dict[str, str]` subclass rather than `dict[str, list[str]]`, so the
    scalar reads elsewhere in this file keep working unchanged: repeats are the
    exception and `entry.get("a")` is the rule.
    """

    def __init__(self, pairs: Iterable[tuple[str, str]], indicator: _Indicator | None = None) -> None:
        repeats: dict[str, list[str]] = {}
        for code, value in pairs:
            repeats.setdefault(code, []).append(value)
        super().__init__({code: values[0] for code, values in repeats.items()})
        self._repeats = repeats
        self._indicator = indicator

    def all(self, code: str) -> list[str]:
        """Every value under one code, in the order the record wrote them."""
        return self._repeats.get(code, [])

    def stated_isbn(self) -> str | None:
        """The ISBN an `020` entry states, or None where `$a` states none.

        **Named for the tag, because the split is `020`'s.** A parenthesis in
        any other `$a` carries content: `300 $a 1 Online-Ressource (240 Seiten)`
        is where `bibliographic.pages_from_extent` finds the page count, and a
        cut at the opener would leave it nothing to read.

        **`isbn.parse` alone answers this by script rather than by rule**, and
        that is what this method exists to stop. Measured 2026-09-30 against
        `isbn.parse` with no cut: `9783161484100 (pbk.)` answers None and the
        same number qualified in Greek answers the ISBN. `isbn.normalise` keeps
        ASCII alphanumerics and drops the rest, so a Latin script qualifier
        survives into a candidate too long for any length test and a Greek one
        vanishes before one is applied. One catalogue convention, answered two
        ways by the alphabet the qualifier happens to be written in.

        **The cut stays here and not in `isbn.normalise`.** That function is
        mirrored in the browser and pinned against it case by case in
        `conformance/cases/isbn.json`, so widening it widens every caller of
        `isbn.parse`, a barcode scan and a manual entry box and a CSV cell
        among them, in one implementation of two. A qualifier is a fact about
        how a catalogue prints a subfield, not about what an ISBN is.

        **Where the cut leaves nothing, the whole subfield is read**, so a
        number written wholly inside parentheses is still stated. It is not a
        spelling MARC defines and nothing here has measured one, but reading
        `$a` whole is what this module did before the cut and losing an
        identifier is the harm the cut exists to stop.

        **What that costs, and it is a cost rather than a free preservation.**
        The entry is qualified, so it loses to a sibling stating a number
        **unqualified**. Where every sibling is qualified it wins on catalogue
        order, which is what this module did before the cut and is a worse
        answer than the rest of this rule would otherwise give. Kept because the
        spelling is undefined and the reversal is one line; the arm pins both
        halves.

        **No guard on the opener**, because there is nothing to guard: with no
        opener the head is the whole subfield, so the second call repeats the
        first. Enumerated over 1,559 texts, zero disagreements with a guarded
        form, which makes a guard a branch no test can distinguish.
        """
        whole = self.get("a", "")
        head, _ = _isbn_parts(whole)
        return parse_isbn(head) or parse_isbn(whole)

    def isbn_is_qualified(self) -> bool:
        """Whether an `020` entry qualifies its ISBN, in any of three ways.

        `$q` is the modern spelling, a parenthesis inside `$a` the legacy one,
        and a character `isbn.normalise` deletes is the one that has no
        spelling at all. All three say the same thing: the number is for one
        binding, one volume or one edition of what is catalogued.
        `Fields._isbn_entries` prefers entries stating none of them.

        **Reading `$q` alone would leave the legacy spelling counting as
        unqualified**, which is a hole rather than a gap once the number in
        front of it parses: `$a 9780441013593 (amerik. Original)` is a cross
        reference to another edition, exactly what the `$q` rule was bought to
        keep out of `claims_isbn`.

        **Reading the two spellings alone leaves the same hole one bracket
        over.** `_normalise_would_drop_an_alphanumeric` carries the measurement
        and the reason a list of brackets is the wrong shape of fix.
        """
        whole = self.get("a", "")
        return "q" in self or _isbn_parts(whole)[1] or _normalise_would_drop_an_alphanumeric(whole)

    def gnd_identifier(self) -> str | None:
        """The GND number a field's `$0` carries, or None if it carries none.

        Stored bare. `(DE-588)` is MARC naming the scheme, the scheme is already a
        column of its own, and keeping the prefix would let one heading arrive
        under two spellings that `uq_classifications_instance_scheme_number` cannot
        collapse.

        A record without one is ordinary rather than broken: 33 of 70 live 655
        fields and 21 of 73 live 100 fields carry no `(DE-588)` at all, measured
        over 85 records on 2026-08-24.

        **This searches every `$0` where `subject_identifier` takes the first, and
        the two are different questions rather than one rule spelled twice.** This
        one asks whether the field names a record in the GND, because the answer
        decides whether a `classifications` row is written and that row's `scheme`
        column is a closed four member set: a `(DE-101)` number filed under `gnd`
        would be an identifier that resolves to nothing. That one asks what the
        record gave as this heading's identifier, whatever file it is in, and takes
        the first because that is where every catalogue measured puts the authority
        file's own number.

        **It no longer discards what it refuses.** Before #134 a `$0` this returned
        None for was the end of that identifier: measured 2026-08-31, 27 of the 718
        live subject fields carrying a `$0` have no `(DE-588)`, and **11 of 11** on
        the National Library of Greece, whose every identifier is a
        `urn:nbn:gr:nlg:`. Those now reach `Subject.identifier` and only the
        classification row is still GND only.
        """
        for value in self.all("0"):
            if value.startswith(GND_PREFIX):
                return value[len(GND_PREFIX) :].strip() or None
        return None

    def subject_identifier(self) -> str | None:
        """The identifier a subject field's `$0` carries, whole, or None.

        **The first `$0` that has a value**, which is a measurement plus one shape
        the measurement could not see. Measured 2026-08-31 over 718 live subject
        fields carrying a `$0`, across the DNB, the OENB, the NLG and K10plus.

        Where a field carries a `(DE-588)` at all, it is the **first** of that
        field's `$0` values, **691 of 691**: the DNB writes `(DE-588)`, then a
        `d-nb.info` URL, then its own `(DE-101)` house number, and K10plus writes
        `(DE-588)`, then `(DE-627)`, then `(DE-576)`. The house numbers and the URL
        always follow, so taking the first never takes a duplicate standing in front
        of the authority number. The other **27** fields carry exactly one `$0` each
        and no `(DE-588)`: `(DE-101)` beside `$2 gatbeg` on the DNB, `(AT-FHV)` and
        `(AT-VLB)` on the OENB, `urn:nbn:gr:nlg:` on the NLG, `(OCoLC)fst` on
        K10plus. So a prefix list has nothing to do here, and it would be the
        enumerating guard this repository keeps paying for.

        **An empty value is skipped, and "691 of 691" is not the reason.** That
        figure counts values **as served**, and says nothing about an element with
        no text standing in front of them, because an empty `$0` is not something a
        catalogue writes: it is what `_marc_text` makes of `<subfield code="0"/>`,
        turning a childless element into `""`. Recounted on the same sample for
        this: **0 of the 718** fields carry an empty `$0` anywhere, so the
        measurement could not have shown the trap and did not.

        `values[0] or None` therefore answered None on a field whose second `$0`
        held the number, where `gnd_identifier` scanned past the empty one and
        found it. Two readers of one subfield disagreeing about whether the field
        has an identifier at all is worse than either answer alone.

        **Whole, prefix included, where `gnd_identifier` strips it.** The prefix is
        not a duplicate of `$2`: `$2 gatbeg` arrives with `$0 (DE-101)1010008188`,
        naming the DNB's genre list and the DNB's own file, which are two answers.
        Strip it and the number resolves to nothing.
        """
        return next((value for value in self.all("0") if value), None)

    def subject_vocabulary(self, tag: str) -> str | None:
        """The vocabulary a subject field's `$2` names, lower cased; failing a
        `$2`, the one a `$0` prefix names (`_VOCABULARY_BY_AUTHORITY_LINK`);
        failing that, the one its second indicator names
        (`_VOCABULARY_BY_SECOND_INDICATOR`) on a Library of Congress record, or
        elsewhere where a local copy confirmed it (`copy_question`); or None.

        **`tag` is taken and checked, and that is the rule rather than a
        parameter.** `$2` does not mean the same thing on every field: on `082` it
        is the Dewey **edition**, which the three MARC fixtures in
        `tests/test_metadata.py` spell `23sdnb`, `22/ger` and `21`, so a caller
        handing this an `082` would record a vocabulary called "21". Nothing about
        the subfield says which it is; only the field does.

        **This used to be enforced by a comment and it was not enforced.** The
        docstring said "read on a subject field only" and cited a house rule as the
        pin, but that rule counted **readers of the subfield** and never saw which
        field was passed, so `fields["082"][0].subject_vocabulary()` with no tag was legal, was
        exactly the failure described, and left the guard green. The check is now
        the signature, which no source scan can be evaded past, and the house rule
        is left the one job it can actually do: see
        `test_house_rules.py::TestOneReaderPerAmbiguousSubfield`.

        `_DNB_SUBJECT_TAGS` is the membership test rather than a second list, so
        adding a tag there admits it here in the same edit. A tag outside it raises,
        because no live path can reach that: `Fields.controlled_subjects` iterates that tuple
        and the other two callers pass `"650"` as a literal. It is a guard against the
        next edit, not against a record.

        **Lower cased, and the reason is `marc._extra_headings` rather than the
        catalogues.** That function tests `== "lcsh"` to decide whether an uploaded
        `650` becomes an LCSH heading, so an uploaded file writing `$2 LCSH` loses
        every one of them, silently, with the record otherwise intact. The
        catalogues measured do **not** motivate it: 0 of the twelve codes seen on
        2026-08-31 appeared in two cases, and the two upper case ones are each
        written by one catalogue only, `VLK` by the OENB and `DLC` by K10plus. So
        the folding is protecting an equality comparison in this repository, not
        reconciling two spellings anybody has served.
        """
        if tag not in _DNB_SUBJECT_TAGS:
            raise ValueError(f"$2 is not a subject vocabulary on MARC {tag}")
        value = self.get("2")
        if value:
            return value.lower()
        return self._linked_vocabulary() or self._indicated_vocabulary(tag)

    def heading_label(self) -> str:
        """`$a` in a preferred label's form: trailing punctuation and the
        closing full stop removed, so `Psychology, Industrial.` reads
        `Psychology, Industrial`.

        **One form for the question and the stored LCSH number**
        (`marc._extra_headings`). Two forms would confirm a heading against a
        copy's label and then store one that equals no label of that copy, nor,
        for a heading with no subdivision, the one the Library of Congress
        catalogue sends for the same book, so `Record` would keep both.
        Migration `c2015421927e` put the rows stored before into this form.
        """
        return _TRAILING_PUNCTUATION.sub("", self.get("a", "").strip())

    def copy_question(self, tag: str) -> CopyQuestion | None:
        """What this field asks a local copy before its second indicator counts,
        or None where the indicator is trusted, names no vocabulary
        `_SUBDIVISION_FORMS` holds, or the subdivisions do not fit its form.

        Asked whatever `$2` or `$0` say, since this cannot read `$2` without
        becoming a second reader of it: the answer is consulted only where
        neither decides, so an extra question costs a label in one query.
        """
        named = self._untrusted_indicator(tag)
        if named is None or named not in _SUBDIVISION_FORMS:
            return None
        label = self.heading_label()
        if not label or not _SUBDIVISION_FORMS[named](self._subdivisions()):
            return None
        return (named, label)

    def _linked_vocabulary(self) -> str | None:
        """The vocabulary the first `$0` naming one names, or None."""
        return next((code for value in self.all("0") if (code := _linked_vocabulary(value))), None)

    def _indicated_vocabulary(self, tag: str) -> str | None:
        """The second indicator's vocabulary where it is trusted or confirmed."""
        indicator = self._indicator
        if indicator is None or tag not in _THESAURUS_TAGS:
            return None
        if indicator.trusted:
            return _VOCABULARY_BY_SECOND_INDICATOR.get(indicator.value)
        question = self.copy_question(tag)
        return question[0] if question in indicator.held else None

    def _untrusted_indicator(self, tag: str) -> str | None:
        """The vocabulary the second indicator names on a thesaurus tag of a
        record whose agency is not trusted, or None."""
        indicator = self._indicator
        if indicator is None or indicator.trusted or tag not in _THESAURUS_TAGS:
            return None
        return _VOCABULARY_BY_SECOND_INDICATOR.get(indicator.value)

    def _subdivisions(self) -> list[str]:
        """Every heading part after the first `$a`: the OENB's GBV import
        repeats `$a` for a subdivision where others write `$x`."""
        return self.all("a")[1:] + [value for code in "bvxyz" for value in self.all(code)]

    def _relator_codes(self) -> list[str]:
        """Every role one `100` or `700` states, as bare relator codes.

        **Every `$4` rather than the first, because one field states more than one
        role.** 2 of the same 581 live `700` fields read `$4=edt $4=aut`, and the
        first value is the one that is not an author, so reading `entry["4"]` alone
        dropped somebody the record credits with writing the book.

        **A relator URI is the same statement in a different spelling.** The NLG and
        the ÖNB write `http://id.loc.gov/vocabulary/relators/aut` where the rest
        write `aut`: 19 of the 581 `700` fields carry one. **The last path segment
        of any `$4` is taken, whatever vocabulary it names**, rather than one stem
        matched: `$4` is defined as a relator, so its final segment is a relator
        code, and a list of stems is the enumeration this would otherwise become.

        **That arm moved no credit line in the sample, and it is not decoration.**
        Every ÖNB `700` spelling a relator as a URI writes the bare code beside it,
        and the one `700` whose only relator is a URI says `trl`, which is still
        refused. What it changes is why: without it a URI is refused for not being
        in `_AUTHOR_RELATORS` rather than for what it says, so the rule reads as a
        role test and behaves as a spelling test. The NLG writes a URI as the only
        relator on a `100` in 2 of the 44 records read from it, and which tag that
        lands on is a matter of which record was asked for.
        """
        return [value.rsplit("/", 1)[-1].strip().lower() for value in self.all("4")]


#: MARC leader/07, the bibliographic level, for a record that is part of
#: something else rather than a thing on a shelf: `a` is a monographic
#: component part and `b` a serial component part.
#:
#: **These two, because these are the levels the sample actually held.** The 280
#: records measured on 2026-08-27 carried `a` (155), `m` (122) and `c` (3), so
#: `b` is here on the MARC definition rather than on evidence and nothing else
#: is here at all. A later live page turned up one `s`, a serial, which is
#: neither a component part nor a book: it is **not** refused, because refusing
#: serials is a decision about what this app catalogues rather than a correction
#: to this one, and widening a frozenset is the quietest possible place to take
#: a decision like that.
#:
#: **Over half of what an ÖNB title search returns is one of these**, and
#: nothing already here catches them. Measured over 8 title searches on
#: 2026-08-27, 280 records: 155 (55.4%) are level `a`, journal articles and
#: book chapters with a 773 host item entry and usually no 300 extent at all.
#: `is_physical_book` tests the extent for an online form and the title for a
#: volume slot, and an absent extent passes both, so every one of the 155 would
#: have reached the picker as a book.
#:
#: **The leader decides rather than the 773**, and the difference was measured
#: on the same 280 records: the leader catches 155 of 155 and loses **0** of
#: the 122 monographs, where refusing anything carrying a 773 catches the same
#: 155 and loses 3 monographs that carry a host entry legitimately.
_COMPONENT_PART_LEVELS: Final = frozenset({"a", "b"})


def is_component_part(record: ElementTree.Element) -> bool:
    """Whether this MARC record describes an article or a chapter.

    Reads the leader off the record node, because `Fields` maps `datafield` only
    and the leader is neither a datafield nor a controlfield. A free function
    rather than a method, because `metadata._marc_nodes` asks this to decide
    which nodes are worth parsing at all: building a `Fields` first would parse
    every datafield of every record it is about to drop.

    A leader shorter than eight characters is not a component part. A truncated
    leader is a broken record rather than an article, and the fields below
    decide it on their own merits.
    """
    leader = record.findtext(f"{_MARC}leader") or ""
    return len(leader) > 7 and leader[7] in _COMPONENT_PART_LEVELS


#: MARC's own codes for the two things `bibliographic._NOT_A_BOOK` refuses in prose, so that
#: no MARC source needs prose in any language.
#:
#: **The languages are an open set and the schemas are not**, which is the whole
#: argument. `bibliographic._NOT_A_BOOK` is written in German and English, so a Czech online
#: resource reached a shelf (#124) and a French one would have. Lengthening the
#: alternation buys one language at a time forever; these three sets are closed,
#: published, and say the same two things the alternation says.
#:
#: Measured over 2,605 live MARC records on 2026-09-03, from ISBN lookups and
#: title searches across the four MARC sources `targets.SEEDED` held that day,
#: which is five now: **65 describe something that is
#: not a physical book and `bibliographic._NOT_A_BOOK` passes every one**, and **0** are
#: refused by `bibliographic._NOT_A_BOOK` and passed here, so nothing the prose caught is
#: given up.
#:
#: **The language framing predicts 20 of that 65 and no more.** 43 carry no
#: `300 $a` at all, so no extent rule in any language reaches them. 2 carry an
#: extent that counts pages, `XVIII, 222 Seiten` and `24, 358 Seiten, 5
#: ungezählte Seiten Tafeln`, because they are online resources quoting the
#: **printed original's** collation, and an extent rule cannot refuse those
#: without refusing books. The remaining **20** are the ones a longer alternation
#: could have caught, and catching them would have needed `CD-ROM`, `Track`,
#: `Schallplatte`, `Tonie-Figur` and `E-BOOK`, none of which is a language this
#: rule was missing: `CD-ROM` is absent from `bibliographic._DISC_FORMS` in English too.
#:
#: Each code but `k` is one of the two halves rather than a widening:
#:
#: | set | codes | what it is the code for |
#: |---|---|---|
#: | 007/00 | `c` | an electronic resource, `bibliographic._ONLINE_FORMS` |
#: | 007/00 | `s`, `v` | a sound recording and a videorecording, `bibliographic._DISC_FORMS` |
#: | leader/06 | `m` | a computer file, `bibliographic._ONLINE_FORMS` |
#: | leader/06 | `i`, `j`, `g` | sound recordings and projected media, `bibliographic._DISC_FORMS` |
#: | leader/06 | `k` | a two dimensional nonprojectable graphic: a photograph, a print, a poster |
#: | 008/23 | `o`, `q`, `s` | online, direct electronic and electronic |
#:
#: **The 008/23 row is not load bearing today and is kept anyway**, which is the
#: reason `metadata._marc_nodes` gives for keeping a component part filter that catches
#: nothing at that source: measured over the same 2,605 records, it refuses **0**
#: that the 007 and the leader do not already refuse. It stays because `007` is
#: optional and 195 of those 2,605 carry none, so a catalogue that codes the form
#: of item and omits the carrier is ordinary MARC that this sample happens not to
#: hold. `s` has never been observed here at all and is in the set on MARC's
#: definition, like `b` at `_COMPONENT_PART_LEVELS`.
#:
#: **`k` is the one row that is not a half of the prose rule.** It is the
#: owner's ruling that a photograph is not a book (#593), taken because the ÖNB
#: answers a title search with Erich Lessing's film set photographs: 29 records
#: for "zorba the greek" on 2026-10-17, leader/06 `k` and `007 kv`, which merged
#: into 14 result rows. No prose rule names a photograph, so before this row
#: nothing refused them.
#:
#: **What is deliberately not here**: every other leader/06. Of those 2,605, 35
#: carried a leader/06 outside `g`, `i`, `j` and `m`: 20 graphics, which `k` now
#: refuses, **12 notated music**, 2 maps and 1 three dimensional object. The
#: music is why the rest is not one decision: `Gabriel Fauré, Catalogue des
#: œuvres`, `LII, 496 Seiten`, is a book K10plus files as music, and `1 Partitur
#: (101 Seiten)` is a printed score somebody may well shelve. Whether this app
#: takes printed scores, maps or objects is a decision about what it catalogues
#: rather than a correction to this rule, which is the reason
#: `_COMPONENT_PART_LEVELS` gives for not refusing serials, and widening a
#: frozenset is the quietest possible place to take one. The owner took it for
#: `k` and has not taken it for `c`, `d`, `e`, `f` or `r`.
_NOT_A_BOOK_CARRIERS: Final = frozenset({"c", "s", "v"})
_NOT_A_BOOK_RECORD_TYPES: Final = frozenset({"g", "i", "j", "k", "m"})
_NOT_A_BOOK_FORMS_OF_ITEM: Final = frozenset({"o", "q", "s"})


#: MARC 007/00 for text. A record carrying one is a text whatever else it also
#: carries, which is the clause the ÖNB's digitisations turn on.
_TEXT_CARRIER: Final = "t"


#: leader/06 and 008/23, the two fixed positions read below. Named because a
#: bare `6` and `23` in an index expression say nothing about which of MARC's
#: forty positions is meant.
_RECORD_TYPE_POSITION: Final = 6
_FORM_OF_ITEM_POSITION: Final = 23


def _coded_as(value: str, position: int, codes: frozenset[str]) -> bool:
    """Whether a fixed length field carries one of `codes` at `position`.

    False for a field too short to have the position, which is the rule
    `_marc_carrier_is_book` states for the leader and the 008 alike.
    """
    return len(value) > position and value[position] in codes


def _marc_carrier_is_book(record: ElementTree.Element) -> bool:
    """Whether this record's own codes say it is a thing on a shelf.

    Reads the leader and the control fields off the record node, because
    `Fields` maps `datafield` only and neither of these is one. That is
    `is_component_part`'s reason and it now has seven callers rather than the
    one that argued against widening the field map; see that function.

    **A field too short to index decides nothing**, which is the rule
    `is_component_part` already applies to the leader, and a stronger one here
    because two of the three fields are read at a fixed offset. A truncated
    leader or a short `008` is a broken record rather than a disc, and the
    prose test and the fields below decide it on their own merits. `007` is
    read by prefix rather than by offset, so an empty one yields `""` and
    matches nothing.

    **Every `007`, and a text one wins.** The field is repeatable, one per
    carrier, and 48 of the 2,605 records measured carry two: `cr` beside `tu`.
    Refusing on any electronic `007` refuses all 48, and they are **real books**:
    every one is an Austrian Books Online record (`856 $x ONB-ABO $3 Volltext`)
    for a 19th century print the ÖNB holds, with the print's imprint in the 264
    and its collation in the 300. Their `008/23` is blank or `#` on all 48, which
    is MARC's own answer that the **item** is not electronic; the `cr` describes
    the scan beside it. So a `tu` is decisive and this reads all of them rather
    than the first, which would have passed or refused whichever the cataloguer
    happened to write first.

    **It rescues from the 007 test only**, which the shape of this function
    states and its prose did not: the leader and the 008 have returned already,
    so a `tu` does not outrank either. That is deliberate rather than
    incidental, because a text carrier beside a projected medium leader is a
    record contradicting itself, where a text carrier beside an electronic one
    is a digitisation describing two things truthfully. It also costs nothing on
    the evidence: all 48 carry leader/06 `a` and an 008/23 that is blank or `#`,
    so none of them reaches the question.

    That was the first draft of this function and a critic caught it. It is the
    shape CLAUDE.md names: a replacement better in the dimension it was designed
    for and silently weaker in one nobody re-checked.

    The other worry, a printed book with an accompanying CD-ROM, does not need
    this clause and would not have been saved by it: accompanying material goes
    in `300 $e`, and both records in the sample that carry one (`1 CD`,
    `Zsfassung + 1 CD-ROM`) carry `007 tu` and nothing else.
    """
    leader = record.findtext(f"{_MARC}leader") or ""
    if _coded_as(leader, _RECORD_TYPE_POSITION, _NOT_A_BOOK_RECORD_TYPES):
        return False

    carriers = _carriers_unless_008_refuses(record)
    if carriers is None:
        return False

    # **A record that declares a text carrier is a text**, whatever other `007`
    # it also carries. Not whatever else it declares: the 008 and the leader have
    # returned already, above, and a `tu` does not outrank either. See the two
    # 007 note in the docstring for why that asymmetry is deliberate, and for the
    # measurement that it costs nothing, 0 of the 1,484 records carrying a text
    # 007 also carry a refusing leader/06 or 008/23. Without this clause the 48
    # Austrian Books Online records are refused, and they are real prints.
    return _TEXT_CARRIER in carriers or not any(carrier in _NOT_A_BOOK_CARRIERS for carrier in carriers)


def _carriers_unless_008_refuses(record: ElementTree.Element) -> list[str] | None:
    """The first character of every `007`, or None where the `008`'s form of
    item says the record is not a book, for `_marc_carrier_is_book`."""
    carriers: list[str] = []
    for control in record.findall(f"{_MARC}controlfield"):
        # `control.text` and never `_marc_text`, which collapses whitespace.
        # A control field is fixed length and its blanks are data. Measured over
        # 2,605 live records, every one of which carries an 008, and counted in
        # **records** rather than in distinct values, which is where the first
        # three versions of this comment went wrong: `_marc_text` alters the 008
        # of 2,043 of them (78.4%) and moves what sits at position 23 on 1,859.
        # So a rule reading this field through the subfield reader refuses 31
        # records where it should refuse 854, and says nothing about it. 5 more
        # collapse below 24 characters, which the length test below turns into a
        # pass rather than an `IndexError`.
        value = control.text or ""
        tag = control.get("tag")
        if tag == "007":
            carriers.append(value[:1])
        elif tag == "008" and _coded_as(value, _FORM_OF_ITEM_POSITION, _NOT_A_BOOK_FORMS_OF_ITEM):
            return None
    return carriers


#: `856`'s second indicator, where it states a relation. Blank and `8` do not.
#:
#: Derived from `LinkRelationship`'s declaration order, which is MARC's `0`,
#: `1`, `2`, rather than spelled: a literal `"2"` in this module is a reader of
#: the ambiguous subfield as far as
#: `test_house_rules.py::TestOneReaderPerAmbiguousSubfield` can tell.
_LINK_RELATIONS: Final[dict[str, LinkRelationship]] = {
    str(position): relation for position, relation in enumerate(LinkRelationship)
}


def _field_links(datafield: ElementTree.Element) -> list[Link]:
    """One `856` field's links, one per `$u` that `Link.of` accepts, repeats kept.

    Every link carries the field's text and its relation; `Fields.online_links`
    says which text and drops the repeats across fields.
    """
    entry = Subfields(
        (subfield.get("code") or "", _marc_text(subfield.text))
        for subfield in datafield.findall(f"{_MARC}subfield")
    )
    label = entry.get("y") or entry.get("3") or entry.get("z") or None
    relation = _LINK_RELATIONS.get(datafield.get("ind2") or " ")
    return [link for url in entry.all("u") if (link := Link.of(url, label, relation)) is not None]


def _credited_as(entry: Subfields) -> str:
    """The name an author field's `$a` is credited as, or "" where it credits nobody.

    Empty for a field with no `$a` and for one `credited_name` trims to nothing.
    """
    return credited_name(flip_catalogue_name(entry["a"])) if entry.get("a") else ""


def _names_a_creator(entry: Subfields) -> bool:
    """Whether a `700` names a person who wrote something, rather than a work or a bystander.

    `t` marks an added entry for a *work*, not a person: the row exists to link
    the original title, and its name is the original author's.
    """
    return "t" not in entry and any(code in _AUTHOR_RELATORS for code in entry._relator_codes())


def _subfields(datafield: ElementTree.Element, indicator: _Indicator | None = None) -> Subfields:
    """One datafield node's subfields, in record order."""
    return Subfields(
        (
            (subfield.get("code") or "", _marc_text(subfield.text))
            for subfield in datafield.findall(f"{_MARC}subfield")
        ),
        indicator,
    )


def _trusts_the_thesaurus_indicator(record: ElementTree.Element) -> bool:
    """Whether the record's cataloguing agency, its first `040 $a`, is one whose
    subject field second indicator names a thesaurus (`_INDICATOR_TRUSTING_AGENCIES`)."""
    agency = record.find(f"{_MARC}datafield[@tag='040']")
    return agency is not None and (_subfields(agency).get("a") or "").strip() in _INDICATOR_TRUSTING_AGENCIES


#: The subfields of a `505` that hold its text: the note whole, or its
#: numbering, titles and statements of responsibility. `$u` is a link and `$6`
#: and `$8` are linkage, which no reader of the note wants.
_CONTENTS_CODES: Final = frozenset({"a", "g", "t", "r"})


class Fields:
    """One MARC record's datafields, and every question this app asks of them.

    **Built from the record node and keeps it**, because the leader and the
    control fields answer whether the record is a book at all and this map holds
    `datafield` only. Holding the two apart is how a caller ends up asking one
    record's node about another record's fields: `describes_a_book` needed all
    three of a node, a field map and a title until they lived here.

    `held` is the questions a local copy confirmed (`copy_questions`), handed
    in rather than looked up: this layer reads no database. Empty, a second
    indicator counts on a Library of Congress record only.
    """

    def __init__(self, record: ElementTree.Element, held: frozenset[CopyQuestion] = frozenset()) -> None:
        self._record = record
        trusted = _trusts_the_thesaurus_indicator(record)
        fields: dict[str, list[Subfields]] = {}
        for datafield in record.findall(f"{_MARC}datafield"):
            tag = datafield.get("tag")
            if tag is None:
                continue
            indicator = _Indicator(datafield.get("ind2") or " ", trusted, held)
            fields.setdefault(tag, []).append(_subfields(datafield, indicator))
        self._fields = fields

    def copy_questions(self) -> set[CopyQuestion]:
        """Every question this record's subject fields put to a local copy
        (`Subfields.copy_question`), for the caller to answer in one batch."""
        return {
            question
            for tag in _THESAURUS_TAGS
            for entry in self.get(tag)
            if (question := entry.copy_question(tag)) is not None
        }

    def get(self, tag: str) -> list[Subfields]:
        """Every occurrence of one tag, in the order the record wrote them.

        Empty where the record has none, so a reader is a loop rather than a
        loop and a default. `marc.py` reads `050` and `650` through this for the
        two schemes no catalogue here sends.
        """
        return self._fields.get(tag, [])

    def online_links(self) -> list[Link]:
        """Every `856 $u` as a link, in record order, repeats and refusals dropped.

        **Every `$u`, not the first.** The field repeats and so does `$u`
        within it (mirrors of one resource); each is its own link carrying the
        field's text. The text is `$y`, MARC's link text, then `$3`, the
        materials it covers (`Inhaltsverzeichnis`), then `$z`, a public note:
        Koha's order, and never derived from the URL. The second indicator is
        the relation (`_LINK_RELATIONS`); anything else there is no statement.

        Read off the node rather than `get`, because `Subfields` exposes no
        indicator: it keeps the second one for `subject_vocabulary` and
        `copy_question` alone.
        """
        links: list[Link] = []
        seen: set[str] = set()
        for datafield in self._record.findall(f"{_MARC}datafield"):
            if datafield.get("tag") != "856":
                continue
            for link in _field_links(datafield):
                if link.url not in seen:
                    seen.add(link.url)
                    links.append(link)
        return links

    def title_statement(self) -> tuple[str, str | None, str | None, float | None]:
        """The 245 field as title, subtitle, series name and series number.

        **The field is picked here rather than by each caller.** All three MARC
        profiles wanted the first 245 and an empty field where there is none, and
        spelling that at each call site is three chances to write the fallback
        differently.

        `$n` and `$p` are the part designation and part title, which is how a
        catalogue records a numbered volume: `$a=Harry Potter`, `$n=[1]`,
        `$p=Harry Potter and the philosopher's stone`. The part title is the book
        somebody is holding, so it becomes the title, and the collective title
        becomes the series. Without this the whole series is catalogued seven
        times under one name.

        **A subfield that was never split gets split here.** An older record puts
        the whole statement in one subfield, subtitle and statement of
        responsibility and all: DNB record 900329866 (ISBN 9783442002009) reads
        `$p=Der Zinker : Kriminalroman / [aus d. Engl. übertr. von Gregor
        Müller]`. Taking it whole puts a translator credit in the title, which is
        what the Dublin Core parser existed to prevent, so where MARC supplied no
        `$b` the title goes through the same splitter. Only where there is no
        `$b`: a record that did subfield itself has already answered this
        question, and a title with a colon in it is then the title.
        """
        entry = (self.get("245") or [Subfields(())])[0]
        main = strip_isbd_punctuation(entry.get("a", ""))
        part_title = strip_isbd_punctuation(entry.get("p", ""))
        subtitle = strip_isbd_punctuation(entry.get("b", "")) or None

        series_name: str | None = None
        series_index: float | None = None
        if part_title:
            series_name = main or None
            number = re.search(r"\d+", entry.get("n", ""))
            series_index = float(number.group()) if number else None
            title = part_title
        else:
            title = main

        if subtitle is None:
            title, subtitle = split_title_statement(title)

        return _fix_non_filing_space(title), subtitle, series_name, series_index

    def describes_a_book(self, title: str | None) -> bool:
        """The whole refusal for a MARC source: the codes, then the prose.

        **The one door.** Every MARC parse path asks this and none asks
        `bibliographic.is_physical_book` directly, so a source added later gets
        the carrier test by construction rather than by remembering to add it.
        `tests/test_metadata.py::TestTheCarrierTestIsTheOnlyWayIn` is what keeps
        that true.

        **Named for the record and not for the rule underneath it, because the
        two are different questions and one of them is guarded by name.**
        `tests/test_bibliographic.py::TestTheProseRuleIsReachedOnlyThroughACarrierAwareDoor`
        counts callers of `is_physical_book` by the name at the call site, so a
        method of that name here makes every caller of **this** look like a
        caller of **that**, and the guard reports three doors that are not doors.
        Measured: it did, on the first draft of this module.

        Both halves, because neither subsumes the other. The codes reach the 43
        records that state no extent; the prose reaches a record whose catalogue
        coded it wrongly, which the DNB does, writing `338 $a Band` on three
        records whose 007, 008 and extent all say online.
        """
        return _marc_carrier_is_book(self._record) and is_physical_book(self.extent(), title)

    def controlled_subjects(self) -> tuple[list[Subject], list[Heading]]:
        """The controlled subject headings, as plain subjects and as GND rows.

        **A subject heading never enters the DDC path**, and that is load bearing
        rather than tidy. `ddc.parse_heading` accepts any three digit token, so
        "100 Jahre Bauhaus" as a 650 heading would be stored as DDC 100 and
        suggest the Philosophy tag. Dublin Core made that unreachable by accident,
        because `dc:subject` carried only Sachgruppen; MARC puts free text and
        Dewey in different fields, so the rule is now structural: 082 is the only
        field this module hands to `ddc`, and the headings here are GND or nothing.

        **The GND number is the half that does not move**, the way a Dewey number
        is: `(DE-588)4203576-4` names one heading whatever a record captions it.
        Unlike Dewey that is untested here rather than measured, every caption
        being German. It is stored bare, under its own
        scheme, with the heading text as the caption.

        **Repeats are not folded here, and they used to be.** A record restates
        itself: 689 repeats the 600, 650 and 651 headings it was built from, so the
        reference record 9783446249974 names Stevenson, Samoainseln and Schatz
        twice each. `Record` folds both collections at construction, keeping the
        first of each, which is what this function used to do with two dictionaries
        of its own. Deleting them is the point of the seam being typed: the rule has
        one owner, and the next source added inherits it rather than copying it.

        **`$2` and `$0` are read since #134. What a `$2` decides is the kind, never
        the scheme.** A subject carries the vocabulary the record declared and the
        identifier it gave, whatever file that identifier is in. What decides
        whether a `classifications` row is written at all is still
        `Subfields.gnd_identifier` alone, because that table's `scheme` is a closed four member set and a `$2`
        naming the Greek national authority file is not one of its members. So the
        Greek `651` that prompted the ticket keeps its label **and** its
        `urn:nbn:gr:nlg:` identifier, and still writes no heading. Storing it is
        #143.

        **The `$2` does decide `Heading.kind`, and that is what stops a disc being
        a subject.** `655 $2 gnd-carrier $0 (DE-588)4139307-7 $a CD-ROM` carries a
        GND number like any other, so it became a heading about what the book is
        about. It is still a heading and still `scheme=gnd`, because the number is
        a GND number and resolves as one; what changed is that it now says it is a
        carrier. Refusing the field instead was the obvious fix and is wrong: the
        same vocabulary carries `Fiktionale Darstellung`, which is why `655` is on
        the tag list at all, and it is stored nowhere else.

        **Which is why nothing here maps a `$2` onto a scheme.** Twelve distinct
        codes turned up in one day's sampling of four catalogues and the MARC source
        code list holds hundreds; a table from those to `ClassificationScheme` is a
        crosswalk, and #134 refuses one in as many words. `catalogue.Subject` lists
        the twelve.

        **Two catalogues through this one parser disagree about which tag
        declares.** Measured 2026-08-31: the DNB's `650` declares `gnd` on 130 of
        134 while the OENB's declares nothing by `$2` on 17 of 29, and both arrive here
        through `metadata._dnb_record`. That is the whole argument for reading the subfield
        rather than inferring from the tag, and it is made entirely of fields this
        function actually sees. Where no `$2` does, a `$0` prefix or the second
        indicator may supply the code (`Subfields.subject_vocabulary`).

        **K10plus is the sharper illustration and is not the evidence.** Its `689`
        declares `gnd` on all 113 and its `650` on 3 of 133 by `$2`, an exact mirror of the
        DNB. But `metadata._k10plus_record` reads `650` alone and never calls this, so those
        113 fields reach no reader in this app: quoting them here would rest a rule
        on data nothing reads.
        """
        subjects: list[Subject] = []
        headings: list[Heading] = []
        for tag in _DNB_SUBJECT_TAGS:
            for entry in self.get(tag):
                heading = strip_isbd_punctuation(entry.get("a", ""))
                if not heading:
                    continue
                vocabulary = entry.subject_vocabulary(tag)
                subjects.append(Subject(heading, vocabulary, entry.subject_identifier()))
                number = entry.gnd_identifier()
                if number is not None:
                    headings.append(
                        Heading(
                            ClassificationScheme.GND,
                            number,
                            heading,
                            _subject_kind(vocabulary),
                        )
                    )
        return subjects, headings

    def _isbn_entries(self) -> list[Subfields]:
        """The 020 entries that identify this record's own book.

        **Entries that state a number and qualify it in no way, where a record
        has any, and all of them where it has none.** One rule, read by
        `claims_isbn` and `isbn`, so "which ISBN is this record's" has one
        answer. The fallback exists because a record whose every ISBN is
        qualified is still a record about a book.

        **A qualifier is "amerik. Original" or "Hardback".** The first is a cross
        reference to a different edition, and taking it as identity is how a scan
        of one printing answers with another. The second is harmless. **Nothing
        distinguishes them by shape**, so the rule is positional rather than
        lexical. Which entries are qualified is `Subfields.isbn_is_qualified`,
        which carries all three spellings of qualification.

        **`stated_isbn() is not None` is in the predicate, and it is the half
        that stops a preference becoming a loss.** Ranking an entry above another
        is only safe while the preferred one has an answer, and an `020` whose
        number fails its own checksum has none. Measured 2026-09-30 on a record
        whose plain `$a` is `9783161484199`, a mistyped ISBN, beside a genuine
        `9789602118962` qualified in Greek: without it the reader prefers the
        mistyped entry and the record's only usable identifier is lost, which is
        the harm the whole rule exists to stop. Two arms in
        `tests/test_marc_fields.py::TestAnInlineQualifierIsAQualifier` hold it,
        one per spelling, and the `$q` one closes a half that was open before the
        inline spelling was read at all. **Named by class rather than by method**,
        because renaming a test is what this round did twice.

        **A middle tier falling back to the stating entries is refused**, and by
        measurement rather than by taste: enumerated over every record the two
        readers can tell apart, the two forms disagree nowhere, so such a tier
        is unobservable rather than merely unobserved.

        **The refusal rests on `claims_isbn`'s annotation.** `isbn` skips an
        entry that states nothing whatever it is asked; `claims_isbn` does so
        only for a `str`, since `None` is what such an entry states and would
        match it. Both call sites honour the annotation and the type check
        enforces it, so the tier stays refused. Hand it `None` and the same
        enumeration disagrees, which is the condition written down rather than
        assumed.
        """
        entries = [entry for entry in self.get("020") if "a" in entry]
        unqualified = [
            entry for entry in entries if entry.stated_isbn() is not None and not entry.isbn_is_qualified()
        ]
        return unqualified or entries

    def claims_isbn(self, isbn: str) -> bool:
        """Whether 020 names this book, rather than merely mentioning it.

        Which entries count is `_isbn_entries` and what each one states is
        `Subfields.stated_isbn`. The other trap is here: 020 often holds the
        **ISBN-10** even when the search was by ISBN-13, so both sides are
        canonicalised rather than compared as strings.
        """
        return any(entry.stated_isbn() == isbn for entry in self._isbn_entries())

    def _author_entries(self) -> list[tuple[str, Subfields]]:
        """The 100 main entry plus any 700 that actually wrote something, with its field.

        **The field is returned beside the name so that the credit line and the
        authority identifiers cannot be built from two different sets of people.**
        `authors` joins the names and `author_identifiers` reads `$0`
        off the same entries, so every identifier this module produces is filed
        under a spelling that is in this record's own `author` string. Two loops
        testing the same three conditions would make that alignment a comment, and a
        comment is what would drift the day a relator code is added to one of them.
        **So each name is trimmed here by `credited_name`, the encoder's own rule,
        and one left blank is dropped with its field**: a `$a` of `, 1901-1990` is
        blank once flipped, and its `$0` filed under `""` named nobody the line
        credits.

        **Which `700` counts is `_AUTHOR_RELATORS`, and a field stating no role at
        all does not**, which is the answer to a `700` beside a `100` losing a
        co-author. The measurement that settles it, and the fallback that covers the
        record crediting nobody, are on that constant.

        Order preserved, repeats dropped: 100 and 700 can name the same person, and
        the first field naming them is the one whose `$0` is read.
        """
        entries: list[tuple[str, Subfields]] = []
        for entry in self.get("100"):
            if name := _credited_as(entry):
                entries.append((name, entry))
        for entry in self.get("700"):
            if _names_a_creator(entry) and (name := _credited_as(entry)):
                entries.append((name, entry))
        seen: dict[str, Subfields] = {}
        for name, entry in entries:
            seen.setdefault(name, entry)
        return list(seen.items())

    def authors(self) -> str | None:
        """The 100 main entry plus any 700 that actually wrote something.

        **Joined by `authors.join_authors` rather than through
        `bibliographic.credit_line`**, because `_author_entries` has flipped each
        name already, to drop repeats on the spelling the identifiers are filed
        under, and a second flip is not a no op: `flip_catalogue_name(";,0")` is
        `0 ;` and flipping that gives `0`.
        """
        return join_authors(name for name, _ in self._author_entries())

    def author_identifiers(self) -> list[AuthorityAssertion]:
        """Which GND record each credited author is, where the record says so.

        **The same `$0` `Subfields.gnd_identifier` reads for a subject heading, in a field
        that means something else.** 600 says a person is what the book is *about*
        and 100 says they wrote it, so the identifier is the same kind of string
        with a different subject, and the two go to different stores. See
        `enums.AuthorityScheme`.

        **A record with no `$0` is ordinary rather than broken**: 21 of 73 live 100
        fields carry no `(DE-588)` at all, measured over 85 records on 2026-08-24,
        which is the same measurement `Subfields.gnd_identifier` records.

        Nothing here decides whether the assertion is trustworthy. That is the
        path's question and not the parser's, and `catalogue.AuthorityAssertion`
        says why it cannot be answered here.
        """
        return [
            AuthorityAssertion(name, AuthorityScheme.GND, number)
            for name, entry in self._author_entries()
            if (number := entry.gnd_identifier()) is not None
        ]

    def credited_names(self) -> str | None:
        """Every person the record names, whatever role it gives them.

        **The fallback for a record that credits nobody with writing the book**,
        which is what an edited volume looks like in MARC: no 100 at all, and the
        editors in 700 with `$4=edt`. `authors` answers None there, and
        naming the editors beats naming nobody, which is the same call the Dublin
        Core parser made when no `dc:creator` carried `[Verfasser]`.

        Measured over 74 live DNB lookups on 2026-08-24: without this, 8 of the 53
        that still return a record lose an author the Dublin Core path answers with
        today.

        Used only where `authors` came back empty. Reading it first would put
        a translator in the credit line of every book that has one.
        """
        names: dict[str, None] = {}
        for tag in ("100", "700"):
            for entry in self.get(tag):
                # `$t` marks an added entry for a *work* rather than a person: the
                # row links the original title and carries its author's name.
                if entry.get("a") and "t" not in entry:
                    names.setdefault(flip_catalogue_name(entry["a"]), None)
        # Flipped above, to drop repeats, so joined as `authors` is and for its reason.
        return join_authors(names)

    def year(self) -> int | None:
        """The publication year, from 264 or the older 260.

        `$c` is free text and really does arrive as `2000 (copyright)`, so the
        first four-digit run is taken rather than the whole field.
        """
        for tag in ("264", "260"):
            for entry in self.get(tag):
                match = re.search(r"\d{4}", entry.get("c", ""))
                if match:
                    return int(match.group())
        return None

    def publisher(self) -> str | None:
        """The publisher, from the RDA 264 or the older 260."""
        return next(
            (entry["b"].rstrip(",") for tag in ("264", "260") for entry in self.get(tag) if entry.get("b")),
            None,
        )

    def language(self) -> str | None:
        """The first 041 code this app has a two letter equivalent for."""
        for entry in self.get("041"):
            language = LANGUAGES.get(entry.get("a", "").lower())
            if language:
                return language
        return None

    def extent(self) -> str | None:
        """300 `$a`: the page count, and whether this is a book at all.

        Two readers, and they are not the same question: `pages_from_extent`
        wants the number, `is_physical_book` wants to know whether the string
        says "Online-Ressource".
        """
        return next((entry.get("a") for entry in self.get("300")), None)

    def description(self) -> str | None:
        """520 `$a`, the summary note, on the rare record that carries one."""
        return next((entry["a"] for entry in self.get("520") if entry.get("a")), None)

    def contents_note(self) -> str | None:
        """505, the contents note, as one line of text, or None where there is none.

        A basic `505` holds the whole note in `$a`; an enhanced one splits it
        into `$g` numbering, `$t` titles and `$r` statements of responsibility,
        each carrying its own ISBD punctuation (`Titel / Autor --`). So the
        values are joined by a space in the order written, and a record that
        continues its note in a second `505` reads on in the same line. The
        first indicator says whether the note is complete; it labels a display
        and is not kept.

        **Read off the node rather than `get`**, because `Subfields` keeps order
        within one code and not across codes, and `$t` and `$r` alternate.
        Keeping that order on every `Subfields` would cost every field of every
        upload an allocation that `marc.ALLOCATION_FACTOR` bounds.
        """
        values = [
            text
            for datafield in self._record.findall(f"{_MARC}datafield[@tag='505']")
            for subfield in datafield.findall(f"{_MARC}subfield")
            if subfield.get("code") in _CONTENTS_CODES
            for text in [_marc_text(subfield.text)]
            if text
        ]
        return " ".join(values) or None

    def ddc_headings(self) -> list[Heading]:
        """082 as Dewey headings, and the one field this module hands to `ddc`.

        082 is the Dewey number and normally nothing else: MARC carries the
        notation and the printed schedule carries the caption, so the label is
        usually null rather than filled in from our own mapping. A record often
        holds two numbers at different precisions (`005.133` and `004`, measured
        2026-08-23), and both are kept: they are two catalogues' answers, not a
        duplicate.

        Through `ddc.parse_heading` like every other source path, which is what
        strips MARC's segmentation prime: 53 of 463 live K10plus `$a` values
        (11.4%, measured 2026-08-23) arrive as `005.13/3` where the DNB stores
        `005.133`, and storing both spellings makes two rows out of one heading
        that `uq_classifications_instance_scheme_number` cannot collapse.

        **Every `$a` in the field, not the first.** The DNB writes the Dewey
        number and its own Sachgruppe letter into one 082 (`$a=830 $a=B`, 10 of 85
        live records measured 2026-08-24). The letter is not a Dewey number and
        `parse_heading` drops it; reading a single `$a` would drop the number
        instead on whichever of the two came second.
        """
        return [
            Heading(ClassificationScheme.DDC, number, label)
            for entry in self.get("082")
            for value in entry.all("a")
            for heading in [ddc.parse_heading(value)]
            if heading is not None
            for number, label in [heading]
        ]

    def isbn(self) -> str | None:
        """The record's own ISBN, ignoring cross references to other editions.

        Which entries are the record's own is `_isbn_entries`, and this is the
        second reader of that rule: the first decides whether a record answers a
        lookup, this decides what is stored on it. They were one rule spelled twice
        until 2026-08-30, and the copy here was the one the MARC importer reads
        through `marc.py`, so a Greek or Spanish file imported by hand lost its ISBN
        for the same reason a lookup missed it.

        **The two readers ask different questions and only one of them can be
        wrong here.** `claims_isbn` matches against an ISBN somebody already
        holds. This one **chooses**, and where a record has no unqualified entry
        there is nothing to choose on but catalogue order. On a K10plus record whose
        three entries are `ePUB`, `PDF` and `Broschur` this returns the ePUB's, and
        that is the ambiguity of the record rather than of the rule: one record
        describes three saleable forms and MARC gives no field saying which the
        record is *for*.

        **Refused rather than fixed, and the reason is worth more than the fix would
        be.** Separating them means a list of format words, `ePUB` and `PDF` and
        `e-book` and `EPUB`, which is the enumerating guard this repository has paid
        for several times: it goes stale without failing, in a language nobody here
        reads, on a catalogue that adds a spelling. What this replaced stored
        **no ISBN at all** for such a record, so an ambiguous identifier is the
        improvement over none, and the lookup path is unaffected because
        `metadata._dnb_record` is handed the ISBN that was asked for. A design critic raised
        it; `docs/decisions.md` carries the decision.
        """
        for entry in self._isbn_entries():
            parsed = entry.stated_isbn()
            if parsed is not None:
                return parsed
        return None
