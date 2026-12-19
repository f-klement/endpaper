"""Tests for routers/mail_texts.py: an admin lists, saves and resets the texts the server sends."""

from datetime import datetime

import pytest
from sqlalchemy.orm import Session

import accounts
import mail_text
import settings_store
from enums import Locale, SettingKey
from models import MailTextOverride
from routers import mail_texts
from tests.helpers import rendered_records

URL = "/api/mail-texts"
PREVIEW = f"{URL}/preview"
GREETING = "patron.greeting"


def _key(listing: dict, card: str, key: str) -> dict:
    if card == "shared":
        return next(entry for entry in listing["shared"] if entry["key"] == key)
    message = next(m for m in listing["messages"] if m["name"] == card)
    return next(entry for entry in message["keys"] if entry["key"] == key)


def _row(db, locale: str, key: str, text: str, shipped: str | None = None) -> None:
    db.add(
        MailTextOverride(
            locale=locale,
            key=key,
            text=text,
            shipped=mail_text.ENGLISH[key] if shipped is None else shipped,
            updated_at=datetime(2026, 12, 5),
        )
    )
    db.commit()


def _stored(db) -> dict[tuple[str, str], str]:
    db.expire_all()
    return {(row.locale, row.key): row.text for row in db.query(MailTextOverride)}


class TestOnlyAnAdminReachesTheTexts:
    @pytest.mark.parametrize(
        ("method", "path", "body"),
        [
            ("GET", URL, None),
            ("PUT", f"{URL}/en/verify", {"texts": {"verify.subject": "Check"}}),
            ("DELETE", f"{URL}/en/verify", None),
            ("DELETE", f"{URL}/orphans", None),
            ("POST", PREVIEW, {"locale": "en", "message": "verify"}),
        ],
    )
    def test_a_member_is_refused(self, client, member, method, path, body):
        res = client.request(method, path, json=body, headers=member["headers"])

        assert res.status_code == 403


class TestSaving:
    def test_a_saved_text_is_stored_with_the_shipped_text_and_who_saved_it(self, client, admin, db):
        res = client.put(
            f"{URL}/en/verify", json={"texts": {"verify.subject": "Check"}}, headers=admin["headers"]
        )

        assert res.status_code == 200, res.text
        entry = _key(res.json(), "verify", "verify.subject")["texts"]["en"]
        assert (entry["override"], entry["shipped_then"], entry["updated_by"], entry["in_use"]) == (
            "Check",
            mail_text.ENGLISH["verify.subject"],
            admin["user"]["username"],
            True,
        )

    def test_a_save_is_logged_by_its_keys_and_the_admin_never_by_its_text(self, client, admin):
        with rendered_records() as records:
            client.put(
                f"{URL}/en/verify",
                json={"texts": {"verify.subject": "Marker wording 7Q"}},
                headers=admin["headers"],
            )

        (saved,) = [record for record in records if record["event"] == "mail_text.saved"]
        assert (saved["member_id"], saved["locale"], saved["card"], saved["keys"]) == (
            admin["user"]["id"],
            "en",
            "verify",
            ["verify.subject"],
        )
        assert "Marker wording 7Q" not in str(records)

    def test_a_dropped_required_placeholder_is_refused_by_its_code(self, client, admin):
        res = client.put(
            f"{URL}/en/verify", json={"texts": {"verify.body": "Ask the desk."}}, headers=admin["headers"]
        )

        refusals = res.json()["detail"]["refusals"]
        assert (res.status_code, refusals) == (400, {"verify.body": "missing_placeholder"})

    def test_one_refused_key_saves_none_of_the_others(self, client, admin, db):
        client.put(
            f"{URL}/en/verify",
            json={"texts": {"verify.subject": "Check", "verify.body": "Ask the desk."}},
            headers=admin["headers"],
        )

        assert _stored(db) == {}

    def test_the_shipped_text_saved_verbatim_deletes_the_row(self, client, admin, db):
        _row(db, "en", "verify.subject", "Check")

        client.put(
            f"{URL}/en/verify",
            json={"texts": {"verify.subject": mail_text.ENGLISH["verify.subject"]}},
            headers=admin["headers"],
        )

        assert _stored(db) == {}

    def test_resaving_writes_todays_shipped_text_and_clears_the_change(self, client, admin, db):
        _row(db, "en", "verify.subject", "Check", shipped="An older subject")

        res = client.put(
            f"{URL}/en/verify", json={"texts": {"verify.subject": "Check"}}, headers=admin["headers"]
        )

        assert _key(res.json(), "verify", "verify.subject")["texts"]["en"]["changed"] is False

    def test_a_shared_word_is_saved_on_the_shared_card(self, client, admin, db):
        client.put(f"{URL}/de/shared", json={"texts": {GREETING: "Hallo {name},"}}, headers=admin["headers"])

        assert _stored(db) == {("de", GREETING): "Hallo {name},"}

    def test_a_new_text_another_admin_saved_meanwhile_is_409_not_500(self, client, admin, db, monkeypatch):
        looked_up = Session.get

        def found_nothing_then_the_other_admin_saved(session, entity, ident, *args, **kwargs):
            """The race: this save looked and found no row, then the other save committed one."""
            found = looked_up(session, entity, ident, *args, **kwargs)
            if entity is MailTextOverride and session is not db:
                _row(db, "en", "verify.subject", "Theirs")
            return found

        monkeypatch.setattr(Session, "get", found_nothing_then_the_other_admin_saved)
        res = client.put(
            f"{URL}/en/verify", json={"texts": {"verify.subject": "Mine"}}, headers=admin["headers"]
        )

        assert (res.status_code, _stored(db)) == (409, {("en", "verify.subject"): "Theirs"})

    def test_a_text_another_admin_reset_meanwhile_is_409_not_500(self, client, admin, db, monkeypatch):
        _row(db, "en", "verify.subject", "Before")
        looked_up = Session.get

        def found_the_row_then_the_other_admin_reset_it(session, entity, ident, *args, **kwargs):
            """The race: this save found the row, then the other admin's reset deleted it."""
            found = looked_up(session, entity, ident, *args, **kwargs)
            if entity is MailTextOverride and session is not db:
                db.query(MailTextOverride).delete()
                db.commit()
            return found

        monkeypatch.setattr(Session, "get", found_the_row_then_the_other_admin_reset_it)
        res = client.put(
            f"{URL}/en/verify", json={"texts": {"verify.subject": "Mine"}}, headers=admin["headers"]
        )

        assert (res.status_code, _stored(db)) == (409, {})

    @pytest.mark.parametrize(
        "path",
        [f"{URL}/fr/verify", f"{URL}/en/nothing", f"{URL}/en/invite"],
        ids=["an unknown language", "an unknown message", "a key outside the message"],
    )
    def test_a_save_outside_the_catalogue_is_404(self, client, admin, path):
        res = client.put(path, json={"texts": {"verify.subject": "Check"}}, headers=admin["headers"])

        assert res.status_code == 404


