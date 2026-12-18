"""Tests for backend/patron_data.py: every table about a patron declared once, and erased by its class.

Each class is a test of the erasure: it seeds a row of the patron's, and one of
another patron's, in every table the class declares, and asks that the erasure
leaves none of the first and all of the second. A table declared in a class
and seeded by nobody fails that class's test, so a new declaration needs a row
here.
"""

import importlib.util
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import Column, ForeignKey, Integer, MetaData, Table, select

import database
import desk_holds
import fees
import patron_data
import patrons
from database import Base
from enums import (
    FeeKind,
    FeePer,
    HoldState,
    PatronBlockKind,
    PatronMessageKind,
    PaymentMethod,
    PrintRole,
    RefusedRequestReason,
)
from models import (
    Book,
    BorrowerYear,
    Fee,
    Hold,
    Loan,
    LoanDueEdit,
    LoanRequest,
    Patron,
    PatronAccount,
    PatronBlock,
    PatronCode,
    PatronField,
    PatronFieldValue,
    PatronListEntry,
    PatronMessage,
    PatronNote,
    PatronSession,
    PrintJob,
    PrintJobItem,
    PurchaseSuggestion,
    RecordReport,
    Refund,
    RefusedRequest,
    User,
)
from patron_data import PATRON_TABLES, Kind, PatronTable
from schemas.fees import FeeTermsIn
from tests.helpers import a_pickup

PATRON_DATA = Path(patron_data.__file__)
AT = datetime(2026, 3, 1, 10, 0)
ERASED_AT = datetime(2026, 11, 20, 9, 30)

#: Both ways a patron's rows go: the erasure, and the lifecycle's anonymising,
#: which takes every row the erasure takes but the statistic and the patron's own
#: (ticket 875).
WIPES = pytest.mark.parametrize("wipe", [patrons.erase, patrons.anonymise], ids=["erased", "anonymised"])


@pytest.fixture
def lender(db) -> User:
    user = User(username="desk", password_hash="x")
    db.add(user)
    db.commit()
    return user


@pytest.fixture
def two(db) -> tuple[Patron, Patron]:
    """The patron erased and the patron staying."""
    erased, staying = Patron(card_number="C1", surname="Lee"), Patron(card_number="C2", surname="Roe")
    db.add_all([erased, staying])
    db.commit()
    return erased, staying


def _book(db, title: str) -> Book:
    book = Book(title=title)
    db.add(book)
    db.flush()
    return book


def _keys(db, declared: PatronTable, where=None) -> set[tuple[object, ...]]:
    """The primary keys of the table's rows, or of those `where` selects."""
    query = select(*declared.table.primary_key.columns)
    return {tuple(row) for row in db.execute(query if where is None else query.where(where))}


def _erase_one(db, kind: Kind, erased: Patron, staying: Patron, wipe=patrons.erase) -> None:
    """Erase `erased`, or `wipe` them otherwise, and assert what becomes of every table of `kind`.

    Before: every table of the class holds a row of each patron's, so no table
    is passed for want of a row. After: none selects a row of the erased
    patron's, a deleted class holds none of the rows it held, a ledger keeps
    every one, and the staying patron's rows are as they were.
    """
    erased_id, staying_id = erased.id, staying.id
    tables = [declared for declared in PATRON_TABLES if declared.kind is kind]
    before = {
        declared.table.name: (
            _keys(db, declared, declared.rows([erased_id])),
            _keys(db, declared, declared.rows([staying_id])),
        )
        for declared in tables
    }
    assert [name for name, (theirs, others) in before.items() if not theirs or not others] == []

    wipe(db, [erased_id], ERASED_AT)
    db.commit()

    for declared in tables:
        theirs, others = before[declared.table.name]
        assert _keys(db, declared, declared.rows([erased_id])) == set(), declared.table.name
        kept = theirs & _keys(db, declared)
        assert kept == (theirs if kind is Kind.LEDGER else set()), declared.table.name
        assert _keys(db, declared, declared.rows([staying_id])) == others, declared.table.name


