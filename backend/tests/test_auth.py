"""Tests for backend/auth.py: password hashing and JWT handling."""

import ast
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final

import bcrypt
import jwt
import pytest
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, iter_route_contexts

import main
import settings_store
from auth import (
    ALGORITHM,
    BCRYPT_MAX_BYTES,
    counter_token,
    create_access_token,
    hash_password,
    issue_counter_token,
    settings_admin,
    verify_password,
)
from config import secret_key
from enums import SettingKey
from models import User
from tests.bindings import SourceNames
from tests.conftest import PRODUCTION_GENSALT
from tests.helpers import PNG_BYTES

_BACKEND: Final = Path(__file__).resolve().parent.parent

# A cost-12 hash of "legacy-password", in the format passlib wrote before the
# switch to the bcrypt library. Existing accounts must keep working.
LEGACY_HASH = "$2b$12$QISVhx2YI209H11IZy5OWe2PWq4zh12h0tJZno9Uf6uHHaAGKiCg."


class TestPasswordHashing:
    def test_hash_then_verify_roundtrip(self):
        hashed = hash_password("correct horse battery staple")
        assert verify_password("correct horse battery staple", hashed) is True

    def test_wrong_password_is_rejected(self):
        hashed = hash_password("correct horse battery staple")
        assert verify_password("Correct horse battery staple", hashed) is False

    def test_hash_is_salted(self):
        """Two hashes of the same password must differ, or the salt is broken."""
        assert hash_password("same") != hash_password("same")

    def test_legacy_passlib_hash_still_verifies(self):
        assert verify_password("legacy-password", LEGACY_HASH) is True
        assert verify_password("wrong", LEGACY_HASH) is False

    def test_password_longer_than_bcrypt_limit_does_not_raise(self):
        """bcrypt only reads 72 bytes; the binding raises unless we truncate."""
        long_password = "a" * (BCRYPT_MAX_BYTES + 50)
        hashed = hash_password(long_password)
        assert verify_password(long_password, hashed) is True

    def test_passwords_differing_past_the_limit_collide(self):
        """Documents a real bcrypt property rather than asserting a wish.

        Anything past byte 72 is not hashed, so two passwords sharing a 72-byte
        prefix are the same password as far as bcrypt is concerned.
        """
        base = "a" * BCRYPT_MAX_BYTES
        hashed = hash_password(base + "tail-one")
        assert verify_password(base + "tail-two", hashed) is True

    def test_multibyte_password_truncates_on_bytes_not_characters(self):
        password = "🔒" * 30  # 4 bytes each: 120 bytes, 30 characters
        hashed = hash_password(password)
        assert verify_password(password, hashed) is True

    def test_malformed_hash_returns_false_instead_of_raising(self):
        assert verify_password("anything", "not-a-bcrypt-hash") is False

    def test_empty_hash_returns_false(self):
        assert verify_password("anything", "") is False


class TestAccessToken:
    def test_token_carries_user_id_and_username(self, db):
        token = create_access_token(db, 42, "alice")
        payload = jwt.decode(token, secret_key(), algorithms=[ALGORITHM])
        assert payload["sub"] == "42"
        assert payload["username"] == "alice"

    def test_token_carries_the_epoch_it_was_issued_under(self, db):
        """What a restore invalidates. See settings_store.bump_token_epoch."""
        token = create_access_token(db, 42, "alice")
        payload = jwt.decode(token, secret_key(), algorithms=[ALGORITHM])
        assert payload["epoch"] == settings_store.token_epoch(db)

    def test_token_has_a_future_expiry(self, db):
        token = create_access_token(db, 1, "alice")
        payload = jwt.decode(token, secret_key(), algorithms=[ALGORITHM])
        assert datetime.fromtimestamp(payload["exp"], tz=UTC) > datetime.now(UTC)

    def test_token_signed_with_another_key_is_rejected(self):
        token = jwt.encode({"sub": "1"}, "a-different-secret", algorithm=ALGORITHM)
        with pytest.raises(jwt.PyJWTError):
            jwt.decode(token, secret_key(), algorithms=[ALGORITHM])

    def test_expired_token_is_rejected(self):
        expired = jwt.encode(
            {"sub": "1", "exp": datetime.now(UTC) - timedelta(seconds=1)},
            secret_key(),
            algorithm=ALGORITHM,
        )
        with pytest.raises(jwt.ExpiredSignatureError):
            jwt.decode(expired, secret_key(), algorithms=[ALGORITHM])


class TestGetCurrentUserThroughTheApi:
    """get_current_user is a dependency, so it is exercised via a real route."""

    def test_valid_token_resolves_to_the_account(self, client, admin):
        res = client.get("/auth/me", headers=admin["headers"])
        assert res.status_code == 200
        assert res.json()["username"] == "admin"

    def test_missing_token_is_401(self, client):
        assert client.get("/auth/me").status_code == 401

    def test_garbage_token_is_401(self, client):
        res = client.get("/auth/me", headers={"Authorization": "Bearer not.a.jwt"})
        assert res.status_code == 401

    def test_token_for_a_deleted_account_is_401(self, client, admin, db):
        from models import User

        db.query(User).delete()
        db.commit()
        assert client.get("/auth/me", headers=admin["headers"]).status_code == 401

    def test_token_without_a_subject_is_401(self, client):
        token = jwt.encode({"username": "ghost"}, secret_key(), algorithm=ALGORITHM)
        res = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert res.status_code == 401


