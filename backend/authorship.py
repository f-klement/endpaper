"""Who wrote what: the half of author identity that touches the database.

## Three rules that are the design, not oversights

**A key is written by the system; a display name is written by a person.** The
two never swap roles, so a rename cannot silently repoint an identity.

**Removing a key is allowed; retyping it is refused.** `unmerge` deletes a row
rather than editing one, because editing a key means asserting a different
person under the same evidence. The same rule governs an authority identifier
from the other direction.

**A key is per spelling, not per person.** Two alias rows may disagree about who
a name refers to, and that disagreement is data rather than a fault to resolve.

## The index is read fresh, and there is no cache

A stale index answers a question about identity with yesterday's merge, and the
read is cheap enough that a cache would buy less than it risks.
"""

import logging
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import cast

from sqlalchemy.orm import Session

import logs
from authority import SuppliedIdentifier
from authors import (
    AUTHOR_NAME_MAX,
    DEFAULT_MATCHER,
    AuthorEntry,
    AuthorSuggestion,
    Matcher,
    author_key,
    build_index,
    resolve_alias_map,
    split_authors,
    suggest_merges,
)
from catalogue import AuthorityAssertion
from enums import AuthorityProvenance, AuthorityScheme, AuthoritySupplier
from models import (
    AUTHOR_KEY_MAX,
    AUTHORITY_IDENTIFIER_MAX,
    AuthorAlias,
    AuthorIdentifier,
    Book,
)
from schemas.author import (
    AuthorBatchMergeOut,
    AuthorIdentifierOut,
    AuthorMergeGroup,
    AuthorMergeOut,
    AuthorOut,
    AuthorSuggestionOut,
)
from shelf import Shelf

logger = logging.getLogger(__name__)

#: How many authority assertions one catalogue record may deposit.
#:
#: **A stored denial of service bound, not a modelling opinion.** A catalogue
#: response has no size cap anywhere in `metadata.py`, and a record's credited
#: authors are `100` plus every `700` with an author relator, so a hostile SRU
#: answer carrying ten thousand `700` fields would otherwise write ten thousand
#: rows into a Library wide table on one member's refresh. The same reasoning
#: `MAX_CLASSIFICATIONS_PER_BOOK` applies per book, with the difference that
#: these rows are not deleted with any book.
#:
#: 20 rather than a rounder number: measured over 85 live DNB records on
#: 2026-08-24 the widest carried 7 credited names, and an anthology naming
#: twenty is a real thing to catalogue.
MAX_ASSERTIONS_PER_RECORD = 20

#: The authority file that says two spellings are one person.
#:
#: **Declared here rather than in `authors.py` because this is the only line in
#: the tree that evaluates it**, and the rules under `authors.py` take a spine as
#: opaque strings and stay free of the ORM and of the scheme enum.
#:
#: One name for the whole idea, so a reader asking "which file is the spine"
#: finds one answer. Why ISNI and not VIAF or the GND is in `docs/decisions.md`
#: and `docs/legend.md`; it is a decision rather than a trap at this site, so it
#: is not restated here.
#:
#: **Storing a VIAF cluster id is untouched by this.** It is recorded as a cross
#: reference and shown, and it is barred from deciding identity by
#: `tests/test_authorship.py::TestOnlyTheSpineSaysTwoSpellingsAreOnePerson`,
#: which asks every member of `AuthorityScheme` rather than listing the ones it
#: excludes, so a file added to the roster is covered without anybody
#: remembering to.
IDENTITY_SPINE = AuthorityScheme.ISNI


class AuthorNotFound(Exception):
    """No author by that name, or none this Member is allowed to know about.

    **The two are the same answer on purpose**, and the router turns this into a
    404 rather than a 403 for the reason an invisible Book is a 404: a 403 would
    confirm that somebody owns a book by that name, which is exactly what
    privacy withholds.

    An exception rather than `None`, because every caller of the operations that
    raise it treats the case as an error, and returning `None` from a write
    would make "nothing to merge" and "merged nothing" the same value.
    """


@dataclass(frozen=True, slots=True)
class RefusedAssertion:
    """A catalogue's assertion this Library declined, and what it kept instead.

    **The alternative to a `logger.info` and to a schema change.** Two
    catalogues, or one catalogue and one Member, can name different records for
    one spelling. The store holds one value per spelling per scheme, which is
    the invariant that makes "an identifier cannot be retyped" enforceable
    below the application, so the second value cannot be stored. Discarding it
    silently is resolution by precedence; adding a column to hold it moves the
    uniqueness rule into application code that has already been walked past
    three ways.

    So it is neither stored nor dropped: it is reported on the response of the
    request that produced it, to the person standing in front of it. A fact
    about one refresh, not about the Library.

    `kept_provenance` is what makes it actionable. A catalogue losing to another
    catalogue is a real upstream disagreement to look at. A catalogue losing to
    a **member** is somebody's guess outranking a national library, and the
    remedy is to delete the guess and refresh again.
    """

    name: str
    scheme: AuthorityScheme
    asserted: str
    kept: str
    kept_provenance: AuthorityProvenance


@dataclass(frozen=True, slots=True)
class RecordedAssertions:
    """What one catalogue record's assertions did: what stuck, and what did not."""

    stored: list[AuthorIdentifier]
    refused: list[RefusedAssertion]


class DecisionStands(Exception):
    """A batch group would repoint an alias row somebody already wrote.

    **The refusal is the feature, exactly as it is for `IdentifierConflict`.** A
    merge somebody made is an assertion that two spellings are one person; a
    matcher's proposal is a guess. Applying the guess over the assertion is the
    one thing a batch may not do, so the group is refused rather than applied
    with the assertion quietly rewritten.

    It refuses the **whole batch** and not the one group, because a batch is one
    transaction: there is no partially applied state to describe, and reporting
    per group outcomes would invent one. The preview marks such a group held
    back, so a Member reaching this has either raced somebody else's merge or
    written the request by hand.

    `keys` names the group back so a client can say which one, and nothing about
    the standing decision itself: whose row it is and which spelling it folds
    are not this caller's to be told.

    The router maps this to 409 rather than 422, for the reason
    `IdentifierConflict` gives: the request is well formed and the state is what
    refuses it.
    """

    def __init__(self, keys: Sequence[str]) -> None:
        super().__init__("A decision already standing would be repointed.")
        self.keys = tuple(keys)


class IdentifierConflict(Exception):
    """This spelling already carries a different identifier under this scheme.

    **The refusal is the feature.** A display name is a preference and a member
    may overwrite it; an authority identifier is a claim about which record in
    an external file this author is, and a person editing one is only ever
    introducing an error. So there is no operation that changes `identifier` in
    place, and an attempt to assert a second value raises here rather than
    updating the row.

    Removal is a different question and is allowed: see `forget_identifier`.

    The router maps this to 409 rather than 422, because the request is
    well formed and the state is what refuses it.
    """


