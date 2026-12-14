"""A patron's private list

Revision ID: f886c4a2e7b1
Revises: f870c7e2a9b4
Create Date: 2026-12-13

`patron_list_entries` holds the titles a patron keeps on their own list
(ticket 886); `models.PatronListEntry` says whose it is. A new table, so there
is nothing to backfill. The downgrade drops the rows with the table: the
revision before kept no list.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f886c4a2e7b1"
down_revision: str | Sequence[str] | None = "f870c7e2a9b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "patron_list_entries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("patron_id", sa.Integer(), nullable=False),
        sa.Column("instance_id", sa.Integer(), nullable=False),
        sa.Column("added_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["patron_id"], ["patrons.id"]),
        sa.ForeignKeyConstraint(
            ["instance_id"], ["instances.id"], name="fk_patron_list_entries_instance_id", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("patron_id", "instance_id", name="uq_patron_list_entries_patron_instance"),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_patron_list_entries_instance_id"), "patron_list_entries", ["instance_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_patron_list_entries_instance_id"), table_name="patron_list_entries")
    op.drop_table("patron_list_entries")
