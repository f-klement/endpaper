"""The Python side of the shared visibility conformance suite.

The cases live in `conformance/cases/visibility.json`, and
`conformance/visibility.md` says what a case is. This file holds no visibility
expectation of its own: it builds each case's one book and three accounts, and
asks two implementations of the rule whether the viewer sees it.

| side | what it asks |
|---|---|
| the shelf | the `Shelf` constructor the viewer kind maps to, a station's on a joined session |
| the predicate | `visible_to` or `in_trash_for` over a bare query, for the viewer's account |

Each must give the case's answer, so a disagreement between them fails as well
as a wrong answer from both.

**Where a viewer sees only public rows, the predicate is asked for an id no
account holds**: the sentinel `Shelf.seen_by_the_public` refuses as a runtime
design. An id nobody holds makes the ownership arm match nothing, which leaves
exactly the public rows, so here it is an independent reading of the same rule
held to the Shelf's. The runner checks that no account holds the id first.

**What it cannot see**: which constructor a route uses. A route serving the
Lectern from `Shelf.seen_by` passes here, because the mapping below is this
runner's table and not the route's; `tests/routers/test_visit.py` holds the
route to its constructor.
"""

import json
import re
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, Final

import pytest
from jsonschema import Draft202012Validator
from sqlalchemy import func
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

import settings_store
from enums import CollectionAccess, SettingKey
from models import Book, Collection, User, in_trash_for, visible_to
from shelf import Shelf, join_station

# backend/tests/conformance/test_visibility.py -> the repository root.
_ROOT = Path(__file__).resolve().parents[3]
CASES_PATH = _ROOT / "conformance" / "cases" / "visibility.json"
SCHEMA_PATH = _ROOT / "conformance" / "schema" / "visibility.schema.json"
DOC_PATH = _ROOT / "conformance" / "visibility.md"

#: A floor, not a count: `test_isbn.py::MINIMUM_CASES` says why.
MINIMUM_CASES: Final = 25

#: The header of the guard dropping table in `conformance/visibility.md`, the
#: anchor `test_isbn.py::_GUARD_TABLE_HEADER` explains.
_GUARD_TABLE_HEADER: Final = "| guard dropped | cases that catch it |"

#: When a trashed book went to the trash. Naive UTC, as the column stores it.
_TRASHED: Final = datetime(2026, 1, 1)

#: The station a station case's session is joined for. `join_station` marks the
#: session with it and reads nothing else, so no station row is needed.
_STATION_ID: Final = 1

ShelfFor = Callable[[Session, int, str], Shelf]


def _members_shelf(db: Session, account: int, view: str) -> Shelf:
    return Shelf.seen_by(db, account) if view == "shelf" else Shelf.trashed_by(db, account)


def _stations_shelf(db: Session, account: int, view: str) -> Shelf:
    join_station(db, _STATION_ID)
    return _members_shelf(db, account, view)


def _public_shelf(db: Session, _account: int, _view: str) -> Shelf:
    return Shelf.seen_by_the_public(db)


#: Each viewer kind onto its way into the Shelf, and whether the predicate side
#: asks for the viewer's own account (True) or for an id nobody holds (False).
VIEWERS: Final[dict[str, tuple[ShelfFor, bool]]] = {
    "member": (_members_shelf, True),
    "station": (_stations_shelf, False),
    "public": (_public_shelf, False),
    "lectern": (_public_shelf, False),
}


def _load() -> dict[str, Any]:
    """The case file, validated. Raises rather than skipping, on every failure."""
    raw = CASES_PATH.read_bytes()
    if not raw.isascii():
        raise ValueError(f"{CASES_PATH} carries a non-ASCII byte; write it as a \\u escape")
    document: dict[str, Any] = json.loads(raw.decode("utf-8"))
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    errors = [error.message for error in Draft202012Validator(schema).iter_errors(document)]
    if errors:
        raise ValueError(f"{CASES_PATH} does not match its schema: {errors}")
    identifiers = [case["id"] for case in document["cases"]]
    duplicates = sorted({name for name in identifiers if identifiers.count(name) > 1})
    if duplicates:
        raise ValueError(f"duplicate case ids in {CASES_PATH}: {', '.join(duplicates)}")
    return document


