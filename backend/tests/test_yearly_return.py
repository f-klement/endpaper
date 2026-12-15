"""Tests for backend/yearly_return.py: the DBS and ISO 2789 returns (ticket 907).

The stock is arranged as December snapshot rows directly, as `snapshots`
writes them, so what is pinned is how a return sorts and marks them.
"""

from datetime import datetime, timedelta

import pytest

import settings_store
import snapshots
import tallies
import yearly_return
from enums import (
    BookFormat,
    DbsCategory,
    OwnershipStatus,
    ReturnMark,
    ReturnSheet,
    ReturnUnit,
    ReturnWhy,
    SettingKey,
)
from models import Book, Collection, Loan, Patron, SnapshotMonth, StockMonth, TallyMonth, User

#: A day after 2026 ended, in any zone.
AFTER = datetime(2027, 1, 5, 12, 0)

#: The ISO 2789 core sheet's keys, written out apart from `yearly_return.PUBLISHED`
#: so that widening it is red here: what the public page may carry.
ISO_CORE = frozenset(
    {"loans", "renewals", "active_users", "visits", "in_house_use", "additions", "withdrawals", "stock"}
)


@pytest.fixture
def admin(db) -> User:
    user = User(username="admin", password_hash="x", is_admin=True)
    db.add(user)
    db.commit()
    return user


def _collection(db, name: str) -> Collection:
    shelf = Collection(name=name, name_folded=name.casefold(), access="open")
    db.add(shelf)
    db.commit()
    return shelf


def _december(db, *cells: tuple[int, str, str, int]) -> None:
    """A December 2026 snapshot: each cell owned, and their sum held."""
    db.add(SnapshotMonth(year=2026, month=12, taken_at=datetime(2027, 1, 1), reconstructed=False))
    common = {"year": 2026, "month": 12, "restricted": False, "condition": "", "currency": ""}
    for collection_id, kind, location, copies in cells:
        db.add(
            StockMonth(
                cut="cell",
                collection_id=collection_id,
                format=kind,
                location_key=location,
                ownership="owned",
                copies=copies,
                **common,
            )
        )
    held = sum(cell[3] for cell in cells)
    db.add(
        StockMonth(
            cut="held", collection_id=0, format="", location_key="", ownership="", copies=held, **common
        )
    )
    db.commit()


def _lines(db) -> dict[str, yearly_return.Line]:
    return _by_key(yearly_return.read(db, 2026, AFTER))


def _by_key(found: yearly_return.Return) -> dict[str, yearly_return.Line]:
    return {line.position.key: line for line in found.lines}


def _issued(collection_id: int, value: int) -> TallyMonth:
    """A month row of 2026: `value` print issues from `collection_id`, as `tallies` files it."""
    return TallyMonth(
        year=2026,
        month=6,
        measure=tallies.Measure.ISSUED,
        restricted=False,
        collection_id=collection_id,
        format="",
        patron_category_id=0,
        borrower_kind="",
        door="desk",
        station_id=0,
        detail="",
        currency="",
        value=value,
        amount_minor=0,
    )


def _line(key: str, source: yearly_return.Source) -> yearly_return.Position:
    return yearly_return.Position(key, ReturnSheet.DBS, "I", key, ReturnUnit.COUNT, source)


_HAND = yearly_return.Unavailable(ReturnWhy.BY_HAND)


def _enter(db, admin: User, values: dict[str, int]) -> None:
    for key, value in values.items():
        yearly_return.enter(db, 2026, key, value, admin.id, AFTER)
    db.commit()


class TestThePositions:
    def test_a_sum_reaching_itself_through_another_is_refused(self):
        looped = (_line("a", yearly_return.Summed(("b",))), _line("b", yearly_return.Summed(("a",))))

        assert yearly_return.unfinished(looped) == ["a: sums itself", "b: sums itself"]

    def test_a_line_computing_no_figure_is_refused(self):
        line = _line("x", yearly_return.Computed("nothing"))

        assert yearly_return.unfinished((line,)) == ["x: computes no figure 'nothing'"]

    def test_a_difference_naming_no_position_is_refused(self):
        line = _line("x", yearly_return.Summed(("x1",), less=("x2",)))

        assert yearly_return.unfinished((line, _line("x1", _HAND))) == ["x: sums no position 'x2'"]

    def test_every_shipped_edition_is_accepted(self):
        assert [yearly_return.unfinished(entry.positions) for entry in yearly_return.EDITIONS] == [
            [] for _ in yearly_return.EDITIONS
        ]


