"""Tests for backend/main.py: app wiring, seeding and the ad-hoc migration."""

import logging
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

import book_columns
import credentials
import errors
import logs
import main
import settings_store
from database import Base, engine
from enums import SettingKey, TagKey
from models import Tag
from tests.helpers import rendered_records, store_plaintext


class TestSeedTags:
    def test_seeds_every_predefined_tag(self, db):
        assert db.query(Tag).count() == len(main.PREDEFINED_TAGS)

    def test_is_idempotent(self, db):
        """seed_tags() runs on every boot: a restart must not duplicate rows."""
        before = db.query(Tag).count()
        main.seed_tags()
        main.seed_tags()
        db.expire_all()
        assert db.query(Tag).count() == before

    def test_restores_a_tag_someone_deleted(self, db):
        db.query(Tag).filter(Tag.name == "Fantasy").delete()
        db.commit()
        main.seed_tags()
        assert db.query(Tag).filter(Tag.name == "Fantasy").count() == 1

    def test_every_predefined_tag_has_a_known_category(self):
        assert {tag.category for tag in main.PREDEFINED_TAGS} == {"type", "genre", "age"}

    def test_predefined_tag_names_are_unique(self):
        names = [tag.name for tag in main.PREDEFINED_TAGS]
        assert len(names) == len(set(names))

    def test_it_writes_the_key_on_a_tag_it_inserts(self, db):
        db.query(Tag).filter(Tag.name == "Computing").delete()
        db.commit()

        main.seed_tags()

        assert db.query(Tag).filter(Tag.name == "Computing").one().key == "computing"


class TestTheSeededVocabularyIsKeyed:
    """`TagKey` and `PREDEFINED_TAGS` are one list written in two places.

    They have to be: the enum is what reaches the OpenAPI schema and therefore
    the German table in `frontend/src/i18n/tagNames.ts`, and the list is what
    reaches the database. A member with no entry is a translation for a tag
    nobody has; an entry with no member cannot be translated at all, and
    neither says so anywhere.

    One assertion, because the sorted comparison below catches all three ways
    they can drift: a member nothing uses, a member used twice, and an entry
    naming something that is not a member. A second test asking whether every
    entry's key is a `TagKey` was deleted rather than kept: `PredefinedTag.key`
    is typed, so it could only fail if mypy had already failed.
    """

    def test_every_key_is_used_exactly_once(self):
        used = [tag.key for tag in main.PREDEFINED_TAGS]
        assert sorted(used) == sorted(TagKey)


class TestAppWiring:
    def test_every_router_is_registered(self):
        paths = main.app.openapi()["paths"]
        for expected in (
            "/auth/login",
            "/api/books",
            "/api/loans",
            "/api/settings/login-image",
            "/api/stats",
            "/api/users",
        ):
            assert expected in paths

    def test_the_cover_route_exists(self):
        paths = main.app.openapi()["paths"]
        assert "/covers/{book_id}.{extension}" in paths

    def test_covers_are_registered_before_the_spa_catch_all(self):
        """A catch-all mounted at / swallows every path below it, /covers
        included, so the order these two are registered in is load-bearing.

        The SPA mount exists only when a built frontend is present, which it is
        not under test, hence the guard.
        """
        from starlette.routing import Mount

        routes = list(main.app.routes)
        spa = [index for index, route in enumerate(routes) if isinstance(route, Mount) and route.path == "/"]
        if not spa:
            return
        routers = [index for index, route in enumerate(routes) if type(route).__name__ == "_IncludedRouter"]
        assert max(routers) < spa[0]

    def test_covers_are_served_by_a_router_not_a_static_mount(self):
        """This is a security property, not a wiring preference.

        A StaticFiles mount has no dependencies, so nothing authenticated or
        authorized that path, and cover files are named by book id. Any member
        could read another member's private book cover by counting integers.
        Serving them through a route is what puts `book_for_read` in the way.
        """
        from starlette.routing import Mount

        mounts = [
            route.path for route in main.app.routes if isinstance(route, Mount) and route.path == "/covers"
        ]
        assert mounts == []

    def test_a_cover_requires_authentication(self, client):
        """Every other path 401s without an identity. This one used to answer
        from disk."""
        assert client.get("/covers/1.jpg").status_code == 401

    def test_openapi_schema_builds(self, client, member):
        """Catches unresolvable response models across every route at once."""
        assert client.get("/openapi.json", headers=member["headers"]).status_code == 200

    def test_no_session_reads_the_schema(self, client):
        """Every route docstring is in the schema, and the owner put it behind sign in."""
        assert client.get("/openapi.json").status_code == 401

    @pytest.mark.parametrize("path", ["/docs", "/redoc", "/docs/oauth2-redirect"])
    def test_the_schema_viewers_are_gone_and_answer_a_json_404(self, client, member, path):
        """The page's CSP refused their CDN script, so neither ever rendered.

        A browser navigation, signed in, so neither the gate nor the shell can
        answer in the route's place: `errors.API_PREFIXES` keeps both paths.
        """
        headers = {**member["headers"], "Accept": "text/html"}
        res = client.get(path, headers=headers)

        assert res.status_code == 404
        assert res.headers["content-type"].startswith("application/json")

    def test_no_cors_headers_by_default(self, client):
        """The API and the compiled frontend are served from one origin, so no
        cross-origin request happens in a normal deployment and no allowance is
        made for one.

        This replaced `allow_origins=["*"]` with `allow_credentials=True`,
        which let any site on the internet make authenticated calls to the API
        on a signed-in member's behalf. Set CORS_ORIGINS to opt back in for a
        genuinely separate frontend host.
        """
        res = client.get("/auth/config", headers={"Origin": "http://example.com"})
        assert res.headers.get("access-control-allow-origin") is None

    def test_cors_origins_setting_is_read_from_the_environment(self, monkeypatch):
        """The middleware is wired at import, so this checks the setting the
        wiring consumes rather than restarting the app."""
        import config

        monkeypatch.setenv("CORS_ORIGINS", "https://books.example.com, https://other.example")
        assert config.cors_origins() == [
            "https://books.example.com",
            "https://other.example",
        ]

    def test_cors_origins_defaults_to_empty(self, monkeypatch):
        import config

        monkeypatch.delenv("CORS_ORIGINS", raising=False)
        assert config.cors_origins() == []