class TestResetting:
    def test_a_reset_deletes_the_messages_texts_in_that_language_alone(self, client, admin, db):
        _row(db, "en", "verify.subject", "Check")
        _row(db, "en", "verify.body", "For {username}: {code}, {hours} hours")
        _row(db, "de", "verify.subject", "Prüfen")

        client.delete(f"{URL}/en/verify", headers=admin["headers"])

        assert _stored(db) == {("de", "verify.subject"): "Prüfen"}

    def test_a_reset_of_one_key_keeps_the_others(self, client, admin, db):
        _row(db, "en", "verify.subject", "Check")
        _row(db, "en", "verify.body", "For {username}: {code}, {hours} hours")

        client.delete(f"{URL}/en/verify", params={"key": "verify.subject"}, headers=admin["headers"])

        assert _stored(db) == {("en", "verify.body"): "For {username}: {code}, {hours} hours"}

    def test_after_a_reset_the_shipped_text_is_said(self, client, admin, db):
        _row(db, "en", "verify.subject", "Check")

        client.delete(f"{URL}/en/verify", headers=admin["headers"])

        assert mail_text.say(mail_text.voice(db), "verify.subject") == mail_text.ENGLISH["verify.subject"]

    def test_a_reset_is_logged_by_the_keys_it_deleted_never_by_their_text(self, client, admin, db):
        _row(db, "en", "verify.subject", "Marker wording 7Q")

        with rendered_records() as records:
            client.delete(f"{URL}/en/verify", headers=admin["headers"])

        (reset,) = [record for record in records if record["event"] == "mail_text.reset"]
        assert (reset["member_id"], reset["locale"], reset["card"], reset["keys"]) == (
            admin["user"]["id"],
            "en",
            "verify",
            ["verify.subject"],
        )
        assert "Marker wording 7Q" not in str(records)

    def test_a_reset_of_a_key_outside_the_message_is_404(self, client, admin):
        res = client.delete(f"{URL}/en/verify", params={"key": GREETING}, headers=admin["headers"])

        assert res.status_code == 404


