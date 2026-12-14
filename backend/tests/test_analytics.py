"""Tests for backend/analytics.py: the metric registry, the periods, the tabs, and each figure."""

import json
from collections.abc import Iterator
from dataclasses import replace
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import event

import analytics
import circulation
import fees
import settings_store
import tallies
from analytics import METRICS, Filter, Period, PeriodRefused
from authors import author_key
from enums import (
    AuthorityProvenance,
    AuthorityScheme,
    AuthoritySupplier,
    BookCondition,
    BookFormat,
    ClassificationScheme,
    FeePer,
    HeadingKind,
    HoldSource,
    LendingWillingness,
    OwnershipStatus,
    PaymentMethod,
    PickupSource,
    PickupState,
    RecordOrigin,
    ReplacementSource,
    RightsBasis,
    SettingKey,
    StationKind,
    StatisticsComparison,
    StatisticsMetric,
    StatisticsPeriod,
    StatisticsTab,
    Till,
    VisitSource,
)
from models import (
    AuthorIdentifier,
    Book,
    BorrowerYear,
    CirculationMonth,
    Classification,
    Collection,
    DigitalCopy,
    DigitalLoan,
    Fee,
    Harvest,
    Hold,
    HoursMonth,
    Loan,
    Patron,
    PatronCategory,
    PendingHeading,
    Pickup,
    Printer,
    Receipt,
    Refund,
    SearchTerm,
    Station,
    StockMonth,
    Stocktake,
    TallyDay,
    TallyHour,
    TallyMonth,
    User,
    VisitDay,
    VisitMonth,
)
from schemas.fees import FeeTermsIn

NOW = datetime(2026, 11, 30, 12, 0)
MONTH = Period(date(2026, 11, 1), date(2026, 12, 1))


@pytest.fixture
def lender(db) -> User:
    user = User(username="desk", password_hash="x")
    db.add(user)
    db.commit()
    return user


def _copy(db, lender, **fields) -> Book:
    if "instance" not in fields:
        fields.setdefault("title", "A copy")
    fields.setdefault("ownership", OwnershipStatus.OWNED)
    book = Book(added_by_user_id=lender.id, **fields)
    db.add(book)
    db.flush()
    return book


def _lend(
    db, book, lender, *, at: datetime, due: datetime | None = None, returned: datetime | None = None
) -> None:
    db.add(
        Loan(
            book_id=book.id,
            loaned_to_name="Kim",
            loaned_by_user_id=lender.id,
            loaned_at=at,
            due_at=due,
            returned_at=returned,
        )
    )
    db.flush()


def _restricted(db) -> Collection:
    archive = Collection(name="Archive", name_folded="archive", access="restricted")
    db.add(archive)
    db.flush()
    return archive


def _tile(db, metric: StatisticsMetric, *, admin: bool = True, comparison: Period | None = None):
    read = analytics.overview(db, MONTH, comparison, NOW, admin=admin)
    return next(tile for tile in read.tiles if tile.metric is metric)


class TestTheRegistry:
    def test_the_shipped_registry_is_finished(self):
        assert analytics.unfinished(METRICS, analytics._READERS) == set()

    def test_a_metric_without_a_source_is_unfinished(self):
        broken = dict(METRICS)
        broken[StatisticsMetric.ISSUES] = replace(METRICS[StatisticsMetric.ISSUES], sources=frozenset())
        assert analytics.unfinished(broken, analytics._READERS) == {"issues"}

    def test_a_metric_without_a_filter_is_unfinished(self):
        broken = dict(METRICS)
        broken[StatisticsMetric.ISSUES] = replace(METRICS[StatisticsMetric.ISSUES], filters=frozenset())
        assert analytics.unfinished(broken, analytics._READERS) == {"issues"}

    def test_a_key_with_no_reader_is_unfinished(self):
        readers: dict[StatisticsMetric, object] = {
            key: value for key, value in analytics._READERS.items() if key is not StatisticsMetric.ISSUES
        }
        assert analytics.unfinished(METRICS, readers) == {"issues"}

    def test_an_item_free_metric_split_by_patron_is_unfinished(self):
        broken = dict(METRICS)
        issues = METRICS[StatisticsMetric.ISSUES]
        split = analytics._narrowed_by(issues) | {Filter.PATRON_CATEGORY}
        broken[StatisticsMetric.ISSUES] = replace(issues, filters=split)
        assert analytics.unfinished(broken, analytics._READERS) == {"issues"}

    def test_a_patron_metric_may_be_split_by_patron(self):
        assert Filter.PATRON_CATEGORY in analytics._narrowed_by(METRICS[StatisticsMetric.VALID_CARDS])

    def test_two_metrics_sharing_a_code_are_both_unfinished(self):
        broken = dict(METRICS)
        broken[StatisticsMetric.ISSUES] = replace(METRICS[StatisticsMetric.ISSUES], code="COL1")
        assert analytics.unfinished(broken, analytics._READERS) == {"issues", "copies_held"}

    def test_a_member_may_not_read_a_figure_from_patron_data(self):
        assert not analytics.readable_by(StatisticsMetric.VALID_CARDS, admin=False)

    def test_a_member_may_read_an_item_free_figure(self):
        assert analytics.readable_by(StatisticsMetric.ISSUES, admin=False)


class TestPeriods:
    @pytest.mark.parametrize(
        ("kind", "start", "end"),
        [
            (StatisticsPeriod.DAY, date(2026, 11, 18), date(2026, 11, 19)),
            (StatisticsPeriod.WEEK, date(2026, 11, 16), date(2026, 11, 23)),
            (StatisticsPeriod.MONTH, date(2026, 11, 1), date(2026, 12, 1)),
            (StatisticsPeriod.QUARTER, date(2026, 10, 1), date(2027, 1, 1)),
            (StatisticsPeriod.YEAR, date(2026, 1, 1), date(2027, 1, 1)),
        ],
    )
    def test_a_calendar_period_is_the_span_holding_the_day(self, kind, start, end):
        assert analytics.period(kind, date(2026, 11, 18), None, None) == Period(start, end)

    def test_a_custom_period_includes_its_last_day(self):
        chosen = analytics.period(StatisticsPeriod.CUSTOM, NOW.date(), date(2026, 3, 1), date(2026, 3, 9))
        assert chosen == Period(date(2026, 3, 1), date(2026, 3, 10))

    def test_a_custom_period_running_backwards_is_refused(self):
        with pytest.raises(PeriodRefused):
            analytics.period(StatisticsPeriod.CUSTOM, NOW.date(), date(2026, 3, 9), date(2026, 3, 1))

    def test_a_custom_period_past_the_budget_is_refused(self):
        start = date(2000, 1, 1)
        last = start + timedelta(days=analytics.CUSTOM_DAYS_MAX)
        with pytest.raises(PeriodRefused):
            analytics.period(StatisticsPeriod.CUSTOM, NOW.date(), start, last)

    def test_a_day_past_the_last_year_is_refused_rather_than_overflowing(self):
        with pytest.raises(PeriodRefused):
            analytics.period(StatisticsPeriod.YEAR, date(9999, 12, 31), None, None)

    def test_the_previous_month_is_the_calendar_month_before(self):
        march = Period(date(2026, 3, 1), date(2026, 4, 1))
        beside = analytics.compared_with(StatisticsPeriod.MONTH, march, StatisticsComparison.PREVIOUS)
        assert beside == Period(date(2026, 2, 1), date(2026, 3, 1))

    def test_the_previous_custom_period_is_as_long_and_just_before(self):
        chosen = Period(date(2026, 3, 1), date(2026, 3, 11))
        beside = analytics.compared_with(StatisticsPeriod.CUSTOM, chosen, StatisticsComparison.PREVIOUS)
        assert beside == Period(date(2026, 2, 19), date(2026, 3, 1))

    def test_the_same_week_last_year_starts_on_a_monday(self):
        week = analytics.period(StatisticsPeriod.WEEK, date(2026, 11, 18), None, None)
        beside = analytics.compared_with(StatisticsPeriod.WEEK, week, StatisticsComparison.LAST_YEAR)
        assert beside is not None
        assert beside.start.weekday() == 0

    def test_the_same_day_last_year_of_a_leap_day_is_the_28th(self):
        leap = Period(date(2028, 2, 29), date(2028, 3, 1))
        beside = analytics.compared_with(StatisticsPeriod.DAY, leap, StatisticsComparison.LAST_YEAR)
        assert beside == Period(date(2027, 2, 28), date(2027, 3, 1))

    def test_no_comparison_is_none(self):
        assert analytics.compared_with(StatisticsPeriod.MONTH, MONTH, StatisticsComparison.NONE) is None

    def test_a_period_starts_at_midnight_in_the_librarys_zone(self, db):
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "Europe/Berlin")
        assert analytics._instant(db, date(2026, 7, 1)) == datetime(2026, 6, 30, 22, 0)


class TestTheFigures:
    def test_stock_counts_owned_copies_and_not_wanted_ones(self, db, lender):
        _copy(db, lender)
        _copy(db, lender, ownership=OwnershipStatus.NOT_OWNED)
        db.commit()
        assert _tile(db, StatisticsMetric.COPIES_HELD).reading.value == 1

    def test_stock_leaves_a_members_private_book_out(self, db, lender):
        _copy(db, lender, is_private=True)
        db.commit()
        assert _tile(db, StatisticsMetric.COPIES_HELD).reading.value == 0

    def test_two_copies_of_one_title_are_one_title(self, db, lender):
        first = _copy(db, lender)
        _copy(db, lender, instance=first.instance)
        db.commit()
        assert _tile(db, StatisticsMetric.TITLES_HELD).reading.value == 1

    def test_an_issue_of_a_copy_trashed_since_still_counts(self, db, lender):
        book = _copy(db, lender)
        _lend(db, book, lender, at=datetime(2026, 11, 10))
        book.deleted_at = datetime(2026, 11, 20)
        db.commit()
        assert _tile(db, StatisticsMetric.ISSUES).reading.value == 1

    def test_an_issue_of_a_private_book_counts_nowhere(self, db, lender):
        book = _copy(db, lender, is_private=True)
        _lend(db, book, lender, at=datetime(2026, 11, 10))
        db.commit()
        assert _tile(db, StatisticsMetric.ISSUES).reading.value == 0

    def test_an_issue_outside_the_period_is_not_counted_and_is_compared(self, db, lender):
        book = _copy(db, lender)
        _lend(db, book, lender, at=datetime(2026, 10, 10))
        db.commit()
        october = Period(date(2026, 10, 1), date(2026, 11, 1))
        tile = _tile(db, StatisticsMetric.ISSUES, comparison=october)
        assert (tile.reading.value, tile.compared.value if tile.compared else None) == (0, 1)

    def test_issues_reaching_past_the_retention_window_are_marked_partial(self, db, lender):
        """A library keeps a returned loan 90 days by default, so January is
        past the window at the end of November and November is inside it."""
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        tile = _tile(db, StatisticsMetric.ISSUES, comparison=Period(date(2026, 1, 1), date(2026, 2, 1)))
        assert tile.compared is not None
        assert (tile.reading.complete, tile.compared.complete) == (True, False)

    def test_a_figure_of_the_state_now_carries_no_comparison(self, db, lender):
        tile = _tile(db, StatisticsMetric.COPIES_HELD, comparison=MONTH)
        assert tile.compared is None

    def test_overdue_loans_fall_into_bands_by_days_late(self, db, lender):
        for days_late in (3, 20, 60, 200):
            due = NOW - timedelta(days=days_late)
            _lend(db, _copy(db, lender), lender, at=NOW - timedelta(days=300), due=due)
        _lend(db, _copy(db, lender), lender, at=NOW - timedelta(days=1), due=NOW + timedelta(days=13))
        db.commit()
        reading = _tile(db, StatisticsMetric.OVERDUE_NOW).reading
        assert (reading.value, dict(reading.parts)) == (4, {"1_7": 1, "8_30": 1, "31_90": 1, "over_90": 1})

    def test_a_card_valid_until_today_is_valid_and_one_lapsed_yesterday_is_not(self, db):
        db.add_all(
            [
                Patron(card_number="C1", surname="Lee", expires_on=NOW.date()),
                Patron(card_number="C2", surname="Kim", expires_on=None),
                Patron(card_number="C3", surname="Ode", expires_on=NOW.date() - timedelta(days=1)),
            ]
        )
        db.commit()
        assert _tile(db, StatisticsMetric.VALID_CARDS).reading.value == 2

    def test_a_member_is_sent_no_figure_from_patron_data(self, db):
        metrics = {tile.metric for tile in analytics.overview(db, MONTH, None, NOW, admin=False).tiles}
        assert StatisticsMetric.VALID_CARDS not in metrics

    def test_the_backlog_counts_a_copy_once_and_each_step_it_lacks(self, db, lender):
        done = _copy(db, lender, accession="E00001", location="A1")
        db.add(Classification(instance_id=done.instance_id, scheme="ddc", number="823"))
        # Stamped after the heading lands: a new heading clears a printed spine
        # label, since the label shows the heading (`models`).
        db.flush()
        done.spine_label_printed_at = NOW
        _copy(db, lender, location="  ")
        db.commit()
        reading = _tile(db, StatisticsMetric.PROCESSING_BACKLOG).reading
        assert (reading.value, dict(reading.parts)) == (
            1,
            {"unnumbered": 1, "unlabelled": 1, "unclassified": 1, "unshelved": 1},
        )


class TestARestrictedCopy:
    """decisions.md, *A restricted collection*: a member's figures leave it out, an admin's count it."""

    COPY_FIGURES = (
        StatisticsMetric.COPIES_HELD,
        StatisticsMetric.TITLES_HELD,
        StatisticsMetric.ISSUES,
        StatisticsMetric.OVERDUE_NOW,
        StatisticsMetric.PROCESSING_BACKLOG,
    )

    @pytest.fixture
    def kept_back(self, db, lender) -> Book:
        book = _copy(db, lender, collection_id=_restricted(db).id)
        _lend(db, book, lender, at=datetime(2026, 11, 10), due=NOW - timedelta(days=3))
        db.commit()
        return book

    @pytest.mark.parametrize("metric", COPY_FIGURES)
    def test_an_admin_counts_it(self, db, kept_back, metric):
        assert _tile(db, metric, admin=True).reading.value == 1

    @pytest.mark.parametrize("metric", COPY_FIGURES)
    def test_a_member_does_not(self, db, kept_back, metric):
        assert _tile(db, metric, admin=False).reading.value == 0

    def test_a_member_does_not_count_an_issue_of_one_trashed_since(self, db, kept_back):
        kept_back.deleted_at = datetime(2026, 11, 20)
        db.commit()
        assert _tile(db, StatisticsMetric.ISSUES, admin=False).reading.value == 0

    def test_an_admin_counts_an_issue_of_one_trashed_since(self, db, kept_back):
        kept_back.deleted_at = datetime(2026, 11, 20)
        db.commit()
        assert _tile(db, StatisticsMetric.ISSUES, admin=True).reading.value == 1


class TestTheBacklogIsPhysicalStock:
    def _backlog(self, db) -> int:
        db.commit()
        return _tile(db, StatisticsMetric.PROCESSING_BACKLOG).reading.value

    def test_an_ebook_is_not_waiting(self, db, lender):
        _copy(db, lender, format=BookFormat.EBOOK)
        assert self._backlog(db) == 0

    def test_an_audiobook_with_no_carrier_is_a_file_and_not_waiting(self, db, lender):
        _copy(db, lender, format=BookFormat.AUDIOBOOK)
        assert self._backlog(db) == 0

    def test_an_audiobook_on_a_carrier_is_waiting(self, db, lender):
        disc = _copy(db, lender, format=BookFormat.AUDIOBOOK)
        db.add(
            Classification(
                instance_id=disc.instance_id,
                scheme=ClassificationScheme.GND,
                number="4139307-7",
                kind=HeadingKind.CARRIER,
            )
        )
        assert self._backlog(db) == 1

    def test_a_copy_holding_a_lending_file_is_not_waiting(self, db, lender):
        book = _copy(db, lender)
        db.add(DigitalCopy(book_id=book.id, store_path="a.epub"))
        assert self._backlog(db) == 0

    def test_a_copy_of_no_format_is_waiting(self, db, lender):
        _copy(db, lender)
        assert self._backlog(db) == 1


def _family(db, tab: StatisticsTab, metric: StatisticsMetric, *, admin: bool = True):
    db.commit()
    read = analytics.family(db, tab, MONTH, None, NOW, admin=admin)
    return next(tile.reading for tile in read.tiles if tile.metric is metric)


def _catalogue(db, metric: StatisticsMetric):
    return _family(db, StatisticsTab.CATALOGUE, metric)


class TestTheTabs:
    def test_a_tab_holds_its_own_figures_alone(self, db):
        read = analytics.family(db, StatisticsTab.DEVICES, MONTH, None, NOW, admin=True)
        assert {tile.metric for tile in read.tiles} == {
            StatisticsMetric.DEVICES,
            StatisticsMetric.LABELS,
            StatisticsMetric.STATION_TRANSACTIONS,
            StatisticsMetric.DEVICE_UPTIME,
            StatisticsMetric.LECTERN_USE,
            StatisticsMetric.PRINT_VOLUME,
            StatisticsMetric.PRINTER_OFFLINE,
            StatisticsMetric.VISITOR_DEVICES,
        }

    def test_a_member_is_offered_no_system_tab(self):
        assert StatisticsTab.SYSTEM not in analytics.tabs(admin=False)

    def test_an_admin_is_offered_the_system_tab(self):
        assert StatisticsTab.SYSTEM in analytics.tabs(admin=True)

    def test_a_member_reads_no_system_figure(self, db):
        assert analytics.family(db, StatisticsTab.SYSTEM, MONTH, None, NOW, admin=False).tiles == ()