class TestErasureLeavesNoRowOfThePatrons:
    @WIPES
    def test_a_personal_table_keeps_no_row_of_theirs(self, db, lender, two, wipe):
        field = PatronField(name="School", name_folded="school", created_at=AT)
        db.add(field)
        db.flush()
        for patron in two:
            book, who = _book(db, f"Wanted by {patron.card_number}"), patron.id
            refused = RefusedRequestReason.CARD_EXPIRED
            db.add_all(
                [
                    Hold(instance_id=book.instance_id, patron_id=who, source="desk", state=HoldState.WAITING),
                    RefusedRequest(patron_id=who, title="Atlas", reason=refused, refused_at=AT),
                    LoanRequest(book_id=book.id, requested_by_user_id=lender.id, loaned_to_patron_id=who),
                    PatronNote(patron_id=who, body="A note.", written_by_user_id=lender.id, written_at=AT),
                    PatronBlock(
                        patron_id=who, kind=PatronBlockKind.MANUAL, reason="Torn atlas.", placed_at=AT
                    ),
                    PatronMessage(patron_id=who, kind=PatronMessageKind.DUE_SOON, sent_at=AT),
                    PatronListEntry(patron_id=who, instance_id=book.instance_id, added_at=AT),
                    RecordReport(book_id=book.id, patron_id=who, body="Wrong year.", reported_at=AT),
                    PurchaseSuggestion(patron_id=who, title="Momo", suggested_at=AT),
                    PatronFieldValue(patron_id=who, field_id=field.id, value="Lindenschule"),
                ]
            )
            db.commit()
            a_pickup(db, _book(db, f"Put aside for {patron.card_number}").id, patron_id=patron.id)

        _erase_one(db, Kind.PERSONAL, two[0], two[1], wipe)

    @WIPES
    def test_a_ledger_table_keeps_its_rows_and_names_them_on_none(self, db, lender, two, wipe):
        rule = fees.set_rule(db, (None, None), FeeTermsIn(amount_minor=50, per=FeePer.DAY), lender.id, AT)
        for patron in two:
            book = _book(db, f"Lent to {patron.card_number}")
            loan = Loan(
                book_id=book.id,
                loaned_to_patron_id=patron.id,
                loaned_by_user_id=lender.id,
                loaned_at=AT,
                due_at=AT + timedelta(days=28),
                returned_at=AT + timedelta(days=31),
            )
            db.add(loan)
            db.flush()
            due, edited = AT + timedelta(days=28), AT + timedelta(days=1)
            later = due + timedelta(days=1)
            db.add(LoanDueEdit(loan_id=loan.id, at=edited, due_from=due, due_to=later, by_user_id=lender.id))
            fee = Fee(
                patron_id=patron.id,
                loan_id=loan.id,
                kind=FeeKind.OVERDUE,
                currency="EUR",
                amount_minor=150,
                late_days=3,
                charged_days=3,
                fee_rule_id=rule.id,
                charged_at=AT + timedelta(days=31),
            )
            db.add(fee)
            db.commit()
            payment = fees.Payment(total_minor=100, method=PaymentMethod.CASH, request_key=f"k-{patron.id}")
            fees.pay(db, patron.id, payment, lender, False, AT + timedelta(days=32))
            db.add(
                Refund(
                    patron_id=patron.id,
                    fee_id=fee.id,
                    currency="EUR",
                    amount_minor=50,
                    method=PaymentMethod.CASH,
                    given_at=AT + timedelta(days=33),
                    given_by_user_id=lender.id,
                    request_key=f"r-{patron.id}",
                )
            )
            db.commit()

        _erase_one(db, Kind.LEDGER, two[0], two[1], wipe)

    @WIPES
    def test_an_account_table_keeps_no_row_of_theirs(self, db, lender, two, wipe):
        for patron in two:
            account = PatronAccount(
                patron_id=patron.id,
                username=f"pat-{patron.id}",
                password_hash="x",
                password_set_at=AT,
                password_set_via="invite",
                created_at=AT,
            )
            db.add(account)
            db.flush()
            db.add(PatronSession(account_id=account.id, started_at=AT, last_seen_at=AT))
            db.add(
                PatronCode(
                    patron_id=patron.id,
                    purpose="invite",
                    code_digest=f"digest-{patron.id}",
                    issued_by_user_id=lender.id,
                    delivery="slip",
                    created_at=AT,
                    expires_at=AT + timedelta(days=7),
                )
            )
            db.commit()

        _erase_one(db, Kind.ACCOUNT, two[0], two[1], wipe)

    def test_a_statistic_keeps_no_row_of_theirs(self, db, two):
        db.add_all([BorrowerYear(patron_id=patron.id, year=2026) for patron in two])
        db.commit()

        _erase_one(db, Kind.STATISTIC, *two)

    def test_an_anonymised_patron_keeps_the_years_they_borrowed_in_until_deleted(self, db, two):
        """The statistic outlives the person by the months between the two stages (Q400)."""
        anonymised, _ = two
        db.add(BorrowerYear(patron_id=anonymised.id, year=2026))
        db.commit()

        patrons.anonymise(db, [anonymised.id], ERASED_AT)
        db.commit()

        years = select(BorrowerYear.year).where(BorrowerYear.patron_id == anonymised.id)
        assert db.scalars(years).all() == [2026]

    @WIPES
    def test_a_transient_table_keeps_no_row_of_theirs(self, db, two, wipe):
        """The print queue holds a patron's card by their id and a pickup's slip by the
        pickup's, so both ways of naming them are seeded."""
        for patron in two:
            desk_holds.mint(db, patron.id, AT)
            pickup = a_pickup(db, _book(db, f"Slip for {patron.card_number}").id, patron_id=patron.id)
            card = PrintJob(role=PrintRole.LIBRARY_CARD, queued_at=AT)
            slip = PrintJob(role=PrintRole.PICKUP_SLIP, queued_at=AT)
            db.add_all([card, slip])
            db.flush()
            db.add_all(
                [
                    PrintJobItem(job_id=card.id, patron_id=patron.id),
                    PrintJobItem(job_id=slip.id, pickup_id=pickup.id),
                ]
            )
            db.commit()

        _erase_one(db, Kind.TRANSIENT, two[0], two[1], wipe)


