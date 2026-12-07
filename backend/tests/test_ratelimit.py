"""Tests for backend/ratelimit.py.

Two layers: the sliding-window counter on its own, and the login/registration
endpoints that use it. Guessing at a library password was unbounded before.
"""

import contextlib
import inspect

import pytest
import respx
from fastapi import HTTPException

from enums import ExportFormat
from ratelimit import (
    BACKUP_LIMIT,
    EXPORT_LIMIT,
    LOGIN_LIMIT,
    MAX_TRACKED_KEYS,
    METADATA_LIMIT,
    REGISTER_LIMIT,
    RateLimit,
    SlidingWindowLimiter,
    login_limiter,
    register_limiter,
    sip2_login_key,
    sip2_login_limiter,
    source_of,
    typed_card_key,
)
from tests.helpers import silence_catalogues


def _limiters_ratelimit_declares() -> dict[str, SlidingWindowLimiter]:
    """Every **name** `ratelimit` binds to a limiter, and the object it binds.

    Membership is a property of the object rather than of the text that built
    it, which is what the three rules below need: the fixture between tests can
    only reach a limiter it can name. One derivation rather than three, because
    three spellings of one question drift into three answers.

    **Names bound is not limiters constructed, and the two part in both
    directions.** A limiter held inside a container is constructed and bound to
    no name, so it is missing here; a name bound to a limiter the parse did not
    see built here, an alias, an import, or a subclass whose callee it does not
    recognise, is counted here and not there.
    `_limiters_ratelimit_constructs` is the other
    instrument, and
    `TestTheRateLimitTableInTheDocsIsTheModule::test_the_two_derivations_agree`
    is what makes either case loud rather than a number nobody re-derives.

    Neither sees a limiter another module constructs and this one never binds.
    """
    import ratelimit

    return {name: value for name, value in vars(ratelimit).items() if isinstance(value, SlidingWindowLimiter)}


def _limiters_ratelimit_constructs() -> int:
    """How many limiters the module's source **constructs**, parsed not matched.

    The second instrument, and its whole job is to degrade differently from the
    one above so that a disagreement is visible: it reads calls out of the
    syntax tree, so it sees a construction whatever it is assigned to, and
    sees neither an alias nor a construction whose callee is spelled otherwise,
    a subclass being the example. Parsed rather than counted as text because a pattern
    over source is the shape this repository has measured wrong every time,
    once by a line break the formatter itself mandates.

    It counts every construction in the module, including any inside a
    function, which the namespace walk would also miss.
    """
    import ast
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "ratelimit.py").read_text()
    return sum(
        1
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "SlidingWindowLimiter"
    )


class TestSlidingWindowLimiter:
    def test_allows_up_to_the_limit(self):
        limiter = SlidingWindowLimiter(RateLimit(max_attempts=3, window_seconds=60))
        for _ in range(3):
            limiter.check("key")

    def test_rejects_the_next_attempt(self):
        limiter = SlidingWindowLimiter(RateLimit(max_attempts=3, window_seconds=60))
        for _ in range(3):
            limiter.check("key")
        with pytest.raises(HTTPException) as caught:
            limiter.check("key")
        assert caught.value.status_code == 429

    def test_says_how_long_to_wait(self):
        limiter = SlidingWindowLimiter(RateLimit(max_attempts=1, window_seconds=60))
        limiter.check("key")
        with pytest.raises(HTTPException) as caught:
            limiter.check("key")
        assert "Retry-After" in (caught.value.headers or {})

    def test_keys_are_independent(self):
        """One member exhausting their allowance must not lock out another."""
        limiter = SlidingWindowLimiter(RateLimit(max_attempts=1, window_seconds=60))
        limiter.check("alice")
        limiter.check("bob")

    def test_the_window_rolls(self, monkeypatch):
        """A fixed window would let a caller spend the whole allowance at the
        end of one window and again at the start of the next."""
        now = [1000.0]
        monkeypatch.setattr("ratelimit.time.monotonic", lambda: now[0])

        limiter = SlidingWindowLimiter(RateLimit(max_attempts=2, window_seconds=60))
        limiter.check("key")
        limiter.check("key")
        with pytest.raises(HTTPException):
            limiter.check("key")

        now[0] += 61  # the first two attempts have aged out
        limiter.check("key")

    def test_attempts_expire_individually(self, monkeypatch):
        now = [1000.0]
        monkeypatch.setattr("ratelimit.time.monotonic", lambda: now[0])

        limiter = SlidingWindowLimiter(RateLimit(max_attempts=2, window_seconds=60))
        limiter.check("key")
        now[0] += 30
        limiter.check("key")
        now[0] += 31  # only the first has aged out
        limiter.check("key")
        with pytest.raises(HTTPException):
            limiter.check("key")

    def test_reset_clears_one_key(self):
        limiter = SlidingWindowLimiter(RateLimit(max_attempts=1, window_seconds=60))
        limiter.check("key")
        limiter.reset("key")
        limiter.check("key")

    def test_reset_with_no_key_clears_everything(self):
        limiter = SlidingWindowLimiter(RateLimit(max_attempts=1, window_seconds=60))
        limiter.check("alice")
        limiter.check("bob")
        limiter.reset()
        limiter.check("alice")
        limiter.check("bob")


