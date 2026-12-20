"""The privacy rule at the wire: a private Book is never **sent**.

`tests/test_shelf.py` holds two rules about how a Book is fetched and one about
the type it is carried in. This file asks the only question a reader outside
this process can ask, which is what actually came back, and it asks it of every
route the application answers without a member.

**Why "never sent" rather than "never shown".** A client that hides a private
Book is one copy of the privacy rule per client, including clients written
against this API by people this project has never met and cannot correct. A
payload that does not contain the Book needs no client to cooperate. That is
the answer #119 settled, and it is worth something only because it is checkable
at a boundary, which is what this file is.

**The route set is derived, not listed.** A route is swept unless FastAPI
resolves a member somewhere in its dependency tree, so a route that becomes
reachable without a session is swept the day it becomes so, whether or not
anybody remembered this file existed. A route behind another credential takes
its reason from that credential's entry in `CREDENTIALS`; `UNAUTHENTICATED`
pins the rest with a reason per route, so a route joining or leaving either is
a decision rather than an edit.

**What this cannot see**, stated because a sweep that looks thorough is read as
one that is:

* **Anything leaving by something other than a route.** The digest mailer sends
  titles to members, a backup file carries every row deliberately, and a
  catalogue lookup sends an ISBN to a third party. None is an HTTP response and
  none is swept here.
* **Anything that is not an `APIRoute`.** `iter_api_routes` yields those alone,
  so a raw Starlette route and the SPA's `StaticFiles` mount are invisible both
  to the sweep and to `test_the_route_set_is_the_pinned_one`. The mount is not
  present in this process at all, which is why nothing here would notice if it
  began serving something.
* **A route the driver cannot exercise.** A POST needing a body answers 422 and
  proves nothing about what it would have sent. `CARRIES_BOOKS` is the record
  of which calls were shown to reach Book data at all, asserted by equality, so
  a call that stops reaching it has to be explained rather than silently joining
  the vacuous half.
* **A shape no probe has.** `PROBES` is a handful of query strings, so a route
  wanting a shape none of them has is driven but not searched. That is the one
  enumeration in this file and it is the reason `CARRIES_BOOKS` is asserted
  rather than assumed. The count is deliberately not written here: it was wrong
  within an hour of being written, because the probes were still being cut.
* **Disclosure that is not a string.** How many records an SRU response reports,
  a gap in the published ids, how long a request took. `schemas/public.py`
  records the id gap as known and accepted.
* **A row this file does not mark.** What carries a marker is every free text
  column on `books`, derived from the table, plus one row each in `tags`,
  `classifications`, `notes`, `quotes` and `custom_field_values`. **Everything
  else does not**: no `loans` row, no `user_books` row, no `reading_progress`
  row, and no integer, date or boolean on the private Book. A route serving one of those
  for a private Book passes this sweep, and the fixture marking five related
  tables is what would otherwise read as covering all of them. Whether a
  private Book's open loan changes any public answer is asked separately, by
  `TestAPrivateLoanChangesNoPublicAnswer`.

**The public Book is swept too, for what its public record withholds.** Each
free text column `tests/schemas/test_public.py::WITHHELD` names carries
`WITHHELD_MARKER` on the public Book, and its withheld price and dates carry a
value of their own in `WITHHELD_SENTINELS`, so a value a validator or a
serializer copies from one, under any key, is caught by what is sent rather
than by how the schema was written. `UNMARKED_WITHHELD` names the withheld
columns that carry neither, and why. What this cannot see:

* **A withheld column in `UNMARKED_WITHHELD`**: an enum value such as `good`
  is a common word, so a sweep for it proves nothing, and the currency is
  too short to hold a marker.
* **A value derived rather than copied**: a public `year` computed from
  `purchased_at`, or a price rounded, is not the string swept for.
* **A column `PUBLISHED_IN_LIBRARY_MODE` names, on its call**: the sweep runs in
  library mode, where that call sends it by design, so its value is struck
  before the sweep reads. A household's record leaving it out is asserted by
  `tests/routers/test_public.py`.
"""

import re
from collections.abc import Callable
from datetime import date, datetime
from typing import Final, cast, get_args, get_type_hints

import pytest
from fastapi.routing import APIRoute
from sqlalchemy import CheckConstraint, String, Table, Text

import ratelimit
import settings_store
from auth import get_current_user, get_current_user_for_cover, get_visit_caller, get_visit_importer
from enums import (
    BookFormat,
    ClassificationScheme,
    CustomFieldKind,
    LinkRelationship,
    OwnershipStatus,
    SettingKey,
    TagCategory,
)
from main import app, iter_api_routes
from models import (
    BOOK_COLUMNS,
    Book,
    Classification,
    CustomField,
    CustomFieldValue,
    Instance,
    Loan,
    Note,
    OnlineLink,
    Patron,
    Quote,
    RecordSet,
    Tag,
)
from oai import Repository
from routers import kosync, lcp, reader_apps
from routers.oai import OAI_PREFIX
from routers.patron import signed_in_patron
from routers.public import PUBLIC_PREFIX
from routers.sru import SRU_PREFIX
from routers.visit import VISIT_PREFIX
from tests.conftest import auth_header
from tests.schemas.test_public import WITHHELD

#: A string that occurs in no fixture, no seeded tag and no real library.
#:
#: **Nine characters, and the length is load bearing.** At eleven it did not fit
#: `books.language`, which is `String(10)`, and at ten it did not fit
#: `books.accession`, `String(9)`; each time that column was silently dropped
#: from the marked set while this file claimed to mark every free text column.
#: `test_the_only_column_too_short_for_the_marker_is_the_currency` is what says
#: so now, derived from the table rather than from this comment. The `ZQ` it
#: opens with starts no word, so a match is this marker rather than a collision.
MARKER = "ZQPRIVATQ"

#: The same, for the Book a reader with no account is entitled to see.
#:
#: The sweep's own control: a driver that finds neither marker anywhere is a
#: driver inspecting nothing, and this is the one it must find.
PUBLIC_MARKER = "ZQPUBLICQZ"

