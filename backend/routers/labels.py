"""Spine and item labels for the copies a member selected: the plan and the PDF,
and the sheets and printers a library keeps for them.

Two doors over one function, `_plan`, so the dialog's count and the sheet that
prints cannot disagree. Every copy is resolved through `Shelf.seen_by`: an id
naming another member's private copy or a copy in the trash is counted
`skipped`, the same bucket as an id naming nothing, as `bulk_action` counts
it. What each label carries and why a copy is refused is `labels.py`. A third
door, `confirm_labels_printed`, takes the member's word afterwards that a
sheet came out, which neither of the two can know.

**A library's own stocks and its printer profiles are library wide**: an admin
replaces each list whole, any member who prints reads both. They are stored as
the millimetres the admin typed, rounded to the hundredth the answers give
(`SettingKey.LABEL_STOCKS`, `SettingKey.PRINTER_PROFILES`), and judged on the
way in by the checks the built in stocks pass at import, `labels.stock_refusals` and `labels.PrinterProfile`,
so a stock shipped and one typed in cannot be held to two rules. An entry
stored before a check tightened is left out on read rather than raising, the
degrade rule `settings_store.get_json` gives.
"""

from datetime import UTC, datetime
from typing import Annotated, Any, Final

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

import downloads
import labels
import settings_store
from auth import SettingsAdmin, require_admin
from dependencies import CurrentUser, DbSession
from enums import LabelKind, OwnershipStatus, SettingKey
from models import LABEL_PRINTED_AT, Book, ClassificationSchemeRow, User
from ratelimit import label_limiter, label_plan_limiter
from schemas.labels import (
    CalibrationRequest,
    LabelPlanOut,
    LabelRefused,
    LabelRequest,
    LabelsPrinted,
    LabelsPrintedOut,
    LabelStockIn,
    LabelStockOut,
    LabelStocksIn,
    PlannedLabel,
    PrinterProfileIn,
    PrinterProfileOut,
    PrinterProfilesIn,
)
from shelf import Loading, Shelf

router = APIRouter(prefix="/api/labels", tags=["labels"])

#: `labels.Stock.source` for a stock of the library's own.
_OWN_SOURCE: Final = "entered by an admin in settings"

AdminUser = Annotated[User, Depends(require_admin)]


# ── The library's own stocks and its printer profiles ───────────────────────


def _points(millimetres: float) -> float:
    return millimetres * labels.POINTS_PER_MM


def _millimetres(points: float) -> float:
    return round(points / labels.POINTS_PER_MM, 2)


def _stock_of(wire: LabelStockIn) -> labels.Stock:
    return labels.Stock(
        name=wire.name,
        source=_OWN_SOURCE,
        page_width=_points(wire.page_width_mm),
        page_height=_points(wire.page_height_mm),
        columns=wire.columns,
        rows=wire.rows,
        label_width=_points(wire.label_width_mm),
        label_height=_points(wire.label_height_mm),
        left=_points(wire.left_mm),
        top=_points(wire.top_mm),
        pitch_across=_points(wire.pitch_across_mm),
        pitch_down=_points(wire.pitch_down_mm),
        corner_radius=_points(wire.corner_radius_mm),
        symbology=wire.symbology,
        cut_marks=wire.cut_marks,
    )


def _stock_out(stock: labels.Stock, *, built_in: bool) -> LabelStockOut:
    return LabelStockOut(
        name=stock.name,
        page_width_mm=_millimetres(stock.page_width),
        page_height_mm=_millimetres(stock.page_height),
        columns=stock.columns,
        rows=stock.rows,
        label_width_mm=_millimetres(stock.label_width),
        label_height_mm=_millimetres(stock.label_height),
        left_mm=_millimetres(stock.left),
        top_mm=_millimetres(stock.top),
        pitch_across_mm=_millimetres(stock.pitch_across),
        pitch_down_mm=_millimetres(stock.pitch_down),
        corner_radius_mm=_millimetres(stock.corner_radius),
        symbology=stock.symbology,
        cut_marks=stock.cut_marks,
        per_sheet=stock.per_sheet,
        built_in=built_in,
    )


def _profile_of(wire: PrinterProfileIn) -> labels.PrinterProfile:
    """Raises `ValueError` for an offset past `labels.MAX_OFFSET`."""
    return labels.PrinterProfile(wire.name, right=_points(wire.right_mm), down=_points(wire.down_mm))


