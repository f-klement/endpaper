"""What a patron import reports (`patron_import`): admin only, like every patron route."""

from pydantic import BaseModel, Field

from patron_import import RowRefusal


class PatronImportRefusedOut(BaseModel):
    """One row not imported, by its spreadsheet row number, the header being row 1.

    `reason`: `invalid` where the registration form would refuse the row, its
    `fields` naming the columns at fault; `taken`, `withdrawn` or `copy_shaped`
    for a card number the form would refuse; `repeated` for a card an earlier
    row of the file carries; `unmapped_category` for a category code the
    mapping sent names no category for, quoted in `category_code`.
    `card_number` is the row's card, where it had one.
    """

    row: int = Field(ge=2)
    reason: RowRefusal
    card_number: str | None
    fields: list[str]
    category_code: str | None
    model_config = {"from_attributes": True}


class PatronImportOut(BaseModel):
    """What one file did. `cards_issued` counts the patrons whose row had no
    card number and were issued one; `possible_duplicates` lists the rows
    imported that may repeat a patron, by the same name or email address;
    `ignored_columns` the headers no field is read from."""

    imported: int = Field(ge=0)
    cards_issued: int = Field(ge=0)
    refused: list[PatronImportRefusedOut]
    possible_duplicates: list[int]
    ignored_columns: list[str]
    model_config = {"from_attributes": True}


class PatronImportCodeOut(BaseModel):
    """One distinct category code in the file. `rows` counts the rows carrying
    it; `named_category_id` is the current category whose name the code is,
    case folded, which the dialog preselects, or null where none is."""

    category_code: str
    rows: int = Field(ge=1)
    named_category_id: int | None
    model_config = {"from_attributes": True}


class PatronImportPreviewOut(BaseModel):
    """What a file holds, read and not stored: its rows, and each category
    code in it, in the order the file first carries it, for the librarian to
    map to a category. No code is listed outside library mode."""

    rows: int = Field(ge=0)
    codes: list[PatronImportCodeOut]
    model_config = {"from_attributes": True}
