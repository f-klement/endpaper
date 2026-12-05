"""A collection can ask for an admin's approval.

Revision ID: a7c2e5f19b84
Revises: e830f2c6b9a3
Create Date: 2026-11-29

`collections.access` gains `approval`, a collection every member sees whose
copies only an admin lends (ticket 824 phase 3, owner Q71). The CHECK widens;
no row changes, so every collection reads as it did. A batch rebuild of
`collections` only, a small table.

**The rebuild passes `sqlite_autoincrement`**, which SQLite reflection cannot
see: without it the rebuild drops the `AUTOINCREMENT` `c831d5e2a9f4` added, and
a deleted collection's id, with its overdue rule history, is handed out again.

**Downgrade refuses while any collection asks for approval**, naming the
remedy: the narrower CHECK would refuse such a row, and the revision before
this one has no rule that keeps a member from lending it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7c2e5f19b84"
down_revision: str | Sequence[str] | None = "e830f2c6b9a3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than built from `enums.CollectionAccess`, for the reason
#: `c9a5f27b3e41` gives: a revision says what it installed on the day it ran.
_WIDE = "access IN ('open', 'reserved', 'restricted', 'approval')"
_NARROW = "access IN ('open', 'reserved', 'restricted')"

_CONSTRAINT = "ck_collections_access"


def _replace_check(check: str) -> None:
    with op.batch_alter_table("collections", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_constraint(_CONSTRAINT, type_="check")
        batch.create_check_constraint(_CONSTRAINT, sa.text(check))


def upgrade() -> None:
    _replace_check(_WIDE)


def downgrade() -> None:
    count = sa.text("SELECT COUNT(*) FROM collections WHERE access = 'approval'")
    if op.get_bind().execute(count).scalar_one():
        raise RuntimeError(
            "A collection asks for an admin's approval, and the revision before this one would let "
            "any member lend from it. Mark each such collection open, reserved or restricted first, "
            "then downgrade."
        )
    _replace_check(_NARROW)
