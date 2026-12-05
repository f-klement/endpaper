"""Tests for backend/auth_backends.py.

The LDAP tests drive a fake directory rather than a real one: what is worth
pinning here is our own logic (the empty-password guard, filter escaping,
shadow accounts, admin group mapping), not ldap3's ability to speak LDAP.
"""

import json
import logging
import os.path
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fastapi import Request
from sqlalchemy import event

import auth_backends
from auth import hash_password
from enums import AuthMode
from models import USERNAME_MAX, User
from tests.helpers import FakeConnection, FakeEntry, directory_with, install_directory, rendered_records

# The forged name and the two predicates, imported rather than copied: they
# carry the argument for which characters forge a line and which do not, and a
# second spelling of that set here would drift against the one that has been
# attacked. `tests/routers/test_auth.py` is their home.
from tests.routers.test_auth import (
    A_NAME_THAT_FORGES_A_LINE,
    _lines_forged_in,
    _one_line,
)

# ── Local ─────────────────────────────────────────────────────────────────────


class TestAuthenticateLocal:
    def test_accepts_the_right_password(self, db):
        db.add(User(username="kim", password_hash=hash_password("password123")))
        db.commit()

        assert auth_backends.authenticate_local(db, "kim", "password123") is not None

    def test_rejects_the_wrong_password(self, db):
        db.add(User(username="kim", password_hash=hash_password("password123")))
        db.commit()

        assert auth_backends.authenticate_local(db, "kim", "wrong") is None

    def test_rejects_an_unknown_username(self, db):
        assert auth_backends.authenticate_local(db, "ghost", "password123") is None

    def test_rejects_an_account_with_no_local_password(self, db):
        """A directory account must not be loggable-into locally, whatever is
        typed. Its password_hash is NULL, and NULL is not a credential."""
        db.add(User(username="kim", password_hash=None, auth_source="ldap"))
        db.commit()

        assert auth_backends.authenticate_local(db, "kim", "") is None
        assert auth_backends.authenticate_local(db, "kim", "anything") is None


# ── LDAP ──────────────────────────────────────────────────────────────────────


class TestAuthenticateLdap:
    def test_an_empty_password_never_reaches_the_directory(self, db, ldap_mode, monkeypatch):
        """The single most important assertion in this file.

        Most LDAP servers treat a bind with an empty password as an ANONYMOUS
        bind and return success. Forwarding one would turn "leave the password
        blank" into a login as anybody in the directory.
        """
        called = False

        def must_not_connect(*args: object, **kwargs: object) -> None:
            nonlocal called
            called = True
            raise AssertionError("connected to the directory with an empty password")

        monkeypatch.setattr(auth_backends, "_connect", must_not_connect)

        assert auth_backends.authenticate_ldap(db, "kim", "") is None
        assert called is False

    def test_a_successful_bind_creates_a_shadow_account(self, db, ldap_mode, monkeypatch):
        directory_with(monkeypatch)

        user = auth_backends.authenticate_ldap(db, "kim", "correct-horse")

        assert user is not None
        assert user.username == "kim"
        assert user.password_hash is None
        assert user.auth_source == AuthMode.LDAP.value

    def test_signing_in_again_reuses_the_same_account(self, db, ldap_mode, monkeypatch):
        directory_with(monkeypatch)
        first = auth_backends.authenticate_ldap(db, "kim", "correct-horse")
        directory_with(monkeypatch)
        second = auth_backends.authenticate_ldap(db, "kim", "correct-horse")

        assert first is not None
        assert second is not None
        assert first.id == second.id
        assert db.query(User).filter(User.username == "kim").count() == 1

    def test_a_service_account_the_directory_refuses_is_a_failed_login(self, db, ldap_mode, monkeypatch):
        # The directory holds kim and would accept the member's bind, so only
        # the refused service bind can make this a failure. With no entry the
        # search alone returns None and the bind's answer is never read.
        kim = FakeEntry("uid=kim,ou=people,dc=example,dc=org", "kim", [])
        handed_out = install_directory(
            monkeypatch,
            [
                FakeConnection(bind_results=[False], entries=[kim]),
                FakeConnection(bind_results=[True], entries=[]),
            ],
        )

        assert auth_backends.authenticate_ldap(db, "kim", "correct-horse") is None
        assert len(handed_out) == 1
        assert handed_out[0].searched_filter is None

    def test_a_wrong_password_fails_the_user_bind(self, db, ldap_mode, monkeypatch):
        directory_with(monkeypatch, user_bind=False)

        assert auth_backends.authenticate_ldap(db, "kim", "wrong") is None

    def test_no_matching_entry_is_a_plain_failure(self, db, ldap_mode, monkeypatch):
        install_directory(monkeypatch, [FakeConnection(bind_results=[True], entries=[])])

        assert auth_backends.authenticate_ldap(db, "ghost", "whatever") is None

    def test_an_ambiguous_filter_is_refused(self, db, ldap_mode, monkeypatch):
        """Two matches means the filter is wrong. Picking one would be picking
        an identity at random."""
        entries = [
            FakeEntry("uid=kim,ou=a", "kim", []),
            FakeEntry("uid=kim,ou=b", "kim", []),
        ]
        install_directory(monkeypatch, [FakeConnection(bind_results=[True], entries=entries)])

        assert auth_backends.authenticate_ldap(db, "kim", "whatever") is None

    def test_the_username_is_escaped_into_the_filter(self, db, ldap_mode, monkeypatch):
        # Without escaping, a crafted username rewrites the search.
        handed_out = directory_with(monkeypatch)

        auth_backends.authenticate_ldap(db, "kim)(|(uid=*", "correct-horse")

        used = handed_out[0].searched_filter or ""
        assert "kim)(|(uid=*" not in used
        assert r"\29" in used or r"\28" in used

    def test_the_directory_spelling_of_the_name_wins(self, db, ldap_mode, monkeypatch):
        """Otherwise "Kim" and "kim" become two accounts with two libraries."""
        entry = FakeEntry("uid=kim,ou=people", "kim", [])
        install_directory(
            monkeypatch,
            [
                FakeConnection(bind_results=[True], entries=[entry]),
                FakeConnection(bind_results=[True], entries=[]),
            ],
        )

        user = auth_backends.authenticate_ldap(db, "KIM", "correct-horse")

        assert user is not None
        assert user.username == "kim"

    def test_an_unreachable_directory_is_a_failed_login_not_a_500(self, db, ldap_mode, monkeypatch):
        from ldap3.core.exceptions import LDAPException

        def explode(*args: object, **kwargs: object) -> None:
            raise LDAPException("connection refused")

        monkeypatch.setattr(auth_backends, "_connect", explode)

        assert auth_backends.authenticate_ldap(db, "kim", "correct-horse") is None


