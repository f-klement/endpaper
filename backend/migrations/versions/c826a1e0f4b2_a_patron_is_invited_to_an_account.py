"""A patron is invited to an account of their own

Revision ID: c826a1e0f4b2
Revises: e8a4c27d1f63
Create Date: 2026-11-27

`patron_accounts` is a patron's own sign in and `patron_codes` the one time
codes the desk hands them. `models.PatronAccount` and `models.PatronCode` say
why each column is there. Nothing existing changes: nobody has an account until
the desk invites them, so there is nothing to backfill.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c826a1e0f4b2"
down_revision: str | Sequence[str] | None = "e8a4c27d1f63"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_USERNAME = 32


def upgrade() -> None:
    op.create_table(
        "patron_accounts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("patron_id", sa.Integer(), nullable=False),
        sa.Column("username", sa.String(length=_USERNAME), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("password_set_at", sa.DateTime(), nullable=False),
        sa.Column("password_set_via", sa.String(length=8), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("last_sign_in_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(
            "password_set_via IN ('invite', 'mail', 'desk', 'self')", name="ck_patron_accounts_set_via"
        ),
        sa.ForeignKeyConstraint(["patron_id"], ["patrons.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("patron_id"),
        sa.UniqueConstraint("username"),
        sqlite_autoincrement=True,
    )
    op.create_table(
        "patron_codes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("patron_id", sa.Integer(), nullable=False),
        sa.Column("purpose", sa.String(length=8), nullable=False),
        sa.Column("code_digest", sa.String(length=64), nullable=False),
        sa.Column("delivery", sa.String(length=8), nullable=False),
        sa.Column("issued_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint("purpose IN ('invite', 'reset')", name="ck_patron_codes_purpose"),
        sa.CheckConstraint("delivery IN ('mail', 'slip')", name="ck_patron_codes_delivery"),
        sa.ForeignKeyConstraint(["patron_id"], ["patrons.id"]),
        sa.ForeignKeyConstraint(["issued_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code_digest"),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_patron_codes_patron_id"), "patron_codes", ["patron_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_patron_codes_patron_id"), table_name="patron_codes")
    op.drop_table("patron_codes")
    op.drop_table("patron_accounts")
