"""The print queue's doors: each role's layout and holders for an admin, route (a) for a
member, and *Send to the label printer*.

The rules are in `printing.py`; this module is the HTTP surface and the
refusals that belong to it. A holder's own doors, claiming and acknowledging,
come with the route that claims (route (b) or an agent).
"""

from datetime import datetime
from typing import Annotated, Final

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

import downloads
import letters
import notifications
import printing
import slips
import stations
from accounts import now
from auth import SettingsAdmin, get_current_user, require_admin
from dependencies import CurrentUser, DbSession, RowId, library_mode_only
from enums import PaperSize, PrintRole, SlipFormat, SlipLayout
from models import Printer, PrintRoleLayout, RoleHolder, Station, User
from ratelimit import label_limiter
from refusals import refuses
from routers import labels as label_doors
from routers.library import library_name
from schemas.printing import (
    NoticesPdfIn,
    PrintJobOut,
    PrintLayoutIn,
    PrintRoleOut,
    PrintSendIn,
    PrintTiming,
    RoleHolderOut,
    SlipsPdfIn,
    SlipsPrintedIn,
)

router = APIRouter(prefix="/api/print", tags=["printing"])

Admin = Annotated[User, Depends(require_admin)]

#: What each refusal of `printing.set_layout` and `printing.hold` answers, in
#: English: the frontend words each code itself (`PrintRolesSection`). All
#: 409: the request was well formed and the register's state refuses it.
_REFUSALS: Final = {
    "wrong_kind": (
        "A pickup slip is laid out as a slip format, an overdue notice takes none, "
        "and every other role is laid out on a label stock."
    ),
    "layout_not_offered": "This slip format does not take this layout: Card is for the wider slips alone.",
    "holders_differ": "A printer holding this role is loaded with something else. Move or remove it first.",
    "no_layout": "Choose what this role prints on before giving it a printer.",
    "stock_mismatch": "This printer is loaded with something other than what this role prints on.",
    "card_needs_an_admin": "Library cards print only on a station acting as an admin.",
}


def _refused(refusal: printing.LayoutRefusal | printing.HolderRefusal) -> HTTPException:
    """The 409 for `refusal`, its name as the `code` a reader's own language is chosen by."""
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT, detail={"message": _REFUSALS[refusal], "code": refusal}
    )


def places_per_sheet(db: Session, role: PrintRole, layout: PrintRoleLayout | None) -> int:
    """How many items one sheet of `role`'s layout places: a stock's labels, or one slip per sheet.

    **A slip counts one** until the slip's own format says how many it cuts
    a sheet into; so does a role with no layout, and a stock the library
    since deleted, which leave nothing to batch. `printing.PerSheet`, handed to
    `printing.release` by `release_due`.
    """
    if layout is None or layout.stock is None:
        return 1
    stock = label_doors.stock_called(db, layout.stock)
    return stock.per_sheet if stock is not None else 1


def online_roles(db: Session, at: datetime) -> set[PrintRole]:
    """The roles at least one holder could claim for at `at`: its device unrevoked and seen lately."""
    rows = db.execute(
        select(RoleHolder.role, Station)
        .join(Printer, Printer.id == RoleHolder.printer_id)
        .join(Station, Station.id == Printer.station_id)
        .where(Station.revoked_at.is_(None))
    ).tuples()
    return {PrintRole(role) for role, station in rows if stations.online(station, at)}


def release_due(db: Session, at: datetime) -> None:
    """Release the print batches due at `at` (`printing.release`), with this library's sheets. Commits.

    The print ticker's pass and the cron deployment's prune
    (`routers.loans.prune_loans`) both run it, so batches are released where
    `ENABLE_OVERDUE_TICKER=false` too.
    """
    printing.release(db, at, places_per_sheet)


def stranded_count(db: Session, at: datetime) -> int:
    """How many items wait at `at` in roles held where no holder is online (`printing.stranded`)."""
    return sum(printing.stranded(db, at, online_roles(db, at)).values())


