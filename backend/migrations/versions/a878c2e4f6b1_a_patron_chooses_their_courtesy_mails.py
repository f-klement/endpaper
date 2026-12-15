"""A patron chooses their courtesy mails

Revision ID: a878c2e4f6b1
Revises: f880a3c1e5b7
Create Date: 2026-12-13

`patrons.wants_pickup_mail`, `wants_due_soon_mail` and `wants_expiry_mail`,
which `models.Patron` explains. True for every patron that exists, so each
keeps the mails the library's switches already send them.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a878c2e4f6b1"
down_revision: str | Sequence[str] | None = "f880a3c1e5b7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = ("wants_pickup_mail", "wants_due_soon_mail", "wants_expiry_mail")


def upgrade() -> None:
    with op.batch_alter_table("patrons") as batch:
        for name in _COLUMNS:
            batch.add_column(sa.Column(name, sa.Boolean(), server_default="1", nullable=False))


def downgrade() -> None:
    with op.batch_alter_table("patrons") as batch:
        for name in reversed(_COLUMNS):
            batch.drop_column(name)
