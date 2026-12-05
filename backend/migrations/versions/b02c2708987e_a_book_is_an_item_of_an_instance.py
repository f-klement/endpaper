"""A Book is an item, and its description moves to the instance it is a copy of.

Revision ID: b02c2708987e
Revises: dd1182f3cbee
Create Date: 2026-11-23

Creates `instances` with the title, the eleven work details and the two
provenance columns, gives every `books` row an `instance_id`, and drops those
fourteen columns from `books`. `docs/data-model.md`, *Instances and items*,
holds the model and the owner's rulings this backfill follows.

**Which rows become one instance.** A copy group (`copy_group`; a row without
one is its own group) with a public row is one instance. A group whose rows are
all private splits into one instance per adder, a null adder its own, since
those rows never shared an audience.

**Which values the instance takes.** The winner is ordered public before
private, then live before trashed, then oldest id. A gap is filled only from a
row of the winner's audience, live before trashed, then oldest id: so a private
row's text never reaches an instance a public row also describes.

**Nothing is lost.** Every value of the title or a work detail that the
instance does not carry is written into one private note on its own item, held
by the item's adder, or by the lowest id admin where the item has none (owner,
2026-11-23). Only an install with no admin drops such a value. The provenance
pair is the winner's, and is not noted: it describes a record, not a value a
member typed.

**Ids.** An instance takes the lowest id of its items, and the instance counter
starts above every Book id held now, so no later instance takes an id a Book
held at this revision. Both engines: the `sqlite_sequence` row, and `setval`.
**The upgrade reads the highest id held, not the Books counter**, so a purged
Book's higher id can still be issued to an instance. A restore raises the
counter past the Books counter. The cover move, which is what the rule is for,
has to hold it again.

**Rules frozen here, never imported from the application**: a revision must
keep installing what it installed, whatever the application's code becomes.
The other direction holds the rule in one home: `backup.py` restores an archive
taken before this revision through `collapse` below (owner, Q189: the same rule
restores an old backup), so both read the rule as it stood here. Its imports
stay the standard library, `sqlalchemy` and `alembic`, which `test_schema`
holds, since anything else could change the rule under both.

Downgrade copies each instance back onto every item and drops the table. The
notes written by the upgrade stay notes.
"""

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Final

import sqlalchemy as sa
from alembic import op

revision: str = "b02c2708987e"
down_revision: str | Sequence[str] | None = "dd1182f3cbee"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The moved columns as they stood on `books`, in their order there.
_COLUMNS: Final[tuple[tuple[str, Any, bool], ...]] = (
    ("title", sa.String(500), False),
    ("subtitle", sa.String(500), True),
    ("author", sa.String(500), True),
    ("publisher", sa.String(255), True),
    ("year", sa.Integer(), True),
    ("description", sa.Text(), True),
    ("page_count", sa.Integer(), True),
    ("language", sa.String(10), True),
    ("categories", sa.Text(), True),
    ("google_books_id", sa.String(50), True),
    ("series_name", sa.String(255), True),
    ("series_index", sa.Float(), True),
    ("record_origin", sa.String(20), True),
    ("record_modified_here", sa.Boolean(), True),
)
#: What `collapse` places on an instance besides its `id`, read by `backup.py`
#: as the columns a book row taken before this revision gives up.
MOVED: Final = tuple(name for name, _type, _null in _COLUMNS)
#: What a member typed or a catalogue gave: gap filled, and a losing one kept as
#: a note. The provenance pair after them is the winner's: it describes that
#: row's record.
_TYPED: Final = MOVED[:12]
_INDEXED: Final = ("title", "series_name")

_LABELS: Final[dict[str, str]] = {
    "title": "Title",
    "subtitle": "Subtitle",
    "author": "Author",
    "publisher": "Publisher",
    "year": "Year",
    "description": "Description",
    "page_count": "Pages",
    "language": "Language",
    "categories": "Categories",
    "google_books_id": "Google Books id",
    "series_name": "Series",
    "series_index": "Number in series",
}
_NOTE_HEAD: Final = (
    "When the copies of this book came to share one description, this copy's own differed, and read:"
)

