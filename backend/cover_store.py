"""The covers directory, and the only door into it.

Five modules used to import `config.COVERS_DIR`, compose `<base>.<ext>` by hand,
and choose between the two writers in `uploads.py` whose difference is a cover
somebody can see. Nothing owned the layout, so every new call site re-derived it
and `uploads.py` could only warn, at its own site, that picking the wrong writer
is a one word edit.

A caller here names **what** it is storing: an instance's cover, the login
background, a welcome image, or an entry out of an archive. It never names the
directory, the filename, the extension set, or which writer applies.
`uploads.py` keeps the sniffing and the atomic write and stops being a door a
caller configures.

**Which writer sweeps is decided by the argument, not by the caller.** `write`
takes an instance id, and `settle` sweeps the other formats of that cover once the
row naming the new file commits; `restore` takes a filename out of an archive
and must not sweep, because a library that holds both `1.jpg` and `1.png` is a
library whose rows name both (`restore` carries that reasoning). An upload
cannot reach `restore` without inventing a filename, and a restore cannot reach
`write` without discarding the name the archive gave it. The one word edit is
now a different argument.

**Every write of bytes from outside this directory sniffs them**, including the
three whose caller already did. That is what makes "nothing in this directory is anything but
`ALLOWED_IMAGE_EXTENSIONS`" a property of this module rather than of four call
sites checked by hand. `uploads.py` records an allowlist of importing modules
weighed and refused for naming its importers instead of checking what reaches
the disk; this is the door that refusal left open.

**Where a cover file is.** `covers.py` is the other half and answers a different
question: where a cover comes from, and what URL one is served at.

`tests/test_cover_store.py::TestTheDirectoryHasOneOwner` is the enforcement, and
names its own blind spots.
"""

import os
import re
import secrets
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Final

from sqlalchemy.orm import Session

from config import ALLOWED_IMAGE_EXTENSIONS, COVERS_DIR, WELCOME_NAME_PATTERN
from database import on_commit, on_rollback
from uploads import replace_image, sniff_image_extension, sweep_other_formats, write_image

# No logger. Every failure here is raised, and the caller that can say what the
# failure cost is the one that logs it: `covers.store` names the URL a download came
# from, `backup.restore` collects the entries it declined into one line. A
# failure of `settle`'s rollback half is logged by `database.on_rollback`.

#: The login background's base name. Not an instance, so `instance_ids` and `remove`
#: never see it: both of those read or write an integer stem. It lives in this
#: directory because the route that serves it and the route that writes it agree
#: on that, and it is spelled here because this module owns every name in here.
LOGIN_BG_BASE: Final = "login_bg"


class NotAnImage(ValueError):
    """The bytes offered are not a format this app serves.

    A `ValueError`, because `backup.restore` already declines an entry on one
    and the alternative is a 500 on a restore that is otherwise fine.
    """


def _identify(data: bytes) -> str:
    """The extension these bytes will be stored under. Raises `NotAnImage`.

    The one gate every write in this module passes through. `uploads.py` decides
    what an image is; this decides that an unrecognised one never lands.
    """
    extension = sniff_image_extension(data)
    if extension is None:
        raise NotAnImage("Not a JPEG, PNG or WebP image")
    return extension


def _within(path: Path) -> bool:
    """Whether `path` is a name directly inside the covers directory.

    Belt and braces rather than the primary defence, and it is here so that the
    reasoning is in one place instead of at each route that composes a name: a
    cover id is an int and the cover routes constrain the extension to letters,
    so neither half can carry a separator today. This is what still holds when
    somebody changes that without reading why it was safe.

    **The parent, not `relative_to`.** That answers yes for a subdirectory too,
    and this directory is flat: every name in it is `<instance id>`, a further
    image, a welcome image or the login background, `files` and `instance_ids`
    read it with `iterdir`, and nothing here creates a subdirectory. Accepting
    one would mean serving a file no other function in this module can see.

    Symlinks are resolved, so a cover file that is a link out of the directory is
    refused rather than served. Nothing this app writes creates one, and the two
    lookups that apply this are the serving one and `restore`'s destination:
    `_first_on_disk` says why it does not.
    """
    try:
        return path.resolve().parent == COVERS_DIR.resolve()
    except OSError, ValueError:
        return False


