"""Tests for backend/desk_holds.py: a desk hold code is spent once."""

from datetime import datetime

from sqlalchemy import select, update

import desk_holds
from models import DeskHoldCode, Patron

MINTED_AT = datetime(2026, 12, 11, 10, 0)


class TestSpend:
    def test_a_code_another_device_spent_after_this_read_it_holds_nobody(self, db):
        """The race the conditional write closes, without threads: the row is
        read unspent into the session, then spent by a write the session does
        not see, as a second device's spend landing between this one's read
        and its write. The read alone still says unspent, so only the write's
        own condition refuses the second hold."""
        patron = Patron(card_number="C1", surname="Lee")
        db.add(patron)
        db.commit()
        code, _ = desk_holds.mint(db, patron.id, MINTED_AT)
        db.commit()
        read = db.scalars(select(DeskHoldCode)).one()
        db.execute(
            update(DeskHoldCode).values(hold_hash="0" * 64).execution_options(synchronize_session=False)
        )

        assert read.hold_hash is None, "the session saw the spend, so the early check refuses alone"
        assert desk_holds.spend(db, code, MINTED_AT) is None
