import unicodedata

from pydantic import BaseModel, Field, field_validator, model_validator

import filing
from enums import ClassificationScheme, FilingRuleName, HeadingKind
from models import (
    CLASSIFICATION_LABEL_MAX,
    CLASSIFICATION_NUMBER_MAX,
    CLASSIFICATION_SCHEME_CODE_MAX,
    CLASSIFICATION_SCHEME_NAME_MAX,
)
from schemas.common import one_line

#: The most headings one book may carry, full stop.
#:
#: **Two bounds, and they are not the same bound.** `max_length` on the request
#: field caps one payload; the two **capped** writers of the table count the
#: rows already on the book and stop there (`backup.restore` is the third and
#: is deliberately uncapped, for the reason given below). Only the second makes the name true. Without it
#: every caller is bounded per request while the writers are additive across
#: requests, so the per book total is unbounded: `POST /{id}/enrich/apply`
#: takes a client supplied `BookMatch`, makes no outbound call and so carries
#: no rate limiter, and eight rows per call times any number of calls is a
#: stored denial of service everyone here pays for, since
#: `books_to_out` selectin-loads this relationship onto every row of every
#: page.
#:
#: **Both capped writers, and there are exactly two of those.**
#: `classifications.add_headings` serves the create route directly, and the
#: evidence module's doors: `evidence.confirm` for a selected enrichment,
#: `evidence.confirm_file_headings` for a MARC import,
#: `evidence.confirm_harvested_headings` for a harvest an admin confirmed, and
#: `evidence.confirm_picked_heading` for a heading picked on a Book.
#: The merge transfer in `folding.py` serves a merge. `backup.restore` is a third writer of
#: this table (`backup.py`, through `_TABLES`) and is deliberately uncapped: it
#: reinstates a whole database rather than adding to one, it is admin only, and
#: every other table is uncapped there for the same reason.
#:
#: The merge is the larger of the two capped ones if it is left out: it takes up
#: to 20 books in one unlimited request, so it can move 8 x 19 = 152 rows
#: onto a survivor that then becomes the next merge's baseline. It obeys the
#: ceiling rather than carrying a documented exception, because an invariant
#: stated "full stop" with one writer exempt is worse than a cap that admits it
#: is soft. A new writer of this table has to count too.
#:
#: A bound rather than a taste, by the same route `QUOTE_TEXT_MAX` closes.
#: **Re-measured on 2026-08-24, when the DNB started returning GND subject
#: headings**, which is what a record spends this budget on now.
#:
#: | population | records | mean | over eight |
#: |---|---|---|---|
#: | ISBN lookups at the DNB | 85 | 3.07 | 1 |
#: | four `WOE=` searches at the DNB | 189 | 2.9 | 8, worst query 6 of 50 |
#:
#: **Both figures are one catalogue's**, and this bounds a book that up to four
#: catalogues feed, so neither is headroom for the merged total. The overflow is
#: dropped rather than the number raised, because every stored row is
#: selectin-loaded onto every listing row.
#:
#: **What survives the overflow is decided by order, not by luck**, and the
#: ordering is applied in `classifications.bounded_headings`, which is the only place it
#: can be: a parser can order the record in front of it, and by then `_merge`
#: has concatenated several. See `classifications.SCHEME_ORDER` for which scheme wins and why.
MAX_CLASSIFICATIONS_PER_BOOK = 8

#: Unicode categories a classification number may hold no character from.
#:
#: `Cc` is the control characters and `Cf` the formatting ones. Both are
#: invisible; `ClassificationIn.tidy_number` says what each costs.
_INVISIBLE = frozenset({"Cc", "Cf"})


