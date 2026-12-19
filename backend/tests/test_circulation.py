"""Tests for backend/circulation.py: which copies a scan names, the loan terms,
and how long loan history is kept."""

import logging
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import get_args

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy.exc import IntegrityError

import accession
import circulation
import fees
import folding
import lending
import settings_store
from database import SessionLocal
from enums import (
    FeeKind,
    FeePer,
    OverdueSender,
    OwnershipStatus,
    PatronBlockKind,
    PaymentMethod,
    RefusedRequestReason,
    SettingKey,
)
from models import (
    Book,
    CirculationMonth,
    Collection,
    DigitalLoan,
    Fee,
    FeeRule,
    Loan,
    LoanRule,
    Patron,
    PatronBlock,
    PatronCategory,
    PatronMessage,
    Receipt,
    User,
)
from schemas.fees import FeeTermsIn
from schemas.library import EXCEPTIONS_MAX, OpeningHours, WeeklyHours
from shelf import Shelf, join_station
from tests.strategies import witness

NOW = datetime(2026, 11, 22, 12, 0)


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


@pytest.fixture
def lender(db) -> User:
    user = User(username="desk", password_hash="x")
    db.add(user)
    db.commit()
    return user


def _loan(db, lender: User, *, returned: datetime | None) -> Loan:
    """A loan of a fresh Book to a name, lent long ago, returned at `returned` or still out."""
    book = Book(title="Lent")
    db.add(book)
    db.flush()
    loan = Loan(
        book_id=book.id,
        loaned_to_name="Kim",
        loaned_by_user_id=lender.id,
        loaned_at=NOW - timedelta(days=400),
        returned_at=returned,
    )
    db.add(loan)
    db.commit()
    return loan


def _library(db) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")


class TestRetentionDefaults:
    def test_a_household_keeps_every_loan_when_nobody_chose(self, db):
        assert circulation.retention(db) == circulation.Retention(days=None, chosen=False, confirmed=False)

    def test_a_library_keeps_loans_for_ninety_days_when_nobody_chose(self, db):
        _library(db)
        assert circulation.retention(db).days == 90

    def test_a_stored_value_nothing_can_read_falls_back_to_the_default(self, db):
        settings_store.set_value(db, SettingKey.LOAN_RETENTION, "soon")
        assert circulation.retention(db).chosen is False


class TestSetRetention:
    def test_the_first_period_is_refused_with_the_count_it_deletes(self, db, lender):
        _loan(db, lender, returned=NOW - timedelta(days=90))
        with pytest.raises(circulation.RetentionUnconfirmed) as refused:
            circulation.set_retention(db, 30, None, NOW)
        assert refused.value.count == 1
        assert circulation.retention(db).chosen is False

    def test_the_first_period_applies_once_its_count_is_confirmed(self, db, lender):
        _loan(db, lender, returned=NOW - timedelta(days=90))
        circulation.set_retention(db, 30, 1, NOW)
        assert circulation.retention(db) == circulation.Retention(days=30, chosen=True, confirmed=True)

    def test_a_later_shorter_period_that_deletes_loans_asks_for_the_count_again(self, db, lender):
        circulation.set_retention(db, 30, None, NOW)
        _loan(db, lender, returned=NOW - timedelta(days=20))
        with pytest.raises(circulation.RetentionUnconfirmed) as refused:
            circulation.set_retention(db, 10, None, NOW)
        assert (refused.value.count, circulation.retention(db).days) == (1, 30)

    def test_a_period_that_deletes_nothing_does_not_use_up_the_confirmation(self, db, lender):
        circulation.set_retention(db, 3650, None, NOW)
        _loan(db, lender, returned=NOW - timedelta(days=20))
        with pytest.raises(circulation.RetentionUnconfirmed):
            circulation.set_retention(db, 1, None, NOW)

    def test_a_longer_period_needs_no_count_whatever_it_would_delete(self, db, lender):
        circulation.set_retention(db, 10, None, NOW)
        _loan(db, lender, returned=NOW - timedelta(days=40))
        circulation.set_retention(db, 30, None, NOW)
        assert circulation.retention(db).days == 30

    def test_a_librarys_first_period_longer_than_its_default_still_asks_for_the_count(self, db, lender):
        _library(db)
        _loan(db, lender, returned=NOW - timedelta(days=200))
        with pytest.raises(circulation.RetentionUnconfirmed) as refused:
            circulation.set_retention(db, 120, None, NOW)
        assert refused.value.count == 1

    def test_keeping_every_loan_needs_no_count(self, db):
        circulation.set_retention(db, None, None, NOW)
        assert circulation.retention(db) == circulation.Retention(days=None, chosen=True, confirmed=False)


class TestPrune:
    def test_prune_deletes_exactly_the_returned_loans_outside_the_window(self, db, lender):
        _loan(db, lender, returned=NOW - timedelta(days=31))
        recent = _loan(db, lender, returned=NOW - timedelta(days=29)).id
        still_out = _loan(db, lender, returned=None).id
        circulation.set_retention(db, 30, 1, NOW)
        assert circulation.prune(db, NOW) == 1
        db.commit()
        assert {loan.id for loan in db.query(Loan)} == {recent, still_out}

    def test_an_unconfirmed_library_default_deletes_nothing(self, db, lender):
        _library(db)
        _loan(db, lender, returned=NOW - timedelta(days=365))
        assert circulation.prune(db, NOW) == 0

    def test_keeping_every_loan_deletes_nothing(self, db, lender):
        circulation.set_retention(db, 30, 0, NOW)
        _loan(db, lender, returned=NOW - timedelta(days=365))
        circulation.set_retention(db, None, None, NOW)
        assert circulation.prune(db, NOW) == 0

    def test_the_file_loans_that_ended_outside_the_window_are_counted_and_deleted(self, db, lender):
        book = Book(title="Lent as a file")
        db.add(book)
        db.flush()

        def file_loan(started: int, ends: int, given_back: int | None = None) -> int:
            """A file loan, each date that many days before `NOW`."""
            loan = DigitalLoan(
                book_id=book.id,
                borrower_user_id=lender.id,
                started_at=NOW - timedelta(days=started),
                ends_at=NOW - timedelta(days=ends),
                given_back_at=None if given_back is None else NOW - timedelta(days=given_back),
            )
            db.add(loan)
            db.flush()
            return loan.id

        file_loan(60, 46)
        file_loan(39, 25, given_back=35)
        kept = {file_loan(40, 26), file_loan(10, -4), file_loan(40, 26, given_back=29)}
        db.commit()

        assert circulation.removable(db, 30, NOW) == 2
        circulation.set_retention(db, 30, 2, NOW)
        assert circulation.prune(db, NOW) == 2
        db.commit()
        assert {loan.id for loan in db.query(DigitalLoan)} == kept


def _lent(
    db,
    lender: User,
    book: Book,
    issued: datetime,
    returned: datetime | None,
    *,
    due: datetime | None = None,
    renewals: int = 0,
) -> None:
    db.add(
        Loan(
            book_id=book.id,
            loaned_to_name="Kim",
            loaned_by_user_id=lender.id,
            loaned_at=issued,
            due_at=due,
            returned_at=returned,
            renewals=renewals,
        )
    )
    db.commit()


def _item(db, title: str = "Counted", *, private: bool = False) -> Book:
    book = Book(title=title, is_private=private)
    db.add(book)
    db.commit()
    return book


def _months(db) -> dict[tuple[int, int, int], tuple[str | None, int, int, int]]:
    return {
        (row.book_id, row.year, row.month): (row.title, row.issued, row.renewed, row.returned_late)
        for row in db.query(CirculationMonth)
    }


def _prune_at_thirty_days(db) -> int:
    circulation.set_retention(db, 30, circulation.removable(db, 30, NOW), NOW)
    removed = circulation.prune(db, NOW)
    db.commit()
    return removed


class TestWhatAPruneLeaves:
    def test_a_pruned_loan_is_counted_in_the_month_it_was_issued(self, db, lender):
        book = _item(db)
        _lent(db, lender, book, datetime(2025, 3, 30), datetime(2025, 4, 2))
        _prune_at_thirty_days(db)
        assert _months(db) == {(book.id, 2025, 3): (None, 1, 0, 0)}

    def test_renewals_and_a_return_after_the_due_date_are_counted(self, db, lender):
        book = _item(db)
        late = datetime(2025, 4, 2)
        _lent(db, lender, book, datetime(2025, 3, 1), late, due=datetime(2025, 3, 29), renewals=2)
        _lent(db, lender, book, datetime(2025, 3, 5), datetime(2025, 3, 20), due=datetime(2025, 4, 2))
        _prune_at_thirty_days(db)
        assert _months(db) == {(book.id, 2025, 3): (None, 2, 2, 1)}

    def test_a_loan_with_no_due_date_is_never_counted_late(self, db, lender):
        book = _item(db)
        _lent(db, lender, book, datetime(2025, 3, 1), datetime(2026, 1, 1))
        _prune_at_thirty_days(db)
        assert _months(db)[(book.id, 2025, 3)][3] == 0

    def test_a_later_prune_adds_to_the_month_already_counted(self, db, lender):
        book = _item(db)
        _lent(db, lender, book, datetime(2025, 3, 1), datetime(2025, 3, 10))
        _prune_at_thirty_days(db)
        _lent(db, lender, book, datetime(2025, 3, 15), datetime(2025, 3, 20))
        _prune_at_thirty_days(db)
        assert _months(db) == {(book.id, 2025, 3): (None, 2, 0, 0)}

    def test_a_loan_the_retention_keeps_is_not_counted(self, db, lender):
        book = _item(db)
        _lent(db, lender, book, NOW - timedelta(days=60), NOW - timedelta(days=10))
        _lent(db, lender, _item(db, "Out"), NOW - timedelta(days=60), None)
        _prune_at_thirty_days(db)
        assert _months(db) == {}

    def test_a_private_books_loans_are_deleted_and_add_no_row_and_no_total(self, db, lender):
        diary, public = _item(db, "Diary", private=True), _item(db)
        _lent(db, lender, diary, datetime(2025, 3, 1), datetime(2025, 3, 10))
        _lent(db, lender, public, datetime(2025, 3, 1), datetime(2025, 3, 10))
        assert _prune_at_thirty_days(db) == 2
        assert _months(db) == {(public.id, 2025, 3): (None, 1, 0, 0)}

    def test_a_trashed_public_books_loans_are_still_counted(self, db, lender):
        book = _item(db)
        _lent(db, lender, book, datetime(2025, 3, 1), datetime(2025, 3, 10))
        book.deleted_at = NOW
        db.commit()
        _prune_at_thirty_days(db)
        assert _months(db) == {(book.id, 2025, 3): (None, 1, 0, 0)}

    def test_a_trashed_private_books_loans_are_counted_nowhere(self, db, lender):
        diary = _item(db, "Diary", private=True)
        _lent(db, lender, diary, datetime(2025, 3, 1), datetime(2025, 3, 10))
        diary.deleted_at = NOW
        db.commit()
        assert _prune_at_thirty_days(db) == 1
        assert _months(db) == {}

    def test_a_book_made_private_after_lending_is_counted_nowhere(self, db, lender):
        book = _item(db)
        _lent(db, lender, book, datetime(2025, 3, 1), datetime(2025, 3, 10))
        book.is_private = True
        db.commit()
        _prune_at_thirty_days(db)
        assert _months(db) == {}

    def test_a_book_made_public_after_lending_is_counted_unnamed(self, db, lender):
        book = _item(db, private=True)
        _lent(db, lender, book, datetime(2025, 3, 1), datetime(2025, 3, 10))
        book.is_private = False
        db.commit()
        _prune_at_thirty_days(db)
        assert _months(db) == {(book.id, 2025, 3): (None, 1, 0, 0)}

    def test_a_prune_rolled_back_leaves_neither_the_count_nor_the_deletion(self, db, lender):
        book = _item(db)
        _lent(db, lender, book, datetime(2025, 3, 1), datetime(2025, 3, 10))
        circulation.set_retention(db, 30, 1, NOW)
        db.commit()
        assert circulation.prune(db, NOW) == 1
        db.rollback()
        assert _months(db) == {}
        assert db.query(Loan).count() == 1


