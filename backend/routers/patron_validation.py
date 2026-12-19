"""The patron validation door: EZproxy asks whether a patron is valid, and an admin names its callers.

Two routers under one prefix. `door` takes no session: EZproxy
posts its own secret with the card number or username and the password its
form collected, and reads `+VALID` or `+INVALID` (owner, Q206). That is
EZproxy's external script method, whose `user.txt` line names this route and
the form body, `^u` and `^p` standing for what the patron typed:

    ::external=https://library.example/api/patron-validation/check,post=secret=S&user=^u&pass=^p&ip=^i

**Off is 404** unless the admin's switch is on and patron accounts are offered
(`patron_access.door_open`). `router` is the admin's: the switch and the
callers, admin only and library mode only on the router, as `routers/fees.py`.

The rules are `patron_access.py`'s; this module is the HTTP surface.
"""

from typing import Annotated, Final

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response, status
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

import patron_access
import settings_store
from accounts import now
from auth import SettingsAdmin, request_is_https, require_admin
from dependencies import DbSession, RowId, library_mode_only
from enums import SettingKey
from ratelimit import (
    patron_validation_limiter,
    patron_validation_source_limiter,
    source_of,
    validation_caller_key,
)
from refusals import refuses
from schemas import (
    PatronValidationIn,
    PatronValidationOut,
    ValidationCallerAddedOut,
    ValidationCallerIn,
    ValidationCallerOut,
)
from schemas.patron_account import VALIDATION_SECRET_MAX, VALIDATION_USER_MAX
from schemas.user import MAX_PASSWORD_BYTES

#: What the door answers. EZproxy reads a reply as valid when it contains
#: `+VALID` (or `webchkpass`), case folded, so a no must not: `+INVALID` does
#: not, since its `+` is followed by an `I`.
VALID: Final = "+VALID\n"
INVALID: Final = "+INVALID\n"

#: The longest `ip` the door reads: an IPv6 address written out in full with
#: an embedded IPv4 tail is 45 characters.
IP_MAX: Final = 45

#: The `detail.code` on each refusal the admin's screen words.
CALLER_NAME_TAKEN: Final = "caller_name_taken"
TOO_MANY_CALLERS: Final = "too_many_callers"


def door_open(request: Request, db: DbSession) -> None:
    """404 unless the door answers: its switch on, and patron accounts offered.

    No `@refuses` here or on `check_patron`: the door is out of the schema, so
    no operation exists to declare a refusal on, as `routers/sru.py`'s switch.
    """
    if not patron_access.door_open(db, secure=request_is_https(request)):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")


# Out of the schema, as SRU and OAI are: a proxy reads plain text and the
# generated client would serve no page.
door = APIRouter(prefix="/api/patron-validation", include_in_schema=False, dependencies=[Depends(door_open)])

router = APIRouter(
    prefix="/api/patron-validation",
    tags=["patron-validation"],
    dependencies=[Depends(require_admin), Depends(library_mode_only)],
)


@door.post("/check", response_class=PlainTextResponse)
def check_patron(
    db: DbSession,
    secret: Annotated[str, Form(min_length=1, max_length=VALIDATION_SECRET_MAX)],
    user: Annotated[str, Form(max_length=VALIDATION_USER_MAX)],
    password: Annotated[str, Form(alias="pass", max_length=MAX_PASSWORD_BYTES)],
    ip: Annotated[str, Form(max_length=IP_MAX)] = "",
) -> PlainTextResponse:
    """Whether this card number or username and password open a patron account whose card has not expired.

    A form post, `secret`, `user`, `pass` and optionally `ip`, the patron's
    address, answered `+VALID` or `+INVALID` and nothing else: a no is one
    answer for an unknown name, a wrong password, a door resting and an
    expired card alike. Fees at the desk's block answer yes. 401 for a secret that is no caller's,
    before anything is counted. 429 past the patron's address's own minute
    (`ratelimit.PATRON_VALIDATION_SOURCE_LIMIT`), then past the caller's
    (`ratelimit.PATRON_VALIDATION_LIMIT`), keyed on the caller so one proxy
    never spends another's. 400 for an `ip` that is no address. An unknown
    secret costs one indexed read and is 256 bits to guess, so it is not
    limited by the caller's own address, which behind a reverse proxy would be
    every caller's. A wrong check counts toward the page a wrong sign in does.
    """
    caller = patron_access.caller_for(db, secret)
    if caller is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not a caller.")
    _count_the_check(caller.id, ip)
    answer = patron_access.validate(db, caller, user, password, now())
    patron_access.page_if(db, answer.page)
    return PlainTextResponse(VALID if answer.valid else INVALID)


