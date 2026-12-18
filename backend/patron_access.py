"""Patron accounts: the invite, redeeming it, signing in, a forgotten password, the validation door, SIP2.

Also the card typed at a Lectern, filed after the response
(`file_typed_request`): a door into a patron's name without their password.

The writer of `patron_accounts`, `patron_codes`, `patron_sessions`,
`patron_sign_in_failures` and `validation_callers`; deleting a patron's rows
is `patrons.forget_accounts`, which the erasure and the desk's close both
call. A patron account is a username and a password held by this application
in every auth mode (owner, Q27): a staff directory or an SSO portal has no
patrons in it. Under proxy auth it is off altogether (Q50), which `offered`
answers.

**Nobody registers themselves** (Q28): an account exists only because an admin
issued an invite on a patron record, so nobody opens an account in another
person's name. The card number is a name the desk lends against and never a
credential; nothing here reads it except to refuse it as a password, to
find the account a proxy names at the validation door, and to find whose
card was typed at a Lectern (`file_typed_request`), which files in the
holder's name and tells them by mail.

**The plaintext of a code exists in `issue_code`'s return value and in the mail
or slip it is drawn into, and nowhere else.** The row keeps a keyed digest
(`code_digest`; `models.PatronCode` says why not bcrypt), and an account keeps
a bcrypt hash.

**The common password list** is SecLists' `10k-most-common.txt`, vendored
with its MIT licence in `common_passwords/`, less four entries the licence
heading says are withheld. It is the defence an
internet facing sign in needs against one common password sprayed over many
names, which no per name hold sees. No composition rules beside it.
"""

import hashlib
import hmac
import logging
import secrets
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Final, Literal, cast

from sqlalchemy import CursorResult, case, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

import circulation
import fees
import lending
import logs
import mail_text
import mailer
import notifications
import patrons
import ratelimit
import settings_store
import sip2
import tallies
from accounts import RESET_CODE_TTL, generate_code, normalise_code, spend_a_comparison
from auth import hash_password, verify_password
from config import auth_mode, secret_key
from database import SessionLocal, log_on_commit
from enums import (
    AuthMode,
    CodeDelivery,
    ContactNotice,
    PasswordSetVia,
    PatronCodePurpose,
    PatronMessageKind,
    SettingKey,
)
from models import (
    Book,
    Patron,
    PatronAccount,
    PatronCode,
    PatronSession,
    PatronSignInFailure,
    Pickup,
    Receipt,
    User,
    ValidationCaller,
)
from shelf import Shelf

logger = logging.getLogger("endpaper.auth")

#: How long an invite stays redeemable, mailed or printed. A patron reads mail
#: once a day and may not open the slip till the weekend.
INVITE_TTL: Final = timedelta(days=7)

#: How long a reset the patron asked for stays redeemable:
#: `accounts.RESET_CODE_TTL`'s reasoning, a credential the patron is waiting for.
#: A code from the desk lives `INVITE_TTL`, for the invite's reason.
RESET_TTL: Final = RESET_CODE_TTL

#: At most one reset mail per account in this long, counted on
#: `patron_codes.created_at`, so the forgotten password form floods no inbox.
RESET_MAIL_EVERY: Final = timedelta(minutes=15)

#: The page under the library's web address that redeems each kind of code. The
#: code rides in the fragment, which a browser never sends, so no server or
#: proxy log keeps it.
CODE_PATHS: Final = {PatronCodePurpose.INVITE: "/patron/join", PatronCodePurpose.RESET: "/patron/reset"}


_COMMON_PASSWORDS: Final = frozenset(
    line.strip().casefold()
    for line in (Path(__file__).parent / "common_passwords" / "10k-most-common.txt").read_text().splitlines()
    if line.strip()
)

#: Why a password was refused, for the join form to say which rule it broke.
PasswordRefusal = Literal["too_common", "is_username", "is_card_number"]

#: A message ready for `routers.auth.post_mail`: the transport, the subject, the body.
MailParts = tuple[mailer.MailConfig, mail_text.Said, mail_text.Said]


@dataclass(frozen=True)
class Refused:
    """Why a redemption opened nothing.

    `code` covers a code unknown, used, expired or superseded alike, so the
    route is no oracle for which. `taken` is answered only past a valid code.
    """

    reason: Literal["code", "taken"] | PasswordRefusal


@dataclass(frozen=True)
class AccountState:
    """What the desk's Account box shows for one patron. Either may be None."""

    account: PatronAccount | None
    live_code: PatronCode | None


def offered(db: Session, *, secure: bool) -> bool:
    """Whether patron accounts exist here at all: library mode, HTTPS, and not proxy auth.

    Off answers 404 at every route that asks, so a household is told nothing.
    Plain HTTP is off for the station's reason: a password or a code would
    cross the network in the clear. Proxy auth is off by ruling (Q50): the
    upstream owns identity, and a second password store behind it is a hole
    the operator did not ask for.
    """
    return secure and auth_mode() is not AuthMode.PROXY and settings_store.library_mode(db)


def code_digest(code: str) -> str:
    """What `patron_codes.code_digest` stores for `code`, normalised as a member's code is.

    **An HMAC under `SECRET_KEY`, never a bare SHA-256**: the backup archive
    carries this column and never the key, and a bare digest of a 60 bit code
    can be searched offline at GPU speed within the code's seven days. A
    deployment whose key changes, or a restore onto another one, keeps every
    row and ends every live code, which the desk issues again.
    """
    message = b"patron code\0" + normalise_code(code).encode()
    return hmac.new(secret_key().encode(), message, hashlib.sha256).hexdigest()


def password_refusal(password: str, username: str, card_number: str) -> PasswordRefusal | None:
    """The rule a new patron password breaks, or None. Case folded throughout.

    The length floor and the 72 byte ceiling are the request body's, from
    `schemas/user.py`. Sign in applies none of this, as a member's does.
    """
    folded = password.casefold()
    if folded in _COMMON_PASSWORDS:
        return "too_common"
    if folded == username.casefold():
        return "is_username"
    if folded == card_number.casefold():
        return "is_card_number"
    return None


def issue_code(
    db: Session,
    patron: Patron,
    purpose: PatronCodePurpose,
    delivery: CodeDelivery,
    admin: User | None,
    now: datetime,
) -> tuple[PatronCode, str]:
    """A fresh code for `patron`, and its plaintext, once. Flushes and does not commit.

    `admin` is None for a reset the patron asked for, which lives `RESET_TTL`;
    a code from the desk lives `INVITE_TTL`. **A code from the desk ends the
    previous unused one the desk issued**, so a slip printed twice leaves only
    the second working. **A reset the patron asked for ends nothing**: anybody
    who knows a username can ask for one, so asking must change nothing the
    patron holds, or a stranger could keep a desk slip dead. Redeeming any
    reset ends the rest (`redeem_reset`). The desk leaves a mailed reset live
    too, so it does not reopen `RESET_MAIL_EVERY`'s quiet.
    """
    unused = select(PatronCode).where(PatronCode.patron_id == patron.id, PatronCode.used_at.is_(None))
    for earlier in db.scalars(unused) if admin is not None else ():
        if not _asked_by_patron(earlier):
            db.delete(earlier)
    code = generate_code()
    row = PatronCode(
        patron_id=patron.id,
        purpose=purpose.value,
        code_digest=code_digest(code),
        delivery=delivery.value,
        issued_by_user_id=admin.id if admin is not None else None,
        created_at=now,
        expires_at=now + (INVITE_TTL if admin is not None else RESET_TTL),
    )
    db.add(row)
    db.flush()
    issuer, admin_id = (f"Admin id {admin.id}", admin.id) if admin is not None else ("the patron", None)
    logger.info(
        "%s issued a %s code by %s for patron id %d",
        issuer,
        purpose,
        delivery,
        patron.id,
        extra=logs.event(
            "patron_code.issued", purpose=purpose, delivery=delivery, patron_id=patron.id, admin_id=admin_id
        ),
    )
    return row, code


def _asked_by_patron(code: PatronCode) -> bool:
    """Whether the patron asked for this code at the form, rather than the desk issuing it.

    **Read off its lifetime, never off `issued_by_user_id`**: that column is
    nulled when the issuing admin is deleted, which would make a desk slip
    read as a reset the patron asked for and tell them so. The lifetime is set
    at issue and nothing changes it.
    """
    return code.expires_at - code.created_at < INVITE_TTL


def _live_code(db: Session, digest: str, purpose: PatronCodePurpose, now: datetime) -> PatronCode | None:
    """The unused, unexpired code of this purpose with this digest, or None."""
    row = db.scalars(
        select(PatronCode).where(PatronCode.code_digest == digest, PatronCode.purpose == purpose.value)
    ).one_or_none()
    if row is None or row.used_at is not None or row.expires_at <= now:
        return None
    return row