class ClassificationIn(BaseModel):
    """One heading, as a client posts it back after a lookup.

    Accepted from the client rather than re-fetched, because the lookup that
    produced it is the expensive part and the member may sit on the confirm
    screen for a while. Nothing here is trusted beyond its own bounds: the
    scheme is a bounded code, and both strings are bounded and stripped.

    **Whether the scheme has a row is not asked here**, because a model has no
    session. The routes taking this from a client refuse one with a 422
    (`routers.books._refuse_unknown_schemes`), and `classifications.add_headings`
    drops one from a record, before `fk_classifications_scheme` would refuse it.
    """

    scheme: str = Field(min_length=1, max_length=CLASSIFICATION_SCHEME_CODE_MAX)
    number: str = Field(min_length=1, max_length=CLASSIFICATION_NUMBER_MAX)
    label: str | None = Field(default=None, max_length=CLASSIFICATION_LABEL_MAX)
    #: What the record said it was asserting, where it said. A closed enum, so
    #: a client cannot invent one; absent is the ordinary answer and means the
    #: record declared nothing. See `enums.HeadingKind`.
    kind: HeadingKind | None = None

    @field_validator("kind")
    @classmethod
    def a_subject_is_the_absence_of_a_kind(cls, value: HeadingKind | None) -> HeadingKind | None:
        """`subject` posted by a client is stored as the null it means.

        **The client-facing half of `ck_classifications_kind`**, which refuses
        the word outright. Normalised rather than refused, because a client
        sending it has said something true and this model is what a member's own
        browser posts back after a lookup: a 422 would fail the whole book over
        a value the server can read perfectly well.

        What a stored `subject` would cost is `enums.HeadingKind`'s argument and
        is not repeated here. What this site adds is the reach: each route into
        it, `POST /api/books`, `enrich/apply` and `POST /api/books/{id}/headings`,
        takes this model from the client.
        """
        return None if value is HeadingKind.SUBJECT else value

    @field_validator("number")
    @classmethod
    def tidy_number(cls, value: str) -> str:
        r"""Collapse the whitespace a catalogue's own formatting leaves in.

        MARC pads subfields, so `"QA76.73.P98  V53 2021"` and
        `"QA76.73.P98 V53 2021"` arrive as two spellings of one call number and
        would each earn a row past
        `uq_classifications_instance_scheme_number`. A number of only spaces passes
        `min_length=1` and is not a heading.

        **A control or formatting character is refused, and NUL is why.**
        `str.split()` splits on whitespace, and NUL is not whitespace, so
        `{"scheme": "lcc", "number": "A1B\u0000C"}` reached the column intact.
        SQLite's string functions stop at a NUL and Python's do not, so
        `filing` produced two different keys for that one value, in the one
        place its Python half and its SQL half are required to agree: `A1B` in
        the database against `A1B\u0000C` here. Found by the design critic on
        2026-09-03 over a 40,000 value corpus, 482 of which disagreed, all of
        them carrying a NUL and none disagreeing without one.

        **Both categories, and the first attempt was narrower than the sentence
        describing it.** `character < " "` reaches the 24 ASCII controls that
        whitespace collapsing leaves behind, and admitted the 41 C1 controls
        plus SOFT HYPHEN, ZERO WIDTH SPACE and BOM: measured by the security
        seat over 72 codepoints, on 2026-09-03. No filing key diverges on
        those, but they are invisible, so a soft hyphen inside `QA76.5` gives
        two spellings of one call number and each earns a row past
        `uq_classifications_instance_scheme_number`. That is the case the
        whitespace collapse above exists to close, so this closes it the same
        way rather than stopping at the divergence that prompted it. The rule
        is `unicodedata.category`, so it cannot drift from what the message
        says, which is what the narrower version did.

        The cost is worth naming: `Cf` holds the joiners that matter in Arabic
        and Indic scripts. Nothing this column carries is that. A DDC or LCC
        number is a notation, a GND number is an identifier, and an LCSH number
        is a romanised authorised heading.

        Refused at the door rather than described in `filing`, because a
        divergence that is documented is still a divergence. Refused rather
        than stripped, for the reason the Dewey arm below is a refusal: a
        stored row is a catalogue assertion, and one this app has quietly
        rewritten is worse than one it declined.
        """
        cleaned = one_line(value)
        if not cleaned:
            raise ValueError("A classification needs a number.")
        if any(unicodedata.category(character) in _INVISIBLE for character in cleaned):
            raise ValueError("A classification number holds no control or formatting characters.")
        return cleaned

    @model_validator(mode="after")
    def dewey_numbers_are_notations(self) -> ClassificationIn:
        """A `ddc` row holds a Dewey notation, refused here rather than assumed.

        **Two things read this column as a notation and both were assuming.**
        `ddc.division` projects it onto a division for the browse facet, and
        `shelf._division_key` does the same projection in SQL for the filter.
        Both carried a comment saying every write path goes through
        `ddc.notation`. Neither did: at the time it was called from nowhere
        outside `ddc.py`, and `POST /api/books` with
        `{"scheme": "ddc", "number": "Hello world"}` answered 201 and stored it.
        This validator is what made the comment true, and it now reaches
        `ddc.notation` through `filing.DEWEY.recognises`.

        What that cost was not a stored oddity, it was a **fail open filter fed
        by the app's own output**: the facet then published a division `He0`,
        and the chip linking to `?ddc=He0` dropped the unparseable token, applied
        no clause, and returned the whole library. Both critic seats found it
        independently.

        Refused rather than dropped, which is the opposite of the query
        parameter rule twelve modules away and is deliberate. A filter value
        that means nothing is a link somebody typed and there is nobody to tell.
        A stored row is a catalogue assertion, and one that cannot be read as
        the scheme it claims is worth a 422 naming the field.

        Only `ddc`. Every scheme now names a filing rule that can answer
        `recognises`, so asking each one here would be one line. It is
        deliberately not done: `filing.LccFiling` reads the class number and
        nothing else, so a real call number it cannot parse would be refused
        rather than filed by its text, and refusing loses a catalogue's
        assertion where mis-filing it only mis-files it. For GND and LCSH the
        number is an identifier or a phrase and the generic rule recognises
        everything, so asking would check nothing.
        """
        # Through the rule rather than through `ddc.notation` directly, so
        # "what is a Dewey number" is asked in one place. `filing.DEWEY` is
        # named rather than the scheme's own rule: every rule can
        # answer, and asking each one here would newly refuse a Library of
        # Congress call number this app cannot parse, which loses a
        # catalogue's assertion where mis-filing it only mis-files it.
        if self.scheme == ClassificationScheme.DDC and not filing.DEWEY.recognises(self.number):
            raise ValueError(
                f"{self.number!r} is not a Dewey number: three digits, optionally a decimal fraction."
            )
        return self

    @field_validator("label")
    @classmethod
    def tidy_label(cls, value: str | None) -> str | None:
        """Same collapse, and an empty caption is stored as absent.

        Otherwise `null` and `""` are two spellings of "no caption" and every
        client has to test for both.

        **The collapse and nothing else, unlike the number above.** A label is a
        caption rendered as text: no key is taken from it, no uniqueness rule
        names it, and it arrives with the number from a catalogue rather than
        from a text box. Refusing an invisible character here would fail a whole
        book over a soft hyphen a catalogue put in a heading, which is the cost
        `tidy_number` accepted for a notation because a notation carries none.
        """
        if value is None:
            return None
        return one_line(value) or None


