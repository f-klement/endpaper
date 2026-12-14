"""A patron reports a problem with a record

Revision ID: f887c2a5e1d3
Revises: f886c4a2e7b1
Create Date: 2026-12-13

`record_reports` holds a signed in patron's report of a problem with a
catalogue record until staff mark it done (ticket 887). `models.RecordReport`
says why each column is there; a new table, so there is nothing to backfill.
The downgrade drops the rows with the table: the revision before kept none.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f887c2a5e1d3"
down_revision: str | Sequence[str] | None = "f886c4a2e7b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "record_reports",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("book_id", sa.Integer(), nullable=False),
        sa.Column("patron_id", sa.Integer(), nullable=False),
        sa.Column("body", sa.String(length=1000), nullable=False),
        sa.Column("reported_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["book_id"], ["books.id"], name="fk_record_reports_book_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["patron_id"], ["patrons.id"], name="fk_record_reports_patron_id", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_record_reports_book_id"), "record_reports", ["book_id"])
    op.create_index(op.f("ix_record_reports_patron_id"), "record_reports", ["patron_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_record_reports_patron_id"), table_name="record_reports")
    op.drop_index(op.f("ix_record_reports_book_id"), table_name="record_reports")
    op.drop_table("record_reports")
