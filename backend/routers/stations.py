"""Joined devices: the admin's list, showing a code, revoking, and each device's side.

The rules are in `stations.py` and the token's scope in `auth.py`; this module
is the HTTP surface and the refusals that belong to it. A scanning station and
a Lectern share the list, the code and the revocation; each redeems at its own
route, because what each gets back differs: a station a session for its
member, a Lectern a token naming nobody.

A device may also ask to be joined, at `/api/devices`: it asks with no session
and polls, an admin types the code it shows and approves, and the device then
redeems at its kind's route as if it had read an admin's code.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

import settings_store
import stations
from accounts import now
from auth import (
    clear_cover_cookie,
    create_lectern_token,
    create_station_token,
    enrolled_station,
    request_is_https,
    require_admin,
    station_route,
)
from config import auth_mode
from dependencies import DbSession, RowId
from enums import AuthMode, StationKind
from models import DeviceAsk, Printer, Station, User
from ratelimit import (
    client_address,
    device_ask_limiter,
    device_code_limiter,
    device_poll_limiter,
    station_enrol_limiter,
    station_redeem_limiter,
)
from refusals import refuses
from routers import labels as label_doors
from schemas import (
    DeviceApprove,
    DeviceAskIn,
    DeviceAskOut,
    DeviceCode,
    DevicePollOut,
    DeviceWaitingOut,
    LecternTokenOut,
    PrinterIn,
    PrinterOut,
    StationCodeOut,
    StationOpen,
    StationOut,
    StationRedeem,
    StationRename,
    StationReport,
    StationTokenOut,
    UserOut,
)

router = APIRouter(prefix="/api/stations", tags=["stations"])

#: Where a Lectern spends its code. Its own prefix, outside `/api/visit`, whose
#: every route requires a joined device and so cannot be where one joins.
lecterns = APIRouter(prefix="/api/visitor-devices", tags=["stations"])

#: Where a device asks for an admin and polls, and where the admin approves it.
devices = APIRouter(prefix="/api/devices", tags=["stations"])

#: Why a code is not shown or redeemed over plain HTTP. The phone's browser
#: grants the camera only in a secure context, so the scan page could not scan
#: anyway, and the token would cross the network in the clear.
_NOT_HTTPS = "A scanning station needs this library to be served over HTTPS."

#: Why a code is not shown under proxy auth: the upstream owns identity, and a
#: token minted here would walk round it.
_UNDER_PROXY = "Stations are not available when a proxy signs people in."

#: The `code` a redemption refused under proxy auth carries, so the device can
#: say why rather than blame HTTPS: both refusals are 409.
UNDER_PROXY: Final = "station_under_proxy"


#: Why a Lectern code is not shown in a household: `/api/visit` answers only
#: in library mode, so the terminal could join and then do nothing.
_NOT_A_LIBRARY = "A Lectern needs library mode."

#: The `code` beside it, so a device asking as a Lectern does not read this
#: 409 as `_NOT_HTTPS`, the one 409 a device hears without a code.
NOT_A_LIBRARY: Final = "lectern_outside_a_library"


def _station_out(db: DbSession, station: Station, printers: list[Printer] | None = None) -> StationOut:
    """`station` as the admin's list shows it. `printers` when the caller batched them."""
    if printers is None:
        printers = stations.printers_of(db, [station.id])[station.id]
    kind = StationKind(station.kind)
    member = db.get(User, station.user_id) if kind is StationKind.STATION else None
    admin = db.get(User, station.enrolled_by_user_id) if station.enrolled_by_user_id is not None else None
    judged_at = now()
    return StationOut(
        id=station.id,
        label=station.label,
        kind=kind,
        state=stations.state_of(station, settings_store.token_epoch(db)),
        member=_member_name(kind, member),
        enrolled_by=admin.username if admin is not None else None,
        created_at=station.created_at,
        enrolled_at=station.enrolled_at,
        expires_at=station.secret_expires_at,
        pass_ends_at=station.expires_at,
        last_seen_at=station.last_seen_at,
        online=stations.online(station, judged_at),
        judged_at=judged_at,
        reported_at=station.reported_at,
        reported_browser=station.reported_browser,
        reported_cameras=station.reported_cameras,
        wedge_seen_at=station.wedge_seen_at,
        reported_usb_printers=stations.usb_printers(station),
        printers=[PrinterOut.model_validate(printer, from_attributes=True) for printer in printers],
    )


def _member_name(kind: StationKind, member: User | None) -> str | None:
    """Whom the list says a device acts as: a station's member, a Lectern nobody."""
    if kind is StationKind.VISITOR:
        return None
    return member.username if member is not None else ""


