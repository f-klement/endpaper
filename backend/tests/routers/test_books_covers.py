"""Covers on the way in, and the backfill that repairs the ones already here.

A hotlinked cover depends on the image service being up, the URL not rotting,
the pod's egress, every reader's browser and the CSP. Four of those five are
outside this app, so a cover is fetched once and served from here.

The CSV import is why the backfill exists: it never resolved a cover at all, so
a library that arrived that way rendered the placeholder on every book, and
storing covers on the way in would only ever have helped books added later.

The default in this suite is `conftest.offline_covers`, which answers "no cover
to be had", so a book created without one has none. That is the state the
backfill is for, and the tests below patch a working fetch over the top only
where they need one. The fetch itself is exercised for real, against a mocked
transport, in tests/test_covers.py.
"""

from collections.abc import Callable
from typing import Literal

import httpx
import pytest
import respx
from sqlalchemy import event, update
from sqlalchemy.orm import Session

import cover_store
import covers
import database
import folding
import routers.books as books_router
from config import COVERS_DIR
from models import Book, Instance
from tests.helpers import AT_DNB_COVERS, AT_OPEN_LIBRARY_COVERS, JPEG_BYTES, PNG_BYTES


def store_locally(monkeypatch) -> list[int]:
    """Pretend every fetch works, writing the file the real one would.

    The file matters: everything downstream asks the directory rather than the
    column, so a stub that only returned a URL would leave the backfill
    correctly deciding the book still needs one.
    """
    asked: list[int] = []

    def fake(instance_id, isbn, supplied, budget=None):
        asked.append(instance_id)
        (COVERS_DIR / f"{instance_id}.jpg").write_bytes(JPEG_BYTES)
        return f"/covers/{instance_id}.jpg"

    monkeypatch.setattr(covers, "resolve_and_store", fake)
    return asked


@pytest.fixture
def covers_that_store(monkeypatch):
    return store_locally(monkeypatch)


def _instance_of(db, book_id: int) -> int:
    """The instance a book is an item of, which names its cover file."""
    db.expire_all()
    return db.get(Book, book_id).instance_id


def _diverge_the_ids(client, admin, make_book) -> None:
    """Add a book and a copy of it, so the next book's id and its instance's id
    differ. On a fresh database both counters start at one, and an assertion
    that confuses the two would pass by coincidence."""
    first = make_book(admin["headers"], title="Spacer")
    client.post(f"/api/books/{first['id']}/copies", json={}, headers=admin["headers"])


class TestAddingABook:
    def test_the_cover_is_stored_rather_than_hotlinked(
        self, client, admin, make_book, covers_dir, covers_that_store, db
    ):
        _diverge_the_ids(client, admin, make_book)
        book = make_book(admin["headers"], cover_url="https://covers.openlibrary.org/b/isbn/x-L.jpg")
        assert book["cover_url"] == f"/covers/{book['id']}.jpg"
        assert _instance_of(db, book["id"]) in cover_store.instance_ids()

    def test_it_runs_after_the_row_exists(self, client, admin, make_book, covers_dir, covers_that_store, db):
        """The file is named by the instance's id, so there is nothing to name
        until the insert has happened."""
        book = make_book(admin["headers"], isbn="9780441013593")
        assert covers_that_store == [_instance_of(db, book["id"])]

    def test_a_book_no_image_service_has_keeps_no_cover(self, client, admin, make_book, covers_dir):
        book = make_book(admin["headers"], isbn="9780441013593")
        assert book["cover_url"] is None

    def test_the_bytes_are_served_from_here(
        self, client, admin, make_book, covers_dir, covers_that_store, db
    ):
        _diverge_the_ids(client, admin, make_book)
        book = make_book(admin["headers"], isbn="9780441013593")

        res = client.get(book["cover_url"], headers=admin["headers"])

        assert res.status_code == 200
        assert res.headers["content-type"] == "image/jpeg"
        assert res.content == JPEG_BYTES


