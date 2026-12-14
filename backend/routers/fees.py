"""Fees: the settings, the patron categories and the rules an admin sets.
`fees.py` holds the rules and the ledger; this is their admin's editor, and the
desk's door to a patron's bill: paying, waiving, charging by hand, charging the
card fee, voiding, the receipt, refunds and the fee log.

**Admin only and library mode only, both on the router**, so a route added here
later cannot forget either, and on each of the admin's three routers here. The
admin gate runs first, so a member is 403 in either mode; an admin in a
household is 404, as every fee surface is there.

**Reading a bill, taking a payment and charging the yearly card fee are every
member's in library mode** (Q231, as Q94 opened checkout; Q267 for the card
fee), on `desk_router`, gated on the router for the
same reason. A member reads the bill as a station does (`_at_a_counter`). A
household member is 404 there, as an admin is.

**A category is retired, never deleted**, and refused while any patron carries
it, with the count: moving them to the default silently would change what
somebody is charged without anybody choosing it.
"""

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Annotated, Final

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, status
from fastapi import Path as PathParam
from fastapi.exceptions import RequestValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import circulation
import fees
import patron_access
import settings_store
from auth import enrolled_station, get_current_user, require_admin, station_route
from dependencies import DbSession, Paging, RowId, library_mode_only
from enums import SettingKey
from lending import Loans
from models import (
    Book,
    CardFeeRule,
    Fee,
    FeeRule,
    Loan,
    Patron,
    PatronCategory,
    Receipt,
    Refund,
    User,
    fold_category_name,
)
from money import EXPONENTS
from refusals import refuses
from routers.auth import post_mail
from routers.library import library_name
from schemas.common import MAX_ROW_ID, Page
from schemas.fees import (
    CardFeeRuleOut,
    CardFeeTermsIn,
    FeeLoanOut,
    FeeLogEntryOut,
    FeeOut,
    FeeRuleOut,
    FeeSettingsIn,
    FeeSettingsOut,
    FeeTermsIn,
    HandChargeIn,
    PatronCategoryIn,
    PatronCategoryOut,
    PatronFeesOut,
    PayForAnotherOut,
    PaymentForAnotherIn,
    PaymentIn,
    ReceiptForAnotherOut,
    ReceiptLineOut,
    ReceiptOut,
    RefundIn,
    RefundOut,
    VoidIn,
    WaiverIn,
)
from serialisation import fee_loan
from shelf import Shelf, joined_station
from shelving import Shelving

router = APIRouter(
    prefix="/api/fees",
    tags=["fees"],
    dependencies=[Depends(require_admin), Depends(library_mode_only)],
)

Admin = Annotated[User, Depends(require_admin)]
#: Whoever is signed in at the desk, member or admin: `desk_router` alone.
Clerk = Annotated[User, Depends(get_current_user)]

#: The path word standing for the null side of a rule's key.
DEFAULT_KEY: Final = "default"
#: One side of a rule's key in a path: `default`, or a row id.
KeySide = Annotated[str, PathParam(pattern=r"^(default|[1-9][0-9]{0,18})$")]

#: The `detail.code` on each refusal the fees screen words in the reader's language.
CATEGORY_NAME_TAKEN: Final = "category_name_taken"
CATEGORY_IN_USE: Final = "category_in_use"
CATEGORY_RETIRED: Final = "category_retired"
CATEGORY_FOR_MEMBERS: Final = "category_for_members"
CURRENCY_IN_USE: Final = "currency_in_use"
TIME_ZONE_MISSING: Final = "time_zone_missing"


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _settings(db: Session) -> FeeSettingsOut:
    code = fees.currency(db)
    return FeeSettingsOut(
        enabled=settings_store.get_bool(db, SettingKey.FEES_ENABLED),
        currency=code,
        currency_exponent=None if code is None else EXPONENTS[code],
        block_at_minor=fees.block_at(db),
        in_force=fees.in_force(db),
        lost_replacement_minor=fees.lost_replacement_default(db),
        lost_processing_minor=fees.lost_processing(db),
        lost_after_days=circulation.lost_after_days(db),
    )


#: The lost amounts, by the field that writes each (ticket 844).
_LOST_AMOUNTS: Final = {
    "lost_replacement_minor": (SettingKey.LOST_REPLACEMENT_MINOR, fees.lost_replacement_default),
    "lost_processing_minor": (SettingKey.LOST_PROCESSING_MINOR, fees.lost_processing),
}


def _lost_amounts(db: Session, payload: FeeSettingsIn) -> dict[SettingKey, int | None]:
    """Each lost amount as this write leaves it: the one sent, else the one stored."""
    return {
        key: getattr(payload, field) if field in payload.model_fields_set else read(db)
        for field, (key, read) in _LOST_AMOUNTS.items()
    }


def _lost_after_days(db: Session, payload: FeeSettingsIn) -> int | None:
    """The delay before an automatic declare as this write leaves it: the one sent, else the one stored."""
    if "lost_after_days" in payload.model_fields_set:
        return payload.lost_after_days
    return circulation.lost_after_days(db)


