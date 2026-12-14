"""Tests for fees.py: what a late loan owes, which rule a loan follows, and
the append only rule writes.

The routes over these are `tests/routers/test_fees.py`. The index and the
CHECKs are driven here on whichever engine the run is on, so the pipeline's
Postgres job drives them there too.
"""

import ast
import contextlib
import json
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import fees
import patrons
import settings_store
from database import engine
from enums import FeeKind, FeePer, PaymentMethod, ReplacementSource, SettingKey, SettlementKind
from models import (
    FEE_AMOUNT_MAX_MINOR,
    FEE_MAX_MINOR,
    AppendOnlyRefused,
    Book,
    CardFeeRule,
    Fee,
    FeeRule,
    FeeSettlement,
    Loan,
    Patron,
    PatronCategory,
    Receipt,
    Refund,
    TallyMonth,
    User,
)
from schemas.fees import CardFeeTermsIn, FeeTermsIn
from tests.corpus import application_sources
from tests.helpers import rendered_records

TREE_GUARDS = {"TestNothingRewritesTheLedgerInBulk": ("application_sources",)}

VIENNA = ZoneInfo("Europe/Vienna")
UTC_ZONE = ZoneInfo("UTC")
#: Due on Monday 2 March 2026, 13:00 in Vienna.
DUE = datetime(2026, 3, 2, 12, 0)
NOW = datetime(2026, 3, 1, 9, 0)


def closed_on_sundays(day: date) -> bool:
    return day.weekday() == 6


def never_closed(_day: date) -> bool:
    return False


def rule(**terms) -> FeeRule:
    """A charging rule of 50 minor units a day unless `terms` say otherwise."""
    shape = {"amount_minor": 50, "per": FeePer.DAY, "grace_days": 0, "skip_closed_days": False} | terms
    return FeeRule(**shape)


def owed(fee_rule: FeeRule, end: datetime, zone: ZoneInfo = VIENNA, closed=never_closed, already: int = 0):
    return fees.charge(fee_rule, DUE, end, zone, closed, already_minor=already)


class TestCharge:
    def test_a_return_on_the_due_date_at_23_59_owes_nothing(self):
        assert owed(rule(), datetime(2026, 3, 2, 22, 59)) == fees.Charge(0, 0, 0)

    def test_a_return_just_past_local_midnight_is_one_late_day(self):
        assert owed(rule(), datetime(2026, 3, 2, 23, 1)) == fees.Charge(50, 1, 1)

    def test_the_late_day_is_a_date_in_the_library_zone_not_in_utc(self):
        """23:30 UTC is still the due date in UTC and the next day in Vienna."""
        end = datetime(2026, 3, 2, 23, 30)
        assert owed(rule(), end, zone=UTC_ZONE).late_days == 0
        assert owed(rule(), end, zone=VIENNA).late_days == 1

    def test_a_grace_of_three_over_five_late_days_charges_two(self):
        assert owed(rule(grace_days=3), DUE + timedelta(days=5)) == fees.Charge(100, 5, 2)

    @pytest.mark.parametrize(("late", "weeks"), [(1, 1), (7, 1), (8, 2), (14, 2), (15, 3)])
    def test_a_weekly_rule_charges_each_started_week(self, late, weeks):
        weekly = rule(per=FeePer.WEEK, amount_minor=200)
        assert owed(weekly, DUE + timedelta(days=late)).amount_minor == 200 * weeks

    def test_a_cap_bounds_what_one_loan_is_charged(self):
        assert owed(rule(cap_minor=200), DUE + timedelta(days=10)).amount_minor == 200

    @pytest.mark.parametrize(("already", "left"), [(0, 200), (150, 50), (200, 0), (300, 0)])
    def test_the_cap_counts_what_the_loan_was_already_charged(self, already, left):
        assert owed(rule(cap_minor=200), DUE + timedelta(days=10), already=already).amount_minor == left

    def test_without_a_cap_already_charged_changes_nothing(self):
        assert owed(rule(), DUE + timedelta(days=10), already=10_000).amount_minor == 500

    def test_closed_days_count_unless_the_rule_skips_them(self):
        """Tuesday 3 to Monday 9 March: seven late days, one of them a Sunday."""
        end = DUE + timedelta(days=7)
        assert owed(rule(), end, closed=closed_on_sundays) == fees.Charge(350, 7, 7)
        assert owed(rule(skip_closed_days=True), end, closed=closed_on_sundays) == fees.Charge(300, 6, 6)

    def test_a_free_rule_owes_nothing_and_still_counts_the_late_days(self):
        free = FeeRule(amount_minor=None)
        assert owed(free, DUE + timedelta(days=4)) == fees.Charge(0, 4, 0)


K, C, OTHER = 1, 2, 9
#: Rules for keys this patron and this copy never have, present in every case
#: below so a lookup reaching past its own keys would find one.
NOISE = {(OTHER, None), (None, OTHER), (OTHER, OTHER), (K, OTHER), (OTHER, C)}
ALL = {(K, C), (K, None), (None, C), (None, None)}


class TestTermsFor:
    """One case per row of the design's precedence table, in its order."""

    @pytest.mark.parametrize(
        ("exempt", "category", "collection", "present", "expected"),
        [
            (True, K, C, ALL, None),
            (False, None, None, {(None, None)}, (None, None)),
            (False, None, None, set(), None),
            (False, None, C, {(None, C), (None, None)}, (None, C)),
            (False, None, C, {(None, None)}, (None, None)),
            (False, None, C, set(), None),
            (False, K, None, {(K, None), (None, None)}, (K, None)),
            (False, K, None, {(None, None)}, (None, None)),
            (False, K, None, set(), None),
            (False, K, C, ALL, (K, C)),
            (False, K, C, ALL - {(K, C)}, (K, None)),
            (False, K, C, {(None, C), (None, None)}, (None, C)),
            (False, K, C, {(None, None)}, (None, None)),
            (False, K, C, set(), None),
        ],
    )
    def test_the_mark_then_the_category_then_the_collection_then_the_default(
        self, exempt, category, collection, present, expected
    ):
        rules = [FeeRule(category_id=key[0], collection_id=key[1]) for key in present | NOISE]
        found = fees.terms_for(rules, exempt, category, collection)
        assert (None if found is None else (found.category_id, found.collection_id)) == expected

    def test_a_free_rule_stops_the_lookup(self):
        free = FeeRule(category_id=K, collection_id=None, amount_minor=None)
        charging = FeeRule(category_id=None, collection_id=C, amount_minor=500)
        assert fees.terms_for([charging, free], False, K, C) is free


def _category(db, name: str = "Child") -> PatronCategory:
    category = PatronCategory(name=name, created_at=NOW)
    db.add(category)
    db.commit()
    return category


def _current(db) -> set[tuple[int | None, int | None]]:
    return {(each.category_id, each.collection_id) for each in fees.current_rules(db)}


CHARGING = FeeTermsIn(amount_minor=50, per=FeePer.DAY)


class TestTheRuleWrites:
    def test_a_change_supersedes_the_current_rule_and_inserts_the_new_one(self, db, admin):
        first = fees.set_rule(db, (None, None), CHARGING, admin["user"]["id"], NOW)
        second = fees.set_rule(db, (None, None), FeeTermsIn(), admin["user"]["id"], NOW + timedelta(hours=1))
        db.commit()
        db.refresh(first)
        assert first.superseded_at == NOW + timedelta(hours=1)
        assert [each.id for each in fees.current_rules(db)] == [second.id]
        assert second.amount_minor is None

    def test_a_third_change_leaves_the_first_rules_stamp_where_it_was(self, db, admin):
        first = fees.set_rule(db, (None, None), CHARGING, admin["user"]["id"], NOW)
        fees.set_rule(db, (None, None), FeeTermsIn(), admin["user"]["id"], NOW + timedelta(hours=1))
        fees.set_rule(db, (None, None), CHARGING, admin["user"]["id"], NOW + timedelta(hours=2))
        db.commit()
        db.refresh(first)
        assert first.superseded_at == NOW + timedelta(hours=1)

    def test_a_removal_supersedes_with_no_successor(self, db, admin):
        fees.set_rule(db, (None, C), CHARGING, admin["user"]["id"], NOW)
        fees.set_rule(db, (None, None), CHARGING, admin["user"]["id"], NOW)
        fees.remove_rule(db, (None, C), NOW)
        db.commit()
        assert _current(db) == {(None, None)}
        assert len(db.scalars(select(FeeRule)).all()) == 2

    def test_a_deleted_collection_supersedes_every_rule_naming_it(self, db, admin):
        category = _category(db)
        for key in [(None, C), (category.id, C), (None, None), (None, OTHER)]:
            fees.set_rule(db, key, CHARGING, admin["user"]["id"], NOW)
        fees.collection_gone(db, C, NOW)
        db.commit()
        assert _current(db) == {(None, None), (None, OTHER)}


