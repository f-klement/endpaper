"""Chasing overdue loans, by sending one digest on every channel that is on, and paging the
admins on the same channels.

**Private books are excluded from every sender that pushes.** A channel has no
member identity behind it and lands where the whole household reads, so putting a
private book's title through one defeats the single promise the data model makes.

**The in app channel is the exception, and it is the rule rather than a hole in
it.** Its audience is a member, so `overdue_for_viewer` roots the query at the Shelf, through
`lending.Loans.seen_by`, and each reader gets exactly what `visible_to` grants,
their own private books included: being told about your own book is not a
disclosure. That is why this module's exemption from the Shelf rule covers **the
digest only**. The digest has no viewer; that query does.

**Three channels rather than the webhook alone**, because a webhook makes the
household build the receiver: most have none and no intention of writing one, so
the feature was off for them in practice. SMTP is universal and Telegram is one
fixed host, so neither costs a service.

**The patron notice is the one pushing audience that carries a private book**,
because being reminded of a book you hold is not a disclosure (owner, 2026-11-22).
It goes to one patron's own address, or their guarantor's (ticket 885), about
that patron's loans and nobody else's, from its own selection:
`due_for_patrons`. A member's `User.email` is still read by nothing here; a
member is chased in the app.

`notified_at` is stamped when **at least one pushing channel** delivered, because
the column records that a reminder went out and one did. Stamping only when every
channel delivered turns one broken channel into silence on all of them.

**The patron notice keeps its own stamp, `patron_notified_at`** (owner's decision
on #24), for the same reason one level up: with one stamp for both audiences, a
digest that delivered would silence a patron whose mail failed for the whole
interval, and the other way round. Each selection reads its own column.
"""

import asyncio
import hashlib
import hmac
import json
import logging
import re
import smtplib
import threading
import traceback
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from itertools import groupby
from operator import itemgetter
from types import MappingProxyType
from typing import Any, Final, Literal, TypeIs, assert_never, get_args
from urllib.parse import urlparse

import httpx
from sqlalchemy import case, or_, update
from sqlalchemy.exc import DBAPIError, PendingRollbackError
from sqlalchemy.orm import InstrumentedAttribute, Query, Session, joinedload, selectinload
from sqlalchemy.sql.elements import ColumnElement

import circulation
import errors
import fees
import lending
import letters
import logs
import mail_text
import mailer
import patrons
import printing
import settings_store
import tallies
from database import SessionLocal
from enums import InboxTab, OverdueNotifyReason, OverdueSender, PatronMessageKind, SettingKey, Ticker
from models import Book, Loan, Patron, Pickup, User, outside_restricted
from schemas.settings import MAX_NOTICE_LEAD_DAYS, MAX_REMINDER_DAYS, MIN_NOTICE_LEAD_DAYS, MIN_REMINDER_DAYS
from shelf import Shelf

logger = logging.getLogger("endpaper.notifications")

#: The receiver is somebody's own script or bridge, so it is allowed to be slow,
#: but not allowed to hold this process open. The ticker is one task; a hung
#: request would stop every later run, not only this one.
#:
#: **Passed to httpx *and* wrapped in `asyncio.timeout`, because httpx's is per
#: operation.** A receiver dribbling its status line one byte at a time restarts
#: httpx's read clock on every byte and holds the ticker open indefinitely,
#: which is the exact thing the paragraph above says this constant prevents.
#: Measured on httpx 0.28.1, twenty trickled bytes took 18.0s under a 1.0s
#: timeout. `fetch.TIMEOUT_SECONDS` carries the same note for the same reason.
TIMEOUT_SECONDS = 10.0

#: How often the background task looks. Hourly rather than daily, so a
#: library that sets a one day interval gets a reminder within an hour of it
#: coming due rather than at whatever time the container last restarted.
TICK_SECONDS = 60 * 60

EVENT_NAME = "overdue_loans"
SIGNATURE_HEADER = "X-Endpaper-Signature"

#: How long the whole mail conversation may take, in seconds.
#:
#: `mailer.TIMEOUT_SECONDS` bounds each socket operation, and a conversation is
#: connect, EHLO, STARTTLS, EHLO, AUTH, MAIL, RCPT, DATA. This bounds the lot.
#:
#: **It bounds the caller, not the thread**, and that is a real limitation
#: stated rather than hidden: `asyncio.to_thread` cannot be cancelled, so a
#: server that stops answering costs one worker thread until its own socket
#: timeout expires. What it buys is the thing that matters, which is that the
#: hourly ticker and `POST /api/loans/overdue/notify` are held by it once per
#: mail sender at most: the patron notice stops at its first failure other than
#: a refused recipient (`_mail_patrons`), so a server that is down costs one
#: deadline rather than one per patron.
MAIL_DEADLINE_SECONDS = 30.0

#: Telegram's one host, as a constant and **deliberately not a setting**.
#:
#: This is the property that makes Telegram a safer sender than the webhook
#: rather than a second copy of it: the webhook posts the library's book titles
#: wherever an admin typed, and this posts them to exactly one place that the
#: app, not the configuration, chose. Making the host settable would give that
#: away and buy nothing, since a different host would not be Telegram.
TELEGRAM_API: Final = "https://api.telegram.org"

#: `<digits>:<secret>`, which is the documented shape of a bot token.
#:
#: Matched before the token is put in a URL **path**, which is where Telegram
#: takes it. A token containing `/` or `..` would otherwise choose the method
#: being called, or walk up out of `/bot<token>/` entirely, from a settings row
#: a restore can write without passing any schema.
_TELEGRAM_TOKEN: Final = re.compile(r"^[0-9]{1,20}:[A-Za-z0-9_-]{20,255}$")

#: A numeric chat id, negative for a group, or an `@public_channel` name.
#:
#: In the JSON body rather than the path, so this is not a traversal. It is
#: refused anyway because a chat id that is not a chat id is a configuration
#: mistake worth naming on the settings screen, rather than a 400 from Telegram
#: that reaches nobody.
_TELEGRAM_CHAT: Final = re.compile(r"^(-?[0-9]{1,32}|@[A-Za-z][A-Za-z0-9_]{4,63})$")

#: Telegram's own limit on one message, in **UTF-16 code units**.
#:
#: **Counted in those units, not in characters, and the difference is a live
#: bug rather than pedantry.** A code point outside the BMP is one character and
#: *two* UTF-16 units, so `len()` under-counts exactly where a book title
#: carries an emoji. Measured: 2,100 grinning faces are 2,100 characters and
#: **4,200** units, which `len()` passes as under 4096 and Telegram rejects with
#: a 400. That is member-supplied catalogue content silently stopping every
#: household reminder, which is the same failure class the `parse_mode`
#: decision exists to avoid, on the same input. `_utf16_units` is the measure.
#:
#: **The digest is truncated to one message rather than split across several.**
#: Two messages are two sends, and a run where the first succeeded and the
#: second failed is a partial delivery that `run_digest` would have to decide
#: what to do with. One message is one outcome.
TELEGRAM_MAX_UNITS: Final = 4096


class WebhookRefused(Exception):
    """The destination is not one this app will post to."""


class TelegramRefused(Exception):
    """The bot token or the chat id is not one this app will send with."""


#: Every way a sender declines before opening a socket.
#:
#: A tuple rather than one base class, because `mailer.MailRefused` lives in the
#: module that owns SMTP and importing a base from here would be a cycle. The
#: cost is this line; the benefit is that neither module has to know the other's
#: hierarchy.
#:
#: `settings_store.UnreadableSecret` is the fourth: the webhook secret or the bot
#: token sealed under a key this deployment no longer has. Read before anything
#: is dialled, it is a setting to enter again, never an unsigned or tokenless send.
_REFUSALS: Final = (WebhookRefused, TelegramRefused, mailer.MailRefused, settings_store.UnreadableSecret)


def checked_url(raw: str) -> str:
    """The webhook URL, if it is one at all.

    Checked here as well as in `SettingsUpdate`, and the duplication is the
    point: the schema guards the one writer that goes through it, and a restore
    writes the settings table straight through Core. This is the check that
    still runs for a row nobody validated.

    It refuses a scheme, not a destination. An admin can aim this inside the
    cluster, and that is an admin-to-admin capability of the same class as
    restore; a blocklist of private ranges would look like a control without
    being one, since DNS resolves after the check. `docs/security.md` says so
    rather than pretending otherwise.
    """
    trimmed = (raw or "").strip()
    if not trimmed:
        raise WebhookRefused("No webhook URL is configured.")
    try:
        parsed = urlparse(trimmed)
        # **Read for its check, not its value.** `urlparse` never looks at the
        # port until `.port` is asked, and a port outside 0 to 65535 reaches the
        # connect, which fails as an `ExceptionGroup` around `OverflowError`.
        # One side effect: `:8_080`, which httpx reads as 8080, is refused here
        # too.
        _ = parsed.port
    except ValueError:
        # An unclosed IPv6 bracket raises rather than parsing, and so does a
        # port out of range. **`_run_sender` would catch either, and the
        # refusal still matters**: caught there it is `UNEXPECTED`, a code
        # defect logged with its frames, where this names a setting the admin
        # can fix and puts it on the settings screen as one.
        raise WebhookRefused("The webhook URL could not be read as a URL.") from None
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise WebhookRefused("The webhook URL must start with http:// or https://")
    return trimmed


def reminder_days(db: Session) -> int:
    return settings_store.get_int(
        db,
        SettingKey.OVERDUE_REMINDER_DAYS,
        minimum=MIN_REMINDER_DAYS,
        maximum=MAX_REMINDER_DAYS,
    )


def overdue_clauses(now: datetime) -> list[ColumnElement[bool]]:
    """What makes a loan overdue and still worth looking at, in one place.

    **Four callers** ask this question: `lending.Loans.overdue`, the two
    counts below, and the library's overdue figure in `analytics.py`.
    Restating it in any of them is how they drift, and they already had: the private count
    carried a `notified_at` clause copied from the digest, where it does not
    belong, and under-reported because of it.

    It was five until the loan door landed. `routers/loans.list_loans` and
    `overdue_for_viewer` both stopped calling this directly and now reach it
    through `Loans.overdue`, which is one caller rather than two.

    Public, not `_overdue_clauses`, because of the caller in `lending.py`: a
    name another module reaches for is not private, whatever the underscore
    says.

    **The Python form of the same rule is `lending.is_overdue`**, which is what
    the serialised `is_overdue` flag and `days_overdue` both read. This one
    carries a clause the Python form cannot: `Book.deleted_at`, because
    these queries join `books` and a per loan predicate has no book to test.
    `tests/test_lending.py` asserts the two agree, and pins **four** of these
    five clauses; the fifth is named there and cannot be pinned by that test.
    A loan claimed returned (ticket 844) is not chased: the claim clause takes
    it off every list, count and digest here at once.
    """
    return [*_open_loan_clauses(), Loan.due_at.isnot(None), Loan.due_at < now]


def _open_loan_clauses() -> list[ColumnElement[bool]]:
    """A loan still out and still worth a mail: the part of `overdue_clauses` that does not read the date.

    `due_soon_for_patrons` reads it too, so a claimed return or a trashed Book
    leaves the due soon notice by the same clause that takes it off the overdue
    lists. Restated there, either line could go with every test green.
    """
    return [
        Loan.returned_at.is_(None),
        Loan.claimed_returned_at.is_(None),
        Book.deleted_at.is_(None),
    ]


def _not_chased_since(
    stamp: InstrumentedAttribute[datetime | None], now: datetime, days: int
) -> ColumnElement[bool]:
    """Never chased, or chased longer ago than the reminder interval, by one audience's stamp.

    The cadence of every pushing sender: one notice per loan per interval at
    most **per audience**. `stamp` is `Loan.notified_at` for the digest and
    `Loan.patron_notified_at` for the patron notice, so a failure on one
    audience never holds the other back (owner, 2026-11-22). Written once
    for both selections below, so they cannot come to disagree about how often.
    """
    cutoff = now - timedelta(days=days)
    return (stamp.is_(None)) | (stamp < cutoff)


def due_for_reminder(db: Session, now: datetime, days: int) -> list[Loan]:
    """Open loans past their date that nothing has chased recently.

    **`Loans.for_a_channel`, which is the audience rather than a filter.** The
    privacy exclusion is that constructor's and is written there, including why
    it is not `seen_by` with an admin's id and why `.is_(False)` is the only
    safe spelling. Excluded **in the query**, not filtered out afterwards, so a
    counting mistake downstream cannot put a private title in the payload.

    One clause is this query's own, and it is the one thing about a reminder
    that is not about a loan: never notified, or notified longer ago than the
    interval. That is the whole state this feature keeps, which is why it is
    added here through `as_query` rather than owned by the door.
    """
    return (
        lending.Loans.for_a_channel(db)
        .overdue(now)
        .as_query()
        .options(joinedload(Loan.book), joinedload(Loan.loaned_to))
        .filter(_not_chased_since(Loan.notified_at, now, days))
        .order_by(Loan.due_at, Loan.id)
        .all()
    )


def due_for_patrons(db: Session, now: datetime, days: int) -> list[Loan]:
    """Overdue loans to a patron that the patron notice has not chased recently, **private Books included**.

    **The patron notice's own selection, and the one place a pushing sender
    reads a private Book.** Its audience is the patron the loan went to, and a
    Book in that patron's hands is not disclosed to them by a reminder
    (owner, 2026-11-22). So this is not `Loans.for_a_channel`: that shelf drops every
    private Book, which here would be the borrower never being chased for the
    one book the library most wants back.

    **Safe only because of how it is consumed.** `_mail_patrons` groups these
    by `loaned_to_patron_id` and sends each patron their group alone, to the
    address on their record. Handing this list to a channel sender would post
    private titles to the household; `_push` keeps the two selections apart.

    A bare join rather than a Shelf, for the reason `JOIN_CALLERS` gives this
    module: there is no member viewer, and the partition is on the borrower.
    `overdue_clauses` carries `Book.deleted_at`, so a trashed Book is not
    chased. Ordered by patron, so one patron's loans are adjacent.

    **Never a reading room loan** (`Loan.in_building`, owner Q197 of ticket
    848): a copy still out at closing is likelier a return the desk missed
    than a patron who left with it, so staff see it on the overdue list and
    the digest, and the patron is not mailed.
    """
    return (
        _patrons_overdue(db, now)
        .filter(_not_chased_since(Loan.patron_notified_at, now, days))
        .order_by(Loan.loaned_to_patron_id, Loan.due_at, Loan.id)
        .all()
    )


def _patrons_overdue(db: Session, now: datetime) -> Query[Loan]:
    """Overdue loans to a patron, **private Books included**, never a reading room loan.

    What both patron selections start from: `due_for_patrons`, which the mail
    reads, and `notice_letters`, which the paper does. A bare join rather than
    a Shelf, for `due_for_patrons`' reason; each consumer hands a patron their
    own loans alone.
    """
    return (
        db.query(Loan)
        .join(Book, Loan.book_id == Book.id)
        .options(joinedload(Loan.book), joinedload(Loan.loaned_to_patron))
        .filter(*overdue_clauses(now), Loan.loaned_to_patron_id.isnot(None), Loan.in_building.is_(False))
    )


def count_private_overdue(db: Session, now: datetime) -> int:
    """How many overdue loans the privacy exclusion held back.

    **The number for a sender whose audience is a channel**, so it says how much
    the household is not being told rather than naming anything. The patron
    notice withholds none of these from the patron holding one, and reports 0.

    **A copy on a restricted shelf is held back with the private ones**
    (design section 4 of ticket 824): `Loans.for_a_channel` drops it through
    the public criteria, so it is counted here or the count would undersay what
    the channel is not told. Such a loan predates the mark, since marking a
    lent shelf and lending a restricted copy are both refused.

    **No reminder interval here**, unlike the digest: this counts what is overdue
    rather than what is due to be chased again.
    """
    return (
        db.query(Loan)
        .join(Book, Loan.book_id == Book.id)
        .filter(*overdue_clauses(now), or_(Book.is_private.is_(True), ~outside_restricted()))
        .count()
    )


def count_overdue(db: Session, now: datetime) -> int:
    """Every open overdue loan, private books included.

    The number the in app channel is showing, across the whole household. Not
    the number any one member sees: each of them sees the slice
    `overdue_for_viewer` gives them, and the slices overlap. It is reported to
    an admin pressing "Send now", who already reads `count_private_overdue`
    beside it, so it discloses nothing new.

    No reminder interval, for the reason `count_private_overdue` states: the in
    app notice is read rather than sent, so nothing about it is quieted by
    `notified_at`.
    """
    return db.query(Loan).join(Book, Loan.book_id == Book.id).filter(*overdue_clauses(now)).count()


def sees_every_loan(db: Session, viewer: User) -> bool:
    """Whether this viewer reads the whole overdue list rather than their own.

    **Library mode, or an admin.** The owner settled the audiences per sender:
    the household channels never go to a borrower. Telegram goes to a chat, the
    webhook to its configured URL, and mail to the household addresses in
    `overdue_mail_to`. The in app notice is per member **except in library mode
    or for an admin**, where the reader is staff checking open reminders and
    outstanding books. A volunteer at an archive is not an admin and still has
    to chase a book somebody else lent out, which is the refusal this clause
    lifts.

    What this must not become is `admins see all`: an admin is not a superuser
    over another member's private books anywhere else in this app, and this is
    not the thing that makes them one. The same holds of the mode. Both arms of
    `overdue_for_viewer` are narrowed by the Shelf either way, so **neither
    clause here can reach a book its viewer may not see**; this decides only
    whether the loans are further narrowed to the ones the viewer is party to.

    That is the whole of the library mode relaxation, and it is narrower than
    the ticket that asked for it. `visible_to` already admits every non private
    Book, so the loans list has always shown every Loan over one: what a member
    could not read was a loan they were not **party to** on the overdue page,
    which is this arm and not a book predicate. `tests/routers/test_loans.py`
    pins both halves, including that a private book somebody else added stays
    out with the mode on.

    `db` rather than a resolved boolean passed down, because this is the one
    place the difference is decided and a caller that resolved it could pass
    the wrong answer. It is one row read per call, on a function called once
    per request, beside the row `list_overdue` already reads.
    """
    return settings_store.library_mode(db) or viewer.is_admin