class TestCatalogueQuality:
    def test_a_title_lacking_an_isbn_counts_once_however_many_copies_it_has(self, db, lender):
        first = _copy(db, lender)
        _copy(db, lender, instance=first.instance)
        assert dict(_catalogue(db, StatisticsMetric.MISSING_FIELDS).parts)["isbn"] == 1

    def test_a_title_with_a_category_lacks_no_subject(self, db, lender):
        _copy(db, lender, categories="Fiction")
        assert dict(_catalogue(db, StatisticsMetric.MISSING_FIELDS).parts)["subject"] == 0

    def test_a_private_book_lacks_nothing_the_library_counts(self, db, lender):
        _copy(db, lender, is_private=True)
        assert _catalogue(db, StatisticsMetric.MISSING_FIELDS).value == 0

    def test_record_origins_are_sorted_into_kinds(self, db, lender):
        _copy(db, lender, record_origin=RecordOrigin.MANUAL)
        _copy(db, lender, record_origin=RecordOrigin.DNB)
        _copy(db, lender)
        parts = dict(_catalogue(db, StatisticsMetric.RECORD_ORIGIN).parts)
        assert parts == {"hand": 1, "catalogue": 1, "unknown": 1}

    def test_a_record_changed_here_counts_beside_every_title(self, db, lender):
        _copy(db, lender, record_modified_here=True)
        _copy(db, lender)
        reading = _catalogue(db, StatisticsMetric.EDITED_HERE)
        assert (reading.value, reading.parts) == (1, (("titles", 2),))

    def test_a_settled_heading_is_no_longer_authority_work(self, db, lender):
        book = _copy(db, lender)
        harvest = Harvest(base_url="http://10.0.9.9:8080/oai", metadata_prefix="marcxml")
        db.add(harvest)
        db.flush()
        for number, settled in (("1", None), ("2", NOW)):
            db.add(
                PendingHeading(
                    instance_id=book.instance_id,
                    harvest_id=harvest.id,
                    scheme="gnd",
                    number=number,
                    settled_at=settled,
                )
            )
        assert _catalogue(db, StatisticsMetric.AUTHORITY_WORK).value == 1

    def test_an_author_no_identifier_names_is_unidentified(self, db, lender):
        _copy(db, lender, title="Dune", author="Frank Herbert")
        _copy(db, lender, title="Lathe of Heaven", author="Ursula K. Le Guin")
        db.add(
            AuthorIdentifier(
                author_key=author_key("Frank Herbert"),
                scheme=AuthorityScheme.GND,
                identifier="118549871",
                provenance=AuthorityProvenance.CATALOGUE,
                asserted_by=AuthoritySupplier.CATALOGUE,
            )
        )
        parts = dict(_catalogue(db, StatisticsMetric.AUTHORITY_WORK).parts)
        assert (parts["authors"], parts["unidentified_authors"]) == (2, 1)

    def test_a_private_books_author_is_none_of_the_librarys(self, db, lender):
        _copy(db, lender, title="Dune", author="Frank Herbert", is_private=True)
        parts = dict(_catalogue(db, StatisticsMetric.AUTHORITY_WORK).parts)
        assert (parts["authors"], parts["unidentified_authors"]) == (0, 0)

    def test_two_records_of_one_work_are_one_candidate_group(self, db, lender):
        first = _copy(db, lender, title="Dune", author="Frank Herbert")
        _copy(db, lender, instance=first.instance)
        _copy(db, lender, title="Dune", author="Frank Herbert")
        reading = _catalogue(db, StatisticsMetric.DUPLICATES)
        assert (reading.value, reading.parts) == (1, (("titles", 2),))

    def test_two_copies_of_one_title_are_no_candidate(self, db, lender):
        first = _copy(db, lender, title="Dune", author="Frank Herbert")
        _copy(db, lender, instance=first.instance)
        assert _catalogue(db, StatisticsMetric.DUPLICATES).value == 0

    def test_a_private_record_is_no_candidate_beside_the_librarys(self, db, lender):
        _copy(db, lender, title="Dune", author="Frank Herbert")
        _copy(db, lender, title="Dune", author="Frank Herbert", is_private=True)
        assert _catalogue(db, StatisticsMetric.DUPLICATES).value == 0

    def test_titles_added_in_the_period_are_counted_by_their_catalogue(self, db, lender):
        _copy(db, lender, record_origin=RecordOrigin.DNB, added_at=datetime(2026, 11, 5))
        _copy(db, lender, record_origin=RecordOrigin.MANUAL, added_at=datetime(2026, 11, 5))
        _copy(db, lender, record_origin=RecordOrigin.DNB, added_at=datetime(2026, 10, 5))
        reading = _catalogue(db, StatisticsMetric.CATALOGUE_RECORDS)
        assert (reading.value, reading.parts) == (1, (("dnb", 1),))

    def test_a_title_catalogued_before_the_period_is_not_counted_for_a_copy_added_in_it(self, db, lender):
        first = _copy(db, lender, record_origin=RecordOrigin.DNB, added_at=datetime(2026, 10, 5))
        _copy(db, lender, instance=first.instance, added_at=datetime(2026, 11, 5))
        assert _catalogue(db, StatisticsMetric.CATALOGUE_RECORDS).value == 0

    def test_a_copy_with_only_an_existing_number_lacks_an_accession(self, db, lender):
        _copy(db, lender, existing_number="A 12")
        parts = dict(_catalogue(db, StatisticsMetric.COPY_IDENTITY).parts)
        assert parts == {"unnumbered": 0, "existing_only": 1}

    def test_a_carrier_heading_classifies_nothing(self, db, lender):
        disc = _copy(db, lender)
        db.add(
            Classification(instance_id=disc.instance_id, scheme="gnd", number="1", kind=HeadingKind.CARRIER)
        )
        assert _catalogue(db, StatisticsMetric.CLASSIFICATION_COVERAGE).value == 0

    def test_titles_are_counted_per_scheme(self, db, lender):
        book = _copy(db, lender)
        db.add(Classification(instance_id=book.instance_id, scheme=ClassificationScheme.DDC, number="830"))
        assert _catalogue(db, StatisticsMetric.CLASSIFICATION_COVERAGE).parts == (("ddc", 1),)

    def test_a_private_books_heading_is_in_no_classification_figure(self, db, lender):
        mine = _copy(db, lender, is_private=True)
        db.add(Classification(instance_id=mine.instance_id, scheme=ClassificationScheme.DDC, number="830"))
        reading = _catalogue(db, StatisticsMetric.CLASSIFICATION_COVERAGE)
        assert (reading.value, reading.parts) == (0, ())

    def test_locations_differing_in_case_alone_are_near_duplicates(self, db, lender):
        _copy(db, lender, location="Shelf A")
        _copy(db, lender, location="shelf  a")
        _copy(db, lender, location="Shelf B")
        reading = _catalogue(db, StatisticsMetric.LOCATION_HYGIENE)
        assert (reading.value, dict(reading.parts)["near_duplicates"]) == (3, 2)


def _frozen(**fields) -> str:
    return json.dumps({"version": 2, "sightings": 0, "seen": [], "searched": []} | fields)


def _closed(db, lender, report: str, *, at: datetime = NOW, location: str = "Shelf A") -> Stocktake:
    walk = Stocktake(
        started_by_user_id=lender.id, location=location, started_at=at, closed_at=at, frozen_result=report
    )
    db.add(walk)
    db.flush()
    return walk


def _walked(db, lender, collection_id: int | None, report: str) -> Stocktake:
    """A walk of a collection closed at `NOW`; a None id is one since deleted."""
    walk = Stocktake(
        started_by_user_id=lender.id,
        location=None,
        collection_id=collection_id,
        started_at=NOW,
        closed_at=NOW,
        frozen_result=report,
    )
    db.add(walk)
    db.flush()
    return walk


def _listed(*books: Book) -> list[dict]:
    return [{"book_id": book.id, "title": "A copy"} for book in books]


def _stocktake(db, metric: StatisticsMetric, *, admin: bool = True):
    return _family(db, StatisticsTab.STOCKTAKE, metric, admin=admin)


@pytest.fixture
def report_reads(db) -> Iterator[list[str]]:
    """Every statement this test runs that reads a frozen stocktake report."""
    reads: list[str] = []
    engine = db.get_bind()

    def heard(_conn, _cursor, statement: str, *_rest) -> None:
        if "frozen_result" in statement and statement.lstrip().upper().startswith("SELECT"):
            reads.append(statement)

    event.listen(engine, "before_cursor_execute", heard)
    yield reads
    event.remove(engine, "before_cursor_execute", heard)


#: SQLite's default ceiling on the values one statement binds.
SQLITE_BIND_CEILING = 32_766


@pytest.fixture
def widest_bind(db) -> Iterator[list[int]]:
    """How many values each single statement this test runs binds.

    Read off the statements rather than left to the engine to refuse: the
    SQLite under test may be built with a higher ceiling than a reader's own."""
    widths: list[int] = []
    engine = db.get_bind()

    def heard(_conn, _cursor, _statement, parameters, _context, executemany: bool) -> None:
        if not executemany:
            widths.append(len(parameters or ()))

    event.listen(engine, "before_cursor_execute", heard)
    yield widths
    event.remove(engine, "before_cursor_execute", heard)


class TestStocktakeFigures:
    def test_the_missing_are_set_beside_the_copies_expected(self, db, lender):
        gone, there = _copy(db, lender), _copy(db, lender)
        _closed(db, lender, _frozen(missing=_listed(gone), seen=[there.id]))
        reading = _stocktake(db, StatisticsMetric.MISSING_AT_STOCKTAKE)
        assert (reading.value, reading.parts, reading.complete) == (1, (("expected", 2),), True)

    def test_a_report_frozen_before_the_seen_copies_were_stored_is_partial(self, db, lender):
        _copy(db, lender, location="Shelf A")
        _closed(db, lender, json.dumps({"version": 1, "sightings": 1, "missing": []}))
        assert _stocktake(db, StatisticsMetric.MISSING_AT_STOCKTAKE).complete is False

    def test_a_copy_made_private_since_leaves_the_counts(self, db, lender):
        gone = _copy(db, lender)
        _closed(db, lender, _frozen(missing=_listed(gone)))
        gone.is_private = True
        assert _stocktake(db, StatisticsMetric.MISSING_AT_STOCKTAKE).value == 0

    def test_a_copy_on_a_restricted_shelf_leaves_a_members_counts(self, db, lender):
        gone = _copy(db, lender, collection_id=_restricted(db).id)
        _closed(db, lender, _frozen(missing=_listed(gone)))
        assert _stocktake(db, StatisticsMetric.MISSING_AT_STOCKTAKE, admin=False).value == 0

    def test_a_stocktake_closed_before_the_period_is_not_counted(self, db, lender):
        _closed(db, lender, _frozen(), at=datetime(2026, 10, 31, 12, 0))
        assert _stocktake(db, StatisticsMetric.STOCKTAKES).value == 0

    def test_misplaced_copies_are_the_unexpected_and_the_seen_while_out(self, db, lender):
        stray, back = _copy(db, lender), _copy(db, lender)
        _closed(db, lender, _frozen(unexpected=_listed(stray), seen_while_out=_listed(back)))
        assert _stocktake(db, StatisticsMetric.MISPLACED).value == 2

    def test_copies_ticked_by_search_are_set_beside_every_copy_seen(self, db, lender):
        ticked, scanned, stray = _copy(db, lender), _copy(db, lender), _copy(db, lender)
        seen = [ticked.id, scanned.id]
        _closed(db, lender, _frozen(sightings=9, seen=seen, searched=[ticked.id], unexpected=_listed(stray)))
        reading = _stocktake(db, StatisticsMetric.FOUND_BY_SEARCH)
        assert (reading.value, reading.parts) == (1, (("sightings", 3),))

    def test_a_private_copy_ticked_by_search_counts_in_no_sighting(self, db, lender):
        mine, shelved = _copy(db, lender, is_private=True), _copy(db, lender)
        _closed(db, lender, _frozen(sightings=2, seen=[mine.id, shelved.id], searched=[mine.id]))
        reading = _stocktake(db, StatisticsMetric.FOUND_BY_SEARCH, admin=False)
        assert (reading.value, reading.parts) == (0, (("sightings", 1),))

    def test_a_walk_naming_only_private_copies_is_absent_from_the_table_and_the_count(self, db, lender):
        mine = _copy(db, lender, is_private=True, location="Attic")
        _closed(db, lender, _frozen(seen=[mine.id], searched=[]), location="Attic")
        stocktakes = _stocktake(db, StatisticsMetric.STOCKTAKES, admin=False)
        assert (analytics.walks(db, MONTH, NOW, lender.id, admin=False), stocktakes.value) == ((), 0)

    def test_a_walk_naming_no_copy_where_a_copy_stands_now_is_listed(self, db, lender):
        _copy(db, lender, location="Shelf A")
        _closed(db, lender, _frozen(unknown=["X1"]))
        walks = analytics.walks(db, MONTH, NOW, lender.id, admin=False)
        assert [walk.location for walk in walks] == ["Shelf A"]

    def test_a_report_naming_more_copies_than_one_statement_may_bind_is_counted(self, db, lender):
        there = _copy(db, lender)
        _closed(db, lender, _frozen(seen=[there.id, *range(there.id + 1, there.id + 33_001)]))
        (walk,) = analytics.walks(db, MONTH, NOW, lender.id, admin=True)
        assert walk.seen == 1

    def test_no_statement_a_report_naming_more_copies_than_sqlite_binds_binds_past_its_ceiling(
        self, db, lender, widest_bind
    ):
        there = _copy(db, lender)
        _closed(db, lender, _frozen(seen=[there.id, *range(there.id + 1, there.id + 33_001)]))
        widest_bind.clear()
        analytics.walks(db, MONTH, NOW, lender.id, admin=True)
        assert max(widest_bind) <= SQLITE_BIND_CEILING

    def test_an_admins_walk_of_a_restricted_collection_is_absent_for_a_member_though_it_saw_a_public_copy(
        self, db, lender
    ):
        stray = _copy(db, lender, location="Shelf A")
        _walked(db, lender, _restricted(db).id, _frozen(unexpected=_listed(stray)))
        stocktakes = _stocktake(db, StatisticsMetric.STOCKTAKES, admin=False)
        assert (analytics.walks(db, MONTH, NOW, lender.id, admin=False), stocktakes.value) == ((), 0)

    def test_a_walk_of_a_collection_is_named_to_a_reader_who_may_be_told_of_it(self, db, lender):
        reference = Collection(name="Reference", name_folded="reference", access="open")
        db.add(reference)
        db.flush()
        there = _copy(db, lender, collection_id=reference.id)
        _walked(db, lender, reference.id, _frozen(seen=[there.id]))
        (walk,) = analytics.walks(db, MONTH, NOW, lender.id, admin=False)
        assert (walk.location, walk.collection) == (None, "Reference")

    def test_a_walk_of_a_collection_walked_no_location(self, db, lender):
        there = _copy(db, lender)
        _walked(db, lender, None, _frozen(seen=[there.id]))
        reading = _stocktake(db, StatisticsMetric.STOCKTAKES)
        assert (reading.value, reading.parts) == (1, (("locations", 0),))

    def test_a_tab_reads_the_stocktakes_once_for_each_period(self, db, lender, report_reads):
        _copy(db, lender, location="Shelf A")
        _closed(db, lender, _frozen())
        october = Period(date(2026, 10, 1), MONTH.start)
        analytics.family(db, StatisticsTab.STOCKTAKE, MONTH, october, NOW, admin=True)
        assert len(report_reads) == 2

    def test_unknown_codes_are_counted(self, db, lender):
        _copy(db, lender, location="Shelf A")
        _closed(db, lender, _frozen(unknown=["X1", "X2"]))
        assert _stocktake(db, StatisticsMetric.UNKNOWN_CODES).value == 2

    def test_a_location_never_walked_is_not_checked_lately(self, db, lender):
        _copy(db, lender, location="Shelf A")
        db.commit()
        assert analytics.unchecked(db, MONTH, NOW, admin=True) == (analytics.Unchecked("Shelf A", None),)

    def test_a_location_walked_this_year_is_checked(self, db, lender):
        _copy(db, lender, location="Shelf A")
        _closed(db, lender, _frozen(), at=NOW - timedelta(days=30))
        assert _stocktake(db, StatisticsMetric.NOT_CHECKED_LATELY).value == 0


def _station(db, lender, **fields) -> Station:
    fields.setdefault("enrolled_at", NOW - timedelta(days=1))
    fields.setdefault("expires_at", NOW + timedelta(days=90))
    station = Station(user_id=lender.id, label="Desk", epoch="e", **fields)
    db.add(station)
    db.flush()
    return station


def _devices(db, metric: StatisticsMetric):
    return _family(db, StatisticsTab.DEVICES, metric)


class TestDevices:
    def test_a_revoked_device_is_not_live_and_is_counted_revoked(self, db, lender):
        _station(db, lender, revoked_at=NOW - timedelta(hours=1))
        reading = _devices(db, StatisticsMetric.DEVICES)
        assert (reading.value, dict(reading.parts)["revoked"]) == (0, 1)

    def test_a_pass_ending_within_two_weeks_is_expiring(self, db, lender):
        _station(db, lender, expires_at=NOW + timedelta(days=3))
        assert dict(_devices(db, StatisticsMetric.DEVICES).parts)["expiring"] == 1

    def test_a_live_device_counts_under_its_kind(self, db, lender):
        _station(db, lender, kind=StationKind.VISITOR)
        assert dict(_devices(db, StatisticsMetric.DEVICES).parts)[StationKind.VISITOR.value] == 1

    def test_a_label_printed_in_the_period_counts_and_one_printed_before_does_not(self, db, lender):
        _copy(db, lender, spine_label_printed_at=NOW)
        _copy(db, lender, spine_label_printed_at=datetime(2026, 10, 1, 12, 0))
        assert dict(_devices(db, StatisticsMetric.LABELS).parts)["printed_spine"] == 1

    def test_a_physical_copy_with_no_item_label_is_counted_without_one(self, db, lender):
        _copy(db, lender)
        assert dict(_devices(db, StatisticsMetric.LABELS).parts)["without_item"] == 1


