"""Validation for uploaded images, and the two ways bytes reach a file.

Both upload endpoints (book covers and the login background) previously trusted
the filename extension alone. A filename is caller-controlled, so that decided
nothing: anything at all could be stored as `12.png` and then served back from
this app's own origin.

What actually determines the format is the file's leading bytes, so that is
what is checked here. The extension is derived from the content, not from the
name the caller sent.

**This module knows what an image is and how to write one. It does not know
where covers live or what they are called**, which is `cover_store`, and every
writer below has exactly that one caller. The directory used to be addressed by
five modules and the choice between the two writers below made at each of them,
where a wrong choice was a one word edit; naming the importers that were allowed
to make it was weighed and refused, on the grounds that such a list fails when
the set grows without ever checking the thing it names, which is what reaches
the disk. A single door checks that instead: `cover_store` sniffs on the way
through, so "every file in that directory is one of these formats" is a property
of one module rather than of four call sites checked by hand.

**A name and its bytes need not agree, and a reader of this file needs to know
it.** `backup.restore` keeps the name the archive gave an entry, so a cover
restored from a legacy archive may be a PNG called `1.jpg`. It is kept rather
than renamed because an `<img>` decodes by magic number, so it displays.
`backup._cover_bytes` carries the reasoning.
"""

import io
import os
import threading
from pathlib import Path
from typing import Final

from fastapi import HTTPException, UploadFile, status
from PIL import Image, ImageOps

from config import ALLOWED_IMAGE_EXTENSIONS, MAX_UPLOAD_BYTES

# Leading bytes that identify each format we accept.
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"
# WebP is a RIFF container: "RIFF" <4-byte length> "WEBP".
_RIFF_MAGIC = b"RIFF"
_WEBP_TAG = b"WEBP"

#: How many leading bytes `sniff_image_extension` can possibly read.
#:
#: **Derived from the magic numbers above, never written as a number.** A
#: caller holding the whole file never needs this, and one reading from a
#: stream does, so that it can decide on a header instead of on a gigabyte:
#: `backup.restore` is that caller. A literal here goes stale the first time a
#: magic number gets longer, and the staleness is silent in the direction that
#: costs a cover: too small a window makes the stream caller decline a file the
#: upload path accepts.
#:
#: The WebP term is the only one that is not a length: RIFF puts its tag at
#: offset 8, so the reach is that offset plus the tag. An arm added below that
#: reads further has to be added to this max too, and
#: `tests/test_uploads.py::TestTheSniffWindow` is what says so out loud, by
#: sniffing every format the app accepts truncated to this width.
SNIFF_BYTES: Final = max(len(_PNG_MAGIC), len(_JPEG_MAGIC), 8 + len(_WEBP_TAG))


def sniff_image_extension(data: bytes) -> str | None:
    """Return the canonical extension for `data`, or None if unrecognised.

    JPEG is reported as "jpg" so a book has one predictable cover filename
    rather than two possible ones.
    """
    if data.startswith(_PNG_MAGIC):
        return "png"
    if data.startswith(_JPEG_MAGIC):
        return "jpg"
    if data.startswith(_RIFF_MAGIC) and data[8:12] == _WEBP_TAG:
        return "webp"
    return None


async def read_image_upload(file: UploadFile) -> bytes:
    """Read an upload, enforce the size cap, and refuse what is not an image.

    Returns the bytes. Raises 413 if the file is too large and 400 if it is not
    an image format we serve. **The bytes are handed on unnamed**: what an
    upload is stored as is `cover_store`'s, and this exists so that a caller's
    mistake is a 400 rather than the store's refusal arriving as a 500.
    """
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Image must be {MAX_UPLOAD_BYTES // (1024 * 1024)} MB or smaller",
        )
    if not data:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")

    if sniff_image_extension(data) is None:
        raise HTTPException(
            status_code=400,
            detail="File must be a JPEG, PNG or WebP image",
        )
    return data


def replace_image(directory: Path, base: str, extension: str, data: bytes) -> Path:
    """Write `data` as `base.extension`, replacing any other format of `base`.

    The callers used to unlink the existing file first and then write the new
    one. A failure in between (a full disk is the realistic one) left the book
    with no cover at all and a `cover_url` pointing at what had just been
    deleted, which is a worse outcome than the upload simply failing. The atomic
    write that fixed it is `write_image` below, and this is that plus the sweep.

    The leftovers in other formats are removed only once the write has
    succeeded, because two formats of the same base both existing means the
    lookup that resolves a cover by looking on disk, `cover_store._first_on_disk`,
    has two files to choose between.

    **Not for a restore.** `write_image` says why. Which of the two applies is
    `cover_store`'s to decide and it decides it by the argument it was handed,
    so this is not a choice a new call site makes.
    """
    destination = write_image(directory, base, extension, data)
    sweep_other_formats(directory, base, destination)
    return destination


def sweep_other_formats(directory: Path, base: str, kept: Path) -> None:
    """Remove every format of `base` but `kept`: `replace_image`'s second half.

    Its own function for a caller whose row naming `kept` has not committed
    yet. The sweep is a removal no rollback restores, so that caller runs it
    once the commit has settled which file the row names.
    """
    for other in ALLOWED_IMAGE_EXTENSIONS:
        stale = directory / f"{base}.{other}"
        if stale != kept:
            stale.unlink(missing_ok=True)


