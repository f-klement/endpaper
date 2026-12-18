"""Tests for backend/patrons.py: the admin's search, and the one erasure."""

import secrets
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.exc import IntegrityError

import accession
import desk_holds
import fees
import patrons
from database import engine
from enums import FeeKind, FeePer, HoldState, PatronBlockKind, PaymentMethod, PickupState, SettlementKind
from models import (
    Book,
    BorrowerYear,
    DeskHoldCode,
    Fee,
    FeeSettlement,
    Hold,
    Loan,
    LoanRequest,
    Patron,
    PatronBlock,
    PatronCategory,
    PatronField,
    PatronFieldValue,
    PatronListEntry,
    PatronNote,
    Pickup,
    PurchaseSuggestion,
    Receipt,
    RecordReport,
    TallyMonth,
    User,
    WithdrawnCardNumber,
)
from schemas.fees import FeeTermsIn
from tests.helpers import a_pickup

ERASED_AT = datetime(2026, 11, 20, 9, 30)
LENT = datetime(2026, 3, 1, 10, 0)
DUE = datetime(2026, 3, 29, 10, 0)
RETURNED = datetime(2026, 3, 20, 16, 45)


@pytest.fixture
def lender(db) -> User:
    user = User(username="desk", password_hash="x")
    db.add(user)
    db.commit()
    return user


def _patron(db, card: str, name: str, email: str | None = None) -> Patron:
    patron = Patron(card_number=card, surname=name, email=email)
    db.add(patron)
    db.commit()
    return patron


def _lend(db, lender: User, patron: Patron, *, returned: datetime | None = RETURNED) -> Loan:
    """A loan of a fresh book to `patron`, returned unless told otherwise."""
    book = Book(title=f"Lent to {patron.card_number}")
    db.add(book)
    db.flush()
    loan = Loan(
        book_id=book.id,
        loaned_to_patron_id=patron.id,
        loaned_by_user_id=lender.id,
        loaned_at=LENT,
        due_at=DUE,
        returned_at=returned,
    )
    db.add(loan)
    db.commit()
    return loan


