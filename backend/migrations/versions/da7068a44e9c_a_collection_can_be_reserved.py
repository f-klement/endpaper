"""A collection can be reserved.

Revision ID: da7068a44e9c
Revises: c4e9a2f71d38
Create Date: 2026-11-27

`collections.access`, how the library handles every copy filed in one
collection (ticket 824 phase 1, owner Q13): `open`, as every collection was,
or `reserved`, not lent in the ordinary course. NOT NULL with a server default
of `open`, so every existing collection reads open and every lend answers as
before. A CHECK over the values, since the enum is closed; the column is named
for what it answers rather than for its one marked value, so a later value
widens the CHECK and renames nothing.

A batch rebuild of `collections` only, a small table. No column of `books`
moves, so there is nothing for folding to carry.

Downgrade drops the column, and a reserved collection's copies lend as open
again: a handling mark lost, never a sight widened, since `reserved` hides
nothing.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "da7068a44e9c"
down_revision: str | Sequence[str] | None = "c4e9a2f71d38"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than built from `enums.CollectionAccess`, for the reason
#: `c9a5f27b3e41` gives: a revision says what it installed on the day it ran.
_CHECK = "access IN ('open', 'reserved')"

_CONSTRAINT = "ck_collections_access"


def upgrade() -> None:
    with op.batch_alter_table("collections") as batch:
        batch.add_column(sa.Column("access", sa.String(20), nullable=False, server_default="open"))
        batch.create_check_constraint(_CONSTRAINT, sa.text(_CHECK))


def downgrade() -> None:
    with op.batch_alter_table("collections") as batch:
        batch.drop_constraint(_CONSTRAINT, type_="check")
        batch.drop_column("access")
