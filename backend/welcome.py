"""The Lectern's welcome screen: its settings row, its images in order, and the
sweep of files no entry names.

**One settings row and no table** (`SettingKey.WELCOME_SCREEN`), for the label
stocks' reason: five small records need no migration, and the backup carries the
row with `settings`. The files are `cover_store`'s, each named by a random token
spent once, so the bytes at one address never change.

**An entry whose file is gone is left out of every read and dropped by the next
write**, so a restore from an archive that lacks a file shows the rest, and a
Lectern never asks for an image that answers 404.

**Lost update, accepted.** Each write reads the row and writes it whole, so two
admins adding an image in the same second can drop one entry. Its file is then
named by nothing, and the sweep takes it once it is `SWEEP_AFTER_SECONDS` old;
the admin sees the list without it at once.
"""

import time
from typing import Any, Final

from sqlalchemy.orm import Session

import cover_store
import covers
import settings_store
from enums import SettingKey
from schemas.welcome import (
    IMAGES_MAX,
    WelcomeCrop,
    WelcomeImage,
    WelcomeImageOut,
    WelcomeScreen,
    WelcomeSettings,
    WelcomeStored,
)

#: How old a file no entry names must be before the sweep takes it. **Not
#: zero**: an upload writes its file before the row naming it, so a sweep run by
#: another admin's request in between would take an image that is about to be
#: listed.
SWEEP_AFTER_SECONDS: Final = 600


class Full(Exception):
    """The screen already holds `IMAGES_MAX` images."""


class NotListed(LookupError):
    """No image of the screen has this token, or a new order names another set."""


def _readable(raw: Any) -> list[WelcomeImage]:
    """The stored entries that still pass the schema, each token once, at most
    `IMAGES_MAX`: the degrade rule `settings_store.get_json` gives a row, kept
    per entry so one broken entry hides itself and not the screen."""
    if not isinstance(raw, list):
        return []
    kept: dict[str, WelcomeImage] = {}
    for entry in raw:
        try:
            image = WelcomeImage.model_validate(entry)
        except ValueError:
            continue
        kept.setdefault(image.token, image)
    return list(kept.values())[:IMAGES_MAX]


def _stored(db: Session) -> WelcomeStored:
    """The row as written, less what no longer passes the schema."""
    raw = settings_store.get_json(db, SettingKey.WELCOME_SCREEN)
    try:
        settings = WelcomeSettings.model_validate({key: raw[key] for key in raw.keys() - {"images"}})
    except ValueError:
        settings = WelcomeSettings()
    return WelcomeStored(**settings.model_dump(), images=_readable(raw.get("images")))


def current(db: Session) -> WelcomeStored:
    """The screen as it stands: the row less every entry whose file is gone."""
    stored = _stored(db)
    present = [image for image in stored.images if cover_store.welcome_image_to_serve(image.token)]
    return stored.model_copy(update={"images": present})


def _save(db: Session, screen: WelcomeStored) -> WelcomeStored:
    settings_store.set_json(db, SettingKey.WELCOME_SCREEN, screen.model_dump(mode="json"))
    return screen


def screen(db: Session) -> WelcomeScreen:
    """The screen as a reader draws it, each image with its file's address."""
    stored = _stored(db)
    images = [
        WelcomeImageOut(**image.model_dump(), url=covers.stored_url(path.name))
        for image in stored.images
        if (path := cover_store.welcome_image_to_serve(image.token)) is not None
    ]
    return WelcomeScreen(**stored.model_dump(exclude={"images"}), images=images)


def is_listed(db: Session, token: str) -> bool:
    """Whether the screen shows this image now, so its file may be served."""
    return any(image.token == token for image in _stored(db).images)


def has_room(db: Session) -> bool:
    """Whether another image fits. Asked before an upload is decoded, so a sixth
    costs no decode."""
    return len(current(db).images) < IMAGES_MAX


def save_settings(db: Session, settings: WelcomeSettings) -> WelcomeStored:
    """Replace the switches, the interval and the pattern; the images stay."""
    return _save(db, current(db).model_copy(update=settings.model_dump()))


def add(db: Session, data: bytes, crop: WelcomeCrop) -> WelcomeStored:
    """Store `data`, already `uploads.normalise_image`'s WebP, as the last image.

    Raises `Full` at a sixth, with the file it wrote taken again, and
    `cover_store.NotAnImage` for bytes that are not WebP.
    """
    token = cover_store.write_welcome_image(data)
    stored = current(db)
    if len(stored.images) >= IMAGES_MAX:
        cover_store.remove_welcome_image(token)
        raise Full
    added = WelcomeImage(token=token, **crop.model_dump())
    return _save(db, stored.model_copy(update={"images": [*stored.images, added]}))


def recrop(db: Session, token: str, crop: WelcomeCrop) -> WelcomeStored:
    """Replace one image's crop. Raises `NotListed`; the file is not touched."""
    stored = current(db)
    if not any(image.token == token for image in stored.images):
        raise NotListed(token)
    images = [
        WelcomeImage(token=token, **crop.model_dump()) if image.token == token else image
        for image in stored.images
    ]
    return _save(db, stored.model_copy(update={"images": images}))


def remove(db: Session, token: str) -> WelcomeStored:
    """Take one image off the screen and its file off the disk. Raises `NotListed`.

    The entry goes first: the file route serves only a listed token, so the
    image stops being served with the write, whether the unlink then succeeds
    or the sweep finishes it.
    """
    stored = current(db)
    if not any(image.token == token for image in stored.images):
        raise NotListed(token)
    saved = _save(db, stored.model_copy(update={"images": [i for i in stored.images if i.token != token]}))
    cover_store.remove_welcome_image(token)
    return saved


def reorder(db: Session, tokens: list[str]) -> WelcomeStored:
    """Put the images in this order. Raises `NotListed` unless `tokens` names
    every image once and no other."""
    stored = current(db)
    by_token = {image.token: image for image in stored.images}
    if sorted(tokens) != sorted(by_token):
        raise NotListed(tokens)
    return _save(db, stored.model_copy(update={"images": [by_token[token] for token in tokens]}))


def sweep(db: Session, now: float | None = None) -> None:
    """Delete every welcome file no entry names that is `SWEEP_AFTER_SECONDS` old.

    Run after each write of an image.
    """
    listed = {image.token for image in _stored(db).images}
    cutoff = (time.time() if now is None else now) - SWEEP_AFTER_SECONDS
    for token, written in cover_store.welcome_tokens().items():
        if token not in listed and written < cutoff:
            cover_store.remove_welcome_image(token)
