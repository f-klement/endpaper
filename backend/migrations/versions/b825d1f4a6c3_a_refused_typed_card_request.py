"""A typed card request refused, kept for its holder

Revision ID: b825d1f4a6c3
Revises: c842d5e8a2b6
Create Date: 2026-12-06

`refused_requests` holds a card typed at a Lectern that filed nothing, for its
holder's My card and their record (ticket 825, Q291). `models.RefusedRequest`
says why each column is there; a new table, so there is nothing to backfill.
The downgrade drops the rows with the table: the revision before kept no
refusal, and the holder was mailed each one.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b825d1f4a6c3"
down_revision: str | Sequence[str] | None = "c842d5e8a2b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than built from `enums.RefusedRequestReason`, for the
#: reason `c9a5f27b3e41` gives: a revision says what it installed on the day it ran.
_REASON = (
    "reason IN ('card_expired', 'fee_blocked', 'already_has_it', 'request_limit', "
    "'already_requested', 'not_holdable', 'no_copy_in')"
)
# Frozen here rather than imported, so the revision stays what it installed.
_TITLE = 500


def upgrade() -> None:
    op.create_table(
        "refused_requests",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("patron_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=_TITLE), nullable=False),
        sa.Column("reason", sa.String(length=20), nullable=False),
        sa.Column("refused_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(_REASON, name="ck_refused_requests_reason"),
        sa.ForeignKeyConstraint(["patron_id"], ["patrons.id"]),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_refused_requests_patron_id"), "refused_requests", ["patron_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_refused_requests_patron_id"), table_name="refused_requests")
    op.drop_table("refused_requests")