def _roles_out(db: DbSession) -> list[PrintRoleOut]:
    layouts = printing.layouts(db)
    held = printing.holders(db)
    waiting = printing.waiting_counts(db)
    timings = printing.timings(db)
    station_ids = {printer.station_id for printers in held.values() for printer in printers}
    found = db.scalars(select(Station).where(Station.id.in_(station_ids)))
    devices = {station.id: station for station in found}
    judged_at = now()
    return [
        _role_out(
            role,
            layouts.get(role),
            [_holder_out(printer, devices[printer.station_id], judged_at) for printer in held[role]],
            waiting[role],
            timings[role],
            places_per_sheet(db, role, layouts.get(role)),
        )
        for role in PrintRole
        if printing.offers_a_layout(role)
    ]


def _role_out(
    role: PrintRole,
    layout: PrintRoleLayout | None,
    holders: list[RoleHolderOut],
    waiting: int,
    timing: PrintTiming,
    per_sheet: int,
) -> PrintRoleOut:
    if layout is None:
        layout = PrintRoleLayout(role=role.value, automatic=False)
    return PrintRoleOut(
        role=role,
        paper=PaperSize(layout.paper) if layout.paper is not None else None,
        stock=layout.stock,
        slip_format=SlipFormat(layout.slip_format) if layout.slip_format is not None else None,
        slip_layout=SlipLayout(layout.slip_layout) if layout.slip_layout is not None else None,
        automatic=layout.automatic,
        slip_layouts=list(slips.layouts_for(SlipFormat(layout.slip_format))) if layout.slip_format else [],
        holders=holders,
        waiting=waiting,
        online=sum(holder.online for holder in holders),
        timing=timing,
        per_sheet=per_sheet,
    )


def _holder_out(printer: Printer, station: Station, judged_at: datetime) -> RoleHolderOut:
    return RoleHolderOut(
        printer_id=printer.id,
        name=printer.name,
        station_id=station.id,
        station=station.label,
        online=station.revoked_at is None and stations.online(station, judged_at),
    )


@router.get("/roles", response_model=list[PrintRoleOut])
def list_print_roles(db: DbSession, _admin: Admin) -> list[PrintRoleOut]:
    """Every print role a printer may hold: what it prints on, its printers, how many jobs wait. Admin only.

    The overdue notice is left out: it takes no layout and is printed by hand.
    """
    return _roles_out(db)


@router.put("/roles/{role}", response_model=list[PrintRoleOut])
def set_print_layout(
    role: PrintRole, payload: PrintLayoutIn, db: DbSession, admin: Admin
) -> list[PrintRoleOut]:
    """Lay a role out as a slip format or on a label stock. Admin only.

    Every role back. 400 for a stock the library does not have; 409 for a
    slip format on a label role or a stock on a slip, for a slip layout its
    format does not take (Card on a strip, or a strip's layouts on a wider
    slip), and while a holder is loaded with anything else. A slip with no
    layout named takes its format's default: Tail on a strip, Card otherwise.
    """
    if payload.stock is not None:
        label_doors.stock_named(db, payload.stock)
    slip = None
    if payload.slip_format is not None:
        chosen = payload.slip_layout or slips.layouts_for(payload.slip_format)[0]
        slip = printing.SlipChoice(payload.slip_format, chosen, payload.automatic)
    laid_out = printing.set_layout(db, role, admin, stock=payload.stock, slip=slip)
    if isinstance(laid_out, str):
        raise _refused(laid_out)
    return _roles_out(db)


@router.put("/roles/{role}/timing", response_model=list[PrintRoleOut])
def set_print_timing(
    role: PrintRole, payload: PrintTiming, db: DbSession, admin: SettingsAdmin
) -> list[PrintRoleOut]:
    """Time a role's jobs: at once, or in batches with the batch size and the two waits. Admin only.

    Every role back. Batches are kept on a layout placing one per sheet but
    never wait there (`printing.due`), so changing the layout later needs no
    second change here.
    """
    printing.set_timing(db, role, payload, admin)
    return _roles_out(db)