class TestSystem:
    def test_the_database_takes_some_room(self, db):
        assert dict(_family(db, StatisticsTab.SYSTEM, StatisticsMetric.STORAGE).parts)["database"] > 0

    def test_the_oldest_returned_loan_is_counted_in_days(self, db, lender):
        book = _copy(db, lender)
        loaned = NOW - timedelta(days=12)
        _lend(db, book, lender, at=loaned)
        book.loans[0].returned_at = loaned
        reading = _family(db, StatisticsTab.SYSTEM, StatisticsMetric.RETENTION)
        assert dict(reading.parts)["oldest_returned_days"] == 12


# ── Collection, use and circulation (A4) ──────────────────────────────────────


def _parts(reading: analytics.Reading) -> dict[str, int]:
    return dict(reading.parts)


def _collection(db, metric: StatisticsMetric, *, admin: bool = True) -> analytics.Reading:
    return _family(db, StatisticsTab.COLLECTION, metric, admin=admin)


def _shelf(db, name: str, access: str = "open") -> Collection:
    shelf = Collection(name=name, name_folded=name.casefold(), access=access)
    db.add(shelf)
    db.flush()
    return shelf


def _gone_month(db, book: Book, year: int, month: int, issued: int = 1) -> None:
    """The month a deleted loan left behind, as the prune writes it."""
    db.add(
        CirculationMonth(book_id=book.id, year=year, month=month, issued=issued, renewed=0, returned_late=0)
    )
    db.flush()


class TestStockFigures:
    def test_titles_are_banded_by_how_many_copies_each_has(self, db, lender):
        first = _copy(db, lender)
        _copy(db, lender, instance=first.instance)
        _copy(db, lender)
        reading = _collection(db, StatisticsMetric.COPIES_PER_TITLE)
        assert (reading.value, _parts(reading)) == (
            2,
            {"copies_1": 1, "copies_2": 1, "copies_3_4": 0, "copies_5_plus": 0},
        )

    def test_a_copy_with_no_format_is_counted_as_unknown(self, db, lender):
        _copy(db, lender, format=BookFormat.HARDCOVER)
        _copy(db, lender)
        assert _parts(_collection(db, StatisticsMetric.STOCK_BY_FORMAT)) == {"hardcover": 1, "unknown": 1}

    def test_age_counts_a_copy_by_publication_and_by_arrival(self, db, lender):
        _copy(db, lender, added_at=NOW - timedelta(days=30))
        parts = _parts(_collection(db, StatisticsMetric.STOCK_AGE))
        assert (parts["published_unknown"], parts["added_under_1"], parts["added_10_plus"]) == (1, 1, 0)

    def test_condition_counts_a_damaged_copy_and_one_never_graded(self, db, lender):
        _copy(db, lender, condition=BookCondition.DAMAGED)
        _copy(db, lender)
        parts = _parts(_collection(db, StatisticsMetric.CONDITION))
        assert (parts["damaged"], parts["unknown"]) == (1, 1)

    def test_not_for_loan_counts_a_copy_never_lent_and_one_on_a_reserved_shelf(self, db, lender):
        _copy(db, lender, lending=LendingWillingness.NEVER)
        _copy(db, lender, collection_id=_shelf(db, "Reference", "reserved").id)
        _copy(db, lender)
        reading = _collection(db, StatisticsMetric.NOT_FOR_LOAN)
        assert (reading.value, _parts(reading)["never"], _parts(reading)["reserved"]) == (2, 1, 1)

    def test_ownership_states_count_a_withdrawn_copy_beside_the_stock(self, db, lender):
        _copy(db, lender)
        _copy(db, lender, ownership=OwnershipStatus.WITHDRAWN)
        parts = _parts(_collection(db, StatisticsMetric.OWNERSHIP_STATES))
        assert (parts["owned"], parts["withdrawn"]) == (1, 1)

    def test_a_member_counts_no_copy_on_a_restricted_shelf(self, db, lender):
        _copy(db, lender, collection_id=_restricted(db).id)
        assert _collection(db, StatisticsMetric.COPIES_PER_TITLE, admin=False).value == 0


class TestUseFigures:
    def test_turnover_is_issues_over_copies_held_in_hundredths(self, db, lender):
        book = _copy(db, lender)
        _copy(db, lender)
        _lend(db, book, lender, at=NOW)
        assert _collection(db, StatisticsMetric.TURNOVER).value == 50

    def test_turnover_reads_the_month_end_stock_where_it_was_snapshotted(self, db, lender):
        _lend(db, _copy(db, lender), lender, at=NOW)
        db.add(
            StockMonth(
                year=2026,
                month=11,
                cut="held",
                restricted=False,
                collection_id=0,
                format="",
                location_key="",
                ownership="",
                condition="",
                currency="",
                copies=4,
            )
        )
        assert _collection(db, StatisticsMetric.TURNOVER).value == 25

    def test_copies_are_banded_by_their_loans_in_the_period(self, db, lender):
        book = _copy(db, lender)
        _copy(db, lender)
        _lend(db, book, lender, at=NOW - timedelta(days=2), returned=NOW - timedelta(days=1))
        _lend(db, book, lender, at=NOW)
        parts = _parts(_collection(db, StatisticsMetric.LOANS_PER_COPY))
        assert (parts["loans_0"], parts["loans_2_4"]) == (1, 1)

    def test_loans_per_copy_count_the_months_deleted_loans_left(self, db, lender):
        _gone_month(db, _copy(db, lender), 2026, 11, issued=3)
        assert _parts(_collection(db, StatisticsMetric.LOANS_PER_COPY))["loans_2_4"] == 1

    def test_a_copy_held_two_years_and_never_lent_is_never_lent(self, db, lender):
        _copy(db, lender, added_at=NOW - timedelta(days=730))
        assert _collection(db, StatisticsMetric.NEVER_LENT).value == 1

    def test_a_copy_that_came_last_month_is_not_yet_never_lent(self, db, lender):
        _copy(db, lender, added_at=NOW - timedelta(days=30))
        assert _collection(db, StatisticsMetric.NEVER_LENT).value == 0

    def test_a_copy_whose_loans_were_deleted_is_not_never_lent(self, db, lender):
        _gone_month(db, _copy(db, lender, added_at=datetime(2019, 1, 1)), 2020, 3)
        assert _collection(db, StatisticsMetric.NEVER_LENT).value == 0

    def test_a_copy_last_lent_seventeen_months_ago_is_idle_at_twelve_and_not_at_twenty_four(self, db, lender):
        _gone_month(db, _copy(db, lender, added_at=datetime(2020, 1, 1)), 2025, 6)
        parts = _parts(_collection(db, StatisticsMetric.DEAD_STOCK))
        assert (parts["idle_12"], parts["idle_24"], parts["copies"]) == (1, 0, 1)

    def test_on_loan_counts_copies_out_beside_those_that_may_be_lent(self, db, lender):
        _lend(db, _copy(db, lender), lender, at=NOW)
        _copy(db, lender, lending=LendingWillingness.NEVER)
        reading = _collection(db, StatisticsMetric.ON_LOAN)
        assert (reading.value, _parts(reading)["lendable"]) == (1, 1)


def _counting_since(db, at: datetime) -> None:
    settings_store.set_value(db, SettingKey.STATISTICS_EPOCH, at.isoformat())


def _circulation(db, metric: StatisticsMetric, *, admin: bool = True) -> analytics.Reading:
    return _family(db, StatisticsTab.CIRCULATION, metric, admin=admin)


class TestCirculationFromTheTallies:
    def test_renewals_counted_since_before_the_period_are_whole(self, db):
        _counting_since(db, datetime(2026, 1, 1))
        tallies.count(db, tallies.Measure.RENEWED, NOW, by=2)
        reading = _circulation(db, StatisticsMetric.RENEWALS)
        assert (reading.value, reading.complete) == (2, True)

    def test_renewals_read_partial_where_counting_began_inside_the_period(self, db):
        _counting_since(db, datetime(2026, 11, 15))
        tallies.count(db, tallies.Measure.RENEWED, NOW)
        assert _circulation(db, StatisticsMetric.RENEWALS).complete is False

    def test_issues_are_read_from_the_tallies_where_they_cover_the_period(self, db):
        _counting_since(db, datetime(2026, 1, 1))
        tallies.count(db, tallies.Measure.ISSUED, NOW, by=3)
        assert _circulation(db, StatisticsMetric.ISSUES).value == 3

    def test_a_member_does_not_read_a_restricted_shelfs_tally(self, db):
        _counting_since(db, datetime(2026, 1, 1))
        db.add(TallyDay(day=date(2026, 11, 3), measure="returned", restricted=True, value=4))
        assert _circulation(db, StatisticsMetric.RETURNS, admin=False).value == 0

    def test_an_admin_reads_a_restricted_shelfs_tally(self, db):
        _counting_since(db, datetime(2026, 1, 1))
        db.add(TallyDay(day=date(2026, 11, 3), measure="returned", restricted=True, value=4))
        assert _circulation(db, StatisticsMetric.RETURNS).value == 4

    def test_loans_with_renewals_add_issues_and_renewals(self, db):
        _counting_since(db, datetime(2026, 1, 1))
        tallies.count(db, tallies.Measure.ISSUED, NOW, by=3)
        tallies.count(db, tallies.Measure.RENEWED, NOW)
        assert _circulation(db, StatisticsMetric.LOANS_WITH_RENEWALS).value == 4

    def test_late_returns_are_read_beside_every_return(self, db):
        tallies.count(db, tallies.Measure.RETURNED, NOW, by=5)
        tallies.count(db, tallies.Measure.RETURNED_LATE, NOW)
        reading = _circulation(db, StatisticsMetric.LATE_RETURNS)
        assert (reading.value, _parts(reading)) == (1, {"returned": 5})

    def test_loan_time_is_the_days_out_over_the_returns(self, db):
        tallies.count(db, tallies.Measure.RETURNED, NOW, by=4)
        tallies.count(db, tallies.Measure.LOAN_DAYS, NOW, by=12)
        assert _circulation(db, StatisticsMetric.LOAN_TIME).value == 3

    def test_refused_renewals_are_read_by_reason(self, db):
        tallies.count(db, tallies.Measure.RENEW_REFUSED, NOW, tallies.Dims(detail="none_left"), by=2)
        assert _parts(_circulation(db, StatisticsMetric.RENEWALS_REFUSED)) == {"none_left": 2}

    def test_refused_renewals_over_a_week_read_partial(self, db):
        _counting_since(db, datetime(2026, 1, 1))
        week = analytics.period(StatisticsPeriod.WEEK, NOW.date(), None, None)
        read = analytics.family(db, StatisticsTab.CIRCULATION, week, None, NOW, admin=True)
        tile = next(tile for tile in read.tiles if tile.metric is StatisticsMetric.RENEWALS_REFUSED)
        assert tile.reading.complete is False


def _in_the_year(db, metric: StatisticsMetric) -> analytics.Reading:
    db.commit()
    year = Period(date(2026, 1, 1), date(2027, 1, 1))
    read = analytics.family(db, StatisticsTab.CIRCULATION, year, None, NOW, admin=True)
    return next(tile.reading for tile in read.tiles if tile.metric is metric)


class TestInHouseUse:
    """Analytics A16: reading room loans (INH1), uses recorded at the desk
    (INH2), and every use of the stock together (INH3)."""

    def test_reading_room_loans_are_read_off_the_kept_loans_though_no_tally_counted_them(self, db, lender):
        for in_building in (True, False):
            book = _copy(db, lender)
            db.add(
                Loan(
                    book_id=book.id,
                    loaned_to_name="Kim",
                    loaned_by_user_id=lender.id,
                    loaned_at=NOW,
                    in_building=in_building,
                )
            )
        assert _circulation(db, StatisticsMetric.READING_ROOM_LOANS).value == 1

    def test_a_reading_room_loan_of_a_copy_trashed_since_still_counts(self, db, lender):
        book = _copy(db, lender)
        db.add(
            Loan(
                book_id=book.id,
                loaned_to_name="Kim",
                loaned_by_user_id=lender.id,
                loaned_at=NOW,
                in_building=True,
            )
        )
        book.deleted_at = NOW
        assert _circulation(db, StatisticsMetric.READING_ROOM_LOANS).value == 1

    def test_reading_room_loans_past_the_retention_window_before_the_first_counted_day_are_partial(self, db):
        _counting_since(db, datetime(2025, 1, 1))
        settings_store.set_value(db, SettingKey.LOAN_RETENTION, "30")
        tallies.count(db, tallies.Measure.READING_ROOM_ISSUED, datetime(2026, 3, 2, 12), by=2)
        reading = _in_the_year(db, StatisticsMetric.READING_ROOM_LOANS)
        assert (reading.value, reading.complete) == (2, False)

    def test_reading_room_loans_from_the_first_counted_day_are_read_from_tallies_outliving_the_loans(
        self, db
    ):
        # No loan row: a purged copy cascades its loans away, and the tally keeps them.
        _counting_since(db, datetime(2025, 1, 1))
        tallies.count(db, tallies.Measure.READING_ROOM_ISSUED, datetime(2026, 1, 1, 12), by=2)
        reading = _in_the_year(db, StatisticsMetric.READING_ROOM_LOANS)
        assert (reading.value, reading.complete) == (2, True)

    def test_uses_recorded_at_the_desk_are_read_from_the_tallies(self, db):
        _counting_since(db, datetime(2026, 1, 1))
        tallies.count(db, tallies.Measure.USED_HERE, NOW, by=3)
        reading = _circulation(db, StatisticsMetric.USES_HERE)
        assert (reading.value, reading.complete) == (3, True)

    def test_a_member_does_not_read_a_use_on_a_restricted_shelf(self, db):
        _counting_since(db, datetime(2026, 1, 1))
        db.add(TallyDay(day=date(2026, 11, 3), measure="used_here", restricted=True, value=4))
        assert _circulation(db, StatisticsMetric.USES_HERE, admin=False).value == 0

    @pytest.mark.parametrize("metric", [StatisticsMetric.USES_HERE, StatisticsMetric.USE_WITH_IN_HOUSE])
    def test_a_member_reads_a_use_of_a_copy_on_an_open_shelf(self, db, lender, metric):
        _counting_since(db, datetime(2026, 1, 1))
        tallies.count_copy(db, tallies.Measure.USED_HERE, _copy(db, lender), NOW, by=2)
        assert _circulation(db, metric, admin=False).value == 2

    @pytest.mark.parametrize("metric", [StatisticsMetric.USES_HERE, StatisticsMetric.USE_WITH_IN_HOUSE])
    def test_a_use_of_a_restricted_copy_is_counted_for_an_admin_alone(self, db, lender, metric):
        _counting_since(db, datetime(2026, 1, 1))
        kept_back = _copy(db, lender, collection_id=_restricted(db).id)
        tallies.count_copy(db, tallies.Measure.USED_HERE, kept_back, NOW)
        readings = [_circulation(db, metric, admin=admin).value for admin in (True, False)]
        assert readings == [1, 0]

    def test_a_reading_room_loan_of_a_restricted_copy_is_counted_for_an_admin_alone(self, db, lender):
        kept_back = _copy(db, lender, collection_id=_restricted(db).id)
        db.add(
            Loan(
                book_id=kept_back.id,
                loaned_to_name="Kim",
                loaned_by_user_id=lender.id,
                loaned_at=NOW,
                in_building=True,
            )
        )
        metric = StatisticsMetric.READING_ROOM_LOANS
        readings = [_circulation(db, metric, admin=admin).value for admin in (True, False)]
        assert readings == [1, 0]

    def test_every_use_adds_the_uses_here_to_issues_and_renewals_and_no_reading_room_loan_twice(self, db):
        _counting_since(db, datetime(2026, 1, 1))
        tallies.count(db, tallies.Measure.ISSUED, NOW, by=3)
        tallies.count(db, tallies.Measure.READING_ROOM_ISSUED, NOW)
        tallies.count(db, tallies.Measure.RENEWED, NOW)
        tallies.count(db, tallies.Measure.USED_HERE, NOW, by=2)
        reading = _circulation(db, StatisticsMetric.USE_WITH_IN_HOUSE)
        assert (reading.value, _parts(reading)) == (6, {"issues": 3, "renewals": 1, "used_here": 2})

    def test_a_reading_room_loan_is_counted_once_in_every_use_beside_an_ordinary_loan_and_a_desk_use(
        self, db, lender
    ):
        for in_building in (True, False):
            db.add(
                Loan(
                    book_id=_copy(db, lender).id,
                    loaned_to_name="Kim",
                    loaned_by_user_id=lender.id,
                    loaned_at=NOW,
                    in_building=in_building,
                )
            )
        tallies.count(db, tallies.Measure.USED_HERE, NOW)
        use = _circulation(db, StatisticsMetric.USE_WITH_IN_HOUSE).value
        issues = _circulation(db, StatisticsMetric.ISSUES).value
        renewals = _circulation(db, StatisticsMetric.RENEWALS).value
        desk = _circulation(db, StatisticsMetric.USES_HERE).value
        assert (issues, desk, use) == (2, 1, issues + renewals + desk)


def _at_door(door: str, station_id: int = tallies.NONE_ID) -> tallies.Dims:
    return tallies.Dims(door=door, station_id=station_id)


def _station_called(db, lender: User, label: str) -> int:
    station = _station(db, lender)
    station.label = label
    return station.id


