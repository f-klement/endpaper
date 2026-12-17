"""An erased patron's id is never given to another patron.

Revision ID: f916c2a4e6b8
Revises: f896b2c4d6e8
Create Date: 2026-12-15

Ticket 916. Without `AUTOINCREMENT` SQLite gives an insert `max(rowid) + 1`,
so erasing the newest patron hands their id to the next one registered. The
OpenAthens pseudonym is a keyed digest of the id, so the new patron would
inherit the erased one's OpenAthens account and the history a publisher keeps
against it, as would anything else keyed on the id. Postgres takes ids from a
sequence that a delete never moves back, so this changes nothing there.

**A batch rebuild, as `0850786d1753` does for `books`**: SQLite cannot add
`AUTOINCREMENT` to a table that exists. Batch mode reflects the table and keeps
its CHECKs, indexes and foreign keys; the copy's own inserts seed the counter
in `sqlite_sequence` from the highest id. **An id erased before this revision
ran and above every surviving id can still be handed out once**: no row
records it. **A later batch on `patrons` passes
`table_kwargs={"sqlite_autoincrement": True}`**, since reflection cannot see
the keyword and a plain rebuild drops it.

The foreign keys are off on a migration connection (`env.py` builds its own
engine), so dropping the old table cascades to no child row.

Downgrade rebuilds without it, which only lets SQLite reuse ids again.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "f916c2a4e6b8"
down_revision: str | Sequence[str] | None = "f896b2c4d6e8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _rebuild(*, autoincrement: bool) -> None:
    # `recreate="always"` rebuilds on every engine, Postgres included, where
    # dropping `patrons` would fail on the tables that reference it.
    if op.get_bind().dialect.name != "sqlite":
        return
    with op.batch_alter_table(
        "patrons", recreate="always", table_kwargs={"sqlite_autoincrement": autoincrement}
    ):
        pass


def upgrade() -> None:
    _rebuild(autoincrement=True)


def downgrade() -> None:
    _rebuild(autoincrement=False)
