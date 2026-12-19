"""What an admin sends and reads about a patron. `models.Patron` is the record.

**Only an admin reads who a patron is** (owner, 2026-11-20), but for the
member's desk search (Q138): `PatronFoundOut` is a name, a card's last four and
its expiry, in library mode only. `PatronOut` is the whole record, served by
`routers/patrons.py`'s admin router alone, with the patron's open loans on it.
A loan names its patron to an admin by `LoanPatronOut`, the name and the card
and nothing to contact them by, filled per viewer by `patrons.named_on_loans`;
every other reader of a loan, and the public catalogue, gets
`LoanOut.to_patron` and no more. `LoanCreate` takes a patron's id on the way
in, from an admin alone.
"""

from datetime import date
from typing import Annotated, Self

from pydantic import AfterValidator, BaseModel, Field, StringConstraints, model_validator

import accession
import mailer
import patrons
from accession import TYPED_CODE_PATTERN
from enums import ContactNotice, StaffAction
from models import (
    PATRON_CARD_NUMBER_MAX,
    PATRON_CITY_MAX,
    PATRON_FIELD_NAME_MAX,
    PATRON_FIELD_VALUE_MAX,
    PATRON_FIELDS_MAX,
    PATRON_HOUSE_NUMBER_MAX,
    PATRON_NAME_MAX,
    PATRON_PHONE_MAX,
    PATRON_POSTCODE_MAX,
    PATRON_STREET_MAX,
)
from schemas.common import MAX_ROW_ID, RowIdField, UtcDateTime, one_line_without_invisible_characters
from schemas.patron_account import CODE_MAX, PatronAccountOut, PatronCodeStateOut
from schemas.user import MAX_PASSWORD_BYTES, AddressField

#: What a card number may look like: `accession.TYPED_CODE_PATTERN`, the shape
#: of every code a person types, a copy's existing number too.
CARD_NUMBER_PATTERN = TYPED_CODE_PATTERN


def _a_line(value: str) -> str:
    """One line a person can read back, refused where nothing is left."""
    cleaned = one_line_without_invisible_characters(value)
    if not cleaned:
        raise ValueError("This field may not be blank.")
    return cleaned


def _a_line_or_nothing(value: str | None) -> str | None:
    """One line, or null for nothing typed, so a cleared field clears the column."""
    if value is None:
        return None
    return one_line_without_invisible_characters(value) or None


Name = Annotated[str, Field(max_length=PATRON_NAME_MAX), AfterValidator(_a_line)]
#: Optional, for a patron known by one name alone.
GivenNames = Annotated[str | None, Field(max_length=PATRON_NAME_MAX), AfterValidator(_a_line_or_nothing)]


def _upper_cased(value: str) -> str:
    """The card number as it is stored: upper case, whatever was typed."""
    return value.upper()


#: Trimmed before the pattern is asked, so a pasted space is not refused and is
#: not a second card either. **Upper cased after it**, so `a12` and `A12` are
#: one card to the unique index, the 409 and the search alike; without it a
#: desk typing by hand registers the same card twice. The pattern admits ASCII
#: letters alone, so upper casing never changes a value's length.
CardNumber = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=PATRON_CARD_NUMBER_MAX, pattern=CARD_NUMBER_PATTERN
    ),
    AfterValidator(_upper_cased),
]


Phone = Annotated[str | None, Field(max_length=PATRON_PHONE_MAX), AfterValidator(_a_line_or_nothing)]
Street = Annotated[str | None, Field(max_length=PATRON_STREET_MAX), AfterValidator(_a_line_or_nothing)]
HouseNumber = Annotated[
    str | None, Field(max_length=PATRON_HOUSE_NUMBER_MAX), AfterValidator(_a_line_or_nothing)
]
Postcode = Annotated[str | None, Field(max_length=PATRON_POSTCODE_MAX), AfterValidator(_a_line_or_nothing)]
City = Annotated[str | None, Field(max_length=PATRON_CITY_MAX), AfterValidator(_a_line_or_nothing)]
CategoryId = Annotated[int, Field(ge=1, le=MAX_ROW_ID)] | None


#: A patron field's name: one line, never blank.
FieldName = Annotated[str, Field(max_length=PATRON_FIELD_NAME_MAX), AfterValidator(_a_line)]


class PatronFieldIn(BaseModel):
    """A field an admin defines for every patron, or its new name."""

    name: FieldName