class TestDoorsAndStations:
    """Analytics phase A12: CIR8, WRK2 and DEV3 from the month rows' door and station keys."""

    def test_loans_are_read_by_the_door_they_were_issued_at(self, db):
        tallies.count(db, tallies.Measure.ISSUED, NOW, _at_door("desk"), by=2)
        tallies.count(db, tallies.Measure.ISSUED, NOW, _at_door("station"))
        tallies.count(db, tallies.Measure.RETURNED, NOW, _at_door("desk"))
        reading = _circulation(db, StatisticsMetric.LOANS_BY_DOOR)
        assert (reading.value, _parts(reading)) == (3, {"desk": 2, "station": 1})

    def test_a_loan_event_counted_at_no_door_is_read_as_unknown(self, db):
        tallies.count(db, tallies.Measure.ISSUED, NOW)
        assert _parts(_circulation(db, StatisticsMetric.LOANS_BY_DOOR)) == {"unknown": 1}

    def test_the_desk_load_adds_loans_returns_and_renewals_at_each_door(self, db):
        tallies.count(db, tallies.Measure.ISSUED, NOW, _at_door("desk"))
        tallies.count(db, tallies.Measure.RETURNED, NOW, _at_door("desk"))
        tallies.count(db, tallies.Measure.RENEWED, NOW, _at_door("self_service"))
        tallies.count(db, tallies.Measure.LOAN_DAYS, NOW, _at_door("desk"), by=9)
        assert _parts(_circulation(db, StatisticsMetric.LOAD_BY_DOOR)) == {"desk": 2, "self_service": 1}

    def test_a_member_does_not_read_a_restricted_shelfs_door(self, db):
        db.add(_restricted_issue())
        assert _circulation(db, StatisticsMetric.LOANS_BY_DOOR, admin=False).value == 0

    def test_a_week_reads_the_doors_partial(self, db):
        _counting_since(db, datetime(2026, 1, 1))
        week = analytics.period(StatisticsPeriod.WEEK, NOW.date(), None, None)
        read = analytics.family(db, StatisticsTab.CIRCULATION, week, None, NOW, admin=True)
        tile = next(tile for tile in read.tiles if tile.metric is StatisticsMetric.LOANS_BY_DOOR)
        assert tile.reading.complete is False

    def test_each_station_is_read_under_its_label_now(self, db, lender):
        front, back = _station_called(db, lender, "Front"), _station_called(db, lender, "Back")
        tallies.count(db, tallies.Measure.ISSUED, NOW, _at_door("station", front), by=2)
        tallies.count(db, tallies.Measure.RETURNED, NOW, _at_door("station", front))
        tallies.count(db, tallies.Measure.RENEWED, NOW, _at_door("station", back))
        db.get(Station, front).label = "Counter"
        reading = _family(db, StatisticsTab.DEVICES, StatisticsMetric.STATION_TRANSACTIONS)
        assert (reading.value, _parts(reading)) == (4, {"Back": 1, "Counter": 3})

    def test_events_at_no_station_are_no_part_of_the_stations(self, db):
        tallies.count(db, tallies.Measure.ISSUED, NOW, _at_door("desk"))
        reading = _family(db, StatisticsTab.DEVICES, StatisticsMetric.STATION_TRANSACTIONS)
        assert (reading.value, reading.parts) == (0, ())

    def test_a_station_deleted_since_is_read_as_removed(self, db):
        tallies.count(db, tallies.Measure.ISSUED, NOW, _at_door("station", 99))
        reading = _family(db, StatisticsTab.DEVICES, StatisticsMetric.STATION_TRANSACTIONS)
        assert _parts(reading) == {analytics.REMOVED_STATION: 1}

    def test_a_member_does_not_read_the_station_transactions(self, db):
        read = analytics.family(db, StatisticsTab.DEVICES, MONTH, None, NOW, admin=False)
        assert StatisticsMetric.STATION_TRANSACTIONS not in {tile.metric for tile in read.tiles}


def _restricted_issue() -> TallyMonth:
    return TallyMonth(
        year=NOW.year,
        month=NOW.month,
        measure="issued",
        restricted=True,
        collection_id=0,
        format="",
        patron_category_id=0,
        borrower_kind="",
        door="desk",
        station_id=0,
        detail="",
        currency="",
        value=4,
        amount_minor=0,
    )


class TestMostLent:
    def test_copies_are_listed_most_lent_first(self, db, lender):
        once, twice = _copy(db, lender, title="Once"), _copy(db, lender, title="Twice")
        _lend(db, once, lender, at=NOW)
        _gone_month(db, twice, 2026, 11, issued=2)
        db.commit()
        found = analytics.most_lent(db, MONTH, NOW, admin=True)
        assert [(copy.title, copy.loans) for copy in found.copies] == [("Twice", 2), ("Once", 1)]

    def test_a_member_is_not_shown_a_restricted_shelfs_copy(self, db, lender):
        _lend(db, _copy(db, lender, collection_id=_restricted(db).id), lender, at=NOW)
        db.commit()
        assert analytics.most_lent(db, MONTH, NOW, admin=False).copies == ()

    def test_a_member_is_listed_no_copy_for_one_day(self, db, lender):
        _lend(db, _copy(db, lender), lender, at=NOW)
        db.commit()
        day = analytics.period(StatisticsPeriod.DAY, NOW.date(), None, None)
        assert analytics.most_lent(db, day, NOW, admin=False).copies == ()

    def test_a_member_reads_the_whole_months_inside_a_period_cutting_one(self, db, lender):
        book = _copy(db, lender)
        _lend(db, book, lender, at=datetime(2026, 10, 20), returned=datetime(2026, 10, 27))
        _lend(db, book, lender, at=NOW)
        db.commit()
        found = analytics.most_lent(db, Period(date(2026, 10, 15), date(2026, 12, 1)), NOW, admin=False)
        assert ([copy.loans for copy in found.copies], found.complete) == ([1], False)


def _issued(db, book: Book) -> None:
    """A loan of `book` issued now, counted as `lending.issue` counts it."""
    _lend(db, book, lender=db.get(User, book.added_by_user_id), at=NOW)
    tallies.count(db, tallies.Measure.ISSUED, NOW, tallies.of_copy(book), book=book)


class TestCollectionsUse:
    def test_a_collection_reports_its_copies_loans_and_idle_copies(self, db, lender):
        novels = _shelf(db, "Novels")
        _issued(db, _copy(db, lender, collection_id=novels.id))
        _copy(db, lender, collection_id=novels.id, added_at=datetime(2020, 1, 1))
        db.commit()
        found = analytics.collections_use(db, MONTH, NOW, lender.id, admin=False)
        row = next(row for row in found.collections if row.collection_id == novels.id)
        assert (row.name, row.copies, row.issues, row.idle) == ("Novels", 2, 1, 1)

    def test_a_member_is_sent_no_row_for_a_restricted_collection(self, db, lender):
        archive = _restricted(db)
        _copy(db, lender, collection_id=archive.id)
        db.commit()
        found = analytics.collections_use(db, MONTH, NOW, lender.id, admin=False)
        assert archive.id not in {row.collection_id for row in found.collections}

    def test_copies_filed_nowhere_have_a_row_of_their_own(self, db, lender):
        _copy(db, lender)
        db.commit()
        found = analytics.collections_use(db, MONTH, NOW, lender.id, admin=False)
        assert next(row.copies for row in found.collections if row.collection_id is None) == 1

    def test_a_loan_stays_with_the_collection_it_was_issued_from(self, db, lender):
        children, archive = _shelf(db, "Children"), _shelf(db, "Archive")
        book = _copy(db, lender, collection_id=children.id)
        _issued(db, book)
        book.collection_id = archive.id
        db.commit()
        found = analytics.collections_use(db, MONTH, NOW, lender.id, admin=False)
        issues = {row.collection_id: row.issues for row in found.collections}
        assert (issues[children.id], issues[archive.id]) == (1, 0)


class TestWeeding:
    def test_a_copy_never_lent_is_listed_before_one_lent_long_ago(self, db, lender):
        lent = _copy(db, lender, title="Lent", added_at=datetime(2019, 1, 1))
        _gone_month(db, lent, 2021, 4)
        _copy(db, lender, title="Never", added_at=datetime(2020, 1, 1))
        db.commit()
        found = analytics.weeding(db, 24, NOW, lender.id, admin=False)
        assert [(copy.title, copy.last_lent) for copy in found.copies] == [
            ("Never", None),
            ("Lent", date(2021, 4, 1)),
        ]

    def test_a_copy_lent_inside_the_horizon_is_not_listed(self, db, lender):
        _lend(db, _copy(db, lender, added_at=datetime(2019, 1, 1)), lender, at=NOW - timedelta(days=40))
        db.commit()
        assert analytics.weeding(db, 24, NOW, lender.id, admin=False).total == 0

    def test_a_member_is_not_listed_a_copy_on_a_restricted_shelf(self, db, lender):
        reserved = _shelf(db, "Hidden", "restricted")
        _copy(db, lender, added_at=datetime(2019, 1, 1), collection_id=reserved.id)
        db.commit()
        assert analytics.weeding(db, 24, NOW, lender.id, admin=False).copies == ()

    def test_a_private_copy_is_not_listed_even_to_its_owner_an_admin(self, db, lender):
        lender.is_admin = True
        _copy(db, lender, added_at=datetime(2019, 1, 1), is_private=True)
        db.commit()
        assert analytics.weeding(db, 24, NOW, lender.id, admin=True).total == 0


# ── The per year loan history ────────────────────────────────────────────────


def _returned_loan(
    db, lender: User, book: Book, issued: datetime, returned: datetime, *, renewals: int = 0
) -> None:
    db.add(
        Loan(
            book_id=book.id,
            loaned_to_name="Kim",
            loaned_by_user_id=lender.id,
            loaned_at=issued,
            returned_at=returned,
            renewals=renewals,
        )
    )
    db.commit()


def _item(db, title: str = "Counted") -> Book:
    book = Book(title=title)
    db.add(book)
    db.commit()
    return book


def _prune_at_thirty_days(db) -> None:
    circulation.set_retention(db, 30, circulation.removable(db, 30, NOW), NOW)
    circulation.prune(db, NOW)
    db.commit()


class TestLoanHistory:
    def test_nothing_counted_reads_as_no_year(self, db):
        found = analytics.loan_history(db, None)
        assert (found.years, found.year, found.months, found.items) == ([], None, [], [])

    def test_the_newest_year_is_read_when_none_is_named(self, db, lender):
        old, new = _item(db, "Old"), _item(db, "New")
        _returned_loan(db, lender, old, datetime(2016, 5, 1), datetime(2016, 5, 9))
        _returned_loan(db, lender, new, datetime(2025, 2, 1), datetime(2025, 2, 9))
        _prune_at_thirty_days(db)
        found = analytics.loan_history(db, None)
        assert [year for year, _ in found.years] == [2025, 2016]
        assert found.year == 2025
        assert [(book_id, title) for book_id, title, _ in found.items] == [(new.id, "New")]

    def test_a_named_year_reads_its_own_months(self, db, lender):
        book = _item(db)
        _returned_loan(db, lender, book, datetime(2016, 5, 1), datetime(2016, 5, 9))
        _returned_loan(db, lender, book, datetime(2016, 7, 1), datetime(2016, 7, 9), renewals=1)
        _returned_loan(db, lender, book, datetime(2025, 2, 1), datetime(2025, 2, 9))
        _prune_at_thirty_days(db)
        found = analytics.loan_history(db, 2016)
        assert found.months == [(5, analytics.Count(1, 0, 0)), (7, analytics.Count(1, 1, 0))]
        assert found.items == [(book.id, "Counted", analytics.Count(2, 1, 0))]

    def test_a_book_made_private_since_it_was_counted_goes_unnamed(self, db, lender):
        book = _item(db, "Diary")
        _returned_loan(db, lender, book, datetime(2025, 2, 1), datetime(2025, 2, 9))
        _prune_at_thirty_days(db)
        book.is_private = True
        db.commit()
        assert analytics.loan_history(db, 2025).items == [(book.id, None, analytics.Count(1, 0, 0))]

    def test_a_gone_book_is_named_by_the_title_its_purge_stored(self, db):
        gone = CirculationMonth(
            book_id=999, year=2025, month=2, title="Gone", issued=1, renewed=0, returned_late=0
        )
        db.add(gone)
        db.commit()
        assert analytics.loan_history(db, 2025).items == [(999, "Gone", analytics.Count(1, 0, 0))]

    def test_items_are_listed_most_loaned_first(self, db, lender):
        once, twice = _item(db, "Once"), _item(db, "Twice")
        _returned_loan(db, lender, once, datetime(2025, 2, 1), datetime(2025, 2, 9))
        _returned_loan(db, lender, twice, datetime(2025, 2, 1), datetime(2025, 2, 9))
        _returned_loan(db, lender, twice, datetime(2025, 6, 1), datetime(2025, 6, 9))
        _prune_at_thirty_days(db)
        assert [title for _, title, _ in analytics.loan_history(db, 2025).items] == ["Twice", "Once"]

    def test_a_private_books_pruned_loans_add_nothing_to_the_years_total(self, db, lender):
        diary, public = Book(title="Diary", is_private=True), _item(db)
        db.add(diary)
        db.commit()
        _returned_loan(db, lender, diary, datetime(2025, 3, 1), datetime(2025, 3, 10))
        _returned_loan(db, lender, public, datetime(2025, 3, 1), datetime(2025, 3, 10))
        _prune_at_thirty_days(db)
        assert analytics.loan_history(db, 2025).years == [(2025, analytics.Count(1, 0, 0))]


# ── Patrons and requests (A5) ─────────────────────────────────────────────────

YEAR = Period(date(2026, 1, 1), date(2027, 1, 1))


def _patrons(db, metric: StatisticsMetric, *, span: Period = MONTH) -> analytics.Reading:
    db.commit()
    read = analytics.family(db, StatisticsTab.PATRONS, span, None, NOW, admin=True)
    return next(tile.reading for tile in read.tiles if tile.metric is metric)


def _register(db, *patrons: dict) -> list[Patron]:
    rows = [Patron(card_number=f"C{index}", surname="Lee", **fields) for index, fields in enumerate(patrons)]
    db.add_all(rows)
    db.flush()
    return rows


def _lend_to(db, book: Book, lender, patron: Patron, *, at: datetime) -> None:
    db.add(Loan(book_id=book.id, loaned_to_patron_id=patron.id, loaned_by_user_id=lender.id, loaned_at=at))
    db.flush()


class TestSuppression:
    def test_a_cell_under_the_smallest_group_hides_with_the_smallest_cell_beside_it(self):
        assert analytics.suppress({"a": 2, "b": 7, "c": 9}) == {"a", "b"}

    def test_cells_at_the_smallest_group_or_over_are_shown(self):
        assert analytics.suppress({"a": 5, "b": 9}) == frozenset()

    def test_a_cell_of_none_is_shown(self):
        assert analytics.suppress({"a": 0, "b": 9}) == frozenset()

    def test_two_small_cells_adding_up_under_the_smallest_group_hide_a_third(self):
        assert analytics.suppress({"a": 1, "b": 1, "c": 6, "d": 8}) == {"a", "b", "c"}

    def test_two_small_cells_adding_up_to_the_smallest_group_hide_no_third(self):
        assert analytics.suppress({"a": 2, "b": 3, "c": 6}) == {"a", "b"}

    def test_a_lone_small_cell_hides_though_nothing_can_hide_beside_it(self):
        assert analytics.suppress({"a": 3}) == {"a"}

    def test_a_tie_hides_the_cell_whose_key_sorts_first(self):
        assert analytics.suppress({"a": 1, "c": 6, "b": 6}) == {"a", "b"}

    def test_a_cell_of_none_hides_beside_a_lone_small_cell(self):
        assert analytics.suppress({"a": 3, "b": 0}) == {"a", "b"}


class TestTheThresholdOnAPatronFigure:
    def test_hidden_areas_are_sent_as_one_unnamed_part_of_none(self, db):
        _register(db, *[{"postcode": "10115"}] * 6, {"postcode": "80331"})
        reading = _patrons(db, StatisticsMetric.CATCHMENT)
        hidden = analytics.HIDDEN_GROUPS
        assert (reading.parts, reading.hidden) == (((hidden, 0),), frozenset({hidden}))

    def test_a_shown_area_keeps_its_name_beside_the_hidden_ones(self, db):
        _register(db, *[{"postcode": "10115"}] * 9, *[{"postcode": "10405"}] * 6, {"postcode": "80331"})
        reading = _patrons(db, StatisticsMetric.CATCHMENT)
        assert (reading.parts, reading.value) == ((("101", 9), (analytics.HIDDEN_GROUPS, 0)), 16)

    def test_a_lone_small_area_hides_the_figure_too(self, db):
        _register(db, *[{"postcode": "10115"}] * 3)
        reading = _patrons(db, StatisticsMetric.CATCHMENT)
        assert (reading.value, reading.value_hidden) == (0, True)

    def test_a_lone_small_category_hides_the_figure_too(self, db):
        kids = PatronCategory(name="Kids", name_folded="kids", created_at=NOW)
        db.add(kids)
        db.flush()
        _register(db, *[{"category_id": kids.id}] * 3)
        reading = _patrons(db, StatisticsMetric.CARDS_BY_CATEGORY)
        assert (reading.value, reading.value_hidden, reading.parts) == (
            0,
            True,
            ((analytics.HIDDEN_GROUPS, 0),),
        )

    def test_two_areas_hiding_fewer_than_the_smallest_group_hide_the_figure_too(self, db):
        _register(db, {"postcode": "10115"}, *[{"postcode": "80331"}] * 2)
        assert _patrons(db, StatisticsMetric.CATCHMENT).value_hidden

    def test_every_card_holding_an_email_hides_both_parts(self, db):
        _register(db, *[{"email": f"p{index}@example.org"} for index in range(3)])
        reading = _patrons(db, StatisticsMetric.REACHABLE)
        assert (dict(reading.parts), reading.hidden) == (
            {"with_email": 0, "without_email": 0},
            frozenset({"with_email", "without_email"}),
        )

    def test_a_figure_repeating_a_hidden_part_is_hidden_with_it(self, db):
        _register(db, *[{}] * 6, {"email": "a@example.org"})
        reading = _patrons(db, StatisticsMetric.REACHABLE)
        assert (reading.value, reading.value_hidden) == (0, True)

    def test_a_figure_summing_its_parts_is_shown_when_they_hide(self, db):
        _register(db, *[{"postcode": "10115"}] * 6, {"postcode": "80331"})
        assert _patrons(db, StatisticsMetric.CATCHMENT).value == 7

    def test_an_item_free_figure_is_not_thresholded(self, db, lender):
        _copy(db, lender, format=BookFormat.COMIC)
        _copy(db, lender, format=BookFormat.HARDCOVER)
        db.commit()
        assert _family(db, StatisticsTab.COLLECTION, StatisticsMetric.STOCK_BY_FORMAT).hidden == frozenset()


