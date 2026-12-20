"""Turning ORM rows into the payloads the API returns.

Its own module rather than private helpers inside `routers/books.py` for two
reasons. `routers/loans.py` needs `books_to_out` and used to reach for it with
a function-local `from routers.books import ...` to dodge the import cycle that
a top-level import would have created, which is a cycle announcing itself. And
`BookOut` is assembled rather than mapped: several of its fields are not
columns, so the assembly is a piece of behaviour with its own tests, not
plumbing.

**`BookOut` depends on who is asking.** `active_loan`, the four `my_*` reading
fields and the three `my_progress_*` ones are all per-request, so the same book
row serialises differently for two accounts. Never cache a `BookOut` across
users.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Final

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased, defaultload, selectinload

import ddc
import patrons
from enums import ClassificationScheme, OwnershipStatus
from lending import Loans, is_open, is_overdue, reshelving_on, unavailable_on
from models import (
    Book,
    Collection,
    Instance,
    Loan,
    LoanRequest,
    Patron,
    ReadingProgress,
    Receipt,
    RecordSet,
    RefusedRequest,
    Tag,
    User,
)
from money import EXPONENTS
from reading import Reading, Records, discussers
from schemas import (
    BookColumns,
    BookOut,
    ClassificationIn,
    ClassificationOut,
    CopyCallNumberOut,
    DeskCopyOut,
    LibraryBookOut,
    LoanOut,
    LoanPatronOut,
    PatronCardLoanOut,
    PublicBookOut,
    RefusedRequestOut,
    UserOut,
    ViewerFields,
    VisitBookOut,
)
from schemas.fees import FeeLoanOut
from schemas.patron_card import PaidByAnotherOut
from schemas.patron_record import RecordLoanOut
from shelf import HeldCopy, Outbound, Shelf, held_copies_of, rereading_filtered_rows

# The metadata sources themselves live in `metadata.py`. What is here is the
# part that is ours rather than theirs: mapping whatever subject headings a
# catalogue happens to use onto this library's own tag vocabulary.


def match_subjects_to_tags(subjects: list[str], tags: list[Tag]) -> list[int]:
    """Case-insensitive match of source subjects against our tag names, on word boundaries.

    **Boundaries rather than a bare substring, and the reason is a measurement
    rather than taste.** A substring match reads a tag name anywhere inside a
    subject, so `Software engineering` proposed **War**, `Outer Party` proposed
    **Art**, `thoughtcrime` proposed **Crime** and `Trous noirs` proposed
    **Noir**. Every one of those is pre-selected by the web client, so a wrong
    suggestion is written unless somebody unticks it, while a missing one costs
    a click to add. That asymmetry is what decides this.

    Measured live on 2026-08-24, running this function against the 105 seeded
    tag names:

    | population | substring | on word boundaries |
    |---|---|---|
    | 12 English books, Open Library subjects | 27 suggestions, 7 wrong | 20, **2 wrong** |
    | 10 German ISBNs, DNB subject headings | 5 suggestions, **5 wrong** | 0, none |

    The German row is the sharper one: on those records the substring route
    produced nothing but false positives (`Gegenw**art**sliteratur` and
    `Soft**war**eentwicklung`), which is the failure the DDC number projection
    in `suggested_tag_ids` exists to work around.

    **What boundaries cost, stated rather than hidden**, and it is two tags
    rather than one: `fiction classics` no longer proposes **Classic**, on 2 of
    the 12 English books, and **Travel** is lost on one. A second run over nine
    books during review found the same direction, 18 suggestions to 11, losing
    Crime, Art, Noir and War, all wrong, against Classic twice and Travel.

    Allowing an optional trailing `s` recovers those and was measured too, but
    it re-admits **Noir**, so it buys 2 correct suggestions for 2 wrong ones.
    Not taken, for the asymmetry above: a wrong suggestion is written unless
    somebody unticks it.

    Still not fixed by this, and not fixable here: `Medicine in Literature`
    proposes **Medicine** and `computer science` proposes **Science**. Both
    match on a boundary and are wrong for a different reason, which is that the
    subject is about the tag rather than an instance of it.
    """
    if not subjects:
        return []
    subjects_blob = " | ".join(subject.lower() for subject in subjects)
    matched: list[int] = []
    for tag in tags:
        # Strip parenthetical suffixes: "Young Adult (13-18)" becomes "young adult".
        tag_core = re.sub(r"\s*\([^)]+\)", "", tag.name).strip().lower()
        # Lookaround rather than `\b`, because a tag name can end in a
        # non-word character ("C++"), where `\b` asserts the opposite thing.
        if tag_core and re.search(rf"(?<!\w){re.escape(tag_core)}(?!\w)", subjects_blob):
            matched.append(tag.id)
    return matched


def suggested_tag_ids(
    subjects: list[str],
    classifications: Sequence[ClassificationIn | ClassificationOut],
    tags: list[Tag],
) -> list[int]:
    """Tags a library might want on this book, from both kinds of evidence.

    Two routes to the same list, and they fail on opposite records. The
    name match reads the **caption** a catalogue supplied, which works for
    an English record and scores zero on a German one. The DDC projection reads
    the **number**, which is the same in both: `004` is Informatik in a German
    record and Computing in an English one, and both resolve to Computing here.

    Measured on 2026-08-23 against ten German ISBNs at the DNB: eight carried a
    DDC heading, and the caption route matched a seeded tag on none of them.

    **The server never writes a tag from this list**, and that is the whole
    claim: it is returned, and `Book.tags` is not touched anywhere near here.
    Do not add a caller that does.

    **The web client pre-selects every id in it**, so on the ordinary scan the
    suggested tags do land unless the member unchecks them
    (`frontend/src/pages/ScanPage/hooks.ts`, `setSelectedTagIds` then the
    `addTag` calls on confirm). That is a deliberate reading of "suggestion",
    argued in `docs/decisions.md`, and it is written here because four
    documents used to say "nothing applies it" and mean only this half.

    Tags are a small curated vocabulary the library chooses from, which is
    why the projection stops at proposing one.

    Only DDC is projected, of the four schemes stored. An LCC number needs the
    published division list this mapping is, and LCC has no equivalent short
    enough to ship. A GND number is an authority record identifier rather than a
    place in a schedule: there is no arithmetic that takes `4203576-4` to a
    division, and the library vocabulary it would map to is the caption, which
    `match_subjects_to_tags` above already reads (a GND heading reaches
    `subjects` too).
    """
    matched = list(match_subjects_to_tags(subjects, tags))
    numbers = [entry.number for entry in classifications if entry.scheme == ClassificationScheme.DDC]
    wanted = {name.lower() for name in ddc.tag_names(numbers)}
    if wanted:
        seen = set(matched)
        matched.extend(tag.id for tag in tags if tag.name.lower() in wanted and tag.id not in seen)
    return matched


def loan_patron(loan: Loan | LoanRequest, named: Mapping[int, Patron]) -> LoanPatronOut | None:
    """Who the patron on this loan is, when `named` holds them, and None otherwise.

    `named` comes from `patrons.named_on_loans`, which is empty for anyone but
    an admin, so this cannot name a patron to a member whatever it is handed
    by a route that is open to one.
    """
    patron = named.get(loan.loaned_to_patron_id) if loan.loaned_to_patron_id is not None else None
    return LoanPatronOut.model_validate(patron) if patron is not None else None


def fee_loan(loan: Loan | None, titles: Mapping[int, str]) -> FeeLoanOut:
    """The loan a fee is for, `withheld` when this admin may not see it
    (`loan` None, as `Loans.seen_by` leaves it).

    **Here and not in `routers/fees.py`**, because rendering a loan names
    `returned_at`, which only the lending desk and this module may: a router
    allowed the column could filter on it unseen
    (`TestOnlyTheLendingDeskNamesReturnedAt`).
    """
    if loan is None:
        return FeeLoanOut(withheld=True)
    return FeeLoanOut(
        withheld=False,
        book_id=loan.book_id,
        title=titles[loan.book_id],
        loaned_at=loan.loaned_at,
        due_at=loan.due_at,
        returned_at=loan.returned_at,
        lost_at=loan.lost_at,
    )


def record_loan(loan: Loan, titles: Mapping[int, str], now: datetime) -> RecordLoanOut:
    """One loan as a patron's staff record and export list it (Q132), untitled and
    with no Book id where the viewer's Shelf, which filled `titles`, dropped its Book.

    Here and not in `routers/patrons.py` for `fee_loan`'s reason.
    """
    return RecordLoanOut(
        id=loan.id,
        book_id=loan.book_id if loan.book_id in titles else None,
        title=titles.get(loan.book_id),
        loaned_at=loan.loaned_at,
        due_at=loan.due_at,
        returned_at=loan.returned_at,
        lost_at=loan.lost_at,
        claimed_returned_at=loan.claimed_returned_at,
        overdue=is_overdue(loan, now),
        # False on the hidden copy's row: true would say which shelf a copy
        # the viewer may not see stood on (Q132).
        in_building=loan.in_building and loan.book_id in titles,
    )


def loan_summary(loan: Loan, named: Mapping[int, Patron]) -> LoanOut:
    """A loan as it appears *inside* a book payload.

    `book` is left None deliberately: the caller is already holding the book
    this loan belongs to, and populating it would both bloat the response and
    trigger a lazy load per book.

    **Nothing dated is filled**, and that is one decision rather than four
    omissions. `due_at`, `is_overdue`, `days_overdue` and `days_out` all take
    their defaults here, because the badge this feeds says who has the book and
    nothing else, and every one of them needs a clock this function is not
    given. Filling one of the four would be the defect: a reader who saw a real
    `days_out` beside a defaulted `is_overdue` would trust both.
    `tests/routers/test_loans.py::TestHowLongItHasBeenOut` pins them absent
    together.
    """
    return LoanOut(
        id=loan.id,
        book_id=loan.book_id,
        loaned_to_user_id=loan.loaned_to_user_id,
        # Set instead of loaned_to_user_id when the book went to somebody with
        # no account. Carried here too, or the badge on a book lent to a
        # neighbour says "Loaned to" and then nothing.
        loaned_to_name=loan.loaned_to_name,
        # Never served: it answers `to_patron`, so the badge on a book lent to
        # a patron says so rather than naming nobody.
        loaned_to_patron_id=loan.loaned_to_patron_id,
        patron=loan_patron(loan, named),
        loaned_by_user_id=loan.loaned_by_user_id,
        loaned_at=loan.loaned_at,
        returned_at=loan.returned_at,
        in_building=loan.in_building,
        book=None,
        loaned_to=UserOut.model_validate(loan.loaned_to) if loan.loaned_to else None,
        loaned_by=UserOut.model_validate(loan.loaned_by) if loan.loaned_by else None,
    )


def patron_card_loan(
    loan: Loan,
    now: datetime,
    renewals_left: int,
    renewable_from: datetime | None = None,
    *,
    at_hard_due_date: bool = False,
) -> PatronCardLoanOut:
    """One loan as the patron it went to reads it on their card.

    **The title and author and nothing else of the copy**: no shelf, no
    location, no accession number, whether the copy is private or not. A copy
    trashed since names nothing, and the card says "a removed item". The loan
    and its copy come off `Loans.lent_to_patron`, so the copy is loaded.
    `renewals_left`, `renewable_from` and `at_hard_due_date` are the
    caller's reading of the loan rule; a loan back has none of them.
    """
    removed = loan.book.deleted_at is not None
    back = not is_open(loan)
    return PatronCardLoanOut(
        id=loan.id,
        title=None if removed else loan.book.title,
        author=None if removed else loan.book.author,
        loaned_at=loan.loaned_at,
        due_at=loan.due_at,
        returned_at=loan.returned_at,
        overdue=is_overdue(loan, now),
        renewals_left=None if back else renewals_left,
        in_building=loan.in_building,
        lost_at=loan.lost_at,
        claimed_returned_at=loan.claimed_returned_at,
        renewable_from=None if back else renewable_from,
        at_hard_due_date=not back and at_hard_due_date,
    )


def refused_requests_out(
    rows: Iterable[RefusedRequest], seen: set[str] | None = None
) -> list[RefusedRequestOut]:
    """The patron's refused typed card requests as My card, the record and the export list them (Q291).

    One builder for the three, field by field, so none of them can grow a
    column the others lack. `seen` is the staff record's: the titles the
    viewer's Shelf shows, and any other is listed with no title, as a loan
    over a copy they cannot see is. The patron's own card and the export pass
    none, and every title stands.
    """
    return [
        RefusedRequestOut(
            title=row.title if seen is None or row.title in seen else None,
            refusal=row.reason,
            refused_at=row.refused_at,
        )
        for row in rows
    ]


def paid_by_others_out(rows: Iterable[Receipt]) -> list[PaidByAnotherOut]:
    """The payments other people brought for the patron, as My card and the staff record list them (Q161).

    One builder for both, as `refused_requests_out` is, so neither grows a
    field the other lacks: the amount, the day, and the payer only where they
    agreed to be named. The export carries the receipts themselves.
    """
    return [
        PaidByAnotherOut(
            currency=row.currency,
            currency_exponent=EXPONENTS[row.currency],
            amount_minor=row.total_minor,
            paid_at=row.taken_at,
            payer_name=row.payer_name,
        )
        for row in rows
    ]


def desk_copies(books: list[Book], db: Session, now: datetime) -> list[DeskCopyOut]:
    """The copies as a scanning counter shows them: whether each is out, never to whom.

    Shared by the desk and the maintenance scan, which both answer a scanned code
    with the copies it named. One statement for the open loans, `Loans.open_on`,
    which has no viewer and needs none: every Book handed here came through the
    Shelf. `DeskCopyOut` has no field a borrower could be written into, so
    nothing here reads one. Which are being reshelved is `lending.reshelving_on`,
    asked only of the copies the library still owns: one lost or withdrawn since
    its return is on no cart.
    """
    ids = [book.id for book in books]
    out = Loans.open_on(db, ids)
    owned = [book.id for book in books if book.ownership == OwnershipStatus.OWNED]
    reshelving = reshelving_on(db, owned, now)
    return [_desk_copy(book, out.get(book.id), now, reshelving=book.id in reshelving) for book in books]


def _desk_copy(book: Book, loan: Loan | None, now: datetime, *, reshelving: bool) -> DeskCopyOut:
    return DeskCopyOut(
        book_id=book.id,
        title=book.title,
        author=book.author,
        accession=book.accession,
        location=book.location,
        is_out=loan is not None,
        is_reshelving=reshelving,
        due_at=loan.due_at if loan else None,
        is_overdue=loan is not None and is_overdue(loan, now),
        renewals=loan.renewals if loan else 0,
        in_building=loan is not None and loan.in_building,
        alert=book.alert,
        materials=book.materials,
    )


def derived_percent(page: int | None, percent: int | None, page_count: int | None) -> int | None:
    """How far through a book a recorded position is, as a whole number.

    Derived on every read rather than stored beside the position, so there is
    one fact in the database and no second copy to fall out of step when a
    metadata refresh corrects the page count.

    The order is the whole rule: a page against a known page count, else
    whatever percent was recorded, else nothing. A page with no page count
    yields nothing rather than a guess, which is why an audiobook records a
    percent in the first place.

    Clamped at 100 because `page_count` comes from a metadata provider and is
    off by one often enough that the last page routinely computes to 101.
    """
    if page is not None and page_count:
        return max(0, min(100, round(page / page_count * 100)))
    if page is not None:
        return None
    return percent


def _latest_progress(book_ids: list[int], current_user: User, db: Session) -> dict[int, ReadingProgress]:
    """The caller's newest recorded position per book, in one statement.

    A window function rather than a query per book: adding a per-request field
    inside the serialisation loop is the N+1 that took listing 25 books from 6
    statements to 53, and this is exactly that shape of field.

    Ranked on `(recorded_at DESC, id DESC)` rather than on `max(id)`. The two
    agree for every row this app inserts, since the table is append-only and
    `recorded_at` defaults to now, and they stop agreeing after a restore,
    which carries the source database's timestamps into freshly assigned ids.

    `user_id` is in the filter, not only `book_id`. Progress is personal, and a
    page of books the caller may see is not a licence to see what anybody else
    was reading in them.
    """
    ranked = (
        select(
            ReadingProgress,
            func.row_number()
            .over(
                partition_by=ReadingProgress.book_id,
                order_by=(ReadingProgress.recorded_at.desc(), ReadingProgress.id.desc()),
            )
            .label("rank"),
        )
        .where(
            ReadingProgress.user_id == current_user.id,
            ReadingProgress.book_id.in_(book_ids),
        )
        .subquery()
    )
    entity = aliased(ReadingProgress, ranked)
    return {row.book_id: row for row in db.query(entity).filter(ranked.c.rank == 1).all()}


def _discussers(book_ids: list[int], db: Session) -> dict[int, list[UserOut]]:
    """Who has offered to talk about each of these books, as the API says it.

    The query is `reading.discussers`, which owns why this one field is read
    across members instead of scoped to the caller. What is left here is the
    part that belongs to serialisation: turning the rows into `UserOut`.
    """
    return {
        book_id: [UserOut.model_validate(user) for user in users]
        for book_id, users in discussers(db, book_ids).items()
    }


def _copy_counts(books: list[Book], current_user: User, db: Session) -> dict[int, int]:
    """How many copies each of these books' instances holds, in one statement.

    Keyed on the instance rather than on the book id, because that is what the
    rows already share: every copy gets the same answer, so a page showing both
    copies of one title costs one row of this result, not two.

    **`visible_to` applies**, and it is not a formality here. A member who made
    their own copy private would otherwise be announced to everyone here
    by the number on everybody else's card. It also excludes trashed rows, so
    deleting one of two copies leaves the other reading "1" rather than
    claiming a copy that is in the bin.

    **Asked for every page**, since only the count can say an instance has a
    second item. A Book the result lacks is in the trash, and `books_to_out`
    answers 1 for it, **at that call site rather than as a default on the
    field**, because a per viewer field with a default is a value that
    validates and is wrong whenever somebody forgets to compute it. See
    `schemas.book.ViewerFields`.
    """
    instances = {book.instance_id for book in books}
    rows = (
        Shelf.seen_by(db, current_user.id)
        .select(Book.instance_id, func.count(Book.id))
        .filter(Book.instance_id.in_(instances))
        .group_by(Book.instance_id)
        .all()
    )
    return dict(rows)


#: What `_collection_labels` answers for a copy filed nowhere: no name, no prefix.
_UNFILED: Final[tuple[str | None, str | None]] = (None, None)


def _collection_labels(books: list[Book], db: Session) -> dict[int, tuple[str | None, str | None]]:
    """The name and the call number prefix of each collection this page's books are filed in.

    One statement for the page, and none at all when nothing on it is filed,
    which is every page in a library that has not made a collection.

    Read here rather than through `Book.collection`, which is a lazy
    relationship: serialising a page of 25 filed books would otherwise issue 25
    SELECTs, the same N+1 this module exists to avoid, arrived at through a
    relationship instead of through a loop. Batching it here also means no
    caller has to remember a `joinedload`, unlike `Book.added_by`, whose cost
    depends on who fetched the rows.

    **No `visible_to`.** It filters books, and there is not a book in this
    query: it reads the label a row already in the caller's hands points at.

    **And the safety is upstream and named, not checked here.** A collection's
    name *is* a disclosure, which is what `shelving.Shelving` decides; what
    makes this read safe is that every id reaching it came off a row a Shelf
    produced, so the caller is being told the name of a shelf a book they can
    already see is filed on. **Nothing in the signature says so**: it takes a
    plain `list[Book]`, and the public path solved the same problem with a type
    rather than a sentence (`books_to_public_out` takes `shelf.Outbound`). So
    this comment is the guarantee, and a caller handing it books from anywhere
    but a Shelf breaks it silently.

    The **count** is filtered where it is served, which is `Shelving.counts`.
    """
    ids = {book.collection_id for book in books if book.collection_id is not None}
    if not ids:
        return {}
    rows = (
        db.query(Collection.id, Collection.name, Collection.call_number_prefix)
        .filter(Collection.id.in_(ids))
        .all()
    )
    return {row.id: (row.name, row.call_number_prefix) for row in rows}


def books_to_out(books: list[Book], current_user: User, db: Session) -> list[BookOut]:
    """Serialise a page of books, adding the per-request fields.

    **The cost is a fixed number of statements, constant in the size of the
    page.** One more when the page holds a book filed in a collection, because
    that statement is issued only when there is one, and one more when an
    admin's page holds a book lent to a patron (`patrons.named_on_loans`).
    **Plus one per distinct `added_by` the session has not already loaded.**

    **Only the constant is held by a test**, as a ceiling in
    `tests/test_serialisation.py`: the conditional statements need a page shaped
    to trigger them.
    """
    if not books:
        return []

    book_ids = [book.id for book in books]

    # `rereading_filtered_rows`, not a shelf: this is not a visibility
    # question. These ids came out of a query that applied the predicate, and
    # this re-reads the same rows to populate a relationship on the objects
    # already in hand. Filtering here would answer a question nobody asked.
    #
    # Tags in one query for the whole page. `BookOut.model_validate` reads
    # `book.tags`, which is a lazy relationship, so without this a page of 25
    # books issued 25 extra SELECTs: the identical N+1 this function exists to
    # avoid, arrived by a different door. Re-querying rows already in the
    # identity map looks redundant and is not: it is what populates the
    # collection, and the objects handed back are the same ones.
    #
    # `classifications` rides along for the same reason and costs one more
    # SELECT for the whole page, not one per book: `selectinload` issues a
    # statement per relationship, so each option here is one statement of the
    # count above.
    #
    # `identifiers` is the third and the eighth statement. Same shape, same
    # reason, and the same trade stated plainly: a Book's store identifiers are
    # on `BookOut`, so without this line `model_validate` reads the collection
    # lazily and every page costs one SELECT per book. `MAX_IDENTIFIERS_PER_BOOK`
    # is what bounds the rows this drags onto a listing.
    #
    # **`Loading.SERIALISED` depends on this line and deliberately loads no
    # tags of its own**, so deleting it does not restore a shelf-side eager
    # load: it reinstates the N+1 at every caller at once. `shelf.py`'s
    # `Loading` docstring carries the measurement.
    rereading_filtered_rows(db, book_ids).options(
        selectinload(Book.tags),
        defaultload(Book.instance).selectinload(Instance.classifications),
        defaultload(Book.instance).selectinload(Instance.identifiers),
        # The ninth, for `identifiers`' reason; `MAX_ONLINE_LINKS_PER_BOOK`
        # bounds the rows.
        defaultload(Book.instance).selectinload(Instance.online_links),
        # The label `BookOut.record_catalogue_label` reads. Joined into the
        # statement above rather than a statement of its own, so a page costs the
        # same however many typed catalogues it names; left lazy, each distinct
        # one is a SELECT.
        defaultload(Book.instance).joinedload(Instance.typed_catalogue),
    ).all()

    # One statement for the whole page, which is why the door is plural: the
    # singular form of this question turns a listing into the N+1 this function
    # exists to prevent. The two joinedloads the badge needs are the door's, so
    # `loan_summary` below reads both without a statement per row.
    active_loans = Loans.open_on(db, book_ids)
    named = patrons.named_on_loans(db, current_user, active_loans.values())

    # One query for the whole page, not one per book. The row carries the
    # status, the rating and both dates, so adding those three fields cost no
    # extra statements: the fetch was already here.
    user_books = Reading.by(db, current_user.id).of(book_ids)

    latest_progress = _latest_progress(book_ids, current_user, db)
    # `discuss_with`, not `discussers`: the module function of that name is
    # imported at the top of this file, and a local binding would shadow it
    # for the whole of this function body.
    discuss_with = _discussers(book_ids, db)
    # Only when something on the page is a copy, so the ordinary page pays
    # nothing for a feature almost no book uses.
    copy_counts = _copy_counts(books, current_user, db)
    # Same conditional shape, same reason: a library with no collections pays
    # nothing for the feature.
    collections_of = _collection_labels(books, db)

    results: list[BookOut] = []
    for book in books:
        loan = active_loans.get(book.id)
        rating, started_at, finished_at, wants_to_discuss = _my_reading(user_books, book.id)
        progress_page, progress_percent, progress_recorded_at = _my_progress(
            latest_progress.get(book.id), book.page_count
        )
        # `.get`, not indexing: the row can vanish between the two statements,
        # and a name nobody can look up is a null rather than a 500 in the
        # middle of a listing. Unfiled reads key 0, which no collection holds.
        shelf_name, shelf_prefix = collections_of.get(book.collection_id or 0, _UNFILED)

        # **Every field named once, in one expression.** This was twelve
        # assignments onto a model built with a default for each of them, so a
        # thirteenth field could be declared and never written and the response
        # was a well formed 200 carrying the default. `ViewerFields` has no
        # defaults, so the same omission is a `TypeError` here.
        viewer = ViewerFields(
            active_loan=loan_summary(loan, named) if loan else None,
            collection_name=shelf_name,
            call_number_prefix=shelf_prefix,
            copy_count=copy_counts.get(book.instance_id, 1),
            discuss_with=discuss_with.get(book.id, []),
            # No row means unread, and `status_of` is the one place that says
            # so. It also coerces back to the enum, which matters because the
            # column is a plain VARCHAR.
            my_status=user_books.status_of(book.id),
            my_rating=rating,
            my_started_at=started_at,
            my_finished_at=finished_at,
            my_wants_to_discuss=wants_to_discuss,
            my_progress_page=progress_page,
            my_progress_percent=progress_percent,
            my_progress_recorded_at=progress_recorded_at,
        )
        results.append(BookOut.seen_by(BookColumns.model_validate(book), viewer))
    return results


def _my_reading(
    user_books: Records, book_id: int
) -> tuple[int | None, datetime | None, datetime | None, bool]:
    """The caller's rating, start, finish and wish to talk, from their row for
    one Book: no row is no rating, no dates and no wish."""
    user_book = user_books.get(book_id)
    if user_book is None:
        return None, None, None, False
    return user_book.rating, user_book.started_at, user_book.finished_at, bool(user_book.wants_to_discuss)


def _my_progress(
    progress: ReadingProgress | None, page_count: int | None
) -> tuple[int | None, int | None, datetime | None]:
    """The caller's latest page, percent and when it was recorded: no position
    is three nulls, and the percent is `derived_percent`'s."""
    if progress is None:
        return None, None, None
    return progress.page, derived_percent(progress.page, progress.percent, page_count), progress.recorded_at