@pytest.fixture
def not_first(db):
    """Somebody already exists, so the account under test is not the first.

    The first account in a library is an admin whatever the directory says,
    because proxy and LDAP mode refuse registration and a deployment whose
    group header is not configured would otherwise have no administrator and
    no way to get one. These tests are about group membership, which only
    decides anything from the second account onwards.
    """
    db.add(User(username="somebody-else", password_hash=None, is_admin=False))
    db.commit()


class TestLdapAdminGroup:
    def test_membership_grants_admin(self, db, ldap_mode, monkeypatch, not_first):
        directory_with(monkeypatch, groups=["cn=librarians,ou=groups,dc=example,dc=org"])

        user = auth_backends.authenticate_ldap(db, "kim", "correct-horse")

        assert user is not None
        assert user.is_admin is True

    def test_absence_does_not(self, db, ldap_mode, monkeypatch, not_first):
        directory_with(monkeypatch, groups=["cn=readers,ou=groups,dc=example,dc=org"])

        user = auth_backends.authenticate_ldap(db, "kim", "correct-horse")

        assert user is not None
        assert user.is_admin is False

    def test_with_no_admin_group_configured_no_group_grants_admin(
        self, db, ldap_mode, monkeypatch, not_first
    ):
        monkeypatch.delenv("LDAP_ADMIN_GROUP")
        directory_with(monkeypatch, groups=["cn=librarians,ou=groups,dc=example,dc=org"])

        user = auth_backends.authenticate_ldap(db, "kim", "correct-horse")

        assert user is not None
        assert user.is_admin is False

    def test_admin_is_re_evaluated_on_every_sign_in(self, db, ldap_mode, monkeypatch, not_first):
        """Removing someone from the admin group in the directory has to take
        effect, rather than being frozen at whatever it was on first login."""
        directory_with(monkeypatch, groups=["cn=librarians,ou=groups,dc=example,dc=org"])
        promoted = auth_backends.authenticate_ldap(db, "kim", "correct-horse")
        assert promoted is not None
        assert promoted.is_admin is True

        directory_with(monkeypatch, groups=[])
        demoted = auth_backends.authenticate_ldap(db, "kim", "correct-horse")

        assert demoted is not None
        assert demoted.is_admin is False


# ── Proxy ─────────────────────────────────────────────────────────────────────


def request_with(headers: dict[str, str]) -> Request:
    """A stand-in for a Request.

    `user_from_proxy_headers` reads nothing but `.headers`, so a full Request
    would be scaffolding for its own sake. The cast records that this is a
    deliberate partial double rather than an oversight.
    """
    return cast(Request, SimpleNamespace(headers=headers))


class TestProxyHeaders:
    @pytest.fixture(autouse=True)
    def proxy_mode(self, monkeypatch):
        monkeypatch.setenv("AUTH_MODE", "proxy")
        monkeypatch.setenv("PROXY_ADMIN_GROUP", "librarians")

    def test_names_the_member(self, db):
        user = auth_backends.user_from_proxy_headers(db, request_with({"Remote-User": "kim"}))

        assert user is not None
        assert user.username == "kim"
        assert user.auth_source == AuthMode.PROXY.value
        assert user.password_hash is None

    def test_no_header_is_no_user(self, db):
        assert auth_backends.user_from_proxy_headers(db, request_with({})) is None

    def test_an_empty_header_is_no_user(self, db):
        assert auth_backends.user_from_proxy_headers(db, request_with({"Remote-User": "  "})) is None

    def test_the_admin_group_grants_admin(self, db):
        user = auth_backends.user_from_proxy_headers(
            db, request_with({"Remote-User": "kim", "Remote-Groups": "readers,librarians"})
        )

        assert user is not None
        assert user.is_admin is True

    def test_other_groups_do_not(self, db, not_first):
        user = auth_backends.user_from_proxy_headers(
            db, request_with({"Remote-User": "kim", "Remote-Groups": "readers"})
        )

        assert user is not None
        assert user.is_admin is False

    def test_a_custom_header_name_is_honoured(self, db, monkeypatch):
        monkeypatch.setenv("PROXY_USER_HEADER", "X-Forwarded-User")

        user = auth_backends.user_from_proxy_headers(db, request_with({"X-Forwarded-User": "kim"}))

        assert user is not None
        assert user.username == "kim"

    def test_the_same_member_reuses_one_account(self, db):
        first = auth_backends.user_from_proxy_headers(db, request_with({"Remote-User": "kim"}))
        second = auth_backends.user_from_proxy_headers(db, request_with({"Remote-User": "kim"}))

        assert first is not None
        assert second is not None
        assert first.id == second.id


# ── Dispatch ──────────────────────────────────────────────────────────────────


class TestDispatch:
    def test_local_mode_uses_the_local_backend(self, db, monkeypatch):
        monkeypatch.setenv("AUTH_MODE", "local")
        db.add(User(username="kim", password_hash=hash_password("password123")))
        db.commit()

        assert auth_backends.authenticate(db, "kim", "password123") is not None

    def test_proxy_mode_never_authenticates_a_password(self, db, monkeypatch):
        """There is nothing to check: the proxy already did the authenticating,
        and accepting a password here would be a second, weaker door."""
        monkeypatch.setenv("AUTH_MODE", "proxy")
        db.add(User(username="kim", password_hash=hash_password("password123")))
        db.commit()

        assert auth_backends.authenticate(db, "kim", "password123") is None

    @pytest.mark.parametrize(("mode", "expected"), [("local", True), ("ldap", False), ("proxy", False)])
    def test_signup_is_only_offered_when_we_own_the_passwords(self, monkeypatch, mode, expected):
        monkeypatch.setenv("AUTH_MODE", mode)
        assert auth_backends.local_signup_allowed() is expected


