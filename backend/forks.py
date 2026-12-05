"""A library's forks of seeded catalogue sources, and how they reach a request's plan.

**A fork is an overlay, never a copy.** It is a `catalogue_target_forks` row keyed by
the seeded `CatalogueSource`, holding only the fields it edits and no address, so a
forked source keeps its seeded address, its measured waivers and its shipped door
(`fetch.Door.SHIPPED`), and a correction to the seeded row reaches the fork with the
next release. The effective target is the seeded row with the overlay over it, built
at request time and handed to `sources.Plan.forked`, which `Plan.target` reads.

**Library mode only** (ticket 130): `fork`, `revert` and `reset` refuse outside it with
`NotInLibraryMode`, and `with_forks` reads no fork, so a household that once ran as a
library asks every source as shipped while its rows wait in the table.

`with_forks` is the one way a fork reaches a request, and `catalogue_access` its one
caller. Every write here records itself through `roster_log.record` in the same
transaction.
"""

import dataclasses
import logging
from types import MappingProxyType
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

import logs
import roster_log
import settings_store
import sources
import targets
from enums import CatalogueSource, RosterAction
from models import CatalogueTargetFork, User

logger = logging.getLogger(__name__)

#: The `targets.Target` fields a fork may change. Owner, Q214: the timeout alone,
#: anywhere up to `targets.TIMEOUT_CEILING_SECONDS`. Address, transport, indexes,
#: reader and the query shape decide where a request goes and what parses its
#: answer, which is a typed catalogue's question (ticket 131), not a fork's.
#: `sources.Plan.__post_init__` refuses a fork differing in any other field.
EDITABLE: Final[frozenset[str]] = frozenset({"timeout_seconds"})


class NotInLibraryMode(Exception):
    """A fork was written while library mode is off. The routes answer 404 first."""


def fork(db: Session, actor: User, source: CatalogueSource, *, timeout_seconds: float) -> targets.Target:
    """Give `source` this library's own timeout, and return the target it now asks.

    Writes the overlay row, records `FORKED` or `FORK_EDITED` with both bounds,
    and commits both. **Built through `dataclasses.replace` before anything is
    written**, so `targets.Target.__post_init__` refuses a bound outside (0,
    `TIMEOUT_CEILING_SECONDS`] with `ValueError` and nothing is stored. The
    bound the fork already holds writes and records nothing: the history lists
    changes, and that is none.
    """
    _refuse_outside_library_mode(db)
    effective = dataclasses.replace(targets.SEEDED[source], timeout_seconds=timeout_seconds)
    row = db.get(CatalogueTargetFork, source.value)
    if row is not None and row.timeout_seconds == timeout_seconds:
        return effective
    before = None if row is None else {"timeout_seconds": row.timeout_seconds}
    if row is None:
        row = CatalogueTargetFork(source=source.value, timeout_seconds=timeout_seconds)
        db.add(row)
    else:
        row.timeout_seconds = timeout_seconds
    roster_log.record(
        db,
        actor=actor,
        action=RosterAction.FORKED if before is None else RosterAction.FORK_EDITED,
        subject=source.value,
        before=before,
        after={"timeout_seconds": timeout_seconds},
    )
    db.commit()
    return effective


def revert(db: Session, actor: User, source: CatalogueSource) -> None:
    """Drop `source`'s fork, so it runs on the shipped row again.

    Records `FORK_REVERTED` with the dropped bound and commits both. Reverting
    a source with no fork changes nothing and records nothing.
    """
    _refuse_outside_library_mode(db)
    row = db.get(CatalogueTargetFork, source.value)
    if row is None:
        return
    roster_log.record(
        db,
        actor=actor,
        action=RosterAction.FORK_REVERTED,
        subject=source.value,
        before={"timeout_seconds": row.timeout_seconds},
        after=None,
    )
    db.delete(row)
    db.commit()


def reset(db: Session, actor: User, stored: sources.Plan) -> None:
    """Drop every fork and record `LIST_RESET`, **uncommitted**.

    The caller writes `sources.DEFAULT_PLAN` over `stored` and commits all
    three together; `routers.settings` does, through its one settings writer.
    The record holds the plan and the forks it replaced, so the history can
    say what the measured default was a return from. Registry picks and typed
    catalogues are additions rather than deviations from the seed, so a reset
    leaves them. A reset from the measured default itself records nothing: the
    history lists changes, and that is none.
    """
    _refuse_outside_library_mode(db)
    rows = list(db.scalars(select(CatalogueTargetFork)))
    if not rows and stored.preferences == sources.DEFAULT_PLAN.preferences:
        return
    roster_log.record(
        db,
        actor=actor,
        action=RosterAction.LIST_RESET,
        subject=None,
        before={**sources.serialise(stored), "forks": {row.source: row.timeout_seconds for row in rows}},
        after={**sources.serialise(sources.DEFAULT_PLAN), "forks": {}},
    )
    for row in rows:
        db.delete(row)


def with_forks(db: Session, plan: sources.Plan) -> sources.Plan:
    """`plan` with this library's forks in `sources.Plan.forked`.

    **Inert outside library mode**: the plan comes back as it went in. A row
    keyed by a source this build does not know is ignored, so an archive from
    a newer release restores; a row whose bound this build's `Target` refuses
    is skipped with a log line, never raised inside a request.
    """
    rows = list(db.scalars(select(CatalogueTargetFork)))
    if not rows or not settings_store.library_mode(db):
        return plan
    forked = dict(pair for row in rows if (pair := _effective(row)) is not None)
    return dataclasses.replace(plan, forked=MappingProxyType(forked))


def _effective(row: CatalogueTargetFork) -> tuple[CatalogueSource, targets.Target] | None:
    """The source and effective target one row names, or None to skip it.

    The bound is read off the row and the rest off the **current** seed, so a
    seed corrected by a later release reaches the fork.
    """
    try:
        source = CatalogueSource(row.source)
        return source, dataclasses.replace(targets.SEEDED[source], timeout_seconds=row.timeout_seconds)
    except ValueError, KeyError:
        logger.warning(
            "Ignoring the stored fork of %r: this build cannot ask it",
            row.source,
            extra=logs.event("catalogue_fork.ignored", source=row.source),
        )
        return None


def _refuse_outside_library_mode(db: Session) -> None:
    if not settings_store.library_mode(db):
        raise NotInLibraryMode("Forking a catalogue source needs library mode.")
