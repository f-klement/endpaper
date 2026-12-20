"""Tests for backend/routers/settings.py: the admin-set login background."""

import ast
import inspect
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pydantic import Field
from sqlalchemy import select

import credentials
import metadata
import notifications
import settings_store
import sources
import targets
from enums import CatalogueSource, Disposition, OverdueNotifyReason, OverdueSender, SettingKey, StaffAction
from models import Patron, StaffActionEntry
from routers import settings as settings_router
from schemas import RecoveryPhraseOut
from schemas.settings import MAX_RESHELVING_HOURS, SettingsOut
from tests.conftest import forget_any_encryption_key
from tests.helpers import JPEG_BYTES, NOT_AN_IMAGE, PNG_BYTES, WEBP_BYTES, store_plaintext

HTTPS = {"X-Forwarded-Proto": "https"}
PNG = PNG_BYTES


@pytest.fixture(autouse=True)
def clean_covers(covers_dir):
    """The login background is a file on disk, so clear it between tests."""
    for existing in covers_dir.glob("login_bg.*"):
        existing.unlink()
    yield
    for existing in covers_dir.glob("login_bg.*"):
        existing.unlink()


class TestGetLoginImage:
    def test_404_when_none_is_set(self, client):
        assert client.get("/api/settings/login-image").status_code == 404

    def test_returns_the_url_once_set(self, client, admin):
        client.post(
            "/api/settings/login-image",
            files={"file": ("bg.png", PNG, "image/png")},
            headers=admin["headers"],
        )
        assert client.get("/api/settings/login-image").json() == {"url": "/covers/login_bg.png"}

    def test_is_public(self, client, admin):
        """The login page has to read it before anyone is signed in."""
        client.post(
            "/api/settings/login-image",
            files={"file": ("bg.png", PNG, "image/png")},
            headers=admin["headers"],
        )
        assert client.get("/api/settings/login-image").status_code == 200


class TestSetLoginImage:
    def test_admin_can_upload(self, client, admin, covers_dir):
        res = client.post(
            "/api/settings/login-image",
            files={"file": ("bg.png", PNG, "image/png")},
            headers=admin["headers"],
        )
        assert res.status_code == 200
        assert (covers_dir / "login_bg.png").read_bytes() == PNG

    def test_non_admin_is_403(self, client, member):
        res = client.post(
            "/api/settings/login-image",
            files={"file": ("bg.png", PNG, "image/png")},
            headers=member["headers"],
        )
        assert res.status_code == 403

    def test_anonymous_is_401(self, client):
        res = client.post("/api/settings/login-image", files={"file": ("bg.png", PNG, "image/png")})
        assert res.status_code == 401

    @pytest.mark.parametrize("payload", [PNG_BYTES, JPEG_BYTES, WEBP_BYTES], ids=["png", "jpeg", "webp"])
    def test_accepts_every_supported_format(self, client, admin, payload):
        res = client.post(
            "/api/settings/login-image",
            files={"file": ("bg.png", payload, "image/png")},
            headers=admin["headers"],
        )
        assert res.status_code == 200

    def test_rejects_a_non_image_however_it_is_named(self, client, admin):
        """An SVG named .png used to be accepted on the strength of its name.
        It is served from our own origin and can carry script."""
        res = client.post(
            "/api/settings/login-image",
            files={"file": ("bg.png", NOT_AN_IMAGE, "image/png")},
            headers=admin["headers"],
        )
        assert res.status_code == 400

    def test_stores_by_content_not_by_filename(self, client, admin, covers_dir):
        """A JPEG uploaded as "bg.png" is stored as a .jpg."""
        client.post(
            "/api/settings/login-image",
            files={"file": ("bg.png", JPEG_BYTES, "image/png")},
            headers=admin["headers"],
        )
        assert (covers_dir / "login_bg.jpg").exists()
        assert not (covers_dir / "login_bg.png").exists()

    def test_rejects_an_empty_file(self, client, admin):
        res = client.post(
            "/api/settings/login-image",
            files={"file": ("bg.png", b"", "image/png")},
            headers=admin["headers"],
        )
        assert res.status_code == 400

    def test_uploading_a_new_format_removes_the_old_file(self, client, admin, covers_dir):
        """Otherwise login_bg.png and login_bg.jpg would both exist and race."""
        client.post(
            "/api/settings/login-image",
            files={"file": ("bg.png", PNG, "image/png")},
            headers=admin["headers"],
        )
        client.post(
            "/api/settings/login-image",
            files={"file": ("bg.jpg", JPEG_BYTES, "image/jpeg")},
            headers=admin["headers"],
        )
        assert not (covers_dir / "login_bg.png").exists()
        assert (covers_dir / "login_bg.jpg").exists()

    def test_replacing_leaves_exactly_one_background(self, client, admin, covers_dir):
        for name, payload in (
            ("bg.png", PNG_BYTES),
            ("bg.jpg", JPEG_BYTES),
            ("bg.webp", WEBP_BYTES),
        ):
            client.post(
                "/api/settings/login-image",
                files={"file": (name, payload, "image/png")},
                headers=admin["headers"],
            )
        assert len(list(covers_dir.glob("login_bg.*"))) == 1


# ── Runtime settings ──────────────────────────────────────────────────────────


class TestFeatureFlags:
    def test_is_public(self, client):
        """The login page is localised, so the default language has to be
        readable before anyone holds a token."""
        assert client.get("/api/settings/features").status_code == 200

    def test_reports_the_defaults(self, client):
        body = client.get("/api/settings/features").json()
        assert body["goodreads_lookup_enabled"] is True
        assert body["default_locale"] == "en"

    def test_carries_no_field_the_client_does_not_read(self, client):
        """The wire, which is the only thing a stranger sees.

        The rule is held by `frontend/tests/houseRules.test.ts`, which reads
        the committed client and is therefore blind to a field the backend
        added and nobody regenerated. This is the half that is not: it is an
        equality on what the route actually sends, so a field added to the
        model is red here whatever the client holds.

        **An equality and not a subset**, so a field joining this response is a
        decision somebody takes rather than an edit nobody sees, which is what
        `tests/test_nothing_private_leaves.py` does for the route set itself.
        """
        assert set(client.get("/api/settings/features").json()) == {
            "google_books_ready",
            "goodreads_lookup_enabled",
            "default_locale",
            "library_mode",
            "public_catalogue_published",
            "public_availability_shown",
            "public_numbers_shown",
            "public_new_arrivals_shown",
            "patron_accounts_offered",
            "purchase_suggestions_taken",
        }

    def test_shows_availability_only_on_a_published_catalogue_with_its_switch_on(self, client, db):
        """The switch alone, then with the catalogue published: the flag is the
        conjunction the availability route answers by."""
        settings_store.set_value(db, SettingKey.PUBLIC_AVAILABILITY_ENABLED, "true")
        assert client.get("/api/settings/features").json()["public_availability_shown"] is False
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        settings_store.set_value(db, SettingKey.PUBLIC_CATALOGUE_ENABLED, "true")
        assert client.get("/api/settings/features").json()["public_availability_shown"] is True

    def test_shows_the_library_in_numbers_only_on_a_published_catalogue_with_its_switch_on(self, client, db):
        """The switch alone, then with the catalogue published: the footer link
        follows the conjunction the numbers routes answer by."""
        settings_store.set_value(db, SettingKey.PUBLIC_NUMBERS_ENABLED, "true")
        assert client.get("/api/settings/features").json()["public_numbers_shown"] is False
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        settings_store.set_value(db, SettingKey.PUBLIC_CATALOGUE_ENABLED, "true")
        assert client.get("/api/settings/features").json()["public_numbers_shown"] is True

    def test_shows_new_on_the_shelf_on_a_published_catalogue_by_default(self, client, db):
        """Unpublished, then published with the switch never written, then
        switched off: the footer link follows the route's own answer."""
        assert client.get("/api/settings/features").json()["public_new_arrivals_shown"] is False
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        settings_store.set_value(db, SettingKey.PUBLIC_CATALOGUE_ENABLED, "true")
        assert client.get("/api/settings/features").json()["public_new_arrivals_shown"] is True
        settings_store.set_value(db, SettingKey.PUBLIC_NEW_ARRIVALS_ENABLED, "false")
        assert client.get("/api/settings/features").json()["public_new_arrivals_shown"] is False

    def test_takes_purchase_suggestions_only_in_library_mode_with_its_switch_on(self, client, db):
        """Off by default; the switch alone, then with library mode: the
        conjunction every suggestion route answers by."""
        assert client.get("/api/settings/features").json()["purchase_suggestions_taken"] is False
        settings_store.set_value(db, SettingKey.PURCHASE_SUGGESTIONS_ENABLED, "true")
        assert client.get("/api/settings/features").json()["purchase_suggestions_taken"] is False
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        assert client.get("/api/settings/features").json()["purchase_suggestions_taken"] is True

    def test_carries_no_secrets(self, client, admin):
        client.put(
            "/api/settings",
            json={"google_books_api_key": "AIzaSy-secret-value-here"},
            headers=admin["headers"],
        )

        body = client.get("/api/settings/features").json()

        assert "api_key" not in str(body)
        assert "secret" not in str(body).lower()

    def test_offers_patron_accounts_in_library_mode_over_https(self, client, db):
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        body = client.get("/api/settings/features", headers=HTTPS).json()
        assert body["patron_accounts_offered"] is True

    @pytest.mark.parametrize("https", [False, True])
    def test_offers_no_patron_accounts_outside_library_mode_or_over_plain_http(self, client, db, https):
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false" if https else "true")
        body = client.get("/api/settings/features", headers=HTTPS if https else {}).json()
        assert body["patron_accounts_offered"] is False

    def test_offers_no_patron_accounts_under_proxy_auth(self, client, db, proxy_mode):
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        body = client.get("/api/settings/features", headers=HTTPS).json()
        assert body["patron_accounts_offered"] is False


@pytest.mark.usefixtures("encryption_key")
class TestReadSettings:
    def test_requires_admin(self, client, member):
        assert client.get("/api/settings", headers=member["headers"]).status_code == 403

    def test_requires_authentication(self, client):
        assert client.get("/api/settings").status_code == 401

    def test_an_admin_can_read_them(self, client, admin):
        assert client.get("/api/settings", headers=admin["headers"]).status_code == 200

    def test_the_api_key_is_never_returned_in_full(self, client, admin):
        client.put(
            "/api/settings",
            json={"google_books_api_key": "AIzaSyA-VeryLongSecretKey1234"},
            headers=admin["headers"],
        )

        body = client.get("/api/settings", headers=admin["headers"]).json()

        assert "VeryLongSecret" not in body["google_books_api_key_preview"]
        assert body["google_books_api_key_preview"].endswith("1234")
        assert body["has_google_books_api_key"] is True

    def test_reports_when_no_key_is_set(self, client, admin):
        body = client.get("/api/settings", headers=admin["headers"]).json()
        assert body["has_google_books_api_key"] is False
        assert body["google_books_api_key_preview"] == ""


@pytest.mark.usefixtures("encryption_key")
class TestTheFirstRunIsPendingUntilHouseholdOrLibraryIsChosen:
    """`setup_pending` on the admin view. A member reads none of it
    (`TestReadSettings.test_requires_admin`), and the public flags carry no
    such field (`TestFeatureFlags.test_carries_no_field_the_client_does_not_read`)."""

    def test_a_fresh_install_is_pending(self, client, admin):
        assert client.get("/api/settings", headers=admin["headers"]).json()["setup_pending"] is True

    @pytest.mark.parametrize("library_mode", [False, True])
    def test_a_written_choice_either_way_ends_it(self, client, admin, library_mode):
        written = client.put("/api/settings", json={"library_mode": library_mode}, headers=admin["headers"])

        assert written.json()["setup_pending"] is False


