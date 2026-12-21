"""Folding two Books into one: the child tables it must not forget.

The behaviour of each policy is guarded where that table's own tests live. What
is here is the rule those ten tests cannot state between them: that the set of
tables a merge carries is the set of children `books` has, checked against the
schema rather than against a list somebody remembered to extend.

Before it, an eleventh child table was cascade deleted on every merge with
nothing red, and what stood in for a guard was seven test docstrings in seven
files each independently warning about the same thing.
"""

import ast
import importlib.util
import json
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import Column, ForeignKey, Integer, MetaData, Table, select
from sqlalchemy.orm import Session

import accession
import covers
import folding
import models
import printing
from database import Base, engine
from enums import OwnershipStatus, PickupState, PrintRole
from models import (
    Book,
    Classification,
    DigitalReference,
    PrintJobItem,
    User,
    children_of_books,
    children_of_instances,
)
from routers.books import report_digital_reference
from schemas import MAX_CLASSIFICATIONS_PER_BOOK, MAX_DIGITAL_REFERENCES_PER_BOOK
from schemas.digital import DigitalReferenceIn
from tests.helpers import a_pickup, rendered_records

FOLDING = Path(__file__).resolve().parent.parent / "folding.py"


def _load_folding() -> None:
    """Execute `folding.py` as a module of its own, so its import time check runs.

    A fresh module object rather than `importlib.reload`, which would leave the
    real `folding` half initialised in this worker when the check raises, and
    every later test in the process reading a module with no `fold` in it.
    """
    spec = importlib.util.spec_from_file_location("folding_under_test", FOLDING)
    assert spec is not None
    assert spec.loader is not None
    spec.loader.exec_module(importlib.util.module_from_spec(spec))


#: Narrowing calls. A chain is bounded by what one of these is **handed**, never
#: by a token appearing somewhere in it.
_NARROWING = frozenset({"filter", "where"})
#
# **`filter_by` is deliberately absent and was in here once.** The bound is read
# off the values a narrowing call is handed, and `filter_by`'s column is the
# keyword's **name** rather than any value, so no `filter_by` spelling could
# ever discharge it: `filter_by(book_id=fold.keeper.id)` was reported while the
# set advertised that it would be honoured. Listing a spelling a rule cannot
# honour is how the next reader concludes the rule is broken rather than strict.
# It is still reported, and `EVASIONS` now says so.


def _read_roots(source: str) -> list[tuple[ast.Call, ast.expr]]:
    """The innermost call of every chain in this module that could reach a table.

    Three ways in, and none reads a library's method names.

    **Any call on the session.** The session is the only door to the database
    from this module, so every call through it is a root whatever it is called:
    `db.scalars(select(model))` and `db.execute(update(model))` as surely as
    `db.query(model)`. A statement built off the session and executed through
    it, `fold.db.execute(transfer.table.select())`, is rooted at the `execute`.

    **Any call to a method this module calls on the session**, `_SESSION_CALLS`,
    whatever the receiver. So a session reached under another name,
    `self.session.query(model)`, is a root with no fold to be bounded by and is
    reported.

    **Any call on a name this module imported from SQLAlchemy**, which catches
    the bare `select(model)` and `text(...)` spellings. Derived from the
    module's own imports rather than listed, so a builder imported tomorrow is a
    root the day it appears.

    What reaches the database through none of the three, a connection taken off
    the session, is a method name this module has never called, and
    `test_every_method_this_module_calls_is_classified` is what refuses one.
    The one it lets through is a session under another name read through a
    method filed as plain: `fold.session.get(Classification, row_id)` is no
    root, since `get` is also a dict's. It reads one row by a key already in
    hand, which is a read written on purpose rather than an index.

    Each answer is the root and the whole chain built on it: the root is what
    names the table, and the narrowing that bounds it is a later link.
    """
    tree = ast.parse(source)
    imported = {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "sqlalchemy"
        for alias in node.names
    }
    parents = {id(child): node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}

    def outermost(node: ast.expr) -> ast.expr:
        while True:
            parent = parents.get(id(node))
            built_on_it = (isinstance(parent, ast.Attribute) and parent.value is node) or (
                isinstance(parent, ast.Call) and parent.func is node
            )
            if not built_on_it:
                return node
            assert isinstance(parent, ast.expr)
            node = parent

    def candidate(node: ast.Call) -> bool:
        func = node.func
        if isinstance(func, ast.Name):
            return func.id in imported
        return isinstance(func, ast.Attribute) and (
            func.attr in _SESSION_CALLS or func.attr in imported or _on_the_session(node)
        )

    chains: dict[int, ast.expr] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and candidate(node):
            chain = outermost(node)
            chains[id(chain)] = chain
    return sorted(
        ((_root_of(chain), chain) for chain in chains.values()),
        key=lambda pair: pair[0].lineno,
    )


def _root_of(chain: ast.expr) -> ast.Call:
    """Descend a chain to the call that names the table."""
    node = chain
    while (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Call)
    ):
        node = node.func.value
    assert isinstance(node, ast.Call)
    return node


def _on_the_session(call: ast.Call) -> bool:
    """Whether this call is made on the request's `Session`.

    Read off the receiver's last segment, which is `db` at every call site in
    this backend. A session spelled anything else is still a root, through the
    method it calls, and has no fold to be bounded by, so it is reported until
    somebody writes down what it is: wrong in the safe direction.
    """
    return isinstance(call.func, ast.Attribute) and ast.unparse(call.func.value).rsplit(".", 1)[-1] == "db"


def _reads_nothing(root: ast.Call) -> bool:
    """Session calls that cannot name a table, and why each cannot.

    **No arguments at all**: `flush`, `commit` and `rollback` take none, and a
    call that names nothing can read nothing. Structural rather than a list of
    method names, so a fourth no argument session call is covered the day it
    appears.

    **`delete` or `expire` with one positional argument**: each takes a row
    already in hand, and `expire` only marks its attributes stale. They are
    roots because every call on the session is one, and `Query.delete()` shares
    the first name besides. Keyed on the method because `execute(stmt)` has the
    same shape and does read. `db.query(...).delete()` is not this: that chain
    is rooted at the `query`, which has to be bounded like any other.

    **`add` with one positional argument** takes a row built in hand and
    writes it: the note a merge keeps for a copy whose description lost.
    """
    if not _on_the_session(root):
        return False
    if not root.args and not root.keywords:
        return True
    assert isinstance(root.func, ast.Attribute)
    return root.func.attr in {"add", "delete", "expire"} and len(root.args) == 1 and not root.keywords


def _subjects(root: ast.Call) -> set[str]:
    """The names the root call hands to the database, which a bound must be on.

    `db.query(model)` is bounded by a clause on `model` and by nothing else. A
    clause on some other entity narrows another table and leaves this one whole,
    which is one of the evasions below.
    """
    return {
        node.id
        for argument in [*root.args, *(keyword.value for keyword in root.keywords)]
        for node in ast.walk(argument)
        if isinstance(node, ast.Name)
    }