def redeem(db: Session, code: str, username: str, password: str, now: datetime) -> PatronAccount | Refused:
    """The account an invite opens, with this username and password, or why not. Commits.

    **The code is judged before anything else is said**, so "that name is
    taken" reaches only the holder of a live invite, one name at a time.

    **Spent by compare and set**: the UPDATE still requires the code unused and
    unexpired, and only the caller whose UPDATE changed one row goes on. Two
    tabs racing with one code open one account, on either engine, without a
    lock. A username lost to a race with another patron rolls the spend back
    with it, so the code still works for a second try.
    """
    invite = _live_code(db, code_digest(code), PatronCodePurpose.INVITE, now)
    patron = db.get(Patron, invite.patron_id) if invite is not None else None
    if invite is None or patron is None:
        return Refused("code")
    refusal = password_refusal(password, username, patron.card_number)
    if refusal is not None:
        return Refused(refusal)
    if db.scalar(select(PatronAccount.id).where(PatronAccount.username == username)) is not None:
        return Refused("taken")
    if not _spend(db, invite, now):
        db.rollback()
        return Refused("code")
    account = PatronAccount(
        patron_id=patron.id,
        username=username,
        password_hash=hash_password(password),
        password_set_at=now,
        password_set_via=PasswordSetVia.INVITE.value,
        created_at=now,
    )
    db.add(account)
    try:
        # Inside the `try`: the count flushes the account, so a username lost
        # to a race is refused here rather than at the commit.
        tallies.count(db, tallies.Measure.ACCOUNT_CREATED, now, tallies.of_category(patron.category_id))
        db.commit()
    except IntegrityError:
        db.rollback()
        return Refused("taken")
    logger.info(
        "Patron id %d joined as account id %d",
        patron.id,
        account.id,
        extra=logs.event("patron_account.joined", patron_id=patron.id, patron_account_id=account.id),
    )
    return account


def _spend(db: Session, invite: PatronCode, now: datetime) -> bool:
    """Mark `invite` used if it still is unused and unexpired. Whether this call did."""
    spent = cast(
        CursorResult[Any],
        db.execute(
            update(PatronCode)
            .where(PatronCode.id == invite.id, PatronCode.used_at.is_(None), PatronCode.expires_at > now)
            .values(used_at=now)
            .execution_options(synchronize_session=False)
        ),
    )
    return spent.rowcount == 1


#: Reset mails the forgotten password form sends across the whole install in a
#: `PAGE_WINDOW`. Past it nothing more goes that hour, and the admins are paged
#: once. One address may ask 300 times an hour (`ratelimit.PATRON_RESET_REQUEST_LIMIT`)
#: and many addresses more, so this is what bounds the mail the form can make
#: the library's own server send. A busy small library sends a few an hour.
RESET_MAIL_CEILING: Final = 100

#: The `patron_sign_in_failures` row the hour's reset mails are counted on. No
#: name key collides: those carry the `name:` prefix.
_RESET_MAILS_KEY: Final = "reset mails"


@dataclass(frozen=True)
class AskedResets:
    """What a forgotten password request leaves to send: the mails, and whether to page."""

    #: Each mail with the patron it goes to, for their message log.
    mails: list[tuple[int, MailParts]]
    #: This request's mail reached `RESET_MAIL_CEILING`.
    page: bool = False


def request_reset(db: Session, name_or_address: str, now: datetime) -> AskedResets:
    """The reset mails to send for a username or an email address, one per account. Commits.

    **For a task after the response, never the request**: what it reads and
    writes differs with what matched, so the route answers before it runs and
    neither the body nor the clock tells a stranger whether a name is held. An
    address several accounts share (a family) gets one mail per account, each
    naming its username. Nothing for an account whose record has no address,
    while mail is not set up, when its last reset mail went within
    `RESET_MAIL_EVERY`, or past the install's `RESET_MAIL_CEILING`.
    """
    wanted = name_or_address.strip().lower()
    # The address is folded here and not in SQL: SQLite's `lower()` folds
    # ASCII only, so `Ärzte@` would never match `ärzte@`. Every account with
    # an address is read, which is affordable off the request path.
    rows = db.execute(
        select(PatronAccount, Patron)
        .join(Patron, Patron.id == PatronAccount.patron_id)
        .where(or_(PatronAccount.username == wanted, Patron.email.is_not(None)))
        .order_by(PatronAccount.id)
    ).all()
    held = [
        (account, patron)
        for account, patron in rows
        if account.username == wanted or (patron.email or "").strip().lower() == wanted
    ]
    mails: list[tuple[int, MailParts]] = []
    page = False
    for account, patron in held:
        mail, reached = _reset_mail(db, account, patron, now)
        page = page or reached
        mails.extend([(patron.id, mail)] if mail is not None else [])
    db.commit()
    return AskedResets(mails, page)


def _reset_mail(
    db: Session, account: PatronAccount, patron: Patron, now: datetime
) -> tuple[MailParts | None, bool]:
    """A fresh reset code mailed to this account's patron, or None; and whether to page. Flushes."""
    if _mailed_lately(db, patron.id, now) or _mail_to(db, patron) is None:
        return None, False
    sent, reached = _count_in_window(db, _RESET_MAILS_KEY, RESET_MAIL_CEILING, now)
    if sent > RESET_MAIL_CEILING:
        return None, False
    row, code = issue_code(db, patron, PatronCodePurpose.RESET, CodeDelivery.MAIL, None, now)
    return code_mail(db, patron, row, code, account.username), reached


def _mailed_lately(db: Session, patron_id: int, now: datetime) -> bool:
    """Whether a reset went to this patron's mailbox within `RESET_MAIL_EVERY`, spent or not."""
    return (
        db.scalar(
            select(PatronCode.id)
            .where(
                PatronCode.patron_id == patron_id,
                PatronCode.purpose == PatronCodePurpose.RESET.value,
                PatronCode.delivery == CodeDelivery.MAIL.value,
                PatronCode.created_at > now - RESET_MAIL_EVERY,
            )
            .limit(1)
        )
        is not None
    )


def redeem_reset(db: Session, code: str, password: str, now: datetime) -> PatronAccount | Refused:
    """Set a new password with a reset code, or say why not. Commits.

    **The code is judged before the password**, so a password rule is said only
    to the holder of a live code. Spent by compare and set, as an invite is, so
    two tabs racing with one code set one password. Ends every session of the
    account and clears its sign in rest and hold (826 design, section 5: a
    held name's remedy is this), ends the patron's other unused codes,
    which asking for one left live (`issue_code`), and ends its due dates
    feed (`open_feed`). `password_set_via` says `desk` for a code the desk
    issued and `mail` for one the patron asked for.
    """
    row = _live_code(db, code_digest(code), PatronCodePurpose.RESET, now)
    account = account_of(db, row.patron_id) if row is not None else None
    patron = db.get(Patron, account.patron_id) if account is not None else None
    if row is None or account is None or patron is None:
        return Refused("code")
    refusal = password_refusal(password, account.username, patron.card_number)
    if refusal is not None:
        return Refused(refusal)
    if not _spend(db, row, now):
        db.rollback()
        return Refused("code")
    account.password_hash = hash_password(password)
    account.password_set_at = now
    via = PasswordSetVia.MAIL if _asked_by_patron(row) else PasswordSetVia.DESK
    account.password_set_via = via.value
    account.due_feed_digest = None
    # Marked used rather than deleted, so a spent mail still holds
    # `RESET_MAIL_EVERY`'s quiet until the purge.
    db.execute(
        update(PatronCode)
        .where(PatronCode.patron_id == patron.id, PatronCode.used_at.is_(None))
        .values(used_at=now)
        .execution_options(synchronize_session=False)
    )
    db.execute(
        update(PatronSession)
        .where(PatronSession.account_id == account.id, PatronSession.ended_at.is_(None))
        .values(ended_at=now)
        .execution_options(synchronize_session=False)
    )
    db.execute(delete(PatronSignInFailure).where(PatronSignInFailure.key == _name_key(account.username)))
    db.commit()
    logger.info(
        "Patron account id %d set its password with a reset code",
        account.id,
        extra=logs.event("patron_password.reset", patron_account_id=account.id),
    )
    return account


def states(db: Session, patron_ids: list[int], now: datetime) -> dict[int, AccountState]:
    """Each patron's account and live code, in two statements for them all.

    A patron may hold a desk code and resets they asked for at once
    (`issue_code`); the desk is shown its own newest code before any they asked for.
    """
    if not patron_ids:
        return {}
    held = {
        row.patron_id: row
        for row in db.scalars(select(PatronAccount).where(PatronAccount.patron_id.in_(patron_ids)))
    }
    live = db.scalars(
        select(PatronCode).where(
            PatronCode.patron_id.in_(patron_ids),
            PatronCode.used_at.is_(None),
            PatronCode.expires_at > now,
        )
    )
    # Later wins in the dict, so the order puts the code to show last.
    codes = {
        row.patron_id: row
        for row in sorted(live, key=lambda row: (not _asked_by_patron(row), row.created_at))
    }
    return {pid: AccountState(account=held.get(pid), live_code=codes.get(pid)) for pid in patron_ids}


def account_of(db: Session, patron_id: int) -> PatronAccount | None:
    """The account this patron holds, or None."""
    return db.scalars(select(PatronAccount).where(PatronAccount.patron_id == patron_id)).one_or_none()


def code_link(db: Session, code: PatronCode, plaintext: str) -> mail_text.Link | None:
    """The link that opens the page redeeming `code` with it filled in, or None with no address set.

    Built from the address an admin typed (owner, Q49), never from the request.
    """
    address = settings_store.get_raw(db, SettingKey.LIBRARY_WEB_ADDRESS).strip()
    page = CODE_PATHS[PatronCodePurpose(code.purpose)]
    return mail_text.link(f"{address}{page}#code={plaintext}") if address else None


def code_mail(
    db: Session, patron: Patron, code: PatronCode, plaintext: str, username: str
) -> MailParts | None:
    """The message that carries a code to the patron's own address, or None if it cannot go.

    None for no address on the record and for no mail server; the desk offers
    mail only when neither applies. Returns the parts rather than sending, so
    the route hands them to a background task: SMTP is blocking. The code is
    always printed, with the link beside it when the library's web address is
    set. A reset names the account's username, so a family sharing one
    address knows whose each mail is. In the library's default language, its
    sentences under `mail_text`'s `invite.` and `reset.` keys.
    """
    config = _mail_to(db, patron)
    if config is None:
        return None
    subject, body = code_mail_text(
        mail_text.voice(db),
        PatronCodePurpose(code.purpose),
        username=mail_text.datum(username),
        code=mail_text.datum(plaintext),
        link=code_link(db, code, plaintext),
        ends=None if _asked_by_patron(code) else code.expires_at.date(),
    )
    return config, subject, body