class Authorship:
    """Author identity in this Library, as one Member sees it."""

    __slots__ = ("_db", "_viewer_id")

    def __init__(self, db: Session, viewer_id: int) -> None:
        self._db = db
        self._viewer_id = viewer_id

    @classmethod
    def seen_by(cls, db: Session, viewer_id: int) -> Authorship:
        """Author identity as this Member sees it.

        Named like `Shelf.seen_by` because it is the same promise: everything
        below is derived from Books this Member may see.
        """
        return cls(db, viewer_id)

    # ── Reading ───────────────────────────────────────────────────────────────

    def _load(self) -> tuple[list[AuthorEntry], list[AuthorAlias]]:
        """Every author this Member can see, and the alias rows behind them.

        **Two statements, whatever the shelf holds**: the visible credit lines,
        and the alias table. Measured by `test_books_authors.py::
        test_the_author_index_costs_two_statements` on a shelf of 40 books,
        which is the same number it costs on a shelf of one.

        The scan is unpaginated on purpose, like `/duplicates` and
        `/locations`: the grouping needs the whole catalogue to count anything
        correctly, and a page of it would count only the page. It selects two
        columns rather than whole rows, so what comes back is one id and one
        string per Book.

        **An unpaginated scan is not an unbounded answer, and `/duplicates`
        is where the two were run together.** That route caps what it returns
        while scanning the whole catalogue exactly as this does. Nothing here
        needs a cap, because an author index is one row per author rather
        than one per Book.

        **The shelf is asked for here and nowhere else in the feature,
        apart from `unidentified`, which is handed its shelf.** Every
        author, every count and every book id downstream is derived from these
        rows, so a Private Book cannot reach an author page, a count, a
        suggestion or a filter without passing this line first.
        """
        return _indexed(self._db, Shelf.seen_by(self._db, self._viewer_id))

    @property
    def entries(self) -> list[AuthorEntry]:
        """Every author on this Member's shelf, most books first."""
        return self._load()[0]

    def listing(self) -> list[AuthorOut]:
        """Every author, as the API serves them.

        **Three statements rather than two**, and the third is the whole
        `author_identifiers` table. `_load`'s two are unchanged, so `entries`,
        `book_ids_for`, `merge` and `unmerge` still cost what they did and only
        the listing pays. The table holds one row per spelling per scheme
        Library wide, so reading it whole and grouping in Python is cheaper than
        a join that would have to name every visible key in an `IN` clause.
        """
        entries, aliases = self._load()
        alias_ids = {row.alias_key: row.id for row in aliases}
        identifiers = self._identifiers_by_key()
        return [self._out(entry, alias_ids, identifiers) for entry in entries]

    def _identifiers_by_key(self) -> dict[str, list[AuthorIdentifier]]:
        """Every stored authority identifier, grouped by the spelling it is filed under.

        **Not filtered, exactly like the alias table**, and for the same reason
        recorded under "The alias mapping is library wide": a row here says
        which record in an external file a *name* means and never says a Book
        exists. What is filtered is which of these rows an entry reaches, and
        that is `_out`, which offers only the keys already on this Member's
        shelf.
        """
        grouped: dict[str, list[AuthorIdentifier]] = {}
        for row in self._db.query(AuthorIdentifier).order_by(AuthorIdentifier.id).all():
            grouped.setdefault(row.author_key, []).append(row)
        return grouped

    def suggestions(self, matcher: Matcher = DEFAULT_MATCHER) -> list[AuthorSuggestionOut]:
        """Names that are probably one person, and what a batch would do with them.

        A suggestion and never a verdict: accepting one writes an alias row,
        and deleting that row puts the shelf back exactly as it was. That is
        true of the `identity` rule as well, which is what keeps a stored ISNI
        from folding two spellings on its own: see `_edges_on_identity`.

        **`matcher` chooses which rules propose**, and it can only ever take
        some away: see `authors.Matcher`. A matcher proposes and never decides,
        so naming the strategy added no way for this to fold anything.

        **`keep_name` is what makes this a review rather than a list.** It is
        the name `merge_batch` would fold each group into, so what is on screen
        is what would be applied. Null means the group is held back: see
        `_batch_keep_name`. Nothing here writes.

        Returns the schema type, like `listing()` and `merge()`. Returning the
        domain `AuthorSuggestion` left the router knowing its field names,
        which is exactly the locality this module exists to remove.

        **Three statements rather than two**, and the third is the whole
        `author_identifiers` table, which is what `listing()` already reads for
        the same reason: one row per spelling per scheme Library wide is cheaper
        read whole and grouped in Python than joined against every visible key.
        `entries`, `book_ids_for`, `merge` and `unmerge` still cost two.
        """
        groups, entries, aliases = self._proposed(matcher)
        by_key = {entry.key: entry for entry in entries}
        # Once per request, not once per group. `_AliasIndex` carries the
        # measurement that makes the difference.
        index = _AliasIndex.of(aliases)
        decided = index.decided
        return [
            AuthorSuggestionOut(
                keys=list(group.keys),
                names=list(group.names),
                reasons=list(group.reasons),
                keep_name=_batch_keep_name(group, by_key, index, decided),
            )
            for group in groups
        ]

    def _proposed(
        self, matcher: Matcher
    ) -> tuple[list[AuthorSuggestion], list[AuthorEntry], list[AuthorAlias]]:
        """What one matcher proposes, with the rows it was derived from.

        The alias rows come back because the proposal needs them and the shelf
        has already been read for them: `keep_name` has to know which keys
        somebody has already decided about, and re-reading the table to find out
        would make a second answer to a question this load already answered.
        """
        entries, aliases = self._load()
        return suggest_merges(entries, self._spines(entries), matcher), entries, aliases

    def _spines(self, entries: Sequence[AuthorEntry]) -> dict[str, frozenset[str]]:
        """Each author's ISNI, which is the only scheme identity is read from.

        **Every value an entry's evidenced spellings carry, not one of them.**
        The set is what lets `_edges_on_identity` tell an identity from a
        disagreement; handing it a single value would pick a winner here, one
        layer below where the rule refusing to pick lives.

        **Built through `_evidenced_keys` and never off `_identifiers_by_key`
        whole, and that is the privacy line rather than tidiness.** The table is
        Library wide and unfiltered, exactly like the alias table, so a spine
        taken from it directly would let a row filed under a spelling that
        survives only on somebody else's Private Book decide that two of this
        Member's authors are one person. That is the breach `_evidenced_keys`
        records a measurement for, arriving through a new door: not a read of
        the row, but a merge suggested because of it.

        **Only `IDENTITY_SPINE`.** A VIAF cluster id, a GND number and a
        national library's control number are all stored beside it and none of
        them may say who somebody is: cluster ids split and merge, and a
        national file's number identifies a record in that file rather than a
        person. That constant names the guard that stops a second scheme
        acquiring this.
        """
        identifiers = self._identifiers_by_key()
        found: dict[str, frozenset[str]] = {}
        for entry in entries:
            values = {
                row.identifier
                for key in _evidenced_keys(entry)
                for row in identifiers.get(key, ())
                if AuthorityScheme(row.scheme) is IDENTITY_SPINE
            }
            if values:
                found[entry.key] = frozenset(values)
        return found

    def book_ids_for(self, author: str) -> list[int]:
        """The visible Books credited to one author, by key or by any spelling.

        Liberal in what it accepts: `author_key` is idempotent on a key this
        API issued, so a link carrying the key and a link carrying the display
        name both land here. A spelling that a merge folded away resolves to
        the person it was folded into, which is what makes an old link keep
        working after a tidy-up.

        Resolved through the **whole** alias map rather than through the
        spellings on this Member's shelf. A link may name a spelling no Book
        carries any more: fold "Le Guin" into "Ursula K. Le Guin", then that
        into "U. K. Le Guin", and the middle name is on nothing. Resolving
        through the shelf returned an empty list for it, which reads as "we own
        nothing by her".

        An unknown name gives an empty list rather than raising. This is a
        filter on a listing, and a listing that matches nothing is empty: the
        alternative turns a stale bookmark into an error page.
        """
        entry = self._entry_for(author)
        return list(entry.book_ids) if entry is not None else []

    def _entry_for(self, author: str) -> AuthorEntry | None:
        """The index entry a key or a spelling resolves to, following aliases."""
        entries, aliases = self._load()
        resolved = resolve_alias_map({row.alias_key: row.canonical_name for row in aliases})
        key = author_key(author)
        canonical = resolved.get(key)
        if canonical is not None:
            key = author_key(canonical)
        return next((entry for entry in entries if entry.key == key), None)

    @staticmethod
    def _out(
        entry: AuthorEntry,
        alias_ids: dict[str, int],
        identifiers: dict[str, list[AuthorIdentifier]],
    ) -> AuthorOut:
        """One index entry as the API serves it.

        `merged` is built from the entry's own `alias_keys`, which
        `build_index` fills in only for a spelling that appears on a Book **this
        Member can see**. That is the privacy line for the alias table: the rows
        are Library wide, and one whose spelling survives only on somebody
        else's Private Book would otherwise announce that the Book exists.
        """
        spelling_for = {author_key(spelling): spelling for spelling in reversed(entry.spellings)}
        # Only keys a visible Book evidences. `_evidenced_keys` carries the
        # measurement of what including `entry.key` here let a member read and
        # delete.
        rows = [row for key in sorted(_evidenced_keys(entry)) for row in identifiers.get(key, [])]
        return AuthorOut(
            key=entry.key,
            name=entry.name,
            book_count=len(entry.book_ids),
            spellings=list(entry.spellings),
            merged=sorted(
                (
                    AuthorMergeOut(alias_id=alias_ids[key], spelling=spelling_for.get(key, entry.name))
                    for key in entry.alias_keys
                    # The author's own key is not a spelling folded **into**
                    # them. A merge writes a row for every key it was given, the
                    # kept one included, which is what pins the display name;
                    # listing it here put "Folded in: J. R. R. Tolkien" under
                    # the heading "J. R. R. Tolkien", with an undo beside it.
                    if key != entry.key and key in alias_ids
                ),
                key=lambda merged: merged.spelling.casefold(),
            ),
            identifiers=[
                AuthorIdentifierOut(
                    id=row.id,
                    spelling=spelling_for.get(row.author_key, entry.name),
                    scheme=AuthorityScheme(row.scheme),
                    identifier=row.identifier,
                    provenance=AuthorityProvenance(row.provenance),
                    asserted_by=AuthoritySupplier(row.asserted_by),
                    checked_by=_supplier_or_none(row.checked_by),
                )
                for row in rows
            ],
            identifier_conflicts=sorted(_disagreements(rows)),
        )

    # ── Writing ───────────────────────────────────────────────────────────────

    def merge(self, keys: list[str], keep_name: str, *, by_user_id: int) -> AuthorOut:
        """Say that these spellings are one person.

        **Nothing in `books` is written.** Every named author keeps its credit
        line exactly as printed, and what changes is one row per spelling saying
        who that spelling means. Deleting the row undoes it, and a later import
        that re-creates the spelling is folded by the row already there. A
        rewrite of the strings could do neither: it is not reversible, and it
        repairs a split only until the same file is imported again.

        A `keep_name` that no Book carries is allowed and is the point: "Le
        Guin, Ursula K." splits into two people, neither spelled correctly, and
        the repair is a name typed by hand.

        Raises `AuthorNotFound` for a key naming nobody this Member can see.
        """
        entries, aliases = self._load()
        by_key = {entry.key: entry for entry in entries}

        # `author_key` on what arrived, not the raw string. It is idempotent on
        # a key this API issued, so a caller may send either the key or a
        # spelling of the name and gets the same answer.
        requested = {author_key(key) for key in keys}
        # An author the caller can see, or a spelling a previous merge folded
        # away that they can still see the effect of. The second half is what
        # lets a merge be corrected without undoing it first: the folded
        # spelling is no longer an author in its own right, so it is not in
        # `by_key`.
        reachable = by_key.keys() | {key for entry in entries for key in entry.alias_keys}
        if any(key not in reachable for key in requested):
            raise AuthorNotFound

        keep_name = self._resolved_keep_name(keep_name, requested, aliases)
        keep_key = author_key(keep_name)
        self._fold_into(keep_name, requested, aliases, by_user_id=by_user_id)
        self._db.commit()

        entries, aliases = self._load()
        alias_ids = {row.alias_key: row.id for row in aliases}
        merged = next((entry for entry in entries if entry.key == keep_key), None)
        if merged is None:
            # Unreachable while every requested key named an author with a
            # visible Book, which is what the check above enforces. It is here
            # for the race: another Member trashing the last of those Books
            # between the two index reads leaves an author with nothing to show.
            raise AuthorNotFound
        return self._out(merged, alias_ids, self._identifiers_by_key())

    def _fold_into(
        self,
        keep_name: str,
        requested: set[str],
        aliases: list[AuthorAlias],
        *,
        by_user_id: int,
    ) -> None:
        """`merge`'s writes, uncommitted: every requested key, and every row
        pointing at one, made to name `keep_name`."""
        keep_key = author_key(keep_name)
        for row in aliases:
            # Rows that pointed at a name being folded away have to come along,
            # or they are left naming somebody who is now a spelling of
            # somebody else.
            if author_key(row.canonical_name) in requested and row.alias_key != keep_key:
                row.canonical_name = keep_name

        by_alias_key = {row.alias_key: row for row in aliases}
        for key in sorted(requested):
            existing = by_alias_key.get(key)
            if existing is not None:
                existing.canonical_name = keep_name
            else:
                self._db.add(
                    AuthorAlias(
                        alias_key=key,
                        canonical_name=keep_name,
                        created_by_user_id=by_user_id,
                    )
                )

    @staticmethod
    def _resolved_keep_name(keep_name: str, requested: set[str], aliases: list[AuthorAlias]) -> str:
        """The name to keep, followed one hop if it is itself already folded.

        Following it keeps the map flat: without this the new rows would point
        at a name that itself points elsewhere, and resolution would depend on
        the order the rows are read in.

        Followed whoever the row belongs to: a canonical name is Library wide
        and is withheld from nobody, so there is nothing here to withhold.
        **A collection's name used to stand here as the comparison and no
        longer can**, because that label is now withheld from a member who can
        see nothing filed under it; the claim above rests on `AuthorAlias`'s
        own docstring instead, where it is argued rather than borrowed. Gating
        this on what the caller can see was tried and withdrawn: it made a
        chain storable, and it disagreed with the `reachable` set above, which
        is a different question with a different answer.

        **But not a row naming one of the keys being merged.** Reversing a merge
        is folding A and B the other way round, which arrives as the same two
        keys with the other `keep_name`; following the row that says "B means A"
        would rewrite the request back into itself and answer 200 with nothing
        changed.
        """
        by_alias_key = {row.alias_key: row for row in aliases}
        existing_target = by_alias_key.get(author_key(keep_name))
        if existing_target is not None and existing_target.alias_key not in requested:
            return existing_target.canonical_name
        return keep_name

    def merge_batch(self, groups: Sequence[AuthorMergeGroup], *, by_user_id: int) -> AuthorBatchMergeOut:
        """Apply several merges as one, or none of them.

        **Two index reads, one pass, one commit, whatever the batch holds**: one
        read to validate and write against, one to answer with. Calling `merge`
        per group would read the whole visible shelf twice and commit once per
        group, so a hundred groups would be two hundred scans of `books` and a
        hundred transactions.

        **It only ever adds rows.** A key that already carries a row is skipped
        rather than rewritten, so no batch changes what an existing row says or
        which spelling it says it in. That is the literal form of the rule the
        whole feature turns on, and it is checked on the raw column rather than
        through `author_key`, which would normalise exactly the difference away.

        **There is no partial failure, which is what makes a batch reviewable.**
        Every group is checked before any row is written, so a refusal leaves
        the Library exactly as it was and the Member re-reads the preview rather
        than working out which half happened. Raises `AuthorNotFound` for a key
        naming nobody they can see, the same rule `merge` applies, and
        `DecisionStands` where applying a group would repoint a row somebody
        already wrote.

        **Groups do not interact, and that is by construction rather than by
        care.** `AuthorMergeBatchRequest` refuses a spelling appearing in two
        groups, and `AuthorMergeGroup` refuses a `keep_name` that is not one of
        the group's own, so every group writes rows keyed inside itself pointing
        at a key inside itself. A group's rows therefore cannot change what
        `_would_repoint` answers for another, which is what makes validating all
        of them against the state the batch started in sound.

        That same rule is why `_resolved_keep_name` is not called here and its
        absence is not an omission: it follows a `keep_name` that is itself
        already folded, and a name inside the group is a name the index still
        carries, so there is nothing to follow.
        """
        entries, aliases = self._load()
        planned = self._batch_plan(groups, entries, aliases)
        self._add_batch_rows(planned, aliases, by_user_id)
        self._db.commit()
        return AuthorBatchMergeOut(merged=self._batch_answer(planned))

    @staticmethod
    def _batch_plan(
        groups: Sequence[AuthorMergeGroup], entries: list[AuthorEntry], aliases: list[AuthorAlias]
    ) -> list[tuple[list[str], str]]:
        """Each group as its sorted keys and its `keep_name`, every group checked before any is.

        Raises `AuthorNotFound` or `DecisionStands` as `merge_batch` says.
        """
        reachable = {entry.key for entry in entries} | {key for entry in entries for key in entry.alias_keys}
        # One pass over the alias table for the whole batch, not one per group.
        index = _AliasIndex.of(aliases)
        planned: list[tuple[list[str], str]] = []
        for group in groups:
            requested = {author_key(key) for key in group.keys}
            if any(key not in reachable for key in requested):
                raise AuthorNotFound
            if _would_repoint(index, requested, author_key(group.keep_name)):
                raise DecisionStands(sorted(requested))
            planned.append((sorted(requested), group.keep_name))
        return planned

    def _add_batch_rows(
        self, planned: list[tuple[list[str], str]], aliases: list[AuthorAlias], by_user_id: int
    ) -> None:
        """One alias row for each planned key that carries none yet, uncommitted."""
        by_alias_key = {row.alias_key: row for row in aliases}
        for requested_keys, keep_name in planned:
            for key in requested_keys:
                if key in by_alias_key:
                    # **Left exactly as it is, which is where this pass departs
                    # from `merge`'s deliberately.** `_would_repoint` has
                    # already proved the row names the same person, so an
                    # assignment could only change the *spelling* stored in
                    # `canonical_name`, and `build_index` reads the displayed
                    # name out of that column. Writing it would mean a batch
                    # renaming somebody on the strength of a `keep_name` that
                    # merely normalises to the same key, which is what "the
                    # batch only ever adds rows" says it does not do.
                    #
                    # `merge` may still do it: one merge is a person choosing a
                    # name, and renaming is the thing it is for.
                    continue
                row = AuthorAlias(
                    alias_key=key,
                    canonical_name=keep_name,
                    created_by_user_id=by_user_id,
                )
                self._db.add(row)
                by_alias_key[key] = row

    def _batch_answer(self, planned: list[tuple[list[str], str]]) -> list[AuthorOut]:
        """Each planned group's author as it reads after the commit."""
        entries, aliases = self._load()
        alias_ids = {row.alias_key: row.id for row in aliases}
        identifiers = self._identifiers_by_key()
        merged: list[AuthorOut] = []
        for _requested_keys, keep_name in planned:
            entry = next((item for item in entries if item.key == author_key(keep_name)), None)
            # Unreachable while every key named an author with a visible Book,
            # which `_batch_plan` enforces. Here for the race `merge` records:
            # another Member trashing the last of those Books between the two
            # reads leaves an author with nothing to show.
            if entry is None:
                raise AuthorNotFound
            merged.append(self._out(entry, alias_ids, identifiers))
        return merged

    def unmerge(self, alias_id: int) -> None:
        """Undo one merge. The spelling becomes its own author again.

        This is why merging is allowed to guess. Nothing was rewritten, so
        removing the row restores exactly the state before it was written, and
        the Books were never involved.

        A row whose spelling is on no Book this Member can see raises
        `AuthorNotFound`, and the reason is authority rather than secrecy: undo
        what you can see the effect of. The page offers this beside the spelling
        it folded, so a row with no such spelling on your shelf has no button
        here and no meaning here either.

        That leaves an **orphan** alias, whose spelling is on nobody's shelf
        because the Book was deleted, unreachable and undeletable. Accepted: it
        maps a name nothing is credited with, so it changes no view, and it
        starts working again by itself if an import re-creates that spelling,
        which is the property the whole design is for.
        """
        alias = self._db.get(AuthorAlias, alias_id)
        if alias is None:
            raise AuthorNotFound

        if not any(alias.alias_key in entry.alias_keys for entry in self.entries):
            raise AuthorNotFound

        self._db.delete(alias)
        self._db.commit()

    # ── Authority identifiers ─────────────────────────────────────────────────
    #
    # Which record in an external file a spelling means, as opposed to which
    # person this Household decided two spellings are. Both are keyed on a
    # spelling and they are not the same claim: an alias is a preference and is
    # editable, an identifier is a fact and is not. `models.AuthorIdentifier`
    # holds the asymmetry in full.

    def record_catalogue_assertions(
        self, assertions: Iterable[AuthorityAssertion], *, credited: str | None
    ) -> RecordedAssertions:
        """Store what a record found by this Book's own ISBN said, without asking.

        **Certain, and that is the caller's claim rather than this method's.**
        `100 $0` on a record the server fetched for a verified ISBN is a
        cataloguer's assertion about *this* Book, so it is stored silently. The
        identical subfield on a record found by a title and author search is a
        guess about somebody with a similar name, and the way that guess is
        refused is that no search path calls this. See
        `catalogue.AuthorityAssertion` for why certainty is not a field.

        **Never fed from a request body.** Every caller passes a
        `catalogue.Record` the server fetched itself. A payload the client
        posted back would let a member type any number and have it stored with
        `CATALOGUE` provenance, which is exactly the laundering
        `IdentifierConflict` exists to prevent, only from the other end.

        **A conflicting assertion is kept and reported, not discarded.** A
        refresh must not answer 500 because a catalogue disagrees with a number
        already stored, so the stored value stands and nothing raises. What
        changed is that the losing assertion used to vanish into a
        `logger.info`, which is resolution by precedence: whoever wrote first
        won, silently, and that is exactly what this feature refuses to do for
        two authority files.

        **The live case is not catalogue against catalogue, it is a member's
        guess beating a catalogue.** A Member confirms a number for a spelling
        that has none, a later refresh brings the DNB's real one, and the
        catalogue's fact lost to the guess with nothing on screen. That inverts
        this feature's own premise, that a person editing an identifier is only
        ever introducing an error, and it is reachable today with one supplier.

        So the refusal is returned rather than logged away, and the two handlers
        that call this put it on the response, where the person who caused the
        disagreement is standing. **No column and no migration**: it is a fact
        about one request, not about the Library.

        **`credited` is the Book's own credit line, and it is required.** Only
        an assertion naming somebody that line carries is stored, which is what
        makes `_evidenced_keys` reachable by construction rather than by
        convention. It is not a formality: `evidence.apply_record` skips
        `author` whenever the Book already has one under `Policy.FILL_GAPS`,
        which the route picks when its `overwrite` is false, the default, so on
        the commonest enrichment there is the catalogue's spelling **never
        reaches `books.author`**. Measured through
        the real handler with a Book credited `S. P. Kane` and a DNB record
        spelling the same person `Kane, Sean P.`: one `POST /enrich` wrote a row
        under `sean p kane`, `listing()` and `identifiers_for` could not see it,
        `forget_identifier` raised, and the response called it stored.

        Keyword-only and undefaulted so a new call site has to answer the
        question rather than inherit the old behaviour.

        **Storing nothing is the right answer when the spelling is not
        adopted.** The app then holds no evidence tying that identifier to any
        name it carries, and the Member still reaches the same record through
        the name search route, where confirming it files it under a spelling the
        shelf does carry.
        """
        carried = {
            key for spelling in split_authors(credited or "") if (key := _storable_key(spelling)) is not None
        }
        stored: list[AuthorIdentifier] = []
        refused: list[RefusedAssertion] = []
        # Bounded before anything is looked up, so a hostile record costs one
        # slice rather than one query per assertion. See
        # `MAX_ASSERTIONS_PER_RECORD`.
        for assertion in list(assertions)[:MAX_ASSERTIONS_PER_RECORD]:
            key = _carried_key(assertion, carried)
            if key is None:
                continue
            outcome = self._catalogue_row(key, assertion)
            if isinstance(outcome, RefusedAssertion):
                refused.append(outcome)
            else:
                stored.append(outcome)
        if stored:
            self._db.commit()
        return RecordedAssertions(stored=stored, refused=refused)

    def _catalogue_row(self, key: str, assertion: AuthorityAssertion) -> AuthorIdentifier | RefusedAssertion:
        """The row this assertion is stored as, the row that already agrees, or the refusal.

        A new row is added uncommitted; `record_catalogue_assertions` commits.
        """
        existing = self._identifier_row(key, assertion.scheme)
        if existing is None:
            row = AuthorIdentifier(
                author_key=key,
                scheme=assertion.scheme,
                identifier=assertion.identifier,
                provenance=AuthorityProvenance.CATALOGUE,
                # Null by check constraint on a CATALOGUE row: a machine
                # assertion never names a person. See
                # `ck_author_identifiers_asserter`.
                created_by_user_id=None,
                # The catalogue and nothing else, by
                # `ck_author_identifiers_supplier`. Nothing checks it: the
                # DNB's own record is the only file asked.
                asserted_by=AuthoritySupplier.CATALOGUE,
                checked_by=None,
            )
            self._db.add(row)
            return row
        if existing.identifier != assertion.identifier:
            return RefusedAssertion(
                name=assertion.name,
                scheme=assertion.scheme,
                asserted=assertion.identifier,
                kept=existing.identifier,
                kept_provenance=AuthorityProvenance(existing.provenance),
            )
        return existing

    def confirm_identifier(
        self,
        author: str,
        scheme: AuthorityScheme,
        identifier: str,
        *,
        by_user_id: int,
    ) -> AuthorIdentifier:
        """A Member confirming a candidate that did not come from this Book's record.

        The other half of `record_catalogue_assertions`: a name search returns a
        candidate rather than a match, because a name is not a key and two
        authors share one. Nothing stores it until somebody says it is the right
        person, and that decision is recorded as `MEMBER` provenance so an audit
        of the list can tell it from a machine's.

        `author` is a key or any spelling, resolved the way every other
        operation here resolves one.

        Raises `AuthorNotFound` for a name naming nobody this Member can see,
        which is the same authority rule `unmerge` applies: confirm what you can
        see the effect of. Raises `IdentifierConflict` where the spelling
        already carries a different value under this scheme, because retyping is
        the one thing this store refuses.
        """
        entry = self._entry_for(author)
        if entry is None:
            raise AuthorNotFound
        key = _confirmable_key(entry)
        if key is None:
            raise AuthorNotFound

        existing = self._identifier_row(key, scheme)
        if existing is not None:
            if existing.identifier != identifier:
                raise IdentifierConflict
            return existing

        row = AuthorIdentifier(
            author_key=key,
            scheme=scheme,
            identifier=identifier,
            provenance=AuthorityProvenance.MEMBER,
            created_by_user_id=by_user_id,
            # The request named the value, whatever search showed it first.
            # A file whose record by it names this author is recorded
            # afterwards by `record_check`, because asking one here would
            # put an outbound request in front of the 409.
            asserted_by=AuthoritySupplier.MEMBER,
            checked_by=None,
        )
        self._db.add(row)
        self._db.commit()
        return row

    def record_check(self, row: AuthorIdentifier, checked_by: AuthoritySupplier) -> None:
        """Record that a second file named this row's value.

        **The only change a stored row ever takes**, and it never touches
        `identifier`, so the retype `AuthorIdentifier` refuses stays refused. A
        row already checked keeps its first checker, and a file is never
        recorded as checking a value it supplied itself: either would rewrite
        what the row says happened.

        The caller has already compared the value: this records the outcome,
        it does not ask anybody.
        """
        if _note_check(row, checked_by):
            self._db.commit()

    def record_cross_references(
        self,
        author: str,
        references: Mapping[AuthorityScheme, SuppliedIdentifier],
        *,
        by_user_id: int,
    ) -> RecordedAssertions:
        """Store the other files' numbers that came with a confirmed record.

        **The second half of `confirm_identifier`, not a second door into the
        table.** A Member confirms a *person*, and a GND record for that person
        already carries their ISNI, LCNAF number, VIAF cluster and Wikidata
        item, and names the VIAF cluster that carries their six national library
        numbers. Before this, all of it was shown once and dropped.

        **`references` must come from `authority.cross_references` or
        `authority.national_identifiers` on a candidate the server itself
        resolved, never from a request body.** This
        is the rule `record_catalogue_assertions` states and the reason is the
        same: a payload the client posted back would let a member type any
        number and have it stored, which is the laundering `IdentifierConflict`
        exists to prevent, from the other end. Nothing in this signature can
        enforce it, so the router is where it is kept and where it is tested.

        **A conflict here is reported, not raised**, and that is the difference
        from `confirm_identifier`. The primary write is what the Member asked
        for and a refusal of it is an error they must see. These are facts that
        arrived with it, so one of them colliding with a value already held must
        not undo a confirmation that succeeded. `RecordedAssertions` is the
        shape `record_catalogue_assertions` already returns for exactly this,
        and `RefusedAssertion.kept_provenance` is what tells the reader whether
        a person's earlier guess or another record is what is being outranked.

        **Provenance is `MEMBER` on every row, and `created_by_user_id` is set.**
        The identifier is the authority file's, but nothing tied it to this
        author until a person said the record was theirs. Filing it as
        `CATALOGUE` would say the DNB asserted it about a Book this Library
        holds, which is what `record_catalogue_assertions` means and is not what
        happened here. It would also violate `ck_author_identifiers_asserter`,
        which forbids a named asserter on a `CATALOGUE` row, so the honest
        answer and the enforceable one are the same one. **Which file supplied
        the number is a separate column**, `asserted_by`, read off each
        `SuppliedIdentifier` with the file that checked it.

        **Bounded by the enum**, which is why there is no slice here. The key
        type is `AuthorityScheme`, so a mapping cannot hold more entries than
        the enum has members. `record_catalogue_assertions` takes an `Iterable`
        off a catalogue record and needs `MAX_ASSERTIONS_PER_RECORD` for it.

        Raises `AuthorNotFound` on a name naming nobody this Member can see, the
        same authority rule `confirm_identifier` applies.
        """
        entry = self._entry_for(author)
        if entry is None:
            raise AuthorNotFound
        key = _confirmable_key(entry)
        if key is None:
            raise AuthorNotFound

        stored: list[AuthorIdentifier] = []
        refused: list[RefusedAssertion] = []
        for scheme, supplied in references.items():
            if not _storable_identifier(supplied.identifier):
                logger.info(
                    "Dropped an unstorable cross reference: %r",
                    scheme,
                    extra=logs.event("author_identifier.dropped", scheme=scheme, reason="unstorable"),
                )
                continue
            outcome = self._cross_reference_row(key, entry.name, scheme, supplied, by_user_id=by_user_id)
            if isinstance(outcome, RefusedAssertion):
                refused.append(outcome)
            else:
                stored.append(outcome)
        if stored:
            self._db.commit()
        return RecordedAssertions(stored=stored, refused=refused)

    def _cross_reference_row(
        self, key: str, name: str, scheme: AuthorityScheme, supplied: SuppliedIdentifier, *, by_user_id: int
    ) -> AuthorIdentifier | RefusedAssertion:
        """The row this cross reference is stored as, the row that already
        agrees, or the refusal: `_catalogue_row`'s answer, filed as `MEMBER`.

        A new row is added uncommitted; `record_cross_references` commits.
        """
        identifier = supplied.identifier
        existing = self._identifier_row(key, scheme)
        if existing is None:
            row = AuthorIdentifier(
                author_key=key,
                scheme=scheme,
                identifier=identifier,
                provenance=AuthorityProvenance.MEMBER,
                created_by_user_id=by_user_id,
                asserted_by=supplied.asserted_by,
                checked_by=supplied.checked_by,
            )
            self._db.add(row)
            return row
        if existing.identifier != identifier:
            return RefusedAssertion(
                name=name,
                scheme=scheme,
                asserted=identifier,
                kept=existing.identifier,
                kept_provenance=AuthorityProvenance(existing.provenance),
            )
        # An agreeing row gains the check this assertion carries, by the
        # rule `record_check` keeps; without it a row stored unchecked stays
        # so however many files later name the same value.
        if supplied.checked_by is not None:
            _note_check(existing, supplied.checked_by)
        return existing

    def forget_identifier(self, identifier_id: int) -> None:
        """Remove a wrong identifier. A later import may write it again.

        **"Never edited" must not mean "never removable."** An upstream cluster
        can be wrong, and a fact that cannot be corrected is a trap rather than
        an invariant. Deleting is the correction, and re-import is the undo, so
        nothing here is lost that a catalogue cannot say again.

        A row filed under a spelling on no Book this Member can see raises
        `AuthorNotFound`, for the reason `unmerge` gives: authority rather than
        secrecy, and the page offers this beside the spelling it names.
        """
        row = self._db.get(AuthorIdentifier, identifier_id)
        if row is None:
            raise AuthorNotFound
        if row.author_key not in self._visible_keys():
            raise AuthorNotFound
        self._db.delete(row)
        self._db.commit()

    def identifiers_for(self, author: str) -> list[AuthorIdentifier]:
        """Every identifier stored for one author, by key or by any spelling.

        Raises `AuthorNotFound` for a name naming nobody this Member can see,
        which is what makes this the access check for the authority lookup as
        well as its input: a caller who cannot see the author cannot use this
        app to ask an outside service about them either.

        An author who exists and carries none answers an empty list, which is
        the ordinary case and is what sends the caller down the name search
        route.
        """
        entry = self._entry_for(author)
        if entry is None:
            raise AuthorNotFound
        identifiers = self._identifiers_by_key()
        return [row for key in sorted(_evidenced_keys(entry)) for row in identifiers.get(key, [])]

    def spelling_for(self, key: str) -> str:
        """The shelf spelling one stored key belongs to.

        For rendering a single identifier row, where `listing()` renders many
        and already has the entries in hand. A key nothing on the shelf carries
        answers with the key itself, which is the honest answer and is what
        `_out` falls back to as well.

        The key is normalised past being readable (`le guin ursula k`), which is
        why nothing serves it to a person unresolved.
        """
        for entry in self.entries:
            for spelling in entry.spellings:
                if author_key(spelling) == key:
                    return spelling
        return key

    def display_name(self, author: str) -> str:
        """The name this Library shows for one author, by key or by any spelling.

        The name rather than the key, because the key is normalised past the
        point of being a name: `author_key` folds case, accents and punctuation,
        so putting one to an authority file would search for
        `le guin ursula k`.

        Raises `AuthorNotFound` on the same rule as everything else here.
        """
        entry = self._entry_for(author)
        if entry is None:
            raise AuthorNotFound
        return entry.name

    def _identifier_row(self, key: str, scheme: AuthorityScheme) -> AuthorIdentifier | None:
        """The row this spelling already carries under one scheme, if any."""
        return (
            self._db.query(AuthorIdentifier)
            .filter(
                AuthorIdentifier.author_key == key,
                AuthorIdentifier.scheme == scheme,
            )
            .one_or_none()
        )

    def _visible_keys(self) -> set[str]:
        """Every spelling key that resolves to somebody on this Member's shelf."""
        return {key for entry in self.entries for key in _evidenced_keys(entry)}


