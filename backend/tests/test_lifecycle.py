"""Tests for backend/lifecycle.py: a lapsed patron is locked, then anonymised, then deleted.

Ticket 875, owner Q400: 24, 30 and 36 months, off until an admin switches it
on; a patron with a loan out, a pickup or hold, or a fee owing skipped, and a
guarantor of a child in use (Q403); a loan, a payment or a renewal is the
library seeing them.
"""

from datetime import date, datetime

import pytest
from sqlalchemy import select

import fees
import lending
import lifecycle
import settings_store
from enums import FeeKind, HoldSource, LoanDoor, PaymentMethod, PickupSource, SettingKey
from models import (
    Book,
    Fee,
    Hold,
    Loan,
    Patron,
    PatronAccount,
    PatronSession,
    Pickup,
    PurchaseSuggestion,
    User,
)

NOW = datetime(2029, 6, 15, 12, 0)
#: Lapsed long past every stage: the lifecycle, switched on, would delete them.
LONG_AGO = datetime(2025, 1, 1)


@pytest.fixture
def switched_on(db) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
    settings_store.set_value(db, SettingKey.PATRON_LIFECYCLE_ENABLED, "true")
    db.commit()


def _patron(db, card: str, enrolled_at: datetime, **columns: object) -> int:
    person: dict[str, object] = {"surname": "Lee", "given_names": "Ada"} | columns
    patron = Patron(card_number=card, enrolled_at=enrolled_at, **person)
    db.add(patron)
    db.commit()
    return patron.id


def _run(db) -> None:
    lifecycle.run(db, NOW)
    db.commit()
    db.expire_all()


def _stage(db, patron_id: int) -> str:
    patron = db.get(Patron, patron_id)
    if patron is None:
        return "deleted"
    if patron.anonymised_at is not None:
        return "anonymised"
    return "locked" if patron.locked_at is not None else "active"


def _open_loan(db, patron_id: int) -> None:
    lender = User(username=f"desk-{patron_id}", password_hash="x")
    book = Book(title="Momo")
    db.add_all([lender, book])
    db.flush()
    db.add(
        Loan(book_id=book.id, loaned_to_patron_id=patron_id, loaned_by_user_id=lender.id, loaned_at=LONG_AGO)
    )
    db.commit()


def _unpaid_fee(db, patron_id: int) -> None:
    db.add(
        Fee(
            patron_id=patron_id,
            kind=FeeKind.MANUAL,
            reason="Torn cover",
            currency="EUR",
            amount_minor=300,
            charged_at=LONG_AGO,
        )
    )
    db.commit()


def _book(db) -> Book:
    book = Book(title="Momo")
    db.add(book)
    db.flush()
    return book


def _pickup_waiting(db, patron_id: int) -> None:
    db.add(Pickup(book_id=_book(db).id, loaned_to_patron_id=patron_id, source=PickupSource.DESK))
    db.commit()


def _hold_waiting(db, patron_id: int) -> None:
    db.add(Hold(instance_id=_book(db).instance_id, patron_id=patron_id, source=HoldSource.DESK))
    db.commit()


def _desk_user(db, name: str) -> User:
    desk = User(username=name, password_hash="x")
    db.add(desk)
    db.flush()
    return desk


def _fee_paid_in_full(db, patron_id: int) -> None:
    _unpaid_fee(db, patron_id)
    payment = fees.Payment(total_minor=300, method=PaymentMethod.CASH, request_key=f"paid-{patron_id}")
    fees.pay(db, patron_id, payment, _desk_user(db, f"till-{patron_id}"), False, LONG_AGO)
    db.commit()


def _fee_forgiven(db, patron_id: int) -> None:
    _unpaid_fee(db, patron_id)
    fee = db.scalars(select(Fee).where(Fee.patron_id == patron_id)).one()
    fees.waive(db, fee, None, "Goodwill", _desk_user(db, f"waiver-{patron_id}"), LONG_AGO)
    db.commit()


#: Everything that keeps a patron from the lifecycle while it lasts, their own or a child's.
BUSY = pytest.mark.parametrize(
    "busy",
    [_open_loan, _unpaid_fee, _pickup_waiting, _hold_waiting],
    ids=["a loan out", "a fee owing", "a pickup waiting", "a hold waiting"],
)


