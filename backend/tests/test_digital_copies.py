"""Where a lendable file may be, how many may borrow it, and what a merge keeps."""

import ast

import pytest

import digital_copies
import settings_store
from digital_copies import Refusal, Refused
from enums import RightsBasis, SettingKey
from models import DigitalCopy
from tests.corpus import application_sources

TREE_GUARDS = {
    "TestOnlyResolveReachesTheStore": ("application_sources",),
}


@pytest.fixture
def store(tmp_path, monkeypatch):
    root = tmp_path / "store"
    root.mkdir()
    (root / "a.epub").write_bytes(b"PK")
    (root / "a.txt").write_bytes(b"x")
    (tmp_path / "outside.epub").write_bytes(b"PK")
    monkeypatch.setenv("LENDING_STORE_DIR", str(root))
    return root


def refusal(store_path: str) -> Refusal:
    with pytest.raises(Refused) as refused:
        digital_copies.resolve(store_path)
    return refused.value.reason


class TestResolve:
    def test_a_file_inside_the_store_resolves(self, store):
        assert digital_copies.resolve("a.epub") == store / "a.epub"

    def test_a_link_out_of_the_store_is_refused(self, store):
        """The containment check reads the resolved path, so a symlink is no way out."""
        (store / "link.epub").symlink_to(store.parent / "outside.epub")
        assert refusal("link.epub") is Refusal.OUTSIDE_THE_STORE

    def test_an_absolute_path_is_refused(self, store):
        assert refusal(str(store.parent / "outside.epub")) is Refusal.OUTSIDE_THE_STORE

    def test_a_file_that_is_not_epub_or_pdf_is_refused(self, store):
        assert refusal("a.txt") is Refusal.NOT_LENDABLE_FORMAT

    def test_a_missing_file_is_refused(self, store):
        assert refusal("b.pdf") is Refusal.NO_SUCH_FILE


class TestConcurrency:
    @pytest.mark.parametrize(
        ("basis", "copies", "expected"),
        [
            (None, None, 0),
            (RightsBasis.PUBLIC_DOMAIN, None, None),
            (RightsBasis.OPEN_LICENCE, None, None),
            (RightsBasis.OWN_WORK, None, None),
            (RightsBasis.LICENSED, 2, 2),
        ],
    )
    def test_the_basis_decides_how_many_borrow_at_once(self, basis, copies, expected):
        copy = DigitalCopy(store_path="a.epub", rights_basis=basis, copies_held=copies)
        assert digital_copies.concurrency(copy) == expected


class TestAMergeKeepsOneFile:
    @pytest.fixture
    def recorded(self, client, admin, db, store):
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")

        def record(book_id: int) -> None:
            body = {"store_path": "a.epub", "rights": {"basis": "own_work"}}
            res = client.put(f"/api/digital-copies/{book_id}", json=body, headers=admin["headers"])
            assert res.status_code == 200

        return record

    def merge(self, client, admin, keeper, loser):
        body = {"book_ids": [keeper["id"], loser["id"]], "keep_id": keeper["id"]}
        assert client.post("/api/books/merge", json=body, headers=admin["headers"]).status_code == 200
        return client.get(f"/api/digital-copies/{keeper['id']}", headers=admin["headers"])

    def test_a_losers_file_moves_to_a_keeper_without_one(self, client, admin, make_book, recorded):
        keeper = make_book(admin["headers"], format="ebook")
        loser = make_book(admin["headers"], format="ebook")
        recorded(loser["id"])
        assert self.merge(client, admin, keeper, loser).json()["book_id"] == keeper["id"]

    def test_the_keepers_own_file_survives(self, client, admin, make_book, recorded, db):
        keeper = make_book(admin["headers"], format="ebook")
        loser = make_book(admin["headers"], format="ebook")
        recorded(keeper["id"])
        recorded(loser["id"])
        self.merge(client, admin, keeper, loser)
        assert [row.book_id for row in db.query(DigitalCopy).all()] == [keeper["id"]]

    def test_a_keeper_that_is_not_an_ebook_takes_no_file(self, client, admin, make_book, recorded, db):
        keeper = make_book(admin["headers"], format="paperback")
        loser = make_book(admin["headers"], format="ebook")
        recorded(loser["id"])
        self.merge(client, admin, keeper, loser)
        assert db.query(DigitalCopy).count() == 0

    def test_a_private_keeper_takes_no_file(self, client, admin, member, make_book, recorded, db):
        """A member's private Book is one no admin route can reach, so the file would be stranded."""
        keeper = make_book(member["headers"], format="ebook", is_private=True)
        loser = make_book(member["headers"], format="ebook")
        recorded(loser["id"])
        self.merge(client, member, keeper, loser)
        assert db.query(DigitalCopy).count() == 0