@pytest.mark.usefixtures("encryption_key")
class TestUpdateSettings:
    def test_requires_admin(self, client, member):
        res = client.put("/api/settings", json={"google_books_enabled": True}, headers=member["headers"])
        assert res.status_code == 403

    def test_toggles_a_flag(self, client, admin):
        res = client.put("/api/settings", json={"google_books_enabled": True}, headers=admin["headers"])
        assert res.json()["google_books_enabled"] is True

    def test_a_setting_survives_a_restart(self, client, admin, db):
        import settings_store
        from enums import SettingKey

        client.put("/api/settings", json={"google_books_enabled": True}, headers=admin["headers"])

        # Read straight from the database, bypassing the request that wrote it.
        assert settings_store.get_bool(db, SettingKey.GOOGLE_BOOKS_ENABLED) is True

    @pytest.mark.parametrize("field", sorted(settings_router._STORED_BOOL))
    @pytest.mark.parametrize("value", [True, False])
    def test_a_stored_switch_is_written_as_it_was_sent(self, client, admin, db, field, value):
        # The two switches with a precondition: each refuses on without an address.
        settings_store.set_value(db, SettingKey.OAI_ADMIN_EMAIL, "catalogue@library.example")
        settings_store.set_value(db, SettingKey.OAI_HARVEST_BASE_URL, "http://10.0.0.10/oai")
        res = client.put("/api/settings", json={field: value}, headers=admin["headers"])

        assert res.status_code == 200, res.text
        assert settings_store.get_bool(db, settings_router._STORED_BOOL[field]) is value

    def test_a_member_cannot_switch_the_sru_server_on(self, client, member, db):
        res = client.put("/api/settings", json={"sru_server_enabled": True}, headers=member["headers"])

        assert res.status_code == 403
        assert settings_store.get_bool(db, SettingKey.SRU_SERVER_ENABLED) is False

    def test_a_member_cannot_switch_the_oai_provider_on(self, client, member, db):
        res = client.put("/api/settings", json={"oai_provider_enabled": True}, headers=member["headers"])

        assert res.status_code == 403
        assert settings_store.get_bool(db, SettingKey.OAI_PROVIDER_ENABLED) is False

    def test_the_oai_provider_is_refused_without_a_contact_address(self, client, admin, db):
        res = client.put("/api/settings", json={"oai_provider_enabled": True}, headers=admin["headers"])

        assert res.status_code == 409
        assert settings_store.get_bool(db, SettingKey.OAI_PROVIDER_ENABLED) is False

    def test_the_oai_provider_turns_on_with_its_address_in_the_same_write(self, client, admin, db):
        body = {"oai_provider_enabled": True, "oai_admin_email": "catalogue@library.example"}
        res = client.put("/api/settings", json=body, headers=admin["headers"])

        assert res.status_code == 200
        assert res.json()["oai_admin_email"] == "catalogue@library.example"
        assert settings_store.get_bool(db, SettingKey.OAI_PROVIDER_ENABLED) is True

    def test_the_address_cannot_be_cleared_while_the_provider_is_on(self, client, admin, db):
        body = {"oai_provider_enabled": True, "oai_admin_email": "catalogue@library.example"}
        client.put("/api/settings", json=body, headers=admin["headers"])
        res = client.put("/api/settings", json={"oai_admin_email": ""}, headers=admin["headers"])

        assert res.status_code == 409
        db.expire_all()
        assert settings_store.get_raw(db, SettingKey.OAI_ADMIN_EMAIL) == "catalogue@library.example"

    def test_a_contact_address_that_is_not_one_is_refused(self, client, admin):
        res = client.put("/api/settings", json={"oai_admin_email": "nobody here"}, headers=admin["headers"])

        assert res.status_code == 422

    def test_a_member_cannot_switch_the_harvester_on(self, client, member, db):
        body = {"oai_harvest_enabled": True, "oai_harvest_base_url": "https://repository.example/oai"}
        res = client.put("/api/settings", json=body, headers=member["headers"])

        assert res.status_code == 403
        assert settings_store.get_bool(db, SettingKey.OAI_HARVEST_ENABLED) is False
        assert settings_store.get_raw(db, SettingKey.OAI_HARVEST_BASE_URL) == ""

    def test_the_harvester_is_refused_without_a_repository(self, client, admin, db):
        res = client.put("/api/settings", json={"oai_harvest_enabled": True}, headers=admin["headers"])

        assert res.status_code == 409
        assert settings_store.get_bool(db, SettingKey.OAI_HARVEST_ENABLED) is False

    def test_the_harvester_turns_on_with_its_repository_in_the_same_write(self, client, admin, db):
        body = {"oai_harvest_enabled": True, "oai_harvest_base_url": " https://repository.example/oai "}
        res = client.put("/api/settings", json=body, headers=admin["headers"])

        assert res.status_code == 200
        assert res.json()["oai_harvest_enabled"] is True
        assert res.json()["oai_harvest_base_url"] == "https://repository.example/oai"
        assert settings_store.get_bool(db, SettingKey.OAI_HARVEST_ENABLED) is True

    def test_the_repository_cannot_be_cleared_while_the_harvester_is_on(self, client, admin, db):
        body = {"oai_harvest_enabled": True, "oai_harvest_base_url": "https://repository.example/oai"}
        client.put("/api/settings", json=body, headers=admin["headers"])
        res = client.put("/api/settings", json={"oai_harvest_base_url": ""}, headers=admin["headers"])

        assert res.status_code == 409
        db.expire_all()
        assert settings_store.get_raw(db, SettingKey.OAI_HARVEST_BASE_URL) == "https://repository.example/oai"

    def test_the_harvester_and_its_repository_are_cleared_together(self, client, admin, db):
        body = {"oai_harvest_enabled": True, "oai_harvest_base_url": "https://repository.example/oai"}
        client.put("/api/settings", json=body, headers=admin["headers"])
        body = {"oai_harvest_enabled": False, "oai_harvest_base_url": ""}
        res = client.put("/api/settings", json=body, headers=admin["headers"])

        assert res.status_code == 200
        assert res.json()["oai_harvest_enabled"] is False
        assert res.json()["oai_harvest_base_url"] == ""

    @pytest.mark.parametrize(
        "address",
        [
            "http://10.0.0.10/oai",
            "http://localhost:8080/oai",
            "http://172.16.5.20/cgi-bin/oai",
            "http://127.0.0.1/oai",
        ],
    )
    def test_a_household_repository_is_accepted_over_http(self, client, admin, db, address):
        """The owner's decision: migrating off a system on the same network is
        the case the harvester exists for."""
        res = client.put("/api/settings", json={"oai_harvest_base_url": address}, headers=admin["headers"])

        assert res.status_code == 200, res.text
        assert settings_store.get_raw(db, SettingKey.OAI_HARVEST_BASE_URL) == address

    @pytest.mark.parametrize(
        "address",
        [
            "ftp://repository.example/oai",
            "https://harvest:secret@repository.example/oai",
            "https://repository.example/oai?verb=Identify",
            "https://repository.example/oai#records",
            "http://169.254.169.254/latest",
            "https:///oai",
            "https://repository.example:70000/oai",
            "repository.example/oai",
        ],
    )
    def test_a_repository_address_the_harvester_may_not_reach_is_refused(self, client, admin, db, address):
        res = client.put("/api/settings", json={"oai_harvest_base_url": address}, headers=admin["headers"])

        assert res.status_code == 400
        assert "http or https" in res.json()["detail"]
        assert address not in res.text
        assert settings_store.get_raw(db, SettingKey.OAI_HARVEST_BASE_URL) == ""

    def test_a_member_cannot_switch_public_availability_on(self, client, member, db):
        body = {"public_availability_enabled": True}
        res = client.put("/api/settings", json=body, headers=member["headers"])

        assert res.status_code == 403
        assert settings_store.get_bool(db, SettingKey.PUBLIC_AVAILABILITY_ENABLED) is False

    def test_the_vocabulary_offer_starts_undismissed(self, client, admin):
        body = client.get("/api/settings", headers=admin["headers"]).json()

        assert body["vocabulary_offer_dismissed"] is False

    def test_a_dismissed_vocabulary_offer_reads_back_dismissed(self, client, admin):
        client.put("/api/settings", json={"vocabulary_offer_dismissed": True}, headers=admin["headers"])

        body = client.get("/api/settings", headers=admin["headers"]).json()
        assert body["vocabulary_offer_dismissed"] is True

    def test_a_member_cannot_dismiss_the_vocabulary_offer(self, client, member, db):
        body = {"vocabulary_offer_dismissed": True}
        res = client.put("/api/settings", json=body, headers=member["headers"])

        assert res.status_code == 403
        assert settings_store.get_bool(db, SettingKey.VOCABULARY_OFFER_DISMISSED) is False

    def test_the_heading_field_switch_reads_back_as_stored_outside_library_mode(self, client, admin):
        """The admin's intent, not what is in force: the field also needs library mode."""
        body = client.get("/api/settings", headers=admin["headers"]).json()
        assert (body["library_mode"], body["headings_from_vocabulary"]) == (False, True)

        body = client.put(
            "/api/settings", json={"headings_from_vocabulary": False}, headers=admin["headers"]
        ).json()
        assert body["headings_from_vocabulary"] is False

    def test_an_admin_turns_purchase_suggestions_on(self, client, admin):
        body = client.put(
            "/api/settings", json={"purchase_suggestions_enabled": True}, headers=admin["headers"]
        ).json()

        assert body["purchase_suggestions_enabled"] is True

    def test_the_patron_lifecycle_is_off_at_24_30_and_36_months_until_an_admin_sets_it(self, client, admin):
        """Owner Q400: off by default, and the three periods an admin may change."""
        before = client.get("/api/settings", headers=admin["headers"]).json()
        change = {"patron_lifecycle_enabled": True, "patron_delete_months": 48}
        after = client.put("/api/settings", json=change, headers=admin["headers"]).json()

        keys = ["patron_lifecycle_enabled", "patron_lock_months", "patron_anonymise_months"]
        keys.append("patron_delete_months")
        assert [before[key] for key in keys] == [False, 24, 30, 36]
        assert [after[key] for key in keys] == [True, 24, 30, 48]

    def test_a_lifecycle_period_of_no_months_is_refused(self, client, admin):
        res = client.put("/api/settings", json={"patron_lock_months": 0}, headers=admin["headers"])

        assert res.status_code == 422

    def test_a_deletion_set_sooner_than_the_stored_anonymising_is_refused(self, client, admin):
        """An irreversible stage may not come before the one the patron could
        still lift: a partial write is read against the months stored."""
        res = client.put("/api/settings", json={"patron_delete_months": 29}, headers=admin["headers"])
        after = client.get("/api/settings", headers=admin["headers"]).json()

        assert (res.status_code, after["patron_delete_months"]) == (409, 36)

    def test_switching_the_lifecycle_on_over_lapsed_patrons_asks_for_their_count(self, client, admin, db):
        """A dry run before an irreversible deletion, as the loan retention asks:
        nothing is switched on until the count each stage would take is read."""
        _lapsed_patrons(db, 2)

        res = client.put("/api/settings", json={"patron_lifecycle_enabled": True}, headers=admin["headers"])
        after = client.get("/api/settings", headers=admin["headers"]).json()

        detail = res.json()["detail"]
        assert (res.status_code, detail["code"], detail["count"]) == (409, "lifecycle_unconfirmed", 2)
        assert detail["counts"] == {"lock": 0, "anonymise": 0, "delete": 2}
        assert after["patron_lifecycle_enabled"] is False

    def test_the_lifecycle_switches_on_once_sent_with_the_count_it_was_shown(self, client, admin, db):
        _lapsed_patrons(db, 2)
        change = {"patron_lifecycle_enabled": True, "patron_lifecycle_confirm_count": 2}

        res = client.put("/api/settings", json=change, headers=admin["headers"])

        assert (res.status_code, res.json()["patron_lifecycle_enabled"]) == (200, True)

    def test_a_switch_on_sent_with_a_count_it_was_not_shown_is_asked_again(self, client, admin, db):
        """A stale or forged count is no confirmation: the refusal names the count as it is now."""
        _lapsed_patrons(db, 2)
        change = {"patron_lifecycle_enabled": True, "patron_lifecycle_confirm_count": 1}

        res = client.put("/api/settings", json=change, headers=admin["headers"])
        after = client.get("/api/settings", headers=admin["headers"]).json()

        assert (res.status_code, res.json()["detail"]["count"]) == (409, 2)
        assert after["patron_lifecycle_enabled"] is False

    def test_a_switch_on_sent_again_while_on_is_not_asked_again(self, client, admin, db):
        _switched_on(client, admin)
        _lapsed_patrons(db, 2)

        res = client.put("/api/settings", json={"patron_lifecycle_enabled": True}, headers=admin["headers"])

        assert res.status_code == 200

    @pytest.mark.parametrize(
        ("stage", "months", "lapsed_days"),
        [
            ("patron_lock_months", 12, 610),
            ("patron_anonymise_months", 25, 820),
            ("patron_delete_months", 31, 1000),
        ],
        ids=["the lock", "the anonymising", "the deletion"],
    )
    def test_shortening_a_stage_while_on_over_a_patron_it_would_reach_asks_for_the_count(
        self, client, admin, db, stage, months, lapsed_days
    ):
        """Shortened while on, a stage takes patrons at the next tick as a switch on does."""
        _switched_on(client, admin)
        _patron_lapsed(db, lapsed_days)

        res = client.put("/api/settings", json={stage: months}, headers=admin["headers"])
        after = client.get("/api/settings", headers=admin["headers"]).json()

        detail = res.json()["detail"]
        assert (res.status_code, detail["code"], detail["count"]) == (409, "lifecycle_unconfirmed", 1)
        assert after[stage] != months

    def test_a_shortened_stage_applies_once_sent_with_the_count_it_was_shown(self, client, admin, db):
        _switched_on(client, admin)
        _patron_lapsed(db, 610)
        change = {"patron_lock_months": 12, "patron_lifecycle_confirm_count": 1}

        res = client.put("/api/settings", json=change, headers=admin["headers"])

        assert (res.status_code, res.json()["patron_lock_months"]) == (200, 12)

    def test_shortening_a_stage_while_on_over_nobody_it_would_reach_applies(self, client, admin):
        _switched_on(client, admin)

        res = client.put("/api/settings", json={"patron_lock_months": 12}, headers=admin["headers"])

        assert (res.status_code, res.json()["patron_lock_months"]) == (200, 12)

    def test_lengthening_a_stage_while_on_is_not_asked(self, client, admin, db):
        """A longer stage takes nobody it would not already take."""
        _switched_on(client, admin)
        _lapsed_patrons(db, 2)

        res = client.put("/api/settings", json={"patron_delete_months": 48}, headers=admin["headers"])

        assert (res.status_code, res.json()["patron_delete_months"]) == (200, 48)

    def test_switching_off_while_shortening_a_stage_is_not_asked(self, client, admin, db):
        """Off, nothing runs, so the shorter stage takes nobody."""
        _switched_on(client, admin)
        _patron_lapsed(db, 610)
        change = {"patron_lifecycle_enabled": False, "patron_lock_months": 12}

        res = client.put("/api/settings", json=change, headers=admin["headers"])

        body = res.json()
        stored = (body["patron_lifecycle_enabled"], body["patron_lock_months"])
        assert (res.status_code, stored) == (200, (False, 12))

    def test_the_sru_switch_reads_back_as_stored_while_nothing_is_published(self, client, admin):
        """The admin's intent, not what is served: the route also needs the
        catalogue published, which `public_catalogue_published` reports."""
        body = client.put("/api/settings", json={"sru_server_enabled": True}, headers=admin["headers"]).json()

        assert body["sru_server_enabled"] is True
        assert body["public_catalogue_published"] is False

    def test_an_absent_field_is_left_alone(self, client, admin):
        """The reason the update is partial.

        The browser never received the real API key, so a form that always
        submitted every field would blank it whenever an admin toggled
        something else.
        """
        client.put(
            "/api/settings",
            json={"google_books_api_key": "AIzaSy-keep-me-1234"},
            headers=admin["headers"],
        )

        client.put("/api/settings", json={"google_books_enabled": True}, headers=admin["headers"])

        body = client.get("/api/settings", headers=admin["headers"]).json()
        assert body["has_google_books_api_key"] is True
        assert body["google_books_api_key_preview"].endswith("1234")

    def test_an_empty_string_clears_the_key_deliberately(self, client, admin):
        client.put(
            "/api/settings",
            json={"google_books_api_key": "AIzaSy-remove-me"},
            headers=admin["headers"],
        )

        client.put("/api/settings", json={"google_books_api_key": ""}, headers=admin["headers"])

        assert (
            client.get("/api/settings", headers=admin["headers"]).json()["has_google_books_api_key"] is False
        )

    def test_the_key_is_trimmed(self, client, admin):
        # Pasted keys routinely carry a trailing newline, which would be sent
        # to Google verbatim and rejected.
        client.put(
            "/api/settings",
            json={"google_books_api_key": "  AIzaSy-padded-1234  "},
            headers=admin["headers"],
        )

        import settings_store
        from database import SessionLocal
        from enums import SettingKey

        session = SessionLocal()
        try:
            stored = settings_store.in_force(session, SettingKey.GOOGLE_BOOKS_API_KEY)
        finally:
            session.close()
        assert stored == "AIzaSy-padded-1234"

    def test_sets_the_default_locale(self, client, admin):
        res = client.put("/api/settings", json={"default_locale": "de"}, headers=admin["headers"])
        assert res.json()["default_locale"] == "de"

    def test_rejects_an_unsupported_locale(self, client, admin):
        res = client.put("/api/settings", json={"default_locale": "klingon"}, headers=admin["headers"])
        assert res.status_code == 422


@pytest.mark.usefixtures("encryption_key")
class TestReadinessFlag:
    """`google_books_ready` is whether the lookup will actually work: the
    admin's toggle is on and a key is stored. The UI needs it to decide between
    offering a control and greying it out, because a toggle with no key behind
    it produces a button that can only ever 400.

    The toggle itself is on `SettingsOut` and reaches nobody without an admin
    token, so every assertion here reads the conjunction: the four rows below
    are the truth table, and the unauthenticated caller sees only the answer."""

    def features(self, client) -> dict:
        return client.get("/api/settings/features").json()

    def test_off_by_default(self, client):
        assert self.features(client)["google_books_ready"] is False

    def test_a_toggle_without_a_key_is_not_ready(self, client, admin):
        client.put("/api/settings", json={"google_books_enabled": True}, headers=admin["headers"])

        body = self.features(client)

        assert body["google_books_ready"] is False
        # The toggle being on is what this caller must NOT be able to read:
        # with `ready` false beside it, the pair says a key is missing.
        assert "google_books_enabled" not in body

    def test_a_key_without_the_toggle_is_not_ready(self, client, admin):
        client.put(
            "/api/settings",
            json={"google_books_api_key": "secret"},
            headers=admin["headers"],
        )

        assert self.features(client)["google_books_ready"] is False

    def test_ready_with_both(self, client, admin):
        client.put(
            "/api/settings",
            json={"google_books_enabled": True, "google_books_api_key": "secret"},
            headers=admin["headers"],
        )

        assert self.features(client)["google_books_ready"] is True

    def test_clearing_the_key_takes_it_back_out_of_service(self, client, admin):
        client.put(
            "/api/settings",
            json={"google_books_enabled": True, "google_books_api_key": "secret"},
            headers=admin["headers"],
        )

        client.put("/api/settings", json={"google_books_api_key": ""}, headers=admin["headers"])

        assert self.features(client)["google_books_ready"] is False

    def test_the_key_itself_is_never_in_the_public_response(self, client, admin):
        """This endpoint needs no token, so it must not leak the secret it
        reports the presence of."""
        client.put(
            "/api/settings",
            json={"google_books_enabled": True, "google_books_api_key": "super-secret"},
            headers=admin["headers"],
        )

        assert "super-secret" not in client.get("/api/settings/features").text


