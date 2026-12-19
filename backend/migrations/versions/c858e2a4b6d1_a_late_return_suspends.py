"""A late return suspends

Revision ID: c858e2a4b6d1
Revises: c853a7e2d4f1
Create Date: 2026-12-18

Ticket 858 (owner, Q394): `loan_rules.suspension_days_per_late_day` and
`loan_rules.suspension_max_days`, the days without borrowing a late return
earns instead of a fee, with `ck_loan_rules_suspension` (both or neither) and
`ck_loan_rules_shelf_sets_no_suspension`. Null on every row there, which is
off. `models.LoanRule` says what each column holds. The suspensions written
are `patron_blocks` rows of kind `suspension`, which `e851a4c7b2d3` allowed.
The downgrade drops the columns and keeps the suspensions already written:
the revision before reads them as blocks.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c858e2a4b6d1"
down_revision: str | Sequence[str] | None = "c853a7e2d4f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEX = "uq_loan_rules_one_per_key"
_WHOLE = "ck_loan_rules_suspension"
_NONE_ON_A_SHELF = "ck_loan_rules_shelf_sets_no_suspension"
# Frozen here rather than imported from `models.LOAN_RULE_SUSPENSION_SQL`, so
# the revision stays what it installed.
_WHOLE_SQL = (
    "(suspension_days_per_late_day IS NULL AND suspension_max_days IS NULL) "
    "OR (suspension_days_per_late_day IS NOT NULL AND suspension_max_days IS NOT NULL "
    "AND suspension_days_per_late_day >= 1 AND suspension_max_days >= 1)"
)


def _recreate_the_index() -> None:
    # Outside the batch for `f848a2c7d1e3`'s reason: SQLite reflection does
    # not see an expression index, so the rebuild would drop it without a word.
    op.create_index(
        _INDEX,
        "loan_rules",
        [sa.text("coalesce(category_id, 0)"), sa.text("coalesce(collection_id, 0)")],
        unique=True,
    )


def upgrade() -> None:
    op.drop_index(_INDEX, table_name="loan_rules")
    with op.batch_alter_table("loan_rules") as batch:
        batch.add_column(sa.Column("suspension_days_per_late_day", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("suspension_max_days", sa.Integer(), nullable=True))
        batch.create_check_constraint(_WHOLE, _WHOLE_SQL)
        batch.create_check_constraint(
            _NONE_ON_A_SHELF, "collection_id IS NULL OR suspension_days_per_late_day IS NULL"
        )
    _recreate_the_index()


def downgrade() -> None:
    op.drop_index(_INDEX, table_name="loan_rules")
    with op.batch_alter_table("loan_rules") as batch:
        batch.drop_constraint(_NONE_ON_A_SHELF, type_="check")
        batch.drop_constraint(_WHOLE, type_="check")
        batch.drop_column("suspension_max_days")
        batch.drop_column("suspension_days_per_late_day")
    _recreate_the_index()
