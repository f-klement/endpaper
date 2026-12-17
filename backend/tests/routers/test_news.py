"""Tests for backend/routers/news.py: library news on the public catalogue and the Lectern (ticket 884)."""

import pytest

import settings_store
from enums import SettingKey
from routers.news import NEWS_SHOWN
from routers.public import PUBLIC_PREFIX
from routers.visit import VISIT_PREFIX

NEWS = "/api/news"
PUBLIC_NEWS = f"{PUBLIC_PREFIX}/news"
LECTERN_NEWS = f"{VISIT_PREFIX}/news"
HTTPS = {"X-Forwarded-Proto": "https"}


def _library(db, *, mode: bool = True, published: bool = True) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true" if mode else "false")
    settings_store.set_value(db, SettingKey.PUBLIC_CATALOGUE_ENABLED, "true" if published else "false")


def _write(client, admin, title: str, **fields) -> dict:
    answer = client.post(
        NEWS, json={"title": title, "body": f"About {title}.", **fields}, headers=admin["headers"]
    )
    assert answer.status_code == 201, answer.text
    return answer.json()


def _titles(answer) -> list[str]:
    assert answer.status_code == 200, answer.text
    return [item["title"] for item in answer.json()]


@pytest.fixture
def lectern(client, db, admin) -> dict[str, str]:
    """A joined Lectern's headers, through the API; joining needs library mode."""
    _library(db)
    shown = client.post(
        "/api/stations", json={"kind": "visitor", "label": "Hall"}, headers=admin["headers"] | HTTPS
    )
    assert shown.status_code == 201, shown.text
    redeemed = client.post(
        "/api/visitor-devices/redeem", json={"secret": shown.json()["secret"]}, headers=HTTPS
    )
    assert redeemed.status_code == 200, redeemed.text
    return {"Authorization": f"Bearer {redeemed.json()['access_token']}"}


class TestTheReadersSeeIt:
    def test_the_public_catalogue_shows_every_item_newest_first(self, client, db, admin):
        _library(db)
        _write(client, admin, "Summer hours")
        _write(client, admin, "Reading club", on_lectern=True)
        assert _titles(client.get(PUBLIC_NEWS)) == ["Reading club", "Summer hours"]

    def test_a_reader_is_shown_the_title_the_text_and_the_day_but_not_where_it_shows(self, client, db, admin):
        _library(db)
        _write(client, admin, "Summer hours")
        assert set(client.get(PUBLIC_NEWS).json()[0]) == {"id", "title", "body", "published_at"}

    def test_the_lectern_shows_only_the_items_marked_for_it(self, client, db, admin, lectern):
        _library(db)
        _write(client, admin, "Summer hours")
        _write(client, admin, "Reading club", on_lectern=True)
        assert _titles(client.get(LECTERN_NEWS, headers=lectern)) == ["Reading club"]

    def test_an_item_is_not_on_the_lectern_unless_asked(self, client, db, admin):
        _library(db)
        assert _write(client, admin, "Summer hours")["on_lectern"] is False

    def test_the_lectern_shows_its_news_while_the_catalogue_is_unpublished(self, client, db, admin, lectern):
        _library(db, published=False)
        _write(client, admin, "Reading club", on_lectern=True)
        assert _titles(client.get(LECTERN_NEWS, headers=lectern)) == ["Reading club"]

    def test_an_unpublished_catalogue_shows_no_news(self, client, db, admin):
        _library(db, published=False)
        _write(client, admin, "Summer hours")
        assert client.get(PUBLIC_NEWS).status_code == 404

    def test_a_reader_sees_only_the_newest_items(self, client, db, admin):
        _library(db)
        for number in range(NEWS_SHOWN + 1):
            _write(client, admin, f"Item {number}")
        titles = _titles(client.get(PUBLIC_NEWS))
        assert (len(titles), "Item 0" in titles, titles[0]) == (NEWS_SHOWN, False, f"Item {NEWS_SHOWN}")


class TestTheAdminEditsIt:
    def test_an_edit_moves_an_item_onto_the_lectern_and_keeps_its_place(self, client, db, admin, lectern):
        _library(db)
        first = _write(client, admin, "Summer hours")
        _write(client, admin, "Reading club")
        edited = client.put(
            f"{NEWS}/{first['id']}",
            json={"title": "Summer hours", "body": "Closed Mondays.", "on_lectern": True},
            headers=admin["headers"],
        )
        assert edited.status_code == 200, edited.text
        assert _titles(client.get(PUBLIC_NEWS)) == ["Reading club", "Summer hours"]
        assert client.get(LECTERN_NEWS, headers=lectern).json()[0]["body"] == "Closed Mondays."

    def test_a_deleted_item_leaves_both_screens(self, client, db, admin, lectern):
        _library(db)
        item = _write(client, admin, "Reading club", on_lectern=True)
        assert client.delete(f"{NEWS}/{item['id']}", headers=admin["headers"]).status_code == 204
        lectern_titles = _titles(client.get(LECTERN_NEWS, headers=lectern))
        assert (_titles(client.get(PUBLIC_NEWS)), lectern_titles) == ([], [])

    def test_the_admins_list_holds_items_past_what_readers_see(self, client, db, admin):
        _library(db)
        for number in range(NEWS_SHOWN + 1):
            _write(client, admin, f"Item {number}")
        assert "Item 0" in _titles(client.get(NEWS, headers=admin["headers"]))

    def test_editing_an_item_that_is_gone_is_404(self, client, db, admin):
        _library(db)
        answer = client.put(f"{NEWS}/9", json={"title": "A", "body": "B"}, headers=admin["headers"])
        assert answer.status_code == 404

    @pytest.mark.parametrize("field", ["title", "body"])
    def test_a_blank_field_is_refused(self, client, db, admin, field):
        _library(db)
        item = {"title": "Summer hours", "body": "Closed Mondays."} | {field: "  \n "}
        assert client.post(NEWS, json=item, headers=admin["headers"]).status_code == 422

    def test_a_title_is_kept_on_one_line(self, client, db, admin):
        _library(db)
        assert _write(client, admin, "Summer\nhours")["title"] == "Summer hours"

    @pytest.mark.parametrize("method", ["GET", "POST", "PUT", "DELETE"])
    def test_a_member_is_refused_every_method_and_changes_nothing(self, client, db, admin, member, method):
        _library(db)
        item = _write(client, admin, "Summer hours")
        url = NEWS if method in ("GET", "POST") else f"{NEWS}/{item['id']}"
        body = None if method in ("GET", "DELETE") else {"title": "Changed", "body": "Changed."}
        answer = client.request(method, url, json=body, headers=member["headers"])
        assert answer.status_code == 403
        assert client.get(NEWS, headers=admin["headers"]).json() == [item]

    def test_a_household_has_no_news(self, client, db, admin):
        _library(db, mode=False, published=False)
        assert client.get(NEWS, headers=admin["headers"]).status_code == 404
