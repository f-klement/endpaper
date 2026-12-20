"""Vendor record sets: a set's own row, and a load of its file in steps (ticket 896).

**One concept, one module** (design section 1): a set's name, vendor, note and three
switches, and a load's file, its steps and its sweep. No SQL of its own over `books`: the
counts are a `Shelf`, and every Book write is `importing.SetImport`'s.

**A load is stepped like a truncated harvest** (owner Q382): `start` and `resume` apply
chunks of `CHUNK_RECORDS` until `STEP_SECONDS` have passed, committing each chunk with the
load's `position`, and answer whether they stopped short. A client calls `resume` until a
step did not; a restart midway leaves `position` to carry on from. A full load left
cut short withdraws nothing it left out, and the next load of its set closes it. A delta
or a deletes load withdraws its records chunk by committed chunk, as it reads them.

**What survives between steps is on disk under `SPOOL_DIR`**, named by the load id, so no
column holds a path: `<id>` is an uploaded file, and `<id>.keys` is the sidecar. Its first
line is the file's record count; every later line is a key a full load keeps, appended and
synced **before** the commit that advances `position`, so a sweep after a restart still
knows every key the file named. A crash between the two writes a chunk's keys twice, which
the set they are read into absorbs. `<id>.marks` is where a step starts reading at each
`CHUNK_RECORDS`th record, and `<id>.xml` a MARCXML file's records standing alone, which a
step reads in place of the file (`marc.mark_set_records`), so no step reads what earlier
steps read. Both are written once, at `start`, and the next load of any set deletes what a
load no step will read again left behind.
"""

import contextlib
import functools
import hashlib
import itertools
import os
import tempfile
import threading
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import IO, TYPE_CHECKING, BinaryIO, Final

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import config
import csv_import
import deadline
import marc
import recognition
import vocabulary_copy
from enums import RecordCharset, RecordSetLoadKind, RecordSetSerialisation, RecordSetSource
from importing import SetImport, SetKeys, stored_record, usable_set_key
from models import RECORD_SET_FILE_NAME_MAX, Book, RecordSet, RecordSetLoad, fold_collection_name
from shelf import Shelf

if TYPE_CHECKING:
    from xml.etree import ElementTree

#: The largest set file a load or a preview takes (owner Q329), uploaded or in the folder.
#: Counted while an upload is spooled, never read whole into memory.
MAX_SET_BYTES: Final = 256 * 1024 * 1024

#: How long one step applies chunks before it answers `truncated`: short of a proxy's
#: usual 60 second timeout, with room for the chunk that crosses it.
STEP_SECONDS: Final = 30.0

#: How many records one chunk reads and applies, and one commit holds.
CHUNK_RECORDS: Final = 500

#: Where uploaded set files and every load's sidecar wait between steps.
SPOOL_DIR: Final = config.DATA_DIR / "record-set-spool"

#: How many files the folder listing names: a vendor folder is a handful of files, and a
#: mount of something larger by mistake must not come back through the browser whole.
FOLDER_LISTED: Final = 1000

#: How many records a preview shows, as the MARC import's preview.
PREVIEW_ROWS: Final = csv_import.PREVIEW_ROWS

#: How much of a file one read moves while it is spooled or hashed.
_BLOCK: Final = 1024 * 1024

#: The `code` of each refusal a page words apart.
LOAD_RUNNING: Final = "load_running"
NOT_RESUMABLE: Final = "not_resumable"
FILE_CHANGED: Final = "file_changed"
NAME_TAKEN: Final = "name_taken"
DOORS_NESTED: Final = "doors_nested"
SET_HAS_BOOKS: Final = "set_has_books"


