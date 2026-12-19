"""The admin's routes over the texts the server sends (ticket 920).

Every route is admin only: the library's wording reaches every patron and every
member, a security mail's included. A text is saved per language and per card,
the card being a message of `mail_text.MESSAGES` or the shared words; a save
meets `mail_text.refusal` for every key and stores none when one is refused.

The preview writes a message with fixed sample values through the text function
its send calls, so what an admin sees is what goes out. It sends nothing and
names no real patron, book or card.
"""

import logging
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Final

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

import accounts
import analytics
import digital_loans
import mail_text
import notifications
import patron_access
import reports
import settings_store
import yearly_return
from auth import require_admin
from database import log_on_commit
from dependencies import DbSession
from enums import Locale, PatronCodePurpose, SettingKey
from models import MAIL_TEXT_KEY_MAX, MAIL_TEXT_LOCALE_MAX, MailTextOverride, User
from ratelimit import LECTERN_TYPED_FILING_LIMIT, LECTERN_UNKNOWN_CARD_LIMIT
from refusals import refuses
from schemas import (
    MailMessageOut,
    MailPreviewIn,
    MailPreviewOut,
    MailTextKeyOut,
    MailTextOrphanOut,
    MailTextOut,
    MailTextsIn,
    MailTextsOut,
)

router = APIRouter(prefix="/api/mail-texts", tags=["mail-texts"])
logger = logging.getLogger("endpaper.mail_texts")

#: The card holding the keys more than one message reads. No message bears the
#: name, which the import below refuses.
SHARED_CARD: Final = "shared"

if SHARED_CARD in mail_text.MESSAGES:
    raise RuntimeError(f"A message may not be called {SHARED_CARD!r}: that is the shared words' card")

#: The sample values a preview writes with. Fixed fakes: no real patron, book or
#: card ever reaches a preview, so a screenshot of one names nobody.
SAMPLE_NAME: Final = "Robin Example"
SAMPLE_USERNAME: Final = "robin.example"
SAMPLE_TITLES: Final = ("The Sample Book", "A Second Example")
SAMPLE_ADDRESS: Final = "https://library.example.org"
#: Drawn from outside `accounts.CODE_ALPHABET`, which holds no `1` and no `O`, so
#: no code ever minted or redeemed is this one.
SAMPLE_CODE: Final = "1O1O-1O1O-1O1O"
SAMPLE_DAY: Final = date(2026, 3, 14)
SAMPLE_HOUR: Final = datetime(2026, 3, 28, 14, 5, tzinfo=UTC)
SAMPLE_CURRENCY: Final = "EUR"
SAMPLE_FEE: Final = {"minor": 250, "currency": SAMPLE_CURRENCY}

Written = tuple[mail_text.Said, mail_text.Said]
#: A message written with the sample values in a voice; `linked` says the library
#: has a web address, which a code mail asks.
Preview = Callable[[mail_text.Voice, bool], Written]


def _code_preview(purpose: PatronCodePurpose, ends: date | None) -> Preview:
    def write(voice: mail_text.Voice, linked: bool) -> Written:
        page = patron_access.CODE_PATHS[purpose]
        link = mail_text.link(f"{SAMPLE_ADDRESS}{page}#code={SAMPLE_CODE}")
        return patron_access.code_mail_text(
            voice,
            purpose,
            username=mail_text.datum(SAMPLE_USERNAME),
            code=mail_text.datum(SAMPLE_CODE),
            link=link if linked else None,
            ends=ends,
        )

    return write


def _digest_loans() -> list[dict[str, object]]:
    """Three loans in `notifications.build_digest`'s shape: one lent by name, one in the
    reading room to nobody named, one untitled, so every line the digest writes shows."""
    return [
        _loan(SAMPLE_TITLES[0], SAMPLE_NAME, days=3, reading_room=False),
        _loan(SAMPLE_TITLES[1], None, days=1, reading_room=True),
        _loan("", SAMPLE_NAME, days=1, reading_room=False),
    ]


def _loan(title: str, borrower: str | None, *, days: int, reading_room: bool) -> dict[str, object]:
    due = datetime.combine(SAMPLE_DAY - timedelta(days=days), time())
    return {
        "title": title,
        "borrower": borrower,
        "due_at": due.isoformat(),
        "days_overdue": days,
        "in_building": reading_room,
    }


