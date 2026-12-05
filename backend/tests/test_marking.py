"""The marks a lent EPUB or PDF carries, and how each is streamed.

The download route over it, and the disk it does not touch, are
`tests/routers/test_digital_loans.py`.
"""

import io
import re
import struct
import zipfile
import zlib
from pathlib import Path

import pytest
from pypdf import PdfReader

import marking
from marking import Unmarkable
from tests.helpers import EPUB_PACKAGE, declaring, epub_bytes, pdf_bytes

MARK = "0123456789abcdef"


def corrupted(content: bytes, name: str) -> bytes:
    """`content` with the first byte of `name`'s data set to a reserved deflate block type."""
    data = bytearray(content)
    header = data.rindex(b"PK\x03\x04", 0, data.index(name.encode()))
    name_length, extra_length = struct.unpack_from("<HH", data, header + 26)
    data[header + 30 + name_length + extra_length] = 0xFF
    return bytes(data)


def nine_chapters_at_the_entry_bound() -> bytes:
    """A book whose entries each declare the entry bound, nine of them past the book bound."""
    buffer = io.BytesIO(epub_bytes())
    with zipfile.ZipFile(buffer, "a") as archive:
        for n in range(9):
            archive.writestr(f"OEBPS/x{n}.xhtml", b"x", compress_type=zipfile.ZIP_DEFLATED)
    content = buffer.getvalue()
    for n in range(9):
        content = declaring(content, f"OEBPS/x{n}.xhtml", size=marking._MAX_ENTRY)
    return content


@pytest.fixture
def book(tmp_path) -> Path:
    path = tmp_path / "faust.epub"
    path.write_bytes(epub_bytes())
    return path


def marked(path: Path, *, visible: bool = True) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(b"".join(marking.stream(path, MARK, visible=visible))))


class TestBothMarksCarryTheMark:
    def test_the_package_carries_the_invisible_mark(self, book):
        package = marked(book).read("OEBPS/content.opf").decode()

        assert f'<meta name="endpaper:loan" content="{MARK}"/></metadata>' in package

    def test_the_colophon_page_is_last_in_the_reading_order_and_shows_the_mark(self, book):
        archive = marked(book)
        package = archive.read("OEBPS/content.opf").decode()

        assert '<itemref idref="c1"/><itemref idref="endpaper-loan-mark"/></spine>' in package
        assert 'href="endpaper-loan-mark.xhtml"' in package
        assert f"Loan {MARK}" in archive.read("OEBPS/endpaper-loan-mark.xhtml").decode()

    def test_a_file_that_may_not_be_adapted_takes_the_invisible_mark_alone(self, book):
        archive = marked(book, visible=False)
        package = archive.read("OEBPS/content.opf").decode()

        assert MARK in package
        assert "endpaper-loan-mark" not in package
        assert "OEBPS/endpaper-loan-mark.xhtml" not in archive.namelist()


class TestTheRestOfTheBookIsUntouched:
    def test_every_other_entry_is_copied_byte_for_byte(self, book):
        source, copy = zipfile.ZipFile(book), marked(book)

        for name in ("mimetype", "META-INF/container.xml", "OEBPS/c1.xhtml"):
            assert copy.read(name) == source.read(name)

    def test_the_mimetype_stays_first_and_stored(self, book):
        first = marked(book).infolist()[0]

        assert (first.filename, first.compress_type) == ("mimetype", zipfile.ZIP_STORED)

    def test_the_books_own_prefixed_metadata_keeps_its_prefix(self, book):
        package = marked(book).read("OEBPS/content.opf").decode()

        assert "<dc:title>Faust</dc:title>" in package


