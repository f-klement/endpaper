"""The print queue's rules: who claims a job, for how long, and what is left of it.

Every instant is handed in, so a lease runs out because a test says so and
never because a clock moved.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

import lending
import printing
import settings_store
from database import engine
from enums import (
    CollectionAccess,
    PatronMessageKind,
    PickupState,
    PrintRole,
    SettingKey,
    SlipFormat,
    SlipLayout,
)
from models import (
    Book,
    Collection,
    Patron,
    PatronMessage,
    Pickup,
    Printer,
    PrintJob,
    PrintJobItem,
    PrintRoleLayout,
    RoleHolder,
    Station,
    TallyMonth,
    User,
)
from schemas.library import DatedHours, OpeningHours, OpeningSpan, WeeklyHours
from schemas.printing import PrintTiming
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


def _tallied(db) -> dict[tuple[str, str], int]:
    """Each print measure's month row, by measure and detail; the book a job names counts apart."""
    rows = db.query(TallyMonth).filter(TallyMonth.measure.startswith("print"))
    return {(row.measure, row.detail): row.value for row in rows}


class TestWhatPrintingCounts:
    """DEV5: a job counts when it is sent, since a sent job is deleted a week on."""

    def test_a_job_its_printer_acknowledges_counts_sent_with_its_wait(self, db, two_holders, book_id):
        first, _second = two_holders
        job_id = _label_job(db, book_id).id
        printing.claim(db, db.get(Printer, first), AT)
        assert printing.acknowledge(db, job_id, db.get(Printer, first), AT + timedelta(minutes=3))
        assert _tallied(db) == {("printed", "spine_label"): 1, ("print_wait_minutes", "spine_label"): 3}

    def test_a_job_taken_from_a_lapsed_lease_counts_the_lapse_once(self, db, two_holders, book_id):
        first, second = two_holders
        _label_job(db, book_id)
        _claimed(db, first, AT)
        _claimed(db, second, AT + printing.LEASE)
        _claimed(db, first, AT + printing.LEASE)
        assert _tallied(db) == {("print_lapsed", "spine_label"): 1}

    def test_a_lapse_taken_by_a_claim_on_a_job_holding_a_private_copy_counts_nowhere(
        self, db, two_holders, book_id
    ):
        first, second = two_holders
        db.get_one(Book, book_id).is_private = True
        job_id = _label_job(db, book_id).id
        _claimed(db, first, AT)
        assert _claimed(db, second, AT + printing.LEASE) == job_id
        assert _tallied(db) == {}

    def test_a_job_printed_by_hand_after_its_lease_lapsed_counts_by_hand_and_the_lapse(
        self, db, staff, two_holders, book_id
    ):
        first, _second = two_holders
        job_id = _label_job(db, book_id).id
        _claimed(db, first, AT)
        assert printing.printed_by_hand(db, staff, job_id, AT + printing.LEASE)
        assert _tallied(db) == {
            ("printed", "spine_label"): 1,
            ("printed_by_hand", "spine_label"): 1,
            ("print_wait_minutes", "spine_label"): 5,
            ("print_lapsed", "spine_label"): 1,
        }

    def test_a_job_holding_a_private_copy_counts_nowhere(self, db, staff, book_id):
        db.get_one(Book, book_id).is_private = True
        job_id = _label_job(db, book_id).id
        assert printing.printed_by_hand(db, staff, job_id, AT)
        assert _tallied(db) == {}

    def test_a_job_holding_a_copy_on_a_restricted_shelf_counts_under_restricted(self, db, staff, book_id):
        shelf = Collection(name="Archive", name_folded="archive", access=CollectionAccess.RESTRICTED)
        db.add(shelf)
        db.flush()
        db.get_one(Book, book_id).collection_id = shelf.id
        job_id = _label_job(db, book_id).id
        assert printing.printed_by_hand(db, staff, job_id, AT)
        rows = db.query(TallyMonth).filter(TallyMonth.measure == "printed")
        assert [row.restricted for row in rows] == [True]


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


