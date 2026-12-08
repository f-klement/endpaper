"""A loan event names its station

Revision ID: a12d5c7e9f30
Revises: f3a9c1e07b52
Create Date: 2026-12-07

`tally_months.station_id` keys a loan, a renewal or a return by the station
it was made at (analytics phase A12, DEV3), by id alone. A key, so the primary
key grows by it; every row written before it counts at no station, which is
what the server default says.

The downgrade folds each station's rows into the row of no station before it
drops the column, so no count is lost: the revision before could not tell the
stations apart, and summed them.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a12d5c7e9f30"
down_revision: str | Sequence[str] | None = "f3a9c1e07b52"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than read from the model, so the revision stays what it installed.
_KEY_BEFORE = [
    "year",
    "month",
    "measure",
    "restricted",
    "collection_id",
    "format",
    "patron_category_id",
    "borrower_kind",
    "door",
    "detail",
    "currency",
]
_KEY_AFTER = [*_KEY_BEFORE[:9], "station_id", *_KEY_BEFORE[9:]]
#: Postgres's own name for the key `c4e19b7d2a06` created without one.
_PRIMARY = "tally_months_pkey"

#: Each station's rows added onto the row of no station with the same other
#: keys. SQLite parses `ON CONFLICT` after a `SELECT` only behind a `WHERE`,
#: which this one has.
_FOLD = sa.text(
    "INSERT INTO tally_months (year, month, measure, restricted, collection_id, format,"
    " patron_category_id, borrower_kind, door, station_id, detail, currency, collection_name,"
    " value, amount_minor)"
    " SELECT year, month, measure, restricted, collection_id, format, patron_category_id,"
    " borrower_kind, door, 0, detail, currency, MAX(collection_name), SUM(value), SUM(amount_minor)"
    " FROM tally_months WHERE station_id <> 0"
    " GROUP BY year, month, measure, restricted, collection_id, format, patron_category_id,"
    " borrower_kind, door, detail, currency"
    " ON CONFLICT (year, month, measure, restricted, collection_id, format, patron_category_id,"
    " borrower_kind, door, station_id, detail, currency) DO UPDATE SET"
    " value = tally_months.value + excluded.value,"
    " amount_minor = tally_months.amount_minor + excluded.amount_minor"
)


def _station_column(*, primary_key: bool) -> sa.Column[int]:
    return sa.Column(
        "station_id",
        sa.Integer(),
        primary_key=primary_key,
        autoincrement=False,
        nullable=False,
        server_default="0",
    )


def upgrade() -> None:
    if op.get_bind().dialect.name == "sqlite":
        with op.batch_alter_table("tally_months", recreate="always") as batch:
            # Batch copies the old key columns flagged `primary_key`, so the
            # new one is flagged too: unflagged, the twelve column key
            # disagrees with the eleven flags, which SQLAlchemy warns may
            # become an error.
            batch.add_column(_station_column(primary_key=True))
            batch.create_primary_key(_PRIMARY, _KEY_AFTER)
        return
    op.add_column("tally_months", _station_column(primary_key=False))
    op.drop_constraint(_PRIMARY, "tally_months", type_="primary")
    op.create_primary_key(_PRIMARY, "tally_months", _KEY_AFTER)


def downgrade() -> None:
    op.execute(_FOLD)
    op.execute("DELETE FROM tally_months WHERE station_id <> 0")
    if op.get_bind().dialect.name == "sqlite":
        with op.batch_alter_table("tally_months", recreate="always") as batch:
            batch.create_primary_key(_PRIMARY, _KEY_BEFORE)
            batch.drop_column("station_id")
        return
    op.drop_constraint(_PRIMARY, "tally_months", type_="primary")
    op.create_primary_key(_PRIMARY, "tally_months", _KEY_BEFORE)
    op.drop_column("tally_months", "station_id")
