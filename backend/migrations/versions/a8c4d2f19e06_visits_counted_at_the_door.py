"""Visits counted at the door

Revision ID: a8c4d2f19e06
Revises: b842f3a7c1d9
Create Date: 2026-12-06

`visit_days` and `visit_months` hold the visits an admin types in or imports
from a door counter (analytics A8, owner Q221 B). `models.VisitDay` says why
each column is there, and `models.VisitMonth` why a month row may hold no
total. Nothing existing changes, so there is nothing to backfill. The
downgrade drops the counts with the tables: the revision before reads no
visits anywhere.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a8c4d2f19e06"
down_revision: str | Sequence[str] | None = "b842f3a7c1d9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "visit_days",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("visits", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("entered_at", sa.DateTime(), nullable=False),
        sa.Column("entered_by_user_id", sa.Integer(), nullable=True),
        sa.CheckConstraint("visits >= 0", name="ck_visit_days_visits"),
        sa.CheckConstraint("source IN ('hand', 'counter')", name="ck_visit_days_source"),
        sa.ForeignKeyConstraint(
            ["entered_by_user_id"], ["users.id"], name="fk_visit_days_entered_by_user_id", ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("day"),
    )
    op.create_table(
        "visit_months",
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("month", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("visits", sa.Integer(), nullable=True),
        sa.Column("entered_at", sa.DateTime(), nullable=True),
        sa.Column("entered_by_user_id", sa.Integer(), nullable=True),
        sa.CheckConstraint("month >= 1 AND month <= 12", name="ck_visit_months_month"),
        sa.CheckConstraint("visits >= 0", name="ck_visit_months_visits"),
        sa.CheckConstraint("(visits IS NULL) = (entered_at IS NULL)", name="ck_visit_months_entered"),
        sa.ForeignKeyConstraint(
            ["entered_by_user_id"],
            ["users.id"],
            name="fk_visit_months_entered_by_user_id",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("year", "month"),
    )


def downgrade() -> None:
    op.drop_table("visit_months")
    op.drop_table("visit_days")