def _refuse_fees_without_a_zone(db: Session, payload: FeeSettingsIn) -> None:
    """422 where fees are switched on and no zone is stored: a late day is a
    calendar date in the library, read in the zone the profile holds."""
    if payload.enabled and fees.zone(db) is None:
        raise RequestValidationError(
            [
                {
                    "type": TIME_ZONE_MISSING,
                    "loc": ("body", "enabled"),
                    "msg": "Fees switch on only once the library profile has a time zone.",
                }
            ]
        )


@router.get("/settings", response_model=FeeSettingsOut)
def get_fee_settings(db: DbSession) -> FeeSettingsOut:
    """The switch, the currency with its decimals and the limit."""
    return _settings(db)


@router.put("/settings", response_model=FeeSettingsOut)
def set_fee_settings(payload: FeeSettingsIn, db: DbSession) -> FeeSettingsOut:
    """Replace the fee settings, and answer them as stored.

    **422** for fees switched on without a currency, a code that is not a
    currency, and a limit outside 1 to `FEE_BLOCK_MAX_MINOR`; and, as a
    validation entry of type `time_zone_missing`, for fees switched on while
    the library profile stores no time zone (`fees.zone`), which is the zone's
    one writer. **409** `currency_in_use`, changing
    nothing, for a currency changed or cleared while `fees.currency_in_use`:
    the stored amounts would be read in the new one. A limit cleared in the
    same request does not refuse it; a rule or a fee, once written, keeps the
    currency. The lost amounts count as the limit does, as this write leaves
    them; a lost amount left out keeps what is stored, and so does the delay
    before an automatic declare.
    """
    _refuse_fees_without_a_zone(db, payload)
    lost = _lost_amounts(db, payload)
    _refuse_a_currency_change_in_use(db, payload, lost)
    _store_fee_settings(db, payload, lost)
    return _settings(db)


def _refuse_a_currency_change_in_use(
    db: Session, payload: FeeSettingsIn, lost: dict[SettingKey, int | None]
) -> None:
    """409 `currency_in_use` for a currency changed or cleared under stored amounts."""
    stored = fees.currency(db)
    if (
        stored is not None
        and payload.currency != stored
        and fees.currency_in_use(db, payload.block_at_minor, *lost.values())
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": (
                    "Rules, fees, a block limit or a lost copy's charges carry amounts in this currency."
                ),
                "code": CURRENCY_IN_USE,
            },
        )


def _store_fee_settings(db: Session, payload: FeeSettingsIn, lost: dict[SettingKey, int | None]) -> None:
    """Write every fee setting, an unset one as the empty string."""
    settings_store.set_value(db, SettingKey.FEES_ENABLED, "true" if payload.enabled else "false")
    settings_store.set_value(db, SettingKey.FEE_CURRENCY, payload.currency or "")
    block = payload.block_at_minor
    settings_store.set_value(db, SettingKey.FEE_BLOCK_AT_MINOR, "" if block is None else str(block))
    for key, amount in lost.items():
        settings_store.set_value(db, key, "" if amount is None else str(amount))
    days = _lost_after_days(db, payload)
    settings_store.set_value(db, SettingKey.LOST_AFTER_DAYS, "" if days is None else str(days))


def _categories_out(db: Session, rows: list[PatronCategory]) -> list[PatronCategoryOut]:
    """These categories with their patron counts, in one grouped statement."""
    counts = dict(
        db.execute(
            select(Patron.category_id, func.count())
            .where(Patron.category_id.in_([row.id for row in rows]))
            .group_by(Patron.category_id)
        ).all()
    )
    return [
        PatronCategoryOut(
            id=row.id,
            name=row.name,
            created_at=row.created_at,
            retired_at=row.retired_at,
            patron_count=counts.get(row.id, 0),
        )
        for row in rows
    ]


@refuses(status.HTTP_404_NOT_FOUND)
def _category(category_id: RowId, db: DbSession) -> PatronCategory:
    category = db.get(PatronCategory, category_id)
    if category is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")
    return category


CategoryById = Annotated[PatronCategory, Depends(_category)]


def _refuse_a_taken_name(db: Session, name: str, other_than: int | None = None) -> None:
    """409 where a category not retired already carries this name, case folded."""
    taken = db.scalar(
        select(PatronCategory.id).where(
            PatronCategory.name_folded == fold_category_name(name),
            PatronCategory.retired_at.is_(None),
            PatronCategory.id != (other_than or 0),
        )
    )
    if taken is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "Another category already carries this name.", "code": CATEGORY_NAME_TAKEN},
        )


def _refuse_a_retired(category: PatronCategory) -> None:
    if category.retired_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "This category is retired.", "code": CATEGORY_RETIRED},
        )


def _refuse_the_members_category(db: Session, category: PatronCategory) -> None:
    """409 while members borrow under this category: retiring it would move
    them to the default terms without anybody choosing it, as moving its
    patrons would."""
    if circulation.member_category(db) == category.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "Members borrow under this category. Name another for them first.",
                "code": CATEGORY_FOR_MEMBERS,
            },
        )