def _stored[W: BaseModel](record: dict[str, Any], wire: type[W]) -> list[W]:
    """The entries of a stored `record` that still read as `wire`, the rest left out.

    Handed the record rather than its key, so each read names its key where
    `tests/test_settings_store.py` can see which key it is.
    """
    entries = record.get("entries")
    found: list[W] = []
    for entry in entries if isinstance(entries, list) else []:
        try:
            found.append(wire.model_validate(entry))
        except ValueError:
            continue
    return found


def _own_stocks(db: Session) -> dict[str, labels.Stock]:
    """The library's own stocks by name, each still passing `labels.stock_refusals`."""
    found: dict[str, labels.Stock] = {}
    for wire in _stored(settings_store.get_json(db, SettingKey.LABEL_STOCKS), LabelStockIn):
        stock = _stock_of(wire)
        if wire.name not in labels.STOCKS and not labels.stock_refusals(stock):
            found.setdefault(wire.name, stock)
    return found


def _profiles(db: Session) -> dict[str, labels.PrinterProfile]:
    """The library's printer profiles by name, each still within `labels.MAX_OFFSET`."""
    found: dict[str, labels.PrinterProfile] = {}
    for wire in _stored(settings_store.get_json(db, SettingKey.PRINTER_PROFILES), PrinterProfileIn):
        try:
            found.setdefault(wire.name, _profile_of(wire))
        except ValueError:
            continue
    return found


def _stocks_out(db: Session) -> list[LabelStockOut]:
    return [_stock_out(stock, built_in=True) for stock in labels.STOCKS.values()] + [
        _stock_out(stock, built_in=False) for stock in _own_stocks(db).values()
    ]


def _profiles_out(db: Session) -> list[PrinterProfileOut]:
    return [
        PrinterProfileOut(
            name=profile.name, right_mm=_millimetres(profile.right), down_mm=_millimetres(profile.down)
        )
        for profile in _profiles(db).values()
    ]


def _refuse_a_repeated_name(names: list[str], what: str) -> None:
    repeated = sorted({name for name in names if names.count(name) > 1})
    if repeated:
        raise HTTPException(status_code=400, detail=f"Two {what} are named {repeated[0]}")


@router.get("/stocks", response_model=list[LabelStockOut])
def list_label_stocks(db: DbSession, current_user: CurrentUser) -> list[LabelStockOut]:
    """The sheets a print job may name: the built in ones in `labels.STOCKS`
    order, then the library's own.

    Asked for rather than written into the dialog, so the sheets offered are
    the sheets the doors accept. Not rationed: one settings row and no query
    over books.
    """
    return _stocks_out(db)


@router.put("/stocks", response_model=list[LabelStockOut])
def set_label_stocks(
    payload: LabelStocksIn, db: DbSession, current_user: SettingsAdmin
) -> list[LabelStockOut]:
    """Replace the library's own stocks with these, and answer every stock.

    **400**, writing nothing, for a stock `labels.stock_refusals` refuses,
    naming it and each problem; for a name a built in stock has; and for a
    name given twice.
    """
    _refuse_a_repeated_name([wire.name for wire in payload], "stocks")
    for wire in payload:
        if wire.name in labels.STOCKS:
            raise HTTPException(status_code=400, detail=f"A built in stock is named {wire.name}")
        if problems := labels.stock_refusals(_stock_of(wire)):
            raise HTTPException(status_code=400, detail=f"{wire.name}: {'; '.join(problems)}")
    settings_store.set_json(db, SettingKey.LABEL_STOCKS, {"entries": [wire.model_dump() for wire in payload]})
    return _stocks_out(db)


@router.get("/profiles", response_model=list[PrinterProfileOut])
def list_printer_profiles(db: DbSession, current_user: CurrentUser) -> list[PrinterProfileOut]:
    """The printer profiles a print job may name. Not rationed: one settings row."""
    return _profiles_out(db)


@router.put("/profiles", response_model=list[PrinterProfileOut])
def set_printer_profiles(
    payload: PrinterProfilesIn, db: DbSession, current_user: SettingsAdmin
) -> list[PrinterProfileOut]:
    """Replace the library's printer profiles with these, and answer them.

    **422** for an offset past `labels.MAX_OFFSET_MM` either way on either
    axis, which the schema refuses. **400**, writing nothing, for a name given
    twice, and for a profile `labels.PrinterProfile` refuses all the same.
    """
    _refuse_a_repeated_name([wire.name for wire in payload], "printer profiles")
    for wire in payload:
        try:
            _profile_of(wire)
        except ValueError as refusal:
            raise HTTPException(status_code=400, detail=f"{wire.name}: {refusal}") from None
    settings_store.set_json(
        db, SettingKey.PRINTER_PROFILES, {"entries": [wire.model_dump() for wire in payload]}
    )
    return _profiles_out(db)


