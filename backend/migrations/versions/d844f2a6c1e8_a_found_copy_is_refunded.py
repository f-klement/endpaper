"""A found copy is refunded

Revision ID: d844f2a6c1e8
Revises: f845b2e4d8a1
Create Date: 2026-12-03

`refunds`: money given back on one fee, a found copy's paid replacement
(ticket 844, owner Q186). `models.Refund` says what each column holds. Append
only and voided once, as a receipt; its patron is cleared beside
`anonymised_at`, as a receipt's is.

Downgrade refuses while any refund is stored, rather than drop a record of
money that left the till.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d844f2a6c1e8"
down_revision: str | Sequence[str] | None = "f845b2e4d8a1"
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


def upgrade() -> None:
    op.create_table(
        "refunds",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("patron_id", sa.Integer(), nullable=True),
        sa.Column("anonymised_at", sa.DateTime(), nullable=True),
        sa.Column("fee_id", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.Column("method", sa.String(length=10), nullable=False),
        sa.Column("given_at", sa.DateTime(), nullable=False),
        sa.Column("given_by_user_id", sa.Integer(), nullable=False),
        sa.Column("at_station", sa.Boolean(), nullable=False),
        sa.Column("request_key", sa.String(length=36), nullable=False),
        sa.Column("voided_at", sa.DateTime(), nullable=True),
        sa.Column("voided_by_user_id", sa.Integer(), nullable=True),
        sa.Column("void_reason", sa.String(length=200), nullable=True),
        sa.CheckConstraint("method IN ('cash', 'card', 'transfer', 'other')", name="ck_refunds_method"),
        sa.CheckConstraint(_ONE_PATRON, name="ck_refunds_one_patron"),
        sa.CheckConstraint("amount_minor >= 1 AND amount_minor <= 1000000000", name="ck_refunds_amount"),
        sa.CheckConstraint(_VOID, name="ck_refunds_void"),
        sa.ForeignKeyConstraint(["patron_id"], ["patrons.id"]),
        sa.ForeignKeyConstraint(["fee_id"], ["fees.id"]),
        sa.ForeignKeyConstraint(["given_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["voided_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("request_key", name="uq_refunds_request_key"),
    )
    op.create_index("ix_refunds_patron_id", "refunds", ["patron_id"])
    op.create_index("ix_refunds_fee_id", "refunds", ["fee_id"])


def downgrade() -> None:
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM refunds")).scalar_one():
        raise RuntimeError(
            "A refund is stored, and the revision before this one has no place for it. "
            "Stay on this revision, or restore an archive taken before refunds, then downgrade."
        )
    op.drop_index("ix_refunds_fee_id", table_name="refunds")
    op.drop_index("ix_refunds_patron_id", table_name="refunds")
    op.drop_table("refunds")
