"""A lendable file links the id its LCP encryption is held by.

Revision ID: a842e6d2c4f1
Revises: c825a2d1f0b3
Create Date: 2026-11-30

`digital_copies.lcp_content_id` names the publication on the library's Readium
LCP License Server, unique so one licence never opens two Books' files. Both
CHECKs are replaced: the bounds gain the column's ceiling, and the basis rule
refuses a link on a file nobody attested, which a restore would otherwise
admit. The bounds are spelled out rather than imported, as `d842c0a7e1b5`
spells them, so a later change to a constant cannot change this revision.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from dialect import DialectSQL

revision: str = "a842e6d2c4f1"
down_revision: str | Sequence[str] | None = "c825a2d1f0b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STORE_PATH_MAX = 1024
_LICENCE_ID_MAX = 64
_LCP_CONTENT_ID_MAX = 128

_BASIS = (
    "(COALESCE(rights_basis, '') = 'open_licence') = (licence_id IS NOT NULL)"
    " AND (COALESCE(rights_basis, '') = 'licensed') = (copies_held IS NOT NULL)"
    " AND COALESCE(copies_held, 1) >= 1"
    " AND (rights_basis IS NULL) = (attested_at IS NULL)"
)


def _length_arms(column: str, ceiling: int) -> dict[str, str]:
    return {
        "sqlite": f"length({column}) > 0 AND length({column}) <= {ceiling}"
        f" AND length(CAST({column} AS BLOB)) <= {4 * ceiling}",
        "postgresql": f"length({column}) > 0 AND length({column}) <= {ceiling}"
        f" AND octet_length({column}) <= {4 * ceiling}",
    }


def _bounds(*, linked: bool) -> DialectSQL:
    path = _length_arms("store_path", _STORE_PATH_MAX)
    licence = _length_arms("licence_id", _LICENCE_ID_MAX)
    content = _length_arms("lcp_content_id", _LCP_CONTENT_ID_MAX)
    return DialectSQL(
        **{
            engine: f"{path[engine]} AND (licence_id IS NULL OR ({licence[engine]}))"
            + (f" AND (lcp_content_id IS NULL OR ({content[engine]}))" if linked else "")
            for engine in path
        }
    )


def upgrade() -> None:
    with op.batch_alter_table("digital_copies") as batch:
        batch.add_column(sa.Column("lcp_content_id", sa.String(length=_LCP_CONTENT_ID_MAX), nullable=True))
        batch.drop_constraint("ck_digital_copies_bounds", type_="check")
        batch.drop_constraint("ck_digital_copies_basis", type_="check")
        batch.create_check_constraint("ck_digital_copies_bounds", _bounds(linked=True))
        batch.create_check_constraint(
            "ck_digital_copies_basis", _BASIS + " AND (lcp_content_id IS NULL OR rights_basis IS NOT NULL)"
        )
        batch.create_index("uq_digital_copies_lcp_content_id", ["lcp_content_id"], unique=True)


def downgrade() -> None:
    with op.batch_alter_table("digital_copies") as batch:
        batch.drop_index("uq_digital_copies_lcp_content_id")
        batch.drop_constraint("ck_digital_copies_basis", type_="check")
        batch.drop_constraint("ck_digital_copies_bounds", type_="check")
        batch.create_check_constraint("ck_digital_copies_basis", _BASIS)
        batch.create_check_constraint("ck_digital_copies_bounds", _bounds(linked=False))
        batch.drop_column("lcp_content_id")
