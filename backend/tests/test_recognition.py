"""Which existing Book a record is: one arm per answer and per tie rule.

The importers' own tallies for each answer are in `tests/test_importing.py`;
this file drives the index alone, so a wrong answer is named here before it
becomes a wrong count there.
"""

from __future__ import annotations

from datetime import datetime

import pytest
from sqlalchemy import event

import identity
from enums import BookIdentifierScheme
from models import Book, BookIdentifier, User
from recognition import Index, InTrash, Resembles, Seen, Source, Tied, Unknown, _Ladder, recognise_one
from tests.helpers import licensed

DUNE = "9780441013593"
#: The ISBN-10 of `DUNE`'s printing, as a row written before
#: canonicalisation holds it.
DUNE_TEN = "0441013597"
#: An ISBN-13 whose ISBN-10 ends in the check character X, and that ISBN-10
#: as a hand typed row might hold it.
LOWER_X = "9780804429573"
LOWER_X_TEN = "080442957x"


@pytest.fixture
def member(db) -> User:
    user = User(username="reader", password_hash="x")
    db.add(user)
    db.commit()
    return user


@pytest.fixture
def other(db, member) -> User:
    user = User(username="stranger", password_hash="x")
    db.add(user)
    db.commit()
    return user


def _book(db, owner: User, title: str, **fields: object) -> Book:
    book = Book(title=title, added_by_user_id=owner.id, **fields)
    db.add(book)
    db.commit()
    return book


def _copy(db, owner: User, of: Book, **fields: object) -> Book:
    """A second item of `of`'s instance, as the copy button makes it."""
    return _book(db, owner, of.title, instance=of.instance, **fields)


#: When a trashed Book went to the trash. Naive UTC, as the column stores it.
TRASHED = datetime(2026, 1, 1)


class TestTheAnswers:
    def test_one_book_on_the_shelf_answering_is_seen(self, db, member):
        book = _book(db, member, "Dune", isbn=DUNE)

        index = Index.build(db, member.id, Source.CATALOGUE)

        assert index.recognise(title="Elsewhere", isbn=DUNE) == Seen(book.id)

    def test_nothing_answering_is_unknown(self, db, member):
        _book(db, member, "Dune", isbn=DUNE)

        index = Index.build(db, member.id, Source.CATALOGUE)

        assert index.recognise(title="Small Gods", isbn="9780552152976") == Unknown()

    def test_an_isbn_only_the_trash_view_holds_is_in_the_trash(self, db, member, other):
        mine = _book(db, member, "Dune", isbn=DUNE, deleted_at=TRASHED)

        index = Index.build(db, member.id, Source.READING_HISTORY)

        assert index.recognise(title="Elsewhere", isbn=DUNE) == InTrash(frozenset({mine.id}))

    def test_an_isbn_only_a_book_the_member_cannot_see_holds_is_unknown(self, db, member, other):
        """Owner, Q222: a holder nobody here may see decides nothing."""
        _book(db, other, "Secret", isbn=DUNE, is_private=True)

        index = Index.build(db, member.id, Source.READING_HISTORY)

        assert index.recognise(title="Elsewhere", isbn=DUNE) == Unknown()

    def test_another_members_trashed_private_book_is_unknown_rather_than_in_the_trash(
        self, db, member, other
    ):
        """It is in their trash, not this Member's trash view."""
        _book(db, other, "Secret", isbn=DUNE, is_private=True, deleted_at=TRASHED)

        index = Index.build(db, member.id, Source.READING_HISTORY)

        assert index.recognise(title="Elsewhere", isbn=DUNE) == Unknown()

    def test_a_hidden_holder_beside_one_in_the_trash_leaves_the_trash_answer(self, db, member, other):
        """`InTrash` names only the holder this Member could restore, and the
        hidden one changes neither the answer nor its ids."""
        mine = _book(db, member, "Dune", isbn=DUNE, deleted_at=TRASHED)
        _book(db, other, "Dune", isbn=DUNE, is_private=True)

        index = Index.build(db, member.id, Source.READING_HISTORY)

        assert index.recognise(title="Elsewhere", isbn=DUNE) == InTrash(frozenset({mine.id}))

    def test_a_title_on_the_shelf_answers_where_only_a_hidden_book_holds_the_isbn(self, db, member, other):
        """The ladder asks the shelf on both keys, and nothing past it."""
        _book(db, other, "Secret", isbn=DUNE, is_private=True)
        mine = _book(db, member, "Dune")

        index = Index.build(db, member.id, Source.READING_HISTORY)

        assert index.recognise(title="Dune", isbn=DUNE) == Seen(mine.id)

    def test_a_vendors_licensed_ebook_answers_on_neither_key(self, db, member):
        """Owner, Q330: an import never lands on the vendor's record, which a
        load would overwrite."""
        licensed(db, _book(db, member, "Dune", isbn=DUNE).id)

        index = Index.build(db, member.id, Source.CATALOGUE)

        assert index.recognise(title="Dune", isbn=DUNE) == Unknown()

    def test_a_vendors_licensed_ebook_answers_on_no_identifier(self, db, member):
        """The identifier ladders read their own query off the narrowed shelf;
        built from the whole shelf, a Calibre add would land on the vendor's record."""
        book = _book(db, member, "Dune")
        db.add(
            BookIdentifier(
                instance_id=book.instance_id, scheme=BookIdentifierScheme.CALIBRE_UUID, value="b00j4yqkhy"
            )
        )
        db.commit()
        licensed(db, book.id)

        answer = recognise_one(
            db, member.id, Source.CALIBRE, identifiers=[(BookIdentifierScheme.CALIBRE_UUID, "b00j4yqkhy")]
        )

        assert answer == Unknown()