class TestTheEditions:
    @pytest.mark.parametrize("year", [2024, 2025, 2026])
    def test_a_year_files_the_2025_form_since_no_earlier_one_is_kept(self, year):
        assert yearly_return.edition(year).first_year == 2025

    def test_a_year_files_the_latest_edition_begun_by_then_and_never_a_later_one(self, monkeypatch):
        first = yearly_return.EDITIONS[0]
        later = yearly_return.Edition(2030, first.positions)
        monkeypatch.setattr(yearly_return, "EDITIONS", (first, later))

        assert [yearly_return.edition(year).first_year for year in (2024, 2029, 2030)] == [2025, 2025, 2030]

    def test_the_return_names_the_edition_it_files(self, db):
        assert yearly_return.read(db, 2026, AFTER).edition == 2025

    @pytest.mark.parametrize("key", ["9", "11", "12.1", "20", "30a", "37", "84"])
    def test_a_line_the_2025_form_dropped_takes_no_value(self, db, admin, key):
        with pytest.raises(yearly_return.NotEnterable):
            yearly_return.enter(db, 2026, key, 1, admin.id, AFTER)


class TestTheStock:
    def test_no_december_snapshot_leaves_the_stock_lines_unavailable(self, db):
        stock = _lines(db)["17"]

        assert (stock.mark, stock.value, stock.why) == (ReturnMark.NOT_AVAILABLE, None, ReturnWhy.NO_YEAR_END)

    def test_print_is_sorted_by_category_and_non_print_by_format(self, db):
        young = _collection(db, "Young")
        yearly_return.map_collection(db, young.id, DbsCategory.CHILDREN, 1)
        _december(db, (young.id, "", "shelf a", 5), (young.id, BookFormat.AUDIOBOOK, "shelf a", 2))

        lines = _lines(db)

        assert [lines[key].value for key in ("13", "15", "18", "24", "28")] == [7, 7, 5, 5, 2]
        assert lines["24"].complete

    def test_a_collection_marked_not_for_children_adds_none_and_leaves_the_line_whole(self, db):
        loose = _collection(db, "Loose")
        yearly_return.map_collection(db, loose.id, None, 1)
        _december(db, (loose.id, "", "shelf a", 3))

        found = yearly_return.read(db, 2026, AFTER)
        lines = _by_key(found)

        assert (lines["18"].value, lines["24"].value, lines["24"].complete) == (3, 0, True)
        assert found.unmarked == ()

    def test_a_collection_nobody_has_marked_leaves_the_childrens_stock_partial_and_is_named(self, db):
        loose = _collection(db, "Loose")
        _december(db, (loose.id, "", "shelf a", 3))

        found = yearly_return.read(db, 2026, AFTER)
        lines = _by_key(found)

        assert (lines["18"].complete, lines["24"].value, lines["24"].complete) == (True, 0, False)
        assert found.unmarked == (loose.id,)

    def test_a_loan_from_a_collection_nobody_has_marked_leaves_the_childrens_loans_partial(self, db):
        settings_store.set_value(db, SettingKey.STATISTICS_EPOCH, datetime(2025, 1, 1).isoformat())
        loose = _collection(db, "Loose")
        db.add(_issued(loose.id, 4))
        db.commit()
        before = yearly_return.read(db, 2026, AFTER)
        yearly_return.map_collection(db, loose.id, None, 1)
        db.commit()

        after = yearly_return.read(db, 2026, AFTER)

        assert (before.unmarked, after.unmarked) == ((loose.id,), ())
        assert [_by_key(found)["25"].complete for found in (before, after)] == [False, True]
        assert _by_key(before)["19"].complete

    @pytest.mark.parametrize("kind", [BookFormat.EBOOK, BookFormat.AUDIOBOOK])
    def test_non_print_in_a_collection_nobody_has_marked_leaves_the_childrens_line_whole(self, db, kind):
        loose = _collection(db, "Loose")
        _december(db, (loose.id, kind, "shelf a", 3))

        found = yearly_return.read(db, 2026, AFTER)

        assert (_by_key(found)["24"].complete, found.unmarked) == (True, ())

    def test_copies_filed_in_no_collection_leave_the_childrens_line_whole(self, db):
        _december(db, (snapshots.NONE_ID, "", "shelf a", 3))

        found = yearly_return.read(db, 2026, AFTER)

        assert (_by_key(found)["24"].complete, found.unmarked) == (True, ())

    def test_closed_stacks_count_apart_from_the_open_shelves_and_both_make_the_stock(self, db):
        shelf = _collection(db, "Main")
        yearly_return.mark_closed(db, "  Cellar ", True, 1)
        _december(db, (shelf.id, "", "cellar", 4), (shelf.id, "", "shelf a", 6))

        lines = _lines(db)

        assert [lines[key].value for key in ("13", "15", "17", "18")] == [10, 6, 4, 6]


