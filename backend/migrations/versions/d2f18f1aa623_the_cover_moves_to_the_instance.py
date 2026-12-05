"""The shelf cover moves from the Book to its instance.

Revision ID: d2f18f1aa623
Revises: 6fb3d106f322
Create Date: 2026-11-26

`instances` gains `cover_url` and `books` loses it. A cover this app holds
was the file `<book id>.<ext>` and is now `<instance id>.<ext>`.

**Which cover an instance takes**, by the rule b02c2708987e took the
description by (owner, Q189), the cover being one more value: the items ranked
public before private, live before trashed, then oldest id; the winner's cover,
a gap filled only from an item of the winner's audience. A local URL whose
file is missing reads as no cover.

**Nothing is lost.** A losing remote URL is written into one private note on
its item, held by the item's adder or the lowest id admin (Q210), dropped only
with no admin. A losing local file is not named in a note, since the file is
removed below; it becomes a further image of its own item (`cover_images`,
behind that item's read rule), and the note says so. A losing file whose bytes
equal the winner's loses nothing: every copy duplicated its original's file.

**The two id spaces overlap from here.** After b02c2708987e a copy takes a
Book id and no instance id, so instance 102 can exist beside Book 102 of
another instance, and `102.jpg` is then one item's source and another
instance's target. So the files move last, through a staging directory: every
source copied out first, then every integer named file removed, then each
staged file put in place. After this revision no file is keyed by a Book id.

**A browser holds a week of `/covers/<n>.<ext>`** (`routers/covers`), and the
URL still names the copy (owner, Q225): only the file is renamed, so a URL issued
before this revision names the copy it named. A losing copy now shows its
instance's cover at the same path, so every local URL written here carries `?v=`
and the first eight hex digits of the file's SHA256.

**Rules frozen here, never imported from the application**, for the reason
b02c2708987e gives: `backup.py` restores an archive taken before this revision
through `move_cover` below. The one name read from the application is
`config.COVERS_DIR`, a path rather than a rule, read at call time.

Downgrade puts each instance's cover onto every item of it, a held file copied
to `<item id>.<ext>` through the same staging, and drops the column. The
notes and further images written by the upgrade stay.
"""

import hashlib
import shutil
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

import sqlalchemy as sa
from alembic import op

revision: str = "d2f18f1aa623"
down_revision: str | Sequence[str] | None = "6fb3d106f322"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: What `move_cover` places on an instance, read by `backup.py` as the column a
#: book row taken before this revision gives up.
MOVED: Final = ("cover_url",)

#: Where a held cover is served, and the formats one is stored in, as they
#: stood here.
_LOCAL: Final = "/covers/"
_EXTENSIONS: Final = frozenset({"jpeg", "jpg", "png", "webp"})
#: A further image's file is this prefix and its row's id.
_IMAGE: Final = "image_"
_STAGING: Final = "staging-d2f18f1aa623"

_NOTE_HEAD: Final = (
    "When the copies of this book came to share one cover, this copy's own differed, and read:"
)
_KEPT_AS_AN_IMAGE: Final = "Cover: an uploaded image, kept among this copy's further images"

_BOOKS: Final = sa.table(
    "books",
    *(
        sa.column(name)
        for name in ("id", "instance_id", "is_private", "deleted_at", "added_by_user_id", "cover_url")
    ),
)
_INSTANCES: Final = sa.table("instances", sa.column("id"), sa.column("cover_url"))
_IMAGES: Final = sa.table("cover_images", sa.column("id"), sa.column("book_id"), sa.column("extension"))
_NOTES: Final = sa.table(
    "notes", sa.column("book_id"), sa.column("user_id"), sa.column("content"), sa.column("is_private")
)

#: A book row as `move_cover` reads it: `id`, `instance_id`, `is_private`,
#: `deleted_at`, `added_by_user_id` and `cover_url`. A key it lacks reads as null.
_Row = Mapping[Any, Any]

#: What `move_cover` gives: each instance's cover, the further images, the notes.
Moved = tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]


def _rank(row: _Row) -> tuple[bool, bool, int]:
    """Public before private, live before trashed, then oldest id."""
    return (bool(row.get("is_private")), row.get("deleted_at") is not None, row["id"])


def _held_name(url: str) -> str:
    """The file name a local URL names, without its version."""
    return url[len(_LOCAL) :].partition("?")[0]


def _extension(name: str) -> str:
    return name.rpartition(".")[2].lower()


