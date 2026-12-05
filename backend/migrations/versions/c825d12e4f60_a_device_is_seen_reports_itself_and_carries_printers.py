"""A device is seen, reports itself and carries declared printers

Revision ID: c825d12e4f60
Revises: f848a2c7d1e3
Create Date: 2026-11-30

The devices register (ticket 825): `stations.last_seen_at`, what a device last
reported of itself, and `printers`, the printers an admin declared on a
station. `models.Station` and `models.Printer` say what each holds. Every new
column is nullable, so nothing existing is backfilled: no device has been seen
or reported anything before this revision.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c825d12e4f60"
down_revision: str | Sequence[str] | None = "f848a2c7d1e3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_LOADED = "(paper IS NULL) <> (stock IS NULL)"
_PAPER = "paper IS NULL OR paper IN ('a4', 'a5')"


def upgrade() -> None:
    # `sqlite_autoincrement` on every rebuild: `models.Station` has why a
    # station's id is never handed out twice, and reflection cannot see it.
    with op.batch_alter_table("stations", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("last_seen_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("reported_at", sa.DateTime(), nullable=True))
        batch.add_column(sa.Column("reported_browser", sa.String(length=80), nullable=True))
        batch.add_column(sa.Column("reported_cameras", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("wedge_seen_at", sa.DateTime(), nullable=True))
    op.create_table(
        "printers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("station_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("paper", sa.String(length=8), nullable=True),
        sa.Column("stock", sa.String(length=80), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(_LOADED, name="ck_printers_loaded"),
        sa.CheckConstraint(_PAPER, name="ck_printers_paper"),
        sa.ForeignKeyConstraint(["station_id"], ["stations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("station_id", "name", name="uq_printers_station_name"),
    )
    op.create_index("ix_printers_station_id", "printers", ["station_id"])


def downgrade() -> None:
    op.drop_index("ix_printers_station_id", table_name="printers")
    op.drop_table("printers")
    with op.batch_alter_table("stations", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("wedge_seen_at")
        batch.drop_column("reported_cameras")
        batch.drop_column("reported_browser")
        batch.drop_column("reported_at")
        batch.drop_column("last_seen_at")
