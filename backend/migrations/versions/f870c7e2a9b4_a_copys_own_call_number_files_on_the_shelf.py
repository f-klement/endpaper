"""A copy's own call number files on the shelf

Revision ID: f870c7e2a9b4
Revises: f870b3c5d1a7
Create Date: 2026-12-13

`books.call_number_key`, the filing key of `books.call_number`, which the two
shelf orders read in place of the title's class key (owner, Q354 of ticket
870). `models.Book.call_number_key` says who writes it.

**No backfill**: `books.call_number` arrived one revision earlier in the same
release, `f870b3c5d1a7`, so no released database holds a call number for this
to file. A key left null files the copy by its title's class numbers.

**The batch keeps `AUTOINCREMENT`** through `table_kwargs`, for the reason
`0850786d1753` gives: on SQLite each batch rebuilds the table.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f870c7e2a9b4"
down_revision: str | Sequence[str] | None = "f870b3c5d1a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("call_number_key", sa.String(length=131), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("call_number_key")
