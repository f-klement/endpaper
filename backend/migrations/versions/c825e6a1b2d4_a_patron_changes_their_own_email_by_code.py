"""A patron changes their own email address by a code mailed to the new one.

Revision ID: c825e6a1b2d4
Revises: b825d1f4a6c3
Create Date: 2026-12-06

Ticket 825 phase 26. `patron_accounts` gains the address waiting for its code,
a keyed digest of that code and when it stops working. Only a patron with an
account changes their own address, so the account row carries it, and
`patrons.forget_accounts` and the backup already carry that row. Every column
is nullable and every row starts with none, so there is nothing to backfill.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c825e6a1b2d4"
down_revision: str | Sequence[str] | None = "b825d1f4a6c3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_ADDRESS = 320
_DIGEST_HEX = 64


def upgrade() -> None:
    with op.batch_alter_table("patron_accounts", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("pending_email", sa.String(length=_ADDRESS), nullable=True))
        batch.add_column(sa.Column("pending_email_digest", sa.String(length=_DIGEST_HEX), nullable=True))
        batch.add_column(sa.Column("pending_email_expires_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("patron_accounts", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("pending_email_expires_at")
        batch.drop_column("pending_email_digest")
        batch.drop_column("pending_email")
