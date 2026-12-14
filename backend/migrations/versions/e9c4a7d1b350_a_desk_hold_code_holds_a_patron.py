"""A desk hold code holds a patron

Revision ID: e9c4a7d1b350
Revises: d825f16c3a52
Create Date: 2026-12-11

`desk_hold_codes` holds the code a patron's record shows so one phone or station
holds that patron (Q137). `models.DeskHoldCode` says why each column is there;
nothing existing changes, so there is nothing to backfill.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e9c4a7d1b350"
down_revision: str | Sequence[str] | None = "d825f16c3a52"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "desk_hold_codes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("patron_id", sa.Integer(), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("hold_hash", sa.String(length=64), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["patron_id"], ["patrons.id"], name="fk_desk_hold_codes_patron_id"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_desk_hold_codes_patron_id", "desk_hold_codes", ["patron_id"])
    op.create_index("uq_desk_hold_codes_code_hash", "desk_hold_codes", ["code_hash"], unique=True)
    op.create_index("uq_desk_hold_codes_hold_hash", "desk_hold_codes", ["hold_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_desk_hold_codes_hold_hash", table_name="desk_hold_codes")
    op.drop_index("uq_desk_hold_codes_code_hash", table_name="desk_hold_codes")
    op.drop_index("ix_desk_hold_codes_patron_id", table_name="desk_hold_codes")
    op.drop_table("desk_hold_codes")
