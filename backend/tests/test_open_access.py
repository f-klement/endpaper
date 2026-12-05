"""Tests for backend/open_access.py.

The HTTP calls are intercepted with respx, so nothing here reaches Crossref or
Unpaywall. The bodies under `fixtures/open_access_2026_12_01/` were recorded
from both services on that date: the Crossref book body with `select=DOI,type,
title,ISBN`, a superset of what the module asks for.
"""

import asyncio
import json
import logging
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import pytest
import respx

import open_access
from models import ONLINE_LINK_URL_MAX_BYTES
from open_access import OpenAccessError, OpenCopy, best_copy, doi_for_isbn
from tests.helpers import rendered_records

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "open_access_2026_12_01"
WORKS = "https://api.crossref.org/works"
UNPAYWALL = "https://api.unpaywall.org/v2/"
DOI = "10.11647/obp.0095"
ADDRESS = "desk@library.invalid"
BOOKS = "type:book,type:monograph,type:edited-book"


def recorded(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


def works(*dois: str) -> dict[str, Any]:
    """A Crossref works list carrying `dois`, shaped as the recorded one is."""
    return {"status": "ok", "message": {"items": [{"DOI": doi, "type": "book"} for doi in dois]}}


@pytest.fixture
def services():
    with respx.mock(assert_all_called=False) as mock:
        yield mock


class TestDoiForIsbn:
    async def test_the_one_book_doi_registered_for_an_isbn_is_answered(self, services):
        services.get(WORKS).respond(200, json=recorded("crossref_book.json"))

        assert await doi_for_isbn("9781783742387") == DOI

    async def test_an_isbn_with_no_book_registered_answers_none(self, services):
        services.get(WORKS).respond(200, json=recorded("crossref_none.json"))

        assert await doi_for_isbn("9780140449136") is None

    async def test_two_book_dois_on_one_isbn_answer_none(self, services):
        services.get(WORKS).respond(200, json=works("10.1000/set", "10.1000/set.v1"))

        assert await doi_for_isbn("9781783742387") is None

    async def test_one_doi_listed_twice_is_still_one_answer(self, services):
        services.get(WORKS).respond(200, json=works(DOI, DOI.upper()))

        assert await doi_for_isbn("9781783742387") == DOI

    async def test_the_request_asks_for_whole_books_under_the_canonical_isbn(self, services):
        """Measured: a hyphenated ISBN matches nothing at Crossref, and without
        the type filter an ISBN answers with its chapters."""
        route = services.get(WORKS).respond(200, json=works())

        await doi_for_isbn("978-1-78374-238-7")

        assert route.calls.last.request.url.params["filter"] == (
            "isbn:9781783742387,type:book,type:monograph,type:edited-book"
        )

    async def test_an_isbn_that_fails_its_check_digit_is_never_sent(self, services):
        route = services.get(WORKS).respond(200, json=works(DOI))

        assert await doi_for_isbn("9781783742388") is None
        assert not route.called

    async def test_the_contact_address_goes_to_crossref_only_when_there_is_one(self, services):
        route = services.get(WORKS).respond(200, json=works())

        await doi_for_isbn("9781783742387")
        await doi_for_isbn("9781783742387", mailto=ADDRESS)

        assert [call.request.url.params.get("mailto") for call in route.calls] == [None, ADDRESS]

    async def test_a_doi_answered_in_capitals_is_stored_lowercased(self, services):
        services.get(WORKS).respond(200, json=works("10.11647/OBP.0095"))

        assert await doi_for_isbn("9781783742387") == DOI

    async def test_a_value_that_is_not_a_doi_is_not_offered(self, services):
        services.get(WORKS).respond(200, json=works("10.11647/obp 0095"))

        assert await doi_for_isbn("9781783742387") is None

    async def test_a_rate_limited_answer_is_a_refusal(self, services):
        services.get(WORKS).respond(429)

        with pytest.raises(OpenAccessError, match="rate limiting"):
            await doi_for_isbn("9781783742387")

    async def test_an_unreachable_service_is_a_refusal(self, services):
        services.get(WORKS).mock(side_effect=httpx.ConnectError("refused"))

        with pytest.raises(OpenAccessError, match="could not be reached"):
            await doi_for_isbn("9781783742387")

    async def test_a_body_that_is_not_an_object_is_a_refusal(self, services):
        services.get(WORKS).respond(200, json=[DOI])

        with pytest.raises(OpenAccessError, match="unreadable"):
            await doi_for_isbn("9781783742387")


class TestBestCopy:
    async def test_the_best_open_location_is_offered_with_its_licence(self, services):
        services.get(UNPAYWALL + DOI).respond(200, json=recorded("unpaywall_open.json"))

        assert await best_copy(DOI, ADDRESS) == OpenCopy(
            url="https://doi.org/10.11647/obp.0095",
            license="cc-by",
            host_type="publisher",
            version="publishedVersion",
        )

    async def test_the_contact_address_is_sent(self, services):
        route = services.get(UNPAYWALL + DOI).respond(200, json=recorded("unpaywall_open.json"))

        await best_copy(DOI, ADDRESS)

        assert route.calls.last.request.url.params["email"] == ADDRESS

    async def test_a_closed_book_offers_nothing(self, services):
        services.get(UNPAYWALL + "10.4324/9780203081365").respond(200, json=recorded("unpaywall_closed.json"))

        assert await best_copy("10.4324/9780203081365", ADDRESS) is None

    async def test_a_doi_unpaywall_does_not_know_offers_nothing(self, services):
        services.get(UNPAYWALL + DOI).respond(404, text="<!doctype html><title>404 Not Found</title>")

        assert await best_copy(DOI, ADDRESS) is None

    async def test_a_location_this_app_would_not_link_offers_nothing(self, services):
        body = recorded("unpaywall_open.json")
        body["best_oa_location"]["url"] = "javascript:alert(1)"
        services.get(UNPAYWALL + DOI).respond(200, json=body)

        assert await best_copy(DOI, ADDRESS) is None

    async def test_a_refused_contact_address_is_a_refusal(self, services):
        services.get(UNPAYWALL + DOI).respond(422, json={"error": True})

        with pytest.raises(OpenAccessError, match="contact address"):
            await best_copy(DOI, ADDRESS)

    async def test_a_blank_contact_address_is_refused_before_anything_leaves(self, services):
        route = services.get(UNPAYWALL + DOI).respond(200, json=recorded("unpaywall_open.json"))

        with pytest.raises(OpenAccessError, match="contact address"):
            await best_copy(DOI, "  ")
        assert not route.called

    async def test_a_value_that_is_not_a_doi_is_refused_before_anything_leaves(self, services):
        route = services.get(url__startswith=UNPAYWALL).respond(200, json={})

        with pytest.raises(ValueError, match="Not a DOI"):
            await best_copy("10.1/../../admin?x=1", ADDRESS)
        assert not route.called

    async def test_the_contact_address_never_reaches_the_log(self, services, caplog):
        services.get(UNPAYWALL + DOI).respond(500)

        with caplog.at_level(logging.DEBUG), pytest.raises(OpenAccessError):
            await best_copy(DOI, ADDRESS)

        assert ADDRESS not in caplog.text
        assert quote(ADDRESS, safe="") not in caplog.text
        assert "desk" not in caplog.text

    async def test_a_location_an_online_link_could_not_hold_offers_nothing(self, services):
        """Measured as a record writes it, escaped: `&` is five bytes there."""
        body = recorded("unpaywall_open.json")
        body["best_oa_location"]["url"] = "https://example.org/?" + "&" * (ONLINE_LINK_URL_MAX_BYTES // 5)
        services.get(UNPAYWALL + DOI).respond(200, json=body)

        assert await best_copy(DOI, ADDRESS) is None


class TestOffer:
    async def test_a_stored_doi_is_sent_to_unpaywall_and_crossref_is_not_asked(self, services):
        services.get(UNPAYWALL + DOI).respond(200, json=recorded("unpaywall_open.json"))

        answer = await open_access.offer("9781783742387", DOI, ADDRESS)

        assert (answer.doi, answer.copy_asked, services.calls.call_count) == (DOI, True, 1)

    async def test_without_a_contact_address_unpaywall_is_not_asked(self, services):
        services.get(WORKS).respond(200, json=recorded("crossref_book.json"))

        answer = await open_access.offer("9781783742387", None, "")

        assert (answer.doi, answer.copy, answer.copy_asked) == (DOI, None, False)


class TestARun:
    """The run's own rules, driven on the test's loop with the pace at zero."""

    @pytest.fixture(autouse=True)
    async def forgotten(self, monkeypatch):
        monkeypatch.setattr(open_access, "PACE_SECONDS", 0)
        yield
        await open_access.shut_down()

    async def test_each_book_is_asked_once_and_an_offer_held_where_a_doi_was_found(self, services):
        services.get(WORKS, params__contains={"filter": f"isbn:9781783742387,{BOOKS}"}).respond(
            200, json=recorded("crossref_book.json")
        )
        services.get(WORKS).respond(200, json=recorded("crossref_none.json"))

        open_access.start([(1, "9781783742387"), (2, "9780140449136")], "")
        await open_access.settled()

        run = open_access.current()
        assert run is not None
        assert (run.state, run.done, list(run.found)) == (open_access.RunState.FINISHED, 2, [1])

    async def test_the_run_waits_the_pace_between_books(self, services, monkeypatch):
        services.get(WORKS).respond(200, json=recorded("crossref_none.json"))
        monkeypatch.setattr(open_access, "PACE_SECONDS", 0.2)
        loop = asyncio.get_running_loop()

        began = loop.time()
        open_access.start([(1, "9781783742387"), (2, "9780140449136")], "")
        await open_access.settled()

        assert loop.time() - began >= 0.4

    async def test_a_second_run_is_refused_while_one_goes(self, services):
        services.get(WORKS).respond(200, json=recorded("crossref_none.json"))
        open_access.start([(1, "9781783742387")], "")

        with pytest.raises(open_access.RunBusy):
            open_access.start([(1, "9781783742387")], "")

    async def test_a_second_run_is_refused_while_one_stops(self, services):
        services.get(WORKS).respond(200, json=recorded("crossref_none.json"))
        open_access.start([(1, "9781783742387")], "")
        open_access.stop()

        with pytest.raises(open_access.RunBusy):
            open_access.start([(1, "9781783742387")], "")

    async def test_a_finished_run_gives_way_to_the_next(self, services):
        services.get(WORKS).respond(200, json=recorded("crossref_none.json"))
        open_access.start([(1, "9781783742387")], "")
        await open_access.settled()

        assert open_access.start([], "").to_ask == []

    async def test_failures_one_after_another_end_the_run_as_failed(self, services):
        services.get(WORKS).respond(503)
        books = [(n, "9781783742387") for n in range(1, open_access.FAILURES_THAT_END_A_RUN + 3)]

        open_access.start(books, "")
        await open_access.settled()

        run = open_access.current()
        assert run is not None
        assert (run.state, run.done) == (open_access.RunState.FAILED, open_access.FAILURES_THAT_END_A_RUN)

    async def test_an_answer_between_failures_keeps_the_run_going(self, services):
        services.get(WORKS).mock(
            side_effect=[httpx.Response(503)] * (open_access.FAILURES_THAT_END_A_RUN - 1)
            + [httpx.Response(200, json=recorded("crossref_none.json"))]
            + [httpx.Response(503)] * (open_access.FAILURES_THAT_END_A_RUN - 1)
        )
        books = [(n, "9781783742387") for n in range(1, 2 * open_access.FAILURES_THAT_END_A_RUN)]

        open_access.start(books, "")
        await open_access.settled()

        run = open_access.current()
        assert run is not None
        assert (run.state, run.failed) == (
            open_access.RunState.FINISHED,
            2 * open_access.FAILURES_THAT_END_A_RUN - 2,
        )

    async def test_a_fault_in_the_run_ends_it_as_failed_rather_than_running(self, monkeypatch):
        async def broken(*_args: object) -> open_access.Offer:
            raise RuntimeError("a bug")

        monkeypatch.setattr(open_access, "offer", broken)

        open_access.start([(1, "9781783742387")], "")
        await open_access.settled()

        run = open_access.current()
        assert run is not None
        assert (run.state, run.finished_at is not None) == (open_access.RunState.FAILED, True)

    async def test_a_fault_in_the_run_is_logged_as_an_event_with_its_counts(self, monkeypatch, caplog):
        async def broken(*_args: object) -> open_access.Offer:
            raise RuntimeError("a bug")

        monkeypatch.setattr(open_access, "offer", broken)

        open_access.start([(1, "9781783742387")], "")
        await open_access.settled()

        (failed,) = [
            record for record in caplog.records if getattr(record, "event", None) == "open_access_run.failed"
        ]
        assert failed.fields == {"done": 0, "failed": 0, "books": 1}

    async def test_a_service_failing_inside_the_run_is_logged_under_the_runs_job(self, services):
        services.get(WORKS).respond(503)

        with rendered_records() as records:
            open_access.start([(1, "9781783742387")], "")
            await open_access.settled()

        (failed,) = [record for record in records if record["event"] == "open_access.lookup_failed"]
        assert (failed["service"], failed["status"], failed["replied"]) == ("Crossref", 503, True)
        assert failed["job"] == "open_access.run"
        assert re.fullmatch(r"[0-9a-f]{32}", failed["job_id"])

    async def test_a_stop_ends_the_wait_at_once(self, services, monkeypatch):
        services.get(WORKS).respond(200, json=recorded("crossref_none.json"))
        monkeypatch.setattr(open_access, "PACE_SECONDS", 30)

        open_access.start([(1, "9781783742387"), (2, "9780140449136")], "")
        await asyncio.sleep(0.05)
        open_access.stop()
        await asyncio.wait_for(open_access.settled(), 5)

        run = open_access.current()
        assert run is not None
        assert (run.state, run.done < 2) == (open_access.RunState.STOPPED, True)

    async def test_an_accepted_offer_leaves_the_run(self, services):
        services.get(WORKS).respond(200, json=recorded("crossref_book.json"))
        open_access.start([(1, "9781783742387")], "")
        await open_access.settled()

        open_access.accepted(1)

        run = open_access.current()
        assert run is not None
        assert run.found == {}

    async def test_a_shut_down_forgets_the_run_as_a_restart_would(self, services):
        services.get(WORKS).respond(200, json=recorded("crossref_none.json"))
        open_access.start([(1, "9781783742387")], "")

        await open_access.shut_down()

        assert open_access.current() is None
