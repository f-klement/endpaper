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
from datetime import datetime, timedelta
from typing import Annotated, Final, NoReturn

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import circulation
import fees
import lending
import logs
import mail_text
import mailer
import notifications
import patron_access
import serialisation
import settings_store
from accounts import now
from auth import (
    LECTERN_HEADER,
    create_patron_token,
    live_lectern,
    oauth2_scheme,
    patron_claims,
    request_is_https,
)
from database import SessionLocal, hold_book_ceilings
from dependencies import DbSession, RowId
from enums import HoldSource, PasswordSetVia, PickupSource, SettingKey
from lending import Loans
from models import Book, Fee, Hold, Loan, Patron, PatronAccount, PatronSession, Pickup, Refund
from money import EXPONENTS
from ratelimit import (
    client_address,
    login_key,
    login_limiter,
    patron_code_limiter,
    patron_request_limiter,
    patron_reset_request_limiter,
    patron_sign_in_failure_limiter,
)
from refusals import refuses
from routers.auth import post_mail
from schemas import (
    PatronCardLoanOut,
    PatronCardOut,
    PatronFeeOut,
    PatronFeeTermsOut,
    PatronForgetting,
    PatronHoldDates,
    PatronHoldOut,
    PatronHoldsOut,
    PatronJoin,
    PatronJoinedOut,
    PatronLateLoanOut,
    PatronMeOut,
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
)
from shelf import Shelf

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
@refuses(status.HTTP_401_UNAUTHORIZED)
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
    for config, subject, body in asked.mails:
        try:
            mailer.send(config, subject, body)
        except Exception as error:  # noqa: BLE001  one mail's failure is not the next one's
            logger.error(
                "Could not send a patron's reset code: %s",
                type(error).__name__,
                extra=logs.event("patron_mail.failed", error=type(error).__name__),
            )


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
    post_mail(background, patron_access.password_notice(db, result))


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


