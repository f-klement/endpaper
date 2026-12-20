"""Admin-editable settings that survive a restart.

The split from `config.py` is deliberate and worth keeping:

* **`config.py`** reads the environment. It holds what an *operator* decides
  when deploying the container: where the data lives, which auth mode, the
  signing key. Changing one means redeploying, which is appropriate for things
  that alter how the app is wired.
* **this module** reads the database. It holds what an *admin* changes from the
  UI: an API key, a feature toggle, the default language. Changing one takes
  effect immediately, for everyone.

A container that behaves differently depending on database contents is harder
to reason about, so the second list is kept deliberately short.

**The shape is functions over a `Session` the caller already holds**, so there
is no object to construct and every operation takes one. That kind reads
shallow per public name by construction, which is ADR 0008's own argument for
`dependencies.py` and `custom_fields.py` rather than a gap here. The generic
readers are the plumbing; the named answerers below them are what a caller
stops having to know: a key, a parser, and where a switch is nested, the
conjunction that must not be spelled twice.
"""

import json
import logging
import secrets
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, assert_never, cast

from sqlalchemy import CursorResult, delete, insert, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

import config
import credentials
import logs
import openurl
import sources
import targets
from enums import CatalogueSource, CredentialKind, Locale, SettingKey, Ticker
from models import Setting, datestamp_now

logger = logging.getLogger(__name__)

#: **`metadata` is not imported here, and a module level import of it is a
#: cycle**: the chain measured on 2026-09-17 is
#: `mailer` -> this module -> `metadata` -> `catalogue` -> `schemas.book` ->
#: `schemas` -> `schemas.user` -> `mailer`, which reaches `mailer.MAX_ADDRESS`
#: before `mailer` has defined it and fails at collection with an
#: `AttributeError`.
#:
#: **Nothing here annotates a `metadata` type any more**, so the `TYPE_CHECKING`
#: block this comment used to describe is gone with the resolver that needed it.
#: `catalogue_access` owns that annotation now, and imports both modules at module
#: level because nothing imports it back.