def write_image(directory: Path, base: str, extension: str, data: bytes) -> Path:
    """Write `data` as `base.extension`, atomically, touching nothing else.

    `replace_image` without the sweep, for a caller that must not sweep now or
    at all. **A restore must not sweep**: `cover_store.restore` carries that
    reasoning. `cover_store.write` sweeps once the row commits, and a further
    image's slot and a cover a rollback puts back have no other format to
    sweep. Each caller in `cover_store` says which.

    **Two files of a base is a stable state, not a coin flip**, which is what
    makes leaving them the safe answer rather than the lazy one: the two lookups
    that resolve on disk, `cover_store.path_of` and
    `cover_store.login_background_path`, are the same ordered function, so the
    pair resolves the same way in every process.
    """
    destination = directory / f"{base}.{extension}"
    # A leading dot so a leftover is recognisable, and the pid **and thread id**
    # so two writes of the same book cannot land on the same temporary name.
    #
    # The pid alone was enough while the only concurrency here was separate
    # processes. It is not any more: the cover backfill fans out across a
    # ThreadPoolExecutor **inside one process**, so two overlapping requests for
    # the same book id built an identical temp path. Two members repairing a
    # shared book does it, and so does one member inside their own rate limit.
    # Observed: both threads wrote `.9.31.tmp`, one `os.replace` won and the
    # other failed with ENOENT and was counted as a failed download.
    #
    # The failure that is not merely untidy: a body large enough to need more
    # than one write could be promoted half written, and `cover_store.instance_ids`
    # would then never revisit that book, because a file is there.
    temporary = directory / f".{base}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        temporary.write_bytes(data)
        os.replace(temporary, destination)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise
    return destination


#: The most pixels a welcome screen image may claim before it is decoded:
#: a 50 megapixel phone photo shrunk by the admin's browser comes in well under
#: it, and a decompression bomb, a small file whose header claims a vast image,
#: is refused on that header alone. **Not Pillow's global `MAX_IMAGE_PIXELS`**,
#: which the label sheets share in this process.
NORMALISED_PIXELS_MAX: Final = 40_000_000

#: The longest edge a stored welcome image keeps: a 4K screen's.
NORMALISED_EDGE_MAX: Final = 3840

#: The format plugins `normalise_image` may open the bytes with: the sniff's
#: three, whatever the bytes claim. **It does not keep Pillow's TIFF directory
#: reader away**: applying the EXIF orientation parses the upload's EXIF block
#: with it.
_DECODABLE: Final = ("JPEG", "PNG", "WEBP")

#: One decode at a time in this process. A decoded image at
#: `NORMALISED_PIXELS_MAX` is 160 MB, the thread pool runs dozens of requests
#: at once, and the room check before a decode is per request, so without this
#: a batch of uploads decodes all of its images together, beside the label
#: sheets.
_ONE_DECODE_AT_A_TIME: Final = threading.BoundedSemaphore(1)


def normalise_image(data: bytes) -> bytes:
    """The pixels of `data` encoded again as WebP, and nothing else of it.

    **The stored file is the server's own encoding**: no EXIF, so no GPS and no
    camera serial, no ICC profile, no XMP, no comment and no trailer after the
    image, since none of them is passed to the encoder. EXIF orientation is
    applied to the pixels first, so a portrait photo stays upright. An animated
    image keeps its first frame. The longest edge is cut to
    `NORMALISED_EDGE_MAX`, and transparency is kept.

    Raises 400 for bytes Pillow cannot decode as one of `_DECODABLE` and for a
    header claiming more than `NORMALISED_PIXELS_MAX` pixels, which is checked
    before a pixel is decoded. CPU bound for up to a second, and a call waits
    while another decodes, so an async route runs it in the thread pool.
    """
    with _ONE_DECODE_AT_A_TIME:
        return _normalise(data)


def _normalise(data: bytes) -> bytes:
    try:
        with Image.open(io.BytesIO(data), formats=_DECODABLE) as opened:
            width, height = opened.size
            if width * height > NORMALISED_PIXELS_MAX:
                raise _refused(f"Image must be {NORMALISED_PIXELS_MAX // 1_000_000} megapixels or fewer")
            # A JPEG decodes at the smallest scale still covering the bound,
            # and the orientation is applied in place: a full size copy at each
            # step made one decode cost up to three times its pixels.
            opened.draft(None, (NORMALISED_EDGE_MAX, NORMALISED_EDGE_MAX))
            ImageOps.exif_transpose(opened, in_place=True)
            opened.load()
        mode = "RGBA" if opened.has_transparency_data else "RGB"
        kept = opened if opened.mode == mode else opened.convert(mode)
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        raise _refused("File must be a JPEG, PNG or WebP image") from error
    kept.thumbnail((NORMALISED_EDGE_MAX, NORMALISED_EDGE_MAX), Image.Resampling.LANCZOS)
    # Cleared as well as left unpassed: what the encoder writes is read from its
    # arguments alone today, and this keeps it so if a release reads `info` too.
    kept.info.clear()
    encoded = io.BytesIO()
    kept.save(encoded, format="WEBP", quality=82, method=4)
    return encoded.getvalue()


def _refused(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)
