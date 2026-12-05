"""A member asks an admin to lend a copy on an approval shelf.

Revision ID: b3e8d1a6f2c7
Revises: a7c2e5f19b84
Create Date: 2026-11-29

`loan_requests`, one row per member's lend of a copy on an approval shelf
(ticket 824 phase 3, owner Q90 to Q95): the borrower and due date as asked,
and who closed it. A new table only, so no batch rebuild of any existing one.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b3e8d1a6f2c7"
down_revision: str | Sequence[str] | None = "a7c2e5f19b84"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than built from `enums.LoanRequestStatus`, for the reason
#: `c9a5f27b3e41` gives: a revision says what it installed on the day it ran.
_STATUS = "status IN ('pending', 'approved', 'declined', 'cancelled')"
_DECISION = (
    "(status = 'pending') = (decided_at IS NULL) AND (status = 'pending') = (decided_by_user_id IS NULL)"
)
_ONE_BORROWER = (
    "(CASE WHEN loaned_to_user_id IS NULL THEN 0 ELSE 1 END "
    "+ CASE WHEN loaned_to_patron_id IS NULL THEN 0 ELSE 1 END "
    "+ CASE WHEN loaned_to_name IS NULL THEN 0 ELSE 1 END) = 1"
)
_INDEXED = ("id", "book_id", "requested_by_user_id", "loaned_to_patron_id")


def upgrade() -> None:
    op.create_table(
        "loan_requests",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("book_id", sa.Integer(), nullable=False),
        sa.Column("requested_by_user_id", sa.Integer(), nullable=False),
        sa.Column("loaned_to_user_id", sa.Integer(), nullable=True),
        sa.Column("loaned_to_name", sa.String(length=120), nullable=True),
        sa.Column("loaned_to_patron_id", sa.Integer(), nullable=True),
        sa.Column("due_at", sa.DateTime(), nullable=True),
        sa.Column("requested_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="pending", nullable=False),
        sa.Column("decided_by_user_id", sa.Integer(), nullable=True),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(_STATUS, name="ck_loan_requests_status"),
        sa.CheckConstraint(_DECISION, name="ck_loan_requests_decision"),
        sa.CheckConstraint(_ONE_BORROWER, name="ck_loan_requests_one_borrower"),
        sa.ForeignKeyConstraint(["book_id"], ["books.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["loaned_to_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["loaned_to_patron_id"], ["patrons.id"]),
        sa.ForeignKeyConstraint(["decided_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in _INDEXED:
        op.create_index(op.f(f"ix_loan_requests_{column}"), "loan_requests", [column])


def downgrade() -> None:
    for column in reversed(_INDEXED):
        op.drop_index(op.f(f"ix_loan_requests_{column}"), table_name="loan_requests")
    op.drop_table("loan_requests")
