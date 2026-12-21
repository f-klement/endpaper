"""The FastAPI application: startup and seeding, the middleware and routers it mounts, the health
check, and the frontend it serves.
"""

import asyncio
import contextlib
import logging
import os
from collections.abc import AsyncIterator, Iterable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeoutError
from pathlib import Path
from typing import Any, Final, NamedTuple

import anyio.to_thread
from fastapi import APIRouter, Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.routing import APIRoute
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.orm import Session as DBSession
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import BaseRoute
from starlette.types import Scope

import ageing
import book_columns
import kosync as kosync_protocol
import lcp_licences
import lifecycle
import logs
import metadata
import notifications
import open_access
import patron_access
import printing as print_queue
import readwise as readwise_pull
import refusals
import registry
import reports
import scheduled_backups
import settings_store
import sip2_listener
import snapshots
import tallies
import targets
from accounts import now
from auth import get_current_user, is_station_route
from config import (
    DATA_DIR,
    STATIC_DIR,
    cors_origins,
    ensure_data_dirs,
    log_format,
    log_level,
    overdue_ticker_enabled,
    readwise_ticker_enabled,
    serve_frontend,
    validate_auth_config,
    validate_backup_dir,
    validate_secret_key,
)
from database import engine
from dependencies import DbSession, refuse_a_nul
from enums import TagCategory, TagKey
from errors import AnswerUnhandledErrors, register_error_handlers, wants_html
from middleware import BodySizeLimitMiddleware, SecurityHeadersMiddleware
from models import CatalogueTarget, Tag

# `collections` here is `routers/collections.py`, not the standard library's.
# The `from collections.abc import ...` above binds only the names it lists, so
# the two coexist; writing `collections.abc` anywhere in this module would not.
from routers import (
    added_catalogues,
    auth,
    backup,
    books,
    collections,
    covers,
    digital_copies,
    digital_loans,
    fees,
    imports,
    kosync,
    labels,
    lcp,
    library,
    loans,
    mail_texts,
    news,
    oai,
    opds,
    openathens,
    patron,
    patron_validation,
    patrons,
    printing,
    public,
    purchase_suggestions,
    reader_apps,
    readwise,
    record_reports,
    record_sets,
    settings,
    sru,
    stations,
    statistics,
    stats,
    stocktakes,
    users,
    visit,
    welcome,
)
from routers import open_access as open_access_runs
from schema import upgrade_to_head

# Once, at import: uvicorn configures its own loggers before it imports this module, so
# this is the configuration that stands. See `logs`.
logs.configure(log_format(), log_level())
# httpx logs every request at INFO with its full URL, and three of this app's URLs carry a
# secret: the Telegram bot token is a path segment, the Google Books key is a query
# parameter, and a webhook URL may carry one in its path or query. At INFO each reached
# the log verbatim on every request, success included. In the installed versions httpx
# logs nothing but that request line and httpcore nothing above DEBUG, failures arriving
# as exceptions, so WARNING switches both off entirely. What that costs is the one record
# of every outbound request, and raising the root to DEBUG does not bring it back; the
# app's own lines name the host for Telegram and the webhook, and a URL without its
# query for Google Books. Removing this puts the secrets back in the log, which the token
# tests in test_notifications.py and test_google_books.py read at DEBUG.
for _library in ("httpx", "httpcore"):
    logging.getLogger(_library).setLevel(logging.WARNING)
logger = logging.getLogger("endpaper")


class PredefinedTag(NamedTuple):
    """One entry in the curated vocabulary: what it is, what it is called, where it files.

    `key` is the identity and `name` is only the English name. The two are
    separate so a name can be corrected without a library's German tags
    silently changing which translation they get, and so a household that
    renamed a row can be told apart from one that did not. See `TagKey`.
    """

    key: TagKey
    name: str
    category: TagCategory


