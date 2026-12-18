"""A patron's own door: joining with the desk's invite, signing in, and what a session reaches.

Two routers under one prefix. `router` takes no session: join, sign in, and
the forgotten password.
**A route that needs a session goes on `session_router`**, never here: the
patron token check is that router's dependency, and the route sweep in
`tests/routers/test_patron.py` reads that router alone.
**Never under `routers/public.py`**, whose rule is that nothing writes: these
routes take no session and write. `session_router` takes a patron's token at
router level (`signed_in_patron`), so no handler on it can forget the check,
and that token reaches nothing else in the application (`auth.PATRON_SCOPE`).
**Off is 404** everywhere outside library mode, over plain HTTP and under
proxy auth (`patron_access.offered`), so a household is told nothing. The rules are
`patron_access.py`'s; this module is the HTTP surface and the refusals that belong to it.

Its own OpenAPI tag, so the generated client puts these hooks in a file of
their own, which only the patron pages import.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, tzinfo
from functools import partial
from typing import Annotated, Any, Final, NoReturn, cast

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Path, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import PlainTextResponse
from sqlalchemy import CursorResult, and_, delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import circulation
import due_calendar
import fees
import labels
import lending
import logs
import mail_text
import mailer
import notifications
import patron_access
import patrons
import serialisation
import settings_store
import tallies
from accounts import now
from auth import (
    LECTERN_HEADER,
    create_patron_token,
    live_lectern,
    oauth2_scheme,
    patron_claims,
    request_is_https,
)
from database import SessionLocal
from dependencies import DbSession, RowId
from enums import LoanDoor, PasswordSetVia, PatronMessageKind, SettingKey
from lending import Loans
from models import (
    PATRON_LIST_MAX,
    Book,
    Fee,
    Hold,
    Loan,
    Patron,
    PatronAccount,
    PatronListEntry,
    PatronSession,
    Pickup,
    PurchaseSuggestion,
    RecordReport,
    Refund,
)
from money import EXPONENTS
from ratelimit import (
    client_address,
    due_feed_limiter,
    login_key,
    login_limiter,
    patron_code_limiter,
    patron_email_limiter,
    patron_list_limiter,
    patron_request_limiter,
    patron_reset_request_limiter,
    patron_sign_in_failure_limiter,
    record_report_limiter,
    suggestion_limiter,
)
from refusals import refuses
from routers.auth import post_mail
from routers.purchase_suggestions import own_suggestions, suggestions_taken
from schemas import (
    PatronCardLoanOut,
    PatronCardOut,
    PatronContactIn,
    PatronContactOut,
    PatronDueFeedOut,
    PatronEmailChangeIn,
    PatronEmailCodeIn,
    PatronFeeOut,
    PatronFeeTermsOut,
    PatronForgetting,
    PatronGuaranteedListOut,
    PatronGuaranteedOut,
    PatronHoldDates,
    PatronHoldOut,
    PatronHoldsOut,
    PatronJoin,
    PatronJoinedOut,
    PatronLateLoanOut,
    PatronLibraryCardOut,
    PatronListedOut,
    PatronListOut,
    PatronMeOut,
    PatronNotices,
    PatronOwnFeesOut,
    PatronPasswordChange,
    PatronReceiptLineOut,
    PatronReceiptOut,
    PatronRefundOut,
    PatronRequestIn,
    PatronRequestOut,
    PatronReset,
    PatronResetRequest,
    PatronSignedInOut,
    PatronSignIn,
    RecordReportIn,
)
from schemas.patron_card import RestrictionOut
from schemas.purchase_suggestion import OwnSuggestionOut, OwnSuggestionsOut, SuggestionIn
from shelf import Shelf, titles_listed_by

logger = logging.getLogger("endpaper.auth")


@refuses(status.HTTP_404_NOT_FOUND)
def patron_accounts_offered(request: Request, db: DbSession) -> None:
    """404 unless patron accounts exist here: library mode, HTTPS, and not proxy auth."""
    if not patron_access.offered(db, secure=request_is_https(request)):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")


router = APIRouter(prefix="/api/patron", tags=["patron"], dependencies=[Depends(patron_accounts_offered)])

#: One sentence for every bad code, so the route is no oracle for which of
#: unknown, used, expired or superseded it was. A plain string: a 403 is
#: declared, and a declared refusal carries no mapping (`schemas.common.Refusal`).
_NO_ACCOUNT = "This code does not open an account."

#: What each refused password says, with its `code` for the form. Every one is
#: a 400; a taken name is the 409 below. Two literal statuses rather than one
#: looked up, because `tests/test_errors.py` and `tests/test_refusals.py` read
#: each refusal's status off its `raise`, and a status from a table reads as none.
_PASSWORD_REFUSALS: dict[str, str] = {
    "too_common": "That password is one of the most common; choose another.",
    "is_username": "The password may not be the username.",
    "is_card_number": "The password may not be the card number.",
}


@router.post("/join", response_model=PatronJoinedOut, status_code=status.HTTP_201_CREATED)
@refuses(status.HTTP_403_FORBIDDEN)
def join(payload: PatronJoin, request: Request, db: DbSession) -> PatronJoinedOut:
    """Open the account the desk's invite promised, with a username and a password.

    403 for a code that opens nothing, whatever the reason. "That name is
    taken" (409) and a refused password (400) are answered only past a live
    code, so neither is said to somebody without one. Refused codes alone
    count against the address's hourly ceiling (`ratelimit.PATRON_JOIN_LIMIT`).
    """
    key = f"patron:{client_address(request)}"
    patron_code_limiter.check_without_counting(key)
    result = patron_access.redeem(db, payload.code, payload.username, payload.password, now())
    if isinstance(result, patron_access.Refused) and result.reason == "code":
        patron_access.page_if(db, patron_access.failed_code(db, now()))
        patron_code_limiter.check(key)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_NO_ACCOUNT)
    if isinstance(result, patron_access.Refused) and result.reason == "taken":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail={"message": "That name is taken.", "code": "taken"}
        )
    if isinstance(result, patron_access.Refused):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": _PASSWORD_REFUSALS[result.reason], "code": result.reason},
        )
    return PatronJoinedOut(username=result.username)


#: One answer to every sign in that opens nothing, so an unknown name, a wrong
#: password and a patron invited but not joined are one status and one body.
_NOT_RECOGNISED = "Username or password not recognised."

#: What a patron the lifecycle locked is told, after the right password only.
_LOCKED = "This account was locked after a long time unused. Please ask at the desk."

#: What a resting or a held name is told. Said of an unknown name exactly as of a
#: known one (`patron_access.SignInRefused`), so neither is a roster. A resting
#: Lectern says so whatever name was typed.
_STANDING = {
    "resting": "Too many attempts; try again in 15 minutes, or reset your password.",
    "held": "Too many attempts; reset your password, or ask at the desk.",
    "lectern": "Too many attempts at this Lectern. Please ask at the desk.",
}

#: What a request is told whose Lectern token, beside a patron's, names no live
#: Lectern: revoked, lapsed, or not a Lectern's at all. The member session's words.
_NOT_VALIDATED = "Could not validate credentials"


def _lectern_beside(request: Request, db: Session) -> int | None:
    """The id of the live Lectern whose token travels beside this request's, or None from home.

    **401 for a Lectern token that names no live Lectern**, rather than read as
    a request from home: a revoked Lectern then opens no session at all, and a
    session it opened ends on its next request.
    """
    token = request.headers.get(LECTERN_HEADER)
    if token is None:
        return None
    lectern = live_lectern(token, db)
    if lectern is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_NOT_VALIDATED,
            headers={"WWW-Authenticate": "Bearer"},
        )
    return lectern.id


@router.post("/sign-in", response_model=PatronSignedInOut)
@refuses(status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)
def patron_sign_in(payload: PatronSignIn, request: Request, db: DbSession) -> PatronSignedInOut:
    """Sign a patron in with their username and password.

    401 with one body for every failure; 429 for a name resting or held, said of
    a name whether or not an account holds it, for the name and address's own
    minute (`ratelimit.LOGIN_LIMIT`, keyed apart from a member's), and for an
    address past its hourly failures over every name
    (`ratelimit.PATRON_SIGN_IN_FAILURE_LIMIT`). Never reaches
    `auth_backends.authenticate`: a patron account is held here in every mode.

    At a Lectern its own token travels beside the sign in (`auth.LECTERN_HEADER`):
    the session is bound to that Lectern and counted there, and its sign in
    rests past `patron_access.LECTERN_REST_AFTER` failures in an hour (429).

    403 for a patron the lifecycle locked (ticket 875), said only after the
    right password.
    """
    address = f"patron:{client_address(request)}"
    patron_sign_in_failure_limiter.check_without_counting(address)
    key = f"patron:{login_key(payload.username, request)}"
    # Before the name's minute: a dead Lectern header spends nothing of it.
    device = _lectern_beside(request, db)
    login_limiter.check(key)
    result = patron_access.sign_in(db, payload.username, payload.password, now(), device=device)
    if isinstance(result, patron_access.SignInRefused):
        patron_access.page_if(db, result.page)
        if result.reason == "unrecognised":
            patron_sign_in_failure_limiter.check(address)
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=_NOT_RECOGNISED)
        if result.reason == "locked":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_LOCKED)
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=_STANDING[result.reason])
    login_limiter.reset(key)
    token = create_patron_token(
        db, result.account_id, result.id, patron_access.session_ends_at(result), result.device_id
    )
    return PatronSignedInOut(access_token=token)


# `response_class` for `routers.auth.request_password_reset`'s reason: no body.
@router.post("/reset/request", status_code=status.HTTP_202_ACCEPTED, response_class=Response)
def patron_reset_request(
    payload: PatronResetRequest, request: Request, background: BackgroundTasks
) -> Response:
    """Mail a reset code to each account this username or email address names.

    **202 and no body whatever matched, after the same work**: an existing
    name, an unknown one, an address two accounts share and an account with no
    address are answered alike, and the lookup, every write and every mail
    happen after the response (`_reset_off_the_request`), so neither the bytes
    nor the clock is a roster. 429 past the address's hourly ceiling
    (`ratelimit.PATRON_RESET_REQUEST_LIMIT`).
    """
    patron_reset_request_limiter.check(f"patron:{client_address(request)}")
    background.add_task(_reset_off_the_request, payload.name, now())
    return Response(status_code=status.HTTP_202_ACCEPTED)


def _reset_off_the_request(name: str, at: datetime) -> None:
    """Look the name up, issue its codes and send their mails, after the response. Never raises.

    **Its own session**, since the request's has closed. **Anything raised is
    logged by type and goes no further**: a mail setting that fails for a
    matched name and not for an unknown one must not reach the answer, and the
    answer has gone. Not the message, which can carry the address.
    """
    try:
        with SessionLocal() as db:
            asked = patron_access.request_reset(db, name, at)
            voice = mail_text.voice(db)
    except Exception as error:  # noqa: BLE001  after the response, so it reaches nobody
        logger.error(
            "A patron's forgotten password request failed: %s",
            type(error).__name__,
            extra=logs.event("patron_reset.failed", error=type(error).__name__),
        )
        return
    if asked.page:
        notifications.page_admins_off_the_request(*patron_access.resets_page_text(voice))
    for patron_id, (config, subject, body) in asked.mails:
        try:
            mailer.send(config, subject, body)
        except Exception as error:  # noqa: BLE001  one mail's failure is not the next one's
            logger.error(
                "Could not send a patron's reset code: %s",
                type(error).__name__,
                extra=logs.event("patron_mail.failed", error=type(error).__name__),
            )
        else:
            patrons.log_sent(patron_id, PatronMessageKind.RESET_CODE)


#: One sentence for every reset code that sets nothing, for `_NO_ACCOUNT`'s reason.
_NO_RESET = "This code does not reset a password."


@router.post("/reset", status_code=status.HTTP_204_NO_CONTENT)
@refuses(status.HTTP_403_FORBIDDEN)
def patron_reset(payload: PatronReset, request: Request, db: DbSession, background: BackgroundTasks) -> None:
    """Set a new password with a reset code, mailed or from the desk.

    403 for a code that sets nothing, whatever the reason; a refused password
    (400) is answered only past a live code. Every session of the account ends
    and its sign in hold clears. A notice goes to the patron's own address, off
    the request path. No token: the patron signs in with what they just set.
    Refused codes count as the join's do.
    """
    key = f"patron:{client_address(request)}"
    patron_code_limiter.check_without_counting(key)
    result = patron_access.redeem_reset(db, payload.code, payload.password, now())
    if isinstance(result, patron_access.Refused) and result.reason == "code":
        patron_access.page_if(db, patron_access.failed_code(db, now()))
        patron_code_limiter.check(key)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_NO_RESET)
    if isinstance(result, patron_access.Refused):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": _PASSWORD_REFUSALS[result.reason], "code": result.reason},
        )
    told = partial(patrons.log_sent, result.patron_id, PatronMessageKind.PASSWORD_CHANGED)
    post_mail(background, patron_access.password_notice(db, result), told)


@refuses(status.HTTP_401_UNAUTHORIZED)
def signed_in_patron(
    request: Request, token: Annotated[str | None, Depends(oauth2_scheme)], db: DbSession
) -> PatronSession:
    """The patron session this request's token names, live; 401 otherwise.

    A `PatronSession`, never a `User`, so no member route can be handed one and
    no `Shelf.seen_by` call can take one (mypy refuses it). Every other token
    is refused here by its scope: a member's, a station's, a Lectern's and a
    cover cookie's alike. A session opened at a Lectern acts only beside that
    Lectern's own live token (`auth.LECTERN_HEADER`).
    """
    device = _lectern_beside(request, db)
    claims = patron_claims(token, db) if token is not None else None
    session = (
        patron_access.live_session(
            db, claims.account_id, claims.session_id, now(), claimed_device=claims.device_id, device=device
        )
        if claims is not None
        else None
    )
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_NOT_VALIDATED,
            headers={"WWW-Authenticate": "Bearer"},
        )
    return session


SignedInPatron = Annotated[PatronSession, Depends(signed_in_patron)]

session_router = APIRouter(
    prefix="/api/patron",
    tags=["patron"],
    dependencies=[Depends(patron_accounts_offered), Depends(signed_in_patron)],
)


def _signed_in(session: SignedInPatron, db: DbSession) -> tuple[PatronAccount, Patron]:
    """The account and the patron this session is, the only way a route here names a patron.

    **From the session and never from the request**: no route on
    `session_router` takes a patron id, so none can be handed another's.
    """
    account = db.get(PatronAccount, session.account_id)
    patron = db.get(Patron, account.patron_id) if account is not None else None
    if account is None or patron is None:
        # Unreachable while `forget_accounts` deletes the session with the
        # account; a 401 rather than a 500 if a later path forgets to.
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Could not validate credentials")
    return account, patron


SignedInAs = Annotated[tuple[PatronAccount, Patron], Depends(_signed_in)]

#: The shortest card whose last four `/me` sends. On a shorter one the four are
#: most of the number, and on one of four or fewer the whole, which a session
#: left open would hand to anybody at the screen.
_CARD_SHOWN_FROM: Final = 8


@session_router.get("/me", response_model=PatronMeOut)
def patron_me(signed_in: SignedInAs, db: DbSession) -> PatronMeOut:
    """The signed in patron's names, their card's last four on a card long
    enough to hide the rest, when and how their password was last set, and the
    registration's end where the library prints it on cards (Q57)."""
    account, patron = signed_in
    dated = settings_store.get_bool(db, SettingKey.CARD_SHOWS_VALID_UNTIL)
    card = patron.card_number
    return PatronMeOut(
        first_name=_first_name(patron),
        surname=patron.surname,
        given_names=patron.given_names,
        card_last_four=card[-patrons.CARD_TAIL :] if len(card) >= _CARD_SHOWN_FROM else None,
        password_set_at=account.password_set_at,
        password_set_via=PasswordSetVia(account.password_set_via),
        valid_until=patron.expires_on if dated else None,
    )


def _first_name(patron: Patron) -> str:
    """The first given name, or the surname of a patron known by one name alone."""
    called = (patron.given_names or patron.surname).split(maxsplit=1)
    return called[0] if called else ""


@session_router.post("/sign-out", status_code=status.HTTP_204_NO_CONTENT)
def patron_sign_out(session: SignedInPatron, db: DbSession) -> None:
    """End this session: its token is refused from now on, wherever a copy of it is."""
    patron_access.end(db, session, now())


@session_router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
def patron_change_password(
    payload: PatronPasswordChange, session: SignedInPatron, db: DbSession, background: BackgroundTasks
) -> None:
    """Change the password, given the old one; every other session of the account ends.

    A notice goes to the patron's own address, off the request path, as after a reset.

    400 for a wrong old password or a refused new one, each with its `code`;
    429 while the name rests or is held. A wrong old password counts against the
    name as a wrong sign in does, so a stolen session guesses no faster.
    """
    result = patron_access.change_password(db, session, payload.old_password, payload.password, now())
    if result is not None:
        _refuse_change(db, result)
    account = db.get(PatronAccount, session.account_id)
    if account is not None:
        told = partial(patrons.log_sent, account.patron_id, PatronMessageKind.PASSWORD_CHANGED)
        post_mail(background, patron_access.password_notice(db, account), told)


def _refuse_change(db: Session, result: patron_access.SignInRefused | patron_access.Refused) -> NoReturn:
    """The answer to a refused password change, as `patron_change_password` documents it."""
    if isinstance(result, patron_access.Refused):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": _PASSWORD_REFUSALS[result.reason], "code": result.reason},
        )
    if result.reason == "unrecognised":
        patron_access.page_if(db, result.page)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": "The current password is not right.", "code": "wrong_password"},
        )
    raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=_STANDING[result.reason])


