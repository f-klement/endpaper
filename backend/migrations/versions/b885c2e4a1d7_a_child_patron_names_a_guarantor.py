"""A child patron names a guarantor

Revision ID: b885c2e4a1d7
Revises: f857b2d4c6e1
Create Date: 2026-12-17

Ticket 885 (owner, Q403): `patrons` gains `guarantor_id`, another patron who
sees and pays this one's loans and fees and receives their notices. Nullable,
so nothing existing is backfilled. **No `ondelete`**: `patrons.erase` clears it
on the children before it deletes a guarantor, and a delete that skipped the
erasure is refused rather than leaving a child pointing at nobody.
"""

from collections.abc import Sequence
from typing import Final

import sqlalchemy as sa
from alembic import op

revision: str = "b885c2e4a1d7"
down_revision: str | Sequence[str] | None = "f857b2d4c6e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The column this revision adds to `patrons`, which no archive taken before
#: it carries: such an archive restores null.
COLUMN = "guarantor_id"

#: Passed to both batches: on SQLite a batch rebuilds `patrons`, reflection
#: cannot see `AUTOINCREMENT`, and a rebuild without it lets an erased
#: patron's id, and so their OpenAthens pseudonym, go to the next patron
#: (`f916c2a4e6b8`). Only that revision's downgrade drops the keyword.
_KEEPS_ITS_IDS: Final = {"sqlite_autoincrement": True}


def upgrade() -> None:
    with op.batch_alter_table("patrons", table_kwargs=_KEEPS_ITS_IDS) as batch:
        batch.add_column(sa.Column(COLUMN, sa.Integer(), nullable=True))
        batch.create_foreign_key("fk_patrons_guarantor_id", "patrons", [COLUMN], ["id"])
        batch.create_index("ix_patrons_guarantor_id", [COLUMN])
        batch.create_check_constraint(
            "ck_patrons_not_own_guarantor", "guarantor_id IS NULL OR guarantor_id <> id"
        )


def downgrade() -> None:
    with op.batch_alter_table("patrons", table_kwargs=_KEEPS_ITS_IDS) as batch:
        batch.drop_constraint("ck_patrons_not_own_guarantor", type_="check")
        batch.drop_index("ix_patrons_guarantor_id")
        batch.drop_constraint("fk_patrons_guarantor_id", type_="foreignkey")
        batch.drop_column(COLUMN)
