"""A loan of a lendable file: who, from when, until when, and an early return.

Revision ID: e842d1b0c6a3
Revises: d842c0a7e1b5
Create Date: 2026-11-29

`digital_loans` holds one row per loan of a Book's file. A loan is active
while it is not returned and its end is still ahead, read against the clock,
so no column says expired. AUTOINCREMENT on SQLite, so no id is handed out
twice.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e842d1b0c6a3"
down_revision: str | Sequence[str] | None = "d842c0a7e1b5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "digital_loans",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("book_id", sa.Integer(), nullable=False),
        sa.Column("borrower_user_id", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("ends_at", sa.DateTime(), nullable=False),
        sa.Column("given_back_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(
            "ends_at > started_at AND (given_back_at IS NULL OR given_back_at >= started_at)",
            name="ck_digital_loans_period",
        ),
        sa.ForeignKeyConstraint(["book_id"], ["books.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["borrower_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_digital_loans_book_id"), "digital_loans", ["book_id"])
    op.create_index(op.f("ix_digital_loans_borrower_user_id"), "digital_loans", ["borrower_user_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_digital_loans_borrower_user_id"), table_name="digital_loans")
    op.drop_index(op.f("ix_digital_loans_book_id"), table_name="digital_loans")
    op.drop_table("digital_loans")
