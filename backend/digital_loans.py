"""Loans of the files library mode lends: borrowing one, giving it back early,
and its end.

**A loan ends by itself.** Active is "not returned and not yet at `ends_at`",
read against the caller's clock by `active` and `status`, so an expired loan
frees its place the instant it ends and nothing has to run to expire it. Early
return stamps `given_back_at`; no fee, renewal or overdue reminder applies, since
a file makes no trip back (owner, Q152). The one notice is `ends_soon`, shown
to the borrower in the app.

**How many may borrow at once is the file's rights basis**
(`digital_copies.concurrency`, owner Q151), and the count is held against
concurrent borrowers: `borrow` takes `database.hold_book_ceilings` on the Book,
inserts, then counts, the order `file_references` gives its ceiling. Counted
before the insert, two members racing for the last copy each read a free one.

**A loan's file goes out through one link** (owner, Q150 and Q152): signed
with `SECRET_KEY`, open for `LINK_LIFETIME` from the borrow and
`LINK_DOWNLOADS` downloads, and only to the borrower's own session, so a
forwarded link opens nothing. Each download is counted by one conditional
`UPDATE` whose row lock serialises two requests for the last one, and the file
is marked on the way out (`marking.py`). A file that cannot be marked is not
lent at all, rather than served unmarked.

**Each event is counted in its transaction** (`tallies`, design 4.10): a
loan, an early end, a download and a borrow refused with every place taken.
A loan that runs out writes nothing, so `analytics` reads those from the loans
kept. The loans are pruned with the desk's (`prune_ended_before`); the counts
are kept.

**Library mode only** (owner, Q148), which the router enforces; household mode
keeps `models.AccessRequest`. Every Book this module is handed was resolved
through the Shelf by its caller, and every loan it lists is rooted at the Shelf.

**`trash` and `restore` live here too, as the one writer of `deleted_at`**: the
soft delete of every Book (delete, bulk delete, an import undone, a record set
load's withdrawal) and its inverse. They sit here because ending a file loan is
the one rule a trash carries beyond the counts, and because a module below the
routers must reach them: `importing.SetImport` cannot import a router. Look here,
not in `routers/books.py`, for who stamps a deletion.
"""

import base64
import hashlib
import hmac
import logging
from collections import Counter
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Any, Final, NamedTuple, cast

from sqlalchemy import ColumnElement, CursorResult, and_, func, or_, update
from sqlalchemy.orm import Query, Session, joinedload

import digital_copies
import lending
import logs
import mail_text
import mailer
import marking
import settings_store
import tallies
from config import secret_key
from database import hold_book_ceilings, log_on_commit
from enums import DigitalLoanStatus, OwnershipStatus, SettingKey
from errors import MetAnotherChange
from models import DIGITAL_LOAN_MARK_LENGTH, LOAN_PERIOD_MAX_DAYS, Book, DigitalLoan, User
from shelf import Shelf

#: How close to its end a loan is called ending soon: a day, the one notice a
#: file loan carries (research section 5, "ends tomorrow").
ENDS_SOON: Final = timedelta(days=1)

#: How long a loan's download link stays open from the borrow, and how many
#: downloads it gives (owner, Q152). Never past the loan's own end.
LINK_LIFETIME: Final = timedelta(hours=48)
LINK_DOWNLOADS: Final = 3

#: The mark a borrow checks the file with on trial, before the loan and its own
#: mark exist: the same length, so an EPUB's trial plans what a download will.
_TRIAL_MARK: Final = "0" * DIGITAL_LOAN_MARK_LENGTH

#: The page a mailed link opens: the Book's own, where the signed in borrower
#: downloads. The download route takes a session, which a mail client has not.
BOOK_PATH: Final = "/book"

logger = logging.getLogger("endpaper.digital_loans")