def _is_cover(path: Path) -> bool:
    """Whether this file is one of ours, judged by its name alone."""
    return path.suffix.lstrip(".").lower() in ALLOWED_IMAGE_EXTENSIONS


def _first_on_disk(base: str) -> Path | None:
    """The file stored for `base` in whichever format, or None.

    **`sorted`, and the order itself does not matter: being the same order twice
    does.** `ALLOWED_IMAGE_EXTENSIONS` is a frozenset, whose iteration order is
    not stable between processes, and a base can have two formats on disk: `settle`
    sweeps the losers but `restore` deliberately does not.

    Unordered, the consequences are not cosmetic. `routers/books.shelve_cover_image`
    and a merge read the bytes of an instance's cover through this: one run would
    carry one format and the next another, while the row names whichever the
    write left. For the
    login background it is the public login page serving a different image after
    a pod restart with nothing having changed. Alphabetical is arbitrary and
    stable, which is the whole requirement.

    **No `_within` here, deliberately, so this answers about a file the serving
    lookup may refuse**: a cover that is a symlink out of the directory is found
    by this and not served by `_to_serve`, which shows up as a `cover_url` that
    404s. It is refused where it is read back and not where it is looked up
    because nothing this app writes creates one, and an operator who placed one
    by hand had write access to the data volume already. `files()` skips the
    check for the same reason and with one more consequence.
    """
    for extension in sorted(ALLOWED_IMAGE_EXTENSIONS):
        candidate = COVERS_DIR / f"{base}.{extension}"
        if candidate.is_file():
            return candidate
    return None


def _to_serve(base: str, extension: str) -> Path | None:
    """The file a request for `base.extension` is answered with, or None.

    One answer to the four questions a route would otherwise ask itself, because
    a route answers all four the same way: 404. A 403 would confirm the id
    exists.
    """
    normalised = extension.lower()
    if normalised not in ALLOWED_IMAGE_EXTENSIONS:
        return None
    path = COVERS_DIR / f"{base}.{normalised}"
    if not _within(path) or not path.is_file():
        return None
    return path


# ── Reading ───────────────────────────────────────────────────────────────────


def path_of(instance_id: int) -> Path | None:
    """The cover file this app holds for an instance, in whatever format, or None."""
    return _first_on_disk(str(instance_id))


def login_background_path() -> Path | None:
    """The login background on disk, in whatever format, or None."""
    return _first_on_disk(LOGIN_BG_BASE)


def cover_to_serve(instance_id: int, extension: str) -> Path | None:
    """The file to answer this instance's cover request with, or None."""
    return _to_serve(str(instance_id), extension)


def login_background_to_serve(extension: str) -> Path | None:
    """The file to answer a login background request with, or None."""
    return _to_serve(LOGIN_BG_BASE, extension)


def image_slot_to_serve(image_id: int, extension: str) -> Path | None:
    """The file of one further image of a book, by its row's id, or None.

    The route that calls this has already resolved the book through the read
    rule and the row through that book, so this answers only where the file is.
    """
    return _to_serve(_slot_base(image_id), extension)


def instance_ids() -> set[int]:
    """Every instance id with a cover file behind it.

    One directory read rather than a `stat` per book, because the caller is the
    backfill and it asks about the whole library at once. On the deployment's NFS
    mount the difference between one readdir and three thousand stats is the
    difference between a click and a timeout.

    A name that is not `<int>.<ext>` is skipped, which is what keeps
    `login_bg.png` out of it.
    """
    if not COVERS_DIR.is_dir():
        return set()

    found: set[int] = set()
    for entry in COVERS_DIR.iterdir():
        if not entry.is_file() or not _is_cover(entry):
            continue
        # `isascii()` beside `isdigit()`, so a filename of non ASCII digits
        # cannot raise out of the `int()` and take the whole orphan sweep with
        # it. See `isbn.is_valid_isbn13`.
        if entry.stem.isascii() and entry.stem.isdigit():
            found.add(int(entry.stem))
    return found


