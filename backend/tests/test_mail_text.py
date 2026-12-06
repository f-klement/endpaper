"""Tests for mail_text.py: the server's catalogue of what it writes to a person."""

import dataclasses
import re
import sys
from datetime import date, datetime
from typing import Any

import pytest
from sqlalchemy.orm import Session

import mail_text
import mailer
import notifications
import patron_access
import settings_store
from enums import Locale, SettingKey
from mail_text import Refusal, Voice
from models import MailTextOverride

#: Second person, informal and formal, as `frontend/tests/i18n/de.test.ts` reads
#: them. A capital `Sie` opening a sentence is a pronoun for a thing and passes.
_INFORMAL = re.compile(r"\b(?:du|dich|dir|dein(?!st)\w*|ihr|euch|eu(?:er|re)\w*)\b", re.IGNORECASE)
_FORMAL = re.compile(r"(?<![.!?:]\s)(?<!^)\b(?:Sie|Ihnen|Ihre?[mnrs]?)\b", re.MULTILINE)


#: The em dash, the en dash and a spaced hyphen. The first two are built from
#: their code points because the errata rule `no-file-uses-a-dash-as-punctuation`
#: refuses either character in this file.
_DASHES = (chr(0x2014), chr(0x2013), " - ")


class TestTheCatalogues:
    def test_every_language_carries_the_same_keys(self):
        assert {locale: sorted(catalogue) for locale, catalogue in mail_text.CATALOGUES.items()} == {
            locale: sorted(mail_text.ENGLISH) for locale in Locale
        }

    def test_every_translation_carries_the_same_placeholders_as_the_english(self):
        differing = [
            (locale.value, key)
            for locale, catalogue in mail_text.CATALOGUES.items()
            for key, template in catalogue.items()
            if mail_text.placeholders(template) != mail_text.placeholders(mail_text.ENGLISH[key])
        ]
        assert differing == []

    def test_no_string_uses_a_dash_as_punctuation(self):
        dashed = [
            (locale.value, key)
            for locale, catalogue in mail_text.CATALOGUES.items()
            for key, template in catalogue.items()
            if any(dash in template for dash in _DASHES)
        ]
        assert dashed == []

    def test_german_addresses_nobody(self):
        addressing = [
            key
            for key, template in mail_text.GERMAN.items()
            if _INFORMAL.search(template) or _FORMAL.search(template)
        ]
        assert addressing == []

    def test_every_shipped_template_passes_the_rule_an_override_meets(self):
        refused = [
            (locale.value, key, mail_text.refusal(key, template))
            for locale, catalogue in mail_text.CATALOGUES.items()
            for key, template in catalogue.items()
            if mail_text.refusal(key, template) is not None
        ]
        assert refused == []


class TestThePartition:
    def test_a_key_no_message_holds_is_refused(self):
        faults = mail_text.partition_faults(
            [*mail_text.ENGLISH, "fresh.key"], mail_text.MESSAGES, mail_text.SHARED
        )

        assert faults == ["fresh.key: in no message"]

    def test_a_key_two_groups_hold_is_refused(self):
        shared = mail_text.SHARED | {"verify.subject"}

        assert mail_text.partition_faults(mail_text.ENGLISH, mail_text.MESSAGES, shared) == [
            "verify.subject: in 2 groups"
        ]

    def test_a_key_a_message_names_and_the_catalogue_lacks_is_refused(self):
        catalogued = [key for key in mail_text.ENGLISH if key != "patron.greetingUnnamed"]
        shared = mail_text.SHARED - {"patron.greetingUnnamed"}

        assert mail_text.partition_faults(catalogued, mail_text.MESSAGES, shared) == [
            "patron.greetingUnnamed: not a key",
            "patron.greetingUnnamed: shared but not in SHARED",
        ]

    def test_a_shared_key_outside_the_shared_group_is_refused(self):
        verify = mail_text.MESSAGES["verify"]
        reading = dataclasses.replace(verify, shared=verify.shared | {"invite.subject"})
        messages = {**mail_text.MESSAGES, "verify": reading}

        assert mail_text.partition_faults(mail_text.ENGLISH, messages, mail_text.SHARED) == [
            "invite.subject: shared but not in SHARED"
        ]


