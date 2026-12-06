"""The library words its own mail

Revision ID: e920a3c5d7f1
Revises: f841c5a2d9e7
Create Date: 2026-12-05

`mail_text_overrides` holds an admin's wording for a `mail_text` key in one
language (ticket 920). `models.MailTextOverride` says why each column is there;
nothing existing changes, so there is nothing to backfill. The downgrade drops
the library's wording with the table: the revision before sends the shipped
text everywhere, which is what an empty table sends too.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e920a3c5d7f1"
down_revision: str | Sequence[str] | None = "f841c5a2d9e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_LOCALE = 8
_KEY = 64


def upgrade() -> None:
    op.create_table(
        "mail_text_overrides",
        sa.Column("locale", sa.String(length=_LOCALE), nullable=False),
        sa.Column("key", sa.String(length=_KEY), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("shipped", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by_user_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"],
            ["users.id"],
            name="fk_mail_text_overrides_updated_by_user_id",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("locale", "key"),
    )


def downgrade() -> None:
    op.drop_table("mail_text_overrides")
