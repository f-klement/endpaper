"""What an admin sends and reads about the library's Readium LCP servers.

**Experimental: verified against the test profile only.** `routers/lcp.py` serves
these in library mode alone. The password is written and never read back:
`LcpSettingsOut` says only whether one is stored.
"""

import re
from typing import Annotated, Final, Literal, Self

from pydantic import AfterValidator, BaseModel, Field, model_validator

from enums import LcpServerVersion
from models import LCP_CONTENT_ID_MAX
from schemas.common import RowIdField

#: The longest address or provider URI accepted; a longer one is a paste.
URI_MAX: Final = 2048
#: The longest username or password accepted.
CREDENTIAL_MAX: Final = 255

#: An absolute URI: a scheme, a colon, then no whitespace. A provider is a URI
#: and need not be a web address (`urn:` is one).
_ABSOLUTE_URI: Final = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:\S+")


def _a_server_address(value: str) -> str:
    """The address trimmed and without a trailing `/`, since the client appends its own paths.

    **Its scheme, user name, query and fragment are refused in `routers/lcp.py`**,
    by `fetch.typed_address`, which sits above this layer.
    """
    return value.strip().rstrip("/")


def _a_provider(value: str) -> str:
    value = value.strip()
    if value and not _ABSOLUTE_URI.fullmatch(value):
        raise ValueError("Enter an absolute URI, such as https://library.example.org.")
    return value


def _a_username(value: str) -> str:
    """One line with no colon: basic auth ends a username at the first colon."""
    value = value.strip()
    if ":" in value or not value.isprintable():
        raise ValueError("A user name holds no colon and no control character.")
    return value


def _a_password(value: str) -> str:
    if not value.isprintable():
        raise ValueError("A password holds no control character.")
    return value


ServerAddress = Annotated[str, Field(max_length=URI_MAX), AfterValidator(_a_server_address)]


class LcpSettingsIn(BaseModel):
    """The LCP settings, written whole but for the password.

    Experimental: verified against the test profile only. An empty field is a
    clear, and LCP stays unconfigured until every field it needs is filled.
    `password` absent keeps the stored one, and "" clears it. **A v2 server
    answers status at its own address**, so `status_server_url` is refused for
    it rather than stored and ignored.
    """

    version: LcpServerVersion | None = None
    license_server_url: ServerAddress = ""
    status_server_url: ServerAddress = ""
    username: Annotated[str, Field(max_length=CREDENTIAL_MAX), AfterValidator(_a_username)] = ""
    password: Annotated[str, Field(max_length=CREDENTIAL_MAX), AfterValidator(_a_password)] | None = None
    provider_uri: Annotated[str, Field(max_length=URI_MAX), AfterValidator(_a_provider)] = ""

    @model_validator(mode="after")
    def _v2_has_no_status_address(self) -> Self:
        if self.version is LcpServerVersion.V2 and self.status_server_url:
            raise ValueError("A v2 server answers status at its own address; leave the Status Server empty.")
        return self


class LcpSettingsOut(BaseModel):
    """The LCP settings as stored, without the password, and whether LCP is configured.

    Experimental: verified against the test profile only. `configured` is
    `lcp.servers` answering: every field filled, in library mode.
    """

    version: LcpServerVersion | None
    license_server_url: str
    status_server_url: str
    username: str
    has_password: bool
    #: Stored under a key this deployment cannot open, so it has to be entered
    #: again; LCP reads as unconfigured meanwhile.
    password_unreadable: bool
    provider_uri: str
    configured: bool


class LcpProbeOut(BaseModel):
    """How the servers answered a test: every one answered, credentials refused,
    unreachable, or an answer this client cannot read.
    """

    outcome: Literal["answered", "refused", "unreachable", "unexpected"]


#: A content id as `lcpencrypt` assigns one (a UUID) or a library imposes one:
#: letters, digits and `._:-`, starting with a letter or digit, so neither `.`
#: nor `..` reaches the License Server as a path segment.
ContentId = Annotated[
    str, Field(min_length=1, max_length=LCP_CONTENT_ID_MAX, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")
]


class LcpContentIn(BaseModel):
    """The LCP content id an admin links a lendable file to."""

    content_id: ContentId


class LcpNotificationIn(BaseModel):
    """What `lcpencrypt -notify` posts once it has encrypted a file: its CMS message.

    Only `uuid`, the content id, is read. The title, description and the rest
    are the publication's metadata, which the Book already holds, and are
    ignored.
    """

    uuid: ContentId


class LcpLinkOut(BaseModel):
    """The Book a file belongs to and the LCP content id it is now linked to."""

    book_id: RowIdField
    content_id: str