class TestRequireAdmin:
    def test_admin_may_set_the_login_image(self, client, admin, covers_dir):
        res = client.post(
            "/api/settings/login-image",
            files={"file": ("bg.png", PNG_BYTES, "image/png")},
            headers=admin["headers"],
        )
        assert res.status_code == 200

    def test_non_admin_is_403(self, client, member, covers_dir):
        res = client.post(
            "/api/settings/login-image",
            files={"file": ("bg.png", PNG_BYTES, "image/png")},
            headers=member["headers"],
        )
        assert res.status_code == 403


def test_bcrypt_cost_is_not_below_the_library_default(monkeypatch):
    """Guards against a future 'speed up the tests' change weakening hashing.

    The suite hashes at bcrypt's floor (`conftest.cheap_bcrypt`), so this puts
    the library's own `gensalt` back first, and reads the default off that
    rather than off the patched name: without the restore this goes red rather
    than comparing the floor with itself.
    """
    monkeypatch.setattr(bcrypt, "gensalt", PRODUCTION_GENSALT)
    cost = int(hash_password("x").split("$")[2])
    default_cost = int(PRODUCTION_GENSALT().decode().split("$")[2])
    assert cost >= default_cost


class TestTheCounterTokenOnTheAdminsScreen:
    """A counter token every post is refused with must not read as issued."""

    @pytest.fixture
    def admin_id(self, db) -> int:
        user = User(username="counter-admin", password_hash="x", is_admin=True)
        db.add(user)
        db.commit()
        return user.id

    def test_a_token_just_issued_reads_as_in_force(self, db, admin_id):
        issue_counter_token(db, admin_id)
        assert counter_token(db) is not None

    def test_a_token_past_its_end_reads_as_none_issued(self, db, admin_id):
        issue_counter_token(db, admin_id)
        held = settings_store.get_json(db, SettingKey.VISIT_COUNTER)
        ended = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1)
        settings_store.set_json(db, SettingKey.VISIT_COUNTER, {**held, "ends_at": ended.isoformat()})
        assert counter_token(db) is None

    def test_a_token_a_restore_ended_reads_as_none_issued(self, db, admin_id):
        issue_counter_token(db, admin_id)
        settings_store.bump_token_epoch(db)
        db.commit()
        assert counter_token(db) is None


#: The functions that write a setting kept outside the settings table: the loan
#: terms (`loan_rules`), the fee terms (`fee_rules`), the card fee terms
#: (`card_fee_rules`), the credential key and the catalogue logins it seals,
#: named because no `settings_store` call reaches them.
_TERMS_WRITERS: Final = frozenset(
    {
        ("circulation", "set_rule"),
        ("circulation", "remove_terms"),
        ("fees", "set_rule"),
        ("fees", "remove_rule"),
        ("fees", "set_card_rule"),
        ("fees", "remove_card_rule"),
        ("credentials", "generate_key"),
        ("credentials", "store_key"),
        ("credentials", "forget_key"),
        ("credentials", "put"),
        ("credentials", "forget"),
    }
)

#: The routes that reach a writer above and write no setting: an OPDS server
#: is catalogue configuration, not logged (`staff_log`), and editing its
#: address or removing it forgets its login with it. Its login routes are not
#: here: a login is a credential, logged by its request. **Let off only for
#: that forget**: a route here is still held to the rule when it reaches a
#: writer by any other path.
_CATALOGUE_CONFIGURATION: Final = frozenset(
    {
        ("routers.opds", "edit_server"),
        ("routers.opds", "remove_server"),
    }
)

#: The one writer the routes above may reach unlogged. It is taken out of the
#: call graph whole, so a setting write placed in its own body would leave both
#: routes above let off too.
_FORGETS_A_LOGIN: Final = ("credentials", "forget")

#: The methods that write nothing.
_READS: Final = frozenset({"GET", "HEAD"})


def _module_name(path: Path) -> str:
    relative = path.relative_to(_BACKEND).with_suffix("")
    return ".".join(relative.parts)


def _imports(tree: ast.Module) -> tuple[dict[str, str], dict[str, tuple[str, str]]]:
    """The module's local names for other modules, and for functions imported from one.

    Read through `tests.bindings.SourceNames`, which `test_bindings.py` holds
    every alias read to; rebindings are left out, as the call graph follows
    imports alone.
    """
    modules: dict[str, str] = {}
    functions: dict[str, tuple[str, str]] = {}
    for binding in SourceNames(tree).bindings:
        if binding.written is None:
            continue
        modules[binding.local] = binding.target
        if binding.from_module is not None:
            functions[binding.local] = (binding.from_module, binding.written)
    return modules, functions