class TestErase:
    def test_an_anonymised_loan_keeps_its_dates_and_loses_the_name(self, db, lender):
        patron = _patron(db, "C1", "Pat Lee")
        loan_id = _lend(db, lender, patron).id

        patrons.erase(db, [patron.id], ERASED_AT)
        db.commit()

        loan = db.get(Loan, loan_id)
        assert (loan.loaned_at, loan.due_at, loan.returned_at) == (LENT, DUE, RETURNED)
        assert (loan.loaned_to_patron_id, loan.loaned_to_user_id, loan.loaned_to_name) == (None, None, None)
        assert loan.borrower_anonymised_at == ERASED_AT

    def test_the_patron_row_is_gone(self, db, lender):
        patron = _patron(db, "C1", "Pat Lee")
        _lend(db, lender, patron)
        patron_id = patron.id

        patrons.erase(db, [patron_id], ERASED_AT)
        db.commit()

        assert db.get(Patron, patron_id) is None

    def test_erasing_a_guarantor_leaves_the_child_standing_alone_with_their_loan(self, db, lender):
        parent, child = _patron(db, "C1", "Pat Lee"), _patron(db, "C2", "Kim Lee")
        child.guarantor_id = parent.id
        loan_id = _lend(db, lender, child, returned=None).id
        parent_id, child_id = parent.id, child.id

        patrons.erase(db, [parent_id], ERASED_AT)
        db.commit()

        kept = db.get(Patron, child_id)
        assert (db.get(Patron, parent_id), kept.guarantor_id) == (None, None)
        assert db.get(Loan, loan_id).loaned_to_patron_id == child_id

    def test_erasing_a_child_leaves_their_guarantor(self, db, lender):
        parent, child = _patron(db, "C1", "Pat Lee"), _patron(db, "C2", "Kim Lee")
        child.guarantor_id = parent.id
        db.commit()
        parent_id = parent.id

        patrons.erase(db, [child.id], ERASED_AT)
        db.commit()

        assert db.get(Patron, parent_id) is not None
        assert patrons.children_of(db, parent_id) == []

    def test_the_years_they_borrowed_in_are_gone(self, db, lender):
        patron = _patron(db, "C1", "Pat Lee")
        db.add(BorrowerYear(patron_id=patron.id, year=2026))
        db.commit()

        patrons.erase(db, [patron.id], ERASED_AT)
        db.commit()

        assert db.query(BorrowerYear).count() == 0

    def test_an_open_loan_stays_open_and_is_anonymised(self, db, lender):
        """The book is still out, so the archive still needs to know it."""
        patron = _patron(db, "C1", "Pat Lee")
        loan_id = _lend(db, lender, patron, returned=None).id

        patrons.erase(db, [patron.id], ERASED_AT)
        db.commit()

        loan = db.get(Loan, loan_id)
        assert loan.returned_at is None
        assert loan.borrower_anonymised_at == ERASED_AT

    def test_another_patrons_loans_are_left_alone(self, db, lender):
        leaving = _patron(db, "C1", "Pat Lee")
        staying = _patron(db, "C2", "Sam Roe")
        _lend(db, lender, leaving)
        kept_id = _lend(db, lender, staying).id

        patrons.erase(db, [leaving.id], ERASED_AT)
        db.commit()

        kept = db.get(Loan, kept_id)
        assert (kept.loaned_to_patron_id, kept.borrower_anonymised_at) == (staying.id, None)
        assert db.get(Patron, staying.id) is not None

    def test_it_erases_several_at_once_and_counts_the_loans(self, db, lender):
        """The bulk path is the same function, not a second one."""
        first = _patron(db, "C1", "Pat Lee")
        second = _patron(db, "C2", "Sam Roe")
        _lend(db, lender, first)
        _lend(db, lender, first)
        _lend(db, lender, second)

        changed = patrons.erase(db, [first.id, second.id], ERASED_AT)
        db.commit()

        assert changed == 3
        assert db.query(Patron).count() == 0

    def test_a_request_to_lend_to_the_patron_goes_with_them(self, db, lender):
        patron = _patron(db, "C1", "Pat Lee")
        book = Book(title="Asked for")
        db.add(book)
        db.flush()
        db.add(LoanRequest(book_id=book.id, requested_by_user_id=lender.id, loaned_to_patron_id=patron.id))
        db.commit()

        patrons.erase(db, [patron.id], ERASED_AT)
        db.commit()

        assert db.query(LoanRequest).count() == 0

    def test_a_report_of_a_problem_with_a_record_goes_with_its_patron_alone(self, db, lender):
        patron = _patron(db, "C1", "Pat Lee")
        staying = _patron(db, "C2", "Sam Roe")
        book = Book(title="Reported")
        db.add(book)
        db.flush()
        for who in (patron, staying):
            db.add(RecordReport(book_id=book.id, patron_id=who.id, body="Wrong year.", reported_at=LENT))
        db.commit()

        patrons.erase(db, [patron.id], ERASED_AT)
        db.commit()

        assert db.scalars(select(RecordReport.patron_id)).all() == [staying.id]

    def test_a_purchase_suggestion_goes_with_its_patron_alone(self, db, lender):
        patron = _patron(db, "C1", "Pat Lee")
        staying = _patron(db, "C2", "Sam Roe")
        for who in (patron, staying):
            db.add(PurchaseSuggestion(patron_id=who.id, title="Middlemarch", suggested_at=LENT))
        db.commit()

        patrons.erase(db, [patron.id], ERASED_AT)
        db.commit()

        assert db.scalars(select(PurchaseSuggestion.patron_id)).all() == [staying.id]

    def test_a_pickup_put_aside_for_the_patron_goes_with_them(self, db, lender):
        """A pickup names its borrower as a loan does, so a held copy would
        otherwise keep an erased patron's id and say what they asked for."""
        patron = _patron(db, "C1", "Pat Lee")
        staying = _patron(db, "C2", "Sam Roe")
        book = Book(title="Put aside")
        other = Book(title="Also put aside")
        db.add_all([book, other])
        db.commit()
        a_pickup(db, book.id, PickupState.READY, patron_id=patron.id)
        a_pickup(db, other.id, patron_id=staying.id)

        patrons.erase(db, [patron.id], ERASED_AT)
        db.commit()

        assert [row.loaned_to_patron_id for row in db.query(Pickup)] == [staying.id]

    def test_their_staff_notes_go_with_them(self, db, lender):
        patron = _patron(db, "C1", "Pat Lee")
        kept = _patron(db, "C2", "Kim Ode")
        for about in (patron, kept):
            db.add(
                PatronNote(
                    patron_id=about.id, body="A note.", written_by_user_id=lender.id, written_at=ERASED_AT
                )
            )
        db.commit()

        patrons.erase(db, [patron.id], ERASED_AT)
        db.commit()

        assert db.scalars(select(PatronNote.patron_id)).all() == [kept.id]

    def test_their_blocks_go_with_them(self, db, lender):
        patron = _patron(db, "C1", "Pat Lee")
        kept = _patron(db, "C2", "Kim Ode")
        for about in (patron, kept):
            db.add(
                PatronBlock(
                    patron_id=about.id,
                    kind=PatronBlockKind.MANUAL,
                    reason="A reason.",
                    placed_by_user_id=lender.id,
                    placed_at=ERASED_AT,
                )
            )
        db.commit()

        patrons.erase(db, [patron.id], ERASED_AT)
        db.commit()

        assert db.scalars(select(PatronBlock.patron_id)).all() == [kept.id]

    def test_their_desk_hold_codes_go_with_them(self, db, lender):
        patron = _patron(db, "C1", "Pat Lee")
        kept = _patron(db, "C2", "Kim Ode")
        for about in (patron, kept):
            desk_holds.mint(db, about.id, ERASED_AT)
        db.commit()

        patrons.erase(db, [patron.id], ERASED_AT)
        db.commit()

        assert db.scalars(select(DeskHoldCode.patron_id)).all() == [kept.id]

    def test_every_hold_of_the_patron_goes_with_them_waiting_and_closed(self, db, lender):
        """A hold is a reading interest with a name on it (ticket 843); one left
        behind would also refuse the patron's delete at its foreign key."""
        patron = _patron(db, "C1", "Pat Lee")
        staying = _patron(db, "C2", "Sam Roe")
        book = Book(title="Waited for")
        db.add(book)
        db.commit()
        for who, state, closed in (
            (patron, HoldState.WAITING, None),
            (patron, HoldState.CANCELLED, ERASED_AT),
            (staying, HoldState.WAITING, None),
        ):
            db.add(
                Hold(
                    instance_id=book.instance_id,
                    patron_id=who.id,
                    source="desk",
                    state=state,
                    closed_at=closed,
                )
            )
        db.commit()

        patrons.erase(db, [patron.id], ERASED_AT)
        db.commit()

        assert [row.patron_id for row in db.query(Hold)] == [staying.id]

    def test_the_patrons_private_list_goes_with_them_and_anothers_stays(self, db, lender):
        """A kept title is a reading interest with a name on it (ticket 886)."""
        patron = _patron(db, "C1", "Pat Lee")
        staying = _patron(db, "C2", "Sam Roe")
        book = Book(title="Kept")
        db.add(book)
        db.commit()
        for who in (patron, staying):
            db.add(PatronListEntry(patron_id=who.id, instance_id=book.instance_id, added_at=ERASED_AT))
        db.commit()

        patrons.erase(db, [patron.id], ERASED_AT)
        db.commit()

        assert [row.patron_id for row in db.query(PatronListEntry)] == [staying.id]

    def test_the_patrons_field_values_go_with_them_and_anothers_stay(self, db):
        """A value of a field an admin defined is part of the record (ticket 880)."""
        patron = _patron(db, "C1", "Pat Lee")
        staying = _patron(db, "C2", "Sam Roe")
        field = PatronField(name="School", created_at=ERASED_AT)
        db.add(field)
        db.commit()
        for who in (patron, staying):
            db.add(PatronFieldValue(patron_id=who.id, field_id=field.id, value="North"))
        db.commit()

        patrons.erase(db, [patron.id], ERASED_AT)
        db.commit()

        assert [row.patron_id for row in db.query(PatronFieldValue)] == [staying.id]

    def test_nothing_named_is_nothing_done(self, db):
        _patron(db, "C1", "Pat Lee")

        assert patrons.erase(db, [], ERASED_AT) == 0
        assert db.query(Patron).count() == 1

    def test_a_delete_that_skips_it_is_refused_while_a_loan_names_the_patron(self, db, lender):
        """No `ondelete` on the foreign key, so no path leaves a loan pointing at nobody."""
        patron = _patron(db, "C1", "Pat Lee")
        _lend(db, lender, patron)

        db.delete(patron)
        with pytest.raises(IntegrityError):
            db.commit()


