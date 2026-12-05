"""Tests for backend/routers/covers.py.

This route exists to close a hole, so these tests are the hole. Covers used to
be a bare `StaticFiles` mount, which has no dependencies: nothing authenticated
the caller and nothing asked whether they could see the book. Cover files are
named by number, so a member could read another member's **private** book
cover by counting integers.

The two that matter are `test_a_members_private_cover_is_not_readable_by_another`
and `test_an_invisible_cover_is_404_not_403`. Everything else is scaffolding.
"""

import pytest

import cover_store
import routers.covers as covers_router
from auth import COVER_COOKIE_NAME
from config import ALLOWED_IMAGE_EXTENSIONS, COVERS_DIR
from models import Book
from tests.conftest import TEST_PASSWORD
from tests.helpers import PNG_BYTES, proxy_headers, rendered_records


def _add_book(client, account, *, title: str, is_private: bool) -> int:
    response = client.post(
        "/api/books",
        json={"title": title, "is_private": is_private},
        headers=account["headers"],
    )
    assert response.status_code == 201, response.text
    return int(response.json()["id"])


def _upload_cover(client, account, book_id: int) -> str:
    response = client.post(
        f"/api/books/{book_id}/cover",
        files={"file": ("cover.png", PNG_BYTES, "image/png")},
        headers=account["headers"],
    )
    assert response.status_code == 200, response.text
    return str(response.json()["cover_url"])


def _instance_of(db, book_id: int) -> int:
    """The instance a book is an item of, which names its cover file."""
    db.expire_all()
    return db.get(Book, book_id).instance_id


class TestTheRouteIsByTheCopy:
    """Keyed by the copy, served from the instance (owner, Q225): the route
    resolves the copy through the Shelf and serves its instance's file, so a
    caller sees a cover only through a copy they see."""

    def test_a_copy_whose_id_is_not_its_instances_shows_and_serves_its_own_path(
        self, client, admin, covers_dir, db
    ):
        spacer = _add_book(client, admin, title="Spacer", is_private=False)
        client.post(f"/api/books/{spacer}/copies", json={}, headers=admin["headers"])
        book_id = _add_book(client, admin, title="Dune", is_private=False)
        assert _instance_of(db, book_id) != book_id

        url = _upload_cover(client, admin, book_id)

        assert cover_store.instance_ids() == {_instance_of(db, book_id)}
        assert url.partition("?")[0] == f"/covers/{book_id}.png"
        assert client.get(url, headers=admin["headers"]).content == PNG_BYTES

    def test_a_private_copy_hides_the_cover_a_public_copy_of_it_shows(
        self, client, admin, member, covers_dir
    ):
        """One instance, one file, two copies: the member opens it through the
        public copy and gets 404 through the private one."""
        private = _add_book(client, admin, title="Dune", is_private=False)
        _upload_cover(client, admin, private)
        copy = client.post(f"/api/books/{private}/copies", json={}, headers=admin["headers"])
        public = copy.json()["id"]
        client.patch(f"/api/books/{private}/privacy", json={"is_private": True}, headers=admin["headers"])

        shown = client.get(f"/api/books/{public}", headers=member["headers"]).json()["cover_url"]
        assert shown.partition("?")[0] == f"/covers/{public}.png"
        assert client.get(shown, headers=member["headers"]).status_code == 200
        assert client.get(f"/covers/{private}.png", headers=member["headers"]).status_code == 404

    def test_an_old_url_names_the_copy_it_named_and_not_the_instance_with_its_id(
        self, client, admin, member, covers_dir, db
    ):
        """A URL issued before the cover moved names a Book id, which may now be
        another instance's id. The ids are arranged so the admin's public book's
        id is the member's private instance's id."""
        spacer = _add_book(client, admin, title="Spacer", is_private=False)
        client.post(f"/api/books/{spacer}/copies", json={}, headers=admin["headers"])
        public = _add_book(client, admin, title="Dune", is_private=False)
        diary = _add_book(client, member, title="A diary", is_private=True)
        _upload_cover(client, member, diary)
        assert _instance_of(db, diary) == public
        (covers_dir / f"{_instance_of(db, public)}.jpg").write_bytes(b"the public cover")

        response = client.get(f"/covers/{public}.jpg", headers=admin["headers"])

        assert response.content == b"the public cover"
        assert client.get(f"/covers/{public}.png", headers=admin["headers"]).status_code == 404

    def test_a_copy_that_is_only_trashed_is_404(self, client, admin, member, covers_dir):
        """A trashed item is not live, so it opens the cover to nobody else."""
        book_id = _add_book(client, admin, title="Dune", is_private=False)
        url = _upload_cover(client, admin, book_id)
        client.delete(f"/api/books/{book_id}", headers=admin["headers"])

        assert client.get(url, headers=member["headers"]).status_code == 404


