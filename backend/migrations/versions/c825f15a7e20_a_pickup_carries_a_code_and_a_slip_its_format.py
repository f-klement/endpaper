"""A pickup carries a code, and a slip its format

Revision ID: c825f15a7e20
Revises: f855c3a7d2e9
Create Date: 2026-12-11

The slip (ticket 825, phase 15). `pickups.code`, the random value a slip's
second barcode carries (Q113), drawn here for every row there is and unique
by `uq_pickups_code`. `print_role_layouts.slip_format`, `slip_layout` and
`automatic`, a slip's cut and arrangement (Q115, Q116) and a role's switch
(Q110). The two thermal rolls join the papers a printer and a layout may name,
so `ck_printers_paper` and `ck_print_role_layouts_paper` are written wider.
"""

import secrets
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c825f15a7e20"
down_revision: str | Sequence[str] | None = "f855c3a7d2e9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Written out rather than read from `models` or `accession`, for the reason
#: `c9a5f27b3e41` gives: a revision says what it installed on the day it ran.
_ALPHABET = "0123456789ABCDEFGHJKLMNPQRSTUVWX"
_LEADS = "ABCDEFGHJKLMNPQRSTUVWX"
_PAPER_WAS = "paper IS NULL OR paper IN ('a4', 'a5')"
_PAPER = "paper IS NULL OR paper IN ('a4', 'a5', 'roll_80', 'roll_58')"
_FORMAT = (
    "slip_format IS NULL OR slip_format IN ('a4_one', 'a4_two_across', 'a4_two_strips', "
    "'a4_four_strips', 'a4_four', 'a4_eight', 'a5_two_strips', 'a5_four', 'roll_80', 'roll_58')"
)
_LAYOUT = "slip_layout IS NULL OR slip_layout IN ('tail', 'flag', 'both_ends', 'card')"
_SLIP = "(slip_format IS NULL) = (slip_layout IS NULL) AND (slip_format IS NULL OR paper IS NOT NULL)"


def _luhn_32(body: str) -> int:
    total = 0
    for position, character in enumerate(reversed(body)):
        value = _ALPHABET.index(character) * (2 if position % 2 else 1)
        total += value // len(_ALPHABET) + value % len(_ALPHABET)
    return total % len(_ALPHABET)


def _code() -> str:
    body = secrets.choice(_LEADS) + "".join(secrets.choice(_ALPHABET) for _ in range(6))
    return body + _ALPHABET[(len(_ALPHABET) - _luhn_32(body + _ALPHABET[0])) % len(_ALPHABET)]


def _draw_codes() -> None:
    pickups = sa.table("pickups", sa.column("id", sa.Integer), sa.column("code", sa.String))
    bind = op.get_bind()
    ids = bind.execute(sa.select(pickups.c.id)).scalars().all()
    drawn: set[str] = set()
    for pickup_id in ids:
        code = _code()
        while code in drawn:
            code = _code()
        drawn.add(code)
        bind.execute(sa.update(pickups).where(pickups.c.id == pickup_id).values(code=code))


def upgrade() -> None:
    with op.batch_alter_table("pickups") as batch:
        batch.add_column(sa.Column("code", sa.String(length=8), nullable=True))
    _draw_codes()
    op.create_index("uq_pickups_code", "pickups", ["code"], unique=True)
    with op.batch_alter_table("printers") as batch:
        batch.drop_constraint("ck_printers_paper", type_="check")
        batch.create_check_constraint("ck_printers_paper", _PAPER)
    with op.batch_alter_table("print_role_layouts") as batch:
        batch.add_column(sa.Column("slip_format", sa.String(length=16), nullable=True))
        batch.add_column(sa.Column("slip_layout", sa.String(length=16), nullable=True))
        batch.add_column(sa.Column("automatic", sa.Boolean(), nullable=False, server_default="0"))
        batch.drop_constraint("ck_print_role_layouts_paper", type_="check")
        batch.create_check_constraint("ck_print_role_layouts_paper", _PAPER)
        batch.create_check_constraint("ck_print_role_layouts_slip_format", _FORMAT)
        batch.create_check_constraint("ck_print_role_layouts_slip_layout", _LAYOUT)
        batch.create_check_constraint("ck_print_role_layouts_slip", _SLIP)


def downgrade() -> None:
    # A printer or a layout on a roll has nowhere to go under the narrower check.
    op.execute("DELETE FROM print_role_layouts WHERE paper IN ('roll_80', 'roll_58')")
    op.execute("DELETE FROM printers WHERE paper IN ('roll_80', 'roll_58')")
    with op.batch_alter_table("print_role_layouts") as batch:
        batch.drop_constraint("ck_print_role_layouts_slip", type_="check")
        batch.drop_constraint("ck_print_role_layouts_slip_layout", type_="check")
        batch.drop_constraint("ck_print_role_layouts_slip_format", type_="check")
        batch.drop_constraint("ck_print_role_layouts_paper", type_="check")
        batch.create_check_constraint("ck_print_role_layouts_paper", _PAPER_WAS)
        batch.drop_column("automatic")
        batch.drop_column("slip_layout")
        batch.drop_column("slip_format")
    with op.batch_alter_table("printers") as batch:
        batch.drop_constraint("ck_printers_paper", type_="check")
        batch.create_check_constraint("ck_printers_paper", _PAPER_WAS)
    op.drop_index("uq_pickups_code", table_name="pickups")
    with op.batch_alter_table("pickups", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("code")
