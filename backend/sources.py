"""Which catalogues are asked about a book, and in what order.

**The rules only.** `settings_store.catalogue_sources` reads the stored row and
hands it here; `metadata.py` is given the answer rather than asking a database,
which is what keeps that module free of a `Session`.

**This module owns which sources are asked and in what order. It does not own
which source is believed** when two disagree about a field: that is
`_MATCH_PRECEDENCE` for the search path and `_preferred_source` for the lookup
path, both in `metadata.py`.

**One list cannot honestly drive both**, and the reason is not tidiness. The two
orders disagree about Open Library in opposite directions, the lookup path's
belief rule is computed per ISBN rather than being a list at all, and no
permutation of this roster reproduces today's search belief. The full argument is
in `docs/decisions.md`.
"""

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Final
from urllib.parse import urlsplit

import decoders
import isbn
import targets
from enums import (
    Capability,
    CatalogueSource,
    ClassificationScheme,
    CredentialKind,
    RegisteredCatalogue,
    Transport,
)


@dataclass(frozen=True)
class Measured:
    """What one source was measured to do, so the order can be derived and not asserted.

    **The numbers live here rather than only in prose**, because a number written
    in prose stops being re-derived and starts being copied. `test_sources.py`
    computes `DEFAULT_ORDER` from this table and compares, so a reorder that does
    not also restate the measurement fails rather than being reviewed.

    **The sample these came off is committed**, at
    `backend/tests/fixtures/catalogue_survey_2026_08_31.json`, 500 rows of one
    ISBN each with what every source answered and how long it took.
    `TestTheConstantsAreRederivableFromTheCommittedSample` recomputes every field
    below from it. So the numbers are checkable rather than asserted, and that
    was a deliberate choice against the cheaper one: three integers whose
    evidence lived in a working directory deleted when the work shipped would be
    a stated bound nobody could ever contradict, in a module whose whole subject
    is that a stated reason must be checkable.

    **What that does not buy, since the smaller claim is easy to read as the
    larger one.** It proves the constants describe **that recorded run**. It
    cannot prove the run was honest, because editing the table and the sample
    together defeats it, and it cannot prove a re-run would agree: these are live
    third party catalogues and the figures are dated. Re-deriving them against
    the world means re-running the probe, not running the suite.

    `answered` and `p90_seconds` come from **one** sample, which is what lets them
    be compared: `MEASURED`'s own docstring names it.
    """

    #: ISBNs this source returned a record for, of `of` asked.
    answered: int
    #: The sample size. Its own, because a source excluded from its denominator
    #: for refusing to answer has a smaller one than its neighbour.
    of: int
    #: Ninetieth percentile latency for one lookup, seconds, nothing else in
    #: flight. **p90 and not the mean**, because a tier is gathered and so costs
    #: its slowest member, and a mean hides the case that decides the budget.
    p90_seconds: float


#: What each lookup source that needs no credential does, measured 2026-08-30,
#: except the rows from the BNE's down, each of which says its own date.
#:
#: **The set is the sixteen that need nothing, which is two short of what a stock
#: install asks**, and the gap is the whole of what this heading has to be
#: careful about. The Argentine and Uruguayan national libraries each need a
#: login and ship one, so a household that has typed nothing does ask them; they
#: are absent here because these figures come from one pass and neither was in
#: that pass, and adding a row without re-running the pass would put a number
#: here that `Measured` promises is comparable with its neighbours and is not.
#: What each answers over the same committed sample is measured in `metadata`'s
#: block for it.
#: `tests/test_sources.py` binds this set to `LOOKUP_SOURCES - NEEDS_A_KEY` so a
#: source cannot quietly go unmeasured.
#:
#: **The sample**: ten frames of 50 domestic ISBNs, 500 in all, so a source with
#: a national remit is measured on the books it is for rather than on a global
#: average that would hide it.
#:
#: **Coverage and latency were measured in separate passes**, and a latency pass
#: is void if anything else is in flight against the same host. The committed
#: numbers come from a pass with nothing else running.
#:
#: These figures drive `ALWAYS_ASKED` through the tier rules below. Re-measure
#: with the committed sample rather than adjusting a row.
MEASURED: Final[dict[CatalogueSource, Measured]] = {
    CatalogueSource.DNB: Measured(answered=91, of=500, p90_seconds=0.258),
    CatalogueSource.K10PLUS: Measured(answered=210, of=500, p90_seconds=0.512),
    CatalogueSource.OENB: Measured(answered=55, of=500, p90_seconds=0.538),
    CatalogueSource.OPEN_LIBRARY: Measured(answered=237, of=500, p90_seconds=2.562),
    CatalogueSource.NLG: Measured(answered=37, of=500, p90_seconds=0.238),
    CatalogueSource.NKP: Measured(answered=59, of=500, p90_seconds=0.239),
    # **This column is a later pass on the same 500 books**, measured
    # 2026-09-05, where every other column comes from the pass this table's own
    # heading dates, and that is said here rather than left for a reader to
    # infer from the fixture. The
    # comparison `Measured` promises is therefore exact for the coverage counts,
    # which are a property of the books, and approximate for `p90_seconds`,
    # which is a property of a day's network. It ranks **sixth** in the tail,
    # two books behind the NKP, and the tail is ordered on `TAIL_MARGINAL` and
    # `TAIL_INSIDE_REMIT` rather than on latency, so a latency figure could not
    # move its position at all.
    CatalogueSource.BNE: Measured(answered=57, of=500, p90_seconds=0.276),
    # **A third date on the same 500 books**, 2026-11-16, for the BNE's reason:
    # the counts compare exactly and the latency approximately. 9 answers, none
    # in a Polish frame because the sample has none. What it answers on Polish
    # books is in `metadata`'s block for it.
    CatalogueSource.BN_PL: Measured(answered=9, of=500, p90_seconds=0.446),
    # The same pass and the same caveat. A union catalogue, so 70 answers in
    # every frame. It ranks third of the nine a tier may hold, behind the DNB's
    # 91. **Its p90 here is a property of this sample**: 0.367s is mostly empty
    # answers, and on fifty Swedish books, where every answer carries a union's
    # holdings, it is 2.134s. `metadata`'s block for it carries both.
    CatalogueSource.LIBRIS: Measured(answered=70, of=500, p90_seconds=0.367),
    # The same date and the same caveat. A national library holding foreign
    # editions, so 35 answers over eight frames and none Danish, since the
    # sample holds no Danish frame. What it answers on Danish books is in
    # `metadata`'s block for it.
    CatalogueSource.KB_DK: Measured(answered=35, of=500, p90_seconds=0.64),
    # The same date and the same caveat. A union catalogue: 48 answers over
    # seven frames.
    CatalogueSource.BIBSYS: Measured(answered=48, of=500, p90_seconds=0.362),
    # The same date and the same caveat. A union catalogue: 32 answers over six
    # frames.
    CatalogueSource.MELINDA: Measured(answered=32, of=500, p90_seconds=0.251),
    # **A fourth date**, 2026-11-17, for the BNE's reason, and each of these
    # three is one lookup through the Z39.50 door with its ISBN-10 retry, so
    # the p90 is the whole lookup. A union catalogue: 99 answers over nine
    # frames, Italian 45 the most. It is the one source the tier rule refuses
    # on what it adds rather than on what it answers: `TIER_MAX_CONCENTRATION`.
    CatalogueSource.SBN: Measured(answered=99, of=500, p90_seconds=0.337),
    # The same date and the same caveat. 37 of its 40 answers are Portuguese,
    # and at 1.552s it is the one source outside `FIRST_TIER_BUDGET_SECONDS`
    # but Open Library. What a lookup that reaches it pays is in `metadata`'s
    # block for it.
    CatalogueSource.PORBASE: Measured(answered=40, of=500, p90_seconds=1.552),
    # The same date and the same caveat. 2 answers, both Austrian, because the
    # sample has no Hungarian frame; what it answers on Hungarian books is in
    # `metadata`'s block for it.
    CatalogueSource.OSZK: Measured(answered=2, of=500, p90_seconds=0.076),
    # The same date and the same caveat, a later pass that day. 16 answers: 10
    # in the Czech frame, which shares `978-80` with Slovak publishing, and 6
    # Austrian and German editions. The sample has no Slovak frame; what it
    # answers on Slovak books is in `metadata`'s block for it. Timed with an
    # ISBN-10 retry the row no longer makes, so the p90 is an upper bound.
    CatalogueSource.SNK: Measured(answered=16, of=500, p90_seconds=0.066),
}

#: What the best tier of each size answers, of the same 500 ISBNs as `MEASURED`.
#:
#: **A union, which is exactly what `MEASURED` cannot express.** Two sources that
#: answer the same books are worth less together than two that miss different
#: ones, and a per source table has no way of saying so. Each entry is the best
#: tier of that size that `FIRST_TIER_BUDGET_SECONDS` allows: K10plus alone,
#: then K10plus with the DNB, then both with LIBRIS, then those three with the
#: SNK, then those four with the BN_PL, and from six on each size adds one book
#: or none, up to all ten. That is every source the tier **rule** allows, which
#: is narrower than every source inside the budget: fourteen are inside the
#: budget and ten are inside it and are not refused by
#: `TIER_MAX_CONCENTRATION`. The SNK is among the ten because it adds 4 books to
#: the pair that ships, fewer than `SLOT_MUST_EARN`, so its concentration is
#: not read; all 4 are Czech.
#:
#: **It exists to pin the tier's size against something other than the tier.**
#: Without it, a guard that derives the tier from `MEASURED` slices with
#: `ALWAYS_ASKED` and so agrees with any size it is given: a critic raised the
#: constant to 3 and moved the OENB up to match, and the guard named for the
#: tier rule passed. Now the slots have to earn their places one at a time.
#:
#: Recomputed from the committed sample beside `MEASURED`, and subject to the
#: same limit: it is evidence about that run and not about a re-run.
#:
#: **Over the sources a tier may hold, which is narrower than "inside the
#: budget".** `TIER_MAX_CONCENTRATION` keeps four catalogues out, and it has to
#: be applied here as well or this table would price a tier that cannot be
#: built: the best pair of everything inside the budget is K10plus with the NKP
#: at **254**, against **222** for the pair that ships. That pair reaches 42
#: books the shipping pair does not, and **40 of the 42 are Czech**. The BNE,
#: the NLG and the SBN pairs are the same shape, at 250, 244 and 243.
TIER_UNION: Final[dict[int, int]] = {
    1: 210,
    2: 222,
    3: 228,
    4: 232,
    5: 235,
    6: 236,
    7: 237,
    8: 238,
    9: 238,
    10: 238,
}