class TestEraseAndFees:
    @staticmethod
    def _fee(db, lender: User, patron: Patron, loan: Loan) -> int:
        rule = fees.set_rule(db, (None, None), FeeTermsIn(amount_minor=50, per=FeePer.DAY), lender.id, LENT)
        fee = Fee(
            patron_id=patron.id,
            loan_id=loan.id,
            kind=FeeKind.OVERDUE,
            currency="EUR",
            amount_minor=150,
            late_days=3,
            charged_days=3,
            fee_rule_id=rule.id,
            charged_at=RETURNED,
        )
        db.add(fee)
        db.commit()
        return fee.id

    def test_erase_leaves_no_fee_naming_the_patron_and_keeps_the_amount(self, db, lender):
        patron = _patron(db, "C1", "Pat Lee")
        fee_id = self._fee(db, lender, patron, _lend(db, lender, patron))

        patrons.erase(db, [patron.id], ERASED_AT)
        db.commit()
        db.expire_all()

        fee = db.get(Fee, fee_id)
        assert (fee.patron_id, fee.loan_id, fee.anonymised_at) == (None, None, ERASED_AT)
        assert fee.amount_minor == 150

    def test_another_patrons_fee_is_left_alone(self, db, lender):
        leaving, staying = _patron(db, "C1", "Pat Lee"), _patron(db, "C2", "Sam Roe")
        self._fee(db, lender, leaving, _lend(db, lender, leaving))
        loan = _lend(db, lender, staying)
        kept_id = self._fee(db, lender, staying, loan)

        patrons.erase(db, [leaving.id], ERASED_AT)
        db.commit()
        db.expire_all()

        kept = db.get(Fee, kept_id)
        assert (kept.patron_id, kept.loan_id, kept.anonymised_at) == (staying.id, loan.id, None)

    def test_erase_writes_off_the_remainder_and_anonymises_the_receipt(self, db, lender):
        patron = _patron(db, "C1", "Pat Lee")
        fee_id = self._fee(db, lender, patron, _lend(db, lender, patron))
        payment = fees.Payment(total_minor=100, method=PaymentMethod.CASH, request_key="k-1")
        receipt, _new = fees.pay(db, patron.id, payment, lender, False, RETURNED)
        db.commit()

        patrons.erase(db, [patron.id], ERASED_AT)
        db.commit()
        db.expire_all()

        written_off = db.scalars(
            select(FeeSettlement.amount_minor).where(
                FeeSettlement.fee_id == fee_id, FeeSettlement.kind == SettlementKind.WRITE_OFF
            )
        ).all()
        assert written_off == [50]
        assert fees.owing_of(db, [fee_id])[fee_id].owed_minor == 0
        kept = db.get(Receipt, receipt.id)
        assert (kept.patron_id, kept.anonymised_at, kept.total_minor) == (None, ERASED_AT, 100)


