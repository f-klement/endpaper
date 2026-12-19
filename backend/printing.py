"""The print queue: every `print_jobs` row, each role's layout and the printers holding it.

**One queue for every route** (ticket 825, second design section 3): a job
names a role and the ids it prints, a holder claims it under a lease, and a
member may print any job they may receive by hand (route (a)) and mark it
printed. A job holds the ids alone and nothing here stores a document, so a
pickup cancelled before printing drops out of its job.

**Who receives a job is one rule, `refusal`**, read by the settings when a
printer is made a holder and by `claim` on every claim: the printer is loaded
with the role's layout, and the card role, whose sheet carries the full card
number, goes only to a station acting as an admin (Q124). So a layout changed
or a member demoted after the assignment stops the delivery at once, without a
second rule to keep in step.

The only writer of `print_role_layouts`, `role_holders`, `print_jobs` and
`print_job_items`, apart from the cascades the schema declares, a restore, and
the erasure deleting a patron's items (`patron_data`).
"""

import logging
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any, Final, Literal, NamedTuple, cast
from zoneinfo import ZoneInfo

from sqlalchemy import CursorResult, and_, delete, exists, func, inspect, not_, or_, select, update
from sqlalchemy.orm import Session, aliased
from sqlalchemy.sql.elements import ColumnElement

import fees
import lending
import logs
import patrons
import settings_store
import slips
import tallies
from enums import (
    OwnershipStatus,
    PaperSize,
    PatronMessageKind,
    PrintJobState,
    PrintRole,
    SettingKey,
    SlipFormat,
    SlipLayout,
    StationKind,
)
from migrations.versions.c5a2e9f17d34_a_patron_has_a_surname_and_given_names import split_name
from models import (
    Book,
    Patron,
    Pickup,
    Printer,
    PrintJob,
    PrintJobItem,
    PrintRoleLayout,
    RoleHolder,
    Station,
    User,
    fold_patron_name,
)
from schemas.library import OpeningHours
from schemas.printing import PrintTiming
from shelf import Shelf, private_among

logger = logging.getLogger("endpaper.printing")

#: How long a claim holds a job. A holder that goes offline mid job lets it
#: run out, and the job reads as due to every other holder (Q123).
LEASE: Final = timedelta(minutes=5)

#: How long a sent job is kept, so a jam found on Monday can be printed again
#: (Q129); then `purge` deletes it, and no history of slips is left.
KEPT_AFTER_SENT: Final = timedelta(days=7)

#: The most jobs one claim tries after losing a race for the first.
CLAIM_TRIES: Final = 8

#: The roles laid out on a plain paper size; every other role prints on a stock.
_ON_PAPER: Final = frozenset({PrintRole.PICKUP_SLIP})

#: The role a sheet carrying the full card number belongs to.
_CARDS: Final = PrintRole.LIBRARY_CARD

#: The roles whose sheet names a patron in full, so only an admin prints them:
#: the card, which carries the full card number (Q124), and the overdue notice,
#: which carries a postal address and what was borrowed. A member never opens a
#: patron's record, which is an admin's.
_AN_ADMINS: Final = frozenset({PrintRole.LIBRARY_CARD, PrintRole.OVERDUE_NOTICE})

#: The roles no layout is offered for, so no printer holds them and each is
#: printed by hand: the overdue notice, a letter on the paper of whatever
#: printer the admin's own computer reaches.
_BY_HAND_ONLY: Final = frozenset({PrintRole.OVERDUE_NOTICE})


# ── Layouts and holders ──


def offers_a_layout(role: PrintRole) -> bool:
    """Whether an admin may lay `role` out, and so give it a printer; a role with none is printed by hand."""
    return role not in _BY_HAND_ONLY


def on_paper(role: PrintRole) -> bool:
    """Whether `role` is laid out on a paper size rather than on a label stock."""
    return role in _ON_PAPER


def layouts(db: Session) -> dict[PrintRole, PrintRoleLayout]:
    """Every role an admin set a layout for."""
    return {PrintRole(row.role): row for row in db.scalars(select(PrintRoleLayout))}


#: Why a layout was not set: the caller turns each into its refusal.
LayoutRefusal = Literal["wrong_kind", "layout_not_offered", "holders_differ"]


@dataclass(frozen=True)
class SlipChoice:
    """How a pickup slip is cut and arranged, and whether every pickup filed queues one (Q110)."""

    format: SlipFormat
    layout: SlipLayout
    automatic: bool = False


def set_layout(
    db: Session, role: PrintRole, admin: User, *, stock: str | None = None, slip: SlipChoice | None = None
) -> PrintRoleLayout | LayoutRefusal:
    """Lay `role` out on `stock` or as `slip`, exactly one of them, or say why not.

    A slip takes a format, whose paper the row stores beside it, and every
    other role a stock. **Card is refused on a strip** and Tail, Flag and Both
    ends on a wider slip, by `slips.layouts_for`, the rule `slips.layout`
    reads too. **A holder loaded with anything else refuses the change**
    rather than being dropped or left holding a role it cannot print: the
    admin moves or removes it first. The stock's name is the caller's to
    check, against the library's stocks.
    """
    if (refused := _layout_refusal(db, role, stock, slip)) is not None:
        return refused
    layout = db.get(PrintRoleLayout, role.value) or PrintRoleLayout(role=role.value)
    _store_layout(layout, stock, slip)
    db.add(layout)
    db.commit()
    logger.info(
        "Admin id %d set the layout of %s",
        admin.id,
        role.value,
        extra=logs.event("print.layout_set", role=role.value),
    )
    return layout


def _slip_paper(slip: SlipChoice | None) -> PaperSize | None:
    return slips.FORMATS[slip.format].paper if slip is not None else None


def _layout_refusal(
    db: Session, role: PrintRole, stock: str | None, slip: SlipChoice | None
) -> LayoutRefusal | None:
    if not offers_a_layout(role) or (slip is not None) != on_paper(role) or (slip is None) == (stock is None):
        return "wrong_kind"
    if slip is not None and slip.layout not in slips.layouts_for(slip.format):
        return "layout_not_offered"
    paper = _slip_paper(slip)
    if any(not _loaded_with(printer, paper, stock) for printer in _holding(db, role)):
        return "holders_differ"
    return None


