"""Loans leave a monthly count behind

Revision ID: 3b6e13d78e3d
Revises: 6259f7a66376
Create Date: 2026-11-23

`circulation_months` holds what an item's deleted loans came to per calendar
month (`models.CirculationMonth`). Empty at upgrade: the loans still present
are counted when the retention prune or a purge deletes them, and nothing
deleted before this revision can be counted now.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3b6e13d78e3d"
down_revision: str | Sequence[str] | None = "6259f7a66376"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "circulation_months",
        sa.Column("book_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("month", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("title", sa.String(length=500), nullable=True),
        sa.Column("issued", sa.Integer(), nullable=False),
        sa.Column("renewed", sa.Integer(), nullable=False),
        sa.Column("returned_late", sa.Integer(), nullable=False),
        sa.CheckConstraint("month >= 1 AND month <= 12", name="ck_circulation_months_month"),
        sa.CheckConstraint(
            "issued >= 0 AND renewed >= 0 AND returned_late >= 0", name="ck_circulation_months_counts"
        ),
        sa.PrimaryKeyConstraint("book_id", "year", "month"),
    )
    op.create_index("ix_circulation_months_year", "circulation_months", ["year"])


def downgrade() -> None:
    op.drop_index("ix_circulation_months_year", table_name="circulation_months")
    op.drop_table("circulation_months")