# ── Print jobs ──────────────────────────────────────────────────────────────


def stock_named(db: Session, name: str) -> labels.Stock:
    """The built in or library stock called `name`, or 400. Also what a declared printer is checked by."""
    stock = stock_called(db, name)
    if stock is None:
        raise HTTPException(status_code=400, detail="Unknown label stock")
    return stock


def stock_called(db: Session, name: str) -> labels.Stock | None:
    """The built in or library stock called `name`, or None where the library has none by that name."""
    return labels.STOCKS.get(name) or _own_stocks(db).get(name)


def _profile(db: Session, name: str | None) -> labels.PrinterProfile:
    if name is None:
        return labels.NO_PROFILE
    profile = _profiles(db).get(name)
    if profile is None:
        raise HTTPException(status_code=400, detail="Unknown printer profile")
    return profile


def _scheme(db: Session, code: str) -> labels.SheetScheme:
    """The sheet's scheme and the rule its numbers break under.

    A 400 rather than a 404 for a code no row has, the house status for a
    refused field of the body (`routers.books._require_tag`).
    """
    row = db.get(ClassificationSchemeRow, code)
    if row is None:
        raise HTTPException(status_code=400, detail="Unknown classification scheme")
    return labels.SheetScheme(code=row.code, filing=row.filing)


def _copy(book: Book) -> labels.Copy:
    return labels.Copy(
        book_id=book.id,
        title=book.title,
        author=book.author,
        accession=book.accession,
        ownership=book.ownership,
        location=book.location,
        classifications=tuple(
            labels.Notation(scheme=row.scheme, number=row.number, sort_key=row.sort_key)
            for row in book.classifications
        ),
        call_number=book.call_number,
        prefix=book.collection.call_number_prefix if book.collection is not None else None,
    )


def sheet(
    db: Session, stock_name: str, profile_name: str | None, start_at: int
) -> tuple[labels.Stock, labels.PrinterProfile]:
    """The stock and the printer profile a job names, its start slot judged against the stock.

    A 400 for a stock or a profile nobody set, and for a start past the sheet's
    last slot. The card doors in `routers.patrons` call it too, so a card and a
    label are held to one rule.
    """
    stock = stock_named(db, stock_name)
    profile = _profile(db, profile_name)
    if start_at >= stock.per_sheet:
        raise HTTPException(status_code=400, detail=f"This stock has {stock.per_sheet} labels a sheet")
    return stock, profile


def _plan(payload: LabelRequest, db: Session, viewer_id: int) -> tuple[labels.Plan, dict[int, str]]:
    """The job laid out, and the title of each requested copy this member sees."""
    stock, profile = sheet(db, payload.stock, payload.profile, payload.start_at)
    scheme = _scheme(db, payload.scheme)
    requested = set(payload.book_ids)
    books = Shelf.seen_by(db, viewer_id).where(Book.id.in_(requested)).all(load=Loading.LABELLED)
    plan = labels.layout(
        (_copy(book) for book in books),
        payload.kind,
        stock,
        scheme,
        profile=profile,
        start_at=payload.start_at,
        options=labels.Options(
            author_mark=payload.author_mark, call_number=payload.call_number, location=payload.location
        ),
    )
    return plan, {book.id: book.title for book in books}


@router.post("/plan", response_model=LabelPlanOut)
def plan_labels(payload: LabelRequest, db: DbSession, current_user: CurrentUser) -> LabelPlanOut:
    """What `POST /api/labels/pdf` prints for the same body, as data.

    Writes nothing. A POST so the id list travels in the body, which is
    bounded where a query string is not.

    **Rationed**, on a counter of its own, larger than the PDF door's
    (`ratelimit.LABEL_PLAN_LIMIT`), charged in the handler body after the
    session is checked, for the reason `routers.books.export_books`
    gives: a counter declared as a dependency answers 429 before a caller
    with no session is refused.
    """
    label_plan_limiter.check(current_user.username)
    plan, seen = _plan(payload, db, current_user.id)
    return LabelPlanOut(
        pages=plan.pages,
        printable=len(plan.placed),
        skipped=len(set(payload.book_ids)) - len(seen),
        labels=[
            PlannedLabel(
                book_id=label.subject_id,
                title=seen[label.subject_id],
                page=label.page,
                slot=label.slot,
                barcode=None if label.bars is None else label.bars.value,
            )
            for label in plan.placed
        ],
        refused=[
            LabelRefused(book_id=row.subject_id, title=row.title, reason=row.reason) for row in plan.refused
        ],
    )