PREDEFINED_TAGS: list[PredefinedTag] = [
    # The vocabulary a library gets before it has typed anything, which is
    # the whole reason for having a curated list at all (Jelu and Openreads
    # make every tag free-form and start empty).
    #
    # **Additive only.** `seed_tags()` matches on name and skips what exists,
    # so a tag can be added here freely and it appears at the next restart.
    # Renaming or recategorising one needs a migration, because seeding alone
    # would leave the old row in place and insert a second beside it. That has
    # already happened once: see 95b6a61d6668.
    #
    # **A tag added here needs three things, not one**: a `TagKey` member, an
    # entry below, and a German name in `frontend/src/i18n/tagNames.ts`. The
    # third is a compile error if it is missing, because that table is typed
    # `Record<TagKey, string>` against the generated client. Regenerate it
    # (`bun run api:generate`) or the new key is not in the union yet.
    #
    # Long on purpose. A picker of thirty tags is a list; a picker of a hundred
    # and thirty is a vocabulary, and it is why the categories collapse in the
    # UI rather than all being on screen at once.
    # ── Type: what kind of thing it is ──────────────────────────────────────
    PredefinedTag(TagKey.FICTION, "Fiction", TagCategory.TYPE),
    PredefinedTag(TagKey.NON_FICTION, "Non-Fiction", TagCategory.TYPE),
    PredefinedTag(TagKey.REFERENCE, "Reference", TagCategory.TYPE),
    PredefinedTag(TagKey.TEXTBOOK, "Textbook", TagCategory.TYPE),
    PredefinedTag(TagKey.ANTHOLOGY, "Anthology", TagCategory.TYPE),
    PredefinedTag(TagKey.COMICS, "Comics", TagCategory.TYPE),
    PredefinedTag(TagKey.MANGA, "Manga", TagCategory.TYPE),
    PredefinedTag(TagKey.PLAY, "Play", TagCategory.TYPE),
    PredefinedTag(TagKey.ESSAYS, "Essays", TagCategory.TYPE),
    PredefinedTag(TagKey.PICTURE_BOOK, "Picture Book", TagCategory.TYPE),
    # ── Genre: fiction ──────────────────────────────────────────────────────
    PredefinedTag(TagKey.ADVENTURE, "Adventure", TagCategory.GENRE),
    PredefinedTag(TagKey.CLASSIC, "Classic", TagCategory.GENRE),
    PredefinedTag(TagKey.CONTEMPORARY_FICTION, "Contemporary Fiction", TagCategory.GENRE),
    PredefinedTag(TagKey.CRIME, "Crime", TagCategory.GENRE),
    PredefinedTag(TagKey.DETECTIVE, "Detective", TagCategory.GENRE),
    PredefinedTag(TagKey.DYSTOPIAN, "Dystopian", TagCategory.GENRE),
    PredefinedTag(TagKey.EPIC_FANTASY, "Epic Fantasy", TagCategory.GENRE),
    PredefinedTag(TagKey.FAIRY_TALES, "Fairy Tales", TagCategory.GENRE),
    PredefinedTag(TagKey.FANTASY, "Fantasy", TagCategory.GENRE),
    PredefinedTag(TagKey.FOLKLORE, "Folklore", TagCategory.GENRE),
    PredefinedTag(TagKey.GOTHIC, "Gothic", TagCategory.GENRE),
    PredefinedTag(TagKey.GRAPHIC_NOVEL, "Graphic Novel", TagCategory.GENRE),
    PredefinedTag(TagKey.HISTORICAL_FICTION, "Historical Fiction", TagCategory.GENRE),
    PredefinedTag(TagKey.HORROR, "Horror", TagCategory.GENRE),
    PredefinedTag(TagKey.HUMOUR, "Humour", TagCategory.GENRE),
    PredefinedTag(TagKey.LITERARY_FICTION, "Literary Fiction", TagCategory.GENRE),
    PredefinedTag(TagKey.MAGICAL_REALISM, "Magical Realism", TagCategory.GENRE),
    PredefinedTag(TagKey.MYSTERY, "Mystery", TagCategory.GENRE),
    PredefinedTag(TagKey.MYTHOLOGY, "Mythology", TagCategory.GENRE),
    PredefinedTag(TagKey.NOIR, "Noir", TagCategory.GENRE),
    PredefinedTag(TagKey.PARANORMAL, "Paranormal", TagCategory.GENRE),
    PredefinedTag(TagKey.POETRY, "Poetry", TagCategory.GENRE),
    PredefinedTag(TagKey.POST_APOCALYPTIC, "Post-Apocalyptic", TagCategory.GENRE),
    PredefinedTag(TagKey.ROMANCE, "Romance", TagCategory.GENRE),
    PredefinedTag(TagKey.SATIRE, "Satire", TagCategory.GENRE),
    PredefinedTag(TagKey.SCIENCE_FICTION, "Science Fiction", TagCategory.GENRE),
    PredefinedTag(TagKey.SHORT_STORIES, "Short Stories", TagCategory.GENRE),
    PredefinedTag(TagKey.SPACE_OPERA, "Space Opera", TagCategory.GENRE),
    PredefinedTag(TagKey.SPECULATIVE_FICTION, "Speculative Fiction", TagCategory.GENRE),
    PredefinedTag(TagKey.SPY_FICTION, "Spy Fiction", TagCategory.GENRE),
    PredefinedTag(TagKey.STEAMPUNK, "Steampunk", TagCategory.GENRE),
    PredefinedTag(TagKey.SUSPENSE, "Suspense", TagCategory.GENRE),
    PredefinedTag(TagKey.THRILLER, "Thriller", TagCategory.GENRE),
    PredefinedTag(TagKey.URBAN_FANTASY, "Urban Fantasy", TagCategory.GENRE),
    PredefinedTag(TagKey.WAR, "War", TagCategory.GENRE),
    PredefinedTag(TagKey.WESTERN, "Western", TagCategory.GENRE),
    # ── Genre: non-fiction ──────────────────────────────────────────────────
    PredefinedTag(TagKey.ANTHROPOLOGY, "Anthropology", TagCategory.GENRE),
    PredefinedTag(TagKey.ARCHAEOLOGY, "Archaeology", TagCategory.GENRE),
    PredefinedTag(TagKey.ARCHITECTURE, "Architecture", TagCategory.GENRE),
    PredefinedTag(TagKey.ART, "Art", TagCategory.GENRE),
    PredefinedTag(TagKey.ASTRONOMY, "Astronomy", TagCategory.GENRE),
    PredefinedTag(TagKey.AUTOBIOGRAPHY, "Autobiography", TagCategory.GENRE),
    PredefinedTag(TagKey.BIOGRAPHY, "Biography", TagCategory.GENRE),
    PredefinedTag(TagKey.BIOLOGY, "Biology", TagCategory.GENRE),
    PredefinedTag(TagKey.BUSINESS, "Business", TagCategory.GENRE),
    PredefinedTag(TagKey.CHEMISTRY, "Chemistry", TagCategory.GENRE),
    PredefinedTag(TagKey.COMPUTING, "Computing", TagCategory.GENRE),
    PredefinedTag(TagKey.COOKING, "Cooking", TagCategory.GENRE),
    PredefinedTag(TagKey.DESIGN, "Design", TagCategory.GENRE),
    PredefinedTag(TagKey.DIARIES_AND_LETTERS, "Diaries and Letters", TagCategory.GENRE),
    PredefinedTag(TagKey.ECONOMICS, "Economics", TagCategory.GENRE),
    PredefinedTag(TagKey.EDUCATION, "Education", TagCategory.GENRE),
    PredefinedTag(TagKey.ENVIRONMENT, "Environment", TagCategory.GENRE),
    PredefinedTag(TagKey.ETHICS, "Ethics", TagCategory.GENRE),
    PredefinedTag(TagKey.FEMINISM, "Feminism", TagCategory.GENRE),
    PredefinedTag(TagKey.FILM_AND_TV, "Film and TV", TagCategory.GENRE),
    PredefinedTag(TagKey.FINANCE, "Finance", TagCategory.GENRE),
    PredefinedTag(TagKey.GARDENING, "Gardening", TagCategory.GENRE),
    PredefinedTag(TagKey.GEOGRAPHY, "Geography", TagCategory.GENRE),
    PredefinedTag(TagKey.HEALTH_AND_FITNESS, "Health and Fitness", TagCategory.GENRE),
    PredefinedTag(TagKey.HISTORY, "History", TagCategory.GENRE),
    PredefinedTag(TagKey.JOURNALISM, "Journalism", TagCategory.GENRE),
    PredefinedTag(TagKey.LANGUAGE, "Language", TagCategory.GENRE),
    PredefinedTag(TagKey.LAW, "Law", TagCategory.GENRE),
    PredefinedTag(TagKey.LINGUISTICS, "Linguistics", TagCategory.GENRE),
    PredefinedTag(TagKey.MATHEMATICS, "Mathematics", TagCategory.GENRE),
    PredefinedTag(TagKey.MEDICINE, "Medicine", TagCategory.GENRE),
    PredefinedTag(TagKey.MEMOIR, "Memoir", TagCategory.GENRE),
    PredefinedTag(TagKey.MUSIC, "Music", TagCategory.GENRE),
    PredefinedTag(TagKey.NATURE, "Nature", TagCategory.GENRE),
    PredefinedTag(TagKey.PARENTING, "Parenting", TagCategory.GENRE),
    PredefinedTag(TagKey.PHILOSOPHY, "Philosophy", TagCategory.GENRE),
    PredefinedTag(TagKey.PHOTOGRAPHY, "Photography", TagCategory.GENRE),
    PredefinedTag(TagKey.PHYSICS, "Physics", TagCategory.GENRE),
    PredefinedTag(TagKey.POLITICS, "Politics", TagCategory.GENRE),
    PredefinedTag(TagKey.POPULAR_SCIENCE, "Popular Science", TagCategory.GENRE),
    PredefinedTag(TagKey.PSYCHOLOGY, "Psychology", TagCategory.GENRE),
    PredefinedTag(TagKey.RELIGION, "Religion", TagCategory.GENRE),
    PredefinedTag(TagKey.SCIENCE, "Science", TagCategory.GENRE),
    PredefinedTag(TagKey.SELF_HELP, "Self-Help", TagCategory.GENRE),
    PredefinedTag(TagKey.SOCIOLOGY, "Sociology", TagCategory.GENRE),
    PredefinedTag(TagKey.SPORTS, "Sports", TagCategory.GENRE),
    PredefinedTag(TagKey.TECHNOLOGY, "Technology", TagCategory.GENRE),
    PredefinedTag(TagKey.THEATRE, "Theatre", TagCategory.GENRE),
    PredefinedTag(TagKey.TRAVEL, "Travel", TagCategory.GENRE),
    PredefinedTag(TagKey.TRUE_CRIME, "True Crime", TagCategory.GENRE),
    PredefinedTag(TagKey.URBANISM, "Urbanism", TagCategory.GENRE),
    PredefinedTag(TagKey.WINE_AND_DRINK, "Wine and Drink", TagCategory.GENRE),
    # ── Age: who it is for ──────────────────────────────────────────────────
    PredefinedTag(TagKey.BABY_AND_TODDLER, "Baby and Toddler (0-3)", TagCategory.AGE),
    PredefinedTag(TagKey.CHILDREN, "Children (0-8)", TagCategory.AGE),
    PredefinedTag(TagKey.EARLY_READER, "Early Reader (5-8)", TagCategory.AGE),
    PredefinedTag(TagKey.MIDDLE_GRADE, "Middle Grade (8-12)", TagCategory.AGE),
    PredefinedTag(TagKey.YOUNG_ADULT, "Young Adult (13-18)", TagCategory.AGE),
    PredefinedTag(TagKey.NEW_ADULT, "New Adult (18-25)", TagCategory.AGE),
    PredefinedTag(TagKey.ADULT, "Adult", TagCategory.AGE),
]