# Defaults for anything never written. Stored as the same strings the table
# holds, so there is one representation to reason about.
DEFAULTS: Final[dict[SettingKey, str]] = {
    SettingKey.GOOGLE_BOOKS_API_KEY: "",
    # Off by default: enrichment calls a third party, and that should be an
    # explicit choice rather than something a new install starts doing.
    SettingKey.GOOGLE_BOOKS_ENABLED: "false",
    # On by default: this is only an outbound link, so it discloses nothing
    # and costs nothing.
    SettingKey.GOODREADS_LOOKUP_ENABLED: "true",
    SettingKey.DEFAULT_LOCALE: Locale.EN.value,
    # Every issued token carries this. See `bump_token_epoch`.
    SettingKey.TOKEN_EPOCH: "0",
    # Off by default: this is the one path in the app that sends catalogue
    # content somewhere with no session behind it, so it starts silent.
    SettingKey.OVERDUE_WEBHOOK_ENABLED: "false",
    SettingKey.OVERDUE_WEBHOOK_URL: "",
    SettingKey.OVERDUE_WEBHOOK_SECRET: "",
    # A week between reminders for the same loan. Weekly is the interval a
    # borrower reads as a reminder rather than as nagging, and it is the
    # differentiator Handy Library is known for: the timing is the library's
    # to set, not the app's to assume.
    SettingKey.OVERDUE_REMINDER_DAYS: "7",
    # Mail. Off by default for the reason the webhook is: it sends catalogue
    # content outward. The port and the two transport flags default to
    # submission over STARTTLS, which is what a household mail provider offers
    # and what `checked_mail` refuses to be talked out of once a password is set.
    SettingKey.OVERDUE_MAIL_ENABLED: "false",
    SettingKey.OVERDUE_MAIL_TO: "",
    SettingKey.MAIL_SERVER: "",
    SettingKey.MAIL_PORT: "587",
    SettingKey.MAIL_USERNAME: "",
    SettingKey.MAIL_PASSWORD: "",
    SettingKey.MAIL_USE_TLS: "true",
    SettingKey.MAIL_USE_SSL: "false",
    SettingKey.MAIL_DEFAULT_SENDER: "",
    # Telegram. Off by default, same reason.
    SettingKey.OVERDUE_TELEGRAM_ENABLED: "false",
    SettingKey.TELEGRAM_BOT_TOKEN: "",
    SettingKey.TELEGRAM_CHAT_ID: "",
    # The in app notice, and it is the one sender that is **on** by default.
    # The other three start silent because they send catalogue content
    # somewhere outside this app, and that should be a choice somebody makes.
    # This one sends nothing anywhere: it shows a member their own overdue
    # loans, scoped exactly as every other page they can already open. A
    # household that has configured nothing being told nothing is the whole
    # complaint this channel answers, and an off switch would reproduce it.
    SettingKey.OVERDUE_IN_APP_ENABLED: "true",
    # The patron's own notice, off like the other pushing senders: it sends a
    # patron's address and their loans to a mail server. Switching library mode
    # on turns it on, once: see `routers/settings._default_notices_on`.
    SettingKey.OVERDUE_PATRON_MAIL_ENABLED: "false",
    # The ready notice, off for the patron notice's reason, and left off by
    # library mode: nothing turns it on but an admin.
    SettingKey.PICKUP_PATRON_MAIL_ENABLED: "false",
    # A day's warning before a ready copy lapses (owner, Q251).
    SettingKey.PICKUP_LAPSING_LEAD_DAYS: "1",
    # The due soon and expiry notices, off for the patron notice's reason and left off by
    # library mode; due soon three days ahead once an admin turns it on (owner, Q252).
    SettingKey.DUE_SOON_PATRON_MAIL_ENABLED: "false",
    SettingKey.DUE_SOON_DAYS: "3",
    SettingKey.EXPIRY_PATRON_MAIL_ENABLED: "false",
    # Ninety days, the owner's default (Q270).
    SettingKey.HOLD_PAUSE_MAX_DAYS: "90",
    # Off, so a return reads as on the shelf at once until an admin sets a time (ticket 859).
    SettingKey.RESHELVING_HOURS: "0",
    # Off, so a digest says nothing new until an admin asks for the line (owner, Q247).
    SettingKey.DIGEST_INBOX_LINE_ENABLED: "false",
    SettingKey.LIBRARY_MODE_NOTICES_DEFAULTED: "false",
    # Library mode and the public catalogue, both off. The second is the only
    # setting in this table that makes catalogue rows readable **without a
    # session at all**, so its default is the one that matters most here: a
    # household that reads no setting publishes nothing.
    SettingKey.LIBRARY_MODE: "false",
    SettingKey.PUBLIC_CATALOGUE_ENABLED: "false",
    # Off, so a published catalogue is `noindex` until somebody says otherwise.
    SettingKey.PUBLIC_CATALOGUE_INDEXING_ENABLED: "false",
    # Off, so a catalogue published to people is not also served over SRU until
    # an admin says so; the owner's decision on issue #178 is that every export
    # protocol starts off. **A deployment already serving SRU keeps it**:
    # revision `f73ebc9f0436` writes the row on where the catalogue was
    # published before the switch existed, since otherwise this default would
    # read there and withdraw it.
    SettingKey.SRU_SERVER_ENABLED: "false",
    # Off everywhere, fresh and upgraded alike: unlike SRU there is no endpoint
    # an upgrade could withdraw, since none answered before the switch did.
    SettingKey.OAI_PROVIDER_ENABLED: "false",
    # No contact address until an admin gives one, so the switch above stays
    # off until then: `routers/settings.py` refuses it.
    SettingKey.OAI_ADMIN_EMAIL: "",
    # Never served. Not a preference: no field in `SettingsUpdate`, and written
    # by `record_oai_service` alone.
    SettingKey.OAI_FIRST_SERVED: "",
    # Off, with no repository: the one setting that makes this server connect
    # where a person typed starts silent, like every sender above.
    SettingKey.OAI_HARVEST_ENABLED: "false",
    SettingKey.OAI_HARVEST_BASE_URL: "",
    # No address until an admin types one: an invite mail then carries the
    # code alone, with words saying where to type it.
    SettingKey.LIBRARY_WEB_ADDRESS: "",
    # No address until an admin types one: an open access lookup then asks
    # Crossref alone, since Unpaywall refuses a caller without one.
    SettingKey.OPEN_ACCESS_EMAIL: "",
    # No resolver until an admin types one: a book page then offers no library
    # link.
    SettingKey.LINK_RESOLVER_URL: "",
    # Off: a public record says nothing about loans until an admin says so
    # (owner's decision on issue #29). See `availability_is_shown`.
    SettingKey.PUBLIC_AVAILABILITY_ENABLED: "false",
    # Off: a library publishes its yearly totals only once an admin says so.
    SettingKey.PUBLIC_NUMBERS_ENABLED: "false",
    # On (owner, Q385): the list discloses no column the catalogue withholds, only
    # the order the published id already gives, and it answers only where the
    # catalogue is published, which needs library mode.
    SettingKey.PUBLIC_NEW_ARRIVALS_ENABLED: "true",
    # None: members borrow under the default terms until an admin names one.
    SettingKey.MEMBER_LOAN_CATEGORY: "",
    # Off (owner, Q383): set Books show on Home only under the licensed filter.
    SettingKey.HOME_LISTS_RECORD_SETS: "false",
    # An empty JSON object: no sender has run yet. Not a preference, so it has
    # no field in `SettingsUpdate` and never reaches `_read_settings`.
    SettingKey.SENDER_HEALTH: "{}",
    # An empty JSON object: no ticker has beaten yet. A measurement, like the
    # one above, written by `record_beat` alone.
    SettingKey.TICKER_HEARTBEAT: "{}",
    # An empty JSON object: no archive built or restored yet. A measurement
    # too, written by `record_archive` and `restore_record` alone.
    SettingKey.BACKUP_RECORD: "{}",
    # An empty JSON object: no desk line has gone out yet.
    SettingKey.DESK_LINE_SENT: "{}",
    SettingKey.VISIT_COUNTER: "{}",
    # An empty JSON object: no scheduled report has gone out yet.
    SettingKey.REPORT_MAIL_SENT: "{}",
    # The provider list. An empty object rather than every source spelled out,
    # because `sources.parse` already answers "absent means the defaults"
    # and writing them twice is two places for the default order to drift.
    SettingKey.CATALOGUE_SOURCES: "{}",
    # Nothing picked: no registry entry is asked or listed as chosen until an
    # admin picks it.
    SettingKey.PICKED_CATALOGUES: "{}",
    # No stock of the library's own and no printer profile: the built in
    # stocks print where their manufacturer says.
    SettingKey.LABEL_STOCKS: "{}",
    SettingKey.PRINTER_PROFILES: "{}",
    # Every role at once, with the default waits (`schemas.printing.PrintTiming`).
    SettingKey.PRINT_TIMING: "{}",
    # No print outage seen yet.
    SettingKey.PRINT_OUTAGE_TOLD: "{}",
    # No name and no hours, so the lines that show either stay hidden.
    SettingKey.LIBRARY_NAME: "",
    SettingKey.OPENING_HOURS: "{}",
    # No page and no address, so the links that would show them stay hidden.
    SettingKey.LEGAL_PAGES: "{}",
    # No image, so a Lectern draws the template: every switch on, a minute
    # between images once there are some, and the Seigaiha pattern.
    SettingKey.WELCOME_SCREEN: "{}",
    # Off: a card prints no date unless an admin asks for one (owner, Q57).
    SettingKey.CARD_SHOWS_VALID_UNTIL: "false",
    # Off: nothing is queued unattended until an admin asks (owner, Q128).
    SettingKey.PRINT_LABELS_AT_ACCESSION: "false",
    SettingKey.PRINT_CARD_AT_ISSUE: "false",
    SettingKey.PRINT_OVERDUE_NOTICES: "false",
    # Off, with no currency, no zone and no limit: nothing is charged until an
    # admin chooses all three of the first, and nobody is asked at the desk.
    SettingKey.FEES_ENABLED: "false",
    SettingKey.FEE_CURRENCY: "",
    SettingKey.LIBRARY_TIME_ZONE: "",
    SettingKey.FEE_BLOCK_AT_MINOR: "",
    # No default replacement and no processing fee: a lost copy is charged its
    # own price or nothing until an admin chooses (ticket 844).
    SettingKey.LOST_REPLACEMENT_MINOR: "",
    SettingKey.LOST_PROCESSING_MINOR: "",
    # Never: nothing is declared lost unless an admin chooses a delay (owner, Q188).
    SettingKey.LOST_AFTER_DAYS: "",
    # Empty until the revision that made the tallies writes the instant it ran.
    SettingKey.STATISTICS_EPOCH: "",
    # Off, so a household that reads no setting asks nobody to prove anything.
    # On, it means accounts here are held by people outside the household, and
    # a new local account cannot sign in until its address is verified or an
    # admin says otherwise.
    SettingKey.ACCOUNTS_OPEN_TO_OUTSIDERS: "false",
    # Not dismissed: an installation with no copy is offered one until an
    # admin loads a copy or says no.
    SettingKey.VOCABULARY_OFFER_DISMISSED: "false",
    # On: a library offers controlled headings unless an admin says otherwise
    # (owner, 2026-11-22). Read with library mode, so a household that reads
    # no setting never meets it.
    SettingKey.HEADINGS_FROM_VOCABULARY: "true",
    # Off: patrons suggest nothing until an admin says so (owner, Q401).
    SettingKey.PURCHASE_SUGGESTIONS_ENABLED: "false",
    # Off, and 24, 30 and 36 months once an admin switches it on (owner, Q400).
    SettingKey.PATRON_LIFECYCLE_ENABLED: "false",
    SettingKey.PATRON_LOCK_MONTHS: "24",
    SettingKey.PATRON_ANONYMISE_MONTHS: "30",
    SettingKey.PATRON_DELETE_MONTHS: "36",
    # Unchosen, so the mode decides: a household keeps loan history, a library
    # keeps it for a short period. Neither prunes until the count is confirmed.
    SettingKey.LOAN_RETENTION: "",
    SettingKey.LOAN_RETENTION_CONFIRMED: "false",
    # Two weeks: half the desk's default loan, since a file needs no trip back.
    SettingKey.DIGITAL_LOAN_DAYS: "14",
    # Unconfigured: no LCP route answers until an admin enters every one.
    SettingKey.LCP_SERVER_VERSION: "",
    SettingKey.LCP_LICENSE_SERVER_URL: "",
    SettingKey.LCP_STATUS_SERVER_URL: "",
    SettingKey.LCP_USERNAME: "",
    SettingKey.LCP_CREDENTIAL: "",
    SettingKey.LCP_PROVIDER_URI: "",
    # Unconfigured: no patron is sent to OpenAthens until an admin enters the
    # connection, and the pseudonym key is drawn with the first API key.
    SettingKey.OPENATHENS_CONNECTION_URI: "",
    SettingKey.OPENATHENS_CONNECTION_ID: "",
    SettingKey.OPENATHENS_API_KEY: "",
    SettingKey.OPENATHENS_PSEUDONYM_KEY: "",
    # Off: telling a third party whether a patron is valid is a choice an
    # admin makes, with a caller named for it.
    SettingKey.PATRON_VALIDATION_ENABLED: "false",
    # Off for the same reason, switched apart so an admin opens only the door
    # a vendor needs.
    SettingKey.SIP2_ENABLED: "false",
}