class TestEachStageAtItsMonth:
    @pytest.mark.parametrize(
        ("enrolled_at", "stage"),
        [
            (datetime(2027, 6, 16, 12, 0), "active"),
            (datetime(2027, 6, 14, 12, 0), "locked"),
            (datetime(2026, 12, 16, 12, 0), "locked"),
            (datetime(2026, 12, 14, 12, 0), "anonymised"),
            (datetime(2026, 6, 16, 12, 0), "anonymised"),
            (datetime(2026, 6, 14, 12, 0), "deleted"),
        ],
        ids=[
            "a day short of 24 months",
            "a day past 24 months",
            "a day short of 30 months",
            "a day past 30 months",
            "a day short of 36 months",
            "a day past 36 months",
        ],
    )
    def test_a_patron_lapsed_since_enrolling_reaches_the_stage_of_their_months(
        self, db, switched_on, enrolled_at, stage
    ):
        patron = _patron(db, "C1", enrolled_at)

        _run(db)

        assert _stage(db, patron) == stage

    def test_an_admins_own_months_move_the_stages(self, db, switched_on):
        settings_store.set_value(db, SettingKey.PATRON_LOCK_MONTHS, "6")
        db.commit()
        patron = _patron(db, "C1", datetime(2028, 12, 1))

        _run(db)

        assert _stage(db, patron) == "locked"

    def test_a_lock_ends_the_sessions_they_hold(self, db, switched_on):
        patron = _patron(db, "C1", datetime(2027, 1, 1))
        account = PatronAccount(
            patron_id=patron,
            username="ada",
            password_hash="x",
            password_set_at=LONG_AGO,
            password_set_via="invite",
            created_at=LONG_AGO,
        )
        db.add(account)
        db.flush()
        account_id = account.id
        db.add(PatronSession(account_id=account_id, started_at=LONG_AGO, last_seen_at=LONG_AGO))
        db.commit()

        _run(db)

        ended = db.scalars(select(PatronSession.ended_at).where(PatronSession.account_id == account_id))
        assert ended.all() == [NOW]


class TestNothingWhileOff:
    def test_a_long_lapsed_patron_stays_whole_while_the_lifecycle_is_off(self, db):
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        db.commit()
        patron = _patron(db, "C1", LONG_AGO)

        _run(db)

        assert _stage(db, patron) == "active"

    def test_a_long_lapsed_patron_stays_whole_outside_library_mode(self, db):
        settings_store.set_value(db, SettingKey.PATRON_LIFECYCLE_ENABLED, "true")
        db.commit()
        patron = _patron(db, "C1", LONG_AGO)

        _run(db)

        assert _stage(db, patron) == "active"


class TestWhoIsNotLapsed:
    def test_a_sign_in_within_the_months_keeps_them_active(self, db, switched_on):
        patron = _patron(db, "C1", LONG_AGO)
        db.add(
            PatronAccount(
                patron_id=patron,
                username="ada",
                password_hash="x",
                password_set_at=LONG_AGO,
                password_set_via="invite",
                created_at=LONG_AGO,
                last_sign_in_at=datetime(2029, 1, 1),
            )
        )
        db.commit()

        _run(db)

        assert _stage(db, patron) == "active"

    def test_a_stamp_within_the_months_keeps_them_active(self, db, switched_on):
        patron = _patron(db, "C1", LONG_AGO, last_active_at=datetime(2029, 1, 1))

        _run(db)

        assert _stage(db, patron) == "active"

    @BUSY
    def test_a_patron_with_their_own_is_skipped(self, db, switched_on, busy):
        patron = _patron(db, "C1", LONG_AGO)
        busy(db, patron)

        _run(db)

        assert _stage(db, patron) == "active"

    @BUSY
    def test_a_guarantor_whose_lapsed_child_has_one_is_skipped(self, db, switched_on, busy):
        guarantor = _patron(db, "C1", LONG_AGO)
        child = _patron(db, "C2", LONG_AGO, guarantor_id=guarantor)
        busy(db, child)

        _run(db)

        assert _stage(db, guarantor) == "active"

    @pytest.mark.parametrize("settle", [_fee_paid_in_full, _fee_forgiven], ids=["paid", "forgiven"])
    def test_a_fee_settled_in_full_is_no_skip(self, db, switched_on, settle):
        """A fee with nothing left is history, not a debt: were it a skip, any
        patron who ever paid a fine would be kept for ever."""
        patron = _patron(db, "C1", LONG_AGO)
        settle(db, patron)

        _run(db)

        assert _stage(db, patron) == "deleted"

    def test_a_skipped_patron_is_taken_up_once_the_loan_comes_back(self, db, switched_on):
        patron = _patron(db, "C1", LONG_AGO)
        _open_loan(db, patron)
        _run(db)
        for loan in db.scalars(select(Loan).where(Loan.loaned_to_patron_id == patron)):
            loan.returned_at = LONG_AGO
        db.commit()

        _run(db)

        assert _stage(db, patron) == "deleted"