@router.get("/categories", response_model=list[PatronCategoryOut])
def list_categories(db: DbSession) -> list[PatronCategoryOut]:
    """Every category, retired ones included, by name. A retired one is never
    offered for a patron, and keeps the name past fees were charged under."""
    rows = list(db.scalars(select(PatronCategory).order_by(PatronCategory.name_folded, PatronCategory.id)))
    return _categories_out(db, rows)


@router.post("/categories", response_model=PatronCategoryOut, status_code=status.HTTP_201_CREATED)
def create_category(payload: PatronCategoryIn, db: DbSession) -> PatronCategoryOut:
    """Add a category. **409** `category_name_taken` where one not retired
    carries the name in any case; a retired one's name may be reused."""
    _refuse_a_taken_name(db, payload.name)
    category = PatronCategory(name=payload.name, created_at=_now())
    db.add(category)
    db.commit()
    return _categories_out(db, [category])[0]


@router.patch("/categories/{category_id}", response_model=PatronCategoryOut)
def rename_category(category: CategoryById, payload: PatronCategoryIn, db: DbSession) -> PatronCategoryOut:
    """Rename a category; its rules stay with it, since they key its id.
    **409** `category_name_taken` as on create, and `category_retired`."""
    _refuse_a_retired(category)
    _refuse_a_taken_name(db, payload.name, other_than=category.id)
    category.name = payload.name
    db.commit()
    return _categories_out(db, [category])[0]


@router.post("/categories/{category_id}/retire", response_model=PatronCategoryOut)
def retire_category(category: CategoryById, db: DbSession) -> PatronCategoryOut:
    """Retire a category, supersede its fee rules and delete its loan terms, in
    one transaction.

    **409** `category_in_use` with `count` while any patron carries it, and
    `category_for_members` while members borrow under it
    (`SettingKey.MEMBER_LOAN_CATEGORY`); either changes nothing. Retiring a
    retired category answers it unchanged.
    """
    if category.retired_at is None:
        _refuse_the_members_category(db, category)
        count = fees.retire(db, category, _now())
        if count:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "message": "Patrons still carry this category. Move them first.",
                    "code": CATEGORY_IN_USE,
                    "count": count,
                },
            )
        circulation.category_gone(db, category.id)
        db.commit()
    return _categories_out(db, [category])[0]


@router.get("/rules", response_model=list[FeeRuleOut])
def list_rules(db: DbSession, admin: Admin) -> list[FeeRuleOut]:
    """Every overdue rule: those in force first, then the history, newest first.

    **Less those on a collection the admin may not be told exists**, asked of
    `Shelving` as `_rule_key` asks it. Without that a bare `collection_id`
    tells the admin of a collection holding only another member's private
    books, and the screen calls it gone while it still lends. A rule on a
    deleted collection stays in the history: no row is left to withhold.
    """
    rows = list(db.scalars(select(FeeRule).order_by(FeeRule.superseded_at.is_not(None), FeeRule.id.desc())))
    withheld = Shelving.seen_by(db, admin.id).withheld(
        {row.collection_id for row in rows if row.collection_id is not None}
    )
    return [FeeRuleOut.model_validate(row) for row in rows if row.collection_id not in withheld]


def _side(value: str) -> int | None:
    return None if value == DEFAULT_KEY else int(value)


def _not_found(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)


@refuses(status.HTTP_404_NOT_FOUND)
def _rule_key(category: KeySide, collection: KeySide, db: DbSession, admin: Admin) -> fees.RuleKey:
    """The key a rule path names: `default` for the null side. 404 for a
    category that does not exist and for a collection the admin may not be
    told exists; 409 for a retired category, which no new rule may name.

    **The collection is asked of `Shelving`, never read by id.** An admin has
    no privilege over another member's private books, so a bare read would
    answer 404 or not for a collection holding only those, and that answer is
    the existence `Shelving` withholds."""
    key = (_category_side(category, db), _side(collection))
    if key[1] is not None:
        shelving = Shelving.seen_by(db, admin.id)
        if key[1] > MAX_ROW_ID or shelving.resolve(key[1]) is None:
            raise _not_found("Collection not found.")
    return key


RuleKeyInPath = Annotated[fees.RuleKey, Depends(_rule_key)]


@refuses(status.HTTP_404_NOT_FOUND)
def _category_side(category: KeySide, db: DbSession) -> int | None:
    """The category a rule path names, null for `default`. 404 for one that
    does not exist; 409 for a retired one, which no new rule may name."""
    category_id = _side(category)
    if category_id is None:
        return None
    row = db.get(PatronCategory, category_id) if category_id <= MAX_ROW_ID else None
    if row is None:
        raise _not_found("Category not found.")
    _refuse_a_retired(row)
    return category_id


CardRuleKeyInPath = Annotated[int | None, Depends(_category_side)]


@router.put("/rules/{category}/{collection}", response_model=FeeRuleOut)
def set_rule(key: RuleKeyInPath, payload: FeeTermsIn, db: DbSession, admin: Admin) -> FeeRuleOut:
    """Set the overdue rule for one key, superseding the one in force.

    `default` on either side is the null key: `/rules/default/default` is
    the library's default rule. A loan already out keeps the rule it was
    stamped with (owner, Q70).
    """
    rule = fees.set_rule(db, key, payload, admin.id, _now())
    db.commit()
    return FeeRuleOut.model_validate(rule)