# Reaching the real limit costs one bcrypt verify per attempt, which dominated
# the runtime of the whole suite. These tests are about the limiter's
# behaviour, so they run against a tighter limit; the configured values are
# pinned separately in TestLimitsAreSane.
TIGHT = RateLimit(max_attempts=2, window_seconds=60)


@pytest.fixture
def tight_login_limit(monkeypatch):
    # Mutates the shared limiter in place rather than rebinding the module
    # attribute: routers/auth.py imported the object by value at import time,
    # so replacing `ratelimit.login_limiter` would not affect the router.
    monkeypatch.setattr(login_limiter, "_limit", TIGHT)


@pytest.fixture
def tight_register_limit(monkeypatch):
    monkeypatch.setattr(register_limiter, "_limit", TIGHT)


class TestAWindowThatCloses:
    """`refund` and `close_if_full`, the Lectern's typed door (review of ticket 825 phase 28)."""

    @pytest.fixture
    def clock(self, monkeypatch) -> list[float]:
        now = [1000.0]
        monkeypatch.setattr("ratelimit.time.monotonic", lambda: now[0])
        return now

    def test_a_refunded_hit_leaves_room_for_another(self, clock):
        limiter = SlidingWindowLimiter(RateLimit(max_attempts=1, window_seconds=60))
        limiter.check("key")

        limiter.refund("key")

        limiter.check("key")

    def test_a_refund_gives_back_the_oldest_hit_so_the_window_opens_no_sooner(self, clock):
        limiter = SlidingWindowLimiter(RateLimit(max_attempts=2, window_seconds=60))
        limiter.check("key")
        clock[0] += 30
        limiter.check("key")
        limiter.refund("key")
        limiter.check("key")

        clock[0] += 31
        with pytest.raises(HTTPException):
            limiter.check("key")

    def test_a_window_not_full_stays_open(self, clock):
        limiter = SlidingWindowLimiter(RateLimit(max_attempts=2, window_seconds=60))
        limiter.check("key")

        assert limiter.close_if_full("key") is False
        limiter.check("key")

    def test_a_full_window_closes_once_for_one_whole_window_from_then(self, clock):
        limiter = SlidingWindowLimiter(RateLimit(max_attempts=1, window_seconds=60))
        limiter.check("key")
        clock[0] += 50

        assert (limiter.close_if_full("key"), limiter.close_if_full("key")) == (True, False)
        clock[0] += 59
        with pytest.raises(HTTPException) as refused:
            limiter.check_without_counting("key")
        clock[0] += 1
        limiter.check("key")
        assert refused.value.headers == {"Retry-After": "60"}

    def test_a_full_window_closes_for_the_span_its_caller_names(self, clock):
        limiter = SlidingWindowLimiter(RateLimit(max_attempts=1, window_seconds=60))
        limiter.check("key")
        limiter.close_if_full("key", for_seconds=10)

        clock[0] += 9
        with pytest.raises(HTTPException):
            limiter.check_without_counting("key")
        clock[0] += 1
        limiter.check("key")

    def test_a_closed_window_answers_one_retry_after_whenever_it_is_asked(self, clock):
        limiter = SlidingWindowLimiter(RateLimit(max_attempts=1, window_seconds=60))
        limiter.check("key")
        limiter.close_if_full("key")
        answers = []
        for step in (1, 17, 29):
            clock[0] += step
            with pytest.raises(HTTPException) as refused:
                limiter.check("key")
            answers.append(refused.value.headers)

        assert answers == [{"Retry-After": "60"}] * 3

    def test_closing_one_key_leaves_another_open(self, clock):
        limiter = SlidingWindowLimiter(RateLimit(max_attempts=1, window_seconds=60))
        limiter.check("key")
        limiter.close_if_full("key")

        limiter.check("other")

    def test_a_reset_reopens_a_closed_key(self, clock):
        limiter = SlidingWindowLimiter(RateLimit(max_attempts=1, window_seconds=60))
        limiter.check("key")
        limiter.close_if_full("key")

        limiter.reset()

        limiter.check("key")


