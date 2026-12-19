"""Tests for routers/fees.py: the admin's editor of the fee settings, the patron
categories and the overdue rules, and the desk's door to a patron's bill.

What a rule charges and which one a loan follows is `tests/test_fees.py`.
"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

import circulation
import settings_store
from enums import FeeKind, SettingKey, StaffAction
from models import Fee, Loan, LoanRule, Patron, StaffActionEntry
from routers import fees as fees_router

URL = "/api/fees"
CHARGING = {"amount_minor": 50, "per": "day"}
ON = {"enabled": True, "currency": "EUR"}

#: Every route the router serves, with a body each would accept.
ROUTES = [
    ("get", f"{URL}/settings", None),
    ("put", f"{URL}/settings", ON),
    ("get", f"{URL}/categories", None),
    ("post", f"{URL}/categories", {"name": "Child"}),
    ("patch", f"{URL}/categories/1", {"name": "Kid"}),
    ("post", f"{URL}/categories/1/retire", None),
    ("get", f"{URL}/rules", None),
    ("put", f"{URL}/rules/default/default", CHARGING),
    ("delete", f"{URL}/rules/default/default", None),
    ("get", f"{URL}/card-rules", None),
    ("put", f"{URL}/card-rules/default", {"amount_minor": 2000}),
    ("delete", f"{URL}/card-rules/default", None),
]


@pytest.fixture
def library_mode(db) -> None:
    """Library mode, with the zone the library profile saves beside the hours."""
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
    settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "Europe/Vienna")


def _call(client, method: str, url: str, body, headers):
    kwargs = {"headers": headers}
    if body is not None:
        kwargs["json"] = body
    return getattr(client, method)(url, **kwargs)


def _category(client, admin, name: str = "Child") -> dict:
    res = client.post(f"{URL}/categories", json={"name": name}, headers=admin["headers"])
    assert res.status_code == 201, res.text
    return res.json()


def _rules(client, admin) -> list[dict]:
    return client.get(f"{URL}/rules", headers=admin["headers"]).json()


def _current(client, admin) -> list[tuple]:
    return [
        (rule["category_id"], rule["collection_id"])
        for rule in _rules(client, admin)
        if rule["superseded_at"] is None
    ]


class TestOnlyAnAdminInALibraryReachesIt:
    @pytest.mark.parametrize(("method", "url", "body"), ROUTES)
    def test_a_member_is_a_403(self, client, admin, member, library_mode, method, url, body):
        _category(client, admin)
        assert _call(client, method, url, body, member["headers"]).status_code == 403

    @pytest.mark.parametrize(("method", "url", "body"), ROUTES)
    def test_an_admin_in_a_household_is_a_404_the_same_call_in_a_library_is_not(
        self, client, admin, library_mode, db, method, url, body
    ):
        """The household arm alone passes on a tree serving no fee route at
        all, so the same call is made again in library mode, where it answers."""
        _category(client, admin)
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        assert _call(client, method, url, body, admin["headers"]).status_code == 404
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        assert _call(client, method, url, body, admin["headers"]).status_code != 404

    def test_every_route_on_the_router_is_in_the_table_above(self):
        from main import app, iter_api_routes

        served = {
            (method.lower(), route.path)
            for route in iter_api_routes(app.routes)
            if route.path.startswith(URL)
            for method in route.methods or ()
        }
        assert served == {
            ("get", f"{URL}/settings"),
            ("put", f"{URL}/settings"),
            ("get", f"{URL}/categories"),
            ("post", f"{URL}/categories"),
            ("patch", f"{URL}/categories/{{category_id}}"),
            ("post", f"{URL}/categories/{{category_id}}/retire"),
            ("get", f"{URL}/rules"),
            ("put", f"{URL}/rules/{{category}}/{{collection}}"),
            ("delete", f"{URL}/rules/{{category}}/{{collection}}"),
            ("get", f"{URL}/card-rules"),
            ("put", f"{URL}/card-rules/{{category}}"),
            ("delete", f"{URL}/card-rules/{{category}}"),
            ("post", f"{URL}/{{fee_id}}/waive"),
            ("get", f"{URL}/log"),
        }


class TestTheSettings:
    def test_a_new_install_charges_nothing(self, client, admin, library_mode):
        assert client.get(f"{URL}/settings", headers=admin["headers"]).json() == {
            "enabled": False,
            "currency": None,
            "currency_exponent": None,
            "block_at_minor": None,
            "lost_replacement_minor": None,
            "lost_processing_minor": None,
            "lost_after_days": None,
            "in_force": False,
        }

    def test_fees_switched_on_read_back_in_force(self, client, admin, library_mode):
        res = client.put(f"{URL}/settings", json=ON | {"block_at_minor": 1000}, headers=admin["headers"])
        assert res.json() == {
            "enabled": True,
            "currency": "EUR",
            "currency_exponent": 2,
            "block_at_minor": 1000,
            "lost_replacement_minor": None,
            "lost_processing_minor": None,
            "lost_after_days": None,
            "in_force": True,
        }

    def test_fees_refuse_to_switch_on_without_a_currency(self, client, admin, library_mode):
        body = {"enabled": True}
        assert client.put(f"{URL}/settings", json=body, headers=admin["headers"]).status_code == 422
        assert client.get(f"{URL}/settings", headers=admin["headers"]).json()["enabled"] is False

    def test_fees_refuse_to_switch_on_while_the_library_profile_holds_no_zone(
        self, client, admin, db, library_mode
    ):
        """Owner, Q239 of ticket 848: the profile is the zone's one writer."""
        settings_store.set_value(db, SettingKey.LIBRARY_TIME_ZONE, "")
        res = client.put(f"{URL}/settings", json=ON, headers=admin["headers"])
        assert (res.status_code, res.json()["detail"][0]["type"]) == (422, fees_router.TIME_ZONE_MISSING)
        assert client.get(f"{URL}/settings", headers=admin["headers"]).json()["enabled"] is False

    def test_the_fee_settings_write_no_zone(self, client, admin, db, library_mode):
        client.put(f"{URL}/settings", json=ON | {"time_zone": "Asia/Tokyo"}, headers=admin["headers"])
        assert settings_store.get_raw(db, SettingKey.LIBRARY_TIME_ZONE) == "Europe/Vienna"

    @pytest.mark.parametrize(
        "change",
        [
            {"currency": "XXX"},
            {"currency": "eur"},
        ],
    )
    def test_a_code_nobody_knows_is_refused(self, client, admin, library_mode, change):
        assert client.put(f"{URL}/settings", json=ON | change, headers=admin["headers"]).status_code == 422

    @pytest.mark.parametrize(
        "carried",
        [{"rule": CHARGING}, {"block_at_minor": 1000}],
        ids=["a charging rule", "a block limit"],
    )
    def test_a_currency_change_while_an_amount_is_stored_is_409_and_changes_nothing(
        self, client, admin, library_mode, carried
    ):
        """Amounts are minor units with no code beside them, so a change from
        euros to yen would make a 50 cent rule 50 yen."""
        block = {"block_at_minor": carried.get("block_at_minor")}
        client.put(f"{URL}/settings", json=ON | block, headers=admin["headers"])
        if "rule" in carried:
            client.put(f"{URL}/rules/default/default", json=carried["rule"], headers=admin["headers"])

        res = client.put(f"{URL}/settings", json=ON | block | {"currency": "JPY"}, headers=admin["headers"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "currency_in_use")
        assert client.get(f"{URL}/settings", headers=admin["headers"]).json()["currency"] == "EUR"

    def test_a_currency_change_clearing_the_block_limit_in_the_same_request_is_taken(
        self, client, admin, library_mode
    ):
        """What the fees screen sends: it withdraws the limit box once the code
        differs, so the change arrives with `block_at_minor` null."""
        client.put(f"{URL}/settings", json=ON | {"block_at_minor": 1000}, headers=admin["headers"])

        res = client.put(
            f"{URL}/settings", json=ON | {"currency": "JPY", "block_at_minor": None}, headers=admin["headers"]
        )

        assert (res.status_code, res.json()["currency"], res.json()["block_at_minor"]) == (200, "JPY", None)

    def test_a_currency_change_after_a_charging_rule_was_removed_is_409(self, client, admin, library_mode):
        """A loan stamped with the removed rule is still charged under it, and
        the history still formats it, both in the currency of today."""
        client.put(f"{URL}/settings", json=ON, headers=admin["headers"])
        client.put(f"{URL}/rules/default/default", json=CHARGING, headers=admin["headers"])
        client.delete(f"{URL}/rules/default/default", headers=admin["headers"])

        res = client.put(f"{URL}/settings", json=ON | {"currency": "JPY"}, headers=admin["headers"])

        assert (res.status_code, res.json()["detail"]["code"]) == (409, "currency_in_use")

    def test_a_currency_change_with_only_free_rules_is_taken(self, client, admin, library_mode):
        client.put(f"{URL}/settings", json=ON, headers=admin["headers"])
        client.put(f"{URL}/rules/default/default", json={}, headers=admin["headers"])

        res = client.put(f"{URL}/settings", json=ON | {"currency": "JPY"}, headers=admin["headers"])

        assert (res.status_code, res.json()["currency"]) == (200, "JPY")


class TestTheCategories:
    def test_a_name_differing_only_in_case_is_refused(self, client, admin, library_mode):
        _category(client, admin, "Straße")
        res = client.post(f"{URL}/categories", json={"name": "STRASSE"}, headers=admin["headers"])
        assert res.status_code == 409
        assert res.json()["detail"]["code"] == "category_name_taken"

    def test_a_rename_onto_another_name_is_refused(self, client, admin, library_mode):
        _category(client, admin, "Child")
        staff = _category(client, admin, "Staff")
        body = {"name": "child"}
        res = client.patch(f"{URL}/categories/{staff['id']}", json=body, headers=admin["headers"])
        assert res.json()["detail"]["code"] == "category_name_taken"

    def test_a_rename_keeps_the_rules_of_the_category(self, client, admin, library_mode):
        child = _category(client, admin)
        client.put(f"{URL}/rules/{child['id']}/default", json=CHARGING, headers=admin["headers"])
        res = client.patch(f"{URL}/categories/{child['id']}", json={"name": "Kid"}, headers=admin["headers"])
        assert res.json()["name"] == "Kid"
        assert _current(client, admin) == [(child["id"], None)]

    def test_retiring_one_a_patron_carries_is_409_with_the_count(self, client, admin, library_mode, db):
        child = _category(client, admin)
        db.add_all([Patron(card_number=f"C{n}", surname="Pat", category_id=child["id"]) for n in range(3)])
        db.commit()
        res = client.post(f"{URL}/categories/{child['id']}/retire", headers=admin["headers"])
        assert res.status_code == 409
        detail = res.json()["detail"]
        assert (detail["code"], detail["count"]) == ("category_in_use", 3)
        assert client.get(f"{URL}/categories", headers=admin["headers"]).json()[0]["retired_at"] is None

    def test_retiring_supersedes_its_rules(self, client, admin, library_mode):
        child = _category(client, admin)
        for key in [f"{child['id']}/default", "default/default"]:
            client.put(f"{URL}/rules/{key}", json=CHARGING, headers=admin["headers"])
        res = client.post(f"{URL}/categories/{child['id']}/retire", headers=admin["headers"])
        assert res.status_code == 200
        assert res.json()["retired_at"] is not None
        assert _current(client, admin) == [(None, None)]

    def test_retiring_deletes_its_loan_terms(self, client, admin, library_mode, db):
        child = _category(client, admin)
        circulation.set_rule(db, circulation.Rule(90, 9, None, None), child["id"])
        db.commit()
        client.post(f"{URL}/categories/{child['id']}/retire", headers=admin["headers"])
        db.expire_all()
        assert db.query(LoanRule).filter(LoanRule.category_id == child["id"]).count() == 0

    def test_a_refused_retirement_keeps_its_loan_terms(self, client, admin, library_mode, db):
        child = _category(client, admin)
        db.add(Patron(card_number="C1", surname="Pat", category_id=child["id"]))
        circulation.set_rule(db, circulation.Rule(90, 9, None, None), child["id"])
        db.commit()
        res = client.post(f"{URL}/categories/{child['id']}/retire", headers=admin["headers"])
        assert res.status_code == 409
        db.expire_all()
        assert circulation.own_terms(db, child["id"]) == circulation.Rule(90, 9, None, None)

    def test_retiring_the_category_members_borrow_under_is_409_and_changes_nothing(
        self, client, admin, library_mode, db
    ):
        staff = _category(client, admin, "Staff")
        circulation.name_member_category(db, staff["id"])
        res = client.post(f"{URL}/categories/{staff['id']}/retire", headers=admin["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "category_for_members")
        assert client.get(f"{URL}/categories", headers=admin["headers"]).json()[0]["retired_at"] is None

    def test_a_retired_name_may_be_reused(self, client, admin, library_mode):
        child = _category(client, admin)
        client.post(f"{URL}/categories/{child['id']}/retire", headers=admin["headers"])
        assert _category(client, admin, "child")["id"] != child["id"]

    def test_a_retired_category_takes_no_new_rule_and_no_rename(self, client, admin, library_mode):
        child = _category(client, admin)
        client.post(f"{URL}/categories/{child['id']}/retire", headers=admin["headers"])
        rule = client.put(f"{URL}/rules/{child['id']}/default", json=CHARGING, headers=admin["headers"])
        body = {"name": "Kid"}
        rename = client.patch(f"{URL}/categories/{child['id']}", json=body, headers=admin["headers"])
        assert [rule.json()["detail"]["code"], rename.json()["detail"]["code"]] == ["category_retired"] * 2

    def test_the_list_counts_the_patrons_of_each(self, client, admin, library_mode, db):
        child, _staff = _category(client, admin), _category(client, admin, "Staff")
        db.add(Patron(card_number="C1", surname="Pat", category_id=child["id"]))
        db.commit()
        listed = client.get(f"{URL}/categories", headers=admin["headers"]).json()
        assert [(each["name"], each["patron_count"]) for each in listed] == [("Child", 1), ("Staff", 0)]


class TestTheRules:
    def test_a_change_supersedes_and_inserts(self, client, admin, library_mode):
        client.put(f"{URL}/rules/default/default", json=CHARGING, headers=admin["headers"])
        client.put(f"{URL}/rules/default/default", json={}, headers=admin["headers"])
        rules = _rules(client, admin)
        assert [(rule["amount_minor"], rule["superseded_at"] is None) for rule in rules] == [
            (None, True),
            (50, False),
        ]

    def test_a_removal_falls_through_and_keeps_the_history(self, client, admin, library_mode):
        client.put(f"{URL}/rules/default/default", json=CHARGING, headers=admin["headers"])
        res = client.delete(f"{URL}/rules/default/default", headers=admin["headers"])
        assert res.status_code == 204
        assert _current(client, admin) == []
        assert len(_rules(client, admin)) == 1

    def test_a_free_rule_with_a_cap_is_refused(self, client, admin, library_mode):
        res = client.put(f"{URL}/rules/default/default", json={"cap_minor": 100}, headers=admin["headers"])
        assert res.status_code == 422

    def test_a_free_rule_sent_with_every_field_at_its_default_is_taken(self, client, admin, library_mode):
        """A form sends every field, so zero grace and an unticked switch on a
        free rule are its defaults rather than terms."""
        body = {"grace_days": 0, "skip_closed_days": False}
        res = client.put(f"{URL}/rules/default/default", json=body, headers=admin["headers"])
        rule = res.json()
        assert res.status_code == 200
        assert (rule["amount_minor"], rule["grace_days"], rule["skip_closed_days"]) == (None, None, None)

    def test_a_charging_rule_without_a_period_is_refused(self, client, admin, library_mode):
        res = client.put(f"{URL}/rules/default/default", json={"amount_minor": 50}, headers=admin["headers"])
        assert res.status_code == 422

    def test_a_charging_rule_defaults_to_no_grace_and_counting_closed_days(self, client, admin, library_mode):
        res = client.put(f"{URL}/rules/default/default", json=CHARGING, headers=admin["headers"]).json()
        assert (res["grace_days"], res["skip_closed_days"], res["cap_minor"]) == (0, False, None)

    @pytest.mark.parametrize("side", [0, 1])
    def test_a_key_naming_nothing_is_404_where_one_naming_a_row_is_not(
        self, client, admin, library_mode, side
    ):
        """The 404 alone passes on a tree serving no rule route, so the same
        key naming a row that exists is made beside it and answers."""
        child = _category(client, admin)
        shelf = client.post("/api/collections", json={"name": "Reference"}, headers=admin["headers"]).json()
        real = [str(child["id"]), str(shelf["id"])]
        gone = list(real)
        gone[side] = "999"

        def put(key: list[str]) -> int:
            url = f"{URL}/rules/{key[0]}/{key[1]}"
            return client.put(url, json=CHARGING, headers=admin["headers"]).status_code

        assert (put(gone), put(real)) == (404, 200)

    def test_a_collection_the_admin_may_not_be_told_exists_is_404(
        self, client, admin, member, library_mode, make_book
    ):
        """A collection holding only another member's private book. A bare read
        by id would answer, which tells the admin it exists; `Shelving` is asked."""
        shelf = client.post("/api/collections", json={"name": "Theirs"}, headers=member["headers"]).json()
        book = make_book(member["headers"], title="Theirs", is_private=True)
        filed = client.patch(
            f"/api/books/{book['id']}/collection",
            json={"collection_id": shelf["id"]},
            headers=member["headers"],
        )
        assert filed.status_code == 200, filed.text
        res = client.put(f"{URL}/rules/default/{shelf['id']}", json=CHARGING, headers=admin["headers"])
        assert res.status_code == 404

    def test_the_list_leaves_out_a_rule_on_a_collection_the_admin_may_not_be_told_exists(
        self, client, admin, member, library_mode, make_book
    ):
        """Set while the collection was empty, which anybody may be told of;
        then a member files a private book in it. A deleted collection's rule
        stays beside it, so the filter is not dropping every keyed rule."""
        hidden = client.post("/api/collections", json={"name": "Theirs"}, headers=member["headers"]).json()
        gone = client.post("/api/collections", json={"name": "Gone"}, headers=admin["headers"]).json()
        for shelf in (hidden, gone):
            res = client.put(f"{URL}/rules/default/{shelf['id']}", json=CHARGING, headers=admin["headers"])
            assert res.status_code == 200, res.text
        book = make_book(member["headers"], title="Theirs", is_private=True)
        client.patch(
            f"/api/books/{book['id']}/collection",
            json={"collection_id": hidden["id"]},
            headers=member["headers"],
        )
        assert client.delete(f"/api/collections/{gone['id']}", headers=admin["headers"]).status_code == 204

        assert [rule["collection_id"] for rule in _rules(client, admin)] == [gone["id"]]

    @pytest.mark.parametrize("key", ["0/default", "default/-1", "Default/default", "1e3/default"])
    def test_a_key_that_is_neither_default_nor_an_id_is_422(self, client, admin, library_mode, key):
        assert client.put(f"{URL}/rules/{key}", json=CHARGING, headers=admin["headers"]).status_code == 422

    def test_a_rule_names_a_category_and_a_collection(self, client, admin, library_mode):
        child = _category(client, admin)
        shelf = client.post("/api/collections", json={"name": "Reference"}, headers=admin["headers"]).json()
        res = client.put(f"{URL}/rules/{child['id']}/{shelf['id']}", json=CHARGING, headers=admin["headers"])
        assert (res.json()["category_id"], res.json()["collection_id"]) == (child["id"], shelf["id"])


# ── Settling ──────────────────────────────────────────────────────────────────

HTTPS = {"X-Forwarded-Proto": "https"}
#: One payment key, so a repeated call in a table below is the same payment.
KEY = "6f1c2a52-0d7e-4c55-9a43-2b1f0c9e8d11"
#: What the desk does, any member in library mode (Q231).
AT_THE_DESK = [
    ("get", "/api/patrons/{patron_id}/fees", None),
    ("post", "/api/patrons/{patron_id}/payments", {"total_minor": 50, "method": "cash", "request_key": KEY}),
]
#: What stays an admin's judgement (831).
SETTLING = [
    ("post", "/api/patrons/{patron_id}/charges", {"amount_minor": 100, "reason": "Lost card"}),
    ("post", f"{URL}/{{fee_id}}/waive", {"amount_minor": 10, "reason": "Hardship"}),
    ("get", f"{URL}/log", None),
    ("get", "/api/receipts/{receipt_id}", None),
    ("post", "/api/receipts/{receipt_id}/void", {"reason": "Wrong patron"}),
]

#: The admin's routes a station may reach (`station_route`): a station enrolled for a
#: member is refused them as the member is, a 403.
ADMINS_AT_A_STATION = [
    ("get", "/api/receipts/{receipt_id}", None),
]
#: The yearly card fee, charged at the desk by any member in library mode (Q267).
CARD_FEE = "/api/patrons/{patron_id}/card-fee"
#: A found copy's refund, given by an admin or a station and never a member in their
#: own session (Q187, Q233): `tests/routers/test_fees_refunds.py` holds it.
REFUNDS = "/api/patrons/{patron_id}/refunds"
#: Paying for another patron, a member's in their own session and never a
#: station's (Q162): `tests/routers/test_fees_for_another.py` holds it.
PAY_FOR_ANOTHER = "/api/patrons/{patron_id}/pay-for-another"
#: Its two calls, which share the desk's household and session doors below.
FOR_ANOTHER = [
    ("get", PAY_FOR_ANOTHER, None),
    ("post", PAY_FOR_ANOTHER, {"total_minor": 50, "method": "cash", "request_key": KEY}),
]
#: The judgements on a bill, each a POST no station may make.
JUDGEMENTS = [
    (path, body)
    for verb, path, body in SETTLING
    if verb == "post" and (verb, path, body) not in ADMINS_AT_A_STATION
]


@pytest.fixture
def desk(client, admin, library_mode) -> None:
    """Fees in force in EUR."""
    res = client.put(f"{URL}/settings", json=ON, headers=admin["headers"])
    assert res.status_code == 200, res.text


def _patron(db, card: str = "C1") -> int:
    patron = Patron(card_number=card, surname="Lee", given_names="Pat")
    db.add(patron)
    db.commit()
    return patron.id


def _charge(client, admin, patron_id: int, amount: int = 300) -> dict:
    res = client.post(
        f"/api/patrons/{patron_id}/charges",
        json={"amount_minor": amount, "reason": "Lost card"},
        headers=admin["headers"],
    )
    assert res.status_code == 201, res.text
    return res.json()


def _pay(client, headers, patron_id: int, total: int, key: str | None = None, **extra):
    body = {"total_minor": total, "method": "cash", "request_key": key or str(uuid4())} | extra
    return client.post(f"/api/patrons/{patron_id}/payments", json=body, headers=headers)


def _bill(client, admin, patron_id: int) -> dict:
    res = client.get(f"/api/patrons/{patron_id}/fees", headers=admin["headers"])
    assert res.status_code == 200, res.text
    return res.json()


@pytest.fixture
def ledger(client, admin, desk, db) -> dict[str, int]:
    """A patron owing 300, a receipt of 100 against it: a real id for every path."""
    patron_id = _patron(db)
    fee = _charge(client, admin, patron_id)
    receipt = _pay(client, admin["headers"], patron_id, 100)
    assert receipt.status_code == 201, receipt.text
    return {"patron_id": patron_id, "fee_id": fee["id"], "receipt_id": receipt.json()["id"]}


def _station(client, admin, account: dict | None = None) -> dict[str, str]:
    """A station joined for `account`, the admin's own by default."""
    shown = client.post(
        "/api/stations",
        json={"user_id": (account or admin)["user"]["id"], "label": "Desk tablet"},
        headers=admin["headers"] | HTTPS,
    )
    assert shown.status_code == 201, shown.text
    res = client.post("/api/stations/redeem", json={"secret": shown.json()["secret"]}, headers=HTTPS)
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


class TestOnlyAnAdminInALibrarySettles:
    @pytest.mark.parametrize(("method", "path", "body"), SETTLING)
    def test_a_member_is_a_403(self, client, member, ledger, method, path, body):
        url = path.format(**ledger)
        assert _call(client, method, url, body, member["headers"]).status_code == 403

    @pytest.mark.parametrize(("method", "path", "body"), SETTLING)
    def test_an_admin_in_a_household_is_a_404_the_same_call_in_a_library_is_not(
        self, client, admin, ledger, db, method, path, body
    ):
        url = path.format(**ledger)
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        assert _call(client, method, url, body, admin["headers"]).status_code == 404
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        assert _call(client, method, url, body, admin["headers"]).status_code != 404

    def test_every_route_on_the_ledger_routers_is_in_the_table_above(self):
        from main import iter_api_routes
        from routers.fees import patron_router, receipt_router

        served = {
            (method.lower(), route.path)
            for route in iter_api_routes([*patron_router.routes, *receipt_router.routes])
            for method in route.methods or ()
        }
        assert served == {(method, path) for method, path, _ in SETTLING if not path.startswith(URL)}


class TestEveryMemberInALibraryTakesMoney:
    """Reading a bill and taking a payment are every member's in library mode (Q231)."""

    @pytest.mark.parametrize(("method", "path", "body"), AT_THE_DESK)
    def test_a_member_in_library_mode_is_answered(self, client, member, ledger, method, path, body):
        res = _call(client, method, path.format(**ledger), body, member["headers"])

        assert res.status_code in {200, 201}, res.text

    @pytest.mark.parametrize(("method", "path", "body"), [*AT_THE_DESK, *FOR_ANOTHER])
    @pytest.mark.parametrize("caller", ["member", "admin"])
    def test_a_household_is_a_404_to_anyone_signed_in(
        self, client, db, request, ledger, caller, method, path, body
    ):
        headers = request.getfixturevalue(caller)["headers"]
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        res = _call(client, method, path.format(**ledger), body, headers)

        assert res.status_code == 404
        # The same call in a library is answered, so the 404 above is the
        # household's and not a path the router never served.
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        assert _call(client, method, path.format(**ledger), body, headers).status_code != 404

    @pytest.mark.parametrize(("method", "path", "body"), [*AT_THE_DESK, *FOR_ANOTHER])
    def test_no_session_is_a_401(self, client, ledger, method, path, body):
        assert _call(client, method, path.format(**ledger), body, {}).status_code == 401

    def test_a_payment_a_member_takes_is_recorded_as_theirs(self, client, member, ledger):
        res = _pay(client, member["headers"], ledger["patron_id"], 50)

        assert (res.status_code, res.json()["taken_by"]) == (201, member["user"]["username"])

    def test_every_route_on_the_desk_router_is_in_the_table_above(self):
        from main import iter_api_routes
        from routers.fees import desk_router

        served = {
            (method.lower(), route.path)
            for route in iter_api_routes(desk_router.routes)
            for method in route.methods or ()
        }
        assert served == {(method, path) for method, path, _ in [*AT_THE_DESK, *FOR_ANOTHER]} | {
            ("post", CARD_FEE),
            ("post", REFUNDS),
        }


class TestAStationEnrolledForAMember:
    """A member's station does what the member does at the desk (Q231), and
    gains no judgement: those carry no `station_route` mark or stay an admin's."""

    @pytest.mark.parametrize(("method", "path", "body"), AT_THE_DESK)
    def test_it_is_answered_at_the_desk(self, client, admin, member, ledger, method, path, body):
        station = _station(client, admin, member)

        res = _call(client, method, path.format(**ledger), body, station)

        assert res.status_code in {200, 201}, res.text

    @pytest.mark.parametrize(("path", "body"), JUDGEMENTS)
    def test_a_judgement_is_a_401(self, client, admin, member, ledger, path, body):
        station = _station(client, admin, member)

        assert client.post(path.format(**ledger), json=body, headers=station).status_code == 401

    @pytest.mark.parametrize(("method", "path", "body"), ADMINS_AT_A_STATION)
    def test_an_admins_station_door_is_a_403(self, client, admin, member, ledger, method, path, body):
        station = _station(client, admin, member)

        assert _call(client, method, path.format(**ledger), body, station).status_code == 403


@pytest.fixture
def history(client, admin, desk, db) -> dict[str, int]:
    """One patron's history: a fee paid off, one waived whole, one still owed,
    and a receipt voided against the owed one."""
    patron_id = _patron(db)
    paid, waived, open_ = (_charge(client, admin, patron_id, amount)["id"] for amount in (100, 80, 300))
    assert _pay(client, admin["headers"], patron_id, 100, fee_ids=[paid]).status_code == 201
    res = client.post(f"{URL}/{waived}/waive", json={"reason": "Hardship"}, headers=admin["headers"])
    assert res.status_code == 200, res.text
    voided = _pay(client, admin["headers"], patron_id, 50, fee_ids=[open_]).json()["id"]
    res = client.post(f"/api/receipts/{voided}/void", json={"reason": "Mistyped"}, headers=admin["headers"])
    assert res.status_code == 200, res.text
    return {"patron_id": patron_id, "paid": paid, "waived": waived, "open": open_}


class TestAMemberReadsTheOpenFeesAlone:
    """Q132: a member reads the open fee lines and the open total; closed
    lines, waivers and receipts, voided ones included, stay an admin's."""

    def test_a_member_reads_the_owed_fee_and_no_receipt(self, client, member, history):
        bill = client.get(f"/api/patrons/{history['patron_id']}/fees", headers=member["headers"]).json()

        assert ([fee["id"] for fee in bill["fees"]], bill["receipts"], bill["owed_minor"]) == (
            [history["open"]],
            [],
            300,
        )

    def test_an_admin_reads_every_fee_and_both_receipts(self, client, admin, history):
        bill = _bill(client, admin, history["patron_id"])

        every = sorted([history["paid"], history["waived"], history["open"]])
        assert (sorted(fee["id"] for fee in bill["fees"]), len(bill["receipts"])) == (every, 2)


class TestPaying:
    def test_more_than_is_owed_is_400_and_takes_nothing(self, client, admin, desk, db):
        patron_id = _patron(db)
        _charge(client, admin, patron_id)
        res = _pay(client, admin["headers"], patron_id, 301)
        assert (res.status_code, res.json()["detail"]["code"]) == (400, "overpaid")
        assert _bill(client, admin, patron_id)["receipts"] == []

    def test_one_request_key_twice_is_one_receipt_answered_200(self, client, admin, desk, db):
        patron_id = _patron(db)
        _charge(client, admin, patron_id)
        first = _pay(client, admin["headers"], patron_id, 100, key=KEY)
        again = _pay(client, admin["headers"], patron_id, 100, key=KEY)
        assert (first.status_code, again.status_code) == (201, 200)
        assert again.json()["id"] == first.json()["id"]
        assert _bill(client, admin, patron_id)["owed_minor"] == 200

    @pytest.mark.parametrize(
        "key",
        [
            pytest.param(KEY + "0", id="one past the column"),
            pytest.param(KEY.upper(), id="the same key in upper case"),
            pytest.param("x" * 100_000, id="a body sized key"),
        ],
    )
    def test_a_key_other_than_a_canonical_uuid_is_a_422_and_takes_nothing(self, client, admin, desk, db, key):
        patron_id = _patron(db)
        _charge(client, admin, patron_id)
        assert _pay(client, admin["headers"], patron_id, 100, key=key).status_code == 422
        assert _bill(client, admin, patron_id)["receipts"] == []

    def test_it_goes_to_the_oldest_fee_first(self, client, admin, desk, db):
        patron_id = _patron(db)
        older, newer = _charge(client, admin, patron_id), _charge(client, admin, patron_id, 200)
        receipt = _pay(client, admin["headers"], patron_id, 350).json()
        assert [(line["fee_id"], line["amount_minor"]) for line in receipt["lines"]] == [
            (older["id"], 300),
            (newer["id"], 50),
        ]

    def test_a_named_fee_takes_the_payment_alone(self, client, admin, desk, db):
        patron_id = _patron(db)
        _charge(client, admin, patron_id)
        newer = _charge(client, admin, patron_id, 200)
        _pay(client, admin["headers"], patron_id, 200, fee_ids=[newer["id"]])
        assert [fee["owed_minor"] for fee in _bill(client, admin, patron_id)["fees"]] == [300, 0]

    def test_a_voided_receipt_is_owed_again(self, client, admin, ledger):
        res = client.post(
            f"/api/receipts/{ledger['receipt_id']}/void",
            json={"reason": "Wrong patron"},
            headers=admin["headers"],
        )
        assert res.status_code == 200, res.text
        assert res.json()["voided_by"] == "admin"
        assert _bill(client, admin, ledger["patron_id"])["owed_minor"] == 300


class TestAReasonIsRequired:
    @pytest.mark.parametrize("reason", [None, "", "   "])
    def test_a_waiver_without_one_is_422(self, client, admin, ledger, reason):
        body = {} if reason is None else {"reason": reason}
        res = client.post(f"{URL}/{ledger['fee_id']}/waive", json=body, headers=admin["headers"])
        assert res.status_code == 422

    @pytest.mark.parametrize("reason", [None, "", "   "])
    def test_a_hand_charge_without_one_is_422(self, client, admin, ledger, reason):
        body = {"amount_minor": 100} | ({} if reason is None else {"reason": reason})
        res = client.post(f"/api/patrons/{ledger['patron_id']}/charges", json=body, headers=admin["headers"])
        assert res.status_code == 422

    def test_a_void_without_one_is_422(self, client, admin, ledger):
        res = client.post(f"/api/receipts/{ledger['receipt_id']}/void", json={}, headers=admin["headers"])
        assert res.status_code == 422


class TestWaivingAndCharging:
    def test_a_waiver_forgives_what_is_left(self, client, admin, ledger):
        res = client.post(
            f"{URL}/{ledger['fee_id']}/waive", json={"reason": "Hardship"}, headers=admin["headers"]
        )
        assert (res.json()["forgiven_minor"], res.json()["owed_minor"]) == (200, 0)

    def test_waiving_more_than_is_left_is_400(self, client, admin, ledger):
        res = client.post(
            f"{URL}/{ledger['fee_id']}/waive",
            json={"amount_minor": 201, "reason": "Hardship"},
            headers=admin["headers"],
        )
        assert (res.status_code, res.json()["detail"]["code"]) == (400, "overwaived")

    def test_a_hand_charge_with_fees_switched_off_is_409(self, client, admin, library_mode, db):
        res = client.post(
            f"/api/patrons/{_patron(db)}/charges",
            json={"amount_minor": 100, "reason": "Lost card"},
            headers=admin["headers"],
        )
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "fees_not_in_force")

    def test_a_receipt_is_voided_once(self, client, admin, ledger):
        url = f"/api/receipts/{ledger['receipt_id']}/void"
        client.post(url, json={"reason": "Wrong patron"}, headers=admin["headers"])
        res = client.post(url, json={"reason": "Again"}, headers=admin["headers"])
        assert (res.status_code, res.json()["detail"]["code"]) == (409, "receipt_voided")

    def test_the_log_names_each_settlement_newest_first(self, client, admin, ledger):
        client.post(f"{URL}/{ledger['fee_id']}/waive", json={"reason": "Hardship"}, headers=admin["headers"])
        items = client.get(f"{URL}/log", headers=admin["headers"]).json()["items"]
        fee_lines = [item["event"] for item in items if item["rule_id"] is None]
        assert fee_lines == ["waiver", "payment", "charge"]

    def test_a_rule_line_names_nobody_since_who_set_a_rule_is_provenance(self, client, admin, ledger):
        set_rule = client.put(f"{URL}/rules/default/default", json=CHARGING, headers=admin["headers"])
        assert set_rule.status_code == 200, set_rule.text
        items = client.get(f"{URL}/log", headers=admin["headers"]).json()["items"]
        rule_lines = [item["by"] for item in items if item["rule_id"] is not None]
        assert rule_lines
        assert set(rule_lines) == {None}


class TestAStation:
    """A station may take money and read a bill, never forgive or void one."""

    @pytest.mark.parametrize(
        ("path", "body"),
        [
            ("/api/patrons/{patron_id}/charges", {"amount_minor": 100, "reason": "Lost card"}),
            (f"{URL}/{{fee_id}}/waive", {"reason": "Hardship"}),
            ("/api/receipts/{receipt_id}/void", {"reason": "Wrong patron"}),
        ],
    )
    def test_it_is_refused_a_judgement_as_nobody_is(self, client, admin, ledger, path, body):
        url = path.format(**ledger)
        assert client.post(url, json=body, headers=_station(client, admin)).status_code == 401

    def test_it_takes_a_payment_marked_as_taken_there(self, client, admin, ledger):
        res = _pay(client, _station(client, admin), ledger["patron_id"], 50)
        assert (res.status_code, res.json()["at_station"]) == (201, True)

    def test_walking_every_id_it_reads_the_amounts_and_never_a_name_a_card_or_a_reason(
        self, client, admin, desk, db
    ):
        secrets = {"Ines Vogt", "LIB-0042", "Broke the spine", "Rang up twice"}
        patron = Patron(card_number="LIB-0042", surname="Vogt", given_names="Ines")
        db.add(patron)
        db.commit()
        res = client.post(
            f"/api/patrons/{patron.id}/charges",
            json={"amount_minor": 300, "reason": "Broke the spine"},
            headers=admin["headers"],
        )
        assert res.status_code == 201, res.text
        kept, voided = (_pay(client, admin["headers"], patron.id, 100).json()["id"] for _ in range(2))
        res = client.post(
            f"/api/receipts/{voided}/void", json={"reason": "Rang up twice"}, headers=admin["headers"]
        )
        assert res.status_code == 200, res.text
        own = client.get(f"/api/patrons/{patron.id}/fees", headers=admin["headers"]).text
        assert [secret for secret in secrets if secret not in own] == []

        station = _station(client, admin)
        bills = {n: client.get(f"/api/patrons/{n}/fees", headers=station) for n in range(1, patron.id + 2)}
        receipts = {n: client.get(f"/api/receipts/{n}", headers=station) for n in range(1, voided + 2)}
        paid = _pay(client, station, patron.id, 50)

        assert (bills[patron.id].json()["owed_minor"], receipts[kept].json()["total_minor"]) == (200, 100)
        assert (receipts[voided].status_code, paid.status_code) == (200, 201)
        read = [*bills.values(), *receipts.values(), paid]
        assert [secret for res in read for secret in secrets if secret in res.text] == []

    def test_a_member_walking_every_patron_id_reads_the_amounts_and_never_a_name_a_card_or_a_reason(
        self, client, admin, member, desk, db
    ):
        """A member reads a bill as a station does (Q231): the register is an admin's."""
        secrets = {"Ines Vogt", "LIB-0042", "Broke the spine", "Rang up twice"}
        patron = Patron(card_number="LIB-0042", surname="Vogt", given_names="Ines")
        db.add(patron)
        db.commit()
        res = client.post(
            f"/api/patrons/{patron.id}/charges",
            json={"amount_minor": 300, "reason": "Broke the spine"},
            headers=admin["headers"],
        )
        assert res.status_code == 201, res.text
        voided = _pay(client, admin["headers"], patron.id, 100).json()["id"]
        res = client.post(
            f"/api/receipts/{voided}/void", json={"reason": "Rang up twice"}, headers=admin["headers"]
        )
        assert res.status_code == 200, res.text
        own = client.get(f"/api/patrons/{patron.id}/fees", headers=admin["headers"]).text
        assert [secret for secret in secrets if secret not in own] == []

        bills = {
            n: client.get(f"/api/patrons/{n}/fees", headers=member["headers"])
            for n in range(1, patron.id + 2)
        }
        paid = _pay(client, member["headers"], patron.id, 50)

        assert (bills[patron.id].json()["owed_minor"], paid.status_code) == (300, 201)
        read = [*bills.values(), paid]
        assert [secret for res in read for secret in secrets if secret in res.text] == []


class TestTheBillWithholdsAnUnseenCopy:
    def test_a_receipt_names_a_title_the_admin_sees_and_withholds_one_it_does_not(
        self, client, admin, member, desk, db, make_book
    ):
        patron_id = _patron(db)
        rule = client.put(f"{URL}/rules/default/default", json=CHARGING, headers=admin["headers"]).json()
        moment = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=3)
        # Both books first: a request made while this session holds a write
        # would wait on SQLite's lock.
        books = [
            make_book(member["headers"], title=title, is_private=title == "Diary")
            for title in ("Dune", "Diary")
        ]
        for book in books:
            loan = Loan(
                book_id=book["id"],
                loaned_to_patron_id=patron_id,
                loaned_by_user_id=member["user"]["id"],
                loaned_at=moment,
                returned_at=moment,
            )
            db.add(loan)
            db.flush()
            db.add(
                Fee(
                    patron_id=patron_id,
                    loan_id=loan.id,
                    kind=FeeKind.OVERDUE,
                    fee_rule_id=rule["id"],
                    late_days=1,
                    charged_days=1,
                    currency="EUR",
                    amount_minor=50,
                    charged_at=moment,
                )
            )
        db.commit()

        lines = _pay(client, admin["headers"], patron_id, 100).json()["lines"]

        shown, withheld = (line["fee"]["loan"] for line in lines)
        assert (shown["withheld"], shown["title"]) == (False, "Dune")
        assert withheld == {
            "withheld": True,
            "book_id": None,
            "title": None,
            "loaned_at": None,
            "due_at": None,
            "returned_at": None,
            "lost_at": None,
        }


@pytest.fixture
def card_rule(client, admin, desk) -> dict:
    """A yearly card fee of 2000 for every patron."""
    res = client.put(f"{URL}/card-rules/default", json={"amount_minor": 2000}, headers=admin["headers"])
    assert res.status_code == 200, res.text
    return res.json()


class TestEveryMemberInALibraryChargesTheCardFee:
    """Charging the yearly card fee is any member's at the desk in library mode (Q267)."""

    def test_a_member_in_library_mode_charges_it_as_theirs(self, client, admin, member, card_rule, db):
        patron_id = _patron(db)

        res = client.post(CARD_FEE.format(patron_id=patron_id), headers=member["headers"])

        log = client.get(f"{URL}/log", headers=admin["headers"]).json()["items"]
        charged = [entry for entry in log if entry["event"] == "card_fee"]
        assert (res.status_code, res.json()["amount_minor"]) == (201, 2000)
        assert [entry["by"] for entry in charged] == [member["user"]["username"]]

    @pytest.mark.parametrize("caller", ["member", "admin"])
    def test_a_household_is_a_404_to_anyone_signed_in(self, client, request, card_rule, db, caller):
        patron_id = _patron(db)
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        headers = request.getfixturevalue(caller)["headers"]

        res = client.post(CARD_FEE.format(patron_id=patron_id), headers=headers)

        assert res.status_code == 404

    def test_a_station_enrolled_for_a_member_charges_it(self, client, admin, member, card_rule, db):
        station = _station(client, admin, member)

        res = client.post(CARD_FEE.format(patron_id=_patron(db)), headers=station)

        assert (res.status_code, res.json()["amount_minor"]) == (201, 2000)

    def test_no_session_is_a_401(self, client, card_rule, db):
        assert client.post(CARD_FEE.format(patron_id=_patron(db))).status_code == 401


class TestTheCardFee:
    def test_a_rule_change_supersedes_and_lists_the_current_one_first(self, client, admin, card_rule):
        client.put(f"{URL}/card-rules/default", json={"amount_minor": 2500}, headers=admin["headers"])
        rules = client.get(f"{URL}/card-rules", headers=admin["headers"]).json()
        assert [(rule["amount_minor"], rule["superseded_at"] is None) for rule in rules] == [
            (2500, True),
            (2000, False),
        ]

    def test_a_rule_for_a_category_that_does_not_exist_is_404(self, client, admin, desk):
        res = client.put(f"{URL}/card-rules/999", json={"amount_minor": 2000}, headers=admin["headers"])
        assert res.status_code == 404

    def test_a_second_unsettled_card_fee_is_409(self, client, admin, card_rule, db):
        url = f"/api/patrons/{_patron(db)}/card-fee"
        first = client.post(url, headers=admin["headers"])
        again = client.post(url, headers=admin["headers"])
        assert (first.status_code, first.json()["amount_minor"]) == (201, 2000)
        assert (again.status_code, again.json()["detail"]["code"]) == (409, "card_fee_open")

    def test_a_station_charges_it_and_reads_no_registration_date(self, client, admin, card_rule, db):
        patron_id = _patron(db)
        station = _station(client, admin)
        charged = client.post(f"/api/patrons/{patron_id}/card-fee", headers=station)
        assert charged.status_code == 201, charged.text
        assert _pay(client, admin["headers"], patron_id, 2000).status_code == 201

        own = _bill(client, admin, patron_id)["fees"][0]
        seen = client.get(f"/api/patrons/{patron_id}/fees", headers=station).json()["fees"][0]
        assert own["extended_to"] is not None
        assert (seen["extends_from"], seen["extended_to"]) == (None, None)


class TestAFeeSettingsChangeIsLogged:
    """Owner Q406: a fee setting or a fee rule changed is in the staff action
    log, by the request that changed it (`auth.SettingsAdmin`)."""

    @staticmethod
    def _logged(db) -> list[tuple]:
        db.expire_all()
        rows = db.scalars(select(StaffActionEntry).order_by(StaffActionEntry.id))
        return [(row.action, row.field, row.before, row.after, row.by_user_id) for row in rows]

    def test_the_settings_saved_are_logged_once_and_saved_again_unchanged_not_at_all(
        self, client, admin, db, library_mode
    ):
        for _ in range(2):
            res = client.put(f"{URL}/settings", json=ON, headers=admin["headers"])
            assert res.status_code == 200, res.text

        changed = (StaffAction.SETTING_CHANGED, f"PUT {URL}/settings", None, None, admin["user"]["id"])
        assert self._logged(db) == [changed]

    def test_a_fee_rule_removed_is_logged_by_its_path(self, client, admin, db, library_mode):
        client.put(f"{URL}/settings", json=ON, headers=admin["headers"])
        client.put(f"{URL}/rules/default/default", json=CHARGING, headers=admin["headers"])

        res = client.delete(f"{URL}/rules/default/default", headers=admin["headers"])

        assert res.status_code == 204, res.text
        expected = (StaffAction.SETTING_CHANGED, f"DELETE {URL}/rules/default/default")
        assert self._logged(db)[-1][:2] == expected
