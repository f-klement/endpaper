"""A stocktake sighting says it was a search tick

Revision ID: d830b4e1a7c2
Revises: d831a7f3c5e1
Create Date: 2026-11-29

`stocktake_sightings.by_search` marks a sighting the walker chose from a search
rather than scanned (ticket 830). False on every existing row, which were all
scanned. Batch mode, as `migrations/env.py` renders every revision here, so
the downgrade's drop runs on SQLite.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d830b4e1a7c2"
down_revision: str | Sequence[str] | None = "d831a7f3c5e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("stocktake_sightings") as batch:
        batch.add_column(sa.Column("by_search", sa.Boolean(), server_default="0", nullable=False))


def downgrade() -> None:
    with op.batch_alter_table("stocktake_sightings") as batch:
        batch.drop_column("by_search")
