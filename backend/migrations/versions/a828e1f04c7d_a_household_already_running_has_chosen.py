"""A household already running has chosen to be one

Revision ID: a828e1f04c7d
Revises: c831d5e2a9f4
Create Date: 2026-11-28

The first run screen asks an admin household or library while `library_mode`
is unchosen, which `settings_store.unchosen` reads as no row or a row holding
NULL. Before that screen existed nobody was asked, so every install that has
run as a household has no row, and without this revision would meet the
screen on its first sign in after the upgrade.

**An install with at least one user has been used, so its silence was a
household's answer**, and gains `false`, the value it was already reading. An
install with no user is fresh: nobody has signed in to see anything, so it
gains nothing and its first admin is asked. A row holding a value is an
admin's answer and is left as it is, whatever it holds; a row holding NULL is
the same silence as no row and is filled.

Downgrade deletes the row where it holds exactly `false`, the value the
upgrade writes. An admin's `false` written later looks the same and goes too,
which reads the same default: the install reads as a household either way.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a828e1f04c7d"
down_revision: str | Sequence[str] | None = "c831d5e2a9f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KEY = "library_mode"
_HOUSEHOLD = "false"

_SETTINGS = sa.table("settings", sa.column("key"), sa.column("value"))
_USERS = sa.table("users", sa.column("id"))


def upgrade() -> None:
    bind = op.get_bind()
    if bind.execute(sa.select(_USERS.c.id).limit(1)).first() is None:
        return
    stored = bind.execute(sa.select(_SETTINGS.c.value).where(_SETTINGS.c.key == _KEY)).first()
    key, household = op.inline_literal(_KEY), op.inline_literal(_HOUSEHOLD)
    if stored is None:
        op.execute(_SETTINGS.insert().values(key=key, value=household))
    elif stored.value is None:
        op.execute(_SETTINGS.update().where(_SETTINGS.c.key == key).values(value=household))


def downgrade() -> None:
    op.execute(
        _SETTINGS.delete().where(
            sa.and_(
                _SETTINGS.c.key == op.inline_literal(_KEY),
                _SETTINGS.c.value == op.inline_literal(_HOUSEHOLD),
            )
        )
    )
