"""A late return leaves a fee

Revision ID: d831a7f3c5e1
Revises: ad3a0a53bd15
Create Date: 2026-11-29

`loans.fee_rule_id`, the rule a loan is charged under, and `fees`, one charge
to one patron, of kind `overdue` or `manual` (ticket 831, phase 3).
`models.Loan` and `models.Fee` say what each holds. The column is nullable and
the table new, so nothing existing is backfilled: a loan out before this
revision carries no rule and is charged nothing until it is renewed.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d831a7f3c5e1"
down_revision: str | Sequence[str] | None = "ad3a0a53bd15"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_KIND_COLUMNS = (
    "(kind = 'overdue' AND fee_rule_id IS NOT NULL AND late_days IS NOT NULL "
    "AND charged_days IS NOT NULL AND reason IS NULL) "
    "OR (kind = 'manual' AND fee_rule_id IS NULL AND late_days IS NULL "
    "AND charged_days IS NULL AND reason IS NOT NULL AND length(trim(reason)) > 0)"
)
_ONE_PATRON = (
    "(patron_id IS NOT NULL AND anonymised_at IS NULL) OR (patron_id IS NULL AND anonymised_at IS NOT NULL)"
)


def upgrade() -> None:
    with op.batch_alter_table("loans") as batch:
        batch.add_column(sa.Column("fee_rule_id", sa.Integer(), nullable=True))
        batch.create_foreign_key("fk_loans_fee_rule_id", "fee_rules", ["fee_rule_id"], ["id"])
        batch.create_index("ix_loans_fee_rule_id", ["fee_rule_id"])
    op.create_table(
        "fees",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("patron_id", sa.Integer(), nullable=True),
        sa.Column("anonymised_at", sa.DateTime(), nullable=True),
        sa.Column("loan_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("amount_minor", sa.Integer(), nullable=False),
        sa.Column("late_days", sa.Integer(), nullable=True),
        sa.Column("charged_days", sa.Integer(), nullable=True),
        sa.Column("fee_rule_id", sa.Integer(), nullable=True),
        sa.Column("reason", sa.String(length=200), nullable=True),
        sa.Column("charged_at", sa.DateTime(), nullable=False),
        sa.Column("charged_by_user_id", sa.Integer(), nullable=True),
        sa.CheckConstraint("kind IN ('overdue', 'manual')", name="ck_fees_kind"),
        sa.CheckConstraint(_KIND_COLUMNS, name="ck_fees_kind_columns"),
        sa.CheckConstraint(_ONE_PATRON, name="ck_fees_one_patron"),
        sa.CheckConstraint("amount_minor >= 1 AND amount_minor <= 1000000000", name="ck_fees_amount"),
        sa.CheckConstraint(
            "(late_days IS NULL OR late_days >= 0) AND (charged_days IS NULL OR charged_days >= 0)",
            name="ck_fees_days",
        ),
        sa.ForeignKeyConstraint(["patron_id"], ["patrons.id"]),
        sa.ForeignKeyConstraint(["loan_id"], ["loans.id"]),
        sa.ForeignKeyConstraint(["fee_rule_id"], ["fee_rules.id"]),
        sa.ForeignKeyConstraint(["charged_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_fees_patron_id", "fees", ["patron_id"])
    op.create_index("ix_fees_loan_id", "fees", ["loan_id"])
    op.create_index("ix_fees_fee_rule_id", "fees", ["fee_rule_id"])


def downgrade() -> None:
    op.drop_index("ix_fees_fee_rule_id", table_name="fees")
    op.drop_index("ix_fees_loan_id", table_name="fees")
    op.drop_index("ix_fees_patron_id", table_name="fees")
    op.drop_table("fees")
    with op.batch_alter_table("loans") as batch:
        batch.drop_index("ix_loans_fee_rule_id")
        batch.drop_constraint("fk_loans_fee_rule_id", type_="foreignkey")
        batch.drop_column("fee_rule_id")
