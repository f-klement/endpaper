"""A copy carries its existing number

Revision ID: 262cc5ac8939
Revises: c826a1e0f4b2
Create Date: 2026-11-28

`books` gains `existing_number`, the number a copy carried before this app
(owner, ticket 830 Q44), and a unique index over every row. `models.Book` says
why each. Every row reads null: only a member knows the number in the book.

**The batch keeps `AUTOINCREMENT`** through `table_kwargs`, for the reason
`0850786d1753` gives: on SQLite each batch rebuilds the table.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "262cc5ac8939"
down_revision: str | Sequence[str] | None = "c826a1e0f4b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEX = "uq_books_existing_number"


def upgrade() -> None:
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("existing_number", sa.String(length=32), nullable=True))
    op.create_index(_INDEX, "books", ["existing_number"], unique=True)


def downgrade() -> None:
    op.drop_index(_INDEX, table_name="books")
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("existing_number")