@pytest.mark.usefixtures("encryption_key")
class TestKeyFromTheEnvironment:
    """A key supplied by the deployment wins and cannot be edited here.

    That is the whole point of supplying it that way: it is managed outside the
    application, and letting an admin change it in a form would produce a value
    that silently disagrees with the deployment at the next restart.
    """

    def with_env_key(self, monkeypatch, value: str = "env-key") -> None:
        monkeypatch.setenv("GOOGLE_BOOKS_API_KEY", value)

    def test_it_is_reported_as_coming_from_the_environment(self, client, admin, monkeypatch):
        self.with_env_key(monkeypatch)

        body = client.get("/api/settings", headers=admin["headers"]).json()

        assert body["google_books_api_key_from_env"] is True
        assert body["has_google_books_api_key"] is True

    def test_a_stored_key_alone_is_not_from_the_environment(self, client, admin):
        client.put(
            "/api/settings",
            json={"google_books_api_key": "stored"},
            headers=admin["headers"],
        )

        body = client.get("/api/settings", headers=admin["headers"]).json()

        assert body["google_books_api_key_from_env"] is False
        assert body["has_google_books_api_key"] is True

    def test_writing_one_is_refused_rather_than_ignored(self, client, admin, monkeypatch):
        """Silently accepting a value that does nothing is worse than refusing:
        the admin would believe they had changed the key."""
        self.with_env_key(monkeypatch)

        res = client.put(
            "/api/settings",
            json={"google_books_api_key": "typed"},
            headers=admin["headers"],
        )

        assert res.status_code == 409
        assert "GOOGLE_BOOKS_API_KEY" in res.json()["detail"]

    def test_the_refusal_does_not_block_the_other_settings(self, client, admin, monkeypatch):
        self.with_env_key(monkeypatch)

        res = client.put(
            "/api/settings",
            json={"google_books_enabled": True},
            headers=admin["headers"],
        )

        assert res.status_code == 200
        assert res.json()["google_books_enabled"] is True

    def test_it_wins_over_a_stored_key(self, client, admin, monkeypatch, db, encryption_key):
        import settings_store
        from enums import SettingKey

        client.put(
            "/api/settings",
            json={"google_books_api_key": "stored"},
            headers=admin["headers"],
        )
        self.with_env_key(monkeypatch, "env-key")

        assert settings_store.google_books_api_key(db) == "env-key"
        # The stored one is left alone rather than deleted: unsetting the
        # environment variable should put it back, not lose it.
        stored = settings_store.get_raw(db, SettingKey.GOOGLE_BOOKS_API_KEY)
        assert credentials.unseal_setting(encryption_key, "google_books_api_key", stored) == "stored"

    def test_it_makes_the_feature_ready(self, client, admin, monkeypatch):
        self.with_env_key(monkeypatch)
        client.put("/api/settings", json={"google_books_enabled": True}, headers=admin["headers"])

        assert client.get("/api/settings/features").json()["google_books_ready"] is True

    def test_the_key_is_never_returned(self, client, admin, monkeypatch):
        """The app can use a secret without being able to show it, whichever
        side it came from."""
        self.with_env_key(monkeypatch, "super-secret-env-key")

        body = client.get("/api/settings", headers=admin["headers"]).text

        assert "super-secret-env-key" not in body

    def test_a_blank_environment_value_is_treated_as_absent(self, client, admin, monkeypatch):
        monkeypatch.setenv("GOOGLE_BOOKS_API_KEY", "   ")

        body = client.get("/api/settings", headers=admin["headers"]).json()

        assert body["google_books_api_key_from_env"] is False


@pytest.mark.usefixtures("encryption_key")
class TestOverdueWebhookSettings:
    """The four settings behind the overdue digest.

    The secret follows the Google key exactly: masked on the way out, absent
    means "leave alone" on the way in. The URL deliberately does not, because a
    destination nobody can read back is a destination nobody can proofread.
    """

    HOOK = "https://hooks.example.org/t/abc"

    def test_it_starts_switched_off(self, client, admin):
        body = client.get("/api/settings", headers=admin["headers"]).json()
        assert body["overdue_webhook_enabled"] is False
        assert body["overdue_webhook_url"] == ""
        assert body["overdue_reminder_days"] == 7

    def test_it_stores_a_url(self, client, admin):
        body = client.put(
            "/api/settings",
            json={"overdue_webhook_url": self.HOOK},
            headers=admin["headers"],
        ).json()
        assert body["overdue_webhook_url"] == self.HOOK

    def test_it_refuses_a_scheme_that_is_not_http(self, client, admin):
        res = client.put(
            "/api/settings",
            json={"overdue_webhook_url": "file:///etc/passwd"},
            headers=admin["headers"],
        )
        assert res.status_code == 422

    def test_it_refuses_a_port_out_of_range_without_echoing_the_url(self, client, admin):
        """`urlparse` checks a port's range only when asked, and the send then
        fails inside the connect, which reads as a code defect rather than a
        setting to fix. The 422 is a constant sentence, so the token in the path
        never comes back."""
        res = client.put(
            "/api/settings",
            json={"overdue_webhook_url": "https://127.0.0.1:99999/hooks/t/abcdef"},
            headers=admin["headers"],
        )
        assert res.status_code == 422
        assert "abcdef" not in res.text

    def test_an_empty_url_clears_it(self, client, admin):
        client.put(
            "/api/settings",
            json={"overdue_webhook_url": self.HOOK},
            headers=admin["headers"],
        )
        body = client.put("/api/settings", json={"overdue_webhook_url": ""}, headers=admin["headers"]).json()
        assert body["overdue_webhook_url"] == ""

    def test_the_secret_is_never_returned(self, client, admin):
        client.put(
            "/api/settings",
            json={"overdue_webhook_secret": "a-very-secret-value"},
            headers=admin["headers"],
        )
        body = client.get("/api/settings", headers=admin["headers"]).text
        assert "a-very-secret-value" not in body

    def test_the_secret_is_masked_and_flagged(self, client, admin):
        client.put(
            "/api/settings",
            json={"overdue_webhook_secret": "a-very-secret-value"},
            headers=admin["headers"],
        )
        body = client.get("/api/settings", headers=admin["headers"]).json()
        assert body["has_overdue_webhook_secret"] is True
        assert body["overdue_webhook_secret_preview"].endswith("alue")

    def test_an_absent_secret_leaves_the_stored_one_alone(self, client, admin, db):
        """A form that always submitted every field would blank it, since the
        browser never received the real value."""
        import settings_store
        from enums import SettingKey

        client.put(
            "/api/settings",
            json={"overdue_webhook_secret": "kept"},
            headers=admin["headers"],
        )
        client.put(
            "/api/settings",
            json={"overdue_webhook_enabled": True},
            headers=admin["headers"],
        )

        assert settings_store.in_force(db, SettingKey.OVERDUE_WEBHOOK_SECRET) == "kept"

    def test_an_empty_secret_clears_it(self, client, admin):
        client.put(
            "/api/settings",
            json={"overdue_webhook_secret": "kept"},
            headers=admin["headers"],
        )
        body = client.put(
            "/api/settings", json={"overdue_webhook_secret": ""}, headers=admin["headers"]
        ).json()
        assert body["has_overdue_webhook_secret"] is False

    def test_it_stores_the_reminder_interval(self, client, admin):
        body = client.put("/api/settings", json={"overdue_reminder_days": 3}, headers=admin["headers"]).json()
        assert body["overdue_reminder_days"] == 3

    def test_the_hold_pause_cap_reads_ninety_until_an_admin_sets_it(self, client, admin):
        before = client.get("/api/settings", headers=admin["headers"]).json()["hold_pause_max_days"]
        after = client.put("/api/settings", json={"hold_pause_max_days": 30}, headers=admin["headers"]).json()
        assert (before, after["hold_pause_max_days"]) == (90, 30)

    def test_the_reshelving_time_reads_zero_until_an_admin_sets_it(self, client, admin):
        before = client.get("/api/settings", headers=admin["headers"]).json()["reshelving_hours"]
        after = client.put("/api/settings", json={"reshelving_hours": 4}, headers=admin["headers"]).json()
        assert (before, after["reshelving_hours"]) == (0, 4)

    @pytest.mark.parametrize("hours", [-1, MAX_RESHELVING_HOURS + 1])
    def test_a_reshelving_time_outside_zero_to_a_week_is_refused(self, client, admin, hours):
        res = client.put("/api/settings", json={"reshelving_hours": hours}, headers=admin["headers"])
        assert res.status_code == 422

    def test_the_digests_inbox_line_is_off_until_an_admin_turns_it_on(self, client, admin):
        before = client.get("/api/settings", headers=admin["headers"]).json()["digest_inbox_line_enabled"]
        after = client.put(
            "/api/settings", json={"digest_inbox_line_enabled": True}, headers=admin["headers"]
        ).json()
        assert (before, after["digest_inbox_line_enabled"]) == (False, True)

    def test_zero_days_is_refused(self, client, admin):
        """Zero would mean resending the same list on every tick."""
        res = client.put("/api/settings", json={"overdue_reminder_days": 0}, headers=admin["headers"])
        assert res.status_code == 422

    def test_a_member_may_not_read_them(self, client, member):
        assert client.get("/api/settings", headers=member["headers"]).status_code == 403


@pytest.mark.usefixtures("encryption_key")
class TestEverySecretSettingIsMasked:
    """`SECRET_KEYS` names the secrets; this is what makes it enforce anything.

    Masking is written by hand per field in `_read_settings`, so before this
    test the set was a list beside the code rather than a rule over it: a third
    secret added to it would have been masked by nothing, disclosed in full to
    every admin page load, and no test would have failed. Both members are
    correctly masked today, which is exactly why the guard is worth having now
    rather than after the next one is added.

    It walks the set instead of naming the fields, so a key added there is
    covered the moment it is added.
    """

    def test_no_secret_settings_value_is_returned_in_full(self, client, admin, db):
        import settings_store

        # Longer than eight characters, or `mask()` hides the value entirely
        # and the assertion would pass without proving anything.
        stored = {}
        for index, key in enumerate(sorted(settings_store.SECRET_KEYS)):
            # The index last, so no two masks share their four characters: two
            # names ending in `password` would let one mask stand for both.
            value = f"secret-value-{key.value}-{index:04d}"
            settings_store.set_value(db, key, value)
            stored[key.value] = value

        body = client.get("/api/settings", headers=admin["headers"]).text

        assert [name for name, value in stored.items() if value in body] == []
        # **And the response is talking about these values**, which absence
        # alone does not say. `_read_settings` reads through
        # `settings_store.in_force`, so a variable in the environment beats the
        # row this test just wrote: the body would then carry a mask of the
        # environment's secret, the stored one would be absent, and the
        # assertion above would hold with `mask()` deleted from the line it
        # guards. `conftest.py` pops every name in `config._ENV_OVERRIDES` for
        # that reason, and this is the assertion that notices if it stops.
        assert [name for name, value in stored.items() if settings_store.mask(value) not in body] == []

    def test_no_pinnable_secret_is_pinned_while_the_suite_runs(self):
        """The walk above goes vacuous under an environment that supplies one.

        This deployment's own `.env` sets `MAIL_PASSWORD` and
        `TELEGRAM_BOT_TOKEN`, under exactly the names `_ENV_OVERRIDES` reads, so
        a shell that exported them would disarm the guard silently rather than
        failing. `conftest.py` pops the table; this says so out loud, and covers
        a credential added to that table later.
        """
        import os

        import config

        assert [variable for variable in config._ENV_OVERRIDES.values() if os.environ.get(variable)] == []

    def test_the_walk_covers_the_secrets_that_exist(self):
        """A guard that inspects nothing is worse than no guard. These are the
        secrets the set holds; one more is what the walk above is for.

        It read "the two" until the mail password and the Telegram bot token
        joined them, which is the whole reason a comment claiming "there are
        exactly N" is counted rather than trusted here."""
        import settings_store
        from enums import SettingKey

        assert set(settings_store.SECRET_KEYS) == {
            SettingKey.GOOGLE_BOOKS_API_KEY,
            SettingKey.OVERDUE_WEBHOOK_SECRET,
            SettingKey.MAIL_PASSWORD,
            SettingKey.TELEGRAM_BOT_TOKEN,
            SettingKey.LCP_CREDENTIAL,
            SettingKey.OPENATHENS_API_KEY,
            SettingKey.OPENATHENS_PSEUDONYM_KEY,
        }

    def test_a_secret_long_enough_to_be_partly_shown_still_is(self):
        """The masking is a preview, not a deletion, and the test above must not
        pass merely because nothing was stored."""
        import settings_store

        assert settings_store.mask("secret-value-abcd").endswith("abcd")


