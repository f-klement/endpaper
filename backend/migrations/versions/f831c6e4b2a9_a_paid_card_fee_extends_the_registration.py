"""A paid card fee extends the registration

Revision ID: f831c6e4b2a9
Revises: f841b6d2e4a9
Create Date: 2026-11-30

`card_fee_rules`, the yearly card fee per patron category, and on `fees` the
kind `card_fee` with its rule and the two registration dates a settled one
moved (ticket 831, phase 6). `models.CardFeeRule` and `models.Fee` say what
each holds. The new columns are nullable and every stored fee is an overdue
or a hand charge, so nothing is backfilled.

**Downgrade refuses while any card fee is stored**, naming the remedy: the
narrower kind CHECK would fail on the row, and dropping it would delete money
owed or paid.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f831c6e4b2a9"
down_revision: str | Sequence[str] | None = "f841b6d2e4a9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_KIND_WIDE = "kind IN ('overdue', 'manual', 'card_fee')"
_KIND_NARROW = "kind IN ('overdue', 'manual')"
_COLUMNS_WIDE = (
    "(kind = 'overdue' AND fee_rule_id IS NOT NULL AND late_days IS NOT NULL "
    "AND charged_days IS NOT NULL AND reason IS NULL AND card_fee_rule_id IS NULL "
    "AND extends_from IS NULL AND extended_to IS NULL) "
    "OR (kind = 'manual' AND fee_rule_id IS NULL AND late_days IS NULL "
    "AND charged_days IS NULL AND reason IS NOT NULL AND length(trim(reason)) > 0 "
    "AND card_fee_rule_id IS NULL AND extends_from IS NULL AND extended_to IS NULL) "
    "OR (kind = 'card_fee' AND fee_rule_id IS NULL AND late_days IS NULL "
    "AND charged_days IS NULL AND reason IS NULL AND card_fee_rule_id IS NOT NULL AND loan_id IS NULL "
    "AND (extends_from IS NULL OR extended_to IS NOT NULL))"
)
_COLUMNS_NARROW = (
    "(kind = 'overdue' AND fee_rule_id IS NOT NULL AND late_days IS NOT NULL "
    "AND charged_days IS NOT NULL AND reason IS NULL) "
    "OR (kind = 'manual' AND fee_rule_id IS NULL AND late_days IS NULL "
    "AND charged_days IS NULL AND reason IS NOT NULL AND length(trim(reason)) > 0)"
)


def upgrade() -> None:
    op.create_table(
        "card_fee_rules",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("amount_minor", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("superseded_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(
            "amount_minor IS NULL OR (amount_minor >= 1 AND amount_minor <= 100000)",
            name="ck_card_fee_rules_amount",
        ),
        sa.ForeignKeyConstraint(["category_id"], ["patron_categories.id"]),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_card_fee_rules_category_id", "card_fee_rules", ["category_id"])
    op.create_index(
        "uq_card_fee_rules_one_current_per_key",
        "card_fee_rules",
        [sa.text("coalesce(category_id, 0)")],
        unique=True,
        sqlite_where=sa.text("superseded_at IS NULL"),
        postgresql_where=sa.text("superseded_at IS NULL"),
    )
    with op.batch_alter_table("fees") as batch:
        batch.add_column(sa.Column("card_fee_rule_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("extends_from", sa.Date(), nullable=True))
        batch.add_column(sa.Column("extended_to", sa.Date(), nullable=True))
        batch.create_foreign_key("fk_fees_card_fee_rule_id", "card_fee_rules", ["card_fee_rule_id"], ["id"])
        batch.create_index("ix_fees_card_fee_rule_id", ["card_fee_rule_id"])
        batch.drop_constraint("ck_fees_kind", type_="check")
        batch.drop_constraint("ck_fees_kind_columns", type_="check")
        batch.create_check_constraint("ck_fees_kind", sa.text(_KIND_WIDE))
        batch.create_check_constraint("ck_fees_kind_columns", sa.text(_COLUMNS_WIDE))


def downgrade() -> None:
    count = sa.text("SELECT COUNT(*) FROM fees WHERE kind = 'card_fee'")
    if op.get_bind().execute(count).scalar_one():
        raise RuntimeError(
            "A card fee is stored, and the revision before this one has no place for it. "
            "Stay on this revision, or restore an archive taken before card fees, then downgrade."
        )
    with op.batch_alter_table("fees") as batch:
        batch.drop_constraint("ck_fees_kind_columns", type_="check")
        batch.drop_constraint("ck_fees_kind", type_="check")
        batch.create_check_constraint("ck_fees_kind", sa.text(_KIND_NARROW))
        batch.create_check_constraint("ck_fees_kind_columns", sa.text(_COLUMNS_NARROW))
        batch.drop_index("ix_fees_card_fee_rule_id")
        batch.drop_constraint("fk_fees_card_fee_rule_id", type_="foreignkey")
        batch.drop_column("extended_to")
        batch.drop_column("extends_from")
        batch.drop_column("card_fee_rule_id")
    op.drop_index("uq_card_fee_rules_one_current_per_key", table_name="card_fee_rules")
    op.drop_index("ix_card_fee_rules_category_id", table_name="card_fee_rules")
    op.drop_table("card_fee_rules")
