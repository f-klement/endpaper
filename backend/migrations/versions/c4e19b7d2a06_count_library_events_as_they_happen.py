"""Count library events as they happen

Revision ID: c4e19b7d2a06
Revises: a2356bc99f9c
Create Date: 2026-12-01

`tally_months`, `tally_days` and `tally_hours` (`models.TallyMonth` and its
two neighbours), which `tallies` writes in the transaction of each event
(analytics phase A2, owner Q212 to Q214), and `statistics_epoch`, the instant
this revision ran.

**The months before the epoch are reconstructed**, once, here: from
`circulation_months`, what deleted loans left, from the loans still kept, and
from the copies still held or withdrawn, added in the month of `added_at`.
A reconstructed month carries the copy's collection, its shelf's restriction
and its format as they are at upgrade rather than at the loan, no door, no
addition's origin and no day or hour, and its renewals and late returns count
in the month of issue where `circulation_months` filed them so. The epoch is
what marks those months as reconstructed. A private copy counts nowhere, as at
the event.

**It counts more than live counting does, and less.** A kept loan closed by
a trash or a merge has `returned_at` set by `lending.close`, so it is
reconstructed as a return, where live counting counts no return for it. And
`circulation_months` holds no returns and no loan days, so a reconstructed
month's returns and mean loan time (CIR4, CIR7) cover the kept loans alone.
A purged copy's addition is gone with its row.
"""

from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import sqlalchemy as sa
from alembic import op

revision: str = "c4e19b7d2a06"
down_revision: str | Sequence[str] | None = "a2356bc99f9c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The key of one reconstructed month row: year, month, measure, restricted,
#: collection id, format, patron category id, borrower kind.
Key = tuple[int, int, str, bool, int, str, int, str]


