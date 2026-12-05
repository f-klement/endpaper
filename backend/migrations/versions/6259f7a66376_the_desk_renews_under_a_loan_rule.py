"""The desk renews under a loan rule

Revision ID: 6259f7a66376
Revises: 3e7a1c5d9b24
Create Date: 2026-11-22

`loans` gains `renewals`, how often the desk has renewed a loan, and
`renewed_at`, when it last did; `loan_rules` holds what the desk applies (`models.LoanRule`).

**No seed row.** An empty table reads as `circulation.DEFAULT_RULE`, so the
defaults live in one place and a database built from the models agrees with one
built from the revisions.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "6259f7a66376"
down_revision: str | Sequence[str] | None = "3e7a1c5d9b24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("loans") as batch_op:
        batch_op.add_column(sa.Column("renewals", sa.Integer(), nullable=False, server_default="0"))
        batch_op.add_column(sa.Column("renewed_at", sa.DateTime(), nullable=True))
    op.create_table(
        "loan_rules",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("loan_period_days", sa.Integer(), nullable=True),
        sa.Column("renewals_allowed", sa.Integer(), nullable=False),
        sa.Column("max_concurrent_loans", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "loan_period_days IS NULL OR (loan_period_days >= 1 AND loan_period_days <= 3650)",
            name="ck_loan_rules_period",
        ),
        sa.CheckConstraint("renewals_allowed >= 0 AND renewals_allowed <= 99", name="ck_loan_rules_renewals"),
        sa.CheckConstraint(
            "max_concurrent_loans IS NULL OR max_concurrent_loans >= 1", name="ck_loan_rules_concurrent"
        ),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("loan_rules")
    with op.batch_alter_table("loans") as batch_op:
        batch_op.drop_column("renewed_at")
        batch_op.drop_column("renewals")