def _owed_on(db, lender: User, loan: Loan) -> Fee:
    """A patron for `loan` and an overdue fee on it, committed."""
    patron = Patron(card_number=f"F{loan.id}", surname="Lee", given_names="Pat")
    db.add(patron)
    db.flush()
    loan.loaned_to_name, loan.loaned_to_patron_id = None, patron.id
    rule = fees.set_rule(db, (None, None), FeeTermsIn(amount_minor=50, per=FeePer.DAY), lender.id, NOW)
    fee = Fee(
        patron_id=patron.id,
        loan_id=loan.id,
        kind=FeeKind.OVERDUE,
        currency="EUR",
        amount_minor=150,
        late_days=3,
        charged_days=3,
        fee_rule_id=rule.id,
        charged_at=NOW,
    )
    db.add(fee)
    db.commit()
    return fee


class TestALoanAFeeIsOwedOn:
    def test_the_prune_keeps_it_and_its_count_equals_its_delete(self, db, lender):
        owed = _loan(db, lender, returned=NOW - timedelta(days=60))
        _owed_on(db, lender, owed)
        _loan(db, lender, returned=NOW - timedelta(days=60))
        counted = circulation.removable(db, 30, NOW)
        assert (counted, _prune_at_thirty_days(db)) == (1, 1)
        assert [loan.id for loan in db.query(Loan)] == [owed.id]

    @staticmethod
    def _paid_long_ago(db, lender: User, loan: Loan) -> Fee:
        fee = _owed_on(db, lender, loan)
        fee.charged_at = NOW - timedelta(days=60)
        payment = fees.Payment(total_minor=150, method=PaymentMethod.CASH, request_key=f"k-{fee.id}")
        fees.pay(db, loan.loaned_to_patron_id or 0, payment, lender, False, NOW - timedelta(days=50))
        db.commit()
        return fee

    def test_once_its_fee_is_paid_the_prune_takes_it_and_the_fee_keeps_only_its_amount(self, db, lender):
        loan = _loan(db, lender, returned=NOW - timedelta(days=60))
        fee_id = self._paid_long_ago(db, lender, loan).id
        assert (circulation.removable(db, 30, NOW), _prune_at_thirty_days(db)) == (1, 1)
        db.expire_all()
        fee = db.get(Fee, fee_id)
        assert (fee.patron_id, fee.loan_id, fee.anonymised_at, fee.amount_minor) == (None, None, NOW, 150)
        assert db.query(Receipt).one().patron_id is None

    def test_nothing_is_anonymised_before_a_period_is_confirmed(self, db, lender):
        loan = _loan(db, lender, returned=NOW - timedelta(days=60))
        fee_id = self._paid_long_ago(db, lender, loan).id
        settings_store.set_value(db, SettingKey.LOAN_RETENTION, "30")
        assert circulation.prune(db, NOW) == 0
        db.commit()
        db.expire_all()
        assert db.get(Fee, fee_id).patron_id is not None
        assert db.query(Receipt).one().patron_id is not None

    def test_a_purge_keeps_the_fee_and_cuts_its_loan(self, db, lender):
        loan = _loan(db, lender, returned=NOW - timedelta(days=5))
        fee_id = _owed_on(db, lender, loan).id
        lending.count_out(db, db.get(Book, loan.book_id))
        db.commit()
        db.expire_all()
        fee = db.get(Fee, fee_id)
        assert (fee.loan_id, fee.amount_minor, db.query(Loan).count()) == (None, 150, 0)


class TestWhatAPurgeLeaves:
    def test_a_public_books_purge_titles_the_months_a_prune_counted_before(self, db, lender):
        book = _item(db, "Weeded")
        _lent(db, lender, book, datetime(2025, 3, 1), datetime(2025, 3, 10))
        _prune_at_thirty_days(db)
        _lent(db, lender, book, NOW - timedelta(days=5), None)
        lending.count_out(db, book)
        db.commit()
        march, this_month = (2025, 3), (NOW - timedelta(days=5)).timetuple()[:2]
        assert _months(db) == {
            (book.id, *march): ("Weeded", 1, 0, 0),
            (book.id, *this_month): ("Weeded", 1, 0, 0),
        }


class TestAMonthIsAddedToInTheDatabase:
    def test_a_writer_holding_the_month_from_before_another_commit_loses_neither_count(self, db, lender):
        """A purge and a prune over one month, interleaved as two transactions are.

        The purge's session read the month before the prune committed; a sum made
        from that read would write 5 + 1 over the prune's 6, and one count is gone.
        """
        book = _item(db)
        db.add(CirculationMonth(book_id=book.id, year=2025, month=3, issued=5, renewed=0, returned_late=0))
        _lent(db, lender, book, datetime(2025, 3, 1), datetime(2025, 3, 10))
        _lent(db, lender, book, datetime(2025, 3, 15), None)
        purging = SessionLocal()
        try:
            # Held by name: the session's identity map is weak, and a month
            # nothing holds is read afresh, which hides the race.
            read_before = purging.get_one(CirculationMonth, (book.id, 2025, 3))
            assert read_before.issued == 5
            _prune_at_thirty_days(db)
            lending.count_out(purging, purging.get_one(Book, book.id))
            purging.commit()
        finally:
            purging.close()
        db.expire_all()
        assert _months(db)[(book.id, 2025, 3)][1:] == (7, 0, 0)

    def test_a_merge_holding_the_keepers_month_from_before_a_prune_loses_neither_count(self, db, lender):
        """A merge's carry and a prune's tally over the keeper's month, interleaved.

        The merge's session read the keeper's March at 5 before the prune committed
        6; a carry that summed from that read would write 5 + 2 over it.
        """
        keeper, loser = _item(db, "Dune"), _item(db, "Dune (copy)")
        db.add(CirculationMonth(book_id=keeper.id, year=2025, month=3, issued=5, renewed=0, returned_late=0))
        db.add(CirculationMonth(book_id=loser.id, year=2025, month=3, issued=2, renewed=0, returned_late=0))
        _lent(db, lender, keeper, datetime(2025, 3, 1), datetime(2025, 3, 10))
        merging = SessionLocal()
        try:
            # Held by name, as above: a month nothing holds is read afresh.
            read_before = merging.get_one(CirculationMonth, (keeper.id, 2025, 3))
            assert read_before.issued == 5
            _prune_at_thirty_days(db)
            folding.fold(merging, merging.get_one(Book, keeper.id), [merging.get_one(Book, loser.id)])
            merging.commit()
        finally:
            merging.close()
        db.expire_all()
        assert _months(db)[(keeper.id, 2025, 3)][1:] == (8, 0, 0)


class TestCopies:
    ISBN = "9780306406157"

    def test_a_copy_not_owned_is_not_a_copy_the_desk_can_lend(self, client, admin, make_book, db):
        owned = make_book(admin["headers"], isbn=self.ISBN)
        unowned = make_book(admin["headers"], ownership=OwnershipStatus.NOT_OWNED)
        db.get(Book, unowned["id"]).instance = db.get(Book, owned["id"]).instance
        db.commit()
        scan = circulation.copies(Shelf.seen_by(db, admin["user"]["id"]), self.ISBN)
        assert [book.id for book in scan.copies] == [owned["id"]]

    def test_a_withdrawn_copy_is_not_a_copy_the_desk_can_lend(self, client, admin, make_book, db):
        withdrawn = make_book(admin["headers"], isbn=self.ISBN)
        db.get(Book, withdrawn["id"]).ownership = OwnershipStatus.WITHDRAWN
        db.commit()
        assert circulation.copies(Shelf.seen_by(db, admin["user"]["id"]), self.ISBN).copies == []
        every = circulation.copies(Shelf.seen_by(db, admin["user"]["id"]), self.ISBN, lendable=False)
        assert [book.id for book in every.copies] == [withdrawn["id"]]

    def _held_twice(self, admin, make_book, db) -> tuple[int, int]:
        public = make_book(admin["headers"], isbn=self.ISBN)
        private = make_book(admin["headers"], is_private=True)
        db.get(Book, private["id"]).instance = db.get(Book, public["id"]).instance
        db.commit()
        return public["id"], private["id"]

    def test_a_station_finds_the_public_copies_alone(self, client, admin, make_book, db):
        public, _ = self._held_twice(admin, make_book, db)
        join_station(db, 1)
        scan = circulation.copies(Shelf.seen_by(db, admin["user"]["id"]), self.ISBN)
        assert [book.id for book in scan.copies] == [public]

    def test_the_desk_finds_the_private_one_past_the_station(self, client, admin, make_book, db):
        public, private = self._held_twice(admin, make_book, db)
        join_station(db, 1)
        scan = circulation.copies(Shelf.at_the_desk(db, admin["user"]["id"]), self.ISBN)
        assert [book.id for book in scan.copies] == [public, private]

    def test_a_copy_private_to_another_member_is_not_found(self, client, admin, member, make_book, db):
        make_book(admin["headers"], isbn=self.ISBN, is_private=True)
        assert circulation.copies(Shelf.seen_by(db, member["user"]["id"]), self.ISBN).copies == []

    def test_a_code_no_copy_could_carry_is_unreadable(self, db, admin):
        """A space is in no label and no existing number, so the shape alone refuses it."""
        with pytest.raises(circulation.UnreadableCode):
            circulation.copies(Shelf.seen_by(db, admin["user"]["id"]), "hello there")

    def test_a_card_names_no_copy(self, db, admin):
        with pytest.raises(circulation.UnreadableCode):
            circulation.copies(Shelf.seen_by(db, admin["user"]["id"]), accession.card_code(7))

    def test_a_well_shaped_number_nobody_carries_names_no_copy(self, db, admin):
        assert circulation.copies(Shelf.seen_by(db, admin["user"]["id"]), "hello").copies == []

    def test_an_existing_number_names_its_copy_however_it_is_cased(self, client, admin, make_book, db):
        book = make_book(admin["headers"])
        db.get(Book, book["id"]).existing_number = "K-12"
        db.commit()
        scan = circulation.copies(Shelf.seen_by(db, admin["user"]["id"]), "k-12\n")
        assert [copy.id for copy in scan.copies] == [book["id"]]

    def test_a_label_a_merge_kept_as_the_existing_number_names_the_copy(self, client, admin, make_book, db):
        """A merge may store a minted number there, so a label scan reads both columns."""
        book = make_book(admin["headers"])
        dropped = accession.mint(book["id"] + 1000)
        db.get(Book, book["id"]).existing_number = dropped
        db.commit()
        scan = circulation.copies(Shelf.seen_by(db, admin["user"]["id"]), dropped)
        assert [copy.id for copy in scan.copies] == [book["id"]]