def _links(chain: ast.expr) -> list[ast.Call]:
    """The calls of one chain, outermost inward.

    **Never a call inside an argument, and that makes the 2.0 path a ban rather
    than a bound.** `db.scalars(select(model).where(...))` builds its statement
    inside the session call's argument, so the `where` is not a link here and the
    read is reported whatever it carries. That is the intended behaviour and is
    stated here because the obvious repair is wrong: descending into the root's
    arguments would re-admit `scalars(select(model))`,
    `execute(update(model).values(...))`, `execute(text(...))` and
    `execute(transfer.table.select())`, which is four of this file's fixtures and
    the whole of the second defect both critic seats reported.

    A bounded 2.0 read is refused too, and
    `test_a_bounded_two_zero_read_is_refused_as_well` is what says so, so nobody
    meets a red on one and reads it as a gap.
    """
    found = []
    node = chain
    while isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        found.append(node)
        node = node.func.value
    return found


def _bounds_to_the_books(node: ast.expr, subjects: set[str], carry: str) -> bool:
    """Whether this predicate confines a read to Books somebody already resolved.

    Two forms and no others: `<subject>.book_id.in_(<carry>....)` and
    `<subject>.book_id == <carry>....`. **Stated as what is allowed rather than
    what is refused**, because the refusals are open: `notin_` is a one character
    typo away from the first and inverts it, `isnot(None)` matches every row, and
    a column named in an `order_by` narrows nothing at all. A third safe form
    added tomorrow fails here and is somebody's decision, which is the direction
    a guard may be wrong in.

    **Both halves are checked, the column and the value it is handed.** Checking
    the column alone made widening an existing bound free: measured on the
    committed source, `model.book_id.in_(range(1, 10 ** 9))` left every shape arm
    green and `READ_ROOTS` unmoved at 11 while every note, quote and progress row
    in the Library was repointed onto the keeper. The count restores "somebody
    must look at a new read"; this restores "somebody must look at a changed
    bound", which is what the `BOOK_OWNED_READERS` entries did by pinning the
    argument verbatim in a positional fragment.

    `carry` is the name the read's own session was reached through, so the value
    has to come off the Books this fold is holding rather than out of anywhere
    else. Derived from the statement rather than written down: a bound computed
    into a local is refused too, which is strict and is the safe direction.
    """
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "in_"
        and len(node.args) == 1
    ):
        return _is_the_book_column(node.func.value, subjects) and _off_the_carry(node.args[0], carry)
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], ast.Eq):
        return _is_the_book_column(node.left, subjects) and _off_the_carry(node.comparators[0], carry)
    return False


def _is_the_book_column(node: ast.expr, subjects: set[str]) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "book_id"
        and isinstance(node.value, ast.Name)
        and node.value.id in subjects
    )


def _off_the_carry(node: ast.expr, carry: str) -> bool:
    """Whether this value is read off the Books the fold is holding.

    An attribute chain and nothing else: `fold.loser_ids` and `fold.keeper.id`
    are the four live bounds, a literal range is not, and neither is a name some
    line above assigned.
    """
    if not isinstance(node, ast.Attribute):
        return False
    while isinstance(node, ast.Attribute):
        node = node.value
    return isinstance(node, ast.Name) and node.id == carry


def _carry_of(root: ast.Call) -> str | None:
    """The name this read reached its `Session` through, or None off the session.

    `fold.db.query(...)` is held by `fold`, which is where a legitimate bound
    comes from. A read that never touches the session has no fold to be bounded
    by and is refused: that is `transfer.table.select()`.
    """
    if not _on_the_session(root):
        return None
    assert isinstance(root.func, ast.Attribute)
    node: ast.expr = root.func.value
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else None


def _unbounded_reads(source: str) -> list[int]:
    """Reads here that are not confined to the Books being folded.

    **This module's reads are invisible to the fourth pass in
    `tests/test_shelf.py`**, which finds a read of a Book owned table by the
    entity's name appearing in a statement. Every read here is built on the
    model its transfer was constructed with, so no read names the entity; the
    pass sees the `TRANSFERS` declaration alone, and classifies it there.

    **What it sees is the argument a narrowing call is handed, never a token in
    the chain.** The first version of this rule asked whether `"book_id"`
    appeared anywhere in the chain's source, and eight spellings satisfied it
    while reading every row of a child table for every Book in the Library: the
    filter dropped with an `order_by(model.book_id)` left beside it, `notin_`,
    `isnot(None)`, a clause on another entity's `book_id`, and `order_by` handed
    the column name as a string. Each is a fixture below.

    **What this does not do is make anybody look.** The three
    `BOOK_OWNED_READERS` entries it replaced were enforced by a count and a
    positional fragment, so a fourth read appearing at all, in any spelling,
    failed until a person wrote a sentence about it. A shape rule refuses a
    shape and asks nobody anything, so `READ_ROOTS` below carries the count.
    """
    offences = []
    for root, chain in _read_roots(source):
        if _reads_nothing(root):
            continue
        subjects = _subjects(root)
        carry = _carry_of(root)
        if carry is None or not any(
            _bounds_to_the_books(argument, subjects, carry)
            for link in _links(chain)
            if isinstance(link.func, ast.Attribute) and link.func.attr in _NARROWING
            for argument in [*link.args, *(k.value for k in link.keywords)]
        ):
            offences.append(root.lineno)
    return sorted(set(offences))


#: How many calls in `folding.py` could reach a table, bounded or not.
#:
#: **The half of the old arrangement a shape rule does not replace.** The three
#: `BOOK_OWNED_READERS` entries this module's reads used to carry were enforced
#: by a count and a positional fragment: a fourth read appearing at all, in any
#: spelling, failed that pass until a person described it. `_unbounded_reads`
#: refuses a shape and asks nobody to look, so the looking is this number's job.
#:
#: Fourteen: four queries, one `Session.delete` of a row in hand, the
#: `Session.expire` of each Book after its lock, five `flush`es, and the three
#: `Session.add`s of a merge's notes, on a copy whose description lost, on the
#: keeper for a private loser's ISBN, and on either for the headings,
#: identifiers and links its instance did not carry; each writes a row and
#: reads none. One query is `_carry_highlights`, bounded to the losers'
#: ids. The fourth flush is `_Describing`'s, which deletes the keeper's own rows
#: where its instance lost before the winner's are inserted. The fifth is the
#: relink's, which writes the one copy it moved.
READ_ROOTS = 14

