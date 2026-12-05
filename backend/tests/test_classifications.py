"""What may be written to `classifications`, in what order, and what heals.

The ceiling and the drop rule are exercised through the routes in
`tests/routers/test_books_classifications.py`, which is where a member meets
them. What is pinned here is the module's own three rules: how a null kind is
read, which heading a full book loses, and the one path by which a row written
before the kind column existed is ever corrected.
"""

import pathlib
import sys
from datetime import datetime
from xml.etree import ElementTree

import pytest
from sqlalchemy import insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import decoders
import marc_fields
import metadata
from catalogue import Heading
from classifications import KIND_ORDER, add_headings, bounded_headings, kind_of
from database import engine
from enums import ClassificationScheme, HeadingKind
from models import Book, Classification
from schemas import MAX_CLASSIFICATIONS_PER_BOOK
from schemas.classification import ClassificationIn
from tests.corpus import application_modules

#: Read by the suite runner's tree guards mode, so a branch changing a decoder
#: table in `metadata.py` or `opds.py` runs the reader rule.
TREE_GUARDS = {
    "TestEveryReaderIsAnsweredAndTheMarcReadersBuildHeadings": ("application_modules",),
}


class TestReadingAKindOffARow:
    """`kind_of` is the only interpreter of the null, so it carries the fallback."""

    def test_a_row_no_record_ever_declared_for_is_a_subject(self):
        assert kind_of(None) is HeadingKind.SUBJECT

    @pytest.mark.parametrize("kind", list(HeadingKind))
    def test_every_member_reads_back_as_itself(self, kind):
        assert kind_of(kind) is kind

    def test_every_kind_has_a_rank(self):
        """`KIND_ORDER` is indexed rather than `get`, so a member added without
        a rank is a `KeyError` on the next lookup rather than a silent tie."""
        assert set(KIND_ORDER) == set(HeadingKind)


#: Every kind a writer may store: the enum, less the member that is the null.
#:
#: **Derived rather than listed**, and it is the derivation that is the point:
#: `models._enum_check` builds `ck_classifications_kind` off the same rule, so a
#: member added to `HeadingKind` with no revision behind it is refused by the
#: database and red here, rather than invisible to a list of literals.
_STORABLE = [kind for kind in HeadingKind if kind is not HeadingKind.SUBJECT]


class TestASubjectIsNeverAValueTheColumnHolds:
    """A subject is the null, and the two enforcements of that.

    Why a stored `subject` would be wrong is `enums.HeadingKind`'s argument.
    What is pinned here is that neither route can store one: the client facing
    one, which normalises, and the database, which refuses.
    """

    def test_a_client_posting_subject_gets_the_null_it_means(self):
        assert (
            ClassificationIn(
                scheme=ClassificationScheme.GND, number="4139307-7", kind=HeadingKind.SUBJECT
            ).kind
            is None
        )

    def test_every_other_kind_is_left_alone(self):
        """Anti vacuity: a validator returning None for everything would pass
        the test above and throw the feature away."""
        for kind in _STORABLE:
            assert (
                ClassificationIn(scheme=ClassificationScheme.GND, number="4139307-7", kind=kind).kind is kind
            )

    @pytest.mark.parametrize("stored", ["subject", "pwned", "SUBJECT", ""])
    def test_the_database_refuses_what_no_writer_should_send(self, db, stored):
        """`ck_classifications_kind`, against the route that has no validator.

        `backup.restore` inserts through Core, where neither a Pydantic model
        nor a `@validates` hook fires, so an archive decides this value. Without
        the constraint one such row raises inside `ClassificationOut`,
        `PublicClassificationOut` and `HeadingFacetOut` alike, which 500s the
        member listing, the facet endpoint and the unauthenticated public
        catalogue, for good. This is `b8e2f4c7a913`'s failure on a new column.
        """
        book = Book(title="Praxiswissen Docker")
        db.add(book)
        db.flush()

        with pytest.raises(IntegrityError):
            db.execute(
                insert(Classification).values(
                    instance_id=book.instance_id,
                    scheme=ClassificationScheme.GND,
                    number="4139307-7",
                    sort_key="4139307-7",
                    kind=stored,
                )
            )
        db.rollback()

    @pytest.mark.parametrize("stored", [*_STORABLE, None])
    def test_the_database_accepts_what_a_writer_does_send(self, db, stored):
        """The other side, so the constraint is not simply refusing everything,
        and the arm that asks the **migrated** database about a kind the enum
        offers. A member added to `HeadingKind` fails here until a revision
        widens the constraint to match `models._enum_check`'s text."""
        book = Book(title="Praxiswissen Docker")
        db.add(book)
        db.flush()
        db.execute(
            insert(Classification).values(
                instance_id=book.instance_id,
                scheme=ClassificationScheme.GND,
                number="4139307-7",
                sort_key="4139307-7",
                kind=stored,
            )
        )

        assert db.query(Classification).count() == 1


