"""Borrowing a file, giving it back, its end, and two borrowers at once.

The routes, the roles and library mode are `tests/routers/test_digital_loans.py`.
"""

import contextlib
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

import digital_loans
import mail_text
import mailer
import settings_store
from database import engine
from digital_loans import Refusal, Refused
from enums import CollectionAccess, DigitalLoanStatus, Locale, OwnershipStatus, RightsBasis, SettingKey
from models import Book, Collection, DigitalCopy, DigitalLoan, TallyMonth, User
from tests.helpers import licensed, rendered_records

NOW = datetime(2026, 11, 29, 12, 0)


@pytest.fixture
def lend(db, admin, make_book):
    """A public ebook carrying a file on `basis`; its id."""

    def _lend(basis: RightsBasis | None = RightsBasis.LICENSED, copies: int | None = 1) -> int:
        book = make_book(admin["headers"], title="Faust", format="ebook")
        rights: dict[str, object] = {}
        if basis is not None:
            rights = {"rights_basis": basis, "attested_at": NOW}
            rights |= {"copies_held": copies} if basis is RightsBasis.LICENSED else {}
        db.add(DigitalCopy(book_id=book["id"], store_path="a.epub", **rights))
        db.commit()
        return book["id"]

    return _lend


def borrow(db, book_id: int, user: dict, now: datetime = NOW) -> DigitalLoan:
    book, member = db.get(Book, book_id), db.get(User, user["user"]["id"])
    loan = digital_loans.borrow(db, book, member, now)
    db.commit()
    return loan


def refusal(db, book_id: int, user: dict, now: datetime = NOW) -> Refusal:
    with pytest.raises(Refused) as refused:
        borrow(db, book_id, user, now)
    return refused.value.reason


class TestTheRightsBasisSetsHowManyBorrow:
    def test_a_licensed_file_with_one_copy_lends_it_once(self, db, lend, member, other_user):
        book_id = lend()
        borrow(db, book_id, member)

        assert refusal(db, book_id, other_user) is Refusal.ALL_COPIES_OUT
        assert db.query(DigitalLoan).count() == 1

    def test_an_open_file_lends_to_everyone_at_once(self, db, lend, admin, member, other_user):
        book_id = lend(RightsBasis.PUBLIC_DOMAIN)
        for user in (admin, member, other_user):
            borrow(db, book_id, user)

        assert db.query(DigitalLoan).count() == 3

    def test_a_file_with_no_basis_is_not_lent(self, db, lend, member):
        assert refusal(db, lend(None), member) is Refusal.NOT_LENDABLE

    def test_a_book_with_no_file_is_not_lent(self, db, admin, member, make_book):
        book = make_book(admin["headers"], format="ebook")
        assert refusal(db, book["id"], member) is Refusal.NOT_LENDABLE

    def test_a_withdrawn_copy_is_not_lent(self, db, lend, member):
        book_id = lend(RightsBasis.PUBLIC_DOMAIN)
        db.get(Book, book_id).ownership = OwnershipStatus.WITHDRAWN
        db.commit()
        assert refusal(db, book_id, member) is Refusal.WITHDRAWN

    def test_a_lost_copy_is_not_lent(self, db, lend, member):
        book_id = lend(RightsBasis.PUBLIC_DOMAIN)
        db.get(Book, book_id).ownership = OwnershipStatus.LOST
        db.commit()
        assert refusal(db, book_id, member) is Refusal.LOST

    def test_a_licensed_ebook_is_not_lent_even_carrying_a_file(self, db, lend, member):
        """Ticket 896: a vendor's record is read at the vendor's link, whatever file it carries."""
        book_id = lend(RightsBasis.PUBLIC_DOMAIN)
        licensed(db, book_id)
        assert refusal(db, book_id, member) is Refusal.LICENSED

    def test_a_reading_room_copy_is_not_lent(self, db, lend, member):
        book_id = lend(RightsBasis.PUBLIC_DOMAIN)
        shelf = Collection(name="Study", name_folded="study", access=CollectionAccess.READING_ROOM)
        db.add(shelf)
        db.flush()
        db.get(Book, book_id).collection_id = shelf.id
        db.commit()
        assert refusal(db, book_id, member) is Refusal.READING_ROOM

    def test_a_member_holds_one_loan_of_a_file_at_once(self, db, lend, member):
        book_id = lend(RightsBasis.PUBLIC_DOMAIN)
        borrow(db, book_id, member)
        assert refusal(db, book_id, member) is Refusal.ALREADY_BORROWED