class Refused(Exception):
    """What this module will not do: the status to answer, the message, and a code for
    the refusals a page tells apart."""

    def __init__(self, status: int, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code


# ── The set ───────────────────────────────────────────────────────────────────


def create(db: Session, creator_id: int, values: Mapping[str, object]) -> RecordSet:
    """A new set from `values`, every switch off unless they say otherwise. Commits."""
    record_set = RecordSet(created_by_user_id=creator_id)
    _write(db, record_set, values)
    db.add(record_set)
    _commit(db, record_set)
    db.refresh(record_set)
    return record_set


def update(db: Session, record_set: RecordSet, changes: Mapping[str, object]) -> RecordSet:
    """`record_set` with `changes` written over it. Commits."""
    _write(db, record_set, changes)
    _commit(db, record_set)
    db.refresh(record_set)
    return record_set


def _write(db: Session, record_set: RecordSet, values: Mapping[str, object]) -> None:
    """Set `values` on the row, refusing what its constraints would.

    **Refused here rather than left to the database** so the admin reads why: SRU or OAI
    on while the catalogue is off is `ck_record_sets_doors_nested` (owner Q381), and a
    name another set holds in any case is `uq_record_sets_name_folded`.
    """
    for name, value in values.items():
        setattr(record_set, name, value)
    if not record_set.published and (record_set.sru or record_set.oai):
        raise Refused(400, "SRU and OAI hand out a set only while it is in the catalogue.", DOORS_NESTED)
    if _name_taken(db, record_set.name, record_set.id):
        raise Refused(409, _NAME_TAKEN, NAME_TAKEN)


_NAME_TAKEN: Final = "Another record set already has that name."


def _commit(db: Session, record_set: RecordSet) -> None:
    """Commit, answering a name another set took between `_write`'s check and here as the
    same 409 the check gives, not a 500. Asked again after the rollback, as
    `stations._name_taken_meanwhile` does, since each engine names the constraint
    differently; anything else the commit refused is raised."""
    name, own_id = record_set.name, record_set.id
    try:
        db.commit()
    except IntegrityError as error:
        db.rollback()
        if _name_taken(db, name, own_id):
            raise Refused(409, _NAME_TAKEN, NAME_TAKEN) from error
        raise


def _name_taken(db: Session, name: str, own_id: int | None) -> bool:
    """Whether a set other than `own_id` holds `name`, in any case."""
    same_name = db.query(RecordSet.id).filter(RecordSet.name_folded == fold_collection_name(name))
    if own_id is not None:
        same_name = same_name.filter(RecordSet.id != own_id)
    # No autoflush: the rename this checks would be flushed into the unique index first.
    with db.no_autoflush:
        return same_name.first() is not None


def delete(db: Session, viewer_id: int, record_set: RecordSet) -> None:
    """Delete the set and its loads, with what they kept on disk. Commits.

    **Refused while a Book of it is left, on the shelf or in the trash**, which the admin
    withdraws and purges first: `fk_books_record_set_id` restricts the delete anyway, and
    refusing here says why. Refused too while a load of it runs, and the load guard is held
    to the commit, so no load adds a Book between the count and the delete. Each load's
    files go before its row does, since `_sweep_closed` finds files only by a row naming them.
    """
    with one_load(record_set.id):
        if any(book_counts(db, viewer_id, [record_set.id])[record_set.id]):
            raise Refused(409, "Withdraw and purge the set's Books before deleting it.", SET_HAS_BOOKS)
        for load in loads_of(db, record_set.id):
            _discard(load.id)
        db.delete(record_set)
        db.commit()


def book_counts(db: Session, viewer_id: int, ids: Iterable[int]) -> dict[int, tuple[int, int]]:
    """Each set's Books `viewer_id` sees, as (on the shelf, withdrawn to the trash).

    **Through `Shelf`** (CLAUDE.md rule 2): a count of Books is a disclosure like a list.
    """
    wanted = list(ids)

    def counted(shelf: Shelf) -> dict[int, int]:
        rows = (
            shelf.where(Book.record_set_id.in_(wanted))
            .select(Book.record_set_id, func.count(Book.id))
            .group_by(Book.record_set_id)
        )
        return dict(rows)

    live = counted(Shelf.seen_by(db, viewer_id))
    trashed = counted(Shelf.trashed_by(db, viewer_id))
    return {
        record_set_id: (live.get(record_set_id, 0), trashed.get(record_set_id, 0)) for record_set_id in wanted
    }


# ── The folder ────────────────────────────────────────────────────────────────


def folder_files() -> list[str] | None:
    """The files under `RECORD_SET_DIR`, relative and sorted, or None where none is mounted.

    A link leading outside the folder is left out, as `_in_folder` refuses it. **The walk
    stops at `FOLDER_LISTED` files and only those are sorted**, so a large mount is never
    walked past the cap in the request; past it, which files are named is the walk's order.
    """
    root = config.record_set_dir()
    if root is None:
        return None
    spool = SPOOL_DIR.resolve()
    found = (path for path in root.rglob("*") if _inside(root, spool, path))
    return sorted(path.relative_to(root).as_posix() for path in itertools.islice(found, FOLDER_LISTED))


def _in_folder(file_name: str) -> Path:
    """The file `file_name` names in `RECORD_SET_DIR`, by `digital_copies._located`'s rule:
    relative, no `..`, no backslash, and inside the folder once every link is resolved."""
    root = config.record_set_dir()
    if root is None:
        raise Refused(400, "No record set folder is mounted on this server.")
    relative = PurePosixPath(file_name)
    # A NUL is refused here because `Path.resolve` raises on one, a 500.
    if (
        not file_name
        or "\x00" in file_name
        or relative.is_absolute()
        or ".." in relative.parts
        or "\\" in file_name
    ):
        raise Refused(400, "That file is not in the record set folder.")
    candidate = root / relative
    if not _inside(root, SPOOL_DIR.resolve(), candidate):
        raise Refused(400, "That file is not in the record set folder.")
    return candidate.resolve()


def _inside(root: Path, spool: Path, path: Path) -> bool:
    """Whether `path` is a file inside `root` once every link on the way is resolved, and
    not under `spool`, which is `SPOOL_DIR` resolved since it may be a link into the folder:
    a folder mounted over the spool would otherwise list and load another load's spooled
    file, which the next load of any set deletes under it. The caller resolves it once,
    since a folder listing asks this of every file."""
    resolved = path.resolve()
    return resolved.is_relative_to(root) and not resolved.is_relative_to(spool) and resolved.is_file()


# ── The file a load reads ─────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class Upload:
    """A set file sent with the request: its name as sent, and its body."""

    name: str
    stream: BinaryIO


@dataclass(frozen=True, slots=True)
class InFolder:
    """A set file in `RECORD_SET_DIR`, named relative to it."""

    name: str


type Source = Upload | InFolder


@dataclass(frozen=True, slots=True)
class _File:
    """A set file on disk, checked and hashed: where it is, what it is, and how it came."""

    path: Path
    name: str
    sha256: str
    source: RecordSetSource


@contextmanager
def _read_once(source: Source) -> Iterator[_File]:
    """The file `source` names, an upload spooled first. A spool nobody kept is removed."""
    if isinstance(source, InFolder):
        path = _in_folder(source.name)
        if path.stat().st_size > MAX_SET_BYTES:
            raise Refused(413, _TOO_LARGE)
        yield _File(path, source.name, _digest(path), RecordSetSource.FOLDER)
        return
    path, sha256 = _spool(source.stream)
    try:
        yield _File(path, _bounded_name(source.name), sha256, RecordSetSource.UPLOAD)
    finally:
        path.unlink(missing_ok=True)


_TOO_LARGE: Final = (
    f"That file is larger than {MAX_SET_BYTES // (1024 * 1024)} MB, the most a record set file may be."
)


def _spool(stream: BinaryIO) -> tuple[Path, str]:
    """`stream` written to a file under `SPOOL_DIR` a block at a time, with its SHA-256.

    **The cap is counted while the file is written**, never by reading `cap + 1` bytes into
    memory: a 256 MiB body held whole is the memory this module exists not to take.
    """
    SPOOL_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=SPOOL_DIR, prefix="upload-", delete=False) as spool:
        path = Path(spool.name)
        try:
            _sweep_abandoned_uploads(path)
            sha256 = _copied(stream, spool)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
    return path, sha256