class TestAnErasedNameLeavesTheFile:
    @pytest.mark.sqlite_only(reason="reads the SQLite file")
    def test_the_name_is_not_in_the_file_after_a_checkpoint(self, db, lender):
        """`database.py` sets `secure_delete`; without it the row stays in the
        page's free space, and a copy of the volume still holds the name. The
        outcome, on whichever SQLite runs the suite; `test_database.py` holds
        the setting itself."""
        marker = b"Qzerasedpatron"
        name = marker.decode()
        patron = _patron(db, "C1", f"Pat {name}", email=f"{name}@example.org")
        _lend(db, lender, patron)
        held = _the_checkpointed_file()
        assert marker in held, "the file never held the name, so its absence says nothing"
        assert marker.lower() in held, "the file never held the fold, so its absence says nothing"

        patrons.erase(db, [patron.id], ERASED_AT)
        db.commit()

        # The folded copy too, which `surname_folded` stores in lower case.
        left = _the_checkpointed_file()
        assert (marker in left, marker.lower() in left) == (False, False)


def _the_checkpointed_file() -> bytes:
    """The database file once every committed page has left the WAL for it."""
    with engine.connect() as connection:
        busy = connection.execute(text("PRAGMA wal_checkpoint(TRUNCATE)")).first()
    assert busy is not None
    assert busy[0] == 0, "the checkpoint was blocked, so the file is not current"
    return Path(str(engine.url.database)).read_bytes()