class TestAuthorisation:
    def test_a_members_private_cover_is_not_readable_by_another(self, client, admin, member, covers_dir):
        """The whole reason this router replaced a static mount."""
        book_id = _add_book(client, admin, title="A diary", is_private=True)
        url = _upload_cover(client, admin, book_id)

        assert client.get(url, headers=admin["headers"]).status_code == 200
        assert client.get(url, headers=member["headers"]).status_code == 404

    def test_an_invisible_cover_is_404_not_403(self, client, admin, member, covers_dir, db):
        """A 403 would confirm the book id exists, which is what privacy
        withholds. Same rule the book endpoints already follow."""
        book_id = _add_book(client, admin, title="A diary", is_private=True)
        _upload_cover(client, admin, book_id)

        response = client.get(f"/covers/{book_id}.png", headers=member["headers"])
        assert response.status_code == 404

    def test_a_public_cover_is_readable_by_any_member(self, client, admin, member, covers_dir):
        """The shared shelf still works: this is not a lockdown of everything."""
        book_id = _add_book(client, admin, title="Dune", is_private=False)
        url = _upload_cover(client, admin, book_id)

        assert client.get(url, headers=member["headers"]).status_code == 200

    def test_the_request_record_names_the_member_it_resolves(self, client, member, covers_dir):
        with rendered_records() as records:
            client.get("/covers/1.png", headers=member["headers"])

        (completed,) = [record for record in records if record["event"] == "request.completed"]
        assert completed["member_id"] == member["user"]["id"]

    def test_requires_authentication(self, client, covers_dir):
        """Every other path 401s without an identity. This one answered from
        disk."""
        assert client.get("/covers/1.png").status_code == 401


class TestServing:
    def test_serves_the_bytes_with_an_image_type(self, client, admin, covers_dir):
        book_id = _add_book(client, admin, title="Dune", is_private=False)
        url = _upload_cover(client, admin, book_id)

        response = client.get(url, headers=admin["headers"])
        assert response.headers["content-type"] == "image/png"
        assert response.content == PNG_BYTES

    def test_is_cached_privately(self, client, admin, covers_dir):
        """`public` would let a shared cache serve one member's cover to
        another, which is the thing this router exists to prevent."""
        book_id = _add_book(client, admin, title="Dune", is_private=False)
        url = _upload_cover(client, admin, book_id)

        cache_control = client.get(url, headers=admin["headers"]).headers["cache-control"]
        assert "private" in cache_control
        assert "public" not in cache_control

    def test_a_book_with_no_stored_cover_is_404(self, client, admin, covers_dir, db):
        """The same answer a missing file used to give, and for the same reason:
        a 403 would confirm the id exists."""
        book_id = _add_book(client, admin, title="Dune", is_private=False)
        response = client.get(f"/covers/{book_id}.png", headers=admin["headers"])
        assert response.status_code == 404

    def test_an_extension_the_book_was_not_stored_under_is_404(self, client, admin, covers_dir, db):
        """The filename is the cache buster, so a book re-covered in another
        format gets a new URL and the old one stops answering."""
        book_id = _add_book(client, admin, title="Dune", is_private=False)
        _upload_cover(client, admin, book_id)

        response = client.get(f"/covers/{book_id}.jpg", headers=admin["headers"])

        assert response.status_code == 404

    def test_a_book_that_does_not_exist_is_404(self, client, admin, covers_dir):
        assert client.get("/covers/999999.png", headers=admin["headers"]).status_code == 404

    def test_an_extension_we_do_not_serve_is_404(self, client, admin, covers_dir, db):
        """Otherwise the route is a way to read any file in the covers
        directory whose name happens to start with a book id."""
        book_id = _add_book(client, admin, title="Dune", is_private=False)
        (COVERS_DIR / f"{_instance_of(db, book_id)}.svg").write_bytes(b"<svg/>")

        response = client.get(f"/covers/{book_id}.svg", headers=admin["headers"])
        assert response.status_code in (404, 422)

    def test_the_extension_is_matched_case_insensitively(self, client, admin, covers_dir, db):
        """Some phones upload `.PNG`. The stored name is lower case, so the
        request has to normalise rather than miss."""
        book_id = _add_book(client, admin, title="Dune", is_private=False)
        _upload_cover(client, admin, book_id)

        assert client.get(f"/covers/{book_id}.PNG", headers=admin["headers"]).status_code == 200

    def test_a_traversal_attempt_does_not_escape_the_directory(self, client, admin, covers_dir):
        """The book id is parsed as an int and the extension is letters only,
        so neither half can carry a separator. Pinned rather than assumed."""
        for path in (
            "/covers/../../etc/passwd",
            "/covers/1.jpg/../../../config.py",
            "/covers/%2e%2e%2f%2e%2e%2fconfig.py",
        ):
            assert client.get(path, headers=admin["headers"]).status_code in (404, 422)