#: How old an `upload-*` spool is before a later upload removes it as abandoned. A spool
#: is renamed under its load id once counted, so one left under its upload name past this
#: belongs to a process killed while writing or counting it; no request takes this long.
_ABANDONED_AFTER: Final = 24 * 60 * 60


def _sweep_abandoned_uploads(fresh: Path) -> None:
    """Remove each upload spool older than `_ABANDONED_AFTER`, up to 256 MiB of disk each
    that nothing else would ever remove. Aged against `fresh`, the spool just made, so
    the filesystem's clock is the only one read."""
    oldest = fresh.stat().st_mtime - _ABANDONED_AFTER
    for path in SPOOL_DIR.glob("upload-*"):
        with contextlib.suppress(FileNotFoundError):
            if path.stat().st_mtime < oldest:
                path.unlink()


def _copied(stream: BinaryIO, spool: IO[bytes]) -> str:
    """Copy `stream` into `spool`, answering its SHA-256, refusing it past the cap or empty."""
    digest = hashlib.sha256()
    written = 0
    while block := stream.read(_BLOCK):
        written += len(block)
        if written > MAX_SET_BYTES:
            raise Refused(413, _TOO_LARGE)
        digest.update(block)
        spool.write(block)
    if not written:
        raise Refused(400, "That file is empty.")
    return digest.hexdigest()


