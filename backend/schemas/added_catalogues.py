"""The catalogues an admin typed, as the settings screen sends and reads them."""

from typing import Literal

from pydantic import BaseModel, Field

import targets
from decoders import Reader
from enums import RecordCharset, Transport
from models import (
    TARGET_BASE_URL_MAX,
    TARGET_INDEX_MAX,
    TARGET_LABEL_MAX,
    TARGET_RECORD_SCHEMA_MAX,
    TARGET_SRU_VERSION_MAX,
)
from schemas.common import UtcDateTime

# The shortest timeout a typed catalogue may ask for is a fork's: the table
# refuses only zero and below, and a strict bound would publish as
# `exclusiveMinimum`, a keyword the frontend's schema readers refuse rather than
# model. One constant, so the two screens cannot drift apart.
from schemas.settings import TIMEOUT_FLOOR_SECONDS


class AddedCatalogueIn(BaseModel):
    """A catalogue to add. `added.TypedTarget` says which fields are fixed rather than chosen.

    **The bounds here are the table's**, the timeout's floor apart, so an oversize field is a 422 before
    anything resolves; what fits and is still wrong is a 400 from `added`.
    """

    label: str = Field(min_length=1, max_length=TARGET_LABEL_MAX)
    base_url: str = Field(min_length=1, max_length=TARGET_BASE_URL_MAX)
    transport: Literal[Transport.SRU, Transport.Z3950]
    reader: Reader
    timeout_seconds: float = Field(ge=TIMEOUT_FLOOR_SECONDS, le=targets.TIMEOUT_CEILING_SECONDS)
    lookup_records: int = Field(default=1, ge=1, le=5)
    retries_as_isbn10: bool = False
    sru_version: str = Field(default="", max_length=TARGET_SRU_VERSION_MAX)
    query_language: targets.QueryLanguage | None = None
    record_schema: str = Field(default="", max_length=TARGET_RECORD_SCHEMA_MAX, pattern=r"^[A-Za-z0-9._-]*$")
    isbn_index: str = Field(default="", max_length=TARGET_INDEX_MAX)
    record_charset: RecordCharset | None = None


class AddedCatalogueSwitch(BaseModel):
    """Switch a typed catalogue on or off. On reruns the address checks."""

    enabled: bool


class AddedCatalogueOut(BaseModel):
    """One typed catalogue: its key, what the admin chose, and whether it is asked.

    **The reader and the query language as stored text, not as their enums**: the
    table has no CHECK on either, so a row restored from an archive can hold a
    value this build does not know, and the list must still show it.
    """

    key: str
    label: str
    enabled: bool
    added_at: UtcDateTime
    base_url: str
    transport: Transport
    reader: str
    timeout_seconds: float
    lookup_records: int
    retries_as_isbn10: bool
    sru_version: str
    query_language: str | None
    record_schema: str
    isbn_index: str
    record_charset: RecordCharset | None
