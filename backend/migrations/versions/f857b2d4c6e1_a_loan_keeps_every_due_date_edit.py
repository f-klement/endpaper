"""A loan keeps every due date edit

Revision ID: f857b2d4c6e1
Revises: c866e1a4f5b2
Create Date: 2026-12-16

Ticket 857: `loan_due_edits`, one row per due date staff typed on an open
loan, cascade deleted with it. `b890d4e2a6c1` folds it into `staff_actions`. Empty,
so nothing is backfilled: no loan before this revision had its date edited.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f857b2d4c6e1"
down_revision: str | Sequence[str] | None = "c866e1a4f5b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "loan_due_edits",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("loan_id", sa.Integer(), nullable=False),
        sa.Column("at", sa.DateTime(), nullable=False),
        sa.Column("due_from", sa.DateTime(), nullable=True),
        sa.Column("due_to", sa.DateTime(), nullable=False),
        sa.Column("by_user_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["loan_id"], ["loans.id"], name="fk_loan_due_edits_loan_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["by_user_id"], ["users.id"], name="fk_loan_due_edits_by_user_id"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_loan_due_edits_loan_id"), "loan_due_edits", ["loan_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_loan_due_edits_loan_id"), table_name="loan_due_edits")
    op.drop_table("loan_due_edits")