def _value(row: _Row, held: Mapping[str, str]) -> tuple[str | None, str | None]:
    """The row's cover and the held file it names; a local URL with no file is none.

    **Only the row's own file counts**, `<its id>.<ext>`. A local URL naming
    another Book's file was a member's choice, served under that Book's read
    rule before this revision; taken here, its bytes would reach this row's
    instance or images, behind this row's read rule instead.
    """
    url = row.get("cover_url")
    if url is None or not url.startswith(_LOCAL):
        return url, None
    name = _held_name(url)
    own = name.partition(".")[0] == str(row["id"])
    return (url, name) if own and name in held else (None, None)


def _versioned(base: int, name: str, held: Mapping[str, str]) -> str:
    """The URL of `name`'s bytes stored as `<base>.<ext>`, versioned by their digest."""
    return f"{_LOCAL}{base}.{_extension(name)}?v={held[name][:8]}"


def _lost(
    value: str, name: str | None, chosen: tuple[str | None, str | None], held: Mapping[str, str]
) -> str | None:
    """The note line for a losing cover, or None where the instance carries it."""
    url, file = chosen
    if name is None:
        return None if value == url else f"Cover: {value}"
    if file is not None and held[name] == held[file]:
        return None
    return _KEPT_AS_AN_IMAGE


def _winner(ranked: list[_Row], held: Mapping[str, str]) -> _Row | None:
    """The first ranked row of the top row's audience that has a cover."""
    private = bool(ranked[0].get("is_private"))
    audience = [row for row in ranked if bool(row.get("is_private")) == private]
    return next((row for row in audience if _value(row, held)[0] is not None), None)


def _losses(
    ranked: list[_Row],
    winner: _Row | None,
    chosen: tuple[str | None, str | None],
    held: Mapping[str, str],
    keeper: int | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The further images and notes the losing rows of one instance leave."""
    images: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    for row in ranked:
        value, name = _value(row, held)
        line = None if row is winner or value is None else _lost(value, name, chosen, held)
        if line is None:
            continue
        if name is not None:
            images.append({"book_id": row["id"], "extension": _extension(name), "file": name})
        adder = row.get("added_by_user_id")
        holder = adder if adder is not None else keeper
        if holder is not None:
            notes.append(
                {
                    "book_id": row["id"],
                    "user_id": holder,
                    "content": f"{_NOTE_HEAD}\n{line}",
                    "is_private": True,
                }
            )
    return images, notes


def _one_instance(
    instance_id: Any, rows: list[_Row], held: Mapping[str, str], keeper: int | None
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    ranked = sorted(rows, key=_rank)
    winner = _winner(ranked, held)
    chosen = _value(winner, held) if winner is not None else (None, None)
    url, file = chosen
    versioned = url if file is None else _versioned(instance_id, file, held)
    images, notes = _losses(ranked, winner, chosen, held, keeper)
    return {"id": instance_id, "cover_url": versioned, "file": file}, images, notes


def move_cover(books: Iterable[_Row], held: Mapping[str, str], keeper: int | None) -> Moved:
    """The upgrade's whole rule, rows in and rows out, with no database.

    `held` maps each held file's name, `<book id>.<ext>`, to a digest of its
    bytes; a local URL naming no key of it reads as no cover. `keeper` is the
    lowest id admin, who holds the note of an item with no adder; None drops
    such a note. Returns one row per instance, `id`, `cover_url` and `file`,
    the held name its cover is copied from or None; one row per further image,
    `book_id`, `extension` and its source `file`; and the notes.
    """
    instances: dict[Any, list[_Row]] = {}
    for row in books:
        instances.setdefault(row["instance_id"], []).append(row)
    covers: list[dict[str, Any]] = []
    images: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    for instance_id, rows in instances.items():
        cover, kept, written = _one_instance(instance_id, rows, held, keeper)
        covers.append(cover)
        images.extend(kept)
        notes.extend(written)
    return covers, images, notes


def _covers_dir() -> Path:
    """`config.COVERS_DIR`, read when the revision runs rather than when it is imported."""
    # Read at call time, so a test's patch of the path applies.
    import config

    return Path(config.COVERS_DIR)


def _is_named_by_an_id(path: Path) -> bool:
    """Whether the path is a file named `<integer>.<ext>`, with a cover's extension."""
    return (
        path.is_file()
        and path.stem.isascii()
        and path.stem.isdigit()
        and path.suffix[1:].lower() in _EXTENSIONS
    )


def _named_by_an_id(directory: Path) -> list[Path]:
    """Each file named `<integer>.<ext>` in the directory."""
    if not directory.is_dir():
        return []
    return [path for path in directory.iterdir() if _is_named_by_an_id(path)]


def _held(directory: Path) -> dict[str, str]:
    """Each file named `<integer>.<ext>` in the directory, with its digest."""
    return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in _named_by_an_id(directory)}


