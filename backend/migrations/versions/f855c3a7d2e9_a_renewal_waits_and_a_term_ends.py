"""A renewal waits, and a term ends

Revision ID: f855c3a7d2e9
Revises: d825e14a6b31
Create Date: 2026-12-10

`loan_rules.renew_not_before_days`, how many days before its due date a loan
may first be renewed, with `ck_loan_rules_renew_not_before`; and
`loan_rules.hard_due_on`, the date no due date passes, with
`ck_loan_rules_shelf_sets_no_hard_due` (ticket 855, Q317 and Q318). Null on
every row there, which is off. `models.LoanRule` says what each holds.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f855c3a7d2e9"
down_revision: str | Sequence[str] | None = "d825e14a6b31"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEX = "uq_loan_rules_one_per_key"
_NOT_BEFORE = "ck_loan_rules_renew_not_before"
_NO_HARD_DUE_ON_A_SHELF = "ck_loan_rules_shelf_sets_no_hard_due"
#: Written out rather than read from `models`, for the reason `c9a5f27b3e41`
#: gives: a revision says what it installed on the day it ran.
_BOUNDS = "renew_not_before_days IS NULL OR (renew_not_before_days >= 1 AND renew_not_before_days <= 3650)"


def _recreate_the_index() -> None:
    # Dropped and created outside the batch for `f848a2c7d1e3`'s reason: SQLite
    # reflection does not see an expression index, so the rebuild would drop it
    # without a word and two rows for one key would be stored from then on.
    op.create_index(
        _INDEX,
        "loan_rules",
        [sa.text("coalesce(category_id, 0)"), sa.text("coalesce(collection_id, 0)")],
        unique=True,
    )


def upgrade() -> None:
    op.drop_index(_INDEX, table_name="loan_rules")
    with op.batch_alter_table("loan_rules") as batch:
        batch.add_column(sa.Column("renew_not_before_days", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("hard_due_on", sa.Date(), nullable=True))
        batch.create_check_constraint(_NOT_BEFORE, _BOUNDS)
        batch.create_check_constraint(_NO_HARD_DUE_ON_A_SHELF, "collection_id IS NULL OR hard_due_on IS NULL")
    _recreate_the_index()


def downgrade() -> None:
    op.drop_index(_INDEX, table_name="loan_rules")
    with op.batch_alter_table("loan_rules") as batch:
        batch.drop_constraint(_NO_HARD_DUE_ON_A_SHELF, type_="check")
        batch.drop_constraint(_NOT_BEFORE, type_="check")
        batch.drop_column("hard_due_on")
        batch.drop_column("renew_not_before_days")
    _recreate_the_index()
