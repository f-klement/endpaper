"""A stocktake may walk a collection

Revision ID: c824d4a1b7e9
Revises: a844c5e7b3d9
Create Date: 2026-12-02

`stocktakes.collection_id`, the collection a walk expects, and `location`
nullable, since a walk of a collection names no location (ticket 824 phase 4,
owner Q257). `models.Stocktake` says what each holds. Every existing row is a
walk of a location and reads as it did.

**`ON DELETE SET NULL`**, so deleting a collection keeps every report frozen
against it; such a row then names neither, and reads as a collection since
deleted. `ck_stocktakes_one_shelf` refuses a row naming both.

**Downgrade refuses while any stocktake walked a collection**, naming the
remedy: the revision before needs a location on every row, and none is true
of a collection walk.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c824d4a1b7e9"
down_revision: str | Sequence[str] | None = "a844c5e7b3d9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_LOCATION = 120


def upgrade() -> None:
    with op.batch_alter_table("stocktakes") as batch:
        batch.add_column(sa.Column("collection_id", sa.Integer(), nullable=True))
        batch.alter_column("location", existing_type=sa.String(length=_LOCATION), nullable=True)
        batch.create_foreign_key(
            "fk_stocktakes_collection_id", "collections", ["collection_id"], ["id"], ondelete="SET NULL"
        )
        batch.create_check_constraint("ck_stocktakes_one_shelf", "location IS NULL OR collection_id IS NULL")


def downgrade() -> None:
    count = sa.text("SELECT COUNT(*) FROM stocktakes WHERE location IS NULL")
    if op.get_bind().execute(count).scalar_one():
        raise RuntimeError(
            "A stocktake walked a collection, and the revision before this one needs a location on "
            "every stocktake. Delete each stocktake that walked a collection first, then downgrade."
        )
    with op.batch_alter_table("stocktakes") as batch:
        batch.drop_constraint("ck_stocktakes_one_shelf", type_="check")
        batch.drop_constraint("fk_stocktakes_collection_id", type_="foreignkey")
        batch.alter_column("location", existing_type=sa.String(length=_LOCATION), nullable=False)
        batch.drop_column("collection_id")
