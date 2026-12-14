"""Tests for backend/routers/statistics.py."""

import re
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import pytest
from alembic.script import ScriptDirectory
from fastapi.routing import APIRoute, iter_route_contexts

import main
import schema
import settings_store
import tallies
from enums import RightsBasis, SettingKey
from models import (
    Book,
    Collection,
    DigitalCopy,
    Loan,
    Patron,
    SearchTerm,
    SnapshotMonth,
    StockMonth,
    Stocktake,
    TallyHour,
    VisitDay,
)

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


SYSTEM = "/api/statistics/system"


def test_a_member_is_refused_the_system_facts(client, member, library_mode):
    assert client.get(SYSTEM, headers=member["headers"]).status_code == 403


def test_the_system_facts_name_the_schema_head_and_no_backup_yet(client, admin, library_mode):
    head = ScriptDirectory.from_config(schema._alembic_config()).get_current_head()
    body = client.get(SYSTEM, headers=admin["headers"]).json()
    assert body == {"schema_head": head, "archived_at": None, "archive_bytes": None, "restored_at": None}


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


REPORTS = "/api/statistics/reports"


def test_a_member_may_not_send_the_reports(client, member, library_mode):
    assert client.post(REPORTS, headers=member["headers"]).status_code == 403


def test_sending_the_reports_beats_as_a_tick_would(client, admin, library_mode):
    assert client.post(REPORTS, headers=admin["headers"]).status_code == 204
    body = client.get(SNAPSHOTS, headers=admin["headers"]).json()
    assert [(beat["ticker"], beat["ok"]) for beat in body["tickers"]] == [("reports", True)]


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


@pytest.mark.parametrize(
    ("reader", "terms"), [("member", []), ("admin", [{"key": "moby dick", "value": 3, "hidden": False}])]
)
def test_only_an_admin_reads_the_search_terms_kept(client, db, library_mode, request, reader, terms):
    """A member reads how many searches found nothing, and none of what was typed."""
    now = datetime.now(UTC).replace(tzinfo=None)
    tallies.count(db, tallies.Measure.SEARCH_EMPTY, now, tallies.Dims(detail="public"), by=4)
    db.add(SearchTerm(digest="d" * 64, term="moby dick", first_day=now.date(), last_day=now.date(), days=3))
    db.commit()

    res = client.get("/api/statistics/tabs/catalogue", headers=request.getfixturevalue(reader)["headers"])

    [reading] = [tile["reading"] for tile in res.json()["tiles"] if tile["metric"] == "empty_searches"]
    assert (reading["value"], reading["parts"]) == (4, terms)


def test_a_member_reads_the_most_lent_copies(client, member, library_mode):
    res = client.get("/api/statistics/most-lent", headers=member["headers"])
    assert (res.status_code, res.json()["copies"]) == (200, [])


@pytest.mark.parametrize(("reader", "listed"), [("admin", ["Archived", "Open"]), ("member", ["Open"])])
def test_only_an_admin_is_listed_a_limited_file_on_a_restricted_shelf(
    client, db, admin, library_mode, request, reader, listed
):
    """decisions.md, *A restricted collection*: the saturation table counts what the reader may count.

    The open file is the member's positive arm: without it an empty table for every member passes.
    """
    archive = Collection(name="Archive", name_folded="archive", access="restricted")
    db.add(archive)
    db.flush()
    archived = Book(added_by_user_id=admin["user"]["id"], title="Archived", collection_id=archive.id)
    opened = Book(added_by_user_id=admin["user"]["id"], title="Open")
    db.add_all([archived, opened])
    db.flush()
    rights = {"rights_basis": RightsBasis.LICENSED, "attested_at": datetime(2026, 1, 1), "copies_held": 1}
    db.add(DigitalCopy(book_id=archived.id, store_path="a.epub", **rights))
    db.add(DigitalCopy(book_id=opened.id, store_path="o.epub", **rights))
    db.commit()

    res = client.get("/api/statistics/file-saturation", headers=request.getfixturevalue(reader)["headers"])

    assert [row["title"] for row in res.json()["files"]] == listed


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


BUSY_TIMES = "/api/statistics/busy-times"
VISITS = "/api/statistics/visits"
IMPORT = "/api/statistics/visits/import"


def _upload(content: bytes) -> dict:
    return {"file": ("counter.csv", content, "text/csv")}


def test_a_member_reads_the_hours_tab_and_the_busy_times(client, member, library_mode):
    tabs = client.get(OVERVIEW, headers=member["headers"]).json()["tabs"]
    res = client.get(BUSY_TIMES, headers=member["headers"])
    assert ("hours" in tabs, res.status_code, len(res.json()["week"])) == (True, 200, 0)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", VISITS),
        ("put", f"{VISITS}/days/2026-11-02"),
        ("delete", f"{VISITS}/days/2026-11-02"),
        ("put", f"{VISITS}/months/2026/10"),
        ("delete", f"{VISITS}/months/2026/10"),
    ],
)
def test_a_member_may_not_read_or_enter_visits(client, member, library_mode, method, path):
    res = client.request(method, path, json={"visits": 4}, headers=member["headers"])
    assert res.status_code == 403