def _digest(path: Path) -> str:
    """The SHA-256 of a file, read a block at a time."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _bounded_name(name: str) -> str:
    """An upload's name as the load row keeps it: its last part, within the column."""
    return (PurePosixPath(name.replace("\\", "/")).name or "upload")[:RECORD_SET_FILE_NAME_MAX]


def _measured(path: Path) -> tuple[RecordSetSerialisation, int]:
    """How the file is written and how many records it holds.

    **Counted before anything is written**, so a file past `marc.MAX_SET_RECORDS` is
    refused whole rather than loaded to the cap (owner Q329), and a MARCXML file that does
    not parse is refused before its first record is applied.
    """
    with path.open("rb") as stream, _reading_refused():
        total = marc.count_set_records(stream)
        stream.seek(0)
        return _serialisation(marc.is_iso2709(stream), total), total


def _marked(path: Path, spool: IO[bytes]) -> tuple[RecordSetSerialisation, marc.SetMarks]:
    """`_measured` for a load, marking where each of its steps starts reading
    (`marc.mark_set_records`): a MARCXML file's records are written to `spool`."""
    with path.open("rb") as stream, _reading_refused():
        marks = marc.mark_set_records(stream, spool, CHUNK_RECORDS)
    return _serialisation(marks.iso2709, marks.total), marks


def _serialisation(iso2709: bool, total: int) -> RecordSetSerialisation:
    if total > marc.MAX_SET_RECORDS:
        raise Refused(
            413, f"That file holds {total:,} records; a record set file may hold {marc.MAX_SET_RECORDS:,}."
        )
    return RecordSetSerialisation.ISO2709 if iso2709 else RecordSetSerialisation.MARCXML


@contextmanager
def _reading_refused() -> Iterator[None]:
    """A reading refusal answered 400."""
    try:
        yield
    except marc.MarcError as error:
        raise Refused(400, str(error)) from error


# ── A load ────────────────────────────────────────────────────────────────────

#: The sets a load runs on now. A process lock is a pod lock, as `harvester._ONE_RUN`'s is:
#: the image runs one worker.
_RUNNING: Final[set[int]] = set()
_RUNNING_GUARD: Final = threading.Lock()


@contextmanager
def one_load(record_set_id: int) -> Iterator[None]:
    """The body runs as the only load of its set, or `Refused` 409 before it starts.

    **Refused rather than queued**, for `harvester.one_run`'s reason: two steps over one
    load would each apply the same chunk from the same `position`.
    """
    with _RUNNING_GUARD:
        if record_set_id in _RUNNING:
            raise Refused(409, "A load of this record set is running. Wait for it to finish.", LOAD_RUNNING)
        _RUNNING.add(record_set_id)
    try:
        yield
    finally:
        with _RUNNING_GUARD:
            _RUNNING.discard(record_set_id)


