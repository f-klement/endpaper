"""Vendor record sets: an admin's sets and the loads of their files (ticket 896).

`record_sets.py` owns the set and its loads; this answers for them. **An admin's, in
library mode alone**, refused 403 elsewhere as the MARC import is
(`routers/imports._require_library_mode` says why 403 and not 404).

**A load is stepped** (owner Q382): `POST /{id}/loads` starts one and runs its first
step, and `POST /{id}/loads/{load_id}/continue` runs the next, each answering
`truncated` while records are left. The page calls `continue` until it is false.

Every handler is `def`, for `routers/imports.import_marc`'s reason: a load blocks for its
whole step, and an `async` handler would stop the application answering meanwhile.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Any, Final

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

import record_sets
import settings_store
from auth import require_admin
from dependencies import CurrentUser, DbSession, RowId
from enums import RecordCharset, RecordSetLoadKind
from errors import a_lost_race_answers_409
from models import RECORD_SET_FILE_NAME_MAX, RecordSet, RecordSetLoad
from ratelimit import import_limiter
from refusals import refuses
from schemas.record_set import (
    RecordSetCreate,
    RecordSetFolderOut,
    RecordSetLoadOut,
    RecordSetOut,
    RecordSetPreviewOut,
    RecordSetPreviewRow,
    RecordSetStepOut,
    RecordSetUpdate,
)


@refuses(status.HTTP_403_FORBIDDEN)
def _library_mode(db: DbSession) -> None:
    """Refuse every record set route unless the Library runs as one."""
    if not settings_store.library_mode(db):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Record sets are a library mode feature."
        )


router = APIRouter(
    prefix="/api/record-sets",
    tags=["record-sets"],
    dependencies=[Depends(require_admin), Depends(_library_mode)],
)

#: The 409 for a chunk Postgres aborted to break a deadlock, or whose matched Book a merge
#: deleted. The chunks before it are kept, so the load carries on from where it stopped.
_MET_ANOTHER_CHANGE: Final = "Another change to the same books met this load. Continue it to carry on."

#: The query parameters a load and its preview take.
_Kind = Annotated[
    RecordSetLoadKind,
    Query(
        description="full: the whole set, and what it leaves out is withdrawn; delta: changes, "
        "a leader/05 of d withdrawn; deletes: every record withdrawn"
    ),
]
_Charset = Annotated[
    RecordCharset | None,
    Query(
        description="Read every ISO 2709 record from this character set, whatever its leader/09 says. "
        "A MARCXML file ignores it."
    ),
]
_FolderFile = Annotated[
    str | None,
    Query(
        max_length=RECORD_SET_FILE_NAME_MAX,
        description="A file in the record set folder, relative to it, read in place of an upload.",
    ),
]


@contextmanager
def _answered() -> Iterator[None]:
    """`record_sets.Refused` as its status, with its code where a page tells it apart."""
    try:
        yield
    except record_sets.Refused as refused:
        raise HTTPException(**_refusal(refused)) from refused


def _refusal(refused: record_sets.Refused) -> dict[str, Any]:
    """The status and detail `refused` is answered with.

    **Each status is spelled out** so `tests/test_refusals.py` can read what these routes
    answer: a status passed through as a variable is one its walk cannot read, and a
    refusal it cannot read is a route whose declared refusals nobody checks. A status
    `record_sets` gains raises here, a 500, rather than being answered as another.
    """
    detail: object = {"message": refused.message, "code": refused.code} if refused.code else refused.message
    match refused.status:
        case status.HTTP_400_BAD_REQUEST:
            return {"status_code": status.HTTP_400_BAD_REQUEST, "detail": detail}
        case status.HTTP_409_CONFLICT:
            return {"status_code": status.HTTP_409_CONFLICT, "detail": detail}
        case status.HTTP_413_CONTENT_TOO_LARGE:
            return {"status_code": status.HTTP_413_CONTENT_TOO_LARGE, "detail": detail}
    raise ValueError(f"record_sets refused with {refused.status}, which no route answers")


@refuses(status.HTTP_404_NOT_FOUND)
def _record_set(record_set_id: RowId, db: DbSession) -> RecordSet:
    record_set = db.get(RecordSet, record_set_id)
    if record_set is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such record set.")
    return record_set


TheRecordSet = Annotated[RecordSet, Depends(_record_set)]


def _out(record_set: RecordSet, counts: tuple[int, int]) -> RecordSetOut:
    books, withdrawn = counts
    return RecordSetOut(
        id=record_set.id,
        name=record_set.name,
        vendor=record_set.vendor,
        public_note=record_set.public_note,
        published=record_set.published,
        sru=record_set.sru,
        oai=record_set.oai,
        created_at=record_set.created_at,
        books=books,
        withdrawn_books=withdrawn,
    )


def _one_out(db: Session, viewer_id: int, record_set: RecordSet) -> RecordSetOut:
    return _out(record_set, record_sets.book_counts(db, viewer_id, [record_set.id])[record_set.id])


def _source(file: UploadFile | None, folder_file: str | None) -> record_sets.Source:
    """The file a load reads: an upload or a folder file, exactly one."""
    if file is not None and folder_file is None:
        return record_sets.Upload(name=file.filename or "", stream=file.file)
    if folder_file is not None and file is None:
        return record_sets.InFolder(name=folder_file)
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Send a file or name one in the record set folder, not both.",
    )


def _step_out(step: record_sets.Step) -> RecordSetStepOut:
    return RecordSetStepOut(
        load=RecordSetLoadOut.model_validate(step.load, from_attributes=True),
        total_records=step.total,
        truncated=step.truncated,
    )


@router.get("", response_model=list[RecordSetOut], summary="Every record set, by name")
def list_record_sets(db: DbSession, current_user: CurrentUser) -> list[RecordSetOut]:
    """Each set with its Books counted through the shelf, on it and withdrawn."""
    rows = db.query(RecordSet).order_by(RecordSet.name_folded).all()
    counts = record_sets.book_counts(db, current_user.id, [row.id for row in rows])
    return [_out(row, counts[row.id]) for row in rows]


@router.post(
    "", response_model=RecordSetOut, status_code=status.HTTP_201_CREATED, summary="Make a record set"
)
def create_record_set(body: RecordSetCreate, db: DbSession, current_user: CurrentUser) -> RecordSetOut:
    """409 `name_taken` for a name another set holds, 400 `doors_nested` for SRU or OAI on
    with the catalogue switch off (owner Q381)."""
    with _answered():
        record_set = record_sets.create(db, current_user.id, body.model_dump())
    return _out(record_set, (0, 0))


@router.get("/folder", response_model=RecordSetFolderOut, summary="The files in the record set folder")
def record_set_folder() -> RecordSetFolderOut:
    """What `RECORD_SET_DIR` holds, for a file too large to send through a browser (owner
    Q329). Declared before `/{record_set_id}`, which would otherwise take the path."""
    files = record_sets.folder_files()
    return RecordSetFolderOut(mounted=files is not None, files=files or [])


@router.patch(
    "/{record_set_id}", response_model=RecordSetOut, summary="Rename a record set or set its switches"
)
def update_record_set(
    body: RecordSetUpdate, record_set: TheRecordSet, db: DbSession, current_user: CurrentUser
) -> RecordSetOut:
    """The fields sent change; the refusals are `create_record_set`'s."""
    with _answered():
        record_sets.update(db, record_set, body.changes())
    return _one_out(db, current_user.id, record_set)