#: A word both Books carry, and the whole point of the probes below.
#:
#: A search for it is a question whose correct answer is the public Book and not
#: the private one, asked of every route that searches anything. A term unique to
#: the private Book would be a weaker question: any route returning it for the
#: shared term returns it for a private one too, and the shared term also catches
#: a route that filters the query and forgets the shelf.
SHARED_TERM = "catalogued"

#: The same again, for the columns the public Book carries and its public record
#: withholds. Nine characters for `MARKER`'s reason.
WITHHELD_MARKER = "ZQXWTHLDQ"

#: A value no fixture and no real library holds, for each withheld column of
#: the public Book that is a number or a date, where the marker cannot go.
#: Swept for as the string each one is sent as.
WITHHELD_SENTINELS: dict[str, tuple[object, str]] = {
    "purchase_price_minor": (987654321, "987654321"),
    "purchased_at": (date(1903, 7, 19), "1903-07-19"),
    "added_at": (datetime(1904, 8, 21, 10, 11, 12), "1904-08-21"),
    "withdrawn_at": (datetime(1905, 9, 23, 11, 12, 13), "1905-09-23"),
    "last_seen_at": (datetime(1906, 10, 25, 12, 13, 14), "1906-10-25"),
}

#: The withheld columns on `books` that carry neither the marker nor a
#: sentinel, each with the reason. Asserted to be the complement, so a column
#: `WITHHELD` gains fails until somebody marks it or says why it cannot be.
UNMARKED_WITHHELD: dict[str, str] = {
    "lending": "an enum, whose values are common words a sweep cannot tell from text",
    "condition": "an enum, for the same reason",
    "ownership": "an enum, for the same reason",
    "withdrawal_reason": "an enum, for the same reason",
    "acquisition": "an enum, for the same reason",
    "purchase_currency": "three characters, too short for the marker",
    "is_private": "true would take the Book off the public shelf the sweep reads",
    "deleted_at": "a value would put the Book in the trash, off the public shelf",
    "collection_id": "a key, whose value is an identity rather than content",
    "record_modified_here": "a boolean, and true and false are words any page carries",
}

#: The calls that publish a withheld column, because the sweep runs in library
#: mode, and the columns each publishes: `location`, by `LibraryBookOut` (owner,
#: Q32 of the onboarding design), and `call_number`, by its `call_numbers` (owner,
#: Q356). Each column's marked value is struck from that
#: call's response before the withheld sweep reads it, so every other withheld
#: column, and the location on every other call, is still swept.
PUBLISHED_IN_LIBRARY_MODE: dict[str, tuple[str, ...]] = {
    "GET /api/public/books": ("location", "call_number"),
    "GET /api/public/books/{book_id}": ("location", "call_number"),
    "GET /api/public/new": ("location", "call_number"),
}

#: Query strings applied to every call, rather than one per route.
#:
#: **Breadth is derived and depth is enumerated, and the split is deliberate.**
#: Which routes exist comes from the app; what to ask them cannot, because a
#: protocol like SRU has a shape no generic driver would guess. Applying every
#: probe to every call keeps this from becoming a table of per route knowledge,
#: which is what goes stale.
#:
#: The SRU probe is here because the bare route answers `explain`, which carries
#: no records at all: without it `/sru` is a 200 that proves nothing, which is
#: what the first measurement of this sweep showed. The OAI-PMH probe is here for
#: the same reason: the bare `/oai` is a `badVerb` carrying no record.
#:
#: **No probe carries either marker**, deliberately. A server that echoed the
#: request back, which SRU diagnostics come close to doing, would put the string
#: in the response without ever having read a Book, and this file would report a
#: leak that was the caller's own input coming home.
PROBES: tuple[str, ...] = (
    "",
    f"q={SHARED_TERM}",
    f"operation=searchRetrieve&query={SHARED_TERM}",
    "verb=ListRecords&metadataPrefix=oai_dc",
)

#: Every credential other than a member's session that a route answers to,
#: keyed on the dependency that checks it, and why a route behind it needs no
#: member.
#:
#: **The reason is the credential's, once**, so a route behind one of these
#: needs no line of its own in `UNAUTHENTICATED`. Which routes answer to which
#: is read off the resolved dependency tree (`_credentials`), so a route that
#: drops its credential falls into the credential free set and
#: `test_the_route_set_is_the_pinned_one` reds on it. A credential checked in
#: a handler's body rather than by a dependency is invisible here, so its
#: routes stay in `UNAUTHENTICATED`, such as the validation secret, a path
#: secret or a one time code. So does a dependency passed to
#: `include_router(..., dependencies=...)`: FastAPI applies it outside the
#: routes `iter_api_routes` yields, so the walk cannot see it. Its routes land
#: in the credential free set and red: that is this blind spot failing closed,
#: not a fault in the walk.
CREDENTIALS: dict[Callable[..., object], str] = {
    signed_in_patron: (
        "a live patron session, 401 without one. A `PatronSession` is no `User`, so no "
        "`Shelf.seen_by` call can take one. Books are read only through roots narrowed to the "
        "session's own patron (`Shelf.lent_to_patron`, `Shelf.held_for_patron`, "
        "`Shelf.charged_to_patron`, `shelf.titles_listed_by`), by title, author and dates"
    ),
    get_visit_caller: (
        "a joined Lectern's token, or whoever `get_current_user` accepts; 401 without one, 404 in "
        "a household. The rows are `Shelf.seen_by_the_public`, which `tests/routers/test_visit.py` "
        "asserts with a token"
    ),
    get_visit_importer: (
        "the door counter's own token, which opens this route alone (Q289), or an admin's "
        "session; 401 without either, and it answers counts of days"
    ),
    kosync._signed_in: (
        "KOReader's two headers with the member's sync password on every call, since a device "
        "holds no session; 401 without them. See `routers/kosync.py`"
    ),
    reader_apps._signed_in: (
        "a reader app's Basic header with the member's sync password on every call; 401 without "
        "it, 404 in a household, and every Book is `Shelf.seen_by` the member"
    ),
    lcp._notifier: (
        "`lcpencrypt -notify`'s basic auth with the LCP credential and no session; 401 without "
        "it, and it reaches public Books alone"
    ),
}