class TestTheLookupLadder:
    """The check a member sees before saving: it warns, and decides nothing."""

    def test_a_title_and_author_match_resembles_rather_than_is_seen(self, db, member):
        """Another edition's ISBN still finds the work, as the weaker answer."""
        mine = _book(db, member, "Dune", author="Frank Herbert", isbn=DUNE)

        index = Index.build(db, member.id, Source.LOOKUP)

        answer = index.recognise(title="Dune", author="Frank Herbert", isbn="9780340960196")
        assert answer == Resembles(frozenset({mine.id}))

    def test_a_book_the_member_cannot_see_answers_as_nothing(self, db, member, other):
        """Shown before any write, any other answer would tell this member that
        a Book somebody keeps private holds the ISBN."""
        _book(db, other, "Dune", author="Frank Herbert", isbn=DUNE, is_private=True)

        index = Index.build(db, member.id, Source.LOOKUP)

        assert index.recognise(title="Dune", author="Frank Herbert", isbn=DUNE) == Unknown()


class TestALadderDeclaresOnlyWhatItReads:
    """`_Ladder` refuses a flag set where nothing reads it."""

    def test_a_title_guess_on_a_ladder_reading_past_the_shelf_is_refused(self):
        """An import ladder with a guessed title would report every title match unmatched."""
        with pytest.raises(ValueError, match="title guess"):
            _Ladder(schemes=None, title=identity.work_key, copies_take_the_lowest=True, title_is_a_guess=True)

    def test_a_title_guess_on_a_ladder_asking_no_title_is_refused(self):
        with pytest.raises(ValueError, match="title guess"):
            _Ladder(
                schemes=None,
                title=None,
                copies_take_the_lowest=True,
                title_is_a_guess=True,
                asks_off_the_shelf=False,
            )

    def test_staying_on_the_shelf_on_a_scheme_ladder_is_refused(self):
        """A scheme ladder never reads past the Shelf's ISBN branch, so the flag would be ignored."""
        with pytest.raises(ValueError, match="only an ISBN ladder"):
            _Ladder(
                schemes=(BookIdentifierScheme.ASIN,),
                title=None,
                copies_take_the_lowest=True,
                asks_off_the_shelf=False,
            )