class TestATypedCardKey:
    def test_one_number_is_one_key_however_often_it_is_typed(self):
        assert typed_card_key("A12") == typed_card_key("A12")

    def test_two_numbers_are_two_keys(self):
        assert typed_card_key("A12") != typed_card_key("A13")

    def test_the_key_is_no_bare_hash_of_the_number(self):
        import hashlib

        assert hashlib.sha256(b"41234567890").hexdigest() not in typed_card_key("41234567890")


class TestLoginRateLimit:
    def test_repeated_wrong_passwords_are_eventually_refused(self, client, admin, tight_login_limit):
        for _ in range(TIGHT.max_attempts):
            client.post("/auth/login", json={"username": "admin", "password": "wrong"})
        res = client.post("/auth/login", json={"username": "admin", "password": "wrong"})
        assert res.status_code == 429

    def test_the_refusal_says_when_to_retry(self, client, admin, tight_login_limit):
        for _ in range(TIGHT.max_attempts):
            client.post("/auth/login", json={"username": "admin", "password": "wrong"})
        res = client.post("/auth/login", json={"username": "admin", "password": "wrong"})
        assert "retry-after" in res.headers

    def test_a_different_account_is_unaffected(self, client, admin, member, tight_login_limit):
        """Keyed on the username under attack, so hammering one account does
        not lock the rest of the library out."""
        for _ in range(TIGHT.max_attempts + 2):
            client.post("/auth/login", json={"username": "admin", "password": "wrong"})
        res = client.post("/auth/login", json={"username": "member", "password": "password123"})
        assert res.status_code == 200

    def test_a_successful_login_clears_the_count(self, client, admin, tight_login_limit):
        """Someone who mistypes and then gets it right should not be left
        rationed for the rest of the window."""
        for _ in range(TIGHT.max_attempts - 1):
            client.post("/auth/login", json={"username": "admin", "password": "wrong"})

        assert (
            client.post("/auth/login", json={"username": "admin", "password": "password123"}).status_code
            == 200
        )

        # The allowance is whole again: another full run of wrong attempts is
        # rejected on its merits (401), not refused as over-limit (429).
        for _ in range(TIGHT.max_attempts):
            res = client.post("/auth/login", json={"username": "admin", "password": "wrong"})
        assert res.status_code == 401

    def test_the_limit_applies_to_unknown_usernames_too(self, client, admin, tight_login_limit):
        """Otherwise the limiter is trivially bypassed by spraying names."""
        for _ in range(TIGHT.max_attempts):
            client.post("/auth/login", json={"username": "ghost", "password": "x"})
        res = client.post("/auth/login", json={"username": "ghost", "password": "x"})
        assert res.status_code == 429

    def test_username_keying_is_case_insensitive(self, client, admin, tight_login_limit):
        """Otherwise the same account can be attacked N times per casing."""
        for _ in range(TIGHT.max_attempts):
            client.post("/auth/login", json={"username": "admin", "password": "wrong"})
        res = client.post("/auth/login", json={"username": "ADMIN", "password": "wrong"})
        assert res.status_code == 429


class TestRegisterRateLimit:
    def test_repeated_registrations_are_eventually_refused(self, client, tight_register_limit):
        for index in range(TIGHT.max_attempts):
            client.post("/auth/register", json={"username": f"user{index}", "password": "password123"})
        res = client.post("/auth/register", json={"username": "onemore", "password": "password123"})
        assert res.status_code == 429


