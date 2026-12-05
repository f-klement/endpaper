"""Tests for backend/routers/statistics.py."""

from datetime import UTC, datetime

import pytest

import settings_store
from enums import SettingKey
from models import Book, Loan, Patron, Stocktake

OVERVIEW = "/api/statistics/overview"


@pytest.fixture
def library_mode(db) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")


def _metrics(body: dict) -> set[str]:
    return {tile["metric"] for tile in body["tiles"]}


def test_a_household_is_answered_404(client, admin):
    assert client.get(OVERVIEW, headers=admin["headers"]).status_code == 404


def test_nobody_signed_in_is_answered_401(client, library_mode):
    assert client.get(OVERVIEW).status_code == 401


def test_a_member_is_sent_the_item_free_tiles_alone(client, member, library_mode):
    res = client.get(OVERVIEW, headers=member["headers"])
    assert res.status_code == 200, res.text
    assert "valid_cards" not in _metrics(res.json())
    assert "copies_held" in _metrics(res.json())


def test_an_admin_is_sent_the_patron_tile_too(client, admin, library_mode):
    assert "valid_cards" in _metrics(client.get(OVERVIEW, headers=admin["headers"]).json())


def test_the_answer_names_the_periods_first_and_last_day(client, admin, library_mode):
    params = {"period": "quarter", "on": "2026-11-18", "comparison": "none"}
    res = client.get(OVERVIEW, params=params, headers=admin["headers"])
    body = res.json()
    assert (body["period"], body["comparison"]) == ({"start": "2026-10-01", "last": "2026-12-31"}, None)


def test_a_custom_period_running_backwards_is_answered_400(client, admin, library_mode):
    res = client.get(
        OVERVIEW,
        params={"period": "custom", "start": "2026-03-09", "last": "2026-03-01"},
        headers=admin["headers"],
    )
    assert res.status_code == 400


SNAPSHOTS = "/api/statistics/snapshots"


def test_a_member_is_refused_the_snapshot_ledger(client, member, library_mode):
    assert client.get(SNAPSHOTS, headers=member["headers"]).status_code == 403


def test_a_member_may_not_take_the_snapshots(client, member, library_mode):
    assert client.post(SNAPSHOTS, headers=member["headers"]).status_code == 403


def test_taking_the_snapshots_answers_the_month_just_ended(client, admin, library_mode):
    body = client.post(SNAPSHOTS, headers=admin["headers"]).json()
    assert [entry["month"] for entry in body["months"]] == [body["last_ended"]]


def test_taking_the_snapshots_beats_as_a_tick_would(client, admin, library_mode):
    client.post(SNAPSHOTS, headers=admin["headers"])
    body = client.get(SNAPSHOTS, headers=admin["headers"]).json()
    assert [(beat["ticker"], beat["ok"]) for beat in body["tickers"]] == [("snapshots", True)]


def test_a_second_take_in_one_month_adds_no_month(client, admin, library_mode):
    client.post(SNAPSHOTS, headers=admin["headers"])
    assert len(client.post(SNAPSHOTS, headers=admin["headers"]).json()["months"]) == 1


def test_the_overview_names_the_tabs_the_reader_may_open(client, member, library_mode):
    tabs = client.get(OVERVIEW, headers=member["headers"]).json()["tabs"]
    assert ("stocktake" in tabs, "system" in tabs) == (True, False)


def test_a_tab_sends_its_own_tiles(client, admin, library_mode):
    res = client.get("/api/statistics/tabs/system", headers=admin["headers"])
    assert _metrics(res.json()) == {"storage", "retention"}


def test_a_member_is_sent_no_system_tile(client, member, library_mode):
    assert client.get("/api/statistics/tabs/system", headers=member["headers"]).json()["tiles"] == []


def test_a_tab_nobody_defined_is_answered_422(client, admin, library_mode):
    assert client.get("/api/statistics/tabs/weather", headers=admin["headers"]).status_code == 422


def test_a_stocktake_row_names_its_location_and_no_person(client, db, member, make_book, library_mode):
    seen = make_book(member["headers"], location="Shelf A")["id"]
    db.add(
        Stocktake(
            started_by_user_id=member["user"]["id"],
            location="Shelf A",
            closed_at=datetime.now(UTC).replace(tzinfo=None),
            frozen_result=f'{{"version":2,"sightings":3,"seen":[{seen}],"searched":[]}}',
        )
    )
    db.commit()
    (walk,) = client.get("/api/statistics/stocktakes", headers=member["headers"]).json()["walks"]
    assert (walk["location"], walk["sightings"]) == ("Shelf A", 1)
    assert not {"started_by_user_id", "user_id", "username"} & walk.keys()