@pytest.mark.usefixtures("encryption_key")
class TestReminderSenderSettings:
    """The mail and Telegram configuration, over the API.

    What is worth pinning is the pair of rules that are silent when they break:
    a secret never leaves in full, and a value the deployment pinned is refused
    rather than stored where nothing will read it.
    """

    def test_the_defaults_are_off_and_empty(self, client, admin):
        body = client.get("/api/settings", headers=admin["headers"]).json()

        assert body["overdue_mail_enabled"] is False
        assert body["overdue_telegram_enabled"] is False
        assert body["has_mail_password"] is False
        assert body["has_telegram_bot_token"] is False
        assert body["mail_from_env"] == []

    def test_it_stores_the_mail_fields(self, client, admin):
        body = client.put(
            "/api/settings",
            json={
                "overdue_mail_enabled": True,
                "mail_server": "smtp.example.org",
                "mail_port": "465",
                "mail_use_tls": False,
                "mail_use_ssl": True,
                "mail_default_sender": "library@example.org",
                "overdue_mail_to": "house@example.org",
            },
            headers=admin["headers"],
        ).json()

        assert body["overdue_mail_enabled"] is True
        assert body["mail_server"] == "smtp.example.org"
        assert body["mail_port"] == "465"
        assert body["mail_use_ssl"] is True
        assert body["overdue_mail_to"] == "house@example.org"

    def test_the_mail_password_comes_back_masked_and_never_in_full(self, client, admin):
        client.put(
            "/api/settings",
            json={"mail_password": "correct-horse-battery"},
            headers=admin["headers"],
        )
        response = client.get("/api/settings", headers=admin["headers"])

        assert "correct-horse-battery" not in response.text
        assert response.json()["has_mail_password"] is True
        assert response.json()["mail_password_preview"].endswith("ery")

    def test_the_bot_token_comes_back_masked_and_never_in_full(self, client, admin):
        token = "0:TEST-TOKEN-NOT-A-REAL-CREDENTIAL"
        client.put(
            "/api/settings",
            json={"telegram_bot_token": token},
            headers=admin["headers"],
        )
        response = client.get("/api/settings", headers=admin["headers"])

        assert "AAaaBBbb" not in response.text
        assert response.json()["has_telegram_bot_token"] is True
        # The preview is of **this** token. Without it, a `TELEGRAM_BOT_TOKEN`
        # in the environment would win in `in_force`, the body would carry a
        # mask of that one instead, and both assertions above would hold while
        # proving nothing. See `TestEverySecretSettingIsMasked`.
        assert response.json()["telegram_bot_token_preview"].endswith(token[-4:])

    def test_the_chat_id_comes_back_in_full(self, client, admin):
        """The same asymmetry the webhook URL has: a destination nobody can read
        back is a destination nobody can proofread."""
        body = client.put(
            "/api/settings",
            json={"telegram_chat_id": "-1001234567890"},
            headers=admin["headers"],
        ).json()

        assert body["telegram_chat_id"] == "-1001234567890"

    def test_an_absent_field_leaves_the_secret_alone(self, client, admin):
        """The browser never received the stored value, so a form saving an
        unrelated toggle would otherwise blank it."""
        client.put("/api/settings", json={"mail_password": "hunter2222"}, headers=admin["headers"])
        body = client.put(
            "/api/settings", json={"overdue_mail_enabled": True}, headers=admin["headers"]
        ).json()

        assert body["has_mail_password"] is True

    def test_an_empty_string_clears_it(self, client, admin):
        client.put("/api/settings", json={"mail_password": "hunter2222"}, headers=admin["headers"])
        body = client.put("/api/settings", json={"mail_password": ""}, headers=admin["headers"]).json()

        assert body["has_mail_password"] is False

    def test_it_is_admin_only(self, client, member):
        assert (
            client.put(
                "/api/settings",
                json={"overdue_mail_enabled": True},
                headers=member["headers"],
            ).status_code
            == 403
        )

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("mail_server", "s" * 256),
            ("mail_port", "123456"),
            ("mail_default_sender", "a" * 321),
            ("overdue_mail_to", "a" * 1001),
            ("mail_password", "p" * 201),
            ("telegram_bot_token", "t" * 301),
            ("telegram_chat_id", "c" * 65),
        ],
    )
    def test_every_field_is_bounded(self, client, admin, field, value):
        """A settings row a restore writes through Core is a row the hourly
        ticker reads on every tick."""
        response = client.put("/api/settings", json={field: value}, headers=admin["headers"])
        assert response.status_code == 422


#: Every `SettingsUpdate` field that predates the reminder senders. Named rather
#: than pattern matched, so the guard below is the complement of a fixed list and
#: a field added tomorrow lands inside the rule rather than outside it.
_BEFORE_THE_SENDERS = frozenset(
    {
        "google_books_enabled",
        "google_books_api_key",
        "goodreads_lookup_enabled",
        "default_locale",
        "overdue_webhook_enabled",
        "overdue_webhook_url",
        "overdue_webhook_secret",
        "overdue_reminder_days",
    }
)


def _write_tables() -> dict[str, dict[str, object]]:
    """The write tables in `routers/settings.py`, by the name they are bound to.

    **Derived from the module rather than named**, and that was a correction.
    The guard below read `_SENDER_TEXT | _SENDER_BOOL` by name, so a **third**
    table was invisible to it: the library mode switches arrived in
    `_STORED_BOOL` (then named `_LIBRARY_MODE_BOOL`), are written on every `PUT`,
    and the guard reported all three fields as accepted and dropped. A rule that enumerates the tables it
    knows about fails on the table added after it, which is the one case it
    exists for.

    A table here is a module level `dict[str, SettingKey]`, which is what every
    one is and what a new one would be, **and which `update_settings` actually
    reads**. That last clause is the second correction: without it a table
    somebody declared and never wired up would count as writing its fields, and
    would forgive exactly the "accepted and dropped" defect this exists to
    catch.

    One definition, returned whole, because two tests wanted this set and were
    computing it with two different predicates, which is one fact with two
    answers.
    """
    from enums import SettingKey
    from routers import settings as settings_router

    written = inspect.getsource(settings_router.update_settings)
    return {
        name: value
        for name, value in vars(settings_router).items()
        if isinstance(value, dict)
        and value
        and all(isinstance(field, str) and isinstance(key, SettingKey) for field, key in value.items())
        # On a word boundary, not `name in written`: a table called `_SENDER`
        # would otherwise be counted as read because `_SENDER_TEXT` appears.
        and re.search(rf"\b{re.escape(name)}\b", written)
    }


def _written_fields() -> set[str]:
    """Every payload field one of those tables writes."""
    return {field for table in _write_tables().values() for field in table}


class TestEverySenderFieldIsActuallyWritten:
    """The write tables are tables, and a table can be short.

    A field added to `SettingsUpdate` and not to one of them is accepted by the
    schema, answered **200**, and dropped: no error, no log line, and a settings
    screen that reports the old value back as though the save had worked.

    Only this direction needs a test. A row naming a field that no longer exists
    raises `AttributeError` on the first `PUT`, which is loud.
    """

    def test_the_derivation_finds_the_tables(self):
        """A guard that inspects nothing reads as coverage, and this one has
        already been blind to a whole table once. Structural rather than a list
        of table names, so a new table needs no edit here: more than one table
        is found, none is empty, and every field one writes is a field the
        schema accepts."""
        from schemas import SettingsUpdate

        tables = _write_tables()
        assert len(tables) > 1, tables
        assert all(tables.values()), tables
        assert _written_fields() <= set(SettingsUpdate.model_fields)

    def test_a_table_nothing_reads_does_not_count_as_written(self, monkeypatch):
        """A declared but unwired table would otherwise forgive its own fields,
        which is the exact defect this guard exists to catch."""
        from enums import SettingKey
        from routers import settings as settings_router

        monkeypatch.setattr(
            settings_router,
            "_NEVER_WIRED_UP",
            {"a_field_nothing_writes": SettingKey.LIBRARY_MODE},
            raising=False,
        )
        assert "a_field_nothing_writes" not in _written_fields()

    def test_no_sender_field_is_accepted_and_dropped(self):
        from schemas import SettingsUpdate

        written = _written_fields()
        # The complement, not a prefix match. A prefix list fails **open** on
        # the field it most wants to catch: `smtp_relay_host` or `ntfy_topic`
        # starts with none of them, so it falls outside `declared`, the guard
        # passes, and the field is accepted, 200'd and dropped. Deriving the set
        # by subtraction makes a new field default to **inside** the rule, which
        # is the only direction that fails safe.
        declared = set(SettingsUpdate.model_fields) - _BEFORE_THE_SENDERS

        # **A field may also carry a rule no table can express**, and the
        # provider list is the first: its write merges the payload against what
        # is stored and then drops a cache, which is not "trim it and store it".
        # Exempting it by name would be a second `_BEFORE_THE_SENDERS`, and the
        # next field dropped in there would be forgiven for nothing. So the
        # exemption is earned rather than declared: `update_settings` has to
        # actually name the field. `test_a_field_nobody_writes_is_not_forgiven`
        # below is what keeps this arm from becoming a hole.
        source = inspect.getsource(settings_router.update_settings)
        by_hand = {
            field for field in declared - written if re.search(rf"payload\.{re.escape(field)}\b", source)
        }

        assert declared - written - by_hand == set()

    def test_a_field_nobody_writes_is_not_forgiven(self):
        """The by-hand arm above must not forgive a field nothing mentions."""
        source = inspect.getsource(settings_router.update_settings)
        assert not re.search(r"payload\.a_field_nothing_writes\b", source)

    def test_the_provider_list_is_written_by_a_rule_of_its_own(self):
        """Named here so the arm above has a subject rather than a maybe."""
        source = inspect.getsource(settings_router.update_settings)
        assert re.search(r"payload\.catalogue_sources\b", source)
        assert "catalogue_sources" not in _written_fields()

    def test_no_two_tables_overlap(self):
        """A field in two tables is written twice, the second write deciding,
        which is a bug that only shows up as the wrong stored type.

        Through `_write_tables`, not a second derivation of its own. It had one,
        with a slightly different predicate, which is one fact with two
        definitions and two chances to disagree about what a table is."""
        total = sum(len(table) for table in _write_tables().values())
        assert len(_written_fields()) == total, "a field is written by two tables"


class TestTheEnvironmentWinsOverTheStoredValue:
    """`settings_store.google_books_api_key` set this rule; nine more follow it.

    A lookup that fails for a reason the settings screen denies is the defect,
    so the screen reports the value in force and refuses an edit that would not
    be read.
    """

    def test_the_screen_shows_the_environment_value(self, client, admin, monkeypatch):
        monkeypatch.setenv("MAIL_SERVER", "smtp.deployment.test")
        client.put("/api/settings", json={}, headers=admin["headers"])
        body = client.get("/api/settings", headers=admin["headers"]).json()

        assert body["mail_server"] == "smtp.deployment.test"
        assert "mail_server" in body["mail_from_env"]

    def test_a_pinned_setting_refuses_an_edit_and_names_the_variable(self, client, admin, monkeypatch):
        monkeypatch.setenv("MAIL_SERVER", "smtp.deployment.test")
        response = client.put(
            "/api/settings", json={"mail_server": "smtp.typed.test"}, headers=admin["headers"]
        )

        assert response.status_code == 409
        assert "MAIL_SERVER" in response.json()["detail"]

    def test_a_pinned_sender_switch_refuses_an_edit_and_names_the_variable(self, client, admin, monkeypatch):
        monkeypatch.setenv("MAIL_USE_TLS", "false")
        response = client.put("/api/settings", json={"mail_use_tls": True}, headers=admin["headers"])

        assert response.status_code == 409
        assert "MAIL_USE_TLS" in response.json()["detail"]

    def test_a_pinned_secret_is_reported_as_pinned_and_never_shown(self, client, admin, monkeypatch):
        monkeypatch.setenv("MAIL_PASSWORD", "from-the-deployment")
        body = client.get("/api/settings", headers=admin["headers"])

        assert "from-the-deployment" not in body.text
        assert body.json()["has_mail_password"] is True
        assert "mail_password" in body.json()["mail_from_env"]

    def test_a_pinned_bot_token_refuses_an_edit(self, client, admin, monkeypatch):
        monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "0:TEST-TOKEN-NOT-A-REAL-CREDENTIAL")
        response = client.put(
            "/api/settings",
            json={"telegram_bot_token": "999:BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB"},
            headers=admin["headers"],
        )

        assert response.status_code == 409
        assert body_has_no_token(response.text)

    def test_an_unpinned_setting_is_still_editable(self, client, admin, monkeypatch):
        monkeypatch.setenv("MAIL_SERVER", "smtp.deployment.test")
        body = client.put("/api/settings", json={"mail_username": "library"}, headers=admin["headers"]).json()

        assert body["mail_username"] == "library"


def body_has_no_token(text: str) -> bool:
    """A 409 must not quote the value back. It is a credential either way."""
    return "AAaaBBbb" not in text and "BBBBBBBB" not in text


class TestSenderHealthEndpoint:
    """`GET /api/settings/sender-health` (#82).

    When a channel counts as broken is pinned in `tests/test_notifications.py`.
    What is here is the route: who may read it, and that it reports the channels
    that are on rather than every one that exists.
    """

    def test_a_member_may_not_read_it(self, client, member):
        res = client.get("/api/settings/sender-health", headers=member["headers"])
        assert res.status_code == 403

    def test_it_needs_a_token(self, client):
        assert client.get("/api/settings/sender-health").status_code == 401

    def test_a_fresh_install_reports_nothing(self, client, admin):
        """Empty, though the in app channel is on: it is the one channel that
        hands the digest to nobody, so it has no delivery to have health about
        and reporting one would assert a send that never happened."""
        body = client.get("/api/settings/sender-health", headers=admin["headers"]).json()

        assert body == []

    def test_switching_a_channel_on_adds_it(self, client, admin):
        client.put(
            "/api/settings",
            json={"overdue_webhook_enabled": True},
            headers=admin["headers"],
        )

        body = client.get("/api/settings/sender-health", headers=admin["headers"]).json()

        assert [entry["sender"] for entry in body] == ["webhook"]
        assert body[0]["last_run_at"] is None
        assert body[0]["broken"] is False

    def test_switching_one_off_drops_it(self, client, admin):
        client.put(
            "/api/settings",
            json={"overdue_webhook_enabled": True},
            headers=admin["headers"],
        )
        client.put(
            "/api/settings",
            json={"overdue_webhook_enabled": False},
            headers=admin["headers"],
        )

        body = client.get("/api/settings/sender-health", headers=admin["headers"]).json()

        assert body == []


class TestInAppReminderSetting:
    def test_it_starts_switched_on(self, client, admin):
        """The one reminder channel that does, because it sends nothing outward
        and a household that configured nothing is otherwise told nothing."""
        body = client.get("/api/settings", headers=admin["headers"]).json()
        assert body["overdue_in_app_enabled"] is True

    def test_it_can_be_switched_off(self, client, admin):
        body = client.put(
            "/api/settings",
            json={"overdue_in_app_enabled": False},
            headers=admin["headers"],
        ).json()
        assert body["overdue_in_app_enabled"] is False

    def test_a_member_may_not_change_it(self, client, member):
        res = client.put(
            "/api/settings",
            json={"overdue_in_app_enabled": False},
            headers=member["headers"],
        )
        assert res.status_code == 403


