from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field, field_validator

import mailer
import openurl
from enums import (
    CatalogueSource,
    ClassificationScheme,
    CredentialKind,
    CredentialProvenance,
    Locale,
    OverdueNotifyReason,
    OverdueSender,
    RosterAction,
    Transport,
)
from models import HARVEST_BASE_URL_MAX
from schemas.common import MAX_ROW_ID, UtcDateTime
from targets import TIMEOUT_CEILING_SECONDS

#: The longest library web address an admin may store. A link carries it, the
#: join path and a code, and still fits a mail line a client will not break.
LIBRARY_WEB_ADDRESS_MAX = 200

#: How far apart two reminders for the same loan may be, in days. The floor is
#: 1 rather than 0: a zero would mean "resend on every tick", which is an hourly
#: repeat of the same list into the library's channel.
MIN_REMINDER_DAYS = 1
MAX_REMINDER_DAYS = 365

#: How many days ahead a patron is warned: a pickup about to lapse, a loan
#: about to fall due. The floor is 1 because a lead of none is no warning; the
#: ceiling is a month, past which a reminder reads as a second notice.
MIN_NOTICE_LEAD_DAYS = 1
MAX_NOTICE_LEAD_DAYS = 30

#: How many days after today a hold's pause may end (owner, Q270). The floor is
#: 1 because a cap of none refuses every pause; the ceiling is a year.
MIN_HOLD_PAUSE_DAYS = 1
MAX_HOLD_PAUSE_DAYS = 365

#: How many months without a loan or a sign in each stage of the patron
#: lifecycle waits for (ticket 875). A month is the shortest lapse a library
#: means; twenty years is past any registration.
MIN_LIFECYCLE_MONTHS = 1
MAX_LIFECYCLE_MONTHS = 240

#: How many hours a returned copy reads as being reshelved before it reads as
#: on the shelf (ticket 859). 0 turns the state off; the ceiling is a week,
#: past which a copy is lost on the cart rather than on its way back.
MAX_RESHELVING_HOURS = 168

#: The least timeout a library may give a seeded source, seconds. See
#: `SourceForkIn` for why it is not `targets.Target`'s exclusive zero.
TIMEOUT_FLOOR_SECONDS = 0.1

#: Long enough for a signed webhook URL with a token in its query string.
MAX_WEBHOOK_URL = 500
MAX_WEBHOOK_SECRET = 200

#: Bounds on the mail and Telegram fields.
#:
#: Every one of these is a settings row an admin types and a restore can write
#: through Core, so the bound is what stops a settings table row becoming a
#: multi-megabyte string the hourly ticker reads on every tick.
#:
#: `MAX_MAIL_RECIPIENT_LIST` bounds the **length of the field**, not how many
#: addresses are in it. `mailer.MAX_RECIPIENTS` is what caps the count, and the
#: two are separate because a 1000 character field of one very long address is a
#: different mistake from ten thousand short ones.
MAX_MAIL_HOST = 255
MAX_MAIL_ADDRESS = 320
MAX_MAIL_RECIPIENT_LIST = 1000
MAX_MAIL_PASSWORD = 200
MAX_MAIL_USERNAME = 320
#: Bounds on a catalogue source's credential.
#:
#: Sized like the mail pair beside them and for the same reason: both are typed
#: into a form and stored, so the bound is what stops a row becoming a
#: multi-megabyte string an outbound request reads.
MAX_CREDENTIAL_USERNAME = 320
MAX_CREDENTIAL_PASSWORD = 200

#: A 24 word BIP-39 phrase. The longest English word in the list is 8
#: characters, so 24 of them with separators cannot exceed 216; 400 leaves room
#: for the whitespace a paste brings with it and for nothing else.
MAX_RECOVERY_PHRASE = 400

#: A bot token is `<digits>:<35 characters>` today. 300 is room for Telegram
#: changing its mind without being room for anything else.
MAX_TELEGRAM_TOKEN = 300
MAX_TELEGRAM_CHAT = 64


#: The provider list can never be longer than the roster, because every entry
#: names one member of a closed enum. Stated as a bound on the request body all
#: the same: without it a payload repeating one source a million times is a
#: million objects validated before `sources.parse` gets to drop all but one.
MAX_CATALOGUE_SOURCES = len(CatalogueSource)


class CatalogueSourcePreference(BaseModel):
    """One row of the provider list, as a client sends it back.

    **Two fields, because they are the only two a household sets.** Everything
    else on `CatalogueSourceOut` is derived, and accepting a derived field back
    would be accepting a client's opinion about a rule the server owns.
    """

    source: CatalogueSource
    enabled: bool