def book_to_out(book: Book, current_user: User, db: Session) -> BookOut:
    return books_to_out([book], current_user, db)[0]


def books_to_public_out(books: Outbound) -> list[PublicBookOut]:
    """Serialise Books for a reader with no account.

    **`Outbound` and not `Sequence[Book]`.** The rows in one came off a shelf
    with no ownership arm, so this function cannot be handed a member's own
    shelf; it could when the parameter was a list, and a list says nothing about
    whose shelf produced it. See `shelf.Outbound`.

    **It takes no `Session` and no `User`, and that signature is the guarantee
    rather than a convenience.** `books_to_out` above needs both because half
    of `BookOut` depends on who is asking; `PublicBookOut` has no such field, so
    this one structurally cannot issue a per member query. There is no viewer to
    scope one by and no argument that would let a caller supply one.
    `tests/test_serialisation.py::TestThePublicSerialiserCannotAskWhoIsAsking`
    is what holds that, because it is a property of the signature and the
    signature is the only place it can be read off.

    **Zero statements**, provided the caller loaded the three collections
    (`Loading.PUBLISHED`). Without it `model_validate` reads `book.tags`,
    `book.classifications` and `book.online_links` lazily and the page costs
    three statements per Book,
    which is the N+1 `books_to_out` exists to avoid, arrived at through the
    door that has no batching helper to reach for.
    """
    return [PublicBookOut.model_validate(book) for book in books]