#: How much of what a source adds to the tier may sit in one frame and still be
#: asked on **every** lookup.
#:
#: **It decides the tier's size, and its membership wherever a concentrated
#: source answers more than a member.** Membership ranks by pooled rate, which
#: the SBN's 99 would win against the DNB's 91; the size rule unions rather than
#: ranks, so without a concentration bound the arithmetic demands a third
#: concurrent request from every install everywhere to serve one frame.
#:
#: **Concentration rather than a count of frames answered**, because a source
#: answering a little in many frames and one answering everything in one frame
#: are different propositions for a household that is in none of them.
#:
#: **Read over the books a source adds to the rest of the tier, not over
#: everything it answers**, the owner's ruling of 2026-11-17. A union catalogue
#: holds foreign editions the tier already has, so over all its answers it reads
#: general while what it adds is one country's. The SBN is that shape: 45% of
#: its 99 answers are Italian, which passes, and 26 of the 30 books it adds to
#: the DNB and K10plus are, 87%, which does not. The DNB adds 12 to K10plus at
#: 50%, so the pair that ships is unchanged; its margin is a few books, and a
#: crossing fails `test_the_tier_holds_the_sources_that_answer_most_inside_the_budget`
#: rather than passing quietly. A source that adds fewer books than
#: `SLOT_MUST_EARN` is not read at all: a share of a handful of books is noise
#: rather than a remit, and as a third slot the slot rule refuses it anyway.
TIER_MAX_CONCENTRATION: Final = 2 / 3

#: For each source asked one at a time, how many of the books the leading tier
#: missed it answers, over the same 500 and the frames committed beside them.
#:
#: **The tail's rule is marginal and no per source count can express it.** In
#: the order below, the pooled counts read 37, 9, 35, 99, 40, 2, 16, 237, 55,
#: 59, 57, 70, 32 and 48, and the answers to books the leading pair missed 34,
#: 30, 29, 26, 25, 17, 4, 90, 1, 43, 40, 9, 7 and 7. So the pooled rule would ask the
#: SBN second, LIBRIS third and the OeNB ahead of the NLG; the books the tier
#: missed put LIBRIS and the two Nordic union catalogues last.
#:
#: **A source with a remit is counted only on the ISBNs inside it**: they are
#: all it is ever asked about. Where the sample holds them that is the sample,
#: as for the NLG's Greek frame and the OeNB's `978-3` books. Where it holds
#: none, a frame of 50 drawn the way the sample's frames were is committed
#: beside it, and every row is counted over that too. There are three: Polish,
#: Danish and Hungarian, 50 ISBNs each from Wikidata by publisher country,
#: measured 2026-11-16, with the SBN, PORBASE, OSZK and SNK columns 2026-11-17.
#: Of the 278 books in the 500 the leading pair missed, the rows below answer
#: 34, 0, 0, 26, 25, 0, 4, 82, 1, 42, 40, 6, 3 and 2; of the 39 in the Polish
#: frame, 0, 30, 0, 0, 0, 0, 0, 4, 0, 0, 0, 0, 2 and 0; of the 39 in the Danish
#: one, 0, 0, 29, 0, 0, 0, 0, 1, 0, 0, 0, 3, 1 and 4; of the 22 in the
#: Hungarian one, 0, 0, 0, 0, 0, 17, 0, 3, 0, 1, 0, 0, 1 and 1. Each figure here
#: is the sum. The Italian and Portuguese books are the sample's own frames, and
#: so are the SNK's: its remit is `978-80`, which Czech and Slovak publishers
#: share and the sample's Czech frame holds, so it is counted on those fifty
#: and no Slovak frame is committed. **A frame is
#: committed for a remit and for nothing else**: a country frame for a source
#: with no remit would count its own catalogue's books over every other row's,
#: and that row is ranked on the whole sample like the rest.
#:
#: **The rule, the owner's of 2026-11-16.**
#: Two adjacent rows where **one has a remit and the other none** are compared
#: on that row's ISBNs alone, the counts in `TAIL_INSIDE_REMIT`: for a `978`
#: ISBN in a named group, a swap of the two changes the walk for no other book,
#: since the remitted row is never asked about one. **A `979` ISBN, or one whose
#: group `isbn.registration_group` cannot name, is the exception**: `_serves`
#: asks every remitted row about it, so such a lookup asks every remitted row
#: ahead of Open Library before it, where none is likely to answer, at the cost
#: `SERVES_GROUPS` states. The owner accepted that cost. Two rows that **both have a remit, or
#: neither**, are compared on this table.
#:
#: Read pairwise, that admits more than one order wherever a remitted row beats
#: one unremitted row on its own ISBNs and loses to a later one, so the order is
#: built rather than checked pair by pair. The unremitted rows go by this table,
#: and each remitted row goes **ahead of the first unremitted row it beats** on
#: its own ISBNs, or last if it beats none; remitted rows meeting at one place go
#: by this table. A tie is not a win, so on equal counts the unremitted row,
#: which also answers other books, stays ahead. That order satisfies every
#: adjacent comparison above, so the rule cannot cycle.
#: `test_the_tail_is_ordered_by_how_often_it_answers_what_the_tier_missed`
#: builds it and compares; the tie break is pinned beside it.
#:
#: **What it gives today.** On its Greek books the NLG answers 34 and Open
#: Library 4, on its Polish ones the BN_PL 30 and Open Library 4, on its Danish
#: ones the Royal Danish Library 29 and Open Library 1, and on its `978-3` ones
#: the OeNB 1 and Open Library 3, against 0 for the NKP. On its Italian books
#: the SBN answers 26 and Open Library 13, on its Portuguese ones PORBASE 25
#: and Open Library 11, on its Hungarian ones the OSZK 17 and Open Library 3,
#: and on its `978-80` ones the SNK 4 and Open Library 1, against 40 for the
#: NKP. So the NLG, the BN_PL, the Royal Danish Library, the SBN, PORBASE, the
#: OSZK and the SNK go ahead of Open Library, in that order by this table, and
#: the OeNB behind Open Library and ahead of the NKP.
#:
#: **Two unremitted rows tie, Melinda and BIBSYS at 7**, and the rule says
#: nothing about a tie between two rows it compares on this table. Melinda goes
#: first because it is the faster, p90 0.251s against 0.362s, which is the
#: cheaper of the two to ask on a walk the other would answer.
#:
#: **This is where a concentrated source earns its place.** The NKP is kept out
#: of the tier by `TIER_MAX_CONCENTRATION` and still sits ahead of LIBRIS,
#: which answers more books overall, because what the tail is asked for is
#: precisely the books the tier could not find. The rule decides **where** a
#: national catalogue is asked, never whether.
#:
#: Google Books is absent for `MEASURED`'s reason: it is metered, a default
#: install has no key, and its position is a metering rule rather than a coverage
#: one.
TAIL_MARGINAL: Final[dict[CatalogueSource, int]] = {
    CatalogueSource.NLG: 34,
    CatalogueSource.BN_PL: 30,
    CatalogueSource.KB_DK: 29,
    CatalogueSource.SBN: 26,
    CatalogueSource.PORBASE: 25,
    CatalogueSource.OSZK: 17,
    CatalogueSource.SNK: 4,
    CatalogueSource.OPEN_LIBRARY: 90,
    CatalogueSource.OENB: 1,
    CatalogueSource.NKP: 43,
    CatalogueSource.BNE: 40,
    CatalogueSource.LIBRIS: 9,
    CatalogueSource.MELINDA: 7,
    CatalogueSource.BIBSYS: 7,
}