@dataclass(frozen=True, slots=True)
class Step:
    """Where a load stands after a step: its row, its file's record count, and whether the
    step stopped at its time budget with records left."""

    load: RecordSetLoad
    total: int | None
    truncated: bool


def start(
    db: Session,
    viewer_id: int,
    record_set: RecordSet,
    kind: RecordSetLoadKind,
    charset: RecordCharset | None,
    source: Source,
) -> Step:
    """A new load of `source` into `record_set`, and its first step.

    Closes a load of the set left cut short, deleting what it kept on disk, so the
    new one is the only one `resume` carries on.
    """
    until = deadline.in_(STEP_SECONDS)
    with one_load(record_set.id), _read_once(source) as file, _new_spool() as spool:
        serialisation, marks = _marked(file.path, spool)
        load = RecordSetLoad(
            record_set_id=record_set.id,
            kind=kind,
            serialisation=serialisation,
            # MARCXML's text is already decoded, so a charset would describe nothing.
            charset=charset if serialisation == RecordSetSerialisation.ISO2709 else None,
            source=file.source,
            file_name=file.name,
            file_sha256=file.sha256,
            run_by_user_id=viewer_id,
        )
        db.add(load)
        db.flush()
        kept = _keep(load.id, file, marks, spool)
        db.commit()
        _sweep_closed(db)
        return _steps(db, viewer_id, load, kept, until)


def resume(db: Session, viewer_id: int, load: RecordSetLoad) -> Step:
    """The next step of a load cut short, from its `position`.

    409 `not_resumable` for a finished load or one another load of the set has followed,
    and 409 `file_changed` where the file is gone or its hash is not the one the load
    started on, or its framing fails where the count found it whole, or it changed while a
    step read it: a position counted in one file means nothing in another.
    """
    until = deadline.in_(STEP_SECONDS)
    with one_load(load.record_set_id):
        # Another step may have moved it between this request's read and the lock.
        db.refresh(load)
        _refuse_unresumable(db, load)
        path = _file_of(load)
        if path is None or _digest(path) != load.file_sha256:
            raise Refused(
                409,
                "The file this load reads has changed or gone since it started. Load it again.",
                FILE_CHANGED,
            )
        return _steps(db, viewer_id, load, path, until)


def loads_of(db: Session, record_set_id: int) -> list[RecordSetLoad]:
    """The set's loads, newest first."""
    return (
        db.query(RecordSetLoad)
        .filter(RecordSetLoad.record_set_id == record_set_id)
        .order_by(RecordSetLoad.id.desc())
        .all()
    )


def total_of(load: RecordSetLoad) -> int | None:
    """How many records the load's file holds, while its sidecar is kept: until it finishes."""
    sidecar = _sidecar(load.id)
    if load.finished_at is not None or not sidecar.is_file():
        return None
    with sidecar.open(encoding="utf-8") as lines:
        return int(lines.readline())


def _refuse_unresumable(db: Session, load: RecordSetLoad) -> None:
    latest = (
        db.query(func.max(RecordSetLoad.id))
        .filter(RecordSetLoad.record_set_id == load.record_set_id)
        .scalar()
    )
    if load.finished_at is not None or load.id != latest:
        raise Refused(
            409,
            "That load has finished, or another load of the set has started since. Load the file again.",
            NOT_RESUMABLE,
        )


def _file_of(load: RecordSetLoad) -> Path | None:
    """The file a load reads, or None where it, its marks or its MARCXML spool is no longer
    there: a step reads all three, and a missing one would otherwise be a 500."""
    if not _marks(load.id).is_file():
        return None
    if load.serialisation == RecordSetSerialisation.MARCXML and not _normalised(load.id).is_file():
        return None
    if load.source == RecordSetSource.UPLOAD:
        path = _spooled(load.id)
        return path if path.is_file() else None
    try:
        return _in_folder(load.file_name)
    except Refused:
        return None