class TestInitDb:
    def test_creates_the_tables_and_seeds(self, db):
        # alembic_version has to go too: it is not part of Base.metadata, so
        # drop_all leaves it behind and Alembic would believe the (now absent)
        # schema is already at head and create nothing.
        Base.metadata.drop_all(bind=engine)
        with engine.connect() as connection:
            connection.execute(text("DROP TABLE IF EXISTS alembic_version"))
            connection.commit()

        main.init_db()

        assert db.query(Tag).count() == len(main.PREDEFINED_TAGS)

    def test_creates_the_covers_directory(self):
        from config import COVERS_DIR

        main.init_db()
        assert COVERS_DIR.is_dir()


class TestEveryRequestIsLogged:
    """The application mounts `logs.RequestLog`: its behaviour is pinned in `test_logs.py`."""

    @pytest.fixture
    def crashing_route(self):
        """A route that raises, removed in a `finally` for the reason `test_errors.py`'s
        `exploding_route` gives: `main.app` is process wide."""

        @main.app.get("/log-crash-test", include_in_schema=False)
        def crashes() -> None:
            raise RuntimeError("a crash")

        try:
            yield
        finally:
            main.app.routes[:] = [
                route for route in main.app.routes if getattr(route, "path", None) != "/log-crash-test"
            ]

    @pytest.mark.answers_500(raises=(RuntimeError,))
    def test_a_crash_carries_the_request_id_on_its_500_and_on_its_record(self, client, crashing_route):
        """Pins the order of the middleware: the request log outside the 500's answer."""
        from fastapi.testclient import TestClient

        with (
            rendered_records() as records,
            TestClient(main.app, raise_server_exceptions=False) as safe_client,
        ):
            response = safe_client.get("/log-crash-test")
        (crash,) = [record for record in records if record["message"].startswith("Unhandled error")]
        assert response.status_code == 500
        assert crash["request_id"] == response.headers[logs.REQUEST_ID_HEADER]

    def test_a_signed_in_request_is_recorded_with_its_route_template_and_member(self, client, admin):
        with rendered_records() as records:
            response = client.get("/auth/me", headers=admin["headers"])
        (completed,) = [record for record in records if record["event"] == "request.completed"]
        assert (completed["request_id"], completed["route"], completed["member_id"]) == (
            response.headers[logs.REQUEST_ID_HEADER],
            "/auth/me",
            admin["user"]["id"],
        )


