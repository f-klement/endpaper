"""A lost copy is charged

Revision ID: a844c5e7b3d9
Revises: f845a1d3c7e2
Create Date: 2026-12-02

A declared lost loan charges its patron a `replacement` fee, and a
`processing` fee beside it where the library sets one; a lost copy found again
cancels what is left of the replacement with a settlement of kind `found`
(ticket 844, owner Q183 to Q186). `models.Fee` says what each column holds.

`fees.kind` widens to twelve characters for `replacement`, and gains
`replacement_source` and `found_at`, which only a replacement carries; the
kind checks of `fees` and `fee_settlements` widen to the new kinds.

Downgrade refuses while a replacement, a processing fee or a found settlement
is stored, rather than drop money: the revision before has no place for it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a844c5e7b3d9"
down_revision: str | Sequence[str] | None = "f845a1d3c7e2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_KIND_WIDE = "kind IN ('overdue', 'manual', 'card_fee', 'replacement', 'processing')"
_KIND_NARROW = "kind IN ('overdue', 'manual', 'card_fee')"
_SOURCE = "replacement_source IS NULL OR replacement_source IN ('price', 'default', 'typed')"
_COLUMNS_WIDE = (
    "(kind = 'overdue' AND fee_rule_id IS NOT NULL AND late_days IS NOT NULL "
    "AND charged_days IS NOT NULL AND reason IS NULL AND card_fee_rule_id IS NULL "
    "AND extends_from IS NULL AND extended_to IS NULL "
    "AND replacement_source IS NULL AND found_at IS NULL) "
    "OR (kind = 'manual' AND fee_rule_id IS NULL AND late_days IS NULL "
    "AND charged_days IS NULL AND reason IS NOT NULL AND length(trim(reason)) > 0 "
    "AND card_fee_rule_id IS NULL AND extends_from IS NULL AND extended_to IS NULL "
    "AND replacement_source IS NULL AND found_at IS NULL) "
    "OR (kind = 'card_fee' AND fee_rule_id IS NULL AND late_days IS NULL "
    "AND charged_days IS NULL AND reason IS NULL AND card_fee_rule_id IS NOT NULL AND loan_id IS NULL "
    "AND (extends_from IS NULL OR extended_to IS NOT NULL) "
    "AND replacement_source IS NULL AND found_at IS NULL) "
    "OR (kind = 'replacement' AND fee_rule_id IS NULL AND late_days IS NULL "
    "AND charged_days IS NULL AND reason IS NULL AND card_fee_rule_id IS NULL "
    "AND extends_from IS NULL AND extended_to IS NULL AND replacement_source IS NOT NULL) "
    "OR (kind = 'processing' AND fee_rule_id IS NULL AND late_days IS NULL "
    "AND charged_days IS NULL AND reason IS NULL AND card_fee_rule_id IS NULL "
    "AND extends_from IS NULL AND extended_to IS NULL "
    "AND replacement_source IS NULL AND found_at IS NULL)"
)
_COLUMNS_NARROW = (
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
_SETTLEMENT_KIND_WIDE = "kind IN ('payment', 'waiver', 'write_off', 'found')"
_SETTLEMENT_KIND_NARROW = "kind IN ('payment', 'waiver', 'write_off')"
_SETTLEMENT_COLUMNS_WIDE = (
    "(kind = 'payment' AND receipt_id IS NOT NULL AND reason IS NULL "
    "AND by_user_id IS NOT NULL) "
    "OR (kind = 'waiver' AND receipt_id IS NULL AND by_user_id IS NOT NULL "
    "AND reason IS NOT NULL AND length(trim(reason)) > 0) "
    "OR (kind = 'write_off' AND receipt_id IS NULL AND reason IS NULL) "
    "OR (kind = 'found' AND receipt_id IS NULL AND reason IS NULL AND by_user_id IS NOT NULL)"
)
_SETTLEMENT_COLUMNS_NARROW = (
    "(kind = 'payment' AND receipt_id IS NOT NULL AND reason IS NULL "
    "AND by_user_id IS NOT NULL) "
    "OR (kind = 'waiver' AND receipt_id IS NULL AND by_user_id IS NOT NULL "
    "AND reason IS NOT NULL AND length(trim(reason)) > 0) "
    "OR (kind = 'write_off' AND receipt_id IS NULL AND reason IS NULL)"
)


def upgrade() -> None:
    with op.batch_alter_table("fees") as batch:
        batch.alter_column("kind", existing_type=sa.String(10), type_=sa.String(12), existing_nullable=False)
        batch.add_column(sa.Column("replacement_source", sa.String(10), nullable=True))
        batch.add_column(sa.Column("found_at", sa.DateTime(), nullable=True))
        batch.drop_constraint("ck_fees_kind", type_="check")
        batch.drop_constraint("ck_fees_kind_columns", type_="check")
        batch.create_check_constraint("ck_fees_kind", sa.text(_KIND_WIDE))
        batch.create_check_constraint("ck_fees_kind_columns", sa.text(_COLUMNS_WIDE))
        batch.create_check_constraint("ck_fees_replacement_source", sa.text(_SOURCE))
    with op.batch_alter_table("fee_settlements") as batch:
        batch.drop_constraint("ck_fee_settlements_kind", type_="check")
        batch.drop_constraint("ck_fee_settlements_kind_columns", type_="check")
        batch.create_check_constraint("ck_fee_settlements_kind", sa.text(_SETTLEMENT_KIND_WIDE))
        batch.create_check_constraint("ck_fee_settlements_kind_columns", sa.text(_SETTLEMENT_COLUMNS_WIDE))


def downgrade() -> None:
    lost_fees = sa.text("SELECT COUNT(*) FROM fees WHERE kind IN ('replacement', 'processing')")
    found = sa.text("SELECT COUNT(*) FROM fee_settlements WHERE kind = 'found'")
    bind = op.get_bind()
    if bind.execute(lost_fees).scalar_one() or bind.execute(found).scalar_one():
        raise RuntimeError(
            "A lost loan's charge is stored, and the revision before this one has no place for it. "
            "Stay on this revision, or restore an archive taken before lost charges, then downgrade."
        )
    with op.batch_alter_table("fee_settlements") as batch:
        batch.drop_constraint("ck_fee_settlements_kind_columns", type_="check")
        batch.drop_constraint("ck_fee_settlements_kind", type_="check")
        batch.create_check_constraint("ck_fee_settlements_kind", sa.text(_SETTLEMENT_KIND_NARROW))
        batch.create_check_constraint("ck_fee_settlements_kind_columns", sa.text(_SETTLEMENT_COLUMNS_NARROW))
    with op.batch_alter_table("fees") as batch:
        batch.drop_constraint("ck_fees_replacement_source", type_="check")
        batch.drop_constraint("ck_fees_kind_columns", type_="check")
        batch.drop_constraint("ck_fees_kind", type_="check")
        batch.create_check_constraint("ck_fees_kind", sa.text(_KIND_NARROW))
        batch.create_check_constraint("ck_fees_kind_columns", sa.text(_COLUMNS_NARROW))
        batch.drop_column("found_at")
        batch.drop_column("replacement_source")
        batch.alter_column("kind", existing_type=sa.String(12), type_=sa.String(10), existing_nullable=False)
