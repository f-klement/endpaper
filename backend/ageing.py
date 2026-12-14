"""A copy leaves a collection by itself after so many days.

A collection may name a destination and a number of days
(`models.Collection.moves_after_days`); the ticker moves each copy filed there
to the destination once that many days have passed since the copy was added,
counted in the library's calendar days (owner, Q350 and Q351). This is how a
New shelf empties itself. A move is a refile and nothing more: it writes the
copy's `collection_id` as a hand refile does, and the OAI datestamp follows
from the same flush (`harvest`).
"""

from datetime import UTC, datetime, time, timedelta
from typing import Final

from sqlalchemy import select, update
from sqlalchemy.orm import Session, aliased

import fees
from enums import CollectionAccess
from models import Collection
from shelf import aged_in

#: The most copies one tick moves, across every rule (Q3 of 869). A backlog,
#: such as the first tick after a rule is set on a full shelf, clears over the
#: hours that follow rather than in one long transaction.
MOVE_BATCH: Final = 500


def move_aged(db: Session, now: datetime) -> int:
    """Move up to `MOVE_BATCH` copies past their collection's days to its
    destination, and say how many. Flushes; the caller commits.

    The ticker runs it on its beat and `POST /api/loans/circulation/prune` runs
    it for a deployment without the ticker. A chain of rules may carry a copy
    more than one hop in one tick.
    """
    moved = 0
    for collection in _with_a_rule(db):
        moved += _move_from(db, collection, now, MOVE_BATCH - moved)
    db.flush()
    return moved


def _move_from(db: Session, collection: Collection, now: datetime, limit: int) -> int:
    """Move up to `limit` aged copies out of one collection, and say how many."""
    days, destination = collection.moves_after_days, collection.moves_to_collection_id
    if limit <= 0 or days is None or destination is None:
        return 0
    copies = aged_in(db, collection.id, _added_before(db, now, days), limit)
    for book in copies:
        book.collection_id = destination
    return len(copies)


def _with_a_rule(db: Session) -> list[Collection]:
    """Every collection that moves its copies on, in id order, save a rule with
    a restricted collection at either end.

    The routes refuse such a rule (the destination by the owner, Q350, the
    source by the same reasoning), but they read and then write
    with no lock, so two admins at once can still make one, and a restored
    archive writes the rule unchecked. Checked here at tick time, a rule like
    that moves nothing rather than hiding or showing copies every hour with
    nobody deciding so.
    """
    destination = aliased(Collection)
    query = (
        select(Collection)
        .join(destination, Collection.moves_to_collection_id == destination.id)
        .where(
            Collection.access != CollectionAccess.RESTRICTED.value,
            destination.access != CollectionAccess.RESTRICTED.value,
        )
        .order_by(Collection.id)
    )
    return list(db.scalars(query))


def _added_before(db: Session, now: datetime, days: int) -> datetime:
    """The naive UTC instant a copy added before has been in for `days` days:
    the start, in the library's zone, of the day after the last day such a
    copy was added. A copy added on the 1st with 30 days moves from the 31st.
    In UTC where the library names no zone."""
    zone = fees.zone(db) or UTC
    today = now.replace(tzinfo=UTC).astimezone(zone).date()
    first_too_recent = today - timedelta(days=days - 1)
    return datetime.combine(first_too_recent, time(), zone).astimezone(UTC).replace(tzinfo=None)


def leads_back(db: Session, source_id: int, destination_id: int) -> bool:
    """Whether moving from `source_id` to `destination_id` closes a loop: the
    destination's own rule, followed on, reaches the source again. A loop
    would move the same copies round it on every tick for ever."""
    seen = {source_id}
    current: int | None = destination_id
    while current is not None and current not in seen:
        seen.add(current)
        current = db.scalar(select(Collection.moves_to_collection_id).where(Collection.id == current))
    return current == source_id


def collection_gone(db: Session, collection_id: int) -> None:
    """Clear every rule naming this collection as its destination, before it is
    deleted (owner, Q350): both fields, since `ck_collections_moves_together`
    holds them as a pair, which is why the foreign key has no SET NULL."""
    db.execute(
        update(Collection)
        .where(Collection.moves_to_collection_id == collection_id)
        .values(moves_after_days=None, moves_to_collection_id=None)
        .execution_options(synchronize_session="fetch")
    )