# ── What is shown at home alone: contact details (825 phase 26), the whole card and the feed (881) ──

#: A plain string for `_NO_ACCOUNT`'s reason.
_NOT_AT_A_LECTERN: Final = "This is shown at home, never at a Lectern."


@refuses(status.HTTP_403_FORBIDDEN)
def _at_home(session: SignedInPatron) -> None:
    """403 for a session opened at a Lectern, which stands in a public room (825 design 2, section 5).

    **Read off the session and never off the request**: the session row keeps
    the Lectern it was opened at, so a token carried home from one stays
    refused here.
    """
    if session.device_id is not None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_NOT_AT_A_LECTERN)


@session_router.get("/library-card", response_model=PatronLibraryCardOut, dependencies=[Depends(_at_home)])
def patron_library_card(signed_in: SignedInAs) -> PatronLibraryCardOut:
    """The signed in patron's whole card number and its bars, for the desk to scan. 403 at a Lectern."""
    card = signed_in[1].card_number
    return PatronLibraryCardOut(card_number=card, bars=list(labels.code128_runs(card)))


#: Where a due dates feed is served, its secret the last segment. Under
#: `/api/patron` so `patron_accounts_offered` shuts it as it shuts the rest.
DUE_DATES_PREFIX: Final = "/api/patron/due-dates"


