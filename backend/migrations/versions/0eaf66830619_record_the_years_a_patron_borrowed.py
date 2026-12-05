"""Record the years a patron borrowed

Revision ID: 0eaf66830619
Revises: e844b2d6f1a3
Create Date: 2026-12-02

`borrower_years` (`models.BorrowerYear`): one row per patron per calendar
year they borrowed in, which `tallies.count_borrower` writes at each issue
(analytics phase A5, owner Q215 B), so a year's active borrowers outlive the
loans the retention deletes.

**The years the kept loans show are written here**, once: each loan to a
patron on a copy that is not private, in the year of its issue in the
library's zone. A loan already deleted left no patron behind, so a year
before the tallies' epoch reads partial, as every tally figure does.
"""

from collections.abc import Sequence
from datetime import UTC, datetime, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import sqlalchemy as sa
from alembic import op

revision: str = "0eaf66830619"
down_revision: str | Sequence[str] | None = "e844b2d6f1a3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "borrower_years",
        sa.Column("patron_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.ForeignKeyConstraint(["patron_id"], ["patrons.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("patron_id", "year"),
    )
    _backfill(op.get_bind())


def downgrade() -> None:
    op.drop_table("borrower_years")


def _backfill(connection: sa.Connection) -> None:
    zone = _zone(
        connection.execute(sa.text("SELECT value FROM settings WHERE key = 'library_time_zone'")).scalar()
    )
    rows = connection.execute(
        sa.text(
            "SELECT l.loaned_to_patron_id, l.loaned_at FROM loans l JOIN books b ON b.id = l.book_id"
            " WHERE l.loaned_to_patron_id IS NOT NULL AND b.is_private = :no"
        ),
        {"no": False},
    )
    years = {(patron_id, _local(_naive(at), zone).year) for patron_id, at in rows}
    if years:
        connection.execute(
            sa.text("INSERT INTO borrower_years (patron_id, year) VALUES (:patron_id, :year)"),
            [{"patron_id": patron_id, "year": year} for patron_id, year in sorted(years)],
        )


def _naive(value: datetime | str) -> datetime:
    """A stored stamp: SQLite hands back the text, Postgres a datetime."""
    return value if isinstance(value, datetime) else datetime.fromisoformat(value)


def _local(at: datetime, zone: tzinfo) -> datetime:
    return at.replace(tzinfo=UTC).astimezone(zone)


def _zone(name: str | None) -> tzinfo:
    """The library's zone, as `schemas.library.zone_named` reads it, else UTC."""
    if not name:
        return UTC
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError, ValueError:
        return UTC