class TestTheIndexHoldsOneCurrentRulePerKey:
    @pytest.mark.parametrize("collection_id", [None, C])
    def test_two_current_rules_for_one_key_are_refused(self, db, collection_id):
        category = _category(db)
        for _ in range(2):
            db.add(FeeRule(category_id=category.id, collection_id=collection_id, created_at=NOW))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    def test_two_current_default_rules_are_refused(self, db):
        """Null on both sides, which a plain unique index would let repeat."""
        db.add_all([FeeRule(created_at=NOW), FeeRule(created_at=NOW)])
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    @pytest.mark.parametrize("category", [True, False])
    def test_two_current_card_fee_rules_for_one_category_are_refused(self, db, category):
        category_id = _category(db).id if category else None
        db.add_all([CardFeeRule(category_id=category_id, created_at=NOW) for _ in range(2)])
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()

    def test_a_superseded_rule_leaves_its_key_free(self, db):
        db.add_all([FeeRule(created_at=NOW, superseded_at=NOW), FeeRule(created_at=NOW)])
        db.commit()
        assert len(fees.current_rules(db)) == 1


class TestTheChecks:
    @pytest.mark.parametrize(
        "terms",
        [
            {"amount_minor": None, "cap_minor": 100},
            {"amount_minor": None, "per": "day"},
            {"amount_minor": None, "grace_days": 0},
            {"amount_minor": 50, "per": None, "grace_days": 0, "skip_closed_days": False},
            {"amount_minor": 50, "per": "month", "grace_days": 0, "skip_closed_days": False},
            {"amount_minor": 0, "per": "day", "grace_days": 0, "skip_closed_days": False},
            {"amount_minor": 50, "per": "day", "grace_days": 31, "skip_closed_days": False},
        ],
    )
    def test_a_rule_of_the_wrong_shape_is_refused_by_the_database(self, db, terms):
        db.add(FeeRule(created_at=NOW, **terms))
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


class TestRetire:
    def test_a_category_in_use_is_refused_with_the_count_and_changes_nothing(self, db, admin):
        category = _category(db)
        db.add_all([Patron(card_number=f"C{n}", surname="Pat", category_id=category.id) for n in range(2)])
        fees.set_rule(db, (category.id, None), CHARGING, admin["user"]["id"], NOW)
        db.commit()
        assert fees.retire(db, category, NOW) == 2
        assert category.retired_at is None
        assert _current(db) == {(category.id, None)}

    def test_retiring_supersedes_the_rules_of_that_category_alone(self, db, admin):
        child, staff = _category(db), _category(db, "Staff")
        for key in [(child.id, None), (child.id, C), (staff.id, None), (None, None)]:
            fees.set_rule(db, key, CHARGING, admin["user"]["id"], NOW)
        assert fees.retire(db, child, NOW) == 0
        db.commit()
        assert child.retired_at == NOW
        assert _current(db) == {(staff.id, None), (None, None)}