#: Every method name `folding.py` calls, by what the call reaches.
#:
#: **This module's own vocabulary, pinned.** `_read_roots` finds a read by the
#: session it goes through, so a door to the database that bypasses it is a
#: method name this module has not called before: `connection`, `execute` on a
#: connection, `select` on a `Table`. A name new here fails
#: `test_every_method_this_module_calls_is_classified` until a person says
#: which group it is in, which is the question a new door needs asked.
#:
#: Called on the session or on a query built on it. Each is a root wherever it
#: is called, so this set is also part of what `_read_roots` reads.
_SESSION_CALLS = frozenset({"all", "delete", "expire", "filter", "flush", "order_by", "query"})
#: Builds a clause and reaches nothing on its own.
_CLAUSE_CALLS = frozenset({"in_"})
#: Another module's merge rule, guarded where that module's reads are.
#: `carry_months` reads, writes and deletes `circulation_months` rows by the
#: keeper's and the losers' ids and touches no other row. `standings_of` and
#: `items_follow` read and move the items of the folded Books' instances, past
#: every viewer on purpose; `tests/test_shelf.py` holds each to one caller.
#: `carry_merge` is `digital_copies.py`'s: it reads the one `digital_copy` of
#: the keeper and of each loser, Books in hand, and repoints at most one row.
#: `store_lapses`, `live_pickups_on` and `Loans.open_on` are `lending.py`'s,
#: each bounded to the ids handed in, which `_carry_pickups` gives as the
#: keeper's and the losers'. `repoint_holds` is `lending.py`'s too: it reads,
#: deletes and repoints `holds` rows on the keeper's and the losers' instance
#: ids, which `_repoint_holds` hands in, and touches no other row. `repoint_lists`
#: is `patrons.py`'s and does the same to `patron_list_entries`, from `_repoint_listed`.
#: `joining_widens` and `instances_still_held` are `shelf.py`'s, asked by the
#: relink of the copy and the title in hand, each a boolean or ids out.
_DELEGATED_CALLS = frozenset(
    {
        "carry_merge",
        "carry_months",
        "instances_still_held",
        "items_follow",
        "joining_widens",
        "live_pickups_on",
        "open_on",
        "repoint_holds",
        "repoint_lists",
        "resolve_merge",
        "standings_of",
        "store_lapses",
    }
)
#: Plain Python on values already in hand, reaching no table. `touched` sets a
#: flag on the survivor, which is in hand. `held`, `rows_of` and `lines` read
#: one instance's collection off a Book in hand, the keeper or a Book this
#: merge holds, so the only rows they can load are that instance's; `absorb`,
#: `admits`, `key` and `line` are `_Capped`'s and `_Describing`'s own callables
#: over a row already loaded. `is_restricted` reads the one collection a losing
#: Book in hand is filed on, and never a Book. `event` is `logs.event`, which builds a dict.
_PLAIN_CALLS = frozenset(
    {
        "absorb",
        "add",
        "admits",
        "append",
        "carry",
        "clear",
        "event",
        "get",
        "getLogger",
        "held",
        "info",
        "is_restricted",
        "items",
        "join",
        "key",
        "line",
        "lines",
        "now",
        "replace",
        "rows_of",
        "setdefault",
        "touched",
        "values",
    }
)


def _extra_child() -> Table:
    """A child of `books` that no policy names. Built here, never mapped."""
    metadata = MetaData()
    Table("books", metadata, Column("id", Integer, primary_key=True))
    return Table(
        "shelf_marks",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("book_id", Integer, ForeignKey("books.id")),
    )


class TestEveryChildOfBooksHasAPolicy:
    def test_the_declared_set_is_exactly_the_children_of_books(self):
        """The live pairing, which is what the import time refusal enforces."""
        declared = {transfer.table for transfer in folding.TRANSFERS}
        assert declared == children_of_books(Base.metadata)

    def test_a_child_with_no_policy_is_reported(self):
        """The arm that matters: a table added to the schema and to nothing
        else loses every row it holds on the first merge."""
        extra = _extra_child()
        undeclared = folding._undeclared(
            folding.TRANSFERS,
            {transfer.table for transfer in folding.TRANSFERS} | {extra},
        )
        assert undeclared == {extra}

    def test_a_policy_left_behind_by_a_removed_table_is_reported(self):
        """The other arm, which a containment check would pass. A transfer for a
        table that is gone is a claim about a merge nobody can read."""
        remaining = {transfer.table for transfer in folding.TRANSFERS}
        dropped = folding.TRANSFERS[0].table
        undeclared = folding._undeclared(folding.TRANSFERS, remaining - {dropped})
        assert undeclared == {dropped}

    def test_nothing_is_reported_when_the_two_agree(self):
        """The baseline. Without it every arm above scores a pass it did not
        earn, because a check that reports everything reports these too."""
        assert (
            folding._undeclared(folding.TRANSFERS, {transfer.table for transfer in folding.TRANSFERS})
            == set()
        )


class TestEveryChildOfInstancesHasAPolicy:
    def test_the_declared_set_is_exactly_the_children_of_instances(self):
        """The live pairing the second import time refusal enforces: the
        headings, suggested headings, identifiers and links describe the
        edition, so a merge says what becomes of them on the losing instance."""
        declared = {transfer.table for transfer in folding.INSTANCE_TRANSFERS}
        assert declared == children_of_instances(Base.metadata)


class TestTheModuleRefusesToImport:
    def test_it_imports_against_the_real_schema(self):
        """The baseline arm. A module that raised whatever it was handed would
        pass the test below and say nothing."""
        _load_folding()

    def test_it_refuses_when_a_child_has_no_policy(self, monkeypatch):
        """At import, not at the first merge.

        The failure being replaced is the silent destruction of Members' rows. A
        check at the first merge fires in production, on somebody's library,
        after the deploy; this one stops the test run of whoever added the
        table.
        """
        extra = _extra_child()
        monkeypatch.setattr(
            models,
            "children_of_books",
            lambda metadata: children_of_books(metadata) | {extra},
        )
        with pytest.raises(RuntimeError, match="shelf_marks"):
            _load_folding()

    def test_it_names_the_table_and_says_what_the_cascade_does(self, monkeypatch):
        """A refusal that does not say what to do is one somebody comments out."""
        extra = _extra_child()
        monkeypatch.setattr(
            models,
            "children_of_books",
            lambda metadata: children_of_books(metadata) | {extra},
        )
        with pytest.raises(RuntimeError, match="TRANSFERS and the children of `books` disagree") as raised:
            _load_folding()
        message = str(raised.value)
        assert "shelf_marks" in message
        assert "cascade deleted" in message
        assert "TRANSFERS" in message


#: The dropped heading's number, an LCC one because `Q` is no hex digit: a
#: digits only Dewey number such as `990` turns up inside the record's random
#: hex request id often enough to fail this test by chance. The ceiling counts
#: headings of every scheme, so an LCC one overflows it as a Dewey one would.
DROPPED_NUMBER = "QA990"


class TestTheCeilingDropIsLogged:
    def test_the_overflow_names_the_table_it_came_from_and_never_the_value(self, client, admin, db):
        """The drop is a loss, so it is logged; one site serves three tables, so it
        names the table. The value stays out: for an online link it is the URL."""
        keeper = client.post(
            "/api/books",
            json={
                "title": "Docker",
                "classifications": [
                    {"scheme": "ddc", "number": f"{index}00"}
                    for index in range(1, MAX_CLASSIFICATIONS_PER_BOOK + 1)
                ],
            },
            headers=admin["headers"],
        ).json()
        loser = client.post(
            "/api/books",
            json={"title": "Docker", "classifications": [{"scheme": "lcc", "number": DROPPED_NUMBER}]},
            headers=admin["headers"],
        ).json()

        with rendered_records() as records:
            client.post(
                "/api/books/merge",
                json={"book_ids": [keeper["id"], loser["id"]], "keep_id": keeper["id"]},
                headers=admin["headers"],
            )

        (dropped,) = [record for record in records if record["event"] == "merge_row.dropped"]
        assert (dropped["table"], dropped["book_id"]) == ("classifications", keeper["id"])
        assert DROPPED_NUMBER not in json.dumps(dropped)