#: For each tail source with a remit, what it and each tail source with none
#: answer of the books the leading pair missed **inside that remit**: 46 Greek,
#: 38 Polish, 37 Danish, 5 in `978-3`, 30 Italian, 33 Portuguese, 20
#: Hungarian and 41 in `978-80`, over the sample and the frames as
#: `TAIL_MARGINAL` counts them.
#:
#: Only the pairs `TAIL_MARGINAL`'s rule compares this way are here, a remitted
#: row against an unremitted one. Two remitted rows are compared on
#: `TAIL_MARGINAL`, so what the OeNB answers of Polish books, which it is never
#: asked about, is no figure anything reads.
TAIL_INSIDE_REMIT: Final[dict[CatalogueSource, dict[CatalogueSource, int]]] = {
    CatalogueSource.NLG: {
        CatalogueSource.NLG: 34,
        CatalogueSource.OPEN_LIBRARY: 4,
        CatalogueSource.NKP: 0,
        CatalogueSource.BNE: 0,
        CatalogueSource.LIBRIS: 1,
        CatalogueSource.MELINDA: 2,
        CatalogueSource.BIBSYS: 0,
    },
    CatalogueSource.BN_PL: {
        CatalogueSource.BN_PL: 30,
        CatalogueSource.OPEN_LIBRARY: 4,
        CatalogueSource.NKP: 0,
        CatalogueSource.BNE: 0,
        CatalogueSource.LIBRIS: 0,
        CatalogueSource.MELINDA: 2,
        CatalogueSource.BIBSYS: 0,
    },
    CatalogueSource.KB_DK: {
        CatalogueSource.KB_DK: 29,
        CatalogueSource.OPEN_LIBRARY: 1,
        CatalogueSource.NKP: 0,
        CatalogueSource.BNE: 0,
        CatalogueSource.LIBRIS: 2,
        CatalogueSource.MELINDA: 0,
        CatalogueSource.BIBSYS: 4,
    },
    CatalogueSource.OENB: {
        CatalogueSource.OENB: 1,
        CatalogueSource.OPEN_LIBRARY: 3,
        CatalogueSource.NKP: 0,
        CatalogueSource.BNE: 0,
        CatalogueSource.LIBRIS: 0,
        CatalogueSource.MELINDA: 0,
        CatalogueSource.BIBSYS: 0,
    },
    CatalogueSource.SBN: {
        CatalogueSource.SBN: 26,
        CatalogueSource.OPEN_LIBRARY: 13,
        CatalogueSource.NKP: 0,
        CatalogueSource.BNE: 0,
        CatalogueSource.LIBRIS: 2,
        CatalogueSource.MELINDA: 1,
        CatalogueSource.BIBSYS: 0,
    },
    CatalogueSource.PORBASE: {
        CatalogueSource.PORBASE: 25,
        CatalogueSource.OPEN_LIBRARY: 11,
        CatalogueSource.NKP: 1,
        CatalogueSource.BNE: 1,
        CatalogueSource.LIBRIS: 1,
        CatalogueSource.MELINDA: 0,
        CatalogueSource.BIBSYS: 0,
    },
    CatalogueSource.OSZK: {
        CatalogueSource.OSZK: 17,
        CatalogueSource.OPEN_LIBRARY: 3,
        CatalogueSource.NKP: 1,
        CatalogueSource.BNE: 0,
        CatalogueSource.LIBRIS: 0,
        CatalogueSource.MELINDA: 1,
        CatalogueSource.BIBSYS: 1,
    },
    CatalogueSource.SNK: {
        CatalogueSource.SNK: 4,
        CatalogueSource.OPEN_LIBRARY: 1,
        CatalogueSource.NKP: 40,
        CatalogueSource.BNE: 0,
        CatalogueSource.LIBRIS: 0,
        CatalogueSource.MELINDA: 0,
        CatalogueSource.BIBSYS: 0,
    },
}

#: What one more concurrent slot has to answer before it is worth its request.
#:
#: Ten books per 500, and like `FIRST_TIER_BUDGET_SECONDS` it is a statement of
#: intent placed in a gap rather than a threshold fitted to the roster. The
#: second slot earns **12** and the third earns **6**, so every value from 7 to
#: 12 gives the same answer, and
#: `test_the_slot_threshold_is_not_fitted_to_this_roster` sweeps that rather
#: than asserting it. **The gap was [3, 35] before the NLG joined and the 020
#: rule changed**, and 10 sits 60.0% into the narrower one, which is inside that
#: test's bound and closer to an edge than it was.
#:
#: The cost the other side of it is not in this file and is the reason the
#: number is not lower: a slot is an outbound request on every lookup of every
#: install, against catalogues that are free to us and not free to run.
SLOT_MUST_EARN: Final = 10

#: How slow a source may be and still be asked on **every** lookup.
#:
#: **A statement of intent, not a threshold fitted to the roster.** Somebody is
#: standing at a shelf with a phone when this runs, and one second is what this
#: project is willing to spend before the first answer. The roster is nowhere
#: near it: the slowest source inside the budget is 0.538s (the OENB, which is
#: not in the tier) and the only one outside is
#: 2.562s, so every bound from 0.512s up to but not including 2.562s picks the
#: same tier. The endpoint is exclusive and that is not pedantry: at exactly
#: 2.562s Open Library qualifies and wins on coverage, so the tier changes.
#:
#: **The guard states that slack as a proportion of the interval, not in
#: seconds**, and that was a correction. An absolute floor of half a second left
#: 54ms of margin: K10plus need only remeasure at 0.500s, which is inside the
#: OENB's own run to run spread, and the guard would fail with no decision
#: changing. A proportion also survives a roster that is uniformly faster or
#: slower, where an absolute floor quietly becomes a different rule.
#: `test_the_budget_is_not_a_threshold_fitted_to_this_roster` asserts that across
#: the whole interval rather than leaving it as a claim.
FIRST_TIER_BUDGET_SECONDS: Final = 1.0

#: Every source, in the order a new install asks them.
#:
#: **The order decides latency and which records are merged, never coverage.**
#: `metadata.lookup` asks every enabled source until one answers, so the set of
#: ISBNs the chain resolves is the same under any permutation: modelled over
#: seven candidate orders against the 500 ISBN sample, **395 of 500 under every
#: one of them**. A reorder is never the fix for a book the chain misses.
#:
#: **That modelling ran over the seven sources that needed no credential then**,
#: which is eleven short of what a stock install asks now: the Argentine and
#: Uruguayan rows ship the logins their libraries publish, and the BN_PL,
#: LIBRIS, the three Nordic catalogues and the four Z39.50 ones arrived after
#: it. It is left as measured rather than bumped: the conclusion is that
#: permutation does not move coverage, and adding a source the modelling never
#: permuted would not support it. The BN_PL answers no book of the 500 that the
#: seven do not, LIBRIS one, BIBSYS and the Royal Danish Library one more
#: between them and Melinda one, so the twelve answer 398; the SBN adds 15,
#: PORBASE 16 more and the OSZK and the SNK none, so the sixteen that need
#: nothing answer 429.
#:
#: **The first tier is a latency budget.** `ALWAYS_ASKED` sources are gathered,
#: so the tier costs its slowest member rather than their sum, and membership is
#: *most likely to answer inside `FIRST_TIER_BUDGET_SECONDS` in more than one
#: frame*, deliberately not *most authoritative*. Promoting a source here changes
#: whether it is asked, never whether it is believed: belief is
#: `_preferred_source` per ISBN on the lookup path and `_MATCH_PRECEDENCE` on the
#: search path.
#:
#: The derivation, the seven modelled orders and the concentration rule are in
#: `docs/decisions.md`.
DEFAULT_ORDER: Final[tuple[CatalogueSource, ...]] = (
    CatalogueSource.DNB,
    CatalogueSource.K10PLUS,
    CatalogueSource.NLG,
    CatalogueSource.BN_PL,
    CatalogueSource.KB_DK,
    CatalogueSource.SBN,
    CatalogueSource.PORBASE,
    CatalogueSource.OSZK,
    CatalogueSource.SNK,
    CatalogueSource.OPEN_LIBRARY,
    CatalogueSource.OENB,
    CatalogueSource.NKP,
    CatalogueSource.BNE,
    CatalogueSource.LIBRIS,
    CatalogueSource.MELINDA,
    CatalogueSource.BIBSYS,
    # **After every measured source and before the metered one**, which is the
    # rule for a source `MEASURED` does not cover: it cannot be ranked against
    # the tail's marginal counts, and putting it behind Google Books would spend
    # quota before a free source had been asked. `TAIL_MARGINAL` therefore does
    # not name it and `test_the_tail_is_ordered_by_how_often_it_answers_what_the_tier_missed`
    # steps over it. What it does answer is measured in `metadata`'s block for
    # it, against the same committed sample: it is a credentialled source and so
    # outside the pass those figures come from. The BNU is placed by the same
    # rule, and behind the BNA because it arrived second rather than because it
    # was measured against it.
    CatalogueSource.BNA,
    CatalogueSource.BNU,
    CatalogueSource.GOOGLE_BOOKS,
    CatalogueSource.BNF,
    CatalogueSource.LOC,
)

#: The sources that can answer an ISBN lookup.
#:
#: BNF and LOC are absent because neither was worth an ISBN request. The
#: measured reason is in `metadata.py`'s chain comment: the Library of Congress
#: answered 2 of 10, and both were covered by something else.
#: **Derived from the rows rather than written out**, which is the change this
#: ticket is. The capability was a Python set here and a dispatch table in
#: `metadata`, kept equal by a test; it is one field on one row now, so there is
#: nothing left for two lists to disagree about. What still has to be checked is
#: a different question, and `metadata.resolve` is where it went: whether the
#: reader a row names can actually read what the target answers with.
LOOKUP_SOURCES: Final[frozenset[CatalogueSource]] = frozenset(
    source for source, target in targets.SEEDED.items() if target.can(Capability.ANSWERS_ISBN)
)

