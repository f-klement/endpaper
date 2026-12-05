"""OpenURL 1.0 links out to a link resolver: which base addresses are admitted
and how the KEV ContextObject is built and encoded."""

from urllib.parse import parse_qs, urlsplit

import pytest

from openurl import is_resolver_base, library_link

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
