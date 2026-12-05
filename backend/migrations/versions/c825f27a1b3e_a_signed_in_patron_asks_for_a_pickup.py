"""A signed in patron asks for a pickup.

Revision ID: c825f27a1b3e
Revises: d4e8b2a61c57
Create Date: 2026-11-30

`pickups.source` gains `patron`, a pickup a signed in patron asked for, at
home or at a Lectern (ticket 825 phase 27, owner Q33 and Q51). The CHECK
widens; no row changes. A batch rebuild of `pickups`, which keeps
`sqlite_autoincrement` only when told, since SQLite reflection cannot see it
(a reused id would let a slip name a later pickup), and keeps the partial
`uq_pickups_one_live_per_book` with its predicate, as c2f95a80d417 measured
for a partial index on `books`. `tests/test_schema.py` pins both.

**Downgrade relabels a `patron` pickup `lectern`**, the older value for a
request the patron made themselves, before narrowing the CHECK, which would
refuse the row otherwise. Which door it came through is lost; the request,
its copy and its borrower are kept, since deleting it would free a copy the
patron was told is put aside for them.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c825f27a1b3e"
down_revision: str | Sequence[str] | None = "d4e8b2a61c57"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than built from `enums.PickupSource`, for the reason
#: `c9a5f27b3e41` gives: a revision says what it installed on the day it ran.
_WIDE = "source IN ('lectern', 'approval', 'desk', 'patron')"
_NARROW = "source IN ('lectern', 'approval', 'desk')"

_CONSTRAINT = "ck_pickups_source"


def _replace_check(check: str) -> None:
    with op.batch_alter_table("pickups", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_constraint(_CONSTRAINT, type_="check")
        batch.create_check_constraint(_CONSTRAINT, sa.text(check))


def upgrade() -> None:
    _replace_check(_WIDE)


def downgrade() -> None:
    op.execute("UPDATE pickups SET source = 'lectern' WHERE source = 'patron'")
    _replace_check(_NARROW)