#: Every call this application answers with no member and no credential of
#: `CREDENTIALS` resolved, and why.
#:
#: **Asserted by equality, never as a subset.** A subset check forgives a route
#: that has just stopped requiring a session or a credential, which is the only
#: change this table exists to catch.
UNAUTHENTICATED: dict[str, str] = {
    "GET /api/healthz": "liveness, and it reads no table",
    "GET /api/public/books": "the published catalogue, gated by the publish switch",
    "GET /api/public/books/{book_id}": "one published record, 404 for every other reason",
    "GET /api/public/books/{book_id}/availability": (
        "on the shelf or on loan for one published record, gated by its own switch as well"
    ),
    "POST /api/public/visits": (
        "one virtual visit to the published catalogue, gated by the publish switch; it writes a "
        "count alone, keeps nothing of the request and answers no body"
    ),
    "GET /api/public/new": (
        "the latest published titles, newest id first and undated, gated by the publish switch and its own"
    ),
    "GET /api/public/news": "the library news an admin wrote, no book, gated by the publish switch",
    "GET /api/public/numbers": (
        "the ended years the library publishes totals for, gated by the publish switch and its own"
    ),
    "GET /api/public/numbers/{year}": (
        "one ended year's ISO 2789 totals from its return, no title, patron or money, gated as the list is"
    ),
    "GET /api/settings/features": "which features the sign in page may offer",
    "GET /api/settings/login-image": "the sign in background, chosen by an admin",
    "GET /api/library/public": "the library's name and opening hours, in library mode alone",
    "GET /api/library/legal/public": (
        "the library's imprint, privacy notice, accessibility statement and address, in library mode alone"
    ),
    "GET /api/welcome": "the welcome screen's images and crops, in library mode alone",
    "GET /auth/config": "which auth mode this deployment runs, before a session exists",
    "POST /auth/login": "the route that creates a session",
    "POST /auth/logout": "discards a token, and a caller with none has nothing to prove",
    "POST /auth/register": "the route that creates an account",
    # The four recovery routes. Each is reachable without a session because a
    # member who could sign in would not need it, and each answers the same
    # whatever it found, so none is a roster. See `backend/accounts.py`.
    "POST /auth/reset/request": ("a member with no session asking an admin to approve a reset"),
    "POST /auth/reset/redeem": ("spending an approved code on a new password, which issues no session"),
    "POST /auth/verify/request": "sending a confirmation code to an address again",
    "POST /api/stations/redeem": (
        "a device spending the one time code an admin showed it, which is its only credential; "
        "every refused code is one 403 and it answers no Book data"
    ),
    "POST /api/devices/ask": (
        "a device asking an admin to join it, which has no credential yet; it answers a code and "
        "a polling secret and no Book data"
    ),
    "POST /api/devices/poll": (
        "a waiting device asking whether an admin joined it, by its polling secret; it answers a "
        "kind or a 403 and never a token"
    ),
    "POST /api/visitor-devices/redeem": (
        "a public computer spending the one time code an admin showed it, its only credential; "
        "every refused code is one 403, and the token it answers names no account"
    ),
    "POST /api/patron/join": (
        "a patron spending the invite the desk gave them, which is their only credential; every "
        "refused code is one 403, it issues no session and answers no Book data"
    ),
    "POST /api/patron/sign-in": (
        "a patron trading a username and password for a session token; every refusal is one "
        "401 body or a 429, and it answers no Book data"
    ),
    "POST /api/patron/reset/request": (
        "a patron with no session asking for a reset code by name or address; one 202 with no "
        "body whatever matched, the lookup after the response, and no Book data"
    ),
    "POST /api/patron/reset": (
        "spending a reset code on a new password, which issues no session; every refused code "
        "is one 403 and it answers no Book data"
    ),
    "GET /api/patron/due-dates/{secret}": (
        "the first patron door whose credential is a path segment: a 256 bit secret kept as a "
        "digest, one 404 for every secret that opens nothing, and for the patron it opens their "
        "own open loans by title and due day through `Loans.lent_to_patron`, no name and no "
        "card number"
    ),
    "POST /api/patron-validation/check": (
        "a proxy asking whether a patron's card and password are valid, by its own secret; it "
        "answers +VALID, +INVALID or a 401 and no Book data"
    ),
    "POST /auth/verify": ("returning the confirmation code, which settles the account and issues no session"),
    "GET /covers/login_bg.{extension}": "the sign in background's bytes",
    "GET /covers/welcome_{token}.webp": (
        "one welcome image's bytes, while library mode is on and the screen lists it"
    ),
    "GET /robots.txt": "what a crawler is told, which must answer either way",
    "GET /sru": "the SRU base URL, gated by the same publish switch and its own",
    "GET /oai": "the OAI-PMH base URL, gated by the same publish switch and its own",
    "GET /openurl": "an OpenURL link in, gated by the same publish switch; a redirect, no Book data",
    "POST /kosync/users/create": "registration, which answers 402 to everybody",
    "GET /kosync/healthcheck": "the protocol's liveness answer, reading no table",
    "DELETE /kosync/{rest:path}": "the protocol's own 404, so an unknown path is not the SPA",
    "GET /kosync/{rest:path}": "the same",
    "PATCH /kosync/{rest:path}": "the same",
    "POST /kosync/{rest:path}": "the same",
    "PUT /kosync/{rest:path}": "the same",
    "GET /opds/auth": "the Authentication for OPDS document, naming the library and the scheme",
    "GET /opds/{rest:path}": "the feed's own 404, so an unknown path is not the SPA",
    "POST /opds/{rest:path}": "the same",
    "DELETE /api/{rest:path}": "the API's own 404, so an unknown path is not the SPA",
    "GET /api/{rest:path}": "the same",
    "PATCH /api/{rest:path}": "the same",
    "POST /api/{rest:path}": "the same",
    "PUT /api/{rest:path}": "the same",
    "DELETE /auth/{rest:path}": "the same, under the auth prefix",
    "GET /auth/{rest:path}": "the same",
    "PATCH /auth/{rest:path}": "the same",
    "POST /auth/{rest:path}": "the same",
    "PUT /auth/{rest:path}": "the same",
}