class TestBackfill:
    def test_it_reports_the_books_it_could_not_fix(self, client, admin, make_book, covers_dir):
        make_book(admin["headers"], title="A")
        make_book(admin["headers"], title="B")

        body = client.post("/api/books/covers/backfill", headers=admin["headers"]).json()

        assert body == {
            "examined": 2,
            "stored": 0,
            "unreachable": 0,
            "still_missing": 2,
            "remaining": 0,
            "next_after_id": 0,
        }

    def test_a_cover_it_resolved_but_could_not_download_is_its_own_count(
        self, client, admin, make_book, covers_dir, monkeypatch
    ):
        """With no egress every book lands here. Folding it into either of the
        other two counts reports a clean no-op in exactly the situation this
        feature exists for."""
        remote = "https://covers.openlibrary.org/b/isbn/x-L.jpg"
        monkeypatch.setattr(
            covers,
            "resolve_and_store",
            lambda book_id, isbn, supplied, budget=None: remote,
        )
        make_book(admin["headers"], title="A")

        body = client.post("/api/books/covers/backfill", headers=admin["headers"]).json()

        assert body["unreachable"] == 1
        assert body["stored"] == 0
        assert body["still_missing"] == 0

    def test_it_stores_a_cover_for_a_book_that_had_none(
        self, client, admin, make_book, covers_dir, monkeypatch, db
    ):
        book = make_book(admin["headers"], title="A")
        store_locally(monkeypatch)

        body = client.post("/api/books/covers/backfill", headers=admin["headers"]).json()

        assert body["stored"] == 1
        assert body["still_missing"] == 0
        instance = _instance_of(db, book["id"])
        listed = client.get(f"/api/books/{book['id']}", headers=admin["headers"]).json()
        assert listed["cover_url"] == f"/covers/{instance}.jpg"
        assert client.get(f"/covers/{instance}.jpg", headers=admin["headers"]).content == JPEG_BYTES

    def test_a_cover_this_app_already_holds_is_left_out(
        self, client, admin, make_book, covers_dir, monkeypatch
    ):
        """A stored cover is a file on this volume. It is not what rots, and
        re-fetching every run would be the backfill's whole cost for nothing.
        This is also what makes the backfill safe to press twice."""
        make_book(admin["headers"], title="A")
        store_locally(monkeypatch)
        client.post("/api/books/covers/backfill", headers=admin["headers"])

        second = client.post("/api/books/covers/backfill", headers=admin["headers"]).json()

        assert second["examined"] == 0

    def test_it_never_touches_another_members_private_book(
        self, client, admin, member, make_book, covers_dir
    ):
        """`visible_to` has no admin bypass, so an admin-only backfill could
        never repair these. Each member repairs their own shelf instead."""
        make_book(member["headers"], title="Theirs", is_private=True)

        body = client.post("/api/books/covers/backfill", headers=admin["headers"]).json()

        assert body["examined"] == 0

    def test_it_needs_a_signed_in_member(self, client):
        assert client.post("/api/books/covers/backfill").status_code == 401

    def test_the_batch_is_bounded_and_the_rest_reported(
        self, client, admin, make_book, covers_dir, monkeypatch
    ):
        """The run holds an HTTP request open while it fetches, so it stops at
        a batch and says how many are left rather than timing out."""
        import routers.books as books_router

        first = make_book(admin["headers"], title="A")
        make_book(admin["headers"], title="B")
        monkeypatch.setattr(books_router, "MAX_BACKFILL_BOOKS", 1)

        body = client.post("/api/books/covers/backfill", headers=admin["headers"]).json()

        assert body["examined"] == 1
        assert body["remaining"] == 1
        assert body["next_after_id"] == first["id"]

    def test_the_second_run_carries_on_past_the_first(
        self, client, admin, make_book, covers_dir, monkeypatch
    ):
        """Without the cursor a book that cannot be fixed stays at the front of
        every run for ever, and the counter stops moving. Roughly a fifth of any
        batch is permanently unfixable, and a pod with no egress is all of it."""
        import routers.books as books_router

        make_book(admin["headers"], title="A")
        second = make_book(admin["headers"], title="B")
        monkeypatch.setattr(books_router, "MAX_BACKFILL_BOOKS", 1)

        first_run = client.post("/api/books/covers/backfill", headers=admin["headers"]).json()
        second_run = client.post(
            "/api/books/covers/backfill",
            params={"after_id": first_run["next_after_id"]},
            headers=admin["headers"],
        ).json()

        assert second_run["examined"] == 1
        assert second_run["remaining"] == 0
        assert second_run["next_after_id"] == 0
        assert second["id"] > first_run["next_after_id"]

    def test_a_cursor_too_large_for_the_database_is_refused_not_a_500(self, client, admin, covers_dir):
        """Python ints have no ceiling and SQLite's do, so an unbounded `int`
        query parameter reaches the driver and raises `OverflowError`, which
        lands in the unhandled-exception handler: a bad request classed as a bug
        in our own code. Every other numeric query in this tree is bounded at
        both ends."""
        res = client.post(
            "/api/books/covers/backfill",
            params={"after_id": "9999999999999999999999"},
            headers=admin["headers"],
        )

        assert res.status_code == 422

    def test_reaching_the_end_resets_the_cursor(self, client, admin, make_book, covers_dir):
        """So pressing again starts over and re-tries the ones that failed,
        which may since have become fixable."""
        make_book(admin["headers"], title="A")

        body = client.post("/api/books/covers/backfill", headers=admin["headers"]).json()

        assert body["remaining"] == 0
        assert body["next_after_id"] == 0

    def test_pressing_it_repeatedly_is_rate_limited(self, client, admin, make_book, covers_dir):
        """One run fetches up to a hundred images from two free public services,
        and it is the call somebody presses again while the first is running."""
        for _ in range(6):
            client.post("/api/books/covers/backfill", headers=admin["headers"])

        res = client.post("/api/books/covers/backfill", headers=admin["headers"])

        assert res.status_code == 429