class TestTheSums:
    def test_running_costs_are_acquisitions_staff_and_other_costs(self, db, admin):
        _enter(db, admin, {"50": 10, "50.1": 7, "51": 100, "52": 50})

        running = _lines(db)["49"]

        assert (running.value, running.complete, running.position.unit) == (160, True, ReturnUnit.MONEY)

    def test_third_party_funds_are_the_six_sources(self, db, admin):
        _enter(db, admin, {key: int(key) - 56 for key in ("57", "58", "59", "60", "61", "62")})

        assert (_lines(db)["56"].value, _lines(db)["56"].complete) == (21, True)

    def test_the_bodys_own_funds_are_the_total_less_third_party_funds_and_own_income(self, db, admin):
        _enter(db, admin, {"50": 900, "51": 0, "52": 0, "53": 100, "57": 200, "63": 50})
        _enter(db, admin, dict.fromkeys(("58", "59", "60", "61", "62"), 0))

        assert _lines(db)["55"].value == 750

    def test_own_funds_below_nothing_read_zero_and_partial(self, db, admin):
        _enter(db, admin, {"50": 10, "51": 0, "52": 0, "53": 0, "63": 50})

        own = _lines(db)["55"]

        assert (own.value, own.complete) == (0, False)

    def test_staff_capacity_sums_the_grades_in_full_time_equivalents(self, db, admin):
        _enter(db, admin, {"69": 250, "70": 100, "72": 50, "74": 25})

        lines = _lines(db)

        assert lines["68"].value == 425
        assert {lines[key].position.unit for key in ("68", "74", "76")} == {ReturnUnit.FTE}

    def test_events_are_the_five_kinds(self, db, admin):
        _enter(db, admin, {"95": 1, "96": 2, "97": 3, "98": 4, "99": 5, "94.2": 9})

        assert _lines(db)["94"].value == 15


class TestHandEntry:
    def test_an_entered_value_stands_over_the_computed_one_and_both_show(self, db, admin):
        yearly_return.enter(db, 2026, "36", 12, admin.id, AFTER)
        db.commit()

        line = _lines(db)["36"]

        assert (line.mark, line.value, line.computed, line.entered) == (ReturnMark.ENTERED, 12, 0, 12)

    def test_forgetting_an_entry_lets_the_computed_value_stand_again(self, db, admin):
        yearly_return.enter(db, 2026, "36", 12, admin.id, AFTER)
        yearly_return.forget(db, 2026, "36", admin.id)
        db.commit()

        assert _lines(db)["36"].mark is ReturnMark.COMPUTED

    def test_total_loans_add_the_e_loans_once_typed_in(self, db, admin):
        before = _lines(db)["14"]
        yearly_return.enter(db, 2026, "35", 40, admin.id, AFTER)
        db.commit()
        after = _lines(db)["14"]

        assert (before.value, before.complete, after.value) == (0, False, 40)

    def test_an_iso_line_repeats_its_dbs_line_and_takes_no_entry(self, db, admin):
        yearly_return.enter(db, 2026, "36", 9, admin.id, AFTER)
        db.commit()

        assert _lines(db)["additions"].value == 9
        with pytest.raises(yearly_return.NotEnterable):
            yearly_return.enter(db, 2026, "additions", 1, admin.id, AFTER)

    def test_two_on_a_yes_or_no_line_is_refused(self, db, admin):
        with pytest.raises(yearly_return.OutOfRange):
            yearly_return.enter(db, 2026, "7.2", 2, admin.id, AFTER)

    def test_a_key_no_line_has_is_refused(self, db, admin):
        with pytest.raises(yearly_return.NotEnterable):
            yearly_return.forget(db, 2026, "999", admin.id)


