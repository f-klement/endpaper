"""What each column of a Book is about, for every writer that needs a set of them.

Four writers used to answer this each in their own tuple: the merge's absorb, the
copy route, Google enrichment and the MARC importer. Nothing related any of the
four to `Book`, so a column added to the schema joined none of them and no
diagnostic said so. Completeness held by accident of nullability and by nobody
noticing.

**A partition, not a list of disciplines.** The nine sets below are disjoint and
their union is every column of a Book, the item's and its instance's
(`models.BOOK_COLUMNS`), checked against the mapper at import. What
each writer then does with a set stays at that writer: fill only, overwrite on
request, refuse. Those rules differ per writer and there is no enum over them.

**No default, and that is the whole point.** A partition with a default side
fails open: a column nobody classified is silently granted whatever that side
grants. Four separate tuples failed closed instead, but only by accident, since
a column in nobody's list was written by nobody. So a column classified nowhere
stops every run until somebody classifies it, which is what `folding.TRANSFERS`
already does for a new child of `books`.
"""

from collections import Counter
from collections.abc import Iterable, Sequence
from itertools import chain
from typing import Final

from models import BOOK_COLUMNS

# ── The partition ─────────────────────────────────────────────────────────────

#: The two work facts that name the book, and that no catalogue fills.
#:
#: `isbn` is what the add door recognises a book by and refuses a second Book
#: for, so the MARC importer writes it only on the create path. A merge fills
#: it, under the instance's collapse rule (`FILLABLE_FROM_ANOTHER_ROW`). `title`
#: is the column the shelf recognises a book by, it is not nullable so there is
#: no gap to fill, and an outside catalogue's spelling of it is often not this
#: library's.
WORK_IDENTITY: Final[tuple[str, ...]] = ("isbn", "title")

#: The descriptive facts about the work, which every copy of it shares and which
#: another row or an outside record may fill in where this row has nothing.
#:
#: Every gap filler reaches it: `evidence._apply_match` walks it,
#: `importing._MARC_GAP_FIELDS` narrows it to what a MARC record carries, and
#: `folding._absorb_fields` walks `FILLABLE_FROM_ANOTHER_ROW`, which contains it.
#:
#: **Every name here is also a `schemas.BookMatch` field**, because `evidence`
#: reads each off the match by name: a column added here that a catalogue cannot
#: assert raises `AttributeError` on the first enrichment. That is loud and it is
#: caught in the suite rather than in production, by
#: `tests/test_evidence.py::TestTheSignatureIsTheBound`, which partitions
#: `BookMatch`'s own fields against the names this loop walks. A work fact no
#: catalogue can assert belongs in `WORK_IDENTITY` or in a cell of its own.
WORK_DETAIL: Final[tuple[str, ...]] = (
    "subtitle",
    "author",
    "publisher",
    "year",
    "description",
    "contents_note",
    "page_count",
    "language",
    "categories",
    "google_books_id",
    "series_name",
    "series_index",
)

#: The one work fact whose value names a file rather than being one.
#:
#: Separate from `WORK_DETAIL` because it is an image beside the record rather
#: than a statement in it: MARC carries none, so it is not a `WORK_FACTS` write
#: `evidence.touched` counts, and `evidence` writes it below its loop under a
#: precedence a member's upload wins. It lives on the instance with the rest of
#: the description: a cover this app holds is the file `<instance id>.<ext>`,
#: which every item of the instance shows.
WORK_COVER: Final[tuple[str, ...]] = ("cover_url",)

#: What this physical object is, where it is and what it cost.
#:
#: Exactly what `schemas.CopyCreate` asks a member for, because these are the
#: facts only somebody holding the object knows. An outside catalogue asserts
#: none of them: a stranger's record says nothing about which shelf this copy
#: sits on. Another row of the same book may fill them, which is why a merge
#: carries them.
#:
#: `location` is the one of these a catalogue reader may be shown, and only in
#: library mode, by `schemas.LibraryBookOut`: in a household it holds room names.
COPY_DETAIL: Final[tuple[str, ...]] = (
    "location",
    "collection_id",
    "format",
    "condition",
    "lending",
    "purchase_price_minor",
    "purchase_currency",
    "purchased_at",
    "purchase_source",
    "acquisition",
    "call_number",
    "volume",
    "alert",
    "materials",
)

#: What this row claims about the library's relation to the object, asserted by
#: the act that created the row and never filled from a losing row by a merge:
#: it is not in `FILLABLE_FROM_ANOTHER_ROW`.
#:
#: `ownership` is asserted by whoever
#: added the row, OWNED for a copy somebody is holding and UNKNOWN for a record
#: another institution exported, and `POST /api/books/bulk` with `SET_OWNERSHIP`
#: is where it is confirmed afterwards. The one merge that moves it is a
#: survivor taking an owned loser's accession number, which makes an
#: unconfirmed or wanted survivor owned (`folding._take_the_losers_label`).
#:
#: `withdrawn_at` and `withdrawal_reason` go with it: set when a copy comes to
#: be withdrawn and cleared when it stops being (`models.Book.change_ownership`).
COPY_STANDING: Final[tuple[str, ...]] = ("ownership", "withdrawn_at", "withdrawal_reason")

