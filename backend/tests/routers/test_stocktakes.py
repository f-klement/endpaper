"""Tests for backend/routers/stocktakes.py."""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import event, select

import accession
import models
import settings_store
import tallies
from database import engine
from enums import LIVE_PICKUP_STATES, BookFormat, OwnershipStatus, PrintRole, SettingKey
from models import Book, Collection, PrintJob, PrintJobItem, Stocktake, StocktakeSighting
from routers import stocktakes
from routers.books import FILING_INTO_A_MARKED_COLLECTION
from schemas import StocktakeSightingsIn
from tests.helpers import a_pickup, licensed

SHELF = "Shelf A"
ISBN = "9780306406157"
HTTPS = {"X-Forwarded-Proto": "https"}
#: Two instants a walk's clock is set to: a scan, then the close.
SCANNED = datetime(2026, 11, 27, 10, 0)
CLOSED = datetime(2026, 11, 27, 11, 0)


def _shelved(make_book, account, db, **fields) -> tuple[int, str]:
    """A copy recorded on `SHELF`, labelled; its id and its accession number."""
    book_id = make_book(account["headers"], location=SHELF, **fields)["id"]
    code = accession.mint(book_id)
    db.get(Book, book_id).accession = code
    db.commit()
    return book_id, code


def _start(client, headers) -> int:
    res = client.post("/api/stocktakes", json={"location": SHELF}, headers=headers)
    assert res.status_code == 201, res.text
    return res.json()["id"]


def _batch(*codes: str, prefix: str = "s") -> dict:
    return {
        "sightings": [
            {"scanned": code, "seen_at": "2026-11-27T10:00:00Z", "client_id": f"{prefix}{index}"}
            for index, code in enumerate(codes)
        ]
    }


def _push(client, headers, stocktake_id: int, *codes: str, prefix: str = "s"):
    return client.post(
        f"/api/stocktakes/{stocktake_id}/sightings", json=_batch(*codes, prefix=prefix), headers=headers
    )


def _scan(client, headers, stocktake_id: int, *codes: str, prefix: str = "s") -> dict:
    """Push the codes as one batch and read the report back."""
    res = _push(client, headers, stocktake_id, *codes, prefix=prefix)
    assert res.status_code == 200, res.text
    return client.get(f"/api/stocktakes/{stocktake_id}", headers=headers).json()["report"]


def _ids(copies: list[dict]) -> set[int]:
    return {copy["book_id"] for copy in copies}


def _station_for(client, account) -> dict[str, str]:
    """A joined station's headers, enrolled for `account` by that account, an admin."""
    shown = client.post(
        "/api/stations",
        json={"user_id": account["user"]["id"], "label": "Shelf phone"},
        headers=account["headers"] | HTTPS,
    )
    assert shown.status_code == 201, shown.text
    redeemed = client.post("/api/stations/redeem", json={"secret": shown.json()["secret"]}, headers=HTTPS)
    assert redeemed.status_code == 200, redeemed.text
    return {"Authorization": f"Bearer {redeemed.json()['access_token']}"}


class TestWhatAStocktakeReports:
    def test_a_copy_expected_and_not_seen_is_missing_and_one_filed_elsewhere_is_unexpected(
        self, client, member, make_book, db
    ):
        here, _ = _shelved(make_book, member, db)
        elsewhere = make_book(member["headers"], location="Shelf B")["id"]
        code = accession.mint(elsewhere)
        db.get(Book, elsewhere).accession = code
        db.commit()
        report = _scan(client, member["headers"], _start(client, member["headers"]), code)
        assert (_ids(report["missing"]), _ids(report["unexpected"])) == ({here}, {elsewhere})

    def test_each_unexpected_copy_says_how_it_was_matched_and_keeps_it_when_closed(
        self, client, member, make_book, db
    ):
        by_label = make_book(member["headers"], location="Shelf B")["id"]
        by_isbn = make_book(member["headers"], location="Shelf B")["id"]
        code = accession.mint(by_label)
        db.get(Book, by_label).accession = code
        db.get(Book, by_isbn).isbn = ISBN
        db.commit()
        stocktake_id = _start(client, member["headers"])
        _scan(client, member["headers"], stocktake_id, code, ISBN)
        closed = client.post(f"/api/stocktakes/{stocktake_id}/close", headers=member["headers"])
        matched = {copy["book_id"]: copy["matched_by"] for copy in closed.json()["report"]["unexpected"]}
        assert matched == {by_label: "label", by_isbn: "isbn"}

    def test_another_members_private_copy_on_the_shelf_reads_unknown(
        self, client, member, other_user, make_book, db
    ):
        private, code = _shelved(make_book, other_user, db, is_private=True)
        report = _scan(client, member["headers"], _start(client, member["headers"]), code)
        assert report["unknown"] == [code]
        assert private not in _ids(report["missing"] + report["unexpected"])

    def test_an_unknown_code_creates_no_book(self, client, member, db):
        before = db.query(Book).count()
        report = _scan(client, member["headers"], _start(client, member["headers"]), "9781234567897")
        assert (report["unknown"], db.query(Book).count()) == (["9781234567897"], before)

    def test_two_scans_of_one_isbn_account_for_two_copies(self, client, member, make_book, db):
        for _ in range(2):
            book_id, _ = _shelved(make_book, member, db)
            db.get(Book, book_id).isbn = ISBN
        db.commit()
        report = _scan(client, member["headers"], _start(client, member["headers"]), ISBN, ISBN)
        assert (report["missing"], report["unknown"]) == ([], [])

    def test_a_copy_on_loan_is_on_loan_not_missing(self, client, admin, make_book, db):
        book_id, _ = _shelved(make_book, admin, db)
        lent = client.post(
            "/api/loans", json={"book_id": book_id, "loaned_to_name": "Kim"}, headers=admin["headers"]
        )
        assert lent.status_code == 201, lent.text
        report = client.get(
            f"/api/stocktakes/{_start(client, admin['headers'])}", headers=admin["headers"]
        ).json()
        assert (_ids(report["report"]["on_loan"]), report["report"]["missing"]) == ({book_id}, [])

    def test_a_withdrawn_copy_is_not_expected_and_reads_unexpected_when_seen(
        self, client, member, make_book, db
    ):
        book_id, code = _shelved(make_book, member, db)
        db.get(Book, book_id).ownership = OwnershipStatus.WITHDRAWN
        db.commit()
        stocktake_id = _start(client, member["headers"])
        report = client.get(f"/api/stocktakes/{stocktake_id}", headers=member["headers"]).json()["report"]
        assert report["missing"] == []
        assert _ids(_scan(client, member["headers"], stocktake_id, code)["unexpected"]) == {book_id}

    def test_a_lost_copy_is_not_expected_and_reads_unexpected_and_lost_when_seen(
        self, client, member, make_book, db
    ):
        book_id, code = _shelved(make_book, member, db)
        db.get(Book, book_id).ownership = OwnershipStatus.LOST
        db.commit()
        stocktake_id = _start(client, member["headers"])
        report = client.get(f"/api/stocktakes/{stocktake_id}", headers=member["headers"]).json()["report"]
        assert report["missing"] == []
        seen = _scan(client, member["headers"], stocktake_id, code)["unexpected"]
        assert [(copy["book_id"], copy["ownership"]) for copy in seen] == [(book_id, "lost")]