def books_to_catalogue_out(books: Outbound, db: Session, *, shows_location: bool) -> list[LibraryBookOut]:
    """Serialise Books for the published catalogue, with the shelf location
    only where `shows_location` is true (library mode).

    **Every record is rebuilt from `PublicBookOut`**, which has no `location`,
    so a household's record leaves it unset and the route's `exclude_unset`
    omits the key: absent, not null. Reading the row straight into
    `LibraryBookOut` would publish a room name.

    **In library mode the locations are the title's**, every place a held copy
    of it stands, as `VisitBookOut.locations` reads them (`_places_by_title`),
    so the internet and the building name the same places for one row. Which
    copies are held is `shelf.held_copies_of`, so a private, withdrawn or not
    owned copy keeps its shelf mark off the internet as it does off the
    station. One statement for the page, and one more for a page holding a
    record set's Book, for its set's note.
    """
    records = [public.model_dump() for public in books_to_public_out(books)]
    if not shows_location:
        return [LibraryBookOut.model_validate(record) for record in records]
    copies = held_copies_of(db, {book.instance_id for book in books})
    places = _places_by_title(copies)
    marks = _call_numbers_by_title(copies)
    notes = _record_set_notes(db, {book.record_set_id for book in books} - {None})
    return [
        LibraryBookOut.model_validate(
            {
                **record,
                "locations": places.get(book.instance_id, []),
                "call_numbers": marks.get(book.instance_id, []),
                "online_only": book.record_set_id is not None,
                "online_note": notes.get(book.record_set_id),
            }
        )
        for book, record in zip(books, records, strict=True)
    ]


