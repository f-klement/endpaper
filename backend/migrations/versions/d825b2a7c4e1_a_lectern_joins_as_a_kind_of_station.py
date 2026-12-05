"""A Lectern joins as a kind of station, and every pass records when it ends

Revision ID: d825b2a7c4e1
Revises: a828e1f04c7d
Create Date: 2026-11-28

`stations.kind` tells a scanning station from a Lectern, the catalogue terminal
for visitors (ticket 825), and `stations.expires_at` is when an enrolled
device's pass ends. `models.Station` says why both are on this table.

Every row existing today is a station, so `kind` defaults to one. A station
enrolled before this revision held a token that lapsed a fixed 30 days after
`enrolled_at`, so its `expires_at` is written as exactly that, and a station
that worked yesterday still works today and ends when it would have.
"""

from collections.abc import Sequence
from datetime import timedelta

import sqlalchemy as sa
from alembic import op

revision: str = "d825b2a7c4e1"
down_revision: str | Sequence[str] | None = "a828e1f04c7d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported, so the revision stays what it installed.
_STATION_TOKEN_DAYS = 30
_KIND = "kind IN ('station', 'visitor')"
_ENDS_WITH_ENROLMENT = (
    "(enrolled_at IS NULL AND expires_at IS NULL) OR (enrolled_at IS NOT NULL AND expires_at IS NOT NULL)"
)

_stations = sa.table(
    "stations",
    sa.column("id", sa.Integer()),
    sa.column("enrolled_at", sa.DateTime()),
    sa.column("expires_at", sa.DateTime()),
)


def upgrade() -> None:
    # `sqlite_autoincrement` on every rebuild: `models.Station` has why a
    # station's id is never handed out twice, and reflection cannot see it.
    with op.batch_alter_table("stations", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("kind", sa.String(length=8), server_default="station", nullable=False))
        batch.add_column(sa.Column("expires_at", sa.DateTime(), nullable=True))
    _backfill_the_pass()
    with op.batch_alter_table("stations", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.create_check_constraint("ck_stations_kind", _KIND)
        batch.create_check_constraint("ck_stations_pass", _ENDS_WITH_ENROLMENT)


def _backfill_the_pass() -> None:
    """Each enrolled row's end, read and written in Python, because date
    arithmetic is spelled differently on each engine and these rows are few."""
    bind = op.get_bind()
    enrolled = bind.execute(
        sa.select(_stations.c.id, _stations.c.enrolled_at).where(_stations.c.enrolled_at.is_not(None))
    ).all()
    for station_id, enrolled_at in enrolled:
        bind.execute(
            _stations.update()
            .where(_stations.c.id == station_id)
            .values(expires_at=enrolled_at + timedelta(days=_STATION_TOKEN_DAYS))
        )


def downgrade() -> None:
    # A Lectern is a row the older schema would read as a station acting as the
    # admin who joined it, so it is dropped rather than carried down.
    op.execute(sa.text("DELETE FROM stations WHERE kind = 'visitor'"))
    with op.batch_alter_table("stations", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_constraint("ck_stations_pass", type_="check")
        batch.drop_constraint("ck_stations_kind", type_="check")
        batch.drop_column("expires_at")
        batch.drop_column("kind")
