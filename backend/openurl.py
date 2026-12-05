"""OpenURL 1.0 links out to a library's link resolver, in the KEV form of Z39.88-2004.

A member's book page offers "find it at my library": the admin's resolver base
address with a ContextObject naming the book appended, from its ISBN, its DOI
and its title. **Only what the page already shows goes into the link**, and
nothing leaves this server: the member's browser follows it, or does not.

**The base address is refused at the setting's write and checked again where it
is read** (`settings_store.link_resolver_url`): a restore or a hand edit can
store a `javascript:` address without the write, and a link built on one runs
script in the member's session.
"""

from typing import Final
from urllib.parse import SplitResult, quote, urlencode, urlsplit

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
