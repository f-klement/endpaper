"""Tests for patron_access.py: invites, signing in, the validation door, SIP2, what no response carries."""

import json
from collections.abc import Callable
from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import select, update

import fees
import mail_text
import mailer
import notifications
import patron_access
import patrons
import ratelimit
import settings_store
import sip2
from accounts import now
from auth import verify_password
from database import SessionLocal
from enums import CodeDelivery, OwnershipStatus, PasswordSetVia, PatronCodePurpose, SettingKey
from models import (
    Book,
    Patron,
    PatronAccount,
    PatronCode,
    PatronSession,
    PatronSignInFailure,
    TallyMonth,
    User,
    ValidationCaller,
)
from ratelimit import RateLimit, SlidingWindowLimiter
from tests.helpers import rendered_records

GOOD = "lantern-oak-river"


@pytest.fixture
def patron(db) -> Patron:
    row = Patron(card_number="C1", surname="Anna Kern")
    db.add(row)
    db.commit()
    return row


@pytest.fixture
def desk(db, admin) -> User:
    user = db.get(User, admin["user"]["id"])
    assert user is not None
    return user


def _invite(db, patron, desk, at=None) -> str:
    _row, code = patron_access.issue_code(
        db, patron, PatronCodePurpose.INVITE, CodeDelivery.SLIP, desk, at or now()
    )
    db.commit()
    return code


class TestRedeemingAnInvite:
    def test_an_account_opened_is_counted(self, db, patron, desk):
        code = _invite(db, patron, desk)

        patron_access.redeem(db, code, "anna.k", GOOD, now())

        assert db.query(TallyMonth).filter(TallyMonth.measure == "account_created").one().value == 1

    def test_a_username_taken_counts_no_account(self, db, patron, desk):
        other = Patron(card_number="C2", surname="Other")
        db.add(other)
        db.commit()
        patron_access.redeem(db, _invite(db, other, desk), "anna", GOOD, now())

        patron_access.redeem(db, _invite(db, patron, desk), "anna", GOOD, now())

        assert db.query(TallyMonth).filter(TallyMonth.measure == "account_created").one().value == 1

    def test_a_live_invite_opens_one_account_with_the_chosen_password(self, db, patron, desk):
        code = _invite(db, patron, desk)

        account = patron_access.redeem(db, code, "anna.k", GOOD, now())

        assert isinstance(account, PatronAccount)
        assert (account.patron_id, account.username) == (patron.id, "anna.k")
        assert verify_password(GOOD, account.password_hash)

    def test_a_code_typed_lower_case_with_spaces_is_the_same_code(self, db, patron, desk):
        code = _invite(db, patron, desk)

        assert isinstance(
            patron_access.redeem(db, code.lower().replace("-", " "), "anna", GOOD, now()), PatronAccount
        )

    def test_a_used_code_joins_nobody(self, db, patron, desk):
        code = _invite(db, patron, desk)
        patron_access.redeem(db, code, "anna", GOOD, now())

        assert patron_access.redeem(db, code, "other", GOOD, now()) == patron_access.Refused("code")

    def test_an_expired_code_joins_nobody(self, db, patron, desk):
        code = _invite(db, patron, desk, at=now() - patron_access.INVITE_TTL - timedelta(seconds=1))

        assert patron_access.redeem(db, code, "anna", GOOD, now()) == patron_access.Refused("code")

    def test_a_superseded_code_joins_nobody(self, db, patron, desk):
        first = _invite(db, patron, desk)
        _invite(db, patron, desk)

        assert patron_access.redeem(db, first, "anna", GOOD, now()) == patron_access.Refused("code")

    def test_a_code_spent_between_its_lookup_and_its_update_opens_no_second_account(
        self, db, patron, desk, monkeypatch
    ):
        """The compare and set, under the race the lookup alone cannot see: a
        second tab spends the code after this one found it live."""
        code = _invite(db, patron, desk)
        found = patron_access._live_code

        def spent_by_the_other_tab(session, digest, purpose, at):
            row = found(session, digest, purpose, at)
            session.execute(update(PatronCode).values(used_at=at))
            session.commit()
            return row

        monkeypatch.setattr(patron_access, "_live_code", spent_by_the_other_tab)

        assert patron_access.redeem(db, code, "anna", GOOD, now()) == patron_access.Refused("code")
        assert db.scalars(select(PatronAccount)).all() == []

    def test_a_name_taken_is_said_only_beside_a_valid_code(self, db, patron, desk):
        db.add(Patron(card_number="C2", surname="Ben Roe"))
        db.commit()
        other = db.scalars(select(Patron).where(Patron.card_number == "C2")).one()
        patron_access.redeem(db, _invite(db, other, desk), "anna", GOOD, now())

        assert patron_access.redeem(db, "AAAA-BBBB-CCCC", "anna", GOOD, now()) == patron_access.Refused(
            "code"
        )
        assert patron_access.redeem(
            db, _invite(db, patron, desk), "anna", GOOD, now()
        ) == patron_access.Refused("taken")

    def test_a_reset_code_opens_no_account(self, db, patron, desk):
        _row, code = patron_access.issue_code(
            db, patron, PatronCodePurpose.RESET, CodeDelivery.SLIP, desk, now()
        )
        db.commit()

        assert patron_access.redeem(db, code, "anna.k", GOOD, now()) == patron_access.Refused("code")

    def test_a_code_issued_under_another_secret_key_opens_nothing(self, db, patron, desk, monkeypatch):
        """What an archive restored without the key holds: digests nobody can test a guess against."""
        code = _invite(db, patron, desk)
        monkeypatch.setenv("SECRET_KEY", "another-deployment-key-at-least-32-characters")

        assert patron_access.redeem(db, code, "anna.k", GOOD, now()) == patron_access.Refused("code")

    def test_a_refused_password_leaves_the_code_live(self, db, patron, desk):
        code = _invite(db, patron, desk)
        patron_access.redeem(db, code, "anna", "password", now())

        assert isinstance(patron_access.redeem(db, code, "anna", GOOD, now()), PatronAccount)


class TestThePasswordRules:
    @pytest.mark.parametrize(
        ("password", "reason"),
        [
            ("password", "too_common"),
            ("PassWord1", "too_common"),
            ("Anna.Kern", "is_username"),
            ("c1234567", "is_card_number"),
        ],
    )
    def test_a_common_password_the_username_and_the_card_number_are_refused(self, password, reason):
        assert patron_access.password_refusal(password, "anna.kern", "C1234567") == reason

    def test_a_password_on_no_list_is_admitted(self):
        assert patron_access.password_refusal(GOOD, "anna.kern", "C1234567") is None

    def test_the_vendored_list_is_loaded(self):
        """A list that failed to load would admit every password."""
        assert len(patron_access._COMMON_PASSWORDS) >= 9_000


class TestErasure:
    def test_erase_deletes_the_account_and_every_code_in_its_transaction(self, db, patron, desk):
        patron_access.redeem(db, _invite(db, patron, desk), "anna", GOOD, now())
        _invite(db, patron, desk)

        patrons.erase(db, [patron.id], now())
        db.rollback()

        assert db.scalars(select(PatronAccount)).all() != []
        patrons.erase(db, [patron.id], now())
        db.commit()
        assert db.scalars(select(PatronAccount)).all() == []
        assert db.scalars(select(PatronCode)).all() == []