class Refusal(StrEnum):
    """Why a borrow was refused: the `detail.code` the client words."""

    #: No file recorded, or a file with no rights basis.
    NOT_LENDABLE = "not_lendable"
    WITHDRAWN = "withdrawn"
    LOST = "lost"
    #: A vendor's licensed ebook (`OwnershipStatus.LICENSED`, ticket 896),
    #: read at the vendor's link and never lent, whatever file it carries.
    LICENSED = "licensed"
    RESTRICTED = "restricted"
    #: A reading room copy is lent for the day inside the building, which no
    #: file lent away can be (owner, Q195 of ticket 848).
    READING_ROOM = "reading_room"
    ALREADY_BORROWED = "already_borrowed"
    ALL_COPIES_OUT = "all_copies_out"
    #: A file `marking` cannot mark: encrypted, malformed or past its bounds.
    CANNOT_BE_MARKED = "cannot_be_marked"


#: What a copy off the shelf is refused a file loan with, as `routers/loans.py`
#: refuses a physical one.
_OFF_THE_SHELF: Final = {
    OwnershipStatus.WITHDRAWN: Refusal.WITHDRAWN,
    OwnershipStatus.LOST: Refusal.LOST,
    OwnershipStatus.LICENSED: Refusal.LICENSED,
}


class Refused(Exception):
    """A borrow this module would not make, and which `Refusal` says why."""

    def __init__(self, reason: Refusal) -> None:
        super().__init__(reason.value)
        self.reason = reason


class Undelivered(StrEnum):
    """Why a download was refused: the `detail.code` the client words."""

    LOAN_ENDED = "loan_ended"
    LINK_EXPIRED = "link_expired"
    DOWNLOADS_USED = "downloads_used"
    NO_FILE = "file_unavailable"
    CANNOT_BE_MARKED = "cannot_be_marked"


class NotDelivered(Exception):
    """A download this module would not serve, and which `Undelivered` says why."""

    def __init__(self, reason: Undelivered) -> None:
        super().__init__(reason.value)
        self.reason = reason


class AlreadyEnded(Exception):
    """A return of a loan that was returned or has run out."""


def period_days(db: Session) -> int:
    """How many days a new loan of a file runs, clamped to the desk's bound."""
    return settings_store.get_int(db, SettingKey.DIGITAL_LOAN_DAYS, minimum=1, maximum=LOAN_PERIOD_MAX_DAYS)


def set_period_days(db: Session, days: int) -> None:
    """Set the loan period for new loans; a running loan keeps its end. Uncommitted."""
    settings_store.set_value(db, SettingKey.DIGITAL_LOAN_DAYS, str(days))


def active(now: datetime) -> ColumnElement[bool]:
    """The loans that hold a place at `now`: not returned, not yet ended."""
    return and_(DigitalLoan.given_back_at.is_(None), DigitalLoan.ends_at > now)


def status(loan: DigitalLoan, now: datetime) -> DigitalLoanStatus:
    """Where this loan stands at `now`; `active`'s rule, for one row in hand."""
    if loan.given_back_at is not None:
        return DigitalLoanStatus.RETURNED
    if loan.ends_at <= now:
        return DigitalLoanStatus.EXPIRED
    return DigitalLoanStatus.ACTIVE


def ends_soon(loan: DigitalLoan, now: datetime) -> bool:
    """Whether this active loan ends within `ENDS_SOON` of `now`."""
    return status(loan, now) is DigitalLoanStatus.ACTIVE and loan.ends_at - now <= ENDS_SOON


def borrow(db: Session, book: Book, member: User, now: datetime) -> DigitalLoan:
    """Lend `book`'s file to `member` from `now` for `period_days`. Flushed, uncommitted.

    `Refused` where the file is not lendable, the copy is withdrawn or on a
    restricted shelf, the member already holds an active loan of it, or every
    place its rights basis allows is taken; the transaction is rolled back
    first. `errors.MetAnotherChange` where a merge deleted the Book while this
    waited for it. **The counts follow the insert under the Book's hold**, which
    is what keeps two concurrent borrowers inside the limit (module docstring).
    """
    _refuse_unlendable(book)
    _refuse_unmarkable(book)
    if not hold_book_ceilings(db, book.id):
        raise MetAnotherChange
    loan = DigitalLoan(
        book_id=book.id,
        borrower_user_id=member.id,
        started_at=now,
        ends_at=now + timedelta(days=period_days(db)),
    )
    db.add(loan)
    db.flush()
    _refuse_past_the_limits(db, book, member, now)
    tallies.count_copy(db, tallies.Measure.FILE_LENT, book, now, detail=_basis_of(book))
    log_on_commit(db, logger, "Lent a file", "digital_loan.created", digital_loan_id=loan.id, book_id=book.id)
    return loan


