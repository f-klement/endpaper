"""Downloading the whole catalogue, and putting one back.

Admin only, both directions. A backup contains every account's password hash
and every member's private books, and a restore replaces the lot.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

import anyio.to_thread
from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

import backup as backup_service
import downloads
import scheduled_backups
import settings_store
import vocabulary_copy
from auth import require_admin
from dependencies import DbSession
from enums import Ticker
from models import User
from ratelimit import backup_limiter
from schemas import RestoreResult, ScheduledBackupOut

router = APIRouter(prefix="/api/backup", tags=["backup"])

#: An archive is a database plus every cover image, so the ordinary upload cap
#: is far too small. This is generous enough for a library's whole library
#: and small enough that a mistaken upload cannot exhaust the pod's memory.
MAX_ARCHIVE_BYTES = 512 * 1024 * 1024

#: What an archive is sent as, and the only home for the string: the route sets
#: it on the response and the route's `responses` declares it, so a literal at
#: each site would be a promise and a delivery that can disagree.
ARCHIVE_MEDIA_TYPE = "application/zip"


@router.get(
    "",
    # `response_class=Response` **and** the dictionary, because either alone is
    # weaker than it reads: the dictionary alone leaves `application/json` in
    # the 200 beside the zip, and `response_class=StreamingResponse` alone
    # declares no content at all. `routers/books.export_books` carries the
    # measurement.
    response_class=Response,
    responses={
        200: {
            "content": {ARCHIVE_MEDIA_TYPE: {}},
            "headers": downloads.DOWNLOAD_DISPOSITION,
        }
    },
)
def download_backup(
    db: DbSession,
    current_user: Annotated[User, Depends(require_admin)],
) -> StreamingResponse:
    """The whole database and every cover, as a zip.

    Not paginated and not streamed row by row: the archive has to be internally
    consistent, so it is built in one pass from one session and then sent.
    A library is megabytes, not gigabytes.

    **Rationed, and the schema does not say so.** The refusal is a 429 carrying
    `Retry-After`, undeclared for the reason `routers/books.export_books`
    states: this document declares a 401, a 403 or a 404 wherever the code a
    route runs builds one and no other refusal on any operation, so declaring a
    429 here alone would make it look deliberate and every other one look
    accidental. `tests/test_refusals.py` holds the first half and
    `tests/test_errors.py::TestTheDocumentDeclaresNoOtherRefusal` the second,
    because a reason described in prose rots silently where an asserted one
    reddens.

    **The limit bounds how often an archive is built and nothing else.** It
    does not bound how large one is: `MAX_ARCHIVE_BYTES` is the *restore*
    upload cap and the body size middleware's, both on `/backup/restore`, and
    the download reads neither, so `build_archive` returns the whole library as
    `bytes` with nothing above it. Nor does it bound how many are built at
    once: a sliding window counts starts, not responses in flight, so three
    concurrent builds are inside it. Both of those are a concurrency bound,
    which is a different instrument.
    """
    # After `require_admin`, which is a parameter dependency and has therefore
    # already refused by the time this line runs. A path operation dependency
    # is inserted ahead of the endpoint's own parameters, so a charge placed
    # there runs before the gate unless it depends on **whichever dependency
    # refuses**, which on this route is `require_admin` and not the
    # authenticator underneath it. Measured 2026-09-29, this worktree's
    # FastAPI: keyed on the address, which needs no session, the charge runs
    # with authentication never reached, so a caller holding none spends the
    # administrator's budget; keyed on `CurrentUser`, which is the safe shape
    # on the export because authentication is that route's only gate, a plain
    # member is charged and then answered 403. `routers/books.export_books`
    # carries the export's two shapes and the reason for the key. The safe
    # shape is named here rather than read off that route, because the gate
    # here is authorisation and there it is authentication.
    backup_limiter.check(current_user.username)

    archive = backup_service.build_archive(db)
    filename = f"endpaper-backup-{downloads.datestamp()}.zip"
    return StreamingResponse(
        iter([archive]),
        media_type=ARCHIVE_MEDIA_TYPE,
        headers=downloads.attachment(filename),
    )


def _now() -> datetime:
    """The one clock the scheduled archive routes read, naive UTC as every stored time is."""
    return datetime.now(UTC).replace(tzinfo=None)


@router.get("/scheduled", response_model=ScheduledBackupOut)
def read_scheduled_backup(_admin: Annotated[User, Depends(require_admin)]) -> ScheduledBackupOut:
    """When the newest archive the server took of itself was taken, and whether it is stale (ticket 888).

    Here rather than on the Statistics page, which library mode alone has: the
    server takes its archive in either mode, so the warning reaches an admin in
    either.
    """
    found = scheduled_backups.newest(_now())
    return ScheduledBackupOut(at=found.at, stale=found.stale)


@router.post("/scheduled", status_code=status.HTTP_204_NO_CONTENT)
def take_scheduled_backup(
    db: DbSession,
    _admin: Annotated[User, Depends(require_admin)],
) -> None:
    """Take the daily archive into `BACKUP_DIR` if one is due, as a tick does (ticket 888).

    The endpoint an external cron calls where `ENABLE_OVERDUE_TICKER=false`
    turns the hourly ticker off, so it beats as a tick would. An archive is
    taken only when the newest is a day old, so a cron calling this every hour
    takes one a day. 503 where the folder or the disk refused it; the server
    log says why.
    """
    now = _now()
    ok = scheduled_backups.run(db, now)
    settings_store.record_beat(db, Ticker.SCHEDULED_BACKUPS, now, ok=ok)
    db.commit()
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The scheduled backup could not be written. The server log says why.",
        )


@router.post("/restore", response_model=RestoreResult)
async def restore_backup(
    db: DbSession,
    current_user: Annotated[User, Depends(require_admin)],
    file: Annotated[UploadFile, File()],
    confirm: Annotated[bool, Query(description="Must be true. Restoring replaces everything.")] = False,
) -> RestoreResult:
    """Replace the catalogue with the contents of a backup.

    `confirm` is a required opt-in rather than a body field, so the destructive
    call cannot be made by accident by anything replaying a plain upload. This
    is the only endpoint in the app that destroys data it was not given the id
    of, and it destroys all of it.

    The manifest's shape is checked before the first row is deleted; its rows,
    and each line of a table the archive carries as lines, are read as they are
    inserted, after the deletes. Nothing commits until every table is in, so a
    refusal at either point leaves what was there before. A restore that
    failed halfway would leave a library that is neither the backup nor what
    was there, which is worse than either, so a commit between tables would
    break this.
    """
    if not confirm:
        raise HTTPException(
            status_code=400,
            detail=(
                "Restoring replaces every book, account and cover in this library. "
                "Send confirm=true if that is what you mean to do."
            ),
        )

    data = await file.read(MAX_ARCHIVE_BYTES + 1)
    if len(data) > MAX_ARCHIVE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"That backup is larger than {MAX_ARCHIVE_BYTES // (1024 * 1024)} MB.",
        )

    # Read before the restore, which replaces the accounts table: afterwards this
    # admin may be another account or none, and the history names who restored.
    actor = _Restorer(id=current_user.id, username=current_user.username)
    try:
        # **Off the event loop**: with a vocabulary loaded a restore takes over
        # a minute at the pod's CPU limit, and on the loop the process answers
        # nothing meanwhile, `/api/healthz` included, so a liveness probe may
        # restart the pod and roll the uncommitted restore back. Measured in
        # `_restore_unless_loading`'s docstring.
        restored = await anyio.to_thread.run_sync(_restore_unless_loading, db, data, actor)
    except vocabulary_copy.Refused as refusal:
        raise HTTPException(status_code=409, detail=f"Not now: {refusal}. Restore once it ends.") from refusal
    except backup_service.RestoreError as error:
        # 400, not 500: the archive is the caller's, and every one of these
        # says exactly what is wrong with it.
        raise HTTPException(status_code=400, detail=str(error)) from error

    # Built from the schema's own field names rather than enumerated by hand,
    # because the hand-written version is how a table gets counted and then
    # silently dropped on the way out. `collections` was added to `_TABLES` and
    # to `RestoreResult`, was populated by `restore()`, and still reported 0
    # here, which is precisely the "reads as a clean restore" failure the field
    # exists to prevent. `restore()` keys its counts by table name and the
    # fields are named after those tables; a field with no matching key reads 0,
    # which is what the enumeration did anyway.
    return RestoreResult(**{name: restored.get(name, 0) for name in RestoreResult.model_fields})


def _restore_unless_loading(db: Session, data: bytes, actor: _Restorer) -> dict[str, int]:
    """`backup.restore`, refused with `vocabulary_copy.Refused` while a
    vocabulary download runs, since the restore replaces the table that load
    is writing: `vocabulary_copy.no_load`. One function so the lock is taken
    and released on the thread that does the restore.

    Run off the loop because, measured 2026-11-20 in a pod limited to 500m
    over a million `vocabulary_labels` rows, the route stalled its event loop
    for 68.7 s in one piece with the restore on the loop, and for no more than
    0.1 s with it here (62.0 s in all). A liveness probe at Kubernetes'
    default threshold restarts the pod after three failed checks.
    """
    with vocabulary_copy.no_load():
        return backup_service.restore(db, data, actor)


@dataclass(frozen=True)
class _Restorer:
    """The restoring admin, read before the restore replaces the accounts table."""

    id: int
    username: str