# Settings whose value must never be sent back to a browser in full, and which are
# sealed at rest: `set_value` seals every one of them and `in_force` opens it, so a
# key added here is sealed by construction.
SECRET_KEYS: Final[frozenset[SettingKey]] = frozenset(
    {
        SettingKey.GOOGLE_BOOKS_API_KEY,
        SettingKey.OVERDUE_WEBHOOK_SECRET,
        SettingKey.MAIL_PASSWORD,
        # In the **URL path** of every Telegram call, so a log line that prints
        # a request URL prints the token. See `notifications.telegram_url`.
        SettingKey.TELEGRAM_BOT_TOKEN,
        # The basic auth password both LCP servers take.
        SettingKey.LCP_CREDENTIAL,
        # The key OpenAthens takes a patron session request with, and the key
        # a patron's pseudonym is a digest under (`openathens.pseudonym`).
        SettingKey.OPENATHENS_API_KEY,
        SettingKey.OPENATHENS_PSEUDONYM_KEY,
    }
)

#: The seven standard mail settings, in the order the settings screen shows
#: them. One list, so `SettingsOut.mail_from_env` and any future consumer agree
#: about what "the mail settings" means.
MAIL_KEYS: Final[tuple[SettingKey, ...]] = (
    SettingKey.MAIL_SERVER,
    SettingKey.MAIL_PORT,
    SettingKey.MAIL_USERNAME,
    SettingKey.MAIL_PASSWORD,
    SettingKey.MAIL_USE_TLS,
    SettingKey.MAIL_USE_SSL,
    SettingKey.MAIL_DEFAULT_SENDER,
)

_TRUE_VALUES: Final = frozenset({"true", "1", "yes", "on"})


def get_raw(db: Session, key: SettingKey) -> str:
    """The stored string, or the default if it has never been written."""
    row = db.get(Setting, key.value)
    if row is None or row.value is None:
        return DEFAULTS[key]
    return row.value


def get_bool(db: Session, key: SettingKey) -> bool:
    return get_raw(db, key).strip().lower() in _TRUE_VALUES


def unchosen(db: Session, keys: tuple[SettingKey, ...]) -> tuple[SettingKey, ...]:
    """Those of `keys` nobody chose: neither pinned by the environment nor stored.

    What a default may fill, and the difference `get_raw` cannot see between a
    value nobody chose and a choice that happens to equal the default. A row
    cleared to `None` by `set_value` reads as unchosen, as it reads the default.
    Takes the keys together, so a caller names them as one table rather than
    through a loop variable no reader rule can read.
    """
    rows = db.query(Setting.key).filter(
        Setting.key.in_([key.value for key in keys]), Setting.value.isnot(None)
    )
    stored = {row.key for row in rows}
    return tuple(key for key in keys if key.value not in stored and not is_from_env(key))


def get_int(db: Session, key: SettingKey, *, minimum: int, maximum: int) -> int:
    """A whole number, clamped, falling back to the default rather than raising.

    Same reasoning as `get_locale`: a value the current release no longer finds
    sensible should degrade, not break every request that reads it. The bounds
    are the caller's because they belong to the setting, not to the parser, and
    the one caller that matters here would otherwise let a stored 0 turn a
    reminder interval into "resend on every tick".
    """
    try:
        value = int(get_raw(db, key).strip())
    except ValueError:
        value = int(DEFAULTS[key])
    return max(minimum, min(maximum, value))


def get_json(db: Session, key: SettingKey) -> dict[str, Any]:
    """A stored JSON object, falling back to `{}` rather than raising.

    Same degrade rule as `get_int` and `get_locale`, and it matters more here.
    Every key read through this is read where a raise costs more than an empty
    default: the reminder senders' health, on the hourly ticker, where a raise
    stops the task for the life of the container; the catalogue source list,
    on the path that adds a book and on the settings screen that would repair
    it; the picked catalogues, on that settings screen; the opening hours, on the
    read a Lectern makes before anybody signs in; and the label stocks and
    printer profiles, on the print dialog and on the settings card that would
    repair them. A row a restore or a hand edit left as `null`, a list, or half
    a document would otherwise raise in all of them, and keep raising across
    restarts, since it lives in the database.

    **`RecursionError` as well as `ValueError`**, because it is a
    `RuntimeError`: a row nested past the parser's stack, which an unbounded
    `Text` column and a restored archive can both carry, raised past the arm
    into every caller above: read rather than driven to a route, and measured
    at 100,000 levels. `fetch.Fetched.json` converts the same error for a
    response body.

    Objects only. A list parses as valid JSON and would then be indexed by a
    string somewhere downstream, which is a `TypeError` at a distance from the
    row that caused it.
    """
    return _object_in(get_raw(db, key))


def _object_in(raw: str) -> dict[str, Any]:
    """`raw` parsed as a JSON object, or `{}` (`get_json`'s rule)."""
    try:
        parsed = json.loads(raw)
    except ValueError, RecursionError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def set_json(db: Session, key: SettingKey, value: dict[str, Any]) -> None:
    """Write a JSON object. `sort_keys` so an unchanged record writes an
    unchanged string, which is what makes a diff of the settings table
    readable and a backup comparison meaningful."""
    set_value(db, key, json.dumps(value, sort_keys=True))


def swap_json(db: Session, key: SettingKey, expected: dict[str, Any], value: dict[str, Any]) -> bool:
    """Write `value` only where the row still holds `expected`, and answer whether it did.

    **The compare and the write are one conditional update**, so of two callers
    swapping from the same record exactly one wins, on SQLite and Postgres
    alike: a read then a write lets both pass the read. Compared against the row
    as stored, so a row written by hand in another spelling still swaps. For a
    bookkeeping record, never a secret, whose sealed row differs on every write.
    """
    stored = db.scalar(select(Setting.value).where(Setting.key == key.value))
    if stored is None or _object_in(stored) != expected:
        return False
    swapped = cast(
        CursorResult[Any],
        db.execute(
            update(Setting)
            .where(Setting.key == key.value, Setting.value == stored)
            .values(value=json.dumps(value, sort_keys=True))
        ),
    )
    db.commit()
    if swapped.rowcount != 1:
        return False
    _log_the_change(key)
    return True


