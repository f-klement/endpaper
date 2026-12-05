"""A stocktake walks a shelf

Revision ID: b5d0e3a17c42
Revises: 3c7e1a9d5b20
Create Date: 2026-11-27

`stocktakes` is one walk of one shelf location and `stocktake_sightings` the
codes scanned during it. `models.Stocktake` says why each column is there;
nothing existing changes, so there is nothing to backfill.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b5d0e3a17c42"
down_revision: str | Sequence[str] | None = "3c7e1a9d5b20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_LOCATION = 120
_CODE = 64
_CLIENT_ID = 64


def upgrade() -> None:
    op.create_table(
        "stocktakes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("started_by_user_id", sa.Integer(), nullable=False),
        sa.Column("location", sa.String(length=_LOCATION), nullable=False),
        sa.Column("at_station", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("started_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("closed_at", sa.DateTime(), nullable=True),
        sa.Column("frozen_result", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "(closed_at IS NULL AND frozen_result IS NULL) "
            "OR (closed_at IS NOT NULL AND frozen_result IS NOT NULL)",
            name="ck_stocktakes_frozen_when_closed",
        ),
        sa.ForeignKeyConstraint(["started_by_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_stocktakes_started_by_user_id"), "stocktakes", ["started_by_user_id"], unique=False
    )
    op.create_table(
        "stocktake_sightings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("stocktake_id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=_CODE), nullable=False),
        sa.Column("client_id", sa.String(length=_CLIENT_ID), nullable=False),
        sa.Column("seen_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["stocktake_id"], ["stocktakes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_stocktake_sightings_client", "stocktake_sightings", ["stocktake_id", "client_id"], unique=True
    )


def downgrade() -> None:
    op.drop_index("uq_stocktake_sightings_client", table_name="stocktake_sightings")
    op.drop_table("stocktake_sightings")
    op.drop_index(op.f("ix_stocktakes_started_by_user_id"), table_name="stocktakes")
    op.drop_table("stocktakes")
