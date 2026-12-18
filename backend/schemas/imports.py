from pydantic import BaseModel, Field

from enums import HarvestFormat, RecordOrigin
from import_readers import ImportReader
from schemas.common import UtcDateTime


class ImportResultOut(BaseModel):
    """What an import actually did.

    Reported field by field rather than as a single count, because the useful
    question afterwards is "why did it not pick up book X?" and the answer is
    almost always one of: the book is not in the catalogue, the status was
    already correct, or the row could not be acted on at all.
    """

    rows_read: int = Field(ge=0, description="Rows this import acted on")
    matched: int = Field(ge=0, description="Rows matched to a book already here")
    created: int = Field(ge=0, description="Books added from the file")
    statuses_updated: int = Field(ge=0, description="Statuses actually changed")
    skipped: int = Field(ge=0, description="Rows this import could not act on: no title")
    excluded: int = Field(
        default=0,
        ge=0,
        description=("Rows the file itself marked as not wanted, such as a title deleted at the source"),
    )
    tags_dropped: int = Field(
        default=0,
        ge=0,
        description=(
            "Tag names this run tried to put on a book and did not: the "
            "name was empty, the book was already full, the run had invented "
            "all the tags it may, or the name is not one this member may use. "
            "Not a count of what the source held: a reader caps how many tag "
            "names it takes from one record, and a record acted on in no "
            "other way is not reached at all, so both lose names upstream of "
            "this number"
        ),
    )
    # Capped by the router: a large export with nothing matching would
    # otherwise return more than it was given.
    unmatched_titles: list[str] = []
    in_trash: int = Field(
        default=0,
        ge=0,
        description=(
            "Rows whose ISBN only books in the caller's trash hold. Nothing is "
            "written for them: restore the book, or empty it from the trash, "
            "and import again"
        ),
    )
    # Capped like `unmatched_titles`. Named because the caller can already see
    # these books in their own trash.
    in_trash_titles: list[str] = []
    ambiguous: int = Field(
        default=0,
        ge=0,
        description=(
            "Rows two or more books on the caller's shelf answer, which are not "
            "copies of one book. Nothing is written for them rather than "
            "guessing between the books"
        ),
    )
    # Capped like `unmatched_titles`. Every book that answered one is on the
    # caller's shelf, and the title is the row's own.
    ambiguous_titles: list[str] = []
    descriptions_withheld: int = Field(
        default=0,
        ge=0,
        description=(
            "Rows matched to the caller's private copy of a book whose description it shares with "
            "a copy somebody else can see, where the file had a value for a gap in that "
            "description. The file did not fill it, only the copy's own fields; edit the "
            "description from a public copy, where there is one"
        ),
    )
    copies_added: int = Field(
        default=0,
        ge=0,
        description=(
            "Copies the file's items added, each one the library owns: a MARC record's 852, 876 or "
            "952 fields, or a CSV row's barcode and location"
        ),
    )
    copies_refused: int = Field(
        default=0,
        ge=0,
        description=(
            "Items whose barcode another copy already carries. That copy was not added; the rest of "
            "its record and of the file were"
        ),
    )
    # Capped like `unmatched_titles`. The barcodes are the file's own.
    copies_refused_barcodes: list[str] = []
    copies_not_added: int = Field(
        default=0,
        ge=0,
        description=(
            "Items of a record matched to a book already here that carry no barcode this import keeps. "
            "Not added, since importing the file a second time would add them again"
        ),
    )
    copies_withheld: int = Field(
        default=0,
        ge=0,
        description=(
            "Items of a record matched to a private book whose description other copies share. "
            "Not added, as the record's other values are not written onto it"
        ),
    )
    copies_over_the_cap: int = Field(
        default=0,
        ge=0,
        description=(
            "Items past the most copies one record or one file may make, which were not added. "
            "Never silently dropped: a record naming more items is cut and counted here"
        ),
    )
    barcodes_dropped: int = Field(
        default=0,
        ge=0,
        description=(
            "Copies added without the barcode the file gave them, because it has the shape of an ISBN, "
            "a library card or one of this library's own labels. Each copy has a new label"
        ),
    )
    # Capped like `unmatched_titles`.
    dropped_barcodes: list[str] = []