def _store_layout(layout: PrintRoleLayout, stock: str | None, slip: SlipChoice | None) -> None:
    paper = _slip_paper(slip)
    layout.paper = paper.value if paper is not None else None
    layout.stock = stock
    layout.slip_format = slip.format.value if slip is not None else None
    layout.slip_layout = slip.layout.value if slip is not None else None
    layout.automatic = slip is not None and slip.automatic


def slip_choice(db: Session) -> SlipChoice:
    """How slips are laid out: the admin's choice, else `slips.DEFAULT_FORMAT` in its default layout, off."""
    row = db.get(PrintRoleLayout, PrintRole.PICKUP_SLIP.value)
    if row is None or row.slip_format is None or row.slip_layout is None:
        return SlipChoice(slips.DEFAULT_FORMAT, slips.layouts_for(slips.DEFAULT_FORMAT)[0])
    return SlipChoice(SlipFormat(row.slip_format), SlipLayout(row.slip_layout), row.automatic)


def _holding(db: Session, role: PrintRole) -> list[Printer]:
    return list(
        db.scalars(
            select(Printer)
            .join(RoleHolder, RoleHolder.printer_id == Printer.id)
            .where(RoleHolder.role == role.value)
            .order_by(Printer.id)
        )
    )


def holders(db: Session) -> dict[PrintRole, list[Printer]]:
    """Each role's holders, oldest printer first, in one query."""
    found: dict[PrintRole, list[Printer]] = {role: [] for role in PrintRole}
    rows = db.execute(
        select(RoleHolder.role, Printer)
        .join(Printer, RoleHolder.printer_id == Printer.id)
        .order_by(Printer.id)
    )
    for role, printer in rows.tuples():
        found[PrintRole(role)].append(printer)
    return found


def _loaded_with(printer: Printer, paper: PaperSize | None, stock: str | None) -> bool:
    return printer.paper == (paper.value if paper is not None else None) and printer.stock == stock


#: Why a printer may not receive a role's jobs.
HolderRefusal = Literal["no_layout", "stock_mismatch", "card_needs_an_admin"]


def refusal(db: Session, role: PrintRole, printer: Printer) -> HolderRefusal | None:
    """Why `printer` may not receive `role`'s jobs, or None when it may.

    **The one rule both doors read**: `hold` when an admin assigns the role,
    `claim` on every claim. A role with no layout takes nobody; a printer must
    be loaded with exactly the role's paper or stock; and the card role goes
    only to a printer on a station whose member is an admin, since a card's
    sheet carries the full card number that members never see (Q124).
    """
    layout = db.get(PrintRoleLayout, role.value)
    if layout is None:
        return "no_layout"
    paper = PaperSize(layout.paper) if layout.paper is not None else None
    if not _loaded_with(printer, paper, layout.stock):
        return "stock_mismatch"
    if role in _AN_ADMINS and not _acts_as_an_admin(db, printer):
        return "card_needs_an_admin"
    return None


def _acts_as_an_admin(db: Session, printer: Printer) -> bool:
    station = db.get(Station, printer.station_id)
    if station is None or station.kind != StationKind.STATION:
        return False
    member = db.get(User, station.user_id)
    return member is not None and member.is_admin


def hold(db: Session, role: PrintRole, printer: Printer, admin: User) -> HolderRefusal | None:
    """Make `printer` one of `role`'s holders, or say why not. Holding twice is holding once."""
    refused = refusal(db, role, printer)
    if refused is not None:
        return refused
    held = db.scalar(
        select(RoleHolder).where(RoleHolder.role == role.value, RoleHolder.printer_id == printer.id)
    )
    if held is None:
        db.add(RoleHolder(role=role.value, printer_id=printer.id))
        db.commit()
        logger.info(
            "Admin id %d made printer %d a holder of %s",
            admin.id,
            printer.id,
            role.value,
            extra=logs.event("print.holder_added", role=role.value, printer_id=printer.id),
        )
    return None


def let_go(db: Session, role: PrintRole, printer_id: int, admin: User) -> bool:
    """Take `role` from the printer `printer_id`. False when it did not hold it."""
    gone = cast(
        CursorResult[Any],
        db.execute(
            delete(RoleHolder).where(RoleHolder.role == role.value, RoleHolder.printer_id == printer_id)
        ),
    )
    db.commit()
    if gone.rowcount:
        logger.info(
            "Admin id %d took %s from printer %d",
            admin.id,
            role.value,
            printer_id,
            extra=logs.event("print.holder_removed", role=role.value, printer_id=printer_id),
        )
    return bool(gone.rowcount)


# ── Jobs ──


def enqueue(
    db: Session,
    role: PrintRole,
    at: datetime,
    *,
    pickup_ids: Collection[int] = (),
    book_ids: Collection[int] = (),
    patron_ids: Collection[int] = (),
) -> PrintJob:
    """Queue one job of `role` printing these ids. Flushes; the caller commits.

    Due at once, or waiting for its batch where the role is timed in batches
    (`release` decides when it is due).

    A slip prints pickups, a label copies, and a card and a notice patrons;
    ids of any other kind are a caller's mistake and raise.
    """
    wanted = {
        PrintRole.PICKUP_SLIP: pickup_ids,
        PrintRole.SPINE_LABEL: book_ids,
        PrintRole.ITEM_LABEL: book_ids,
        PrintRole.LIBRARY_CARD: patron_ids,
        PrintRole.OVERDUE_NOTICE: patron_ids,
    }[role]
    if not wanted or len(pickup_ids) + len(book_ids) + len(patron_ids) != len(wanted):
        raise ValueError(f"A {role.value} job prints its own kind of id, at least one")
    state = PrintJobState.WAITING if timings(db)[role].batched else PrintJobState.DUE
    job = PrintJob(role=role.value, state=state.value, queued_at=at)
    db.add(job)
    db.flush()
    db.add_all(
        [PrintJobItem(job_id=job.id, pickup_id=pickup_id) for pickup_id in pickup_ids]
        + [PrintJobItem(job_id=job.id, book_id=book_id) for book_id in book_ids]
        + [PrintJobItem(job_id=job.id, patron_id=patron_id) for patron_id in patron_ids]
    )
    db.flush()
    return job


