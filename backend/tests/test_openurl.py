"""OpenURL 1.0 links out to a link resolver: which base addresses are admitted
and how the KEV ContextObject is built and encoded."""

from urllib.parse import parse_qs, urlsplit

import pytest

from openurl import Referent, is_resolver_base, library_link, referent

BASE = "https://resolver.library.invalid/openurl"


def sent(url: str) -> dict[str, list[str]]:
    return parse_qs(urlsplit(url).query, keep_blank_values=True)


class TestTheResolverBase:
    @pytest.mark.parametrize(
        "address",
        [
            "https://resolver.library.invalid/openurl",
            "http://resolver.library.invalid/sfx_local",
            "https://resolver.library.invalid/openurl?institution=main",
        ],
    )
    def test_an_http_or_https_address_is_admitted(self, address):
        assert is_resolver_base(address)

    @pytest.mark.parametrize(
        "address",
        [
            "javascript:alert(1)",
            "JavaScript://resolver.library.invalid/%0aalert(1)",
            "data:text/html,<script>alert(1)</script>",
            "vbscript:msgbox(1)",
            "ftp://resolver.library.invalid/openurl",
            "//resolver.library.invalid/openurl",
            "resolver.library.invalid/openurl",
        ],
    )
    def test_an_address_of_any_other_scheme_is_refused(self, address):
        assert not is_resolver_base(address)

    def test_an_address_with_credentials_is_refused(self):
        assert not is_resolver_base("https://desk:secret@resolver.library.invalid/openurl")

    @pytest.mark.parametrize("address", [f"{BASE}#top", f"{BASE}#", f"{BASE}?#"])
    def test_an_address_with_a_fragment_is_refused(self, address):
        """A bare `#` too: its fragment parses as empty, yet still swallows the link."""
        assert not is_resolver_base(address)

    def test_an_address_holding_white_space_is_refused(self):
        assert not is_resolver_base("https://resolver.library.invalid/open url")

    def test_an_address_holding_a_control_character_is_refused(self):
        assert not is_resolver_base("\x01https://resolver.library.invalid/openurl")

    def test_an_address_with_no_host_is_refused(self):
        assert not is_resolver_base("https:///openurl")

    def test_an_address_python_cannot_parse_is_refused(self):
        assert not is_resolver_base("https://[resolver.library.invalid/openurl")


class TestTheLink:
    def test_the_link_names_the_standard_and_the_book_format(self):
        keys = sent(library_link(BASE, title="Dune"))

        assert keys["url_ver"] == ["Z39.88-2004"]
        assert keys["ctx_ver"] == ["Z39.88-2004"]
        assert keys["rft_val_fmt"] == ["info:ofi/fmt:kev:mtx:book"]
        assert keys["rft.btitle"] == ["Dune"]

    def test_the_isbn_and_the_doi_are_sent_as_the_standard_names_them(self):
        keys = sent(library_link(BASE, title="Dune", isbn="9780441013593", doi="10.1000/xyz"))

        assert keys["rft.isbn"] == ["9780441013593"]
        assert keys["rft_id"] == ["info:doi/10.1000/xyz"]

    def test_a_book_with_no_isbn_or_doi_sends_neither_key(self):
        keys = sent(library_link(BASE, title="Dune"))

        assert "rft.isbn" not in keys
        assert "rft_id" not in keys

    def test_every_reserved_character_in_a_value_is_percent_encoded(self):
        url = library_link(BASE, title="A&B=C#D/E?F G+H", doi="10.1000/a&b")

        query = urlsplit(url).query
        assert "rft.btitle=A%26B%3DC%23D%2FE%3FF%20G%2BH" in query.split("&")
        assert "rft_id=info%3Adoi%2F10.1000%2Fa%26b" in query.split("&")

    def test_the_link_starts_a_query_on_a_base_with_none(self):
        assert library_link(BASE, title="Dune").startswith(f"{BASE}?url_ver=")

    def test_the_link_joins_a_query_the_base_carries(self):
        url = library_link(f"{BASE}?institution=main", title="Dune")

        assert url.startswith(f"{BASE}?institution=main&url_ver=")
        assert sent(url)["institution"] == ["main"]

    def test_the_link_adds_no_separator_after_a_base_ending_in_one(self):
        assert library_link(f"{BASE}?", title="Dune").startswith(f"{BASE}?url_ver=")


class TestTheReferentOfALinkIn:
    def test_the_isbn_doi_and_title_are_read(self):
        pairs = [
            ("rft.isbn", "978-1-78374-238-7"),
            ("rft_id", "info:doi/10.11647/OBP.0095"),
            ("rft.btitle", " Dune "),
        ]
        assert referent(pairs) == Referent(isbn="978-1-78374-238-7", doi="10.11647/OBP.0095", title="Dune")

    def test_a_doi_is_found_among_several_identifiers(self):
        pairs = [("rft_id", "info:oclcnum/12345"), ("rft_id", "INFO:DOI/10.1/x")]
        assert referent(pairs).doi == "10.1/x"

    def test_the_first_of_a_repeated_key_is_read(self):
        assert referent([("rft.btitle", "First"), ("rft.btitle", "Second")]).title == "First"

    @pytest.mark.parametrize(
        ("pair", "read"),
        [
            (("isbn", "978-1-78374-238-7"), Referent(isbn="978-1-78374-238-7")),
            (("rft_id", "urn:ISBN:9781783742387"), Referent(isbn="9781783742387")),
            (("rft.title", "Dune"), Referent(title="Dune")),
            (("title", "Dune"), Referent(title="Dune")),
            (("id", "DOI:10.1/x"), Referent(doi="10.1/x")),
        ],
        ids=["0.1 isbn", "isbn urn", "rft.title", "0.1 title", "0.1 doi"],
    )
    def test_the_other_spellings_of_each_key_are_read(self, pair, read):
        assert referent([pair]) == read

    def test_the_first_spelling_naming_a_field_decides_it(self):
        assert referent([("title", "First"), ("rft.btitle", "Second")]).title == "First"

    @pytest.mark.parametrize(
        "pair",
        [
            ("rft.isbn", "9" * 33),
            ("isbn", "9" * 33),
            ("rft_id", "urn:isbn:" + "9" * 33),
            ("rft_id", "info:doi/10.1/" + "x" * 60),
            ("id", "doi:10.1/" + "x" * 60),
            ("rft.btitle", "x" * 1004),
            ("title", "x" * 1004),
        ],
        ids=["isbn", "0.1 isbn", "isbn urn", "doi", "0.1 doi", "title", "0.1 title"],
    )
    def test_a_value_past_its_bound_is_not_read(self, pair):
        assert referent([pair]) == Referent()

    def test_a_title_and_subtitle_each_at_their_longest_are_read(self):
        joined = f"{'x' * 500} : {'y' * 500}"
        assert referent([("rft.btitle", joined)]).title == joined

    @pytest.mark.parametrize(
        "pair",
        [("rft.atitle", "Dune"), ("id", "pmid:12345"), ("rft_id", "info:oclcnum/12345")],
        ids=["article title", "0.1 pmid", "oclc number"],
    )
    def test_a_key_or_namespace_outside_those_read_is_not_read(self, pair):
        assert referent([pair]) == Referent()
