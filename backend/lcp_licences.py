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
first stored, and the other is revoked and answered with the stored one.

**The licence names the member by `users.lcp_member_id`**, drawn at random when
the member first sets a passphrase, so it is never an account id, a card number
or anything else the server could tie to a person. Its user key is the digest
the member's passphrase left (owner, Q166); the passphrase itself is never
stored. Neither the digest, the member id nor a licence reaches a log line.
"""

import hashlib
import logging
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, cast

from sqlalchemy import CursorResult, update
from sqlalchemy.orm import Session

import digital_loans
import lcp
import logs
from database import log_on_commit
from enums import DigitalLoanStatus
from models import LCP_LICENCE_ID_MAX, DigitalLoan, User

logger = logging.getLogger("endpaper.lcp_licences")


class Refusal(StrEnum):
    """Why no licence was served: the `detail.code` the client words."""

    LOAN_ENDED = "loan_ended"
    NO_PASSPHRASE = "no_lcp_passphrase"  # noqa: S105  a refusal code, not a secret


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
    await _withdraw(client, loan_id, issued.id)
    return _kept(db, loan)


def _request(loan: DigitalLoan) -> lcp.LicenceRequest:
    """What the License Server is asked for this loan. `Refused` where the borrower set no passphrase."""
    member = loan.borrower
    digest, hint, member_id = member.lcp_passphrase_digest, member.lcp_passphrase_hint, member.lcp_member_id
    content = content_of(loan)
    if digest is None or hint is None or member_id is None or content is None:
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


async def _withdraw(client: lcp.Client, loan_id: int, licence_id: str) -> None:
    """Revoke a licence this loan did not keep, so the server holds one per loan.

    A failure is logged and not raised, so the borrower is served the kept
    licence either way. The surplus stays valid on the server until the loan
    ends, and nobody was served it; the log line carries its id, the one way
    an admin can revoke it there, since no poll ever reads it.
    """
    try:
        await client.revoke(licence_id)
    except lcp.LcpError:
        logger.warning(
            "Could not revoke a surplus LCP licence",
            extra=logs.event("lcp_licence.surplus_kept", digital_loan_id=loan_id, lcp_licence_id=licence_id),
        )


def _kept(db: Session, loan: DigitalLoan) -> str:
    """The licence another fetch stored for this loan; `Refused` where the loan ended instead."""
    db.refresh(loan)
    if loan.lcp_licence is None:
        raise Refused(Refusal.LOAN_ENDED)
    return loan.lcp_licence
