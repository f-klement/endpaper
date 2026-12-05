"""A proxy asks whether a patron is valid

Revision ID: a7d3e91c5b28
Revises: c825d12e4f60
Create Date: 2026-11-30

`validation_callers` holds the proxies an admin allowed to ask the patron
validation door, each with the digest of its own secret. `models.ValidationCaller`
says why each column is there. The door's switch is a settings row read with a
default of off, so nothing existing changes and there is nothing to backfill.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a7d3e91c5b28"
down_revision: str | Sequence[str] | None = "c825d12e4f60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_NAME = 60


def upgrade() -> None:
    op.create_table(
        "validation_callers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=_NAME), nullable=False),
        sa.Column("secret_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("last_asked_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("uq_validation_callers_name", "validation_callers", ["name"], unique=True)
    op.create_index("uq_validation_callers_secret_hash", "validation_callers", ["secret_hash"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_validation_callers_secret_hash", table_name="validation_callers")
    op.drop_index("uq_validation_callers_name", table_name="validation_callers")
    op.drop_table("validation_callers")