def _record_set_notes(db: Session, record_set_ids: set[int | None]) -> dict[int | None, str | None]:
    """Each of these record sets' note to readers, by id: none asked, no statement.

    The Books came through the public shelf, which holds a set's Book only while
    its set is published, so no unpublished set's note is read here.
    """
    if not record_set_ids:
        return {}
    rows = db.execute(select(RecordSet.id, RecordSet.public_note).where(RecordSet.id.in_(record_set_ids)))
    return {row.id: row.public_note for row in rows}


def books_to_visit_out(books: Outbound, db: Session) -> list[VisitBookOut]:
    """Serialise Books for a reader standing in the library: the public record
    and the copies of its title on the shelves.

    **`Outbound`, as `books_to_public_out` takes**, so a member's own shelf
    cannot be handed in. It takes a `Session` for the copies and still no
    `User`: what it adds is a fact about the shelves, the same for every reader.

    **Two statements for the page**, whatever its length: the copies of every
    title on it, then which of them are out. Per Book they would be the N+1
    `books_to_out` exists to avoid.
    """
    held = _held_copies(db, {book.instance_id for book in books})
    return [
        VisitBookOut.model_validate(
            PublicBookOut.model_validate(book).model_dump() | held.get(book.instance_id, _Held()).fields()
        )
        for book in books
    ]