class ImportPreviewRow(BaseModel):
    """One row as the parser read it, for the confirmation step."""

    title: str
    author: str | None = None
    isbn: str | None = None
    status: str | None = None


class ImportPreviewOut(BaseModel):
    """What the file turned out to be, before anything is written.

    Exists because a column guessed wrong is invisible until after the import,
    and after the import is too late: the fix is deleting a few hundred books.
    The reader sees which header filled which field, and the first few rows as
    the parser actually read them.
    """

    #: Every header in the file, so a wrong guess can be corrected against the
    #: real list rather than from memory.
    headers: list[str]
    #: Field name to the header it was taken from, or null where nothing
    #: matched. The keys are what `overrides` accepts.
    mapping: dict[str, str | None]
    #: What separated the columns. Worth showing: a tab-separated file read as
    #: CSV is the failure that looks like corrupt data.
    delimiter: str
    #: Which reader read the file. Shown for the reason the mapping is: a file
    #: read as the wrong service's export is invisible until after the import,
    #: and `reader=` on the import is what corrects it.
    #:
    #: **Reported on every preview, the ordinary answer included.** A screen
    #: that says nothing when the answer is the ordinary one cannot be checked,
    #: because a wrong answer then looks exactly like the common case.
    reader: ImportReader = ImportReader.GENERIC
    total_rows: int = Field(ge=0)
    skipped: int = Field(ge=0, description="Rows with no title")
    excluded: int = Field(
        default=0,
        ge=0,
        description=(
            "Rows the file itself marked as not wanted, such as a title deleted "
            "at the source. Read off the uploaded file alone, so it "
            "discloses nothing about this deployment"
        ),
    )
    #: The header `excluded` was read from, null where the file has no such
    #: column, and bounded in length like every other header this API hands
    #: back. Shown with the count, since a count on its own cannot separate
    #: "no such column" from "that column, and no row said yes", and the column
    #: is honoured wherever it appears rather than for one service.
    exclusion_column: str | None = None
    #: How many different tags this file carries. Shown next to the "bring the
    #: tags across" switch, because a count of this file beats a warning that
    #: says "often hundreds".
    distinct_tags: int = Field(default=0, ge=0)
    items: int = Field(
        default=0,
        ge=0,
        description=(
            "Rows naming a copy by a barcode, or in library mode by a location alone, each of which "
            "the import adds as a copy"
        ),
    )
    rows: list[ImportPreviewRow] = []


class MarcPreviewRow(BaseModel):
    """One MARC record as the reader read it, for the confirmation step.

    Wider than `ImportPreviewRow` by exactly the fields a MARC record carries
    and a CSV does not, because those are the ones a cataloguer is checking:
    a `245` split into the wrong subfields shows up here as a title with the
    subtitle inside it, and a `082` that did not parse shows up as no call
    number at all.
    """

    title: str
    author: str | None = None
    isbn: str | None = None
    #: The shelf notations and subject headings, as `scheme:number` pairs. The
    #: same spelling `GET /api/books?classification=` takes, so a reader can
    #: paste one straight into a filter to see what the library already holds
    #: under it.
    classifications: list[str] = []


