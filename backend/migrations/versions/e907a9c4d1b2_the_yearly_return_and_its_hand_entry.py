"""The yearly return and its hand entry

Revision ID: e907a9c4d1b2
Revises: d1a7c3e95b20
Create Date: 2026-12-09

`annual_figures` holds what an admin types into a yearly return, and the two
mappings the German return sorts the stock by: `dbs_collections`, a
collection's print category (owner Q220 A), and `closed_stacks`, the locations
counted as closed stacks (analytics A9). `models.AnnualFigure`,
`models.DbsCollection` and `models.ClosedStack` say why each column is there.
Nothing existing changes, so there is nothing to backfill. The downgrade drops
the figures and the mappings with the tables: the revision before has no return.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e907a9c4d1b2"
down_revision: str | Sequence[str] | None = "d1a7c3e95b20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "annual_figures",
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("key", sa.String(length=20), nullable=False),
        sa.Column("value", sa.BigInteger(), nullable=False),
        sa.Column("entered_at", sa.DateTime(), nullable=False),
        sa.Column("entered_by_user_id", sa.Integer(), nullable=True),
        sa.CheckConstraint("value >= 0 AND value <= 1000000000000", name="ck_annual_figures_value"),
        sa.ForeignKeyConstraint(
            ["entered_by_user_id"],
            ["users.id"],
            name="fk_annual_figures_entered_by_user_id",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("year", "key"),
    )
    op.create_table(
        "dbs_collections",
        sa.Column("collection_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("category", sa.String(length=20), nullable=True),
        sa.CheckConstraint(
            "category IS NULL OR category IN ('non_fiction', 'fiction', 'children', 'magazines')",
            name="ck_dbs_collections_category",
        ),
        sa.PrimaryKeyConstraint("collection_id"),
    )
    op.create_table(
        "closed_stacks",
        sa.Column("location_key", sa.String(length=120), nullable=False),
        sa.PrimaryKeyConstraint("location_key"),
    )


def downgrade() -> None:
    op.drop_table("closed_stacks")
    op.drop_table("dbs_collections")
    op.drop_table("annual_figures")