class TestPatronFigures:
    def test_a_member_is_offered_no_patron_tab(self):
        assert StatisticsTab.PATRONS not in analytics.tabs(admin=False)

    def test_active_borrowers_count_each_patron_once(self, db, lender):
        [lee, kim] = _register(db, {}, {})
        _lend_to(db, _copy(db, lender), lender, lee, at=datetime(2026, 11, 2))
        _lend_to(db, _copy(db, lender), lender, lee, at=datetime(2026, 11, 9))
        _lend_to(db, _copy(db, lender), lender, kim, at=datetime(2026, 11, 20))
        assert _patrons(db, StatisticsMetric.ACTIVE_BORROWERS).value == 2

    def test_active_borrowers_leave_out_a_private_copys_borrower(self, db, lender):
        [lee] = _register(db, {})
        _lend_to(db, _copy(db, lender, is_private=True), lender, lee, at=datetime(2026, 11, 2))
        assert _patrons(db, StatisticsMetric.ACTIVE_BORROWERS).value == 0

    def test_a_whole_year_of_active_borrowers_is_read_from_the_years_they_borrowed(self, db):
        _counting_since(db, datetime(2025, 1, 1))
        [lee, kim] = _register(db, {}, {})
        db.add_all([BorrowerYear(patron_id=lee.id, year=2026), BorrowerYear(patron_id=kim.id, year=2025)])
        reading = _patrons(db, StatisticsMetric.ACTIVE_BORROWERS, span=YEAR)
        assert (reading.value, reading.complete) == (1, True)

    def test_a_year_before_counting_began_reads_the_loans_kept(self, db, lender):
        _counting_since(db, datetime(2026, 6, 1))
        [lee] = _register(db, {})
        db.add(BorrowerYear(patron_id=lee.id, year=2026))
        assert _patrons(db, StatisticsMetric.ACTIVE_BORROWERS, span=YEAR).value == 0

    def test_new_registrations_are_the_tallies(self, db):
        _counting_since(db, datetime(2026, 1, 1))
        tallies.count(db, tallies.Measure.ENROLLED, NOW, by=3)
        reading = _patrons(db, StatisticsMetric.NEW_REGISTRATIONS)
        assert (reading.value, reading.complete) == (3, True)

    def test_erasures_before_counting_began_read_partial(self, db):
        _counting_since(db, datetime(2026, 11, 15))
        assert _patrons(db, StatisticsMetric.ERASURES).complete is False

    def test_cards_lapsed_are_the_cards_whose_last_day_fell_in_the_period(self, db):
        _register(
            db,
            {"expires_on": date(2026, 11, 1)},
            {"expires_on": date(2026, 11, 30)},
            {"expires_on": date(2026, 12, 1)},
            {"expires_on": None},
        )
        assert _patrons(db, StatisticsMetric.CARDS_LAPSED).value == 2

    def test_cards_lapsed_sit_beside_the_cards_renewed(self, db):
        _counting_since(db, datetime(2026, 1, 1))
        tallies.count(db, tallies.Measure.RENEWED_CARD, NOW, by=6)
        assert dict(_patrons(db, StatisticsMetric.CARDS_LAPSED).parts) == {analytics.RENEWED: 6}

    def test_a_renewed_count_under_five_is_shown_as_a_library_total(self, db):
        _counting_since(db, datetime(2026, 1, 1))
        tallies.count(db, tallies.Measure.RENEWED_CARD, NOW, by=2)
        reading = _patrons(db, StatisticsMetric.CARDS_LAPSED)
        assert (dict(reading.parts), reading.hidden) == ({analytics.RENEWED: 2}, frozenset())

    def test_cards_by_category_name_the_category_and_leave_a_lapsed_card_out(self, db):
        kids = PatronCategory(name="Kids", name_folded="kids", created_at=NOW)
        db.add(kids)
        db.flush()
        _register(
            db,
            *[{"category_id": kids.id}] * 5,
            *[{}] * 6,
            {"category_id": kids.id, "expires_on": date(2026, 1, 1)},
        )
        parts = dict(_patrons(db, StatisticsMetric.CARDS_BY_CATEGORY).parts)
        assert parts == {"Kids": 5, analytics.NO_GROUP: 6}

    def test_a_postcode_area_keeps_three_characters_without_spaces(self):
        assert analytics.postcode_area(" sw1a 1aa") == "SW1"

    def test_no_postcode_is_its_own_area(self):
        assert analytics.postcode_area(None) == analytics.NO_GROUP

    def test_self_service_splits_the_valid_cards_by_account(self, db):
        _register(db, *[{}] * 5)
        parts = dict(_patrons(db, StatisticsMetric.SELF_SERVICE).parts)
        assert parts == {"with_account": 0, "without_account": 5}

    def test_fee_exempt_counts_the_exempt_valid_cards(self, db):
        _register(db, *[{"fee_exempt": True}] * 5, *[{}] * 5)
        assert _patrons(db, StatisticsMetric.FEE_EXEMPT).value == 5

    def test_an_empty_email_is_no_email(self, db):
        _register(db, *[{"email": ""}] * 5, *[{"email": "a@example.org"}] * 5)
        assert _patrons(db, StatisticsMetric.REACHABLE).value == 5


def _requests(db, *, admin: bool = True) -> analytics.Reading:
    return _family(db, StatisticsTab.REQUESTS, StatisticsMetric.APPROVAL_REQUESTS, admin=admin)


class TestApprovalRequests:
    def test_requests_filed_sit_beside_how_they_were_decided_and_the_mean_wait(self, db):
        _counting_since(db, datetime(2026, 1, 1))
        tallies.count(db, tallies.Measure.REQUEST_FILED, NOW, by=4)
        tallies.count(db, tallies.Measure.REQUEST_APPROVED, NOW, by=2)
        tallies.count(db, tallies.Measure.REQUEST_DECLINED, NOW)
        tallies.count(db, tallies.Measure.REQUEST_CANCELLED, NOW)
        tallies.count(db, tallies.Measure.DECISION_MINUTES, NOW, by=95)
        reading = _requests(db)
        assert (reading.value, dict(reading.parts)) == (
            4,
            {"approved": 2, "declined": 1, "cancelled": 1, analytics.DECISION_MINUTES: 31},
        )

    def test_no_decision_waits_no_minutes(self, db):
        _counting_since(db, datetime(2026, 1, 1))
        tallies.count(db, tallies.Measure.REQUEST_FILED, NOW)
        assert dict(_requests(db).parts)[analytics.DECISION_MINUTES] == 0

    def test_a_member_reads_the_requests_off_the_open_shelves(self, db):
        _counting_since(db, datetime(2026, 1, 1))
        db.add(TallyDay(day=date(2026, 11, 3), measure="request_filed", restricted=True, value=4))
        assert _requests(db, admin=False).value == 0


@pytest.fixture
def till(db, lender) -> User:
    """A desk taking fees in EUR, the library's zone UTC."""
    settings = [
        (SettingKey.LIBRARY_MODE, "true"),
        (SettingKey.FEES_ENABLED, "true"),
        (SettingKey.FEE_CURRENCY, "EUR"),
        (SettingKey.LIBRARY_TIME_ZONE, "UTC"),
    ]
    for key, value in settings:
        settings_store.set_value(db, key, value)
    return lender


def _payer(db, card: str = "C1") -> Patron:
    patron = Patron(card_number=card, surname="Lee", given_names="Pat")
    db.add(patron)
    db.flush()
    return patron


def _charge(db, till: User, patron: Patron, amount: int, at: datetime) -> Fee:
    fee = fees.charge_by_hand(db, patron, amount, "Lost card", till, at)
    db.commit()
    return fee


def _pay_by(
    db, till: User, patron: Patron, total: int, at: datetime, *, method=PaymentMethod.CASH, station=False
) -> Receipt:
    payment = fees.Payment(total_minor=total, method=method, request_key=f"k-{at}-{total}", fee_ids=None)
    receipt, _new = fees.pay(db, patron.id, payment, till, station, at)
    db.commit()
    return receipt


def _void(db, till: User, receipt: Receipt, at: datetime) -> None:
    fees.void(db, receipt, "Wrong patron", till, at)
    db.commit()


def _money(db, metric: StatisticsMetric, span: Period = MONTH) -> analytics.Reading:
    read = analytics.family(db, StatisticsTab.MONEY, span, None, NOW, admin=True)
    return next(tile.reading for tile in read.tiles if tile.metric is metric)


IN_NOVEMBER = datetime(2026, 11, 10, 10, 0)
IN_OCTOBER = datetime(2026, 10, 10, 10, 0)


def _found_and_paid(db, till: User, patron: Patron, amount: int, at: datetime) -> Fee:
    """A lost copy's replacement of `amount`, paid in full at `at` and found the
    same instant: all of it is due back."""
    book = Book(title="Lost")
    db.add(book)
    db.flush()
    loan = Loan(book_id=book.id, loaned_to_patron_id=patron.id, loaned_by_user_id=till.id, loaned_at=at)
    db.add(loan)
    db.flush()
    (fee,) = fees.charge_loss(db, loan, fees.Replacement(amount, ReplacementSource.TYPED), till.id, at)
    db.commit()
    _pay_by(db, till, patron, amount, at)
    fees.found(db, book, till, at)
    db.commit()
    return fee


def _give_back(
    db, till: User, fee: Fee, amount: int, at: datetime, *, method=PaymentMethod.CASH, station=False
) -> Refund:
    assert fee.patron_id is not None
    refunding = fees.Refunding(
        fee_id=fee.id, amount_minor=amount, method=method, request_key=f"r-{at}-{amount}"
    )
    refund, _new = fees.give_refund(db, fee.patron_id, refunding, till, station, at)
    db.commit()
    return refund


def _void_refund(db, till: User, refund: Refund, at: datetime) -> None:
    fees.void_refund(db, refund, "Gave too much", till, at)
    db.commit()


class TestTheMoneyTab:
    def test_a_member_is_offered_no_money_tab(self):
        assert StatisticsTab.MONEY not in analytics.tabs(admin=False)

    def test_a_member_reads_no_money_figure(self, db):
        assert analytics.family(db, StatisticsTab.MONEY, MONTH, None, NOW, admin=False).tiles == ()

    def test_fees_charged_in_the_period_are_summed_by_kind(self, db, till):
        patron = _payer(db)
        _charge(db, till, patron, 300, IN_NOVEMBER)
        _charge(db, till, patron, 500, IN_OCTOBER)
        reading = _money(db, StatisticsMetric.FEES_CHARGED)
        parts = {"overdue": 0, "manual": 300, "card_fee": 0, "replacement": 0, "processing": 0}
        assert (reading.value, dict(reading.parts)) == (300, parts)

    def test_a_fee_in_another_currency_counts_nowhere(self, db, till):
        patron = _payer(db)
        _charge(db, till, patron, 300, IN_NOVEMBER)
        settings_store.set_value(db, SettingKey.FEE_CURRENCY, "USD")
        assert _money(db, StatisticsMetric.FEES_CHARGED).value == 0

    def test_payments_are_settled_by_method_and_waivers_apart(self, db, till):
        patron = _payer(db)
        fee = _charge(db, till, patron, 1000, IN_OCTOBER)
        _pay_by(db, till, patron, 200, IN_NOVEMBER, method=PaymentMethod.CARD)
        fees.waive(db, fee, 100, "Goodwill", till, IN_NOVEMBER)
        db.commit()
        parts = dict(_money(db, StatisticsMetric.FEES_SETTLED).parts)
        assert (parts["card"], parts["cash"], parts["waived"], parts["voided"]) == (200, 0, 100, 0)

    def test_a_found_replacements_cancelled_rest_is_settled_as_waived(self, db, till):
        patron = _payer(db)
        book = Book(title="Lost")
        db.add(book)
        db.flush()
        loan = Loan(
            book_id=book.id, loaned_to_patron_id=patron.id, loaned_by_user_id=till.id, loaned_at=IN_OCTOBER
        )
        db.add(loan)
        db.flush()
        fees.charge_loss(db, loan, fees.Replacement(800, ReplacementSource.TYPED), till.id, IN_OCTOBER)
        fees.found(db, book, till, IN_NOVEMBER)
        db.commit()
        parts = dict(_money(db, StatisticsMetric.FEES_SETTLED).parts)
        assert (parts["waived"], "found" in parts) == (800, False)

    def test_a_void_counts_in_the_period_it_was_made_as_a_negative_line(self, db, till):
        patron = _payer(db)
        _charge(db, till, patron, 300, IN_OCTOBER)
        receipt = _pay_by(db, till, patron, 300, IN_OCTOBER)
        _void(db, till, receipt, IN_NOVEMBER)
        november = _money(db, StatisticsMetric.FEES_SETTLED)
        assert (november.value, dict(november.parts)["voided"]) == (-300, -300)

    def test_a_void_made_since_leaves_a_closed_period_as_it_was(self, db, till):
        patron = _payer(db)
        _charge(db, till, patron, 300, IN_OCTOBER)
        receipt = _pay_by(db, till, patron, 300, IN_OCTOBER)
        _void(db, till, receipt, IN_NOVEMBER)
        october = Period(date(2026, 10, 1), date(2026, 11, 1))
        assert _money(db, StatisticsMetric.FEES_SETTLED, october).value == 300

    def test_what_was_owed_is_read_at_the_periods_end_by_band(self, db, till):
        patron = _payer(db)
        _charge(db, till, patron, 300, IN_NOVEMBER)
        _charge(db, till, patron, 700, datetime(2026, 12, 5))
        reading = _money(db, StatisticsMetric.FEES_OUTSTANDING, Period(date(2026, 11, 1), date(2026, 11, 20)))
        assert (reading.value, dict(reading.parts)["0_30"]) == (300, 300)

    def test_the_collection_rate_nets_the_periods_voids(self, db, till):
        patron = _payer(db)
        _charge(db, till, patron, 400, IN_OCTOBER)
        receipt = _pay_by(db, till, patron, 100, IN_OCTOBER)
        _charge(db, till, patron, 400, IN_NOVEMBER)
        _pay_by(db, till, patron, 300, IN_NOVEMBER)
        _void(db, till, receipt, IN_NOVEMBER)
        assert _money(db, StatisticsMetric.FEE_COLLECTION_RATE).value == 50

    def test_a_refund_counts_in_the_period_given_as_a_negative_line_and_its_void_in_the_period_voided(
        self, db, till
    ):
        fee = _found_and_paid(db, till, _payer(db), 800, IN_OCTOBER)
        refund = _give_back(db, till, fee, 300, IN_OCTOBER)
        _void_refund(db, till, refund, IN_NOVEMBER)
        october = Period(date(2026, 10, 1), date(2026, 11, 1))
        parts = {
            span: dict(_money(db, StatisticsMetric.FEES_SETTLED, span).parts) for span in (october, MONTH)
        }
        assert (parts[october]["refunded"], parts[MONTH]["refunded"]) == (-300, 300)

    def test_the_collection_rate_nets_the_periods_refunds(self, db, till):
        patron = _payer(db)
        fee = _found_and_paid(db, till, patron, 800, IN_NOVEMBER)
        _give_back(db, till, fee, 800, IN_NOVEMBER)
        _charge(db, till, patron, 200, IN_NOVEMBER)
        assert _money(db, StatisticsMetric.FEE_COLLECTION_RATE).value == 0

    def test_nothing_charged_reads_a_collection_rate_of_zero(self, db, till):
        assert _money(db, StatisticsMetric.FEE_COLLECTION_RATE).value == 0

    def test_what_is_accruing_weighs_a_lent_copys_open_loan_alone(self, db, till, monkeypatch):
        rule = fees.set_rule(db, (None, None), FeeTermsIn(amount_minor=50, per=FeePer.DAY), till.id, NOW)
        book = _copy(db, till)
        _lend(db, book, till, at=IN_OCTOBER, due=IN_OCTOBER, returned=IN_NOVEMBER)
        _lend(db, book, till, at=IN_NOVEMBER, due=IN_NOVEMBER)
        db.query(Loan).update({Loan.fee_rule_id: rule.id})
        db.commit()
        weighed: list[list[Loan]] = []

        def weigh(_db, loans, _now) -> int:
            weighed.append(list(loans))
            return 0

        monkeypatch.setattr(fees, "accruing_in_all", weigh)
        _money(db, StatisticsMetric.FEES_ACCRUING)
        assert [[loan.returned_at for loan in loans] for loans in weighed] == [[None]]

    def test_an_admin_sees_what_is_owed_on_the_overview(self, db, till):
        assert StatisticsMetric.FEES_OUTSTANDING in {
            tile.metric for tile in analytics.overview(db, MONTH, None, NOW, admin=True).tiles
        }