def _bookkeeping_key(call: ast.Call) -> bool:
    """Whether `call` names a `_BOOKKEEPING` key as its second argument."""
    if len(call.args) < 2 or not isinstance(key := call.args[1], ast.Attribute):
        return False
    named = isinstance(key.value, ast.Name) and key.value.id == "SettingKey"
    return named and SettingKey(getattr(SettingKey, key.attr)) in settings_store._BOOKKEEPING


def _settings_write(call: ast.Call, modules: dict[str, str]) -> bool:
    """Whether `call` is a `settings_store` writer (`set_*`, `swap_*`) of a
    key that is not bookkeeping."""
    callee = call.func
    if not (isinstance(callee, ast.Attribute) and isinstance(callee.value, ast.Name)):
        return False
    writer = callee.attr.startswith(("set_", "swap_"))
    return modules.get(callee.value.id) == "settings_store" and writer and not _bookkeeping_key(call)


def _references(
    function: ast.AST, module: str, modules: dict[str, str], functions: dict[str, tuple[str, str]]
) -> set[tuple[str, str]]:
    """Every module level function `function` names, called or passed on."""
    named: set[tuple[str, str]] = set()
    for node in ast.walk(function):
        if isinstance(node, ast.Name) and node.id in functions:
            named.add(functions[node.id])
        elif isinstance(node, ast.Name):
            named.add((module, node.id))
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            named.add((modules.get(node.value.id, ""), node.attr))
    return named


def _settings_writers(without: tuple[str, str] | None = None) -> set[tuple[str, str]]:
    """Every backend function that writes a setting, directly or through
    another: a call graph over the modules, by the names they import.

    **`settings_store` is left out of the graph**: its own writers of a
    record (`record_beat`, `bump_token_epoch`) are the app keeping books, and
    its public `set_` and `swap_` writers are the roots, by the key they write.
    `without` is a writer taken out of the graph, so what reaches only it is not one.
    """
    graph: dict[tuple[str, str], set[tuple[str, str]]] = {}
    writers = {writer for writer in _TERMS_WRITERS if writer != without}
    for path in [*_BACKEND.glob("*.py"), *_BACKEND.glob("routers/*.py")]:
        module = _module_name(path)
        if module == "settings_store":
            continue
        tree = ast.parse(path.read_text())
        modules, functions = _imports(tree)
        for node in tree.body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and (module, node.name) != without:
                graph[(module, node.name)] = _references(node, module, modules, functions)
                calls = (call for call in ast.walk(node) if isinstance(call, ast.Call))
                if any(_settings_write(call, modules) for call in calls):
                    writers.add((module, node.name))
    while grown := {caller for caller, named in graph.items() if caller not in writers and named & writers}:
        writers |= grown
    return writers


def _takes_settings_admin(dependant: Dependant) -> bool:
    return any(dep.call is settings_admin or _takes_settings_admin(dep) for dep in dependant.dependencies)


class TestEverySettingsRouteIsLogged:
    """Owner Q406: every settings change is in the staff action log, through
    the one seam the routes share (`SettingsAdmin`)."""

    def test_a_route_that_writes_a_setting_takes_the_logged_admin(self):
        """**Derived, not listed**: a route is a settings route when its handler
        reaches a write of a setting through any chain of module level calls, so
        a new route is refused the day it is added. Measured: with
        `SettingsAdmin` taken off `set_fee_settings`, this
        names it."""
        let_off = _CATALOGUE_CONFIGURATION - _settings_writers(without=_FORGETS_A_LOGIN)
        held = _settings_writers() - let_off
        unlogged = set()
        for context in iter_route_contexts(main.app.routes):
            route = context.original_route
            if not isinstance(route, APIRoute) or set(context.methods or route.methods or ()) <= _READS:
                continue
            handler = (route.endpoint.__module__, route.endpoint.__name__)
            if handler in held and not _takes_settings_admin(context.dependant):
                unlogged.add(route.endpoint.__name__)
        left = sorted(unlogged)
        assert not left, f"Settings routes the staff action log misses: {', '.join(left)}"

    def test_the_derivation_finds_the_settings_routes_it_was_written_for(self):
        """Without this a graph that reached nothing would pass the rule above."""
        writers = _settings_writers()
        assert {("routers.settings", "update_settings"), ("routers.fees", "set_fee_settings")} <= writers
        assert {("routers.loans", "put_cell_terms"), ("routers.fees", "remove_card_rule")} <= writers
        keyed = {("routers.settings", "forget_credential_key"), ("routers.settings", "set_source_credential")}
        assert keyed | {("routers.opds", "forget_server_credential")} <= writers

    def test_the_catalogue_routes_let_off_still_forget_a_login(self):
        """A let off that no longer reaches its forget is a stale exception."""
        assert _settings_writers() >= _CATALOGUE_CONFIGURATION