class TestHealthz:
    """The probes used to request `/`, which the SPA mount answers from disk."""

    def test_it_reports_ok(self, client):
        res = client.get("/api/healthz")
        assert res.status_code == 200
        assert res.json() == {"status": "ok"}

    def test_it_needs_no_token(self, client):
        """A probe holds none, and the only thing disclosed is that the service
        is up, which anyone can tell by connecting."""
        assert "authorization" not in client.headers
        assert client.get("/api/healthz").status_code == 200

    @pytest.mark.answers_500(raises=(OperationalError,))
    def test_it_touches_the_database(self, client, monkeypatch, caplog):
        """Otherwise it answers 200 for a pod whose volume never mounted, which
        is exactly the failure the probes exist to catch."""

        def broken(*args, **kwargs):
            raise OperationalError("SELECT 1", {}, Exception("disk I/O error"))

        monkeypatch.setattr(Session, "execute", broken)

        # A 500 rather than the raise: the app answers a route's crash itself,
        # so the exception no longer reaches the server, or this client. The
        # logged record is what still names the cause.
        assert client.get("/api/healthz").status_code == 500
        [crash] = [r for r in caplog.records if r.getMessage().startswith("Unhandled error")]
        assert isinstance(getattr(crash, errors.UNHANDLED), OperationalError)

    def test_it_reaches_the_storage_as_well_as_the_database(self, client, monkeypatch):
        """Measured during a total NFS outage: this endpoint answered 200 for 39
        hours while the volume was unresponsive. `SELECT 1` on an already-open
        SQLite handle is served from the page cache and crosses no wire, so a
        stat of the data directory is what actually reaches the mount."""
        import main

        monkeypatch.setattr(main, "storage_is_reachable", lambda: False)

        assert client.get("/api/healthz").status_code == 503

    def test_a_stat_that_never_returns_is_a_failure_not_a_hang(self, monkeypatch):
        """A hung NFS call blocks in uninterruptible sleep and never errors, so
        storage death can only ever surface as a timeout. Without an internal
        clock the handler simply stops answering, which some probes read as a
        hang rather than a failure and which makes the diagnosis harder."""
        import threading

        import main

        release = threading.Event()
        monkeypatch.setattr(main, "STORAGE_TIMEOUT_SECONDS", 0.05)
        monkeypatch.setattr("main.os.stat", lambda _path: release.wait())
        monkeypatch.setattr(main, "_pending_stat", None)
        try:
            assert main.storage_is_reachable() is False
            # The stuck call is not re-queued behind itself: a backlog of stats
            # that will never run is not a second opinion.
            assert main.storage_is_reachable() is False
        finally:
            release.set()

    def test_an_unreadable_data_directory_is_a_failure(self, monkeypatch):
        import main

        monkeypatch.setattr("main.os.stat", _raise_oserror)
        monkeypatch.setattr(main, "_pending_stat", None)

        assert main.storage_is_reachable() is False


def _raise_oserror(_path):
    raise OSError("stale file handle")


class TestTheOverdueTicker:
    """The lifespan wiring, not the digest. What the digest does is pinned in
    `tests/test_notifications.py`.

    The ticker is reached through the module (`notifications.ticker()`), which
    is what lets these replace it without touching the loop the real one would
    sit in for an hour.
    """

    async def _run_lifespan(self, monkeypatch, *, enabled: str) -> list[str]:
        import asyncio

        import main
        import notifications

        started: list[str] = []
        handed: list[object] = []
        self.handed = handed

        async def fake_ticker(*purges, chores=()) -> None:
            started.append("started")
            handed.extend(purges)
            handed.extend(chores)
            # Long enough that the lifespan's cancel is what ends it, which is
            # the half of the wiring a started-only assertion would miss.
            await asyncio.sleep(3600)

        monkeypatch.setattr(notifications, "ticker", fake_ticker)

        printed: list[object] = []
        self.printed = printed

        async def fake_print_ticker(release, stranded) -> None:
            printed.extend((release, stranded))
            await asyncio.sleep(3600)

        monkeypatch.setattr(notifications, "print_ticker", fake_print_ticker)
        monkeypatch.setenv("ENABLE_OVERDUE_TICKER", enabled)

        async with main.lifespan(main.app):
            # One turn of the loop, or the task is created and never scheduled.
            await asyncio.sleep(0)
        return started

    async def test_it_starts_a_ticker(self, monkeypatch):
        assert await self._run_lifespan(monkeypatch, enabled="true") == ["started"]

    async def test_it_hands_the_ticker_every_purge_move_poll_report_and_backup(self, monkeypatch):
        """`notifications` cannot import `patron_access` or `snapshots` (an
        import cycle each), so without this hand over nothing purges and no
        month end is taken on the ticker's beat; nor is any LCP licence polled,
        nor any search term digest deleted at its fortnight (owner, Q304 A), nor
        any print job deleted a week after it was sent, nor any copy moved off a
        New shelf (ticket 869), nor any lapsed patron locked (ticket 875),
        nor any report mailed
        (`reports` reads `analytics`, which imports `notifications`), nor any
        daily archive taken (ticket 888)."""
        import ageing
        import lcp_licences
        import lifecycle
        import patron_access
        import printing
        import reports
        import scheduled_backups
        import snapshots
        import tallies

        await self._run_lifespan(monkeypatch, enabled="true")

        assert self.handed == [
            patron_access.purge,
            snapshots.catch_up,
            tallies.forget_search_terms,
            printing.purge,
            ageing.move_aged,
            lifecycle.run,
            lcp_licences.poll,
            reports.tick,
            scheduled_backups.tick,
        ]

    async def test_every_chore_handed_over_beats_under_a_ticker_name(self, monkeypatch):
        """A purge beats under its module's name, and `notifications._beat`
        drops a name `Ticker` lacks: the heartbeat would be missing silently."""
        from enums import Ticker

        await self._run_lifespan(monkeypatch, enabled="true")

        assert all(chore.__module__ in Ticker for chore in self.handed)

    async def test_shutdown_cancels_it_rather_than_leaving_it_pending(self, monkeypatch):
        """Without the await after the cancel, the interpreter can exit while
        the task is between statements, which surfaces as "Task was destroyed
        but it is pending" on every container stop."""
        import asyncio

        before = len(asyncio.all_tasks())
        await self._run_lifespan(monkeypatch, enabled="true")

        assert len(asyncio.all_tasks()) == before

    async def test_it_starts_nothing_when_switched_off(self, monkeypatch):
        """A background task waking on a timer inside a suite that drops every
        table between tests is a source of order-dependent failures, which is
        why `conftest.py` sets this."""
        assert await self._run_lifespan(monkeypatch, enabled="false") == []

    @pytest.mark.parametrize("enabled", ["true", "false"])
    async def test_the_print_ticker_runs_under_the_same_switch_handed_the_release_and_the_count(
        self, monkeypatch, enabled
    ):
        """`notifications` may not import the print doors, which read the
        stocks and the devices above it: without the hand over no batch is
        released and no outage told."""
        from routers import printing as print_doors

        await self._run_lifespan(monkeypatch, enabled=enabled)

        handed = [print_doors.release_due, print_doors.stranded_count]
        assert self.printed == (handed if enabled == "true" else [])

    def test_the_suite_runs_with_it_switched_off(self):
        import config

        assert config.overdue_ticker_enabled() is False


