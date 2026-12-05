"""A book's "find it at my library" link: `GET /api/books/{id}/library-link`.

`test_openurl.py` holds how the link is built and which base addresses are
refused; these hold what the route adds: that it answers only where an admin
set a resolver, only to a caller who may read the book, and only from what
that caller's book page shows.
"""

from urllib.parse import parse_qs, urlsplit

import pytest

import settings_store
from enums import SettingKey

RESOLVER = "https://resolver.library.invalid/openurl"
ISBN = "9781783742387"
DOI = "10.11647/obp.0095"


@pytest.fixture
def a_resolver(db):
    settings_store.set_value(db, SettingKey.LINK_RESOLVER_URL, RESOLVER)
    db.commit()


def link(client, book_id: int, headers: dict[str, str]):
    return client.get(f"/api/books/{book_id}/library-link", headers=headers)


def keys(url: str) -> dict[str, list[str]]:
    return parse_qs(urlsplit(url).query)


class TestTheLibraryLink:
    def test_a_book_links_to_the_resolver_with_its_title_isbn_and_doi(
        self, client, member, make_book, a_resolver
    ):
        book = make_book(
            member["headers"],
            title="Digital Humanities",
            isbn=ISBN,
            identifiers=[{"scheme": "doi", "value": DOI}],
        )

        url = link(client, book["id"], member["headers"]).json()["url"]

        assert url.startswith(f"{RESOLVER}?")
        sent = keys(url)
        assert sent["rft.btitle"] == ["Digital Humanities"]
        assert sent["rft.isbn"] == [ISBN]
        assert sent["rft_id"] == [f"info:doi/{DOI}"]
        assert sent["rft_val_fmt"] == ["info:ofi/fmt:kev:mtx:book"]

    def test_no_resolver_means_no_link(self, client, member, make_book):
        book = make_book(member["headers"], isbn=ISBN)

        res = link(client, book["id"], member["headers"])

        assert res.status_code == 200
        assert res.json() == {"url": None}

    def test_a_resolver_stored_past_the_write_as_script_means_no_link(self, client, member, make_book, db):
        """A restore or a hand edit stores what the setting's write refuses."""
        settings_store.set_value(db, SettingKey.LINK_RESOLVER_URL, "javascript:alert(document.cookie)//")
        db.commit()
        book = make_book(member["headers"])

        assert link(client, book["id"], member["headers"]).json() == {"url": None}

    def test_a_resolver_stored_past_the_write_with_a_bare_hash_means_no_link(
        self, client, member, make_book, db
    ):
        """Its link would carry the whole ContextObject in a fragment the resolver never receives."""
        settings_store.set_value(db, SettingKey.LINK_RESOLVER_URL, f"{RESOLVER}#")
        db.commit()
        book = make_book(member["headers"])

        assert link(client, book["id"], member["headers"]).json() == {"url": None}

    def test_a_book_the_caller_cannot_see_is_404(self, client, member, other_user, make_book, a_resolver):
        book = make_book(other_user["headers"], isbn=ISBN, is_private=True)

        assert link(client, book["id"], member["headers"]).status_code == 404

    def test_another_member_s_shared_book_has_its_link(
        self, client, member, other_user, make_book, a_resolver
    ):
        book = make_book(other_user["headers"], title="Shared Shelf")

        url = link(client, book["id"], member["headers"]).json()["url"]

        assert keys(url)["rft.btitle"] == ["Shared Shelf"]

    def test_a_title_holding_query_characters_stays_one_value(self, client, member, make_book, a_resolver):
        book = make_book(member["headers"], title="Salt & Pepper #2 = rft.isbn")

        url = link(client, book["id"], member["headers"]).json()["url"]

        sent = keys(url)
        assert sent["rft.btitle"] == ["Salt & Pepper #2 = rft.isbn"]
        assert "rft.isbn" not in sent
        assert "#" not in url