@router.delete("/rules/{category}/{collection}", status_code=status.HTTP_204_NO_CONTENT)
def remove_rule(key: RuleKeyInPath, db: DbSession) -> Response:
    """Remove the rule for one key, so the lookup falls through to the next.
    A key with no rule in force answers 204 too, since it is already removed."""
    fees.remove_rule(db, key, _now())
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/card-rules", response_model=list[CardFeeRuleOut])
def list_card_rules(db: DbSession) -> list[CardFeeRuleOut]:
    """Every card fee rule: those in force first, then the history, newest first."""
    rows = db.scalars(
        select(CardFeeRule).order_by(CardFeeRule.superseded_at.is_not(None), CardFeeRule.id.desc())
    )
    return [CardFeeRuleOut.model_validate(row) for row in rows]


@router.put("/card-rules/{category}", response_model=CardFeeRuleOut)
def set_card_rule(
    # unbounded ok: `_category_side` answers 404 for an id past MAX_ROW_ID before any query.
    category_id: CardRuleKeyInPath,
    payload: CardFeeTermsIn,
    db: DbSession,
    admin: Admin,
) -> CardFeeRuleOut:
    """Set the yearly card fee for one category, `default` for every patron
    whose category has none, superseding the one in force. A card fee already
    charged keeps its amount."""
    rule = fees.set_card_rule(db, category_id, payload, admin.id, _now())
    db.commit()
    return CardFeeRuleOut.model_validate(rule)


@router.delete("/card-rules/{category}", status_code=status.HTTP_204_NO_CONTENT)
def remove_card_rule(
    # unbounded ok: `_category_side` answers 404 for an id past MAX_ROW_ID before any query.
    category_id: CardRuleKeyInPath,
    db: DbSession,
) -> Response:
    """Remove the card fee rule for one category, so the lookup falls through
    to the default. A category with no rule in force answers 204 too."""
    fees.remove_card_rule(db, category_id, _now())
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── Settling ──────────────────────────────────────────────────────────────────
#
# Three more routers: a patron's ledger under `/api/patrons/{id}`, beside the
# record, its reading, paying and yearly card fee for any member (`desk_router`) and its
# judgements for an admin (`patron_router`); and a receipt under
# `/api/receipts`, an admin's.
# **A station may take money, charge the card fee and read a bill, never forgive or void one**: the
# waive, the hand charge and the void are judgements recorded against a person
# and carry no `station_route` mark, so a station's token is refused there by
# construction (`auth.station_route`).

patron_router = APIRouter(
    prefix="/api/patrons",
    tags=["fees"],
    dependencies=[Depends(require_admin), Depends(library_mode_only)],
)
#: The desk's half of a patron's ledger (Q231), and the yearly card fee (Q267): any member signed in, in
#: library mode alone. What stays a judgement, the hand charge, the waiver and
#: the void (831), stays on the admin's routers.
desk_router = APIRouter(
    prefix="/api/patrons",
    tags=["fees"],
    dependencies=[Depends(get_current_user), Depends(library_mode_only)],
)
receipt_router = APIRouter(
    prefix="/api/receipts",
    tags=["fees"],
    dependencies=[Depends(require_admin), Depends(library_mode_only)],
)
#: A refund's void: a judgement, an admin's in their own session, as a receipt's is.
refund_router = APIRouter(
    prefix="/api/refunds",
    tags=["fees"],
    dependencies=[Depends(require_admin), Depends(library_mode_only)],
)


def _refused(error: fees.Unprocessable | fees.Conflict) -> HTTPException:
    """**400 and not 422** for what the request makes impossible: the committed
    schema types a 422 `detail` as FastAPI's array of validation entries, so
    this object under it is read by a generated client as a list
    (`tests/test_errors.py`). Two literal statuses rather than one chosen, so
    that rule and `tests/test_refusals.py` can read each."""
    detail = {"message": str(error), "code": error.code}
    if isinstance(error, fees.Unprocessable):
        return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


@refuses(status.HTTP_404_NOT_FOUND)
def _patron(patron_id: RowId, db: DbSession) -> Patron:
    patron = db.get(Patron, patron_id)
    if patron is None:
        raise _not_found("Patron not found.")
    return patron


@refuses(status.HTTP_404_NOT_FOUND)
def _fee(fee_id: RowId, db: DbSession) -> Fee:
    fee = db.get(Fee, fee_id)
    if fee is None:
        raise _not_found("Fee not found.")
    return fee


@refuses(status.HTTP_404_NOT_FOUND)
def _receipt(receipt_id: RowId, db: DbSession) -> Receipt:
    receipt = db.get(Receipt, receipt_id)
    if receipt is None:
        raise _not_found("Receipt not found.")
    return receipt


@refuses(status.HTTP_404_NOT_FOUND)
def _refund(refund_id: RowId, db: DbSession) -> Refund:
    refund = db.get(Refund, refund_id)
    if refund is None:
        raise _not_found("Refund not found.")
    return refund