def upgrade() -> None:
    op.create_table(
        "tally_months",
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("month", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("measure", sa.String(length=32), nullable=False),
        sa.Column("restricted", sa.Boolean(), autoincrement=False, nullable=False),
        sa.Column("collection_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("format", sa.String(length=40), nullable=False),
        sa.Column("patron_category_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("borrower_kind", sa.String(length=40), nullable=False),
        sa.Column("door", sa.String(length=40), nullable=False),
        sa.Column("detail", sa.String(length=40), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("collection_name", sa.String(length=80), nullable=True),
        sa.Column("value", sa.Integer(), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("month >= 1 AND month <= 12", name="ck_tally_months_month"),
        sa.CheckConstraint("value >= 0", name="ck_tally_months_value"),
        sa.PrimaryKeyConstraint(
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
        ),
    )
    op.create_table(
        "tally_days",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("measure", sa.String(length=32), nullable=False),
        sa.Column("restricted", sa.Boolean(), autoincrement=False, nullable=False),
        sa.Column("value", sa.Integer(), nullable=False),
        sa.CheckConstraint("value >= 0", name="ck_tally_days_value"),
        sa.PrimaryKeyConstraint("day", "measure", "restricted"),
    )
    op.create_table(
        "tally_hours",
        sa.Column("year", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("month", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("weekday", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("hour", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("measure", sa.String(length=32), nullable=False),
        sa.Column("restricted", sa.Boolean(), autoincrement=False, nullable=False),
        sa.Column("value", sa.Integer(), nullable=False),
        sa.CheckConstraint("month >= 1 AND month <= 12", name="ck_tally_hours_month"),
        sa.CheckConstraint("weekday >= 1 AND weekday <= 7", name="ck_tally_hours_weekday"),
        sa.CheckConstraint("hour >= 0 AND hour <= 23", name="ck_tally_hours_hour"),
        sa.CheckConstraint("value >= 0", name="ck_tally_hours_value"),
        sa.PrimaryKeyConstraint("year", "month", "weekday", "hour", "measure", "restricted"),
    )
    _backfill(op.get_bind(), datetime.now(UTC).replace(tzinfo=None))


def downgrade() -> None:
    op.execute("DELETE FROM settings WHERE key = 'statistics_epoch'")
    op.drop_table("tally_hours")
    op.drop_table("tally_days")
    op.drop_table("tally_months")


def _backfill(connection: sa.Connection, epoch: datetime) -> None:
    """Reconstruct every month before `epoch` and write the epoch."""
    zone = _zone(
        connection.execute(sa.text("SELECT value FROM settings WHERE key = 'library_time_zone'")).scalar()
    )
    counts = reconstructed(
        connection.execute(
            sa.text(
                "SELECT m.year, m.month, m.issued, m.renewed, m.returned_late,"
                " b.collection_id, b.format, b.is_private"
                " FROM circulation_months m LEFT JOIN books b ON b.id = m.book_id"
            )
        ).all(),
        connection.execute(
            sa.text(
                "SELECT l.loaned_at, l.due_at, l.returned_at, l.renewals, l.loaned_to_patron_id,"
                " l.loaned_to_user_id, p.category_id, b.collection_id, b.format"
                " FROM loans l JOIN books b ON b.id = l.book_id"
                " LEFT JOIN patrons p ON p.id = l.loaned_to_patron_id"
                " WHERE b.is_private = :no AND l.loaned_at < :epoch"
            ),
            {"no": False, "epoch": epoch},
        ).all(),
        zone,
        restricted=frozenset(
            connection.execute(sa.text("SELECT id FROM collections WHERE access = 'restricted'")).scalars()
        ),
        copies=connection.execute(
            sa.text(
                "SELECT added_at, collection_id, format FROM books"
                " WHERE is_private = :no AND ownership IN ('owned', 'withdrawn') AND added_at < :epoch"
            ),
            {"no": False, "epoch": epoch},
        ).all(),
    )
    names: dict[int, str] = dict(connection.execute(sa.text("SELECT id, name FROM collections")).all())
    rows = [_row(key, value, names) for key, value in counts.items() if value]
    if rows:
        connection.execute(sa.table("tally_months", *(sa.column(name) for name in rows[0])).insert(), rows)
    connection.execute(
        sa.text("INSERT INTO settings (key, value) VALUES ('statistics_epoch', :epoch)"),
        {"epoch": epoch.isoformat()},
    )


def reconstructed(
    months: Iterable[Sequence[Any]],
    loans: Iterable[Sequence[Any]],
    zone: tzinfo,
    *,
    restricted: frozenset[int] = frozenset(),
    copies: Iterable[Sequence[Any]] = (),
) -> Counter[Key]:
    """The month counts `circulation_months`, the kept loans and the held copies give, keyed as `Key`.

    A month of `circulation_months` whose copy is gone counts under no
    collection and no format; one whose copy is private now counts nowhere.
    `restricted` holds the ids of the restricted collections at upgrade.
    """
    counts: Counter[Key] = Counter()
    for year, month, issued, renewed, late, collection_id, form, private in months:
        if private:
            continue
        base = (collection_id in restricted, collection_id or 0, form or "", 0, "")
        for measure, value in (("issued", issued), ("renewed", renewed), ("returned_late", late)):
            counts[(year, month, measure, *base)] += value
    for loan in loans:
        _count_a_loan(counts, loan, zone, restricted)
    _count_additions(counts, copies, zone, restricted)
    return counts


def _count_additions(
    counts: Counter[Key], copies: Iterable[Sequence[Any]], zone: tzinfo, restricted: frozenset[int]
) -> None:
    """One addition per copy held or withdrawn, in the month of its `added_at`, with no origin."""
    for added_at, collection_id, form in copies:
        added = _local(_naive(added_at), zone)
        key = (
            added.year,
            added.month,
            "added",
            collection_id in restricted,
            collection_id or 0,
            form or "",
            0,
            "",
        )
        counts[key] += 1


def _count_a_loan(
    counts: Counter[Key], loan: Sequence[Any], zone: tzinfo, restricted: frozenset[int]
) -> None:
    loaned_at, due_at, returned_at, renewals, patron_id, user_id, category_id, collection_id, form = loan
    kind = "patron" if patron_id is not None else "member" if user_id is not None else "named"
    dims = (collection_id in restricted, collection_id or 0, form or "", category_id or 0, kind)
    issued = _local(_naive(loaned_at), zone)
    counts[(issued.year, issued.month, "issued", *dims)] += 1
    counts[(issued.year, issued.month, "renewed", *dims)] += renewals
    if returned_at is None:
        return
    back = _naive(returned_at)
    returned = _local(back, zone)
    counts[(returned.year, returned.month, "returned", *dims)] += 1
    counts[(returned.year, returned.month, "loan_days", *dims)] += max((back - _naive(loaned_at)).days, 0)
    late = due_at is not None and back > _naive(due_at)
    counts[(returned.year, returned.month, "returned_late", *dims)] += int(late)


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


def _row(key: Key, value: int, names: dict[int, str]) -> dict[str, Any]:
    year, month, measure, restricted, collection_id, form, category_id, kind = key
    return {
        "year": year,
        "month": month,
        "measure": measure,
        "restricted": restricted,
        "collection_id": collection_id,
        "format": form,
        "patron_category_id": category_id,
        "borrower_kind": kind,
        "door": "",
        "detail": "",
        "currency": "",
        "collection_name": names.get(collection_id),
        "value": value,
        "amount_minor": 0,
    }