def test_a_member_reads_the_collections_table(client, member, library_mode):
    res = client.get("/api/statistics/collections", headers=member["headers"])
    assert res.status_code == 200, res.text
    assert res.json()["idle_months"] == 24


def test_a_member_reads_the_most_lent_copies(client, member, library_mode):
    res = client.get("/api/statistics/most-lent", headers=member["headers"])
    assert (res.status_code, res.json()["copies"]) == (200, [])


def test_the_weeding_list_refuses_a_horizon_past_twenty_years(client, member, library_mode):
    assert client.get("/api/statistics/weeding?months=241", headers=member["headers"]).status_code == 422


def test_the_weeding_list_lists_a_copy_never_lent(client, admin, make_book, library_mode, db):
    book = make_book(admin["headers"])
    db.query(Book).filter(Book.id == book["id"]).update({"added_at": datetime(2019, 1, 1)})
    db.commit()
    res = client.get("/api/statistics/weeding?months=12", headers=admin["headers"])
    assert [copy["book_id"] for copy in res.json()["copies"]] == [book["id"]]


def test_a_member_is_listed_no_copy_lent_on_one_day(client, admin, member, make_book, library_mode, db):
    book = db.get(Book, make_book(admin["headers"])["id"])
    now = datetime.now(UTC).replace(tzinfo=None)
    lender = book.added_by_user_id
    db.add(Loan(book_id=book.id, loaned_to_name="Kim", loaned_by_user_id=lender, loaned_at=now))
    db.commit()
    day = f"/api/statistics/most-lent?period=day&on={now.date().isoformat()}"
    assert client.get(day, headers=member["headers"]).json()["copies"] == []


def test_a_small_group_is_sent_hidden_as_none(client, admin, library_mode, db):
    db.add_all([Patron(card_number=f"C{index}", surname="Lee", email="") for index in range(6)])
    db.add(Patron(card_number="C9", surname="Kim", email="kim@example.org"))
    db.commit()
    res = client.get("/api/statistics/tabs/patrons", headers=admin["headers"])
    [reachable] = [tile["reading"] for tile in res.json()["tiles"] if tile["metric"] == "reachable"]
    assert (reachable["value"], reachable["hidden"], reachable["parts"][0]) == (
        0,
        True,
        {"key": "with_email", "value": 0, "hidden": True},
    )


CASH_UP = "/api/statistics/cash-up"


def test_a_member_is_refused_the_cash_up(client, member, library_mode):
    assert client.get(CASH_UP, headers=member["headers"]).status_code == 403


def test_a_cash_up_day_past_the_last_year_is_answered_400(client, admin, library_mode):
    assert client.get(CASH_UP, params={"day": "3000-01-01"}, headers=admin["headers"]).status_code == 400


def test_the_cash_up_lists_a_receipt_by_number_and_names_nobody(client, db, admin, library_mode):
    import fees
    from enums import PaymentMethod
    from models import User

    settings = [
        (SettingKey.FEES_ENABLED, "true"),
        (SettingKey.FEE_CURRENCY, "EUR"),
        (SettingKey.LIBRARY_TIME_ZONE, "UTC"),
    ]
    for key, value in settings:
        settings_store.set_value(db, key, value)
    desk = db.get(User, admin["user"]["id"])
    patron = Patron(card_number="C1", surname="Lee", given_names="Pat")
    db.add(patron)
    db.flush()
    at = datetime(2026, 11, 18, 10, 0)
    fees.charge_by_hand(db, patron, 300, "Lost card", desk, at)
    payment = fees.Payment(total_minor=300, method=PaymentMethod.CARD, request_key="k-1", fee_ids=None)
    receipt, _new = fees.pay(db, patron.id, payment, desk, True, at)
    db.commit()
    body = client.get(CASH_UP, params={"day": "2026-11-18"}, headers=admin["headers"]).json()
    assert body["taken"] == [
        {
            "receipt": receipt.id,
            "taken_at": "2026-11-18T10:00:00Z",
            "method": "card",
            "total_minor": 300,
            "till": "station",
            "voided_at": None,
        }
    ]
    assert (body["currency"], body["currency_exponent"]) == ("EUR", 2)


def test_the_overview_names_the_librarys_currency(client, db, admin, library_mode):
    settings_store.set_value(db, SettingKey.FEE_CURRENCY, "JPY")
    body = client.get(OVERVIEW, headers=admin["headers"]).json()
    assert (body["currency"], body["currency_exponent"]) == ("JPY", 0)