def _our_response_schemas() -> dict[str, dict]:
    """Every model this app defines, by name, with its serialised JSON schema."""
    import main  # noqa: F401  (imports every router, so every model is built)

    found: dict[str, dict] = {}

    def walk(model: type[BaseModel]) -> None:
        for subclass in model.__subclasses__():
            if subclass.__module__.split(".")[0] in {"schemas", "routers"} and subclass.__name__ not in found:
                found[subclass.__name__] = subclass.model_json_schema(mode="serialization")
            walk(subclass)

    walk(BaseModel)
    return found


def _names(schema: object) -> set[str]:
    """Every property name anywhere in a JSON schema, nested models included."""
    if isinstance(schema, dict):
        own = set(schema["properties"]) if isinstance(schema.get("properties"), dict) else set()
        return own.union(*(_names(value) for value in schema.values()))
    if isinstance(schema, list):
        return set().union(*(_names(item) for item in schema))
    return set()


class TestNoResponseCarriesASecret:
    """The code in one response only, and its digest and the hash in none."""

    def test_only_the_issuing_response_names_the_code(self):
        carriers = {
            name
            for name, schema in _our_response_schemas().items()
            if _names(schema) & {"invite_code", "join_link"}
        }
        assert carriers == {"PatronCodeOut"}

    def test_no_model_names_a_digest_or_a_hash(self):
        carriers = {
            name
            for name, schema in _our_response_schemas().items()
            if _names(schema)
            & {"code_digest", "password_hash", "secret_hash", "pending_email_digest", "due_feed_digest"}
        }
        assert carriers == set()

    def test_the_sweep_reaches_the_patron_record(self):
        """A walk that found nothing would pass both rules above."""
        assert "account" in _names(_our_response_schemas()["PatronOut"])


@pytest.fixture
def cheap(monkeypatch) -> None:
    """bcrypt replaced by an equality, for the tests that count fifty guesses.

    What they pin is the count, not the comparison; the comparison's cost is
    pinned by the route's byte identical arm, which runs the real one.
    """
    monkeypatch.setattr(patron_access, "verify_password", lambda plain, _hash: plain == GOOD)
    monkeypatch.setattr(patron_access, "spend_a_comparison", lambda _plain: None)


@pytest.fixture
def account(db, patron) -> PatronAccount:
    row = PatronAccount(
        patron_id=patron.id,
        username="anna.k",
        password_hash="unused",
        password_set_at=now(),
        password_set_via=PasswordSetVia.INVITE.value,
        created_at=now(),
    )
    db.add(row)
    db.commit()
    return row


def _guess(db, name, times, at):
    return [patron_access.sign_in(db, name, "wrong-guess", at) for _ in range(times)]


def _spray(db, names, at):
    """One wrong guess on each of `names` names."""
    return [patron_access.sign_in(db, f"name{index}", "x", at) for index in range(names)]


def _live(db, session, at):
    return patron_access.live_session(db, session.account_id, session.id, at)


