"""A loan of a file, as its borrower and the staff read it, and the loan period."""

from pydantic import BaseModel, Field

from enums import DigitalLoanStatus
from models import LOAN_PERIOD_MAX_DAYS
from schemas.common import RowIdField, UtcDateTime


class DigitalLoanOut(BaseModel):
    """One loan of a Book's file.

    `status` is read against the clock at the request: a loan past `ends_at`
    is `expired` with nothing having run. `ends_soon` is the in app notice
    that an active loan ends within a day. `download_path` is the signed
    download link, given to the borrower alone while it is open: until
    `link_ends_at` and for `downloads_left` more downloads.
    """

    id: RowIdField
    book_id: RowIdField
    title: str
    borrower: str
    started_at: UtcDateTime
    ends_at: UtcDateTime
    given_back_at: UtcDateTime | None
    status: DigitalLoanStatus
    ends_soon: bool
    download_path: str | None
    downloads_left: int
    link_ends_at: UtcDateTime


class DigitalLoanRule(BaseModel):
    """How many days a new loan of a file runs. A running loan keeps its end."""

    loan_days: int = Field(ge=1, le=LOAN_PERIOD_MAX_DAYS)
