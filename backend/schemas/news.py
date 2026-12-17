"""Library news as an admin writes it and as a reader sees it (ticket 884)."""

from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field

from models import NEWS_BODY_MAX, NEWS_TITLE_MAX
from schemas.common import (
    UtcDateTime,
    lines_without_invisible_characters,
    one_line_without_invisible_characters,
)


def _a_title(value: str) -> str:
    """One line, refused where nothing is left once it is tidied."""
    text = one_line_without_invisible_characters(value)
    if not text:
        raise ValueError("A news item needs a title.")
    return text


def _a_body(value: str) -> str:
    """Lines kept as the admin wrote them, refused where nothing is left."""
    text = lines_without_invisible_characters(value)
    if not text:
        raise ValueError("A news item needs some text.")
    return text


class NewsItemIn(BaseModel):
    """A news item, new or edited whole: its headline, its text, and whether
    the Lectern shows it too (off by default, owner Q402)."""

    title: Annotated[str, Field(min_length=1, max_length=NEWS_TITLE_MAX), AfterValidator(_a_title)]
    body: Annotated[str, Field(min_length=1, max_length=NEWS_BODY_MAX), AfterValidator(_a_body)]
    on_lectern: bool = False


class NewsItemOut(BaseModel):
    """One news item as the admin's list shows it."""

    id: int
    title: str
    body: str
    on_lectern: bool
    published_at: UtcDateTime


class PublicNewsItemOut(BaseModel):
    """One news item as a reader sees it, on the public catalogue or a Lectern.

    **No `on_lectern`**: where an item shows is the admin's business, and the
    route a reader asks already answers only what belongs there.
    """

    id: int
    title: str
    body: str
    published_at: UtcDateTime