def _give_a_cover(db, covers_dir, book_id: int, data: bytes = JPEG_BYTES) -> int:
    """Put a cover file behind a book's instance and point its column at it.
    Answers the instance id, which names the file."""
    book = db.get(Book, book_id)
    instance = book.instance_id
    extension = "png" if data == PNG_BYTES else "jpg"
    (covers_dir / f"{instance}.{extension}").write_bytes(data)
    book.cover_url = f"/covers/{instance}.{extension}"
    db.commit()
    return instance


def _merge(client, admin, keeper, loser):
    return client.post(
        "/api/books/merge",
        json={"book_ids": [keeper["id"], loser["id"]], "keep_id": keeper["id"]},
        headers=admin["headers"],
    )


class TestTheDirectoryDoesNotDriftFromTheDatabase:
    """Files are what a database row does not carry with it, which is the
    standing cost of holding covers on disk. The file is named by the instance,
    so it goes when the instance does: with the last item that holds it."""

    def test_purging_the_last_copy_deletes_its_instances_cover(
        self, client, admin, make_book, covers_dir, db
    ):
        """A cover whose instance is gone is dead bytes no query will ever find,
        and where SQLite can still issue the id again (one freed before revision
        0850786d1753, or on a downgraded database), the next instance would
        inherit this."""
        _diverge_the_ids(client, admin, make_book)
        book = make_book(admin["headers"], title="A")
        instance = _give_a_cover(db, covers_dir, book["id"])

        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])
        client.delete(f"/api/books/{book['id']}/permanent", headers=admin["headers"])

        assert instance not in cover_store.instance_ids()

    def test_purging_a_book_leaves_the_instance_its_id_names(self, client, admin, make_book, covers_dir, db):
        """A Book id names no cover file, so a purge removing `<book id>.<ext>`
        would blank whichever instance holds that number. The ids are arranged
        so the purged book's id is the other book's instance id."""
        _diverge_the_ids(client, admin, make_book)
        purged = make_book(admin["headers"], title="A")
        other = make_book(admin["headers"], title="B")
        _give_a_cover(db, covers_dir, purged["id"])
        others = _give_a_cover(db, covers_dir, other["id"], PNG_BYTES)
        assert others == purged["id"]

        client.delete(f"/api/books/{purged['id']}", headers=admin["headers"])
        client.delete(f"/api/books/{purged['id']}/permanent", headers=admin["headers"])

        assert cover_store.instance_ids() == {others}

    def test_purging_one_copy_keeps_the_cover_the_other_shows(self, client, admin, make_book, covers_dir, db):
        book = make_book(admin["headers"], title="A")
        copy = client.post(f"/api/books/{book['id']}/copies", json={}, headers=admin["headers"]).json()
        instance = _give_a_cover(db, covers_dir, book["id"])

        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])
        client.delete(f"/api/books/{book['id']}/permanent", headers=admin["headers"])

        assert cover_store.instance_ids() == {instance}
        shown = client.get(f"/api/books/{copy['id']}", headers=admin["headers"]).json()["cover_url"]
        assert client.get(shown, headers=admin["headers"]).content == JPEG_BYTES

    def test_emptying_the_trash_deletes_them_too(self, client, admin, make_book, covers_dir, db):
        book = make_book(admin["headers"], title="A")
        _give_a_cover(db, covers_dir, book["id"])
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])

        client.delete("/api/books/trash", headers=admin["headers"])

        assert cover_store.instance_ids() == set()

    def test_trashing_a_book_keeps_its_cover(self, client, admin, make_book, covers_dir, db):
        """A trashed book can be restored, and restoring one to a placeholder
        would be a delete that half happened."""
        book = make_book(admin["headers"], title="A")
        instance = _give_a_cover(db, covers_dir, book["id"])

        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])

        assert cover_store.instance_ids() == {instance}

    def test_merging_carries_a_losing_instances_cover(self, client, admin, make_book, covers_dir, db):
        """The keeper's instance takes the loser's cover, whose file goes with
        the losing instance on the commit. The bytes are written under the
        keeper's instance first, or the keeper names a file that is gone."""
        _diverge_the_ids(client, admin, make_book)
        keeper = make_book(admin["headers"], title="Dune")
        loser = make_book(admin["headers"], title="Dune")
        _give_a_cover(db, covers_dir, loser["id"], PNG_BYTES)
        kept = _instance_of(db, keeper["id"])

        res = _merge(client, admin, keeper, loser)

        assert res.status_code == 200, res.text
        assert cover_store.instance_ids() == {kept}
        assert covers.unversioned(res.json()["cover_url"]) == f"/covers/{keeper['id']}.png"
        assert client.get(res.json()["cover_url"], headers=admin["headers"]).content == PNG_BYTES

    def test_merging_carries_a_cover_whose_url_carries_a_version(
        self, client, admin, make_book, covers_dir, db
    ):
        """An uploaded cover's URL carries `?v=`, so a merge comparing it whole
        with a file name would miss that it names the losing instance's file."""
        keeper = make_book(admin["headers"], title="Dune")
        loser = make_book(admin["headers"], title="Dune")
        client.post(
            f"/api/books/{loser['id']}/cover",
            files={"file": ("cover.jpg", JPEG_BYTES, "image/jpeg")},
            headers=admin["headers"],
        )
        kept = _instance_of(db, keeper["id"])

        res = _merge(client, admin, keeper, loser)

        assert res.status_code == 200, res.text
        assert cover_store.instance_ids() == {kept}
        assert covers.unversioned(res.json()["cover_url"]) == f"/covers/{keeper['id']}.jpg"

    def test_a_failed_carry_clears_the_cover_rather_than_the_merge(
        self, client, admin, make_book, covers_dir, db, monkeypatch
    ):
        """A write that fails must not leave the keeper naming a file under its
        instance that nobody wrote. Patched on `cover_store.write`, which
        `write_over` calls."""
        keeper = make_book(admin["headers"], title="Dune")
        loser = make_book(admin["headers"], title="Dune")
        _give_a_cover(db, covers_dir, loser["id"])

        def full_disk(instance_id, data):
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(cover_store, "write", full_disk)

        res = _merge(client, admin, keeper, loser)

        assert res.status_code == 200, res.text
        assert res.json()["cover_url"] is None

    def test_merging_deletes_a_cover_it_did_not_keep(self, client, admin, make_book, covers_dir, db):
        keeper = make_book(admin["headers"], title="Dune")
        loser = make_book(admin["headers"], title="Dune")
        kept = _give_a_cover(db, covers_dir, keeper["id"])
        _give_a_cover(db, covers_dir, loser["id"])

        _merge(client, admin, keeper, loser)

        assert cover_store.instance_ids() == {kept}

    def test_merging_never_carries_the_file_of_an_instance_it_does_not_take(
        self, client, admin, member, make_book, covers_dir, db
    ):
        """A held URL names an instance id, so a keeper naming another member's
        private instance would copy that cover under its own. Set on the row,
        since `BookCreate` refuses a held URL."""
        diary = make_book(member["headers"], title="A diary", is_private=True)
        private = _give_a_cover(db, covers_dir, diary["id"], PNG_BYTES)
        keeper = make_book(admin["headers"], title="Dune")
        loser = make_book(admin["headers"], title="Dune")
        db.get(Book, keeper["id"]).cover_url = f"/covers/{private}.png"
        db.commit()

        res = _merge(client, admin, keeper, loser)

        assert res.status_code == 200, res.text
        assert res.json()["cover_url"] is None
        assert cover_store.instance_ids() == {private}

    def test_merging_versions_the_keepers_own_cover_again_for_a_copy_it_moves(
        self, client, admin, make_book, covers_dir, db
    ):
        """A copy of the losing instance moves onto the keeper's and keeps
        showing its own path (Q225), so an unchanged URL would let a browser
        keep the losing cover."""
        keeper = make_book(admin["headers"], title="Dune")
        loser = make_book(admin["headers"], title="Dune")
        copy = client.post(f"/api/books/{loser['id']}/copies", json={}, headers=admin["headers"]).json()
        _give_a_cover(db, covers_dir, keeper["id"], JPEG_BYTES + b"keeper")
        _give_a_cover(db, covers_dir, loser["id"])
        before = client.get(f"/api/books/{copy['id']}", headers=admin["headers"]).json()["cover_url"]

        _merge(client, admin, keeper, loser)

        after = client.get(f"/api/books/{copy['id']}", headers=admin["headers"]).json()["cover_url"]
        assert covers.unversioned(after) == covers.unversioned(before)
        assert after != before
        assert client.get(after, headers=admin["headers"]).content == JPEG_BYTES + b"keeper"

    def test_the_backfill_re_fetches_a_cover_url_with_no_file_behind_it(
        self, client, admin, make_book, covers_dir, monkeypatch, db
    ):
        """Trusting the column here is what would let a book claim a cover it
        does not have, for good."""
        store_locally(monkeypatch)
        book = make_book(admin["headers"], title="A")
        client.post("/api/books/covers/backfill", headers=admin["headers"])
        instance = _instance_of(db, book["id"])
        (covers_dir / f"{instance}.jpg").unlink()

        body = client.post("/api/books/covers/backfill", headers=admin["headers"]).json()

        assert body["examined"] == 1
        assert body["stored"] == 1
        assert cover_store.instance_ids() == {instance}


