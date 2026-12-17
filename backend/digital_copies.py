"""The files library mode may lend: where the server reads each one, its rights
basis, and how many may borrow it at once.

**Custody is a folder the operator mounts** (`config.lending_store_dir`), read
and never written: a delivery streams from it and Endpaper keeps no copy. A
member's own files stay where `file_references` says they are, never uploaded.
`resolve` is the one place a stored path becomes a path on disk, so the read a
later delivery makes passes the same containment check the admin's write did.

**A file with no basis is not lendable**, and the basis decides the rest:
`concurrency` reads it. The admin who sets a basis attests it, and the row
keeps who and when. Household mode lends no file; `models.AccessRequest` stays
its answer. Every route over this module is library mode only.

**A file links the LCP content id its encryption is held by** (`link_lcp`,
experimental): the id a library's `lcpencrypt` run assigned, which its License
Server issues a licence for. A file with no basis is refused a link, and a
changed path or a withdrawn basis drops it, since either leaves the link naming
an encryption of something this row no longer vouches for.
"""

from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Final

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

import config
from enums import BookFormat, RightsBasis
from models import Book, DigitalCopy, User
from schemas.digital_copy import DigitalCopyIn, RightsIn
from shelf import Shelf

#: The containers a later delivery can mark (owner, Q149): EPUB and PDF.
LENDABLE_SUFFIXES: Final = frozenset({".epub", ".pdf"})


class Refusal(StrEnum):
    """Why a file was not recorded: the `detail.code` the admin screen words."""

    NO_STORE = "no_lending_store"
    NOT_AN_EBOOK = "not_an_ebook"
    OUTSIDE_THE_STORE = "outside_the_store"
    NOT_LENDABLE_FORMAT = "not_epub_or_pdf"
    NO_SUCH_FILE = "no_such_file_in_the_store"
    NO_RIGHTS_BASIS = "no_rights_basis"
    CONTENT_LINKED_ELSEWHERE = "lcp_content_linked_to_another_file"
    RECORD_SET_BOOK = "record_set_book"


class Refused(Exception):
    """A write this module would not make, and which `Refusal` says why."""

    def __init__(self, reason: Refusal) -> None:
        super().__init__(reason.value)
        self.reason = reason


def store_configured() -> bool:
    """Whether the operator mounted a lending store."""
    return config.lending_store_dir() is not None


def resolve(store_path: str) -> Path:
    """The file `store_path` names inside the lending store, or `Refused`.

    **Resolved, symlinks followed, before the containment check**, so a link
    inside the store pointing out of it is refused like `../` is. Re-resolved on
    every call rather than trusted from the row, because the store is a folder
    other programs write: what was inside it at the admin's write need not be at
    the delivery. A hard link to a file outside passes, since nothing on the
    path shows it: the operator, who owns the mount, keeps them out.
    """
    return _located(store_path)[1]


def _located(store_path: str) -> tuple[Path, Path]:
    """The store's root and the file `store_path` names in it: `resolve`'s rule."""
    root = config.lending_store_dir()
    if root is None:
        raise Refused(Refusal.NO_STORE)
    relative = PurePosixPath(store_path)
    if relative.is_absolute() or ".." in relative.parts or "\\" in store_path:
        raise Refused(Refusal.OUTSIDE_THE_STORE)
    candidate = (root / relative).resolve()
    if not candidate.is_relative_to(root):
        raise Refused(Refusal.OUTSIDE_THE_STORE)
    if candidate.suffix.lower() not in LENDABLE_SUFFIXES:
        raise Refused(Refusal.NOT_LENDABLE_FORMAT)
    if not candidate.is_file():
        raise Refused(Refusal.NO_SUCH_FILE)
    return root, candidate


def concurrency(copy: DigitalCopy) -> int | None:
    """How many may borrow this file at once: None for no limit (owner, Q151).

    0 with no basis, since such a file is not lendable. A licensed file lends
    one copy per copy its licence grants; a public domain, openly licensed or
    own work file carries no limit, because no law imposes one.
    """
    if copy.rights_basis is None:
        return 0
    if copy.rights_basis == RightsBasis.LICENSED:
        return copy.copies_held
    return None


def is_lendable(copy: DigitalCopy) -> bool:
    """Whether this file has a basis to be lent on."""
    return copy.rights_basis is not None


def may_adapt(copy: DigitalCopy) -> bool:
    """Whether a page may be added to this file: not where its licence says no derivatives.

    An SPDX id carries `ND` as one of its parts (`CC-BY-ND-4.0`,
    `CC-BY-NC-ND-3.0-DE`); such a file takes the invisible mark alone (owner, Q149).
    """
    return copy.licence_id is None or "ND" not in copy.licence_id.upper().split("-")