class CatalogueSourceOut(BaseModel):
    """One catalogue, as the settings screen needs to draw it.

    **Only `source` and `enabled` are stored; every other field is derived**,
    and they are served rather than recomputed in the browser for the reason
    `public_catalogue_published` is: two places deciding one rule is how a
    screen comes to promise something the server does not do.

    `sources.describe` is the one place that decides them, and each field below
    says what it means rather than being enumerated here. This paragraph used to
    list them and was stale on two within a round, which is what a summary of
    five fields six lines above the five fields is for.
    """

    source: CatalogueSource
    #: Off means **not asked**, on every path in `metadata.py` that reaches this
    #: catalogue for a record. It is not a claim about every request the
    #: application makes: `covers.py` still asks Open Library and the DNB for a
    #: cover image, and `authority.py` asks three more hosts about an author.
    #: `backend/sources.py` states that boundary in full, and this sentence used
    #: to contradict it.
    enabled: bool
    #: Whether this source can answer an ISBN at all. False for the BnF and the
    #: Library of Congress, which answer title search only, so the screen can
    #: say that reordering them changes nothing about scanning a barcode.
    answers_lookup: bool
    answers_search: bool
    #: Whether the ordinary title search leaves this catalogue out for being too
    #: slow to answer inside its deadline, so a reader has to ask for it.
    #:
    #: **Not a second off switch, and the screen must not draw it as one.** A
    #: slow catalogue that is switched on is asked on every scan exactly as
    #: before, and left out of one path only. Off because it is slow rather than
    #: off because it is broken is the distinction the section exists to make, so
    #: this is rendered beside the status line rather than folded into it:
    #: `sources.SLOW_SEARCHES` is a subset of the search roster and so co-occurs
    #: with almost every value `statusOf` returns.
    slow: bool
    #: Whether it is one of the leading enabled sources asked together on every
    #: lookup. This is what "what does enabling cost" resolves to on the ISBN
    #: path: everything below the leading run is asked only after a miss.
    asked_first: bool
    #: Whether it needs a credential the household supplies. Two sources today,
    #: and they take different things: Google Books an API key, the Biblioteca
    #: Nacional Argentina a username and password.
    needs_a_key: bool
    #: Whether that credential is in force, from the environment, the table, or
    #: a login this build ships because the catalogue publishes it.
    #:
    #: **Sent beside `ready` rather than folded into it**, because they are two
    #: causes and a screen showing only the conjunction cannot tell them apart.
    #: A library with a key whose Google Books card is switched off was told to
    #: add a key it already had, which is the exact symptom this feature exists
    #: to stop somebody hunting for.
    has_key: bool
    #: Whether it **could** answer if asked, which is false only for a source
    #: needing a credential this deployment has not got: Google Books with no
    #: key stored and none in the environment, or a catalogue with no login. **The most likely single cause of
    #: "why is this not working"**, so it is a field rather than something a
    #: reader is left to infer from two other screens.
    #:
    #: Deliberately independent of `enabled`. A household switching Google Books
    #: on wants to be told there is no key at the moment it switches it on, and
    #: a field that went false only once the source was already enabled could
    #: not say so first. See `sources.describe`.
    ready: bool
    #: Which of the four levels supplies a login for this catalogue: the
    #: deployment pinned one, an admin entered one, this build ships one the
    #: library publishes about itself, or there is none.
    #:
    #: **Not the same field as `has_key`**, which answers the Google Books API
    #: key: that is this deployment's own secret in a query string, and this is
    #: an institution's account at somebody else's server.
    #:
    #: **One field rather than a flag per level**, because the levels are
    #: ordered and flags are not: `has_credential` and `credential_from_env`
    #: were two of the four answers spelled as two booleans, which is two
    #: chances for a screen to disagree with what the next request sends. An
    #: admin has to be able to read which login is in force, and this is the
    #: field that says so. Reporting *where* a credential comes from is not
    #: reporting the credential.
    #:
    #: `env` wins over everything and cannot be changed here, so the UI offers
    #: no edit rather than one the server would 409. `shipped` may be replaced
    #: by entering one, which is the property the owner's decision of
    #: 2026-09-07 requires; see `targets.ShippedCredential`.
    credential_provenance: CredentialProvenance = CredentialProvenance.NONE
    #: The username, masked. Enough to tell one account from another and
    #: nothing a browser could use, the rule every other secret here follows.
    #: Empty when none is held, and **also empty when one is held and cannot be
    #: read**, which is what `credential_unreadable` beside it says.
    credential_username_preview: str = ""
    #: True when a login is held and cannot be opened, for any reason: the key
    #: was rotated, is not configured, the keychain is locked, or a pinned
    #: variable is set to something that is not a credential.
    #:
    #: **It does not say which, deliberately.** It was called
    #: `credential_needs_reentry` and it meant "type this login in again", which
    #: is the right advice for exactly one of those causes. For the others the
    #: remedy is on the key and recovers every login at once, so the diagnosis
    #: lives on `CredentialKeyOut` where the remedy is.
    #:
    #: **A boolean rather than the envelope's key generation tag**, which is the
    #: other thing the server could send. The tag is derived from the key, and
    #: publishing key-derived material to every admin session buys nothing.
    #:
    #: **A second axis rather than a fifth provenance**, because a level can be
    #: in force and broken: a pinned variable set to nonsense reads `env` and
    #: unreadable at once, and the edit stays refused because the variable is
    #: still what the deployment says. Never true of `shipped`, which is a
    #: constant in this build.
    credential_unreadable: bool = False
    #: The ISBN registration groups this catalogue's collecting remit covers, as
    #: `978-960`, and empty for a catalogue with no remit to state.
    #:
    #: **Non empty is the third thing a row can be**, beside on and off: asked,
    #: at the position it holds, for some books and not others. Without it a
    #: national catalogue reads as switched on and answers nothing on nine
    #: scans in ten, which is the sharpest form of "why is this not working"
    #: this screen exists to remove. `sources.SERVES_GROUPS` decides it and
    #: carries the measurement.
    #:
    #: **The remit, not the filter, and a screen must not read it as the
    #: filter.** The remit is applied only to the sources asked one at a time, so
    #: a row can carry both `asked_first` and a populated `serves_groups`, and it
    #: is then asked about every ISBN. `asked_first` is the field that answers
    #: "is this filtered", and it has to be read first.
    serves_groups: list[str]
    #: How the catalogue is asked: SRU, Z39.50, or a JSON API of its own
    #: (`bespoke`). With the three fields below it, what a policy about which
    #: catalogues may receive readers' queries is written against; the address
    #: is not served, because it changes without the policy changing.
    protocol: Transport
    #: The SRU version, and empty on every other protocol.
    protocol_version: str
    #: The record schema or Z39.50 record syntax asked for, empty where none is
    #: named.
    record_schema: str
    #: Whether queries travel encrypted. False for plain HTTP and for Z39.50.
    encrypted: bool
    #: What the catalogue wants before it answers: nothing, this deployment's
    #: API key at a commercial service, or the institution's login.
    credential: CredentialKind
    #: The classification schemes this catalogue can supply. The screen warns
    #: before switching off the last enabled supplier of one.
    classification_schemes: list[ClassificationScheme]
    #: Whether this library runs the source on its own fork rather than as
    #: shipped. Always false outside library mode, where no fork is read.
    forked: bool = False
    #: The bound this build ships for one request, seconds; null where none is named.
    shipped_timeout: float | None = None
    #: The bound in force: the fork's, or the shipped one.
    timeout: float | None = None
    #: What one lookup to this source was measured to take at the ninetieth
    #: percentile, seconds; null where it was not measured.
    measured_p90: float | None = None


class SourceForkIn(BaseModel):
    """A library's own bound on one seeded source.

    **The timeout alone** (owner, Q214): `forks.EDITABLE` names the fields a fork
    may change, and this model carries no other. Any other key is ignored, and
    nothing it names can reach a request: the fork row has no column for it.

    Bounded within what `targets.Target` admits, so a refused value is a 422
    before anything is read. **The floor is a stated minimum rather than
    `Target`'s exclusive zero**: the committed schema states inclusive bounds
    only, which is what every reader of it in the frontend models, and a
    timeout under a tenth of a second answers nothing.
    """

    timeout_seconds: float = Field(ge=TIMEOUT_FLOOR_SECONDS, le=TIMEOUT_CEILING_SECONDS, allow_inf_nan=False)


class CatalogueRosterEventOut(BaseModel):
    """One change to this library's catalogue configuration, as the history panel draws it.

    `before` and `after` are the changed fields on each side, null where there
    was none, and also null where a restored row holds something that is not a
    JSON object. `action` is null for an action a newer build recorded.
    """

    id: int
    changed_at: UtcDateTime
    actor_name: str
    action: RosterAction | None
    #: A source key, a registry value or a typed key; null for a list action.
    subject: str | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None


class LoginImageOut(BaseModel):
    """Where the login background lives, as a path under the /covers mount."""

    url: str