class CommitRefused(Exception):
    """The failure a test injects between a removal being enqueued and the
    commit that would settle it."""


#: Where a session records that a flush carried the change a test refuses.
_FLUSHED_THE_CHANGE = "refuse_commits_flushed_the_change"


@pytest.fixture
def refuse_commits():
    """Arm, after the arrangement has committed, a refusal of the commit that
    carries a change to a Book or an instance: its deletion by default, or `kind="dirty"` for
    an update to its row.

    A `before_commit` listener raising stands for any raise between a removal
    being enqueued and its commit: a deadlock, a constraint the flush trips, a
    409 a later step decides on. **Every other commit goes through.** Refusing
    all of them would let a commit landing before the removal, in the route
    body or the identity path, take the refusal with nothing changed, and each
    arm would pass without reaching the removal. A route that never reaches
    the change answers 2xx instead, which reddens the arm's 500.

    `after_flush` records the change, because a merge and a trashed holder purge
    flush before they commit, which empties `session.deleted` by then. Removed
    at teardown so no other test inherits the listeners.
    """
    armed: list[tuple[str, Callable[..., None]]] = []

    def arm(kind: Literal["deleted", "dirty"] = "deleted") -> None:
        def carries_it(session):
            return any(isinstance(row, (Book, Instance)) for row in getattr(session, kind))

        def record(session, _flush_context):
            if carries_it(session):
                session.info[_FLUSHED_THE_CHANGE] = True

        def forget(session, transaction):
            if transaction.parent is None:
                session.info.pop(_FLUSHED_THE_CHANGE, None)

        def refuse(session):
            if session.info.get(_FLUSHED_THE_CHANGE) or carries_it(session):
                raise CommitRefused

        for name, listener in (
            ("after_flush", record),
            ("after_transaction_end", forget),
            ("before_commit", refuse),
        ):
            event.listen(Session, name, listener)
            armed.append((name, listener))

    yield arm
    for name, listener in armed:
        event.remove(Session, name, listener)


