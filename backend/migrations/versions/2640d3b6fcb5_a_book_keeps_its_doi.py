"""Widen ck_book_identifiers_scheme for a book's DOI.

Revision ID: 2640d3b6fcb5
Revises: a7d3e91c5b28
Create Date: 2026-12-01

`e6c2a9d41f73` wrote `scheme IN ('asin', 'google_books', 'calibre_uuid')`. A DOI
that Crossref registers for a Book's ISBN is now stored under `doi` when a member
accepts an open access offer (owner, Q208): `enums.BookIdentifierScheme.DOI` says
what the value is.

Batch mode reflects the table and keeps its other CHECK and both indexes, as
`e6c2a9d41f73` relies on for the same operation.

**No backfill.** Nothing could have written a `doi` row before this.

Downgrade deletes every `doi` row before narrowing the list, `e6c2a9d41f73`'s
call and its reason: a row the schema says cannot exist is worse than a row
that is gone.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "2640d3b6fcb5"
down_revision: str | Sequence[str] | None = "a7d3e91c5b28"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than derived from `enums`, for `c7b0a3e5d281`'s reason: a
#: revision says what it did on the day it ran.
_SCHEMES_BEFORE = "scheme IN ('asin', 'google_books', 'calibre_uuid')"
_SCHEMES_AFTER = "scheme IN ('asin', 'google_books', 'calibre_uuid', 'doi')"

_CONSTRAINT = "ck_book_identifiers_scheme"


def _swap(wanted: str) -> None:
    with op.batch_alter_table("book_identifiers") as batch:
        batch.drop_constraint(_CONSTRAINT, type_="check")
        batch.create_check_constraint(_CONSTRAINT, wanted)


def upgrade() -> None:
    _swap(_SCHEMES_AFTER)


def downgrade() -> None:
    op.execute(sa.text("DELETE FROM book_identifiers WHERE scheme = 'doi'"))
    _swap(_SCHEMES_BEFORE)
