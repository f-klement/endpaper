"""A patron's due dates as an iCalendar document (RFC 5545), for a calendar app to subscribe to.

`routers/patron.py` serves it at an address holding a secret
(`patron_access.open_feed`), because a calendar app cannot sign in; this module
is what the document says, and reads nothing.

**One all day event per loan, on the day it falls due where the library is**:
a due time to the second is the desk's business, and an event at a time would
land in the night for a patron in another zone. Transparent, so a due date
never shows the patron as busy. Its `UID` stays with the loan, so a renewal
moves the event in the calendar rather than adding a second.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Final

MEDIA_TYPE: Final = "text/calendar; charset=utf-8"

#: How often a calendar app is asked to fetch again, read by those that read
#: either property. A renewal or a return shows within it.
REFRESH: Final = "PT6H"

#: RFC 5545 section 3.1: a content line longer than this many octets is folded.
_LINE_OCTETS: Final = 75


@dataclass(frozen=True)
class Due:
    """One loan's event: who it is, the day, and what the calendar shows."""

    uid: str
    on: date
    summary: str


def document(dues: Iterable[Due], *, name: str, stamp: datetime) -> str:
    """The calendar holding `dues`, called `name` where a name is given.

    `stamp` is the naive UTC moment the document is made, every event's `DTSTAMP`.
    """
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Endpaper//Due dates//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"REFRESH-INTERVAL;VALUE=DURATION:{REFRESH}",
        f"X-PUBLISHED-TTL:{REFRESH}",
    ]
    if name:
        lines.append(f"X-WR-CALNAME:{_text(name)}")
    when = stamp.strftime("%Y%m%dT%H%M%SZ")
    for due in dues:
        lines += [
            "BEGIN:VEVENT",
            f"UID:{_text(due.uid)}",
            f"DTSTAMP:{when}",
            f"DTSTART;VALUE=DATE:{due.on:%Y%m%d}",
            f"DTEND;VALUE=DATE:{due.on + timedelta(days=1):%Y%m%d}",
            f"SUMMARY:{_text(due.summary)}",
            "TRANSP:TRANSPARENT",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "".join(f"{_folded(line)}\r\n" for line in lines)


def _text(value: str) -> str:
    """`value` as a TEXT value: a backslash, a semicolon and a comma escaped, a line break as `\\n`."""
    escaped = value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")
    return escaped.replace("\r\n", "\\n").replace("\r", "\\n").replace("\n", "\\n")


def _folded(line: str) -> str:
    """`line` folded at `_LINE_OCTETS`, never inside a character's UTF-8 bytes.

    A continuation starts with a space, which counts toward its own line's octets.
    """
    parts: list[str] = []
    current = ""
    used = 0
    for character in line:
        size = len(character.encode())
        if used + size > _LINE_OCTETS:
            parts.append(current)
            current, used = " ", 1
        current += character
        used += size
    parts.append(current)
    return "\r\n".join(parts)