class TestInForce:
    @pytest.fixture
    def charging(self, db) -> None:
        for key, value in [
            (SettingKey.LIBRARY_MODE, "true"),
            (SettingKey.FEES_ENABLED, "true"),
            (SettingKey.FEE_CURRENCY, "EUR"),
            (SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna"),
        ]:
            settings_store.set_value(db, key, value)

    def test_library_mode_the_switch_a_currency_and_a_zone_charge(self, db, charging):
        assert fees.in_force(db)

    @pytest.mark.parametrize(
        ("key", "value"),
        [
            (SettingKey.LIBRARY_MODE, "false"),
            (SettingKey.FEES_ENABLED, "false"),
            (SettingKey.FEE_CURRENCY, ""),
            (SettingKey.FEE_CURRENCY, "XXX"),
            (SettingKey.LIBRARY_TIME_ZONE, ""),
            (SettingKey.LIBRARY_TIME_ZONE, "Mars/Olympus"),
        ],
    )
    def test_any_one_missing_charges_nothing(self, db, charging, key, value):
        settings_store.set_value(db, key, value)
        assert not fees.in_force(db)


def _late_loan(db, admin, amount_minor: int) -> Loan:
    """A loan due at `DUE` under a daily rule of `amount_minor`, with fees in force."""
    for key, value in [
        (SettingKey.LIBRARY_MODE, "true"),
        (SettingKey.FEES_ENABLED, "true"),
        (SettingKey.FEE_CURRENCY, "EUR"),
        (SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna"),
    ]:
        settings_store.set_value(db, key, value)
    terms = FeeTermsIn(amount_minor=amount_minor, per=FeePer.DAY)
    rule = fees.set_rule(db, (None, None), terms, admin["user"]["id"], NOW)
    patron = Patron(card_number="C1", surname="Lee", given_names="Pat")
    book = Book(title="Long gone")
    db.add_all([patron, book])
    db.flush()
    loan = Loan(
        book_id=book.id,
        loaned_to_patron_id=patron.id,
        loaned_by_user_id=admin["user"]["id"],
        loaned_at=DUE - timedelta(days=14),
        due_at=DUE,
        fee_rule_id=rule.id,
    )
    db.add(loan)
    db.flush()
    return loan


class TestTheServersZone:
    """`fees.server_zone`, what the library profile's editor offers while no
    zone is stored (owner, Q239 of ticket 848)."""

    def test_tz_names_it(self, monkeypatch):
        monkeypatch.setenv("TZ", ":Europe/Vienna")
        assert fees.server_zone() == ZoneInfo("Europe/Vienna")

    def test_a_tz_naming_no_zone_falls_to_the_zone_localtime_links_to(self, monkeypatch, tmp_path):
        link = tmp_path / "localtime"
        link.symlink_to("/usr/share/zoneinfo/Asia/Tokyo")
        monkeypatch.setenv("TZ", "Mars/Olympus")
        monkeypatch.setattr(fees, "_LOCALTIME", link)
        assert fees.server_zone() == ZoneInfo("Asia/Tokyo")

    def test_neither_gives_utc(self, monkeypatch, tmp_path):
        monkeypatch.delenv("TZ", raising=False)
        monkeypatch.setattr(fees, "_LOCALTIME", tmp_path / "absent")
        assert fees.server_zone() == ZoneInfo("UTC")


class TestFreeze:
    def test_a_fee_past_the_columns_ceiling_is_written_at_the_ceiling(self, db, admin):
        """An uncapped rule over decades would otherwise fail the return on `ck_fees_amount`."""
        loan = _late_loan(db, admin, FEE_AMOUNT_MAX_MINOR)
        fee = fees.freeze(db, loan, DUE + timedelta(days=FEE_MAX_MINOR // FEE_AMOUNT_MAX_MINOR + 2))
        db.commit()
        assert fee is not None
        assert fee.amount_minor == FEE_MAX_MINOR

    def test_until_counts_the_late_days_to_it_and_charges_them_at_now(self, db, admin):
        loan = _late_loan(db, admin, 50)
        now = DUE + timedelta(days=10)
        fee = fees.freeze(db, loan, now, until=DUE + timedelta(days=3))
        db.commit()
        assert fee is not None
        assert (fee.late_days, fee.amount_minor, fee.charged_at) == (3, 150, now)

    def test_the_late_fee_is_recorded_on_commit_by_its_id(self, db, admin):
        loan = _late_loan(db, admin, 50)
        with rendered_records() as records:
            fee = fees.freeze(db, loan, DUE + timedelta(days=3))
            db.commit()
        assert fee is not None
        [charged] = [r for r in records if r["event"] == "fee.charged"]
        assert charged["fee_id"] == fee.id


@pytest.fixture
def desk(db, admin) -> User:
    """The admin as a row, with fees in force in EUR."""
    for key, value in [
        (SettingKey.LIBRARY_MODE, "true"),
        (SettingKey.FEES_ENABLED, "true"),
        (SettingKey.FEE_CURRENCY, "EUR"),
        (SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna"),
    ]:
        settings_store.set_value(db, key, value)
    return db.get(User, admin["user"]["id"])


def _patron(db, card: str = "C1") -> Patron:
    patron = Patron(card_number=card, surname="Lee", given_names="Pat")
    db.add(patron)
    db.flush()
    return patron


def _charged(db, desk: User, patron: Patron, amount: int, days_ago: int = 0) -> Fee:
    fee = fees.charge_by_hand(db, patron, amount, "Lost card", desk, NOW - timedelta(days=days_ago))
    db.commit()
    return fee


def _pay(db, desk: User, patron: Patron, total: int, key: str = "k-1", fee_ids=None, at: datetime = NOW):
    payment = fees.Payment(total_minor=total, method=PaymentMethod.CASH, request_key=key, fee_ids=fee_ids)
    receipt, new = fees.pay(db, patron.id, payment, desk, False, at)
    db.commit()
    return receipt, new


def _left(db, *fee_list: Fee) -> list[int]:
    owing = fees.owing_of(db, [fee.id for fee in fee_list])
    return [owing[fee.id].owed_minor for fee in fee_list]


class TestTheBalance:
    def test_it_is_each_amount_less_what_was_paid_and_waived(self, db, desk):
        patron = _patron(db)
        older, newer = _charged(db, desk, patron, 300, days_ago=2), _charged(db, desk, patron, 200)
        _pay(db, desk, patron, 100)
        fees.waive(db, newer, 50, "Goodwill", desk, NOW)
        db.commit()
        assert fees.total_owed(fees.balance(db, patron.id)) == 350
        assert _left(db, older, newer) == [200, 150]

    def test_a_voided_receipt_counts_for_nothing(self, db, desk):
        patron = _patron(db)
        fee = _charged(db, desk, patron, 300)
        receipt, _new = _pay(db, desk, patron, 300)
        fees.void(db, receipt, "Wrong patron", desk, NOW)
        db.commit()
        assert _left(db, fee) == [300]

    def test_another_patrons_fees_are_not_in_it(self, db, desk):
        patron, other = _patron(db), _patron(db, "C2")
        _charged(db, desk, other, 500)
        assert fees.balance(db, patron.id) == []


def _limit(db, minor: int | None) -> None:
    settings_store.set_value(db, SettingKey.FEE_BLOCK_AT_MINOR, "" if minor is None else str(minor))
    db.commit()


class TestTheBlock:
    def test_a_balance_at_the_limit_blocks(self, db, desk):
        patron = _patron(db)
        _charged(db, desk, patron, 500)
        _limit(db, 500)
        assert fees.at_the_limit(db, patron.id)

    def test_a_balance_one_below_the_limit_does_not_block(self, db, desk):
        patron = _patron(db)
        _charged(db, desk, patron, 499)
        _limit(db, 500)
        assert not fees.at_the_limit(db, patron.id)

    def test_no_limit_never_blocks(self, db, desk):
        patron = _patron(db)
        _charged(db, desk, patron, FEE_MAX_MINOR)
        _limit(db, None)
        assert not fees.at_the_limit(db, patron.id)

    def test_what_was_paid_is_not_counted(self, db, desk):
        patron = _patron(db)
        _charged(db, desk, patron, 500)
        _pay(db, desk, patron, 1)
        _limit(db, 500)
        assert not fees.at_the_limit(db, patron.id)

    def test_an_open_late_loans_estimate_is_not_counted(self, db, desk, admin):
        rule = fees.set_rule(db, (None, None), CHARGING, admin["user"]["id"], NOW)
        patron = _patron(db)
        book = Book(title="Still out")
        db.add(book)
        db.flush()
        db.add(
            Loan(
                book_id=book.id,
                loaned_to_patron_id=patron.id,
                loaned_by_user_id=admin["user"]["id"],
                loaned_at=NOW - timedelta(days=60),
                due_at=NOW - timedelta(days=30),
                fee_rule_id=rule.id,
            )
        )
        _limit(db, 1)
        assert not fees.at_the_limit(db, patron.id)

    def test_with_fees_switched_off_nothing_blocks_and_the_debt_is_still_owed(self, db, desk):
        patron = _patron(db)
        _charged(db, desk, patron, 500)
        _limit(db, 500)
        settings_store.set_value(db, SettingKey.FEES_ENABLED, "false")
        db.commit()
        assert (fees.at_the_limit(db, patron.id), fees.owes(db, patron.id)) == (False, True)

    def test_a_settled_balance_owes_nothing(self, db, desk):
        patron = _patron(db)
        _charged(db, desk, patron, 500)
        _pay(db, desk, patron, 500)
        assert not fees.owes(db, patron.id)

    def test_outside_library_mode_nothing_is_owed(self, db, desk):
        patron = _patron(db)
        _charged(db, desk, patron, 500)
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        db.commit()
        assert not fees.owes(db, patron.id)

    def test_a_limit_row_no_route_could_write_is_no_limit(self, db, desk):
        settings_store.set_value(db, SettingKey.FEE_BLOCK_AT_MINOR, "5.00")
        assert fees.block_at(db) is None


class TestPay:
    def test_a_payment_goes_to_the_oldest_fee_first(self, db, desk):
        patron = _patron(db)
        older, newer = _charged(db, desk, patron, 300, days_ago=2), _charged(db, desk, patron, 200)
        _pay(db, desk, patron, 400)
        assert _left(db, older, newer) == [0, 100]

    def test_a_payment_naming_a_fee_goes_to_that_fee_alone(self, db, desk):
        patron = _patron(db)
        older, newer = _charged(db, desk, patron, 300, days_ago=2), _charged(db, desk, patron, 200)
        _pay(db, desk, patron, 200, fee_ids=[newer.id])
        assert _left(db, older, newer) == [300, 0]

    def test_more_than_is_owed_is_refused_and_writes_nothing(self, db, desk):
        patron = _patron(db)
        _charged(db, desk, patron, 300)
        with pytest.raises(fees.Unprocessable) as refused:
            _pay(db, desk, patron, 301)
        db.rollback()
        assert refused.value.code == "overpaid"
        assert db.query(Receipt).count() == 0

    def test_one_request_key_twice_is_one_receipt(self, db, desk):
        patron = _patron(db)
        fee = _charged(db, desk, patron, 300)
        first, first_new = _pay(db, desk, patron, 100, key="same")
        again, again_new = _pay(db, desk, patron, 100, key="same")
        assert (again.id, first_new, again_new) == (first.id, True, False)
        assert _left(db, fee) == [200]

    def test_a_key_another_patrons_receipt_carries_is_refused(self, db, desk):
        patron, other = _patron(db), _patron(db, "C2")
        _charged(db, desk, patron, 300)
        _charged(db, desk, other, 300)
        _pay(db, desk, patron, 100, key="same")
        with pytest.raises(fees.Conflict):
            _pay(db, desk, other, 100, key="same")

    def test_a_named_fee_of_another_patron_is_refused(self, db, desk):
        patron, other = _patron(db), _patron(db, "C2")
        _charged(db, desk, patron, 300)
        theirs = _charged(db, desk, other, 300)
        with pytest.raises(fees.Unprocessable) as refused:
            _pay(db, desk, patron, 100, fee_ids=[theirs.id])
        assert refused.value.code == "fee_not_owed"


class TestWaive:
    def test_without_an_amount_it_forgives_all_that_is_left(self, db, desk):
        patron = _patron(db)
        fee = _charged(db, desk, patron, 300)
        _pay(db, desk, patron, 100)
        fees.waive(db, fee, None, "Hardship", desk, NOW)
        db.commit()
        assert _left(db, fee) == [0]

    def test_more_than_is_left_is_refused(self, db, desk):
        patron = _patron(db)
        fee = _charged(db, desk, patron, 300)
        _pay(db, desk, patron, 100)
        with pytest.raises(fees.Unprocessable):
            fees.waive(db, fee, 201, "Hardship", desk, NOW)

    def test_a_settled_fee_is_a_conflict(self, db, desk):
        patron = _patron(db)
        fee = _charged(db, desk, patron, 300)
        _pay(db, desk, patron, 300)
        with pytest.raises(fees.Conflict):
            fees.waive(db, fee, None, "Hardship", desk, NOW)


class TestVoid:
    def test_a_receipt_is_voided_once(self, db, desk):
        patron = _patron(db)
        _charged(db, desk, patron, 300)
        receipt, _new = _pay(db, desk, patron, 300)
        fees.void(db, receipt, "Wrong patron", desk, NOW)
        db.commit()
        with pytest.raises(fees.Conflict):
            fees.void(db, receipt, "Again", desk, NOW)

    def test_a_receipt_still_named_that_paid_an_anonymised_fee_is_refused(self, db, desk):
        patron = _patron(db)
        paid_off = _charged(db, desk, patron, 100, days_ago=60)
        part_paid = _charged(db, desk, patron, 300, days_ago=59)
        receipt, _new = _pay(db, desk, patron, 200, at=NOW - timedelta(days=50))
        fees.waive(db, part_paid, None, "Hardship", desk, NOW - timedelta(days=10))
        fees.anonymise_settled_before(db, NOW - timedelta(days=30), NOW)
        db.commit()
        db.expire_all()
        assert (paid_off.patron_id, receipt.patron_id) == (None, patron.id)

        with pytest.raises(fees.Conflict) as refused:
            fees.void(db, receipt, "Wrong patron", desk, NOW)
        db.rollback()

        assert (refused.value.code, _left(db, paid_off)) == ("receipt_anonymised", [0])


class TestHandCharge:
    def test_it_is_recorded_on_commit_by_amount_and_never_by_its_reason_or_the_patron(self, db, desk):
        patron = Patron(card_number="CARD-QX93", surname="Zebulonsky", given_names="Pat")
        db.add(patron)
        db.flush()

        with rendered_records() as records:
            fee = fees.charge_by_hand(db, patron, 250, "Shelved in the QZ7 aquarium", desk, NOW)
            written_before = [r["event"] for r in records]
            db.commit()

        [charged] = [r for r in records if r["event"] == "fee.charged"]
        assert "fee.charged" not in written_before
        assert (charged["fee_id"], charged["amount_minor"], charged["currency"]) == (fee.id, 250, "EUR")
        for marker in ("QZ7", "CARD-QX93", "Zebulonsky"):
            assert marker not in json.dumps(records)

    def test_it_is_refused_while_fees_are_not_in_force(self, db, desk):
        settings_store.set_value(db, SettingKey.FEES_ENABLED, "false")
        with pytest.raises(fees.Conflict):
            fees.charge_by_hand(db, _patron(db), 100, "Lost card", desk, NOW)


class TestTheLedgerChecks:
    """What the database refuses whatever path writes the row."""

    def test_a_waiver_without_a_reason_is_refused(self, db, desk):
        fee = _charged(db, desk, _patron(db), 300)
        db.add(
            FeeSettlement(
                fee_id=fee.id, kind=SettlementKind.WAIVER, amount_minor=1, at=NOW, by_user_id=desk.id
            )
        )
        with pytest.raises(IntegrityError, match="ck_fee_settlements_kind_columns"):
            db.commit()

    def test_a_hand_charge_with_a_blank_reason_is_refused(self, db, desk):
        patron = _patron(db)
        db.add(
            Fee(
                patron_id=patron.id,
                kind=FeeKind.MANUAL,
                currency="EUR",
                amount_minor=1,
                reason=" ",
                charged_at=NOW,
            )
        )
        with pytest.raises(IntegrityError, match="ck_fees_kind_columns"):
            db.commit()

    def test_a_card_fee_naming_a_loan_is_refused(self, db, desk):
        rule = _card_rule(db, desk, 2000)
        patron = _patron(db)
        book = Book(title="Lent")
        db.add(book)
        db.flush()
        loan = Loan(
            book_id=book.id,
            loaned_to_patron_id=patron.id,
            loaned_by_user_id=desk.id,
            loaned_at=NOW,
            due_at=DUE,
        )
        db.add(loan)
        db.flush()
        db.add(
            Fee(
                patron_id=patron.id,
                loan_id=loan.id,
                kind=FeeKind.CARD_FEE,
                currency="EUR",
                amount_minor=2000,
                card_fee_rule_id=rule.id,
                charged_at=NOW,
            )
        )
        with pytest.raises(IntegrityError, match="ck_fees_kind_columns"):
            db.commit()

    def test_a_payment_naming_no_receipt_is_refused(self, db, desk):
        fee = _charged(db, desk, _patron(db), 300)
        db.add(
            FeeSettlement(
                fee_id=fee.id, kind=SettlementKind.PAYMENT, amount_minor=1, at=NOW, by_user_id=desk.id
            )
        )
        with pytest.raises(IntegrityError, match="ck_fee_settlements_kind_columns"):
            db.commit()

    def test_a_void_without_a_reason_is_refused(self, db, desk):
        patron = _patron(db)
        _charged(db, desk, patron, 300)
        receipt, _new = _pay(db, desk, patron, 300)
        receipt.voided_at, receipt.voided_by_user_id = NOW, desk.id
        with pytest.raises(IntegrityError, match="ck_receipts_void"):
            db.commit()

    def test_a_stored_settlement_is_never_edited(self, db, desk):
        patron = _patron(db)
        _charged(db, desk, patron, 300)
        _pay(db, desk, patron, 300)
        settlement = db.query(FeeSettlement).one()
        settlement.amount_minor = 1
        with pytest.raises(AppendOnlyRefused):
            db.commit()

    def test_a_stored_receipts_total_is_never_edited(self, db, desk):
        patron = _patron(db)
        _charged(db, desk, patron, 300)
        receipt, _new = _pay(db, desk, patron, 300)
        receipt.total_minor = 1
        with pytest.raises(AppendOnlyRefused):
            db.commit()

    @pytest.mark.parametrize("ledger", [Receipt, FeeSettlement])
    def test_a_stored_ledger_row_is_never_deleted(self, db, desk, ledger):
        patron = _patron(db)
        _charged(db, desk, patron, 300)
        _pay(db, desk, patron, 300)
        db.delete(db.query(ledger).one())
        with pytest.raises(AppendOnlyRefused):
            db.commit()


#: The modules that may write a ledger table in bulk, which fires no mapper
#: event: taking the patron or the loan off a fee, and the patron off a receipt.
#: No module deletes one, and none writes a settlement.
BULK_LEDGER_WRITES = {
    ("fees.py", "update", "Fee"),
    ("fees.py", "update", "Receipt"),
    ("lending.py", "update", "Fee"),
    ("patrons.py", "update", "Fee"),
    ("patrons.py", "update", "Receipt"),
}
LEDGER_CLASSES = {"Fee", "Receipt", "FeeSettlement"}


def _ledger_writes(tree: ast.AST) -> Iterator[tuple[str, str]]:
    """Each `update` or `delete` call naming a ledger class, as its first
    argument (`update(Fee)`) or in its receiver (`db.query(Receipt).delete()`,
    `Fee.__table__.update()`). Raw SQL text is not read."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name):
            verb, reached = node.func.id, node.args[:1]
        elif isinstance(node.func, ast.Attribute):
            verb, reached = node.func.attr, [node.func.value, *node.args[:1]]
        else:
            continue
        if verb not in ("update", "delete"):
            continue
        for name in {n.id for part in reached for n in ast.walk(part) if isinstance(n, ast.Name)}:
            if name in LEDGER_CLASSES:
                yield verb, name


class TestNothingRewritesTheLedgerInBulk:
    def test_the_bulk_writes_of_a_ledger_table_are_the_retention_and_the_erasure(self):
        """Every module of the application, tests and migrations excepted."""
        found = {
            (relative, verb, name)
            for relative, source in application_sources().items()
            for verb, name in _ledger_writes(ast.parse(source))
        }
        assert found == BULK_LEDGER_WRITES


class TestLedgerRetention:
    CUTOFF = NOW - timedelta(days=30)

    def _anonymise(self, db) -> None:
        fees.anonymise_settled_before(db, self.CUTOFF, NOW)
        db.commit()
        db.expire_all()

    def test_a_fee_settled_before_the_cutoff_and_its_receipt_lose_the_patron(self, db, desk):
        patron = _patron(db)
        fee = _charged(db, desk, patron, 300, days_ago=60)
        receipt, _new = _pay(db, desk, patron, 300, at=NOW - timedelta(days=50))
        self._anonymise(db)
        assert (db.get(Fee, fee.id).patron_id, db.get(Fee, fee.id).anonymised_at) == (None, NOW)
        assert (db.get(Receipt, receipt.id).patron_id, db.get(Receipt, receipt.id).total_minor) == (None, 300)

    def test_a_fee_still_owed_keeps_its_patron_and_so_does_its_receipt(self, db, desk):
        patron = _patron(db)
        fee = _charged(db, desk, patron, 300, days_ago=60)
        receipt, _new = _pay(db, desk, patron, 100, at=NOW - timedelta(days=50))
        self._anonymise(db)
        assert db.get(Fee, fee.id).patron_id == patron.id
        assert db.get(Receipt, receipt.id).patron_id == patron.id

    def test_a_fee_settled_after_the_cutoff_keeps_its_patron(self, db, desk):
        patron = _patron(db)
        fee = _charged(db, desk, patron, 300, days_ago=60)
        _pay(db, desk, patron, 300, at=NOW - timedelta(days=10))
        self._anonymise(db)
        assert db.get(Fee, fee.id).patron_id == patron.id


def _at_once(*work: Callable[[Session], str]) -> list[str]:
    """Run each settlement on its own Session, all at once, committing each
    that is not refused: what each answered, or the code it was refused with."""

    def one(settle: Callable[[Session], str]) -> str:
        with Session(bind=engine, autoflush=False) as session:
            try:
                answer = settle(session)
            except (fees.Unprocessable, fees.Conflict) as refused:
                session.rollback()
                return refused.code
            session.commit()
            return answer

    with ThreadPoolExecutor(len(work)) as pool:
        return sorted(pool.map(one, work))


def _paying(patron_id: int, desk_id: int, total: int, key: str) -> Callable[[Session], str]:
    def settle(session: Session) -> str:
        by = session.get(User, desk_id)
        assert by is not None
        payment = fees.Payment(total_minor=total, method=PaymentMethod.CASH, request_key=key)
        _receipt, new = fees.pay(session, patron_id, payment, by, False, NOW)
        return "new" if new else "again"

    return settle


def _paid_and_found(db, desk: User, patron: Patron, amount: int) -> tuple[Fee, Receipt]:
    """A replacement of `amount`, paid in full on one receipt, whose copy was
    then found: all of it is due back (`fees.refund_due`)."""
    fee = Fee(
        patron_id=patron.id,
        kind=FeeKind.REPLACEMENT,
        currency="EUR",
        amount_minor=amount,
        charged_at=NOW,
        charged_by_user_id=desk.id,
        replacement_source=ReplacementSource.TYPED,
    )
    db.add(fee)
    db.commit()
    receipt, _new = _pay(db, desk, patron, amount, key="paid", fee_ids=[fee.id])
    fee.found_at = NOW
    db.commit()
    return fee, receipt


def _refunding(patron_id: int, desk_id: int, fee_id: int, amount: int, key: str) -> Callable[[Session], str]:
    def give(session: Session) -> str:
        by = session.get(User, desk_id)
        assert by is not None
        refunding = fees.Refunding(
            fee_id=fee_id, amount_minor=amount, method=PaymentMethod.CASH, request_key=key
        )
        _refund, new = fees.give_refund(session, patron_id, refunding, by, False, NOW)
        return "new" if new else "again"

    return give


def _refunded_on(db, fee: Fee) -> int:
    """What the refunds not voided gave back on this fee."""
    given = db.scalar(
        select(func.sum(Refund.amount_minor)).where(Refund.fee_id == fee.id, Refund.voided_at.is_(None))
    )
    return int(given or 0)


class TestTwoDesksAtOnce:
    """`fees.hold_patron`: two settlements of one patron's fees, each started
    before the other wrote, meet in order. Each waits for the other at its
    balance read; under the lock the second never gets there, so the wait
    times out and the first goes on alone. In the pipeline's Postgres
    selection, where READ COMMITTED would let both read the bill unpaid."""

    @pytest.fixture(autouse=True)
    def both_read_first(self, monkeypatch) -> None:
        both = threading.Barrier(2, timeout=2)
        real = fees._owing

        def owing_once_both_are_here(db: Session, criterion: ColumnElement[bool]) -> list[fees.Owing]:
            with contextlib.suppress(threading.BrokenBarrierError):
                both.wait()
            return real(db, criterion)

        monkeypatch.setattr(fees, "_owing", owing_once_both_are_here)

    def test_one_request_key_sent_twice_at_once_is_one_receipt(self, db, desk):
        patron = _patron(db)
        fee = _charged(db, desk, patron, 300)

        answers = _at_once(*(_paying(patron.id, desk.id, 100, "same") for _ in range(2)))

        assert (answers, db.query(Receipt).count(), _left(db, fee)) == (["again", "new"], 1, [200])

    def test_two_payments_at_once_never_take_more_than_is_owed(self, db, desk):
        patron = _patron(db)
        fee = _charged(db, desk, patron, 300)

        answers = _at_once(*(_paying(patron.id, desk.id, 200, key) for key in ("one", "two")))

        assert (answers, _left(db, fee)) == (["new", "overpaid"], [100])

    def test_an_erasure_and_a_payment_at_once_never_settle_past_the_amount(self, db, desk):
        patron = _patron(db)
        fee = _charged(db, desk, patron, 300)

        def erasing(session: Session) -> str:
            patrons.erase(session, [patron.id], NOW)
            return "erased"

        _at_once(erasing, _paying(patron.id, desk.id, 200, "pay"))

        settled = db.scalar(
            select(func.sum(FeeSettlement.amount_minor)).where(FeeSettlement.fee_id == fee.id)
        )
        assert settled == 300

    def test_two_desks_charging_one_card_fee_at_once_charge_it_once(self, db, desk):
        _card_rule(db, desk, 2000)
        desk_id, patron_id = desk.id, _patron(db).id
        db.commit()

        def charging(session: Session) -> str:
            by, patron = session.get(User, desk_id), session.get(Patron, patron_id)
            assert by is not None
            assert patron is not None
            fees.charge_card_fee(session, patron, by, NOW)
            return "charged"

        answers = _at_once(charging, charging)

        assert (answers, db.query(Fee).count()) == (["card_fee_open", "charged"], 1)

    def test_two_refunds_at_once_never_give_back_more_than_is_due(self, db, desk):
        patron = _patron(db)
        fee, _receipt = _paid_and_found(db, desk, patron, 1000)

        answers = _at_once(*(_refunding(patron.id, desk.id, fee.id, 700, key) for key in ("one", "two")))

        assert (answers, _refunded_on(db, fee)) == (["new", fees.OVER_REFUND], 700)

    def test_a_refund_and_a_void_of_its_receipt_at_once_never_give_back_more_than_was_kept(self, db, desk):
        """Either may go first: the refund, and the void is refused, or the
        void, and the refund finds nothing due."""
        patron = _patron(db)
        fee, receipt = _paid_and_found(db, desk, patron, 1000)
        desk_id, receipt_id = desk.id, receipt.id

        def voiding(session: Session) -> str:
            by, paid = session.get(User, desk_id), session.get(Receipt, receipt_id)
            assert by is not None
            assert paid is not None
            fees.void(session, paid, "Card declined", by, NOW)
            return "voided"

        answers = _at_once(_refunding(patron.id, desk_id, fee.id, 1000, "one"), voiding)

        kept = fees.owing_of(db, [fee.id])[fee.id].paid_minor
        assert answers in (["new", "refunded"], [fees.OVER_REFUND, "voided"])
        assert _refunded_on(db, fee) <= kept


# ── The yearly card fee ──────────────────────────────────────────────────────

#: Today in Vienna at `NOW`.
TODAY = date(2026, 3, 1)
#: Still 28 February in UTC, already `TODAY` in Vienna.
LATE_ON_28_FEBRUARY = datetime(2026, 2, 28, 23, 30)


def _card_rule(db, desk: User, amount: int | None, category: PatronCategory | None = None):
    category_id = None if category is None else category.id
    rule = fees.set_card_rule(db, category_id, CardFeeTermsIn(amount_minor=amount), desk.id, NOW)
    db.commit()
    return rule


def _card_fee(db, desk: User, patron: Patron, at: datetime = NOW) -> Fee:
    fee = fees.charge_card_fee(db, patron, desk, at)
    db.commit()
    return fee


def _registered_until(db, expires_on: date | None, card: str = "C1") -> Patron:
    patron = _patron(db, card)
    patron.expires_on = expires_on
    db.commit()
    return patron


class TestCardFeeRuleFor:
    def test_the_category_then_the_default(self):
        default = CardFeeRule(category_id=None, amount_minor=2000)
        child = CardFeeRule(category_id=K, amount_minor=500)
        rules = [default, child]
        found = [fees.card_fee_rule_for(rules, False, k) for k in (K, K + 1, None)]
        assert found == [child, default, default]

    def test_the_mark_stops_it(self):
        assert fees.card_fee_rule_for([CardFeeRule(category_id=None, amount_minor=2000)], True, None) is None

    def test_a_free_category_rule_stops_the_lookup(self):
        free = CardFeeRule(category_id=K, amount_minor=None)
        default = CardFeeRule(category_id=None, amount_minor=2000)
        assert fees.card_fee_rule_for([default, free], False, K) is free


class TestAYearAfter:
    @pytest.mark.parametrize(
        ("day", "after"),
        [
            (date(2026, 3, 1), date(2027, 3, 1)),
            (date(2028, 2, 29), date(2029, 2, 28)),
            (date(2027, 2, 28), date(2028, 2, 28)),
        ],
    )
    def test_the_same_date_a_year_on_and_29_february_on_28(self, day, after):
        assert fees.a_year_after(day) == after


class TestChargeCardFee:
    def test_it_charges_the_rules_amount_and_names_the_rule(self, db, desk):
        rule = _card_rule(db, desk, 2000)
        fee = _card_fee(db, desk, _patron(db))
        assert (fee.kind, fee.amount_minor, fee.card_fee_rule_id) == (FeeKind.CARD_FEE, 2000, rule.id)

    def test_a_later_rule_change_leaves_a_charged_fee_alone(self, db, desk):
        _card_rule(db, desk, 2000)
        fee = _card_fee(db, desk, _patron(db))
        _card_rule(db, desk, 3500)
        db.refresh(fee)
        assert _left(db, fee) == [2000]

    def test_a_second_unsettled_card_fee_is_refused(self, db, desk):
        _card_rule(db, desk, 2000)
        patron = _patron(db)
        _card_fee(db, desk, patron)
        with pytest.raises(fees.Conflict) as refused:
            fees.charge_card_fee(db, patron, desk, NOW)
        db.rollback()
        assert refused.value.code == "card_fee_open"

    def test_a_settled_one_may_be_followed_by_another(self, db, desk):
        _card_rule(db, desk, 2000)
        patron = _patron(db)
        _card_fee(db, desk, patron)
        _pay(db, desk, patron, 2000)
        assert _card_fee(db, desk, patron).amount_minor == 2000

    @pytest.mark.parametrize("why", ["mark", "free", "none"])
    def test_the_mark_a_free_rule_and_no_rule_charge_nothing(self, db, desk, why):
        if why != "none":
            _card_rule(db, desk, None if why == "free" else 2000)
        patron = _patron(db)
        patron.fee_exempt = why == "mark"
        db.commit()
        with pytest.raises(fees.Conflict) as refused:
            fees.charge_card_fee(db, patron, desk, NOW)
        db.rollback()
        assert refused.value.code == "no_card_fee"

    def test_a_hand_charge_is_never_stopped_by_the_mark(self, db, desk):
        patron = _patron(db)
        patron.fee_exempt = True
        db.commit()
        assert _charged(db, desk, patron, 100).amount_minor == 100


class TestSettlingMovesTheRegistration:
    @pytest.fixture(autouse=True)
    def a_card_fee_of_twenty(self, db, desk) -> None:
        _card_rule(db, desk, 2000)

    @pytest.mark.parametrize(
        ("before", "after"),
        [
            (date(2026, 6, 30), date(2027, 6, 30)),
            (TODAY, date(2027, 3, 1)),
            (date(2025, 11, 2), date(2027, 3, 1)),
            (None, date(2027, 3, 1)),
            (date(2028, 2, 29), date(2029, 2, 28)),
        ],
    )
    def test_full_payment_moves_it_a_year_from_the_later_of_the_date_and_today(self, db, desk, before, after):
        patron = _registered_until(db, before)
        fee = _card_fee(db, desk, patron)
        _pay(db, desk, patron, 2000)
        db.refresh(patron)
        db.refresh(fee)
        assert (patron.expires_on, fee.extends_from, fee.extended_to) == (after, before, after)

    def test_a_partial_payment_moves_nothing(self, db, desk):
        patron = _registered_until(db, date(2026, 6, 30))
        _card_fee(db, desk, patron)
        _pay(db, desk, patron, 1999)
        db.refresh(patron)
        assert patron.expires_on == date(2026, 6, 30)

    def test_a_waiver_moves_it(self, db, desk):
        patron = _registered_until(db, date(2026, 6, 30))
        fee = _card_fee(db, desk, patron)
        fees.waive(db, fee, None, "Volunteer", desk, NOW)
        db.commit()
        db.refresh(patron)
        assert patron.expires_on == date(2027, 6, 30)

    def test_paying_another_fee_moves_nothing(self, db, desk):
        patron = _registered_until(db, date(2026, 6, 30))
        hand = _charged(db, desk, patron, 300, days_ago=1)
        _card_fee(db, desk, patron)
        _pay(db, desk, patron, 300, fee_ids=[hand.id])
        db.refresh(patron)
        assert patron.expires_on == date(2026, 6, 30)

    def test_voiding_the_paying_receipt_restores_the_prior_date(self, db, desk):
        patron = _registered_until(db, None)
        fee = _card_fee(db, desk, patron)
        receipt, _ = _pay(db, desk, patron, 2000)
        fees.void(db, receipt, "Card declined", desk, NOW)
        db.commit()
        db.refresh(patron)
        db.refresh(fee)
        assert (patron.expires_on, fee.extended_to, _left(db, fee)) == (None, None, [2000])

    def test_voiding_leaves_an_admins_later_edit_alone(self, db, desk):
        patron = _registered_until(db, date(2026, 6, 30))
        _card_fee(db, desk, patron)
        receipt, _ = _pay(db, desk, patron, 2000)
        db.refresh(patron)
        patron.expires_on = date(2027, 12, 31)
        db.commit()
        fees.void(db, receipt, "Card declined", desk, NOW)
        db.commit()
        db.refresh(patron)
        assert patron.expires_on == date(2027, 12, 31)

    def test_a_void_waits_for_the_later_card_fee_that_moved_on_from_it(self, db, desk):
        patron = _registered_until(db, date(2026, 6, 30))
        _card_fee(db, desk, patron)
        first, _ = _pay(db, desk, patron, 2000)
        _card_fee(db, desk, patron)
        second, _ = _pay(db, desk, patron, 2000, key="k-2")
        with pytest.raises(fees.Conflict) as refused:
            fees.void(db, first, "Card declined", desk, NOW)
        db.rollback()
        fees.void(db, second, "Card declined", desk, NOW)
        fees.void(db, first, "Card declined", desk, NOW)
        db.commit()
        db.refresh(patron)
        assert (refused.value.code, patron.expires_on) == ("card_fee_moved_since", date(2026, 6, 30))

    def test_today_is_the_librarys_date_not_utcs(self, db, desk):
        """23:30 UTC on 28 February is 1 March in Vienna."""
        patron = _registered_until(db, date(2025, 11, 2))
        _card_fee(db, desk, patron, at=LATE_ON_28_FEBRUARY)
        _pay(db, desk, patron, 2000, at=LATE_ON_28_FEBRUARY)
        db.refresh(patron)
        assert patron.expires_on == date(2027, 3, 1)

    def test_paying_again_after_a_void_moves_it_again(self, db, desk):
        patron = _registered_until(db, date(2026, 6, 30))
        _card_fee(db, desk, patron)
        receipt, _ = _pay(db, desk, patron, 2000)
        fees.void(db, receipt, "Card declined", desk, NOW)
        db.commit()
        _pay(db, desk, patron, 2000, key="k-2")
        db.refresh(patron)
        assert patron.expires_on == date(2027, 6, 30)


class TestCardFeesDue:
    @pytest.fixture(autouse=True)
    def a_card_fee_of_twenty(self, db, desk) -> None:
        _card_rule(db, desk, 2000)

    def _due(self, db, *patrons: Patron) -> list[bool]:
        due = fees.card_fees_due(db, list(patrons), NOW)
        return [patron.id in due for patron in patrons]

    def test_it_shows_at_30_days_and_not_at_31(self, db, desk):
        at_30 = _registered_until(db, TODAY + timedelta(days=30))
        at_31 = _registered_until(db, TODAY + timedelta(days=31), "C2")
        assert self._due(db, at_30, at_31) == [True, False]

    def test_the_30_days_count_from_the_librarys_date_not_utcs(self, db, desk):
        at_30 = _registered_until(db, TODAY + timedelta(days=30))
        assert fees.card_fees_due(db, [at_30], LATE_ON_28_FEBRUARY) == {at_30.id}

    def test_a_lapsed_registration_is_due_and_one_with_no_end_never_is(self, db, desk):
        lapsed, endless = _registered_until(db, date(2025, 1, 1)), _registered_until(db, None, "C2")
        assert self._due(db, lapsed, endless) == [True, False]

    def test_an_unsettled_card_fee_or_the_mark_stops_it(self, db, desk):
        charged = _registered_until(db, TODAY)
        _card_fee(db, desk, charged)
        exempt = _registered_until(db, TODAY, "C2")
        exempt.fee_exempt = True
        db.commit()
        assert self._due(db, charged, exempt) == [False, False]

    def test_nothing_is_due_while_fees_are_not_in_force(self, db, desk):
        lapsed = _registered_until(db, date(2025, 1, 1))
        settings_store.set_value(db, SettingKey.FEES_ENABLED, "false")
        assert self._due(db, lapsed) == [False]


class TestRenewFree:
    """Ticket 877: staff renew a patron no card fee is charged to in one action."""

    def _renew(self, db, patron: Patron, seen: date | None = None) -> date | None:
        """Renew from `seen`, else from the end the patron has, which every caller sets."""
        assert patron.expires_on is not None
        fees.renew_free(db, patron, seen or patron.expires_on, NOW)
        db.commit()
        return patron.expires_on

    def test_an_end_ahead_moves_a_year_on_from_itself(self, db, desk):
        _card_rule(db, desk, None)
        patron = _registered_until(db, TODAY + timedelta(days=10))
        assert self._renew(db, patron) == date(2027, 3, 11)

    def test_a_lapsed_end_moves_a_year_on_from_the_librarys_today(self, db, desk):
        patron = _registered_until(db, date(2025, 1, 1))
        fees.renew_free(db, patron, date(2025, 1, 1), LATE_ON_28_FEBRUARY)
        assert patron.expires_on == date(2027, 3, 1)

    def test_a_patron_a_card_fee_is_charged_to_is_refused(self, db, desk):
        _card_rule(db, desk, 2000)
        patron = _registered_until(db, TODAY)
        with pytest.raises(fees.Conflict) as refused:
            self._renew(db, patron)
        assert refused.value.code == "card_fee_charges"

    def test_the_no_fees_mark_renews_free_under_a_charging_rule(self, db, desk):
        _card_rule(db, desk, 2000)
        patron = _registered_until(db, TODAY)
        patron.fee_exempt = True
        db.commit()
        assert self._renew(db, patron) == date(2027, 3, 1)

    def test_an_end_that_moved_since_it_was_read_is_refused(self, db, desk):
        """A second click sends the end the first one moved away from."""
        patron = _registered_until(db, TODAY)
        self._renew(db, patron)
        with pytest.raises(fees.Conflict) as refused:
            self._renew(db, patron, seen=TODAY)
        assert (refused.value.code, patron.expires_on) == ("registration_moved", date(2027, 3, 1))

    def test_a_registration_with_no_end_is_refused(self, db, desk):
        patron = _registered_until(db, None)
        with pytest.raises(fees.Conflict) as refused:
            fees.renew_free(db, patron, TODAY, NOW)
        assert refused.value.code == "no_expiry"

    def test_while_fees_are_not_in_force_every_end_renews_free(self, db, desk):
        _card_rule(db, desk, 2000)
        ending, endless = _registered_until(db, TODAY), _registered_until(db, None, "C2")
        settings_store.set_value(db, SettingKey.FEES_ENABLED, "false")
        refused = [fees.free_renewal_refused(db, patron, NOW) for patron in (ending, endless)]
        assert [None if conflict is None else conflict.code for conflict in refused] == [None, "no_expiry"]

    def test_it_renews_from_30_days_before_the_end_and_not_at_31(self, db, desk):
        at_30 = _registered_until(db, TODAY + timedelta(days=30))
        at_31 = _registered_until(db, TODAY + timedelta(days=31), "C2")
        assert self._renew(db, at_30) == date(2027, 3, 31)
        with pytest.raises(fees.Conflict) as refused:
            self._renew(db, at_31)
        assert (refused.value.code, at_31.expires_on) == ("not_due", TODAY + timedelta(days=31))

    def test_the_30_days_count_from_the_librarys_date_not_utcs(self, db, desk):
        at_30 = _registered_until(db, TODAY + timedelta(days=30))
        fees.renew_free(db, at_30, TODAY + timedelta(days=30), LATE_ON_28_FEBRUARY)
        assert at_30.expires_on == date(2027, 3, 31)

    def test_an_unsettled_card_fee_refuses_it_though_the_patron_is_now_free(self, db, desk):
        """Its payment moves the end a year as well, so a free renewal beside it would give two."""
        _card_rule(db, desk, 2000)
        patron = _registered_until(db, TODAY)
        _card_fee(db, desk, patron)
        patron.fee_exempt = True
        db.commit()
        with pytest.raises(fees.Conflict) as refused:
            self._renew(db, patron)
        assert (refused.value.code, patron.expires_on) == ("card_fee_open", TODAY)


class TestRetireEndsTheCardFeeRule:
    def test_retiring_supersedes_the_categorys_card_fee_rule(self, db, desk):
        category = _category(db)
        _card_rule(db, desk, 500, category)
        assert fees.retire(db, category, NOW) == 0
        db.commit()
        assert [rule.category_id for rule in fees.current_card_rules(db)] == []


def _a_week_late(db, admin, hours: dict | None) -> int:
    """What a loan due on Monday 2 March and back a week later owes at 50 a
    day, under a rule skipping closed days, with `hours` stored, or none."""
    for key, value in [
        (SettingKey.LIBRARY_MODE, "true"),
        (SettingKey.FEES_ENABLED, "true"),
        (SettingKey.FEE_CURRENCY, "EUR"),
        (SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna"),
    ]:
        settings_store.set_value(db, key, value)
    if hours is not None:
        settings_store.set_json(db, SettingKey.OPENING_HOURS, hours)
    terms = FeeTermsIn(amount_minor=50, per=FeePer.DAY, skip_closed_days=True)
    rule = fees.set_rule(db, (None, None), terms, admin["user"]["id"], NOW)
    patron = Patron(card_number="C1", surname="Lee", given_names="Pat")
    book = Book(title="Late")
    db.add_all([patron, book])
    db.flush()
    loan = Loan(
        book_id=book.id,
        loaned_to_patron_id=patron.id,
        loaned_by_user_id=admin["user"]["id"],
        loaned_at=DUE - timedelta(days=14),
        due_at=DUE,
        fee_rule_id=rule.id,
    )
    db.add(loan)
    db.flush()
    fee = fees.freeze(db, loan, DUE + timedelta(days=7))
    assert fee is not None
    return fee.amount_minor


class TestFreezeReadsTheStoredHours:
    def test_a_day_the_stored_hours_close_is_skipped(self, db, admin):
        span = [{"opens": "09:00", "closes": "18:00"}]
        open_but_sunday = dict.fromkeys(("mon", "tue", "wed", "thu", "fri", "sat"), span)
        assert _a_week_late(db, admin, {"week": open_but_sunday, "exceptions": []}) == 300

    def test_no_hours_stored_closes_no_day(self, db, admin):
        assert _a_week_late(db, admin, None) == 350


def _tallied(db, measure: str) -> tuple[int, int]:
    """Events and minor units counted under `measure`, over every month and detail."""
    rows = db.query(TallyMonth).filter(TallyMonth.measure == measure).all()
    return sum(row.value for row in rows), sum(row.amount_minor for row in rows)


class TestEachMoneyEventIsCounted:
    def test_a_hand_charge_counts_charged_with_its_amount(self, db, desk):
        _charged(db, desk, _patron(db), 300)

        assert _tallied(db, "charged") == (1, 300)

    def test_a_payment_counts_paid_with_its_total_once_per_receipt(self, db, desk):
        patron = _patron(db)
        _charged(db, desk, patron, 300)
        _pay(db, desk, patron, 200)
        _pay(db, desk, patron, 200)

        assert _tallied(db, "paid") == (1, 200)

    def test_a_waiver_counts_what_it_forgave(self, db, desk):
        patron = _patron(db)
        fee = _charged(db, desk, patron, 300)
        fees.waive(db, fee, 120, "Hardship", desk, NOW)
        db.commit()

        assert _tallied(db, "waived") == (1, 120)

    def test_a_void_counts_the_receipts_total(self, db, desk):
        patron = _patron(db)
        _charged(db, desk, patron, 300)
        receipt, _new = _pay(db, desk, patron, 300)
        fees.void(db, receipt, "Wrong patron", desk, NOW)
        db.commit()

        assert _tallied(db, "voided") == (1, 300)

    def test_an_erasure_counts_what_it_wrote_off(self, db, desk):
        patron = _patron(db)
        _charged(db, desk, patron, 300)
        _pay(db, desk, patron, 100)
        fees.write_off(db, [patron.id], NOW)
        db.commit()

        assert _tallied(db, "written_off") == (1, 200)

    def test_an_overdue_fee_frozen_counts_charged_under_its_kind(self, db, desk):
        fee = self._frozen(db, desk, private=False)

        [row] = db.query(TallyMonth).filter(TallyMonth.measure == "charged").all()
        assert (row.detail, row.currency, row.amount_minor) == (
            FeeKind.OVERDUE.value,
            "EUR",
            fee.amount_minor,
        )

    def test_a_fee_over_a_private_copy_counts_as_its_payment_would(self, db, desk):
        fee = self._frozen(db, desk, private=True)

        assert _tallied(db, "charged") == (1, fee.amount_minor)

    @staticmethod
    def _frozen(db, desk, *, private: bool) -> Fee:
        terms = FeeTermsIn(amount_minor=50, per=FeePer.DAY)
        rule = fees.set_rule(db, (None, None), terms, desk.id, NOW)
        patron = _patron(db)
        book = Book(title="Late", is_private=private)
        db.add(book)
        db.flush()
        loan = Loan(
            book_id=book.id,
            loaned_to_patron_id=patron.id,
            loaned_by_user_id=desk.id,
            loaned_at=DUE - timedelta(days=14),
            due_at=DUE,
            fee_rule_id=rule.id,
        )
        db.add(loan)
        db.flush()
        fee = fees.freeze(db, loan, DUE + timedelta(days=3))
        db.commit()
        assert fee is not None
        return fee


def _owed_at(db, at: datetime) -> dict[str, tuple[int, int]]:
    """`outstanding_at` as owed and fees, by band."""
    return {held.band: (held.owed_minor, held.fees) for held in fees.outstanding_at(db, at)}


class TestOutstandingAt:
    def test_a_fee_charged_since_is_not_owed_yet(self, db, desk):
        _charged(db, desk, _patron(db), 300)
        assert _owed_at(db, NOW) == {}

    def test_a_payment_made_before_the_instant_counts(self, db, desk):
        patron = _patron(db)
        _charged(db, desk, patron, 300, days_ago=5)
        _pay(db, desk, patron, 100, at=NOW - timedelta(days=1))
        assert _owed_at(db, NOW) == {"0_30": (200, 1)}

    def test_a_payment_made_after_the_instant_does_not(self, db, desk):
        patron = _patron(db)
        _charged(db, desk, patron, 300, days_ago=5)
        _pay(db, desk, patron, 100)
        assert _owed_at(db, NOW - timedelta(hours=1)) == {"0_30": (300, 1)}

    def test_a_receipt_voided_after_the_instant_still_counts_at_it(self, db, desk):
        patron = _patron(db)
        _charged(db, desk, patron, 300, days_ago=5)
        receipt, _new = _pay(db, desk, patron, 100, at=NOW - timedelta(days=2))
        fees.void(db, receipt, "Wrong patron", desk, NOW)
        db.commit()
        assert _owed_at(db, NOW - timedelta(days=1)) == {"0_30": (200, 1)}

    def test_a_receipt_voided_before_the_instant_counts_for_nothing(self, db, desk):
        patron = _patron(db)
        _charged(db, desk, patron, 300, days_ago=5)
        receipt, _new = _pay(db, desk, patron, 100, at=NOW - timedelta(days=2))
        fees.void(db, receipt, "Wrong patron", desk, NOW - timedelta(days=1))
        db.commit()
        assert _owed_at(db, NOW) == {"0_30": (300, 1)}

    def test_a_waiver_counts(self, db, desk):
        fee = _charged(db, desk, _patron(db), 300, days_ago=5)
        fees.waive(db, fee, 50, "Goodwill", desk, NOW - timedelta(days=1))
        db.commit()
        assert _owed_at(db, NOW) == {"0_30": (250, 1)}

    def test_a_fee_settled_in_full_is_absent(self, db, desk):
        patron = _patron(db)
        _charged(db, desk, patron, 300, days_ago=5)
        _pay(db, desk, patron, 300, at=NOW - timedelta(days=1))
        assert _owed_at(db, NOW) == {}

    def test_a_fee_thirty_days_old_is_in_the_first_band_and_one_a_day_older_in_the_next(self, db, desk):
        patron = _patron(db)
        _charged(db, desk, patron, 100, days_ago=30)
        _charged(db, desk, patron, 200, days_ago=31)
        assert _owed_at(db, NOW + timedelta(minutes=1)) == {"0_30": (100, 1), "31_90": (200, 1)}

    def test_a_fee_over_a_year_old_is_in_the_oldest_band(self, db, desk):
        _charged(db, desk, _patron(db), 100, days_ago=366)
        assert _owed_at(db, NOW + timedelta(minutes=1)) == {fees.OWED_OLDEST: (100, 1)}

    def test_a_replacement_less_its_part_payment_is_owed_until_the_copy_is_found(self, db, desk):
        patron = _patron(db)
        _lost(db, desk, patron, 2000, days_ago=5)
        _pay(db, desk, patron, 500, at=NOW - timedelta(days=3))
        assert _owed_at(db, NOW - timedelta(days=2)) == {"0_30": (1500, 1)}

    def test_a_found_settlement_leaves_the_replacement_owing_nothing_from_the_find(self, db, desk):
        patron = _patron(db)
        loan = _lost(db, desk, patron, 2000, days_ago=5)
        _pay(db, desk, patron, 500, at=NOW - timedelta(days=3))
        fees.found(db, loan.book, desk, NOW - timedelta(days=1))
        db.commit()
        assert _owed_at(db, NOW) == {}


def _lost(db, desk: User, patron: Patron, amount: int, days_ago: int) -> Loan:
    """A loan of a new copy to `patron`, charged `amount` as a typed replacement `days_ago`."""
    book = Book(title="Lost")
    db.add(book)
    db.flush()
    at = NOW - timedelta(days=days_ago)
    loan = Loan(
        book_id=book.id,
        loaned_to_patron_id=patron.id,
        loaned_by_user_id=desk.id,
        loaned_at=at - timedelta(days=14),
        due_at=at,
    )
    db.add(loan)
    db.flush()
    fees.charge_loss(db, loan, fees.Replacement(amount, ReplacementSource.TYPED), desk.id, at)
    db.commit()
    return loan


class TestAccruingInAll:
    def test_it_sums_what_each_open_late_loan_would_owe_now(self, db, admin):
        loan = _late_loan(db, admin, 50)
        db.commit()
        assert fees.accruing_in_all(db, [loan], DUE + timedelta(days=3)) == 150

    def test_a_returned_loan_owes_nothing_more(self, db, admin):
        loan = _late_loan(db, admin, 50)
        loan.returned_at = DUE
        db.commit()
        assert fees.accruing_in_all(db, [loan], DUE + timedelta(days=3)) == 0
