"""Tests for backend/iso2709.py.

The framing and the structural checks are pure, so they run against a fake `Converter` that
records what it was handed. That record is the property: a record failing a check never
reaches the library. What the real library makes of a checked record is the image smoke
test's, since the suite has no YAZ.
"""

import ast
import io
import itertools
from collections.abc import Callable
from pathlib import Path

import pytest

import iso2709
from enums import RecordCharset
from tests.corpus import BACKEND, shipped_modules

TREE_GUARDS = {
    "TestTheConverterIsReachedOnlyThroughTheSeam": ("shipped_modules",),
}


def record(*fields: tuple[bytes, bytes], title: bytes = b"Title", leader09: bytes = b" ") -> bytes:
    """A MARC 21 record in ISO 2709 holding `fields`, or a `001` and a `245 $a title`."""
    fields = fields or ((b"001", b"id"), (b"245", b"10\x1fa" + title))
    directory, data = b"", b""
    for tag, body in fields:
        directory += tag + b"%04d%05d" % (len(body) + 1, len(data))
        data += body + b"\x1e"
    directory += b"\x1e"
    base = 24 + len(directory)
    leader = b"%05dnam %s22%05d   4500" % (base + len(data) + 1, leader09, base)
    return leader + directory + data + b"\x1d"


class FakeConverter:
    """Answers every record with a marker naming its position among those it was handed."""

    def __init__(self) -> None:
        self.handed: list[tuple[bytes, RecordCharset]] = []

    def __call__(self, record: bytes, charset: RecordCharset) -> bytes | None:
        self.handed.append((record, charset))
        return b"<record>%d</record>" % len(self.handed)


class TitleConverter:
    """Writes each record as a MARCXML `record` carrying its `245 $a`, for tests reading an
    upload through `marc.read`. `charsets` is what each record was read from."""

    def __init__(self) -> None:
        self.charsets: list[RecordCharset] = []

    def __call__(self, record: bytes, charset: RecordCharset) -> bytes | None:
        self.charsets.append(charset)
        title = record.split(b"\x1fa")[1].split(b"\x1e")[0]
        return (
            b'<record xmlns="http://www.loc.gov/MARC21/slim"><leader>00000nam a22000003  4500</leader>'
            b'<datafield tag="245" ind1="1" ind2="0"><subfield code="a">%s</subfield></datafield></record>'
            % title
        )


def converted(
    content: bytes, charset: RecordCharset | None = None
) -> tuple[list[bytes | None], FakeConverter]:
    fake = FakeConverter()
    return list(iso2709.converted(io.BytesIO(content), charset, fake)), fake


def patched(original: bytes, at: int, replacement: bytes) -> bytes:
    """`original` with the bytes from `at` replaced, its length unchanged."""
    return original[:at] + replacement + original[at + len(replacement) :]


def base(rec: bytes) -> int:
    return int(rec[12:17])


#: Each breaks one structural check of a record and leaves its length and terminator, so it
#: still frames and only the check can refuse it. The directory's first entry is the `001`.
BROKEN: dict[str, Callable[[bytes], bytes]] = {
    "the leader's indicator count": lambda r: patched(r, 10, b"3"),
    "the leader's entry map": lambda r: patched(r, 20, b"5"),
    "a base address past the record": lambda r: patched(r, 12, b"99999"),
    "a base address off the directory's end": lambda r: patched(r, 12, b"%05d" % (base(r) + 1)),
    "a tag that is not letters or digits": lambda r: patched(r, 24, b"0#1"),
    "a field length that is not digits": lambda r: patched(r, 27, b"00x3"),
    "a field start that is not digits": lambda r: patched(r, 31, b"0000x"),
    "a field length one short of its terminator": lambda r: patched(r, 27, b"0002"),
    "a field running into the record terminator": lambda r: patched(r, 31, b"00099"),
    "an empty field": lambda r: patched(r, 27, b"0000"),
}