PatronById = Annotated[Patron, Depends(_patron)]
FeeById = Annotated[Fee, Depends(_fee)]
ReceiptById = Annotated[Receipt, Depends(_receipt)]
RefundById = Annotated[Refund, Depends(_refund)]


def _fees_out(db: Session, viewer: User, owing: list[fees.Owing]) -> list[FeeOut]:
    """These fees as `viewer` reads them, each loan through `Loans.seen_by`
    and each title through the Shelf, so a copy the viewer may not see is
    `withheld` and named by nothing. Three statements for the lot, the refund
    due among them. A hand charge's reason is withheld at a counter
    (`_at_a_counter`)."""
    counter = _at_a_counter(db, viewer)
    due = fees.refund_due(db, [row.fee.id for row in owing])
    loan_ids = {row.fee.loan_id for row in owing if row.fee.loan_id is not None}
    seen = Loans.seen_by(db, viewer.id).with_ids(loan_ids)
    titles = {
        book.id: book.title
        for book in Shelf.seen_by(db, viewer.id)
        .where(Book.id.in_({loan.book_id for loan in seen.values()}))
        .select(Book.id, Book.title)
    }
    return [
        FeeOut(
            id=row.fee.id,
            kind=row.fee.kind,
            currency=row.fee.currency,
            amount_minor=row.fee.amount_minor,
            paid_minor=row.paid_minor,
            forgiven_minor=row.forgiven_minor,
            owed_minor=row.owed_minor,
            late_days=row.fee.late_days,
            charged_days=row.fee.charged_days,
            reason=None if counter else row.fee.reason,
            charged_at=row.fee.charged_at,
            loan=_loan_out(row.fee.loan_id, seen, titles),
            extends_from=None if counter else row.fee.extends_from,
            extended_to=None if counter else row.fee.extended_to,
            replacement_source=row.fee.replacement_source,
            found_at=row.fee.found_at,
            refund_due_minor=due.get(row.fee.id, 0),
        )
        for row in owing
    ]


def _loan_out(loan_id: int | None, seen: dict[int, Loan], titles: dict[int, str]) -> FeeLoanOut | None:
    if loan_id is None:
        return None
    return fee_loan(seen.get(loan_id), titles)


def _usernames(db: Session, user_ids: Iterable[int | None]) -> dict[int, str]:
    ids = {user_id for user_id in user_ids if user_id is not None}
    return dict(db.execute(select(User.id, User.username).where(User.id.in_(ids))).tuples().all())


def _at_a_counter(db: Session, viewer: User) -> bool:
    """Whether this request is a joined station's or a member's, which read a
    bill and a receipt without the patron's name, card number or any reason
    written about them.

    **A member reads as a station does** (Q231): the desk takes money from the
    person holding the card and needs nothing about them read back. The whole
    card number and the reasons written about a patron, a hand charge's or a
    void's, are an admin's.

    **Read off the Session, as the Shelf reads it**, so every serialiser here
    withholds them without a route passing a flag it could forget. A station
    is a shared device at a counter whose bearer can walk sequential patron
    and receipt ids: without this it reads every patron's name, the card
    number that lends at the desk, and the judgements written about them. The
    patron at the counter holds their card and needs none of it read back.
    """
    return joined_station(db) is not None or not viewer.is_admin


def _receipts_out(db: Session, viewer: User, receipts: list[Receipt]) -> list[ReceiptOut]:
    """These receipts with a line per fee each paid, as the print view reads
    them. Nobody is named at a counter (`_at_a_counter`)."""
    counter = _at_a_counter(db, viewer)
    paid = fees.paid_on(db, [receipt.id for receipt in receipts])
    owing = fees.owing_of(db, {line.fee_id for lines in paid.values() for line in lines})
    shown = {fee.id: fee for fee in _fees_out(db, viewer, list(owing.values()))}
    names = _usernames(db, [r.taken_by_user_id for r in receipts] + [r.voided_by_user_id for r in receipts])
    named: set[int | None] = set() if counter else {r.patron_id for r in receipts}
    patrons = {patron.id: patron for patron in db.scalars(select(Patron).where(Patron.id.in_(named)))}
    out = []
    for receipt in receipts:
        patron = patrons.get(receipt.patron_id) if receipt.patron_id is not None else None
        out.append(
            ReceiptOut(
                id=receipt.id,
                patron_id=receipt.patron_id,
                patron_name=None if patron is None else patron.full_name,
                card_number=None if patron is None else patron.card_number,
                currency=receipt.currency,
                total_minor=receipt.total_minor,
                method=receipt.method,
                taken_at=receipt.taken_at,
                taken_by=names[receipt.taken_by_user_id],
                at_station=receipt.at_station,
                voided_at=receipt.voided_at,
                voided_by=None if receipt.voided_by_user_id is None else names[receipt.voided_by_user_id],
                void_reason=None if counter else receipt.void_reason,
                for_another=receipt.for_another,
                payer_name=None if counter else receipt.payer_name,
                lines=[
                    ReceiptLineOut(fee_id=line.fee_id, amount_minor=line.amount_minor, fee=shown[line.fee_id])
                    for line in paid[receipt.id]
                ],
            )
        )
    return out


