"""A device asks for an admin

Revision ID: c3f7a19e5d42
Revises: e842d1b0c6a3
Create Date: 2026-11-29

`device_asks` holds a device's request to be joined while it waits for an admin
to type its code. `models.DeviceAsk` says why each column is there; nothing
existing changes, so there is nothing to backfill.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c3f7a19e5d42"
down_revision: str | Sequence[str] | None = "e842d1b0c6a3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_LABEL = 60
_ADDRESS = 64
_KIND = "kind IN ('station', 'visitor')"


def upgrade() -> None:
    op.create_table(
        "device_asks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("poll_hash", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("label", sa.String(length=_LABEL), nullable=False),
        sa.Column("address", sa.String(length=_ADDRESS), nullable=False),
        sa.Column("epoch", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(_KIND, name="ck_device_asks_kind"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("uq_device_asks_code_hash", "device_asks", ["code_hash"], unique=True)
    op.create_index("uq_device_asks_poll_hash", "device_asks", ["poll_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_device_asks_poll_hash", table_name="device_asks")
    op.drop_index("uq_device_asks_code_hash", table_name="device_asks")
    op.drop_table("device_asks")
