"""Patrons: the admin's register of borrowers who are not members, and
the member's search at the desk.

**Every route on `router` is admin only, and the gate is on the router**, not
on each handler, so a route added to this file later cannot forget it. The gate runs
before the lookup, so a member asking about an id that does not exist is
answered 403 exactly as for one that does, and learns nothing about which ids
are taken. `models.Patron` says why this record is held to that.

**The search needs a term and returns a capped list**, never the register
whole: a search is how staff find the person in front of them.

**Every record carries the patron's open loans** (owner, 2026-11-20), so the
desk can see what somebody holds. `_records` fills them, read through
`Loans.seen_by` the admin, so a loan over a Book the admin may not see stays
off the record like everywhere else.

**The card doors print library cards** (`labels.layout_cards`): a plan and a
PDF over one function, `_card_plan`, as the label doors are, sharing their
stocks, profiles and rations through `routers.labels.sheet`.

**Two doors for a member, each on its own router** so the admin gate above
stays whole, and each in library mode alone. `desk` (Q138): a member finds the
patron in front of them by name or card, and reads the name, the card's last
four and its expiry. `registration` (Q231): a member registers a patron, and
reads back the name, the whole card number and the expiry, never the contact
details typed. Editing, erasing, cards, accounts and the full search stay here.

**The staff record, `records`** (Q132, Q133): a member in library mode and
an admin read one patron's record with the loan history retention keeps and
the staff notes, add a note, and renew a free patron (ticket 877); an admin
also corrects or deletes a note and exports the patron. Every title goes
through the viewer's Shelf. Its own router for `desk`'s reason.
"""

from collections.abc import Iterable
from datetime import UTC, date, datetime
from functools import partial
from types import MappingProxyType
from typing import Annotated, Any, Final

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Response,
    UploadFile,
    status,
)
from fastapi.exceptions import RequestValidationError
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

import circulation
import downloads
import fees
import labels
import lending
import lifecycle
import patron_access
import patron_import
import patrons
import printing
import serialisation
import settings_store
import staff_log
from accounts import now
from auth import get_current_user, require_admin
from config import MAX_UPLOAD_BYTES
from dependencies import DbSession, Paging, RowId, library_mode_only
from enums import (
    CodeDelivery,
    ContactNotice,
    PasswordSetVia,
    PatronBlockKind,
    PatronCodePurpose,
    PatronMessageKind,
    SettingKey,
)
from lending import Loans, set_forgetting
from models import (
    PATRON_FIELDS_MAX,
    Book,
    BorrowerYear,
    FeeSettlement,
    Hold,
    Loan,
    LoanRequest,
    Patron,
    PatronAccount,
    PatronBlock,
    PatronCategory,
    PatronCode,
    PatronField,
    PatronListEntry,
    PatronMessage,
    PatronNote,
    PatronSession,
    Pickup,
    RecordReport,
    RefusedRequest,
    User,
)
from ratelimit import label_limiter, label_plan_limiter
from refusals import refuses
from routers import labels as label_doors
from routers.auth import post_mail
from routers.library import library_name
from routers.patron import patron_accounts_offered, restriction_out
from routers.purchase_suggestions import own_suggestions
from schemas import (
    DeskCardIn,
    PatronAccountOut,
    PatronBatchEdit,
    PatronBatchOut,
    PatronCodeOut,
    PatronCodeStateOut,
    PatronCreate,
    PatronFind,
    PatronFindOut,
    PatronFoundOut,
    PatronGuarantorOut,
    PatronInvite,
    PatronLoanOut,
    PatronOut,
    PatronRegister,
    PatronRegisteredOut,
    PatronRenewalIn,
    PatronSearch,
    PatronUpdate,
    PatronUpdatedOut,
)
from schemas.common import Page, RowIdField
from schemas.labels import CardPlanOut, CardRefused, CardRequest, PlannedCard
from schemas.patron import PatronFieldIn, PatronFieldOut, PatronFieldValueOut, StaffActionOut
from schemas.patron_card import PaidByAnotherOut
from schemas.patron_import import PatronImportOut, PatronImportPreviewOut
from schemas.patron_record import (
    HISTORY_SHOWN,
    LEFT_OUT,
    ExportCodeOut,
    ExportFeeOut,
    ExportHoldOut,
    ExportListedOut,
    ExportPickupOut,
    ExportReceiptOut,
    ExportRefundOut,
    ExportRequestOut,
    ExportSessionOut,
    ExportSettlementOut,
    PatronBlockIn,
    PatronBlockOut,
    PatronExportOut,
    PatronMessageOut,
    PatronNoteIn,
    PatronNoteOut,
    PatronRecordOut,
    RecordFeeOut,
    RecordLoanOut,
)
from schemas.record_report import ExportRecordReportOut
from shelf import Shelf, titles_awaited_by, titles_lent_or_held_for, titles_listed_by

router = APIRouter(prefix="/api/patrons", tags=["patrons"], dependencies=[Depends(require_admin)])
#: The member's door (Q138), on a router of its own and gated there for the
#: reason `router` is: any member signed in, and only in library mode. Under a
#: prefix outside `/api/patrons`, so every path under that one stays admin only.
desk = APIRouter(
    prefix="/api/patron-search",
    tags=["patrons"],
    dependencies=[Depends(get_current_user), Depends(library_mode_only)],
)
#: The member's registration (Q231), gated as `desk` is and for its reason.
registration = APIRouter(
    prefix="/api/patron-registrations",
    tags=["patrons"],
    dependencies=[Depends(get_current_user), Depends(library_mode_only)],
)


@refuses(status.HTTP_404_NOT_FOUND)
def _patron(patron_id: RowId, db: DbSession) -> Patron:
    """The patron with this id, or a 404. Serves `router` and `records`, each
    past its own gate, so nobody reaches it ungated."""
    patron = db.get(Patron, patron_id)
    if patron is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patron not found.")
    return patron


PatronById = Annotated[Patron, Depends(_patron)]
#: The admin the router's gate already resolved; FastAPI caches the dependency,
#: so naming it again costs nothing.
Admin = Annotated[User, Depends(require_admin)]


def _records(db: Session, admin: User, rows: list[Patron]) -> list[PatronOut]:
    """These patrons' records with the loans each still holds, how many
    claims each made and their values of the fields an admin defined, in four
    statements for them all."""
    held = Loans.seen_by(db, admin.id).open().to_patrons([row.id for row in rows])
    claims = Loans.seen_by(db, admin.id).claims_of([row.id for row in rows])
    book_ids = {loan.book_id for loans in held.values() for loan in loans}
    # The volume beside the title, so the desk tells Bd. 1 and Bd. 3 apart (ticket 867).
    shelved = {
        book.id: book
        for book in Shelf.seen_by(db, admin.id)
        .where(Book.id.in_(book_ids))
        .select(Book.id, Book.title, Book.volume)
    }
    extra = patrons.field_values(db, [row.id for row in rows])
    records = [PatronOut.model_validate(row) for row in rows]
    _fee_terms_shown(db, rows, records)
    _fill_accounts(db, rows, records)
    _fill_guarantors(db, rows, records)
    for record in records:
        record.open_loans = [
            PatronLoanOut(
                id=loan.id,
                book_id=loan.book_id,
                # Indexed, not `.get`: `Loans.seen_by` is rooted at the same
                # Shelf, so every loan's book is here. A miss is a scope that
                # drifted, and a 500 says so where `.get` would list a titleless loan.
                title=shelved[loan.book_id].title,
                volume=shelved[loan.book_id].volume,
                loaned_at=loan.loaned_at,
                due_at=loan.due_at,
                in_building=loan.in_building,
                claimed_returned_at=loan.claimed_returned_at,
            )
            for loan in held[record.id]
        ]
        record.claims = claims.get(record.id, 0)
        record.extra_fields = [
            PatronFieldValueOut(field_id=field.id, name=field.name, value=value)
            for field, value in extra[record.id]
        ]
    return records


def _fill_accounts(db: Session, rows: list[Patron], records: list[PatronOut]) -> None:
    """Each record's account and waiting code, built field by field and never off a row.

    **Explicit, so a hash or a digest is never one `model_validate` away** from
    every admin search: `PatronAccountOut` and `PatronCodeStateOut` name what
    the desk reads, and nothing else on either row reaches the wire.
    """
    states = patron_access.states(db, [row.id for row in rows], now())
    mail = patron_access.mail_ready(db) if rows else False
    for row, record in zip(rows, records, strict=True):
        state = states[row.id]
        account, code = state.account, state.live_code
        record.account = (
            None
            if account is None
            else PatronAccountOut(
                username=account.username,
                created_at=account.created_at,
                last_sign_in_at=account.last_sign_in_at,
                password_set_at=account.password_set_at,
                password_set_via=PasswordSetVia(account.password_set_via),
            )
        )
        record.live_code = (
            None
            if code is None
            else PatronCodeStateOut(
                purpose=PatronCodePurpose(code.purpose),
                delivery=CodeDelivery(code.delivery),
                expires_at=code.expires_at,
            )
        )
        record.invite_by_mail = mail and bool(record.email)


