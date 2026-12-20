"""The staff action log: who changed what about a patron, a loan or a setting,
and when, with the value before and after (ticket 890, owners Q404 and Q406).

**What is logged**: a due date typed on an open loan (`lending.redate`, which
Q389 kept for this log), a return and a renewal by staff
(`lending.give_back`, `lending.extend`), each naming the loan and never its
borrower, so a patron's "forget my returned loans" still forgets; a patron
registered, an edit of a patron's record, one by one or in a batch, a
replaced card, a guarantor named or taken away, a registration renewed, an
account closed, and an erasure; and a setting changed, by its name, or by the
request where its route names none (`settings_route`). The credential key and
a stored login, a catalogue's or an OPDS server's, are settings, logged by the
request and never the phrase or the login. So is the provider list: resetting
it, and picking or dropping a registry catalogue, write the settings store and
are logged by the request, their detail in `roster_log`.
**What is not**: a lend, which the loan row keeps with who
(`loaned_by_user_id`); a renewal a patron makes of their own loan, which no
staff member made; a fee, which the fee log (`fees.log`) keeps with who, when
and the amount; the rest of the catalogue configuration, a source's own bounds
(a fork), which `roster_log` keeps, and an OPDS server, whose login goes
with it when it is moved or removed; the
catalogue and membership configuration `auth.settings_admin` names; a
patron note, whose row keeps who wrote it and when, and whose text is free
and about the person, which no entry here may hold; and
an invite or reset code, whose row keeps who issued it and when, and whose
code is a secret no log may hold.

**A value that would name the person is withheld** (`WITHHELD`): a name, a
contact detail, a card number and the fields an admin defined are logged as
changed with no value, as the contact notice names them (Q134). With the
patron named by id only (Q404), an erasure leaves the patron's entries with
no person in them, and takes the erased id out of every guarantor entry, so
no entry ties a living patron to them. **A loan's entries name no patron**:
the open loan names its borrower while it matters, and forgetting or the
retention cuts that link as it would without the log.

**Kept `KEPT_DAYS`, then deleted by `prune`** (Q404), which the loan
retention job runs (`circulation.prune`) whatever loan period it applies.

**Every writer adds and does not commit**, `settings_route` aside, for `roster_log`'s reason: the
entry belongs to the change it describes, so both land or neither does.
"""

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Any, Final, cast

from sqlalchemy import CursorResult, delete, event, func, or_, select, update
from sqlalchemy.orm import ORMExecuteState, Session, SessionTransaction

from enums import StaffAction
from models import Loan, Patron, PatronFieldValue, StaffActionEntry

#: How long an entry is kept: twelve months (owner, Q404).
KEPT_DAYS: Final = 365

#: The patron's columns an edit is compared on, in the order their rows are
#: written, then the fields an admin defined as one, `extra_fields`.
PATRON_FIELDS: Final = (
    "card_number",
    "surname",
    "given_names",
    "preferred_name",
    "email",
    "phone",
    "street",
    "house_number",
    "postcode",
    "city",
    "expires_on",
    "category_id",
    "fee_exempt",
    "forgets_returned_loans",
    "wants_pickup_mail",
    "wants_due_soon_mail",
    "wants_expiry_mail",
    "guarantor_id",
)

#: The fields logged as changed with no value, since a value would name the
#: person (Q404): a name, a contact detail, the card number, and the fields
#: an admin defined, which may hold anything.
WITHHELD: Final = frozenset(
    {
        "card_number",
        "surname",
        "given_names",
        "preferred_name",
        "email",
        "phone",
        "street",
        "house_number",
        "postcode",
        "city",
        "extra_fields",
    }
)

#: The field a due date edit names.
DUE_AT: Final = "due_at"

#: The field a guarantor named or taken away names, its values patron ids.
GUARANTOR: Final = "guarantor_id"


def patron_snapshot(db: Session, patron: Patron) -> dict[str, object]:
    """The patron's logged fields as they stand, for `patron_edited` to compare.

    **Flushes first**: the session does not autoflush, so a value of a field
    an admin defined, written before this second snapshot, would otherwise
    read as unchanged.
    """
    db.flush()
    taken: dict[str, object] = {field: getattr(patron, field) for field in PATRON_FIELDS}
    taken["extra_fields"] = tuple(
        db.execute(
            select(PatronFieldValue.field_id, PatronFieldValue.value)
            .where(PatronFieldValue.patron_id == patron.id)
            .order_by(PatronFieldValue.field_id)
        ).tuples()
    )
    return taken


