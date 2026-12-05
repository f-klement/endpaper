"""Tests for backend/covers.py.

The catalogues this app reads are bibliographic: the DNB and K10plus return
MARC and Dublin Core with no image in them, so a cover has always been a guess
at a URL on a separate service. Measured across ten ISBNs, a URL was offered
for 10 and only 8 resolved to an image; the other two were stored anyway, so
those books showed a broken cover for good.

The behaviour worth pinning hardest is the three-way answer. A 404 means the
service has no cover and the next candidate is worth trying. A 503 means
nothing is known, and Open Library really did return one twice in a row for a
book it very likely has, so discarding a cover on that would lose it to a blip.
"""

import ast
import asyncio
import gzip
import logging
from pathlib import Path
from time import monotonic
from typing import Final
from urllib.parse import urlsplit

import httpx
import pytest
import respx

import cover_store
import covers
import deadline
import fetch
from tests.bindings import SourceNames
from tests.conftest import REAL_RESOLVE_AND_STORE
from tests.corpus import BACKEND, application_modules
from tests.helpers import (
    AT_ANY_COVER_HOST,
    AT_DNB_COVERS,
    AT_GOOGLE_BOOKS_COVERS,
    AT_OPEN_LIBRARY_COVERS,
    JPEG_BYTES,
    NOT_AN_IMAGE,
    PNG_BYTES,
    VirtualClock,
    logged_values,
    rendered_records,
)

TREE_GUARDS = {
    "TestNoOtherModuleBuildsACoverUrl": ("application_modules",),
    "TestNoOtherModuleDecidesWhetherACoverIsLocal": ("application_modules",),
}

#: The two image services as a member, a candidate builder or a `Location`
#: spells them. Assertions about what this module *produces* use these.
OPEN_LIBRARY = "https://covers.openlibrary.org/"
DNB = "https://portal.dnb.de/opac/mvb/cover"

#: The same two as they are **addressed**, which is what a route has to match.
#: `covers._client` pins the address and respx matches below that transport:
#: `tests/helpers.AT_OPEN_LIBRARY_COVERS` has the whole reason, and the resolver
#: that makes it so is installed for every test by `tests/conftest.py`.
AT_OPEN_LIBRARY = AT_OPEN_LIBRARY_COVERS
AT_DNB = AT_DNB_COVERS

GERMAN = "9783423280150"
ENGLISH = "9780441013593"


def image(status: int = 200) -> httpx.Response:
    return httpx.Response(
        status, content=b"\xff\xd8\xff\xe0jpegbytes", headers={"content-type": "image/jpeg"}
    )


class TestOrder:
    def test_a_german_isbn_asks_the_dnb_first(self):
        """The book trade's own service is the one that has them."""
        assert covers.candidates(GERMAN)[0].startswith(DNB)

    def test_anything_else_asks_open_library_first(self):
        assert covers.candidates(ENGLISH)[0].startswith(OPEN_LIBRARY)

    def test_default_false_is_kept_on_the_open_library_url(self):
        """Without it every request answers with a grey placeholder image.

        A book with no cover then gets one that looks broken rather than no
        cover at all, and nothing downstream can tell the difference.
        """
        assert "default=false" in covers.open_library_url(ENGLISH)


class TestChecking:
    @pytest.mark.asyncio
    async def test_a_verified_cover_is_returned(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=image())
            assert await covers.resolve(ENGLISH) == covers.open_library_url(ENGLISH)

    @pytest.mark.asyncio
    async def test_a_404_moves_on_to_the_next_service(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=AT_DNB).mock(return_value=image())

            assert await covers.resolve(ENGLISH) == covers.dnb_url(ENGLISH)

    @pytest.mark.asyncio
    async def test_no_service_having_it_is_no_cover(self):
        """Better than a link that renders as a broken image for good."""
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__regex=r".*").mock(return_value=httpx.Response(404))
            assert await covers.resolve(ENGLISH) is None

    @pytest.mark.asyncio
    async def test_a_200_that_is_not_an_image_is_refused(self):
        """An error page served with the wrong status is the other failure."""
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__regex=r".*").mock(return_value=httpx.Response(200, text="<html>not found</html>"))
            assert await covers.resolve(ENGLISH) is None