@dataclass
class _Held:
    """The copies of one title on the shelves, as `VisitBookOut` reports them."""

    copies: int = 0
    copies_in: int = 0
    locations: list[str] = field(default_factory=list)
    call_numbers: list[CopyCallNumberOut] = field(default_factory=list)

    def fields(self) -> dict[str, object]:
        return {
            "copies": self.copies,
            "copies_in": self.copies_in,
            "locations": self.locations,
            "call_numbers": self.call_numbers,
        }


def _held_copies(db: Session, instance_ids: set[int]) -> dict[int, _Held]:
    """The copies of each of these titles on the shelves, by instance id.

    Which copies those are is `shelf.held_copies_of`, public whoever asks, so a
    private or trashed copy is neither counted nor placed: it would otherwise
    tell a stranger it exists, by a count or by the shelf mark beside it. What
    this adds is which are out, lent or put aside for a pickup
    (`lending.unavailable_on`), and the tally.
    """
    rows = held_copies_of(db, instance_ids)
    out = unavailable_on(db, [row.id for row in rows], datetime.now(UTC).replace(tzinfo=None))
    places = _places_by_title(rows)
    marks = _call_numbers_by_title(rows)
    held: dict[int, _Held] = {}
    for row in rows:
        title = held.setdefault(
            row.instance_id, _Held(locations=places[row.instance_id], call_numbers=marks[row.instance_id])
        )
        title.copies += 1
        title.copies_in += row.id not in out
    return held