class PatronFieldOut(BaseModel):
    """A field an admin defined for every patron (ticket 880)."""

    id: int
    name: str
    model_config = {"from_attributes": True}


FieldValue = Annotated[
    str | None, Field(max_length=PATRON_FIELD_VALUE_MAX), AfterValidator(_a_line_or_nothing)
]


class PatronFieldValueIn(BaseModel):
    """One patron's value of one field. Null or blank clears it."""

    field_id: RowIdField
    value: FieldValue = None


class PatronFieldValueOut(BaseModel):
    """One patron's value of one field, under the field's name."""

    field_id: int
    name: str
    value: str


class PatronRegister(BaseModel):
    """A patron registered at the desk by any member in library mode (Q231).
    A surname; the rest optional.

    A card number left out is issued, `patrons.issue_card_number`; one typed is
    kept, for a library whose patrons already carry cards from another system.

    **No fee terms**: a category and an exemption decide what somebody is
    charged, which is an admin's judgement, so a member's registration reads
    the uncategorised rules until an admin sets them.
    """

    card_number: CardNumber | None = None
    surname: Name
    given_names: GivenNames = None
    #: The name the patron asks to be called by (ticket 880). None for none.
    preferred_name: GivenNames = None
    email: AddressField = None
    phone: Phone = None
    street: Street = None
    house_number: HouseNumber = None
    postcode: Postcode = None
    city: City = None
    #: When the registration lapses. None is a registration with no end.
    expires_on: date | None = None
    #: Ask `patrons.possible_duplicates` first (ticket 880): where it finds a
    #: patron this one may repeat, a 409 `possible_duplicate` with the `count`
    #: found, at most `patrons.DUPLICATES_SHOWN`, and nothing is stored. The forms
    #: send it, and send the same body without it to register anyway; a script
    #: registering in bulk leaves it out.
    warn_of_duplicates: bool = False


class PatronCreate(PatronRegister):
    """A patron registered by an admin: the desk's registration and the fee terms."""

    #: The patron's fee terms (`fees.terms_for`), in library mode alone: a
    #: household's write drops both. No category reads the uncategorised rules.
    category_id: CategoryId = None
    fee_exempt: bool = False
    #: Whether a loan loses this patron at its return (`lending.set_forgetting`).
    forgets_returned_loans: bool = False
    #: Values of the fields an admin defined (ticket 880); null or blank
    #: clears one, and a field left out is left alone.
    extra_fields: list[PatronFieldValueIn] = Field(default=[], max_length=PATRON_FIELDS_MAX)
    #: Which courtesy mails the patron takes (ticket 878, `models.Patron`).
    wants_pickup_mail: bool = True
    wants_due_soon_mail: bool = True
    wants_expiry_mail: bool = True
    #: Whether the automatic renewal may renew their loans (ticket 854, Q393).
    wants_auto_renewal: bool = True


class PatronUpdate(BaseModel):
    """The fields an admin changes. A field left out is left alone; null clears it.

    The card number and the surname may be changed and never cleared: a
    patron with neither is nobody the desk can find.
    """

    card_number: CardNumber | None = None
    surname: Name | None = None
    given_names: GivenNames = None
    #: The name the patron asks to be called by (ticket 880). None for none.
    preferred_name: GivenNames = None
    email: AddressField = None
    phone: Phone = None
    street: Street = None
    house_number: HouseNumber = None
    postcode: Postcode = None
    city: City = None
    expires_on: date | None = None
    category_id: CategoryId = None
    fee_exempt: bool = False
    #: Whether a loan loses this patron at its return (`lending.set_forgetting`).
    forgets_returned_loans: bool = False
    #: Values of the fields an admin defined (ticket 880); null or blank
    #: clears one, and a field left out is left alone.
    extra_fields: list[PatronFieldValueIn] = Field(default=[], max_length=PATRON_FIELDS_MAX)
    #: Which courtesy mails the patron takes (ticket 878, `models.Patron`).
    wants_pickup_mail: bool = True
    wants_due_soon_mail: bool = True
    wants_expiry_mail: bool = True
    #: Whether the automatic renewal may renew their loans (ticket 854, Q393).
    wants_auto_renewal: bool = True

    @model_validator(mode="after")
    def _keeps_a_card_and_a_surname(self) -> Self:
        """Null for either required column is a 422 naming it, never a 500."""
        cleared = sorted(
            field
            for field in ("card_number", "surname")
            if field in self.model_fields_set and getattr(self, field) is None
        )
        if cleared:
            raise ValueError(
                f"A patron keeps a card number and a surname: {', '.join(cleared)} may not be null."
            )
        return self