@session_router.get("/due-dates-feed", response_model=PatronDueFeedOut, dependencies=[Depends(_at_home)])
def patron_due_feed(signed_in: SignedInAs) -> PatronDueFeedOut:
    """Whether the patron has a due dates feed, and never its address. 403 at a Lectern."""
    return PatronDueFeedOut(on=signed_in[0].due_feed_digest is not None)


@session_router.post("/due-dates-feed", response_model=PatronDueFeedOut, dependencies=[Depends(_at_home)])
def patron_open_due_feed(signed_in: SignedInAs, db: DbSession) -> PatronDueFeedOut:
    """A new address for the patron's due dates feed, ending the one before. 403 at a Lectern.

    **A path, never an absolute URL**: the page puts it after the address it
    was loaded from, so no `Host` header a caller chose reaches it.
    """
    secret = patron_access.open_feed(db, signed_in[0])
    return PatronDueFeedOut(on=True, path=f"{DUE_DATES_PREFIX}/{secret}")


@session_router.delete(
    "/due-dates-feed", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(_at_home)]
)
def patron_close_due_feed(signed_in: SignedInAs, db: DbSession) -> None:
    """End the patron's due dates feed: its address answers 404 from now on. 403 at a Lectern."""
    patron_access.close_feed(db, signed_in[0])


#: One answer for an unknown, a replaced and an ended secret alike. A plain string, as `_NO_ACCOUNT`.
_NO_FEED: Final = "No due dates feed is at this address."


@router.get(
    "/due-dates/{secret}",
    response_class=Response,
    responses={200: {"content": {"text/calendar": {}}, "description": "The patron's due dates."}},
)
@refuses(status.HTTP_404_NOT_FOUND)
def due_dates_feed(secret: Annotated[str, Path(max_length=64)], db: DbSession) -> PlainTextResponse:
    """The due dates of one patron's open loans, as a calendar app subscribes to them.

    **No session: the secret in the address is the credential**, because a
    calendar app cannot sign in (`patron_access.open_feed`). The request
    record names the route's template, never the path (`logs.route_of`), so
    our own log never holds the secret. 404 for every secret that opens
    nothing, and everywhere patron accounts are off. 429 past
    `ratelimit.DUE_FEED_LIMIT`, counted per feed; a miss counts nowhere.

    **`private, no-store`**, as every per person download here: a shared cache
    that kept the document would go on serving it after the patron stopped
    the feed or made a new address.
    """
    account = patron_access.feed_account(db, secret)
    patron = db.get(Patron, account.patron_id) if account is not None else None
    if account is None or patron is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_NO_FEED)
    due_feed_limiter.check(f"feed:{account.id}")
    # A subclass with the calendar's media type, never a bare `Response`: in this
    # API that is the answer carrying nothing, and the guard in
    # tests/routers/test_auth.py::TestARouteThatSendsNoBodyDocumentsNone takes
    # every route annotated with it and refuses its declared content. The
    # subclass files it under tests/test_declared_media_types.py, which requires it.
    return PlainTextResponse(
        _due_calendar(db, patron, now()),
        media_type=due_calendar.MEDIA_TYPE,
        headers={"Cache-Control": "private, no-store"},
    )


def _due_calendar(db: Session, patron: Patron, at: datetime) -> str:
    """The patron's open loans that have a due date, each on its day where the library is.

    Read through `Loans.lent_to_patron` as the card is, so the feed lists what
    the card lists as out, and words each as the due soon notice does, in the
    library's language and with its own text where it has one.
    """
    voice = mail_text.voice(db)
    zone = fees.zone(db) or UTC
    mine = Loans.lent_to_patron(db, patron.id).open()
    out, _ = mine.page(0, CARD_LOANS_MAX, Loan.due_at.asc(), Loan.id.asc())
    dues = [_due(voice, loan, loan.due_at, zone) for loan in out if loan.due_at is not None]
    return due_calendar.document(dues, name=voice.library, stamp=at)