# ── Schema management ─────────────────────────────────────────────────────────
#
# Migrations live in migrations/versions and are applied by schema.py.


def seed_tags() -> None:
    """Insert any predefined tag that is missing. Idempotent, so a restart
    never duplicates and a tag deleted by hand comes back.

    Only these carry `is_predefined`. A tag the library invented is left
    alone here, which is the whole reason the flag exists: without it a
    restart would either delete their tags or adopt them.

    **Still matched on name, not on key**, which is what keeps this idempotent
    for the library that renamed a seeded tag: that row lost its key in the
    migration and is theirs now, and matching on key would find the vocabulary
    short and insert an English second copy beside their own word. The key is
    written on the rows this inserts, and set on the rows the migration
    recognised. Nothing here ever writes one onto a row that lacks it.
    """
    with DBSession(engine) as db:
        existing = {name for (name,) in db.query(Tag.name).all()}
        for key, name, category in PREDEFINED_TAGS:
            if name not in existing:
                db.add(Tag(key=key, name=name, category=category, is_predefined=True))
        db.commit()


def seed_catalogue_targets() -> None:
    """Reconcile the seeded catalogue rows against `targets.SEEDED`.

    **Reconciles rather than only inserting, which is where this differs from
    `seed_tags` above.** A tag a library renamed is theirs, so that one never
    updates. A seeded target is not theirs: a library's edit of one is a
    `CatalogueTargetFork` overlay, never this row, so a corrected constant
    reaches the table instead of drifting from it in silence.

    **Only seeded keys are touched.** A typed row's key is `added_` plus hex,
    in no `CatalogueSource`, so this neither updates nor deletes one. A row
    keyed by a seeded source with `is_seeded = 0`, the escape an archive could
    once write, is refused by `ck_catalogue_targets_kind` before it lands, and
    this sets the flag on every seeded row it writes regardless.

    **A restore is the reason this runs at all.** `backup.restore` deletes every
    row and reinserts only what the archive holds, so an archive written before
    the table existed leaves it empty. This refills it.

    **`metadata.resolve` here validates the constants, not the rows**: it runs
    over `targets.SEEDED` before a row is looked at, so it fails the boot when
    the code disagrees with itself and says nothing about what is in the table.
    What validates a seeded row is the CHECK constraints, the only place a Core
    insert can be refused; a typed row is read back into a `Target` by
    `added.with_added`, which skips and reports one `resolve` refuses.
    """
    with DBSession(engine) as db:
        rows = {row.source: row for row in db.query(CatalogueTarget).all()}
        for source, target in targets.SEEDED.items():
            metadata.resolve(target)
            row = rows.get(source.value)
            fields = {
                "rank": target.rank,
                "transport": target.transport.value,
                "base_url": target.base_url,
                "reader": target.reader.value,
                "answers_lookup": target.answers_lookup,
                "answers_search": target.answers_search,
                "metered": target.metered,
                "needs_key": target.needs_key,
                "sru_version": target.sru_version,
                "query_parameter": target.query_parameter,
                "query_language": (target.query_language.value if target.query_language else None),
                "record_schema": target.record_schema,
                "record_charset": (target.record_charset.value if target.record_charset else None),
                "isbn_index": target.isbn_index,
                "isbn_attribute": target.isbn_attribute,
                "title_index": target.title_index,
                "title_query_shape": (target.title_query_shape.value if target.title_query_shape else None),
                "lookup_records": target.lookup_records,
                "retries_as_isbn10": target.retries_as_isbn10,
                "search_multiplier": target.search_multiplier,
                "search_cap": target.search_cap,
                "refuses_component_parts": target.refuses_component_parts,
                "requires_isbn_claim": target.requires_isbn_claim,
                "reads_author_identifiers": target.reads_author_identifiers,
                "timeout_seconds": target.timeout_seconds,
                "is_seeded": True,
            }
            if row is None:
                db.add(CatalogueTarget(source=source.value, **fields))
            else:
                for name, value in fields.items():
                    setattr(row, name, value)
        # The registry's entries are constants too, so a disagreement among them
        # fails the boot the same way. They have no row: `registry` says why.
        for entry in registry.ENTRIES.values():
            metadata.resolve(entry.target)
        db.commit()