#: What names this physical object: the accession number on its label.
#:
#: Its own cell because its rules are its own. A **copy** never inherits it, so
#: it is not in `COPIED_FROM_THE_BOOK`: another object carries another label. A
#: **merge** fills it but never overwrites it: a merge says the rows were one
#: object, so the label on it is the loser's where the survivor has none, and a
#: survivor with its own keeps it. It is not in `FILLABLE_FROM_ANOTHER_ROW`
#: either, because it is unique (`uq_books_accession`), so the losing row has
#: to let go in its own flush first, which `folding.fold` does by hand. It is
#: the item's, and stays on `books` since the instance split (#145).
#:
#: `existing_number` is the code the object carried before this app, read by
#: every scan as a second label, so it is the object's for the same reasons and
#: unique likewise (`uq_books_existing_number`). A merge fills it from a loser's,
#: or from a loser's accession number the survivor did not take, so a number
#: pencilled in the dropped copy still finds the book
#: (`folding._keep_a_dropped_number`).
COPY_IDENTITY: Final[tuple[str, ...]] = ("accession", "existing_number")

#: When a member confirmed each kind of label on this object came out of the
#: printer (`models.Book.spine_label_printed_at`).
#:
#: Its own cell because each stamp is about a label on the object, kept by a
#: merge as `COPY_IDENTITY` is, though no index makes either unique. A **copy**
#: starts with neither: another object has no label yet. A **merge** carries
#: them by hand in `folding.fold` rather than from `FILLABLE_FROM_ANOTHER_ROW`,
#: because the item stamp is about the code printed on it: it travels with the
#: accession number, from the loser whose number the survivor takes, and a
#: survivor keeping its own number keeps its own stamp, null included. Filled
#: from any loser, a stamp would say a label carrying a dead code is the one on
#: the shelf. The spine stamp fills a survivor without one from whichever loser
#: printed last.
LABELS_PRINTED: Final[tuple[str, ...]] = ("spine_label_printed_at", "item_label_printed_at")

#: When a stocktake last saw this object (`models.Book.last_seen_at`, ticket 866).
#:
#: Its own cell because a merge neither keeps the survivor's nor fills a gap:
#: the merged rows describe one object, so the latest sighting of any of them
#: is a sighting of it, and `folding.fold` carries the latest by hand
#: (`folding._keep_the_latest_sighting`). Kept as the survivor's alone, a copy
#: seen last week would read never seen because its duplicate won. A **copy**
#: starts with none: another object nobody has seen yet.
SIGHTED: Final[tuple[str, ...]] = ("last_seen_at",)

#: Facts about the row rather than about the book, written by the database or by
#: the act of filing, and never filled from a losing row by a merge: none is in
#: `FILLABLE_FROM_ANOTHER_ROW`. A **copy** inherits `is_private` at the insert,
#: deliberately; a merge is the direction that is refused.
#:
#: `instance_id` says which description the item shares, so it is the act
#: that made the item that sets it: a copy names its book's instance, and no
#: merge or catalogue fills it. `id` and `added_at` are the database's. `added_by_user_id` attributes the row
#: to whoever created it, so absorbing one would reattribute it. `deleted_at` is
#: the trash marker `Shelf` reads. `is_private` is the privacy rule's own column,
#: and a copy inherits it because a copy of a private book that came back public
#: would disclose the book. `oai_datestamp` is `harvest.py`'s, which moves it on
#: every write a harvester could see, so no writer carries it from another row.
#: `harvest_id` stands where `added_by_user_id` would on a harvested row, so it
#: is kept for the same reason; and a copy, which takes the caller as its adder,
#: must not inherit it, since `ck_books_harvested_is_nobodys_and_public` refuses
#: a harvested row with an adder. `import_batch_id` is the same fact for a file
#: import, kept for the same reason except where a loser was not in the same
#: batch, which clears it (`folding._clear_a_mixed_batch`). A copy does not
#: inherit it, since trashing the batch would then trash a copy somebody added
#: by hand. `harvested_identifier` ties the row to the
#: record a harvest created it from, so a copy or a merge's survivor that took
#: it would be the Book the next run matches in its place. `record_set_id` and
#: `record_set_key` are the same tie for a vendor's record set, kept for the
#: same reason, and a set Book is never copied or merged (ticket 896). `call_number_key`
#: is the filing of `call_number`, written beside it by the act that writes the
#: number (`models.Book._file_the_own_number`), so a merge filling the number
#: refiles the key with it and nothing carries the key alone.
ROW_KEEPING: Final[tuple[str, ...]] = (
    "id",
    "instance_id",
    "added_at",
    "added_by_user_id",
    "harvest_id",
    "import_batch_id",
    "harvested_identifier",
    "record_set_id",
    "record_set_key",
    "deleted_at",
    "is_private",
    "oai_datestamp",
    "call_number_key",
)

