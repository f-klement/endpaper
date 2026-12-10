"""A Readium LCP licence per loan, and the passphrase a member's licences open with.

**Experimental: verified against the test profile only.** A loan of a file
linked to LCP content (`digital_copies.link_lcp`) gets one licence from the
library's License Server, asked through `lcp.Client` and kept on the loan, so a
second fetch serves the same document and asks the server nothing.

**How many may borrow at once is the loan's rule, not the licence's**
(`digital_loans.borrow`, owner Q151). One licence per loan, so the licences out
never pass the loans the limit admitted. The licence is issued at its first
fetch rather than at the borrow, so every door that lends gets one and no
server is asked inside the borrow's hold on the Book. **Two fetches of one loan
racing** each get a licence from the server; one conditional `UPDATE` keeps the
first stored, and the other is revoked, or kept for the poll to revoke where
that fails, and answered with the stored one.

**The licence names the member by `users.lcp_member_id`**, drawn at random when
the member first sets a passphrase, so it is never an account id, a card number
or anything else the server could tie to a person. Its user key is the digest
the member's passphrase left (owner, Q166); the passphrase itself is never
stored. Neither the digest, the member id nor a licence reaches a log line.

**A licence ends with its loan, and file loans do not renew** (owner, Q295).
An early return revokes the licence first and leaves the loan open where the
revoke fails (`withdraw`), and the hourly `poll` revokes any licence still
open after its loan ended and ends a loan whose licence was given up at the
server. The admin turns renewal off at the License Status Server.
"""

import hashlib
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from enum import StrEnum
from functools import partial
from typing import Any, Final, cast

from sqlalchemy import CursorResult, Select, select, update
from sqlalchemy.orm import Session

import digital_loans
import lcp
import logs
import tallies
from database import log_on_commit
from enums import DigitalLoanStatus
from models import LCP_LICENCE_ID_MAX, DigitalLoan, LcpSurplusLicence, User

logger = logging.getLogger("endpaper.lcp_licences")


class Refusal(StrEnum):
    """Why no licence was served: the `detail.code` the client words."""

    LOAN_ENDED = "loan_ended"
    NO_PASSPHRASE = "no_lcp_passphrase"  # noqa: S105  a refusal code, not a secret
    NO_CONTENT = "no_lcp_content"  # answered as a file never linked, with no code


class Refused(Exception):
    """A licence this module would not serve, and which `Refusal` says why."""

    def __init__(self, reason: Refusal) -> None:
        super().__init__(reason.value)
        self.reason = reason


def user_key(passphrase: str) -> str:
    """The basic profile's user key for `passphrase`: its SHA 256, in hex."""
    return hashlib.sha256(passphrase.encode()).hexdigest()


def set_passphrase(db: Session, member: User, passphrase: str, hint: str) -> None:
    """Store `member`'s LCP passphrase as its digest, with its hint. Uncommitted.

    The member's opaque id is drawn the first time and kept after, so every
    licence names the member by one id. A licence already issued keeps the
    passphrase it was issued under.
    """
    member.lcp_passphrase_digest = user_key(passphrase)
    member.lcp_passphrase_hint = hint
    if member.lcp_member_id is None:
        member.lcp_member_id = str(uuid.uuid4())
    log_on_commit(db, logger, "Set an LCP passphrase", "lcp_passphrase.set", user_id=member.id)


def content_of(loan: DigitalLoan) -> str | None:
    """The LCP content this loan's file is linked to, or None where it has none."""
    copy = loan.book.digital_copy
    return None if copy is None else copy.lcp_content_id


async def licence(db: Session, client: lcp.Client, loan: DigitalLoan, now: datetime) -> str:
    """This loan's licence document, issued at the first call. Committed where issued.

    The caller found `loan` among the ones its borrower holds (`digital_loans.held_by`)
    and checked `content_of` names content. `Refused` for a loan no longer active
    and a borrower with no passphrase; `lcp.LcpError` where the server could not
    issue one, nothing stored then.
    """
    if digital_loans.status(loan, now) is not DigitalLoanStatus.ACTIVE:
        raise Refused(Refusal.LOAN_ENDED)
    if loan.lcp_licence is not None:
        return loan.lcp_licence
    loan_id = loan.id
    issued = await client.issue(_request(loan))
    document = await _storable(client, loan_id, issued)
    if _claimed(db, loan, issued.id, document, now):
        tallies.count_copy(db, tallies.Measure.LCP_ISSUED, loan.book, now)
        log_on_commit(
            db,
            logger,
            "Issued an LCP licence",
            "lcp_licence.issued",
            digital_loan_id=loan.id,
            book_id=loan.book_id,
        )
        db.commit()
        return document
    db.rollback()
    if not await _withdraw(client, loan_id, issued.id):
        _keep_surplus(db, loan_id, issued.id)
    return _kept(db, loan)