class TestTheListing:
    def test_a_text_the_rule_refuses_today_is_listed_not_in_use(self, client, admin, db):
        _row(db, "en", "verify.body", "Ask the desk.")

        entry = _key(client.get(URL, headers=admin["headers"]).json(), "verify", "verify.body")["texts"]["en"]

        assert (entry["in_use"], entry["refusal"]) == (False, "missing_placeholder")

    def test_a_shipped_text_that_moved_since_the_save_is_listed_changed(self, client, admin, db):
        _row(db, "en", "verify.subject", "Check", shipped="An older subject")

        listing = client.get(URL, headers=admin["headers"]).json()
        entry = _key(listing, "verify", "verify.subject")["texts"]["en"]

        assert (entry["changed"], entry["shipped_then"], entry["shipped"]) == (
            True,
            "An older subject",
            mail_text.ENGLISH["verify.subject"],
        )

    def test_a_key_lists_what_it_must_carry(self, client, admin):
        entry = _key(client.get(URL, headers=admin["headers"]).json(), "reset", "reset.whereLink")

        assert entry["required"] == ["link"]

    def test_the_language_in_force_is_named(self, client, admin):
        assert client.get(URL, headers=admin["headers"]).json()["locale"] == Locale.EN

    def test_a_row_for_a_key_this_release_lacks_is_an_orphan(self, client, admin, db):
        _row(db, "en", "verify.subject", "Check")
        db.query(MailTextOverride).update({"key": "retired.subject"})
        db.commit()

        listing = client.get(URL, headers=admin["headers"]).json()

        assert [(o["locale"], o["key"]) for o in listing["orphans"]] == [("en", "retired.subject")]

    def test_deleting_the_orphans_keeps_every_other_row(self, client, admin, db):
        _row(db, "en", "verify.subject", "Check")
        _row(db, "en", "verify.body", "For {username}: {code}, {hours} hours")
        db.query(MailTextOverride).filter_by(key="verify.subject").update({"locale": "fr"})
        db.commit()

        client.delete(f"{URL}/orphans", headers=admin["headers"])

        assert _stored(db) == {("en", "verify.body"): "For {username}: {code}, {hours} hours"}

    def test_deleting_the_orphans_is_logged_by_their_language_and_key_never_by_their_text(
        self, client, admin, db
    ):
        _row(db, "en", "verify.subject", "Marker wording 7Q")
        db.query(MailTextOverride).update({"key": "retired.subject"})
        db.commit()

        with rendered_records() as records:
            client.delete(f"{URL}/orphans", headers=admin["headers"])

        (deleted,) = [record for record in records if record["event"] == "mail_text.orphans_deleted"]
        assert deleted["texts"] == [["en", "retired.subject"]]
        assert "Marker wording 7Q" not in str(records)


def _preview(client, admin, message: str, drafts: dict | None = None, locale: str = "en"):
    return client.post(
        PREVIEW, json={"locale": locale, "message": message, "drafts": drafts or {}}, headers=admin["headers"]
    )


