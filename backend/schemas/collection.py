from typing import Annotated, Self

from pydantic import AfterValidator, BaseModel, Field, field_validator, model_validator

from enums import CollectionAccess
from models import CALL_NUMBER_PREFIX_MAX, COLLECTION_NAME_MAX, MOVES_AFTER_DAYS_MAX
from schemas.common import RowIdField, a_line_or_nothing, one_line_without_invisible_characters


class CollectionOut(BaseModel):
    """A named part of the shelf, and how much of it the caller can see.

    **Both fields are the caller's view, and the row set is too.** `book_count`
    is filtered by `visible_to`, like every other count this API serves; an
    unfiltered one would announce that somebody's private books exist and how
    many. The rows this appears in are filtered by the same question one level
    out, so a collection nothing the caller may see is filed in is absent
    rather than present with a zero. `shelving.Shelving` decides both.

    One consequence for a reader of the wire: a `book_count` of 0 means the
    collection is empty, or holds only books the caller can see in the trash.
    It no longer means "or holds books you cannot see".
    """

    id: int
    name: str
    book_count: int = Field(default=0, ge=0)
    #: How the library handles every copy filed here. Required, so a construction
    #: that forgets it is a `ValidationError` rather than a shelf served as open.
    access: CollectionAccess
    #: Where a copy filed here moves by itself, and after how many days since
    #: it was added (`models.Collection.moves_after_days`). Served to an admin
    #: alone, who sets it; null to a member, since the destination's id names
    #: a shelf `shelving.Shelving` may not tell them about.
    moves_after_days: int | None = None
    moves_to_collection_id: int | None = None

    #: Prepended to the call number of every copy filed here; null for none.
    call_number_prefix: str | None = None
    model_config = {"from_attributes": True}


class CollectionCreate(BaseModel):
    """A collection the library is inventing.

    Any member may make one. A collection is shelving rather than permission,
    so there is nothing here to restrict to an admin.
    """

    name: str = Field(min_length=1, max_length=COLLECTION_NAME_MAX)

    @field_validator("name")
    @classmethod
    def tidy(cls, value: str) -> str:
        """One line, and a name that normalises to nothing is refused.

        A name of only spaces passes `min_length` and then renders as an
        invisible heading nobody can pick out of a list, and a name of only
        characters with no width did the same until they went too. The name is
        case-insensitively unique, so an invisible character is also a second
        shelf spelled like the first. `TagCreate.tidy` is the same rule on the
        same argument; both read it from one place now.
        """
        cleaned = one_line_without_invisible_characters(value)
        if not cleaned:
            raise ValueError("A collection needs a name.")
        return cleaned


class CollectionUpdate(CollectionCreate):
    """A rename. The name is the only thing a collection has."""


class CollectionAssign(BaseModel):
    """Which collection a book belongs to, or `null` for none.

    Its own endpoint rather than a field on `BookDetailsUpdate`, so the picker
    can save the moment somebody chooses. An explicit null is how a book is
    taken out of a collection without being put in another one.
    """

    collection_id: RowIdField | None = None


class CollectionAccessIn(BaseModel):
    """How the library handles every copy filed in one collection: `enums.CollectionAccess`.

    Its own body and its own route rather than a field on `CollectionUpdate`,
    because a rename is any member's and this is an admin's.
    """

    access: CollectionAccess


class CollectionMovesIn(BaseModel):
    """Where a copy filed in one collection moves by itself, and after how many
    days since it was added (ticket 869): both, or neither to stop it.

    Its own body and its own route for `CollectionAccessIn`'s reason: an admin's.
    """

    moves_after_days: int | None = Field(default=None, ge=1, le=MOVES_AFTER_DAYS_MAX)
    moves_to_collection_id: RowIdField | None = None

    @model_validator(mode="after")
    def _both_or_neither(self) -> Self:
        if (self.moves_after_days is None) != (self.moves_to_collection_id is None):
            raise ValueError("Send the days and the collection to move to together, or neither.")
        return self


class CollectionPrefixIn(BaseModel):
    """The call number prefix of one collection, or null for none (ticket 870).

    Its own route rather than a field on `CollectionUpdate`, whose name is
    required: a prefix is set without retyping the name. Any member's, as a
    rename is.
    """

    call_number_prefix: Annotated[
        str | None, Field(max_length=CALL_NUMBER_PREFIX_MAX), AfterValidator(a_line_or_nothing)
    ] = None