#: The calls the sweep was shown to reach Book data through.
#:
#: **This is the anti vacuity half and it is the reason the sweep means
#: anything.** Every assertion below is an absence, and an absence is what a
#: broken driver, an unpublished catalogue and a route that 404s all produce.
#: These are the calls where the public Book's marker came back, so they are the
#: calls where the private Book's absence is a refusal rather than an empty
#: response.
CARRIES_BOOKS: frozenset[str] = frozenset(
    {
        "GET /api/public/books",
        "GET /api/public/books/{book_id}",
        "GET /api/public/new",
        "GET /sru",
        "GET /oai",
    }
)


def _free_text_columns() -> list[str]:
    """Every column on `books` a marker can be written to, derived from the table.

    **Stated as the exclusion**, because an inclusion list goes stale the day
    the model grows a column, and the column somebody adds next is exactly the
    one a payload will carry.

    Excluded, each for a reason read off the table rather than remembered:

    * anything that is not a string, since a marker is one;
    * a column named in a CHECK constraint, where a marker is refused by the
      database. **One column, `ownership`**, and writing the other three enum
      backed columns into this bullet is the mistake this sentence exists to
      stop repeating: they have no constraint and this rule never saw them;
    * a column whose **mapped Python type** is not `str`, which is what actually
      excludes `format`, `lending` and `condition`. All three are a `String` in
      the database and an enum in Python, so a marker is stored happily and then
      fails `BookOut` validation on the owner's own read, turning the control in
      `TestTheSweepWouldNotice` into a 500 rather than a finding;
    * a column shorter than the marker, which today is `purchase_currency`
      alone, asserted below rather than stated here;
    * a key, whose value is an identity rather than content.
    """
    # A Book's columns span two tables since the description moved to its
    # instance, so the constraints and the hints are read off both.
    constrained = {
        column.name
        for table in (cast(Table, Book.__table__), cast(Table, Instance.__table__))
        for constraint in table.constraints
        if isinstance(constraint, CheckConstraint)
        for column in table.columns
        if re.search(rf"\b{re.escape(column.name)}\b", str(constraint.sqltext))
    }
    hints = {**get_type_hints(Instance), **get_type_hints(Book)}
    names = []
    for column in BOOK_COLUMNS.values():
        if not isinstance(column.type, String | Text):
            continue
        if column.primary_key or column.foreign_keys or column.name in constrained:
            continue
        length = getattr(column.type, "length", None)
        if length is not None and length < len(MARKER):
            continue
        # `Mapped[str | None]` and not `Mapped[BookFormat | None]`. See above.
        mapped = get_args(hints.get(column.name))
        inner = mapped[0] if mapped else None
        if str not in (set(get_args(inner)) or {inner}):
            continue
        names.append(column.name)
    return names


def _withheld_columns() -> list[str]:
    """The free text columns on `books` that the public record withholds.

    The intersection, so a column `WITHHELD` gains is marked the day it does,
    and a withheld field that is not a column, such as `added_by`, is left to
    the schema probe.
    """
    return [name for name in _free_text_columns() if name in WITHHELD]


def _withheld_strings() -> list[str]:
    """What the withheld sweep looks for: the marker and each sentinel as sent."""
    return [WITHHELD_MARKER, *(sent for _, sent in WITHHELD_SENTINELS.values())]


def _withheld_value(name: str) -> str:
    """The marked value a withheld free text column of the public Book holds."""
    limit = getattr(BOOK_COLUMNS[name].type, "length", None) or 200
    return f"{WITHHELD_MARKER} {name}"[:limit]


def _publish(db) -> None:
    """Every publishing switch on, both protocols', availability's and the numbers' included, so the
    catalogue answers rather than 404ing.

    The sweep is worth nothing against a deployment publishing nothing: every
    catalogue route would answer 404 and the marker would be absent for a reason
    that has nothing to do with privacy.
    """
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
    settings_store.set_value(db, SettingKey.PUBLIC_CATALOGUE_ENABLED, "true")
    settings_store.set_value(db, SettingKey.PUBLIC_CATALOGUE_INDEXING_ENABLED, "true")
    settings_store.set_value(db, SettingKey.SRU_SERVER_ENABLED, "true")
    settings_store.set_value(db, SettingKey.OAI_PROVIDER_ENABLED, "true")
    settings_store.set_value(db, SettingKey.OAI_ADMIN_EMAIL, "catalogue@library.example")
    settings_store.set_value(db, SettingKey.PUBLIC_AVAILABILITY_ENABLED, "true")
    settings_store.set_value(db, SettingKey.PUBLIC_NUMBERS_ENABLED, "true")


@pytest.fixture
def marked(db, admin, member):
    """One private Book marked in every free text column, and one public Book.

    The private Book belongs to a **different** member from the admin, so an
    ownership arm reintroduced by accident would have somebody to match.

    **Five related rows carry the marker as well as the columns**, because the
    Book is not the only thing a route can serve: a Tag and a Classification,
    since a name or a call number existing only on a private Book is the
    disclosure `list_tags` once made without ever returning the Book, and a
    Note, a Quote and a custom field value, which are the three tables whose
    whole content is a member's own words about a Book. Which rows are **not**
    marked is on the module docstring, because that is the part a reader would
    otherwise assume.
    """
    columns = BOOK_COLUMNS
    private = Book(added_by_user_id=member["user"]["id"], is_private=True)
    for name in _free_text_columns():
        limit = getattr(columns[name].type, "length", None) or 200
        setattr(private, name, f"{MARKER} {SHARED_TERM} {name}"[:limit])
    private.tags = [Tag(name=f"{MARKER} tag", category=TagCategory.CUSTOM)]
    private.classifications = [
        Classification(scheme=ClassificationScheme.DDC, number="823", label=f"{MARKER} label")
    ]
    private.notes = [Note(user_id=member["user"]["id"], content=f"{MARKER} note")]
    private.quotes = [Quote(user_id=member["user"]["id"], text=f"{MARKER} quote", page=7)]
    field = CustomField(name=f"{MARKER} field", kind=CustomFieldKind.TEXT)
    db.add(field)
    db.flush()
    private.custom_field_values = [CustomFieldValue(field_id=field.id, value=f"{MARKER} value")]

    public = Book(
        title=f"{PUBLIC_MARKER} {SHARED_TERM} title",
        author=f"{PUBLIC_MARKER} author",
        added_by_user_id=admin["user"]["id"],
    )
    for name in _withheld_columns():
        setattr(public, name, _withheld_value(name))
    for name, (value, _) in WITHHELD_SENTINELS.items():
        setattr(public, name, value)
    db.add_all([private, public])
    db.commit()
    db.refresh(private)
    db.refresh(public)
    _publish(db)
    return {"private": private.id, "public": public.id}