class TestALoanEnds:
    def test_a_loan_runs_the_configured_period(self, db, lend, member):
        digital_loans.set_period_days(db, 3)
        loan = borrow(db, lend(), member)
        assert loan.ends_at - loan.started_at == timedelta(days=3)

    def test_an_expired_loan_frees_its_copy_with_nothing_run(self, db, lend, member, other_user):
        book_id = lend()
        loan = borrow(db, book_id, member)
        after = loan.ends_at

        assert digital_loans.status(loan, after) is DigitalLoanStatus.EXPIRED
        assert borrow(db, book_id, other_user, after).borrower_user_id == other_user["user"]["id"]

    def test_an_early_return_frees_its_copy(self, db, lend, member, other_user):
        book_id = lend()
        loan = borrow(db, book_id, member)
        digital_loans.give_back(db, loan, NOW + timedelta(hours=1))
        db.commit()

        assert digital_loans.status(loan, NOW + timedelta(hours=2)) is DigitalLoanStatus.RETURNED
        assert borrow(db, book_id, other_user, NOW + timedelta(hours=2)).id != loan.id

    def test_an_ended_loan_is_not_given_back_again(self, db, lend, member):
        loan = borrow(db, lend(), member)
        with pytest.raises(digital_loans.AlreadyEnded):
            digital_loans.give_back(db, loan, loan.ends_at)

    @pytest.mark.parametrize(
        ("left", "expected"),
        [(timedelta(hours=23), True), (timedelta(hours=25), False), (timedelta(0), False)],
    )
    def test_a_loan_ends_soon_within_its_last_day(self, db, lend, member, left, expected):
        loan = borrow(db, lend(), member)
        assert digital_loans.ends_soon(loan, loan.ends_at - left) is expected


def tallied(db) -> dict[tuple[str, str], int]:
    """Every month count of a file written, by measure and detail, summed over the other dimensions."""
    counted: dict[tuple[str, str], int] = {}
    for row in db.query(TallyMonth).filter(TallyMonth.measure.startswith("file_")):
        counted[(row.measure, row.detail)] = counted.get((row.measure, row.detail), 0) + row.value
    return counted


