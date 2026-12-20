"""Overdue fees: which rule a loan follows, what a late return owes, and the
rule writes.

**Only in library mode, and only with a currency and a zone** (`in_force`). A
household meets none of it: every fee route is 404 there.

## Which rule a loan follows

`terms_for` is the one spelling of the precedence: **the no fees mark wins, then
the patron's category, then the copy's collection, then the default.** Who the
patron is outranks what they borrowed, so "children pay nothing" is one free
`(child, default)` rule and a reference shelf charging more for everybody else
stays one `(default, reference)` rule. A free rule is a found rule: it stops
the lookup and charges nothing, where a removed rule falls through.

## What a late return owes

`charge` is the arithmetic, with no database: whole calendar dates in the
library's zone, so a book back on its due date owes nothing whatever the hour
and a return past local midnight is one late day. Closed days come from the
opening hours (`OpeningHours.closed_on`). Nothing is a fraction, so nothing rounds.

## When it is written

A loan to a patron carries the rule it is charged under (`stamp`), taken at
issue and again at each renewal. While it is out and late, what it owes is
computed for an admin (`accruing`) and never stored; at a return, and before a
late loan is renewed, it is written as a fee (`freeze`), which never moves
again.

## The rules are append only

A change supersedes the current rule for its key and inserts the new one in the
caller's transaction (`set_rule`); a removal supersedes with no successor. A
retired category and a deleted collection supersede theirs the same way, so a
rule never outlives the key it names.

## Settling

What a patron owes is computed, never stored (`balance`): each fee less its
settlements, a voided receipt's left out. A payment (`pay`) writes a receipt
and one settlement per fee it reaches, oldest first unless fees are named; no
credit, so more than is owed refuses. A waiver forgives with a reason, a void
puts a receipt's payments back, and erasure writes the rest off. **Nothing
updates or deletes a ledger row** but the two anonymisers, erasure and the
retention (`anonymise_settled_before`), which clear the person and keep the
amounts. Every pay, waive and void holds the patron's row first
(`hold_patron`), so two desks settling one bill run in turn. So what was owed
at any past instant reads back exactly (`outstanding_at`), which the month end
snapshot and the statistics' money tab both read.

## The block

At or past the limit an admin sets (`block_at`), the desk refuses a checkout
until it is acknowledged (`at_the_limit`), and a member's lend by patron id
from the book page outright, since that page has nothing to acknowledge
with. A renewal at the desk is never refused, since refusing it adds late
days to a debt the patron is at the counter to discuss. The limit counts
what is owed and never the estimate.

## The yearly card fee

Charged by a gesture at the desk (`charge_card_fee`), never by a
ticker, at the amount of the patron's card fee rule then: their category's,
else the default's (`card_fee_rule_for`); the no fees mark stops it. One
unsettled card fee per patron. **Settled in full, it moves the registration
on a year** from the later of `expires_on` and today (`_extend_settled`); a
void reopening it moves the date back where nobody has edited it since, and
is refused while a later card fee's move carries on from it. The
record shows it due from `CARD_FEE_DUE_DAYS` before the registration ends
(`card_fees_due`). **A patron no card fee is charged to is renewed by staff
in one gesture** (`renew_free`, ticket 877), a year on by the same reckoning and from
the same `CARD_FEE_DUE_DAYS` before the end.

**Paying another patron's bill** (ticket 825's Pay row) is a `pay` against
the patron owed, with the payer noted on the receipt: the seam is `Payment`,
which would carry who paid, and `pay`'s lock and allocation stay as they are.
"""

import logging
import os
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import MAXYEAR, UTC, date, datetime, timedelta, tzinfo
from functools import cache
from pathlib import Path
from typing import Any, Final
from zoneinfo import ZoneInfo

from sqlalchemy import (
    Integer,
    Select,
    String,
    and_,
    case,
    exists,
    func,
    literal,
    null,
    or_,
    select,
    union_all,
    update,
)
from sqlalchemy import cast as cast_
from sqlalchemy.orm import InstrumentedAttribute, Session, aliased
from sqlalchemy.sql.elements import ColumnElement

import lending
import settings_store
import tallies
from database import log_on_commit
from enums import FeeKind, FeeLogEvent, FeePer, PaymentMethod, ReplacementSource, SettingKey, SettlementKind
from models import (
    FEE_CAP_MAX_MINOR,
    FEE_MAX_MINOR,
    FEE_REASON_MAX,
    Book,
    CardFeeRule,
    Fee,
    FeeRule,
    FeeSettlement,
    Loan,
    Patron,
    PatronCategory,
    Receipt,
    Refund,
    User,
    fold_category_name,
    settled_minor,
)
from money import EXPONENTS
from schemas.fees import CardFeeTermsIn, FeeTermsIn
from schemas.library import OpeningHours, zone_named

logger = logging.getLogger("endpaper.fees")

#: A rule's key: the patron category, then the collection, null for the default on either side.
type RuleKey = tuple[int | None, int | None]

_WEEK: Final = 7
#: How many days before a registration ends the record says its card fee is due.
CARD_FEE_DUE_DAYS: Final = 30


@dataclass(frozen=True)
class Charge:
    """What one stretch of a late loan owes, with the days a receipt names:
    "6 days late, 2 free"."""

    amount_minor: int
    late_days: int
    charged_days: int


def charge(
    rule: FeeRule,
    due: datetime,
    end: datetime,
    zone: ZoneInfo,
    closed: Callable[[date], bool],
    already_minor: int = 0,
) -> Charge:
    """What a loan due at `due` and late until `end` owes under `rule`.

    `due` and `end` are naive UTC, as the loan stores them. Late dates are the
    calendar dates in `zone` after the due date up to and including the end
    date; with `skip_closed_days`, those `closed` answers true for are not
    late. The first `grace_days` are free; a weekly rule charges each started
    week of the rest. With a cap, never more than what `already_minor`, the
    loan's earlier fees, leaves of it. A free rule owes nothing.
    """
    late = _late_dates(local_date(due, zone), local_date(end, zone))
    if rule.skip_closed_days:
        late = [day for day in late if not closed(day)]
    if rule.amount_minor is None:
        return Charge(amount_minor=0, late_days=len(late), charged_days=0)
    charged = max(0, len(late) - (rule.grace_days or 0))
    amount = _periods(charged, rule.per) * rule.amount_minor
    return Charge(
        amount_minor=_capped(amount, rule.cap_minor, already_minor), late_days=len(late), charged_days=charged
    )


def local_date(moment: datetime, zone: tzinfo) -> date:
    """The date a naive UTC `moment` falls on in `zone`: the library's day, for a fee or a card's expiry."""
    return moment.replace(tzinfo=UTC).astimezone(zone).date()


def _late_dates(due_on: date, end_on: date) -> list[date]:
    return [due_on + timedelta(days=n) for n in range(1, (end_on - due_on).days + 1)]