def _load_patron_data() -> None:
    """Execute `patron_data.py` as a module of its own, so its import time check runs.

    A fresh module object rather than `importlib.reload`, which would leave the
    real `patron_data` half initialised in this worker when the check raises.
    """
    spec = importlib.util.spec_from_file_location("patron_data_under_test", PATRON_DATA)
    assert spec is not None
    assert spec.loader is not None
    spec.loader.exec_module(importlib.util.module_from_spec(spec))


def _schema_with_a_table_about_a_patron() -> MetaData:
    """The real schema, copied, with one more table keyed to `patrons` that nothing declares."""
    metadata = MetaData()
    for table in Base.metadata.sorted_tables:
        table.to_metadata(metadata)
    Table(
        "patron_pets",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("patron_id", Integer, ForeignKey("patrons.id")),
    )
    return metadata


class TestTheModuleRefusesToImport:
    def test_it_imports_against_the_real_schema(self):
        """The baseline arm: a module that raised whatever it was handed would pass the next test."""
        _load_patron_data()

    def test_it_refuses_a_table_about_a_patron_that_nothing_declares(self, monkeypatch):
        monkeypatch.setattr(database, "Base", SimpleNamespace(metadata=_schema_with_a_table_about_a_patron()))

        with pytest.raises(RuntimeError, match=r"Undeclared: \['patron_pets'\]"):
            _load_patron_data()

    def test_it_refuses_a_table_declared_twice(self):
        with pytest.raises(RuntimeError, match=r"Declared twice: \['loans'\]"):
            patron_data.refuse_undeclared((*PATRON_TABLES, PATRON_TABLES[0]), Base.metadata)

    def test_it_refuses_a_declared_table_that_is_not_about_a_patron(self):
        books = PatronTable(
            Base.metadata.tables["books"], Kind.PERSONAL, lambda ids: Book.id.in_(ids), "record"
        )

        with pytest.raises(RuntimeError, match=r"Not about a patron: \['books'\]"):
            patron_data.refuse_undeclared((*PATRON_TABLES, books), Base.metadata)

    def test_a_record_set_and_its_loads_are_not_about_a_patron(self):
        """They reach `users` alone (ticket 896), so an erasure has nothing of a patron's to take there."""
        declared = tuple(
            PatronTable(Base.metadata.tables[name], Kind.PERSONAL, lambda ids: Book.id.in_(ids), "record")
            for name in ("record_sets", "record_set_loads")
        )

        with pytest.raises(RuntimeError, match=r"Not about a patron: \['record_set_loads', 'record_sets'\]"):
            patron_data.refuse_undeclared((*PATRON_TABLES, *declared), Base.metadata)
