"""Helpers shared across the suite.

Kept out of conftest.py so test modules can import them directly. conftest is
loaded by pytest for its fixtures, and importing from it is fragile under the
importlib import mode this suite uses.
"""

import ast
import asyncio
import datetime as dt
import io
import json
import logging
import re
import selectors
import struct
import sys
import zipfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from sqlalchemy.exc import DataError, IntegrityError

import auth_backends
import logs
import targets
import z3950
from enums import LIVE_PICKUP_STATES, CatalogueSource, LogFormat, PickupSource, PickupState, RecordCharset
from tests import sqlite_only

#: What a write the database refuses raises, on either engine. A CHECK is an
#: `IntegrityError` everywhere; on Postgres a value its column's type cannot
#: hold, past a VARCHAR or carrying a NUL, is a `DataError` before any CHECK is
#: read (`database._a_refusal_is_raised_as_its_kind`).
REFUSED_BY_THE_DATABASE = (IntegrityError, DataError)


def duplicated_key(refusal: BaseException) -> tuple[str, ...]:
    """The `table.column` names of the unique key `refusal` was raised over, on
    either engine, or `()` when it is not a uniqueness refusal.

    A test asking which key refused cannot match one engine's wording. SQLite
    says `UNIQUE constraint failed: t.a, t.b` and never names the index;
    Postgres sends SQLSTATE 23505 with the table in its `t` field and the
    columns in the detail, `Key (a, b)=(...) already exists.` Either way the
    columns are what is specific: a foreign key or a NOT NULL firing instead
    names none of them.
    """
    from sqlalchemy.exc import DBAPIError

    from database import server_fields

    if not isinstance(refusal, DBAPIError):
        return ()
    fields = server_fields(refusal)
    if fields is None:
        sqlite = re.search(r"UNIQUE constraint failed: ([\w.]+(?:, [\w.]+)*)", str(refusal.orig))
        return tuple(sqlite.group(1).split(", ")) if sqlite else ()
    postgres = re.match(r"Key \(([^)]*)\)=", str(fields.get("D", "")))
    if fields.get("C") != "23505" or postgres is None:
        return ()
    return tuple(f"{fields.get('t')}.{column.strip()}" for column in postgres.group(1).split(","))


# ── Image payloads ────────────────────────────────────────────────────────────
#
# Uploads are identified by their leading bytes, not by the filename, so a test
# payload has to carry a real magic number. These are the shortest byte strings
# each sniffer accepts.

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
JPEG_BYTES = b"\xff\xd8\xff" + b"\x00" * 8
WEBP_BYTES = b"RIFF" + b"\x00\x00\x00\x00" + b"WEBP" + b"\x00" * 8


def image_bytes(kind: str = "PNG", size: tuple[int, int] = (40, 20), mode: str = "RGB", **save: Any) -> bytes:
    """A real image Pillow decodes, for a test of a path that decodes one.
    `save` passes through to `Image.save`: `exif`, `icc_profile`, `save_all`."""
    from PIL import Image

    encoded = io.BytesIO()
    Image.new(mode, size, "red").save(encoded, format=kind, **save)
    return encoded.getvalue()


# Passes any extension check but is not an image. Used to prove the sniffer,
# not the filename, is what decides, and specifically that an SVG (which can
# carry script, and would be served from our own origin) is turned away.
NOT_AN_IMAGE = b"<svg xmlns='http://www.w3.org/2000/svg'><script/></svg>"