class TestLabelsQueuedInOneTransaction:
    """`queue_labels` gathers a transaction's copies into one job per label."""

    @staticmethod
    def _two_copies(db, make_book, admin) -> tuple[int, int]:
        """Added before the switch is on, so they queue nothing themselves."""
        first, second = (make_book(admin["headers"], title=title)["id"] for title in "AB")
        settings_store.set_value(db, SettingKey.PRINT_LABELS_AT_ACCESSION, "true")
        return first, second

    @staticmethod
    def _jobs(db) -> list[list[int]]:
        jobs: dict[int, list[int]] = {}
        for job_id, book_id in db.execute(
            select(PrintJobItem.job_id, PrintJobItem.book_id).order_by(PrintJobItem.job_id, PrintJobItem.id)
        ):
            jobs.setdefault(job_id, []).append(book_id)
        return list(jobs.values())

    def test_a_commit_between_two_copies_opens_new_jobs(self, db, make_book, admin):
        """A committed job may already be claimed by a printer, so nothing joins it."""
        first, second = self._two_copies(db, make_book, admin)

        printing.queue_labels(db, [first], AT)
        db.commit()
        printing.queue_labels(db, [second], AT)
        db.commit()

        assert self._jobs(db) == [[first], [first], [second], [second]]

    def test_jobs_a_rolled_back_savepoint_took_are_opened_again(self, db, make_book, admin):
        first, second = self._two_copies(db, make_book, admin)

        savepoint = db.begin_nested()
        printing.queue_labels(db, [first], AT)
        savepoint.rollback()
        printing.queue_labels(db, [second], AT)
        db.commit()

        assert self._jobs(db) == [[second], [second]]


class TestTheSlipLayout:
    def test_card_is_refused_on_a_strip(self, db, staff):
        choice = printing.SlipChoice(SlipFormat.A4_FOUR_STRIPS, SlipLayout.CARD)
        assert printing.set_layout(db, PrintRole.PICKUP_SLIP, staff, slip=choice) == "layout_not_offered"

    def test_a_library_that_chose_nothing_prints_tail_on_four_strips_by_hand(self, db):
        assert printing.slip_choice(db) == printing.SlipChoice(SlipFormat.A4_FOUR_STRIPS, SlipLayout.TAIL)

    def test_a_slip_format_is_stored_on_its_paper(self, db, staff):
        choice = printing.SlipChoice(SlipFormat.A5_TWO_STRIPS, SlipLayout.FLAG)
        printing.set_layout(db, PrintRole.PICKUP_SLIP, staff, slip=choice)
        assert (printing.slip_choice(db), db.get(PrintRoleLayout, "pickup_slip").paper) == (choice, "a5")


class TestQueueingAtFiling:
    @pytest.mark.parametrize(("automatic", "queued"), [(False, 0), (True, 1)], ids=["off", "on"])
    def test_a_pickup_filed_queues_its_slip_only_while_the_switch_is_on(
        self, db, staff, book_id, automatic, queued
    ):
        choice = printing.SlipChoice(SlipFormat.A4_FOUR_STRIPS, SlipLayout.TAIL, automatic=automatic)
        printing.set_layout(db, PrintRole.PICKUP_SLIP, staff, slip=choice)
        pickup = lending.put_aside_for_patron(db, book_id, _patron_id(db), AT)
        db.commit()
        assert pickup is not None
        named = select(func.count()).select_from(PrintJobItem).where(PrintJobItem.pickup_id == pickup.id)
        assert db.scalar(named) == queued


# ── Timing ──

#: Open Monday to Friday, nine to five; 2026-12-07 is a Monday.
HOURS = OpeningHours(
    week=WeeklyHours(
        **{day: [OpeningSpan(opens="09:00", closes="17:00")] for day in ("mon", "tue", "wed", "thu", "fri")}
    )
)
MONDAY = datetime(2026, 12, 7)
UTC_ZONE = ZoneInfo("UTC")
#: A batch of one sheet of four, waiting 15 minutes while open and 12 hours while closed.
BATCHED = PrintTiming(batched=True, sheets=1)