def patron_edited(
    db: Session,
    patron_id: int,
    before: Mapping[str, object],
    after: Mapping[str, object],
    by_user_id: int,
    at: datetime,
) -> None:
    """Add one entry per field whose value moved between the two sides; none where none did.

    A field on one side only is not compared, so a batch passes the fields
    it sets and no more.
    """
    for field, old, new in _moved(before, after):
        db.add(
            _entry(
                StaffAction.PATRON_EDITED,
                by_user_id,
                at,
                patron_id=patron_id,
                field=field,
                before=_value(field, old),
                after=_value(field, new),
            )
        )


def due_date_edited(db: Session, loan: Loan, due: datetime, by_user_id: int, at: datetime) -> None:
    """Add the entry for a due date staff typed on `loan`, read before it is written:
    the date it had, null for a loan due never, and `due`. **Names no patron**,
    as the module docstring says why."""
    db.add(_due_entry(StaffAction.DUE_DATE_EDITED, loan.id, loan.due_at, due, by_user_id, at))


def loan_returned(db: Session, loan_id: int, by_user_id: int, at: datetime) -> None:
    """Add the entry for a loan staff took back: the loan, and no patron."""
    db.add(_entry(StaffAction.LOAN_RETURNED, by_user_id, at, patron_id=None, loan_id=loan_id))


def loan_renewed(
    db: Session, loan_id: int, due_from: datetime | None, due_to: datetime, by_user_id: int, at: datetime
) -> None:
    """Add the entry for a loan staff renewed: the loan, its due date before
    and after, and no patron."""
    db.add(_due_entry(StaffAction.LOAN_RENEWED, loan_id, due_from, due_to, by_user_id, at))


def patron_created(db: Session, patron_id: int, by_user_id: int, at: datetime) -> None:
    """Add the entry for a patron registered: the new patron's id, and no field."""
    db.add(_entry(StaffAction.PATRON_CREATED, by_user_id, at, patron_id=patron_id))


def account_closed(db: Session, patron_id: int, by_user_id: int, at: datetime) -> None:
    """Add the entry for a patron's account closed: the patron's id, and no field."""
    db.add(_entry(StaffAction.ACCOUNT_CLOSED, by_user_id, at, patron_id=patron_id))


def settings_changed(
    db: Session,
    before: Mapping[str, object],
    after: Mapping[str, object],
    by_user_id: int,
    at: datetime,
    *,
    with_values: bool,
) -> None:
    """Add one entry per setting whose value moved between the two sides, by
    its name; none where none did. A field on one side only is not compared.

    **`with_values` only for settings that hold a number, a date or a
    switch**: any other may be a secret, an address or free text, and is
    logged by name alone.
    """
    for setting, old, new in _moved(before, after):
        db.add(
            _entry(
                StaffAction.SETTING_CHANGED,
                by_user_id,
                at,
                patron_id=None,
                field=setting,
                before=_value(setting, old) if with_values else None,
                after=_value(setting, new) if with_values else None,
            )
        )


@contextmanager
def settings_route(db: Session, by_user_id: int, route: str) -> Iterator[None]:
    """**The seam every settings write route shares** (Q406, through
    `auth.SettingsAdmin`): run the route's body, then, where it kept a write
    and kept no entry naming its settings, add one entry naming the request by
    its method and path, ids included, and commit.

    A write is a row added, deleted or changed in a flush, or a bulk insert,
    update or delete, except a row of this log the route added to the session;
    a naming entry is one added by `settings_changed`. Each counts for the
    transaction it was made in: a savepoint released hands what it carried to
    the transaction around it, a rollback, of a savepoint or of the outer
    transaction, discards what that transaction carried, and only an outer
    commit keeps it. A write kept outside the database the route reports
    (`moved_outside`) counts as kept and unnamed. A setting written back with
    the value it held changes nothing and is not logged.

    **A body that returns**: what its open transaction carries counts as kept,
    since the seam's commit carries it when the seam logs; when the seam does
    not log, the open transaction is left to the route. **A body that raises**:
    its open transaction counts for nothing; where it kept a write and no
    naming entry, its open transaction is rolled back and its request is
    logged before the raise leaves.
    """
    watch = _Watch()
    db.info.pop(_MOVED_OUTSIDE, None)
    _listen(db, watch, event.listen)
    try:
        yield
    except BaseException:
        if watch.unnamed(_stop_watching(db, watch), open_too=False):
            db.rollback()
            _log_the_request(db, by_user_id, route)
        raise
    if watch.unnamed(_stop_watching(db, watch), open_too=True):
        _log_the_request(db, by_user_id, route)


