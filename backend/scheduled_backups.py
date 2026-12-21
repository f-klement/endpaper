"""The daily archive the server takes of itself, the newest seven kept, and how old the newest is.

Ticket 888, owner Q234. Each archive is `backup.build_archive`'s, so it is the
zip the Settings download hands an admin and restores the same way. They go to
`config.backup_dir`, `BACKUP_DIR` or `DATA_DIR/backups`, which nothing in the
app serves (`config.validate_backup_dir` refuses the one folder that is).

Run by `tick`, which `main.lifespan` hands the hourly ticker as a chore, and by
`POST /api/backup/scheduled` where the ticker is off. **Each run takes an
archive only when the newest is a day old or more**, so an hourly beat makes
one a day, and a day the server was down only delays it.

What each hazard meets:

- **Two processes at once**: a run holds an exclusive `flock` on `_LOCK` in
  the folder, and a run that cannot take it at once skips. Where the
  filesystem ignores the lock, two archives of the same second replace one
  another whole, never interleave.
- **A crash mid write**: the bytes go to a dot named partial file, and only a
  complete, synced file is renamed to an archive's name. A partial left by a
  dead run is deleted by the next run holding the lock.
- **A full disk**: the write fails, the partial is deleted, the run beats as
  failed, and the older archives stay, since rotation runs only after a
  complete archive.
- **Patron data**: each archive is `0600`, and the folder `0700` where a run
  creates it; a folder an operator made keeps the mode they gave it.
- **Somebody else's file in the folder**: rotation deletes only names this
  module writes.
"""

import asyncio
import contextlib
import errno
import fcntl
import logging
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Final

from sqlalchemy.orm import Session

import backup
import config
import logs
import settings_store

logger = logging.getLogger("endpaper.scheduled_backups")

#: How many archives the folder keeps (owner Q234).
KEPT: Final = 7

#: How old the newest archive is before the next run takes another.
EVERY: Final = timedelta(days=1)

#: How old the newest archive is before an admin is warned (owner Q234).
STALE_AFTER: Final = timedelta(days=2)

#: An archive's name carries when it was taken, in UTC, so its age survives a
#: copy that resets the file's times.
_STAMP: Final = "%Y%m%dT%H%M%SZ"
_NAME: Final = re.compile(r"endpaper-backup-(\d{8}T\d{6}Z)\.zip")
_PARTIAL: Final = re.compile(r"\.endpaper-backup-\d{8}T\d{6}Z\.zip\.partial")
_LOCK: Final = ".endpaper-backup.lock"


@dataclass(frozen=True)
class Newest:
    """When the newest archive in the folder was taken, naive UTC, and whether
    an admin is warned of it: None, and warned, where there is none."""

    at: datetime | None
    stale: bool


def newest(now: datetime) -> Newest:
    """The newest archive at `now`, naive UTC.

    **An archive dated after `now` is passed over**, here and by `_due`: one
    named by a clock that ran fast would otherwise read as fresh, and stop
    every run, until the day on its name.
    """
    taken = [at for at in _archives(config.backup_dir()) if at <= now]
    at = max(taken, default=None)
    return Newest(at=at, stale=at is None or now - at > STALE_AFTER)


async def tick(db: Session, now: datetime) -> bool:
    """One run on the ticker's beat, as a chore (`notifications.Chore`), and whether it succeeded.

    In a worker thread: the build reads every table and compresses every
    cover, which on the loop would stall every request for its length.
    """
    return await asyncio.to_thread(run, db, now)


def run(db: Session, now: datetime) -> bool:
    """Take an archive if one is due at `now`, then keep the newest `KEPT`, and say whether that succeeded.

    A failure of the folder or the disk is logged here and answered False, so
    the ticker beats it as failed without a traceback. A database error raises,
    for the ticker to log as it logs every chore's.
    """
    directory = config.backup_dir()
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with _held(directory) as held:
            if held:
                _take_if_due(db, directory, now)
    except OSError as error:
        logger.error(
            "The scheduled backup was not written: %s",
            error,
            extra=logs.event("backup.scheduled_failed", error=_code(error)),
        )
        return False
    return True