_INSTANCES: Final = sa.table("instances", sa.column("id"), *(sa.column(name) for name in MOVED))
_BOOKS: Final = sa.table(
    "books",
    *(sa.column(name) for name in ("id", "copy_group", "is_private", "deleted_at", "added_by_user_id")),
    sa.column("instance_id"),
    *(sa.column(name) for name in MOVED),
)
_NOTES: Final = sa.table(
    "notes", sa.column("book_id"), sa.column("user_id"), sa.column("content"), sa.column("is_private")
)


def _create_instances() -> None:
    op.create_table(
        "instances",
        sa.Column("id", sa.Integer(), nullable=False),
        *(sa.Column(name, kind, nullable=nullable) for name, kind, nullable in _COLUMNS),
        sa.PrimaryKeyConstraint("id"),
        # `models.Instance` has why an id is never reissued.
        sqlite_autoincrement=True,
    )
    for name in _INDEXED:
        op.create_index(f"ix_instances_{name}", "instances", [name], unique=False)


#: A row as `collapse` reads it: `id`, `copy_group`, `is_private`, `deleted_at`,
#: `added_by_user_id` and the moved columns. A key it lacks reads as null, since
#: an archive older than a moved column carries no such key.
_Row = Mapping[Any, Any]

#: What `collapse` gives: the instances, each item's instance, and the notes.
Collapsed = tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]


def _group_key(row: _Row) -> tuple[Any, ...]:
    """The copy group a row is in: itself where it has none."""
    group = row.get("copy_group")
    return ("group", group) if group is not None else ("row", row["id"])


def _rank(row: _Row) -> tuple[bool, bool, int]:
    """Public before private, live before trashed, then oldest id."""
    return (bool(row.get("is_private")), row.get("deleted_at") is not None, row["id"])


def _instances_of(group: list[_Row]) -> list[list[_Row]]:
    """A group with a public row is one instance; an all private one splits per adder."""
    if any(not row.get("is_private") for row in group):
        return [group]
    adders: dict[Any, list[_Row]] = {}
    for row in group:
        adders.setdefault(row.get("added_by_user_id"), []).append(row)
    return list(adders.values())


def _description(rows: list[_Row]) -> dict[str, Any]:
    """The winner's values, each gap filled from its own audience in rank order."""
    ranked = sorted(rows, key=_rank)
    winner = ranked[0]
    audience = [row for row in ranked if bool(row.get("is_private")) == bool(winner.get("is_private"))]
    values = {name: winner.get(name) for name in MOVED}
    for name in _TYPED:
        values[name] = next((v for row in audience if (v := row.get(name)) is not None), None)
    return values


def _note(row: _Row, values: dict[str, Any]) -> str | None:
    """The values of this row the instance does not carry, as one note's text."""
    lines = [
        f"{_LABELS[name]}: {row.get(name)}"
        for name in _TYPED
        if row.get(name) is not None and row.get(name) != values[name]
    ]
    return "\n".join([_NOTE_HEAD, *lines]) if lines else None


def _notes(rows: Iterable[_Row], values: dict[str, Any], keeper: int | None) -> list[dict[str, Any]]:
    """One private note per item whose own values lost, for its adder or the keeper."""
    written = []
    for row in rows:
        adder = row.get("added_by_user_id")
        holder = adder if adder is not None else keeper
        content = _note(row, values)
        if content is not None and holder is not None:
            written.append({"book_id": row["id"], "user_id": holder, "content": content, "is_private": True})
    return written