def _fill_guarantors(db: Session, rows: list[Patron], records: list[PatronOut]) -> None:
    """Each record's guarantor and the children it answers for, in one statement for them all.

    **Never off the row's relation**, which would read one guarantor per row
    of a fifty row search."""
    ids = [row.id for row in rows]
    named = {row.guarantor_id for row in rows if row.guarantor_id is not None}
    kin = db.scalars(
        select(Patron)
        .where(or_(Patron.id.in_(named), Patron.guarantor_id.in_(ids)))
        .order_by(Patron.surname, Patron.id)
    ).all()
    by_id = {person.id: person for person in kin}
    for row, record in zip(rows, records, strict=True):
        guarantor = by_id.get(row.guarantor_id or 0)
        record.guaranteed_by = None if guarantor is None else PatronGuarantorOut.model_validate(guarantor)
        record.guarantees = [
            PatronGuarantorOut.model_validate(child) for child in kin if child.guarantor_id == row.id
        ]


def _fee_terms_shown(db: Session, rows: list[Patron], records: list[PatronOut]) -> None:
    """Set on each record whether its card fee is due, or null its fee terms
    in a household, where fees do not exist."""
    if not settings_store.library_mode(db):
        for record in records:
            record.category_id = record.fee_exempt = None
        return
    due = fees.card_fees_due(db, rows, now())
    for record in records:
        record.card_fee_due = record.id in due


#: The `detail.code` on a typed card number that reads as a copy or an ISBN, so
#: the patron form words it in the reader's language.
CARD_COPY_SHAPED: Final = "card_copy_shaped"
#: The `detail.code` on a category that does not exist or is retired.
CATEGORY_UNAVAILABLE: Final = "category_unavailable"


def _fee_terms(db: Session, fields: dict[str, Any]) -> None:
    """Drop the fee terms from a household's write, where fees do not exist;
    in library mode, 409 `category_unavailable` for a category that does not
    exist or is retired, which no patron may be given."""
    if not settings_store.library_mode(db):
        fields.pop("category_id", None)
        fields.pop("fee_exempt", None)
        return
    category_id = fields.get("category_id")
    category = None if category_id is None else db.get(PatronCategory, category_id)
    if category_id is not None and (category is None or category.retired_at is not None):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "This category does not exist or is retired.", "code": CATEGORY_UNAVAILABLE},
        )


#: The 409 for each refusal the register words in English alone.
_CARD_CONFLICTS: Final[dict[patrons.CardRefusal, str]] = {
    "taken": "Another patron already carries this card number.",
    # Refused for good: the replaced card may still be in somebody's wallet,
    # and typing it onto another patron would lend on it.
    "withdrawn": "This card number belonged to a replaced card and cannot be given again.",
}


def _refuse_a_card_number(db: Session, card_number: str, other_than: int | None = None) -> None:
    """A 409 for a number shaped like a copy's or an ISBN, taken, or withdrawn.

    The copy shaped one carries a `code` so the form words it; not 422, which
    the schema types as an array of validation entries (`tests/test_errors.py`).
    """
    refusal = patrons.card_number_refusal(db, card_number, other_than=other_than)
    if refusal == "copy_shaped":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "This card number reads as a copy's number or an ISBN. Choose another.",
                "code": CARD_COPY_SHAPED,
            },
        )
    if refusal is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_CARD_CONFLICTS[refusal])


@router.post("/search", response_model=list[PatronOut])
def search_patrons(search: PatronSearch, db: DbSession, admin: Admin) -> list[PatronOut]:
    """The patrons whose name, email or card number contains the term, by surname.

    A required term and a capped page, so no single request lists the register.
    A term blank once stripped is refused rather than matching everybody.

    **A POST with the term in its body**, not a GET with it in the query: a
    reverse proxy and a server both log a request line with its query, and a
    log keeps a name where `patrons.erase` cannot reach it.
    """
    return _records(db, admin, patrons.search(db, search.q, search.limit))


#: The `detail.code` on a card job while the library has no name, so the card
#: dialog can point at the setting: a card without its issuer is a number
#: nobody can return.
LIBRARY_NAME_MISSING: Final = "library_name_missing"


def _card_plan(payload: CardRequest, db: Session) -> tuple[labels.Plan, int]:
    """The cards laid out, and how many requested ids name nobody.

    A 409 `library_name_missing` before anything is laid out, and the 400s
    `routers.labels.sheet` gives for the stock, the profile and the start.
    """
    stock, profile = label_doors.sheet(db, payload.stock, payload.profile, payload.start_at)
    requested = set(payload.patron_ids)
    holders = db.query(Patron).filter(Patron.id.in_(requested)).all()
    dated = settings_store.get_bool(db, SettingKey.CARD_SHOWS_VALID_UNTIL)
    caption = payload.valid_until_caption if dated else None
    cards = [labels.Card.of(holder, _valid_until(caption, holder.expires_on)) for holder in holders]
    # The layout judges the name, never this door: a test of its own here could
    # pass a name the layout draws as nothing, and the job would be a 500.
    try:
        plan = labels.layout_cards(cards, library_name(db), stock, profile=profile, start_at=payload.start_at)
    except labels.NoLibraryName:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "A card needs the library's name. Give one first.",
                "code": LIBRARY_NAME_MISSING,
            },
        ) from None
    return plan, len(requested) - len(holders)


def _valid_until(caption: str | None, expires_on: date | None) -> str | None:
    """The valid until line: the caption, then the date in ISO 8601, which reads
    the same in every language. None while the setting is off (`caption` None)
    and for a registration with no end."""
    if caption is None or expires_on is None:
        return None
    return f"{caption} {expires_on.isoformat()}".strip()


@router.post("/cards/plan", response_model=CardPlanOut)
def plan_cards(payload: CardRequest, db: DbSession, admin: Admin) -> CardPlanOut:
    """What `POST /api/patrons/cards/pdf` prints for the same body, as data.

    Writes nothing. **Rationed** on the label plan's counter, charged past the
    admin gate, since it is the same work (`routers.labels.plan_labels`).
    """
    label_plan_limiter.check(admin.username)
    plan, skipped = _card_plan(payload, db)
    return CardPlanOut(
        pages=plan.pages,
        printable=len(plan.placed),
        skipped=skipped,
        cards=[
            PlannedCard(
                patron_id=card.subject_id,
                page=card.page,
                slot=card.slot,
                barcode=None if card.bars is None else card.bars.value,
            )
            for card in plan.placed
        ],
        refused=[
            CardRefused(patron_id=row.subject_id, name=row.title, reason=row.reason) for row in plan.refused
        ],
    )


@router.post("/cards/pdf", response_class=Response, responses=label_doors.PDF_RESPONSES)
def card_pdf(payload: CardRequest, db: DbSession, admin: Admin) -> label_doors.PdfResponse:
    """The sheets `POST /api/patrons/cards/plan` describes for the same body, as a PDF.

    **409 when no card is placed**, every patron refused or skipped, as the
    label door answers. Named by date alone, never by a patron. Rationed on the
    label PDF's counter.
    """
    label_limiter.check(admin.username)
    plan, _ = _card_plan(payload, db)
    if not plan.placed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="No card in this selection can be printed"
        )
    filename = f"endpaper-cards-{downloads.datestamp()}.pdf"
    return label_doors.PdfResponse(content=labels.render_pdf(plan), headers=downloads.attachment(filename))


@desk.post("", response_model=PatronFindOut)
def find_patrons(find: PatronFind, db: DbSession) -> PatronFindOut:
    """The patrons a member at the desk finds by name, by their whole card or its last four, or by a slip.

    No email and no card prefix are matched, and a row carries the name, the
    card's last four and its expiry alone: `patrons.find_for_member` says why.
    **A live pickup's code scanned from its slip finds its patron alone**
    (`lending.patron_of_pickup_code`); a closed one's is searched as any term
    is. At most 25 rows, `more` saying the term needs narrowing; there is no
    next page. A POST with the term in its body for `search_patrons`' reason.
    """
    coded = lending.patron_of_pickup_code(db, find.q)
    found = db.get(Patron, coded) if coded is not None else None
    rows, more = ([found], False) if found is not None else patrons.find_for_member(db, find.q)
    return PatronFindOut(
        patrons=[
            PatronFoundOut(
                id=row.id,
                surname=row.surname,
                given_names=row.given_names,
                preferred_name=row.preferred_name,
                card_last_four=row.card_number[-patrons.CARD_TAIL :],
                expires_on=row.expires_on,
            )
            for row in rows
        ],
        more=more,
    )


