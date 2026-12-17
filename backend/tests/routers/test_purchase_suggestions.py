"""Patrons' suggestions of a title to buy, as staff read and decide them (ticket 879, Q401)."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

import settings_store
from accounts import now
from enums import SettingKey, SuggestionState
from models import Patron, PurchaseSuggestion
from routers import purchase_suggestions

URL = "/api/purchase-suggestions"


@pytest.fixture
def library(db) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
    db.commit()


@pytest.fixture
def taking(db, library) -> None:
    settings_store.set_value(db, SettingKey.PURCHASE_SUGGESTIONS_ENABLED, "true")
    db.commit()


@pytest.fixture
def patron(db) -> Patron:
    row = Patron(card_number="20000001234", surname="Kern", given_names="Anna")
    db.add(row)
    db.commit()
    return row


def _suggest(
    db, patron: Patron, title: str, minutes_ago: int = 0, state: SuggestionState = SuggestionState.SUGGESTED
) -> int:
    row = PurchaseSuggestion(
        patron_id=patron.id, title=title, state=state, suggested_at=now() - timedelta(minutes=minutes_ago)
    )
    db.add(row)
    db.commit()
    return row.id


def _states(db) -> list[tuple[str, str]]:
    columns = (PurchaseSuggestion.title, PurchaseSuggestion.state)
    rows = db.execute(select(*columns).order_by(PurchaseSuggestion.id))
    return [(title, str(state)) for title, state in rows]


class TestTheListOnTheMaintainPage:
    def test_open_suggestions_are_listed_oldest_first_naming_the_patron_by_the_cards_last_four(
        self, client, member, db, taking, patron
    ):
        newer = _suggest(db, patron, "Bleak House", minutes_ago=1)
        older = _suggest(db, patron, "Middlemarch", minutes_ago=5, state=SuggestionState.ACCEPTED)

        listed = client.get(URL, headers=member["headers"]).json()

        keys = ("id", "title", "state", "surname", "card_last_four", "card_number")
        assert [tuple(row[key] for key in keys) for row in listed] == [
            (older, "Middlemarch", "accepted", "Kern", "1234", None),
            (newer, "Bleak House", "suggested", "Kern", "1234", None),
        ]

    def test_ordered_and_declined_suggestions_leave_the_list(self, client, member, db, taking, patron):
        _suggest(db, patron, "Ordered", state=SuggestionState.ORDERED)
        _suggest(db, patron, "Declined", state=SuggestionState.DECLINED)

        assert client.get(URL, headers=member["headers"]).json() == []

    def test_an_admin_reads_the_whole_card(self, client, admin, db, taking, patron):
        _suggest(db, patron, "Middlemarch")

        [row] = client.get(URL, headers=admin["headers"]).json()

        assert row["card_number"] == "20000001234"


class TestDeciding:
    @pytest.mark.parametrize("state", ["accepted", "ordered", "declined"])
    def test_staff_set_the_state_the_patron_reads(self, client, member, db, taking, patron, state):
        suggestion = _suggest(db, patron, "Middlemarch")

        res = client.put(f"{URL}/{suggestion}", json={"state": state}, headers=member["headers"])

        assert (res.status_code, res.json()["state"], _states(db)) == (200, state, [("Middlemarch", state)])

    def test_a_decline_is_put_right_by_setting_another_state(self, client, member, db, taking, patron):
        suggestion = _suggest(db, patron, "Middlemarch", state=SuggestionState.DECLINED)

        client.put(f"{URL}/{suggestion}", json={"state": "accepted"}, headers=member["headers"])

        assert _states(db) == [("Middlemarch", "accepted")]

    def test_setting_it_back_to_suggested_is_refused(self, client, member, db, taking, patron):
        suggestion = _suggest(db, patron, "Middlemarch", state=SuggestionState.ACCEPTED)

        res = client.put(f"{URL}/{suggestion}", json={"state": "suggested"}, headers=member["headers"])

        assert (res.status_code, _states(db)) == (422, [("Middlemarch", "accepted")])

    def test_no_suggestion_is_404(self, client, member, taking):
        res = client.put(f"{URL}/999", json={"state": "ordered"}, headers=member["headers"])

        assert res.status_code == 404


class TestTheDoor:
    def test_with_the_switch_off_the_list_is_404(self, client, member, library):
        assert client.get(URL, headers=member["headers"]).status_code == 404

    def test_a_household_is_answered_404_whatever_the_switch_says(self, client, member, db):
        settings_store.set_value(db, SettingKey.PURCHASE_SUGGESTIONS_ENABLED, "true")
        db.commit()

        assert client.get(URL, headers=member["headers"]).status_code == 404

    def test_no_session_is_401(self, client, taking):
        assert client.get(URL).status_code == 401


class TestWhenItWasDecided:
    def test_the_decision_day_is_answered_and_the_patrons_list_reads_it_back(
        self, client, member, db, taking, patron, monkeypatch
    ):
        decided = datetime(2026, 5, 4, 10, 30)
        monkeypatch.setattr(purchase_suggestions, "now", lambda: decided)
        suggestion = _suggest(db, patron, "Middlemarch")

        res = client.put(f"{URL}/{suggestion}", json={"state": "accepted"}, headers=member["headers"])

        [own] = purchase_suggestions.own_suggestions(db, patron.id)
        assert (_moment(res.json()["decided_at"]), own.decided_at) == (decided, decided)


def _moment(stamp: str) -> datetime:
    """An answered UTC stamp as the naive UTC a column holds."""
    return datetime.fromisoformat(stamp).astimezone(UTC).replace(tzinfo=None)
