"""What an admin writes about a file library mode may lend, and what it reads back.

The path is checked against the store by `digital_copies.resolve`, not here:
whether it names a file inside the store is a question about the disk, and one
answer belongs to the code that later reads the file.
"""

from typing import Annotated, Final, Self

from pydantic import BaseModel, Field, model_validator

from enums import RightsBasis
from models import LICENCE_ID_MAX, STORE_PATH_MAX
from schemas.common import RowIdField, UtcDateTime

#: The most copies one licence may grant. Past any licence a library buys, and
#: far inside the column's integer range.
COPIES_HELD_MAX: Final = 9999

#: An SPDX licence id's characters: `CC-BY-4.0`, `CC0-1.0`, `LicenseRef-x`.
LicenceId = Annotated[str, Field(min_length=1, max_length=LICENCE_ID_MAX, pattern=r"^[A-Za-z0-9.+-]+$")]


class RightsIn(BaseModel):
    """The basis an admin attests, with the one qualifier its basis carries.

    An open licence names its licence and a licensed file the copies its
    licence grants; every other pairing is refused, so no stored value is
    one nobody meant.
    """

    basis: RightsBasis
    licence_id: LicenceId | None = None
    copies_held: Annotated[int, Field(ge=1, le=COPIES_HELD_MAX)] | None = None

    @model_validator(mode="after")
    def _the_qualifier_its_basis_carries(self) -> Self:
        if (self.basis is RightsBasis.OPEN_LICENCE) != (self.licence_id is not None):
            raise ValueError("An open licence, and only an open licence, names its licence id.")
        if (self.basis is RightsBasis.LICENSED) != (self.copies_held is not None):
            raise ValueError("A licensed file, and only a licensed file, says how many copies it holds.")
        return self


class DigitalCopyIn(BaseModel):
    """Where the file is in the lending store, and its rights.

    `rights` null records the file with no basis, which is not lendable.
    """

    store_path: str = Field(min_length=1, max_length=STORE_PATH_MAX)
    rights: RightsIn | None = None


class RightsOut(BaseModel):
    """The attested basis, and who attested it and when.

    `attested_by` is null once that account is deleted; `attested_at` stays.
    """

    basis: RightsBasis
    licence_id: str | None
    copies_held: int | None
    attested_by: str | None
    attested_at: UtcDateTime


class DigitalCopyOut(BaseModel):
    """One Book's lendable file.

    `concurrent_loans` is how many may borrow it at once: null for no limit, 0
    where it is not lendable (`digital_copies.concurrency`).
    """

    book_id: RowIdField
    store_path: str
    rights: RightsOut | None
    lendable: bool
    concurrent_loans: int | None
    #: The LCP content id the file is linked to (experimental), null for none.
    lcp_content_id: str | None


class LendingStoreOut(BaseModel):
    """Whether the operator mounted a lending store. The path stays on the server."""

    configured: bool