def _request(loan: DigitalLoan) -> lcp.LicenceRequest:
    """What the License Server is asked for this loan.

    `Refused` where the file is linked to no content, which the caller checked
    and an admin may have undone since, and where the borrower set no passphrase.
    """
    member = loan.borrower
    digest, hint, member_id = member.lcp_passphrase_digest, member.lcp_passphrase_hint, member.lcp_member_id
    content = content_of(loan)
    if content is None:
        raise Refused(Refusal.NO_CONTENT)
    if digest is None or hint is None or member_id is None:
        raise Refused(Refusal.NO_PASSPHRASE)
    # `ends_at` is naive UTC; the licence ends at the loan's own instant.
    end = loan.ends_at.replace(tzinfo=UTC)
    return lcp.LicenceRequest(
        content_id=content, member=member_id, passphrase_hash=digest, hint=hint, end=end
    )


async def _storable(client: lcp.Client, loan_id: int, issued: lcp.Licence) -> str:
    """`_document`, with a licence it refuses revoked before the refusal is raised.

    Without the revoke nothing is stored, so every retry would issue another
    licence the server keeps, against one licence per loan (Q151).
    """
    try:
        return _document(issued)
    except lcp.Unexpected:
        # Not kept for the poll where the revoke fails: the refusal may be an id
        # too long for any row. The log line carries it for the admin.
        await _withdraw(client, loan_id, issued.id)
        raise


def _document(issued: lcp.Licence) -> str:
    """The licence as the loan stores it. `lcp.Unexpected` for one it cannot store."""
    if len(issued.id) > LCP_LICENCE_ID_MAX:
        raise lcp.Unexpected("a licence id longer than a loan stores")
    try:
        return issued.document.decode()
    except UnicodeDecodeError:
        raise lcp.Unexpected("a licence that is not UTF 8") from None


def _claimed(db: Session, loan: DigitalLoan, licence_id: str, document: str, now: datetime) -> bool:
    """Store the licence where the loan holds none and is still active; whether it was stored.

    **One conditional `UPDATE`, never a read then a write**, for
    `digital_loans.take_download`'s reason: its row lock holds a second
    fetch until the first commits, and the condition is read again then.
    """
    taken = db.execute(
        update(DigitalLoan)
        .where(DigitalLoan.id == loan.id, DigitalLoan.lcp_licence_id.is_(None), digital_loans.active(now))
        .values(lcp_licence_id=licence_id, lcp_licence=document)
        .execution_options(synchronize_session=False)
    )
    return cast(CursorResult[Any], taken).rowcount == 1


async def _withdraw(client: lcp.Client, loan_id: int, licence_id: str) -> bool:
    """Revoke a licence this loan did not keep, so the server holds one per loan; whether it was.

    A failure is logged and not raised, so the borrower is served the kept
    licence either way. Nobody was served the surplus; the log line carries
    its id, so an admin can revoke it at the server too.
    """
    try:
        await _revoked(client, licence_id)
    except lcp.LcpError:
        logger.warning(
            "Could not revoke a surplus LCP licence",
            extra=logs.event("lcp_licence.surplus_kept", digital_loan_id=loan_id, lcp_licence_id=licence_id),
        )
        return False
    return True


def _keep_surplus(db: Session, loan_id: int, licence_id: str) -> None:
    """Keep a surplus licence whose revoke failed, for the poll to revoke. Committed."""
    db.add(LcpSurplusLicence(digital_loan_id=loan_id, licence_id=licence_id))
    db.commit()


def _kept(db: Session, loan: DigitalLoan) -> str:
    """The licence another fetch stored for this loan; `Refused` where the loan ended instead."""
    db.refresh(loan)
    if loan.lcp_licence is None:
        raise Refused(Refusal.LOAN_ENDED)
    return loan.lcp_licence


async def _revoked(client: lcp.Client, licence_id: str) -> str:
    """Revoke a licence, and say how it closed: by this revoke, unknown, or as the server left it.

    **A revoke the server refuses is settled by reading the status.** The
    server may refuse to revoke a licence already returned, revoked or
    cancelled, and without the read an early return would answer 502 until the
    poll, and the poll would retry it every hour. A licence that still opens
    its file raises the refusal.
    """
    try:
        await client.revoke(licence_id)
    except lcp.UnknownLicence:
        return _UNKNOWN
    except lcp.Unexpected:
        state = await _state(client, licence_id)
        if state in _LIVE:
            raise
        return state or _UNKNOWN
    return _REVOKED