class TestARefusal:
    def test_a_key_the_catalogue_lacks(self):
        assert mail_text.refusal("verify.footer", "Thanks") is Refusal.UNKNOWN_KEY

    def test_an_unbalanced_brace(self):
        assert mail_text.refusal("patron.greeting", "Hello {name,") is Refusal.BRACE

    def test_a_field_the_shipped_text_does_not_take(self):
        assert (
            mail_text.refusal("patron.greeting", "Hello {name}, about {code}") is Refusal.UNKNOWN_PLACEHOLDER
        )

    def test_a_positional_field(self):
        assert mail_text.refusal("patron.greeting", "Hello {name} {0}") is Refusal.UNKNOWN_PLACEHOLDER

    def test_a_security_mail_without_its_code(self):
        body = mail_text.ENGLISH["reset.body"].replace("{code}", "the code")

        assert mail_text.refusal("reset.body", body) is Refusal.MISSING_PLACEHOLDER

    def test_a_field_holding_a_filled_text_named_twice(self):
        assert mail_text.refusal("code.endsOn", "on {date}, {date}") is Refusal.REPEATED_PLACEHOLDER

    def test_a_field_holding_the_librarys_fieldless_text_named_twice(self):
        text = "{day} {month} {month} {year}"

        assert mail_text.refusal("date.long", text) is Refusal.REPEATED_PLACEHOLDER

    def test_a_field_holding_a_record_value_named_twice_passes(self):
        assert mail_text.refusal("patron.greeting", "Hello {name}, and welcome back, {name},") is None

    def test_an_attribute_of_a_field(self):
        assert mail_text.refusal("patron.greeting", "Hello {name.__class__},") is Refusal.FIELD_ACCESS

    def test_an_index_into_a_field(self):
        assert mail_text.refusal("patron.greeting", "Hello {name[0]},") is Refusal.FIELD_ACCESS

    def test_a_format_spec(self):
        assert mail_text.refusal("patron.greeting", "Hello {name:>99999999},") is Refusal.FORMAT_SPEC

    def test_a_conversion(self):
        assert mail_text.refusal("patron.greeting", "Hello {name!r},") is Refusal.FORMAT_SPEC

    def test_a_blank_text(self):
        assert mail_text.refusal("patron.greetingUnnamed", " \n ") is Refusal.EMPTY

    def test_a_control_character_in_a_body(self):
        assert mail_text.refusal("patron.greetingUnnamed", "Hello,\x07") is Refusal.CONTROL

    @pytest.mark.parametrize("key", [key for key in mail_text.ENGLISH if ".subject" in key])
    def test_a_line_break_in_any_subject(self, key):
        assert mail_text.refusal(key, f"{mail_text.ENGLISH[key]}\nmore") is Refusal.CONTROL

    def test_every_character_a_header_splits_on_is_refused_in_a_subject(self):
        # What `EmailMessage` checks a header with, read off every code point.
        every_char = map(chr, range(sys.maxunicode + 1))
        splitting = [char for char in every_char if len(f"a{char}a".splitlines()) > 1]
        found = {mail_text.refusal("verify.subject", f"Confirm{char}your address") for char in splitting}

        assert found == {Refusal.CONTROL}

    def test_a_subject_over_its_cap(self):
        assert mail_text.refusal("verify.subject", "x" * (mail_text.SUBJECT_MAX + 1)) is Refusal.TOO_LONG

    def test_a_subject_at_its_cap_passes(self):
        assert mail_text.refusal("verify.subject", "x" * mail_text.SUBJECT_MAX) is None

    def test_a_body_at_its_cap_passes(self):
        assert mail_text.refusal("patron.greetingUnnamed", "x" * mail_text.TEXT_MAX) is None

    def test_a_body_over_its_cap(self):
        assert mail_text.refusal("patron.greetingUnnamed", "x" * (mail_text.TEXT_MAX + 1)) is Refusal.TOO_LONG

    def test_a_library_text_with_a_dash_and_a_link_passes(self):
        text = "Guten Tag {name} \N{EM DASH} Sie finden uns unter https://example.org"

        assert mail_text.refusal("patron.greeting", text) is None


