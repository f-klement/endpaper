"""Loan terms per patron category

Revision ID: e841a3c9b2d7
Revises: b3e8d1a6f2c7
Create Date: 2026-11-29

`loan_rules.category_id`, keyed one row per `coalesce(category_id, 0)` by
`uq_loan_rules_one_per_key`, and `loan_rules.max_open_requests` (ticket 841,
phase 1). `models.LoanRule` says what each holds. The row that was there
becomes the default terms, the null key, with its values untouched.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e841a3c9b2d7"
down_revision: str | Sequence[str] | None = "b3e8d1a6f2c7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The table held at most one row by convention, not by constraint, and
    # `circulation.rule` read the lowest id. Any other row was never read, so
    # deleting it changes nothing the desk did, and without it the unique
    # index below could not be built over two null keys.
    op.execute("DELETE FROM loan_rules WHERE id <> (SELECT min(id) FROM loan_rules)")
    with op.batch_alter_table("loan_rules") as batch:
        batch.add_column(sa.Column("category_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("max_open_requests", sa.Integer(), nullable=True))
        batch.create_foreign_key("fk_loan_rules_category_id", "patron_categories", ["category_id"], ["id"])
        batch.create_check_constraint(
            "ck_loan_rules_requests", "max_open_requests IS NULL OR max_open_requests >= 1"
        )
    op.create_index(
        "uq_loan_rules_one_per_key", "loan_rules", [sa.text("coalesce(category_id, 0)")], unique=True
    )


def downgrade() -> None:
    # The revision before keeps one row for everybody, so a category's own
    # terms have nowhere to go: its patrons borrow under the default again.
    op.execute("DELETE FROM loan_rules WHERE category_id IS NOT NULL")
    op.drop_index("uq_loan_rules_one_per_key", table_name="loan_rules")
    with op.batch_alter_table("loan_rules") as batch:
        batch.drop_constraint("ck_loan_rules_requests", type_="check")
        batch.drop_constraint("fk_loan_rules_category_id", type_="foreignkey")
        batch.drop_column("max_open_requests")
        batch.drop_column("category_id")