def test_a_member_may_not_import_a_counter_file(client, member, library_mode):
    res = client.post(IMPORT, files=_upload(b"2026-11-02,4\n"), headers=member["headers"])
    assert res.status_code == 403


def test_a_day_typed_in_is_answered_with_its_year(client, admin, library_mode):
    res = client.put(f"{VISITS}/days/2026-11-02", json={"visits": 41}, headers=admin["headers"])
    assert res.json()["days"] == [{"day": "2026-11-02", "visits": 41, "source": "hand"}]


def test_a_day_to_come_is_answered_400(client, admin, library_mode):
    to_come = (datetime.now(UTC) + timedelta(days=2)).date().isoformat()
    res = client.put(f"{VISITS}/days/{to_come}", json={"visits": 41}, headers=admin["headers"])
    assert res.status_code == 400


def test_a_day_in_a_month_typed_in_whole_is_answered_409_by_code(client, admin, library_mode):
    client.put(f"{VISITS}/months/2026/10", json={"visits": 900}, headers=admin["headers"])
    res = client.put(f"{VISITS}/days/2026-10-02", json={"visits": 41}, headers=admin["headers"])
    assert (res.status_code, res.json()["detail"]["code"]) == (409, "month_counted_whole")


def test_a_whole_month_holding_a_day_is_answered_409_by_code(client, admin, library_mode):
    client.put(f"{VISITS}/days/2026-10-02", json={"visits": 41}, headers=admin["headers"])
    res = client.put(f"{VISITS}/months/2026/10", json={"visits": 900}, headers=admin["headers"])
    assert (res.status_code, res.json()["detail"]["code"]) == (409, "month_counted_by_day")


def test_a_counter_file_is_answered_with_the_days_it_set(client, admin, library_mode):
    content = b"day,visits\n2026-11-02,4\n2026-11-03,5\n"
    res = client.post(IMPORT, files=_upload(content), headers=admin["headers"])
    assert res.json() == {"days": 2, "first": "2026-11-02", "last": "2026-11-03"}


def test_a_malformed_counter_file_is_answered_400_naming_its_line(client, admin, library_mode):
    res = client.post(IMPORT, files=_upload(b"2026-11-02,4\n2026-11-03,many\n"), headers=admin["headers"])
    assert (res.status_code, res.json()["detail"].startswith("Line 2:")) == (400, True)


def test_a_counter_file_over_the_bound_is_answered_413(client, admin, library_mode):
    res = client.post(IMPORT, files=_upload(b"x" * (128 * 1024 + 1)), headers=admin["headers"])
    assert res.status_code == 413


def test_a_counter_file_reaching_a_month_typed_in_whole_is_answered_409(client, admin, library_mode):
    client.put(f"{VISITS}/months/2026/10", json={"visits": 900}, headers=admin["headers"])
    res = client.post(IMPORT, files=_upload(b"2026-10-02,4\n"), headers=admin["headers"])
    assert (res.status_code, res.json()["detail"]["code"]) == (409, "month_counted_whole")


def test_a_members_busy_times_leave_out_restricted_shelves_and_payments(client, db, member, library_mode):
    cell = {"year": 2026, "month": 10, "weekday": 1, "hour": 9}
    db.add(TallyHour(**cell, measure=tallies.Measure.ISSUED.value, restricted=False, value=3))
    db.add(TallyHour(**cell, measure=tallies.Measure.ISSUED.value, restricted=True, value=4))
    db.add(TallyHour(**cell | {"hour": 10}, measure=tallies.Measure.PAID.value, restricted=False, value=500))
    db.commit()
    res = client.get(BUSY_TIMES, params={"on": "2026-10-15"}, headers=member["headers"])
    assert res.json()["cells"] == [{"weekday": 1, "hour": 9, "value": 3}]


def test_a_dated_first_line_that_is_no_day_is_refused_not_passed_over_as_a_header(
    client, admin, library_mode
):
    res = client.post(IMPORT, files=_upload(b"2026-02-30,40\n2026-11-02,4\n"), headers=admin["headers"])
    assert (res.status_code, res.json()["detail"].startswith("Line 1 ")) == (400, True)


def test_a_day_far_to_come_is_answered_400_when_removed(client, admin, library_mode):
    assert client.delete(f"{VISITS}/days/9999-12-31", headers=admin["headers"]).status_code == 400


# ── The door counter's token ──────────────────────────────────────────────────

COUNTER = f"{VISITS}/counter"
HTTPS = {"X-Forwarded-Proto": "https"}