@pytest.mark.usefixtures("cheap", "account")
class TestTheBoundsOfSigningIn:
    @pytest.mark.parametrize("name", ["anna.k", "nobody.here"])
    def test_ten_wrong_in_a_row_rest_a_name_whether_or_not_it_is_held(self, db, name):
        start = now()
        _guess(db, name, patron_access.REST_AFTER, start)

        refused = patron_access.sign_in(db, name, GOOD, start + timedelta(minutes=14))

        assert refused == patron_access.SignInRefused("resting")

    def test_a_rest_ends_after_fifteen_minutes(self, db):
        start = now()
        _guess(db, "anna.k", patron_access.REST_AFTER, start)

        opened = patron_access.sign_in(db, "anna.k", GOOD, start + timedelta(minutes=16))

        assert isinstance(opened, PatronSession)

    @pytest.mark.parametrize("name", ["anna.k", "nobody.here"])
    def test_fifty_wrong_since_a_success_hold_a_name_whether_or_not_it_is_held(self, db, name):
        at = now()
        for _ in range(patron_access.HOLD_AFTER // patron_access.REST_AFTER):
            _guess(db, name, patron_access.REST_AFTER, at)
            at += timedelta(minutes=16)

        refused = patron_access.sign_in(db, name, GOOD, at + timedelta(days=29))

        assert refused == patron_access.SignInRefused("held")

    def test_a_hold_lapses_after_thirty_days(self, db):
        at = now()
        for _ in range(patron_access.HOLD_AFTER // patron_access.REST_AFTER):
            _guess(db, "anna.k", patron_access.REST_AFTER, at)
            at += timedelta(minutes=16)

        opened = patron_access.sign_in(db, "anna.k", GOOD, at + patron_access.HOLD_LASTS)

        assert isinstance(opened, PatronSession)

    def test_a_success_starts_the_count_again(self, db):
        at = now()
        _guess(db, "anna.k", patron_access.REST_AFTER - 1, at)
        patron_access.sign_in(db, "anna.k", GOOD, at)
        _guess(db, "anna.k", patron_access.REST_AFTER - 1, at)

        assert isinstance(patron_access.sign_in(db, "anna.k", GOOD, at), PatronSession)

    def test_the_hundredth_failure_in_an_hour_pages_once(self, db):
        at = now()
        pages = [refused.page for refused in _spray(db, patron_access.PAGE_AFTER + 1, at)]

        assert pages == [False] * (patron_access.PAGE_AFTER - 1) + [True, False]

    def test_a_refused_invite_code_counts_toward_the_page(self, db):
        at = now()
        _spray(db, patron_access.PAGE_AFTER - 1, at)

        assert patron_access.failed_code(db, at) is True

    def test_an_hour_later_the_count_starts_again(self, db):
        at = now()
        _spray(db, patron_access.PAGE_AFTER - 1, at)

        later = patron_access.sign_in(db, "late", "x", at + patron_access.PAGE_WINDOW)

        assert later == patron_access.SignInRefused("unrecognised")


@pytest.mark.usefixtures("cheap", "account")
class TestTheBoundAtALectern:
    def _spray_at(self, db, device, names, at, start=0):
        return [
            patron_access.sign_in(db, f"name{index}", "x", at, device=device)
            for index in range(start, start + names)
        ]

    def test_the_twentieth_failure_in_an_hour_rests_its_sign_in_even_for_the_right_password(self, db):
        at = now()
        self._spray_at(db, 7, patron_access.LECTERN_REST_AFTER - 1, at)
        assert isinstance(patron_access.sign_in(db, "anna.k", GOOD, at, device=7), PatronSession)
        self._spray_at(db, 7, 1, at, start=100)

        refused = patron_access.sign_in(db, "anna.k", GOOD, at + timedelta(minutes=14), device=7)

        assert refused == patron_access.SignInRefused("lectern")

    def test_nineteen_failures_leave_it_open(self, db):
        at = now()
        self._spray_at(db, 7, patron_access.LECTERN_REST_AFTER - 1, at)

        assert isinstance(patron_access.sign_in(db, "anna.k", GOOD, at, device=7), PatronSession)

    def test_its_rest_leaves_another_lectern_and_home_open(self, db):
        at = now()
        self._spray_at(db, 7, patron_access.LECTERN_REST_AFTER, at)

        assert isinstance(patron_access.sign_in(db, "anna.k", GOOD, at, device=8), PatronSession)
        assert isinstance(patron_access.sign_in(db, "anna.k", GOOD, at), PatronSession)

    def test_its_rest_ends_after_fifteen_minutes_with_a_fresh_count(self, db):
        at = now()
        self._spray_at(db, 7, patron_access.LECTERN_REST_AFTER, at)
        later = at + patron_access.REST_FOR
        self._spray_at(db, 7, patron_access.LECTERN_REST_AFTER - 1, later, start=100)

        assert isinstance(patron_access.sign_in(db, "anna.k", GOOD, later, device=7), PatronSession)

    def test_a_resting_lectern_counts_nothing_against_the_name_typed(self, db):
        at = now()
        self._spray_at(db, 7, patron_access.LECTERN_REST_AFTER, at)
        for _ in range(patron_access.REST_AFTER):
            patron_access.sign_in(db, "anna.k", "wrong-guess", at, device=7)

        assert isinstance(patron_access.sign_in(db, "anna.k", GOOD, at), PatronSession)

    def test_failures_an_hour_apart_never_rest_it(self, db):
        at = now()
        half = patron_access.LECTERN_REST_AFTER // 2
        self._spray_at(db, 7, half, at)
        self._spray_at(db, 7, half, at + patron_access.PAGE_WINDOW, start=100)

        assert isinstance(
            patron_access.sign_in(db, "anna.k", GOOD, at + patron_access.PAGE_WINDOW, device=7), PatronSession
        )


class TestEveryFailureSpendsOneComparison:
    """The dummy bcrypt for a name nobody holds is what keeps the time no roster."""

    @pytest.fixture
    def comparisons(self, monkeypatch) -> list[str]:
        spent: list[str] = []

        def compare(plain: str, _hash: str) -> bool:
            spent.append("verify")
            return plain == GOOD

        monkeypatch.setattr(patron_access, "verify_password", compare)
        monkeypatch.setattr(patron_access, "spend_a_comparison", lambda _plain: spent.append("dummy"))
        return spent

    def test_an_unknown_name(self, db, comparisons):
        patron_access.sign_in(db, "nobody.here", GOOD, now())

        assert comparisons == ["dummy"]

    @pytest.mark.usefixtures("account")
    def test_a_wrong_password(self, db, comparisons):
        patron_access.sign_in(db, "anna.k", "wrong-guess", now())

        assert comparisons == ["verify"]

    def test_a_patron_invited_and_not_joined(self, db, comparisons, patron, desk):
        _invite(db, patron, desk)

        patron_access.sign_in(db, "anna.k", GOOD, now())

        assert comparisons == ["dummy"]

    def test_an_unknown_card_at_the_validation_door(self, db, comparisons, caller):
        patron_access.validate(db, caller, "C2", GOOD, now())

        assert comparisons == ["dummy"]


class TestAGuessIsCountedBeforeItsComparison:
    """Guesses in flight together each meet a count the others already wrote."""

    @pytest.fixture
    def counted(self, db, monkeypatch) -> list[int | None]:
        """The name's count as each comparison starts."""
        seen: list[int | None] = []
        key = patron_access._name_key("anna.k")

        def compare(plain: str, _hash: str) -> bool:
            seen.append(
                db.scalars(
                    select(PatronSignInFailure.since_success).where(PatronSignInFailure.key == key)
                ).one_or_none()
            )
            return plain == GOOD

        monkeypatch.setattr(patron_access, "verify_password", compare)
        return seen

    @pytest.mark.usefixtures("account")
    def test_at_sign_in(self, db, counted):
        patron_access.sign_in(db, "anna.k", "wrong-guess", now())

        assert counted == [1]

    @pytest.mark.usefixtures("account")
    def test_at_a_password_change(self, db, counted):
        session = patron_access.sign_in(db, "anna.k", GOOD, now())
        assert isinstance(session, PatronSession)

        patron_access.change_password(db, session, "wrong-guess", "a-new-long-one", now())

        assert counted == [1, 1]


@pytest.mark.usefixtures("cheap")
def test_a_name_lower_casing_to_twice_its_length_is_refused_not_an_error(db):
    """U+0130 lowers to two code points: thirty of them overflowed a raw key on PostgreSQL."""
    assert patron_access.sign_in(db, "\u0130" * 30, "x", now()) == patron_access.SignInRefused("unrecognised")


@pytest.mark.usefixtures("cheap", "account")
class TestASession:
    def _open(self, db, at) -> PatronSession:
        session = patron_access.sign_in(db, "anna.k", GOOD, at)
        assert isinstance(session, PatronSession)
        return session

    def test_a_session_used_within_the_idle_stays_live(self, db):
        at = now()
        session = self._open(db, at)

        assert _live(db, session, at + timedelta(minutes=29)) is session

    def test_a_session_idle_past_thirty_minutes_ends(self, db):
        at = now()
        session = self._open(db, at)

        assert _live(db, session, at + timedelta(minutes=31)) is None

    def test_a_session_used_all_along_ends_at_twelve_hours(self, db):
        at = now()
        session = self._open(db, at)
        for minutes in range(20, 12 * 60, 20):
            assert _live(db, session, at + timedelta(minutes=minutes))

        assert _live(db, session, at + timedelta(hours=12)) is None

    def test_a_session_named_with_another_account_is_refused(self, db):
        session = self._open(db, now())

        assert patron_access.live_session(db, session.account_id + 1, session.id, now()) is None

    @pytest.mark.parametrize(
        ("claimed", "presented"),
        [
            pytest.param(7, None, id="no Lectern token beside it"),
            pytest.param(7, 8, id="another Lectern's token beside it"),
            pytest.param(None, 7, id="a token claiming no Lectern"),
            pytest.param(8, 8, id="a token claiming another Lectern"),
        ],
    )
    def test_a_session_opened_at_a_lectern_is_refused_away_from_it(self, db, claimed, presented):
        session = patron_access.sign_in(db, "anna.k", GOOD, now(), device=7)
        assert isinstance(session, PatronSession)

        live = patron_access.live_session(
            db, session.account_id, session.id, now(), claimed_device=claimed, device=presented
        )

        assert live is None

    def test_a_session_opened_at_a_lectern_acts_beside_that_lecterns_token(self, db):
        session = patron_access.sign_in(db, "anna.k", GOOD, now(), device=7)
        assert isinstance(session, PatronSession)

        live = patron_access.live_session(
            db, session.account_id, session.id, now(), claimed_device=7, device=7
        )

        assert live is session

    def test_a_token_from_home_claiming_a_lectern_is_refused(self, db):
        session = self._open(db, now())

        live = patron_access.live_session(
            db, session.account_id, session.id, now(), claimed_device=7, device=7
        )

        assert live is None

    def test_a_session_at_a_lectern_ends_fifteen_minutes_after_it_began_however_used(self, db):
        at = now()
        session = patron_access.sign_in(db, "anna.k", GOOD, at, device=7)
        assert isinstance(session, PatronSession)
        beside = {"claimed_device": 7, "device": 7}

        for minutes in range(1, 15):
            assert patron_access.live_session(
                db, session.account_id, session.id, at + timedelta(minutes=minutes), **beside
            )
        assert (
            patron_access.live_session(
                db, session.account_id, session.id, at + timedelta(minutes=15), **beside
            )
            is None
        )

    def test_a_password_change_ends_every_other_session_and_keeps_this_one(self, db, monkeypatch):
        monkeypatch.setattr(patron_access, "hash_password", lambda plain: "rehashed")
        this, other = self._open(db, now()), self._open(db, now())

        assert patron_access.change_password(db, this, GOOD, "a-new-long-one", now()) is None
        assert patron_access.live_session(db, other.account_id, other.id, now()) is None
        assert patron_access.live_session(db, this.account_id, this.id, now()) is this

    def test_a_wrong_old_password_counts_against_the_name(self, db):
        session = self._open(db, now())
        for _ in range(patron_access.REST_AFTER):
            patron_access.change_password(db, session, "wrong-guess", "a-new-long-one", now())

        assert patron_access.sign_in(db, "anna.k", GOOD, now()) == patron_access.SignInRefused("resting")

    def test_erasure_deletes_the_sessions_in_its_transaction(self, db, patron):
        self._open(db, now())

        patrons.erase(db, [patron.id], now())
        db.rollback()
        assert db.scalars(select(PatronSession)).all() != []

        patrons.erase(db, [patron.id], now())
        db.commit()
        assert db.scalars(select(PatronSession)).all() == []


class TestTheInviteMail:
    @pytest.mark.parametrize(
        ("locale", "subject", "expiry"),
        [
            ("en", "Your library account", "The code stops working on 5 March 2026."),
            ("de", "Eigener Zugang zur Bibliothek", "Der Code verliert am 5. März 2026 seine Gültigkeit."),
        ],
    )
    def test_it_is_in_the_default_language_with_every_placeholder_filled(
        self, db, patron, desk, locale, subject, expiry
    ):
        settings_store.set_value(db, SettingKey.MAIL_SERVER, "smtp.example.org")
        settings_store.set_value(db, SettingKey.MAIL_DEFAULT_SENDER, "library@example.org")
        settings_store.set_value(db, SettingKey.LIBRARY_WEB_ADDRESS, "https://library.example.org")
        settings_store.set_value(db, SettingKey.DEFAULT_LOCALE, locale)
        patron.email = "anna@example.org"
        row, code = patron_access.issue_code(
            db, patron, PatronCodePurpose.INVITE, CodeDelivery.MAIL, desk, datetime(2026, 2, 26, 12)
        )

        parts = patron_access.code_mail(db, patron, row, code, "")

        assert parts is not None
        _config, sent_subject, body = parts
        link = f"https://library.example.org/patron/join#code={code}"
        assert (sent_subject, expiry in body, link in body, "{" in body) == (subject, True, True, False)

    @pytest.mark.parametrize(
        ("locale", "where"),
        [
            ("en", "Type the code on the library's join page, which the library can point you to."),
            (
                "de",
                "Den Code auf der Beitrittsseite der Bibliothek eingeben; die Bibliothek nennt "
                "deren Adresse auf Nachfrage.",
            ),
        ],
    )
    def test_with_no_web_address_it_points_to_the_join_page_in_the_default_language(
        self, db, patron, desk, locale, where
    ):
        settings_store.set_value(db, SettingKey.MAIL_SERVER, "smtp.example.org")
        settings_store.set_value(db, SettingKey.MAIL_DEFAULT_SENDER, "library@example.org")
        settings_store.set_value(db, SettingKey.DEFAULT_LOCALE, locale)
        patron.email = "anna@example.org"
        row, code = patron_access.issue_code(
            db, patron, PatronCodePurpose.INVITE, CodeDelivery.MAIL, desk, datetime(2026, 2, 26, 12)
        )

        parts = patron_access.code_mail(db, patron, row, code, "")

        assert parts is not None
        _config, _subject, body = parts
        assert (where in body, "http" in body) == (True, False)


class TestTheResetMail:
    @pytest.mark.parametrize(
        ("locale", "subject", "opening", "expiry"),
        [
            (
                "en",
                "Your library password",
                "A new password was asked for on your library account, anna.k.",
                "The code stops working in an hour.",
            ),
            (
                "de",
                "Passwort für den Bibliothekszugang",
                "Für den Bibliothekszugang anna.k wurde ein neues Passwort angefragt.",
                "Der Code verliert in einer Stunde seine Gültigkeit.",
            ),
        ],
    )
    def test_a_patrons_own_request_is_in_the_default_language_and_lasts_an_hour(
        self, db, patron, locale, subject, opening, expiry
    ):
        settings_store.set_value(db, SettingKey.MAIL_SERVER, "smtp.example.org")
        settings_store.set_value(db, SettingKey.MAIL_DEFAULT_SENDER, "library@example.org")
        settings_store.set_value(db, SettingKey.LIBRARY_WEB_ADDRESS, "https://library.example.org")
        settings_store.set_value(db, SettingKey.DEFAULT_LOCALE, locale)
        patron.email = "anna@example.org"
        row, code = patron_access.issue_code(
            db, patron, PatronCodePurpose.RESET, CodeDelivery.MAIL, None, datetime(2026, 2, 26, 12)
        )

        parts = patron_access.code_mail(db, patron, row, code, "anna.k")

        assert parts is not None
        _config, sent_subject, body = parts
        link = f"https://library.example.org/patron/reset#code={code}"
        assert (sent_subject, opening in body, expiry in body, link in body, "{" in body) == (
            subject,
            True,
            True,
            True,
            False,
        )


def _code(db, patron, *, created, used=None, expires=None) -> PatronCode:
    row = PatronCode(
        patron_id=patron.id,
        purpose=PatronCodePurpose.RESET.value,
        code_digest=patron_access.code_digest(f"code{created.timestamp()}{used}"),
        delivery=CodeDelivery.MAIL.value,
        created_at=created,
        expires_at=expires or created + timedelta(hours=1),
        used_at=used,
    )
    db.add(row)
    db.commit()
    return row


def _failure(db, key, *, last, held=None, since_success=0) -> None:
    db.add(PatronSignInFailure(key=key, last_failed_at=last, held_at=held, since_success=since_success))
    db.commit()


def _left(db, model) -> set[int]:
    db.expire_all()
    return set(db.scalars(select(model.id)))


class TestThePurge:
    def test_it_deletes_used_and_expired_codes_but_none_within_the_mail_interval(self, db, patron):
        at = now()
        _code(db, patron, created=at - timedelta(hours=2), used=at - timedelta(hours=2))
        _code(db, patron, created=at - timedelta(hours=2))
        spent_just_now = _code(db, patron, created=at - timedelta(minutes=5), used=at - timedelta(minutes=4))
        live = _code(db, patron, created=at - timedelta(minutes=20))

        patron_access.purge(db, at)
        db.commit()

        assert _left(db, PatronCode) == {spent_just_now.id, live.id}

    def test_it_deletes_quiet_counts_and_lapsed_holds_and_keeps_a_live_hold(self, db):
        at = now()
        _failure(db, "name:quiet", last=at - timedelta(days=2))
        _failure(db, "name:recent", last=at - timedelta(hours=1))
        _failure(db, "name:held", last=at - timedelta(days=2), held=at - timedelta(days=2))
        _failure(db, "name:lapsed", last=at - timedelta(days=31), held=at - timedelta(days=31))

        patron_access.purge(db, at)
        db.commit()

        assert set(db.scalars(select(PatronSignInFailure.key))) == {"name:recent", "name:held"}

    def test_it_keeps_a_door_count_that_has_rested_for_thirty_quiet_days(self, db):
        at = now()
        rested = patron_access.REST_AFTER
        _failure(db, "door:rested", last=at - timedelta(days=29), since_success=rested)
        _failure(db, "door:rested long ago", last=at - timedelta(days=31), since_success=rested)
        _failure(db, "door:never rested", last=at - timedelta(days=2), since_success=rested - 1)
        _failure(db, "name:rested", last=at - timedelta(days=2), since_success=rested)

        patron_access.purge(db, at)
        db.commit()

        assert set(db.scalars(select(PatronSignInFailure.key))) == {"door:rested"}

    def test_it_deletes_sessions_ended_a_day_ago_and_those_long_past_the_cap(self, db, account):
        at = now()
        sessions = {
            name: PatronSession(
                account_id=account.id, started_at=started, last_seen_at=started, ended_at=ended
            )
            for name, started, ended in (
                ("ended long ago", at - timedelta(days=3), at - timedelta(days=2)),
                ("ended just now", at - timedelta(hours=2), at - timedelta(hours=1)),
                ("never ended, long capped", at - timedelta(days=3), None),
                ("live", at - timedelta(minutes=5), None),
            )
        }
        db.add_all(sessions.values())
        db.commit()

        patron_access.purge(db, at)
        db.commit()

        assert _left(db, PatronSession) == {sessions["ended just now"].id, sessions["live"].id}

    def test_it_forgets_an_address_whose_code_has_lapsed_and_keeps_a_live_one(self, db, patron, account):
        at = now()
        other = Patron(card_number="C2", surname="Ben Roe")
        db.add(other)
        db.flush()
        live = PatronAccount(
            patron_id=other.id,
            username="ben.r",
            password_hash="unused",
            password_set_at=at,
            password_set_via=PasswordSetVia.INVITE.value,
            created_at=at,
        )
        db.add(live)
        patron_access.ask_email_change(db, account, "lapsed@example.org", at - patron_access.EMAIL_CODE_TTL)
        patron_access.ask_email_change(db, live, "live@example.org", at - timedelta(minutes=5))
        db.commit()

        patron_access.purge(db, at)
        db.commit()
        db.expire_all()

        assert [(row.pending_email, row.pending_email_digest is None) for row in (account, live)] == [
            (None, True),
            ("live@example.org", False),
        ]


class TestTheOwnContactEdit:
    @pytest.mark.parametrize("column", ["email", "surname", "card_number"])
    def test_a_column_but_phone_and_address_is_refused_and_nothing_is_set(self, db, patron, column):
        with pytest.raises(ValueError, match=column):
            patron_access.edit_own_contact(db, patron, {"phone": "+1", column: "x"})

        assert patron.phone is None

    def test_it_names_only_the_columns_whose_value_moved(self, db, patron):
        patron.phone = "+1"
        db.commit()

        changed = patron_access.edit_own_contact(db, patron, {"phone": "+1", "city": "Wien", "street": None})

        assert changed == ["city"]


class TestAResetCode:
    def test_one_the_patron_asked_for_lives_an_hour_and_one_from_the_desk_a_week(self, db, patron, desk):
        at = now()
        asked, _ = patron_access.issue_code(db, patron, PatronCodePurpose.RESET, CodeDelivery.MAIL, None, at)
        desks, _ = patron_access.issue_code(db, patron, PatronCodePurpose.RESET, CodeDelivery.SLIP, desk, at)

        assert (asked.expires_at - at, desks.expires_at - at) == (timedelta(hours=1), timedelta(days=7))

    def test_an_invite_code_sets_no_password(self, db, patron, desk, account):
        code = _invite(db, patron, desk)

        assert patron_access.redeem_reset(db, code, "a-new-long-one", now()) == patron_access.Refused("code")

    def test_a_request_with_no_mail_server_issues_no_code(self, db, patron, account):
        patron.email = "anna@example.org"
        db.commit()

        assert patron_access.request_reset(db, "anna.k", now()).mails == []
        assert db.scalars(select(PatronCode)).all() == []

    def test_a_desk_code_whose_admin_was_deleted_still_reads_as_set_at_the_desk(
        self, db, patron, desk, account
    ):
        row, code = patron_access.issue_code(
            db, patron, PatronCodePurpose.RESET, CodeDelivery.SLIP, desk, now()
        )
        row.issued_by_user_id = None
        db.commit()

        result = patron_access.redeem_reset(db, code, "a-new-long-one", now())

        assert isinstance(result, PatronAccount)
        assert result.password_set_via == PasswordSetVia.DESK.value


@pytest.fixture
def caller(db) -> ValidationCaller:
    added = patron_access.add_caller(db, "EZproxy", now())
    assert not isinstance(added, str)
    return added[0]


def _valid(db, caller, user="C1", password=GOOD, at=None) -> bool:
    return patron_access.validate(db, caller, user, password, at or now()).valid


def _wrong_at_the_door(db, caller, times, at) -> None:
    for _ in range(times):
        _valid(db, caller, password="wrong-guess", at=at)


#: Owner, Q235, written out rather than read from the module: 15 minutes,
#: doubled per further rest, up to a day.
_DOOR_RESTS_MINUTES = [15, 30, 60, 120, 240, 480, 960, 1440]


def _rested_at_the_door(db, caller, rests, start) -> datetime:
    """`rests` rounds of ten wrong, each as the last rest ends; when the last one ends."""
    at = start
    for index in range(rests):
        _wrong_at_the_door(db, caller, patron_access.REST_AFTER, at)
        at += timedelta(minutes=_DOOR_RESTS_MINUTES[min(index, len(_DOOR_RESTS_MINUTES) - 1)])
    return at


@pytest.mark.usefixtures("cheap", "account")
class TestTheValidationDoor:
    def test_the_card_number_and_the_right_password_are_valid(self, db, caller):
        assert _valid(db, caller) is True

    def test_the_username_in_place_of_the_card_is_valid(self, db, caller):
        assert _valid(db, caller, user=" Anna.K ") is True

    def test_a_card_typed_lower_case_with_spaces_around_is_the_card(self, db, caller):
        assert _valid(db, caller, user=" c1 ") is True

    def test_a_wrong_password_is_not_valid(self, db, caller):
        assert _valid(db, caller, password="wrong-guess") is False

    def test_an_unknown_card_is_not_valid(self, db, caller):
        assert _valid(db, caller, user="C2") is False

    def test_a_withdrawn_card_number_is_not_valid_and_its_replacement_is(self, db, caller, patron):
        patrons.change_card(db, patron, "C9", now())
        db.commit()

        assert _valid(db, caller, user="C1") is False
        assert _valid(db, caller, user="C9") is True

    def test_wrong_guesses_at_one_card_leave_another_patron_valid(self, db, caller):
        other = Patron(card_number="C2", surname="Ben Roth")
        db.add(other)
        db.flush()
        db.add(
            PatronAccount(
                patron_id=other.id,
                username="ben.r",
                password_hash="unused",
                password_set_at=now(),
                password_set_via=PasswordSetVia.INVITE.value,
                created_at=now(),
            )
        )
        db.commit()
        start = now()
        for _ in range(patron_access.REST_AFTER):
            _valid(db, caller, password="wrong-guess", at=start)

        assert _valid(db, caller, user="C2", at=start) is True

    def test_a_card_expired_yesterday_is_not_valid_and_one_expiring_today_is(self, db, caller, patron):
        at = datetime(2026, 11, 30, 12, 0)
        patron.expires_on = at.date()
        db.commit()
        assert _valid(db, caller, at=at) is True

        patron.expires_on = at.date() - timedelta(days=1)
        db.commit()
        assert _valid(db, caller, at=at) is False

    def test_the_expiry_is_read_on_the_library_s_own_date(self, db, caller, patron):
        """Noon UTC on the 30th is the 1st at UTC+14, so a card ending the 30th has lapsed there."""
        at = datetime(2026, 11, 30, 12, 0)
        patron.expires_on = at.date()
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "Pacific/Kiritimati")

        assert _valid(db, caller, at=at) is False

    def test_a_patron_at_the_fee_block_is_still_valid(self, db, caller, monkeypatch):
        """Owner, Q236: the block stops borrowing stock, not reading a licensed database."""
        monkeypatch.setattr(fees, "at_the_limit", lambda _db, _patron_id: True)

        assert _valid(db, caller) is True

    def test_an_expired_card_at_the_fee_block_is_not_valid(self, db, caller, patron, monkeypatch):
        at = datetime(2026, 11, 30, 12, 0)
        patron.expires_on = at.date() - timedelta(days=1)
        db.commit()
        monkeypatch.setattr(fees, "at_the_limit", lambda _db, _patron_id: True)

        assert _valid(db, caller, at=at) is False

    def test_a_patron_the_lifecycle_locked_is_not_valid_with_the_right_password(self, db, caller, patron):
        patron.locked_at = datetime(2026, 1, 1)
        db.commit()

        assert _valid(db, caller) is False

    def test_a_right_check_counts_as_the_patron_using_the_library(self, db, caller, patron):
        """Ticket 875: a reader who comes only through the proxy is not lapsed."""
        at = datetime(2026, 11, 30, 12, 0)

        _valid(db, caller, at=at)
        db.refresh(patron)

        assert patron.last_active_at == at

    def test_wrong_checks_at_the_door_rest_the_door_even_for_the_right_password(self, db, caller):
        start = now()
        _wrong_at_the_door(db, caller, patron_access.REST_AFTER, start)

        assert _valid(db, caller, at=start + timedelta(minutes=14)) is False

    def test_the_first_rest_ends_after_fifteen_minutes(self, db, caller):
        start = now()
        _wrong_at_the_door(db, caller, patron_access.REST_AFTER, start)

        assert _valid(db, caller, at=start + timedelta(minutes=15)) is True

    def test_the_second_rest_lasts_thirty_minutes(self, db, caller):
        at = _rested_at_the_door(db, caller, 2, now())

        assert (_valid(db, caller, at=at - timedelta(minutes=1)), _valid(db, caller, at=at)) == (False, True)

    def test_the_rest_stops_doubling_at_a_day(self, db, caller):
        at = _rested_at_the_door(db, caller, 9, now())

        assert (_valid(db, caller, at=at - timedelta(minutes=1)), _valid(db, caller, at=at)) == (False, True)

    def test_a_right_answer_resets_the_doubling(self, db, caller):
        at = _rested_at_the_door(db, caller, 2, now())
        assert _valid(db, caller, at=at) is True

        _wrong_at_the_door(db, caller, patron_access.REST_AFTER, at)

        assert _valid(db, caller, at=at + timedelta(minutes=15)) is True

    def test_the_door_never_holds(self, db, caller):
        at = _rested_at_the_door(db, caller, patron_access.HOLD_AFTER // patron_access.REST_AFTER, now())

        assert _valid(db, caller, at=at) is True

    def test_wrong_checks_at_the_door_leave_the_patron_s_own_sign_in_open(self, db, caller):
        at = _rested_at_the_door(db, caller, patron_access.HOLD_AFTER // patron_access.REST_AFTER, now())

        assert isinstance(patron_access.sign_in(db, "anna.k", GOOD, at - timedelta(minutes=1)), PatronSession)

    def test_a_guesser_at_one_card_is_compared_seventy_times_the_first_day_and_ten_each_day_after(
        self, db, caller, monkeypatch
    ):
        """The figure `docs/security.md` states, measured by asking at every quarter hour.

        Every rest is a whole number of quarter hours from the guess that began
        it, so a guesser asking each quarter hour, and ten times whenever one is
        compared, loses no slot a guesser asking every second would have.
        """
        compared: list[datetime] = []

        def compare(plain: str, _hash: str) -> bool:
            compared.append(at)
            return plain == GOOD

        monkeypatch.setattr(patron_access, "verify_password", compare)
        start = at = now()
        while at < start + timedelta(days=3):
            before = len(compared)
            _wrong_at_the_door(db, caller, 1, at)
            if len(compared) > before:
                _wrong_at_the_door(db, caller, patron_access.REST_AFTER - 1, at)
            at += timedelta(minutes=15)

        per_day = [sum(1 for moment in compared if (moment - start).days == day) for day in range(3)]
        assert per_day == [70, 10, 10]

    def test_a_name_resting_at_sign_in_is_still_valid_at_the_door(self, db, caller):
        start = now()
        _guess(db, "anna.k", patron_access.REST_AFTER, start)

        assert _valid(db, caller, at=start) is True

    def test_a_wrong_check_counts_toward_the_deployment_s_page(self, db, caller):
        at = now()
        _spray(db, patron_access.PAGE_AFTER - 1, at)

        answer = patron_access.validate(db, caller, "C1", "wrong-guess", at)

        assert answer == patron_access.DoorAnswer(valid=False, page=True)

    def test_a_no_is_logged_by_caller_and_reason_and_nothing_typed(self, db, caller, caplog):
        with caplog.at_level("INFO", logger="endpaper.auth"):
            _valid(db, caller, user="C1", password="wrong-guess")

        assert caplog.messages == [f"Validation caller id {caller.id} was answered no: unrecognised"]

    def test_a_check_marks_when_the_caller_last_asked(self, db, caller):
        at = datetime(2026, 11, 30, 12, 0)
        _valid(db, caller, password="wrong-guess", at=at)

        db.refresh(caller)
        assert caller.last_asked_at == at


class TestValidationCallers:
    def test_a_caller_is_found_by_its_secret_and_not_once_removed(self, db):
        added = patron_access.add_caller(db, "EZproxy", now())
        assert not isinstance(added, str)
        caller, secret = added
        assert patron_access.caller_for(db, secret) == caller

        assert patron_access.remove_caller(db, caller.id) is True
        assert patron_access.caller_for(db, secret) is None

    def test_a_name_another_caller_has_adds_nothing(self, db):
        patron_access.add_caller(db, "EZproxy", now())

        assert patron_access.add_caller(db, "EZproxy", now()) == "name_taken"
        assert len(patron_access.callers(db)) == 1

    def test_no_caller_is_added_past_the_bound(self, db, monkeypatch):
        monkeypatch.setattr(patron_access, "MAX_CALLERS", 1)
        patron_access.add_caller(db, "EZproxy", now())

        assert patron_access.add_caller(db, "Second proxy", now()) == "too_many"


@pytest.fixture
def library(db) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")


@pytest.fixture
def sip2_on(db, library) -> None:
    settings_store.set_value(db, SettingKey.SIP2_ENABLED, "true")


def _as(caller: ValidationCaller) -> sip2.Caller:
    """The caller as a SIP2 login names it."""
    return sip2.Caller(caller.id, caller.secret_hash)


def _added(db, name) -> tuple[ValidationCaller, str]:
    added = patron_access.add_caller(db, name, now())
    assert not isinstance(added, str)
    return added


class TestTheSip2Switch:
    @pytest.mark.usefixtures("library")
    def test_sip2_is_shut_by_default(self, db):
        assert patron_access.Sip2Door().open() is False

    @pytest.mark.usefixtures("sip2_on")
    def test_sip2_opens_with_its_switch_in_library_mode(self, db):
        assert patron_access.Sip2Door().open() is True

    def test_sip2_is_shut_outside_library_mode_whatever_its_switch(self, db):
        settings_store.set_value(db, SettingKey.SIP2_ENABLED, "true")

        assert patron_access.Sip2Door().open() is False

    @pytest.mark.usefixtures("sip2_on", "proxy_mode")
    def test_sip2_is_shut_under_proxy_auth(self, db):
        assert patron_access.Sip2Door().open() is False

    @pytest.mark.usefixtures("library")
    def test_the_http_door_s_switch_does_not_open_sip2(self, db):
        settings_store.set_value(db, SettingKey.PATRON_VALIDATION_ENABLED, "true")

        assert patron_access.Sip2Door().open() is False


class TestTheSip2Login:
    def test_a_caller_s_name_and_secret_log_it_in(self, db):
        caller, secret = _added(db, "Vendor")

        assert patron_access.Sip2Door().login("Vendor", secret, now()) == _as(caller)

    def test_a_caller_s_secret_under_another_name_logs_nobody_in(self, db):
        _added(db, "Vendor")
        _other, secret = _added(db, "Second vendor")

        assert patron_access.Sip2Door().login("Vendor", secret, now()) is None

    def test_a_wrong_secret_logs_nobody_in(self, db):
        _added(db, "Vendor")

        assert patron_access.Sip2Door().login("Vendor", "not-the-secret", now()) is None


@pytest.mark.usefixtures("cheap", "account")
class TestTheSip2Verdict:
    def test_the_card_and_the_right_password_are_valid(self, db, caller):
        assert patron_access.Sip2Door().validate(_as(caller), "C1", GOOD, now()) is sip2.Verdict.VALID

    def test_a_wrong_password_is_not_valid(self, db, caller):
        assert (
            patron_access.Sip2Door().validate(_as(caller), "C1", "wrong-guess", now())
            is sip2.Verdict.NOT_VALID
        )

    def test_a_caller_withdrawn_since_its_login_closes(self, db, caller):
        patron_access.remove_caller(db, caller.id)

        assert patron_access.Sip2Door().validate(_as(caller), "C1", GOOD, now()) is sip2.Verdict.CLOSE

    def test_a_caller_withdrawn_since_its_login_closes_though_another_took_its_id(self, db, caller):
        logged_in = _as(caller)
        patron_access.remove_caller(db, caller.id)
        # The id is given rather than left to the engine: SQLite hands the freed
        # top id out again and a Postgres sequence never does, so only a stated
        # id puts a successor under this login on both.
        db.add(ValidationCaller(id=logged_in.id, name="Successor", secret_hash="0" * 64, created_at=now()))
        db.commit()

        assert patron_access.Sip2Door().validate(logged_in, "C1", GOOD, now()) is sip2.Verdict.CLOSE

    def test_a_caller_withdrawn_between_its_reload_and_the_check_s_write_closes(
        self, db, caller, monkeypatch
    ):
        logged_in = _as(caller)
        account = patron_access._door_account

        def withdrawn_first(session, name):
            with SessionLocal() as other:
                patron_access.remove_caller(other, logged_in.id)
            return account(session, name)

        monkeypatch.setattr(patron_access, "_door_account", withdrawn_first)

        assert patron_access.Sip2Door().validate(logged_in, "C1", GOOD, now()) is sip2.Verdict.CLOSE

    def test_wrong_checks_over_sip2_rest_the_card_at_the_http_door(self, db, caller):
        at = now()
        for _ in range(patron_access.REST_AFTER):
            patron_access.Sip2Door().validate(_as(caller), "C1", "wrong-guess", at)

        assert _valid(db, caller, at=at) is False

    def test_a_check_marks_when_the_caller_last_asked(self, db, caller):
        at = datetime(2026, 11, 30, 12, 0)
        patron_access.Sip2Door().validate(_as(caller), "C1", "wrong-guess", at)

        db.refresh(caller)
        assert caller.last_asked_at == at

    def test_the_hundredth_failure_in_an_hour_pages_the_admins(self, db, caller, monkeypatch):
        pages = []
        monkeypatch.setattr(
            notifications, "page_admins_off_the_request", lambda subject, _t: pages.append(subject)
        )
        _spray(db, patron_access.PAGE_AFTER - 1, now())

        patron_access.Sip2Door().validate(_as(caller), "C1", "wrong-guess", now())

        assert len(pages) == 1

    @pytest.mark.usefixtures("sip2_on")
    def test_a_session_over_the_door_answers_a_valid_patron_valid(self, db):
        secret = _added(db, "Vendor")[1]
        session = sip2.Session(patron_access.Sip2Door())
        session.answer(f"9300CNVendor|CO{secret}|".encode(), now())

        reply = session.answer(f"23001{'0' * 18}AOlib|AAC1|AD{GOOD}|".encode(), now())

        assert reply.data is not None
        assert b"BLY|CQY|" in reply.data


MARK = "zqmark"


def _issued(db, patron: Patron, desk: User | None) -> str:
    purpose = PatronCodePurpose.INVITE if desk is not None else PatronCodePurpose.RESET
    _row, code = patron_access.issue_code(db, patron, purpose, CodeDelivery.SLIP, desk, now())
    db.commit()
    return code


def _issued_by_the_desk(db, patron: Patron, desk: User) -> None:
    _issued(db, patron, desk)


def _asked_for_by_the_patron(db, patron: Patron, desk: User) -> None:
    _issued(db, patron, None)


def _joined(db, patron: Patron, desk: User) -> None:
    patron_access.redeem(db, _issued(db, patron, desk), f"{MARK}.k", GOOD, now())


def _signed_in(db, patron: Patron, desk: User) -> None:
    _joined(db, patron, desk)
    patron_access.sign_in(db, f"{MARK}.k", GOOD, now())


def _refused_at_the_door(db, patron: Patron, desk: User) -> None:
    _joined(db, patron, desk)
    added = patron_access.add_caller(db, "EZproxy", now())
    assert not isinstance(added, str)
    patron_access.validate(db, added[0], f"{MARK}.k", "wrong-guess", now())


_EVERY_PATRON_LINE: list[tuple[str, Callable[[object, Patron, User], None]]] = [
    ("patron_code.issued", _issued_by_the_desk),
    ("patron_code.issued", _asked_for_by_the_patron),
    ("patron_account.joined", _joined),
    ("patron_sign_in.succeeded", _signed_in),
    ("patron_validation.refused", _refused_at_the_door),
]


class TestNoPatronRecordNamesThePatron:
    """Every line the patron door writes names patrons and accounts by id.

    Never a card number, a name, a username the patron chose or the admin's. Read off
    the JSON rendering, so the message, every field and any exception text are seen.
    """

    @pytest.mark.parametrize(
        ("event", "drive"),
        _EVERY_PATRON_LINE,
        ids=["issued-by-the-desk", "asked-for-by-the-patron", "joined", "signed-in", "refused-at-the-door"],
    )
    def test_the_record_carries_no_card_name_or_username(self, db, password_hash, event, drive):
        patron = Patron(card_number=f"{MARK.upper()}1", surname=f"{MARK} Kern")
        desk = User(username=f"{MARK}-admin", password_hash=password_hash, is_admin=True)
        db.add_all([patron, desk])
        db.commit()

        with rendered_records() as records:
            drive(db, patron, desk)

        naming = [record for record in records if MARK in json.dumps(record).lower()]
        assert (event in [record.get("event") for record in records], naming) == (True, [])


def _mailing(db) -> None:
    settings_store.set_value(db, SettingKey.MAIL_SERVER, "smtp.example.org")
    settings_store.set_value(db, SettingKey.MAIL_DEFAULT_SENDER, "library@example.org")


class TestTheTypedCardRequestMail:
    """The holder's mail about a card typed at a Lectern (Q131, Q291)."""

    @pytest.mark.parametrize(
        ("outcome", "said"),
        [("filed", "ready to collect"), ("queued", "in its queue"), ("refused", "could not be filed")],
    )
    def test_it_names_the_title_and_what_became_of_it(self, db, patron, outcome, said):
        _mailing(db)
        patron.email = "anna@example.org"

        parts = patron_access.lectern_request_notice(db, patron, "Dune", outcome)

        assert parts is not None
        _config, subject, body = parts
        subject_said = "A request made with your library card"
        assert (subject, "Dune" in body, said in body) == (subject_said, True, True)

    def test_it_tells_the_holder_whom_to_tell_if_it_was_not_them(self, db, patron):
        _mailing(db)
        patron.email = "anna@example.org"

        parts = patron_access.lectern_request_notice(db, patron, "Dune", "filed")

        assert parts is not None
        assert "If this was not you, please tell the desk." in parts[2]

    def test_a_holder_with_no_address_is_sent_nothing(self, db, patron):
        _mailing(db)

        assert patron_access.lectern_request_notice(db, patron, "Dune", "filed") is None


class TestTheUnknownCardsPage:
    def test_it_says_how_many_numbers_closed_the_lectern(self, db):
        subject, text = patron_access.unknown_cards_page_text(mail_text.voice(db), 10)

        assert (subject, "10 card numbers" in text) == ("A Lectern refused unknown card numbers", True)


class TestATypedCardRequestAfterTheResponse:
    """`file_typed_request`, which runs once the Lectern has had its 202 (Q131)."""

    def test_a_failure_is_logged_by_its_type_and_never_raised(self, monkeypatch):
        def broken(_db, card_number):
            raise RuntimeError(card_number)

        monkeypatch.setattr(patrons, "card_holder", broken)

        with rendered_records() as records:
            patron_access.file_typed_request(7, 1, "C1", now())

        assert [(record.get("event"), record.get("error")) for record in records] == [
            ("typed_request.failed", "RuntimeError")
        ]
        assert [record for record in records if "C1" in str(record)] == []

    def test_a_mail_that_fails_is_logged_and_never_raised(self, db, admin, monkeypatch):
        settings_store.set_value(db, SettingKey.MAIL_SERVER, "smtp.example.org")
        settings_store.set_value(db, SettingKey.MAIL_DEFAULT_SENDER, "library@example.org")
        patron = Patron(card_number="C1", surname="Anna Kern", email="anna@example.org")
        book = Book(title="Dune", ownership=OwnershipStatus.OWNED, added_by_user_id=admin["user"]["id"])
        db.add_all([patron, book])
        db.commit()

        def refused(*_parts):
            raise OSError("smtp down")

        monkeypatch.setattr(mailer, "send", refused)

        with rendered_records() as records:
            patron_access.file_typed_request(7, book.id, "C1", now())

        assert "patron_mail.failed" in [record.get("event") for record in records]


class TestTheFilingThatFillsTheCap:
    """`LECTERN_TYPED_FILING_LIMIT` closes a Lectern's typed door "until the next day" (Q292)."""

    @pytest.mark.parametrize(("zone", "closed_for"), [("Europe/Berlin", 3600), ("", 7200)])
    def test_closes_the_lectern_until_midnight_in_the_librarys_zone_else_utcs(
        self, db, monkeypatch, zone, closed_for
    ):
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, zone)
        db.add(Patron(card_number="C1", surname="Anna Kern"))
        db.commit()
        clock = [1000.0]
        monkeypatch.setattr("ratelimit.time.monotonic", lambda: clock[0])
        filings = SlidingWindowLimiter(RateLimit(max_attempts=1, window_seconds=86400))
        monkeypatch.setattr(ratelimit, "lectern_typed_filing_limiter", filings)
        monkeypatch.setattr(notifications, "page_admins_off_the_request", lambda *_said: None)
        key = ratelimit.lectern_key(7)
        filings.check(key)

        patron_access.file_typed_request(7, 0, "C1", datetime(2026, 12, 6, 22, 0))

        clock[0] += closed_for - 1
        with pytest.raises(HTTPException):
            filings.check_without_counting(key)
        clock[0] += 1
        filings.check_without_counting(key)