def _refuse_where_no_device_may_join(request: Request) -> None:
    """409 under proxy auth and over plain HTTP, the two refusals every code shares."""
    if auth_mode() is AuthMode.PROXY:
        raise HTTPException(status_code=409, detail=_UNDER_PROXY)
    if not request_is_https(request):
        raise HTTPException(status_code=409, detail=_NOT_HTTPS)


def _refuse_a_lectern_outside_a_library(db: DbSession, kind: StationKind) -> None:
    if kind is StationKind.VISITOR and not settings_store.library_mode(db):
        raise HTTPException(status_code=409, detail={"message": _NOT_A_LIBRARY, "code": NOT_A_LIBRARY})


def _member_for(db: DbSession, admin: User, user_id: int | None) -> User:
    """Whom a device joined by `admin` acts as. 404 for a member who does not exist.

    A Lectern names nobody and its row names the admin: `models.Station`.
    """
    member = admin if user_id is None else db.get(User, user_id)
    if member is None:
        raise HTTPException(status_code=404, detail="No such member")
    return member


def _refuse_a_device(request: Request) -> None:
    """The two refusals every route a device calls without a session shares.

    Proxy auth first, with a `code`, so the device can say why rather than
    blame HTTPS: both refusals are 409.
    """
    if auth_mode() is AuthMode.PROXY:
        raise HTTPException(status_code=409, detail={"message": _UNDER_PROXY, "code": UNDER_PROXY})
    if not request_is_https(request):
        raise HTTPException(status_code=409, detail=_NOT_HTTPS)


@router.get("", response_model=list[StationOut])
def list_stations(db: DbSession, _admin: Annotated[User, Depends(require_admin)]) -> list[StationOut]:
    """Every station joined or waiting to be, oldest first. Admin only. Never carries a secret.

    Each device's printers are read in one query for the whole list.
    """
    listed = stations.listed(db)
    printers = stations.printers_of(db, [station.id for station in listed])
    return [_station_out(db, station, printers[station.id]) for station in listed]


@router.post("", response_model=StationCodeOut, status_code=status.HTTP_201_CREATED)
@refuses(404)
def open_station(
    payload: StationOpen,
    request: Request,
    db: DbSession,
    admin: Annotated[User, Depends(require_admin)],
) -> StationCodeOut:
    """Show a one time code that joins a device: a station acting as `user_id`, or a Lectern.

    409 under proxy auth, where the upstream owns identity and a token minted
    here would bypass it, over plain HTTP, and for a Lectern outside library
    mode. 404 when the member does not exist. **Only an admin joins either**
    (Q21 of ticket 825): a code puts a new device on the network.
    """
    _refuse_where_no_device_may_join(request)
    _refuse_a_lectern_outside_a_library(db, payload.kind)
    station_enrol_limiter.check(str(admin.id))
    member = _member_for(db, admin, payload.user_id)
    station, secret = stations.open_enrolment(db, member, admin, payload.label, payload.kind)
    return StationCodeOut(station=_station_out(db, station), secret=secret)


@router.delete("/{station_id}", status_code=status.HTTP_204_NO_CONTENT)
@refuses(404)
def revoke_station(station_id: RowId, db: DbSession, admin: Annotated[User, Depends(require_admin)]) -> None:
    """End a station or a Lectern at once, or withdraw a code still showing."""
    station = _live_or_404(db, station_id)
    stations.revoke(db, station, admin)


def _live_or_404(db: DbSession, station_id: int) -> Station:
    station = stations.live(db, station_id)
    if station is None:
        raise HTTPException(status_code=404, detail="No such station")
    return station


@router.patch("/{station_id}", response_model=StationOut)
@refuses(404)
def rename_station(
    station_id: RowId, payload: StationRename, db: DbSession, admin: Annotated[User, Depends(require_admin)]
) -> StationOut:
    """Rename a station or a Lectern, joined or still showing its code. Admin only."""
    station = _live_or_404(db, station_id)
    stations.rename(db, station, payload.label, admin)
    return _station_out(db, station)


#: What each refusal of `stations.declare_printer` answers. All 409: the
#: request was well formed and the register's state refuses it.
_PRINTER_REFUSALS: Final = {
    "not_a_station": "Only a station carries a printer; a Lectern holds no queue.",
    "too_many": f"A station carries at most {stations.PRINTERS_PER_STATION} printers.",
    "name_taken": "This station already has a printer with that name.",
}