class TestSightings:
    def test_a_repeated_batch_does_not_double(self, client, member, make_book, db):
        book_id, _ = _shelved(make_book, member, db)
        db.get(Book, book_id).isbn = ISBN
        _shelved(make_book, member, db)
        db.commit()
        stocktake_id = _start(client, member["headers"])
        _scan(client, member["headers"], stocktake_id, ISBN)
        report = _scan(client, member["headers"], stocktake_id, ISBN)
        assert (report["sightings"], len(report["missing"]), report["unknown"]) == (1, 1, [])

    def test_wedge_noise_is_dropped_from_a_code(self, client, member, make_book, db):
        _, code = _shelved(make_book, member, db)
        report = _scan(client, member["headers"], _start(client, member["headers"]), f"{code}\n")
        assert report["missing"] == []


class TestWhoseStocktake:
    @pytest.mark.parametrize(
        ("method", "suffix", "body"),
        [
            ("GET", "", lambda book_id: None),
            ("POST", "/close", lambda book_id: None),
            ("GET", "/copies?q=Test", lambda book_id: None),
            (
                "POST",
                "/ticks",
                lambda book_id: {"book_id": book_id, "seen_at": "2026-11-27T10:00:00Z", "client_id": "x"},
            ),
            (
                "POST",
                "/sightings",
                lambda book_id: {
                    "sightings": [{"scanned": ISBN, "seen_at": "2026-11-27T10:00:00Z", "client_id": "x"}]
                },
            ),
        ],
    )
    def test_another_members_stocktake_is_404(
        self, client, member, other_user, make_book, method, suffix, body
    ):
        """Answered as a stocktake nobody started is, on a route the starter is served by.

        The starter's request comes last, so a missing route, whose bare 404
        reads alike for both strangers, fails here rather than passing.
        """
        payload = body(make_book(member["headers"])["id"])
        stocktake_id = _start(client, member["headers"])

        def asked(by: dict, of: int):
            return client.request(method, f"/api/stocktakes/{of}{suffix}", json=payload, headers=by)

        refused = asked(other_user["headers"], stocktake_id)
        nobodys = asked(other_user["headers"], stocktake_id + 1000)
        assert (refused.status_code, refused.json()) == (nobodys.status_code, nobodys.json())
        assert refused.json() == {"detail": "Stocktake not found"}
        assert asked(member["headers"], stocktake_id).status_code == 200

    def test_a_station_leaves_its_members_private_copies_out(self, client, admin, make_book, db):
        _, code = _shelved(make_book, admin, db, is_private=True)
        station = _station_for(client, admin)
        report = _scan(client, station, _start(client, station), code)
        assert (report["missing"], report["unknown"]) == ([], [code])

    def test_a_station_is_answered_404_for_a_stocktake_its_members_session_started(self, client, admin):
        stocktake_id = _start(client, admin["headers"])
        assert (
            client.get(f"/api/stocktakes/{stocktake_id}", headers=_station_for(client, admin)).status_code
            == 404
        )


