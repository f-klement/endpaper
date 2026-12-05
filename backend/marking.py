"""The marks a lent file carries: the copy of an EPUB or a PDF a delivery
streams, with its loan's opaque mark written into it on the fly.

**Two marks, each carrying the loan's mark and nothing else** (owner, Q149): a
visible one, which tells the borrower the copy is traceable and is most of the
deterrent, and an invisible one in the file's metadata. Never a name, an email
or a member id: the mark is a random token only the `digital_loans` row ties to
a member. A file whose licence forbids adaptation takes the invisible mark
alone.

| Format | Visible | Invisible |
|---|---|---|
| EPUB | a colophon page, last in the reading order | a `<meta>` in the package document |
| PDF | a footer line on every page | the document information dictionary and the XMP packet |

**Streamed, and nothing touches the disk.** The marked archive is written into
`_Spool`, which holds only the entry being written and hands it on once that
entry is closed, so a delivery holds one entry in memory at a time. A PDF is
rewritten whole into memory, since its cross reference table needs every
object's offset, within the bounds beside `_MAX_PDF`. The store is only ever read.
"""

import io
import os
import re
import threading
import zipfile
import zlib
from collections import OrderedDict
from collections.abc import Buffer, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Final

from pypdf import PageObject, PdfReader, PdfWriter, apply_configuration
from pypdf.errors import DependencyError, PyPdfError
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    IndirectObject,
    NameObject,
    PdfObject,
    StreamObject,
    is_null_or_none,
)

#: The containers this module can mark.
MARKABLE_SUFFIXES: Final = frozenset({".epub", ".pdf"})

MEDIA_TYPE: Final = "application/epub+zip"
PDF_MEDIA_TYPE: Final = "application/pdf"

#: The package's name for what is added. Refused where the file already holds
#: either, rather than overwriting a page of the book.
_PAGE_ID: Final = "endpaper-loan-mark"
_PAGE_HREF: Final = f"{_PAGE_ID}.xhtml"

#: A copied entry is read and written this much at a time.
_CHUNK: Final = 64 * 1024

_CONTAINER: Final = "META-INF/container.xml"
_PACKAGE: Final = "application/oebps-package+xml"

#: The largest container or package document read. Both are a few kilobytes in
#: any book; the bound keeps a hostile entry from being inflated into memory.
_MAX_DOCUMENT: Final = 4 * 1024 * 1024

#: The largest entry copied, and the largest book, by the sizes the archive
#: declares, which `zipfile` holds every read to. **The spool holds an entry
#: whole until it closes**, so without the first a stored entry, or a small one
#: inflating to gigabytes, sits in memory per download; the second bounds the
#: work a whole copy costs.
_MAX_ENTRY: Final = 64 * 1024 * 1024
_MAX_BOOK: Final = 512 * 1024 * 1024

#: The two methods the container format allows an entry, and the only two
#: copied. **Checked before the download is counted**: an entry in a method
#: `zipfile` cannot read fails only once the stream reaches it, after the count.
_METHODS: Final = frozenset({zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})

#: What `zipfile` raises reading a damaged entry: a bad CRC or header, a
#: corrupt deflate stream, data ending early.
_DAMAGED: Final = (zipfile.BadZipFile, zlib.error, EOFError)

#: A `rootfile` element and the two attributes read from it. **Matched, never
#: parsed**: nothing here parses XML, so the house rule over the modules that do
#: (`tests/test_house_rules.py`) has nothing to hold of this one.
_ROOTFILE: Final = re.compile(r"<(?:[\w.-]+:)?rootfile\b([^>]*)>")
_ATTRIBUTE: Final = re.compile(r"""([\w:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""")


class Unmarkable(Exception):
    """A file this module cannot mark, so it is not lent."""


def markable(store_path: str) -> bool:
    """Whether a file of this name is a container this module marks."""
    return PurePosixPath(store_path).suffix.lower() in MARKABLE_SUFFIXES


