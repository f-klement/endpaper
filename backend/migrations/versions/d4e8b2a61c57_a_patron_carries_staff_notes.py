"""A patron carries staff notes

Revision ID: d4e8b2a61c57
Revises: a842e6d2c4f1
Create Date: 2026-11-30

`patron_notes` holds what staff wrote about a patron at the desk (Q133).
`models.PatronNote` says why each column is there; nothing existing changes, so
there is nothing to backfill.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4e8b2a61c57"
down_revision: str | Sequence[str] | None = "a842e6d2c4f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_BODY = 2000


def upgrade() -> None:
    op.create_table(
        "patron_notes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("patron_id", sa.Integer(), nullable=False),
        sa.Column("body", sa.String(length=_BODY), nullable=False),
        sa.Column("written_by_user_id", sa.Integer(), nullable=False),
        sa.Column("written_at", sa.DateTime(), nullable=False),
        sa.Column("edited_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["patron_id"], ["patrons.id"], name="fk_patron_notes_patron_id"),
        sa.ForeignKeyConstraint(
            ["written_by_user_id"], ["users.id"], name="fk_patron_notes_written_by_user_id"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_patron_notes_patron_id", "patron_notes", ["patron_id"])


def downgrade() -> None:
    op.drop_index("ix_patron_notes_patron_id", table_name="patron_notes")
    op.drop_table("patron_notes")
