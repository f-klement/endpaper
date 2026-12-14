"""The label doors: which copies a print job may name, and that the plan is the PDF.

What a label carries and why one is refused is `tests/test_labels.py`.
"""

import re

import pytest

import accession
import labels
import settings_store
from enums import SettingKey
from models import Book
from ratelimit import LABEL_LIMIT, LABEL_PLAN_LIMIT

STOCK = "Avery L7651"
SLOTS = 65


def body(book_ids, **overrides):
    return {"book_ids": book_ids, "kind": "item", "stock": STOCK, "scheme": "ddc"} | overrides


def plan(client, headers, book_ids, **overrides):
    return client.post("/api/labels/plan", json=body(book_ids, **overrides), headers=headers)


def pdf(client, headers, book_ids, **overrides):
    return client.post("/api/labels/pdf", json=body(book_ids, **overrides), headers=headers)


def numbered(client, headers, book):
    """`book`, which carries its accession number from the moment it was added owned."""
    assert book["accession"] == accession.mint(book["id"])
    return book


def page_count(document: bytes) -> int:
    found = re.search(rb"/Count (\d+)", document)
    assert found is not None
    return int(found.group(1))


class TestWhichCopiesAJobMayName:
    @pytest.fixture
    def answers(self, client, admin, member, make_book):
        """The plan a member gets for one id of each kind they may not see."""
        private = numbered(client, admin["headers"], make_book(admin["headers"], is_private=True))
        trashed = numbered(client, member["headers"], make_book(member["headers"]))
        client.delete(f"/api/books/{trashed['id']}", headers=member["headers"])
        absent = trashed["id"] + 1000
        return {
            name: plan(client, member["headers"], [book_id]).json()
            for name, book_id in (("private", private["id"]), ("trashed", trashed["id"]), ("absent", absent))
        }

    def test_a_private_or_trashed_copy_answers_as_an_absent_id_does(self, answers):
        """One bucket, so the answer never says which an id was."""
        assert answers["private"] == answers["trashed"] == answers["absent"]
        assert answers["absent"]["skipped"] == 1

    @pytest.mark.parametrize(
        ("ownership", "reason"),
        [("not_owned", "not_owned"), ("unknown", "not_owned"), ("withdrawn", "withdrawn")],
    )
    def test_a_copy_not_on_the_shelf_is_refused_with_the_reason_that_fits(
        self, client, admin, make_book, ownership, reason
    ):
        copy = make_book(admin["headers"], title="Off the shelf")
        set_ownership = client.patch(
            f"/api/books/{copy['id']}/ownership", json={"ownership": ownership}, headers=admin["headers"]
        )
        assert set_ownership.status_code == 200

        res = plan(client, admin["headers"], [copy["id"]])

        assert res.json()["refused"] == [{"book_id": copy["id"], "title": "Off the shelf", "reason": reason}]

    def test_a_spine_reads_the_number_through_the_copys_instance(self, client, admin):
        """The class numbers arrive by `Loading.LABELLED`, so one this copy
        carries places a spine and its absence refuses one."""
        classified = client.post(
            "/api/books",
            json={"title": "Docker", "classifications": [{"scheme": "ddc", "number": "004.6"}]},
            headers=admin["headers"],
        ).json()
        bare = client.post("/api/books", json={"title": "Bare"}, headers=admin["headers"]).json()

        res = plan(client, admin["headers"], [classified["id"], bare["id"]], kind="spine").json()

        assert [label["book_id"] for label in res["labels"]] == [classified["id"]]
        assert [(row["book_id"], row["reason"]) for row in res["refused"]] == [(bare["id"], "no_call_number")]

    @staticmethod
    def _own_numbered(client, headers, prefix: str) -> int:
        """A copy with no class number and its own call number, on a shelf with `prefix`."""
        shelf = client.post("/api/collections", json={"name": "Reference"}, headers=headers).json()
        prefixed = {"call_number_prefix": prefix}
        client.put(f"/api/collections/{shelf['id']}/prefix", json=prefixed, headers=headers)
        book = client.post("/api/books", json={"title": "Own", "collection_id": shelf["id"]}, headers=headers)
        client.patch(f"/api/books/{book.json()['id']}", json={"call_number": "823.92"}, headers=headers)
        return book.json()["id"]

    def test_a_copy_s_own_call_number_places_a_spine_its_title_has_no_number_for(self, client, admin):
        book_id = self._own_numbered(client, admin["headers"], "REF")

        res = plan(client, admin["headers"], [book_id], kind="spine").json()

        assert [label["book_id"] for label in res["labels"]] == [book_id]

    def test_a_shelf_prefix_the_font_cannot_draw_refuses_the_spine_it_prints_on(self, client, admin):
        """Read right to left, so `labels.can_draw` refuses it: the prefix reached the spine."""
        book_id = self._own_numbered(client, admin["headers"], "\u05e2\u05d1")

        res = plan(client, admin["headers"], [book_id], kind="spine").json()

        assert [(row["book_id"], row["reason"]) for row in res["refused"]] == [(book_id, "cannot_draw")]