def media_type(store_path: str) -> str:
    """What a marked file of this name is served as."""
    return PDF_MEDIA_TYPE if _is_pdf(store_path) else MEDIA_TYPE


def _is_pdf(name: str | Path) -> bool:
    return PurePosixPath(name).suffix.lower() == ".pdf"


@dataclass(frozen=True)
class _Plan:
    """What marking one EPUB writes: its package document, rewritten, and the page."""

    package_name: str
    package: bytes
    page_name: str | None
    page: bytes


def check(path: Path, mark: str, *, visible: bool) -> None:
    """`Unmarkable` where `stream` could not mark this file.

    Run before a loan is made and before a download is counted, so a file
    that cannot be marked is not lent and costs the borrower none of their
    downloads. **Never a whole rewrite**, since a borrower can ask for it on
    every request, as no download is counted until it passes: an EPUB's
    package is planned, a PDF's cross reference read (`_pdf`). So `stream` may
    still refuse a file this passed; a PDF it refused is then refused here.
    """
    if _is_pdf(path):
        _check_pdf(path, visible=visible)
        return
    with _opened(path) as archive:
        _plan(archive, mark, visible=visible)


def stream(path: Path, mark: str, *, visible: bool) -> Iterator[bytes]:
    """The file at `path` with both marks, `mark` in each, as chunks.

    `visible` False writes the invisible mark alone. Never an unmarked byte. A
    PDF is marked before this returns, so `Unmarkable` reaches the caller
    before its count is committed; an EPUB raises it from the first chunk on.
    """
    if _is_pdf(path):
        return _chunks(_marked_pdf(path, mark, visible=visible))
    return _epub_stream(path, mark, visible=visible)


def _epub_stream(path: Path, mark: str, *, visible: bool) -> Iterator[bytes]:
    """The EPUB at `path`, marked. The plan is made before any entry is copied.

    **A damaged entry past the package still fails only when the stream
    reaches it**, after `check` passed: catching that before the count would
    mean reading every entry twice.
    """
    with _opened(path) as source:
        plan = _plan(source, mark, visible=visible)
        spool = _Spool()
        with zipfile.ZipFile(spool, "w") as target:
            for entry in source.infolist():
                _copy(source, target, entry, plan)
                yield spool.take()
            if plan.page_name is not None:
                target.writestr(_info(plan.page_name, zipfile.ZIP_DEFLATED), plan.page)
        yield spool.take()


def _opened(path: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as error:
        raise Unmarkable from error


def _copy(source: zipfile.ZipFile, target: zipfile.ZipFile, entry: zipfile.ZipInfo, plan: _Plan) -> None:
    """One entry into the copy: the package as planned, every other entry as it was.

    **The mimetype entry keeps being stored, uncompressed**, as the container
    format requires of the first entry.
    """
    kind = zipfile.ZIP_STORED if entry.compress_type == zipfile.ZIP_STORED else zipfile.ZIP_DEFLATED
    info = _info(entry.filename, kind, entry.date_time)
    if entry.filename == plan.package_name:
        target.writestr(info, plan.package)
        return
    info.file_size = entry.file_size
    with source.open(entry) as reading, target.open(info, "w") as writing:
        while chunk := reading.read(_CHUNK):
            writing.write(chunk)


def _info(
    name: str, kind: int, when: tuple[int, int, int, int, int, int] = (1980, 1, 1, 0, 0, 0)
) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, when)
    info.compress_type = kind
    return info


