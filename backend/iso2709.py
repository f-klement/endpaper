"""ISO 2709 MARC files: framed and checked here, converted to MARCXML by libyaz.

**A door in front of `marc.read`, not a decoder.** ISO 2709 is a framing and a character
set, not a record model, so what leaves here is MARCXML in the slim namespace and from there
an `.mrc` upload reads exactly the code a MARCXML upload reads. No `decoders.Reader` member
and no second field parser (`docs/decisions.md`, *ISO 2709 read through libyaz*).

**Framing in Python, conversion in libyaz.** A record is cut from the stream by its leader
and checked against the MARC 21 record structure before the library sees a byte of it, so
libyaz never parses a directory this module has not verified. The Z39.50 client already
hands remote ISO 2709 to the same library code in this process; what a file adds is volume
and a caller who chooses every byte, which the checks here answer.

**One bad record costs one record**, as in `marc.read`: a record failing a structural check,
or one the library cannot convert, is yielded as None and its neighbours are kept. **A length
that lies stops the framing**, because the next record starts where this one says it ends and
nothing else marks the boundary: what came before is kept, and what is left is one refusal.

**The library is reached only through `_default_converter`**, as `z3950_yaz` is through
`z3950._default_client`, so the rules here are testable with a fake `Converter` and no YAZ.
"""

from collections.abc import Iterable, Iterator
from typing import BinaryIO, Final, Protocol

from enums import RecordCharset

#: The record terminator, the last byte of every record.
RECORD_TERMINATOR: Final = 0x1D

#: The field terminator, closing the directory and every field.
FIELD_TERMINATOR: Final = 0x1E

#: The shortest record the structure admits: a leader, an empty directory's terminator and
#: the record terminator.
_MIN_RECORD: Final = 24 + 1 + 1

#: The most directory entries one record may carry.
#:
#: A 99,999 byte record, the most its five digit length can say, holds at most 8,331 entries.
#: 1,000 is far past any catalogue record and bounds the XML the converter writes for one.
MAX_FIELDS: Final = 1_000

#: What may stand between records, or follow the last, and is not a record: line ends some
#: tools write after each record, and the DOS end of file byte.
_TRAILING: Final = b" \t\r\n\x1a"

#: A directory entry: a tag, the field's length and its start in the data area.
_ENTRY: Final = 12


class Unavailable(Exception):
    """The converter cannot run on this server, which is about the install and not the file."""


class TooManyRecords(Exception):
    """The stream frames more records than `converted` was told to read."""


class Converter(Protocol):
    """Turns one checked ISO 2709 record into MARCXML.

    `iso2709_yaz.YazConverter` is the one shipped. A fake is all a test of the framing needs.
    """

    def __call__(self, record: bytes, charset: RecordCharset) -> bytes | None:
        """One MARCXML `record` element in UTF-8, read from `charset`, or None where the
        library could not convert it. Raises `Unavailable` when the library will not load."""
        ...


def _default_converter() -> Converter:
    """The converter: `iso2709_yaz.YazConverter`.

    Imported here rather than at module scope so that this module can be imported, and every
    rule in it tested, on a machine with no YAZ installed. Building the converter loads
    nothing either: the library is read at its first record.
    """
    from iso2709_yaz import YazConverter

    return YazConverter()


def sniff(content: bytes) -> bool:
    """Whether `content` starts with an ISO 2709 record: five digits saying a length, and the
    record terminator at the byte that length names."""
    head = content[:5]
    if not (head.isascii() and head.isdigit()):
        return False
    return _MIN_RECORD <= int(head) <= len(content) and content[int(head) - 1] == RECORD_TERMINATOR


def converted(
    stream: BinaryIO,
    charset: RecordCharset | None = None,
    converter: Converter | None = None,
    most: int | None = None,
) -> Iterator[bytes | None]:
    """Each record of `stream` as MARCXML, in order, or None for a record refused.

    `charset` overrides what each record's leader/09 says, because vendors are known to send
    UTF-8 under a blank leader/09. None reads the leader: `a` is UTF-8 and anything else is
    MARC-8, the MARC 21 default.

    **`most` is checked before the library sees a record**: the stream is framed whole first,
    which calls no library, and more than `most` records, a framing refusal counted as one,
    raises `TooManyRecords` at the first record asked for. Converting first would spend the
    work the cap bounds. A framed record is a copy of its bytes in the stream, so the list
    costs at most the stream's own size again.
    """
    records = list(framed(stream))
    if most is not None and len(records) > most:
        raise TooManyRecords(most)
    yield from each_converted(records, charset, converter)