class TestTransientFailures:
    """A 503 is not a 404, and treating it as one loses covers to a blip."""

    @pytest.mark.asyncio
    async def test_a_5xx_keeps_the_url_rather_than_discarding_it(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=httpx.Response(503))
            mock.get(url__startswith=AT_DNB).mock(return_value=httpx.Response(404))

            assert await covers.resolve(ENGLISH) == covers.open_library_url(ENGLISH)

    @pytest.mark.asyncio
    async def test_a_timeout_keeps_the_url_too(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(side_effect=httpx.ConnectTimeout("slow"))
            mock.get(url__startswith=AT_DNB).mock(return_value=httpx.Response(404))

            assert await covers.resolve(ENGLISH) == covers.open_library_url(ENGLISH)

    @pytest.mark.asyncio
    async def test_a_verified_cover_beats_an_unverifiable_one(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=httpx.Response(503))
            mock.get(url__startswith=AT_DNB).mock(return_value=image())

            assert await covers.resolve(ENGLISH) == covers.dnb_url(ENGLISH)


class TestASuppliedUrl:
    """A URL from a volume record is not a guess: it exists by construction."""

    SUPPLIED = "https://books.google.com/thumb.jpg"
    AT_SUPPLIED = f"{AT_GOOGLE_BOOKS_COVERS}thumb.jpg"

    @pytest.mark.asyncio
    async def test_it_is_tried_first_and_kept(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(self.AT_SUPPLIED).mock(return_value=image())
            mock.get(url__regex=r".*").mock(return_value=image())

            assert await covers.resolve(ENGLISH, self.SUPPLIED) == self.SUPPLIED

    @pytest.mark.asyncio
    async def test_a_dead_supplied_url_falls_through(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(self.AT_SUPPLIED).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=image())

            assert await covers.resolve(ENGLISH, self.SUPPLIED) == covers.open_library_url(ENGLISH)


class TestBadInput:
    @pytest.mark.asyncio
    async def test_a_string_that_is_not_an_isbn_costs_no_request(self):
        with respx.mock(assert_all_called=False) as mock:
            any_call = mock.get(url__regex=r".*").mock(return_value=image())
            assert await covers.resolve("not-an-isbn") is None
            assert not any_call.called

    @pytest.mark.asyncio
    async def test_a_supplied_url_survives_an_unparseable_isbn(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__regex=r".*").mock(return_value=image())
            assert await covers.resolve("nonsense", "https://x/y.jpg") == "https://x/y.jpg"


class TestHttpsUpgrade:
    """Google Books returns its thumbnails over plain http. On an https page
    that is mixed content: the browser blocks it whatever the CSP says, and the
    book gets a cover that is right in the database and invisible in the app.
    """

    def test_an_http_url_is_upgraded(self):
        assert covers.https_url("http://books.google.com/c.jpg") == "https://books.google.com/c.jpg"

    def test_the_scheme_is_matched_case_insensitively(self):
        # RFC 3986 says a scheme is case-insensitive, and the one-shot data
        # migration matches with SQLite's LIKE, which is too.
        assert covers.https_url("HTTP://books.google.com/c.jpg") == "https://books.google.com/c.jpg"

    def test_an_https_url_is_untouched(self):
        assert covers.https_url("https://x/y.jpg") == "https://x/y.jpg"

    def test_a_local_cover_is_untouched(self):
        # An uploaded cover is a relative path with no scheme at all.
        assert covers.https_url("/covers/1.jpg") == "/covers/1.jpg"

    def test_no_cover_stays_no_cover(self):
        assert covers.https_url(None) is None

    def test_only_the_scheme_changes(self):
        # A naive replace would also rewrite a query parameter that happens to
        # carry a URL of its own.
        assert covers.https_url("http://x/y?src=http://z") == "https://x/y?src=http://z"


#: Every URL this module can build, for the two tests that check the host list
#: is complete. Listed here rather than derived, because a builder added
#: without a line here is exactly the omission both tests exist to catch.
def every_buildable_url() -> list[str]:
    return [
        *covers.candidates(GERMAN),
        *covers.candidates(ENGLISH),
        covers.open_library_id_url(1234),
    ]


class TestWhatMayReachAnImageTag:
    """`cover_url` is free text that ends up in an `<img src>`.

    None of these is exploitable as the app stands: `javascript:` is inert in
    an image tag, an SVG rendered through one cannot run script, and `//host`
    is refused because `img-src` lists no bare-host wildcard. All three become
    exploitable the day `img-src` gains a wildcard or a cover is rendered
    somewhere other than an image tag, and none of that is a thing to have to
    remember.
    """

    def test_a_remote_cover_over_tls_is_fine(self):
        assert covers.is_renderable("https://covers.openlibrary.org/b/isbn/1-L.jpg")

    def test_one_of_our_own_uploads_is_fine(self):
        assert covers.is_renderable("/covers/1.jpg")

    def test_a_script_url_is_not(self):
        assert not covers.is_renderable("javascript:alert(1)")

    def test_a_data_url_is_not(self):
        assert not covers.is_renderable("data:image/svg+xml,<svg/>")

    def test_a_scheme_relative_url_is_not(self):
        assert not covers.is_renderable("//evil.invalid/x.jpg")

    def test_some_other_path_on_our_origin_is_not(self):
        # /covers/ is the only directory this app serves images from.
        assert not covers.is_renderable("/api/books/export")

    def test_a_traversal_out_of_that_directory_is_not(self):
        """The prefix is not the invariant; staying inside the directory is.

        Nothing stored here reaches the filesystem, because `routers/covers.py`
        rebuilds the path from the parsed int id and a letters-only extension.
        So this is not a traversal hole, it is the test above meaning what it
        says.
        """
        assert not covers.is_renderable("/covers/../api/books/export")
        assert not covers.is_renderable("/covers/../../etc/passwd")

    def test_plain_http_is_not(self):
        # Reached only if `https_url` was skipped, which is the point of
        # checking after the upgrade rather than instead of it.
        assert not covers.is_renderable("http://books.google.com/c.jpg")


class TestStorable:
    """The two rules as one, which is how every writer of the column reaches
    them. They were three copies, and two of the three repaired the upgrade
    half of a bug while leaving the acceptance half open.
    """

    def test_it_upgrades_before_it_judges(self):
        # The other order would refuse every http cover rather than fix it.
        assert covers.storable("http://books.google.com/c.jpg") == "https://books.google.com/c.jpg"

    def test_it_keeps_a_cover_that_is_already_fine(self):
        assert covers.storable("https://x/y.jpg") == "https://x/y.jpg"

    def test_it_keeps_one_of_our_own_uploads(self):
        assert covers.storable("/covers/1.jpg") == "/covers/1.jpg"

    def test_no_cover_stays_no_cover(self):
        assert covers.storable(None) is None

    @pytest.mark.parametrize(
        "url",
        [
            "javascript:alert(1)",
            "data:image/svg+xml,<svg/>",
            "//evil.invalid/x.jpg",
            "/api/books/export",
            "/covers/../api/books/export",
        ],
    )
    def test_it_refuses_what_an_image_tag_should_not_load(self, url):
        assert covers.storable(url) is None


class TestTheHostList:
    """`COVER_HOSTS` is what the CSP is built from, so a builder here that is
    not represented there is a cover the browser will refuse to load. The
    matching assertion against the live policy is in tests/test_middleware.py.
    """

    def test_every_url_this_module_builds_has_a_listed_host(self):
        for url in every_buildable_url():
            assert any(url.startswith(f"{host}/") for host in covers.COVER_HOSTS), url

    def test_every_listed_host_is_https(self):
        # An http entry would put the CSP back in the business of permitting
        # mixed content, which the browser blocks anyway.
        assert all(host.startswith("https://") for host in covers.COVER_HOSTS)

    @pytest.mark.parametrize("entry", covers.COVER_HOSTS)
    def test_every_listed_entry_is_a_host_and_nothing_else(self, entry):
        """Two readers with two grammars, and the shape is what keeps them agreeing.

        `middleware.py` splices each entry verbatim into the CSP's `img-src`,
        where a path and a port are part of the source. `is_fetchable` compares
        `urlsplit(listed).hostname`, which **discards** both. So an entry
        carrying either means two different things, and the one it means to the
        fetch is the wider: the whole host on 443, against the one listed path.
        Wider at the fetch than at the render is the wrong direction for the
        tuple that closed the SSRF.

        **A round trip rather than a list of what an entry may not carry**, and
        the difference is not tidiness. The list was four arms and
        `https://books.google.com?` passed all four: `urlsplit` reads the `?` as
        an empty query, so path, query, fragment, port and userinfo are all
        clean, and the CSP still receives a source the fetch reader does not.
        Reconstructing from what the fetch reader actually reads leaves nothing
        to enumerate. The scheme is the test beside this one; this asserts that
        an entry is that scheme and a host and nothing else.

        **The character arm survives the round trip and is not redundant.**
        `urlsplit` keeps a space inside the netloc, so
        `https://books.google.com evil.test` reconstructs to itself and is two
        sources to the CSP and one impossible host to the fetch. A `;` is the
        sharper half: before any `/` it stays in the netloc too, and in the
        policy it ends `img-src` and starts a directive of the entry's choosing.
        """
        parsed = urlsplit(entry)

        assert entry == f"{parsed.scheme}://{parsed.hostname}", entry
        assert not any(c.isspace() or c == ";" for c in entry), entry


def _our_modules() -> list[Path]:
    """Every application module but `covers.py`, which is the one that may.

    **The one exemption is a path and not a basename**, which is what says
    `routers/covers.py` is read. Spelled `path.name`, this tree's two files
    called `covers.py` were both exempt, so the router that serves the store
    could hold an image host or the prefix and neither rule below would see
    it.
    """
    return [path for path in application_modules() if path.relative_to(BACKEND).as_posix() != "covers.py"]


class TestNoOtherModuleBuildsACoverUrl:
    """House rule: `covers.py` is the only module that knows an image host.

    It has to be, because the CSP is derived from `COVER_HOSTS` and nothing
    else. A cover URL written out somewhere else points at a host the policy
    may not list, and the browser then blocks the image with a 200 on the
    record, nothing in a log, and every test green. That is not hypothetical:
    `metadata.py` held six such literals, five of them `open_library_url()`
    copied verbatim, and it is how `portal.dnb.de` came to be missing from the
    policy in the first place.

    Walks the AST rather than grepping, so a URL split across an f-string is
    caught too.
    """

    def modules(self) -> list[Path]:
        """The walk, kept as a method because three tests below read it."""
        return _our_modules()

    @staticmethod
    def _literal_parts(node: ast.AST) -> list[str]:
        """Every string literal inside an expression, f-string pieces included."""
        return [
            child.value
            for child in ast.walk(node)
            if isinstance(child, ast.Constant) and isinstance(child.value, str)
        ]

    def _cover_url_expressions(self, tree: ast.AST) -> list[ast.expr]:
        """Every expression assigned to a `cover_url`, by either spelling."""
        found: list[ast.expr] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict):
                for key, value in zip(node.keys, node.values, strict=True):
                    if isinstance(key, ast.Constant) and key.value == "cover_url" and value is not None:
                        found.append(value)
            elif isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Attribute) and target.attr == "cover_url" for target in node.targets
            ):
                found.append(node.value)
        return found

    def test_no_module_writes_a_cover_url_literal(self):
        offenders: list[str] = []
        for path in self.modules():
            tree = ast.parse(path.read_text())
            for expression in self._cover_url_expressions(tree):
                if any(part.startswith("http") for part in self._literal_parts(expression)):
                    offenders.append(f"{path.name}:{expression.lineno}")

        assert offenders == [], (
            "these build a cover URL from a literal; call covers.py instead: " + ", ".join(offenders)
        )

    def test_no_module_mentions_an_image_host_at_all(self):
        """The class-level rule, asserted directly.

        The test above inspects expressions assigned to a `cover_url`, so one
        hop of indirection walks past it: move the same literal into a helper
        and call the helper from the dict, and it sees nothing. That is an
        ordinary extract-a-method refactor rather than a contrivance, which
        makes it exactly how the DNB bug would come back.

        This is the rule `covers.py` actually claims: no other module knows an
        image host. String constants only, so the comments in `middleware.py`
        that explain the policy are not offenders.
        """
        # Matched as `//host`, not as a bare substring. `archive.org` joined
        # COVER_HOSTS when Open Library's redirect chain was traced, and it is a
        # real domain that appears in third-party prose: sqlalchemy's Oracle
        # dialect links to it in a docstring, which turned this rule red in CI
        # against code that builds no URL at all. Requiring the scheme separator
        # keeps exactly what the rule is for, a module assembling a cover URL,
        # and cannot match a mention.
        hosts = ["//" + host.removeprefix("https://").removeprefix("*.") for host in covers.COVER_HOSTS]

        offenders: list[str] = []
        for path in self.modules():
            for node in ast.walk(ast.parse(path.read_text())):
                if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
                    continue
                for host in hosts:
                    if host in node.value:
                        offenders.append(f"{path.name}:{node.lineno} ({host})")

        assert offenders == [], "only covers.py may know an image host: " + ", ".join(offenders)

    def test_it_reads_the_backend_at_all(self):
        # A glob that matched nothing would make both tests above pass forever.
        assert len(self.modules()) > 20