#: The `detail.code` on a registration that may repeat a patron already
#: registered (ticket 880), beside the `count` found, at most `patrons.DUPLICATES_SHOWN`;
#: sent again with `warn_of_duplicates` left out it registers.
POSSIBLE_DUPLICATE: Final = "possible_duplicate"
#: The `detail.code` on a value for a patron field that does not exist.
FIELD_UNAVAILABLE: Final = "field_unavailable"
#: The `detail.code` on a patron field's name another field carries.
FIELD_NAME_TAKEN: Final = "field_name_taken"
#: The `detail.code` on a new patron field past `PATRON_FIELDS_MAX`.
FIELDS_FULL: Final = "fields_full"


def _refuse_a_duplicate(db: Session, fields: dict[str, Any], email: str | None) -> None:
    """A 409 `possible_duplicate` where `patrons.possible_duplicates` finds one,
    where the body asked for the warning. Pops `warn_of_duplicates` either way."""
    if not fields.pop("warn_of_duplicates", False):
        return
    found = patrons.possible_duplicates(db, fields["surname"], fields.get("given_names"), email)
    if found:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "This patron may already be registered.",
                "code": POSSIBLE_DUPLICATE,
                "count": len(found),
            },
        )


def _set_extra_fields(db: Session, patron_id: int, values: list[dict[str, Any]]) -> None:
    """Write the values sent for the fields an admin defined, last one sent for
    a field winning; 409 `field_unavailable` for a field that does not exist."""
    try:
        patrons.set_field_values(db, patron_id, {row["field_id"]: row.get("value") for row in values})
    except patrons.UnknownField:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "This patron field does not exist.", "code": FIELD_UNAVAILABLE},
        ) from None


def _register(db: Session, fields: dict[str, Any], by_user_id: int, *, by_email: bool) -> Patron:
    """Store a patron from these fields through `patrons.register`, which issues
    a card number where none was typed, and queue that card while
    `print_card_at_issue` is on (`printing.queue_card`).

    One typed is a 409 with `code: card_copy_shaped` where it reads as a copy's
    number or an ISBN, and a plain 409 where it is taken or withdrawn. Then a
    409 `possible_duplicate` (`_refuse_a_duplicate`), matching the email
    address too where `by_email`, which only the admin's door asks. Logged as
    registered by `by_user_id`, as `patrons.register` logs every registration.
    """
    issued = fields.get("card_number") is None
    if not issued:
        _refuse_a_card_number(db, fields["card_number"])
    _refuse_a_duplicate(db, fields, fields.get("email") if by_email else None)
    extra = fields.pop("extra_fields", [])
    at = datetime.now(UTC).replace(tzinfo=None)
    patron = patrons.register(db, fields, by_user_id, at)
    _set_extra_fields(db, patron.id, extra)
    if issued:
        printing.queue_card(db, [patron.id], at)
    db.commit()
    db.refresh(patron)
    return patron


@router.post("", response_model=PatronOut, status_code=status.HTTP_201_CREATED)
def create_patron(payload: PatronCreate, db: DbSession, admin: Admin) -> PatronOut:
    """Register a patron. A card number left out is issued; `_register` says
    how a typed one is refused."""
    fields = payload.model_dump()
    _fee_terms(db, fields)
    return _records(db, admin, [_register(db, fields, admin.id, by_email=True)])[0]


@registration.post("", response_model=PatronRegisteredOut, status_code=status.HTTP_201_CREATED)
def register_patron(
    payload: PatronRegister, db: DbSession, member: Annotated[User, Depends(get_current_user)]
) -> PatronRegisteredOut:
    """A member registers a patron at the desk, in library mode (Q231).

    The admin's registration without the fee terms (`PatronRegister`), refused
    as `_register` says. **The answer is the name, the whole card number and
    the expiry**: the member hands the card over, and reads back none of the
    contact details typed. Never at a station: no `station_route` mark, so a
    shared device enters no patron's personal data.
    """
    patron = _register(db, payload.model_dump(), member.id, by_email=False)
    return PatronRegisteredOut.model_validate(patron)


#: The mapping an import request sends: each category code to a category id,
#: bounded as a row id, since an id past the integer column reaches the driver
#: as an `OverflowError` and a 500 rather than the 400 this answers.
_CATEGORY_MAPPING: Final = TypeAdapter(dict[str, RowIdField])


def _patron_file(file: UploadFile) -> bytes:
    """The uploaded patron file's bytes: a 413 past `MAX_UPLOAD_BYTES`, and a
    400 coded `empty` for none, so the dialog words it in the reader's language."""
    content = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="That file is too large to import.")
    if not content:
        raise HTTPException(status_code=400, detail={"message": "That file is empty.", "code": "empty"})
    return content


def _unreadable(error: patron_import.UnreadableFile) -> HTTPException:
    """A file that cannot be imported at all: a 400 coded by `patron_import.Unreadable`."""
    detail: dict[str, object] = {"message": str(error), "code": error.code}
    if error.count is not None:
        detail["count"] = error.count
    return HTTPException(status_code=400, detail=detail)


@router.post("/import/preview", response_model=PatronImportPreviewOut)
def preview_patron_import(file: Annotated[UploadFile, File()], db: DbSession) -> PatronImportPreviewOut:
    """Read a CSV of patrons and store nothing: its rows, and each distinct
    category code in it with its row count and the category whose name it is,
    for the librarian to map before importing (Q417). A file the import would
    refuse whole is refused here the same way, so the dialog says so before
    anything is stored. Synchronous, as the import is."""
    try:
        found = patron_import.preview(db, _patron_file(file))
    except patron_import.UnreadableFile as error:
        raise _unreadable(error) from None
    return PatronImportPreviewOut.model_validate(found)


@router.post("/import", response_model=PatronImportOut)
def import_patrons(
    file: Annotated[UploadFile, File()],
    db: DbSession,
    admin: Admin,
    categories: Annotated[
        str,
        Form(
            description=(
                "Each category code in the file to the id of the category its rows are given, "
                'as a JSON object such as {"PT": 1, "J": 2}. A row whose code it leaves out is refused.'
            )
        ),
    ] = "{}",
) -> PatronImportOut:
    """Register the patrons of a CSV exported from another library system
    (ticket 862), as `patron_import` says: a row the registration form would
    refuse, whose card number it would, or whose category code `categories`
    does not map, is refused and reported by its row while the rest imports.
    The import sends no mail and opens no account.

    A file that cannot be imported at all is a 400 whose `detail.code` is
    `empty` or one of `patron_import.Unreadable`, so the dialog words it in
    the reader's language. A `categories` that is no such object, or names a
    category that does not exist or is retired, is a 400 with a string
    detail, and nothing is stored. Neither is declared, since the document
    declares no refusal but a 401, a 403 and a 404.

    `def` and read synchronously, as `routers/imports.py` reads a CSV, so a
    large file holds a worker thread rather than the event loop.
    """
    try:
        mapping = _CATEGORY_MAPPING.validate_json(categories)
    except ValidationError:
        raise HTTPException(
            status_code=400, detail="categories must be a JSON object of category codes to category ids."
        ) from None
    content = _patron_file(file)
    try:
        report = patron_import.import_patrons(db, content, admin.id, now(), mapping)
    except patron_import.CategoryRefused as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    except patron_import.UnreadableFile as error:
        raise _unreadable(error) from None
    return PatronImportOut.model_validate(report)


# The field routes come before `/{patron_id}`, which would otherwise take
# `fields` as an id and answer 422.
@router.get("/fields", response_model=list[PatronFieldOut])
def list_patron_fields(db: DbSession) -> list[PatronFieldOut]:
    """The fields an admin defined for every patron (ticket 880), by name."""
    rows = db.scalars(select(PatronField).order_by(PatronField.name_folded, PatronField.id))
    return [PatronFieldOut.model_validate(row) for row in rows]


def _refuse_a_field_name(db: Session, name: str, other_than: int | None = None) -> None:
    """A 409 `field_name_taken` for a name another field carries, case folded."""
    if patrons.field_name_taken(db, name, other_than=other_than):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "Another patron field already has this name.", "code": FIELD_NAME_TAKEN},
        )


@router.post("/fields", response_model=PatronFieldOut, status_code=status.HTTP_201_CREATED)
def create_patron_field(payload: PatronFieldIn, db: DbSession) -> PatronFieldOut:
    """Define a field for every patron. 409 `field_name_taken` for a name in
    use, and `fields_full` past `PATRON_FIELDS_MAX`."""
    _refuse_a_field_name(db, payload.name)
    if (db.scalar(select(func.count()).select_from(PatronField)) or 0) >= PATRON_FIELDS_MAX:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": "No more patron fields can be defined.", "code": FIELDS_FULL},
        )
    field = PatronField(name=payload.name, created_at=now())
    db.add(field)
    db.commit()
    return PatronFieldOut.model_validate(field)