#: Where the record came from and whether anything here changed it since: facts
#: about the record rather than about the work, so no catalogue, file or losing
#: row fills them. `models.Instance` says why they are two and who writes each.
#:
#: Never in `FILLABLE_FROM_ANOTHER_ROW`: the survivor of a merge keeps its own
#: origin, because its record is the one that stays. A **copy** shares both with
#: the book it copies, through the instance, because it is the same record about
#: a second object.
#:
#: `record_typed_catalogue` is the origin's detail where the origin is a typed
#: catalogue (owner, Q219), so it travels with the origin and never alone.
RECORD_PROVENANCE: Final[tuple[str, ...]] = (
    "record_origin",
    "record_modified_here",
    "record_typed_catalogue",
)

PARTITION: Final[tuple[tuple[str, ...], ...]] = (
    WORK_IDENTITY,
    WORK_DETAIL,
    WORK_COVER,
    COPY_DETAIL,
    COPY_STANDING,
    COPY_IDENTITY,
    LABELS_PRINTED,
    SIGHTED,
    ROW_KEEPING,
    RECORD_PROVENANCE,
)

# ── The doors ─────────────────────────────────────────────────────────────────

#: Every fact about the work that lives in a column of its own: the record's
#: description. A write to any of them after the create is what
#: `evidence.touched` counts as changing the record here.
#:
#: `WORK_COVER` is absent: see there. A cover is an image beside the record
#: rather than a statement in it, and MARC carries none.
WORK_FACTS: Final[tuple[str, ...]] = WORK_IDENTITY + WORK_DETAIL

#: The text of the shared description: what a member or a file typed, as
#: against where the record came from. What a private item's edit is refused
#: for where a sibling has a wider audience (`docs/data-model.md`), and what a
#: merge's losing description keeps as a note. The provenance pair is left out
#: because it only follows a change of this text.
INSTANCE_TEXT: Final[tuple[str, ...]] = WORK_IDENTITY + WORK_DETAIL

#: What an item's instance holds: the description every item of it shares,
#: read and written as `Book.<name>` (`models._described`). A write to one from
#: any item reaches every sibling.
DESCRIBED_BY_THE_INSTANCE: Final[tuple[str, ...]] = (*INSTANCE_TEXT, *WORK_COVER, *RECORD_PROVENANCE)

#: What a new copy takes from the book it copies in the constructor, beside the
#: instance it shares: the work facts the item still holds itself. None since
#: the ISBN moved to the instance; derived rather than dropped, so a work fact
#: classified onto the item again is copied without an edit at the route.
#: Everything in `DESCRIBED_BY_THE_INSTANCE` arrives with the instance.
COPIED_FROM_THE_BOOK: Final[tuple[str, ...]] = tuple(
    name for name in WORK_FACTS + RECORD_PROVENANCE if name not in DESCRIBED_BY_THE_INSTANCE
)

#: Every column a merge may take off a losing row of the same book.
#:
#: Each cell is here for its own reason and the exclusions are the statement:
#: the title cannot be gap filled, and what the row claims about the library is
#: not the loser's to hand over. The ISBN fills as the rest of the description
#: does, from a donor `folding`'s collapse admits, so a private copy's ISBN
#: never reaches a description a wider audience reads.
FILLABLE_FROM_ANOTHER_ROW: Final[tuple[str, ...]] = ("isbn", *WORK_DETAIL, *WORK_COVER, *COPY_DETAIL)

# ── The refusal ───────────────────────────────────────────────────────────────


def _misfiled(cells: Iterable[Sequence[str]], columns: Iterable[str]) -> set[str]:
    """Every name not classified exactly once against `columns`.

    Three failures, one answer, so one message: a column in no cell is written
    by no writer and says nothing; a name left in a cell by a column that was
    dropped is a claim about a write nobody can perform; and a column in two
    cells is granted whatever the wrong cell grants while the union still
    matches the table, which is the half a symmetric difference alone cannot
    see. All three are answered by editing the cells above.

    Takes its two sides rather than reading them, for `folding._undeclared`'s
    reason: a test can drive it against cells and a table it builds.
    """
    counted = Counter(chain.from_iterable(cells))
    held = set(columns)
    return {name for name in set(counted) | held if counted[name] != 1 or name not in held}


#: Refused at import, not at the first write.
#:
#: A check at the first write fires in production, on somebody's library, and for
#: most of these columns it never fires at all: a writer that skips a column it
#: has never heard of raises nothing and stores nothing. This one fires on the
#: machine of whoever added the column and stops every test run until they
#: classify it. `BOOK_COLUMNS` is built from code, so nothing in a database can
#: make it fire at runtime and not in the suite.
_MISFILED = _misfiled(PARTITION, BOOK_COLUMNS)
if _MISFILED:
    raise RuntimeError(
        "The column partition and a Book's columns disagree, so a column is written by "
        "nobody with no diagnostic, or named by a rule that no longer has a "
        "column, or granted by two cells at once: "
        f"{sorted(_MISFILED)}. Every column of a Book, its instance's included, belongs to exactly one "
        "cell above, `id`, `added_at`, `deleted_at` and `is_private` included, "
        "even where the cell is one naming what it refuses. Every writer of "
        "several columns takes its set from here, so a column classified "
        "nowhere is silently unmergeable, uncopyable and unenrichable."
    )
