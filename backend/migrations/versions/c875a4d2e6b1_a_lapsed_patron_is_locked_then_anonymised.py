"""A lapsed patron is locked, then anonymised, then deleted

Revision ID: c875a4d2e6b1
Revises: e851a4c7b2d3
Create Date: 2026-12-17

Ticket 875 (owner, Q400): `patrons` gains `last_active_at`, `locked_at` and
`anonymised_at`, all nullable. **`last_active_at` is backfilled** from the latest
loan issued to or returned by each patron, and where the loans of a year were
pruned, from the end of the latest year they borrowed in (`borrower_years`).
Without it every patron would read as lapsed since enrolment, and the first
tick after an admin switched the lifecycle on would lock anybody who borrowed
only before the loan retention pruned their history.

An archive taken before this revision restores null in all three, so such a
patron reads as lapsed since enrolment or their last sign in; the lifecycle is
off until an admin switches it on, so nothing happens before they look.
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Final

import sqlalchemy as sa
from alembic import op

revision: str = "c875a4d2e6b1"
down_revision: str | Sequence[str] | None = "e851a4c7b2d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The columns this revision adds to `patrons`.
COLUMNS: Final = ("last_active_at", "locked_at", "anonymised_at")

#: Passed to both batches for `b885c2e4a1d7`'s reason: a SQLite rebuild of
#: `patrons` without it lets an erased patron's id go to the next patron.
_KEEPS_ITS_IDS: Final = {"sqlite_autoincrement": True}

_LATEST_LOAN = sa.text(
    "SELECT loaned_to_patron_id, MAX(COALESCE(returned_at, loaned_at)) FROM loans "
    "WHERE loaned_to_patron_id IS NOT NULL GROUP BY loaned_to_patron_id"
)
_LATEST_YEAR = sa.text("SELECT patron_id, MAX(year) FROM borrower_years GROUP BY patron_id")


def upgrade() -> None:
    with op.batch_alter_table("patrons", table_kwargs=_KEEPS_ITS_IDS) as batch:
        for column in COLUMNS:
            batch.add_column(sa.Column(column, sa.DateTime(), nullable=True))
    _backfill()


def _backfill() -> None:
    """Stamp each patron's `last_active_at` with the later of their latest loan and their latest year."""
    bind = op.get_bind()
    latest: dict[int, datetime] = {}
    # Never later than now: a year still running ends in the future.
    now = datetime.now(UTC).replace(tzinfo=None)
    for patron_id, year in bind.execute(_LATEST_YEAR):
        latest[patron_id] = min(datetime(year, 12, 31, 23, 59, 59, tzinfo=UTC).replace(tzinfo=None), now)
    for patron_id, at in bind.execute(_LATEST_LOAN):
        # SQLite answers MAX over a DateTime column as its stored text.
        moment = at if isinstance(at, datetime) else datetime.fromisoformat(str(at))
        latest[patron_id] = max(moment, latest.get(patron_id, moment))
    if latest:
        bind.execute(
            sa.text("UPDATE patrons SET last_active_at = :at WHERE id = :id"),
            [{"id": patron_id, "at": at} for patron_id, at in latest.items()],
        )


def downgrade() -> None:
    with op.batch_alter_table("patrons", table_kwargs=_KEEPS_ITS_IDS) as batch:
        for column in reversed(COLUMNS):
            batch.drop_column(column)
