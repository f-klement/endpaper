"""A shelf read in the building

Revision ID: f848c3a1b5d7
Revises: b3a7c5e91d24
Create Date: 2026-12-01

`collections.access` gains `reading_room`, a shelf whose copies are lent for
the day inside the building (ticket 848 phase 3, owner Q195), and
`loans.in_building` marks such a loan, false on every existing row. A batch
rebuild of `collections`, a small table, and one of `loans`.

**The `collections` rebuild passes `sqlite_autoincrement`**, which SQLite
reflection cannot see: without it the rebuild drops the `AUTOINCREMENT`
`c831d5e2a9f4` added, and a deleted collection's id is handed out again.

**Downgrade writes `reading_room` back as `reserved`**, the nearest mark before
this revision: not lent in the ordinary course. Refusing instead would hold a
library's downgrade on a shelf it can mark again by hand afterwards.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f848c3a1b5d7"
down_revision: str | Sequence[str] | None = "b3a7c5e91d24"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than built from `enums.CollectionAccess`, for the reason
#: `c9a5f27b3e41` gives: a revision says what it installed on the day it ran.
_WIDE = "access IN ('open', 'reserved', 'restricted', 'approval', 'reading_room')"
_NARROW = "access IN ('open', 'reserved', 'restricted', 'approval')"

_CONSTRAINT = "ck_collections_access"


def _replace_check(check: str) -> None:
    with op.batch_alter_table("collections", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_constraint(_CONSTRAINT, type_="check")
        batch.create_check_constraint(_CONSTRAINT, sa.text(check))


def upgrade() -> None:
    _replace_check(_WIDE)
    with op.batch_alter_table("loans") as batch:
        batch.add_column(sa.Column("in_building", sa.Boolean(), server_default="0", nullable=False))


def downgrade() -> None:
    with op.batch_alter_table("loans") as batch:
        batch.drop_column("in_building")
    op.execute("UPDATE collections SET access = 'reserved' WHERE access = 'reading_room'")
    _replace_check(_NARROW)