class TestTheListingIsTheViewersShelf:
    def test_a_file_on_another_members_private_book_is_not_listed(self, admin, member, make_book, db):
        """`page` is rooted at the Shelf: the fourth pass entry in `tests/test_shelf.py` rests on this."""
        shown = make_book(admin["headers"], format="ebook")
        hidden = make_book(member["headers"], format="ebook", is_private=True)
        db.add_all([DigitalCopy(book_id=book["id"], store_path="a.epub") for book in (shown, hidden)])
        db.commit()

        rows, total = digital_copies.page(db, admin["user"]["id"], 0, 10)

        assert ([row.book_id for row in rows], total) == ([shown["id"]], 1)


#: The names that reach the store's root: the function and the variable it reads.
_STORE_NAMES = frozenset({"lending_store_dir", "LENDING_STORE_DIR"})


def _readers_of_the_store(sources: dict[str, str]) -> set[tuple[str, str]]:
    """Each (module, innermost function) naming the store's root, by code rather than prose.

    A docstring mentioning `LENDING_STORE_DIR` is not a reader: only a name, an
    attribute or a string constant equal to one of `_STORE_NAMES` is.
    """
    found: set[tuple[str, str]] = set()

    def visit(node: ast.AST, module: str, function: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node.name
        named = (
            (isinstance(node, ast.Name) and node.id)
            or (isinstance(node, ast.Attribute) and node.attr)
            or (isinstance(node, ast.Constant) and node.value)
        )
        if isinstance(named, str) and named in _STORE_NAMES:
            found.add((module, function))
        for child in ast.iter_child_nodes(node):
            visit(child, module, function)

    for module, source in sources.items():
        visit(ast.parse(source), module, "<module>")
    return found


class TestOnlyResolveReachesTheStore:
    """A stored path is safe only through `_located`'s containment check, since a
    restore writes rows no route checked. So nothing else may hold the root to join
    one onto: a later delivery reading the store goes through `resolve`.
    """

    def test_the_root_is_read_by_the_containment_check_and_the_configured_flag_alone(self):
        assert _readers_of_the_store(application_sources()) == {
            ("config.py", "lending_store_dir"),
            ("digital_copies.py", "store_configured"),
            ("digital_copies.py", "_located"),
        }

    def test_a_join_outside_the_check_is_seen(self):
        planted = "def deliver(copy):\n    return config.lending_store_dir() / copy.store_path\n"
        assert _readers_of_the_store({"delivery.py": planted}) == {("delivery.py", "deliver")}


class TestAnLcpLink:
    """`link_lcp` and what drops a link: the rules, not the route that asks the server."""

    @pytest.fixture
    def put(self, client, admin, db, store):
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        (store / "b.epub").write_bytes(b"PK")

        def put(book_id: int, store_path: str = "a.epub", rights: dict | None = None) -> dict:
            body = {"store_path": store_path, "rights": rights or {"basis": "own_work"}}
            res = client.put(f"/api/digital-copies/{book_id}", json=body, headers=admin["headers"])
            assert res.status_code == 200
            return res.json()

        return put

    @staticmethod
    def link(db, book_id: int, content_id: str = "content-1") -> None:
        copy = db.query(DigitalCopy).filter_by(book_id=book_id).one()
        digital_copies.link_lcp(db, copy, content_id)
        db.commit()

    def test_a_file_with_no_basis_is_refused(self):
        with pytest.raises(Refused) as refused:
            digital_copies.refuse_unlinkable(DigitalCopy(store_path="a.epub"))
        assert refused.value.reason is Refusal.NO_RIGHTS_BASIS

    def test_an_id_another_file_holds_is_refused_and_the_session_goes_on(self, admin, make_book, put, db):
        first, second = (make_book(admin["headers"], format="ebook")["id"] for _ in range(2))
        put(first)
        put(second)
        self.link(db, first)
        other = db.query(DigitalCopy).filter_by(book_id=second).one()

        with pytest.raises(Refused) as refused:
            digital_copies.link_lcp(db, other, "content-1")
        db.commit()

        assert refused.value.reason is Refusal.CONTENT_LINKED_ELSEWHERE
        db.expire_all()
        linked = {row.book_id: row.lcp_content_id for row in db.query(DigitalCopy).all()}
        assert linked == {first: "content-1", second: None}

    def test_a_changed_path_drops_the_link(self, admin, make_book, put, db):
        """The encryption was of the old file, so the link would name the wrong one."""
        book = make_book(admin["headers"], format="ebook")["id"]
        put(book)
        self.link(db, book)
        assert put(book, store_path="b.epub")["lcp_content_id"] is None

    def test_a_changed_basis_on_the_same_path_keeps_the_link(self, admin, make_book, put, db):
        book = make_book(admin["headers"], format="ebook")["id"]
        put(book)
        self.link(db, book)
        assert put(book, rights={"basis": "public_domain"})["lcp_content_id"] == "content-1"

    def test_a_withdrawn_basis_drops_the_link(self, client, admin, make_book, put, db):
        book = make_book(admin["headers"], format="ebook")["id"]
        put(book)
        self.link(db, book)
        body = {"store_path": "a.epub", "rights": None}
        res = client.put(f"/api/digital-copies/{book}", json=body, headers=admin["headers"])
        assert res.json()["lcp_content_id"] is None
