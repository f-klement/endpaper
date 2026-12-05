"""A patron signs in

Revision ID: c826b3d1e7a5
Revises: e841a3c9b2d7
Create Date: 2026-11-29

`patron_sessions` is one signed in patron and `patron_sign_in_failures` the
counts that rest and hold a name. `models.PatronSession` and
`models.PatronSignInFailure` say why each column is there. Two new tables and
nothing existing changes, so no batch mode and nothing to backfill.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c826b3d1e7a5"
down_revision: str | Sequence[str] | None = "e841a3c9b2d7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_KEY = 69


def upgrade() -> None:
    op.create_table(
        "patron_sessions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("device_id", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=False),
        sa.Column("ended_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["account_id"], ["patron_accounts.id"]),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_patron_sessions_account_id"), "patron_sessions", ["account_id"], unique=False)
    op.create_table(
        "patron_sign_in_failures",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=_KEY), nullable=False),
        sa.Column("in_a_row", sa.Integer(), server_default="0", nullable=False),
        sa.Column("since_success", sa.Integer(), server_default="0", nullable=False),
        sa.Column("resting_until", sa.DateTime(), nullable=True),
        sa.Column("held_at", sa.DateTime(), nullable=True),
        sa.Column("window_started_at", sa.DateTime(), nullable=True),
        sa.Column("in_window", sa.Integer(), server_default="0", nullable=False),
        sa.Column("window_paged", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("last_failed_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key"),
    )


def downgrade() -> None:
    op.drop_table("patron_sign_in_failures")
    op.drop_index(op.f("ix_patron_sessions_account_id"), table_name="patron_sessions")
    op.drop_table("patron_sessions")
