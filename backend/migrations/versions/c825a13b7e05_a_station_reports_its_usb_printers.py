"""A station reports the USB printers its browser was granted

Revision ID: c825a13b7e05
Revises: e907a9c4d1b2
Create Date: 2026-12-10

`stations.reported_usb_printers`, the USB printers a station's browser found
through WebUSB (ticket 825, Q121); `models.Station` says what it holds. The
column is nullable and null means not said, so nothing is backfilled.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c825a13b7e05"
down_revision: str | Sequence[str] | None = "e907a9c4d1b2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # `sqlite_autoincrement` on every rebuild: `models.Station` has why a
    # station's id is never handed out twice, and reflection cannot see it.
    with op.batch_alter_table("stations", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("reported_usb_printers", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("stations", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("reported_usb_printers")
