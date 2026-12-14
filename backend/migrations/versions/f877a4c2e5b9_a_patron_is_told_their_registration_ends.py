"""A patron is told their registration ends

Revision ID: f877a4c2e5b9
Revises: a825f10c3b71
Create Date: 2026-12-11

`patrons.expiry_notified_on`, the registration end the expiry notice last told
the patron of (ticket 877). Null on every row, so every patron near their end
is told once the notice is switched on. `models.Patron` says what it holds.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f877a4c2e5b9"
down_revision: str | Sequence[str] | None = "a825f10c3b71"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("patrons") as batch:
        batch.add_column(sa.Column("expiry_notified_on", sa.Date(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("patrons") as batch:
        batch.drop_column("expiry_notified_on")