@router.delete(
    "/{record_set_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete an emptied record set"
)
def delete_record_set(record_set: TheRecordSet, db: DbSession, current_user: CurrentUser) -> None:
    """The set and its loads go. 409 `set_has_books` while a Book of it is on the shelf or
    in the trash: withdraw the set and purge its withdrawn first. 409 `load_running` while
    a load of it runs."""
    with _answered():
        record_sets.delete(db, current_user.id, record_set)


@router.get("/{record_set_id}/loads", response_model=list[RecordSetLoadOut], summary="A record set's loads")
def list_record_set_loads(record_set: TheRecordSet, db: DbSession) -> list[RecordSetLoad]:
    """Newest first: the first is the one `continue` may carry on, when it is unfinished."""
    return record_sets.loads_of(db, record_set.id)


@router.post("/{record_set_id}/preview", response_model=RecordSetPreviewOut, summary="Preview a load")
def preview_record_set_load(
    record_set: TheRecordSet,
    db: DbSession,
    current_user: CurrentUser,
    kind: _Kind,
    file: Annotated[UploadFile | None, File()] = None,
    folder_file: _FolderFile = None,
    charset: _Charset = None,
) -> RecordSetPreviewOut:
    """What loading the file would add, update, withdraw and refuse, over the whole file,
    and its first records. Writes nothing.

    Rate limited with the imports, as the MARC preview is: reading the file is the cost.
    """
    import_limiter.check(current_user.username)
    with _answered():
        preview = record_sets.preview(
            db, current_user.id, record_set, kind, charset, _source(file, folder_file)
        )
    return RecordSetPreviewOut(
        total_records=preview.total,
        serialisation=preview.serialisation,
        would_add=preview.added,
        would_update=preview.updated,
        would_withdraw=preview.withdrawn,
        refused=preview.refused,
        rows=[
            RecordSetPreviewRow(key=row.key, title=row.title, author=row.author, isbn=row.isbn)
            for row in preview.rows
        ],
    )