#: The sources that can answer a title search.
#:
#: **Not "all of them" any more, and there are two exceptions with two
#: different kinds of reason.** This was `frozenset(DEFAULT_ORDER)` with a
#: comment saying every source answers a title search, which was true until the
#: Czech National Library joined.
#:
#: **The NKP's exception is the server's.** That target renders **one populated
#: record per response** whatever page size is asked for, measured across three
#: queries and four page sizes on 2026-08-31, so ten candidates would be ten
#: sequential requests to somebody else's free catalogue inside a 4.0s shared
#: deadline. Its ISBN lookup wants one record and gets one, 20 of 20, so that
#: path is unaffected.
#:
#: **The BNE's exception is ours, and it is a default rather than a finding.**
#: Its search works: 30 records, which is what a `search_multiplier` of 3 asks
#: for a limit of 10 and is the shape every other search row carries, answers in
#: 1.117s median over 15 samples. **This row's own search columns are zero**,
#: because it answers no search, so `search_records` on it returns 0 rather than
#: 30: the figure is what enabling it would cost, not what it asks today. Nobody has measured what a search
#: there would **find** that this roster does not, and no incumbent has that
#: measurement either: the BnF and the LoC hold search slots on the reverse
#: argument, that neither was worth an ISBN request. So this is not a bar the
#: BNE failed and the others passed. It is the conservative default for a source
#: nobody has measured on this path, taken because the cheap version of the
#: question is not free either: at 50 records the same target costs 2.448 to
#: 5.911s against a 4.0s whole fan out. Flipping it needs a measurement, not an
#: argument.
#:
#: **Derived from the rows**, and the sentence this replaces is worth keeping in
#: view: it said this was written out rather than derived, because a derivation
#: would have to encode the exception anyway. That was true while the alternative
#: was deriving it from `DEFAULT_ORDER` minus a special case. It is not true of
#: this derivation, because the exception is now the thing being read:
#: `targets.SEEDED[CatalogueSource.NKP]` does not declare
#: `Capability.ANSWERS_TITLE_SEARCH`, on the row, with the measurement beside it.
SEARCH_SOURCES: Final[frozenset[CatalogueSource]] = frozenset(
    source for source, target in targets.SEEDED.items() if target.can(Capability.ANSWERS_TITLE_SEARCH)
)

#: Catalogues whose title search does not fit the default deadline, so the
#: default search leaves them out and a reader has to ask for them.
#:
#: **Named `SLOW_SEARCHES` and not `SLOW`, because this module already bounds
#: how slow a source may be.** `FIRST_TIER_BUDGET_SECONDS` bounds an ISBN lookup
#: at 1.0s to earn a place in the gathered tier: a different path, a different
#: statistic and a different bound. One word covering both is how a reader comes
#: to apply one measurement to the other.
#:
#: A subset of `SEARCH_SOURCES`, never of the lookup path.
SLOW_SEARCHES: Final[frozenset[CatalogueSource]] = frozenset()

#: Sources that cost money per request, so asking one for a book another source
#: already answered is a bill for nothing. See `Plan.lookup_together`.
METERED: Final[frozenset[CatalogueSource]] = frozenset(
    source for source, target in targets.SEEDED.items() if target.can(Capability.METERED)
)

#: Sources that need a credential the household supplies, so an install without
#: one has a provider in the list that can never answer. The settings screen
#: says so rather than leaving it as the silent cause of "why is this not
#: working". `settings_store.ready_sources` is the single answer to whether
#: there is one, over both stores: a settings row for Google Books' key, and a
#: sealed `catalogue_credentials` row for anything else.
#:
#: **Free and credentialled is a real combination now, and this set no longer
#: equals `METERED`.** The Argentine and Uruguayan national libraries each
#: publish their own login on a page for librarians, so the credential costs
#: nothing and still has to be presented before the source answers anything. The two properties were one
#: set until it joined, and `Plan.lookup_together` bars a **metered** source from
#: the gathered tier rather than a credentialled one, which is the reading that
#: had to be checked rather than assumed when they came apart.
#:
#: **This is much of the chain's coverage, and most installs do not have it.**
#: The sources a stock install asks answer 441 of the 500 ISBNs behind `MEASURED` and miss
#: 59, and outside German language publishing they miss 55 of 400. #91
#: measured the same books with a key: Italy 36% missed keyless against 0% with
#: one, Greece 86% against 54%. So "the chain covers this country" is a claim
#: about a keyed install, and it is worth saying wherever the chain's coverage
#: is described rather than being left for a household to discover.
#:
#: **441 and not 429, and which twelve books moved is measured rather than
#: assumed.** The two credentialled sources ship the logins their own libraries
#: publish, and `metadata`'s block for each measures what it answers that the rest
#: miss, over the same committed sample: **4** for the Argentine catalogue and
#: **8** for the Uruguayan one, which the Argentine catalogue was asked about and
#: does not hold. All twelve are in their own country's frame, so the figure
#: outside German language publishing moves by the same twelve. The 8
#: recomputes from the sample's `bnu` column in `tests/test_sources.py`; the 4
#: does not, because the Argentine pass committed no column.
#:
#: The 395 stays stated because it is what was measured and because it is the
#: figure for an install that pins both `CATALOGUE_CREDENTIAL_BNA` and
#: `CATALOGUE_CREDENTIAL_BNU` to something it cannot use: the sources that need
#: no credential at all answer 429 of the 500 and miss 71. The first
#: seven answered 395; the BN_PL adds no book to them, LIBRIS one, an Italian
#: edition, BIBSYS and the Royal Danish Library one between them, a Brazilian
#: book both hold, and Melinda one, a Greek book. Nothing else in the chain
#: holds any of those three. The SBN then adds 15, all Italian, PORBASE 16, all
#: Portuguese, and the OSZK and the SNK none.
#:
#: **"Most of the chain's coverage" was true when it was written and is not
#: now**, which is why this paragraph says "much". Five things moved the free
#: figure from 300 to 441 on the same 500 books: three national catalogues, the
#: `020 $q` rule in `marc_fields.Fields.isbn`, which was refusing 51 records
#: the sources already held, two more catalogues arriving with their logins, and
#: the two Z39.50 union and national catalogues for Italy and Portugal. The
#: Greek figure above is the sharpest case, and it moved in
#: two steps rather than one: **7 of 50 keyless before either change, 8 with the
#: `020` fix alone, and 39 with the NLG**, none of it involving a key.
NEEDS_A_KEY: Final[frozenset[CatalogueSource]] = frozenset(
    source for source, target in targets.SEEDED.items() if target.can(Capability.NEEDS_A_CREDENTIAL)
)

#: The sources whose credential is an institution's login rather than this
#: deployment's own key: `targets.Target.credential_kind`.
#:
#: **The one subject both credential loops in `settings_store` range over**, the
#: one that admits a source to the plan on a held login and the one that
#: resolves the login its request carries. One set rather than a predicate at
#: each, because a source in the first and not the second goes out
#: unauthenticated with nothing saying so.
#: `metadata.resolve` refuses a LOGIN row whose door carries none, at boot, so
#: every member here is a row whose request a login can ride.
#:
#: `SHIPS_A_CREDENTIAL` below is a subset by construction:
#: `targets.Target._check_waivers` refuses a shipped pair on any other kind.
NEEDS_A_LOGIN: Final[frozenset[CatalogueSource]] = frozenset(
    source for source, target in targets.SEEDED.items() if target.credential_kind is CredentialKind.LOGIN
)

#: The sources this build carries a login for, because their library publishes
#: one about itself.
#:
#: **A subset of `NEEDS_A_KEY`, not a third thing.** Needing a credential is a
#: property of the catalogue and does not change when a default ships; what
#: changes is whether a household that has typed nothing has one. So this is the
#: difference between "asks for a login" and "has not got one", and it is why
#: `STOCK_INSTALL_ASKS` below is not `LOOKUP_SOURCES - NEEDS_A_KEY`.
#:
#: `targets.ShippedCredential` is why any of these exist. Derived from the rows,
#: so a second one is a field on a row rather than a list to remember.
SHIPS_A_CREDENTIAL: Final[frozenset[CatalogueSource]] = frozenset(
    source for source, target in targets.SEEDED.items() if target.shipped_credential is not None
)

#: The lookup sources a household that has configured nothing actually asks.
#:
#: **Named because it stopped being expressible as a subtraction.** It was
#: `LOOKUP_SOURCES - NEEDS_A_KEY`, then `- METERED` before that, and each time
#: the two expressions had never disagreed until one source arrived that
#: separated them. A source that needs a login **and ships one** is that source
#: here, so the set an install runs is larger than the set that needs nothing.
#:
#: **Coverage sentences bind to a name, and the name has to mean what it says.**
#: A measurement taken over one set does not become a measurement over a larger one because the set grew, so
#: what needs no credential keeps a name of its own beside this one.
STOCK_INSTALL_ASKS: Final[frozenset[CatalogueSource]] = LOOKUP_SOURCES - (NEEDS_A_KEY - SHIPS_A_CREDENTIAL)

