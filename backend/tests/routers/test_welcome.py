"""The welcome screen's routes: the admin's editor and the public read.

What a crop and the settings may hold is `tests/schemas/test_welcome.py`; the
row and the sweep are `tests/test_welcome.py`; the image files' route is
`tests/routers/test_covers.py`.
"""

import pytest

import settings_store
from enums import SettingKey
from ratelimit import PUBLIC_CATALOGUE_LIMIT
from schemas.welcome import IMAGES_MAX
from tests.helpers import NOT_AN_IMAGE, image_bytes

TOKEN = "0123456789abcdef"


@pytest.fixture
def library_mode(db) -> None:
    settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")


def upload(client, headers, body=None, name="photo.jpg", **crop):
    body = image_bytes("JPEG") if body is None else body
    return client.post(
        "/api/welcome/images",
        files={"file": (name, body, "application/octet-stream")},
        data={key: str(value) for key, value in crop.items()},
        headers=headers,
    )


class TestTheAdminAddsAnImage:
    def test_an_upload_reads_back_with_its_crop_and_address(self, client, admin, covers_dir):
        answer = upload(client, admin["headers"], fit="fill", focus_x=0.25, focus_y=0.75, zoom=1.5)

        assert answer.status_code == 201
        [image] = client.get("/api/welcome/settings", headers=admin["headers"]).json()["images"]
        assert (image["fit"], image["focus_x"], image["focus_y"], image["zoom"]) == ("fill", 0.25, 0.75, 1.5)
        assert image["url"] == f"/covers/welcome_{image['token']}.webp"

    @pytest.mark.parametrize(
        ("body", "name"),
        [(b"GIF89a" + b"\x00" * 16, "a.gif"), (NOT_AN_IMAGE, "a.jpg")],
        ids=["a gif", "text named jpg"],
    )
    def test_what_is_not_a_jpeg_png_or_webp_is_400(self, client, admin, covers_dir, body, name):
        assert upload(client, admin["headers"], body, name).status_code == 400
        assert not list(covers_dir.iterdir())

    def test_a_sixth_image_is_409(self, client, admin, covers_dir):
        for _ in range(IMAGES_MAX):
            assert upload(client, admin["headers"]).status_code == 201

        assert upload(client, admin["headers"]).status_code == 409
        assert len(list(covers_dir.iterdir())) == IMAGES_MAX

    def test_a_crop_out_of_range_is_422_and_stores_nothing(self, client, admin, covers_dir):
        assert upload(client, admin["headers"], zoom=9).status_code == 422
        assert not list(covers_dir.iterdir())


class TestTheAdminEditsTheScreen:
    def test_the_settings_read_back_and_the_images_stay(self, client, admin, covers_dir):
        upload(client, admin["headers"])
        settings = {
            "show_name": False,
            "show_hours": True,
            "show_prompt": False,
            "interval_seconds": 90,
            "pattern": "asanoha",
        }

        client.put("/api/welcome/settings", json=settings, headers=admin["headers"])

        body = client.get("/api/welcome/settings", headers=admin["headers"]).json()
        assert {key: body[key] for key in settings} == settings
        assert len(body["images"]) == 1

    def test_a_new_install_draws_the_template(self, client, admin):
        body = client.get("/api/welcome/settings", headers=admin["headers"]).json()
        assert (body["images"], body["pattern"], body["interval_seconds"]) == ([], "seigaiha", 60)

    def test_a_crop_edit_changes_the_crop_and_not_the_file(self, client, admin, covers_dir):
        token = upload(client, admin["headers"]).json()["images"][0]["token"]
        before = sorted(covers_dir.iterdir())

        answer = client.patch(
            f"/api/welcome/images/{token}", json={"fit": "stretch"}, headers=admin["headers"]
        )

        assert answer.json()["images"][0]["fit"] == "stretch"
        assert sorted(covers_dir.iterdir()) == before

    def test_the_images_take_the_order_given(self, client, admin, covers_dir):
        first, second = (upload(client, admin["headers"]).json()["images"][-1]["token"] for _ in range(2))

        answer = client.put("/api/welcome/order", json={"tokens": [second, first]}, headers=admin["headers"])

        assert [image["token"] for image in answer.json()["images"]] == [second, first]

    def test_an_order_naming_another_set_is_409(self, client, admin, covers_dir):
        token = upload(client, admin["headers"]).json()["images"][0]["token"]
        answer = client.put("/api/welcome/order", json={"tokens": [token, TOKEN]}, headers=admin["headers"])
        assert answer.status_code == 409

    def test_a_removed_image_leaves_the_list_and_the_disk(self, client, admin, covers_dir):
        token = upload(client, admin["headers"]).json()["images"][0]["token"]

        answer = client.delete(f"/api/welcome/images/{token}", headers=admin["headers"])

        assert answer.json()["images"] == []
        assert not list(covers_dir.iterdir())

    @pytest.mark.parametrize("method", ["patch", "delete"])
    def test_a_token_not_on_the_screen_is_404(self, client, admin, method):
        kwargs: dict[str, object] = {"json": {}} if method == "patch" else {}
        answer = getattr(client, method)(f"/api/welcome/images/{TOKEN}", headers=admin["headers"], **kwargs)
        assert answer.status_code == 404


class TestAMemberMayNotEditIt:
    @pytest.mark.parametrize(
        ("method", "path", "kwargs"),
        [
            ("get", "/api/welcome/settings", {}),
            ("put", "/api/welcome/settings", {"json": {}}),
            ("post", "/api/welcome/images", {"files": {"file": ("a.jpg", b"x", "image/jpeg")}}),
            ("patch", f"/api/welcome/images/{TOKEN}", {"json": {}}),
            ("delete", f"/api/welcome/images/{TOKEN}", {}),
            ("put", "/api/welcome/order", {"json": {"tokens": []}}),
        ],
        ids=["read", "settings", "upload", "crop", "remove", "order"],
    )
    def test_every_editor_route_is_403(self, client, member, method, path, kwargs):
        assert getattr(client, method)(path, headers=member["headers"], **kwargs).status_code == 403


class TestAnybodyReadsItInLibraryMode:
    def test_a_signed_out_caller_reads_the_screen(self, client, admin, covers_dir, library_mode):
        token = upload(client, admin["headers"]).json()["images"][0]["token"]

        answer = client.get("/api/welcome")

        assert answer.status_code == 200
        assert [image["token"] for image in answer.json()["images"]] == [token]

    def test_a_household_answers_404(self, client, admin):
        assert client.get("/api/welcome").status_code == 404
        assert client.get("/api/welcome", headers=admin["headers"]).status_code == 404

    def test_past_the_ceiling_it_answers_429(self, client, library_mode):
        for _ in range(PUBLIC_CATALOGUE_LIMIT.max_attempts):
            client.get("/api/welcome")
        assert client.get("/api/welcome").status_code == 429