@router.post(
    "/{record_set_id}/loads", response_model=RecordSetStepOut, summary="Load a file into a record set"
)
def start_record_set_load(
    record_set: TheRecordSet,
    db: DbSession,
    current_user: CurrentUser,
    kind: _Kind,
    file: Annotated[UploadFile | None, File()] = None,
    folder_file: _FolderFile = None,
    charset: _Charset = None,
) -> RecordSetStepOut:
    """Start a load and run its first step.

    An upload up to 256 MiB, or a file in the folder; at most 250,000 records, counted
    before anything is written, so a file past either cap is refused, never cut short
    (owner Q329). 409 `load_running` while a step of the set runs, and 409 `file_changed`
    where the file changes under the first step after it was counted. Where that step was the
    last of a full load from the folder, the load is closed and the file must be loaded again.
    Starting a load closes one of the set left cut short; a full one so closed withdraws
    nothing it left out.
    """
    import_limiter.check(current_user.username)
    source = _source(file, folder_file)
    with _answered(), a_lost_race_answers_409(db, _MET_ANOTHER_CHANGE):
        return _step_out(record_sets.start(db, current_user.id, record_set, kind, charset, source))


@router.post(
    "/{record_set_id}/loads/{load_id}/continue",
    response_model=RecordSetStepOut,
    summary="Continue a load cut short",
)
@refuses(status.HTTP_404_NOT_FOUND)
def continue_record_set_load(
    record_set: TheRecordSet, load_id: RowId, db: DbSession, current_user: CurrentUser
) -> RecordSetStepOut:
    """The load's next step, from where the last stopped, after a restart too (owner Q382).

    409 `not_resumable` for a finished load or one another load has followed, and 409
    `file_changed` where the file is not the one the load started on: the load stays
    resumable once the file is restored, unless it changed under the last step of a full load
    from the folder, which closes it.
    """
    load = db.get(RecordSetLoad, load_id)
    if load is None or load.record_set_id != record_set.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such load of this record set.")
    with _answered(), a_lost_race_answers_409(db, _MET_ANOTHER_CHANGE):
        return _step_out(record_sets.resume(db, current_user.id, load))