def each_converted(
    records: Iterable[bytes | None], charset: RecordCharset | None = None, converter: Converter | None = None
) -> Iterator[bytes | None]:
    """Each framed record as MARCXML, or None for one refused, converted as it is reached.

    `converted` over records already framed, with no cap: a record set's file is framed and
    counted once before it is read (`marc.count_set_records`), then read lazily from where its
    load stopped, so a 256 MiB file is never held as a list of its records.
    """
    convert = converter or _default_converter()
    for record in records:
        if record is None or _refusal(record) is not None:
            yield None
        else:
            yield convert(record, charset or _declared(record))


def _declared(record: bytes) -> RecordCharset:
    """The set leader/09 declares: `a` is UCS, and blank, the MARC 21 default, is MARC-8."""
    return RecordCharset.UTF8 if record[9:10] == b"a" else RecordCharset.MARC8


def framed(stream: BinaryIO) -> Iterator[bytes | None]:
    """Each record cut from `stream` by its own length, or one None where the framing fails,
    which ends it."""
    while (record := _cut(stream)) != b"":
        yield record
        if record is None:
            return


def _cut(stream: BinaryIO) -> bytes | None:
    """The next record, None where its length or terminator lies, or empty at the end."""
    first = _past_line_ends(stream)
    if first == b"":
        return b""
    head = first + stream.read(4)
    if not (head.isascii() and head.isdigit()) or int(head) < _MIN_RECORD:
        return None
    record = head + stream.read(int(head) - 5)
    if len(record) < int(head) or record[-1] != RECORD_TERMINATOR:
        return None
    return record


def _past_line_ends(stream: BinaryIO) -> bytes:
    """The first byte of `stream` that is not `_TRAILING`, or empty at its end.

    **Before every record, not only after the last**: some exporters end each record with a
    line end, and without this skip the second record's length reads as `\\n0012`, which
    refuses it and ends the framing with one record read.
    """
    while (byte := stream.read(1)) and byte in _TRAILING:
        pass
    return byte


def _refusal(record: bytes) -> str | None:
    """Why a framed record breaks the MARC 21 record structure, or None where it does not.

    Its length and terminator are `framed`'s; every check here is on bytes the record holds.
    """
    return _leader_refusal(record) or _directory_refusal(record)


def _leader_refusal(record: bytes) -> str | None:
    """Why the leader does not describe a MARC 21 record of this length."""
    leader = record[:24]
    if leader[10:12] != b"22" or leader[20:24] != b"4500":
        return "the leader's counts or entry map are not MARC 21's"
    base = leader[12:17]
    if not (base.isascii() and base.isdigit()) or not 24 < int(base) < len(record):
        return "the base address is not inside the record"
    # The alignment is also implied by the entry checks, since a base off an entry boundary
    # puts the directory's terminator inside an entry; kept so this check stands without them.
    if (int(base) - 25) % _ENTRY or record[int(base) - 1] != FIELD_TERMINATOR:
        return "the directory does not end where the base address says"
    return None


def _directory_refusal(record: bytes) -> str | None:
    """Why the directory, which `_leader_refusal` has bounded, does not describe the fields."""
    base = int(record[12:17])
    if (base - 25) // _ENTRY > MAX_FIELDS:
        return f"more than {MAX_FIELDS} fields"
    for offset in range(24, base - 1, _ENTRY):
        problem = _entry_refusal(record, record[offset : offset + _ENTRY], base)
        if problem is not None:
            return problem
    return None


def _entry_refusal(record: bytes, entry: bytes, base: int) -> str | None:
    """Why one directory entry does not describe a field inside the data area."""
    tag, length, start = entry[:3], entry[3:7], entry[7:12]
    if not (tag.isascii() and tag.isalnum()):
        return "a directory entry's tag is not three letters or digits"
    if not (_ascii_digits(length) and _ascii_digits(start)):
        return "a directory entry's length or start is not digits"
    end = base + int(start) + int(length)
    # The data area ends before the record terminator, so a field may not reach it.
    if int(length) < 1 or end > len(record) - 1 or record[end - 1] != FIELD_TERMINATOR:
        return "a field does not end inside the record with a field terminator"
    return None


def _ascii_digits(field: bytes) -> bool:
    """Whether a directory entry's number field holds ASCII digits only."""
    return field.isascii() and field.isdigit()