class TestTheCoverCookie:
    """An `<img src>` cannot send an Authorization header.

    Under proxy auth that is invisible, because identity arrives in a request
    header on every request. Under local auth, which is the published image's
    default, it means every cover in the grid would 401. These pin the cookie
    that closes that, and the three properties that keep it from being CSRF.
    """

    def test_login_issues_a_cookie(self, client, admin):
        response = client.post(
            "/auth/login",
            json={"username": admin["user"]["username"], "password": TEST_PASSWORD},
        )
        assert response.status_code == 200
        assert COVER_COOKIE_NAME in response.cookies

    def test_the_cookie_reaches_only_the_cover_path(self, client, admin):
        """Path scoping is what makes this safe: the browser never sends it to
        a route that changes anything, so it cannot authenticate a write."""
        response = client.post(
            "/auth/login",
            json={"username": admin["user"]["username"], "password": TEST_PASSWORD},
        )
        cookie = response.headers["set-cookie"]
        assert "Path=/covers" in cookie

    def test_the_cookie_is_not_readable_by_script(self, client, admin):
        response = client.post(
            "/auth/login",
            json={"username": admin["user"]["username"], "password": TEST_PASSWORD},
        )
        assert "HttpOnly" in response.headers["set-cookie"]

    def test_the_cookie_is_not_sent_cross_site(self, client, admin):
        """Lax rather than None. Another site embedding a cover as an <img>
        gets a 401, not a picture."""
        response = client.post(
            "/auth/login",
            json={"username": admin["user"]["username"], "password": TEST_PASSWORD},
        )
        assert "SameSite=lax" in response.headers["set-cookie"].replace("SameSite=Lax", "SameSite=lax")

    def test_a_cover_loads_with_only_the_cookie(self, client, admin, covers_dir):
        """The point of the whole thing: no Authorization header anywhere."""
        book_id = _add_book(client, admin, title="Dune", is_private=False)
        url = _upload_cover(client, admin, book_id)

        client.post(
            "/auth/login",
            json={"username": admin["user"]["username"], "password": TEST_PASSWORD},
        )
        # No headers argument: the TestClient carries the cookie jar alone.
        assert client.get(url).status_code == 200

    def test_the_cookie_does_not_authenticate_the_api(self, client, admin):
        """If it did, the path scoping would be decoration and this would be a
        CSRF hole on every write."""
        client.post(
            "/auth/login",
            json={"username": admin["user"]["username"], "password": TEST_PASSWORD},
        )
        assert client.get("/api/books").status_code == 401

    def test_the_cookie_does_not_override_a_valid_header(self, client, admin, member, covers_dir):
        """The header still decides, so a cover fetched by the client behaves
        exactly like every other call."""
        book_id = _add_book(client, admin, title="A diary", is_private=True)
        url = _upload_cover(client, admin, book_id)

        client.post(
            "/auth/login",
            json={"username": admin["user"]["username"], "password": TEST_PASSWORD},
        )
        assert client.get(url, headers=member["headers"]).status_code == 404

    def test_the_cookie_token_is_useless_as_a_bearer_token(self, client, admin):
        """Path scoping stops the browser sending it to the API. This stops
        anything that gets hold of the value from replaying it there by hand,
        which is the case path scoping cannot cover."""
        client.post(
            "/auth/login",
            json={"username": admin["user"]["username"], "password": TEST_PASSWORD},
        )
        stolen = client.cookies[COVER_COOKIE_NAME]

        res = client.get("/api/books", headers={"Authorization": f"Bearer {stolen}"})

        assert res.status_code == 401

    def test_an_access_token_is_not_accepted_from_the_cookie(self, client, admin, covers_dir):
        """The other direction: the cover route wants the scoped token there,
        so a full token planted in the cookie is refused rather than being a
        second way in."""
        book_id = _add_book(client, admin, title="Dune", is_private=False)
        url = _upload_cover(client, admin, book_id)

        client.cookies.clear()
        client.cookies.set(COVER_COOKIE_NAME, admin["access_token"], path="/covers")

        assert client.get(url).status_code == 401

    def test_logging_out_clears_the_cookie(self, client, admin, covers_dir):
        """Otherwise it outlives the session: on a shared machine the next
        person's first page load still fetches covers as whoever left."""
        book_id = _add_book(client, admin, title="Dune", is_private=False)
        url = _upload_cover(client, admin, book_id)
        client.post(
            "/auth/login",
            json={"username": admin["user"]["username"], "password": TEST_PASSWORD},
        )
        assert client.get(url).status_code == 200

        assert client.post("/auth/logout").status_code == 204

        assert client.get(url).status_code == 401

    def test_a_forged_cookie_is_refused(self, client, admin, covers_dir):
        book_id = _add_book(client, admin, title="Dune", is_private=False)
        url = _upload_cover(client, admin, book_id)

        client.cookies.set(COVER_COOKIE_NAME, "not.a.token", path="/covers")
        assert client.get(url).status_code == 401