def _refunds_out(db: Session, viewer: User, refunds: list[Refund]) -> list[RefundOut]:
    """These refunds, each naming who gave and who voided it; the void's
    reason is withheld at a counter (`_at_a_counter`)."""
    counter = _at_a_counter(db, viewer)
    names = _usernames(db, [r.given_by_user_id for r in refunds] + [r.voided_by_user_id for r in refunds])
    return [
        RefundOut(
            id=refund.id,
            patron_id=refund.patron_id,
            fee_id=refund.fee_id,
            currency=refund.currency,
            amount_minor=refund.amount_minor,
            method=refund.method,
            given_at=refund.given_at,
            given_by=names[refund.given_by_user_id],
            at_station=refund.at_station,
            voided_at=refund.voided_at,
            voided_by=None if refund.voided_by_user_id is None else names[refund.voided_by_user_id],
            void_reason=None if counter else refund.void_reason,
        )
        for refund in refunds
    ]


def _ledger(db: Session, viewer: User, patron: Patron) -> PatronFeesOut:
    owing = fees.balance(db, patron.id)
    code = fees.currency(db)
    lines, receipts, refunds = _as_read_by(db, viewer, patron, owing)
    return PatronFeesOut(
        currency=code,
        currency_exponent=None if code is None else EXPONENTS[code],
        owed_minor=fees.total_owed(owing),
        fees=lines,
        receipts=receipts,
        refunds=refunds,
    )


def _as_read_by(
    db: Session, viewer: User, patron: Patron, owing: list[fees.Owing]
) -> tuple[list[FeeOut], list[ReceiptOut], list[RefundOut]]:
    """The fee lines, receipts and refunds of a bill `viewer` reads.

    **A member reads the open fee lines alone and no receipt or refund**
    (Q132): what is left to take, which is what the desk takes money against,
    and a found copy's money still due back, which a station gives (Q187). A
    closed line, paid or forgiven, and every receipt and refund, a voided one
    with who voided it included, are the patron's history with the library,
    which stays an admin's. A payment's own receipt comes back on
    `take_payment`, a refund's on `give_refund`. A station reads as whoever it
    was enrolled for.
    """
    if not viewer.is_admin:
        return _fees_out(db, viewer, _open_lines(db, owing)), [], []
    return (
        _fees_out(db, viewer, owing),
        _receipts_out(db, viewer, fees.receipts_of(db, patron.id)),
        _refunds_out(db, viewer, fees.refunds_of(db, patron.id)),
    )


def _open_lines(db: Session, owing: list[fees.Owing]) -> list[fees.Owing]:
    """The lines a counter reads: something left to pay, or money due back."""
    due = fees.refund_due(db, [row.fee.id for row in owing])
    return [row for row in owing if row.owed_minor > 0 or row.fee.id in due]


@desk_router.get("/{patron_id}/fees", response_model=PatronFeesOut)
@station_route
def get_patron_fees(patron: PatronById, db: DbSession, clerk: Clerk) -> PatronFeesOut:
    """A patron's ledger: what is left in all, every fee oldest first with
    what was paid and forgiven on it, and every receipt newest first. Any
    member in library mode reads the open fees alone and no receipt
    (`_as_read_by`); a member and a station read without the patron's name,
    card or any reason (`_at_a_counter`)."""
    return _ledger(db, clerk, patron)


@desk_router.post("/{patron_id}/payments", response_model=ReceiptOut, status_code=status.HTTP_201_CREATED)
@station_route
def take_payment(
    patron: PatronById,
    payload: PaymentIn,
    response: Response,
    db: DbSession,
    clerk: Clerk,
    # unbounded ok: set by `get_current_user` from a station row, never by the caller.
    station: Annotated[int | None, Depends(enrolled_station)],
) -> ReceiptOut:
    """Take a payment and allocate it, oldest fees first unless `fee_ids`
    names them. Any member in library mode may, and a station.

    **201** with the new receipt; **200** with the first one where its
    `request_key` was sent before, writing nothing. **400** `overpaid` past
    what is owed, `fee_not_owed` for a named fee not this patron's or settled,
    `mixed_currencies`; **409** `request_key_taken` for another patron's key.
    """
    payment = fees.Payment(
        total_minor=payload.total_minor,
        method=payload.method,
        request_key=payload.request_key,
        fee_ids=payload.fee_ids,
    )
    try:
        receipt, new = fees.pay(db, patron.id, payment, clerk, station is not None, _now())
    except (fees.Unprocessable, fees.Conflict) as error:
        db.rollback()
        raise _refused(error) from error
    db.commit()
    if not new:
        response.status_code = status.HTTP_200_OK
    return _receipts_out(db, clerk, [receipt])[0]


# Paying for another patron (ticket 825, section 7 of its third design; Q160 to
# Q162). **A member's in their own session, never a station's**: no
# `station_route` mark, so a station's token is refused, and nothing reaches a
# Lectern, which would answer an amount for any name typed in a public room.


