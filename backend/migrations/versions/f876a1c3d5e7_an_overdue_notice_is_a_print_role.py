"""An overdue notice is a print role

Revision ID: f876a1c3d5e7
Revises: f887c2a5e1d3
Create Date: 2026-12-13

Ticket 876: the patron overdue notice queues a printed notice for a patron
with no usable email address, as a job of the `overdue_notice` role. The role
checks of `print_jobs` and `print_role_layouts` are written wider; no layout is
offered for the new role, so no row of the second names it yet, but the two
checks name the same roles, as `models` declares them. The kind check of
`patron_messages` is written wider too: a printed notice marked printed is
logged as an `overdue_letter` (ticket 891, owner Q353).

**The batches on `print_jobs` and `patron_messages` keep `AUTOINCREMENT`**
through `table_kwargs`, for the reason `0850786d1753` gives: on SQLite each
batch rebuilds the table.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "f876a1c3d5e7"
down_revision: str | Sequence[str] | None = "f887c2a5e1d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than read from `enums`, for the reason `c9a5f27b3e41`
#: gives: a revision says what it installed on the day it ran.
_ROLE_WAS = "role IN ('pickup_slip', 'spine_label', 'item_label', 'library_card')"
_ROLE = "role IN ('pickup_slip', 'spine_label', 'item_label', 'library_card', 'overdue_notice')"
_KINDS_WERE = (
    "'patron_mail', 'pickup_ready', 'pickup_lapsing', 'due_soon', 'expiry', 'contact_changed', "
    "'email_changed', 'email_code', 'invite_code', 'reset_code', 'password_changed', 'typed_request'"
)
_KIND_WAS = f"kind IN ({_KINDS_WERE})"
_KIND = f"kind IN ({_KINDS_WERE}, 'overdue_letter')"


def _kind_check(check: str) -> None:
    with op.batch_alter_table("patron_messages", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_constraint("ck_patron_messages_kind", type_="check")
        batch.create_check_constraint("ck_patron_messages_kind", check)


def _role_check(check: str) -> None:
    with op.batch_alter_table("print_role_layouts") as batch:
        batch.drop_constraint("ck_print_role_layouts_role", type_="check")
        batch.create_check_constraint("ck_print_role_layouts_role", check)
    with op.batch_alter_table("print_jobs", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_constraint("ck_print_jobs_role", type_="check")
        batch.create_check_constraint("ck_print_jobs_role", check)


def upgrade() -> None:
    _role_check(_ROLE)
    _kind_check(_KIND)


def downgrade() -> None:
    op.execute("DELETE FROM patron_messages WHERE kind = 'overdue_letter'")
    _kind_check(_KIND_WAS)
    # A notice job has nowhere to go under the narrower check. Its items go
    # first, since a connection without foreign keys on cascades nothing.
    op.execute(
        "DELETE FROM print_job_items "
        "WHERE job_id IN (SELECT id FROM print_jobs WHERE role = 'overdue_notice')"
    )
    op.execute("DELETE FROM print_jobs WHERE role = 'overdue_notice'")
    _role_check(_ROLE_WAS)