def seal_plaintext_secrets() -> None:
    """Seal any settings secret still in plaintext, when this start has a key.

    The case it covers is a key that arrived with no route seeing it: set in the
    environment or a key file between two starts, over secrets written while there
    was none. The owner's rule is that such a secret stays readable until a key
    exists and is sealed once one does; without a key this does nothing.
    """
    with DBSession(engine) as db:
        sealed = settings_store.seal_plaintext_secrets(db)
    if sealed:
        logger.info(
            "Sealed %d settings secrets written before this deployment had a key",
            sealed,
            extra=logs.event("setting_secrets.sealed", count=sealed),
        )


def init_db() -> None:
    # Checked before anything else: booting production with the example
    # signing key means every session token is forgeable.
    validate_secret_key()
    validate_auth_config()
    validate_backup_dir()
    ensure_data_dirs()
    # Alembic owns the schema, including creating it from nothing. There is no
    # create_all() here on purpose: two things that both create tables is how
    # a database ends up in a shape no migration accounts for.
    upgrade_to_head()
    seed_tags()
    seed_catalogue_targets()
    seal_plaintext_secrets()


init_db()


# ── App ───────────────────────────────────────────────────────────────────────


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Start the overdue and Readwise tickers and the SIP2 listener with the app, and stop them with it.

    One task, started here rather than from a module-level `create_task`,
    because there is no running event loop at import time and because a task
    nobody holds a reference to can be garbage collected mid-await.

    The overdue ticker is handed `patron_access.purge` here, because
    `notifications` importing `patron_access` is an import cycle
    (`notifications.ticker` says which), and `snapshots.catch_up`, the month
    end snapshots, for the same reason: `snapshots` reaches `notifications`
    through `fees`. `tallies.forget_search_terms`, the search term prune, and
    `printing.purge`, the print jobs past their week, are handed in beside
    them so each beats under its own name. The LCP licence poll
    is handed in as a chore, awaited on the loop, since it asks the library's
    Status Server (`lcp_licences.poll`). The scheduled reports (`reports.tick`)
    are a chore too, since they send, handed in for the same reason: `reports`
    reads `analytics`, which imports `notifications`. The daily archive
    (`scheduled_backups.tick`) is a chore as well, so its build runs off the loop.

    The print ticker (`notifications.print_ticker`) runs beside it each minute
    under the same switch, handed `routers.printing.release_due` and
    `stranded_count`, since the label stocks and the devices are read above it.

    Cancelled on shutdown and awaited. Without the await the interpreter can
    exit while the task is between statements, which surfaces as a
    "Task was destroyed but it is pending" on every container stop.

    An admin's open access run, started by a request rather than here, is
    cancelled and forgotten the same way (`open_access.shut_down`): it is held
    in memory only, so a restart ends it.

    Off entirely when `ENABLE_OVERDUE_TICKER=false`, which is what the test
    suite sets and what a deployment running the digest from cron sets; the
    Readwise one likewise under `ENABLE_READWISE_TICKER=false`.

    The SIP2 listener runs only where `SIP2_PORT` and its certificate and key
    are set (`sip2_listener.configured`), and here in the app's process
    because the windows it spends are this process's memory.
    """
    _warn_of_several_workers()
    tasks: list[asyncio.Task[None]] = []
    if overdue_ticker_enabled():
        chores = (lcp_licences.poll, reports.tick, scheduled_backups.tick)
        purges = (
            patron_access.purge,
            snapshots.catch_up,
            tallies.forget_search_terms,
            print_queue.purge,
            ageing.move_aged,
            lifecycle.run,
        )
        ticker = notifications.ticker(*purges, chores=chores)
        tasks.append(asyncio.create_task(ticker))
        logger.info("Overdue reminder ticker started", extra=logs.event("ticker.started", ticker="overdue"))
        print_ticker = notifications.print_ticker(printing.release_due, printing.stranded_count)
        tasks.append(asyncio.create_task(print_ticker))
        logger.info("Print ticker started", extra=logs.event("ticker.started", ticker="print"))
    if readwise_ticker_enabled():
        tasks.append(asyncio.create_task(readwise_pull.ticker()))
        logger.info("Readwise ticker started", extra=logs.event("ticker.started", ticker="readwise"))

    try:
        async with sip2_listener.serving(patron_access.Sip2Door(), now):
            yield
    finally:
        for task in tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await open_access.shut_down()


def _warn_of_several_workers() -> None:
    """Warn where `WEB_CONCURRENCY` asks uvicorn for more than one worker process.

    **Each worker has its own tickers and its own open access run**, and
    uvicorn reads `WEB_CONCURRENCY` wherever `--workers` is absent, as the
    image's CMD leaves it, so an environment can raise it unseen. Then
    overdue tickers race on the same rows, and a run started on one worker is
    not the one a poll or a stop on another reaches (`docs/configuration.md`).
    """
    workers = os.environ.get("WEB_CONCURRENCY", "").strip()
    if workers.isascii() and workers.isdigit() and int(workers) > 1:
        logger.warning(
            "WEB_CONCURRENCY=%s starts several workers; the tickers and the open access run assume one",
            workers,
            extra=logs.event("workers.several", workers=workers),
        )


def custom_operation_id(route: APIRoute) -> str:
    """Use the handler's own name as the OpenAPI operationId.

    FastAPI's default mangles the path into the id, so `list_books` becomes
    `list_books_api_books_get` and the generated TypeScript client turns that
    straight into `useListBooksApiBooksGet()`. Handler names are unique across
    this app, and `assert_unique_operation_ids()` below keeps it that way.
    """
    return route.name


app = FastAPI(
    title="Endpaper",
    version="1.0.0",
    description=(
        "Catalogue, lend and track a collection of books, on the shelf and in "
        "files, shared by the people who use it."
    ),
    generate_unique_id_function=custom_operation_id,
    lifespan=lifespan,
    # FastAPI's schema route would answer without a session: `_schema` serves it
    # behind one instead. Its two viewers are gone rather than gated, because the
    # page's CSP refuses their CDN script and inline bootstrap, so neither ever
    # rendered: see `middleware._CSP`.
    openapi_url=None,
    docs_url=None,
    redoc_url=None,
    # Ahead of every route's own dependencies: see `refuse_a_nul`.
    dependencies=[Depends(refuse_a_nul)],
)

# Added first of all, so it sits innermost: a route's unhandled exception is
# answered here and never reaches Starlette's last resort, which would re-raise
# it to the server. See `errors.AnswerUnhandledErrors`. **Every middleware added
# below is outside it**, so that middleware's own crash takes the old path and
# is logged twice, once by the handler and once whole by the server.
app.add_middleware(AnswerUnhandledErrors)

# Added next, so it sits inside everything but that: the refusal still happens
# before anything reads the body, and it picks up the security and CORS headers
# of the layers around it rather than answering bare.
app.add_middleware(BodySizeLimitMiddleware)
app.add_middleware(SecurityHeadersMiddleware)

# Same-origin by default: FastAPI serves the API and the compiled frontend
# together, so no cross-origin request happens in a normal deployment. The
# previous "*" with credentials let any site make authenticated calls.
_origins = cors_origins()
if _origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

# Added last, so it sits outermost: every record a request causes, the other middleware's
# included, carries its context, and the duration is what the caller waited. See `logs.RequestLog`.
app.add_middleware(logs.RequestLog)

register_error_handlers(app)

app.include_router(auth.router)
app.include_router(backup.router)
app.include_router(books.router)
app.include_router(collections.router)
app.include_router(digital_copies.router)
app.include_router(digital_loans.router)
app.include_router(imports.router)
app.include_router(kosync.member)
# The third router answering without a session: KOReader's own protocol, at
# `/kosync` because that is the address a member types into the device. Before
# the SPA mount for the reason `/sru` is. Its refusals are the reference
# server's `message` and `code` rather than this application's `detail`, so
# they have a handler of their own, which only its routes raise to.
app.include_router(kosync.device)
app.add_exception_handler(kosync_protocol.Refused, kosync.refused_answer)
app.include_router(fees.router)
app.include_router(fees.patron_router)
app.include_router(fees.desk_router)
app.include_router(fees.receipt_router)
app.include_router(fees.refund_router)
app.include_router(labels.router)
app.include_router(lcp.router)
app.include_router(openathens.router)
app.include_router(openathens.patron_router)
# One read here answers without a session: the library's name and hours, in
# library mode alone. See `routers/library.py`.
app.include_router(library.router)
app.include_router(loans.router)
app.include_router(loans.holds)
app.include_router(loans.pickups)
app.include_router(mail_texts.router)
app.include_router(opds.router)
app.include_router(open_access_runs.router)
app.include_router(patron.router)
app.include_router(patron.session_router)
app.include_router(patron_validation.door)
app.include_router(news.router)
app.include_router(patron_validation.router)
app.include_router(patrons.router)
app.include_router(patrons.desk)
app.include_router(patrons.records)
app.include_router(patrons.registration)
# Before the SPA mount, like every router, and that matters more here than
# elsewhere: this one owns `/robots.txt`, which a build emitting one would
# otherwise be answered from disk. It is also the one router whose routes
# answer without a session, which is why its own module opens by naming the
# four rules that apply to it.
app.include_router(public.router)
app.include_router(purchase_suggestions.router)
app.include_router(readwise.router)
app.include_router(record_reports.router)
app.include_router(record_sets.router)
# The second router whose routes answer without a session, and it borrows the
# first one's gate rather than carrying its own: see `routers/sru.py`. Before
# the SPA mount for the reason `/robots.txt` is, since `/sru` is likewise a path
# outside `/api` that a build emitting a file of that name would otherwise claim.
app.include_router(sru.router)
# The third, OAI-PMH, behind the same gate and its own switch, before the SPA
# mount for `/sru`'s reason: see `routers/oai.py`.
app.include_router(oai.router)
# Another router without a session: the reader apps' OPDS feed, at `/opds` because
# that is the address a member types into the app, and signed in with Basic on
# every request. Before the SPA mount for `/sru`'s reason; its 401 carries the
# Authentication for OPDS document, so it has a handler of its own.
app.include_router(reader_apps.router)
app.add_exception_handler(reader_apps.SignIn, reader_apps.refused_sign_in)
app.include_router(settings.router)
app.include_router(added_catalogues.router)
app.include_router(stations.router)
app.include_router(stations.lecterns)
app.include_router(stations.devices)
app.include_router(printing.router)
app.include_router(statistics.router)
app.include_router(statistics.counter_router)
app.include_router(stats.router)
app.include_router(stocktakes.router)
app.include_router(users.router)
app.include_router(visit.router)
# One read here answers without a session: the Lectern's welcome screen, in
# library mode alone. Its files are `routers/covers.py`'s. See `routers/welcome.py`.
app.include_router(welcome.router)


def iter_api_routes(routes: Iterable[BaseRoute]) -> Iterator[APIRoute]:
    """Yield every APIRoute, descending into included routers.

    `app.include_router()` does not splice the child's routes into
    `app.routes`; it appends a wrapper holding the original router. Iterating
    `app.routes` and filtering on APIRoute therefore finds only the handful of
    routes declared directly on the app, and silently skips every real
    endpoint, which is exactly how the first version of the check below
    passed while testing nothing.
    """
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        # Included routers (attribute name varies by FastAPI version) and
        # Mounts both nest their real routes one level down.
        nested = getattr(route, "original_router", None) or getattr(route, "routes", None)
        if nested is not None:
            yield from iter_api_routes(getattr(nested, "routes", nested))


def schema_routes(routes: Iterable[BaseRoute] | None = None) -> list[APIRoute]:
    """The routes an operationId can collide in, which is the published ones.

    A route with `include_in_schema=False` contributes no operation to the
    document, so two of them under one name cannot produce two operations with
    one id. `api_not_found` is exactly that: registered twice on purpose, one
    handler under one name answering the two API prefixes, invisible to the
    schema both times.

    **That narrowing is what lets the check below run where it has to run**,
    which is under every `include_router`. Registered above `healthz`, the API
    fallbacks and the cover router, it read 138 of this app's 143 routes, and
    three of the five it never reached are in the published schema. Moved down
    without this narrowing it refuses `api_not_found`'s deliberate pair and the
    app does not start. Measured 2026-09-26.
    """
    walked = app.routes if routes is None else routes
    return [route for route in iter_api_routes(walked) if route.include_in_schema]


def assert_unique_operation_ids(routes: Iterable[BaseRoute] | None = None) -> None:
    """Fail at startup if two published handlers share a name.

    custom_operation_id() drops the path from the id, so a duplicate name would
    produce two operations with the same id, and a generated client where one
    endpoint silently overwrites the other.

    **`routes` is a seam for the tests and nothing calls it with one.** The
    refusal cannot be driven over this app, which has no duplicate to offer, and
    an app asserted to be clean is not the same claim as a check that refuses.
    """
    seen: dict[str, str] = {}
    checked = 0
    for route in schema_routes(routes):
        checked += 1
        if route.name in seen:
            raise RuntimeError(
                f"Duplicate operationId '{route.name}': {seen[route.name]} and {route.path}. "
                "Rename one of the handlers."
            )
        seen[route.name] = route.path

    # A guard that inspects nothing is worse than no guard, because it reads
    # as coverage. If the route layout changes again, fail loudly here.
    if checked == 0:
        raise RuntimeError(
            "assert_unique_operation_ids() found no published routes to check. "
            "iter_api_routes() no longer understands this FastAPI's route layout, "
            "or include_in_schema no longer means what schema_routes() reads it to."
        )


# ── Health ────────────────────────────────────────────────────────────────────


#: How long the storage check waits before calling it dead.
#:
#: **Must stay comfortably under the deployment probe's own `timeoutSeconds`,
#: which Kubernetes defaults to 1 and which therefore has to be set.** If this
#: is the longer of the two, the kubelet gives up while the handler is still
#: waiting and the pod reports a hang rather than a failure, which is the thing
#: this whole check exists to avoid. `docs/api.md` states the numbers a deployer
#: has to set; the chart lives in another repository.
STORAGE_TIMEOUT_SECONDS: Final = 2

#: One thread, and it is never joined. A hung NFS call blocks in uninterruptible
#: sleep and cannot be cancelled or interrupted, so the thread that made it is
#: gone for the life of the process. Running the stat inline instead would leak
#: a thread from FastAPI's own pool on every probe until the app stopped
#: answering anything at all, which is a worse failure than the one being
#: detected. This bounds the loss at exactly one thread.
_storage_probe = ThreadPoolExecutor(max_workers=1, thread_name_prefix="healthz-storage")

_pending_stat: Future[os.stat_result] | None = None


def storage_is_reachable() -> bool:
    """Whether a namespace operation on the data directory comes back.

    `SELECT 1` does not answer this. On an already-open SQLite handle it is
    served from the page cache and issues no RPC, so it crosses no wire and
    cannot fail when the wire is what is broken.

    The deeper point, and the one worth keeping: **storage death can only ever
    reach a probe as a timeout.** A hung NFS call does not return an error, it
    does not return. So a check that never reaches the mount can never fail in
    the mode that matters, and a check that does reach it needs its own clock.
    """
    global _pending_stat

    if _pending_stat is not None and not _pending_stat.done():
        # The previous stat has still not come back. That is exactly what a hung
        # mount looks like, and re-queueing behind it would only grow a backlog
        # of calls that will never run.
        return False

    _pending_stat = _storage_probe.submit(os.stat, DATA_DIR)
    try:
        _pending_stat.result(timeout=STORAGE_TIMEOUT_SECONDS)
    # **`.error` and not `.exception` in both arms.** Each is an expected
    # operating state rather than a bug, and this runs on every health check,
    # so a traceback would be one per probe for as long as the mount stays
    # hung. Neither carries anything either: the first exception is a bare
    # timeout raised inside `concurrent.futures`, and the second is already
    # interpolated into its own message.
    except FutureTimeoutError:
        logger.error(
            "Data directory did not answer within %ds",
            STORAGE_TIMEOUT_SECONDS,
            extra=logs.event("data_directory.unanswered", timeout_seconds=STORAGE_TIMEOUT_SECONDS),
        )
        return False
    except OSError as error:
        logger.error(
            "Data directory is unreachable: %s",
            error,
            extra=logs.event("data_directory.unreachable", error=type(error).__name__),
        )
        return False
    return True


@app.get("/api/healthz", tags=["system"])
def healthz(db: DbSession) -> dict[str, str]:
    """Whether this container can actually serve.

    The Kubernetes probes used to request `/`, which the SPA mount answers from
    disk: a pod whose database had gone (an unmounted volume, a corrupt file)
    stayed Ready and kept taking traffic, because index.html was still readable.
    Touching the database is the whole point, so this is a query rather than a
    constant.

    **That was not enough, and the correction is the interesting half.**
    Measured during a total NFS outage on 2026-08-22: `/api/healthz` answered
    200 continuously and the pod stayed 1/1 Ready for 39 hours while the volume
    was unresponsive to every new namespace operation. `SELECT 1` on an
    already-open SQLite handle is served from the page cache and issues no RPC,
    so the query crossed no wire. Readiness built on a long-lived handle
    measures the process, not its storage: an unmounted volume would have been
    caught, a hung one could not be, by construction.

    So the query is joined by a `stat` of the data directory, which is a
    namespace operation and therefore has to cross the wire, under its own
    timeout. See `storage_is_reachable`.

    **This is the liveness probe as well as readiness, and the consequence is
    intended.** Once the check works, a hung mount restarts the pod, and the
    restarted pod blocks in `init_db()` on the same mount, so it stays down and
    visible rather than coming back. A container in `CrashLoopBackOff` reaches
    every alert a library has; a pod that is 1/1 Ready and serving nothing
    reaches none of them, which is what the 39 hours above were. It recovers by
    itself when the mount does.

    Unauthenticated, deliberately: a probe holds no token, and the only thing
    disclosed is that the service is up, which anyone can tell by connecting.
    """
    db.execute(text("SELECT 1"))
    if not storage_is_reachable():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Storage is not reachable",
        )
    return {"status": "ok"}


# ── Fallbacks ─────────────────────────────────────────────────────────────────
#
# Registered after the real routers and before the SPA mount, so they catch
# only paths nothing else claimed.

_fallback = APIRouter(include_in_schema=False)


@_fallback.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"])
@_fallback.api_route(
    "/auth/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]
)
async def api_not_found(rest: str) -> None:
    """Unknown API paths must answer JSON 404.

    The job is the **body**, not the status. Without this the request reaches
    the SPA mount, which refuses it the shell (`wants_html` excludes the API
    prefixes) and 404s, but a `fetch()` would then be handed this app's HTML
    error page rather than the JSON every other failure returns.

    It is also the first of the two guards against the bug it was written for, a
    typo in a `fetch()` call answering **200 with HTML** and so looking like a
    success. That is no longer what happens if this router is removed, and the
    reason is that `CachePolicyStaticFiles` refuses API paths as well. Two
    independent guards on one rule, kept deliberately: this one is the one a
    reader of the route table can see.
    """
    raise HTTPException(status_code=404, detail="Endpoint not found")


app.include_router(_fallback)

# Uploaded covers. A router rather than a StaticFiles mount, and that is a
# security fix rather than a refactor: a mount has no dependencies, so nothing
# authenticated or authorized that path, and cover filenames are the book id.
# Any member could read another member's private book cover by counting. See
# routers/covers.py. Registered before the SPA mount, which would otherwise
# answer a missing cover with the shell: see `CachePolicyStaticFiles`.
app.include_router(covers.router)

# ── The schema, behind sign in ────────────────────────────────────────────────
#
# Every route docstring is in the schema, and the owner ruled it is for members:
# any signed in member, in every auth mode, by `get_current_user`. That is a
# bearer token under local and ldap, and the proxy's header under proxy. The
# client is generated from `app.openapi()` in process, by
# `scripts/dump_openapi.py`, so the gate is no obstacle to regenerating it. The
# dependency is on the router and not on `include_router`, which
# `refusals.declare` would not read.
_schema = APIRouter(include_in_schema=False, dependencies=[Depends(get_current_user)])


@_schema.get("/openapi.json")
def openapi_document() -> JSONResponse:
    """The schema, through `app.openapi` so `openapi_with_work_facts` applies."""
    return JSONResponse(app.openapi())


app.include_router(_schema)

# **Below every `include_router` above, and that placement is the rule.** This ran
# from where `custom_operation_id` is defined until 2026-09-26, so it examined the
# twelve routers included there and none of `healthz`, the API fallbacks or the
# cover routes, three of which the schema publishes. A router included after this
# line is unchecked, which is why the test tree holds the ordering rather than
# trusting this comment.
assert_unique_operation_ids()

# Below every `include_router` for the same reason, and before anything reads
# the schema or serves a request: see `refusals.declare`. A route it misses
# is one `tests/test_refusals.py` names.
refusals.declare(schema_routes())

#: The schema FastAPI derives from the routes, before `openapi_with_work_facts`
#: adds to it.
_routed_openapi: Final = app.openapi


def openapi_with_work_facts() -> dict[str, Any]:
    """The routes' schema, plus `WorkFact` and the station marks, which no route states.

    `book_columns.WORK_FACTS` is published as the closed set `WorkFact`.

    **No route takes or answers one**, so FastAPI would publish none. The scan
    page needs the set all the same: it files a catalogue's record as changed
    here when a file's value filled a work fact the record left empty, and a
    copy of the list in TypeScript would drift from the partition. Published
    here, the generated client carries it, derived from the one tuple.
    """
    if app.openapi_schema is not None:
        return app.openapi_schema
    schema = _routed_openapi()
    schema["components"]["schemas"]["WorkFact"] = {
        "title": "WorkFact",
        "description": (
            "A column of `books` that describes the work. A file's value filling one a "
            "catalogue's record left empty files that record as changed here."
        ),
        "type": "string",
        "enum": list(book_columns.WORK_FACTS),
    }
    _mark_station_operations(schema)
    return schema


def _mark_station_operations(schema: dict[str, Any]) -> None:
    """`x-station: true` on each operation `auth.station_route` marks.

    The station's client draws only the scan page, and a call it makes to an
    unmarked route is a 401 that ends the station for good. The backend pins the
    marked set; this carries it into the committed schema, so the frontend's own
    guard can refuse a station page call the set does not hold.
    """
    for route in schema_routes():
        if not is_station_route(route.endpoint):
            continue
        for method in route.methods or ():
            schema["paths"][route.path_format][method.lower()]["x-station"] = True


app.openapi = openapi_with_work_facts  # type: ignore[method-assign]

# Vite's `build.assetsDir`. Every filename it emits there carries a content
# hash, so the name changes whenever the bytes do.
HASHED_ASSET_DIR: Final = "assets"

# A year, and `immutable` so a reload does not even send a conditional request.
# Safe only because the name is content addressed: a changed file is a changed
# URL, so nothing can be stale.
CACHE_IMMUTABLE: Final = "public, max-age=31536000, immutable"

# Not `no-store`. `no-cache` means "ask before reusing", not "do not keep": the
# copy stays in the cache and the ETag turns the next request into a 304 with no
# body. `no-store` would throw that away and re-download the file every time for
# no gain.
CACHE_REVALIDATE: Final = "no-cache"


def cache_control_for(full_path: str | os.PathLike[str]) -> str:
    """How long a built file may be reused without asking.

    One rule: **a name that changes with its content may be cached, and a name
    that does not must be revalidated.** Only `assets/` is content addressed, so
    everything else revalidates: index.html, manifest.json, sw.js, registerSW.js
    and the icons all keep their names across builds while their bytes change.

    Getting index.html wrong breaks a release, and the mechanism is worth
    stating because the obvious reason is the wrong one. With no `Cache-Control`
    at all a browser applies *heuristic* freshness: it may reuse the shell for a
    while without asking. That shell names its scripts by content hash, and a
    deploy deletes the hashes it no longer builds, so a reader holding
    yesterday's index.html requests `assets/index-<hash>.js` and gets a 404. A
    blank page after a release, with nothing wrong on the server.

    Not an authentication fix, and the difference matters. A heuristically fresh
    shell cannot re-create the endless-spinner bug on its own, because both
    recovery paths already reach the network: signing out navigates to `/login`,
    a URL no cache entry answers, and a reload navigation is fetched with cache
    mode "reload", which skips the freshness check by specification. The service
    worker fault was worse precisely because the precache answered the reload
    too. That is fixed in `frontend/vite.config.ts`; this is about deploys.

    Keyed on the directory rather than on the shape of the filename, because
    the directory is what Vite guarantees and a "does this look hashed" regex is
    a guess. If `assetsDir` is ever renamed, files fall out of the fast case
    into the safe one, which costs a conditional request and cannot serve
    anything stale.
    """
    return CACHE_IMMUTABLE if Path(full_path).parent.name == HASHED_ASSET_DIR else CACHE_REVALIDATE


SHELL = "index.html"


class CachePolicyStaticFiles(StaticFiles):
    """`StaticFiles` that states a cache lifetime per file, and serves the shell.

    Starlette sends an ETag and a Last-Modified and no `Cache-Control` at all,
    which leaves every file to the browser's *heuristic* freshness: reuse it
    without asking for some fraction of its age. Heuristics are the wrong thing
    to leave the app shell to, hence this.

    A subclass rather than middleware, and that is the point of it: middleware
    on this app would see every response, including the API's, and would have to
    re-derive which ones came off the disk. This can only ever run for a file
    this mount served.

    Both status codes are covered. `file_response` returns either a 200 or the
    304 Starlette builds when the request's validator still matches, and setting
    the header on whichever came back keeps the two consistent: a 304 that
    dropped the policy would answer the next request from a cache with no policy
    on it.
    """

    def file_response(
        self,
        full_path: str | os.PathLike[str],
        stat_result: os.stat_result,
        scope: Scope,
        status_code: int = 200,
    ) -> Response:
        response = super().file_response(full_path, stat_result, scope, status_code)
        response.headers["Cache-Control"] = cache_control_for(full_path)
        return response

    async def get_response(self, path: str, scope: Scope) -> Response:
        """Answer a browser navigating to a client route with the shell.

        **`html=True` does not do this**, which is the whole reason for the
        override. It serves index.html for `/` and for a directory, and nothing
        else: an unmatched path falls to its `404.html` branch and then to a
        404. Measured on the running container, with a valid session:
        `/` and `/index.html` 200, `/book/12`, `/settings` and `/quotes` all
        **404**. So a bookmark, a refresh anywhere but home, and a shared link
        to a book were all broken, and `docs/architecture.md` had been
        promising the opposite since the mount was written.

        Three conditions, and each one is a way this could go wrong:

        * **Not a path the API owns.** The gate is `is_api_path`, and its list
          is all six of `errors.API_PREFIXES`: `/api/`, `/auth/`, `/covers/`,
          `/openapi.json`, `/docs`, `/redoc`. Not `_fallback`, which claims only
          the first two: the covers router and `_schema` claim two more, and
          `/docs` and `/redoc`, whose viewers are gone, stay on the list so a
          browser opening one gets a JSON 404 rather than the shell. `wants_html`
          refuses all six here regardless. An API typo
          must stay a JSON 404 rather than becoming a 200 with HTML in it, which
          is the confusing bug `_fallback` was written for.

          Worth knowing before adding a route: `_fallback` claims `/auth/*` for
          all seven methods ahead of this mount, so a **client** route under
          `/auth` would JSON-404 rather than render, which is the shape an OIDC
          callback at `/auth/callback` would take.
        * **A navigation, not a fetch.** `wants_html` is the same predicate the
          error pages use: a browser navigation sends `text/html`, a `fetch`
          sends a wildcard. So an unknown path requested by code still 404s.
          Only GET and HEAD arrive here at all; `StaticFiles.get_response`
          answers anything else 405 before this runs.
        * **Never under the assets directory.** Content-addressed names, so a
          request for one that is missing means the client is holding a stale
          shell. Answering that with HTML turns a clean failure into a parse
          error inside a script tag. The `Accept` test alone would cover the
          browser's own loads, which send a wildcard; this makes it true of a
          typed URL as well, rather than resting on a header nobody here
          controls.

        Deliberately not keyed on the path having a file extension, which is the
        usual shortcut: `/authors/J.R.R. Tolkien` is a real client route.
        """
        try:
            response = await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code != 404 or not self._serves_the_shell(path, scope):
                raise
        else:
            # A 404 can be *returned* rather than raised: Starlette's `html=True`
            # serves a `404.html` if the build has one, and it builds that
            # response with `FileResponse` directly rather than through
            # `file_response`, so it would carry no `Cache-Control` either. This
            # branch means a navigation gets the shell whichever way the 404
            # arrived. The build emits no `404.html` today, so it is unreachable
            # rather than dormant, and it stays that way: a 404.html for a
            # missing *asset* would still be answered without the policy.
            if response.status_code != 404 or not self._serves_the_shell(path, scope):
                return response

        full_path, stat_result = await anyio.to_thread.run_sync(self.lookup_path, SHELL)
        if stat_result is None:
            raise StarletteHTTPException(status_code=404)

        # Through `file_response`, so the shell carries the same `no-cache` it
        # carries at `/`. A deep link served without it would be cached under
        # its own URL, which is the staleness this class exists to prevent.
        return self.file_response(full_path, stat_result, scope)

    # **This branch cannot serve a requested path, by construction.** The lookup
    # above is `lookup_path(SHELL)`, and SHELL is a module constant: `path`
    # reaches this method only to be tested for the `assets/` prefix, and is
    # never looked up, joined or opened. So a total failure of the containment
    # check in `lookup_path` would still not turn this into a file read. That is
    # the guarantee worth knowing, because the obvious argument, that
    # `lookup_path` refuses an escape, is the weaker one: it is true (verified
    # on the real mount with twelve escape shapes and three symlinks pointing
    # out of the tree, all fifteen answering the shell and none the planted
    # sentinel) and it depends on Starlette continuing to behave that way, where
    # this does not depend on anything outside these six lines.

    def _serves_the_shell(self, path: str, scope: Scope) -> bool:
        """Whether a missing `path` should be answered with the shell."""
        if path.split("/", 1)[0] == HASHED_ASSET_DIR:
            return False
        return wants_html(Request(scope))


def mount_spa(app: FastAPI, directory: Path) -> None:
    """Serve the compiled PWA from `directory`.

    A function so the suite can mount a directory shaped like a build and drive
    it, rather than restating this line and then testing its own copy. Swapping
    the class back for a plain `StaticFiles` has to fail a test, and it only
    does if there is one mount and the tests use it.

    `html=True` serves index.html for a request to `/` itself and for nothing
    else. What makes a client route survive a refresh is
    `CachePolicyStaticFiles.get_response`, which is where that is explained.
    """
    app.mount("/", CachePolicyStaticFiles(directory=str(directory), html=True), name="static")


def mount_frontend_if_enabled(app: FastAPI, directory: Path) -> bool:
    """Mount the SPA unless it is switched off or is not there. Says which.

    Two ways to end up API-only, and they are not the same thing. A dev run has
    no `static/` because Vite is serving it; a relay has one and does not want
    it (`SERVE_FRONTEND=false`), because a host with no reader should not carry
    the shell, the asset routes and the SPA fallback. The shipped image always
    contains the directory, so without the flag the second case cannot happen.

    A function with one caller in the app, the line below it, and six in the
    suite, so the tests drive the decision production makes: an inlined `if`
    could only be tested by a copy, and a copy keeps passing after this stops
    being wired up.
    """
    if not serve_frontend():
        logger.info(
            "SERVE_FRONTEND=false, running API-only (headless).",
            extra=logs.event("frontend.not_served", reason="disabled"),
        )
        return False
    if not directory.is_dir():
        logger.info(
            "No ./static directory, running API-only (frontend served by Vite).",
            extra=logs.event("frontend.not_served", reason="no_directory"),
        )
        return False
    mount_spa(app, directory)
    return True


mount_frontend_if_enabled(app, STATIC_DIR)