@refuses(status.HTTP_404_NOT_FOUND)
def _field(field_id: RowId, db: DbSession) -> PatronField:
    """The patron field with this id, or a 404."""
    field = db.get(PatronField, field_id)
    if field is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patron field not found.")
    return field


FieldById = Annotated[PatronField, Depends(_field)]


@router.patch("/fields/{field_id}", response_model=PatronFieldOut)
def rename_patron_field(field: FieldById, payload: PatronFieldIn, db: DbSession) -> PatronFieldOut:
    """Rename a field; every patron's value keeps it. 409 `field_name_taken` as on defining one."""
    _refuse_a_field_name(db, payload.name, other_than=field.id)
    field.name = payload.name
    db.commit()
    return PatronFieldOut.model_validate(field)


@router.delete("/fields/{field_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_patron_field(field: FieldById, db: DbSession) -> Response:
    """Delete a field and every patron's value of it (`patrons.delete_field`)."""
    patrons.delete_field(db, field)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/actions", response_model=Page[StaffActionOut])
def staff_actions(db: DbSession, paging: Paging) -> Page[StaffActionOut]:
    """The staff action log, newest first (ticket 890, Q404, Q406): due date
    edits, returns and renewals by staff, patrons registered and edited,
    replaced cards, guarantors named or taken away, accounts closed,
    erasures and settings changed, each with who and when, kept twelve
    months. Fees are in the fee log. A patron and a loan are named by id
    alone, and no book at all."""
    rows, total = staff_log.page(db, paging.offset, paging.limit)
    names = _usernames(db, [row.by_user_id for row in rows])
    return Page[StaffActionOut](
        items=[
            StaffActionOut(
                id=row.id,
                at=row.at,
                by=names.get(row.by_user_id),
                action=row.action,
                patron_id=row.patron_id,
                loan_id=row.loan_id,
                field=row.field,
                before=row.before,
                after=row.after,
                withheld=staff_log.withheld(row),
            )
            for row in rows
        ],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.post("/batch", response_model=PatronBatchOut)
def batch_edit_patrons(payload: PatronBatchEdit, db: DbSession, admin: Admin) -> PatronBatchOut:
    """Set one category, one expiry or both on every patron selected (ticket 882).

    Refused whole, with the 409 `category_unavailable` of a single edit, for a
    category no patron may be given, so a batch never lands half. An expiry
    moved later counts a renewal per patron, as a single edit does; a
    household drops the category as it does there. Each field moved is
    logged per patron (`staff_log`), as a single edit is.
    """
    changes = payload.model_dump(exclude_unset=True, exclude={"patron_ids"})
    _fee_terms(db, changes)
    requested = set(payload.patron_ids)
    rows = list(db.scalars(select(Patron).where(Patron.id.in_(requested))))
    # Each old expiry read before any edit: the renewal counts compare against it.
    renewals = [(patron, patron.expires_on) for patron in rows]
    at = datetime.now(UTC).replace(tzinfo=None)
    updated = sum(_batch_one(db, patron, changes, admin.id, at) for patron in rows)
    patrons.count_renewals(db, renewals, at)
    db.commit()
    return PatronBatchOut(updated=updated, unchanged=len(rows) - updated, skipped=len(requested) - len(rows))


def _batch_one(db: Session, patron: Patron, changes: dict[str, Any], by_user_id: int, at: datetime) -> bool:
    """Apply a batch's changes to one patron, logging each field moved; whether any did."""
    moved = {field: value for field, value in changes.items() if getattr(patron, field) != value}
    before = {field: getattr(patron, field) for field in moved}
    staff_log.patron_edited(db, patron.id, before, moved, by_user_id, at)
    for field, value in moved.items():
        setattr(patron, field, value)
    return bool(moved)


@router.get("/{patron_id}", response_model=PatronOut)
def get_patron(patron: PatronById, db: DbSession, admin: Admin) -> PatronOut:
    """One patron's whole record, with the books they have out."""
    return _records(db, admin, [patron])[0]


@router.patch("/{patron_id}", response_model=PatronUpdatedOut)
def update_patron(
    patron: PatronById, payload: PatronUpdate, db: DbSession, admin: Admin, background: BackgroundTasks
) -> PatronUpdatedOut:
    """Change the fields sent; null clears an optional one.

    A new card number is refused as at registration, and **withdraws the old
    one for good**, as a replacement does. The patron's own number sent back
    unchanged is asked nothing, so a form that sends every field edits a name.
    A value sent for a field an admin defined is set, or cleared by null;
    one for a field that does not exist is a 409 `field_unavailable`.
    Turning on "forgets returned loans" takes the patron off every loan already
    back, at once, as it does from the patron's own card.

    A change to a contact detail mails the patron the names of those changed,
    never the values (Q134); `contact_notice` in the answer says whether it
    went. The edit saves either way. A new email ends any change of address
    the patron has waiting for its code, so a later confirm cannot undo the
    desk's.

    Each field changed is logged (`staff_log`); a name, a contact detail,
    the card number and a field an admin defined with no value (Q404).
    """
    changes = payload.model_dump(exclude_unset=True)
    _fee_terms(db, changes)
    at = datetime.now(UTC).replace(tzinfo=None)
    logged = staff_log.patron_snapshot(db, patron)
    if "forgets_returned_loans" in changes:
        forgets = changes.pop("forgets_returned_loans")
        set_forgetting(db, patron, forgets, at)
    number = changes.pop("card_number", patron.card_number)
    if number != patron.card_number:
        _refuse_a_card_number(db, number, other_than=patron.id)
        patrons.change_card(db, patron, number, at)
    _set_extra_fields(db, patron.id, changes.pop("extra_fields", []))
    expired_on = patron.expires_on
    before = patron_access.contact_of(patron)
    for field, value in changes.items():
        setattr(patron, field, value)
    if patron.email != before["email"]:
        patron_access.end_waiting_email(db, patron.id, at)
    patrons.count_renewal(db, patron, expired_on, at)
    staff_log.patron_edited(db, patron.id, logged, staff_log.patron_snapshot(db, patron), admin.id, at)
    notice = _tell_of_contact(db, patron, before, at, background)
    db.commit()
    db.refresh(patron)
    record = _records(db, admin, [patron])[0]
    return PatronUpdatedOut(**record.model_dump(), contact_notice=notice)


def _tell_of_contact(
    db: Session, patron: Patron, before: dict[str, str | None], at: datetime, background: BackgroundTasks
) -> ContactNotice | None:
    """Queue the contact notice for after the response; `contact_notice` logs it on the commit."""
    notice, mails = patron_access.contact_notice(db, patron, before, at)
    for parts in mails:
        post_mail(background, parts, partial(patrons.log_sent, patron.id, PatronMessageKind.CONTACT_CHANGED))
    return notice


@router.post("/{patron_id}/card", response_model=PatronOut)
def replace_card(patron: PatronById, db: DbSession, admin: Admin) -> PatronOut:
    """Replace a lost card: issue a new number and withdraw the old one for good.

    The desk then answers the old number `card_withdrawn`. The patron's loans
    stay with them, since a loan names the patron, never the number. The new
    card is queued to print while `print_card_at_issue` is on.
    """
    at = datetime.now(UTC).replace(tzinfo=None)
    replaced = {"card_number": patron.card_number}
    patrons.replace_card(db, patron, at)
    staff_log.patron_edited(db, patron.id, replaced, {"card_number": patron.card_number}, admin.id, at)
    printing.queue_card(db, [patron.id], at)
    db.commit()
    db.refresh(patron)
    return _records(db, admin, [patron])[0]


#: The `detail.code` on a guarantor's card that no patron carries.
GUARANTOR_UNKNOWN: Final = "guarantor_unknown"

#: The message on a card that names no guarantor, by whether it was replaced.
_CARD_UNREAD: Final = {
    False: "No patron carries this card number.",
    True: "This card was replaced: ask for the current one.",
}

#: The 409 for each pair `patrons.guarantor_refusal` refuses, its `code` the refusal.
_GUARANTOR_CONFLICTS: Final[dict[patrons.GuarantorRefusal, str]] = {
    "own_guarantor": "A patron cannot answer for themselves.",
    "guarantor_has_a_guarantor": "This patron has a guarantor of their own and cannot be one.",
    "child_guarantees_others": "This patron answers for others and cannot have a guarantor.",
}


@router.put("/{patron_id}/guarantor", response_model=PatronOut)
def set_guarantor(patron: PatronById, payload: DeskCardIn, db: DbSession, admin: Admin) -> PatronOut:
    """Name the patron carrying this card as the one who answers for this patron (ticket 885, Q403).

    The guarantor then reads this patron's open loans and fees in their own
    account and receives their notices; the loans and fees stay this
    patron's. The card is read as checkout reads it
    (`patrons.scanned_card_holder`): a card nobody carries is a 409
    `guarantor_unknown`, a replaced one a 409 `card_withdrawn`; a pair that
    would make a chain or a cycle is a 409 naming the refusal
    (`patrons.guarantor_refusal`). Replaces a guarantor already named.
    """
    guarantor_id = patrons.scanned_card_holder(db, payload.card_number)
    guarantor = None if isinstance(guarantor_id, str) else db.get(Patron, guarantor_id)
    if guarantor is None:
        withdrawn = guarantor_id == "withdrawn"
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": _CARD_UNREAD[withdrawn],
                "code": patrons.CARD_WITHDRAWN if withdrawn else GUARANTOR_UNKNOWN,
            },
        )
    refusal = patrons.guarantor_refusal(db, patron, guarantor)
    if refusal is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": _GUARANTOR_CONFLICTS[refusal], "code": refusal},
        )
    _move_guarantor(db, patron, guarantor.id, admin.id)
    db.commit()
    db.refresh(patron)
    return _records(db, admin, [patron])[0]