class FeatureFlagsOut(BaseModel):
    """What the frontend needs in order to decide what to render.

    Readable by anyone, deliberately: the login page is localised, so the
    default language has to be known before a token exists. It carries no
    secrets and nothing about the catalogue.

    **Two of these are read before a token exists and four are not.** The
    other four are read behind a session and are here because the shell takes
    one query for every flag it renders, and because a member holds no admin
    token to read `SettingsOut` with. So the test a field passes is that
    something reads it, never that nothing else could serve it, and each says
    below what it tells a caller holding nothing.

    **Every field here has a reader in the client, and one with none is
    refused.** An unread field on the one endpoint a stranger can call is
    disclosure with nothing on the other end of it. Two guards hold it, because
    neither is enough alone: `frontend/tests/houseRules.test.ts`, "every feature
    flag has a reader", derives the readers and carries what it cannot see, and
    `tests/routers/test_settings.py::TestFeatureFlags` pins what the route
    actually sends, which no regeneration can talk out of.
    """

    #: Whether the lookup will actually work: the toggle is on AND a key is
    #: stored. Not a secret: any member could learn the same thing by pressing
    #: that button once.
    #:
    #: **The conjunction, and the raw toggle is not published beside it.** The
    #: pair let a caller with no token read `enabled and not ready`, which says
    #: the toggle is on and no key is stored, and is strictly more than this
    #: field alone says. Nothing in the client asks the toggle, and it lives on
    #: `SettingsOut`, behind an admin token, which is where the screen that
    #: edits it reads it.
    google_books_ready: bool = False
    #: Whether a book page offers a Goodreads lookup link. Read behind a
    #: session, at `pages/BookDetail/BookDetail.tsx`, and one of the three that
    #: is: a member cannot read `SettingsOut`, so there is no other endpoint
    #: this answer could come from.
    #:
    #: What it tells a caller with no token is that this library offers links
    #: to Goodreads. That is a preference about an outbound link: it names no
    #: book, no member and no catalogue, and nothing else on this model
    #: sharpens it.
    goodreads_lookup_enabled: bool
    #: The language a browser falls back to when its own is not one this app
    #: speaks. **The field this endpoint is public for**: the login page is
    #: localised, so it has to be readable before a token exists.
    #:
    #: It tells a caller with no token which language this library chose, and
    #: the login page is drawn in that language, so asking for the page
    #: discloses the same thing.
    default_locale: Locale

    # ── Library mode ─────────────────────────────────────────────────────
    #: Whether this Library is running as a small archive rather than a
    #: household.
    #:
    #: **It was deliberately absent for a round**, because it had no reader, and
    #: an unread field on the one endpoint a stranger can call is disclosure
    #: with nothing on the other end of it. The note left here said it cost one
    #: line to add back beside its first consumer. MARC import and export is
    #: that consumer: the export menu offers MARCXML only in library mode, and
    #: the MARC import section appears only there, so a client with no session
    #: to read `GET /api/settings` from still has to be told.
    #:
    #: **The raw switch, not a conjunction**, unlike the field below it. There
    #: is nothing to conjoin: the server gates every MARC route on this row
    #: alone, so a client reading it gets exactly the answer the routes give.
    #: Three of them: the MARCXML arm of `GET /api/books/export` is one, and it
    #: is the route the client reading this field is deciding a menu item for.
    #:
    #: What it discloses to a caller with no token is one boolean of deployment
    #: posture: this deployment is run as a library. It says nothing about the
    #: catalogue, and **it is not the same disclosure as the field below it**,
    #: which was the first justification written here and is measurably wrong:
    #: with library mode on and nothing published the response reads
    #: `library_mode: true, public_catalogue_published: false`, so this is
    #: strictly the wider of the two in that state. It is published because a
    #: client with no admin session cannot otherwise tell whether to offer a
    #: MARC control the server will answer 403 to.
    library_mode: bool = False

    # ── The public catalogue ─────────────────────────────────────────────
    #:
    #: Whether a reader with no account may search and read item records.
    #:
    #: **The conjunction, not the raw switch.** It is false whenever library
    #: mode is off, however the publish row reads, which is the same answer
    #: `settings_store.public_catalogue_is_published` gives the routes. Two
    #: places reading one row and disagreeing about what it means is how a UI
    #: comes to promise something the server refuses.
    #:
    #: Readable without a session, like everything else on this model, and it
    #: has to be: it is what tells a browser holding no token whether there is
    #: a public catalogue to show. It discloses nothing a request to
    #: `/api/public/books` would not.
    public_catalogue_published: bool = False
    #: Whether the published catalogue says if a title is on the shelf:
    #: `settings_store.availability_is_shown`, the answer the availability
    #: route and the listing's `copy_in` give. False while nothing is
    #: published. A stranger learns no more than asking one record's
    #: availability tells them; the catalogue reads it to offer an available
    #: now filter only where the listing would answer it.
    public_availability_shown: bool = False
    #: Whether the published catalogue serves each closed year's totals:
    #: `settings_store.numbers_are_published`, the answer the numbers routes
    #: give. False while nothing is published.
    public_numbers_shown: bool = False
    #: Whether the published catalogue serves "new on the shelf":
    #: `settings_store.new_arrivals_are_published`, the answer its route gives.
    #: False while nothing is published.
    public_new_arrivals_shown: bool = False

    # ── Patron accounts ──────────────────────────────────────────────────
    #: Whether a patron may hold an account here: library mode, HTTPS and not
    #: proxy auth, `patron_access.offered`, the answer every patron route gives.
    #: Read behind a session by the desk, which draws no Account box and no
    #: invite where the server would answer 404.
    #:
    #: It discloses nothing new to a caller with no token: library mode is
    #: above, the auth mode is on `/auth/config`, the caller knows its own
    #: scheme, and `POST /api/patron/join` answers 404 only when this is false.
    patron_accounts_offered: bool = False
    #: Whether a signed in patron may suggest a title to buy and staff read the
    #: suggestions: `settings_store.suggestions_are_taken`, the answer every
    #: suggestion route gives. Read behind a session, by the patron's page and
    #: the Maintain page. What it tells a caller with no token is that this
    #: library takes suggestions, a service a library announces anyway.
    purchase_suggestions_taken: bool = False


