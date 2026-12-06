"""An OpenURL link in: `GET /openurl` sends a reader to a published record.

`test_openurl.py` holds how the referent is read off the query; these hold what
the route adds: the catalogue's gate, the public shelf, which key decides, and
that nothing the request carried reaches the `Location` header.
"""

from urllib.parse import parse_qs, urlsplit

import pytest

from enums import BookIdentifierScheme
from models import Book, BookIdentifier
from routers.public import OPENURL_PATH, PUBLIC_PAGE_PREFIX
from tests.routers.test_public import _copy, _publish

ISBN = "9781783742387"
ISBN_10 = "1783742380"
DOI = "10.11647/obp.0095"


def _book(db, admin, title: str, **columns) -> int:
    book = Book(title=title, added_by_user_id=admin["user"]["id"], **columns)
    db.add(book)
    db.commit()
    return book.id


def _with_doi(db, book_id: int, doi: str = DOI) -> None:
    instance_id = db.get(Book, book_id).instance_id
    db.add(BookIdentifier(instance_id=instance_id, scheme=BookIdentifierScheme.DOI, value=doi))
    db.commit()


def _resolve(client, **params: str):
    named = {key.replace("__", "."): value for key, value in params.items()}
    return client.get(OPENURL_PATH, params=named, follow_redirects=False)


def _search(response) -> str:
    """The search a redirect to the catalogue's search page runs."""
    location = urlsplit(response.headers["location"])
    assert location.path == PUBLIC_PAGE_PREFIX
    return parse_qs(location.query)["q"][0]


class TestALinkInReachesOneRecord:
    def test_an_isbn_redirects_to_its_record(self, client, db, admin):
        _publish(db)
        book = _book(db, admin, "Open Book", isbn=ISBN)
        response = _resolve(client, rft__isbn=ISBN)
        assert (response.status_code, response.headers["location"]) == (303, f"{PUBLIC_PAGE_PREFIX}/{book}")

    def test_an_isbn_10_finds_the_record_stored_as_isbn_13(self, client, db, admin):
        _publish(db)
        book = _book(db, admin, "Open Book", isbn=ISBN)
        assert _resolve(client, rft__isbn=ISBN_10).headers["location"] == f"{PUBLIC_PAGE_PREFIX}/{book}"

    def test_a_doi_in_any_case_redirects_to_the_record_carrying_it(self, client, db, admin):
        _publish(db)
        book = _book(db, admin, "Open Book")
        _with_doi(db, book)
        response = _resolve(client, rft_id=f"info:doi/{DOI.upper()}")
        assert response.headers["location"] == f"{PUBLIC_PAGE_PREFIX}/{book}"

    def test_a_title_matches_its_record_whatever_the_case(self, client, db, admin):
        _publish(db)
        book = _book(db, admin, "Open Book")
        assert _resolve(client, rft__btitle="open BOOK").headers["location"] == f"{PUBLIC_PAGE_PREFIX}/{book}"

    def test_a_title_holding_a_wildcard_matches_only_itself(self, client, db, admin):
        _publish(db)
        _book(db, admin, "100 Poems")
        assert _resolve(client, rft__btitle="100%").status_code == 404

    @pytest.mark.parametrize(
        "asked", ["Open Book: A Subtitle", "open book : a SUBTITLE", "Open Book:A Subtitle"]
    )
    def test_a_title_and_subtitle_joined_by_a_colon_find_the_two_apart(self, client, db, admin, asked):
        _publish(db)
        book = _book(db, admin, "Open Book", subtitle="A Subtitle")
        assert _resolve(client, rft__btitle=asked).headers["location"] == f"{PUBLIC_PAGE_PREFIX}/{book}"

    def test_a_title_stored_with_its_colon_matches_whole(self, client, db, admin):
        _publish(db)
        book = _book(db, admin, "Open Book: A Subtitle")
        response = _resolve(client, rft__btitle="open book: a subtitle")
        assert response.headers["location"] == f"{PUBLIC_PAGE_PREFIX}/{book}"

    @pytest.mark.parametrize(
        "asked", ["Open Book: A Subtitl", "Open Book: %", "Open Book: A Subtitle, Revised"]
    )
    def test_a_subtitle_differing_from_the_stored_one_is_not_found(self, client, db, admin, asked):
        _publish(db)
        _book(db, admin, "Open Book", subtitle="A Subtitle")
        assert _resolve(client, rft__btitle=asked).status_code == 404

    def test_two_copies_of_one_title_are_one_record(self, client, db, admin):
        _publish(db)
        book = _book(db, admin, "Open Book", isbn=ISBN)
        _copy(db, admin, book)
        assert _resolve(client, rft__isbn=ISBN).headers["location"] == f"{PUBLIC_PAGE_PREFIX}/{book}"

    def test_the_doi_decides_over_a_title_naming_another_record(self, client, db, admin):
        _publish(db)
        by_doi = _book(db, admin, "Open Book")
        _with_doi(db, by_doi)
        _book(db, admin, "Another Book")
        response = _resolve(client, rft_id=f"info:doi/{DOI}", rft__btitle="Another Book")
        assert response.headers["location"] == f"{PUBLIC_PAGE_PREFIX}/{by_doi}"

    def test_a_key_naming_nothing_gives_way_to_the_next(self, client, db, admin):
        _publish(db)
        book = _book(db, admin, "Open Book")
        response = _resolve(client, rft__isbn=ISBN, rft__btitle="Open Book")
        assert response.headers["location"] == f"{PUBLIC_PAGE_PREFIX}/{book}"


class TestSeveralTitlesReachTheSearchPage:
    def test_two_titles_sharing_an_isbn_search_by_the_canonical_isbn(self, client, db, admin):
        _publish(db)
        _book(db, admin, "Volume One", isbn=ISBN)
        _book(db, admin, "Volume Two", isbn=ISBN)
        response = _resolve(client, rft__isbn="978-1-78374-238-7")
        assert (response.status_code, _search(response)) == (303, ISBN)

    def test_a_title_search_carries_the_stored_title_not_the_one_asked(self, client, db, admin):
        _publish(db)
        _book(db, admin, "Dune")
        _book(db, admin, "DUNE")
        assert _search(_resolve(client, rft__btitle="dune")) in {"Dune", "DUNE"}


class TestOnlyThePublicShelfAnswers:
    def test_a_private_book_is_not_found(self, client, db, member):
        _publish(db)
        _book(db, member, "Private Book", isbn=ISBN, is_private=True)
        assert _resolve(client, rft__isbn=ISBN).status_code == 404

    def test_a_private_copy_beside_a_public_title_does_not_make_it_several(self, client, db, admin, member):
        _publish(db)
        public = _book(db, admin, "Open Book", isbn=ISBN)
        _book(db, member, "Private Book", isbn=ISBN, is_private=True)
        assert _resolve(client, rft__isbn=ISBN).headers["location"] == f"{PUBLIC_PAGE_PREFIX}/{public}"

    @pytest.mark.parametrize(
        "switches", [{"published": False}, {"mode": False}], ids=["unpublished", "not a library"]
    )
    def test_an_unpublished_catalogue_is_not_found(self, client, db, admin, switches):
        _publish(db, **switches)
        _book(db, admin, "Open Book", isbn=ISBN)
        assert _resolve(client, rft__isbn=ISBN).status_code == 404

    def test_a_link_naming_no_book_is_not_found(self, client, db, admin):
        _publish(db)
        _book(db, admin, "Open Book", isbn=ISBN)
        assert _resolve(client, rft__btitle="Closed Book").status_code == 404
