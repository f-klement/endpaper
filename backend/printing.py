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
`print_job_items`, apart from the cascades the schema declares and a restore.
"""

import logging
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final, Literal, NamedTuple, cast

from sqlalchemy import CursorResult, and_, delete, exists, func, not_, or_, select, update
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

import lending
import logs
from enums import PaperSize, PrintJobState, PrintRole, StationKind
from models import (
    Book,
    Printer,
    PrintJob,
    PrintJobItem,
    PrintRoleLayout,
    RoleHolder,
    Station,
    User,
)
from shelf import Shelf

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


# ── Layouts and holders ──


def on_paper(role: PrintRole) -> bool:
    """Whether `role` is laid out on a paper size rather than on a label stock."""
    return role in _ON_PAPER


def layouts(db: Session) -> dict[PrintRole, PrintRoleLayout]:
    """Every role an admin set a layout for."""
    return {PrintRole(row.role): row for row in db.scalars(select(PrintRoleLayout))}


#: Why a layout was not set: the caller turns each into its refusal.
LayoutRefusal = Literal["wrong_kind", "holders_differ"]


def set_layout(
    db: Session, role: PrintRole, paper: PaperSize | None, stock: str | None, admin: User
) -> PrintRoleLayout | LayoutRefusal:
    """Lay `role` out on `paper` or on `stock`, exactly one of them, or say why not.

    A slip takes a paper size and every other role a stock. **A holder loaded
    with anything else refuses the change** rather than being dropped or left
    holding a role it cannot print: the admin moves or removes it first. The
    stock's name is the caller's to check, against the library's stocks.
    """
    if (paper is not None) != on_paper(role):
        return "wrong_kind"
    if any(not _loaded_with(printer, paper, stock) for printer in _holding(db, role)):
        return "holders_differ"
    layout = db.get(PrintRoleLayout, role.value) or PrintRoleLayout(role=role.value)
    layout.paper = paper.value if paper is not None else None
    layout.stock = stock
    db.add(layout)
    db.commit()
    logger.info(
        "Admin id %d set the layout of %s",
        admin.id,
        role.value,
        extra=logs.event("print.layout_set", role=role.value),
    )
    return layout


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
    if role is _CARDS and not _acts_as_an_admin(db, printer):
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
    """Queue one job of `role` printing these ids, due at once. Flushes; the caller commits.

    A slip prints pickups, a label copies and a card patrons; ids of any other
    kind are a caller's mistake and raise.
    """
    wanted = {
        PrintRole.PICKUP_SLIP: pickup_ids,
        PrintRole.SPINE_LABEL: book_ids,
        PrintRole.ITEM_LABEL: book_ids,
        PrintRole.LIBRARY_CARD: patron_ids,
    }[role]
    if not wanted or len(pickup_ids) + len(book_ids) + len(patron_ids) != len(wanted):
        raise ValueError(f"A {role.value} job prints its own kind of id, at least one")
    job = PrintJob(role=role.value, state=PrintJobState.DUE.value, queued_at=at)
    db.add(job)
    db.flush()
    db.add_all(
        [PrintJobItem(job_id=job.id, pickup_id=pickup_id) for pickup_id in pickup_ids]
        + [PrintJobItem(job_id=job.id, book_id=book_id) for book_id in book_ids]
        + [PrintJobItem(job_id=job.id, patron_id=patron_id) for patron_id in patron_ids]
    )
    db.flush()
    return job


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
    roles = [
        role
        for role in PrintRole
        if role.value in _roles_held(db, printer) and refusal(db, role, printer) is None
    ]
    if not roles:
        return None
    due = list(
        db.scalars(
            select(PrintJob.id)
            .where(PrintJob.role.in_([role.value for role in roles]), _claimable(at), _has_a_live_item())
            .order_by(PrintJob.queued_at, PrintJob.id)
        )
    )
    printable = _printable(db, _member_of(db, printer), due)
    for job_id in [job_id for job_id in due if job_id in printable][:CLAIM_TRIES]:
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
        db.commit()
        if taken.rowcount == 1:
            return db.get(PrintJob, job_id)
    return None


def _roles_held(db: Session, printer: Printer) -> set[str]:
    return set(db.scalars(select(RoleHolder.role).where(RoleHolder.printer_id == printer.id)))


def acknowledge(db: Session, job_id: int, printer: Printer, at: datetime) -> bool:
    """Mark the job `printer` claimed as sent. False once its lease has run out.

    A holder whose lease lapsed may have lost the job to another, so its late
    word is refused rather than closing a job somebody else is printing.
    """
    sent = cast(
        CursorResult[Any],
        db.execute(
            update(PrintJob)
            .where(
                PrintJob.id == job_id,
                PrintJob.state == PrintJobState.CLAIMED.value,
                PrintJob.claimed_by_printer_id == printer.id,
                PrintJob.lease_until > at,
            )
            .values(state=PrintJobState.SENT.value, sent_at=at)
            .execution_options(synchronize_session=False)
        ),
    )
    db.commit()
    return sent.rowcount == 1


def roles_for(viewer: User) -> tuple[PrintRole, ...]:
    """The roles whose jobs `viewer` may print by hand: every one, the card role for an admin alone."""
    return tuple(role for role in PrintRole if role is not _CARDS or viewer.is_admin)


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

    A pickup's or a patron's item is anyone's the role reaches; a copy's only
    if the viewer's Shelf holds it, and nobody's where there is no viewer.
    """
    if not job_ids:
        return {}
    rows = db.execute(
        select(PrintJobItem.job_id, PrintJobItem.book_id).where(
            PrintJobItem.job_id.in_(job_ids), _live_item()
        )
    ).tuples()
    items = list(rows)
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


def _printable(db: Session, viewer_id: int | None, job_ids: Sequence[int]) -> set[int]:
    """The jobs among `job_ids` that `viewer_id` may print: every live copy in them is on their Shelf."""
    return {job_id for job_id, items in _items_of(db, viewer_id, job_ids).items() if items.printable}


def _member_of(db: Session, printer: Printer) -> int | None:
    """The member `printer`'s station acts as, whose Shelf says which copies it prints; None at a Lectern."""
    station = db.get(Station, printer.station_id)
    if station is None or station.kind != StationKind.STATION:
        return None
    return station.user_id


def printed_by_hand(db: Session, viewer: User, job_id: int, at: datetime) -> bool:
    """Mark a job `viewer` may print by hand as sent (route (a)). False for one they may not see.

    Sent whatever its claim: the member holds the paper, and a duplicate slip
    is harmless where a lost one is not. A job already sent stays as it was.
    """
    if not any(waiting.job.id == job_id for waiting in waiting_for(db, viewer)):
        return False
    db.execute(
        update(PrintJob)
        .where(PrintJob.id == job_id, PrintJob.state != PrintJobState.SENT.value)
        .values(state=PrintJobState.SENT.value, sent_at=at)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return True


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