class TestTheCashUp:
    def test_a_receipt_taken_on_the_day_is_listed_at_its_till(self, db, till):
        patron = _payer(db)
        _charge(db, till, patron, 300, IN_OCTOBER)
        receipt = _pay_by(db, till, patron, 300, IN_NOVEMBER, station=True)
        found = analytics.cash_up(db, IN_NOVEMBER.date())
        assert [(line.receipt, line.till) for line in found.taken] == [(receipt.id, Till.STATION)]

    def test_a_void_is_listed_on_the_day_it_was_made_and_not_on_the_day_taken(self, db, till):
        patron = _payer(db)
        _charge(db, till, patron, 300, IN_OCTOBER)
        receipt = _pay_by(db, till, patron, 300, IN_OCTOBER)
        _void(db, till, receipt, IN_NOVEMBER)
        assert [line.receipt for line in analytics.cash_up(db, IN_NOVEMBER.date()).voided] == [receipt.id]
        assert analytics.cash_up(db, IN_OCTOBER.date()).voided == ()

    def test_totals_are_per_till_and_method_taken_and_voided(self, db, till):
        patron = _payer(db)
        _charge(db, till, patron, 900, IN_OCTOBER)
        receipt = _pay_by(db, till, patron, 200, IN_NOVEMBER)
        _pay_by(db, till, patron, 300, IN_NOVEMBER + timedelta(hours=1), method=PaymentMethod.CARD)
        _void(db, till, receipt, IN_NOVEMBER + timedelta(hours=2))
        totals = analytics.cash_up(db, IN_NOVEMBER.date()).totals
        assert [(t.till, t.method, t.taken_minor, t.voided_minor) for t in totals] == [
            (Till.DESK, PaymentMethod.CASH, 200, 200),
            (Till.DESK, PaymentMethod.CARD, 300, 0),
        ]

    def test_a_refund_is_listed_on_the_day_given_and_leaves_its_tills_total(self, db, till):
        fee = _found_and_paid(db, till, _payer(db), 800, IN_OCTOBER)
        refund = _give_back(db, till, fee, 300, IN_NOVEMBER, station=True)
        found = analytics.cash_up(db, IN_NOVEMBER.date())
        assert [(line.refund, line.till, line.amount_minor) for line in found.refunded] == [
            (refund.id, Till.STATION, 300)
        ]
        assert [(t.till, t.method, t.taken_minor, t.refunded_minor) for t in found.totals] == [
            (Till.STATION, PaymentMethod.CASH, 0, 300)
        ]

    def test_a_refunds_void_is_listed_on_the_day_voided_and_puts_it_back_in_the_till(self, db, till):
        fee = _found_and_paid(db, till, _payer(db), 800, IN_OCTOBER)
        refund = _give_back(db, till, fee, 300, IN_OCTOBER)
        _void_refund(db, till, refund, IN_NOVEMBER)
        october, november = (analytics.cash_up(db, at.date()) for at in (IN_OCTOBER, IN_NOVEMBER))
        assert [line.refund for line in november.refunds_voided] == [refund.id]
        assert (october.refunds_voided, november.refunded) == ((), ())
        assert [t.refunded_minor for t in november.totals] == [-300]


class TestTheMoneyIsBoundedInTheLibrarysZone:
    """Tokyo is nine hours east of UTC: local midnight is 15:00 UTC the day before.

    A receipt at 00:30 local is stored on the UTC day before, so a day or a month
    bounded at UTC midnight would put it a day early.
    """

    def test_a_receipt_is_on_the_cash_up_of_its_local_day(self, db, till):
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "Asia/Tokyo")
        patron = _payer(db)
        _charge(db, till, patron, 900, IN_OCTOBER)
        early = _pay_by(db, till, patron, 200, datetime(2026, 11, 17, 15, 30))
        late = _pay_by(db, till, patron, 300, datetime(2026, 11, 18, 14, 30))
        taken = {day: analytics.cash_up(db, date(2026, 11, day)).taken for day in (17, 18, 19)}
        assert {day: [line.receipt for line in lines] for day, lines in taken.items()} == {
            17: [],
            18: [early.id, late.id],
            19: [],
        }

    def test_a_payment_after_local_midnight_on_the_first_is_in_the_new_month(self, db, till):
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "Asia/Tokyo")
        patron = _payer(db)
        _charge(db, till, patron, 900, IN_OCTOBER)
        _pay_by(db, till, patron, 200, datetime(2026, 10, 31, 15, 30))
        october = Period(date(2026, 10, 1), date(2026, 11, 1))
        november = _money(db, StatisticsMetric.FEES_SETTLED).value
        assert (november, _money(db, StatisticsMetric.FEES_SETTLED, october).value) == (200, 0)


# ── Hours, busy times and visits ──────────────────────────────────────────────

OCTOBER = Period(date(2026, 10, 1), date(2026, 11, 1))
#: Mondays 09:00 to 12:00. November 2026 has five Mondays.
MONDAY_MORNINGS = {"week": {"mon": [{"opens": "09:00", "closes": "12:00"}]}}


def _opening_hours(db) -> None:
    settings_store.set_json(db, SettingKey.OPENING_HOURS, MONDAY_MORNINGS)


def _hours(db, metric: StatisticsMetric, span: Period = MONTH) -> analytics.Reading:
    read = analytics.family(db, StatisticsTab.HOURS, span, None, NOW, admin=True)
    return next(tile for tile in read.tiles if tile.metric is metric).reading


def _visit_day(db, day: date, visits: int, source: VisitSource = VisitSource.HAND) -> None:
    db.add(VisitDay(day=day, visits=visits, source=source, entered_at=NOW))
    db.flush()


class TestScheduledHours:
    def test_the_month_running_reads_the_table_in_force_as_whole(self, db):
        _opening_hours(db)
        reading = _hours(db, StatisticsMetric.SCHEDULED_HOURS)
        assert (reading.value, _parts(reading), reading.complete) == (
            5 * 180,
            {"open_days": 5, "closed_days": 25},
            True,
        )

    def test_a_past_month_with_a_snapshot_reads_the_snapshot(self, db):
        _opening_hours(db)
        db.add(HoursMonth(year=2026, month=10, scheduled_minutes=600, open_days=2, closed_days=29))
        db.flush()
        reading = _hours(db, StatisticsMetric.SCHEDULED_HOURS, OCTOBER)
        assert (reading.value, reading.complete) == (600, True)

    def test_a_past_month_without_a_snapshot_is_read_from_the_table_as_partial(self, db):
        _opening_hours(db)
        reading = _hours(db, StatisticsMetric.SCHEDULED_HOURS, OCTOBER)
        assert (reading.value, reading.complete) == (4 * 180, False)

    def test_no_hours_entered_reads_partial(self, db):
        assert _hours(db, StatisticsMetric.SCHEDULED_HOURS).complete is False

    def test_loans_per_open_hour_are_issues_and_renewals_over_the_hours_in_hundredths(self, db):
        _counting_since(db, datetime(2026, 1, 1))
        _opening_hours(db)
        tallies.count(db, tallies.Measure.ISSUED, NOW, by=2)
        tallies.count(db, tallies.Measure.RENEWED, NOW)
        reading = _hours(db, StatisticsMetric.LOANS_PER_OPEN_HOUR)
        assert (reading.value, _parts(reading)) == (20, {"loans": 3, "open_minutes": 900})

    def test_loans_per_open_hour_mid_month_divide_by_the_hours_open_so_far(self, db):
        """On 10 November the month's Mondays so far are the 2nd and the 9th:
        six hours, not the fifteen the whole month will hold."""
        _counting_since(db, datetime(2026, 1, 1))
        _opening_hours(db)
        tallies.count(db, tallies.Measure.ISSUED, datetime(2026, 11, 3, 10, 0), by=3)
        tenth = datetime(2026, 11, 10, 12, 0)
        read = analytics.family(db, StatisticsTab.HOURS, MONTH, None, tenth, admin=True)
        per_hour = StatisticsMetric.LOANS_PER_OPEN_HOUR
        reading = next(tile for tile in read.tiles if tile.metric is per_hour).reading
        assert (reading.value, _parts(reading)) == (50, {"loans": 3, "open_minutes": 360})

    def test_loans_per_open_hour_with_no_hours_open_is_none(self, db):
        tallies.count(db, tallies.Measure.ISSUED, NOW, by=2)
        assert _hours(db, StatisticsMetric.LOANS_PER_OPEN_HOUR).value == 0


#: The Mondays of November 2026 before the 30th, the day `NOW` falls on.
MONDAYS = (date(2026, 11, 2), date(2026, 11, 9), date(2026, 11, 16), date(2026, 11, 23))


def _mondays_counted(db, days: tuple[date, ...] = MONDAYS) -> None:
    for day in days:
        _visit_day(db, day, 40)


class TestVisits:
    def test_days_are_read_by_how_they_were_counted(self, db):
        _visit_day(db, date(2026, 11, 2), 40, VisitSource.COUNTER)
        _visit_day(db, date(2026, 11, 3), 7)
        reading = _hours(db, StatisticsMetric.VISITS)
        assert (reading.value, _parts(reading)) == (47, {"counter": 40, "hand": 7})

    def test_every_open_day_before_today_counted_reads_whole(self, db):
        _opening_hours(db)
        _mondays_counted(db)
        assert _hours(db, StatisticsMetric.VISITS).complete is True

    def test_one_open_day_uncounted_reads_partial(self, db):
        _opening_hours(db)
        _mondays_counted(db, MONDAYS[:-1])
        assert _hours(db, StatisticsMetric.VISITS).complete is False

    def test_with_no_hours_entered_every_day_before_today_is_owed_a_count(self, db):
        _mondays_counted(db)
        assert _hours(db, StatisticsMetric.VISITS).complete is False

    def test_a_month_nobody_counted_reads_partial_not_as_nobody_coming(self, db):
        reading = _hours(db, StatisticsMetric.VISITS)
        assert (reading.value, reading.complete) == (0, False)

    def test_a_month_typed_in_whole_counts_where_the_period_holds_all_of_it(self, db):
        db.add(VisitMonth(year=2026, month=10, visits=900, entered_at=NOW))
        db.flush()
        reading = _hours(db, StatisticsMetric.VISITS, OCTOBER)
        assert (reading.value, _parts(reading)["hand"], reading.complete) == (900, 900, True)

    def test_a_month_typed_in_whole_counts_nothing_in_a_period_cutting_it(self, db):
        db.add(VisitMonth(year=2026, month=10, visits=900, entered_at=NOW))
        _visit_day(db, date(2026, 11, 2), 40)
        reading = _hours(db, StatisticsMetric.VISITS, Period(date(2026, 10, 15), date(2026, 12, 1)))
        assert (reading.value, reading.complete) == (40, False)

    def test_a_month_not_yet_reached_owes_no_count(self, db):
        _opening_hours(db)
        _mondays_counted(db)
        reading = _hours(db, StatisticsMetric.VISITS, Period(date(2026, 11, 1), date(2027, 1, 1)))
        assert reading.complete is True

    def test_a_month_its_snapshot_kept_closed_owes_no_count_though_the_table_opens_it_now(self, db):
        _opening_hours(db)
        db.add(HoursMonth(year=2026, month=10, scheduled_minutes=0, open_days=0, closed_days=31))
        db.flush()
        assert _hours(db, StatisticsMetric.VISITS, OCTOBER).complete is True

    def test_a_month_owes_as_many_days_as_its_snapshot_kept_open_not_those_the_table_opens_now(self, db):
        """October's four Mondays are counted, but five days were open then."""
        _opening_hours(db)
        db.add(HoursMonth(year=2026, month=10, scheduled_minutes=900, open_days=5, closed_days=26))
        _mondays_counted(db, (date(2026, 10, 5), date(2026, 10, 12), date(2026, 10, 19), date(2026, 10, 26)))
        assert _hours(db, StatisticsMetric.VISITS, OCTOBER).complete is False

    def test_visits_are_an_overview_tile(self, db):
        _visit_day(db, date(2026, 11, 2), 40)
        assert _tile(db, StatisticsMetric.VISITS).reading.value == 40


def _busy(
    db, hour: int, measure: tallies.Measure, value: int, *, restricted: bool = False, month: int = 10
) -> None:
    cell = {"year": 2026, "month": month, "weekday": 1, "hour": hour}
    db.add(TallyHour(**cell, measure=measure.value, restricted=restricted, value=value))
    db.flush()


def _cells(found: analytics.BusyTimes) -> dict[int, int]:
    return {cell.hour: cell.value for cell in found.cells}


class TestBusyTimes:
    def test_a_member_reads_the_desks_work_on_open_shelves_alone(self, db):
        _busy(db, 9, tallies.Measure.ISSUED, 3)
        _busy(db, 9, tallies.Measure.RETURNED, 2)
        _busy(db, 9, tallies.Measure.ISSUED, 4, restricted=True)
        _busy(db, 10, tallies.Measure.PAID, 500)
        assert _cells(analytics.busy_times(db, OCTOBER, NOW, admin=False)) == {9: 5}

    def test_an_admin_also_reads_restricted_shelves_and_payments(self, db):
        _busy(db, 9, tallies.Measure.ISSUED, 3)
        _busy(db, 9, tallies.Measure.ISSUED, 4, restricted=True)
        _busy(db, 10, tallies.Measure.PAID, 500)
        assert _cells(analytics.busy_times(db, OCTOBER, NOW, admin=True)) == {9: 7, 10: 500}

    def test_a_period_cutting_a_month_reads_the_whole_months_inside_it_as_partial(self, db):
        _counting_since(db, datetime(2026, 1, 1))
        _busy(db, 9, tallies.Measure.ISSUED, 3, month=10)
        _busy(db, 9, tallies.Measure.ISSUED, 4, month=11)
        found = analytics.busy_times(db, Period(date(2026, 10, 15), date(2026, 12, 1)), NOW, admin=True)
        assert (_cells(found), found.complete) == ({9: 4}, False)

    def test_whole_months_counted_throughout_read_whole(self, db):
        _counting_since(db, datetime(2026, 1, 1))
        assert analytics.busy_times(db, OCTOBER, NOW, admin=True).complete is True

    def test_the_usual_week_is_drawn_monday_first(self, db):
        _opening_hours(db)
        week = analytics.busy_times(db, OCTOBER, NOW, admin=False).week
        assert ([span.minutes for span in week[0]], len(week), week[1]) == ([180], 7, ())


def _req(db, metric: StatisticsMetric, *, admin: bool = True) -> analytics.Reading:
    return _family(db, StatisticsTab.REQUESTS, metric, admin=admin)


class TestThePickupAndHoldFigures:
    """REQ2 to REQ6 and REQ8, read from the tallies the lending verbs write."""

    def test_pickups_filed_are_read_by_door(self, db):
        tallies.count(db, tallies.Measure.PICKUP_FILED, NOW, tallies.Dims(detail="patron"), by=2)
        tallies.count(db, tallies.Measure.PICKUP_FILED, NOW, tallies.Dims(detail="hold"))
        reading = _req(db, StatisticsMetric.PICKUPS_FILED)
        assert (reading.value, _parts(reading)) == (3, {"hold": 1, "patron": 2})

    def test_pickup_outcomes_are_read_beside_their_whole(self, db):
        tallies.count(db, tallies.Measure.PICKUP_COLLECTED, NOW, by=3)
        tallies.count(db, tallies.Measure.PICKUP_LAPSED, NOW)
        reading = _req(db, StatisticsMetric.PICKUP_OUTCOMES)
        assert (reading.value, _parts(reading)) == (
            4,
            {"collected": 3, "cancelled": 0, "lapsed": 1, "not_found": 0},
        )

    def test_pickup_times_are_means_each_over_its_own_count(self, db):
        tallies.count(db, tallies.Measure.PICKUP_READY, NOW, by=2)
        tallies.count(db, tallies.Measure.FETCH_MINUTES, NOW, by=51)
        tallies.count(db, tallies.Measure.COLLECTED_FROM_COUNTER, NOW, by=3)
        tallies.count(db, tallies.Measure.COLLECT_MINUTES, NOW, by=30)
        reading = _req(db, StatisticsMetric.PICKUP_TIMES)
        assert (reading.value, _parts(reading)) == (
            25,
            {"ready": 2, analytics.COLLECT_MINUTES: 10, "collected_from_counter": 3},
        )

    def test_no_copy_ready_waits_no_minutes(self, db):
        tallies.count(db, tallies.Measure.PICKUP_COLLECTED, NOW)
        reading = _req(db, StatisticsMetric.PICKUP_TIMES)
        assert (reading.value, _parts(reading)[analytics.COLLECT_MINUTES]) == (0, 0)

    def test_holds_placed_sit_beside_how_they_ended_and_the_mean_wait(self, db):
        tallies.count(db, tallies.Measure.HOLD_PLACED, NOW, tallies.Dims(detail="desk"), by=5)
        tallies.count(db, tallies.Measure.HOLD_FILLED, NOW, by=2)
        tallies.count(db, tallies.Measure.WAIT_DAYS, NOW, by=9)
        tallies.count(db, tallies.Measure.HOLD_CANCELLED, NOW)
        tallies.count(db, tallies.Measure.HOLD_EXPIRED, NOW)
        reading = _req(db, StatisticsMetric.HOLDS)
        assert (reading.value, _parts(reading)) == (
            5,
            {"filled": 2, "cancelled": 1, "expired": 1, analytics.WAIT_DAYS: 4},
        )

    def test_a_hold_refilled_after_a_not_found_reads_one_fill_and_one_wait(self, db):
        tallies.count(db, tallies.Measure.HOLD_FILLED, NOW, by=2)
        tallies.count(db, tallies.Measure.WAIT_DAYS, NOW, by=11)
        tallies.count(db, tallies.Measure.HOLD_RETURNED, NOW)
        tallies.count(db, tallies.Measure.RETURNED_WAIT_DAYS, NOW, by=5)
        parts = _parts(_req(db, StatisticsMetric.HOLDS))
        assert (parts["filled"], parts[analytics.WAIT_DAYS]) == (1, 6)

    def test_a_return_whose_fill_fell_before_the_period_reads_no_fill_rather_than_a_negative(self, db):
        tallies.count(db, tallies.Measure.HOLD_RETURNED, NOW)
        tallies.count(db, tallies.Measure.RETURNED_WAIT_DAYS, NOW, by=5)
        parts = _parts(_req(db, StatisticsMetric.HOLDS))
        assert (parts["filled"], parts[analytics.WAIT_DAYS]) == (0, 0)

    def test_requests_refused_at_the_limit_are_read_by_door(self, db):
        tallies.count(db, tallies.Measure.REQUEST_LIMIT_HIT, NOW, tallies.Dims(detail="lectern"), by=2)
        assert _parts(_req(db, StatisticsMetric.REQUEST_LIMIT_HITS)) == {"lectern": 2}

    @pytest.mark.parametrize(
        "metric", [StatisticsMetric.PICKUPS_FILED, StatisticsMetric.REQUEST_LIMIT_HITS], ids=str
    )
    def test_a_figure_by_door_over_a_week_reads_partial(self, db, metric):
        _counting_since(db, datetime(2026, 1, 1))
        week = analytics.period(StatisticsPeriod.WEEK, NOW.date(), None, None)
        read = analytics.family(db, StatisticsTab.REQUESTS, week, None, NOW, admin=True)
        tile = next(tile for tile in read.tiles if tile.metric is metric)
        assert tile.reading.complete is False

    def test_a_member_reads_the_pickup_outcomes_off_the_open_shelves(self, db):
        _counting_since(db, datetime(2026, 1, 1))
        db.add(TallyDay(day=date(2026, 11, 3), measure="pickup_collected", restricted=True, value=4))
        assert _req(db, StatisticsMetric.PICKUP_OUTCOMES, admin=False).value == 0

    def test_copies_waiting_to_go_back_are_read_now_beside_the_other_inbox_lists(self, db, lender):
        back, fetch = _copy(db, lender), _copy(db, lender)
        db.add_all(
            [
                Pickup(
                    book_id=back.id,
                    loaned_to_name="Kim",
                    source=PickupSource.DESK,
                    state=PickupState.CANCELLED,
                    ready_at=NOW - timedelta(days=2),
                    closed_at=NOW - timedelta(days=1),
                ),
                Pickup(book_id=fetch.id, loaned_to_name="Kim", source=PickupSource.DESK),
            ]
        )
        reading = _req(db, StatisticsMetric.PUT_BACK)
        assert (reading.value, _parts(reading)) == (1, {"to_fetch": 1, "on_the_counter": 0})