class TestProxyMode:
    """No route in proxy mode ever sets the cover cookie, because nothing logs
    in. The claim that covers still work rests on the upstream setting its
    header on the image request too, which is a claim about somebody else's
    software, so it is proved here rather than assumed.
    """

    def test_a_cover_loads_from_the_proxy_header_alone(self, client, proxy_mode, covers_dir):
        account = {"headers": proxy_headers("kim")}
        book_id = _add_book(client, account, title="Dune", is_private=False)
        url = _upload_cover(client, account, book_id)

        assert client.get(url, headers=proxy_headers("kim")).status_code == 200

    def test_a_cover_still_needs_an_identity(self, client, proxy_mode, covers_dir):
        account = {"headers": proxy_headers("kim")}
        book_id = _add_book(client, account, title="Dune", is_private=False)
        url = _upload_cover(client, account, book_id)

        assert client.get(url).status_code == 401

    def test_the_privacy_rule_still_applies(self, client, proxy_mode, covers_dir):
        """`visible_to()` runs on this route whatever named the caller."""
        owner = {"headers": proxy_headers("kim")}
        book_id = _add_book(client, owner, title="A diary", is_private=True)
        url = _upload_cover(client, owner, book_id)

        assert client.get(url, headers=proxy_headers("sam")).status_code == 404


class TestASwitchedSessionInProxyMode:
    """The one case where a cookie does beat the proxy header.

    An admin who has switched into a test account is that account, and an
    `<img>` sends no Authorization header, so without the cookie the switched
    session would show the test account's library with a hole where every cover
    only it can see used to be. The acceptance is narrow: `is_switch_target`
    has to still hold for the account the cookie names.
    """

    def _switch_into_a_test_account(self, client, boss):
        client.post(
            "/api/users/test-accounts",
            json={"username": "tester", "password": "pw12345678"},
            headers=boss,
        )
        res = client.post(
            "/auth/switch",
            json={"username": "tester", "password": "pw12345678"},
            headers=boss,
        )
        assert res.status_code == 200, res.text
        return {"Authorization": f"Bearer {res.json()['access_token']}"}

    def test_the_switched_session_sees_its_own_private_cover(self, client, proxy_mode, covers_dir):
        boss = proxy_headers("boss")
        client.get("/auth/me", headers=boss)
        token = self._switch_into_a_test_account(client, boss)

        book_id = _add_book(client, {"headers": token}, title="A diary", is_private=True)
        url = _upload_cover(client, {"headers": token}, book_id)

        # The cookie the switch set is on the client, and it is all an <img>
        # would send. The proxy header rides along, as it does on every request
        # in this mode, and must not be what answers.
        assert client.get(url, headers=boss).status_code == 200

    def test_the_proxy_identity_alone_still_cannot_see_it(self, client, proxy_mode, covers_dir):
        boss = proxy_headers("boss")
        client.get("/auth/me", headers=boss)
        token = self._switch_into_a_test_account(client, boss)
        book_id = _add_book(client, {"headers": token}, title="A diary", is_private=True)
        url = _upload_cover(client, {"headers": token}, book_id)

        client.cookies.delete(COVER_COOKIE_NAME, path="/covers")

        assert client.get(url, headers=boss).status_code == 404