def collapse(rows: Iterable[_Row], keeper: int | None) -> Collapsed:
    """The backfill's whole rule, rows in and rows out, with no database.

    `keeper` is the lowest id admin, who holds the note of an item with no
    adder; None drops such a note. An instance row carries `id` and every moved
    column, an item row `item` and `instance`, a note row its four columns.
    """
    groups: dict[tuple[Any, ...], list[_Row]] = {}
    for row in rows:
        groups.setdefault(_group_key(row), []).append(row)
    instances: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    for group in groups.values():
        for members in _instances_of(group):
            values = _description(members)
            instance_id = min(row["id"] for row in members)
            instances.append({"id": instance_id, **values})
            items.extend({"item": row["id"], "instance": instance_id} for row in members)
            notes.extend(_notes(members, values, keeper))
    return instances, items, notes


def _backfill(bind: sa.engine.Connection) -> None:
    read = ("id", "copy_group", "is_private", "deleted_at", "added_by_user_id", *MOVED)
    rows = bind.execute(sa.select(*(_BOOKS.c[name] for name in read)).order_by(_BOOKS.c.id)).mappings().all()
    keeper = bind.execute(sa.text("SELECT min(id) FROM users WHERE is_admin")).scalar()
    _write(bind, *collapse(rows, keeper))


def _write(
    bind: sa.engine.Connection,
    instances: list[dict[str, Any]],
    items: list[dict[str, Any]],
    notes: list[dict[str, Any]],
) -> None:
    if not instances:
        return
    bind.execute(_INSTANCES.insert(), instances)
    bind.execute(sa.text("UPDATE books SET instance_id = :instance WHERE id = :item"), items)
    if notes:
        bind.execute(_NOTES.insert(), notes)


def _start_the_counter_above_every_book(bind: sa.engine.Connection) -> None:
    highest = bind.execute(sa.text("SELECT max(id) FROM books")).scalar()
    if highest is None:
        return
    if bind.dialect.name == "sqlite":
        # The inserts above set the row to the highest instance id, which is a
        # lowest item id and can sit below a later Book's.
        bind.execute(sa.text("DELETE FROM sqlite_sequence WHERE name = 'instances'"))
        bind.execute(
            sa.text("INSERT INTO sqlite_sequence (name, seq) VALUES ('instances', :seq)"), {"seq": highest}
        )
        return
    bind.execute(sa.text("SELECT setval(pg_get_serial_sequence('instances', 'id'), :seq)"), {"seq": highest})


def upgrade() -> None:
    bind = op.get_bind()
    _create_instances()
    op.add_column("books", sa.Column("instance_id", sa.Integer(), nullable=True))
    _backfill(bind)
    _start_the_counter_above_every_book(bind)
    # Rebuilt on SQLite, so the keyword is passed: reflection cannot see it,
    # and a rebuild without it reuses deleted Book ids.
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        for name in _INDEXED:
            batch.drop_index(f"ix_books_{name}")
        for name in MOVED:
            batch.drop_column(name)
        batch.alter_column("instance_id", existing_type=sa.Integer(), nullable=False)
        batch.create_foreign_key("fk_books_instance_id", "instances", ["instance_id"], ["id"])
        batch.create_index("ix_books_instance_id", ["instance_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        for name, kind, _nullable in _COLUMNS:
            batch.add_column(sa.Column(name, kind, nullable=True))
    op.execute(
        _BOOKS.update().values(
            {
                name: sa.select(_INSTANCES.c[name])
                .where(_INSTANCES.c.id == _BOOKS.c.instance_id)
                .scalar_subquery()
                for name in MOVED
            }
        )
    )
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.alter_column("title", existing_type=sa.String(500), nullable=False)
        batch.drop_index("ix_books_instance_id")
        batch.drop_constraint("fk_books_instance_id", type_="foreignkey")
        batch.drop_column("instance_id")
        for name in _INDEXED:
            batch.create_index(f"ix_books_{name}", [name], unique=False)
    for name in _INDEXED:
        op.drop_index(f"ix_instances_{name}", table_name="instances")
    op.drop_table("instances")