class TestTheTieRule:
    def test_a_tie_inside_one_instance_takes_the_lowest_id(self, db, member):
        first = _book(db, member, "Dune", isbn=DUNE)
        _copy(db, member, first)

        index = Index.build(db, member.id, Source.READING_HISTORY)

        assert index.recognise(title="Dune", isbn=DUNE) == Seen(first.id)

    def test_two_books_outside_one_instance_are_tied(self, db, member):
        one = _book(db, member, "Dune")
        two = _book(db, member, "Dune")

        index = Index.build(db, member.id, Source.READING_HISTORY)

        assert index.recognise(title="Dune") == Tied(frozenset({one.id, two.id}))

    def test_two_instances_with_copies_sharing_a_key_are_tied(self, db, member):
        one = _book(db, member, "Dune", author="Frank Herbert")
        two = _book(db, member, "Dune", author="Frank Herbert")
        copies = {_copy(db, member, one).id, _copy(db, member, two).id}

        index = Index.build(db, member.id, Source.CATALOGUE)

        assert index.recognise(title="Dune", author="Frank Herbert") == Tied(
            frozenset({one.id, two.id, *copies})
        )

    def test_a_tie_on_the_isbn_does_not_fall_through_to_the_title(self, db, member):
        """Two holders of one identifier are a stronger claim than a title."""
        one = _book(db, member, "Dune", isbn=DUNE)
        two = _book(db, member, "Dune Messiah", isbn=DUNE_TEN)

        index = Index.build(db, member.id, Source.READING_HISTORY)

        assert index.recognise(title="Dune Messiah", isbn=DUNE) == Tied(frozenset({one.id, two.id}))

    def test_readwise_waits_on_a_tie_inside_one_instance(self, db, member):
        """Readwise's ruling of 2026-10-15 stands: the copy rule is the
        importers'. The instance holds the ASIN once, for both copies."""
        first = _book(db, member, "Dune", author="Frank Herbert")
        copy = _copy(db, member, first)
        assert copy.instance_id == first.instance_id
        db.add(
            BookIdentifier(
                instance_id=first.instance_id, scheme=BookIdentifierScheme.ASIN, value="B00B7NPRY8"
            )
        )
        db.commit()

        index = Index.build(db, member.id, Source.HIGHLIGHTS)

        answer = index.recognise(
            title="Dune",
            author="Frank Herbert",
            identifiers=((BookIdentifierScheme.ASIN, "b00b7npry8"),),
        )
        assert isinstance(answer, Tied)


class TestIsbnForms:
    def test_a_stored_isbn_ten_meets_the_isbn_thirteen_a_reader_produces(self, db, member):
        book = _book(db, member, "Dune", isbn=DUNE_TEN)

        index = Index.build(db, member.id, Source.CATALOGUE)

        assert index.recognise(title="Elsewhere", isbn=DUNE) == Seen(book.id)

    def test_a_trashed_isbn_ten_answers_the_isbn_thirteen_from_the_trash(self, db, member):
        book = _book(db, member, "Dune", isbn=DUNE_TEN, deleted_at=TRASHED)

        index = Index.build(db, member.id, Source.CATALOGUE)

        assert index.recognise(title="Elsewhere", isbn=DUNE) == InTrash(frozenset({book.id}))


class TestRemember:
    def test_a_book_created_during_the_import_answers_a_later_row(self, db, member):
        index = Index.build(db, member.id, Source.CATALOGUE)
        book = _book(db, member, "Dune", isbn=DUNE)

        index.remember(book)

        assert index.recognise(title="Elsewhere", isbn=DUNE) == Seen(book.id)
        assert index.sees(book.id)