@desk_router.get("/{patron_id}/pay-for-another", response_model=PayForAnotherOut)
def pay_for_another_view(patron: PatronById, db: DbSession, clerk: Clerk) -> PayForAnotherOut:
    """What a member tells the person paying for this patron (Q160): the open
    total, its currency and how many late items it holds, and nothing else.

    **A view of its own, not the ledger turned to face the payer**, so no
    title, date, card or fee line is in the answer to glimpse."""
    owing = fees.balance(db, patron.id)
    code = owing[0].fee.currency if owing else fees.currency(db)
    return PayForAnotherOut(
        currency=code,
        currency_exponent=None if code is None else EXPONENTS[code],
        owed_minor=fees.total_owed(owing),
        late_items=fees.late_items(owing),
    )


@desk_router.post(
    "/{patron_id}/pay-for-another", response_model=ReceiptForAnotherOut, status_code=status.HTTP_201_CREATED
)
def take_payment_for_another(
    patron: PatronById,
    payload: PaymentForAnotherIn,
    response: Response,
    background: BackgroundTasks,
    db: DbSession,
    clerk: Clerk,
) -> ReceiptForAnotherOut:
    """Take money another person brought for this patron, oldest fees first,
    and answer the payer's receipt (Q160, Q161).

    The receipt row is marked `for_another`, with the member who took it;
    partial amounts are taken, more than is owed is **400** `overpaid`, and
    the other refusals are `take_payment`'s. **201** mails the patron the
    amount and the day, and the payer only where `payer_name` was sent;
    **200** answers the first receipt where `request_key` was sent before,
    writing and mailing nothing.
    """
    payment = fees.Payment(
        total_minor=payload.total_minor,
        method=payload.method,
        request_key=payload.request_key,
        for_another=True,
        payer_name=payload.payer_name,
    )
    try:
        receipt, new = fees.pay(db, patron.id, payment, clerk, False, _now())
    except (fees.Unprocessable, fees.Conflict) as error:
        db.rollback()
        raise _refused(error) from error
    db.commit()
    if new:
        post_mail(background, patron_access.paid_for_you_notice(db, patron, receipt))
    else:
        response.status_code = status.HTTP_200_OK
    return ReceiptForAnotherOut(
        id=receipt.id,
        payee=_surname_and_initial(patron),
        library=library_name(db),
        currency=receipt.currency,
        currency_exponent=EXPONENTS[receipt.currency],
        total_minor=receipt.total_minor,
        taken_at=receipt.taken_at,
        payer_name=receipt.payer_name,
    )


def _surname_and_initial(patron: Patron) -> str:
    """`Müller, A.` for Anna Müller: enough for the payer to know whose debt it was, and no more."""
    given = (patron.given_names or "").strip()
    return f"{patron.surname}, {given[0]}." if given else patron.surname


@desk_router.post("/{patron_id}/refunds", response_model=RefundOut, status_code=status.HTTP_201_CREATED)
@refuses(status.HTTP_403_FORBIDDEN)
@station_route
def give_refund(
    patron: PatronById,
    payload: RefundIn,
    response: Response,
    db: DbSession,
    clerk: Clerk,
    # unbounded ok: set by `get_current_user` from a station row, never by the caller.
    station: Annotated[int | None, Depends(enrolled_station)],
) -> RefundOut:
    """Give back money paid on a found copy's replacement (ticket 844, owner
    Q186). **An admin, or any joined station whoever enrolled it** (Q187,
    Q233); a member in their own session is 403. Changes no balance.

    **201** with the new refund; **200** with the first one where its
    `request_key` was sent before, writing nothing. **422** `over_refund`
    above what is due back on the fee, a fee nothing is due on included;
    **400** `fee_not_refundable` for a fee not this patron's; **409**
    `request_key_taken` for another patron's key.
    """
    _refuse_a_refund_by(clerk, db)
    refunding = fees.Refunding(
        fee_id=payload.fee_id,
        amount_minor=payload.amount_minor,
        method=payload.method,
        request_key=payload.request_key,
    )
    try:
        refund, new = fees.give_refund(db, patron.id, refunding, clerk, station is not None, _now())
    except fees.Unprocessable as error:
        db.rollback()
        raise _over_refund(error) from error
    except fees.Conflict as error:
        db.rollback()
        raise _refused(error) from error
    db.commit()
    if not new:
        response.status_code = status.HTTP_200_OK
    return _refunds_out(db, clerk, [refund])[0]


def _refuse_a_refund_by(user: User, db: Session) -> None:
    """403 unless `user` may give a refund: an admin, or any joined station
    (owner, Q187 and Q233). A member in their own browser stays refused, as
    at a declare lost."""
    if user.is_admin or joined_station(db) is not None:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN, detail="Only an admin or a station gives a refund"
    )


def _over_refund(error: fees.Unprocessable) -> Exception:
    """A refund above what is due back answers **422** as a validation entry
    on `amount_minor`, the shape the committed schema types a 422 by
    (`_refused` says why a dict detail is not); any other refusal 400."""
    if error.code != fees.OVER_REFUND:
        return _refused(error)
    return RequestValidationError([{"type": error.code, "loc": ("body", "amount_minor"), "msg": str(error)}])