class TestNoOtherModuleDecidesWhetherACoverIsLocal:
    """House rule: `covers.py` is the only module that answers this question.

    Three readers of `LOCAL_COVER_PREFIX` live there, and `covers.is_local` is
    the one every other module asks.

    "An uploaded cover outranks a remote one" is read by every automated writer,
    and `google_books.py` spelled it `(current_cover or "").startswith(
    "/covers/")` against the constant `covers.py` holds. A second spelling does
    not fail loudly: it answers correctly until the prefix moves, and from then
    on that writer overrules an upload the other one protects, with the stored
    row looking correct from either end.

    **`TestNoOtherModuleBuildsACoverUrl` does not reach this**, which is why
    there are two rules and not one arm on the first. That walk looks for a
    module **building** a cover URL out of a host literal; a module that only
    **classifies** one builds nothing and stays green.

    Two tests, because the constant and its value are two roads to the same
    duplicate: import the name and test it yourself, or write the prefix out
    again. An `import ... as` is caught by the first, which reads the imported
    name rather than the local one.

    **What this does not catch**, measured by the security seat against this
    class rather than guessed: a prefix **assembled** rather than written.
    `(book.cover_url or "").startswith("/cover" + "s/")` passes both tests, and
    so do `"".join(("/cover", "s/"))`, `f"/cover{'s'}/"` and a `getattr` naming
    the constant as a string, because `ast.parse` folds adjacent literals and
    nothing else. **An f-string is only a blind spot when the prefix is what it
    assembles**: `f"/covers/{name}"` carries the whole prefix as one constant
    and is caught, which is how `routers/settings.py` was found. A slice
    comparison, an `in` and a `removeprefix` are not blind spots either: each
    has to name the constant or spell the prefix as one literal, and an arm
    above sees it. The behavioural guard is
    `test_google_books.py::TestMergeInto::test_the_local_cover_rule_is_covers_own`,
    which catches any of them at the one writer it covers.
    """

    PREFIX_NAME: Final = "LOCAL_COVER_PREFIX"

    #: Where the literal stands for some reason other than deciding whether a
    #: cover is local, **and how many times in each**. A count and not a name:
    #: exempting the file admits the next occurrence in it silently, and the
    #: next occurrence is as likely as not to be the thing this rule exists to
    #: refuse. Keyed by path rather than basename, because this tree has two
    #: `settings.py`.
    #:
    #: `errors.API_PREFIXES` routes by path, so that a missing cover requested
    #: by an `<img>` answers JSON rather than a whole HTML error page. Not this
    #: rule's question, and the same string.
    #:
    #: **Two concepts sharing a spelling, rather than one derivable from the
    #: other**, and the tell is the other five members of that tuple: `/api/`,
    #: `/auth/`, `/openapi.json`, `/docs` and `/redoc` have no module to ask,
    #: and a path added to it next may have nothing to do with covers. The two
    #: do move together, but neither derives from the other: both follow the
    #: path the cover route is mounted at, which is a third fact and is spelled
    #: `"/covers"` at `routers/covers.py`'s `APIRouter(prefix=...)`. **That
    #: literal is invisible here because it has no trailing slash**, not
    #: because of where it lives: the walk above reads that file, so the whole
    #: prefix written out in it would be counted like anywhere else.
    ELSEWHERE_FOR_ANOTHER_REASON: Final[dict[str, int]] = {"errors.py": 1}

    @classmethod
    def _names_the_constant(cls, tree: ast.AST) -> list[int]:
        """Line numbers where an expression names the constant or means it.

        The import itself, which catches an `as` alias because it reads the
        imported name; the name and the `covers.` attribute, spelled out; and a
        read of a local `tests/bindings.py` says means `covers.LOCAL_COVER_PREFIX`,
        so the use of an alias or of a rebinding is reported at its own line too.
        """
        names = SourceNames(tree)
        meant = f"covers.{cls.PREFIX_NAME}"
        found: list[int] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                named = any(a.name == cls.PREFIX_NAME for a in node.names)
            elif isinstance(node, ast.Name):
                named = node.id == cls.PREFIX_NAME or (
                    isinstance(node.ctx, ast.Load) and meant in names.means(node)
                )
            elif isinstance(node, ast.Attribute):
                named = node.attr == cls.PREFIX_NAME
            else:
                continue
            if named:
                found.append(node.lineno)
        return found

    @pytest.mark.parametrize(
        "source",
        [
            "from covers import LOCAL_COVER_PREFIX",
            "from covers import LOCAL_COVER_PREFIX as p",
            "local = url.startswith(LOCAL_COVER_PREFIX)",
            "local = url.startswith(covers.LOCAL_COVER_PREFIX)",
        ],
    )
    def test_the_rule_reports_every_spelling_it_exists_for(self, source: str):
        """**The arm this class did not have**, and the one a mutation walked
        through: with the `Attribute` branch replaced by `named = False` the
        whole file stayed green, because a rule that reports nothing reports no
        offenders either. Four sources over three branches, the import twice
        because an `as` alias is a second way into it, so dropping any branch
        names a case here rather than passing quietly."""
        assert self._names_the_constant(ast.parse(source)) == [1]

    def test_an_alias_is_reported_where_it_is_used(self):
        source = "from covers import LOCAL_COVER_PREFIX as p\nlocal = url.startswith(p)"

        assert self._names_the_constant(ast.parse(source)) == [1, 2]

    @pytest.mark.parametrize(
        "source",
        ["local = covers.is_local(url)", "prefix = LOCAL_COVER_PREFIXES"],
    )
    def test_asking_covers_is_not_reported(self, source: str):
        assert self._names_the_constant(ast.parse(source)) == []

    def test_no_module_reads_the_constant(self):
        offenders = [
            f"{path.relative_to(BACKEND)}:{line}"
            for path in _our_modules()
            for line in self._names_the_constant(ast.parse(path.read_text()))
        ]

        assert offenders == [], (
            "only covers.py may read LOCAL_COVER_PREFIX; ask covers.is_local: " + ", ".join(offenders)
        )

    #: How many times `covers.py` itself may read the constant: the two
    #: classifiers, the one builder and `held_by`, which parses a held URL.
    #:
    #: **Recomputed rather than stated.** The class docstring above says four,
    #: and a sentence is what a fifth reader walks past: measured, `local_url`
    #: spelling the prefix itself instead of going through `stored_url` changes
    #: no answer anywhere and no test named it.
    READERS_INSIDE_COVERS: Final = 4

    def test_covers_itself_reads_it_four_times(self):
        source = (BACKEND / "covers.py").read_text()
        loads = [
            node.lineno
            for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Name) and node.id == self.PREFIX_NAME and isinstance(node.ctx, ast.Load)
        ]

        assert len(loads) == self.READERS_INSIDE_COVERS, loads

    def test_no_module_writes_the_prefix_out_again(self):
        found: dict[str, int] = {}
        for path in _our_modules():
            occurrences = sum(
                1
                for node in ast.walk(ast.parse(path.read_text()))
                if isinstance(node, ast.Constant) and node.value == covers.LOCAL_COVER_PREFIX
            )
            if occurrences:
                found[path.relative_to(BACKEND).as_posix()] = occurrences

        # One equality rather than a list of offenders, so that a new
        # occurrence inside an exempt file is as loud as a new file.
        assert found == self.ELSEWHERE_FOR_ANOTHER_REASON, (
            "this spells the local cover prefix rather than asking "
            "covers.is_local; the counts above say which files may"
        )


class TestOutcomesAreCounted:
    """Covers failed silently once: the only trace this module left was a
    WARNING for a URL it refused, so five different failures looked identical
    from outside. Every ending is counted now, and the counts are what a
    backfill reports."""

    async def test_a_verified_cover_counts_as_verified(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=image())
            await covers.resolve(ENGLISH)
        assert covers.outcome_counts()[covers.CoverOutcome.VERIFIED.value] == 1

    async def test_a_blip_counts_as_unverified(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=httpx.Response(503))
            mock.get(url__startswith=AT_DNB).mock(return_value=httpx.Response(503))
            await covers.resolve(ENGLISH)
        assert covers.outcome_counts()[covers.CoverOutcome.UNVERIFIED.value] == 1

    async def test_two_404s_count_as_no_candidate(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=AT_DNB).mock(return_value=httpx.Response(404))
            assert await covers.resolve(ENGLISH) is None
        assert covers.outcome_counts()[covers.CoverOutcome.NO_CANDIDATE.value] == 1


class _Raw(httpx.AsyncByteStream):
    """Bytes handed over exactly as given, whatever the headers claim.

    `httpx.Response(content=...)` decodes eagerly against `content-encoding`, so
    a response whose header **lies** cannot be built that way: it raises
    `DecodingError` in the test rather than in the code under test. A stream is
    not read at construction.
    """

    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    async def __aiter__(self):
        yield self._payload