class TestAFileThatCannotBeMarkedIsRefused:
    @pytest.mark.parametrize(
        "content",
        [
            pytest.param(b"%PDF-1.7\n", id="not a zip"),
            pytest.param(epub_bytes(package=EPUB_PACKAGE.replace("</spine>", "")), id="no closing spine"),
            pytest.param(
                epub_bytes(package=EPUB_PACKAGE.replace("</metadata>", "</metadata><metadata></metadata>")),
                id="two metadata blocks",
            ),
            pytest.param(
                epub_bytes(package=EPUB_PACKAGE.replace('id="c1"', 'id="endpaper-loan-mark"')),
                id="our id taken",
            ),
            pytest.param(
                epub_bytes(package=EPUB_PACKAGE.replace('id="c1"', "id='endpaper-loan-mark'")),
                id="our id taken in single quotes",
            ),
            pytest.param(corrupted(epub_bytes(), "OEBPS/content.opf"), id="a corrupt deflate stream"),
        ],
    )
    def test_before_any_byte_is_streamed(self, tmp_path, content):
        path = tmp_path / "bad.epub"
        path.write_bytes(content)

        with pytest.raises(Unmarkable):
            marking.check(path, MARK, visible=True)
        with pytest.raises(Unmarkable):
            next(marking.stream(path, MARK, visible=True))

    @pytest.mark.parametrize(
        "content",
        [
            pytest.param(declaring(epub_bytes(), "mimetype", size=1 << 31), id="a mimetype declaring 2 GiB"),
            pytest.param(
                declaring(epub_bytes(), "OEBPS/c1.xhtml", size=marking._MAX_ENTRY + 1),
                id="an entry declaring past the entry bound",
            ),
            pytest.param(nine_chapters_at_the_entry_bound(), id="entries declaring past the book bound"),
            pytest.param(
                declaring(epub_bytes(), "OEBPS/c1.xhtml", method=9),
                id="an entry in a method zipfile cannot read",
            ),
        ],
    )
    def test_by_its_directory_before_any_entry_is_read(self, tmp_path, monkeypatch, content):
        path = tmp_path / "bad.epub"
        path.write_bytes(content)

        def unread(*_args, **_kwargs):
            raise AssertionError("an entry was read")

        monkeypatch.setattr(zipfile.ZipFile, "open", unread)
        with pytest.raises(Unmarkable):
            marking.check(path, MARK, visible=True)

    def test_only_an_epub_or_a_pdf_is_a_markable_file(self):
        assert [marking.markable(name) for name in ("a.PDF", "b.EPUB", "c.mobi")] == [True, True, False]


def test_the_archive_is_handed_on_an_entry_at_a_time(tmp_path):
    """The spool yields each entry once it is closed, so a large book is never held whole."""
    path = tmp_path / "big.epub"
    path.write_bytes(epub_bytes(chapter=bytes(range(256)) * 4096))

    chunks = list(marking.stream(path, MARK, visible=True))

    assert len(chunks) >= 5
    assert max(len(chunk) for chunk in chunks) < sum(len(chunk) for chunk in chunks)


XMP_OF_ITS_OWN = (
    '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
    '<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/">'
    "<dc:format>application/pdf</dc:format></rdf:Description></rdf:RDF></x:xmpmeta>"
)


def a_pdf(tmp_path: Path, content: bytes) -> Path:
    path = tmp_path / "faust.pdf"
    path.write_bytes(content)
    return path


def marked_pdf(path: Path, *, visible: bool = True) -> PdfReader:
    return PdfReader(io.BytesIO(b"".join(marking.stream(path, MARK, visible=visible))))


def drawn(reader: PdfReader, index: int) -> bytes:
    contents = reader.pages[index].get_contents()
    return b"" if contents is None else contents.get_data()


def xmp(reader: PdfReader) -> str:
    packet = reader.xmp_metadata
    assert packet is not None
    return packet.stream.get_data().decode()


def stream_object(data: bytes) -> bytes:
    return b"<< /Length %d >>\nstream\n%s\nendstream" % (len(data), data)


def page_objects(catalogue: bytes = b"", more: dict[int, bytes] | None = None, *, info: bytes | None = None):
    """One page under a catalogue holding `catalogue`, `more` beside it, and an
    information dictionary titled `info` as object 9."""
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R %s>>" % catalogue,
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R >>",
        4: stream_object(b"BT 72 100 Td (Page 1) Tj ET"),
        **(more or {}),
    }
    if info is not None:
        objects[9] = b"<< /Title %s >>" % info
    return objects


def page_drawn_by(contents: bytes) -> bytes:
    """`page_objects`' page with `contents` as its `/Contents`."""
    return b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents %s >>" % contents


def raw_pdf(objects: dict[int, bytes], *, trailer: bytes = b"") -> bytes:
    """A PDF written by hand, object 1 its catalogue, under a cross reference table."""
    out = bytearray(b"%PDF-1.7\n")
    offsets = {}
    for number, body in sorted(objects.items()):
        offsets[number] = len(out)
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    size = max(objects) + 1
    table = len(out)
    out += b"xref\n0 %d\n" % size
    for number in range(size):
        out += b"%010d 00000 n \n" % offsets[number] if number in offsets else b"0000000000 65535 f \n"
    out += b"trailer\n<< /Size %d /Root 1 0 R %s>>\nstartxref\n%d\n%%%%EOF\n" % (size, trailer, table)
    return bytes(out)