def _steps(db: Session, viewer_id: int, load: RecordSetLoad, path: Path, until: float) -> Step:
    """Apply chunks from `position` until the file ends or the budget is spent.

    **Each chunk commits with its `position`**, so a step cut short anywhere, a restart
    included, resumes at the first record no commit holds. A full load's sweep runs only
    in the step that reaches the end, over every key the sidecar kept.

    **`until` is taken when the request arrives**, before the spool, the hash and the
    count, so the work ahead of the first chunk spends the budget too. A step still applies
    one chunk however late it starts, or a load whose prefix outlasts the budget would
    never move. **That prefix costs the same wherever the load resumes**: the reading
    starts at its mark (`_resumed`), never at the file's start, so a resume's overrun is
    a hash of the file and one chunk, and only `start`'s count reads the whole file.
    """
    importer = SetImport.for_load(db, viewer_id, load)
    copies = functools.partial(vocabulary_copy.held_preferred_labels, db)
    with _resumed(load, path) as records:
        for chunk in itertools.batched(records, CHUNK_RECORDS, strict=False):
            kept = importer.apply(marc.read_keyed(chunk, copies))
            if load.kind == RecordSetLoadKind.FULL:
                _remember(load.id, kept)
            load.position += len(chunk)
            db.commit()
            if deadline.left(until) <= 0:
                return Step(load, total_of(load), truncated=True)
    return _finish(db, importer, load, path)


