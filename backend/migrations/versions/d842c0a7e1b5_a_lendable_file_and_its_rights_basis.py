"""A file library mode may lend, and the rights basis it is lent on.

Revision ID: d842c0a7e1b5
Revises: c5a2e9f17d34
Create Date: 2026-11-29

`digital_copies` holds one row per Book: the path of its file inside the store
the operator mounts, the basis an admin attested, and who attested it and when.
The bounds are spelled out rather than imported, so a later change to a
constant cannot change what this revision installed.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from dialect import DialectSQL

revision: str = "d842c0a7e1b5"
down_revision: str | Sequence[str] | None = "c5a2e9f17d34"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STORE_PATH_MAX = 1024
_LICENCE_ID_MAX = 64


def _length_arms(column: str, ceiling: int) -> dict[str, str]:
    return {
        "sqlite": f"length({column}) > 0 AND length({column}) <= {ceiling}"
        f" AND length(CAST({column} AS BLOB)) <= {4 * ceiling}",
        "postgresql": f"length({column}) > 0 AND length({column}) <= {ceiling}"
        f" AND octet_length({column}) <= {4 * ceiling}",
    }


def _bounds() -> DialectSQL:
    path = _length_arms("store_path", _STORE_PATH_MAX)
    licence = _length_arms("licence_id", _LICENCE_ID_MAX)
    return DialectSQL(
        **{engine: f"{path[engine]} AND (licence_id IS NULL OR ({licence[engine]}))" for engine in path}
    )


def upgrade() -> None:
    op.create_table(
        "digital_copies",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("book_id", sa.Integer(), nullable=False),
        sa.Column("store_path", sa.String(length=_STORE_PATH_MAX), nullable=False),
        sa.Column("rights_basis", sa.String(length=20), nullable=True),
        sa.Column("licence_id", sa.String(length=_LICENCE_ID_MAX), nullable=True),
        sa.Column("copies_held", sa.Integer(), nullable=True),
        sa.Column("attested_by_user_id", sa.Integer(), nullable=True),
        sa.Column("attested_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(_bounds(), name="ck_digital_copies_bounds"),
        sa.CheckConstraint(
            "rights_basis IS NULL OR rights_basis IN"
            " ('public_domain', 'open_licence', 'own_work', 'licensed')",
            name="ck_digital_copies_rights_basis",
        ),
        sa.CheckConstraint(
            "(COALESCE(rights_basis, '') = 'open_licence') = (licence_id IS NOT NULL)"
            " AND (COALESCE(rights_basis, '') = 'licensed') = (copies_held IS NOT NULL)"
            " AND COALESCE(copies_held, 1) >= 1"
            " AND (rights_basis IS NULL) = (attested_at IS NULL)",
            name="ck_digital_copies_basis",
        ),
        sa.ForeignKeyConstraint(["book_id"], ["books.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["attested_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_digital_copies_id"), "digital_copies", ["id"])
    op.create_index("uq_digital_copies_book_id", "digital_copies", ["book_id"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_digital_copies_book_id", table_name="digital_copies")
    op.drop_index(op.f("ix_digital_copies_id"), table_name="digital_copies")
    op.drop_table("digital_copies")