class TestCopiesEachNames:
    ISBN = "9780306406157"
    OTHER = "9780141036144"
    NOBODYS = "9780262033848"

    def _copies(self, make_book, db, headers, isbn: str, how_many: int) -> list[int]:
        """`how_many` copies of `isbn`, oldest first, sharing one description."""
        first = make_book(headers, isbn=isbn)
        ids = [first["id"]]
        for _ in range(how_many - 1):
            copy = make_book(headers)
            db.get(Book, copy["id"]).instance = db.get(Book, first["id"]).instance
            ids.append(copy["id"])
        db.commit()
        return ids

    def test_the_isbns_of_one_list_name_at_most_the_cap_the_oldest_first(self, client, admin, make_book, db):
        oldest, _ = self._copies(make_book, db, admin["headers"], self.ISBN, 2)

        named = circulation.copies_each_names(Shelf.seen_by(db, admin["user"]["id"]), [self.ISBN], 1)

        assert [book.id for book in named[self.ISBN] or []] == [oldest]

    def test_an_isbn_whose_copies_all_fall_past_the_cap_is_not_named_empty(
        self, client, admin, make_book, db
    ):
        """None says it names copies the cap left out; the empty list is kept for an ISBN naming none."""
        self._copies(make_book, db, admin["headers"], self.ISBN, 1)
        self._copies(make_book, db, admin["headers"], self.OTHER, 1)

        named = circulation.copies_each_names(
            Shelf.seen_by(db, admin["user"]["id"]), [self.ISBN, self.OTHER, self.NOBODYS], 1
        )

        assert (named[self.OTHER], named[self.NOBODYS]) == (None, [])

    def test_a_capped_isbn_held_only_by_another_members_private_copy_still_names_nothing(
        self, client, admin, member, make_book, db
    ):
        """The check past the cap reads the member's Shelf: that ISBN reads as one nobody holds."""
        self._copies(make_book, db, admin["headers"], self.ISBN, 1)
        make_book(admin["headers"], isbn=self.OTHER, is_private=True)

        named = circulation.copies_each_names(
            Shelf.seen_by(db, member["user"]["id"]), [self.ISBN, self.OTHER], 1
        )

        assert named[self.OTHER] == []


#: Terms no default carries, so a reading of them names the row it came from.
STAFF_TERMS = circulation.Rule(
    loan_period_days=90, renewals_allowed=9, max_concurrent_loans=30, max_open_requests=10
)
DEFAULT_TERMS = circulation.Rule(
    loan_period_days=14, renewals_allowed=1, max_concurrent_loans=5, max_open_requests=3
)


def _category(db, name: str = "Staff") -> PatronCategory:
    category = PatronCategory(name=name, created_at=NOW)
    db.add(category)
    db.commit()
    return category


class TestRule:
    def test_an_empty_rule_table_reads_as_the_default_rule_for_every_key(self, db):
        staff = _category(db)
        assert circulation.terms_for(db, None) == circulation.DEFAULT_RULE
        assert circulation.terms_for(db, staff.id) == circulation.DEFAULT_RULE

    def test_a_rule_with_no_period_issues_no_due_date(self, db):
        assert circulation.due_at(db, _now(), circulation.Rule(None, 0, None, None)) is None

    def test_a_category_with_terms_of_its_own_reads_them(self, db):
        staff = _category(db)
        circulation.set_rule(db, DEFAULT_TERMS)
        circulation.set_rule(db, STAFF_TERMS, staff.id)
        db.commit()
        assert circulation.terms_for(db, staff.id) == STAFF_TERMS

    def test_a_category_without_a_row_falls_back_to_the_default_row(self, db):
        staff, child = _category(db), _category(db, "Child")
        circulation.set_rule(db, DEFAULT_TERMS)
        circulation.set_rule(db, STAFF_TERMS, staff.id)
        db.commit()
        assert circulation.terms_for(db, child.id) == DEFAULT_TERMS

    def test_another_categorys_terms_never_reach_the_default(self, db):
        """With no default row, a category's row is not the lowest id the old reader took."""
        staff = _category(db)
        circulation.set_rule(db, STAFF_TERMS, staff.id)
        db.commit()
        assert circulation.terms_for(db, None) == circulation.DEFAULT_RULE

    def test_removing_a_categorys_terms_returns_it_to_the_default(self, db):
        staff = _category(db)
        circulation.set_rule(db, DEFAULT_TERMS)
        circulation.set_rule(db, STAFF_TERMS, staff.id)
        circulation.remove_terms(db, staff.id)
        db.commit()
        assert circulation.own_terms(db, staff.id) is None
        assert circulation.terms_for(db, staff.id) == DEFAULT_TERMS

    @pytest.mark.parametrize("key", ["default", "category"])
    def test_a_second_row_for_one_key_is_refused_by_the_database(self, db, key):
        """`uq_loan_rules_one_per_key`, on whichever engine the suite points at."""
        category_id = None if key == "default" else _category(db).id
        for _ in range(2):
            db.add(LoanRule(category_id=category_id, renewals_allowed=0))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


class TestTheBorrowersTerms:
    @pytest.fixture
    def staff(self, db) -> int:
        """A category with terms of its own, in library mode."""
        _library(db)
        category = _category(db)
        circulation.set_rule(db, DEFAULT_TERMS, category.id)
        db.commit()
        return category.id

    def test_a_patron_borrows_under_their_category(self, db, staff):
        patron = Patron(surname="Pat", card_number="C1", category_id=staff)
        db.add(patron)
        db.commit()
        assert circulation.borrower_terms(db, patron.id, None, collection_id=None) == DEFAULT_TERMS

    def test_a_typed_name_borrows_under_no_terms(self, db):
        assert circulation.borrower_terms(db, None, None, collection_id=None) is None

    def test_a_member_borrows_under_the_named_category(self, db, staff, lender):
        circulation.name_member_category(db, staff)
        assert circulation.borrower_terms(db, None, lender.id, collection_id=None) == DEFAULT_TERMS

    def test_a_member_borrows_under_the_default_while_none_is_named(self, db, staff, lender):
        assert circulation.borrower_terms(db, None, lender.id, collection_id=None) == circulation.DEFAULT_RULE

    def test_a_member_in_a_household_borrows_under_no_terms(self, db, staff, lender):
        circulation.name_member_category(db, staff)
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        assert circulation.borrower_terms(db, None, lender.id, collection_id=None) is None


class TestTheRequestLimit:
    """`circulation.request_limit`: the one figure every request door reads (841 phase 5)."""

    @staticmethod
    def _patron(db, category_id: int | None = None) -> int:
        patron = Patron(surname="Pat", card_number="R1", category_id=category_id)
        db.add(patron)
        db.commit()
        return patron.id

    def test_an_empty_rule_table_holds_a_patron_to_five(self, db):
        assert circulation.request_limit(db, self._patron(db)) == lending.RequestLimit(5)

    def test_a_patron_is_held_to_their_categorys_figure_not_the_defaults(self, db):
        _library(db)
        staff = _category(db)
        circulation.set_rule(db, STAFF_TERMS)
        circulation.set_rule(db, DEFAULT_TERMS, staff.id)
        db.commit()
        assert (
            circulation.request_limit(db, self._patron(db, staff.id)).figure
            == DEFAULT_TERMS.max_open_requests
        )

    def test_terms_naming_no_request_limit_hold_the_patron_to_none(self, db):
        circulation.set_rule(db, circulation.Rule(28, 2, None, None))
        db.commit()
        assert circulation.request_limit(db, self._patron(db)) == lending.RequestLimit(None)


#: The item half of four keys, each a period no other carries, so a reading
#: names the row it came from. No limits: a row naming a collection has none.
CELL_TERMS = circulation.Rule(7, 0, None, None)
SHELF_TERMS = circulation.Rule(10, 1, None, None)


def _shelf(db, name: str = "DVDs") -> Collection:
    shelf = Collection(name=name)
    db.add(shelf)
    db.commit()
    return shelf