@contextmanager
def _resumed(load: RecordSetLoad, path: Path) -> Iterator[Iterator[ElementTree.Element | None]]:
    """The load's records from its `position`, read from the last mark at or before it: the
    set file at `path` for ISO 2709, the load's spool for MARCXML."""
    every, *offsets = (int(line) for line in _marks(load.id).read_text(encoding="utf-8").split())
    mark = min(load.position // every, len(offsets) - 1)
    iso2709 = load.serialisation == RecordSetSerialisation.ISO2709
    with (path if iso2709 else _normalised(load.id)).open("rb") as file:
        yield _records(
            marc.set_records_from(
                file, iso2709, load.charset, offset=offsets[mark], skip=load.position - mark * every
            )
        )


def _records(
    records: Iterator[ElementTree.Element | None],
) -> Iterator[ElementTree.Element | None]:
    """A set file's records, a reading refusal answered 400, and a file changed under a
    load's step 409 `file_changed`, as `resume` answers a changed hash: the file was
    accepted, so the fault is the change, and the load stays resumable once it is undone.
    The `file_changed` of `_finish`, a change found after the last step read, closes it."""
    with _reading_refused():
        try:
            yield from records
        except marc.SetFileChanged as error:
            raise Refused(409, str(error), FILE_CHANGED) from error


def _finish(db: Session, importer: SetImport, load: RecordSetLoad, path: Path) -> Step:
    """A load read to its end: swept if full, stamped finished, its spool and sidecar gone.

    **Swept only where every record the count found was read**: the reading ending early,
    whatever the cause, leaves keys the sidecar never saw, and a sweep then would withdraw
    their Books.

    **And only where the file is still the one the load started on.** The hash is taken
    before a step reads, so a file written in place while the last step reads it leaves
    the sidecar holding keys of two files, and a sweep then would withdraw the Books whose
    records that reading missed. Such a load is closed unswept and answers 409
    `file_changed`: resumed, it would sweep with those same keys.

    **Only the last step is covered.** A file written in place under an earlier step is
    refused by the next `resume`'s hash, but the load stays resumable, so a file restored
    byte for byte afterwards resumes and is swept with the mixed step's keys.
    """
    total = total_of(load)
    full = load.kind == RecordSetLoadKind.FULL and load.position == total
    changed = full and not _read_as_started(load, path)
    if full and not changed:
        importer.sweep(_remembered(load.id))
    load.finished_at = datetime.now(UTC).replace(tzinfo=None)
    db.commit()
    _discard(load.id)
    if changed:
        raise Refused(
            409,
            "The file changed while this load read it, so nothing it left out was withdrawn. Load it again.",
            FILE_CHANGED,
        )
    return Step(load, total, truncated=False)


def _read_as_started(load: RecordSetLoad, path: Path) -> bool:
    """Whether the file the load's steps read is still the one it started on. Only a folder
    ISO 2709 load's steps read a file something else may write: a MARCXML load's read the
    spool its `start` wrote, and an upload's `path` is the server's own spool.

    **A file that is gone or unreadable counts as changed.** Deleted, moved or made
    unreadable while the step read it, it can no longer prove what that step read, and the
    error would be a 500 that leaves the load unfinished and answering `file_changed` to
    every resume. **Any other `OSError` stays a 500**: a transient one (EIO, EMFILE, a stale
    handle) says nothing about the file, and the load left at its end is swept by a resume
    whose rehash succeeds, where closing it would make the whole file load again.
    """
    if load.serialisation != RecordSetSerialisation.ISO2709 or load.source != RecordSetSource.FOLDER:
        return True
    try:
        return _digest(path) == load.file_sha256
    except FileNotFoundError, NotADirectoryError, PermissionError:
        return False


def _sweep_closed(db: Session) -> None:
    """Delete what each load no step will read again kept on disk, of every set: a finished
    load's, and one a later load of its set has followed, the set's cut short load closed
    by the load just started included.

    **Only rows this session can see are judged**, so a load another request has flushed
    and not yet committed keeps its files. A load whose row is gone leaves files nothing
    here names, so deleting a set must discard its loads' files first.
    """
    names = (path.name.partition(".")[0] for path in SPOOL_DIR.iterdir())
    held = {int(name) for name in names if name.isascii() and name.isdigit()}
    latest = db.query(func.max(RecordSetLoad.id)).group_by(RecordSetLoad.record_set_id)
    closed = db.query(RecordSetLoad.id).filter(
        RecordSetLoad.id.in_(held),
        RecordSetLoad.finished_at.is_not(None) | RecordSetLoad.id.not_in(latest.scalar_subquery()),
    )
    for (load_id,) in closed:
        _discard(load_id)


def _spooled(load_id: int) -> Path:
    return SPOOL_DIR / str(load_id)


def _sidecar(load_id: int) -> Path:
    return SPOOL_DIR / f"{load_id}.keys"


def _marks(load_id: int) -> Path:
    """`marc.SetMarks.every`, then each of its offsets, one per line."""
    return SPOOL_DIR / f"{load_id}.marks"


def _normalised(load_id: int) -> Path:
    """A MARCXML load's records, each standing alone (`marc.mark_set_records`)."""
    return SPOOL_DIR / f"{load_id}.xml"


@contextmanager
def _new_spool() -> Iterator[IO[bytes]]:
    """A file under `SPOOL_DIR` that `_keep` renames, removed if it never does. Named as an
    upload spool, so a process killed while writing it leaves one `_spool` ages out."""
    SPOOL_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=SPOOL_DIR, prefix="upload-", delete=False) as spool:
        try:
            yield spool
        finally:
            Path(spool.name).unlink(missing_ok=True)


def _keep(load_id: int, file: _File, marks: marc.SetMarks, spool: IO[bytes]) -> Path:
    """Keep what a load's later steps read, synced before the load commits, answering where
    its file now is: the sidecar started with the record count, the marks, a MARCXML
    file's spool and an upload, each moved under the load's id."""
    _synced_append(_sidecar(load_id), f"{marks.total}\n", mode="w")
    _synced_append(_marks(load_id), "".join(f"{line}\n" for line in (marks.every, *marks.offsets)), mode="w")
    if not marks.iso2709:
        spool.flush()
        os.fsync(spool.fileno())
        Path(spool.name).rename(_normalised(load_id))
    if file.source == RecordSetSource.FOLDER:
        return file.path
    return file.path.rename(_spooled(load_id))


def _remember(load_id: int, keys: set[str]) -> None:
    """Append a chunk's kept keys to the sidecar, synced to disk before the chunk commits.

    One per line, which `importing.usable_set_key` keeps sound by refusing a key holding
    a control character.
    """
    if keys:
        _synced_append(_sidecar(load_id), "".join(f"{key}\n" for key in sorted(keys)))