@router.delete("/{patron_id}/guarantor", response_model=PatronOut)
def clear_guarantor(patron: PatronById, db: DbSession, admin: Admin) -> PatronOut:
    """Take this patron's guarantor away: their notices come back to them, and
    the guarantor no longer reads their loans or fees. Answers the record."""
    _move_guarantor(db, patron, None, admin.id)
    db.commit()
    db.refresh(patron)
    return _records(db, admin, [patron])[0]


@router.delete("/{patron_id}/lock", response_model=PatronOut)
def unlock_patron(patron: PatronById, db: DbSession, admin: Admin) -> PatronOut:
    """Lift the lock the patron lifecycle set (ticket 875): the patron may sign
    in again, and their lapse counts afresh from now (`lifecycle.unlock`).
    Answers the record. On a patron not locked it only restarts the lapse.
    **409** on an anonymised patron: nobody is left to unlock, and the stamp
    would only put off the row's deletion."""
    if patron.anonymised_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="This patron was anonymised and cannot be unlocked."
        )
    lifecycle.unlock(db, patron, datetime.now(UTC).replace(tzinfo=None))
    db.commit()
    db.refresh(patron)
    return _records(db, admin, [patron])[0]


def _move_guarantor(db: Session, patron: Patron, guarantor_id: int | None, by_user_id: int) -> None:
    """Name `guarantor_id` as the patron's guarantor, or none, and log the move by id (`staff_log`)."""
    before = {"guarantor_id": patron.guarantor_id}
    at = datetime.now(UTC).replace(tzinfo=None)
    staff_log.patron_edited(db, patron.id, before, {"guarantor_id": guarantor_id}, by_user_id, at)
    patron.guarantor_id = guarantor_id


@router.delete("/{patron_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_patron(patron: PatronById, db: DbSession, admin: Admin) -> Response:
    """Erase a patron: their record goes, and every loan they had keeps its dates and loses their name.

    `patrons.erase`, the one erasure, so this and any bulk erasure cannot differ.
    The staff action log keeps the erasure under the patron's id alone (Q404).
    """
    at = datetime.now(UTC).replace(tzinfo=None)
    staff_log.patron_erased(db, patron.id, admin.id, at)
    patrons.erase(db, [patron.id], at)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{patron_id}/invite",
    response_model=PatronCodeOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(patron_accounts_offered)],
)
def invite_patron(
    patron: PatronById, payload: PatronInvite, db: DbSession, admin: Admin, background: BackgroundTasks
) -> PatronCodeOut:
    """Invite a patron to an account of their own, by mail or on a printed slip (owner, Q28).

    **A response that carries the code**, with the desk's reset, and only for a
    slip: a mailed code goes to the patron's mailbox and the desk is not shown it. Ends the
    patron's previous invite. 409 when the patron already has an account, and
    for mail with no address on the record or no mail server configured.
    404 outside library mode, over plain HTTP and under proxy auth.
    """
    if patron_access.account_of(db, patron.id) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="This patron already has an account."
        )
    _refuse_mail_without_a_way(db, patron, payload.delivery)
    return _send_code(db, patron, PatronCodePurpose.INVITE, payload.delivery, admin, background, "")


@router.post(
    "/{patron_id}/reset",
    response_model=PatronCodeOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(patron_accounts_offered)],
)
def send_patron_reset(
    patron: PatronById, payload: PatronInvite, db: DbSession, admin: Admin, background: BackgroundTasks
) -> PatronCodeOut:
    """Send a patron a code that sets a new password, by mail or on a printed slip (owner, Q29).

    The desk's fallback for a patron without an address or without access to
    it, and the remedy for a held name. Lives seven days, as an invite. The
    slip's response alone carries the code. Ends the desk's previous code and
    leaves a reset the patron asked for live (`patron_access.issue_code`).
    409 when the patron has no account, and for mail as the invite refuses it.
    """
    account = patron_access.account_of(db, patron.id)
    if account is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This patron has no account.")
    _refuse_mail_without_a_way(db, patron, payload.delivery)
    return _send_code(
        db, patron, PatronCodePurpose.RESET, payload.delivery, admin, background, account.username
    )


def _refuse_mail_without_a_way(db: Session, patron: Patron, delivery: CodeDelivery) -> None:
    """409 for a code by mail to a patron with no address, or before mail is set up."""
    if delivery is CodeDelivery.MAIL and not (patron.email and patron_access.mail_ready(db)):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A code goes by mail only to a patron with an address, once mail is set up.",
        )


#: The message log's name for each code a mail carries (ticket 891).
_CODE_MAILS: Final = MappingProxyType(
    {
        PatronCodePurpose.INVITE: PatronMessageKind.INVITE_CODE,
        PatronCodePurpose.RESET: PatronMessageKind.RESET_CODE,
    }
)


def _send_code(
    db: Session,
    patron: Patron,
    purpose: PatronCodePurpose,
    delivery: CodeDelivery,
    admin: User,
    background: BackgroundTasks,
    username: str,
) -> PatronCodeOut:
    """Issue the code, commit, and mail it or hand it back for the slip. The mail goes after the response."""
    row, code = patron_access.issue_code(db, patron, purpose, delivery, admin, now())
    db.commit()
    if delivery is CodeDelivery.MAIL:
        told = partial(patrons.log_sent, patron.id, _CODE_MAILS[purpose])
        post_mail(background, patron_access.code_mail(db, patron, row, code, username), told)
        return PatronCodeOut(purpose=purpose, delivery=delivery, expires_at=row.expires_at)
    return PatronCodeOut(
        purpose=purpose,
        delivery=delivery,
        expires_at=row.expires_at,
        invite_code=code,
        join_link=patron_access.code_link(db, row, code),
    )


@router.delete(
    "/{patron_id}/account",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(patron_accounts_offered)],
)
@refuses(status.HTTP_404_NOT_FOUND)
def close_patron_account(patron: PatronById, db: DbSession, admin: Admin) -> Response:
    """Close a patron's account and withdraw any code still waiting. The patron and the loans stay.

    404 when there is neither an account nor a waiting code to close. Logged
    (`staff_log.account_closed`).
    """
    if not patrons.forget_accounts(db, [patron.id]):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This patron has no account.")
    staff_log.account_closed(db, patron.id, admin.id, datetime.now(UTC).replace(tzinfo=None))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── The staff record (Q132, Q133) ──────────────────────────────────────────────


def _staff(db: DbSession, viewer: Annotated[User, Depends(get_current_user)]) -> User:
    """An admin, or a member in library mode; a member in a household is 404,
    as at the desk search, so a household is not told the door exists."""
    if not viewer.is_admin:
        library_mode_only(db)
    return viewer


#: The staff record's doors: any member in library mode reads a record and adds
#: a note, an admin also edits and deletes notes and exports a patron. Gated on
#: the router for `router`'s reason; the admin doors add `require_admin`.
records = APIRouter(prefix="/api/patron-records", tags=["patrons"], dependencies=[Depends(_staff)])
Staff = Annotated[User, Depends(_staff)]


def _titles(db: Session, viewer: User, book_ids: set[int]) -> dict[int, str]:
    """The titles of these Books the viewer may see; a Book missing here is one they may not."""
    if not book_ids:
        return {}
    shelf = Shelf.seen_by(db, viewer.id).where(Book.id.in_(book_ids))
    return dict(shelf.select(Book.id, Book.title))


def _loan_rows(loans: list[Loan], titles: dict[int, str], at: datetime) -> list[RecordLoanOut]:
    return [serialisation.record_loan(loan, titles, at) for loan in loans]


def _fee_titles(loans: list[Loan], titles: dict[int, str]) -> dict[int, str]:
    """Each titled loan's title by loan id, for the fees charged on it."""
    return {loan.id: titles[loan.book_id] for loan in loans if loan.book_id in titles}


def _notes(db: Session, patron_id: int) -> list[PatronNoteOut]:
    """This patron's notes, newest first, with their writers' usernames, in one statement."""
    rows = db.execute(
        select(PatronNote, User.username)
        .join(User, User.id == PatronNote.written_by_user_id)
        .where(PatronNote.patron_id == patron_id)
        .order_by(PatronNote.written_at.desc(), PatronNote.id.desc())
    )
    return [_note_out(note, username) for note, username in rows]


