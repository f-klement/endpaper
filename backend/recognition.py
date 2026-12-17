"""Which existing Book a record is, as one Member sees it.

`identity.py` says when two descriptions are one book, and takes no session.
This module asks the catalogue. It owns, per source kind, the key ladder, the
tie rule, which rows count (the Shelf and the trash view) and
the ISBN forms, and it answers in one shape. Same split as `authors.py` under
`authorship.py`: the pure rules underneath, the database questions here.

## The interface

    index = Index.build(db, member_id, Source.CATALOGUE)
    match index.recognise(title=..., author=..., isbn=...):
        case Seen(book_id): ...

Built once per import, from a handful of queries, so a file of thousands of
rows costs no statement per row. `remember` keeps a Book the import just
created findable by the rows after it.

`recognise_one` asks for one record and reads only the Books that could
answer it, for a door that asks once a request.

## The answer

| answer | means | carries |
|---|---|---|
| `Seen` | one Book on this Member's shelf | its id |
| `Unknown` | nothing answers | nothing |
| `Tied` | two or more Books on the shelf answer and the tie rule picks none | their ids |
| `InTrash` | only Books in this Member's trash view hold the ISBN | their ids |
| `Resembles` | Books on the shelf share the title key, on a ladder whose title rung is a guess | their ids |

**No answer reads a Book the Member cannot see.** One ISBN is one Book among
the Books a Member can see (owner, Q212 narrowed by Q222): a holder nobody
here may see answers `Unknown`, so the add door and the importers create the
Member's own Book beside it, and no answer, count or timing says it exists.
ADR 0003: a Book's existence is private to whoever may see it.

**A record set's Book answers nothing either**, on the shelf or in the trash:
it is the vendor's record, never the library's copy (owner, Q330).

## The ladder

Each source asks an identifier first and a title key second. **A tie on the
identifier is final**: the title is not asked, because two Books carrying one
identifier are a stronger claim than any title.

| source | identifier | title key | a tie inside one instance |
|---|---|---|---|
| `READING_HISTORY` (CSV, OPDS) | ISBN | `identity.reading_history_title` | the lowest id |
| `CATALOGUE` (MARC) | ISBN | `identity.work_key` | the lowest id |
| `HIGHLIGHTS` (Readwise) | ASIN | `identity.work_key` | no answer |
| `CALIBRE` (an add) | Calibre uuid | none | the lowest id |
| `STORE` (an add) | ASIN, Google volume id | none | the lowest id |
| `ADD` (an add) | ISBN | none | the lowest id |
| `LOOKUP` (before an add) | ISBN, shelf only | `identity.work_key`, answering `Resembles` | the lowest id |

Any other tie is no answer. **An add asks no title**: two Books may share one,
and an add refused on a title would refuse a second edition. Every visible
answer refuses an add, a tie included, but only `Seen` names a Book: a client
lands files on the Book a refusal names and offers a copy of it, so a tie
across two instances refuses without naming either. The instance rule is
the owner's of 2026-10-17 for the three imports: deliberate copies are one
book, and a status landing on either is right. Readwise keeps its own ruling
of 2026-10-15, under which a copy and its original wait for the member,
because a highlight belongs to the copy somebody read.

**Only the ISBN is asked in the trash view**, after both rungs miss, because
only an ISBN holder is purged to free the number: an identifier in
`book_identifiers` may sit on two Books, so a trashed holder of one refuses
nothing.

**ISBNs are compared by `isbn.parse`**, so a row stored before
canonicalisation as an ISBN-10, with hyphens or with a lower case x, meets
the ISBN-13 every reader now produces. A value `parse` refuses is compared as
stored, less surrounding space.

**`LOOKUP` warns and decides nothing**: a member about to save a looked up
record is told what they already have. Its title rung answers `Resembles`
rather than `Seen`, so a caller cannot read a title match as the identifier
match it is weaker than, and no import ladder's title answer changes. **It reads
nothing past the Shelf**, so it never answers `InTrash`: the member's own trashed
holder needs no warning, because the save purges it. The add door's own 409
stays the backstop.

## Not here

The file key, a partial MD5 or a file location, is `file_references`'.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any, Final, Self

from sqlalchemy import or_
from sqlalchemy.orm import Query, Session

import identity
import isbn as isbn_utils
from enums import BookIdentifierScheme
from models import Book, BookIdentifier
from shelf import Shelf

#: Every read here narrows to this: **a record set's Book answers nothing**
#: (owner, Q330, ticket 896). Its record is the vendor's and a load rewrites
#: it, so an import landing a status or an enrichment on it would be
#: overwritten, and the add door refusing a print ISBN the vendor's `020` lists
#: would stop the library cataloguing its own paperback. In the trash view too,
#: or an add would purge a withdrawn set Book a reload restores by key.
_OUTSIDE_EVERY_SET: Final = Book.record_set_id.is_(None)


class Source(Enum):
    """What kind of record is being recognised, which picks the ladder."""

    READING_HISTORY = "reading_history"
    CATALOGUE = "catalogue"
    HIGHLIGHTS = "highlights"
    CALIBRE = "calibre"
    STORE = "store"
    ADD = "add"
    LOOKUP = "lookup"


@dataclass(frozen=True, slots=True)
class Seen:
    book_id: int


@dataclass(frozen=True, slots=True)
class Unknown:
    pass


@dataclass(frozen=True, slots=True)
class Tied:
    book_ids: frozenset[int]


@dataclass(frozen=True, slots=True)
class InTrash:
    book_ids: frozenset[int]


@dataclass(frozen=True, slots=True)
class Resembles:
    book_ids: frozenset[int]


type Answer = Seen | Unknown | Tied | InTrash | Resembles


#: What one identifier is compared by: an ISBN alone, or a scheme with its
#: value, so an ASIN and a Google volume id spelled alike stay two keys.
type _Key = str | tuple[BookIdentifierScheme, str]


def _reading_history_key(title: str, _author: str | None) -> str:
    return identity.reading_history_title(title)


@dataclass(frozen=True, slots=True)
class _Ladder:
    #: The identifier asked first: `None` for the ISBN, else the schemes
    #: in `book_identifiers` it is read from.
    schemes: tuple[BookIdentifierScheme, ...] | None
    #: The title key asked second, or `None` where no title is asked.
    title: Callable[[str, str | None], str] | None
    copies_take_the_lowest: bool
    #: Whether a title rung hit answers `Resembles` rather than settling to
    #: `Seen` or `Tied`. Only a ladder that warns may set it: an import acting
    #: on a `Resembles` would have nothing to act on, and `importing.py` would
    #: report the row unmatched without an error.
    title_is_a_guess: bool = False
    #: Whether an ISBN ladder reads the trash view too, for `InTrash`. Off for
    #: a ladder whose answer is shown before anything is written: the member's
    #: own trashed holder needs no warning, because the save purges it.
    asks_off_the_shelf: bool = True

    def __post_init__(self) -> None:
        # Refused here rather than stated: both flags are read on one branch
        # each, so a ladder setting either where it is not read would answer
        # differently from what it declares, silently.
        if not self.asks_off_the_shelf and self.schemes is not None:
            raise ValueError("only an ISBN ladder can be kept on the Shelf")
        if self.title_is_a_guess and (self.title is None or self.asks_off_the_shelf):
            raise ValueError("a title guess needs a title rung and a ladder kept on the Shelf")


_LADDERS: Final[Mapping[Source, _Ladder]] = {
    Source.READING_HISTORY: _Ladder(schemes=None, title=_reading_history_key, copies_take_the_lowest=True),
    Source.CATALOGUE: _Ladder(schemes=None, title=identity.work_key, copies_take_the_lowest=True),
    Source.HIGHLIGHTS: _Ladder(
        schemes=(BookIdentifierScheme.ASIN,),
        title=identity.work_key,
        copies_take_the_lowest=False,
    ),
    Source.CALIBRE: _Ladder(
        schemes=(BookIdentifierScheme.CALIBRE_UUID,), title=None, copies_take_the_lowest=True
    ),
    # Both store identifiers, under the owner's ruling that a store identifier
    # refuses an add: a Google volume id is the Play Books import's only key,
    # as the ASIN is the Kindle import's.
    Source.STORE: _Ladder(
        schemes=(BookIdentifierScheme.ASIN, BookIdentifierScheme.GOOGLE_BOOKS),
        title=None,
        copies_take_the_lowest=True,
    ),
    Source.ADD: _Ladder(schemes=None, title=None, copies_take_the_lowest=True),
    Source.LOOKUP: _Ladder(
        schemes=None,
        title=identity.work_key,
        copies_take_the_lowest=True,
        title_is_a_guess=True,
        asks_off_the_shelf=False,
    ),
}


@dataclass(frozen=True, slots=True)
class _Narrow:
    """The keys one record carries, which every read is filtered by."""

    #: A LIKE pattern per form its ISBN takes, each matching every stored
    #: spelling that `isbn.normalise` folds to that form. A superset: the key
    #: `recognise` asks then narrows it in Python.
    isbn_patterns: tuple[str, ...]
    #: Its identifier values as sent, upper cased and lower cased. Compared
    #: exactly so `ix_book_identifiers_scheme_value` serves the read, and in
    #: three spellings so an ASIN stored as another reader cased it is still
    #: found; `_identifier_key` then decides each scheme's own way. A value
    #: stored in mixed case is the one this misses.
    values: frozenset[str]


def _isbn_key(raw: str | None) -> str | None:
    if not raw or not raw.strip():
        return None
    return isbn_utils.parse(raw) or raw.strip()


def _spelled_anywhere(form: str) -> str:
    """A LIKE pattern matching every string holding `form`'s characters in
    order, whatever lies between them.

    `isbn.normalise` only drops characters and upper cases, so every stored
    spelling it folds to `form` holds those characters in order, and an ILIKE
    on this pattern finds it. **Escaped although a parsed form is digits and
    an X**: the fallback key is the record's own value, which `parse` refused
    and so may hold any character, and SQLite has no default LIKE escape.
    """
    escaped = ("\\" + character if character in "\\%_" else character for character in form)
    return "%" + "%".join(escaped) + "%"


def _identifier_key(scheme: BookIdentifierScheme, raw: str | None) -> tuple[BookIdentifierScheme, str] | None:
    """One stored or incoming identifier, folded to what compares.

    An ASIN is upper cased, as Amazon issues it. Nothing else is: a Google
    volume id is case sensitive, so folding it would merge two volumes.
    """
    if not raw or not raw.strip():
        return None
    value = raw.strip()
    return scheme, value.upper() if scheme is BookIdentifierScheme.ASIN else value


def _union[K](groups: Mapping[K, set[int]], keys: Iterable[K]) -> set[int]:
    found: set[int] = set()
    for key in keys:
        found |= groups.get(key, set())
    return found


def _grouped[K](pairs: Iterable[tuple[K, int]]) -> dict[K, set[int]]:
    grouped: dict[K, set[int]] = {}
    for key, book_id in pairs:
        grouped.setdefault(key, set()).add(book_id)
    return grouped


def _isbns_of(rows: Iterable[Any]) -> dict[_Key, set[int]]:
    """The Books holding each ISBN key, from shelf rows read with `Index._read`'s
    columns."""
    return _grouped(
        (key, book_id)
        for book_id, isbn, _title, _author, _instance in rows
        if (key := _isbn_key(isbn)) is not None
    )


def _narrow_to_identifiers(
    schemes: tuple[BookIdentifierScheme, ...], identifiers: Iterable[tuple[BookIdentifierScheme, str]]
) -> _Narrow | None:
    """The identifiers of these schemes one record carries, in the three
    spellings `_Narrow.values` says, or `None` where it carries none."""
    values: set[str] = set()
    for scheme, value in identifiers:
        if scheme in schemes and (bare := value.strip()):
            values.update((bare, bare.upper(), bare.lower()))
    if not values:
        return None
    return _Narrow(isbn_patterns=(), values=frozenset(values))


class Index:
    """The Books one Member can see, keyed the way one source is matched.

    **Every candidate comes from `Shelf.seen_by`**, so no rung can name a Book
    the Member cannot see. The one off shelf set, from `Shelf.trashed_by`,
    answers only `InTrash`, and only for an ISBN. Both leave out a record
    set's Book (`_OUTSIDE_EVERY_SET`).
    """

    __slots__ = (
        "_by_identifier",
        "_by_title",
        "_in_trash",
        "_instance",
        "_ladder",
        "_visible",
    )

    def __init__(
        self,
        ladder: _Ladder,
        visible: set[int],
        instance: dict[int, int],
        by_identifier: dict[_Key, set[int]],
        by_title: dict[str, set[int]],
        in_trash: dict[_Key, set[int]],
    ) -> None:
        self._ladder = ladder
        self._visible = visible
        self._instance = instance
        self._by_identifier = by_identifier
        self._by_title = by_title
        self._in_trash = in_trash

    @classmethod
    def build(cls, db: Session, member_id: int, source: Source) -> Self:
        """Every Book on the Member's shelf, for an import asking once a row."""
        return cls._read(db, member_id, _LADDERS[source], narrow=None)

    @classmethod
    def _narrowed(
        cls,
        db: Session,
        member_id: int,
        source: Source,
        *,
        isbn: str | None = None,
        identifiers: Iterable[tuple[BookIdentifierScheme, str]] = (),
    ) -> Self:
        """Only the Books that could answer this one record, for a door asking
        once a request: every read is filtered by the record's own keys. An
        identifier is looked up through its index. An ISBN costs a scan of
        `instances.isbn` on the shelf and one in the trash view
        (`_past_the_shelf` says why).

        **Refused for a ladder that asks a title**, because the title rung
        would answer from the narrowed rows alone and miss every Book that
        shares the title without sharing an identifier.
        """
        ladder = _LADDERS[source]
        if ladder.title is not None:
            raise ValueError(f"{source} asks a title, which a narrowed index cannot answer")
        narrow = cls._narrow_for(ladder, isbn, identifiers)
        if narrow is None:
            # A record carrying none of this ladder's keys is answered by no
            # Book, so nothing is read for it.
            return cls(ladder, set(), {}, {}, {}, {})
        return cls._read(db, member_id, ladder, narrow=narrow)

    @staticmethod
    def _narrow_for(
        ladder: _Ladder, isbn: str | None, identifiers: Iterable[tuple[BookIdentifierScheme, str]]
    ) -> _Narrow | None:
        """The keys of this ladder's own that one record carries: its ISBN for
        an ISBN ladder, else its identifiers of the ladder's schemes. `None`
        where it carries none."""
        if ladder.schemes is not None:
            return _narrow_to_identifiers(ladder.schemes, identifiers)
        key = _isbn_key(isbn)
        if key is None:
            return None
        forms = set(isbn_utils.equivalent_forms(isbn) or [key])
        return _Narrow(
            isbn_patterns=tuple(sorted(_spelled_anywhere(form) for form in forms)),
            values=frozenset(),
        )

    @staticmethod
    def _past_the_shelf(
        db: Session, member_id: int, narrow: _Narrow | None, shelf: Shelf, columns: tuple[Any, ...]
    ) -> tuple[list[Any], dict[_Key, set[int]], dict[_Key, set[int]]]:
        """An ISBN ladder's reads, on the Shelf and in the trash view: the
        shelf rows the title rung and the identifier rung read, and the ISBNs
        on the shelf and in the trash. Apart from `_read`, so that the shelf
        alone ladder's branch there did not take `_read` past its recorded
        complexity.

        **Nothing is read past the viewer** (owner, Q222): a holder the Member
        cannot see decides nothing, and a narrowed read makes the same two
        statements whoever else holds the ISBN, so neither an answer nor its
        timing says that one does."""
        in_the_trash = Shelf.trashed_by(db, member_id).where(_OUTSIDE_EVERY_SET).select(Book.id, Book.isbn)
        if narrow is None:
            # The full build reads every shelf row, which the title rung needs.
            rows = shelf.select(*columns).all()
            trashed = in_the_trash.filter(Book.isbn.isnot(None)).all()
        else:
            # **A scan of `instances.isbn`, not its index**: an exact
            # comparison misses a row stored with hyphens or a lower case
            # x, which the full index finds through `isbn.parse`, and the
            # door then made a second Book. The patterns are a superset; a
            # row they find under another key answers nothing, because
            # `recognise` asks the record's own key alone.
            spelled = or_(*(Book.isbn.ilike(pattern, escape="\\") for pattern in narrow.isbn_patterns))
            rows = shelf.select(*columns).filter(spelled).all()
            trashed = in_the_trash.filter(spelled).all()
        in_trash: dict[_Key, set[int]] = _grouped(
            (key, book_id) for book_id, isbn in trashed if (key := _isbn_key(isbn)) is not None
        )
        by_identifier = _isbns_of(rows)
        return rows, by_identifier, in_trash

    @classmethod
    def _read(cls, db: Session, member_id: int, ladder: _Ladder, narrow: _Narrow | None) -> Self:
        shelf = Shelf.seen_by(db, member_id).where(_OUTSIDE_EVERY_SET)
        columns = (Book.id, Book.isbn, Book.title, Book.author, Book.instance_id)
        by_identifier: dict[_Key, set[int]]
        in_trash: dict[_Key, set[int]] = {}

        if ladder.schemes is None and not ladder.asks_off_the_shelf:
            # The shelf alone. Never narrowed: `_narrowed` refuses a ladder
            # asking a title, and `LOOKUP`, the one such ladder, asks one.
            rows = shelf.select(*columns).all()
            by_identifier = _isbns_of(rows)
        elif ladder.schemes is None:
            rows, by_identifier, in_trash = cls._past_the_shelf(db, member_id, narrow, shelf, columns)
        else:
            carrying = (
                shelf.select(BookIdentifier.value, BookIdentifier.scheme, Book.id)
                .join(BookIdentifier, BookIdentifier.instance_id == Book.instance_id)
                .filter(BookIdentifier.scheme.in_(ladder.schemes))
            )
            rows, by_identifier = cls._identified(carrying, narrow, shelf, columns)

        index = cls(
            ladder,
            visible=set(),
            instance={},
            by_identifier=by_identifier,
            by_title={},
            in_trash=in_trash,
        )
        for book_id, _isbn, title, author, instance in rows:
            index._admit(book_id, title, author, instance)
        return index

    @staticmethod
    def _identified(
        carrying: Query[Any], narrow: _Narrow | None, shelf: Shelf, columns: tuple[Any, ...]
    ) -> tuple[list[Any], dict[_Key, set[int]]]:
        """An identifier ladder's reads, all on the Shelf: the Books carrying
        each identifier, from `carrying`, its Books joined to their identifiers
        of the ladder's schemes, and the shelf rows the Index admits."""
        if narrow is not None:
            carrying = carrying.filter(BookIdentifier.value.in_(narrow.values))
        by_identifier: dict[_Key, set[int]] = _grouped(
            (pair, book_id)
            for value, scheme, book_id in carrying
            if (pair := _identifier_key(BookIdentifierScheme(scheme), value)) is not None
        )
        holders = set().union(*by_identifier.values())
        if narrow is None:
            rows = shelf.select(*columns).all()
        else:
            # Skipped when nothing carries the key, so an identifier held
            # only off the shelf costs exactly what one nobody holds does.
            rows = shelf.select(*columns).filter(Book.id.in_(holders)).all() if holders else []
        return rows, by_identifier

    def recognise(
        self,
        *,
        title: str,
        author: str | None = None,
        isbn: str | None = None,
        identifiers: Iterable[tuple[BookIdentifierScheme, str]] = (),
    ) -> Answer:
        """Which Book this record is. `title` should already be bounded the
        way it would be stored, or a record cannot find itself.

        `isbn` is read by a ladder keyed on ISBN and `identifiers` by one keyed
        on a scheme; each ladder ignores the other.
        """
        keys = self._identifier_keys(isbn, identifiers)
        held = _union(self._by_identifier, keys)
        if held:
            return self._settle(held)

        if self._ladder.title is not None:
            held = self._by_title.get(self._ladder.title(title, author), set())
            if held:
                return Resembles(frozenset(held)) if self._ladder.title_is_a_guess else self._settle(held)

        return self._off_the_shelf(keys)

    def _off_the_shelf(self, keys: set[_Key]) -> Answer:
        """The answer for a record no Book on the shelf holds: `InTrash` for an
        ISBN held in the trash view, else `Unknown`, whoever else holds it."""
        if self._ladder.schemes is None and (trashed := _union(self._in_trash, keys)):
            return InTrash(frozenset(trashed))
        return Unknown()

    def sees(self, book_id: int | None) -> bool:
        """Whether this Book is on the Member's shelf, as of the build."""
        return book_id is not None and book_id in self._visible

    def remember(self, book: Book) -> None:
        """Keep a Book this import just created findable by later rows.

        A file listing one book twice would otherwise create it twice.
        """
        if self._ladder.schemes is None and (key := _isbn_key(book.isbn)) is not None:
            self._by_identifier.setdefault(key, set()).add(book.id)
        self._admit(book.id, book.title, book.author, book.instance_id)

    def _admit(self, book_id: int, title: str, author: str | None, instance: int) -> None:
        self._visible.add(book_id)
        self._instance[book_id] = instance
        if self._ladder.title is not None:
            self._by_title.setdefault(self._ladder.title(title, author), set()).add(book_id)

    def _identifier_keys(
        self, isbn: str | None, identifiers: Iterable[tuple[BookIdentifierScheme, str]]
    ) -> set[_Key]:
        if self._ladder.schemes is None:
            key = _isbn_key(isbn)
            return {key} if key is not None else set()
        return {
            pair
            for scheme, value in identifiers
            if scheme in self._ladder.schemes and (pair := _identifier_key(scheme, value)) is not None
        }

    def _settle(self, held: set[int]) -> Answer:
        if len(held) == 1:
            return Seen(next(iter(held)))
        instances = {self._instance[book_id] for book_id in held}
        if self._ladder.copies_take_the_lowest and len(instances) == 1:
            return Seen(min(held))
        return Tied(frozenset(held))


def recognise_one(
    db: Session,
    member_id: int,
    source: Source,
    *,
    isbn: str | None = None,
    identifiers: Iterable[tuple[BookIdentifierScheme, str]] = (),
) -> Answer:
    """Which Book this one record is, reading only the Books that could answer
    it. The same answer `Index.build(...).recognise(...)` gives, for a ladder
    that asks no title, except an identifier stored in mixed case (`_Narrow`
    says why)."""
    carried = tuple(identifiers)
    index = Index._narrowed(db, member_id, source, isbn=isbn, identifiers=carried)
    # The title rung is refused for a narrowed index, so the title is never read.
    return index.recognise(title="", isbn=isbn, identifiers=carried)