class TestAClosing:
    def test_a_blank_closing_passes_the_rule(self):
        assert mail_text.refusal("ready.closing", " ") is None

    def test_a_closing_naming_the_library_passes_the_rule(self):
        assert mail_text.refusal("ready.closing", "Your {library}") is None

    def test_a_closing_naming_another_field_is_refused(self):
        assert mail_text.refusal("patron.closing", "Your {title}") is Refusal.UNKNOWN_PLACEHOLDER

    def test_a_written_closing_still_meets_the_shape_rule(self):
        assert mail_text.refusal("ready.closing", "Open daily\x07") is Refusal.CONTROL

    def test_the_voice_signs_with_the_name_in_the_library_profile(self, db):
        settings_store.set_value(db, SettingKey.LIBRARY_NAME, " Town library ")

        assert mail_text.voice(db).library == "Town library"

    def test_the_shipped_closing_adds_nothing(self):
        assert mail_text.closing(Voice(Locale.EN, library="Town library"), "ready") == []

    def test_a_written_closing_follows_a_blank_line_signed_with_the_librarys_name(self):
        voice = Voice(Locale.EN, {"ready.closing": "Your {library}"}, library="Town library")

        assert mail_text.closing(voice, "ready") == ["", "Your Town library"]

    def test_a_closing_naming_the_library_is_left_out_where_the_library_has_no_name(self):
        voice = Voice(Locale.EN, {"ready.closing": "Your {library}"}, library="")

        assert mail_text.closing(voice, "ready") == []

    def test_a_closing_naming_no_field_is_sent_where_the_library_has_no_name(self):
        voice = Voice(Locale.EN, {"ready.closing": "See you soon"}, library="")

        assert mail_text.closing(voice, "ready") == ["", "See you soon"]

    def test_the_librarys_name_is_filled_in_as_written_never_formatted_again(self):
        voice = Voice(Locale.EN, {"ready.closing": "Your {library}"}, library="{code} {0}")

        assert mail_text.closing(voice, "ready") == ["", "Your {code} {0}"]


def _saved(db: Session, locale: str, key: str, text: str) -> None:
    db.add(
        MailTextOverride(
            locale=locale,
            key=key,
            text=text,
            shipped=mail_text.ENGLISH.get(key, ""),
            updated_at=datetime(2026, 12, 5),
        )
    )
    db.commit()


class TestTheVoiceReadsTheLibrarysTexts:
    """`voice(db)` loads the saved texts of the language in force and checks each again."""

    def test_a_text_saved_in_the_language_in_force_is_said(self, db):
        _saved(db, "en", "verify.subject", "Is this your address?")

        assert mail_text.say(mail_text.voice(db), "verify.subject") == "Is this your address?"

    def test_a_text_saved_in_another_language_is_dormant_until_that_language_is_in_force(self, db):
        _saved(db, "de", "verify.subject", "Ist das Ihre Adresse?")
        dormant = mail_text.say(mail_text.voice(db), "verify.subject")

        settings_store.set_value(db, SettingKey.DEFAULT_LOCALE, "de")

        assert (dormant, mail_text.say(mail_text.voice(db), "verify.subject")) == (
            "Confirm your address",
            "Ist das Ihre Adresse?",
        )

    def test_a_text_missing_a_required_placeholder_is_skipped_for_the_shipped_one(self, db):
        _saved(db, "en", "verify.body", "Ask the desk for a code.")

        assert "verify.body" not in mail_text.voice(db).overrides

    def test_a_text_naming_a_field_twice_is_skipped_for_the_shipped_one(self, db):
        _saved(db, "en", "code.endsOn", "on {date}, {date}")

        assert "code.endsOn" not in mail_text.voice(db).overrides

    def test_a_skipped_text_is_logged_by_its_key_never_its_words(self, db, caplog):
        _saved(db, "en", "verify.body", "Ask the desk for a secret word.")

        mail_text.voice(db)

        [record] = [r for r in caplog.records if r.name == "endpaper.mail_text"]
        assert (record.fields["key"], record.fields["refusal"], "secret word" in record.getMessage()) == (
            "verify.body",
            Refusal.MISSING_PLACEHOLDER,
            False,
        )

    def test_a_text_for_a_key_this_release_lacks_is_never_loaded(self, db):
        _saved(db, "en", "retired.subject", "Gone")

        assert "retired.subject" not in mail_text.voice(db).overrides


class TestTheShippedText:
    def test_a_key_german_lacks_ships_in_english(self, monkeypatch):
        monkeypatch.setitem(
            mail_text.CATALOGUES,
            Locale.DE,
            {k: v for k, v in mail_text.GERMAN.items() if k != "verify.subject"},
        )

        assert mail_text.shipped(Locale.DE, "verify.subject") == "Confirm your address"


class TestTheFieldsOfAKey:
    def test_a_sentence_requires_every_placeholder_it_ships_with(self):
        assert mail_text.fields("reset.whereLink") == (frozenset({"link"}), frozenset({"link"}))

    def test_a_closing_may_name_the_library_and_requires_nothing(self):
        assert mail_text.fields("patron.closing") == (frozenset({"library"}), frozenset())


class TestALink:
    def test_an_address_is_a_link(self):
        assert (
            mail_text.link("https://library.example/book/1#code=AB12")
            == "https://library.example/book/1#code=AB12"
        )

    def test_an_address_holding_whitespace_is_refused(self):
        with pytest.raises(ValueError, match="whitespace"):
            mail_text.link("https://library.example/book/1 sign in first")


