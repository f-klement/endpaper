"""Tests for backend/serialisation.py: assembling BookOut.

Exercised directly rather than through a route, because the behaviour under
test is the assembly: two of BookOut's fields are not columns, and both depend
on who is asking.
"""

from datetime import datetime

import pytest
from sqlalchemy import event

from enums import ClassificationScheme, ReadStatus, RecordOrigin
from models import Book, Collection, Loan, ReadingProgress, Tag, User, UserBook
from schemas import ClassificationOut
from serialisation import (
    book_to_out,
    books_to_out,
    loan_summary,
    match_subjects_to_tags,
    patron_card_loan,
    record_loan,
    suggested_tag_ids,
)


@pytest.fixture
def two_books(db):
    books = [Book(title="Dune"), Book(title="Neuromancer")]
    db.add_all(books)
    db.commit()
    for book in books:
        db.refresh(book)
    return books


class TestMatchSubjectsToTags:
    def test_it_matches_case_insensitively(self):
        tags = [Tag(id=1, name="Fantasy")]
        assert match_subjects_to_tags(["EPIC FANTASY"], tags) == [1]

    def test_it_ignores_a_parenthetical_suffix_on_the_tag(self):
        """ "Young Adult (13-18)" has to match a source saying "young adult"."""
        tags = [Tag(id=7, name="Young Adult (13 to 18)")]
        assert match_subjects_to_tags(["young adult fiction"], tags) == [7]

    def test_no_subjects_matches_nothing(self):
        assert match_subjects_to_tags([], [Tag(id=1, name="Fantasy")]) == []

    def test_an_unrelated_subject_matches_nothing(self):
        assert match_subjects_to_tags(["cookery"], [Tag(id=1, name="Fantasy")]) == []

    @pytest.mark.parametrize(
        ("subject", "tag"),
        [
            ("Software engineering", "War"),
            ("Outer Party", "Art"),
            ("thoughtcrime", "Crime"),
            ("Trous noirs (astronomie)", "Noir"),
            ("Gegenwartsliteratur ab 1945", "Art"),
        ],
    )
    def test_a_tag_name_inside_a_longer_word_is_not_a_match(self, subject, tag):
        """Five live false positives, four English and one German.

        A bare substring match read every one of these as a suggestion, and the
        web client pre-selects them, so they were written unless somebody
        unticked them. Measured 2026-08-24 over 12 English books and 10 German
        ISBNs: 12 of 32 suggestions were wrong, and all 5 of the German ones.
        """
        assert match_subjects_to_tags([subject], [Tag(id=1, name=tag)]) == []

    def test_a_tag_name_ending_in_punctuation_still_matches(self):
        """The boundary is a lookaround rather than `\\b`, because `\\b` after a
        `+` asserts that a word character follows."""
        assert match_subjects_to_tags(["C++ programming"], [Tag(id=1, name="C++")]) == [1]

    def test_a_plural_subject_no_longer_proposes_the_singular_tag(self):
        """What word boundaries cost, pinned rather than left to be
        rediscovered: `fiction classics` stopped proposing **Classic**, on 2 of
        12 live books. Allowing an optional trailing `s` recovers it and also
        recovers two wrong suggestions, which is why it was not taken."""
        assert match_subjects_to_tags(["fiction classics"], [Tag(id=1, name="Classic")]) == []


