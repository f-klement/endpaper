"""The admin's view of the texts the server sends, and what a save carries (ticket 920).

Plain text throughout: no field here is rendered as HTML anywhere, and the rule a
text meets is `mail_text.refusal`, answered by the server rather than copied here.
"""

from typing import Annotated, Final

from pydantic import BaseModel, Field

from enums import Locale
from mail_text import MESSAGES, SHARED, TEXT_MAX, Channel
from models import MAIL_TEXT_KEY_MAX
from schemas.common import UtcDateTime

#: The most keys one save or one preview carries: more than the largest card
#: holds, a message's own keys and its shared ones together, which the import holds.
KEYS_PER_SAVE_MAX: Final = 64

if max(len(card) for card in (SHARED, *(m.keys | m.shared for m in MESSAGES.values()))) > KEYS_PER_SAVE_MAX:
    raise RuntimeError("A card holds more keys than one save may carry: raise KEYS_PER_SAVE_MAX")


class MailTextOut(BaseModel):
    """One key in one language: what ships, and the library's text if it saved one.

    `changed` says the shipped text moved since the library saved its own,
    `shipped_then` being the one it saw. `in_use` says a saved text goes out
    when that language is in force. It is false for one today's rule refuses,
    `refusal` naming why; the shipped text goes out instead.
    """

    shipped: str
    override: str | None = None
    shipped_then: str | None = None
    changed: bool = False
    in_use: bool = True
    refusal: str | None = None
    updated_at: UtcDateTime | None = None
    updated_by: str | None = None


class MailTextKeyOut(BaseModel):
    """One key, the placeholders it may and must take, and each language's texts."""

    key: str
    placeholders: list[str]
    required: list[str]
    texts: dict[Locale, MailTextOut]


class MailMessageOut(BaseModel):
    """One message the server sends: its own keys, and the shared keys it also reads."""

    name: str
    channels: list[Channel]
    security: bool
    keys: list[MailTextKeyOut]
    shared: list[str]


class MailTextOrphanOut(BaseModel):
    """A saved text for a key or a language this release does not send. Never used."""

    locale: str
    key: str
    text: str
    updated_at: UtcDateTime


class MailTextsOut(BaseModel):
    """Every message, the shared words card, the orphans, and the language in force."""

    locale: Locale
    messages: list[MailMessageOut]
    shared: list[MailTextKeyOut]
    orphans: list[MailTextOrphanOut]


class MailTextsIn(BaseModel):
    """The library's texts for some keys of one card, saved together or not at all.

    A text equal to the shipped one deletes the saved row rather than storing a copy.
    """

    texts: dict[
        Annotated[str, Field(max_length=MAIL_TEXT_KEY_MAX)],
        Annotated[str, Field(max_length=TEXT_MAX)],
    ] = Field(min_length=1, max_length=KEYS_PER_SAVE_MAX)


class MailPreviewIn(BaseModel):
    """One message to write in `locale`, with `drafts`, the admin's unsaved texts, over the saved ones.

    A draft may be any key the message reads, its own or a shared one, and meets
    the rule a save meets.
    """

    locale: Locale
    message: Annotated[str, Field(max_length=MAIL_TEXT_KEY_MAX)]
    drafts: dict[
        Annotated[str, Field(max_length=MAIL_TEXT_KEY_MAX)],
        Annotated[str, Field(max_length=TEXT_MAX)],
    ] = Field(default_factory=dict, max_length=KEYS_PER_SAVE_MAX)


class MailPreviewOut(BaseModel):
    """The message as it would go out, written with sample values: plain text, never HTML."""

    subject: str
    body: str