def _due(voice: mail_text.Voice, loan: Loan, due_at: datetime, zone: tzinfo) -> due_calendar.Due:
    """One loan's event: its due day, and its title or, for a copy removed since, the untitled word."""
    on = fees.local_date(due_at, zone)
    title = mail_text.datum(loan.book.title) if loan.book.deleted_at is None else None
    named = title or mail_text.say(voice, "overdue.untitled")
    summary = mail_text.say(voice, "dueSoon.entry", title=named, due=mail_text.long_date(voice, on))
    return due_calendar.Due(uid=f"loan-{loan.id}@endpaper", on=on, summary=summary)


#: What a refused email code says, as `_NO_ACCOUNT` does for an invite: one
#: sentence for no change waiting, a lapsed code and a wrong one.
_NO_EMAIL_CODE = "That code does not confirm an address. Ask for a new one."


@session_router.get("/contact", response_model=PatronContactOut, dependencies=[Depends(_at_home)])
def patron_contact(signed_in: SignedInAs, db: DbSession) -> PatronContactOut:
    """The signed in patron's own contact details, and the address waiting for its code. 403 at a Lectern."""
    account, patron = signed_in
    return _contact_out(db, account, patron)


def _contact_out(db: Session, account: PatronAccount, own: Patron) -> PatronContactOut:
    """The patron's contact as the patron reads it, from the row and never from the request."""
    # Built outright: `model_validate(patron)` fails on `email_by_code`, which
    # the row has no attribute for, and every contact route would answer 500.
    return PatronContactOut(
        email=own.email,
        phone=own.phone,
        street=own.street,
        house_number=own.house_number,
        postcode=own.postcode,
        city=own.city,
        pending_email=patron_access.waiting_email(account, now()),
        email_by_code=patron_access.mail_ready(db),
    )


@session_router.patch("/contact", response_model=PatronContactOut, dependencies=[Depends(_at_home)])
def patron_edit_contact(
    payload: PatronContactIn, signed_in: SignedInAs, db: DbSession, background: BackgroundTasks
) -> PatronContactOut:
    """Change the phone and postal address sent; null clears one. 403 at a Lectern.

    **The address on file is told** which of them changed and when, never the
    values (owner, Q299), as an admin's edit tells it: a session left open
    elsewhere could otherwise change them unnoticed. An email field, or any
    other, is refused with a 422.
    """
    account, patron = signed_in
    before = patron_access.contact_of(patron)
    patron_access.edit_own_contact(db, patron, payload.model_dump(exclude_unset=True))
    _notice, mails = patron_access.contact_notice(db, patron, before, now())
    db.commit()
    for parts in mails:
        post_mail(background, parts, partial(patrons.log_sent, patron.id, PatronMessageKind.CONTACT_CHANGED))
    return _contact_out(db, account, patron)


# `response_class` for `patron_reset_request`'s reason: no body.
@session_router.post(
    "/contact/email",
    status_code=status.HTTP_202_ACCEPTED,
    response_class=Response,
    dependencies=[Depends(_at_home)],
)
def patron_ask_email_change(
    payload: PatronEmailChangeIn, signed_in: SignedInAs, db: DbSession, background: BackgroundTasks
) -> Response:
    """Mail a code to the address asked for; the record keeps the old one until it comes back.

    409 without a mail server, where the address is changed at the desk; 400
    for an address the mail server will not take; 429 past
    `ratelimit.PATRON_EMAIL_LIMIT`. 403 at a Lectern. A new ask replaces the
    one waiting.

    **The current password first** (owner, Q298), counted against the name as
    `patron_change_password`'s old one is, with its answers: 400 `wrong_password`
    mails nothing, 429 while the name rests or is held.
    """
    account, patron = signed_in
    patron_email_limiter.check(f"ask:{patron.id}")
    if not patron_access.mail_ready(db):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The library cannot send mail, so the desk changes an email address.",
        )
    wrong = patron_access.check_own_password(db, account, payload.password, now())
    if wrong is not None:
        _refuse_change(db, wrong)
    code = patron_access.ask_email_change(db, account, payload.email, now())
    mail = patron_access.email_code_mail(db, patron.id, payload.email, code)
    if mail is None:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The library's mail server does not take that address.",
        )
    db.commit()
    post_mail(background, mail, partial(patrons.log_sent, patron.id, PatronMessageKind.EMAIL_CODE))
    return Response(status_code=status.HTTP_202_ACCEPTED)


@session_router.post(
    "/contact/email/confirm", response_model=PatronContactOut, dependencies=[Depends(_at_home)]
)
def patron_confirm_email_change(
    payload: PatronEmailCodeIn, signed_in: SignedInAs, db: DbSession, background: BackgroundTasks
) -> PatronContactOut:
    """Make the waiting address the patron's own, given its code, and tell the address it replaces.

    The old address is told when and never what to (owner, Q134's rule), off
    the request path. 400 for a code that confirms nothing, one sentence for
    every reason; 429 past `ratelimit.PATRON_EMAIL_LIMIT`. 403 at a Lectern.
    """
    account, patron = signed_in
    patron_email_limiter.check(f"confirm:{patron.id}")
    at = now()
    changed = patron_access.confirm_email_change(db, account, patron, payload.code, at)
    if isinstance(changed, patron_access.Refused):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_NO_EMAIL_CODE)
    notice = patron_access.email_changed_notice(db, patron, changed, at)
    db.commit()
    post_mail(background, notice, partial(patrons.log_sent, patron.id, PatronMessageKind.EMAIL_CHANGED))
    return _contact_out(db, account, patron)


#: The most loans one card lists of each kind. Retention bounds the history in
#: a library that keeps loans 90 days; this bounds it where an admin keeps
#: every loan, and the loan limit bounds what is out long before it.
CARD_LOANS_MAX: Final = 100


def restriction_out(found: circulation.Restriction | None) -> RestrictionOut | None:
    """The block in force as a card and the staff record show it: never its reason."""
    if found is None:
        return None
    return RestrictionOut.model_validate(found, from_attributes=True)


@session_router.get("/loans", response_model=PatronCardOut)
def patron_loans(signed_in: SignedInAs, db: DbSession) -> PatronCardOut:
    """The signed in patron's loans: those out, and those back that the library still keeps.

    **Their own and nobody else's** (`Loans.lent_to_patron`): a private copy
    lent to them shows its title and never where it stands; a copy removed
    since shows no title. History reaches back as far as the retention period
    and no further, and is empty for a patron who asks to be forgotten.
    Beside them, the loan and request limits of their own terms, never the
    category that sets them.
    """
    return _card(db, signed_in[1], now())


def _card(db: DbSession, patron: Patron, at: datetime) -> PatronCardOut:
    """This patron's card at `at`, each part read through `Loans.lent_to_patron`."""
    terms = _terms_by_shelf(db, patron)
    kept = circulation.retention(db).days
    mine = Loans.lent_to_patron(db, patron.id)
    out, _ = mine.open().page(0, CARD_LOANS_MAX, Loan.due_at.asc(), Loan.id.asc())
    cutoff = None if kept is None else at - timedelta(days=kept)
    back, total = mine.back_since(cutoff).page(0, CARD_LOANS_MAX, *lending.NEWEST_BACK_FIRST)

    def row(loan: Loan) -> PatronCardLoanOut:
        return _card_loan(db, loan, terms(loan.book.collection_id), at)

    return PatronCardOut(
        open=[row(loan) for loan in out],
        history=[row(loan) for loan in back],
        history_total=total,
        history_days=kept,
        forgets_returned_loans=patron.forgets_returned_loans,
        notices=PatronNotices(
            wants_pickup_mail=patron.wants_pickup_mail,
            wants_due_soon_mail=patron.wants_due_soon_mail,
            wants_expiry_mail=patron.wants_expiry_mail,
        ),
        # The borrower half, which no shelf sets (Q194), so the key with no collection.
        loan_limit=terms(None).max_concurrent_loans,
        request_limit=circulation.request_limit(db, patron.id).figure,
        refused_requests=serialisation.refused_requests_out(circulation.refused_requests(db, patron.id)),
        paid_by_others=serialisation.paid_by_others_out(fees.paid_for_by_others(db, patron.id)),
        restriction=restriction_out(circulation.restriction(db, patron.id, at)),
    )