class TestSeveralWorkers:
    """The tickers and an admin's open access run assume one worker process."""

    async def _logged(self, monkeypatch, caplog, workers: str) -> str:
        import main

        monkeypatch.setenv("ENABLE_OVERDUE_TICKER", "false")
        monkeypatch.setenv("ENABLE_READWISE_TICKER", "false")
        monkeypatch.setenv("WEB_CONCURRENCY", workers)
        with caplog.at_level(logging.WARNING, logger="endpaper"):
            async with main.lifespan(main.app):
                pass
        return caplog.text

    async def test_more_than_one_is_warned_of_at_startup(self, monkeypatch, caplog):
        assert "WEB_CONCURRENCY=4" in await self._logged(monkeypatch, caplog, "4")

    async def test_two_are_warned_of_at_startup(self, monkeypatch, caplog):
        assert "WEB_CONCURRENCY=2" in await self._logged(monkeypatch, caplog, "2")

    async def test_one_is_not_warned_of(self, monkeypatch, caplog):
        assert "WEB_CONCURRENCY" not in await self._logged(monkeypatch, caplog, "1")

    async def test_a_value_that_is_not_a_number_does_not_stop_startup(self, monkeypatch, caplog):
        assert "WEB_CONCURRENCY" not in await self._logged(monkeypatch, caplog, "two")


class TestTheReadwiseTicker:
    """The daily pull is started by the same lifespan, under its own switch.
    What a pull does is pinned in `tests/routers/test_readwise.py`."""

    async def test_it_starts_with_the_app_when_switched_on(self, monkeypatch):
        import asyncio

        import main
        import readwise

        started: list[str] = []

        async def fake_ticker() -> None:
            started.append("started")
            await asyncio.sleep(3600)

        monkeypatch.setattr(readwise, "ticker", fake_ticker)
        monkeypatch.setenv("ENABLE_OVERDUE_TICKER", "false")
        monkeypatch.setenv("ENABLE_READWISE_TICKER", "true")

        async with main.lifespan(main.app):
            await asyncio.sleep(0)

        assert started == ["started"]


class TestTheSip2Listener:
    """The lifespan wiring alone; the listener itself is `tests/test_sip2_listener.py`."""

    async def test_it_serves_sip2_over_the_patron_access_door_while_the_app_runs(self, monkeypatch):
        import contextlib

        import patron_access
        import sip2_listener

        served: list[str] = []

        @contextlib.asynccontextmanager
        async def fake_serving(door, clock):
            served.append(type(door).__name__)
            yield None
            served.append("stopped")

        monkeypatch.setattr(sip2_listener, "serving", fake_serving)
        monkeypatch.setenv("ENABLE_OVERDUE_TICKER", "false")
        monkeypatch.setenv("ENABLE_READWISE_TICKER", "false")

        async with main.lifespan(main.app):
            assert served == [patron_access.Sip2Door.__name__]

        assert served == [patron_access.Sip2Door.__name__, "stopped"]

    async def test_a_half_configured_listener_refuses_startup(self, monkeypatch):
        monkeypatch.setenv("ENABLE_OVERDUE_TICKER", "false")
        monkeypatch.setenv("ENABLE_READWISE_TICKER", "false")
        monkeypatch.setenv("SIP2_PORT", "6001")
        monkeypatch.delenv("SIP2_CERT_FILE", raising=False)
        monkeypatch.delenv("SIP2_KEY_FILE", raising=False)

        with pytest.raises(RuntimeError, match="SIP2_CERT_FILE"):
            async with main.lifespan(main.app):
                pass