#: Reads that must be reported. Every one of them repoints or exposes every row
#: of a child table, for every Book in the Library.
#:
#: **Chosen by the two critic seats rather than by this rule's author**, which
#: is why they are here: the negative fixture this file shipped with planted
#: `model.id.in_(ids)`, a chain containing no `book_id` at all, so the mutation
#: picked the case the rule already covered and came back clean.
EVASIONS = {
    "the filter dropped, an order_by left beside it": (
        "rows = fold.db.query(model).order_by(model.book_id).all()\n"
    ),
    "the same, inside a wholesale move": (
        "for row in fold.db.query(model).order_by(model.book_id).all():\n    row.book_id = fold.keeper.id\n"
    ),
    "the same, on the loans": ("moved = fold.db.query(Loan).order_by(Loan.book_id).all()\n"),
    "a negated membership test": (
        "rows = fold.db.query(model).filter(model.book_id.notin_(fold.loser_ids)).all()\n"
    ),
    "a null test": ("rows = fold.db.query(model).filter(model.book_id.isnot(None)).all()\n"),
    "the book column of a different table": (
        "rows = fold.db.query(Note).filter(Quote.book_id.in_(ids)).all()\n"
    ),
    "the column handed to order_by as a string": ("rows = fold.db.query(model).order_by('book_id').all()\n"),
    "a filter on the row id": ("rows = fold.db.query(model).filter(model.id.in_(ids)).all()\n"),
    "the 2.0 scalars spelling": (
        "from sqlalchemy import select\n\nrows = fold.db.scalars(select(model)).all()\n"
    ),
    "the 2.0 execute spelling": (
        "from sqlalchemy import update\n\nfold.db.execute(update(model).values(book_id=fold.keeper.id))\n"
    ),
    "raw SQL through the session": (
        "from sqlalchemy import text\n\nfold.db.execute(text('UPDATE notes SET book_id = 1'))\n"
    ),
    "a Table read straight off the registry": ("rows = fold.db.execute(transfer.table.select()).all()\n"),
    "the bound widened to every Book there is": (
        "rows = fold.db.query(model).filter(model.book_id.in_(range(1, 10 ** 9))).all()\n"
    ),
    "the bound taken from a local instead of the fold": (
        "rows = fold.db.query(model).filter(model.book_id.in_(ids)).all()\n"
    ),
    "filter_by, whose column is a keyword's name and not a value": (
        "rows = fold.db.query(model).filter_by(book_id=fold.keeper.id).all()\n"
    ),
}

#: Reads that must **not** be reported, so the rule cannot be satisfied by
#: reporting everything. The first two are the shapes `folding.py` ships.
NOT_OFFENCES = {
    "a wholesale move": (
        "for row in fold.db.query(model).filter(model.book_id.in_(fold.loser_ids)).all():\n"
        "    row.book_id = fold.keeper.id\n"
    ),
    "a deduplicated move": (
        "rows = (fold.db.query(model)\n"
        "        .filter(model.book_id.in_(fold.loser_ids))\n"
        "        .order_by(model.id).all())\n"
    ),
    "the keeper's own loans": (
        "on_keeper = fold.db.query(Loan).filter(Loan.book_id == fold.keeper.id).all()\n"
    ),
    "deleting a row already in hand": "fold.db.delete(row)\n",
    "a flush": "db.flush()\n",
}


class TestEveryReadIsBoundedToTheBooksBeingFolded:
    def test_no_read_here_looks_past_the_Books_in_hand(self):
        """A merge may read a child table because the ids came off Books the
        route resolved through the Shelf. Nothing here may read one otherwise.
        """
        assert _unbounded_reads(FOLDING.read_text()) == []

    @pytest.mark.parametrize("spelling", sorted(EVASIONS), ids=sorted(EVASIONS))
    def test_every_evasion_is_reported(self, spelling):
        assert _unbounded_reads(EVASIONS[spelling]) != []

    @pytest.mark.parametrize("spelling", sorted(NOT_OFFENCES), ids=sorted(NOT_OFFENCES))
    def test_a_bounded_read_is_not_reported(self, spelling):
        assert _unbounded_reads(NOT_OFFENCES[spelling]) == []

    def test_a_query_delete_is_not_the_session_delete(self):
        """The exemption is keyed on the session, not on the word. A `delete`
        terminating a chain is that chain's read and is bounded like any other.
        """
        assert _unbounded_reads("fold.db.query(model).delete()\n") == [1]

    def test_a_bounded_two_zero_read_is_refused_as_well(self):
        """The 2.0 path is a **ban**, not a bound, and this is what says so.

        A statement built inside the session call's argument is refused whatever
        it carries, because `_links` does not descend into an argument. Somebody
        meeting a red on a correctly bounded 2.0 read has the widening as the
        obvious repair, and the widening re-admits four of the fixtures above.
        """
        source = (
            "from sqlalchemy import select\n\n"
            "rows = fold.db.scalars("
            "select(model).where(model.book_id.in_(fold.loser_ids))).all()\n"
        )

        assert _unbounded_reads(source) != []

    def test_a_session_call_with_an_argument_is_not_a_flush(self):
        """The other edge of the same exemption: what makes a `flush` safe is
        that it names nothing, so anything handed an argument is a read."""
        assert _unbounded_reads("rows = fold.db.execute(statement)\n") == [1]

    def test_the_number_of_reads_here_is_the_pinned_one(self):
        """The half a shape rule cannot do: make somebody look.

        A read added in any spelling moves this number, and the person who
        added it has to say which arm it belongs in. That is what the three
        `BOOK_OWNED_READERS` entries this replaced did with a count and a
        positional fragment.
        """
        roots = _read_roots(FOLDING.read_text())
        assert len(roots) == READ_ROOTS, (
            "a call that could reach a table was added to or removed from "
            "folding.py. Confirm it is bounded to the Books being folded, then "
            f"move this number: {[ast.unparse(root) for root, _ in roots]}"
        )

    def test_every_method_this_module_calls_is_classified(self):
        """The door `_read_roots` cannot see, refused by name.

        A read through a connection taken off the session is rooted at the
        connection, which names nothing and so reads nothing by the session
        rule. What it cannot avoid is calling a method this module has not
        called before.
        """
        called = {
            node.func.attr
            for node in ast.walk(ast.parse(FOLDING.read_text()))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        }
        groups = (_SESSION_CALLS, _CLAUSE_CALLS, _DELEGATED_CALLS, _PLAIN_CALLS)
        classified: set[str] = set().union(*groups)
        assert sum(len(group) for group in groups) == len(classified), "a name is in two groups"
        assert called == classified, (
            "folding.py started or stopped calling these methods. Say what each "
            "reaches in the groups beside READ_ROOTS, and if it reaches the "
            "database without the session, bound it to the Books being folded: "
            f"{sorted(called ^ classified)}"
        )

    def test_a_session_under_another_name_is_reported(self):
        """What the method set held for this rule before it was this module's
        own: `query` on a receiver that is not `db` is a root with no fold."""
        assert _unbounded_reads("rows = self.session.query(model).filter(model.book_id == 1).all()\n") == [1]