class TestLimitsAreSane:
    def test_login_allows_a_few_honest_mistakes(self):
        assert LOGIN_LIMIT.max_attempts >= 5

    def test_login_window_is_short_enough_to_recover_from(self):
        assert LOGIN_LIMIT.window_seconds <= 300

    def test_registration_is_tighter_than_login(self):
        """Signing up is rare; guessing a password is not."""
        register_rate = REGISTER_LIMIT.max_attempts / REGISTER_LIMIT.window_seconds
        login_rate = LOGIN_LIMIT.max_attempts / LOGIN_LIMIT.window_seconds
        assert register_rate < login_rate

    def test_the_shared_limiters_are_the_configured_ones(self):
        assert login_limiter is not register_limiter


class TestTheMetadataLimit:
    """Unlike the others, what this protects is somebody else's server: every
    lookup fans out to every lookup source.

    Every source is silenced, so the burst these tests fire never leaves the
    machine. Without that they would be sixty real requests to the DNB.
    """

    ISBN = "9783442267743"

    @pytest.fixture
    def catalogues(self):
        with respx.mock(assert_all_called=False) as mock:
            yield silence_catalogues(mock)

    def _lookup(self, client, account):
        return client.get("/api/books/lookup", params={"isbn": self.ISBN}, headers=account["headers"])

    def test_a_burst_of_lookups_is_cut_off(self, client, admin, catalogues):
        codes = [self._lookup(client, admin).status_code for _ in range(METADATA_LIMIT.max_attempts + 1)]
        assert codes[-1] == 429
        assert 429 not in codes[:-1]

    def test_one_member_burning_the_quota_does_not_ration_another(self, client, admin, member, catalogues):
        for _ in range(METADATA_LIMIT.max_attempts + 1):
            self._lookup(client, admin)

        assert self._lookup(client, member).status_code != 429

    def test_the_search_route_shares_the_same_budget(self, client, admin, catalogues):
        """One budget for the fan-out, not one per route: otherwise alternating
        between them doubles the outbound rate."""
        for _ in range(METADATA_LIMIT.max_attempts):
            self._lookup(client, admin)

        res = client.get("/api/books/search", params={"q": "dune"}, headers=admin["headers"])

        assert res.status_code == 429


class TestTheExportDoorIsRationed:
    """Two counters over two routes, and they are not one counter.

    A member walking their own shelf and an administrator building the whole
    database are different units, so sharing a budget would let the first
    ration the second. `test_a_members_exports_do_not_ration_the_backup` is
    that claim rather than a description of it, and it is the arm that fails
    if somebody merges the two to save a row in the documentation table.
    """

    @staticmethod
    def _export(client, account):
        return client.get("/api/books/export", headers=account["headers"])

    def test_a_member_can_try_every_format_and_still_retry_one(self):
        """The reason `EXPORT_LIMIT` gives for five, as arithmetic over the
        enum the menu offers, so a format added past it fails here rather than
        quietly spending the retry."""
        assert EXPORT_LIMIT.max_attempts >= len(ExportFormat) + 1

    def test_a_burst_of_exports_is_cut_off(self, client, admin):
        codes = [self._export(client, admin).status_code for _ in range(EXPORT_LIMIT.max_attempts + 1)]

        assert codes[-1] == 429
        assert 429 not in codes[:-1]

    def test_the_refusal_says_how_long_to_wait(self, client, admin):
        """`Retry-After` is what a caller acts on, and it is stripped by any
        handler that rebuilds the response rather than passing it through."""
        for _ in range(EXPORT_LIMIT.max_attempts):
            self._export(client, admin)

        res = self._export(client, admin)

        assert res.status_code == 429
        assert int(res.headers["Retry-After"]) > 0

    def test_one_member_burning_the_budget_does_not_ration_another(self, client, admin, member):
        """Keyed on the authenticated username, so the counter is the member's
        own. An address key would collapse a household into one bucket behind
        the reverse proxy this app is documented to sit behind, and the retry
        hint would then tell one member when another last exported."""
        for _ in range(EXPORT_LIMIT.max_attempts + 1):
            self._export(client, admin)

        assert self._export(client, member).status_code != 429

    def test_a_caller_with_no_session_is_401_and_spends_nothing(self, client, admin):
        """**The reason the check is in the handler body and not in
        `dependencies=[...]`.** A limiter declared there is inserted ahead of
        the route's own dependencies and answers 429 before anything
        authenticates, which tells a stranger that a username exists and has
        been active inside the window, and lets them spend that member's
        budget. Both halves are asserted: the stranger gets 401, and the member
        still has a full budget afterwards."""
        for _ in range(EXPORT_LIMIT.max_attempts + 1):
            assert client.get("/api/books/export").status_code == 401

        assert self._export(client, admin).status_code == 200

    def test_a_burst_of_backups_is_cut_off(self, client, admin):
        codes = [
            client.get("/api/backup", headers=admin["headers"]).status_code
            for _ in range(BACKUP_LIMIT.max_attempts + 1)
        ]

        assert codes[-1] == 429
        assert 429 not in codes[:-1]

    def test_a_member_is_403_on_the_backup_and_spends_nothing(self, client, admin, member):
        """The same ordering claim one gate further in: `require_admin` is a
        parameter dependency, so it has already refused by the time the handler
        body charges anything. A member hammering the backup cannot ration the
        administrator."""
        for _ in range(BACKUP_LIMIT.max_attempts + 1):
            assert client.get("/api/backup", headers=member["headers"]).status_code == 403

        assert client.get("/api/backup", headers=admin["headers"]).status_code == 200

    def test_a_members_exports_do_not_ration_the_backup(self, client, admin):
        """One counter over both routes was the cheap answer, and this is what
        it would cost: the same account spending its exports would take the
        administrator's backup with it."""
        for _ in range(EXPORT_LIMIT.max_attempts + 1):
            self._export(client, admin)

        assert client.get("/api/backup", headers=admin["headers"]).status_code == 200

    def test_the_backup_does_not_ration_the_export(self, client, admin):
        for _ in range(BACKUP_LIMIT.max_attempts + 1):
            client.get("/api/backup", headers=admin["headers"])

        assert self._export(client, admin).status_code == 200


