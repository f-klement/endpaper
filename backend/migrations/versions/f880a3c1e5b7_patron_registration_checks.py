"""Patron registration: a preferred name and fields an admin defines

Revision ID: f880a3c1e5b7
Revises: f867d3a1b5c9
Create Date: 2026-12-13

Ticket 880: `patrons.preferred_name`, null for every patron registered
before; `patron_fields`, the fields an admin defines, and
`patron_field_values`, one patron's value of one. Nothing to backfill. The
downgrade drops the column and both tables with their rows: the revision
before kept none of them.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f880a3c1e5b7"
down_revision: str | Sequence[str] | None = "f867d3a1b5c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("patrons") as batch:
        batch.add_column(sa.Column("preferred_name", sa.String(length=120), nullable=True))
    op.create_table(
        "patron_fields",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("name_folded", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name_folded", name="uq_patron_fields_name_folded"),
    )
    op.create_table(
        "patron_field_values",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("patron_id", sa.Integer(), nullable=False),
        sa.Column("field_id", sa.Integer(), nullable=False),
        sa.Column("value", sa.String(length=200), nullable=False),
        sa.ForeignKeyConstraint(["patron_id"], ["patrons.id"]),
        sa.ForeignKeyConstraint(["field_id"], ["patron_fields.id"], name="fk_patron_field_values_field_id"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("patron_id", "field_id", name="uq_patron_field_values_patron_field"),
    )
    op.create_index(op.f("ix_patron_field_values_field_id"), "patron_field_values", ["field_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_patron_field_values_field_id"), table_name="patron_field_values")
    op.drop_table("patron_field_values")
    op.drop_table("patron_fields")
    with op.batch_alter_table("patrons") as batch:
        batch.drop_column("preferred_name")