class TestAMergeHoldsTheKeepersCeilings:
    """A merge counts the keeper's capped rows and then carries the losers' in,
    so a writer adding to the keeper between the two lands it past the ceiling.
    The report's race runs on both engines; the races of the writers that count
    before they write are in `test_database_ceilings_on_a_real_server.py`. The
    class is in the pipeline's Postgres selection."""

    @staticmethod
    def _merge_racing(keeper_id: int, loser_id: int, write: Callable[[Session], object]) -> object:
        """Fold in one session and, before it commits, run `write` in another.

        The merge waits up to two seconds for the write to finish. Held back by
        the keeper's lock, the write cannot, so it runs after the commit and
        counts what the merge carried; not held back, it commits first and the
        merge carries past it.
        """
        folded = threading.Event()
        written = threading.Event()

        def merge() -> None:
            with Session(bind=engine, autoflush=False) as db:
                keeper, loser = db.get(Book, keeper_id), db.get(Book, loser_id)
                assert keeper is not None
                assert loser is not None
                folding.fold(db, keeper, [loser])
                folded.set()
                written.wait(timeout=2)
                db.commit()

        def other() -> object:
            assert folded.wait(timeout=10)
            try:
                with Session(bind=engine, autoflush=False) as db:
                    return write(db)
            finally:
                written.set()

        with ThreadPoolExecutor(2) as pool:
            merging, writing = pool.submit(merge), pool.submit(other)
            merging.result()
            return writing.result()

    def test_a_reference_reported_onto_the_keeper_mid_merge_stays_within_the_ceiling(
        self, admin, make_book, db
    ):
        """The keeper is one short and the loser carries one more. Without the
        merge's lock the report counts 16 beside the merge's uncommitted move,
        commits, and the merge's commit makes it 17."""
        keeper, loser = make_book(admin["headers"]), make_book(admin["headers"])
        for index in range(MAX_DIGITAL_REFERENCES_PER_BOOK - 1):
            db.add(DigitalReference(book_id=keeper["id"], root_label=f"/r{index}", relative_path="x"))
        db.add(DigitalReference(book_id=loser["id"], root_label="/loser", relative_path="x"))
        db.commit()

        def report(session: Session) -> int:
            book, user = session.get(Book, keeper["id"]), session.get(User, admin["user"]["id"])
            assert book is not None
            assert user is not None
            try:
                report_digital_reference(
                    DigitalReferenceIn(root_label="/late", relative_path="x"), book, session, user
                )
            except HTTPException as refused:
                return refused.status_code
            return 200

        answer = self._merge_racing(keeper["id"], loser["id"], report)

        held = db.query(DigitalReference).filter(DigitalReference.book_id == keeper["id"]).count()
        assert (answer, held) == (409, MAX_DIGITAL_REFERENCES_PER_BOOK)


class TestAMergeCountsTheKeeperAsItStands:
    def test_a_reference_committed_after_the_keeper_was_loaded_is_counted(self, admin, make_book, db):
        """The keeper's references were loaded before the merge took its lock,
        and another session committed one more in between. Counted from the
        loaded list the keeper holds 15, takes the loser's, and lands at 17."""
        keeper, loser = make_book(admin["headers"]), make_book(admin["headers"])
        for index in range(MAX_DIGITAL_REFERENCES_PER_BOOK - 1):
            db.add(DigitalReference(book_id=keeper["id"], root_label=f"/r{index}", relative_path="x"))
        db.add(DigitalReference(book_id=loser["id"], root_label="/loser", relative_path="x"))
        db.commit()

        with Session(bind=engine, autoflush=False) as merging:
            kept, lost = merging.get(Book, keeper["id"]), merging.get(Book, loser["id"])
            assert kept is not None
            assert lost is not None
            assert len(kept.digital_references) == MAX_DIGITAL_REFERENCES_PER_BOOK - 1
            db.add(DigitalReference(book_id=keeper["id"], root_label="/late", relative_path="x"))
            db.commit()
            folding.fold(merging, kept, [lost])
            merging.commit()

        held = db.query(DigitalReference).filter(DigitalReference.book_id == keeper["id"]).count()
        assert held == MAX_DIGITAL_REFERENCES_PER_BOOK


class TestAMovedCopyReadsTheKeepersDescription:
    def test_a_held_copy_of_the_loser_reads_the_keepers_title_before_the_commit(
        self, client, admin, make_book, db
    ):
        """The repoint's UPDATE sets `instance_id` on a held copy and not its
        `instance`, which the flush deletes: unexpired, the copy reads, and a
        write through it lands on, the losing description."""
        keeper = db.get(Book, make_book(admin["headers"], title="Dune")["id"])
        loser = db.get(Book, make_book(admin["headers"], title="Dune: Deluxe")["id"])
        res = client.post(f"/api/books/{loser.id}/copies", json={}, headers=admin["headers"])
        copy = db.get(Book, res.json()["id"])
        assert copy.title == "Dune: Deluxe"

        folding.fold(db, keeper, [loser])
        db.expire(loser)
        db.delete(loser)
        db.flush()

        assert db.get(Book, copy.id).title == "Dune"


class TestAFoldCarriesTheCoverAsPartOfTheDescription:
    """The cover is a column of the instance, not a child, so no transfer
    carries it: the collapse does, and the URL it hands the keeper still names
    the losing instance's file. `routers/books._carry_the_cover` reads that
    with `covers.held_by` to write the bytes under the keeper's instance."""

    def test_a_keeper_without_a_cover_takes_the_losers_naming_its_file(self, admin, make_book, db):
        keeper = db.get(Book, make_book(admin["headers"], title="Dune")["id"])
        loser = db.get(Book, make_book(admin["headers"], title="Dune")["id"])
        loser.cover_url = f"/covers/{loser.instance_id}.jpg"
        db.commit()
        losing = loser.instance_id

        folding.fold(db, keeper, [loser])

        assert keeper.instance_id != losing
        assert covers.held_by(keeper.cover_url) == losing


class TestAMergeFillsTheAccessionNumberAndNeverOverwritesIt:
    """`book_columns.COPY_IDENTITY`: the label on the object the rows were."""

    @staticmethod
    def _labelled(db, make_book, admin, *, numbered: list[bool]) -> list[Book]:
        books = [db.get(Book, make_book(admin["headers"], title="Dune")["id"]) for _ in numbered]
        for book, has_one in zip(books, numbered, strict=True):
            book.accession = accession.mint(book.id) if has_one else None
        db.commit()
        return books

    def test_a_survivor_without_one_takes_the_losers(self, admin, make_book, db):
        """Released in its own flush first: both UPDATEs in one statement would
        set the survivor's before clearing the loser's and trip the index."""
        keeper, loser = self._labelled(db, make_book, admin, numbered=[False, True])
        code = loser.accession

        folding.fold(db, keeper, [loser])
        db.delete(loser)
        db.commit()

        assert keeper.accession == code

    def test_a_survivor_with_one_keeps_it(self, admin, make_book, db):
        keeper, loser = self._labelled(db, make_book, admin, numbered=[True, True])
        own = keeper.accession

        folding.fold(db, keeper, [loser])

        assert keeper.accession == own

    def test_the_first_numbered_loser_is_the_one_taken(self, admin, make_book, db):
        keeper, unnumbered, numbered = self._labelled(db, make_book, admin, numbered=[False, False, True])
        code = numbered.accession

        folding.fold(db, keeper, [unnumbered, numbered])

        assert keeper.accession == code

    @pytest.mark.parametrize(
        ("standing", "becomes"),
        [
            (OwnershipStatus.UNKNOWN, OwnershipStatus.OWNED),
            (OwnershipStatus.NOT_OWNED, OwnershipStatus.OWNED),
            (OwnershipStatus.OWNED, OwnershipStatus.OWNED),
            (OwnershipStatus.WITHDRAWN, OwnershipStatus.WITHDRAWN),
        ],
    )
    def test_a_survivor_taking_an_owned_copys_number_is_owned(self, admin, make_book, db, standing, becomes):
        """Owner, Q59: one of the rows was held, and its number may be pencilled
        inside the cover. A withdrawn survivor was taken out of stock on purpose."""
        keeper, loser = self._labelled(db, make_book, admin, numbered=[False, True])
        keeper.ownership = standing
        loser.ownership = OwnershipStatus.OWNED
        db.commit()
        code = loser.accession

        folding.fold(db, keeper, [loser])
        db.delete(loser)
        db.commit()

        assert (keeper.accession, keeper.ownership) == (code, becomes)

    def test_a_number_from_a_copy_not_held_leaves_the_survivors_standing(self, admin, make_book, db):
        keeper, loser = self._labelled(db, make_book, admin, numbered=[False, True])
        keeper.ownership = OwnershipStatus.UNKNOWN
        loser.ownership = OwnershipStatus.WITHDRAWN
        db.commit()

        folding.fold(db, keeper, [loser])

        assert keeper.ownership == OwnershipStatus.UNKNOWN