def slip_filed(db: Session, pickup_id: int, at: datetime) -> None:
    """Queue the slip of a pickup just filed, while the slip's switch is on (Q110). Flushes.

    Every door that files a pickup reaches here through `lending`, so the
    switch has one reader and no door can forget it.
    """
    if slip_choice(db).automatic:
        enqueue(db, PrintRole.PICKUP_SLIP, at, pickup_ids=[pickup_id])


def _live_item() -> ColumnElement[bool]:
    """An item still worth printing: one naming a pickup counts only while the pickup is live.

    A copy's or a patron's item is deleted with what it names, so it is live
    while it exists. A closed pickup keeps its row, and so its item, which is
    why a cancelled pickup leaves its job here rather than at every door that
    closes one.
    """
    return or_(
        PrintJobItem.pickup_id.is_(None),
        lending.pickup_is_open(PrintJobItem.pickup_id),
    )


def _has_a_live_item() -> ColumnElement[bool]:
    return exists().where(PrintJobItem.job_id == PrintJob.id, _live_item())


def _claimable(at: datetime) -> ColumnElement[bool]:
    """Due, or claimed under a lease that has run out by `at`."""
    return or_(
        PrintJob.state == PrintJobState.DUE.value,
        and_(PrintJob.state == PrintJobState.CLAIMED.value, PrintJob.lease_until <= at),
    )


def claim(db: Session, printer: Printer, at: datetime) -> PrintJob | None:
    """The oldest job `printer` may receive, claimed for it until `at` plus `LEASE`; None when there is none.

    **One claim wins by a conditional update**: the job moves only while it is
    still claimable, so of two holders racing for it exactly one sees a row
    change, and the other tries the next job. A job whose lease ran out is
    claimable again, so a holder gone offline mid job loses it to the next
    (Q123). **A job naming a copy the station's Shelf does not hold is left to
    another holder** (`_printable`), so no label of another member's private
    copy prints where it should not. Commits.
    """
    roles = _roles_to_claim(db, printer)
    if not roles:
        return None
    due, lapsed = _due_jobs(db, roles, at)
    printable = _printable(db, _member_of(db, printer), due)
    for job_id in [job_id for job_id in due if job_id in printable][:CLAIM_TRIES]:
        if _take(db, printer, job_id, lapsed.get(job_id), at):
            return db.get(PrintJob, job_id)
    return None


def _roles_to_claim(db: Session, printer: Printer) -> list[PrintRole]:
    """The roles `printer` holds and may print now, in `PrintRole` order."""
    held = _roles_held(db, printer)
    return [role for role in PrintRole if role.value in held and refusal(db, role, printer) is None]


def _due_jobs(db: Session, roles: list[PrintRole], at: datetime) -> tuple[list[int], dict[int, str]]:
    """The claimable jobs of `roles`, oldest first, and the role of each whose lease lapsed.

    A claimed job is claimable only once its lease ran out: the role of each
    such is kept, so the claim that takes one counts the lapse (DEV5).
    """
    lapsed: dict[int, str] = {}
    due: list[int] = []
    for job_id, job_role, state in db.execute(
        select(PrintJob.id, PrintJob.role, PrintJob.state)
        .where(PrintJob.role.in_([role.value for role in roles]), _claimable(at), _has_a_live_item())
        .order_by(PrintJob.queued_at, PrintJob.id)
    ):
        due.append(job_id)
        if state == PrintJobState.CLAIMED.value:
            lapsed[job_id] = str(job_role)
    return due, lapsed


def _take(db: Session, printer: Printer, job_id: int, lapsed_role: str | None, at: datetime) -> bool:
    """Claim `job_id` for `printer` while it is still claimable; whether this claim won.

    The update is conditional, so of two holders racing exactly one sees a row
    change. A won claim on a lapsed lease counts the lapse in the same commit.
    Commits either way.
    """
    taken = cast(
        CursorResult[Any],
        db.execute(
            update(PrintJob)
            .where(PrintJob.id == job_id, _claimable(at))
            .values(
                state=PrintJobState.CLAIMED.value,
                claimed_by_printer_id=printer.id,
                lease_until=at + LEASE,
            )
            .execution_options(synchronize_session=False)
        ),
    )
    won = taken.rowcount == 1
    if won and lapsed_role is not None:
        _count_lapsed(db, job_id, lapsed_role, at)
    db.commit()
    return won


def _count_lapsed(db: Session, job_id: int, role: str, at: datetime) -> None:
    """Count the lapse of the lease a claim just took a job from (DEV5),
    leaving it out or restricted as `_count_sent` does. Does not commit."""
    restricted = _how_each_counts(db, [job_id])[job_id]
    if restricted is not None:
        tallies.count(db, tallies.Measure.PRINT_LAPSED, at, tallies.Dims(detail=role), restricted=restricted)


def _roles_held(db: Session, printer: Printer) -> set[str]:
    return set(db.scalars(select(RoleHolder.role).where(RoleHolder.printer_id == printer.id)))


def acknowledge(db: Session, job_id: int, printer: Printer, at: datetime) -> bool:
    """Mark the job `printer` claimed as sent. False once its lease has run out.

    A holder whose lease lapsed may have lost the job to another, so its late
    word is refused rather than closing a job somebody else is printing.
    """
    sent = (
        db.execute(
            update(PrintJob)
            .where(
                PrintJob.id == job_id,
                PrintJob.state == PrintJobState.CLAIMED.value,
                PrintJob.claimed_by_printer_id == printer.id,
                PrintJob.lease_until > at,
            )
            .values(state=PrintJobState.SENT.value, sent_at=at)
            .returning(PrintJob.id, PrintJob.role, PrintJob.queued_at, PrintJob.lease_until)
            .execution_options(synchronize_session=False)
        )
        .tuples()
        .all()
    )
    _count_sent(db, sent, at, by_hand=False)
    db.commit()
    return bool(sent)


