"""A copy a fetcher could not find on its shelf

Revision ID: c825e4a7b9d1
Revises: b848e2d4c6f1
Create Date: 2026-12-02

`ck_pickups_state` widens to `not_found`, the state the fetch inbox closes a
pickup with when its copy is not on the shelf (ticket 825, Q102): a closed
state kept apart from `cancelled`, so a later stocktake can read which copies
a fetcher missed. One batch rebuild of `pickups` that passes
`sqlite_autoincrement`, which reflection cannot see, dropping and recreating
the partial index around it for the reason `f009f139047c` gives.

**Downgrade stores `cancelled` on every `not_found` row** before narrowing the
check: both are closed, and the revision before has no other word for it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c825e4a7b9d1"
down_revision: str | Sequence[str] | None = "b848e2d4c6f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than built from `enums.PickupState`, for the reason
#: `c9a5f27b3e41` gives: a revision says what it installed on the day it ran.
_LIVE = "state IN ('requested', 'fetching', 'ready')"
_WIDE = "state IN ('requested', 'fetching', 'ready', 'collected', 'cancelled', 'lapsed', 'not_found')"
_NARROW = "state IN ('requested', 'fetching', 'ready', 'collected', 'cancelled', 'lapsed')"
_INDEX = "uq_pickups_one_live_per_book"
_CHECK = "ck_pickups_state"


def _rebuild_pickups(check: str) -> None:
    op.drop_index(_INDEX, table_name="pickups")
    with op.batch_alter_table("pickups", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_constraint(_CHECK, type_="check")
        batch.create_check_constraint(_CHECK, check)
    op.create_index(
        _INDEX,
        "pickups",
        ["book_id"],
        unique=True,
        sqlite_where=sa.text(_LIVE),
        postgresql_where=sa.text(_LIVE),
    )


def upgrade() -> None:
    _rebuild_pickups(_WIDE)


def downgrade() -> None:
    op.execute("UPDATE pickups SET state = 'cancelled' WHERE state = 'not_found'")
    _rebuild_pickups(_NARROW)