class TestProxyIdentityIsBounded:
    """A header cannot be authenticated from here. It can be bounded.

    On 2026-08-18 a pod inside the cluster sent `Remote-User: intruder`
    straight to the Service and left a permanent admin account behind. The
    NetworkPolicy in front of the Service is what stops that reaching the app
    at all; these are what stop a header that does arrive becoming a row
    nobody can explain.
    """

    @pytest.fixture(autouse=True)
    def proxy_mode(self, monkeypatch):
        monkeypatch.setenv("AUTH_MODE", "proxy")

    @pytest.mark.parametrize(
        "username",
        [
            # Off `USERNAME_MAX`, which is where `_PROXY_USERNAME` takes its
            # own repeat from, so the case stays "one past the bound" when the
            # column moves. A written 51 reddens the first time the column is
            # widened, with nothing broken.
            "x" * (USERNAME_MAX + 1),
            "x" * 4000,
            "has space",
            "-leading-dash",
            "semi;colon",
            "sql'injection",
            "new\nline",
            "../traversal",
            "<script>",
            "",
        ],
    )
    def test_a_name_that_is_not_a_username_is_refused(self, db, username):
        request = request_with({"Remote-User": username})

        assert auth_backends.user_from_proxy_headers(db, request) is None
        assert db.query(User).count() == 0

    @pytest.mark.parametrize(
        "username",
        ["rose", "local_admin", "a.b-c_d", "user@example.com", "x" * USERNAME_MAX],
    )
    def test_an_ordinary_name_still_works(self, db, username):
        request = request_with({"Remote-User": username})

        user = auth_backends.user_from_proxy_headers(db, request)

        assert user is not None
        assert user.username == username

    def test_a_refusal_is_logged_loudly_with_the_peer(self, db, caplog):
        """The only trace the incident left was an INFO line nobody watched."""
        with caplog.at_level(logging.WARNING):
            auth_backends.user_from_proxy_headers(db, request_with({"Remote-User": "bad name"}))

        assert any("Refused a proxy identity" in record.message for record in caplog.records)

    def test_a_refused_header_cannot_forge_a_log_line(self, db, caplog):
        """The line records a header the regex has just refused, so a forged
        name is the input it is built for rather than an edge case. It names
        the header's length and never its value."""
        with caplog.at_level(logging.WARNING, logger="endpaper.auth"):
            auth_backends.user_from_proxy_headers(
                db, request_with({"Remote-User": A_NAME_THAT_FORGES_A_LINE})
            )

        records = [r for r in caplog.records if r.name == "endpaper.auth"]
        assert records, "the refusal did not fire, so this proved nothing"
        assert all(_one_line(record) for record in records)
        assert not _lines_forged_in(caplog.text)

    def test_creating_an_account_is_logged_at_warning(self, db, caplog):
        with caplog.at_level(logging.WARNING):
            auth_backends.upsert_directory_user(db, "newcomer", is_admin=True, source=AuthMode.PROXY)

        created = [r for r in caplog.records if "Created account" in r.message]
        assert created
        assert created[0].levelno == logging.WARNING

    def test_an_unchanged_identity_writes_nothing(self, db):
        """Every request reaches this in proxy mode.

        An unconditional commit was a write per request against the one SQLite
        writer, and an audit trail that could never say when anything actually
        changed.
        """
        auth_backends.upsert_directory_user(db, "rose", is_admin=False, source=AuthMode.PROXY)

        writes: list[str] = []

        def record(conn, cursor, statement, *rest):
            writes.append(statement)

        event.listen(db.get_bind(), "before_cursor_execute", record)
        try:
            auth_backends.upsert_directory_user(db, "rose", is_admin=False, source=AuthMode.PROXY)
        finally:
            event.remove(db.get_bind(), "before_cursor_execute", record)

        assert not any(statement.lstrip().upper().startswith("UPDATE") for statement in writes)

    def test_a_change_of_admin_rights_is_logged(self, db, caplog, monkeypatch):
        monkeypatch.setenv("PROXY_ADMIN_GROUP", "librarians")
        db.add(User(username="somebody-else", password_hash=None, is_admin=False))
        db.commit()
        auth_backends.upsert_directory_user(db, "rose", is_admin=False, source=AuthMode.PROXY)

        with caplog.at_level(logging.WARNING):
            auth_backends.upsert_directory_user(db, "rose", is_admin=True, source=AuthMode.PROXY)

        assert any("Admin rights for" in record.message for record in caplog.records)


class TestAdminBootstrap:
    """A library nobody can administer is the failure mode this prevents.

    Proxy and LDAP mode refuse registration, and `is_admin` comes only from
    the configured group. A stranger deploying this image with
    `AUTH_MODE=proxy` and no groups header would otherwise get a catalogue
    with no settings, no metadata key, no backup and no way to grant
    themselves any of it, recoverable only by editing the database by hand.
    """

    @pytest.fixture(autouse=True)
    def proxy_mode(self, monkeypatch):
        monkeypatch.setenv("AUTH_MODE", "proxy")

    def test_the_first_account_is_an_admin_whatever_the_directory_says(self, db):
        user = auth_backends.upsert_directory_user(db, "founder", is_admin=False, source=AuthMode.PROXY)
        assert user is not None
        assert user.is_admin is True

    def test_the_second_account_is_not(self, db):
        auth_backends.upsert_directory_user(db, "founder", is_admin=False, source=AuthMode.PROXY)
        second = auth_backends.upsert_directory_user(db, "later", is_admin=False, source=AuthMode.PROXY)
        assert second is not None
        assert second.is_admin is False

    def test_a_configured_group_still_grants_admin(self, db, monkeypatch):
        monkeypatch.setenv("PROXY_ADMIN_GROUP", "librarians")
        auth_backends.upsert_directory_user(db, "founder", is_admin=False, source=AuthMode.PROXY)
        second = auth_backends.upsert_directory_user(db, "later", is_admin=True, source=AuthMode.PROXY)
        assert second is not None
        assert second.is_admin is True


class TestSwitchingToADirectoryDoesNotDemote:
    """Turning proxy or LDAP auth on stripped the existing admin, silently.

    `is_admin` is re-applied on every request, and a header carrying no group
    means False, so the local admin lost their rights on their first page
    load with no message and no way back.
    """

    def test_an_existing_admin_keeps_their_rights(self, db, monkeypatch):
        monkeypatch.setenv("AUTH_MODE", "proxy")
        monkeypatch.delenv("PROXY_ADMIN_GROUP", raising=False)
        db.add(User(username="owner", password_hash="x", is_admin=True))
        db.add(User(username="other", password_hash="x", is_admin=False))
        db.commit()

        user = auth_backends.upsert_directory_user(db, "owner", is_admin=False, source=AuthMode.PROXY)

        assert user is not None
        assert user.is_admin is True

    def test_a_configured_group_can_still_demote(self, db, monkeypatch):
        """Demotion is a directory decision, not an accident of configuration."""
        monkeypatch.setenv("AUTH_MODE", "proxy")
        monkeypatch.setenv("PROXY_ADMIN_GROUP", "librarians")
        db.add(User(username="owner", password_hash="x", is_admin=True))
        db.add(User(username="other", password_hash="x", is_admin=False))
        db.commit()

        user = auth_backends.upsert_directory_user(db, "owner", is_admin=False, source=AuthMode.PROXY)

        assert user is not None
        assert user.is_admin is False

    def test_a_non_admin_is_not_promoted_by_the_same_rule(self, db, monkeypatch):
        monkeypatch.setenv("AUTH_MODE", "proxy")
        monkeypatch.delenv("PROXY_ADMIN_GROUP", raising=False)
        db.add(User(username="owner", password_hash="x", is_admin=True))
        db.add(User(username="other", password_hash="x", is_admin=False))
        db.commit()

        user = auth_backends.upsert_directory_user(db, "other", is_admin=False, source=AuthMode.PROXY)

        assert user is not None
        assert user.is_admin is False


