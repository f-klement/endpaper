"""A station joins by a one time code

Revision ID: dd1182f3cbee
Revises: 3b6e13d78e3d
Create Date: 2026-11-22

`stations` is a device joined to the deployment as a scanning station, from the
moment an admin shows its code to the moment it is revoked. `models.Station`
says why each column is there; nothing existing changes, so there is nothing to
backfill.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "dd1182f3cbee"
down_revision: str | Sequence[str] | None = "3b6e13d78e3d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_LABEL = 60


def upgrade() -> None:
    op.create_table(
        "stations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=_LABEL), nullable=False),
        sa.Column("enrolled_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("epoch", sa.String(length=32), nullable=False),
        sa.Column("secret_hash", sa.String(length=64), nullable=True),
        sa.Column("secret_expires_at", sa.DateTime(), nullable=True),
        sa.Column("enrolled_at", sa.DateTime(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(
            "(secret_hash IS NULL AND secret_expires_at IS NULL) "
            "OR (secret_hash IS NOT NULL AND secret_expires_at IS NOT NULL)",
            name="ck_stations_secret",
        ),
        sa.CheckConstraint("enrolled_at IS NULL OR secret_hash IS NULL", name="ck_stations_enrolment"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["enrolled_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        # `models.Station` has why an id is never reissued.
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_stations_user_id"), "stations", ["user_id"], unique=False)
    op.create_index("uq_stations_secret_hash", "stations", ["secret_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_stations_secret_hash", table_name="stations")
    op.drop_index(op.f("ix_stations_user_id"), table_name="stations")
    op.drop_table("stations")