def _queue(db, lender, waiting: int, copies: int = 1) -> int:
    """A title with `copies` held copies and `waiting` holds placed a day before `NOW`; its instance."""
    first = _copy(db, lender)
    for _ in range(copies - 1):
        _copy(db, lender, instance=first.instance)
    for _ in range(waiting):
        patron = Patron(card_number=f"Q{db.query(Patron).count()}", surname="Lee")
        db.add(patron)
        db.flush()
        db.add(
            Hold(
                instance_id=first.instance_id,
                patron_id=patron.id,
                source=HoldSource.DESK,
                placed_at=NOW - timedelta(days=1),
            )
        )
    db.flush()
    return first.instance_id


class TestTheQueueFigures:
    """REQ7, USE9 and ACQ8: waiting holds counted per title now, never per patron."""

    def test_hold_queues_count_the_holds_beside_the_titles_and_the_longest(self, db, lender):
        _queue(db, lender, waiting=2)
        _queue(db, lender, waiting=1)
        reading = _req(db, StatisticsMetric.HOLD_QUEUES)
        assert (reading.value, _parts(reading)) == (3, {"titles": 2, "longest": 2})

    def test_no_queue_is_no_longest(self, db):
        assert _parts(_req(db, StatisticsMetric.HOLD_QUEUES)) == {"titles": 0, "longest": 0}

    def test_demand_pressure_is_the_holds_per_copy_in_hundredths(self, db, lender):
        _queue(db, lender, waiting=3, copies=2)
        reading = _req(db, StatisticsMetric.DEMAND_PRESSURE)
        assert (reading.value, _parts(reading)) == (150, {"waiting": 3, "copies": 2})

    def test_a_title_is_a_buy_signal_once_its_holds_reach_the_ratio_per_copy(self, db, lender):
        _queue(db, lender, waiting=analytics.BUY_RATIO)
        _queue(db, lender, waiting=analytics.BUY_RATIO * 2 - 1, copies=2)
        reading = _req(db, StatisticsMetric.BUY_SIGNALS)
        assert (reading.value, _parts(reading)) == (1, {"titles": 2})

    def test_the_queue_table_lists_at_most_its_cap_and_counts_every_title(self, db, lender, monkeypatch):
        monkeypatch.setattr(analytics, "QUEUES_MAX", 1)
        longest = _queue(db, lender, waiting=2)
        _queue(db, lender, waiting=1)
        found = analytics.queues(db, NOW)

        assert (found.total, [row.instance_id for row in found.titles]) == (2, [longest])


class TestTheMostLentTitles:
    def test_they_are_the_public_titles_lent_most_with_their_loans(self, db, lender):
        once, thrice = _copy(db, lender, title="Once"), _copy(db, lender, title="Thrice")
        _lend(db, once, lender, at=datetime(2026, 11, 3), returned=datetime(2026, 11, 4))
        for day in (3, 5, 7):
            _lend(db, thrice, lender, at=datetime(2026, 11, day), returned=datetime(2026, 11, day + 1))

        assert analytics.most_lent_titles(db, MONTH, NOW, 10) == (("Thrice", 3), ("Once", 1))

    def test_every_copy_of_an_edition_counts_together(self, db, lender):
        first = _copy(db, lender, title="Shared")
        second = _copy(db, lender, instance=first.instance)
        _lend(db, first, lender, at=datetime(2026, 11, 3), returned=datetime(2026, 11, 4))
        _lend(db, second, lender, at=datetime(2026, 11, 3), returned=datetime(2026, 11, 4))

        assert analytics.most_lent_titles(db, MONTH, NOW, 10) == (("Shared", 2),)

    def test_a_title_whose_loans_in_the_month_were_pruned_still_lists(self, db, lender):
        _gone_month(db, _copy(db, lender, title="Pruned"), 2026, 11, issued=4)

        assert analytics.most_lent_titles(db, MONTH, NOW, 10) == (("Pruned", 4),)

    def test_a_copy_the_public_catalogue_hides_is_left_out(self, db, lender):
        hidden = (
            _copy(db, lender, title="Private", is_private=True),
            _copy(db, lender, title="Archived", collection_id=_restricted(db).id),
        )
        for book in hidden:
            _gone_month(db, book, 2026, 11, issued=5)
        _gone_month(db, _copy(db, lender, title="Shown"), 2026, 11)

        assert analytics.most_lent_titles(db, MONTH, NOW, 10) == (("Shown", 1),)

    def test_a_loan_outside_the_period_is_not_counted(self, db, lender):
        book = _copy(db, lender, title="Earlier")
        _lend(db, book, lender, at=datetime(2026, 10, 31), returned=datetime(2026, 11, 1))
        _gone_month(db, book, 2026, 10, issued=3)
        _lend(db, book, lender, at=datetime(2026, 11, 2), returned=datetime(2026, 11, 3))

        assert analytics.most_lent_titles(db, MONTH, NOW, 10) == (("Earlier", 1),)

    def test_no_more_titles_than_asked_are_listed(self, db, lender):
        for title in ("A", "B", "C"):
            _gone_month(db, _copy(db, lender, title=title), 2026, 11)

        assert analytics.most_lent_titles(db, MONTH, NOW, 2) == (("A", 1), ("B", 1))


def _replacement(db, till: User, patron: Patron, amount: int, at: datetime) -> Book:
    """A copy lost on a loan to `patron` and charged a replacement of `amount` at `at`."""
    book = Book(title="Lost")
    db.add(book)
    db.flush()
    loan = Loan(book_id=book.id, loaned_to_patron_id=patron.id, loaned_by_user_id=till.id, loaned_at=at)
    db.add(loan)
    db.flush()
    fees.charge_loss(db, loan, fees.Replacement(amount, ReplacementSource.TYPED), till.id, at)
    db.commit()
    return book


class TestTheLossFigures:
    """LOS1 to LOS3 from the tallies the lending verbs write; LOS4 live from the ledger."""

    def test_copies_lost_are_read_by_how(self, db, lender):
        tallies.count_lost(db, _copy(db, lender), NOW, None)
        tallies.count(db, tallies.Measure.LOST, NOW, tallies.Dims(detail="declared"), by=2)
        reading = _stocktake(db, StatisticsMetric.LOST)
        assert (reading.value, _parts(reading)) == (3, {"declared": 2, "not_on_loan": 1})

    def test_a_member_does_not_count_a_restricted_copy_lost(self, db, lender):
        tallies.count_lost(db, _copy(db, lender, collection_id=_restricted(db).id), NOW, None)
        assert _stocktake(db, StatisticsMetric.LOST, admin=False).value == 0

    def test_claims_made_are_read_beside_how_each_ended(self, db):
        tallies.count(db, tallies.Measure.CLAIMED, NOW, by=3)
        tallies.count(db, tallies.Measure.CLAIM_RETURNED, NOW)
        tallies.count(db, tallies.Measure.CLAIM_LOST, NOW, by=2)
        reading = _stocktake(db, StatisticsMetric.CLAIMS)
        assert (reading.value, _parts(reading)) == (3, {"returned": 1, "lost": 2, "withdrawn": 0})

    def test_copies_found_again_are_read_beside_the_copies_lost(self, db):
        tallies.count(db, tallies.Measure.FOUND, NOW, by=2)
        tallies.count(db, tallies.Measure.LOST, NOW, by=5)
        reading = _stocktake(db, StatisticsMetric.FOUND_AGAIN)
        assert (reading.value, _parts(reading)) == (2, {"lost": 5})

    def test_a_replacement_paid_and_refunded_recovers_what_was_kept(self, db, till):
        patron = _payer(db)
        fee = _found_and_paid(db, till, patron, 800, IN_NOVEMBER)
        _give_back(db, till, fee, 300, IN_NOVEMBER)
        reading = _stocktake(db, StatisticsMetric.REPLACEMENT_RECOVERED)
        assert (reading.value, _parts(reading)) == (
            500,
            {"charged": 800, "paid": 800, "voided": 0, "refunded": -300, "cancelled_found": 0},
        )

    def test_another_kind_of_fee_paid_recovers_nothing(self, db, till):
        patron = _payer(db)
        _charge(db, till, patron, 200, IN_NOVEMBER)
        _pay_by(db, till, patron, 200, IN_NOVEMBER)
        assert _stocktake(db, StatisticsMetric.REPLACEMENT_RECOVERED).value == 0

    def test_a_refund_on_another_kind_of_fee_leaves_the_replacements_recovered_alone(self, db, till):
        """Written as a row: `fees.give_refund` refunds a found replacement alone today (Q186)."""
        fee = _charge(db, till, _payer(db), 300, IN_NOVEMBER)
        db.add(
            Refund(
                patron_id=fee.patron_id,
                fee_id=fee.id,
                currency=fee.currency,
                amount_minor=150,
                method=PaymentMethod.CASH,
                given_at=IN_NOVEMBER,
                given_by_user_id=till.id,
                request_key="r-manual",
            )
        )
        db.commit()
        reading = _stocktake(db, StatisticsMetric.REPLACEMENT_RECOVERED)
        assert (reading.value, _parts(reading)["refunded"]) == (0, 0)

    def test_a_replacement_payment_voided_counts_in_the_period_voided_as_a_negative_line(self, db, till):
        patron = _payer(db)
        _replacement(db, till, patron, 600, IN_OCTOBER)
        receipt = _pay_by(db, till, patron, 600, IN_OCTOBER)
        _void(db, till, receipt, IN_NOVEMBER)
        reading = _stocktake(db, StatisticsMetric.REPLACEMENT_RECOVERED)
        assert (reading.value, _parts(reading)["voided"]) == (-600, -600)

    def test_a_void_on_another_kind_of_fee_leaves_the_replacements_recovered_alone(self, db, till):
        patron = _payer(db)
        _charge(db, till, patron, 200, IN_OCTOBER)
        receipt = _pay_by(db, till, patron, 200, IN_OCTOBER)
        _void(db, till, receipt, IN_NOVEMBER)
        reading = _stocktake(db, StatisticsMetric.REPLACEMENT_RECOVERED)
        assert (reading.value, _parts(reading)["voided"]) == (0, 0)

    def test_a_replacement_cancelled_by_a_find_is_read_apart_from_what_was_paid(self, db, till):
        patron = _payer(db)
        book = _replacement(db, till, patron, 700, IN_NOVEMBER)
        fees.found(db, book, till, IN_NOVEMBER)
        reading = _stocktake(db, StatisticsMetric.REPLACEMENT_RECOVERED)
        assert (reading.value, _parts(reading)["cancelled_found"]) == (0, 700)

    def test_a_member_reads_no_replacement_figure(self, db):
        read = analytics.family(db, StatisticsTab.STOCKTAKE, MONTH, None, NOW, admin=False)
        assert StatisticsMetric.REPLACEMENT_RECOVERED not in {tile.metric for tile in read.tiles}


def _discovery(db, metric: StatisticsMetric, *, admin: bool = True) -> analytics.Reading:
    return _family(db, StatisticsTab.CATALOGUE, metric, admin=admin)


def _found_nothing(db, detail: str = "public", by: int = 1) -> None:
    tallies.count(db, tallies.Measure.SEARCH_EMPTY, NOW, tallies.Dims(detail=detail), by=by)


def _kept(db, term: str | None, days: int, first_day: date = date(2026, 11, 2)) -> None:
    digest = f"{term}{days}".ljust(64, "0")
    db.add(SearchTerm(digest=digest, term=term, first_day=first_day, last_day=first_day, days=days))


class TestDiscovery:
    def test_virtual_visits_read_the_catalogue_sessions_counted(self, db):
        tallies.count(db, tallies.Measure.CATALOGUE_SESSION, NOW, by=3)
        assert _hours(db, StatisticsMetric.VIRTUAL_VISITS).value == 3

    def test_catalogue_searches_read_beside_the_records_opened(self, db):
        tallies.count(db, tallies.Measure.SEARCH, NOW, tallies.Dims(detail="public"), by=2)
        tallies.count(db, tallies.Measure.SEARCH, NOW, tallies.Dims(detail="lectern"))
        tallies.count(db, tallies.Measure.RECORD_VIEW, NOW, tallies.Dims(detail="public"), by=5)
        reading = _discovery(db, StatisticsMetric.CATALOGUE_SEARCHES)
        assert (reading.value, _parts(reading)) == (3, {"record_views": 5})

    def test_an_admin_reads_the_kept_terms_the_most_searched_first(self, db):
        _found_nothing(db, by=4)
        _kept(db, "moby dick", 3)
        _kept(db, "dune", 5)
        reading = _discovery(db, StatisticsMetric.EMPTY_SEARCHES)
        assert (reading.value, reading.parts) == (4, (("dune", 5), ("moby dick", 3)))

    def test_a_members_read_carries_the_count_and_no_term(self, db):
        _found_nothing(db, by=4)
        _kept(db, "moby dick", 3)
        reading = _discovery(db, StatisticsMetric.EMPTY_SEARCHES, admin=False)
        assert (reading.value, reading.parts) == (4, ())

    def test_a_term_kept_under_two_digests_is_listed_once_with_its_most_days(self, db):
        """A changed `SECRET_KEY` gives a kept term a second digest."""
        _kept(db, "dune", 5)
        _kept(db, "dune", 3)
        assert _discovery(db, StatisticsMetric.EMPTY_SEARCHES).parts == (("dune", 5),)

    def test_a_term_still_held_by_its_digest_is_not_listed(self, db):
        _kept(db, None, 2)
        assert _discovery(db, StatisticsMetric.EMPTY_SEARCHES).parts == ()

    def test_a_term_past_the_window_is_not_listed_though_not_yet_deleted(self, db):
        _kept(db, "dune", 5, first_day=NOW.date() - tallies.TERM_KEPT)
        assert _discovery(db, StatisticsMetric.EMPTY_SEARCHES).parts == ()

    def test_availability_asks_read_the_asks_counted(self, db):
        tallies.count(db, tallies.Measure.AVAILABILITY_ASK, NOW, by=2)
        assert _discovery(db, StatisticsMetric.AVAILABILITY_ASKS).value == 2

    def test_protocol_use_reads_the_requests_beside_the_refused(self, db):
        tallies.count_protocol(db, tallies.Protocol.SRU, refused=False, at=NOW)
        tallies.count_protocol(db, tallies.Protocol.OAI, refused=True, at=NOW)
        reading = _discovery(db, StatisticsMetric.PROTOCOL_USE)
        assert (reading.value, _parts(reading)) == (2, {"refused": 1})

    def test_lookups_read_each_source_with_what_it_found_and_where_it_failed(self, db):
        answers = [("dnb", tallies.LookupAnswer.FOUND), ("dnb", tallies.LookupAnswer.FAILED)]
        tallies.count_lookup(db, answers, NOW)
        reading = _discovery(db, StatisticsMetric.LOOKUPS)
        assert (reading.value, _parts(reading)) == (2, {"dnb": 2, "dnb.found": 1, "dnb.failed": 1})


def _month_row(measure: tallies.Measure, value: int, *, year: int = 2025, **dims) -> TallyMonth:
    """A month row of `year` as `tallies.count` files it, under the dimensions given."""
    row = _restricted_issue()
    row.year, row.measure, row.value, row.restricted = year, measure, value, False
    for name, dim in dims.items():
        setattr(row, name, dim)
    return row


class TestTheYearCounts:
    def test_issues_and_renewals_are_loans_under_the_collection_and_format_of_the_event(self, db):
        db.add_all(
            [
                _month_row(tallies.Measure.ISSUED, 3, collection_id=7, format="ebook"),
                _month_row(tallies.Measure.RENEWED, 2, collection_id=7, format="ebook"),
                _month_row(tallies.Measure.ISSUED, 4, collection_id=7, format="", restricted=True),
                _month_row(tallies.Measure.ISSUED, 9, year=2024, collection_id=7, format=""),
            ]
        )
        db.commit()
        counts = analytics.year_counts(db, 2025, NOW)
        assert (counts.loans, counts.issued, counts.renewed) == (
            (analytics.LoanCell(7, "", 4), analytics.LoanCell(7, "ebook", 5)),
            7,
            2,
        )

    def test_withdrawn_and_lost_copies_both_leave_and_an_addition_is_not_a_loan(self, db):
        db.add_all(
            [
                _month_row(tallies.Measure.ADDED, 5),
                _month_row(tallies.Measure.WITHDRAWN, 2),
                _month_row(tallies.Measure.LOST, 1),
            ]
        )
        db.commit()
        counts = analytics.year_counts(db, 2025, NOW)
        assert (counts.added, counts.left, counts.loans) == (5, 3, ())