# ── Test accounts are never adopted ───────────────────────────────────────────


class TestATestAccountIsNeverAdopted:
    """The collision this feature would otherwise have introduced.

    `upsert_directory_user` matches on **username**, so a directory identity
    named like an admin-created test account would adopt its row: `auth_source`
    flips, and the test account's books, loans and notes become that member's.
    The test account is renamed aside instead. See `docs/decisions.md`.
    """

    @pytest.fixture(autouse=True)
    def proxy_mode(self, monkeypatch):
        monkeypatch.setenv("AUTH_MODE", "proxy")

    @pytest.fixture
    def alice(self, db) -> User:
        """A test account, and an admin so the row is never the first one."""
        db.add(User(username="admin", password_hash=hash_password("password123"), is_admin=True))
        account = User(
            username="alice",
            password_hash=hash_password("password123"),
            is_test_account=True,
        )
        db.add(account)
        db.commit()
        db.refresh(account)
        return account

    def test_the_directory_identity_gets_a_row_of_its_own(self, db, alice):
        user = auth_backends.upsert_directory_user(db, "alice", is_admin=False, source=AuthMode.PROXY)

        assert user is not None
        assert user.id != alice.id
        assert user.username == "alice"
        assert user.auth_source == AuthMode.PROXY.value
        assert user.password_hash is None

    def test_the_test_account_is_renamed_rather_than_flipped(self, db, alice):
        auth_backends.upsert_directory_user(db, "alice", is_admin=False, source=AuthMode.PROXY)

        db.refresh(alice)
        assert alice.username == "alice-2"
        assert alice.is_test_account is True
        assert alice.auth_source == AuthMode.LOCAL.value
        assert alice.password_hash is not None

    def test_it_keeps_the_books_it_had(self, db, alice):
        from models import Book

        db.add(Book(title="Only alice can see this", is_private=True, added_by_user_id=alice.id))
        db.commit()

        adopted = auth_backends.upsert_directory_user(db, "alice", is_admin=False, source=AuthMode.PROXY)

        assert adopted is not None
        book = db.query(Book).join(Book.instance).filter(Book.title == "Only alice can see this").one()
        assert book.added_by_user_id == alice.id
        assert book.added_by_user_id != adopted.id

    def test_the_next_free_suffix_is_used(self, db, alice):
        db.add(User(username="alice-2", password_hash=hash_password("password123")))
        db.commit()

        auth_backends.upsert_directory_user(db, "alice", is_admin=False, source=AuthMode.PROXY)

        db.refresh(alice)
        assert alice.username == "alice-3"

    def test_the_new_name_still_fits_the_column(self, db):
        """`users.username` is `String(USERNAME_MAX)`, and SQLite would not complain.

        **The width is read rather than written.** This arm is the one whose
        subject is the fit, so a literal here reddens it on the commit that
        widens the column, saying a name does not fit when it does.
        """
        db.add(User(username="admin", password_hash=hash_password("password123"), is_admin=True))
        long_name = "a" * USERNAME_MAX
        db.add(
            User(
                username=long_name,
                password_hash=hash_password("password123"),
                is_test_account=True,
            )
        )
        db.commit()

        auth_backends.upsert_directory_user(db, long_name, is_admin=False, source=AuthMode.PROXY)

        renamed = db.query(User).filter(User.is_test_account.is_(True)).one()
        # **Against the column, not against the constant this fixture is built
        # from.** Both sides reading `USERNAME_MAX` checks the truncation
        # against itself, so moving the model's own width leaves this green
        # while the name no longer fits the column it invokes.
        declared = getattr(User.__table__.columns["username"].type, "length", None)
        # A column with no declared length has no fit to test, so say so rather
        # than comparing against None.
        assert declared is not None
        assert len(renamed.username) <= declared
        assert renamed.username.endswith("-2")

    def test_the_rename_is_logged_loudly(self, db, alice, caplog):
        """A username changing without anybody asking has to be findable."""
        with caplog.at_level(logging.WARNING):
            auth_backends.upsert_directory_user(db, "alice", is_admin=False, source=AuthMode.PROXY)

        renames = [r for r in caplog.records if "Renamed the test account" in r.message]
        assert renames
        assert renames[0].levelno == logging.WARNING

    def test_an_ordinary_local_account_is_still_adopted(self, db):
        """The other half of the rule: a local account from before the switch
        to a directory keeps its row, its books and its history."""
        db.add(User(username="admin", password_hash=hash_password("password123"), is_admin=True))
        existing = User(username="kim", password_hash=hash_password("password123"))
        db.add(existing)
        db.commit()
        db.refresh(existing)

        adopted = auth_backends.upsert_directory_user(db, "kim", is_admin=False, source=AuthMode.PROXY)

        assert adopted is not None
        assert adopted.id == existing.id
        assert adopted.auth_source == AuthMode.PROXY.value


# ── A directory name the column cannot hold ───────────────────────────────────


def _declared_username_width() -> int:
    """`users.username`'s own width, read rather than written.

    **Against the column, not against the constant the fixtures are built
    from**, which is the reason `test_the_new_name_still_fits_the_column`
    gives: both sides reading `USERNAME_MAX` checks the bound against itself
    and stays green on the commit that moves the column.
    """
    declared = getattr(User.__table__.columns["username"].type, "length", None)
    # A column with no declared width has no bound to test, so say so rather
    # than comparing against None.
    assert declared is not None
    return int(declared)


