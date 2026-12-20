"""Tests for patron_import.py: what a librarian importing another system's
patrons observes. A file imports its patrons; a row with a duplicate card or
one the form would refuse is reported by its row while the rest imports; a
file that cannot be read stores nothing."""

from dataclasses import replace
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import event, select

import circulation
import fees
import patron_import
import settings_store
from enums import PrintRole, SettingKey, StaffAction
from models import (
    FeeRule,
    Patron,
    PatronCategory,
    PrintJob,
    PrintJobItem,
    StaffActionEntry,
    WithdrawnCardNumber,
)

AT = datetime(2026, 12, 19, 9, 0, tzinfo=UTC).replace(tzinfo=None)

KOHA = (
    "cardnumber,surname,firstname,email,phone,address,streetnumber,zipcode,city,dateexpiry,branchcode\n"
    "K100,Roe,Sam,sam@example.org,0301234,Hauptstrasse,5,10115,Berlin,2027-06-30,MAIN\n"
    "K101,Doe,Jane,,,,,,,,MAIN\n"
)


def _import(
    db, admin, text: str, categories: dict[str, int] | None = None, encoding: str = "utf-8"
) -> patron_import.Imported:
    return patron_import.import_patrons(db, text.encode(encoding), admin["user"]["id"], AT, categories or {})


def _patrons(db) -> dict[str, Patron]:
    return {patron.card_number: patron for patron in db.scalars(select(Patron))}


def _register(db, card_number: str, surname: str = "Kept", **fields) -> None:
    db.add(Patron(card_number=card_number, surname=surname, **fields))
    db.commit()


class TestAFileImportsItsPatrons:
    def test_a_koha_export_imports_each_patron_with_card_name_contact_and_expiry(self, db, admin):
        report = _import(db, admin, KOHA)

        assert report.imported == 2
        roe = _patrons(db)["K100"]
        contact = (roe.surname, roe.given_names, roe.email, roe.phone)
        assert contact == ("Roe", "Sam", "sam@example.org", "0301234")
        address = (roe.street, roe.house_number, roe.postcode, roe.city)
        assert address == ("Hauptstrasse", "5", "10115", "Berlin")
        assert roe.expires_on == date(2027, 6, 30)
        assert _patrons(db)["K101"].email is None

    def test_a_column_no_field_reads_is_reported_as_ignored(self, db, admin):
        assert _import(db, admin, KOHA).ignored_columns == ["branchcode"]

    def test_each_patron_is_logged_as_registered_by_the_importing_admin(self, db, admin):
        _import(db, admin, KOHA)

        created = StaffActionEntry.action == StaffAction.PATRON_CREATED
        logged = db.scalars(select(StaffActionEntry).where(created))
        assert {(entry.patron_id, entry.by_user_id) for entry in logged} == {
            (patron.id, admin["user"]["id"]) for patron in _patrons(db).values()
        }

    def test_a_semicolon_separated_cp1252_file_keeps_its_accents(self, db, admin):
        _import(db, admin, "surname;given names;card number\nMüller;Jürgen;M1\n", encoding="cp1252")

        assert _patrons(db)["M1"].surname == "Müller"

    def test_a_card_number_is_stored_upper_cased_as_the_form_stores_it(self, db, admin):
        _import(db, admin, "surname,card number\nRoe, k7 \n")

        assert list(_patrons(db)) == ["K7"]


class TestARowWithoutACardIsIssuedOne:
    def test_the_patron_is_issued_a_card_number_and_counted(self, db, admin):
        report = _import(db, admin, "surname,given names\nRoe,Sam\n")

        assert report.cards_issued == 1
        assert [patron.surname for patron in _patrons(db).values()] == ["Roe"]

    def test_the_issued_cards_are_queued_together_while_the_switch_is_on(self, db, admin):
        settings_store.set_value(db, SettingKey.PRINT_CARD_AT_ISSUE, "true")

        _import(db, admin, "surname,card number\nRoe,\nDoe,D1\nPoe,\n")

        queued = db.execute(
            select(PrintJobItem.job_id, PrintJobItem.patron_id)
            .join(PrintJob, PrintJob.id == PrintJobItem.job_id)
            .where(PrintJob.role == PrintRole.LIBRARY_CARD.value)
        ).all()
        issued = {patron.id for patron in _patrons(db).values() if patron.surname in ("Roe", "Poe")}
        assert {patron_id for _, patron_id in queued} == issued
        assert len({job_id for job_id, _ in queued}) == 1

    def test_with_the_switch_off_no_card_is_queued(self, db, admin):
        _import(db, admin, "surname\nRoe\n")

        assert db.scalars(select(PrintJob)).all() == []


