"""A patron is told a pickup is ready

Revision ID: f845a1d3c7e2
Revises: f6a1c3e8d052
Create Date: 2026-12-02

`pickups.patron_notified_at` (ticket 845): when the ready notice reached the
patron the copy is put aside for, or null while it has not.
`notifications.ready_for_patrons` reads it, so a ready pickup is mailed once
and a failed mail is tried again on the next run.

**Left null on every existing row**, so a copy already on the counter when
this runs is mailed on the first run after it, as the patron would have been
had the notice existed when it was made ready.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f845a1d3c7e2"
down_revision: str | Sequence[str] | None = "f6a1c3e8d052"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("pickups", table_kwargs={"sqlite_autoincrement": True}) as batch_op:
        batch_op.add_column(sa.Column("patron_notified_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("pickups", table_kwargs={"sqlite_autoincrement": True}) as batch_op:
        batch_op.drop_column("patron_notified_at")
