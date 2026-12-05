"""Loan terms bound requests

Revision ID: f841c5a2d9e7
Revises: d844f2a6c1e8
Create Date: 2026-12-04

The request doors read `max_open_requests` alone (ticket 841, phase 5), where
before the patron's own door read five wherever it was null. Every row keyed
by no collection, the default's and each category's own, takes the five it
was held to, so no patron loses the bound by this upgrade. A row naming a
collection carries no limit (`ck_loan_rules_shelf_sets_no_limits`) and is
left as it is.

Downgrade changes nothing: a five stored here cannot be told from one an
admin typed. The patron's door at the revision before reads five for null
anyway; the desk keeps the five, where before it read null as no limit.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "f841c5a2d9e7"
down_revision: str | Sequence[str] | None = "d844f2a6c1e8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Five frozen here rather than read off `circulation.DEFAULT_RULE`, so the
    # revision stays what it installed.
    op.execute(
        "UPDATE loan_rules SET max_open_requests = 5 "
        "WHERE collection_id IS NULL AND max_open_requests IS NULL"
    )


def downgrade() -> None:
    pass