def roles_for(viewer: User) -> tuple[PrintRole, ...]:
    """The roles whose jobs `viewer` may print by hand: every one, the card and notice for an admin alone."""
    return tuple(role for role in PrintRole if role not in _AN_ADMINS or viewer.is_admin)


@dataclass(frozen=True)
class Waiting:
    """One job a member may print by hand, and how many of its items still print."""

    job: PrintJob
    items: int


def waiting_for(db: Session, viewer: User) -> list[Waiting]:
    """The unsent jobs `viewer` may print by hand, oldest first, each with what is left in it.

    A job whose every item dropped out is left off, and so is one naming a copy
    the viewer's Shelf does not hold (`_printable`): marking it printed would
    close another member's private copy's label unprinted, and listing it would
    tell a member how many such copies it carries.
    """
    jobs = list(
        db.scalars(
            select(PrintJob)
            .where(
                PrintJob.role.in_([role.value for role in roles_for(viewer)]),
                PrintJob.state != PrintJobState.SENT.value,
            )
            .order_by(PrintJob.queued_at, PrintJob.id)
        )
    )
    counted = _items_of(db, viewer.id, [job.id for job in jobs])
    return [Waiting(job, counted[job.id].live) for job in jobs if counted[job.id].printable]


class _Items(NamedTuple):
    """How many of a job's items are live, and how many of those the viewer may print."""

    live: int
    seen: int

    @property
    def printable(self) -> bool:
        """Something is left, and the viewer may print every copy of it."""
        return 0 < self.live == self.seen


def _items_of(db: Session, viewer_id: int | None, job_ids: Sequence[int]) -> dict[int, _Items]:
    """Each job's live items, and how many of them `viewer_id` may print. Two queries.

    **The one predicate every door of a viewer's reads**: the listing, route
    (a)'s mark, the slips PDF and its mark all go through `waiting_for`, so
    a job outside it is absent at each of them alike. A patron's item is
    anyone's the role reaches; a copy's only if the viewer's Shelf holds it,
    and nobody's where there is no viewer. **A pickup's item is its copy's**
    for a viewer: counted as anyone's, a slip of another member's private copy
    would be listed to a member, its PDF refused with a 409 that says the copy
    exists, and route (a) could mark it printed, lost unprinted. With no
    viewer (a Lectern) a pickup's item is anyone's the role reaches.
    """
    if not job_ids:
        return {}
    items = _item_copies(db, job_ids, through_pickups=viewer_id is not None)
    book_ids = {book_id for _, book_id in items if book_id is not None}
    seen: set[int] = set()
    if book_ids and viewer_id is not None:
        seen = {book.id for book in Shelf.seen_by(db, viewer_id).where(Book.id.in_(book_ids)).all()}
    live = dict.fromkeys(job_ids, 0)
    shown = dict.fromkeys(job_ids, 0)
    for job_id, book_id in items:
        live[job_id] += 1
        shown[job_id] += book_id is None or book_id in seen
    return {job_id: _Items(live[job_id], shown[job_id]) for job_id in job_ids}


def _item_copies(
    db: Session, job_ids: Collection[int], *, through_pickups: bool
) -> list[tuple[int, int | None]]:
    """Each live item of these jobs, by its job, with the copy it names: its
    own, or with `through_pickups` its pickup's where it names a pickup."""
    # Aliased so `_live_item`'s EXISTS over `Pickup` stays its own subquery
    # rather than correlating to this join.
    pickup = aliased(Pickup)
    copy = func.coalesce(PrintJobItem.book_id, pickup.book_id) if through_pickups else PrintJobItem.book_id
    rows = db.execute(
        select(PrintJobItem.job_id, copy)
        .outerjoin(pickup, pickup.id == PrintJobItem.pickup_id)
        .where(PrintJobItem.job_id.in_(job_ids), _live_item())
    ).tuples()
    return list(rows)


def _how_each_counts(db: Session, job_ids: Collection[int]) -> dict[int, bool | None]:
    """How each job counts in DEV5: None where it holds a private copy, which
    counts nowhere (design principle 2); True where it holds a copy the
    public Shelf leaves out otherwise, one on a restricted shelf, so it
    counts under `restricted`; False for the rest.

    A job holds several copies, so `tallies.count` cannot decide from one. A
    copy trashed since its job was queued also reads as restricted, which
    leaves the job out of a member's figure rather than in.
    """
    items = _item_copies(db, job_ids, through_pickups=True)
    copies = {book_id for _, book_id in items if book_id is not None}
    standing: dict[int, bool | None] = dict.fromkeys(job_ids, False)
    if not copies:
        return standing
    private = private_among(db, copies)
    public = {book.id for book in Shelf.seen_by_the_public(db).where(Book.id.in_(copies)).all()}
    for job_id, book_id in items:
        if book_id in private:
            standing[job_id] = None
        elif standing[job_id] is False and book_id is not None and book_id not in public:
            standing[job_id] = True
    return standing


def _count_sent(
    db: Session, sent: Sequence[tuple[int, str, datetime, datetime | None]], at: datetime, *, by_hand: bool
) -> None:
    """Count each job just sent (DEV5), and a lapse where a printer's lease on
    it had run out by `at`. Does not commit."""
    standing = _how_each_counts(db, [job_id for job_id, *_ in sent])
    for job_id, role, queued_at, lease_until in sent:
        restricted = standing[job_id]
        if restricted is not None:
            lapsed = lease_until is not None and lease_until <= at
            tallies.count_printed(
                db, str(role), queued_at, at, by_hand=by_hand, lapsed=lapsed, restricted=restricted
            )


def _printable(db: Session, viewer_id: int | None, job_ids: Sequence[int]) -> set[int]:
    """The jobs among `job_ids` that `viewer_id` may print: every live copy in them is on their Shelf."""
    return {job_id for job_id, items in _items_of(db, viewer_id, job_ids).items() if items.printable}


def _member_of(db: Session, printer: Printer) -> int | None:
    """The member `printer`'s station acts as, whose Shelf says which copies it prints; None at a Lectern."""
    station = db.get(Station, printer.station_id)
    if station is None or station.kind != StationKind.STATION:
        return None
    return station.user_id