class TestTheRateLimitTableInTheDocsIsTheModule:
    """`docs/security.md` lists every counter, one row per route group.

    That table has been short before, omitting the authority and cover backfill
    limits, so its rows are counted against the module rather than trusted.
    """

    #: The heading the table sits under.
    _SECTION = "## Rate limiting"

    @staticmethod
    def _security_doc() -> str:
        from pathlib import Path

        return (Path(__file__).resolve().parents[2] / "docs" / "security.md").read_text()

    @staticmethod
    def _counters() -> int:
        return len(_limiters_ratelimit_declares())

    def test_the_module_defines_the_counters_this_rule_counts(self):
        """A guard that inspects nothing reads as coverage. If the module stops
        constructing limiters this way, everything below goes vacuous."""
        assert self._counters() >= 1

    def test_the_two_derivations_agree(self):
        """Names bound against limiters constructed, pinned to each other.

        Neither is the number on its own. They part in opposite directions and
        the arms above read only one of them, so without this a drift is a
        smaller number nobody sees: a limiter held in a container is
        constructed and bound to no name, and a name bound to a limiter the
        parse did not see built here is the reverse. **The shape is what is
        checked, not the cause**: an alias, an import and a subclass instance
        all produce it, and they do not want the same fix, since the first two
        are one counter twice over and a subclass is a real further counter the
        fixture does reset.

        **Both directions re-planted on 2026-09-29**, after the export and
        backup counters took the module from eleven to thirteen: a verdict
        recorded against one population is not a verdict about another. A
        container leaves the walk **one under** the parse and an alias leaves
        it one over, and this arm reddened by name on each. The counts those
        plants produced are deliberately not written here, because they are a
        spelling of however many counters the module happens to have; the
        relationship is the thing that is true.
        """
        bound = self._counters()
        constructed = _limiters_ratelimit_constructs()
        assert bound == constructed, (
            f"backend/ratelimit.py binds {bound} names to a limiter and "
            f"constructs {constructed}. Fewer names than constructions is a "
            "limiter nothing can reach by name, which the reset fixture "
            "between tests cannot touch. More names than constructions is a "
            "name bound to a limiter the parse did not see built here, and "
            "the two cases want opposite fixes: one this module never "
            "constructed, an alias or an import, is one counter under two "
            "names and this table would count it twice; one built by a call "
            "the parse does not recognise, a subclass being the example, is a "
            "real further counter and wants a row."
        )

    def test_the_table_has_a_row_for_every_counter(self):
        """Counted against the table's own rows rather than against a list of
        route names, so a counter given a row that names the wrong route still
        counts and a counter given no row at all does not.

        The table carries one row per **route group**, and login and switch
        share a counter, so the rows are one more than the counters. That
        relationship is asserted rather than the raw number, because it is the
        thing that is true rather than the thing that happens to be.
        """
        section = self._security_doc().split(self._SECTION, 1)[1].split("\n## ", 1)[0]
        # Every table line, minus the header and the separator beneath it.
        rows = [line for line in section.splitlines() if line.startswith("|")][2:]
        assert len(rows) == self._counters() + 1, (
            f"{len(rows)} rows in the docs/security.md rate limit table against "
            f"{self._counters()} counters in backend/ratelimit.py, and login and "
            "switch share one. Every counter needs a row."
        )


