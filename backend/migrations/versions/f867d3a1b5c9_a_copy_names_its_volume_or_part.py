"""A copy names its volume or part

Revision ID: f867d3a1b5c9
Revises: f876a1c3d5e7
Create Date: 2026-12-13

`books.volume` (ticket 867), null on every row, which names no volume as
before. `models.Book` says what it holds.

**The batch keeps `AUTOINCREMENT`** through `table_kwargs`, for the reason
`0850786d1753` gives: on SQLite each batch rebuilds the table.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f867d3a1b5c9"
down_revision: str | Sequence[str] | None = "f876a1c3d5e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("volume", sa.String(length=60), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("volume")
