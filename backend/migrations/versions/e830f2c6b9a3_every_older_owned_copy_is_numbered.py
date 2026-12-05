"""Every older owned copy is numbered

Revision ID: e830f2c6b9a3
Revises: d830b4e1a7c2
Create Date: 2026-11-29

Every owned copy without an accession number gets the one minted from its id,
as `accession.mint` mints it (owner, Q99 of ticket 830): a copy owned before
numbering on adding, which the bulk "Give accession numbers" action had not
reached. The bulk action stays for a copy set owned later by a path that misses
`Book.take_accession`.

Skipped, as `take_accession` skips them: a row that is not owned, an id past
`accession.MAX_SERIAL`, and a row already numbered. Also skipped, where
`take_accession` would meet the unique index and fail the whole upgrade: an id
whose code another row already holds, which a merge's moved number can be
(`folding._take_the_losers_label`). The bulk action and a stocktake's tick
leave such a copy unnumbered too, the first counting it unchanged and the
second refusing it with a 409.

Data alone, so no table is rebuilt and no batch operation is needed. The
downgrade gives nothing back: a number once given is never replaced, it may be
pencilled inside a cover by then, and the column it lives in stays.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e830f2c6b9a3"
down_revision: str | Sequence[str] | None = "d830b4e1a7c2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here rather than imported from `accession`, so the revision stays what
# it installed: the lead digit, the serial width and Damm's table.
_LEAD = 2
_SERIAL_DIGITS = 7
_MAX_SERIAL = 10**_SERIAL_DIGITS - 1
_DAMM = (
    (0, 3, 1, 7, 5, 9, 8, 6, 4, 2),
    (7, 0, 9, 2, 1, 5, 4, 8, 6, 3),
    (4, 2, 0, 6, 8, 7, 1, 3, 5, 9),
    (1, 7, 5, 0, 9, 8, 3, 4, 2, 6),
    (6, 1, 2, 3, 0, 4, 5, 9, 7, 8),
    (3, 6, 7, 4, 2, 0, 9, 5, 8, 1),
    (5, 8, 6, 9, 7, 2, 0, 1, 3, 4),
    (8, 9, 4, 5, 3, 6, 2, 0, 1, 7),
    (9, 4, 3, 8, 6, 1, 7, 2, 0, 5),
    (2, 5, 8, 1, 4, 3, 6, 7, 9, 0),
)

_books = sa.table(
    "books",
    sa.column("id", sa.Integer()),
    sa.column("ownership", sa.String()),
    sa.column("accession", sa.String()),
)


def _mint(book_id: int) -> str:
    body = str(_LEAD) + str(book_id).zfill(_SERIAL_DIGITS)
    interim = 0
    for digit in body:
        interim = _DAMM[interim][int(digit)]
    return body + str(interim)


def upgrade() -> None:
    bind = op.get_bind()
    held = set(bind.execute(sa.select(_books.c.accession).where(_books.c.accession.is_not(None))).scalars())
    unnumbered = bind.execute(
        sa.select(_books.c.id).where(
            _books.c.ownership == "owned", _books.c.accession.is_(None), _books.c.id <= _MAX_SERIAL
        )
    ).scalars()
    codes = {book_id: _mint(book_id) for book_id in unnumbered}
    numbered = [{"row": book_id, "code": code} for book_id, code in codes.items() if code not in held]
    if numbered:
        bind.execute(
            _books.update().where(_books.c.id == sa.bindparam("row")).values(accession=sa.bindparam("code")),
            numbered,
        )


def downgrade() -> None:
    pass