def selects_for(client: Any, headers: dict[str, str], url: str) -> tuple[int, int]:
    """The SELECTs one request issues, and the `total` it answered with.

    The total comes back with the count so a cost met by answering with nothing
    cannot pass for a cheap page.

    **One function, two callers**: `tests/routers/test_loans.py` for the two loan
    pages and `tests/routers/test_books.py` for the books listing. It was written
    in the loans file first and copied here for one wave, while the two files
    belonged to different seats; the copy is gone and both import this.

    Every caller asserts an **exact** count at two page lengths rather than a
    ceiling, and that is the reason this returns the total as well: a smaller
    count is a weaker inequality, so a ceiling goes on passing with an eager load
    deleted, and a cost met by answering with nothing looks like a cheap page.
    """
    from sqlalchemy import event

    from database import engine

    statements: list[str] = []

    def record(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        body = client.get(url, headers=headers).json()
    finally:
        event.remove(engine, "before_cursor_execute", record)
    selects = [row for row in statements if row.lstrip().upper().startswith("SELECT")]
    return len(selects), body["total"]


@dataclass
class Statement:
    """One statement the driver ran, and how many rows it handed back.

    `entity` is the mapped class the ORM was loading and `relationship` says
    whether it was loading it behind something else. **Both come off the
    execution, never off the SQL.** A population matched out of statement text
    has been wrong every time it was tried here, and the ORM already knows: it
    hands the mapper to `do_orm_execute`, so there is nothing to recognise.

    `entity` is `None` where no mapper was bound, which is a statement the ORM
    did not issue as a load: a flush, a savepoint, a `text()`. Those are
    attributed to nothing rather than guessed at.
    """

    sql: str
    entity: type | None
    relationship: bool
    rows: int = 0


@contextmanager
def rows_at_the_engine() -> Iterator[list[Statement]]:
    """Every statement one window ran, with the rows the driver handed over.

    **A second instrument beside `selects_for` rather than a widening of it**,
    and the reason is the event. `before_cursor_execute` fires before the
    statement runs, so no listener on it can carry a row count, and the
    obvious next step does not work either: `cursor.rowcount` is `-1` for
    every SELECT on this driver and a real number only for writes, so a budget
    summing it counts nothing while appearing to measure something. Three
    seats reached that by three routes. What a `row_factory` gives, and a
    listener cannot, is the cursor **with every row**.

    **Per execute, never per fetch.** The count lives on the statement, so a
    walk that streams a whole table in pages of ten reads as one statement of
    however many rows it streamed. A per fetch reading is green on anything
    that streams, which is the shape this exists to see.

    **This measures transfer and never work.** `count(*)` over the whole table
    is one row here, an `EXISTS` is one row, and a correlated subquery is
    none. A member can read every row in the table and hand back a page
    without any of it appearing in this list, so no reading over it may be
    worded as a bound on what a statement cost.

    **And as fetched, never as produced.** The count is taken row by row as
    the driver hands them over, so a result abandoned part way counts what
    entered the process rather than what the statement would have produced.
    For everything read here the two agree, because a page compiles to a
    LIMIT and every caller drains what it asked for.

    **SQLite only, and loudly.** `row_factory` is a `sqlite3` API; on another
    driver the same attribute means something else, and a silent zero would
    make every reading over this pass. So a caller carries the `sqlite_only`
    mark, and an unmarked one fails on the default run as well: the reading is
    no statement, so the guard's listener never sees it, and without the
    `judge` call below a copy of a marked caller left unmarked was green on
    SQLite and red only on a Postgres run.
    """
    from sqlalchemy import event
    from sqlalchemy.orm import Session

    from database import engine

    sqlite_only.judge("the row counter, a sqlite3 row_factory", sys._getframe())
    assert engine.dialect.name == "sqlite", (
        f"the row counter is a sqlite3 row_factory and this engine is "
        f"{engine.dialect.name}, where the same attribute means something "
        "else. Counting nothing here would pass every reading over it."
    )

    seen: list[Statement] = []

    def stamp(state: Any) -> None:
        # Carried on the execution's own options rather than in a slot this
        # module pops at the next statement. A slot is ordered rather than
        # attributed: measured, one autoflush INSERT between the event and
        # its own statement moves every label along by one, and the load the
        # arm is about lands unattributed.
        #
        # **One path inherits a stamp instead of being given one**, and
        # removing this note is how it stops being known: `subqueryload`
        # copies the parent execution's options onto its sub query, so that
        # statement carries the parent's entity with `relationship` still
        # unset until this event fires for it and overwrites both. Latent,
        # because `shelf.py` uses `joinedload` and `selectinload` only; a
        # sub query load added there would arrive keyed as a primary load of
        # the parent entity until the overwrite lands.
        mapper = state.bind_mapper
        state.update_execution_options(
            _rows_entity=mapper.class_ if mapper is not None else None,
            _rows_relationship=bool(state.is_relationship_load),
        )

    def record(conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, many: Any) -> None:
        options = context.execution_options
        entry = Statement(
            sql=statement,
            entity=options.get("_rows_entity"),
            relationship=bool(options.get("_rows_relationship")),
        )
        seen.append(entry)

        def count(_cursor: Any, row: Any) -> Any:
            entry.rows += 1
            return row

        cursor.row_factory = count

    event.listen(Session, "do_orm_execute", stamp)
    event.listen(engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", record)
        event.remove(Session, "do_orm_execute", stamp)


@contextmanager
def a_write_lock_held_elsewhere() -> Iterator[None]:
    """Another writer, an import or a restore, holds SQLite's write lock for the window.

    **A real lock from a second connection, never a raised error.** SQLAlchemy
    dispatches its `savepoint` event outside its error handling, so only a held
    lock reaches the BEGIN that `database._a_savepoint_opens_its_transaction`
    issues, and the wrapping of its failure. A synthetic `OperationalError`
    raised inside a count never passes there.

    **The pool waits for the lock not at all, and only inside the window.**
    Each connection checked out in it gets `busy_timeout` zero, and its own
    value back at checkin or as the window closes, whichever comes first, so no
    real time is waited and no pooled connection keeps the zero. Without the
    restore at close, a connection returned after the window, by a rollback
    outside it, would fail every later test's lock wait at once. One checked out
    before the window keeps its timeout, so open the window before the
    session's first statement. The second connection waits not at all either:
    a lock already held at entry fails at once.

    SQLite only, so a caller carries the `sqlite_only` mark.
    """
    import sqlite3

    from sqlalchemy import event

    from database import engine

    sqlite_only.judge("a write lock held by a second sqlite3 connection", sys._getframe())

    zeroed: list[Any] = []

    def no_wait(dbapi_connection: Any, record: Any, _proxy: Any) -> None:
        record.info["busy_timeout"] = dbapi_connection.execute("PRAGMA busy_timeout").fetchone()[0]
        dbapi_connection.execute("PRAGMA busy_timeout = 0")
        zeroed.append(record)

    def wait_again(dbapi_connection: Any, record: Any) -> None:
        # None for a record invalidated in the window; its next connection is fresh.
        if dbapi_connection is not None and "busy_timeout" in record.info:
            dbapi_connection.execute(f"PRAGMA busy_timeout = {int(record.info.pop('busy_timeout'))}")

    other = sqlite3.connect(engine.url.database or "", isolation_level=None, timeout=0)
    event.listen(engine, "checkout", no_wait)
    event.listen(engine, "checkin", wait_again)
    try:
        other.execute("BEGIN IMMEDIATE")
        yield
    finally:
        other.close()
        event.remove(engine, "checkout", no_wait)
        event.remove(engine, "checkin", wait_again)
        # A connection still checked out is idle on the caller's thread, and a
        # PRAGMA is safe inside its transaction.
        for record in zeroed:
            wait_again(record.dbapi_connection, record)


def peak_rows(seen: list[Statement]) -> dict[tuple[type | None, bool], int]:
    """The largest single load of each `(entity, relationship)` pair.

    **Keyed on the pair, and each half of the key earns its place.** A
    relationship load returns one row per related row behind the page, so it
    is bounded by the fan out and not by the page: measured, a page of ten
    over a shelf with three tags a book is ten rows of `Book` and thirty of
    `Tag` in one correct walk, and an unkeyed **absolute** ceiling reddens on
    that before it ever sees a defect.

    **That is an argument against an absolute reading and not against
    including the load.** A **relative** reading over two shelf sizes cancels
    a constant fan out, so a relationship load belongs in the comparison. An
    earlier shape here dropped them before the caller saw them, which put a
    collection load hoisted off the page onto the whole shelf outside every
    reading over this helper, keyed or not.

    **The peak, never the sum.** Two statements adding up to the same total
    are the same number, so a total cannot tell a second full pass from a
    correct walk, and a one row probe anywhere in the request moves it. The
    same reading is why the class in `tests/routers/test_books.py` counts
    channels rather than summing them.

    Statements the ORM did not issue as a load keep the key
    `(None, False)` rather than being dropped, so a whole table read through
    `text()` still has somewhere to appear.
    """
    peaks: dict[tuple[type | None, bool], int] = {}
    for statement in seen:
        key = (statement.entity, statement.relationship)
        peaks[key] = max(peaks.get(key, 0), statement.rows)
    return peaks


def items(response: httpx.Response) -> list[Any]:
    """Unwrap a paginated response body.

    Listing endpoints return a `Page` envelope rather than a bare array, so
    tests read the rows through this instead of indexing the body.
    """
    return list(response.json()["items"])


def total(response: httpx.Response) -> int:
    """The filtered row count from a paginated response, not the page length."""
    return int(response.json()["total"])


def titles(response: httpx.Response) -> list[str]:
    """Book titles from a paginated listing, in the order returned."""
    return [book["title"] for book in items(response)]


# ── Metadata catalogues ───────────────────────────────────────────────────────
#
# Every source answers a lookup or a search, and respx fails a test that makes
# an unmocked request rather than letting it reach the real service. So a test
# touching either path has to silence all of them, and stating them one by one in
# every test was both noise and a trap: adding a source broke thirty tests in
# an unrelated file. It did so again when the Spanish National Library joined,
# because `silence_catalogues` still held a **list** of the sources rather than
# reading them; see the comment in its body.

OPEN_LIBRARY = "https://openlibrary.org/"
#: The two image services. Separate hosts from the catalogues, and reached on
#: every successful lookup now that a cover is checked before it is stored.
OPEN_LIBRARY_COVERS = "https://covers.openlibrary.org/"
DNB_COVERS = "https://portal.dnb.de/opac/mvb/cover"
OPEN_LIBRARY_SEARCH = "https://openlibrary.org/search.json"
GOOGLE_BOOKS = "https://www.googleapis.com/books/v1/volumes"
DNB = "https://services.dnb.de/sru/dnb"
K10PLUS = "https://sru.k10plus.de/opac-de-627"
BNF = "https://catalogue.bnf.fr/api/SRU"
LOC = "http://lx2.loc.gov:210/lcdb"
OENB = "https://obv-at-oenb.alma.exlibrisgroup.com/view/sru/43ACC_ONB"
NLG = "http://catalogue.nlg.gr:210/biblios"
NKP = "http://aleph.nkp.cz:9991/NKC"
BNE = "https://catalogo.bne.es/view/sru/34BNE_INST"

#: Where each cover host resolves for the whole suite. `cover_resolver` below is
#: what answers, and `tests/conftest.py` installs it on `covers.resolver`.
#:
#: **Every cover request is addressed to one of these and not to the name.**
#: `covers._client` goes through `fetch.pinned_client`, which connects to the
#: address rather than looking the name up twice, and respx's default mocker
#: patches httpcore, which is below that transport. So a route registered under
#: a cover host's name is never matched. `tests/test_opds.py` records the same
#: property one door along.
#:
#: **Globally routable literals, deliberately, and a documentation range will
#: not do.** `fetch.PUBLIC_ADDRESSES` admits `AddressClass.PUBLIC` only, and
#: Python answers `is_private` True for 192.0.2.0/24, 198.51.100.0/24 and
#: 203.0.113.0/24, so `fetch.classify` calls all three RESERVED and the policy
#: refuses them: routes registered there would never be reached. Nothing
#: connects to these, because respx answers below the transport.
AT_OPEN_LIBRARY_COVERS = "https://1.2.3.4/"
AT_DNB_COVERS = "https://1.2.3.5/opac/mvb/cover"
AT_GOOGLE_BOOKS_COVERS = "https://1.2.3.6/"

#: Where every other cover host answers, the two wildcard entries included.
AT_ANY_COVER_HOST = "1.2.3.7"

_COVER_ADDRESSES = {
    "covers.openlibrary.org": "1.2.3.4",
    "portal.dnb.de": "1.2.3.5",
    "books.google.com": "1.2.3.6",
}


async def cover_resolver(host: str, port: int) -> tuple[str, ...]:
    """`covers.resolver` for the suite: a fixed address per image service.

    **A map rather than `tests/test_fetch.py`'s `_Answers`**, which answers one
    address per *call* in order. A cover walk asks about a different host on
    each hop, and `resolve` asks about two services in one run, so an ordered
    double would make a route's address depend on how many lookups a test
    happened to make before it.
    """
    return (_COVER_ADDRESSES.get(host, AT_ANY_COVER_HOST),)


#: An SRU envelope holding no records. Every SRU source answers 200 with an
#: empty set rather than a 404, so mocking a 404 would test a case none of them
#: produces.
SRU_EMPTY = """<?xml version="1.0" encoding="UTF-8"?>
<zs:searchRetrieveResponse xmlns:zs="http://www.loc.gov/zing/srw/">
 <zs:numberOfRecords>0</zs:numberOfRecords><zs:records/>
</zs:searchRetrieveResponse>
"""


def z3950_row(**overrides: object) -> targets.Target:
    """A valid Z39.50 row, so a test can change one field and see what happens."""
    fields: dict[str, object] = {
        "source": CatalogueSource.LOC,
        "rank": 1,
        "transport": targets.Transport.Z3950,
        "base_url": "z3950://catalogue.example:2100/nopac",
        "reader": targets.Reader.MARC_PLAIN,
        "answers_lookup": True,
        "answers_search": True,
        "metered": False,
        "needs_key": False,
        "serves_groups": frozenset(),
        "query_language": targets.QueryLanguage.PQF,
        "record_schema": z3950.Syntax.MARC21.value,
        "record_charset": RecordCharset.UTF8,
        "isbn_attribute": z3950.USE_ISBN,
        "lookup_records": z3950.MAX_RECORDS,
        "search_multiplier": 3,
        "search_cap": z3950.MAX_RECORDS,
    }
    fields.update(overrides)
    return targets.Target(**fields)  # type: ignore[arg-type]


def sru_response(body: str = SRU_EMPTY) -> httpx.Response:
    return httpx.Response(200, text=body, headers={"content-type": "text/xml"})


def silence_covers(mock: Any) -> Any:
    """Answer both image services with "no cover for that ISBN".

    Separate from `silence_catalogues` because a fixture usually wants this and
    not that: `silence_catalogues` registers a catch-all for Google Books, and
    a fixture calling it would shadow a Google response the test registers in
    its own body, since routes resolve in registration order and a fixture runs
    first. That is the same trap its docstring describes, in reverse.

    A cover is checked before it is stored now, so every successful lookup
    reaches these hosts and an unstubbed test fails on the request.
    """
    # The addresses, not the names: see `AT_OPEN_LIBRARY_COVERS` for why a route
    # under a cover host's name is never matched.
    for base in (AT_OPEN_LIBRARY_COVERS, AT_DNB_COVERS):
        mock.get(url__regex=f"{re.escape(base)}.*").mock(return_value=httpx.Response(404))
    return mock


def silence_other_lookup_catalogues(mock: Any, *answered: str) -> Any:
    """Answer every SRU lookup target but the ones this test answers itself.

    **The roster is derived and the exceptions are the test's own**, which is
    the division this exists to get. What it replaces was one silencer per
    source, each written the day that source joined the chain, called in a group
    at every site that named the sources a test did **not** answer: an
    enumeration of the roster, spelled 32 times. Each of the last three sources
    added broke a batch of those sites on an unmocked request, 21, 36 and 15, so
    this is the shape that stops the fourth SRU one.

    **Passed the base URLs a test registers itself, and it checks them.** A
    constant that has drifted from the row would otherwise silence the source
    the test exists to watch, which is the failure the four helpers made
    impossible only by never being derived at all. The check is why this takes
    URLs rather than sources: the call site already has the constant it is about
    to register a response on, and comparing that constant is what proves the
    two agree.

    **After the test's own routes is safe both ways and before them is safe only
    if the names are right**, which is worth stating in that order because every
    call site today is the second. Registered first, a source the test answers
    and forgot to name gets an empty response ahead of the real one and the test
    passes having asserted nothing, which is the old helpers' failure mode
    carried forward one level. What stands between that and a green suite is the
    check above, and it is one sided: it says a name is a real lookup row, never
    that the test registers a response for it.

    **What it does not cover, stated rather than left to the name.** Search only
    targets, because this is the lookup chain and `silence_sru_catalogues` is
    what covers a fan out; and **a bespoke lookup source**, which Open Library
    and Google Books are, because an empty SRU envelope is not an answer either
    of them could give. Each of those has a silencer of its own shape.
    """
    lookups = {
        target.base_url
        for target in targets.SEEDED.values()
        if target.transport is targets.Transport.SRU and target.answers_lookup
    }
    unknown = set(answered) - lookups
    assert not unknown, f"not the base URL of an SRU lookup target: {sorted(unknown)}"
    for base in sorted(lookups - set(answered)):
        mock.get(url__regex=f"{re.escape(base)}.*").mock(return_value=sru_response())
    return mock


def silence_sru_catalogues(mock: Any) -> Any:
    """Answer every reachable catalogue with "nothing found", derived from the rows.

    **The one to reach for instead of listing the national catalogues.** Naming
    them one by one is how a helper per source came to be written out at five
    sites in `tests/routers/test_books.py` and thirty two in
    `tests/test_metadata.py`, and every one of those sites was a place a new
    source escaped as an unmocked request. `silence_other_lookup_catalogues` is
    what the second of those two became.

    **It is not the same as `silence_catalogues`**, which answers Open Library
    with a 404 and Google Books with an empty result list rather than with an
    SRU envelope. A fixture that wants to register its own Google response
    cannot use that one, because a catch-all registered by the fixture resolves
    before the route the test body adds later.

    **The exclusions, both of them, because stating the inclusion is what put a
    list of seven base URLs here in the first place.** Z39.50 is excluded
    because `fetch.py` never opens that socket. BESPOKE is excluded because an
    empty SRU envelope is not an answer Open Library or Google Books could give,
    and each has its own silencer with its own shape. Widening this to cover
    them was tried and is wrong twice over: it answers a JSON adapter with XML,
    and being a catch-all it resolves before any route a fixture registers
    afterwards, which silently turned `open_library_hit` into a fixture where
    Open Library says nothing.

    **What stops a new source being missed anyway**, which is the concern that
    widening was reaching for:
    `test_house_rules.py::test_every_seeded_source_is_covered_by_a_silencer`
    fails when a seeded target is not answered by `silence_catalogues`.

    **Call it after any SRU source the test wants to answer.** Routes resolve in
    registration order and the first match wins, and these are regexes, so a
    route already registered with `url__startswith` keeps its answer.
    """
    for target in targets.SEEDED.values():
        if target.transport in (targets.Transport.BESPOKE, targets.Transport.Z3950):
            continue
        mock.get(url__regex=f"{re.escape(target.base_url)}.*").mock(return_value=sru_response())
    return mock


def silence_open_library(mock: Any) -> Any:
    """Answer the whole Open Library host with "nothing found".

    A helper of its own for the reason `silence_other_lookup_catalogues` gives,
    one reorder later. #115 put
    Open Library ahead of the OENB in `sources.DEFAULT_ORDER`, so every test that
    watches the OENB answer an **ISBN lookup** now passes through Open Library
    first, and seven of them failed on an unmocked request rather than on
    anything about the OENB.

    **It answers for the whole host, search included, and not only the record
    endpoint.** The pattern is `openlibrary.org/` and anything after it, so it
    covers `/isbn/*.json` and `/search.json` alike. Every caller today is an ISBN
    lookup test, and a test that wants Open Library's **search** to answer must
    register its own route **before** calling this: respx resolves in
    registration order and the first match wins, so a search route added
    afterwards is unreachable and the test silently passes on a 404.

    **Not the cover host**, which `silence_covers` owns. `covers.openlibrary.org`
    does not start with `openlibrary.org`, so those two patterns are disjoint and
    neither shadows the other whichever is registered first. That is a narrower
    claim than it looks and it is the only one made here.

    **Not autouse**: a fixture registering this for every test would also
    register it for the tests that exist to watch Open Library answer, and respx
    resolves in registration order, so those would silently test nothing.
    """
    mock.get(url__regex=f"{re.escape(OPEN_LIBRARY)}.*").mock(return_value=httpx.Response(404))
    return mock


def silence_catalogues(mock: Any) -> Any:
    """Register a "nothing found" answer for every metadata source.

    **Call this last**, after any source the test wants to answer.

    Two respx behaviours make that the rule, and getting either wrong fails
    silently rather than loudly:

    * Routes resolve in registration order and the **first match wins**, so a
      route added after a catch-all is unreachable.
    * A route whose pattern is **equal** to an existing one **replaces** it
      rather than being appended. So these are written as regexes: a test
      registering `url__startswith=GOOGLE_BOOKS` and this registering the same
      pattern left one route, this one, and the test's own Google response was
      silently discarded.
    """
    # **Derived from the rows rather than listed**, and that was a defect this
    # helper shipped with. A tuple of seven base URLs is an enumeration of an
    # open set: adding a catalogue left it out silently, and the symptom was not
    # this helper failing but every test that calls it making an unmocked
    # request to the new source. The constants above stay, because a test that
    # wants one source to answer names it; what must not be written twice is
    # **which sources exist**.
    silence_sru_catalogues(mock)
    silence_covers(mock)
    mock.get(url__regex=f"{re.escape(OPEN_LIBRARY)}.*").mock(return_value=httpx.Response(404))
    mock.get(url__regex=f"{re.escape(GOOGLE_BOOKS)}.*").mock(
        return_value=httpx.Response(200, json={"items": []})
    )
    return mock


# ── Fake LDAP directory ───────────────────────────────────────────────────────
#
# Shared by tests/test_auth_backends.py, which drives the backend directly, and
# tests/routers/test_auth.py, which drives the same backend through the HTTP
# routes. One fake rather than two: a second copy would be a second answer to
# "what does this directory do", and the two would disagree eventually.
#
# What is worth pinning here is our own logic (the empty-password guard, filter
# escaping, shadow accounts, admin group mapping), not ldap3's ability to speak
# LDAP.


class FakeEntry:
    """An ldap3 entry, as much of one as `authenticate_ldap` touches.

    `email=None` is an entry with no such attribute at all, and `email=""` is
    the attribute present and empty. ldap3 gives those two different shapes,
    `item in entry` being False for the first and `.value` being None for the
    second, and the app has to reduce both to "the directory named no address".
    """

    def __init__(
        self,
        dn: str,
        username: str,
        groups: list[str],
        attribute: str = "uid",
        email: str | None = None,
        email_attribute: str = "mail",
    ):
        self.entry_dn = dn
        self._username = username
        self._attribute = attribute
        self.memberOf = SimpleNamespace(values=groups)
        self._has_groups = bool(groups)
        self._email = email
        self._email_attribute = email_attribute

    def __contains__(self, item: str) -> bool:
        if item == "memberOf":
            return self._has_groups
        return item == self._email_attribute and self._email is not None

    def __getitem__(self, item: str) -> SimpleNamespace:
        if item == self._attribute:
            return SimpleNamespace(value=self._username)
        if item == self._email_attribute and self._email is not None:
            return SimpleNamespace(value=self._email or None)
        raise KeyError(item)


class FakeConnection:
    """Stands in for an ldap3 Connection.

    `bind_results` is consumed in order: the first bind is the service account
    searching, the second is the member proving their password.
    """

    def __init__(self, *, bind_results: list[bool], entries: list[FakeEntry]):
        self._bind_results = list(bind_results)
        self.entries: list[FakeEntry] = []
        self._available = entries
        #: The shape ldap3 leaves after an operation, read for a referral.
        self.result = {"result": 0, "description": "success"}
        self.searched_filter: str | None = None
        #: What the search asked the directory for. Recorded because the
        #: shipped default must not add an attribute to it: a test asserting
        #: only the stored address would pass while every deployment's search
        #: had quietly grown a field.
        self.searched_attributes: list[str] | None = None

    def __enter__(self) -> FakeConnection:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def bind(self) -> bool:
        return self._bind_results.pop(0) if self._bind_results else False

    def search(self, search_base: str, search_filter: str, attributes: list[str]) -> None:
        self.searched_filter = search_filter
        self.searched_attributes = list(attributes)
        self.entries = self._available


def install_directory(monkeypatch, connections: list[FakeConnection]) -> list[FakeConnection]:
    """Hand out the given connections, in order, to each _connect() call."""
    handed_out: list[FakeConnection] = []
    queue = list(connections)

    def fake_connect(user: str | None = None, password: str | None = None) -> FakeConnection:
        connection = queue.pop(0)
        connection.bound_as = (user, password)  # type: ignore[attr-defined]
        handed_out.append(connection)
        return connection

    monkeypatch.setattr(auth_backends, "_connect", fake_connect)
    return handed_out


def directory_with(
    monkeypatch,
    *,
    groups: list[str] | None = None,
    user_bind: bool = True,
    email: str | None = None,
    email_attribute: str = "mail",
):
    entry = FakeEntry(
        "uid=kim,ou=people,dc=example,dc=org",
        "kim",
        groups or [],
        email=email,
        email_attribute=email_attribute,
    )
    return install_directory(
        monkeypatch,
        [
            FakeConnection(bind_results=[True], entries=[entry]),
            FakeConnection(bind_results=[user_bind], entries=[]),
        ],
    )


def proxy_headers(username: str, groups: str | None = None) -> dict[str, str]:
    """The headers an upstream proxy sets to assert who the caller is.

    Spelled by `config` rather than written out, so a test does not keep
    passing against a header name the app no longer reads.
    """
    from config import proxy_groups_header, proxy_user_header

    headers = {proxy_user_header(): username}
    if groups is not None:
        headers[proxy_groups_header()] = groups
    return headers


def enable_google_books(db: Any, key: str = "a-test-key") -> None:
    """Switch Google Books on and give it a key, so it is actually asked.

    **Both, because either alone leaves it unasked**, and that is the point
    rather than a setup detail. `settings_store.catalogue_sources` conjoins the
    provider list with whether a source can answer, so a test that mocks
    `googleapis.com` and never sets these gets no request at all.

    Four tests needed this when the conjunction arrived, and every one of them
    had been passing on the defect: they asserted that a lookup falls back to
    Google **with the feature switched off and no key stored**, which is exactly
    the request that should never have been made. Two review seats found that
    hole independently. The tests still assert the fallback; they now configure
    the source first, which is what a library that wants the fallback does.
    """
    import credentials
    import settings_store
    from enums import SettingKey

    # The key is a sealed secret, so it needs an encryption key to be stored;
    # the conftest's `forget_the_encryption_key` removes this one again.
    if credentials.key_material() is None:
        credentials.store_key(credentials.generate_phrase())
    settings_store.set_value(db, SettingKey.GOOGLE_BOOKS_ENABLED, "true")
    settings_store.set_value(db, SettingKey.GOOGLE_BOOKS_API_KEY, key)


def sealed_before_the_origin_was_bound(material: bytes, source: str, secret: str) -> str:
    """A `v1` envelope, exactly as `credentials.seal` wrote one before `v2`.

    **The one definition of what the old scheme was**, wanted by the tests that
    cover the migration path and by the one that covers restoring an archive
    taken before it. Reconstructed rather than captured, because the generation
    tag is a function of the key and every test generates its own.

    The associated data is the old scheme's verbatim: the version, the
    generation, and a purpose string with no origin in it. It is written out
    rather than built from `credentials._purpose`, which is the point: this
    stays what `v1` was when that function changes again.
    """
    import secrets

    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    import credentials

    generation = credentials.generation_of_key(material)
    associated = f"v1.{generation}.endpaper/v1/catalogue-credential/{source}".encode()
    nonce = secrets.token_bytes(12)
    box = AESGCM(credentials._expand(material, credentials._ENCRYPTION_INFO, 32))
    sealed = box.encrypt(nonce, secret.encode("utf-8"), associated)
    return ".".join(("v1", generation, credentials._b64(nonce), credentials._b64(sealed)))


# ── Certificates ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Issued:
    """A server certificate and its key, as PEM files a listener loads."""

    certificate: Path
    key: Path


@dataclass(frozen=True)
class Authority:
    name: str
    key: ec.EllipticCurvePrivateKey
    certificate: x509.Certificate
    pem: Path


def an_authority(name: str, into: Path) -> Authority:
    """A self signed CA carrying the extensions strict verification requires,
    written to a PEM file under `into`.

    Python's default context sets strict X509 checking, which refuses a CA with
    no key usage and a leaf with no authority key identifier. Without them every
    arm here would fail on the fixture rather than on the property.
    """
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = dt.datetime.now(dt.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    pem = into / f"{name.replace(' ', '-')}.pem"
    pem.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    return Authority(name, key, certificate, pem)


def issue_certificate(
    authority: Authority, names: Sequence[x509.GeneralName], into: Path, stem: str
) -> Issued:
    """A server certificate from `authority` naming `names` in its subjectAltName,
    and nothing in its subject that a check would read as a host name."""
    key = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "directory")]))
        .issuer_name(authority.certificate.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(authority.key.public_key()),
            critical=False,
        )
        .sign(authority.key, hashes.SHA256())
    )
    certificate_path = into / f"{stem}.pem"
    key_path = into / f"{stem}.key"
    certificate_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return Issued(certificate_path, key_path)