class SettingsOut(BaseModel):
    """The admin view. The API key is masked, never returned in full."""

    google_books_enabled: bool
    # Masked: enough to see a key is present and tell one from another, and
    # nothing a browser could use. `has_google_books_api_key` is what the UI
    # keys off, because a masked string is not a truth value.
    google_books_api_key_preview: str
    has_google_books_api_key: bool
    # True when the deployment supplied the key through the environment. It then
    # wins over anything stored and cannot be changed here, so the UI disables
    # the field rather than offering an edit that would be refused. Reporting
    # *where* a secret comes from is not reporting the secret.
    google_books_api_key_from_env: bool = False
    goodreads_lookup_enabled: bool
    default_locale: Locale

    # ── Catalogue sources ────────────────────────────────────
    #: The whole roster, always, in the order this library asks them, whether or
    #: not each is on. **Never only the enabled ones**: the screen has to draw a
    #: switched off source in order to offer switching it back on, and a list
    #: that omitted them would make "off" and "not in this build" the same
    #: thing on screen.
    #:
    #: Empty only if `sources.DEFAULT_ORDER` is, which it is not. It is a list
    #: rather than a map because the order is the point.
    catalogue_sources: list[CatalogueSourceOut] = Field(default_factory=list)
    #: False once the order or switches differ from the shipped list, or any
    #: source is forked: the measured ordering rules then no longer describe
    #: this list, and the screen says so. `sources.is_measured` decides it.
    catalogue_sources_measured: bool = True

    # ── Overdue reminders ────────────────────────────────────────────────
    overdue_webhook_enabled: bool = False
    #: Returned in full, unlike the secret beside it. It is a destination the
    #: admin typed and has to be able to check; a masked URL cannot be
    #: proofread, and the whole point of the field is spotting a wrong one.
    #: An admin who can read this is an admin who can change it.
    overdue_webhook_url: str = ""
    #: Masked, like the Google key, for the same reason: the browser has no use
    #: for the signing secret and every reason not to hold it.
    overdue_webhook_secret_preview: str = ""
    has_overdue_webhook_secret: bool = False
    overdue_reminder_days: int = Field(default=7, ge=MIN_REMINDER_DAYS, le=MAX_REMINDER_DAYS)

    # ── Mail ─────────────────────────────────────────────────────────────
    #: Every one of these reports the value **in force**, the environment's
    #: where it supplied one, for the reason the Google key's preview does: a
    #: screen showing a value the next send will not use is worse than one
    #: showing nothing. `mail_from_env` names which fields that applies to, so
    #: the UI disables them rather than offering an edit the server would 409.
    #: Reporting *where* a value comes from is not reporting the value, which is
    #: why that list is safe to serve beside a masked secret.
    overdue_mail_enabled: bool = False
    overdue_mail_to: str = ""
    mail_server: str = ""
    mail_port: str = ""
    mail_username: str = ""
    #: Masked, like every other secret here. `has_mail_password` is what the UI
    #: keys off, because a masked string is not a truth value.
    mail_password_preview: str = ""
    has_mail_password: bool = False
    mail_use_tls: bool = False
    mail_use_ssl: bool = False
    mail_default_sender: str = ""
    #: Which of the seven mail settings this deployment pinned. A list rather
    #: than one flag per field: the fields are uniform, and seven booleans is
    #: seven chances for one to be forgotten when an eighth arrives.
    mail_from_env: list[str] = Field(default_factory=list)

    # ── Telegram ─────────────────────────────────────────────────────────
    #: No host field, and its absence is the control rather than an omission.
    #: See `notifications.TELEGRAM_API`.
    overdue_telegram_enabled: bool = False
    telegram_bot_token_preview: str = ""
    has_telegram_bot_token: bool = False
    telegram_bot_token_from_env: bool = False
    #: In full: it is a destination an admin typed and has to be able to
    #: proofread, the same asymmetry the webhook URL has against its secret.
    telegram_chat_id: str = ""
    telegram_chat_id_from_env: bool = False

    # ── Readium LCP ──────────────────────────────────────────────────────
    #: Masked, so the walk over `SECRET_KEYS` holds it to what it holds every
    #: secret to. The card itself is `GET /api/lcp/settings`.
    lcp_password_preview: str = ""

    # ── OpenAthens ───────────────────────────────────────────────────────
    #: Masked, for the reason the LCP password is. The card itself is
    #: `GET /api/openathens/settings`, which sends neither.
    openathens_api_key_preview: str = ""
    openathens_pseudonym_key_preview: str = ""

    # ── In app ───────────────────────────────────────────────────────────
    #: One field, because the channel is the app: no destination, no
    #: credential, nothing to pin from the environment. **Defaults to true**,
    #: unlike the three above it, which start silent because they send
    #: catalogue content somewhere outside this app.
    overdue_in_app_enabled: bool = True

    # ── The patron's own notice ──────────────────────────────────────────
    #: One mail per patron about their own overdue loans, private Books
    #: included, to the address on their record, over the mail server above.
    #: Off by default, and turned on once by the first switch of library mode
    #: on, with `overdue_mail_enabled` beside it.
    overdue_patron_mail_enabled: bool = False
    #: One mail to a patron when a copy put aside for them is ready at the
    #: desk, naming it, private Books included, and the last day to collect it.
    #: Off by default, and library mode leaves it off. The same switch sends
    #: the lapsing mail, `pickup_lapsing_lead_days` before a ready copy lapses.
    pickup_patron_mail_enabled: bool = False
    pickup_lapsing_lead_days: int = Field(default=1, ge=MIN_NOTICE_LEAD_DAYS, le=MAX_NOTICE_LEAD_DAYS)
    #: One mail to a patron `due_soon_days` before a loan falls due, naming it,
    #: private Books included, never for a reading room loan. Off by default,
    #: and library mode leaves it off.
    due_soon_patron_mail_enabled: bool = False
    due_soon_days: int = Field(default=3, ge=MIN_NOTICE_LEAD_DAYS, le=MAX_NOTICE_LEAD_DAYS)
    #: One mail to a patron as their registration nears its end, from
    #: `fees.CARD_FEE_DUE_DAYS` before it (ticket 877). Off by default, and
    #: library mode leaves it off.
    expiry_patron_mail_enabled: bool = False
    #: The most days after today a hold's pause may end; a longer pause is
    #: refused with 422 at the patron's door and the admin's (owner, Q270).
    hold_pause_max_days: int = Field(default=90, ge=MIN_HOLD_PAUSE_DAYS, le=MAX_HOLD_PAUSE_DAYS)
    #: How many hours a returned copy reads as being reshelved at the desk
    #: before it reads as on the shelf (ticket 859): Koha's shelving cart,
    #: Evergreen's Reshelving. 0, the default, turns the state off.
    reshelving_hours: int = Field(default=0, ge=0, le=MAX_RESHELVING_HOURS)
    #: In library mode, a line in the overdue digest saying how many pickups
    #: are to fetch and how many holds are to fill, whenever either is above
    #: zero, and the same line sent alone on the hourly tick when the counts
    #: change: counts only, never a title. Off by default (owner, Q247, Q287).
    digest_inbox_line_enabled: bool = False

    #: The secrets sealed under a key this deployment cannot open, by setting
    #: name: `google_books_api_key`, `overdue_webhook_secret`, `mail_password`
    #: or `telegram_bot_token`. Each has to be entered again; until then its
    #: preview is empty, a sender refuses rather than sending without it, and
    #: Google Books reads as not ready.
    unreadable_secrets: list[str] = Field(default_factory=list)

    # ── Library mode and the public catalogue ────────────────────────────
    #: The two switches **as stored**, not as they take effect. This model is
    #: the admin's view of the settings table, and a screen that showed
    #: `public_catalogue_enabled` as false because library mode happens to be
    #: off would be a screen an admin cannot use: they would turn it on twice
    #: and see it come back off. `public_catalogue_published` beside them is
    #: the conjunction, which is what actually decides whether anything is
    #: served, and is the value the confirmation and the banner read.
    library_mode: bool = False
    #: True while nobody has chosen household or library: no `library_mode` row
    #: is stored (`settings_store.unchosen`). The shell then draws the first run
    #: screen for an admin, and the screen's Done writes `library_mode` either
    #: way, which clears it. **Here and not on `FeatureFlagsOut`**, which
    #: anybody may read: a caller with no session would be told "fresh install,
    #: register now".
    setup_pending: bool = False
    public_catalogue_enabled: bool = False
    public_catalogue_indexing_enabled: bool = False
    #: `library_mode and public_catalogue_enabled`, computed on the server so
    #: the browser cannot get the rule wrong. See `FeatureFlagsOut`.
    public_catalogue_published: bool = False
    #: Whether the SRU server may answer, as stored. Like the two above it, the
    #: route also needs the catalogue published, so with
    #: `public_catalogue_published` false this is intent and nothing is served.
    sru_server_enabled: bool = False
    #: Whether the OAI-PMH provider may answer, as stored. Intent like the SRU
    #: switch above: nothing is served while `public_catalogue_published` is false.
    oai_provider_enabled: bool = False
    #: The repository contact address OAI-PMH's `Identify` serves, as stored. The
    #: switch above cannot be stored on while it is empty.
    oai_admin_email: str = ""
    #: The OAI-PMH harvester's switch and its repository address, as stored. The
    #: switch cannot be stored on while the address is empty, and the harvester
    #: runs only in library mode: `settings_store.harvest_repository`.
    oai_harvest_enabled: bool = False
    oai_harvest_base_url: str = ""
    #: The library's own web address, as stored: what a patron's invite mail
    #: builds its link from. Empty means the mail carries the code alone.
    library_web_address: str = ""
    #: The contact address open access lookups send Unpaywall and Crossref, as
    #: stored. Empty means Unpaywall is not asked.
    open_access_email: str = ""
    #: The OpenURL link resolver a book page links out to, as stored. Empty
    #: means a book page offers no library link.
    link_resolver_url: str = ""
    #: Whether a public record says if its book is on the shelf or on loan, as
    #: stored. Like the SRU switch, it also needs the catalogue published.
    public_availability_enabled: bool = False
    #: Whether the public catalogue shows each closed year's totals, as stored.
    #: It also needs the catalogue published.
    public_numbers_enabled: bool = False
    #: Whether the public catalogue lists its newest titles, as stored. On until
    #: an admin turns it off (owner, Q385); it also needs the catalogue published.
    public_new_arrivals_enabled: bool = True
    #: Whether Home lists a record set's licensed Books without the `licensed`
    #: ownership filter. Off until an admin turns it on (owner, Q383).
    home_lists_record_sets: bool = False
    #: Whether a library card prints the patron's registration end date, when
    #: their record has one. Off until an admin turns it on (owner, Q57).
    card_shows_valid_until: bool = False
    #: Whether a copy given its accession number queues a spine and an item
    #: label to the print queue. Off until an admin turns it on (owner, Q128).
    print_labels_at_accession: bool = False
    #: Whether a card number issued, at registration or as a replacement,
    #: queues a library card. Off until an admin turns it on (owner, Q128).
    print_card_at_issue: bool = False
    #: Whether the patron overdue notice queues a printed notice for a patron
    #: with no usable email address (ticket 876). Off until an admin turns it on.
    print_overdue_notices: bool = False

    #: Whether accounts here belong to people outside the household.
    #:
    #: **Its own row and derived from nothing**, which is the whole of the
    #: decision on issue #104: the auth mode is about where credentials are
    #: checked, library mode is about cataloguing, and the switch above it is
    #: about readers rather than accounts. It sits in this response beside them
    #: because they are all deployment posture, and it means none of what they
    #: mean.
    #:
    #: On, a new local account must confirm its address before it may sign in.
    #: `/auth/config` publishes the same fact to the login page, which needs it
    #: before anybody holds a token.
    accounts_open_to_outsiders: bool = False

    #: Whether an admin has put away the library page's offer of a local
    #: vocabulary copy, for the whole installation. The offer also ends once
    #: any copy is loaded, which the vocabularies list says, not this.
    vocabulary_offer_dismissed: bool = False

    #: Whether a book's heading field offers headings from the local vocabulary
    #: copies. **The stored row, not the one in force**, as `library_mode` is:
    #: it is read with library mode (`settings_store.headings_from_vocabulary`),
    #: and an admin has to see what they set.
    headings_from_vocabulary: bool = True

    #: Whether patrons may suggest a title to buy (ticket 879). **The stored
    #: row, not the one in force**, as `headings_from_vocabulary` is.
    purchase_suggestions_enabled: bool = False

    #: The patron lifecycle (ticket 875, owner Q400): whether a lapsed patron
    #: is locked, anonymised and deleted, and after how many months with no
    #: loan or sign in. **The stored row**, as `purchase_suggestions_enabled`
    #: is; it runs only in library mode (`lifecycle.periods`).
    patron_lifecycle_enabled: bool = False
    patron_lock_months: int = Field(default=24, ge=MIN_LIFECYCLE_MONTHS, le=MAX_LIFECYCLE_MONTHS)
    patron_anonymise_months: int = Field(default=30, ge=MIN_LIFECYCLE_MONTHS, le=MAX_LIFECYCLE_MONTHS)
    patron_delete_months: int = Field(default=36, ge=MIN_LIFECYCLE_MONTHS, le=MAX_LIFECYCLE_MONTHS)


