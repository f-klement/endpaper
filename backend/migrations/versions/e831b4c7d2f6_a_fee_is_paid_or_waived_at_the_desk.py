"""A fee is paid or waived at the desk

Revision ID: e831b4c7d2f6
Revises: f842b7c3e9d1
Create Date: 2026-11-29

`receipts`, one payment taken, and `fee_settlements`, one part of one fee
paid, waived or written off (ticket 831, phase 4). `models.Receipt` and
`models.FeeSettlement` say what each holds. Two new tables and nothing
existing changed, so every fee charged before this revision reads as owed
in full.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e831b4c7d2f6"
down_revision: str | Sequence[str] | None = "f842b7c3e9d1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_ONE_PATRON = (
    "(patron_id IS NOT NULL AND anonymised_at IS NULL) OR (patron_id IS NULL AND anonymised_at IS NOT NULL)"
)
_VOID = (
    "(voided_at IS NULL AND voided_by_user_id IS NULL AND void_reason IS NULL) "
    "OR (voided_at IS NOT NULL AND voided_by_user_id IS NOT NULL AND void_reason IS NOT NULL "
    "AND length(trim(void_reason)) > 0)"
)
_KIND_COLUMNS = (
    "(kind = 'payment' AND receipt_id IS NOT NULL AND reason IS NULL "
    "AND by_user_id IS NOT NULL) "
    "OR (kind = 'waiver' AND receipt_id IS NULL AND by_user_id IS NOT NULL "
    "AND reason IS NOT NULL AND length(trim(reason)) > 0) "
    "OR (kind = 'write_off' AND receipt_id IS NULL AND reason IS NULL)"
)


def upgrade() -> None:
    op.create_table(
        "receipts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("patron_id", sa.Integer(), nullable=True),
        sa.Column("anonymised_at", sa.DateTime(), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("total_minor", sa.Integer(), nullable=False),
        sa.Column("method", sa.String(length=10), nullable=False),
        sa.Column("taken_at", sa.DateTime(), nullable=False),
        sa.Column("taken_by_user_id", sa.Integer(), nullable=False),
        sa.Column("at_station", sa.Boolean(), nullable=False),
        sa.Column("request_key", sa.String(length=36), nullable=False),
        sa.Column("voided_at", sa.DateTime(), nullable=True),
        sa.Column("voided_by_user_id", sa.Integer(), nullable=True),
        sa.Column("void_reason", sa.String(length=200), nullable=True),
        sa.CheckConstraint("method IN ('cash', 'card', 'transfer', 'other')", name="ck_receipts_method"),
        sa.CheckConstraint(_ONE_PATRON, name="ck_receipts_one_patron"),
        sa.CheckConstraint("total_minor >= 1 AND total_minor <= 1000000000", name="ck_receipts_total"),
        sa.CheckConstraint(_VOID, name="ck_receipts_void"),
        sa.ForeignKeyConstraint(["patron_id"], ["patrons.id"]),
        sa.ForeignKeyConstraint(["taken_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["voided_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("request_key", name="uq_receipts_request_key"),
    )
    op.create_index("ix_receipts_patron_id", "receipts", ["patron_id"])
    op.create_table(
        "fee_settlements",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("fee_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.Column("receipt_id", sa.Integer(), nullable=True),
        sa.Column("reason", sa.String(length=200), nullable=True),
        sa.Column("at", sa.DateTime(), nullable=False),
        sa.Column("by_user_id", sa.Integer(), nullable=True),
        sa.CheckConstraint("kind IN ('payment', 'waiver', 'write_off')", name="ck_fee_settlements_kind"),
        sa.CheckConstraint(_KIND_COLUMNS, name="ck_fee_settlements_kind_columns"),
        sa.CheckConstraint(
            "amount_minor >= 1 AND amount_minor <= 1000000000", name="ck_fee_settlements_amount"
        ),
        sa.ForeignKeyConstraint(["fee_id"], ["fees.id"]),
        sa.ForeignKeyConstraint(["receipt_id"], ["receipts.id"]),
        sa.ForeignKeyConstraint(["by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_fee_settlements_fee_id", "fee_settlements", ["fee_id"])
    op.create_index("ix_fee_settlements_receipt_id", "fee_settlements", ["receipt_id"])


def downgrade() -> None:
    op.drop_index("ix_fee_settlements_receipt_id", table_name="fee_settlements")
    op.drop_index("ix_fee_settlements_fee_id", table_name="fee_settlements")
    op.drop_table("fee_settlements")
    op.drop_index("ix_receipts_patron_id", table_name="receipts")
    op.drop_table("receipts")