@pytest.mark.usefixtures("encryption_key")
class TestEverySettingsWriteClearsWhatItInvalidates:
    """`update_settings` writes through one door, so the second half of a write
    cannot be forgotten (#82)."""

    def test_no_write_bypasses_the_helper(self):
        """Structural, because the alternative is remembering.

        A settings row written without going through `_store` leaves the health
        record describing a configuration that no longer exists, which is the
        defect #82 exists to close.

        **Scoped to the module and not to `update_settings`**, and matching a
        bare `Name` as well as a dotted one. Measured against the first version
        of this rule, which did neither: of three ways to reopen the hole it
        caught **one**. An inline `settings_store.set_value(...)` in the handler
        was caught; `from settings_store import set_value` then `set_value(...)`
        was not, because the callee is a `Name`; and a sibling `_store_raw()`
        helper was not, because the write had left the function this rule was
        looking inside. The third is ordinary refactoring, which is what makes it
        the dangerous one.

        **The writers are derived from `settings_store`, not named.** The second
        version of this rule hard-coded `set_value` and so could not see
        `set_json`, which is a second ordinary public writer in the same module
        and the one `notifications.record_run` and `forget_health` already use.
        Reaching for it in this router is the same ordinary refactoring the
        paragraph above calls dangerous, and it would have reopened the hole
        silently. A `set_` prefix over `dir()` covers a third writer the day it
        is added, which is the difference between a rule and a list.

        So the question asked is "which functions in this module write a settings
        row", and the answer must be exactly one.

        **This is one of two legs and it guards the near one.** A write reaching
        `_store` still clears nothing if its `SettingKey` is absent from
        `notifications._CONFIGURED_BY`, because `senders_for` then answers none;
        that leg is held by
        `TestEverySenderSettingIsOwned::test_every_settings_row_the_senders_read_belongs_to_one`
        and is invisible from here. Named so a reader does not take a green run
        on this one as covering both.
        """
        source = Path(settings_router.__file__).read_text()
        tree = ast.parse(source)

        # Every public writer `settings_store` offers, plus every local name
        # bound to one, so neither a second writer nor an aliased import can
        # rename its way out.
        writers = {name for name in dir(settings_store) if name.startswith("set_")}
        assert "set_value" in writers, (
            "The writer names are derived from `settings_store`; if that module "
            "renamed them, this rule is now guarding nothing."
        )
        assert "set_json" in writers, (
            "The writer names are derived from `settings_store`; if that module "
            "renamed them, this rule is now guarding nothing."
        )
        bound = {
            alias.asname or alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
            for alias in node.names
            if alias.name in writers
        } | writers

        # `found`, not `writers`: the two are a set of names and a map of call
        # sites, and reusing one name for both made mypy the only thing that
        # noticed. The suite was green on the shadowed version.
        found: dict[str, list[int]] = {}
        for function in ast.walk(tree):
            if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for node in ast.walk(function):
                if not isinstance(node, ast.Call):
                    continue
                callee = node.func
                name = (
                    callee.id
                    if isinstance(callee, ast.Name)
                    else callee.attr
                    if isinstance(callee, ast.Attribute)
                    else None
                )
                if name in bound:
                    found.setdefault(function.name, []).append(node.lineno)

        assert sorted(found) == ["_store"], (
            "A settings row is written outside `_store`, so the health record it "
            f"invalidates is left standing: {found}"
        )

    def test_replacing_an_expired_bot_token_clears_the_record(self, client, admin, db):
        """The case #82 names, and the one the old table did not cover.

        A household whose bot token expires meets the banner. Replacing the
        token is not a toggle, so with only the switches owned the record
        survived it, and a household with nothing overdue attempts no sender, so
        no later run overwrote it either.
        """
        client.put(
            "/api/settings",
            json={"overdue_telegram_enabled": True},
            headers=admin["headers"],
        )
        notifications.record_run(
            db,
            {
                "senders": [
                    {
                        "sender": OverdueSender.TELEGRAM,
                        "sent": False,
                        "reason": OverdueNotifyReason.MISCONFIGURED,
                        "detail": "The Telegram bot token is not a bot token.",
                    }
                ]
            },
            datetime.now(UTC).replace(tzinfo=None),
        )
        before = client.get("/api/settings/sender-health", headers=admin["headers"]).json()
        assert [e["broken"] for e in before if e["sender"] == "telegram"] == [True]

        client.put(
            "/api/settings",
            # The house's fake bot id, not a realistic one: a house rule
            # forbids the realistic shape because the backend tree is
            # published and somebody else triages the scanner alert. It still
            # satisfies `_TELEGRAM_TOKEN`.
            json={"telegram_bot_token": "0:TEST-TOKEN-NOT-A-REAL-CREDENTIAL"},
            headers=admin["headers"],
        )

        after = client.get("/api/settings/sender-health", headers=admin["headers"]).json()
        telegram = next(e for e in after if e["sender"] == "telegram")
        assert telegram["broken"] is False
        assert telegram["last_run_at"] is None

    def test_a_mail_transport_change_clears_the_mail_record(self, client, admin, db):
        """Not a credential, and exactly the fix `MISCONFIGURED` asks for:
        `mailer.checked_config` refuses a password over neither STARTTLS nor
        implicit TLS, so the encryption choice is the write that repairs it. A
        rule covering credentials alone would have left it out."""
        client.put(
            "/api/settings",
            json={"overdue_mail_enabled": True},
            headers=admin["headers"],
        )
        notifications.record_run(
            db,
            {
                "senders": [
                    {
                        "sender": OverdueSender.EMAIL,
                        "sent": False,
                        "reason": OverdueNotifyReason.MISCONFIGURED,
                        "detail": "A password would cross the wire in the clear.",
                    }
                ]
            },
            datetime.now(UTC).replace(tzinfo=None),
        )

        client.put(
            "/api/settings",
            json={"mail_use_tls": True, "mail_use_ssl": False},
            headers=admin["headers"],
        )

        after = client.get("/api/settings/sender-health", headers=admin["headers"]).json()
        assert next(e for e in after if e["sender"] == "email")["last_run_at"] is None

    def test_the_reminder_interval_is_not_a_channel_and_clears_nothing(self, client, admin, db):
        """It says how often a loan is chased, not whether a channel works, so
        changing it is no evidence about any of them. The mirror of the tests
        above: a rule that cleared on every settings write would be a rule that
        never reported anything."""
        client.put(
            "/api/settings",
            json={"overdue_telegram_enabled": True},
            headers=admin["headers"],
        )
        notifications.record_run(
            db,
            {
                "senders": [
                    {
                        "sender": OverdueSender.TELEGRAM,
                        "sent": False,
                        "reason": OverdueNotifyReason.UNREACHABLE,
                        "detail": "The destination could not be reached.",
                    }
                ]
            },
            datetime.now(UTC).replace(tzinfo=None),
        )

        client.put("/api/settings", json={"overdue_reminder_days": 3}, headers=admin["headers"])

        after = client.get("/api/settings/sender-health", headers=admin["headers"]).json()
        assert next(e for e in after if e["sender"] == "telegram")["failures"] == 1


def _notices(db) -> tuple[bool, bool]:
    """The patron notice's switch and the service digest's, as stored."""
    return (
        settings_store.get_bool(db, SettingKey.OVERDUE_PATRON_MAIL_ENABLED),
        settings_store.get_bool(db, SettingKey.OVERDUE_MAIL_ENABLED),
    )


class TestLibraryModeTurnsTheOverdueNoticesOnOnce:
    """#24: both notices default on when library mode is switched on, once, and
    a mode switch never turns them off."""

    def test_switching_library_mode_on_turns_both_notices_on(self, client, admin, db):
        client.put("/api/settings", json={"library_mode": True}, headers=admin["headers"])

        assert _notices(db) == (True, True)

    def test_a_later_switch_on_leaves_a_notice_the_operator_turned_off(self, client, admin, db):
        for body in (
            {"library_mode": True},
            {"overdue_patron_mail_enabled": False, "overdue_mail_enabled": False},
            {"library_mode": False},
            {"library_mode": True},
        ):
            client.put("/api/settings", json=body, headers=admin["headers"])

        assert _notices(db) == (False, False)

    def test_switching_library_mode_off_leaves_both_notices_as_they_were(self, client, admin, db):
        client.put("/api/settings", json={"library_mode": True}, headers=admin["headers"])
        client.put("/api/settings", json={"library_mode": False}, headers=admin["headers"])

        assert _notices(db) == (True, True)

    def test_a_mode_already_on_is_not_a_switch(self, client, admin, db):
        """An upgrade that finds library mode on changes nobody's mail by itself."""
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")

        client.put("/api/settings", json={"library_mode": True}, headers=admin["headers"])

        assert _notices(db) == (False, False)

    def test_the_first_switch_on_keeps_a_notice_switched_off_before_it(self, client, admin, db):
        """A default fills a value nobody chose. The household email switched off
        on purpose stays off; the patron notice, never set, still comes on."""
        client.put("/api/settings", json={"overdue_mail_enabled": False}, headers=admin["headers"])
        client.put("/api/settings", json={"library_mode": True}, headers=admin["headers"])

        assert _notices(db) == (True, False)

    def test_a_notice_set_in_the_same_request_has_the_last_word(self, client, admin, db):
        body = {"library_mode": True, "overdue_patron_mail_enabled": False}
        client.put("/api/settings", json=body, headers=admin["headers"])

        assert _notices(db) == (False, True)

    def test_the_patron_notice_reads_back_as_stored(self, client, admin):
        client.put("/api/settings", json={"overdue_patron_mail_enabled": True}, headers=admin["headers"])

        body = client.get("/api/settings", headers=admin["headers"]).json()
        assert body["overdue_patron_mail_enabled"] is True

    def test_switching_library_mode_on_leaves_the_ready_mail_off(self, client, admin, db):
        """Owner, Q250: the pickup mails have their own switch, and only an admin turns it on."""
        client.put("/api/settings", json={"library_mode": True}, headers=admin["headers"])

        assert settings_store.get_bool(db, SettingKey.PICKUP_PATRON_MAIL_ENABLED) is False

    def test_the_ready_mail_switch_reads_back_as_stored(self, client, admin):
        client.put("/api/settings", json={"pickup_patron_mail_enabled": True}, headers=admin["headers"])

        body = client.get("/api/settings", headers=admin["headers"]).json()
        assert body["pickup_patron_mail_enabled"] is True


class TestTheProviderList:
    """`/api/settings` carries the catalogue roster, and a write merges it.

    The rules themselves are `tests/test_sources.py`. What is tested here is the
    round trip: what an admin sees, what a write does to what they did not send,
    and the two ways a source can be in the list and still not asked.
    """

    def _sources(self, client, admin) -> list[dict]:
        response = client.get("/api/settings", headers=admin["headers"])
        assert response.status_code == 200
        return response.json()["catalogue_sources"]

    def test_the_whole_roster_is_returned_in_order(self, client, admin):
        listed = [row["source"] for row in self._sources(client, admin)]
        assert listed == [source.value for source in sources.DEFAULT_ORDER]

    def test_a_row_carries_how_its_catalogue_is_asked_and_never_its_address(self, client, admin):
        """The four facts a compliance reader needs reach the wire, and the URL
        does not: it changes without the policy changing."""
        loc = next(row for row in self._sources(client, admin) if row["source"] == "loc")
        assert {key: loc[key] for key in ("protocol", "record_schema", "encrypted", "credential")} == {
            "protocol": "sru",
            "record_schema": "mods",
            "encrypted": False,
            "credential": "none",
        }
        assert "lcc" in loc["classification_schemes"]
        assert not any("loc.gov" in str(value) for value in loc.values())

    def test_a_switched_off_source_is_still_listed(self, client, admin):
        """Or "off" and "not in this build" would look the same on screen."""
        client.put(
            "/api/settings",
            json={"catalogue_sources": [{"source": "dnb", "enabled": False}]},
            headers=admin["headers"],
        )
        rows = {row["source"]: row for row in self._sources(client, admin)}
        assert rows["dnb"]["enabled"] is False
        assert len(rows) == len(sources.DEFAULT_ORDER)

    def test_a_write_leaves_the_sources_it_did_not_name_alone(self, client, admin):
        """The failure this prevents: disabling one source re-enabling six."""
        client.put(
            "/api/settings",
            json={
                "catalogue_sources": [
                    {"source": source.value, "enabled": False} for source in sources.DEFAULT_ORDER
                ]
            },
            headers=admin["headers"],
        )
        client.put(
            "/api/settings",
            json={"catalogue_sources": [{"source": "dnb", "enabled": True}]},
            headers=admin["headers"],
        )
        enabled = {row["source"] for row in self._sources(client, admin) if row["enabled"]}
        assert enabled == {"dnb"}

    def test_the_order_a_write_sends_is_the_order_that_comes_back(self, client, admin):
        client.put(
            "/api/settings",
            json={
                "catalogue_sources": [
                    {"source": "loc", "enabled": True},
                    {"source": "bnf", "enabled": True},
                ]
            },
            headers=admin["headers"],
        )
        listed = [row["source"] for row in self._sources(client, admin)]
        assert listed[:2] == ["loc", "bnf"]

    def test_a_source_this_build_does_not_know_is_dropped_not_refused(self, client, admin):
        """A client one release ahead is not a bad request."""
        response = client.put(
            "/api/settings",
            json={"catalogue_sources": [{"source": "leitir", "enabled": True}]},
            headers=admin["headers"],
        )
        assert response.status_code == 422

    def test_a_list_longer_than_the_roster_is_refused(self, client, admin):
        """A request body is bounded even where the result would not be."""
        response = client.put(
            "/api/settings",
            json={
                "catalogue_sources": [
                    {"source": "dnb", "enabled": True} for _ in range(len(sources.DEFAULT_ORDER) + 1)
                ]
            },
            headers=admin["headers"],
        )
        assert response.status_code == 422

    def test_a_member_who_is_not_an_admin_cannot_read_the_list(self, client, member):
        assert client.get("/api/settings", headers=member["headers"]).status_code == 403

    def test_a_member_who_is_not_an_admin_cannot_change_it(self, client, member):
        response = client.put(
            "/api/settings",
            json={"catalogue_sources": [{"source": "dnb", "enabled": False}]},
            headers=member["headers"],
        )
        assert response.status_code == 403


@pytest.mark.usefixtures("encryption_key")
class TestASourceThatCannotAnswerSaysSo:
    """Google Books has two switches, and the screen has to explain both."""

    def _google(self, client, admin) -> dict:
        rows = client.get("/api/settings", headers=admin["headers"]).json()
        return next(row for row in rows["catalogue_sources"] if row["source"] == "google_books")

    def test_it_is_reported_as_not_ready_without_a_key(self, client, admin):
        row = self._google(client, admin)
        assert row["needs_a_key"] is True
        assert row["ready"] is False

    def test_it_is_ready_once_the_feature_is_on_and_a_key_is_stored(self, client, admin):
        client.put(
            "/api/settings",
            json={"google_books_enabled": True, "google_books_api_key": "a-real-key"},
            headers=admin["headers"],
        )
        assert self._google(client, admin)["ready"] is True

    def test_the_stored_switch_is_shown_even_when_it_cannot_answer(self, client, admin):
        """An admin must see what they set, or they turn it on and watch it
        come back off. The pair is `get_raw` and `in_force`, one level up."""
        assert self._google(client, admin)["enabled"] is True

    def test_it_is_not_actually_asked_while_it_cannot_answer(self, client, db):
        """The one place the two switches are reconciled.

        Before this, `GOOGLE_BOOKS_ENABLED` was honoured at four of the six call
        sites that reach outward and ignored at the two that matter most, so
        scanning a barcode sent the ISBN to Google with the feature switched
        off, and with no key stored it went anonymously rather than not at all.
        """

        assert CatalogueSource.GOOGLE_BOOKS not in settings_store.catalogue_sources(db).asked

    def test_it_is_still_in_the_stored_list_so_it_can_be_offered_back(self, db):
        from enums import CatalogueSource

        stored = settings_store.stored_catalogue_sources(db)
        assert CatalogueSource.GOOGLE_BOOKS in {entry.source for entry in stored.preferences}


class TestARouteRefusesRatherThanAnsweringNothing:
    """Every catalogue off is answered with a 409, on every route that asks one.

    **404 would be a claim about the book from an app that asked nobody**, and
    an empty result page reads as "no such book" just as loudly. The refusal
    names the screen that fixes it, because the library did this to itself.

    More than one route, and that is the finding: the first version taught
    `lookup` to say it and left the two search paths to raise `ValueError` out of
    an empty `asyncio.wait`. One enrich request answered 409 for its ISBN half and
    then failed for its search half.

    **On the enrich route this class is now the only thing standing.** The refusal
    there is `catalogue_access.Enquiry.refuse_if_nothing_is_asked`, a call the
    handler makes by hand, and the search half no longer raises: it returns an
    empty list by design, so gutting that method drops the handler through to a
    200 saying nothing was found. There is deliberately no second copy of this in
    `tests/test_catalogue_access.py`, because one behaviour gets one home; what
    that costs is that a reader of the new module cannot find its enforcement
    without this sentence.
    """

    @pytest.fixture(autouse=True)
    def nothing_switched_on(self, client, admin):
        client.put(
            "/api/settings",
            json={
                "catalogue_sources": [
                    {"source": source.value, "enabled": False} for source in sources.DEFAULT_ORDER
                ]
            },
            headers=admin["headers"],
        )

    def _book(self, client, admin) -> int:
        created = client.post(
            "/api/books",
            json={"title": "A Book", "author": "Somebody"},
            headers=admin["headers"],
        )
        assert created.status_code == 201, created.text
        return int(created.json()["id"])

    def test_an_isbn_lookup_is_refused(self, client, admin):
        response = client.get(
            "/api/books/lookup",
            params={"isbn": "9780743273565"},
            headers=admin["headers"],
        )
        assert response.status_code == 409
        assert "Catalogue sources" in response.json()["detail"]

    def test_a_title_search_is_refused(self, client, admin):
        response = client.get("/api/books/search", params={"q": "anything"}, headers=admin["headers"])
        assert response.status_code == 409

    def test_the_edition_candidates_are_refused(self, client, admin):
        book_id = self._book(client, admin)
        response = client.get(f"/api/books/{book_id}/enrich/candidates", headers=admin["headers"])
        assert response.status_code == 409

    def test_enrichment_is_refused_once_rather_than_failing_halfway(self, client, admin):
        """Both halves are optional alone, so the refusal is up front."""
        book_id = self._book(client, admin)
        response = client.post(f"/api/books/{book_id}/enrich", headers=admin["headers"])
        assert response.status_code == 409

    def test_a_library_asking_only_a_pick_is_not_refused_enrichment(self, client, admin):
        """The up front refusal counts a pick, as a lookup's NO_SOURCES does."""
        client.put("/api/settings/catalogue-registry/csic", headers=admin["headers"])
        book_id = self._book(client, admin)
        response = client.post(f"/api/books/{book_id}/enrich", headers=admin["headers"])
        assert response.status_code == 200, response.text

    def test_the_refusal_names_the_setting_rather_than_the_book(self, client, admin):
        response = client.get("/api/books/search", params={"q": "anything"}, headers=admin["headers"])
        detail = response.json()["detail"]
        assert "switched on" in detail
        assert "not found" not in detail.lower()