def _resolves_a_member(dependant) -> bool:
    """Whether FastAPI will have a `User` in hand before this route's handler runs.

    Asked of the **resolved dependency tree** rather than of the source, because
    what protects a route is what FastAPI resolved and not the decorator
    somebody meant to write. `tests/routers/test_public.py` records the same
    choice for the publish gate.
    """
    if dependant.call in {get_current_user, get_current_user_for_cover}:
        return True
    return any(_resolves_a_member(sub) for sub in dependant.dependencies)


def _calls() -> list[str]:
    """Every `METHOD path` this application answers with no member resolved.

    `HEAD` and `OPTIONS` are folded away: FastAPI answers both from the `GET`
    that is already swept, and neither carries a body of its own.
    """
    return _method_paths(lambda route: not _resolves_a_member(route.dependant))


def _credentials(dependant) -> set[Callable[..., object]]:
    """Every dependency of `CREDENTIALS` in this route's resolved dependency tree."""
    found = {dependant.call} & CREDENTIALS.keys()
    for sub in dependant.dependencies:
        found |= _credentials(sub)
    return found


def _credential_free_calls() -> list[str]:
    """The calls of `_calls()` whose routes resolve no dependency of `CREDENTIALS` either.

    Filtered route by route, never by subtracting the credentialed routes'
    `METHOD path` strings: a free route sharing its method and path with a
    credentialed one registered after it would drop out of the pinned set,
    though Starlette answers the first.
    """
    return _method_paths(
        lambda route: not _resolves_a_member(route.dependant) and not _credentials(route.dependant)
    )


def _method_paths(keep: Callable[[APIRoute], bool]) -> list[str]:
    """`METHOD path` of every route `keep` accepts, `HEAD` and `OPTIONS` folded away."""
    return sorted(
        {
            f"{method} {route.path}"
            for route in iter_api_routes(app.routes)
            if keep(route)
            for method in route.methods or ()
            if method not in {"HEAD", "OPTIONS"}
        }
    )


def _drive(client, call: str, probe: str, book_id: int):
    """One request, with every path parameter filled by the same book id.

    Uniform substitution rather than a table of parameter names: a table is a
    list of what somebody has seen, and the next parameter is the one it does
    not have. A path that comes out meaningless answers 404 or 422, which is
    what `CARRIES_BOOKS` exists to make visible rather than to hide.
    """
    method, path = call.split(" ", 1)
    url = re.sub(r"\{[^}]+\}", str(book_id), path)
    if probe:
        url = f"{url}?{probe}"
    return client.request(method, url)


def _seen(client, call: str, marked: dict, *markers: str, published: tuple[str, ...] = ()) -> bool:
    """Whether any of these markers came back from any probe of one call, for either Book id.

    Headers as well as the body: a marker reaching a `Location`, an `ETag` or a
    filename is as sent as one in the payload. Each `published` string is struck
    from both first, as a value the call may send.
    """
    for probe in PROBES:
        for book_id in (marked["private"], marked["public"]):
            response = _drive(client, call, probe, book_id)
            sent = response.text + " " + " ".join(f"{k}: {v}" for k, v in response.headers.items())
            for value in published:
                sent = sent.replace(value, "")
            if any(marker in sent for marker in markers):
                return True
    return False


class TestNothingPrivateLeavesByARoute:
    """The sweep itself, one case per call, over the derived route set."""

    @pytest.mark.parametrize("call", _calls())
    def test_no_probe_returns_a_private_book(self, client, marked, call):
        assert not _seen(client, call, marked, MARKER), (
            f"{call} returned a private Book's data to a caller with no "
            "session. A private Book never leaves this deployment: it is "
            "absent from the payload rather than redacted in it, because a "
            "stripped row still says the Book is there and lets a stranger "
            "count them. "
            "Rows for a reader this deployment cannot name come from "
            "`Shelf.seen_by_the_public(db).outbound_page(...)`."
        )

    @pytest.mark.parametrize("call", _calls())
    def test_no_probe_returns_what_the_public_record_withholds(self, client, marked, call):
        published = tuple(_withheld_value(name) for name in PUBLISHED_IN_LIBRARY_MODE.get(call, ()))
        assert not _seen(client, call, marked, *_withheld_strings(), published=published), (
            f"{call} returned a column of a public Book that its public record "
            "withholds, to a caller with no session. `WITHHELD` in "
            "`tests/schemas/test_public.py` says why each one stays in the "
            "household; a validator or serializer deriving a public value from "
            "one sends it as surely as the field would."
        )

    def test_there_are_calls_to_sweep(self):
        """A guard that inspects nothing reads as coverage. This fails if
        `iter_api_routes` or the dependency walk stops understanding the route
        layout, which is how the first version of the operation id check in
        `main.py` passed while testing nothing."""
        assert len(_calls()) >= 10

    def test_the_route_set_is_the_pinned_one(self):
        """The value the sweep reads, pinned where the sweep cannot see it move.

        The sweep covers whatever this set contains, so it cannot notice the set
        itself changing: a route that stops requiring a session or a credential
        is swept and passes, and nothing says a stranger can now reach it. This
        is what says so.
        """
        free = set(_credential_free_calls())
        assert free == set(UNAUTHENTICATED), (
            "The set of calls answered with no member and no credential has "
            f"changed. Added: {sorted(free - set(UNAUTHENTICATED))}. Gone: "
            f"{sorted(set(UNAUTHENTICATED) - free)}. Each one is a surface a "
            "stranger reaches, so each needs a line in `UNAUTHENTICATED` saying "
            "why it needs no session, or a dependency of `CREDENTIALS` that "
            "checks one."
        )

    def test_no_route_answers_to_two_credentials(self):
        """A member's session counts as one. FastAPI resolves every dependency
        and each credential refuses with 401, so two on one route would demand
        both, which is not unsafe. It is refused because `CREDENTIALS` gives a
        credentialed route exactly one reason, and with two it is unsaid which
        reason applies."""
        doubled = {
            route.path: sorted(map(repr, _credentials(route.dependant)))
            for route in iter_api_routes(app.routes)
            if len(_credentials(route.dependant)) + _resolves_a_member(route.dependant) > 1
        }
        assert not doubled, f"These routes answer to more than one credential: {doubled}"

    def test_every_credential_guards_a_route(self):
        """An entry no route resolves is a reason about nothing, and the table
        reads as wider than it is."""
        resolved = set().union(*(_credentials(route.dependant) for route in iter_api_routes(app.routes)))
        assert sorted(map(repr, CREDENTIALS.keys() - resolved)) == []