def code_mail_text(
    voice: mail_text.Voice,
    purpose: PatronCodePurpose,
    *,
    username: mail_text.Datum,
    code: mail_text.Datum,
    link: mail_text.Link | None,
    ends: date | None,
) -> tuple[mail_text.Said, mail_text.Said]:
    """An invite or reset mail's subject and body in `voice`, from plain values.

    `ends` None says the code ends in an hour, the life of one the patron asked for.
    """
    where = (
        mail_text.say(voice, f"{purpose}.whereLink", link=link)
        if link
        else mail_text.say(voice, f"{purpose}.whereNoLink")
    )
    lapses = (
        mail_text.say(voice, "code.endsInAnHour")
        if ends is None
        else mail_text.say(voice, "code.endsOn", date=mail_text.long_date(voice, ends))
    )
    body = mail_text.say(voice, f"{purpose}.body", username=username, code=code, where=where, ends=lapses)
    return mail_text.say(voice, f"{purpose}.subject"), body


def password_notice(db: Session, account: PatronAccount) -> MailParts | None:
    """Tell the patron their password changed, at their own address alone, or None if it cannot go.

    **The patron's address and nobody else's**: not the admins, not the
    household mailbox. It is how a patron learns of a reset they did not ask
    for, so it goes to the address on the record at the time, which is the
    known limit an admin editing that address can get past (826 design, 9).
    """
    patron = db.get(Patron, account.patron_id)
    config = _mail_to(db, patron) if patron is not None else None
    if config is None:
        return None
    subject, body = password_notice_text(mail_text.voice(db), mail_text.datum(account.username))
    return config, subject, body


def password_notice_text(
    voice: mail_text.Voice, username: mail_text.Datum
) -> tuple[mail_text.Said, mail_text.Said]:
    """The changed password notice's subject and body in `voice`."""
    body = mail_text.say(voice, "passwordChanged.body", username=username)
    return mail_text.say(voice, "passwordChanged.subject"), body


#: Each contact column of `patrons` by the name the contact notice gives it. The
#: four parts of an address are one name: the patron learns the address changed.
CONTACT_COLUMNS: Final[Mapping[str, str]] = {
    "email": "email",
    "phone": "phone",
    "street": "address",
    "house_number": "address",
    "postcode": "address",
    "city": "address",
}
#: The order the notice names them in.
CONTACT_NAMES: Final = ("email", "phone", "address")


def contact_of(patron: Patron) -> dict[str, str | None]:
    """The patron's contact columns as they stand, for `contact_notice` to compare after an edit."""
    return {column: getattr(patron, column) for column in CONTACT_COLUMNS}


def contact_notice(
    db: Session, patron: Patron, before: Mapping[str, str | None], at: datetime
) -> tuple[ContactNotice | None, list[MailParts]]:
    """Tell the patron which contact details changed, or None where none did (Q134, Q299).

    After an admin's edit, and after the patron's own phone or address edit,
    which a session left open elsewhere could otherwise make unnoticed.

    **The names of the fields and the time, never a value**: the mail goes
    to the address before and the address after, and either may be a mailbox
    somebody else now reads. **One mail per address**, never both in one `To`,
    which would hand the old mailbox the new address. A field sent back
    unchanged is no change: the edit form sends every field.
    """
    names = [name for name in CONTACT_NAMES if name in _changed(before, patron)]
    if not names:
        return None, []
    notice, mails = _notice_mails(db, patron, before["email"], names, at)
    # Ids and the outcome, never an address: the mail itself names no value either.
    log_on_commit(
        db,
        logger,
        "A contact edit and its notice",
        "patron.contact_notice",
        patron_id=patron.id,
        notice=notice,
    )
    return notice, mails


def _notice_mails(
    db: Session, patron: Patron, before: str | None, names: Sequence[str], at: datetime
) -> tuple[ContactNotice, list[MailParts]]:
    """The notice's outcome and its mails, one to each of the address `before` and the one on file."""
    if not mail_ready(db):
        return ContactNotice.NO_MAIL, []
    subject, body = contact_notice_text(mail_text.voice(db), names, at)
    addresses = dict.fromkeys(address for address in (before, patron.email) if address)
    mails = [(config, subject, body) for address in addresses if (config := _mail_at(db, patron.id, address))]
    return (ContactNotice.SENT if mails else ContactNotice.NO_ADDRESS), mails


def _changed(before: Mapping[str, str | None], patron: Patron) -> set[str]:
    return {name for column, name in CONTACT_COLUMNS.items() if before[column] != getattr(patron, column)}


def contact_notice_text(
    voice: mail_text.Voice, names: Sequence[str], at: datetime
) -> tuple[mail_text.Said, mail_text.Said]:
    """The contact notice's subject and body in `voice`: `names`, one a line, and when, in UTC."""
    body = mail_text.say(
        voice,
        "contactChanged.body",
        date=mail_text.long_date(voice, at.date()),
        time=mail_text.short_time(voice, at),
        fields=mail_text.lines(mail_text.say(voice, f"contactChanged.{name}") for name in names),
    )
    closed = mail_text.lines([body, *mail_text.closing(voice, "contactChanged")])
    return mail_text.say(voice, "contactChanged.subject"), closed


def _mail_to(db: Session, patron: Patron) -> mailer.MailConfig | None:
    """The transport for a mail to this patron's own address, or None for no address or no server."""
    address = patron.email
    if not address:
        return None
    return _mail_at(db, patron.id, address)


def _mail_at(db: Session, patron_id: int, address: str) -> mailer.MailConfig | None:
    """The transport for a mail about this patron to `address`, or None where the server refuses it."""
    try:
        return mailer.checked_config(db, recipients=(address,))
    except mailer.MailRefused as refusal:
        logger.info(
            "No mail for patron id %d: %s",
            patron_id,
            refusal,
            extra=logs.event("patron_mail.withheld", patron_id=patron_id, refusal=str(refusal)),
        )
        return None


#: What became of a card typed at a Lectern, as its holder's mail says it:
#: a copy put aside, a place in the title's queue, or nothing filed.
LecternOutcome = Literal["filed", "queued", "refused"]


def lectern_request_notice(
    db: Session, patron: Patron, title: str, outcome: LecternOutcome
) -> MailParts | None:
    """Tell the holder a request was made with their card at a Lectern, or None if it cannot go (Q131, Q291).

    **Every outcome, refused included**, at the holder's own address alone, as
    `password_notice` goes: the Lectern answers every number alike, so this
    mail is the only way a holder learns somebody else used their number.
    """
    config = _mail_to(db, patron)
    if config is None:
        return None
    voice = mail_text.voice(db)
    subject, body = lectern_request_text(voice, patron.full_name, mail_text.datum(title), outcome)
    return config, subject, body


def lectern_request_text(
    voice: mail_text.Voice, name: str | None, title: mail_text.Datum, outcome: LecternOutcome
) -> tuple[mail_text.Said, mail_text.Said]:
    """The typed card request mail in `voice`, subject and body: a greeting, the outcome, whom to tell."""
    greeting = (
        mail_text.say(voice, "patron.greeting", name=mail_text.datum(name))
        if name
        else mail_text.say(voice, "patron.greetingUnnamed")
    )
    said = mail_text.say(voice, f"lecternRequest.{outcome}", title=title)
    body = mail_text.lines([greeting, "", said, "", mail_text.say(voice, "lecternRequest.notYou")])
    return mail_text.say(voice, "lecternRequest.subject"), body


def paid_for_you_notice(db: Session, patron: Patron, receipt: Receipt) -> MailParts | None:
    """Tell a patron that somebody paid toward their fees at the desk, or None if it cannot go (Q161).

    **The amount and the library's day, and the payer only where they agreed
    to be named**: never a title nor a fee line, since the patron owes the
    payer no account of what the money settled, and never the member who
    took it. At the patron's own address alone, as `password_notice` goes.
    """
    config = _mail_to(db, patron)
    if config is None:
        return None
    voice = mail_text.voice(db)
    day = receipt.taken_at.replace(tzinfo=UTC).astimezone(fees.zone(db) or UTC).date()
    amount = mail_text.amount(voice, receipt.total_minor, receipt.currency)
    payer = None if receipt.payer_name is None else mail_text.datum(receipt.payer_name)
    subject, body = paid_for_you_text(voice, patron.full_name, amount, day, payer)
    return config, subject, body


def paid_for_you_text(
    voice: mail_text.Voice,
    name: str | None,
    amount: mail_text.Datum,
    day: date,
    payer: mail_text.Datum | None,
) -> tuple[mail_text.Said, mail_text.Said]:
    """The payment notice in `voice`, subject and body: a greeting, who paid what and when, the record."""
    greeting = (
        mail_text.say(voice, "patron.greeting", name=mail_text.datum(name))
        if name
        else mail_text.say(voice, "patron.greetingUnnamed")
    )
    paid_on = mail_text.long_date(voice, day)
    said = (
        mail_text.say(voice, "paidForYou.body", amount=amount, date=paid_on)
        if payer is None
        else mail_text.say(voice, "paidForYou.bodyNamed", payer=payer, amount=amount, date=paid_on)
    )
    record = mail_text.say(voice, "paidForYou.record")
    lines = [greeting, "", said, "", record, *mail_text.closing(voice, "paidForYou")]
    return mail_text.say(voice, "paidForYou.subject"), mail_text.lines(lines)