@session_router.get("/me", response_model=PatronMeOut)
def patron_me(signed_in: SignedInAs, db: DbSession) -> PatronMeOut:
    """The signed in patron's first name, when and how their password was last
    set, and the registration's end where the library prints it on cards (Q57)."""
    account, patron = signed_in
    dated = settings_store.get_bool(db, SettingKey.CARD_SHOWS_VALID_UNTIL)
    return PatronMeOut(
        first_name=_first_name(patron),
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
        post_mail(background, patron_access.password_notice(db, account))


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


#: The most loans one card lists of each kind. Retention bounds the history in
#: a library that keeps loans 90 days; this bounds it where an admin keeps
#: every loan, and the loan limit bounds what is out long before it.
CARD_LOANS_MAX: Final = 100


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
        rule = terms(loan.book.collection_id)
        left = lending.renewals_left(loan, rule.loan_period_days, rule.renewals_allowed)
        return serialisation.patron_card_loan(loan, at, left)

    return PatronCardOut(
        open=[row(loan) for loan in out],
        history=[row(loan) for loan in back],
        history_total=total,
        history_days=kept,
        forgets_returned_loans=patron.forgets_returned_loans,
        # The borrower half, which no shelf sets (Q194), so the key with no collection.
        loan_limit=terms(None).max_concurrent_loans,
        request_limit=circulation.request_limit(db, patron.id).figure,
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
    the desk's does.
    """
    at = now()
    loan = Loans.lent_to_patron(db, signed_in[1].id).open().with_id(loan_id)
    if loan is None or loan.book.deleted_at is not None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Loan not found.")
    rule = _terms(db, signed_in[1], loan.book.collection_id)
    # Frozen first, as at the desk: the renewal moves the due date past the
    # late days owed. A refusal below raises before the commit, so the fee is
    # written only with the renewal.
    fees.freeze(db, loan, at)
    _refuse_at_the_fee_limit(db, signed_in[1].id)
    try:
        lending.extend(
            db,
            loan,
            at,
            rule.loan_period_days,
            rule.renewals_allowed,
            lambda due: circulation.on_an_open_day(db, due),
            wanted=lending.wanted(db, loan.book, at, library_today=circulation.library_today(db, at)),
        )
    except lending.RenewalRefused as refused:
        _count_the_refusal(db, loan, refused, at)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail={"message": str(refused), "code": refused.code}
        ) from refused
    fees.stamp(db, loan, loan.book)
    db.commit()
    left = lending.renewals_left(loan, rule.loan_period_days, rule.renewals_allowed)
    return serialisation.patron_card_loan(loan, at, left)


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


#: What each refused request says, with its `code` for the page. The limit's
#: refusal states the effect, never the patron's category (Q144 of ticket 841);
#: phase 6 of ticket 841 has it name which limit, and no figure, which My card
#: shows beside it.
#: The card's two send the patron to the desk as the limit does (Q145), since
#: only the desk can renew a card or take a fee.
_REQUEST_REFUSALS: dict[str, str] = {
    "card_expired": "Your library card has expired. Please see the desk.",
    "fee_blocked": "There are fees to settle on your card. Please see the desk.",
    "request_limit": "You have reached your limit of open requests. Please see the desk.",
    "already_requested": "You have already asked for this title.",
    "already_has_it": "You have this title out already.",
    "not_holdable": "This title is not lent, so it cannot be asked for.",
    "no_copy_in": "No copy of this title can be put aside just now.",
}

#: The patron's refusal for each refusal of `lending.place_hold` the door can
#: meet. The limit is worded as `circulation.may_file` words it, which counted
#: it first under the same lock. Waiting already is the title asked for.
#: Indexed, never read with a default: a code missing here is a 500 a test
#: sees, where a default would word it as some other refusal.
_HOLD_REFUSALS: dict[str, str] = {
    lending.NOT_HOLDABLE: "not_holdable",
    lending.ALREADY_HAS_IT: "already_has_it",
    lending.ALREADY_WAITING: "already_requested",
    lending.REQUEST_LIMIT: "request_limit",
}

#: How many copies one ask tries, in shelf order, before answering `no_copy_in`:
#: the first may be taken by another patron's ask while this one waits on its
#: hold, and the next in is then as good. Two, so an ask never walks a shelf.
_CHOICES: Final = 2


@session_router.post("/requests", response_model=PatronRequestOut, status_code=status.HTTP_201_CREATED)
@refuses(status.HTTP_404_NOT_FOUND)
def patron_request(payload: PatronRequestIn, signed_in: SignedInAs, db: DbSession) -> PatronRequestOut:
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
    a `code` otherwise: `card_expired`, `fee_blocked`, `already_has_it`,
    `request_limit` and `already_requested` from `circulation.may_file`,
    which every patron's door asks; `not_holdable` for a title no copy of
    which may be lent; and `no_copy_in` where a copy was taken by another
    request at the same moment.
    """
    patron = signed_in[1]
    patron_request_limiter.check(f"patron:{patron.id}")
    book = _public_copy(db, payload.book_id)
    at = now()
    # Before counting, so two requests at once count each other on Postgres:
    # the row lock every settlement and lend takes on the patron first.
    fees.hold_patron(db, patron.id)
    refusal = circulation.may_file(db, patron.id, book.instance_id, at)
    if refusal is not None:
        db.rollback()
        _refuse_request(refusal)
    filed = _put_aside(db, book.instance_id, patron.id, at) or _join_the_queue(
        db, book.instance_id, patron.id, at
    )
    db.commit()
    return _filed_out(db, filed, at)


def _filed_out(db: Session, filed: Pickup | Hold, at: datetime) -> PatronRequestOut:
    """What the patron is told of a request filed: the copy's room, or their place in the queue."""
    if isinstance(filed, Pickup):
        in_building = lending.is_reading_room(filed.book)
        return PatronRequestOut(requested_at=filed.requested_at, in_building=in_building)
    place = lending.positions(db, [filed.id], at)[filed.id]
    return PatronRequestOut(outcome="hold", requested_at=filed.placed_at, position=place)


def _join_the_queue(db: Session, instance_id: int, patron_id: int, at: datetime) -> Pickup | Hold:
    """The patron's place in the title's queue, flushed, or a copy put aside where one came in meanwhile.

    **Under the patron's figure** though `circulation.may_file` counted it
    already under the same row lock, so the count agrees and refuses
    nothing new: `lending.Placing` takes no place without one. Every refusal ends
    the ask as a 409, worded by `_HOLD_REFUSALS`; an `IntegrityError` is a
    copy or a place taken at the same moment, as `_put_aside` reads one.
    """
    placing = lending.Placing(
        patron_id=patron_id,
        source=HoldSource.PATRON,
        pickup_source=PickupSource.PATRON,
        placed_by_user_id=None,
        limit=circulation.request_limit(db, patron_id),
    )
    try:
        return lending.place_hold(db, instance_id, placing, at)
    except lending.HoldRefused as refused:
        db.rollback()
        _refuse_request(_HOLD_REFUSALS[refused.code])
    except IntegrityError:
        db.rollback()
        _refuse_request("no_copy_in")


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


def _put_aside(db: Session, instance_id: int, patron_id: int, at: datetime) -> Pickup | None:
    """A pickup of the chosen copy for this patron, flushed, or None where none can be put aside.

    **Every `IntegrityError` reads as a copy taken at the same moment**:
    `uq_pickups_one_live_per_book` refuses the second of two pickups racing
    for one copy on SQLite, where the hold takes no lock. The failed flush
    leaves the session nothing to try a second copy or a queue with, so it
    ends the ask as `no_copy_in`.
    """
    try:
        return _first_copy_put_aside(db, instance_id, patron_id, at)
    except IntegrityError:
        db.rollback()
        _refuse_request("no_copy_in")


def _first_copy_put_aside(db: Session, instance_id: int, patron_id: int, at: datetime) -> Pickup | None:
    """Up to `_CHOICES` copies in shelf order, each held then put aside, passing over one taken meanwhile.

    The copy is held (`database.hold_book_ceilings`) after the patron's row,
    the order every lend takes them in. On Postgres a second ask for the same
    copy waits on that hold, then rereads it out (`lending.put_aside_for_patron`)
    and tries the next copy in rather than refusing.
    """
    taken: list[int] = []
    for _ in range(_CHOICES):
        copy = circulation.copy_to_put_aside(db, instance_id, at, passing=taken)
        if copy is None:
            return None
        held = hold_book_ceilings(db, copy.id)
        pickup = lending.put_aside_for_patron(db, copy.id, patron_id, at) if held else None
        if pickup is not None:
            return pickup
        taken.append(copy.id)
    return None


def _refuse_request(reason: str) -> NoReturn:
    """A 409 carrying `reason` as its `code`, worded by `_REQUEST_REFUSALS`."""
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={"message": _REQUEST_REFUSALS[reason], "code": reason},
    )