@session_router.post("/loans/{loan_id}/renew", response_model=PatronCardLoanOut)
@refuses(status.HTTP_404_NOT_FOUND)
def patron_renew(loan_id: RowId, signed_in: SignedInAs, db: DbSession) -> PatronCardLoanOut:
    """Renew one of the patron's own open loans, under the loan rule exactly as the desk does.

    404 for a loan that is not this patron's, is back, or whose copy was
    removed, one answer for all three. A refusal of the rule is a 409 carrying
    its `code`, as at the desk (`lending.renew`).

    **Frozen first, then refused at the fee limit** (ticket 831): a late
    loan's fee is written before the limit is read, so the renewal that would
    take the balance to the limit is a 409 `fee_blocked`, the code a request at
    the limit answers (`circulation.may_file`), and nothing is written.
    The desk never refuses a renewal for fees; the patron is sent to it. A
    renewal stamps the terms the patron borrows under now (`fees.stamp`), as
    the desk's does. A renewal before the rule's wait is a 409 `too_soon`, and
    one past the hard due date is shortened to it, as at the desk.
    """
    at = now()
    loan = Loans.lent_to_patron(db, signed_in[1].id).open().with_id(loan_id)
    if loan is None or loan.book.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Loan not found.")
    rule = _terms(db, signed_in[1], loan.book.collection_id)
    # Frozen first, as at the desk: the renewal moves the due date past the
    # late days owed. A refusal below raises before the commit, and a renewal
    # that left the due date as it was rolls it back (`circulation.settle_due`),
    # so the fee is written only with a renewal.
    fees.freeze(db, loan, at)
    _refuse_at_the_fee_limit(db, signed_in[1].id)
    try:
        renewed = lending.extend(
            db,
            loan,
            at,
            rule.loan_period_days,
            rule.renewals_allowed,
            circulation.settle_due(db, loan, rule, at),
            wanted=lending.wanted(db, loan.book, at, library_today=circulation.library_today(db, at)),
            wait=circulation.renewal_wait(db, rule),
            door=LoanDoor.SELF_SERVICE,
        )
    except lending.RenewalRefused as refused:
        _count_the_refusal(db, loan, refused, at)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail={"message": str(refused), "code": refused.code}
        ) from refused
    if renewed:
        fees.stamp(db, loan, loan.book)
        db.commit()
    else:
        db.rollback()
    return _card_loan(db, loan, rule, at)


def _refuse_at_the_fee_limit(db: Session, patron_id: int) -> None:
    """A 409 `fee_blocked` where this patron's balance, the fee just frozen
    included, is at the library's limit. Rolled back first, so the fee is
    written only with a renewal; the message names no amount, as a Lectern
    stands in a public room."""
    if fees.at_the_limit(db, patron_id):
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": _REQUEST_REFUSALS["fee_blocked"], "code": "fee_blocked"},
        )


def _count_the_refusal(db: Session, loan: Loan, refused: lending.RenewalRefused, at: datetime) -> None:
    """Keep the count of a refused renewal, and nothing else the attempt wrote. Commits.

    As at the desk: the fee frozen first is rolled back with the renewal, and
    the count alone is committed, since the route raises and the request's
    session would otherwise throw it away.
    """
    db.rollback()
    lending.count_refusal(db, loan, refused, at)
    db.commit()


def _card_loan(db: DbSession, loan: Loan, rule: circulation.Rule, at: datetime) -> PatronCardLoanOut:
    """One loan on the card with what `rule` still allows on it: the renewals
    left, and while any are, when the rule's wait lets the first of them come,
    and whether the loan is already due at the hard due date, where a renewal
    would add nothing (`circulation.at_hard_due_date`)."""
    left = lending.renewals_left(loan, rule.loan_period_days, rule.renewals_allowed)
    waits = lending.renewable_from(loan, at, circulation.renewal_wait(db, rule)) if left else None
    capped = left > 0 and circulation.at_hard_due_date(db, loan, rule, at)
    return serialisation.patron_card_loan(loan, at, left, waits, at_hard_due_date=capped)


def _terms(db: DbSession, patron: Patron, collection_id: int | None) -> circulation.Rule:
    """The terms this patron borrows a copy filed in `collection_id` under now,
    as the desk reads them (`circulation.borrower_terms`), so the card and a
    renewal here agree with it."""
    terms = circulation.borrower_terms(db, patron.id, None, collection_id=collection_id)
    return terms or circulation.fallback_terms(db, collection_id)


def _terms_by_shelf(db: DbSession, patron: Patron) -> Callable[[int | None], circulation.Rule]:
    """`_terms` for this patron, read once per collection rather than once per
    loan: a card lists up to `CARD_LOANS_MAX` twice over, from few shelves."""
    read: dict[int | None, circulation.Rule] = {}

    def terms(collection_id: int | None) -> circulation.Rule:
        if collection_id not in read:
            read[collection_id] = _terms(db, patron, collection_id)
        return read[collection_id]

    return terms


@session_router.get("/fees", response_model=PatronOwnFeesOut)
def patron_fees(signed_in: SignedInAs, db: DbSession) -> PatronOwnFeesOut:
    """The signed in patron's own money with the library: what is left, each
    fee with what was paid and forgiven on it, each late loan's estimate and
    its terms, and their receipts and refunds (ticket 831, design section 8).

    **Their own and nobody else's**: the fees, receipts and refunds name the
    session's patron, and a fee's title comes off `Shelf.charged_to_patron`,
    so a private copy they borrowed is named to them and never where it
    stands. **No category, no rule key, and nobody who charged, took, waived
    or voided** (owner, Q144), nor a hand charge's reason or the fee log.
    Empty outside library mode, where the door is 404 anyway.
    """
    at = now()
    patron = signed_in[1]
    owing = fees.balance(db, patron.id)
    code = fees.currency(db)
    open_loans, _ = Loans.lent_to_patron(db, patron.id).open().page(0, CARD_LOANS_MAX, Loan.due_at.asc())
    return PatronOwnFeesOut(
        currency=code,
        currency_exponent=None if code is None else EXPONENTS[code],
        owed_minor=fees.total_owed(owing),
        blocked=fees.at_the_limit(db, patron.id),
        fees=_fees_out(db, patron.id, owing),
        late=[_late_out(estimate) for estimate in fees.estimates(db, open_loans, at)],
        receipts=_receipts_out(db, patron.id),
        refunds=[_refund_out(refund) for refund in fees.refunds_of(db, patron.id)],
    )


@session_router.get("/guaranteed", response_model=PatronGuaranteedListOut, dependencies=[Depends(_at_home)])
def patron_guaranteed(signed_in: SignedInAs, db: DbSession) -> PatronGuaranteedListOut:
    """Each patron the signed in patron answers for (ticket 885, owner Q403):
    their first name, their open loans and their open fees.

    **Only those whose `guarantor_id` names the session's patron**, read off
    the session and never the request, and nothing of them past the loans and
    the fees (`PatronGuaranteedOut`). Loans through `Loans.lent_to_patron` and
    fee titles through `Shelf.charged_to_patron`, each keyed by the child, as
    the child's own card reads them. The guarantor pays at the desk; nothing
    here writes. **At home only** (`_at_home`): a Lectern stands in a public
    room, and the child's debt is not the room's to read.
    """
    at = now()
    code = fees.currency(db)
    return PatronGuaranteedListOut(
        currency=code,
        currency_exponent=None if code is None else EXPONENTS[code],
        guaranteed=[_guaranteed_out(db, child, at) for child in patrons.children_of(db, signed_in[1].id)],
    )