def _refuse_unlendable(book: Book) -> None:
    """`Refused` for a copy no loan of its file may be made of, whoever asks."""
    copy = book.digital_copy
    if copy is None or not digital_copies.is_lendable(copy):
        raise Refused(Refusal.NOT_LENDABLE)
    # The two refusals every lending door makes of a physical copy too
    # (`routers/loans.py`): off the shelf, or on the library's own shelf.
    # Licensed by name rather than left to the set Book carrying no file, so
    # this door holds whatever order the loading of ticket 896 lands in.
    off_the_shelf = _OFF_THE_SHELF.get(book.ownership)
    if off_the_shelf is not None:
        raise Refused(off_the_shelf)
    _refuse_the_shelf(book)


def _refuse_the_shelf(book: Book) -> None:
    """`Refused` for a copy whose shelf no file loan may leave: the library's
    own, or a reading room, whose copies are read inside the building by
    every door (`lending.is_reading_room`)."""
    if lending.is_restricted(book):
        raise Refused(Refusal.RESTRICTED)
    if lending.is_reading_room(book):
        raise Refused(Refusal.READING_ROOM)


def _refuse_unmarkable(book: Book) -> None:
    """`Refused` for a file `marking` could not mark, so nobody holds a loan of it
    that could never be delivered. The caller checked the copy exists.

    **The file itself is checked on trial** (`marking.check`, never a whole
    rewrite, since a refused borrow counts nothing), so an encrypted, malformed
    or oversized one is refused here rather than at its first download. A file the
    store does not hold is left to the download, which answers
    `file_unavailable`: the store is a folder other programs write, and the
    file may arrive before then.
    """
    copy = book.digital_copy
    if copy is None:
        return
    if not marking.markable(copy.store_path):
        raise Refused(Refusal.CANNOT_BE_MARKED)
    try:
        path = digital_copies.resolve(copy.store_path)
    except digital_copies.Refused:
        return
    try:
        marking.check(path, _TRIAL_MARK, visible=digital_copies.may_adapt(copy))
    except marking.Unmarkable:
        raise Refused(Refusal.CANNOT_BE_MARKED) from None


def _refuse_past_the_limits(db: Session, book: Book, member: User, now: datetime) -> None:
    """Roll back and refuse where the loan just flushed is one too many."""
    # The entity is named in the reading call itself rather than through a local, so the
    # Shelf guard's parameterised pass (`tests/test_shelf.py`) still sees what this reads.
    held = db.query(func.count(DigitalLoan.id)).filter(DigitalLoan.book_id == book.id, active(now))
    if held.filter(DigitalLoan.borrower_user_id == member.id).scalar() > 1:
        db.rollback()
        raise Refused(Refusal.ALREADY_BORROWED)
    limit = None if book.digital_copy is None else digital_copies.concurrency(book.digital_copy)
    if limit is not None and held.scalar() > limit:
        db.rollback()
        _count_the_turnaway(db, book, now)
        raise Refused(Refusal.ALL_COPIES_OUT)


def _count_the_turnaway(db: Session, book: Book, now: datetime) -> None:
    """Count a borrow refused with every place taken (design DIG2). Commits.

    **After the rollback, in a commit of its own**, `lending.count_refusal`'s
    reason: the refusal writes nothing else, and the route raises next, so the
    count would be thrown away with its session. `tallies.counted`, so a busy
    writer drops the count rather than turning the 409 into a 500.
    """
    basis = _basis_of(book)
    turned_away = tallies.Measure.FILE_TURNAWAY
    tallies.counted(db, lambda: tallies.count_copy(db, turned_away, book, now, detail=basis))