@router.post("/{station_id}/printers", response_model=StationOut, status_code=status.HTTP_201_CREATED)
@refuses(404)
def declare_printer(
    station_id: RowId, payload: PrinterIn, db: DbSession, _admin: Annotated[User, Depends(require_admin)]
) -> StationOut:
    """Declare a printer on a station: its name and what it is loaded with. Admin only.

    The station back, with the printer among its own. 400 for a stock the
    library does not have; 409 on a Lectern, past
    `stations.PRINTERS_PER_STATION`, or for a name the station already uses.
    """
    station = _live_or_404(db, station_id)
    if payload.stock is not None:
        label_doors.stock_named(db, payload.stock)
    declared = stations.declare_printer(db, station, payload.name, payload.paper, payload.stock)
    if isinstance(declared, str):
        raise HTTPException(status_code=409, detail=_PRINTER_REFUSALS[declared])
    return _station_out(db, station)


@router.delete("/{station_id}/printers/{printer_id}", status_code=status.HTTP_204_NO_CONTENT)
@refuses(404)
def remove_printer(
    station_id: RowId, printer_id: RowId, db: DbSession, admin: Annotated[User, Depends(require_admin)]
) -> None:
    """Take a declared printer off a station. Admin only. 404 for a printer on another device."""
    station = _live_or_404(db, station_id)
    printer = stations.printer_on(db, station, printer_id)
    if printer is None:
        raise HTTPException(status_code=404, detail="No such printer")
    stations.remove_printer(db, printer, admin)


@router.post("/report", status_code=status.HTTP_204_NO_CONTENT)
@station_route
def report_station(
    payload: StationReport,
    db: DbSession,
    # unbounded ok: set by `get_current_user` from a station row, never by the caller.
    station_id: Annotated[int | None, Depends(enrolled_station)],
) -> None:
    """A station telling the admin what it is. 409 from a session.

    Its browser, cameras, USB printers and wedge input: evidence for the admin's
    list and nothing else, which no rule reads.
    """
    station = stations.live(db, station_id) if station_id is not None else None
    if station is None:
        raise HTTPException(status_code=409, detail="Only a station reports itself.")
    stations.report(db, station, payload)


def _redeemed(payload: StationRedeem, request: Request, db: DbSession, kind: StationKind) -> Station | None:
    """The device of `kind` a presented secret joins, past the refusals every device shares.

    The limit first, so probing the refusals is bounded too.
    """
    station_redeem_limiter.check(client_address(request))
    _refuse_a_device(request)
    return stations.redeem(db, payload.secret, kind)


@router.post("/redeem", response_model=StationTokenOut)
@refuses(403)
def redeem_station(payload: StationRedeem, request: Request, db: DbSession) -> StationTokenOut:
    """A device presenting the secret it read from the code, for a station's token.

    The one station route reachable with no session. **One answer for every
    failure**, a code unknown, spent, expired, revoked, from before a restore
    or a Lectern's, so the endpoint is no oracle for which. 403 rather than
    401, because the client ends a session on a 401 and this caller holds none
    to end.
    """
    station = _redeemed(payload, request, db, StationKind.STATION)
    member = db.get(User, station.user_id) if station is not None else None
    if station is None or member is None:
        raise HTTPException(status_code=403, detail="This code does not join a station.")
    token = create_station_token(db, station, member.username)
    return StationTokenOut(access_token=token, user=UserOut.model_validate(member), label=station.label)


@lecterns.post("/redeem", response_model=LecternTokenOut)
@refuses(403)
def redeem_lectern(
    payload: StationRedeem, request: Request, response: Response, db: DbSession
) -> LecternTokenOut:
    """A public computer presenting the secret it read from a Lectern code, for its token.

    **The station's refusals and its one answer for every failure**, a
    station's code among them, and the same limiter, so the two doors together
    give a guesser no more tries than one. The token names no account and the
    answer carries none.
    """
    station = _redeemed(payload, request, db, StationKind.VISITOR)
    if station is None or station.expires_at is None:
        raise HTTPException(status_code=403, detail="This code does not join a Lectern.")
    token = create_lectern_token(db, station)
    # The code is shown in an ordinary window, often an admin's, and the media
    # cookie that sign in left would otherwise fetch covers as that admin on a
    # public machine for its day. Script cannot drop it: it is HttpOnly.
    clear_cover_cookie(response)
    return LecternTokenOut(access_token=token, label=station.label, ends_at=station.expires_at)


@router.post("/leave", status_code=status.HTTP_204_NO_CONTENT)
@station_route
def leave_station(
    db: DbSession,
    # unbounded ok: set by `get_current_user` from a station row, never by the caller.
    station_id: Annotated[int | None, Depends(enrolled_station)],
) -> None:
    """The station revokes itself, so its token stops at once. 409 from a session."""
    station = stations.live(db, station_id) if station_id is not None else None
    if station is None:
        raise HTTPException(status_code=409, detail="Only a station can leave.")
    stations.revoke(db, station, None)


