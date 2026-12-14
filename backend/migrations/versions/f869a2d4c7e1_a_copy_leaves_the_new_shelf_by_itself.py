"""A copy leaves the New shelf by itself

Revision ID: f869a2d4c7e1
Revises: f877a4c2e5b9
Create Date: 2026-12-11

`collections.moves_after_days` and `collections.moves_to_collection_id`: a copy
filed in the collection moves to the named one this many days after it was
added (ticket 869, Q350 and Q351). Null on every row here, which is off, so
nothing moves until an admin sets a pair. `models.Collection` says what each
holds and why the foreign key has no `ondelete`.

**The rebuild passes `sqlite_autoincrement`**, for `f848c3a1b5d7`'s reason:
SQLite reflection cannot see it, and a plain rebuild would give a deleted
collection's id to the next one made.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f869a2d4c7e1"
down_revision: str | Sequence[str] | None = "f877a4c2e5b9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FOREIGN_KEY = "fk_collections_moves_to_collection_id"
_TOGETHER = "ck_collections_moves_together"
_DAYS = "ck_collections_moves_after_days"
_ELSEWHERE = "ck_collections_moves_elsewhere"
#: Written out rather than read from `models`, for the reason `c9a5f27b3e41`
#: gives: a revision says what it installed on the day it ran.
_TOGETHER_CHECK = "(moves_after_days IS NULL) = (moves_to_collection_id IS NULL)"
_ELSEWHERE_CHECK = "moves_to_collection_id IS NULL OR moves_to_collection_id <> id"
_BOUNDS = "moves_after_days IS NULL OR (moves_after_days >= 1 AND moves_after_days <= 3650)"


def upgrade() -> None:
    with op.batch_alter_table("collections", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("moves_after_days", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("moves_to_collection_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(_FOREIGN_KEY, "collections", ["moves_to_collection_id"], ["id"])
        batch.create_check_constraint(_TOGETHER, _TOGETHER_CHECK)
        batch.create_check_constraint(_DAYS, _BOUNDS)
        batch.create_check_constraint(_ELSEWHERE, _ELSEWHERE_CHECK)


def downgrade() -> None:
    with op.batch_alter_table("collections", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_constraint(_ELSEWHERE, type_="check")
        batch.drop_constraint(_DAYS, type_="check")
        batch.drop_constraint(_TOGETHER, type_="check")
        batch.drop_constraint(_FOREIGN_KEY, type_="foreignkey")
        batch.drop_column("moves_to_collection_id")
        batch.drop_column("moves_after_days")