@dataclass(frozen=True, slots=True)
class _AliasIndex:
    """The alias table keyed both ways, built once per request.

    **Built once because the alternative was quadratic on a plain GET.** The
    proposal asks `_would_repoint` per group, and a hundred groups against an
    alias table scanned whole is a hundred passes over it. Measured on one
    machine, in process and **not on a suite runner**, so these figures are
    comparable with each other and with nothing else. `suggestions()` with the
    returned groups pinned at 100:

        alias rows     0        1,000     10,000
        suggestions()  0.01s    0.36s     4.35s

    Linear in both factors, and the second one is not bounded by anything a
    reader controls: `alias_key` is unique per spelling, a row outlives the Book
    it was created for (`models.AuthorAlias`), so the table only grows, and the
    published image runs uvicorn without `--workers`. Indexed, both callers pay
    one pass over the table and then dictionary lookups.

    **Re-derived after the fix by counting `author_key` calls rather than
    seconds**, because a count is comparable across machines and a duration is
    not. At 100 groups the calls are now `rows + groups`, measured 100 / 1,100 /
    10,100 / 50,100 at 0 / 1,000 / 10,000 / 50,000 rows, where the scan was
    `rows x groups` and would have been a million at ten thousand rows. The
    seconds on that same machine fell from 4.35 to 0.037 at ten thousand. **The
    count is the figure that transfers; the seconds are not.**

    **`by_target` holds a list rather than one key**, because several spellings
    fold into one person and every one of them is a row that would be repointed.
    """

    #: `alias_key` -> the key of the person that spelling means.
    by_alias: dict[str, str]
    #: The key of a person -> every `alias_key` that means them.
    by_target: dict[str, list[str]]

    @classmethod
    def of(cls, aliases: Sequence[AuthorAlias]) -> _AliasIndex:
        by_alias: dict[str, str] = {}
        by_target: dict[str, list[str]] = {}
        for row in aliases:
            target = author_key(row.canonical_name)
            by_alias[row.alias_key] = target
            by_target.setdefault(target, []).append(row.alias_key)
        return cls(by_alias=by_alias, by_target=by_target)

    @property
    def decided(self) -> set[str]:
        """Every key an alias row already says something about.

        Both ends of every row: the spelling it folds, and the person it folds
        that spelling into. **Both ends, because neither alone is the set.** A
        merge writes a row per key it was *given*, which is every spelling when
        the page sends them and need not include the kept one, so the person
        folded into is reached through the canonical end and the spellings
        through the other.

        **Read off the alias table whole, which is library wide, and not off
        `entry.alias_keys`, which is filtered to what this Member can see.**
        That is a deliberate choice against the narrower set and the reason is
        which way the two fail. Filtered, a decision whose folded spelling
        survives only on somebody else's Private Book looks like no decision at
        all, and the batch silently repoints it, which is the one thing this
        feature refuses. Whole, the batch declines to touch a group and says
        only that it declined.

        What that concedes is the disclosure `docs/decisions.md` already
        concedes under "The alias mapping is library wide": that a name means
        somebody. It does not say which spelling was folded, who folded it, or
        that any Book exists, and `AuthorSuggestionOut.keep_name` carries no
        detail beyond the group being held back.
        """
        return set(self.by_alias) | set(self.by_target)