def _guaranteed_out(db: Session, child: Patron, at: datetime) -> PatronGuaranteedOut:
    """One child's open loans and open fees, as `patron_guaranteed` serves them."""
    terms = _terms_by_shelf(db, child)
    out, _ = (
        Loans.lent_to_patron(db, child.id).open().page(0, CARD_LOANS_MAX, Loan.due_at.asc(), Loan.id.asc())
    )
    # Open fees alone: what was paid off is the child's history, not a debt to answer for.
    owing = [row for row in fees.balance(db, child.id) if row.owed_minor > 0]
    return PatronGuaranteedOut(
        name=_first_name(child),
        loans=[_card_loan(db, loan, terms(loan.book.collection_id), at) for loan in out],
        fees=_fees_out(db, child.id, owing),
        owed_minor=fees.total_owed(owing),
    )


def _fees_out(db: Session, patron_id: int, owing: list[fees.Owing]) -> list[PatronFeeOut]:
    """Each fee as the patron reads it, titled through `Shelf.charged_to_patron`. Three statements."""
    due = fees.refund_due(db, [row.fee.id for row in owing])
    titles = _titles_charged(db, patron_id)
    return [
        PatronFeeOut(
            id=row.fee.id,
            kind=row.fee.kind,
            title=None if row.fee.loan_id is None else titles.get(row.fee.loan_id),
            currency=row.fee.currency,
            amount_minor=row.fee.amount_minor,
            paid_minor=row.paid_minor,
            forgiven_minor=row.forgiven_minor,
            owed_minor=row.owed_minor,
            late_days=row.fee.late_days,
            charged_days=row.fee.charged_days,
            charged_at=row.fee.charged_at,
            refund_due_minor=due.get(row.fee.id, 0),
        )
        for row in owing
    ]


def _titles_charged(db: Session, patron_id: int) -> dict[int, str]:
    """The title of the copy each of this patron's fees is for, by loan id;
    none for a copy since removed.

    **The join names the patron again**, as `Shelf.charged_to_patron` asks:
    the shelf is every copy one of their fees is for, and a copy carries
    other borrowers' loans and fees too."""
    rows = (
        Shelf.charged_to_patron(db, patron_id)
        .select(Loan.id, Book.title)
        .join(Loan, Loan.book_id == Book.id)
        .join(Fee, and_(Fee.loan_id == Loan.id, Fee.patron_id == patron_id))
        .filter(Book.deleted_at.is_(None))
    )
    return dict(rows)


def _late_out(estimate: fees.Estimate) -> PatronLateLoanOut:
    """One late loan, off `Loans.lent_to_patron`, with its rule's effects and nothing that keys it."""
    loan, rule = estimate.loan, estimate.rule
    return PatronLateLoanOut(
        loan_id=loan.id,
        title=None if loan.book.deleted_at is not None else loan.book.title,
        due_at=loan.due_at,
        so_far_minor=estimate.so_far_minor,
        terms=PatronFeeTermsOut(
            amount_minor=rule.amount_minor,
            per=rule.per,
            grace_days=rule.grace_days,
            cap_minor=rule.cap_minor,
            skips_closed_days=bool(rule.skip_closed_days),
        ),
    )


def _receipts_out(db: Session, patron_id: int) -> list[PatronReceiptOut]:
    """The patron's receipts with what each put toward which fee; nobody who took or voided one."""
    receipts = fees.receipts_of(db, patron_id)
    paid = fees.paid_on(db, [receipt.id for receipt in receipts])
    return [
        PatronReceiptOut(
            id=receipt.id,
            currency=receipt.currency,
            total_minor=receipt.total_minor,
            method=receipt.method,
            taken_at=receipt.taken_at,
            voided_at=receipt.voided_at,
            lines=[
                PatronReceiptLineOut(fee_id=line.fee_id, amount_minor=line.amount_minor)
                for line in paid[receipt.id]
            ],
        )
        for receipt in receipts
    ]


def _refund_out(refund: Refund) -> PatronRefundOut:
    """One refund the patron was given; nobody who gave or voided it."""
    return PatronRefundOut(
        id=refund.id,
        fee_id=refund.fee_id,
        currency=refund.currency,
        amount_minor=refund.amount_minor,
        method=refund.method,
        given_at=refund.given_at,
        voided_at=refund.voided_at,
    )


@session_router.put("/forgetting", response_model=PatronCardOut)
def patron_set_forgetting(payload: PatronForgetting, signed_in: SignedInAs, db: DbSession) -> PatronCardOut:
    """Turn "forget my returned loans" on or off, and answer the card as it now reads.

    On takes the patron off every loan already back at once, and off each
    later one at its return (`lending.set_forgetting`).
    """
    at = now()
    patron = signed_in[1]
    lending.set_forgetting(db, patron, payload.forgets_returned_loans, at)
    db.commit()
    return _card(db, patron, at)


#: A plain string for `_mails_chosen_at_home`'s refusal, as `_NOT_AT_A_LECTERN` is.
_MAILS_NOT_AT_A_LECTERN: Final = "Your mails are chosen at home, never at a Lectern."


@refuses(status.HTTP_403_FORBIDDEN)
def _mails_chosen_at_home(session: SignedInPatron) -> None:
    """403 for a session opened at a Lectern, as `_at_home` is (ticket 878).

    A Lectern is a shared terminal: without this, a passer by at a card left
    signed in could switch a patron's mails off, and nothing would tell them.
    """
    if session.device_id is not None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_MAILS_NOT_AT_A_LECTERN)


@session_router.put("/notices", response_model=PatronCardOut, dependencies=[Depends(_mails_chosen_at_home)])
def patron_set_notices(payload: PatronNotices, signed_in: SignedInAs, db: DbSession) -> PatronCardOut:
    """Choose which courtesy mails the patron takes, and answer the card as it now reads (ticket 878).

    A mail turned off is passed over by its notice from the next run; turned
    back on, what is still due is told then. 403 at a Lectern.
    """
    patron = signed_in[1]
    for field, wanted in payload.model_dump().items():
        setattr(patron, field, wanted)
    db.commit()
    return _card(db, patron, now())


#: What each refused request says, with its `code` for the page. The limit's
#: refusal states the effect, never the patron's category (Q144 of ticket 841);
#: phase 6 of ticket 841 has it name which limit, and no figure, which My card
#: shows beside it.
#: The card's three send the patron to the desk as the limit does (Q145), since
#: only the desk can renew a card, take a fee or lift a block.
_REQUEST_REFUSALS: dict[str, str] = {
    "card_expired": "Your library card has expired. Please see the desk.",
    "patron_blocked": "Your card is blocked from borrowing. Please see the desk.",
    "fee_blocked": "There are fees to settle on your card. Please see the desk.",
    "request_limit": "You have reached your limit of open requests. Please see the desk.",
    "already_requested": "You have already asked for this title.",
    "already_has_it": "You have this title out already.",
    "not_holdable": "This title is not lent, so it cannot be asked for.",
    "no_copy_in": "No copy of this title can be put aside just now.",
}