SHELL_MARKER = "<title>Endpaper</title>"

# A browser navigating, and a script or a fetch asking for the same URL. The
# difference between them is what decides whether an unmatched path is answered
# with the shell, so both are named rather than written inline.
NAVIGATION = {"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
SCRIPT_LOAD = {"Accept": "*/*"}


def build_output(directory: Path) -> Path:
    """A directory shaped like a `vite build`: hashed assets, stable rest.

    A function rather than a fixture because two tests need the directory
    without the mount: what `SERVE_FRONTEND=false` has to prove is that a build
    which is present is still not served.
    """
    (directory / "assets").mkdir()
    (directory / "assets" / "index-Bx7Kd2p9.js").write_text("console.log(1)")
    (directory / "index.html").write_text(f"<!doctype html>{SHELL_MARKER}")
    (directory / "manifest.json").write_text("{}")
    (directory / "sw.js").write_text("// service worker")
    (directory / "registerSW.js").write_text("// registration")
    return directory


@pytest.fixture
def spa(tmp_path) -> TestClient:
    """The build above, mounted.

    Mounted through `main.mount_spa`, not a mount of our own: the point is to
    measure the wiring production uses, so swapping the class back for a plain
    StaticFiles fails here rather than passing against a private copy.
    """
    app = FastAPI()
    main.mount_spa(app, build_output(tmp_path))
    return TestClient(app)


class TestStaticCachePolicy:
    """What the built files say about being reused, measured on the wire.

    A real mount over a real directory, driven through a real client, rather
    than calling `cache_control_for` and trusting the wiring. Starlette answers
    some of these requests with a 304 built inside `file_response`, and a test
    of the function alone would never see one.
    """

    def test_the_shell_must_be_revalidated(self, spa):
        """The one that matters. With no policy the browser reuses the shell on
        a heuristic, and yesterday's shell names asset hashes this deploy has
        deleted: a 404 on `assets/index-<hash>.js` and a blank page after a
        release."""
        res = spa.get("/")
        assert res.status_code == 200
        assert res.headers["cache-control"] == "no-cache"

    def test_the_shell_is_the_same_by_its_own_name(self, spa):
        """`/` and `/index.html` are one file and must not disagree."""
        assert spa.get("/index.html").headers["cache-control"] == "no-cache"

    def test_the_shell_is_kept_rather_than_discarded(self, spa):
        """`no-cache`, not `no-store`. The difference is a 304 instead of a
        re-download: the copy stays, and only its freshness is asked about."""
        assert "no-store" not in spa.get("/").headers["cache-control"]

    def test_a_revalidated_file_answers_304_and_keeps_its_policy(self, spa):
        """Starlette builds the 304 itself, and copies only a fixed set of
        headers onto it. A 304 that dropped the policy would leave the next
        request reading from a cache entry with nothing on it."""
        first = spa.get("/index.html")
        second = spa.get("/index.html", headers={"If-None-Match": first.headers["etag"]})
        assert second.status_code == 304
        assert second.headers["cache-control"] == "no-cache"

    def test_a_hashed_asset_keeps_its_year(self, spa):
        """The regression that would be invisible until somebody said the app
        got slow. These names carry a content hash, so a changed file is a
        changed URL and nothing can be stale."""
        res = spa.get("/assets/index-Bx7Kd2p9.js")
        assert res.status_code == 200
        assert res.headers["cache-control"] == "public, max-age=31536000, immutable"

    @pytest.mark.parametrize("path", ["/manifest.json", "/sw.js", "/registerSW.js"])
    def test_a_stable_name_outside_assets_is_revalidated(self, spa, path):
        """These change their bytes every build and keep their names, exactly
        like index.html. sw.js has browser rules of its own on top, which are a
        second belt rather than a substitute for this one."""
        res = spa.get(path)
        assert res.status_code == 200
        assert res.headers["cache-control"] == "no-cache"


class TestTheShellServesClientRoutes:
    """A deep link, a refresh and a bookmark, measured on the wire.

    `html=True` does not do this on its own, and for as long as it was assumed
    to, every client route but `/` answered 404 in production: measured in the
    running container at `/book/12`, `/settings` and `/quotes`, with a valid
    session. `docs/architecture.md` had been promising the opposite in the
    published documentation the whole time.
    """

    @pytest.mark.parametrize("path", ["/book/12", "/settings", "/quotes"])
    def test_a_client_route_gets_the_shell(self, spa, path):
        res = spa.get(path, headers=NAVIGATION)
        assert res.status_code == 200
        assert SHELL_MARKER in res.text

    def test_the_shell_carries_its_no_cache_wherever_it_is_served(self, spa):
        """Or a deep link caches the shell under its own URL, and the reader
        gets yesterday's bundle at `/book/12` and today's at `/`."""
        assert spa.get("/book/12", headers=NAVIGATION).headers["cache-control"] == "no-cache"

    def test_the_login_route_gets_the_shell(self, spa):
        """Called out because it is the recovery path from every ordinary 401:
        `endSession()` in the frontend sets `location.href = "/login"`. Without
        this, a token expiry in local or ldap mode, which is what the published
        image runs, lands the reader on a 404 error page instead of the form."""
        res = spa.get("/login", headers=NAVIGATION)
        assert res.status_code == 200
        assert SHELL_MARKER in res.text

    def test_a_client_route_may_contain_dots(self, spa):
        """So this cannot be keyed on the path looking like a filename, which
        is the usual shortcut: `/authors/J.R.R. Tolkien` is a real route."""
        res = spa.get("/authors/J.R.R. Tolkien", headers=NAVIGATION)
        assert res.status_code == 200
        assert SHELL_MARKER in res.text

    def test_a_fetch_for_an_unknown_path_still_gets_a_404(self, spa):
        """The same content negotiation the `Accept` header taught us, applied
        in the other direction: code asking for a path that is not there must
        be told so, not handed a page."""
        res = spa.get("/book/12", headers={"Accept": "application/json"})
        assert res.status_code == 404
        assert SHELL_MARKER not in res.text

    def test_an_api_path_is_refused_the_shell_by_this_mount_too(self, spa):
        """Belt and braces, and the braces are what is asserted here. `_fallback`
        claims `/api/*` and `/auth/*` before the mount ever sees them, so this
        cannot happen through the real app; `wants_html` refuses them anyway, so
        a future change to router order cannot turn an API typo into a 200 with
        HTML in it."""
        res = spa.get("/api/nope", headers=NAVIGATION)
        assert res.status_code == 404
        assert SHELL_MARKER not in res.text

    @pytest.mark.parametrize("headers", [SCRIPT_LOAD, NAVIGATION])
    def test_a_missing_asset_is_never_the_shell(self, spa, headers):
        """The failure this must not reintroduce. Asset names are content
        addressed, so a request for one that is missing means the client is
        holding a stale shell; answering it with HTML turns a clean 404 into a
        parse error inside a script tag. Asserted for a navigation as well as a
        script load, because the `Accept` test alone would rest on a header
        nobody here controls."""
        res = spa.get("/assets/missing.js", headers=headers)
        assert res.status_code == 404
        assert SHELL_MARKER not in res.text

    def test_a_write_to_a_client_route_is_not_the_shell(self, spa):
        """405 rather than 404, which is Starlette's answer for any method the
        mount does not serve and predates this: `get_response` raises it before
        the fallback runs, and the `except` re-raises anything that is not a
        404, so a write never reaches the shell branch at all.

        It *is* a page, and the docstring here used to say it was not. Behind
        the real error handlers a browser gets 405 with `content-type:
        text/html` and this app's error template, because the mount raises
        inside `ExceptionMiddleware` and `wants_html` renders it. What matters,
        and what is asserted, is that the page is not the shell: a write to a
        path that does not exist must not boot the app."""
        res = spa.post("/book/12", headers=NAVIGATION)
        assert res.status_code == 405
        assert SHELL_MARKER not in res.text

    def test_a_head_matches_the_get(self, spa):
        assert spa.head("/book/12", headers=NAVIGATION).status_code == 200

    @pytest.mark.parametrize(
        "path",
        ["/%2e%2e%2fmain.py", "/....//main.py", "/assets/%2e%2e%2f%2e%2e%2fmain.py"],
    )
    def test_an_escape_attempt_gets_the_shell_and_never_a_file(self, spa, path):
        """The containment check in `lookup_path` runs first, so an escaped path
        is simply not found, and a navigation to one then gets the shell like
        any other unmatched path. Recorded because the answer changed: before
        the fallback these were a 404, and what matters is that neither answer
        contains the file."""
        res = spa.get(path, headers=NAVIGATION)
        assert "CachePolicyStaticFiles" not in res.text
        assert res.status_code == 200
        assert SHELL_MARKER in res.text

    def test_a_build_with_a_404_page_still_answers_a_navigation_with_the_shell(self, tmp_path):
        """Starlette returns a build's `404.html` rather than raising, so this is
        the returned 404 reaching the shell, with the shell's own policy."""
        (build_output(tmp_path) / "404.html").write_text("not found page")
        app = FastAPI()
        main.mount_spa(app, tmp_path)

        res = TestClient(app).get("/book/12", headers=NAVIGATION)

        assert res.status_code == 200
        assert SHELL_MARKER in res.text
        assert res.headers["cache-control"] == "no-cache"

    def test_a_build_with_a_404_page_answers_a_fetch_with_that_page(self, tmp_path):
        (build_output(tmp_path) / "404.html").write_text("not found page")
        app = FastAPI()
        main.mount_spa(app, tmp_path)

        res = TestClient(app).get("/book/12", headers={"Accept": "application/json"})

        assert res.status_code == 404
        assert res.text == "not found page"

    def test_a_build_without_a_shell_answers_a_navigation_404(self, tmp_path):
        """A deep link to a build missing index.html is a 404, never a 500."""
        (build_output(tmp_path) / "index.html").unlink()
        app = FastAPI()
        main.mount_spa(app, tmp_path)

        res = TestClient(app).get("/book/12", headers=NAVIGATION)

        assert res.status_code == 404


class TestTheFrontendCanBeSwitchedOff:
    """`SERVE_FRONTEND=false`, which is how a relay asks for API-only.

    Driven through `main.mount_frontend_if_enabled`, the function the module
    calls on import, so a flag that stopped being read fails here.
    """

    def test_a_build_is_mounted_by_default(self, monkeypatch, tmp_path):
        """Nothing changes for an ordinary deployment."""
        monkeypatch.delenv("SERVE_FRONTEND", raising=False)
        app = FastAPI()
        assert main.mount_frontend_if_enabled(app, build_output(tmp_path)) is True
        assert SHELL_MARKER in TestClient(app).get("/").text

    def test_false_leaves_a_build_that_is_there_unserved(self, monkeypatch, tmp_path):
        """The directory exists, which in the shipped image it always does. The
        flag is the only thing that can make absence happen in production."""
        monkeypatch.setenv("SERVE_FRONTEND", "false")
        app = FastAPI()
        assert main.mount_frontend_if_enabled(app, build_output(tmp_path)) is False
        assert TestClient(app).get("/").status_code == 404

    def test_an_unmatched_path_is_a_plain_404_again(self, monkeypatch, tmp_path):
        """**The v0.6.0 interaction, asserted so nobody repairs it back.** With
        the frontend off the SPA fallback never engages, so a navigation to a
        client route gets a 404 and not the shell. That is correct: the fallback
        exists so a client route survives a refresh, and a headless instance has
        no client routes."""
        monkeypatch.setenv("SERVE_FRONTEND", "false")
        app = FastAPI()
        main.mount_frontend_if_enabled(app, build_output(tmp_path))
        res = TestClient(app).get("/settings", headers=NAVIGATION)
        assert res.status_code == 404
        assert SHELL_MARKER not in res.text

    def test_the_api_still_answers(self, monkeypatch, tmp_path):
        """The flag takes away the mount and nothing else. A relay is an API."""
        monkeypatch.setenv("SERVE_FRONTEND", "false")
        app = FastAPI()

        @app.get("/api/healthz")
        def healthz() -> dict[str, str]:
            return {"status": "ok"}

        main.mount_frontend_if_enabled(app, build_output(tmp_path))
        assert TestClient(app).get("/api/healthz").json() == {"status": "ok"}

    def test_a_missing_directory_is_still_api_only(self, monkeypatch, tmp_path):
        """How the dev server has always worked, and it keeps working."""
        monkeypatch.delenv("SERVE_FRONTEND", raising=False)
        assert main.mount_frontend_if_enabled(FastAPI(), tmp_path / "nothing") is False

    def test_the_two_ways_to_be_api_only_are_logged_apart(self, monkeypatch, tmp_path, caplog):
        """A relay that was meant to serve the frontend and a build that failed
        to copy look identical in a running container otherwise."""
        with caplog.at_level(logging.INFO, logger="endpaper"):
            monkeypatch.setenv("SERVE_FRONTEND", "false")
            main.mount_frontend_if_enabled(FastAPI(), build_output(tmp_path))
            monkeypatch.delenv("SERVE_FRONTEND", raising=False)
            main.mount_frontend_if_enabled(FastAPI(), tmp_path / "nothing")
        assert "SERVE_FRONTEND=false" in caplog.text
        assert "No ./static directory" in caplog.text


class TestTheOperationIdCheckReachesEveryPublishedRoute:
    """What the collision check reads, and where it has to run to read it.

    **The check had outrun the app.** It ran from where `custom_operation_id` is
    defined, above `healthz`, the API fallbacks and the cover router, so it read
    138 of the 143 routes this app registers and none of the three published ones
    below it. Measured 2026-09-26. Moving it down needs the narrowing in
    `schema_routes`, because `api_not_found` is one handler under one name
    answering two prefixes and a check over every route refuses that pair.

    **Two of these four arms are about a refusal and two are about its extent.**
    The refusal cannot be driven over this app, which has no published duplicate
    to offer, so it is driven over constructed routes; the extent is held against
    the document FastAPI renders, which is a derivation neither the check nor the
    walk takes part in.
    """

    def test_the_population_is_every_operation_the_document_publishes(self):
        """The check's subject, against the only other list of it there is.

        **This arm calls `schema_routes()` with no argument**, so it holds the
        default rather than the seam: a narrowing that dropped a real route would
        pass every arm below it and fail here.
        """
        published = {
            operation["operationId"]
            for path in main.app.openapi()["paths"].values()
            for operation in path.values()
            if "operationId" in operation
        }
        assert {route.name for route in main.schema_routes()} == published

    def test_the_check_runs_below_every_router_this_module_includes(self):
        """A router included after the call is unchecked, and nothing would say so.

        Held over the source rather than over a runtime observation, because by
        the time a test imports `main` the call has already happened and its
        position is exactly what is no longer visible.
        """
        import ast

        module = ast.parse(Path(main.__file__).read_text())
        included = [
            node.lineno
            for node in module.body
            if isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Attribute)
            and node.value.func.attr == "include_router"
        ]
        checks = [
            node.lineno
            for node in module.body
            if isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Name)
            and node.value.func.id == "assert_unique_operation_ids"
        ]
        assert included, "no `include_router` call at module level, so this arm reads nothing"
        assert len(checks) == 1, f"the check is called {len(checks)} times at module level"
        assert checks[0] > max(included), (
            f"assert_unique_operation_ids() is called at line {checks[0]}, above the "
            f"include_router at line {max(included)}, whose routes it therefore never sees"
        )

    def test_two_published_handlers_of_one_name_are_refused(self):
        assert_raises = pytest.raises(RuntimeError, match="Duplicate operationId 'clash'")
        with assert_raises:
            main.assert_unique_operation_ids(_routes(("clash", True), ("clash", True)))

    def test_a_name_two_unpublished_routes_share_is_not_refused(self):
        """`api_not_found` is this rule's live instance, so both halves are held.

        A published operation is what an id can collide in, so the constructed
        pair is accepted; and the app carries a real name on two routes, which is
        what makes the acceptance about this application rather than about the
        fixture.

        **The constructed set carries a published route as well**, and not for
        realism: two unpublished routes alone leave nothing published, which the
        anti-vacuity refusal is right to reject. The first version of this arm was
        red for that reason, which is a false refusal the check is entitled to.
        """
        main.assert_unique_operation_ids(_routes(("published", True), ("hidden", False), ("hidden", False)))

        registered = [route.name for route in main.iter_api_routes(main.app.routes)]
        assert registered.count("api_not_found") == 2
        main.assert_unique_operation_ids()

    def test_a_walk_that_finds_nothing_published_is_refused(self):
        """The claim that makes every population derived from this walk a floorless one.

        `test_house_rules.py` rests on it by name: the registered handler
        population cannot come back empty, because an app this walk has stopped
        understanding fails the import of everything that reaches it.
        """
        with pytest.raises(RuntimeError, match="found no published routes"):
            main.assert_unique_operation_ids([])


