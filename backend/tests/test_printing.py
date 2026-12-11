"""The print queue's rules: who claims a job, for how long, and what is left of it.

Every instant is handed in, so a lease runs out because a test says so and
never because a clock moved.
"""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

import printing
from database import engine
from enums import PickupState, PrintRole
from models import Patron, Pickup, Printer, PrintJob, PrintJobItem, PrintRoleLayout, RoleHolder, Station, User
from tests.helpers import a_pickup

AT = datetime(2026, 12, 1, 9, 0)
STOCK = "Avery L7651"


def _station(db, user_id: int) -> Station:
    station = Station(
        user_id=user_id,
        label="Desk",
        epoch="e",
        enrolled_at=AT - timedelta(days=1),
        expires_at=AT + timedelta(days=90),
    )
    db.add(station)
    db.flush()
    return station


def _printer(db, station: Station, name: str) -> Printer:
    printer = Printer(station_id=station.id, name=name, stock=STOCK)
    db.add(printer)
    db.flush()
    return printer


def _holding(db, role: PrintRole, *printers: Printer) -> None:
    """`role` laid out on `STOCK` and held by `printers`, written directly: the doors have their own tests."""
    db.add(PrintRoleLayout(role=role.value, stock=STOCK))
    db.add_all(RoleHolder(role=role.value, printer_id=printer.id) for printer in printers)
    db.commit()


def _label_job(db, book_id: int, at: datetime = AT) -> PrintJob:
    job = printing.enqueue(db, PrintRole.SPINE_LABEL, at, book_ids=[book_id])
    db.commit()
    return job


@pytest.fixture
def book_id(make_book, admin) -> int:
    return make_book(admin["headers"])["id"]


@pytest.fixture
def staff(db, admin) -> User:
    return db.get(User, admin["user"]["id"])


@pytest.fixture
def two_holders(db, staff) -> tuple[int, int]:
    station = _station(db, staff.id)
    first, second = _printer(db, station, "Left"), _printer(db, station, "Right")
    _holding(db, PrintRole.SPINE_LABEL, first, second)
    return first.id, second.id


def _items(db) -> int:
    return db.scalar(select(func.count()).select_from(PrintJobItem))


def _claimed(db, printer_id: int, at: datetime) -> int | None:
    """The id of the job the printer `printer_id` claims at `at`, or None."""
    job = printing.claim(db, db.get_one(Printer, printer_id), at)
    return None if job is None else job.id