#: Why an ask is refused once `stations.MAX_WAITING_ASKS` are waiting.
_TOO_MANY_WAITING = "Too many devices are waiting for an admin. Try again in a few minutes."

#: The one answer for every code an admin types that names no waiting device.
_NO_SUCH_ASK = "No device is waiting with that code."


@devices.post("/ask", response_model=DeviceAskOut, status_code=status.HTTP_201_CREATED)
def ask_for_an_admin(payload: DeviceAskIn, request: Request, db: DbSession) -> DeviceAskOut:
    """A device asking to be joined: the code it shows an admin, and the secret it polls with.

    Reachable with no session, so bounded twice: per address by its limiter,
    and across the install by `stations.MAX_WAITING_ASKS`, past which it is a
    429. Refused as a shown code is, under proxy auth, over plain HTTP, and
    for a Lectern outside library mode. **The kind is a proposal**: the admin
    who approves chooses.
    """
    address = client_address(request)
    device_ask_limiter.check(address)
    _refuse_a_device(request)
    _refuse_a_lectern_outside_a_library(db, payload.kind)
    asked = stations.ask(db, payload.kind, payload.label, address)
    if asked is None:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=_TOO_MANY_WAITING)
    row, code, secret = asked
    return DeviceAskOut(code=code, secret=secret, expires_at=row.expires_at)


@devices.post("/poll", response_model=DevicePollOut)
@refuses(403)
def poll_ask(payload: StationRedeem, request: Request, db: DbSession) -> DevicePollOut:
    """A waiting device asking whether an admin has joined it yet. Never answers a token.

    Null while it waits; once approved, the kind it was joined as, whose
    redemption route then spends the same secret. 403 once nothing waits for
    the secret: unknown, lapsed, from before a restore, or already redeemed.
    """
    device_poll_limiter.check(client_address(request))
    _refuse_a_device(request)
    heard = stations.answer(db, payload.secret)
    if heard is None:
        raise HTTPException(status_code=403, detail="Nothing is waiting for this device. Ask again.")
    return DevicePollOut(approved_as=heard if isinstance(heard, StationKind) else None)


def _waiting_or_404(db: DbSession, code: str, admin: User) -> DeviceAsk:
    """The ask `code` names, or 404. **A miss is counted against the admin**, a hit is not."""
    key = str(admin.id)
    device_code_limiter.check_without_counting(key)
    row = stations.waiting(db, code)
    if row is None:
        device_code_limiter.check(key)
        raise HTTPException(status_code=404, detail=_NO_SUCH_ASK)
    return row


@devices.post("/waiting", response_model=DeviceWaitingOut)
@refuses(404)
def find_ask(
    payload: DeviceCode, request: Request, db: DbSession, admin: Annotated[User, Depends(require_admin)]
) -> DeviceWaitingOut:
    """The device a typed code names, for the admin to check before approving. Admin only.

    **Typed, never listed**: no route lists waiting devices, so a stranger's
    ask is approved only by an admin reading its code off it. A wrong code is
    404 and counted; 429 past `ratelimit.DEVICE_CODE_LIMIT`.
    """
    _refuse_where_no_device_may_join(request)
    row = _waiting_or_404(db, payload.code, admin)
    return DeviceWaitingOut(
        label=row.label,
        kind=StationKind(row.kind),
        address=row.address,
        created_at=row.created_at,
        expires_at=row.expires_at,
    )


@devices.post("/approve", response_model=StationOut, status_code=status.HTTP_201_CREATED)
@refuses(404)
def approve_ask(
    payload: DeviceApprove, request: Request, db: DbSession, admin: Annotated[User, Depends(require_admin)]
) -> StationOut:
    """Join a waiting device as the kind the admin chose, acting as the member the admin chose.

    The same admin act as showing a code (Q21 of ticket 825), with its
    refusals and its limiter. The kind the device asked for is ignored. A
    wrong code is 404 and counted, as at `find_ask`.
    """
    _refuse_where_no_device_may_join(request)
    _refuse_a_lectern_outside_a_library(db, payload.kind)
    row = _waiting_or_404(db, payload.code, admin)
    station_enrol_limiter.check(str(admin.id))
    member = _member_for(db, admin, payload.user_id)
    station = stations.approve(db, row, admin, member, payload.kind)
    if station is None:
        raise HTTPException(status_code=404, detail=_NO_SUCH_ASK)
    return _station_out(db, station)