def files() -> list[Path]:
    """Every cover file in the directory, the login background included.

    Sorted, so an archive written from it lists its entries the same way twice.
    `is_file()` as well as the suffix, so a directory somebody named `1.jpg`
    cannot be read as a cover or counted as one.

    No `_within`, as in `_first_on_disk`, and here the consequence is that
    `backup.build_archive` reads through a link out of the directory into the
    archive an admin downloads. Unchanged by this module existing: the walk it
    replaced did not check either.
    """
    if not COVERS_DIR.is_dir():
        return []
    return sorted(path for path in COVERS_DIR.iterdir() if path.is_file() and _is_cover(path))


#: How long a measure of the bytes the cover files take stands (`bytes_used`).
BYTES_MEASURED_FOR: Final = timedelta(minutes=10)

#: The last measure, as when it was taken and what it read. Per process.
_measured: dict[str, tuple[datetime, int]] = {}


def bytes_used(now: datetime) -> int:
    """What the cover files take, as measured within `BYTES_MEASURED_FOR` before `now`.

    **One stat per file**, the cost `instance_ids` reads the directory once to
    avoid, so the statistics' storage figure (SYS1) measures at most once in
    that span per process rather than on every tab open. A file written since
    shows at the next measure; a clock that moved back measures again.
    """
    taken = _measured.get("covers")
    if taken is None or not timedelta(0) <= now - taken[0] < BYTES_MEASURED_FOR:
        taken = (now, _bytes_on_disk())
        _measured["covers"] = taken
    return taken[1]


def _bytes_on_disk() -> int:
    # `scandir` rather than `files()`: its `is_file` reads the directory entry
    # without a stat, so each file costs the one stat its size needs.
    try:
        with os.scandir(COVERS_DIR) as entries:
            return sum(
                entry.stat().st_size for entry in entries if entry.is_file() and _is_cover(Path(entry.name))
            )
    except FileNotFoundError:
        return 0


# ── Writing ───────────────────────────────────────────────────────────────────


def write(instance_id: int, data: bytes) -> Path:
    """Store `data` as this instance's cover, touching no other format of it.

    The caller's row naming the new file has not committed yet, so the caller
    hands the file to `settle`, which sweeps the other formats once it does.
    Swept before the commit, a replace in another format deletes the old file,
    and a commit that then fails leaves the row naming it.

    Raises `NotAnImage` if the bytes are not one this app serves, and `OSError` if
    the write fails. The caller decides which of those is a 400, which is a
    counted failure and which is a 500.
    """
    return write_image(COVERS_DIR, str(instance_id), _identify(data), data)


def write_over(db: Session, instance_id: int, data: bytes) -> Path:
    """`write`, and the bytes the name held put back if `db` never commits.

    For a swap, which promises that the cover it replaces is kept as a further
    image. That image's row and file go with the same rollback, and `settle`
    leaves a same format write's new bytes under the surviving row, which an
    upload accepts because the member asked to replace. Without this a failed
    swap commit showed the chosen image twice and kept the old cover nowhere.

    What it lets through: a process killed between the write and the commit
    runs no rollback, so the shelf keeps the new bytes, and the further image
    the old cover was copied to stays on disk with no row naming it, which an
    operator can find and nothing else will.
    """
    destination = COVERS_DIR / f"{instance_id}.{_identify(data)}"
    try:
        previous: bytes | None = destination.read_bytes()
    except FileNotFoundError:
        previous = None
    written = write(instance_id, data)
    if previous is not None:
        on_rollback(db, partial(_put_back, written, _identity(written), previous))
    return written


def _put_back(path: Path, written: tuple[int, int], previous: bytes) -> None:
    """Write `previous` over `path` if it is still the file `write_over` made.

    By `_identity` and not by name, for `_discard`'s reason: a later write
    under the name may be one a committed row stands on. A file already gone
    is left gone, since what took it was not this request.
    """
    try:
        if _identity(path) != written:
            return
    except FileNotFoundError:
        return
    write_image(COVERS_DIR, path.stem, path.suffix.lstrip("."), previous)


