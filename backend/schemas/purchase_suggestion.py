"""A patron's suggestion of a title to buy: as sent, as the patron reads it, as staff read it (ticket 879)."""

from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field

from enums import SuggestionState
from models import AUTHOR_LINE_MAX, SUGGESTION_NOTE_MAX, TITLE_MAX
from schemas.common import (
    UtcDateTime,
    a_line_or_nothing,
    lines_without_invisible_characters,
    one_line_without_invisible_characters,
)


def _a_title(value: str) -> str:
    """The title as one line without invisible characters, refused where nothing is left.

    Staff read it back and may type it onto a book, so a NUL, an ESC or a line
    break must not reach them.
    """
    text = one_line_without_invisible_characters(value)
    if not text:
        raise ValueError("A title may not be blank.")
    return text


def _a_note(value: str | None) -> str | None:
    """The note's lines without invisible characters, and none where nothing is left."""
    return lines_without_invisible_characters(value or "") or None


class SuggestionIn(BaseModel):
    """What a signed in patron suggests the library buy: a title, and the author and a note if known."""

    title: Annotated[str, Field(min_length=1, max_length=TITLE_MAX), AfterValidator(_a_title)]
    author: Annotated[str | None, Field(max_length=AUTHOR_LINE_MAX), AfterValidator(a_line_or_nothing)] = None
    note: Annotated[str | None, Field(max_length=SUGGESTION_NOTE_MAX), AfterValidator(_a_note)] = None


class OwnSuggestionOut(BaseModel):
    """One suggestion on the patron's own account, with where it stands."""

    id: int
    title: str
    author: str | None = None
    note: str | None = None
    state: SuggestionState
    suggested_at: UtcDateTime
    decided_at: UtcDateTime | None = None
    model_config = {"json_schema_serialization_defaults_required": True}


class OwnSuggestionsOut(BaseModel):
    """The signed in patron's own suggestions, the latest first."""

    suggestions: list[OwnSuggestionOut]


class SuggestionDecisionIn(BaseModel):
    """What staff decide on one suggestion. Never back to `suggested`: that says nobody decided."""

    state: Literal[SuggestionState.ACCEPTED, SuggestionState.ORDERED, SuggestionState.DECLINED]


class SuggestionOut(OwnSuggestionOut):
    """One suggestion as staff read it: the patron named as the fetch inbox names them (Q107).

    The surname, given names and the card's last four; `card_number` is an
    admin's alone. No address and no contact.
    """

    surname: str
    given_names: str | None = None
    card_last_four: str
    card_number: str | None = None