def _routes(*named: tuple[str, bool]) -> list:
    """APIRoutes carrying the given names and schema visibility, and nothing else.

    Built through `add_api_route` with an explicit `name`, because a route takes
    its name from its endpoint's `__name__` and two handlers of one name cannot
    be written in one module.
    """
    from fastapi import APIRouter

    router = APIRouter()

    async def endpoint() -> None:
        return None

    for index, (name, published) in enumerate(named):
        router.add_api_route(f"/{index}", endpoint, name=name, include_in_schema=published, methods=["GET"])
    return list(router.routes)


class TestAStartWithAKeySealsWhatWasWrittenWithout:
    """A key set in the environment or a file between two starts reaches no route, so the
    start is where a plaintext secret from before it is sealed."""

    def test_a_plaintext_secret_is_sealed(self, db, encryption_key):
        store_plaintext(db, SettingKey.MAIL_PASSWORD, "hunter2")
        main.seal_plaintext_secrets()
        db.expire_all()
        assert credentials.is_sealed(settings_store.get_raw(db, SettingKey.MAIL_PASSWORD))


class TestTheWorkFactsReachTheClient:
    def test_the_schema_names_each_work_fact_book_columns_holds(self):
        """The scan page decides which filled field changes a record from this set."""
        assert main.app.openapi()["components"]["schemas"]["WorkFact"]["enum"] == list(
            book_columns.WORK_FACTS
        )