def unknown_cards_page_text(voice: mail_text.Voice, count: int) -> tuple[mail_text.Said, mail_text.Said]:
    """The page about a Lectern closed to typed cards after `count` unknown numbers, in `voice`."""
    text = mail_text.say(voice, "page.lecternUnknownCards.text", count=count)
    return mail_text.say(voice, "page.lecternUnknownCards.subject"), text


def typed_filings_page_text(voice: mail_text.Voice, count: int) -> tuple[mail_text.Said, mail_text.Said]:
    """The page about a Lectern closed to typed cards after `count` filings in a day, in `voice` (Q292)."""
    text = mail_text.say(voice, "page.lecternFilings.text", count=count)
    return mail_text.say(voice, "page.lecternFilings.subject"), text


@dataclass(frozen=True)
class _Typed:
    """What a typed card request leaves once its session has closed: the holder's mail, the admins' page."""

    mail: MailParts | None = None
    page: tuple[mail_text.Said, mail_text.Said] | None = None
    #: The holder the mail goes to, for their message log.
    patron_id: int | None = None


def file_typed_request(lectern_id: int, book_id: int, card_number: str, at: datetime) -> None:
    """File a card typed at a Lectern or keep its refusal, mail the holder, page on a closing count.

    **After the response, and never raises** (Q131): `POST /api/visit/requests`
    answered 202 whatever happens here and counted the ask on both of the
    Lectern's typed door counts first, so a number nobody carries and a
    filing are told apart only here. **Its own session**, since the request's
    has closed. **Anything raised is logged by type and goes no further**: the
    answer has gone, and the message could carry what was typed.
    """
    try:
        with SessionLocal() as db:
            typed = _file_typed(db, lectern_id, book_id, card_number, at)
    except Exception as error:  # noqa: BLE001  after the response, so it reaches nobody
        logger.error(
            "A typed card request failed: %s",
            type(error).__name__,
            extra=logs.event("typed_request.failed", lectern_id=lectern_id, error=type(error).__name__),
        )
        return
    if typed.page is not None:
        notifications.page_admins_off_the_request(*typed.page)
    _send_typed(typed)


def _file_typed(db: Session, lectern_id: int, book_id: int, card_number: str, at: datetime) -> _Typed:
    """Settle the ask on the count it belongs to, then file it or keep its refusal, for a holder alone.

    A copy the public catalogue no longer shows files nothing and tells
    nobody: the visitor saw it a moment before, and the card's holder asked
    for nothing that exists.
    """
    holder = patrons.card_holder(db, card_number)
    patron = db.get(Patron, holder) if holder is not None else None
    page = _closing_page(db, lectern_id, at, found=patron is not None)
    if patron is None:
        logger.info(
            "A Lectern was given a card number nobody carries",
            extra=logs.event("typed_request.unknown_card", lectern_id=lectern_id),
        )
        return _Typed(page=page)
    book = Shelf.seen_by_the_public(db).where(Book.id == book_id).first()
    if book is None:
        return _Typed(page=page)
    outcome = _typed_outcome(db, patron.id, book, at)
    db.commit()
    return _Typed(
        mail=lectern_request_notice(db, patron, book.title, outcome), page=page, patron_id=patron.id
    )


def _closing_page(
    db: Session, lectern_id: int, at: datetime, *, found: bool
) -> tuple[mail_text.Said, mail_text.Said] | None:
    """Keep the ask on the count it belongs to and give it back on the other; the page if it closed the door.

    A number a patron carries is a filing (`LECTERN_TYPED_FILING_LIMIT`),
    one nobody carries an unknown number (`LECTERN_UNKNOWN_CARD_LIMIT`). The
    count that fills closes the Lectern's typed door once, so this pages once:
    the unknown numbers for their hour, the filings until the library's next
    midnight (Q292), so the twentieth filing at 23:00 closes it for an hour.
    """
    key = ratelimit.lectern_key(lectern_id)
    filings, unknown = ratelimit.lectern_typed_filing_limiter, ratelimit.lectern_unknown_card_limiter
    counted, given_back = (filings, unknown) if found else (unknown, filings)
    given_back.refund(key)
    if not counted.close_if_full(key, _until_the_library_day_ends(db, at) if found else None):
        return None
    # The page names no Lectern, so this record is how an admin with several
    # finds the one that closed. Ids alone: the typed number stays out.
    logger.warning(
        "A Lectern's typed door closed",
        extra=logs.event(
            "typed_request.door_closed", lectern_id=lectern_id, count="filings" if found else "unknown_cards"
        ),
    )
    voice = mail_text.voice(db)
    if found:
        return typed_filings_page_text(voice, ratelimit.LECTERN_TYPED_FILING_LIMIT.max_attempts)
    return unknown_cards_page_text(voice, ratelimit.LECTERN_UNKNOWN_CARD_LIMIT.max_attempts)


def _until_the_library_day_ends(db: Session, at: datetime) -> float:
    """Seconds from `at`, naive UTC, to the library's next midnight, UTC's where it names no zone.

    **Midnight, never 24 hours on**: the owner closes the door "until the next
    day" (Q292), the library's day, so a crossing late in the evening closes it
    only until midnight, and a day the clocks change on is as long as it is.
    """
    zone = fees.zone(db) or UTC
    moment = at.replace(tzinfo=UTC)
    midnight = datetime.combine(moment.astimezone(zone).date() + timedelta(days=1), time(), tzinfo=zone)
    return (midnight - moment).total_seconds()


def _typed_outcome(db: Session, patron_id: int, book: Book, at: datetime) -> LecternOutcome:
    """The shared filing (`circulation.file_request`) by the Lectern door, its refusal kept for the holder."""
    filed = circulation.file_request(db, patron_id, book.instance_id, circulation.LECTERN_DOOR, at)
    if isinstance(filed, str):
        circulation.refuse_typed_request(db, patron_id, book.title, filed, at)
        return "refused"
    return "filed" if isinstance(filed, Pickup) else "queued"


def _send_typed(typed: _Typed) -> None:
    """Send the holder's mail, if any, and log it on their record; a failure is logged, never raised."""
    if typed.mail is None or typed.patron_id is None:
        return
    try:
        mailer.send(*typed.mail)
    except Exception as error:  # noqa: BLE001  after the response, so it reaches nobody
        logger.error(
            "Could not mail a card's holder about a typed request: %s",
            type(error).__name__,
            extra=logs.event("patron_mail.failed", error=type(error).__name__),
        )
        return
    patrons.log_sent(typed.patron_id, PatronMessageKind.TYPED_REQUEST)


#: A stand in recipient, so the transport can be judged once for a whole page of
#: records rather than once per patron. `.invalid` is reserved and never resolves,
#: and nothing is sent to it: only `checked_config` sees it.
_PROBE_RECIPIENT: Final = "probe@example.invalid"


def mail_ready(db: Session) -> bool:
    """Whether a mail server is configured, so the desk may offer an invite by mail."""
    try:
        mailer.checked_config(db, recipients=(_PROBE_RECIPIENT,))
    except mailer.MailRefused:
        return False
    return True


# ── The patron's own contact details ──────────────────────────────────────────
#
# At home, never at a Lectern, which stands in a public room (825 design 2,
# section 5): the routes refuse a session opened at one. Phone and address the
# patron sets at once. **An email address takes effect only when the code
# mailed to it comes back**, so a typo or a stranger's address never becomes
# the one every notice and reset goes to; and the address it replaces is told,
# naming no value, as an admin's edit is (owner, Q134).

#: The contact columns a patron sets themselves. The email is not among them:
#: it changes only by `confirm_email_change`.
OWN_CONTACT_COLUMNS: Final = tuple(column for column in CONTACT_COLUMNS if column != "email")

#: How long the code mailed to a new address works: the patron is at home,
#: waiting for it, as for a reset they asked for.
EMAIL_CODE_TTL: Final = RESET_CODE_TTL


@dataclass(frozen=True)
class EmailChanged:
    """A confirmed change of address, with the address it replaced, or None where there was none."""

    before: str | None


def edit_own_contact(db: Session, patron: Patron, changes: Mapping[str, str | None]) -> list[str]:
    """Set the patron's phone and address from `changes`; the columns that changed. Flushes.

    **Raises `ValueError` for any other column**, the email included: the
    request body refuses them first, and this is the wall behind it. Logged on
    the commit with the column names, never a value.
    """
    foreign = set(changes) - set(OWN_CONTACT_COLUMNS)
    if foreign:
        raise ValueError(f"A patron does not set {sorted(foreign)} themselves.")
    changed = [
        column
        for column in OWN_CONTACT_COLUMNS
        if column in changes and changes[column] != getattr(patron, column)
    ]
    for column in changed:
        setattr(patron, column, changes[column])
    db.flush()
    if changed:
        log_on_commit(
            db,
            logger,
            "A patron changed their own contact details",
            "patron.contact_edited",
            patron_id=patron.id,
            columns=changed,
        )
    return changed


def ask_email_change(db: Session, account: PatronAccount, address: str, now: datetime) -> str:
    """Hold `address` for the account until its code comes back; the code, once. Flushes.

    **A new ask replaces the one waiting**, so only the last code mailed works.
    The address on the record is untouched until `confirm_email_change`.
    """
    code = generate_code()
    account.pending_email = address
    account.pending_email_digest = code_digest(code)
    account.pending_email_expires_at = now + EMAIL_CODE_TTL
    db.flush()
    log_on_commit(
        db,
        logger,
        "A patron asked to change their email address",
        "patron_email.asked",
        patron_id=account.patron_id,
    )
    return code