@pytest.mark.usefixtures("encryption_key")
class TestTheLookupCacheIsDroppedByEveryWriteThatChangesWhatIsAsked:
    """Four writes, not one.

    `settings_store.ready_sources` reads the Google Books switch and the Google
    Books key, so either can take a source out of the plan on its own, and
    library mode switches every fork on or off without changing the cache key. Clearing
    only on the provider list left records from a source switched off through
    its own card served for another day, which is the defect the clear exists to
    prevent, one switch along.
    """

    @pytest.fixture
    def cleared(self, monkeypatch):
        seen: list[bool] = []
        monkeypatch.setattr(metadata, "clear_cache", lambda: seen.append(True))
        return seen

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("catalogue_sources", [{"source": "dnb", "enabled": False}]),
            ("google_books_enabled", False),
            ("google_books_api_key", "a-new-key"),
            ("library_mode", True),
        ],
    )
    def test_a_write_that_changes_what_is_asked_clears_it(self, client, admin, cleared, field, value):
        client.put("/api/settings", json={field: value}, headers=admin["headers"])
        assert cleared == [True]

    def test_a_refusal_that_left_the_google_switch_written_clears_it(self, client, admin, cleared):
        """With no key the Google key is refused after its switch was written."""
        forget_any_encryption_key()
        payload = {"google_books_enabled": False, "google_books_api_key": "a-new-key"}

        res = client.put("/api/settings", json=payload, headers=admin["headers"])

        assert res.status_code == 409, res.text
        assert cleared == [True]

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("mail_port", "2525"),
            ("goodreads_lookup_enabled", False),
            ("overdue_reminder_days", 14),
        ],
    )
    def test_a_write_that_changes_nothing_about_asking_leaves_it_alone(
        self, client, admin, cleared, field, value
    ):
        """Clearing on every save would throw away a day of lookups whenever
        somebody changed the mail port."""
        client.put("/api/settings", json={field: value}, headers=admin["headers"])
        assert cleared == []


# ── The encryption key and the catalogue credentials ──────────────────────────


class TestTheScreenStopsOfferingAKeyThereIsNowhereToPut:
    """`can_generate` on the real response, which is what an operator is told.

    **The half of `docs/security.md`'s withholding recipe that lives on this
    route.** `tests/test_credentials.py::TestAnOperatorCanWithholdTheFeatureEntirely`
    pins the other half, that `store_key` refuses, and it first pinned this one
    by recomputing the router's expression in the test, which is the expression
    testing itself: `can_generate=True` hardcoded here would have left it green
    while "the screen never offers to create a key" became false. The security
    seat found it. So the assertion is on the response body and the route runs.

    **The directory rather than the file's mode, and that is not a detail.**
    `credentials._file_is_writable` asks `parent.is_dir()` before it reaches
    `os.access`, so an absent directory refuses whatever uid the process has.
    This suite runs as root, where `os.access` answers True for a file nobody
    else could write, so a mode based arm here would measure the uid.
    """

    @staticmethod
    def _asked(client, admin) -> dict:
        answered = client.get("/api/settings/credential-key", headers=admin["headers"])
        assert answered.status_code == 200
        return answered.json()

    def test_a_key_file_in_a_directory_that_does_not_exist_offers_nothing(
        self, client, admin, tmp_path, monkeypatch
    ):
        monkeypatch.delenv("CREDENTIAL_ENCRYPTION_KEY", raising=False)
        monkeypatch.setenv("CREDENTIAL_ENCRYPTION_KEY_FILE", str(tmp_path / "absent" / "key"))

        body = self._asked(client, admin)

        assert body["can_generate"] is False
        assert body["configured"] is False

    def test_but_a_directory_that_exists_offers_the_button(self, client, admin, tmp_path, monkeypatch):
        """The arm that makes the one above evidence rather than a tautology."""
        monkeypatch.delenv("CREDENTIAL_ENCRYPTION_KEY", raising=False)
        monkeypatch.setenv("CREDENTIAL_ENCRYPTION_KEY_FILE", str(tmp_path / "key"))

        body = self._asked(client, admin)

        assert body["can_generate"] is True


class TestTheKeyRoutesReportAboutTheKeyAndNeverTheKey:
    def test_a_fresh_deployment_says_it_has_none(self, client, admin):
        body = client.get("/api/settings/credential-key", headers=admin["headers"]).json()
        assert body["configured"] is False
        assert body["location"] == ""
        assert body["unreadable_sources"] == []

    def test_creating_one_hands_back_twenty_four_words(self, client, admin):
        body = client.post("/api/settings/credential-key", headers=admin["headers"]).json()
        assert len(body["phrase"].split()) == 24

    def test_and_then_reports_where_it_lives_without_showing_it(self, client, admin):
        phrase = client.post("/api/settings/credential-key", headers=admin["headers"]).json()["phrase"]
        body = client.get("/api/settings/credential-key", headers=admin["headers"]).json()
        assert body["configured"] is True
        assert body["location"] == "file"
        assert phrase not in str(body)
        assert "phrase" not in body

    def test_a_second_creation_is_refused_rather_than_re_displaying_it(self, client, admin):
        client.post("/api/settings/credential-key", headers=admin["headers"])
        response = client.post("/api/settings/credential-key", headers=admin["headers"])
        assert response.status_code == 409

    def test_a_phrase_can_be_typed_back_in(self, client, admin):
        phrase = client.post("/api/settings/credential-key", headers=admin["headers"]).json()["phrase"]
        credentials.key_file().unlink()
        response = client.put(
            "/api/settings/credential-key",
            json={"phrase": phrase.upper()},
            headers=admin["headers"],
        )
        assert response.status_code == 200
        assert response.json()["configured"] is True

    def test_a_mistyped_phrase_is_a_400_rather_than_a_conflict(self, client, admin):
        """A phrase somebody mistyped is a bad request; a pinned key is a conflict."""
        words = credentials.generate_phrase().split()
        response = client.put(
            "/api/settings/credential-key",
            json={"phrase": " ".join([*words[:-1], "endpaper"])},
            headers=admin["headers"],
        )
        assert response.status_code == 400
        assert "endpaper" not in response.text

    def test_and_the_rejected_phrase_is_not_echoed_back(self, client, admin):
        """A refusal says what is wrong with the phrase and never repeats it."""
        phrase = credentials.generate_phrase()
        response = client.put(
            "/api/settings/credential-key",
            json={"phrase": phrase + " " + phrase},
            headers=admin["headers"],
        )
        assert response.status_code == 400
        assert phrase not in response.text

    def test_a_key_the_environment_pins_is_a_409(self, client, admin, monkeypatch):
        monkeypatch.setenv("CREDENTIAL_ENCRYPTION_KEY", credentials.generate_phrase())
        response = client.put(
            "/api/settings/credential-key",
            json={"phrase": credentials.generate_phrase()},
            headers=admin["headers"],
        )
        assert response.status_code == 409

    def test_discarding_a_key_the_environment_pins_is_a_409(self, client, admin, monkeypatch):
        monkeypatch.setenv("CREDENTIAL_ENCRYPTION_KEY", credentials.generate_phrase())
        response = client.delete("/api/settings/credential-key", headers=admin["headers"])
        assert response.status_code == 409

    def test_the_key_can_be_discarded_and_a_new_one_made(self, client, admin):
        client.post("/api/settings/credential-key", headers=admin["headers"])
        discarded = client.delete("/api/settings/credential-key", headers=admin["headers"])
        assert discarded.status_code == 200
        assert discarded.json()["configured"] is False
        again = client.post("/api/settings/credential-key", headers=admin["headers"])
        assert again.status_code == 200

    def test_discarding_reports_what_it_stranded(self, client, admin):
        client.post("/api/settings/credential-key", headers=admin["headers"])
        client.put(
            "/api/settings/catalogue-sources/bnu/credential",
            json={"username": "alice", "password": "hunter2"},
            headers=admin["headers"],
        )
        body = client.delete("/api/settings/credential-key", headers=admin["headers"]).json()
        assert body["unreadable_sources"] == ["bnu"]

    def test_a_new_key_is_refused_while_sealed_logins_are_stranded(self, client, admin):
        """The restore onto a new machine. The phrase is the answer, not a new key."""
        client.post("/api/settings/credential-key", headers=admin["headers"])
        client.put(
            "/api/settings/catalogue-sources/bnu/credential",
            json={"username": "alice", "password": "hunter2"},
            headers=admin["headers"],
        )
        client.delete("/api/settings/credential-key", headers=admin["headers"])
        response = client.post("/api/settings/credential-key", headers=admin["headers"])
        assert response.status_code == 409
        assert "recovery phrase" in response.json()["detail"]

    def test_and_removing_the_logins_clears_the_way(self, client, admin):
        client.post("/api/settings/credential-key", headers=admin["headers"])
        client.put(
            "/api/settings/catalogue-sources/bnu/credential",
            json={"username": "alice", "password": "hunter2"},
            headers=admin["headers"],
        )
        client.delete("/api/settings/credential-key", headers=admin["headers"])
        client.delete("/api/settings/catalogue-sources/bnu/credential", headers=admin["headers"])
        assert client.post("/api/settings/credential-key", headers=admin["headers"]).status_code == 200

    def test_discarding_the_key_is_admin_only(self, client, member):
        response = client.delete("/api/settings/credential-key", headers=member["headers"])
        assert response.status_code == 403

    def test_and_needs_a_session(self, client):
        assert client.delete("/api/settings/credential-key").status_code == 401

    def test_a_configuration_problem_is_reported_rather_than_500ing(self, client, admin, monkeypatch):
        client.post("/api/settings/credential-key", headers=admin["headers"])
        monkeypatch.setenv("CREDENTIAL_ENCRYPTION_KEY", credentials.generate_phrase())
        body = client.get("/api/settings/credential-key", headers=admin["headers"]).json()
        assert body["configured"] is False
        assert "Different encryption keys" in body["problem"]

    def test_reading_it_is_admin_only(self, client, member):
        response = client.get("/api/settings/credential-key", headers=member["headers"])
        assert response.status_code == 403

    def test_creating_one_is_admin_only(self, client, member):
        response = client.post("/api/settings/credential-key", headers=member["headers"])
        assert response.status_code == 403

    def test_typing_one_in_is_admin_only(self, client, member):
        response = client.put(
            "/api/settings/credential-key",
            json={"phrase": credentials.generate_phrase()},
            headers=member["headers"],
        )
        assert response.status_code == 403

    def test_none_of_the_three_is_reachable_without_a_session(self, client):
        assert client.get("/api/settings/credential-key").status_code == 401
        assert client.post("/api/settings/credential-key").status_code == 401
        assert (
            client.put(
                "/api/settings/credential-key",
                json={"phrase": credentials.generate_phrase()},
            ).status_code
            == 401
        )


class TestOnlyOneRouteInThisApplicationReturnsKeyMaterial:
    """The show-once property, checked structurally rather than promised.

    A second route declaring `RecoveryPhraseOut` would be a second way to read a
    key, and the one that exists refuses when a key is already in place. This is
    the assertion that has to be argued with before a third arrives.
    """

    def test_exactly_one_route_declares_the_phrase_response(self):
        declaring = [
            getattr(route, "path", "")
            for route in settings_router.router.routes
            if getattr(route, "response_model", None) is RecoveryPhraseOut
        ]
        assert declaring == ["/api/settings/credential-key"]

    def test_and_it_is_the_creating_method(self):
        creating = [
            sorted(getattr(route, "methods", set()))
            for route in settings_router.router.routes
            if getattr(route, "response_model", None) is RecoveryPhraseOut
        ]
        assert creating == [["POST"]]