def get_locale(db: Session, key: SettingKey) -> Locale:
    """A locale, falling back to the default rather than raising.

    A value that is no longer a supported language (a locale removed in a later
    release, say) should degrade to the default, not break every page load.
    """
    try:
        return Locale(get_raw(db, key).strip().lower())
    except ValueError:
        return Locale(DEFAULTS[key])


class UnreadableSecret(Exception):
    """A sealed secret this deployment's key cannot open.

    Raised rather than answered as empty, because an empty webhook secret is an
    unsigned delivery and an empty mail password is a login attempted without one:
    a sender meeting this refuses, and says the secret has to be entered again.
    """


#: What a write of a secret is told when there is no key to seal it with.
#:
#: **Refused rather than written in plaintext**, the owner's rule: a row from
#: before a key stays readable, but nothing new is written that the archive would
#: carry in the clear.
_NO_KEY_TO_SEAL: Final = (
    "This deployment has no encryption key, so a secret cannot be stored. Create one "
    "on the Catalogue settings screen, or set CREDENTIAL_ENCRYPTION_KEY where the app "
    "is configured."
)


def _storable(key: SettingKey, value: str | None) -> str | None:
    """The value as the row holds it: sealed for a secret, as given otherwise.

    An empty secret is a clear and needs no key, which is what lets somebody who
    lost the phrase clear a stranded field before making a new key.
    """
    if key not in SECRET_KEYS or not value:
        return value
    material = credentials.key_state().material
    if material is None:
        raise credentials.NoKeyConfigured(_NO_KEY_TO_SEAL)
    return credentials.seal_setting(material, key.value, value)


def set_value(db: Session, key: SettingKey, value: str | None) -> None:
    """Write a setting. `None` clears it back to the default.

    A secret (`SECRET_KEYS`) is sealed on the way in, and refused with
    `credentials.NoKeyConfigured` when there is no key.

    **The door every change of a setting goes through**, `set_json` included, so it is
    the one place `setting.changed` is logged: by the key and never the value, which may
    be a password, a token or an API key. Sealing a row in place changes no setting.
    """
    stored = _storable(key, value)
    row = db.get(Setting, key.value)
    if row is None:
        row = Setting(key=key.value, value=stored)
        db.add(row)
    else:
        row.value = stored
    db.commit()
    _log_the_change(key)


#: Rows the app writes for itself on every pass, not a setting anybody changed: the
#: ticker's heartbeat is written on every tick, and would bury the changes in its own.
_BOOKKEEPING: Final = frozenset(
    {
        SettingKey.TICKER_HEARTBEAT,
        SettingKey.SENDER_HEALTH,
        SettingKey.DESK_LINE_SENT,
        SettingKey.PRINT_OUTAGE_TOLD,
        SettingKey.REPORT_MAIL_SENT,
        SettingKey.BACKUP_RECORD,
    }
)


def _log_the_change(key: SettingKey) -> None:
    """Log a write of `key` as `setting.changed`, unless it is `_BOOKKEEPING`."""
    if key not in _BOOKKEEPING:
        logger.info(
            "Changed the setting %s", key.value, extra=logs.event("setting.changed", setting=key.value)
        )


def _opened(key: SettingKey, raw: str, state: credentials.KeyState | None) -> str:
    """A stored value as its reader takes it: a secret's envelope opened.

    **A plaintext row is answered as it is**: a secret written before this
    deployment had a key, kept readable until `seal_plaintext_secrets` seals it.
    """
    if key not in SECRET_KEYS or not credentials.is_sealed(raw):
        return raw
    material = _resolved(state).material
    if material is None:
        raise UnreadableSecret(f"The {key.value} was sealed with a key this deployment does not have.")
    try:
        return credentials.unseal_setting(material, key.value, raw)
    except credentials.CredentialError as refusal:
        raise UnreadableSecret(f"The {key.value} cannot be opened: {refusal}") from None


def _resolved(state: credentials.KeyState | None) -> credentials.KeyState:
    """The key a caller already resolved, or this one resolution if it did not."""
    return credentials.key_state() if state is None else state


def seal_plaintext_secrets(db: Session, state: credentials.KeyState | None = None) -> int:
    """Seal every secret still held in plaintext, if there is a key. Returns how many.

    **The other half of the owner's rule**: a secret written before a key existed
    stays readable until one does, and is sealed the moment one does. Called where
    a key can appear, which is start up (a key set in the environment or a file),
    `POST` and `PUT /api/settings/credential-key`, and a restore, which can bring
    back an archive written before secrets were sealed.

    **The rows are read before the key is resolved**, because nothing is usually
    left to seal and every start calls this: resolving first read the keychain on
    a desktop at each start for nothing.

    **A database error is logged and answered 0, never raised.** Both route
    callers run after the key is stored and `restore` after its commit, so a
    raise here would lose the recovery phrase shown once, or the covers. The
    rows stay plaintext and readable, and the next start seals them.
    """
    try:
        return _seal_plaintext_rows(db, state)
    except SQLAlchemyError as error:
        db.rollback()
        # The type alone: the statement's parameters are what was being written.
        logger.warning(
            "Settings secrets were left unsealed: %s",
            type(error).__name__,
            extra=logs.event("setting_secrets.left_unsealed", error=type(error).__name__),
        )
        return 0


def _seal_plaintext_rows(db: Session, state: credentials.KeyState | None) -> int:
    """`seal_plaintext_secrets` without its refusal handling."""
    plaintext = [
        (row, value)
        for row in db.query(Setting).filter(Setting.key.in_([key.value for key in SECRET_KEYS]))
        if (value := row.value) and not credentials.is_sealed(value)
    ]
    if not plaintext:
        return 0
    material = _resolved(state).material
    if material is None:
        return 0
    for row, value in plaintext:
        row.value = credentials.seal_setting(material, row.key, value)
    db.commit()
    return len(plaintext)


def unreadable_secrets(db: Session, state: credentials.KeyState | None = None) -> list[str]:
    """The secrets whose stored envelope cannot be opened here, by name, sorted.

    What the settings screen says "enter it again" beside. Read off what is
    stored rather than what is in force, so a secret the environment pins over a
    stranded row is still reported: the row is what a key change strands.
    """
    resolved = _resolved(state)
    stored = {
        row.key: row.value
        for row in db.query(Setting).filter(Setting.key.in_([key.value for key in SECRET_KEYS]))
    }
    return [
        key.value for key in sorted(SECRET_KEYS) if not _opens(key, stored.get(key.value) or "", resolved)
    ]


def _opens(key: SettingKey, raw: str, state: credentials.KeyState) -> bool:
    """Whether this stored value of a setting can be taken by its reader."""
    try:
        _opened(key, raw, state)
    except UnreadableSecret:
        return False
    return True


def mask(value: str) -> str:
    """Render a secret so it can be shown without being disclosed.

    An admin needs to see *that* a key is set, and enough of it to tell one
    from another, but the browser has no reason to receive the whole thing.
    Anything short enough that a fragment would give it away is fully hidden.
    """
    if not value:
        return ""
    if len(value) <= 8:
        return "•" * len(value)
    return f"{'•' * 8}{value[-4:]}"


