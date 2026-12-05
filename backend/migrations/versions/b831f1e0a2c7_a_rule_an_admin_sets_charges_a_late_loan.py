"""A rule an admin sets charges a late loan

Revision ID: b831f1e0a2c7
Revises: b3d71e5a9c20
Create Date: 2026-11-28

`patron_categories`, `fee_rules`, and a patron's fee terms: `patrons.fee_exempt`
and `patrons.category_id` (ticket 831, phase 1). `models.FeeRule` and
`models.PatronCategory` say what each holds. Every column added is nullable or
defaulted, so nothing existing is backfilled.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b831f1e0a2c7"
down_revision: str | Sequence[str] | None = "b3d71e5a9c20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_SHAPE = (
    "(amount_minor IS NULL AND grace_days IS NULL AND cap_minor IS NULL AND skip_closed_days IS NULL) "
    "OR (amount_minor IS NOT NULL AND grace_days IS NOT NULL AND skip_closed_days IS NOT NULL)"
)
_PER = (
    "CASE WHEN amount_minor IS NOT NULL THEN per IS NOT NULL AND per IN ('day', 'week') ELSE per IS NULL END"
)


def upgrade() -> None:
    op.create_table(
        "patron_categories",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("name_folded", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("retired_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_patron_categories_current_name",
        "patron_categories",
        ["name_folded"],
        unique=True,
        sqlite_where=sa.text("retired_at IS NULL"),
        postgresql_where=sa.text("retired_at IS NULL"),
    )
    op.create_table(
        "fee_rules",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("collection_id", sa.Integer(), nullable=True),
        sa.Column("amount_minor", sa.Integer(), nullable=True),
        sa.Column("per", sa.String(length=10), nullable=True),
        sa.Column("grace_days", sa.Integer(), nullable=True),
        sa.Column("cap_minor", sa.Integer(), nullable=True),
        sa.Column("skip_closed_days", sa.Boolean(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("superseded_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(_SHAPE, name="ck_fee_rules_shape"),
        sa.CheckConstraint(_PER, name="ck_fee_rules_per"),
        sa.CheckConstraint(
            "amount_minor IS NULL OR (amount_minor >= 1 AND amount_minor <= 100000)",
            name="ck_fee_rules_amount",
        ),
        sa.CheckConstraint(
            "grace_days IS NULL OR (grace_days >= 0 AND grace_days <= 30)", name="ck_fee_rules_grace"
        ),
        sa.CheckConstraint(
            "cap_minor IS NULL OR (cap_minor >= 1 AND cap_minor <= 10000000)", name="ck_fee_rules_cap"
        ),
        sa.ForeignKeyConstraint(["category_id"], ["patron_categories.id"]),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_fee_rules_category_id", "fee_rules", ["category_id"])
    op.create_index(
        "uq_fee_rules_one_current_per_key",
        "fee_rules",
        [sa.text("coalesce(category_id, 0)"), sa.text("coalesce(collection_id, 0)")],
        unique=True,
        sqlite_where=sa.text("superseded_at IS NULL"),
        postgresql_where=sa.text("superseded_at IS NULL"),
    )
    with op.batch_alter_table("patrons") as batch:
        batch.add_column(sa.Column("fee_exempt", sa.Boolean(), server_default="0", nullable=False))
        batch.add_column(sa.Column("category_id", sa.Integer(), nullable=True))
        batch.create_foreign_key("fk_patrons_category_id", "patron_categories", ["category_id"], ["id"])
        batch.create_index("ix_patrons_category_id", ["category_id"])


def downgrade() -> None:
    with op.batch_alter_table("patrons") as batch:
        batch.drop_index("ix_patrons_category_id")
        batch.drop_constraint("fk_patrons_category_id", type_="foreignkey")
        batch.drop_column("category_id")
        batch.drop_column("fee_exempt")
    op.drop_index("uq_fee_rules_one_current_per_key", table_name="fee_rules")
    op.drop_index("ix_fee_rules_category_id", table_name="fee_rules")
    op.drop_table("fee_rules")
    op.drop_index("uq_patron_categories_current_name", table_name="patron_categories")
    op.drop_table("patron_categories")
