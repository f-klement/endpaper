"""A copy records how it came and why it left

Revision ID: d5a2e8c1f374
Revises: c4e19b7d2a06
Create Date: 2026-12-01

Three nullable columns on `books`: `acquisition`, `withdrawn_at` and
`withdrawal_reason` (analytics phase A2). Each enum is a plain `String(20)`
behind `models.DegradingEnum`, with no check constraint, so a new member costs
no table rebuild.

**No backfill.** Nothing recorded how a copy came or when it was withdrawn
before this revision, so every existing row reads as unknown.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d5a2e8c1f374"
down_revision: str | Sequence[str] | None = "c4e19b7d2a06"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A batch that rebuilt `books` without the keyword would drop AUTOINCREMENT
    # and reuse deleted Book ids.
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("acquisition", sa.String(20), nullable=True))
        batch.add_column(sa.Column("withdrawn_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("withdrawal_reason", sa.String(20), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("withdrawal_reason")
        batch.drop_column("withdrawn_at")
        batch.drop_column("acquisition")