class TestTermsFollowTheShelf:
    """The item half asks `(cat, coll)`, `(default, coll)`, `(cat, default)`,
    `(default, default)`; the borrower half the last two alone (owner, Q192, Q194)."""

    @pytest.fixture
    def keys(self, db) -> tuple[int, int]:
        """A category and a collection, with a row at every key of the two."""
        staff, shelf = _category(db), _shelf(db)
        circulation.set_rule(db, DEFAULT_TERMS)
        circulation.set_rule(db, STAFF_TERMS, staff.id)
        circulation.set_rule(db, SHELF_TERMS, None, shelf.id)
        circulation.set_rule(db, CELL_TERMS, staff.id, shelf.id)
        db.commit()
        return staff.id, shelf.id

    @staticmethod
    def _period(db, category_id: int | None, collection_id: int | None) -> int | None:
        return circulation.terms_for(db, category_id, collection_id).loan_period_days

    def test_a_cell_wins_over_every_other_key(self, db, keys):
        assert self._period(db, *keys) == CELL_TERMS.loan_period_days

    def test_the_collection_wins_over_the_category_and_the_default(self, db, keys):
        staff, shelf = keys
        circulation.remove_terms(db, staff, shelf)
        db.commit()
        assert self._period(db, staff, shelf) == SHELF_TERMS.loan_period_days

    def test_the_category_wins_over_the_default_with_no_collection_row(self, db, keys):
        staff, shelf = keys
        circulation.collection_gone(db, shelf)
        db.commit()
        assert self._period(db, staff, shelf) == STAFF_TERMS.loan_period_days

    def test_the_default_is_read_where_no_other_key_has_a_row(self, db, keys):
        staff, shelf = keys
        circulation.collection_gone(db, shelf)
        circulation.remove_terms(db, staff)
        db.commit()
        assert self._period(db, staff, shelf) == DEFAULT_TERMS.loan_period_days

    def test_a_category_row_does_not_beat_a_collection_row(self, db):
        staff, shelf = _category(db), _shelf(db)
        circulation.set_rule(db, STAFF_TERMS, staff.id)
        circulation.set_rule(db, SHELF_TERMS, None, shelf.id)
        db.commit()
        assert self._period(db, staff.id, shelf.id) == SHELF_TERMS.loan_period_days

    def test_a_borrower_with_no_category_reads_the_collection_row(self, db, keys):
        assert self._period(db, None, keys[1]) == SHELF_TERMS.loan_period_days

    def test_a_copy_on_no_collection_reads_the_category_half(self, db, keys):
        assert circulation.terms_for(db, keys[0], None) == STAFF_TERMS

    def test_another_collections_row_is_never_read(self, db, keys):
        assert self._period(db, keys[0], _shelf(db, "Maps").id) == STAFF_TERMS.loan_period_days

    def test_the_limits_come_from_the_category_whatever_row_gives_the_period(self, db, keys):
        assert circulation.terms_for(db, *keys) == circulation.Rule(
            loan_period_days=CELL_TERMS.loan_period_days,
            renewals_allowed=CELL_TERMS.renewals_allowed,
            max_concurrent_loans=STAFF_TERMS.max_concurrent_loans,
            max_open_requests=STAFF_TERMS.max_open_requests,
        )

    def test_the_item_terms_name_the_key_they_came_from(self, db, keys):
        staff, shelf = keys
        circulation.remove_terms(db, staff, shelf)
        db.commit()
        assert circulation.item_terms(db, staff, shelf) == ((None, shelf), SHELF_TERMS)

    def test_the_item_terms_of_an_empty_table_come_from_no_key(self, db):
        assert circulation.item_terms(db, None, _shelf(db).id) == (None, circulation.DEFAULT_RULE)

    @pytest.mark.parametrize("limit", ["max_concurrent_loans", "max_open_requests"])
    def test_a_row_naming_a_collection_with_a_limit_is_refused_by_the_database(self, db, limit):
        """`ck_loan_rules_shelf_sets_no_limits`, on whichever engine the suite points at."""
        db.add(LoanRule(collection_id=_shelf(db).id, renewals_allowed=0, **{limit: 2}))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    @pytest.mark.parametrize("cell", [False, True])
    def test_a_second_row_for_one_collection_key_is_refused_by_the_database(self, db, cell):
        """`uq_loan_rules_one_per_key` over both keys, on whichever engine the suite points at."""
        category_id = _category(db).id if cell else None
        shelf = _shelf(db)
        for _ in range(2):
            db.add(LoanRule(category_id=category_id, collection_id=shelf.id, renewals_allowed=0))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    def test_deleting_a_collections_rows_leaves_every_other_key(self, db, keys):
        circulation.collection_gone(db, keys[1])
        db.commit()
        assert [(row.category_id, row.collection_id) for row in db.query(LoanRule).order_by(LoanRule.id)] == [
            (None, None),
            (keys[0], None),
        ]

    def test_a_retired_categorys_rows_go_with_its_cells(self, db, keys):
        circulation.category_gone(db, keys[0])
        db.commit()
        assert [(row.category_id, row.collection_id) for row in db.query(LoanRule).order_by(LoanRule.id)] == [
            (None, None),
            (None, keys[1]),
        ]

    def test_the_keyed_rows_are_every_row_naming_a_collection(self, db, keys):
        found = [(row.category_id, row.collection_id) for row in circulation.keyed_by_collection(db)]
        assert found == [(None, keys[1]), keys]

    def test_a_collections_period_still_moves_off_a_closed_day(self, db):
        _hours(db)
        shelf = _shelf(db)
        circulation.set_rule(db, circulation.Rule(14, 0, None, None), None, shelf.id)
        db.commit()
        terms = circulation.terms_for(db, None, shelf.id)
        assert circulation.due_at(db, _issued_for(SUNDAY), terms) == datetime(2026, 12, 7, 12)


class TestTheBorrowersTermsOnAShelf:
    @pytest.fixture
    def keys(self, db) -> tuple[int, int]:
        """A category and a collection with a cell and a collection row, in library mode."""
        _library(db)
        staff, shelf = _category(db), _shelf(db)
        circulation.set_rule(db, SHELF_TERMS, None, shelf.id)
        circulation.set_rule(db, CELL_TERMS, staff.id, shelf.id)
        db.commit()
        return staff.id, shelf.id

    def _patron(self, db, category_id: int | None) -> int:
        patron = Patron(surname="Pat", card_number="C1", category_id=category_id)
        db.add(patron)
        db.commit()
        return patron.id

    def test_a_patron_borrows_a_copy_under_their_categorys_cell(self, db, keys):
        terms = circulation.borrower_terms(db, self._patron(db, keys[0]), None, collection_id=keys[1])
        assert terms is not None
        assert terms.loan_period_days == CELL_TERMS.loan_period_days

    def test_a_member_in_library_mode_borrows_under_the_member_categorys_cell(self, db, keys, lender):
        circulation.name_member_category(db, keys[0])
        terms = circulation.borrower_terms(db, None, lender.id, collection_id=keys[1])
        assert terms is not None
        assert terms.loan_period_days == CELL_TERMS.loan_period_days

    def test_a_patron_in_a_household_reads_the_default_whatever_the_collection(self, db, keys):
        patron = self._patron(db, keys[0])
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        assert circulation.borrower_terms(db, patron, None, collection_id=keys[1]) == circulation.DEFAULT_RULE

    def test_a_typed_name_in_library_mode_falls_back_to_the_collection(self, db, keys):
        assert circulation.fallback_terms(db, keys[1]).loan_period_days == SHELF_TERMS.loan_period_days

    def test_a_household_falls_back_to_the_default_whatever_the_collection(self, db, keys):
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        assert circulation.fallback_terms(db, keys[1]) == circulation.DEFAULT_RULE


#: A Sunday; the library below is closed on Sundays.
SUNDAY = date(2026, 12, 6)
OPEN = [{"opens": "09:00", "closes": "18:00"}]
FORTNIGHT = circulation.Rule(
    loan_period_days=14, renewals_allowed=1, max_concurrent_loans=None, max_open_requests=None
)


def _hours(
    db,
    *,
    closed: tuple[date, ...] = (),
    closures: tuple[dict, ...] = (),
    every_day_closed: bool = False,
    zone: str = "Europe/Vienna",
) -> None:
    """Library mode in `zone`, open every weekday but Sunday unless
    `every_day_closed`, closed on each of `closed` and by each of `closures`."""
    _library(db)
    week = {} if every_day_closed else dict.fromkeys(("mon", "tue", "wed", "thu", "fri", "sat"), OPEN)
    exceptions = [{"on": day.isoformat(), "spans": []} for day in closed]
    settings_store.set_json(
        db, SettingKey.OPENING_HOURS, {"week": week, "exceptions": exceptions, "closures": list(closures)}
    )
    settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, zone)
    db.commit()


def _issued_for(due: date) -> datetime:
    """The issue instant whose fortnight falls due at noon on `due`."""
    return datetime.combine(due, datetime.min.time()).replace(hour=12) - timedelta(days=14)


class TestADueDateSkipsClosedDays:
    def test_a_due_date_on_a_weekly_closed_day_moves_to_the_next_open_day(self, db):
        _hours(db)
        assert circulation.due_at(db, _issued_for(SUNDAY), FORTNIGHT) == datetime(2026, 12, 7, 12)

    def test_a_due_date_inside_a_closure_moves_past_it(self, db):
        _hours(db, closed=(date(2026, 12, 8), date(2026, 12, 9)))
        assert circulation.due_at(db, _issued_for(date(2026, 12, 8)), FORTNIGHT) == datetime(2026, 12, 10, 12)

    def test_a_due_date_inside_a_closure_over_a_run_of_days_moves_past_its_last(self, db):
        _hours(db, closures=({"first": "2026-12-08", "last": "2026-12-11"},))
        assert circulation.due_at(db, _issued_for(date(2026, 12, 9)), FORTNIGHT) == datetime(2026, 12, 12, 12)

    def test_a_due_date_on_an_open_day_stays(self, db):
        _hours(db)
        assert circulation.due_at(db, _issued_for(date(2026, 12, 5)), FORTNIGHT) == datetime(2026, 12, 5, 12)

    def test_a_library_with_no_hours_keeps_the_plain_date(self, db):
        _library(db)
        db.commit()
        assert circulation.due_at(db, _issued_for(SUNDAY), FORTNIGHT) == datetime(2026, 12, 6, 12)

    def test_a_household_keeps_the_plain_date_whatever_hours_are_stored(self, db):
        _hours(db)
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        db.commit()
        assert circulation.due_at(db, _issued_for(SUNDAY), FORTNIGHT) == datetime(2026, 12, 6, 12)

    def test_a_library_closed_every_day_keeps_the_plain_date_and_says_so(self, db, caplog):
        _hours(db, every_day_closed=True)
        with caplog.at_level(logging.WARNING, logger="circulation"):
            assert circulation.due_at(db, _issued_for(SUNDAY), FORTNIGHT) == datetime(2026, 12, 6, 12)
        assert "No open day within 366 days of a due date on 2026-12-06" in caplog.text

    def test_the_date_is_the_library_zones(self, db):
        """23:30 UTC on Saturday is Sunday in Vienna, so it moves a day, at the same wall clock time."""
        _hours(db, zone="Europe/Vienna")
        assert circulation.on_an_open_day(db, datetime(2026, 12, 5, 23, 30)) == datetime(2026, 12, 6, 23, 30)

    def test_a_library_with_no_zone_keeps_the_plain_date(self, db):
        """No local date to read: 00:30 UTC on Sunday is a Saturday evening west of Greenwich."""
        _hours(db, zone="")
        assert circulation.on_an_open_day(db, datetime(2026, 12, 6, 0, 30)) == datetime(2026, 12, 6, 0, 30)

    def test_a_move_across_the_clock_change_keeps_the_wall_clock_time(self, db):
        """Saturday 27 March 2027 at 12:00 in Vienna is 11:00 UTC; summer time
        starts that Sunday, so Monday at 12:00 is 10:00 UTC."""
        _hours(db, closed=(date(2027, 3, 27),), zone="Europe/Vienna")
        assert circulation.on_an_open_day(db, datetime(2027, 3, 27, 11)) == datetime(2027, 3, 29, 10)