def refuse_unlinkable(copy: DigitalCopy) -> None:
    """`Refused` for a file no LCP content may be linked to: one with no basis (owner, Q147).

    Asked before the License Server is, so a file nobody attested costs no request.
    """
    if not is_lendable(copy):
        raise Refused(Refusal.NO_RIGHTS_BASIS)


def link_lcp(db: Session, copy: DigitalCopy, content_id: str) -> None:
    """Link this file to the LCP content `content_id`, which the caller asked the License Server for.

    `Refused` for a file with no basis, and for an id another file holds.
    **The unique index answers the second**, inside a savepoint, rather than a
    query here: the other file may be on a Book the caller cannot see, and a
    read of this table belongs to `Shelf`.
    """
    refuse_unlinkable(copy)
    try:
        with db.begin_nested():
            copy.lcp_content_id = content_id
            db.flush()
    except IntegrityError:
        raise Refused(Refusal.CONTENT_LINKED_ELSEWHERE) from None


def unlink_lcp(copy: DigitalCopy) -> bool:
    """Drop this file's LCP link; whether it had one."""
    if copy.lcp_content_id is None:
        return False
    copy.lcp_content_id = None
    return True


def record(db: Session, book: Book, payload: DigitalCopyIn, admin: User, now: datetime) -> DigitalCopy:
    """Write this ebook's file and rights, attested by `admin` where they changed.

    `Refused` for a Book that is not an ebook and for a path `resolve` refuses.
    The path is stored as resolved, relative to the store, so the row names the
    file that was checked. The caller resolved `book` through the Shelf.

    **`Refused` for a record set's Book**, though it is an ebook: the vendor
    holds that file and the reader opens the vendor's link (owner, Q209), so
    the library has no file of it to lend. Not to be confused with the rights
    basis `licensed`, which is a file the library holds and lends
    (`GLOSSARY.md`, *Licensed ebook*). Without it a set Book carrying a file
    reaches the file loan door, whose `LICENSED` refusal is then all that
    stops the loan.
    """
    if book.record_set_id is not None:
        raise Refused(Refusal.RECORD_SET_BOOK)
    if book.format != BookFormat.EBOOK:
        raise Refused(Refusal.NOT_AN_EBOOK)
    root, found = _located(payload.store_path)
    copy = book.digital_copy
    if copy is None:
        copy = DigitalCopy(book=book)
        db.add(copy)
    stored = found.relative_to(root).as_posix()
    if copy.store_path != stored:
        copy.lcp_content_id = None
    copy.store_path = stored
    _attest(copy, payload.rights, admin, now)
    return copy


def _attest(copy: DigitalCopy, rights: RightsIn | None, admin: User, now: datetime) -> None:
    """Set the basis, stamping the attestation only when the rights changed.

    Rewriting the path of a file whose rights stand leaves the attestation with
    the person who made it.
    """
    wanted = None if rights is None else (rights.basis, rights.licence_id, rights.copies_held)
    held = None if copy.rights_basis is None else (copy.rights_basis, copy.licence_id, copy.copies_held)
    if wanted == held:
        return
    if rights is None:
        copy.rights_basis = copy.licence_id = copy.copies_held = None
        copy.lcp_content_id = None
        copy.attested_by_user_id = copy.attested_at = None
        return
    copy.rights_basis = rights.basis
    copy.licence_id = rights.licence_id
    copy.copies_held = rights.copies_held
    copy.attested_by_user_id = admin.id
    copy.attested_at = now


def withdraw(book: Book) -> bool:
    """Remove this Book's file from lending; whether it had one."""
    if book.digital_copy is None:
        return False
    book.digital_copy = None
    return True


def page(db: Session, viewer_id: int, offset: int, limit: int) -> tuple[list[DigitalCopy], int]:
    """One page of the files on Books `viewer_id` may see, by Book id, and the total."""
    query = Shelf.seen_by(db, viewer_id).select(DigitalCopy).join(DigitalCopy, DigitalCopy.book_id == Book.id)
    total = query.count()
    rows = (
        query.options(joinedload(DigitalCopy.attested_by))
        .order_by(DigitalCopy.book_id)
        .offset(offset)
        .limit(limit)
        .all()
    )
    return rows, total


def carry_merge(keeper: Book, losers: Sequence[Book]) -> None:
    """A merge keeps one file: the keeper's own, else the lowest id loser's.

    One per Book is the table's rule, and two rows a merge folds were one copy
    catalogued twice, so a second file is a duplicate rather than a second
    licence. The rest go with their Books.

    **A keeper that is not a public ebook takes none.** A member may merge into
    any Book on their shelf: carried onto a paperback, the row would break
    `record`'s rule, and onto a private Book every admin route answers 404, so
    no admin could see or withdraw it. The file then goes with its loser.
    """
    if keeper.digital_copy is not None or keeper.format != BookFormat.EBOOK or keeper.is_private:
        return
    for loser in sorted(losers, key=lambda book: book.id):
        if loser.digital_copy is not None:
            keeper.digital_copy = loser.digital_copy
            return
