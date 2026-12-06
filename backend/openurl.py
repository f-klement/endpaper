"""OpenURL 1.0 in the KEV form of Z39.88-2004: links out to a library's link
resolver, and the referent of a link in, read off its query.

A member's book page offers "find it at my library": the admin's resolver base
address with a ContextObject naming the book appended, from its ISBN, its DOI
and its title. **Only what the page already shows goes into the link**, and
nothing leaves this server: the member's browser follows it, or does not.

**The base address is refused at the setting's write and checked again where it
is read** (`settings_store.link_resolver_url`): a restore or a hand edit can
store a `javascript:` address without the write, and a link built on one runs
script in the member's session.

**A link in names a book by its ISBN, its DOI and its title**, in the OpenURL
1.0 keys and the 0.1 spellings (`_READERS`), and `referent` reads those and
nothing else. Which record they reach is `routers.public`'s, behind the
published catalogue's gate.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Final
from urllib.parse import SplitResult, quote, urlencode, urlsplit

from models import BOOK_IDENTIFIER_MAX, SUBTITLE_MAX, TITLE_MAX

#: The longest base address the setting stores. Resolver addresses run to a
#: host, a path and perhaps a fixed query naming the institution.
RESOLVER_BASE_MAX: Final = 300

#: The only schemes a resolver address may have. Anything else, `javascript:`
#: and `data:` above all, is script or content rather than a place to go.
_SCHEMES: Final = frozenset({"http", "https"})

#: The version of the standard, sent as both `url_ver` and `ctx_ver`.
_Z3988: Final = "Z39.88-2004"

#: The book metadata format, the one KEV format this link speaks.
_BOOK_FORMAT: Final = "info:ofi/fmt:kev:mtx:book"


def is_resolver_base(address: str) -> bool:
    """Whether `address` may be a link resolver's base address.

    An http or https address with a host, and nothing a link should not carry:
    no fragment, which would swallow the ContextObject appended after it, no
    credentials, which every member reading the page would see, and no white
    space or control character. A query is allowed, since a resolver often
    takes a fixed one naming the institution, and the ContextObject joins it.
    """
    parts = _split(address)
    return parts is not None and parts.scheme in _SCHEMES and _hides_nothing(parts, address)


def _split(address: str) -> SplitResult | None:
    """`address` split, or None where it cannot be parsed or names no host."""
    try:
        parts = urlsplit(address)
        hostname = parts.hostname
    except ValueError:
        return None
    return parts if hostname else None


def _hides_nothing(parts: SplitResult, address: str) -> bool:
    """No fragment, no credentials, no white space and no control character.

    `is_resolver_base` says why. **The fragment is any `#` at all, not
    `parts.fragment`**: a bare trailing `#` splits to an empty fragment, yet the
    ContextObject appended after it is still one the browser never sends. A
    control character is refused as well because `urlsplit` strips a leading one
    before it reads the scheme, as a browser does.
    """
    return (
        "#" not in address
        and parts.username is None
        and parts.password is None
        and all(character.isprintable() and not character.isspace() for character in address)
    )


def library_link(base: str, *, title: str, isbn: str | None = None, doi: str | None = None) -> str:
    """The resolver link for a book, every value percent encoded.

    `rft.isbn` and `rft_id=info:doi/` only where the book has them; the title
    always, since a resolver can search on it alone. **Every value is encoded
    with nothing kept safe**, so a title holding `&`, `=` or `#` stays one value
    rather than becoming a key of its own.
    """
    pairs = [
        ("url_ver", _Z3988),
        ("ctx_ver", _Z3988),
        ("rft_val_fmt", _BOOK_FORMAT),
        ("rft.genre", "book"),
        ("rft.btitle", title),
        *_identifier_pairs(isbn, doi),
    ]
    query = urlencode(pairs, quote_via=quote, safe="")
    return f"{base}{_joiner(base)}{query}"


def _identifier_pairs(isbn: str | None, doi: str | None) -> list[tuple[str, str]]:
    """The ISBN and DOI keys, each only where the book has the value."""
    pairs: list[tuple[str, str]] = []
    if isbn:
        pairs.append(("rft.isbn", isbn))
    if doi:
        pairs.append(("rft_id", f"info:doi/{doi}"))
    return pairs


def _joiner(base: str) -> str:
    """What joins the ContextObject to `base`: `?`, or `&` after a query of its own."""
    if "?" not in base:
        return "?"
    return "" if base.endswith(("?", "&")) else "&"


#: The namespaces an identifier is read in, each matched case aside: a DOI and
#: an ISBN in an OpenURL 1.0 `rft_id`, and a DOI in an OpenURL 0.1 `id`.
_DOI_ID: Final = "info:doi/"
_ISBN_URN: Final = "urn:isbn:"
_DOI_0_1: Final = "doi:"

#: The longest value each key is read at. **A longer one is not read at all**,
#: rather than cut: it cannot name a stored book, since no stored title, DOI or
#: ISBN is that long, and a cut one could name another. An ISBN written with
#: hyphens or spaces runs to seventeen characters. A title may arrive as the
#: stored title and subtitle joined by a colon, spaced either way.
_ISBN_READ_MAX: Final = 32
_TITLE_READ_MAX: Final = TITLE_MAX + len(" : ") + SUBTITLE_MAX


@dataclass(frozen=True)
class Referent:
    """The book a link in names, as the link wrote each value, or None for a key
    it did not carry. Nothing here is checked beyond its length: the ISBN and
    the DOI are parsed by whoever matches them."""

    isbn: str | None = None
    doi: str | None = None
    title: str | None = None


#: A key's value read as the `Referent` field it names, or None where it names
#: nothing this reads.
type _Named = tuple[str, str] | None


def referent(pairs: Iterable[tuple[str, str]]) -> Referent:
    """The referent of a KEV query, from its decoded `(key, value)` pairs.

    The OpenURL 1.0 keys and the 0.1 spellings many sources still send, each
    within its bound (`_READERS`). The first value naming a field decides it. A
    link may carry several `rft_id`, one per namespace, so every one is read.
    """
    found: dict[str, str] = {}
    for key, value in pairs:
        reader = _READERS.get(key)
        named = reader(value) if reader is not None else None
        if named is not None:
            found.setdefault(*named)
    return Referent(**found)


def _named(field: str, value: str | None) -> _Named:
    """`(field, value)`, or None where there is no value."""
    return None if value is None else (field, value)


def _within(value: str, bound: int) -> str | None:
    """`value`, or None where it is empty or longer than `bound`."""
    return value if 0 < len(value) <= bound else None


def _isbn(value: str) -> _Named:
    return _named("isbn", _within(value, _ISBN_READ_MAX))


def _title(value: str) -> _Named:
    return _named("title", _within(value.strip(), _TITLE_READ_MAX))


def _prefixed(value: str, prefix: str, field: str, bound: int) -> _Named:
    """What follows `prefix`, case aside, as `field`, or None for another prefix.
    Only the prefix's length is lowered, so a long value costs nothing."""
    if value[: len(prefix)].lower() != prefix:
        return None
    return _named(field, _within(value[len(prefix) :], bound))


def _identifier(value: str) -> _Named:
    """An `rft_id`: a DOI or an ISBN, or None for any other namespace."""
    return _prefixed(value, _DOI_ID, "doi", BOOK_IDENTIFIER_MAX) or _prefixed(
        value, _ISBN_URN, "isbn", _ISBN_READ_MAX
    )


def _doi_0_1(value: str) -> _Named:
    """An OpenURL 0.1 `id`: a DOI, or None for any other namespace."""
    return _prefixed(value, _DOI_0_1, "doi", BOOK_IDENTIFIER_MAX)


#: Every key a link in is read by, 1.0 and 0.1 alike. `rft.title` is the
#: journal format's title, which some sources send for a book too.
_READERS: Final[dict[str, Callable[[str], _Named]]] = {
    "rft.isbn": _isbn,
    "isbn": _isbn,
    "rft.btitle": _title,
    "rft.title": _title,
    "title": _title,
    "rft_id": _identifier,
    "id": _doi_0_1,
}