class TestWhichHeadingAFullBookKeeps:
    """The kind outranks the scheme, which is what stops a disc winning."""

    def test_a_carrier_is_dropped_before_a_subject_from_any_scheme(self):
        """The case the ordering was changed for. A GND carrier used to sort
        ahead of an LCSH subject on the strength of `SCHEME_ORDER` alone, so a
        full book kept the disc and lost the heading."""
        entries = [
            Heading(ClassificationScheme.GND, "4139307-7", "CD-ROM", HeadingKind.CARRIER),
        ] + [
            Heading(ClassificationScheme.LCSH, f"Treasure troves {index}")
            for index in range(MAX_CLASSIFICATIONS_PER_BOOK)
        ]

        kept = bounded_headings(entries)

        assert len(kept) == MAX_CLASSIFICATIONS_PER_BOOK
        assert "4139307-7" not in {heading.number for heading in kept}

    def test_a_content_type_is_kept_ahead_of_a_carrier(self):
        entries = [
            Heading(ClassificationScheme.GND, "4139307-7", "CD-ROM", HeadingKind.CARRIER),
            Heading(
                ClassificationScheme.GND,
                "1071854844",
                "Fiktionale Darstellung",
                HeadingKind.CONTENT,
            ),
        ]

        assert [heading.number for heading in bounded_headings(entries)] == [
            "1071854844",
            "4139307-7",
        ]

    def test_a_content_type_survives_a_book_full_of_subject_headings(self):
        """The heading `#162` names as the reason not to refuse the content
        vocabulary, and the case a rank of its own would have lost.

        `CONTENT` ties with `SUBJECT` rather than sitting between it and
        `CARRIER`, so a content type falls through to `SCHEME_ORDER`, where GND
        already outranked LCSH. Given its own rank it would be dropped before
        every Library of Congress subject, which is a heading the ticket
        protects being lost by the change that was meant to protect it.
        """
        entries = [
            Heading(
                ClassificationScheme.GND,
                "1071854844",
                "Fiktionale Darstellung",
                HeadingKind.CONTENT,
            )
        ] + [
            Heading(ClassificationScheme.LCSH, f"Treasure troves {index}")
            for index in range(MAX_CLASSIFICATIONS_PER_BOOK)
        ]

        kept = {heading.number for heading in bounded_headings(entries)}

        assert "1071854844" in kept

    def test_the_scheme_still_decides_within_one_kind(self):
        """The old rule is unchanged where the kind does not separate two
        entries, which is every heading a record does not mark."""
        entries = [
            Heading(ClassificationScheme.LCSH, "Treasure troves"),
            Heading(ClassificationScheme.DDC, "004"),
        ]

        assert [heading.scheme for heading in bounded_headings(entries)] == [
            ClassificationScheme.DDC,
            ClassificationScheme.LCSH,
        ]

    def test_a_declared_carrier_sorts_below_an_undeclared_heading(self):
        """Two headings under one scheme, separated by the kind alone.

        **This does not pin where a null sorts**, and an earlier version of this
        docstring claimed it did. The carrier is the only kind ranked below any
        other, so the assertion holds whatever a null reads as; what pins that
        is `kind_of(None) is HeadingKind.SUBJECT` above. What this separates is a
        declared carrier from an undeclared heading, with `SCHEME_ORDER` held
        constant so it cannot be the thing deciding.
        """
        entries = [
            Heading(ClassificationScheme.GND, "4139307-7", "CD-ROM", HeadingKind.CARRIER),
            Heading(ClassificationScheme.GND, "4026894-9", "Informatik"),
        ]

        assert [heading.number for heading in bounded_headings(entries)] == [
            "4026894-9",
            "4139307-7",
        ]


