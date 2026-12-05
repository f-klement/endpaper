"""A patron may say it came back

Revision ID: e844b2d6f1a3
Revises: c825b7e2d4a6
Create Date: 2026-12-02

`loans` gains `claimed_returned_at` and `claimed_by_user_id`: a patron's word
that a loan came back, recorded by an admin, which keeps the loan open and stops
the chase and the overdue count at its date (ticket 844, owner Q189).

Two checks join it. `ck_loans_whole_claim`: both claim columns or neither.
`ck_loans_lost_is_closed`: a lost loan carries its `returned_at`, which
`lending.close_as_lost` has always written, so no existing row fails it.

Downgrade drops both checks and both columns: a claim was only a pause in the
chase, and the loan it paused stays open and overdue.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e844b2d6f1a3"
down_revision: str | Sequence[str] | None = "c825b7e2d4a6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than imported from `models`, for the reason
#: `c9a5f27b3e41` gives: a revision says what it installed on the day it ran.
_LOST_IS_CLOSED = "lost_at IS NULL OR returned_at IS NOT NULL"
_WHOLE_CLAIM = "(claimed_returned_at IS NULL) = (claimed_by_user_id IS NULL)"

_CLAIMED_BY = "fk_loans_claimed_by_user_id"


def upgrade() -> None:
    with op.batch_alter_table("loans") as batch:
        batch.add_column(sa.Column("claimed_returned_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("claimed_by_user_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(_CLAIMED_BY, "users", ["claimed_by_user_id"], ["id"])
        batch.create_check_constraint("ck_loans_whole_claim", sa.text(_WHOLE_CLAIM))
        batch.create_check_constraint("ck_loans_lost_is_closed", sa.text(_LOST_IS_CLOSED))


def downgrade() -> None:
    with op.batch_alter_table("loans") as batch:
        batch.drop_constraint("ck_loans_lost_is_closed", type_="check")
        batch.drop_constraint("ck_loans_whole_claim", type_="check")
        batch.drop_constraint(_CLAIMED_BY, type_="foreignkey")
        batch.drop_column("claimed_by_user_id")
        batch.drop_column("claimed_returned_at")