def confirm_email_change(
    db: Session, account: PatronAccount, patron: Patron, code: str, now: datetime
) -> EmailChanged | Refused:
    """Make the waiting address the patron's own, given its code; or `Refused("code")`. Flushes.

    One refusal for no change waiting, a lapsed code and a wrong one, so the
    route is no oracle for which. Compared in constant time. The waiting
    address is cleared on success and kept on a refusal, so a typo in the code
    costs nothing.
    """
    waiting = account.pending_email
    digest = account.pending_email_digest
    expires = account.pending_email_expires_at
    if waiting is None or digest is None or expires is None or expires <= now:
        return Refused("code")
    if not hmac.compare_digest(digest, code_digest(code)):
        return Refused("code")
    before = patron.email
    patron.email = waiting
    _clear_pending_email(account)
    _end_mailed_resets(db, patron.id, now)
    db.flush()
    log_on_commit(
        db,
        logger,
        "A patron changed their email address by its code",
        "patron_email.changed",
        patron_id=patron.id,
    )
    return EmailChanged(before)


def waiting_email(account: PatronAccount, now: datetime) -> str | None:
    """The address waiting for its code, or None for none or a lapsed one the purge has not cleared."""
    expires = account.pending_email_expires_at
    return account.pending_email if expires is not None and expires > now else None


def end_waiting_email(db: Session, patron_id: int, now: datetime) -> None:
    """End any email change waiting for its code, because the desk has set the address.

    Called by an admin's edit of the email: a later confirm would otherwise
    undo the desk's address, which may be the desk mending a mailbox somebody
    else now reads. A reset code mailed to the old address ends too.
    """
    _end_mailed_resets(db, patron_id, now)
    ended = db.execute(
        update(PatronAccount)
        .where(PatronAccount.patron_id == patron_id, PatronAccount.pending_email.is_not(None))
        .values(pending_email=None, pending_email_digest=None, pending_email_expires_at=None)
        .execution_options(synchronize_session=False)
    )
    if cast(CursorResult[Any], ended).rowcount:
        log_on_commit(
            db,
            logger,
            "The desk set an address a patron's change waited on",
            "patron_email.ended",
            patron_id=patron_id,
        )


def _end_mailed_resets(db: Session, patron_id: int, now: datetime) -> None:
    # A reset code mailed to an address the patron no longer holds would let
    # that mailbox, which may be why the address changed, set the password for
    # the rest of its hour. Marked used, as `redeem_reset` ends the rest, so
    # its quiet still holds. A desk slip never went to the mailbox and stays.
    db.execute(
        update(PatronCode)
        .where(
            PatronCode.patron_id == patron_id,
            PatronCode.used_at.is_(None),
            PatronCode.purpose == PatronCodePurpose.RESET.value,
            PatronCode.delivery == CodeDelivery.MAIL.value,
        )
        .values(used_at=now)
        .execution_options(synchronize_session=False)
    )


def _clear_pending_email(account: PatronAccount) -> None:
    account.pending_email = None
    account.pending_email_digest = None
    account.pending_email_expires_at = None


def email_code_mail(db: Session, patron_id: int, address: str, code: str) -> MailParts | None:
    """The mail carrying the code to the address asked for, or None where the server refuses it.

    **To the new address alone**: reaching it is the proof the code exists for.
    """
    config = _mail_at(db, patron_id, address)
    if config is None:
        return None
    subject, body = email_code_text(mail_text.voice(db), mail_text.datum(code))
    return config, subject, body


def email_code_text(voice: mail_text.Voice, code: mail_text.Datum) -> tuple[mail_text.Said, mail_text.Said]:
    """The email code mail's subject and body in `voice`."""
    body = mail_text.say(voice, "emailCode.body", code=code, ends=mail_text.say(voice, "code.endsInAnHour"))
    return mail_text.say(voice, "emailCode.subject"), body


def email_changed_notice(
    db: Session, patron: Patron, changed: EmailChanged, at: datetime
) -> MailParts | None:
    """Tell the address a change replaced that it was replaced, or None where there is none or it cannot go.

    **The time and never the new address** (owner, Q134's rule for an
    admin's edit): the old mailbox may be somebody else's now. None too for
    an address confirmed over itself, which replaced nothing.
    """
    before = changed.before
    if before is None or before == patron.email:
        return None
    config = _mail_at(db, patron.id, before)
    if config is None:
        return None
    subject, body = email_changed_text(mail_text.voice(db), at)
    return config, subject, body


def email_changed_text(voice: mail_text.Voice, at: datetime) -> tuple[mail_text.Said, mail_text.Said]:
    """The replaced address's notice, subject and body in `voice`, with when, in UTC."""
    body = mail_text.say(
        voice,
        "emailChanged.body",
        date=mail_text.long_date(voice, at.date()),
        time=mail_text.short_time(voice, at),
    )
    closed = mail_text.lines([body, *mail_text.closing(voice, "emailChanged")])
    return mail_text.say(voice, "emailChanged.subject"), closed


# ── Signing in ────────────────────────────────────────────────────────────────
#
# Patron sign in faces the internet (Q26), so the bounds assume an attacker who
# is not in the building (826 design, section 5). **Every count that decides a
# rest or a hold is a `patron_sign_in_failures` row**, never the in process
# limiter, which a restart clears.

#: Wrong guesses in a row before a name rests.
REST_AFTER: Final = 10
REST_FOR: Final = timedelta(minutes=15)
#: The validation door's rest at one name doubles from `REST_FOR` with each
#: further `REST_AFTER` wrong since its last right answer, up to this (owner,
#: Q235): about 70 guesses the first day and 10 a day after.
DOOR_REST_CAP: Final = timedelta(hours=24)
#: How long a door count that has rested is kept quiet before the purge
#: forgets it. Were it `KEPT_FOR`, a day, a guesser waiting out the day's
#: rest would find the doubling forgotten and start again at 15 minutes.
DOOR_REMEMBERS: Final = timedelta(days=30)
#: Wrong guesses since the last success before a name is held until a reset.
HOLD_AFTER: Final = 50
#: How long a hold lasts with no reset: the row is forgotten after this, as a
#: purge would, and the count starts again.
HOLD_LASTS: Final = timedelta(days=30)
#: Failures across sign in and refused codes, deployment wide, that page the admins.
PAGE_AFTER: Final = 100
PAGE_WINDOW: Final = timedelta(hours=1)
#: A session from home ends after this long unused, and this long after it
#: began whatever its use (Q52).
HOME_IDLE: Final = timedelta(minutes=30)
HOME_CAP: Final = timedelta(hours=12)
#: A session opened at a Lectern ends this long after it began whatever its
#: use: a public screen, where the next reader may not be the patron. Its
#: screen signs out on its own idle long before (`VisitPage`).
LECTERN_CAP: Final = timedelta(minutes=15)
#: Failed sign ins at one Lectern in `PAGE_WINDOW` before its sign in rests
#: `REST_FOR`: one common password sprayed over many names from one screen,
#: which no name's own count sees.
LECTERN_REST_AFTER: Final = 20

#: The one row the deployment wide count lives on. No name key collides: those
#: carry the `name:` or `door:` prefix.
_DEPLOYMENT_KEY: Final = "deployment"


@dataclass(frozen=True)
class SignInRefused:
    """Why no session was opened.

    `unrecognised` answers an unknown name, a wrong password and a patron
    invited but not joined alike. `resting` and `held` are said of a name
    **whether or not an account holds it**, so neither is a roster. `page` is
    whether this failure reached the deployment's ceiling, for the route to
    page the admins off the request path. `lectern` is the Lectern's own
    sign in resting, said whatever name was typed. `locked` is said only after
    the right password, of a patron the lifecycle locked (ticket 875), so it
    tells nobody but the patron that the name exists.
    """

    reason: Literal["unrecognised", "resting", "held", "lectern", "locked"]
    page: bool = False


def sign_in(
    db: Session, username: str, password: str, now: datetime, *, device: int | None = None
) -> PatronSession | SignInRefused:
    """A new session for this username and password, or why not. Commits.

    **The guess is counted before the password is compared** (`_claim`), so a
    resting or held name is refused even with the right one, and guesses in
    flight together cannot each pass a check that none of them has counted
    yet. Nothing past the count differs between a name an account holds and
    one it does not: an unknown name spends a dummy bcrypt, and fails as a
    wrong password does. A success forgets the name's counts.

    `device` is the live Lectern the sign in came from, or None from home. A
    session opened there is bound to it, and a resting Lectern refuses before
    any name is counted, so its rest spends nothing of a patron's own count.
    """
    if _lectern_resting(db, device, now):
        return SignInRefused("lectern")
    name = username.strip().lower()
    key = _name_key(name)
    standing = _claim(db, key, now)
    if standing is not None:
        return SignInRefused(standing)
    account = db.scalars(select(PatronAccount).where(PatronAccount.username == name)).one_or_none()
    if account is None:
        spend_a_comparison(password)
        return _failed(db, now, device)
    if not verify_password(password, account.password_hash):
        return _failed(db, now, device)
    db.execute(delete(PatronSignInFailure).where(PatronSignInFailure.key == key))
    if _locked(db, account.patron_id):
        db.commit()
        return SignInRefused("locked")
    session = PatronSession(account_id=account.id, device_id=device, started_at=now, last_seen_at=now)
    account.last_sign_in_at = now
    db.add(session)
    door = tallies.SearchDoor.PUBLIC if device is None else tallies.SearchDoor.LECTERN
    tallies.count(db, tallies.Measure.SIGN_IN, now, tallies.Dims(detail=door.value))
    db.commit()
    logger.info(
        "Patron account id %d signed in, session id %d",
        account.id,
        session.id,
        extra=logs.event("patron_sign_in.succeeded", patron_account_id=account.id, lectern_id=device),
    )
    return session