class TestOneBrokenRecordCostsOneRecord:
    @pytest.mark.parametrize("break_it", BROKEN.values(), ids=BROKEN.keys())
    def test_the_broken_record_is_refused_and_its_neighbours_are_kept(self, break_it):
        broken = break_it(record(title=b"Broken"))
        got, _ = converted(record(title=b"One") + broken + record(title=b"Three"))
        assert got == [b"<record>1</record>", None, b"<record>2</record>"]

    @pytest.mark.parametrize("break_it", BROKEN.values(), ids=BROKEN.keys())
    def test_the_library_never_sees_the_broken_record(self, break_it):
        broken = break_it(record(title=b"Broken"))
        _, fake = converted(record(title=b"One") + broken + record(title=b"Three"))
        assert broken not in [handed for handed, _ in fake.handed]
        assert len(fake.handed) == 2

    def test_a_record_the_library_refuses_is_refused_alone(self):
        refusing = iter([b"<record/>", None, b"<record/>"])
        stream = io.BytesIO(record() * 3)
        got = list(iso2709.converted(stream, None, lambda record, charset: next(refusing)))
        assert got == [b"<record/>", None, b"<record/>"]


class TestALyingLengthStopsTheFraming:
    def test_a_length_reaching_into_the_next_record_keeps_what_came_before(self):
        lying = patched(record(title=b"Two"), 0, b"%05d" % (len(record(title=b"Two")) + 5))
        got, _ = converted(record(title=b"One") + lying + record(title=b"Three"))
        assert got == [b"<record>1</record>", None]

    def test_a_length_past_the_end_of_the_file_is_one_refusal(self):
        lying = patched(record(), 0, b"99999")
        got, _ = converted(record() + lying)
        assert got == [b"<record>1</record>", None]

    def test_bytes_that_are_not_a_length_end_the_framing(self):
        got, _ = converted(record() + b"garbage that is no record" + record())
        assert got == [b"<record>1</record>", None]

    def test_a_length_shorter_than_any_record_ends_the_framing(self):
        got, _ = converted(record() + b"00010" + record())
        assert got == [b"<record>1</record>", None]

    def test_line_ends_after_the_last_record_are_not_a_record(self):
        got, _ = converted(record() + b"\r\n\x1a")
        assert got == [b"<record>1</record>"]

    @pytest.mark.parametrize("between", [b"\n", b"\r\n"])
    def test_a_line_end_after_every_record_reads_every_record(self, between):
        got, _ = converted(record() + between + record() + between)
        assert got == [b"<record>1</record>", b"<record>2</record>"]


class TestTheRecordCap:
    def test_as_many_records_as_the_cap_are_converted(self):
        fake = FakeConverter()
        got = list(iso2709.converted(io.BytesIO(record() * 2), None, fake, most=2))
        assert len(got) == 2

    def test_more_than_the_cap_is_refused_before_the_library_sees_a_record(self):
        fake = FakeConverter()
        with pytest.raises(iso2709.TooManyRecords):
            next(iso2709.converted(io.BytesIO(record() * 3), None, fake, most=2))
        assert fake.handed == []


class TestTheFieldCap:
    def test_a_record_of_exactly_the_cap_is_converted(self):
        got, _ = converted(record(*[(b"500", b"x")] * iso2709.MAX_FIELDS))
        assert got == [b"<record>1</record>"]

    def test_a_record_over_the_cap_is_refused_before_the_library(self):
        got, fake = converted(record(*[(b"500", b"x")] * (iso2709.MAX_FIELDS + 1)) + record())
        assert got == [None, b"<record>1</record>"]
        assert len(fake.handed) == 1


class TestTheCharacterSet:
    def test_leader_09_a_reads_utf8(self):
        _, fake = converted(record(leader09=b"a"))
        assert fake.handed[0][1] is RecordCharset.UTF8

    def test_a_blank_leader_09_reads_marc8(self):
        _, fake = converted(record(leader09=b" "))
        assert fake.handed[0][1] is RecordCharset.MARC8

    def test_a_charset_given_overrides_every_leader(self):
        _, fake = converted(record(leader09=b"a") + record(leader09=b" "), RecordCharset.UTF8)
        assert [charset for _, charset in fake.handed] == [RecordCharset.UTF8, RecordCharset.UTF8]