def _places_by_title(copies: list[HeldCopy]) -> dict[int, list[str]]:
    """Where each title's held copies stand, each place once, sorted, by
    instance id: the one reading both `VisitBookOut.locations` and
    `LibraryBookOut.locations` take, so the two doors cannot name different
    places for one title. A title whose copies have no place maps to `[]`."""
    places: dict[int, set[str]] = {}
    for copy in copies:
        title = places.setdefault(copy.instance_id, set())
        if copy.location:
            title.add(copy.location)
    return {instance_id: sorted(found) for instance_id, found in places.items()}


def _call_numbers_by_title(copies: list[HeldCopy]) -> dict[int, list[CopyCallNumberOut]]:
    """The call numbers of each title's held copies, each once, sorted, by
    instance id: the one reading both `VisitBookOut.call_numbers` and
    `LibraryBookOut.call_numbers` take, as `_places_by_title` is for places
    (owner, Q356). A copy with neither a prefix nor an own number is left out,
    since it files under the title's class numbers, which the record carries.
    A title whose copies carry none maps to `[]`."""
    marks: dict[int, set[tuple[str, str]]] = {}
    for copy in copies:
        title = marks.setdefault(copy.instance_id, set())
        if copy.prefix or copy.call_number:
            title.add((copy.prefix or "", copy.call_number or ""))
    return {
        instance_id: [
            CopyCallNumberOut(prefix=prefix or None, number=number or None)
            for prefix, number in sorted(found)
        ]
        for instance_id, found in marks.items()
    }
