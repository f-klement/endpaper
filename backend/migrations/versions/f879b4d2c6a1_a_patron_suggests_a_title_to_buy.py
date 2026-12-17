"""A patron suggests a title for the library to buy

Revision ID: f879b4d2c6a1
Revises: f884b3d5a7c1
Create Date: 2026-12-17

`purchase_suggestions` holds a signed in patron's suggestion of a title to buy
and the state staff set on it (ticket 879, Q401). `models.PurchaseSuggestion`
says why each column is there; a new table, so there is nothing to backfill.
The downgrade drops the rows with the table: the revision before kept none.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f879b4d2c6a1"
down_revision: str | Sequence[str] | None = "f884b3d5a7c1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than built from `enums.SuggestionState`, for the reason
#: `c9a5f27b3e41` gives: a revision says what it installed on the day it ran.
_STATE = "state IN ('suggested', 'accepted', 'ordered', 'declined')"
# Frozen here rather than imported, so the revision stays what it installed.
_TITLE = 500
_AUTHOR = 500
_NOTE = 1000


def upgrade() -> None:
    op.create_table(
        "purchase_suggestions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("patron_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=_TITLE), nullable=False),
        sa.Column("author", sa.String(length=_AUTHOR), nullable=True),
        sa.Column("note", sa.String(length=_NOTE), nullable=True),
        sa.Column("state", sa.String(length=20), server_default="suggested", nullable=False),
        sa.Column("suggested_at", sa.DateTime(), nullable=False),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(_STATE, name="ck_purchase_suggestions_state"),
        sa.ForeignKeyConstraint(
            ["patron_id"], ["patrons.id"], name="fk_purchase_suggestions_patron_id", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_purchase_suggestions_patron_id"), "purchase_suggestions", ["patron_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_purchase_suggestions_patron_id"), table_name="purchase_suggestions")
    op.drop_table("purchase_suggestions")