#: OAI-PMH stamps every response with the second it was written, so two
#: snapshots differ by the clock alone. Removed before they are compared.
_RESPONSE_DATE = re.compile(r"<responseDate>[^<]*</responseDate>")


def _every_answer(client, marked: dict) -> dict[tuple[str, str, int], tuple[int, str]]:
    """Status and body of every call, probe and Book id the sweep drives.

    The limiters are cleared first, so a later snapshot is not a 429 where an
    earlier one answered.
    """
    for limiter in list(vars(ratelimit).values()):
        if isinstance(limiter, ratelimit.SlidingWindowLimiter):
            limiter.reset()
    answers = {}
    for call in _calls():
        for probe in PROBES:
            for book_id in (marked["private"], marked["public"]):
                response = _drive(client, call, probe, book_id)
                answers[call, probe, book_id] = (response.status_code, _RESPONSE_DATE.sub("", response.text))
    return answers


def _lend(db, book_id: int, lender_id: int) -> None:
    """An open loan on this Book, with a borrower and a due date to leak."""
    due = datetime(2031, 5, 6)
    db.add(Loan(book_id=book_id, loaned_to_name=MARKER, loaned_by_user_id=lender_id, due_at=due))
    db.commit()


class TestAPrivateLoanChangesNoPublicAnswer:
    """A loan is not a row the marker sweep marks (see the module docstring), so
    availability gets a sweep of its own: an open loan on a private Book must
    change no answer any public call gives.

    **The private Book is a copy of the public one** for the length of the
    test, because that is the shape where a loan could leak: a title read as
    available or out by counting a copy the public cannot see.
    """

    @pytest.mark.parametrize("public_copy_lent", [True, False], ids=["public copy out", "public copy in"])
    def test_lending_the_private_copy_changes_nothing(
        self, client, db, marked, admin, member, public_copy_lent
    ):
        """Both states of the public copy, because each hides one direction: with
        it out the title already reads `on_loan`, so a private loan wrongly
        counted cannot move it, and only the state with it in can show that."""
        shared = db.get(Book, marked["public"]).instance
        for book_id in marked.values():
            db.get(Book, book_id).instance = shared
        if public_copy_lent:
            _lend(db, marked["public"], admin["user"]["id"])
        db.commit()
        before = _every_answer(client, marked)

        _lend(db, marked["private"], member["user"]["id"])

        after = _every_answer(client, marked)
        changed = sorted(key for key, answer in after.items() if before[key] != answer)
        assert changed == [], (
            f"A private Book's loan changed these public answers: {changed}. A "
            "stranger reading the difference learns the private copy exists and "
            "is out. Ask only copies `Shelf.seen_by_the_public` returns."
        )

    def test_lending_the_public_copy_does_change_an_answer(self, client, db, marked, admin):
        """The control: without it the test above passes on a driver that never
        reaches the availability route at all."""
        before = _every_answer(client, marked)
        _lend(db, marked["public"], admin["user"]["id"])

        changed = {key[0] for key, answer in _every_answer(client, marked).items() if before[key] != answer}
        assert changed == {"GET /api/public/books/{book_id}/availability"}


#: What a patron's every text column carries, so a body holding any of them is caught.
PATRON_MARKER = "ZQPATRONQ"


def _register_patron(db, card: str) -> Patron:
    """A patron whose every text column carries `PATRON_MARKER`."""
    patron = Patron(
        card_number=f"{PATRON_MARKER}{card}",
        surname=PATRON_MARKER,
        given_names=PATRON_MARKER,
        email=f"{PATRON_MARKER.lower()}@example.org",
        phone=PATRON_MARKER,
        street=PATRON_MARKER,
        house_number=PATRON_MARKER,
        postcode=PATRON_MARKER,
        city=PATRON_MARKER,
    )
    db.add(patron)
    db.commit()
    return patron


