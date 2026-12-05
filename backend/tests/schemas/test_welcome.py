"""What the welcome screen's settings and an image's crop may hold."""

import pytest
from pydantic import ValidationError

from schemas.welcome import (
    IMAGES_MAX,
    INTERVAL_MAX,
    INTERVAL_MIN,
    WelcomeCrop,
    WelcomeSettings,
    WelcomeStored,
)

TOKEN = "0123456789abcdef"


class TestTheCrop:
    def test_a_slider_float_is_rounded_to_the_step(self):
        assert WelcomeCrop(zoom=1.1500000000000001).zoom == 1.15

    @pytest.mark.parametrize(
        "crop",
        [{"zoom": 0.95}, {"zoom": 4.05}, {"focus_x": -0.01}, {"focus_y": 1.01}, {"fit": "tile"}],
        ids=["zoom under one", "zoom past four", "focus left of the image", "focus below it", "no such fit"],
    )
    def test_a_value_out_of_range_is_refused(self, crop):
        with pytest.raises(ValidationError):
            WelcomeCrop.model_validate(crop)


class TestTheSettings:
    @pytest.mark.parametrize("seconds", [INTERVAL_MIN - 1, INTERVAL_MAX + 1])
    def test_an_interval_out_of_range_is_refused(self, seconds):
        with pytest.raises(ValidationError):
            WelcomeSettings(interval_seconds=seconds)

    def test_a_pattern_that_is_not_an_id_is_refused(self):
        with pytest.raises(ValidationError):
            WelcomeSettings(pattern="<svg>")

    def test_two_images_with_one_token_are_refused(self):
        with pytest.raises(ValidationError):
            WelcomeStored(images=[{"token": TOKEN}, {"token": TOKEN}])

    def test_a_sixth_image_is_refused(self):
        tokens = [f"{n:016x}" for n in range(IMAGES_MAX + 1)]
        with pytest.raises(ValidationError):
            WelcomeStored(images=[{"token": token} for token in tokens])
