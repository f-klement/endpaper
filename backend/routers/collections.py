"""Named parts of the shelf: physical and ebook, kept and sold, yours and mine.

**A collection is shelving, and permission only when an admin marks it
restricted.** Filing a book into an open or reserved one changes nothing about
who may see it. A restricted one is seen by admins alone (owner, Q14 of ticket
824), and that arm lives in `visible_to()` beside privacy, so every count
served here applies it with no rule of its own. Only an admin marks one, and
only an admin is told one exists. See `docs/decisions.md`.

**A name is a disclosure, and that half of the doctrine was wrong.** The
paragraph above is about books and stays true; what it never covered is the
label. A collection whose every book is hidden from the caller used to be
served to them by name on every page load, and filing a book into a guessed id
then succeeded and handed the name back. Who may be told a collection exists is
`shelving.Shelving`, asked here, at the book write doors and at an overdue
rule's key, and nowhere else.
"""

import logging
from datetime import UTC, datetime
from typing import Annotated, Final, NoReturn

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

import ageing
import circulation
import fees
from auth import require_admin, station_route
from dependencies import CurrentUser, DbSession, RowId
from enums import CollectionAccess
from models import Collection, User, fold_collection_name
from refusals import refuses
from schemas import (
    CollectionAccessIn,
    CollectionCreate,
    CollectionMovesIn,
    CollectionOut,
    CollectionPrefixIn,
    CollectionUpdate,
)
from shelf import lent_from
from shelving import Shelving

logger = logging.getLogger("endpaper.collections")

router = APIRouter(prefix="/api/collections", tags=["collections"])

#: The `detail.code` on the 409 marking a shelf restricted answers while a copy
#: on it is out: `_refuse_hiding_a_loan`.
LENT_FROM: Final = "lent_from"

#: The `detail.code` on each 409 marking a shelf restricted answers while a
#: move rule names it, as destination or as source:
#: `_refuse_restricting_a_moving_shelf`.
MOVED_TO: Final = "moved_to"
MOVES_ON: Final = "moves_on"

#: The `detail.code` of each 409 `set_collection_moves` answers for a rule.
MOVES_TO_ITSELF: Final = "moves_to_itself"
MOVES_FROM_RESTRICTED: Final = "moves_from_restricted"
MOVES_TO_RESTRICTED: Final = "moves_to_restricted"
MOVES_IN_A_LOOP: Final = "moves_in_a_loop"

_RULE_REFUSALS: Final = {
    MOVES_TO_ITSELF: "A collection cannot move its copies to itself.",
    MOVES_FROM_RESTRICTED: "Copies cannot move by themselves out of a collection only admins see.",
    MOVES_TO_RESTRICTED: "Copies cannot move by themselves to a collection only admins see.",
    MOVES_IN_A_LOOP: "That collection's own copies move back here, so the copies would go round for ever.",
}


def _named(db: Session, name: str, *, other_than: int | None = None) -> Collection | None:
    """The collection already carrying this name, case insensitively.

    The database refuses the clash outright through `uq_collections_name_folded`,
    so this exists to answer with a 409 rather than letting an IntegrityError
    surface as a 500. The index is still the rule: this check races, that one
    cannot.

    **Both sides fold in Python, and that is the point of the stored column.**
    This used to compare `func.lower(Collection.name)`, which folds in SQLite,
    against `name.lower()`, which folds in Python. The two agreed on ASCII and
    on nothing else, so the check and the index it backs were wrong together
    and `Ästhetik` and `ästhetik` were two shelves. See the comment on
    `Collection.__table_args__` and `docs/decisions.md`, "SQLite folds case in
    ASCII and Python does not".
    """
    query = db.query(Collection).filter(Collection.name_folded == fold_collection_name(name))
    if other_than is not None:
        query = query.filter(Collection.id != other_than)
    return query.first()


@router.get("", response_model=list[CollectionOut])
@station_route
def list_collections(db: DbSession, current_user: CurrentUser) -> list[CollectionOut]:
    """Every collection the caller may be told about, with their own counts.

    **Not every collection in the library**, which is what this used to be. A
    collection whose every book is hidden from the caller is absent, because
    its name is the caller's first and only evidence that somebody's books are
    filed somewhere. `shelving.Shelving` is the rule and carries the three arms,
    what stays uncovered, and why a row that vanishes and returns is correct.

    One consequence worth knowing at this site: a listed row reading
    `book_count: 0` used to mean "empty, or holding books you cannot see", and
    now means empty, or holding only books you can see in the trash. The count
    stopped being readable as a hidden total because the rows it could be read
    against are gone.
    """
    shelving = Shelving.seen_by(db, current_user.id)
    return [_out(row, shelving.counts.get(row.id, 0), current_user) for row in shelving.listable()]