def _basis_of(book: Book) -> str:
    """The rights basis `book`'s file is lent on, as a tally's detail; empty for none."""
    copy = book.digital_copy
    basis = None if copy is None else copy.rights_basis
    return tallies.NONE_CODE if basis is None else str(basis)


def give_back(db: Session, loan: DigitalLoan, now: datetime) -> None:
    """End this loan early, at `now`, and count it. `AlreadyEnded` where it is not active.

    **One conditional `UPDATE`, never a check on the row in hand**: a second
    return in flight, or the hourly LCP poll ending the loan while its licence
    is revoked, read the same row as active, and each would count the end again.
    """
    ended = (
        db.query(DigitalLoan)
        .filter(DigitalLoan.id == loan.id, active(now))
        .update({DigitalLoan.given_back_at: now}, synchronize_session="fetch")
    )
    if not ended:
        raise AlreadyEnded
    tallies.count_copy(
        db, tallies.Measure.FILE_GIVEN_BACK, loan.book, now, detail=tallies.FileEnd.RETURNED.value
    )
    log_on_commit(
        db,
        logger,
        "Gave back a file",
        "digital_loan.given_back",
        digital_loan_id=loan.id,
        book_id=loan.book_id,
    )


def end_all(db: Session, book: Book, now: datetime) -> None:
    """End every active loan of this Book's file at `now`, and count them. Uncommitted.

    For a Book going to the trash, and a file withdrawn or left with no rights
    basis. Left active, such a loan still holds a place, a trashed Book's loan
    cannot be given back (its Book is 404) and comes back active on a restore,
    and a member is told they hold a file that is no longer lent. The caller
    resolved the Book through the Shelf.
    """
    end_every(db, [book], now)


def trash(db: Session, books: Sequence[Book]) -> list[Book]:
    """Stamp the deletion of each of `books` not out, and end any loan of its
    file. Answers the copies left where they were because they are out.

    **A copy that is out is never trashed** (owner, Q229): lent, or put aside
    for a reader by a live pickup, which is out too (Q100), so a patron's
    request is never cancelled by a bulk delete nobody aimed at it. The rule is here
    because this is the one writer of `deleted_at`: a caller cannot skip it,
    only choose how to say so (`routers.books.delete_book` with a 409, its bulk delete by
    counting it unchanged). A trashed Book leaves the loans list and
    `PUT /api/loans/{id}/return` 404s on it, so an open loan left on it could
    never come back, and closing it would return the patron's copy unseen and
    uncharged. One `lending.unavailable_on` for the whole selection.

    **Here rather than in `routers/books.py`**, so a record set load withdraws through it
    (`importing.SetImport`): no router imports another, and a module below the routers
    cannot reach one. Here because ending the file loan is the one rule of its own a
    trash carries beyond the counts.

    **Does not commit.** The caller does, once. Committing here made a bulk
    delete of 500 books 1001 statements and 2.08 seconds, because each commit
    expires the session and forces the next book to be re-selected, and it made
    the operation non-atomic: a crash halfway left half the selection deleted.
    """
    now = datetime.now(UTC).replace(tzinfo=None)
    out = lending.unavailable_on(db, [book.id for book in books], now)
    stamped = [book for book in books if book.id not in out and book.deleted_at is None]
    for book in stamped:
        book.deleted_at = now
    # Counted and ended for the whole selection at once, never a Book at a
    # time: an import undone hands this a whole file's worth, and each count
    # or UPDATE flushes the session (`tallies.count_trashed`).
    tallies.count_trashed(db, stamped, now)
    # A loan of its file ends: left running, it could not be given back, and a
    # restore would bring it back active. Ending one charges nothing.
    end_every(db, stamped, now)
    return [book for book in books if book.id in out]