class TestADuplicateIsRefusedAndTheRestImports:
    def test_a_card_another_patron_carries_refuses_that_row_alone(self, db, admin):
        _register(db, "K100")

        report = _import(db, admin, KOHA)

        assert [(refused.row, refused.reason, refused.card_number) for refused in report.refused] == [
            (2, "taken", "K100")
        ]
        assert report.imported == 1
        assert _patrons(db)["K100"].surname == "Kept"
        assert "K101" in _patrons(db)

    def test_importing_the_same_file_twice_adds_no_row_carrying_a_card_the_second_time(self, db, admin):
        _import(db, admin, KOHA)

        second = _import(db, admin, KOHA)

        assert (second.imported, [refused.reason for refused in second.refused]) == (0, ["taken", "taken"])
        assert len(_patrons(db)) == 2

    def test_a_row_with_no_card_sent_twice_imports_twice_and_is_listed_the_second_time(self, db, admin):
        """Each run issues the row a fresh card, so no card refuses the repeat;
        the name lists it as a possible duplicate for the librarian to check."""
        _import(db, admin, "surname,given names\nRoe,Sam\n")

        second = _import(db, admin, "surname,given names\nRoe,Sam\n")

        assert (second.imported, second.refused, second.possible_duplicates) == (1, [], [2])
        assert [patron.surname for patron in _patrons(db).values()] == ["Roe", "Roe"]

    def test_a_card_repeated_in_the_file_imports_the_first_row_and_refuses_the_next(self, db, admin):
        report = _import(db, admin, "surname,card number\nRoe,R1\nDoe,r1\n")

        assert [(refused.row, refused.reason) for refused in report.refused] == [(3, "repeated")]
        assert _patrons(db)["R1"].surname == "Roe"

    def test_a_withdrawn_card_is_refused(self, db, admin):
        db.add(WithdrawnCardNumber(number="W1", withdrawn_at=AT))
        db.commit()

        report = _import(db, admin, "surname,card number\nRoe,W1\n")

        assert [refused.reason for refused in report.refused] == ["withdrawn"]
        assert _patrons(db) == {}

    def test_a_card_shaped_like_an_isbn_is_refused(self, db, admin):
        report = _import(db, admin, "surname,card number\nRoe,9780306406157\n")

        assert [refused.reason for refused in report.refused] == ["copy_shaped"]

    def test_a_row_the_form_would_refuse_is_reported_with_its_fields(self, db, admin):
        text = "surname,email,card number\n,x@example.org,A1\nRoe,not an address,A2\nDoe,,A3\n"
        report = _import(db, admin, text)

        assert [(refused.row, refused.reason, refused.fields) for refused in report.refused] == [
            (2, "invalid", ("surname",)),
            (3, "invalid", ("email",)),
        ]
        assert list(_patrons(db)) == ["A3"]

    def test_a_row_after_a_blank_line_is_reported_by_its_spreadsheet_row(self, db, admin):
        report = _import(db, admin, "surname,card number\nRoe,B1\n\n,B2\n")

        assert [(refused.row, refused.reason) for refused in report.refused] == [(4, "invalid")]

    def test_a_possible_duplicate_imports_and_is_listed_by_row(self, db, admin):
        _register(db, "OLD", surname="Müller", given_names="Ann")
        _register(db, "OLD2", surname="Other", email="Home@Example.org")

        report = _import(
            db,
            admin,
            "surname,given names,email,card number\n"
            "Muller,Ann,,N1\nRoe,Sam,home@example.org,N2\nPoe,Al,,N3\n",
        )

        assert report.imported == 3
        assert report.possible_duplicates == [2, 3]


def _category(db, name: str, retired: bool = False) -> int:
    category = PatronCategory(name=name, created_at=AT, retired_at=AT if retired else None)
    db.add(category)
    db.commit()
    return category.id