class TestEachFileLoanEventIsCounted:
    """Design 4.10: what the Digital tab reads is counted where it happens."""

    def test_a_loan_counts_once_under_its_rights_basis(self, db, lend, member):
        borrow(db, lend(RightsBasis.PUBLIC_DOMAIN), member)
        assert tallied(db) == {("file_lent", "public_domain"): 1}

    def test_a_borrow_refused_with_every_place_taken_counts_a_turnaway_that_outlives_the_refusal(
        self, db, lend, member, other_user
    ):
        book_id = lend()
        borrow(db, book_id, member)
        refusal(db, book_id, other_user)
        db.rollback()

        assert tallied(db) == {("file_lent", "licensed"): 1, ("file_turnaway", "licensed"): 1}

    def test_a_borrow_refused_for_a_loan_already_held_counts_no_turnaway(self, db, lend, member):
        book_id = lend(RightsBasis.PUBLIC_DOMAIN)
        borrow(db, book_id, member)
        refusal(db, book_id, member)
        assert tallied(db) == {("file_lent", "public_domain"): 1}

    def test_an_early_return_counts_as_returned(self, db, lend, member):
        loan = borrow(db, lend(), member)
        digital_loans.give_back(db, loan, NOW + timedelta(hours=1))
        db.commit()
        assert tallied(db)[("file_given_back", "returned")] == 1

    def test_a_loan_that_runs_out_counts_no_end(self, db, lend, member):
        loan = borrow(db, lend(), member)
        with pytest.raises(digital_loans.AlreadyEnded):
            digital_loans.give_back(db, loan, loan.ends_at)
        db.commit()
        assert ("file_given_back", "returned") not in tallied(db)

    def test_a_return_made_twice_counts_one_end(self, db, lend, member):
        """A double tap: each request read the loan active before either wrote."""
        loan = borrow(db, lend(), member)
        assert loan.given_back_at is None
        with Session(bind=engine) as first:
            digital_loans.give_back(first, first.get_one(DigitalLoan, loan.id), NOW + timedelta(hours=1))
            first.commit()

        with pytest.raises(digital_loans.AlreadyEnded):
            digital_loans.give_back(db, loan, NOW + timedelta(hours=1))
        db.commit()
        assert tallied(db)[("file_given_back", "returned")] == 1

    def test_ending_a_files_loans_counts_each_loan_ended_as_withdrawn(
        self, db, lend, admin, member, other_user
    ):
        book_id = lend(RightsBasis.PUBLIC_DOMAIN)
        for user in (admin, member, other_user):
            borrow(db, book_id, user)
        digital_loans.give_back(db, db.query(DigitalLoan).first(), NOW + timedelta(hours=1))
        digital_loans.end_all(db, db.get(Book, book_id), NOW + timedelta(hours=2))
        db.commit()

        assert tallied(db)[("file_given_back", "withdrawn")] == 2

    def test_a_download_refused_for_its_link_leaves_no_count_in_the_callers_session(self, db, lend, member):
        """`deliver` rolls nothing back on this refusal: a count written would ride the next commit."""
        loan = borrow(db, lend(), member)
        with pytest.raises(digital_loans.NotDelivered):
            digital_loans.deliver(db, loan, f"{loan.id}.forged", NOW + timedelta(hours=1))
        db.commit()
        assert tallied(db) == {("file_lent", "licensed"): 1}

    def test_ending_a_file_with_no_loan_active_counts_nothing(self, db, lend):
        book_id = lend(RightsBasis.PUBLIC_DOMAIN)
        digital_loans.end_all(db, db.get(Book, book_id), NOW)
        db.commit()
        assert tallied(db) == {}


class TestADigitalLoanIsLogged:
    def test_a_loan_is_logged_on_commit_by_its_ids(self, db, lend, member):
        book_id = lend()
        with rendered_records() as records:
            loan = digital_loans.borrow(db, db.get(Book, book_id), db.get(User, member["user"]["id"]), NOW)
            written_before = list(records)
            db.commit()
        created = [
            (r["digital_loan_id"], r["book_id"]) for r in records if r["event"] == "digital_loan.created"
        ]
        assert (written_before, created) == ([], [(loan.id, book_id)])

    def test_a_loan_given_back_is_logged_on_commit_by_its_ids(self, db, lend, member):
        loan = borrow(db, lend(), member)
        with rendered_records() as records:
            digital_loans.give_back(db, loan, NOW + timedelta(hours=1))
            written_before = list(records)
            db.commit()
        given = [
            (r["digital_loan_id"], r["book_id"]) for r in records if r["event"] == "digital_loan.given_back"
        ]
        assert (written_before, given) == ([], [(loan.id, loan.book_id)])


class TestTwoBorrowersAtOnceStayWithinTheLimit:
    """The count follows the insert under the Book's hold, so two members
    racing for the last copy cannot both take it. In the pipeline's Postgres
    selection, where two uncommitted inserts never see each other."""

    def test_two_concurrent_borrows_of_one_copy_lend_it_once(self, lend, member, other_user):
        book_id = lend()
        both_ready = threading.Barrier(2, timeout=2)

        class Racing(Session):
            def add(self, instance, *args, **kwargs):
                # On Postgres the Book's hold keeps the second borrower back
                # before this point, so the barrier breaks and both go on.
                with contextlib.suppress(threading.BrokenBarrierError):
                    both_ready.wait()
                super().add(instance, *args, **kwargs)

        def one(user: dict) -> str:
            with Racing(bind=engine, autoflush=False) as db:
                try:
                    borrow(db, book_id, user)
                except Refused as refused:
                    return refused.reason.value
                return "lent"

        with ThreadPoolExecutor(2) as pool:
            answers = sorted(pool.map(one, [member, other_user]))

        assert answers == [Refusal.ALL_COPIES_OUT.value, "lent"]
        with Session(bind=engine) as db:
            assert db.query(DigitalLoan).filter(DigitalLoan.book_id == book_id).count() == 1