def restore(db: Session, book: Book) -> None:
    """Put a trashed Book back on the shelf, counted. Does not commit.

    `trash`'s inverse, beside it so a rule a restore gains reaches both callers:
    `POST /api/books/{id}/restore` and a record set load re-sending a withdrawn
    record (`importing.SetImport`). A loan of its file ended at the trash and stays
    ended.
    """
    trashed_at, book.deleted_at = book.deleted_at, None
    tallies.count_restored(db, book, trashed_at, datetime.now(UTC).replace(tzinfo=None))


def end_every(db: Session, books: Sequence[Book], now: datetime) -> None:
    """`end_all` for many Books in one UPDATE. Uncommitted.

    One statement rather than one a Book because an import undone trashes up
    to a whole file's worth of Books in one request, and each UPDATE flushes
    the session first. The count stays per Book, from the rows the UPDATE
    returns. The caller resolved every Book through the Shelf: the UPDATE
    reads ids only and checks no viewer.
    """
    by_id = {book.id: book for book in books}
    if not by_id:
        return
    ended = Counter(
        db.execute(
            update(DigitalLoan)
            .where(DigitalLoan.book_id.in_(by_id), active(now))
            .values(given_back_at=now)
            .returning(DigitalLoan.book_id),
            execution_options={"synchronize_session": "fetch"},
        ).scalars()
    )
    detail = tallies.FileEnd.WITHDRAWN.value
    for book_id, count in ended.items():
        tallies.count_copy(db, tallies.Measure.FILE_GIVEN_BACK, by_id[book_id], now, detail=detail, by=count)


def _ended_before(cutoff: datetime) -> ColumnElement[bool]:
    """The loans that ended before `cutoff`: given back, or run out.

    Either clause alone would miss half: a loan given back early ends before
    its `ends_at`, and a loan that ran out has no `given_back_at`. An active
    loan meets neither while `cutoff` is not after now.
    """
    return or_(DigitalLoan.given_back_at < cutoff, DigitalLoan.ends_at < cutoff)


def count_ended_before(db: Session, cutoff: datetime) -> int:
    """How many loans `prune_ended_before` would delete at this cutoff."""
    return db.query(func.count(DigitalLoan.id)).filter(_ended_before(cutoff)).scalar() or 0


def prune_ended_before(db: Session, cutoff: datetime) -> int:
    """Delete every loan that ended before `cutoff`, and say how many. Uncommitted.

    **Every loan in the library, with no viewer**: the loan history retention
    (`circulation.prune`) is a rule about the table, the one the desk's loans
    keep, so a member's file loans are not kept longer than their paper ones.
    Nothing is counted here: `tallies` counted each loan at its events.
    """
    return db.query(DigitalLoan).filter(_ended_before(cutoff)).delete(synchronize_session=False)


def held_by(db: Session, member_id: int) -> Query[DigitalLoan]:
    """The loans `member_id` holds, on Books they may still see."""
    return _rooted(db, member_id).filter(DigitalLoan.borrower_user_id == member_id)


def seen_by_staff(db: Session, admin_id: int) -> Query[DigitalLoan]:
    """Every member's loans on Books `admin_id` may see. The caller checked the role."""
    return _rooted(db, admin_id)


def _rooted(db: Session, viewer_id: int) -> Query[DigitalLoan]:
    """Loans joined outward from the viewer's Shelf, so another member's
    private Book's loans are not among them."""
    return Shelf.seen_by(db, viewer_id).select(DigitalLoan).join(DigitalLoan, DigitalLoan.book_id == Book.id)