@router.post("", response_model=CollectionOut, status_code=status.HTTP_201_CREATED)
def create_collection(payload: CollectionCreate, db: DbSession, current_user: CurrentUser) -> CollectionOut:
    """Invent a collection.

    Any member, like `POST /api/books/tags` and for the same reason: a shelf
    only an admin can divide up is one nobody divides up.

    A name that already exists returns the existing collection rather than a
    409. Somebody typing a name that is already there means that collection,
    and an error would send them off to find it by hand. Renaming is the
    opposite case and does answer 409, because a rename onto an occupied name
    would silently merge two shelves. **The one exception is a restricted
    collection named by a non admin**, which answers the rename's 409: the
    row would name a shelf only admins are told about.

    **So a guessed name still confirms a collection exists, and that is left
    open deliberately.** `uq_collections_name_folded` is global, so the
    collision check cannot take a viewer without racing the index it exists to
    front, and answering a collision any other way is a new status code on a
    route that declares 201. What the guess no longer buys is the write: the
    caller gets the row and `shelving.Shelving` then refuses to file anything
    into it, which is the answer an unused id gets. `Shelving`'s docstring
    carries this under what is not closed.
    """
    existing = _named(db, payload.name)
    if existing is not None:
        return _the_existing_one(db, existing, current_user)

    collection = Collection(name=payload.name, created_by_user_id=current_user.id)
    db.add(collection)
    db.commit()
    db.refresh(collection)
    # New, so it holds nothing. Stated rather than counted, because a query
    # that can only answer zero is a query worth not making.
    return _out(collection, 0, current_user)


@router.patch("/{collection_id}", response_model=CollectionOut)
@refuses(404)
def rename_collection(
    collection_id: RowId,
    payload: CollectionUpdate,
    db: DbSession,
    current_user: CurrentUser,
) -> CollectionOut:
    """Rename one. Any member: a rename moves no book and is undone by another.

    Refuses a name another collection already holds. The alternative is a merge
    of two shelves, which is a different operation with different consequences
    for the books in both, and nobody asked for it by typing a name.

    **One migration does merge, and it is not this rule being bent.** The
    revision that made the name fold outside ASCII found libraries already
    holding a pair like `Ästhetik` and `ästhetik`, which the new index cannot
    both keep, and there was nobody to ask: an upgrade has no caller to answer
    409 to. So it merges the pair once, into the lower id, and logs what it
    moved. Here there is a caller, and a caller who typed a name has asked for
    that name and not for two shelves to become one.

    **And the same 404 for a collection this caller may not be told about**,
    at the same cost, which is `shelving.Shelving.resolve`. This route is open
    to every member and answers over the whole id space, so before it the
    404-or-200 was an existence oracle by id on a table of consecutive
    integers: closing the list and leaving this would have moved a broadcast to
    a poll. The two answers are now one.

    The 409 is the other half and is not closed: a taken name still answers
    differently from a free one, for the reason `create_collection` gives.
    """
    shelving = Shelving.seen_by(db, current_user.id)
    collection = shelving.resolve(collection_id)
    if collection is None:
        raise HTTPException(status_code=404, detail="Collection not found")

    clash = _named(db, payload.name, other_than=collection_id)
    if clash is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A collection with that name already exists.",
        )

    collection.name = payload.name
    db.commit()
    db.refresh(collection)
    return _out(collection, shelving.counts.get(collection.id, 0), current_user)


@router.put("/{collection_id}/prefix", response_model=CollectionOut)
@refuses(404)
def set_collection_prefix(
    collection_id: RowId,
    payload: CollectionPrefixIn,
    db: DbSession,
    current_user: CurrentUser,
) -> CollectionOut:
    """Set the call number prefix of one collection, or clear it with a null.

    Any member, as a rename: it moves no book and another member undoes it.
    The same 404 as a rename for a collection this caller may not be told
    about, since the response carries its name.
    """
    shelving = Shelving.seen_by(db, current_user.id)
    collection = shelving.resolve(collection_id)
    if collection is None:
        raise HTTPException(status_code=404, detail="Collection not found")

    collection.call_number_prefix = payload.call_number_prefix
    db.commit()
    db.refresh(collection)
    return _out(collection, shelving.counts.get(collection.id, 0), current_user)