def printed_by_hand(
    db: Session, viewer: User, job_id: int, at: datetime, lettered: Collection[int] = ()
) -> bool:
    """Mark a job `viewer` may print by hand as sent (route (a)). False for one they may not see.

    Sent whatever its claim: the member holds the paper, and a duplicate slip
    is harmless where a lost one is not. A job already sent stays as it was.

    **An overdue notice job logs a letter to each patron in `lettered`** in
    their message log (ticket 891, owner Q353, every mail logged), at the mark
    rather than at the queue: the mark is the admin saying the paper is out,
    and a letter nobody printed is not one a desk member should tell a patron
    about. `lettered` is the patrons the job's letters were drawn for, which
    the caller reads from the loans (`notifications.lettered_patrons`), since
    this layer reads none.
    """
    job = next((waiting.job for waiting in waiting_for(db, viewer) if waiting.job.id == job_id), None)
    if job is None:
        return False
    if job.role == PrintRole.OVERDUE_NOTICE.value:
        patrons.log_messages(db, lettered, PatronMessageKind.OVERDUE_LETTER, at)
    _sent(db, [job_id], at)
    return True


def slips_printed_by_hand(
    db: Session, viewer: User, job_ids: Collection[int], until_caption: str, library: str, at: datetime
) -> bool:
    """Mark sent each slip job the PDF of these arguments printed whole. False where `viewer` may print none.

    The member's one confirmation after a slips PDF came out (Q7's mark on
    confirm), so a second press of Print slips does not print them again.
    **The same run `slip_plan` draws** (`_slip_run`), so a job with a slip the
    PDF left out (a slip `slips.layout` refused, a pickup with no code) stays
    listed rather than lost unprinted.
    """
    run = _slip_run(db, viewer, job_ids, until_caption, library)
    if run is None:
        return False
    if run.printed:
        _sent(db, run.printed, at)
    return True


def _sent(db: Session, job_ids: Collection[int], at: datetime) -> None:
    """Mark these jobs sent at `at`; one already sent stays as it was. Commits.

    Counted by hand (DEV5), each job once, since only the update that sends
    it returns it. A job taken by hand from a printer whose lease ran out
    counts that lapse too.
    """
    sent = (
        db.execute(
            update(PrintJob)
            .where(PrintJob.id.in_(job_ids), PrintJob.state != PrintJobState.SENT.value)
            .values(state=PrintJobState.SENT.value, sent_at=at)
            .returning(PrintJob.id, PrintJob.role, PrintJob.queued_at, PrintJob.lease_until)
            .execution_options(synchronize_session=False)
        )
        .tuples()
        .all()
    )
    _count_sent(db, sent, at, by_hand=True)
    db.commit()


# ── Automatic jobs (Q128) ──


#: The labels a copy given its accession number queues: one of each, since a
#: library often loads the two on different stocks.
_AT_ACCESSION: Final = (PrintRole.SPINE_LABEL, PrintRole.ITEM_LABEL)


#: Where `queue_labels` keeps the jobs it opened, with the transaction it opened them in.
_GATHERED: Final = "printing.labels_at_accession"


def queue_labels(db: Session, book_ids: Collection[int], at: datetime) -> None:
    """Queue a spine and an item label for copies just given their accession numbers. Flushes.

    Only while the admin's switch is on (owner, Q128), and nothing for no
    copies. **The caller passes a copy only when `Book.take_accession` said it
    numbered it**, which it says once in a copy's life, so a copy queues its
    labels once however often a door numbers it again.

    **One job per label for each transaction**: a door numbering copy after
    copy, as a bulk ownership change or an OPDS import does, adds each to the
    jobs its first copy opened. A job per copy would print a sheet per copy on
    sheet stock. A commit starts afresh, since a committed job may already be
    claimed; so does a savepoint rolled back over the jobs.
    """
    if not book_ids or not settings_store.get_bool(db, SettingKey.PRINT_LABELS_AT_ACCESSION):
        return
    opened = _opened_in_this_transaction(db)
    for role in _AT_ACCESSION:
        job = opened.get(role)
        if job is None:
            opened[role] = enqueue(db, role, at, book_ids=book_ids)
        else:
            db.add_all([PrintJobItem(job_id=job.id, book_id=book_id) for book_id in book_ids])
            db.flush()


def _opened_in_this_transaction(db: Session) -> dict[PrintRole, PrintJob]:
    """The automatic label jobs `queue_labels` opened in `db`'s current transaction, by role.

    Kept in `Session.info` beside the transaction, so a commit or a rollback,
    which begins another, leaves the old jobs behind. A job a rolled back
    savepoint took with it is no longer persistent, and is dropped.
    """
    transaction = db.get_transaction()
    held = db.info.get(_GATHERED)
    if held is None or held[0] is not transaction:
        held = (transaction, {})
        db.info[_GATHERED] = held
    jobs: dict[PrintRole, PrintJob] = held[1]
    for role, job in list(jobs.items()):
        if not inspect(job).persistent:
            del jobs[role]
    return jobs


def queue_card(db: Session, patron_ids: Collection[int], at: datetime) -> None:
    """Queue one job of library cards for patrons just issued a card number. Flushes.

    Only while the admin's switch is on (owner, Q128). Issued means drawn by
    `patrons.issue_card_number`, at registration, as a replacement or by an
    import (`patron_import`): a number typed is a card the patron already holds.
    """
    if settings_store.get_bool(db, SettingKey.PRINT_CARD_AT_ISSUE):
        enqueue(db, PrintRole.LIBRARY_CARD, at, patron_ids=patron_ids)