def _would_repoint(index: _AliasIndex, requested: set[str], keep_key: str) -> bool:
    """Whether folding these keys into that one changes who an existing row means.

    **The one definition of "a member's decision is not cleared", used by the
    preview and by the write.** A decision is "this spelling means that person",
    so what may not change is the person a row points at. Rewriting a row's
    `canonical_name` to a different spelling of the same person changes nothing
    it asserts, and the comparison is on `author_key` for exactly that reason.

    The two arms are the two passes `merge` runs, read for their effect rather
    than for their shape:

    * a row **for** one of these keys is repointed at `keep_key`, which changes
      it unless it already pointed there;
    * a row **at** one of these keys is repointed at `keep_key` too, unless it
      is the kept key's own row, and that changes it unless it already pointed
      there.

    Nothing here is deleted by either pass, so a row surviving unchanged is a
    decision surviving intact.

    **Lookups rather than a scan**, which is why it takes the index: see
    `_AliasIndex` for the measurement that made the scan untenable.
    """
    for key in requested:
        if (target := index.by_alias.get(key)) is not None and target != keep_key:
            return True
    for key in requested:
        if key == keep_key:
            continue
        if any(alias != keep_key for alias in index.by_target.get(key, ())):
            return True
    return False


def _batch_keep_name(
    group: AuthorSuggestion,
    by_key: Mapping[str, AuthorEntry],
    index: _AliasIndex,
    decided: set[str],
) -> str | None:
    """The name a batch would fold this group into, or None where it is held back.

    **A decided name wins.** Where exactly one name in the group is one somebody
    has already merged into, that is the name kept, and that case is what makes
    a batch worth having: an import creates a new spelling of a person a Member
    established months ago, and the batch files it under the name they chose
    rather than under whichever spelling happens to be commonest today.

    **Otherwise the most credited name**, ties broken by the order the index is
    sorted in, so two runs over one shelf propose the same name. It is a count
    over Books this Member can see, so two Members may be offered different
    names for one group; that is the same filtering every count in this API
    carries, and the name is on screen before anything is written.

    **None means held back**, and the only thing that holds a group back is
    `_would_repoint`: two names in it that somebody has already decided about,
    or one whose decision this fold would rewrite. Deciding it by asking
    `_would_repoint` rather than by counting the decided names is the point:
    the count is a proxy and this is the rule itself.
    """
    requested = set(group.keys)
    entries = [by_key[key] for key in group.keys if key in by_key]
    if not entries:
        return None
    already = sorted(requested & decided)
    if already:
        candidate = next((entry.name for entry in entries if entry.key == already[0]), None)
    else:
        # Most Books first, then the index's own order, which is what
        # `build_index` sorts by. `min` on the negated count keeps both
        # directions in one key.
        candidate = min(
            entries, key=lambda entry: (-len(entry.book_ids), entry.name.casefold(), entry.key)
        ).name
    if candidate is None:
        return None
    if _would_repoint(index, requested, author_key(candidate)):
        return None
    return candidate