class TestSearch:
    def test_it_matches_name_email_and_card_number(self, db):
        by_name = _patron(db, "C1", "Pat Lee")
        by_email = _patron(db, "C2", "Sam Roe", email="pat@example.org")
        by_card = _patron(db, "PAT9", "Kim Ode")
        _patron(db, "C4", "Ana Bo")

        found = {patron.id for patron in patrons.search(db, "pat", 20)}

        assert found == {by_name.id, by_email.id, by_card.id}

    def test_a_wildcard_is_matched_as_the_character_it_is(self, db):
        _patron(db, "C1", "Pat Lee")

        assert patrons.search(db, "%", 20) == []
        assert patrons.search(db, "_", 20) == []

    def test_the_limit_is_capped(self, db):
        for number in range(patrons.SEARCH_LIMIT_MAX + 1):
            db.add(Patron(card_number=f"C{number}", surname="Pat"))
        db.commit()

        assert len(patrons.search(db, "Pat", 1000)) == patrons.SEARCH_LIMIT_MAX


class TestCardNumberTaken:
    def test_another_patrons_number_is_taken(self, db):
        _patron(db, "C1", "Pat Lee")

        assert patrons.card_number_taken(db, "C1")

    def test_a_patrons_own_number_is_not_taken_from_them(self, db):
        patron = _patron(db, "C1", "Pat Lee")

        assert not patrons.card_number_taken(db, "C1", other_than=patron.id)


class TestIssueCardNumber:
    def test_it_never_issues_a_number_a_patron_carries_or_one_withdrawn(self, db):
        """The draw is seeded to offer a carried number, then a withdrawn one, then a free one."""
        _patron(db, accession.card_code(1), "Pat Lee")
        db.add(WithdrawnCardNumber(number=accession.card_code(2), withdrawn_at=ERASED_AT))
        db.commit()

        assert patrons.issue_card_number(db, iter([1, 2, 3]).__next__) == accession.card_code(3)

    def test_a_draw_that_never_finds_a_free_number_gives_up(self, db):
        _patron(db, accession.card_code(1), "Pat Lee")

        with pytest.raises(RuntimeError, match="no free card number"):
            patrons.issue_card_number(db, lambda: 1)

    def test_the_default_draw_issues_a_card(self, db):
        assert accession.is_card(patrons.issue_card_number(db))

    def test_the_default_draw_takes_the_whole_serial_range_from_secrets(self, db, monkeypatch):
        """A predictable draw lets anybody guess a neighbour's card, so the source is pinned."""
        asked: list[int] = []

        def randbelow(bound: int) -> int:
            asked.append(bound)
            return 7

        monkeypatch.setattr(secrets, "randbelow", randbelow)

        assert (patrons.issue_card_number(db), asked) == (
            accession.card_code(7),
            [accession.CARD_SERIAL_MAX + 1],
        )


class TestCardNumberRefusal:
    @pytest.mark.parametrize("number", [accession.mint(7), "9780306406157", "0-306-40615-2"])
    def test_a_number_that_reads_as_a_copy_or_an_isbn_is_copy_shaped(self, db, number):
        assert patrons.card_number_refusal(db, number) == "copy_shaped"

    def test_a_free_number_of_another_shape_is_refused_nothing(self, db):
        assert patrons.card_number_refusal(db, "C1") is None


class TestChangeCard:
    def test_the_old_number_is_withdrawn_and_the_patron_carries_the_new(self, db):
        patron = _patron(db, "C1", "Pat Lee")

        patrons.change_card(db, patron, "C2", ERASED_AT)
        db.commit()

        assert (patrons.card_number_withdrawn(db, "C1"), patron.card_number) == (True, "C2")

    def test_the_same_number_withdraws_nothing(self, db):
        patron = _patron(db, "C1", "Pat Lee")

        patrons.change_card(db, patron, "C1", ERASED_AT)
        db.commit()

        assert not patrons.card_number_withdrawn(db, "C1")


class TestReplaceCard:
    def test_the_old_number_is_withdrawn_and_the_patron_carries_a_new_one(self, db):
        patron = _patron(db, "C1", "Pat Lee")

        patrons.replace_card(db, patron, ERASED_AT)
        db.commit()

        assert patrons.card_number_withdrawn(db, "C1")
        assert accession.is_card(patron.card_number)

    def test_erasing_a_patron_leaves_the_withdrawn_numbers_alone(self, db):
        patron = _patron(db, "C1", "Pat Lee")
        patrons.replace_card(db, patron, ERASED_AT)
        db.commit()

        patrons.erase(db, [patron.id], ERASED_AT)
        db.commit()

        assert [row.number for row in db.query(WithdrawnCardNumber)] == ["C1"]