def updated(base: bytes, number: int, body: bytes, *, trailer: bytes = b"") -> bytes:
    """`base` with an incremental update appended that replaces object `number` with `body`."""
    previous = int(re.findall(rb"startxref\n(\d+)", base)[-1])
    update = b"%d 0 obj\n%s\nendobj\n" % (number, body)
    table = len(base) + len(update)
    update += b"xref\n%d 1\n%010d 00000 n \n" % (number, len(base))
    update += b"trailer\n<< /Size %d /Root 1 0 R /Prev %d %s>>\nstartxref\n%d\n%%%%EOF\n" % (
        number + 1,
        previous,
        trailer,
        table,
    )
    return base + update


def object_stream_pdf(*, pages: int = 1, padding: int = 0) -> bytes:
    """A PDF whose pages lie in one deflated object stream, after `padding`
    spaces, under a cross reference stream: object 5 the object stream, 6 the
    cross reference, 10 on the pages."""
    numbers = range(10, 10 + pages)
    bodies = [b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R >> " for _ in numbers]
    starts = [sum(map(len, bodies[:index])) for index in range(pages)]
    header = b" ".join(b"%d %d" % pair for pair in zip(numbers, starts, strict=True)) + b" "
    packed = zlib.compress(header + b" " * padding + b"".join(bodies))
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % n for n in numbers), pages),
        4: stream_object(b"BT 72 100 Td (Page) Tj ET"),
        5: b"<< /Type /ObjStm /N %d /First %d /Filter /FlateDecode /Length %d >>\nstream\n%s\nendstream"
        % (pages, len(header) + padding, len(packed), packed),
    }
    out = bytearray(b"%PDF-1.7\n")
    offsets = {}
    for number, body in objects.items():
        offsets[number] = len(out)
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    offsets[6] = len(out)
    rows = []
    for number in range(10 + pages):
        if number in offsets:
            rows.append(b"\x01" + offsets[number].to_bytes(4) + b"\x00\x00")
        elif number in numbers:
            rows.append(b"\x02" + (5).to_bytes(4) + (number - 10).to_bytes(2))
        else:
            rows.append(b"\x00\x00\x00\x00\x00\xff\xff")
    table = b"".join(rows)
    head = b"<< /Type /XRef /Size %d /W [1 4 2] /Root 1 0 R /Length %d >>" % (10 + pages, len(table))
    out += b"6 0 obj\n%s\nstream\n%s\nendstream\nendobj\n" % (head, table)
    out += b"startxref\n%d\n%%%%EOF\n" % offsets[6]
    return bytes(out)


