"""Keep the month end snapshots

Revision ID: b3a7c5e91d24
Revises: d5a2e8c1f374
Create Date: 2026-12-01

Four new tables for the library's statistics (design section 3, phase A3):
`snapshot_months`, the ledger of months taken; `stock_months`, what the library
held at each month end; `register_months`, who was on the patron register; and
`hours_months`, the hours each month was scheduled for. `snapshots.py` writes
them and nothing deletes a row (owner, Q228).

**No backfill.** A month end nobody watched has no state to read back; the
first tick takes the month just ended, and nothing before it.

**No foreign keys**, as on `circulation_months`: a collection or a category
deleted later keeps its history.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b3a7c5e91d24"
down_revision: str | Sequence[str] | None = "d5a2e8c1f374"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _month(table: str) -> list[sa.Column[int] | sa.CheckConstraint]:
    """The year and month every table is keyed by first, and their check."""
    return [
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("month", sa.Integer(), autoincrement=False, nullable=False),
        sa.CheckConstraint("month >= 1 AND month <= 12", name=f"ck_{table}_month"),
    ]


def upgrade() -> None:
    op.create_table(
        "snapshot_months",
        *_month("snapshot_months"),
        sa.Column("taken_at", sa.DateTime(), nullable=False),
        sa.Column("reconstructed", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("year", "month"),
    )
    op.create_table(
        "stock_months",
        *_month("stock_months"),
        sa.Column("cut", sa.String(length=20), nullable=False),
        sa.Column("restricted", sa.Boolean(), autoincrement=False, nullable=False),
        sa.Column("collection_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("format", sa.String(length=20), nullable=False),
        sa.Column("location_key", sa.String(length=120), nullable=False),
        sa.Column("ownership", sa.String(length=20), nullable=False),
        sa.Column("condition", sa.String(length=20), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("collection_name", sa.String(length=80), nullable=True),
        sa.Column("copies", sa.Integer(), nullable=False),
        sa.Column("titles", sa.Integer(), nullable=False),
        sa.Column("priced", sa.Integer(), nullable=False),
        sa.Column("priced_minor", sa.BigInteger(), nullable=False),
        sa.CheckConstraint(
            "copies >= 0 AND titles >= 0 AND priced >= 0 AND priced_minor >= 0", name="ck_stock_months_counts"
        ),
        sa.PrimaryKeyConstraint(
            "year",
            "month",
            "cut",
            "restricted",
            "collection_id",
            "format",
            "location_key",
            "ownership",
            "condition",
            "currency",
        ),
    )
    op.create_table(
        "register_months",
        *_month("register_months"),
        sa.Column("patron_category_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("registered", sa.Integer(), nullable=False),
        sa.Column("valid", sa.Integer(), nullable=False),
        sa.Column("with_account", sa.Integer(), nullable=False),
        sa.Column("with_email", sa.Integer(), nullable=False),
        sa.Column("fee_exempt", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "registered >= 0 AND valid >= 0 AND with_account >= 0 AND with_email >= 0 AND fee_exempt >= 0",
            name="ck_register_months_counts",
        ),
        sa.PrimaryKeyConstraint("year", "month", "patron_category_id"),
    )
    op.create_table(
        "hours_months",
        *_month("hours_months"),
        sa.Column("scheduled_minutes", sa.Integer(), nullable=False),
        sa.Column("open_days", sa.Integer(), nullable=False),
        sa.Column("closed_days", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "scheduled_minutes >= 0 AND open_days >= 0 AND closed_days >= 0", name="ck_hours_months_counts"
        ),
        sa.PrimaryKeyConstraint("year", "month"),
    )


def downgrade() -> None:
    for table in ("hours_months", "register_months", "stock_months", "snapshot_months"):
        op.drop_table(table)
