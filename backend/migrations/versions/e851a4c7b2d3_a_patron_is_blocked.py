"""A patron is blocked

Revision ID: e851a4c7b2d3
Revises: b885c2e4a1d7
Create Date: 2026-12-17

Ticket 851 (owner, Q390): `patron_blocks` holds the stored blocks on a
patron's borrowing, a manual one and a suspension by kind; and
`loan_rules.overdue_block_at`, how many overdue loans block a patron, with
`ck_loan_rules_overdue_block` and `ck_loan_rules_shelf_sets_no_overdue_block`.
Null on every row there, which is off. `models.PatronBlock` and
`models.LoanRule` say what each column holds. A lift is stamped on the row
(`lifted_at`, `lifted_by_user_id`, Q407). The reason check of
`refused_requests` is written wider by `patron_blocked`: a card a stored block
holds files no request at a Lectern either (Q408). **That batch keeps
`AUTOINCREMENT`** through `table_kwargs`, for the reason `0850786d1753` gives.
The downgrade drops the blocks with the table, and the refusals worded by
one: the revision before kept neither.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e851a4c7b2d3"
down_revision: str | Sequence[str] | None = "b885c2e4a1d7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than built from `enums.PatronBlockKind`, for the reason
#: `c9a5f27b3e41` gives: a revision says what it installed on the day it ran.
_KIND = "kind IN ('manual', 'suspension')"
# Frozen here rather than imported, so the revision stays what it installed.
_TEXT = 500
_INDEX = "uq_loan_rules_one_per_key"
_AT_LEAST_ONE = "ck_loan_rules_overdue_block"
_NONE_ON_A_SHELF = "ck_loan_rules_shelf_sets_no_overdue_block"
_REASONS_WERE = (
    "'card_expired', 'fee_blocked', 'already_has_it', 'request_limit', "
    "'already_requested', 'not_holdable', 'no_copy_in'"
)
_REASON_WAS = f"reason IN ({_REASONS_WERE})"
# In `RefusedRequestReason`'s order, which the model renders: the agreement
# tests compare the expression as text, so an appended member reads as drift.
_REASON = (
    "reason IN ('card_expired', 'patron_blocked', 'fee_blocked', 'already_has_it', "
    "'request_limit', 'already_requested', 'not_holdable', 'no_copy_in')"
)


def _reason_check(check: str) -> None:
    with op.batch_alter_table("refused_requests", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_constraint("ck_refused_requests_reason", type_="check")
        batch.create_check_constraint("ck_refused_requests_reason", check)


def _recreate_the_index() -> None:
    # Outside the batch for `f848a2c7d1e3`'s reason: SQLite reflection does
    # not see an expression index, so the rebuild would drop it without a word.
    op.create_index(
        _INDEX,
        "loan_rules",
        [sa.text("coalesce(category_id, 0)"), sa.text("coalesce(collection_id, 0)")],
        unique=True,
    )


def upgrade() -> None:
    op.create_table(
        "patron_blocks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("patron_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("reason", sa.String(length=_TEXT), nullable=False),
        sa.Column("message", sa.String(length=_TEXT), nullable=True),
        sa.Column("ends_on", sa.Date(), nullable=True),
        sa.Column("placed_by_user_id", sa.Integer(), nullable=True),
        sa.Column("placed_at", sa.DateTime(), nullable=False),
        sa.Column("lifted_at", sa.DateTime(), nullable=True),
        sa.Column("lifted_by_user_id", sa.Integer(), nullable=True),
        sa.CheckConstraint(_KIND, name="ck_patron_blocks_kind"),
        sa.ForeignKeyConstraint(
            ["patron_id"], ["patrons.id"], name="fk_patron_blocks_patron_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["placed_by_user_id"],
            ["users.id"],
            name="fk_patron_blocks_placed_by_user_id",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["lifted_by_user_id"],
            ["users.id"],
            name="fk_patron_blocks_lifted_by_user_id",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_patron_blocks_patron_id"), "patron_blocks", ["patron_id"])
    op.drop_index(_INDEX, table_name="loan_rules")
    with op.batch_alter_table("loan_rules") as batch:
        batch.add_column(sa.Column("overdue_block_at", sa.Integer(), nullable=True))
        batch.create_check_constraint(_AT_LEAST_ONE, "overdue_block_at IS NULL OR overdue_block_at >= 1")
        batch.create_check_constraint(_NONE_ON_A_SHELF, "collection_id IS NULL OR overdue_block_at IS NULL")
    _recreate_the_index()
    _reason_check(_REASON)


def downgrade() -> None:
    op.execute("DELETE FROM refused_requests WHERE reason = 'patron_blocked'")
    _reason_check(_REASON_WAS)
    op.drop_index(_INDEX, table_name="loan_rules")
    with op.batch_alter_table("loan_rules") as batch:
        batch.drop_constraint(_NONE_ON_A_SHELF, type_="check")
        batch.drop_constraint(_AT_LEAST_ONE, type_="check")
        batch.drop_column("overdue_block_at")
    _recreate_the_index()
    op.drop_index(op.f("ix_patron_blocks_patron_id"), table_name="patron_blocks")
    op.drop_table("patron_blocks")