class VirtualClock:
    """Time that passes only when the event loop would otherwise wait.

    **A bound measured on the wall clock is a bound on the scheduler too.** Under
    a CPU limit the trickle guard read `1.4995 < 1.4` and
    `1.8928 < 1.4` on code that was correct. Here every sleep and every
    `asyncio.timeout` lands at exactly the instant it was scheduled for, so a
    throttled run and an idle one take the same path.

    The loop it drives has no real I/O to wait on, because respx answers inside
    the transport. Work handed to a thread may be overtaken by the next timer
    rather than waited for, so a test that hands one off is not deterministic
    here and must not use this clock. Time spent blocking the loop's own thread
    does not advance it either, so a blocking call on the path, which the wall
    clock bounds this replaced would have caught, is invisible here.
    """

    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def loop(self) -> asyncio.AbstractEventLoop:
        clock = self

        class Selector(selectors.DefaultSelector):
            def select(self, timeout: float | None = None):
                ready = super().select(0)
                if ready or timeout == 0:
                    return ready
                if timeout is None:
                    raise RuntimeError("the loop is idle with no timer to advance to")
                clock.now += timeout
                return []

        class Loop(asyncio.SelectorEventLoop):
            def time(self) -> float:
                return clock.now

        return Loop(Selector())


def store_plaintext(db: Any, key: Any, value: str) -> None:
    """A settings row written as a deployment with no key wrote one before secrets were sealed.

    Straight onto the table, because `settings_store.set_value` refuses exactly this.
    """
    from models import Setting

    db.merge(Setting(key=key.value, value=value))
    db.commit()