def session_ends_at(session: PatronSession) -> datetime:
    """When this session ends whatever its use: the cap, naive UTC. A Lectern's is `LECTERN_CAP`."""
    return session.started_at + (HOME_CAP if session.device_id is None else LECTERN_CAP)


def live_session(
    db: Session,
    account_id: int,
    session_id: int,
    now: datetime,
    *,
    claimed_device: int | None = None,
    device: int | None = None,
) -> PatronSession | None:
    """The session a genuine token names, if it may still act; touches it. Commits.

    Not ended, of the account the token names, not idle past `HOME_IDLE` and
    not past the cap. A session idle or capped is ended here, so the row says
    so. **A session bound to a Lectern is refused without that Lectern's own
    live token beside it** (`device`, from `auth.LECTERN_HEADER`;
    `_at_its_device`).
    """
    session = db.get(PatronSession, session_id)
    if session is None or session.account_id != account_id or session.ended_at is not None:
        return None
    if not _at_its_device(session, claimed_device, device):
        return None
    if now - session.last_seen_at > HOME_IDLE or now >= session_ends_at(session):
        session.ended_at = now
        db.commit()
        return None
    session.last_seen_at = now
    db.commit()
    return session


def _at_its_device(session: PatronSession, claimed: int | None, presented: int | None) -> bool:
    """Whether the token, the row and the request agree on where this session lives.

    A session from home has no Lectern, and its token claims none. One opened
    at a Lectern is that Lectern's in its row and its token, **and its
    Lectern's own live token travels beside it**: without that a copy works
    from home, and from another Lectern it is another screen's patron.
    """
    if session.device_id is None:
        return claimed is None
    return claimed == session.device_id == presented


def end(db: Session, session: PatronSession, now: datetime) -> None:
    """Sign out: the token naming this session is refused from now on. Commits."""
    session.ended_at = now
    db.commit()
    logger.info("Patron session id %d signed out", session.id, extra=logs.event("patron_sign_out.succeeded"))


# ── The due dates feed (ticket 881) ───────────────────────────────────────────


def open_feed(db: Session, account: PatronAccount) -> str:
    """A new secret for the account's due dates feed, ending the one before. Commits.

    **A calendar app cannot sign in**, so the secret in the feed's address is
    the whole credential, as a station's is. 256 random bits, kept as a
    SHA-256 (`models.PatronAccount.due_feed_digest`); the plaintext is in the
    one answer that asks for it and nowhere here. A password change or reset
    ends it, and the desk closing the account deletes it with the row.
    """
    secret = secrets.token_urlsafe(32)
    account.due_feed_digest = _unkeyed_digest(secret)
    db.commit()
    logger.info(
        "Patron account id %d opened a due dates feed",
        account.id,
        extra=logs.event("patron_feed.opened", patron_account_id=account.id),
    )
    return secret


def close_feed(db: Session, account: PatronAccount) -> None:
    """End the account's due dates feed, so its address answers nothing from now on. Commits."""
    account.due_feed_digest = None
    db.commit()
    logger.info(
        "Patron account id %d closed its due dates feed",
        account.id,
        extra=logs.event("patron_feed.closed", patron_account_id=account.id),
    )


def feed_account(db: Session, secret: str) -> PatronAccount | None:
    """The account whose due dates feed this secret opens, or None: one indexed read of its digest."""
    digest = _unkeyed_digest(secret)
    return db.scalars(select(PatronAccount).where(PatronAccount.due_feed_digest == digest)).one_or_none()


def _unkeyed_digest(secret: str) -> str:
    """SHA-256 of a secret made here, for a feed's address and a validation caller alike.

    **No key and no bcrypt**: each secret is 256 random bits, so preimage
    resistance alone keeps a database copy from opening anything, and a
    lookup by digest stays one indexed read.
    """
    return hashlib.sha256(secret.encode()).hexdigest()