def _count_the_check(caller_id: int, ip: str) -> None:
    """Spend one of the source's minute, then one of the caller's, or 429.

    **The source first**, so a source refused spends none of the caller's
    window and one stranger cannot shut every patron out. A caller that sends
    no `ip` has the caller's window alone.
    """
    source = _source(ip)
    if source is not None:
        patron_validation_source_limiter.check(f"{validation_caller_key(caller_id)}:{source}")
    patron_validation_limiter.check(validation_caller_key(caller_id))


def _source(ip: str) -> str | None:
    """The address a check came from as one source, by `ratelimit.source_of`. None for none sent."""
    if not ip.strip():
        return None
    try:
        return source_of(ip)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="ip is not an address.") from None


def _settings(db: Session) -> PatronValidationOut:
    return PatronValidationOut(
        enabled=settings_store.get_bool(db, SettingKey.PATRON_VALIDATION_ENABLED),
        sip2_enabled=settings_store.get_bool(db, SettingKey.SIP2_ENABLED),
        callers=[ValidationCallerOut.model_validate(caller) for caller in patron_access.callers(db)],
    )


@router.get("", response_model=PatronValidationOut)
def get_patron_validation(db: DbSession) -> PatronValidationOut:
    """The two switches, the HTTP door's and SIP2's, and the callers, never a secret."""
    return _settings(db)


@router.put("", response_model=PatronValidationOut)
def set_patron_validation(
    payload: PatronValidationIn, db: DbSession, _admin: SettingsAdmin
) -> PatronValidationOut:
    """Switch the HTTP door, SIP2 or both on or off, and answer them as stored.

    A switch left out of the body is left as stored. On with no caller is
    allowed: the door then answers 401 to everybody, SIP2 refuses every login,
    and a caller added next works at once.
    """
    _store_switch(db, SettingKey.PATRON_VALIDATION_ENABLED, payload.enabled)
    _store_switch(db, SettingKey.SIP2_ENABLED, payload.sip2_enabled)
    return _settings(db)


def _store_switch(db: Session, key: SettingKey, value: bool | None) -> None:
    """Store one switch, or leave it be when the body left it out."""
    if value is not None:
        settings_store.set_value(db, key, "true" if value else "false")


@router.post("/callers", response_model=ValidationCallerAddedOut, status_code=status.HTTP_201_CREATED)
def add_validation_caller(payload: ValidationCallerIn, db: DbSession) -> ValidationCallerAddedOut:
    """Add a caller, answering its secret this once.

    **409** `caller_name_taken` for a name another caller has, and
    `too_many_callers` at `patron_access.MAX_CALLERS`, adding nothing.
    """
    added = patron_access.add_caller(db, payload.name, now())
    if added == "name_taken":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": CALLER_NAME_TAKEN, "message": "Another caller has that name."},
        )
    if added == "too_many":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": TOO_MANY_CALLERS, "message": "There are as many callers as there may be."},
        )
    caller, secret = added
    return ValidationCallerAddedOut(
        id=caller.id,
        name=caller.name,
        created_at=caller.created_at,
        last_asked_at=caller.last_asked_at,
        secret=secret,
    )


@router.delete("/callers/{caller_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
@refuses(status.HTTP_404_NOT_FOUND)
def remove_validation_caller(caller_id: RowId, db: DbSession) -> Response:
    """Withdraw a caller: its secret opens nothing from the next request on."""
    if not patron_access.remove_caller(db, caller_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Caller not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