@session_router.post("/requests", response_model=PatronRequestOut, status_code=status.HTTP_201_CREATED)
@refuses(status.HTTP_404_NOT_FOUND)
def patron_request(
    payload: PatronRequestIn, signed_in: SignedInAs, session: SignedInPatron, db: DbSession
) -> PatronRequestOut:
    """Ask for a title to be put aside at the desk, or to wait in its queue, from home or at a Lectern.

    The copy named is how the patron found the title; the library puts aside
    the first copy in by shelf that a patron may borrow
    (`circulation.copy_to_put_aside`), as a `patron` pickup the fetch inbox
    reads (Q33, Q51). **Where every copy is out the patron joins the title's
    queue** (ticket 843, Q179), and the answer is `outcome: "hold"` with
    their place in it. 429 past the patron's hourly asks
    (`ratelimit.PATRON_REQUEST_LIMIT`), counted first. 404 for a copy the
    public catalogue does not show, for every reason, an unpublished
    catalogue included, as `routers/public.get_public_book` answers. 409 with
    a `code` otherwise: `card_expired`, `patron_blocked`, `fee_blocked`, `already_has_it`,
    `request_limit` and `already_requested` from `circulation.may_file`,
    which every patron's door asks; `not_holdable` for a title no copy of
    which may be lent; and `no_copy_in` where a copy was taken by another
    request at the same moment. The filing is `circulation.file_request`'s,
    which the card typed at a Lectern shares.
    """
    patron = signed_in[1]
    patron_request_limiter.check(f"patron:{patron.id}")
    book = _public_copy(db, payload.book_id)
    at = now()
    filed = circulation.file_request(db, patron.id, book.instance_id, circulation.PATRON_DOOR, at)
    if isinstance(filed, str):
        db.commit()  # keeps the request limit count a refusal leaves (REQ8), and nothing else
        _refuse_request(filed)
    if session.device_id is not None:
        tallies.count(db, tallies.Measure.LECTERN_REQUEST, at)
    db.commit()
    return _filed_out(db, filed, at)


def _filed_out(db: Session, filed: Pickup | Hold, at: datetime) -> PatronRequestOut:
    """What the patron is told of a request filed: the copy's room, or their place in the queue."""
    if isinstance(filed, Pickup):
        in_building = lending.is_reading_room(filed.book)
        return PatronRequestOut(requested_at=filed.requested_at, in_building=in_building)
    place = lending.positions(db, [filed.id], at)[filed.id]
    return PatronRequestOut(outcome="hold", requested_at=filed.placed_at, position=place)


@session_router.post("/requests/withdraw", status_code=status.HTTP_204_NO_CONTENT)
@refuses(status.HTTP_404_NOT_FOUND)
def patron_withdraw_request(payload: PatronRequestIn, signed_in: SignedInAs, db: DbSession) -> None:
    """Withdraw the patron's own live request for the title of this copy, freeing the copy put aside.

    By any copy of the title, as the request named one. **Their place in the
    title's queue too**, whoever placed it, as My card's cancel ends it.
    404, as the request answers, for a copy the public catalogue does not
    show, and where the patron holds neither a live request of their own for
    the title nor a place in its queue: a pickup the desk or an approval
    filed is the desk's to close (`lending.cancel_for_patron`). Never counted
    against `ratelimit.PATRON_REQUEST_LIMIT`, since it only gives a copy back.
    """
    patron = signed_in[1]
    book = _public_copy(db, payload.book_id)
    if circulation.withdraw_request(db, patron.id, book.instance_id, now()) == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No request for this title")
    db.commit()


@session_router.post("/reports", status_code=status.HTTP_204_NO_CONTENT)
@refuses(status.HTTP_404_NOT_FOUND)
def patron_report_a_problem(payload: RecordReportIn, signed_in: SignedInAs, db: DbSession) -> None:
    """Tell the library what is wrong with the record of a copy, from home or at a Lectern (ticket 887).

    Stored for staff, who read it under the Maintain page and clear it there
    (`routers/record_reports.py`, Q357). The patron is told nothing more
    than that it arrived (Q359). 429 past `ratelimit.RECORD_REPORT_LIMIT`,
    counted first; 404 for a copy the public catalogue does not show, as the
    request answers.
    """
    patron = signed_in[1]
    record_report_limiter.check(f"patron:{patron.id}")
    book = _public_copy(db, payload.book_id)
    db.add(RecordReport(book_id=book.id, patron_id=patron.id, body=payload.body, reported_at=now()))
    db.commit()


@session_router.get(
    "/suggestions",
    response_model=OwnSuggestionsOut,
    dependencies=[Depends(suggestions_taken), Depends(_at_home)],
)
def patron_suggestions(signed_in: SignedInAs, db: DbSession) -> OwnSuggestionsOut:
    """The titles the signed in patron suggested the library buy, latest first, with their state (Q401)."""
    return OwnSuggestionsOut(suggestions=own_suggestions(db, signed_in[1].id))


@session_router.post(
    "/suggestions",
    response_model=OwnSuggestionOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(suggestions_taken), Depends(_at_home)],
)
def patron_suggest(payload: SuggestionIn, signed_in: SignedInAs, db: DbSession) -> OwnSuggestionOut:
    """Suggest a title for the library to buy (ticket 879), from home alone.

    **403 at a Lectern**, both routes: the page offers the form at home only,
    and a session left open in a public room must not send in the patron's
    name. **Stored as tidied text and never as a `Book`**, so nothing reaches
    the catalogue. Staff decide it under the Maintain page
    (`routers/purchase_suggestions.py`). 429 past `ratelimit.SUGGESTION_LIMIT`,
    counted first.
    """
    patron = signed_in[1]
    suggestion_limiter.check(f"patron:{patron.id}")
    row = PurchaseSuggestion(patron_id=patron.id, **payload.model_dump(), suggested_at=now())
    db.add(row)
    db.commit()
    return OwnSuggestionOut.model_validate(row, from_attributes=True)


@session_router.get("/holds", response_model=PatronHoldsOut)
def patron_holds(signed_in: SignedInAs, db: DbSession) -> PatronHoldsOut:
    """The titles the signed in patron waits for, first placed first, each with their place in its queue.

    **Their own and nobody else's** (`lending.awaited_by`, rooted at
    `Shelf.held_for_patron`): a title and an author, the dates the patron
    set, and their position as a number, never how many wait behind them or
    who (843 design, sections 5 and 7). A hold a copy filled is its pickup,
    and is not listed.
    """
    return _waiting_list(db, signed_in[1].id, now())


def _waiting_list(db: Session, patron_id: int, at: datetime) -> PatronHoldsOut:
    """The patron's Waiting list as `patron_holds` answers it, read at `at`."""
    awaited = lending.awaited_by(db, patron_id, at)
    places = lending.positions(db, [hold.id for hold, _ in awaited], at)
    return PatronHoldsOut(
        waiting=[_hold_out(hold, copy, places[hold.id]) for hold, copy in awaited if hold.id in places]
    )


def _hold_out(hold: Hold, copy: Book, position: int) -> PatronHoldOut:
    """One waiting hold as the patron reads it: the title off a copy, and nothing else of the copy."""
    return PatronHoldOut(
        id=hold.id,
        title=copy.title,
        author=copy.author,
        placed_at=hold.placed_at,
        position=position,
        not_wanted_after=hold.not_wanted_after,
        suspended_until=hold.suspended_until,
    )


@session_router.delete("/holds/{hold_id}", status_code=status.HTTP_204_NO_CONTENT)
@refuses(status.HTTP_404_NOT_FOUND)
def patron_cancel_hold(hold_id: RowId, signed_in: SignedInAs, db: DbSession) -> None:
    """Leave the queue of one title the patron waits for: their place is given up for good.

    404 for a hold that is not this patron's and for one that no longer
    waits, one answer for both, so no patron learns another's hold ids.
    Whoever placed it, the desk included: the place is the patron's.
    """
    hold = _own_hold(db, hold_id, signed_in[1].id)
    try:
        lending.cancel_hold(db, hold, now(), by_user_id=None)
    except lending.HoldRefused as refused:
        db.rollback()
        raise _hold_not_found() from refused
    db.commit()