class TestTheLoginBackground:
    """It lives in the covers directory but is not a cover.


    The login page renders before anyone holds a token, so making this
    authenticated turns the one screen every visitor sees into a broken image.
    Caught in review after the covers route first landed, hence the tests.
    """

    def _set(self, client, admin) -> str:
        response = client.post(
            "/api/settings/login-image",
            files={"file": ("bg.png", PNG_BYTES, "image/png")},
            headers=admin["headers"],
        )
        assert response.status_code == 200, response.text
        return str(response.json()["url"])

    def test_it_is_readable_with_no_identity_at_all(self, client, admin, covers_dir):
        url = self._set(client, admin)
        assert client.get(url).status_code == 200

    def test_it_is_still_served_from_the_covers_path(self, client, admin, covers_dir):
        """settings.py writes it there and reports that URL, so the two must
        agree or the login page points at nothing."""
        assert self._set(client, admin).startswith("/covers/login_bg.")

    def test_it_is_cached_publicly_unlike_a_book_cover(self, client, admin, covers_dir):
        """Same bytes for everybody, so a shared cache is correct here and
        wrong for a cover."""
        url = self._set(client, admin)
        assert "public" in client.get(url).headers["cache-control"]

    def test_it_is_written_where_the_route_looks_for_it(self, client, admin, covers_dir):
        """The upload and the route reach the same file, end to end."""
        self._set(client, admin)

        assert list(COVERS_DIR.glob("login_bg.*")) != []

    def test_the_route_spells_the_name_the_store_writes(self):
        """The one place that name is written twice, because a route path is a
        literal and `cover_store` is what decides the filename.

        Drifting apart is a 404 on the public login page with the file sitting
        on disk and everything else looking correct.
        """
        paths = {getattr(route, "path", None) for route in covers_router.router.routes}

        assert f"{covers_router.router.prefix}/{cover_store.LOGIN_BG_BASE}.{{extension}}" in paths

    def test_an_unset_background_is_404_not_a_page(self, client, covers_dir):
        """Falling through to the SPA would answer an <img> with index.html and
        a 200, which renders as a broken image with nothing to explain it."""
        response = client.get("/covers/login_bg.png")
        assert response.status_code == 404
        assert "text/html" not in response.headers.get("content-type", "")

    def test_it_does_not_expose_other_files_by_name(self, client, admin, covers_dir):
        """The public route is one filename, not the directory."""
        book_id = _add_book(client, admin, title="A diary", is_private=True)
        _upload_cover(client, admin, book_id)
        assert client.get(f"/covers/{book_id}.png").status_code == 401


class TestTheMediaTypesAreNotDocuments:
    """The `Content-Type` comes from the filename, so the table decides.

    The route never opens the file to decide what it is. That is safe only
    while every value in `_MEDIA_TYPES` is a type a browser renders and cannot
    execute, and while the table's keys are exactly what the route admits.

    A guard on the table rather than on one spelling: enumerating "not svg"
    would pass the day somebody adds `image/svg+xml` under a different key, or
    `text/html`, or `application/pdf`.
    """

    def test_the_table_and_the_allowlist_are_the_same_set(self):
        """The route checks membership of one and indexes the other. An
        extension in the allowlist with no entry here is a `KeyError`, which is
        a 500 on an ordinary cover request."""
        assert set(covers_router._MEDIA_TYPES) == set(ALLOWED_IMAGE_EXTENSIONS)

    def test_every_served_type_is_an_image(self):
        assert all(media_type.startswith("image/") for media_type in covers_router._MEDIA_TYPES.values())

    def test_no_served_type_is_one_a_browser_treats_as_a_document(self):
        """`image/svg+xml` is the trap: it is an `image/*` and it is also a
        document with script in it, running under this app's own origin and
        CSP. XML and HTML are here because a table is an open thing."""
        assert not any(
            "svg" in media_type or "xml" in media_type or "html" in media_type
            for media_type in covers_router._MEDIA_TYPES.values()
        )


