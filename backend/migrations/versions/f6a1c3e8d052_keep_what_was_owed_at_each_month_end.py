"""Keep what was owed at each month end

Revision ID: f6a1c3e8d052
Revises: 0eaf66830619
Create Date: 2026-12-02

`balance_months`, the library statistics' fourth month end snapshot (design
section 3, phase A6): what patrons owed per currency and age band. `snapshots.py`
writes it and nothing deletes a row (owner, Q228).

**No backfill.** A month the ledger took before this revision keeps no row and
reads as nothing owed; the fee ledger itself reads any past instant back
exactly (`fees.outstanding_at`), which is what the money tab reads.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f6a1c3e8d052"
down_revision: str | Sequence[str] | None = "0eaf66830619"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "balance_months",
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("month", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("band", sa.String(length=20), nullable=False),
        sa.Column("owed_minor", sa.BigInteger(), nullable=False),
        sa.Column("fees", sa.Integer(), nullable=False),
        sa.CheckConstraint("month >= 1 AND month <= 12", name="ck_balance_months_month"),
        sa.CheckConstraint("owed_minor >= 0 AND fees >= 0", name="ck_balance_months_counts"),
        sa.PrimaryKeyConstraint("year", "month", "currency", "band"),
    )


def downgrade() -> None:
    op.drop_table("balance_months")
