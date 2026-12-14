"""A payment brought for another patron

Revision ID: a825f10c3b71
Revises: e9c4a7d1b350
Create Date: 2026-12-11

`receipts.for_another`, money another person brought to the desk for this
patron, and `receipts.payer_name`, that person's name where they agreed to be
named, with `ck_receipts_payer` (ticket 825, Q161). False and null on every
existing row: each was paid by its own patron.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a825f10c3b71"
down_revision: str | Sequence[str] | None = "e9c4a7d1b350"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PAYER = "ck_receipts_payer"
#: Written out rather than read from `models`, for the reason `c9a5f27b3e41`
#: gives: a revision says what it installed on the day it ran.
_PAYER_SQL = "payer_name IS NULL OR (for_another AND patron_id IS NOT NULL AND length(trim(payer_name)) > 0)"
_PAYER_NAME_MAX = 120


def upgrade() -> None:
    with op.batch_alter_table("receipts") as batch:
        batch.add_column(sa.Column("for_another", sa.Boolean(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("payer_name", sa.String(_PAYER_NAME_MAX), nullable=True))
        batch.create_check_constraint(_PAYER, _PAYER_SQL)


def downgrade() -> None:
    with op.batch_alter_table("receipts") as batch:
        batch.drop_constraint(_PAYER, type_="check")
        batch.drop_column("payer_name")
        batch.drop_column("for_another")
