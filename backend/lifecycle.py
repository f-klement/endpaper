"""The patron lifecycle: a lapsed patron is locked, then anonymised, then deleted.

Ticket 875, owner Q400. **Off until an admin switches it on**, and only in
library mode. Once on, the hourly ticker runs `run`, which takes each patron
lapsed past a stage's months to that stage:

| Stage | Default | What it does |
|---|---|---|
| lock | 24 months | `locked_at`: their sign in and the validation door refuse them, and their sessions end |
| anonymise | 30 months | `patrons.anonymise`: the row keeps no person, only what the statistics read |
| delete | 36 months | `patrons.erase`, the one erasure |

**Lapsed** is nothing since the stage's cutoff that shows the patron using
the library: no loan issued or returned, fee paid, registration renewed or
door validation (`Patron.last_active_at`, `lending.patron_seen`), no sign in
(`PatronAccount.last_sign_in_at`) and no enrolment. **Skipped at every
stage** is a patron with a loan still out, a pickup live, a hold waiting or a
fee left owing, and a guarantor any of whose children (Q403) is busy or not
lapsed at that stage: the guarantor answers for the child and pays their
fees, so erasing them would leave a child in use with nobody to ask. A
skipped patron is taken up again on the tick after the reason ends.

The deepest stage a patron has reached is the one applied, so a library
switching it on over years of lapsed patrons deletes those past 36 months
outright rather than walking them through the earlier two. Past `BATCH` a
tick, those left over are anonymised and locked on the way, and deleted on a
later tick.
"""

import calendar
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from sqlalchemy import exists, func, select, true, update
from sqlalchemy.orm import Session, aliased
from sqlalchemy.orm.util import AliasedClass
from sqlalchemy.sql.elements import ColumnElement

import database
import fees
import lending
import patrons
import settings_store
from enums import SettingKey
from models import Patron, PatronAccount, PatronSession
from schemas.settings import MAX_LIFECYCLE_MONTHS, MIN_LIFECYCLE_MONTHS

#: The most patrons one tick takes to each stage. A library switching it on
#: over a large register clears the backlog over the hours that follow rather
#: than in one long transaction, as `ageing.MOVE_BATCH` does.
BATCH: Final = 200


@dataclass(frozen=True)
class Periods:
    """How many months without a loan or a sign in each stage waits for."""

    lock: int
    anonymise: int
    delete: int


def periods(db: Session) -> Periods | None:
    """The periods in force, or None while the lifecycle is off or the mode is a household's."""
    switched_on = settings_store.get_bool(db, SettingKey.PATRON_LIFECYCLE_ENABLED)
    if not (settings_store.library_mode(db) and switched_on):
        return None
    return stored_periods(db)


def stored_periods(db: Session) -> Periods:
    """Each stage's months as stored, held within the bounds `SettingsUpdate` keeps.

    **Each key written at its read**, never passed in: the settings store's
    guard names the key of every read from the source, and a key in a
    parameter is one it cannot see.
    """
    bounds: Final = {"minimum": MIN_LIFECYCLE_MONTHS, "maximum": MAX_LIFECYCLE_MONTHS}
    return Periods(
        lock=settings_store.get_int(db, SettingKey.PATRON_LOCK_MONTHS, **bounds),
        anonymise=settings_store.get_int(db, SettingKey.PATRON_ANONYMISE_MONTHS, **bounds),
        delete=settings_store.get_int(db, SettingKey.PATRON_DELETE_MONTHS, **bounds),
    )


def run(db: Session, now: datetime) -> int:
    """Take every lapsed patron to the deepest stage they reached, up to `BATCH` a stage. Flushes.

    Returns how many patrons changed stage. The deletion first, so a patron
    past every stage is deleted and, within `BATCH`, never locked on the way.
    """
    current = periods(db)
    if current is None:
        return 0
    erased = _lapsed(db, _months_before(now, current.delete), true())
    patrons.erase(db, erased, now)
    anonymised = _lapsed(db, _months_before(now, current.anonymise), Patron.anonymised_at.is_(None))
    patrons.anonymise(db, anonymised, now)
    locked = _lapsed(
        db, _months_before(now, current.lock), Patron.locked_at.is_(None) & Patron.anonymised_at.is_(None)
    )
    _lock(db, locked, now)
    db.flush()
    return len(erased) + len(anonymised) + len(locked)


@dataclass(frozen=True)
class Reach:
    """How many patrons each stage would take now: the whole backlog, not one tick's `BATCH`."""

    lock: int
    anonymise: int
    delete: int

    @property
    def total(self) -> int:
        """Every patron the lifecycle would change, each counted at the one stage it reaches."""
        return self.lock + self.anonymise + self.delete