def _sample_figures(compared: int) -> tuple[reports.Figure, ...]:
    """Every tile at a sample figure, a period figure beside `compared` samples, the last one partial."""
    return tuple(
        reports.Figure(
            metric,
            analytics.Reading(120 + index, complete=index < len(reports.TILES) - 1),
            tuple(analytics.Reading(100 + index) for _ in range(compared))
            if analytics.reads_the_period(metric)
            else (),
        )
        for index, metric in enumerate(reports.TILES)
    )


def _monthly_preview(voice: mail_text.Voice, _linked: bool) -> Written:
    bands = (*(key for key, _ in analytics.OVERDUE_BANDS), analytics.OVER_90)
    sample = reports.Monthly(
        month=SAMPLE_DAY.replace(day=1),
        figures=_sample_figures(2),
        currency=SAMPLE_CURRENCY,
        overdue=analytics.Reading(10, tuple((key, 4 - index) for index, key in enumerate(bands))),
        charged=analytics.Reading(4250),
        settled=analytics.Reading(3100),
        top=((SAMPLE_TITLES[0], 7), (SAMPLE_TITLES[1], 5), ("", 2)),
        archived_at=SAMPLE_HOUR.replace(tzinfo=None),
        failing=("snapshots",),
        storage_bytes=48_000_000,
    )
    return reports.monthly_mail_text(voice, sample)


def _weekly_preview(voice: mail_text.Voice, _linked: bool) -> Written:
    sample = reports.Weekly(
        start=SAMPLE_DAY - timedelta(days=SAMPLE_DAY.weekday()),
        issues=analytics.Reading(42),
        returns=analytics.Reading(39, complete=False),
        ready=3,
        holds=5,
        overdue=2,
    )
    return reports.weekly_mail_text(voice, sample)


def _yearly_preview(voice: mail_text.Voice, linked: bool) -> Written:
    year = SAMPLE_DAY.year - 1
    lines = (("13", 18_400, True), ("14.1", 52_300, False), ("50", 21_500, True), ("renewals", 9_800, True))
    by_key = yearly_return.edition(year).by_key
    sample = reports.Yearly(
        year,
        tuple(reports.Filed(by_key[key], value, whole) for key, value, whole in lines),
        waiting=41,
        currency=SAMPLE_CURRENCY,
        link=mail_text.link(f"{SAMPLE_ADDRESS}{reports.RETURN_PATH}?year={year}") if linked else None,
    )
    return reports.yearly_mail_text(voice, sample)


def _notice_preview(keys: str) -> Preview:
    books = [(SAMPLE_TITLES[0], SAMPLE_DAY), (SAMPLE_TITLES[1], SAMPLE_DAY)]
    return lambda voice, _linked: notifications.notice_mail_text(voice, keys, SAMPLE_NAME, books)


def _auto_renewal_preview(voice: mail_text.Voice, _linked: bool) -> Written:
    """Every line the digest may carry, one book each, so the admin sees each text they may change."""
    books = [
        (SAMPLE_TITLES[index % len(SAMPLE_TITLES)], SAMPLE_DAY, code)
        for index, code in enumerate(notifications.auto_renewal_outcomes())
    ]
    return notifications.auto_renewal_mail_text(voice, SAMPLE_NAME, books)