class SourceCredentialIn(BaseModel):
    """A username and a password for one catalogue, on their way to being sealed.

    **No `source` field**: the source is the path, so a body cannot name a row
    other than the one the route resolved and checked.

    A colon in the username is refused rather than accepted and mangled. RFC
    7617 forbids one in a Basic user-id, and the sealed pair uses the same
    separator, so accepting one would store a credential that comes back
    different from the one that was typed.
    """

    username: str = Field(min_length=1, max_length=MAX_CREDENTIAL_USERNAME)
    password: str = Field(min_length=1, max_length=MAX_CREDENTIAL_PASSWORD)

    @field_validator("username")
    @classmethod
    def _no_colon(cls, value: str) -> str:
        if ":" in value:
            raise ValueError("A username may not contain a colon.")
        return value


class CredentialKeyOut(BaseModel):
    """What this deployment can say about its encryption key, and never the key.

    Every field here is *about* the key. Reporting where a value comes from is
    not reporting the value, which is the rule `mail_from_env` already runs on,
    and it is what lets this be served beside a screen that holds secrets.
    """

    #: Whether a key is in force at all. False means credentials cannot be
    #: stored and any already stored cannot be read.
    configured: bool = False
    #: Which of the three sources it came from, as a token: `env`, `keychain`
    #: or `file`. Empty when none.
    #:
    #: **A token rather than a sentence**, because the screen puts it inside a
    #: translated line. Server prose interpolated into a German string produced
    #: "Ein Schlüssel liegt vor, verwahrt in this machine's keychain", which
    #: compiles and is still wrong; each catalogue carries the three phrases.
    location: str = ""
    #: Whether this machine has somewhere to keep a key it made, so the screen
    #: knows whether to offer to make one.
    #:
    #: False where there is no keychain **and** the key file's directory cannot
    #: be written. It was unconditionally true, because the file source was
    #: built without an availability test, so a read only data directory turned
    #: a refusal naming the problem into an unhandled `OSError` and a 500.
    can_generate: bool = False
    #: A configuration problem stated for a person to fix: two sources holding
    #: different keys, a phrase that failed its checksum, a locked keychain.
    #: Empty when there is none. **Never contains a phrase or any part of one**,
    #: which is why `credentials` refuses by position rather than by word.
    problem: str = ""
    #: Which stored logins cannot be opened as things stand, by source.
    #:
    #: Non-empty beside `configured: false` means the key is missing and the
    #: phrase will bring them all back; non-empty beside `configured: true`
    #: means this key is not the one that wrote them.
    #:
    #: **The sources rather than a count, and read off the table rather than
    #: the roster.** A count beside a list is the same fact twice. Reading the
    #: roster is worse than that: `catalogue_credentials` carries no foreign
    #: key, so a restored archive can hold a login for a catalogue this build
    #: dropped, and a screen counting the ten roster rows told a person there
    #: was nothing to remove while the server refused to make a key until they
    #: removed it.
    unreadable_sources: list[str] = Field(default_factory=list)
    #: Which of the app's own sealed settings secrets cannot be opened as things
    #: stand, by setting name, read off the table the way `unreadable_sources` is.
    unreadable_settings: list[str] = Field(default_factory=list)