@patron_router.post("/{patron_id}/charges", response_model=FeeOut, status_code=status.HTTP_201_CREATED)
def charge_by_hand(patron: PatronById, payload: HandChargeIn, db: DbSession, admin: Admin) -> FeeOut:
    """Charge a patron by hand, with a reason, in the library's currency.
    Never at a station. **409** `fees_not_in_force` with fees switched off."""
    try:
        fee = fees.charge_by_hand(db, patron, payload.amount_minor, payload.reason, admin, _now())
    except fees.Conflict as error:
        db.rollback()
        raise _refused(error) from error
    db.commit()
    return _fees_out(db, admin, list(fees.owing_of(db, [fee.id]).values()))[0]


@desk_router.post("/{patron_id}/card-fee", response_model=FeeOut, status_code=status.HTTP_201_CREATED)
@station_route
def charge_card_fee(patron: PatronById, db: DbSession, clerk: Clerk) -> FeeOut:
    """Charge the patron's yearly card fee, at the amount their rule charges
    now. Any member in library mode may (Q267), and a station: the amount is
    the rule's, not a judgement. Paid or waived in full, it moves the
    registration on a year.

    **409** `fees_not_in_force`; `card_fee_open` while a card fee of theirs is
    unsettled; `no_card_fee` where the no fees mark is set or their rule is
    free or absent.
    """
    try:
        fee = fees.charge_card_fee(db, patron, clerk, _now())
    except fees.Conflict as error:
        db.rollback()
        raise _refused(error) from error
    db.commit()
    return _fees_out(db, clerk, list(fees.owing_of(db, [fee.id]).values()))[0]


@router.post("/{fee_id}/waive", response_model=FeeOut)
def waive_fee(fee: FeeById, payload: WaiverIn, db: DbSession, admin: Admin) -> FeeOut:
    """Waive what is left of a fee, or `amount_minor` of it, with a reason.
    Never at a station. **400** `overwaived` past what is left; **409**
    `fee_settled` with nothing left, `fee_anonymised` once it names nobody."""
    try:
        fees.waive(db, fee, payload.amount_minor, payload.reason, admin, _now())
    except (fees.Unprocessable, fees.Conflict) as error:
        db.rollback()
        raise _refused(error) from error
    db.commit()
    return _fees_out(db, admin, list(fees.owing_of(db, [fee.id]).values()))[0]


@router.get("/log", response_model=Page[FeeLogEntryOut])
def fee_log(db: DbSession, admin: Admin, paging: Paging) -> Page[FeeLogEntryOut]:
    """The fee log, newest first: payments, voids, waivers, write offs, hand
    charges, card fees, lost charges, found copies, refunds and their voids,
    and rule changes, each with who and when."""
    withheld = Shelving.seen_by(db, admin.id).withheld(
        db.scalars(select(FeeRule.collection_id).where(FeeRule.collection_id.is_not(None)).distinct())
    )
    lines, total = fees.log(db, withheld, paging.offset, paging.limit)
    names = _usernames(db, [line.by_user_id for line in lines])
    return Page[FeeLogEntryOut](
        items=[
            FeeLogEntryOut(
                at=line.at,
                event=line.event,
                by=None if line.by_user_id is None else names[line.by_user_id],
                patron_id=line.patron_id,
                fee_id=line.fee_id,
                receipt_id=line.receipt_id,
                rule_id=line.rule_id,
                currency=line.currency,
                amount_minor=line.amount_minor,
                reason=line.reason,
            )
            for line in lines
        ],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@receipt_router.get("/{receipt_id}", response_model=ReceiptOut)
@station_route
def get_receipt(receipt: ReceiptById, db: DbSession, admin: Admin) -> ReceiptOut:
    """One receipt, to show and to print. A station may."""
    return _receipts_out(db, admin, [receipt])[0]


@receipt_router.post("/{receipt_id}/void", response_model=ReceiptOut)
def void_receipt(receipt: ReceiptById, payload: VoidIn, db: DbSession, admin: Admin) -> ReceiptOut:
    """Void a receipt with a reason, once: what it paid is owed again, and a
    card fee it settled moves the registration back unless an admin has
    edited the date since. Never at a station. **409** `receipt_voided`,
    `receipt_anonymised`; `card_fee_moved_since` while a later card fee moved
    the registration on from one it settled, until that receipt is voided;
    `refunded` while a refund gives back what it paid, until the refund is."""
    try:
        fees.void(db, receipt, payload.reason, admin, _now())
    except fees.Conflict as error:
        db.rollback()
        raise _refused(error) from error
    db.commit()
    return _receipts_out(db, admin, [receipt])[0]


@refund_router.post("/{refund_id}/void", response_model=RefundOut)
def void_refund(refund: RefundById, payload: VoidIn, db: DbSession, admin: Admin) -> RefundOut:
    """Void a refund with a reason, once: what it gave back is due again.
    Never at a station. **409** `refund_voided`, `refund_anonymised`."""
    try:
        fees.void_refund(db, refund, payload.reason, admin, _now())
    except fees.Conflict as error:
        db.rollback()
        raise _refused(error) from error
    db.commit()
    return _refunds_out(db, admin, [refund])[0]