def unidentified(db: Session, shelf: Shelf) -> tuple[int, int]:
    """The authors credited on `shelf`'s Books, and how many of them no stored
    authority identifier names (CAT4).

    An author counts as identified where a row is filed under a spelling a Book
    on `shelf` evidences (`_evidenced_keys`), the same reach a listing has, so
    a row reachable only through a name no Book on it carries identifies
    nobody here. The caller chooses the shelf: the library statistics hand in
    the library's own copies, never a member's private ones.
    """
    entries, _aliases = _indexed(db, shelf)
    # Through `query` rather than `scalars`, a name the guard on this module reads as a write.
    filed = {key for (key,) in db.query(AuthorIdentifier.author_key).distinct()}
    return len(entries), sum(1 for entry in entries if not _evidenced_keys(entry) & filed)


def _indexed(db: Session, shelf: Shelf) -> tuple[list[AuthorEntry], list[AuthorAlias]]:
    """Every author on `shelf`, and the alias rows behind them: two statements."""
    # Narrowed with `cast` because `Shelf.select` takes `*columns` and so
    # resolves to `Session.query`'s untyped fallback overload rather than
    # to the two-column one. A `Row` unpacks and compares as a tuple at
    # runtime, so the cast states the pair this statement selects and
    # `build_index` takes; it is the only place that knows it, and getting
    # it wrong is a mypy error at `build_index` rather than a silent
    # widening.
    rows = cast(
        "list[tuple[int, str | None]]",
        shelf.select(Book.id, Book.author).filter(Book.author.isnot(None)).all(),
    )
    # Ordered oldest first, which is what makes "the most recent decision
    # wins" mean something in `build_index` when two aliases name one
    # person with different spellings.
    #
    # The alias table is Library wide and not filtered, which is the
    # decision recorded in `docs/decisions.md` under "The alias mapping is
    # library wide". A row says who a name means; it never says a Book
    # exists.
    aliases = db.query(AuthorAlias).order_by(AuthorAlias.id).all()
    entries = build_index(rows, {row.alias_key: row.canonical_name for row in aliases})
    return entries, aliases