#: How many enabled lookup sources are asked **together** before the rest are
#: asked one at a time.
#:
#: A cost bound rather than a taste: an ordinary lookup makes this many outbound
#: requests whatever the household puts in the list, so reordering cannot turn
#: every lookup into an eighteen way fan out. **Eighteen, not twenty**, and the number is
#: `LOOKUP_SOURCES` rather than the roster: two of the twenty answer a title
#: search only and are never asked about an ISBN at all. What a household changes is
#: **which** sources fill the slots, which is the whole point of the control.
#:
#: **Three was measured and refused, #115, and re-measured and refused again on
#: a roster with three more candidates.** Every modelled time below is against
#: 1.435s, the chain before the BN_PL, LIBRIS and the Nordic catalogues
#: joined it; `SERVES_GROUPS` gives today's. Open Library is outside
#: `FIRST_TIER_BUDGET_SECONDS` and Google Books is metered, so the candidates
#: are the OENB and, but for `TIER_MAX_CONCENTRATION`, the NKP, the BNE and the
#: NLG.
#:
#: **The OENB is nearly free in wall clock and buys nothing.** The tier is
#: gathered and it is barely slower than K10plus, p90 0.513s becoming 0.574s,
#: and it takes a round trip off the miss path, so it models **0.012s** faster
#: over the whole 500, 1.435s to 1.423s. What it buys is **0 books**: it answers
#: 1 of the 278 the pair missed, and the tail reaches that one anyway.
#:
#: **The three national catalogues are the best third slots on every pooled
#: number and are refused on a different one.** The BNE models 0.190s faster,
#: 1.435s to 1.244s; the NLG 0.162s faster, to 1.273s; the NKP 0.160s, to
#: 1.275s. All three buy **0 books**, because the tail reaches everything they
#: would. Per frame each saving is concentrated the way that catalogue's
#: coverage is: the BNE answers 47 of its 57 in the Spanish frame and the NKP 49
#: of its 59 in the Czech one, and what the slot costs is a request on every
#: lookup of every install everywhere, including every install that will never
#: see a Spanish or a Czech ISBN. `TIER_MAX_CONCENTRATION` is where that is
#: decided.
#:
#: **The strongest candidate being the one the rule refuses is why the rule was
#: changed rather than the constant raised**, and the roster has now produced
#: that shape twice. The retired `TIER_FRAMES_MINIMUM` asked a source to answer
#: in at least two frames of ten; the NKP answers in **six**, so it passed a
#: rule written to exclude exactly this shape, while the NLG, whose 37 answers
#: sit in one frame, failed it. Counting frames answers "how many places did it
#: appear", and what the tier needs to know is "how much of it is one place".
#: The BNE arrives as the fastest third slot of the three and is refused on the
#: same reading, which is the rule holding rather than being re-argued.
#:
#: **The BN_PL is the first national catalogue the rule admits, and the slot
#: rule refuses it instead.** It is fast, p90 0.446s, and the sample holds no
#: Polish frame, so its 9 answers spread over four frames and read as general.
#: Alone as a third slot it makes 225 against 222 and earns **3** against
#: `SLOT_MUST_EARN`'s 10; all 3 are books the tail reaches anyway, so it too
#: buys **0 books**. Nobody modelled its latency as a third slot.
#:
#: **LIBRIS is the best third slot of all, and the slot rule refuses it on the
#: same reading.** A union catalogue with a p90 of 0.367s on this sample, it
#: makes the best union of three, 228, and earns
#: **6**. Of the 6, 5 are books the tail reaches anyway; the sixth, an Italian
#: edition, only LIBRIS holds, and the tail reaches LIBRIS. So it buys **0
#: books** too, and its p90 on Swedish books, 2.134s, would put it outside the
#: budget for any install that sees them.
#:
#: **The Royal Danish Library is general too and earns least of all.** Its 35
#: answers spread over eight frames, 34% in the largest, and its p90 is 0.640s,
#: inside the budget. As a third slot it earns **1**, a Brazilian book the tail
#: reaches anyway, so it buys **0 books**. BIBSYS and Melinda, union
#: catalogues with p90s of 0.362s and 0.251s, earn **2** and **3** and buy
#: **0** on the same reading, and so does the SNK, p90 0.066s, which earns
#: **4**, all Czech books the tail reaches through it.
#:
#: **The SBN would earn a slot and is refused on what it adds.** Fast, p90
#: 0.337s with its ISBN-10 retry, and 99 answers, more than the DNB's 91, so the
#: pooled rate puts it in the pair: K10plus with the SBN answers 243 against
#: 222, and as a third slot it earns **30**. But 26 of the 30 books it adds to
#: the shipping pair are Italian, and `TIER_MAX_CONCENTRATION` reads those
#: rather than its 99. On an ISBN in `978-88` it is the first source the tail
#: asks, since the three remitted rows ahead of it are asked only inside their
#: own groups.
#:
#: Recorded with the numbers so the next reader can reverse it against them
#: rather than guess.
ALWAYS_ASKED: Final = 2

#: Which registration groups a catalogue's collecting remit covers, for the
#: sources whose remit is one, and nothing at all for the sources whose is not.
#:
#: **What it buys**, modelled over the 500 ISBN sample across `lookup`'s two
#: phases: **2.376s mean without this table, 1.263s with it**, for the same
#: **429** books, with **781** tail requests instead of **2,325**. Per frame it
#: runs from 0.166s, in the German frame where the leading pair answers most
#: books before the tail is reached, to 2.209s in the Czech one. Seven remitted
#: rows head the tail, so without the table all seven are asked on every tail
#: walk and with it only inside their groups; the sample holds no `978-83`,
#: `978-87`, `978-963` or `978-615` ISBN at all. LIBRIS, Melinda and BIBSYS add
#: to both arms alike, having no remit.
#:
#: **What a lookup this table cannot narrow pays**, a `979` ISBN or one whose
#: group `isbn.registration_group` cannot name: all seven remitted rows before
#: Open Library. Their `MEASURED` p90s sum to about 3.4s, against about 1.3s for
#: the three remitted rows that preceded the Z39.50 ones. A lookup has no
#: overall deadline, so each of the four Z39.50 rows that cannot be reached
#: costs up to `z3950.TIMEOUT_SECONDS` on top.
#:
#: **Those figures are the chain of sources that need no credential**, and the
#: model is two rows short of the chain a stock install now runs: the Argentine
#: catalogue is asked on every miss and has no entry here, and the Uruguayan one
#: has an entry the model never ran, so the tail request count is an
#: understatement by construction.
#:
#: **Which way the saving itself moves is not stated, because nobody measured
#: it and the mechanism does not settle it.** An unfiltered source is reached
#: more often in the filtered arm than in the unfiltered one, since this table
#: sends an out of remit ISBN further down the chain, so adding one would raise
#: the 891 by more than the 1,757 and the gap would narrow rather than widen. That
#: is an argument and not a measurement, and it accounts for neither how often
#: the skipped catalogue would have answered first nor latency as against
#: request count, which is exactly why the sentence that used to call the saving
#: a floor was wrong to name a direction at all. Re-running
#: the model is what moves it; adding a row here without measuring is what the
#: paragraph below refuses.
#:
#: **A remit is only listed where there is no book the source alone answers
#: outside it.** That is why the Czech National Library carries none: the rule is
#: about what a source is *for*, and a wrong entry silently stops asking the one
#: catalogue that holds a book. It answers 59 and holds 2 nobody else does
#: outside `978-80`, and the Biblioteca Nacional de España 57 and 4 outside
#: `978-84`, so both fail a bar whose only tolerable number is zero.
#:
#: **Another source only counts as holding a book if it is still asked about
#: it**, which is the half of the bar two remits can break together. The one
#: book of the 500 that the Royal Danish Library answers and no older source
#: holds, a Brazilian one, BIBSYS holds too and nothing else does. Either may
#: carry a remit and not both. The Royal Danish Library carries `978-87`,
#: being a national library whose collecting remit is Danish publishing, and
#: BIBSYS, a union catalogue holding foreign editions as LIBRIS and Melinda do,
#: carries none. Melinda could not: it alone holds a Greek book of the 500.
#:
#: **A source the committed sample does not measure cannot clear that bar**, and
#: not clearing it is not the same as failing it. That distinction is load
#: bearing at exactly one row, the Argentine one, and `metadata`'s block for it
#: carries the pass and the numbers. The Uruguayan, Polish and Danish rows are
#: the other way round: the 500 were put to each and committed as a column, so
#: each clears the bar on the same evidence as the NLG. The Polish and Danish
#: ones clear it with no book of their own in the sample at all, which is the
#: bar's own reading: what it measures is a book lost outside the remit, and the
#: BN_PL answers 9 outside it and the Royal Danish Library 35, every one held by
#: a source still asked about it. The SNK clears it the same way: it answers 6
#: of the 500 outside `978-80`, 4 Austrian and 2 German, each held by a source
#: still asked about it. **`978-80` is the NKP's group too**, and the NKP carries
#: no remit, so a Czech or Slovak book is asked of both.
#:
#: **Derived from the rows rather than written out here.** The literal lived in
#: this module until the owner's decision of 2026-09-07, and the reason for
#: moving it is the same one that moved `METERED` and `NEEDS_A_KEY`: a remit is a
#: fact about the catalogue, so it belongs beside its address. What stays here is
#: the measurement, which is a fact about this roster against one sample rather
#: than about any one library. **An empty remit is absent rather than present**,
#: which is what keeps `_serves` reading "no row" and "no groups" as one thing;
#: its docstring's last paragraph is the argument.
SERVES_GROUPS: Final[dict[CatalogueSource, frozenset[str]]] = {
    source: target.serves_groups for source, target in targets.SEEDED.items() if target.serves_groups
}


def _serves(source: CatalogueSource, registration_group: str | None) -> bool:
    """Whether this source's remit reaches an ISBN in that registration group.

    Three ways of answering yes, and the third is the one that took a round to
    find.

    **A source with no row in `SERVES_GROUPS`** has no remit to state and is
    asked about everything.

    **A group of None** is `isbn.registration_group` declining to make a claim,
    for an unassigned range or a group added to the published list after this
    build, and every source is asked then.

    **A group in a Bookland prefix the remit never mentions.** 978 and 979 are
    two separate assignment spaces, so a remit listing only 978 groups is
    **silent** about 979 rather than negative about it, and a catalogue whose
    country has no 979 group yet has no way to say "none". Without this arm every
    979 ISBN lost both national catalogues: `979-8` is a real group, it is in
    neither remit, and both were dropped. The sample behind `SERVES_GROUPS` is
    500 rows of `978`, so nothing measured it and nothing failed.

    **Within a prefix the remit does mention, the listing is exhaustive and a
    miss is a skip.** That is the positive claim the whole feature rests on, and
    it is the arm the zero book bound guards: dropping `978-618` from the NLG's
    row costs seven books and
    `test_no_source_with_a_remit_uniquely_answers_outside_it` fails. The two arms
    cover the two ways a remit can be incomplete, and neither guards the other.

    **Every default here is "ask", including a group neither side can parse.**
    `group_prefix` answers None for anything it cannot take apart, on either the
    ISBN's group or a declared one, and both are read as "no claim" rather than
    "no match", because the failure the other way is a catalogue quietly not
    asked about a book it holds and nothing reports it.

    The incoming half of that is reachable: `Plan.lookup_in_turn` is public and
    takes any string, so `registration_group`'s guarantee is the caller's rather
    than this function's. A mutation harness found it unreachable through the
    only caller that exists, which is how it came to be pinned by
    `test_a_group_nobody_can_parse_asks_everyone` rather than left as a
    defensive arm nothing exercises.

    **An empty remit behaves exactly like no remit**, because a remit with no
    groups mentions no prefixes and the arm above then forgives everything. So
    the `groups is None` return is about not testing membership against None,
    not about behaviour.
    """
    groups = SERVES_GROUPS.get(source)
    if groups is None or registration_group is None:
        return True
    if registration_group in groups:
        return True
    prefix = isbn.group_prefix(registration_group)
    return prefix is None or not any(isbn.group_prefix(group) == prefix for group in groups)


