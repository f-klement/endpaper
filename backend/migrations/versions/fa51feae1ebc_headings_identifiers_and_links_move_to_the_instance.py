"""The headings, suggested headings, identifiers and links move to the instance.

Revision ID: fa51feae1ebc
Revises: e5d608a3183d
Create Date: 2026-11-25

`classifications`, `pending_headings`, `book_identifiers` and `online_links`
trade `book_id` for `instance_id`, each with a named foreign key that cascades
and its unique index rekeyed from the Book to the instance. Row ids are kept.

**Which rows the instance keeps**, by the rule b02c2708987e took the
description by (owner, Q189), applied to a set rather than a value: the items
of an instance ranked public before private, live before trashed, then oldest
id, and the winner's audience is the items of the winner's privacy. Every row
of an item in that audience is kept, the first in rank and then row id winning
a repeat of the unique key; a union of one audience's rows discloses nothing
that audience had not seen. **A repeat is dropped whole**, so a caption, a kind,
a link's label or relation it carried that the winning row lacks is lost with
no note: the audience had seen it, so no note is owed for privacy, and the
merge's `_absorb_heading` does not run here. A row of an item outside it, a private copy of a
public book, is dropped from the instance, and where the instance does not
carry its key it is written into one private note on its item, held by the
item's adder or the lowest id admin (Q210), dropped only with no admin.

**No ceiling is applied here.** The caps on headings and links bind writers;
dropping a catalogue's heading that nothing would regenerate is a loss with no
note.

**Rules frozen here, never imported from the application**, for the reason
b02c2708987e gives: `backup.py` restores an archive taken before this revision
through `move_children` below.

Downgrade puts each instance's rows onto every item of it, the lowest id item
keeping the row's id, and rebuilds the per Book keys.
"""

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Final

import sqlalchemy as sa
from alembic import op

revision: str = "fa51feae1ebc"
down_revision: str | Sequence[str] | None = "e5d608a3183d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Each table that moves, with the columns of its unique key beside the parent,
#: in the order a note lists them. `backup.py` reads it as the tables whose rows
#: an archive taken before this revision carries with `book_id`.
KEYS: Final[Mapping[str, tuple[str, ...]]] = {
    "classifications": ("scheme", "number"),
    "pending_headings": ("scheme", "number"),
    "book_identifiers": ("scheme", "value"),
    "online_links": ("url",),
}

#: Each table's unique index before this revision and at it.
_INDEXES: Final[Mapping[str, tuple[str, str]]] = {
    "classifications": ("uq_classifications_book_scheme_number", "uq_classifications_instance_scheme_number"),
    "pending_headings": (
        "uq_pending_headings_book_scheme_number",
        "uq_pending_headings_instance_scheme_number",
    ),
    "book_identifiers": (
        "uq_book_identifiers_book_scheme_value",
        "uq_book_identifiers_instance_scheme_value",
    ),
    "online_links": ("uq_online_links_book_url", "uq_online_links_instance_url"),
}

_LABELS: Final[Mapping[str, str]] = {
    "classifications": "Heading",
    "pending_headings": "Suggested heading",
    "book_identifiers": "Identifier",
    "online_links": "Link",
}
_NOTE_HEAD: Final = (
    "When the copies of this book came to share their headings, identifiers and links, this copy's own"
    " were not shared, and read:"
)

_BOOKS: Final = sa.table(
    "books",
    *(sa.column(name) for name in ("id", "instance_id", "is_private", "deleted_at", "added_by_user_id")),
)
_NOTES: Final = sa.table(
    "notes", sa.column("book_id"), sa.column("user_id"), sa.column("content"), sa.column("is_private")
)

#: A row as `move_children` reads it. A book row carries `id`, `instance_id`,
#: `is_private`, `deleted_at` and `added_by_user_id`; a child row `id`,
#: `book_id` and its table's `KEYS`. A key it lacks reads as null.
_Row = Mapping[Any, Any]


def _rank(row: _Row) -> tuple[bool, bool, int]:
    """Public before private, live before trashed, then oldest id."""
    return (bool(row.get("is_private")), row.get("deleted_at") is not None, row["id"])


def _ranked(books: Iterable[_Row]) -> tuple[dict[Any, int], set[Any]]:
    """Each item's place among its instance's items, and the items of the winner's audience."""
    instances: dict[Any, list[_Row]] = {}
    for row in books:
        instances.setdefault(row["instance_id"], []).append(row)
    place: dict[Any, int] = {}
    audience: set[Any] = set()
    for items in instances.values():
        ranked = sorted(items, key=_rank)
        private = bool(ranked[0].get("is_private"))
        place.update((row["id"], position) for position, row in enumerate(ranked))
        audience.update(row["id"] for row in ranked if bool(row.get("is_private")) == private)
    return place, audience


def _move_table(
    rows: Sequence[_Row], key: tuple[str, ...], items: Mapping[Any, _Row], audience: set[Any]
) -> tuple[list[dict[str, Any]], list[_Row]]:
    """The rows the instance keeps, rekeyed, and the rows outside the audience it does not carry.

    `rows` arrive in rank and then row id order, so the first of a repeated
    key is the one kept. A row outside the audience is read only once every
    row inside it is, since a later row of the audience can carry its key.
    """

    def held(row: _Row) -> tuple[Any, ...]:
        return (items[row["book_id"]]["instance_id"], *(row.get(name) for name in key))

    carried: set[tuple[Any, ...]] = set()
    kept: list[dict[str, Any]] = []
    for row in rows:
        if row["book_id"] in audience and held(row) not in carried:
            carried.add(held(row))
            rekeyed = {name: value for name, value in row.items() if name != "book_id"}
            kept.append({**rekeyed, "instance_id": items[row["book_id"]]["instance_id"]})
    left = [row for row in rows if row["book_id"] not in audience and held(row) not in carried]
    return kept, left