class ClassificationOut(BaseModel):
    #: A scheme's code, as `GET /api/settings/classification-schemes` lists
    #: them. A string rather than a closed union, since a library adds its own.
    scheme: str
    number: str
    #: Absent where the source carried the number alone, which is every MARC
    #: 082. A client showing a heading has to be ready for the number by itself.
    label: str | None = None
    #: What this heading asserts. Absent means the record never said, which a
    #: client reads as a subject: that is what `classifications.kind_of` does
    #: on the server and the two must not disagree.
    kind: HeadingKind | None = None
    model_config = {"from_attributes": True}


class SuggestingVocabularyOut(BaseModel):
    """A vocabulary a book's heading field offers headings from: one declared
    in `vocabularies.yaml` with a local copy loaded."""

    #: The code a heading picked from it carries, as `ClassificationOut.scheme`.
    scheme: str
    #: The vocabulary's own name, as its declaration gives it.
    name: str


class HeadingFacetOut(BaseModel):
    """One distinct heading in the library, with how many Books carry it.

    The facet a reader picks from, and the same shape a Book's own heading has
    plus the count, so a client can render both with one component.
    """

    scheme: str
    number: str
    label: str | None = None
    #: What this heading asserts, absent where no record ever said. The same
    #: shape `ClassificationOut` carries, so a client has one rule for the
    #: field rather than one per endpoint.
    #:
    #: **Not grouped on**, for the reason the label is not: the grouping is the
    #: unique index's own key, and adding this to it would split one heading
    #: into two facet rows the moment one book's copy has been corrected and
    #: another's has not. `max` picks between them, and here that is a rule
    #: rather than a representative, since a declared kind beats a null.
    kind: HeadingKind | None = None
    book_count: int


