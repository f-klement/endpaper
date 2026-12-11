"""A print queue, and the printers holding its roles

Revision ID: d825e14a6b31
Revises: c825a13b7e05
Create Date: 2026-12-10

The print queue (ticket 825, phase 14): `print_role_layouts`, the paper or
stock each role prints on; `role_holders`, the printers holding a role, several
to a role (Q122); `print_jobs`, one job of one role with its lease; and
`print_job_items`, the pickup, copy or patron each job prints, deleted with
what it names. `models.PrintJob` says why a job holds ids and never a
document. AUTOINCREMENT on `print_jobs`, so no id is handed out twice. New
tables only, so nothing is backfilled.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d825e14a6b31"
down_revision: str | Sequence[str] | None = "c825a13b7e05"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than built from the enums, for the reason `c9a5f27b3e41`
#: gives: a revision says what it installed on the day it ran.
_ROLE = "role IN ('pickup_slip', 'spine_label', 'item_label', 'library_card')"
_STATE = "state IN ('due', 'claimed', 'sent')"
_PAPER = "paper IS NULL OR paper IN ('a4', 'a5')"
_LOADED = "(paper IS NULL) <> (stock IS NULL)"
_ONE_SUBJECT = (
    "(CASE WHEN pickup_id IS NULL THEN 0 ELSE 1 END "
    "+ CASE WHEN book_id IS NULL THEN 0 ELSE 1 END "
    "+ CASE WHEN patron_id IS NULL THEN 0 ELSE 1 END) = 1"
)


def upgrade() -> None:
    op.create_table(
        "print_role_layouts",
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("paper", sa.String(length=8), nullable=True),
        sa.Column("stock", sa.String(length=80), nullable=True),
        sa.CheckConstraint(_ROLE, name="ck_print_role_layouts_role"),
        sa.CheckConstraint(_LOADED, name="ck_print_role_layouts_loaded"),
        sa.CheckConstraint(_PAPER, name="ck_print_role_layouts_paper"),
        sa.PrimaryKeyConstraint("role"),
    )
    op.create_table(
        "role_holders",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("printer_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["role"], ["print_role_layouts.role"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["printer_id"], ["printers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("role", "printer_id", name="uq_role_holders_role_printer"),
    )
    op.create_index("ix_role_holders_printer_id", "role_holders", ["printer_id"])
    op.create_table(
        "print_jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("state", sa.String(length=8), server_default="due", nullable=False),
        sa.Column("queued_at", sa.DateTime(), nullable=False),
        sa.Column("claimed_by_printer_id", sa.Integer(), nullable=True),
        sa.Column("lease_until", sa.DateTime(), nullable=True),
        sa.Column("sent_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint(_ROLE, name="ck_print_jobs_role"),
        sa.CheckConstraint(_STATE, name="ck_print_jobs_state"),
        sa.CheckConstraint("state <> 'claimed' OR lease_until IS NOT NULL", name="ck_print_jobs_lease"),
        sa.CheckConstraint("(state = 'sent') = (sent_at IS NOT NULL)", name="ck_print_jobs_sent"),
        sa.ForeignKeyConstraint(["claimed_by_printer_id"], ["printers.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    op.create_index("ix_print_jobs_role_state", "print_jobs", ["role", "state"])
    op.create_index("ix_print_jobs_claimed_by_printer_id", "print_jobs", ["claimed_by_printer_id"])
    op.create_table(
        "print_job_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=False),
        sa.Column("pickup_id", sa.Integer(), nullable=True),
        sa.Column("book_id", sa.Integer(), nullable=True),
        sa.Column("patron_id", sa.Integer(), nullable=True),
        sa.CheckConstraint(_ONE_SUBJECT, name="ck_print_job_items_one_subject"),
        sa.ForeignKeyConstraint(["job_id"], ["print_jobs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["pickup_id"], ["pickups.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["book_id"], ["books.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["patron_id"], ["patrons.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in ("job_id", "pickup_id", "book_id", "patron_id"):
        op.create_index(f"ix_print_job_items_{column}", "print_job_items", [column])


def downgrade() -> None:
    for column in ("job_id", "pickup_id", "book_id", "patron_id"):
        op.drop_index(f"ix_print_job_items_{column}", table_name="print_job_items")
    op.drop_table("print_job_items")
    op.drop_index("ix_print_jobs_claimed_by_printer_id", table_name="print_jobs")
    op.drop_index("ix_print_jobs_role_state", table_name="print_jobs")
    op.drop_table("print_jobs")
    op.drop_index("ix_role_holders_printer_id", table_name="role_holders")
    op.drop_table("role_holders")
    op.drop_table("print_role_layouts")