def _plan(archive: zipfile.ZipFile, mark: str, *, visible: bool) -> _Plan:
    """The rewritten package and the page, or `Unmarkable`.

    Refused for an archive that is not an EPUB, one with an encrypted entry
    or an entry in a method the container format does not allow (neither could
    be copied), one past the size bounds, and a package this module cannot
    place the marks in exactly once. Every refusal by size or method is made
    from the directory alone, before any entry is read.
    """
    entries = archive.infolist()
    _refuse_by_directory(entries)
    if _first_bytes(archive, entries[0], len(MEDIA_TYPE) + 1) != MEDIA_TYPE.encode():
        raise Unmarkable
    package_name = _package_name(archive)
    folder = PurePosixPath(package_name).parent
    page_name = (folder / _PAGE_HREF).as_posix()
    if page_name in archive.namelist():
        raise Unmarkable
    package = _marked_package(_read_text(archive, package_name), mark, visible=visible)
    if not visible:
        return _Plan(package_name, package, None, b"")
    return _Plan(package_name, package, page_name, _page(mark))


def _refuse_by_directory(entries: list[zipfile.ZipInfo]) -> None:
    """`Unmarkable` for what the archive's directory alone rules out: no
    mimetype entry first, an encrypted entry or one in a method not copied,
    and the size bounds. No entry is read."""
    if not entries or entries[0].filename != "mimetype" or entries[0].file_size != len(MEDIA_TYPE):
        raise Unmarkable
    if any(entry.flag_bits & 0x1 or entry.compress_type not in _METHODS for entry in entries):
        raise Unmarkable
    sizes = [entry.file_size for entry in entries]
    if max(sizes) > _MAX_ENTRY or sum(sizes) > _MAX_BOOK:
        raise Unmarkable


def _read_text(archive: zipfile.ZipFile, name: str) -> str:
    try:
        if archive.getinfo(name).file_size > _MAX_DOCUMENT:
            raise Unmarkable
        return archive.read(name).decode("utf-8")
    except (KeyError, UnicodeDecodeError, *_DAMAGED) as error:
        raise Unmarkable from error


def _first_bytes(archive: zipfile.ZipFile, entry: zipfile.ZipInfo, size: int) -> bytes:
    """At most `size` bytes from the start of `entry`, read as a stream rather than whole."""
    try:
        with archive.open(entry) as reading:
            return reading.read(size)
    except _DAMAGED as error:
        raise Unmarkable from error


def _package_name(archive: zipfile.ZipFile) -> str:
    """Where the container says the package document is: its first package rootfile."""
    for found in _ROOTFILE.finditer(_read_text(archive, _CONTAINER)):
        attributes = {match[1]: match[2] or match[3] for match in _ATTRIBUTE.finditer(found[1])}
        if attributes.get("media-type") == _PACKAGE and attributes.get("full-path"):
            return attributes["full-path"]
    raise Unmarkable


def _closing(element: str) -> re.Pattern[str]:
    return re.compile(rf"</((?:[\w.-]+:)?){element}\s*>")


_METADATA: Final = _closing("metadata")
_MANIFEST: Final = _closing("manifest")
_SPINE: Final = _closing("spine")

#: The page's id already in the package, in either quote. A second item of that
#: id would make the package invalid.
_TAKEN_ID: Final = re.compile(rf"""\bid\s*=\s*(["']){_PAGE_ID}\1""")


def _marked_package(text: str, mark: str, *, visible: bool) -> bytes:
    """The package document with the invisible mark, and the page where `visible`.

    **Text inserted before each closing tag, never the document re-serialised**:
    ElementTree renames every namespace prefix on the way out, and a reading
    system that looks for `dc:` would lose the book's own metadata. Each tag
    must close exactly once; a self closing element placed there leaves a well
    formed document well formed.
    """
    if _TAKEN_ID.search(text):
        raise Unmarkable
    text = _before(_METADATA, text, lambda prefix: f'<{prefix}meta name="endpaper:loan" content="{mark}"/>')
    if visible:
        text = _before(
            _MANIFEST,
            text,
            lambda prefix: (
                f'<{prefix}item id="{_PAGE_ID}" href="{_PAGE_HREF}" media-type="application/xhtml+xml"/>'
            ),
        )
        text = _before(_SPINE, text, lambda prefix: f'<{prefix}itemref idref="{_PAGE_ID}"/>')
    return text.encode()


