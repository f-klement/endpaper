"""What a stocktake found: the shelf as catalogued against the shelf as walked.

**Pure, and it imports nothing from the application**, so every decision is
testable without a request or a database. `routers/stocktakes.py` supplies what
was expected at the location, which of those copies are out on loan, and the
copies each scanned code names, all read through the Shelf; this decides what
each sighting accounts for.

A sighting stores the code and never a book id, so a merge, a purge or a
restore needs no policy for it: the copies a code names are resolved on read.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final


class StocktakeMatch(StrEnum):
    """How a scan named the copy it accounts for.

    **A kind, not a flag**, so another way of naming a copy joins as a value
    rather than a reshape. "File these here" moves only what the walker
    confirms, and offers every kind ticked but an ISBN (owner, Q42).
    """

    #: The copy's own accession label, or its existing number: exactly that copy.
    LABEL = "label"
    #: An ISBN: a title, so the copy chosen may be another copy of it.
    ISBN = "isbn"
    #: Chosen by the walker from a title or author search, for a copy carrying
    #: no code to scan (ticket 830): exactly that copy, as a label is.
    SEARCH = "search"


@dataclass(frozen=True)
class Sighting:
    """One scan, with the copies its code names.

    `candidates` are the visible copies the code names, the likeliest to stand
    on a shelf first, and empty when it names none. `match` is how the code
    names them: a label or a search names one copy, so naming it twice is one
    sighting; an ISBN is a title, so two scans of it are two copies.
    """

    code: str
    candidates: tuple[int, ...]
    match: StocktakeMatch = StocktakeMatch.ISBN

    @property
    def names_one_copy(self) -> bool:
        return self.match is not StocktakeMatch.ISBN


@dataclass(frozen=True)
class Reconciliation:
    """The five lists. Each copy is in at most one of the four id sets."""

    #: Expected here, not seen, and no open loan explains it: a search.
    missing: frozenset[int] = field(default_factory=frozenset)
    #: Expected here, not seen, and out on loan.
    on_loan: frozenset[int] = field(default_factory=frozenset)
    #: Seen, catalogued, not expected here: a misfiling.
    unexpected: frozenset[int] = field(default_factory=frozenset)
    #: Seen, but recorded as out on loan: a return never recorded.
    seen_while_out: frozenset[int] = field(default_factory=frozenset)
    #: Codes no copy is left to account for, verbatim and in scan order:
    #: reported, never created as a Book.
    unknown: tuple[str, ...] = ()
    #: Every seen copy, by how the sighting that accounted for it named it.
    matched: Mapping[int, StocktakeMatch] = field(default_factory=dict)


def reconcile(expected: frozenset[int], out: frozenset[int], sightings: Sequence[Sighting]) -> Reconciliation:
    """Account for each sighting against the copies expected at the location.

    `out` is every copy among the candidates and the expected with an open loan.
    A copy put aside for a pickup is not out here: it never left the library.
    """
    matched: dict[int, StocktakeMatch] = {}
    unknown: list[tuple[int, str]] = []
    for index, sighting in _in_claim_order(sightings):
        copy = _accounted_for(sighting, expected, out, matched.keys())
        if copy is not None:
            matched[copy] = sighting.match
        elif not _named_again(sighting, matched.keys()):
            unknown.append((index, sighting.code))
    seen = set(matched)
    unseen = expected - seen
    return Reconciliation(
        missing=frozenset(unseen - out),
        on_loan=frozenset(unseen & out),
        unexpected=frozenset(seen - expected - out),
        seen_while_out=frozenset(seen & out),
        unknown=tuple(code for _, code in sorted(unknown)),
        matched=matched,
    )


def _named_again(sighting: Sighting, seen: Collection[int]) -> bool:
    """Whether this sighting names one copy another sighting already accounted for.

    A copy's label and its existing number, or its label and a search tick, are
    two ways of naming one object, so the second adds nothing. Without this a
    copy ticked from a search after its label was scanned reads as unknown.
    """
    return sighting.names_one_copy and bool(sighting.candidates) and set(sighting.candidates) <= set(seen)


#: The order the kinds claim in: the surest first.
_CLAIM_ORDER: Final = (StocktakeMatch.LABEL, StocktakeMatch.SEARCH)


def _in_claim_order(sightings: Sequence[Sighting]) -> list[tuple[int, Sighting]]:
    """Each label once, then each search once, then every ISBN scan, each with its place in scan order.

    **A sighting naming one copy claims first** because an ISBN scan only
    guesses among a title's copies. In scan order alone, an ISBN scan of copy 2
    takes copy 1, the oldest, and copy 1's own label scanned next finds its copy
    taken: copy 2 reads missing and a label on the shelf unknown. A label claims
    before a search, so a copy both name is reported as its label named it.
    """
    first: dict[tuple[StocktakeMatch, str], int] = {}
    for index, sighting in enumerate(sightings):
        if sighting.names_one_copy:
            first.setdefault((sighting.match, sighting.code), index)
    claims = sorted(first.items(), key=lambda item: (_CLAIM_ORDER.index(item[0][0]), item[1]))
    ones = [(index, sightings[index]) for _, index in claims]
    isbns = [(index, sighting) for index, sighting in enumerate(sightings) if not sighting.names_one_copy]
    return ones + isbns


def _accounted_for(
    sighting: Sighting, expected: frozenset[int], out: frozenset[int], seen: Collection[int]
) -> int | None:
    """The copy this sighting accounts for, or None when no copy is left.

    An unseen candidate expected here comes first, one on the shelf before one
    recorded out, then the candidates' own order. So two copies of one title are
    two scans of one barcode, and a third scan with no copy left is a copy the
    catalogue does not hold.
    """
    unseen = [(position, copy) for position, copy in enumerate(sighting.candidates) if copy not in seen]
    if not unseen:
        return None
    return min(unseen, key=lambda pair: (pair[1] not in expected, pair[1] in out, pair[0]))[1]


#: The kinds of sighting that name exactly the copy they account for.
_NAMES_ITS_COPY: Final = frozenset({StocktakeMatch.LABEL, StocktakeMatch.SEARCH})


def proves_it_is_back(match: StocktakeMatch | None) -> bool:
    """Whether a sighting of this kind proves a copy recorded as out is on the shelf.

    **Only its own label or a walker's tick does** (ticket 844, owner Q189: a
    claimed copy seen comes back). An ISBN names a title, and `_accounted_for`
    gives an ISBN scan to an expected copy that is out before an unexpected
    one, so a scanner bounce on one copy, or a misfiled second copy scanned by
    ISBN, would read as the claimed copy: its loan returned, its fee stopped
    and the copy set aside for the next patron while it is still away.
    """
    return match in _NAMES_ITS_COPY