# ── Digital lending (design 4.10) ─────────────────────────────────────────────


def _dig(db, metric: StatisticsMetric, *, admin: bool = True) -> analytics.Reading:
    return _family(db, StatisticsTab.DIGITAL, metric, admin=admin)


def _file(
    db, lender, basis: RightsBasis | None = RightsBasis.LICENSED, copies: int | None = 1, **fields
) -> Book:
    """A copy carrying a file lent on `basis`, `copies` at once where it is licensed."""
    book = _copy(db, lender, format=BookFormat.EBOOK, **fields)
    rights: dict[str, object] = {}
    if basis is not None:
        rights = {"rights_basis": basis, "attested_at": datetime(2026, 1, 1)}
        rights |= {"copies_held": copies} if basis is RightsBasis.LICENSED else {}
    db.add(DigitalCopy(book_id=book.id, store_path=f"{book.id}.epub", **rights))
    db.flush()
    return book


def _file_loan(
    db,
    book: Book,
    lender,
    started: datetime,
    *,
    ends: datetime | None = None,
    given_back: datetime | None = None,
    **fields,
) -> DigitalLoan:
    loan = DigitalLoan(
        book_id=book.id,
        borrower_user_id=lender.id,
        started_at=started,
        ends_at=ends or started + timedelta(days=14),
        given_back_at=given_back,
        **fields,
    )
    db.add(loan)
    db.flush()
    return loan


def _counted(db, measure: tallies.Measure, detail: str = tallies.NONE_CODE, by: int = 1) -> None:
    tallies.count(db, measure, NOW, tallies.Dims(detail=detail), by=by)


class TestTheFileLoans:
    def test_loans_counted_read_beside_those_given_back_and_those_that_ran_out(self, db, lender):
        _counting_since(db, datetime(2026, 1, 1))
        _counted(db, tallies.Measure.FILE_LENT, "licensed", by=3)
        _counted(db, tallies.Measure.FILE_GIVEN_BACK, "returned")
        book = _file(db, lender)
        _file_loan(db, book, lender, datetime(2026, 10, 27))
        _file_loan(db, book, lender, datetime(2026, 10, 29), given_back=datetime(2026, 11, 2))
        _file_loan(db, book, lender, datetime(2026, 11, 25))

        reading = _dig(db, StatisticsMetric.FILE_LOANS)

        parts = {"given_back": 1, "ran_out": 1}
        assert (reading.value, _parts(reading), reading.complete) == (3, parts, True)

    def test_loans_read_partial_where_the_loans_kept_do_not_reach_back_to_the_period(self, db, lender):
        _counting_since(db, datetime(2026, 1, 1))
        circulation.set_retention(db, 10, circulation.removable(db, 10, NOW), NOW)
        assert _dig(db, StatisticsMetric.FILE_LOANS).complete is False

    def test_turnaways_read_the_borrows_refused(self, db):
        _counted(db, tallies.Measure.FILE_TURNAWAY, "licensed", by=2)
        assert _dig(db, StatisticsMetric.FILE_TURNAWAYS).value == 2

    def test_loans_by_basis_read_each_basis(self, db):
        _counted(db, tallies.Measure.FILE_LENT, "public_domain", by=2)
        _counted(db, tallies.Measure.FILE_LENT, "licensed")
        reading = _dig(db, StatisticsMetric.FILE_LOANS_BY_BASIS)
        assert (reading.value, _parts(reading)) == (3, {"public_domain": 2, "licensed": 1})


class TestTheFileSaturation:
    def test_a_file_is_full_on_a_day_every_place_it_grants_was_taken_at_once(self, db, lender):
        book = _file(db, lender, copies=2)
        _file(db, lender, RightsBasis.PUBLIC_DOMAIN)
        _file_loan(db, book, lender, datetime(2026, 11, 3, 10), given_back=datetime(2026, 11, 3, 14))
        _file_loan(db, book, lender, datetime(2026, 11, 3, 12), given_back=datetime(2026, 11, 3, 16))

        reading = _dig(db, StatisticsMetric.FILE_SATURATION)

        assert (reading.value, _parts(reading)) == (1, {"files": 1, "full_days": 1, "file_days": 30})

    def test_a_loan_given_back_as_the_next_begins_leaves_its_place_free(self, db, lender):
        book = _file(db, lender, copies=2)
        _file_loan(db, book, lender, datetime(2026, 11, 5, 10), given_back=datetime(2026, 11, 5, 12))
        _file_loan(db, book, lender, datetime(2026, 11, 5, 12), given_back=datetime(2026, 11, 5, 14))
        assert _dig(db, StatisticsMetric.FILE_SATURATION).value == 0

    def test_a_full_stretch_across_midnight_counts_both_days(self, db, lender):
        book = _file(db, lender)
        _file_loan(db, book, lender, datetime(2026, 11, 9, 22), given_back=datetime(2026, 11, 10, 2))
        assert _parts(_dig(db, StatisticsMetric.FILE_SATURATION))["full_days"] == 2


class TestTheFileSaturationTable:
    def test_it_lists_each_limited_file_the_most_days_full_first(self, db, lender):
        roomy = _file(db, lender, copies=2, title="Roomy")
        busy = _file(db, lender, title="Busy")
        _file(db, lender, RightsBasis.PUBLIC_DOMAIN, title="Open")
        _file_loan(db, roomy, lender, datetime(2026, 11, 3, 10), given_back=datetime(2026, 11, 3, 14))
        _file_loan(db, busy, lender, datetime(2026, 11, 9, 22), given_back=datetime(2026, 11, 10, 2))

        found = analytics.file_saturation(db, MONTH, NOW, admin=True)

        rows = [(row.title, row.copies, row.full_days) for row in found.files]
        assert (rows, found.days, found.total) == ([("Busy", 1, 2), ("Roomy", 2, 0)], 30, 2)

    def test_a_member_asking_one_day_is_listed_no_file(self, db, lender):
        _file_loan(db, _file(db, lender), lender, datetime(2026, 11, 30, 9))
        found = analytics.file_saturation(db, Period(date(2026, 11, 30), date(2026, 12, 1)), NOW, admin=False)
        assert (found.files, found.complete) == ((), False)


class TestTheFileDelivery:
    def test_downloads_read_beside_the_loans_and_the_links_that_closed_unused(self, db, lender):
        _counted(db, tallies.Measure.FILE_DOWNLOAD, by=4)
        _counted(db, tallies.Measure.FILE_LENT, "licensed", by=2)
        book = _file(db, lender, RightsBasis.PUBLIC_DOMAIN)
        _file_loan(db, book, lender, datetime(2026, 11, 10))
        _file_loan(db, book, lender, datetime(2026, 11, 20), given_back=datetime(2026, 11, 20, 2))
        _file_loan(db, book, lender, datetime(2026, 11, 11), downloads=1)
        _file_loan(db, book, lender, datetime(2026, 11, 12), lcp_licence_id="lic", lcp_licence="{}")
        _file_loan(db, book, lender, datetime(2026, 11, 29, 18))

        reading = _dig(db, StatisticsMetric.FILE_DELIVERY)

        assert (reading.value, _parts(reading)) == (4, {"loans": 2, "unused": 2})

    def test_a_link_opened_before_the_period_and_closing_in_it_is_read_in_it(self, db, lender):
        book = _file(db, lender, RightsBasis.PUBLIC_DOMAIN)
        _file_loan(db, book, lender, datetime(2026, 10, 31, 12))
        assert _parts(_dig(db, StatisticsMetric.FILE_DELIVERY))["unused"] == 1


class TestTheReaderAppsAndLicences:
    def test_reader_app_use_reads_each_feed_document(self, db):
        _counted(db, tallies.Measure.FEED_REQUEST, "start")
        _counted(db, tallies.Measure.FEED_REQUEST, "lendable", by=3)
        reading = _dig(db, StatisticsMetric.READER_APP_USE)
        assert (reading.value, _parts(reading)) == (4, {"start": 1, "lendable": 3})

    def test_lcp_licences_issued_read_beside_how_those_closed_closed(self, db):
        _counted(db, tallies.Measure.LCP_ISSUED, by=2)
        _counted(db, tallies.Measure.LCP_CLOSED, "revoked")
        _counted(db, tallies.Measure.LCP_CLOSED, "returned", by=2)
        reading = _dig(db, StatisticsMetric.LCP_LICENCES)
        assert (reading.value, _parts(reading)) == (2, {"revoked": 1, "returned": 2})


class TestTheFilesHeld:
    def test_files_held_read_by_basis_leaving_out_a_file_with_none_and_a_copy_not_owned(self, db, lender):
        _file(db, lender, RightsBasis.PUBLIC_DOMAIN)
        _file(db, lender, RightsBasis.PUBLIC_DOMAIN)
        _file(db, lender)
        _file(db, lender, None)
        _file(db, lender, ownership=OwnershipStatus.WITHDRAWN)

        reading = _dig(db, StatisticsMetric.FILES_HELD)

        assert (reading.value, _parts(reading)) == (3, {"licensed": 1, "public_domain": 2})

    def test_a_member_reads_the_whole_digital_tab(self, db):
        read = analytics.family(db, StatisticsTab.DIGITAL, MONTH, None, NOW, admin=False)
        assert {tile.metric for tile in read.tiles} == {
            StatisticsMetric.FILE_LOANS,
            StatisticsMetric.FILE_TURNAWAYS,
            StatisticsMetric.FILE_SATURATION,
            StatisticsMetric.FILE_DELIVERY,
            StatisticsMetric.FILE_LOANS_BY_BASIS,
            StatisticsMetric.READER_APP_USE,
            StatisticsMetric.LCP_LICENCES,
            StatisticsMetric.FILES_HELD,
        }


class TestARestrictedFile:
    """decisions.md, *A restricted collection*, on the Digital tab's live reads, read from the loans kept."""

    @pytest.mark.parametrize(("admin", "expected"), [(True, 1), (False, 0)])
    def test_its_loan_reaches_an_admins_figures_and_no_members(self, db, lender, admin, expected):
        book = _file(db, lender, collection_id=_restricted(db).id)
        _file_loan(db, book, lender, datetime(2026, 11, 2))

        saturation = _dig(db, StatisticsMetric.FILE_SATURATION, admin=admin)
        read = {
            "ran_out": _parts(_dig(db, StatisticsMetric.FILE_LOANS, admin=admin))["ran_out"],
            "full": saturation.value,
            "files": _parts(saturation)["files"],
            "unused": _parts(_dig(db, StatisticsMetric.FILE_DELIVERY, admin=admin))["unused"],
            "held": _dig(db, StatisticsMetric.FILES_HELD, admin=admin).value,
            "listed": analytics.file_saturation(db, MONTH, NOW, admin=admin).total,
        }

        assert read == dict.fromkeys(read, expected)


# ── Devices and printing (design 4.11, DEV2, DEV4 to DEV7) ────────────────────


def _at_station(db, measure: tallies.Measure, station_id: int, by: int, detail: str = "") -> None:
    tallies.count(db, measure, NOW, tallies.Dims(station_id=station_id, detail=detail), by=by)


class TestDeviceUptime:
    def test_a_devices_share_is_of_the_time_it_was_joined_and_one_never_seen_reads_0(self, db, lender):
        seen = _station_called(db, lender, "Front")
        _station_called(db, lender, "Back")
        _at_station(db, tallies.Measure.DEVICE_ONLINE, seen, 12 * 3600)
        reading = _devices(db, StatisticsMetric.DEVICE_UPTIME)
        assert (reading.value, _parts(reading)) == (25, {"Back": 0, "Front": 50})

    def test_two_devices_sharing_a_label_read_as_one(self, db, lender):
        seen = _station_called(db, lender, "Front")
        _station_called(db, lender, "Front")
        _at_station(db, tallies.Measure.DEVICE_ONLINE, seen, 12 * 3600)
        reading = _devices(db, StatisticsMetric.DEVICE_UPTIME)
        assert (reading.value, _parts(reading)) == (25, {"Front": 25})

    def test_a_member_does_not_read_device_uptime(self):
        assert analytics.readable_by(StatisticsMetric.DEVICE_UPTIME, admin=False) is False

    def test_the_strip_reads_each_day_of_the_month_up_to_today(self, db, lender):
        station = _station(db, lender, kind=StationKind.VISITOR, enrolled_at=NOW - timedelta(days=2))
        day = tallies.Dims(station_id=station.id, detail="29")
        tallies.count(db, tallies.Measure.DEVICE_ONLINE, NOW - timedelta(days=1), day, by=21600)
        found = analytics.device_uptime(db, MONTH, NOW)
        shares = found.devices[0].shares
        assert (found.first, len(shares), shares[-3:]) == (date(2026, 11, 1), 30, (0, 25, 0))

    def test_the_strip_lists_lecterns_alone(self, db, lender):
        lectern = _station(db, lender, kind=StationKind.VISITOR)
        _station(db, lender, kind=StationKind.STATION)
        found = analytics.device_uptime(db, MONTH, NOW)
        assert [device.station_id for device in found.devices] == [lectern.id]


class TestLecternUse:
    def test_sign_ins_searches_and_requests_at_a_lectern_are_read_and_the_rest_left_out(self, db):
        _counted(db, tallies.Measure.SIGN_IN, "lectern", by=2)
        _counted(db, tallies.Measure.SIGN_IN, "public")
        _counted(db, tallies.Measure.SEARCH, "lectern", by=3)
        _counted(db, tallies.Measure.PICKUP_FILED, "lectern")
        _counted(db, tallies.Measure.HOLD_PLACED, "patron")
        _counted(db, tallies.Measure.LECTERN_REQUEST)
        reading = _devices(db, StatisticsMetric.LECTERN_USE)
        assert (reading.value, _parts(reading)) == (2, {"searches": 3, "requests": 2})


class TestPrintVolume:
    def test_jobs_read_by_role_beside_by_hand_lapsed_and_the_mean_wait(self, db):
        _counted(db, tallies.Measure.PRINTED, "pickup_slip", by=2)
        _counted(db, tallies.Measure.PRINTED, "spine_label")
        _counted(db, tallies.Measure.PRINT_WAIT_MINUTES, "pickup_slip", by=9)
        _counted(db, tallies.Measure.PRINTED_BY_HAND, "pickup_slip")
        _counted(db, tallies.Measure.PRINT_LAPSED, "spine_label")
        reading = _devices(db, StatisticsMetric.PRINT_VOLUME)
        assert (reading.value, _parts(reading)) == (
            3,
            {"pickup_slip": 2, "spine_label": 1, "by_hand": 1, "lapsed": 1, "wait_minutes": 3},
        )


#: Mondays 09:00 to 18:00 in UTC, so `NOW`, a Monday noon, falls open.
MONDAY_DAYTIME = {"week": {"mon": [{"opens": "09:00", "closes": "18:00"}]}}


class TestPrinterOffline:
    @pytest.fixture
    def open_now(self, db):
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "UTC")
        settings_store.set_json(db, SettingKey.OPENING_HOURS, MONDAY_DAYTIME)

    def _away(self, db, lender, *printers: str, **fields) -> int:
        """A station "Front" last seen ten minutes ago, two minutes of it counted away, with `printers`."""
        station = _station(db, lender, last_seen_at=NOW - timedelta(minutes=10), **fields)
        station.label = "Front"
        db.add_all(Printer(station_id=station.id, name=name, paper="a4") for name in printers)
        _at_station(db, tallies.Measure.DEVICE_AWAY_OPEN, station.id, 120)
        return station.id

    def test_a_printer_reads_its_stations_counted_minutes_and_the_gap_it_is_away_in_now(
        self, db, lender, open_now
    ):
        self._away(db, lender, "Slips")
        reading = _devices(db, StatisticsMetric.PRINTER_OFFLINE)
        assert _parts(reading) == {"Front / Slips": 10}

    def test_a_station_with_two_printers_counts_its_minutes_once(self, db, lender, open_now):
        self._away(db, lender, "Slips", "Labels")
        reading = _devices(db, StatisticsMetric.PRINTER_OFFLINE)
        assert (reading.value, _parts(reading)) == (10, {"Front / Labels": 10, "Front / Slips": 10})

    def test_the_gap_of_a_station_whose_pass_ran_out_ends_with_the_pass(self, db, lender, open_now):
        self._away(db, lender, "Slips", expires_at=NOW - timedelta(minutes=4))
        reading = _devices(db, StatisticsMetric.PRINTER_OFFLINE)
        assert _parts(reading) == {"Front / Slips": 6}

    def test_with_no_opening_hours_it_reads_no_value_and_is_marked_partial(self, db, lender):
        self._away(db, lender, "Slips")
        reading = _devices(db, StatisticsMetric.PRINTER_OFFLINE)
        assert (reading.withheld, reading.complete) == (True, False)

    def test_a_member_does_not_read_printer_offline(self):
        assert analytics.readable_by(StatisticsMetric.PRINTER_OFFLINE, admin=False) is False


class TestVisitorDevices:
    def test_lecterns_joined_read_beside_those_revoked_and_the_passes_that_ran_out(self, db, lender):
        _counted(db, tallies.Measure.DEVICE_JOINED, StationKind.VISITOR.value, by=2)
        _counted(db, tallies.Measure.DEVICE_JOINED, StationKind.STATION.value)
        _counted(db, tallies.Measure.DEVICE_REVOKED, StationKind.VISITOR.value)
        ended = NOW - timedelta(hours=1)
        _station(db, lender, kind=StationKind.VISITOR, expires_at=ended)
        _station(
            db, lender, kind=StationKind.VISITOR, expires_at=ended, revoked_at=ended - timedelta(hours=1)
        )
        _station(db, lender, kind=StationKind.VISITOR, expires_at=NOW + timedelta(hours=1))
        reading = _devices(db, StatisticsMetric.VISITOR_DEVICES)
        assert (reading.value, _parts(reading)) == (2, {"revoked": 1, "passes_ended": 1})
