"""A replaced card number is withdrawn

Revision ID: e8a4c27d1f63
Revises: da7068a44e9c
Create Date: 2026-11-27

`withdrawn_card_numbers` holds each card number given up when its card was
replaced, so the desk and the minter refuse it for good.
`models.WithdrawnCardNumber` says why it names no patron. Nothing existing
changes, so there is nothing to backfill.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e8a4c27d1f63"
down_revision: str | Sequence[str] | None = "da7068a44e9c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_CARD_NUMBER = 32


def upgrade() -> None:
    op.create_table(
        "withdrawn_card_numbers",
        sa.Column("number", sa.String(length=_CARD_NUMBER), nullable=False),
        sa.Column("withdrawn_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("number"),
    )


def downgrade() -> None:
    op.drop_table("withdrawn_card_numbers")