class TestTheMappings:
    def test_a_collection_marked_under_no_category_is_listed_apart_from_one_never_marked(self, db, admin):
        answered = _collection(db, "Answered")
        _collection(db, "Asked never")
        yearly_return.map_collection(db, answered.id, None, admin.id)
        db.commit()

        collections = yearly_return.mappings(db, admin.id).collections
        listed = [(shelf.name, shelf.category, shelf.marked) for shelf in collections]

        assert sorted(listed) == [("Answered", None, True), ("Asked never", None, False)]

    def test_mapping_no_such_collection_is_refused(self, db):
        with pytest.raises(LookupError, match="404"):
            yearly_return.map_collection(db, 404, DbsCategory.FICTION, 1)

    def test_a_location_of_only_spaces_is_refused(self, db):
        with pytest.raises(ValueError, match="A location is named"):
            yearly_return.mark_closed(db, "   ", True, 1)

    def test_a_closed_location_no_copy_stands_at_is_still_listed(self, db, admin):
        yearly_return.mark_closed(db, "Cellar", True, 1)
        db.commit()

        assert yearly_return.mappings(db, admin.id).places == (yearly_return.Place("cellar", 0, True),)

    def test_a_location_counts_the_owned_copies_on_it_as_the_stock_lines_do(self, db, admin):
        for ownership in (OwnershipStatus.OWNED, OwnershipStatus.WITHDRAWN):
            db.add(Book(added_by_user_id=admin.id, title="A copy", location="Shelf A", ownership=ownership))
        db.commit()

        assert yearly_return.mappings(db, admin.id).places == (yearly_return.Place("shelf a", 1, False),)

    def test_a_shelf_of_only_another_members_private_copies_is_neither_listed_nor_mapped(self, db, admin):
        member = User(username="member", password_hash="x")
        db.add(member)
        db.flush()
        diaries = _collection(db, "Diaries")
        _collection(db, "Open")
        db.add(Book(added_by_user_id=member.id, title="A diary", collection_id=diaries.id, is_private=True))
        db.commit()

        listed = [shelf.name for shelf in yearly_return.mappings(db, admin.id).collections]
        with pytest.raises(LookupError, match=f"^{diaries.id}$"):
            yearly_return.map_collection(db, diaries.id, DbsCategory.CHILDREN, admin.id)
        assert listed == ["Open"]