def sweep(instance_id: int, kept: Path) -> None:
    """Remove this instance's cover in every format but the file `write` returned."""
    sweep_other_formats(COVERS_DIR, str(instance_id), kept)


def on_disk(instance_id: int) -> frozenset[Path]:
    """Every file stored for this instance now, in any format. `settle` reads it back."""
    return frozenset(
        candidate
        for extension in ALLOWED_IMAGE_EXTENSIONS
        if (candidate := COVERS_DIR / f"{instance_id}.{extension}").is_file()
    )


def settle(db: Session, instance_id: int, extension: str, before: frozenset[Path]) -> None:
    """Tie this instance's file in `extension`, just written, to `db`'s transaction.

    Committed, the file is the instance's only cover and every other format goes.
    Ended any other way, the file goes **if it was not in `before`**, which is
    `on_disk` taken before the write. Each half is what makes the other safe:

    * **The sweep waits for the commit**, because a JPEG swept as a PNG lands
      and a commit that then fails leaves the row naming the JPEG.
    * **The new name goes on a rollback**, because `path_of` reads the disk in
      sorted order: a PNG to JPEG upload whose commit failed left `N.jpg`
      beside the `N.png` the row names, and a copy or a merge then took the
      image whose upload failed.
    * **A name that was already there stays**, because that is a same format
      replace and the file is the one the surviving row names: removing it
      would leave the instance with no cover at all. The rollback cannot restore
      its old bytes, so that member sees the new image under the old row,
      which is one of the two covers rather than neither.

    What it lets through: a process killed between the write and the commit
    runs neither half, so the new file stays beside the old one. Two requests
    writing one instance's cover at once are let through too. In two formats, each
    commit's sweep can take the other's file. In one format, a write landing
    between `before` and this request's own write is replaced by it and then,
    on a rollback, discarded.

    The file the rollback may discard is the one the name holds when this
    runs, not the one the write renamed into place. Most callers settle in the
    same thread straight after the write. The cover backfill settles only once
    its wave of downloads is read, up to a download's time budget later, so a same format write by
    another request in that gap is taken as the backfill's own, and a backfill
    that then rolls back discards it. A file already gone when this runs
    queues no discard, since nothing of this request's is left, but its sweep
    still runs on the commit: the row then names a format no file holds, and
    its items are backfill candidates again.
    """
    kept = COVERS_DIR / f"{instance_id}.{extension}"
    on_commit(db, partial(sweep, instance_id, kept))
    if kept not in before:
        try:
            written = _identity(kept)
        except FileNotFoundError:
            # Another request's sweep or a purge took it since the write. A
            # raise here answers the backfill with a 500 and strands the files
            # its unsettled books wrote.
            return
        on_rollback(db, partial(_discard, kept, written))


def _identity(path: Path) -> tuple[int, int]:
    """The inode and its change time. The inode alone is not enough on NFS
    over ZFS, where a freed inode number can be handed to a later file with no
    generation to tell them apart; a rename or a new file stamps the change
    time."""
    stat = path.stat()
    return stat.st_ino, stat.st_ctime_ns


def _discard(path: Path, written: tuple[int, int]) -> None:
    """Unlink `path` if it is still the file `settle` saw, by `_identity`.

    **Not by name**, because a second request writing the same name since then
    may have committed a row naming it, and the unlink would leave that row with
    no file. `write_image` promotes every write with a rename, so a later write
    is a different file. A write landing between the `stat` and the unlink is
    let through.
    """
    try:
        if _identity(path) == written:
            path.unlink()
    except FileNotFoundError:
        pass


# ── Further images of a book ──────────────────────────────────────────────────
#
# An instance's shelf cover is `<instance id>.<ext>`; every further image of an item is
# `image_<row id>.<ext>`, named by its `models.CoverImage` row and not by the
# book. A merge then carries a row to the survivor without moving a file, and
# `instance_ids` never counts one, since its stem is not an integer. `files` lists
# them, so a backup carries them and a restore writes them back by name.

#: The prefix of a further image's base name. Not an integer, which is what
#: keeps these out of `instance_ids` and out of `remove`.
IMAGE_SLOT_PREFIX: Final = "image_"


