"""An instance holds its contents note

Revision ID: a871c0e5d505
Revises: a8812decbe34
Create Date: 2026-12-14

Ticket 871: `instances` gains `contents_note`, the MARC `505` a record carries,
read on import and lookup and written on export. Nullable `Text`, bounded at the
schema as `description` is (`models.DESCRIPTION_MAX`).

**No backfill.** No stored record kept its `505`, so nothing says what it held.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a871c0e5d505"
down_revision: str | Sequence[str] | None = "a8812decbe34"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The column this revision adds to `instances`, which no archive taken before
#: it carries: such an archive restores null.
COLUMN = "contents_note"


def upgrade() -> None:
    # A batch keeps AUTOINCREMENT only when told: on SQLite a rebuild without it
    # draws a deleted instance's id, which names its cover file, again.
    with op.batch_alter_table("instances", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column(COLUMN, sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("instances", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column(COLUMN)
