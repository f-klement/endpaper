"""The hours carry their zone

Revision ID: b848e2d4c6f1
Revises: f848c3a1b5d7
Create Date: 2026-12-02

The library's time zone moves onto the library profile beside the opening
hours (owner, Q239 of ticket 848), whose save now always carries one. Before
it, the fees settings were its only writer, so a library that entered hours
and never opened fees stored hours no zone could read: no due date moved off
a closed day, and a reading room loan fell due at 23:59 UTC.

**Where hours are stored and no zone is, the server's zone becomes the
library's**, the zone the profile's editor offers: `TZ`, else the zone
`/etc/localtime` links to. Written out rather than imported from
`fees.server_zone`, for the reason `c9a5f27b3e41` gives. **Where neither names
a zone this image holds, nothing is written**: UTC there would read every
opening time in a zone nobody chose, so the install keeps today's behaviour
until an admin saves the profile. A zone already stored is an admin's answer
and is left as it is.

Downgrade leaves the row: the zone written is one an admin could have chosen
in the fees settings before this revision, and fees read it there.
"""

import os
from collections.abc import Sequence
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import sqlalchemy as sa
from alembic import op

revision: str = "b848e2d4c6f1"
down_revision: str | Sequence[str] | None = "f848c3a1b5d7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_HOURS = "opening_hours"
_ZONE = "library_time_zone"
_LOCALTIME = Path("/etc/localtime")

_SETTINGS = sa.table("settings", sa.column("key"), sa.column("value"))


def _held(name: str) -> str | None:
    if not name:
        return None
    try:
        ZoneInfo(name)
    except ZoneInfoNotFoundError, ValueError:
        return None
    return name


def _server_zone() -> str | None:
    named = _held(os.environ.get("TZ", "").removeprefix(":"))
    if named is not None:
        return named
    target = str(_LOCALTIME.resolve()) if _LOCALTIME.is_symlink() else ""
    _, found, name = target.partition("/zoneinfo/")
    return _held(name) if found else None


def _stored(bind: sa.Connection, key: str) -> str:
    row = bind.execute(sa.select(_SETTINGS.c.value).where(_SETTINGS.c.key == key)).first()
    return "" if row is None or row.value is None else row.value


#: What the profile writes, and the default, where no hours are kept. Compared
#: as text so the migration parses nothing a restore could have carried: a row
#: a hand edit left as anything else gains the zone the editor would offer,
#: which the hours are then read in once they parse.
_NO_HOURS: frozenset[str] = frozenset({"", "{}"})


def upgrade() -> None:
    bind = op.get_bind()
    if _stored(bind, _HOURS).strip() in _NO_HOURS or _stored(bind, _ZONE):
        return
    zone = _server_zone()
    if zone is None:
        return
    key, value = op.inline_literal(_ZONE), op.inline_literal(zone)
    if bind.execute(sa.select(_SETTINGS.c.key).where(_SETTINGS.c.key == _ZONE)).first() is None:
        op.execute(_SETTINGS.insert().values(key=key, value=value))
    else:
        op.execute(_SETTINGS.update().where(_SETTINGS.c.key == key).values(value=value))


def downgrade() -> None:
    pass