def _issued(client, admin) -> dict:
    res = client.post(COUNTER, headers=admin["headers"])
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['token']}"}


def test_a_door_counter_posts_its_file_with_its_own_token(client, db, admin, library_mode):
    res = client.post(IMPORT, files=_upload(b"2026-11-02,4\n"), headers=_issued(client, admin))
    row = db.get(VisitDay, date(2026, 11, 2))
    assert (res.status_code, row.source, row.entered_by_user_id) == (200, "counter", None)


def test_the_counters_token_is_answered_once_and_kept_only_as_its_digest(client, db, admin, library_mode):
    token = _issued(client, admin)["Authorization"].removeprefix("Bearer ")
    shown = client.get(COUNTER, headers=admin["headers"]).json()
    kept = settings_store.get_raw(db, SettingKey.VISIT_COUNTER)
    assert (shown["issued"], "token" in shown, token in kept, len(token) > 40) == (True, False, False, True)


def test_a_revoked_counter_token_is_refused_at_once(client, admin, library_mode):
    headers = _issued(client, admin)
    client.delete(COUNTER, headers=admin["headers"])
    assert client.post(IMPORT, files=_upload(b"2026-11-02,4\n"), headers=headers).status_code == 401


def test_issuing_a_counter_token_again_ends_the_one_before(client, admin, library_mode):
    first = _issued(client, admin)
    _issued(client, admin)
    assert client.post(IMPORT, files=_upload(b"2026-11-02,4\n"), headers=first).status_code == 401


def test_a_member_may_not_issue_a_counter_token(client, member, library_mode):
    assert client.post(COUNTER, headers=member["headers"]).status_code == 403


def test_a_counter_token_is_refused_under_proxy_auth(client, admin, library_mode, monkeypatch):
    headers = _issued(client, admin)
    monkeypatch.setenv("AUTH_MODE", "proxy")
    assert client.post(IMPORT, files=_upload(b"2026-11-02,4\n"), headers=headers).status_code == 401


def _served() -> Iterator[tuple[str, set[str]]]:
    """Every served route's path and methods, as `include_router` serves them."""
    for context in iter_route_contexts(main.app.routes):
        route = context.original_route
        if isinstance(route, APIRoute):
            yield context.path_format or route.path_format, set(context.methods or route.methods or ())


def test_a_counter_token_opens_every_other_route_as_it_opens_for_nobody(client, admin, library_mode):
    headers = _issued(client, admin)
    admitted = []
    swept = 0
    for path_format, methods in _served():
        if path_format == IMPORT:
            continue
        path = re.sub(r"\{\w+\}", "1", path_format.replace("{ext}", "jpg"))
        for method in methods:
            swept += 1
            # Over HTTPS, as `test_stations` sweeps: a route refusing plain HTTP
            # before it reads the caller would answer both 409 and compare nothing.
            anonymous = client.request(method, path, headers=HTTPS).status_code
            answer = client.request(method, path, headers=headers | HTTPS).status_code
            if answer != anonymous:
                admitted.append((method, path_format, answer))
    assert admitted == []
    # A walk that found no routes would pass the line above vacuously.
    assert swept > 100


def _waiting_for(db, book_id: int, holds: int) -> int:
    """`holds` patrons waiting for this copy's title, placed a day ago; its instance."""
    from datetime import timedelta

    from enums import HoldSource
    from models import Hold

    instance_id = db.get(Book, book_id).instance_id
    placed = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1)
    for _ in range(holds):
        patron = Patron(card_number=f"Q{db.query(Patron).count()}", surname="Lee")
        db.add(patron)
        db.flush()
        db.add(Hold(instance_id=instance_id, patron_id=patron.id, source=HoldSource.DESK, placed_at=placed))
    db.commit()
    return instance_id


def test_a_member_reads_the_queues_longest_first_with_the_buy_signal(
    client, db, admin, member, make_book, library_mode
):
    short = _waiting_for(db, make_book(admin["headers"], title="Short")["id"], 1)
    long = _waiting_for(db, make_book(admin["headers"], title="Long")["id"], 3)
    res = client.get("/api/statistics/queues", headers=member["headers"])
    assert res.status_code == 200, res.text
    rows = [(row["instance_id"], row["waiting"], row["buy_signal"]) for row in res.json()["titles"]]
    assert (res.json()["total"], rows) == (2, [(long, 3, True), (short, 1, False)])


# ── The yearly return ─────────────────────────────────────────────────────────

RETURN = "/api/statistics/return/2026"
RETURN_ROUTES = (
    ("get", RETURN, None),
    ("put", f"{RETURN}/figures/1", {"value": 1}),
    ("delete", f"{RETURN}/figures/1", None),
    ("get", "/api/statistics/return/mappings", None),
    ("put", "/api/statistics/return/mappings/collections/1", {"category": "fiction"}),
    ("put", "/api/statistics/return/mappings/places", {"location": "Cellar", "closed": True}),
)