def _evidenced_keys(entry: AuthorEntry) -> set[str]:
    """Every spelling key this person reaches that a **visible Book** carries.

    **The one place the reachable set is built, and `entry.key` is deliberately
    not in it.** That omission is a fix for a privacy breach rather than a
    tidy-up, so it must not be undone: `entry.key` is derived from `entry.name`,
    `entry.name` is an alias row's `canonical_name` once a merge has run, and
    `merge` accepts a `keep_name` that **no Book carries** by design, which
    `test_a_name_no_book_carries_is_allowed` pins. So a member could merge their
    own author under a name they guessed, and that guess became a key reaching
    rows derived from somebody else's Private Book.

    Measured through this module's seam before the fix, attacker owning only
    `Terry Pratchett` and a stranger owning a Private book by `Sean P. Kane`
    with one catalogue row: `listing()` went from `[]` to
    `('Sean P. Kane', '1042243212', CATALOGUE)`, `identifiers_for` returned the
    row, and `forget_identifier` **deleted it**. A destructive write against
    data derived from a Book the caller cannot see.

    The other two terms are evidence by construction. `build_index` records
    `alias_keys` from the visible rows it was handed, and `spellings` is the set
    of credit line spellings on those same rows, so neither can name a Book this
    Member cannot see.

    **The cost is an orphan, taken deliberately.** A row filed under a key no
    visible Book carries is unreachable and undeletable here. That is the trade
    `AuthorAlias` already documents for the alias table, and it is narrow rather
    than routine, because both writers are now constrained to evidenced keys:
    `record_catalogue_assertions` stores only an assertion naming somebody the
    Book's own credit line carries, and `confirm_identifier` files under a
    spelling the shelf carries rather than under the display name.

    **That first clause used to say "files under the catalogue's own spelling,
    which reaches `books.author` on the same refresh", and it was false on the
    commonest path there is.** `evidence.apply_record` skips `author`
    whenever the Book already has one under `Policy.FILL_GAPS`, which the route
    picks when its `overwrite` is false, the default, so an ordinary
    `POST /enrich` never adopts the catalogue's spelling. Measured through the
    real handler: a Book credited `S. P. Kane`
    enriched from a DNB record spelling the same person `Kane, Sean P.` wrote a
    row under `sean p kane`, which `listing()` and `identifiers_for` could not
    see, `forget_identifier` refused, and the response reported as stored.
    Unreclaimable, and every `GET /authors` reads the whole table.

    So nothing this app writes lands on an unevidenced key. A hand edit, a
    restore or a deleted Book can still produce one.
    """
    return set(entry.alias_keys) | {author_key(spelling) for spelling in entry.spellings}