class TestPublishing:
    """What "the library in numbers" may read (ticket 930): ended years, and their ISO 2789 lines alone."""

    def test_the_closed_years_run_from_the_counting_epoch_to_last_year_newest_first(self, db):
        settings_store.set_value(db, SettingKey.STATISTICS_EPOCH, datetime(2024, 3, 1).isoformat())

        assert yearly_return.closed_years(db, AFTER) == (2026, 2025, 2024)

    def test_the_year_in_progress_is_not_closed(self, db):
        settings_store.set_value(db, SettingKey.STATISTICS_EPOCH, datetime(2026, 3, 1).isoformat())

        assert yearly_return.closed_years(db, datetime(2026, 12, 30)) == ()
        assert yearly_return.published(db, 2026, datetime(2026, 12, 30)) is None

    def test_a_year_typed_in_before_the_epoch_is_closed_too(self, db, admin):
        settings_store.set_value(db, SettingKey.STATISTICS_EPOCH, datetime(2026, 3, 1).isoformat())
        yearly_return.enter(db, 2024, "12", 300, admin.id, AFTER)
        db.commit()

        assert yearly_return.closed_years(db, AFTER) == (2026, 2025, 2024)

    def test_nothing_counted_and_nothing_typed_closes_no_year(self, db):
        assert yearly_return.closed_years(db, AFTER) == ()

    def test_a_published_year_carries_its_iso_lines_and_no_money_or_dbs_line(self, db, admin):
        settings_store.set_value(db, SettingKey.STATISTICS_EPOCH, datetime(2026, 1, 1).isoformat())
        _enter(db, admin, {"36": 9, "51": 50_000, "4": 2})

        lines = {line.key: line.value for line in yearly_return.published(db, 2026, AFTER) or ()}

        assert lines["additions"] == 9
        assert set(lines) <= ISO_CORE

    def test_the_year_ends_in_the_library_zone_not_in_utc(self, db):
        """31 December 11:30 UTC is New Year's Day in Auckland: 2026 has ended there."""
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "Pacific/Auckland")
        settings_store.set_value(db, SettingKey.STATISTICS_EPOCH, datetime(2026, 3, 1).isoformat())

        assert yearly_return.closed_years(db, datetime(2026, 12, 31, 11, 30)) == (2026,)

    @pytest.mark.parametrize("users", [1, 4])
    def test_too_few_active_users_read_fewer_than_the_smallest_group(self, db, admin, users):
        """One active user beside twelve loans would say who borrowed them all."""
        settings_store.set_value(db, SettingKey.STATISTICS_EPOCH, datetime(2026, 1, 1).isoformat())
        _enter(db, admin, {"active_users": users})

        lines = {line.key: line for line in yearly_return.published(db, 2026, AFTER) or ()}

        assert (lines["active_users"].value, lines["active_users"].fewer_than) == (0, 5)

    def test_enough_active_users_are_published_whole(self, db, admin):
        settings_store.set_value(db, SettingKey.STATISTICS_EPOCH, datetime(2026, 1, 1).isoformat())
        _enter(db, admin, {"active_users": 5})

        lines = {line.key: line for line in yearly_return.published(db, 2026, AFTER) or ()}

        assert (lines["active_users"].value, lines["active_users"].fewer_than) == (5, None)

    def test_too_few_active_users_counted_over_part_of_the_year_are_left_out(self, db, admin):
        """Counting began on 20 December and older loans are gone: one borrower
        is a floor, and "fewer than 5" would be false for a year that had fifty."""
        settings_store.set_value(db, SettingKey.STATISTICS_EPOCH, datetime(2026, 12, 20).isoformat())
        settings_store.set_value(db, SettingKey.LOAN_RETENTION, "30")
        book = Book(added_by_user_id=admin.id, title="A copy", ownership=OwnershipStatus.OWNED)
        patron = Patron(card_number="C1", surname="Lee")
        db.add_all([book, patron])
        db.flush()
        db.add(
            Loan(
                book_id=book.id,
                loaned_to_patron_id=patron.id,
                loaned_by_user_id=admin.id,
                loaned_at=datetime(2026, 12, 21),
            )
        )
        db.commit()

        keys = {line.key for line in yearly_return.published(db, 2026, AFTER) or ()}

        assert "active_users" not in keys
        assert "loans" in keys

    def test_a_closed_year_is_served_as_read_for_five_minutes(self, db, admin):
        settings_store.set_value(db, SettingKey.STATISTICS_EPOCH, datetime(2026, 1, 1).isoformat())
        _enter(db, admin, {"36": 9})
        yearly_return.published(db, 2026, AFTER)
        _enter(db, admin, {"36": 12})

        def additions(at: datetime) -> int:
            lines = {line.key: line.value for line in yearly_return.published(db, 2026, at) or ()}
            return lines["additions"]

        assert additions(AFTER + timedelta(seconds=299)) == 9
        assert additions(AFTER + timedelta(seconds=300)) == 12
