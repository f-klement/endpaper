"""The Lectern's welcome screen: what an admin sets, and what a Lectern reads.

**The crop is stored, never applied.** The frontend draws it with CSS, so the
preview and the Lectern are one renderer at two sizes; the server keeps the
numbers and their ranges. The library's name and hours are not here: a Lectern
reads them from `GET /api/library/public`, their one public read.
"""

from typing import Annotated, Final, Self

from pydantic import AfterValidator, BaseModel, Field, model_validator

from config import WELCOME_NAME_PATTERN
from enums import WelcomeFit
from schemas.user import APPEARANCE_ID

#: Images on the screen at once (owner, Q39).
IMAGES_MAX: Final = 5

#: Seconds each image stays before the next, a quarter minute to ten minutes.
INTERVAL_MIN: Final = 15
INTERVAL_MAX: Final = 600

#: How far an admin may zoom into the focus point, and the slider's step.
ZOOM_MAX: Final = 4.0
ZOOM_STEP: Final = 0.05

#: The template's pattern until an admin picks another (owner, Q41).
DEFAULT_PATTERN: Final = "seigaiha"

Token = Annotated[str, Field(pattern=WELCOME_NAME_PATTERN)]

#: A point of the image as a fraction of its width or height.
Focus = Annotated[float, Field(ge=0, le=1)]


def _on_the_step(zoom: float) -> float:
    """Rounded to `ZOOM_STEP` rather than refused: a slider's float arrives as
    1.1500000000000001, which is the step it meant."""
    return round(round(zoom / ZOOM_STEP) * ZOOM_STEP, 2)


Zoom = Annotated[float, Field(ge=1, le=ZOOM_MAX), AfterValidator(_on_the_step)]


class WelcomeCrop(BaseModel):
    """How one image meets a screen: the fit, and for `fill` the point that
    stays in view and how far it is zoomed into. `fit` and `stretch` show the
    whole image, so the frontend ignores the focus and the zoom for them."""

    fit: WelcomeFit = WelcomeFit.FILL
    focus_x: Focus = 0.5
    focus_y: Focus = 0.5
    zoom: Zoom = 1.0


class WelcomeImage(WelcomeCrop):
    """One image of the screen, named by its token."""

    token: Token


class WelcomeImageOut(WelcomeImage):
    """One image as a reader is given it, with the address of its file."""

    url: str


class WelcomeSettings(BaseModel):
    """What shows over the images, how fast they turn, and the template's pattern.

    The pattern's shape is checked and its name is not: the patterns are drawing
    code in the frontend, as a member's wallpaper is (`AppearanceUpdate`)."""

    show_name: bool = True
    show_hours: bool = True
    show_prompt: bool = True
    interval_seconds: Annotated[int, Field(ge=INTERVAL_MIN, le=INTERVAL_MAX)] = 60
    pattern: Annotated[str, Field(pattern=APPEARANCE_ID)] = DEFAULT_PATTERN


class WelcomeStored(WelcomeSettings):
    """The settings row: the settings and the images in the admin's order."""

    images: Annotated[list[WelcomeImage], Field(max_length=IMAGES_MAX)] = []

    @model_validator(mode="after")
    def _one_entry_a_token(self) -> Self:
        tokens = [image.token for image in self.images]
        if len(set(tokens)) != len(tokens):
            raise ValueError("Two images have one token.")
        return self


class WelcomeScreen(WelcomeSettings):
    """The screen as a reader draws it: the settings and the images in order."""

    images: list[WelcomeImageOut]


class WelcomeOrder(BaseModel):
    """Every image's token once, in the order the screen shows them."""

    tokens: Annotated[list[Token], Field(max_length=IMAGES_MAX)]