#: The longest search term, which is longer than any one column it is matched against.
SEARCH_TERM_MAX = 200
#: What a search returns when the caller names no limit.
SEARCH_LIMIT_DEFAULT = 20


def _a_term(value: str) -> str:
    """The term cleaned as a name is on write, refused where nothing is left.

    **The cleaning is the names' own**: a term cleaned differently from the
    column it matches finds nothing where a person sees a match, so `"P\\x07at"`
    would miss the `Pat` its name was stored as. The collapse also takes the
    separators `\\x1c` to `\\x1f`, which no whitespace class in a pattern names,
    so a term of only those is refused here rather than reaching the search
    blank and matching every patron. A NUL never arrives: the body's NUL check
    in `dependencies.py` refuses it first.

    **Blank once folded is blank too** (`patrons.names_searchable`): a
    combining mark alone survives the cleaning and folds to nothing, and would
    match every patron's name.
    """
    term = one_line_without_invisible_characters(value)
    if not term or not patrons.names_searchable(term):
        raise ValueError("A search term may not be blank.")
    return term


class PatronSearch(BaseModel):
    """A search for a patron, sent as a body.

    **A body, never a query string**, because the term is a name, an email or a
    card number, and a reverse proxy or a server logs a request line with its
    query by default, where no erasure reaches it.
    """

    q: Annotated[
        str,
        Field(
            min_length=1,
            max_length=SEARCH_TERM_MAX,
            description="Matched against the names, folded for case and accents, the email and the card",
        ),
        AfterValidator(_a_term),
    ]
    limit: Annotated[int, Field(ge=1, le=patrons.SEARCH_LIMIT_MAX)] = SEARCH_LIMIT_DEFAULT


class PatronFind(BaseModel):
    """A member's search for the patron in front of them, sent as a body.

    A body for `PatronSearch`'s reason. **No limit field**: the member's cap is
    `patrons.MEMBER_SEARCH_LIMIT` and nothing a caller sends moves it.
    """

    q: Annotated[
        str,
        Field(
            min_length=1,
            max_length=SEARCH_TERM_MAX,
            description=(
                "Matched against the surname and given names by contains, folded for case and accents,"
                " and the card number whole or its last four"
            ),
        ),
        AfterValidator(_a_term),
    ]


class PatronFoundOut(BaseModel):
    """One patron a member found: who, which card by its tail, and until when.

    **No full card number and nothing to contact them by** (Q138): the desk
    tells two people of one name apart by the tail and opens the record.
    """

    id: int
    surname: str
    given_names: str | None = None
    preferred_name: str | None = None
    card_last_four: str
    expires_on: date | None = None


class PatronRegisteredOut(BaseModel):
    """A patron a member just registered: who, the whole card, and until when.

    **The whole card number, which a found row never carries**: the member
    issued it and hands it over at the desk. Nothing the member typed to
    contact the patron is read back.
    """

    id: int
    surname: str
    given_names: str | None = None
    preferred_name: str | None = None
    card_number: str
    expires_on: date | None = None
    model_config = {"from_attributes": True}


class PatronFindOut(BaseModel):
    """What a member's search found, and whether more matched than it shows."""

    patrons: list[PatronFoundOut]
    #: More matched than `patrons.MEMBER_SEARCH_LIMIT`: the term needs narrowing.
    #: There is no next page to ask for.
    more: bool


class LoanPatronOut(BaseModel):
    """Who holds a lent book, as an admin reads it on the loan.

    **The name and the card, and no address**, because this answers "who has
    it" and "whom to chase", and the record one click away has the rest. It
    also keeps the address rule in `tests/test_house_rules.py` from having a
    loan schema to allow.
    """

    surname: str
    given_names: str | None = None
    card_number: str
    model_config = {"from_attributes": True}


class PatronGuarantorOut(BaseModel):
    """A guarantor, or a child they answer for, on an admin's patron record
    (ticket 885): the names and the card, and no contact, which is on that
    patron's own record one click away. `card_number` is null in a right of
    access export, which hands the file to one of the two, and a whole card
    lends at a self service station."""

    id: int
    surname: str
    given_names: str | None = None
    card_number: str | None = None
    model_config = {"from_attributes": True}