class TestSuggestedTagIds:
    """Two routes to one list, and they fail on opposite records."""

    TAGS = [Tag(id=1, name="Computing"), Tag(id=2, name="Fiction")]

    def _ddc(self, number: str) -> ClassificationOut:
        return ClassificationOut(scheme=ClassificationScheme.DDC, number=number)

    def test_an_english_caption_still_matches_by_name(self):
        assert suggested_tag_ids(["Computing"], [], self.TAGS) == [1]

    def test_a_german_record_resolves_through_its_number(self):
        """ "004 Informatik" matches no English tag name, and this is the whole
        reason the number is stored."""
        assert suggested_tag_ids(["Informatik"], [self._ddc("004")], self.TAGS) == [1]

    def test_a_tag_found_by_both_routes_is_suggested_once(self):
        assert suggested_tag_ids(["Computing"], [self._ddc("004")], self.TAGS) == [1]

    def test_an_lcc_number_is_not_projected(self):
        """Only DDC has a division mapping short enough to ship."""
        entry = ClassificationOut(scheme=ClassificationScheme.LCC, number="QA76.73.P98")
        assert suggested_tag_ids([], [entry], self.TAGS) == []

    def test_a_number_with_no_mapped_tag_suggests_nothing(self):
        assert suggested_tag_ids([], [self._ddc("040")], self.TAGS) == []

    def test_nothing_at_all_suggests_nothing(self):
        assert suggested_tag_ids([], [], self.TAGS) == []


class TestLoanSummary:
    def test_it_leaves_the_book_out(self, db, admin, member, two_books):
        """The caller is already holding the book this loan belongs to, and
        populating it would trigger a lazy load per book."""
        loan = Loan(
            book_id=two_books[0].id,
            loaned_to_user_id=member["user"]["id"],
            loaned_by_user_id=admin["user"]["id"],
        )
        db.add(loan)
        db.commit()

        assert loan_summary(loan, {}).book is None

    def test_it_carries_an_external_borrower_name(self, db, admin, two_books):
        """Without this the badge on a book lent to a neighbour reads "Loaned
        to" and then nothing."""
        loan = Loan(
            book_id=two_books[0].id,
            loaned_to_name="the neighbour",
            loaned_by_user_id=admin["user"]["id"],
        )
        db.add(loan)
        db.commit()

        summary = loan_summary(loan, {})
        assert summary.loaned_to_name == "the neighbour"
        assert summary.loaned_to is None


class TestAReadingRoomLoanIsMarkedOnEveryRow:
    """`in_building` on the patron's card and the staff record (ticket 848),
    and never on the record's row for a copy the viewer may not see (Q132)."""

    NOW = datetime(2026, 12, 2, 12)

    @pytest.fixture
    def in_building(self, db, admin, two_books) -> Loan:
        loan = Loan(book_id=two_books[0].id, loaned_to_name="Kim", loaned_by_user_id=admin["user"]["id"])
        loan.in_building = True
        db.add(loan)
        db.commit()
        return loan

    def test_the_record_marks_it_on_a_copy_the_viewer_sees(self, in_building):
        assert record_loan(in_building, {in_building.book_id: "Dune"}, self.NOW).in_building is True

    def test_the_record_does_not_mark_it_on_a_hidden_copy(self, in_building):
        row = record_loan(in_building, {}, self.NOW)
        assert (row.title, row.in_building) == (None, False)

    def test_the_patrons_card_marks_it(self, in_building):
        assert patron_card_loan(in_building, self.NOW, 0).in_building is True