def _due(
    waiting: int, oldest: datetime, now: datetime, *, hours=HOURS, zone=UTC_ZONE, per_sheet: int = 4
) -> bool:
    return printing.due(waiting, oldest, now, BATCHED, per_sheet, hours, zone)


class TestDue:
    def test_a_batch_is_due_once_its_items_fill_its_sheets(self):
        at = MONDAY.replace(hour=10)
        assert (_due(3, at, at), _due(4, at, at)) == (False, True)

    def test_while_open_the_open_wait_makes_a_batch_due(self):
        oldest = MONDAY.replace(hour=16, minute=40)
        early, late = oldest + timedelta(minutes=14), oldest + timedelta(minutes=15)
        assert (_due(1, oldest, early), _due(1, oldest, late)) == (False, True)

    def test_past_the_span_end_the_closed_wait_applies_instead(self):
        oldest = MONDAY.replace(hour=16, minute=50)
        after_closing = oldest + timedelta(minutes=15)
        next_morning = oldest + timedelta(hours=12)
        assert (_due(1, oldest, after_closing), _due(1, oldest, next_morning)) == (False, True)

    def test_on_an_exception_day_closed_the_closed_wait_applies(self):
        oldest = MONDAY.replace(hour=10)
        holiday = HOURS.model_copy(update={"exceptions": [DatedHours(on=MONDAY.date(), spans=[])]})
        later = oldest + timedelta(minutes=15)
        assert (_due(1, oldest, later, hours=holiday), _due(1, oldest, later)) == (False, True)

    def test_the_wait_is_read_on_the_library_clock_of_its_zone(self):
        """09:45 UTC on a Monday reads 09:45 in London, open, and 04:45 in New York, closed."""
        oldest = MONDAY.replace(hour=9, minute=30)
        later = oldest + timedelta(minutes=15)
        london, new_york = ZoneInfo("Europe/London"), ZoneInfo("America/New_York")
        assert (_due(1, oldest, later, zone=london), _due(1, oldest, later, zone=new_york)) == (True, False)

    def test_the_wall_clock_follows_the_zone_across_summer_time(self):
        """07:45 UTC reads 08:45 in Berlin on Friday 27 March 2026, and 09:45 on Monday 30 March."""
        berlin = ZoneInfo("Europe/Berlin")
        before, after = datetime(2026, 3, 27, 7, 30), datetime(2026, 3, 30, 7, 30)
        wait = timedelta(minutes=15)
        assert (_due(1, before, before + wait, zone=berlin), _due(1, after, after + wait, zone=berlin)) == (
            False,
            True,
        )

    def test_with_no_hours_the_open_wait_always_applies(self):
        oldest = MONDAY.replace(hour=23)
        assert _due(1, oldest, oldest + timedelta(minutes=15), hours=None)

    def test_a_layout_placing_one_per_sheet_never_waits(self):
        """Two sheets asked for and one item in, at night: a batch of sheets would wait twelve hours."""
        at = MONDAY.replace(hour=23)
        assert printing.due(1, at, at, PrintTiming(batched=True, sheets=2), 1, HOURS, UTC_ZONE)


def _per_sheet(places: int) -> printing.PerSheet:
    return lambda _db, _role, _layout: places