# ── A licence ending with its loan ────────────────────────────────────────────


async def withdraw(db: Session, client: lcp.Client | None, loan: DigitalLoan, now: datetime) -> None:
    """Revoke the licence of a loan about to be given back early. Uncommitted.

    **Before the loan ends, never after**: a loan given back frees its place,
    and its licence still open at the server would read the file past it. So
    `lcp.LcpError` where the server did not revoke it, or LCP is no longer
    configured (`client` None), and the caller leaves the loan open. Nothing
    for a loan holding no open licence, or one no longer active, which the
    caller refuses.
    """
    licence_id = _open_licence(loan, now)
    if licence_id is None:
        return
    if client is None:
        raise lcp.Unreachable("LCP is not configured")
    _close(db, loan, now, await _revoked(client, licence_id))


def _open_licence(loan: DigitalLoan, now: datetime) -> str | None:
    """The id of an active loan's licence not yet known closed, or None."""
    if loan.lcp_licence_closed_at is not None:
        return None
    active = digital_loans.status(loan, now) is DigitalLoanStatus.ACTIVE
    return loan.lcp_licence_id if active else None


#: How a licence closed by Endpaper's own revoke is logged.
_REVOKED: Final = "revoked_by_endpaper"

#: How a licence the server no longer holds is logged when its loan has ended.
_UNKNOWN: Final = "unknown"

#: A licence its reader returned or the library ended at the server: the loan
#: holding it ends early too, so it frees its place.
_GIVEN_UP: Final = frozenset(
    {lcp.LicenceState.RETURNED, lcp.LicenceState.REVOKED, lcp.LicenceState.CANCELLED}
)

#: A licence that still opens its file. Past its loan's end, the poll revokes it.
_LIVE: Final = frozenset({lcp.LicenceState.READY, lcp.LicenceState.ACTIVE})


async def poll(db: Session, now: datetime, client: lcp.Client | None = None) -> bool:
    """Read each open licence's status and act on it: the hourly chore. Commits per licence.

    **File loans do not renew** (owner, Q295): a licence ends at its loan's
    end, and a reader renewing it at the library's server does not move the
    loan. So a licence still open after its loan ended, given back or run out,
    is revoked here, and a licence the reader returned or the library revoked
    or cancelled there ends its loan, which frees the place. A licence is read
    until it is known closed (`DigitalLoan.lcp_licence_closed_at`), then never
    again. A surplus licence whose revoke failed (`models.LcpSurplusLicence`)
    is revoked here too.

    Nothing while LCP is not configured; `client` is the configured one where
    None, and a test's own otherwise. Whether every licence was read and acted
    on, so the chore's heartbeat says so without a traceback each hour.

    **One licence the server answered badly does not stop the rest; one it
    did not answer at all (`lcp.Unanswered`) stops the pass**, which is logged
    once with how many were left unread. Each unanswered request waits out the
    transport's timeout, and the ticker's next digest waits on the pass, so a
    server gone dark would otherwise hold it for every open licence in turn.
    """
    client = client or lcp.configured_client(db)
    if client is None:
        return True
    loan_ids = db.scalars(_still_open()).all()
    surplus_ids = db.scalars(select(LcpSurplusLicence.id).order_by(LcpSurplusLicence.id)).all()
    asks: list[Callable[[], Awaitable[bool]]] = [
        *(partial(_polled, db, client, loan_id, now) for loan_id in loan_ids),
        *(partial(_surplus_revoked, db, client, surplus_id) for surplus_id in surplus_ids),
    ]
    failed = 0
    for done, ask in enumerate(asks):
        try:
            failed += not await ask()
        except lcp.Unanswered:
            logger.warning(
                "The LCP Status Server did not answer; the licence poll stopped",
                extra=logs.event("lcp_licence.poll_stopped", unread=len(asks) - done),
            )
            return False
    return failed == 0


def _still_open() -> Select[int]:
    """The loans holding a licence not yet known closed, by id: every loan in the library.

    **No viewer**, as `digital_loans.prune_ended_before` has none: the poll is
    the library's own, and nothing it reads reaches anybody.
    """
    return (
        select(DigitalLoan.id)
        .where(DigitalLoan.lcp_licence_id.is_not(None), DigitalLoan.lcp_licence_closed_at.is_(None))
        .order_by(DigitalLoan.id)
    )


