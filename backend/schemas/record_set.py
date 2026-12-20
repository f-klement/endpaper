"""A vendor's record set and its loads, as an admin manages them (ticket 896).

**Nothing here reaches the public**: a set's name, vendor and every load are the admin's.
What the public record of a set Book carries is `PublicBookOut`'s.
"""

from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field

from enums import RecordCharset, RecordSetLoadKind, RecordSetSerialisation, RecordSetSource
from models import RECORD_SET_NAME_MAX, RECORD_SET_NOTE_MAX, RECORD_SET_VENDOR_MAX
from schemas.book import BulkResult
from schemas.common import (
    UtcDateTime,
    lines_without_invisible_characters,
    one_line_without_invisible_characters,
)


def _a_name(value: str) -> str:
    """One line, refused where nothing is left once it is tidied."""
    text = one_line_without_invisible_characters(value)
    if not text:
        raise ValueError("A record set needs a name.")
    return text


def _blank_is_none(value: str | None) -> str | None:
    """One line, and nothing left is no value."""
    return (one_line_without_invisible_characters(value) or None) if value is not None else None


def _note(value: str | None) -> str | None:
    """Lines kept as written, and nothing left is no note."""
    return (lines_without_invisible_characters(value) or None) if value is not None else None


_Name = Annotated[str, Field(min_length=1, max_length=RECORD_SET_NAME_MAX), AfterValidator(_a_name)]
_Vendor = Annotated[str | None, Field(max_length=RECORD_SET_VENDOR_MAX), AfterValidator(_blank_is_none)]
_Note = Annotated[str | None, Field(max_length=RECORD_SET_NOTE_MAX), AfterValidator(_note)]


class RecordSetCreate(BaseModel):
    """A new set. **Every switch off by default** (owner Q381): a set reaches the catalogue,
    SRU or OAI only when an admin turns it on, and SRU and OAI only while the catalogue
    switch is on."""

    name: _Name
    vendor: _Vendor = None
    public_note: _Note = None
    published: bool = False
    sru: bool = False
    oai: bool = False


class RecordSetUpdate(BaseModel):
    """What changes on a set; a field left out stays as it is."""

    name: _Name | None = None
    vendor: _Vendor = None
    public_note: _Note = None
    published: bool | None = None
    sru: bool | None = None
    oai: bool | None = None

    def changes(self) -> dict[str, object]:
        """The fields sent. A null clears the vendor or the note and changes nothing else,
        since no other column takes one."""
        sent = self.model_dump(exclude_unset=True)
        return {name: value for name, value in sent.items() if value is not None or name in _CLEARABLE}


#: The fields of a set a null clears.
_CLEARABLE = frozenset({"vendor", "public_note"})


class RecordSetOut(BaseModel):
    """One set as the admin's list shows it, with its Books counted through the shelf."""

    id: int
    name: str
    vendor: str | None
    public_note: str | None
    published: bool
    sru: bool
    oai: bool
    created_at: UtcDateTime
    #: The set's Books on the shelf.
    books: int
    #: The set's Books a load or a withdrawal put in the trash, restorable by a later load.
    withdrawn_books: int


class RecordSetFolderOut(BaseModel):
    """The files a load may read from the folder the operator mounts (owner Q329)."""

    #: Whether `RECORD_SET_DIR` names a folder on this server.
    mounted: bool
    #: Each file's path relative to the folder, sorted; at most `record_sets.FOLDER_LISTED`.
    files: list[str]


class RecordSetLoadOut(BaseModel):
    """One load of a set's file: where it came from, how far it got, what it did."""

    id: int
    record_set_id: int
    kind: RecordSetLoadKind
    serialisation: RecordSetSerialisation
    charset: RecordCharset | None
    source: RecordSetSource
    file_name: str
    #: Records applied so far, where a continuation carries on.
    position: int
    started_at: UtcDateTime
    #: Null on a load cut short: a full one has withdrawn nothing it left out.
    finished_at: UtcDateTime | None
    records_seen: int
    added: int
    updated: int
    withdrawn: int
    refused: int


class RecordSetStepOut(BaseModel):
    """Where a load stands after one step (owner Q382)."""

    load: RecordSetLoadOut
    #: How many records the file holds; null once the load has finished.
    total_records: int | None
    #: True where the step stopped at its time budget with records left: continue the load.
    truncated: bool


class RecordSetPreviewRow(BaseModel):
    """One record as the preview lists it."""

    key: str
    title: str
    author: str | None
    isbn: str | None


class RecordSetPreviewOut(BaseModel):
    """What a load of the file would do to the set, counted over the whole file. Nothing
    is written."""

    total_records: int
    serialisation: RecordSetSerialisation
    #: Records naming a key the set does not hold.
    would_add: int
    #: Records naming a Book of the set, on the shelf or withdrawn, changed or not.
    would_update: int
    #: Books of the set the load would withdraw: a full file's left out ones included.
    would_withdraw: int
    #: Records with no usable `001`, or none a load can read.
    refused: int
    rows: list[RecordSetPreviewRow]


class RecordSetWithdrawStepOut(BulkResult):
    """What one step of withdrawing a set did, counted as `BulkResult` counts: stepped as a
    load is (owner Q382), so `unchanged` counts again a Book a repeat meets still out."""

    #: True where the step stopped at its time budget with Books left: call it again.
    truncated: bool