#: The key the stored object hangs the list off. An object rather than a bare
#: list because `settings_store.get_json` refuses a list on purpose: a list
#: parses as valid JSON and is then indexed by a string somewhere downstream.
_STORED_KEY: Final = "sources"


@dataclass(frozen=True)
class Preference:
    """One source, and whether this library asks it."""

    source: CatalogueSource
    enabled: bool


def _is_a_fork_of(source: CatalogueSource, fork: targets.Target) -> bool:
    """Whether `fork` is `source`'s seeded row with only its timeout changed.

    A fork edits the timeout alone (owner, Q214), so every other field,
    the address and the key among them, must be the seeded row's.
    """
    seeded = targets.SEEDED.get(source)
    return seeded is not None and dataclasses.replace(fork, timeout_seconds=seeded.timeout_seconds) == seeded


def _refuse_a_misfiled_target(picked: tuple[targets.Target, ...], added: tuple[targets.Target, ...]) -> None:
    """Refuse a pick that is not a registry entry, and an added target that is not typed.

    `targets.Target.door` follows the source's type, so a row loaded under a
    `CatalogueSource` or a registry key into `added` would ride the shipped
    door with an address somebody typed; a pick under any other key is not
    an address the build ships.
    """
    unregistered = [
        str(target.source) for target in picked if not isinstance(target.source, RegisteredCatalogue)
    ]
    if unregistered:
        raise ValueError(f"these picks are not registry entries: {unregistered}")
    untyped = [
        str(target.source) for target in added if not isinstance(target.source, targets.AddedCatalogue)
    ]
    if untyped:
        raise ValueError(f"these added targets would ride the shipped door: {untyped}")


@dataclass(frozen=True)
class Plan:
    """Which sources to ask on one request, resolved once and passed in.

    **`preferences` is a permutation of the roster, always.** `parse` guarantees
    it, so nothing downstream has to handle a name `targets.SEEDED` has no row
    for, and there is no `KeyError` to reach on the hourly path.
    """

    preferences: tuple[Preference, ...]
    #: The registry entries this library picked, as the snapshot's own targets,
    #: asked after `lookup_in_turn` and on no other path.
    #:
    #: **The tail, and lookup only**, the place `docs/decisions.md` gives a new
    #: catalogue: nothing measured where an entry would earn a slot, so it costs
    #: a request only on an ISBN the whole chain missed, never one in the tier
    #: `ALWAYS_ASKED` fixes. `registry.with_picks` fills it from the stored pick,
    #: and only `catalogue_access` calls that, so a plan parsed from settings,
    #: and any plan `in_force` returns, carries none.
    #:
    #: **Targets rather than names**, because `metadata` reaches no database and
    #: imports nothing that does, so it cannot look a name up in `registry`. Each
    #: is `registry.ENTRIES`' own, so no address comes from a stored row.
    picked: tuple[targets.Target, ...] = ()
    #: This library's forks of seeded sources, each as its effective target: the
    #: seeded row with the fork's edits over it. Read through `target`.
    #:
    #: **Filled by `forks.with_forks` alone**, and kept by `in_force`, so a
    #: narrowed lookup asks a named source under the library's own bound. Out of
    #: the hash because a mapping has none; equality still compares it.
    forked: Mapping[CatalogueSource, targets.Target] = field(
        default_factory=lambda: MappingProxyType({}), hash=False
    )
    #: The catalogues an admin typed, `targets.AddedCatalogue` targets, asked
    #: after the picks and on no other path, for the reason `picked` gives.
    #: Filled by `added.with_added` alone; `in_force` drops them.
    added: tuple[targets.Target, ...] = ()

    def __post_init__(self) -> None:
        """Refuse a fork that is anything but its seeded row with a new timeout.

        **"A fork carries no address" is held here, at the seam every request
        reads**, rather than resting on `forks.with_forks` alone: `target`
        returns whatever `forked` holds, and the shipped door trusts its
        address. A fork keyed under another source, or differing from its
        seeded row in any field but `timeout_seconds`, raises `ValueError`, and
        so does a pick or an added target filed under the wrong kind of key.
        """
        strays = sorted(key.value for key, fork in self.forked.items() if not _is_a_fork_of(key, fork))
        if strays:
            raise ValueError(f"these forks are not their seeded row with a new timeout: {strays}")
        _refuse_a_misfiled_target(self.picked, self.added)

    def target(self, source: CatalogueSource) -> targets.Target:
        """The target a request to `source` asks: its fork, or the seeded row.

        **Every request to a seeded source reads its target here** rather than
        `targets.SEEDED`, so a fork reaches the lookup, the search and the
        admin's test alike.
        """
        return self.forked.get(source, targets.SEEDED[source])

    @property
    def asked(self) -> tuple[CatalogueSource, ...]:
        """Every enabled source, in the household's order."""
        return tuple(entry.source for entry in self.preferences if entry.enabled)

    @property
    def lookup_together(self) -> tuple[CatalogueSource, ...]:
        """The leading enabled sources that answer an ISBN, asked concurrently.

        **A metered source is never here, whatever position it holds**, and that
        is the one thing the household's order does not decide. This tier is
        asked on **every** lookup, including the ones another source answers, so
        a metered source in it bills for a book that was already found. Google
        Books at the top would be a charge per barcode scan.

        The refusal is structural rather than a warning on a screen, because the
        promise it protects is structural: `lookup` says an ordinary lookup
        never spends quota, and a sentence in a browser cannot keep that true.
        Moving a metered source up still moves it earlier in the tier below,
        which is where being asked can actually save a miss.
        """
        return tuple(name for name in self.lookup_chain if name not in METERED)[:ALWAYS_ASKED]

    def lookup_in_turn(self, registration_group: str | None) -> tuple[CatalogueSource, ...]:
        """Asked one at a time, and only if the first tier found nothing.

        Everything in the chain that the first tier did not take, in the
        household's order, so a metered source excluded from that tier is asked
        here at the position it was given rather than dropped, **minus the
        sources whose `SERVES_GROUPS` remit does not reach this ISBN**.

        **The argument is required and has no default**, which is the point of
        it being a method rather than two properties. A default of None would
        mean "filter nothing", so a caller that forgot to pass the group would
        get today's behaviour: every dead source asked, no error, no log line,
        and the entire cost this rule removes back again. Required, it is a type
        error instead.

        **None filters nothing, deliberately.** It is what
        `isbn.registration_group` returns when it has no claim to make, and the
        answer to "no claim" is to ask everyone, because the alternative is a
        catalogue not asked about a book it holds.

        **This filters the tail and never the tier.** A gathered tier costs its
        slowest member rather than their sum, measured in `DEFAULT_ORDER` at
        0.389s for dnb with k10plus against 0.388s for k10plus alone, so a tier
        member that cannot answer costs one request and under a millisecond and
        there is no round trip to take away. Filtering it would also resize it
        per ISBN, and its size is the one cost bound `ALWAYS_ASKED` promises a
        household is fixed.
        """
        leading = frozenset(self.lookup_together)
        return tuple(
            name for name in self.lookup_chain if name not in leading and _serves(name, registration_group)
        )

    @property
    def searched(self) -> tuple[CatalogueSource, ...]:
        """What the default title search asks: enabled, answers a search, not slow.

        **`SLOW_SEARCHES` is subtracted here rather than at the fan out**, so every caller
        of the default search gets the same roster and there is no second place
        to remember it. `searched_harder` is the one door past it, and it is a
        different property rather than an argument, so a caller that wants the
        slow catalogues has to say so in a name a reader can grep for.
        """
        return tuple(name for name in self.searched_harder if name not in SLOW_SEARCHES)

    @property
    def searched_harder(self) -> tuple[CatalogueSource, ...]:
        """Every enabled source that answers a title search at all, slow included.

        What an explicit "search harder" asks, and it is a superset of `searched`
        by construction rather than by a second filter agreeing with the first.

        **A subset of `SEARCH_SOURCES` whatever the household stores**, which is
        the one place the memory argument for this feature belongs.
        `fetch.MAX_RESPONSE_BYTES` prices its concurrency on the roster's size
        rather than on what is enabled, and
        `tests/test_fetch.py::_concurrent_search_sources` is what enforces that,
        so this roster being wider than `searched` costs the bound nothing.
        """
        return tuple(name for name in self.asked if name in SEARCH_SOURCES)

    @property
    def searched_only_harder(self) -> tuple[CatalogueSource, ...]:
        """The enabled search catalogues only the harder search asks.

        **Public because emptiness here is the question two callers ask**, the
        same reason `lookup_chain` is public. Empty means asking harder would ask
        nothing new: the router declines to spend the longer deadline on it, and
        the screen declines to offer a button that runs the identical search
        twice.

        **Not named after `SLOW_SEARCHES`**, deliberately. That set is a property
        of the catalogues and this is a fact about one household's roster, and a
        constant and a property one underscore apart is a pair a reader has to
        keep straight rather than read.
        """
        return tuple(name for name in self.searched_harder if name in SLOW_SEARCHES)

    @property
    def lookup_chain(self) -> tuple[CatalogueSource, ...]:
        """Every enabled source that can answer an ISBN at all, in order.

        **Public because it is the roster a narrowed lookup may name**, and the
        seeded half of `lookup_roster`, whose emptiness is what
        `metadata.Outcome.NO_SOURCES` means. That is a different question from
        what any one ISBN is asked. `lookup_in_turn` can be empty because this
        library's catalogues do not reach one registration group, which is a
        fact about the book; the roster being empty is a fact about the
        library, and it is the one the 409 and its "switch one back on" wording
        describe.
        """
        return tuple(name for name in self.asked if name in LOOKUP_SOURCES)

    @property
    def lookup_roster(self) -> tuple[CatalogueSource | RegisteredCatalogue | targets.AddedCatalogue, ...]:
        """Everything an ISBN lookup may ask: `lookup_chain`, the picks, then the typed rows.

        **Public because emptiness here is what `metadata.Outcome.NO_SOURCES`
        means**: a library that switched every seeded source off and picked a
        registry entry still has a catalogue to ask, and its miss is a fact
        about the book. It is also the lookup cache's key, so picking or
        dropping an entry, or adding or removing a typed row, is never answered
        from a lookup made before it.
        """
        return (*self.lookup_chain, *(target.source for target in (*self.picked, *self.added)))