#: Every message, written with the sample values through its send's own text
#: function.
_PREVIEWS: Final[Mapping[str, Preview]] = {
    "overdueDigest": lambda voice, _linked: notifications.digest_mail_text(
        voice, {"count": 3, "loans": _digest_loans(), "inbox": {"to_fetch": 2, "to_fill": 1}}
    ),
    "deskCounts": lambda voice, _linked: notifications.desk_line_text(voice, {"to_fetch": 2, "to_fill": 1}),
    "patronOverdue": lambda voice, _linked: notifications.patron_mail_text(
        voice, {"loans": _digest_loans()[:2], "patron": SAMPLE_NAME, "fee": SAMPLE_FEE}
    ),
    "ready": _notice_preview("ready"),
    "lapsing": _notice_preview("lapsing"),
    "dueSoon": _notice_preview("dueSoon"),
    "autoRenewal": _auto_renewal_preview,
    "expiry": lambda voice, _linked: notifications.expiry_mail_text(voice, SAMPLE_NAME, SAMPLE_DAY),
    "verify": lambda voice, _linked: accounts.verification_mail_text(
        voice, mail_text.datum(SAMPLE_USERNAME), mail_text.datum(SAMPLE_CODE)
    ),
    "invite": _code_preview(PatronCodePurpose.INVITE, SAMPLE_DAY),
    "reset": _code_preview(PatronCodePurpose.RESET, None),
    "passwordChanged": lambda voice, _linked: patron_access.password_notice_text(
        voice, mail_text.datum(SAMPLE_USERNAME)
    ),
    "fileLoan": lambda voice, _linked: digital_loans.link_mail_text(
        voice,
        title=mail_text.datum(SAMPLE_TITLES[0]),
        until=SAMPLE_HOUR,
        link=mail_text.link(f"{SAMPLE_ADDRESS}{digital_loans.BOOK_PATH}/1"),
        ends=SAMPLE_HOUR,
    ),
    "emailCode": lambda voice, _linked: patron_access.email_code_text(voice, mail_text.datum(SAMPLE_CODE)),
    "emailChanged": lambda voice, _linked: patron_access.email_changed_text(voice, SAMPLE_HOUR),
    "contactChanged": lambda voice, _linked: patron_access.contact_notice_text(
        voice, patron_access.CONTACT_NAMES, SAMPLE_HOUR
    ),
    "patronSignIn": lambda voice, _linked: patron_access.sign_in_page_text(voice),
    "patronResets": lambda voice, _linked: patron_access.resets_page_text(voice),
    "lecternRequest": lambda voice, _linked: patron_access.lectern_request_text(
        voice, SAMPLE_NAME, mail_text.datum(SAMPLE_TITLES[0]), "queued"
    ),
    "lecternUnknownCards": lambda voice, _linked: patron_access.unknown_cards_page_text(
        voice, LECTERN_UNKNOWN_CARD_LIMIT.max_attempts
    ),
    "lecternFilings": lambda voice, _linked: patron_access.typed_filings_page_text(
        voice, LECTERN_TYPED_FILING_LIMIT.max_attempts
    ),
    "printOutage": lambda voice, _linked: notifications.print_outage_text(voice, 4),
    "paidForYou": lambda voice, _linked: patron_access.paid_for_you_text(
        voice, SAMPLE_NAME, mail_text.amount(voice, 1250, SAMPLE_CURRENCY), SAMPLE_DAY, None
    ),
    "monthlyReport": _monthly_preview,
    "weeklyReport": _weekly_preview,
    "yearlyReport": _yearly_preview,
}

# Refused at import: a message the screen lists and cannot preview.
if set(_PREVIEWS) != set(mail_text.MESSAGES):
    raise RuntimeError(f"Every message needs a preview: {sorted(set(_PREVIEWS) ^ set(mail_text.MESSAGES))}")

#: A language tag's shape, not the shipped set: `fr` stays a 404 for no such
#: language. Without the pattern the slot takes any literal, so the route's
#: `{locale}/{card}` tail names every two segment path, and the internal route
#: check (`tests/route_mentions.py`) reads any such dead mention as live.
LocaleSegment = Annotated[
    str, Path(max_length=MAIL_TEXT_LOCALE_MAX, pattern=r"^[a-z]{2,3}(?:-[A-Za-z0-9]{2,4})?$")
]
CardSegment = Annotated[str, Path(max_length=MAIL_TEXT_KEY_MAX)]


@router.get("", response_model=MailTextsOut)
def list_mail_texts(db: DbSession, admin: Annotated[User, Depends(require_admin)]) -> MailTextsOut:
    """Every message with its keys, each language's shipped and saved texts, and the orphans."""
    return _listing(db)


@router.delete("/orphans", response_model=MailTextsOut)
def delete_orphans(db: DbSession, admin: Annotated[User, Depends(require_admin)]) -> MailTextsOut:
    """Delete every saved text for a key or a language this release does not send.

    Declared before the parameterised routes, though their two segments cannot
    match one.
    """
    orphans = [row for row in db.scalars(select(MailTextOverride)).all() if _is_orphan(row)]
    for row in orphans:
        db.delete(row)
    log_on_commit(
        db,
        logger,
        "Deleted the texts this release does not send",
        "mail_text.orphans_deleted",
        texts=sorted([row.locale, row.key] for row in orphans),
    )
    db.commit()
    return _listing(db)