def _periods(charged_days: int, per: FeePer | None) -> int:
    """Days, or started weeks: eight charged days are two weeks."""
    return -(-charged_days // _WEEK) if per == FeePer.WEEK else charged_days


def _capped(amount: int, cap_minor: int | None, already_minor: int) -> int:
    if cap_minor is None:
        return amount
    return min(amount, max(0, cap_minor - already_minor))


def terms_for(
    rules: Iterable[FeeRule], exempt: bool, category_id: int | None, collection_id: int | None
) -> FeeRule | None:
    """The rule a loan to this patron of this copy is charged under, from the
    current `rules`, or None for nothing charged.

    The mark, then `(category, collection)`, `(category, default)`,
    `(default, collection)`, `(default, default)`; a key the patron or the copy
    does not have is skipped. A free rule found is returned, never passed over.
    """
    if exempt:
        return None
    current = {(rule.category_id, rule.collection_id): rule for rule in rules}
    for key in _precedence(category_id, collection_id):
        if key in current:
            return current[key]
    return None


def _precedence(category_id: int | None, collection_id: int | None) -> list[RuleKey]:
    """The keys in the order they are asked, each once: with no category the
    first two are the last two again."""
    keys: list[RuleKey] = [
        (category_id, collection_id),
        (category_id, None),
        (None, collection_id),
        (None, None),
    ]
    return list(dict.fromkeys(keys))


def currency(db: Session) -> str | None:
    """The library's currency, or None where none is chosen or the row names
    no code this release knows."""
    code = settings_store.get_raw(db, SettingKey.FEE_CURRENCY)
    return code if code in EXPONENTS else None


def zone(db: Session) -> ZoneInfo | None:
    """The library's time zone, or None where none is chosen or the row names
    no zone this image holds. The library profile is its one writer
    (`routers.library.set_library_profile`)."""
    return zone_named(settings_store.get_raw(db, SettingKey.LIBRARY_TIME_ZONE))


#: Where a Debian based image names its zone when `TZ` is unset.
_LOCALTIME: Final = Path("/etc/localtime")


def server_zone() -> ZoneInfo:
    """The zone this server runs in, by name: `TZ`, else the zone
    `/etc/localtime` links to, else UTC. What the library profile's editor
    offers where no zone is stored (owner, Q239 of ticket 848).

    **Read by name, never as an offset**, since an offset cannot say when
    summer time starts; a `TZ` naming no zone this image holds is skipped
    rather than trusted."""
    named = zone_named(os.environ.get("TZ", "").removeprefix(":"))
    if named is not None:
        return named
    target = str(_LOCALTIME.resolve()) if _LOCALTIME.is_symlink() else ""
    _, found, name = target.partition("/zoneinfo/")
    linked = zone_named(name) if found else None
    return linked or ZoneInfo("UTC")


def in_force(db: Session) -> bool:
    """Whether anything is charged: library mode, the switch, a currency and a
    zone. The settings route refuses the switch without either; asked
    again here so a row a restore or a hand edit left behind charges nothing."""
    return _terms(db) is not None


def currency_in_use(db: Session, *written_minor: int | None) -> bool:
    """Whether an amount would be read in a new currency: any rule ever
    written with an amount or a cap, any fee, or any of `written_minor`, the
    limit and the lost amounts the settings write leaves. Changing the currency then would make a 50 cent
    rule 50 yen, so the settings route refuses it instead.

    **The limit is the one written, not the one stored**: the write replaces
    it, so a change that clears it in the same request leaves nothing in the
    old currency. A limit sent beside a new code may have been typed in either,
    so it refuses.

    **A superseded rule counts**, because a rule carries no code of its own:
    an open loan stamped with a removed rule is charged under it at its return,
    and the history formats it in the currency of today. Neither is true of the
    stored amounts once the currency moves under them.
    """
    charging = db.scalar(
        select(FeeRule.id).where(FeeRule.amount_minor.is_not(None) | FeeRule.cap_minor.is_not(None)).limit(1)
    )
    card = db.scalar(select(CardFeeRule.id).where(CardFeeRule.amount_minor.is_not(None)).limit(1))
    charged = db.scalar(select(Fee.id).limit(1))
    return any(found is not None for found in (charging, card, charged, *written_minor))


def current_rules(db: Session) -> list[FeeRule]:
    """Every rule in force, one per key."""
    return list(db.scalars(select(FeeRule).where(FeeRule.superseded_at.is_(None))))


def set_rule(db: Session, key: RuleKey, terms: FeeTermsIn, by_user_id: int, now: datetime) -> FeeRule:
    """Supersede the current rule for `key` and insert `terms` in its place,
    in the caller's transaction. Flushed between, so the index never sees two
    current rules for one key."""
    _supersede(db, FeeRule, now, *_at(key))
    rule = FeeRule(
        category_id=key[0],
        collection_id=key[1],
        **terms.model_dump(),
        created_at=now,
        created_by_user_id=by_user_id,
    )
    db.add(rule)
    db.flush()
    return rule


def remove_rule(db: Session, key: RuleKey, now: datetime) -> None:
    """Supersede the current rule for `key` with no successor, where there is one."""
    _supersede(db, FeeRule, now, *_at(key))


def collection_gone(db: Session, collection_id: int, now: datetime) -> None:
    """Supersede every current rule naming a collection being deleted, in the
    delete's transaction, since `fee_rules.collection_id` has no foreign key."""
    _supersede(db, FeeRule, now, FeeRule.collection_id == collection_id)


def category_named(db: Session, name: str, other_than: int | None = None) -> int | None:
    """The id of the category not retired carrying this name, case folded as
    `fold_category_name` folds it, other than `other_than`; None for none.
    What a new name is checked against."""
    other = PatronCategory.id != (other_than or 0)
    return db.scalar(select(PatronCategory.id).where(_named(fold_category_name(name)), other))


def categories_named(db: Session, names: Collection[str]) -> dict[str, int]:
    """Each of `names` that `category_named` would find, by that name, with the
    id it would find, in one read: what the patron import's dialog preselects
    for each code of a file (`patron_import.preview`).

    Each distinct name is one bound parameter of a single IN, so the import's
    `MAX_ROWS` bounds the count; raised past the engine's limit (SQLite's
    32,766, Postgres's 65,535) a file of distinct codes would fail the read."""
    folded = {fold_category_name(name) for name in names}
    if not folded:
        return {}
    found = select(PatronCategory.name_folded, PatronCategory.id).where(_named(*folded))
    ids = {row.name_folded: row.id for row in db.execute(found)}
    return {name: ids[fold_category_name(name)] for name in names if fold_category_name(name) in ids}


def _named(*folded: str) -> ColumnElement[bool]:
    """A current category carrying one of these folded names: the one rule a
    name finds a category by. Both readers above take it, so a condition added
    here reaches the name check and the import's preselection alike."""
    return and_(PatronCategory.name_folded.in_(folded), PatronCategory.retired_at.is_(None))


def patrons_in(db: Session, category_id: int) -> int:
    """How many patrons carry this category."""
    return db.scalar(select(func.count()).select_from(Patron).where(Patron.category_id == category_id)) or 0


def retire(db: Session, category: PatronCategory, now: datetime) -> int:
    """Retire a category and supersede its rules of both kinds, or refuse: the
    count of its patrons where any is left, 0 once retired.

    Refused rather than moving its patrons to the default, which would change
    what a child is charged without anybody choosing it.
    """
    count = patrons_in(db, category.id)
    if count:
        return count
    category.retired_at = now
    _supersede(db, FeeRule, now, FeeRule.category_id == category.id)
    _supersede(db, CardFeeRule, now, CardFeeRule.category_id == category.id)
    return 0


def _at(key: RuleKey) -> tuple[ColumnElement[bool], ColumnElement[bool]]:
    """The two criteria naming one key, null matched as null."""
    category_id, collection_id = key
    return (
        FeeRule.category_id.is_(None) if category_id is None else FeeRule.category_id == category_id,
        FeeRule.collection_id.is_(None) if collection_id is None else FeeRule.collection_id == collection_id,
    )


def _supersede(
    db: Session, rules: type[FeeRule] | type[CardFeeRule], now: datetime, *criteria: ColumnElement[bool]
) -> None:
    """Stamp every current rule of `rules` matching `criteria` superseded,
    flushed so an insert after it never meets the one it replaces in the index."""
    db.execute(update(rules).where(*criteria, rules.superseded_at.is_(None)).values(superseded_at=now))
    db.flush()


def stamp(db: Session, loan: Loan, book: Book, *, suspends: bool) -> None:
    """Write on `loan` the rule it is charged under, at issue and at each renewal.

    **None where `suspends`**: the borrower's loan terms suspend a late return
    rather than charge it (owner, Q394 of ticket 858), never both, so such a
    loan owes no overdue fee and `circulation.suspend` suspends it instead.
    Required of every caller, so a new door decides rather than charges.

    `terms_for` over the rules current now, with the patron's mark and category
    as they stand now and the copy's collection, so a rule, a category or a
    mark changed while a loan is out moves it only at its next renewal (owner,
    Q70). Nothing is stamped where fees are not in force or the borrower is not
    a patron: a member or a typed name is never charged. **Nor on a reading
    room loan** (`Loan.in_building`, owner Q197 of ticket 848), so `freeze`
    writes nothing for one returned after closing: staff charge by hand where
    a patron took the copy home.
    """
    patron = None if loan.loaned_to_patron_id is None else db.get(Patron, loan.loaned_to_patron_id)
    rule = None
    if patron is not None and not loan.in_building and not suspends and _terms(db) is not None:
        rule = terms_for(current_rules(db), patron.fee_exempt, patron.category_id, book.collection_id)
    loan.fee_rule_id = None if rule is None else rule.id


def freeze(db: Session, loan: Loan, now: datetime, until: datetime | None = None) -> Fee | None:
    """Write what this late loan owes up to `until`, or `now` when none is
    given, and never past a claim (`late_until`), as an overdue fee charged
    at `now`, or nothing.

    **Called at a return, before a late loan is renewed or its due date is
    edited, and at a declare lost, and nowhere else**: without the second, the
    new due date would erase the late days already owed, and without the third
    a lost loan would owe nothing for the days it was late (owner, Q185).
    `tests/test_house_rules.py::TestEveryReturnAndRenewalFreezes` holds the
    callers. Nothing else ends a loan of a copy: a trash and a merge away
    refuse a copy that is out (owner, Q229). `until` is for a loan whose late
    days stopped before the clock did.

    Nothing where fees are not in force, the loan carries no rule or no due
    date, or the charge comes to nothing: a free rule, a return on time, days
    inside the grace, or a cap the loan's earlier fees have reached. Flushed
    for its id but not committed: the caller's transaction carries the fee with
    the return or the renewal, or neither.
    """
    terms = _terms(db)
    if terms is None or loan.fee_rule_id is None or loan.due_at is None or loan.loaned_to_patron_id is None:
        return None
    rule = db.get(FeeRule, loan.fee_rule_id)
    if rule is None:
        return None
    library_currency, library_zone = terms
    already = _frozen(db, [loan.id]).get(loan.id, 0)
    owed = charge(rule, loan.due_at, late_until(loan, until or now), library_zone, _closed_days(db), already)
    if owed.amount_minor == 0:
        return None
    fee = Fee(
        patron_id=loan.loaned_to_patron_id,
        loan_id=loan.id,
        kind=FeeKind.OVERDUE,
        currency=library_currency,
        amount_minor=min(owed.amount_minor, FEE_MAX_MINOR),
        late_days=owed.late_days,
        charged_days=owed.charged_days,
        fee_rule_id=rule.id,
        charged_at=now,
    )
    db.add(fee)
    # Flushed for its id, which `fee.charged` names so a waiver or a refund joins it.
    db.flush()
    _count_charged(db, fee)
    return fee


def late_until(loan: Loan, end: datetime) -> datetime:
    """Where this loan's late days stop: `end`, or the claim date when the
    borrower said it came back before then (owner, Q189 of ticket 844).

    **One place for every reader**, `freeze`, `accruing` and `circulation.suspend`, so the figure an
    admin sees on a claimed loan is the fee its return or its declare lost
    writes, however long after the claim that comes. Without it a return weeks
    later charges every week the library believed the patron.
    """
    claimed = loan.claimed_returned_at
    return end if claimed is None else min(claimed, end)


def _count_charged(db: Session, fee: Fee) -> None:
    """Count a fee charged, by its kind, with its amount, whatever its copy (`tallies.count_money`).
    Logged by `_log_charged`."""
    _log_charged(db, fee)
    tallies.count_money(
        db, tallies.Measure.CHARGED, fee.charged_at, fee.currency, fee.amount_minor, detail=fee.kind.value
    )


def _log_charged(db: Session, fee: Fee) -> None:
    """`fee.charged`, once the charge commits: every charge, a card fee's included, which no tally counts."""
    log_on_commit(
        db,
        logger,
        "Charged a fee",
        "fee.charged",
        fee_id=fee.id,
        kind=fee.kind,
        currency=fee.currency,
        amount_minor=fee.amount_minor,
        loan_id=fee.loan_id,
    )


def accruing(db: Session, viewer: User, loans: Iterable[Loan], now: datetime) -> dict[int, int]:
    """What each open, stamped loan would owe if it came back at `now`, by loan id.
    A claimed loan owes what it did at its claim, and stops rising there.

    **Computed, never stored**: a stored running total would be wrong from the
    moment a day passed until something wrote the row, the reason `is_overdue`
    is computed. 0 for a loan not late or inside its grace. Less what the
    loan's earlier fees already took of a cap, and bounded as `freeze` bounds
    it. **None for a loan whose patron was erased**: `freeze` never charges
    one, so a figure rising on it would promise a fee the return never writes.

    **An admin's alone, and no statement for anybody else**, as
    `patrons.named_on_loans`: a fee is about a patron. None either for a page
    with no stamped loan, and otherwise a fixed few, whatever its size.
    """
    if not viewer.is_admin:
        return {}
    return _accruing(db, loans, now)


def accruing_in_all(db: Session, loans: Iterable[Loan], now: datetime) -> int:
    """What these loans would owe if they came back at `now`, summed: the
    library's figure of fees still running (FEE6).

    **No viewer, so its caller is the gate**: `analytics` reads it for an admin
    alone (`Privacy.MONEY`), as `accruing` answers an admin alone.
    """
    return sum(_accruing(db, loans, now).values())


@dataclass(frozen=True)
class Estimate:
    """One late loan, what it would owe if it came back now, and the rule it is charged under."""

    loan: Loan
    so_far_minor: int
    rule: FeeRule


def estimates(db: Session, loans: Iterable[Loan], now: datetime) -> list[Estimate]:
    """What each of these loans past its due date would owe at `now`, with its stamped rule.

    **For the borrower's own record, and its caller is the gate**, as
    `accruing_in_all`'s is: `routers/patron` hands the session patron's own
    loans alone (`Loans.lent_to_patron`), `notifications` one patron's late
    loans for that patron's own notice, and an admin reads `accruing`. A loan
    inside its grace is listed at 0, so the patron sees it is late before it
    costs anything. Three statements at most, whatever the number of loans.
    """
    late = [loan for loan in loans if lending.is_overdue(loan, now)]
    owed = _accruing(db, late, now)
    rules = _rules(db, {loan.fee_rule_id for loan in late if loan.id in owed})
    return [
        Estimate(loan=loan, so_far_minor=owed[loan.id], rule=rules[rule_id])
        for loan in late
        if loan.id in owed and (rule_id := loan.fee_rule_id) in rules
    ]


def _accruing(db: Session, loans: Iterable[Loan], now: datetime) -> dict[int, int]:
    stamped = [loan for loan in loans if _accrues(loan)]
    terms = _terms(db) if stamped else None
    if terms is None:
        return {}
    _currency, library_zone = terms
    rules = _rules(db, {loan.fee_rule_id for loan in stamped})
    already = _frozen(db, [loan.id for loan in stamped])
    closed = _closed_days(db)
    return {
        loan.id: min(
            charge(
                rules[rule_id], due, late_until(loan, now), library_zone, closed, already.get(loan.id, 0)
            ).amount_minor,
            FEE_MAX_MINOR,
        )
        for loan in stamped
        if (rule_id := loan.fee_rule_id) in rules and (due := loan.due_at) is not None
    }


def _accrues(loan: Loan) -> bool:
    """Whether `freeze` would weigh this loan at a return now: open, stamped
    with a rule and a due date, and its patron not erased, which `freeze`
    never charges."""
    return (
        lending.is_open(loan)
        and loan.fee_rule_id is not None
        and loan.due_at is not None
        and loan.loaned_to_patron_id is not None
    )


def _rules(db: Session, rule_ids: Collection[int | None]) -> dict[int, FeeRule]:
    """The stamped fee rules, by id, in one statement for a page of loans."""
    return {rule.id: rule for rule in db.scalars(select(FeeRule).where(FeeRule.id.in_(rule_ids)))}


def _terms(db: Session) -> tuple[str, ZoneInfo] | None:
    """The currency and the zone where fees are in force, else None: `in_force`
    with the two values it read, so a caller needing them asks once."""
    if not (settings_store.library_mode(db) and settings_store.get_bool(db, SettingKey.FEES_ENABLED)):
        return None
    library_currency, library_zone = currency(db), zone(db)
    if library_currency is None or library_zone is None:
        return None
    return library_currency, library_zone


def stored_hours(db: Session) -> OpeningHours | None:
    """The stored opening hours (`OpeningHours.stored`). Every stored exception
    is kept, the old ones included: each one only ever closes a day."""
    return OpeningHours.stored(settings_store.get_json(db, SettingKey.OPENING_HOURS))


def _closed_days(db: Session) -> Callable[[date], bool]:
    """Which days the stored hours close. **No table closes no day**, so a
    library that never entered hours charges every late day. **Cached for
    the caller's one read**: `_accruing` asks it for every late day of every
    loan, mostly the same days, and each answer walks every exception and
    closure."""
    hours = stored_hours(db)
    return (lambda _day: False) if hours is None else cache(hours.closed_on)


def _frozen(db: Session, loan_ids: Collection[int]) -> dict[int, int]:
    """The overdue fees already written on each loan, summed, for a cap that
    spans a renewal's fee and the return's."""
    if not loan_ids:
        return {}
    totals = db.execute(
        select(Fee.loan_id, func.sum(Fee.amount_minor))
        .where(Fee.loan_id.in_(loan_ids), Fee.kind == FeeKind.OVERDUE)
        .group_by(Fee.loan_id)
    )
    return {loan_id: int(total) for loan_id, total in totals if loan_id is not None}


# ── Settling ──────────────────────────────────────────────────────────────────


class Unprocessable(ValueError):
    """A settlement the request itself makes impossible: more than is owed, a
    fee not this patron's or already settled. `code` is what the desk words.
    The desk answers it 400 (`routers/fees._refused` says why not 422)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class Conflict(ValueError):
    """A settlement the ledger's state refuses: a receipt voided already or
    anonymised, a payment key another patron's, fees not in force."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Owing:
    """One fee with what has been paid and forgiven on it, and what is left."""

    fee: Fee
    paid_minor: int
    forgiven_minor: int

    @property
    def owed_minor(self) -> int:
        return self.fee.amount_minor - self.paid_minor - self.forgiven_minor


def balance(db: Session, patron_id: int) -> list[Owing]:
    """Every fee this patron is charged, oldest first, each with what is left
    of it. **The one reader of what a patron owes**: the desk, the record and
    later my card all call it, and nothing stores a balance. One statement.

    A voided receipt's payments are left out, as `models.settled_minor`
    leaves them; a waiver and a write off are "forgiven".
    """
    return _owing(db, Fee.patron_id == patron_id)


def total_owed(owing: Iterable[Owing]) -> int:
    """What is left of every fee, summed."""
    return sum(row.owed_minor for row in owing)


def late_items(owing: Iterable[Owing]) -> int:
    """How many loans a late fee with something left is charged on: the count
    the pay view for another patron gives beside the total (Q160).

    **Loans, not fees**: a renewal and the return each freeze a fee on one
    late loan, and the payer is told about items. Only what the open total
    holds, so the count and the total describe the same money.
    """
    return len({row.fee.loan_id for row in owing if row.fee.kind == FeeKind.OVERDUE and row.owed_minor > 0})


def paid_for_by_others(db: Session, patron_id: int) -> list[Receipt]:
    """The payments other people brought to the desk for this patron, newest
    first, a voided one left out: the record line Q161 gives the patron."""
    return list(
        db.scalars(
            select(Receipt)
            .where(Receipt.patron_id == patron_id, Receipt.for_another, Receipt.voided_at.is_(None))
            .order_by(Receipt.taken_at.desc(), Receipt.id.desc())
        )
    )


# ── The block ─────────────────────────────────────────────────────────────────


def block_at(db: Session) -> int | None:
    """The balance in minor units at which the desk refuses a checkout until
    it is acknowledged, or None for no limit. A row no route could have
    written reads as no limit rather than failing every checkout."""
    return _minor(settings_store.get_raw(db, SettingKey.FEE_BLOCK_AT_MINOR))


def lost_replacement_default(db: Session) -> int | None:
    """The replacement charged for a lost book with no price, or None."""
    return _minor(settings_store.get_raw(db, SettingKey.LOST_REPLACEMENT_MINOR))


def lost_processing(db: Session) -> int | None:
    """The processing fee the library sets beside a replacement, or None."""
    return _minor(settings_store.get_raw(db, SettingKey.LOST_PROCESSING_MINOR))


def _minor(raw: str) -> int | None:
    """An amount setting in minor units, or None where it is empty. A row no
    route could have written, a zero among them, reads as none rather than
    failing the desk or charging nothing as a fee. Each key is read at its
    own reader above, where the pinned setting rule can name it."""
    amount = int(raw) if raw.isascii() and raw.isdecimal() else 0
    return amount if 1 <= amount <= FEE_MAX_MINOR else None


def owes(db: Session, patron_id: int) -> bool:
    """Whether anything is left on this patron's fees: the desk's fees due
    mark. **Whether fees are switched on or not**, since what was charged
    stays owed and payable; outside library mode, never."""
    return settings_store.library_mode(db) and total_owed(balance(db, patron_id)) > 0


def owing(patron_id: InstrumentedAttribute[int]) -> ColumnElement[bool]:
    """Whether anything is left on this patron's fees, as a condition: the
    lifecycle's skip (ticket 875, owner Q400), correlated to the patron it is
    asked of, so a whole register is asked in one statement with no list of ids.

    `balance`'s reading: a fee whose payments and forgiveness leave something.
    """
    paid, forgiven = _settled_sums()
    left = Fee.amount_minor - func.coalesce(func.sum(paid), 0) - func.coalesce(func.sum(forgiven), 0)
    unsettled = (
        select(Fee.id)
        .outerjoin(FeeSettlement, FeeSettlement.fee_id == Fee.id)
        .outerjoin(Receipt, Receipt.id == FeeSettlement.receipt_id)
        .where(Fee.patron_id == patron_id)
        .group_by(Fee.id, Fee.amount_minor)
        .having(left > 0)
    )
    return exists(unsettled)


def at_the_limit(db: Session, patron_id: int) -> bool:
    """Whether this patron's balance reaches the block: the desk checkout's
    409 `fees_due`.

    **What is frozen counts and the estimate does not**: `balance` reads the
    ledger, every unsettled kind of fee alike, and never an open loan's
    `accruing` sum, so the limit means the same on every screen and moves only
    when a book comes back or money is taken. Only while fees are in force:
    switched off, nothing is charged, so nothing blocks.
    """
    limit = block_at(db)
    if limit is None or not in_force(db):
        return False
    return total_owed(balance(db, patron_id)) >= limit


def _settled_sums() -> tuple[ColumnElement[int], ColumnElement[int]]:
    """Each settlement row's part paid and part forgiven, over `Fee` outer
    joined to `FeeSettlement` and `Receipt`: a voided receipt pays nothing."""
    counted = (FeeSettlement.kind == SettlementKind.PAYMENT) & Receipt.voided_at.is_(None)
    paid = case((counted, FeeSettlement.amount_minor), else_=0)
    forgiven = case((FeeSettlement.kind != SettlementKind.PAYMENT, FeeSettlement.amount_minor), else_=0)
    return paid, forgiven


def _owing(db: Session, criterion: ColumnElement[bool]) -> list[Owing]:
    paid, forgiven = _settled_sums()
    rows = db.execute(
        select(Fee, func.coalesce(func.sum(paid), 0), func.coalesce(func.sum(forgiven), 0))
        .outerjoin(FeeSettlement, FeeSettlement.fee_id == Fee.id)
        .outerjoin(Receipt, Receipt.id == FeeSettlement.receipt_id)
        .where(criterion)
        .group_by(Fee.id)
        .order_by(Fee.charged_at, Fee.id)
    )
    return [Owing(fee=fee, paid_minor=int(p), forgiven_minor=int(f)) for fee, p, f in rows]


# ── What was owed at an instant ───────────────────────────────────────────────

#: The age bands of what is owed, by whole days since each fee was charged:
#: each holds a fee at most this many days old and older than the band before
#: it. `OWED_OLDEST` has no bound (FEE3).
OWED_BANDS: Final = (("0_30", 30), ("31_90", 90), ("91_365", 365))
OWED_OLDEST: Final = "over_365"


@dataclass(frozen=True)
class Outstanding:
    """What was left owing at one instant in one currency and one age band, over how many fees."""

    currency: str
    band: str
    owed_minor: int
    fees: int


def outstanding_at(db: Session, at: datetime) -> list[Outstanding]:
    """What was left of every fee at `at`, naive UTC, by currency and age band, bands with nothing left out.

    **Read back from the ledger, exactly**: a fee charged before `at`, less its
    settlements before it, a payment counting unless its receipt was voided
    before it. A fee, a receipt and a settlement are never deleted, and a
    receipt changes only by its stamped void, so a past instant reads as it
    stood. An anonymised fee counts: it keeps its amount and names nobody.
    """
    voided_before = Receipt.voided_at < at
    standing = (FeeSettlement.kind != SettlementKind.PAYMENT) | Receipt.voided_at.is_(None) | ~voided_before
    settled = func.sum(case((standing, FeeSettlement.amount_minor), else_=0))
    left = Fee.amount_minor - func.coalesce(settled, 0)
    rows = db.execute(
        select(Fee.currency, Fee.charged_at, left)
        .outerjoin(FeeSettlement, (FeeSettlement.fee_id == Fee.id) & (FeeSettlement.at < at))
        .outerjoin(Receipt, Receipt.id == FeeSettlement.receipt_id)
        .where(Fee.charged_at < at)
        .group_by(Fee.id)
        .having(left > 0)
    )
    cells: dict[tuple[str, str], tuple[int, int]] = {}
    for currency_code, charged_at, owed in rows:
        key = (currency_code, _owed_band((at - charged_at).days))
        minor, count = cells.get(key, (0, 0))
        cells[key] = (minor + int(owed), count + 1)
    return [Outstanding(code, band, minor, count) for (code, band), (minor, count) in sorted(cells.items())]


def _owed_band(days: int) -> str:
    return next((band for band, most in OWED_BANDS if days <= most), OWED_OLDEST)


def hold_patron(db: Session, patron_id: int) -> None:
    """Hold this patron's row until the commit, so two settlements of their
    fees run one after the other.

    **Every pay, waive, void and write off starts here.** The UPDATE takes
    the row lock on Postgres and the write lock on SQLite, the way
    `lending.hold_open` holds a loan; without it two desks paying one bill
    both read it unpaid under READ COMMITTED and both take the money.
    """
    db.execute(
        update(Patron)
        .where(Patron.id == patron_id)
        .values(fee_exempt=Patron.fee_exempt)
        .execution_options(synchronize_session=False)
    )


@dataclass(frozen=True)
class Payment:
    """What the desk sends to take money: how much, how, under which key,
    and which fees, or None for the oldest first. `for_another` marks money
    another person brought for this patron, and `payer_name` names them where
    they agreed to be named (Q161)."""

    total_minor: int
    method: PaymentMethod
    request_key: str
    fee_ids: Sequence[int] | None = None
    for_another: bool = False
    payer_name: str | None = None


def pay(
    db: Session, patron_id: int, payment: Payment, by: User, at_station: bool, now: datetime
) -> tuple[Receipt, bool]:
    """Take a payment and allocate it, or answer the receipt its key already
    made: the receipt, and whether it is new. Flushed, not committed.

    **A double submit is one receipt**: a key seen before answers its receipt
    and writes nothing, whatever amount or fees this call names, read under
    the patron's lock so two at once meet in order
    (`tests/test_fees.py::TestTwoDesksAtOnce`). A key another patron's receipt
    carries is a `Conflict`.

    **No credit**: more than the fees it pays is `Unprocessable`. Allocated
    oldest first over every fee left, or over the fees named, oldest first
    among them; a named fee not this patron's, or with nothing left, refuses.
    One currency per receipt, so fees in two are paid separately.
    """
    hold_patron(db, patron_id)
    seen = db.scalar(select(Receipt).where(Receipt.request_key == payment.request_key))
    if seen is not None:
        if seen.patron_id != patron_id:
            raise Conflict("request_key_taken", "This payment key belongs to another receipt.")
        return seen, False
    owing = _payable(balance(db, patron_id), payment.fee_ids)
    currencies = {row.fee.currency for row in owing}
    if len(currencies) > 1:
        raise Unprocessable(
            "mixed_currencies", "These fees are in more than one currency. Pay them separately."
        )
    if payment.total_minor > total_owed(owing):
        raise Unprocessable("overpaid", "That is more than is owed.")
    receipt = Receipt(
        patron_id=patron_id,
        currency=currencies.pop(),
        total_minor=payment.total_minor,
        method=payment.method,
        taken_at=now,
        taken_by_user_id=by.id,
        at_station=at_station,
        request_key=payment.request_key,
        for_another=payment.for_another,
        payer_name=payment.payer_name,
    )
    db.add(receipt)
    db.flush()
    _allocate(db, receipt, owing, by, now)
    _extend_settled(db, [row.fee for row in owing], now)
    lending.forget_settled_fees(db, patron_id)
    # A payment is the desk seeing them (ticket 875): their lapse restarts.
    lending.patron_seen(db, patron_id, now)
    tallies.count_money(
        db, tallies.Measure.PAID, now, receipt.currency, receipt.total_minor, detail=receipt.method.value
    )
    log_on_commit(
        db,
        logger,
        "Took a payment",
        "fee.paid",
        receipt_id=receipt.id,
        method=receipt.method,
        currency=receipt.currency,
        total_minor=receipt.total_minor,
        fees=len(owing),
        for_another=receipt.for_another,
    )
    return receipt, True


def _payable(owing: list[Owing], fee_ids: Sequence[int] | None) -> list[Owing]:
    """The fees a payment goes to, oldest first: those named, or every one
    with something left. Refuses a named fee that is not here or settled."""
    left = [row for row in owing if row.owed_minor > 0]
    if fee_ids is None:
        return left
    named = set(fee_ids)
    chosen = [row for row in left if row.fee.id in named]
    if len(chosen) != len(named):
        raise Unprocessable("fee_not_owed", "A fee named is not this patron's, or nothing is left of it.")
    return chosen


def _allocate(db: Session, receipt: Receipt, owing: list[Owing], by: User, now: datetime) -> None:
    """One payment settlement per fee the receipt reaches, oldest first, the
    last one taking what remains."""
    remaining = receipt.total_minor
    for row in owing:
        if remaining == 0:
            break
        part = min(remaining, row.owed_minor)
        db.add(
            FeeSettlement(
                fee_id=row.fee.id,
                kind=SettlementKind.PAYMENT,
                amount_minor=part,
                receipt_id=receipt.id,
                at=now,
                by_user_id=by.id,
            )
        )
        remaining -= part


def waive(
    db: Session, fee: Fee, amount_minor: int | None, reason: str, by: User, now: datetime
) -> FeeSettlement:
    """Forgive all that is left of `fee`, or `amount_minor` of it, with a
    reason. Flushed, not committed. More than is left is `Unprocessable`;
    nothing left, or a fee nobody owes any more, is a `Conflict`. Waiving a
    card fee in full moves the registration as paying it does: the library
    granting the year."""
    if fee.patron_id is None:
        raise Conflict("fee_anonymised", "This fee no longer names a patron.")
    hold_patron(db, fee.patron_id)
    left = _owing(db, Fee.id == fee.id)[0].owed_minor
    if left == 0:
        raise Conflict("fee_settled", "Nothing is left of this fee.")
    amount = left if amount_minor is None else amount_minor
    if amount > left:
        raise Unprocessable("overwaived", "That is more than is left of this fee.")
    settlement = FeeSettlement(
        fee_id=fee.id,
        kind=SettlementKind.WAIVER,
        amount_minor=amount,
        reason=reason,
        at=now,
        by_user_id=by.id,
    )
    db.add(settlement)
    _extend_settled(db, [fee], now)
    db.flush()
    lending.forget_settled_fees(db, fee.patron_id)
    tallies.count_money(db, tallies.Measure.WAIVED, now, fee.currency, amount)
    log_on_commit(
        db, logger, "Waived a fee", "fee.waived", fee_id=fee.id, currency=fee.currency, amount_minor=amount
    )
    return settlement


def charge_by_hand(
    db: Session, patron: Patron, amount_minor: int, reason: str, by: User, now: datetime
) -> Fee:
    """A charge an admin writes with a reason, in the library's currency.
    `Conflict` where fees are not in force, since no currency answers for it.
    The no fees mark does not stop it: the mark is about overdue rules, and a
    hand charge is a judgement made about this patron. Flushed, not committed."""
    terms = _terms(db)
    if terms is None:
        raise Conflict("fees_not_in_force", "Fees are not switched on.")
    fee = Fee(
        patron_id=patron.id,
        kind=FeeKind.MANUAL,
        currency=terms[0],
        amount_minor=amount_minor,
        reason=reason,
        charged_at=now,
        charged_by_user_id=by.id,
    )
    db.add(fee)
    db.flush()
    _count_charged(db, fee)
    return fee


# ── A lost loan's charges (ticket 844) ────────────────────────────────────────


@dataclass(frozen=True)
class Replacement:
    """What a lost copy is charged, and where the figure came from."""

    amount_minor: int
    source: ReplacementSource


def replacement_for(db: Session, loan: Loan) -> Replacement | None:
    """The replacement this lost loan would be charged with no amount typed,
    or None: **the copy's purchase price where it reads in the library's
    currency, else the library's default amount, else nothing** (owner, Q183).

    A price with no currency is taken as the library's, since a library types
    prices in its own; a price in another, or one the currency's decimals
    cannot hold (12.34 in yen), falls to the default. Nothing where fees are
    not in force, the borrower is no patron, or the patron carries the no fees
    mark, which stops a computed charge and never a typed one (owner, Q190).
    """
    terms = _terms(db)
    if terms is None or not _charges_computed(db, loan):
        return None
    price = _price_in(loan.book, terms[0])
    if price is not None:
        return Replacement(price, ReplacementSource.PRICE)
    default = lost_replacement_default(db)
    return None if default is None else Replacement(default, ReplacementSource.DEFAULT)


def processing_for(db: Session, loan: Loan) -> int | None:
    """The processing fee charged beside this lost loan's replacement, or None:
    the library's setting, where fees are in force and the borrower is a
    patron without the no fees mark (owner, Q184 and Q190)."""
    if _terms(db) is None or not _charges_computed(db, loan):
        return None
    return lost_processing(db)


def _charges_computed(db: Session, loan: Loan) -> bool:
    """Whether a computed lost charge reaches this loan's borrower: a patron without the no fees mark."""
    if loan.loaned_to_patron_id is None:
        return False
    patron = db.get(Patron, loan.loaned_to_patron_id)
    return patron is not None and not patron.fee_exempt


def _price_in(book: Book, library_currency: str) -> int | None:
    """The copy's purchase price in minor units of `library_currency`, or None.

    `purchase_price_minor` is in hundredths whatever its currency (`models.Book`),
    so it is scaled to the currency's exponent, and a scaling that leaves a
    fraction is no price rather than a rounded one. A price above what an
    admin may type (`FEE_CAP_MAX_MINOR`) is no price either, so the prefill
    never shows a figure the declare would refuse typed back."""
    price = book.purchase_price_minor
    if not price or (book.purchase_currency or library_currency) != library_currency:
        return None
    scaled, fraction = divmod(price * 10 ** EXPONENTS[library_currency], 100)
    return scaled if fraction == 0 and scaled <= FEE_CAP_MAX_MINOR else None


def charge_loss(
    db: Session, loan: Loan, replacement: Replacement | None, by_user_id: int | None, now: datetime
) -> list[Fee]:
    """Charge a lost loan: its replacement, and the processing fee beside it
    where the library sets one (owner, Q184). Flushed, not committed.

    `replacement` is `replacement_for`'s, or the amount an admin typed, or
    None where the admin cleared it or nothing is known: then nothing is
    charged and the loan still closes lost. **The processing fee is a computed
    charge**, so the no fees mark stops it even beside a typed replacement.
    A typed amount where fees are not in force, or on a loan to no patron, is
    a `Conflict`: no currency answers for it, or nobody can owe it.
    """
    if replacement is None:
        return []
    terms = _terms(db)
    if terms is None or loan.loaned_to_patron_id is None:
        raise Conflict("fees_not_in_force", "Only a patron's loan is charged, and only while fees are on.")
    charged = [_lost_fee(loan, FeeKind.REPLACEMENT, replacement.amount_minor, terms[0], by_user_id, now)]
    charged[0].replacement_source = replacement.source
    processing = processing_for(db, loan)
    if processing is not None:
        charged.append(_lost_fee(loan, FeeKind.PROCESSING, processing, terms[0], by_user_id, now))
    db.add_all(charged)
    db.flush()
    for fee in charged:
        _count_charged(db, fee)
    return charged


def _lost_fee(
    loan: Loan, kind: FeeKind, amount_minor: int, library_currency: str, by_user_id: int | None, now: datetime
) -> Fee:
    return Fee(
        patron_id=loan.loaned_to_patron_id,
        loan_id=loan.id,
        kind=kind,
        currency=library_currency,
        amount_minor=amount_minor,
        charged_at=now,
        charged_by_user_id=by_user_id,
    )


def found(db: Session, book: Book, by: User, now: datetime) -> bool:
    """Settle the replacement a lost copy was charged, now it is found, and say
    whether money is due back. Flushed, not committed; the caller has moved the
    copy by `lending.find`, whose conditional write lets one find through.

    **The replacement is cancelled and refunded in full, the processing and
    overdue fees never** (owner, Q186): what is left of it is settled as
    `found`, naming who recorded the find, and what was paid is due back
    (`refund_due`), computed and never stored. `found_at` marks the fee once.

    Only a replacement still naming its patron and its loan: past the loan
    retention, or after the patron's erasure, nobody is named to refund, and
    the copy goes back with no money moving (design section 5).
    """
    charged = db.scalars(
        select(Fee)
        .join(Loan, Loan.id == Fee.loan_id)
        .where(
            Loan.book_id == book.id,
            Fee.kind == FeeKind.REPLACEMENT,
            Fee.found_at.is_(None),
            Fee.patron_id.is_not(None),
        )
        .order_by(Fee.id)
    ).all()
    for fee in charged:
        _settle_found(db, fee, by, now)
    db.flush()
    return bool(refund_due(db, [fee.id for fee in charged]))


def _settle_found(db: Session, fee: Fee, by: User, now: datetime) -> None:
    """Stamp one replacement found and settle what is left of it, under its patron's lock."""
    if fee.patron_id is not None:
        hold_patron(db, fee.patron_id)
    fee.found_at = now
    _cancel_what_is_left(db, fee, by, now)


def _cancel_what_is_left(db: Session, fee: Fee, by: User, now: datetime) -> None:
    """Settle what is left of a found replacement as `found`, if anything is."""
    db.flush()
    left = _owing(db, Fee.id == fee.id)[0].owed_minor
    if left <= 0:
        return
    db.add(
        FeeSettlement(fee_id=fee.id, kind=SettlementKind.FOUND, amount_minor=left, at=now, by_user_id=by.id)
    )
    tallies.count_money(
        db, tallies.Measure.WAIVED, now, fee.currency, left, detail=SettlementKind.FOUND.value
    )


def refund_due(db: Session, fee_ids: Collection[int]) -> dict[int, int]:
    """What is due back on each of these fees, by fee id, for those owing any:
    a found replacement's payments not voided, less its refunds not voided.
    **Computed, never stored**, so a void of either moves it at once. Every
    other fee, the processing and overdue fees among them, is never refunded
    (owner, Q186). Two statements."""
    if not fee_ids:
        return {}
    rows = _owing(db, Fee.id.in_(fee_ids) & Fee.found_at.is_not(None))
    given = _refunded(db, [row.fee.id for row in rows])
    due = {row.fee.id: row.paid_minor - given.get(row.fee.id, 0) for row in rows}
    return {fee_id: minor for fee_id, minor in due.items() if minor > 0}


def _refunded(db: Session, fee_ids: Collection[int]) -> dict[int, int]:
    """What has been given back on each of these fees, refunds voided left out."""
    if not fee_ids:
        return {}
    return dict(
        db.execute(
            select(Refund.fee_id, func.sum(Refund.amount_minor))
            .where(Refund.fee_id.in_(fee_ids), Refund.voided_at.is_(None))
            .group_by(Refund.fee_id)
        )
        .tuples()
        .all()
    )


#: The `code` of a refund above what is due back, which the route answers 422.
OVER_REFUND: Final = "over_refund"


@dataclass(frozen=True)
class Refunding:
    """What the desk sends to give money back: on which fee, how much, how,
    and under which key."""

    fee_id: int
    amount_minor: int
    method: PaymentMethod
    request_key: str


def give_refund(
    db: Session, patron_id: int, refunding: Refunding, by: User, at_station: bool, now: datetime
) -> tuple[Refund, bool]:
    """Give back money paid on one of this patron's fees, or answer the refund
    its key already made: the refund, and whether it is new. Flushed, not
    committed.

    **At most what is due back** (`refund_due`), read under the patron's lock
    so two desks at once cannot both give it: more is `Unprocessable` with
    `OVER_REFUND`, and a fee nothing is due on is due nothing. A fee not this
    patron's is `Unprocessable` too. **A double submit is one refund**, as a
    payment's key is; a key another patron's refund carries is a `Conflict`.
    Moves no balance: the fee was settled already.
    """
    hold_patron(db, patron_id)
    seen = db.scalar(select(Refund).where(Refund.request_key == refunding.request_key))
    if seen is not None:
        if seen.patron_id != patron_id:
            raise Conflict("request_key_taken", "This refund key belongs to another refund.")
        return seen, False
    fee = db.get(Fee, refunding.fee_id)
    if fee is None or fee.patron_id != patron_id:
        raise Unprocessable("fee_not_refundable", "This fee is not this patron's.")
    if refunding.amount_minor > refund_due(db, [fee.id]).get(fee.id, 0):
        raise Unprocessable(OVER_REFUND, "That is more than is due back on this fee.")
    refund = Refund(
        patron_id=patron_id,
        fee_id=fee.id,
        currency=fee.currency,
        amount_minor=refunding.amount_minor,
        method=refunding.method,
        given_at=now,
        given_by_user_id=by.id,
        at_station=at_station,
        request_key=refunding.request_key,
    )
    db.add(refund)
    db.flush()
    log_on_commit(
        db,
        logger,
        "Gave a refund",
        "refund.given",
        refund_id=refund.id,
        fee_id=fee.id,
        currency=fee.currency,
        amount_minor=refunding.amount_minor,
    )
    return refund, True


def void_refund(db: Session, refund: Refund, reason: str, by: User, now: datetime) -> None:
    """Void a refund with a reason, once: it stops counting, so what it gave
    back is due again. Not committed. A refund voided already, or one that no
    longer names a patron, is a `Conflict`."""
    if refund.patron_id is None:
        raise Conflict("refund_anonymised", "This refund no longer names a patron.")
    hold_patron(db, refund.patron_id)
    db.refresh(refund)
    if refund.voided_at is not None:
        raise Conflict("refund_voided", "This refund is voided already.")
    refund.voided_at = now
    refund.voided_by_user_id = by.id
    refund.void_reason = reason
    db.flush()
    log_on_commit(db, logger, "Voided a refund", "refund.voided", refund_id=refund.id)


def refunds_of(db: Session, patron_id: int) -> list[Refund]:
    """Every refund this patron was given, voided ones included, newest first."""
    return list(db.scalars(select(Refund).where(Refund.patron_id == patron_id).order_by(Refund.id.desc())))


def void(db: Session, receipt: Receipt, reason: str, by: User, now: datetime) -> None:
    """Void a receipt with a reason, once: its payments stop counting and the
    fees they settled are owed again, and a card fee it settled moves the
    registration back (`_undo_extensions`). Not committed. A receipt voided already,
    or one that no longer names a patron or paid a fee that no longer does, is
    a `Conflict`: voiding that would make a debt nobody owes. So is one whose
    card fee's move a later card fee carried on (`_moved_on_since`), and one
    whose payment a refund gave back (`_given_back`), until that refund is
    voided: the void would make the library owe more than it took.

    **The fee is asked as well as the receipt** because the retention
    anonymises per fee: a receipt that paid one fee off before the cutoff and
    part of another settled after it keeps its patron while the first fee
    loses its own, and its void would make that fee owed by nobody.
    """
    if receipt.patron_id is None:
        raise Conflict("receipt_anonymised", "This receipt no longer names a patron.")
    hold_patron(db, receipt.patron_id)
    db.refresh(receipt)
    if receipt.voided_at is not None:
        raise Conflict("receipt_voided", "This receipt is voided already.")
    paid_a_nameless_fee = db.scalar(
        select(FeeSettlement.id)
        .join(Fee, Fee.id == FeeSettlement.fee_id)
        .where(FeeSettlement.receipt_id == receipt.id, Fee.patron_id.is_(None))
        .limit(1)
    )
    if paid_a_nameless_fee is not None:
        raise Conflict("receipt_anonymised", "A fee this receipt paid no longer names a patron.")
    if _moved_on_since(db, receipt.id):
        raise Conflict(
            "card_fee_moved_since",
            "A later card fee moved the registration on from this one. Void that receipt first.",
        )
    if _given_back(db, receipt.id):
        raise Conflict("refunded", "A refund gave back what this receipt paid. Void the refund first.")
    receipt.voided_at = now
    receipt.voided_by_user_id = by.id
    receipt.void_reason = reason
    _undo_extensions(db, receipt.id)
    _keep_found_settled(db, receipt.id, by, now)
    db.flush()
    # The column is a String: a receipt read back, as the refresh above does, holds
    # the stored text rather than the member, and `.value` on it raises.
    method = PaymentMethod(receipt.method)
    tallies.count_money(
        db, tallies.Measure.VOIDED, now, receipt.currency, receipt.total_minor, detail=method.value
    )
    log_on_commit(db, logger, "Voided a receipt", "receipt.voided", receipt_id=receipt.id)


def _given_back(db: Session, receipt_id: int) -> bool:
    """Whether voiding this receipt would leave a fee refunded more than is
    still paid on it: a refund gave back this receipt's money. Which refund
    gave back which payment is not recorded, so the test is per fee: what
    stays paid once this receipt's part stops counting, against what was
    refunded."""
    parts = dict(
        db.execute(
            select(FeeSettlement.fee_id, func.sum(FeeSettlement.amount_minor))
            .where(FeeSettlement.receipt_id == receipt_id)
            .group_by(FeeSettlement.fee_id)
        )
        .tuples()
        .all()
    )
    given = _refunded(db, parts)
    if not given:
        return False
    paid = owing_of(db, given)
    return any(paid[fee_id].paid_minor - parts[fee_id] < minor for fee_id, minor in given.items())


def _keep_found_settled(db: Session, receipt_id: int, by: User, now: datetime) -> None:
    """Cancel what a void reopens on a replacement whose copy was found.

    **A found copy owes nothing** (owner, Q186): without this a void of the
    receipt that paid it would make the patron owe for a book the library has
    back. The void lowers the refund due instead, and the part it reopens is
    settled as `found`, naming who voided."""
    reopened = db.scalars(
        select(Fee)
        .join(FeeSettlement, FeeSettlement.fee_id == Fee.id)
        .where(FeeSettlement.receipt_id == receipt_id, Fee.found_at.is_not(None))
        .distinct()
    ).all()
    for fee in reopened:
        _cancel_what_is_left(db, fee, by, now)


def write_off(db: Session, patron_ids: Collection[int], now: datetime) -> None:
    """Settle what is left of every fee these patrons owe as a write off,
    naming nobody, before `patrons.erase` takes the person off them. Erasure
    is never refused over money (owner, Q69), and the books still add up.

    **Each patron is held first, as every settlement is** (`hold_patron`):
    read unheld, a payment committing between this read and the erasure's
    commit leaves the fee settled past its amount."""
    for patron_id in sorted(patron_ids):
        hold_patron(db, patron_id)
    for row in _owing(db, Fee.patron_id.in_(patron_ids)):
        if row.owed_minor > 0:
            db.add(
                FeeSettlement(
                    fee_id=row.fee.id, kind=SettlementKind.WRITE_OFF, amount_minor=row.owed_minor, at=now
                )
            )
            tallies.count_money(db, tallies.Measure.WRITTEN_OFF, now, row.fee.currency, row.owed_minor)
    db.flush()


#: The fees a receipt's or a refund's anonymising asks after, so the subquery
#: ranges over the table rather than correlating to the row being updated.
_PAID: Final = aliased(Fee, name="paid")


def _due_back() -> ColumnElement[bool]:
    """Whether a fee has money due back, as a clause over `Fee`: found, and
    paid on receipts not voided more than refunds not voided gave back. The
    SQL form of `refund_due`, for the anonymiser's bulk UPDATE."""
    paid = (
        select(func.coalesce(func.sum(FeeSettlement.amount_minor), 0))
        .join(Receipt, Receipt.id == FeeSettlement.receipt_id)
        .where(
            FeeSettlement.fee_id == Fee.id,
            FeeSettlement.kind == SettlementKind.PAYMENT,
            Receipt.voided_at.is_(None),
        )
        .scalar_subquery()
    )
    given = (
        select(func.coalesce(func.sum(Refund.amount_minor), 0))
        .where(Refund.fee_id == Fee.id, Refund.voided_at.is_(None))
        .scalar_subquery()
    )
    return Fee.found_at.is_not(None) & (paid > given)


def anonymise_settled_before(db: Session, cutoff: datetime, now: datetime) -> None:
    """Take the patron and the loan off every fee settled in full before
    `cutoff`, and the patron off every receipt taken before it whose fees all
    are. Not committed.

    **The ledger's half of the loan retention**: `circulation.prune` calls it
    with the cutoff the loans are pruned at, so one period an admin confirmed
    governs both and nothing runs before that confirmation. A fee still owed,
    or with a settlement or a refund on or after the cutoff, keeps its patron,
    so a patron can still see and dispute it. **So does a found replacement
    with money still due back** (`_due_back`), past the cutoff for as long as
    nobody gives the refund (owner, Q269, beside Q186's retention): settled in
    full, it would otherwise lose the person the library owes. A refund loses
    its patron with its fee. Amounts, dates and who took them stay.
    """
    late_settlement = (
        select(FeeSettlement.id).where(FeeSettlement.fee_id == Fee.id, FeeSettlement.at >= cutoff).exists()
    )
    late_refund = (
        select(Refund.id)
        .where(Refund.fee_id == Fee.id, or_(Refund.given_at >= cutoff, Refund.voided_at >= cutoff))
        .exists()
    )
    db.execute(
        update(Fee)
        .where(
            Fee.patron_id.is_not(None),
            Fee.charged_at < cutoff,
            Fee.amount_minor <= settled_minor(Fee),
            ~late_settlement,
            ~late_refund,
            ~_due_back(),
        )
        .values(patron_id=None, loan_id=None, anonymised_at=now)
        .execution_options(synchronize_session=False)
    )
    fee_named = select(_PAID.id).where(_PAID.id == Refund.fee_id, _PAID.patron_id.is_not(None)).exists()
    db.execute(
        update(Refund)
        .where(Refund.patron_id.is_not(None), ~fee_named)
        .values(patron_id=None, anonymised_at=now)
        .execution_options(synchronize_session=False)
    )
    still_named = (
        select(FeeSettlement.id)
        .join(_PAID, _PAID.id == FeeSettlement.fee_id)
        .where(FeeSettlement.receipt_id == Receipt.id, _PAID.patron_id.is_not(None))
        .exists()
    )
    db.execute(
        update(Receipt)
        .where(Receipt.patron_id.is_not(None), Receipt.taken_at < cutoff, ~still_named)
        .values(patron_id=None, anonymised_at=now, payer_name=None)
        .execution_options(synchronize_session=False)
    )


@dataclass(frozen=True)
class LogLine:
    """One line of the fee log, as `log` reads it: ids, not names."""

    at: datetime
    event: FeeLogEvent
    by_user_id: int | None
    patron_id: int | None
    fee_id: int | None
    receipt_id: int | None
    rule_id: int | None
    currency: str | None
    amount_minor: int | None
    reason: str | None


def log(db: Session, withheld: Collection[int], offset: int, limit: int) -> tuple[list[LogLine], int]:
    """A page of the fee log, newest first, and how many lines there are.

    **Read off the ledger and the rules, never stored**: each receipt taken
    and voided, each waiver, write off and found, each hand charge, each rule
    set and each rule ended, each card fee charged and each card fee rule set
    and ended, each lost loan's charge, and each refund given and voided. One
    union, so a page is a page whatever its mix. A rule on a collection in
    `withheld`, which the admin may not be told exists, is left out, as
    `GET /api/fees/rules` leaves it.
    """
    lines = union_all(*_log_selects(withheld)).subquery("fee_log")
    total = db.scalar(select(func.count()).select_from(lines)) or 0
    rows = db.execute(
        select(lines)
        .order_by(lines.c.at.desc(), lines.c.event, lines.c.ordinal.desc())
        .offset(offset)
        .limit(limit)
    )
    return [
        LogLine(
            at=row.at,
            event=FeeLogEvent(row.event),
            by_user_id=row.by_user_id,
            patron_id=row.patron_id,
            fee_id=row.fee_id,
            receipt_id=row.receipt_id,
            rule_id=row.rule_id,
            currency=row.currency,
            amount_minor=row.amount_minor,
            reason=row.reason,
        )
        for row in rows
    ], total


def _log_selects(withheld: Collection[int]) -> list[Select[Any]]:
    """One SELECT per kind of line, each in `_log_columns`' shape."""
    shown = FeeRule.collection_id.is_(None) | FeeRule.collection_id.not_in(withheld)
    taken = _log_columns(
        Receipt.taken_at,
        FeeLogEvent.PAYMENT,
        Receipt.taken_by_user_id,
        Receipt.id,
        patron=Receipt.patron_id,
        receipt=Receipt.id,
        currency=Receipt.currency,
        amount=Receipt.total_minor,
    )
    voided = _log_columns(
        Receipt.voided_at,
        FeeLogEvent.VOID,
        Receipt.voided_by_user_id,
        Receipt.id,
        patron=Receipt.patron_id,
        receipt=Receipt.id,
        currency=Receipt.currency,
        amount=Receipt.total_minor,
        reason=Receipt.void_reason,
    ).where(Receipt.voided_at.is_not(None))
    forgiven = (
        _log_columns(
            FeeSettlement.at,
            FeeSettlement.kind,
            FeeSettlement.by_user_id,
            FeeSettlement.id,
            patron=Fee.patron_id,
            fee=Fee.id,
            currency=Fee.currency,
            amount=FeeSettlement.amount_minor,
            reason=FeeSettlement.reason,
        )
        .join(Fee, Fee.id == FeeSettlement.fee_id)
        .where(FeeSettlement.kind != SettlementKind.PAYMENT)
    )
    charged = _log_columns(
        Fee.charged_at,
        FeeLogEvent.CHARGE,
        Fee.charged_by_user_id,
        Fee.id,
        patron=Fee.patron_id,
        fee=Fee.id,
        currency=Fee.currency,
        amount=Fee.amount_minor,
        reason=Fee.reason,
    ).where(Fee.kind == FeeKind.MANUAL)
    card_fee = _log_columns(
        Fee.charged_at,
        FeeLogEvent.CARD_FEE,
        Fee.charged_by_user_id,
        Fee.id,
        patron=Fee.patron_id,
        fee=Fee.id,
        currency=Fee.currency,
        amount=Fee.amount_minor,
    ).where(Fee.kind == FeeKind.CARD_FEE)
    lost = _log_columns(
        Fee.charged_at,
        FeeLogEvent.LOST_CHARGE,
        Fee.charged_by_user_id,
        Fee.id,
        patron=Fee.patron_id,
        fee=Fee.id,
        currency=Fee.currency,
        amount=Fee.amount_minor,
    ).where(Fee.kind.in_((FeeKind.REPLACEMENT, FeeKind.PROCESSING)))
    set_ = _log_columns(
        FeeRule.created_at,
        FeeLogEvent.RULE_SET,
        # Not `created_by_user_id`: who set a rule is provenance and read by
        # nothing (`TestProvenanceColumnsAreNeverRead`), so the line names nobody.
        None,
        FeeRule.id,
        rule=FeeRule.id,
        amount=FeeRule.amount_minor,
    ).where(shown)
    ended = _log_columns(
        FeeRule.superseded_at, FeeLogEvent.RULE_ENDED, None, FeeRule.id, rule=FeeRule.id
    ).where(FeeRule.superseded_at.is_not(None), shown)
    card_set = _log_columns(
        CardFeeRule.created_at,
        FeeLogEvent.CARD_RULE_SET,
        None,
        CardFeeRule.id,
        rule=CardFeeRule.id,
        amount=CardFeeRule.amount_minor,
    )
    card_ended = _log_columns(
        CardFeeRule.superseded_at, FeeLogEvent.CARD_RULE_ENDED, None, CardFeeRule.id, rule=CardFeeRule.id
    ).where(CardFeeRule.superseded_at.is_not(None))
    refunds = _refund_selects()
    return [taken, voided, forgiven, charged, card_fee, lost, *refunds, set_, ended, card_set, card_ended]


def _refund_selects() -> list[Select[Any]]:
    """The log's refund lines: each refund given, and each voided with its reason."""
    given = _log_columns(
        Refund.given_at,
        FeeLogEvent.REFUND,
        Refund.given_by_user_id,
        Refund.id,
        patron=Refund.patron_id,
        fee=Refund.fee_id,
        currency=Refund.currency,
        amount=Refund.amount_minor,
    )
    voided = _log_columns(
        Refund.voided_at,
        FeeLogEvent.REFUND_VOID,
        Refund.voided_by_user_id,
        Refund.id,
        patron=Refund.patron_id,
        fee=Refund.fee_id,
        currency=Refund.currency,
        amount=Refund.amount_minor,
        reason=Refund.void_reason,
    ).where(Refund.voided_at.is_not(None))
    return [given, voided]


def _log_columns(
    at: Any,
    event: Any,
    by: Any,
    ordinal: Any,
    *,
    patron: Any = None,
    fee: Any = None,
    receipt: Any = None,
    rule: Any = None,
    currency: Any = None,
    amount: Any = None,
    reason: Any = None,
) -> Select[Any]:
    """One branch of the log's union, every column typed, so a NULL in one
    branch never leaves Postgres guessing the union's column type."""

    def typed(value: Any, kind: Any, name: str) -> Any:
        column = cast_(null(), kind) if value is None else value
        return column.label(name)

    text = String(FEE_REASON_MAX)
    return select(
        at.label("at"),
        (literal(event.value, String(20)) if isinstance(event, FeeLogEvent) else event).label("event"),
        typed(by, Integer, "by_user_id"),
        ordinal.label("ordinal"),
        typed(patron, Integer, "patron_id"),
        typed(fee, Integer, "fee_id"),
        typed(receipt, Integer, "receipt_id"),
        typed(rule, Integer, "rule_id"),
        typed(currency, String(3), "currency"),
        typed(amount, Integer, "amount_minor"),
        typed(reason, text, "reason"),
    )


def owing_of(db: Session, fee_ids: Collection[int]) -> dict[int, Owing]:
    """These fees, each with what is left of it, by id: what a receipt's
    lines and a waiver's answer show."""
    return {row.fee.id: row for row in _owing(db, Fee.id.in_(fee_ids))}


def receipts_of(db: Session, patron_id: int) -> list[Receipt]:
    """Every receipt this patron was given, voided ones included, newest first."""
    return list(db.scalars(select(Receipt).where(Receipt.patron_id == patron_id).order_by(Receipt.id.desc())))


def paid_on(db: Session, receipt_ids: Collection[int]) -> dict[int, list[FeeSettlement]]:
    """Each receipt's payments, one per fee it reached, in allocation order."""
    paid: dict[int, list[FeeSettlement]] = {receipt_id: [] for receipt_id in receipt_ids}
    rows = db.scalars(
        select(FeeSettlement).where(FeeSettlement.receipt_id.in_(receipt_ids)).order_by(FeeSettlement.id)
    )
    for row in rows:
        if row.receipt_id is not None:
            paid[row.receipt_id].append(row)
    return paid


# ── The yearly card fee ──────────────────────────────────────────────────────


def card_fee_rule_for(
    rules: Iterable[CardFeeRule], exempt: bool, category_id: int | None
) -> CardFeeRule | None:
    """The card fee rule a patron follows, from the current `rules`, or None
    for none: the mark, then the patron's category, then the default. A free
    rule found is returned, never passed over."""
    if exempt:
        return None
    current = {rule.category_id: rule for rule in rules}
    return current.get(category_id, current.get(None))


def current_card_rules(db: Session) -> list[CardFeeRule]:
    """Every card fee rule in force, one per category and the default."""
    return list(db.scalars(select(CardFeeRule).where(CardFeeRule.superseded_at.is_(None))))


def set_card_rule(
    db: Session, category_id: int | None, terms: CardFeeTermsIn, by_user_id: int, now: datetime
) -> CardFeeRule:
    """Supersede the current card fee rule for this category, null for the
    default, and insert `terms` in its place, in the caller's transaction."""
    _supersede(db, CardFeeRule, now, _card_rule_at(category_id))
    rule = CardFeeRule(
        category_id=category_id,
        amount_minor=terms.amount_minor,
        created_at=now,
        created_by_user_id=by_user_id,
    )
    db.add(rule)
    db.flush()
    return rule


def remove_card_rule(db: Session, category_id: int | None, now: datetime) -> None:
    """Supersede the current card fee rule for this category with no successor."""
    _supersede(db, CardFeeRule, now, _card_rule_at(category_id))


def _card_rule_at(category_id: int | None) -> ColumnElement[bool]:
    if category_id is None:
        return CardFeeRule.category_id.is_(None)
    return CardFeeRule.category_id == category_id


def charge_card_fee(db: Session, patron: Patron, by: User, now: datetime) -> Fee:
    """Charge this patron's card fee at the amount of their rule now. Flushed,
    not committed.

    A `Conflict` where fees are not in force, where the patron already has an
    unsettled card fee (asked under the patron's lock, so two desks charge one
    at most), and where their rule charges nothing: the mark, no rule, or a
    free one. **The amount and the rule are copied onto the fee**, so a rule,
    a category or a mark changed afterwards moves no card fee already charged.
    """
    terms = _terms(db)
    if terms is None:
        raise Conflict("fees_not_in_force", "Fees are not switched on.")
    hold_patron(db, patron.id)
    if _open_card_fees(db, [patron.id]):
        raise Conflict("card_fee_open", "This patron's card fee is charged already and not yet settled.")
    rule = card_fee_rule_for(current_card_rules(db), patron.fee_exempt, patron.category_id)
    if rule is None or rule.amount_minor is None:
        raise Conflict("no_card_fee", "No card fee is charged to this patron.")
    fee = Fee(
        patron_id=patron.id,
        kind=FeeKind.CARD_FEE,
        currency=terms[0],
        amount_minor=rule.amount_minor,
        card_fee_rule_id=rule.id,
        charged_at=now,
        charged_by_user_id=by.id,
    )
    db.add(fee)
    db.flush()
    _log_charged(db, fee)
    return fee


def card_fees_due(db: Session, patrons: Sequence[Patron], now: datetime) -> set[int]:
    """Which of these patrons the record tells the desk to ask for the card
    fee: fees in force, a registration ending within `CARD_FEE_DUE_DAYS` of
    today in the library's zone or ended already, a rule that charges, and no
    card fee of theirs unsettled. **A registration with no end is never due.**
    Two statements for the lot, none where nobody is near their end."""
    terms = _terms(db)
    if terms is None:
        return set()
    horizon = local_date(now, terms[1]) + timedelta(days=CARD_FEE_DUE_DAYS)
    near = [patron for patron in patrons if patron.expires_on is not None and patron.expires_on <= horizon]
    if not near:
        return set()
    rules = current_card_rules(db)
    charged = {
        patron.id
        for patron in near
        if _charges(card_fee_rule_for(rules, patron.fee_exempt, patron.category_id))
    }
    return charged - _open_card_fees(db, charged)


def _charges(rule: CardFeeRule | None) -> bool:
    return rule is not None and rule.amount_minor is not None


def _open_card_fees(db: Session, patron_ids: Collection[int]) -> set[int]:
    """Which of these patrons owe something on a card fee."""
    rows = _owing(db, Fee.patron_id.in_(patron_ids) & (Fee.kind == FeeKind.CARD_FEE))
    return {row.fee.patron_id for row in rows if row.owed_minor > 0 and row.fee.patron_id is not None}


def a_year_after(day: date) -> date:
    """The same date a year on, 29 February landing on 28 February. A date in
    the calendar's last year stays where it is, since no later one exists."""
    if day.year == MAXYEAR:
        return day
    if (day.month, day.day) == (2, 29):
        day = day.replace(day=28)
    return day.replace(year=day.year + 1)


def _a_year_on(prior: date | None, today: date) -> date:
    """The registration end a year's renewal gives, from the later of `prior`
    and today, a null `prior` read as today: renewing early loses none of the
    year, and a lapsed patron is never given months already gone."""
    return a_year_after(prior if prior is not None and prior >= today else today)


def free_renewal_refused(db: Session, patron: Patron, now: datetime) -> Conflict | None:
    """Why staff may not renew this patron without a fee now (`renew_free`),
    or None where they may (ticket 877).

    `no_expiry` for a registration with no end. `card_fee_open` while a card
    fee of theirs is unsettled: its payment moves the end a year as well
    (`_extend_settled`), so a free renewal beside it would give two.
    `card_fee_charges` where fees are in force and their rule charges, since
    the desk takes the fee instead. `not_due` before `CARD_FEE_DUE_DAYS` ahead
    of the end in the library's zone, as `card_fees_due` reads the card fee
    due: a misclick on a record a year from its end would otherwise move it a
    year, and each further click a year more, which only an admin undoes.
    """
    if patron.expires_on is None:
        return Conflict("no_expiry", "This patron's registration has no end to renew.")
    if _open_card_fees(db, [patron.id]):
        return Conflict("card_fee_open", "This patron's card fee is charged already and not yet settled.")
    if _terms(db) is not None and _charges(
        card_fee_rule_for(current_card_rules(db), patron.fee_exempt, patron.category_id)
    ):
        return Conflict("card_fee_charges", "This patron renews by paying the yearly card fee.")
    if patron.expires_on > local_date(now, zone(db) or UTC) + timedelta(days=CARD_FEE_DUE_DAYS):
        return Conflict("not_due", "This patron's registration is not yet near its end.")
    return None


def renew_free(db: Session, patron: Patron, from_date: date, now: datetime) -> None:
    """Move a free patron's registration end on a year, as a paid card fee
    would (`_a_year_on`), in the caller's transaction (ticket 877).

    A `Conflict` where `expires_on` is no longer `from_date`, the end the
    caller saw (`registration_moved`), else for `free_renewal_refused`'s
    reasons. **The end is compared under the patron's lock, and first**, so a
    second click or a second desk renewing the same patron moves the date
    once, never two years for one renewal, and hears that the end moved.
    """
    hold_patron(db, patron.id)
    db.refresh(patron)
    if patron.expires_on is not None and patron.expires_on != from_date:
        raise Conflict("registration_moved", "This patron's registration end has changed since it was read.")
    refused = free_renewal_refused(db, patron, now)
    if refused is not None:
        raise refused
    patron.expires_on = _a_year_on(patron.expires_on, local_date(now, zone(db) or UTC))
    lending.patron_seen(db, patron.id, now)
    db.flush()


def _extend_settled(db: Session, charged: Iterable[Fee], now: datetime) -> None:
    """Move the registration of each card fee among `charged` that this
    settlement left owing nothing, in its transaction.

    **Called only after a settlement on fees that were owed**, so a card fee
    found settled here was settled by it: `pay` allocates only to fees with
    something left, and `waive` refuses a settled one.
    """
    card_fee_ids = [fee.id for fee in charged if fee.kind == FeeKind.CARD_FEE]
    db.flush()
    if not card_fee_ids:
        return
    zone_now = zone(db) or UTC
    today = now.replace(tzinfo=UTC).astimezone(zone_now).date()
    for row in _owing(db, Fee.id.in_(card_fee_ids)):
        patron = db.get(Patron, row.fee.patron_id) if row.owed_minor == 0 else None
        if patron is not None:
            _extend(row.fee, patron, today)


def _extend(fee: Fee, patron: Patron, today: date) -> None:
    """One year after the later of `expires_on` and today, a null one read as
    today: renewing early loses none of what was paid for, and a lapsed patron
    is never sold months already gone. Both dates stay on the fee."""
    prior = patron.expires_on
    patron.expires_on = _a_year_on(prior, today)
    fee.extends_from = prior
    fee.extended_to = patron.expires_on


def _moved_on_since(db: Session, receipt_id: int) -> bool:
    """Whether a card fee this receipt settled moved the registration to a
    date a later card fee of the same patron then moved on from.

    **Voided first, it would cost a year**: `_undo_extensions` finds the later
    date, keeps it as if an admin had set it, and reopens this fee, so paying
    it again moves the date a third year for two payments. The later receipt
    is voided first, which clears its fee's dates and frees this one."""
    this, later = aliased(Fee, name="this_fee"), aliased(Fee, name="later_fee")
    found = db.scalar(
        select(later.id)
        .join(this, (this.patron_id == later.patron_id) & (this.extended_to == later.extends_from))
        .join(FeeSettlement, FeeSettlement.fee_id == this.id)
        .where(
            FeeSettlement.receipt_id == receipt_id,
            later.id != this.id,
            later.kind == FeeKind.CARD_FEE,
            later.extended_to.is_not(None),
        )
        .limit(1)
    )
    return found is not None


def _undo_extensions(db: Session, receipt_id: int) -> None:
    """Move back the registration each card fee paid on this receipt moved,
    as the receipt is voided: the void reopens the fee, and a payment that
    bounced bought nothing. **Where an admin has edited the date since**, it
    stays as they set it. Either way the fee forgets the move, so paying it
    again moves the date as a first payment would."""
    moved = db.scalars(
        select(Fee)
        .join(FeeSettlement, FeeSettlement.fee_id == Fee.id)
        .where(FeeSettlement.receipt_id == receipt_id, Fee.extended_to.is_not(None))
    )
    for fee in moved:
        patron = db.get(Patron, fee.patron_id)
        if patron is not None and patron.expires_on == fee.extended_to:
            patron.expires_on = fee.extends_from
        fee.extends_from = fee.extended_to = None
