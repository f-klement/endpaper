"""A patron may forget their returned loans

Revision ID: c826c4f2a9d8
Revises: f831c6e4b2a9
Create Date: 2026-11-30

`patrons.forgets_returned_loans`, which `models.Patron` explains. False for
every patron that exists, so nothing is backfilled and no loan changes.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c826c4f2a9d8"
down_revision: str | Sequence[str] | None = "f831c6e4b2a9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("patrons") as batch:
        batch.add_column(
            sa.Column("forgets_returned_loans", sa.Boolean(), server_default="0", nullable=False)
        )


def downgrade() -> None:
    with op.batch_alter_table("patrons") as batch:
        batch.drop_column("forgets_returned_loans")
