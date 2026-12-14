"""A patron has a surname and given names

Revision ID: c5a2e9f17d34
Revises: c826b3d1e7a5
Create Date: 2026-11-29

`patrons.name` is split once into `surname` and `given_names`, and each gains
a stored fold, `surname_folded` and `given_names_folded`, which the patron
search matches against. `models.fold_patron_name` says why the fold is stored
and why it drops accents.

**The split is `split_name` below**, which `backup` and `printing` also import:
an archive taken before this revision restores split by the same rule, and a
pickup slip prints a typed borrower's name by it. It is the
rule `labels.author_mark` finds a sort name by: the surname is the last word,
widened over the capitalised particles before it (`Ursula K. Le Guin` is `Le
Guin`), and a lower case particle stays with the given names (`Vincent van
Gogh` is `Gogh`), so a register sorted by surname files both as a label does.
A trailing suffix (`Jr.`) stays on the surname. A name written surname first,
with one comma (`Müller, Anna`), is split at the comma, unless what follows
the comma is a suffix (`Martin Luther King, Jr.`), as `bibliographic`'s
`_NOT_A_FORENAME` reads one: `JR` and `SR` in capitals are initials there,
and here. A name of one word is
a surname with no given names. A name two words long without a particle, as
`García Márquez` is, cannot be told from a middle name and loses its first
word to the given names; an admin corrects it on the record.

The rule and the fold are frozen here rather than imported, so the revision
stays what it installed. A change to how patrons are split is made in a new
home for the live rule, never in this copy, which would change what an old
upgrade did.
"""

import unicodedata
from collections.abc import Sequence
from typing import Final

import sqlalchemy as sa
from alembic import op

revision: str = "c5a2e9f17d34"
down_revision: str | Sequence[str] | None = "c826b3d1e7a5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NAME: Final = 120
_KEY: Final = _NAME * 18

_PARTICLES: Final = frozenset(
    {"da", "de", "del", "della", "der", "des", "di", "du", "la", "le", "ten", "ter", "van", "von"}
)
_SUFFIXES: Final = frozenset({"jr", "sr", "ii", "iii", "iv"})


def split_name(name: str) -> tuple[str, str | None]:
    """One stored name as its surname and its given names, null for none."""
    at_comma = _split_at_comma(name)
    if at_comma is not None:
        return at_comma
    words = name.replace(",", " ").split()
    if len(words) < 2:
        return " ".join(words) or name.strip(), None
    start = _surname_start(words, _end_before_suffixes(words))
    return " ".join(words[start:]), " ".join(words[:start]) or None


def _split_at_comma(name: str) -> tuple[str, str] | None:
    """A name written surname first, split at its one comma, or None where it is not one."""
    if name.count(",") != 1:
        return None
    surname, given = (part.strip() for part in name.split(","))
    if surname and given and not _a_suffix(given):
        return surname, given
    return None


def _end_before_suffixes(words: list[str]) -> int:
    """The index after the last word that is not a trailing suffix, never below one."""
    end = len(words)
    while end > 1 and words[end - 1].strip(".").lower() in _SUFFIXES:
        end -= 1
    return end


def _surname_start(words: list[str], end: int) -> int:
    """Where the surname begins: widened over the particles, narrowed past a lower case word."""
    start = end - 1
    while start > 0 and words[start - 1].lower() in _PARTICLES:
        start -= 1
    while start < end - 1 and not words[start][:1].isupper():
        start += 1
    return start


def _a_suffix(word: str) -> bool:
    """Whether what follows a name's comma is a suffix rather than given names."""
    return word not in ("JR", "SR") and word.removesuffix(".").lower() in _SUFFIXES


def fold(name: str) -> str:
    """`models.fold_patron_name` as this revision installed it."""
    decomposed = unicodedata.normalize("NFKD", name.casefold())
    return "".join(character for character in decomposed if not unicodedata.combining(character)).casefold()


def upgrade() -> None:
    with op.batch_alter_table("patrons") as batch:
        batch.add_column(sa.Column("surname", sa.String(length=_NAME), nullable=True))
        batch.add_column(sa.Column("given_names", sa.String(length=_NAME), nullable=True))
        batch.add_column(sa.Column("surname_folded", sa.String(length=_KEY), nullable=True))
        batch.add_column(sa.Column("given_names_folded", sa.String(length=_KEY), nullable=True))

    connection = op.get_bind()
    rows = connection.execute(sa.text("SELECT id, name FROM patrons")).all()
    split = []
    for row_id, name in rows:
        surname, given = split_name(name)
        split.append(
            {
                "row_id": row_id,
                "surname": surname,
                "given": given,
                "surname_folded": fold(surname),
                "given_folded": None if given is None else fold(given),
            }
        )
    if split:
        connection.execute(
            sa.text(
                "UPDATE patrons SET surname = :surname, given_names = :given,"
                " surname_folded = :surname_folded, given_names_folded = :given_folded WHERE id = :row_id"
            ),
            split,
        )

    with op.batch_alter_table("patrons") as batch:
        batch.alter_column("surname", existing_type=sa.String(length=_NAME), nullable=False)
        batch.alter_column("surname_folded", existing_type=sa.String(length=_KEY), nullable=False)
        batch.drop_column("name")


def downgrade() -> None:
    """The two names joined again, given names first, cut to the old column's width."""
    with op.batch_alter_table("patrons") as batch:
        batch.add_column(sa.Column("name", sa.String(length=_NAME), nullable=True))

    connection = op.get_bind()
    rows = connection.execute(sa.text("SELECT id, surname, given_names FROM patrons")).all()
    joined = [
        {"row_id": row_id, "name": (f"{given} {surname}" if given else surname)[:_NAME]}
        for row_id, surname, given in rows
    ]
    if joined:
        connection.execute(sa.text("UPDATE patrons SET name = :name WHERE id = :row_id"), joined)

    with op.batch_alter_table("patrons") as batch:
        batch.alter_column("name", existing_type=sa.String(length=_NAME), nullable=False)
        batch.drop_column("given_names_folded")
        batch.drop_column("surname_folded")
        batch.drop_column("given_names")
        batch.drop_column("surname")