class TestAMergeKeepsADroppedNumberAsTheExistingNumber:
    """Review finding 2 of ticket 830: one object added twice carries two
    numbers, and the one pencilled into the dropped copy must still find it."""

    @staticmethod
    def _pair(db, make_book, admin) -> tuple[Book, Book]:
        books = [db.get(Book, make_book(admin["headers"], title="Dune")["id"]) for _ in range(2)]
        for book in books:
            book.accession = accession.mint(book.id)
        db.commit()
        return books[0], books[1]

    def test_a_survivor_keeping_its_label_takes_the_losers_as_its_existing_number(self, admin, make_book, db):
        keeper, loser = self._pair(db, make_book, admin)
        own, dropped = keeper.accession, loser.accession

        folding.fold(db, keeper, [loser])
        db.delete(loser)
        db.commit()

        assert (keeper.accession, keeper.existing_number) == (own, dropped)

    def test_a_survivor_with_an_existing_number_keeps_it(self, admin, make_book, db):
        keeper, loser = self._pair(db, make_book, admin)
        keeper.existing_number = "K-12"
        db.commit()

        folding.fold(db, keeper, [loser])

        assert keeper.existing_number == "K-12"

    def test_a_losers_label_comes_before_its_existing_number(self, admin, make_book, db):
        """Owner, Q59: the dropped copy's number, pencilled in since Q43, is what the slot records."""
        keeper, loser = self._pair(db, make_book, admin)
        loser.existing_number = "K-12"
        dropped = loser.accession
        db.commit()

        folding.fold(db, keeper, [loser])
        db.delete(loser)
        db.commit()

        assert keeper.existing_number == dropped

    def test_a_losers_existing_number_is_kept_where_no_label_is_dropped(self, admin, make_book, db):
        """Released in its own flush first, as a label is: the index is unique."""
        keeper, loser = self._pair(db, make_book, admin)
        loser.accession = None
        loser.existing_number = "K-12"
        db.commit()

        folding.fold(db, keeper, [loser])
        db.delete(loser)
        db.commit()

        assert keeper.existing_number == "K-12"

    def test_a_label_the_survivor_takes_is_not_also_its_existing_number(self, admin, make_book, db):
        keeper, loser = self._pair(db, make_book, admin)
        keeper.accession = None
        db.commit()

        folding.fold(db, keeper, [loser])

        assert keeper.existing_number is None


class TestAMergeCarriesTheLabelStamps:
    """`book_columns.LABELS_PRINTED`: the item stamp travels with the accession
    number, and the spine stamp fills but never overwrites."""

    EARLY, LATE = datetime(2026, 1, 1), datetime(2026, 6, 1)

    _copies = staticmethod(TestAMergeFillsTheAccessionNumberAndNeverOverwritesIt._labelled)

    @staticmethod
    def _fold(db, keeper: Book, losers: list[Book]) -> None:
        """Committed first: `fold` expires every Book after its hold, so a stamp
        set and not committed is gone before it reads one."""
        db.commit()
        folding.fold(db, keeper, losers)

    def test_a_survivor_taking_a_losers_number_takes_its_item_stamp(self, admin, make_book, db):
        keeper, unnumbered, numbered = self._copies(db, make_book, admin, numbered=[False, False, True])
        unnumbered.item_label_printed_at = self.EARLY
        numbered.item_label_printed_at = self.LATE

        self._fold(db, keeper, [unnumbered, numbered])

        assert keeper.item_label_printed_at == self.LATE

    def test_a_survivor_keeping_its_own_number_keeps_its_own_null_item_stamp(self, admin, make_book, db):
        """A loser's stamp vouches for a label carrying the loser's code, which dies."""
        keeper, loser = self._copies(db, make_book, admin, numbered=[True, True])
        loser.item_label_printed_at = self.LATE

        self._fold(db, keeper, [loser])

        assert keeper.item_label_printed_at is None

    def test_a_survivor_without_a_spine_stamp_takes_the_latest_losers(self, admin, make_book, db):
        keeper, first, second = self._copies(db, make_book, admin, numbered=[False, False, False])
        first.spine_label_printed_at = self.LATE
        second.spine_label_printed_at = self.EARLY

        self._fold(db, keeper, [first, second])

        assert keeper.spine_label_printed_at == self.LATE

    def test_a_survivors_own_spine_stamp_is_never_overwritten(self, admin, make_book, db):
        keeper, loser = self._copies(db, make_book, admin, numbered=[False, False])
        keeper.spine_label_printed_at = self.EARLY
        loser.spine_label_printed_at = self.LATE

        self._fold(db, keeper, [loser])
        db.commit()

        assert db.scalar(select(Book.spine_label_printed_at).where(Book.id == keeper.id)) == self.EARLY

    def test_a_survivor_given_a_losers_heading_loses_its_spine_stamp(self, admin, make_book, db):
        """Its instance reads a class number it did not print (owner, Q48)."""
        keeper, loser = self._copies(db, make_book, admin, numbered=[False, False])
        keeper.spine_label_printed_at = self.EARLY
        loser.instance.classifications.append(Classification(scheme="ddc", number="004"))

        self._fold(db, keeper, [loser])
        db.commit()

        assert db.scalar(select(Book.spine_label_printed_at).where(Book.id == keeper.id)) is None

    def test_a_copy_following_the_loser_loses_its_spine_stamp(self, admin, make_book, db):
        """`shelf.items_follow` moves it in a bulk UPDATE onto the survivor's
        instance, whose class numbers it never printed."""
        keeper, loser = self._copies(db, make_book, admin, numbered=[False, False])
        follower = Book(instance=loser.instance, spine_label_printed_at=self.EARLY)
        db.add(follower)

        self._fold(db, keeper, [loser])
        db.commit()

        assert db.scalar(select(Book.spine_label_printed_at).where(Book.id == follower.id)) is None

    def test_a_spine_stamp_carried_from_a_loser_clears_under_the_headings_it_carries(
        self, admin, make_book, db
    ):
        """The carried stamp is pending until the fold's flush, so the heading
        transfers after it clear it: printed under the loser's headings, it
        vouches for nothing on a survivor reading others (`models._forget_the_spines`)."""
        keeper, loser = self._copies(db, make_book, admin, numbered=[False, False])
        keeper.instance.classifications.append(Classification(scheme="ddc", number="004"))
        loser.instance.classifications.append(Classification(scheme="ddc", number="510"))
        loser.spine_label_printed_at = self.LATE

        self._fold(db, keeper, [loser])
        db.commit()

        assert db.scalar(select(Book.spine_label_printed_at).where(Book.id == keeper.id)) is None

    def test_a_survivor_filled_with_a_losers_call_number_loses_its_spine_stamp(self, admin, make_book, db):
        """Its spine now prints that number in place of its title's (ticket 870)."""
        keeper, loser = self._copies(db, make_book, admin, numbered=[False, False])
        keeper.spine_label_printed_at = self.EARLY
        loser.call_number = "REF 823.92"

        self._fold(db, keeper, [loser])
        db.commit()

        assert db.execute(
            select(Book.call_number, Book.spine_label_printed_at).where(Book.id == keeper.id)
        ).one() == ("REF 823.92", None)