@router.post("/preview", response_model=MailPreviewOut)
@refuses(404)
def preview_mail_text(
    payload: MailPreviewIn, db: DbSession, admin: Annotated[User, Depends(require_admin)]
) -> MailPreviewOut:
    """One message as it would go out in `locale`, the drafts over the library's saved texts.

    Written with sample values through the text function the send calls, and
    sent to nobody; nothing is saved. 404 for an unknown message or a draft for
    a key the message does not read. 400 naming each refused draft's code, as a
    save answers, and no text.
    """
    write = _PREVIEWS.get(payload.message)
    if write is None:
        raise HTTPException(status_code=404, detail="No such message")
    message = mail_text.MESSAGES[payload.message]
    if set(payload.drafts) - (message.keys | message.shared):
        raise HTTPException(status_code=404, detail="No such text in this message")
    _refuse(payload.drafts)
    linked = bool(settings_store.get_raw(db, SettingKey.LIBRARY_WEB_ADDRESS).strip())
    subject, body = write(mail_text.voice_in(db, payload.locale, payload.drafts), linked)
    return MailPreviewOut(subject=subject, body=body)


@router.put("/{locale}/{card}", response_model=MailTextsOut)
@refuses(404)
def save_mail_texts(
    locale: LocaleSegment,
    card: CardSegment,
    payload: MailTextsIn,
    db: DbSession,
    admin: Annotated[User, Depends(require_admin)],
) -> MailTextsOut:
    """Save the library's texts for some keys of one card in one language.

    404 for a language, a card or a key outside the card. 400 naming each
    refused key's code, and nothing saved, when any is refused. A text equal to
    the shipped one deletes the saved row. Re-saving a text writes today's
    shipped text beside it, which is how the library keeps its wording after a
    release changed the sentence.
    """
    language = _language(locale)
    _within(card, payload.texts)
    _refuse(payload.texts)
    now = datetime.now(UTC).replace(tzinfo=None)
    for key, text in payload.texts.items():
        _store(db, language, key, text, admin, now)
    _flush_or_409(db)
    # The keys and never the texts: a state change by an admin, logged once it commits.
    log_on_commit(
        db,
        logger,
        "Saved the library's texts",
        "mail_text.saved",
        locale=language.value,
        card=card,
        keys=sorted(payload.texts),
    )
    db.commit()
    return _listing(db)


@router.delete("/{locale}/{card}", response_model=MailTextsOut)
@refuses(404)
def reset_mail_texts(
    locale: LocaleSegment,
    card: CardSegment,
    db: DbSession,
    admin: Annotated[User, Depends(require_admin)],
    key: Annotated[str | None, Query(max_length=MAIL_TEXT_KEY_MAX)] = None,
) -> MailTextsOut:
    """Delete the library's texts for one card in one language, or for its one `key`.

    The shipped text goes out again. 404 for a language, a card or a key outside it.
    """
    language = _language(locale)
    keys = _within(card, [key]) if key is not None else _card(card)
    deleted = db.scalars(
        delete(MailTextOverride)
        .where(MailTextOverride.locale == language.value, MailTextOverride.key.in_(sorted(keys)))
        .returning(MailTextOverride.key)
    ).all()
    log_on_commit(
        db,
        logger,
        "Reset the library's texts",
        "mail_text.reset",
        locale=language.value,
        card=card,
        keys=sorted(deleted),
    )
    db.commit()
    return _listing(db)


def _refuse(texts: Mapping[str, str]) -> None:
    """400 naming each refused key's code, when `mail_text.refusal` refuses any of `texts`."""
    refused = {key: str(found) for key, text in texts.items() if (found := mail_text.refusal(key, text))}
    if refused:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": "Some texts cannot be sent as written.", "refusals": refused},
        )