def _remembered(load_id: int) -> set[str]:
    """Every key the sidecar kept: its lines after the first."""
    lines = _sidecar(load_id).read_text(encoding="utf-8").split("\n")
    return {line for line in lines[1:] if line}


def _synced_append(path: Path, text: str, *, mode: str = "a") -> None:
    with path.open(mode, encoding="utf-8") as sidecar:
        sidecar.write(text)
        sidecar.flush()
        os.fsync(sidecar.fileno())


def _discard(load_id: int) -> None:
    for path in (_spooled(load_id), _sidecar(load_id), _marks(load_id), _normalised(load_id)):
        path.unlink(missing_ok=True)


# ── A preview ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class PreviewRow:
    """One record as a preview lists it."""

    key: str
    title: str
    author: str | None
    isbn: str | None


@dataclass(frozen=True, slots=True)
class Preview:
    """What a load of the file would do, counted over the whole file."""

    total: int
    serialisation: RecordSetSerialisation
    added: int
    updated: int
    withdrawn: int
    refused: int
    rows: list[PreviewRow]


@dataclass(slots=True)
class _Previewing:
    """The counts of a preview, a record at a time, by the rules `SetImport` applies."""

    kind: RecordSetLoadKind
    keys: SetKeys
    added: int = 0
    updated: int = 0
    refused: int = 0
    seen: set[str] = field(default_factory=set)
    #: The Books a load would withdraw, by id, so one named twice counts once.
    gone: set[int] = field(default_factory=set)
    rows: list[PreviewRow] = field(default_factory=list)

    def count(self, entry: marc.KeyedRecord) -> None:
        key = entry.key
        if key is None or not usable_set_key(key):
            self.refused += 1
            return
        answer = self.keys.answer(key)
        if entry.withdrawn or self.kind == RecordSetLoadKind.DELETES:
            if isinstance(answer, recognition.Seen):
                self.gone.add(answer.book_id)
            return
        self.seen.add(key)
        if entry.record is None:
            self.refused += 1
            return
        self._settled(key, entry, answer)

    def _settled(self, key: str, entry: marc.KeyedRecord, answer: recognition.Answer) -> None:
        if isinstance(answer, recognition.Unknown):
            self.added += 1
        else:
            self.updated += 1
        if len(self.rows) < PREVIEW_ROWS and entry.record is not None:
            stored = stored_record(entry.record)
            self.rows.append(
                PreviewRow(key=key, title=stored.title or "", author=stored.author, isbn=stored.isbn)
            )

    def withdrawn(self) -> int:
        if self.kind == RecordSetLoadKind.FULL:
            self.gone.update(self.keys.left_out(self.seen))
        return len(self.gone)


def preview(
    db: Session,
    viewer_id: int,
    record_set: RecordSet,
    kind: RecordSetLoadKind,
    charset: RecordCharset | None,
    source: Source,
) -> Preview:
    """What loading `source` as `kind` would add, update, withdraw and refuse. Writes nothing.

    **Over the whole file**, as the load reads it: a full file's withdrawals are known only
    at its end. `updated` counts every record matching a Book of the set, whether or not
    its values differ, and a withdrawn Book re-sent among them.
    """
    with _read_once(source) as file:
        serialisation, total = _measured(file.path)
        counts = _Previewing(kind, SetKeys.of(db, viewer_id, record_set.id))
        copies = functools.partial(vocabulary_copy.held_preferred_labels, db)
        with file.path.open("rb") as stream:
            records = _records(marc.set_records(stream, charset))
            for chunk in itertools.batched(records, CHUNK_RECORDS, strict=False):
                for entry in marc.read_keyed(chunk, copies):
                    counts.count(entry)
    return Preview(
        total=total,
        serialisation=serialisation,
        added=counts.added,
        updated=counts.updated,
        withdrawn=counts.withdrawn(),
        refused=counts.refused,
        rows=counts.rows,
    )