def _listen(db: Session, watch: _Watch, how: Callable[..., None]) -> None:
    """Add `watch`'s listeners to `db` (`event.listen`), or take them off (`event.remove`)."""
    how(db, "before_flush", watch.flushing)
    how(db, "do_orm_execute", watch.executing)
    how(db, "after_transaction_create", watch.beginning)
    how(db, "after_commit", watch.committing)
    how(db, "after_transaction_end", watch.ending)


def _stop_watching(db: Session, watch: _Watch) -> bool:
    """Stop `watch`, and answer whether the route reported a write outside."""
    _listen(db, watch, event.remove)
    return bool(db.info.pop(_MOVED_OUTSIDE, False))


def _log_the_request(db: Session, by_user_id: int, route: str) -> None:
    at = datetime.now(UTC).replace(tzinfo=None)
    db.add(_entry(StaffAction.SETTING_CHANGED, by_user_id, at, patron_id=None, field=route))
    db.commit()


#: The key `moved_outside` marks the session with, for `settings_route` to read.
_MOVED_OUTSIDE: Final = "staff_log.moved_outside"


def moved_outside(db: Session) -> None:
    """Tell `settings_route` that this request changed a setting kept outside
    the database, the credential key, which no flush shows it."""
    db.info[_MOVED_OUTSIDE] = True


class _Carried:
    """What one transaction carries: a write, a naming entry, and whether its
    commit ran. `transaction` is the savepoint, or None for the outer one."""

    def __init__(self, transaction: SessionTransaction | None) -> None:
        self.transaction = transaction
        self.moved = False
        self.named = False
        self.committed = False


class _Watch:
    """What a settings route kept: a write (`kept`) and a naming entry
    (`named`), each counted once an outer commit carried it, from a stack of
    the transactions still open, the outer one at the bottom.

    The outer frame stands for whichever outer transaction runs next, so a
    write seen before the session begins one is carried by it. A savepoint
    begun before the watch has no frame: its writes count for the frame below.
    """

    def __init__(self) -> None:
        self.kept = False
        self.named = False
        self._open = [_Carried(None)]

    def unnamed(self, outside: bool, *, open_too: bool) -> bool:
        """Whether a write was kept and no naming entry was: a write outside or
        one an outer commit carried, and with `open_too`, one a transaction
        still open carries, which the seam's own commit would keep."""
        frames = self._open if open_too else []
        moved = outside or self.kept or any(t.moved for t in frames)
        return moved and not (self.named or any(t.named for t in frames))

    def beginning(self, _session: Session, transaction: SessionTransaction) -> None:
        if transaction.nested:
            self._open.append(_Carried(transaction))

    def committing(self, session: Session) -> None:
        # Fires for a savepoint released and an outer commit alike, before the
        # transaction ends; the savepoint is still the session's nested one.
        committed = session.get_nested_transaction()
        for carried in self._open:
            if carried.transaction is committed:
                carried.committed = True

    def ending(self, _session: Session, transaction: SessionTransaction) -> None:
        # Fires on every end, a commit, a rollback, a rollback whose database
        # call raised and `Session.close()`; only a commit marked it kept. A
        # flush's own subtransaction is neither nested nor outer and is skipped.
        if transaction.nested and self._open[-1].transaction is transaction:
            _hand_on(self._open.pop(), self._open[-1])
        elif transaction.parent is None:
            outer = self._open[0]
            if outer.committed:
                self.kept = self.kept or outer.moved
                self.named = self.named or outer.named
            self._open = [_Carried(None)]

    def flushing(self, session: Session, _context: object, _instances: object) -> None:
        top = self._open[-1]
        for row in session.new:
            if isinstance(row, StaffActionEntry):
                top.named = top.named or row.action == StaffAction.SETTING_CHANGED
            else:
                top.moved = True
        changed = (row for row in session.dirty if session.is_modified(row))
        top.moved = top.moved or bool(session.deleted) or any(changed)

    def executing(self, state: ORMExecuteState) -> None:
        top = self._open[-1]
        top.moved = top.moved or state.is_insert or state.is_update or state.is_delete


