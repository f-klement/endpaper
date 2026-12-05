"""A patron waits for a title whose every copy is out.

Revision ID: d843b6e1a7c4
Revises: c825f27a1b3e
Create Date: 2026-11-30

`holds`, one row per patron waiting for one title (ticket 843, owner Q198 to
Q205): the instance, the patron, the door that placed it, its state, and the
dates a patron may set. `uq_holds_one_waiting_per_patron_title` allows one
waiting row per patron per title. AUTOINCREMENT on SQLite, so no id is handed
out twice. `ck_pickups_source` widens to `hold`, the pickup a copy coming in
files for the first in line, and `pickups` gains `over_limit_by_user_id`, the
admin who put a copy aside past the patron's limit (Q145): one batch rebuild
of `pickups` that passes `sqlite_autoincrement`, which reflection cannot see,
and drops and recreates the partial index around it for the reason
`f009f139047c` gives.

**Downgrade refuses while any hold or any pickup of source `hold` exists**,
rather than drop a queue patrons are standing in. It drops a pickup's
`over_limit_by_user_id` with the traces it holds, which the revision before
had nowhere to keep.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d843b6e1a7c4"
down_revision: str | Sequence[str] | None = "c825f27a1b3e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than built from the enums, for the reason `c9a5f27b3e41`
#: gives: a revision says what it installed on the day it ran.
_WAITING = "state IN ('waiting')"
_STATE = "state IN ('waiting', 'filled', 'cancelled', 'expired')"
_SOURCE = "source IN ('patron', 'lectern', 'desk')"
_PICKUP_LIVE = "state IN ('requested', 'fetching', 'ready')"
_PICKUP_WIDE = "source IN ('lectern', 'approval', 'desk', 'patron', 'hold')"
_PICKUP_NARROW = "source IN ('lectern', 'approval', 'desk', 'patron')"
_PICKUP_INDEX = "uq_pickups_one_live_per_book"
_PICKUP_SOURCE = "ck_pickups_source"
_PICKUP_OVERRIDE = "over_limit_by_user_id"


def _rebuild_pickups(check: str, *, override: bool) -> None:
    op.drop_index(_PICKUP_INDEX, table_name="pickups")
    with op.batch_alter_table("pickups", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_constraint(_PICKUP_SOURCE, type_="check")
        batch.create_check_constraint(_PICKUP_SOURCE, check)
        if override:
            batch.add_column(sa.Column(_PICKUP_OVERRIDE, sa.Integer(), nullable=True))
            batch.create_foreign_key("fk_pickups_over_limit_by_user_id", "users", [_PICKUP_OVERRIDE], ["id"])
        else:
            batch.drop_column(_PICKUP_OVERRIDE)
    op.create_index(
        _PICKUP_INDEX,
        "pickups",
        ["book_id"],
        unique=True,
        sqlite_where=sa.text(_PICKUP_LIVE),
        postgresql_where=sa.text(_PICKUP_LIVE),
    )


def upgrade() -> None:
    _rebuild_pickups(_PICKUP_WIDE, override=True)
    op.create_table(
        "holds",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("instance_id", sa.Integer(), nullable=False),
        sa.Column("patron_id", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("state", sa.String(length=20), server_default="waiting", nullable=False),
        sa.Column("placed_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("placed_by_user_id", sa.Integer(), nullable=True),
        sa.Column("over_limit_by_user_id", sa.Integer(), nullable=True),
        sa.Column("not_wanted_after", sa.Date(), nullable=True),
        sa.Column("suspended_until", sa.Date(), nullable=True),
        sa.Column("closed_at", sa.DateTime(), nullable=True),
        sa.Column("closed_by_user_id", sa.Integer(), nullable=True),
        sa.Column("pickup_id", sa.Integer(), nullable=True),
        sa.CheckConstraint(_STATE, name="ck_holds_state"),
        sa.CheckConstraint(_SOURCE, name="ck_holds_source"),
        sa.CheckConstraint(f"({_WAITING}) = (closed_at IS NULL)", name="ck_holds_closed"),
        sa.ForeignKeyConstraint(
            ["instance_id"], ["instances.id"], name="fk_holds_instance_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["patron_id"], ["patrons.id"]),
        sa.ForeignKeyConstraint(["placed_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["over_limit_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["closed_by_user_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["pickup_id"], ["pickups.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_holds_patron_id"), "holds", ["patron_id"])
    op.create_index("ix_holds_walk", "holds", ["instance_id", "state", "placed_at", "id"])
    op.create_index(
        "uq_holds_one_waiting_per_patron_title",
        "holds",
        ["instance_id", "patron_id"],
        unique=True,
        sqlite_where=sa.text(_WAITING),
        postgresql_where=sa.text(_WAITING),
    )


def downgrade() -> None:
    bind = op.get_bind()
    holds = bind.execute(sa.text("SELECT COUNT(*) FROM holds")).scalar_one()
    filled = bind.execute(sa.text("SELECT COUNT(*) FROM pickups WHERE source = 'hold'")).scalar_one()
    if holds or filled:
        raise RuntimeError(
            "Patrons are in a title's queue, or a copy is put aside for one, and the revision before "
            "this one has no queue to keep them in. Delete every hold and every pickup of source hold "
            "first, then downgrade."
        )
    op.drop_index("uq_holds_one_waiting_per_patron_title", table_name="holds")
    op.drop_index("ix_holds_walk", table_name="holds")
    op.drop_index(op.f("ix_holds_patron_id"), table_name="holds")
    op.drop_table("holds")
    _rebuild_pickups(_PICKUP_NARROW, override=False)