def _out(db, lender: User, due: datetime, *, returned: datetime | None = None, private: bool = False) -> Loan:
    book = Book(title="Out", is_private=private)
    db.add(book)
    db.flush()
    loan = Loan(
        book_id=book.id, loaned_to_name="Kim", loaned_by_user_id=lender.id, due_at=due, returned_at=returned
    )
    db.add(loan)
    db.commit()
    return loan


class TestMovingLoansOffANewClosure:
    """`move_off_closed_days`, at `NOW`, a fortnight before the closure."""

    CLOSURE = (date(2026, 12, 8), date(2026, 12, 9))

    def test_only_a_loan_due_inside_the_closure_moves(self, db, lender):
        _hours(db, closed=self.CLOSURE)
        inside = _out(db, lender, datetime(2026, 12, 9, 10))
        sunday = _out(db, lender, datetime(2026, 12, 6, 10))
        after = _out(db, lender, datetime(2026, 12, 10, 10))
        assert circulation.move_off_closed_days(db, lender, self.CLOSURE, NOW) == 1
        db.commit()
        assert [db.get(Loan, loan.id).due_at for loan in (inside, sunday, after)] == [
            datetime(2026, 12, 10, 10),
            datetime(2026, 12, 6, 10),
            datetime(2026, 12, 10, 10),
        ]

    def test_a_loan_due_inside_a_closure_over_a_run_of_days_moves_past_its_last(self, db, lender):
        _hours(db, closures=({"first": "2026-12-08", "last": "2026-12-11"},))
        loan = _out(db, lender, datetime(2026, 12, 10, 10))
        assert circulation.move_off_closed_days(db, lender, (date(2026, 12, 10),), NOW) == 1
        db.commit()
        assert db.get(Loan, loan.id).due_at == datetime(2026, 12, 12, 10)

    def test_a_second_call_moves_nothing(self, db, lender):
        _hours(db, closed=self.CLOSURE)
        _out(db, lender, datetime(2026, 12, 8, 10))
        assert circulation.move_off_closed_days(db, lender, self.CLOSURE, NOW) == 1
        db.commit()
        assert circulation.move_off_closed_days(db, lender, self.CLOSURE, NOW) == 0

    def test_a_day_the_hours_do_not_close_moves_nothing(self, db, lender):
        _hours(db)
        loan = _out(db, lender, datetime(2026, 12, 8, 10))
        assert circulation.move_off_closed_days(db, lender, self.CLOSURE, NOW) == 0
        assert db.get(Loan, loan.id).due_at == datetime(2026, 12, 8, 10)

    def test_an_overdue_loan_and_a_returned_one_keep_their_dates(self, db, lender):
        _hours(db, closed=self.CLOSURE)
        late = _out(db, lender, datetime(2026, 12, 8, 10))
        back = _out(db, lender, datetime(2026, 12, 9, 10), returned=datetime(2026, 12, 9, 13))
        moved = circulation.move_off_closed_days(db, lender, self.CLOSURE, datetime(2026, 12, 8, 11))
        assert moved == 0
        assert [db.get(Loan, loan.id).due_at for loan in (late, back)] == [
            datetime(2026, 12, 8, 10),
            datetime(2026, 12, 9, 10),
        ]

    def test_a_household_moves_nothing(self, db, lender):
        _hours(db, closed=self.CLOSURE)
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        db.commit()
        _out(db, lender, datetime(2026, 12, 8, 10))
        assert circulation.move_off_closed_days(db, lender, self.CLOSURE, NOW) == 0

    def test_a_loan_of_a_private_copy_the_admin_does_not_see_keeps_its_date(self, db, lender):
        _hours(db, closed=self.CLOSURE)
        hidden = _out(db, lender, datetime(2026, 12, 8, 10), private=True)
        assert circulation.move_off_closed_days(db, lender, self.CLOSURE, NOW) == 0
        assert db.get(Loan, hidden.id).due_at == datetime(2026, 12, 8, 10)

    def test_a_loan_to_a_typed_name_moves_no_later_than_the_default_terms_hard_due_date(self, db, lender):
        """A typed name renews under the default terms, so a closure reads them
        too: due Tuesday inside a closure ending on the hard due date, the loan
        falls due at Monday's closing, 18:00 in Vienna, not on Thursday."""
        _hours(db, closed=self.CLOSURE)
        circulation.set_rule(db, replace(FORTNIGHT, hard_due_on=date(2026, 12, 9)))
        db.commit()
        loan = _out(db, lender, datetime(2026, 12, 8, 10))
        assert circulation.move_off_closed_days(db, lender, self.CLOSURE, NOW) == 1
        db.commit()
        assert db.get(Loan, loan.id).due_at == datetime(2026, 12, 7, 17)


#: Hours from `_RENEWED_FROM` to a loan's due date, days to its hard due date,
#: and hours to the renewal, each either side, so the date may be ahead, on a
#: closed Sunday or passed, and the loan due before, at or after it.
_A_RENEWAL = st.tuples(st.integers(-40 * 24, 40 * 24), st.integers(-30, 30), st.integers(-40 * 24, 40 * 24))
_RENEWED_FROM = datetime(2026, 12, 1, 12)


def _due_before_a_passed_date(drawn: tuple[int, int, int]) -> bool:
    due, hard, at = drawn
    return due < hard * 24 < at - 24


class TestARenewalIsLaterThanNowAndTheDueDateOrNothing:
    """`circulation.settle_due`'s invariant, through `lending.renew` and
    `at_hard_due_date`, under hours closing every Sunday in Vienna."""

    @pytest.mark.property
    @settings(suppress_health_check=[HealthCheck.function_scoped_fixture])
    @given(drawn=_A_RENEWAL)
    def test_a_renewal_settles_later_than_both_or_changes_nothing_and_is_flagged(self, db, drawn):
        _hours(db)
        due_hours, hard_days, at_hours = drawn
        due = _RENEWED_FROM + timedelta(hours=due_hours)
        now = _RENEWED_FROM + timedelta(hours=at_hours)
        rule = replace(FORTNIGHT, hard_due_on=_RENEWED_FROM.date() + timedelta(days=hard_days))
        loan = Loan(due_at=due, renewals=0, in_building=False)

        settle = circulation.settle_due(db, loan, rule, now)
        renewed = lending.renew(
            loan, now, rule.loan_period_days, rule.renewals_allowed, settle, wanted=False, wait=None
        )

        if renewed:
            assert (loan.due_at or due) > max(now, due)
        else:
            assert (loan.due_at, loan.renewals) == (due, 0)
            assert circulation.at_hard_due_date(db, loan, rule, now)

    def test_the_renewals_reach_a_loan_due_before_a_hard_due_date_that_has_passed(self):
        witness(_A_RENEWAL, _due_before_a_passed_date, reaches="a loan due before a passed hard due date")


class TestTheClosedDaysAheadALoanIsDueOn:
    """`closed_days_due`, what the hours form offers to move, at `NOW`."""

    CLOSURE = (date(2026, 12, 8), date(2026, 12, 9))

    def test_only_a_closed_day_a_loan_out_is_due_on_is_offered(self, db, lender):
        _hours(db, closed=self.CLOSURE)
        _out(db, lender, datetime(2026, 12, 9, 10))
        assert circulation.closed_days_due(db, lender, NOW) == [date(2026, 12, 9)]

    def test_a_day_a_yearly_closure_closes_is_offered(self, db, lender):
        _hours(db, closures=({"first": "2020-12-24", "last": "2021-01-06", "yearly": True},))
        _out(db, lender, datetime(2027, 1, 4, 10))
        assert circulation.closed_days_due(db, lender, NOW) == [date(2027, 1, 4)]

    def test_past_the_answers_ceiling_only_the_earliest_days_are_offered(self, db, lender):
        """A closure longer than `EXCEPTIONS_MAX` days with a loan due on each:
        the editor's answer holds at most that many, so more would fail its
        validation on every read and lock the admin out of the hours form."""
        first = date(2026, 12, 1)
        days = [first + timedelta(days=n) for n in range(EXCEPTIONS_MAX + 1)]
        _hours(db, closures=({"first": first.isoformat(), "last": days[-1].isoformat()},))
        for day in days:
            _out(db, lender, datetime(day.year, day.month, day.day, 10))
        assert circulation.closed_days_due(db, lender, NOW) == days[:-1]

    def test_a_closed_day_is_no_longer_offered_once_its_loans_moved(self, db, lender):
        _hours(db, closed=self.CLOSURE)
        _out(db, lender, datetime(2026, 12, 9, 10))
        circulation.move_off_closed_days(db, lender, self.CLOSURE, NOW)
        db.commit()
        assert circulation.closed_days_due(db, lender, NOW) == []

    def test_with_no_zone_nothing_is_offered(self, db, lender):
        _hours(db, closed=self.CLOSURE, zone="")
        _out(db, lender, datetime(2026, 12, 9, 10))
        assert circulation.closed_days_due(db, lender, NOW) == []


class TestFirstOpenDay:
    def test_an_open_day_is_its_own_first_open_day(self):
        assert circulation.first_open_day(date(2026, 3, 2), lambda _day: False) == date(2026, 3, 2)

    def test_a_closed_day_finds_the_next_open_one(self):
        closed = OpeningHours(week=WeeklyHours(mon=OPEN)).closed_on
        assert circulation.first_open_day(date(2026, 3, 3), closed) == date(2026, 3, 9)

    def test_the_last_day_of_the_search_is_still_found(self):
        last = date(2026, 3, 2) + timedelta(days=circulation.OPEN_DAY_SEARCH_DAYS)
        assert circulation.first_open_day(date(2026, 3, 2), lambda day: day != last) == last

    def test_a_library_closed_past_the_search_finds_none(self):
        assert circulation.first_open_day(date(2026, 3, 2), lambda _day: True) is None


#: A Monday the `_hours` library is open, 09:00 to 18:00 in Vienna (UTC+1).
MONDAY = date(2026, 12, 7)


def _at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=minute)


