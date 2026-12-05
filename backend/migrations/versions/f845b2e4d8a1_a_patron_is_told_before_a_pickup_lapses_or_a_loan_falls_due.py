"""A patron is told before a pickup lapses or a loan falls due

Revision ID: f845b2e4d8a1
Revises: c824d4a1b7e9
Create Date: 2026-12-03

`pickups.lapsing_notified_at` and `loans.due_soon_notified_at` (ticket 845
phases 2 and 3): when the lapsing notice and the due soon notice reached the
patron, or null while they have not. `notifications.lapsing_for_patrons` and
`notifications.due_soon_for_patrons` read them, so each is mailed once and a
failed mail is tried again on the next run.

**Left null on every existing row**, as `f845a1d3c7e2` left the ready stamp:
both notices are off by default, and a library that turns one on is mailing
the rows inside the lead from then on, which is what the switch says.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f845b2e4d8a1"
down_revision: str | Sequence[str] | None = "c824d4a1b7e9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("pickups", table_kwargs={"sqlite_autoincrement": True}) as batch_op:
        batch_op.add_column(sa.Column("lapsing_notified_at", sa.DateTime(), nullable=True))
    with op.batch_alter_table("loans") as batch_op:
        batch_op.add_column(sa.Column("due_soon_notified_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("loans") as batch_op:
        batch_op.drop_column("due_soon_notified_at")
    with op.batch_alter_table("pickups", table_kwargs={"sqlite_autoincrement": True}) as batch_op:
        batch_op.drop_column("lapsing_notified_at")
