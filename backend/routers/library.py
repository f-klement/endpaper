"""The library's name, its opening hours and its legal pages: the admin's
editors, and the reads anybody may make while library mode is on.

**Public in library mode, as the sign in background is** (owner, Q53): a Lectern
in the hall shows them before anybody signs in, and they say nothing a passer by
cannot read on the door. In a household the read is 404, never 403, so it does
not confirm that a profile exists. Rationed by the public catalogue's limiter,
like every read a stranger can make.
"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

import circulation
import fees
import settings_store
import staff_log
from auth import SettingsAdmin, require_admin
from dependencies import DbSession
from enums import SettingKey
from models import User
from ratelimit import client_address, public_catalogue_limiter
from refusals import refuses
from schemas.library import (
    LIBRARY_NAME_MAX,
    LegalPages,
    LibraryEditorOut,
    LibraryProfile,
    LibraryProfileIn,
    OpeningHours,
)

router = APIRouter(prefix="/api/library", tags=["library"])

AdminUser = Annotated[User, Depends(require_admin)]


def _stored_hours(db: Session) -> OpeningHours | None:
    """The hours as stored, or None (`fees.stored_hours`).

    **Less the exceptions past `EXCEPTIONS_KEPT_DAYS` on every read, not only on
    a write**, because the row keeps them until the next save: the editor would
    load them and count them toward `EXCEPTIONS_MAX`."""
    hours = fees.stored_hours(db)
    return None if hours is None else hours.kept_from(datetime.now(UTC).date())


def library_name(db: Session) -> str:
    """The library's name as stored, empty where none was given. Also what a
    library card prints at its top (`routers.patrons`).

    Cut to the bound rather than validated, for the degrade rule
    `_stored_hours` gives."""
    return settings_store.get_raw(db, SettingKey.LIBRARY_NAME)[:LIBRARY_NAME_MAX]


def _profile(db: Session) -> LibraryProfile:
    return LibraryProfile(name=library_name(db), opening_hours=_stored_hours(db))


def _editor(db: Session, admin: User) -> LibraryEditorOut:
    now = datetime.now(UTC).replace(tzinfo=None)  # naive UTC, as `Loan.due_at` holds it
    return LibraryEditorOut(
        name=library_name(db),
        opening_hours=_stored_hours(db),
        time_zone=(fees.zone(db) or fees.server_zone()).key,
        closed_days_due=circulation.closed_days_due(db, admin, now),
    )


@router.get("/profile", response_model=LibraryEditorOut)
def get_library_profile(db: DbSession, admin: AdminUser) -> LibraryEditorOut:
    """The name, the hours and the zone they are read in, for the editor, and
    the closed days ahead a loan out is still due on
    (`circulation.closed_days_due`). The zone is the stored one, else the
    server's, offered to save (owner, Q239 of ticket 848). Admin only, in
    either mode."""
    return _editor(db, admin)


@router.put("/profile", response_model=LibraryEditorOut)
def set_library_profile(payload: LibraryProfileIn, db: DbSession, admin: SettingsAdmin) -> LibraryEditorOut:
    """Replace the name, the hours and the library's time zone, and answer
    them as stored, with the closed days ahead a loan out is still due on, as
    the read does. **The one writer of the zone** (`fees.zone`), which fees,
    due dates and reading room closings read: a save always carries one, so no
    install stores hours it cannot read.

    **422** for a zone this server does not hold, a span closing before it
    opens, a third span in a day, two spans overlapping, a time past `23:59`,
    more than `EXCEPTIONS_MAX` exceptions, more than `CLOSURES_MAX` closures
    and a closure ending before it starts or spanning `CLOSURE_DAYS_MAX` days.
    Exceptions older than `EXCEPTIONS_KEPT_DAYS`, and closures that do not repeat
    ending before then, are dropped
    (`OpeningHours.kept_from`), but they count toward the ceiling first: the
    editor never sends one, since every read leaves them out. A past one within
    it is kept, so an overdue fee still skips the day the library was closed.
    `opening_hours: null` removes the table. Each of the three moved is kept
    in the staff action log by its name (`staff_log.settings_changed`).
    """
    before = _stored_profile(db)
    settings_store.set_value(db, SettingKey.LIBRARY_NAME, payload.name)
    settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, payload.time_zone)
    hours = payload.opening_hours
    if hours is None:
        settings_store.set_json(db, SettingKey.OPENING_HOURS, {})
    else:
        kept = hours.kept_from(datetime.now(UTC).date())
        settings_store.set_json(db, SettingKey.OPENING_HOURS, kept.model_dump(mode="json"))
    at = datetime.now(UTC).replace(tzinfo=None)
    staff_log.settings_changed(db, before, _stored_profile(db), admin.id, at, with_values=False)
    db.commit()
    return _editor(db, admin)


def _stored_profile(db: Session) -> dict[str, object]:
    """The rows the profile writes, as stored, for the staff action log to compare."""
    # Each key named at its read, not looped: the pinned key guard in
    # test_settings_store reads the key off the call and refuses one it cannot name.
    return {
        SettingKey.LIBRARY_NAME.value: settings_store.get_raw(db, SettingKey.LIBRARY_NAME),
        SettingKey.LIBRARY_TIME_ZONE.value: settings_store.get_raw(db, SettingKey.LIBRARY_TIME_ZONE),
        SettingKey.OPENING_HOURS.value: settings_store.get_raw(db, SettingKey.OPENING_HOURS),
    }


@router.get("/public", response_model=LibraryProfile)
@refuses(404)
def get_public_library_profile(request: Request, db: DbSession) -> LibraryProfile:
    """The name and the hours, for anybody, while library mode is on; 404 in a
    household. Rationed first, so probing the gate is bounded too."""
    public_catalogue_limiter.check(client_address(request))
    if not settings_store.library_mode(db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return _profile(db)


def _legal_pages(db: Session) -> LegalPages:
    return LegalPages.stored(settings_store.get_json(db, SettingKey.LEGAL_PAGES))


@router.get("/legal", response_model=LegalPages)
def get_legal_pages(db: DbSession, _admin: AdminUser) -> LegalPages:
    """The imprint, the privacy notice, the accessibility statement and the
    address, for the editor. Admin only, in either mode."""
    return _legal_pages(db)


@router.put("/legal", response_model=LegalPages)
def set_legal_pages(payload: LegalPages, db: DbSession, _admin: SettingsAdmin) -> LegalPages:
    """Replace the pages and the address whole, and answer them as stored.

    **422** for a link that is not an absolute http(s) URL, and for a text past
    its bound.
    """
    settings_store.set_json(db, SettingKey.LEGAL_PAGES, payload.model_dump(mode="json"))
    return _legal_pages(db)


@router.get("/legal/public", response_model=LegalPages)
@refuses(404)
def get_public_legal_pages(request: Request, db: DbSession) -> LegalPages:
    """The pages and the address, for anybody, while library mode is on; 404
    in a household, which publishes none (ticket 872). Rationed first, as
    `get_public_library_profile` is."""
    public_catalogue_limiter.check(client_address(request))
    if not settings_store.library_mode(db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return _legal_pages(db)
