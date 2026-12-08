"""Keep catalogue search terms that found nothing

Revision ID: d1a7c3e95b20
Revises: a12d5c7e9f30
Create Date: 2026-12-07

`search_terms` holds a catalogue search that found nothing, by a keyed digest
until it recurs on three days and by its folded term after (owner, Q227 B).
`models.SearchTerm` says why each column is there; a new table, so there is
nothing to backfill. The downgrade drops the rows with the table: the
revision before kept no term.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d1a7c3e95b20"
down_revision: str | Sequence[str] | None = "a12d5c7e9f30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_TERM = 200
_DIGEST = 64


def upgrade() -> None:
    op.create_table(
        "search_terms",
        sa.Column("digest", sa.String(length=_DIGEST), nullable=False),
        sa.Column("term", sa.String(length=_TERM), nullable=True),
        sa.Column("first_day", sa.Date(), nullable=False),
        sa.Column("last_day", sa.Date(), nullable=False),
        sa.Column("days", sa.Integer(), nullable=False),
        sa.CheckConstraint("days >= 1", name="ck_search_terms_days"),
        sa.PrimaryKeyConstraint("digest"),
    )
    op.create_index(op.f("ix_search_terms_first_day"), "search_terms", ["first_day"])


def downgrade() -> None:
    op.drop_index(op.f("ix_search_terms_first_day"), table_name="search_terms")
    op.drop_table("search_terms")