class TestThePlanIsThePdf:
    def test_both_doors_place_the_same_sheets(self, client, admin, make_book):
        """A start in the last slot pushes the second label onto a second sheet."""
        books = [numbered(client, admin["headers"], make_book(admin["headers"]))["id"] for _ in range(2)]

        planned = plan(client, admin["headers"], books, start_at=SLOTS - 1).json()
        printed = pdf(client, admin["headers"], books, start_at=SLOTS - 1)

        assert planned["pages"] == page_count(printed.content) == 2
        assert printed.headers["content-type"] == "application/pdf"
        assert printed.headers["content-disposition"].startswith(
            'attachment; filename="endpaper-item-labels-'
        )

    def test_a_job_with_nothing_to_place_is_refused_rather_than_blank(self, client, admin, make_book, db):
        """No accession number, so no item label: the plan says why, the PDF door 409s."""
        book = make_book(admin["headers"])
        # A copy from before numbering on adding.
        db.get(Book, book["id"]).accession = None
        db.commit()

        assert plan(client, admin["headers"], [book["id"]]).json()["printable"] == 0
        assert pdf(client, admin["headers"], [book["id"]]).status_code == 409

    def test_the_planned_barcode_finds_its_copy(self, client, admin, make_book):
        """What the printed bars encode is what a scan resolves."""
        book = numbered(client, admin["headers"], make_book(admin["headers"]))

        code = plan(client, admin["headers"], [book["id"]]).json()["labels"][0]["barcode"]
        found = client.get(f"/api/books/accession/{code}", headers=admin["headers"])

        assert code == accession.mint(book["id"])
        assert (found.status_code, found.json()["id"]) == (200, book["id"])

    def test_a_planned_label_names_its_copy(self, client, admin, make_book):
        """The dialog asks which labels came out by the title each one prints for."""
        book = numbered(client, admin["headers"], make_book(admin["headers"], title="Dune"))

        placed = plan(client, admin["headers"], [book["id"]]).json()["labels"]

        assert [(label["book_id"], label["title"]) for label in placed] == [(book["id"], "Dune")]


def confirm(client, headers, book_ids, kind="item"):
    return client.post("/api/labels/printed", json={"book_ids": book_ids, "kind": kind}, headers=headers)


class TestConfirmingLabelsPrinted:
    @pytest.fixture
    def copies(self, client, admin, member, make_book, db):
        """One copy a member's item label door prints for, and one of each it refuses."""
        own = member["headers"]
        printable = numbered(client, own, make_book(own))
        others_private = numbered(client, admin["headers"], make_book(admin["headers"], is_private=True))
        trashed = numbered(client, own, make_book(own))
        client.delete(f"/api/books/{trashed['id']}", headers=own)
        wanted = numbered(client, own, make_book(own))
        set_wanted = client.patch(
            f"/api/books/{wanted['id']}/ownership", json={"ownership": "not_owned"}, headers=own
        )
        assert set_wanted.status_code == 200
        unnumbered = make_book(own)
        # A copy from before numbering on adding.
        db.get(Book, unnumbered["id"]).accession = None
        db.commit()
        return {
            name: book["id"]
            for name, book in (
                ("printable", printable),
                ("others_private", others_private),
                ("trashed", trashed),
                ("wanted", wanted),
                ("unnumbered", unnumbered),
            )
        }

    @staticmethod
    def _stamps(db, book_ids) -> dict[int, tuple[bool, bool]]:
        """Each copy's (spine stamped, item stamped), read past every viewer."""
        db.expire_all()
        return {
            book_id: (book.spine_label_printed_at is not None, book.item_label_printed_at is not None)
            for book_id in book_ids
            if (book := db.get(Book, book_id)) is not None
        }

    def test_only_a_copy_the_door_prints_for_is_stamped(self, client, member, db, copies):
        res = confirm(client, member["headers"], list(copies.values()))

        assert res.json() == {"stamped": 1, "skipped": 4}
        stamped = {book_id for book_id, (_, item) in self._stamps(db, copies.values()).items() if item}
        assert stamped == {copies["printable"]}

    def test_a_spine_needs_no_number_and_leaves_the_item_stamp_alone(self, client, member, db, copies):
        res = confirm(client, member["headers"], [copies["unnumbered"]], kind="spine")

        assert res.json() == {"stamped": 1, "skipped": 0}
        assert self._stamps(db, [copies["unnumbered"]]) == {copies["unnumbered"]: (True, False)}

    def test_a_stamped_copy_leaves_the_no_label_list(self, client, member, copies):
        def unlabelled() -> set[int]:
            listed = client.get("/api/books", params={"no_label": "item"}, headers=member["headers"])
            return {book["id"] for book in listed.json()["items"]}

        assert copies["printable"] in unlabelled()
        confirm(client, member["headers"], [copies["printable"]])
        assert copies["printable"] not in unlabelled()

    def test_another_members_public_copy_is_stamped(self, client, admin, member, db, make_book):
        """A public copy is the shared shelf, as the label doors and
        `dependencies.book_for_write` treat it: any member who printed its label
        may say so."""
        shared = numbered(client, admin["headers"], make_book(admin["headers"]))

        res = confirm(client, member["headers"], [shared["id"]])

        assert res.json() == {"stamped": 1, "skipped": 0}
        assert self._stamps(db, [shared["id"]]) == {shared["id"]: (False, True)}


