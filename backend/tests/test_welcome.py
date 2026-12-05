"""The welcome screen's row and its files: what a read leaves out and what the
sweep takes. The routes over it are `tests/routers/test_welcome.py`."""

import os
import time

import pytest

import cover_store
import settings_store
import welcome
from enums import SettingKey
from schemas.welcome import IMAGES_MAX, WelcomeCrop
from tests.helpers import WEBP_BYTES


def _old(token: str) -> None:
    """Age a welcome file past the sweep's grace."""
    path = cover_store.welcome_image_to_serve(token)
    assert path is not None
    then = time.time() - welcome.SWEEP_AFTER_SECONDS - 1
    os.utime(path, (then, then))


class TestTheSweep:
    def test_it_takes_an_old_file_no_entry_names(self, db, covers_dir):
        orphan = cover_store.write_welcome_image(WEBP_BYTES)
        _old(orphan)

        welcome.sweep(db)

        assert cover_store.welcome_tokens() == {}

    def test_it_leaves_a_fresh_file_an_upload_has_not_listed_yet(self, db, covers_dir):
        fresh = cover_store.write_welcome_image(WEBP_BYTES)

        welcome.sweep(db)

        assert set(cover_store.welcome_tokens()) == {fresh}

    def test_it_leaves_a_listed_file(self, db, covers_dir):
        listed = welcome.add(db, WEBP_BYTES, WelcomeCrop()).images[0].token
        _old(listed)

        welcome.sweep(db)

        assert set(cover_store.welcome_tokens()) == {listed}


class TestWhatAReadLeavesOut:
    def test_an_entry_whose_file_is_gone_is_left_out_and_dropped_by_the_next_write(self, db, covers_dir):
        gone = welcome.add(db, WEBP_BYTES, WelcomeCrop()).images[0].token
        cover_store.remove_welcome_image(gone)

        assert welcome.screen(db).images == []
        welcome.add(db, WEBP_BYTES, WelcomeCrop())

        stored = settings_store.get_json(db, SettingKey.WELCOME_SCREEN)["images"]
        assert gone not in {entry["token"] for entry in stored}

    def test_a_broken_entry_hides_itself_and_not_the_screen(self, db, covers_dir):
        kept = welcome.add(db, WEBP_BYTES, WelcomeCrop()).images[0].token
        row = settings_store.get_json(db, SettingKey.WELCOME_SCREEN)
        row["images"].insert(0, {"token": "not a token"})
        settings_store.set_json(db, SettingKey.WELCOME_SCREEN, row)

        assert [image.token for image in welcome.screen(db).images] == [kept]

    def test_a_row_that_is_not_an_object_reads_as_the_template(self, db, covers_dir):
        settings_store.set_value(db, SettingKey.WELCOME_SCREEN, "[1, 2]")
        assert welcome.screen(db).images == []


class TestTheSixthImage:
    def test_it_raises_and_leaves_no_file(self, db, covers_dir):
        for _ in range(IMAGES_MAX):
            welcome.add(db, WEBP_BYTES, WelcomeCrop())
        before = set(cover_store.welcome_tokens())

        with pytest.raises(welcome.Full):
            welcome.add(db, WEBP_BYTES, WelcomeCrop())

        assert set(cover_store.welcome_tokens()) == before