class TestClaiming:
    def test_of_two_holders_racing_for_one_job_the_one_that_commits_first_holds_it(
        self, db, two_holders, book_id
    ):
        """The second holder's claim runs to its commit after the first chose the
        job and before its conditional update, so the update finds it taken."""
        first, second = two_holders
        job_id = _label_job(db, book_id).id
        other: list[int | None] = []

        def the_other_claims_first(_conn, _cursor, statement: str, *_rest) -> None:
            if statement.startswith("UPDATE print_jobs") and not other:
                other.append(None)
                with Session(bind=engine) as session:
                    won = printing.claim(session, session.get_one(Printer, second), AT)
                    other[0] = None if won is None else won.id

        event.listen(engine, "before_cursor_execute", the_other_claims_first)
        try:
            mine = printing.claim(db, db.get(Printer, first), AT)
        finally:
            event.remove(engine, "before_cursor_execute", the_other_claims_first)
        db.expire_all()
        assert (mine, other, db.get(PrintJob, job_id).claimed_by_printer_id) == (None, [job_id], second)

    def test_a_lapsed_lease_returns_the_job_and_another_holder_takes_it(self, db, two_holders, book_id):
        first, second = two_holders
        job_id = _label_job(db, book_id).id
        assert _claimed(db, first, AT) == job_id
        lapsed = AT + printing.LEASE
        assert _claimed(db, second, lapsed - timedelta(seconds=1)) is None
        assert _claimed(db, second, lapsed) == job_id

    def test_a_holder_whose_lease_lapsed_may_not_mark_the_job_sent(self, db, two_holders, book_id):
        first, _second = two_holders
        job_id = _label_job(db, book_id).id
        printing.claim(db, db.get(Printer, first), AT)
        assert not printing.acknowledge(db, job_id, db.get(Printer, first), AT + printing.LEASE)
        assert printing.acknowledge(db, job_id, db.get(Printer, first), AT + timedelta(minutes=1))

    def test_a_holder_loaded_with_another_stock_since_its_assignment_claims_nothing(
        self, db, two_holders, book_id
    ):
        first, _second = two_holders
        _label_job(db, book_id)
        db.get(Printer, first).stock = None
        db.get(Printer, first).paper = "a4"
        db.commit()
        assert printing.claim(db, db.get(Printer, first), AT) is None

    def test_a_member_demoted_since_the_assignment_claims_no_card(self, db, staff):
        printer = _printer(db, _station(db, staff.id), "Cards")
        db.add(PrintRoleLayout(role=PrintRole.LIBRARY_CARD.value, stock=STOCK))
        db.add(RoleHolder(role=PrintRole.LIBRARY_CARD.value, printer_id=printer.id))
        db.commit()
        printing.enqueue(db, PrintRole.LIBRARY_CARD, AT, patron_ids=[_patron_id(db)])
        staff.is_admin = False
        db.commit()
        assert printing.claim(db, printer, AT) is None

    def test_a_job_whose_one_pickup_was_cancelled_is_not_claimed(self, db, staff, book_id):
        station = _station(db, staff.id)
        printer = Printer(station_id=station.id, name="Slips", paper="a4")
        db.add(printer)
        db.add(PrintRoleLayout(role=PrintRole.PICKUP_SLIP.value, paper="a4"))
        db.flush()
        db.add(RoleHolder(role=PrintRole.PICKUP_SLIP.value, printer_id=printer.id))
        pickup = a_pickup(db, book_id)
        printing.enqueue(db, PrintRole.PICKUP_SLIP, AT, pickup_ids=[pickup.id])
        pickup.state = PickupState.CANCELLED
        pickup.closed_at = AT
        db.commit()
        assert printing.claim(db, printer, AT) is None

    @pytest.mark.parametrize("private", [False, True])
    def test_a_station_claims_no_label_of_a_copy_its_member_may_not_see(
        self, db, admin, member, make_book, private
    ):
        printer = _printer(db, _station(db, member["user"]["id"]), "Labels")
        _holding(db, PrintRole.SPINE_LABEL, printer)
        job_id = _label_job(db, make_book(admin["headers"], is_private=private)["id"]).id
        assert _claimed(db, printer.id, AT) == (None if private else job_id)


def _patron_id(db) -> int:
    patron = Patron(card_number="C1", surname="Lee")
    db.add(patron)
    db.flush()
    return patron.id


class TestPurging:
    def _sent(self, db, staff, book_id: int, at: datetime) -> int:
        job = _label_job(db, book_id, at)
        assert printing.printed_by_hand(db, staff, job.id, at)
        return job.id

    def test_a_job_sent_seven_days_ago_is_gone(self, db, staff, book_id):
        job_id = self._sent(db, staff, book_id, AT)
        printing.purge(db, AT + printing.KEPT_AFTER_SENT)
        db.commit()
        assert db.get(PrintJob, job_id) is None

    def test_a_job_sent_six_days_ago_stays(self, db, staff, book_id):
        job_id = self._sent(db, staff, book_id, AT)
        printing.purge(db, AT + timedelta(days=6))
        db.commit()
        assert db.get(PrintJob, job_id) is not None

    def test_a_job_whose_only_pickup_was_cancelled_is_gone_with_its_item(self, db, book_id):
        pickup = a_pickup(db, book_id)
        job_id = printing.enqueue(db, PrintRole.PICKUP_SLIP, AT, pickup_ids=[pickup.id]).id
        db.get(Pickup, pickup.id).state = PickupState.CANCELLED
        db.get(Pickup, pickup.id).closed_at = AT
        db.commit()
        printing.purge(db, AT)
        db.commit()
        assert (db.get(PrintJob, job_id), _items(db)) == (None, 0)