class TestTheLibrarianMapsEachCategoryCode:
    """Q417: the preview lists each code, the librarian maps it, and the import
    applies that mapping and nothing else."""

    @pytest.fixture(autouse=True)
    def library(self, db) -> None:
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")

    def test_the_preview_lists_each_code_once_with_its_rows_and_the_category_it_names(self, db):
        child = _category(db, "Straße Kinder")
        _category(db, "PT", retired=True)
        text = "surname,categorycode\nRoe,PT\nDoe,STRASSE KINDER\nPoe,PT\nLoe,\n"

        found = patron_import.preview(db, text.encode())

        assert found.rows == 4
        assert [(each.category_code, each.rows, each.named_category_id) for each in found.codes] == [
            ("PT", 2, None),
            ("STRASSE KINDER", 1, child),
        ]
        assert _patrons(db) == {}

    def test_the_preview_reads_the_categories_once_however_many_codes_the_file_carries(self, db):
        _category(db, "C1")

        def statements(text: str) -> list[str]:
            seen: list[str] = []

            def record(conn, cursor, statement, *rest):
                seen.append(statement)

            engine = db.get_bind()
            event.listen(engine, "before_cursor_execute", record)
            try:
                patron_import.preview(db, text.encode())
            finally:
                event.remove(engine, "before_cursor_execute", record)
            return seen

        six_codes = "surname,categorycode\n" + "".join(f"Roe,C{n}\n" for n in range(6))
        assert len(statements(six_codes)) == len(statements("surname,categorycode\nRoe,C1\n"))

    def test_the_preview_refuses_a_file_the_import_would_refuse_whole(self, db):
        with pytest.raises(patron_import.UnreadableFile) as refused:
            patron_import.preview(db, b"card number,categorycode\nK1,PT\n")

        assert refused.value.code == "no_surname"

    def test_a_mapped_code_lands_its_category_with_its_fee_and_loan_terms(self, db, admin):
        child = _category(db, "Kinder")
        db.add(FeeRule(category_id=child, amount_minor=None, created_at=AT))
        circulation.set_rule(db, replace(circulation.DEFAULT_RULE, loan_period_days=7), child)
        db.commit()

        report = _import(db, admin, "cardnumber,surname,categorycode\nK1,Roe,J\n", {"J": child})

        roe = _patrons(db)["K1"]
        assert (report.imported, roe.category_id) == (1, child)
        charged = fees.terms_for(fees.current_rules(db), roe.fee_exempt, roe.category_id, None)
        assert charged is not None
        assert (charged.category_id, charged.amount_minor) == (child, None)
        assert circulation.terms_for(db, roe.category_id).loan_period_days == 7

    def test_an_unmapped_code_refuses_its_rows_quoting_it_even_where_a_category_carries_its_name(
        self, db, admin
    ):
        child = _category(db, "J")
        _category(db, "PT")

        report = _import(db, admin, "cardnumber,surname,categorycode\nK1,Roe,PT\nK2,Doe,J\n", {"J": child})

        listed = [(each.row, each.reason, each.card_number, each.category_code) for each in report.refused]
        assert listed == [(2, "unmapped_category", "K1", "PT")]
        assert {card: patron.category_id for card, patron in _patrons(db).items()} == {"K2": child}

    def test_a_blank_code_imports_the_patron_with_no_category(self, db, admin):
        child = _category(db, "J")

        report = _import(db, admin, "cardnumber,surname,categorycode\nK1,Roe,\n", {"J": child})

        assert (report.imported, _patrons(db)["K1"].category_id) == (1, None)

    def test_a_code_padded_with_an_invisible_character_is_the_code_it_shows(self, db, admin):
        child = _category(db, "J")

        _import(db, admin, "cardnumber;surname;categorycode\nK1;Roe;J\u200b\x1a\n", {"J": child})

        assert _patrons(db)["K1"].category_id == child

    @pytest.mark.parametrize("retired", [True, False], ids=["retired", "unknown"])
    def test_a_mapping_to_a_retired_or_unknown_category_is_refused_and_stores_nothing(
        self, db, admin, retired
    ):
        category_id = _category(db, "OLD", retired=True) if retired else 999

        with pytest.raises(patron_import.CategoryRefused):
            _import(db, admin, "cardnumber,surname,categorycode\nK1,Roe,PT\n", {"PT": category_id})

        assert _patrons(db) == {}

    def test_outside_library_mode_the_column_is_not_read_and_listed_as_such(self, db, admin):
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")

        report = _import(db, admin, "cardnumber,surname,categorycode\nK1,Roe,PT\n")

        assert (report.imported, report.ignored_columns) == (1, ["categorycode"])
        assert _patrons(db)["K1"].category_id is None
        assert patron_import.preview(db, b"surname,categorycode\nRoe,PT\n").codes == []


class TestAFileThatCannotBeImportedStoresNothing:
    def test_a_file_with_no_surname_column_is_refused_whole(self, db, admin):
        with pytest.raises(patron_import.UnreadableFile) as refused:
            _import(db, admin, "card number,given names\nK1,Sam\n")

        assert refused.value.code == "no_surname"
        assert _patrons(db) == {}

    def test_a_file_past_the_row_bound_is_refused_whole(self, db, admin, monkeypatch):
        monkeypatch.setattr(patron_import, "MAX_ROWS", 2)

        with pytest.raises(patron_import.UnreadableFile) as refused:
            _import(db, admin, "surname\nRoe\nDoe\nPoe\n")

        assert refused.value.code == "too_many_rows"
        assert _patrons(db) == {}

    def test_a_file_at_the_row_bound_imports_every_row(self, db, admin, monkeypatch):
        monkeypatch.setattr(patron_import, "MAX_ROWS", 2)

        assert _import(db, admin, "surname\nRoe\nDoe\n").imported == 2

    def test_a_header_past_the_csv_field_bound_is_refused_as_no_table(self, db, admin):
        with pytest.raises(patron_import.UnreadableFile) as refused:
            _import(db, admin, '"' + "a" * 200_000 + '"\nRoe\n')

        assert refused.value.code == "no_table"