def overdue_for_viewer(db: Session, viewer: User, now: datetime) -> Query[Loan]:
    """The overdue loans the in app notice tells **this member** about.

    **Rooted at the Shelf**, which is what makes this different from every other
    sender in the module: it has a viewer, so it inherits `visible_to` and shows
    a member their own private books without disclosing anybody else's.
    `Loans.seen_by` is where that rooting lives now.

    **The lender-or-borrower arm is written here and not behind that door**,
    because it is not a property of a loan: it is the decision `sees_every_loan`
    makes about who may read what. A `.overdue(now)` that carried it by default
    would hand every member the admin view of who is holding which book, with
    nothing at the call site to notice.

    **Returns the query rather than the rows**, so the caller chooses between
    counting and listing without a second implementation of the rule.
    """
    query = lending.Loans.seen_by(db, viewer.id).overdue(now).as_query()
    if not sees_every_loan(db, viewer):
        query = query.filter(
            or_(
                Loan.loaned_to_user_id == viewer.id,
                Loan.loaned_by_user_id == viewer.id,
            )
        )
    return query.order_by(Loan.due_at, Loan.id)


def build_digest(loans: list[Loan], now: datetime) -> dict[str, Any]:
    """One JSON object describing every loan worth chasing.

    One request per run rather than one per loan: the receiver is a channel,
    and eight separate messages about eight books is the behaviour people turn
    off. `days_overdue` is computed here rather than left to the receiver, so a
    three-line script can render a useful line without doing date arithmetic.
    It comes from `lending`, which is where the loans list reads it too.
    """
    return {
        "event": EVENT_NAME,
        "generated_at": now.isoformat(),
        "count": len(loans),
        "loans": [
            {
                "loan_id": loan.id,
                "book_id": loan.book_id,
                "title": loan.book.title if loan.book else "",
                # A member's username, the free-text name of somebody with no
                # account, or null for a patron or an erased borrower: a
                # patron's record never leaves for a channel, which is a third
                # party. See `ck_loans_one_borrower`.
                "borrower": (loan.loaned_to.username if loan.loaned_to else loan.loaned_to_name),
                "due_at": loan.due_at.isoformat() if loan.due_at else None,
                # `lending.days_overdue`, not the subtraction that was inline
                # here, so the number a receiver reads and the number the loans
                # list shows cannot come to differ. Same value for every input
                # this function is given: it is handed unreturned overdue loans
                # only, so neither of that function's two extra arms is
                # reachable from here.
                "days_overdue": lending.days_overdue(loan, now),
                # A reading room loan, overdue to staff only and marked so
                # (owner, Q197 of ticket 848): still out at closing is likelier
                # a return the desk did not scan than a patron gone with it.
                "in_building": loan.in_building,
            }
            for loan in loans
        ],
    }


def _utf16_units(text: str) -> int:
    """How long Telegram thinks this message is.

    Telegram counts a message in UTF-16 code units, which is what its 4096 is
    denominated in. `len()` counts code points, and the two differ by one for
    every character outside the BMP: an emoji in a book title, a rarer CJK
    ideograph, a mathematical alphanumeric. `len()` therefore **under**-counts,
    which is the wrong direction, because it passes a message the API refuses.

    `utf-16-le` rather than `utf-16`, which prepends a two byte BOM and would
    make every message read one unit longer than it is.
    """
    return len(text.encode("utf-16-le")) // 2


def render_text(
    digest: dict[str, Any], *, voice: mail_text.Voice, limit: int | None = None
) -> mail_text.Said:
    """The same digest as plain text, for the two senders a person reads.

    **`build_digest` stays the single source of what a reminder says.** This
    renders that object and adds nothing to it, so the three senders differ in
    transport and in audience and never in content. A second place that decided
    what a reminder mentions is how the webhook and the chat message drift into
    describing different libraries.

    In `voice`, which the senders take from `mail_text.voice`: the library's
    default language, since the household has many readers and no one of them
    is asked.

    `limit` is in **UTF-16 code units**, and says how many entries were dropped,
    so a household with two hundred overdue books gets a message Telegram will
    accept rather than a 400 nobody sees. Only Telegram passes one; mail has no
    such ceiling. See `TELEGRAM_MAX_UNITS` for why the unit is not characters.
    """
    header = _header(voice, digest)
    lines = [_entry(voice, entry) for entry in digest["loans"]]

    if limit is None:
        return _assembled(voice, header, lines, 0)
    return _fitted(voice, header, lines, limit)


def _header(voice: mail_text.Voice, digest: dict[str, Any]) -> mail_text.Said:
    """The count of overdue books, then the desk's counts as a paragraph of their own where
    the digest carries them (`_inbox`). Part of the header rather than an entry, so
    Telegram's ceiling drops a loan before it drops the line."""
    count = mail_text.stopped(_subject(voice, digest["count"]))
    inbox = digest.get("inbox")
    if inbox is None:
        return count
    return mail_text.lines([count, "", _desk_line(voice, inbox)])


def _desk_line(voice: mail_text.Voice, counts: dict[str, int]) -> mail_text.Said:
    return mail_text.say(voice, "overdue.inbox", to_fetch=counts["to_fetch"], to_fill=counts["to_fill"])


def _entry(voice: mail_text.Voice, entry: dict[str, Any]) -> mail_text.Said:
    """One loan's line, marked "Reading room" for a loan lent in the building
    (owner, Q197 of ticket 848), so staff check the shelf first. A digest
    built before the mark existed carries no `in_building` and reads as an
    ordinary loan."""
    key = "overdue.entryReadingRoom" if entry.get("in_building") else "overdue.entry"
    return mail_text.say(
        voice,
        key,
        title=entry["title"] or mail_text.say(voice, "overdue.untitled"),
        borrower=entry["borrower"] or mail_text.say(voice, "overdue.noName"),
        days=_days(voice, entry["days_overdue"]),
    )


def _assembled(
    voice: mail_text.Voice, header: mail_text.Said, kept: list[mail_text.Said], dropped: int
) -> mail_text.Said:
    """The message from its header, the entries kept, and how many were left out.

    The one place the message's layout is written, because `_fitted` builds it
    for every candidate as well as for the final text, and two spellings of the
    layout could measure one message and send another.
    """
    tail: list[mail_text.Line] = []
    if dropped:
        tail = ["", mail_text.say(voice, "overdue.more", count=dropped)]
    return mail_text.lines([header, "", *kept, *tail])


def _fitted(
    voice: mail_text.Voice, header: mail_text.Said, lines: list[mail_text.Said], limit: int
) -> mail_text.Said:
    """As many entries as fit in `limit` UTF-16 units, then a count of the rest."""
    kept: list[mail_text.Said] = []
    # Rebuilt on every candidate rather than measured incrementally: the tail
    # grows as entries are dropped, so a running total is wrong by the width of
    # its own sentence exactly when the message is closest to the limit.
    for line in lines:
        candidate = _assembled(voice, header, [*kept, line], len(lines) - len(kept) - 1)
        if _utf16_units(candidate) > limit:
            break
        kept.append(line)

    rendered = _assembled(voice, header, kept, len(lines) - len(kept))
    if _utf16_units(rendered) <= limit:
        return rendered

    # The header alone can exceed a very small limit, and a hard cut is better
    # than a send this module knows will be refused. Dropped a code point at a
    # time rather than sliced: a slice counted in units could land between the
    # halves of a surrogate pair, and a code point is never more than two units,
    # so this cannot overshoot. `rendered` here is the header and the tail,
    # because nothing longer than the limit was ever kept.
    while rendered and _utf16_units(rendered) > limit:
        rendered = mail_text.head(rendered, len(rendered) - 1)
    return rendered


def sign(body: bytes, secret: str) -> str:
    """`sha256=<hex>`, over the **raw body** the receiver will read.

    Over the bytes rather than over a re-serialised dict, because the receiver
    verifies what arrived on the wire and any difference in key order or
    separators makes an honest payload fail its own signature.
    """
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


async def _post(url: str, body: bytes, headers: dict[str, str]) -> None:
    """POST a body outward, or raise. The one outbound send in this module.

    **Redirects are not followed.** A 302 from the configured host to somewhere
    else would send the library's book titles to a destination nobody
    approved, and this is the one request in the app whose payload is
    catalogue content going somewhere unauthenticated. `fetch.get` refuses a
    redirect that leaves the host; this refuses one at all, because there is no
    hop a send needs and the payload is going out rather than coming in.

    **The reply is never read**, which is why this streams. `client.post`
    buffers the whole body, and the only thing done with it is
    `raise_for_status`, which reads the status line. A receiver answering a
    hostile reply would otherwise fill the pod on the hourly ticker, with no
    member action involved at all. Streaming and not reading costs nothing: the
    status is on the response before the body is touched.

    Telegram uses this too, and gets both properties for free. Not reading the
    reply also means its error JSON, which quotes the request back, never
    reaches a log.
    """
    async with (
        asyncio.timeout(TIMEOUT_SECONDS),
        httpx.AsyncClient(timeout=TIMEOUT_SECONDS, follow_redirects=False) as client,
        client.stream("POST", url, content=body, headers=headers) as response,
    ):
        response.raise_for_status()


async def post_digest(url: str, body: bytes, secret: str) -> None:
    """POST the digest to the webhook, signed when a secret is set."""
    headers = {"Content-Type": "application/json"}
    if secret:
        headers[SIGNATURE_HEADER] = sign(body, secret)
    await _post(url, body, headers)


def telegram_url(token: str) -> str:
    """The one endpoint this app calls, with the token where Telegram wants it.

    **The token is a path segment, so this string is a secret.** It must never
    be logged, put in an exception message, or returned from the API. `logs.host`
    exists for the log line and answers `api.telegram.org`, which is a constant
    and therefore discloses nothing.
    """
    return f"{TELEGRAM_API}/bot{token}/sendMessage"


async def send_telegram(db: Session, text: mail_text.Said) -> None:
    """Send the digest to the household chat, or raise.

    **No `parse_mode`.** With one set, Telegram parses the message as HTML or as
    Markdown and rejects the whole send on an unbalanced character: a book
    titled `Kiss & Tell`, `*Star*` or `a_b` would silently stop every reminder,
    and the failure is a 400 with the borrower's own catalogue to blame. Plain
    text has no such character. The same trap, with the same fix, is documented
    for this household's own pager.

    `disable_web_page_preview` because a title that looks like a URL would
    otherwise make Telegram fetch it and render a card under the reminder.
    """
    token = settings_store.in_force(db, SettingKey.TELEGRAM_BOT_TOKEN).strip()
    chat = settings_store.in_force(db, SettingKey.TELEGRAM_CHAT_ID).strip()
    if not token:
        raise TelegramRefused("No Telegram bot token is configured.")
    if not _TELEGRAM_TOKEN.match(token):
        # The shape, never the value: this sentence reaches an admin and a log.
        raise TelegramRefused("The Telegram bot token is not a bot token.")
    if not _TELEGRAM_CHAT.match(chat):
        raise TelegramRefused("The Telegram chat id is not a chat id.")

    body = json.dumps({"chat_id": chat, "text": text, "disable_web_page_preview": True}).encode("utf-8")
    await _post(telegram_url(token), body, {"Content-Type": "application/json"})


async def send_mail(
    db: Session,
    subject: mail_text.Said,
    text: mail_text.Said,
    *,
    to: str | None = None,
    attachments: tuple[mailer.Attachment, ...] = (),
) -> None:
    """Send the digest to the household mailbox, or to `to` alone, or raise.

    `to` is one patron's own address, for the patron notice, or one admin's,
    for a scheduled report (`reports`). Through `checked_config`'s
    `recipients`, so it meets the same refusals the household address does and
    the household address is never added beside it.

    **`attachments` reach `mailer.send` only when there are some**, so a
    stand in for it taking the three arguments every other message hands it
    keeps working.

    **On a worker thread.** `smtplib` is blocking and every FastAPI handler that
    reaches here is `async def`, so calling it inline would stop the event loop
    for the length of an SMTP conversation. `routers/imports.py` carries the
    measurement for the same mistake made the other way round: 7ms against 14.4
    seconds.

    The deadline bounds this coroutine, not the thread. See
    `MAIL_DEADLINE_SECONDS`.
    """
    config = mailer.checked_config(db, recipients=None if to is None else (to,))
    async with asyncio.timeout(MAIL_DEADLINE_SECONDS):
        if attachments:
            await asyncio.to_thread(mailer.send, config, subject, text, attachments)
        else:
            await asyncio.to_thread(mailer.send, config, subject, text)


#: The webhook event a page to the admins carries, beside the digest's.
PAGE_EVENT_NAME: Final = "admin_page"


def page_admins_off_the_request(subject: mail_text.Said, text: mail_text.Said) -> None:
    """Start `page_admins` on a thread of its own and return at once.

    **Not a `BackgroundTasks` task**: a route pages on a refusal, and a route
    that raises its refusal drops every task it added. Off the request path
    either way, so the answer's timing says nothing about the page.
    """
    threading.Thread(
        target=asyncio.run, args=(page_admins(subject, text),), name="admin-page", daemon=True
    ).start()


async def page_admins(subject: mail_text.Said, text: mail_text.Said) -> None:
    """Tell the admins something urgent on every channel the digest pushes on. Never raises.

    The digest's own switches and destinations, so an admin who set up one
    channel is reached without a second; the patron notice is left out, being
    a patron's own address. For a background task: it opens its own session,
    and a failure is logged by type alone, for `_run_sender`'s reason that an
    error's message can carry a webhook's URL or a bot token. `text` must carry
    no private title, as the digest's pushing channels carry none.
    """
    with logs.job("admin_page"), SessionLocal() as db:
        for sender in _staff_channels(db):
            try:
                await _page(sender, db, subject, text)
            except Exception as error:  # noqa: BLE001  one channel's failure is not the others'
                logger.warning(
                    "The %s page to the admins failed: %s",
                    sender.value,
                    _shape(error),
                    extra=logs.event("admin_page.failed", sender=sender.value, error_type=_shape(error)),
                )


async def tell_staff(
    db: Session, subject: mail_text.Said, text: mail_text.Said, *, event: str, data: Mapping[str, Any]
) -> bool:
    """`subject` and `text` on every channel the digest pushes on, and whether any took it.

    For a caller that records what it told, as the desk line does
    (`run_desk_line`), and so sends again on its next tick where no channel
    took it. Never raises, for `page_admins`'s reason; a failure is logged by
    type alone. `text` must carry no name and no private title.
    """
    took = False
    for sender in _staff_channels(db):
        try:
            await _page(sender, db, subject, text, event=event, data=data)
        except Exception as error:  # noqa: BLE001  one channel's failure is not the others'
            logger.warning(
                "The %s %s line failed: %s",
                sender.value,
                event,
                _shape(error),
                extra=logs.event(
                    "staff_line.failed", sender=sender.value, line=event, error_type=_shape(error)
                ),
            )
        else:
            took = True
    return took


def _staff_channels(db: Session) -> list[OverdueSender]:
    """The digest's channels switched on: every sender that pushes, bar a patron's own address."""
    return [
        sender
        for sender in _enabled(db)
        if pushes_outward(sender) and sender is not OverdueSender.PATRON_MAIL
    ]


async def _page(
    sender: OverdueSender,
    db: Session,
    subject: mail_text.Said,
    text: mail_text.Said,
    *,
    event: str = PAGE_EVENT_NAME,
    data: Mapping[str, Any] = MappingProxyType({}),
) -> None:
    """`subject` and `text` on one channel; a webhook gets `event` and `data` beside them."""
    if sender is OverdueSender.WEBHOOK:
        url = checked_url(settings_store.in_force(db, SettingKey.OVERDUE_WEBHOOK_URL))
        body = json.dumps({"event": event, "subject": subject, "text": text, **data}).encode("utf-8")
        await post_digest(url, body, settings_store.in_force(db, SettingKey.OVERDUE_WEBHOOK_SECRET))
    elif sender is OverdueSender.EMAIL:
        await send_mail(db, subject, text)
    elif sender is OverdueSender.TELEGRAM:
        await send_telegram(db, mail_text.lines([subject, "", text]))
    else:
        # A pushing sender added without a branch here would otherwise be
        # skipped in silence; raised, `page_admins` logs it as a failed page.
        raise ValueError(f"No page is written for the {sender.value} sender")


#: Which setting switches each sender on. One table, so "is this on" is asked
#: the same way for all of them and adding one is one line; the automatic
#: renewal digest alone has none (`_switched_on`).
_ENABLED_KEY: Final[dict[OverdueSender, SettingKey]] = {
    OverdueSender.IN_APP: SettingKey.OVERDUE_IN_APP_ENABLED,
    OverdueSender.WEBHOOK: SettingKey.OVERDUE_WEBHOOK_ENABLED,
    OverdueSender.EMAIL: SettingKey.OVERDUE_MAIL_ENABLED,
    OverdueSender.TELEGRAM: SettingKey.OVERDUE_TELEGRAM_ENABLED,
    OverdueSender.PATRON_MAIL: SettingKey.OVERDUE_PATRON_MAIL_ENABLED,
    # The ready and the lapsing notice share one switch (owner, Q250, Q251).
    OverdueSender.PICKUP_READY: SettingKey.PICKUP_PATRON_MAIL_ENABLED,
    OverdueSender.PICKUP_LAPSING: SettingKey.PICKUP_PATRON_MAIL_ENABLED,
    OverdueSender.DUE_SOON: SettingKey.DUE_SOON_PATRON_MAIL_ENABLED,
    OverdueSender.EXPIRY: SettingKey.EXPIRY_PATRON_MAIL_ENABLED,
}

#: The patron notices of tickets 845, 877 and 854: senders for their health row and their
#: tally (owner, Q253), and each its own pass on the tick. **Never a channel of
#: the digest**, and `_enabled` is where that holds: handed to `run_digest`,
#: one would be sent the household's overdue digest, and to `page_admins`, a
#: page meant for the admins.
_NoticeSender = Literal[
    OverdueSender.PICKUP_READY,
    OverdueSender.PICKUP_LAPSING,
    OverdueSender.DUE_SOON,
    OverdueSender.EXPIRY,
    OverdueSender.AUTO_RENEWAL,
]
_NOTICES: Final[frozenset[OverdueSender]] = frozenset(get_args(_NoticeSender))


