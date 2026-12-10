"""The OPDS 2.0 feed a member's reader app reads: their file loans, and the
files they may borrow, each with its availability.

`routers/reader_apps.py` serves it at `FEED_PREFIX`; this module is what the
documents say and who is asking. KOReader, Thorium and other OPDS readers add
the address as a catalogue and fetch every document, and every file, with the
same two credentials.

**A reader app signs in with HTTP Basic: the member's username and their
sync password** (`kosync.mint`), never their login. Under proxy or directory
auth there is no login here to give, an app stores what it is given in plain
text, and the sync password is already the one secret a member hands a
reading device: one revocation (`accounts.end_every_session`, or minting
another) signs every device out of both. The Authentication for OPDS 1.0
document (`authentication_document`) tells an app which scheme to offer.

**Nothing here sees more than the member's own session does.** Every Book is
`Shelf.seen_by` the member, every loan `digital_loans.held_by` them, and a
borrow or a download runs the rules the app's routes run (`digital_loans`).
A patron has no `User`, so no patron credential signs in here.

**Links are paths, never absolute URLs**: an app resolves them against the
feed's own address, so no `Host` header a caller chose reaches a document.

**A file linked to Readium LCP content is offered a second way, as a licence**
(experimental: verified against the test profile only), beside the marked
file the borrower keeps (owner, Q288). Only to a member who has set an LCP
passphrase and while the library's servers are configured, so every link a
document carries can be followed: without a passphrase the licence route
refuses, and an app would show that refusal as a broken book.
"""

import base64
import binascii
from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Any, Final

from sqlalchemy import func
from sqlalchemy.orm import Session

import digital_copies
import digital_loans
import kosync
import lcp
import marking
import settings_store
from enums import CollectionAccess, OwnershipStatus, SettingKey
from models import Book, DigitalCopy, DigitalLoan, User
from models import Collection as Shelving
from shelf import Shelf

#: Where the feed is served: the address a member types into a reader app,
#: after the library's own.
FEED_PREFIX: Final = "/opds"

FEED_TYPE: Final = "application/opds+json"
PUBLICATION_TYPE: Final = "application/opds-publication+json"
AUTHENTICATION_TYPE: Final = "application/opds-authentication+json"

_BASIC: Final = "http://opds-spec.org/auth/basic"
_AUTH_DOCUMENT: Final = "http://opds-spec.org/auth/document"
_ACQUIRE: Final = "http://opds-spec.org/acquisition"
_BORROW: Final = "http://opds-spec.org/acquisition/borrow"
_SHELF: Final = "http://opds-spec.org/shelf"

#: How many publications one page of the lendable feed carries.
PAGE_SIZE: Final = 50

#: The feed's title where the library has no name set.
_UNNAMED: Final = "Endpaper"


# ── Who is asking ─────────────────────────────────────────────────────────────


def credentials(authorization: str | None) -> tuple[str | None, str | None]:
    """The username and device key an `Authorization: Basic` header carries,
    each None where it carries none, for `accounts.device_member` to compare.

    Nothing is refused here, so a malformed header, an unknown username and a
    wrong password do the same work there and are told apart by nothing.
    """
    username, password = _basic(authorization) or (None, None)
    return username, kosync.device_key(password) if password else None


def _basic(authorization: str | None) -> tuple[str, str] | None:
    """The username and password a Basic header carries, or None for any other."""
    scheme, _, encoded = (authorization or "").partition(" ")
    if scheme.lower() != "basic":
        return None
    try:
        decoded = base64.b64decode(encoded.strip(), validate=True).decode("utf-8")
    except binascii.Error, UnicodeDecodeError:
        return None
    username, colon, password = decoded.partition(":")
    return (username, password) if colon else None


def title(db: Session) -> str:
    """The library's name, which every document is titled with."""
    return settings_store.get_raw(db, SettingKey.LIBRARY_NAME).strip() or _UNNAMED


def authentication_document(db: Session) -> dict[str, Any]:
    """What a reader app is told when it asks, or is refused: sign in with Basic."""
    return {
        # A path, though the specification asks for a URL: the full address
        # would be built from the `Host` header a caller chose (module docstring).
        "id": f"{FEED_PREFIX}/auth",
        "title": title(db),
        "description": "Sign in with your username and the sync password from your account settings.",
        "authentication": [{"type": _BASIC, "labels": {"login": "Username", "password": "Sync password"}}],
        "links": [{"rel": "start", "href": FEED_PREFIX, "type": FEED_TYPE}],
    }


# ── The documents ─────────────────────────────────────────────────────────────


def navigation(db: Session) -> dict[str, Any]:
    """The feed's start: the member's loans, and the files they may borrow."""
    return {
        "metadata": {"title": title(db)},
        "links": _links(FEED_PREFIX),
        "navigation": [
            {"href": f"{FEED_PREFIX}/loans", "title": "Your loans", "type": FEED_TYPE, "rel": _SHELF},
            {"href": f"{FEED_PREFIX}/lendable", "title": "Books to borrow", "type": FEED_TYPE},
        ],
    }