def _supplier_or_none(value: str | None) -> AuthoritySupplier | None:
    """A stored `checked_by` as the enum, or None where no file checked it."""
    return None if value is None else AuthoritySupplier(value)


def _disagreements(rows: list[AuthorIdentifier]) -> set[AuthorityScheme]:
    """The schemes on which the spellings folded into one person do not agree.

    **Reported rather than resolved.** Two alias keys carrying different GND
    numbers means either the local merge is wrong or the upstream cluster is,
    and there is no rule that says which. Automatic merging on a shared
    identifier is out of scope for the same reason in the other direction.
    """
    values: dict[AuthorityScheme, set[str]] = {}
    for row in rows:
        values.setdefault(AuthorityScheme(row.scheme), set()).add(row.identifier)
    return {scheme for scheme, seen in values.items() if len(seen) > 1}


def _confirmable_key(entry: AuthorEntry) -> str | None:
    """The key a Member's own confirmation is filed under.

    **The most used spelling on the shelf, not the display name**, and the
    difference is a defect rather than a preference. `entry.name` is an alias
    row's `canonical_name` once a merge has run, and `merge` accepts a
    `keep_name` no Book carries: filing here under that name put the row on an
    unevidenced key, so `_evidenced_keys` could not reach it and a second merge
    to a different `keep_name` orphaned it outright, invisible in the listing
    and undeletable through `forget_identifier`.

    A spelling is the right key anyway, and not merely the safe one: this table
    is per spelling by design, exactly as `author_aliases` is, and the display
    name is the one string in the whole feature that is a choice rather than
    something a Book carries.

    `spellings` is ordered most used first by `build_index`, and it is non empty
    for any entry, because an entry is derived from credit lines. The None is
    for the case that cannot happen and would otherwise file a row under `""`,
    which no spelling can ever match.
    """
    if not entry.spellings:
        return None
    return _storable_key(entry.spellings[0])