class _AsyncTrickle(httpx.AsyncByteStream):
    """A body that arrives slowly and never idles long enough to time out.

    Every chunk arrives inside the client's own read timeout, so httpx is
    satisfied on every read and the connection stays open for as long as the
    sender wants. That is the shape a per operation timeout cannot see, and
    the only thing that stops it is the hop's wall clock bound.

    **`asyncio.sleep`, not `time.sleep`.** The cover walk is a coroutine, and
    a blocking sleep inside it holds the event loop, so the `asyncio.timeout`
    under test never gets to fire and the guard passes on a module that has
    none.

    **Finite, and the count is the guard's own bound rather than realism.** A
    body that genuinely never ends makes a run with the bound removed unbounded
    too: measured, deleting the `asyncio.timeout` from `covers._download` left a
    mutation run at 69 tests and climbing with nothing left to stop it, because
    that wrapper is now the only thing in that loop that watches a clock. Ending
    makes a missing bound a **red** assertion instead of a suite nobody can wait
    out.

    **Each caller picks `chunks`, and one default would break one of them.** The
    download guard wants the body to end soon after the bound would have cut, so
    six is enough. The check guard wants the first 512 bytes to be **far** away,
    because what it is watching for is `aiter_raw(512)` coming back, and at
    three bytes a chunk a short body hands the buffer its remainder at the end
    and answers True inside the budget anyway. 200 is 600 bytes.
    """

    CHUNK = b"\xff\xd8\xff"

    def __init__(self, *, interval: float, chunks: int) -> None:
        self._interval = interval
        self._chunks = chunks
        self.sent = 0

    async def __aiter__(self):
        for _ in range(self._chunks):
            await asyncio.sleep(self._interval)
            self.sent += 1
            yield self.CHUNK


async def _slow_redirect_to_the_dnb(request):
    """A 302 that spends most of a budget arriving, for the two hop guards.

    A redirect carries no body, so a hop cannot be made slow with a stream: the
    delay has to be in answering at all, which is what a `side_effect` is for.
    """
    await asyncio.sleep(0.8)
    return httpx.Response(302, headers={"location": DNB + "?isbn=x"})


async def _headers_after_three_seconds(request):
    """An image whose headers take three seconds, longer than any budget here.

    Every other stall in this file sends its headers inside the budget. Finite
    for `_AsyncTrickle`'s reason.
    """
    await asyncio.sleep(3.0)
    return image()


class _NeverAnswers(httpx.AsyncByteStream):
    """Headers, and then nothing for longer than any bound here.

    The shape a per read timeout **does** eventually catch in production, at the
    client's own figure rather than at the caller's budget. Under respx no
    client timeout applies, so without the hop bound the chunk lands at 30 and
    the verdict is True; a guard using it asserts on the instant as well, which
    catches a bound at the wrong figure. It is here because the trickle
    above cannot reach `_check`, which returns on the first chunk, so a guard on
    that function has to be about a chunk that never comes.
    """

    async def __aiter__(self):
        await asyncio.sleep(30)
        yield b"\xff\xd8\xff"


class TestDownloading:
    """A hotlinked cover depends on the image service, the URL not rotting, the
    pod's egress, every reader's browser and the CSP. Four of the five are
    outside this app, so the bytes are fetched once and served from here."""

    def test_it_returns_the_bytes(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=image())
            fetched = covers.download(covers.open_library_url(ENGLISH))
        assert fetched is not None
        assert fetched.startswith(b"\xff\xd8\xff")

    def test_a_200_that_is_not_an_image_is_refused(self):
        """Both services report "no cover" on a bad day with an error page and
        a 200, and the bytes are the only thing that says so."""
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(
                return_value=httpx.Response(200, content=NOT_AN_IMAGE)
            )
            assert covers.download(covers.open_library_url(ENGLISH)) is None

    def test_a_body_over_the_cap_is_refused(self):
        oversized = httpx.Response(
            200,
            content=b"\xff\xd8\xff" + b"\x00" * (covers.MAX_COVER_BYTES + 1),
            headers={"content-type": "image/jpeg"},
        )
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=oversized)
            assert covers.download(covers.open_library_url(ENGLISH)) is None

    def test_something_that_is_not_an_image_is_refused(self):
        """A 200 carrying an error page is how both services report a bad day."""
        page = httpx.Response(200, content=b"<html>no cover</html>", headers={"content-type": "text/html"})
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=page)
            assert covers.download(covers.open_library_url(ENGLISH)) is None

    def test_a_refused_connection_is_not_an_exception(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(side_effect=httpx.ConnectError("no route"))
            assert covers.download(covers.open_library_url(ENGLISH)) is None

    def test_compression_is_not_requested(self):
        """`iter_raw` alone would hand `sniff_image_extension` a gzip header.

        The pair is the fix. `iter_bytes` decoded a whole chunk before the cap
        could look at it, measured on httpx 0.28.1 at 67,108,864 bytes counted
        against an 8,192 byte limit; `iter_raw` never expands, and `identity`
        is what keeps the raw bytes and the image the same thing. It costs
        nothing: JPEG, PNG and WebP are already compressed.
        """
        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=image())
            covers.download(covers.open_library_url(ENGLISH))

        assert route.calls.last.request.headers["accept-encoding"] == "identity"

    def test_a_body_carrying_an_encoding_is_not_expanded_to_get_past_the_cap(self):
        """Raw bytes, so what the cap counts is what arrives.

        A 32 MiB image gzipped is a few KB on the wire. Counting the decoded
        stream would allocate all of it before comparing; counting raw lets it
        through as a few KB and then fails the magic byte sniff, which is a
        refusal that costs nothing.
        """
        payload = b"\xff\xd8\xff" + b"\x00" * (32 * 1024 * 1024)
        compressed = gzip.compress(payload)
        assert len(compressed) < covers.MAX_COVER_BYTES

        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(
                return_value=httpx.Response(
                    200,
                    content=compressed,
                    headers={
                        "content-type": "image/jpeg",
                        "content-encoding": "gzip",
                    },
                )
            )
            assert covers.download(covers.open_library_url(ENGLISH)) is None

    def test_a_body_labelled_gzip_is_refused_even_when_the_bytes_look_fine(self):
        """The braces to `identity`'s belt, and the case the sniff cannot catch.

        These bytes are a real JPEG, and the header says gzip. `iter_raw` does
        not decode, so without this check they sniff as `jpg` and are written to
        disk as the cover, having never been the thing the server claimed to
        send. Refusing on the header is what keeps "the raw bytes" and "the
        image" the same thing.
        """
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(
                return_value=httpx.Response(
                    200,
                    stream=_Raw(JPEG_BYTES),
                    headers={
                        "content-type": "image/jpeg",
                        "content-encoding": "gzip",
                    },
                )
            )
            assert covers.download(covers.open_library_url(ENGLISH)) is None

    def test_an_identity_encoding_header_is_what_was_asked_for(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(
                return_value=httpx.Response(
                    200,
                    content=JPEG_BYTES,
                    headers={
                        "content-type": "image/jpeg",
                        "content-encoding": "identity",
                    },
                )
            )
            fetched = covers.download(covers.open_library_url(ENGLISH))

        assert fetched is not None
        assert fetched.startswith(b"\xff\xd8\xff")

    def test_a_trickled_body_stops_at_the_budget(self, monkeypatch):
        """httpx's timeout is per read, so it does not bound a download at all.

        **The chunks arrive at 0.98x of the budget**, so the first is in and the
        second is in flight when the budget ends. A read that consults the clock
        only once a chunk has arrived takes the second and returns at 1.96;
        a hop with no budget reads all six inside `TIMEOUT_SECONDS` and returns
        the image. Only a cut mid read stops at 1.0 with one chunk sent.

        On `VirtualClock`, shared with `deadline` so the budget and the loop
        read one clock. `_download` rather than `download`, which is
        `asyncio.run` on the shipped loop.
        """
        clock = VirtualClock()
        monkeypatch.setattr(deadline, "time", clock)
        body = _AsyncTrickle(interval=0.98, chunks=6)
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(
                return_value=httpx.Response(200, stream=body, headers={"content-type": "image/jpeg"})
            )
            fetching = covers._download(covers.open_library_url(ENGLISH), deadline=deadline.in_(1.0))
            fetched = asyncio.run(fetching, loop_factory=clock.loop)

        assert fetched is None
        assert body.sent == 1
        assert clock.now == pytest.approx(1.0)


class TestStoring:
    def test_it_writes_the_file_and_returns_a_local_url(self, covers_dir):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=image())
            stored = covers.store(7, covers.open_library_url(ENGLISH))

        assert stored == "/covers/7.jpg"
        assert (covers_dir / "7.jpg").read_bytes().startswith(b"\xff\xd8\xff")
        assert covers.outcome_counts()[covers.CoverOutcome.DOWNLOADED.value] == 1

    def test_a_failed_download_stores_nothing_and_says_so(self, covers_dir):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            assert covers.store(7, covers.open_library_url(ENGLISH)) is None

        assert list(covers_dir.iterdir()) == []
        assert covers.outcome_counts()[covers.CoverOutcome.DOWNLOAD_FAILED.value] == 1

    def test_a_volume_that_refuses_the_write_stores_nothing_and_says_so(
        self, covers_dir, monkeypatch, caplog
    ):
        """The book is already saved, so a full disk costs its cover and not
        the add: counted as a failed download rather than raised."""

        def full(instance_id, data):
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(cover_store, "write", full)
        with caplog.at_level(logging.WARNING), respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=image())
            assert covers.store(7, covers.open_library_url(ENGLISH)) is None

        assert covers.outcome_counts()[covers.CoverOutcome.DOWNLOAD_FAILED.value] == 1
        assert "Could not write the cover for instance 7" in caplog.text

    def test_the_name_comes_from_the_bytes_not_the_url(self, covers_dir):
        """The URL is a third party's. `portal.dnb.de/opac/mvb/cover?isbn=` has
        no extension in it at all, and a `.jpg` in a path is not evidence.

        Asserted through the whole store path rather than off `download`, which
        hands the bytes on unnamed: `cover_store` is what names the file.
        """
        png = httpx.Response(200, content=PNG_BYTES, headers={"content-type": "image/jpeg"})
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=png)
            stored = covers.store(7, covers.open_library_url(ENGLISH))

        assert stored == "/covers/7.png"
        assert (covers_dir / "7.png").is_file()

    def test_a_cover_stored_in_another_format_waits_for_the_callers_commit(self, covers_dir):
        """The row naming the PNG has not changed yet, and may never: removing
        it here left that row naming a deleted file when the commit failed.
        `cover_store.settle` is where it goes."""
        (covers_dir / "7.png").write_bytes(PNG_BYTES)

        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=image())
            covers.store(7, covers.open_library_url(ENGLISH))

        assert (covers_dir / "7.png").exists()
        assert (covers_dir / "7.jpg").exists()