@pytest.mark.answers_500(raises=(CommitRefused,))
class TestARaiseInTheBodyRunsNoTail:
    """A cover removal waits for the commit, so a request that fails before it
    leaves the file behind the row the rollback kept.

    The defect `_purge`'s docstring records: run before the commit, the unlink
    survives the rollback, and the member keeps a book whose `cover_url` names
    a file that is gone. One test per route that removes a cover, because each
    reaches the removal by its own path.
    """

    def test_purging_one_book(self, client, admin, make_book, covers_dir, db, refuse_commits):
        book = make_book(admin["headers"], title="A")
        instance = _give_a_cover(db, covers_dir, book["id"])
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])
        refuse_commits()

        res = client.delete(f"/api/books/{book['id']}/permanent", headers=admin["headers"])

        assert res.status_code == 500
        assert db.get(Book, book["id"]) is not None
        assert cover_store.instance_ids() == {instance}

    def test_emptying_the_trash(self, client, admin, make_book, covers_dir, db, refuse_commits):
        books = [make_book(admin["headers"], title=title) for title in ("A", "B")]
        held = set()
        for book in books:
            held.add(_give_a_cover(db, covers_dir, book["id"]))
            client.delete(f"/api/books/{book['id']}", headers=admin["headers"])
        refuse_commits()

        res = client.delete("/api/books/trash", headers=admin["headers"])

        assert res.status_code == 500
        assert all(db.get(Book, book["id"]) is not None for book in books)
        assert cover_store.instance_ids() == held

    def test_re_adding_a_trashed_isbn(self, client, admin, make_book, covers_dir, db, refuse_commits):
        """The add purges the caller's own trashed holder of the ISBN first."""
        book = make_book(admin["headers"], title="Dune", isbn="9780441013593")
        instance = _give_a_cover(db, covers_dir, book["id"])
        client.delete(f"/api/books/{book['id']}", headers=admin["headers"])
        refuse_commits()

        res = client.post(
            "/api/books/scan",
            json={"title": "Dune", "isbn": "9780441013593"},
            headers=admin["headers"],
        )

        assert res.status_code == 500
        assert db.get(Book, book["id"]) is not None
        assert cover_store.instance_ids() == {instance}

    def test_merging(self, client, admin, make_book, covers_dir, db, refuse_commits):
        """The losing instance's file goes only with its committed sweep, and
        the bytes written under the keeper's instance go with the rollback."""
        keeper = make_book(admin["headers"], title="Dune")
        loser = make_book(admin["headers"], title="Dune")
        losing = _give_a_cover(db, covers_dir, loser["id"])
        refuse_commits()

        res = client.post(
            "/api/books/merge",
            json={"book_ids": [keeper["id"], loser["id"]], "keep_id": keeper["id"]},
            headers=admin["headers"],
        )

        assert res.status_code == 500
        assert db.get(Book, loser["id"]) is not None
        assert cover_store.instance_ids() == {losing}

    def test_replacing_a_cover_in_another_format(
        self, client, admin, make_book, covers_dir, db, refuse_commits
    ):
        """The upload's sweep of the old format is a removal like the others."""
        book = make_book(admin["headers"], title="Dune")
        instance = _give_a_cover(db, covers_dir, book["id"])
        refuse_commits(kind="dirty")

        res = client.post(
            f"/api/books/{book['id']}/cover",
            files={"file": ("cover.png", PNG_BYTES, "image/png")},
            headers=admin["headers"],
        )

        assert res.status_code == 500
        db.expire_all()
        assert db.get(Book, book["id"]).cover_url == f"/covers/{instance}.jpg"
        assert cover_store.on_disk(instance) == {covers_dir / f"{instance}.jpg"}

    def test_replacing_a_cover_in_the_same_format(
        self, client, admin, make_book, covers_dir, db, refuse_commits
    ):
        """The upload wrote over the file the surviving row names, so removing
        the new file on the rollback would leave that row with none."""
        book = make_book(admin["headers"], title="Dune")
        instance = _give_a_cover(db, covers_dir, book["id"])
        refuse_commits(kind="dirty")

        res = client.post(
            f"/api/books/{book['id']}/cover",
            files={"file": ("cover.jpg", JPEG_BYTES, "image/jpeg")},
            headers=admin["headers"],
        )

        assert res.status_code == 500
        assert (covers_dir / f"{instance}.jpg").is_file()

    def test_swapping_in_an_image_of_the_same_format_puts_the_old_cover_back(
        self, client, admin, make_book, covers_dir, db, refuse_commits
    ):
        """The old cover was kept only as the further image the rollback
        removes, so leaving the new bytes under the name lost it outright."""
        book = make_book(admin["headers"], title="Dune")
        instance = _give_a_cover(db, covers_dir, book["id"])
        image = client.post(
            f"/api/books/{book['id']}/cover-images",
            files={"file": ("back.jpg", JPEG_BYTES + b"back", "image/jpeg")},
            headers=admin["headers"],
        ).json()[0]
        refuse_commits(kind="dirty")

        res = client.put(
            f"/api/books/{book['id']}/cover-images/{image['id']}/shelf", headers=admin["headers"]
        )

        assert res.status_code == 500
        assert (covers_dir / f"{instance}.jpg").read_bytes() == JPEG_BYTES
        slots = {
            path.name for path in covers_dir.iterdir() if path.name.startswith(cover_store.IMAGE_SLOT_PREFIX)
        }
        assert slots == {f"{cover_store.IMAGE_SLOT_PREFIX}{image['id']}.jpg"}