def _messages(db: Session, patron_id: int, limit: int | None = None) -> list[PatronMessageOut]:
    """The mails sent to this patron, newest first, at most `limit` of them, in one statement.

    **Limited in SQL**: without a confirmed retention the log grows for years,
    and the record reads it on every open and every renewal.
    """
    rows = db.scalars(
        select(PatronMessage)
        .where(PatronMessage.patron_id == patron_id)
        .order_by(PatronMessage.sent_at.desc(), PatronMessage.id.desc())
        .limit(limit)
    )
    return [PatronMessageOut.model_validate(row, from_attributes=True) for row in rows]


def _record_reports(db: Session, patron_id: int) -> list[ExportRecordReportOut]:
    """The reports this patron sent that staff have not marked done, oldest first, in one statement."""
    rows = db.scalars(
        select(RecordReport)
        .where(RecordReport.patron_id == patron_id)
        .order_by(RecordReport.reported_at, RecordReport.id)
    )
    return [ExportRecordReportOut.model_validate(row, from_attributes=True) for row in rows]


def _note_out(note: PatronNote, username: str) -> PatronNoteOut:
    return PatronNoteOut(
        id=note.id,
        body=note.body,
        written_by=username,
        written_at=note.written_at,
        edited_at=note.edited_at,
    )


def _category_name(db: Session, patron: Patron) -> str | None:
    if patron.category_id is None:
        return None
    category = db.get(PatronCategory, patron.category_id)
    return None if category is None else category.name


def _fee_terms_of(db: Session, patron: Patron) -> tuple[str | None, bool | None]:
    """The category's name and the fee mark, both null in a household, where fees do not exist."""
    if not settings_store.library_mode(db):
        return None, None
    return _category_name(db, patron), patron.fee_exempt


def _currency(db: Session, owing: list[fees.Owing]) -> str | None:
    """The currency the balance is in: the fees' own, else the library's."""
    return owing[0].fee.currency if owing else fees.currency(db)


def _staff_record(db: Session, viewer: User, patron: Patron) -> PatronRecordOut:
    """The record as the desk reads it, every title through the viewer's Shelf."""
    at = now()
    loans = lending.patron_loan_history(db, patron.id)
    titles = _titles(db, viewer, {loan.book_id for loan in loans})
    returned = [loan for loan in loans if not lending.is_open(loan)]
    history = _loan_rows(returned[:HISTORY_SHOWN], titles, at)
    owing = fees.balance(db, patron.id)
    fee_titles = _fee_titles(loans, titles)
    category, fee_exempt = _fee_terms_of(db, patron)
    refused = circulation.refused_requests(db, patron.id)
    messages = _messages(db, patron.id, HISTORY_SHOWN + 1)
    return PatronRecordOut(
        id=patron.id,
        surname=patron.surname,
        given_names=patron.given_names,
        preferred_name=patron.preferred_name,
        card_last_four=patron.card_number[-patrons.CARD_TAIL :],
        expires_on=patron.expires_on,
        renews_free=fees.free_renewal_refused(db, patron, at) is None,
        category=category,
        fee_exempt=fee_exempt,
        has_account=patron_access.states(db, [patron.id], at)[patron.id].account is not None,
        open_loans=_loan_rows([loan for loan in reversed(loans) if lending.is_open(loan)], titles, at),
        history=history,
        history_more=len(returned) > HISTORY_SHOWN,
        currency=_currency(db, owing),
        owed_minor=fees.total_owed(owing),
        blocks_lending=fees.at_the_limit(db, patron.id),
        open_fees=[
            RecordFeeOut(
                id=row.fee.id,
                kind=row.fee.kind,
                owed_minor=row.owed_minor,
                charged_at=row.fee.charged_at,
                title=None if row.fee.loan_id is None else fee_titles.get(row.fee.loan_id),
            )
            for row in owing
            if row.owed_minor > 0
        ],
        restriction=restriction_out(circulation.restriction(db, patron.id, at)),
        blocks=_blocks(db, patron.id, at),
        notes=_notes(db, patron.id),
        refused_requests=serialisation.refused_requests_out(refused, _seen_titles(db, viewer, refused)),
        paid_by_others=_paid_by_others(db, viewer, patron.id),
        messages=messages[:HISTORY_SHOWN],
        messages_more=len(messages) > HISTORY_SHOWN,
    )


def _paid_by_others(db: Session, viewer: User, patron_id: int) -> list[PaidByAnotherOut]:
    """An admin's only: a receipt is the patron's history with the library,
    which Q132 keeps from a member, as `_as_read_by` in routers/fees.py does."""
    if not viewer.is_admin:
        return []
    return serialisation.paid_by_others_out(fees.paid_for_by_others(db, patron_id))


def _seen_titles(db: Session, viewer: User, refused: list[RefusedRequest]) -> set[str]:
    """The titles of these refusals the viewer's Shelf shows a Book under.

    **Matched by title**, since a refusal keeps the title as it read and no
    key to a Book. A title public when refused and private since is then
    shown only to a viewer who can read a Book of that name, so the record
    tells them no title they could not read already.
    """
    titles = {row.title for row in refused}
    if not titles:
        return set()
    shelf = Shelf.seen_by(db, viewer.id).where(Book.title.in_(titles))
    return {title for (title,) in shelf.select(Book.title)}


@records.get("/{patron_id}", response_model=PatronRecordOut)
def get_patron_record(patron: PatronById, db: DbSession, viewer: Staff) -> PatronRecordOut:
    """One patron's record for staff: the desk's fields, open loans, the loan
    history retention keeps, what is owed, and the staff notes.

    **No contact and the card's last four alone**, whoever asks (Q132): an
    admin reads those on `GET /api/patrons/{patron_id}`. A loan over a copy the
    viewer may not see is listed with no title and no Book id, and a refused
    typed card request under a title they may not see with no title.
    """
    return _staff_record(db, viewer, patron)


@records.post("/{patron_id}/renewal", response_model=PatronRecordOut)
def renew_patron(
    patron: PatronById, payload: PatronRenewalIn, db: DbSession, viewer: Staff
) -> PatronRecordOut:
    """Renew a free patron's registration for a year, from the later of its
    end and today, in one action (ticket 877); counted as an edit moving the
    end later is, and logged as one (`staff_log`). `expires_on` is the end the
    viewer saw.

    **A member in library mode may**, as they register a patron (Q231) and
    charge the yearly card fee (Q267): the year is the rule's, not a
    judgement. Never at a station: no `station_route` mark, as registration
    has none.

    **409** `registration_moved` where the end is no longer the one sent, so a
    second click renews nothing; `no_expiry` for a registration with no end;
    `card_fee_open` while a card fee is unsettled, whose payment moves the end;
    `card_fee_charges` where a yearly card fee is charged instead; `not_due`
    before `fees.CARD_FEE_DUE_DAYS` ahead of the end, when the record offers
    no Renew either.
    """
    at = datetime.now(UTC).replace(tzinfo=None)
    try:
        fees.renew_free(db, patron, payload.expires_on, at)
    except fees.Conflict as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail={"message": str(error), "code": error.code}
        ) from error
    patrons.count_renewal(db, patron, payload.expires_on, at)
    # The end the viewer saw is the one it had: `renew_free` refused any other.
    moved = {"expires_on": patron.expires_on}
    staff_log.patron_edited(db, patron.id, {"expires_on": payload.expires_on}, moved, viewer.id, at)
    db.commit()
    db.refresh(patron)
    return _staff_record(db, viewer, patron)


@refuses(status.HTTP_404_NOT_FOUND)
def _note(note_id: RowId, patron: PatronById, db: DbSession) -> PatronNote:
    """This patron's note with this id, or a 404, also for a note about somebody else."""
    note = db.get(PatronNote, note_id)
    if note is None or note.patron_id != patron.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Note not found.")
    return note


NoteById = Annotated[PatronNote, Depends(_note)]


@records.post("/{patron_id}/notes", response_model=PatronNoteOut, status_code=status.HTTP_201_CREATED)
def add_patron_note(patron: PatronById, payload: PatronNoteIn, db: DbSession, viewer: Staff) -> PatronNoteOut:
    """Add a note about a patron. **The patron may ask to read it** (Q133): it is
    never on their screen, and the admin's export carries it."""
    note = PatronNote(patron_id=patron.id, body=payload.body, written_by_user_id=viewer.id, written_at=now())
    db.add(note)
    db.commit()
    return _note_out(note, viewer.username)


