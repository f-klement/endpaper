"""An LCP licence is polled until it closes, and a surplus one is kept to revoke.

Revision ID: c842d5e8a2b6
Revises: a8c4d2f19e06
Create Date: 2026-12-06

Ticket 842 L4, experimental. `digital_loans` gains when its licence was known
closed at the server, so the hourly poll stops reading it; `lcp_surplus_licences`
holds a licence issued for a loan that kept another, whose revoke failed. The
column is nullable and every row starts with none: a licence issued before this
revision is polled until it closes, which is what it needs. One column, so
SQLite adds it without rebuilding the table.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c842d5e8a2b6"
down_revision: str | Sequence[str] | None = "a8c4d2f19e06"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_LICENCE_ID = 128


def upgrade() -> None:
    with op.batch_alter_table("digital_loans", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("lcp_licence_closed_at", sa.DateTime(), nullable=True))
    op.create_table(
        "lcp_surplus_licences",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("digital_loan_id", sa.Integer(), nullable=False),
        sa.Column("licence_id", sa.String(length=_LICENCE_ID), nullable=False),
        sa.ForeignKeyConstraint(["digital_loan_id"], ["digital_loans.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("licence_id"),
    )
    op.create_index(
        op.f("ix_lcp_surplus_licences_digital_loan_id"), "lcp_surplus_licences", ["digital_loan_id"]
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_lcp_surplus_licences_digital_loan_id"), table_name="lcp_surplus_licences")
    op.drop_table("lcp_surplus_licences")
    with op.batch_alter_table("digital_loans", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("lcp_licence_closed_at")