class PatronLoanOut(BaseModel):
    """One loan a patron still holds, as their record lists it.
    `in_building` marks a reading room loan (ticket 848)."""

    id: int
    book_id: int
    title: str
    #: Which volume or part of the title this copy is (ticket 867), so the desk
    #: tells apart two volumes one patron has out. Null where the copy names none.
    volume: str | None = None
    loaned_at: UtcDateTime
    due_at: UtcDateTime | None = None
    in_building: bool = False
    #: When the patron said it came back, or null (ticket 844): a claimed loan
    #: is still held, and no longer chased.
    claimed_returned_at: UtcDateTime | None = None


class PatronOut(BaseModel):
    """A patron's whole record, as an admin reads it. Served by `routers/patrons.py` alone."""

    id: int
    card_number: str
    surname: str
    given_names: str | None = None
    preferred_name: str | None = None
    email: str | None = None
    phone: str | None = None
    street: str | None = None
    house_number: str | None = None
    postcode: str | None = None
    city: str | None = None
    expires_on: date | None = None
    enrolled_at: UtcDateTime
    #: When the patron lifecycle locked or anonymised them (ticket 875), or null.
    #: A locked patron may not sign in until an admin lifts it or a loan does; an
    #: anonymised one has no person left in the row, which waits for deletion.
    locked_at: UtcDateTime | None = None
    anonymised_at: UtcDateTime | None = None
    #: The fee terms, null both in a household, where fees do not exist.
    category_id: int | None = None
    fee_exempt: bool | None = None
    #: Whether the desk should ask for the yearly card fee
    #: (`fees.card_fees_due`); null in a household. Filled by the router.
    card_fee_due: bool | None = None
    #: Whether a loan loses this patron at its return; the patron may set it too.
    forgets_returned_loans: bool = False
    #: Which courtesy mails the patron takes; the patron may set them too.
    wants_pickup_mail: bool = True
    wants_due_soon_mail: bool = True
    wants_expiry_mail: bool = True
    #: Whether the automatic renewal may renew their loans (ticket 854, Q393).
    wants_auto_renewal: bool = True
    #: The books this patron has out, oldest loan first. Filled by the router
    #: from `Loans.seen_by` the admin, never off the row, which has no such
    #: relation: `routers/patrons.py::_records`.
    open_loans: list[PatronLoanOut] = []
    #: How many of this patron's kept loans they claimed returned, open or
    #: back since (ticket 844): what the desk weighs before believing the next
    #: claim. Filled by the router from `Loans.claims_of`, never off the row.
    claims: int = 0
    #: The patron's values of the fields an admin defined, by field name
    #: (ticket 880); a field left empty is absent. Filled by the router.
    extra_fields: list[PatronFieldValueOut] = []
    #: The patron's own sign in, or null for none yet; and the invite or reset
    #: code still waiting to be used, never the code itself. Both filled by the
    #: router from `patron_access.states`, never off the row, which has neither.
    account: PatronAccountOut | None = None
    live_code: PatronCodeStateOut | None = None
    #: Whether the desk may invite by mail: an address on the record and a mail
    #: server configured. False offers the printed slip alone.
    invite_by_mail: bool = False
    #: The patron who answers for this one, and those this one answers for
    #: (ticket 885); at most one of the two is ever filled, since a guarantor
    #: has none. Filled by the router, never off the row.
    guaranteed_by: PatronGuarantorOut | None = None
    guarantees: list[PatronGuarantorOut] = []
    model_config = {"from_attributes": True}


class PatronContactOut(BaseModel):
    """A signed in patron's own contact details, at home and never at a Lectern (825 phase 26).

    Served by `routers/patron.py` to the patron the session names and nobody
    else, so the patron's column of the record and not the admin's.
    """

    email: str | None = None
    phone: str | None = None
    street: str | None = None
    house_number: str | None = None
    postcode: str | None = None
    city: str | None = None
    #: The address waiting for its code, or null. Not yet the patron's: every
    #: mail still goes to `email`.
    pending_email: str | None = None
    #: Whether the patron may change their address here: a mail server is
    #: configured to carry the code. False makes the address read only.
    email_by_code: bool