#: What a library that has never opened the settings screen gets.
DEFAULT_PLAN: Final = Plan(tuple(Preference(source, True) for source in DEFAULT_ORDER))


def parse(stored: dict[str, Any]) -> Plan:
    """Turn whatever the settings row holds into a full roster.

    **The result is a permutation of `DEFAULT_ORDER` by construction**, which is
    the property that matters and the reason this is not a validator returning
    errors. A name nobody recognises is dropped, a repeat is ignored, and every
    source the stored value failed to mention is appended in the default order
    and enabled. So a row written by a restore, by a hand edit, or by a release
    that knew a source this one does not, degrades to something askable instead
    of raising inside a request.

    That is the same degrade rule `settings_store.get_int`, `get_json` and
    `get_locale` follow, and it matters more here: the caller is on the lookup
    path, so a raise would break adding a book rather than one screen.

    **Absent and empty are the same thing and both mean "the defaults"**, which
    is what makes a fresh install and a cleared row behave alike. Turning every
    source off is a different statement and is preserved: the entries are
    present and each says `false`.
    """
    entries = stored.get(_STORED_KEY)
    if not isinstance(entries, list):
        return DEFAULT_PLAN

    preferences, seen = _stored_preferences(entries)

    if not preferences:
        return DEFAULT_PLAN

    # Every source the stored value did not mention, in the default order. A
    # release that adds a source must not leave it unasked for every library
    # that saved a list before it existed.
    preferences.extend(Preference(source, True) for source in DEFAULT_ORDER if source not in seen)
    return Plan(tuple(preferences))


def _stored_preferences(entries: list[Any]) -> tuple[list[Preference], set[CatalogueSource]]:
    """`parse`'s reading of the stored entries: each recognised source once, in
    the order stored, and the set of sources it named."""
    preferences: list[Preference] = []
    seen: set[CatalogueSource] = set()
    for entry in entries:
        # **No truncation, deliberately, and it was here once.** A cap of 100
        # entries read against a roster of nine looks like a bound on a hostile
        # row and is an **on switch**: a hundred unrecognised entries followed by
        # `google_books` switched off drops the real entry, and `parse`'s tail
        # then appends google_books enabled. The bound meant to contain a
        # corrupt row would have defeated the off switch, which is the one thing
        # this value exists to make true.
        #
        # The list is already in memory by the time it reaches here, since
        # `settings_store.get_json` parsed the whole row, so iterating it costs
        # nothing the read did not already cost. The bound that matters is on
        # the **write**, which is `schemas.settings.MAX_CATALOGUE_SOURCES`.
        if len(seen) == len(DEFAULT_ORDER):
            break
        source = _named_source(entry)
        if source is None or source in seen:
            continue
        seen.add(source)
        # **`is True`, not truthiness, and not `is not False`.** This table
        # stores every other boolean as the string `"false"`, so a hand edit or
        # a restore writing that spelling here is likely rather than exotic, and
        # under `is not False` the string `"false"` is a **true** value: the
        # off switch would fail open on the most probable way of getting it
        # wrong. The default is `True` because an entry that names a source and
        # says nothing about it is the same case as a source the value never
        # named at all, which `parse`'s tail enables.
        preferences.append(Preference(source, entry.get("enabled", True) is True))
    return preferences, seen


def _named_source(entry: object) -> CatalogueSource | None:
    """The source a stored entry names, or None where it names none `parse` knows."""
    if not isinstance(entry, dict):
        return None
    raw = entry.get("source")
    if not isinstance(raw, str):
        return None
    try:
        return CatalogueSource(raw)
    except ValueError:
        return None


@dataclass(frozen=True)
class Described:
    """One source with everything a settings screen needs already decided.

    **The rules live here rather than in the browser**, for the reason
    `public_catalogue_published` is computed on the server: two places deciding
    one rule is how a screen comes to promise something the server does not do.
    """

    source: CatalogueSource
    enabled: bool
    answers_lookup: bool
    answers_search: bool
    #: Whether the default title search leaves this catalogue out for being too
    #: slow to answer inside its deadline.
    #:
    #: **A property of the catalogue, not a setting**, which is why it sits here
    #: with the derived fields rather than beside `enabled`. A household decides
    #: whether a source is asked and where; how long it takes is the source's
    #: own. `SLOW_SEARCHES` carries the bar and the measurements.
    #:
    #: **It is not a second off switch and the screen must not draw it as one.**
    #: A slow catalogue that is switched on is asked on every scan exactly as
    #: before, and left out of one path only. That is the distinction the
    #: settings section exists to make: off because it is slow, rather than off
    #: because it is broken.
    slow: bool
    asked_first: bool
    needs_a_key: bool
    has_key: bool
    ready: bool
    #: The registration groups this catalogue's remit covers, empty for a source
    #: with no remit to state. Sorted, so the screen and the tests read one order
    #: and a `frozenset`'s iteration order never reaches either.
    #:
    #: **The declared remit, not the filter that was applied**, and the two are
    #: not the same row. `SERVES_GROUPS` is a fact about the catalogue and this
    #: field repeats it unconditionally, while the filter reaches only the
    #: sources asked one at a time. So a source in `lookup_together` carries a
    #: non empty value here and is asked about every ISBN regardless of it,
    #: measured: a plan of `oenb, nlg` gives both `asked_first=True` **and** a
    #: populated `serves_groups`. Anything rendering this has to read
    #: `asked_first` first, which is what `ProviderSection.statusOf` does and
    #: says.
    serves_groups: tuple[str, ...]
    #: **How this catalogue is asked, for a policy to be written against.** A
    #: compliance reader cannot tell from a name whether queries leave in clear
    #: text or reach a commercial API, so the row says. Every value is read off
    #: the source's `targets.Target` by `_how_asked` and none is stored; the
    #: address itself is deliberately not among them, because it changes without
    #: the policy changing.
    protocol: Transport
    #: The SRU version spoken, and empty on every other transport.
    protocol_version: str
    #: The `recordSchema` asked for over SRU, the record syntax over Z39.50, and
    #: empty where none is named: the two JSON APIs, and the SRU targets whose
    #: answer carries its own Dublin Core whatever is asked for.
    record_schema: str
    #: Whether the address is `https`. False for plain HTTP **and** for every
    #: Z39.50 door, which has no transport security here at all.
    encrypted: bool
    credential: CredentialKind
    #: The classification schemes this catalogue's reader can supply, in the
    #: enum's order. `CLASSIFIES` decides it and says why it is keyed on
    #: the reader; the screen reads it to warn before switching off the last
    #: enabled supplier of one.
    classification_schemes: tuple[ClassificationScheme, ...]
    #: Whether this source runs on the library's own fork (`forks.fork`)
    #: rather than as shipped: the edited mark of ticket 130.
    forked: bool
    #: The bound this build ships for one request to this source, seconds, and
    #: None where the seeded row names none.
    shipped_timeout: float | None
    #: The bound in force: the fork's where there is one, else `shipped_timeout`.
    timeout: float | None
    #: The ninetieth percentile latency `MEASURED` holds for this source, and
    #: None where it holds none. **Shown beside the two bounds** (owner, Q214),
    #: so an admin raising a bound can see what the source was measured to need.
    measured_p90: float | None


