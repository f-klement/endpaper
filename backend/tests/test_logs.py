"""The record shape, the request context and the redaction net of `logs`."""

import asyncio
import datetime as dt
import io
import json
import logging
import re
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from pydantic import BaseModel
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

import logs
from enums import LogFormat, ReadStatus
from tests.helpers import rendered_records

#: 2026-12-04 10:00:00.250 UTC, as a record's `created`.
NOON_ISH = 1796378400.25

job_log = logging.getLogger("endpaper.tests.logs")


def _record(**extra: object) -> logging.LogRecord:
    record = logging.LogRecord("endpaper.tests", logging.WARNING, __file__, 1, "Something happened", (), None)
    record.created = NOON_ISH
    record.__dict__.update(extra)
    return record


def _json(record: logging.LogRecord) -> dict[str, Any]:
    return json.loads(logs.formatter_for(LogFormat.JSON).format(record))


class TestTheJsonRecord:
    def test_it_carries_the_core_keys_with_a_utc_timestamp_and_its_offset(self):
        rendered = _json(_record(**logs.event("loan.created")))
        assert rendered == {
            "timestamp": "2026-12-04T10:00:00.250+00:00",
            "level": "warning",
            "logger": "endpaper.tests",
            "event": "loan.created",
            "message": "Something happened",
        }

    def test_a_call_site_field_is_rendered_beside_the_core_keys(self):
        rendered = _json(_record(**logs.event("loan.created", loan_id=7, book_id=3)))
        assert (rendered["loan_id"], rendered["book_id"]) == (7, 3)

    def test_a_call_site_not_yet_converted_renders_a_null_event(self):
        assert _json(_record())["event"] is None

    def test_a_field_cannot_replace_a_core_key(self):
        rendered = _json(_record(**logs.event("loan.created", level="debug", message="forged")))
        assert (rendered["level"], rendered["message"]) == ("warning", "Something happened")

    def test_an_enum_is_rendered_as_its_value(self):
        assert _json(_record(**logs.event("loan.created", status=ReadStatus.READ)))["status"] == "read"

    def test_a_date_is_rendered_in_iso_form(self):
        assert _json(_record(**logs.event("loan.created", due=dt.date(2026, 12, 4))))["due"] == "2026-12-04"

    def test_a_field_may_be_called_name(self):
        assert logs.event("x.happened", name="a")["fields"] == {"name": "a"}

    def test_an_exception_is_rendered_under_its_own_key(self):
        cause = RuntimeError("the cause")
        record = _record(exc_info=(RuntimeError, cause, cause.__traceback__))
        assert "RuntimeError: the cause" in _json(record)["exception"]


class TestTheTextRecord:
    def test_it_is_one_line_carrying_the_event_and_its_fields(self):
        line = logs.formatter_for(LogFormat.TEXT).format(_record(**logs.event("loan.created", loan_id=7)))
        assert line == (
            "2026-12-04T10:00:00.250+00:00 WARNING endpaper.tests Something happened"
            " event=loan.created loan_id=7"
        )

    def test_a_newline_in_a_message_or_a_field_cannot_forge_a_second_line(self):
        record = _record(**logs.event("x.happened", query="a\nFORGED ERROR \x1b[31m"))
        record.msg = "Searched\r\nFORGED"
        line = logs.formatter_for(LogFormat.TEXT).format(record)
        assert line.splitlines() == [line]
        assert "query=a\\nFORGED ERROR \\x1b[31m" in line


SECRETS = {
    "password": "hunter2-password",
    "api_key": "AIza-the-api-key",
    "access_token": "eyJ-the-token",
    "Authorization": "Bearer the-header",
    "email": "reader@example.org",
    "pin": "4711",
    "patron_barcode": "29999000123456",
    "title": "A Private Diary",
    "display_name": "Ada Lovelace",
    "full_name": "Ada King",
    "first_name": "Ada",
    "last_name": "Lovelace",
    "surname": "Byron",
    "private_key": "-----BEGIN KEY",
    "access_key": "AKIA-access",
    "auth_key": "the-auth-key",
    "signing_key": "the-signing-key",
    "x-auth-key": "the-kosync-key",
    "accessKey": "camel-cased-key",
    "session": "the-session",
    "jwt": "eyJ-the-jwt",
    "otp": "123456",
    "pin_code": "0815",
    "patron_pin": "1234",
    "phone": "+49 30 1234567",
    "iban": "DE89370400440532013000",
    "passphrase": "correct horse",
}