class TestEveryLimiterIsResetBetweenTests:
    """The suite's `reset_rate_limits` fixture has to reach all of them.

    The limiters are process global, so one test spending a budget rations
    every later test that shares it, and which test fails then depends on
    ordering. The import limiter was added after the fixture and its absence
    turned twelve unrelated import tests red, every one of them passing on its
    own.

    **Run, not read.** The fixture used to name its limiters and this rule used
    to look for `<name>.reset()` in its source; both were enumerations, and the
    second could be beaten by a spelling as ordinary as a line break. The
    fixture derives its limiters from `ratelimit`'s namespace, and this dirties
    every limiter that namespace holds, runs the fixture, and asks which came
    back dirty.

    **What it does not reach, stated rather than bounded.** It shares the
    fixture's definition of membership, so a limiter the fixture cannot see is
    one this cannot see either: one another module constructs for itself, or
    one held inside a container rather than bound to a name. The second is
    caught a rule away, by the two derivations disagreeing; the first is
    caught nowhere. It reads `_hits`, so a `reset` that empties the hits and
    leaves state added to the limiter later would pass here.
    """

    def test_the_module_declares_limiters_for_this_rule_to_find(self):
        """A guard that inspects nothing reads as coverage."""
        assert _limiters_ratelimit_declares()

    def test_running_the_fixture_clears_every_limiter_the_module_declares(self):
        from tests import conftest

        limiters = _limiters_ratelimit_declares()
        for limiter in limiters.values():
            limiter.check("a key this test invented")
        # Asserted, because an empty table satisfies the assertion below just
        # as well as a reset does: without this the arm passes when the
        # dirtying stops happening at all.
        clean = sorted(name for name, limiter in limiters.items() if not limiter._hits)
        assert clean == [], (
            f"These limiters were not dirtied: {clean}. The assertion below "
            "would then be met by an empty table rather than by a reset."
        )

        # `@pytest.fixture` returns a wrapper that refuses to be called and
        # carries the function it wrapped on `__wrapped__`. Should that stop
        # being true, `unwrap` hands back the wrapper and pytest fails the call
        # by name, which is the outcome this wants rather than a quiet pass.
        inspect.unwrap(conftest.reset_rate_limits)()

        dirty = sorted(name for name, limiter in limiters.items() if limiter._hits)
        assert dirty == [], (
            f"These limiters still hold state after the fixture ran: {dirty}. "
            "They are process global, so one test spending a budget rations "
            "every later test that shares it."
        )

    def test_the_fixture_runs_without_a_test_asking_for_it(self, request):
        """Autouse is what makes it run between tests at all, and the arm above
        cannot see it: that one calls the fixture by hand. This test requests
        nothing, so the name appearing here is the fixture being applied."""
        assert "reset_rate_limits" in request.fixturenames