def change_password(
    db: Session, session: PatronSession, old: str, new: str, now: datetime
) -> SignInRefused | Refused | None:
    """Set a new password, given the old one; ends every other session and the due dates feed. Commits.

    **The old password is guessed against the name's own counts**
    (`check_own_password`). A new password meets the join's rules (`password_refusal`).
    """
    account = db.get(PatronAccount, session.account_id)
    patron = db.get(Patron, account.patron_id) if account is not None else None
    if account is None or patron is None:
        return SignInRefused("unrecognised")
    wrong = check_own_password(db, account, old, now, session.device_id)
    if wrong is not None:
        return wrong
    refusal = password_refusal(new, account.username, patron.card_number)
    if refusal is not None:
        return Refused(refusal)
    account.password_hash = hash_password(new)
    account.password_set_at = now
    account.password_set_via = PasswordSetVia.SELF.value
    account.due_feed_digest = None
    db.execute(
        update(PatronSession)
        .where(
            PatronSession.account_id == account.id,
            PatronSession.id != session.id,
            PatronSession.ended_at.is_(None),
        )
        .values(ended_at=now)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    logger.info(
        "Patron account id %d changed its password",
        account.id,
        extra=logs.event("patron_password.changed", patron_account_id=account.id),
    )
    return None


def check_own_password(
    db: Session, account: PatronAccount, password: str, now: datetime, device: int | None = None
) -> SignInRefused | None:
    """None when `password` is the account's own; else why not. Commits.

    **Guessed against the name's own counts**, counted before it is compared
    as a sign in's is, so a stolen session tries passwords no faster than the
    sign in form allows, and a resting or held name is refused outright. The
    right password forgets the counts, as a sign in does. A password change
    and an email change both ask through here (owner, Q298).
    """
    key = _name_key(account.username)
    standing = _claim(db, key, now)
    if standing is not None:
        return SignInRefused(standing)
    if not verify_password(password, account.password_hash):
        return _failed(db, now, device)
    db.execute(delete(PatronSignInFailure).where(PatronSignInFailure.key == key))
    db.commit()
    return None


def failed_code(db: Session, now: datetime) -> bool:
    """Count a refused invite or reset code toward the deployment's ceiling. Commits.

    Whether it reached the ceiling, for the route to page the admins.
    """
    page = _deployment_failure(db, now)
    db.commit()
    return page


def _name_key(name: str) -> str:
    """The row key of a normalised name: a digest, so its length is fixed.

    Not the name itself: `PatronSignIn` takes 32 characters of anything, and
    lower casing can lengthen one (U+0130 becomes two code points), so a raw
    name overflowed the column on PostgreSQL, a 500 on the sign in form.
    """
    return f"name:{hashlib.sha256(name.encode()).hexdigest()}"


def _claim(db: Session, key: str, now: datetime, *, door: bool = False) -> Literal["resting", "held"] | None:
    """Count one guess under `key` before its password is compared, or say why not. Commits.

    **Counted first, by one conditional update under the row**, so guesses in
    flight together each take a slot or are refused, and none passes a check
    the others have not yet counted. The guess that reaches `REST_AFTER` in a
    row starts the rest, and the one that reaches `HOLD_AFTER` the hold, in
    that same update: a wrong one then needs nothing more, and a right one
    deletes the row, as any success does. Committed before the comparison, so
    no transaction stays open across a bcrypt. Forgets a lapsed hold. The
    door's count (`door`) never holds, and its rest doubles (`_rest_until`).
    """
    table = PatronSignInFailure
    for _ in range(2):
        row = _failures(db, key)
        if row is not None and row.held_at is not None and now >= row.held_at + HOLD_LASTS:
            db.delete(row)
            db.flush()
        row = _failure_row(db, key, now)
        in_a_row = table.in_a_row + 1
        since_success = table.since_success + 1
        claimed = cast(
            CursorResult[Any],
            db.execute(
                update(table)
                .where(
                    table.id == row.id,
                    table.held_at.is_(None),
                    or_(table.resting_until.is_(None), table.resting_until <= now),
                )
                .values(
                    in_a_row=case((in_a_row >= REST_AFTER, 0), else_=in_a_row),
                    resting_until=_rest_until(in_a_row, since_success, now, door=door),
                    since_success=since_success,
                    held_at=_held_at(since_success, now, holds=not door),
                    last_failed_at=now,
                )
                .execution_options(synchronize_session=False)
            ),
        )
        db.commit()
        if claimed.rowcount == 1:
            return None
        row = _failures(db, key)
        if row is not None:
            return "held" if row.held_at is not None else "resting"
        # A success on this name deleted the row between the two statements;
        # the second pass counts this guess on a fresh one.
    return "resting"


def _door_rests() -> tuple[tuple[int, timedelta], ...]:
    """Each door rest past the first as (wrong since a success, its length), longest first."""
    rests: list[tuple[int, timedelta]] = []
    after, length = REST_AFTER, REST_FOR
    while length < DOOR_REST_CAP:
        after, length = after + REST_AFTER, min(length * 2, DOOR_REST_CAP)
        rests.append((after, length))
    return tuple(reversed(rests))


#: Read in SQL by `_rest_until`, longest first so the first match is the one.
_DOOR_RESTS: Final = _door_rests()


def _rest_until(in_a_row: Any, since_success: Any, now: datetime, *, door: bool) -> Any:
    """What a guess sets `resting_until` to: a rest's end at `REST_AFTER` in a row, else as it was.

    **The door's rest is read off `since_success` in the same update**, not
    from a count read before it, so guesses in flight together agree on which
    rest they start. A sign in rests `REST_FOR` every time: it holds instead.
    """
    table = PatronSignInFailure
    length = case(
        *((since_success >= after, now + rest) for after, rest in _DOOR_RESTS), else_=now + REST_FOR
    )
    return case((in_a_row >= REST_AFTER, length if door else now + REST_FOR), else_=table.resting_until)


def _held_at(since_success: Any, now: datetime, *, holds: bool) -> Any:
    """What a guess sets `held_at` to: `now` at `HOLD_AFTER` since a success, else as it was."""
    table = PatronSignInFailure
    return case((since_success >= HOLD_AFTER, now), else_=table.held_at) if holds else table.held_at


def _failed(db: Session, now: datetime, device: int | None = None) -> SignInRefused:
    """A wrong guess, already counted under its name: the deployment's count, and the Lectern's. Commits."""
    page = _deployment_failure(db, now)
    _lectern_failure(db, device, now)
    db.commit()
    return SignInRefused("unrecognised", page=page)


def _lectern_key(device: int) -> str:
    """The row a Lectern's failures count on. No name or door key collides: those carry their own prefix."""
    return f"lectern:{device}"


def _lectern_resting(db: Session, device: int | None, now: datetime) -> bool:
    """Whether this Lectern's sign in rests; never for a sign in from home."""
    row = _failures(db, _lectern_key(device)) if device is not None else None
    return row is not None and row.resting_until is not None and now < row.resting_until


def _lectern_failure(db: Session, device: int | None, now: datetime) -> None:
    """Count one failure at this Lectern; the one reaching `LECTERN_REST_AFTER` in its hour rests it. Flushes.

    **The crossing is claimed by `_count_in_window`'s compare and set**, so two
    failures reaching it at once start one rest. The rest starts a fresh hour,
    so the Lectern meets its full ceiling again once the rest is over. The
    check (`_lectern_resting`) and this count are not one claim: a guess
    already past the check when the rest begins still runs, so the bound is
    `LECTERN_REST_AFTER` plus what is in flight.
    """
    if device is None:
        return
    key = _lectern_key(device)
    _count, rests = _count_in_window(db, key, LECTERN_REST_AFTER, now)
    if not rests:
        return
    db.execute(
        update(PatronSignInFailure)
        .where(PatronSignInFailure.key == key)
        .values(resting_until=now + REST_FOR, window_started_at=None, in_window=0, window_paged=False)
        .execution_options(synchronize_session=False)
    )
    logger.warning(
        "A Lectern's patron sign in rests after %d failures",
        LECTERN_REST_AFTER,
        extra=logs.event("patron_sign_in.lectern_rested", lectern_id=device),
    )


def _deployment_failure(db: Session, now: datetime) -> bool:
    """Count one failure deployment wide; whether this one should page. Flushes."""
    _count, page = _count_in_window(db, _DEPLOYMENT_KEY, PAGE_AFTER, now)
    return page


def page_if(db: Session, page: bool) -> None:
    """Page the admins, off the request path, if this failure reached the ceiling.

    Here rather than in a router so SIP2, which has no request, pages as a
    wrong sign in and the HTTP door do. The page names nobody: the count is
    across every name, and a log line already holds the detail. In the
    library's default language.
    """
    if page:
        notifications.page_admins_off_the_request(*sign_in_page_text(mail_text.voice(db)))


def sign_in_page_text(voice: mail_text.Voice) -> tuple[mail_text.Said, mail_text.Said]:
    """The page about failing patron sign ins: its subject and text in `voice`."""
    text = mail_text.say(
        voice,
        "page.patronSignIn.text",
        page_after=PAGE_AFTER,
        rest_after=REST_AFTER,
        hold_after=HOLD_AFTER,
    )
    return mail_text.say(voice, "page.patronSignIn.subject"), text


def resets_page_text(voice: mail_text.Voice) -> tuple[mail_text.Said, mail_text.Said]:
    """The page about forgotten password mails held at the ceiling: its subject and text in `voice`."""
    text = mail_text.say(voice, "page.patronResets.text", ceiling=RESET_MAIL_CEILING)
    return mail_text.say(voice, "page.patronResets.subject"), text


def _count_in_window(db: Session, key: str, ceiling: int, now: datetime) -> tuple[int, bool]:
    """Count one under `key` in its hour: the count, and whether this one should page. Flushes.

    The window is a fixed `PAGE_WINDOW` from its first count. The page comes
    at `ceiling` and is claimed by compare and set on `window_paged`, so two
    requests crossing it at once page once.
    """
    row = _failure_row(db, key, now)
    table = PatronSignInFailure
    stale = row.window_started_at is None or now - row.window_started_at >= PAGE_WINDOW
    values: dict[str, Any] = (
        {"window_started_at": now, "in_window": 1, "window_paged": False}
        if stale
        else {"in_window": table.in_window + 1}
    )
    db.execute(
        update(table)
        .where(table.id == row.id)
        .values(last_failed_at=now, **values)
        .execution_options(synchronize_session=False)
    )
    db.refresh(row)
    if row.in_window < ceiling or row.window_paged:
        return row.in_window, False
    claimed = cast(
        CursorResult[Any],
        db.execute(
            update(table)
            .where(table.id == row.id, table.window_paged.is_(False))
            .values(window_paged=True)
            .execution_options(synchronize_session=False)
        ),
    )
    return row.in_window, claimed.rowcount == 1


def _failures(db: Session, key: str) -> PatronSignInFailure | None:
    return db.scalars(select(PatronSignInFailure).where(PatronSignInFailure.key == key)).one_or_none()


def _failure_row(db: Session, key: str, now: datetime) -> PatronSignInFailure:
    """The row counting under `key`, made if there is none.

    In a savepoint, so a second request making the same row at once loses the
    insert to the unique index and reads the winner's instead of failing.
    """
    row = _failures(db, key)
    if row is not None:
        return row
    try:
        with db.begin_nested():
            row = PatronSignInFailure(key=key, last_failed_at=now)
            db.add(row)
    except IntegrityError:
        row = _failures(db, key)
        if row is None:
            raise
    return row


# ── The validation door ───────────────────────────────────────────────────────
#
# EZproxy asks whether a patron's card number or username and
# password are valid before it serves licensed content (owner, Q206). **The
# answer is yes or no and never the reason**: a caller is a third party, so it
# learns neither the name nor whether the card exists or has expired.

#: How many callers may exist at once. A library has a proxy or two; the bound
#: keeps the list an admin reads short.
MAX_CALLERS: Final = 20


def door_open(db: Session, *, secure: bool) -> bool:
    """Whether the validation door answers: patron accounts offered and its switch on.

    Read with `offered`, so the door is shut outside library mode, over plain
    HTTP, where a password would cross in the clear, and under proxy auth,
    where no patron password is held.
    """
    return offered(db, secure=secure) and settings_store.get_bool(db, SettingKey.PATRON_VALIDATION_ENABLED)


def callers(db: Session) -> list[ValidationCaller]:
    """Every caller, by name."""
    return list(db.scalars(select(ValidationCaller).order_by(ValidationCaller.name, ValidationCaller.id)))


def add_caller(
    db: Session, name: str, now: datetime
) -> tuple[ValidationCaller, str] | Literal["name_taken", "too_many"]:
    """A new caller and its secret, or why not. Commits.

    **The secret is returned once and kept as a digest**: an admin who loses
    it removes the caller and adds another. 256 random bits, so a digest
    needs no key and no bcrypt (`models.ValidationCaller`).
    """
    if (db.scalar(select(func.count()).select_from(ValidationCaller)) or 0) >= MAX_CALLERS:
        return "too_many"
    secret = secrets.token_urlsafe(32)
    caller = ValidationCaller(name=name, secret_hash=_unkeyed_digest(secret), created_at=now)
    db.add(caller)
    try:
        db.commit()
    except IntegrityError:
        # The unique name, which two admins adding one name at once both pass
        # a read for; the secret's digest cannot collide.
        db.rollback()
        return "name_taken"
    return caller, secret


def remove_caller(db: Session, caller_id: int) -> bool:
    """Withdraw a caller, so its secret opens nothing from now on. Commits.

    Whether there was one.
    """
    statement = delete(ValidationCaller).where(ValidationCaller.id == caller_id)
    removed = cast(CursorResult[Any], db.execute(statement))
    db.commit()
    return removed.rowcount == 1


def caller_for(db: Session, secret: str) -> ValidationCaller | None:
    """The caller this secret is, or None: one indexed read of its digest."""
    digest = _unkeyed_digest(secret)
    return db.scalars(select(ValidationCaller).where(ValidationCaller.secret_hash == digest)).one_or_none()


@dataclass(frozen=True)
class DoorAnswer:
    """What the door says, and whether this check's failure reached the deployment's ceiling."""

    valid: bool
    #: For the route to page the admins off the request path, as a sign in's.
    page: bool = False


def validate(db: Session, caller: ValidationCaller, user: str, password: str, now: datetime) -> DoorAnswer:
    """Whether `user` and `password` open a patron account whose card has not
    expired and whom the lifecycle has not locked. Commits.

    `user` is the patron's card number or their account's username, the card
    first, since that is what EZproxy's form asks for. **Each guess counts
    under the account's own door key** (`_door_key`), never the row its sign
    in uses, and that count rests the door after `REST_AFTER` wrong in a row
    but never holds it. A card number is printed on the card and read at the
    desk, so anybody may know one: on the sign in's row a stranger could hold
    the patron's own sign in for `HOLD_LASTS`. **The rest doubles instead**
    (`_rest_until`), from `REST_FOR` up to `DOOR_REST_CAP`, so the worst a
    stranger does is a day without the door (owner, Q235); `docs/security.md`
    measures the guesses that leaves. Neither count reads the other. Every
    wrong check counts toward the deployment's page, as a wrong sign in does.
    A right password forgets the door's count and its doubling. A no is one
    answer for every reason; the log names the caller and the reason and
    nothing typed.
    """
    caller.last_asked_at = now
    name = user.strip()
    account = _door_account(db, name)
    key = _door_key(account.username if account is not None else name.lower())
    if _claim(db, key, now, door=True) is not None:
        return _door_refused(caller, "resting")
    if account is None:
        spend_a_comparison(password)
        return _door_failed(db, caller, now)
    if not verify_password(password, account.password_hash):
        return _door_failed(db, caller, now)
    db.execute(delete(PatronSignInFailure).where(PatronSignInFailure.key == key))
    db.commit()
    if card_expired(db, account.patron_id, now):
        return _door_refused(caller, "expired")
    if _locked(db, account.patron_id):
        return _door_refused(caller, "locked")
    # A right check is the patron using the library (ticket 875): without the
    # stamp, a reader who comes only through the proxy lapses while reading.
    lending.patron_seen(db, account.patron_id, now)
    db.commit()
    return DoorAnswer(valid=True)


def _door_key(name: str) -> str:
    """The row key the door counts a normalised name under, apart from its sign in's `_name_key`."""
    return f"door:{hashlib.sha256(name.encode()).hexdigest()}"


def _door_failed(db: Session, caller: ValidationCaller, now: datetime) -> DoorAnswer:
    """A wrong check, already counted under its door key: the deployment's count. Commits."""
    page = _deployment_failure(db, now)
    db.commit()
    return replace(_door_refused(caller, "unrecognised"), page=page)


def _door_refused(caller: ValidationCaller, reason: str) -> DoorAnswer:
    """A no, logged by caller and reason and never by anything the patron typed."""
    logger.info(
        "Validation caller id %d was answered no: %s",
        caller.id,
        reason,
        extra=logs.event("patron_validation.refused", caller_id=caller.id, reason=reason),
    )
    return DoorAnswer(valid=False)


def _door_account(db: Session, name: str) -> PatronAccount | None:
    """The account a proxy's `user` names: by card number, else by username.

    The card upper cased, as `schemas.patron.CardNumber` stores it and the
    desk compares it, so `ab123` is `AB123`. **The card wins**: a username
    equal to another patron's card number is never found here, and its
    guesses count on the card holder's door key.
    """
    by_card = db.scalars(
        select(PatronAccount)
        .join(Patron, Patron.id == PatronAccount.patron_id)
        .where(Patron.card_number == name.upper())
    ).one_or_none()
    if by_card is not None:
        return by_card
    return db.scalars(select(PatronAccount).where(PatronAccount.username == name.lower())).one_or_none()


def card_expired(db: Session, patron_id: int, now: datetime) -> bool:
    """Whether the patron's card has expired, on the library's date. A patron gone is expired.

    **Expiry is a bar here though it is none at the desk** (`routers/loans.py`):
    a licence for e-content is for the library's current members, and the desk
    shows the date to a person who can renew on the spot, which a proxy cannot.
    **The fee block is no bar** (owner, Q236): it stops borrowing stock, and a
    database licence is not stock. The date is the library's, in its time
    zone where one is set.
    """
    patron = db.get(Patron, patron_id)
    if patron is None:
        return True
    return patron.expires_on is not None and patron.expires_on < _library_today(db, now)


def _locked(db: Session, patron_id: int) -> bool:
    """Whether the patron lifecycle locked this patron (ticket 875): the web
    sign in and the door both refuse them, and only after the right password."""
    return db.scalar(select(Patron.locked_at).where(Patron.id == patron_id)) is not None


def _library_today(db: Session, now: datetime) -> date:
    """Today in the library's time zone, or in UTC where none is set. `now` is naive UTC."""
    zone = fees.zone(db)
    return now.date() if zone is None else fees.local_date(now, zone)


# ── SIP2 ──────────────────────────────────────────────────────────────────────
#
# A vendor that speaks SIP2 asks the validation door's one question over its
# own TLS port (owner, Q207). `sip2.py` is the protocol; this is the door
# behind it, the same door: one caller list, one verdict, one door key per
# card, one page. Its own switch, so an admin opens only the protocol a vendor
# needs. The caller's window is spent by `sip2.Session` under the HTTP door's
# key, so one caller has one window over both.


def sip2_open(db: Session) -> bool:
    """Whether SIP2 answers: patron accounts offered and its switch on.

    Read with `offered` as `door_open` is, and always as secure, since SIP2
    has no plain listener.
    """
    return offered(db, secure=True) and settings_store.get_bool(db, SettingKey.SIP2_ENABLED)


def caller_named(db: Session, name: str, secret: str) -> ValidationCaller | None:
    """The caller with this name and secret, or None: SIP2's login sends both.

    Found by the secret's digest, as `caller_for`, then the name compared,
    so a wrong name costs what a wrong secret does.
    """
    caller = caller_for(db, secret)
    return caller if caller is not None and caller.name == name else None


@dataclass(frozen=True)
class Sip2Door:
    """`sip2.Door` over this module, one database session per answer.

    A session per answer rather than one per connection, since a connection
    lives for hours and the listener asks from a worker thread.
    """

    sessions: Callable[[], Session] = SessionLocal

    def open(self) -> bool:
        with self.sessions() as db:
            return sip2_open(db)

    def login(self, user: str, password: str, now: datetime) -> sip2.Caller | None:
        """The caller, named by its id and its secret's digest, which `validate` checks again."""
        with self.sessions() as db:
            caller = caller_named(db, user, password)
            return None if caller is None else sip2.Caller(caller.id, caller.secret_hash)

    def validate(self, caller: sip2.Caller, patron: str, password: str, now: datetime) -> sip2.Verdict:
        """The verdict for a caller reloaded now: one withdrawn since its login or during the check closes.

        Pages the admins as the HTTP door does when the check's failure
        reached the deployment's ceiling.
        """
        with self.sessions() as db:
            row = _reloaded(db, caller)
            answer = None if row is None else _checked(db, row, patron, password, now)
            if answer is None:
                return sip2.Verdict.CLOSE
            page_if(db, answer.page)
            return sip2.Verdict.VALID if answer.valid else sip2.Verdict.NOT_VALID


def _reloaded(db: Session, caller: sip2.Caller) -> ValidationCaller | None:
    """The row the connection logged in as, or None once it is withdrawn.

    **Compares the digest as well as the id.** SQLite gives a deleted top id to
    the next caller added, so a reload by id alone would carry a withdrawn
    caller's connection over to the new one, its window and its `last_asked_at`.
    """
    row = db.get(ValidationCaller, caller.id)
    return row if row is not None and row.secret_hash == caller.identity else None


def _checked(
    db: Session, row: ValidationCaller, patron: str, password: str, now: datetime
) -> DoorAnswer | None:
    """`validate` for a reloaded caller, or None when the caller was withdrawn before the check wrote.

    `validate` writes the caller's `last_asked_at`, and a `remove_caller`
    landing between the reload and that write leaves the UPDATE matching no
    row, which SQLAlchemy raises as `StaleDataError`. It is the first write of
    the check, so rolling back loses nothing committed, and the connection
    closes as for a caller withdrawn before the reload. Uncaught it would
    reach the listener as a failed message.
    """
    try:
        return validate(db, row, patron, password, now)
    except StaleDataError:
        db.rollback()
        return None


# ── Housekeeping ──────────────────────────────────────────────────────────────

#: How long a row nothing needs any more is kept: a spent session, or a failure
#: count that never reached a hold. Long enough to read in a log beside it.
KEPT_FOR: Final = timedelta(days=1)


def purge(db: Session, now: datetime) -> None:
    """Delete the rows nothing reads any more. Flushes; the caller commits.

    On the overdue ticker's beat, and from `POST /api/loans/circulation/prune`
    where `ENABLE_OVERDUE_TICKER=false` stops the ticker. Without either a
    name's quiet failure count never lapses, so typos add up toward a hold.

    Used and expired codes, **but none within `RESET_MAIL_EVERY` of its
    issue**: `_mailed_lately` reads those to bound a mailbox, and deleting a
    spent one early would let the form mail again at once. Failure counts
    quiet for `KEPT_FOR` that never reached a hold, and holds past
    `HOLD_LASTS`, which `_claim` already treats as gone. **A door count that
    has rested is kept `DOOR_REMEMBERS` quiet**, or its doubling would lapse
    the day its longest rest ends (`DOOR_REST_CAP`). Sessions ended
    `KEPT_FOR` ago, and those past the cap by as long that nothing ended,
    since a session idle or capped is marked ended only when its token is
    next shown. An email address waiting for a lapsed code, which is a
    person's address kept for nothing.
    """
    stale = now - KEPT_FOR
    failure = PatronSignInFailure
    rested_door = failure.key.startswith("door:") & (failure.since_success >= REST_AFTER)
    db.execute(
        delete(PatronCode)
        .where(
            or_(PatronCode.used_at.is_not(None), PatronCode.expires_at <= now),
            PatronCode.created_at <= now - RESET_MAIL_EVERY,
        )
        .execution_options(synchronize_session=False)
    )
    db.execute(
        delete(PatronSignInFailure)
        .where(
            or_(
                failure.held_at.is_(None) & (failure.last_failed_at <= stale) & ~rested_door,
                rested_door & (failure.last_failed_at <= now - DOOR_REMEMBERS),
                failure.held_at <= now - HOLD_LASTS,
            )
        )
        .execution_options(synchronize_session=False)
    )
    db.execute(
        delete(PatronSession)
        .where(or_(PatronSession.ended_at <= stale, PatronSession.started_at <= stale - HOME_CAP))
        .execution_options(synchronize_session=False)
    )
    db.execute(
        update(PatronAccount)
        .where(PatronAccount.pending_email_expires_at <= now)
        .values(pending_email=None, pending_email_digest=None, pending_email_expires_at=None)
        .execution_options(synchronize_session=False)
    )
    db.flush()
