"""Who may be told a collection exists, and the rule that nothing else decides it.

The behaviour a member sees is pinned in `tests/routers/test_collections.py`
and `tests/routers/test_books_collections.py`, beside the routes that serve it.
What is here is the cross module rule: `shelving.Shelving` is the only place
this question is answered, and every other read of the table is classified with
a reason.
"""

import ast
from typing import Final

from tests.corpus import application_sources
from tests.test_shelf import ARCHIVE_TABLES_DECLARATION, _book_owned_offences, _statement_at
from tests.test_tags import _reaches_private

TREE_GUARDS = {
    "TestNothingElseDecidesWhoMayBeToldACollectionExists": ("application_sources",),
}

#: The guards here a builder runs before each commit, the structural run (`corpus.py`).
STRUCTURAL_GUARDS = ("TestNothingElseDecidesWhoMayBeToldACollectionExists",)

#: The entity, as the shared pass takes it. One name, resolved to
#: `models.Collection` per module rather than matched as text: the standard
#: library's `collections.abc.Collection` is the same seven letters, five
#: modules outside the tests bind it, and `_entity_aliases` is where that is
#: settled.
COLLECTION: Final = frozenset({"Collection"})

#: Every read of `Collection` **the fourth pass reports**, and why that one is
#: safe.
#:
#: Not every read there is. Five families sit outside it, named rather than
#: armed. **The first three have a live member and the bullet names it; the
#: last two have none and say so**, because a family with no live member is the
#: one nobody notices acquiring its first:
#:
#: * `backup.py` reads the table through a runtime bound name, so the whole
#:   table is dumped and the read itself names nothing. The `_TABLES`
#:   declaration naming `Collection` is an entry below; the read is not. Safe
#:   because the route is admin only, which `tests/test_shelf.py` asserts
#:   separately, and unfiltered on purpose because an archive missing rows
#:   restores a library missing them.
#: * `Book.collection_id` is a column of `books`, not of this table. It is the
#:   shelf rule's, not this one's, and it is why the CSV export's
#:   `book.collection.name` is reported nowhere: the rows come off a Shelf and
#:   the name is reached through a relationship attribute.
#: * Where the rows **go**. The pass matches a statement that reads the entity
#:   and says nothing about what the caller does with the result, which is why
#:   the arm over the reader's private state exists beside it.
#: * **A root name bound from outside this backend.** `_entity_aliases`
#:   subtracts a bare `Collection` imported from anywhere the backend corpus
#:   does not hold, because `collections.abc.Collection` is the same seven
#:   letters, so such a module is unreportable for this entity. **No live
#:   member**, measured 2026-09-30: the five modules that lose the alias,
#:   `custom_fields.py`, `lending.py`, `metadata.py`, `reading.py` and
#:   `shelf.py`, all bind the typing protocol and none reads this table by
#:   that name; `shelf.py` reads it as `CollectionRow`, which is reported.
#:   **This family was far wider until 2026-09-30 and did have live members.**
#:   The subtraction was keyed on the import not being from `models`, so
#:   `from shelving import Collection` struck the name out and left a whole
#:   module unreportable with nothing red. That is closed; what is left is the
#:   deliberate false refusal.
#: * **Raw SQL the grammar does not recognise.** Every string literal is read
#:   as SQL by `tests/test_shelf.py::_raw_sql_naming`, whose docstring says
#:   which spellings it lets through, and a bare table name where a table is
#:   looked up by name by `_raw_sql_offences`. No live member: the tree's raw
#:   SQL names `books` only.
#:
#: **Keyed on the enclosing function and the whole flattened statement**,
#: positionally in line order, the same key `TAG_READERS` uses and for the same
#: measured reason: two of the entries below are spelled
#: `collection = db.get(Collection, collection_id)` and differ only in what the
#: next line does with it. Keyed on the statement alone their reasons would be
#: interchangeable and could drift onto each other in silence.
#:
#: A reason, not a restatement. "Admin only, and the name never leaves" is a
#: reason; "reads a Collection" is not.
COLLECTION_READERS: Final = {
    "analytics.py": [
        (
            "_restricted_unless_admin: query = select(Collection.id).where(Collection.access == "
            "CollectionAccess.RESTRICTED.value)",
            "the ids of the restricted collections, for a member only, read by `_walks_read` to withhold "
            "a walk of one (ticket 824 phase 4). The ids filter walks and never leave; a walk that "
            "stays names its collection only through `Shelving`.",
        ),
        (
            "_filed_under: return Book.collection_id.in_(select(Collection.id).where("
            "Collection.access == access.value))",
            "builds COL8's clause, whether a copy is filed under a shelf of one access mark, which "
            "`_not_for_loan` reads only through `_stock`, the copies this reader may count. The marks "
            "are a closed enum and the parts are named by mark; no collection's id or name leaves it, "
            "so it tells nobody a collection exists. Per collection figures go through `Shelving`.",
        ),
    ],
    "ageing.py": [
        (
            "_move_from: if limit <= 0 or days is None or destination is None: return 0",
            "the rule fields of a row `_with_a_rule`'s select returned, already read for the "
            "ticker, checked before any copy is. The ticker has no viewer and serves nothing.",
        ),
        (
            "_move_from: book.collection_id = destination",
            "refiles a copy onto the destination id its shelf's rule names (ticket 869). A write to "
            "`books`, as a hand refile is; it reads no row and nothing leaves.",
        ),
        (
            "_with_a_rule: destination = aliased(Collection)",
            "the alias for the destination end of the next entry's join, a declaration. It issues no "
            "statement.",
        ),
        (
            "_with_a_rule: query = ( select(Collection) .join(destination, "
            "Collection.moves_to_collection_id == destination.id) .where( Collection.access != "
            "CollectionAccess.RESTRICTED.value, destination.access != CollectionAccess.RESTRICTED.value, "
            ") .order_by(Collection.id) )",
            "every collection with a move rule, for the ticker. **Not `Shelving`**: the ticker has no "
            "viewer, and an admin's rule refiles every copy on the shelf, a member's private one "
            "included (`shelf.aged_in`). The rows only drive the moves; `move_aged` answers a count, "
            "so no collection's id or name leaves.",
        ),
        (
            "leads_back: current = db.scalar(select(Collection.moves_to_collection_id).where("
            "Collection.id == current))",
            "the next hop along a chain of rules, for `routers/collections.set_collection_moves`, admin "
            "only, once `Shelving.resolve` answered both ends for that admin. The chain may pass a "
            "collection they may not be told of, but only a boolean leaves (`MOVES_IN_A_LOOP`), never an "
            "id or a name.",
        ),
        (
            "collection_gone: db.execute( update(Collection) .where(Collection.moves_to_collection_id == "
            "collection_id) .values(moves_after_days=None, moves_to_collection_id=None) "
            '.execution_options(synchronize_session="fetch") )',
            "clears every rule moving into a collection `routers/collections.delete_collection` is "
            "about to delete, admin only, for the reason beside `delete_collection`'s own entry. An "
            "update that returns nothing.",
        ),
    ],
    "backup.py": [
        (
            ARCHIVE_TABLES_DECLARATION,
            "the archive's table list, a declaration run once at import. Its reason "
            "is beside the same key in `tests/test_shelf.py`'s `BOOK_OWNED_READERS`.",
        ),
        (
            '_refuse_a_colliding_pair: for row in tables.get("collections") or []: name = row.get("name") '
            "if not isinstance(name, str): continue # `_parse_row` refuses it, with the table in the "
            "message. folded = fold_collection_name(name) seen = first_by_fold.get(folded) if seen is not "
            "None: # Any second row folding the same, **including one spelled # identically**. Comparing "
            "`seen != name` would let two rows both # named `Fiction` through, on the assumption that "
            "only a pre-revision # archive reaches here and that such an archive came from a database # "
            "whose old index caught the ASCII pair. That is the trusted-archive # assumption `_parse_row` "
            "above withholds: a hand edited file is # not required to be self consistent. The index is on "
            "the fold rather # than the name, so the identical pair collides too, and the 500 it # caused "
            "named neither collection. raise RestoreError( "
            '"This backup holds two collections whose names fold the same: " '
            'f"{seen[:120]!r} and {name[:120]!r}. Merge them in the library " '
            '"the backup came from, take a new backup, and restore that." ) first_by_fold[folded] = name',
            "reads the collection rows of the uploaded archive, a dict read off the file, to refuse two "
            "names that fold the same before anything is written. Not the database: the table's name is "
            "the dict's key. Admin only, as every restore is.",
        ),
        (
            '_refuse_terms_on_a_shelf_it_cannot_hold: shelves = {row.get("id") for row in '
            'tables.get("collections") or []}',
            "the collection ids of the uploaded archive, a dict read off the file, to refuse loan terms "
            "naming a collection the archive lacks before anything is written. Not the database, and the "
            "only id it can name in a refusal is one the admin's own file carries. Admin only, as every "
            "restore is.",
        ),
    ],
    "harvest.py": [
        (
            "watched: return _Watched( # The Book's own: a collection the instance holds is not an "
            "attribute # of the item, so its history is read on the child rows alone. "
            "frozenset(sources & set(mapper.attrs.keys())), children, associations, frozenset(tables), "
            "_public_attributes(Book), _public_attributes(CollectionRow), _public_attributes(RecordSet), "
            "frozenset(described), "
            "frozenset(cls for cls in children if _describes(_table_of(cls))), )",
            "the mapper of `collections`, for the attribute names the restricted arm reads, so a remarked "
            "shelf settles every Book filed on it (ticket 824). Schema, not rows: no statement is issued.",
        ),
        (
            "_public_attributes: stray = {column.table for column in columns} - { Book.__table__, "
            "CollectionRow.__table__, RecordSet.__table__, }",
            "the table objects the public columns may come from, a refusal of any other at import. "
            "Schema, not rows.",
        ),
    ],
    "lending.py": [
        (
            '_inbox_order: return (func.coalesce(ShelfCollection.name, ""), '
            'func.coalesce(Book.location, ""), Book.id, Pickup.id)',
            "the shelf walk's order key, read only over `_inbox_rows`, the next entry. It orders rows that "
            "statement already chose and returns nothing.",
        ),
        (
            "_inbox_rows: return ( shelf.select( Pickup, Book.id, Book.title, Book.author, Book.accession, "
            "Book.location, ShelfCollection.name, Patron, User.username, ) .join(Pickup, Pickup.book_id == "
            "Book.id) .outerjoin(ShelfCollection, ShelfCollection.id == Book.collection_id) "
            ".outerjoin(Patron, Patron.id == Pickup.loaned_to_patron_id) .outerjoin(User, User.id == "
            "Pickup.loaned_to_user_id) )",
            "the fetch inbox's rows (ticket 825 phase 4) and the slips drawn from them (phase 15), rooted "
            "at the Shelf the caller hands in: `routers/loans.py` `list_pickups` builds it with "
            "`Shelf.seen_by` for the member or station asking, and `printing._slip_run` with "
            "`Shelf.seen_by` for the member printing. Outer "
            "joined out from each row's Book, so a name leaves only for a collection a Book this viewer "
            "sees is filed in: `Shelving`'s first arm, the `routers/stats.py` shape. A copy on a "
            "restricted shelf is off a non admin's Shelf (`tests/test_shelf.py::"
            "test_seen_by_carries_the_restricted_arm_with_its_admin_branch`), so a restricted name "
            "reaches an admin alone, as `Shelving._may_name` allows. A private copy's pickup is absent "
            "(`tests/routers/test_loans.py::TestTheFetchInbox`).",
        ),
    ],
    "models.py": [
        (
            "moves_to_collection_id: Mapped[int | None] = mapped_column( Integer, "
            'ForeignKey("collections.id", name="fk_collections_moves_to_collection_id"), nullable=True )',
            "a move rule's destination, `Collection`'s foreign key to its own table (ticket 869), a "
            "declaration run once at import. It reads no row.",
        ),
        (
            'collection_id: Mapped[int | None] = mapped_column( Integer, ForeignKey("collections.id", '
            'ondelete="SET NULL"), nullable=True, index=True, )',
            "a foreign key declaration, run once at import. It reads no row; the string is the "
            "qualified column the raw SQL arm reads as naming the table.",
        ),
        (
            'collection_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("collections.id"), '
            "nullable=True)",
            "`LoanRule`'s foreign key declaration (ticket 848), run once at import. It reads no row.",
        ),
        (
            "_refiled_under_another_prefix: statement = select(Collection.id, "
            "Collection.call_number_prefix).where(Collection.id.in_(named))",
            "the prefixes of the two shelves an item being flushed moved between (ticket 870), "
            "compared to decide whether its spine stamp clears. The ids are the item's own old and "
            "new `collection_id`, and all it answers is whether the two differ.",
        ),
        (
            "_bulk_writes_forget_the_spines: if table == Collection.__tablename__ and state.is_update: "
            "_a_bulk_prefix(state)",
            "the table name of a bulk UPDATE the session hook was handed, compared to refuse a "
            "prefix written in bulk (ticket 870). It reads the statement's own parameters and no row.",
        ),
        (
            'event.listen(Collection, "after_update", _a_prefix_changed)',
            "registers the hook noting a shelf whose prefix changed, once at import. The hook reads "
            "the row being flushed and nothing else.",
        ),
        (
            'collection_id: Mapped[int | None] = mapped_column( Integer, ForeignKey("collections.id", '
            'ondelete="SET NULL", name="fk_stocktakes_collection_id"), nullable=True, )',
            "`Stocktake`'s foreign key declaration (ticket 824 phase 4), run once at import. It reads "
            "no row.",
        ),
        (
            "outside_restricted: restricted = select(Collection.id).where(Collection.access == "
            "CollectionAccess.RESTRICTED.value)",
            "the ids of the restricted collections, as a subquery inside the visibility arm and the "
            "public criteria (ticket 824). It is compiled into a Book statement and returns no "
            "collection to anybody.",
        ),
    ],
    "reader_feed.py": [
        (
            "lendable_shelf: return Shelf.seen_by(db, member_id).where( "
            "Book.digital_copy.has(DigitalCopy.rights_basis.is_not(None)), "
            "Book.ownership != OwnershipStatus.WITHDRAWN, "
            "~Book.collection.has(Shelving.access == CollectionAccess.RESTRICTED), )",
            "the restricted mark, as an EXISTS narrowing a statement rooted at `Shelf.seen_by`, so it "
            "only removes Books the member's own shelf already shows: a restricted copy is never lent "
            "(`lending.is_restricted`), so the OPDS feed lists none, even to an admin "
            "(`tests/test_reader_feed.py`). Books leave, never a collection or its name.",
        ),
    ],
    "routers/books.py": [
        (
            "_refuse_filing_a_loan_restricted: shelf = db.get(Collection, collection_id)",
            "the mark of a collection `_checked_collection` already resolved through `Shelving` for this "
            "caller, read to refuse filing a lent copy onto a restricted shelf. No name leaves.",
        ),
        (
            "_refuse_into_a_marked: if collection_id is not None and db.scalar( select(Collection.id).where( "
            "Collection.id == collection_id, Collection.access != CollectionAccess.OPEN ) ): raise "
            "HTTPException( status_code=status.HTTP_403_FORBIDDEN, detail=FILING_INTO_A_MARKED_COLLECTION, )",
            "the mark of the shelf a write files into (owner, Q266 of ticket 824): resolved for this "
            "caller by `_checked_collection`, a keeper the Shelf showed them, or a loser's, so a member "
            "learns only that a shelf they may be told of is marked. No name and no id leaves.",
        ),
        (
            "_refuse_out_of_approval: if left and db.scalar( select(Collection.id).where("
            "Collection.id.in_(left), Collection.access == CollectionAccess.APPROVAL) ): "
            'raise HTTPException( status_code=status.HTTP_403_FORBIDDEN, detail="Only an admin takes a '
            'copy out of an approval collection.", )',
            "the mark of the shelves the copies a refile moves stand on (ticket 824 phase 3), copies the "
            "Shelf showed this caller, so a member learns only that a shelf they may be told of is an "
            "approval one. No name and no id leaves.",
        ),
        (
            "list_locations: rows = ( Shelf.seen_by(db, current_user.id) .select(Book.location, "
            "func.count(Book.id), *_marked_counts(current_user)) .outerjoin(Collection, Book.collection) "
            '.filter(Book.location.isnot(None), Book.location != "") .group_by(Book.location) '
            ".order_by(func.count(Book.id).desc(), Book.location) .all() )",
            "joins each copy the caller's Shelf shows to its shelf, so `_marked_counts` can count the "
            "marks (owner, Q264). Rows are grouped by location; no collection's id or name is selected.",
        ),
        (
            "_marked_counts: return tuple( func.count(Book.id).filter(Collection.access == mark.value) "
            "for mark in (CollectionAccess.RESERVED, CollectionAccess.RESTRICTED) )",
            "how many of the copies the caller's Shelf shows at a location stand on a reserved or a "
            "restricted shelf, for an admin only, read off the live `is_admin` (owner, Q264). A count "
            "per mark; no collection's id or name leaves.",
        ),
    ],
    "routers/collections.py": [
        (
            "_named: query = db.query(Collection).filter(Collection.name_folded == "
            "fold_collection_name(name))",
            "the collision check behind `uq_collections_name_folded`. "
            "**Deliberately unscoped, and it is the seam.** The index is global, "
            "so a viewer here would race the rule this exists to front, and a "
            "scoped check would answer 'free' for a name already taken and turn "
            "a 409 into a 500. What leaves it is the row for the name the "
            "caller typed, **carrying the stored spelling rather than the "
            "typed one**, so a caller who typed `ebooks` learns the shelf is "
            "called `Ebooks`; the rename hands back nothing at all. That is "
            "the name oracle `Shelving`'s docstring records as open.",
        ),
        (
            "_named: query = query.filter(Collection.id != other_than)",
            "the same statement's rename arm, narrowing the collision check "
            "away from the row being renamed. It reads an id the caller already "
            "named and resolves no name.",
        ),
        (
            "_refuse_restricting_a_moving_shelf: if db.scalar(select(Collection.id).where("
            "Collection.moves_to_collection_id == collection.id).limit(1)): _refuse_with(MOVED_TO, "
            '"Another collection\'s copies move to this one. Stop that move first.")',
            "whether any rule moves copies into the shelf `set_collection_access` is marking restricted, "
            "admin only, once `Shelving.resolve` answered that shelf for this admin (ticket 869). The 409 "
            "`MOVED_TO` is a boolean; it names neither the source nor its id.",
        ),
        (
            "delete_collection: collection = db.get(Collection, collection_id)",
            "admin only and answers 404 or 204, with no name in either. "
            "**Deliberately ungated**, with the measurement at its own site: an "
            "admin has no privilege over another member's private books, so "
            "gating it would make a collection holding only those permanently "
            "undeletable while it still holds its name against the unique "
            "index.",
        ),
    ],
    "routers/loans.py": [
        (
            "CollectionById = Annotated[Collection, Depends(_told_collection)]",
            "the terms paths' dependency alias, a declaration run once at import. The read is "
            "`_told_collection`, which asks `Shelving.resolve` for the admin and answers 404 for a "
            "collection they may not be told exists exactly as for an unused id.",
        ),
        (
            "_collection_names: rows = db.execute(select(Collection.id, Collection.name)"
            ".where(Collection.id.in_(collection_ids)))",
            "the To fill list's shelf names (ticket 843 phase 3), read only inside `list_fillable` "
            "for the ids its copies are filed in. The copies are `lending.fillable_holds`, which reads "
            "them through `Shelf.seen_by_the_public` outside a restricted shelf "
            "(`lending.holdable_copies`), so a name leaves only for a collection a public book is "
            "filed in: `Shelving`'s first arm for every viewer at once, and the desk's viewers "
            "cannot differ in what it shows them.",
        ),
    ],
    "routers/public.py": [
        (
            "_every_copy_reserved: reserved = select(Collection.id).where(Collection.access == "
            "CollectionAccess.RESERVED.value)",
            "the ids of the reserved collections, as a subquery in a statement rooted at the public "
            "shelf, for `not_for_loan` (owner, Q60 of ticket 824). A boolean leaves, never a name.",
        ),
    ],
    "routers/stats.py": [
        (
            "get_stats: by_collection = ( shelf.select(Collection.name, "
            'func.count(Book.id).label("count")) .join(Collection, '
            "Book.collection_id == Collection.id) .group_by(Collection.id) "
            ".order_by(func.count(Book.id).desc(), Collection.name) .all() )",
            "the statistics page's collection counts, rooted at the Shelf and "
            "inner joined out to `collections`, so a collection no visible book "
            "is filed in produces no row. **Correct before this rule existed and "
            "unchanged by it**, which is the evidence for the shape: derive from "
            "the shelf and no arm is needed. Reported anyway, which is the cost "
            "of not trying to recognise a correct join.",
        ),
    ],
    "serialisation.py": [
        (
            "_collection_labels: rows = ( db.query(Collection.id, Collection.name, "
            "Collection.call_number_prefix) .filter(Collection.id.in_(ids)) .all() )",
            "the name and call number prefix of the collection each book on a page is filed in, read "
            "for books the caller already holds. Safe because the ids come off "
            "rows a Shelf produced and this resolves no id the caller did not "
            "already have, **and that is a property of its callers rather than "
            "of its signature**, which takes a plain `list[Book]`. Said at the "
            "site.",
        ),
    ],
    "shelf.py": [
        (
            "_prefix_of_the_shelf: return ( select(CollectionRow.call_number_prefix) "
            ".where(CollectionRow.id == Book.collection_id) .scalar_subquery() )",
            "the prefix of the shelf a Book is filed in, correlated to that Book, so it is read only for "
            "a Book some Shelf already admitted: the two member shelf orders (owner, Q354) and a held "
            "copy's call number off `seen_by_the_public` (Q356). A Book on a restricted shelf is on "
            "neither shelf for a reader who may not be told the shelf exists, so its prefix reaches "
            "nobody who could not see the copy.",
        ),
    ],
    "shelving.py": [
        (
            "listable: return [ row for row in "
            "self._db.query(Collection).order_by(func.lower(Collection.name)).all() "
            "if self._rule.may_be_told(row.id) and self._may_name(row) ]",
            "**the rule itself**, and the one read in the tree whose job is to "
            "decide this question. The comprehension is the filter: the table is "
            "read whole and each row is kept only when one of the three arms "
            "admits it, and a restricted one only for an admin. The scoping is in the same statement as "
            "the read, which is what an entry here can check and a reader can see.",
        ),
        (
            "_row: return self._db.get(Collection, collection_id)",
            "the collection an id door names, read only as the `fetch` "
            "`Shelving.resolve` hands `disclosure.Disclosure.resolve`, which asks "
            "the gate first and answers None for a collection the caller may "
            "not be told about exactly as for an unused id. The book write "
            "doors, the rename and an overdue rule's key read the row here "
            "instead of beside their own gate.",
        ),
    ],
    "snapshots.py": [
        (
            "_CELL_COLUMNS: Final = ( Collection.access, Book.collection_id, Collection.name, "
            "Book.format, Book.location, Book.ownership, Book.condition, Book.purchase_currency, )",
            "the stock cell's key columns, a declaration run once at import. The read is `_cells`, "
            "the next entry.",
        ),
        (
            "_cells: rows = ( shelf.select( *_CELL_COLUMNS, func.count(Book.id), "
            "func.count(Book.purchase_price_minor), func.coalesce(func.sum(Book.purchase_price_minor), 0), ) "
            ".outerjoin(Collection, Collection.id == Book.collection_id) .group_by(*_CELL_COLUMNS) .all() )",
            "the month end stock counts per collection, rooted at `Shelf.of_the_library` and joined out "
            "to `collections`, so a collection no copy is filed in gives no row. **Not `Shelving`**: the "
            "ticker has no viewer, and the library's own record must count a restricted shelf too, "
            "marked `restricted`. No member reads the rows: nothing outside `snapshots.py` reads "
            "`stock_months` but the admin only backup, and the admin only snapshot routes answer the "
            "ledger alone, naming no collection.",
        ),
    ],
}