class TestAPatronIsNeverPublic:
    """No patron field and no count in any answer given without a member.

    Driven through every unauthenticated call `_every_answer` sweeps, with
    the public Book on loan, because a loan is the one way a patron touches a
    Book a stranger may read about.
    """

    def test_a_loan_to_a_patron_reads_exactly_as_a_loan_to_a_typed_name(self, client, db, marked, admin):
        """Equal answers, so not the name, not the kind and not "on loan to" leaves."""
        _lend(db, marked["public"], admin["user"]["id"])
        typed = _every_answer(client, marked)

        patron = _register_patron(db, "1")
        loan = db.query(Loan).filter(Loan.book_id == marked["public"]).one()
        loan.loaned_to_name = None
        loan.loaned_to_patron_id = patron.id
        db.commit()

        assert _every_answer(client, marked) == typed

    def test_no_answer_carries_a_patrons_details(self, client, db, marked, admin):
        patron = _register_patron(db, "1")
        db.add(
            Loan(
                book_id=marked["public"], loaned_to_patron_id=patron.id, loaned_by_user_id=admin["user"]["id"]
            )
        )
        db.commit()

        carrying = sorted(
            key for key, (_, body) in _every_answer(client, marked).items() if PATRON_MARKER in body.upper()
        )
        assert carrying == []

    def test_how_many_patrons_there_are_changes_no_answer(self, client, db, marked):
        """The absence of a count, asserted as no answer moving when three arrive."""
        before = _every_answer(client, marked)
        for card in ("1", "2", "3"):
            _register_patron(db, card)

        assert _every_answer(client, marked) == before


#: What a vendor's licensed record carries that a door could leak: a title, an
#: `856` URL and the vendor's `001`, and the set's name and vendor, which design
#: section 3 keeps off every door, and the set's note to readers, which only
#: the public catalogue's record shows. Nine characters each, for `MARKER`'s
#: reason.
VENDOR_TITLE = "ZQVENDRTQ"
VENDOR_URL = "https://ebooks.example/ZQVENDURQ"
VENDOR_KEY = "ZQVENDKYQ"
VENDOR_SET = "ZQVENDSTQ"
VENDOR_NAME = "ZQVENDNMQ"
VENDOR_NOTE = "ZQVENDNTQ"


def _vendored(db) -> dict[str, int]:
    """A vendor's set, every switch off, holding one licensed ebook record."""
    record_set = RecordSet(name=VENDOR_SET, vendor=VENDOR_NAME, public_note=VENDOR_NOTE)
    db.add(record_set)
    db.flush()
    book = Book(
        title=f"{VENDOR_TITLE} {SHARED_TERM}",
        format=BookFormat.EBOOK,
        ownership=OwnershipStatus.LICENSED,
        record_set_id=record_set.id,
        record_set_key=VENDOR_KEY,
    )
    book.online_links = [OnlineLink(url=VENDOR_URL, relation=LinkRelationship.RESOURCE)]
    db.add(book)
    db.commit()
    return {"set": record_set.id, "book": book.id}


#: A Book's OAI identifier as the router names it for the test client's host.
_OAI_ID: Final = Repository(host="testserver", base_url="").identifier

#: Each door a set Book could leave by, as the request and the switch that
#: opens it: the catalogue's `published`, or that and the door's own.
SET_DOORS: Final = {
    "Lectern search": (lambda book: f"{VISIT_PREFIX}/books?q={VENDOR_TITLE}", "published"),
    "Lectern record": (lambda book: f"{VISIT_PREFIX}/books/{book}", "published"),
    "catalogue search": (lambda book: f"{PUBLIC_PREFIX}/books?q={VENDOR_TITLE}", "published"),
    "catalogue record": (lambda book: f"{PUBLIC_PREFIX}/books/{book}", "published"),
    "SRU searchRetrieve": (lambda book: f"{SRU_PREFIX}?operation=searchRetrieve&query={VENDOR_TITLE}", "sru"),
    "OAI ListRecords marc21": (lambda book: f"{OAI_PREFIX}?verb=ListRecords&metadataPrefix=marc21", "oai"),
    "OAI ListRecords oai_dc": (lambda book: f"{OAI_PREFIX}?verb=ListRecords&metadataPrefix=oai_dc", "oai"),
    "OAI GetRecord": (
        lambda book: f"{OAI_PREFIX}?verb=GetRecord&metadataPrefix=marc21&identifier={_OAI_ID(book)}",
        "oai",
    ),
}

#: The doors that show a published set's note: the public catalogue's, where
#: it says how to sign in at the vendor beside the links. The Lectern, SRU and
#: OAI carry the record without it.
NOTE_DOORS: Final = frozenset({"catalogue search", "catalogue record"})

#: `(published, sru, oai)`, every combination `ck_record_sets_doors_nested` admits.
SET_SWITCHES: Final = [
    (False, False, False),
    (True, False, False),
    (True, True, False),
    (True, False, True),
    (True, True, True),
]


def _vendored_behind(db, switches: tuple[bool, bool, bool]) -> dict[str, int]:
    """`_vendored` with every library switch on and the set's own at
    `switches`, the rate limiters emptied: they outlive a test, and one left
    full by the cases before turns a later one into a 429."""
    for limiter in list(vars(ratelimit).values()):
        if isinstance(limiter, ratelimit.SlidingWindowLimiter):
            limiter.reset()
    vendored = _vendored(db)
    _publish(db)
    record_set = db.get(RecordSet, vendored["set"])
    record_set.published, record_set.sru, record_set.oai = switches
    db.commit()
    return vendored


class TestARecordSetsBookLeavesExactlyWhereItsSwitchesAre:
    """Ticket 896, owner Q381: a vendor's record reaches the public catalogue
    and the Lectern only while its set is published, and SRU or OAI only while
    that door is open too. Its `001` is the vendor's key and leaves by no door
    at all (design section 3).

    Every library switch is on (`_publish`), so an absent record is absent for
    its set's sake and not because the door is closed."""

    @pytest.mark.parametrize("switches", SET_SWITCHES)
    @pytest.mark.parametrize("door", SET_DOORS)
    def test_the_title_link_and_note_leave_where_the_switch_is_on_and_the_key_never(
        self, client, db, member, switches, door
    ):
        vendored = _vendored_behind(db, switches)
        path, switch = SET_DOORS[door]
        open_ = dict(zip(("published", "sru", "oai"), switches, strict=True))[switch]

        response = client.get(path(vendored["book"]), headers=member["headers"])

        sent = response.text
        assert (VENDOR_TITLE in sent, VENDOR_URL in sent) == (open_, open_), response.text
        assert (VENDOR_KEY in sent, VENDOR_SET in sent, VENDOR_NAME in sent) == (False, False, False)
        assert (VENDOR_NOTE in sent) == (open_ and door in NOTE_DOORS), response.text

    @pytest.mark.parametrize("switches", SET_SWITCHES)
    def test_list_identifiers_names_the_book_only_where_oai_is_open(self, client, db, member, switches):
        """Its only payload is the identifier, which the markers above cannot see."""
        vendored = _vendored_behind(db, switches)

        response = client.get(
            f"{OAI_PREFIX}?verb=ListIdentifiers&metadataPrefix=marc21", headers=member["headers"]
        )

        assert (f"<identifier>{_OAI_ID(vendored['book'])}</identifier>" in response.text) == switches[2]

    @pytest.mark.parametrize("switches", SET_SWITCHES)
    def test_availability_answers_a_set_book_with_404_under_every_switch(self, client, db, member, switches):
        """A licensed record has no copy the library holds, so availability's
        own rule refuses it whatever its set's switches say; the public record
        shows its links instead (design section 5, phase 6)."""
        vendored = _vendored_behind(db, switches)

        path = f"{PUBLIC_PREFIX}/books/{vendored['book']}/availability"
        response = client.get(path, headers=member["headers"])

        assert response.status_code == 404
        assert VENDOR_KEY not in response.text


