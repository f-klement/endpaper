"""Library news

Revision ID: f884b3d5a7c1
Revises: f916c2a4e6b8
Create Date: 2026-12-17

`news_items` holds the news an admin writes for the public catalogue, each
item shown on the Lectern too where `on_lectern` (ticket 884, owner Q402).
`models.NewsItem` says why each column is there; a new table, so there is
nothing to backfill. The downgrade drops the rows with the table: the
revision before kept none.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f884b3d5a7c1"
down_revision: str | Sequence[str] | None = "f916c2a4e6b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "news_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("body", sa.String(length=2000), nullable=False),
        sa.Column("on_lectern", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("published_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )


def downgrade() -> None:
    op.drop_table("news_items")
