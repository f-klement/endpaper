"""A patron subscribes to their due dates

Revision ID: a8812decbe34
Revises: f868b1d3e5a7
Create Date: 2026-12-14

Ticket 881. `patron_accounts` gains the digest of the secret in the address of
the patron's due dates feed, unique so the feed finds its account in one
indexed read. Nullable and null on every row, so there is nothing to backfill.

**The batch keeps `AUTOINCREMENT`** through `table_kwargs`, as `c825e6a1b2d4`
does on this table: on SQLite each batch rebuilds it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a8812decbe34"
down_revision: str | Sequence[str] | None = "f868b1d3e5a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_DIGEST_HEX = 64


def upgrade() -> None:
    with op.batch_alter_table("patron_accounts", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("due_feed_digest", sa.String(length=_DIGEST_HEX), nullable=True))
        batch.create_index("uq_patron_accounts_due_feed_digest", ["due_feed_digest"], unique=True)


def downgrade() -> None:
    with op.batch_alter_table("patron_accounts", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_index("uq_patron_accounts_due_feed_digest")
        batch.drop_column("due_feed_digest")