@records.patch(
    "/{patron_id}/notes/{note_id}", response_model=PatronNoteOut, dependencies=[Depends(require_admin)]
)
def edit_patron_note(note: NoteById, payload: PatronNoteIn, db: DbSession) -> PatronNoteOut:
    """Correct a note's text. Admin only (Q133); the writer and the date stay, `edited_at` is stamped."""
    note.body = payload.body
    note.edited_at = now()
    db.commit()
    writer = db.get(User, note.written_by_user_id)
    return _note_out(note, "" if writer is None else writer.username)


@records.delete(
    "/{patron_id}/notes/{note_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_admin)],
)
def delete_patron_note(note: NoteById, db: DbSession) -> Response:
    """Delete a note. Admin only (Q133)."""
    db.delete(note)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── Blocks (ticket 851, Q390) ──────────────────────────────────────────────────


def _blocks(db: Session, patron_id: int, at: datetime) -> list[PatronBlockOut]:
    """This patron's stored blocks, newest first, each with whether it holds at `at`."""
    rows = circulation.blocks_of(db, patron_id)
    names = _usernames(db, [user for row in rows for user in (row.placed_by_user_id, row.lifted_by_user_id)])
    today = circulation.library_today(db, at)
    return [_block_out(row, today, names) for row in rows]


def _block_out(block: PatronBlock, today: date, names: dict[int, str]) -> PatronBlockOut:
    return PatronBlockOut(
        id=block.id,
        kind=block.kind,
        reason=block.reason,
        message=block.message,
        ends_on=block.ends_on,
        holds=circulation.block_holds(block, today),
        placed_by=_named(names, block.placed_by_user_id),
        placed_at=block.placed_at,
        lifted_at=block.lifted_at,
        lifted_by=_named(names, block.lifted_by_user_id),
    )


#: The `type` of the 422 for a block whose last day is before the library's today.
BLOCK_ENDED: Final = "block_ended"


@records.post("/{patron_id}/blocks", response_model=PatronBlockOut, status_code=status.HTTP_201_CREATED)
def place_patron_block(
    patron: PatronById, payload: PatronBlockIn, db: DbSession, viewer: Staff
) -> PatronBlockOut:
    """Block a patron from borrowing, with a reason and a last day, null until lifted (ticket 851).

    **Any member in library mode may**, as they add a note: the desk is where
    the trouble is met, and `lift_patron_block` lifts it as easily. Never at
    a station: no `station_route` mark. The reason is staff's and never on the
    patron's screen; the message is what the patron reads at sign in. Every
    lend, hold and request for the patron is then a 409 `patron_blocked`
    (`routers/loans.py::_refuse_a_blocked_patron`, Q408). **422** for a last day
    before the library's today, a block that would never hold.
    """
    at = now()
    today = circulation.library_today(db, at)
    if payload.ends_on is not None and payload.ends_on < today:
        raise RequestValidationError(
            [{"type": BLOCK_ENDED, "loc": ("body", "ends_on"), "msg": "A block cannot end before today."}]
        )
    block = PatronBlock(
        patron_id=patron.id,
        kind=PatronBlockKind.MANUAL,
        reason=payload.reason,
        message=payload.message,
        ends_on=payload.ends_on,
        placed_by_user_id=viewer.id,
        placed_at=at,
    )
    db.add(block)
    db.commit()
    return _block_out(block, today, {viewer.id: viewer.username})


@refuses(status.HTTP_404_NOT_FOUND)
def _block(block_id: RowId, patron: PatronById, db: DbSession) -> PatronBlock:
    """This patron's block with this id, or a 404, also for a block on somebody else."""
    block = db.get(PatronBlock, block_id)
    if block is None or block.patron_id != patron.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Block not found.")
    return block


@records.post("/{patron_id}/blocks/{block_id}/lift", response_model=PatronBlockOut)
def lift_patron_block(
    block: Annotated[PatronBlock, Depends(_block)], db: DbSession, viewer: Staff
) -> PatronBlockOut:
    """Lift a block: it ends now and stays on the record, saying when and by whom (ticket 851, Q407).

    **Any member in library mode**, as places one: the desk is where it is
    settled. **Stamped, never deleted**, so the record keeps who ended a
    block an admin placed. A block lifted already keeps its first stamp and
    is answered as it stands, so a second press changes nothing.
    """
    at = now()
    if block.lifted_at is None:
        block.lifted_at = at
        block.lifted_by_user_id = viewer.id
        db.commit()
    names = _usernames(db, [block.placed_by_user_id, block.lifted_by_user_id])
    return _block_out(block, circulation.library_today(db, at), names)


@records.delete(
    "/{patron_id}/blocks/{block_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_admin)],
)
def remove_patron_block(block: Annotated[PatronBlock, Depends(_block)], db: DbSession) -> Response:
    """Delete a block off the record. Admin only, as a note (Q133, Q407).

    A member lifts one instead (`lift_patron_block`), which keeps the row.
    """
    db.delete(block)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _usernames(db: Session, user_ids: Iterable[int | None]) -> dict[int, str]:
    """These members' usernames by id, in one statement."""
    ids = {user_id for user_id in user_ids if user_id is not None}
    if not ids:
        return {}
    return dict(db.execute(select(User.id, User.username).where(User.id.in_(ids))).tuples().all())


def _named(names: dict[int, str], user_id: int | None) -> str | None:
    return None if user_id is None else names.get(user_id, "")


def _settlements(db: Session, fee_ids: list[int]) -> dict[int, list[ExportSettlementOut]]:
    """Every settlement on these fees by fee, oldest first, a voided receipt's included."""
    rows = list(
        db.scalars(
            select(FeeSettlement)
            .where(FeeSettlement.fee_id.in_(fee_ids))
            .order_by(FeeSettlement.at, FeeSettlement.id)
        )
    )
    names = _usernames(db, [row.by_user_id for row in rows])
    settled: dict[int, list[ExportSettlementOut]] = {fee_id: [] for fee_id in fee_ids}
    for row in rows:
        settled[row.fee_id].append(
            ExportSettlementOut(
                kind=row.kind,
                amount_minor=row.amount_minor,
                at=row.at,
                by=_named(names, row.by_user_id),
                reason=row.reason,
                receipt_id=row.receipt_id,
            )
        )
    return settled


def _export_fees(db: Session, patron_id: int, fee_titles: dict[int, str]) -> list[ExportFeeOut]:
    owing = fees.balance(db, patron_id)
    settled = _settlements(db, [row.fee.id for row in owing])
    return [
        ExportFeeOut(
            id=row.fee.id,
            kind=row.fee.kind,
            currency=row.fee.currency,
            amount_minor=row.fee.amount_minor,
            owed_minor=row.owed_minor,
            late_days=row.fee.late_days,
            charged_days=row.fee.charged_days,
            charged_at=row.fee.charged_at,
            reason=row.fee.reason,
            title=None if row.fee.loan_id is None else fee_titles.get(row.fee.loan_id),
            settlements=settled[row.fee.id],
        )
        for row in owing
    ]


def _export_receipts(db: Session, patron_id: int) -> list[ExportReceiptOut]:
    """Every receipt the patron was given, newest first, a void with who, when and why."""
    rows = fees.receipts_of(db, patron_id)
    names = _usernames(db, [row.taken_by_user_id for row in rows] + [row.voided_by_user_id for row in rows])
    return [
        ExportReceiptOut(
            id=row.id,
            currency=row.currency,
            total_minor=row.total_minor,
            method=row.method,
            taken_at=row.taken_at,
            taken_by=names.get(row.taken_by_user_id, ""),
            at_station=row.at_station,
            voided_at=row.voided_at,
            voided_by=_named(names, row.voided_by_user_id),
            void_reason=row.void_reason,
            for_another=row.for_another,
            payer_name=row.payer_name,
        )
        for row in rows
    ]


def _export_refunds(db: Session, patron_id: int) -> list[ExportRefundOut]:
    """Every refund the patron was given, newest first, a void with who, when and why."""
    rows = fees.refunds_of(db, patron_id)
    names = _usernames(db, [row.given_by_user_id for row in rows] + [row.voided_by_user_id for row in rows])
    return [
        ExportRefundOut(
            id=row.id,
            fee_id=row.fee_id,
            currency=row.currency,
            amount_minor=row.amount_minor,
            method=row.method,
            given_at=row.given_at,
            given_by=names.get(row.given_by_user_id, ""),
            at_station=row.at_station,
            voided_at=row.voided_at,
            voided_by=_named(names, row.voided_by_user_id),
            void_reason=row.void_reason,
        )
        for row in rows
    ]


def _export_sessions(db: Session, patron_id: int) -> list[ExportSessionOut]:
    """The account's sessions, newest first. No token is stored, so none is exported."""
    rows = db.execute(
        select(
            PatronSession.started_at,
            PatronSession.last_seen_at,
            PatronSession.ended_at,
            PatronSession.device_id,
        )
        .join(PatronAccount, PatronAccount.id == PatronSession.account_id)
        .where(PatronAccount.patron_id == patron_id)
        .order_by(PatronSession.started_at.desc(), PatronSession.id.desc())
    )
    return [
        ExportSessionOut(started_at=started, last_seen_at=seen, ended_at=ended, device_id=device)
        for started, seen, ended, device in rows
    ]