class TestACredentialIsStoredSealedAndShownMasked:
    @pytest.fixture
    def keyed(self, client, admin):
        client.post("/api/settings/credential-key", headers=admin["headers"])
        return admin

    def _row(self, body, source):
        return next(entry for entry in body["catalogue_sources"] if entry["source"] == source)

    def test_a_roster_row_starts_with_none(self, client, admin):
        body = client.get("/api/settings", headers=admin["headers"]).json()
        row = self._row(body, "bne")
        assert row["credential_provenance"] == "none"
        assert row["credential_username_preview"] == ""
        assert row["credential_unreadable"] is False

    def test_storing_one_reports_it_masked(self, client, keyed):
        body = client.put(
            "/api/settings/catalogue-sources/bnu/credential",
            json={"username": "a-long-username", "password": "hunter2"},
            headers=keyed["headers"],
        ).json()
        row = self._row(body, "bnu")
        assert row["credential_provenance"] == "stored"
        assert row["credential_username_preview"].endswith("name")
        assert "hunter2" not in str(body)

    def test_and_the_password_is_nowhere_in_the_settings_response(self, client, keyed):
        client.put(
            "/api/settings/catalogue-sources/bnu/credential",
            json={"username": "alice", "password": "hunter2"},
            headers=keyed["headers"],
        )
        body = client.get("/api/settings", headers=keyed["headers"]).text
        assert "hunter2" not in body

    def test_storing_one_without_a_key_is_refused_with_advice(self, client, admin):
        response = client.put(
            "/api/settings/catalogue-sources/bnu/credential",
            json={"username": "alice", "password": "hunter2"},
            headers=admin["headers"],
        )
        assert response.status_code == 409
        assert "CREDENTIAL_ENCRYPTION_KEY" in response.json()["detail"]

    def test_a_mistyped_key_in_the_environment_is_refused_naming_it(self, client, admin, monkeypatch):
        """`is_from_env` reads the source's own variable, not the key, so a key
        that is not a phrase reaches `put` and is refused there."""
        monkeypatch.setenv("CREDENTIAL_ENCRYPTION_KEY", "not a recovery phrase")
        response = client.put(
            "/api/settings/catalogue-sources/bnu/credential",
            json={"username": "alice", "password": "hunter2"},
            headers=admin["headers"],
        )
        assert response.status_code == 409
        assert response.json()["detail"].startswith("CREDENTIAL_ENCRYPTION_KEY")

    def test_a_rotated_key_is_reported_as_needing_re_entry(self, client, keyed):
        client.put(
            "/api/settings/catalogue-sources/bnu/credential",
            json={"username": "alice", "password": "hunter2"},
            headers=keyed["headers"],
        )
        credentials.store_key(credentials.generate_phrase())
        body = client.get("/api/settings", headers=keyed["headers"]).json()
        row = self._row(body, "bnu")
        assert row["credential_provenance"] == "stored"
        assert row["credential_unreadable"] is True
        assert row["credential_username_preview"] == ""

    def test_and_the_key_screen_counts_it(self, client, keyed):
        client.put(
            "/api/settings/catalogue-sources/bnu/credential",
            json={"username": "alice", "password": "hunter2"},
            headers=keyed["headers"],
        )
        credentials.store_key(credentials.generate_phrase())
        body = client.get("/api/settings/credential-key", headers=keyed["headers"]).json()
        assert body["unreadable_sources"] == ["bnu"]

    def test_removing_one_falls_back_to_the_shipped_login(self, client, keyed):
        client.put(
            "/api/settings/catalogue-sources/bnu/credential",
            json={"username": "alice", "password": "hunter2"},
            headers=keyed["headers"],
        )
        body = client.delete(
            "/api/settings/catalogue-sources/bnu/credential", headers=keyed["headers"]
        ).json()
        assert self._row(body, "bnu")["credential_provenance"] == "shipped"

    def test_removing_one_that_is_not_there_is_not_an_error(self, client, keyed):
        response = client.delete("/api/settings/catalogue-sources/bnu/credential", headers=keyed["headers"])
        assert response.status_code == 200

    def test_a_username_with_a_colon_is_a_422(self, client, keyed):
        response = client.put(
            "/api/settings/catalogue-sources/bnu/credential",
            json={"username": "alice:smith", "password": "hunter2"},
            headers=keyed["headers"],
        )
        assert response.status_code == 422

    def test_and_a_422_does_not_echo_the_password_back(self, client, keyed):
        response = client.put(
            "/api/settings/catalogue-sources/bnu/credential",
            json={"username": "alice:smith", "password": "hunter2"},
            headers=keyed["headers"],
        )
        assert response.status_code == 422
        assert "hunter2" not in response.text
        assert "alice:smith" not in response.text

    def test_a_pinned_variable_that_is_not_a_credential_is_shown_as_broken(self, client, keyed, monkeypatch):
        """Ignoring it offered an edit while the stored login was used instead."""
        monkeypatch.setenv("CATALOGUE_CREDENTIAL_BNU", "bob")
        body = client.get("/api/settings", headers=keyed["headers"]).json()
        row = self._row(body, "bnu")
        assert row["credential_provenance"] == "env"
        assert row["credential_unreadable"] is True

    def test_a_stored_login_for_a_source_the_roster_lost_can_still_be_removed(self, client, keyed, db):
        """No foreign key, on purpose, so an orphan must be removable."""
        credentials.put(
            db,
            "a-catalogue-that-went-away",
            "https://catalogue.invalid/opds",
            "alice",
            "hunter2",
        )
        response = client.delete(
            "/api/settings/catalogue-sources/a-catalogue-that-went-away/credential",
            headers=keyed["headers"],
        )
        assert response.status_code == 200
        assert credentials.stored_envelope(db, "a-catalogue-that-went-away") == ""

    @pytest.mark.parametrize("source", ["bne", "google_books"])
    def test_a_source_whose_credential_is_not_a_login_refuses_one(self, client, keyed, db, source):
        """BNE answers anonymously and Google Books reads a key; nothing reads a login for either."""
        response = client.put(
            f"/api/settings/catalogue-sources/{source}/credential",
            json={"username": "alice", "password": "hunter2"},
            headers=keyed["headers"],
        )
        assert response.status_code == 409
        assert credentials.stored_envelope(db, source) == ""

    def test_an_unknown_source_is_404(self, client, keyed):
        response = client.put(
            "/api/settings/catalogue-sources/no-such-place/credential",
            json={"username": "alice", "password": "hunter2"},
            headers=keyed["headers"],
        )
        assert response.status_code == 404

    def test_a_pinned_credential_refuses_the_write_and_names_the_variable(self, client, keyed, monkeypatch):
        monkeypatch.setenv("CATALOGUE_CREDENTIAL_BNU", "bob:correcthorse")
        response = client.put(
            "/api/settings/catalogue-sources/bnu/credential",
            json={"username": "alice", "password": "hunter2"},
            headers=keyed["headers"],
        )
        assert response.status_code == 409
        assert "CATALOGUE_CREDENTIAL_BNU" in response.json()["detail"]
        assert "correcthorse" not in response.json()["detail"]

    def test_a_pinned_credential_is_reported_as_such(self, client, keyed, monkeypatch):
        monkeypatch.setenv("CATALOGUE_CREDENTIAL_BNU", "bob:correcthorse")
        body = client.get("/api/settings", headers=keyed["headers"]).json()
        row = self._row(body, "bnu")
        assert row["credential_provenance"] == "env"
        assert "correcthorse" not in str(body)

    def test_a_shipped_login_reads_as_shipped_on_a_fresh_install(self, client, admin):
        """**And not as "a login is stored"**, which is the same sentence the
        screen uses for one this library typed. An admin who cannot tell them
        apart has no reason to enter the account they actually hold."""
        body = client.get("/api/settings", headers=admin["headers"]).json()
        row = self._row(body, "bna")
        assert row["credential_provenance"] == "shipped"
        assert row["credential_unreadable"] is False

    def test_a_shipped_login_makes_its_source_ready_without_anybody_typing(self, client, admin):
        body = client.get("/api/settings", headers=admin["headers"]).json()
        row = self._row(body, "bna")
        assert (row["needs_a_key"], row["has_key"], row["ready"]) == (True, True, True)

    def test_entering_one_replaces_it_and_the_screen_says_so(self, client, keyed):
        body = client.put(
            "/api/settings/catalogue-sources/bna/credential",
            json={"username": "a-long-username", "password": "hunter2"},
            headers=keyed["headers"],
        ).json()
        row = self._row(body, "bna")
        assert row["credential_provenance"] == "stored"
        assert row["credential_username_preview"].endswith("name")

    def test_and_removing_it_falls_back_to_the_shipped_one(self, client, keyed):
        client.put(
            "/api/settings/catalogue-sources/bna/credential",
            json={"username": "alice", "password": "hunter2"},
            headers=keyed["headers"],
        )
        body = client.delete(
            "/api/settings/catalogue-sources/bna/credential", headers=keyed["headers"]
        ).json()
        row = self._row(body, "bna")
        assert row["credential_provenance"] == "shipped"
        assert row["ready"] is True

    def test_a_pinned_variable_still_wins_over_the_shipped_one(self, client, admin, monkeypatch):
        monkeypatch.setenv("CATALOGUE_CREDENTIAL_BNA", "bob:correcthorse")
        body = client.get("/api/settings", headers=admin["headers"]).json()
        assert self._row(body, "bna")["credential_provenance"] == "env"

    def test_no_shipped_password_reaches_the_settings_response(self, client, admin):
        """A shipped pair is published and is still not a thing a response body
        hands out: the rule is the shape of the answer, not the value's secrecy,
        and a screen that printed one would be the place the next pair leaks."""
        shipped = targets.SEEDED[CatalogueSource.BNA].shipped_credential
        assert shipped is not None
        body = client.get("/api/settings", headers=admin["headers"]).text
        assert shipped.password not in body

    def test_the_write_is_admin_only(self, client, member):
        response = client.put(
            "/api/settings/catalogue-sources/bne/credential",
            json={"username": "alice", "password": "hunter2"},
            headers=member["headers"],
        )
        assert response.status_code == 403

    def test_the_delete_is_admin_only(self, client, member):
        response = client.delete("/api/settings/catalogue-sources/bne/credential", headers=member["headers"])
        assert response.status_code == 403

    def test_neither_is_reachable_without_a_session(self, client):
        assert (
            client.put(
                "/api/settings/catalogue-sources/bne/credential",
                json={"username": "alice", "password": "hunter2"},
            ).status_code
            == 401
        )
        assert client.delete("/api/settings/catalogue-sources/bne/credential").status_code == 401


class TestNoCredentialReachesTheUnauthenticatedFlags:
    def test_the_feature_flags_carry_nothing_about_a_credential(self, client, admin):
        client.post("/api/settings/credential-key", headers=admin["headers"])
        stored = client.put(
            "/api/settings/catalogue-sources/bnu/credential",
            json={"username": "alice", "password": "hunter2"},
            headers=admin["headers"],
        )
        # A refused write stores nothing, and the three assertions below would then hold
        # whatever the flags carried: the guard would be green and empty, as it is on any
        # source whose credential is not a login, which answers 409.
        assert stored.status_code == 200
        body = client.get("/api/settings/features").text
        assert "credential" not in body
        assert "alice" not in body
        assert "hunter2" not in body


class TestASealedRowUnderAPinnedSourceIsNotADeadEnd:
    """It blocks key creation, so it has to be removable.

    Reachable without doing anything unusual: an archive carries
    `catalogue_credentials`, so restoring one onto a deployment that pins that
    source arrives here. The delete used to answer 409 saying there was nothing
    stored to remove, which stopped being true the moment the create-key
    refusal started counting a pinned source's sealed row.
    """

    def test_the_row_blocks_a_new_key(self, client, admin, db, monkeypatch):
        client.post("/api/settings/credential-key", headers=admin["headers"])
        client.put(
            "/api/settings/catalogue-sources/bnu/credential",
            json={"username": "alice", "password": "hunter2"},
            headers=admin["headers"],
        )
        client.delete("/api/settings/credential-key", headers=admin["headers"])
        monkeypatch.setenv("CATALOGUE_CREDENTIAL_BNU", "bob:correcthorse")
        response = client.post("/api/settings/credential-key", headers=admin["headers"])
        assert response.status_code == 409
        assert "bnu" in response.json()["detail"]

    def test_and_can_be_removed_so_the_key_can_be_made(self, client, admin, db, monkeypatch):
        client.post("/api/settings/credential-key", headers=admin["headers"])
        client.put(
            "/api/settings/catalogue-sources/bnu/credential",
            json={"username": "alice", "password": "hunter2"},
            headers=admin["headers"],
        )
        client.delete("/api/settings/credential-key", headers=admin["headers"])
        monkeypatch.setenv("CATALOGUE_CREDENTIAL_BNU", "bob:correcthorse")

        removed = client.delete("/api/settings/catalogue-sources/bnu/credential", headers=admin["headers"])
        assert removed.status_code == 200
        assert client.post("/api/settings/credential-key", headers=admin["headers"]).status_code == 200

    def test_with_nothing_stored_the_pinned_refusal_is_honest_again(self, client, admin, monkeypatch):
        monkeypatch.setenv("CATALOGUE_CREDENTIAL_BNE", "bob:correcthorse")
        response = client.delete("/api/settings/catalogue-sources/bne/credential", headers=admin["headers"])
        assert response.status_code == 409
        assert "CATALOGUE_CREDENTIAL_BNE" in response.json()["detail"]


class TestASettingsSecretIsSealedOnTheScreen:
    """The secrets through the routes: refused with no key, reported when stranded,
    sealed when a key arrives."""

    def test_saving_one_with_no_key_is_a_conflict_and_writes_nothing(self, client, admin, db):
        response = client.put("/api/settings", json={"mail_password": "hunter2"}, headers=admin["headers"])
        assert response.status_code == 409
        assert "encryption key" in response.json()["detail"]
        assert settings_store.get_raw(db, SettingKey.MAIL_PASSWORD) == ""

    @pytest.mark.parametrize("key", sorted(settings_store.SECRET_KEYS))
    def test_one_sealed_under_a_lost_key_is_named_and_shows_no_preview(
        self, client, admin, db, encryption_key, key
    ):
        """Walks `SECRET_KEYS`: a reader of any of them that raises is a 500 on this screen."""
        settings_store.set_value(db, key, "s3cret-value")
        forget_any_encryption_key()
        response = client.get("/api/settings", headers=admin["headers"])
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["unreadable_secrets"] == [key.value]
        assert body[f"{key.value}_preview"] == ""

    def test_the_key_screen_names_it_too(self, client, admin, db, encryption_key):
        settings_store.set_value(db, SettingKey.MAIL_PASSWORD, "hunter2")
        forget_any_encryption_key()
        body = client.get("/api/settings/credential-key", headers=admin["headers"]).json()
        assert body["unreadable_settings"] == ["mail_password"]

    def test_the_key_screen_names_one_sealed_under_a_key_since_replaced(
        self, client, admin, db, encryption_key
    ):
        """A restore onto another machine: a key is present, and it is not the one."""
        settings_store.set_value(db, SettingKey.MAIL_PASSWORD, "hunter2")
        forget_any_encryption_key()
        credentials.store_key(credentials.generate_phrase())
        body = client.get("/api/settings/credential-key", headers=admin["headers"]).json()
        assert body["unreadable_settings"] == ["mail_password"]

    def test_making_a_key_seals_a_plaintext_secret_from_before(self, client, admin, db):
        store_plaintext(db, SettingKey.MAIL_PASSWORD, "hunter2")
        assert client.post("/api/settings/credential-key", headers=admin["headers"]).status_code == 200
        db.expire_all()
        assert credentials.is_sealed(settings_store.get_raw(db, SettingKey.MAIL_PASSWORD))

    def test_entering_the_phrase_seals_a_plaintext_secret_from_before(self, client, admin, db):
        store_plaintext(db, SettingKey.TELEGRAM_BOT_TOKEN, "0:TOKEN")
        phrase = credentials.generate_phrase()
        response = client.put(
            "/api/settings/credential-key", json={"phrase": phrase}, headers=admin["headers"]
        )
        assert response.status_code == 200, response.text
        db.expire_all()
        assert credentials.is_sealed(settings_store.get_raw(db, SettingKey.TELEGRAM_BOT_TOKEN))


class TestCatalogueRegistry:
    """The registry routes and the source test, admin only."""

    @pytest.fixture
    def answering(self, monkeypatch) -> None:
        async def probe(target, isbn, *, access):
            return Disposition.ANSWERED

        monkeypatch.setattr(metadata, "probe", probe)

    def test_a_member_may_not_read_the_registry(self, client, member):
        assert client.get("/api/settings/catalogue-registry", headers=member["headers"]).status_code == 403

    def test_a_member_may_not_test_a_source(self, client, member, answering):
        response = client.post("/api/settings/catalogue-sources/nls/test", json={}, headers=member["headers"])
        assert response.status_code == 403

    def test_a_pick_shows_on_the_registry(self, client, admin):
        client.put("/api/settings/catalogue-registry/csic", headers=admin["headers"])
        entries = client.get("/api/settings/catalogue-registry", headers=admin["headers"]).json()["entries"]
        assert {entry["source"] for entry in entries if entry["picked"]} == {"csic"}

    def test_picking_a_name_the_registry_does_not_hold_is_a_404(self, client, admin):
        assert client.put("/api/settings/catalogue-registry/bne", headers=admin["headers"]).status_code == 404

    def test_a_registry_entry_cannot_be_handed_a_login(self, client, admin):
        response = client.put(
            "/api/settings/catalogue-sources/nls/credential",
            json={"username": "alice", "password": "hunter2"},
            headers=admin["headers"],
        )
        assert response.status_code == 404

    def test_testing_a_source_nobody_ships_is_a_404(self, client, admin, answering):
        response = client.post("/api/settings/catalogue-sources/nope/test", json={}, headers=admin["headers"])
        assert response.status_code == 404

    def test_testing_with_a_string_that_is_no_isbn_is_a_422(self, client, admin, answering):
        response = client.post(
            "/api/settings/catalogue-sources/dnb/test", json={"isbn": "123"}, headers=admin["headers"]
        )
        assert response.status_code == 422

    def test_a_test_reports_a_disposition_and_nothing_the_host_said(self, client, admin, answering):
        response = client.post(
            "/api/settings/catalogue-sources/nls/test",
            json={"isbn": "978-0-9713390-8-8"},
            headers=admin["headers"],
        )
        assert response.status_code == 200
        assert response.json() | {"probed_on": None} == {
            "probed_on": None,
            "isbn": "9780971339088",
            "disposition": "answered",
        }