class TestADirectoryNameWiderThanTheColumnIsRefused:
    """SQLite does not enforce `String(USERNAME_MAX)`, so the bound is applied
    in `upsert_directory_user`, which is where both directory doors meet.

    **Refused rather than truncated, and the arm below that matters most is
    the adoption one.** The funnel matches on `User.username`, which is
    unique, so a truncation would land two directory identities sharing a
    prefix on one row and hand the second the first's books, with a 200 and
    nothing in the log.
    """

    #: How much of an opening the two refusals compared below may share. Both
    #: report a refusal and both open `Refused a `, so that much is what they
    #: have in common while having nothing in common; anything past it is a
    #: grep that matches both. Measured over the two messages: ten characters
    #: today, sixteen under the reword that reads as green, twenty four under
    #: this branch's own earlier wording.
    LONGEST_SHARED_OPENING = "Refused a "

    def test_a_name_one_character_past_the_column_writes_no_row(self, db):
        too_wide = "a" * (_declared_username_width() + 1)

        assert auth_backends.upsert_directory_user(db, too_wide, is_admin=False, source=AuthMode.LDAP) is None
        assert db.query(User).count() == 0

    def test_a_name_carrying_a_nul_writes_no_row(self, db):
        """The other name the column cannot hold: Postgres text refuses a NUL,
        and did so at the lookup as a driver error rather than a refusal."""
        refused = auth_backends.upsert_directory_user(db, "kim\x00", is_admin=False, source=AuthMode.LDAP)

        assert refused is None
        assert db.query(User).count() == 0

    def test_a_name_of_exactly_the_column_width_signs_in(self, db):
        """The accepting case, without which refusing everything satisfies the
        rule above."""
        widest = "a" * _declared_username_width()

        user = auth_backends.upsert_directory_user(db, widest, is_admin=False, source=AuthMode.LDAP)

        assert user is not None
        assert user.username == widest
        assert db.query(User).filter(User.username == widest).one()

    def test_a_refused_name_does_not_adopt_the_row_its_prefix_owns(self, db):
        """The discriminating case between refusing and truncating.

        Truncating the second name would match the first row and flip its
        `auth_source`, its books and its loans onto whoever signed in second.
        """
        # An admin already exists, so the bootstrap rule does not make the
        # first directory row one and `is_admin` below is this arm's subject
        # rather than that rule's.
        db.add(User(username="admin", password_hash=hash_password("password123"), is_admin=True))
        db.commit()

        width = _declared_username_width()
        first = auth_backends.upsert_directory_user(db, "a" * width, is_admin=False, source=AuthMode.LDAP)
        assert first is not None

        second = auth_backends.upsert_directory_user(
            db, "a" * width + "b", is_admin=True, source=AuthMode.LDAP
        )

        assert second is None
        db.refresh(first)
        assert first.is_admin is False
        assert db.query(User).count() == 2

    @pytest.mark.sqlite_only(reason="stores a row wider than its VARCHAR, which only SQLite does")
    def test_a_row_already_wider_than_the_column_can_no_longer_sign_in(self, db):
        """The residue, pinned as deliberate rather than left to be found.

        The check sits above the lookup, so a row written before this change
        or restored through Core is refused before it is ever matched. It
        cuts both ways by one mechanism: it locks out a leftover row of the
        2026-08-18 class, which is wanted, and a legitimate member whose
        directory name is long, which is not. The member sees a generic
        failed login, and the WARNING names the width and the name so an
        operator can find them and rename the row.

        Moving the check below the lookup, so that it bound creation only,
        is a different design: the wide row would sign in and go on writing
        its own log lines.
        """
        wide = "a" * (_declared_username_width() + 1)
        db.add(
            User(
                username=wide,
                password_hash=None,
                auth_source=AuthMode.LDAP.value,
            )
        )
        db.commit()

        assert auth_backends.upsert_directory_user(db, wide, is_admin=False, source=AuthMode.LDAP) is None
        assert db.query(User).filter(User.username == wide).one()

    def test_the_ldap_door_answers_none_rather_than_raising(self, db, ldap_mode, monkeypatch):
        """A refused sign-in, not a 500. Both callers already answer
        `User | None`, so nothing downstream learns a new shape."""
        entry = FakeEntry(
            "uid=kim,ou=people,dc=example,dc=org",
            "k" * (_declared_username_width() + 1),
            [],
        )
        install_directory(
            monkeypatch,
            [
                FakeConnection(bind_results=[True], entries=[entry]),
                FakeConnection(bind_results=[True], entries=[]),
            ],
        )

        assert auth_backends.authenticate_ldap(db, "kim", "password123") is None
        assert db.query(User).count() == 0

    def test_the_refusal_names_the_width_at_warning(self, db, caplog):
        """At WARNING, because the refusal is a lockout of a legitimate member.

        **Driven as LDAP because that is the door that reaches it.**
        `_PROXY_USERNAME` derives its repeat from the column, so no
        proxy-sourced name of this width survives the regex. The name itself
        is never logged: `TestNoDirectoryRecordNamesTheAccount`.
        """
        width = _declared_username_width()

        with caplog.at_level(logging.WARNING, logger="endpaper.auth"):
            auth_backends.upsert_directory_user(db, "a" * (width + 1), is_admin=False, source=AuthMode.LDAP)

        refusals = [r for r in caplog.records if "users.username cannot hold" in r.getMessage()]
        assert refusals
        assert refusals[0].levelno == logging.WARNING
        assert str(width + 1) in refusals[0].getMessage()

    def test_the_two_refusals_do_not_share_a_grep_prefix(self, db, caplog):
        """One is an unauthenticated header, the other a directory attribute.

        With the source value at the front the funnel's refusal would open
        `Refused a proxy identity` too, and an alert rule or log filter keyed
        on that prefix would conflate two events of different provenance.

        **The funnel is driven source-agnostically here and that is
        deliberate**, unlike the arm above, which takes the door that reaches
        it. The collision only ever existed in the proxy spelling, so an LDAP
        refusal could not show it, and the funnel is a public function a
        fourth door could hand a proxy-sourced name to.

        **The property, not one literal.** Pinning the string the collision
        happened to take passes on the next rewording that collides: `Refused
        a proxy sign-in: users.username cannot hold ...` shares `Refused a
        proxy ` and reads as green. What an alert rule keys on is a shared
        opening, so what is asserted is that these two share no more of one
        than the words that say a refusal happened.
        """
        with caplog.at_level(logging.WARNING, logger="endpaper.auth"):
            auth_backends.user_from_proxy_headers(db, request_with({"Remote-User": "bad name"}))
            auth_backends.upsert_directory_user(
                db,
                "a" * (_declared_username_width() + 1),
                is_admin=False,
                source=AuthMode.PROXY,
            )

        messages = [r.getMessage() for r in caplog.records if r.name == "endpaper.auth"]
        assert len(messages) == 2, messages
        header_refusal, funnel_refusal = messages
        assert "Refused a proxy identity" in header_refusal, (
            "the header refusal is not the message this compared, so the comparison below proved nothing"
        )

        # Two log messages, not paths: the shared characters are what a grep rule
        # matches, so commonpath, which RUF071 offers, would compare the wrong thing.
        shared = os.path.commonprefix([header_refusal, funnel_refusal])  # noqa: RUF071
        assert len(shared) <= len(self.LONGEST_SHARED_OPENING), (
            "the two refusals now share a grep prefix, so one alert rule "
            "matches an unauthenticated header event and a directory "
            f"attribute event alike. shared {shared!r}, at most "
            f"{self.LONGEST_SHARED_OPENING!r}"
        )