def _carried_key(assertion: AuthorityAssertion, carried: set[str]) -> str | None:
    """The key an assertion is stored under, or None, logged, when it is not stored."""
    key = _storable_key(assertion.name)
    if key is None or not _storable_identifier(assertion.identifier):
        logger.info(
            "Dropped an unstorable authority assertion: %r",
            assertion,
            extra=logs.event("authority_assertion.dropped", scheme=assertion.scheme, reason="unstorable"),
        )
        return None
    if key not in carried:
        # The catalogue named somebody this Book does not credit, or
        # spells them a way this Library did not adopt. A bound rather
        # than a disagreement, so it is logged and not reported: there
        # is nothing for a Member to act on and nothing was overruled.
        logger.info(
            "Dropped an assertion for %r, which is not in this book's credit line",
            assertion.name,
            extra=logs.event("authority_assertion.dropped", scheme=assertion.scheme, reason="not_credited"),
        )
        return None
    return key


def _storable_key(name: str) -> str | None:
    """The key a name is filed under, or None if the column cannot hold it.

    **Dropped rather than raised**, the same call `classifications.bounded_headings`
    makes for a heading: a catalogue record is a third party value with no size
    cap anywhere in `metadata.py`, and nothing in one is worth failing a
    member's refresh for.

    A name that normalises to nothing has an empty key, which no spelling can
    ever match, so a row under it would be unreachable and undeletable.
    """
    if len(name) > AUTHOR_NAME_MAX:
        return None
    key = author_key(name)
    if not key or len(key) > AUTHOR_KEY_MAX:
        return None
    return key


def _note_check(row: AuthorIdentifier, checked_by: AuthoritySupplier) -> bool:
    """`record_check`'s rule, uncommitted: whether the row took the checker.

    The first checker stands and a file never checks what it supplied, so
    neither path rewrites what the row says happened.
    """
    if row.checked_by is not None or row.asserted_by == checked_by:
        return False
    row.checked_by = checked_by
    return True


def _storable_identifier(identifier: str) -> bool:
    """Whether `ck_author_identifiers_bounds` would accept this value."""
    return bool(identifier) and len(identifier) <= AUTHORITY_IDENTIFIER_MAX