def a_private_copy_of(client: Any, headers: dict[str, str], db: Any, book_id: int) -> int:
    """A private copy of the public Book `book_id`, by the same member: one
    instance, two audiences, so an edit of the shared description from the copy
    would reach the public Book and is refused (`routers.books`, owner, Q207)."""
    from sqlalchemy import update

    from models import Book

    res = client.post(f"/api/books/{book_id}/copies", json={}, headers=headers)
    assert res.status_code == 201, res.text
    copy: int = res.json()["id"]
    db.execute(update(Book).where(Book.id == copy).values(is_private=True))
    db.commit()
    return copy


#: A package document as a reading system finds one: prefixed Dublin Core, a
#: default OPF namespace, one chapter in the reading order.
EPUB_PACKAGE = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
    '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
    '<dc:identifier id="id">urn:uuid:1</dc:identifier><dc:title>Faust</dc:title></metadata>'
    '<manifest><item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/></manifest>'
    '<spine><itemref idref="c1"/></spine></package>'
)


def epub_bytes(package: str = EPUB_PACKAGE, chapter: bytes = b"<html>Habe nun, ach!</html>") -> bytes:
    """A small EPUB: the stored mimetype first, the container, the package and a chapter."""

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        archive.writestr(
            "META-INF/container.xml",
            '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
            '<rootfiles><rootfile full-path="OEBPS/content.opf" '
            'media-type="application/oebps-package+xml"/></rootfiles></container>',
            compress_type=zipfile.ZIP_DEFLATED,
        )
        archive.writestr("OEBPS/content.opf", package, compress_type=zipfile.ZIP_DEFLATED)
        archive.writestr("OEBPS/c1.xhtml", chapter, compress_type=zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


def declaring(content: bytes, name: str, *, size: int | None = None, method: int | None = None) -> bytes:
    """`content` with `name`'s central directory record declaring another size or method.

    `zipfile` reads both from that record alone, so the archive still opens and
    no byte of the entry changes.
    """
    data = bytearray(content)
    record = data.rindex(b"PK\x01\x02", 0, data.rindex(name.encode()))
    if size is not None:
        struct.pack_into("<I", data, record + 24, size)
    if method is not None:
        struct.pack_into("<H", data, record + 10, method)
    return bytes(data)


def pdf_bytes(
    pages: int = 3, *, xmp: str | None = None, password: str | None = None, font: str = "/F1"
) -> bytes:
    """A small PDF whose every page draws `Page <n>` from a compressed content stream.

    `font` names the pages' font; `xmp` is a packet of the file's own;
    `password` encrypts it, with an empty user password, as a file a reader
    opens unasked but cannot change.
    """
    writer = PdfWriter()
    for n in range(1, pages + 1):
        page = writer.add_blank_page(width=420, height=595)
        face = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Times-Roman"),
            }
        )
        fonts = DictionaryObject({NameObject(font): writer._add_object(face)})
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts})
        content = DecodedStreamObject()
        content.set_data(f"BT {font} 12 Tf 72 500 Td (Page {n}) Tj ET".encode())
        page[NameObject("/Contents")] = writer._add_object(content.flate_encode())
    if xmp is not None:
        writer.xmp_metadata = xmp.encode()
    if password is not None:
        writer.encrypt(user_password="", owner_password=password, algorithm="RC4-128")
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def a_pickup(
    db: Any,
    book_id: int,
    state: PickupState = PickupState.REQUESTED,
    *,
    expires_at: dt.datetime | None = None,
    patron_id: int | None = None,
    user_id: int | None = None,
) -> Any:
    """A pickup of `book_id`, committed, held for one borrower: the patron, the
    account, or the name "Kim" when neither is given.

    A `ready` row with no date is given one a week ahead, and a closed one a
    `closed_at`, because the table's checks refuse either without. Written to
    the table directly: no door files a pickup until phase 3, and the readers
    under test only read the row.
    """
    from models import Pickup

    now = dt.datetime.now(dt.UTC).replace(tzinfo=None)
    if state is PickupState.READY and expires_at is None:
        expires_at = now + dt.timedelta(days=7)
    row = Pickup(
        book_id=book_id,
        source=PickupSource.DESK,
        state=state,
        expires_at=expires_at,
        closed_at=None if state in LIVE_PICKUP_STATES else now,
        loaned_to_patron_id=patron_id,
        loaned_to_user_id=user_id,
        loaned_to_name=None if patron_id or user_id else "Kim",
    )
    db.add(row)
    db.commit()
    return row