class TestAnonymising:
    ANONYMISED_AT = datetime(2026, 12, 1)

    def test_the_row_keeps_no_name_contact_address_expiry_or_card_number(self, db, switched_on):
        person = {
            "given_names": "Ada",
            "preferred_name": "Addy",
            "email": "ada@example.org",
            "phone": "+49 421 555 0100",
            "street": "Am Wall",
            "house_number": "12",
            "postcode": "28195",
            "city": "Bremen",
            "expires_on": date(2027, 1, 1),
            "expiry_notified_on": date(2026, 12, 1),
        }
        patron = _patron(db, "C1", self.ANONYMISED_AT, **person)

        _run(db)

        row = db.get(Patron, patron)
        left = {column: getattr(row, column) for column in person}
        names = (row.surname, row.surname_folded, row.given_names_folded, row.card_number == "C1")
        assert (left, names) == (dict.fromkeys(person), ("", "", None, False))

    def test_their_purchase_suggestions_go(self, db, switched_on):
        patron = _patron(db, "C1", self.ANONYMISED_AT)
        staying = _patron(db, "C2", datetime(2029, 1, 1))
        for who in (patron, staying):
            db.add(PurchaseSuggestion(patron_id=who, title="Momo", suggested_at=LONG_AGO))
        db.commit()

        _run(db)

        suggested = db.scalars(select(PurchaseSuggestion.patron_id))
        assert suggested.all() == [staying]

    @pytest.mark.parametrize(
        ("child_enrolled_at", "stage"),
        [(datetime(2029, 1, 1), "active"), (datetime(2027, 1, 1), "locked")],
        ids=["a child in use", "a child lapsed only to the lock"],
    )
    def test_a_guarantor_goes_no_further_than_their_child_has_lapsed(
        self, db, switched_on, child_enrolled_at, stage
    ):
        """Q403: the guarantor answers for the child, so a child still in use keeps them whole."""
        guarantor = _patron(db, "C1", self.ANONYMISED_AT)
        child = _patron(db, "C2", child_enrolled_at, guarantor_id=guarantor, surname="Roe")

        _run(db)

        assert (_stage(db, guarantor), db.get(Patron, child).guarantor_id) == (stage, guarantor)

    def test_a_guarantor_whose_children_have_all_lapsed_goes_with_them(self, db, switched_on):
        guarantor = _patron(db, "C1", LONG_AGO)
        child = _patron(db, "C2", LONG_AGO, guarantor_id=guarantor)

        _run(db)

        assert (_stage(db, guarantor), _stage(db, child)) == ("deleted", "deleted")

    def test_an_anonymised_child_no_longer_names_their_guarantor(self, db, switched_on):
        guarantor = _patron(db, "C1", datetime(2029, 1, 1))
        child = _patron(db, "C2", self.ANONYMISED_AT, guarantor_id=guarantor)

        _run(db)

        assert (db.get(Patron, child).guarantor_id, _stage(db, guarantor)) == (None, "active")