def in_force(db: Session, key: SettingKey, state: credentials.KeyState | None = None) -> str:
    """The value actually used: the environment's if it supplied one, else the stored one.

    **A secret is opened here, and this is the one seam that opens it.** Every
    reader of the `SECRET_KEYS` takes the plaintext from this function, and
    one the key cannot open raises `UnreadableSecret`. `state` is a key already
    resolved, for a caller that reads more than one.

    **Every consumer of a settable value goes through here rather than
    `get_raw`, and the two are not interchangeable.** `get_raw` answers "what is
    in the table" and this answers "what will the next send use". Reading the
    row directly is how a lookup fails for a reason the settings screen denies,
    which is the defect `google_books_api_key` was written to prevent and which
    every mail and Telegram setting can now reproduce.

    **Checked rather than left to discipline.** No key with an entry in
    `config._ENV_OVERRIDES` is read through a reader that cannot see the
    environment, anywhere in the backend, with no module exempted. Delete
    `tests/test_settings_store.py::TestAnOverriddenSettingIsReadWhereItIsPinned`
    and the next key to gain an override can be read off the table by the
    routine that uses it, with the settings screen reporting the environment's
    value and nothing red.

    **The check is narrower than the paragraph above it**, deliberately: a key
    no variable pins may still be read either way, which is why
    `notifications` reads the sender health record off the table and is right
    to. The rule is dormant until the override arrives, and that is the day it
    has to bite.

    **The settings screen is not the exception it sounds like.** A screen
    showing a value the next send will not use is the same defect at one
    remove, so every field the environment can pin is reported from here too,
    and `is_from_env` beside it is what lets the form disable an edit rather
    than offer one the write would refuse.

    **`get_int`, `get_locale` and `get_json` have no sibling here, and that is
    the rule holding rather than a gap in it.** Nothing they read is a value a
    deployment owns, and `config._ENV_OVERRIDES` is where what earns an entry is
    argued. The first key of theirs to earn one fails the guard above until the
    arm exists, which is the order the work has to happen in.
    """
    return config.env_override(key) or _opened(key, get_raw(db, key), state)


def bool_in_force(db: Session, key: SettingKey) -> bool:
    """`in_force`, parsed the way `get_bool` parses the stored value.

    One parser for both sources, so `MAIL_USE_TLS=off` in the environment and
    `off` in the table cannot mean different things.
    """
    return in_force(db, key).strip().lower() in _TRUE_VALUES


def is_from_env(key: SettingKey) -> bool:
    """Whether the deployment pinned this setting, so the app must not offer an edit.

    Reporting *where* a value comes from is not reporting the value, which is
    what lets this be true for a secret.
    """
    return bool(config.env_override(key))


def in_force_if_readable(db: Session, key: SettingKey, state: credentials.KeyState | None = None) -> str:
    """`in_force`, answering empty for a sealed secret the key cannot open.

    For a reader that degrades rather than refuses: the settings screen's
    previews, where `unreadable_secrets` says which to enter again, the Google
    Books key on the path that adds a book, and the LCP password, which leaves
    LCP unconfigured. A sender refuses instead, so it calls `in_force`.
    """
    try:
        return in_force(db, key, state)
    except UnreadableSecret:
        return ""


def google_books_api_key(db: Session, state: credentials.KeyState | None = None) -> str:
    """The key actually in force. See `in_force`; this name has its own callers.

    **Empty when the stored key cannot be opened, rather than raising**: this is
    read on the path that adds a book, and a key nobody can read is a source that
    is not ready, which is what `ready_sources` then answers. The settings screen
    is what says it has to be entered again.

    `state` is the request's resolved key: a sealed key opened without one is a
    keychain round trip on a desktop, on the member request path.
    """
    return in_force_if_readable(db, SettingKey.GOOGLE_BOOKS_API_KEY, state)


def _sources_with_a_credential(
    db: Session, state: credentials.KeyState | None = None
) -> set[CatalogueSource]:
    """Which sources whose credential is a login hold a readable one, from any level.

    **Over `sources.NEEDS_A_LOGIN`, the subject `catalogue_logins` resolves for**,
    so a source this admits to the plan is one whose login is resolved for its
    request. The store is read off the row by `targets.Target.credential_kind`;
    a source whose secret is a settings row is `_sources_with_a_key`'s.
    Written for the set rather than for its members, so a login source arriving
    on the roster costs this nothing.

    **Not "holds a sealed row", which is what this used to say.** `is_held` asks
    the whole ladder, so a source whose login this build ships answers true with
    nothing in `catalogue_credentials` at all. Reading the table here instead
    would report a stock install as unable to ask the one source it can.

    **Readable, not merely stored.** A credential written under a rotated key
    would otherwise report the source as ready and leave a member's search to
    discover otherwise.

    The key is resolved once for the whole loop rather than per source: see
    `credentials.KeyState`.
    """
    if not sources.NEEDS_A_LOGIN:
        return set()
    resolved = _resolved(state)
    return {
        source
        for source in sources.NEEDS_A_LOGIN
        if credentials.is_held(db, source.value, targets.SEEDED[source].base_url, resolved)
    }


def _key_in_force(
    db: Session, secret: targets.Secret, state: credentials.KeyState | None, *, switched_on: bool
) -> bool:
    """Whether the settings row key `secret` names is readable, and its section switched on if asked.

    **A `match` with an `assert_never` tail, as `metadata._bespoke_lookup` has**,
    so a second `Secret` member is a mypy error here as well as there. Naming
    Google Books in `ready_sources` instead let a second key source type check
    and never be ready. Each arm names its keys literally, so
    `TestAnOverriddenSettingIsReadWhereItIsPinned` can read them. A row whose
    credential is a key names a secret, by `targets.Target.credential_kind`, so
    `Secret.NONE` is refused.

    `switched_on` is `ready_sources`' question and not `source_credentials`'.
    The switch is read first, so a source switched off resolves no key.
    """
    match secret:
        case targets.Secret.GOOGLE_BOOKS_KEY:
            if switched_on and not get_bool(db, SettingKey.GOOGLE_BOOKS_ENABLED):
                return False
            return bool(google_books_api_key(db, state))
        case targets.Secret.NONE:
            raise ValueError("a source whose credential is a key names the secret it reads")
    assert_never(secret)


def _sources_with_a_key(
    db: Session, state: credentials.KeyState | None, *, switched_on: bool
) -> set[CatalogueSource]:
    """Which sources whose credential is a settings row key hold a readable one. See `_key_in_force`."""
    return {
        source
        for source in sources.NEEDS_A_KEY
        if targets.SEEDED[source].credential_kind is CredentialKind.API_KEY
        and _key_in_force(db, targets.SEEDED[source].secret, state, switched_on=switched_on)
    }


def source_credentials(db: Session) -> frozenset[CatalogueSource]:
    """The sources a credential is actually in force for.

    **A different question from `ready_sources`, and the difference is a real
    screen.** A library that has a Google Books key but has switched the Google
    Books card off has the credential and is not ready. Reporting only the
    conjunction told it to add a key it already had, which is exactly the
    sentence this feature exists to stop somebody hunting for.

    **In force, whoever supplied it**, which since 2026-09-07 includes a login
    this build ships because its catalogue publishes one. `credentials.is_held`
    is the one function that answers that, so this set does not have to know how
    many levels there are.
    """
    held = set(sources.DEFAULT_ORDER) - sources.NEEDS_A_KEY
    return frozenset(held | _sources_with_a_key(db, None, switched_on=False) | _sources_with_a_credential(db))