class TestAMergeKeepsTheLatestSighting:
    """`book_columns.SIGHTED`: the merged rows are one object, so the latest
    stocktake sighting of any of them is the survivor's (ticket 866)."""

    EARLY, LATE = datetime(2026, 1, 1), datetime(2026, 6, 1)

    _copies = staticmethod(TestAMergeFillsTheAccessionNumberAndNeverOverwritesIt._labelled)
    _fold = staticmethod(TestAMergeCarriesTheLabelStamps._fold)

    def test_a_loser_seen_later_than_the_survivor_gives_its_sighting(self, admin, make_book, db):
        keeper, loser = self._copies(db, make_book, admin, numbered=[True, True])
        keeper.last_seen_at = self.EARLY
        loser.last_seen_at = self.LATE

        self._fold(db, keeper, [loser])

        assert keeper.last_seen_at == self.LATE

    def test_a_survivor_seen_later_than_every_loser_keeps_its_own(self, admin, make_book, db):
        keeper, never, earlier = self._copies(db, make_book, admin, numbered=[True, True, True])
        keeper.last_seen_at = self.LATE
        earlier.last_seen_at = self.EARLY

        self._fold(db, keeper, [never, earlier])

        assert keeper.last_seen_at == self.LATE


class TestAMergeCarriesTheTypedCatalogueWithItsOrigin:
    """`record_typed_catalogue` is the origin's detail, so it travels in
    `DESCRIBED_BY_THE_INSTANCE` beside it: a private keeper takes a public
    loser's pair whole, never its origin beside its own key."""

    @pytest.mark.parametrize(
        ("kept", "taken"),
        [(("dnb", None), ("typed_catalogue", "key")), (("typed_catalogue", "key"), ("dnb", None))],
        ids=["a typed loser", "a typed keeper"],
    )
    def test_the_keeper_takes_the_winners_pair(self, admin, make_book, db, typed_catalogue, kept, taken):
        def filed(pair: tuple[str, str | None], *, private: bool) -> Book:
            origin, key = pair
            body = make_book(
                admin["headers"],
                title="Dune",
                is_private=private,
                record_origin=origin,
                record_typed_catalogue=typed_catalogue if key else None,
            )
            return db.get(Book, body["id"])

        keeper, loser = filed(kept, private=True), filed(taken, private=False)

        folding.fold(db, keeper, [loser])

        origin, key = taken
        expected = (origin, typed_catalogue if key else None)
        assert (keeper.record_origin, keeper.record_typed_catalogue) == expected


class TestAMergeCarriesTheLosersLoanCounts:
    """`circulation_months` has no foreign key, so the loans transfer carries it."""

    @staticmethod
    def _counted(db, book: Book, month: int, issued: int) -> None:
        db.add(
            models.CirculationMonth(
                book_id=book.id, year=2025, month=month, issued=issued, renewed=1, returned_late=0
            )
        )

    @staticmethod
    def _months(db) -> dict[tuple[int, int], tuple[str | None, int, int]]:
        return {
            (row.book_id, row.month): (row.title, row.issued, row.renewed)
            for row in db.query(models.CirculationMonth)
        }

    def _merged(self, db, make_book, admin, *, private_keeper: bool) -> tuple[Book, int]:
        keeper = db.get(Book, make_book(admin["headers"], title="Dune", is_private=private_keeper)["id"])
        loser = db.get(Book, make_book(admin["headers"], title="Dune (copy)")["id"])
        self._counted(db, keeper, 3, 2)
        self._counted(db, loser, 3, 1)
        self._counted(db, loser, 4, 5)
        db.commit()
        loser_id = loser.id
        folding.fold(db, keeper, [loser])
        db.delete(loser)
        db.commit()
        return keeper, loser_id

    def test_a_public_keeper_takes_the_losers_months_summed_into_its_own(self, admin, make_book, db):
        keeper, _ = self._merged(db, make_book, admin, private_keeper=False)
        assert self._months(db) == {(keeper.id, 3): (None, 3, 2), (keeper.id, 4): (None, 5, 1)}

    def test_a_private_keeper_takes_none_and_the_loser_keeps_its_title(self, admin, make_book, db):
        keeper, loser_id = self._merged(db, make_book, admin, private_keeper=True)
        assert self._months(db) == {
            (keeper.id, 3): (None, 2, 1),
            (loser_id, 3): ("Dune (copy)", 1, 1),
            (loser_id, 4): ("Dune (copy)", 5, 1),
        }


class TestAMergeCarriesAPickupOrRefusesTwo:
    """`pickups` moves whole, and one copy is never left claimed by two
    borrowers, two pickups or a pickup and an open loan: neither claim may be
    dropped for the other."""

    @staticmethod
    def _pair(db, make_book, admin) -> tuple[Book, Book]:
        keeper = db.get(Book, make_book(admin["headers"], title="Dune")["id"])
        loser = db.get(Book, make_book(admin["headers"], title="Dune (copy)")["id"])
        return keeper, loser

    def test_one_live_pickup_moves_to_the_keeper(self, admin, make_book, db):
        keeper, loser = self._pair(db, make_book, admin)
        held = a_pickup(db, loser.id, PickupState.READY)
        folding.fold(db, keeper, [loser])
        db.delete(loser)
        db.commit()
        db.refresh(held)
        assert (held.book_id, held.state) == (keeper.id, PickupState.READY)

    def test_two_live_pickups_refuse_the_merge(self, admin, make_book, db):
        keeper, loser = self._pair(db, make_book, admin)
        a_pickup(db, keeper.id)
        a_pickup(db, loser.id, PickupState.FETCHING)
        with pytest.raises(folding.HeldTwice):
            folding.fold(db, keeper, [loser])

    @pytest.mark.parametrize("lent_keeper", [True, False], ids=["keeper lent", "loser lent"])
    def test_an_open_loan_beside_a_live_pickup_refuses_the_merge(self, admin, make_book, db, lent_keeper):
        keeper, loser = self._pair(db, make_book, admin)
        lent, held = (keeper, loser) if lent_keeper else (loser, keeper)
        db.add(models.Loan(book_id=lent.id, loaned_to_name="Ann", loaned_by_user_id=admin["user"]["id"]))
        db.commit()
        a_pickup(db, held.id)
        with pytest.raises(folding.HeldTwice):
            folding.fold(db, keeper, [loser])

    def test_a_returned_loan_beside_a_live_pickup_lets_it_carry(self, admin, make_book, db):
        keeper, loser = self._pair(db, make_book, admin)
        lender = admin["user"]["id"]
        db.add(
            models.Loan(
                book_id=keeper.id,
                loaned_to_name="Ann",
                loaned_by_user_id=lender,
                loaned_at=datetime(2026, 1, 1),
                returned_at=datetime(2026, 1, 2),
            )
        )
        db.commit()
        held = a_pickup(db, loser.id)
        folding.fold(db, keeper, [loser])
        db.delete(loser)
        db.commit()
        db.refresh(held)
        assert held.book_id == keeper.id

    def test_a_pickup_lapsed_by_its_date_does_not_refuse_and_is_stored(self, admin, make_book, db):
        keeper, loser = self._pair(db, make_book, admin)
        lapsed = a_pickup(db, keeper.id, PickupState.READY, expires_at=datetime(2026, 1, 1))
        a_pickup(db, loser.id)
        folding.fold(db, keeper, [loser])
        db.delete(loser)
        db.commit()
        db.refresh(lapsed)
        assert lapsed.state == PickupState.LAPSED
        assert db.query(models.Pickup).filter_by(book_id=keeper.id).count() == 2


