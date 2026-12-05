"""Loan terms follow the shelf

Revision ID: f848a2c7d1e3
Revises: f844a1c0d2b7
Create Date: 2026-12-01

`loan_rules.collection_id`, a foreign key with no `ondelete`, and
`ck_loan_rules_shelf_sets_no_limits` (ticket 848, phase 1).
`uq_loan_rules_one_per_key` widens to both keys. `models.LoanRule` says what
each holds. Every row there keeps its key, a null collection.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f848a2c7d1e3"
down_revision: str | Sequence[str] | None = "f844a1c0d2b7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEX = "uq_loan_rules_one_per_key"


def upgrade() -> None:
    # Dropped and created outside the batch: SQLite reflection does not see an
    # expression index, so the rebuild would drop it without a word and two
    # rows for one key would be stored from then on.
    op.drop_index(_INDEX, table_name="loan_rules")
    with op.batch_alter_table("loan_rules") as batch:
        batch.add_column(sa.Column("collection_id", sa.Integer(), nullable=True))
        batch.create_foreign_key("fk_loan_rules_collection_id", "collections", ["collection_id"], ["id"])
        batch.create_check_constraint(
            "ck_loan_rules_shelf_sets_no_limits",
            "collection_id IS NULL OR (max_concurrent_loans IS NULL AND max_open_requests IS NULL)",
        )
    op.create_index(
        _INDEX,
        "loan_rules",
        [sa.text("coalesce(category_id, 0)"), sa.text("coalesce(collection_id, 0)")],
        unique=True,
    )


def downgrade() -> None:
    count = sa.text("SELECT COUNT(*) FROM loan_rules WHERE collection_id IS NOT NULL")
    if op.get_bind().execute(count).scalar_one():
        raise RuntimeError(
            "A collection has loan terms of its own, and the revision before this one has nowhere "
            "to keep them. Clear each collection's terms first, then downgrade."
        )
    op.drop_index(_INDEX, table_name="loan_rules")
    with op.batch_alter_table("loan_rules") as batch:
        batch.drop_constraint("ck_loan_rules_shelf_sets_no_limits", type_="check")
        batch.drop_constraint("fk_loan_rules_collection_id", type_="foreignkey")
        batch.drop_column("collection_id")
    op.create_index(_INDEX, "loan_rules", [sa.text("coalesce(category_id, 0)")], unique=True)