#: Every settings row that configures one sender, keyed by sender.
#:
#: **Not the toggle alone, and that distinction is the whole of #82's exit.** A
#: health record describes a channel *as it was configured*, so any write that
#: changes what the next send will do to that channel makes the record describe
#: something that no longer exists. The case the ticket names is a household
#: replacing an expired bot token, and that write is not a toggle: with only the
#: switches owned, the record survived it, `_is_broken` compares `now` against a
#: `failing_since` that only grows, and the steady state of a household is
#: nothing overdue, so no later run would overwrite it either. The banner was
#: permanent and the only exit was switching the channel off and on again.
#:
#: **Every field, not just the credential.** `mail_use_tls` and `mail_use_ssl`
#: are the pair `mailer.checked_config` refuses a password over, so they produce
#: the `MISCONFIGURED` the banner reports at once; `mail_port` and `mail_server`
#: decide whether a socket opens at all; `overdue_mail_to` and `telegram_chat_id`
#: are destinations. A rule covering "credentials" would have left the commonest
#: mail fix outside it.
#:
#: `OVERDUE_REMINDER_DAYS` is deliberately absent: it says how often a loan is
#: chased, not whether a channel works, so changing it is not evidence about any
#: channel. `SENDER_HEALTH` is absent for the obvious reason.
_CONFIGURED_BY: Final[dict[OverdueSender, frozenset[SettingKey]]] = {
    OverdueSender.IN_APP: frozenset({SettingKey.OVERDUE_IN_APP_ENABLED}),
    OverdueSender.WEBHOOK: frozenset(
        {
            SettingKey.OVERDUE_WEBHOOK_ENABLED,
            SettingKey.OVERDUE_WEBHOOK_URL,
            SettingKey.OVERDUE_WEBHOOK_SECRET,
        }
    ),
    OverdueSender.EMAIL: frozenset(
        {
            SettingKey.OVERDUE_MAIL_ENABLED,
            SettingKey.OVERDUE_MAIL_TO,
            *settings_store.MAIL_KEYS,
        }
    ),
    OverdueSender.TELEGRAM: frozenset(
        {
            SettingKey.OVERDUE_TELEGRAM_ENABLED,
            SettingKey.TELEGRAM_BOT_TOKEN,
            SettingKey.TELEGRAM_CHAT_ID,
        }
    ),
    # The same mail server as the digest, so a fix to it clears both records:
    # which is why `senders_for` answers every sender a row configures.
    OverdueSender.PATRON_MAIL: frozenset({SettingKey.OVERDUE_PATRON_MAIL_ENABLED, *settings_store.MAIL_KEYS}),
    # The patron notices, over the same mail server. A lead in days is absent
    # for `OVERDUE_REMINDER_DAYS`' reason: it says when, not whether it works.
    OverdueSender.PICKUP_READY: frozenset({SettingKey.PICKUP_PATRON_MAIL_ENABLED, *settings_store.MAIL_KEYS}),
    OverdueSender.PICKUP_LAPSING: frozenset(
        {SettingKey.PICKUP_PATRON_MAIL_ENABLED, *settings_store.MAIL_KEYS}
    ),
    OverdueSender.DUE_SOON: frozenset({SettingKey.DUE_SOON_PATRON_MAIL_ENABLED, *settings_store.MAIL_KEYS}),
    OverdueSender.EXPIRY: frozenset({SettingKey.EXPIRY_PATRON_MAIL_ENABLED, *settings_store.MAIL_KEYS}),
    # No switch of its own: the terms that renew by themselves are its switch (Q393).
    OverdueSender.AUTO_RENEWAL: frozenset(settings_store.MAIL_KEYS),
}


def senders_for(key: SettingKey) -> tuple[OverdueSender, ...]:
    """Every sender this settings row configures, in sender order; empty for none.

    **Plural since the patron notice**, which shares the mail server with the
    digest: a fix to `mail_server` has to clear both channels' records, and a
    singular answer cleared whichever came first in the table.

    **The door the settings router writes through**, so that "this write
    invalidates that channel's health record" is a fact about the sender rather
    than a second table in a router. The router used to carry one keyed on the
    payload field, and it covered the four switches only, which is the defect
    above.
    """
    return tuple(sender for sender, keys in _CONFIGURED_BY.items() if key in keys)


def pushes_outward(sender: OverdueSender) -> bool:
    """Whether this sender hands the digest to something outside the app.

    **The one place the difference is decided, and it decides two things a
    reader would otherwise have to infer.** Which senders `run_digest` attempts
    at all, and which of them may advance `notified_at`.

    The stamp is the reason this is a function rather than a comment.
    `notified_at` records that a reminder went **out**, and `due_for_reminder`
    reads it, so counting the in app notice as a delivery would stamp every
    overdue loan on every run and then select nothing until the interval
    expired. Measured against the shipped default of 7 days: a broken mail
    server would be attempted **once a week instead of once an hour**, from a
    channel that is on by default. That is one sample a week for the failure
    window in `_is_broken`, which is the mechanism #82 exists to build.

    A `match` with an `assert_never` tail rather than a tuple of the three that
    push: a tuple is a list somebody adds to, and forgetting is silent. Here a
    fifth sender is a mypy error at this line, in the same shape `_deliver` and
    `_destination` already use.
    """
    match sender:
        case (
            OverdueSender.WEBHOOK
            | OverdueSender.EMAIL
            | OverdueSender.TELEGRAM
            | OverdueSender.PATRON_MAIL
            | OverdueSender.PICKUP_READY
            | OverdueSender.PICKUP_LAPSING
            | OverdueSender.DUE_SOON
            | OverdueSender.EXPIRY
            | OverdueSender.AUTO_RENEWAL
        ):
            return True
        case OverdueSender.IN_APP:
            return False
    assert_never(sender)


#: Every transport failure, from three protocols, as one clause.
#:
#: **Membership decides the classification, not whether the run survives.**
#: `_run_sender` catches every `Exception`, so a member missing from here is
#: recorded as `UNEXPECTED`: logged at error with its frames and on the banner
#: at once, for a network blip the window exists to wait out.
#:
#: `UnicodeError` because a receiver answering 302 with a malformed host in
#: `Location` raises `idna.IDNAError` from inside `client.stream`, even though
#: redirects are not followed: httpx builds the redirect request anyway to
#: populate `response.next_request`. That is a receiver nobody here controls
#: answering badly, which is an outage of that receiver rather than a defect
#: here. `fetch._walk_hops` carries the full trace.
#:
#: `TimeoutError` because both sends bound themselves with `asyncio.timeout`,
#: which raises the builtin rather than `httpx.TimeoutException`. A slow
#: receiver is the case the window is for.
#:
#: `OSError` for SMTP's sockets and TLS, `smtplib.SMTPException` for everything
#: the server said no to. `TimeoutError` is an `OSError` and is named anyway,
#: because the reason it is here is the paragraph above rather than the socket.
_TRANSPORT: Final = (
    httpx.HTTPError,
    httpx.InvalidURL,
    TimeoutError,
    UnicodeError,
    smtplib.SMTPException,
    OSError,
)


