"""The scheduled report mail switches, one per report, on each account (ticket 908).

Revision ID: f3a9c1e07b52
Revises: c825e6a1b2d4

Three booleans on `users`, off for every row (owner, Q222): an admin opts in.
The batch context is for the downgrade, which drops them, on SQLite.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f3a9c1e07b52"
down_revision: str | None = "c825e6a1b2d4"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

_COLUMNS = ("report_monthly", "report_weekly", "report_yearly")


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        for name in _COLUMNS:
            batch_op.add_column(sa.Column(name, sa.Boolean(), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        for name in reversed(_COLUMNS):
            batch_op.drop_column(name)