def licensed(db: Any, book_id: int, key: str = "v1") -> Any:
    """Book `book_id` made a vendor's licensed ebook of a new record set, committed.

    Written to the rows directly, as `ck_books_record_set_is_nobodys` and
    `ck_books_licensed_is_a_sets` want it: no adder, public, licensed, an
    ebook, and the set named with its key. No door creates a set Book until
    the loading phase of ticket 896, which writes every one an ebook, and the
    readers under test only read the row.
    """
    from enums import BookFormat, OwnershipStatus
    from models import Book, RecordSet

    record_set = RecordSet(name=f"Vendor {book_id}")
    db.add(record_set)
    db.flush()
    book = db.get(Book, book_id)
    book.added_by_user_id = None
    book.is_private = False
    book.format = BookFormat.EBOOK
    book.ownership = OwnershipStatus.LICENSED
    book.record_set_id = record_set.id
    book.record_set_key = key
    db.commit()
    return book


def a_minute_ago() -> dt.datetime:
    """Naive UTC a minute back: a `ready` pickup dated so has lapsed by its date alone."""
    return dt.datetime.now(dt.UTC).replace(tzinfo=None) - dt.timedelta(minutes=1)


class _Rendered(logging.Handler):
    """Renders each record as JSON while it is emitted, inside the request it belongs to."""

    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.setFormatter(logs.formatter_for(LogFormat.JSON))
        self.records: list[dict[str, Any]] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(json.loads(self.format(record)))