def download_a_png(monkeypatch) -> None:
    """The real `resolve_and_store` over a download that always answers a PNG."""
    from tests.conftest import REAL_RESOLVE_AND_STORE

    monkeypatch.setattr(covers, "resolve_and_store", REAL_RESOLVE_AND_STORE)
    monkeypatch.setattr(covers, "download", lambda url, deadline=None: PNG_BYTES)


_REMOTE = "https://covers.openlibrary.org/b/isbn/x-L.jpg"


@pytest.mark.answers_500(raises=(CommitRefused,))
class TestACoverWrittenForARowThatNeverCommitsGoes:
    """A file named by instance id that no committed row names is one the next
    read picks up: the backfill skips the book for having a file, and
    `cover_bytes` hands it to a merge. One test per route that writes a
    cover before its commit, because each reaches the write by its own path."""

    def test_adding_a_book(self, client, admin, covers_dir, monkeypatch, refuse_commits):
        download_a_png(monkeypatch)
        refuse_commits(kind="dirty")

        res = client.post(
            "/api/books", json={"title": "Dune", "cover_url": _REMOTE}, headers=admin["headers"]
        )

        assert res.status_code == 500
        assert cover_store.instance_ids() == set()

    def test_the_backfill(self, client, admin, make_book, covers_dir, monkeypatch, refuse_commits):
        make_book(admin["headers"], title="Dune", cover_url=_REMOTE)
        download_a_png(monkeypatch)
        refuse_commits(kind="dirty")

        res = client.post("/api/books/covers/backfill", headers=admin["headers"])

        assert res.status_code == 500
        assert cover_store.instance_ids() == set()


