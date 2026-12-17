"""A copy remembers when a stocktake saw it

Revision ID: c866e1a4f5b2
Revises: f879b4d2c6a1
Create Date: 2026-12-17

Ticket 866: `books` gains `last_seen_at`, set when a stocktake sees the copy
(`models.Book` says when each kind of scan stamps it).

**No backfill.** A stocktake closed before this revision froze its report and
forgot its scans, and a frozen report is not a sighting this revision may
trust: a copy since merged or renumbered would read seen when it was not.

**The batch keeps `AUTOINCREMENT`** through `table_kwargs`, for the reason
`0850786d1753` gives: on SQLite each batch rebuilds the table.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c866e1a4f5b2"
down_revision: str | Sequence[str] | None = "f879b4d2c6a1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMN = "last_seen_at"


def upgrade() -> None:
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column(COLUMN, sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column(COLUMN)
