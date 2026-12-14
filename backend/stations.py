"""Joined devices, scanning stations and Lecterns: showing a code, redeeming it, revoking one.

A device may also ask to be joined: it shows a short code, an admin types it
and approves, and the device redeems as if the admin had shown it a code. The
device's ask is a `device_asks` row until then; `models.DeviceAsk` has why.

The only writer of `stations` and `printers` apart from a member's delete, a
restore and `auth`'s last seen stamp; and the devices register: whether a
device is online, its name, what it reports of itself and the printers an
admin declared on it. The token a redeemed code becomes, and the scope it is held to, are `auth.py`'s;
this module owns the row behind it. **A kind is chosen when the code is shown
and redeemed only as that kind**, so a station's enrolment page cannot spend a
Lectern's code and come away with the admin's account, nor the reverse.
"""

import hashlib
import logging
import secrets
from datetime import datetime, timedelta
from typing import Any, Final, Literal, cast

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import CursorResult, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import logs
import settings_store
import tallies
from accounts import now
from auth import LECTERN_PASS_DAYS, STATION_TOKEN_DAYS
from enums import PaperSize, StationKind
from models import DEVICE_ASK_ADDRESS_MAX, DeviceAsk, Printer, Station, User
from schemas.station import StationReport, StationState, UsbPrinter

logger = logging.getLogger("endpaper.auth")

#: How long a shown code stays redeemable. Long enough to walk to the shelf and
#: point a phone at the screen; short enough that a photograph of the screen
#: taken by somebody else is worth little by the time it is used.
SECRET_TTL: Final = timedelta(minutes=5)

#: How long a joined device's pass lasts from redemption, by kind. `auth.py`
#: has why each is that long.
PASS_LENGTH: Final = {
    StationKind.STATION: timedelta(days=STATION_TOKEN_DAYS),
    StationKind.VISITOR: timedelta(days=LECTERN_PASS_DAYS),
}


def secret_digest(secret: str) -> str:
    """What `stations.secret_hash` stores for `secret`. Model docstring has why SHA-256."""
    return hashlib.sha256(secret.encode()).hexdigest()


def open_enrolment(
    db: Session, member: User, admin: User, label: str, kind: StationKind = StationKind.STATION
) -> tuple[Station, str]:
    """A pending device of `kind` for `member`, and the secret its code carries, once.

    A Lectern acts as nobody, so its caller passes the admin as `member`:
    `models.Station` has why the row still names somebody.

    The plaintext exists in this return value and nowhere else. Codes that
    expired unredeemed are deleted first, so the table holds no row a person
    could not still act on.
    """
    _prune_expired(db)
    secret = secrets.token_urlsafe(32)
    station = Station(
        user_id=member.id,
        label=label,
        kind=kind,
        enrolled_by_user_id=admin.id,
        epoch=settings_store.token_epoch(db),
        secret_hash=secret_digest(secret),
        secret_expires_at=now() + SECRET_TTL,
    )
    db.add(station)
    db.commit()
    logger.info(
        "Admin id %d showed a %s code for user id %d",
        admin.id,
        kind,
        member.id,
        extra=logs.event("station_code.shown", kind=kind, account_id=member.id),
    )
    return station, secret


def _prune_expired(db: Session) -> None:
    """Delete codes that expired unredeemed, and asks nobody approved in time."""
    db.execute(
        delete(Station)
        .where(Station.enrolled_at.is_(None), Station.secret_expires_at <= now())
        .execution_options(synchronize_session=False)
    )
    db.execute(
        delete(DeviceAsk).where(DeviceAsk.expires_at <= now()).execution_options(synchronize_session=False)
    )


def redeem(db: Session, secret: str, kind: StationKind) -> Station | None:
    """The device of `kind` that `secret` enrols, or None. Spends the secret on success.

    A code of the other kind reads as no code, without being spent, so the
    page it was meant for can still redeem it. Its pass starts now.

    **One time by compare and set**: the row is found by its hash, then cleared
    by an UPDATE that still requires that hash, and only the caller whose
    UPDATE changed one row wins. Two devices racing with one photograph get one
    station between them, on either engine, without a lock.

    A row minted under an earlier token epoch is refused: an archive taken
    while a code was showing would otherwise carry a live hash through a restore.
    """
    digest = secret_digest(secret)
    station = db.scalars(
        select(Station).where(Station.secret_hash == digest, Station.kind == kind)
    ).one_or_none()
    if station is None or not _redeemable(db, station):
        return None
    joined = now()
    spent = cast(
        CursorResult[Any],
        db.execute(
            update(Station)
            .where(Station.id == station.id, Station.secret_hash == digest)
            .values(
                secret_hash=None,
                secret_expires_at=None,
                enrolled_at=joined,
                expires_at=joined + PASS_LENGTH[kind],
            )
            .execution_options(synchronize_session=False)
        ),
    )
    if spent.rowcount == 1:
        tallies.count(db, tallies.Measure.DEVICE_JOINED, joined, tallies.Dims(detail=kind.value))
    db.commit()
    if spent.rowcount != 1:
        return None
    db.refresh(station)
    logger.info(
        "%s %d joined for user id %d",
        kind.capitalize(),
        station.id,
        station.user_id,
        extra=logs.event("station.joined", kind=kind, station_id=station.id, account_id=station.user_id),
    )
    return station