def _upsert(db, name: str, *, is_admin: bool) -> User | None:
    return auth_backends.upsert_directory_user(db, name, is_admin=is_admin, source=AuthMode.PROXY)


def _held(db, name: str, is_admin: bool) -> str:
    """A proxy account already on file under `name`, beside another so it is not the first."""
    db.add_all(
        [
            User(username="someone-else", auth_source=AuthMode.PROXY.value),
            User(username=name, auth_source=AuthMode.PROXY.value, is_admin=is_admin),
        ]
    )
    db.commit()
    return name


def _an_address_moves(db, name: str, monkeypatch) -> None:
    monkeypatch.setenv("PROXY_EMAIL_HEADER", "Remote-Email")
    auth_backends.upsert_directory_user(
        db, _held(db, name, False), is_admin=False, source=AuthMode.PROXY, email=f"{name}@example.org"
    )


def _two_entries_answer(db, name: str, monkeypatch) -> None:
    for variable, value in (
        ("AUTH_MODE", "ldap"),
        ("LDAP_URL", "ldap://directory.invalid"),
        ("LDAP_USER_BASE_DN", "ou=people,dc=example,dc=org"),
    ):
        monkeypatch.setenv(variable, value)
    entry = FakeEntry(f"uid={name},ou=people,dc=example,dc=org", name, [])
    install_directory(monkeypatch, [FakeConnection(bind_results=[True], entries=[entry, entry])])
    auth_backends.authenticate_ldap(db, name, "password123")


def _first_account(db, name: str, monkeypatch) -> None:
    _upsert(db, name, is_admin=False)


def _admin_kept(db, name: str, monkeypatch) -> None:
    _upsert(db, _held(db, name, True), is_admin=False)


def _admin_changed(db, name: str, monkeypatch) -> None:
    _upsert(db, _held(db, name, False), is_admin=True)


def _nul_refused(db, name: str, monkeypatch) -> None:
    _upsert(db, name + "\x00", is_admin=False)


