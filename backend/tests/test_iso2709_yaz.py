"""Tests for backend/iso2709_yaz.py.

The suite holds no copy of YAZ, so the ctypes wiring runs against `StandInLibrary`, which
reaches the conversions on this side of each call and nothing about how the real library
behaves. What the real library makes of a record, in each character set and for a record
the Library of Congress sent, is the image smoke test's, which runs in the finished image.
"""

import ctypes
import logging
from typing import Any

import pytest

import iso2709
import iso2709_yaz
from enums import RecordCharset
from iso2709_yaz import YazConverter

#: What the stand in writes for a record: a NUL inside, so a read cut at it shows.
WRITTEN = b"<record>\x00</record>"


class StandInLibrary:
    """Stands where `libyaz.so.5` would: one C function pointer per row of `SIGNATURES`.

    Each is built from its row's own prototype, so a call from `YazConverter` crosses the
    argument and return conversions a loaded library would. **What it cannot catch is a wrong
    row**, because both sides of the call are built from the same row.
    """

    def __init__(self, *, decoded: int = 1, written: bytes | None = WRITTEN, opens: bool = True) -> None:
        self.decoded = decoded
        self.written = written
        self.opens = opens
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self._buffer: ctypes.Array[ctypes.c_char] | None = None
        for name, restype, argtypes in iso2709_yaz.SIGNATURES:
            setattr(self, name, ctypes.CFUNCTYPE(restype, *argtypes)(getattr(self, f"_{name}")))

    def named(self, name: str) -> list[tuple[Any, ...]]:
        return [arguments for called, arguments in self.calls if called == name]

    def _yaz_marc_create(self) -> int:
        self.calls.append(("create", ()))
        return 11

    def _yaz_marc_destroy(self, handle: int) -> None:
        self.calls.append(("destroy", (handle,)))

    def _yaz_marc_xml(self, handle: int, mode: int) -> None:
        self.calls.append(("xml", (handle, mode)))

    def _yaz_marc_iconv(self, handle: int, converter: int) -> None:
        self.calls.append(("iconv", (handle, converter)))

    def _yaz_iconv_open(self, to: bytes, source: bytes) -> int | None:
        self.calls.append(("open", (to, source)))
        return 21 if self.opens else None

    def _yaz_iconv_close(self, converter: int) -> int:
        self.calls.append(("close", (converter,)))
        return 0

    def _yaz_marc_decode_buf(self, handle: int, record: bytes, size: int, result: Any, length: Any) -> int:
        self.calls.append(("decode", (handle, size)))
        if self.written is not None:
            self._buffer = ctypes.create_string_buffer(self.written, len(self.written))
            result[0] = ctypes.addressof(self._buffer)
            length[0] = len(self.written)
        return self.decoded


@pytest.fixture
def library(monkeypatch: pytest.MonkeyPatch) -> StandInLibrary:
    """The stand in every `YazConverter` in the test loads."""
    stand_in = StandInLibrary()
    monkeypatch.setattr(ctypes, "CDLL", lambda path: stand_in)
    return stand_in


RECORD = b"00026nam  22000250   4500\x1e\x1d"


class TestTheConverterReadsWhatTheLibraryWrites:
    def test_a_record_holding_a_nul_arrives_whole(self, library):
        # Why the result is declared a void pointer and read with its size.
        assert YazConverter()(RECORD, RecordCharset.UTF8) == WRITTEN

    def test_the_library_is_asked_for_marcxml(self, library):
        YazConverter()(RECORD, RecordCharset.UTF8)
        assert library.named("xml") == [(11, 3)]

    @pytest.mark.parametrize("decoded", [0, -1])
    def test_a_record_the_library_refuses_is_none(self, monkeypatch, decoded):
        monkeypatch.setattr(ctypes, "CDLL", lambda path: StandInLibrary(decoded=decoded))
        assert YazConverter()(RECORD, RecordCharset.UTF8) is None

    def test_a_record_the_library_wrote_nothing_for_is_none(self, monkeypatch):
        monkeypatch.setattr(ctypes, "CDLL", lambda path: StandInLibrary(written=None))
        assert YazConverter()(RECORD, RecordCharset.UTF8) is None

    def test_the_library_is_handed_room_past_the_record_it_is_not_told_of(self, library):
        # YAZ reads up to six bytes past a short last field, and seven at the ceiling of its
        # steps if a field terminator alone were refused; the room keeps those reads in this
        # buffer. A plain Python callable, since a C prototype would cut at the first NUL.
        handed: list[tuple[bytes, int]] = []

        def decode(handle: int, record: bytes, size: int, result: Any, length: Any) -> int:
            handed.append((record, size))
            return 0

        library.yaz_marc_decode_buf = decode
        YazConverter()(RECORD, RecordCharset.UTF8)
        [(record, size)] = handed
        assert size == len(RECORD)
        assert record[:size] == RECORD
        assert len(record) - size >= 7
        assert set(record[size:]) == {0}