class TestTheMailPointsToTheBook:
    @pytest.fixture
    def mail_ready(self, db, monkeypatch):
        settings_store.set_value(db, SettingKey.LIBRARY_WEB_ADDRESS, "https://library.example")
        db.commit()
        monkeypatch.setattr(mailer, "checked_config", lambda db, recipients: recipients)

    def reader(self, db, user: dict, *, verified: bool) -> None:
        account = db.get(User, user["user"]["id"])
        account.email = "reader@example.org"
        account.email_verified_at = NOW if verified else None
        db.commit()

    @pytest.mark.usefixtures("mail_ready")
    def test_a_verified_address_is_mailed_the_books_page_and_never_the_token(self, db, lend, member):
        self.reader(db, member, verified=True)
        loan = borrow(db, lend(), member)

        parts = digital_loans.link_mail(db, loan)
        assert parts is not None
        stand_in, subject, body = parts
        # `checked_config` is stood in by one that hands back the recipients it was asked for.
        assert (stand_in, subject) == (("reader@example.org",), "Your file loan")  # type: ignore[comparison-overlap]
        assert f"https://library.example/book/{loan.book_id}" in body
        assert digital_loans.link_token(loan) not in body

    @pytest.mark.usefixtures("mail_ready")
    def test_an_unverified_address_is_not_mailed(self, db, lend, member):
        self.reader(db, member, verified=False)

        assert digital_loans.link_mail(db, borrow(db, lend(), member)) is None


class TestTheMailIsWrittenInTheLibrarysLanguage:
    def write(self, voice: mail_text.Voice) -> tuple[str, str]:
        return digital_loans.link_mail_text(
            voice,
            title=mail_text.datum("Dune"),
            until=datetime(2026, 12, 24, 18, 0),
            link=mail_text.link("https://library.example/book/1"),
            ends=datetime(2026, 12, 10, 14, 5),
        )

    def test_the_german_mail_names_the_month_in_german(self):
        _, body = self.write(mail_text.Voice(Locale.DE))

        assert ("24. Dezember 2026" in body, "10. Dezember 2026, 14:05 Uhr UTC" in body) == (True, True)

    def test_the_english_mail_names_the_loans_end_and_the_links_hour(self):
        _, body = self.write(mail_text.Voice(Locale.EN))

        assert (
            "until 24 December 2026." in body,
            "until 10 December 2026, 14:05 UTC." in body,
        ) == (True, True)

    def test_the_librarys_closing_ends_the_mail(self):
        voice = mail_text.Voice(Locale.EN, {"fileLoan.closing": "Your {library}"}, library="Town library")

        _, body = self.write(voice)

        assert body.splitlines()[-2:] == ["", "Your Town library"]


class TestTwoRequestsForTheLastDownloadTakeItOnce:
    """The count is one conditional UPDATE, so two requests reading two
    downloads cannot both write the third. In the Postgres selection too."""

    def test_two_concurrent_takes_of_the_last_download_count_one(self, db, lend, member):
        loan = borrow(db, lend(), member, datetime.now(UTC).replace(tzinfo=None))
        loan.downloads = digital_loans.LINK_DOWNLOADS - 1
        db.commit()
        loan_id, borrower_id = loan.id, loan.borrower_user_id
        both_ready = threading.Barrier(2, timeout=2)

        class Racing(Session):
            def execute(self, *args, **kwargs):
                with contextlib.suppress(threading.BrokenBarrierError):
                    both_ready.wait()
                return super().execute(*args, **kwargs)

        def one(_: int) -> bool:
            with Racing(bind=engine) as session:
                taken = digital_loans.take_download(
                    session, loan_id, borrower_id, datetime.now(UTC).replace(tzinfo=None)
                )
                session.commit()
                return taken

        with ThreadPoolExecutor(2) as pool:
            answers = sorted(pool.map(one, [0, 1]))

        assert answers == [False, True]
        with Session(bind=engine) as session:
            counted = session.get(DigitalLoan, loan_id)
            assert counted is not None
            assert counted.downloads == digital_loans.LINK_DOWNLOADS