class TestTheLibraryWebAddress:
    """The address a patron's invite link is built from (owner, Q49)."""

    def test_an_https_address_is_stored_without_its_trailing_slash(self, client, admin):
        res = client.put(
            "/api/settings",
            json={"library_web_address": " https://library.example.org/ "},
            headers=admin["headers"],
        )

        assert res.status_code == 200
        assert res.json()["library_web_address"] == "https://library.example.org"

    @pytest.mark.parametrize(
        "address",
        [
            "http://library.example.org",
            "https://",
            "https://library.example.org/?next=x",
            "https://library.example.org/#x",
            "https://user:pw@library.example.org",
            "javascript:alert(1)",
        ],
    )
    def test_anything_else_is_refused(self, client, admin, address):
        res = client.put("/api/settings", json={"library_web_address": address}, headers=admin["headers"])
        assert res.status_code == 422

    def test_an_empty_string_clears_it(self, client, admin):
        client.put(
            "/api/settings", json={"library_web_address": "https://a.example"}, headers=admin["headers"]
        )
        res = client.put("/api/settings", json={"library_web_address": ""}, headers=admin["headers"])
        assert res.json()["library_web_address"] == ""


class TestTheOpenAccessContactAddress:
    def test_an_admin_stores_the_address_trimmed(self, client, admin, db):
        res = client.put(
            "/api/settings", json={"open_access_email": " desk@library.example "}, headers=admin["headers"]
        )

        assert res.json()["open_access_email"] == "desk@library.example"
        assert settings_store.open_access_email(db) == "desk@library.example"

    def test_an_empty_address_clears_it(self, client, admin, db):
        client.put(
            "/api/settings", json={"open_access_email": "desk@library.example"}, headers=admin["headers"]
        )

        client.put("/api/settings", json={"open_access_email": ""}, headers=admin["headers"])

        db.expire_all()
        assert settings_store.open_access_email(db) == ""

    def test_an_address_that_is_not_one_is_refused(self, client, admin):
        res = client.put("/api/settings", json={"open_access_email": "nobody here"}, headers=admin["headers"])

        assert res.status_code == 422

    def test_a_member_cannot_set_it(self, client, member, db):
        client.put(
            "/api/settings", json={"open_access_email": "desk@library.example"}, headers=member["headers"]
        )

        assert settings_store.open_access_email(db) == ""


class TestTheLinkResolver:
    def test_an_admin_stores_the_resolver_trimmed(self, client, admin, db):
        res = client.put(
            "/api/settings",
            json={"link_resolver_url": " https://resolver.library.invalid/openurl "},
            headers=admin["headers"],
        )

        assert res.json()["link_resolver_url"] == "https://resolver.library.invalid/openurl"
        assert settings_store.link_resolver_url(db) == "https://resolver.library.invalid/openurl"

    def test_an_empty_resolver_clears_it(self, client, admin, db):
        client.put(
            "/api/settings",
            json={"link_resolver_url": "https://resolver.library.invalid/openurl"},
            headers=admin["headers"],
        )

        client.put("/api/settings", json={"link_resolver_url": ""}, headers=admin["headers"])

        db.expire_all()
        assert settings_store.link_resolver_url(db) == ""

    @pytest.mark.parametrize(
        "address",
        ["javascript:alert(1)", "data:text/html,x", "ftp://resolver.library.invalid/openurl"],
    )
    def test_a_resolver_of_another_scheme_is_refused_at_the_write(self, client, admin, db, address):
        res = client.put("/api/settings", json={"link_resolver_url": address}, headers=admin["headers"])

        assert res.status_code == 422
        assert settings_store.get_raw(db, SettingKey.LINK_RESOLVER_URL) == ""

    def test_a_resolver_ending_in_a_bare_hash_is_refused_at_the_write(self, client, admin, db):
        res = client.put(
            "/api/settings",
            json={"link_resolver_url": "https://resolver.library.invalid/openurl#"},
            headers=admin["headers"],
        )

        assert res.status_code == 422
        assert settings_store.get_raw(db, SettingKey.LINK_RESOLVER_URL) == ""

    def test_a_member_cannot_set_it(self, client, member, db):
        client.put(
            "/api/settings",
            json={"link_resolver_url": "https://resolver.library.invalid/openurl"},
            headers=member["headers"],
        )

        assert settings_store.link_resolver_url(db) == ""


class _Failed(Exception):
    """A failure no route answers itself, raised on purpose."""


class TestASettingsChangeIsLogged:
    """Owner Q406: each field `PUT /api/settings` moves is in the staff action
    log by its name, never its value, which may be a secret."""

    @staticmethod
    def _logged(db) -> list[tuple]:
        db.expire_all()
        rows = db.scalars(select(StaffActionEntry).order_by(StaffActionEntry.id))
        return [(row.action, row.field, row.before, row.after, row.by_user_id) for row in rows]

    def test_a_field_moved_is_logged_by_name_and_one_sent_unmoved_is_not(self, client, admin, db):
        client.put("/api/settings", json={"google_books_enabled": True}, headers=admin["headers"])
        earlier = len(self._logged(db))

        for _ in range(2):
            res = client.put("/api/settings", json={"google_books_enabled": False}, headers=admin["headers"])
            assert res.status_code == 200, res.text

        moved = (StaffAction.SETTING_CHANGED, "google_books_enabled", None, None, admin["user"]["id"])
        assert self._logged(db)[earlier:] == [moved]

    def test_a_secret_sent_is_logged_by_name_with_no_value(self, client, admin, db):
        client.post("/api/settings/credential-key", headers=admin["headers"])
        earlier = len(self._logged(db))
        sent = {"google_books_api_key": "AIzaSy-hidden"}

        res = client.put("/api/settings", json=sent, headers=admin["headers"])

        assert res.status_code == 200, res.text
        logged = (StaffAction.SETTING_CHANGED, "google_books_api_key", None, None, admin["user"]["id"])
        assert self._logged(db)[earlier:] == [logged]

    def test_a_refusal_met_part_way_logs_what_it_left_written(self, client, admin, db):
        """With no key, the Google key is refused after its switch was written."""
        earlier = len(self._logged(db))
        payload = {"google_books_enabled": True, "google_books_api_key": "AIzaSy-hidden"}

        res = client.put("/api/settings", json=payload, headers=admin["headers"])

        assert res.status_code == 409, res.text
        moved = (StaffAction.SETTING_CHANGED, "google_books_enabled", None, None, admin["user"]["id"])
        assert self._logged(db)[earlier:] == [moved]

    def test_a_secret_cleared_ahead_of_a_refusal_is_logged(self, client, admin, db):
        """A clear needs no key, so it is written before the mail password is
        refused for want of one."""
        store_plaintext(db, SettingKey.GOOGLE_BOOKS_API_KEY, "AIzaSy-plain")
        earlier = len(self._logged(db))
        payload = {"google_books_api_key": "", "mail_password": "hunter2"}

        res = client.put("/api/settings", json=payload, headers=admin["headers"])

        assert res.status_code == 409, res.text
        cleared = (StaffAction.SETTING_CHANGED, "google_books_api_key", None, None, admin["user"]["id"])
        assert self._logged(db)[earlier:] == [cleared]

    @pytest.mark.answers_500(raises=(_Failed,))
    def test_a_save_that_fails_part_way_logs_what_it_left_written(self, client, admin, db, monkeypatch):
        def fails(*_args):
            raise _Failed("two key sources disagree")

        monkeypatch.setattr(settings_router, "_write_reminder_settings", fails)
        earlier = len(self._logged(db))

        res = client.put("/api/settings", json={"google_books_enabled": True}, headers=admin["headers"])

        assert res.status_code == 500
        moved = (StaffAction.SETTING_CHANGED, "google_books_enabled", None, None, admin["user"]["id"])
        assert self._logged(db)[earlier:] == [moved]

    def test_the_notices_library_mode_turns_on_are_logged(self, client, admin, db):
        earlier = len(self._logged(db))

        res = client.put("/api/settings", json={"library_mode": True}, headers=admin["headers"])

        assert res.status_code == 200, res.text
        user = admin["user"]["id"]
        named = ("library_mode", "overdue_mail_enabled", "overdue_patron_mail_enabled")
        logged = sorted(self._logged(db)[earlier:], key=lambda entry: entry[1])
        assert logged == [(StaffAction.SETTING_CHANGED, field, None, None, user) for field in named]

    def test_the_count_a_lifecycle_change_was_confirmed_with_is_not_a_setting(self, client, admin, db):
        earlier = len(self._logged(db))
        change = {"patron_lifecycle_enabled": True, "patron_lifecycle_confirm_count": 0}

        res = client.put("/api/settings", json=change, headers=admin["headers"])

        assert res.status_code == 200, res.text
        assert [entry[1] for entry in self._logged(db)[earlier:]] == ["patron_lifecycle_enabled"]

    def test_a_setting_the_admin_view_does_not_name_is_logged_whenever_sent(
        self, client, admin, db, monkeypatch
    ):
        """A setting renamed in the view, or shown nowhere, cannot be compared,
        so it is logged rather than dropped from the log."""

        class Unnamed(SettingsOut):
            overdue_mail_to: str = Field(default="", exclude=True)

        shown = settings_router._read_settings
        monkeypatch.setattr(settings_router, "_read_settings", lambda at: Unnamed(**dict(shown(at))))
        earlier = len(self._logged(db))

        sent_to = {"overdue_mail_to": "desk@example.org"}
        res = client.put("/api/settings", json=sent_to, headers=admin["headers"])

        assert res.status_code == 200, res.text
        sent = (StaffAction.SETTING_CHANGED, "overdue_mail_to", None, None, admin["user"]["id"])
        assert self._logged(db)[earlier:] == [sent]

    def test_every_field_kept_out_of_the_log_is_one_a_save_can_send(self):
        """A field renamed in `SettingsUpdate` leaves its old name behind in the
        exemption, silently; the new name is then logged on every save."""
        from schemas import SettingsUpdate

        assert set(SettingsUpdate.model_fields) >= settings_router._NOT_A_SETTING

    def test_a_pinned_field_refuses_the_request_before_any_write(self, client, admin, db, monkeypatch):
        monkeypatch.setenv("MAIL_SERVER", "smtp.deployment.test")
        earlier = len(self._logged(db))
        payload = {"google_books_enabled": True, "mail_server": "smtp.typed.test"}

        res = client.put("/api/settings", json=payload, headers=admin["headers"])

        assert res.status_code == 409, res.text
        assert settings_store.get_bool(db, SettingKey.GOOGLE_BOOKS_ENABLED) is False
        assert self._logged(db)[earlier:] == []

    def test_the_credential_key_is_logged_by_its_request(self, client, admin, db):
        earlier = len(self._logged(db))
        client.post("/api/settings/credential-key", headers=admin["headers"])
        client.delete("/api/settings/credential-key", headers=admin["headers"])

        user = admin["user"]["id"]
        assert self._logged(db)[earlier:] == [
            (StaffAction.SETTING_CHANGED, "POST /api/settings/credential-key", None, None, user),
            (StaffAction.SETTING_CHANGED, "DELETE /api/settings/credential-key", None, None, user),
        ]

    def test_a_restored_key_is_logged_by_its_request(self, client, admin, db):
        """No plaintext secret waits to be sealed here, so the restore moves no
        row and only its request can say it happened."""
        phrase = client.post("/api/settings/credential-key", headers=admin["headers"]).json()["phrase"]
        credentials.key_file().unlink()
        earlier = len(self._logged(db))

        res = client.put("/api/settings/credential-key", json={"phrase": phrase}, headers=admin["headers"])

        assert res.status_code == 200, res.text
        user = admin["user"]["id"]
        restored = (StaffAction.SETTING_CHANGED, "PUT /api/settings/credential-key", None, None, user)
        assert self._logged(db)[earlier:] == [restored]

    @pytest.mark.answers_500(raises=(_Failed,))
    def test_a_key_made_by_a_request_that_then_fails_is_logged(self, client, admin, db, monkeypatch):
        """The key stays made whatever fails after it, so the request is logged."""

        def fails(*_args):
            raise _Failed("the seal failed")

        monkeypatch.setattr(settings_store, "seal_plaintext_secrets", fails)
        earlier = len(self._logged(db))

        res = client.post("/api/settings/credential-key", headers=admin["headers"])

        assert res.status_code == 500
        user = admin["user"]["id"]
        made = (StaffAction.SETTING_CHANGED, "POST /api/settings/credential-key", None, None, user)
        assert self._logged(db)[earlier:] == [made]

    @pytest.mark.answers_500(raises=(_Failed,))
    def test_a_login_committed_by_a_request_that_then_fails_is_logged(self, client, admin, db, monkeypatch):
        """The login stays stored whatever fails after its commit, so the request is logged."""
        client.post("/api/settings/credential-key", headers=admin["headers"])

        def fails(_db):
            raise _Failed("the settings could not be read back")

        monkeypatch.setattr(settings_router, "_read_settings", fails)
        earlier = len(self._logged(db))
        path = "/api/settings/catalogue-sources/bnu/credential"

        res = client.put(path, json={"username": "alice", "password": "hunter2"}, headers=admin["headers"])

        assert res.status_code == 500
        stored = (StaffAction.SETTING_CHANGED, f"PUT {path}", None, None, admin["user"]["id"])
        assert self._logged(db)[earlier:] == [stored]

    def test_a_catalogue_login_is_logged_by_its_request_never_the_login(self, client, admin, db):
        client.post("/api/settings/credential-key", headers=admin["headers"])
        earlier = len(self._logged(db))
        path = "/api/settings/catalogue-sources/bnu/credential"

        client.put(path, json={"username": "alice", "password": "hunter2"}, headers=admin["headers"])
        client.delete(path, headers=admin["headers"])

        user = admin["user"]["id"]
        assert self._logged(db)[earlier:] == [
            (StaffAction.SETTING_CHANGED, f"PUT {path}", None, None, user),
            (StaffAction.SETTING_CHANGED, f"DELETE {path}", None, None, user),
        ]


def _lapsed_patrons(db, count: int) -> None:
    """Patrons enrolled long past every stage of the lifecycle, with nothing since."""
    for card in range(count):
        enrolled = datetime(2000, 1, 1)
        db.add(Patron(card_number=f"L{card}", surname="Lee", given_names="Ada", enrolled_at=enrolled))
    db.commit()


def _patron_lapsed(db, days: int) -> None:
    """A patron enrolled `days` ago, with nothing since."""
    enrolled = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=days)
    db.add(Patron(card_number=f"D{days}", surname="Lee", given_names="Ada", enrolled_at=enrolled))
    db.commit()


def _switched_on(client, admin) -> None:
    """The lifecycle on at its default months, over a register with nobody it would take yet."""
    res = client.put("/api/settings", json={"patron_lifecycle_enabled": True}, headers=admin["headers"])
    assert res.status_code == 200