class PdfResponse(Response):
    """A PDF body. A class of its own so the handler's annotation is a subclass
    of `Response`, which is what `tests/test_declared_media_types.py` selects a
    route that sends bytes by; exactly `Response` would mean no body at all."""

    media_type = "application/pdf"


#: The PDF door's 200: one media type and the header that saves it.
#: `response_class=Response` beside it for `routers.books.export_books`'s
#: reason: either alone leaves JSON declared or declares nothing.
PDF_RESPONSES: Final[dict[int | str, dict[str, Any]]] = {
    200: {"content": {PdfResponse.media_type: {}}, "headers": downloads.DOWNLOAD_DISPOSITION}
}


@router.post("/pdf", response_class=Response, responses=PDF_RESPONSES)
def label_pdf(payload: LabelRequest, db: DbSession, current_user: CurrentUser) -> PdfResponse:
    """The sheets for the same body `POST /api/labels/plan` describes, as a PDF.

    **409 when no label is placed**, every copy refused or skipped, rather
    than a PDF of no pages: a blank file in a print dialog reads as a fault in
    the printer. The plan door says why each copy was refused.

    Rationed on its own counter, smaller than the plan door's; see `plan_labels`.
    """
    label_limiter.check(current_user.username)
    plan, _ = _plan(payload, db, current_user.id)
    if not plan.placed:
        raise HTTPException(status_code=409, detail="No label in this selection can be printed")
    filename = f"endpaper-{payload.kind.value}-labels-{downloads.datestamp()}.pdf"
    return PdfResponse(content=labels.render_pdf(plan), headers=downloads.attachment(filename))


@router.post("/calibration", response_class=Response, responses=PDF_RESPONSES)
def calibration_pdf(payload: CalibrationRequest, db: DbSession, current_user: CurrentUser) -> PdfResponse:
    """One sheet of the stock with every label's outline and a crosshair on
    each corner, where the named printer profile places them.

    Printed on the stock itself, it shows how far a printer misses the die
    cut, which is what a profile's offsets correct. Names no copy, so any
    member may print one; rationed on the PDF door's counter, since it is the
    same kind of work.
    """
    label_limiter.check(current_user.username)
    stock = stock_named(db, payload.stock)
    plan = labels.calibration(stock, _profile(db, payload.profile))
    filename = f"endpaper-calibration-{downloads.datestamp()}.pdf"
    return PdfResponse(content=labels.render_calibration(plan), headers=downloads.attachment(filename))


@router.post("/printed", response_model=LabelsPrintedOut)
def confirm_labels_printed(
    payload: LabelsPrinted, db: DbSession, current_user: CurrentUser
) -> LabelsPrintedOut:
    """Remember that these copies' labels of `kind` came out of the printer.

    The member's word, sent after printing, is the one door that sets
    `Book.spine_label_printed_at` or `Book.item_label_printed_at`; a change of
    class number clears the first (`models._forget_the_spines`). A copy is
    stamped only where a label door would print one: a copy this member sees,
    owned, and numbered for an item label. Every other id is counted `skipped`,
    an id naming nothing and another member's private copy alike. A spine is
    stamped whatever scheme it was printed under, since a sheet names none here.

    Not a station route, so a station's token is refused: a station prints
    nothing. Not rationed: it draws nothing, and the 500 id bound holds the
    write to one statement's worth of rows.
    """
    requested = set(payload.book_ids)
    shelf = Shelf.seen_by(db, current_user.id).where(
        Book.id.in_(requested), Book.ownership == OwnershipStatus.OWNED
    )
    if payload.kind is LabelKind.ITEM:
        shelf = shelf.where(Book.accession.is_not(None))
    books = shelf.all()
    now = datetime.now(UTC).replace(tzinfo=None)
    for book in books:
        setattr(book, LABEL_PRINTED_AT[payload.kind], now)
    db.commit()
    return LabelsPrintedOut(stamped=len(books), skipped=len(requested) - len(books))