class TestTheRequest:
    @pytest.mark.parametrize(
        "overrides", [{"stock": "No such sheet"}, {"scheme": "nosuch"}, {"start_at": SLOTS}]
    )
    def test_a_value_the_job_cannot_use_is_400(self, client, admin, overrides):
        assert plan(client, admin["headers"], [1], **overrides).status_code == 400

    def test_a_spent_plan_ration_leaves_the_print_its_own(self, client, admin):
        """The dialog asks for a plan on every option change; that must not
        cost the member the print they meant."""
        for _ in range(LABEL_PLAN_LIMIT.max_attempts):
            assert plan(client, admin["headers"], [1]).status_code == 200
        assert plan(client, admin["headers"], [1]).status_code == 429

        assert pdf(client, admin["headers"], [1]).status_code != 429

    def test_a_spent_print_ration_is_a_429_with_a_retry_after(self, client, admin):
        for _ in range(LABEL_LIMIT.max_attempts):
            pdf(client, admin["headers"], [1])

        res = pdf(client, admin["headers"], [1])

        assert res.status_code == 429
        assert int(res.headers["Retry-After"]) > 0
        assert plan(client, admin["headers"], [1]).status_code == 200


class TestTheStocksOffered:
    def test_every_stock_offered_is_one_the_doors_take_up_to_its_last_slot(self, client, member):
        """The dialog's list and the doors read one table: a name it offers is
        accepted, and its slot count is where `start_at` stops."""
        stocks = client.get("/api/labels/stocks", headers=member["headers"]).json()

        assert stocks
        for stock in stocks:
            last = stock["per_sheet"] - 1
            answers = [
                plan(client, member["headers"], [1], stock=stock["name"], start_at=at).status_code
                for at in (last, last + 1)
            ]
            assert answers == [200, 400], stock["name"]


#: Avery L7651's geometry in millimetres, as an admin would type a sheet of
#: their own: 5 by 13 labels of 38.1 by 21.2 mm on A4.
OWN_STOCK = {
    "name": "Our spine sheet",
    "page_width_mm": 210,
    "page_height_mm": 297,
    "columns": 5,
    "rows": 13,
    "label_width_mm": 38.1,
    "label_height_mm": 21.2,
    "left_mm": 4.7,
    "top_mm": 10.9,
    "pitch_across_mm": 40.6,
    "pitch_down_mm": 21.2,
    "corner_radius_mm": 1.5,
    "symbology": "code128",
}


#: Every length a stock carries, each held to `labels.MAX_PAGE_MM`.
LENGTHS = [field for field in OWN_STOCK if field.endswith("_mm")]


def put_stocks(client, headers, stocks):
    return client.put("/api/labels/stocks", json=stocks, headers=headers)


def put_profiles(client, headers, profiles):
    return client.put("/api/labels/profiles", json=profiles, headers=headers)


def calibrate(client, headers, **body):
    return client.post("/api/labels/calibration", json={"stock": STOCK} | body, headers=headers)