class TestSaying:
    def test_the_librarys_text_comes_before_the_shipped_one(self):
        voice = Voice(Locale.DE, {"verify.subject": "Bitte die Adresse bestätigen"})

        assert mail_text.say(voice, "verify.subject") == "Bitte die Adresse bestätigen"

    def test_the_shipped_text_in_the_voices_language_comes_before_english(self):
        assert mail_text.say(Voice(Locale.DE), "verify.subject") == mail_text.GERMAN["verify.subject"]

    def test_doubled_braces_in_the_librarys_text_write_one(self):
        voice = Voice(Locale.EN, {"patron.greetingUnnamed": "Hello {{friend}},"})

        assert mail_text.say(voice, "patron.greetingUnnamed") == "Hello {friend},"

    def test_a_key_german_lacks_is_written_in_english(self, monkeypatch):
        monkeypatch.setitem(
            mail_text.CATALOGUES,
            Locale.DE,
            {k: v for k, v in mail_text.GERMAN.items() if k != "verify.subject"},
        )

        assert mail_text.say(Voice(Locale.DE), "verify.subject") == "Confirm your address"

    def test_a_placeholder_left_unfilled_refuses_rather_than_sends(self):
        with pytest.raises(KeyError, match="count"):
            mail_text.say(Voice(Locale.DE), "overdue.more")

    def test_a_value_carrying_braces_is_written_as_given(self):
        said = mail_text.say(Voice(Locale.EN), "patron.greeting", name=mail_text.datum("{count}"))

        assert said == "Hello {count},"

    def test_a_text_wrapped_as_a_record_value_refuses_rather_than_repeats(self):
        voice = Voice(Locale.EN)
        written = mail_text.long_date(voice, date(2026, 5, 4))

        with pytest.raises(TypeError, match="name"):
            mail_text.say(voice, "patron.greeting", name=mail_text.datum(written))

    def test_a_text_typed_any_refuses_rather_than_repeats(self):
        voice = Voice(Locale.EN)
        entry: dict[str, Any] = {"name": mail_text.say(voice, "verify.subject")}

        with pytest.raises(TypeError, match="name"):
            mail_text.say(voice, "patron.greeting", **entry)

    def test_one_takes_the_singular_and_every_other_count_the_plural(self):
        assert [mail_text.counted(Voice(Locale.DE), "overdue.days", count) for count in (0, 1, 2)] == [
            "0 Tage",
            "1 Tag",
            "2 Tage",
        ]


class TestATime:
    def test_the_hour_and_minute_are_written_with_two_digits_and_the_zone(self):
        at = datetime(2026, 12, 4, 9, 5)

        assert (mail_text.short_time(Voice(Locale.EN), at), mail_text.short_time(Voice(Locale.DE), at)) == (
            "09:05 UTC",
            "09:05 Uhr UTC",
        )


class TestAnAmount:
    def test_english_writes_a_point_and_german_a_comma(self):
        assert (
            mail_text.amount(Voice(Locale.EN), 250, "EUR"),
            mail_text.amount(Voice(Locale.DE), 250, "EUR"),
        ) == (
            "2.50 EUR",
            "2,50 EUR",
        )

    def test_a_currency_without_decimals_writes_none(self):
        assert mail_text.amount(Voice(Locale.DE), 150, "JPY") == "150 JPY"

    def test_a_few_cents_keep_their_leading_zero(self):
        assert mail_text.amount(Voice(Locale.EN), 5, "EUR") == "0.05 EUR"


async def _words_written_in_code_are_refused_by_mypy(
    voice: Voice, config: mailer.MailConfig, db: Session, said: mail_text.Said, until: date
) -> None:
    """Never called. Each line sends a word the code wrote, and each `ignore` it carries
    is a mypy error, an unused one under `strict`, the day the types let that line through.
    """
    mailer.send(config, "Your loan", said)  # type: ignore[arg-type]
    await notifications.send_mail(db, said, f"{said} Thank you")  # type: ignore[arg-type]
    await notifications.send_telegram(db, "\n".join([said, "Overdue"]))  # type: ignore[arg-type]
    await notifications.page_admins(said, said + " Please check")  # type: ignore[arg-type]
    mails: list[patron_access.MailParts] = []
    mails.append((config, said, said.replace("Hello", "Hi")))  # type: ignore[arg-type]
    mail_text.say(voice, "fileLoan.body", until=f"{until:%d %B %Y}")  # type: ignore[arg-type]
    mail_text.say(voice, "fileLoan.body", link="https://library.example/book/1")  # type: ignore[arg-type]