class TestAHeadingFromARecordUnderASchemeWithNoRow:
    """MARC upload and a catalogue lookup write through `add_headings`, which
    drops such a heading rather than failing the book at the foreign key. No
    reader emits one today; a member's post is refused before it gets here."""

    def test_it_is_dropped_and_the_rest_are_kept(self, db):
        book = Book(title="Praxiswissen Docker")
        db.add(book)
        db.flush()

        changed = add_headings(
            book,
            [
                ClassificationIn(scheme="rvk", number="ST 250"),
                ClassificationIn(scheme=ClassificationScheme.DDC, number="004"),
            ],
            db,
        )
        db.flush()

        assert changed == ["004"]
        assert [row.scheme for row in book.classifications] == ["ddc"]


class TestCorrectingAHeadingWrittenBeforeTheKindExisted:
    """The only route by which anything already stored is ever put right.

    No migration can do it: a stored row does not record the `$2` it came from,
    and the two vocabularies do not enumerate, which the revision
    `a1e7c93b60df` measures. So the record that declares is the only source of
    the answer, and this is what reads it.
    """

    def _book(self, db):
        book = Book(title="Praxiswissen Docker")
        db.add(book)
        db.flush()
        return book

    def test_a_declared_kind_fills_in_the_null_a_stored_row_carries(self, db):
        book = self._book(db)
        db.add(
            Classification(
                instance=book.instance,
                scheme=ClassificationScheme.GND,
                number="4139307-7",
                label="CD-ROM",
            )
        )
        db.flush()

        changed = add_headings(
            book,
            bounded_headings(
                [
                    Heading(
                        ClassificationScheme.GND,
                        "4139307-7",
                        "CD-ROM",
                        HeadingKind.CARRIER,
                    )
                ]
            ),
            db,
        )
        db.flush()

        assert changed == ["4139307-7"]
        assert book.classifications[0].kind == HeadingKind.CARRIER
        assert len(book.classifications) == 1

    def test_the_correction_counts_as_a_change_so_the_session_is_committed(self, db):
        """`apply_enrichment` commits only `if updated:` and `get_db` closes
        without committing, so a fill-in this did not report would be rolled
        back and the row would stay wrong with nothing to see. The same reason
        a filled in caption is reported."""
        book = self._book(db)
        db.add(
            Classification(
                instance=book.instance,
                scheme=ClassificationScheme.GND,
                number="1071854844",
                label="Fiktionale Darstellung",
            )
        )
        db.flush()

        assert add_headings(
            book,
            bounded_headings(
                [
                    Heading(
                        ClassificationScheme.GND,
                        "1071854844",
                        "Fiktionale Darstellung",
                        HeadingKind.CONTENT,
                    )
                ]
            ),
            db,
        ) == ["1071854844"]

    def test_a_stored_kind_is_never_overwritten(self, db):
        """A heading already stored came from a catalogue too, and the last
        writer is not the better one. The same rule the caption obeys."""
        book = self._book(db)
        db.add(
            Classification(
                instance=book.instance,
                scheme=ClassificationScheme.GND,
                number="4139307-7",
                label="CD-ROM",
                kind=HeadingKind.CARRIER,
            )
        )
        db.flush()

        changed = add_headings(
            book,
            bounded_headings(
                [
                    Heading(
                        ClassificationScheme.GND,
                        "4139307-7",
                        "CD-ROM",
                        HeadingKind.CONTENT,
                    )
                ]
            ),
            db,
        )
        db.flush()

        assert changed == []
        assert book.classifications[0].kind == HeadingKind.CARRIER

    def test_the_correction_deposits_no_second_row(self, db):
        """The whole reason the kind is a column and not two more
        `ClassificationScheme` members. Under new members the pair
        `uq_classifications_instance_scheme_number` is on would have changed, so
        this book would carry the concept twice, once right and once wrong."""
        book = self._book(db)
        db.add(
            Classification(
                instance=book.instance,
                scheme=ClassificationScheme.GND,
                number="4139307-7",
                label="CD-ROM",
            )
        )
        db.flush()

        add_headings(
            book,
            bounded_headings(
                [
                    Heading(
                        ClassificationScheme.GND,
                        "4139307-7",
                        "CD-ROM",
                        HeadingKind.CARRIER,
                    )
                ]
            ),
            db,
        )
        db.flush()

        assert db.query(Classification).filter(Classification.instance_id == book.instance_id).count() == 1


