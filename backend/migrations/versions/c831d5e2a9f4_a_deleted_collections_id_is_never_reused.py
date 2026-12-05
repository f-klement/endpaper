"""A deleted collection's id is never given to another collection.

Revision ID: c831d5e2a9f4
Revises: b831f1e0a2c7
Create Date: 2026-11-28

`fee_rules.collection_id` carries no foreign key, so a superseded rule keeps a
deleted collection's id. Without `AUTOINCREMENT` SQLite gives an insert
`max(rowid) + 1`, so deleting the highest id collection hands its id, and with
it the old shelf's rule history, to the next collection created. Postgres takes
ids from a sequence that a delete never moves back, so this changes nothing
there.

**A batch rebuild, because SQLite cannot add `AUTOINCREMENT` to a table that
exists**, as `0850786d1753` did for `books`: the rebuild keeps the CHECK and the
indexes, and its inserts set the counter to the highest surviving id. An id
deleted before this revision ran and above every surviving id can still be
handed out once, since no row records it. The foreign keys are off on a
migration connection, so dropping the old table touches no `books` row.

Downgrade rebuilds without it, which only lets SQLite reuse ids again.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "c831d5e2a9f4"
down_revision: str | Sequence[str] | None = "b831f1e0a2c7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _rebuild(*, autoincrement: bool) -> None:
    # `recreate="always"` rebuilds on every engine, Postgres included, where
    # dropping `collections` would fail on the tables that reference it.
    if op.get_bind().dialect.name != "sqlite":
        return
    with op.batch_alter_table(
        "collections", recreate="always", table_kwargs={"sqlite_autoincrement": autoincrement}
    ):
        pass


def upgrade() -> None:
    _rebuild(autoincrement=True)


def downgrade() -> None:
    _rebuild(autoincrement=False)