class TestAReadingRoomLoanIsDueAtClosing:
    """`reading_room_due`: the day's last closing in the library zone, else
    23:59 local (owner, Q196 of ticket 848). Times are naive UTC."""

    def test_it_is_due_at_the_days_closing_in_the_library_zone(self, db):
        _hours(db)
        assert circulation.reading_room_due(db, _at(MONDAY, 10)) == _at(MONDAY, 17)

    def test_it_is_due_at_the_last_of_two_closings(self, db):
        _hours(db)
        split = [{"opens": "09:00", "closes": "12:00"}, {"opens": "14:00", "closes": "19:30"}]
        settings_store.set_json(db, SettingKey.OPENING_HOURS, {"week": {"mon": split}, "exceptions": []})
        db.commit()
        assert circulation.reading_room_due(db, _at(MONDAY, 10)) == _at(MONDAY, 18, 30)

    def test_on_a_closed_day_it_is_due_at_the_last_minute_local(self, db):
        _hours(db, closed=(MONDAY,))
        assert circulation.reading_room_due(db, _at(MONDAY, 10)) == _at(MONDAY, 22, 59)

    def test_after_the_days_closing_it_is_due_at_the_last_minute_local(self, db):
        _hours(db)
        assert circulation.reading_room_due(db, _at(MONDAY, 17, 30)) == _at(MONDAY, 22, 59)

    def test_with_no_hours_stored_it_is_due_at_the_last_minute_local(self, db):
        _library(db)
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna")
        db.commit()
        assert circulation.reading_room_due(db, _at(MONDAY, 10)) == _at(MONDAY, 22, 59)

    def test_with_no_zone_it_is_due_at_the_last_minute_utc(self, db):
        _hours(db, zone="")
        assert circulation.reading_room_due(db, _at(MONDAY, 10)) == _at(MONDAY, 23, 59)

    def test_a_household_reads_no_hours(self, db):
        _hours(db)
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        db.commit()
        assert circulation.reading_room_due(db, _at(MONDAY, 10)) == _at(MONDAY, 22, 59)

    def test_the_day_is_the_library_zones(self, db):
        """23:30 UTC on Sunday is Monday in Vienna, after Sunday's 23:59 there."""
        _hours(db)
        sunday_night = _at(SUNDAY, 23, 30)
        assert circulation.reading_room_due(db, sunday_night) == _at(MONDAY, 17)

    def test_in_the_days_last_minute_it_is_due_as_it_is_issued(self, db):
        """23:59:30 in Vienna is past 23:59 there: due then, never before the lend."""
        _hours(db)
        last_minute = _at(MONDAY, 22, 59) + timedelta(seconds=30)
        assert circulation.reading_room_due(db, last_minute) == last_minute

    def test_the_hours_are_read_only_as_the_calendar_reads_them(self, db, monkeypatch):
        """`_calendar` is the one home of when the hours are read."""
        _hours(db)
        monkeypatch.setattr(circulation, "_calendar", lambda _db: None)
        assert circulation.reading_room_due(db, _at(MONDAY, 10)) == _at(MONDAY, 22, 59)


class TestAReadingRoomLoanStaysOnItsDay:
    CLOSURE = (date(2026, 12, 8),)

    def test_moving_loans_off_a_closure_leaves_a_reading_room_loan(self, db, lender):
        _hours(db, closed=self.CLOSURE)
        loan = _out(db, lender, datetime(2026, 12, 8, 22, 59))
        loan.in_building = True
        db.commit()
        assert circulation.move_off_closed_days(db, lender, self.CLOSURE, NOW) == 0
        assert db.get(Loan, loan.id).due_at == datetime(2026, 12, 8, 22, 59)

    def test_a_closure_is_not_offered_for_a_reading_room_loan_alone(self, db, lender):
        _hours(db, closed=self.CLOSURE)
        loan = _out(db, lender, datetime(2026, 12, 8, 22, 59))
        loan.in_building = True
        db.commit()
        assert circulation.closed_days_due(db, lender, NOW) == []


class TestHowLongACopyWaitsOnTheCounter:
    """`ready_until`: the rule's days in the library's zone, moved off closed days, to closing time (Q103)."""

    def test_a_last_day_on_a_closed_sunday_moves_to_monday_at_closing_time(self, db):
        """Made ready on Sunday 29 November at 11:00 in Vienna; the seventh day is Sunday 6 December."""
        _hours(db)
        assert circulation.ready_until(db, datetime(2026, 11, 29, 10), 7) == datetime(2026, 12, 7, 17)

    def test_a_last_day_on_an_open_day_runs_to_its_closing_time(self, db):
        _hours(db)
        assert circulation.ready_until(db, datetime(2026, 11, 28, 10), 7) == datetime(2026, 12, 5, 17)

    def test_a_last_day_inside_a_closure_moves_past_it(self, db):
        _hours(db, closed=(date(2026, 12, 8), date(2026, 12, 9)))
        assert circulation.ready_until(db, datetime(2026, 12, 1, 10), 7) == datetime(2026, 12, 10, 17)

    def test_a_library_with_no_hours_runs_to_the_end_of_the_plain_day(self, db):
        _library(db)
        db.commit()
        assert circulation.ready_until(db, datetime(2026, 11, 29, 10), 7) == datetime(2026, 12, 7)


class TestHowManyDaysACopyWaits:
    """`hold_days`: the borrower's terms name the days, else the default rule's (Q103)."""

    @staticmethod
    def _pickup_for(db, **borrower):
        from enums import PickupSource
        from models import Pickup

        book = Book(title="Held", location="A")
        db.add(book)
        db.commit()
        return Pickup(book_id=book.id, source=PickupSource.DESK, book=book, **borrower)

    def test_a_patron_waits_as_long_as_their_categorys_rule_says(self, db):
        _library(db)
        staff = _category(db)
        circulation.set_rule(db, circulation.Rule(28, 2, None, None, pickup_hold_days=3), staff.id)
        patron = Patron(surname="Pat", card_number="C1", category_id=staff.id)
        db.add(patron)
        db.commit()
        assert circulation.hold_days(db, self._pickup_for(db, loaned_to_patron_id=patron.id)) == 3

    def test_a_typed_name_waits_as_long_as_the_default_rule_says(self, db):
        _library(db)
        circulation.set_rule(db, circulation.Rule(28, 2, None, None, pickup_hold_days=10))
        db.commit()
        assert circulation.hold_days(db, self._pickup_for(db, loaned_to_name="Kim")) == 10


def _requested(db, book: Book, patron: Patron, source):
    from enums import PickupState
    from models import Pickup

    pickup = Pickup(book_id=book.id, loaned_to_patron_id=patron.id, source=source, state=PickupState.FETCHING)
    db.add(pickup)
    db.commit()
    return pickup


class TestNotFound:
    """`not_found`: the next copy in takes the pickup; an approval's is never passed on (Q102)."""

    @pytest.fixture
    def patron(self, db) -> Patron:
        patron = Patron(card_number="N1", surname="Lee")
        db.add(patron)
        db.commit()
        return patron

    @staticmethod
    def _title(db, copies: int) -> list[Book]:
        first = Book(title="Sought", location="A")
        db.add(first)
        db.commit()
        books = [first]
        for index in range(1, copies):
            twin = Book(instance_id=first.instance_id, location=chr(ord("A") + index))
            db.add(twin)
            books.append(twin)
        db.commit()
        return books

    @staticmethod
    def _filled(db, pickup, patron: Patron):
        from enums import HoldSource, HoldState
        from models import Hold

        hold = Hold(
            instance_id=pickup.book.instance_id,
            patron_id=patron.id,
            source=HoldSource.DESK,
            placed_at=_now() - timedelta(days=4),
            state=HoldState.FILLED,
            closed_at=_now(),
            pickup_id=pickup.id,
        )
        db.add(hold)
        db.commit()
        return hold

    def test_the_pickup_passes_to_the_next_copy_in(self, db, lender, patron):
        from enums import PickupSource, PickupState

        missing, other = self._title(db, 2)
        pickup = _requested(db, missing, patron, PickupSource.PATRON)
        passed = circulation.not_found(db, pickup, _now(), lender.id)
        db.commit()
        assert passed is not None
        assert (pickup.state, passed.book_id, passed.loaned_to_patron_id) == (
            PickupState.NOT_FOUND,
            other.id,
            patron.id,
        )

    def test_with_no_other_copy_in_a_hold_it_filled_waits_again(self, db, lender, patron):
        from enums import HoldState, PickupSource

        (missing,) = self._title(db, 1)
        pickup = _requested(db, missing, patron, PickupSource.HOLD)
        hold = self._filled(db, pickup, patron)
        assert circulation.not_found(db, pickup, _now(), lender.id) is None
        db.commit()
        db.refresh(hold)
        assert (hold.state, hold.pickup_id) == (HoldState.WAITING, None)

    def test_an_approvals_pickup_is_never_passed_on(self, db, lender, patron):
        from enums import PickupSource
        from models import Pickup

        missing, _ = self._title(db, 2)
        pickup = _requested(db, missing, patron, PickupSource.APPROVAL)
        assert circulation.not_found(db, pickup, _now(), lender.id) is None
        db.commit()
        assert db.query(Pickup).count() == 1

    def test_a_copy_already_put_aside_is_passed_over(self, db, lender, patron):
        from enums import PickupSource, PickupState
        from models import Pickup

        missing, taken, free = self._title(db, 3)
        db.add(
            Pickup(
                book_id=taken.id, loaned_to_name="Kim", source=PickupSource.DESK, state=PickupState.REQUESTED
            )
        )
        db.commit()
        pickup = _requested(db, missing, patron, PickupSource.PATRON)
        passed = circulation.not_found(db, pickup, _now(), lender.id)
        assert passed is not None
        assert passed.book_id == free.id


class TestARefusedTypedCardRequest:
    """A card typed at a Lectern that filed nothing, kept for its holder (Q291)."""

    def test_every_refusal_a_filing_meets_is_one_a_refusal_row_may_keep(self):
        """A code the filing gains and the row lacks would raise in the background task, keeping nothing."""
        codes = {code for literal in get_args(circulation.FilingRefusal) for code in get_args(literal)}

        assert codes == set(RefusedRequestReason)

    @pytest.fixture
    def patron(self, db) -> Patron:
        patron = Patron(card_number="N1", surname="Lee")
        db.add(patron)
        db.commit()
        return patron

    def test_it_keeps_the_title_as_it_read_and_why(self, db, patron):
        circulation.refuse_typed_request(db, patron.id, "Dune", "already_requested", NOW)
        db.commit()

        (row,) = circulation.refused_requests(db, patron.id)
        assert (row.title, row.reason, row.refused_at) == ("Dune", "already_requested", NOW)

    def test_the_holders_list_is_newest_first(self, db, patron):
        for days, title in ((3, "Old"), (1, "New"), (2, "Middle")):
            at = NOW - timedelta(days=days)
            circulation.refuse_typed_request(db, patron.id, title, "request_limit", at)
        db.commit()

        assert [row.title for row in circulation.refused_requests(db, patron.id)] == ["New", "Middle", "Old"]

    def test_another_patrons_refusals_are_not_listed(self, db, patron):
        other = Patron(card_number="N2", surname="Roe")
        db.add(other)
        db.flush()
        circulation.refuse_typed_request(db, other.id, "Dune", "request_limit", NOW)
        db.commit()

        assert circulation.refused_requests(db, patron.id) == []

    def test_a_prune_deletes_the_refusals_the_loan_retention_no_longer_keeps(self, db, patron):
        circulation.refuse_typed_request(db, patron.id, "Gone", "request_limit", NOW - timedelta(days=31))
        circulation.refuse_typed_request(db, patron.id, "Kept", "request_limit", NOW - timedelta(days=29))
        circulation.set_retention(db, 30, 0, NOW)
        circulation.prune(db, NOW)
        db.commit()

        assert [row.title for row in circulation.refused_requests(db, patron.id)] == ["Kept"]

    def test_a_prune_deletes_the_notices_logged_before_the_loan_retention(self, db, patron):
        """A notice tells of a loan, so the loans' period governs the message log (ticket 891)."""
        for days in (31, 29):
            sent = NOW - timedelta(days=days)
            db.add(PatronMessage(patron_id=patron.id, kind=OverdueSender.DUE_SOON, sent_at=sent))
        circulation.set_retention(db, 30, 0, NOW)
        circulation.prune(db, NOW)
        db.commit()

        assert [row.sent_at for row in db.query(PatronMessage)] == [NOW - timedelta(days=29)]