def loans(db: Session, member: User, now: datetime) -> dict[str, Any]:
    """The member's active loans, newest first, each with the link its file downloads by.

    At most `PAGE_SIZE`: a member holds one loan per file, and a shelf of more
    than that is read in the app.
    """
    held, _ = digital_loans.page(
        digital_loans.held_by(db, member.id), now, active_only=True, offset=0, limit=PAGE_SIZE
    )
    copies, offered = _copies(db, [loan.book_id for loan in held]), _offers_licences(db, member)
    return {
        "metadata": {"title": "Your loans"},
        "links": _links(f"{FEED_PREFIX}/loans"),
        "publications": [
            _held(loan, copies[loan.book_id], now, offered) for loan in held if loan.book_id in copies
        ],
    }


def lendable(db: Session, member: User, page: int, now: datetime) -> dict[str, Any]:
    """One page of the files `member` may borrow, by title, each with its availability.

    A file the member already holds carries its download link instead of a
    borrow link, so an app does not offer a second borrow the server refuses.
    """
    books, total = lendable_shelf(db, member.id).page(
        (page - 1) * PAGE_SIZE, PAGE_SIZE, Book.title.asc(), Book.id.asc()
    )
    ids = [book.id for book in books]
    copies, counts, mine = _copies(db, ids), _held_counts(db, ids, now), _held_by(db, member.id, ids, now)
    offered = _offers_licences(db, member)
    publications = [
        _on_offer(book, copies[book.id], counts.get(book.id, 0), mine.get(book.id), now, offered)
        for book in books
        if book.id in copies
    ]
    return {
        "metadata": {
            "title": "Books to borrow",
            "numberOfItems": total,
            "itemsPerPage": PAGE_SIZE,
            "currentPage": page,
        },
        "links": _links(f"{FEED_PREFIX}/lendable?page={page}") + _pages(page, total),
        "publications": publications,
    }


def borrowed(db: Session, member: User, loan: DigitalLoan, now: datetime) -> dict[str, Any]:
    """The publication a borrow answers with: the Book, and its new loan's download link."""
    return _held(loan, _copies(db, [loan.book_id])[loan.book_id], now, _offers_licences(db, member))


def _offers_licences(db: Session, member: User) -> bool:
    """Whether a file linked to LCP content is offered to `member` as a licence too.

    Both conditions are the licence route's own: the route is 404 while the
    servers are unconfigured and 409 to a member with no passphrase.
    """
    return member.lcp_passphrase_digest is not None and lcp.servers(db) is not None


def lendable_shelf(db: Session, member_id: int) -> Shelf:
    """The Books `member_id` may see whose file is lent: a basis, on the shelf, not restricted.

    The listing's rule and not the borrow's: `digital_loans.borrow` checks
    every refusal again, so a file this lists in error is refused, never lent.
    Restricted is `lending.is_restricted`'s rule over a query.
    """
    return Shelf.seen_by(db, member_id).where(
        Book.digital_copy.has(DigitalCopy.rights_basis.is_not(None)),
        Book.ownership != OwnershipStatus.WITHDRAWN,
        ~Book.collection.has(Shelving.access == CollectionAccess.RESTRICTED),
    )


def acquisition_links(
    loan: DigitalLoan, copy: DigitalCopy, now: datetime, *, lcp_offered: bool
) -> list[dict[str, Any]]:
    """The links a reader app takes this loan's file by: the marked file, and
    its LCP licence where `lcp_offered` and the file is linked.

    Both feeds and the borrow's answer build their links here, so a further
    way to take a file reaches all three at once.
    """
    left = digital_loans.downloads_left(loan, now)
    links = [
        {
            "rel": _ACQUIRE,
            "href": f"{FEED_PREFIX}/download/{digital_loans.link_token(loan)}",
            "type": marking.media_type(copy.store_path),
            "properties": {"availability": _loan_availability(loan, ready=left > 0)},
        }
    ]
    if _licensed(copy, lcp_offered=lcp_offered):
        # Ready while the loan runs, whatever the downloads left: a licence is
        # not counted, and the same one is served on every fetch.
        links.append(
            {
                "rel": _ACQUIRE,
                "href": f"{FEED_PREFIX}/loans/{loan.id}/licence",
                "type": lcp.LICENCE_MEDIA_TYPE,
                "properties": {
                    "availability": _loan_availability(loan, ready=True),
                    "indirectAcquisition": [_protected(copy)],
                },
            }
        )
    return links


def _licensed(copy: DigitalCopy, *, lcp_offered: bool) -> bool:
    """Whether this file is offered as a licence too: it is linked, and `lcp_offered`."""
    return lcp_offered and copy.lcp_content_id is not None


def _protected(copy: DigitalCopy) -> dict[str, str]:
    """What the licence opens: the library's protected file, of the marked file's kind.

    The type is read from the clear file's name, never from the linked content, so it
    assumes the content was encrypted from this very file (configuration.md says so). An
    admin who links content of another format gets a link naming the wrong type.
    """
    clear = marking.media_type(copy.store_path)
    return {"type": lcp.PROTECTED_PDF_MEDIA_TYPE if clear == marking.PDF_MEDIA_TYPE else clear}