#: A cover URL as a member may supply one: the path and query are theirs, so
#: either may carry anything, a key included.
CARRYING_A_KEY = covers.open_library_url(ENGLISH) + "&key=s3cr3tv4lue"

#: The bare names a log line in `covers` writes, each cleared as holding no URL.
WRITTEN_BARE: Final = frozenset(
    {
        "isbn",
        "instance_id",
        "outcome",
        "reason",
        "encoding",
        "error",
        "response.status_code",
        "MAX_REDIRECTS",
        "MAX_COVER_BYTES",
    }
)


class TestTheLogNamesAHostNeverAUrl:
    def test_a_refused_download_writes_its_event_with_the_host_and_status(self):
        with rendered_records() as records, respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=httpx.Response(503))
            assert covers.download(CARRYING_A_KEY) is None

        (failed,) = [record for record in records if record["event"] == "cover_download.failed"]
        assert (failed["host"], failed["reason"], failed["status"]) == (
            "covers.openlibrary.org",
            "status",
            503,
        )
        assert "s3cr3tv4lue" not in str(records)
        assert ENGLISH not in failed["message"]

    def test_a_failure_whose_error_quotes_the_url_writes_only_the_error_type(self):
        quoting = httpx.ConnectError(f"could not reach {CARRYING_A_KEY}")
        with rendered_records() as records, respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(side_effect=quoting)
            assert covers.download(CARRYING_A_KEY) is None

        (failed,) = [record for record in records if record["event"] == "cover_download.failed"]
        assert (failed["reason"], failed["error_type"]) == ("error", "ConnectError")
        assert "s3cr3tv4lue" not in str(records)

    def test_a_stored_cover_names_its_host_and_instance(self, covers_dir):
        with rendered_records() as records, respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=image())
            assert covers.store(7, CARRYING_A_KEY) == "/covers/7.jpg"

        (stored,) = [record for record in records if record["event"] == "cover.stored"]
        assert (stored["host"], stored["instance_id"]) == ("covers.openlibrary.org", 7)
        assert "s3cr3tv4lue" not in str(records)

    def test_a_resolution_names_its_outcome_and_the_host_it_kept(self):
        with rendered_records() as records, respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=image())
            assert await_resolve(ENGLISH, CARRYING_A_KEY) == CARRYING_A_KEY

        (ended,) = [record for record in records if record["event"] == "cover_resolution.succeeded"]
        assert (ended["isbn"], ended["outcome"], ended["host"]) == (
            ENGLISH,
            "verified",
            "covers.openlibrary.org",
        )
        assert "s3cr3tv4lue" not in str(records)

    async def test_a_resolution_that_kept_no_cover_is_its_own_event(self):
        with rendered_records() as records, respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=AT_DNB).mock(return_value=httpx.Response(404))
            assert await covers.resolve(ENGLISH) is None

        (failed,) = [record for record in records if record["event"] == "cover_resolution.failed"]
        assert (failed["isbn"], failed["reason"]) == (ENGLISH, "no_candidate")

    def test_a_url_whose_path_reads_as_its_host_is_logged_as_unknown(self):
        """`urlsplit` ends the host only at a slash, so after a backslash the path is the host."""
        with rendered_records() as records, respx.mock():
            assert covers.download("https://covers.openlibrary.org\\PATHMARKER/x.jpg") is None

        (failed,) = [record for record in records if record["event"] == "cover_download.failed"]
        assert (failed["host"], failed["reason"]) == ("unknown", "unlisted")
        assert "PATHMARKER" not in str(records)

    @pytest.mark.parametrize("value", logged_values(covers), ids=lambda value: f"{value.site} {value.source}")
    def test_a_log_line_writes_a_url_only_through_its_host(self, value):
        """A URL passed raw is a bare name, so every bare name a line writes is one cleared
        as holding no URL. A computed value passes, `logs.host(hop)` as `str(hop)` would."""
        assert not value.bare or value.source in WRITTEN_BARE

    def test_every_name_cleared_for_the_log_is_one_a_line_writes(self):
        """Anti vacuity: the scan reaches the lines, and the clearance holds nothing stale."""
        assert {value.source for value in logged_values(covers) if value.bare} == WRITTEN_BARE


class TestWhatIsOnDisk:
    """The URL a stored file is served at, which is this module's half.

    **Finding the file is `cover_store`'s and is tested there.**
    `tests/test_cover_store.py::TestFindingWhatIsStored` covers the lookups,
    the login background not being an instance among them.
    """

    def test_a_file_the_store_names_itself_has_a_url_too(self):
        """The login background is stored under a name rather than an instance
        id, and `local_url` cannot answer for it. Its router asks this instead
        of spelling the prefix a third time."""
        assert covers.stored_url("login_bg.png") == "/covers/login_bg.png"

    def test_forgetting_removes_every_format(self, covers_dir):
        """Where SQLite can still issue an id again (one freed before revision
        0850786d1753, or on a downgraded database), a leftover file is the next
        instance's cover."""
        (covers_dir / "7.jpg").write_bytes(JPEG_BYTES)
        (covers_dir / "7.png").write_bytes(PNG_BYTES)

        cover_store.remove(7)

        assert cover_store.instance_ids() == set()


class TestWhichInstanceAUrlNames:
    """`held_by`, which a merge reads to learn whether the cover it chose is a
    losing instance's file. A wrong None leaves the keeper's row naming a file
    the losing instance's sweep removes."""

    def test_a_versioned_url_names_its_instance(self):
        assert covers.held_by(covers.replaced_url(9, "jpg")) == 9

    def test_a_further_image_names_no_instance(self):
        assert covers.held_by(covers.image_slot_url(4, 2, "jpg")) is None

    def test_a_remote_url_names_no_instance(self):
        assert covers.held_by("https://covers.openlibrary.org/b/id/9-L.jpg") is None


class TestTheUrlACopyShows:
    """`for_item`: the stored form names the instance and a member sees the
    copy's (owner, Q225). The route reads the id as a copy's, so a URL left
    naming the instance serves whichever copy holds that id."""

    def test_a_held_cover_is_named_for_the_copy_and_keeps_its_version(self):
        assert covers.for_item("/covers/9.jpg?v=0a1b2c3d", 12) == "/covers/12.jpg?v=0a1b2c3d"

    def test_an_unversioned_held_cover_gains_no_version(self):
        assert covers.for_item("/covers/9.png", 12) == "/covers/12.png"

    def test_a_remote_url_and_a_further_image_are_left_as_they_are(self):
        image = covers.image_slot_url(4, 2, "jpg")
        assert covers.for_item(image, 12) == image
        assert covers.for_item("https://x.test/9.jpg", 12) == "https://x.test/9.jpg"


class TestResolveAndStore:
    """The whole add path in one call. The suite stubs this out by default, so
    these put the real one back: see `conftest.offline_covers`."""

    @pytest.fixture(autouse=True)
    def real(self, monkeypatch):
        monkeypatch.setattr(covers, "resolve_and_store", REAL_RESOLVE_AND_STORE)

    def test_a_supplied_url_is_downloaded_and_replaced_by_the_local_one(self, covers_dir):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=image())
            result = covers.resolve_and_store(3, ENGLISH, covers.open_library_url(ENGLISH))
        assert result == "/covers/3.jpg"

    def test_a_dead_download_falls_back_to_the_remote_url(self, covers_dir):
        """Degrading to today's behaviour, not to no cover: the URL may well
        work from the reader's browser even when it does not from the pod."""
        supplied = covers.open_library_url(ENGLISH)
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(side_effect=httpx.ConnectError("no route"))
            assert covers.resolve_and_store(3, ENGLISH, supplied) == supplied

    def test_with_no_supplied_url_it_asks_the_image_services(self, covers_dir):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=image())
            assert covers.resolve_and_store(3, ENGLISH, None) == "/covers/3.jpg"

    def test_a_spent_budget_keeps_the_url_without_downloading_it(self, covers_dir):
        """The interactive path has a person waiting. Past the budget the best
        candidate is stored unverified and the bytes are left to the backfill,
        which has nothing waiting on it."""
        supplied = covers.open_library_url(ENGLISH)
        with respx.mock:
            result = covers.resolve_and_store(3, ENGLISH, supplied, budget=0)

        assert result == supplied
        assert list(covers_dir.iterdir()) == []

    def test_without_a_budget_it_still_downloads(self, covers_dir):
        """The backfill passes none, so nothing about the ceiling reaches it."""
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=image())
            assert covers.resolve_and_store(3, ENGLISH, None) == "/covers/3.jpg"

    def test_a_book_with_no_isbn_and_no_url_gets_nothing(self, covers_dir):
        with respx.mock:
            assert covers.resolve_and_store(3, None, None) is None

    def test_a_local_url_with_no_file_behind_it_re_resolves(self, covers_dir):
        """The column and the directory can drift. Trusting the column here is
        what would let a book claim a cover it does not have, for good."""
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=image())
            assert covers.resolve_and_store(3, ENGLISH, "/covers/3.jpg") == "/covers/3.jpg"

        assert (covers_dir / "3.jpg").exists()


