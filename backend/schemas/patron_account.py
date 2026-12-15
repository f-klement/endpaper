"""What the desk sends and reads about a patron's account, and what a patron sends to join.

`patron_access.py` holds the rules. **A code's plaintext is served by
`PatronCodeOut` alone**, the response of the request that issued it, and no
model carries a code's digest or a password hash: `tests/test_patron_access.py`
sweeps every model for both.
"""

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from enums import CodeDelivery, PasswordSetVia, PatronCodePurpose
from models import PATRON_USERNAME_MAX, PATRON_USERNAME_MIN, VALIDATION_CALLER_NAME_MAX
from schemas.common import RowIdField, UtcDateTime, one_line_without_invisible_characters
from schemas.user import MAX_PASSWORD_BYTES, MIN_PASSWORD_LENGTH

#: What a patron's username may look like: ASCII letters and
#: digits, with a dot, an underscore or a hyphen between them. ASCII so lower
#: casing never changes a length, and so two names that look alike are not two
#: accounts.
USERNAME_PATTERN = r"^[A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)*$"

#: The longest code a patron may send. A code is twelve characters in three
#: groups; this leaves room for spaces typed between them and nothing more.
CODE_MAX = 32

#: The longest card number or username the validation door reads, over HTTP
#: (`user`) and SIP2 (`AA`) alike: either is shorter, and this leaves room for
#: the spaces a form lets a patron type around one.
VALIDATION_USER_MAX = 64

#: The longest caller secret the validation door reads, over HTTP (`secret`)
#: and SIP2 (`CO`) alike. One `patron_access.add_caller` makes is 43 characters.
VALIDATION_SECRET_MAX = 128


def _fits_bcrypt(value: str) -> str:
    """Refuse a password bcrypt would cut short, counted in bytes rather than characters."""
    if len(value.encode()) > MAX_PASSWORD_BYTES:
        raise ValueError(f"A password may be at most {MAX_PASSWORD_BYTES} bytes.")
    return value


#: Trimmed before the length and the pattern are asked, and lower cased after
#: them, so `Anna` and `anna ` are the one name the unique index sees. Pydantic
#: asks the pattern of the value before `to_lower` would apply, measured.
PatronUsername = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=PATRON_USERNAME_MIN,
        max_length=PATRON_USERNAME_MAX,
        pattern=USERNAME_PATTERN,
    ),
    AfterValidator(str.lower),
]
NewPassword = Annotated[
    str, Field(min_length=MIN_PASSWORD_LENGTH, max_length=MAX_PASSWORD_BYTES), AfterValidator(_fits_bcrypt)
]


class PatronInvite(BaseModel):
    """The desk sending a patron a code, an invite or a reset.

    By mail to the record's address, or on a printed slip.
    """

    delivery: CodeDelivery


class PatronCodeOut(BaseModel):
    """The code just issued, an invite or a reset. **The only model that carries a code's plaintext.**

    `invite_code` and `join_link` are null for a mailed code: it went to the
    patron's mailbox, and the desk has no use for it. The names are the
    invite's, which came first; a reset's code and page ride in them too.
    """

    purpose: PatronCodePurpose
    delivery: CodeDelivery
    expires_at: UtcDateTime
    invite_code: str | None = None
    #: The page that takes this code, with it filled in, when the library's web address is set.
    join_link: str | None = None


class PatronAccountOut(BaseModel):
    """A patron's account as the desk reads it: no hash, ever."""

    username: str
    created_at: UtcDateTime
    last_sign_in_at: UtcDateTime | None = None
    password_set_at: UtcDateTime
    password_set_via: PasswordSetVia


class PatronCodeStateOut(BaseModel):
    """A code still waiting to be used, as the desk reads it: never the code."""

    purpose: PatronCodePurpose
    delivery: CodeDelivery
    expires_at: UtcDateTime


class PatronJoin(BaseModel):
    """A patron redeeming an invite: the code, the username they choose, and the password twice."""

    code: Annotated[str, Field(min_length=1, max_length=CODE_MAX)]
    username: PatronUsername
    password: NewPassword
    password_again: NewPassword

    @model_validator(mode="after")
    def _the_two_agree(self) -> Self:
        """The two passwords match, so a typo is caught before it is the only way in."""
        if self.password != self.password_again:
            raise ValueError("The two passwords differ.")
        return self


class PatronJoinedOut(BaseModel):
    """The account just opened: the username, for the page to greet them by."""

    username: str


class PatronSignIn(BaseModel):
    """A patron signing in.

    **No password policy and no name pattern**, for `LoginRequest`'s reason: a
    422 for the shape of a name or a password is a second answer beside the one
    every failure gets.
    """

    username: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=PATRON_USERNAME_MAX)
    ]
    password: Annotated[str, Field(min_length=1, max_length=MAX_PASSWORD_BYTES)]


class PatronSignedInOut(BaseModel):
    """A patron's session token, for the `/api/patron` routes and nothing else."""

    access_token: str
    token_type: str = "bearer"  # noqa: S105  the OAuth token type, not a secret