def _search(client, headers, stocktake_id: int, text: str) -> list[dict]:
    res = client.get(f"/api/stocktakes/{stocktake_id}/copies", params={"q": text}, headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


class TestSearchingForACopy:
    def test_a_search_finds_a_copy_by_title_with_its_numbers_and_shelf(self, client, member, make_book, db):
        book_id = make_book(member["headers"], title="Der Nachsommer", location=SHELF)["id"]
        db.get(Book, book_id).existing_number = "K-1931"
        db.commit()
        found = _search(client, member["headers"], _start(client, member["headers"]), "nachsommer")
        assert [(c["book_id"], c["existing_number"], c["location"]) for c in found] == [
            (book_id, "K-1931", SHELF)
        ]

    def test_another_members_private_copy_is_not_found(self, client, member, other_user, make_book):
        make_book(other_user["headers"], title="Der Nachsommer", is_private=True)
        assert _search(client, member["headers"], _start(client, member["headers"]), "Nachsommer") == []

    def test_a_stations_search_leaves_its_members_private_copies_out(self, client, admin, make_book):
        make_book(admin["headers"], title="Der Nachsommer", is_private=True)
        station = _station_for(client, admin)
        assert _search(client, station, _start(client, station), "Nachsommer") == []

    def test_a_copy_that_is_not_owned_is_not_offered(self, client, member, make_book, db):
        unconfirmed = make_book(member["headers"], title="Der Nachsommer")["id"]
        owned = make_book(member["headers"], title="Der Nachsommer")["id"]
        db.get(Book, unconfirmed).ownership = OwnershipStatus.UNKNOWN
        db.commit()
        found = _search(client, member["headers"], _start(client, member["headers"]), "Nachsommer")
        assert [copy["book_id"] for copy in found] == [owned]

    def test_a_file_is_not_offered(self, client, member, make_book):
        make_book(member["headers"], title="Der Nachsommer", format=BookFormat.EBOOK.value)
        assert _search(client, member["headers"], _start(client, member["headers"]), "Nachsommer") == []

    def test_files_ahead_of_a_print_copy_do_not_take_the_page_from_it(
        self, client, member, make_book, monkeypatch
    ):
        monkeypatch.setattr(stocktakes, "CANDIDATES_MAX", 2)
        for _ in range(2):
            make_book(member["headers"], title="Der Nachsommer", format=BookFormat.EBOOK.value)
        printed = make_book(member["headers"], title="Der Nachsommer")["id"]
        found = _search(client, member["headers"], _start(client, member["headers"]), "Nachsommer")
        assert [copy["book_id"] for copy in found] == [printed]


def _tick(client, headers, stocktake_id: int, book_id: int, client_id: str = "t"):
    tick = {"book_id": book_id, "seen_at": "2026-11-27T10:00:00Z", "client_id": client_id}
    return client.post(f"/api/stocktakes/{stocktake_id}/ticks", json=tick, headers=headers)


def _unnumbered(make_book, account, db, **fields) -> int:
    """An owned copy older than accession numbers: its id."""
    book_id = make_book(account["headers"], **fields)["id"]
    db.get(Book, book_id).accession = None
    db.commit()
    return book_id


class TestTickingACopy:
    def test_a_tick_numbers_an_owned_copy_that_has_none(self, client, member, make_book, db):
        book_id = _unnumbered(make_book, member, db)
        assert _tick(client, member["headers"], _start(client, member["headers"]), book_id).status_code == 200
        db.expire_all()
        assert db.get(Book, book_id).accession == accession.mint(book_id)

    def test_a_tick_that_numbers_a_copy_queues_its_labels(self, client, member, make_book, db):
        """Owner, Q128: numbered here, so labelled as at every other door."""
        book_id = _unnumbered(make_book, member, db)
        settings_store.set_value(db, SettingKey.PRINT_LABELS_AT_ACCESSION, "true")

        assert _tick(client, member["headers"], _start(client, member["headers"]), book_id).status_code == 200
        queued = db.execute(
            select(PrintJob.role, PrintJobItem.book_id)
            .join(PrintJobItem, PrintJobItem.job_id == PrintJob.id)
            .order_by(PrintJob.id)
        ).all()
        assert [tuple(row) for row in queued] == [
            (PrintRole.SPINE_LABEL.value, book_id),
            (PrintRole.ITEM_LABEL.value, book_id),
        ]

    def test_a_tick_stores_the_copys_number_as_a_search_sighting(self, client, member, make_book, db):
        book_id, code = _shelved(make_book, member, db)
        stocktake_id = _start(client, member["headers"])
        _tick(client, member["headers"], stocktake_id, book_id)
        stored = db.query(StocktakeSighting).filter_by(stocktake_id=stocktake_id).one()
        assert (stored.code, stored.by_search) == (code, True)

    def test_a_ticked_copy_recorded_elsewhere_reads_unexpected_found_by_search(
        self, client, member, make_book, db
    ):
        book_id = _unnumbered(make_book, member, db, location="Shelf B")
        stocktake_id = _start(client, member["headers"])
        _tick(client, member["headers"], stocktake_id, book_id)
        report = client.get(f"/api/stocktakes/{stocktake_id}", headers=member["headers"]).json()["report"]
        assert [(c["book_id"], c["matched_by"]) for c in report["unexpected"]] == [(book_id, "search")]

    def test_a_copy_that_is_not_owned_is_refused_and_left_unnumbered(self, client, member, make_book, db):
        book_id = _unnumbered(make_book, member, db)
        db.get(Book, book_id).ownership = OwnershipStatus.WITHDRAWN
        db.commit()
        res = _tick(client, member["headers"], _start(client, member["headers"]), book_id)
        db.expire_all()
        assert (res.status_code, res.json()["detail"]["code"], db.get(Book, book_id).accession) == (
            409,
            "not_owned",
            None,
        )

    def test_a_licensed_ebook_is_refused_and_left_unnumbered(self, client, member, make_book, db):
        """Ticket 896: a vendor's licensed ebook stands on no shelf, so the walk never ticks it."""
        book_id = _unnumbered(make_book, member, db)
        licensed(db, book_id)
        res = _tick(client, member["headers"], _start(client, member["headers"]), book_id)
        db.expire_all()
        assert (res.status_code, res.json()["detail"]["code"], db.get(Book, book_id).accession) == (
            409,
            stocktakes.NOT_OWNED,
            None,
        )

    def test_a_copy_whose_minted_number_another_copy_carries_is_refused_409_and_left_unnumbered(
        self, client, member, make_book, db
    ):
        """A merge's moved number (`folding._take_the_losers_label`) on another
        row, which the unique index refuses at the flush (`_refuse_a_taken_number`)."""
        book_id = _unnumbered(make_book, member, db)
        holder = make_book(member["headers"])["id"]
        db.get(Book, holder).accession = accession.mint(book_id)
        db.commit()
        stocktake_id = _start(client, member["headers"])
        res = _tick(client, member["headers"], stocktake_id, book_id)
        db.expire_all()
        assert (res.status_code, res.json()["detail"]["code"], db.get(Book, book_id).accession) == (
            409,
            "unnumbered",
            None,
        )
        assert db.query(StocktakeSighting).filter_by(stocktake_id=stocktake_id).count() == 0

    @pytest.mark.parametrize("refusal", ["full", "closed", "unnumbered", "file"])
    def test_a_refused_tick_numbers_nothing_and_adds_no_sighting(
        self, client, member, make_book, db, monkeypatch, refusal
    ):
        """Every refusal comes before the one write to `books`."""
        book_id = _unnumbered(make_book, member, db)
        stocktake_id = _start(client, member["headers"])
        if refusal == "full":
            monkeypatch.setattr(stocktakes, "SIGHTINGS_MAX", 0)
        elif refusal == "closed":
            client.post(f"/api/stocktakes/{stocktake_id}/close", headers=member["headers"])
        elif refusal == "unnumbered":
            monkeypatch.setattr(models, "MAX_SERIAL", book_id - 1)
        else:
            db.get(Book, book_id).format = BookFormat.EBOOK
            db.commit()
        res = _tick(client, member["headers"], stocktake_id, book_id)
        detail = res.json()["detail"]
        db.expire_all()
        assert (
            res.status_code,
            detail["code"] if isinstance(detail, dict) else detail,
            db.get(Book, book_id).accession,
            db.query(StocktakeSighting).filter_by(stocktake_id=stocktake_id).count(),
        ) == ((404, "Book not found", None, 0) if refusal == "file" else (409, refusal, None, 0))

    def test_a_tick_on_a_numbered_copy_keeps_its_number(self, client, member, make_book, db):
        """A number once given is never replaced, the property Q98 rests on."""
        book_id = make_book(member["headers"])["id"]
        kept = accession.mint(book_id + 1000)
        db.get(Book, book_id).accession = kept
        db.commit()
        stocktake_id = _start(client, member["headers"])
        _tick(client, member["headers"], stocktake_id, book_id)
        db.expire_all()
        stored = db.query(StocktakeSighting).filter_by(stocktake_id=stocktake_id).one()
        assert (stored.code, db.get(Book, book_id).accession) == (kept, kept)

    def test_a_tick_sent_twice_adds_nothing(self, client, member, make_book, db):
        book_id, _ = _shelved(make_book, member, db)
        stocktake_id = _start(client, member["headers"])
        _tick(client, member["headers"], stocktake_id, book_id)
        again = _tick(client, member["headers"], stocktake_id, book_id).json()
        assert (again["sightings"], again["added"]) == (1, 0)

    def test_another_members_private_copy_is_404(self, client, member, other_user, make_book):
        """Answered as a copy nobody holds is, in a stocktake that ticks its starter's own copy."""
        unseen = make_book(other_user["headers"], is_private=True)["id"]
        own = make_book(member["headers"])["id"]
        stocktake_id = _start(client, member["headers"])
        refused = _tick(client, member["headers"], stocktake_id, unseen, client_id="unseen")
        nobodys = _tick(client, member["headers"], stocktake_id, unseen + 1000, client_id="nobody")
        assert (refused.status_code, refused.json()) == (nobodys.status_code, nobodys.json())
        assert refused.json() == {"detail": "Book not found"}
        assert _tick(client, member["headers"], stocktake_id, own, client_id="own").status_code == 200

    def test_a_stations_tick_on_its_members_private_copy_is_404(self, client, admin, make_book):
        """Answered as a copy nobody holds is, in a stocktake that ticks the member's shared copy."""
        private = make_book(admin["headers"], is_private=True)["id"]
        shared = make_book(admin["headers"])["id"]
        station = _station_for(client, admin)
        stocktake_id = _start(client, station)
        refused = _tick(client, station, stocktake_id, private, client_id="private")
        nobodys = _tick(client, station, stocktake_id, private + 1000, client_id="nobody")
        assert (refused.status_code, refused.json()) == (nobodys.status_code, nobodys.json())
        assert refused.json() == {"detail": "Book not found"}
        assert _tick(client, station, stocktake_id, shared, client_id="shared").status_code == 200


class TestClosing:
    def test_a_closed_stocktake_keeps_its_report_as_it_stood(self, client, member, make_book, db):
        book_id, _ = _shelved(make_book, member, db)
        stocktake_id = _start(client, member["headers"])
        closed = client.post(f"/api/stocktakes/{stocktake_id}/close", headers=member["headers"]).json()
        db.get(Book, book_id).location = "Shelf B"
        db.commit()
        again = client.get(f"/api/stocktakes/{stocktake_id}", headers=member["headers"]).json()
        assert (again["report"], _ids(again["report"]["missing"])) == (closed["report"], {book_id})

    def test_closing_forgets_the_scans(self, client, member, db):
        stocktake_id = _start(client, member["headers"])
        _scan(client, member["headers"], stocktake_id, ISBN)
        client.post(f"/api/stocktakes/{stocktake_id}/close", headers=member["headers"])
        assert db.query(StocktakeSighting).filter_by(stocktake_id=stocktake_id).count() == 0

    def test_a_closed_stocktake_takes_no_more_scans(self, client, member):
        stocktake_id = _start(client, member["headers"])
        client.post(f"/api/stocktakes/{stocktake_id}/close", headers=member["headers"])
        batch = {"sightings": [{"scanned": ISBN, "seen_at": "2026-11-27T10:00:00Z", "client_id": "late"}]}
        res = client.post(f"/api/stocktakes/{stocktake_id}/sightings", json=batch, headers=member["headers"])
        assert res.status_code == 409
        assert res.json()["detail"]["code"] == "closed"

    @pytest.mark.parametrize("write", ["push", "close"])
    def test_a_write_on_a_stocktake_closed_since_it_was_read_is_refused(self, client, member, db, write):
        stocktake_id = _start(client, member["headers"])
        row = db.get(Stocktake, stocktake_id)
        closed = client.post(f"/api/stocktakes/{stocktake_id}/close", headers=member["headers"])
        assert closed.status_code == 200, closed.text
        writes = {
            "push": lambda: stocktakes._append(db, row, StocktakeSightingsIn.model_validate(_batch(ISBN))),
            "close": lambda: stocktakes._freeze(db, row, member["user"]["id"]),
        }
        with pytest.raises(HTTPException) as refused:
            writes[write]()
        assert refused.value.status_code == 409

    def test_a_closed_report_leaves_out_a_copy_its_owner_has_since_made_private(
        self, client, member, other_user, make_book, db
    ):
        theirs, _ = _shelved(make_book, other_user, db)
        stocktake_id = _start(client, member["headers"])
        client.post(f"/api/stocktakes/{stocktake_id}/close", headers=member["headers"])
        db.get(Book, theirs).is_private = True
        db.commit()
        report = client.get(f"/api/stocktakes/{stocktake_id}", headers=member["headers"]).json()["report"]
        assert theirs not in _ids(report["missing"])

    def test_a_closed_report_keeps_the_starters_own_copy_after_it_is_deleted(
        self, client, member, make_book, db
    ):
        book_id, _ = _shelved(make_book, member, db)
        stocktake_id = _start(client, member["headers"])
        client.post(f"/api/stocktakes/{stocktake_id}/close", headers=member["headers"])
        db.delete(db.get(Book, book_id))
        db.commit()
        report = client.get(f"/api/stocktakes/{stocktake_id}", headers=member["headers"]).json()["report"]
        assert _ids(report["missing"]) == {book_id}

    def test_a_report_frozen_by_this_release_still_reads(self, client, member, make_book, db):
        book_id, _ = _shelved(make_book, member, db)
        stocktake_id = _start(client, member["headers"])
        row = db.get(Stocktake, stocktake_id)
        row.frozen_result = FROZEN_V1 % book_id
        row.closed_at = row.started_at
        db.commit()
        res = client.get(f"/api/stocktakes/{stocktake_id}", headers=member["headers"])
        assert res.status_code == 200, res.text
        assert (_ids(res.json()["report"]["missing"]), res.json()["report"]["unknown"]) == (
            {book_id},
            ["9781234567897"],
        )
        assert res.json()["report"]["missing"][0]["matched_by"] is None

    def test_a_station_started_stocktake_closed_by_the_members_session_keeps_private_copies_out(
        self, client, admin, make_book, db
    ):
        _, code = _shelved(make_book, admin, db, is_private=True)
        station = _station_for(client, admin)
        stocktake_id = _start(client, station)
        _push(client, station, stocktake_id, code)
        closed = client.post(f"/api/stocktakes/{stocktake_id}/close", headers=admin["headers"])
        assert (closed.json()["report"]["missing"], closed.json()["report"]["unknown"]) == ([], [code])


#: A report as this release freezes it. Every stocktake closed before a field
#: is added to `StocktakeFrozenCopy` or `StocktakeFrozen` reads back through those models.
FROZEN_V1 = (
    '{"version":1,"sightings":1,"missing":[{"book_id":%d,"title":"Test Book","author":"Test Author",'
    '"accession":null,"isbn":null,"location":"Shelf A","own":true}],"on_loan":[],"unexpected":[],'
    '"seen_while_out":[],"unknown":["9781234567897"]}'
)


class TestWhichCopyAnIsbnNames:
    def test_an_owned_copy_outranks_an_older_reading_history_row(
        self, client, member, other_user, make_book, db
    ):
        borrowed = make_book(other_user["headers"])["id"]
        owned = make_book(member["headers"], location="Shelf B")["id"]
        db.get(Book, borrowed).ownership = OwnershipStatus.NOT_OWNED
        for book_id in (borrowed, owned):
            db.get(Book, book_id).isbn = ISBN
        db.commit()
        report = _scan(client, member["headers"], _start(client, member["headers"]), ISBN)
        assert _ids(report["unexpected"]) == {owned}


class TestPushing:
    def test_a_push_says_what_it_added_and_a_repeated_client_id_adds_nothing(self, client, member):
        stocktake_id = _start(client, member["headers"])
        batch = _batch(ISBN, ISBN)
        batch["sightings"][1]["client_id"] = batch["sightings"][0]["client_id"]
        first = client.post(
            f"/api/stocktakes/{stocktake_id}/sightings", json=batch, headers=member["headers"]
        )
        again = client.post(
            f"/api/stocktakes/{stocktake_id}/sightings", json=batch, headers=member["headers"]
        )
        assert (first.json(), again.json()) == (
            {"id": stocktake_id, "sightings": 1, "added": 1},
            {"id": stocktake_id, "sightings": 1, "added": 0},
        )

    def test_a_batch_past_the_stocktakes_cap_is_refused_whole(self, client, member, db, monkeypatch):
        monkeypatch.setattr(stocktakes, "SIGHTINGS_MAX", 2)
        stocktake_id = _start(client, member["headers"])
        refused = _push(client, member["headers"], stocktake_id, ISBN, ISBN, ISBN)
        assert (refused.status_code, refused.json()["detail"]["code"]) == (409, "full")
        assert db.query(StocktakeSighting).filter_by(stocktake_id=stocktake_id).count() == 0

    @pytest.mark.parametrize(
        "batch",
        [_batch(*[ISBN] * 201), _batch("97803\x0706406157")],
        ids=["past the batch size", "a control character inside a code"],
    )
    def test_a_malformed_batch_is_422(self, client, member, batch):
        stocktake_id = _start(client, member["headers"])
        res = client.post(f"/api/stocktakes/{stocktake_id}/sightings", json=batch, headers=member["headers"])
        assert res.status_code == 422

    def test_reading_a_report_costs_the_same_however_many_audiobooks_stand_there(
        self, client, member, make_book, db
    ):
        stocktake_id = _start(client, member["headers"])
        _push(client, member["headers"], stocktake_id, ISBN)

        def audiobooks(count: int) -> None:
            for _ in range(count):
                book_id, _ = _shelved(make_book, member, db)
                db.get(Book, book_id).format = BookFormat.AUDIOBOOK
                db.get(Book, book_id).isbn = ISBN
            db.commit()

        audiobooks(1)
        one = _selects(client, member["headers"], f"/api/stocktakes/{stocktake_id}")
        audiobooks(2)
        assert _selects(client, member["headers"], f"/api/stocktakes/{stocktake_id}") == one


def _selects(client, headers, url: str) -> int:
    statements: list[str] = []

    def record(conn, cursor, statement, *rest) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        assert client.get(url, headers=headers).status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", record)
    return sum(1 for statement in statements if statement.lstrip().upper().startswith("SELECT"))


class TestOpenStocktakes:
    def test_a_member_past_the_open_cap_is_refused_a_new_one(self, client, member, monkeypatch):
        monkeypatch.setattr(stocktakes, "OPEN_MAX", 1)
        _start(client, member["headers"])
        res = client.post("/api/stocktakes", json={"location": SHELF}, headers=member["headers"])
        assert res.status_code == 409

    def test_the_list_names_the_callers_open_stocktakes_and_a_station_only_its_own(self, client, admin):
        closed, still_open = _start(client, admin["headers"]), _start(client, admin["headers"])
        client.post(f"/api/stocktakes/{closed}/close", headers=admin["headers"])
        listed = client.get("/api/stocktakes", headers=admin["headers"]).json()
        on_the_station = client.get("/api/stocktakes", headers=_station_for(client, admin)).json()
        assert ([row["id"] for row in listed], on_the_station) == ([still_open], [])


class TestACopyPutAside:
    """A copy put aside for a live pickup never left the library (owner, Q102
    of ticket 825), so the walk expects it on its shelf as any copy in: unseen
    it reads missing, seen it is accounted for and no return goes unrecorded."""

    @pytest.mark.parametrize("state", LIVE_PICKUP_STATES, ids=str)
    def test_an_unseen_held_copy_is_missing_not_on_loan(self, client, admin, make_book, db, state):
        book_id, _ = _shelved(make_book, admin, db)
        a_pickup(db, book_id, state)
        stocktake = _start(client, admin["headers"])
        report = client.get(f"/api/stocktakes/{stocktake}", headers=admin["headers"]).json()["report"]
        assert (report["on_loan"], _ids(report["missing"])) == ([], {book_id})

    @pytest.mark.parametrize("state", LIVE_PICKUP_STATES, ids=str)
    def test_a_seen_held_copy_is_no_return_unrecorded(self, client, admin, make_book, db, state):
        book_id, code = _shelved(make_book, admin, db)
        a_pickup(db, book_id, state)
        report = _scan(client, admin["headers"], _start(client, admin["headers"]), code)
        assert (report["seen_while_out"], report["missing"]) == ([], [])


class TestWhatAClosedReportKeepsForTheStatistics:
    def test_closing_keeps_the_expected_copies_seen_by_id(self, client, member, make_book, db):
        seen, code = _shelved(make_book, member, db)
        _shelved(make_book, member, db)
        stocktake_id = _start(client, member["headers"])
        _scan(client, member["headers"], stocktake_id, code)
        client.post(f"/api/stocktakes/{stocktake_id}/close", headers=member["headers"])
        db.expire_all()
        frozen = json.loads(db.get(Stocktake, stocktake_id).frozen_result)
        assert (frozen["version"], frozen["seen"], frozen["searched"]) == (2, [seen], [])

    def test_closing_keeps_the_copies_ticked_by_search_by_id_and_each_once(
        self, client, member, make_book, db
    ):
        ticked, _ = _shelved(make_book, member, db)
        stocktake_id = _start(client, member["headers"])
        _tick(client, member["headers"], stocktake_id, ticked, client_id="t1")
        _tick(client, member["headers"], stocktake_id, ticked, client_id="t2")
        client.post(f"/api/stocktakes/{stocktake_id}/close", headers=member["headers"])
        db.expire_all()
        assert json.loads(db.get(Stocktake, stocktake_id).frozen_result)["searched"] == [ticked]


class TestAClaimedCopySeenComesBack:
    """A copy seen while out whose loan is claimed returned comes back at the
    close (ticket 844, owner Q189); an unclaimed one stays out."""

    @staticmethod
    def _lent_and_seen(
        client, admin, make_book, db, *, claimed: bool, borrower: dict | None = None, days_late: int = 0
    ) -> tuple[int, dict]:
        """A copy lent to `borrower`, a typed name unless given, due `days_late` days ago where
        that is more than none, claimed if `claimed`, then seen at a stocktake that closes."""
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        db.commit()
        book_id, code = _shelved(make_book, admin, db)
        lent = client.post(
            "/api/loans",
            json={"book_id": book_id} | (borrower or {"loaned_to_name": "Kim"}),
            headers=admin["headers"],
        )
        assert lent.status_code == 201, lent.text
        if days_late:
            due = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=days_late)
            db.get(models.Loan, lent.json()["id"]).due_at = due
            db.commit()
        if claimed:
            claim = client.post(f"/api/loans/{lent.json()['id']}/claim", headers=admin["headers"])
            assert claim.status_code == 200, claim.text
        stocktake_id = _start(client, admin["headers"])
        _scan(client, admin["headers"], stocktake_id, code)
        closed = client.post(f"/api/stocktakes/{stocktake_id}/close", headers=admin["headers"])
        assert closed.status_code == 200, closed.text
        db.expire_all()
        return lent.json()["id"], closed.json()["report"]

    def test_the_claimed_loan_is_returned_and_the_report_keeps_it_seen_while_out(
        self, client, admin, make_book, db
    ):
        loan_id, report = self._lent_and_seen(client, admin, make_book, db, claimed=True)
        assert db.get(models.Loan, loan_id).returned_at is not None
        assert _ids(report["seen_while_out"]) == {db.get(models.Loan, loan_id).book_id}

    def test_the_claimed_loan_is_counted_returned_at_the_stocktake(self, client, admin, make_book, db):
        self._lent_and_seen(client, admin, make_book, db, claimed=True)
        returned = db.query(models.TallyMonth).filter(models.TallyMonth.measure == "returned").one()
        assert returned.door == "stocktake"

    def test_a_late_claimed_loan_of_a_patron_under_suspending_terms_suspends_them(
        self, client, admin, make_book, db
    ):
        """Ticket 858: the stocktake's return is a return, its late days counted to the claim."""
        import circulation

        circulation.set_rule(
            db,
            replace(circulation.DEFAULT_RULE, suspension_days_per_late_day=1, suspension_max_days=30),
        )
        patron = models.Patron(card_number="S1", surname="Lee")
        db.add(patron)
        db.commit()
        borrower = {"loaned_to_patron_id": patron.id}
        self._lent_and_seen(client, admin, make_book, db, claimed=True, borrower=borrower, days_late=5)

        [block] = db.query(models.PatronBlock).all()
        assert (block.patron_id, block.kind, block.reason.startswith("Days late: 5.")) == (
            patron.id,
            "suspension",
            True,
        )

    def test_an_unclaimed_loan_seen_while_out_stays_out(self, client, admin, make_book, db):
        loan_id, _ = self._lent_and_seen(client, admin, make_book, db, claimed=False)
        assert db.get(models.Loan, loan_id).returned_at is None

    def test_an_isbn_scan_does_not_return_a_claimed_copy_nobody_saw(self, client, admin, make_book, db):
        """Two copies of one title, one on the shelf, one out and claimed: the
        ISBN scanned twice, a scanner bounce, accounts for the claimed copy too,
        but proves nothing of which copy stood there, so its loan stays open."""
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        db.commit()
        shelved, _ = _shelved(make_book, admin, db)
        claimed, _ = _shelved(make_book, admin, db)
        for book_id in (shelved, claimed):
            db.get(Book, book_id).isbn = ISBN
        db.commit()
        lent = client.post(
            "/api/loans", json={"book_id": claimed, "loaned_to_name": "Kim"}, headers=admin["headers"]
        )
        assert lent.status_code == 201, lent.text
        claim = client.post(f"/api/loans/{lent.json()['id']}/claim", headers=admin["headers"])
        assert claim.status_code == 200, claim.text
        stocktake_id = _start(client, admin["headers"])
        _scan(client, admin["headers"], stocktake_id, ISBN, ISBN)
        closed = client.post(f"/api/stocktakes/{stocktake_id}/close", headers=admin["headers"])
        assert closed.status_code == 200, closed.text
        db.expire_all()
        assert _ids(closed.json()["report"]["seen_while_out"]) == {claimed}
        assert db.get(models.Loan, lent.json()["id"]).returned_at is None

    def test_a_claimed_loan_opened_during_the_walk_stays_open(self, client, admin, make_book, db):
        """Scanned on its shelf, then lent and claimed: the sighting predates that loan."""
        settings_store.set_value(db, SettingKey.LIBRARY_MODE, "true")
        db.commit()
        book_id, code = _shelved(make_book, admin, db)
        stocktake_id = _start(client, admin["headers"])
        # An hour back, so the loan cannot share the walk's second.
        db.get(Stocktake, stocktake_id).started_at -= timedelta(hours=1)
        db.commit()
        _scan(client, admin["headers"], stocktake_id, code)
        loan_id = _lent(client, admin, book_id)
        claim = client.post(f"/api/loans/{loan_id}/claim", headers=admin["headers"])
        assert claim.status_code == 200, claim.text
        closed = client.post(f"/api/stocktakes/{stocktake_id}/close", headers=admin["headers"])
        assert closed.status_code == 200, closed.text
        db.expire_all()
        assert db.get(models.Loan, loan_id).returned_at is None