class TestSniff:
    def test_a_record_is_iso2709(self):
        assert iso2709.sniff(record() + record())

    def test_marcxml_is_not(self):
        assert not iso2709.sniff(b'<?xml version="1.0"?><collection/>')

    def test_five_digits_without_a_terminator_where_they_point_are_not(self):
        assert not iso2709.sniff(patched(record(), len(record()) - 1, b"\x1e"))

    def test_a_length_past_the_content_is_not(self):
        assert not iso2709.sniff(b"99999" + record()[5:])


class TestARecordSetIsConvertedAsItIsRead:
    """`each_converted` reads a set file lazily from where its load stopped."""

    def test_a_record_is_converted_only_when_it_is_reached(self):
        fake = FakeConverter()
        records = iso2709.each_converted(iso2709.framed(io.BytesIO(record() * 3)), None, fake)
        next(records)
        assert len(fake.handed) == 1

    def test_framed_records_skipped_before_it_are_never_converted(self):
        fake = FakeConverter()
        framed = itertools.islice(
            iso2709.framed(io.BytesIO(record(title=b"One") + record(title=b"Two"))), 1, None
        )
        assert list(iso2709.each_converted(framed, None, fake)) == [b"<record>1</record>"]
        assert [b"Two" in handed for handed, _ in fake.handed] == [True]

    def test_a_framing_refusal_answers_none_and_reaches_no_library(self):
        fake = FakeConverter()
        got = list(iso2709.each_converted(iso2709.framed(io.BytesIO(record() + b"garbage")), None, fake))
        assert got == [b"<record>1</record>", None]
        assert len(fake.handed) == 1

    def test_it_holds_no_record_cap(self):
        """A set file is counted against its own cap before it is read, so this has none."""
        fake = FakeConverter()
        many = iso2709.framed(io.BytesIO(record() * 3))
        assert len(list(iso2709.each_converted(many, RecordCharset.UTF8, fake))) == 3
        assert {charset for _, charset in fake.handed} == {RecordCharset.UTF8}


class TestTheConverterIsReachedOnlyThroughTheSeam:
    """`iso2709_yaz` is imported by `iso2709.py` alone and never imports `z3950_yaz`.

    Reads `Import` nodes and string constants, so `importlib.import_module("iso2709_yaz")`
    is caught; a name assembled from pieces is not, and would be a deliberate act.
    """

    MODULE = "iso2709_yaz"

    @staticmethod
    def names(path: Path) -> list[tuple[str, int]]:
        """Each module name `path` imports or quotes whole, with its line."""
        found = []
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import | ast.ImportFrom):
                modules = [alias.name for alias in node.names]
                if isinstance(node, ast.ImportFrom):
                    modules.append(node.module or "")
                found += [(module, node.lineno) for module in modules]
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                found.append((node.value, node.lineno))
        return found

    def test_no_module_but_the_seam_imports_or_names_it(self):
        exempt = {(BACKEND / name).resolve() for name in (f"{self.MODULE}.py", "iso2709.py")}
        offenders = [
            f"{path.relative_to(BACKEND)}:{line}"
            for path in shipped_modules()
            if path.resolve() not in exempt
            for name, line in self.names(path)
            if name == self.MODULE
        ]
        assert offenders == []

    def test_the_seam_itself_imports_it(self):
        # Otherwise the arm above passes with the module deleted.
        assert self.MODULE in [name for name, _ in self.names(BACKEND / "iso2709.py")]

    def test_it_never_imports_the_z3950_binding(self):
        assert "z3950_yaz" not in [name for name, _ in self.names(BACKEND / f"{self.MODULE}.py")]