class TestALibrarysOwnStocks:
    def test_an_own_stock_is_offered_and_a_job_may_name_it(self, client, admin, member):
        assert put_stocks(client, admin["headers"], [OWN_STOCK]).status_code == 200

        offered = client.get("/api/labels/stocks", headers=member["headers"]).json()
        own = [stock for stock in offered if not stock["built_in"]]

        assert [(stock["name"], stock["per_sheet"], stock["label_width_mm"]) for stock in own] == [
            ("Our spine sheet", 65, 38.1)
        ]
        assert plan(client, member["headers"], [1], stock="Our spine sheet").status_code == 200

    def test_an_own_stock_is_refused_by_the_built_in_stocks_check(self, client, admin, monkeypatch):
        """A grid one row past its page is nothing the body's schema can see, so
        its 400 is the check's; and what the check says is what the 400 says."""
        monkeypatch.setattr(labels, "stock_refusals", lambda stock: ["planted"])
        res = put_stocks(client, admin["headers"], [OWN_STOCK])
        assert (res.status_code, res.json()["detail"]) == (400, "Our spine sheet: planted")
        monkeypatch.undo()

        assert put_stocks(client, admin["headers"], [OWN_STOCK | {"rows": 14}]).status_code == 400
        offered = client.get("/api/labels/stocks", headers=admin["headers"]).json()
        assert all(stock["built_in"] for stock in offered)

    @pytest.mark.parametrize(
        "stocks", [[OWN_STOCK | {"name": STOCK}], [OWN_STOCK, OWN_STOCK | {"left_mm": 5}]]
    )
    def test_a_name_a_built_in_or_another_own_stock_has_is_400(self, client, admin, stocks):
        assert put_stocks(client, admin["headers"], stocks).status_code == 400

    def test_only_an_admin_may_set_them(self, client, member):
        assert put_stocks(client, member["headers"], [OWN_STOCK]).status_code == 403

    @pytest.mark.parametrize("field", LENGTHS)
    def test_a_length_past_the_longest_page_is_422(self, client, admin, db, field):
        """Every length, a single column's pitch included, which no overflow
        check reaches: the schema is its only ceiling."""
        res = put_stocks(client, admin["headers"], [OWN_STOCK | {field: labels.MAX_PAGE_MM + 0.01}])

        assert res.status_code == 422
        assert settings_store.get_json(db, SettingKey.LABEL_STOCKS) == {}

    @pytest.mark.parametrize("typed", [labels.MAX_PAGE_MM, labels.MAX_PAGE_MM + 0.004])
    def test_a_page_of_the_longest_side_the_check_allows_is_not_a_422(self, client, admin, typed):
        """The schema's ceiling and `labels.stock_refusals` agree to the last
        place, and the ceiling judges the rounded length."""
        res = put_stocks(client, admin["headers"], [OWN_STOCK | {"page_height_mm": typed}])
        assert res.status_code == 200

    def test_a_stock_fitting_only_by_less_than_a_hundredth_is_refused_on_its_first_save(self, client, admin):
        """209.995 mm across as typed, 210.01 as answered: judged as answered,
        so it never stores a stock whose answer the next save would refuse."""
        edge = OWN_STOCK | {"label_width_mm": 40, "left_mm": 0.005, "pitch_across_mm": 42.4975}

        res = put_stocks(client, admin["headers"], [edge])

        assert res.status_code == 400
        assert res.json()["detail"] == "Our spine sheet: grid overflows the page across"

    def test_an_own_stock_cut_by_hand_is_answered_with_its_cut_marks(self, client, admin):
        answered = put_stocks(client, admin["headers"], [OWN_STOCK | {"cut_marks": True}]).json()
        assert [stock["cut_marks"] for stock in answered if not stock["built_in"]] == [True]

    def test_a_stock_is_stored_as_it_is_answered(self, client, admin, db):
        """The settings card sends back what it was answered on every add or
        delete, so a stock stored as typed would change on the next one."""
        typed = OWN_STOCK | {"label_width_mm": 38.104, "left_mm": 4.705, "corner_radius_mm": 1.499}
        answered = [s for s in put_stocks(client, admin["headers"], [typed]).json() if not s["built_in"]]
        stored = settings_store.get_json(db, SettingKey.LABEL_STOCKS)["entries"]

        def lengths(entries):
            return [(s["label_width_mm"], s["left_mm"], s["corner_radius_mm"]) for s in entries]

        assert lengths(stored) == lengths(answered) == [(38.1, 4.71, 1.5)]

    def test_a_stored_stock_the_check_now_refuses_is_left_out_rather_than_raising(self, client, admin, db):
        settings_store.set_json(db, SettingKey.LABEL_STOCKS, {"entries": [OWN_STOCK | {"rows": 14}, "junk"]})

        res = client.get("/api/labels/stocks", headers=admin["headers"])

        assert res.status_code == 200
        assert all(stock["built_in"] for stock in res.json())