class TestTheInteractiveBudget:
    """Adding one book was up to three candidate checks and a download at
    `TIMEOUT_SECONDS` each: 24 seconds when both image services blackhole rather
    than refuse. The import path avoids that by deferring to the backfill, which
    the interactive path cannot do, so it gets a ceiling instead."""

    def test_a_spent_budget_stops_the_resolve_asking_anything(self):
        with respx.mock:
            assert await_resolve_with_deadline(ENGLISH, 0.0) is None

    def test_a_check_with_no_budget_left_answers_unknown_without_asking(self):
        """Unknown and not absent: the caller keeps the URL rather than
        discarding a cover nobody was asked about."""
        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=image())

            assert _await(_check_one(covers.open_library_url(ENGLISH), budget=0.0)) is None

        assert route.call_count == 0

    def test_an_unlisted_host_is_dropped_even_with_no_budget_left(self):
        """Refused for its host before the budget is read, so it is absent, never unknown."""
        with respx.mock:
            assert _await(_check_one("https://evil.test/x.jpg", budget=0.0)) is False

    def test_a_check_of_a_trickling_service_answers_inside_the_budget(self, monkeypatch):
        """The arm that was missing, and the one that cost the most.

        The guard this replaces read `request.extensions["timeout"]["read"]` and
        said that figure was "how long the image service's socket would actually
        have been held". It is not: it is what httpx was told to allow **per
        read**, and `_check` used to make as many reads as `aiter_raw(512)`
        needed to fill 512 bytes, consulting the clock on none of them. Measured
        on this tree at 64 bytes a chunk, a 1.0 second budget returned after
        7.900s.
        """
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(
                return_value=httpx.Response(
                    200,
                    stream=_AsyncTrickle(interval=0.02, chunks=200),
                    headers={"content-type": "image/jpeg"},
                )
            )
            verdict, now = _check_on_the_clock(monkeypatch, budget=1.0)

        # True at all is the half that catches the buffering coming back: at
        # three bytes a chunk, `aiter_raw(512)` needs 171 of them, so the hop
        # bound cuts first and the verdict is None. `now` is the half that
        # catches the bound going away as well, since the buffered read would
        # then finish at 3.42 and answer True. The first chunk lands at 0.02.
        assert verdict is True
        assert now == pytest.approx(0.02)

    def test_a_check_of_a_service_that_never_answers_stops_at_the_budget(self, monkeypatch):
        """The arm the trickle cannot reach, since `_check` returns on a chunk.

        Without the hop bound the chunk lands at 30 and the verdict is True.
        In production the client's own read timeout, `fetch.TIMEOUT_SECONDS`,
        would cut it at a figure that has nothing to do with the budget a
        person is waiting through.
        """
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(
                return_value=httpx.Response(
                    200, stream=_NeverAnswers(), headers={"content-type": "image/jpeg"}
                )
            )
            verdict, now = _check_on_the_clock(monkeypatch, budget=1.0)

        assert verdict is None
        assert now == pytest.approx(1.0)

    def test_a_check_of_a_service_slow_to_send_its_headers_stops_at_the_budget(self, monkeypatch):
        """The hop's bound covers the wait for headers, not only the body.

        Every other stall in this class sends its headers inside the budget, so
        this is the arm that reds if `_walk`'s `asyncio.timeout` moves inside
        `client.stream`, where the request and its headers would be bounded by
        the client's own `timeout=` alone.
        """
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(side_effect=_headers_after_three_seconds)
            verdict, now = _check_on_the_clock(monkeypatch, budget=1.0)

        assert verdict is None
        assert now == pytest.approx(1.0)

    def test_a_hop_is_bounded_even_when_no_budget_was_given(self, monkeypatch):
        """The backfill passes no deadline, and used to get no bound with it.

        `min(TIMEOUT_SECONDS, remaining)` with nothing remaining is
        `TIMEOUT_SECONDS`, so dropping the `min` and keeping only the budget
        leaves this walk unbounded. The shipped figure is waited out, which the
        virtual clock makes free.
        """
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(
                return_value=httpx.Response(
                    200, stream=_NeverAnswers(), headers={"content-type": "image/jpeg"}
                )
            )
            verdict, now = _check_on_the_clock(monkeypatch)

        assert verdict is None
        assert now == pytest.approx(covers.TIMEOUT_SECONDS)

    def test_a_second_hop_gets_what_the_first_one_left(self, monkeypatch):
        """The only arm that can see `_hop_seconds` being recomputed per hop.

        **Every other guard here drives one hop, so the recomputation was
        stated and nothing could fail on it**: hoisting `_hop_seconds(deadline)`
        out of the walk's `for` loop and reusing one value left the suite green,
        because no test in this file registers a 302 under a clock. What the
        hoist costs is the walk ceiling: each hop gets the **whole** budget
        rather than what is left, so two hops are two budgets.

        The first hop answers at 0.8 of a 1.0 second budget and the second never
        answers, so the shipped walk stops at 1.0 and the hoisted one at 1.8.
        """
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(side_effect=_slow_redirect_to_the_dnb)
            mock.get(url__startswith=AT_DNB).mock(
                return_value=httpx.Response(
                    200, stream=_NeverAnswers(), headers={"content-type": "image/jpeg"}
                )
            )
            verdict, now = _check_on_the_clock(monkeypatch, budget=1.0)

        assert verdict is None
        assert now == pytest.approx(1.0)

    def test_the_budget_is_shorter_than_a_single_timeout_chain(self):
        # Three checks plus a download at six seconds each is the 24 this bounds.
        assert covers.INTERACTIVE_BUDGET_SECONDS < covers.TIMEOUT_SECONDS

    def test_a_hop_is_bounded_before_the_clients_own_read_timeout_is(self):
        """`_client`'s docstring says its `timeout=` "never binds first".

        **The arm above cannot see that, because it only bounds this constant
        from below.** Raising `covers.TIMEOUT_SECONDS` past `fetch`'s leaves it
        green and makes the docstring false with nothing red: at 12 the client's
        read timeout cuts before the hop's wall clock bound does, and the figure
        a reader was told never binds is the one that does.

        `fetch.TIMEOUT_SECONDS` is pinned at its own value one door along, so
        this side is the movable one. Same shape as
        `tests/test_opds.py::test_the_sync_deadline_is_longer_than_one_request_and_shorter_than_the_page_cap`.
        """
        assert covers.TIMEOUT_SECONDS < fetch.TIMEOUT_SECONDS