class PatronContactIn(BaseModel):
    """The contact details a patron sets themselves: phone and postal address.

    A field left out is left alone; null clears it. **No email field, and any
    other refused**, so an address can only change by its code
    (`PatronEmailChangeIn`), and a name, a card or a category never by the
    patron.
    """

    phone: Phone = None
    street: Street = None
    house_number: HouseNumber = None
    postcode: Postcode = None
    city: City = None
    model_config = {"extra": "forbid"}


def _an_address(value: str) -> str:
    """`value` trimmed, refused unless it reads as an address."""
    stripped = value.strip()
    if not mailer.looks_like_address(stripped):
        raise ValueError("That is not an address.")
    return stripped


class PatronEmailChangeIn(BaseModel):
    """The address a patron asks to have their mail sent to, before its code comes back.

    With the current password (owner, Q298): a session left open elsewhere
    cannot move the account's mail, and the reset codes with it, to another
    address.
    """

    email: Annotated[str, Field(min_length=1, max_length=mailer.MAX_ADDRESS), AfterValidator(_an_address)]
    password: Annotated[str, Field(min_length=1, max_length=MAX_PASSWORD_BYTES)]


class PatronEmailCodeIn(BaseModel):
    """The code mailed to the new address, typed back by the patron."""

    code: Annotated[str, Field(min_length=1, max_length=CODE_MAX)]


class PatronRenewalIn(BaseModel):
    """A free patron's registration renewed for a year (ticket 877)."""

    #: The registration end the staff member saw: refused with 409
    #: `registration_moved` once it has moved, so a repeated renewal moves
    #: nothing.
    expires_on: date


class PatronBatchEdit(BaseModel):
    """One category, one expiry or both, set on every patron selected (ticket 882).

    A field left out is left alone; null clears it, as on `PatronUpdate`. One
    of the two is sent, or there is nothing to do and the request is a 422.
    """

    #: The bound `CardRequest.patron_ids` has, for the same reason.
    patron_ids: list[RowIdField] = Field(min_length=1, max_length=500)
    category_id: CategoryId = None
    expires_on: date | None = None

    @model_validator(mode="after")
    def _changes_something(self) -> Self:
        if not self.model_fields_set & {"category_id", "expires_on"}:
            raise ValueError("A batch edit sets a category, an expiry or both.")
        return self


class PatronBatchOut(BaseModel):
    """What a batch edit did: `unchanged` already held what was sent, and
    `skipped` counts the ids no patron carries, erased since they were selected."""

    updated: int = Field(ge=0)
    unchanged: int = Field(ge=0)
    skipped: int = Field(ge=0)


class StaffActionOut(BaseModel):
    """One line of the staff action log (ticket 890, Q404): who did what, when,
    to which patron and loan, by id alone, and the field with its value before
    and after.

    `by` is a username. `action` is null for a kind a newer build recorded.
    `field` is null for an action that changed none, an erasure. `before`
    and `after` are text, a date or time in ISO 8601, and null where empty or
    where `withheld`: a name, a contact detail, the card number or a field an
    admin defined, whose value would name the person.
    """

    id: int
    at: UtcDateTime
    by: str | None
    action: StaffAction | None
    patron_id: int | None
    loan_id: int | None
    field: str | None
    before: str | None
    after: str | None
    withheld: bool


class PatronUpdatedOut(PatronOut):
    """A patron's record after an admin's edit, with whether the patron was told of it."""

    #: Whether the patron was mailed the names of the contact details the edit
    #: changed (`patron_access.contact_notice`, Q134); null where it changed
    #: none. The edit has saved whatever this says.
    contact_notice: ContactNotice | None = None


def _not_mistyped(value: str) -> str:
    """The card number, refused where its shape is a minted card's and its check digit is not."""
    if accession.is_mistyped_card(value):
        raise ValueError("This card number is mistyped.")
    return value


class LecternRequestIn(BaseModel):
    """A card number typed at a Lectern, asking for a title by a copy the catalogue showed (Q131).

    The card as `CardNumber` stores it, legacy numbers included (Q159), **and
    a minted shape with an unsound check digit refused** as a 422 before
    anything is counted against a holder (Q290): the form refuses it first,
    and this is the same rule for a caller that skipped the form.
    """

    book_id: RowIdField
    card_number: Annotated[CardNumber, AfterValidator(_not_mistyped)]