class TestWhatTheRouteDoesWithBytesThatAreNotAnImage:
    """Measured behaviour, pinned so it cannot quietly change.

    `backup._cover_bytes` keeps bytes that are not an image out of the directory
    from now on. It says nothing about a file already on disk from before it, and
    nothing about the label: a cover whose extension disagrees with its bytes is
    written, deliberately, and served under the name's media type. So these pin
    what the response says about a file the route cannot vouch for, which is why
    the route itself needed no defence built into it.

    **The bound**: this is what the headers say, not what a browser does with
    them. No browser runs in this suite. Two different mechanisms are being
    relied on and only one of them is `nosniff`. For a navigation, `nosniff` plus
    an `image/*` type is what stops the response being read as a document. For an
    `<img>`, nothing here matters: it decodes by magic number, which is exactly
    why a mislabelled cover still renders and is kept. What holds in both cases
    is that no type this route can send is scriptable, and that is asserted next
    door in `TestTheMediaTypesAreNotDocuments` rather than inferred here.
    """

    def _served(self, client, admin, covers_dir, body: bytes):
        book_id = _add_book(client, admin, title="Dune", is_private=False)
        (COVERS_DIR / f"{book_id}.jpg").write_bytes(body)
        response = client.get(f"/covers/{book_id}.jpg", headers=admin["headers"])
        assert response.status_code == 200, response.text
        return response

    @pytest.mark.parametrize(
        "body",
        [
            b"<!doctype html><script>alert(document.domain)</script>",
            b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>',
        ],
    )
    def test_it_is_labelled_by_its_name_and_the_browser_is_told_not_to_sniff(
        self, client, admin, covers_dir, body
    ):
        response = self._served(client, admin, covers_dir, body)

        assert response.headers["content-type"] == "image/jpeg"
        assert response.headers["x-content-type-options"] == "nosniff"

    def test_nothing_invites_the_response_to_be_framed(self, client, admin, covers_dir):
        """`frame-ancestors` and `X-Frame-Options` are the two directives a
        non-document response actually enforces about itself, and they refuse
        framing from anywhere.

        **`object-src` is deliberately not asserted here.** It binds the
        document doing the embedding, not the thing embedded, so its presence on
        a cover response decides nothing: what it buys is that an injection in
        this app's own pages cannot `<object>` a cover, and it is asserted where
        that policy is pinned, in `tests/test_middleware.py`. A third party page
        is not bound by our copy of it at all, and what makes a cover inert
        there is the image media type plus `nosniff`.
        """
        response = self._served(client, admin, covers_dir, b"<html></html>")

        assert response.headers["x-frame-options"] == "DENY"
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


class TestTheWelcomeImage:
    """Public while library mode is on, and only while the screen lists it."""

    @pytest.fixture
    def listed(self, client, admin, db, covers_dir) -> str:
        import settings_store
        from enums import SettingKey
        from tests.helpers import image_bytes

        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        answer = client.post(
            "/api/welcome/images",
            files={"file": ("a.png", image_bytes(), "image/png")},
            headers=admin["headers"],
        )
        return str(answer.json()["images"][0]["url"])

    def test_it_is_served_to_a_signed_out_caller_for_good(self, client, listed):
        answer = client.get(listed)

        assert answer.status_code == 200
        assert answer.headers["content-type"] == "image/webp"
        assert answer.headers["cache-control"] == "private, max-age=86400, immutable"

    def test_a_household_is_404(self, client, db, listed):
        import settings_store
        from enums import SettingKey

        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "false")
        assert client.get(listed).status_code == 404

    def test_a_token_the_screen_no_longer_lists_is_404_with_its_file_still_there(self, client, db, listed):
        import settings_store
        from enums import SettingKey

        settings_store.set_json(db, SettingKey.WELCOME_SCREEN, {})

        assert list(COVERS_DIR.glob("welcome_*.webp"))
        assert client.get(listed).status_code == 404