class TestWhatThisServerMayConnectTo:
    """`is_renderable` says what a browser may load; this says what the
    application itself may open a connection to. Different question, different
    answer, and conflating them is the hole.

    `cover_url` arrives on `BookCreate` from a member, so without this an
    authenticated caller chooses which host the server connects to. The blind
    half of that predates covers being stored: `resolve` has put a supplied URL
    at the front of its candidate list and called `_check` on it since the check
    existed. Storing the bytes turned a blind request into a read primitive.
    """

    @pytest.mark.parametrize(
        "url",
        [
            "https://covers.openlibrary.org/b/isbn/x-L.jpg",
            "https://portal.dnb.de/opac/mvb/cover?isbn=x",
            "https://books.google.com/books/content?id=x",
            "https://lh3.googleusercontent.com/x",
        ],
    )
    def test_the_image_services_are_fetchable(self, url):
        assert covers.is_fetchable(url) is True

    @pytest.mark.parametrize(
        "url",
        [
            "https://evil.test/x.jpg",
            "http://covers.openlibrary.org/b/isbn/x-L.jpg",
            "https://covers.openlibrary.org:8080/x.jpg",
            # Reads as a listed host to a person and resolves to evil.test in
            # every client.
            "https://covers.openlibrary.org@evil.test/x.jpg",
            # A CSP wildcard means any subdomain, not the bare domain.
            "https://googleusercontent.com/x",
            "https://notcovers.openlibrary.org.evil.test/x",
            "/covers/1.jpg",
            "",
            # A URL that cannot be parsed. `urlsplit` raises on an unterminated
            # IPv6 literal and `.port` raises on a port that is not a number or
            # is out of range, and both call sites test this outside their own
            # exception handling. One stored URL of this shape 500ed the
            # backfill for every member, permanently.
            "https://covers.openlibrary.org:99999/x",
            "https://covers.openlibrary.org:abc/x",
            "https://[::1/x",
            # Where Open Library's redirects land, and the shapes that only look
            # like it. `notus.archive.org` matches the suffix `us.archive.org`
            # and is still refused, because the wildcard is a label boundary and
            # not a substring.
            "https://archive.org.attacker.test/x",
            "https://evil.us.archive.org.attacker.test/x",
            "https://us.archive.org.evil.test/x",
            "http://archive.org/x",
            "https://xarchive.org/x",
            "https://notus.archive.org/x",
            # No host at all, which parses and names nothing to connect to.
            "https:///b/isbn/x-L.jpg",
        ],
    )
    def test_everything_else_is_not(self, url):
        assert covers.is_fetchable(url) is False

    @pytest.mark.parametrize(
        "url",
        [
            # The two hops Open Library actually takes. Measured against the
            # live service: covers.openlibrary.org 302s to archive.org, which
            # 302s to a numbered ia<n>.us.archive.org. Refusing either of these
            # refuses every Open Library cover, which is what the first live
            # backfill reported as `unreachable: 4` of 4.
            "https://archive.org/download/l_covers_0014/x.zip/1-L.jpg",
            "https://ia800505.us.archive.org/view_archive.php?archive=/35/items/x",
        ],
    )
    def test_where_open_library_redirects_to_is_reachable(self, url):
        assert covers.is_fetchable(url) is True

    @pytest.mark.parametrize(
        "url",
        [
            "https://books.google.com:99999/x.jpg",
            "https://books.google.com:abc/x.jpg",
            "https://[::1/x.jpg",
        ],
    )
    def test_an_unparseable_url_is_refused_rather_than_raising(self, url):
        """`storable` admits these: it only tests the `https://` prefix. So they
        reach the fetch, and a raise there is a stored, permanent denial of
        service rather than one bad request."""
        assert covers.is_fetchable(url) is False
        assert covers.download(url) is None

    def test_a_url_with_no_host_is_refused_whatever_the_list_holds(self, monkeypatch):
        """The empty host refusal, which the shipped list makes look redundant.

        Every entry today parses to a hostname, so an empty host can match
        nothing. An entry without a scheme parses to none, and the comparison
        is then `"" == ""`: a host source the policy accepts, one edit away.
        """
        monkeypatch.setattr(covers, "COVER_HOSTS", (*covers.COVER_HOSTS, "covers.example.org"))

        assert covers.is_fetchable("https:///x.jpg") is False

    def test_a_renderable_url_is_not_automatically_fetchable(self):
        """`storable` has to keep admitting any https URL: that is the hotlink
        fallback when a download fails."""
        assert covers.storable("https://evil.test/x.jpg") == "https://evil.test/x.jpg"
        assert covers.is_fetchable("https://evil.test/x.jpg") is False


class TestFetchesAreRefusedBeforeTheyHappen:
    def test_an_unlisted_host_is_never_requested(self):
        """respx fails the test on any unmocked request, and nothing is mocked."""
        with respx.mock:
            assert covers.download("https://evil.test/x.jpg") is None

    def test_a_supplied_url_on_an_unlisted_host_is_not_checked_either(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=AT_DNB).mock(return_value=httpx.Response(404))
            assert await_resolve(ENGLISH, "https://evil.test/x.jpg") is None

    def test_a_redirect_off_the_list_is_refused_rather_than_followed(self):
        """Following it is what turns one allowed host into a way to reach any
        other, including private address space and a scheme downgrade."""
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(
                return_value=httpx.Response(302, headers={"location": "http://10.0.0.1/x.jpg"})
            )
            assert covers.download(covers.open_library_url(ENGLISH)) is None

    def test_a_redirect_to_an_unlisted_host_the_policy_admits_is_refused(self):
        """The arm that keeps the **hand walked** hops guarded, and the one the
        address policy took the teeth out of.

        **`is_fetchable` on every hop is the primary control at this door, and
        adding the address policy left every refusal in this class deliverable
        by something else.** Measured with `follow_redirects=True` forced on at
        both call sites, over this file and `tests/routers/test_books_covers.py`:
        before the policy **1 failed of 154**, the arm above; with the policy
        and without this arm **163 passed**; with this arm **2 failed of 171**,
        and **171 passed** unmutated.

        Every off list target in either file was `http://10.0.0.1/x.jpg`, which
        `fetch.PUBLIC_ADDRESSES` refuses on its own, and `AddressRefused` is an
        `httpx.HTTPError`, so the walk's own handler swallowed it and the
        assertion held for the wrong reason.

        So this target is unlisted **and** at an address the policy admits, and
        it is the only shape that can tell the two controls apart. `elsewhere`
        is where the resolver sends any host it was not told about, so a
        followed redirect is a **request** rather than an absent route:
        asserting on the return value alone would pass on a client that
        followed it to a 404.
        """
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(
                return_value=httpx.Response(302, headers={"location": "https://evil.test/x.jpg"})
            )
            elsewhere = mock.get(url__startswith=f"https://{AT_ANY_COVER_HOST}").mock(return_value=image())

            assert covers.download(covers.open_library_url(ENGLISH)) is None

        assert elsewhere.call_count == 0

    def test_a_check_follows_no_redirect_off_the_list_either(self):
        """`covers.py` makes requests at two sites and the arm above reaches one.

        `resolve` never calls `download`, so the same hop rule on the checking
        side is pinned separately or it is pinned by nothing. The same shape:
        unlisted host, address the policy admits.
        """
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(
                return_value=httpx.Response(302, headers={"location": "https://evil.test/x.jpg"})
            )
            mock.get(url__startswith=AT_DNB).mock(return_value=httpx.Response(404))
            elsewhere = mock.get(url__startswith=f"https://{AT_ANY_COVER_HOST}").mock(return_value=image())

            assert _await(covers.resolve(ENGLISH)) is None

        assert elsewhere.call_count == 0

    def test_a_redirect_within_the_list_is_followed(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(
                return_value=httpx.Response(302, headers={"location": DNB + "?isbn=x"})
            )
            mock.get(url__startswith=AT_DNB).mock(return_value=image())

            fetched = covers.download(covers.open_library_url(ENGLISH))

        assert fetched is not None

    @pytest.mark.parametrize(
        ("location", "path"),
        [
            ("/b/id/7-M.jpg", "/b/id/7-M.jpg"),
            ("7-M.jpg", "/b/isbn/7-M.jpg"),
        ],
    )
    def test_a_relative_location_is_resolved_against_the_hop_it_came_from(self, location, path):
        """`_next_hop` exists to hold that rule in one place, and every other
        `Location` in this file is absolute, so `urljoin(current, location)`
        could be replaced by `location` with nothing red.

        **What it costs is the host, which is the whole point.** A bare
        `location` is not a URL `is_fetchable` can admit, so the next hop would
        be refused and an ordinary relative redirect would stop working. The
        second row is the one that pins the join rather than a prefix: it has no
        leading slash, so the answer depends on the **path** of the hop it came
        from and not only on its origin.
        """
        with respx.mock(assert_all_called=False) as mock:
            # **The route's calls, not the router's.** This file nests a router
            # inside `conftest.refuse_unmocked_network`'s, and `mock.calls`
            # answered one entry for a walk that made two: the first draft of
            # this test read it and failed on the shipped tree, which made an
            # unrelated mutation look caught.
            hops = mock.get(url__startswith=AT_OPEN_LIBRARY).mock(
                side_effect=[
                    httpx.Response(302, headers={"location": location}),
                    image(),
                ]
            )
            fetched = covers.download(covers.open_library_url(ENGLISH))

        assert fetched is not None
        assert hops.call_count == 2
        assert hops.calls[1].request.url.path == path
        assert hops.calls[1].request.headers["host"] == "covers.openlibrary.org"

    def test_a_redirect_loop_gives_up(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(
                return_value=httpx.Response(302, headers={"location": covers.open_library_url(ENGLISH)})
            )
            assert covers.download(covers.open_library_url(ENGLISH)) is None

    def test_a_check_gives_up_on_a_redirect_loop_too_and_keeps_the_url(self):
        """The checking walk, which the arm above does not reach. Unknown
        rather than absent, so a service looping for a minute costs no cover."""
        with respx.mock(assert_all_called=False) as mock:
            hops = mock.get(url__startswith=AT_OPEN_LIBRARY).mock(
                return_value=httpx.Response(302, headers={"location": covers.open_library_url(ENGLISH)})
            )

            assert _await(_check_one(covers.open_library_url(ENGLISH))) is None

        assert hops.call_count == covers.MAX_REDIRECTS + 1

    def test_a_redirect_with_an_empty_location_is_followed_by_neither_caller(self):
        """A `Location` that is present and empty: a redirect with nowhere to go,
        which the check answers as unknown and the download as nothing."""
        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(url__startswith=AT_OPEN_LIBRARY).mock(
                return_value=httpx.Response(302, headers={"location": ""})
            )

            assert _await(_check_one(covers.open_library_url(ENGLISH))) is None
            # One request each, counted: a walk that followed the empty
            # `Location` would loop to the hop limit and answer the same.
            assert route.call_count == 1
            assert covers.download(covers.open_library_url(ENGLISH)) is None
            assert route.call_count == 2


class TestWhereAListedHostAnswers:
    """`COVER_HOSTS` says which hosts this server may ask. This says which
    **addresses** it will open a connection to, and the two are different
    questions: a listed host whose resolver answers inside this cluster was
    fetched until `covers._client` went through `fetch.pinned_client`.

    **Defence in depth here, not the primary control, and saying so is the
    point.** The member picks the URL and `is_fetchable` is what refuses it;
    this refuses an address behind a host that rule already admitted. Two of
    the six listed hosts are wildcards, so the label under them is not the
    app's to choose either.

    The classification happens after resolution and the connection goes to the
    address that passed, so a name is not a way round it. `tests/test_fetch.py`
    is where the transport itself is tested; these are the two doors.
    """

    #: Inside this cluster, and on this address policy's refused list.
    INSIDE = "10.0.0.7"

    @staticmethod
    def _answering(address: str):
        async def resolve_to(host: str, port: int) -> tuple[str, ...]:
            return (address,)

        return resolve_to

    def test_a_listed_host_answering_inside_the_cluster_is_not_checked(self, monkeypatch):
        monkeypatch.setattr(covers, "resolver", self._answering(self.INSIDE))
        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(url__startswith=f"https://{self.INSIDE}").mock(return_value=image())
            _await(covers.resolve(ENGLISH))

        assert route.call_count == 0
        # Refused reads as "could not be checked", which is what a service that
        # did not answer has always read as: the guess is kept, unverified,
        # rather than a cover being thrown away.
        assert covers.outcome_counts().get(covers.CoverOutcome.VERIFIED.value, 0) == 0

    def test_a_listed_host_answering_inside_the_cluster_is_not_downloaded(self, monkeypatch):
        monkeypatch.setattr(covers, "resolver", self._answering(self.INSIDE))
        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(url__startswith=f"https://{self.INSIDE}").mock(return_value=image())
            fetched = covers.download(covers.open_library_url(ENGLISH))

        assert fetched is None
        assert route.call_count == 0

    def test_a_listed_host_on_a_public_address_is_still_fetched(self):
        """What this must **not** have refused, which is every real cover."""
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=image())
            fetched = covers.download(covers.open_library_url(ENGLISH))

        assert fetched is not None

    def test_the_request_still_speaks_as_the_name_it_was_addressed_by(self):
        """The pin moves the address and nothing else.

        A `Host` carrying the literal would reach a different virtual host on
        every one of these services, and the TLS name is checked against the
        certificate.
        """
        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=image())
            covers.download(covers.open_library_url(ENGLISH))

        assert route.calls[0].request.headers["host"] == "covers.openlibrary.org"

    def test_a_wildcard_cover_host_is_still_reached(self):
        """Two of the six entries name a label this app never writes down.

        `COVER_HOSTS` carries `*.googleusercontent.com` and `*.us.archive.org`,
        so the host a member supplies under either is one no map in this suite
        could enumerate. `tests/helpers.cover_resolver` answers one address for
        anything it was not told about, which is what keeps those two reachable
        rather than a lookup failure.
        """
        supplied = "https://lh3.googleusercontent.com/x"
        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(url__startswith=f"https://{AT_ANY_COVER_HOST}").mock(return_value=image())
            assert _await(covers.resolve(ENGLISH, supplied)) == supplied

        assert route.call_count == 1


