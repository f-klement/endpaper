"""The history of this library's catalogue configuration: one writer, one reader.

Owner, Q215: every source configuration change is recorded, so an institution
can justify its configuration to somebody else. Forks, the list reset, the
seeded plan's order and switches, registry picks and drops, typed catalogues
and restores all land in `catalogue_roster_events` through `record`, and
no route updates or deletes a row. `backup.restore` alone replaces the table,
with the archive's rows, so the history is only as trustworthy as the archive;
`models.CatalogueRosterEvent` says what marks a restore.

**`record` adds and does not commit.** The row belongs to the change it
describes, so the caller commits both together or neither: a change with no
record, or a record of a change that rolled back, is the one state a history
must not hold. `registry.pick` and `drop` commit inside
`settings_store.set_json`, so their callers record before that call.
"""

import json
from collections.abc import Mapping
from typing import Any, Final, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from enums import RosterAction
from models import ROSTER_SNAPSHOT_MAX_BYTES, CatalogueRosterEvent

#: The widest snapshot `record` accepts on either side, in UTF-8 bytes of its
#: JSON. The database refuses the same bound for a restore, which writes
#: through Core; refusing here first turns an oversize write into a
#: `ValueError` naming the side rather than an integrity error at commit.
MAX_SNAPSHOT_BYTES: Final = ROSTER_SNAPSHOT_MAX_BYTES


class Actor(Protocol):
    """Who a history row names: an account, or the restoring admin's id and name
    read before a restore replaced the accounts table, which no `User` row may
    stand in for, since a `User(...)` site is an account door."""

    @property
    def id(self) -> int: ...

    @property
    def username(self) -> str: ...


def record(
    db: Session,
    *,
    actor: Actor,
    action: RosterAction,
    subject: str | None,
    before: Mapping[str, Any] | None,
    after: Mapping[str, Any] | None,
) -> None:
    """Add one history row for a change `actor` is making, uncommitted.

    `subject` is a source key, a registry value or a typed key, and None for a
    list action. `before` and `after` are the changed row's fields on each
    side, None where there was no row. Raises `ValueError` when either side's
    JSON exceeds `MAX_SNAPSHOT_BYTES`, and adds nothing then.
    """
    db.add(
        CatalogueRosterEvent(
            actor_user_id=actor.id,
            actor_name=actor.username,
            action=action,
            subject=subject,
            before_json=_snapshot("before", before),
            after_json=_snapshot("after", after),
        )
    )


def entries(db: Session, limit: int) -> list[CatalogueRosterEvent]:
    """The newest `limit` history rows, newest first.

    Ordered by id, which is insertion order: `changed_at` is the transaction's
    time on Postgres, so two records committed together share it.
    """
    newest = select(CatalogueRosterEvent).order_by(CatalogueRosterEvent.id.desc()).limit(limit)
    return list(db.scalars(newest))


def _snapshot(side: str, fields: Mapping[str, Any] | None) -> str | None:
    """One side as JSON with sorted keys, or None; refused past the bound.

    `ensure_ascii` is left on, so the bytes are the characters and a NUL is
    escaped, which the database's NUL rule relies on.
    """
    if fields is None:
        return None
    encoded = json.dumps(dict(fields), sort_keys=True, default=str)
    if len(encoded.encode("utf-8")) > MAX_SNAPSHOT_BYTES:
        raise ValueError(f"the {side} snapshot is {len(encoded)} bytes, over {MAX_SNAPSHOT_BYTES}")
    return encoded