def _before(closing: re.Pattern[str], text: str, element: Callable[[str], str]) -> str:
    found = list(closing.finditer(text))
    if len(found) != 1:
        raise Unmarkable
    at = found[0]
    return f"{text[: at.start()]}{element(at.group(1))}{text[at.start() :]}"


def _page(mark: str) -> bytes:
    """The colophon: the mark, and why it is there. No personal data."""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Loan</title></head><body>'
        "<p>This copy was lent by the library.</p>"
        f"<p>Loan {mark}</p>"
        "<p>It carries this mark so that a shared copy can be traced to its loan.</p>"
        "</body></html>\n"
    ).encode()


#: What one PDF may hold before it is refused: its size on disk, read off the
#: open file before `pypdf` reads a byte; the entries of its cross reference,
#: bounded while an entry stream is read and counted after the read; the bytes
#: its object streams decode to, together; its pages; and the marked copy, held
#: whole in memory. **Each stream `pypdf` decodes is cut at
#: `_MAX_STREAM_DECODED`** (`_PYPDF_BOUNDS`), so one deflated stream of
#: kilobytes cannot inflate past it. What the parsed objects cost in memory is
#: not measured; these bound what they are parsed from. The copy may outgrow
#: the file, since the objects an object stream held are written one by one.
_MAX_PDF: Final = 64 * 1024 * 1024
_MAX_OBJECTS: Final = 500_000
_MAX_DECODED: Final = 2 * _MAX_PDF
_MAX_STREAM_DECODED: Final = 16 * 1024 * 1024
_MAX_PDF_WRITTEN: Final = 2 * _MAX_PDF
_MAX_PAGES: Final = 10_000

#: `pypdf`'s own limits, lowered to `_MAX_STREAM_DECODED` for each decoder while
#: a lent PDF is read. Applied to the reading context alone, never process wide.
_PYPDF_BOUNDS: Final = {
    **dict.fromkeys(
        (
            "zlib_maximum_output_length",
            "lzw_maximum_output_length",
            "run_length_maximum_output_length",
            "brotli_maximum_output_length",
            "jbig2_maximum_output_length",
            "array_based_stream_maximum_output_length",
        ),
        _MAX_STREAM_DECODED,
    ),
    "disable_legacy_handling": True,
}

#: What `pypdf` raises on a malformed file, beside its own errors: it reads
#: untrusted structure into Python values, so a wrong type, a missing key, a
#: cycle or a bad number surfaces as the builtin error. `RuntimeError` holds
#: `RecursionError` and the `NotImplementedError` of an encryption handler
#: `pypdf` does not implement; `DependencyError` is not a `PyPdfError`. Caught
#: here so a broken file is `Unmarkable`, a refusal, rather than a 500.
_BROKEN: Final = (
    PyPdfError,
    DependencyError,
    ValueError,
    LookupError,
    TypeError,
    AttributeError,
    ArithmeticError,
    RuntimeError,
    OSError,
    zlib.error,
)

#: What the catalogue may hold that would carry the book past its marks: an
#: XFA form, which a reader draws in place of the pages and their footer; and
#: attached files, sent on unmarked. Refused rather than dropped from the copy.
_UNMARKED_CONTENT: Final = (("/AcroForm", "/XFA"), ("/Names", "/EmbeddedFiles"), ("/Collection",), ("/AF",))

#: A file `_marked_pdf` refused, by its device, inode, size, modification time
#: and `visible`, so the same file is refused at
#: its next `check` rather than rewritten again: a download refused after the
#: count gives the count back, so without this every request would repeat the
#: rewrite for nothing counted. Oldest first, at most `_REMEMBERED`.
_REMEMBERED: Final = 256
_refused: Final[OrderedDict[tuple[int, ...], None]] = OrderedDict()
_refused_lock: Final = threading.Lock()

