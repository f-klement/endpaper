"""A copy carries an alert and its accompanying materials

Revision ID: c853a7e2d4f1
Revises: c875a4d2e6b1
Create Date: 2026-12-17

`books.alert` and `books.materials` (ticket 853, owner Q392), null on every
row, which shows nothing at the scan as before. `models.Book` says what each
holds.

**The batch keeps `AUTOINCREMENT`** through `table_kwargs`, for the reason
`0850786d1753` gives: on SQLite each batch rebuilds the table.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c853a7e2d4f1"
down_revision: str | Sequence[str] | None = "c875a4d2e6b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("alert", sa.String(length=200), nullable=True))
        batch.add_column(sa.Column("materials", sa.String(length=200), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("materials")
        batch.drop_column("alert")
