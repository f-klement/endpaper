"""The ISBN moves to the instance, and the copy group token retires.

Revision ID: e5d608a3183d
Revises: b02c2708987e
Create Date: 2026-11-24

Adds `instances.isbn`, gives each instance the ISBN of its items, and drops
`books.isbn`, `books.copy_group` and `uq_books_isbn_single_copy`. Copies are
items of one instance now, so the token that joined them says nothing the
instance does not.

**No unique index takes the partial one's place.** An all private copy group
of several adders became one instance per adder at b02c2708987e (owner, Q209),
and those instances share the group's ISBN. The add door refuses an ISBN a
Book already holds, as it did; `docs/data-model.md`, *Copies*, says where.

**Which ISBN the instance takes**, by the rule b02c2708987e took the
description by (owner, Q189): its items ranked public before private, live
before trashed, then oldest id, and the first ISBN among the winner's
audience. An item whose own differing ISBN the instance does not carry keeps
it in a private note, held by its adder, or by the lowest id admin where it
has none (Q210). No live install has one: copies took their ISBN from the
book they copied, and nothing edits it.

**Rules frozen here, never imported from the application**, for the reason
b02c2708987e gives: `backup.py` restores an archive taken before this revision
through `move_isbn` below.

Downgrade puts the instance's ISBN back on every item and gives a token to
every instance of several items or whose ISBN another instance shares, so the
partial index it rebuilds holds what this revision allowed.
"""

import secrets
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Final

import sqlalchemy as sa
from alembic import op

revision: str = "e5d608a3183d"
down_revision: str | Sequence[str] | None = "b02c2708987e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: What a book row gives up at this revision, read by `backup.py` as the
#: columns an archive taken before it carries on its books.
MOVED: Final = ("isbn", "copy_group")

_PARTIAL_INDEX: Final = "uq_books_isbn_single_copy"
_NOTE_HEAD: Final = "When the copies of this book came to share one ISBN, this copy's differed, and read:"

_INSTANCES: Final = sa.table("instances", sa.column("id"), sa.column("isbn"))
_READ: Final = ("id", "instance_id", "isbn", "is_private", "deleted_at", "added_by_user_id")
_BOOKS: Final = sa.table("books", *(sa.column(name) for name in (*_READ, "copy_group")))
_NOTES: Final = sa.table(
    "notes", sa.column("book_id"), sa.column("user_id"), sa.column("content"), sa.column("is_private")
)

#: A row as `move_isbn` reads it: `id`, `instance_id`, `isbn`, `is_private`,
#: `deleted_at` and `added_by_user_id`. A key it lacks reads as null.
_Row = Mapping[Any, Any]


def _rank(row: _Row) -> tuple[bool, bool, int]:
    """Public before private, live before trashed, then oldest id."""
    return (bool(row.get("is_private")), row.get("deleted_at") is not None, row["id"])


def _isbn_of(items: list[_Row]) -> str | None:
    """The first ISBN among the winner's audience, in rank order."""
    ranked = sorted(items, key=_rank)
    private = bool(ranked[0].get("is_private"))
    return next(
        (isbn for row in ranked if bool(row.get("is_private")) == private and (isbn := row.get("isbn"))),
        None,
    )


def move_isbn(rows: Iterable[_Row], keeper: int | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The upgrade's whole rule, rows in and rows out, with no database.

    Returns each instance's `id` and `isbn`, and one private note per item
    whose own ISBN the instance does not carry, for its adder or `keeper`, the
    lowest id admin; None drops such a note.
    """
    instances: dict[Any, list[_Row]] = {}
    for row in rows:
        instances.setdefault(row["instance_id"], []).append(row)
    moved: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    for instance_id, items in instances.items():
        isbn = _isbn_of(items)
        moved.append({"id": instance_id, "isbn": isbn})
        for row in items:
            holder = row.get("added_by_user_id")
            holder = keeper if holder is None else holder
            own = row.get("isbn")
            if own and own != isbn and holder is not None:
                content = f"{_NOTE_HEAD}\nISBN: {own}"
                note = {"book_id": row["id"], "user_id": holder, "content": content, "is_private": True}
                notes.append(note)
    return moved, notes


def _backfill(bind: sa.engine.Connection) -> None:
    rows = bind.execute(sa.select(*(_BOOKS.c[name] for name in _READ)).order_by(_BOOKS.c.id)).mappings().all()
    keeper = bind.execute(sa.text("SELECT min(id) FROM users WHERE is_admin")).scalar()
    moved, notes = move_isbn(rows, keeper)
    if moved:
        bind.execute(sa.text("UPDATE instances SET isbn = :isbn WHERE id = :id"), moved)
    if notes:
        bind.execute(_NOTES.insert(), notes)


def upgrade() -> None:
    op.add_column("instances", sa.Column("isbn", sa.String(20), nullable=True))
    _backfill(op.get_bind())
    op.create_index("ix_instances_isbn", "instances", ["isbn"], unique=False)
    op.drop_index(_PARTIAL_INDEX, table_name="books")
    op.drop_index("ix_books_isbn", table_name="books")
    op.drop_index("ix_books_copy_group", table_name="books")
    # Rebuilt on SQLite, so the keyword is passed: reflection cannot see it,
    # and a rebuild without it reuses deleted Book ids.
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        for name in MOVED:
            batch.drop_column(name)


def _tokens(bind: sa.engine.Connection) -> list[dict[str, Any]]:
    """A token for each instance the partial index would otherwise refuse."""
    held = bind.execute(
        sa.text(
            "SELECT i.id, i.isbn, count(b.id) FROM instances i JOIN books b ON b.instance_id = i.id "
            "GROUP BY i.id, i.isbn"
        )
    ).all()
    holders: dict[Any, int] = {}
    for _id, isbn, _count in held:
        if isbn is not None:
            holders[isbn] = holders.get(isbn, 0) + 1
    return [
        {"instance": instance_id, "token": secrets.token_hex(8)}
        for instance_id, isbn, count in held
        if count > 1 or (isbn is not None and holders[isbn] > 1)
    ]


def downgrade() -> None:
    bind = op.get_bind()
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("isbn", sa.String(20), nullable=True))
        batch.add_column(sa.Column("copy_group", sa.String(32), nullable=True))
    op.execute(
        _BOOKS.update().values(
            isbn=sa.select(_INSTANCES.c.isbn).where(_INSTANCES.c.id == _BOOKS.c.instance_id).scalar_subquery()
        )
    )
    if tokens := _tokens(bind):
        bind.execute(sa.text("UPDATE books SET copy_group = :token WHERE instance_id = :instance"), tokens)
    op.create_index("ix_books_copy_group", "books", ["copy_group"])
    op.create_index("ix_books_isbn", "books", ["isbn"])
    op.create_index(
        _PARTIAL_INDEX,
        "books",
        ["isbn"],
        unique=True,
        # Both dialects: b1e7c94a2d05 says why.
        sqlite_where=sa.text("copy_group IS NULL"),
        postgresql_where=sa.text("copy_group IS NULL"),
    )
    op.drop_index("ix_instances_isbn", table_name="instances")
    with op.batch_alter_table("instances", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("isbn")
