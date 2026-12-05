"""Index when a loan was issued

Revision ID: a2356bc99f9c
Revises: 2640d3b6fcb5
Create Date: 2026-12-01

`ix_loans_loaned_at`, for the library's statistics (ticket 899, design section
9): the overview counts the loans issued in a period and in the one set beside
it, over the library's shelf and its trash, so four range reads on `loaned_at`
per page view, each a scan of every loan kept without this.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "a2356bc99f9c"
down_revision: str | Sequence[str] | None = "2640d3b6fcb5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index("ix_loans_loaned_at", "loans", ["loaned_at"])


def downgrade() -> None:
    op.drop_index("ix_loans_loaned_at", table_name="loans")