#: The names this module adds to a PDF: the font of the footer, and the
#: document information entry. Refused where a page's fonts already hold the
#: first, rather than replacing a font the page draws with.
_FONT: Final = "/EndpaperLoan"
_INFO_KEY: Final = "/EndpaperLoan"

#: The XMP property the mark is written as, and the packet written where the
#: file has none.
_XMP_NAMESPACE: Final = "urn:x-endpaper:loan/"
_RDF: Final = _closing("RDF")
_XMP_PACKET: Final = (
    '<?xpacket begin="﻿" id="W5M0MpCehiHzreSzNTczkc9d"?>'
    '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
    '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"></rdf:RDF>'
    "</x:xmpmeta>"
    '<?xpacket end="w"?>'
)


class _Reader(PdfReader):
    """`PdfReader`, reading an `/Encrypt` of null as absent, as the format reads
    any null value: a plaintext file written that way is not refused."""

    @property
    def is_encrypted(self) -> bool:
        return not is_null_or_none(self.trailer.get("/Encrypt"))


@contextmanager
def _pdf(path: Path, *, visible: bool) -> Iterator[tuple[PdfReader, tuple[int, ...]]]:
    """The PDF at `path` read, not yet decoded past its cross reference, and the
    key `_refused` knows it by; or `Unmarkable`.

    Refused past `_MAX_PDF` or `_MAX_OBJECTS`, encrypted (its pages cannot be
    stamped without its key, and a copy decrypted would not be the file the
    library holds), refused before (`_refused`), and whatever `pypdf` cannot
    read. **Read from the open file rather than loaded first**, under
    `_PYPDF_BOUNDS`, and sized off that file, so a file replaced after the
    size is read is not the one parsed.
    """
    try:
        with path.open("rb") as source, apply_configuration(None, **_PYPDF_BOUNDS):
            found = os.fstat(source.fileno())
            version = (found.st_dev, found.st_ino, found.st_size, found.st_mtime_ns, visible)
            if found.st_size > _MAX_PDF or version in _refused:
                raise Unmarkable
            reader = _Reader(source, xref_stream_maximum_entries=_MAX_OBJECTS)
            entries = sum(len(numbers) for numbers in reader.xref.values()) + len(reader.xref_objStm)
            if reader.is_encrypted or entries > _MAX_OBJECTS:
                raise Unmarkable
            yield reader, version
    except _BROKEN as error:
        raise Unmarkable from error


def _check_pdf(path: Path, *, visible: bool) -> None:
    with _pdf(path, visible=visible):
        return


def _marked_pdf(path: Path, mark: str, *, visible: bool) -> memoryview:
    """The PDF at `path` with both marks, or `Unmarkable`, which `_refused`
    then remembers for this file."""
    with _pdf(path, visible=visible) as (reader, version):
        try:
            return _rewritten(reader, mark, visible=visible)
        except (Unmarkable, *_BROKEN) as error:
            with _refused_lock:
                _refused[version] = None
                while len(_refused) > _REMEMBERED:
                    _refused.popitem(last=False)
            raise Unmarkable from error


def _rewritten(reader: PdfReader, mark: str, *, visible: bool) -> memoryview:
    """The whole file written anew with both marks: never an incremental update,
    so a revision the file superseded, which the latest one no longer reaches,
    is not copied.

    Refused where its object streams decode past `_MAX_DECODED`, it has no page
    or more than `_MAX_PAGES`, or its catalogue holds `_UNMARKED_CONTENT`.
    """
    _refuse_past_the_decoding_bound(reader)
    if not 0 < len(reader.pages) <= _MAX_PAGES:
        raise Unmarkable
    if any(not is_null_or_none(_found(reader.root_object, keys)) for keys in _UNMARKED_CONTENT):
        raise Unmarkable
    writer = PdfWriter(clone_from=reader)
    _mark_metadata(writer, mark)
    if visible:
        _stamp_every_page(writer, mark)
    copy = _Bounded()
    writer.write(copy)
    # The written buffer itself rather than `getvalue()`, which copies it.
    return copy.getbuffer()


