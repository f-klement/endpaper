"""The Lectern's welcome screen: the admin's editor, and the read anybody may
make while library mode is on.

**Public in library mode, as the sign in background is** (owner, Q53): an
`<img>` on a Lectern cannot carry the terminal's pass, and the images are chosen
to hang in a public hall. In a household the read is 404, never 403. Rationed by
the public catalogue's limiter, like the catalogue's own reads. The files
are served by `routers/covers.get_welcome_image`, beside the other files of
that directory.

**Every upload is decoded and encoded again** (`uploads.normalise_image`), so
what is stored and served is the server's own WebP, with no metadata of the
upload's in it.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi import Path as PathParam
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

import settings_store
import welcome
from auth import SettingsAdmin, require_admin
from config import WELCOME_NAME_PATTERN
from dependencies import DbSession
from enums import WelcomeFit
from models import User
from ratelimit import client_address, public_catalogue_limiter
from refusals import refuses
from schemas.welcome import IMAGES_MAX, WelcomeCrop, WelcomeOrder, WelcomeScreen, WelcomeSettings
from uploads import normalise_image, read_image_upload

router = APIRouter(prefix="/api/welcome", tags=["welcome"])

AdminUser = Annotated[User, Depends(require_admin)]
Token = Annotated[str, PathParam(pattern=WELCOME_NAME_PATTERN)]


def _crop_form(
    fit: Annotated[WelcomeFit, Form()] = WelcomeFit.FILL,
    focus_x: Annotated[float, Form()] = 0.5,
    focus_y: Annotated[float, Form()] = 0.5,
    zoom: Annotated[float, Form()] = 1.0,
) -> WelcomeCrop:
    """The crop sent beside an upload's bytes, judged by `WelcomeCrop`.

    Fields rather than a form model, because FastAPI reads a form model only as
    a request's whole body and this one carries a file as well. A refusal is the
    422 a JSON body would give, not a 500.
    """
    try:
        return WelcomeCrop(fit=fit, focus_x=focus_x, focus_y=focus_y, zoom=zoom)
    except ValidationError as error:
        raise RequestValidationError(
            [{**each, "loc": ("body", *each["loc"])} for each in error.errors(include_url=False)]
        ) from None


def _full() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT, detail=f"The welcome screen holds {IMAGES_MAX} images at most"
    )


def _not_listed() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such welcome image")


@router.get("", response_model=WelcomeScreen)
@refuses(404)
def get_welcome_screen(request: Request, db: DbSession) -> WelcomeScreen:
    """The screen for a Lectern, for anybody, while library mode is on; 404 in a
    household. Rationed first, so probing the gate is bounded too."""
    public_catalogue_limiter.check(client_address(request))
    if not settings_store.library_mode(db):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    return welcome.screen(db)


@router.get("/settings", response_model=WelcomeScreen)
def get_welcome_settings(db: DbSession, _admin: AdminUser) -> WelcomeScreen:
    """The screen for the editor. Admin only, in either mode."""
    return welcome.screen(db)


@router.put("/settings", response_model=WelcomeScreen)
def set_welcome_settings(payload: WelcomeSettings, db: DbSession, _admin: SettingsAdmin) -> WelcomeScreen:
    """Replace the switches, the interval and the pattern; the images stay."""
    welcome.save_settings(db, payload)
    return welcome.screen(db)


@router.post("/images", response_model=WelcomeScreen, status_code=status.HTTP_201_CREATED)
async def add_welcome_image(
    file: Annotated[UploadFile, File()],
    crop: Annotated[WelcomeCrop, Depends(_crop_form)],
    db: DbSession,
    _admin: SettingsAdmin,
) -> WelcomeScreen:
    """Add an image after the others, with its crop.

    **413** over the upload cap, **400** for what is not a JPEG, PNG or WebP
    Pillow can decode or claims too many pixels, and **409** at a sixth image,
    asked before the bytes are decoded.
    """
    data = await read_image_upload(file)
    if not welcome.has_room(db):
        raise _full()
    normalised = await run_in_threadpool(normalise_image, data)
    try:
        welcome.add(db, normalised, crop)
    except welcome.Full:
        raise _full() from None
    welcome.sweep(db)
    return welcome.screen(db)


# Declared before the routes taking a token, though neither method meets one.
@router.put("/order", response_model=WelcomeScreen)
def order_welcome_images(payload: WelcomeOrder, db: DbSession, _admin: SettingsAdmin) -> WelcomeScreen:
    """Put the images in this order. **409** unless it names each image once."""
    try:
        welcome.reorder(db, payload.tokens)
    except welcome.NotListed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="The order names each image of the screen once"
        ) from None
    return welcome.screen(db)


@router.patch("/images/{token}", response_model=WelcomeScreen)
@refuses(404)
def recrop_welcome_image(
    token: Token, crop: WelcomeCrop, db: DbSession, _admin: SettingsAdmin
) -> WelcomeScreen:
    """Replace one image's crop. Sends no bytes."""
    try:
        welcome.recrop(db, token, crop)
    except welcome.NotListed:
        raise _not_listed() from None
    return welcome.screen(db)


@router.delete("/images/{token}", response_model=WelcomeScreen)
@refuses(404)
def remove_welcome_image(token: Token, db: DbSession, _admin: SettingsAdmin) -> WelcomeScreen:
    """Take one image off the screen; it is not served from this moment."""
    try:
        welcome.remove(db, token)
    except welcome.NotListed:
        raise _not_listed() from None
    welcome.sweep(db)
    return welcome.screen(db)