def queue_notices(db: Session, patron_ids: Collection[int], at: datetime) -> set[int] | None:
    """Queue one printed overdue notice job for these patrons: the ones it named, None if none is covered.

    The patron overdue notice's way to a patron it has no email address for
    (ticket 876), while the admin's switch is on: off, it covers nobody and the
    run reports them as `NO_ADDRESS`. **A patron already named by an unsent
    notice job is covered and not named again**, so a notice nobody printed
    for a month is one notice on the desk rather than one per run. The job
    holds the patron alone: what the notice says is read when it prints
    (`notifications.notice_letters`), so a book returned meanwhile drops out.
    **Only the patrons it named are returned**: a covered patron's new loan
    is left for the run after that notice is marked printed, since the letter
    already drawn may not name it. Flushes.
    """
    if not patron_ids or not settings_store.get_bool(db, SettingKey.PRINT_OVERDUE_NOTICES):
        return None
    waiting = set(
        db.scalars(
            select(PrintJobItem.patron_id)
            .join(PrintJob, PrintJob.id == PrintJobItem.job_id)
            .where(
                PrintJob.role == PrintRole.OVERDUE_NOTICE.value,
                PrintJob.state != PrintJobState.SENT.value,
                PrintJobItem.patron_id.in_(patron_ids),
            )
        )
    )
    fresh = sorted(set(patron_ids) - waiting)
    if fresh:
        enqueue(db, PrintRole.OVERDUE_NOTICE, at, patron_ids=fresh)
    return set(fresh)


def send(db: Session, viewer: User, role: PrintRole, ids: Collection[int], at: datetime) -> Waiting | None:
    """Queue one job of a label or the card `role` for the ids `viewer` may send. Commits.

    The job and how many ids it names; None when none is left.

    *Send to the label printer* (Q128). **A copy is kept only where a label door
    would print one**: on the viewer's Shelf, owned, and numbered for an item label,
    the predicate of `POST /api/labels/printed`. Every other copy, and a patron
    who does not exist, is left out unsaid, so a job never names another member's
    private copy or a copy no plan would print. Whether `viewer` may send `role`
    at all is `roles_for`'s, which the caller asks first.
    """
    cards = role is _CARDS
    if cards:
        kept = set(db.scalars(select(Patron.id).where(Patron.id.in_(ids))))
    else:
        kept = {book.id for book in _labelled(db, viewer, role, ids)}
    if not kept:
        return None
    job = enqueue(db, role, at, patron_ids=kept if cards else (), book_ids=() if cards else kept)
    db.commit()
    return Waiting(job, len(kept))


def _labelled(db: Session, viewer: User, role: PrintRole, ids: Collection[int]) -> list[Book]:
    """The copies among `ids` a label door would print a `role` label for, as `viewer` sees them.

    Owned, since a wanted, withdrawn or lost copy is not on a shelf
    (`LabelRefusal`), and numbered for an item label, since printing never
    mints. A spine's call number is the scheme's, and a job names no scheme.
    """
    shelf = Shelf.seen_by(db, viewer.id).where(Book.id.in_(ids), Book.ownership == OwnershipStatus.OWNED)
    if role is PrintRole.ITEM_LABEL:
        shelf = shelf.where(Book.accession.is_not(None))
    return shelf.all()


def resolve_merge(db: Session, keeper_id: int, loser_ids: Sequence[int]) -> None:
    """Move the merged copies' items to `keeper_id`, leaving one per job. The merge commits.

    A job naming the survivor and a copy merged into it, or two such copies,
    would otherwise name the survivor twice and print its label twice. The
    survivor's own item is the one kept. Assigned and deleted object by object,
    as `folding._moves_wholesale` does, so the session is not left stale.
    """
    named: set[int] = set()
    for item in db.scalars(
        select(PrintJobItem)
        .where(PrintJobItem.book_id.in_([keeper_id, *loser_ids]))
        .order_by(PrintJobItem.book_id != keeper_id, PrintJobItem.id)
    ).all():
        if item.job_id in named:
            db.delete(item)
        else:
            named.add(item.job_id)
            item.book_id = keeper_id


def purge(db: Session, now: datetime) -> None:
    """Delete each job sent `KEPT_AFTER_SENT` ago, and each whose every item dropped out. Flushes.

    On the overdue ticker's beat, beside the other purges. A job left with no
    live item prints nothing and would hold a closed pickup's id for nothing.
    """
    db.execute(
        delete(PrintJob)
        .where(
            or_(
                and_(PrintJob.state == PrintJobState.SENT.value, PrintJob.sent_at <= now - KEPT_AFTER_SENT),
                not_(_has_a_live_item()),
            )
        )
        .execution_options(synchronize_session=False)
    )
    db.flush()


def waiting_counts(db: Session) -> dict[PrintRole, int]:
    """How many unsent jobs with something left to print each role has, for the settings."""
    found = dict.fromkeys(PrintRole, 0)
    rows = db.execute(
        select(PrintJob.role, func.count())
        .where(PrintJob.state != PrintJobState.SENT.value, _has_a_live_item())
        .group_by(PrintJob.role)
    ).tuples()
    for role, count in rows:
        found[PrintRole(role)] = count
    return found


# ── Notices ──


def notice_patrons(db: Session, viewer: User, job_ids: Collection[int]) -> list[int] | None:
    """The patrons these notice jobs name, in queue order and each once; None where `viewer` may print none.

    **Only notice jobs `viewer` may print by hand** (`waiting_for`), which is
    an admin's alone (`roles_for`). Marks nothing: the admin says the paper is
    out with route (a)'s mark, as for every other job printed by hand.
    """
    wanted = set(job_ids)
    jobs = [
        waiting.job.id
        for waiting in waiting_for(db, viewer)
        if waiting.job.id in wanted and waiting.job.role == PrintRole.OVERDUE_NOTICE.value
    ]
    if not jobs:
        return None
    return _named_patrons(db, jobs)


def _named_patrons(db: Session, job_ids: Collection[int]) -> list[int]:
    """The patrons these jobs name, in queue order and each once: the letters' order and their log's."""
    rows = db.scalars(
        select(PrintJobItem.patron_id)
        .join(PrintJob, PrintJob.id == PrintJobItem.job_id)
        .where(PrintJobItem.job_id.in_(job_ids), PrintJobItem.patron_id.is_not(None))
        .order_by(PrintJob.queued_at, PrintJob.id, PrintJobItem.id)
    )
    return list(dict.fromkeys(patron_id for patron_id in rows if patron_id is not None))


# ── Slips ──