def _found(parent: PdfObject | None, keys: tuple[str, ...]) -> PdfObject | None:
    """The object at `keys` under `parent`, each step resolved; None where a step is missing."""
    for key in keys:
        child = parent.get(key) if isinstance(parent, DictionaryObject) else None
        parent = None if child is None else child.get_object()
    return parent


def _refuse_past_the_decoding_bound(reader: PdfReader) -> None:
    """`Unmarkable` where the file's object streams decode past `_MAX_DECODED`
    together. Each is decoded here, before the page tree is walked, and keeps
    its decoded copy, which is what the walk and the clone then read."""
    decoded = 0
    for number in sorted({stream for stream, _ in reader.xref_objStm.values()}):
        found = reader.get_object(number)
        if not isinstance(found, StreamObject):
            raise Unmarkable
        decoded += len(found.get_data())
        if decoded > _MAX_DECODED:
            raise Unmarkable


def _mark_metadata(writer: PdfWriter, mark: str) -> None:
    """The invisible marks: an entry in the information dictionary, and an XMP property.

    **The file's own XMP packet keeps everything it said**: the property is
    inserted before its closing `rdf:RDF` tag as text, as the EPUB's package
    is, never re-serialised. A packet that is not UTF-8, or whose `rdf:RDF`
    does not close exactly once, is `Unmarkable`.
    """
    writer.add_metadata({_INFO_KEY: mark})
    found = writer.root_object.get("/Metadata")
    packet = _XMP_PACKET
    if found is not None:
        existing = found.get_object()
        if not isinstance(existing, StreamObject):
            raise Unmarkable
        data = existing.get_data()
        if len(data) > _MAX_DOCUMENT:
            raise Unmarkable
        packet = data.decode("utf-8")
    packet = _before(_RDF, packet, lambda prefix: _xmp_property(prefix, mark))
    metadata = DecodedStreamObject()
    metadata.set_data(packet.encode())
    metadata[NameObject("/Type")] = NameObject("/Metadata")
    metadata[NameObject("/Subtype")] = NameObject("/XML")
    writer.root_object[NameObject("/Metadata")] = _add(writer, metadata)


def _xmp_property(prefix: str, mark: str) -> str:
    return (
        f'<{prefix}Description {prefix}about="" xmlns:endpaper="{_XMP_NAMESPACE}">'
        f"<endpaper:loan>{mark}</endpaper:loan></{prefix}Description>"
    )


def _helvetica() -> DictionaryObject:
    """The footer's font: a standard one every reader carries, so nothing is embedded."""
    return DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
            NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
        }
    )


def _stamp_every_page(writer: PdfWriter, mark: str) -> None:
    """The footer on every page, so no page can be cut out of a shared copy unmarked."""
    font = _add(writer, _helvetica())
    saving = _stream(writer, b"q\n")
    for page in writer.pages:
        _stamp(writer, page, mark, font, saving)


def _stamp(
    writer: PdfWriter, page: PageObject, mark: str, font: IndirectObject, saving: IndirectObject
) -> None:
    """The footer line on one page, drawn after the page's own content.

    **The page's content is wrapped, never decoded**: `saving`, which saves
    the graphics state, goes before it and the footer, after restoring it, goes
    after, so whatever state the page leaves cannot move or hide the line, and
    no content stream of the book is decompressed or rewritten. Pages may share
    their resources, so `font` already there is ours.
    """
    fonts = _child(_child(page, "/Resources"), "/Font")
    if fonts.get(_FONT, font) != font:
        raise Unmarkable
    fonts[NameObject(_FONT)] = font
    box = page.cropbox
    x, y = float(box.left) + 18, float(box.bottom) + 10
    footer = f"\nQ q 0 g BT {_FONT} 7 Tf {x:.2f} {y:.2f} Td ({_footer(mark)}) Tj ET Q\n"
    page[NameObject("/Contents")] = ArrayObject([saving, *_contents(page), _stream(writer, footer.encode())])