def ready_sources(db: Session, state: credentials.KeyState | None = None) -> frozenset[CatalogueSource]:
    """The sources whose prerequisites this deployment actually meets.

    Everything free and keyless is always ready. Google Books is ready only when
    its own section is switched on **and** a key is in force, from the
    environment or the table. Without both it cannot answer, and asking it
    anyway is what sent an ISBN to a third party with the feature switched off.
    """
    ready = set(sources.DEFAULT_ORDER) - sources.NEEDS_A_KEY
    return frozenset(
        ready | _sources_with_a_key(db, state, switched_on=True) | _sources_with_a_credential(db, state)
    )


def stored_catalogue_sources(db: Session) -> sources.Plan:
    """The provider list **as stored**, which is what the settings screen shows.

    The pair with `catalogue_sources` below is exactly `get_raw` and `in_force`,
    and for the same reason: a screen that hid a source because no key is
    configured would be a screen an admin cannot use, since they would switch it
    on and watch it come back off.

    Degrades rather than raising, like `get_int` and `get_locale`, and the reason
    is sharper here. The caller is on the path that adds a book, so a row a
    restore wrote would break scanning an ISBN rather than one screen.
    `sources.parse` answers with a full roster whatever it is given.
    """
    return sources.parse(get_json(db, SettingKey.CATALOGUE_SOURCES))


def catalogue_sources(db: Session, state: credentials.KeyState | None = None) -> sources.Plan:
    """Which catalogues this library **actually asks**, and in what order.

    **Every caller that reaches outward goes through here rather than
    `stored_catalogue_sources`**, which is the same rule `in_force` states for
    the settable values: this answers "what will the next lookup ask", and the
    other answers "what is in the table".

    **Resolved here and passed down**, never read from inside `metadata.py`.
    That module makes every outbound catalogue request and touches no database
    at all, and the argument that keeps it that way is the one the Google Books
    key already uses: the router resolves the setting and hands it over.

    **One row read and one `json.loads` per request that reaches a catalogue**,
    and that is accepted rather than cached. It is the same cost
    `google_books_api_key` already pays beside it on the same call sites, a
    populated row holds every source, and the alternative is a process local
    cache that has to be invalidated on write: a second source of truth for a
    value whose whole point is that turning a source off takes effect
    immediately. If this ever shows up in a measurement, the honest fix is to
    resolve it once per request rather than to remember it between them.
    """
    return sources.in_force(stored_catalogue_sources(db), ready_sources(db, state))


def sources_whose_door_carries_a_login() -> list[CatalogueSource]:
    """Which catalogues a login is resolved for, in a stable order.

    **`sources.NEEDS_A_LOGIN`, the subject `_sources_with_a_credential` admits to
    the plan over, so the plan and the logins cannot disagree about who needs
    one.** A source admitted there and skipped here would sit in the plan with no
    entry in `catalogue_logins` and be asked with no credential. Not filtered by
    `metadata.carries_a_credential`: `metadata.resolve` refuses, at boot, a LOGIN
    row whose door carries none, so the filter would drop nothing that booted.

    **One home, because two readers of it disagreeing silently is the gap above.**
    `catalogue_logins` resolves the logins and
    `catalogue_access._warn_about_any_source_asked_with_no_login` checks the plan
    against them.

    **Pure, and that is what keeps it cheap to ask twice.** It reads the seed table,
    takes no `Session`, and resolves no key, so asking it does not move the one
    resolution per request that
    `tests/test_settings_store.py::TestTheKeyIsResolvedOncePerRequest` holds.
    """
    return sorted(sources.NEEDS_A_LOGIN)


def catalogue_logins(
    db: Session, state: credentials.KeyState | None = None
) -> dict[CatalogueSource, credentials.Credential]:
    """The login each catalogue's request will carry, resolved before it is made.

    **Resolved here rather than in `metadata`, and that is the same rule the
    Google Books key follows.** `metadata` builds every outbound catalogue
    request and reaches no database; opening a sealed row there would put the
    ORM behind every request to every catalogue. So this answers "what will the
    next request send", which is `credentials.for_request`'s own question, and
    `catalogue_access._resolved_access` hands the answer over as an argument.

    **Over `sources_whose_door_carries_a_login`, the set `ready_sources` admits a
    login source from**, so a source in the plan on a held login is one this loop
    resolves for. Which rows those are is `targets.Target.credential_kind`, and
    `metadata.resolve` refuses one whose door would drop the login.

    **What is left of the gap is logged and not refused, deliberately.** `is_held`
    and `for_request` are two reads of the keychain, so a key rotated between them
    is a legitimate disagreement, and a raise here would turn a silent
    unauthenticated request into a 500 for a cause the caller cannot fix. What the
    warning buys is that the silent case stops being silent.

    **The warning lives in `catalogue_access._resolved_access` and not here**,
    because it needs the plan beside these logins and this function holds only the
    logins. Resolving the plan here to compare against would be a second resolution
    of the key on every request, which is the cost
    `TestTheKeyIsResolvedOncePerRequest` exists to hold at one.

    **The key is resolved once for the whole loop, never per source**, which is
    the rule `_sources_with_a_credential` above states over the same shape of
    loop. Resolving it reads every entry in `credentials.KEY_SOURCES`
    and runs a BIP-39 decode per phrase held, so it is a keychain round trip per
    source per lookup, on the path that adds a book, which is a member request
    rather than an admin visit. The size it was costing is on the issue.

    **The doors are collected before the key is touched, so a roster with none
    resolves nothing.** That was today's roster until the Biblioteca Nacional
    Argentina joined it, and the property is worth keeping stated because what
    it bounds has not changed: the cost is **one** resolution per request now
    that there is a door, and it stays one however many doors the roster grows,
    where the defect this replaced was one per source. An install that has
    stored no credential pays that one and **opens no envelope**, and so does
    one whose credentials are all pinned by the environment: neither a pinned
    credential nor a login this build ships reaches the store. What comes back
    is no longer empty, since `sources.SHIPS_A_CREDENTIAL` is not, and the two
    are worth keeping apart here because what this paragraph bounds is the
    resolution rather than the mapping.
    `tests/test_settings_store.py::TestTheKeyIsResolvedOncePerRequest` pins both
    ends.

    **It is not the only resolution on a lookup.** `ready_sources` above
    resolves the key as well, to answer whether a credentialled source can be
    asked at all, so a request that reaches a catalogue pays two. Both are an
    environment read, a file read and a BIP-39 decode with no key derivation
    function behind it; it is written down here rather than measured away
    because the thing to watch is the shape, one per request, not the constant.

    Written for the set rather than for its members because the next source to
    declare that capability is the reason this plumbing exists.
    """
    doors = sources_whose_door_carries_a_login()
    if not doors:
        return {}
    key = _resolved(state)
    resolved: dict[CatalogueSource, credentials.Credential] = {}
    for source in doors:
        login = credentials.for_request(db, source.value, targets.SEEDED[source].base_url, key)
        if login is not None:
            resolved[source] = login
    return resolved