@contextmanager
def rendered_records() -> Iterator[list[dict[str, Any]]]:
    """Every record the root logger handles inside the block, as the JSON rendering wrote it.

    Rendered at emit time rather than read off `caplog`, because the request context is
    read when a record is rendered and is closed by the time a test reads `caplog`.
    """
    root = logging.getLogger()
    handler = _Rendered()
    level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    try:
        yield handler.records
    finally:
        root.removeHandler(handler)
        root.setLevel(level)


#: The `logger` methods that write a record.
_LOGGER_METHODS = frozenset({"debug", "info", "warning", "error", "exception", "critical"})


@dataclass(frozen=True)
class LoggedValue:
    """One value a log line in a module writes, as its source spells it."""

    #: The module's file name and the value's line, such as `covers.py:787`.
    site: str
    source: str
    #: Whether it is a bare name or a dotted name, which is how a URL passed raw is spelt.
    bare: bool


def logged_values(module: ModuleType) -> list[LoggedValue]:
    """Every value a log line in `module` writes: each argument after a `logger` call's
    message, and each keyword field of a `logs.event` call, both branches of a
    conditional counted. Read off the module's source, so a new line is covered unlisted."""
    path = Path(str(module.__file__))
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            for written in _written_by(node):
                for value in _branches(written):
                    site = f"{path.name}:{value.lineno}"
                    found.append(LoggedValue(site, ast.unparse(value), _is_bare(value)))
    return found


def _written_by(call: ast.Call) -> list[ast.expr]:
    """What `call` writes into a record, when it is a `logger` call or `logs.event`."""
    assert isinstance(call.func, ast.Attribute)
    if ast.unparse(call.func) == "logs.event":
        return [keyword.value for keyword in call.keywords if keyword.arg is not None]
    if ast.unparse(call.func.value) == "logger" and call.func.attr in _LOGGER_METHODS:
        return call.args[1:]
    return []


def _branches(value: ast.expr) -> list[ast.expr]:
    if isinstance(value, ast.IfExp):
        return [*_branches(value.body), *_branches(value.orelse)]
    return [value]


def _is_bare(value: ast.expr) -> bool:
    if isinstance(value, ast.Attribute):
        return _is_bare(value.value)
    return isinstance(value, ast.Name)