class TestOneRecord:
    def test_an_asin_stored_in_lower_case_answers_one_sent_in_upper_case(self, db, member):
        """The read for one record compares exact spellings, so the index on
        the value serves it; this is the spelling that rule could lose."""
        book = _book(db, member, "Docker")
        db.add(
            BookIdentifier(instance_id=book.instance_id, scheme=BookIdentifierScheme.ASIN, value="b00j4yqkhy")
        )
        db.commit()

        answer = recognise_one(
            db,
            member.id,
            Source.STORE,
            identifiers=[(BookIdentifierScheme.ASIN, "B00J4YQKHY")],
        )

        assert answer == Seen(book.id)

    def test_a_volume_id_differing_only_in_case_is_another_volume(self, db, member):
        """Google's volume ids are case sensitive, so the case folding an ASIN
        takes would refuse an add of a different volume."""
        book = _book(db, member, "Dune")
        db.add(
            BookIdentifier(
                instance_id=book.instance_id, scheme=BookIdentifierScheme.GOOGLE_BOOKS, value="zytcalfpjgyc"
            )
        )
        db.commit()

        answer = recognise_one(
            db,
            member.id,
            Source.STORE,
            identifiers=[(BookIdentifierScheme.GOOGLE_BOOKS, "zyTCAlFPjgYC")],
        )

        assert answer == Unknown()

    def test_two_books_carrying_one_asin_outside_one_instance_are_tied(self, db, member):
        """The narrowed read admits each holder's shelf row, which the tie rule
        reads the instance from."""
        one, two = _book(db, member, "Docker"), _book(db, member, "Docker, again")
        db.add_all(
            [
                BookIdentifier(
                    instance_id=book.instance_id, scheme=BookIdentifierScheme.ASIN, value="B00J4YQKHY"
                )
                for book in (one, two)
            ]
        )
        db.commit()

        answer = recognise_one(
            db,
            member.id,
            Source.STORE,
            identifiers=[(BookIdentifierScheme.ASIN, "B00J4YQKHY")],
        )

        assert answer == Tied(frozenset({one.id, two.id}))

    def test_an_isbn_stored_with_hyphens_answers_the_canonical_one(self, db, member):
        """The full index keys every stored ISBN through `isbn.parse`, so the
        door has to find the spelling an exact comparison would miss."""
        book = _book(db, member, "Dune", isbn="978-0-441-01359-3")

        assert recognise_one(db, member.id, Source.ADD, isbn=DUNE) == Seen(book.id)

    def test_an_isbn_ten_stored_with_a_lower_case_x_answers_the_canonical_one(self, db, member):
        book = _book(db, member, "Night Train", isbn=LOWER_X_TEN)

        assert recognise_one(db, member.id, Source.ADD, isbn=LOWER_X) == Seen(book.id)

    def test_a_trashed_isbn_stored_with_hyphens_answers_from_the_trash(self, db, member):
        """The narrowed trash read finds the spelling by pattern, as the shelf
        read does, now that no read past the viewer hands it the holder ids."""
        book = _book(db, member, "Dune", isbn="978-0-441-01359-3", deleted_at=TRASHED)

        assert recognise_one(db, member.id, Source.ADD, isbn=DUNE) == InTrash(frozenset({book.id}))

    def test_an_isbn_only_a_hidden_book_holds_answers_nothing_to_one_record(self, db, member, other):
        """Owner, Q222, on the door's read: neither the shelf nor the trash
        view holds it, so the add creates the member's own Book."""
        _book(db, other, "Secret", isbn="978-0-441-01359-3", is_private=True)

        assert recognise_one(db, member.id, Source.ADD, isbn=DUNE) == Unknown()

    def test_an_isbn_sharing_the_characters_in_order_is_not_the_record(self, db, member):
        """The patterns are a superset: a stored value holding the record's
        characters in order among others matches the LIKE, and answers nothing
        because its key is another."""
        _book(db, member, "Elsewhere", isbn="97804410135931")

        assert recognise_one(db, member.id, Source.ADD, isbn=DUNE) == Unknown()

    def test_a_ladder_asking_a_title_is_refused(self, db, member):
        """The narrowed rows hold no Book that shares only the title, so the
        title rung would answer wrongly rather than not at all."""
        with pytest.raises(ValueError, match="asks a title"):
            recognise_one(db, member.id, Source.CATALOGUE, isbn=DUNE)

    def test_an_identifier_of_a_scheme_the_ladder_does_not_ask_reads_nothing(self, db, member):
        """The answer would be the same either way, since `recognise` keys by
        the ladder's schemes too; what the narrowing owes is no read for a
        record carrying none of them."""
        book = _book(db, member, "Dune")
        db.add(
            BookIdentifier(
                instance_id=book.instance_id, scheme=BookIdentifierScheme.CALIBRE_UUID, value="b00j4yqkhy"
            )
        )
        db.commit()
        member_id = member.id
        statements: list[str] = []

        def record(conn, cursor, statement, *rest):
            statements.append(statement)

        event.listen(db.get_bind(), "before_cursor_execute", record)
        try:
            answer = recognise_one(
                db,
                member_id,
                Source.STORE,
                identifiers=[(BookIdentifierScheme.CALIBRE_UUID, "b00j4yqkhy")],
            )
        finally:
            event.remove(db.get_bind(), "before_cursor_execute", record)

        assert (answer, statements) == (Unknown(), [])

    def test_an_identifier_sent_padded_answers_the_stored_one(self, db, member):
        book = _book(db, member, "Docker")
        db.add(
            BookIdentifier(instance_id=book.instance_id, scheme=BookIdentifierScheme.ASIN, value="B00J4YQKHY")
        )
        db.commit()

        answer = recognise_one(
            db,
            member.id,
            Source.STORE,
            identifiers=[(BookIdentifierScheme.ASIN, " B00J4YQKHY ")],
        )

        assert answer == Seen(book.id)

    def test_a_record_with_no_isbn_answers_nothing_on_an_isbn_ladder(self, db, member):
        _book(db, member, "Dune", isbn=DUNE)

        assert recognise_one(db, member.id, Source.ADD, isbn=None) == Unknown()
