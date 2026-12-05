"""A record names the typed catalogue it came from.

Revision ID: e8c4b19a2f6d
Revises: d2f18f1aa623
Create Date: 2026-11-26

`instances` gains `record_typed_catalogue`, beside the provenance pair, a key of
`catalogue_targets` (owner, Q219). Why it is a key rather than the label, and why
removing the catalogue nulls it rather than taking the record, is on
`models.Instance`.

**No backfill.** A record filed from a typed catalogue before this revision has no
origin at all, since the origin did not know one, so nothing says which it was.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e8c4b19a2f6d"
down_revision: str | Sequence[str] | None = "d2f18f1aa623"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_FOREIGN_KEY = "fk_instances_record_typed_catalogue"

#: The column this revision adds to `instances`, which no book row ever held:
#: an archive taken before it carries none, and restores null.
COLUMN = "record_typed_catalogue"


def upgrade() -> None:
    # A batch, because SQLite adds a foreign key only by rebuilding the table, and
    # the rebuild keeps AUTOINCREMENT only when told: without it a deleted
    # instance's id, which names its cover file, is drawn again.
    with op.batch_alter_table("instances", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column(COLUMN, sa.String(32), nullable=True))
        batch.create_foreign_key(_FOREIGN_KEY, "catalogue_targets", [COLUMN], ["source"], ondelete="SET NULL")


def downgrade() -> None:
    with op.batch_alter_table("instances", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_constraint(_FOREIGN_KEY, type_="foreignkey")
        batch.drop_column(COLUMN)
