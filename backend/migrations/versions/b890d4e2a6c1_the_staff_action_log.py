"""The staff action log

Revision ID: b890d4e2a6c1
Revises: e854b6d2a9c4
Create Date: 2026-12-17

Ticket 890 (owner, Q404): `staff_actions`, one row per staff action or per
field it changed, kept twelve months. `models.StaffActionEntry` says what it
holds. **The due date edits of `loan_due_edits` fold in** (Q389 kept them for
this log): each is copied as a `due_date_edited` entry naming its loan and no
patron, as `staff_log` writes one, so a patron forgetting their returned loans
cuts the link the loan held; and the table goes, so one log holds every
action. The values are written as `staff_log` writes them, ISO 8601 marked
UTC, read through Python rather than cast in SQL, whose spelling of a
timestamp differs per engine.

The downgrade copies the due date edits back where their loan is still kept
and drops the log; every other entry is lost, as it did not exist before.
"""

from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision: str = "b890d4e2a6c1"
down_revision: str | Sequence[str] | None = "e854b6d2a9c4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_EDITED = "due_date_edited"

_LOG = sa.table(
    "staff_actions",
    sa.column("at", sa.DateTime()),
    sa.column("by_user_id", sa.Integer()),
    sa.column("action", sa.String()),
    sa.column("patron_id", sa.Integer()),
    sa.column("loan_id", sa.Integer()),
    sa.column("field", sa.String()),
    sa.column("before", sa.String()),
    sa.column("after", sa.String()),
)
_EDITS = sa.table(
    "loan_due_edits",
    sa.column("loan_id", sa.Integer()),
    sa.column("at", sa.DateTime()),
    sa.column("due_from", sa.DateTime()),
    sa.column("due_to", sa.DateTime()),
    sa.column("by_user_id", sa.Integer()),
)
_LOANS = sa.table("loans", sa.column("id", sa.Integer()))


def upgrade() -> None:
    op.create_table(
        "staff_actions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("at", sa.DateTime(), nullable=False),
        sa.Column("by_user_id", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(length=24), nullable=True),
        sa.Column("patron_id", sa.Integer(), nullable=True),
        sa.Column("loan_id", sa.Integer(), nullable=True),
        sa.Column("field", sa.String(length=128), nullable=True),
        sa.Column("before", sa.String(length=32), nullable=True),
        sa.Column("after", sa.String(length=32), nullable=True),
        sa.ForeignKeyConstraint(["by_user_id"], ["users.id"], name="fk_staff_actions_by_user_id"),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_staff_actions_at"), "staff_actions", ["at"])
    op.create_index(op.f("ix_staff_actions_by_user_id"), "staff_actions", ["by_user_id"])
    op.create_index(op.f("ix_staff_actions_patron_id"), "staff_actions", ["patron_id"])
    # Every edit is carried, its loan kept or not, naming no patron (the
    # module docstring says why).
    edits = op.get_bind().execute(sa.select(_EDITS).order_by(_EDITS.c.at)).mappings().all()
    if edits:
        op.bulk_insert(_LOG, [_entry(edit) for edit in edits])
    op.drop_index(op.f("ix_loan_due_edits_loan_id"), table_name="loan_due_edits")
    op.drop_table("loan_due_edits")


def downgrade() -> None:
    op.create_table(
        "loan_due_edits",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("loan_id", sa.Integer(), nullable=False),
        sa.Column("at", sa.DateTime(), nullable=False),
        sa.Column("due_from", sa.DateTime(), nullable=True),
        sa.Column("due_to", sa.DateTime(), nullable=False),
        sa.Column("by_user_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["loan_id"], ["loans.id"], name="fk_loan_due_edits_loan_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["by_user_id"], ["users.id"], name="fk_loan_due_edits_by_user_id"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_loan_due_edits_loan_id"), "loan_due_edits", ["loan_id"])
    entries = (
        op.get_bind()
        .execute(
            sa.select(_LOG)
            .join(_LOANS, _LOANS.c.id == _LOG.c.loan_id)
            .where(_LOG.c.action == _EDITED, _LOG.c.after.is_not(None))
            .order_by(_LOG.c.at)
        )
        .mappings()
        .all()
    )
    if entries:
        op.bulk_insert(_EDITS, [_edit(entry) for entry in entries])
    op.drop_index(op.f("ix_staff_actions_patron_id"), table_name="staff_actions")
    op.drop_index(op.f("ix_staff_actions_by_user_id"), table_name="staff_actions")
    op.drop_index(op.f("ix_staff_actions_at"), table_name="staff_actions")
    op.drop_table("staff_actions")


def _entry(edit: sa.RowMapping) -> dict[str, object]:
    """One due date edit as the log's entry, its dates as `staff_log` writes them."""
    due_from = edit["due_from"]
    return {
        "at": edit["at"],
        "by_user_id": edit["by_user_id"],
        "action": _EDITED,
        "patron_id": None,
        "loan_id": edit["loan_id"],
        "field": "due_at",
        "before": None if due_from is None else _written(due_from),
        "after": _written(edit["due_to"]),
    }


def _edit(entry: sa.RowMapping) -> dict[str, object]:
    """One log entry of a due date edit as `loan_due_edits` held it."""
    before = entry["before"]
    return {
        "loan_id": entry["loan_id"],
        "at": entry["at"],
        "due_from": None if before is None else _read(before),
        "due_to": _read(entry["after"]),
        "by_user_id": entry["by_user_id"],
    }


def _datetime(value: object) -> datetime:
    """A timestamp as the driver read it: a `datetime`, or on SQLite under a
    plain `sa.table` column, possibly its stored text."""
    return value if isinstance(value, datetime) else datetime.fromisoformat(str(value))


def _written(value: object) -> str:
    """A naive UTC time as `staff_log` writes one: ISO 8601 with its `Z`."""
    return f"{_datetime(value).isoformat()}Z"


def _read(value: str) -> datetime:
    """A time `_written` wrote, naive UTC again."""
    return datetime.fromisoformat(value.removesuffix("Z"))