#: Names that hold no secret, the near misses of the ones above included.
NEUTRAL = ["member_id", "setting_key", "TagKey", "shipping", "footprint", "source"]


class _SignIn(BaseModel):
    username: str
    password: str


class TestTheRedactionNet:
    @pytest.mark.parametrize("rendering", list(LogFormat))
    @pytest.mark.parametrize("name", list(SECRETS))
    def test_a_secret_passed_as_a_field_is_never_emitted(self, rendering, name):
        record = _record(**logs.event("x.happened", **{name: SECRETS[name]}))
        line = logs.formatter_for(rendering).format(record)
        assert SECRETS[name] not in line
        assert logs.REDACTED in line

    def test_a_secret_nested_in_a_mapping_field_is_never_emitted(self):
        rendered = _json(_record(**logs.event("x.happened", sent={"headers": {"cookie": "session=abc"}})))
        assert rendered["sent"] == {"headers": {"cookie": logs.REDACTED}}

    def test_a_secret_in_a_list_of_mappings_is_never_emitted(self):
        rendered = _json(_record(**logs.event("x.happened", members=[{"id": 1, "email": "a@example.org"}])))
        assert rendered["members"] == [{"id": 1, "email": logs.REDACTED}]

    @pytest.mark.parametrize("name", NEUTRAL)
    def test_a_field_that_names_no_secret_is_kept(self, name):
        assert _json(_record(**logs.event("x.happened", **{name: 5})))[name] == 5

    @pytest.mark.parametrize("rendering", list(LogFormat))
    def test_an_object_under_a_harmless_name_is_written_as_its_type_never_its_contents(self, rendering):
        record = _record(**logs.event("x.happened", payload=_SignIn(username="ada", password="hunter2")))
        line = logs.formatter_for(rendering).format(record)
        assert "hunter2" not in line
        assert "<_SignIn>" in line


# ── The request context ───────────────────────────────────────────────────────


class _Clock:
    """Answers each reading from a script, so a duration is a fact of the test."""

    def __init__(self, *readings: float) -> None:
        self.readings = list(readings)

    def __call__(self) -> float:
        return self.readings.pop(0)


def _item(request: Request) -> PlainTextResponse:
    """A sync endpoint, so it runs in a worker thread on a copy of the context."""
    logs.bind_member(5)
    job_log.info("inside", extra=logs.event("item.read"))
    return PlainTextResponse("ok", status_code=201)


async def _started_a_task(request: Request) -> PlainTextResponse:
    async def job() -> None:
        job_log.info("in the job", extra=logs.event("job.ran"))

    await asyncio.create_task(job())
    return PlainTextResponse("ok")


def _ran_a_job(request: Request) -> PlainTextResponse:
    """A route that runs its work as a job, as a backup or an import does."""
    with logs.job("backup.build"):
        job_log.info("in the job", extra=logs.event("job.ran"))
    return PlainTextResponse("ok")


async def _crashes(request: Request) -> PlainTextResponse:
    raise RuntimeError("boom")


class _Now:
    """A clock that reads what it was last set to, so a step can move time by hand."""

    def __init__(self, value: float) -> None:
        self.value = value

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


def _client(*readings: float) -> TestClient:
    routes = [
        Route("/items/{item_id}", _item, methods=["POST"]),
        Route("/task", _started_a_task),
        Route("/job", _ran_a_job),
        Route("/crash", _crashes),
    ]
    app = logs.RequestLog(Starlette(routes=routes), clock=_Clock(*(readings or (0.0, 0.0))))
    return TestClient(app, raise_server_exceptions=False)


def _event(records: list[dict[str, Any]], name: str) -> dict[str, Any]:
    (found,) = [record for record in records if record["event"] == name]
    return found


class TestTheRequestId:
    def test_a_request_without_one_is_given_one_on_its_response(self):
        response = _client().post("/items/3")
        assert re.fullmatch(r"[0-9a-f]{32}", response.headers[logs.REQUEST_ID_HEADER])

    def test_a_well_formed_one_sent_by_the_caller_is_kept(self):
        response = _client().post("/items/3", headers={logs.REQUEST_ID_HEADER: "edge-7f.3_A"})
        assert response.headers[logs.REQUEST_ID_HEADER] == "edge-7f.3_A"

    @pytest.mark.parametrize("sent", ["a b", "a;b", "a/b", "x" * 65])
    def test_a_malformed_or_long_one_is_replaced(self, sent):
        response = _client().post("/items/3", headers={logs.REQUEST_ID_HEADER: sent})
        assert re.fullmatch(r"[0-9a-f]{32}", response.headers[logs.REQUEST_ID_HEADER])