class TestAHostIdnaCannotDecode:
    """`idna.IDNAError` is a `UnicodeError` and not an `httpx.HTTPError`, so
    the walk's transport handler does not catch it. Measured on this tree:
    `covers.resolve` raised `idna.core.InvalidCodepoint` into `metadata.lookup`, which catches
    `httpx.HTTPError` and `ElementTree.ParseError` and would have answered 500
    on a member's lookup. `fetch._walk_hops` records the same trap.

    **Two hops reach it, and the first one is the member's**, which is why this
    class is not named for `Location`. On a redirect the raise comes from httpx
    building the request inside `send()` even at `follow_redirects=False`, to
    populate `response.next_request`. On the **first** URL `httpx.URL()` raises
    before any transport runs, and `is_fetchable` admits the shape:
    `*.googleusercontent.com` is a wildcard, so `xn--a.googleusercontent.com` is
    a listed host and `cover_url` is member input on `BookCreate`.
    """

    LOCATION = "http://xn--a.gov/x.jpg"
    #: A listed host, by the wildcard, whose label `idna` refuses to decode.
    SUPPLIED = "https://xn--a.googleusercontent.com/x.jpg"

    def test_a_check_refuses_a_location_rather_than_raising(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(
                return_value=httpx.Response(302, headers={"location": self.LOCATION})
            )
            mock.get(url__startswith=AT_DNB).mock(return_value=httpx.Response(404))

            assert _await(covers.resolve(ENGLISH)) is None

    def test_a_download_refuses_a_location_rather_than_raising(self):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(
                return_value=httpx.Response(302, headers={"location": self.LOCATION})
            )
            assert covers.download(covers.open_library_url(ENGLISH)) is None

    def test_a_download_refuses_it_on_the_first_hop_with_no_redirect_in_sight(self):
        """The arm a member reaches, and the one the `Location` arms cannot see.

        Nothing is mocked, deliberately: `is_fetchable` admits this URL and the
        raise happens while the request is being built, so a passing test here
        is one that made no request at all. respx fails on any it did make.

        **The first assertion is the precondition, not a second subject.**
        Without it, tightening the wildcard to refuse a punycode label leaves
        this green while testing nothing: the URL would be refused before any
        request and `download` would still answer None.
        """
        assert covers.is_fetchable(self.SUPPLIED) is True

        with respx.mock:
            assert covers.download(self.SUPPLIED) is None

    def test_a_check_refuses_it_on_the_first_hop_too(self):
        """`resolve` puts a supplied URL at the front of its candidate list.

        The first assertion is the precondition. See the arm above for what
        goes green without it.
        """
        assert covers.is_fetchable(self.SUPPLIED) is True

        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY).mock(return_value=httpx.Response(404))
            mock.get(url__startswith=AT_DNB).mock(return_value=httpx.Response(404))

            assert _await(covers.resolve(ENGLISH, self.SUPPLIED)) is None


class TestNoCoverRequestIsMadeOutsideTheDoor:
    def test_covers_constructs_nothing_from_httpx(self):
        """Every request this module makes is made with `covers._client`.

        **Not an enumeration of the two client classes**, which is the shape
        that goes stale: this reports **any** call to anything in the `httpx`
        namespace. `httpx.HTTPError` appears in `except` clauses and
        `httpx.Response` and `httpx.AsyncClient` in annotations, and neither is
        a call, so the rule needs no exceptions today and none for a class httpx
        adds tomorrow.

        What it cannot see is `_client` being pointed at
        the shipped door, `fetch.admit(fetch.Door.SHIPPED)`, which drops the pin while leaving every other
        bound in place. `TestWhereAListedHostAnswers` is that arm.
        """
        source = (BACKEND / "covers.py").read_text()
        built = sorted(
            node.func.attr
            for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "httpx"
        )
        assert built == []


def _await(work):
    """Run one coroutine from a sync test, on a loop of its own."""
    return asyncio.run(work)


async def _check_one(url: str, *, budget: float | None = None) -> bool | None:
    """`_check` against a client of its own, for the tests about one candidate.

    `resolve` asks two services and keeps the first answer it can use, so a
    guard about what one check **costs** cannot read it through `resolve`.
    """
    async with covers._client() as client:
        until = None if budget is None else deadline.in_(budget)
        return await covers._check(client, url, until)


def _check_on_the_clock(
    monkeypatch: pytest.MonkeyPatch, *, budget: float | None = None
) -> tuple[bool | None, float]:
    """`_check_one` on Open Library's URL under `VirtualClock`, and the instant it returned.

    `deadline` reads the same clock, so the budget and the loop's timers agree
    to the instant and a bound is asserted exactly rather than with room for
    the scheduler.
    """
    clock = VirtualClock()
    monkeypatch.setattr(deadline, "time", clock)
    checking = _check_one(covers.open_library_url(ENGLISH), budget=budget)
    verdict = asyncio.run(checking, loop_factory=clock.loop)
    return verdict, clock.now


def await_resolve(isbn: str, supplied: str) -> str | None:
    """`resolve` from a sync test, on its own loop."""
    return asyncio.run(covers.resolve(isbn, supplied))


def await_resolve_with_deadline(isbn: str, budget: float) -> str | None:
    """`resolve` with an already spent budget, from a sync test."""
    return asyncio.run(covers.resolve(isbn, deadline=monotonic() + budget))