class TestReleasing:
    @pytest.fixture
    def batched(self, db, staff, two_holders) -> None:
        printing.set_timing(db, PrintRole.SPINE_LABEL, BATCHED, staff)

    def test_a_batched_job_waits_and_no_holder_claims_it(self, db, batched, two_holders, book_id):
        _label_job(db, book_id)
        printing.release(db, AT, _per_sheet(4))
        assert _claimed(db, two_holders[0], AT) is None

    def test_a_full_batch_is_released_as_one_job_a_holder_claims_whole(
        self, db, batched, two_holders, make_book, admin
    ):
        jobs = [_label_job(db, make_book(admin["headers"])["id"]).id for _ in range(2)]
        printing.release(db, AT, _per_sheet(2))
        claimed = _claimed(db, two_holders[0], AT)
        db.expire_all()
        items = db.scalars(select(PrintJobItem.job_id)).all()
        assert (claimed, items, db.get(PrintJob, jobs[1])) == (jobs[0], [jobs[0], jobs[0]], None)

    def test_a_batch_waits_on_the_clock_of_the_library_zone(self, db, batched, book_id):
        """09:45 UTC on a Monday is 04:45 in New York, closed; 14:45 UTC is 09:45 there, open."""
        settings_store.set_json(db, SettingKey.OPENING_HOURS, HOURS.model_dump(mode="json"))
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "America/New_York")
        oldest = MONDAY.replace(hour=9, minute=30)
        job_id = _label_job(db, book_id, at=oldest).id
        states = []
        for now in (oldest + timedelta(minutes=15), MONDAY.replace(hour=14, minute=45)):
            printing.release(db, now, _per_sheet(4))
            db.expire_all()
            states.append(db.get_one(PrintJob, job_id).state)
        assert states == ["waiting", "due"]

    def test_a_layout_placing_one_per_sheet_never_batches(self, db, batched, two_holders, make_book, admin):
        jobs = [_label_job(db, make_book(admin["headers"])["id"]).id for _ in range(2)]
        printing.release(db, AT, _per_sheet(1))
        claims = [_claimed(db, two_holders[0], AT), _claimed(db, two_holders[1], AT)]
        assert claims == jobs

    def test_a_batch_of_two_members_private_copies_leaves_each_job_printable_by_its_member(
        self, db, batched, staff, member, make_book, admin
    ):
        """Merged, one job would name a copy each member's Shelf lacks, and neither could print it."""
        mine = _label_job(db, make_book(admin["headers"], is_private=True)["id"]).id
        theirs = _label_job(db, make_book(member["headers"], is_private=True)["id"]).id
        printing.release(db, AT, _per_sheet(2))
        db.expire_all()
        them = db.get_one(User, member["user"]["id"])
        listed = [
            [(waiting.job.id, waiting.job.state) for waiting in printing.waiting_for(db, viewer)]
            for viewer in (staff, them)
        ]
        assert listed == [[(mine, "due")], [(theirs, "due")]]

    @pytest.mark.parametrize("printed", [0, 1], ids=["the oldest", "the newest"])
    def test_a_job_printed_by_hand_while_its_batch_is_released_stays_printed_with_its_items(
        self, db, batched, staff, make_book, admin, printed
    ):
        """The hand print lands between the pass reading the waiting jobs and writing them."""
        jobs = [_label_job(db, make_book(admin["headers"])["id"]).id for _ in range(2)]

        def per_sheet(session, _role, _layout) -> int:
            assert printing.printed_by_hand(session, staff, jobs[printed], AT)
            return 2

        printing.release(db, AT, per_sheet)
        db.expire_all()
        sent, other = db.get_one(PrintJob, jobs[printed]), db.get_one(PrintJob, jobs[1 - printed])
        items = sorted(db.scalars(select(PrintJobItem.job_id)))
        assert (sent.state, sent.sent_at, other.state, items) == ("sent", AT, "due", sorted(jobs))


class TestStranded:
    def test_a_job_in_a_role_held_with_no_holder_online_is_stranded_with_its_items(
        self, db, two_holders, book_id
    ):
        job = _label_job(db, book_id)
        assert printing.stranded(db, AT, set()) == {job.id: 1}

    def test_nothing_is_stranded_while_a_holder_of_its_role_is_online(self, db, two_holders, book_id):
        _label_job(db, book_id)
        assert printing.stranded(db, AT, {PrintRole.SPINE_LABEL}) == {}

    def test_a_role_nobody_holds_strands_nothing(self, db, book_id):
        """Its jobs are printed by hand by the library's choice: no outage."""
        _label_job(db, book_id)
        assert printing.stranded(db, AT, set()) == {}

    def test_a_job_held_for_its_batch_is_not_stranded(self, db, staff, two_holders, book_id):
        printing.set_timing(db, PrintRole.SPINE_LABEL, BATCHED, staff)
        _label_job(db, book_id)
        assert printing.stranded(db, AT, set()) == {}


