"""Which volume or part a copy is, through the API: recording it, clearing it,
a second copy naming its own, and the copy list telling the copies apart."""


def record(client, headers, book_id, value):
    return client.patch(f"/api/books/{book_id}", json={"volume": value}, headers=headers)


class TestRecordingIt:
    def test_a_volume_is_stored_on_one_line(self, client, admin, make_book):
        book = make_book(admin["headers"])

        res = record(client, admin["headers"], book["id"], "  Bd.\n3 ")

        assert (res.status_code, res.json()["volume"]) == (200, "Bd. 3")

    def test_a_blank_clears_it(self, client, admin, make_book):
        book = make_book(admin["headers"])
        record(client, admin["headers"], book["id"], "Disc 2")

        assert record(client, admin["headers"], book["id"], " ").json()["volume"] is None

    def test_one_as_wide_as_the_column_is_stored_whole(self, client, admin, make_book):
        book = make_book(admin["headers"])

        res = record(client, admin["headers"], book["id"], "3" * 60)

        assert (res.status_code, res.json()["volume"]) == (200, "3" * 60)

    def test_one_wider_than_the_column_is_422(self, client, admin, make_book):
        book = make_book(admin["headers"])

        assert record(client, admin["headers"], book["id"], "3" * 61).status_code == 422


class TestTwoCopiesOfOneTitle:
    def test_a_second_copy_names_its_own_volume_and_the_first_keeps_its(self, client, admin, make_book):
        headers = admin["headers"]
        book = make_book(headers)
        record(client, headers, book["id"], "Bd. 1")

        res = client.post(f"/api/books/{book['id']}/copies", json={"volume": "Bd. 2"}, headers=headers)

        assert (res.status_code, res.json()["volume"]) == (201, "Bd. 2")
        assert client.get(f"/api/books/{book['id']}", headers=headers).json()["volume"] == "Bd. 1"

    def test_the_copy_list_tells_each_volume_apart(self, client, admin, make_book):
        headers = admin["headers"]
        book = make_book(headers)
        record(client, headers, book["id"], "Bd. 1")
        client.post(f"/api/books/{book['id']}/copies", json={"volume": "Bd. 2"}, headers=headers)

        copies = client.get(f"/api/books/{book['id']}/copies", headers=headers).json()

        assert sorted(copy["volume"] for copy in copies) == ["Bd. 1", "Bd. 2"]