class PatronMeOut(BaseModel):
    """What a signed in patron is told about themselves: the patron's column of the record.

    **Their names, the card's last four, and nothing of the contact details**:
    a Lectern stands in a public room, and the home page is the same
    component, so contact is on `PatronContactOut`, which a Lectern never
    reaches. When and how the password was last set, so a reset the patron
    did not ask for is visible to them. Never the category's name, the fee
    mark or a staff note, which are the desk's column.

    `valid_until` is the registration's end, only where the library prints it on
    cards (owner, Q57) and the registration has one; null otherwise.
    """

    first_name: str
    surname: str
    given_names: str | None = None
    #: The card number's last four, as the desk reads it (Q107); never the whole,
    #: so null on a card too short for four to leave most of it unsaid.
    card_last_four: str | None = None
    password_set_at: UtcDateTime
    password_set_via: PasswordSetVia
    valid_until: date | None


class PatronLibraryCardOut(BaseModel):
    """The patron's whole card number and its bars, for the desk to scan off their phone.

    **At home alone**: a Lectern stands in a public room, and a whole number
    on a screen there lets anyone request in its holder's name, so `/me`
    sends the last four and this route refuses a Lectern's session.
    """

    card_number: str
    #: Widths in modules of the Code 128 bars and the spaces between them, a
    #: bar first (`labels.code128_runs`). The quiet zones are the drawer's.
    bars: list[int]


class PatronDueFeedOut(BaseModel):
    """Whether the patron has a due dates feed, and its address in the one answer that opens it."""

    on: bool
    #: The feed's path, its secret in it, in the answer that opened it and
    #: never again: the server keeps a digest. Null in every other answer.
    path: str | None = None


class PatronRequestIn(BaseModel):
    """A signed in patron asks for a title, by any copy of it the catalogue showed them.

    A copy rather than a title, since every URL names a copy (owner, Q225);
    which copy is put aside is the library's choice (`circulation.copy_to_put_aside`).
    """

    book_id: RowIdField


class PatronRequestOut(BaseModel):
    """A request just filed: a copy put aside, or a place in the title's queue (ticket 843).

    `outcome` says which: `pickup` where a copy was in, `hold` where every
    copy was out. `requested_at` is when either was filed. `position` is the
    patron's place in the queue on a hold, the one fact about other patrons
    a patron receives, and only as a number (843 design, section 7); null on
    a pickup. `in_building` is the one thing said of the copy: it stands on a
    reading room shelf, so the patron is offered it to read in the room, lent
    for the day once collected (ticket 848). A copy that may go home is put
    aside before one (`lending.home_first`), so it is true only where none is
    in; false on a hold.
    """

    outcome: Literal["pickup", "hold"] = "pickup"
    requested_at: UtcDateTime
    position: int | None = None
    in_building: bool = False
    model_config = {"json_schema_serialization_defaults_required": True}


class PatronPasswordChange(BaseModel):
    """A signed in patron changing their password: the old one, and the new one twice."""

    old_password: Annotated[str, Field(min_length=1, max_length=MAX_PASSWORD_BYTES)]
    password: NewPassword
    password_again: NewPassword

    @model_validator(mode="after")
    def _the_two_agree(self) -> Self:
        """The two new passwords match."""
        if self.password != self.password_again:
            raise ValueError("The two passwords differ.")
        return self


#: The longest name or address the forgotten password form takes: an address's
#: own ceiling, RFC 5321's 254.
RESET_NAME_MAX = 254


class PatronResetRequest(BaseModel):
    """A patron who forgot their password: their username, or the email address on their record.

    **No pattern**, for `PatronSignIn`'s reason: a 422 for the shape of what
    was typed is a second answer beside the one every request gets.
    """

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=RESET_NAME_MAX)]


class PatronReset(BaseModel):
    """A patron spending a reset code: the code, and the new password twice."""

    code: Annotated[str, Field(min_length=1, max_length=CODE_MAX)]
    password: NewPassword
    password_again: NewPassword

    @model_validator(mode="after")
    def _the_two_agree(self) -> Self:
        """The two passwords match, so a typo is caught before it is the only way in."""
        if self.password != self.password_again:
            raise ValueError("The two passwords differ.")
        return self


class PatronValidationIn(BaseModel):
    """The validation door's two switches, as an admin sets them: the HTTP door's and SIP2's.

    **Each is optional, and one left out is left as stored.** A screen that
    owns one switch sends that one alone: sending the other as it last read it
    would undo another admin's change made since, such as SIP2 turned off.
    """

    enabled: bool | None = None
    sip2_enabled: bool | None = None


class ValidationCallerIn(BaseModel):
    """A caller an admin adds: the name of the proxy it stands for."""

    name: str = Field(min_length=1, max_length=VALIDATION_CALLER_NAME_MAX)

    @field_validator("name")
    @classmethod
    def tidy(cls, value: str) -> str:
        """One line, and a name that normalises to nothing is refused: it is
        what an admin picks the caller to withdraw out of the list by."""
        cleaned = one_line_without_invisible_characters(value)
        if not cleaned:
            raise ValueError("A caller needs a name.")
        return cleaned


class ValidationCallerOut(BaseModel):
    """A caller as an admin's list shows it. **Never its secret**, which exists
    in `ValidationCallerAddedOut` once and as a digest after."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    created_at: UtcDateTime
    last_asked_at: UtcDateTime | None


class ValidationCallerAddedOut(ValidationCallerOut):
    """A caller just added, with the secret its proxy sends: shown this once."""

    secret: str


class PatronValidationOut(BaseModel):
    """The validation door's two switches, the HTTP door's and SIP2's, and the callers both serve."""

    enabled: bool
    sip2_enabled: bool
    callers: list[ValidationCallerOut]