class TestAPrivateCopyCannotReplaceACoverOthersSee:
    """The cover is part of the description an instance's items share, so a
    private copy of an instance somebody else sees may not replace it. Refused
    before the write, because a 409's rollback does not put back bytes written
    over the instance's file."""

    @staticmethod
    def _a_private_copy_of_a_public_book(client, admin, make_book) -> dict:
        book = make_book(admin["headers"], title="Dune")
        copy = client.post(f"/api/books/{book['id']}/copies", json={}, headers=admin["headers"]).json()
        client.patch(f"/api/books/{copy['id']}/privacy", json={"is_private": True}, headers=admin["headers"])
        return copy

    def test_an_upload_is_refused_with_no_file_written(self, client, admin, make_book, covers_dir):
        copy = self._a_private_copy_of_a_public_book(client, admin, make_book)

        res = client.post(
            f"/api/books/{copy['id']}/cover",
            files={"file": ("cover.png", PNG_BYTES, "image/png")},
            headers=admin["headers"],
        )

        assert res.status_code == 409, res.text
        assert cover_store.instance_ids() == set()

    def test_a_swap_is_refused_with_no_file_written(self, client, admin, make_book, covers_dir, db):
        copy = self._a_private_copy_of_a_public_book(client, admin, make_book)
        instance = _give_a_cover(db, covers_dir, copy["id"])
        image = client.post(
            f"/api/books/{copy['id']}/cover-images",
            files={"file": ("back.png", PNG_BYTES, "image/png")},
            headers=admin["headers"],
        ).json()[0]

        res = client.put(
            f"/api/books/{copy['id']}/cover-images/{image['id']}/shelf", headers=admin["headers"]
        )

        assert res.status_code == 409, res.text
        assert cover_store.on_disk(instance) == {covers_dir / f"{instance}.jpg"}
        assert (covers_dir / f"{instance}.jpg").read_bytes() == JPEG_BYTES


class TestAMemberCannotChooseWhereTheServerConnects:
    """`cover_url` is member input on `BookCreate`, and adding a book makes the
    server fetch it. Without a host check that is an authenticated caller
    pointing the pod at any address it likes.

    These bypass the `offline_covers` autouse fixture on purpose: it stubs
    `resolve_and_store` out, so a test that left it in place would pass without
    exercising the path at all.
    """

    @pytest.fixture(autouse=True)
    def real_fetches(self, monkeypatch):
        from tests.conftest import REAL_RESOLVE_AND_STORE

        monkeypatch.setattr(covers, "resolve_and_store", REAL_RESOLVE_AND_STORE)

    def test_a_supplied_url_on_an_unlisted_host_is_never_requested(self, client, admin, covers_dir):
        """respx fails the test on any unmocked request, and nothing is mocked."""
        with respx.mock:
            res = client.post(
                "/api/books",
                json={"title": "Dune", "cover_url": "https://evil.test/x.jpg"},
                headers=admin["headers"],
            )

        assert res.status_code == 201
        # Still stored as a hotlink: `storable` governs what a browser may be
        # pointed at and has to keep admitting any https URL, because that is
        # the fallback when a download fails. What it must not do is make this
        # server connect to it.
        assert res.json()["cover_url"] == "https://evil.test/x.jpg"
        assert cover_store.instance_ids() == set()

    def test_a_redirect_into_private_space_is_refused_rather_than_followed(self, client, admin, covers_dir):
        with respx.mock(assert_all_called=False) as mock:
            mock.get(url__startswith=AT_OPEN_LIBRARY_COVERS).mock(
                return_value=httpx.Response(302, headers={"location": "http://10.0.0.1/x.jpg"})
            )
            mock.get(url__startswith=AT_DNB_COVERS).mock(return_value=httpx.Response(404))
            res = client.post(
                "/api/books",
                json={
                    "title": "Dune",
                    "cover_url": "https://covers.openlibrary.org/b/isbn/x-L.jpg",
                },
                headers=admin["headers"],
            )

        assert res.status_code == 201
        assert cover_store.instance_ids() == set()