def _hand_on(savepoint: _Carried, around: _Carried) -> None:
    """A savepoint ended: if it was released, the transaction around it now
    carries what it carried."""
    if savepoint.committed:
        around.moved = around.moved or savepoint.moved
        around.named = around.named or savepoint.named


def patron_erased(db: Session, patron_id: int, by_user_id: int, at: datetime) -> None:
    """Add the entry for an erasure: the patron's id, and no field.

    **Takes the erased patron out of every guarantor entry first** (Q404):
    their id as another patron's guarantor, and the guarantor named on their
    own entries, so no entry left ties a living patron to them. Their own
    entries keep their id, which names nobody once the record is gone.
    """
    erased = str(patron_id)
    guarantor = StaffActionEntry.field == GUARANTOR
    for side in (StaffActionEntry.before, StaffActionEntry.after):
        named = or_(side == erased, StaffActionEntry.patron_id == patron_id)
        cleared = update(StaffActionEntry).where(guarantor, named).values({side.key: None})
        db.execute(cleared.execution_options(synchronize_session=False))
    db.add(_entry(StaffAction.PATRON_ERASED, by_user_id, at, patron_id=patron_id))


def prune(db: Session, now: datetime) -> int:
    """Delete the entries older than `KEPT_DAYS`, and say how many. Does not commit."""
    cutoff = now - timedelta(days=KEPT_DAYS)
    stale = delete(StaffActionEntry).where(StaffActionEntry.at < cutoff)
    return cast(CursorResult[Any], db.execute(stale.execution_options(synchronize_session=False))).rowcount


def page(db: Session, offset: int, limit: int) -> tuple[list[StaffActionEntry], int]:
    """One page of entries, newest first, and how many there are.

    Ordered by id, insertion order, so the rows of one edit, which share
    their `at`, keep the order they were written in.
    """
    total = db.scalar(select(func.count()).select_from(StaffActionEntry)) or 0
    newest = select(StaffActionEntry).order_by(StaffActionEntry.id.desc())
    rows = db.scalars(newest.offset(offset).limit(limit))
    return list(rows), total


def withheld(entry: StaffActionEntry) -> bool:
    """Whether the entry's values were withheld rather than empty."""
    return entry.field in WITHHELD


def _entry(
    action: StaffAction,
    by_user_id: int,
    at: datetime,
    *,
    patron_id: int | None,
    loan_id: int | None = None,
    field: str | None = None,
    before: str | None = None,
    after: str | None = None,
) -> StaffActionEntry:
    return StaffActionEntry(
        at=at,
        by_user_id=by_user_id,
        action=action,
        patron_id=patron_id,
        loan_id=loan_id,
        field=field,
        before=before,
        after=after,
    )


def _moved(before: Mapping[str, object], after: Mapping[str, object]) -> Iterator[tuple[str, object, object]]:
    """Each field on both sides whose value differs: its name, the old and the new."""
    return (
        (field, old, after[field]) for field, old in before.items() if field in after and after[field] != old
    )


def _due_entry(
    action: StaffAction,
    loan_id: int,
    due_from: datetime | None,
    due_to: datetime,
    by_user_id: int,
    at: datetime,
) -> StaffActionEntry:
    return _entry(
        action,
        by_user_id,
        at,
        patron_id=None,
        loan_id=loan_id,
        field=DUE_AT,
        before=_value(DUE_AT, due_from),
        after=_value(DUE_AT, due_to),
    )


def _value(field: str, value: object) -> str | None:
    """`value` as the log keeps it: None where it is withheld or empty, a
    date in ISO 8601, a time in ISO 8601 marked UTC, a switch
    as `true` or `false`, an id as digits."""
    if field in WITHHELD or value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        return _iso_utc(value)
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _iso_utc(value: datetime) -> str:
    """A naive UTC time as ISO 8601 with its `Z`, so a reader in another zone
    does not read it as its own local time."""
    return f"{value.isoformat()}Z"