@router.put("/{collection_id}/access", response_model=CollectionOut)
@refuses(404)
def set_collection_access(
    collection_id: RowId,
    payload: CollectionAccessIn,
    db: DbSession,
    current_user: Annotated[User, Depends(require_admin)],
) -> CollectionOut:
    """Mark how the library handles every copy filed in one collection.

    **Admin only, unlike a rename or filing a copy**, which stay any member's:
    the mark changes what every member's desk does with every copy on the
    shelf, including copies filed there later, and one member should not
    decide that for the library. Filing into a reserved collection changes
    nobody's sight, so it needs no admin (`enums.CollectionAccess`).

    The same 404 as a rename for a collection this admin may not be told
    about, because the response carries its name.

    **A 409 for marking a shelf restricted while a copy on it is out**
    (`_refuse_hiding_a_loan`), **or while a move rule names it, to or from**
    (`_refuse_restricting_a_moving_shelf`).
    """
    shelving = Shelving.seen_by(db, current_user.id)
    collection = shelving.resolve(collection_id)
    if collection is None:
        raise HTTPException(status_code=404, detail="Collection not found")

    _refuse_hiding_a_loan(db, collection, payload.access)
    _refuse_restricting_a_moving_shelf(db, collection, payload.access)
    collection.access = payload.access
    db.commit()
    db.refresh(collection)
    return _out(collection, shelving.counts.get(collection.id, 0), current_user)


def _refuse_hiding_a_loan(db: Session, collection: Collection, access: CollectionAccess) -> None:
    """Refuse marking `collection` restricted while any copy filed on it is on loan.

    The mark takes every copy on the shelf out of every member's sight, so an
    open loan of one would vanish from its borrower's and its lender's lists
    with no error, and a restricted copy is never lent (`lending.is_restricted`),
    so the loan could not be renewed either. `shelf.lent_from` reads past a
    viewer for that reason and answers a boolean only.
    """
    if access == CollectionAccess.RESTRICTED and lent_from(db, collection.id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "A copy on this shelf is out on loan. Mark it restricted once it is back.",
                "code": LENT_FROM,
            },
        )


def _refuse_restricting_a_moving_shelf(db: Session, collection: Collection, access: CollectionAccess) -> None:
    """Refuse marking `collection` restricted while a move rule names it, as
    its destination (`MOVED_TO`) or as its source (`MOVES_ON`).

    Into it, the ticker would take copies out of every member's sight; out of
    it, the ticker would show every member copies an admin had kept from them.
    Either way with nobody deciding so for each, which is why a rule may not
    name a restricted shelf at either end in the first place: the destination
    by the owner (Q350), the source by the same reasoning."""
    if access != CollectionAccess.RESTRICTED:
        return
    if collection.moves_to_collection_id is not None:
        _refuse_with(MOVES_ON, "This collection's copies move on by themselves. Stop that move first.")
    if db.scalar(select(Collection.id).where(Collection.moves_to_collection_id == collection.id).limit(1)):
        _refuse_with(MOVED_TO, "Another collection's copies move to this one. Stop that move first.")


def _refuse_with(code: str, message: str) -> NoReturn:
    """The 409 a move rule's refusal answers, with its `detail.code`."""
    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"message": message, "code": code})


@router.put("/{collection_id}/moves", response_model=CollectionOut)
@refuses(404)
def set_collection_moves(
    collection_id: RowId,
    payload: CollectionMovesIn,
    db: DbSession,
    current_user: Annotated[User, Depends(require_admin)],
) -> CollectionOut:
    """Name where a copy filed in one collection moves by itself, and after how
    many days since it was added, or stop it with both null (ticket 869).

    **Admin only**, for `set_collection_access`'s reason: the rule refiles
    every copy on the shelf, a member's own included. The ticker makes each
    move (`ageing.move_aged`).

    A 404 for a collection, either one, this admin may not be told about. A
    409 for a destination that is the collection itself (`MOVES_TO_ITSELF`),
    for a restricted collection at either end (`MOVES_FROM_RESTRICTED`,
    `MOVES_TO_RESTRICTED`; the destination by the owner, Q350, the source by the
    same reasoning): the ticker would hide or show copies
    with no person deciding so for each; or for a destination whose own rule
    leads back here (`MOVES_IN_A_LOOP`), which would move the same copies round
    on every tick. Stopping a rule is never refused.
    """
    shelving = Shelving.seen_by(db, current_user.id)
    collection = shelving.resolve(collection_id)
    if collection is None:
        raise HTTPException(status_code=404, detail="Collection not found")
    destination_id = payload.moves_to_collection_id
    if destination_id is not None:
        _refuse_the_rule(db, shelving, collection, destination_id)
    collection.moves_after_days = payload.moves_after_days
    collection.moves_to_collection_id = destination_id
    db.commit()
    db.refresh(collection)
    return _out(collection, shelving.counts.get(collection.id, 0), current_user)


