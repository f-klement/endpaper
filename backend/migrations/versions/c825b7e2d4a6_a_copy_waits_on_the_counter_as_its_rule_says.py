"""A copy waits on the counter as its rule says

Revision ID: c825b7e2d4a6
Revises: c825e4a7b9d1
Create Date: 2026-12-02

`loan_rules.pickup_hold_days`, how many days a copy made ready waits on the
counter (ticket 825, Q103), 7 on every row there, with
`ck_loan_rules_pickup_hold`. `models.LoanRule` says what it holds.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c825b7e2d4a6"
down_revision: str | Sequence[str] | None = "c825e4a7b9d1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEX = "uq_loan_rules_one_per_key"
_CHECK = "ck_loan_rules_pickup_hold"
#: Written out rather than read from `models`, for the reason `c9a5f27b3e41`
#: gives: a revision says what it installed on the day it ran.
_BOUNDS = "pickup_hold_days >= 1 AND pickup_hold_days <= 3650"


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
        batch.add_column(sa.Column("pickup_hold_days", sa.Integer(), nullable=False, server_default="7"))
        batch.create_check_constraint(_CHECK, _BOUNDS)
    _recreate_the_index()


def downgrade() -> None:
    op.drop_index(_INDEX, table_name="loan_rules")
    with op.batch_alter_table("loan_rules") as batch:
        batch.drop_constraint(_CHECK, type_="check")
        batch.drop_column("pickup_hold_days")
    _recreate_the_index()