class TestOverdueNotices:
    """`queue_notices` and `notice_patrons`: the printed notice for a patron with no address (ticket 876)."""

    def _patrons(self, db, *surnames: str) -> list[int]:
        found = [Patron(card_number=f"C-{surname}", surname=surname) for surname in surnames]
        db.add_all(found)
        db.flush()
        return [patron.id for patron in found]

    def _named(self, db) -> list[int | None]:
        return list(db.scalars(select(PrintJobItem.patron_id).order_by(PrintJobItem.id)))

    @pytest.fixture
    def paper_on(self, db):
        settings_store.set_value(db, SettingKey.PRINT_OVERDUE_NOTICES, "true")
        return db

    def test_nothing_is_queued_while_the_switch_is_off(self, db):
        (patron_id,) = self._patrons(db, "Lee")
        assert (printing.queue_notices(db, [patron_id], AT), _items(db)) == (None, 0)

    def test_a_patron_waiting_on_an_unsent_notice_is_not_named_again(self, paper_on):
        ada, bo = self._patrons(paper_on, "Ada", "Bo")
        printing.queue_notices(paper_on, [ada], AT)
        assert printing.queue_notices(paper_on, [ada, bo], AT + timedelta(days=7)) == {bo}
        assert self._named(paper_on) == [ada, bo]

    def test_a_patron_whose_notice_was_printed_is_named_again(self, paper_on, staff):
        (ada,) = self._patrons(paper_on, "Ada")
        printing.queue_notices(paper_on, [ada], AT)
        (job_id,) = paper_on.scalars(select(PrintJob.id))
        assert printing.printed_by_hand(paper_on, staff, job_id, AT)
        printing.queue_notices(paper_on, [ada], AT + timedelta(days=7))
        assert self._named(paper_on) == [ada, ada]

    def _logged(self, db) -> list[tuple[int, str]]:
        return sorted(db.execute(select(PatronMessage.patron_id, PatronMessage.kind)).tuples())

    def test_a_notice_marked_printed_logs_a_letter_to_each_patron_lettered(self, paper_on, staff):
        ada, bo = self._patrons(paper_on, "Ada", "Bo")
        printing.queue_notices(paper_on, [ada, bo], AT)
        (job_id,) = paper_on.scalars(select(PrintJob.id))
        assert self._logged(paper_on) == []
        printing.printed_by_hand(paper_on, staff, job_id, AT, [ada, bo])
        printing.printed_by_hand(paper_on, staff, job_id, AT, [ada, bo])
        assert self._logged(paper_on) == [
            (ada, PatronMessageKind.OVERDUE_LETTER),
            (bo, PatronMessageKind.OVERDUE_LETTER),
        ]

    def test_a_library_card_marked_printed_logs_no_letter(self, db, staff):
        (ada,) = self._patrons(db, "Ada")
        job_id = printing.enqueue(db, PrintRole.LIBRARY_CARD, AT, patron_ids=[ada]).id
        db.commit()
        assert printing.printed_by_hand(db, staff, job_id, AT, [ada])
        assert self._logged(db) == []

    def test_no_layout_is_offered_for_the_notice(self, db, staff):
        assert printing.set_layout(db, PrintRole.OVERDUE_NOTICE, staff, stock=STOCK) == "wrong_kind"

    def test_a_member_is_handed_no_notice_and_an_admin_each_patron_once_in_queue_order(
        self, paper_on, staff, member
    ):
        ada, bo = self._patrons(paper_on, "Ada", "Bo")
        first = printing.enqueue(paper_on, PrintRole.OVERDUE_NOTICE, AT, patron_ids=[bo, ada]).id
        second = printing.enqueue(paper_on, PrintRole.OVERDUE_NOTICE, AT, patron_ids=[ada]).id
        paper_on.commit()
        volunteer = paper_on.get(User, member["user"]["id"])
        assert printing.notice_patrons(paper_on, volunteer, [first, second]) is None
        assert printing.notice_patrons(paper_on, staff, [second, first]) == [bo, ada]