def _redeemable(db: Session, station: Station) -> bool:
    expires = station.secret_expires_at
    return (
        station.revoked_at is None
        and expires is not None
        and expires > now()
        and station.epoch == settings_store.token_epoch(db)
    )


def revoke(db: Session, station: Station, admin: User | None) -> None:
    """End a station at once, or withdraw a code still showing.

    Marked rather than deleted, so the row a live token names still exists and
    says it was revoked; `auth._is_live` reads the mark on every request.
    `admin` is None when the station leaves of its own accord. Counted as a
    device revoked only where it had joined and was not revoked already.
    """
    revoked = now()
    if station.enrolled_at is not None and station.revoked_at is None:
        tallies.count(db, tallies.Measure.DEVICE_REVOKED, revoked, tallies.Dims(detail=str(station.kind)))
    station.revoked_at = revoked
    station.secret_hash = None
    station.secret_expires_at = None
    db.commit()
    who, admin_id = (f"admin id {admin.id}", admin.id) if admin is not None else ("the station itself", None)
    logger.info(
        "Station %d revoked by %s",
        station.id,
        who,
        extra=logs.event("station.revoked", station_id=station.id, admin_id=admin_id),
    )


def listed(db: Session) -> list[Station]:
    """Every station the admin's list shows: not revoked, and not a code that lapsed."""
    return list(
        db.scalars(
            select(Station)
            .where(
                Station.revoked_at.is_(None),
                or_(Station.secret_expires_at.is_(None), Station.secret_expires_at > now()),
            )
            .order_by(Station.created_at, Station.id)
        )
    )


def live(db: Session, station_id: int) -> Station | None:
    """The unrevoked station `station_id` names, or None."""
    station = db.get(Station, station_id)
    if station is None or station.revoked_at is not None:
        return None
    return station


def state_of(station: Station, epoch: str) -> StationState:
    """Where `station` is, against the current token epoch `epoch`.

    Ended once its pass has, which `auth._live_device` reads off the same
    column on every request. Without that arm the list keeps calling a device
    joined whose every request is already a 401.
    """
    if station.enrolled_at is None:
        return "pending"
    lapsed = station.expires_at is None or station.expires_at <= now()
    return "ended" if lapsed or station.epoch != epoch else "enrolled"


#: How long a device's ask waits for an admin: long enough to find one and walk
#: to a signed in screen, short enough that the code a stranger read off the
#: device is worth little by then.
ASK_TTL: Final = timedelta(minutes=10)

#: How many asks may wait at once, across the install. Asking needs no session,
#: so this, with `ASK_TTL`, is what bounds the rows a stranger can make, and it
#: holds behind a reverse proxy where the per address limit,
#: `ratelimit.DEVICE_ASK_LIMIT`, keys every device on the proxy's address.
MAX_WAITING_ASKS: Final = 20

#: The code's alphabet, Crockford's base 32: no I, L, O or U, so what the
#: device shows survives being read aloud and typed. Eight of them are 40 bits.
CODE_ALPHABET: Final = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
CODE_LENGTH: Final = 8

#: What a typed code is read as: the letters Crockford folds onto digits, and
#: the separators a person adds or copies, so a typo of the alphabet's own kind
#: is not a wrong code.
_FOLDED: Final = str.maketrans({"O": "0", "I": "1", "L": "1", "-": None, " ": None})

#: What a device polling its ask hears: still waiting, or the kind an admin
#: approved it as, which is the redemption route it uses next.
Answer = Literal["waiting"] | StationKind


def _code_digest(code: str) -> str:
    """What `device_asks.code_hash` stores for a typed or shown `code`."""
    return secret_digest(code.upper().translate(_FOLDED))