def _place(directory: Path, moves: list[tuple[str, str]]) -> None:
    """Copy each `(source, target)` name out, remove every integer named file, put each in place.

    Staged, because a target can be another move's source: a copy straight to
    `102.jpg` would overwrite Book 102's file before it is read.

    **The staging directory is emptied first and removed whole at the end.** A
    staging directory left by an attempt that failed while copying holds only
    copies whose sources are still in place, the copy being the one step that
    can run out of disk; reused, its leftovers made the final removal fail after
    every file was placed, with the schema rolled back. An attempt that died
    between its first removal and its last rename, a window of renames only, is
    not recovered.

    **A rerun after a later failure is `env.py`'s**: each revision commits on
    its own (`transaction_per_migration`), so nothing after this one can roll
    the schema back under files already renamed.
    """
    if not directory.is_dir():
        return
    staging = directory / _STAGING
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir()
    for source, target in moves:
        shutil.copyfile(directory / source, staging / target)
    for path in _named_by_an_id(directory):
        path.unlink()
    for _source, target in moves:
        (staging / target).replace(directory / target)
    shutil.rmtree(staging)


def _backfill(bind: sa.engine.Connection, directory: Path) -> list[tuple[str, str]]:
    """Write each instance's cover, the further images and the notes; the file moves."""
    books = bind.execute(sa.select(*_BOOKS.c).order_by(_BOOKS.c.id)).mappings().all()
    keeper = bind.execute(sa.text("SELECT min(id) FROM users WHERE is_admin")).scalar()
    covers, images, notes = move_cover(books, _held(directory), keeper)
    written = [{"to": row["id"], "url": row["cover_url"]} for row in covers if row["cover_url"] is not None]
    if written:
        update = _INSTANCES.update().where(_INSTANCES.c.id == sa.bindparam("to"))
        bind.execute(update.values(cover_url=sa.bindparam("url")), written)
    moves = [(row["file"], f"{row['id']}.{_extension(row['file'])}") for row in covers if row["file"]]
    for image in images:
        insert = _IMAGES.insert().values(book_id=image["book_id"], extension=image["extension"])
        image_id = bind.execute(insert.returning(_IMAGES.c.id)).scalar_one()
        moves.append((image["file"], f"{_IMAGE}{image_id}.{image['extension']}"))
    if notes:
        bind.execute(_NOTES.insert(), notes)
    return moves


def upgrade() -> None:
    bind = op.get_bind()
    directory = _covers_dir()
    op.add_column("instances", sa.Column("cover_url", sa.String(500), nullable=True))
    moves = _backfill(bind, directory)
    # Rebuilt on SQLite, so the keyword is passed: reflection cannot see it,
    # and a rebuild without it reuses deleted Book ids.
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("cover_url")
    # Last, so a refused statement above leaves every file where it was.
    _place(directory, moves)


def downgrade() -> None:
    bind = op.get_bind()
    directory = _covers_dir()
    with op.batch_alter_table("books", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("cover_url", sa.String(500), nullable=True))
    held = _held(directory)
    covers = dict(bind.execute(sa.select(_INSTANCES.c.id, _INSTANCES.c.cover_url)).all())
    written: list[dict[str, Any]] = []
    moves: list[tuple[str, str]] = []
    for book_id, instance_id in bind.execute(sa.select(_BOOKS.c.id, _BOOKS.c.instance_id)).all():
        url = covers.get(instance_id)
        if url is not None and url.startswith(_LOCAL):
            name = _held_name(url)
            if name not in held:
                continue
            moves.append((name, f"{book_id}.{_extension(name)}"))
            url = _versioned(book_id, name, held)
        if url is not None:
            written.append({"to": book_id, "url": url})
    if written:
        update = _BOOKS.update().where(_BOOKS.c.id == sa.bindparam("to"))
        bind.execute(update.values(cover_url=sa.bindparam("url")), written)
    # `instances` is an AUTOINCREMENT table too, for `models.Instance`'s reason.
    with op.batch_alter_table("instances", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("cover_url")
    _place(directory, moves)