CASES: Final[list[dict[str, Any]]] = _load()["cases"]


def _guard_table_ids() -> set[str]:
    """Every case id the guard dropping table in `visibility.md` names."""
    lines = DOC_PATH.read_text(encoding="utf-8").splitlines()
    body = lines[lines.index(_GUARD_TABLE_HEADER) + 2 :]
    rows = body[: next((at for at, line in enumerate(body) if not line.startswith("|")), len(body))]
    return {name for row in rows for name in re.findall(r"`([a-z0-9-]+)`", row)}


class TestTheCaseFileIsWorthRunning:
    def test_it_carries_enough_cases_to_be_a_specification(self):
        assert len(CASES) >= MINIMUM_CASES

    def test_every_viewer_kind_the_schema_names_is_wired(self):
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        assert sorted(schema["$defs"]["viewerKind"]["enum"]) == sorted(VIEWERS)

    def test_every_viewer_kind_has_a_book_it_sees_and_one_it_does_not(self):
        """A constructor answering every row, or none, passes a file holding one answer per viewer."""
        answers = {(case["viewer"]["kind"], case["expect"]) for case in CASES}
        assert answers == {(kind, expect) for kind in VIEWERS for expect in (True, False)}

    def test_both_modes_and_both_views_have_a_case(self):
        assert {case["mode"] for case in CASES} == {"household", "library"}
        assert {case["view"] for case in CASES} == {"shelf", "trash"}

    def test_every_case_the_guard_table_names_is_in_the_file(self):
        """Deleting a case that carries a reason fails here rather than passing."""
        named = _guard_table_ids()
        assert named, "the guard dropping table in visibility.md names no case"
        assert named - {case["id"] for case in CASES} == set()


def _arrange(db: Session, case: dict[str, Any]) -> tuple[dict[str, int], int]:
    """The case's three accounts, its mode and its one book, committed."""
    accounts = {
        name: User(username=name, password_hash="x", is_admin=name == "admin")
        for name in ("alice", "bob", "admin")
    }
    db.add_all(accounts.values())
    db.flush()
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true" if case["mode"] == "library" else "false")
    spec = case["book"]
    book = Book(
        title="Solaris",
        added_by_user_id=None if spec["added_by"] is None else accounts[spec["added_by"]].id,
        is_private=spec["private"],
        deleted_at=_TRASHED if spec["trashed"] else None,
    )
    if "collection" in spec:
        book.collection = Collection(
            name="Reference",
            access=CollectionAccess(spec["collection"]),
            created_by_user_id=accounts["admin"].id,
        )
    db.add(book)
    db.commit()
    return {name: user.id for name, user in accounts.items()}, book.id


def _predicate_answer(db: Session, viewer_id: int, view: str, book_id: int) -> bool:
    predicate: ColumnElement[bool] = visible_to(viewer_id) if view == "shelf" else in_trash_for(viewer_id)
    return db.query(Book.id).filter(predicate, Book.id == book_id).first() is not None


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_shared_visibility_case(db: Session, case: dict[str, Any]):
    accounts, book_id = _arrange(db, case)
    shelf_for, as_the_viewer = VIEWERS[case["viewer"]["kind"]]
    account = accounts.get(case["viewer"].get("account", ""), 0)
    nobody = (db.query(func.max(User.id)).scalar() or 0) + 1
    assert db.get(User, nobody) is None
    answers = {
        "shelf": shelf_for(db, account, case["view"]).where(Book.id == book_id).first() is not None,
        "predicate": _predicate_answer(db, account if as_the_viewer else nobody, case["view"], book_id),
    }
    assert answers == {"shelf": case["expect"], "predicate": case["expect"]}, (
        f"{case['id']}: {case['viewer']} asking for the {case['view']} in {case['mode']} mode, the "
        f"shared cases say {case['expect']}.\n{case['why']}"
    )
