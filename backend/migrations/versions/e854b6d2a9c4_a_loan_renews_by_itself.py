"""A loan renews by itself

Revision ID: e854b6d2a9c4
Revises: c858e2a4b6d1
Create Date: 2026-12-18

Ticket 854 (owner, Q393): `loan_rules.auto_renews`, whether a category's loans
renew by themselves before they fall due, off on every row there;
`patrons.wants_auto_renewal`, a patron's opt out, on for every patron there;
and `loans.auto_renewal_tried_for`, the due date the run last tried a loan at,
null on every loan there. `models` says what each column holds. The kind check
of `patron_messages` is written wider by `auto_renewal`, the digest's mail.
**The batch on `patron_messages` keeps `AUTOINCREMENT`** through
`table_kwargs`, for the reason `0850786d1753` gives. The downgrade drops the
three columns, and the log rows of the digest: the revision before kept neither.
"""

from collections.abc import Sequence
from typing import Final

import sqlalchemy as sa
from alembic import op

revision: str = "e854b6d2a9c4"
down_revision: str | Sequence[str] | None = "c858e2a4b6d1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than read from `enums`, for the reason `c9a5f27b3e41`
#: gives: a revision says what it installed on the day it ran.
_KINDS_WERE = (
    "'patron_mail', 'pickup_ready', 'pickup_lapsing', 'due_soon', 'expiry', 'contact_changed', "
    "'email_changed', 'email_code', 'invite_code', 'reset_code', 'password_changed', 'typed_request', "
    "'overdue_letter'"
)
_KIND_WAS = f"kind IN ({_KINDS_WERE})"
_KIND = f"kind IN ({_KINDS_WERE}, 'auto_renewal')"
_INDEX = "uq_loan_rules_one_per_key"

#: Passed to both batches over `patrons` for `b885c2e4a1d7`'s reason: a SQLite
#: rebuild of `patrons` without it lets an erased patron's id go to the next patron.
_KEEPS_ITS_IDS: Final = {"sqlite_autoincrement": True}


def _kind_check(check: str) -> None:
    with op.batch_alter_table("patron_messages", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_constraint("ck_patron_messages_kind", type_="check")
        batch.create_check_constraint("ck_patron_messages_kind", check)


def upgrade() -> None:
    # An added column alone is an ALTER, never a rebuild, so the expression
    # index of `loan_rules` survives without being dropped and made again.
    with op.batch_alter_table("loan_rules") as batch:
        batch.add_column(sa.Column("auto_renews", sa.Boolean(), server_default="0", nullable=False))
    with op.batch_alter_table("patrons", table_kwargs=_KEEPS_ITS_IDS) as batch:
        batch.add_column(sa.Column("wants_auto_renewal", sa.Boolean(), server_default="1", nullable=False))
    with op.batch_alter_table("loans") as batch:
        batch.add_column(sa.Column("auto_renewal_tried_for", sa.DateTime(), nullable=True))
    _kind_check(_KIND)


def downgrade() -> None:
    op.execute("DELETE FROM patron_messages WHERE kind = 'auto_renewal'")
    _kind_check(_KIND_WAS)
    with op.batch_alter_table("loans") as batch:
        batch.drop_column("auto_renewal_tried_for")
    with op.batch_alter_table("patrons", table_kwargs=_KEEPS_ITS_IDS) as batch:
        batch.drop_column("wants_auto_renewal")
    # A dropped column rebuilds the table on SQLite, whose reflection does not
    # see the expression index: dropped and made again outside the batch, as
    # `e851a4c7b2d3` does, or the rebuild loses it without a word.
    op.drop_index(_INDEX, table_name="loan_rules")
    with op.batch_alter_table("loan_rules") as batch:
        batch.drop_column("auto_renews")
    op.create_index(
        _INDEX,
        "loan_rules",
        [sa.text("coalesce(category_id, 0)"), sa.text("coalesce(collection_id, 0)")],
        unique=True,
    )