class TestTheRestrictionInForce:
    """`circulation.restriction`: the stored block reaching furthest, else the
    overdue count at the category's `overdue_block_at` (ticket 851, Q390)."""

    @staticmethod
    def _patron(db) -> int:
        patron = Patron(card_number="B1", surname="Lee")
        db.add(patron)
        db.commit()
        return patron.id

    @staticmethod
    def _block(db, patron_id: int, ends_on: date | None, message: str) -> None:
        db.add(
            PatronBlock(
                patron_id=patron_id,
                kind=PatronBlockKind.MANUAL,
                reason="Why",
                message=message,
                ends_on=ends_on,
                placed_at=NOW,
            )
        )
        db.commit()

    @staticmethod
    def _named(db, patron_id: int) -> circulation.Restriction:
        """The restriction in force at `NOW`, which the arm expects there to be."""
        restriction = circulation.restriction(db, patron_id, NOW)
        assert restriction is not None
        return restriction

    def test_a_patron_with_no_block_is_free(self, db):
        _library(db)
        assert circulation.restriction(db, self._patron(db), NOW) is None

    def test_the_block_reaching_furthest_is_the_one_named(self, db):
        patron = self._patron(db)
        self._block(db, patron, NOW.date() + timedelta(days=40), "later")
        self._block(db, patron, NOW.date() + timedelta(days=5), "sooner")

        assert self._named(db, patron).message == "later"

    def test_a_block_until_lifted_outreaches_any_last_day(self, db):
        patron = self._patron(db)
        self._block(db, patron, None, "until lifted")
        self._block(db, patron, NOW.date() + timedelta(days=400), "dated")

        assert self._named(db, patron).message == "until lifted"

    def test_a_block_holds_through_its_last_day_and_not_after(self, db):
        patron = self._patron(db)
        self._block(db, patron, NOW.date(), "today")

        held = [circulation.restriction(db, patron, NOW + timedelta(days=d)) is not None for d in (0, 1)]

        assert held == [True, False]

    def test_a_lifted_block_holds_no_more_whatever_its_last_day(self, db):
        """Q407: a lift ends the block at once and leaves the row on the record."""
        patron = self._patron(db)
        self._block(db, patron, None, "until lifted")
        db.query(PatronBlock).one().lifted_at = NOW - timedelta(minutes=1)
        db.commit()

        assert circulation.restriction(db, patron, NOW) is None

    def test_the_last_day_is_the_librarys_date(self, db):
        """Half past ten at night in UTC is already the next day in Vienna."""
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna")
        patron = self._patron(db)
        late_evening = datetime(2026, 11, 22, 23, 30)
        self._block(db, patron, late_evening.date(), "today in UTC")

        assert circulation.restriction(db, patron, late_evening) is None

    def test_a_stored_block_is_named_before_the_overdue_count(self, db, lender):
        _library(db)
        circulation.set_rule(db, replace(circulation.DEFAULT_RULE, overdue_block_at=1))
        patron = self._patron(db)
        self._late(db, lender, patron)
        self._block(db, patron, None, "stored")

        assert self._named(db, patron).kind == PatronBlockKind.MANUAL

    def test_the_overdue_count_is_named_with_no_stored_block(self, db, lender):
        _library(db)
        circulation.set_rule(db, replace(circulation.DEFAULT_RULE, overdue_block_at=1))
        patron = self._patron(db)
        self._late(db, lender, patron)

        assert circulation.restriction(db, patron, NOW) == circulation.Restriction(
            kind=circulation.OVERDUE_BLOCK, ends_on=None, message=None
        )

    @staticmethod
    def _late(db, lender: User, patron_id: int) -> None:
        book = Book(title="Late")
        db.add(book)
        db.flush()
        db.add(
            Loan(
                book_id=book.id,
                loaned_to_patron_id=patron_id,
                loaned_by_user_id=lender.id,
                loaned_at=NOW - timedelta(days=30),
                due_at=NOW - timedelta(days=2),
            )
        )
        db.commit()


class TestALateReturnSuspends:
    """`circulation.suspend`: days without borrowing for a late return, under a
    category that suspends rather than charges (ticket 858, Q394)."""

    @staticmethod
    def _suspending(db, rate: int = 2, cap: int = 10) -> None:
        _library(db)
        circulation.set_rule(
            db, replace(circulation.DEFAULT_RULE, suspension_days_per_late_day=rate, suspension_max_days=cap)
        )
        db.commit()

    @staticmethod
    def _out(db, lender: User, days_late: int, card: str = "S1") -> Loan:
        patron = Patron(card_number=card, surname="Lee")
        book = Book(title="The Late One")
        db.add_all([patron, book])
        db.flush()
        loan = Loan(
            book_id=book.id,
            loaned_to_patron_id=patron.id,
            loaned_by_user_id=lender.id,
            loaned_at=NOW - timedelta(days=40),
            due_at=NOW - timedelta(days=days_late),
        )
        db.add(loan)
        db.commit()
        return loan

    def test_each_day_late_earns_the_rate_from_the_return_day(self, db, lender):
        self._suspending(db, rate=2, cap=10)
        loan = self._out(db, lender, days_late=3)

        block = circulation.suspend(db, loan, NOW)

        assert block is not None
        assert (block.kind, block.ends_on) == (PatronBlockKind.SUSPENSION, NOW.date() + timedelta(days=5))

    def test_a_long_lateness_is_suspended_for_the_cap(self, db, lender):
        self._suspending(db, rate=2, cap=10)
        block = circulation.suspend(db, self._out(db, lender, days_late=30), NOW)

        assert block is not None
        assert block.ends_on == NOW.date() + timedelta(days=9)

    def test_the_suspension_holds_the_patron_until_its_last_day(self, db, lender):
        self._suspending(db, rate=1, cap=10)
        loan = self._out(db, lender, days_late=2)
        circulation.suspend(db, loan, NOW)
        db.commit()

        patron = loan.loaned_to_patron_id
        assert patron is not None
        held = [circulation.restriction(db, patron, NOW + timedelta(days=d)) for d in (1, 2)]

        assert [restriction is not None for restriction in held] == [True, False]

    def test_the_staff_reason_names_the_days_late_and_the_due_date_and_never_the_copy(self, db, lender):
        self._suspending(db)
        loan = self._out(db, lender, days_late=1)
        block = circulation.suspend(db, loan, NOW)

        assert block is not None
        assert block.reason == f"Days late: 1. Due: {(NOW - timedelta(days=1)).date().isoformat()}."

    def test_late_days_are_dates_where_the_library_is(self, db, lender):
        """Due 23:30 and back 00:30 two days on in Vienna, which UTC reads as one day late."""
        _hours(db)
        circulation.set_rule(
            db, replace(circulation.DEFAULT_RULE, suspension_days_per_late_day=1, suspension_max_days=30)
        )
        loan = self._out(db, lender, days_late=1)
        loan.due_at = datetime(2026, 12, 1, 22, 30)
        back = datetime(2026, 12, 2, 23, 30)

        block = circulation.suspend(db, loan, back)

        assert block is not None
        assert (block.reason[:13], block.ends_on) == ("Days late: 2.", date(2026, 12, 4))

    def test_a_dated_return_counts_its_late_days_to_the_day_the_book_came_back(self, db, lender):
        self._suspending(db, rate=1, cap=30)
        loan = self._out(db, lender, days_late=10)

        block = circulation.suspend(db, loan, NOW, until=NOW - timedelta(days=7))

        assert block is not None
        assert block.ends_on == NOW.date() + timedelta(days=2)

    def test_a_declare_lost_suspends_to_the_cap_however_late(self, db, lender):
        """Owner, Q412: otherwise a loan kept past the automatic declare escapes the suspension."""
        self._suspending(db, rate=1, cap=10)

        block = circulation.suspend(db, self._out(db, lender, days_late=1), NOW, lost=True)

        assert block is not None
        assert (block.reason, block.ends_on) == ("Declared lost.", NOW.date() + timedelta(days=9))

    def test_the_declare_itself_suspends(self, db, lender):
        self._suspending(db, rate=1, cap=10)
        loan = self._out(db, lender, days_late=1)

        circulation.declare_lost(db, loan, NOW, lender.id)

        assert [block.reason for block in db.query(PatronBlock)] == ["Declared lost."]

    def test_a_category_that_suspends_is_read_beside_a_default_that_does_not(self, db, lender):
        _library(db)
        staff = PatronCategory(name="Staff", created_at=NOW)
        db.add(staff)
        db.flush()
        circulation.set_rule(
            db,
            replace(circulation.DEFAULT_RULE, suspension_days_per_late_day=1, suspension_max_days=30),
            staff.id,
        )
        db.commit()
        loans = [self._out(db, lender, days_late=2, card=card) for card in ("S1", "S2")]
        db.get(Patron, loans[0].loaned_to_patron_id).category_id = staff.id
        db.commit()

        blocks = [circulation.suspend(db, loan, NOW) for loan in loans]

        assert [block is not None for block in blocks] == [True, False]

    def test_a_return_on_the_due_date_suspends_nobody(self, db, lender):
        self._suspending(db)
        loan = self._out(db, lender, days_late=0)
        loan.due_at = NOW - timedelta(hours=1)

        assert circulation.suspend(db, loan, NOW) is None

    def test_a_claimed_return_counts_its_late_days_to_the_claim(self, db, lender):
        self._suspending(db, rate=1, cap=30)
        loan = self._out(db, lender, days_late=10)
        loan.claimed_returned_at = NOW - timedelta(days=8)
        loan.claimed_by_user_id = lender.id

        block = circulation.suspend(db, loan, NOW)

        assert block is not None
        assert block.ends_on == NOW.date() + timedelta(days=1)

    def test_terms_that_charge_suspend_nobody(self, db, lender):
        _library(db)
        assert circulation.suspend(db, self._out(db, lender, days_late=5), NOW) is None

    def test_a_loan_stamped_with_a_fee_rule_pays_and_is_not_suspended(self, db, lender):
        """Never both (Q394): a loan issued while the category charged keeps its rule to the return."""
        self._suspending(db)
        loan = self._out(db, lender, days_late=5)
        rule = FeeRule(category_id=None, collection_id=None, created_at=NOW)
        db.add(rule)
        db.flush()
        loan.fee_rule_id = rule.id

        assert circulation.suspend(db, loan, NOW) is None

    def test_a_reading_room_loan_is_not_suspended(self, db, lender):
        self._suspending(db)
        loan = self._out(db, lender, days_late=1)
        loan.in_building = True

        assert circulation.suspend(db, loan, NOW) is None

    def test_a_household_suspends_nobody(self, db, lender):
        self._suspending(db)
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")

        assert circulation.suspend(db, self._out(db, lender, days_late=5), NOW) is None

    def test_a_typed_name_is_not_suspended(self, db, lender):
        self._suspending(db)
        loan = self._out(db, lender, days_late=5)
        loan.loaned_to_patron_id = None
        loan.loaned_to_name = "A friend"

        assert circulation.suspend(db, loan, NOW) is None

    def test_a_loan_with_no_due_date_is_not_suspended(self, db, lender):
        self._suspending(db)
        loan = self._out(db, lender, days_late=5)
        loan.due_at = None

        assert circulation.suspend(db, loan, NOW) is None