def _refuse_the_rule(db: Session, shelving: Shelving, collection: Collection, destination_id: int) -> None:
    """The 404 or a 409 `set_collection_moves` names, for a rule it may not take."""
    destination = shelving.resolve(destination_id)
    if destination is None:
        raise HTTPException(status_code=404, detail="Collection not found")
    code = _rule_refusal(db, collection, destination)
    if code is not None:
        _refuse_with(code, _RULE_REFUSALS[code])


def _rule_refusal(db: Session, collection: Collection, destination: Collection) -> str | None:
    """Which 409 code a rule from `collection` to `destination` meets, or None."""
    if destination.id == collection.id:
        return MOVES_TO_ITSELF
    if collection.access == CollectionAccess.RESTRICTED:
        return MOVES_FROM_RESTRICTED
    if destination.access == CollectionAccess.RESTRICTED:
        return MOVES_TO_RESTRICTED
    if ageing.leads_back(db, collection.id, destination.id):
        return MOVES_IN_A_LOOP
    return None


def _the_existing_one(db: Session, existing: Collection, current_user: User) -> CollectionOut:
    """The collection a create named, or the rename's 409 for one this caller
    may not be told about: a restricted collection is never named to a non
    admin (`shelving.Shelving`), and the row carries its stored name."""
    shelving = Shelving.seen_by(db, current_user.id)
    if existing.access == CollectionAccess.RESTRICTED and not current_user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A collection with that name already exists.",
        )
    return _out(existing, shelving.counts.get(existing.id, 0), current_user)


def _out(collection: Collection, book_count: int, caller: User) -> CollectionOut:
    """One collection as the caller reads it, with the count of its books the
    caller may see, which the caller works out through `Shelving`.

    The one place `CollectionOut` is built, so a field added to it is written
    once rather than at every route. The move rule is an admin's alone, as
    `CollectionOut` says.
    """
    return CollectionOut(
        id=collection.id,
        name=collection.name,
        book_count=book_count,
        access=collection.access,
        moves_after_days=collection.moves_after_days if caller.is_admin else None,
        moves_to_collection_id=collection.moves_to_collection_id if caller.is_admin else None,
        call_number_prefix=collection.call_number_prefix,
    )


@router.delete("/{collection_id}", status_code=status.HTTP_204_NO_CONTENT)
@refuses(404)
def delete_collection(
    collection_id: RowId,
    db: DbSession,
    current_user: Annotated[User, Depends(require_admin)],
) -> None:
    """Remove a collection. Its books are unfiled, never deleted.

    Deleting a restricted one shows every copy on it that is not private to
    every member, as opening it would; `harvest` settles their OAI records.

    **Admin only, and deliberately asymmetric with creating one**, exactly like
    `DELETE /api/books/tags/{id}`. Creating is additive and undone by deleting;
    deleting empties a shelf label off every book in the house at once, with no
    undo, and one member should not be able to unpick the library's filing on
    their own.

    Nothing here nulls the column by hand, and two things do it instead. The
    ORM nulls the loaded children, which is what this delete actually emits;
    `books.collection_id` is also `ON DELETE SET NULL`, which is what covers a
    restore or a statement run by hand, neither of which passes through here.
    The second is the one worth keeping: a row left pointing at a destroyed
    collection is a dangling foreign key, and it is also why
    `PRAGMA foreign_keys=ON` is load bearing here.

    **Deliberately not gated on `shelving.Shelving`, unlike the rename beside
    it, and the reason is what gating would cost.** An admin has no privilege
    over another member's private books, so a collection holding only those is
    one no admin may be told about; refusing the delete there would make it
    permanently undeletable while it still holds its name against
    `uq_collections_name_folded`, and the only symptom would be a 409 nobody
    can explain. What the ungated 404-or-204 discloses is an id, to an admin,
    with no name in the response. That is the smaller of the two, and it is a
    choice rather than an oversight.

    **Its overdue fee rules are superseded in the same transaction**
    (`fees.collection_gone`), since `fee_rules.collection_id` has no foreign
    key and a rule must not outlive the shelf it names. **Its loan terms are
    deleted** (`circulation.collection_gone`), so its copies read their
    category's terms. **A move rule naming it as its destination is cleared**
    (`ageing.collection_gone`), so the shelf it emptied keeps its copies.
    """
    collection = db.get(Collection, collection_id)
    if collection is None:
        raise HTTPException(status_code=404, detail="Collection not found")

    fees.collection_gone(db, collection.id, datetime.now(UTC).replace(tzinfo=None))
    circulation.collection_gone(db, collection.id)
    ageing.collection_gone(db, collection.id)
    db.delete(collection)
    db.commit()