class TestTheLastSeenDate:
    """A walk stamps each copy it saw last seen (ticket 866, owner Q399): a
    label or a tick when it is scanned, a copy an ISBN accounted for at the
    close, and never a copy recorded out that only an ISBN named (Q189)."""

    @staticmethod
    def _clock(monkeypatch, at: datetime) -> None:
        monkeypatch.setattr(stocktakes, "_now", lambda: at)

    @staticmethod
    def _stamps(db, *book_ids: int) -> dict[int, datetime | None]:
        db.expire_all()
        return {book_id: db.get(Book, book_id).last_seen_at for book_id in book_ids}

    def test_a_label_scan_stamps_its_copy_on_an_open_walk(self, client, member, make_book, db, monkeypatch):
        book_id, code = _shelved(make_book, member, db)
        self._clock(monkeypatch, SCANNED)
        _scan(client, member["headers"], _start(client, member["headers"]), code)
        assert self._stamps(db, book_id) == {book_id: SCANNED}

    def test_a_tick_stamps_its_copy_on_an_open_walk(self, client, member, make_book, db, monkeypatch):
        book_id = _unnumbered(make_book, member, db, location=SHELF)
        self._clock(monkeypatch, SCANNED)
        res = _tick(client, member["headers"], _start(client, member["headers"]), book_id)
        assert res.status_code == 200, res.text
        assert self._stamps(db, book_id) == {book_id: SCANNED}

    def test_the_close_stamps_what_an_isbn_accounted_for_and_keeps_a_labels_scan_time(
        self, client, member, make_book, db, monkeypatch
    ):
        labelled, code = _shelved(make_book, member, db)
        by_isbn, _ = _shelved(make_book, member, db)
        missing, _ = _shelved(make_book, member, db)
        misfiled = make_book(member["headers"], location="Shelf B")["id"]
        for book_id in (by_isbn, misfiled):
            db.get(Book, book_id).isbn = ISBN
        db.commit()
        stocktake_id = _start(client, member["headers"])
        self._clock(monkeypatch, SCANNED)
        _scan(client, member["headers"], stocktake_id, code, ISBN, ISBN)
        self._clock(monkeypatch, CLOSED)
        closed = client.post(f"/api/stocktakes/{stocktake_id}/close", headers=member["headers"])
        assert closed.status_code == 200, closed.text
        assert self._stamps(db, labelled, by_isbn, missing, misfiled) == {
            labelled: SCANNED,
            by_isbn: CLOSED,
            missing: None,
            misfiled: CLOSED,
        }

    def test_a_copy_seen_out_by_its_label_is_stamped_and_its_loan_stays_open(
        self, client, admin, make_book, db
    ):
        book_id, code = _shelved(make_book, admin, db)
        loan_id = _lent(client, admin, book_id)
        stocktake_id = _start(client, admin["headers"])
        _scan(client, admin["headers"], stocktake_id, code)
        closed = client.post(f"/api/stocktakes/{stocktake_id}/close", headers=admin["headers"]).json()
        assert _ids(closed["report"]["seen_while_out"]) == {book_id}
        assert self._stamps(db, book_id)[book_id] is not None
        assert db.get(models.Loan, loan_id).returned_at is None

    def test_a_copy_seen_out_only_by_isbn_is_not_stamped(self, client, admin, make_book, db):
        """An ISBN names a title: the copy scanned may be a second one misfiled here."""
        book_id, _ = _shelved(make_book, admin, db, isbn=ISBN)
        _lent(client, admin, book_id)
        stocktake_id = _start(client, admin["headers"])
        _scan(client, admin["headers"], stocktake_id, ISBN)
        closed = client.post(f"/api/stocktakes/{stocktake_id}/close", headers=admin["headers"]).json()
        assert _ids(closed["report"]["seen_while_out"]) == {book_id}
        assert self._stamps(db, book_id) == {book_id: None}

    def test_a_stations_walk_leaves_a_members_private_copy_unstamped(self, client, admin, make_book, db):
        """Scanned from the member's own session, whose Session carries no station mark."""
        book_id, code = _shelved(make_book, admin, db, is_private=True)
        station = _station_for(client, admin)
        stocktake_id = _start(client, station)
        _scan(client, admin["headers"], stocktake_id, code)
        closed = client.post(f"/api/stocktakes/{stocktake_id}/close", headers=station)
        assert closed.status_code == 200, closed.text
        assert self._stamps(db, book_id) == {book_id: None}