class TestEachRecordHasItsOwnHandles:
    @pytest.mark.parametrize("charset", list(RecordCharset))
    def test_every_handle_opened_is_freed(self, library, charset):
        YazConverter()(RECORD, charset)
        assert len(library.named("create")) == len(library.named("destroy")) == 1
        assert len(library.named("open")) == len(library.named("close"))

    def test_the_handles_are_freed_when_the_library_refuses_the_record(self, monkeypatch):
        stand_in = StandInLibrary(decoded=-1)
        monkeypatch.setattr(ctypes, "CDLL", lambda path: stand_in)
        YazConverter()(RECORD, RecordCharset.MARC8)
        assert stand_in.named("destroy") == [(11,)]
        assert stand_in.named("close") == [(21,)]

    def test_the_library_is_loaded_once_for_many_records(self, monkeypatch):
        loads: list[str] = []
        stand_in = StandInLibrary()

        def load(path: str) -> StandInLibrary:
            loads.append(path)
            return stand_in

        monkeypatch.setattr(ctypes, "CDLL", load)
        convert = YazConverter()
        convert(RECORD, RecordCharset.UTF8)
        convert(RECORD, RecordCharset.UTF8)
        assert len(loads) == 1


class TestTheCharacterSetReachesTheLibrary:
    def test_utf8_is_read_unconverted(self, library):
        YazConverter()(RECORD, RecordCharset.UTF8)
        assert library.named("open") == []
        assert library.named("iconv") == []

    @pytest.mark.parametrize(
        ("charset", "spelled"), [(RecordCharset.MARC8, b"marc8"), (RecordCharset.ISO5426, b"iso5426")]
    )
    def test_another_set_is_converted_to_utf8_on_the_handle(self, library, charset, spelled):
        YazConverter()(RECORD, charset)
        assert library.named("open") == [(b"utf8", spelled)]
        assert library.named("iconv") == [(11, 21)]

    def test_a_set_the_library_cannot_open_is_unavailable_rather_than_unconverted(self, monkeypatch):
        # Unconverted MARC-8 reads as wrong letters with nothing raised.
        stand_in = StandInLibrary(opens=False)
        monkeypatch.setattr(ctypes, "CDLL", lambda path: stand_in)
        with pytest.raises(iso2709.Unavailable):
            YazConverter()(RECORD, RecordCharset.MARC8)
        assert stand_in.named("decode") == []

    def test_a_set_the_library_cannot_open_is_logged_at_error(self, monkeypatch, caplog):
        # The member is told no cause, so the log is where the install learns of it.
        monkeypatch.setattr(ctypes, "CDLL", lambda path: StandInLibrary(opens=False))
        with caplog.at_level(logging.ERROR, logger="endpaper.iso2709"), pytest.raises(iso2709.Unavailable):
            YazConverter()(RECORD, RecordCharset.MARC8)
        logged = [record.getMessage() for record in caplog.records if record.name == "endpaper.iso2709"]
        assert len(logged) == 1
        assert "marc8" in logged[0]


class TestALibraryThatWillNotLoad:
    @pytest.mark.parametrize("error", [OSError("no such file"), AttributeError("no entry point")])
    def test_it_is_unavailable_and_logged_at_error(self, monkeypatch, caplog, error):
        def refuse(path: str) -> Any:
            raise error

        monkeypatch.setattr(ctypes, "CDLL", refuse)
        with caplog.at_level(logging.ERROR, logger="endpaper.iso2709"), pytest.raises(iso2709.Unavailable):
            YazConverter()(RECORD, RecordCharset.UTF8)
        logged = [record.levelno for record in caplog.records if record.name == "endpaper.iso2709"]
        assert logged == [logging.ERROR]

    def test_the_failure_names_the_loaders_cause(self, monkeypatch):
        def refuse(path: str) -> Any:
            raise OSError("no such file")

        monkeypatch.setattr(ctypes, "CDLL", refuse)
        with pytest.raises(iso2709.Unavailable, match="no such file"):
            YazConverter()(RECORD, RecordCharset.UTF8)