def _slot_base(image_id: int) -> str:
    return f"{IMAGE_SLOT_PREFIX}{image_id}"


def extension_of(data: bytes) -> str:
    """The extension these bytes would be stored under. Raises `NotAnImage`.

    For a caller that has to record the extension on a row before the file can
    be named after that row's id.
    """
    return _identify(data)


def write_image_slot(image_id: int, data: bytes) -> Path:
    """Store `data` as the further image whose row has this id.

    Sniffed like every other write here, so a slot holds only a format this app
    serves. **No sweep and no `settle`**: the id is new, so there is no other
    format of this name to sweep, and the caller discards the file by name if
    its row never commits (`remove_image_slot`). Raises `NotAnImage` and
    `OSError` as `write` does.
    """
    return write_image(COVERS_DIR, _slot_base(image_id), _identify(data), data)


def image_slot_bytes(image_id: int, extension: str) -> bytes | None:
    """The stored bytes of one further image, or None if no file holds them."""
    path = _to_serve(_slot_base(image_id), extension)
    return None if path is None else path.read_bytes()


def cover_bytes(instance_id: int) -> bytes | None:
    """The stored bytes of an instance's shelf cover, or None if it has no file."""
    path = path_of(instance_id)
    return None if path is None else path.read_bytes()


def remove_image_slot(image_id: int) -> None:
    """Delete one further image's file, in every format. Missing is fine.

    By name, which is safe here where it is not for a shelf cover. Run after a
    delete commits, the id is spent for good (`models.CoverImage` says why).
    Run on a rollback, the file is this request's own: SQLite may issue that
    uncommitted id again, but only to a request that starts after this one
    discarded it.
    """
    for extension in ALLOWED_IMAGE_EXTENSIONS:
        (COVERS_DIR / f"{_slot_base(image_id)}.{extension}").unlink(missing_ok=True)


# ── The welcome screen's images ──────────────────────────────────────────────
#
# `welcome_<token>.webp`, the token random and spent once, so the bytes at one
# URL never change and a browser may keep them for good. No row names one: the
# list naming them is a settings row (`welcome.py`), and a file no entry names
# is swept there. Not an integer stem, so `instance_ids` and `remove` never see
# one; `files` lists them, so a backup carries them and a restore writes them
# back by name.

#: The prefix of a welcome image's base name.
WELCOME_PREFIX: Final = "welcome_"

#: The one format a welcome image is stored in: `uploads.normalise_image`'s.
WELCOME_EXTENSION: Final = "webp"

_WELCOME_TOKEN: Final = re.compile(WELCOME_NAME_PATTERN)


def _welcome_base(token: str) -> str | None:
    """The base name of this token's file, or None for a string that is not one.

    `fullmatch`, so a token cannot carry a separator or a dot into a name.
    """
    return f"{WELCOME_PREFIX}{token}" if _WELCOME_TOKEN.fullmatch(token) else None


def write_welcome_image(data: bytes) -> str:
    """Store `data` under a new token, and answer the token.

    **WebP only**, so only bytes `uploads.normalise_image` encoded land here
    from an upload; anything else raises `NotAnImage`. No sweep: the token is
    new, so no other file has this name. Raises `OSError` if the write fails.
    """
    if _identify(data) != WELCOME_EXTENSION:
        raise NotAnImage("A welcome image is stored as WebP")
    token = secrets.token_hex(8)
    write_image(COVERS_DIR, f"{WELCOME_PREFIX}{token}", WELCOME_EXTENSION, data)
    return token


def welcome_image_to_serve(token: str) -> Path | None:
    """The file of this welcome image, or None. Whether it may be served is the
    list's to say (`welcome.is_listed`), not this directory's."""
    base = _welcome_base(token)
    return None if base is None else _to_serve(base, WELCOME_EXTENSION)


def welcome_tokens() -> dict[str, float]:
    """Every welcome image on disk, by token, with the time it was last written."""
    if not COVERS_DIR.is_dir():
        return {}
    found: dict[str, float] = {}
    for entry in COVERS_DIR.iterdir():
        token = entry.stem.removeprefix(WELCOME_PREFIX)
        if entry.is_file() and entry.suffix == f".{WELCOME_EXTENSION}" and _welcome_base(token) == entry.stem:
            found[token] = entry.stat().st_mtime
    return found


