"""The catalogues an admin typed: the list, adding one, switching it on or off, removing it."""

from typing import Annotated, Final

from fastapi import APIRouter, Depends, HTTPException, status

import added
import config
import settings_store
import targets
from auth import require_admin
from dependencies import DbSession
from models import CatalogueTarget, User
from refusals import refuses
from schemas.added_catalogues import AddedCatalogueIn, AddedCatalogueOut, AddedCatalogueSwitch


@refuses(404)
def _offered(db: DbSession) -> None:
    """404 unless `ALLOW_TYPED_CATALOGUES` and library mode are both on.

    **404 rather than 403**, so a deployment that does not offer typed catalogues
    looks like one whose build has no such routes.
    """
    if not config.typed_catalogues_allowed() or not settings_store.library_mode(db):
        raise HTTPException(status_code=404, detail="Not Found")


router = APIRouter(
    prefix="/api/settings/added-catalogues",
    tags=["settings"],
    dependencies=[Depends(_offered)],
)

#: The status a refused add or switch answers, with `detail` `{"message", "code"}`:
#: `code` is an `added.Refusal` value, for a client to word in the reader's language.
REFUSED: Final = status.HTTP_400_BAD_REQUEST


@refuses(404)
def _key(key: str) -> targets.AddedCatalogue:
    """The typed key in the path, or a 404 for one that is not a typed key at all."""
    try:
        return targets.AddedCatalogue(key)
    except ValueError:
        raise HTTPException(status_code=404, detail="No such catalogue.") from None


@router.get("", response_model=list[AddedCatalogueOut])
def list_added_catalogues(
    db: DbSession, current_user: Annotated[User, Depends(require_admin)]
) -> list[AddedCatalogueOut]:
    """Every typed catalogue, switched on or off, oldest first."""
    return [_out(row) for row in added.listed(db)]


@router.post("", response_model=AddedCatalogueOut, status_code=status.HTTP_201_CREATED)
async def add_catalogue(
    payload: AddedCatalogueIn, db: DbSession, current_user: Annotated[User, Depends(require_admin)]
) -> AddedCatalogueOut:
    """Add a catalogue this build does not ship, switched on, asked for ISBN lookups only.

    **Its host is resolved once here and refused unless every answer is public**;
    the door resolves and classifies again on every request. A refusal is a 400
    whose `detail` carries `message` and `code`.
    """
    try:
        key = await added.add(db, current_user, added.TypedTarget(**payload.model_dump()))
    except added.Refused as refusal:
        raise _refused(refusal) from refusal
    return _out(_stored(db, key))


@router.patch("/{key}", response_model=AddedCatalogueOut)
@refuses(404)
async def switch_catalogue(
    key: Annotated[targets.AddedCatalogue, Depends(_key)],
    payload: AddedCatalogueSwitch,
    db: DbSession,
    current_user: Annotated[User, Depends(require_admin)],
) -> AddedCatalogueOut:
    """Switch a typed catalogue on or off. Switching on reruns every check adding it ran."""
    try:
        await added.set_enabled(db, current_user, key, payload.enabled)
    except LookupError as missing:
        raise HTTPException(status_code=404, detail="No such catalogue.") from missing
    except added.Refused as refusal:
        raise _refused(refusal) from refusal
    return _out(_stored(db, key))


@router.delete("/{key}", status_code=status.HTTP_204_NO_CONTENT)
@refuses(404)
def remove_catalogue(
    key: Annotated[targets.AddedCatalogue, Depends(_key)],
    db: DbSession,
    current_user: Annotated[User, Depends(require_admin)],
) -> None:
    """Remove a typed catalogue. The history keeps its fields."""
    try:
        added.remove(db, current_user, key)
    except LookupError as missing:
        raise HTTPException(status_code=404, detail="No such catalogue.") from missing


def _refused(refusal: added.Refused) -> HTTPException:
    return HTTPException(status_code=REFUSED, detail={"message": str(refusal), "code": refusal.code.value})


def _stored(db: DbSession, key: targets.AddedCatalogue) -> CatalogueTarget:
    row = db.get(CatalogueTarget, key.value)
    if row is None:
        raise LookupError(f"{key} is gone")
    return row


def _out(row: CatalogueTarget) -> AddedCatalogueOut:
    return AddedCatalogueOut.model_validate(
        {
            "key": row.source,
            "label": row.label,
            "enabled": row.enabled,
            "added_at": row.added_at,
            **{name: getattr(row, name) for name in _CHOSEN},
        }
    )


#: The columns `AddedCatalogueOut` shows beside the key, the label, the switch and the date.
_CHOSEN: Final = tuple(
    name for name in AddedCatalogueOut.model_fields if name not in {"key", "label", "enabled", "added_at"}
)
