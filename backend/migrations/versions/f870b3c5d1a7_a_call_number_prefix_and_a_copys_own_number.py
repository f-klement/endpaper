"""A call number prefix per collection, and a copy's own call number

Revision ID: f870b3c5d1a7
Revises: f891b2d4c6a8
Create Date: 2026-12-12

`collections.call_number_prefix` and `books.call_number` (ticket 870), both
null on every row, which shows the title's class numbers with no prefix as
before. `models.Collection` and `models.Book` say what each holds.

**Each batch keeps `AUTOINCREMENT`** through `table_kwargs`, for the
reason `0850786d1753` gives: on SQLite each batch rebuilds the table.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f870b3c5d1a7"
down_revision: str | Sequence[str] | None = "f891b2d4c6a8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("collections", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("call_number_prefix", sa.String(length=20), nullable=True))
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("call_number", sa.String(length=120), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("call_number")
    with op.batch_alter_table("collections", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("call_number_prefix")