def _code(error: OSError) -> str:
    """The error's symbolic name, such as `ENOSPC`, for the log event."""
    return errno.errorcode.get(error.errno or 0, "unknown")


@contextlib.contextmanager
def _held(directory: Path) -> Iterator[bool]:
    """Hold the folder's lock for the block, and say whether it was free.

    Not blocking: a second process finding it held skips its run rather than
    queueing a second archive behind the first. `O_NOFOLLOW`, because
    `DATA_DIR` is not the app's own on every deployment (`credentials`): a
    link planted at the lock's name would have the run create a file at its
    target. The run then fails with `ELOOP`, logged.
    """
    descriptor = os.open(directory / _LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        yield _locked(descriptor)
    finally:
        # Closing the descriptor releases the lock.
        os.close(descriptor)


def _locked(descriptor: int) -> bool:
    """Take the exclusive lock on `descriptor` if it is free, and say whether it was."""
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def _take_if_due(db: Session, directory: Path, now: datetime) -> None:
    """Under the lock: clear a dead run's partial, then archive and rotate if an archive is due."""
    _sweep_partials(directory)
    if _due(directory, now):
        archive = backup.build_archive(db, record=False)
        _write(directory, now, archive)
        # Only once the file is on disk: recorded at the build, a full disk
        # would leave the System tab and the monthly report naming today.
        settings_store.record_archive(db, now, len(archive))
        _rotate(directory, now)


def _due(directory: Path, now: datetime) -> bool:
    """Whether no archive in the folder was taken in the `EVERY` before `now`."""
    return not any(now - EVERY < at <= now for at in _archives(directory))


def _archives(directory: Path) -> list[datetime]:
    """When each archive in the folder was taken, by its name; none where the folder cannot be listed.

    An unlistable folder reads as empty: the warning then shows, and a run's
    write into it fails and is logged.
    """
    try:
        names = os.listdir(directory)
    except OSError:
        return []
    stamps = (match[1] for match in map(_NAME.fullmatch, names) if match)
    return [at for at in map(_taken, stamps) if at is not None]


def _taken(stamp: str) -> datetime | None:
    """The time an archive's name carries, naive UTC, the frame every stored time is in.

    None for a date no calendar has, such as month 13 in a name made by hand:
    raised, it would stop every run and answer `GET /api/backup/scheduled` a 500.
    """
    try:
        return datetime.strptime(stamp, _STAMP)  # noqa: DTZ007  naive UTC by design, as above
    except ValueError:
        return None


def _sweep_partials(directory: Path) -> None:
    """Delete a partial archive a dead run left. Only under the lock, where no live run writes one."""
    for name in os.listdir(directory):
        if _PARTIAL.fullmatch(name):
            (directory / name).unlink(missing_ok=True)


def _write(directory: Path, now: datetime, archive: bytes) -> None:
    """Write `archive` under its name for `now`: to a partial file, synced, then renamed.

    `O_EXCL` and `0600` together, so the file is created here, readable by
    this user alone, and never opened through a name somebody left in place.
    """
    name = f"endpaper-backup-{now.strftime(_STAMP)}.zip"
    partial = directory / f".{name}.partial"
    descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as out:
            out.write(archive)
            out.flush()
            os.fsync(out.fileno())
        partial.replace(directory / name)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    _sync(directory)
    logger.info(
        "Wrote a scheduled backup of %d bytes",
        len(archive),
        extra=logs.event("backup.scheduled", size_bytes=len(archive)),
    )


def _sync(directory: Path) -> None:
    """Sync the folder, so the rename survives a power cut as well as a crash."""
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _rotate(directory: Path, now: datetime) -> None:
    """Delete every archive but the newest `KEPT` taken by `now`, by the time in its name.

    One dated after `now` is neither counted nor deleted: counted, seven such
    names would make each new archive the oldest, deleted by its own run, and
    the whole archive rebuilt every hour until the clock caught up.
    """
    taken = [at for at in _archives(directory) if at <= now]
    for at in sorted(taken)[:-KEPT]:
        (directory / f"endpaper-backup-{at.strftime(_STAMP)}.zip").unlink(missing_ok=True)