class TestACoverFailureNeverFailsTheRequest:
    """`_create_book` commits the row before the cover work runs, so a raise
    there is a 500 on an add that in fact saved the book. In the backfill it
    would be one poisoned row taking the run down for every member.

    Kept in `covers.resolve_and_store` rather than at each call site: it is the
    single entry point both paths use, and a guard per caller is a guard the
    next caller forgets.
    """

    @pytest.fixture(autouse=True)
    def a_cover_path_that_explodes(self, monkeypatch):
        def boom(*args, **kwargs):
            raise RuntimeError("something nobody predicted")

        monkeypatch.setattr(covers, "store", boom)
        monkeypatch.setattr(covers, "resolve", boom)
        from tests.conftest import REAL_RESOLVE_AND_STORE

        monkeypatch.setattr(covers, "resolve_and_store", REAL_RESOLVE_AND_STORE)

    def test_the_book_is_still_added(self, client, admin, covers_dir):
        res = client.post(
            "/api/books",
            json={
                "title": "Dune",
                "cover_url": "https://covers.openlibrary.org/b/isbn/x-L.jpg",
            },
            headers=admin["headers"],
        )

        assert res.status_code == 201
        assert res.json()["title"] == "Dune"

    def test_the_backfill_still_answers(self, client, admin, make_book, covers_dir):
        make_book(admin["headers"], title="A", isbn="9780441013593")

        res = client.post("/api/books/covers/backfill", headers=admin["headers"])

        assert res.status_code == 200
        assert res.json()["still_missing"] == 1

    def test_one_poisoned_book_does_not_take_the_run_down(self, client, admin, make_book, covers_dir, db):
        """A member could store `https://books.google.com:99999/x.jpg`, which
        `storable` admits because it only tests the scheme."""
        make_book(admin["headers"], title="Poison")
        db.query(Instance).update({"cover_url": "https://books.google.com:99999/x.jpg"})
        db.commit()
        make_book(admin["headers"], title="Fine")

        res = client.post("/api/books/covers/backfill", headers=admin["headers"])

        assert res.status_code == 200
        assert res.json()["examined"] == 2


class TestAnUploadWritesUnderTheInstanceTheHoldFound:
    """A merge may move the Book onto the keeper's instance while the upload
    waits on its hold, so the file goes under the instance read after it.
    Emulated by moving the Book inside the hold."""

    def test_the_file_goes_under_the_instance_the_book_was_moved_to(
        self, client, admin, make_book, covers_dir, db, monkeypatch
    ):
        book = make_book(admin["headers"], title="Dune")
        keeper = _instance_of(db, make_book(admin["headers"], title="Dune")["id"])
        held = database.hold_book_ceilings

        def moved_while_waiting(session, *book_ids):
            # Not synchronised, as another session's write is not: the loaded
            # Book keeps the instance it was read with.
            moved = update(Book).where(Book.id == book["id"]).values(instance_id=keeper)
            session.execute(moved.execution_options(synchronize_session=False))
            return held(session, *book_ids)

        monkeypatch.setattr(books_router, "hold_book_ceilings", moved_while_waiting)

        res = client.post(
            f"/api/books/{book['id']}/cover",
            files={"file": ("cover.png", PNG_BYTES, "image/png")},
            headers=admin["headers"],
        )

        assert res.status_code == 200, res.text
        assert cover_store.instance_ids() == {keeper}


class TestAMergeCarriesTheCoverOfTheInstancesTheHoldFound:
    """Another merge may move a loser onto a third instance while this one
    waits on its hold, so the instances it takes are read under the hold.
    Emulated by moving the loser inside the hold."""

    def test_the_cover_of_the_instance_a_loser_was_moved_to_is_carried(
        self, client, admin, make_book, covers_dir, db, monkeypatch
    ):
        keeper = make_book(admin["headers"], title="Dune")
        loser = make_book(admin["headers"], title="Dune")
        other = make_book(admin["headers"], title="Dune")
        moved_to = _give_a_cover(db, covers_dir, other["id"], PNG_BYTES)
        kept = _instance_of(db, keeper["id"])
        held = database.hold_book_ceilings

        def moved_while_waiting(session, *book_ids):
            # Not synchronised, as another session's write is not.
            moved = update(Book).where(Book.id == loser["id"]).values(instance_id=moved_to)
            session.execute(moved.execution_options(synchronize_session=False))
            return held(session, *book_ids)

        monkeypatch.setattr(folding, "hold_book_ceilings", moved_while_waiting)

        res = _merge(client, admin, keeper, loser)

        assert res.status_code == 200, res.text
        assert cover_store.instance_ids() == {kept}
        assert client.get(res.json()["cover_url"], headers=admin["headers"]).content == PNG_BYTES