def _export_borrower_years(db: Session, patron_id: int) -> list[int]:
    """The calendar years the patron borrowed in, oldest first: the active borrowers' rows (Q215 B)."""
    years = select(BorrowerYear.year).where(BorrowerYear.patron_id == patron_id).order_by(BorrowerYear.year)
    return list(db.scalars(years))


def _export_codes(db: Session, patron_id: int) -> list[ExportCodeOut]:
    """The codes issued to the patron, newest first. **Columns, never the
    row**, so the digest is never read into this module."""
    rows = db.execute(
        select(
            PatronCode.purpose,
            PatronCode.delivery,
            PatronCode.created_at,
            PatronCode.expires_at,
            PatronCode.used_at,
            PatronCode.issued_by_user_id,
        )
        .where(PatronCode.patron_id == patron_id)
        .order_by(PatronCode.created_at.desc(), PatronCode.id.desc())
    ).all()
    names = _usernames(db, [row.issued_by_user_id for row in rows])
    return [
        ExportCodeOut(
            purpose=PatronCodePurpose(row.purpose),
            delivery=CodeDelivery(row.delivery),
            created_at=row.created_at,
            expires_at=row.expires_at,
            used_at=row.used_at,
            issued_by=_named(names, row.issued_by_user_id),
        )
        for row in rows
    ]


def _export_requests(db: Session, patron_id: int, titles: dict[int, str]) -> list[ExportRequestOut]:
    """Every loan request filed for this patron, oldest first, titled as their own loans are (Q238).

    `titles` comes from `shelf.titles_lent_or_held_for`, as `_export_pickups` says.
    """
    rows = list(
        db.scalars(
            select(LoanRequest)
            .where(LoanRequest.loaned_to_patron_id == patron_id)
            .order_by(LoanRequest.requested_at, LoanRequest.id)
        )
    )
    return [
        ExportRequestOut(
            id=row.id,
            title=titles.get(row.book_id),
            requested_at=row.requested_at,
            status=row.status,
            due_at=row.due_at,
            decided_at=row.decided_at,
        )
        for row in rows
    ]


def _export_pickups(db: Session, patron_id: int, titles: dict[int, str]) -> list[ExportPickupOut]:
    """Every copy put aside for this patron, oldest first, titled as their own loans are (Q234).

    `titles` comes from `shelf.titles_lent_or_held_for`, which reads only this
    patron's own Books; the rows are filtered on the patron here, so a title
    can reach no other patron's pickup.
    """
    mine = select(Pickup).where(Pickup.loaned_to_patron_id == patron_id)
    rows = list(db.scalars(mine.order_by(Pickup.requested_at, Pickup.id)))
    staff = [user for row in rows for user in (row.closed_by_user_id, row.over_limit_by_user_id)]
    names = _usernames(db, staff)
    return [
        ExportPickupOut(
            id=row.id,
            title=titles.get(row.book_id),
            source=row.source,
            state=row.state,
            requested_at=row.requested_at,
            ready_at=row.ready_at,
            expires_at=row.expires_at,
            closed_at=row.closed_at,
            closed_by=_named(names, row.closed_by_user_id),
            put_back_at=row.put_back_at,
            over_limit_by=_named(names, row.over_limit_by_user_id),
            loan_id=row.loan_id,
        )
        for row in rows
    ]


def _export_holds(db: Session, patron_id: int) -> list[ExportHoldOut]:
    """Every place this patron held in a queue, oldest first, titled as their own loans are (Q234).

    `shelf.titles_awaited_by` reads only this patron's own holds; the rows
    are filtered on the patron here, so a title can reach no other patron's.
    """
    titles = titles_awaited_by(db, patron_id)
    rows = list(db.scalars(select(Hold).where(Hold.patron_id == patron_id).order_by(Hold.placed_at, Hold.id)))
    names = _usernames(
        db,
        [
            user_id
            for row in rows
            for user_id in (row.placed_by_user_id, row.closed_by_user_id, row.over_limit_by_user_id)
        ],
    )
    return [
        ExportHoldOut(
            id=row.id,
            title=titles.get(row.instance_id),
            source=row.source,
            state=row.state,
            placed_at=row.placed_at,
            placed_by=_named(names, row.placed_by_user_id),
            over_limit_by=_named(names, row.over_limit_by_user_id),
            not_wanted_after=row.not_wanted_after,
            suspended_until=row.suspended_until,
            closed_at=row.closed_at,
            closed_by=_named(names, row.closed_by_user_id),
            pickup_id=row.pickup_id,
        )
        for row in rows
    ]


def _export_listed(db: Session, patron_id: int) -> list[ExportListedOut]:
    """Every title on this patron's private list the public catalogue shows, the latest kept first.

    **What the patron's own list shows, and no more** (CLAUDE.md rule 2):
    `shelf.titles_listed_by` titles through the public shelf, behind the
    publish switch, so an entry whose title the catalogue no longer shows is
    left out, which `LEFT_OUT` tells the admin. The rows are filtered on the
    patron here, so a title can reach no other patron's.
    """
    published = settings_store.public_catalogue_is_published(db)
    titles = titles_listed_by(db, patron_id) if published else {}
    rows = db.scalars(
        select(PatronListEntry)
        .where(PatronListEntry.patron_id == patron_id)
        .order_by(PatronListEntry.added_at.desc(), PatronListEntry.id.desc())
    )
    return [
        ExportListedOut(
            id=row.id,
            title=titles[row.instance_id][0],
            author=titles[row.instance_id][1],
            added_at=row.added_at,
        )
        for row in rows
        if row.instance_id in titles
    ]


def _without_their_cards(record: PatronOut) -> PatronOut:
    """`record` with its guarantor and children named and never carded (ticket 885).

    **The file goes to the data subject, not the admin**, and a whole card
    number lends at a self service station, so one party's file must not hand
    them the other's card. The admin's own screen keeps it.
    """
    cardless = {"card_number": None}
    guarantor = record.guaranteed_by
    return record.model_copy(
        update={
            "guaranteed_by": None if guarantor is None else guarantor.model_copy(update=cardless),
            "guarantees": [kin.model_copy(update=cardless) for kin in record.guarantees],
        }
    )


@records.get("/{patron_id}/export", response_model=PatronExportOut)
def export_patron(patron: PatronById, db: DbSession, admin: Admin, response: Response) -> PatronExportOut:
    """What this application holds about one patron, as a JSON file, for a right of access request (Q133).

    Admin only. The register's record with contact and account, every loan
    retention keeps, every fee with its settlements, every receipt, refund and
    loan request, every pickup and hold, every title on their private list,
    every typed card request refused, the
    account's sessions and codes, the years
    the patron borrowed in, every notice mailed to them, every report of a
    problem with a record not yet done, every title they suggested the library
    buy, every block with its reason, and every staff note; the file's `left_out` says
    what it does not carry and why. Each loan, each fee on one, each loan
    request, each pickup and each hold is titled even where the copy is
    another member's private book (Q234, Q238).
    Named by id and date, never by the patron, and never cached.
    """
    at = now()
    loans = lending.patron_loan_history(db, patron.id)
    # The patron's own loans, pickups and loan requests are titled whoever
    # owns the copy (owner, Q234, Q238): `shelf.titles_lent_or_held_for` says
    # why, and reads nothing but the Books on these rows.
    titles = titles_lent_or_held_for(db, patron.id)
    response.headers.update(downloads.attachment(f"endpaper-patron-{patron.id}-{downloads.datestamp()}.json"))
    response.headers["Cache-Control"] = "no-store"
    return PatronExportOut(
        exported_at=at,
        record=_without_their_cards(_records(db, admin, [patron])[0]),
        category=_category_name(db, patron),
        loans=_loan_rows(loans, titles, at),
        fees=_export_fees(db, patron.id, _fee_titles(loans, titles)),
        receipts=_export_receipts(db, patron.id),
        refunds=_export_refunds(db, patron.id),
        requests=_export_requests(db, patron.id, titles),
        pickups=_export_pickups(db, patron.id, titles),
        holds=_export_holds(db, patron.id),
        listed=_export_listed(db, patron.id),
        refused_requests=serialisation.refused_requests_out(circulation.refused_requests(db, patron.id)),
        sessions=_export_sessions(db, patron.id),
        codes=_export_codes(db, patron.id),
        borrower_years=_export_borrower_years(db, patron.id),
        notes=_notes(db, patron.id),
        blocks=_blocks(db, patron.id, at),
        messages=_messages(db, patron.id),
        record_reports=_record_reports(db, patron.id),
        purchase_suggestions=own_suggestions(db, patron.id),
        left_out=list(LEFT_OUT),
    )
