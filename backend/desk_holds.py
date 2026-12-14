"""The desk hold code: a patron's record handing that patron to one phone or station (Q137).

The record shows a code as a QR code. The first device to send it spends it and
gets a hold secret back; every scan that device then sends carries the secret
and lends or returns for that patron, as the record's own desk does. The code
may be spent within ten minutes of being made; the hold lasts until ten idle
minutes, since each scan under it starts the ten minutes again (owner, Q347).

**Why a code and not a "current patron" kept per member** (owner, Q137): a
code binds the one device that scanned it and dies on its own, where a
member's current patron would follow the member to every device they use.

**Neither secret is stored or logged in the clear.** Each row keeps SHA-256
digests (`models.DeskHoldCode` says why not bcrypt), and a lookup is by
digest, so how long a comparison takes tells a guesser nothing about a code.
A wrong code needs no limit on tries: it is 100 random bits, alive for ten
minutes. **Only the last code shown for a patron can be spent**: a new one
ends the unspent one before it, so a code left in a closed dialog or
photographed off a screen holds nobody once the record shows another.
"""

import hashlib
import secrets
from datetime import datetime, timedelta
from typing import Any, Final, cast

from sqlalchemy import CursorResult, and_, delete, or_, select, update
from sqlalchemy.orm import Session

from models import DeskHoldCode

#: How long a code may be spent after it was made, and how long a hold lasts
#: with no scan: the spend and each scan under the hold move `expires_at` to
#: this far from now (Q347).
HOLD_FOR: Final = timedelta(minutes=10)

#: What opens every code, so the desk tells one from a copy, an ISBN or a card,
#: which are all digits.
CODE_PREFIX: Final = "HOLD"

#: Crockford's base 32 without the letter U: no I, L or O to misread, and
#: upper case alone, so a code read aloud or typed has one spelling.
CODE_ALPHABET: Final = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"

#: Twenty symbols of 32: 100 random bits after the prefix.
CODE_BODY_LENGTH: Final = 20


def _digest(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def mint(db: Session, patron_id: int, now: datetime) -> tuple[str, datetime]:
    """A new code holding this patron, and when it ends. Flushes; the caller commits.

    The code exists in this return value and nowhere else. Codes past their
    end are deleted first, and so is this patron's unspent code, so the code
    a record shows last is the one that works. A hold already taken by a
    spent code is kept. The newer code cancels the older, so of two desks
    showing one patron's code at once, the device that read the older one is
    refused, and the record shows a new code at the next open.
    """
    db.execute(
        delete(DeskHoldCode)
        .where(
            or_(
                DeskHoldCode.expires_at <= now,
                and_(DeskHoldCode.patron_id == patron_id, DeskHoldCode.hold_hash.is_(None)),
            )
        )
        .execution_options(synchronize_session=False)
    )
    code = CODE_PREFIX + "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_BODY_LENGTH))
    expires_at = now + HOLD_FOR
    db.add(DeskHoldCode(patron_id=patron_id, code_hash=_digest(code), expires_at=expires_at))
    db.flush()
    return code, expires_at


def spend(db: Session, code: str, now: datetime) -> tuple[str, datetime] | None:
    """Spend `code` once: the hold secret it gives and when the hold ends, or None.

    None for a code never made, already spent or past its end alike, so a
    refusal says nothing about which. **Once, whoever races**: the secret is
    written only where none was, and a second device sending the same code at
    the same moment finds the row taken. Flushes; the caller commits.
    """
    digest = _digest(code.strip().upper())
    row = db.scalars(select(DeskHoldCode).where(DeskHoldCode.code_hash == digest)).one_or_none()
    if row is None:
        return None
    if row.hold_hash is not None or row.expires_at <= now:
        return None
    hold = secrets.token_urlsafe(32)
    until = now + HOLD_FOR
    # A DML statement's result is a cursor result; the session types it wider.
    taken = cast(
        CursorResult[Any],
        db.execute(
            update(DeskHoldCode)
            .where(DeskHoldCode.id == row.id, DeskHoldCode.hold_hash.is_(None))
            .values(hold_hash=_digest(hold), expires_at=until)
            .execution_options(synchronize_session=False)
        ),
    )
    if taken.rowcount != 1:
        return None
    return hold, until


def held(db: Session, hold: str, now: datetime) -> int | None:
    """The patron `hold` holds, or None where it holds nobody or its time is up.

    A live hold is kept ten more minutes from `now`, since this is a scan
    under it (Q347). Flushes; the caller commits.
    """
    digest = _digest(hold)
    row = db.scalars(select(DeskHoldCode).where(DeskHoldCode.hold_hash == digest)).one_or_none()
    if row is None:
        return None
    if row.expires_at <= now:
        return None
    row.expires_at = now + HOLD_FOR
    db.flush()
    return row.patron_id