class RecoveryPhraseOut(BaseModel):
    """The key itself, as words, returned exactly once.

    **This is the one response body in this application that carries a secret,
    and the exception is bounded by the route rather than by a promise.**
    `POST /api/settings/credential-key` refuses when a key already exists, so
    there is no call that renders a key in being: "shown once" is a property of
    the server, not something the browser is trusted to honour. Every other
    surface reports *about* the key.

    The phrase is the key. It is never logged, never in a diagnostic, and the
    only other route that mentions one takes it as input.
    """

    phrase: str


class RecoveryPhraseIn(BaseModel):
    """A key typed back in, on a new machine or after it was lost.

    Whitespace and case are the caller's problem to get wrong and this
    application's to absorb: `credentials.normalise_phrase` NFKD-normalises,
    lowercases and re-joins, because the encoder rejects an uppercase phrase
    outright and a person pasting from a document that capitalised the first
    word has not made a mistake.
    """

    phrase: str = Field(min_length=1, max_length=MAX_RECOVERY_PHRASE)


class SettingsUpdate(BaseModel):
    """A partial update. Every field is optional; absent means "leave alone".

    That matters for the API key: a form that always submitted every field
    would blank the key whenever an admin toggled something else, since the
    browser never received the real value to send back.
    """

    google_books_enabled: bool | None = None
    # An empty string clears the key deliberately. `None` leaves it untouched.
    google_books_api_key: str | None = Field(default=None, max_length=200)
    goodreads_lookup_enabled: bool | None = None
    default_locale: Locale | None = None

    #: The provider list, sent whole rather than patched.
    #:
    #: **A partial list is accepted and completed rather than refused**, by the
    #: same `sources.parse` a stored row goes through: anything it does not name
    #: is appended in the default order and enabled. One door for both, so a
    #: payload and a restore cannot disagree about what an unmentioned source
    #: means. A repeat is dropped, and a name this build does not know is
    #: dropped rather than 422ing, because a client one release ahead is not a
    #: bad request.
    #:
    #: Bounded because a request body is bounded, not because the roster is:
    #: see `MAX_CATALOGUE_SOURCES`.
    catalogue_sources: list[CatalogueSourcePreference] | None = Field(
        default=None, max_length=MAX_CATALOGUE_SOURCES
    )

    overdue_webhook_enabled: bool | None = None
    #: An empty string clears the destination. `None` leaves it untouched.
    overdue_webhook_url: str | None = Field(default=None, max_length=MAX_WEBHOOK_URL)
    #: Write only, like the Google key: the browser never received the stored
    #: value, so an absent field has to mean "leave alone" or every unrelated
    #: toggle would blank the secret.
    overdue_webhook_secret: str | None = Field(default=None, max_length=MAX_WEBHOOK_SECRET)
    overdue_reminder_days: int | None = Field(default=None, ge=MIN_REMINDER_DAYS, le=MAX_REMINDER_DAYS)

    overdue_mail_enabled: bool | None = None
    overdue_mail_to: str | None = Field(default=None, max_length=MAX_MAIL_RECIPIENT_LIST)
    mail_server: str | None = Field(default=None, max_length=MAX_MAIL_HOST)
    #: A string, not an `int`, so an empty field clears it back to the default
    #: the way every other text setting here does. `mailer.checked_config`
    #: refuses anything that is not a port before a socket is opened.
    mail_port: str | None = Field(default=None, max_length=5)
    mail_username: str | None = Field(default=None, max_length=MAX_MAIL_USERNAME)
    #: Write only, like the webhook secret: the browser never received the
    #: stored value, so an absent field has to mean "leave alone" or every
    #: unrelated toggle would blank it.
    mail_password: str | None = Field(default=None, max_length=MAX_MAIL_PASSWORD)
    mail_use_tls: bool | None = None
    mail_use_ssl: bool | None = None
    mail_default_sender: str | None = Field(default=None, max_length=MAX_MAIL_ADDRESS)

    overdue_telegram_enabled: bool | None = None
    #: Write only. It is a credential, and Telegram puts it in the URL path.
    telegram_bot_token: str | None = Field(default=None, max_length=MAX_TELEGRAM_TOKEN)
    telegram_chat_id: str | None = Field(default=None, max_length=MAX_TELEGRAM_CHAT)

    overdue_in_app_enabled: bool | None = None

    #: The patron's own overdue notice. See `SettingsOut`.
    overdue_patron_mail_enabled: bool | None = None
    #: The patron's ready and lapsing notices. See `SettingsOut`.
    pickup_patron_mail_enabled: bool | None = None
    pickup_lapsing_lead_days: int | None = Field(
        default=None, ge=MIN_NOTICE_LEAD_DAYS, le=MAX_NOTICE_LEAD_DAYS
    )
    #: The patron's due soon notice. See `SettingsOut`.
    due_soon_patron_mail_enabled: bool | None = None
    due_soon_days: int | None = Field(default=None, ge=MIN_NOTICE_LEAD_DAYS, le=MAX_NOTICE_LEAD_DAYS)
    #: The patron's expiry notice. See `SettingsOut`.
    expiry_patron_mail_enabled: bool | None = None
    #: The cap on a hold's pause. See `SettingsOut`.
    hold_pause_max_days: int | None = Field(default=None, ge=MIN_HOLD_PAUSE_DAYS, le=MAX_HOLD_PAUSE_DAYS)
    #: The reshelving time. See `SettingsOut`.
    reshelving_hours: int | None = Field(default=None, ge=0, le=MAX_RESHELVING_HOURS)
    #: The digest's inbox line. See `SettingsOut`.
    digest_inbox_line_enabled: bool | None = None

    #: Library mode, the publish switch and whether a crawler is invited.
    #:
    #: Three separate fields, and none of them refuses the other: an admin may
    #: store `public_catalogue_enabled` while library mode is off, and the
    #: catalogue stays unpublished because
    #: `settings_store.public_catalogue_is_published` reads both. Refusing the
    #: write instead would make the order the two toggles are saved in matter,
    #: and would lose an admin's stated intent the moment they turned library
    #: mode off to look at something.
    library_mode: bool | None = None
    public_catalogue_enabled: bool | None = None
    public_catalogue_indexing_enabled: bool | None = None
    #: The SRU server's own switch. Stored whatever the publish state, for the
    #: reason the three above are: the route reads it with the publish state.
    sru_server_enabled: bool | None = None
    #: The OAI-PMH provider's own switch, stored whatever the publish state for
    #: the reason the SRU switch is.
    oai_provider_enabled: bool | None = None
    #: The repository contact address `Identify` serves. Published to anyone who
    #: can reach the provider, so a role address rather than a person's. An
    #: empty string clears it, which is refused while the switch is on.
    oai_admin_email: str | None = Field(default=None, max_length=MAX_MAIL_ADDRESS)
    #: The OAI-PMH harvester's switch. Refused on while no repository address is
    #: stored or sent beside it.
    oai_harvest_enabled: bool | None = None
    #: The repository the harvester reads: the one setting that makes this
    #: server connect where a person typed. A household address is admitted,
    #: over http or https. An empty string clears it, which is refused while the
    #: switch is on.
    oai_harvest_base_url: str | None = Field(default=None, max_length=HARVEST_BASE_URL_MAX)
    #: The library's own web address, which a patron's invite link is built
    #: from (owner, Q49): an https address with no query, fragment or
    #: credentials, its trailing slash dropped. An empty string clears it.
    library_web_address: str | None = Field(default=None, max_length=LIBRARY_WEB_ADDRESS_MAX)
    #: The contact address an open access lookup sends Unpaywall, which refuses
    #: a caller without one, and Crossref. It leaves this server with every
    #: lookup, so a role address rather than a person's. An empty string clears it.
    open_access_email: str | None = Field(default=None, max_length=MAX_MAIL_ADDRESS)
    #: The OpenURL link resolver's base address, which a book page's "find it at
    #: my library" link is built on: http or https, with a host and no fragment
    #: or credentials. An empty string clears it.
    link_resolver_url: str | None = Field(default=None, max_length=openurl.RESOLVER_BASE_MAX)
    #: Whether a public record shows on the shelf or on loan. Stored whatever
    #: the publish state, for the SRU switch's reason.
    public_availability_enabled: bool | None = None
    #: Whether the public catalogue shows each closed year's totals. Stored
    #: whatever the publish state.
    public_numbers_enabled: bool | None = None
    #: Whether the public catalogue lists its newest titles. Stored whatever
    #: the publish state.
    public_new_arrivals_enabled: bool | None = None
    #: Whether Home lists a record set's Books without the licensed filter.
    home_lists_record_sets: bool | None = None
    #: Whether a library card prints the patron's registration end date.
    card_shows_valid_until: bool | None = None
    #: The automatic print jobs. See `SettingsOut`.
    print_labels_at_accession: bool | None = None
    print_card_at_issue: bool | None = None
    print_overdue_notices: bool | None = None

    #: Whether accounts here belong to people outside the household. Turning it
    #: on gates accounts created afterwards and never strands a member already
    #: in the library: verification is stamped when an account is made. See
    #: `models.User.email_verified_at`.
    accounts_open_to_outsiders: bool | None = None

    #: Puts the library page's vocabulary offer away for the installation, or
    #: brings it back with false.
    vocabulary_offer_dismissed: bool | None = None

    #: Turns the vocabulary suggestions on a book's heading field on or off.
    headings_from_vocabulary: bool | None = None

    #: Turns patrons' purchase suggestions on or off.
    purchase_suggestions_enabled: bool | None = None

    #: The patron lifecycle. See `SettingsOut`.
    patron_lifecycle_enabled: bool | None = None
    patron_lock_months: int | None = Field(default=None, ge=MIN_LIFECYCLE_MONTHS, le=MAX_LIFECYCLE_MONTHS)
    patron_anonymise_months: int | None = Field(
        default=None, ge=MIN_LIFECYCLE_MONTHS, le=MAX_LIFECYCLE_MONTHS
    )
    patron_delete_months: int | None = Field(default=None, ge=MIN_LIFECYCLE_MONTHS, le=MAX_LIFECYCLE_MONTHS)
    #: The count of patrons the admin was shown, needed to switch the lifecycle
    #: on, or shorten a stage while on, where it would change any now, and
    #: ignored otherwise: the settings route's `_refuse_an_unconfirmed_lifecycle`.
    #: Never stored. Bounded by `MAX_ROW_ID`, since no count of rows can pass
    #: the largest row id.
    patron_lifecycle_confirm_count: int | None = Field(default=None, ge=0, le=MAX_ROW_ID)

    @field_validator("oai_admin_email")
    @classmethod
    def an_address_or_a_clear(cls, value: str | None) -> str | None:
        """One address by `mailer.looks_like_address`, the rule every address in
        this app passes, or "" to clear it."""
        if value is None:
            return None
        trimmed = value.strip()
        if trimmed and not mailer.looks_like_address(trimmed):
            raise ValueError("The repository contact address is not an address.")
        return trimmed

    @field_validator("open_access_email")
    @classmethod
    def a_contact_address_or_a_clear(cls, value: str | None) -> str | None:
        """One address by `mailer.looks_like_address`, or "" to clear it, as the
        repository contact address is."""
        if value is None:
            return None
        trimmed = value.strip()
        if trimmed and not mailer.looks_like_address(trimmed):
            raise ValueError("The open access contact address is not an address.")
        return trimmed

    @field_validator("link_resolver_url")
    @classmethod
    def a_resolver_or_a_clear(cls, value: str | None) -> str | None:
        """A base address `openurl.is_resolver_base` admits, trimmed, or "" to clear it.

        **Refused here rather than stored and ignored**: every member's book page
        links to it, so a `javascript:` or `data:` address is a script an admin
        typed into every page, and the admin hears the refusal at once.
        """
        if value is None:
            return None
        trimmed = value.strip()
        if trimmed and not openurl.is_resolver_base(trimmed):
            raise ValueError("The link resolver is an http or https address with no fragment or credentials.")
        return trimmed

    @field_validator("library_web_address")
    @classmethod
    def an_https_address_or_a_clear(cls, value: str | None) -> str | None:
        """An https address a link can be appended to, or "" to clear it.

        **https only**: a patron's join page takes a password, and patron
        accounts are off over plain HTTP anyway. No query and no fragment,
        because the join path and the code are appended to it; no credentials,
        because the link is mailed.
        """
        if value is None:
            return None
        trimmed = value.strip().rstrip("/")
        if not trimmed:
            return ""
        parts = urlparse(trimmed)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.query
            or parts.fragment
            or parts.username is not None
            or any(character.isspace() for character in trimmed)
        ):
            raise ValueError("The library's web address is an https address with no query or fragment.")
        return trimmed

    @field_validator("oai_harvest_base_url")
    @classmethod
    def a_repository_or_a_clear(cls, value: str | None) -> str | None:
        """The address trimmed, or "" to clear it.

        **Not validated here**: `routers/settings.py` refuses one
        `harvester.is_harvestable` does not admit, since that rule reaches
        `fetch` and a schema sits below it.
        """
        return None if value is None else value.strip()

    @field_validator("overdue_webhook_url")
    @classmethod
    def http_or_https(cls, value: str | None) -> str | None:
        """Refuse a destination that is not an http(s) URL.

        Checked here **and** again in `notifications.py` before the request is
        made. Two checks rather than one because they answer different
        questions: this one refuses the save with a 422 naming the field, and
        the other one refuses to send at all, which covers a row written by a
        restore or edited by hand. A `file:` or `gopher:` destination is not a
        typo worth guessing at.

        This does **not** try to keep an admin off the cluster's own network.
        See `docs/security.md`: the URL is admin-set, and a blocklist of
        private ranges is a thing that looks like a control and is not one.
        """
        if value is None:
            return None
        trimmed = value.strip()
        if not trimmed:
            return ""
        try:
            parsed = urlparse(trimmed)
            # Read for its check: `urlparse` defers the port's range until asked,
            # and `notifications.checked_url` refuses at send what this lets in.
            _ = parsed.port
        except ValueError:
            # A constant sentence, so the 422 never echoes the URL, which may
            # carry a token.
            raise ValueError("The webhook URL could not be read as a URL.") from None
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("The webhook URL must start with http:// or https://")
        return trimmed