class TestTheRequestRecord:
    def test_it_carries_the_route_template_method_status_duration_and_member(self):
        with rendered_records() as records:
            response = _client(10.0, 10.0425).post("/items/3")
        completed = _event(records, "request.completed")
        assert completed | {"timestamp": None} == {
            "timestamp": None,
            "level": "info",
            "logger": "endpaper.request",
            "event": "request.completed",
            "message": "POST /items/{item_id} 201",
            "request_id": response.headers[logs.REQUEST_ID_HEADER],
            "method": "POST",
            "route": "/items/{item_id}",
            "member_id": 5,
            "status": 201,
            "duration_ms": 42.5,
        }

    def test_a_record_written_inside_the_request_carries_its_context(self):
        with rendered_records() as records:
            response = _client().post("/items/3")
        inside = _event(records, "item.read")
        assert (inside["request_id"], inside["method"], inside["route"]) == (
            response.headers[logs.REQUEST_ID_HEADER],
            "POST",
            "/items/{item_id}",
        )

    def test_a_background_task_after_the_answer_is_not_in_its_duration(self):
        now = _Now(10.0)

        async def mails(request: Request) -> PlainTextResponse:
            return PlainTextResponse("ok", background=BackgroundTask(now.advance, 5.0))

        app = logs.RequestLog(Starlette(routes=[Route("/mail", mails)]), clock=now)
        with rendered_records() as records:
            TestClient(app).get("/mail")
        assert _event(records, "request.completed")["duration_ms"] == 0.0

    def test_a_task_the_request_starts_carries_its_request_id(self):
        with rendered_records() as records:
            response = _client().get("/task")
        assert _event(records, "job.ran")["request_id"] == response.headers[logs.REQUEST_ID_HEADER]

    def test_a_request_that_crashes_is_recorded_as_500(self):
        with rendered_records() as records:
            _client().get("/crash")
        assert _event(records, "request.completed")["status"] == 500

    def test_a_record_written_after_the_request_carries_no_context(self):
        """Driven in one task, not through `TestClient`: its portal runs each request on a
        copy of the context, so a context the middleware failed to close would never reach
        the test's own records and the test would pass either way."""

        async def answers(scope: Scope, receive: Receive, send: Send) -> None:
            await send({"type": "http.response.start", "status": 204, "headers": []})
            await send({"type": "http.response.body", "body": b""})

        async def receive() -> Message:
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message: Message) -> None:
            pass

        async def a_request_then_a_record() -> None:
            scope = {"type": "http", "method": "GET", "path": "/", "headers": []}
            await logs.RequestLog(answers, clock=_Clock(0.0, 0.0))(scope, receive, send)
            job_log.info("after", extra=logs.event("after.ran"))

        with rendered_records() as records:
            asyncio.run(a_request_then_a_record())
        assert "request_id" not in _event(records, "after.ran")


class TestAJob:
    def test_a_record_inside_it_carries_its_kind_and_id(self):
        with rendered_records() as records, logs.job("sip2.connection") as job_id:
            job_log.info("inside", extra=logs.event("job.ran"))
        ran = _event(records, "job.ran")
        assert (ran["job"], ran["job_id"]) == ("sip2.connection", job_id)

    def test_one_opened_inside_a_request_keeps_the_requests_id_beside_its_own(self):
        with rendered_records() as records:
            response = _client().get("/job")
        ran = _event(records, "job.ran")
        assert (ran["request_id"], ran["job"]) == (response.headers[logs.REQUEST_ID_HEADER], "backup.build")

    def test_one_opened_with_no_request_open_carries_no_request_id(self):
        with rendered_records() as records, logs.job("ticker.pass"):
            job_log.info("inside", extra=logs.event("job.ran"))
        assert "request_id" not in _event(records, "job.ran")

    def test_each_one_is_given_its_own_id(self):
        with logs.job("ticker.pass") as first, logs.job("ticker.pass") as second:
            assert first != second

    def test_the_member_it_binds_is_on_its_records(self):
        with rendered_records() as records, logs.job("sip2.connection"):
            logs.bind_member(9)
            job_log.info("inside", extra=logs.event("job.ran"))
        assert _event(records, "job.ran")["member_id"] == 9

    def test_a_record_after_it_closes_carries_no_context(self):
        with rendered_records() as records:
            with logs.job("ticker.pass"):
                pass
            job_log.info("after", extra=logs.event("after.ran"))
        assert "job_id" not in _event(records, "after.ran")