class TestTheKeyTableIsBounded:
    """The counters are keyed on caller supplied strings, and there was no cap.

    `_prune` read through a `defaultdict`, so a key was created on first sight
    and never removed, even once its window had expired and even when the read
    was a `reset`. Measured before the fix: 100,000 distinct keys retained
    87,774,824 bytes from one request apiece, none of them ever near a limit.
    After it, the same 100,000 retain 3,744,898 bytes across 4,096 entries.
    `login_key` is the sharp case because it embeds the username being attacked,
    which the attacker chooses.

    **The policy at the ceiling is what took two attempts.** Eviction of any
    kind is a bypass over a caller supplied key space: an attacker who chooses
    which keys exist can force any key out, their own included, so least
    recently used evicts the key they stopped touching and oldest window first
    evicts the key they started with. A live record is therefore never
    discarded, and a key the limiter has never seen is refused instead.
    """

    @staticmethod
    def _limiter(max_keys: int = 8, attempts: int = 3, window: int = 3600):
        return SlidingWindowLimiter(
            RateLimit(max_attempts=attempts, window_seconds=window), max_keys=max_keys
        )

    def test_a_key_never_seen_creates_no_entry_when_it_is_only_read(self):
        """A `reset` on an unknown key used to create it, which is the shape
        that made this unbounded through a path that is not even a request."""
        limiter = self._limiter()
        limiter.reset("nobody")
        assert len(limiter._hits) == 0

    def test_a_window_that_has_expired_is_not_a_record(self):
        """Ordinary churn, which is nearly all of it. Asserted through the
        **behaviour** rather than the table: with one attempt allowed, a second
        attempt after the window has to be permitted."""
        limiter = self._limiter(attempts=1, window=0)
        limiter.check("someone")
        limiter.check("someone")  # would raise if the first were still counted

    def test_an_expired_key_is_dropped_rather_than_kept_empty(self, monkeypatch):
        """`_prune`'s half, below capacity where no sweep runs at all.

        This is what keeps ordinary churn cheap: a key whose window has emptied
        is deleted by the check that emptied it, rather than sitting as an empty
        deque until something needs its slot. Asserted below the ceiling on
        purpose, so a passing sweep cannot be what makes it true.

        It used to assert `len <= 1` after twenty keys through a zero length
        window, which was encoding the sweep running on every insert. It does
        not: it runs at capacity, so the honest answer there is "up to the
        ceiling", which the ceiling test already says.
        """
        clock = [0.0]
        monkeypatch.setattr("ratelimit.time.monotonic", lambda: clock[0])
        limiter = self._limiter(max_keys=8, window=60)
        limiter.check("someone")

        clock[0] = 61
        limiter.check("someone")

        assert set(limiter._hits) == {"someone"}
        assert list(limiter._hits["someone"]) == [61]

    def test_a_resident_key_does_not_pin_the_sweep_behind_it(self, monkeypatch):
        """**The denial of service the first version of the sweep shipped.**

        It stopped at the first live key, on the stated invariant that the table
        is in window-start order so expired keys are a prefix. The table is in
        **insertion** order, and the two diverge as soon as a key takes a second
        hit: `hits[0]` is the oldest live hit and advances as `_prune` pops it,
        while an existing key never moves. One warm key at index 0 therefore
        made every dead key behind it unreachable.

        Driven on a clock, with **one** key touched every half window. Measured
        on the broken version at `max_keys=8` and a 60 second window: t=60
        through t=330 all answered a new caller 429 with the table at 8 of 8,
        five windows after keys 1 to 7 expired.

        **A `window=0` fixture cannot show this**, and the test that was here
        used one: with everything expired there is no live key for the walk to
        stop at, so it cannot tell "walks the table" from "stops at the first
        live key". That is the covered-case family this repository keeps
        producing, and it is why this one holds a clock.
        """
        clock = [0.0]
        monkeypatch.setattr("ratelimit.time.monotonic", lambda: clock[0])
        limiter = self._limiter(max_keys=8, attempts=10, window=60)
        for index in range(8):
            limiter.check(f"resident-{index}")

        # Half a window in, every record is still live and a refusal is correct.
        clock[0] = 30
        limiter.check("resident-0")
        with pytest.raises(HTTPException):
            limiter.check("a-new-caller")

        # A full window in, seven of the eight have expired. Only the warm key
        # is still a record, and it must not shield the other seven.
        clock[0] = 60
        limiter.check("resident-0")
        limiter.check("a-new-caller")
        assert set(limiter._hits) == {"resident-0", "a-new-caller"}

    def test_the_sweep_runs_only_when_it_buys_something(self, monkeypatch):
        """Below the ceiling nothing is being kept out, so a dead key costs one
        entry until something needs its slot. The walk is O(n) and the request
        that would otherwise be refused is the one that pays for it."""
        clock = [0.0]
        monkeypatch.setattr("ratelimit.time.monotonic", lambda: clock[0])
        limiter = self._limiter(max_keys=8, window=60)
        limiter.check("goes-stale")
        clock[0] = 120

        limiter.check("second")
        assert "goes-stale" in limiter._hits, "swept below capacity, for nothing"

    def test_the_table_never_grows_past_the_ceiling(self):
        limiter = self._limiter(max_keys=8)
        for index in range(100):
            with contextlib.suppress(HTTPException):
                limiter.check(f"key-{index}")
        assert len(limiter._hits) == 8

    def test_the_ceiling_is_the_backstop_and_not_the_mechanism(self):
        """Under the ceiling nothing is refused, so an ordinary deployment never
        meets any of this."""
        limiter = self._limiter(max_keys=8)
        for index in range(8):
            limiter.check(f"key-{index}")
        assert set(limiter._hits) == {f"key-{index}" for index in range(8)}

    def test_a_full_table_refuses_a_new_key_rather_than_evicting_one(self):
        """**The property the whole policy exists for.** Every counter already
        being tracked survives a flood, so the limit on an account under attack
        cannot be cleared by filling the table around it."""
        limiter = self._limiter(max_keys=4)
        for index in range(4):
            limiter.check(f"live-{index}")

        with pytest.raises(HTTPException) as refused:
            limiter.check("arriving")
        assert refused.value.status_code == 429
        assert set(limiter._hits) == {f"live-{index}" for index in range(4)}

    def test_flooding_cannot_clear_the_flooders_own_counter(self):
        """The attack the policy is named for, driven rather than argued.

        Three attempts is the limit. The attacker spends two on the account,
        floods the table with fresh keys, and comes back: the third attempt has
        to be refused, and it is refused because the record survived rather than
        because the table was full.
        """
        limiter = self._limiter(max_keys=4, attempts=3)
        limiter.check("the-attacked-account")
        limiter.check("the-attacked-account")
        for index in range(50):
            with contextlib.suppress(HTTPException):
                limiter.check(f"junk-{index}")

        assert "the-attacked-account" in limiter._hits
        limiter.check("the-attacked-account")
        with pytest.raises(HTTPException) as refused:
            limiter.check("the-attacked-account")
        assert refused.value.status_code == 429

    def test_a_table_that_filled_once_recovers_by_itself(self, monkeypatch):
        """Without the sweep a table that filled would refuse every new key for
        ever, because nothing else visits a key that is never checked again.

        On a clock rather than a zero length window. The `window=0` version of
        this passed on a sweep that stopped at the first live entry, because
        with everything expired there is never a live entry to stop at.
        """
        clock = [0.0]
        monkeypatch.setattr("ratelimit.time.monotonic", lambda: clock[0])
        limiter = self._limiter(max_keys=4, window=60)
        for index in range(4):
            limiter.check(f"live-{index}")
        with pytest.raises(HTTPException):
            limiter.check("too-early")

        clock[0] = 61
        limiter.check("arriving")
        assert "arriving" in limiter._hits

    def test_every_shipped_limiter_carries_the_ceiling(self):
        """Derived from the module rather than asserted on one of them: a
        limiter constructed with a different cap by a later edit would be
        unbounded again, and nothing else would notice."""
        unbounded = sorted(
            name
            for name, value in _limiters_ratelimit_declares().items()
            if value._max_keys != MAX_TRACKED_KEYS
        )
        assert unbounded == [], f"These limiters do not carry the ceiling: {unbounded}"


class TestOneSource:
    """`source_of`, the one rule both validation doors key an address by."""

    def test_an_ipv4_address_is_its_own_source(self):
        assert source_of("192.0.2.7") == "192.0.2.7"

    def test_an_ipv6_address_is_counted_by_its_64(self):
        assert source_of("2001:db8:1:2::a") == "2001:db8:1:2::/64"

    def test_an_ipv4_mapped_address_is_its_ipv4_source(self):
        """A dual stack socket reports every IPv4 peer so; by its /64 they would all be one source."""
        assert source_of("::ffff:192.0.2.7") == "192.0.2.7"

    def test_what_is_not_an_address_is_refused(self):
        with pytest.raises(ValueError, match="proxy"):
            source_of("proxy")

    def test_two_sip2_addresses_in_one_64_share_a_window(self, monkeypatch):
        monkeypatch.setattr(sip2_login_limiter, "_limit", RateLimit(max_attempts=1, window_seconds=60))
        sip2_login_limiter.check(sip2_login_key("2001:db8:1:2::a"))

        with pytest.raises(HTTPException):
            sip2_login_limiter.check_without_counting(sip2_login_key("2001:db8:1:2:ffff::b"))