def _outcome(
    reason: OverdueNotifyReason,
    detail: str,
    *,
    loans: int = 0,
    skipped_private: int = 0,
    senders: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """One shape for every exit that sent nothing.

    Built here rather than at each return so a new exit cannot forget the
    reason and leave the client rendering "nothing was sent" over a failure,
    which is what every one of these used to do.
    """
    return {
        "sent": False,
        "loans": loans,
        "skipped_private": skipped_private,
        "reason": reason,
        "detail": detail,
        "senders": senders or [],
    }


def _sender_entry(
    sender: OverdueSender,
    *,
    loans: int,
    skipped_private: int,
    reason: OverdueNotifyReason | None = None,
    detail: str | None = None,
) -> dict[str, Any]:
    """One sender's outcome, success or failure, built in one place.

    **`sent` is derived from `reason` rather than passed**, which is what makes
    "reason is null exactly when sent is true" an invariant instead of a rule
    two call sites have to remember. It was two: a dict literal for the success
    and this for the failure, six keys each, and the success one was where the
    invariant could be broken silently.
    """
    return {
        "sender": sender,
        "sent": reason is None,
        "loans": loans,
        "skipped_private": skipped_private,
        "reason": reason,
        "detail": detail,
    }


_MailSender = Literal[
    OverdueSender.EMAIL,
    OverdueSender.PATRON_MAIL,
    OverdueSender.PICKUP_READY,
    OverdueSender.PICKUP_LAPSING,
    OverdueSender.DUE_SOON,
    OverdueSender.EXPIRY,
    OverdueSender.AUTO_RENEWAL,
]


def _sends_mail(sender: OverdueSender) -> TypeIs[_MailSender]:
    """Whether a sender goes out through the mail server.

    `TypeIs` rather than `bool` because it holds in both directions, and the
    negative branch narrowing is what keeps `assert_never` in `_destination`
    checking that its chain is exhaustive. Typed as `bool`, mypy fails that line.
    """
    return sender in get_args(_MailSender)


def _is_notice(sender: OverdueSender) -> TypeIs[_NoticeSender]:
    """Whether a sender is a patron notice of `_NOTICES`, handed over by `_send_written`.

    `TypeIs` for the reason `_sends_mail` gives: the negative branch narrowing
    keeps `assert_never` in `_deliver` checking that its chain is exhaustive.
    """
    return sender in _NOTICES


def _destination(sender: OverdueSender, db: Session) -> str:
    """A host, for a log line. **Never a URL and never a credential.**

    The webhook's URL may carry a token in its path or query string, and
    Telegram's carries the bot token as a path segment, so the log gets the host
    both times. Telegram's is a constant, and the mail server's is a hostname an
    operator typed; neither is a secret and both are the thing somebody reading
    a failure actually wants.

    `logs.host` swallows a URL it cannot parse, and an unset mail server reads
    "unknown" rather than empty. The one thing it does that can raise is
    reading the settings row, which is why `_run_sender` calls it **before** the
    send rather than inside a handler: raised there, it would carry the send's
    exception as `__context__`, and the ticker's `logger.exception` renders
    that chain, where `httpx.HTTPStatusError` names the webhook's URL or
    Telegram's bot token.
    """
    if sender is OverdueSender.WEBHOOK:
        return logs.host(settings_store.in_force(db, SettingKey.OVERDUE_WEBHOOK_URL))
    if sender is OverdueSender.TELEGRAM:
        return logs.host(TELEGRAM_API)
    if _sends_mail(sender):
        # The server, never the patron's address: a log line is not a register
        # of who borrowed what.
        return settings_store.in_force(db, SettingKey.MAIL_SERVER).strip() or "unknown"
    if sender is OverdueSender.IN_APP:
        # Reached by nothing today: `_run_sender` is the only caller and
        # `run_digest` hands it pushing senders only. Answered rather than
        # raised because a destination is a log line, and a log line is not
        # worth a second failure on the failure path.
        return "the app"
    # A fifth sender added to `_ENABLED_KEY` and not here used to fall through
    # to the mail branch and log the mail server's hostname for it. mypy fails
    # this line when the chain stops being exhaustive; nothing else does.
    assert_never(sender)


async def _deliver(
    sender: OverdueSender,
    db: Session,
    digest: dict[str, Any],
    to: str | None,
    *,
    voice: mail_text.Voice,
) -> None:
    """Hand one sender the digest. Raises a refusal or a transport error.

    `to` is the patron's address for the patron notice and None for the rest.
    """
    if sender is OverdueSender.WEBHOOK:
        url = checked_url(settings_store.in_force(db, SettingKey.OVERDUE_WEBHOOK_URL))
        body = json.dumps(digest).encode("utf-8")
        secret = settings_store.in_force(db, SettingKey.OVERDUE_WEBHOOK_SECRET)
        await post_digest(url, body, secret)
    elif sender is OverdueSender.EMAIL:
        await send_mail(db, *digest_mail_text(voice, digest))
    elif sender is OverdueSender.TELEGRAM:
        await send_telegram(db, render_text(digest, voice=voice, limit=TELEGRAM_MAX_UNITS))
    elif sender is OverdueSender.PATRON_MAIL:
        await _send_to_patron(db, digest, to, voice)
    elif _is_notice(sender):
        await _send_written(db, digest, to)
    elif sender is OverdueSender.IN_APP:
        # There is nothing to hand off. The notice is the app: a member reads
        # it from `GET /api/loans/overdue/mine`, scoped to them, which is what
        # `pushes_outward` says and what keeps this branch unreachable.
        #
        # A raise rather than a quiet return, because reaching it would mean
        # `run_digest` had started treating a pull channel as a delivery, and a
        # quiet return reports one, which stamps `notified_at` on loans nothing
        # chased. Raised, `_run_sender` records it as `UNEXPECTED`: an error
        # line and no stamp, and the banner only if `pushes_outward` is what
        # changed, since the health record skips what it denies. Pinned by
        # `test_the_in_app_channel_is_never_handed_to_a_sender`.
        raise AssertionError("The in app channel does not push. See notifications.pushes_outward.")
    else:
        # The `else` used to *be* the Telegram branch, so a fourth sender added
        # to `_ENABLED_KEY` and not here posted the digest to the household's
        # chat. mypy fails this call when the chain stops being exhaustive.
        assert_never(sender)


async def _send_to_patron(
    db: Session, digest: dict[str, Any], to: str | None, voice: mail_text.Voice
) -> None:
    """The patron notice's send, refusing to fall back to the household mailbox.

    **A raise rather than `send_mail(db, ..., to=None)`**, which would mail one
    patron's loans, private Books included, to `overdue_mail_to`. Reaching it
    means `_mail_patrons` stopped passing the address it checked.
    """
    if to is None:
        raise AssertionError("The patron notice has no address. See notifications._mail_patrons.")
    await send_mail(db, *patron_mail_text(voice, digest), to=to)


async def _send_written(db: Session, digest: dict[str, Any], to: str | None) -> None:
    """A patron notice of ticket 845 or 877, written before `_post_letters` hands it over.

    Its "digest" is `{"subject": ..., "text": ...}`: the rows are pickups,
    loans to come or patrons, which `build_digest` does not describe. Refuses without an
    address for `_send_to_patron`'s reason.
    """
    if to is None:
        raise AssertionError("The patron notice has no address. See notifications._post_letters.")
    await send_mail(db, digest["subject"], digest["text"], to=to)


def digest_mail_text(voice: mail_text.Voice, digest: dict[str, Any]) -> tuple[mail_text.Said, mail_text.Said]:
    """The staff digest mail's subject and body, by `_subject` and `render_text` as the send writes them."""
    return _subject(voice, digest["count"]), render_text(digest, voice=voice)


def desk_line_text(voice: mail_text.Voice, counts: dict[str, int]) -> tuple[mail_text.Said, mail_text.Said]:
    """The desk line sent alone (`run_desk_line`): its subject and the line, from `_inbox`'s counts."""
    subject = mail_text.say(voice, "desk.subject", to_fetch=counts["to_fetch"], to_fill=counts["to_fill"])
    return subject, _desk_line(voice, counts)


def patron_mail_text(voice: mail_text.Voice, digest: dict[str, Any]) -> tuple[mail_text.Said, mail_text.Said]:
    """A patron overdue notice's subject and body, from `_patron_digest`'s shape, as the send writes them."""
    return _subject(voice, len(digest["loans"])), _patron_text(digest, voice)


def _patron_text(digest: dict[str, Any], voice: mail_text.Voice) -> mail_text.Said:
    """The patron notice as plain text: addressed to the patron, saying what to do.

    **Not `render_text`**, which is written for the household: one line per
    loan naming the borrower, "no name sent" for every patron. The patron is
    the borrower of every loan here, so the mail greets them by name instead,
    gives each loan its due date, and asks for the books back. The loans are
    still `build_digest`'s, so what is overdue is decided in one place.

    In `voice`, the library's default language: a patron has no language
    setting of their own. The library is named only in the closing paragraph
    the library writes itself; otherwise the sender address the mail server is
    configured with is what tells a patron who wrote.
    """
    lines = [
        mail_text.say(
            voice,
            "patron.entry",
            title=entry["title"] or mail_text.say(voice, "overdue.untitled"),
            due=mail_text.long_date(voice, datetime.fromisoformat(entry["due_at"]).date()),
            days=_days(voice, entry["days_overdue"]),
        )
        for entry in digest["loans"]
    ]
    name = digest["patron"]
    greeting = (
        mail_text.say(voice, "patron.greeting", name=name)
        if name
        else mail_text.say(voice, "patron.greetingUnnamed")
    )
    # A patron often holds one loan, often one day late, and reads the mail.
    return mail_text.lines(
        [
            greeting,
            "",
            mail_text.counted(voice, "patron.intro", len(lines)),
            "",
            *lines,
            "",
            *_fee_lines(digest, voice),
            mail_text.counted(voice, "patron.ask", len(lines)),
            *mail_text.closing(voice, "patron"),
        ]
    )


def _fee_lines(digest: dict[str, Any], voice: mail_text.Voice) -> list[mail_text.Line]:
    """The fee so far and a blank line before the ask, or nothing when the digest carries none."""
    fee = digest.get("fee")
    if fee is None:
        return []
    so_far = mail_text.amount(voice, fee["minor"], fee["currency"])
    return [mail_text.say(voice, "patron.fee", amount=so_far), ""]


def _days(voice: mail_text.Voice, count: int) -> mail_text.Said:
    """`count` days, in the singular for one."""
    return mail_text.counted(voice, "overdue.days", count)


async def _run_sender(
    sender: OverdueSender,
    db: Session,
    digest: dict[str, Any],
    *,
    loans: int,
    skipped_private: int,
    voice: mail_text.Voice,
    to: str | None = None,
) -> tuple[dict[str, Any], Exception | None]:
    """One sender's attempt, as the entry that will be reported for it, and what it raised.

    **The exception is returned beside the entry** because one caller decides on
    its class: `_mail_patrons` goes on past a failure about one patron's
    address and stops on anything else, and the entry's `UNREACHABLE` is the
    same for both. It is never reported or stored, only read.

    **`skipped_private` is carried per sender, not once for the run.** The three
    channels withhold the same rows and report the same number; the patron
    notice goes to a person, withholds none and reports 0. A single figure at
    the top would be a lie on one of them.

    **Every `Exception` is caught.** One sender that fails must not stop the
    ones after it, must not 500 the endpoint, and must not skip the stamp for
    the ones before it, which would resend their digest every hour. A
    cancellation is not an `Exception`, nor is a `BaseExceptionGroup` holding
    one, so stopping the ticker still stops the run.

    **What this does not isolate** is everything outside a sender: the
    selection, the digest, the stamp and the commit, and the settings read
    below. A failure there belongs to no channel, so it records none and stays
    loud: through the ticker's own log line, or as a failed "Send now".
    """
    # Before the send, never inside a handler: see `_destination`.
    destination = _destination(sender, db)
    try:
        await _deliver(sender, db, digest, to, voice=voice)
    except _REFUSALS as refusal:
        # `NO_URL` for the webhook keeps the reason the client already renders
        # for an empty destination. The other two have no URL to be missing.
        reason = (
            OverdueNotifyReason.NO_URL
            if isinstance(refusal, WebhookRefused)
            else OverdueNotifyReason.MISCONFIGURED
        )
        logger.warning(
            "The %s reminder to %s was refused: %s",
            sender.value,
            destination,
            refusal,
            extra=logs.event(
                "reminder.refused", sender=sender.value, host=destination, reason=reason.value, loans=loans
            ),
        )
        return _sender_entry(
            sender,
            loans=loans,
            skipped_private=skipped_private,
            reason=reason,
            detail=str(refusal),
        ), refusal
    except _TRANSPORT as error:
        # The type, never the error's own message. `httpx.HTTPStatusError`
        # renders the request URL, and for Telegram the URL is the bot token.
        logger.warning(
            "The %s reminder to %s about %d loans failed: %s",
            sender.value,
            destination,
            loans,
            type(error).__name__,
            extra=logs.event(
                "reminder.failed",
                sender=sender.value,
                host=destination,
                loans=loans,
                error_type=type(error).__name__,
            ),
        )
        return _sender_entry(
            sender,
            loans=loans,
            skipped_private=skipped_private,
            reason=OverdueNotifyReason.UNREACHABLE,
            detail="The destination could not be reached.",
        ), error
    except Exception as error:  # noqa: BLE001  one channel's defect is not the run's
        # Neither a refusal nor a transport failure: a case the code does not
        # anticipate, so a defect to report rather than an outage to wait out.
        # **The type and the frames, never the message**, and so never
        # `logger.exception` or `exc_info`, which render it and every chained
        # one: an exception nobody anticipated is one nobody checked, and
        # `httpx.HTTPStatusError` alone renders the webhook's URL with its
        # password and Telegram's bot token. Frames are file, line, function
        # and source line, which is code and never a value. `detail` is a
        # constant for the same reason: it reaches the API and every backup.
        logger.error(
            "The %s reminder to %s about %d loans failed unexpectedly: %s\n%s",
            sender.value,
            destination,
            loans,
            _shape(error),
            "".join(traceback.format_tb(error.__traceback__)).rstrip(),
            extra=logs.event(
                "reminder.failed_unexpectedly",
                sender=sender.value,
                host=destination,
                loans=loans,
                error_type=_shape(error),
            ),
        )
        return _sender_entry(
            sender,
            loans=loans,
            skipped_private=skipped_private,
            reason=OverdueNotifyReason.UNEXPECTED,
            detail="The send failed in a way the app did not expect. The server log names the cause.",
        ), error

    logger.info(
        "The %s reminder to %s covered %d loans",
        sender.value,
        destination,
        loans,
        extra=logs.event("reminder.sent", sender=sender.value, host=destination, loans=loans),
    )
    return _sender_entry(sender, loans=loans, skipped_private=skipped_private), None


#: Each notice a run attempted, by its sender, and whether it went: one per
#: digest channel and one per patron's mail. Counted by `_count_notices`.
_Tried = list[tuple[OverdueSender, bool]]


async def _tried_send(
    sender: OverdueSender,
    db: Session,
    digest: dict[str, Any],
    tried: _Tried,
    *,
    loans: int,
    skipped_private: int,
    voice: mail_text.Voice,
    to: str | None = None,
) -> tuple[dict[str, Any], Exception | None]:
    """`_run_sender`, noting the attempt in `tried` for `_count_notices`. Writes nothing."""
    entry, error = await _run_sender(
        sender, db, digest, loans=loans, skipped_private=skipped_private, voice=voice, to=to
    )
    tried.append((sender, bool(entry["sent"])))
    return entry, error


def _count_notices(db: Session, now: datetime, tried: _Tried) -> None:
    """Count each notice attempted, sent or failed under its sender, once the last send is over.

    **Never between sends.** A count writes, and on SQLite a write holds the
    one write lock until the run commits: counted after the first send, every
    desk lend, return or payment during the later sends would wait
    `busy_timeout` and fail "database is locked", and on Postgres the rows
    would stay locked across each mail. Committed with the run's stamps or
    its record (`record_run`).
    """
    for sender, sent in tried:
        measure = tallies.Measure.NOTICE_SENT if sent else tallies.Measure.NOTICE_FAILED
        tallies.count(db, measure, now, tallies.Dims(detail=sender.value))


def _shape(error: BaseException) -> str:
    """The exception's type, and an exception group's member types, as text.

    **Names only, never a message.** The members matter because the frames of a
    group are where it was raised, which for the port case was anyio's task
    group: `ExceptionGroup` alone says nothing, and
    `ExceptionGroup(OverflowError)` says what to look at.
    """
    if isinstance(error, BaseExceptionGroup):
        members = ", ".join(_shape(member) for member in error.exceptions)
        return f"{type(error).__name__}({members})"
    return type(error).__name__


#: How long a channel must have been failing before the app interrupts anybody.
#:
#: **Deliberately not `overdue_reminder_days`**, and the two must not be read as
#: one number. That interval says how often a loan is chased. This says how long
#: a channel may be broken before somebody is told on a screen they did not go
#: looking at. They answer different questions and a household is free to set
#: the first to 24 hours without meaning anything by it.
BROKEN_AFTER_HOURS: Final = 24

#: How many consecutive failures the window above must contain.
#:
#: **The window alone is not enough, and the case that breaks it is the common
#: one.** A working webhook beside a broken mail server stamps `notified_at`, so
#: mail is attempted once per reminder interval rather than once an hour. A
#: single failed attempt would then sit there while the clock ran, and cross 24
#: hours having failed exactly once, which is the network event this bar exists
#: to ignore. Two failures and a day together mean every attempt failed.
MIN_FAILURES_TO_INTERRUPT: Final = 2

#: The reasons the app decided by itself, before opening a socket.
#:
#: This is the whole of the network versus configuration distinction, and it is
#: a property of the code rather than a guess about the world: every one of
#: these comes out of `_REFUSALS`, and every one of those is raised before
#: anything is dialled. `checked_url` is string handling, `send_telegram`
#: matches both of its regexes before `_post`, and `mailer.checked_config`
#: raises long before `smtplib.SMTP(...)` is constructed.
#:
#: So a refusal is not an outage: nothing was tried, and nothing will succeed
#: until somebody changes a setting. Waiting a day to say so would tell the
#: household nothing it could not have been told at once. `UNREACHABLE` is the
#: opposite case and is the one the window is for.
_CONFIGURATION_REASONS: Final = frozenset(
    {OverdueNotifyReason.NO_URL, OverdueNotifyReason.MISCONFIGURED, OverdueNotifyReason.NO_ADDRESS}
)


def _in_app_entry(db: Session, now: datetime) -> dict[str, Any]:
    """The in app channel's line in a run's report.

    `sent` is true and it is not a claim that anything was delivered: the
    entry's meaning is "this channel is carrying the notice", which for a
    channel read out of the app is true whenever it is switched on. The one way
    it stops being true is the app not running, and then nothing is reporting
    anything.

    `skipped_private` is **0**, and that is a number rather than an omission.
    The other three withhold every private book because their audience is a
    mailbox or a chat with no member behind it. This audience is the viewer, so
    nothing is withheld from it: each private book is shown to the member who
    added it and to nobody else, which is `visible_to`'s rule unchanged.

    `loans` is the household's whole overdue count, not one member's. There is
    no single per member number to report here, because there is a different
    one per member. Reported to an admin, beside `count_private_overdue`, which
    is a stronger figure than this one.
    """
    return _sender_entry(
        OverdueSender.IN_APP,
        loans=count_overdue(db, now),
        skipped_private=0,
    )


# ── The standing record of what each channel last did ─────────────────────────
#
# #82. `ticker()` used to call `run_digest` and throw the result away, so a
# household running mail and Telegram whose bot token expired got mail
# delivered, the loan stamped, and Telegram failing hourly and indefinitely with
# nothing anywhere but a warning in the container log. For a household running
# the published image, "read the container log" is not a worse form of alerting;
# it is the absence of one.
#
# One settings row holds it, keyed by sender. Not a table: a table needs a
# migration, a retention rule and a `backup._TABLES` entry, and what is wanted
# is one record per sender rather than a history. `settings` is already in
# `backup._TABLES`, so this survives a restore with everything else. A record
# restored from an old archive describes runs that happened before it, and the
# next tick overwrites it.


def _parsed(value: Any) -> datetime | None:
    """A stored timestamp as a **naive UTC** datetime, or None.

    Every read of this record goes through here rather than
    `datetime.fromisoformat` directly, because the row is settings data: a
    restore, a hand edit or an older release can put anything in it, and this
    is read on the hourly ticker where a raise stops the task for the life of
    the container.

    **The offset is stripped, and that is not tidying.** Everything in this app
    stores naive UTC (`datetime.now(UTC).replace(tzinfo=None)`), and `_is_broken`
    subtracts `failing_since` from a `now` of that shape. A row carrying
    `2020-01-01T00:00:00+00:00`, which `fromisoformat` parses perfectly happily,
    made that subtraction raise `TypeError: can't subtract offset-naive and
    offset-aware datetimes`, and the only thing between that row and a 500 on
    `GET /api/settings/sender-health` was that nothing here writes one. `settings`
    is in `backup._TABLES`, so the row crosses a restore, and the whole point of
    this function is the row nobody validated.

    Converted rather than merely stripped: dropping the offset off a `+02:00`
    timestamp would move it two hours, which is the kind of wrong that reads as
    right.
    """
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed
    return parsed.astimezone(UTC).replace(tzinfo=None)


def _reason(value: Any) -> OverdueNotifyReason | None:
    """A stored reason, or None if it is not one this release knows."""
    try:
        return OverdueNotifyReason(value)
    except ValueError:
        return None


def _is_broken(entry: dict[str, Any], now: datetime) -> bool:
    """Whether this channel's failure is worth interrupting somebody about.

    The bar the ticket set, in one expression: **one failed send is a network,
    every send failing for a day is a configuration**, and a design that cannot
    tell them apart is one a household switches off.

    Three ways past it and they are different kinds of evidence.

    A **refusal** is immediate, because the app refused it: see
    `_CONFIGURATION_REASONS`. Nothing was dialled, so there is no outage to wait
    out and no attempt that could succeed without somebody changing a setting.

    An **unexpected failure** is immediate too, for a different reason: it is a
    case the code does not anticipate, and nothing says it is transient. Under
    the window it would wait a whole reminder interval beside a channel that
    works, because the working channel stamps the loans and the broken one is
    then attempted once an interval: its second failure, the one the window
    needs, comes at the latest a week after its first at the default, sooner
    if another loan falls due.

    A **transport failure** has to persist: at least `BROKEN_AFTER_HOURS` since
    the first failure of the current run of them, and at least
    `MIN_FAILURES_TO_INTERRUPT` failures inside it. Both, for the reason
    `MIN_FAILURES_TO_INTERRUPT` states.
    """
    if entry.get("sent") is not False:
        return False
    reason = _reason(entry.get("reason"))
    if reason in _CONFIGURATION_REASONS:
        return True
    # Its own line rather than a member of that set, whose name and comment
    # say "decided before a socket was opened", which is not known here.
    if reason is OverdueNotifyReason.UNEXPECTED:
        return True
    since = _parsed(entry.get("failing_since"))
    failures = entry.get("failures")
    if since is None or not isinstance(failures, int):
        return False
    return failures >= MIN_FAILURES_TO_INTERRUPT and now - since >= timedelta(hours=BROKEN_AFTER_HOURS)


def record_run(db: Session, result: dict[str, Any], now: datetime) -> None:
    """Keep what each sender in this run did, so the next reader can see it.

    **Only the senders this run actually attempted.** A run that found nothing
    overdue reports no sender, and overwriting a standing failure with silence
    is how the record would come to say a broken channel is fine.

    `failing_since` is the start of the current unbroken run of failures and
    `failures` counts it, so a channel that failed once at 3am and has worked
    since reads differently from one that has failed every hour for a week.
    Both are needed: see `MIN_FAILURES_TO_INTERRUPT`.
    """
    record = settings_store.get_json(db, SettingKey.SENDER_HEALTH)
    for entry in result.get("senders", []):
        sender_key = OverdueSender(entry["sender"])
        # Only the channels that can fail. The in app notice hands the digest to
        # nobody, so "it worked" is not a measurement of anything: recording it
        # would put a row in the record whose only possible value is a success
        # nothing checked. `health()` filters on the same seam, and the settings
        # screen draws no line for it, for the same one reason stated once.
        if not pushes_outward(sender_key):
            continue
        record[sender_key.value] = _recorded(entry, record.get(sender_key.value), now)
    settings_store.set_json(db, SettingKey.SENDER_HEALTH, record)


def _recorded(entry: dict[str, Any], previous: Any, now: datetime) -> dict[str, Any]:
    """One sender's record after this run, from its outcome and its record before.

    `previous` is whatever the row held, unvalidated, for the reason `_parsed`
    gives; anything that is not a record counts as no history.
    """
    if entry["sent"]:
        return {
            "sent": True,
            "reason": None,
            "detail": None,
            "at": now.isoformat(),
            "failing_since": None,
            "failures": 0,
        }
    failing_since, failures = _failing_run(previous, now)
    return {
        "sent": False,
        "reason": entry["reason"].value if entry["reason"] else None,
        "detail": entry["detail"],
        "at": now.isoformat(),
        "failing_since": failing_since.isoformat(),
        "failures": failures,
    }


def _failing_run(previous: Any, now: datetime) -> tuple[datetime, int]:
    """When the run of failures this one extends began, and its length counting this one.

    A record that was not failing, or is not a record, starts a run now.
    """
    was_failing = isinstance(previous, dict) and previous.get("sent") is False
    earlier = _parsed(previous.get("failing_since")) if was_failing else None
    count = previous.get("failures") if was_failing else 0
    return earlier or now, (count if isinstance(count, int) else 0) + 1


def forget_health(db: Session, sender: OverdueSender) -> None:
    """Drop a channel's record, because it describes a channel that changed.

    Called when a sender's own switch is written. A record from before somebody
    turned a channel off, or on again, is about a different configuration, and
    the case that matters is the second one: a household that fixes a bot token
    and switches Telegram back on should not meet a banner about the token they
    just replaced.
    """
    record = settings_store.get_json(db, SettingKey.SENDER_HEALTH)
    if record.pop(sender.value, None) is not None:
        settings_store.set_json(db, SettingKey.SENDER_HEALTH, record)


def health(db: Session, now: datetime) -> list[dict[str, Any]]:
    """What every switched-on channel that **pushes** last did, in sender order.

    **Switched on only.** A record for a channel nobody is using is a line
    about something that is not happening, and the banner would go on
    interrupting an admin about a webhook they turned off a month ago.
    `forget_health` covers the toggle; this covers a channel switched off by a
    restore or by an environment variable.

    **Pushing only, and the in app notice is therefore absent.** It hands the
    digest to nobody, so its outcome is never a failure and a row for it could
    only ever report a success: an assertion that a delivery worked, about a
    delivery nothing performed. That is worse than saying nothing, because a
    reader cannot tell it from a channel that was checked. The settings screen
    drew no line for it for this reason and the endpoint should not have gone on
    serving one, which is one fact with two spellings until it is one.

    A channel that has never run reports `last_run_at` of None rather than a
    success, because "not yet" and "fine" are the two answers a household most
    needs to tell apart on the day they configure one.
    """
    record = settings_store.get_json(db, SettingKey.SENDER_HEALTH)
    entries = []
    for sender in OverdueSender:
        if not pushes_outward(sender):
            continue
        if not _switched_on(db, sender):
            continue
        entries.append(_health_of(sender, record.get(sender.value), now))
    return entries


def _switched_on(db: Session, sender: OverdueSender) -> bool:
    """Whether `sender` is on: its switch in `_ENABLED_KEY`, or for the
    automatic renewal digest, which has none, whether any terms renew by
    themselves (Q393), since a renewal is what it reports."""
    if sender is OverdueSender.AUTO_RENEWAL:
        return circulation.auto_renews_anywhere(db)
    return settings_store.get_bool(db, _ENABLED_KEY[sender])


def _health_of(sender: OverdueSender, stored: Any, now: datetime) -> dict[str, Any]:
    """One line of `health`, from the sender's record as the row held it, unvalidated.

    Anything that is not a record reads as a channel that has never run.
    """
    stored = stored if isinstance(stored, dict) else {}
    failures = stored.get("failures")
    return {
        "sender": sender,
        "last_run_at": _parsed(stored.get("at")),
        "sent": stored.get("sent") if isinstance(stored.get("sent"), bool) else None,
        "reason": _reason(stored.get("reason")),
        "detail": stored.get("detail") if isinstance(stored.get("detail"), str) else None,
        "failing_since": _parsed(stored.get("failing_since")),
        "failures": failures if isinstance(failures, int) and failures >= 0 else 0,
        "broken": _is_broken(stored, now),
    }


async def run_digest(db: Session) -> dict[str, Any]:
    """One pass: select, send on every channel that pushes, stamp, record.

    `notified_at` is stamped **after** at least one delivery that succeeded,
    never before. With nothing delivered it is left alone so the next run
    retries the same loans, which is why the state is a timestamp on the loan
    rather than a flag set when the first request goes out.

    **Only a sender that pushes may stamp it.** The in app channel is switched
    on in the same list and reported in the same shape, and it delivers nothing
    anywhere: counting it would advance `notified_at` on every run and quiet the
    three that do push for the length of the interval. `pushes_outward` carries
    the measurement.

    **One selection for the three channels, not one each.** They carry the
    same content by construction, and re-running `due_for_reminder` between
    senders would let a loan returned mid run reach one channel and not another.
    The patron notice has its own, `due_for_patrons`, taken in the same pass
    before anything is sent: see `_Due`.

    **The result is recorded before it is returned**, which is #82. It used to
    be returned to `ticker()` and thrown away, so a channel that failed every
    hour existed only as a warning in the container log. Recorded here rather
    than in the ticker because `POST /api/loans/overdue/notify` runs the same
    pass and had the same defect: with the write in one caller, a household
    pressing "Send now" would leave the health panel describing an older run.
    """
    now = datetime.now(UTC).replace(tzinfo=None)
    result = await _run_digest(db, now)
    record_run(db, result, now)
    return result


async def _run_digest(db: Session, now: datetime) -> dict[str, Any]:
    """The pass itself. `run_digest` is what records it; see there for why.

    Kept to the decisions; each reading is a helper beside it: `_enabled`, the
    in app only answer `_in_app_only`, and the two selections `_due`.
    """
    enabled = _enabled(db)
    if not enabled:
        return _outcome(OverdueNotifyReason.DISABLED, "Overdue reminders are switched off.")

    # In sender order, so a report reads the same way every run. The in app
    # entry is built rather than attempted: it hands the digest to nothing.
    in_app = [_in_app_entry(db, now)] if OverdueSender.IN_APP in enabled else []
    pushing = [sender for sender in enabled if pushes_outward(sender)]
    if not pushing:
        return _in_app_only(db, now, in_app)

    channels: list[OverdueSender] = [sender for sender in pushing if sender is not OverdueSender.PATRON_MAIL]
    due = _due(db, now, channels, patrons=OverdueSender.PATRON_MAIL in pushing)
    if not due.loans and not due.held:
        return _outcome(
            OverdueNotifyReason.NOTHING_DUE,
            "Nothing is overdue.",
            skipped_private=due.skipped,
            senders=in_app,
        )
    return await _push(db, now, due, channels, in_app)


def _enabled(db: Session) -> list[OverdueSender]:
    """The digest's senders switched on, in sender order: never a patron notice of `_NOTICES`."""
    return [
        sender
        for sender in OverdueSender
        if sender not in _NOTICES and settings_store.get_bool(db, _ENABLED_KEY[sender])
    ]


def _in_app_only(db: Session, now: datetime, in_app: list[dict[str, Any]]) -> dict[str, Any]:
    """In app is on and nothing else is.

    Nothing was sent and nothing was meant to be, which is a different answer
    from "reminders are off" and reads differently on the screen.
    """
    return _outcome(
        OverdueNotifyReason.IN_APP_ONLY,
        "Nothing was sent: the in app notice is the only channel switched on.",
        loans=len(due_for_reminder(db, now, reminder_days(db))),
        skipped_private=count_private_overdue(db, now),
        senders=in_app,
    )


def _due(db: Session, now: datetime, channels: list[OverdueSender], *, patrons: bool) -> _Due:
    """Both selections, taken in the same pass before anything is sent.

    **The channels' loans and their withheld count only when a channel is on.**
    With the patron notice alone, a loan to a member is nobody's to send, and a
    private Book was mailed to its borrower rather than left out, so reporting
    it as `skipped_private` would say the run withheld what it did not.
    """
    days = reminder_days(db)
    return _Due(
        loans=due_for_reminder(db, now, days) if channels else [],
        held=due_for_patrons(db, now, days) if patrons else [],
        skipped=count_private_overdue(db, now) if channels else 0,
    )


@dataclass(frozen=True, slots=True)
class _Due:
    """What one pass found to send: the channels' digest and the patrons' own loans.

    **Two selections, never merged**, and that is the privacy rule rather than
    a convenience. `loans` is `due_for_reminder`, which no private Book reaches;
    `held` is `due_for_patrons`, which private Books do reach and which goes to
    each patron alone. A single list would put the second into the first.
    `skipped` is `count_private_overdue`, the channels' withheld count.
    """

    loans: list[Loan]
    held: list[Loan]
    skipped: int


def _subject(voice: mail_text.Voice, count: int) -> mail_text.Said:
    """A count and no title: a subject is stored in clear by every hop."""
    return mail_text.counted(voice, "overdue.subject", count)


async def _push(
    db: Session,
    now: datetime,
    due: _Due,
    channels: list[OverdueSender],
    in_app: list[dict[str, Any]],
) -> dict[str, Any]:
    """Send the digest on every channel and each patron their own loans; stamp what went out.

    **Each audience stamps its own column** (owner, 2026-11-22): the
    digest's loans on `notified_at` when any channel delivered, a patron's
    loans on `patron_notified_at` when that patron's mail did. A loan in both
    selections is chased once per interval by each, and a failure on one
    audience leaves the other's stamp, and so its cadence, alone.
    """
    pushed: list[dict[str, Any]] = []
    digested: list[Loan] = []
    # The desk counts a delivered digest carried, so the line alone does not repeat them.
    told: dict[str, Any] = {}
    mailed: list[Loan] = []
    tried: _Tried = []
    # One read of the language for the whole run: a subject and its body are one voice.
    voice = mail_text.voice(db)
    if due.loans:
        inbox = _inbox(db, now)
        entries = await _send_digest(db, now, due, channels, tried, voice, inbox)
        pushed += entries
        digested = due.loans if any(entry["sent"] for entry in entries) else []
        told = inbox if digested else {}
    if due.held:
        entry, mailed = await _mail_patrons(db, now, due.held, tried, voice)
        pushed.append(entry)
    _count_notices(db, now, tried)
    _remember_line(db, told)
    outcomes = in_app + pushed
    covered = len({loan.id for loan in due.loans + due.held})

    # Asked of `pushed`, never of `outcomes`. The in app entry always reports
    # `sent`, so reading the whole list here would make every run look like a
    # delivery and stamp loans nothing chased.
    first = _failed_unchased(pushed, digested, mailed)
    if first is not None:
        return _outcome(
            first["reason"],
            first["detail"],
            loans=covered,
            skipped_private=due.skipped,
            senders=outcomes,
        )

    _stamp(db, now, digested, mailed)

    # The one exit with no reason: `reason` is null exactly when `sent` is true.
    return {
        "sent": True,
        "loans": covered,
        "skipped_private": due.skipped,
        "reason": None,
        "detail": None,
        "senders": outcomes,
    }


def _failed_unchased(
    pushed: list[dict[str, Any]], digested: list[Loan], mailed: list[Loan]
) -> dict[str, Any] | None:
    """The run's failure where nothing was chased: the first failed entry in sender order; None otherwise.

    In sender order, so a single sender library reads exactly as it did before
    there were three. **Nothing chased and nothing failed is a run too**: a
    patron whose loan waits on a printed notice not yet marked printed is
    covered and left unstamped (`_on_paper`), so the run is sent with nothing
    to stamp, where reading a failure into it would find none.
    """
    if digested or mailed:
        return None
    return next((entry for entry in pushed if not entry["sent"]), None)


def _stamp(db: Session, now: datetime, digested: list[Loan], mailed: list[Loan]) -> None:
    """Stamp each audience's own column on the loans it delivered, and commit.

    Two columns, never one: `due_for_reminder` reads `notified_at` and
    `due_for_patrons` reads `patron_notified_at`. Writing a patron's delivery
    into `notified_at` would drop that loan out of the household digest for the
    interval although the household was never told.
    """
    for loan in digested:
        loan.notified_at = now
    for loan in mailed:
        loan.patron_notified_at = now
    db.commit()


async def _send_digest(
    db: Session,
    now: datetime,
    due: _Due,
    channels: list[OverdueSender],
    tried: _Tried,
    voice: mail_text.Voice,
    inbox: dict[str, Any],
) -> list[dict[str, Any]]:
    """One digest of the channels' loans, and `inbox` (`_inbox`), on every channel, one entry each."""
    digest = build_digest(due.loans, now) | inbox
    return [
        (
            await _tried_send(
                sender,
                db,
                digest,
                tried,
                loans=len(due.loans),
                skipped_private=due.skipped,
                voice=voice,
            )
        )[0]
        for sender in channels
    ]


def _inbox(db: Session, now: datetime) -> dict[str, Any]:
    """The digest's `inbox`: how many pickups are to fetch and how many holds are to fill.

    **Only where an admin asked for it, in library mode, and either count is
    above zero** (owner, Q247); otherwise nothing, so the digest reads as it
    did. It rides a digest that goes out anyway; `run_desk_line` sends it
    alone when the counts change (owner, Q287).
    Numbers only, never a title or a name, since every channel it reaches is a
    third party. Counted over the public shelf, the digest's own audience
    (`lending.Loans.for_a_channel`), in a fixed number of statements however
    long either list is.
    """
    if not settings_store.digest_inbox_line(db):
        return {}
    to_fetch = lending.inbox_counts(Shelf.seen_by_the_public(db), now)[InboxTab.TO_FETCH]
    to_fill = lending.count_fillable(db, now, library_today=circulation.library_today(db, now))
    if not (to_fetch or to_fill):
        return {}
    return {"inbox": {"to_fetch": to_fetch, "to_fill": to_fill}}


#: The webhook event the desk line sent alone carries, beside the digest's and a page's.
DESK_EVENT_NAME: Final = "desk_counts"


async def run_desk_line(db: Session) -> None:
    """Send the desk's counts alone on the digest's channels when they changed (owner, Q287).

    **Only when they differ from the last counts a channel was told**, by a digest
    (`_push`) or by this, so a pickup waiting three days is not named every hour.
    Counts that fall to zero forget the record, so the next pickup is news even
    where the counts come back to the last ones sent. **Recorded only once a
    channel took it**: a failed send is retried on the next tick. Run after the
    digest on the same tick, so a digest that carried the counts has already
    recorded them and the line is not sent twice.

    No health record and no tally, as a page to the admins keeps none: a
    failure is logged by type alone, for `_run_sender`'s reason.
    """
    counts = _inbox(db, datetime.now(UTC).replace(tzinfo=None)).get("inbox")
    if counts is None:
        _forget_line(db)
        return
    if counts == settings_store.get_json(db, SettingKey.DESK_LINE_SENT):
        return
    subject, text = desk_line_text(mail_text.voice(db), counts)
    sent = [await _sent_line(sender, db, subject, text, counts) for sender in _staff_channels(db)]
    _remember_line(db, {"inbox": counts} if any(sent) else {})


async def _sent_line(
    sender: OverdueSender, db: Session, subject: mail_text.Said, text: mail_text.Said, counts: dict[str, int]
) -> bool:
    """Whether one channel took the desk line. Never raises, for `page_admins`'s reason."""
    try:
        await _page(sender, db, subject, text, event=DESK_EVENT_NAME, data={"inbox": counts})
    except Exception as error:  # noqa: BLE001  one channel's failure is not the others'
        logger.warning(
            "The %s desk line failed: %s",
            sender.value,
            _shape(error),
            extra=logs.event("desk_line.failed", sender=sender.value, error_type=_shape(error)),
        )
        return False
    return True


def _remember_line(db: Session, told: dict[str, Any]) -> None:
    """Record the counts `told` carried (`_inbox`'s shape), where it carried any."""
    if "inbox" in told:
        settings_store.set_json(db, SettingKey.DESK_LINE_SENT, told["inbox"])


def _forget_line(db: Session) -> None:
    """Forget the last counts sent, writing only where there are any to forget."""
    if settings_store.get_json(db, SettingKey.DESK_LINE_SENT):
        settings_store.set_json(db, SettingKey.DESK_LINE_SENT, {})


def _by_patron(held: list[Loan]) -> list[list[Loan]]:
    """`held` cut into one list per patron, in the order `due_for_patrons` gave."""
    groups: dict[int | None, list[Loan]] = {}
    for loan in held:
        groups.setdefault(loan.loaned_to_patron_id, []).append(loan)
    return list(groups.values())


def _patron_digest(db: Session, loans: list[Loan], now: datetime) -> dict[str, Any]:
    """`build_digest` of one patron's loans, with the name the mail greets and the fee so far.

    The name and the fee go into this digest only: it is handed to the patron
    notice alone, never to a channel, and `build_digest` keeps a patron's record
    out of everything a channel receives. A fee is about a person, so the
    channel digest never names one (ticket 831).
    """
    patron = loans[0].loaned_to_patron
    return {
        **build_digest(loans, now),
        "patron": patron.full_name if patron else None,
        "fee": _fee_so_far(db, loans, now),
    }


def notice_letters(
    db: Session, viewer: User, patron_ids: Sequence[int], now: datetime
) -> list[letters.Letter]:
    """The printed overdue notice of each of these patrons with a loan overdue now, in order (ticket 876).

    **What the patron's mail would say**, by `patron_mail_text` in the
    library's voice, over the loans overdue as it prints rather than as it was
    queued: a book returned meanwhile is not asked for, and a patron with none
    left gets no letter. Addressed to the postal address on their record.

    **A title `viewer`'s Shelf does not hold prints as untitled.** The mail
    reaches the patron alone, which is why private Books reach it (owner,
    2026-11-22); this sheet passes through the printing admin's hands first,
    and the due date still tells the patron which book is meant.
    """
    held = _overdue_held(db, patron_ids, now)
    shelved = {loan.book_id for loans in held.values() for loan in loans}
    seen = {book.id for book in Shelf.seen_by(db, viewer.id).where(Book.id.in_(shelved)).all()}
    voice = mail_text.voice(db)
    dated = mail_text.long_date(voice, fees.local_date(now, fees.zone(db) or UTC))
    return [_letter(db, voice, dated, held[pid], seen, now) for pid in patron_ids if pid in held]


def lettered_patrons(db: Session, patron_ids: Sequence[int], now: datetime) -> list[int]:
    """The patrons among these `notice_letters` draws a letter for at `now`, in order (ticket 876).

    **What marking a notice job printed logs**: a patron whose every overdue
    loan came back before the mark got no letter, and a desk member reading
    their message log must not tell them one was posted.
    """
    held = _overdue_held(db, patron_ids, now)
    return [pid for pid in patron_ids if pid in held]


def _overdue_held(db: Session, patron_ids: Sequence[int], now: datetime) -> dict[int | None, list[Loan]]:
    """The loans overdue at `now` of each of these patrons holding one, by due date."""
    loans = (
        _patrons_overdue(db, now)
        .filter(Loan.loaned_to_patron_id.in_(patron_ids))
        .order_by(Loan.loaned_to_patron_id, Loan.due_at, Loan.id)
        .all()
    )
    return {group[0].loaned_to_patron_id: group for group in _by_patron(loans)}


def _letter(
    db: Session, voice: mail_text.Voice, dated: str, loans: list[Loan], seen: set[int], now: datetime
) -> letters.Letter:
    """One patron's printed notice, its titles withheld where `notice_letters` says."""
    digest = _patron_digest(db, loans, now)
    for entry in digest["loans"]:
        if entry["book_id"] not in seen:
            entry["title"] = ""
    subject, body = patron_mail_text(voice, digest)
    return letters.Letter(
        sender=voice.library,
        address=_postal(_answering(loans[0].loaned_to_patron)),
        date=dated,
        subject=subject,
        body=tuple(body.split("\n")),
    )


def _postal(patron: Patron | None) -> tuple[str, ...]:
    """A patron's name and the postal address on their record, a line each, an empty one left out."""
    if patron is None:
        return ()
    street = " ".join(part for part in (patron.street, patron.house_number) if part)
    town = " ".join(part for part in (patron.postcode, patron.city) if part)
    return tuple(line for line in (patron.full_name, street, town) if line)


def _fee_so_far(db: Session, loans: list[Loan], now: datetime) -> dict[str, Any] | None:
    """What these late loans would owe if they came back now, or None for nothing.

    None where fees are not in force, since `fees.estimates` then weighs no
    loan, and where the sum is 0: a loan in its grace or under a free rule
    owes nothing yet, and a line saying so would read as a charge.
    """
    so_far = sum(estimate.so_far_minor for estimate in fees.estimates(db, loans, now))
    currency = fees.currency(db)
    if so_far == 0 or currency is None:
        return None
    return {"minor": so_far, "currency": currency}


def _about_this_patron(error: Exception | None, address: str) -> bool:
    """Did this send fail for a reason that belongs to this patron's address alone?

    `SMTPRecipientsRefused` always does. **`SMTPNotSupportedError` does when
    the address is not ASCII**: `smtplib` raises it for such an address on a
    server that does not offer `SMTPUTF8`, and stopping there would hold every
    later patron back behind one address, every run. The same error for an
    ASCII address is a missing STARTTLS, which is the server's and must stop.
    """
    if isinstance(error, smtplib.SMTPRecipientsRefused):
        return True
    return isinstance(error, smtplib.SMTPNotSupportedError) and not address.isascii()


def _address(loans: list[Loan]) -> str | None:
    """The address of the patron holding `loans`, by `_patron_address`; None is reported as `NO_ADDRESS`."""
    return _patron_address(loans[0].loaned_to_patron)


async def _mail_patrons(
    db: Session, now: datetime, held: list[Loan], tried: _Tried, voice: mail_text.Voice
) -> tuple[dict[str, Any], list[Loan]]:
    """Mail each patron their own overdue loans: the sender's entry, and the loans delivered.

    **One mail per patron, carrying that patron's loans and nobody else's**, to
    that patron's address alone. `build_digest` still decides which loans it
    names; `_patron_text` words it for the patron.

    **A patron with no usable address is counted, not skipped silently**: the
    entry reports `NO_ADDRESS`, which the health record treats as a
    configuration fault and shows at once. Their loans stay unstamped, so the
    next run reports them again. **Unless the admin asked for paper**: then
    each with a postal address goes to the print queue as a printed notice
    (`_on_paper`, ticket 876) and is stamped like a patron mailed.

    **Only a failure about this patron's address lets the loop go on; every
    other failure stops it.** `_about_this_patron` says which those are, and
    stopping on one would hold every later patron back behind them on every
    run. A server that refuses to relay refuses every recipient the same way,
    so it costs one refused conversation per patron per run and reads
    `UNREACHABLE`; nothing about it waits on a deadline or a login. Anything
    else is the server or its configuration, the same for every patron: a
    server that is down would cost one `MAIL_DEADLINE_SECONDS` and one
    stranded thread per patron and hold "Send now" for minutes, and a wrong
    password would make one failed login per patron an hour, which is how a
    provider locks an account.
    """
    delivered: list[Loan] = []
    failures: list[dict[str, Any]] = []
    groups = _by_patron(held)
    # Set apart before the first send: a failure that stops the loop would
    # otherwise leave the patrons after it, in id order, off the paper.
    unaddressed = [loan for loans in groups if _address(loans) is None for loan in loans]
    told: list[int] = []
    for loans in groups:
        address = _address(loans)
        if address is None:
            continue
        entry, error = await _tried_send(
            OverdueSender.PATRON_MAIL,
            db,
            _patron_digest(db, loans, now),
            tried,
            loans=len(loans),
            skipped_private=0,
            voice=voice,
            to=address,
        )
        if entry["sent"]:
            delivered += loans
            # A patron's loans always name them; `or 0` only types it, as in `_mail_each_patron`.
            told.append(loans[0].loaned_to_patron_id or 0)
            continue
        failures.append(entry)
        if not _about_this_patron(error, address):
            break
    # After the last send, never between two: SQLite would hold the write lock
    # across every remaining SMTP conversation, the desk waiting behind it.
    patrons.log_messages(db, told, PatronMessageKind.PATRON_MAIL, now)
    covered, queued = _on_paper(db, unaddressed, now)
    delivered += queued
    entry = _patron_entry(OverdueSender.PATRON_MAIL, len(held), len(unaddressed) - len(covered), failures)
    return entry, delivered


def _on_paper(db: Session, unaddressed: list[Loan], now: datetime) -> tuple[list[Loan], list[Loan]]:
    """The loans of patrons with no email address the print queue covers, and those to stamp as chased.

    Where the admin asked for paper (`printing.queue_notices`), the loans of
    each such patron with a postal address (`_postable`); none otherwise.
    **A patron with no postal address stays uncovered**, so the run still
    reports them as `NO_ADDRESS`, the health record's sign that staff need an
    address. **Only a patron newly queued has their loans stamped**: one
    already waiting in an unprinted notice may have had that letter drawn
    before this loan fell overdue, so the loan stays unstamped and queues once
    that notice is marked printed. Queued after the last send, for the write
    lock's reason above.
    """
    posted = [loan for loan in unaddressed if _postable(_answering(loan.loaned_to_patron))]
    fresh = printing.queue_notices(db, _patron_ids(posted), now)
    if fresh is None:
        return [], []
    return posted, [loan for loan in posted if loan.loaned_to_patron_id in fresh]


def _postable(patron: Patron | None) -> bool:
    """Can a letter reach this patron: a street, and a postcode or a city, on their record?"""
    return patron is not None and bool(patron.street) and bool(patron.postcode or patron.city)


def _patron_entry(
    sender: OverdueSender, rows: int, unaddressed: int, failures: list[dict[str, Any]]
) -> dict[str, Any]:
    """A patron notice's one line in a run's report, from its per patron attempts.

    The first failure when a send failed, since that is what somebody has to
    fix; `NO_ADDRESS` when every send worked and some patron had no address;
    sent otherwise. `skipped_private` is 0: this audience withholds nothing.
    The overdue notice's and each of `_NOTICES`', so the health record reads
    them alike.
    """
    if failures:
        first = failures[0]
        return _sender_entry(
            sender,
            loans=rows,
            skipped_private=0,
            reason=first["reason"],
            detail=first["detail"],
        )
    if unaddressed:
        _log_unaddressed(sender, unaddressed)
        return _sender_entry(
            sender,
            loans=rows,
            skipped_private=0,
            reason=OverdueNotifyReason.NO_ADDRESS,
            detail=f"{unaddressed} of the {rows} books were for a patron with no usable email address.",
        )
    return _sender_entry(sender, loans=rows, skipped_private=0)


def _log_unaddressed(sender: OverdueSender, count: int) -> None:
    logger.warning(
        "The %s reminder left %d unsent: no usable address",
        sender.value,
        count,
        extra=logs.event("reminder.unaddressed", sender=sender.value, count=count),
    )


# ── The patron notices about a pickup or a loan to come (ticket 845) ──────────
#
# **Each its own pass beside the digest, never a channel in it.** The digest is
# about overdue loans and reports per channel; these go to one audience, so
# folding them in would give every run report a row that counts no overdue
# loan. The ready and lapsing notices share one switch,
# `pickup_patron_mail_enabled` (owner, Q250, Q251); the due soon notice has its
# own (Q252). Library mode turns neither on: only an admin does. Each is an
# `OverdueSender` of `_NOTICES` all the same, for a health row and a tally
# like the overdue notice's (Q253).
#
# **Private Books included, for `due_for_patrons`' reason**: the copy is put
# aside for this patron or in their hands, so naming it to them discloses
# nothing (owner, 2026-11-22). Safe only because `_mail_each_patron` sends each
# patron their own group alone. Bare joins for the reason `JOIN_CALLERS` gives
# this module: no member viewer, a partition on the borrower.


def lapsing_lead_days(db: Session) -> int:
    """How many days before a ready copy lapses its patron is reminded (owner, Q251)."""
    return settings_store.get_int(
        db, SettingKey.PICKUP_LAPSING_LEAD_DAYS, minimum=MIN_NOTICE_LEAD_DAYS, maximum=MAX_NOTICE_LEAD_DAYS
    )


def due_soon_days(db: Session) -> int:
    """How many days before a loan falls due its patron is reminded (owner, Q252)."""
    return settings_store.get_int(
        db, SettingKey.DUE_SOON_DAYS, minimum=MIN_NOTICE_LEAD_DAYS, maximum=MAX_NOTICE_LEAD_DAYS
    )


def _put_aside_for_patrons(db: Session) -> Query[Pickup]:
    """Every pickup for a patron who takes pickup mail, its Book loaded, a trashed Book left out.

    Both pickup notices' root, so a patron who declined pickup mail (ticket
    878) is passed over by the ready and the lapsing notice alike.

    Which state and date a notice wants is `lending`'s to say
    (`ready_on_the_counter`, `lapsing_on_the_counter`): no module but the
    lending desk reads whether a pickup holds.
    """
    return (
        db.query(Pickup)
        .join(Book, Pickup.book_id == Book.id)
        .join(Patron, Pickup.loaned_to_patron_id == Patron.id)
        .options(joinedload(Pickup.book))
        .filter(Patron.wants_pickup_mail.is_(True), Book.deleted_at.is_(None))
    )


def ready_for_patrons(db: Session, now: datetime) -> list[Pickup]:
    """Pickups on the counter for a patron that the ready notice has not told, **private Books included**.

    A ready row past `expires_at` has lapsed whether or not a write has stored
    it yet (`lending.unavailable_on`), so it is not mailed: telling a patron
    to collect a copy already gone back would send them to an empty counter.
    Ordered by patron, so one patron's pickups are adjacent.
    """
    untold = _put_aside_for_patrons(db).filter(Pickup.patron_notified_at.is_(None))
    return lending.ready_on_the_counter(untold, now).all()


def lapsing_for_patrons(db: Session, now: datetime, days: int) -> list[Pickup]:
    """Pickups on the counter for a patron, lapsing within `days`, told ready and not yet reminded.

    **Only a copy the ready notice already told**: a reminder about a copy the
    patron never heard was ready reads as the first notice with the wrong
    words. A ready mail sent inside the lead is stamped as the reminder too
    (`run_ready_notices`), so no copy gets both within the hour.
    """
    told = _put_aside_for_patrons(db).filter(
        Pickup.patron_notified_at.isnot(None), Pickup.lapsing_notified_at.is_(None)
    )
    return lending.lapsing_on_the_counter(told, now, timedelta(days=days)).all()


def due_soon_for_patrons(db: Session, now: datetime, days: int) -> list[Loan]:
    """Open loans to a patron falling due within `days`, not yet told, **private Books included**.

    The overdue notice's selection turned forward: `due_for_patrons` takes a
    loan once `due_at` has passed, this one up to then, so a loan is never in
    both. **Never a reading room loan** (owner, Q252): it is for the day, and
    the desk sees it at closing. A loan claimed returned is not chased, nor one
    on a trashed Book: `_open_loan_clauses`, shared with the overdue notice.
    Nor a loan to a patron who declined due soon mail (ticket 878).

    **Told once, and again after a renewal**: a renewal moves the date, so the
    loan is due soon again and told again. A closed day reschedule moves the
    date later without a second mail, so the patron returns a day early at worst.
    """
    return (
        db.query(Loan)
        .join(Book, Loan.book_id == Book.id)
        .join(Patron, Loan.loaned_to_patron_id == Patron.id)
        .options(joinedload(Loan.book))
        .filter(
            *_open_loan_clauses(),
            Loan.due_at > now,
            Loan.due_at <= now + timedelta(days=days),
            Patron.wants_due_soon_mail.is_(True),
            Loan.in_building.is_(False),
            Loan.due_soon_notified_at.is_(None) | (Loan.renewed_at > Loan.due_soon_notified_at),
        )
        .order_by(Loan.loaned_to_patron_id, Loan.due_at, Loan.id)
        .all()
    )


async def run_ready_notices(db: Session) -> int:
    """Mail each patron the pickups now ready for them, stamp what was delivered, and say how many.

    **Stamped after every send, never between**, for `_count_notices`' reason:
    a write between mails would hold SQLite's one write lock across the next
    SMTP conversation. A pickup whose mail failed stays unstamped and is tried
    on the next run, until it is collected or lapses. The price: a crash or a
    failed commit after the sends leaves the whole batch unstamped, so the next
    run mails it again.

    **The stamp is one statement over the ids, never the loaded objects.** A
    pickup deleted while the mails go out (`patrons.erase`, a purged Book) would
    make an ORM flush match no row and raise `StaleDataError`, losing every
    stamp, so the next run would mail the whole batch again. The statement
    stamps what is still there and passes over what is not.

    **A copy already inside the lapsing lead is stamped as reminded too**: its
    ready mail named the last day, and the lapsing notice would repeat it within
    the hour.
    """
    if not settings_store.get_bool(db, SettingKey.PICKUP_PATRON_MAIL_ENABLED):
        return 0
    now = datetime.now(UTC).replace(tzinfo=None)
    ready = ready_for_patrons(db, now)
    if not ready:
        return _nothing_to_send(db, OverdueSender.PICKUP_READY)
    delivered = await _mail_each_patron(db, now, OverdueSender.PICKUP_READY, ready, "ready", _pickup_book)
    within = lending.lapses_within(now, timedelta(days=lapsing_lead_days(db)))
    db.execute(
        update(Pickup)
        .where(Pickup.id.in_(delivered))
        .values(
            patron_notified_at=now,
            lapsing_notified_at=case((within, now), else_=Pickup.lapsing_notified_at),
        )
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return len(delivered)


async def run_lapsing_notices(db: Session) -> int:
    """Remind each patron of the ready copies about to lapse, stamp what was delivered, and say how many.

    Under the ready notice's switch (owner, Q251), and stamped as
    `run_ready_notices` stamps, for its reasons.
    """
    if not settings_store.get_bool(db, SettingKey.PICKUP_PATRON_MAIL_ENABLED):
        return 0
    now = datetime.now(UTC).replace(tzinfo=None)
    lapsing = lapsing_for_patrons(db, now, lapsing_lead_days(db))
    if not lapsing:
        return _nothing_to_send(db, OverdueSender.PICKUP_LAPSING)
    delivered = await _mail_each_patron(
        db, now, OverdueSender.PICKUP_LAPSING, lapsing, "lapsing", _pickup_book
    )
    db.execute(
        update(Pickup)
        .where(Pickup.id.in_(delivered))
        .values(lapsing_notified_at=now)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return len(delivered)


async def run_due_soon_notices(db: Session) -> int:
    """Mail each patron the loans falling due soon, stamp what was delivered, and say how many.

    Under its own switch, off by default (owner, Q252), and stamped as
    `run_ready_notices` stamps, for its reasons.
    """
    if not settings_store.get_bool(db, SettingKey.DUE_SOON_PATRON_MAIL_ENABLED):
        return 0
    now = datetime.now(UTC).replace(tzinfo=None)
    loans = due_soon_for_patrons(db, now, due_soon_days(db))
    if not loans:
        return _nothing_to_send(db, OverdueSender.DUE_SOON)
    delivered = await _mail_each_patron(db, now, OverdueSender.DUE_SOON, loans, "dueSoon", _due_book)
    db.execute(
        update(Loan)
        .where(Loan.id.in_(delivered))
        .values(due_soon_notified_at=now)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    return len(delivered)


#: How long before it falls due a loan is renewed by itself (ticket 854): the
#: last day, so a hold placed while it was out still refuses it, and the
#: hourly tick has the whole day to reach it. **Not always within the wait** a
#: rule sets: `renewable_from` opens at local midnight, so after a 23 hour day
#: a loan due just past midnight is reached before it opens. Its `too_soon`
#: refusal is neither stamped nor mailed (`_renew_one`), and the next hourly
#: run tries it again.
AUTO_RENEWAL_LEAD: Final = timedelta(days=1)


def due_for_auto_renewal(db: Session, now: datetime) -> list[Loan]:
    """Open loans to a patron falling due within `AUTO_RENEWAL_LEAD`, not yet
    tried at the due date they have, **private Books included**.

    The due soon notice's selection (`due_soon_for_patrons`) at a shorter
    lead: never a reading room loan, a loan claimed returned or one on a
    trashed Book, and never a loan to a patron who opted out (owner, Q393).
    **Tried once per due date** (`Loan.auto_renewal_tried_for`): a refusal
    is mailed once rather than every hour, and a hand renewal or a redate
    gives the loan a date to try again. Whether the patron's category renews
    by itself is read per loan, by `circulation.auto_renewal_terms`.
    """
    return (
        db.query(Loan)
        .join(Book, Loan.book_id == Book.id)
        .join(Patron, Loan.loaned_to_patron_id == Patron.id)
        .options(joinedload(Loan.book))
        .filter(
            *_open_loan_clauses(),
            Loan.due_at > now,
            Loan.due_at <= now + AUTO_RENEWAL_LEAD,
            Patron.wants_auto_renewal.is_(True),
            Loan.in_building.is_(False),
            Loan.auto_renewal_tried_for.is_(None) | (Loan.auto_renewal_tried_for != Loan.due_at),
        )
        .order_by(Loan.loaned_to_patron_id, Loan.due_at, Loan.id)
        .all()
    )


async def run_auto_renewals(db: Session) -> int:
    """Renew each loan falling due whose patron's category renews by itself,
    then mail each patron one digest of what renewed and what did not; how
    many loans the digests report (ticket 854, owner Q393).

    **Nothing is read where no terms switch it on** (`auto_renews_anywhere`),
    the default, so an hourly run costs one statement. **The renewals run in
    a worker thread, in their own session, committed patron by patron**
    (`_renew_due_loans`): every loan due on one day enters the lead in the
    same hourly run, and on the loop, holding the write lock to the last, they
    would stall every request. **Every renewal is committed before the first
    mail**, for `_count_notices`' reason. **A refusal is stamped as tried only
    once its digest is delivered** (owner, Q414): a digest lost to a mail
    outage reports it again next hour. A renewal is stamped when it is made
    and is not reported again, since the card shows it. **A digest with no
    address is stamped as a delivered one is**, as the expiry notice stamps
    one: it never will be delivered, and would run every hour of the lead.
    """
    if not circulation.auto_renews_anywhere(db):
        return 0
    now = datetime.now(UTC).replace(tzinfo=None)
    answers = await asyncio.to_thread(_renew_due_loans, now)
    tried = {loan_id: code for loan_id, code, _due in answers}
    # Ends this session's snapshot, so it reads what the worker committed.
    db.commit()
    if not tried:
        return _nothing_to_send(db, OverdueSender.AUTO_RENEWAL)
    voice = mail_text.voice(db)
    letters = _auto_renewal_letters(db, tried, voice)
    delivered = await _post_letters(db, now, OverdueSender.AUTO_RENEWAL, letters, voice)
    told = set(delivered) | {i for _patron, ids, _address, written in letters if written is None for i in ids}
    refused = [(loan_id, due) for loan_id, code, due in answers if code is not None and loan_id in told]
    _stamp_refused(db, refused)
    db.commit()
    return len(tried)


#: A loan the automatic renewal tried: its id, the code it was refused with,
#: None where it renewed, and the due date it was tried at.
_AutoRenewed = tuple[int, str | None, datetime | None]


def _stamp_refused(db: Session, refused: list[tuple[int, datetime | None]]) -> None:
    """Stamp each refused loan as tried at the due date it was refused at,
    **only where that is still its due date**: a loan renewed by hand while
    the digests went out is tried again at its new one. One statement per date."""
    for due in {due for _loan_id, due in refused}:
        db.execute(
            update(Loan)
            .where(Loan.id.in_([loan_id for loan_id, at in refused if at == due]), Loan.due_at == due)
            .values(auto_renewal_tried_for=due)
            .execution_options(synchronize_session=False)
        )


def _renew_due_loans(now: datetime) -> list[_AutoRenewed]:
    """Each loan `due_for_auto_renewal` selects whose terms renew it, renewed
    by `_renew_one`, in a session of its own and **committed patron by
    patron**, so SQLite's one write lock is held for one patron's loans at a
    time and a desk write between two patrons waits that long only.

    **A database error outside one loan's savepoint ends the run**, rolled
    back and logged as `_renew_one` logs one: a patron's commit, or a failed
    loan's stamp, refused by a locked database. What earlier patrons renewed
    is committed and still answered, so their digests are written.
    """
    tried: list[_AutoRenewed] = []
    with SessionLocal() as db:
        loans = due_for_auto_renewal(db, now)
        selected = [(loan.loaned_to_patron_id, loan.id, loan.due_at) for loan in loans]
        # Expires every loan the selection read. Without it the first
        # patron's loans are renewed as selected. Today no transaction is
        # open here, since pysqlite begins one only before a write and a
        # savepoint opens its own (`database`); should one ever be open at
        # the selection (once Python 3.16 removes pysqlite's legacy mode,
        # say), its snapshot would also span the first patron's writes, and
        # a desk commit meanwhile would fail them as stale.
        db.commit()
        for patron_id, group in groupby(selected, key=itemgetter(0)):
            try:
                renewed = (_renew_one(db, loan_id, due, now) for _patron, loan_id, due in group)
                answers = [answer for answer in renewed if answer]
                db.commit()
            except errors.DATABASE_ERRORS as error:
                db.rollback()
                _log_database_failure(error, _failed(error, patron_id=patron_id))
                return tried
            tried += answers
    return tried


def _renew_one(db: Session, loan_id: int, due: datetime | None, now: datetime) -> _AutoRenewed | None:
    """The loan `loan_id`, selected due at `due`, renewed by itself where its
    terms say so, and what came of it; None where it is left out of the digest.

    **Left out**: a loan no longer as selected (`_as_selected`), unstamped; a
    loan whose terms leave it off, unstamped, so it is tried once they switch
    it on; a `too_soon` refusal, for `AUTO_RENEWAL_LEAD`'s reason; and **a
    loan that failed**, in a savepoint of its own, which is rolled back,
    logged and stamped as tried, so one bad row neither stops every other
    loan's renewal nor fails the run again every hour.
    """
    try:
        with db.begin_nested():
            loan = db.get(Loan, loan_id)
            if loan is None or not _as_selected(loan, due):
                return None
            terms = circulation.auto_renewal_terms(db, loan)
            code = None if terms is None else circulation.renew_by_itself(db, loan, terms, now)
    except errors.DATABASE_ERRORS as error:
        _log_database_failure(error, _failed(error, loan_id=loan_id))
    except Exception as error:
        logger.exception("An automatic renewal failed", extra=_failed(error, loan_id=loan_id))
    else:
        return None if terms is None or code == lending.TOO_SOON else (loan_id, code, due)
    db.execute(
        update(Loan)
        .where(Loan.id == loan_id)
        .values(auto_renewal_tried_for=Loan.due_at)
        .execution_options(synchronize_session=False)
    )
    return None


def _as_selected(loan: Loan, due: datetime | None) -> bool:
    """Whether `loan` is still as `due_for_auto_renewal` selected it, due at
    `due`. The run commits after the selection and patron by patron, so by
    its patron's turn a loan may have been returned, claimed returned or renewed by hand: renewed
    by itself now, it would fail, or mail a refusal for a book already back."""
    if loan.returned_at is not None or loan.claimed_returned_at is not None:
        return False
    return loan.due_at == due


def _log_database_failure(error: DBAPIError | PendingRollbackError, extra: dict[str, object]) -> None:
    """Logged as the ticker logs a failure: a database error by type and
    frames, never the driver's message, which on Postgres can quote the row."""
    logger.error(
        "An automatic renewal failed: %s\n%s",
        errors.database_error_summary(error),
        errors.frames(error),
        extra=extra,
    )


def _failed(error: Exception, **ids: int | None) -> dict[str, object]:
    return logs.event("auto_renewal.failed", **ids, error_type=type(error).__name__)


def _auto_renewal_letters(db: Session, tried: dict[int, str | None], voice: mail_text.Voice) -> list[_Letter]:
    """One digest per patron of the loans `tried` names, to whoever answers
    for them, as `_mail_each_patron` addresses a due soon notice: a child's
    to their guarantor (Q405). Written before any send, for that function's reason."""
    zone = fees.zone(db) or UTC
    loans = (
        db.query(Loan)
        .options(joinedload(Loan.book))
        .filter(Loan.id.in_(tried))
        .order_by(Loan.loaned_to_patron_id, Loan.due_at, Loan.id)
        .all()
    )
    holders = _holders(db, loans)
    letters: list[_Letter] = []
    for group in _each_patrons(loans):
        patron = holders.get(group[0].loaned_to_patron_id or 0)
        address = _patron_address(patron)
        written = (
            None
            if patron is None or address is None
            else auto_renewal_mail_text(
                voice,
                patron.full_name,
                [(*_due_book(loan, zone), tried[loan.id]) for loan in group],
            )
        )
        letters.append((group[0].loaned_to_patron_id or 0, [loan.id for loan in group], address, written))
    return letters


def expiring_for_patrons(db: Session, today: date, days: int) -> list[Patron]:
    """Patrons whose registration ends within `days` of `today`, today
    included, not yet told of that end (ticket 877).

    **Told once per end**: `expiry_notified_on` keeps the end told, so a
    renewal moving `expires_on` makes the new end due its own notice. A
    registration already ended or with no end is never selected, nor a
    patron who declined expiry mail (ticket 878).
    """
    return (
        db.query(Patron)
        .filter(
            Patron.wants_expiry_mail.is_(True),
            Patron.expires_on.is_not(None),
            Patron.expires_on >= today,
            Patron.expires_on <= today + timedelta(days=days),
            Patron.expiry_notified_on.is_(None) | (Patron.expiry_notified_on != Patron.expires_on),
        )
        .order_by(Patron.id)
        .all()
    )


async def run_expiry_notices(db: Session) -> int:
    """Mail each patron whose registration ends soon, stamp who was told of which end, and say how many.

    From `fees.CARD_FEE_DUE_DAYS` before the end, the day the staff record
    offers the renewal or asks for the card fee. Under its own switch, off by
    default, and stamped as `run_ready_notices` stamps, for its reasons.

    **A patron with no usable address is passed over for that end**: stamped
    as a delivered one is, logged as `reminder.unaddressed` with the count,
    and never reported `NO_ADDRESS`, which the health row shows as a fault at
    once. Email is optional on a patron and an end stays selected for
    `CARD_FEE_DUE_DAYS`, so a single paper only patron would otherwise hold
    the row red for a month, and the row would cry wolf about patrons nobody
    is expected to give an address. A failed send is left unstamped, as for
    every notice, so the next run tries again.
    """
    if not settings_store.get_bool(db, SettingKey.EXPIRY_PATRON_MAIL_ENABLED):
        return 0
    now = datetime.now(UTC).replace(tzinfo=None)
    ending = expiring_for_patrons(db, fees.local_date(now, fees.zone(db) or UTC), fees.CARD_FEE_DUE_DAYS)
    if not ending:
        return _nothing_to_send(db, OverdueSender.EXPIRY)
    voice = mail_text.voice(db)
    told = {patron.id: patron.expires_on for patron in ending}
    letters = [_expiry_letter(voice, patron) for patron in ending]
    addressed = [letter for letter in letters if letter[3] is not None]
    passed_over = [i for _patron, ids, _address, written in letters if written is None for i in ids]
    delivered = await _post_letters(db, now, OverdueSender.EXPIRY, addressed, voice) if addressed else []
    if passed_over:
        _log_unaddressed(OverdueSender.EXPIRY, len(passed_over))
    _stamp_told(db, told, delivered + passed_over)
    db.commit()
    return len(delivered)


def _stamp_told(db: Session, told: dict[int, date | None], patron_ids: list[int]) -> None:
    """Stamp each of `patron_ids` with the end `told` holds for it, **only
    where that is still its end**: a patron whose end moved while the mails
    went out is told the new one in turn. One statement per end."""
    for end in {told[patron_id] for patron_id in patron_ids}:
        db.execute(
            update(Patron)
            .where(Patron.id.in_([i for i in patron_ids if told[i] == end]), Patron.expires_on == end)
            .values(expiry_notified_on=end)
            .execution_options(synchronize_session=False)
        )


def _expiry_letter(voice: mail_text.Voice, patron: Patron) -> _Letter:
    address = _patron_address(patron)
    if address is None or patron.expires_on is None:
        return patron.id, [patron.id], None, None
    return patron.id, [patron.id], address, expiry_mail_text(voice, patron.full_name, patron.expires_on)


def _nothing_to_send(db: Session, sender: OverdueSender) -> int:
    """A notice's run that selected nothing: drop a standing `NO_ADDRESS` for `sender`, and send none.

    **Only that reason, and only for the notices of `_NOTICES`.** An unaddressed patron's rows
    age out of a notice's selection (a pickup lapses, a loan leaves the due soon
    window), and `record_run` records only attempted senders, so without this
    the row stays broken on the Home banner after its cause has gone, until a
    run mails everybody it selects. A server failure is about the mail server,
    of which an empty selection says nothing, so it stays. The overdue notice
    is left out: its rows do not age out.
    """
    entry = settings_store.get_json(db, SettingKey.SENDER_HEALTH).get(sender.value)
    if isinstance(entry, dict) and entry.get("reason") == OverdueNotifyReason.NO_ADDRESS.value:
        forget_health(db, sender)
        db.commit()
    return 0


async def _mail_each_patron[Row: (Pickup, Loan)](
    db: Session,
    now: datetime,
    sender: OverdueSender,
    rows: list[Row],
    keys: str,
    entry: Callable[[Row, tzinfo], NoticeBook],
) -> list[int]:
    """Send each patron their own group of `rows`, written from `keys`; the ids
    of the rows delivered, by `_post_letters`.

    **Ids, taken before any send, never the rows.** The tally and the record
    after the sends flush, and a row another session deleted meanwhile
    (`patrons.erase`, a purged Book) then raises `ObjectDeletedError` when its
    id is read, losing every stamp, so the next run mails the batch again.
    """
    voice = mail_text.voice(db)
    zone = fees.zone(db) or UTC
    holders = _holders(db, rows)
    own_first = sender in _CHILDS_OWN_FIRST
    letters: list[_Letter] = []
    for group in _each_patrons(rows):
        # Every row these runs select names a patron, so `or 0` only types it:
        # no patron 0 exists, and `patrons.log_messages` selects from patrons.
        patron = holders.get(group[0].loaned_to_patron_id or 0)
        address = _patron_address(patron, own_first=own_first)
        written = (
            None
            if patron is None or address is None
            else notice_mail_text(voice, keys, patron.full_name, [entry(row, zone) for row in group])
        )
        letters.append((group[0].loaned_to_patron_id or 0, [row.id for row in group], address, written))
    return await _post_letters(db, now, sender, letters, voice)


#: One patron's notice: the patron's id, for the message log; the ids of the
#: rows it is about, stamped once it is delivered; the patron's address; and
#: its subject and body, None where the patron has no usable address.
_Letter = tuple[int, list[int], str | None, tuple[mail_text.Said, mail_text.Said] | None]


async def _post_letters(
    db: Session, now: datetime, sender: OverdueSender, letters: list[_Letter], voice: mail_text.Voice
) -> list[int]:
    """Send each of `letters` under `sender`; the ids of the rows delivered.

    **Recorded and counted as the overdue notice is** (owner, Q253): each send
    through `_tried_send` under `sender`, then one `_patron_entry` into the
    health record (`record_run`) and one tally per attempt (`_count_notices`),
    both after the last send for `_count_notices`' reason, and committed with
    the caller's stamps.

    **A failure about one address goes on to the next patron; any other stops
    the run**, by `_about_this_patron`, for `_mail_patrons`' reason: a server
    that is down or refuses the login would fail the same way for every patron.
    A patron with no usable address is skipped and reported as `NO_ADDRESS`,
    as the overdue notice reports one; the expiry notice hands over none.
    """
    delivered: list[int] = []
    failures: list[dict[str, Any]] = []
    tried: _Tried = []
    unaddressed = 0
    told: list[int] = []
    for patron_id, ids, address, written in letters:
        if address is None or written is None:
            unaddressed += len(ids)
            continue
        outcome, error = await _tried_send(
            sender,
            db,
            {"subject": written[0], "text": written[1]},
            tried,
            loans=len(ids),
            skipped_private=0,
            voice=voice,
            to=address,
        )
        if outcome["sent"]:
            delivered += ids
            told.append(patron_id)
            continue
        failures.append(outcome)
        if not _about_this_patron(error, address):
            break
    # After the last send, for `_mail_patrons`' reason.
    patrons.log_messages(db, told, PatronMessageKind(sender.value), now)
    _count_notices(db, now, tried)
    rows = sum(len(ids) for _patron, ids, _address, _written in letters)
    record_run(db, {"senders": [_patron_entry(sender, rows, unaddressed, failures)]}, now)
    return delivered


def _patron_ids(rows: list[Pickup] | list[Loan]) -> set[int]:
    return {row.loaned_to_patron_id for row in rows if row.loaned_to_patron_id is not None}


def _holders(db: Session, rows: list[Pickup] | list[Loan]) -> dict[int, Patron]:
    """The patrons `rows` name, by id, each with their guarantor, in one statement."""
    found = db.query(Patron).options(selectinload(Patron.guarantor)).filter(Patron.id.in_(_patron_ids(rows)))
    return {patron.id: patron for patron in found}


def _each_patrons[Row: (Pickup, Loan)](rows: list[Row]) -> list[list[Row]]:
    """`rows` cut into one list per patron, in the order the selection gave."""
    groups: dict[int | None, list[Row]] = {}
    for row in rows:
        groups.setdefault(row.loaned_to_patron_id, []).append(row)
    return list(groups.values())


#: The notices a child with an address of their own receives themselves (owner,
#: Q405): a pickup names a book held for them, which the guarantor's own view
#: leaves out on purpose. Every other notice about a child goes to the guarantor.
_CHILDS_OWN_FIRST: Final = frozenset({OverdueSender.PICKUP_READY, OverdueSender.PICKUP_LAPSING})


def _patron_address(patron: Patron | None, *, own_first: bool = False) -> str | None:
    """The address of whoever answers for the patron when this app will put it in an envelope.

    Checked here as well as when a patron is written, because a restore or a
    hand edit can put anything in the column, and a malformed address is a
    notice nobody can send: never mailed to a guess. **Never the child's own
    where a guarantor is named, even when the guarantor has none** (owner,
    Q403): the notice is unaddressed and reported, not sent to the child.
    `own_first`, for the notices of `_CHILDS_OWN_FIRST`, tries the patron's own
    address before the guarantor's.
    """
    own = _usable_address(patron) if own_first else None
    return own or _usable_address(_answering(patron))


def _usable_address(patron: Patron | None) -> str | None:
    """`patron`'s own address where this app will mail it, else None."""
    address = (patron.email or "").strip() if patron else ""
    return address if mailer.looks_like_address(address) else None


def _answering(patron: Patron | None) -> Patron | None:
    """Who a notice about `patron` goes to: their guarantor where one is named (ticket 885), else them."""
    return None if patron is None else (patron.guarantor or patron)


#: One book a patron notice names: its title, None for an untitled one, and the
#: day the notice is about, the last day to collect it or the day it falls due.
NoticeBook = tuple[str | None, date]

#: A book's title as a notice line takes it: the record's, or the catalogue's word for none.
_Title = mail_text.Datum | mail_text.Said


def notice_mail_text(
    voice: mail_text.Voice, keys: str, name: str | None, books: Sequence[NoticeBook]
) -> tuple[mail_text.Said, mail_text.Said]:
    """A patron notice's subject and body.

    The body is a greeting, the intro from `keys`, one line per book, the ask
    and a closing. `keys` is the message, `ready`, `lapsing` or `dueSoon`. From plain values,
    so the admin's preview writes it through the code the send runs. No subject
    carries a title, for `_subject`'s reason; the body goes to the patron alone.
    """
    line = _NOTICE_LINES[keys]
    return _notice_written(
        voice, keys, name, [line(voice, _title(voice, title), day) for title, day in books]
    )


#: One loan the automatic renewal tried: its title, the day it is due now, and
#: the code it was refused with, None where it renewed.
AutoRenewalBook = tuple[str | None, date, str | None]


def _auto_renewal_lines() -> dict[str | None, str]:
    """The line each outcome of `circulation.renew_by_itself` is told by; a
    code not named here, such as a loan rule giving no period, by
    `autoRenewal.refused`. **Built at the call, never a module table**:
    `lending` imports this module, so its codes are not yet bound while this
    one loads, and a table here fails the import."""
    return {
        None: "autoRenewal.renewed",
        lending.WANTED: "autoRenewal.wanted",
        lending.RENEWALS_EXHAUSTED: "autoRenewal.exhausted",
        circulation.AT_HARD_DUE_DATE: "autoRenewal.hardDue",
        circulation.AUTO_EXPIRED: "autoRenewal.expired",
        circulation.AUTO_LOCKED: "autoRenewal.locked",
        circulation.AUTO_BLOCKED: "autoRenewal.blocked",
        # The patron's own mail, yet it names no money, as a Lectern's refusal does not.
        circulation.AUTO_FEE_BLOCKED: "autoRenewal.blocked",
    }


def auto_renewal_outcomes() -> tuple[str | None, ...]:
    """One outcome for each line the digest may write, the last told by
    `autoRenewal.refused`, for the admin's preview."""
    one_each = {line: code for code, line in _auto_renewal_lines().items()}
    return (*one_each.values(), "no_loan_period")


def auto_renewal_mail_text(
    voice: mail_text.Voice, name: str | None, books: Sequence[AutoRenewalBook]
) -> tuple[mail_text.Said, mail_text.Said]:
    """The automatic renewal digest's subject and body (ticket 854): one line
    per loan tried, renewed or not, between the greeting, the intro, the ask
    and a closing, as `notice_mail_text` writes them. **The ask only where a
    loan was not renewed**, counted by those: it asks for those books back.
    From plain values, so the admin's preview writes it through the code the
    send runs."""
    told = _auto_renewal_lines()
    lines = [
        mail_text.say(
            voice,
            told.get(code, "autoRenewal.refused"),
            title=_title(voice, title),
            due=mail_text.long_date(voice, day),
        )
        for title, day, code in books
    ]
    refused = sum(code is not None for _title, _day, code in books)
    return _notice_written(voice, "autoRenewal", name, lines, asked=refused)


def _notice_written(
    voice: mail_text.Voice,
    keys: str,
    name: str | None,
    lines: list[mail_text.Said],
    *,
    asked: int | None = None,
) -> tuple[mail_text.Said, mail_text.Said]:
    """A notice written around its `lines`, `keys` naming its message
    (`notice_mail_text`). The ask is counted by `asked`, every line where None,
    and left out where it is 0."""
    count = len(lines) if asked is None else asked
    ask: list[mail_text.Line] = ["", mail_text.counted(voice, f"{keys}.ask", count)] if count else []
    body = mail_text.lines(
        [
            _greeting(voice, name),
            "",
            mail_text.counted(voice, f"{keys}.intro", len(lines)),
            "",
            *lines,
            *ask,
            *mail_text.closing(voice, keys),
        ]
    )
    return mail_text.counted(voice, f"{keys}.subject", len(lines)), body


def expiry_mail_text(
    voice: mail_text.Voice, name: str | None, ends: date
) -> tuple[mail_text.Said, mail_text.Said]:
    """The expiry notice's subject and body: a greeting, the day the
    registration ends, the ask and a closing. From plain values, so the
    admin's preview writes it through the code the send runs."""
    body = mail_text.lines(
        [
            _greeting(voice, name),
            "",
            mail_text.say(voice, "expiry.intro", date=mail_text.long_date(voice, ends)),
            "",
            mail_text.say(voice, "expiry.ask"),
            *mail_text.closing(voice, "expiry"),
        ]
    )
    return mail_text.say(voice, "expiry.subject"), body


def _greeting(voice: mail_text.Voice, name: str | None) -> mail_text.Said:
    if name:
        return mail_text.say(voice, "patron.greeting", name=mail_text.datum(name))
    return mail_text.say(voice, "patron.greetingUnnamed")


def _ready_line(voice: mail_text.Voice, title: _Title, until: date) -> mail_text.Said:
    """One copy put aside and the last day to collect it, for the ready and the lapsing notice."""
    return mail_text.say(voice, "ready.entry", title=title, until=mail_text.long_date(voice, until))


def _due_line(voice: mail_text.Voice, title: _Title, due: date) -> mail_text.Said:
    """One loan and the day it falls due, for the due soon notice."""
    return mail_text.say(voice, "dueSoon.entry", title=title, due=mail_text.long_date(voice, due))


_NOTICE_LINES: Final[dict[str, Callable[[mail_text.Voice, _Title, date], mail_text.Said]]] = {
    "ready": _ready_line,
    "lapsing": _ready_line,
    "dueSoon": _due_line,
}


def _pickup_book(pickup: Pickup, zone: tzinfo) -> NoticeBook:
    """A copy put aside and the last day to collect it, where the library is."""
    return (pickup.book.title if pickup.book else None), _last_day(pickup.expires_at, zone)


def _due_book(loan: Loan, zone: tzinfo) -> NoticeBook:
    """A loan and the day it falls due, where the library is.

    `due_at` is never None here: `due_soon_for_patrons` selects a date ahead.
    """
    due = (loan.due_at or datetime.now(UTC).replace(tzinfo=None)).replace(tzinfo=UTC).astimezone(zone)
    return (loan.book.title if loan.book else None), due.date()


def _title(voice: mail_text.Voice, title: str | None) -> _Title:
    return mail_text.datum(title) if title else mail_text.say(voice, "overdue.untitled")


def _last_day(expires_at: datetime | None, zone: tzinfo) -> date:
    """The last day a copy can be collected, where the library is.

    **One second before `expires_at`, not `expires_at` itself.** Without opening
    hours `circulation.ready_until` sets midnight at the start of the day after
    the last one, whose date is a day too late; with hours it sets closing time
    on the last day, which a second does not move. `ck_pickups_ready_until`
    gives every ready row a date, so the None branch is never reached from
    `ready_for_patrons`; it is there for the type.
    """
    moment = (expires_at or datetime.now(UTC).replace(tzinfo=None)) - timedelta(seconds=1)
    return moment.replace(tzinfo=UTC).astimezone(zone).date()


#: A purge the ticker runs on its beat: given a session and the naive UTC now,
#: it flushes and the ticker commits. What it returns is not read, so a chore
#: answering a count (`circulation.declare_overdue_lost`) runs as one too.
Purge = Callable[[Session, datetime], object]

#: A chore the ticker awaits on its beat, after the purges: one that asks a
#: server, so it waits on the loop rather than holding it (`lcp_licences.poll`).
#: The ticker commits after it as after a purge. It answers whether it
#: succeeded, so a failure it already logged beats as one without a traceback.
Chore = Callable[[Session, datetime], Awaitable[bool]]


async def ticker(*purges: Purge, chores: Sequence[Chore] = ()) -> None:
    """Run the digest, the automatic declare lost, the automatic renewal and the
    patron notices once an hour, forever, then each of `purges`, then each of
    `chores`. The renewal runs before the due soon notice, which a renewed
    loan then leaves.

    **The purges and chores are handed in by `main.lifespan`, never imported here.**
    `patron_access.purge` is one, and `patron_access` imports `accounts`,
    which reaches this module through `fees` and `lending`; an import here
    closes that ring, and the process dies at import with a partially
    initialised `accounts`.

    **One process, one ticker.** The Dockerfile's CMD is a single uvicorn with
    no `--workers`, so there is exactly one of these and no double-send. That
    is the assumption that breaks first: adding `--workers 4` would give four
    tickers racing on the same rows, and the fix then is an external caller of
    `POST /api/loans/overdue/notify` rather than a lock in here.

    Its own session per tick, opened and closed. A request-scoped session is
    not available to a background task, and holding one open for the life of
    the process would pin a SQLite connection and see a stale snapshot.

    Every failure is swallowed and logged. A raise here kills the task
    silently for the life of the container, so the loop that chases overdue
    books would stop without anything in the app looking wrong.

    **The result is no longer thrown away here, and it is not read here
    either.** It used to be discarded, which is what made a broken channel
    invisible: an hourly tick stamped `notified_at` on one success, the next
    "Send now" answered `nothing_due` with an empty `senders`, and the only
    standing record of the channel that failed was a warning line in the
    container log. `run_digest` records every run itself, so this caller and
    `POST /api/loans/overdue/notify` both leave the same record rather than one
    of them racing the other to it.

    **Each chore leaves a heartbeat** (`_beat`), success or failure, so the
    statistics page can tell a ticker that stopped from one that fails (SYS3).
    A purge or a chore beats under its module's name, a `Ticker` member.

    **The automatic declare lost runs after the digest** (ticket 844), as a
    purge does, in its own session and its own try, so neither stops the
    other; it commits each loan itself (`circulation.declare_overdue_lost`).
    **In a worker thread**, since a backlog is up to `circulation.LOST_BATCH`
    declares and commits, and on the loop they would stall every request.
    **Every purge runs in a worker thread too**, for the same reason: one
    moves up to `ageing.MOVE_BATCH` copies through the harvest flush.
    """
    while True:
        await asyncio.sleep(TICK_SECONDS)
        with logs.job("notice_ticker.pass"):
            _beat(Ticker.OVERDUE.value, await _digest_once())
            _beat(Ticker.LOST.value, await asyncio.to_thread(_run_purge, circulation.declare_overdue_lost))
            _beat(Ticker.PICKUP_READY.value, await _notice_once(run_ready_notices, "ready"))
            _beat(Ticker.PICKUP_LAPSING.value, await _notice_once(run_lapsing_notices, "lapsing"))
            _beat(Ticker.AUTO_RENEWAL.value, await _notice_once(run_auto_renewals, "auto renewal"))
            _beat(Ticker.DUE_SOON.value, await _notice_once(run_due_soon_notices, "due soon"))
            _beat(Ticker.EXPIRY.value, await _notice_once(run_expiry_notices, "expiry"))
            _beat(Ticker.PRUNE.value, _prune_loan_history())
            for purge in purges:
                _beat(purge.__module__, await asyncio.to_thread(_run_purge, purge))
            for chore in chores:
                _beat(chore.__module__, await _run_chore(chore))


async def _digest_once() -> bool:
    """One digest run and then the desk line alone (`run_desk_line`) on the ticker's beat, and
    whether they succeeded.

    Swallowed and logged for the reason `ticker` gives. A cancellation is not
    an `Exception`, so stopping the task still stops it.
    """
    try:
        with SessionLocal() as db:
            await run_digest(db)
            await run_desk_line(db)
    except errors.DATABASE_ERRORS as error:
        # The type, the constraint and the frames, never the driver's
        # message, which on Postgres can quote the row: see
        # `errors.database_error_summary`.
        logger.error(
            "The overdue ticker failed a run: %s\n%s",
            errors.database_error_summary(error),
            errors.frames(error),
            extra=logs.event("overdue_digest.failed", error_type=type(error).__name__),
        )
        return False
    except Exception as error:
        logger.exception(
            "The overdue ticker failed a run",
            extra=logs.event("overdue_digest.failed", error_type=type(error).__name__),
        )
        return False
    return True


async def _notice_once(run: Callable[[Session], Awaitable[int]], name: str) -> bool:
    """One run of a patron notice on the ticker's beat, and whether it succeeded.

    **Its own session and its own try**, after the digest's, for
    `_prune_loan_history`'s reason: no chore may stop another. Swallowed and
    logged for the reason `ticker` gives.
    """
    try:
        with SessionLocal() as db:
            await run(db)
    except errors.DATABASE_ERRORS as error:
        logger.error(
            "The %s notice failed a run: %s\n%s",
            name,
            errors.database_error_summary(error),
            errors.frames(error),
            extra=logs.event("notice_run.failed", notice=name, error_type=type(error).__name__),
        )
        return False
    except Exception as error:
        logger.exception(
            "The %s notice failed a run",
            name,
            extra=logs.event("notice_run.failed", notice=name, error_type=type(error).__name__),
        )
        return False
    return True


def _beat(name: str, ok: bool) -> None:
    """Record one chore's run (`settings_store.record_beat`) in its own session.

    **Swallowed and logged**, the name lookup included: a heartbeat that raised
    would end the ticker it reports on, and a purge from a module `Ticker` has
    no member for is a missing beat, never a stopped ticker.
    """
    try:
        with SessionLocal() as db:
            settings_store.record_beat(db, Ticker(name), datetime.now(UTC).replace(tzinfo=None), ok=ok)
            db.commit()
    except errors.DATABASE_ERRORS as error:
        logger.error(
            "The heartbeat of %s was not recorded: %s\n%s",
            name,
            errors.database_error_summary(error),
            errors.frames(error),
            extra=logs.event("heartbeat.write_failed", ticker=name, error_type=type(error).__name__),
        )
    except Exception as error:
        logger.exception(
            "The heartbeat of %s was not recorded",
            name,
            extra=logs.event("heartbeat.write_failed", ticker=name, error_type=type(error).__name__),
        )


def _prune_loan_history() -> bool:
    """Delete the returned loans the retention no longer keeps, on the ticker's beat.

    **Its own session and its own try**, after the digest's: a digest that
    failed must not stop history being pruned, and a prune that failed must not
    stop the next digest. Swallowed and logged for the reason `ticker` gives.
    What may be deleted, and that nothing is until an admin applied a period,
    is `circulation.prune`'s. Whether it succeeded is the heartbeat's.
    """
    try:
        with SessionLocal() as db:
            circulation.prune(db, datetime.now(UTC).replace(tzinfo=None))
            db.commit()
    except errors.DATABASE_ERRORS as error:
        logger.error(
            "The loan history prune failed a run: %s\n%s",
            errors.database_error_summary(error),
            errors.frames(error),
            extra=logs.event("loan_history_prune.failed", error_type=type(error).__name__),
        )
        return False
    except Exception as error:
        logger.exception(
            "The loan history prune failed a run",
            extra=logs.event("loan_history_prune.failed", error_type=type(error).__name__),
        )
        return False
    return True


def _run_purge(purge: Purge) -> bool:
    """Run one purge on the ticker's beat, and say whether it succeeded.

    **Its own session and its own try**, for `_prune_loan_history`'s reason:
    no purge may stop another, the prune or the next digest. What goes is the
    purge's own.
    """
    with SessionLocal() as db:
        return run_purge(db, purge, datetime.now(UTC).replace(tzinfo=None))


def run_purge(db: Session, purge: Purge, now: datetime) -> bool:
    """Run one purge on `db` and commit it, and say whether it succeeded.

    **Never raises**: a failure is logged as the ticker logs one, by type and
    frames and never a driver's message, and left for the caller to roll
    back. The prune route runs the patron lifecycle through it after its own
    commit (ticket 875), so a lifecycle failure undoes none of the prunes.
    """
    name = f"{purge.__module__}.{purge.__qualname__}"
    try:
        purge(db, now)
        db.commit()
    except errors.DATABASE_ERRORS as error:
        return _database_failed(name, error)
    except Exception as error:
        logger.exception("The purge %s failed a run", name, extra=_purge_failed(name, error))
        return False
    return True


async def _run_chore(chore: Chore) -> bool:
    """Run one chore on the ticker's beat, awaited, and say whether it succeeded.

    Its own session and its own try, for `_run_purge`'s reason. A chore
    answering False logged its own failure, so only an exception is logged here.
    """
    name = f"{chore.__module__}.{chore.__qualname__}"
    try:
        with SessionLocal() as db:
            succeeded = await chore(db, datetime.now(UTC).replace(tzinfo=None))
            db.commit()
    except errors.DATABASE_ERRORS as error:
        return _database_failed(name, error)
    except Exception as error:
        logger.exception("The purge %s failed a run", name, extra=_purge_failed(name, error))
        return False
    return succeeded


def _database_failed(name: str, error: DBAPIError | PendingRollbackError) -> bool:
    """Log a purge or a chore a database error stopped, and answer False for its beat.

    The type, the constraint and the frames, never the driver's message, which
    on Postgres can quote the row (`errors.database_error_summary`).
    """
    logger.error(
        "The purge %s failed a run: %s\n%s",
        name,
        errors.database_error_summary(error),
        errors.frames(error),
        extra=_purge_failed(name, error),
    )
    return False


def _purge_failed(name: str, error: Exception) -> dict[str, object]:
    """The event a purge or a chore that raised is logged under."""
    return logs.event("purge.failed", purge=name, error_type=type(error).__name__)


# ── The print ticker and its outage line (ticket 825, Q123) ──

#: How often the print ticker looks, in seconds: each minute, so a batch is
#: released within a minute of falling due.
PRINT_TICK_SECONDS: Final = 60

#: How long jobs wait with no holder online before the channels hear of it (Q123).
PRINT_OUTAGE_TOLD_AFTER: Final = timedelta(minutes=15)

#: The webhook event the outage line carries, beside the digest's and the desk line's.
PRINT_OUTAGE_EVENT_NAME: Final = "print_outage"

#: What the print ticker is handed by `main.lifespan`, each called with the
#: tick's session and instant: the release of due batches, and the count of
#: items stranded with no holder online. Handed in for `ticker`'s reason, and
#: because both read the print register and the devices, which sit above this
#: module (`routers.printing.release_due`, `stranded_count`).
PrintRelease = Callable[[Session, datetime], None]
PrintStranded = Callable[[Session, datetime], int]


def print_outage_text(voice: mail_text.Voice, count: int) -> tuple[mail_text.Said, mail_text.Said]:
    """The print outage line in `voice`, subject and text: a number, never a name (Q123)."""
    text = mail_text.say(voice, "page.printOutage.text", count=count)
    return mail_text.say(voice, "page.printOutage.subject"), text


async def run_print_outage_line(db: Session, now: datetime, stranded: int) -> None:
    """Tell the staff channels once per outage that `stranded` items wait with no holder online (Q123).

    **An outage starts the first time this is handed a count above zero and
    ends the first time it is handed none**, which forgets it, so the next
    outage is news. The line goes out once the outage is
    `PRINT_OUTAGE_TOLD_AFTER` old, carrying the count alone.

    **Claimed before the send, by a conditional write** (`swap_json`): the
    ticker and the circulation prune both run this on the loop, and one landing
    while the other's send is in flight would otherwise read `told: False` and
    send again. The commit first ends a snapshot the caller's session opened
    earlier (the prune's, in `stranded_count`), which would hide the other's
    claim. **Handed back unless a channel took it** (`tell_staff`): where none
    did, and where anything after the claim raised or was cancelled, so the next
    tick sends it, as the desk line's is (`run_desk_line`). Without the hand back
    on a raise, a container stopped mid send leaves `told: True` committed and
    the staff never hear of this outage. The rollback first clears a session a
    raise left failed; the claim is already committed, so it discards no claim.
    """
    db.commit()
    record = settings_store.get_json(db, SettingKey.PRINT_OUTAGE_TOLD)
    if not stranded:
        if record:
            settings_store.set_json(db, SettingKey.PRINT_OUTAGE_TOLD, {})
        return
    since = _outage_since(record)
    if since is None:
        settings_store.set_json(db, SettingKey.PRINT_OUTAGE_TOLD, {"since": now.isoformat(), "told": False})
        return
    if record.get("told") is True or now - since < PRINT_OUTAGE_TOLD_AFTER:
        return
    claimed = {"since": record["since"], "told": True}
    if not settings_store.swap_json(db, SettingKey.PRINT_OUTAGE_TOLD, record, claimed):
        return
    took = False
    try:
        subject, text = print_outage_text(mail_text.voice(db), stranded)
        took = await tell_staff(db, subject, text, event=PRINT_OUTAGE_EVENT_NAME, data={"waiting": stranded})
    finally:
        if not took:
            db.rollback()
            settings_store.swap_json(db, SettingKey.PRINT_OUTAGE_TOLD, claimed, record)


def _outage_since(record: dict[str, Any]) -> datetime | None:
    """When the outage `record` holds began, or None where it holds none a reader can trust."""
    try:
        return datetime.fromisoformat(record["since"])
    except KeyError, TypeError, ValueError:
        return None


async def print_ticker(release: PrintRelease, stranded: PrintStranded) -> None:
    """Release due print batches and tell of an outage each minute, forever.

    Beside the overdue ticker rather than on its hourly beat, since a slip
    asked for now should print within a minute. Started by `main.lifespan`
    under the same switch and for `ticker`'s reasons: one process, its own
    session per tick, and every failure swallowed and logged (`run_print_pass`).
    Where the switch is off, the cron deployment's prune runs the same pass
    (`routers.loans.prune_loans`).
    """
    while True:
        await asyncio.sleep(PRINT_TICK_SECONDS)
        with logs.job("print_ticker.pass"), SessionLocal() as db:
            await run_print_pass(db, datetime.now(UTC).replace(tzinfo=None), release, stranded)


async def run_print_pass(db: Session, at: datetime, release: PrintRelease, stranded: PrintStranded) -> None:
    """Release the print batches due at `at`, then tell of an outage. Never raises.

    Run each minute by `print_ticker` and on each circulation prune
    (`routers.loans.prune_loans`), which can race it: SQLite answers the later
    writer `SQLITE_BUSY_SNAPSHOT`, which the busy timeout does not retry. **Every
    failure is swallowed and logged**: on the ticker a raise ends the task
    silently for the life of the container, and on the prune, which has
    committed its own work by then, it answers 500 for a pass that mostly
    worked. The next pass releases what this one did not.
    """
    try:
        release(db, at)
        await run_print_outage_line(db, at, stranded(db, at))
    except Exception as error:
        db.rollback()
        logger.exception(
            "A print pass failed", extra=logs.event("print_ticker.failed", error_type=type(error).__name__)
        )
