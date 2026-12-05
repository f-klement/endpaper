"""A lost copy leaves the shelf, and a lost loan says so.

Revision ID: f844a1c0d2b7
Revises: d843b6e1a7c4
Create Date: 2026-11-30

`ck_books_ownership` gains `lost`: a copy that left the shelf without the
library choosing it (ticket 844, owner Q182). `loans` gains `lost_at` and
`lost_by_user_id`: a loan declared lost is closed by `returned_at`, which every
open reader already reads, and `lost_at` is what tells that close from a return.

Downgrade writes every lost copy back as `withdrawn`, the nearest answer the
narrower list has, before narrowing, for the reason `3c7e1a9d5b20` gives. A
lost loan keeps its `returned_at`, so it reads as a return afterwards.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f844a1c0d2b7"
down_revision: str | Sequence[str] | None = "d843b6e1a7c4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than built from `enums.OwnershipStatus`, for the reason
#: `c9a5f27b3e41` gives: a revision says what it installed on the day it ran.
_BEFORE = "ownership IN ('owned', 'not_owned', 'unknown', 'withdrawn')"
_AFTER = "ownership IN ('owned', 'not_owned', 'unknown', 'withdrawn', 'lost')"

_CONSTRAINT = "ck_books_ownership"
_LOST_BY = "fk_loans_lost_by_user_id"


def _swap(wanted: str) -> None:
    # Rebuilt on SQLite, so the keyword is passed: reflection cannot see it,
    # and a rebuild without it reuses deleted Book ids.
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_constraint(_CONSTRAINT, type_="check")
        batch.create_check_constraint(_CONSTRAINT, sa.text(wanted))


def upgrade() -> None:
    _swap(_AFTER)
    with op.batch_alter_table("loans") as batch:
        batch.add_column(sa.Column("lost_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("lost_by_user_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(_LOST_BY, "users", ["lost_by_user_id"], ["id"])


def downgrade() -> None:
    with op.batch_alter_table("loans") as batch:
        batch.drop_constraint(_LOST_BY, type_="foreignkey")
        batch.drop_column("lost_by_user_id")
        batch.drop_column("lost_at")
    op.execute(sa.text("UPDATE books SET ownership = 'withdrawn' WHERE ownership = 'lost'"))
    _swap(_BEFORE)