class TestNoDirectoryRecordNamesTheAccount:
    """A directory sign in names an account by its id, never by a name, typed or the directory's.

    Read off the JSON rendering, so a field carrying the name is seen as well as the message.
    The name is distinctive, so finding it anywhere in a record is the defect.
    """

    NAME = "kim-the-directory-name"

    def _directory_resolving(self, monkeypatch, name: str, email: str | None = None) -> None:
        entry = FakeEntry("uid=kim,ou=people,dc=example,dc=org", name, [], email=email)
        install_directory(
            monkeypatch,
            [
                FakeConnection(bind_results=[True], entries=[entry]),
                FakeConnection(bind_results=[True], entries=[]),
            ],
        )

    def _naming_it(self, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [record for record in records if self.NAME in json.dumps(record)]

    def test_a_created_account_is_named_by_its_id(self, db, ldap_mode, monkeypatch):
        self._directory_resolving(monkeypatch, self.NAME)

        with rendered_records() as records:
            user = auth_backends.authenticate_ldap(db, self.NAME, "password123")

        assert user is not None
        (created,) = [record for record in records if record["event"] == "account.created"]
        assert (created["member_id"], self._naming_it(records)) == (user.id, [])

    def test_a_renamed_test_account_is_named_by_its_id(self, db, ldap_mode, monkeypatch):
        test_account = User(
            username=self.NAME, password_hash=hash_password("password123"), is_test_account=True
        )
        db.add(test_account)
        db.commit()
        self._directory_resolving(monkeypatch, self.NAME)

        with rendered_records() as records:
            auth_backends.authenticate_ldap(db, self.NAME, "password123")

        (renamed,) = [record for record in records if record["event"] == "test_account.renamed"]
        assert (renamed["account_id"], self._naming_it(records)) == (test_account.id, [])

    def test_a_name_the_column_cannot_hold_is_refused_by_its_length(self, db):
        refused = self.NAME + "w" * _declared_username_width()

        with rendered_records() as records:
            auth_backends.upsert_directory_user(db, refused, is_admin=False, source=AuthMode.LDAP)

        (refusal,) = [record for record in records if record["event"] == "identity.refused"]
        assert (refusal["reason"], refusal["length"], self._naming_it(records)) == ("width", len(refused), [])

    def test_a_refused_address_names_the_attribute_and_not_the_member(self, db, ldap_mode, monkeypatch):
        monkeypatch.setenv("LDAP_EMAIL_ATTRIBUTE", "mail")
        self._directory_resolving(monkeypatch, self.NAME, email="not-an-address")

        with rendered_records() as records:
            auth_backends.authenticate_ldap(db, self.NAME, "password123")

        (refusal,) = [record for record in records if record["event"] == "account_email.refused"]
        assert (refusal["attribute"], self._naming_it(records)) == ("mail", [])

    def test_a_refused_proxy_header_is_logged_by_its_length(self, db):
        with rendered_records() as records:
            auth_backends.user_from_proxy_headers(db, request_with({"Remote-User": self.NAME + " forged"}))

        (refusal,) = [record for record in records if record["event"] == "proxy_identity.refused"]
        assert (refusal["length"], self._naming_it(records)) == (len(self.NAME) + 7, [])

    def test_a_service_bind_failure_names_the_result_and_not_the_dn(self, ldap_mode, monkeypatch):
        refusing = FakeConnection(bind_results=[False], entries=[])
        refusing.result = {
            "result": 49,
            "description": "invalidCredentials",
            "message": "",
            "dn": "cn=svc,dc=x",
        }
        install_directory(monkeypatch, [refusing])

        with rendered_records() as records:
            auth_backends._look_up_and_bind("password123", "(uid=kim)", "")

        (failure,) = [record for record in records if record["event"] == "ldap_bind.failed"]
        assert (failure["description"], "cn=svc" in json.dumps(records)) == ("invalidCredentials", False)

    @pytest.mark.parametrize(
        ("event", "drive"),
        [
            ("admin.granted", _first_account),
            ("admin.kept", _admin_kept),
            ("admin.changed", _admin_changed),
            ("account_email.changed", _an_address_moves),
            ("identity.refused", _nul_refused),
            ("ldap_search.ambiguous", _two_entries_answer),
        ],
        ids=["granted", "kept", "changed", "address-moved", "nul-refused", "ambiguous"],
    )
    def test_no_other_line_names_the_account_or_its_entry(
        self, db, proxy_mode, monkeypatch, event: str, drive: Callable[..., object]
    ):
        with rendered_records() as records:
            drive(db, self.NAME, monkeypatch)

        assert (event in [record.get("event") for record in records], self._naming_it(records)) == (True, [])


# ── Addresses ─────────────────────────────────────────────────────────────────


class TestWhoOwnsAnAddress:
    """`directory_owns_email` is the whole of the "who may edit it" rule.

    Empty configuration means the directory has no opinion, which is the rule
    `_admin_group_set` already carries for demotion. Everything else in this
    feature reads the answer from here: the API refuses a write with 409 where
    it is true, and `upsert_directory_user` writes the column only where it is.
    """

    def test_a_local_account_is_nobody_elses_to_change(self):
        assert auth_backends.directory_owns_email(AuthMode.LOCAL.value) is False

    def test_ldap_owns_nothing_until_an_attribute_is_named(self, ldap_mode):
        assert auth_backends.directory_owns_email(AuthMode.LDAP.value) is False

    def test_ldap_owns_it_once_an_attribute_is_named(self, ldap_mode, monkeypatch):
        monkeypatch.setenv("LDAP_EMAIL_ATTRIBUTE", "mail")
        assert auth_backends.directory_owns_email(AuthMode.LDAP.value) is True

    def test_proxy_owns_nothing_until_a_header_is_named(self, proxy_mode):
        assert auth_backends.directory_owns_email(AuthMode.PROXY.value) is False

    def test_proxy_owns_it_once_a_header_is_named(self, proxy_mode, monkeypatch):
        monkeypatch.setenv("PROXY_EMAIL_HEADER", "Remote-Email")
        assert auth_backends.directory_owns_email(AuthMode.PROXY.value) is True

    def test_the_two_are_configured_apart(self, ldap_mode, monkeypatch):
        """Naming an LDAP attribute says nothing about a proxy deployment, and
        one function answering for both would make it say something."""
        monkeypatch.setenv("LDAP_EMAIL_ATTRIBUTE", "mail")
        assert auth_backends.directory_owns_email(AuthMode.PROXY.value) is False

    def test_a_stored_source_no_directory_is_configured_for_is_editable(self):
        """`users.auth_source` carries no CheckConstraint, so a restore can
        write a value that is not an `AuthMode` at all. That row belongs to no
        configured directory, which is the answer this returns."""
        assert auth_backends.directory_owns_email("something-a-restore-wrote") is False


class TestTheDirectoryWritesTheAddress:
    def test_an_address_is_stored_when_the_attribute_is_named(self, db, ldap_mode, monkeypatch):
        monkeypatch.setenv("LDAP_EMAIL_ATTRIBUTE", "mail")
        directory_with(monkeypatch, email="kim@example.org")

        user = auth_backends.authenticate_ldap(db, "kim", "password123")

        assert user is not None
        assert user.email == "kim@example.org"

    def test_nothing_is_requested_or_stored_when_it_is_not(self, db, ldap_mode, monkeypatch):
        """The shipped default. The search asks for exactly what it always
        asked for, so an upgrade changes no directory traffic."""
        handed_out = directory_with(monkeypatch, email="kim@example.org")

        user = auth_backends.authenticate_ldap(db, "kim", "password123")

        assert user is not None
        assert user.email is None
        assert handed_out[0].searched_attributes == ["uid", "memberOf"]

    def test_the_attribute_is_added_to_the_search_when_it_is_named(self, db, ldap_mode, monkeypatch):
        monkeypatch.setenv("LDAP_EMAIL_ATTRIBUTE", "mail")
        handed_out = directory_with(monkeypatch, email="kim@example.org")

        auth_backends.authenticate_ldap(db, "kim", "password123")

        assert handed_out[0].searched_attributes == ["uid", "memberOf", "mail"]

    def test_the_address_is_re_applied_on_every_sign_in(self, db, ldap_mode, monkeypatch):
        """The `is_admin` rule, on the address: the directory is authoritative,
        so a change there takes effect at the next login."""
        monkeypatch.setenv("LDAP_EMAIL_ATTRIBUTE", "mail")
        directory_with(monkeypatch, email="kim@example.org")
        auth_backends.authenticate_ldap(db, "kim", "password123")

        directory_with(monkeypatch, email="kim@work.example.org")
        user = auth_backends.authenticate_ldap(db, "kim", "password123")

        assert user is not None
        assert user.email == "kim@work.example.org"

    def test_an_entry_with_no_address_clears_a_stored_one(self, db, ldap_mode, monkeypatch):
        """Absence is the directory speaking, exactly as absence from the admin
        group is a demotion once a group is configured."""
        monkeypatch.setenv("LDAP_EMAIL_ATTRIBUTE", "mail")
        directory_with(monkeypatch, email="kim@example.org")
        auth_backends.authenticate_ldap(db, "kim", "password123")

        directory_with(monkeypatch, email=None)
        user = auth_backends.authenticate_ldap(db, "kim", "password123")

        assert user is not None
        assert user.email is None

    def test_an_empty_attribute_is_the_same_as_an_absent_one(self, db, ldap_mode, monkeypatch):
        monkeypatch.setenv("LDAP_EMAIL_ATTRIBUTE", "mail")
        directory_with(monkeypatch, email="")

        user = auth_backends.authenticate_ldap(db, "kim", "password123")

        assert user is not None
        assert user.email is None

    def test_an_unconfigured_directory_leaves_a_stored_address_alone(self, db, ldap_mode, monkeypatch):
        """The case the whole default turns on. A member typed their address in
        the app; the deployment names no attribute; signing in must not read
        that silence as the directory saying they have none."""
        db.add(
            User(username="kim", password_hash=None, auth_source=AuthMode.LDAP.value, email="kim@example.org")
        )
        db.commit()
        directory_with(monkeypatch)

        user = auth_backends.authenticate_ldap(db, "kim", "password123")

        assert user is not None
        assert user.email == "kim@example.org"

    @pytest.mark.parametrize(
        "value",
        [
            "kim@example.org\nBcc: elsewhere@example.org",
            "kim\x00@example.org",
            "kim\x1b@example.org",
            "kim@example.org,sam@example.org",
            "not an address",
        ],
    )
    def test_a_directory_value_that_is_not_an_address_is_refused(self, db, ldap_mode, monkeypatch, value):
        """A directory attribute is outside this app. `Bcc: someone` in a `To`
        header is what an unchecked one buys, and a NUL is what a character
        class of `\\s@,;<>` lets through."""
        monkeypatch.setenv("LDAP_EMAIL_ATTRIBUTE", "mail")
        directory_with(monkeypatch, email=value)

        user = auth_backends.authenticate_ldap(db, "kim", "password123")

        assert user is not None
        assert user.email is None

    def test_a_directory_value_with_surrounding_whitespace_is_stored_trimmed(
        self, db, ldap_mode, monkeypatch
    ):
        """Not refused, and the distinction is worth stating because a fixture
        here asserted the opposite for one round.

        The property that matters is what ends up in the column, and `strip()`
        runs before the check, so a trailing newline cannot survive into it: a
        directory attribute with a stray newline is a formatting artefact and
        trimming it is right. What `looks_like_address` must refuse on its own
        is what trimming cannot remove, which is the case above.
        """
        monkeypatch.setenv("LDAP_EMAIL_ATTRIBUTE", "mail")
        directory_with(monkeypatch, email="  kim@example.org\n")

        user = auth_backends.authenticate_ldap(db, "kim", "password123")

        assert user is not None
        assert user.email == "kim@example.org"

    def test_a_refused_directory_value_is_a_warning_and_not_a_shrug(self, db, ldap_mode, monkeypatch, caplog):
        """ "The directory named no address" and "the directory named something
        this app will not store" both clear the column and are not the same
        event. They were logged identically at INFO until a reviewer said so."""
        monkeypatch.setenv("LDAP_EMAIL_ATTRIBUTE", "mail")
        directory_with(monkeypatch, email="kim@example.org\nBcc: elsewhere@example.org")

        with caplog.at_level(logging.INFO, logger="endpaper.auth"):
            auth_backends.authenticate_ldap(db, "kim", "password123")

        refusals = [r for r in caplog.records if "not an address" in r.getMessage()]
        assert refusals
        assert refusals[0].levelno == logging.WARNING
        assert "'mail'" in refusals[0].getMessage()
        # The length, never the value: an address is a member's, and this line
        # goes to a log an operator reads.
        assert "@" not in refusals[0].getMessage()

    def test_a_directory_naming_no_address_is_not_logged_as_a_refusal(
        self, db, ldap_mode, monkeypatch, caplog
    ):
        """The other half of the distinction, so the rule above cannot be
        satisfied by warning about everything."""
        monkeypatch.setenv("LDAP_EMAIL_ATTRIBUTE", "mail")

        with caplog.at_level(logging.INFO, logger="endpaper.auth"):
            directory_with(monkeypatch, email=None)
            auth_backends.authenticate_ldap(db, "kim", "password123")

        assert not [r for r in caplog.records if "not an address" in r.getMessage()]

    def test_an_absurdly_long_directory_value_is_refused(self, db, ldap_mode, monkeypatch):
        """SQLite does not enforce `String(320)`, so the bound is applied here.
        The 2026-08-18 incident was a 4000 character header writing a 4000
        character account."""
        monkeypatch.setenv("LDAP_EMAIL_ATTRIBUTE", "mail")
        directory_with(monkeypatch, email="k" * 4000 + "@example.org")

        user = auth_backends.authenticate_ldap(db, "kim", "password123")

        assert user is not None
        assert user.email is None

    def test_the_log_records_the_change_and_never_the_address(self, db, ldap_mode, monkeypatch, caplog):
        monkeypatch.setenv("LDAP_EMAIL_ATTRIBUTE", "mail")
        directory_with(monkeypatch, email="kim@example.org")
        auth_backends.authenticate_ldap(db, "kim", "password123")

        with caplog.at_level(logging.INFO, logger="endpaper.auth"):
            directory_with(monkeypatch, email="kim@work.example.org")
            auth_backends.authenticate_ldap(db, "kim", "password123")

        lines = [record.getMessage() for record in caplog.records]
        assert any("directory set the address for user id" in line for line in lines)
        assert not any("@" in line for line in lines)


class TestTheProxyHeaderCarriesAnAddress:
    def test_the_header_is_stored_when_one_is_named(self, db, proxy_mode, monkeypatch):
        monkeypatch.setenv("PROXY_EMAIL_HEADER", "Remote-Email")
        request = cast(
            Request,
            SimpleNamespace(
                headers={"Remote-User": "kim", "Remote-Email": "kim@example.org"},
                client=SimpleNamespace(host="10.0.0.1"),
            ),
        )

        user = auth_backends.user_from_proxy_headers(db, request)

        assert user is not None
        assert user.email == "kim@example.org"

    def test_a_refused_header_is_a_warning_naming_the_peer(self, db, proxy_mode, monkeypatch, caplog):
        """The same shape the refused `Remote-User` above already logs, on the
        same request and from the same unauthenticated source. It also clears
        the stored address, so INFO would have said "no address here" for a
        header carrying a newline."""
        monkeypatch.setenv("PROXY_EMAIL_HEADER", "Remote-Email")
        request = cast(
            Request,
            SimpleNamespace(
                headers={
                    "Remote-User": "kim",
                    "Remote-Email": "kim@example.org\nBcc: elsewhere@example.org",
                },
                client=SimpleNamespace(host="10.0.0.1"),
            ),
        )

        with caplog.at_level(logging.INFO, logger="endpaper.auth"):
            user = auth_backends.user_from_proxy_headers(db, request)

        assert user is not None
        assert user.email is None
        refusals = [r for r in caplog.records if "not an address" in r.getMessage()]
        assert refusals
        assert refusals[0].levelno == logging.WARNING
        assert "10.0.0.1" in refusals[0].getMessage()
        assert "@" not in refusals[0].getMessage()

    def test_the_header_is_ignored_when_none_is_named(self, db, proxy_mode):
        """An upstream sending `Remote-Email` to a deployment that never asked
        for it is not the deployment's decision, so it is not honoured."""
        request = cast(
            Request,
            SimpleNamespace(
                headers={"Remote-User": "kim", "Remote-Email": "kim@example.org"},
                client=SimpleNamespace(host="10.0.0.1"),
            ),
        )

        user = auth_backends.user_from_proxy_headers(db, request)

        assert user is not None
        assert user.email is None