class TestBooksToOut:
    def test_an_empty_page_costs_no_queries(self, db, admin):
        user = db.get(User, admin["user"]["id"])
        assert books_to_out([], user, db) == []

    def test_a_book_nobody_has_touched_reads_as_unread(self, db, admin, two_books):
        """A user_books row only appears once a status is set, so absence is
        the common case rather than an edge one."""
        user = db.get(User, admin["user"]["id"])

        out = book_to_out(two_books[0], user, db)

        assert out.my_status is ReadStatus.UNREAD
        assert out.my_rating is None
        assert out.active_loan is None

    def test_the_status_is_coerced_back_to_the_enum(self, db, admin, two_books):
        """The column is a plain VARCHAR. Assigning the str onto an enum-typed
        Pydantic field skips validation and serialises with a warning."""
        user = db.get(User, admin["user"]["id"])
        db.add(UserBook(user_id=user.id, book_id=two_books[0].id, status="read"))
        db.commit()

        out = book_to_out(two_books[0], user, db)

        assert out.my_status is ReadStatus.READ

    def test_two_accounts_see_the_same_row_differently(self, db, admin, member, two_books):
        """The reason a BookOut must never be cached across users."""
        them = db.get(User, member["user"]["id"])
        me = db.get(User, admin["user"]["id"])
        db.add(UserBook(user_id=me.id, book_id=two_books[0].id, status="read"))
        db.commit()

        assert book_to_out(two_books[0], me, db).my_status is ReadStatus.READ
        assert book_to_out(two_books[0], them, db).my_status is ReadStatus.UNREAD

    def test_a_page_costs_the_same_whatever_its_size(self, db, admin, two_books):
        """The N+1 this function exists to avoid, pinned by measurement rather
        than by reading. Listing 25 books cost 53 SELECTs once. It had already
        come back by a different door when this test was written: `BookOut`
        reads `book.tags`, which is lazy, so a page cost one more query per
        book on top of the constant three."""
        user = db.get(User, admin["user"]["id"])
        # Touch every column first. The rows expired at the last commit, so
        # otherwise the first call pays for reloading them and the measurement
        # is of the ORM's identity map rather than of this function.
        for book in two_books:
            _ = book.title

        statements: list[str] = []

        @event.listens_for(db.get_bind(), "before_cursor_execute")
        def record(conn, cursor, statement, *args):
            statements.append(statement)

        try:
            books_to_out(two_books, user, db)
            for_two = len(statements)
            statements.clear()
            books_to_out(two_books[:1], user, db)
            for_one = len(statements)
        finally:
            event.remove(db.get_bind(), "before_cursor_execute", record)

        assert for_two == for_one

    def test_a_page_costs_no_more_than_its_constant_statements(self, db, admin, two_books):
        """The relative measurements below catch a new *per book* query; only
        this ceiling catches a new constant one. Raise it only with a reason.

        The page holds no copy and no filed book, which are the two conditional
        statements the docstring accounts for separately, and the books were
        added by nobody, so no `added_by` row is lazily loaded.
        """
        user = db.get(User, admin["user"]["id"])
        for book in two_books:
            _ = book.title
        # A first call outside the measured window. The last commit left the
        # session needing a fresh savepoint, and the listener counts it.
        books_to_out(two_books, user, db)

        statements: list[str] = []

        @event.listens_for(db.get_bind(), "before_cursor_execute")
        def record(conn, cursor, statement, *args):
            statements.append(statement)

        try:
            books_to_out(two_books, user, db)
        finally:
            event.remove(db.get_bind(), "before_cursor_execute", record)

        assert len(statements) <= 10, statements

    def test_a_page_naming_a_typed_catalogue_costs_what_a_page_naming_none_does(
        self, db, admin, two_books, typed_catalogue
    ):
        """The label rides the page's own statement; lazy, it is one more per catalogue.

        Prepared before either page is measured, for the commit's reason
        `TestCopyCount.test_a_page_holding_a_copy_costs_what_a_page_without_one_does` gives.
        """
        typed = [Book(title="Dune"), Book(title="Neuromancer")]
        for book in typed:
            book.instance.record_origin = RecordOrigin.TYPED_CATALOGUE
            book.instance.record_typed_catalogue = typed_catalogue
        db.add_all(typed)
        db.commit()
        db.expire_all()
        user = db.get(User, admin["user"]["id"])
        for book in [*two_books, *typed]:
            _ = book.title

        statements: list[str] = []

        @event.listens_for(db.get_bind(), "before_cursor_execute")
        def record(conn, cursor, statement, *args):
            statements.append(statement)

        try:
            books_to_out(two_books, user, db)
            without = len(statements)
            statements.clear()
            labels = [out.record_catalogue_label for out in books_to_out(typed, user, db)]
            with_typed = len(statements)
        finally:
            event.remove(db.get_bind(), "before_cursor_execute", record)

        assert labels == ["A regional catalogue"] * 2, "no label was read, so this measures nothing"
        assert with_typed == without