def _answered_readers() -> set[decoders.Reader]:
    """Every reader some dispatch table in this application answers, found rather
    than named.

    A dispatch table is a non empty `dict` whose every key is a `Reader` and whose
    every value can be called; a `dict[Reader, str]` of labels is not one. The
    tables are searched in every loaded module of `application_modules()`, because
    a decoder may live outside `metadata` (`opds.py` holds the import family's).
    `conftest.py` imports `main`, which reaches the whole application.
    """
    modules = {path.resolve() for path in application_modules()}
    answered: set[decoders.Reader] = set()
    for module in list(sys.modules.values()):
        path = getattr(module, "__file__", None)
        if path is None:
            continue
        if pathlib.Path(path).resolve() not in modules:
            continue
        for value in vars(module).values():
            if (
                isinstance(value, dict)
                and value
                and all(isinstance(key, decoders.Reader) for key in value)
                and all(callable(decoder) for decoder in value.values())
            ):
                answered.update(value)
    return answered


def _marc_probe(reader: decoders.Reader, extra: str) -> bool:
    """Whether one MARC reader builds a heading out of a record, by asking it."""
    record = ElementTree.fromstring(
        '<record xmlns="http://www.loc.gov/MARC21/slim">'
        '<datafield tag="245" ind1="1" ind2="0">'
        '<subfield code="a">Praxiswissen Docker</subfield></datafield>'
        f"{extra}</record>"
    )
    built = metadata._marc_build(
        decoders.Decoding(source="probe", reader=reader),
        marc_fields.Fields(record),
        "9783960092353",
    )
    return built is not None and bool(built.headings)


#: A MARC record carrying both of the things a MARC reader can make a heading
#: from: an `082` Dewey number and a `650` with a GND identifier on it.
_CLASSIFIED = (
    '<datafield tag="082" ind1="0" ind2="4">'
    '<subfield code="a">004</subfield></datafield>'
    '<datafield tag="650" ind1=" " ind2="7">'
    '<subfield code="a">Informatik</subfield>'
    '<subfield code="0">(DE-588)4026894-9</subfield>'
    '<subfield code="2">gnd</subfield></datafield>'
)