class TestPreviewing:
    @pytest.mark.parametrize("message", sorted(mail_text.MESSAGES))
    def test_every_message_previews_with_a_subject_and_a_body(self, client, admin, message):
        res = _preview(client, admin, message)

        assert res.status_code == 200, res.text
        assert (bool(res.json()["subject"]), bool(res.json()["body"])) == (True, True)

    def test_a_draft_is_written_into_the_preview(self, client, admin):
        res = _preview(client, admin, "verify", {"verify.subject": "Check your address"})

        assert res.json()["subject"] == "Check your address"

    def test_the_digest_preview_shows_the_desks_line_and_its_draft(self, client, admin):
        res = _preview(client, admin, "overdueDigest", {"overdue.inbox": "Desk: {to_fetch} and {to_fill}."})

        assert "Desk: 2 and 1." in res.json()["body"].splitlines()

    def test_the_contact_notice_preview_names_each_field_on_a_line_and_the_time_in_german(
        self, client, admin
    ):
        body = _preview(client, admin, "contactChanged", locale="de").json()["body"].splitlines()

        assert (body[1:4], "Am 28. März 2026 um 14:05 Uhr UTC" in body[0]) == (
            ["E-Mail-Adresse", "Telefonnummer", "Postanschrift"],
            True,
        )

    def test_the_desk_line_preview_writes_the_counts_into_its_subject_and_line(self, client, admin):
        res = _preview(client, admin, "deskCounts", {})

        assert (res.json()["subject"], res.json()["body"]) == (
            "2 to fetch, 1 to fill",
            "At the desk: 2 to fetch, 1 to fill.",
        )

    def test_a_shared_draft_is_written_into_a_message_reading_it(self, client, admin):
        res = _preview(client, admin, "ready", {"patron.greeting": "Dear {name},"})

        assert res.json()["body"].splitlines()[0] == f"Dear {mail_texts.SAMPLE_NAME},"

    def test_the_saved_text_is_written_where_no_draft_stands(self, client, admin, db):
        _row(db, "en", "verify.subject", "Saved subject")

        assert _preview(client, admin, "verify").json()["subject"] == "Saved subject"

    def test_a_draft_stands_over_the_saved_text_of_its_key(self, client, admin, db):
        _row(db, "en", "verify.subject", "Saved subject")

        res = _preview(client, admin, "verify", {"verify.subject": "Drafted subject"})

        assert res.json()["subject"] == "Drafted subject"

    def test_the_preview_is_written_in_the_language_asked_not_the_one_in_force(self, client, admin):
        res = _preview(client, admin, "verify", locale="de")

        assert res.json()["subject"] == mail_text.GERMAN["verify.subject"]

    def test_a_draft_dropping_a_required_placeholder_is_refused_as_a_save_is(self, client, admin):
        drafts = {"verify.body": "Ask the desk."}

        previewed = _preview(client, admin, "verify", drafts)
        saved = client.put(f"{URL}/en/verify", json={"texts": drafts}, headers=admin["headers"])

        assert (previewed.status_code, previewed.json()) == (saved.status_code, saved.json())
        assert previewed.json()["detail"]["refusals"] == {"verify.body": "missing_placeholder"}

    def test_drafts_naming_a_nested_field_twice_are_refused_before_they_compose(self, client, admin):
        # Each level doubles the one below, so unrefused these drafts write the month 2**3
        # times; at the length a draft may reach, tens of gigabytes.
        body = mail_text.ENGLISH["fileLoan.body"].replace("{ends}", "{ends} {ends}")
        drafts = {
            "date.long": "{day} {month} {month} {year}",
            "fileLoan.ends": "{date} {date}, {time}",
            "fileLoan.body": body,
        }

        res = _preview(client, admin, "fileLoan", drafts)

        assert (res.status_code, res.json()["detail"]["refusals"]) == (
            400,
            dict.fromkeys(["date.long", "fileLoan.ends", "fileLoan.body"], "repeated_placeholder"),
        )

    def test_the_automatic_renewal_preview_writes_a_line_for_each_outcome(self, client, admin):
        """Ticket 854: what renewed, and each refusal the digest may tell."""
        body = _preview(client, admin, "autoRenewal").json()["body"]

        assert ("renewed, now due" in body, "someone is waiting" in body, "please see the desk" in body) == (
            True,
            True,
            True,
        )

    def test_a_preview_saves_nothing(self, client, admin, db):
        _preview(client, admin, "verify", {"verify.subject": "Check your address"})

        assert _stored(db) == {}

    def test_escaped_braces_in_a_draft_stay_literal(self, client, admin):
        res = _preview(client, admin, "verify", {"verify.subject": "Your {{code}}"})

        assert res.json()["subject"] == "Your {code}"

    def test_the_sample_code_is_one_no_account_can_mint_or_redeem(self, client, admin):
        body = _preview(client, admin, "reset").json()["body"]

        assert mail_texts.SAMPLE_CODE in body
        assert set(accounts.normalise_code(mail_texts.SAMPLE_CODE)).isdisjoint(accounts.CODE_ALPHABET)

    def test_a_code_mail_carries_the_sample_link_when_the_library_has_a_web_address(self, client, admin, db):
        settings_store.set_value(db, SettingKey.LIBRARY_WEB_ADDRESS, "https://library.example.org")
        db.commit()

        body = _preview(client, admin, "invite").json()["body"]

        assert f"{mail_texts.SAMPLE_ADDRESS}/patron/join#code={mail_texts.SAMPLE_CODE}" in body

    def test_a_code_mail_says_where_to_ask_when_the_library_has_no_web_address(self, client, admin):
        body = _preview(client, admin, "invite").json()["body"]

        assert "http" not in body

    @pytest.mark.parametrize(
        ("message", "drafts"),
        [("nothing", {}), ("shared", {}), ("verify", {"invite.subject": "Join"})],
        ids=["an unknown message", "the shared words, no message", "a key the message does not read"],
    )
    def test_a_preview_outside_the_catalogue_is_404(self, client, admin, message, drafts):
        assert _preview(client, admin, message, drafts).status_code == 404
