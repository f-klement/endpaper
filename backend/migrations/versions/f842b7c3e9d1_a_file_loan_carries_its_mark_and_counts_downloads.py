"""A file loan carries the mark its delivered file holds, and counts its downloads.

Revision ID: f842b7c3e9d1
Revises: c3f7a19e5d42
Create Date: 2026-11-30

`mark` is random per loan; a loan already lent is given one here, so the
column can be NOT NULL and unique. The rebuild keeps AUTOINCREMENT, which
SQLite reflection cannot see.
"""

import secrets
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f842b7c3e9d1"
down_revision: str | Sequence[str] | None = "c3f7a19e5d42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KEEP: dict[str, object] = {"sqlite_autoincrement": True}


def upgrade() -> None:
    with op.batch_alter_table("digital_loans", table_kwargs=_KEEP) as batch:
        batch.add_column(sa.Column("mark", sa.String(16), nullable=True))
        batch.add_column(sa.Column("downloads", sa.Integer(), nullable=False, server_default="0"))
    bind = op.get_bind()
    loans = sa.table("digital_loans", sa.column("id", sa.Integer), sa.column("mark", sa.String))
    for (loan_id,) in bind.execute(sa.select(loans.c.id)).all():
        bind.execute(loans.update().where(loans.c.id == loan_id).values(mark=secrets.token_hex(8)))
    with op.batch_alter_table("digital_loans", table_kwargs=_KEEP) as batch:
        batch.alter_column("mark", existing_type=sa.String(16), nullable=False)
        batch.create_check_constraint("ck_digital_loans_downloads", "downloads >= 0")
        batch.create_index("uq_digital_loans_mark", ["mark"], unique=True)


def downgrade() -> None:
    with op.batch_alter_table("digital_loans", table_kwargs=_KEEP) as batch:
        batch.drop_index("uq_digital_loans_mark")
        batch.drop_constraint("ck_digital_loans_downloads", type_="check")
        batch.drop_column("downloads")
        batch.drop_column("mark")
