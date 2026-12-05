"""A copy remembers its labels were printed

Revision ID: c4e9a2f71d38
Revises: b5d0e3a17c42
Create Date: 2026-11-27

`books` gains `spine_label_printed_at` and `item_label_printed_at`, stamped when
a member confirms a sheet came out (`models.Book` says why two).

**No backfill.** A label printed before this revision was never confirmed, so
every existing row reads null and shows under "no label yet" until somebody
says otherwise: a stamp nobody confirmed would hide a copy that has none.

**The batch keeps `AUTOINCREMENT`** through `table_kwargs`, for the reason
`0850786d1753` gives: on SQLite each batch rebuilds the table.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4e9a2f71d38"
down_revision: str | Sequence[str] | None = "b5d0e3a17c42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STAMPS = ("spine_label_printed_at", "item_label_printed_at")


def upgrade() -> None:
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        for name in _STAMPS:
            batch.add_column(sa.Column(name, sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        for name in reversed(_STAMPS):
            batch.drop_column(name)