def remove_welcome_image(token: str) -> None:
    """Delete this welcome image's file. Missing, or not a token, is fine."""
    base = _welcome_base(token)
    if base is not None:
        (COVERS_DIR / f"{base}.{WELCOME_EXTENSION}").unlink(missing_ok=True)


def save_login_background(data: bytes) -> Path:
    """Store `data` as the login background, replacing any other format of it."""
    return replace_image(COVERS_DIR, LOGIN_BG_BASE, _identify(data), data)


def restore(name: str, data: bytes) -> Path:
    """Write one cover out of an archive, under the name the archive gave it.

    **Does not sweep, and that is the whole reason it has no `settle`.** The sweep
    exists so an upload replacing an instance's JPEG with a PNG does not leave two
    files whose lookup order decides which is used. `backup.restore` empties this
    directory before it writes, so the only file a sweep could reach here is a
    sibling the same archive just wrote. An archive holding both `1.jpg` and
    `1.png` describes a library that held both, and `routers/covers.get_cover`
    answers from the extension in the row's `cover_url`, so deleting the loser is
    deleting the cover a row names, silently, with the restore's count still
    reporting it. Reproducing the directory the archive describes is the
    restore's job; correcting a library that holds two is not.

    **The name's extension is kept, and the sniff is a gate rather than the
    name.** A legacy archive may hold a PNG called `1.jpg`, which displays, since
    an `<img>` decodes by magic number. Renaming it to match the bytes would
    leave the row's `cover_url` naming a file that no longer exists, which is the
    same cover lost by a different route. What the sniff refuses is an entry that
    is not an image at all.

    **Lowercased**, because the cover route builds its path from a lowercased
    extension, so on a case sensitive filesystem `1.JPG` restores to a name
    nothing could ever serve. The **stem** is left alone: a cover's is its instance id and
    the login background's is one fixed constant, so nothing legitimate needs
    folding, and folding it would merge two entries an archive spelled apart.

    Raises `ValueError` for a name that is not a bare `<stem>.<ext>` this app
    serves or one whose destination resolves outside the covers directory, each
    with its own message so a test can tell the two arms apart, `NotAnImage`
    for bytes that are not one, and `OSError` if the write fails.
    `backup.restore` declines the entry on any of the three rather than failing
    a restore whose rows are already committed.
    """
    stored = Path(name)
    extension = stored.suffix.lstrip(".").lower()
    # The NUL is refused here because no path holding one resolves: left to
    # the containment arm below, it was refused only because `_within` swallows
    # the resolve error, and under a message saying it resolved elsewhere.
    if stored.name != name or not stored.stem or "\x00" in name or extension not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValueError(f"Not a cover filename: {name!r}")
    _identify(data)
    destination = COVERS_DIR / f"{stored.stem}.{extension}"
    if not _within(destination):
        raise ValueError(f"{name!r} resolves outside the covers directory")
    return write_image(COVERS_DIR, stored.stem, extension, data)


def remove(instance_id: int) -> None:
    """Delete every stored cover of an instance. Called when the instance goes for good.

    A file is not deleted by deleting a row, so this is the cost of holding
    covers on disk rather than in the database. A cover whose instance no longer
    exists is dead bytes no query will ever find, and worse than that wherever
    an id can be issued again: an id freed before revision 0850786d1753, or on
    a database downgraded below it, could go to the next row on SQLite, which
    would inherit somebody else's cover.
    """
    for extension in ALLOWED_IMAGE_EXTENSIONS:
        (COVERS_DIR / f"{instance_id}.{extension}").unlink(missing_ok=True)


def clear() -> None:
    """Empty the directory of covers, creating it if it is not there.

    Only a restore does this, so that it leaves the directory describing the
    library that was restored rather than that library plus whatever the previous
    one had. Files are the one thing a row does not carry with it.
    """
    COVERS_DIR.mkdir(parents=True, exist_ok=True)
    for existing in files():
        existing.unlink()