# ── The one configuration ─────────────────────────────────────────────────────


@pytest.fixture
def configured() -> Iterator[io.StringIO]:
    """`configure` onto a buffer, with the root and uvicorn's loggers put back after."""
    names = ("", "uvicorn", "uvicorn.error", "uvicorn.access")
    saved = {
        name: (list(lg.handlers), lg.level, lg.propagate, lg.disabled)
        for name in names
        for lg in [logging.getLogger(name)]
    }
    stream = io.StringIO()
    logs.configure(LogFormat.JSON, logging.INFO, stream)
    try:
        yield stream
    finally:
        for name, (handlers, level, propagate, disabled) in saved.items():
            lg = logging.getLogger(name)
            lg.handlers[:] = handlers
            lg.setLevel(level)
            lg.propagate = propagate
            lg.disabled = disabled


class TestConfigure:
    def test_uvicorn_s_own_log_renders_through_the_configured_formatter(self, configured):
        logging.getLogger("uvicorn.error").info("Application startup complete.")
        (line,) = configured.getvalue().splitlines()
        assert json.loads(line)["logger"] == "uvicorn.error"

    def test_uvicorn_s_access_log_is_replaced_by_the_request_record(self, configured):
        logging.getLogger("uvicorn.access").info('127.0.0.1:1 - "GET / HTTP/1.1" 200')
        assert configured.getvalue() == ""

    def test_uvicorn_s_own_level_gives_way_to_the_configured_one(self, configured):
        logging.getLogger("uvicorn.error").setLevel(logging.INFO)
        logs.configure(LogFormat.JSON, logging.DEBUG, configured)
        logging.getLogger("uvicorn.error").debug("asgi lifespan")
        assert len(configured.getvalue().splitlines()) == 1

    def test_a_second_call_replaces_its_own_handler_rather_than_adding_one(self, configured):
        logs.configure(LogFormat.JSON, logging.INFO, configured)
        logging.getLogger("endpaper.tests").info("once")
        assert len(configured.getvalue().splitlines()) == 1


class TestTheHost:
    """`host` is what every record naming a URL carries. A malformed URL a save
    check admits made `urlparse` read part of its path as the host."""

    @pytest.mark.parametrize(
        "url",
        [
            "https://hooks.example.org\\services\\PATHMARKER",
            "https://hooks.example.org;PATHMARKER/x",
            "https://hooks.example.org PATHMARKER/x",
            "https://hooks.example.org\tPATHMARKER/x",
            "https:///PATHMARKER",
            "https://hooks.example.org%40PATHMARKER/x",
        ],
    )
    def test_a_path_read_as_the_host_is_logged_as_unknown(self, url):
        assert logs.host(url) == "unknown"

    @pytest.mark.parametrize(
        ("url", "host"),
        [
            ("https://hooks.example.org/t/PATHMARKER?token=QUERYMARKER", "hooks.example.org"),
            ("https://hook-user:PASSMARKER@hooks.example.org/x", "hooks.example.org"),
            ("http://[::1]:8080/hook", "::1"),
            ("http://box_1.lan/hook", "box_1.lan"),
            ("https://b" + chr(0xFC) + "cher.example/x", "xn--bcher-kva.example"),
            # A row a restore or a hand edit wrote: `checked_url` strips it and
            # delivers, so the log names it too.
            ("https://hooks.example.org/t/PATHMARKER\n", "hooks.example.org"),
            # The name httpx dials, IDNA 2008. The standard library's codec
            # would answer `strasse.example`, a different name.
            ("https://stra" + chr(0xDF) + "e.example/x", "xn--strae-oqa.example"),
        ],
    )
    def test_a_host_is_still_named(self, url, host):
        """The controls: the refusal is of characters no host has, not of hosts."""
        assert logs.host(url) == host

    @pytest.mark.parametrize(
        "name",
        ["stra" + chr(0xDF) + "e", "b" + chr(0xFC) + "cher", "\u03b2\u03b9\u03b2\u03bb\u03af\u03bf\u03c2"],
    )
    def test_an_international_host_is_logged_as_httpx_dials_it(self, name):
        """Held against httpx itself rather than a written answer, so a change in
        how either side encodes is a disagreement here."""
        url = f"https://{name}.example/x"
        assert logs.host(url) == httpx.URL(url).raw_host.decode("ascii")