@router.put("/roles/{role}/holders/{printer_id}", response_model=list[PrintRoleOut])
@refuses(404)
def hold_print_role(role: PrintRole, printer_id: RowId, db: DbSession, admin: Admin) -> list[PrintRoleOut]:
    """Give a role to a printer as one of its holders. Admin only.

    Every role back. 404 for a printer on no live device; 409 for a role with
    no layout yet, a printer loaded with anything else, and the card role on a
    station not acting as an admin.
    """
    printer = db.get(Printer, printer_id)
    if printer is None or stations.live(db, printer.station_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such printer")
    refused = printing.hold(db, role, printer, admin)
    if refused is not None:
        raise _refused(refused)
    return _roles_out(db)


@router.delete("/roles/{role}/holders/{printer_id}", status_code=status.HTTP_204_NO_CONTENT)
@refuses(404)
def let_go_of_print_role(role: PrintRole, printer_id: RowId, db: DbSession, admin: Admin) -> None:
    """Take a role from a printer. Admin only. 404 when it did not hold it."""
    if not printing.let_go(db, role, printer_id, admin):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="This printer does not hold this role"
        )


@router.get("/jobs", response_model=list[PrintJobOut])
def list_print_jobs(db: DbSession, current_user: CurrentUser) -> list[PrintJobOut]:
    """The jobs the caller may print by hand, oldest first, with how many items each has left.

    Library cards to an admin alone: a card's sheet carries the full card number.
    Each job says whether it is stranded: a printer holds its role, none is
    online, and a holder would claim it now. So the queue can say which jobs
    only a member will print, counting as the staff channels' outage line does.
    """
    at = now()
    stranded = printing.stranded(db, at, online_roles(db, at))
    return [
        PrintJobOut(
            id=waiting.job.id,
            role=PrintRole(waiting.job.role),
            state=waiting.job.state,
            queued_at=waiting.job.queued_at,
            items=waiting.items,
            stranded=waiting.job.id in stranded,
        )
        for waiting in printing.waiting_for(db, current_user)
    ]


