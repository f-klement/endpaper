"""The ISO 2709 converter: a `ctypes` binding to YAZ's MARC code in the `libyaz` the image ships.

**No module outside `iso2709.py` may import it**, so the library is behind one function,
`iso2709._default_converter`, and a test holds it there. It never imports `z3950_yaz`: the
two bindings share only `libyaz.py`.

**One record per call, with its own handles.** `yaz_marc_decode_buf` reads one record and
writes it as MARCXML into a buffer the handle owns, so each call creates the handle, copies
the result out and destroys it. Nothing is shared between calls, so the converter is safe on
whichever worker thread an import runs.

Every record handed here has passed `iso2709`'s structural checks; the library never parses
a directory Python has not verified.
"""

import ctypes
import logging
from typing import Any, Final

from enums import RecordCharset
from iso2709 import Unavailable
from libyaz import Signature, load, not_loaded

logger = logging.getLogger("endpaper.iso2709")

#: `YAZ_MARC_MARCXML` in `yaz/marcdisp.h`: write MARCXML in the MARC21 slim namespace.
_MARCXML: Final = 3

#: NUL bytes handed past the record's end and never counted in the length the library is told.
#:
#: **YAZ 5.38.1's ISO 2709 reader reads past a short last field.** For a `00X` field it peeks
#: two bytes after the indicators, and over a data field's indicators it steps a character at
#: a time, each step reading up to four bytes, neither bounded by the field
#: (`marc_read_iso2709.c` and `cdata_one_character` at that tag, read 2026-12-15). A field of
#: one byte just before the record terminator so reads up to six bytes past the record, which
#: `iso2709`'s checks admit, since an empty field is a field. Eight bytes keep every such read
#: inside memory this process owns. Remove it only for a YAZ that bounds those reads.
_PADDING: Final = b"\0" * 8

#: The library's name for each set a record is read from. UTF-8 is read unconverted.
#:
#: **The spellings `z3950_yaz._RENDER` measured against the library**, which a ZOOM render
#: hands to the same `yaz_iconv_open`. The image smoke test converts a record from each.
_FROM: Final[dict[RecordCharset, bytes]] = {
    RecordCharset.MARC8: b"marc8",
    RecordCharset.ISO5426: b"iso5426",
}

#: Every entry point this binds, with its return type and its arguments.
#:
#: **The result of `yaz_marc_decode_buf` is read with `string_at` and its size**, not as a
#: `c_char_p`, which ctypes would cut at the first NUL. At module scope so a test can read it
#: with no library present.
SIGNATURES: Final[tuple[Signature, ...]] = (
    ("yaz_marc_create", ctypes.c_void_p, []),
    ("yaz_marc_destroy", None, [ctypes.c_void_p]),
    ("yaz_marc_xml", None, [ctypes.c_void_p, ctypes.c_int]),
    ("yaz_marc_iconv", None, [ctypes.c_void_p, ctypes.c_void_p]),
    ("yaz_iconv_open", ctypes.c_void_p, [ctypes.c_char_p, ctypes.c_char_p]),
    ("yaz_iconv_close", ctypes.c_int, [ctypes.c_void_p]),
    (
        "yaz_marc_decode_buf",
        ctypes.c_int,
        [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_size_t),
        ],
    ),
)


class YazConverter:
    """`iso2709.Converter` over YAZ's MARC code, loading the library at its first record."""

    def __init__(self) -> None:
        self._lib: Any = None

    def _load(self) -> Any:
        if self._lib is None:
            try:
                self._lib = load(SIGNATURES)
            except (OSError, AttributeError) as error:
                message = f"ISO 2709 {not_loaded(error)}"
                logger.error("The ISO 2709 converter could not start: %s", message)
                raise Unavailable(message) from error
        return self._lib

    def __call__(self, record: bytes, charset: RecordCharset) -> bytes | None:
        lib = self._load()
        converter = _iconv(lib, charset)
        handle = lib.yaz_marc_create()
        try:
            lib.yaz_marc_xml(handle, _MARCXML)
            if converter:
                lib.yaz_marc_iconv(handle, converter)
            return _decoded(lib, handle, record)
        finally:
            # The handle owns the result, so it is copied out above before this frees it.
            if converter:
                lib.yaz_iconv_close(converter)
            lib.yaz_marc_destroy(handle)


def _iconv(lib: Any, charset: RecordCharset) -> int | None:
    """A converter from `charset` to UTF-8, or None for UTF-8 itself.

    **A set the library cannot open is the install's fault, not the record's**, so it raises
    rather than converting nothing: unconverted MARC-8 reads as wrong letters with no error.
    """
    if charset not in _FROM:
        return None
    converter = lib.yaz_iconv_open(b"utf8", _FROM[charset])
    if not converter:
        message = f"The ISO 2709 converter cannot read {charset.value} on this server."
        # Logged here because the member's answer names no cause, as a failed load is.
        logger.error("The ISO 2709 converter could not start: %s", message)
        raise Unavailable(message)
    return int(converter)


def _decoded(lib: Any, handle: int, record: bytes) -> bytes | None:
    """The record as the handle writes it, or None where the library refused it."""
    result = ctypes.c_void_p()
    size = ctypes.c_size_t(0)
    padded = record + _PADDING
    if lib.yaz_marc_decode_buf(handle, padded, len(record), ctypes.byref(result), ctypes.byref(size)) <= 0:
        return None
    if not result.value:
        return None
    return ctypes.string_at(result.value, size.value)
