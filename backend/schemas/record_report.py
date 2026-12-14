"""A patron's report of a problem with a catalogue record, as sent and as staff read it (ticket 887)."""

from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field

from models import RECORD_REPORT_MAX
from schemas.common import RowIdField, UtcDateTime


def _a_report(value: str) -> str:
    """The text trimmed at both ends, refused where nothing is left."""
    text = value.strip()
    if not text:
        raise ValueError("A report may not be blank.")
    return text


class RecordReportIn(BaseModel):
    """What a signed in patron says is wrong with the record of a copy the catalogue showed them."""

    book_id: RowIdField
    body: Annotated[str, Field(min_length=1, max_length=RECORD_REPORT_MAX), AfterValidator(_a_report)]


class RecordReportOut(BaseModel):
    """One report on the Maintain page: the copy, what the patron said, and who said it.

    **Names by Q107**, as the fetch inbox's `PickupInboxEntryOut`: the
    patron's surname, given names and the card's last four; `card_number` is
    an admin's alone. No address and no contact.
    """

    id: int
    book_id: int
    title: str
    author: str | None = None
    body: str
    reported_at: UtcDateTime
    surname: str
    given_names: str | None = None
    card_last_four: str
    card_number: str | None = None
    model_config = {"json_schema_serialization_defaults_required": True}


class ExportRecordReportOut(BaseModel):
    """One report a patron sent and staff have not yet marked done, in the export of that patron."""

    id: int
    book_id: int
    body: str
    reported_at: UtcDateTime
