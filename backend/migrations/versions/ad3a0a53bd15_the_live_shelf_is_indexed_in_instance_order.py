"""The live shelf is indexed in instance order

Revision ID: ad3a0a53bd15
Revises: d825b2a7c4e1
Create Date: 2026-11-28

`ix_books_deleted_at_instance_id` on `books (deleted_at, instance_id)`.
`models.Book` says why. An index alone is added, so no batch mode: `books` is
not rebuilt on either engine.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "ad3a0a53bd15"
down_revision: str | Sequence[str] | None = "d825b2a7c4e1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDEX = "ix_books_deleted_at_instance_id"


def upgrade() -> None:
    op.create_index(_INDEX, "books", ["deleted_at", "instance_id"])


def downgrade() -> None:
    op.drop_index(_INDEX, table_name="books")