class TestTheCeilingIsCountedAsTheBookStands:
    def test_a_heading_committed_after_the_book_was_loaded_is_counted(self, db):
        """The Book's headings were loaded before the writer took the Book's
        lock, and another session committed one more in between. Counted from
        the loaded list the Book holds 7, takes one more, and lands at 9."""
        book = Book(title="Praxiswissen Docker")
        db.add(book)
        db.flush()
        for index in range(MAX_CLASSIFICATIONS_PER_BOOK - 1):
            db.add(
                Classification(instance=book.instance, scheme=ClassificationScheme.DDC, number=f"{index}00")
            )
        db.commit()

        with Session(bind=engine, autoflush=False) as writing:
            held = writing.get(Book, book.id)
            assert held is not None
            assert len(held.classifications) == MAX_CLASSIFICATIONS_PER_BOOK - 1
            db.add(
                Classification(instance_id=book.instance_id, scheme=ClassificationScheme.DDC, number="990")
            )
            db.commit()
            add_headings(held, [ClassificationIn(scheme=ClassificationScheme.DDC, number="991")], writing)
            writing.commit()

        stored = db.query(Classification).filter(Classification.instance_id == book.instance_id).count()
        assert stored == MAX_CLASSIFICATIONS_PER_BOOK

    def test_two_calls_in_one_transaction_stay_within_the_ceiling_between_them(self, db):
        """A MARC import adds headings to one Book once per record matching it,
        and commits once. Re-read without what the first call added, the second
        counts nothing and the Book takes ten."""
        book = Book(title="Praxiswissen Docker")
        db.add(book)
        db.flush()

        for hundreds in ("0", "5"):
            add_headings(
                book,
                [
                    ClassificationIn(scheme=ClassificationScheme.DDC, number=f"{n}{hundreds}0")
                    for n in range(5)
                ],
                db,
            )
        db.flush()

        stored = db.query(Classification).filter(Classification.instance_id == book.instance_id).count()
        assert stored == MAX_CLASSIFICATIONS_PER_BOOK


class TestEveryReaderIsAnsweredAndTheMarcReadersBuildHeadings:
    def test_every_reader_is_answered_by_something(self):
        """A reader missing from every dispatch table would be excluded silently.
        `metadata.resolve` raises on this for a target in the seeded roster; this
        is the same rule asked of the closed set."""
        assert _answered_readers() == set(decoders.Reader)

    @pytest.mark.parametrize("reader", [decoders.Reader.MARC_GND, decoders.Reader.MARC_PLAIN])
    def test_each_marc_reader_builds_a_heading_when_asked(self, reader):
        """Both MARC readers share one dispatcher, so each has to earn it on its own."""
        assert _marc_probe(reader, _CLASSIFIED)

    @pytest.mark.parametrize("reader", [decoders.Reader.MARC_GND, decoders.Reader.MARC_PLAIN])
    def test_the_probe_can_answer_no(self, reader):
        """Sensitivity for the pair above: a probe that answered yes on a record
        with nothing to classify would prove nothing about either reader."""
        assert not _marc_probe(reader, "")


class TestAHeadingAddedListsTheCopyAgainForASpine:
    """`add_headings` is the door of a lookup, an enrichment, a picked heading
    and a MARC import alike, so a new heading there clears the spine stamp
    (`models._forget_the_spines`, owner Q48)."""

    def test_a_heading_added_clears_the_spine_stamp(self, db):
        book = Book(title="Praxiswissen Docker", spine_label_printed_at=datetime(2026, 11, 1))
        db.add(book)
        db.commit()

        add_headings(book, [ClassificationIn(scheme=ClassificationScheme.DDC, number="004")], db)
        db.commit()

        assert db.scalar(select(Book.spine_label_printed_at).where(Book.id == book.id)) is None

    def test_a_heading_it_already_carries_keeps_the_spine_stamp(self, db):
        book = Book(title="Praxiswissen Docker", spine_label_printed_at=datetime(2026, 11, 1))
        book.classifications.append(Classification(scheme="ddc", number="004"))
        db.add(book)
        db.commit()

        add_headings(
            book, [ClassificationIn(scheme=ClassificationScheme.DDC, number="004", label="Informatik")], db
        )
        db.commit()

        assert db.scalar(select(Book.spine_label_printed_at).where(Book.id == book.id)) == datetime(
            2026, 11, 1
        )