class TestCopyCount:
    """`copy_count` is 1 for almost every book, and the number is what stops the
    grid looking like it has double-added something."""

    def test_a_book_alone_on_its_instance_reads_one(self, db, admin, two_books):
        user = db.get(User, admin["user"]["id"])
        assert book_to_out(two_books[0], user, db).copy_count == 1

    def test_two_items_of_one_instance_read_two(self, db, admin, two_books):
        two_books[1].instance = two_books[0].instance
        db.commit()
        user = db.get(User, admin["user"]["id"])

        assert book_to_out(two_books[0], user, db).copy_count == 2

    def test_it_counts_only_what_the_caller_may_see(self, db, admin, member, two_books):
        """A member who makes their own copy private does not thereby announce
        it on everybody else's card."""
        two_books[1].instance = two_books[0].instance
        two_books[1].is_private = True
        two_books[1].added_by_user_id = admin["user"]["id"]
        db.commit()
        them = db.get(User, member["user"]["id"])

        assert book_to_out(two_books[0], them, db).copy_count == 1

    def test_a_page_holding_a_copy_costs_what_a_page_without_one_does(self, db, admin, two_books):
        """The measurement behind the constant in `books_to_out`'s docstring.

        The count is asked for every page, since only it can say an instance
        has a second item, so a copy on the page adds nothing. A per-book query
        here would be the exact N+1 that module exists to avoid.

        Both pages are prepared before either is measured, and nothing commits
        in between. A commit inside the measured window makes the session open
        a fresh savepoint on its next statement, and that savepoint is counted
        as a query by the listener: the first version of this test read the
        difference as two.
        """
        first = Book(title="Dune")
        pair = [first, Book(instance=first.instance)]
        db.add_all(pair)
        db.commit()
        user = db.get(User, admin["user"]["id"])
        for book in [*two_books, *pair]:
            _ = book.title

        statements: list[str] = []

        @event.listens_for(db.get_bind(), "before_cursor_execute")
        def record(conn, cursor, statement, *args):
            statements.append(statement)

        try:
            books_to_out(two_books, user, db)
            without = len(statements)
            statements.clear()
            books_to_out(pair, user, db)
            with_copies = len(statements)
        finally:
            event.remove(db.get_bind(), "before_cursor_execute", record)

        assert book_to_out(pair[0], user, db).copy_count == 2, "the pair is no copy, so this measures nothing"
        assert with_copies == without


class TestCollectionName:
    """The name is a projection of the row `collection_id` points at, batched
    for the page. Nothing writes it, so a rename is visible on the next fetch
    without anything being migrated."""

    def test_an_unfiled_book_carries_no_name(self, db, admin, two_books):
        user = db.get(User, admin["user"]["id"])
        out = book_to_out(two_books[0], user, db)

        assert out.collection_id is None
        assert out.collection_name is None

    def test_a_filed_book_carries_the_name(self, db, admin, two_books):
        shelf = Collection(name="Ebooks")
        db.add(shelf)
        db.commit()
        two_books[0].collection_id = shelf.id
        db.commit()
        user = db.get(User, admin["user"]["id"])

        assert book_to_out(two_books[0], user, db).collection_name == "Ebooks"

    def test_it_costs_exactly_one_extra_statement(self, db, admin, two_books):
        """The measurement behind the count in `books_to_out`'s docstring, and
        the reason the name is not read through `Book.collection`: a lazy
        relationship would issue one statement per filed book on the page.

        Prepared the same way as the copy-count measurement above, and for the
        same reason: a commit inside the measured window would be counted as a
        query when the session opens its next savepoint.
        """
        shelf = Collection(name="Ebooks")
        db.add(shelf)
        db.commit()
        filed = [
            Book(title="One", collection_id=shelf.id),
            Book(title="Two", collection_id=shelf.id),
        ]
        db.add_all(filed)
        db.commit()
        user = db.get(User, admin["user"]["id"])
        for book in [*two_books, *filed]:
            _ = book.title

        statements: list[str] = []

        @event.listens_for(db.get_bind(), "before_cursor_execute")
        def record(conn, cursor, statement, *args):
            statements.append(statement)

        try:
            books_to_out(two_books, user, db)
            without = len(statements)
            statements.clear()
            books_to_out(filed, user, db)
            with_collections = len(statements)
        finally:
            event.remove(db.get_bind(), "before_cursor_execute", record)

        assert with_collections == without + 1