class SenderOutcome(BaseModel):
    """What one channel did with the digest.

    **The withheld count is here rather than only at the top, and the case it
    was written for has now arrived.** The three senders that push outward
    withhold the same private books, because each goes to a channel rather than
    to a person, so their three numbers agree. The in app channel reports **0**,
    because its audience is a member and nothing is withheld from it. A single
    figure at the top would now be wrong on one row of four.
    """

    sender: OverdueSender
    sent: bool = False
    loans: int = Field(default=0, ge=0)
    skipped_private: int = Field(default=0, ge=0)
    #: Null exactly when `sent` is true, as at the top level.
    reason: OverdueNotifyReason | None = None
    detail: str | None = None


class OverdueNotifyResult(BaseModel):
    """What one run of the overdue digest did.

    Reported rather than logged, because "send now" exists so a person can see
    the thing work. `skipped_private` is here for the same reason the exclusion
    exists: a library that expects five entries and gets four should be able
    to see why without reading the source.
    """

    #: True when a request was actually made and the receiver accepted it.
    #:
    #: A sender that **pushes**, which is what `notifications.pushes_outward`
    #: decides. The in app channel reports `sent` in its own row and never sets
    #: this one: it hands the digest to nothing, so a run carrying only that
    #: channel sent nothing and answers `IN_APP_ONLY`.
    sent: bool = False
    #: Loans in the digest that was sent, or that would have been.
    loans: int = Field(default=0, ge=0)
    #: Overdue loans left out because the book is private. See decisions.md.
    skipped_private: int = Field(default=0, ge=0)
    #: Which way nothing was sent. **Null exactly when `sent` is
    #: true**, and set in every other case: `_outcome` in `notifications.py` is
    #: the only thing that builds a not-sent result, so a new exit cannot omit
    #: it.
    #:
    #: A closed set rather than only the sentence below, because the client has
    #: to render the difference and cannot branch on prose. Without it a refused
    #: webhook and a quiet week were the same line on the screen.
    reason: OverdueNotifyReason | None = None
    #: The same outcome as a sentence, for a log or for an API caller with no
    #: message catalogue. Null on a successful send.
    detail: str | None = None
    #: One entry per sender this run had something to report, in sender order.
    #:
    #: **Empty in two cases, not one.** Every channel off, which is `DISABLED`;
    #: and a run with nothing overdue while the in app notice is off, which is
    #: `NOTHING_DUE` with no pushing sender attempted. A pushing sender is
    #: reported when it was tried, and a run with nothing to send tries none.
    #:
    #: **`sent` at the top level is true when any sender that pushes
    #: delivered**, because that is the condition `notified_at` is stamped on:
    #: a reminder went out. A sender that failed is reported here rather than
    #: compensated for, so a broken receiver is visible on the screen that
    #: configures it instead of turning the working channels into an hourly
    #: repeat.
    #:
    #: The in app row is here on a run that pushed nothing, including one where
    #: nothing was overdue, because it is the channel a household can read
    #: without configuring anything and "is it on" is what they are asking.
    senders: list[SenderOutcome] = Field(default_factory=list)