def _lent(client, account, book_id: int, borrower: str = "Kim") -> int:
    lent = client.post(
        "/api/loans", json={"book_id": book_id, "loaned_to_name": borrower}, headers=account["headers"]
    )
    assert lent.status_code == 201, lent.text
    return lent.json()["id"]


class TestReturnItNow:
    """A copy seen while out carries the loan the walk saw it out on, and only
    that loan is returned from the report (ticket 866, owner Q399)."""

    @staticmethod
    def _closed_over_a_loan(client, admin, make_book, db) -> tuple[int, int, int]:
        """A copy lent, then seen by its label on a walk now closed: the copy, the loan, the walk."""
        book_id, code = _shelved(make_book, admin, db)
        loan_id = _lent(client, admin, book_id)
        stocktake_id = _start(client, admin["headers"])
        _scan(client, admin["headers"], stocktake_id, code)
        closed = client.post(f"/api/stocktakes/{stocktake_id}/close", headers=admin["headers"])
        assert closed.status_code == 200, closed.text
        return book_id, loan_id, stocktake_id

    @staticmethod
    def _seen_out(client, headers, stocktake_id: int) -> list[dict]:
        res = client.get(f"/api/stocktakes/{stocktake_id}", headers=headers)
        assert res.status_code == 200, res.text
        return res.json()["report"]["seen_while_out"]

    @staticmethod
    def _used_here(db) -> int:
        db.expire_all()
        used = models.TallyMonth.measure == tallies.Measure.USED_HERE.value
        rows = db.query(models.TallyMonth).filter(used)
        return sum(row.value for row in rows)

    def test_a_closed_report_names_the_loan_the_walk_saw(self, client, admin, make_book, db):
        book_id, loan_id, stocktake_id = self._closed_over_a_loan(client, admin, make_book, db)
        (copy,) = self._seen_out(client, admin["headers"], stocktake_id)
        assert (copy["book_id"], copy["loan_id"]) == (book_id, loan_id)

    def test_the_loan_named_is_returned_by_its_id_and_leaves_the_report(self, client, admin, make_book, db):
        _, loan_id, stocktake_id = self._closed_over_a_loan(client, admin, make_book, db)
        back = client.put(f"/api/loans/{loan_id}/return", headers=admin["headers"])
        assert back.status_code == 200, back.text
        (copy,) = self._seen_out(client, admin["headers"], stocktake_id)
        assert copy["loan_id"] is None

    def test_a_loan_returned_since_is_refused_and_records_no_use(self, client, admin, make_book, db):
        book_id, loan_id, stocktake_id = self._closed_over_a_loan(client, admin, make_book, db)
        desk = client.post("/api/loans/desk/return", json={"book_id": book_id}, headers=admin["headers"])
        assert desk.status_code == 200, desk.text
        used = self._used_here(db)
        (copy,) = self._seen_out(client, admin["headers"], stocktake_id)
        again = client.put(f"/api/loans/{loan_id}/return", headers=admin["headers"])
        assert (copy["loan_id"], again.status_code, self._used_here(db)) == (None, 400, used)

    def test_another_patrons_later_loan_is_never_returned(self, client, admin, make_book, db):
        book_id, loan_id, stocktake_id = self._closed_over_a_loan(client, admin, make_book, db)
        back = client.put(f"/api/loans/{loan_id}/return", headers=admin["headers"])
        assert back.status_code == 200, back.text
        later = _lent(client, admin, book_id, borrower="Lee")
        (copy,) = self._seen_out(client, admin["headers"], stocktake_id)
        again = client.put(f"/api/loans/{loan_id}/return", headers=admin["headers"])
        db.expire_all()
        assert (copy["loan_id"], again.status_code) == (None, 400)
        assert db.get(models.Loan, later).returned_at is None

    def test_a_copy_an_isbn_named_carries_no_loan(self, client, admin, make_book, db):
        book_id, _ = _shelved(make_book, admin, db, isbn=ISBN)
        _lent(client, admin, book_id)
        stocktake_id = _start(client, admin["headers"])
        (copy,) = _scan(client, admin["headers"], stocktake_id, ISBN)["seen_while_out"]
        assert (copy["book_id"], copy["loan_id"]) == (book_id, None)

    def test_a_loan_opened_during_the_walk_is_not_offered(self, client, admin, make_book, db):
        """Scanned on its shelf, then lent at the desk: the walk never saw that loan."""
        book_id, code = _shelved(make_book, admin, db)
        stocktake_id = _start(client, admin["headers"])
        # An hour back, so the loan cannot share the walk's second.
        db.get(Stocktake, stocktake_id).started_at -= timedelta(hours=1)
        db.commit()
        _scan(client, admin["headers"], stocktake_id, code)
        _lent(client, admin, book_id)
        closed = client.post(f"/api/stocktakes/{stocktake_id}/close", headers=admin["headers"])
        assert closed.status_code == 200, closed.text
        (copy,) = self._seen_out(client, admin["headers"], stocktake_id)
        assert (copy["book_id"], copy["loan_id"]) == (book_id, None)

    def test_a_station_returns_the_loan_its_walk_saw(self, client, admin, make_book, db):
        book_id, code = _shelved(make_book, admin, db)
        loan_id = _lent(client, admin, book_id)
        station = _station_for(client, admin)
        stocktake_id = _start(client, station)
        (copy,) = _scan(client, station, stocktake_id, code)["seen_while_out"]
        back = client.put(f"/api/loans/{copy['loan_id']}/return", headers=station)
        assert (back.status_code, copy["loan_id"]) == (200, loan_id)