async def _polled(db: Session, client: lcp.Client, loan_id: int, now: datetime) -> bool:
    """Read and settle one loan's licence, committed; whether the server answered for it.

    `lcp.Unanswered` raised, after the rollback, for `poll` to stop at.
    """
    loan = db.get(DigitalLoan, loan_id)
    if loan is None or loan.lcp_licence_id is None:
        return True
    try:
        state = await _state(client, loan.lcp_licence_id)
        await _settle(db, client, loan, state, now)
    except lcp.LcpError as failure:
        db.rollback()
        if isinstance(failure, lcp.Unanswered):
            raise
        logger.warning(
            "Could not poll an LCP licence",
            extra=logs.event("lcp_licence.poll_failed", digital_loan_id=loan_id),
        )
        return False
    db.commit()
    return True


async def _state(client: lcp.Client, licence_id: str) -> lcp.LicenceState | None:
    """The licence's status at the server, or None where the server holds no such licence.

    **`lcp.Unexpected` for a document naming another licence**: acted on, a
    broken server or proxy could end an active loan and free its place while
    its reader still holds a working licence, two readers on one copy (Q151).
    """
    try:
        status = await client.status(licence_id)
    except lcp.UnknownLicence:
        return None
    if status.id != licence_id:
        raise lcp.Unexpected("a status document naming another licence")
    return status.state


async def _settle(
    db: Session, client: lcp.Client, loan: DigitalLoan, state: lcp.LicenceState | None, now: datetime
) -> None:
    """Act on what the server said of an open licence. Uncommitted.

    An active loan ends where its licence was given up, and otherwise stays as
    it is, an unknown licence included: the loan still holds its place until
    it ends. An ended loan's licence is revoked where it still opens the file,
    and closed whatever the server said.
    """
    if digital_loans.status(loan, now) is DigitalLoanStatus.ACTIVE:
        _end_if_given_up(db, loan, state, now)
    elif state in _LIVE:
        _close(db, loan, now, await _revoked(client, cast(str, loan.lcp_licence_id)))
    else:
        _close(db, loan, now, state or _UNKNOWN)


def _end_if_given_up(db: Session, loan: DigitalLoan, state: lcp.LicenceState | None, now: datetime) -> None:
    """End an active loan whose licence was given up at the server, and close the licence."""
    if state in _GIVEN_UP:
        _give_back(db, loan, now)
        _close(db, loan, now, state)


def _give_back(db: Session, loan: DigitalLoan, now: datetime) -> None:
    """End an active loan whose licence was given up at the server, freeing its place.

    **One conditional `UPDATE`**: the borrower's own return may have ended it
    while the server was asked, and that end stands, counted where it was made
    (`digital_loans.give_back` ends a loan by the same conditional write).
    """
    ended = db.execute(
        update(DigitalLoan)
        .where(DigitalLoan.id == loan.id, digital_loans.active(now))
        .values(given_back_at=now)
        .execution_options(synchronize_session=False)
    )
    if cast(CursorResult[Any], ended).rowcount == 1:
        detail = tallies.FileEnd.AT_THE_SERVER.value
        tallies.count_copy(db, tallies.Measure.FILE_GIVEN_BACK, loan.book, now, detail=detail)


def _close(db: Session, loan: DigitalLoan, now: datetime, state: str) -> None:
    """Mark the loan's licence closed, so it is read no more, and count and log how it closed.

    **One conditional `UPDATE`**: the poll and an early return may both close
    one licence, each from the row it read open, and only the first is counted.
    """
    closed = (
        db.query(DigitalLoan)
        .filter(DigitalLoan.id == loan.id, DigitalLoan.lcp_licence_closed_at.is_(None))
        .update({DigitalLoan.lcp_licence_closed_at: now}, synchronize_session="fetch")
    )
    if not closed:
        return
    tallies.count_copy(db, tallies.Measure.LCP_CLOSED, loan.book, now, detail=str(state))
    log_on_commit(
        db,
        logger,
        "Closed an LCP licence",
        "lcp_licence.closed",
        digital_loan_id=loan.id,
        book_id=loan.book_id,
        state=state,
    )


async def _surplus_revoked(db: Session, client: lcp.Client, surplus_id: int) -> bool:
    """Revoke one kept surplus licence and drop its row, committed; whether the server answered.

    `lcp.Unanswered` raised, for `poll` to stop at.
    """
    surplus = db.get(LcpSurplusLicence, surplus_id)
    if surplus is None:
        return True
    try:
        await _revoked(client, surplus.licence_id)
    except lcp.Unanswered:
        raise
    except lcp.LcpError:
        logger.warning(
            "Could not revoke a surplus LCP licence",
            extra=logs.event("lcp_licence.poll_failed", digital_loan_id=surplus.digital_loan_id),
        )
        return False
    log_on_commit(
        db,
        logger,
        "Revoked a surplus LCP licence",
        "lcp_licence.surplus_revoked",
        digital_loan_id=surplus.digital_loan_id,
    )
    db.delete(surplus)
    db.commit()
    return True
