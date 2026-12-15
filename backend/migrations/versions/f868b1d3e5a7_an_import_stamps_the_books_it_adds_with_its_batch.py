"""An import stamps the Books it adds with its batch

Revision ID: f868b1d3e5a7
Revises: a878c2e4f6b1
Create Date: 2026-12-13

`import_batches` holds one row per CSV or MARC import that created Books, and
`books.import_batch_id` names it on each, so an admin can trash a whole import
(ticket 868). `models.ImportBatch` says why only a created Book is stamped.

**No backfill**: an import before this revision recorded nothing that says
which Books it added together, so those stay unstamped.

**The batch keeps `AUTOINCREMENT`** through `table_kwargs`, for the reason
`0850786d1753` gives: on SQLite each batch rebuilds the table.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f868b1d3e5a7"
down_revision: str | Sequence[str] | None = "a878c2e4f6b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FK = "fk_books_import_batch_id"
_INDEX = "ix_books_import_batch_id"
#: Written out rather than built from `enums.RecordOrigin`, for the reason
#: `c9a5f27b3e41` gives: a revision says what it installed on the day it ran.
_ORIGIN = "origin IN ('csv_import', 'marc_import')"


def upgrade() -> None:
    op.create_table(
        "import_batches",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("origin", sa.String(length=20), nullable=False),
        sa.Column("run_by_user_id", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("books_added", sa.Integer(), server_default="0", nullable=False),
        sa.CheckConstraint(_ORIGIN, name="ck_import_batches_origin"),
        sa.ForeignKeyConstraint(["run_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_import_batches_id", "import_batches", ["id"])

    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("import_batch_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(_FK, "import_batches", ["import_batch_id"], ["id"])
    op.create_index(_INDEX, "books", ["import_batch_id"])


def downgrade() -> None:
    op.drop_index(_INDEX, table_name="books")
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_constraint(_FK, type_="foreignkey")
        batch.drop_column("import_batch_id")

    op.drop_index("ix_import_batches_id", table_name="import_batches")
    op.drop_table("import_batches")
