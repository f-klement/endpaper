"""A loan carries its LCP licence, and a member their LCP passphrase.

Revision ID: b842f3a7c1d9
Revises: e920a3c5d7f1
Create Date: 2026-12-06

Ticket 842 L3, experimental. `users` gains the opaque id a licence names a
member by, the digest of the member's LCP passphrase and its hint (owner,
Q166); `digital_loans` gains the id of the licence issued for the loan and the
document itself. Every column is nullable and every row starts with none, so
there is nothing to backfill. Columns and unique indexes only, so SQLite adds
them without rebuilding either table. The downgrade drops them: a licence
already issued stays with the library's License Server.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b842f3a7c1d9"
down_revision: str | Sequence[str] | None = "e920a3c5d7f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_MEMBER_ID = 36
_DIGEST_HEX = 64
_HINT = 200
_LICENCE_ID = 128


def upgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("lcp_member_id", sa.String(length=_MEMBER_ID), nullable=True))
        batch.add_column(sa.Column("lcp_passphrase_digest", sa.String(length=_DIGEST_HEX), nullable=True))
        batch.add_column(sa.Column("lcp_passphrase_hint", sa.String(length=_HINT), nullable=True))
    op.create_index("ix_users_lcp_member_id", "users", ["lcp_member_id"], unique=True)
    with op.batch_alter_table("digital_loans", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("lcp_licence_id", sa.String(length=_LICENCE_ID), nullable=True))
        batch.add_column(sa.Column("lcp_licence", sa.Text(), nullable=True))
    op.create_index("ix_digital_loans_lcp_licence_id", "digital_loans", ["lcp_licence_id"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_digital_loans_lcp_licence_id", table_name="digital_loans")
    with op.batch_alter_table("digital_loans", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("lcp_licence")
        batch.drop_column("lcp_licence_id")
    op.drop_index("ix_users_lcp_member_id", table_name="users")
    with op.batch_alter_table("users") as batch:
        batch.drop_column("lcp_passphrase_hint")
        batch.drop_column("lcp_passphrase_digest")
        batch.drop_column("lcp_member_id")