def _notes(
    left: Mapping[str, list[_Row]], items: Mapping[Any, _Row], keeper: int | None
) -> list[dict[str, Any]]:
    """One private note per item whose rows the instance does not carry, for its adder or `keeper`."""
    lines: dict[Any, list[str]] = {}
    for table, rows in left.items():
        for row in rows:
            value = " ".join(str(row.get(name)) for name in KEYS[table])
            lines.setdefault(row["book_id"], []).append(f"{_LABELS[table]}: {value}")
    notes: list[dict[str, Any]] = []
    for book_id in sorted(lines):
        holder = items[book_id].get("added_by_user_id")
        holder = keeper if holder is None else holder
        if holder is not None:
            content = "\n".join([_NOTE_HEAD, *lines[book_id]])
            notes.append({"book_id": book_id, "user_id": holder, "content": content, "is_private": True})
    return notes


def move_children(
    books: Iterable[_Row], children: Mapping[str, Iterable[_Row]], keeper: int | None
) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """The upgrade's whole rule, rows in and rows out, with no database.

    `children` maps each table of `KEYS` to its rows, each naming a Book of
    `books`. Returns each table's kept rows with `instance_id` in place of
    `book_id`, everything else as it came, and one private note per item
    whose rows the instance does not carry, for its adder or `keeper`, the
    lowest id admin; None drops such a note.
    """
    books = list(books)
    items = {row["id"]: row for row in books}
    place, audience = _ranked(books)
    moved: dict[str, list[dict[str, Any]]] = {}
    left: dict[str, list[_Row]] = {}
    for table, key in KEYS.items():
        rows = sorted(children.get(table) or (), key=lambda row: (place[row["book_id"]], row["id"]))
        moved[table], left[table] = _move_table(rows, key, items, audience)
    return moved, _notes(left, items, keeper)


def _child(table: str, *names: str) -> sa.TableClause:
    """`table` with its id, both parents and `names`."""
    return sa.table(table, *(sa.column(name) for name in ("id", "book_id", "instance_id", *names)))


def _backfill(bind: sa.engine.Connection) -> None:
    books = bind.execute(sa.select(*_BOOKS.c).order_by(_BOOKS.c.id)).mappings().all()
    children = {}
    for table, key in KEYS.items():
        child = _child(table, *key)
        read = sa.select(child.c.id, child.c.book_id, *(child.c[name] for name in key))
        children[table] = bind.execute(read).mappings().all()
    keeper = bind.execute(sa.text("SELECT min(id) FROM users WHERE is_admin")).scalar()
    moved, notes = move_children(books, children, keeper)
    for table, kept in moved.items():
        child = _child(table)
        if kept:
            rekey = (
                child.update().where(child.c.id == sa.bindparam("row")).values(instance_id=sa.bindparam("to"))
            )
            bind.execute(rekey, [{"row": row["id"], "to": row["instance_id"]} for row in kept])
        bind.execute(child.delete().where(child.c.instance_id.is_(None)))
    if notes:
        bind.execute(_NOTES.insert(), notes)


def upgrade() -> None:
    for table in KEYS:
        op.add_column(table, sa.Column("instance_id", sa.Integer(), nullable=True))
    _backfill(op.get_bind())
    for table, key in KEYS.items():
        before, after = _INDEXES[table]
        op.drop_index(before, table_name=table)
        with op.batch_alter_table(table) as batch:
            batch.drop_column("book_id")
            batch.alter_column("instance_id", existing_type=sa.Integer(), nullable=False)
            batch.create_foreign_key(
                f"fk_{table}_instance_id", "instances", ["instance_id"], ["id"], ondelete="CASCADE"
            )
        op.create_index(after, table, ["instance_id", *key], unique=True)


def _copy_onto_every_item(bind: sa.engine.Connection, table: str) -> None:
    """Each row onto the lowest id item of its instance, and a copy onto each other item."""
    copied = [
        name
        for column in sa.inspect(bind).get_columns(table)
        if (name := column["name"]) not in ("id", "book_id", "instance_id")
    ]
    child = _child(table, *copied)
    items = sa.table("books", sa.column("id"), sa.column("instance_id"))
    first = sa.select(sa.func.min(items.c.id)).where(items.c.instance_id == child.c.instance_id)
    bind.execute(child.update().values(book_id=first.scalar_subquery()))
    others = (
        sa.select(items.c.id, child.c.instance_id, *(child.c[name] for name in copied))
        .select_from(child.join(items, items.c.instance_id == child.c.instance_id))
        .where(items.c.id != child.c.book_id)
    )
    bind.execute(child.insert().from_select(["book_id", "instance_id", *copied], others))
    # An instance no item holds: the sweep leaves none, and its rows have no Book to go to.
    bind.execute(child.delete().where(child.c.book_id.is_(None)))


def downgrade() -> None:
    bind = op.get_bind()
    for table, key in KEYS.items():
        before, after = _INDEXES[table]
        op.add_column(table, sa.Column("book_id", sa.Integer(), nullable=True))
        op.drop_index(after, table_name=table)
        _copy_onto_every_item(bind, table)
        # Dropping the column takes its named foreign key with it on both
        # engines. The one put back takes the name Postgres gave the unnamed
        # key the revision before had, since batch mode refuses an unnamed one.
        with op.batch_alter_table(table) as batch:
            batch.drop_column("instance_id")
            batch.alter_column("book_id", existing_type=sa.Integer(), nullable=False)
            batch.create_foreign_key(
                f"{table}_book_id_fkey", "books", ["book_id"], ["id"], ondelete="CASCADE"
            )
        op.create_index(before, table, ["book_id", *key], unique=True)
