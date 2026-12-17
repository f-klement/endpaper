"""Licensed ebooks arrive as vendor record sets

Revision ID: f896b2c4d6e8
Revises: a871c0e5d505
Create Date: 2026-12-15

Ticket 896, phase 2. `record_sets` is a vendor's named set and
`record_set_loads` one file read into it; `books` gains `record_set_id` and
`record_set_key`, the record's `001`, unique within the set over every row.
`ck_books_ownership` gains `licensed` (owner Q325), which a Book holds exactly
when it belongs to a set. `models.RecordSet` and `models.Book` say why each
constraint is there. Nothing creates a set Book yet, so there is nothing to
backfill.

Downgrade refuses while a set Book exists rather than dropping it: a licensed
Book has no ownership the narrower list holds that would be true of it, and a
set's records are the vendor's to reload, not this revision's to rewrite.

**`books` keeps `AUTOINCREMENT`** through `table_kwargs`, for the reason
`0850786d1753` gives: on SQLite each batch rebuilds the table.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f896b2c4d6e8"
down_revision: str | Sequence[str] | None = "a871c0e5d505"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than built from the enums, for the reason `c9a5f27b3e41`
#: gives: a revision says what it installed on the day it ran.
_OWNERSHIP_BEFORE = "ownership IN ('owned', 'not_owned', 'unknown', 'withdrawn', 'lost')"
_OWNERSHIP_AFTER = "ownership IN ('owned', 'not_owned', 'unknown', 'withdrawn', 'lost', 'licensed')"
_KEYED = "(record_set_id IS NULL) = (record_set_key IS NULL)"
_LICENSED = "(record_set_id IS NULL) = (ownership <> 'licensed')"
_NOBODYS = (
    "record_set_id IS NULL OR (added_by_user_id IS NULL AND NOT is_private"
    " AND harvest_id IS NULL AND import_batch_id IS NULL)"
)
_KIND = "kind IN ('full', 'delta', 'deletes')"
_SERIALISATION = "serialisation IN ('iso2709', 'marcxml')"
_CHARSET = "charset IS NULL OR charset IN ('utf8', 'marc8', 'iso5426')"
_SOURCE = "source IN ('upload', 'folder')"
_COUNTS = (
    "position >= 0 AND records_seen >= 0 AND added >= 0 AND updated >= 0 AND withdrawn >= 0 AND refused >= 0"
)

_OWNERSHIP = "ck_books_ownership"
_FK = "fk_books_record_set_id"
_UNIQUE = "uq_books_record_set_key"


def upgrade() -> None:
    op.create_table(
        "record_sets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("name_folded", sa.String(length=160), nullable=False),
        sa.Column("vendor", sa.String(length=120), nullable=True),
        sa.Column("published", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("sru", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("oai", sa.Boolean(), server_default="0", nullable=False),
        sa.Column("public_note", sa.String(length=1000), nullable=True),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("published OR NOT (sru OR oai)", name="ck_record_sets_doors_nested"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    op.create_index("ix_record_sets_id", "record_sets", ["id"])
    op.create_index("uq_record_sets_name_folded", "record_sets", ["name_folded"], unique=True)

    op.create_table(
        "record_set_loads",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("record_set_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("serialisation", sa.String(length=10), nullable=False),
        sa.Column("charset", sa.String(length=10), nullable=True),
        sa.Column("source", sa.String(length=10), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("file_sha256", sa.String(length=64), nullable=False),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        sa.Column("run_by_user_id", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("records_seen", sa.Integer(), server_default="0", nullable=False),
        sa.Column("added", sa.Integer(), server_default="0", nullable=False),
        sa.Column("updated", sa.Integer(), server_default="0", nullable=False),
        sa.Column("withdrawn", sa.Integer(), server_default="0", nullable=False),
        sa.Column("refused", sa.Integer(), server_default="0", nullable=False),
        sa.CheckConstraint(_KIND, name="ck_record_set_loads_kind"),
        sa.CheckConstraint(_SERIALISATION, name="ck_record_set_loads_serialisation"),
        sa.CheckConstraint(_CHARSET, name="ck_record_set_loads_charset"),
        sa.CheckConstraint(_SOURCE, name="ck_record_set_loads_source"),
        sa.CheckConstraint(_COUNTS, name="ck_record_set_loads_counts"),
        sa.ForeignKeyConstraint(
            ["record_set_id"],
            ["record_sets.id"],
            name="fk_record_set_loads_record_set_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["run_by_user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    op.create_index("ix_record_set_loads_id", "record_set_loads", ["id"])
    op.create_index("ix_record_set_loads_record_set_id", "record_set_loads", ["record_set_id"])

    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("record_set_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("record_set_key", sa.String(length=128), nullable=True))
        batch.create_foreign_key(_FK, "record_sets", ["record_set_id"], ["id"], ondelete="RESTRICT")
        batch.drop_constraint(_OWNERSHIP, type_="check")
        batch.create_check_constraint(_OWNERSHIP, sa.text(_OWNERSHIP_AFTER))
        batch.create_check_constraint("ck_books_record_set_keyed", sa.text(_KEYED))
        batch.create_check_constraint("ck_books_licensed_is_a_sets", sa.text(_LICENSED))
        batch.create_check_constraint("ck_books_record_set_is_nobodys", sa.text(_NOBODYS))
    op.create_index(_UNIQUE, "books", ["record_set_id", "record_set_key"], unique=True)


def downgrade() -> None:
    # Refused rather than rewritten: the module docstring says why.
    licensed = op.get_bind().execute(sa.text("SELECT count(*) FROM books WHERE record_set_id IS NOT NULL"))
    if licensed.scalar_one():
        raise RuntimeError("Record sets still hold Books: withdraw and purge them before downgrading.")
    op.drop_index(_UNIQUE, table_name="books")
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_constraint("ck_books_record_set_is_nobodys", type_="check")
        batch.drop_constraint("ck_books_licensed_is_a_sets", type_="check")
        batch.drop_constraint("ck_books_record_set_keyed", type_="check")
        batch.drop_constraint(_OWNERSHIP, type_="check")
        batch.create_check_constraint(_OWNERSHIP, sa.text(_OWNERSHIP_BEFORE))
        batch.drop_constraint(_FK, type_="foreignkey")
        batch.drop_column("record_set_key")
        batch.drop_column("record_set_id")

    op.drop_index("ix_record_set_loads_record_set_id", table_name="record_set_loads")
    op.drop_index("ix_record_set_loads_id", table_name="record_set_loads")
    op.drop_table("record_set_loads")
    op.drop_index("uq_record_sets_name_folded", table_name="record_sets")
    op.drop_index("ix_record_sets_id", table_name="record_sets")
    op.drop_table("record_sets")