#: Which classification schemes each catalogue reader can put into a record's
#: `headings`, so a source's suppliers follow from `targets.Target.reader`.
#:
#: **Keyed on the reader, never on the source.** Which schemes a record can
#: carry is decided by the parser: `MARC_GND` harvests the GND headings for
#: every row whose reader it is, and Open Library supplies LCC beside the
#: Library of Congress. A table per source would have
#: named the DNB alone for GND and the Library of Congress alone for LCC, which
#: is what the provider list's sole supplier warning must not believe.
#:
#: **Here rather than beside the readers**: `decoders.py` imports nothing of
#: this application, and the implementations are `metadata.py`'s, which the
#: settings screen should not have to import. This module is what the screen
#: reads through `describe`.
#:
#: **A capability, not a promise about any one catalogue's records.** A reader
#: that can produce a scheme counts as a supplier whether or not a particular
#: library fills those fields, so the warning that reads this errs towards
#: silence rather than towards a false alarm.
#:
#: `tests/test_decoders.py::TestEveryReaderDeclaresTheSchemesItProduces` holds
#: each entry to the decoder it describes from both sides: every declared
#: scheme is produced from a literal, and nothing drawn produces one undeclared.
CLASSIFIES: Final[Mapping[decoders.Reader, frozenset[ClassificationScheme]]] = MappingProxyType(
    {
        decoders.Reader.MARC_GND: frozenset({ClassificationScheme.DDC, ClassificationScheme.GND}),
        decoders.Reader.MARC_PLAIN: frozenset({ClassificationScheme.DDC}),
        # Converted to MARC21 and read through the `MARC_PLAIN` arm: `676` is
        # renamed `082`, and nothing else carries a scheme across.
        decoders.Reader.UNIMARC: frozenset({ClassificationScheme.DDC}),
        decoders.Reader.MODS: frozenset(
            {ClassificationScheme.DDC, ClassificationScheme.LCC, ClassificationScheme.LCSH}
        ),
        decoders.Reader.OPEN_LIBRARY: frozenset({ClassificationScheme.DDC, ClassificationScheme.LCC}),
        decoders.Reader.DUBLIN_CORE: frozenset(),
        # Held by reading alone: the test's property arm draws from
        # `metadata.READERS`, which holds neither. Neither builds `headings`
        # today, and one that starts to errs towards a false alarm here.
        decoders.Reader.DUBLIN_CORE_BARE: frozenset(),
        decoders.Reader.GOOGLE_BOOKS: frozenset(),
    }
)

# Refused at import rather than left to a test: a catalogue reader missing here
# would raise a `KeyError` on the settings screen for every source it reads.
if set(CLASSIFIES) != decoders.CATALOGUE_READERS:
    _unplaced = set(CLASSIFIES) ^ decoders.CATALOGUE_READERS
    raise RuntimeError(f"sources.CLASSIFIES must name every catalogue reader: {_unplaced}")


def _how_asked(plan: Plan, source: CatalogueSource) -> dict[str, Any]:
    """The fields of `Described` that read the source's row, and nothing else.

    **Read off `plan.target`, the effective row**, so the defaults a fork
    derives are recomputed from its own values by construction (the owner's
    ruling of 2026-09-05 on ticket 130) and the seeded row's stay where they are.
    """
    target = plan.target(source)
    schemes = CLASSIFIES[target.reader]
    measured = MEASURED.get(source)
    return {
        "forked": source in plan.forked,
        "shipped_timeout": targets.SEEDED[source].timeout_seconds,
        "timeout": target.timeout_seconds,
        "measured_p90": None if measured is None else measured.p90_seconds,
        "protocol": target.transport,
        "protocol_version": target.sru_version,
        "record_schema": target.record_schema,
        "encrypted": urlsplit(target.base_url).scheme == "https",
        "credential": target.credential_kind,
        "classification_schemes": tuple(scheme for scheme in ClassificationScheme if scheme in schemes),
    }


def in_force(plan: Plan, ready: frozenset[CatalogueSource]) -> Plan:
    """The plan as it will actually be used: switched on **and** able to answer.

    **The single reconciliation point, and it exists because Google Books has
    two switches.** Its own section decides whether this library uses Google at
    all and holds the key; the provider list decides whether it is asked and
    where. Two rows for one source is a fact stored twice, and the answer here
    is the one `settings_store.public_catalogue_is_published` already uses for
    the two publishing switches: conjoin them in one function that every caller
    goes through, so the two cannot be read as disagreeing.

    Doing it here rather than at the six call sites is the whole point. Before
    this, `GOOGLE_BOOKS_ENABLED` was honoured at four of them and ignored at the
    two that matter most: scanning a barcode and refreshing a record both sent
    the ISBN to Google with the toggle off, and with no key stored they sent it
    anonymously rather than not at all. Two critics found that independently.

    `stored_catalogue_sources` is what the settings screen reads, for the reason
    `get_raw` exists beside `in_force`: a screen must show what an admin typed,
    or they turn a switch on and watch it come back off.

    **The picks and the typed rows do not survive**, deliberately: this is what
    a narrowed lookup goes through, and a lookup narrowed to the catalogues a
    cataloguer named asks only those. The standing plan gains both after this,
    in `catalogue_access`. **The forks do survive**, because a fork is the
    library's own bound on a source the narrowing may name.
    """
    return Plan(
        tuple(
            Preference(entry.source, entry.enabled and entry.source in ready) for entry in plan.preferences
        ),
        forked=plan.forked,
    )


def describe(
    plan: Plan,
    *,
    ready: frozenset[CatalogueSource],
    credentials: frozenset[CatalogueSource],
) -> tuple[Described, ...]:
    """The whole roster, in order, with the derived facts filled in.

    `plan` is the **stored** one with this library's forks over it
    (`forks.with_forks`), so the screen shows what an admin set.

    **Two sets rather than one, and they are two different causes.** `ready` is
    "could answer if asked"; `credentials` is "a key for it is in force". They
    differ for exactly the case that made this a finding: a library with a
    Google Books key whose Google Books card is switched off is not ready, and a
    screen reading `ready` alone told it to add a key it already had, which is
    the sentence this whole feature exists to stop somebody hunting for. Sending
    the two facts rather than their conjunction lets the screen name the cause.

    Only a caller holding a database can answer either, so both are passed in,
    which is what keeps this module free of one.

    **Both ignore `enabled` on purpose.** A household switching Google Books on
    wants to be told there is no key at the moment it switches it on, and a
    field that went false only once the source was already enabled could not say
    so first.
    """
    # **The leading pair as it will actually be asked**, so a source kept out of
    # the plan for want of a credential does not hold a slot on the screen that
    # it does not hold in a request. Computed here rather than taken from the
    # stored plan, which agreed only by accident while the one unready source
    # was also the one barred from this tier for being metered. It stopped
    # agreeing when a free credentialled source joined: that one **may** hold a
    # leading slot, and does not while no login is stored.
    leading = frozenset(in_force(plan, ready).lookup_together)
    return tuple(
        Described(
            source=entry.source,
            enabled=entry.enabled,
            answers_lookup=entry.source in LOOKUP_SOURCES,
            answers_search=entry.source in SEARCH_SOURCES,
            # Unconditional, like `needs_a_key` and for the same reason: it is a
            # fact about the catalogue, and a household switching one on wants
            # to be told what it costs at the moment it switches it on.
            slow=entry.source in SLOW_SEARCHES,
            asked_first=entry.source in leading,
            needs_a_key=entry.source in NEEDS_A_KEY,
            has_key=entry.source in credentials,
            ready=entry.source in ready,
            # **Sent rather than left for the screen to infer**, for the reason
            # every other derived field here is: a source that is switched on,
            # in position, and silent on nine ISBNs in ten is the sharpest
            # version of "why is this not answering", and the screen cannot work
            # it out from `enabled` and `asked_first`.
            #
            # **Unconditional, deliberately, and not conjoined with `leading`
            # above.** This reports the remit; whether the remit is applied to a
            # given lookup is `asked_first`'s business, and folding the two would
            # make one field answer two questions and lose the ability to say
            # "regional, but promoted, so asked about everything".
            serves_groups=tuple(sorted(SERVES_GROUPS.get(entry.source, ()))),
            **_how_asked(plan, entry.source),
        )
        for entry in plan.preferences
    )


def is_measured(plan: Plan) -> bool:
    """Whether the measured rules above still describe `plan`.

    False once the seeded sources' order or switches differ from `DEFAULT_PLAN`,
    or any source is forked: `MEASURED`, `TIER_UNION`, `TIER_MAX_CONCENTRATION`
    and `SLOT_MUST_EARN` justify the shipped order and the shipped bounds and
    nothing else, and ticket 130 asks the screen to say so plainly rather than
    let the justification stop applying in silence. **Picks and typed
    catalogues do not clear it**: they sit at the tail, after every source the
    measurement placed. `DEFAULT_PLAN` is also what the list reset writes back.
    """
    return plan.preferences == DEFAULT_PLAN.preferences and not plan.forked


def serialise(plan: Plan) -> dict[str, Any]:
    """The object to store. Written back in full, never patched."""
    return {
        _STORED_KEY: [{"source": entry.source.value, "enabled": entry.enabled} for entry in plan.preferences]
    }


def from_wire(entries: list[Preference], current: Plan) -> Plan:
    """A plan from what a client sent, completed from what is already stored.

    **An unmentioned source keeps its current setting**, which is the one place
    this differs from `parse`, and the difference is not cosmetic. `parse` fills
    a gap from `DEFAULT_ORDER`, enabled, because there the gap means "a source
    this release added after that row was written". Here it means "the client
    did not mention it", and defaulting that to enabled turns a payload naming
    one source into an instruction to switch the other eight **on**: a request to
    disable Google Books would have re-enabled everything a household had
    turned off.

    Order follows the same rule: the sources the payload named lead, in its
    order, and the rest follow in the order they already had.
    """
    named = {entry.source: entry.enabled for entry in entries}
    ordered = [Preference(entry.source, named[entry.source]) for entry in entries]
    seen = set(named)
    ordered.extend(entry for entry in current.preferences if entry.source not in seen)
    # Through `parse` all the same, so one function decides what a roster is and
    # a source this build does not know is dropped in exactly one place.
    return parse(
        {_STORED_KEY: [{"source": entry.source.value, "enabled": entry.enabled} for entry in ordered]}
    )
