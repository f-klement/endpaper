"""A copy can be withdrawn.

Revision ID: 3c7e1a9d5b20
Revises: e8c4b19a2f6d
Create Date: 2026-11-26

`ck_books_ownership` gains `withdrawn`: a copy the library held and has taken
out of stock (ticket 26, owner Q2). `books.condition` gains `damaged` in the
same change and needs no revision, since that column is a `DegradingEnum` with
no CHECK.

Downgrade writes every withdrawn copy back as `not_owned`, the nearest answer
the narrower list has, and every damaged one as `poor`, before narrowing:
narrowing a CHECK over rows that violate it fails on a real database, and the
condition would read as no condition at all once the enum no longer knows it.
A rebuild refused after the updates leaves the rows rewritten, which a
second run of the downgrade repeats harmlessly.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "3c7e1a9d5b20"
down_revision: str | Sequence[str] | None = "e8c4b19a2f6d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than built from `enums.OwnershipStatus`, for the reason
#: `c9a5f27b3e41` gives: a revision says what it installed on the day it ran.
_BEFORE = "ownership IN ('owned', 'not_owned', 'unknown')"
_AFTER = "ownership IN ('owned', 'not_owned', 'unknown', 'withdrawn')"

_CONSTRAINT = "ck_books_ownership"


def _swap(wanted: str) -> None:
    # Rebuilt on SQLite, so the keyword is passed: reflection cannot see it,
    # and a rebuild without it reuses deleted Book ids.
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_constraint(_CONSTRAINT, type_="check")
        batch.create_check_constraint(_CONSTRAINT, sa.text(wanted))


def upgrade() -> None:
    _swap(_AFTER)


def downgrade() -> None:
    op.execute(sa.text("UPDATE books SET ownership = 'not_owned' WHERE ownership = 'withdrawn'"))
    op.execute(sa.text("UPDATE books SET condition = 'poor' WHERE condition = 'damaged'"))
    _swap(_BEFORE)