@session_router.put("/holds/{hold_id}", response_model=PatronHoldsOut)
@refuses(status.HTTP_404_NOT_FOUND)
def patron_set_hold_dates(
    hold_id: RowId, payload: PatronHoldDates, signed_in: SignedInAs, db: DbSession
) -> PatronHoldsOut:
    """Suspend a hold until a date, and set the last day the title is still wanted; the place is kept.

    Both dates are written as sent (`lending.set_hold_dates`), and the answer
    is the Waiting list as it now reads. 404 as `patron_cancel_hold` gives
    it: another patron's hold, an unknown one and one that no longer waits
    are one answer. 409 `date_past` for a not wanted after date before
    today, which would end the hold: leaving is the DELETE. 409
    `pause_after_end` for a pause past the not wanted after date. 422
    `pause_too_long` for a pause past the admin's cap (owner, Q270).
    """
    at = now()
    patron_id = signed_in[1].id
    hold = _own_hold(db, hold_id, patron_id)
    try:
        lending.set_hold_dates(
            db, hold, at, suspended_until=payload.suspended_until, not_wanted_after=payload.not_wanted_after
        )
    except lending.HoldRefused as refused:
        db.rollback()
        raise _dates_refused(refused) from refused
    db.commit()
    return _waiting_list(db, patron_id, at)


def _own_hold(db: Session, hold_id: int, patron_id: int) -> Hold:
    """This patron's hold by its id, or the one 404 for any hold that is not theirs or does not exist."""
    hold = db.scalar(select(Hold).where(Hold.id == hold_id, Hold.patron_id == patron_id))
    if hold is None:
        raise _hold_not_found()
    return hold


def _hold_not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Hold not found")


#: The refusals of a pair of dates the patron can correct, each a 409 with its code.
_CORRECTABLE_DATES: Final = frozenset({lending.DATE_PAST, lending.PAUSE_AFTER_END})


def _dates_refused(refused: lending.HoldRefused) -> Exception:
    """A 409 for dates the patron can correct, its code beside its message; a pause past the cap
    a 422 (`_pause_too_long`); else the hold's one 404."""
    if refused.code == lending.PAUSE_TOO_LONG:
        return _pause_too_long(refused)
    if refused.code not in _CORRECTABLE_DATES:
        return _hold_not_found()
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT, detail={"message": refused.message, "code": refused.code}
    )


def _pause_too_long(refused: lending.HoldRefused) -> RequestValidationError:
    """A pause past the cap (owner, Q270) as a 422 validation entry on `suspended_until`: the
    schema types a 422 `detail` as an array (`routers.fees._refused`), so not a dict."""
    return RequestValidationError(
        [{"type": refused.code, "loc": ("body", "suspended_until"), "msg": refused.message}]
    )


# ── The patron's own private list (ticket 886) ────────────────────────────────

#: A plain string: a declared 404 carries no mapping (`schemas.common.Refusal`).
_NOT_LISTED: Final = "Not on your list"


@session_router.get("/list", response_model=PatronListOut)
def patron_list(signed_in: SignedInAs, db: DbSession) -> PatronListOut:
    """The titles on the signed in patron's own private list, the latest kept first.

    **Their own and nobody else's**: the rows are read for the session's
    patron alone. **Only the titles the public catalogue shows now**: an
    entry whose title it no longer shows is left out and kept, and is listed
    again once a copy is public again.
    """
    patron_id = signed_in[1].id
    titles = _shown_titles(db, patron_id)
    rows = db.scalars(
        select(PatronListEntry)
        .where(PatronListEntry.patron_id == patron_id)
        .order_by(PatronListEntry.added_at.desc(), PatronListEntry.id.desc())
    )
    return PatronListOut(
        titles=[_listed_out(row, titles[row.instance_id]) for row in rows if row.instance_id in titles]
    )


def _shown_titles(db: Session, patron_id: int) -> dict[int, tuple[str, str | None]]:
    """The patron's listed titles the public catalogue shows, none while it is unpublished.

    **The publish switch first**, for `_public_copy`'s reason: an unpublished
    catalogue names no title to anybody, through a list or otherwise.
    """
    if not settings_store.public_catalogue_is_published(db):
        return {}
    return titles_listed_by(db, patron_id)


def _listed_out(row: PatronListEntry, named: tuple[str, str | None]) -> PatronListedOut:
    title, author = named
    return PatronListedOut(id=row.id, title=title, author=author, added_at=row.added_at)


@session_router.post("/list", response_model=PatronListedOut)
@refuses(status.HTTP_404_NOT_FOUND)
def patron_list_add(payload: PatronRequestIn, signed_in: SignedInAs, db: DbSession) -> PatronListedOut:
    """Keep the title of this copy on the patron's own list; a title already there answers its entry.

    By the title, so any copy of it names the one entry. 404 for a copy the
    public catalogue does not show, for every reason, as the request answers
    (`_public_copy`). 409 `list_full` at `models.PATRON_LIST_MAX` titles: the
    patron chooses which to let go. 429 past the patron's hourly adds
    (`ratelimit.PATRON_LIST_LIMIT`), counted first.
    """
    patron_id = signed_in[1].id
    patron_list_limiter.check(f"patron:{patron_id}")
    book = _public_copy(db, payload.book_id)
    named = (book.title, book.author)
    kept = _entry_for(db, patron_id, book.instance_id) or _keep(db, patron_id, book.instance_id)
    return _listed_out(kept, named)


def _entry_for(db: Session, patron_id: int, instance_id: int) -> PatronListEntry | None:
    return db.scalar(
        select(PatronListEntry).where(
            PatronListEntry.patron_id == patron_id, PatronListEntry.instance_id == instance_id
        )
    )


def _keep(db: Session, patron_id: int, instance_id: int) -> PatronListEntry:
    """A new entry for this title, or the 409 at the list's bound.

    **The bound counts the titles the patron is shown** (`_shown_titles`), not
    every stored entry: an entry the catalogue hides is one the patron cannot
    see to remove, so counting it would refuse them with a list they cannot
    prune. The count and the insert are two statements, so two adds at once
    may each pass it by one. **A second tap racing the first meets the unique
    index**, and answers the entry the first wrote rather than a 500.
    """
    if len(_shown_titles(db, patron_id)) >= PATRON_LIST_MAX:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "Your list is full. Remove a title to keep another.", "code": "list_full"},
        )
    entry = PatronListEntry(patron_id=patron_id, instance_id=instance_id, added_at=now())
    db.add(entry)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raced = _entry_for(db, patron_id, instance_id)
        if raced is None:
            raise
        return raced
    return entry


@session_router.delete("/list/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
@refuses(status.HTTP_404_NOT_FOUND)
def patron_list_remove(entry_id: RowId, signed_in: SignedInAs, db: DbSession) -> None:
    """Take one title off the patron's own list.

    404 for an entry that is not this patron's and for one already gone, one
    answer for both, so no patron learns another's entry ids.
    """
    removed = db.execute(
        delete(PatronListEntry).where(
            PatronListEntry.id == entry_id, PatronListEntry.patron_id == signed_in[1].id
        )
    )
    if cast(CursorResult[Any], removed).rowcount == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_LISTED)
    db.commit()


def _public_copy(db: Session, book_id: int) -> Book:
    """The copy the public catalogue shows by this id, or 404 for every reason it does not.

    **The publish switch first**, as `routers/public.public_reader` asks it:
    without it a patron of an unpublished catalogue would read which ids are
    public by 404 against 201 or 409.
    """
    published = settings_store.public_catalogue_is_published(db)
    book = Shelf.seen_by_the_public(db).where(Book.id == book_id).first() if published else None
    if book is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Book not found")
    return book


def _refuse_request(reason: str) -> NoReturn:
    """A 409 carrying `reason` as its `code`, worded by `_REQUEST_REFUSALS`."""
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={"message": _REQUEST_REFUSALS[reason], "code": reason},
    )