class TestALoanRenewsByItself:
    """`circulation.renew_by_itself` and the terms it runs under (ticket 854, Q393):
    the hand renewal's chain, and the card, a block or the fee block refusing it too."""

    @pytest.fixture
    def on(self, db) -> circulation.Rule:
        """The default terms switched to renew by themselves, in library mode; the terms."""
        _library(db)
        terms = replace(circulation.DEFAULT_RULE, auto_renews=True)
        circulation.set_rule(db, terms)
        db.commit()
        return terms

    @staticmethod
    def _out(db, lender: User, *, renewals: int = 0) -> Loan:
        """A loan to a new patron falling due half a day after `NOW`."""
        patron = Patron(card_number="A1", surname="Lee")
        book = Book(title="Renewed", location="A")
        db.add_all([patron, book])
        db.flush()
        loan = Loan(
            book_id=book.id,
            loaned_to_patron_id=patron.id,
            loaned_by_user_id=lender.id,
            loaned_at=NOW - timedelta(days=27),
            due_at=NOW + timedelta(hours=12),
            renewals=renewals,
        )
        db.add(loan)
        db.commit()
        return loan

    def test_a_loan_renews_a_period_on_from_its_due_date(self, db, lender, on):
        loan = self._out(db, lender)
        due = loan.due_at
        assert due is not None

        code = circulation.renew_by_itself(db, loan, on, NOW)

        assert (code, loan.due_at, loan.renewals) == (None, due + timedelta(days=28), 1)

    def test_the_loan_is_stamped_as_tried_at_the_due_date_it_had(self, db, lender, on):
        """So the run tries it again at its new due date rather than renewing once only."""
        loan = self._out(db, lender)
        due = loan.due_at

        circulation.renew_by_itself(db, loan, on, NOW)

        assert loan.auto_renewal_tried_for == due

    def test_a_loan_someone_waits_for_is_refused_as_wanted(self, db, lender, on):
        from enums import HoldSource
        from models import Hold

        loan = self._out(db, lender)
        waiting = Patron(card_number="W1", surname="Kim")
        db.add(waiting)
        db.flush()
        db.add(
            Hold(
                instance_id=loan.book.instance_id, patron_id=waiting.id, source=HoldSource.DESK, placed_at=NOW
            )
        )
        db.commit()
        due = loan.due_at

        assert (circulation.renew_by_itself(db, loan, on, NOW), loan.due_at) == ("wanted", due)

    def test_a_loan_out_of_renewals_is_refused_as_exhausted(self, db, lender, on):
        loan = self._out(db, lender, renewals=2)

        assert circulation.renew_by_itself(db, loan, on, NOW) == "renewals_exhausted"

    def test_a_loan_already_due_at_its_hard_due_date_is_left_as_it_was(self, db, lender, on):
        """The first run renews it onto the hard due date; the next, an hour on, adds nothing."""
        loan = self._out(db, lender)
        assert loan.due_at is not None
        held = replace(on, hard_due_on=loan.due_at.date())
        assert circulation.renew_by_itself(db, loan, held, NOW) is None
        due = loan.due_at

        code = circulation.renew_by_itself(db, loan, held, NOW + timedelta(hours=1))

        assert (code, loan.due_at, loan.renewals) == (circulation.AT_HARD_DUE_DATE, due, 1)

    def test_a_blocked_patron_is_refused_though_a_hand_renewal_would_not_be(self, db, lender, on):
        loan = self._out(db, lender)
        db.add(
            PatronBlock(
                patron_id=loan.loaned_to_patron_id,
                kind=PatronBlockKind.MANUAL,
                reason="Why",
                placed_at=NOW,
            )
        )
        db.commit()
        due = loan.due_at

        code = circulation.renew_by_itself(db, loan, on, NOW)

        assert (code, loan.due_at) == (circulation.AUTO_BLOCKED, due)

    def test_a_patron_at_the_fee_limit_is_refused_as_fee_blocked(self, db, lender, on):
        for key, value in [
            (SettingKey.FEES_ENABLED, "true"),
            (SettingKey.FEE_CURRENCY, "EUR"),
            (SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna"),
            (SettingKey.FEE_BLOCK_AT_MINOR, "500"),
        ]:
            settings_store.set_value(db, key, value)
        loan = self._out(db, lender)
        fees.charge_by_hand(db, db.get(Patron, loan.loaned_to_patron_id), 500, "Lost card", lender, NOW)
        db.commit()
        due = loan.due_at

        code = circulation.renew_by_itself(db, loan, on, NOW)

        assert (code, loan.due_at) == (circulation.AUTO_FEE_BLOCKED, due)

    def test_a_refusal_is_left_unstamped_for_the_run_to_stamp_once_it_is_mailed(self, db, lender, on):
        """Owner, Q414: a digest lost to a mail outage reports the refusal again next hour."""
        loan = self._out(db, lender, renewals=2)

        circulation.renew_by_itself(db, loan, on, NOW)

        assert loan.auto_renewal_tried_for is None

    def test_a_renewal_onto_the_hard_due_date_is_stamped_at_its_new_due_date(self, db, lender, on):
        """Lead ruling: one digest says renewed, and no refusal follows an hour later."""
        loan = self._out(db, lender)
        assert loan.due_at is not None

        circulation.renew_by_itself(db, loan, replace(on, hard_due_on=loan.due_at.date()), NOW)

        assert (loan.renewals, loan.auto_renewal_tried_for) == (1, loan.due_at)

    def test_a_card_past_its_last_day_is_refused_as_expired(self, db, lender, on):
        loan = self._out(db, lender)
        db.get(Patron, loan.loaned_to_patron_id).expires_on = (NOW - timedelta(days=2)).date()
        db.commit()
        due = loan.due_at

        code = circulation.renew_by_itself(db, loan, on, NOW)

        assert (code, loan.due_at) == (circulation.AUTO_EXPIRED, due)

    def test_a_patron_the_lifecycle_locked_is_refused_as_locked(self, db, lender, on):
        loan = self._out(db, lender)
        db.get(Patron, loan.loaned_to_patron_id).locked_at = NOW - timedelta(days=1)
        db.commit()
        due = loan.due_at

        code = circulation.renew_by_itself(db, loan, on, NOW)

        assert (code, loan.due_at) == (circulation.AUTO_LOCKED, due)

    def test_outside_library_mode_terms_switched_on_renew_nothing(self, db, lender):
        """Lead ruling: a household has no categories, so a default row left on renews nothing."""
        circulation.set_rule(db, replace(circulation.DEFAULT_RULE, auto_renews=True))
        db.commit()

        terms = circulation.auto_renewal_terms(db, self._out(db, lender))

        assert (terms, circulation.auto_renews_anywhere(db)) == (None, False)

    def test_terms_left_off_give_no_terms_to_renew_under(self, db, lender):
        _library(db)
        circulation.set_rule(db, circulation.DEFAULT_RULE)
        db.commit()

        assert circulation.auto_renewal_terms(db, self._out(db, lender)) is None

    def test_terms_switched_on_are_the_terms_it_renews_under(self, db, lender, on):
        assert circulation.auto_renewal_terms(db, self._out(db, lender)) == on

    def test_the_switch_reads_off_until_a_category_turns_it_on(self, db):
        _library(db)
        staff = _category(db)
        circulation.set_rule(db, circulation.DEFAULT_RULE)
        db.commit()
        before = circulation.auto_renews_anywhere(db)
        circulation.set_rule(db, replace(circulation.DEFAULT_RULE, auto_renews=True), staff.id)
        db.commit()

        assert (before, circulation.auto_renews_anywhere(db)) == (False, True)


#: Monday 7 December 2026, 11:00 in Vienna: the morning a book drop is emptied.
_EMPTIED = datetime(2026, 12, 7, 10)


class TestTheBookDropDay:
    """`book_drop` and `returned_moment` (ticket 852, owner Q391)."""

    def test_after_a_closed_sunday_it_is_saturday(self, db):
        _hours(db)
        assert circulation.book_drop(db, _EMPTIED).day == date(2026, 12, 5)

    def test_a_closed_day_before_the_sunday_is_passed_over_too(self, db):
        _hours(db, closed=(date(2026, 12, 5),))
        assert circulation.book_drop(db, _EMPTIED).day == date(2026, 12, 4)

    def test_a_closure_longer_than_the_window_starts_on_its_first_day(self, db):
        _hours(db, closures=({"first": "2026-11-23", "last": "2026-12-06"},))
        window = circulation.book_drop(db, _EMPTIED)
        assert (window.day, window.earliest, window.today) == (
            date(2026, 11, 30),
            date(2026, 11, 30),
            date(2026, 12, 7),
        )

    def test_with_no_hours_stored_it_is_yesterday(self, db):
        _library(db)
        db.commit()
        assert circulation.book_drop(db, _EMPTIED).day == SUNDAY

    def test_today_is_now(self, db):
        _hours(db)
        assert circulation.returned_moment(db, date(2026, 12, 7), _EMPTIED) == _EMPTIED

    def test_an_earlier_day_is_its_first_moment_where_the_library_is(self, db):
        _hours(db)
        assert circulation.returned_moment(db, date(2026, 11, 30), _EMPTIED) == datetime(2026, 11, 29, 23)

    def test_eight_days_back_and_tomorrow_are_outside_the_window(self, db):
        _hours(db)
        assert circulation.returned_moment(db, date(2026, 11, 29), _EMPTIED) is None
        assert circulation.returned_moment(db, date(2026, 12, 8), _EMPTIED) is None
