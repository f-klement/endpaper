"""A loan lent past the limit keeps a trace

Revision ID: f841b6d2e4a9
Revises: e831b4c7d2f6
Create Date: 2026-11-30

`loans.lent_past_limit_by_user_id`, the admin who lent a loan past the
borrower's loan limit (ticket 841, phase 3). `models.Loan` says what it holds.
Nullable, so nothing existing is backfilled: no loan before this revision could
pass the limit.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f841b6d2e4a9"
down_revision: str | Sequence[str] | None = "e831b4c7d2f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("loans") as batch:
        batch.add_column(sa.Column("lent_past_limit_by_user_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_loans_lent_past_limit_by_user_id", "users", ["lent_past_limit_by_user_id"], ["id"]
        )


def downgrade() -> None:
    with op.batch_alter_table("loans") as batch:
        batch.drop_constraint("fk_loans_lent_past_limit_by_user_id", type_="foreignkey")
        batch.drop_column("lent_past_limit_by_user_id")