def _held(loan: DigitalLoan, copy: DigitalCopy, now: datetime, lcp_offered: bool) -> dict[str, Any]:
    links = acquisition_links(loan, copy, now, lcp_offered=lcp_offered)
    return {"metadata": _metadata(loan.book), "links": links}


def _on_offer(
    book: Book, copy: DigitalCopy, held: int, mine: DigitalLoan | None, now: datetime, lcp_offered: bool
) -> dict[str, Any]:
    links = (
        acquisition_links(mine, copy, now, lcp_offered=lcp_offered)
        if mine is not None
        else [_borrow_link(book, copy, held, lcp_offered)]
    )
    return {"metadata": _metadata(book), "links": links}


def _borrow_link(book: Book, copy: DigitalCopy, held: int, lcp_offered: bool) -> dict[str, Any]:
    """A borrow link, with how many copies are free where the basis limits them (owner, Q151),
    and what a borrow yields: the marked file, and a licence where one is offered."""
    limit = digital_copies.concurrency(copy)
    free = None if limit is None else max(limit - held, 0)
    yields: list[dict[str, Any]] = [{"type": marking.media_type(copy.store_path)}]
    if _licensed(copy, lcp_offered=lcp_offered):
        yields.append({"type": lcp.LICENCE_MEDIA_TYPE, "child": [_protected(copy)]})
    properties: dict[str, Any] = {
        "availability": {"state": "unavailable" if free == 0 else "available"},
        "indirectAcquisition": yields,
    }
    if limit is not None:
        properties["copies"] = {"total": limit, "available": free}
    return {
        "rel": _BORROW,
        "href": f"{FEED_PREFIX}/books/{book.id}/borrow",
        "type": PUBLICATION_TYPE,
        "properties": properties,
    }


def _loan_availability(loan: DigitalLoan, *, ready: bool) -> dict[str, str]:
    """`ready` while the link still gives a download, `unavailable` once it does not."""
    return {
        "state": "ready" if ready else "unavailable",
        "since": _stamp(loan.started_at),
        "until": _stamp(loan.ends_at),
    }


def _stamp(moment: datetime) -> str:
    """A naive UTC column as the RFC 3339 instant a document carries."""
    return f"{moment.isoformat(timespec='seconds')}Z"


def _metadata(book: Book) -> dict[str, Any]:
    """What a reader app shows of a Book: the fields the member's own record has."""
    metadata: dict[str, Any] = {
        "@type": "http://schema.org/Book",
        "identifier": f"urn:endpaper:book:{book.id}",
        "title": book.title,
    }
    shown = {"subtitle": book.subtitle, "author": book.author, "publisher": book.publisher}
    metadata.update({key: value for key, value in shown.items() if value})
    return metadata


def _links(self_href: str) -> list[dict[str, str]]:
    return [
        {"rel": "self", "href": self_href, "type": FEED_TYPE},
        {"rel": "start", "href": FEED_PREFIX, "type": FEED_TYPE},
        {"rel": _AUTH_DOCUMENT, "href": f"{FEED_PREFIX}/auth", "type": AUTHENTICATION_TYPE},
    ]


def _pages(page: int, total: int) -> list[dict[str, str]]:
    """The first, previous and next pages of the lendable feed, where each exists."""
    at = f"{FEED_PREFIX}/lendable?page="
    links = [{"rel": "first", "href": f"{at}1", "type": FEED_TYPE}]
    if page > 1:
        links.append({"rel": "previous", "href": f"{at}{page - 1}", "type": FEED_TYPE})
    if page * PAGE_SIZE < total:
        links.append({"rel": "next", "href": f"{at}{page + 1}", "type": FEED_TYPE})
    return links


# ── Per page reads, one statement each ────────────────────────────────────────


def _copies(db: Session, book_ids: Sequence[int]) -> dict[int, DigitalCopy]:
    """The files of these Books, which the caller read off the member's Shelf."""
    rows = db.query(DigitalCopy).filter(DigitalCopy.book_id.in_(book_ids)).all() if book_ids else []
    return {row.book_id: row for row in rows}


def _held_counts(db: Session, book_ids: Collection[int], now: datetime) -> dict[int, int]:
    """How many active loans each of these Books' files is out on, to anybody."""
    if not book_ids:
        return {}
    rows = (
        db.query(DigitalLoan.book_id, func.count(DigitalLoan.id))
        .filter(DigitalLoan.book_id.in_(book_ids), digital_loans.active(now))
        .group_by(DigitalLoan.book_id)
        .tuples()
        .all()
    )
    return dict(rows)


def _held_by(db: Session, member_id: int, book_ids: Collection[int], now: datetime) -> dict[int, DigitalLoan]:
    """The member's own active loan of each of these Books, where they hold one."""
    if not book_ids:
        return {}
    rows = (
        digital_loans.held_by(db, member_id)
        .filter(DigitalLoan.book_id.in_(book_ids), digital_loans.active(now))
        .all()
    )
    return {loan.book_id: loan for loan in rows}