class TestAPdfCarriesBothMarks:
    def test_every_page_carries_the_footer(self, tmp_path):
        reader = marked_pdf(a_pdf(tmp_path, pdf_bytes(pages=3)))

        footer = f"Loan {MARK}".encode()
        assert [footer in drawn(reader, index) for index in range(3)] == [True, True, True]

    def test_a_single_page_carries_the_footer_once(self, tmp_path):
        reader = marked_pdf(a_pdf(tmp_path, pdf_bytes(pages=1)))

        assert drawn(reader, 0).count(f"Loan {MARK}".encode()) == 1

    def test_the_footer_is_drawn_after_the_page_restores_its_own_state(self, tmp_path):
        page = drawn(marked_pdf(a_pdf(tmp_path, pdf_bytes(pages=1))), 0)

        assert page.startswith(b"q\n")
        assert page.index(b"(Page 1) Tj") < page.index(b"\nQ q 0 g BT /EndpaperLoan 7 Tf")

    def test_the_document_information_carries_the_mark(self, tmp_path):
        reader = marked_pdf(a_pdf(tmp_path, pdf_bytes()))

        assert reader.metadata is not None
        assert str(reader.metadata["/EndpaperLoan"]) == MARK

    def test_a_new_xmp_packet_carries_the_mark(self, tmp_path):
        reader = marked_pdf(a_pdf(tmp_path, pdf_bytes()))

        assert f"<endpaper:loan>{MARK}</endpaper:loan></rdf:Description></rdf:RDF>" in xmp(reader)
        assert reader.xmp_metadata is not None
        assert str(reader.xmp_metadata.stream["/Subtype"]) == "/XML"

    def test_the_files_own_xmp_keeps_what_it_said(self, tmp_path):
        packet = xmp(marked_pdf(a_pdf(tmp_path, pdf_bytes(xmp=XMP_OF_ITS_OWN))))

        assert "<dc:format>application/pdf</dc:format></rdf:Description>" in packet
        assert f"<endpaper:loan>{MARK}</endpaper:loan>" in packet

    def test_a_file_that_may_not_be_adapted_takes_the_metadata_marks_alone(self, tmp_path):
        reader = marked_pdf(a_pdf(tmp_path, pdf_bytes(pages=2)), visible=False)

        assert [drawn(reader, index) for index in range(2)] == [
            b"BT /F1 12 Tf 72 500 Td (Page 1) Tj ET",
            b"BT /F1 12 Tf 72 500 Td (Page 2) Tj ET",
        ]
        assert reader.metadata is not None
        assert (str(reader.metadata["/EndpaperLoan"]), MARK in xmp(reader)) == (MARK, True)

    def test_a_page_with_no_content_carries_the_footer_alone(self, tmp_path):
        page = {3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>"}
        reader = marked_pdf(a_pdf(tmp_path, raw_pdf(page_objects(more=page))))

        assert f"Loan {MARK}".encode() in drawn(reader, 0)

    def test_a_page_drawn_by_two_streams_keeps_both_before_the_footer(self, tmp_path):
        page = {
            3: page_drawn_by(b"[4 0 R 5 0 R]"),
            5: stream_object(b"BT 72 80 Td (Part 2) Tj ET"),
        }
        drawing = drawn(marked_pdf(a_pdf(tmp_path, raw_pdf(page_objects(more=page)))), 0)

        order = [drawing.index(part) for part in (b"(Page 1) Tj", b"(Part 2) Tj", f"Loan {MARK}".encode())]
        assert order == sorted(order)

    def test_every_page_still_draws_its_own_content(self, tmp_path):
        reader = marked_pdf(a_pdf(tmp_path, pdf_bytes(pages=3)))

        assert [f"(Page {n}) Tj".encode() in drawn(reader, n - 1) for n in (1, 2, 3)] == [True, True, True]
        assert len(reader.pages) == 3


class TestAPdfIsRefused:
    @pytest.mark.parametrize(
        "content",
        [
            pytest.param(pdf_bytes(password="owner"), id="encrypted"),
            pytest.param(
                raw_pdf(page_objects(), trailer=b"/Encrypt << /Filter /Adobe.PubSec /V 4 >> "),
                id="encrypted by a handler pypdf does not implement",
            ),
            pytest.param(b"%PDF-1.7\n1 0 obj << /Type /Catalog", id="malformed"),
            pytest.param(b"", id="empty"),
            pytest.param(epub_bytes(), id="an EPUB named as a PDF"),
        ],
    )
    def test_by_the_check_before_any_byte_is_streamed(self, tmp_path, content):
        path = a_pdf(tmp_path, content)

        with pytest.raises(Unmarkable):
            marking.check(path, MARK, visible=True)
        with pytest.raises(Unmarkable):
            marking.stream(path, MARK, visible=True)

    @pytest.mark.parametrize(
        "content",
        [
            pytest.param(pdf_bytes(pages=0), id="no page"),
            pytest.param(pdf_bytes(xmp="<x:xmpmeta/>"), id="an XMP packet with no rdf:RDF"),
            pytest.param(pdf_bytes(xmp=XMP_OF_ITS_OWN + "</rdf:RDF>"), id="rdf:RDF closing twice"),
            pytest.param(pdf_bytes(pages=1, font="/EndpaperLoan"), id="a font of ours taken"),
            pytest.param(
                raw_pdf(page_objects(b"/AcroForm << /XFA 5 0 R >> ", {5: stream_object(b"<xdp/>")})),
                id="an XFA form drawn in place of the pages",
            ),
            pytest.param(
                raw_pdf(
                    page_objects(
                        b"/Names << /EmbeddedFiles << /Names [(a.txt) 5 0 R] >> >> ",
                        {5: b"<< /Type /Filespec /F (a.txt) >>"},
                    )
                ),
                id="an attached file",
            ),
            pytest.param(object_stream_pdf(padding=16 * 1024 * 1024 + 1), id="a decompression bomb"),
            pytest.param(
                raw_pdf(page_objects(more={3: page_drawn_by(b"[4 0 R 7]")})),
                id="a content array holding a number",
            ),
            pytest.param(
                raw_pdf(page_objects(more={3: page_drawn_by(b"5 0 R"), 5: b"<< /Not /AStream >>"})),
                id="content naming a dictionary",
            ),
        ],
    )
    def test_by_the_rewrite_before_any_byte_is_streamed(self, tmp_path, content):
        with pytest.raises(Unmarkable):
            marking.stream(a_pdf(tmp_path, content), MARK, visible=True)

    @pytest.mark.parametrize(
        ("bound", "value"),
        [
            pytest.param("_MAX_PDF", 512, id="past the file bound"),
            pytest.param("_MAX_OBJECTS", 2, id="past the object bound"),
        ],
    )
    def test_past_a_bound_the_check_reads(self, tmp_path, monkeypatch, bound, value):
        path = a_pdf(tmp_path, pdf_bytes(pages=3))
        monkeypatch.setattr(marking, bound, value)

        with pytest.raises(Unmarkable):
            marking.check(path, MARK, visible=True)

    @pytest.mark.parametrize(
        ("bound", "value"),
        [
            pytest.param("_MAX_PDF_WRITTEN", 256, id="written past the copy bound"),
            pytest.param("_MAX_PAGES", 2, id="past the page bound"),
            pytest.param("_MAX_DECODED", 10, id="object streams decoded past their bound"),
        ],
    )
    def test_past_a_bound_the_rewrite_reads(self, tmp_path, monkeypatch, bound, value):
        path = a_pdf(tmp_path, object_stream_pdf(pages=3))
        monkeypatch.setattr(marking, bound, value)

        with pytest.raises(Unmarkable):
            marking.stream(path, MARK, visible=True)

    def test_once_by_the_rewrite_and_then_by_the_check_without_another(self, tmp_path, monkeypatch):
        path = a_pdf(tmp_path, pdf_bytes(pages=1, font="/EndpaperLoan"))
        rewrites = []
        rewrite = marking._rewritten

        def counted(*args, **kwargs):
            rewrites.append(1)
            return rewrite(*args, **kwargs)

        monkeypatch.setattr(marking, "_rewritten", counted)

        marking.check(path, MARK, visible=True)
        with pytest.raises(Unmarkable):
            marking.stream(path, MARK, visible=True)
        for _ in range(2):
            with pytest.raises(Unmarkable):
                marking.check(path, MARK, visible=True)

        assert len(rewrites) == 1

    def test_the_check_never_rewrites_the_file(self, tmp_path, monkeypatch):
        monkeypatch.setattr(marking, "_rewritten", lambda *_args, **_kwargs: pytest.fail("rewritten"))

        marking.check(a_pdf(tmp_path, pdf_bytes(pages=3)), MARK, visible=True)


class TestAHostilePdfIsRewrittenWhole:
    def test_its_object_streams_and_cross_reference_stream_are_marked(self, tmp_path):
        reader = marked_pdf(a_pdf(tmp_path, object_stream_pdf(pages=2)))

        assert [f"Loan {MARK}".encode() in drawn(reader, index) for index in range(2)] == [True, True]
        assert reader.metadata is not None
        assert str(reader.metadata["/EndpaperLoan"]) == MARK

    def test_a_revision_its_incremental_update_superseded_is_not_sent(self, tmp_path):
        first = raw_pdf(page_objects(info=b"(FirstRevision)"), trailer=b"/Info 9 0 R ")
        content = updated(first, 9, b"<< /Title (SecondRevision) >>", trailer=b"/Info 9 0 R ")
        assert b"FirstRevision" in content

        copy = b"".join(marking.stream(a_pdf(tmp_path, content), MARK, visible=True))

        stamped = f"Loan {MARK}".encode() in drawn(PdfReader(io.BytesIO(copy)), 0)
        assert (b"FirstRevision" in copy, stamped) == (False, True)

    def test_an_encrypt_entry_of_null_is_read_as_plaintext(self, tmp_path):
        reader = marked_pdf(a_pdf(tmp_path, raw_pdf(page_objects(), trailer=b"/Encrypt null ")))

        assert f"Loan {MARK}".encode() in drawn(reader, 0)

    def test_one_nested_past_the_parsers_depth_is_marked_all_the_same(self, tmp_path):
        nested = raw_pdf(page_objects(b"/Deep " + b"[" * 20_000 + b"]" * 20_000 + b" "))

        reader = marked_pdf(a_pdf(tmp_path, nested))

        assert reader.metadata is not None
        stamped = f"Loan {MARK}".encode() in drawn(reader, 0)
        assert (stamped, str(reader.metadata["/EndpaperLoan"])) == (True, MARK)


def test_a_pdf_is_handed_on_in_chunks(tmp_path):
    path = a_pdf(tmp_path, pdf_bytes(pages=400))

    chunks = list(marking.stream(path, MARK, visible=True))

    assert len(chunks) >= 2
    assert max(len(chunk) for chunk in chunks) <= marking._CHUNK