class SenderHealth(BaseModel):
    """What one switched-on channel last did, as a standing record.

    #82. The per run report above says what happened on the run you are looking
    at; this says what has been happening. Without it a household running mail
    and Telegram whose bot token expires gets mail delivered, the loan stamped,
    everything apparently normal, and Telegram failing hourly with nothing
    anywhere but the container log.

    Only channels that are switched on are reported: a line about a webhook
    somebody turned off a month ago is a line about nothing.
    """

    sender: OverdueSender
    #: Null until this channel has run at all, which is what a household sees
    #: on the day they configure one. "Not yet" and "fine" are the two answers
    #: they most need to tell apart, so they are not the same value here.
    last_run_at: UtcDateTime | None = None
    #: Null for the same reason as `last_run_at`.
    sent: bool | None = None
    #: The failure, if the last run was one. Null on a success.
    reason: OverdueNotifyReason | None = None
    detail: str | None = None
    #: The first failure of the current unbroken run of them, so a channel that
    #: failed once at 3am reads differently from one failing every hour since
    #: Tuesday. Null whenever the last run succeeded.
    failing_since: UtcDateTime | None = None
    #: How many consecutive failures. Zero on a success and on a channel that
    #: has never run.
    failures: int = Field(default=0, ge=0)
    #: Whether this is worth interrupting somebody about, which is a decision
    #: rather than a fact. `notifications._is_broken` makes it and states the
    #: rules; they are not restated here, where a copy would drift.
    broken: bool = False


class RestoreResult(BaseModel):
    """What a restore actually put back.

    Counted per table rather than reported as "done", so a backup that was
    missing its covers or its loans says so instead of looking successful.

    The list is the tables whose absence a library would notice: their books,
    their accounts, what they wrote, who has what, and what they have read. It
    is not every table, and the two it leaves out are the two nobody counts:
    `tags` and `book_tags` come back with the books, and `settings` is one row
    per toggle. A table added to `backup._TABLES` belongs here if losing it
    silently would look like a successful restore.
    """

    books: int = Field(ge=0)
    users: int = Field(ge=0)
    notes: int = Field(ge=0)
    loans: int = Field(ge=0)
    covers: int = Field(ge=0)
    #: Every member's reading status, rating and reading dates. Absent from
    #: this report until reading progress was added, so a restore that dropped
    #: the library's entire reading history read as a clean one.
    user_books: int = Field(default=0, ge=0)
    reading_progress: int = Field(default=0, ge=0)
    #: The library's shelf labels. Here for the reason above: losing them
    #: silently restores every book unfiled, which reads as a clean restore
    #: until somebody opens the library and finds their shelves gone.
    collections: int = Field(default=0, ge=0)
    #: Passages members typed out by hand. They exist nowhere else: a book can
    #: be rescanned and a cover refetched, and a quote cannot, so a restore
    #: that silently dropped them is the worst case this field guards against.
    quotes: int = Field(default=0, ge=0)
    #: The author merge decisions. The clearest case this field exists for: a
    #: merge writes nothing to `books`, so an archive without these rows
    #: restored a library where every merged author had split back into its
    #: spellings while every book looked perfectly intact. The table was
    #: missing from `backup._TABLES` entirely until 2026-08-26 and no count
    #: reported its absence.
    author_aliases: int = Field(default=0, ge=0)
    #: Sealed catalogue logins. Counted for the reason every field above it is,
    #: and with one difference worth stating: these cannot be re-derived from
    #: anything. A restore that silently dropped them leaves a library whose
    #: catalogue sources look configured and answer with an authentication
    #: error, and the only repair is somebody typing them in again.
    catalogue_credentials: int = Field(default=0, ge=0)


class ScheduledBackupOut(BaseModel):
    """The newest archive the server took of itself (ticket 888, owner Q234).

    `at` is when it was taken, null where the folder holds none, and `stale`
    says it is over two days old or that there is none. Names no path.
    """

    at: UtcDateTime | None
    stale: bool
