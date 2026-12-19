"""The library's OpenAthens connector: the admin's settings, and a patron's session.

**Experimental: verified against OpenAthens' documentation only.**
`openathens.py` holds the client and what is sent; this is the admin's editor
and the route the patron page `/patron/openathens` posts to.

**Library mode only, on both routers**: the admin's by `library_mode_only`, the
patron's by `patron_accounts_offered`, which answers 404 in a household. The
patron's route takes `signed_in_patron`, so it acts for the session's own
patron alone and takes no patron id.
"""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.exceptions import RequestValidationError

import credentials
import logs
import openathens
import patron_access
import settings_store
from accounts import now
from auth import SettingsAdmin, require_admin
from dependencies import DbSession, library_mode_only
from enums import SettingKey
from models import PatronCategory, User
from ratelimit import openathens_session_limiter
from refusals import refuses
from routers.patron import SignedInAs, patron_accounts_offered, signed_in_patron
from schemas.openathens import (
    OpenAthensSessionIn,
    OpenAthensSessionOut,
    OpenAthensSettingsIn,
    OpenAthensSettingsOut,
)

logger = logging.getLogger("endpaper.openathens")

router = APIRouter(prefix="/api/openathens", tags=["openathens"], dependencies=[Depends(library_mode_only)])
patron_router = APIRouter(
    prefix="/api/patron/openathens",
    tags=["openathens"],
    dependencies=[Depends(patron_accounts_offered), Depends(signed_in_patron)],
)

Admin = Annotated[User, Depends(require_admin)]


def openathens_transport() -> openathens.Transport:
    """The transport a session request goes by. The seam a test replaces with a recorded one."""
    return openathens.HttpTransport()


Transport = Annotated[openathens.Transport, Depends(openathens_transport)]


@refuses(status.HTTP_404_NOT_FOUND)
def _configured(db: DbSession) -> openathens.Connection:
    """The connector in force, or 404 while it is not configured."""
    found = openathens.connection_in_force(db)
    if found is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return found


Configured = Annotated[openathens.Connection, Depends(_configured)]


def _settings(db: DbSession) -> OpenAthensSettingsOut:
    readable = settings_store.in_force_if_readable(db, SettingKey.OPENATHENS_API_KEY)
    stranded = settings_store.unreadable_secrets(db)
    unreadable = SettingKey.OPENATHENS_API_KEY.value in stranded
    return OpenAthensSettingsOut(
        connection_uri=settings_store.get_raw(db, SettingKey.OPENATHENS_CONNECTION_URI),
        connection_id=settings_store.get_raw(db, SettingKey.OPENATHENS_CONNECTION_ID),
        has_api_key=bool(readable) or unreadable,
        api_key_unreadable=unreadable,
        pseudonym_key_unreadable=SettingKey.OPENATHENS_PSEUDONYM_KEY.value in stranded,
        configured=openathens.connection_in_force(db) is not None,
    )


def _refuse_another_host(payload: OpenAthensSettingsIn) -> None:
    """422 for a Connection URI that is not OpenAthens' session address, shaped as FastAPI's own.

    **Here and not in the schema**, so the pattern lives once, in
    `openathens.py`. Without it the API key goes wherever an admin points it.
    `input` is None, as `routers/lcp.py`'s refusal: a pasted URI may carry anything.
    """
    uri = payload.connection_uri.strip()
    if uri and not openathens.CONNECTION_URI.fullmatch(uri):
        entry = {
            "type": "value_error",
            "loc": ("body", "connection_uri"),
            "msg": "Value error, Enter the Connection URI as OpenAthens shows it, "
            "https://login.openathens.net/api/v1/.../local-auth/session.",
            "input": None,
        }
        raise RequestValidationError([entry])


@router.get("/settings", response_model=OpenAthensSettingsOut)
def get_openathens_settings(db: DbSession, current_user: Admin) -> OpenAthensSettingsOut:
    """The OpenAthens settings, without the API key.

    Experimental: verified against OpenAthens' documentation only.
    """
    return _settings(db)


@router.put("/settings", response_model=OpenAthensSettingsOut)
def set_openathens_settings(
    payload: OpenAthensSettingsIn, db: DbSession, current_user: SettingsAdmin
) -> OpenAthensSettingsOut:
    """Replace the OpenAthens settings, the API key only when sent, and answer them as stored.

    Experimental: verified against OpenAthens' documentation only. **422** for
    a Connection URI that is not OpenAthens' own session address. **409** for
    an API key with no encryption key to seal it with, as every stored secret.
    The first API key draws the pseudonym key; one already readable is kept, so
    a patron's pseudonym stays the same while the API key changes.
    """
    _refuse_another_host(payload)
    written: dict[SettingKey, str] = {}
    if payload.api_key is not None:
        written[SettingKey.OPENATHENS_API_KEY] = payload.api_key
    if payload.api_key and not settings_store.in_force_if_readable(db, SettingKey.OPENATHENS_PSEUDONYM_KEY):
        written[SettingKey.OPENATHENS_PSEUDONYM_KEY] = openathens.draw_pseudonym_key()
    # The secrets first, so a refusal to seal them leaves every row as it was.
    written |= {
        SettingKey.OPENATHENS_CONNECTION_URI: payload.connection_uri.strip(),
        SettingKey.OPENATHENS_CONNECTION_ID: payload.connection_id,
    }
    try:
        for key, value in written.items():
            settings_store.set_value(db, key, value)
    except credentials.NoKeyConfigured as refusal:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(refusal)) from None
    return _settings(db)


#: Every refusal of the patron's route is a plain string: a declared 403 or 404
#: carries no mapping (`tests/test_refusals.py`).
_EXPIRED = "Your library card has expired. Ask the library to renew it."
_NOT_SENT = "OpenAthens did not take the sign in. Try again later, or ask the library."


@patron_router.post("/session", response_model=OpenAthensSessionOut)
@refuses(status.HTTP_403_FORBIDDEN)
async def start_openathens_session(
    payload: OpenAthensSessionIn,
    signed_in: SignedInAs,
    db: DbSession,
    found: Configured,
    transport: Transport,
) -> OpenAthensSessionOut:
    """Sign the patron in to OpenAthens, and answer where to send the browser.

    Experimental: verified against OpenAthens' documentation only. Sends
    OpenAthens a pseudonym of the patron and the name of their category, and
    nothing else (owner, Q380). **404** while OpenAthens is not configured,
    **403** for an expired card, by the validation door's rule (the fee block
    is no bar), **502** when OpenAthens refuses or does not answer. **429**
    past `ratelimit.OPENATHENS_SESSION_LIMIT`, counted first, so a looped ask
    cannot spend the library's API key at OpenAthens.
    """
    _, patron = signed_in
    openathens_session_limiter.check(f"patron:{patron.id}")
    if patron_access.card_expired(db, patron.id, now()):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_EXPIRED)
    category = db.get(PatronCategory, patron.category_id) if patron.category_id is not None else None
    try:
        address = await openathens.start_session(
            found,
            transport,
            patron_id=patron.id,
            category=category.name if category is not None else None,
            return_data=payload.return_data,
        )
    except openathens.OpenAthensError as failure:
        logger.warning(
            "OpenAthens took no session: %s",
            failure,
            extra=logs.event("openathens.session_refused", reason=type(failure).__name__),
        )
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=_NOT_SENT) from None
    return OpenAthensSessionOut(session_initiator_url=address)
