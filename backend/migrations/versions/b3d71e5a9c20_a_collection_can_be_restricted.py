"""A collection can be restricted.

Revision ID: b3d71e5a9c20
Revises: 262cc5ac8939
Create Date: 2026-11-28

`collections.access` gains `restricted`, a collection seen by admins only
(ticket 824 phase 2, owner Q14). The CHECK widens; no row changes, so every
collection reads as it did and every query answers as before. A batch rebuild
of `collections` only, a small table.

**Downgrade refuses while any collection is restricted**, naming the remedy.
Narrowing the CHECK would fail on such a row anyway, and dropping it to let
the row through would leave a value the older code reads as open: every
member would then see the library's private shelf.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b3d71e5a9c20"
down_revision: str | Sequence[str] | None = "262cc5ac8939"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than built from `enums.CollectionAccess`, for the reason
#: `c9a5f27b3e41` gives: a revision says what it installed on the day it ran.
_WIDE = "access IN ('open', 'reserved', 'restricted')"
_NARROW = "access IN ('open', 'reserved')"

_CONSTRAINT = "ck_collections_access"


def _replace_check(check: str) -> None:
    with op.batch_alter_table("collections") as batch:
        batch.drop_constraint(_CONSTRAINT, type_="check")
        batch.create_check_constraint(_CONSTRAINT, sa.text(check))


def upgrade() -> None:
    _replace_check(_WIDE)


def downgrade() -> None:
    count = sa.text("SELECT COUNT(*) FROM collections WHERE access = 'restricted'")
    restricted = op.get_bind().execute(count)
    if restricted.scalar_one():
        raise RuntimeError(
            "A collection is marked restricted, and the revision before this one would show it to "
            "every member. Mark each restricted collection open or reserved first, then downgrade."
        )
    _replace_check(_NARROW)