class MarcPreviewOut(BaseModel):
    """What a MARC upload turned out to hold, before anything is written.

    **A different model from `ImportPreviewOut` rather than a superset**, and
    the difference is what the reader is being asked. A CSV preview exists to
    let somebody correct a **column guess**, so it carries the headers, the
    mapping and the delimiter. MARC has no columns to guess: `245 $a` is the
    title because the standard says so. What a cataloguer checks instead is
    whether the records came through, which of them this app could not read,
    and how many are already held.

    `already_held` is why the model exists at all. Importing the same file
    twice is the ordinary accident here, and the answer to "will this double my
    catalogue" has to be visible before the write rather than in the result
    afterwards.

    **Every count reads only Books this member can see.** A record whose ISBN
    only Books they cannot see hold is created as their own Book, as the add
    door does (owner, Q222), so the preview counts it with the records nothing
    holds and no number here says such a Book exists.

    **`in_trash` and `ambiguous` are the import's two ways to write nothing
    besides a match**, so `readable` less the three counts is the most the
    import creates.
    """

    total_records: int = Field(ge=0, description="Records in the file")
    readable: int = Field(ge=0, description="Records with a title this app can store")
    skipped: int = Field(ge=0, description="Records with no title")
    already_held: int = Field(ge=0, description="Records matching a book this member can already see")
    in_trash: int = Field(
        default=0,
        ge=0,
        description="Records whose ISBN only books in this member's trash hold",
    )
    ambiguous: int = Field(
        default=0,
        ge=0,
        description=(
            "Records two or more books on this shelf answer, which the import "
            "leaves alone rather than guessing between"
        ),
    )
    items: int = Field(
        default=0,
        ge=0,
        description=(
            "Items the records name (852, 876, Koha's 952), each of which the import adds as a copy "
            "the library owns"
        ),
    )
    rows: list[MarcPreviewRow] = []


class _HarvestRun(BaseModel):
    """What one run of the harvester read, beside what the records then did."""

    metadata_prefix: str = Field(description="The repository's name for the format this run asked for")
    metadata_format: HarvestFormat = Field(
        description=(
            "Which format the run read: MARCXML where the repository offers it, else Dublin Core, "
            "which carries no heading, no series and no role on a name"
        )
    )
    pages_read: int = Field(ge=0, description="Pages the repository answered")
    records_seen: int = Field(ge=0, description="Record headers read, deleted ones included")
    deleted: int = Field(
        ge=0,
        description=(
            "Records the repository marks deleted. Counted and acted on nowhere: "
            "a repository withdrawing a record does not withdraw a book here"
        ),
    )
    truncated: bool = Field(
        description=(
            "Whether the record cap, the page cap, the deadline or a busy repository "
            "stopped the run before the repository ran out; what was read is kept"
        )
    )


class HarvestPreviewOut(MarcPreviewOut, _HarvestRun):
    """What a harvest would read and do, before anything is written.

    `MarcPreviewOut`'s counts over the harvested records, asked through the same
    index the apply asks, plus what the run itself read. `rows` carries each
    record's headings. The apply writes none (owner, 2026-11-20): it raises
    them as suggestions on a Book the record is, which an admin confirms or
    discards on the Book.
    """

    repository_name: str | None = Field(description="The name the repository gives itself, if it gives one")


class HarvestResultOut(ImportResultOut, _HarvestRun):
    """What a harvest did, and the run it recorded."""

    harvest_id: int = Field(description="The run recorded in `harvests`, which every Book it added points at")
    headings_pending: int = Field(
        ge=0,
        description=(
            "Headings this run raised as suggestions on the Books its records are, "
            "waiting for an admin to confirm or discard them on each Book: a harvest "
            "confirms no record, so it writes none"
        ),
    )


class ResumableHarvestOut(BaseModel):
    """The run of the stored repository a harvest may carry on from: the latest,
    and only while a cap, the deadline or a busy repository cut it short."""

    harvest_id: int = Field(description="The truncated run; pass it as `continues` to carry on from it")
    started_at: UtcDateTime = Field(description="When the truncated run started")
    set_spec: str | None = Field(description="The set it read, which a continuation reads too")
    metadata_format: HarvestFormat = Field(description="The format it read, which a continuation reads too")
    records_seen: int = Field(ge=0, description="Record headers the truncated run itself read")


class ImportBatchOut(BaseModel):
    """One CSV or MARC import that added Books, which an admin may trash together."""

    id: int
    origin: RecordOrigin = Field(description="`csv_import` or `marc_import`")
    run_by: str | None = Field(description="The username of the member who ran it")
    started_at: UtcDateTime
    books_added: int = Field(ge=0, description="Books the import added, counted at its commit")
    books_on_shelf: int = Field(
        ge=0,
        description=(
            "Of those, the ones on the shelf now as the caller sees it: not trashed "
            "or purged since, and not another member's private Book"
        ),
    )