def reach(db: Session, months: Periods, now: datetime) -> Reach:
    """A dry run of `run` under `months`: what switching it on would do, for the admin to confirm.

    **Each patron counted once, at the deepest stage they reached**, as `run`
    applies it: one the delete stage takes is not also counted anonymised.
    Read whether the lifecycle is on or not, since it is asked before it is.
    """
    deleted = _eligible(_months_before(now, months.delete))
    anonymised = _eligible(_months_before(now, months.anonymise)) & ~deleted
    locked = _eligible(_months_before(now, months.lock)) & ~deleted & ~anonymised
    not_anonymised = Patron.anonymised_at.is_(None)

    return Reach(
        lock=_count(db, locked & Patron.locked_at.is_(None) & not_anonymised),
        anonymise=_count(db, anonymised & not_anonymised),
        delete=_count(db, deleted),
    )


def unlock(db: Session, patron: Patron, now: datetime) -> None:
    """Lift the lifecycle's lock, and count the admin seeing them as activity. Does not commit.

    **Stamped active, not only unlocked**: without it the next tick finds them
    as lapsed as before and locks them again within the hour.
    """
    patron.locked_at = None
    patron.last_active_at = now


def _months_before(now: datetime, months: int) -> datetime:
    """`now` moved back `months` calendar months, the day held to the month's last where it is shorter."""
    year, month = divmod(now.year * 12 + now.month - 1 - months, 12)
    day = min(now.day, calendar.monthrange(year, month + 1)[1])
    return now.replace(year=year, month=month + 1, day=day)


def _lapsed(db: Session, cutoff: datetime, stage: ColumnElement[bool]) -> list[int]:
    """Up to `BATCH` patrons seen last before `cutoff` and not yet at `stage`, skipping the busy ones.

    **One statement, the skip inside it**, so no list of ids is bound however
    many have lapsed, and a patron skipped for an old fine costs a probe, not
    a read of their ledger. **The rows are locked for the tick** where the
    database can (`database.hold_the_chosen`, PostgreSQL): a loan issued meanwhile
    stamps the row (`lending.patron_seen`), so either the tick waits for it
    and finds them seen, or the loan waits for the tick.
    """
    query = select(Patron.id).where(stage, _eligible(cutoff)).order_by(Patron.id).limit(BATCH)
    return database.hold_the_chosen(db, query)


def _eligible(cutoff: datetime) -> ColumnElement[bool]:
    """Seen last before `cutoff`, not busy, and no child busy or seen since: what `run` and `reach` share."""
    child = aliased(Patron)
    a_child_in_use = exists().where(
        child.guarantor_id == Patron.id, ~_seen_before(child, cutoff) | _busy(child)
    )
    return _seen_before(Patron, cutoff) & ~_busy(Patron) & ~a_child_in_use


def _count(db: Session, where: ColumnElement[bool]) -> int:
    """How many patrons `where` holds for."""
    return db.scalar(select(func.count()).select_from(Patron).where(where)) or 0


def _seen_before(patron: type[Patron] | AliasedClass[Patron], cutoff: datetime) -> ColumnElement[bool]:
    """Enrolled, last active and last signed in, every one before `cutoff`."""
    signed_in_since = exists().where(
        PatronAccount.patron_id == patron.id, PatronAccount.last_sign_in_at >= cutoff
    )
    return (
        (patron.enrolled_at < cutoff)
        & (patron.last_active_at.is_(None) | (patron.last_active_at < cutoff))
        & ~signed_in_since
    )


def _busy(patron: type[Patron] | AliasedClass[Patron]) -> ColumnElement[bool]:
    """A loan out, a pickup live, a hold waiting or a fee owing."""
    return lending.holding(patron.id) | fees.owing(patron.id)


def _lock(db: Session, ids: list[int], now: datetime) -> None:
    """Lock these patrons and end every session they hold, so a sign in already open stops too."""
    if not ids:
        return
    db.execute(
        update(Patron)
        .where(Patron.id.in_(ids))
        .values(locked_at=now)
        .execution_options(synchronize_session=False)
    )
    accounts = select(PatronAccount.id).where(PatronAccount.patron_id.in_(ids)).scalar_subquery()
    db.execute(
        update(PatronSession)
        .where(PatronSession.account_id.in_(accounts), PatronSession.ended_at.is_(None))
        .values(ended_at=now)
        .execution_options(synchronize_session=False)
    )