def _a_collection(db, access: str = "open", name: str = "Reference") -> int:
    shelf = Collection(name=name, name_folded=name.casefold(), access=access)
    db.add(shelf)
    db.commit()
    return shelf.id


def _filed(make_book, account, db, collection_id: int, **fields) -> tuple[int, str]:
    """A copy filed in `collection_id`, labelled; its id and its accession number."""
    book_id, code = _shelved(make_book, account, db, **fields)
    db.get(Book, book_id).collection_id = collection_id
    db.commit()
    return book_id, code


def _start_walking(client, headers, collection_id: int) -> int:
    res = client.post("/api/stocktakes", json={"collection_id": collection_id}, headers=headers)
    assert res.status_code == 201, res.text
    return res.json()["id"]


class TestAStocktakeOfACollection:
    """A stocktake may start from a collection as well as a location (ticket
    824 phase 4, owner Q257), told only what Shelving tells its starter."""

    def test_it_expects_the_copies_filed_there_and_reads_one_filed_elsewhere_unexpected(
        self, client, member, make_book, db
    ):
        reference = _a_collection(db)
        here, _ = _filed(make_book, member, db, reference)
        elsewhere, code = _shelved(make_book, member, db)
        report = _scan(client, member["headers"], _start_walking(client, member["headers"], reference), code)
        assert (_ids(report["missing"]), _ids(report["unexpected"])) == ({here}, {elsewhere})

    def test_it_names_the_collection_walked_and_no_location(self, client, member, db):
        reference = _a_collection(db)
        stocktake_id = _start_walking(client, member["headers"], reference)
        body = client.get(f"/api/stocktakes/{stocktake_id}", headers=member["headers"]).json()
        assert (body["location"], body["collection"]) == (
            None,
            {"id": reference, "name": "Reference", "access": "open"},
        )

    def test_the_open_list_names_the_collection(self, client, member, db):
        reference = _a_collection(db)
        _start_walking(client, member["headers"], reference)
        (listed,) = client.get("/api/stocktakes", headers=member["headers"]).json()
        assert (listed["location"], listed["collection"]["name"]) == (None, "Reference")

    @pytest.mark.parametrize("body", [{"location": SHELF, "collection_id": 1}, {}], ids=["both", "neither"])
    def test_a_walk_names_one_shelf_exactly(self, client, member, db, body):
        _a_collection(db)
        res = client.post("/api/stocktakes", json=body, headers=member["headers"])
        assert res.status_code == 422

    def test_a_member_starting_a_walk_of_a_restricted_collection_is_answered_as_an_unknown_id(
        self, client, member, db
    ):
        archive = _a_collection(db, "restricted", "Archive")
        restricted = client.post(
            "/api/stocktakes", json={"collection_id": archive}, headers=member["headers"]
        )
        unknown = client.post(
            "/api/stocktakes", json={"collection_id": archive + 1}, headers=member["headers"]
        )
        assert (restricted.status_code, restricted.json()) == (unknown.status_code, unknown.json())
        assert (restricted.status_code, db.query(Stocktake).count()) == (400, 0)

    def test_an_admin_walks_a_restricted_collection_and_expects_its_copies(
        self, client, admin, make_book, db
    ):
        archive = _a_collection(db, "restricted", "Archive")
        kept, _ = _filed(make_book, admin, db, archive)
        stocktake_id = _start_walking(client, admin["headers"], archive)
        body = client.get(f"/api/stocktakes/{stocktake_id}", headers=admin["headers"]).json()
        assert (body["collection"]["name"], _ids(body["report"]["missing"])) == ("Archive", {kept})

    def test_an_admins_station_walks_a_restricted_collection(self, client, admin, make_book, db):
        archive = _a_collection(db, "restricted", "Archive")
        _, code = _filed(make_book, admin, db, archive)
        station = _station_for(client, admin)
        report = _scan(client, station, _start_walking(client, station, archive), code)
        assert (report["missing"], report["unknown"]) == ([], [])

    def test_a_collection_made_restricted_after_the_start_loses_its_name_and_its_copies(
        self, client, admin, member, make_book, db
    ):
        reference = _a_collection(db)
        _filed(make_book, admin, db, reference)
        stocktake_id = _start_walking(client, member["headers"], reference)
        db.get(Collection, reference).access = "restricted"
        db.commit()
        body = client.get(f"/api/stocktakes/{stocktake_id}", headers=member["headers"]).json()
        assert (body["collection"], body["report"]["missing"]) == (None, [])

    def test_a_deleted_collection_keeps_the_closed_report_and_names_nothing(
        self, client, admin, make_book, db
    ):
        reference = _a_collection(db)
        here, _ = _filed(make_book, admin, db, reference)
        stocktake_id = _start_walking(client, admin["headers"], reference)
        client.post(f"/api/stocktakes/{stocktake_id}/close", headers=admin["headers"])
        deleted = client.delete(f"/api/collections/{reference}", headers=admin["headers"])
        assert deleted.status_code == 204, deleted.text
        body = client.get(f"/api/stocktakes/{stocktake_id}", headers=admin["headers"]).json()
        assert (body["collection"], _ids(body["report"]["missing"])) == (None, {here})

    def test_an_open_walk_of_a_deleted_collection_expects_no_unfiled_copy(self, client, admin, make_book, db):
        reference = _a_collection(db)
        _shelved(make_book, admin, db)
        stocktake_id = _start_walking(client, admin["headers"], reference)
        client.delete(f"/api/collections/{reference}", headers=admin["headers"])
        body = client.get(f"/api/stocktakes/{stocktake_id}", headers=admin["headers"]).json()
        assert body["report"]["missing"] == []

    def test_a_collection_made_restricted_after_the_close_withholds_the_starters_own_copies(
        self, client, member, make_book, db
    ):
        reference = _a_collection(db)
        _filed(make_book, member, db, reference)
        stocktake_id = _start_walking(client, member["headers"], reference)
        client.post(f"/api/stocktakes/{stocktake_id}/close", headers=member["headers"])
        db.get(Collection, reference).access = "restricted"
        db.commit()
        report = client.get(f"/api/stocktakes/{stocktake_id}", headers=member["headers"]).json()["report"]
        assert report["missing"] == []

    def test_a_read_of_a_collection_walk_counts_the_starters_shelf_once(self, client, member, make_book, db):
        reference = _a_collection(db)
        _filed(make_book, member, db, reference)
        stocktake_id = _start_walking(client, member["headers"], reference)
        assert _shelf_counts(client, member["headers"], f"/api/stocktakes/{stocktake_id}") == 1

    def test_listing_open_walks_counts_the_starters_shelf_once_however_many_are_open(
        self, client, member, make_book, db
    ):
        reference = _a_collection(db)
        _filed(make_book, member, db, reference)
        for _ in range(3):
            _start_walking(client, member["headers"], reference)
        assert _shelf_counts(client, member["headers"], "/api/stocktakes") == 1