def library_mode(db: Session) -> bool:
    """Whether the catalogue is presented to a **cataloguer** rather than a household.

    Call number, Classification and the record source in; ownership, lending
    willingness and reading status out. It publishes nothing, which is why it is
    a separate switch from the one below: an institution wanting the
    cataloguer's columns should not have to put its catalogue on the internet to
    get them.

    Which columns the table draws is a browser-local choice, remembered
    separately for each mode, so turning this on and off does not rearrange a
    household's catalogue. The sets and the reasoning are
    `frontend/src/lib/libraryColumns.ts`.

    **There is no "record status" column, and two derivations of one were
    refused.** Completeness, because a column invented so that a promise in
    prose comes true looks like data; and anything reading `is_private`,
    because `visible_to` keeps the reader's **own** private Books in the
    listing, so such a column would read true on exactly the rows that must not
    leave the house, in a mode one switch away from a public catalogue. What a
    cataloguer wants there is the record's source, `books.record_origin`, which
    `marc.py` writes as `040` where its agency can be cited. Do not reintroduce a
    derived stand-in for it.
    """
    return get_bool(db, SettingKey.LIBRARY_MODE)


def public_catalogue_is_published(db: Session) -> bool:
    """Whether a reader with no session may search and read item records.

    **Both rows, and the conjunction is enforced here rather than in the UI.**
    A publish switch left on while library mode is off has to be treated as
    off, or flipping library mode back off would leave a catalogue public with
    nothing on screen saying so. Disabling the control in the browser is not
    that guarantee: it is advice to one client.

    This is the single answer to "is anything served", and the public router is
    the only caller. Which **rows** a public reader may see is a different
    question and belongs to `Shelf.seen_by_the_public`; which **columns** is a
    third and belongs to `schemas/public.py`. Nothing here relaxes either: a
    Private Book stays private in every mode, and that rule is not this
    switch's to change.
    """
    return library_mode(db) and get_bool(db, SettingKey.PUBLIC_CATALOGUE_ENABLED)


def public_catalogue_may_be_indexed(db: Session) -> bool:
    """Whether a search engine is invited to crawl the published catalogue.

    Off by default and separately from publishing, because they are different
    decisions: a reading room's catalogue can be public without wanting to be
    the first result for every patron's name in it. False is what makes the
    public routes send `X-Robots-Tag: noindex`.

    Reads the publish state too, so an indexing row left on while nothing is
    published cannot invite a crawler to a catalogue that answers 404. The
    conjunction is the same shape as the one above and for the same reason.
    """
    return public_catalogue_is_published(db) and get_bool(db, SettingKey.PUBLIC_CATALOGUE_INDEXING_ENABLED)


def sru_is_served(db: Session) -> bool:
    """Whether the SRU server answers.

    Its own switch **and** the publish state, the same shape as
    `public_catalogue_may_be_indexed` and for the same reason: a switch that
    could turn the protocol on while nothing is published would be a way to
    publish the catalogue without saying so. `routers.sru` runs the public gate
    before asking this, so the conjunction is repeated there on purpose: this
    answer stays right for any caller that asks it alone.
    """
    return public_catalogue_is_published(db) and get_bool(db, SettingKey.SRU_SERVER_ENABLED)


def oai_is_served(db: Session) -> bool:
    """Whether the OAI-PMH provider answers: its own switch **and** the publish
    state, for the reason `sru_is_served` gives, **and** a contact address.
    Neither protocol's switch reads the other's, so turning one on cannot turn
    the other on.

    The address is refused empty at the write while the switch is on; it is
    read here too because a restore or a hand edit can store the pair without
    that write, and `Identify` must name an address."""
    return (
        public_catalogue_is_published(db)
        and get_bool(db, SettingKey.OAI_PROVIDER_ENABLED)
        and bool(get_raw(db, SettingKey.OAI_ADMIN_EMAIL).strip())
    )


def open_access_email(db: Session) -> str:
    """The contact address an open access lookup sends, or "" where none is set.

    Trimmed here, so a stored padding never reaches Unpaywall as a different
    address. Never logged and never in a response but the admin's settings.
    """
    return get_raw(db, SettingKey.OPEN_ACCESS_EMAIL).strip()


def link_resolver_url(db: Session) -> str:
    """The link resolver base address a book page links out to, or "" for none.

    **Checked again here, not only at the write**: a restore or a hand edit can
    store a `javascript:` address the write refuses, and the book page renders
    this as a link's target. One `openurl.is_resolver_base` refuses reads as no
    resolver.
    """
    address = get_raw(db, SettingKey.LINK_RESOLVER_URL).strip()
    return address if openurl.is_resolver_base(address) else ""


def harvest_repository(db: Session) -> str | None:
    """The repository address stored for the harvester, or None while it may not run.

    Library mode, the harvester's own switch **and** an address that is not
    blank, which a restore can store without passing the settings route. **The
    address is not validated here**: `harvester.configured_repository` applies
    `harvester.is_harvestable` to what this answers, because that rule reaches
    `fetch` and this layer sits below it.
    """
    if not (get_bool(db, SettingKey.LIBRARY_MODE) and get_bool(db, SettingKey.OAI_HARVEST_ENABLED)):
        return None
    return get_raw(db, SettingKey.OAI_HARVEST_BASE_URL).strip() or None


def oai_has_served(db: Session) -> bool:
    """Whether the OAI-PMH provider has ever answered a request."""
    return bool(get_raw(db, SettingKey.OAI_FIRST_SERVED))


def record_oai_service(db: Session) -> None:
    """Note the first request the OAI-PMH provider answers, once.

    Two first requests at once both find the row missing; the second insert
    then fails on the key and is dropped, since the first has recorded a moment
    a second earlier at most.
    """
    if oai_has_served(db):
        return
    try:
        set_value(db, SettingKey.OAI_FIRST_SERVED, datestamp_now().isoformat())
    except IntegrityError:
        db.rollback()


@dataclass(frozen=True)
class Beat:
    """One chore's last run on the ticker: when it ended, naive UTC, and whether it succeeded."""

    at: datetime
    ok: bool


def record_beat(db: Session, ticker: Ticker, at: datetime, *, ok: bool) -> None:
    """Record that `ticker`'s chore ran at `at`. The caller commits.

    **A failure is a beat too**: a chore that runs and fails every hour is a
    different fault from one that stopped running, and SYS3 tells them apart.
    """
    record = get_json(db, SettingKey.TICKER_HEARTBEAT)
    record[ticker.value] = {"at": at.isoformat(), "ok": ok}
    set_json(db, SettingKey.TICKER_HEARTBEAT, record)


def heartbeats(db: Session) -> dict[Ticker, Beat]:
    """Each chore's last recorded run. A chore that never ran is absent, and so
    is an entry a restore or a hand edit broke, by `get_json`'s degrade rule."""
    record = get_json(db, SettingKey.TICKER_HEARTBEAT)
    beats = (_beat_of(name, entry) for name, entry in record.items())
    return {ticker: beat for ticker, beat in beats if ticker is not None and beat is not None}


def _beat_of(name: str, entry: object) -> tuple[Ticker | None, Beat | None]:
    """One stored entry read back, or Nones where it does not parse."""
    if name not in Ticker or not isinstance(entry, dict):
        return None, None
    at, ok = entry.get("at"), entry.get("ok")
    if not (isinstance(at, str) and isinstance(ok, bool)):
        return None, None
    try:
        return Ticker(name), Beat(datetime.fromisoformat(at), ok)
    except ValueError:
        return None, None


@dataclass(frozen=True)
class Backups:
    """When an archive was last built, its size in bytes, and when one was last
    restored, each None where none was or the stored entry does not parse."""

    archived_at: datetime | None
    archive_bytes: int | None
    restored_at: datetime | None