@router.post("/jobs", response_model=PrintJobOut, status_code=status.HTTP_201_CREATED)
@refuses(403, 404)
def send_print_job(payload: PrintSendIn, db: DbSession, current_user: CurrentUser) -> PrintJobOut:
    """*Send to the label printer*: the selected copies' labels, or the selected patrons' cards, as one job.

    The job waits for the role's printer, or for a member printing it by hand.
    A copy is kept where a label door would print it: one the caller sees,
    owned, and numbered for an item label. Every other copy, and a patron who
    does not exist, is left out; 404 when nothing is left. 403 for the card
    role to anyone but an admin, since a card carries the full card number.
    Rationed on the label PDF's counter, since each send is a sheet.
    """
    label_limiter.check(current_user.username)
    if payload.role not in printing.roles_for(current_user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cards are an admin's to print")
    ids = payload.patron_ids if payload.role is PrintRole.LIBRARY_CARD else payload.book_ids
    at = now()
    sent = printing.send(db, current_user, payload.role, ids, at)
    if sent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Nothing here to print")
    job = sent.job
    return PrintJobOut(
        id=job.id,
        role=PrintRole(job.role),
        state=job.state,
        queued_at=job.queued_at,
        items=sent.items,
        stranded=job.id in printing.stranded(db, at, online_roles(db, at)),
    )


@router.post("/jobs/{job_id}/printed", status_code=status.HTTP_204_NO_CONTENT)
@refuses(404)
def mark_print_job_printed(job_id: RowId, db: DbSession, current_user: CurrentUser) -> None:
    """Mark a job printed by hand. 404 for one the caller may not print, or with nothing left in it."""
    # A notice job logs a letter only to the patrons its PDF draws one for now:
    # logging every patron it names would tell a desk member a letter went to
    # one whose loans all came back, the 409 the notice door advises marking.
    at = now()
    named = printing.notice_patrons(db, current_user, [job_id]) or []
    lettered = notifications.lettered_patrons(db, named, at)
    if not printing.printed_by_hand(db, current_user, job_id, at, lettered):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such print job")


#: The slip and notice doors exist in library mode only, as the inbox showing the same
#: surname and card tail does: 404 in a household, so a slip job queued before
#: a switch to household mode is not printable there. The session gate first,
#: so a caller with no session is 401 in either mode (`library_mode_only`).
_SLIP_GATES: Final = [Depends(get_current_user), Depends(library_mode_only)]


@router.post(
    "/slips/pdf", response_class=Response, responses=label_doors.PDF_RESPONSES, dependencies=_SLIP_GATES
)
@refuses(404)
def slips_pdf(payload: SlipsPdfIn, db: DbSession, current_user: CurrentUser) -> label_doors.PdfResponse:
    """These slip jobs' slips as one PDF, in the stack order, laid out as the admin chose (route (a)).

    404 when none of the jobs is a slip job the caller may print; 409 when no
    slip in them can be drawn. Marks nothing printed: the caller does once
    the paper is out, at `/slips/printed`. Named by date alone, never by a
    patron. Rationed on the label PDF's counter, since it is the same work.
    """
    label_limiter.check(current_user.username)
    plan = printing.slip_plan(db, current_user, payload.job_ids, payload.until_caption, library_name(db))
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such print job")
    if not plan.placed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="No slip in these jobs can be printed"
        )
    filename = f"endpaper-slips-{downloads.datestamp()}.pdf"
    return label_doors.PdfResponse(content=slips.render_pdf(plan), headers=downloads.attachment(filename))


@router.post("/slips/printed", status_code=status.HTTP_204_NO_CONTENT, dependencies=_SLIP_GATES)
@refuses(404)
def mark_slips_printed(payload: SlipsPrintedIn, db: DbSession, current_user: CurrentUser) -> None:
    """Mark the slip jobs a slips PDF printed as printed, once the paper is out.

    Sent the same body as the PDF, so the jobs marked are those it printed
    whole; one with a slip it left out stays listed. 404 when none of them is
    a slip job the caller may print. A job already marked, by another member
    or a printer, stays as it was.
    """
    marked = printing.slips_printed_by_hand(
        db, current_user, payload.job_ids, payload.until_caption, library_name(db), now()
    )
    if not marked:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such print job")


@router.post(
    "/notices/pdf", response_class=Response, responses=label_doors.PDF_RESPONSES, dependencies=_SLIP_GATES
)
@refuses(404)
def notices_pdf(payload: NoticesPdfIn, db: DbSession, admin: Admin) -> label_doors.PdfResponse:
    """These overdue notice jobs as one PDF, a letter per patron for a window envelope (ticket 876).

    Admin only, since a notice carries a patron's postal address and loans.
    404 when none of the jobs is a notice job left to print, and in a
    household; 409 when no patron in them has a loan still overdue, saying
    that marking the job printed clears it. Marks nothing printed: the admin
    does once the paper is out, at `/jobs/{job_id}/printed`. Named by date
    alone, never by a patron. Rationed on the label PDF's counter.
    """
    label_limiter.check(admin.username)
    patron_ids = printing.notice_patrons(db, admin, payload.job_ids)
    if patron_ids is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such print job")
    written = notifications.notice_letters(db, admin, patron_ids, now())
    if not written:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Nothing in them is overdue now: mark the job printed to clear it",
        )
    filename = f"endpaper-overdue-notices-{downloads.datestamp()}.pdf"
    content = letters.render_pdf(written)
    return label_doors.PdfResponse(content=content, headers=downloads.attachment(filename))
