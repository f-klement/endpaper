"""A message log per patron

Revision ID: f891b2d4c6a8
Revises: f869a2d4c7e1
Create Date: 2026-12-12

`patron_messages` holds which mail the mail server accepted for which
patron, and when, for the staff record (ticket 891). `models.PatronMessage`
says why it holds nothing else; a new table, so there is nothing to backfill.
The downgrade drops the rows with the table: the revision before logged none.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f891b2d4c6a8"
down_revision: str | Sequence[str] | None = "f869a2d4c7e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than built from `enums.PatronMessageKind`, for the reason
#: `c9a5f27b3e41` gives: a revision says what it installed on the day it ran.
_KIND = (
    "kind IN ('patron_mail', 'pickup_ready', 'pickup_lapsing', 'due_soon', 'expiry', 'contact_changed', "
    "'email_changed', 'email_code', 'invite_code', 'reset_code', 'password_changed', 'typed_request')"
)


def upgrade() -> None:
    op.create_table(
        "patron_messages",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("patron_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("sent_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(_KIND, name="ck_patron_messages_kind"),
        sa.ForeignKeyConstraint(["patron_id"], ["patrons.id"]),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_patron_messages_patron_id"), "patron_messages", ["patron_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_patron_messages_patron_id"), table_name="patron_messages")
    op.drop_table("patron_messages")