def _footer(mark: str) -> str:
    """The footer's words: the mark, and why it is there. No personal data."""
    return f"Lent by the library. Loan {mark}. This mark traces a shared copy to its loan."


def _child(parent: DictionaryObject, key: str) -> DictionaryObject:
    """`parent[key]` as a dictionary, added empty where it is missing."""
    found = parent.get(key)
    if found is None:
        added = DictionaryObject()
        parent[NameObject(key)] = added
        return added
    child = found.get_object()
    if not isinstance(child, DictionaryObject):
        raise Unmarkable
    return child


def _contents(page: DictionaryObject) -> list[PdfObject]:
    """The references to the page's content streams, in order, none decoded."""
    found = page.get("/Contents")
    if found is None:
        return []
    if isinstance(found, IndirectObject) and isinstance(found.get_object(), StreamObject):
        return [found]
    return _listed_streams(found.get_object())


def _listed_streams(listed: PdfObject) -> list[PdfObject]:
    """A content array's references, refused where it is no array of references."""
    if not isinstance(listed, ArrayObject) or not all(isinstance(item, IndirectObject) for item in listed):
        raise Unmarkable
    return list(listed)


def _stream(writer: PdfWriter, data: bytes) -> IndirectObject:
    added = DecodedStreamObject()
    added.set_data(data)
    return _add(writer, added)


def _add(writer: PdfWriter, added: PdfObject) -> IndirectObject:
    """`added` as a new indirect object of the copy.

    **`_add_object` is private to `pypdf`**, and the one call that adds an
    object without attaching it anywhere: a stream in a page's content array,
    the font, the XMP packet each need a reference before they are placed.
    Every use goes through here, so a release renaming it is one line to change.
    """
    return writer._add_object(added)


class _Bounded(io.BytesIO):
    """The marked copy, in memory, refused past `_MAX_PDF_WRITTEN`."""

    def write(self, buffer: Buffer, /) -> int:
        if self.tell() + memoryview(buffer).nbytes > _MAX_PDF_WRITTEN:
            raise Unmarkable
        return super().write(buffer)


def _chunks(view: memoryview) -> Iterator[bytes]:
    for start in range(0, len(view), _CHUNK):
        yield bytes(view[start : start + _CHUNK])


class _Spool:
    """A file `zipfile` writes into that keeps only what was not yet taken.

    **Seekable within the entry being written**: `zipfile` seeks back to its
    local header to fill in the sizes once the entry closes, which a pipe would
    refuse, and then marks the entry with a data descriptor that some reading
    systems reject in the mimetype entry. `take` is called between entries,
    when nothing will seek back past it.
    """

    def __init__(self) -> None:
        self._base = 0
        self._held = bytearray()
        self._at = 0

    def write(self, data: bytes) -> int:
        start = self._at - self._base
        self._held[start : start + len(data)] = data
        self._at += len(data)
        return len(data)

    def tell(self) -> int:
        return self._at

    def seek(self, offset: int, whence: int = 0) -> int:
        target = {0: offset, 1: self._at + offset, 2: self._base + len(self._held) + offset}[whence]
        if target < self._base:
            raise OSError("Seeking back past what was handed on.")
        self._at = target
        return target

    def seekable(self) -> bool:
        return True

    def flush(self) -> None:
        return None

    def close(self) -> None:
        return None

    def take(self) -> bytes:
        """Everything written since the last take."""
        taken = bytes(self._held)
        self._base += len(taken)
        self._held.clear()
        self._at = self._base
        return taken