class TestPrinterProfiles:
    @pytest.mark.parametrize(
        ("offset", "status"), [(5, 200), (-5, 200), (5.004, 200), (5.01, 422), (-5.01, 422)]
    )
    def test_an_offset_past_its_bound_either_way_is_422(self, client, admin, offset, status):
        """`labels.MAX_OFFSET_MM` either way, judged on the rounded offset."""
        for axis in ("right_mm", "down_mm"):
            res = put_profiles(client, admin["headers"], [{"name": "Hall printer", axis: offset}])
            assert res.status_code == status, axis

    def test_a_job_may_name_a_profile_and_not_one_nobody_set(self, client, admin, member):
        put_profiles(client, admin["headers"], [{"name": "Hall printer", "right_mm": 1.5, "down_mm": -0.5}])

        listed = client.get("/api/labels/profiles", headers=member["headers"]).json()

        assert listed == [{"name": "Hall printer", "right_mm": 1.5, "down_mm": -0.5}]
        assert plan(client, member["headers"], [1], profile="Hall printer").status_code == 200
        assert plan(client, member["headers"], [1], profile="Office printer").status_code == 400

    def test_an_offset_is_stored_as_it_is_answered(self, client, admin, db):
        typed = [{"name": "Hall printer", "right_mm": 1.234}]
        answered = put_profiles(client, admin["headers"], typed).json()
        stored = settings_store.get_json(db, SettingKey.PRINTER_PROFILES)["entries"]

        assert [p["right_mm"] for p in answered] == [p["right_mm"] for p in stored] == [1.23]

    def test_a_label_sheet_prints_where_the_profile_named_moves_it(self, client, admin, make_book):
        """The plan answers no position, so the PDF is where `_plan` shows
        whether the profile reached `labels.layout`: an offset changes the
        bytes, and a profile of no offset prints what no profile does."""
        put_profiles(client, admin["headers"], [{"name": "Hall printer", "right_mm": 1}, {"name": "Level"}])
        book = numbered(client, admin["headers"], make_book(admin["headers"]))

        plain, level, moved = (
            pdf(client, admin["headers"], [book["id"]], **({"profile": name} if name else {})).content
            for name in (None, "Level", "Hall printer")
        )

        assert plain == level
        assert moved != plain

    def test_only_an_admin_may_set_them(self, client, member):
        assert put_profiles(client, member["headers"], [{"name": "Hall printer"}]).status_code == 403


class TestTheCalibrationPage:
    def test_it_is_one_sheet_of_the_stock_under_the_profile_named(self, client, admin, member):
        put_stocks(client, admin["headers"], [OWN_STOCK])
        put_profiles(client, admin["headers"], [{"name": "Hall printer", "right_mm": 1}])

        res = calibrate(client, member["headers"], stock="Our spine sheet", profile="Hall printer")

        assert (res.status_code, res.headers["content-type"]) == (200, "application/pdf")
        assert res.headers["content-disposition"].startswith('attachment; filename="endpaper-calibration-')
        assert page_count(res.content) == 1

    def test_its_outlines_are_where_the_profile_named_prints(self, client, admin, member):
        """The bytes the door sends are the page `labels.calibration` draws for
        that profile, and not the one it draws for no profile."""
        put_profiles(client, admin["headers"], [{"name": "Hall printer", "right_mm": 1, "down_mm": -0.5}])
        stock = labels.STOCKS[STOCK]
        mm = labels.POINTS_PER_MM
        hall = labels.PrinterProfile("Hall printer", right=1 * mm, down=-0.5 * mm)

        res = calibrate(client, member["headers"], profile="Hall printer")

        assert res.content == labels.render_calibration(labels.calibration(stock, hall))
        assert res.content != labels.render_calibration(labels.calibration(stock, labels.NO_PROFILE))

    @pytest.mark.parametrize("body", [{"stock": "No such sheet"}, {"profile": "Office printer"}])
    def test_a_stock_or_profile_nobody_set_is_400(self, client, member, body):
        assert calibrate(client, member["headers"], **body).status_code == 400
