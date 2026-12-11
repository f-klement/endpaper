"""The print queue's doors: each role's layout and holders for an admin, and route (a) for a member.

The rules are in `printing.py`; this module is the HTTP surface and the
refusals that belong to it. A holder's own doors, claiming and acknowledging,
come with the route that claims (route (b) or an agent).
"""

from datetime import datetime
from typing import Annotated, Final

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select

import printing
import stations
from accounts import now
from auth import require_admin
from dependencies import CurrentUser, DbSession, RowId
from enums import PaperSize, PrintRole
from models import Printer, Station, User
from refusals import refuses
from routers import labels as label_doors
from schemas.printing import PrintJobOut, PrintLayoutIn, PrintRoleOut, RoleHolderOut

router = APIRouter(prefix="/api/print", tags=["printing"])

Admin = Annotated[User, Depends(require_admin)]

#: What each refusal of `printing.set_layout` and `printing.hold` answers, in
#: English: the frontend words each code itself (`PrintRolesSection`). All
#: 409: the request was well formed and the register's state refuses it.
_REFUSALS: Final = {
    "wrong_kind": "A pickup slip is laid out on a paper size, and every other role on a label stock.",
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


def _roles_out(db: DbSession) -> list[PrintRoleOut]:
    layouts = printing.layouts(db)
    held = printing.holders(db)
    waiting = printing.waiting_counts(db)
    station_ids = {printer.station_id for printers in held.values() for printer in printers}
    found = db.scalars(select(Station).where(Station.id.in_(station_ids)))
    devices = {station.id: station for station in found}
    judged_at = now()
    out = []
    for role in PrintRole:
        layout = layouts.get(role)
        holders = [_holder_out(printer, devices[printer.station_id], judged_at) for printer in held[role]]
        out.append(
            PrintRoleOut(
                role=role,
                paper=PaperSize(layout.paper) if layout is not None and layout.paper is not None else None,
                stock=layout.stock if layout is not None else None,
                holders=holders,
                waiting=waiting[role],
                online=sum(holder.online for holder in holders),
            )
        )
    return out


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
    """Every print role: what it prints on, which printers hold it, and how many jobs wait. Admin only."""
    return _roles_out(db)


@router.put("/roles/{role}", response_model=list[PrintRoleOut])
def set_print_layout(
    role: PrintRole, payload: PrintLayoutIn, db: DbSession, admin: Admin
) -> list[PrintRoleOut]:
    """Lay a role out on a paper size or a label stock. Admin only.

    Every role back. 400 for a stock the library does not have; 409 for a
    paper size on a label role or a stock on a slip, and while a holder is
    loaded with anything else.
    """
    if payload.stock is not None:
        label_doors.stock_named(db, payload.stock)
    laid_out = printing.set_layout(db, role, payload.paper, payload.stock, admin)
    if isinstance(laid_out, str):
        raise _refused(laid_out)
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
    """
    return [
        PrintJobOut(
            id=waiting.job.id,
            role=PrintRole(waiting.job.role),
            state=waiting.job.state,
            queued_at=waiting.job.queued_at,
            items=waiting.items,
        )
        for waiting in printing.waiting_for(db, current_user)
    ]


@router.post("/jobs/{job_id}/printed", status_code=status.HTTP_204_NO_CONTENT)
@refuses(404)
def mark_print_job_printed(job_id: RowId, db: DbSession, current_user: CurrentUser) -> None:
    """Mark a job printed by hand. 404 for one the caller may not print, or with nothing left in it."""
    if not printing.printed_by_hand(db, current_user, job_id, now()):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such print job")