def _flush_or_409(db: Session) -> None:
    """409, with nothing written, when another admin changed a key of this save meanwhile.

    Two races, each a 500 without this. `_store` found no row and added one,
    and the other save committed its own between: the `(locale, key)` key
    refuses the second insert. Or `_store` found a row and changed it, and a
    reset deleted it between: the UPDATE matches no row, which SQLAlchemy
    raises as `StaleDataError`.
    """
    try:
        db.flush()
    except (IntegrityError, StaleDataError) as lost:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Another admin changed this text meanwhile. Reload and save again.",
        ) from lost


def _language(locale: str) -> Locale:
    try:
        return Locale(locale)
    except ValueError:
        raise HTTPException(status_code=404, detail="No such language") from None


def _card(card: str) -> frozenset[str]:
    """The keys `card` edits: a message's own keys, or the shared words."""
    if card == SHARED_CARD:
        return mail_text.SHARED
    message = mail_text.MESSAGES.get(card)
    if message is None:
        raise HTTPException(status_code=404, detail="No such message")
    return message.keys


def _within(card: str, keys: Iterable[str]) -> frozenset[str]:
    """`keys`, refused with 404 unless every one is on `card`."""
    held = _card(card)
    asked = frozenset(keys)
    if asked - held:
        raise HTTPException(status_code=404, detail="No such text in this message")
    return asked


def _store(db: Session, locale: Locale, key: str, text: str, admin: User, now: datetime) -> None:
    shipped = mail_text.shipped(locale, key)
    row = db.get(MailTextOverride, (locale.value, key))
    if text == shipped:
        if row is not None:
            db.delete(row)
        return
    if row is None:
        row = MailTextOverride(locale=locale.value, key=key)
        db.add(row)
    row.text = text
    row.shipped = shipped
    row.updated_at = now
    row.updated_by_user_id = admin.id


def _is_orphan(row: MailTextOverride) -> bool:
    return row.locale not in {locale.value for locale in Locale} or row.key not in mail_text.ENGLISH


def _listing(db: Session) -> MailTextsOut:
    rows = db.scalars(select(MailTextOverride)).all()
    authors = _usernames(db, {row.updated_by_user_id for row in rows})
    saved = {(row.locale, row.key): row for row in rows if not _is_orphan(row)}

    def described(keys: Iterable[str]) -> list[MailTextKeyOut]:
        return [_key_out(key, saved, authors) for key in sorted(keys)]

    return MailTextsOut(
        locale=settings_store.get_locale(db, SettingKey.DEFAULT_LOCALE),
        messages=[
            MailMessageOut(
                name=name,
                channels=sorted(message.channels),
                security=message.security,
                keys=described(message.keys),
                shared=sorted(message.shared),
            )
            for name, message in mail_text.MESSAGES.items()
        ],
        shared=described(mail_text.SHARED),
        orphans=[
            MailTextOrphanOut(locale=row.locale, key=row.key, text=row.text, updated_at=row.updated_at)
            for row in rows
            if _is_orphan(row)
        ],
    )


def _key_out(
    key: str, saved: Mapping[tuple[str, str], MailTextOverride], authors: Mapping[int, str]
) -> MailTextKeyOut:
    allowed, required = mail_text.fields(key)
    return MailTextKeyOut(
        key=key,
        placeholders=sorted(allowed),
        required=sorted(required),
        texts={locale: _text_out(locale, key, saved.get((locale.value, key)), authors) for locale in Locale},
    )


def _text_out(
    locale: Locale, key: str, row: MailTextOverride | None, authors: Mapping[int, str]
) -> MailTextOut:
    shipped = mail_text.shipped(locale, key)
    if row is None:
        return MailTextOut(shipped=shipped)
    found = mail_text.refusal(key, row.text)
    return MailTextOut(
        shipped=shipped,
        override=row.text,
        shipped_then=row.shipped,
        changed=row.shipped != shipped,
        in_use=found is None,
        refusal=None if found is None else str(found),
        updated_at=row.updated_at,
        updated_by=authors.get(row.updated_by_user_id) if row.updated_by_user_id is not None else None,
    )


def _usernames(db: Session, ids: Iterable[int | None]) -> dict[int, str]:
    wanted = {user_id for user_id in ids if user_id is not None}
    if not wanted:
        return {}
    rows = db.execute(select(User.id, User.username).where(User.id.in_(wanted))).all()
    return {row.id: row.username for row in rows}
