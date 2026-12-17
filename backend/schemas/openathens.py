"""What an admin sends and reads about the library's OpenAthens connector, and what a patron's page posts.

**Experimental: verified against OpenAthens' documentation only.**
`routers/openathens.py` serves these in library mode alone. The API key is
written and never read back: `OpenAthensSettingsOut` says only whether one is
stored. The pseudonym key is never sent or taken at all.
"""

from typing import Annotated, Final

from pydantic import AfterValidator, BaseModel, Field

#: The longest Connection URI accepted; a longer one is a paste.
URI_MAX: Final = 2048
#: The longest connection id or API key accepted.
KEY_MAX: Final = 255
#: The longest `returnData` relayed. OpenAthens signs and packs it; it is
#: opaque here, and a longer one is not what OpenAthens sent.
RETURN_DATA_MAX: Final = 8192


def _one_line(value: str) -> str:
    value = value.strip()
    if not value.isprintable():
        raise ValueError("Enter it on one line, as OpenAthens shows it.")
    return value


OneLine = Annotated[str, Field(max_length=KEY_MAX), AfterValidator(_one_line)]


class OpenAthensSettingsIn(BaseModel):
    """The connector's settings, written whole but for the API key.

    Experimental: verified against OpenAthens' documentation only. An empty
    field is a clear. `api_key` absent keeps the stored one, and "" clears it.
    The Connection URI is refused unless it is OpenAthens' own session address.
    """

    connection_uri: Annotated[str, Field(max_length=URI_MAX)] = ""
    connection_id: OneLine = ""
    api_key: OneLine | None = None


class OpenAthensSettingsOut(BaseModel):
    """The connector's settings as stored, without the API key, and whether it is configured.

    Experimental: verified against OpenAthens' documentation only.
    `configured` is `openathens.connection_in_force` answering: every field filled, in
    library mode.
    """

    connection_uri: str
    connection_id: str
    has_api_key: bool
    #: Stored under a key this deployment cannot open, so it has to be entered
    #: again; OpenAthens reads as unconfigured meanwhile.
    api_key_unreadable: bool
    #: Drawn under a key this deployment cannot open, after a restore onto
    #: another machine. **The next API key saved draws a new one, and every
    #: patron then reaches OpenAthens as a new account**, losing what a
    #: publisher keeps against the old one; the card warns before that save.
    pseudonym_key_unreadable: bool
    configured: bool


class OpenAthensSessionIn(BaseModel):
    """The `returnData` OpenAthens sent the patron's page with, relayed unread."""

    return_data: Annotated[str, Field(min_length=1, max_length=RETURN_DATA_MAX)]


class OpenAthensSessionOut(BaseModel):
    """Where the patron's browser goes next: OpenAthens' session initiator, an https address."""

    session_initiator_url: str