def _shelf_counts(client, headers, url: str) -> int:
    """The grouped counts of a Shelf by collection one read issues: one per Shelving built."""
    statements: list[str] = []

    def record(conn, cursor, statement, *rest) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        assert client.get(url, headers=headers).status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", record)
    return sum(1 for statement in statements if "GROUP BY books.collection_id" in statement)


def _file(client, headers, stocktake_id: int, *book_ids: int):
    return client.post(
        f"/api/stocktakes/{stocktake_id}/file", json={"book_ids": list(book_ids)}, headers=headers
    )


class TestFilingIntoTheWalkedCollection:
    """A walk of a collection files what it saw into it: an admin's alone on a
    marked collection, any walker's on an open one (owner, Q263 of ticket 824)."""

    def test_the_walk_is_told_the_collections_mark(self, client, member, db):
        reference = _a_collection(db, "reserved")
        stocktake_id = _start_walking(client, member["headers"], reference)
        body = client.get(f"/api/stocktakes/{stocktake_id}", headers=member["headers"]).json()
        assert body["collection"]["access"] == "reserved"

    def test_a_member_files_a_copy_into_an_open_collection_walked(self, client, member, make_book, db):
        reference = _a_collection(db)
        stray, _ = _shelved(make_book, member, db)
        res = _file(client, member["headers"], _start_walking(client, member["headers"], reference), stray)
        assert (res.status_code, res.json()["updated"]) == (200, 1), res.text
        db.expire_all()
        assert db.get(Book, stray).collection_id == reference

    @pytest.mark.parametrize("access", ["reserved", "approval", "reading_room"])
    def test_a_member_is_refused_filing_into_a_marked_collection(self, client, member, make_book, db, access):
        """The book doors' 403 (owner, Q266), since the walk files through the bulk write."""
        marked = _a_collection(db, access)
        stray, _ = _shelved(make_book, member, db)
        res = _file(client, member["headers"], _start_walking(client, member["headers"], marked), stray)
        db.expire_all()
        assert (res.status_code, res.json()["detail"]) == (403, FILING_INTO_A_MARKED_COLLECTION)
        assert db.get(Book, stray).collection_id is None

    def test_an_admin_files_into_a_restricted_collection(self, client, admin, make_book, db):
        archive = _a_collection(db, "restricted", "Archive")
        stray, _ = _shelved(make_book, admin, db)
        res = _file(client, admin["headers"], _start_walking(client, admin["headers"], archive), stray)
        db.expire_all()
        assert (res.status_code, db.get(Book, stray).collection_id) == (200, archive)

    def test_a_walk_of_a_location_files_nothing_here(self, client, member, make_book, db):
        stray, _ = _shelved(make_book, member, db)
        res = _file(client, member["headers"], _start(client, member["headers"]), stray)
        assert res.status_code == 409

    def test_a_closed_walk_files_nothing(self, client, member, make_book, db):
        reference = _a_collection(db)
        stray, _ = _shelved(make_book, member, db)
        stocktake_id = _start_walking(client, member["headers"], reference)
        client.post(f"/api/stocktakes/{stocktake_id}/close", headers=member["headers"])
        assert _file(client, member["headers"], stocktake_id, stray).status_code == 409