def ask(db: Session, kind: StationKind, label: str, address: str) -> tuple[DeviceAsk, str, str] | None:
    """A device asking to be joined as `kind`: its row, the code it shows and its polling secret.

    None once `MAX_WAITING_ASKS` are waiting, so asking with no session cannot
    fill the table. The code and the secret exist in this return value and
    nowhere else; the secret is what a station's redemption later spends.
    """
    _prune_expired(db)
    if db.execute(select(func.count()).select_from(DeviceAsk)).scalar_one() >= MAX_WAITING_ASKS:
        return None
    code = _unused_code(db)
    secret = secrets.token_urlsafe(32)
    row = DeviceAsk(
        code_hash=_code_digest(code),
        poll_hash=secret_digest(secret),
        kind=kind,
        label=label,
        address=address[:DEVICE_ASK_ADDRESS_MAX],
        epoch=settings_store.token_epoch(db),
        expires_at=now() + ASK_TTL,
    )
    db.add(row)
    db.commit()
    logger.info(
        "A device at %s asked to be joined as a %s",
        row.address,
        kind,
        extra=logs.event("station.asked", peer=row.address, kind=kind),
    )
    return row, code, secret


def _unused_code(db: Session) -> str:
    """A code no waiting ask shows. A clash is about one in fifty billion at the cap."""
    while True:
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
        if db.scalar(select(DeviceAsk.id).where(DeviceAsk.code_hash == _code_digest(code))) is None:
            return code


def waiting(db: Session, code: str) -> DeviceAsk | None:
    """The ask still waiting that `code` names, or None. Reads only; the caller counts a miss."""
    row = db.scalars(select(DeviceAsk).where(DeviceAsk.code_hash == _code_digest(code))).one_or_none()
    if row is None or not _current(db, row):
        return None
    return row


def _current(db: Session, row: DeviceAsk) -> bool:
    return row.expires_at > now() and row.epoch == settings_store.token_epoch(db)


def approve(db: Session, row: DeviceAsk, admin: User, member: User, kind: StationKind) -> Station | None:
    """Join the device that asked as `kind`, acting as `member`: a pending station its secret redeems.

    **The admin's `kind` and `member` win**; the ask only proposed. The new
    row takes the ask's polling secret as its own, with a shown code's five
    minutes to spend it, and the ask goes in the same commit, so the device's
    next poll finds the station and nothing else.

    **Once, by compare and set**, as `redeem` is: only the caller whose DELETE
    removed the ask writes a station, so two admins typing one code at once get
    one station and a None, never two rows holding one secret.
    """
    taken = cast(
        CursorResult[Any],
        db.execute(
            delete(DeviceAsk).where(DeviceAsk.id == row.id).execution_options(synchronize_session=False)
        ),
    )
    if taken.rowcount != 1:
        db.rollback()
        return None
    station = Station(
        user_id=member.id,
        label=row.label,
        kind=kind,
        enrolled_by_user_id=admin.id,
        epoch=settings_store.token_epoch(db),
        secret_hash=row.poll_hash,
        secret_expires_at=now() + SECRET_TTL,
    )
    # Read before the commit, which expires the ask's attributes and would
    # then reload a row that no longer exists.
    address = row.address
    db.add(station)
    db.commit()
    logger.info(
        "Admin id %d approved a device asking from %s as a %s for user id %d",
        admin.id,
        address,
        kind,
        member.id,
        extra=logs.event("station.approved", peer=address, kind=kind, account_id=member.id),
    )
    return station


def answer(db: Session, secret: str) -> Answer | None:
    """What a device polling with `secret` is told: the kind it was approved as, waiting, or None.

    **Never a token.** An approval is spent at the kind's own redemption route,
    with its limiter and its refusals, exactly as a shown code is. None for a
    secret nobody holds, an ask that lapsed or predates a restore, and a
    station already redeemed, so the device stops asking.
    """
    digest = secret_digest(secret)
    station = db.scalars(select(Station).where(Station.secret_hash == digest)).one_or_none()
    if station is not None:
        return StationKind(station.kind) if _redeemable(db, station) else None
    row = db.scalars(select(DeviceAsk).where(DeviceAsk.poll_hash == digest)).one_or_none()
    return "waiting" if row is not None and _current(db, row) else None


# ── The register: last seen, renaming, what a device reports, its printers ──

#: The most printers one station may carry. Route (b) reaches one printer per
#: browser profile, so a station rarely has more than two; this bounds the
#: rows an admin's typing can make, not a real library.
PRINTERS_PER_STATION: Final = 8


def online(station: Station, at: datetime) -> bool:
    """Whether `station` was seen within `tallies.ONLINE_WITHIN` of `at`, a reading of the server's clock."""
    seen = station.last_seen_at
    return seen is not None and at - seen <= tallies.ONLINE_WITHIN