class TestAMergeLeavesOneLabelPerJob:
    def test_a_job_naming_the_keeper_and_the_copy_merged_into_it_prints_one_label(self, admin, make_book, db):
        keeper = db.get(Book, make_book(admin["headers"], title="Dune")["id"])
        loser = db.get(Book, make_book(admin["headers"], title="Dune (copy)")["id"])
        both = [keeper.id, loser.id]
        job_id = printing.enqueue(db, PrintRole.SPINE_LABEL, datetime(2026, 12, 1), book_ids=both).id
        db.commit()
        folding.fold(db, keeper, [loser])
        db.delete(loser)
        db.commit()
        named = db.scalars(select(PrintJobItem.book_id).where(PrintJobItem.job_id == job_id)).all()
        assert named == [keeper.id]


class TestAMergeKeepsAReportOfAProblem:
    def test_a_report_on_the_loser_names_the_keeper_after_the_merge(self, admin, make_book, db):
        keeper = db.get(Book, make_book(admin["headers"], title="Dune")["id"])
        loser = db.get(Book, make_book(admin["headers"], title="Dune (copy)")["id"])
        patron = models.Patron(card_number="C1", surname="Lee")
        db.add(patron)
        db.commit()
        report = models.RecordReport(
            book_id=loser.id, patron_id=patron.id, body="Wrong year.", reported_at=datetime(2026, 12, 1)
        )
        db.add(report)
        db.commit()
        report_id = report.id
        folding.fold(db, keeper, [loser])
        db.delete(loser)
        db.commit()
        db.expire_all()
        carried = db.scalars(select(models.RecordReport.book_id).where(models.RecordReport.id == report_id))
        assert carried.all() == [keeper.id]


class TestAMergeCarriesTheQueue:
    """`holds` sits on the instance: whoever waited for either title waits for
    the survivor, and one patron waiting on both keeps the earlier place
    (`folding._repoint_holds`, ticket 843)."""

    @staticmethod
    def _patron(db, card: str) -> int:
        patron = models.Patron(card_number=card, surname="Lee")
        db.add(patron)
        db.commit()
        return patron.id

    @staticmethod
    def _wait(db, book: Book, patron_id: int, placed_at: datetime) -> models.Hold:
        hold = models.Hold(
            instance_id=book.instance_id, patron_id=patron_id, source="desk", placed_at=placed_at
        )
        db.add(hold)
        db.commit()
        return hold

    def _merged(self, db, make_book, admin, waits) -> tuple[Book, list[tuple[int, int, int]]]:
        """Merge after `waits(keeper, loser)` placed holds; the keeper and every hold left."""
        keeper = db.get(Book, make_book(admin["headers"], title="Dune")["id"])
        loser = db.get(Book, make_book(admin["headers"], title="Dune (copy)")["id"])
        waits(keeper, loser)
        folding.fold(db, keeper, [loser])
        db.delete(loser)
        db.commit()
        rows = db.query(models.Hold).order_by(models.Hold.id)
        return keeper, [(row.id, row.instance_id, row.patron_id) for row in rows]

    def test_the_losers_holds_move_to_the_keepers_title_and_survive_the_sweep(self, admin, make_book, db):
        made: list[models.Hold] = []
        patron = self._patron(db, "C1")
        keeper, rows = self._merged(
            db,
            make_book,
            admin,
            lambda _, loser: made.append(self._wait(db, loser, patron, datetime(2026, 1, 1))),
        )
        assert rows == [(made[0].id, keeper.instance_id, patron)]

    def test_one_patron_waiting_on_both_keeps_the_earlier_place(self, admin, make_book, db):
        made: list[models.Hold] = []
        patron = self._patron(db, "C1")

        def waits(keeper: Book, loser: Book) -> None:
            made.append(self._wait(db, keeper, patron, datetime(2026, 1, 2)))
            made.append(self._wait(db, loser, patron, datetime(2026, 1, 1)))

        keeper, rows = self._merged(db, make_book, admin, waits)
        assert rows == [(made[1].id, keeper.instance_id, patron)]


class TestAMergeCarriesThePrivateLists:
    """`patron_list_entries` sits on the instance: a patron who kept either
    title keeps the survivor, once (`folding._repoint_listed`, ticket 886)."""

    def test_each_patron_keeps_the_survivor_once_by_their_earlier_entry(self, admin, make_book, db):
        early, late = datetime(2026, 1, 1), datetime(2026, 1, 2)
        keeper = db.get(Book, make_book(admin["headers"], title="Dune")["id"])
        loser = db.get(Book, make_book(admin["headers"], title="Dune (copy)")["id"])
        anna = models.Patron(card_number="C1", surname="Kern")
        ben = models.Patron(card_number="C2", surname="Ode")
        db.add_all([anna, ben])
        db.commit()
        kept = [
            models.PatronListEntry(patron_id=who.id, instance_id=book.instance_id, added_at=on)
            for who, book, on in ((anna, loser, early), (ben, keeper, late), (ben, loser, early))
        ]
        db.add_all(kept)
        db.commit()
        ids = [entry.id for entry in kept]

        folding.fold(db, keeper, [loser])
        db.delete(loser)
        db.commit()

        rows = db.query(models.PatronListEntry).order_by(models.PatronListEntry.id)
        assert [(row.id, row.instance_id) for row in rows] == [
            (ids[0], keeper.instance_id),
            (ids[2], keeper.instance_id),
        ]

    def test_a_fold_among_one_adders_private_copies_leaves_the_entry_on_the_title_that_stays(
        self, admin, member, make_book, db
    ):
        """Only the keeper's adder's copies follow (`adder_only`), so another
        member's copy keeps the losing title, and the entry stays on it."""
        keeper = db.get(Book, make_book(admin["headers"], title="Dune", is_private=True)["id"])
        loser = db.get(Book, make_book(admin["headers"], title="Dune (copy)", is_private=True)["id"])
        theirs = db.get(Book, make_book(member["headers"], title="Dune (theirs)", is_private=True)["id"])
        theirs.instance_id = loser.instance_id
        patron = models.Patron(card_number="C1", surname="Kern")
        db.add(patron)
        db.commit()
        entry = models.PatronListEntry(
            patron_id=patron.id, instance_id=loser.instance_id, added_at=datetime(2026, 1, 1)
        )
        db.add(entry)
        db.commit()
        losing_title = loser.instance_id

        folding.fold(db, keeper, [loser])
        db.delete(loser)
        db.commit()

        assert db.scalars(select(models.PatronListEntry.instance_id)).all() == [losing_title]


class TestASweptInstanceTakesItsHolds:
    def test_deleting_the_last_copy_of_a_title_deletes_its_queue(self, admin, make_book, db):
        patron = models.Patron(card_number="C1", surname="Lee")
        book = db.get(Book, make_book(admin["headers"], title="Gone")["id"])
        db.add(patron)
        db.commit()
        db.add(models.Hold(instance_id=book.instance_id, patron_id=patron.id, source="desk"))
        db.commit()
        db.delete(book)
        db.commit()
        assert db.query(models.Hold).count() == 0