def _statements[T](db, call: Callable[[], T]) -> tuple[T, int]:
    """What `call` returns, and how many statements it sent to get it."""
    seen: list[str] = []

    def record(conn, cursor, statement, *rest):
        seen.append(statement)

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", record)
    try:
        result = call()
    finally:
        event.remove(engine, "before_cursor_execute", record)
    return result, len(seen)


class TestNamedOnLoans:
    def test_a_members_request_reads_no_patron_row(self, db, lender):
        loan = _lend(db, lender, _patron(db, "C1", "Pat Lee"), returned=None)
        # Loaded outside the counter: the commits expired both, and a refresh
        # counted here would be the fixture's statement, not the function's.
        db.refresh(lender)
        db.refresh(loan)

        assert _statements(db, lambda: patrons.named_on_loans(db, lender, [loan])) == ({}, 0)

    def test_an_admin_reads_the_patron_of_each_loan_in_one_statement(self, db, lender):
        lender.is_admin = True
        lee, roe = _patron(db, "C1", "Pat Lee"), _patron(db, "C2", "Pat Roe")
        loans = [_lend(db, lender, lee, returned=None), _lend(db, lender, roe, returned=None)]
        for row in [lender, *loans]:
            db.refresh(row)

        named, count = _statements(db, lambda: patrons.named_on_loans(db, lender, loans))

        assert ({key: patron.surname for key, patron in named.items()}, count) == (
            {lee.id: "Pat Lee", roe.id: "Pat Roe"},
            1,
        )


def _tallied(db, measure: str) -> list[tuple[int, int]]:
    """Each category counted under `measure`, with its count."""
    rows = db.query(TallyMonth).filter(TallyMonth.measure == measure).order_by(TallyMonth.patron_category_id)
    return [(row.patron_category_id, row.value) for row in rows]


def _category(db, name: str) -> PatronCategory:
    category = PatronCategory(name=name, created_at=ERASED_AT)
    db.add(category)
    db.flush()
    return category


class TestEachPatronEventIsCounted:
    def test_a_registration_counts_enrolled_under_its_category(self, db):
        child = _category(db, "Child")

        patrons.enrol(db, Patron(card_number="C1", surname="Lee", category_id=child.id), ERASED_AT)

        assert _tallied(db, "enrolled") == [(child.id, 1)]

    def test_an_erasure_counts_each_patron_under_their_category(self, db):
        child = _category(db, "Child")
        young, adult = _patron(db, "C1", "Lee"), _patron(db, "C2", "Kim")
        young.category_id = child.id
        db.commit()

        patrons.erase(db, [young.id, adult.id], ERASED_AT)

        assert _tallied(db, "erased") == [(0, 1), (child.id, 1)]

    def test_an_expiry_moved_later_counts_a_renewal(self, db):
        patron = _patron(db, "C1", "Lee")
        patron.expires_on = date(2027, 12, 31)

        patrons.count_renewal(db, patron, date(2026, 12, 31), ERASED_AT)

        assert _tallied(db, "renewed_card") == [(0, 1)]

    def test_a_first_expiry_set_renews_nothing(self, db):
        patron = _patron(db, "C1", "Lee")
        patron.expires_on = date(2027, 12, 31)

        patrons.count_renewal(db, patron, None, ERASED_AT)

        assert _tallied(db, "renewed_card") == []

    def test_an_expiry_brought_forward_renews_nothing(self, db):
        patron = _patron(db, "C1", "Lee")
        patron.expires_on = date(2026, 6, 30)

        patrons.count_renewal(db, patron, date(2026, 12, 31), ERASED_AT)

        assert _tallied(db, "renewed_card") == []


class TestAnonymise:
    def test_a_child_of_an_anonymised_guarantor_keeps_their_record_and_stands_alone(self, db):
        """Ticket 875, Q403: a guarantor anonymised names nobody, so the child answers for themselves."""
        guarantor = _patron(db, "C1", "Lee")
        child = _patron(db, "C2", "Roe")
        child.guarantor_id = guarantor.id
        db.commit()

        patrons.anonymise(db, [guarantor.id], ERASED_AT)
        db.commit()

        kept = db.get(Patron, child.id)
        assert (kept.surname, kept.card_number, kept.guarantor_id) == ("Roe", "C2", None)