def slip_plan(
    db: Session, viewer: User, job_ids: Collection[int], until_caption: str, library: str
) -> slips.Plan | None:
    """These slip jobs' slips, laid out as the admin chose; None where `viewer` may print none.

    **Only jobs `viewer` may print by hand** (`waiting_for`), and of those
    only live pickups on copies their Shelf holds (`lending.slip_rows`), so
    no slip names a copy they may not see. A job is not marked printed here:
    the member says so once the paper is out (`slips_printed_by_hand`). The ready
    until line is `until_caption` and the library's date in ISO 8601.
    """
    run = _slip_run(db, viewer, job_ids, until_caption, library)
    return None if run is None else run.plan


@dataclass(frozen=True, slots=True)
class _SlipRun:
    """One slips PDF's plan, and the jobs whose every live pickup it placed."""

    plan: slips.Plan
    printed: list[int]


def _slip_run(
    db: Session, viewer: User, job_ids: Collection[int], until_caption: str, library: str
) -> _SlipRun | None:
    """What a slips PDF of these arguments draws, and so which jobs it printed whole.

    The one selection both the PDF and its mark read: were they two, a slip
    the PDF drops would be marked printed and leave the queue unprinted.
    """
    mine = _slip_jobs(db, viewer, job_ids)
    if not mine:
        return None
    pickups_of: dict[int, set[int]] = {job_id: set() for job_id in mine}
    items = select(PrintJobItem.job_id, PrintJobItem.pickup_id).where(
        PrintJobItem.job_id.in_(mine), _live_item()
    )
    for job_id, pickup_id in db.execute(items).tuples():
        if pickup_id is not None:
            pickups_of[job_id].add(pickup_id)
    rows = lending.slip_rows(Shelf.seen_by(db, viewer.id), set().union(*pickups_of.values()))
    zone = fees.zone(db) or fees.server_zone()
    choice = slip_choice(db)
    # A null code is only reachable through a hand edited restore archive
    # (the column is nullable in the schema alone); skipped rather than drawn,
    # since `Slip.code` is text and one such row would fail the whole PDF.
    made = [_slip(row, until_caption, zone, library) for row in rows if row.pickup.code is not None]
    # Filed by the name the slip prints (Q117): `slip_rows` sorts a typed name
    # by its first word, which a slip no longer prints. A stable sort, so the
    # stack order stays the tie break.
    made.sort(key=lambda slip: (fold_patron_name(slip.surname), fold_patron_name(slip.initial or "")))
    plan = slips.layout(made, choice.format, choice.layout)
    placed = {slip.pickup_id for slip in plan.placed}
    printed = [job_id for job_id in mine if pickups_of[job_id] and pickups_of[job_id] <= placed]
    return _SlipRun(plan, printed)


def _slip_jobs(db: Session, viewer: User, job_ids: Collection[int]) -> list[int]:
    """The slip jobs among `job_ids` that `viewer` may print by hand (`waiting_for`)."""
    wanted = set(job_ids)
    return [
        waiting.job.id
        for waiting in waiting_for(db, viewer)
        if waiting.job.id in wanted and waiting.job.role == PrintRole.PICKUP_SLIP.value
    ]


def _slip(row: lending.InboxRow, until_caption: str, zone: ZoneInfo, library: str) -> slips.Slip:
    """One pickup's slip: never an address, an email, a phone or a whole card number (Q113)."""
    pickup, patron = row.pickup, row.patron
    expires_at = pickup.expires_at
    ready_until = (
        f"{until_caption} {fees.local_date(expires_at, zone).isoformat()}".strip()
        if expires_at is not None
        else None
    )
    surname, initial = _slip_name(row)
    return slips.Slip(
        pickup_id=pickup.id,
        title=row.title,
        author=row.author,
        accession=row.accession,
        collection=row.collection,
        shelf=row.location,
        surname=surname,
        initial=initial,
        card_last_four=patron.card_number[-patrons.CARD_TAIL :] if patron is not None else None,
        code=pickup.code,
        ready_until=ready_until,
        library=library,
    )


def _slip_name(row: lending.InboxRow) -> tuple[str, str | None]:
    """The surname and given initial a slip prints for its borrower (Q113).

    A typed name is split by the patrons' own rule (`split_name`), so its
    given names shrink to an initial as a patron's do. A member has no name
    but its username, so the slip prints that up to any `@`: under LDAP or
    the proxy door it may be an email address, and an address never reaches
    paper.
    """
    patron, typed = row.patron, row.pickup.loaned_to_name
    if patron is not None:
        surname, given = patron.surname, patron.given_names
    elif typed:
        surname, given = split_name(typed)
    else:
        surname, given = (row.username or "").partition("@")[0], None
    return surname, given[:1] if given else None


# ── Timing (second design section 4, Q123, Q127) ──

#: How many items one sheet of a role's layout places, given the layout or
#: None before one is chosen. Handed in by `routers.printing.release_due`,
#: since the library's own stocks are read by `routers.labels`, which this
#: module may not import.
PerSheet = Callable[[Session, PrintRole, PrintRoleLayout | None], int]


def timings(db: Session) -> dict[PrintRole, PrintTiming]:
    """Each role's timing; a role left out, or one no longer passing the schema, reads as the defaults."""
    stored = settings_store.get_json(db, SettingKey.PRINT_TIMING)
    found: dict[PrintRole, PrintTiming] = {}
    for role in PrintRole:
        try:
            found[role] = PrintTiming.model_validate(stored.get(role.value, {}))
        except ValueError:
            found[role] = PrintTiming()
    return found


def set_timing(db: Session, role: PrintRole, timing: PrintTiming, admin: User) -> None:
    """Time `role`'s jobs by `timing`. Commits.

    A job already waiting is judged by the new timing on the next tick, so
    turning batches off releases it within a minute.
    """
    stored = {each.value: rule.model_dump() for each, rule in timings(db).items()}
    stored[role.value] = timing.model_dump()
    settings_store.set_json(db, SettingKey.PRINT_TIMING, stored)
    logger.info(
        "Admin id %d set the timing of %s",
        admin.id,
        role.value,
        extra=logs.event("print.timing_set", role=role.value, batched=timing.batched),
    )


def open_at(hours: OpeningHours | None, zone: tzinfo | None, at: datetime) -> bool:
    """Whether the library is open at `at`, naive UTC, read on its own clock in `zone`.

    **Open where no hours or no zone are set**, so the open wait applies
    (second design section 4): without a zone no wall clock can be read.
    """
    if hours is None or zone is None:
        return True
    return hours.open_at(at.replace(tzinfo=UTC).astimezone(zone))