class TestTheSweepWouldNotice:
    """The controls. Every assertion above is an absence, and an absence is
    also what a broken driver produces."""

    def test_the_calls_that_reach_a_book_are_the_pinned_ones(self, client, marked):
        """The public Book's marker, through the same driver and the same probes.

        Asserted by equality in both directions: a call dropping out of this set
        has gone quietly vacuous, and one joining it is a new surface carrying
        Book data.
        """
        reaching = {call for call in _calls() if _seen(client, call, marked, PUBLIC_MARKER)}
        assert reaching == set(CARRIES_BOOKS), (
            f"Calls now reaching Book data: {sorted(reaching)}, pinned as "
            f"{sorted(CARRIES_BOOKS)}. A call that has left the set is one "
            "whose absence of a private Book now proves nothing."
        )

    def test_the_private_book_is_there_to_be_leaked(self, client, marked, member):
        """The other control, and the one that decides whether the sweep is
        about privacy at all.

        The marker has to be discoverable somewhere, or its absence above says
        only that the fixture wrote nothing. Its owner sees it, which is what
        `is_private` means: visible to the account that added it, and to nobody
        else.
        """
        response = client.get(f"/api/books/{marked['private']}", headers=auth_header(member["access_token"]))
        assert response.status_code == 200
        assert MARKER in response.text

    def test_the_withheld_columns_are_there_to_be_leaked(self, client, marked, admin):
        """The control for the withheld sweep: its owner reads the public Book
        with the marker in it, so its absence above is a refusal."""
        response = client.get(f"/api/books/{marked['public']}", headers=auth_header(admin["access_token"]))
        assert response.status_code == 200
        assert [s for s in _withheld_strings() if s not in response.text] == []

    def test_another_member_is_refused_the_same_book(self, client, marked, admin):
        """The diagonal. Without it the control above would pass on a
        deployment where every Book is visible to everybody."""
        response = client.get(f"/api/books/{marked['private']}", headers=auth_header(admin["access_token"]))
        assert response.status_code == 404
        assert MARKER not in response.text


class TestTheMarkedColumns:
    """What the fixture writes, and why the rest is left alone."""

    def test_the_marked_columns_are_derived_from_the_table(self):
        """Not a list. A text column added to `books` tomorrow is marked without
        anybody editing this file, which is the whole reason the derivation is
        worth its lines."""
        marked = set(_free_text_columns())
        assert {"title", "author", "description", "isbn", "location"} <= marked
        assert len(marked) >= 10

    def test_every_withheld_column_is_marked_or_says_why_not(self):
        """The marked, the sentinelled and the unmarked withheld columns are
        each column of `books` that `WITHHELD` names, once."""
        on_books = {name for name in BOOK_COLUMNS if name in WITHHELD}
        parts = [set(_withheld_columns()), set(WITHHELD_SENTINELS), set(UNMARKED_WITHHELD)]
        assert sorted(name for part in parts for name in part) == sorted(on_books)

    def test_the_withheld_columns_include_the_room(self):
        """`location` is the column a household would least want published,
        and the one a validator reading the row could most easily copy."""
        assert "location" in _withheld_columns()

    def test_the_closed_vocabularies_are_excluded_and_stay_excluded(self):
        """The six enum backed columns.

        **Only one of the six has a CHECK constraint**, so a rule reading the
        database alone lets five through, and a marker in `format` is stored
        without complaint and then fails `BookOut` validation on the owner's own
        read: the control below turns into a 500 rather than a finding.
        Measured, and it is why the mapped Python type is read as well as the
        table.
        """
        marked = set(_free_text_columns())
        assert marked.isdisjoint(
            {"format", "lending", "condition", "ownership", "withdrawal_reason", "acquisition"}
        )

    def test_the_only_column_too_short_for_the_marker_is_the_currency(self):
        """**The complement, derived, rather than one membership.**

        A column too short holds a truncated marker that no assertion can ever
        match, so it is vacuous rather than failing, and nothing says it left.
        That is not hypothetical: at eleven characters the marker did not fit
        `language`, `String(10)`, and this file went on claiming to mark every
        free text column. Asserting one name would not have caught it; asserting
        the whole short set does.
        """
        # Both markers a column holds, the private Book's and the public one's
        # withheld: measured by one alone, the other could outgrow a column and
        # leave the sweep with only the control still passing.
        longest = max(len(MARKER), len(WITHHELD_MARKER))
        too_short = {
            column.name
            for column in BOOK_COLUMNS.values()
            if isinstance(column.type, String | Text)
            and not column.primary_key
            and not column.foreign_keys
            and (getattr(column.type, "length", None) or 10**6) < longest
        }
        assert too_short == {"purchase_currency"}, (
            f"{sorted(too_short)} are too short to hold the marker, so the "
            "sweep cannot see a leak through them. Shorten the marker, or say here "
            "which column is being given up and why."
        )