class DivisionFacetOut(BaseModel):
    """One Dewey division in the library, with how many Books fall in it."""

    #: Three digits ending in zero, as `ddc.division` produces.
    division: str
    #: **This library's own word for the division, not Dewey's caption.**
    #:
    #: The distinction is worth the sentence, because the two look alike and
    #: are not the same claim. Dewey's published captions are the schedule,
    #: which is OCLC's and is not ours to redistribute; what this carries is
    #: the entry from `ddc.DIVISION_TAGS`, the map from a division onto the
    #: seeded tag it is closest to, which this app already computes and already
    #: shows people as a tag suggestion. So `010` reads as `Reference` here
    #: where Dewey says Bibliography: a coarser word, chosen from a vocabulary
    #: the library curated, and correct as far as it goes.
    #:
    #: Absent where the division maps to no tag, which is a real answer rather
    #: than a gap: 040 is unassigned in the schedule, 080 is quotations and 310
    #: is general statistics, and inventing a word for those is the failure
    #: `DIVISION_TAGS` exists to avoid. A client shows the number alone.
    label: str | None = None
    book_count: int


class ClassificationFacets(BaseModel):
    """Everything the classification filter panel needs, in one response.

    Two lists rather than two endpoints, because they are drawn in one panel
    and a caller that wants one always wants the other. A division count is not
    derivable from the heading counts, so this is genuinely two questions with
    one answer rather than one padded out.
    """

    headings: list[HeadingFacetOut]
    divisions: list[DivisionFacetOut]


#: What a new scheme's code may be: lower case letters, digits, `_` and `-`,
#: starting with a letter or a digit. Narrow because a code is what a filter
#: link carries (`?classification=udc:004`), so it has to read back exactly.
SCHEME_CODE_PATTERN = r"^[a-z0-9][a-z0-9_-]*$"


class ClassificationSchemeOut(BaseModel):
    """One scheme a heading may quote.

    **`scheme` is the code a heading's own `scheme` carries**, and is named for
    that field rather than for the column: a field named `code` reads as a one
    time code to `TestAOneTimeCodeIsServedOnlyWhereItIsNamed`, and is one word
    from being one.
    """

    scheme: str
    name: str
    filing: FilingRuleName
    #: Whether this application's code names this scheme, which locks its row: see
    #: `classification_schemes.BUILT_IN`. A client offers no rename or delete
    #: for one, and its name is the client's own translation.
    built_in: bool


class ClassificationSchemeCreate(BaseModel):
    """A scheme a library adds. Its code and its filing rule are fixed from here on."""

    scheme: str = Field(min_length=1, max_length=CLASSIFICATION_SCHEME_CODE_MAX, pattern=SCHEME_CODE_PATTERN)
    name: str = Field(min_length=1, max_length=CLASSIFICATION_SCHEME_NAME_MAX)
    filing: FilingRuleName = FilingRuleName.GENERIC

    @field_validator("name")
    @classmethod
    def tidy_name(cls, value: str) -> str:
        """Whitespace collapsed, and a name of only spaces refused."""
        return _scheme_name(value)


class ClassificationSchemeRename(BaseModel):
    name: str = Field(min_length=1, max_length=CLASSIFICATION_SCHEME_NAME_MAX)

    @field_validator("name")
    @classmethod
    def tidy_name(cls, value: str) -> str:
        """Whitespace collapsed, and a name of only spaces refused."""
        return _scheme_name(value)


def _scheme_name(value: str) -> str:
    """One scheme name, collapsed to one line, refused where nothing is left."""
    cleaned = one_line(value)
    if not cleaned:
        raise ValueError("A scheme needs a name.")
    return cleaned