@pytest.mark.parametrize(("method", "path", "body"), RETURN_ROUTES)
def test_a_member_is_refused_every_return_route(client, member, library_mode, method, path, body):
    kwargs = {"json": body} if body is not None else {}
    res = client.request(method.upper(), path, headers=member["headers"], **kwargs)
    assert res.status_code == 403


def test_the_return_lists_the_dbs_sheet_before_the_iso_one(client, admin, library_mode):
    res = client.get(RETURN, headers=admin["headers"])
    assert res.status_code == 200, res.text
    sheets = [line["sheet"] for line in res.json()["lines"]]
    assert (sheets[0], sheets[-1], sorted(set(sheets))) == ("dbs", "iso", ["dbs", "iso"])


def test_a_typed_value_is_answered_as_entered(client, admin, library_mode):
    res = client.put(f"{RETURN}/figures/1", json={"value": 32000}, headers=admin["headers"])
    assert res.status_code == 200, res.text
    line = next(line for line in res.json()["lines"] if line["key"] == "1")
    assert (line["mark"], line["value"]) == ("entered", 32000)


def test_a_value_for_a_line_repeating_another_is_answered_404(client, admin, library_mode):
    res = client.put(f"{RETURN}/figures/stock", json={"value": 1}, headers=admin["headers"])
    assert res.status_code == 404


def test_two_on_a_yes_or_no_line_is_answered_400(client, admin, library_mode):
    res = client.put(f"{RETURN}/figures/7.2", json={"value": 2}, headers=admin["headers"])
    assert res.status_code == 400


def test_mapping_no_such_collection_is_answered_404(client, admin, library_mode):
    path = "/api/statistics/return/mappings/collections/404"
    res = client.put(path, json={"category": "fiction"}, headers=admin["headers"])
    assert res.status_code == 404


def test_marking_not_for_children_answers_the_collection_marked_under_none(client, admin, library_mode, db):
    shelf = Collection(name="Novels", name_folded="novels", access="open")
    db.add(shelf)
    db.commit()
    path = f"/api/statistics/return/mappings/collections/{shelf.id}"
    res = client.put(path, json={"category": None}, headers=admin["headers"])
    assert res.status_code == 200, res.text
    assert res.json()["collections"] == [{"id": shelf.id, "name": "Novels", "category": None, "marked": True}]


def test_a_location_of_only_spaces_is_answered_400(client, admin, library_mode):
    path = "/api/statistics/return/mappings/places"
    res = client.put(path, json={"location": "   ", "closed": True}, headers=admin["headers"])
    assert res.status_code == 400


def _december_cells(db, *cells: tuple[int, int]) -> None:
    """A December 2026 snapshot of owned print on one shelf: each (collection id, copies) a cell."""
    db.add(SnapshotMonth(year=2026, month=12, taken_at=datetime(2027, 1, 1), reconstructed=False))
    common = {"year": 2026, "month": 12, "restricted": False, "condition": "", "currency": ""}
    for collection_id, copies in cells:
        db.add(
            StockMonth(
                cut="cell",
                collection_id=collection_id,
                format="",
                location_key="shelf a",
                ownership="owned",
                copies=copies,
                **common,
            )
        )
    db.add(
        StockMonth(
            cut="held",
            collection_id=0,
            format="",
            location_key="",
            ownership="",
            copies=sum(copies for _, copies in cells),
            **common,
        )
    )
    db.commit()


def test_the_return_names_the_unmarked_collections_that_hold_stock_and_leaves_the_rest_out(
    client, admin, library_mode, db
):
    def shelf(name: str) -> Collection:
        made = Collection(name=name, name_folded=name.casefold(), access="open")
        db.add(made)
        db.commit()
        return made

    stocked, empty, marked = shelf("Stocked"), shelf("Empty"), shelf("Marked")
    _december_cells(db, (stocked.id, 3), (empty.id, 0), (marked.id, 2))
    path = f"/api/statistics/return/mappings/collections/{marked.id}"
    assert client.put(path, json={"category": None}, headers=admin["headers"]).status_code == 200

    res = client.get(RETURN, headers=admin["headers"])

    assert res.status_code == 200, res.text
    body = res.json()
    line = next(line for line in body["lines"] if line["key"] == "24")
    assert (body["unmarked"], line["complete"]) == ([stocked.id], False)


def test_the_device_uptime_strip_is_an_admins_alone(client, admin, member, library_mode):
    """Q302: a station is one member's, so its time online is a system figure."""
    answered = [
        client.get("/api/statistics/device-uptime", headers=reader["headers"]).status_code
        for reader in (admin, member)
    ]
    assert answered == [200, 403]