class TestWhatCountsAsTheLibrarySeeingThem:
    """Each is stamped where it happens, 17 months before `NOW`: a patron
    enrolled long ago stays whole where it counts, and is deleted where not."""

    SEEN_AT = datetime(2028, 1, 1)

    @staticmethod
    def _desk(db) -> User:
        desk = User(username="desk", password_hash="x")
        db.add(desk)
        db.flush()
        return desk

    def test_a_loan_issued(self, db, switched_on):
        patron = _patron(db, "C1", LONG_AGO)
        loan = Loan(book_id=_book(db).id, loaned_to_patron_id=patron, loaned_by_user_id=self._desk(db).id)
        loan.loaned_at = self.SEEN_AT
        lending.issue(db, loan, LoanDoor.DESK, self.SEEN_AT)
        # Back by a write that is not `give_back`, so the issue's stamp alone holds them.
        loan.returned_at = self.SEEN_AT
        db.commit()

        _run(db)

        assert _stage(db, patron) == "active"

    def test_a_loan_returned(self, db, switched_on):
        patron = _patron(db, "C1", LONG_AGO)
        _open_loan(db, patron)
        loan = db.scalars(select(Loan).where(Loan.loaned_to_patron_id == patron)).one()
        lending.give_back(db, loan, self.SEEN_AT, LoanDoor.DESK, by_user_id=_desk_user(db, "returns").id)
        db.commit()

        _run(db)

        assert _stage(db, patron) == "active"

    def test_a_loan_to_a_locked_patron_lifts_the_lock(self, db, switched_on):
        patron = _patron(db, "C1", LONG_AGO, locked_at=LONG_AGO)
        loan = Loan(book_id=_book(db).id, loaned_to_patron_id=patron, loaned_by_user_id=self._desk(db).id)

        lending.issue(db, loan, LoanDoor.DESK, NOW)
        db.commit()
        db.expire_all()

        assert _stage(db, patron) == "active"

    def test_a_fee_paid(self, db, switched_on):
        patron = _patron(db, "C1", LONG_AGO)
        _unpaid_fee(db, patron)
        payment = fees.Payment(total_minor=300, method=PaymentMethod.CASH, request_key="k-1")
        fees.pay(db, patron, payment, self._desk(db), False, self.SEEN_AT)
        db.commit()

        _run(db)

        assert _stage(db, patron) == "active"

    def test_a_registration_renewed(self, db, switched_on):
        ends = date(2028, 1, 10)
        patron = _patron(db, "C1", LONG_AGO, expires_on=ends)
        fees.renew_free(db, db.get(Patron, patron), ends, self.SEEN_AT)
        db.commit()

        _run(db)

        assert _stage(db, patron) == "active"

    def test_a_loan_on_an_anonymised_row_puts_off_no_deletion(self, db, switched_on):
        """The shell keeps its months: a sighting on it would restart them."""
        patron = _patron(db, "C1", LONG_AGO, anonymised_at=LONG_AGO)
        loan = Loan(book_id=_book(db).id, loaned_to_patron_id=patron, loaned_by_user_id=self._desk(db).id)
        loan.loaned_at = self.SEEN_AT
        lending.issue(db, loan, LoanDoor.DESK, self.SEEN_AT)
        loan.returned_at = self.SEEN_AT
        db.commit()

        _run(db)

        assert _stage(db, patron) == "deleted"


class TestABacklogOverTicks:
    def test_past_the_batch_the_rest_are_anonymised_and_deleted_on_a_later_tick(
        self, db, switched_on, monkeypatch
    ):
        monkeypatch.setattr(lifecycle, "BATCH", 1)
        first, second = _patron(db, "C1", LONG_AGO), _patron(db, "C2", LONG_AGO)

        _run(db)
        after_one = (_stage(db, first), _stage(db, second))
        _run(db)

        assert (after_one, _stage(db, second)) == (("deleted", "anonymised"), "deleted")


class TestAShortMonth:
    def test_a_month_back_from_the_31st_ends_on_the_last_day_of_february(self, db, switched_on):
        settings_store.set_value(db, SettingKey.PATRON_LOCK_MONTHS, "1")
        db.commit()
        before = _patron(db, "C1", datetime(2029, 2, 28, 11))
        after = _patron(db, "C2", datetime(2029, 2, 28, 13))

        lifecycle.run(db, datetime(2029, 3, 31, 12))
        db.commit()
        db.expire_all()

        assert (_stage(db, before), _stage(db, after)) == ("locked", "active")


class TestWhatSwitchingItOnWouldDo:
    def test_the_dry_run_counts_each_patron_once_at_the_stage_a_run_then_takes_them_to(self, db, switched_on):
        """The count the admin confirms before switching it on: a patron past
        every stage is counted deleted only, one already locked is not counted
        again, and a busy one is not counted at all."""
        stages = {
            _patron(db, "C1", LONG_AGO): "deleted",
            _patron(db, "C2", datetime(2026, 11, 1)): "anonymised",
            _patron(db, "C3", datetime(2027, 5, 1)): "locked",
            _patron(db, "C4", datetime(2027, 5, 1), locked_at=datetime(2029, 6, 1)): "locked",
            _patron(db, "C5", datetime(2029, 1, 1)): "active",
        }
        _open_loan(db, _patron(db, "C6", LONG_AGO))

        reach = lifecycle.reach(db, lifecycle.Periods(lock=24, anonymise=30, delete=36), NOW)
        _run(db)

        assert reach == lifecycle.Reach(lock=1, anonymise=1, delete=1)
        assert {patron: _stage(db, patron) for patron in stages} == stages