class TestWhoWantsToBeAsked:
    """`discuss_with` is the one per-member field on this payload that is not
    scoped to the caller, and the reason is the whole feature: a marker only
    its owner can see is not a way to be asked about anything."""

    def test_nobody_offered_is_an_empty_list(self, db, admin, two_books):
        user = db.get(User, admin["user"]["id"])
        out = book_to_out(two_books[0], user, db)
        assert out.my_wants_to_discuss is False
        assert out.discuss_with == []

    def test_it_carries_another_members_offer(self, db, admin, member, two_books):
        me = db.get(User, admin["user"]["id"])
        them = db.get(User, member["user"]["id"])
        db.add(UserBook(user_id=them.id, book_id=two_books[0].id, wants_to_discuss=True))
        db.commit()

        out = book_to_out(two_books[0], me, db)

        assert out.my_wants_to_discuss is False
        assert [user.username for user in out.discuss_with] == ["member"]

    def test_it_does_not_bleed_between_books_on_a_page(self, db, admin, member, two_books):
        me = db.get(User, admin["user"]["id"])
        them = db.get(User, member["user"]["id"])
        db.add(UserBook(user_id=them.id, book_id=two_books[1].id, wants_to_discuss=True))
        db.commit()

        first, second = books_to_out(two_books, me, db)

        assert first.discuss_with == []
        assert [user.username for user in second.discuss_with] == ["member"]

    def test_a_row_with_the_flag_off_is_not_listed(self, db, admin, two_books):
        user = db.get(User, admin["user"]["id"])
        db.add(
            UserBook(
                user_id=user.id,
                book_id=two_books[0].id,
                status=ReadStatus.READ,
                wants_to_discuss=False,
            )
        )
        db.commit()

        assert book_to_out(two_books[0], user, db).discuss_with == []


class TestDerivedPercent:
    """`page / page_count`, else the recorded percent, else nothing.

    Derived on every read rather than stored beside the position, so a metadata
    refresh that corrects a page count corrects every bar with it.
    """

    def test_a_page_against_a_known_count(self):
        from serialisation import derived_percent

        assert derived_percent(50, None, 200) == 25

    def test_a_page_with_no_count_derives_nothing(self):
        """Which is why an audiobook records a percent instead."""
        from serialisation import derived_percent

        assert derived_percent(50, None, None) is None

    def test_a_zero_page_count_is_treated_as_unknown(self):
        from serialisation import derived_percent

        assert derived_percent(50, None, 0) is None

    def test_a_recorded_percent_is_used_as_is(self):
        from serialisation import derived_percent

        assert derived_percent(None, 40, 200) == 40

    def test_nothing_recorded_derives_nothing(self):
        from serialisation import derived_percent

        assert derived_percent(None, None, 200) is None

    def test_a_page_past_the_count_clamps(self):
        """Provider page counts are off by one often enough that the last page
        computes past 100."""
        from serialisation import derived_percent

        assert derived_percent(205, None, 200) == 100


