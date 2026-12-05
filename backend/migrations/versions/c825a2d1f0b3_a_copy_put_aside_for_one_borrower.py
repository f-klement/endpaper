"""A copy put aside for one borrower: requested, fetched, on the counter, closed.

Revision ID: c825a2d1f0b3
Revises: c826c4f2a9d8
Create Date: 2026-11-30

`pickups`, one row per copy put aside (ticket 825, owner Q100 to Q104): the
borrower as a loan request names one, the door that filed it, its state and
the stamps of each step. `uq_pickups_one_live_per_book` allows one live row
per copy. A new table only, so no batch rebuild of any existing one.
AUTOINCREMENT on SQLite, so no id is handed out twice.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c825a2d1f0b3"
down_revision: str | Sequence[str] | None = "c826c4f2a9d8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than built from `enums.PickupState`, for the reason
#: `c9a5f27b3e41` gives: a revision says what it installed on the day it ran.
_LIVE = "state IN ('requested', 'fetching', 'ready')"
_STATE = "state IN ('requested', 'fetching', 'ready', 'collected', 'cancelled', 'lapsed')"
_SOURCE = "source IN ('lectern', 'approval', 'desk')"
_ONE_BORROWER = (
    "(CASE WHEN loaned_to_user_id IS NULL THEN 0 ELSE 1 END "
    "+ CASE WHEN loaned_to_patron_id IS NULL THEN 0 ELSE 1 END "
    "+ CASE WHEN loaned_to_name IS NULL THEN 0 ELSE 1 END) = 1"
)
_INDEXED = ("book_id", "loaned_to_patron_id")


def upgrade() -> None:
    op.create_table(
        "pickups",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("book_id", sa.Integer(), nullable=False),
        sa.Column("loaned_to_user_id", sa.Integer(), nullable=True),
        sa.Column("loaned_to_name", sa.String(length=120), nullable=True),
        sa.Column("loaned_to_patron_id", sa.Integer(), nullable=True),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("loan_request_id", sa.Integer(), nullable=True),
        sa.Column("state", sa.String(length=20), server_default="requested", nullable=False),
        sa.Column("requested_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("ready_at", sa.DateTime(), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.Column("closed_at", sa.DateTime(), nullable=True),
        sa.Column("closed_by_user_id", sa.Integer(), nullable=True),
        sa.Column("put_back_at", sa.DateTime(), nullable=True),
        sa.Column("loan_id", sa.Integer(), nullable=True),
        sa.CheckConstraint(_STATE, name="ck_pickups_state"),
        sa.CheckConstraint(_SOURCE, name="ck_pickups_source"),
        sa.CheckConstraint(_ONE_BORROWER, name="ck_pickups_one_borrower"),
        sa.CheckConstraint("state <> 'ready' OR expires_at IS NOT NULL", name="ck_pickups_ready_until"),
        sa.CheckConstraint(f"({_LIVE}) = (closed_at IS NULL)", name="ck_pickups_closed"),
        sa.ForeignKeyConstraint(["book_id"], ["books.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["loaned_to_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["loaned_to_patron_id"], ["patrons.id"]),
        sa.ForeignKeyConstraint(["loan_request_id"], ["loan_requests.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["closed_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["loan_id"], ["loans.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    for column in _INDEXED:
        op.create_index(op.f(f"ix_pickups_{column}"), "pickups", [column])
    op.create_index(
        "uq_pickups_one_live_per_book",
        "pickups",
        ["book_id"],
        unique=True,
        sqlite_where=sa.text(_LIVE),
        postgresql_where=sa.text(_LIVE),
    )


def downgrade() -> None:
    op.drop_index("uq_pickups_one_live_per_book", table_name="pickups")
    for column in reversed(_INDEXED):
        op.drop_index(op.f(f"ix_pickups_{column}"), table_name="pickups")
    op.drop_table("pickups")