def record_archive(db: Session, at: datetime, size: int) -> None:
    """Record that an archive of `size` bytes was built at `at`, and commit.

    **A database error is logged and rolled back, never raised**: the caller
    holds a built archive, and a raise here would answer the admin a 500 in
    place of the download for want of a statistic.
    """
    try:
        record = get_json(db, SettingKey.BACKUP_RECORD)
        record["archive"] = {"at": at.isoformat(), "bytes": size}
        set_json(db, SettingKey.BACKUP_RECORD, record)
    except SQLAlchemyError as error:
        db.rollback()
        # The type alone, as `seal_plaintext_secrets` logs it.
        logger.warning(
            "The backup record was not written: %s",
            type(error).__name__,
            extra=logs.event("backup.record_unwritten", error=type(error).__name__),
        )


def record_before_restore(db: Session) -> dict[str, Any]:
    """The backup record as it stands, for `restore_record` to keep over a restore.

    Read through a statement rather than `get_json`, whose `db.get` leaves the
    row in the session: the restore then deletes and inserts `settings` past
    the session, and a row it held would be written back over the archive's.
    """
    raw = db.scalar(select(Setting.value).where(Setting.key == SettingKey.BACKUP_RECORD.value))
    return _object_in(raw or DEFAULTS[SettingKey.BACKUP_RECORD])


def restore_record(db: Session, kept: dict[str, Any], at: datetime) -> None:
    """Write `kept`, the record as it stood before a restore, with the restore at `at`. Uncommitted.

    **The record before the restore, not the archive's**: the archive carries
    its settings as they stood when it was built, which never name that build
    and name no later one. Through statements, past the session, as the
    restore writes every table, and uncommitted, since it commits once
    (`backup._restore`).
    """
    record = {**kept, "restore": {"at": at.isoformat()}}
    key = SettingKey.BACKUP_RECORD.value
    db.execute(delete(Setting).where(Setting.key == key))
    db.execute(insert(Setting).values(key=key, value=json.dumps(record, sort_keys=True)))


def backups(db: Session) -> Backups:
    """The last archive and the last restore, by `get_json`'s degrade rule."""
    record = get_json(db, SettingKey.BACKUP_RECORD)
    archive = record.get("archive")
    return Backups(
        archived_at=_instant_in(archive),
        archive_bytes=_size_in(archive),
        restored_at=_instant_in(record.get("restore")),
    )


def _size_in(entry: object) -> int | None:
    """An entry's `bytes`, or None where it is missing or no count of bytes."""
    size = entry.get("bytes") if isinstance(entry, dict) else None
    return size if type(size) is int and size >= 0 else None


def _instant_in(entry: object) -> datetime | None:
    """An entry's `at`, or None where it is missing or does not parse."""
    at = entry.get("at") if isinstance(entry, dict) else None
    if not isinstance(at, str):
        return None
    try:
        return datetime.fromisoformat(at)
    except ValueError:
        return None


def availability_is_shown(db: Session) -> bool:
    """Whether a public record says if its book is on the shelf or on loan.

    Its own switch **and** the publish state, for `sru_is_served`'s reason: a
    switch that answered while nothing is published would be a way to publish
    something without saying so.
    """
    return public_catalogue_is_published(db) and get_bool(db, SettingKey.PUBLIC_AVAILABILITY_ENABLED)


def numbers_are_published(db: Session) -> bool:
    """Whether the public catalogue serves each closed year's totals (ticket 930).

    Its own switch **and** the publish state, for `availability_is_shown`'s reason.
    """
    return public_catalogue_is_published(db) and get_bool(db, SettingKey.PUBLIC_NUMBERS_ENABLED)


def new_arrivals_are_published(db: Session) -> bool:
    """Whether the public catalogue serves "new on the shelf" (ticket 883).

    Its own switch **and** the publish state, for `availability_is_shown`'s
    reason; the row defaults on, so the publish state is what keeps it off.
    """
    return public_catalogue_is_published(db) and get_bool(db, SettingKey.PUBLIC_NEW_ARRIVALS_ENABLED)


def accounts_are_open_to_outsiders(db: Session) -> bool:
    """Whether accounts here belong to people outside the household.

    The one switch that decides whether a new local account has to prove its
    address, and it means nothing else. Every candidate for reusing an existing
    signal was refused in turn on issue #104: the auth mode is about where
    credentials are checked, library mode is about cataloguing, the public
    catalogue switch is about readers rather than accounts, and gating on
    whether registration is open would admit every account that registered while
    it was open and never verified, the moment an admin closed signups.

    Read at the two doors that produce or accept a session, at account creation,
    and on the two settings responses that publish it, and nowhere else. It is
    deliberately not a second condition on any book query: an account it refuses
    holds no session at all, which is the property that makes the boundary check
    enough. See `docs/decisions.md`.
    """
    return get_bool(db, SettingKey.ACCOUNTS_OPEN_TO_OUTSIDERS)


def token_epoch(db: Session) -> str:
    """The value every access token is stamped with when it is issued."""
    return get_raw(db, SettingKey.TOKEN_EPOCH)


def bump_token_epoch(db: Session) -> str:
    """Invalidate every token issued so far.

    A restore replaces the users table wholesale, which means the id a live
    token names may afterwards belong to somebody else entirely: the token for
    user 3 comes back as a different person, with that person's books and, if
    the row happens to be an admin, their powers. Nothing in the token itself
    notices, because the id is still an id and the signature is still ours.

    Bumping this on restore ends every pre-restore session instead, which is
    the honest outcome: those sessions authenticated against a user table that
    no longer exists.

    A random value rather than a counter, because the settings table is itself
    part of the backup. A counter would be restored to an older number, and a
    token stamped with that number would start verifying again.
    """
    fresh = secrets.token_hex(8)
    set_value(db, SettingKey.TOKEN_EPOCH, fresh)
    return fresh


def headings_from_vocabulary(db: Session) -> bool:
    """Whether a book's heading field offers headings from the local vocabulary copies.

    **Its own switch and library mode**, the conjunction `public_catalogue_is_published`
    makes for the same reason: the row defaults on, so without library mode in
    it every household would be offered a cataloguer's field.

    **It filters what the field offers and refuses nothing.** A heading posted
    that no copy holds is written as any member's heading is, as
    `docs/decisions.md` records for #135; `routers.books.add_heading` says why.
    """
    return library_mode(db) and get_bool(db, SettingKey.HEADINGS_FROM_VOCABULARY)


def suggestions_are_taken(db: Session) -> bool:
    """Whether patrons may suggest a title to buy and staff read the suggestions (ticket 879).

    **Its own switch and library mode**, for `headings_from_vocabulary`'s
    reason: a household has no patrons to suggest anything.
    """
    return library_mode(db) and get_bool(db, SettingKey.PURCHASE_SUGGESTIONS_ENABLED)


def digest_inbox_line(db: Session) -> bool:
    """Whether the overdue digest names the desk's counts: asked for, and in library mode,
    which alone has a desk (owner, Q247). Here rather than in `notifications`, whose one
    reader of the mode is `sees_every_loan`."""
    return library_mode(db) and get_bool(db, SettingKey.DIGEST_INBOX_LINE_ENABLED)