def page(
    query: Query[DigitalLoan], now: datetime, *, active_only: bool, offset: int, limit: int
) -> tuple[list[DigitalLoan], int]:
    """One page of `query`, newest first, and the total."""
    if active_only:
        query = query.filter(active(now))
    total = query.count()
    loading: tuple[Any, ...] = (joinedload(DigitalLoan.book), joinedload(DigitalLoan.borrower))
    rows = (
        query.options(*loading)
        .order_by(DigitalLoan.started_at.desc(), DigitalLoan.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return rows, total


def link_ends_at(loan: DigitalLoan) -> datetime:
    """When this loan's download link closes: `LINK_LIFETIME` after the borrow, or the loan's end."""
    return min(loan.started_at + LINK_LIFETIME, loan.ends_at)


def downloads_left(loan: DigitalLoan, now: datetime) -> int:
    """How many downloads this loan's link still gives at `now`; 0 once it is closed."""
    if status(loan, now) is not DigitalLoanStatus.ACTIVE or link_ends_at(loan) <= now:
        return 0
    return max(LINK_DOWNLOADS - loan.downloads, 0)


def link_token(loan: DigitalLoan) -> str:
    """The signed token in this loan's download link: the loan's id and its signature.

    Derived, never stored, so the app shows the same link on every read. It
    carries no expiry of its own: the row's dates and count are what close it.
    """
    return f"{loan.id}.{_signature(loan.id, loan.mark)}"


def loan_id_in(token: str) -> int | None:
    """The loan id a token names, or None for one that is not shaped like a token.

    Not a check of the signature: `deliver` makes that against the row.
    """
    head, dot, _ = token.partition(".")
    # `isdigit` alone is true of `²` and of other scripts' digits, which `int`
    # then refuses or reads as a loan id: a 500 from a URL.
    if dot and head.isascii() and head.isdigit() and len(head) <= 18:
        return int(head)
    return None


def _signature(loan_id: int, mark: str) -> str:
    digest = hmac.new(secret_key().encode(), f"digital-loan-link:{loan_id}:{mark}".encode(), hashlib.sha256)
    return base64.urlsafe_b64encode(digest.digest()[:18]).decode()


class Delivery(NamedTuple):
    """A marked file on its way out."""

    #: Named by the mark, which the file carries anyway, never the loan id: a
    #: shared copy would otherwise disclose how many loans the library made.
    name: str
    media_type: str
    chunks: Iterator[bytes]


def deliver(db: Session, loan: DigitalLoan, token: str, now: datetime) -> Delivery:
    """Count one download of this loan's file and return the marked file.

    The caller found `loan` among the ones it holds (`held_by`), so the Book is
    on the borrower's Shelf, and commits the count before streaming.
    `NotDelivered` for a token not signed for this loan (as `LOAN_ENDED`, so
    a forged link learns nothing), an ended loan, a closed link, a file gone
    from the store, and a file that cannot be marked; nothing is counted then.
    """
    # Bytes, not `str`: `compare_digest` raises on a non ASCII `str`.
    if not hmac.compare_digest(token.encode(), link_token(loan).encode()):
        raise NotDelivered(Undelivered.LOAN_ENDED)
    _refuse_closed(loan, now)
    copy = loan.book.digital_copy
    if copy is None:
        raise NotDelivered(Undelivered.LOAN_ENDED)
    try:
        path = digital_copies.resolve(copy.store_path)
        visible = digital_copies.may_adapt(copy)
        marking.check(path, loan.mark, visible=visible)
    except digital_copies.Refused:
        raise NotDelivered(Undelivered.NO_FILE) from None
    except marking.Unmarkable:
        raise NotDelivered(Undelivered.CANNOT_BE_MARKED) from None
    if not take_download(db, loan.id, loan.borrower_user_id, now):
        db.rollback()
        raise NotDelivered(Undelivered.DOWNLOADS_USED)
    # Before the marking, whose refusal rolls back: the count goes with the download it counts.
    tallies.count_copy(db, tallies.Measure.FILE_DOWNLOAD, loan.book, now)
    suffix = PurePosixPath(copy.store_path).suffix.lower()
    chunks = _marked(db, path, loan.mark, visible=visible)
    return Delivery(f"loan-{loan.mark}{suffix}", marking.media_type(copy.store_path), chunks)


def _marked(db: Session, path: Path, mark: str, *, visible: bool) -> Iterator[bytes]:
    """`marking.stream`, with the count taken back where it refuses.

    A PDF is marked before the stream is returned, so a file changed in the
    store since `check` is refused here, before the caller commits the count.
    """
    try:
        return marking.stream(path, mark, visible=visible)
    except marking.Unmarkable:
        db.rollback()
        raise NotDelivered(Undelivered.CANNOT_BE_MARKED) from None


def _refuse_closed(loan: DigitalLoan, now: datetime) -> None:
    """`NotDelivered` for a loan whose link no longer opens, saying why."""
    if status(loan, now) is not DigitalLoanStatus.ACTIVE:
        raise NotDelivered(Undelivered.LOAN_ENDED)
    if link_ends_at(loan) <= now:
        raise NotDelivered(Undelivered.LINK_EXPIRED)
    if loan.downloads >= LINK_DOWNLOADS:
        raise NotDelivered(Undelivered.DOWNLOADS_USED)


def take_download(db: Session, loan_id: int, borrower_id: int, now: datetime) -> bool:
    """Count one download where the link is still open; whether one was counted. Uncommitted.

    **One conditional `UPDATE`, never a read then a write.** The row lock it
    takes holds a second request for the last download until the first
    commits, and Postgres then re-reads the condition against the committed
    count, so two requests cannot both take it; SQLite serialises the writes
    outright. A read then a write lets both read two and both write three.
    """
    taken = db.execute(
        update(DigitalLoan)
        .where(
            DigitalLoan.id == loan_id,
            DigitalLoan.borrower_user_id == borrower_id,
            DigitalLoan.downloads < LINK_DOWNLOADS,
            DigitalLoan.started_at > now - LINK_LIFETIME,
            active(now),
        )
        .values(downloads=DigitalLoan.downloads + 1)
        .execution_options(synchronize_session=False)
    )
    return cast(CursorResult[Any], taken).rowcount == 1


def link_mail(
    db: Session, loan: DigitalLoan
) -> tuple[mailer.MailConfig, mail_text.Said, mail_text.Said] | None:
    """The mail that tells the borrower where to download, or None where none can go.

    None without a verified address on the account, the library's web address,
    or a mail server. **It carries the Book's page and never the file or the
    token**: the download takes the borrower's session, and a mailbox keeps
    whatever it is sent. The subject names no title, as `mailer._build` says.
    """
    member = loan.borrower
    address = settings_store.get_raw(db, SettingKey.LIBRARY_WEB_ADDRESS).strip()
    if not member.email or member.email_verified_at is None or not address:
        return None
    try:
        config = mailer.checked_config(db, recipients=(member.email,))
    except mailer.MailRefused as refusal:
        logger.info(
            "No file loan mail for loan id %d: %s",
            loan.id,
            refusal,
            extra=logs.event("file_loan_mail.skipped", loan_id=loan.id),
        )
        return None
    subject, body = link_mail_text(
        mail_text.voice(db),
        title=mail_text.datum(loan.book.title),
        until=loan.ends_at,
        link=mail_text.link(f"{address}{BOOK_PATH}/{loan.book_id}"),
        ends=link_ends_at(loan),
    )
    return config, subject, body


def link_mail_text(
    voice: mail_text.Voice, *, title: mail_text.Datum, until: datetime, link: mail_text.Link, ends: datetime
) -> tuple[mail_text.Said, mail_text.Said]:
    """The file loan mail's subject and body in `voice`, from plain values.

    `until` and `ends` are UTC, the loan's end and the link's. The link's hour
    is named with the zone, since the borrower reads it wherever they are.
    """
    body = mail_text.say(
        voice,
        "fileLoan.body",
        title=title,
        until=mail_text.long_date(voice, until.date()),
        link=link,
        downloads=LINK_DOWNLOADS,
        ends=mail_text.say(
            voice,
            "fileLoan.ends",
            date=mail_text.long_date(voice, ends.date()),
            time=mail_text.short_time(voice, ends),
        ),
    )
    closed = mail_text.lines([body, *mail_text.closing(voice, "fileLoan")])
    return mail_text.say(voice, "fileLoan.subject"), closed