def due(
    waiting: int,
    oldest: datetime,
    now: datetime,
    rule: PrintTiming,
    per_sheet: int,
    hours: OpeningHours | None,
    zone: tzinfo | None,
) -> bool:
    """Whether a role's `waiting` items, the oldest queued at `oldest`, are due at `now`.

    **Always at once on a layout placing one per sheet** (Q111): a batch of
    whole sheets saves nothing there. Otherwise due once the items fill
    `rule.sheets` sheets, or once the oldest has waited the wait that applies
    **now**: the open wait while the library is open (`open_at`), the closed
    wait while it is closed.
    """
    if not rule.batched or per_sheet <= 1 or waiting >= rule.sheets * per_sheet:
        return True
    if open_at(hours, zone, now):
        return now - oldest >= timedelta(minutes=rule.wait_open_minutes)
    return now - oldest >= timedelta(hours=rule.wait_closed_hours)


def release(db: Session, now: datetime, per_sheet: PerSheet) -> None:
    """Release each role's waiting jobs that are due at `now` (`due`). Commits.

    **A batch becomes one job**: the waiting jobs' items move to the oldest,
    which keeps its place in the queue, so a holder claims the whole batch at
    once and its sheets are laid out together; a job naming a copy outside the
    public's Shelf is released as it is (`_shared`). On a one per sheet
    layout, or with batches off, each job is released as it is.

    Run each minute by the print ticker and by the cron deployment's prune,
    both through `routers.printing.release_due`.
    """
    waiting: dict[PrintRole, list[PrintJob]] = {}
    for job in db.scalars(
        select(PrintJob)
        .where(PrintJob.state == PrintJobState.WAITING.value)
        .order_by(PrintJob.queued_at, PrintJob.id)
    ):
        waiting.setdefault(PrintRole(job.role), []).append(job)
    if not waiting:
        return
    rules, laid_out = timings(db), layouts(db)
    hours, zone = fees.stored_hours(db), fees.zone(db)
    for role, jobs in waiting.items():
        places = per_sheet(db, role, laid_out.get(role))
        items = sum(counted.live for counted in _items_of(db, None, [job.id for job in jobs]).values())
        if due(items, jobs[0].queued_at, now, rules[role], places, hours, zone):
            _release(db, jobs, batched=rules[role].batched and places > 1)
    db.commit()


def _release(db: Session, jobs: list[PrintJob], *, batched: bool) -> None:
    """Mark `jobs` due, oldest first; where they are a batch, those every member may print as one job.

    **Each job moves only while it still waits**, by a conditional update, so a
    job printed by hand since `release` read it stays printed, and is neither
    merged nor printed twice. The merge then runs over the jobs this pass moved
    alone (`_merge`).
    """
    released = [job.id for job in jobs if _due_now(db, job.id)]
    if batched:
        _merge(db, _shared(db, released))


def _due_now(db: Session, job_id: int) -> bool:
    """Move the job `job_id` from waiting to due; False where it no longer waits."""
    moved = cast(
        CursorResult[Any],
        db.execute(
            update(PrintJob)
            .where(PrintJob.id == job_id, PrintJob.state == PrintJobState.WAITING.value)
            .values(state=PrintJobState.DUE.value)
            .execution_options(synchronize_session=False)
        ),
    )
    return moved.rowcount == 1


def _shared(db: Session, job_ids: Sequence[int]) -> list[int]:
    """The jobs among `job_ids`, in their order, naming no copy outside the public's Shelf.

    **A merged job prints only where every copy in it is on the printing
    member's Shelf** (`_printable`). Two jobs naming two members' private
    copies, merged, would make one job neither member, nor either's station,
    could print; separately each prints. A public copy is on every member's
    Shelf, so jobs naming only public copies, or none (a slip, a card), merge
    without narrowing who prints them. A job naming any other copy is left as
    it is.
    """
    books = db.execute(
        select(PrintJobItem.job_id, PrintJobItem.book_id).where(
            PrintJobItem.job_id.in_(job_ids), PrintJobItem.book_id.is_not(None)
        )
    ).tuples()
    named = list(books)
    public = {
        book.id
        for book in Shelf.seen_by_the_public(db).where(Book.id.in_({book_id for _, book_id in named})).all()
    }
    apart = {job_id for job_id, book_id in named if book_id not in public}
    return [job_id for job_id in job_ids if job_id not in apart]


def _merge(db: Session, job_ids: Sequence[int]) -> None:
    """Move the items of every job in `job_ids` but the first into the first, and delete the rest."""
    if len(job_ids) < 2:
        return
    keeper, merged = job_ids[0], job_ids[1:]
    db.execute(
        update(PrintJobItem)
        .where(PrintJobItem.job_id.in_(merged))
        .values(job_id=keeper)
        .execution_options(synchronize_session=False)
    )
    db.execute(
        delete(PrintJob)
        .where(PrintJob.id.in_(merged), PrintJob.state == PrintJobState.DUE.value)
        .execution_options(synchronize_session=False)
    )


# ── The outage count (Q123) ──


def stranded(db: Session, at: datetime, online: Collection[PrintRole]) -> dict[int, int]:
    """Each job a holder would claim at `at` were one online, in a role held where none is: its live items.

    `online` is the roles at least one holder could claim for now
    (`routers.printing.online_roles`). **A role nobody holds is left out**:
    its jobs are printed by hand (route (a)) by the library's own choice, so
    their waiting is no outage. A job held for its batch is left out too, since
    no holder would take it yet. The one definition of "no printer online",
    read by the outage line and by the queue's count.
    """
    held = set(db.scalars(select(RoleHolder.role).distinct()))
    roles = [role for role in held if PrintRole(role) not in online]
    if not roles:
        return {}
    rows = db.execute(
        select(PrintJobItem.job_id, func.count())
        .join(PrintJob, PrintJob.id == PrintJobItem.job_id)
        .where(PrintJob.role.in_(roles), _claimable(at), _live_item())
        .group_by(PrintJobItem.job_id)
    ).tuples()
    return dict(rows.all())
