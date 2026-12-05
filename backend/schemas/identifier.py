"""What a store or a DOI agency calls a Book, as a request carries it and as a response does.

**A Book's identifiers, not a person's.** `schemas/author.py` holds the other
family, and the two are separate stores because they are keyed differently: an
author's identifier hangs off a spelling of a name and a Book's hangs off the
row. `models.BookIdentifier` carries the rest of the reasoning.

Bounded here and again by `ck_book_identifiers_bounds` on the column, because
`backup.restore` inserts through Core and sees no Pydantic model: the same
arrangement `schemas/digital.py` states for the file references.
"""

import unicodedata
from typing import Self

from pydantic import BaseModel, Field, field_validator, model_validator

from bibliographic import as_doi
from enums import BookIdentifierScheme
from models import BOOK_IDENTIFIER_MAX

#: The most identifiers one Book may carry, full stop.
#:
#: **Two bounds, and they are not the same bound**, which is
#: `MAX_CLASSIFICATIONS_PER_BOOK`'s distinction and its reason: `max_length` on
#: the request field caps one payload, and the capped writers count what the
#: Book already carries and stop there, which is the half that makes the name
#: true. Without the second, every caller is bounded per request while the
#: writers are additive across them, so the per Book total is unbounded and
#: `books_to_out` selectin-loads this relationship onto every row of every page.
#:
#: **The two capped writers are `identifiers.add_identifiers` and the merge
#: transfer in `folding.py`**, exactly as for the headings. `backup.restore` is the
#: third and is deliberately uncapped: it reinstates a whole database rather
#: than adding to one, and every other table is uncapped there for that reason.
#:
#: **The number is not a measurement, because the population is not a
#: catalogue's output.** A heading budget is what a record supplies and was
#: measured over live records; this one is the number of stores a household
#: imported one Book from. Four are wired and two of them carry an identifier,
#: so eight is that roster doubled and has room for the roster doubling.
#:
#: **The exclusion, because a merge can exceed it**: `POST /api/books/merge`
#: takes up to 20 Books in one unlimited request, so it can offer more rows than
#: this admits. The overflow is dropped with a log line rather than the ceiling
#: raised, which is the same bargain `MAX_CLASSIFICATIONS_PER_BOOK` records: a
#: cap that admits it is soft beats an invariant with one writer exempt.
MAX_IDENTIFIERS_PER_BOOK = 8

#: Unicode categories an identifier may hold no character from.
#:
#: `Cc` is the control characters and `Cf` the formatting ones. `an_opaque_token`
#: says what each costs and why whitespace is refused beside them.
_INVISIBLE = frozenset({"Cc", "Cf"})


class BookIdentifierIn(BaseModel):
    """One identifier, as a client posts it after reading its own library.

    Nothing here is trusted beyond its own bounds: the scheme is a closed enum,
    so a client cannot invent one, and the value is bounded and checked. The
    producer is a member's own browser, which `lib/bookBounds.ts` and
    `models.DigitalReference` both state is not a trusted producer.

    **A `doi` meets `bibliographic.as_doi`**, the rule the server's own DOI
    writer meets: no browser reader produces one, so it has the shape and the
    case of a DOI Crossref answered or none at all.
    """

    scheme: BookIdentifierScheme
    value: str = Field(min_length=1, max_length=BOOK_IDENTIFIER_MAX)

    @field_validator("value")
    @classmethod
    def an_opaque_token(cls, value: str) -> str:
        """Trim the file's own padding, and refuse anything invisible in it.

        **Trimmed, because padding is not part of the value.** A store's XML
        indents its elements, so a reader that took the text node whole would
        write `\\n      B00J4YQKHY\\n    ` and the unique index would hold that
        as a different identifier from the same one read tidily.

        **The padding still counts against `max_length`**, which runs before
        this and bounds what arrived rather than what is stored. That is the
        order worth keeping, because it is what stops an unbounded string
        reaching the scan below, and `ClassificationIn.tidy_number` is arranged
        the same way. What it costs is small and measured: the widest identifier
        any reader here produces is a Calibre uuid at 36 characters, so a
        payload would have to carry 24 characters of whitespace around one
        before the trim would have saved it.

        **Refused rather than collapsed, and that is where this parts company
        with `ClassificationIn.tidy_number` beside it.** A call number
        legitimately contains spaces, so that validator collapses runs of them
        and stores what is left. An identifier here is an opaque token: nothing
        inside it is whitespace, so whitespace inside one means the reader picked
        up something that is not the identifier, and collapsing it would store a
        value this app invented. A stored row is an assertion, and one quietly
        rewritten is worse than one declined.

        **Both invisible categories as well as whitespace**, because the failure
        is the unique index rather than the display: `uq_book_identifiers_instance_
        scheme_value` is on the exact characters, so a SOFT HYPHEN inside an
        ASIN earns a second row for one identifier and nothing on any screen
        shows the two apart. That is the case `ClassificationIn.tidy_number`
        closed the same way after a narrower rule reached the 24 ASCII controls
        and admitted the 41 C1 controls, SOFT HYPHEN, ZERO WIDTH SPACE and BOM.

        **A NUL is one of the `Cc` characters, and this is where it is refused
        for a request.** `ck_book_identifiers_bounds` refuses it again on the
        column, which is what covers `backup.restore`: that path runs no
        Pydantic model, and without the NUL arm SQLite's `length()` stops
        counting at one and the character ceiling binds on nothing.
        """
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("An identifier needs a value.")
        if any(character.isspace() or unicodedata.category(character) in _INVISIBLE for character in trimmed):
            raise ValueError("An identifier holds no whitespace, control or formatting characters.")
        return trimmed

    @model_validator(mode="after")
    def a_doi_as_stored(self) -> Self:
        """A `doi` lowercased, or refused where it is not one.

        **Lowercased, because the unique index is on the exact characters**:
        without it `10.1/A` and `10.1/a` are two rows for one DOI.
        """
        if self.scheme is BookIdentifierScheme.DOI:
            stored = as_doi(self.value)
            if stored is None:
                raise ValueError("Not a DOI: one starts 10. and a registrant number, then a slash.")
            self.value = stored
        return self


class BookIdentifierOut(BaseModel):
    """One identifier a Book carries, as a response gives it.

    **The row id, the scheme and the value.** `created_at` is on the row and is
    deliberately not here: it says when this library was told, never when the
    store issued the number, which is the distinction
    `models.DigitalReference.confirmed_at` draws at length, and a client showing
    it would be showing an import's timestamp under an identifier's name.

    **`id` is first because it is what the delete route is addressed by**, which
    is `DigitalReferenceOut`'s reason for the same field in the same place. The
    scheme and the value are unique per Book and would address a row too, and
    they are not what addresses it: a value is opaque text of up to 60
    characters with no shape anything checks, so putting one in a path segment
    would make every reader of that URL responsible for encoding it. A row id is
    a number.

    **No `book_id`, where `DigitalReferenceOut` carries one.** That field earns
    its place there because a cross shelf listing serves rows apart from their
    Book. These are served only inside `BookOut`, so the Book is already on
    screen, and a field naming it would be the Book saying its own id back.
    """

    model_config = {"from_attributes": True}

    id: int
    scheme: BookIdentifierScheme
    value: str