class TestNothingElseDecidesWhoMayBeToldACollectionExists:
    """`shelving.Shelving` is the only module answering this question.

    **The counterpart of `TestNothingElseDecidesWhoMaySeeATag`, one entity
    over.** The two rules share the instrument rather than a base class:
    `tests/test_shelf.py::_book_owned_offences` takes the entity set as a
    parameter, and a second walk written here would be a second thing to keep
    in step over a repository that has measured seven guards whose population
    was matched from source text and every one wrong at least once.

    **Why `collections` is not simply in `BOOK_OWNED` instead.** That set is
    derived from the foreign keys **into** `books`, and a collection is a
    parent rather than a child: `books.collection_id` points at it. Widening a
    foreign key derivation to catch a parent turns it into an inclusion list,
    which is the shape that goes stale. This is the second question, asked
    separately, exactly as the tag rule asks it.

    **What it does not see** is listed on `COLLECTION_READERS` above, with the
    live member of each family named. The shortest version: it reports a
    statement that reads the table and says nothing about where the rows go,
    which is why the arm over the reader's own state sits beside it.
    """

    #: The module the reader's private state belongs to. This arm is about a
    #: module boundary, unlike `COLLECTION_READERS`, which is about statements.
    OWNER: Final = "shelving.py"

    @staticmethod
    def _offences(sources: dict[str, str]) -> dict[str, list[int]]:
        return {
            name: lines
            for name, source in sources.items()
            if (lines := _book_owned_offences(source, COLLECTION))
        }

    @staticmethod
    def _key(source: str, line: int) -> str:
        """`<enclosing function>: <flattened statement>`, both off the `ast`.

        The same key `TAG_READERS` is read with, spelled here rather than
        imported: it is four lines, and importing a private helper out of a
        sibling test file to save them buys a coupling between two registries
        that are meant to move independently.
        """
        enclosing = [
            node
            for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
            and node.lineno <= line <= (node.end_lineno or node.lineno)
        ]
        statement = _statement_at(source, line)
        if not enclosing:
            return statement
        holder = max(enclosing, key=lambda node: node.lineno)
        return f"{holder.name}: {statement}"

    def _report(self, sources: dict[str, str]) -> list[str]:
        """The comparison, over whatever corpus it is handed.

        **A parameter so the plants below run the rule the tree is read
        against**, rather than a copy of it: a fixture exercising its own copy
        reports on a rule nothing else uses.
        """
        found = self._offences(sources)

        report: list[str] = []
        for name in sorted(set(found) | set(COLLECTION_READERS)):
            lines = found.get(name, [])
            entries = COLLECTION_READERS.get(name, [])
            if len(lines) != len(entries):
                shown = "\n".join(
                    f"      {name}:{line}  {self._key(sources.get(name, ''), line)}" for line in lines
                )
                report.append(f"  {name}: {len(lines)} reads, {len(entries)} classified\n{shown}")
                continue
            for line, (expected, _) in zip(lines, entries, strict=True):
                actual = self._key(sources.get(name, ""), line)
                if actual != expected:
                    report.append(
                        f"  {name}:{line} is not what its entry is keyed on.\n"
                        f"      entry expects: {expected}\n"
                        f"      statement is:  {actual}"
                    )

        return report

    def test_every_collection_reader_is_classified(self) -> None:
        report = self._report(application_sources())

        assert not report, (
            "A statement reads the collections table, and either is not "
            "classified or is not the statement its entry was written for.\n\n"
            + "\n".join(report)
            + "\n\n  A collection carries no member any query may read, so "
            "nothing in a row says who may be told it exists: the answer is "
            "whoever may read a book filed in it, and `shelving.Shelving` is "
            "where that is decided. Serving a name out of this table unasked "
            "tells a member that somebody's books are filed somewhere, which "
            "is what `GET /api/collections` did.\n\n"
            "  If your read is genuinely safe, add an entry to "
            "COLLECTION_READERS with the statement exactly as printed above "
            "and why. If you cannot write the reason in a sentence, ask "
            "`Shelving` instead."
        )

    def test_a_bypass_beside_the_reader_is_not_exempt_for_being_there(self) -> None:
        """The plant the tag rule shipped green on its first version, run here
        before this one ships.

        Exempting the owning module by filename makes any read anywhere in it
        exempt with no entry and no reason: append a plain function returning
        the whole table, point the route at it, and the disclosure is back with
        the guard green, because the route then names no entity and the new
        read sits inside the exemption.

        **A floor on the number of reads in that module does not catch it.**
        The plant adds a read rather than removing one.
        """
        sources = dict(application_sources())
        sources["shelving.py"] += (
            "\n\ndef every_collection_there_is(db):\n"
            "    return db.query(Collection).order_by(Collection.name).all()\n"
        )
        rewritten = sources["routers/collections.py"].replace(
            "for row in shelving.listable()",
            "for row in every_collection_there_is(db)",
            1,
        )
        assert rewritten != sources["routers/collections.py"], (
            "the route no longer spells the call this plant rewrites, so nothing was planted"
        )
        sources["routers/collections.py"] = rewritten

        report = self._report(sources)

        assert any("every_collection_there_is" in line for line in report), report

    def test_deleting_an_unrelated_entry_does_not_explain_that_red(self) -> None:
        """A red for the wrong reason is not a red.

        The plant above is reported with a second module's entry knocked out
        from under it, so the failure is the plant rather than an accident of
        the corpus holding exactly one spare offence.
        """
        sources = dict(application_sources())
        sources["shelving.py"] += (
            "\n\ndef every_collection_there_is(db):\n    return db.query(Collection).all()\n"
        )
        knocked_out = sources["serialisation.py"].replace(
            "db.query(Collection.id, Collection.name, Collection.call_number_prefix)", "db.query(1)", 1
        )
        # The control. If the replace no ops, the arm still passes and has
        # quietly stopped deleting the unrelated thing it exists to delete.
        assert knocked_out != sources["serialisation.py"], (
            "the page's collection names no longer spell the columns this "
            "control knocks out, so nothing unrelated was deleted"
        )
        sources["serialisation.py"] = knocked_out

        report = self._report(sources)

        assert any("every_collection_there_is" in line for line in report), report

    def test_the_readers_private_state_is_reached_from_nowhere_else(self) -> None:
        """The half the registry structurally cannot see: where the rows go.

        The pass reports a statement that reads the table. It says nothing
        about a caller that holds what somebody else read, and the tag rule
        measured that exactly: one line swapping a vocabulary for another
        object's private index passed the whole gate and served a member a
        hidden name. Here the state at risk is `_rule`, the
        `disclosure.Disclosure` whose last arm reads every collection id some
        book is filed under, with no viewer applied.

        **What this contains is the class's surface, not the rows**, and
        `_reaches_private`'s own docstring carries the three mechanisms outside
        it and why `@final` and `__slots__` are load bearing for the sentence.
        Not restated here.
        """
        from shelving import Shelving

        private = frozenset(
            name
            for name in set(Shelving.__slots__) | set(vars(Shelving))
            if name.startswith("_") and not name.startswith("__")
        )
        assert private, "Shelving declares no private state, so this arm tests nothing"

        reaching = {
            name: sites
            for name, source in application_sources().items()
            if name != self.OWNER and (sites := _reaches_private(source, private))
        }

        assert not reaching, (
            "`Shelving._rule` answers for collection ids with no viewer applied "
            "to its last arm, and is safe only because nothing but the reader "
            f"asks it. These reach into it: {reaching}."
        )
