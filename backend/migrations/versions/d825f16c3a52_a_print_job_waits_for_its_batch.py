"""A print job waits for its batch

Revision ID: d825f16c3a52
Revises: c825f15a7e20
Create Date: 2026-12-11

`print_jobs.state` gains `waiting`, a job held for its role's batch until the
minute ticker releases it (ticket 825, phase 16): `ck_print_jobs_state` is
rebuilt to allow it. A downgrade releases every waiting job first, so the
narrower constraint finds none.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d825f16c3a52"
down_revision: str | Sequence[str] | None = "c825f15a7e20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAME = "ck_print_jobs_state"
#: Written out rather than built from `enums.PrintJobState`, for the reason
#: `c9a5f27b3e41` gives: a revision says what it installed on the day it ran.
_WITH_WAITING = "state IN ('waiting', 'due', 'claimed', 'sent')"
_WITHOUT = "state IN ('due', 'claimed', 'sent')"


def _rebuild(check: str) -> None:
    # AUTOINCREMENT passed again: SQLite reflection cannot see it, so a plain
    # rebuild would drop it and a deleted job's id would be handed out again.
    with op.batch_alter_table("print_jobs", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_constraint(_NAME, type_="check")
        batch.create_check_constraint(_NAME, check)


def upgrade() -> None:
    _rebuild(_WITH_WAITING)


def downgrade() -> None:
    op.execute(sa.text("UPDATE print_jobs SET state = 'due' WHERE state = 'waiting'"))
    _rebuild(_WITHOUT)