def rename(db: Session, station: Station, label: str, admin: User) -> None:
    """Give `station` a new name. A joined device's screen shows it from its next sign in."""
    station.label = label
    db.commit()
    # Never the labels: an admin types them, and one may name a person.
    logger.info(
        "Admin id %d renamed station %d",
        admin.id,
        station.id,
        extra=logs.event("station.renamed", station_id=station.id),
    )


#: The stored form of `Station.reported_usb_printers`, read and written here alone.
_USB_PRINTERS: Final = TypeAdapter(list[UsbPrinter])


def report(db: Session, station: Station, said: StationReport) -> None:
    """Record what `station` says of itself, each field already bounded by its schema.

    **The server's clock, never the device's**: wedge input is stamped now
    when the device says some arrived, and left as it was otherwise, so the
    admin reads when it was last seen rather than whether it was in the last
    minute. Every other field is replaced, a null included, so the register
    shows the last report rather than a blend of several.
    """
    current = now()
    station.reported_at = current
    station.reported_browser = said.browser
    station.reported_cameras = said.cameras
    station.reported_usb_printers = (
        None if said.usb_printers is None else _USB_PRINTERS.dump_json(said.usb_printers).decode()
    )
    if said.wedge_input:
        station.wedge_seen_at = current
    db.commit()


def usb_printers(station: Station) -> list[UsbPrinter] | None:
    """The USB printers `station` last reported, or null where it has not said.

    **A row the schema no longer accepts reads as not said**, never raises:
    the bounds are numbers that move, and an old row failing them would
    otherwise answer the admin's whole devices list with a 500. The next
    report overwrites it.
    """
    stored = station.reported_usb_printers
    if stored is None:
        return None
    try:
        return _USB_PRINTERS.validate_json(stored)
    except ValidationError:
        return None


def printers_of(db: Session, station_ids: list[int]) -> dict[int, list[Printer]]:
    """Each station's declared printers, oldest first, in one query for the whole list."""
    found: dict[int, list[Printer]] = {station_id: [] for station_id in station_ids}
    if not station_ids:
        return found
    rows = db.scalars(
        select(Printer).where(Printer.station_id.in_(station_ids)).order_by(Printer.created_at, Printer.id)
    )
    for printer in rows:
        found[printer.station_id].append(printer)
    return found


#: Why a printer was not declared: the caller turns each into its refusal.
PrinterRefusal = Literal["not_a_station", "too_many", "name_taken"]


def declare_printer(
    db: Session, station: Station, name: str, paper: PaperSize | None, stock: str | None
) -> Printer | PrinterRefusal:
    """Declare a printer on `station`, loaded with `paper` or `stock`, or say why not.

    **A station only**: a Lectern is a public screen and holds no queue
    (ticket 825). The stock's name is the caller's to check, against the
    library's stocks. At most `PRINTERS_PER_STATION`, and no two of one
    station's printers share a name, which is what the admin tells them apart
    by; the unique constraint holds that against a race, and a clash it
    catches reads as the same refusal.
    """
    refusal = _refuse_a_printer(db, station, name)
    if refusal is not None:
        return refusal
    printer = Printer(station_id=station.id, name=name, paper=paper, stock=stock)
    db.add(printer)
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        return _name_taken_meanwhile(db, station, name, error)
    return printer


def _name_taken_meanwhile(db: Session, station: Station, name: str, error: IntegrityError) -> PrinterRefusal:
    """The refusal for a clash the commit caught, asked again after the rollback.

    The constraint's name differs in each engine's message, so the register is
    read instead. Anything else the commit refused (the station deleted in the
    meantime, a broken check) is raised, never answered as a name in use.
    """
    refusal = _refuse_a_printer(db, station, name)
    if refusal is None:
        raise error
    return refusal


def _refuse_a_printer(db: Session, station: Station, name: str) -> PrinterRefusal | None:
    if station.kind != StationKind.STATION:
        return "not_a_station"
    names = list(db.scalars(select(Printer.name).where(Printer.station_id == station.id)))
    if len(names) >= PRINTERS_PER_STATION:
        return "too_many"
    return "name_taken" if name in names else None


def printer_on(db: Session, station: Station, printer_id: int) -> Printer | None:
    """The printer `printer_id` names on `station`, or None for one on another device."""
    printer = db.get(Printer, printer_id)
    return printer if printer is not None and printer.station_id == station.id else None


def remove_printer(db: Session, printer: Printer, admin: User) -> None:
    """Take a declared printer off its station."""
    # Read before the commit, which expires a deleted row's attributes.
    printer_id, station_id = printer.id, printer.station_id
    db.delete(printer)
    db.commit()
    logger.info(
        "Admin id %d removed printer %d from station %d",
        admin.id,
        printer_id,
        station_id,
        extra=logs.event("printer.removed", printer_id=printer_id, station_id=station_id),
    )