class TestThePublicSerialiserCannotAskWhoIsAsking:
    """`books_to_public_out` takes no `Session` and no `User`.

    That is a property of the **signature**, and the signature is the only place
    it can be read off, so it is asserted here rather than argued in a comment.
    `books_to_out` beside it needs both, because half of `BookOut` depends on who
    is asking; nothing on `PublicBookOut` does, so this one structurally cannot
    issue a per member query. There is no viewer to scope one by and no argument
    a caller could use to supply one.
    """

    @staticmethod
    def _annotations() -> dict:
        import inspect

        from serialisation import books_to_public_out

        return {
            name: parameter.annotation
            for name, parameter in inspect.signature(books_to_public_out).parameters.items()
        }

    def test_it_takes_exactly_one_argument(self):
        assert list(self._annotations()) == ["books"]

    def test_no_parameter_is_a_session_or_a_member(self):
        """Named types rather than a count, so a second argument that happened
        to be harmless would not be needed to keep this true, and a `Session`
        smuggled in as the second element of a tuple still fails."""
        rendered = " ".join(str(a) for a in self._annotations().values())
        assert "Session" not in rendered
        assert "User" not in rendered

    def test_the_visit_serialiser_takes_rows_and_a_session_and_no_member(self):
        """`books_to_visit_out` needs the Session for the copies on the shelves,
        and nothing it adds depends on who is asking, so it takes no `User`."""
        import inspect

        from serialisation import books_to_visit_out

        parameters = inspect.signature(books_to_visit_out).parameters
        assert list(parameters) == ["books", "db"]
        assert "User" not in " ".join(str(p.annotation) for p in parameters.values())

    def test_the_signed_in_serialiser_still_takes_both(self):
        """The diagonal. Without it the assertions above would pass on a
        `books_to_out` that had quietly stopped scoping to a member."""
        import inspect

        from serialisation import books_to_out

        assert list(inspect.signature(books_to_out).parameters) == [
            "books",
            "current_user",
            "db",
        ]

    def test_it_serialises_rows_after_the_session_is_closed(self):
        """The behavioural half of the same claim.

        The rows are loaded exactly as `Loading.PUBLISHED` loads them and the
        session is then **closed**, so any lazy load this serialiser attempted
        would raise `DetachedInstanceError` rather than quietly issuing a
        statement. That is a stronger statement than counting statements: it
        fails on the attempt rather than on the cost of it.
        """
        from database import SessionLocal
        from models import Book
        from serialisation import books_to_public_out
        from shelf import Loading, Shelf

        session = SessionLocal()
        try:
            session.add(Book(title="Public", author="A Writer"))
            session.commit()
            books, _ = Shelf.seen_by_the_public(session).outbound_page(
                0, 10, Book.title.asc(), load=Loading.PUBLISHED
            )
        finally:
            session.close()

        assert [out.title for out in books_to_public_out(books)] == ["Public"]

    def test_the_rows_it_takes_can_only_have_come_from_a_shelf_with_no_viewer(self):
        """The signature is the boundary, so the type on it is the assertion.

        A list of Books says nothing about whose shelf produced it, which is
        what `shelf.Outbound` exists to carry. Asserted here because a
        signature is the one place it can be read off.
        """
        from shelf import Outbound

        assert self._annotations()["books"] is Outbound


class TestTheCallersOwnRecordReachesItsFields:
    def test_the_start_and_the_finish_land_in_their_own_fields(self, db, admin, two_books):
        user = db.get(User, admin["user"]["id"])
        started, finished = datetime(2026, 1, 1), datetime(2026, 2, 1)
        db.add(UserBook(user_id=user.id, book_id=two_books[0].id, started_at=started, finished_at=finished))
        db.commit()

        out = book_to_out(two_books[0], user, db)

        assert out.my_started_at is not None
        assert out.my_finished_at is not None
        assert (out.my_started_at.replace(tzinfo=None), out.my_finished_at.replace(tzinfo=None)) == (
            started,
            finished,
        )

    def test_a_page_is_served_with_the_percent_the_page_count_makes_of_it(self, db, admin, two_books):
        user = db.get(User, admin["user"]["id"])
        two_books[0].page_count = 200
        db.add(ReadingProgress(user_id=user.id, book_id=two_books[0].id, page=50))
        db.commit()

        out = book_to_out(two_books[0], user, db)

        assert (out.my_progress_page, out.my_progress_percent) == (50, 25)
