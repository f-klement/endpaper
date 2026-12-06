"""Tests for backend/sip2_listener.py: real TLS sockets on loopback, a certificate made in the test.

Nothing here leaves 127.0.0.1. The door is `test_sip2.FakeDoor`, so what is
tested is the carrying of lines and the bounds, not the verdict.
"""

import asyncio
import ipaddress
import socket
import ssl
from collections.abc import AsyncIterator, Callable, Coroutine
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import uvloop
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

import sip2_listener
from ratelimit import LOGIN_LIMIT, RateLimit, login_limiter, sip2_login_key, sip2_login_limiter
from sip2_listener import Endpoint, Limits, Listener
from tests.test_sip2 import LOGIN, FakeDoor

NOW = datetime(2026, 12, 4, 12, 0)
PATRON_STATUS = b"23001" + b"0" * 18 + b"AOlib|AAC1|AD1234|\r"
#: Long enough for a loopback round trip, short enough that a test waiting out a bound is quick.
SHORT = 0.3


def _certificate(directory: Path) -> tuple[Path, Path]:
    """A self signed certificate for localhost and 127.0.0.1, and its key, written as PEM."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    start = datetime.now(UTC) - timedelta(minutes=1)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(start)
        .not_valid_after(start + timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
            ),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    cert_path, key_path = directory / "sip2.crt", directory / "sip2.key"
    cert_path.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    return cert_path, key_path


@pytest.fixture
def pem(tmp_path) -> tuple[Path, Path]:
    return _certificate(tmp_path)


@pytest.fixture
def client_tls(pem) -> ssl.SSLContext:
    return ssl.create_default_context(cafile=pem[0])


async def _listening(pem, door: FakeDoor | None = None, limits: Limits | None = None) -> Listener:
    endpoint = Endpoint(0, pem[0], pem[1], host="127.0.0.1")
    listener = Listener(
        door or FakeDoor(), lambda: NOW, sip2_listener.tls_context(endpoint), limits or Limits()
    )
    await listener.start(endpoint.host, endpoint.port)
    return listener


@pytest.fixture
async def listener(pem) -> AsyncIterator[Listener]:
    running = await _listening(pem)
    yield running
    await running.stop()


async def _connect(
    listener: Listener, tls: ssl.SSLContext
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    return await asyncio.open_connection("127.0.0.1", listener.port, ssl=tls, server_hostname="localhost")


async def _ask(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, line: bytes) -> bytes:
    """Send one line and read the reply line, or b"" when the server closed instead."""
    writer.write(line)
    await writer.drain()
    try:
        return await asyncio.wait_for(reader.readuntil(b"\r"), 5)
    except asyncio.IncompleteReadError as closed:
        return closed.partial


async def _closed(reader: asyncio.StreamReader, within: float = 5) -> bool:
    """Whether the server closes the connection within `within` seconds, sending nothing more."""
    try:
        return await asyncio.wait_for(reader.read(), within) == b""
    except ConnectionError, ssl.SSLError:
        return True


async def _refused(listener: Listener, tls: ssl.SSLContext) -> bool:
    """Whether a TLS client is turned away before or at its handshake."""
    try:
        reader, writer = await asyncio.wait_for(_connect(listener, tls), 5)
    except ConnectionError, ssl.SSLError, asyncio.IncompleteReadError:
        return True
    closed = await _closed(reader)
    writer.close()
    return closed


async def test_a_logged_in_caller_s_patron_status_is_answered_over_tls(listener, client_tls):
    reader, writer = await _connect(listener, client_tls)

    assert await _ask(reader, writer, LOGIN + b"\r") == b"941\r"
    reply = await _ask(reader, writer, PATRON_STATUS)

    assert reply.startswith(b"24")
    assert b"BLY|CQY|" in reply
    writer.close()


async def test_a_line_ended_cr_lf_is_answered_as_one_ended_cr(listener, client_tls):
    reader, writer = await _connect(listener, client_tls)
    await _ask(reader, writer, LOGIN + b"\r\n")

    reply = await _ask(reader, writer, PATRON_STATUS + b"\n")

    assert b"BLY|" in reply
    writer.close()


async def test_a_plain_client_gets_no_reply(listener):
    reader, writer = await asyncio.open_connection("127.0.0.1", listener.port)
    writer.write(LOGIN + b"\r")
    await writer.drain()

    try:
        data = await asyncio.wait_for(reader.read(), 5)
    except ConnectionError:
        data = b""

    assert b"94" not in data
    writer.close()


async def test_a_wrong_login_is_answered_and_closed(listener, client_tls):
    reader, writer = await _connect(listener, client_tls)

    assert await _ask(reader, writer, b"9300CNvendor|COwrong|\r") == b"940\r"
    assert await _closed(reader)
    writer.close()


@pytest.fixture(params=[None, uvloop.new_event_loop], ids=["asyncio", "uvloop"])
def on_each_loop(request) -> Callable[[Coroutine[Any, Any, Any]], Any]:
    """Run a test's body under asyncio's loop and under uvloop, which uvicorn serves on.

    **Both, because each bound lives in the loop's own code**: the accept, the
    TLS transport and its timeouts are each loop's own, and this listener's one
    live defect, a lost ClientHello, passed every test on asyncio's loop.
    """
    return lambda body: asyncio.run(body, loop_factory=request.param)


async def _connect_from(
    listener: Listener, tls: ssl.SSLContext, address: str
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """A TLS client from `address`, another loopback address on Linux, which routes all of 127/8 to lo."""
    return await asyncio.open_connection(
        "127.0.0.1", listener.port, ssl=tls, server_hostname="localhost", local_addr=(address, 0)
    )


def test_a_connection_past_the_cap_is_closed_unanswered(pem, client_tls, on_each_loop):
    async def body() -> bool:
        listener = await _listening(pem, limits=Limits(connections=1))
        reader, writer = await _connect(listener, client_tls)
        await _ask(reader, writer, LOGIN + b"\r")
        refused = await _refused(listener, client_tls)
        writer.close()
        await listener.stop()
        return refused

    assert on_each_loop(body())


def test_a_slot_is_free_again_once_its_connection_ends(pem, client_tls, on_each_loop):
    async def body() -> bytes:
        listener = await _listening(pem, limits=Limits(connections=1))
        reader, writer = await _connect(listener, client_tls)
        await _ask(reader, writer, LOGIN + b"\r")
        writer.close()
        await _closed(reader)
        await asyncio.sleep(SHORT)
        again, writer = await _connect(listener, client_tls)
        login = await _ask(again, writer, LOGIN + b"\r")
        writer.close()
        await listener.stop()
        return login

    assert on_each_loop(body()) == b"941\r"


def test_a_source_past_its_share_is_closed_while_another_is_answered(pem, client_tls, on_each_loop):
    async def body() -> tuple[bool, bytes]:
        listener = await _listening(pem, limits=Limits(per_source=1))
        reader, writer = await _connect(listener, client_tls)
        await _ask(reader, writer, LOGIN + b"\r")
        refused = await _refused(listener, client_tls)
        other, other_writer = await _connect_from(listener, client_tls, "127.0.0.2")
        login = await _ask(other, other_writer, LOGIN + b"\r")
        writer.close()
        other_writer.close()
        await listener.stop()
        return refused, login

    assert on_each_loop(body()) == (True, b"941\r")


def test_a_source_s_share_is_free_again_once_its_handshake_fails(pem, client_tls, on_each_loop):
    async def body() -> bytes:
        listener = await _listening(pem, limits=Limits(per_source=1, handshake_seconds=SHORT))
        plain, plain_writer = await asyncio.open_connection("127.0.0.1", listener.port)
        await _closed(plain, within=SHORT * 10)
        plain_writer.close()
        await asyncio.sleep(SHORT)
        reader, writer = await _connect(listener, client_tls)
        login = await _ask(reader, writer, LOGIN + b"\r")
        writer.close()
        await listener.stop()
        return login

    assert on_each_loop(body()) == b"941\r"


def test_a_connection_idle_past_its_bound_is_closed(pem, client_tls, on_each_loop):
    async def body() -> bool:
        listener = await _listening(pem, limits=Limits(idle_seconds=SHORT))
        reader, writer = await _connect(listener, client_tls)
        await _ask(reader, writer, LOGIN + b"\r")
        closed = await _closed(reader, within=SHORT * 10)
        writer.close()
        await listener.stop()
        return closed

    assert on_each_loop(body())


def test_a_handshake_never_begun_is_closed_after_its_bound(pem, on_each_loop):
    async def body() -> bool:
        listener = await _listening(pem, limits=Limits(handshake_seconds=SHORT))
        reader, writer = await asyncio.open_connection("127.0.0.1", listener.port)
        closed = await _closed(reader, within=SHORT * 10)
        writer.close()
        await listener.stop()
        return closed

    assert on_each_loop(body())


def test_a_line_past_the_bound_closes_the_connection(pem, client_tls, on_each_loop):
    async def body() -> bool:
        listener = await _listening(pem)
        reader, writer = await _connect(listener, client_tls)
        await _ask(reader, writer, LOGIN + b"\r")
        writer.write(b"9" * (sip2_listener.LINE_BYTES + 1))
        await writer.drain()
        closed = await _closed(reader)
        writer.close()
        await listener.stop()
        return closed

    assert on_each_loop(body())


def test_an_unreadable_line_before_a_login_closes_the_connection(pem, client_tls, on_each_loop):
    async def body() -> bool:
        listener = await _listening(pem)
        reader, writer = await _connect(listener, client_tls)
        writer.write(b"23\r")
        await writer.drain()
        closed = await _closed(reader)
        writer.close()
        await listener.stop()
        return closed

    assert on_each_loop(body())


async def test_a_line_at_the_bound_is_read(listener, client_tls):
    reader, writer = await _connect(listener, client_tls)
    await _ask(reader, writer, LOGIN + b"\r")
    padding = b"x" * (sip2_listener.LINE_BYTES - len(PATRON_STATUS) - 3)

    reply = await _ask(reader, writer, b"\n" + PATRON_STATUS[:-1] + b"CP" + padding + b"\r")

    assert reply.startswith(b"24")
    writer.close()


class _Breaking(FakeDoor):
    def validate(self, caller, patron, password, now):
        raise RuntimeError("card C1 in a message nobody should log")


async def test_a_door_that_raises_closes_the_connection_and_logs_only_the_type(pem, client_tls, caplog):
    listener = await _listening(pem, door=_Breaking())
    reader, writer = await _connect(listener, client_tls)
    await _ask(reader, writer, LOGIN + b"\r")

    assert await _ask(reader, writer, PATRON_STATUS) == b""
    assert "RuntimeError" in caplog.text
    assert "C1" not in caplog.text
    writer.close()
    await listener.stop()


async def test_the_listener_serves_on_after_a_door_raised(pem, client_tls):
    listener = await _listening(pem, door=_Breaking())
    reader, writer = await _connect(listener, client_tls)
    await _ask(reader, writer, LOGIN + b"\r")
    await _ask(reader, writer, PATRON_STATUS)
    writer.close()

    again, writer = await _connect(listener, client_tls)

    assert await _ask(again, writer, LOGIN + b"\r") == b"941\r"
    writer.close()
    await listener.stop()


async def test_a_failed_accept_is_logged_and_the_next_caller_is_answered(
    pem, client_tls, monkeypatch, caplog
):
    accept = socket.socket.accept
    failures = [OSError(24, "Too many open files")]

    def failing_once(sock):
        if failures:
            raise failures.pop()
        return accept(sock)

    monkeypatch.setattr(socket.socket, "accept", failing_once)
    monkeypatch.setattr(sip2_listener, "ACCEPT_RETRY_SECONDS", 0)
    listener = await _listening(pem)
    reader, writer = await asyncio.wait_for(_connect(listener, client_tls), 5)

    assert await _ask(reader, writer, LOGIN + b"\r") == b"941\r"
    assert "A SIP2 accept failed with OSError" in caplog.text
    writer.close()
    await listener.stop()


async def test_a_failed_accept_is_not_tried_again_before_its_retry(pem, monkeypatch):
    """The waiting caller keeps the socket readable, so a listener still listening would spin.

    The retry is set past the test's end, and `stop` cancels it; the loop
    turns are counted, never timed.
    """
    attempts: list[None] = []

    def failing(sock):
        attempts.append(None)
        raise OSError(24, "Too many open files")

    monkeypatch.setattr(socket.socket, "accept", failing)
    monkeypatch.setattr(sip2_listener, "ACCEPT_RETRY_SECONDS", 3600)
    listener = await _listening(pem)
    client = socket.create_connection(("127.0.0.1", listener.port))
    for _ in range(100):
        if attempts:
            break
        await asyncio.sleep(0)
    for _ in range(50):
        await asyncio.sleep(0)

    assert len(attempts) == 1
    client.close()
    await listener.stop()


async def test_connections_that_never_log_in_spend_the_address_s_login_window(listener, client_tls):
    for _ in range(LOGIN_LIMIT.max_attempts):
        reader, writer = await _connect(listener, client_tls)
        await _ask(reader, writer, b"9300CNvendor|COwrong|\r")
        await _closed(reader)
        writer.close()
    await asyncio.sleep(SHORT)

    assert await _refused(listener, client_tls)


async def test_connections_that_never_log_in_spend_nothing_of_member_sign_in_s_limiter(
    listener, client_tls, monkeypatch
):
    """A shared key table would let SIP2 sources fill it and refuse every member's sign in."""
    monkeypatch.setattr(login_limiter, "_limit", RateLimit(max_attempts=1, window_seconds=60))
    reader, writer = await _connect(listener, client_tls)
    await _ask(reader, writer, b"9300CNvendor|COwrong|\r")
    await _closed(reader)
    writer.close()
    await asyncio.sleep(SHORT)

    login_limiter.check_without_counting(sip2_login_key("127.0.0.1"))


async def test_a_caller_that_logs_in_spends_nothing_of_the_address_s_window(listener, client_tls):
    for _ in range(LOGIN_LIMIT.max_attempts + 1):
        reader, writer = await _connect(listener, client_tls)
        assert await _ask(reader, writer, LOGIN + b"\r") == b"941\r"
        writer.close()
    await asyncio.sleep(SHORT)

    sip2_login_limiter.check_without_counting(sip2_login_key("127.0.0.1"))


async def test_an_address_whose_window_is_spent_is_closed_before_its_handshake(listener, client_tls):
    for _ in range(LOGIN_LIMIT.max_attempts):
        sip2_login_limiter.check(sip2_login_key("127.0.0.1"))

    assert await _refused(listener, client_tls)


async def test_another_address_s_spent_window_does_not_close_this_one(listener, client_tls):
    for _ in range(LOGIN_LIMIT.max_attempts):
        sip2_login_limiter.check(sip2_login_key("192.0.2.1"))
    reader, writer = await _connect(listener, client_tls)

    assert await _ask(reader, writer, LOGIN + b"\r") == b"941\r"
    writer.close()


def test_stopping_closes_a_live_connection(pem, client_tls, on_each_loop):
    async def body() -> tuple[bytes, bool]:
        listener = await _listening(pem)
        reader, writer = await _connect(listener, client_tls)
        login = await _ask(reader, writer, LOGIN + b"\r")
        await asyncio.wait_for(listener.stop(), 5)
        closed = await _closed(reader)
        writer.close()
        return login, closed

    assert on_each_loop(body()) == (b"941\r", True)


def _ended(client: socket.socket) -> bool:
    """Whether the server has closed the client's connection, read without waiting."""
    try:
        return client.recv(1, socket.MSG_DONTWAIT) == b""
    except ConnectionResetError:
        return True
    except BlockingIOError:
        return False


async def test_stopping_closes_a_connection_accepted_in_the_turn_before(pem, monkeypatch):
    """Its task is cancelled before a first step unless that step ran as it was made.

    Run lazily, the task never reaches the handshake, no transport owns the
    socket, and only the collector closes it. The test holds the socket, as a
    reference cycle would, so a socket left to the collector stays open. On
    asyncio's loop alone: where the stop lands is one loop turn's order.
    """
    accept = socket.socket.accept
    accepted: list[socket.socket] = []

    def recording(sock):
        pair = accept(sock)
        accepted.append(pair[0])
        return pair

    monkeypatch.setattr(socket.socket, "accept", recording)
    listener = await _listening(pem)
    client = socket.create_connection(("127.0.0.1", listener.port))
    for _ in range(100):
        if accepted:
            break
        await asyncio.sleep(0)

    await listener.stop()

    assert _ended(client)
    client.close()


async def test_a_closed_connection_s_tls_shutdown_is_bounded_as_its_handshake_is(
    pem, client_tls, monkeypatch
):
    """The loop's own default is 30 s, a descriptor held long after its slot was freed."""
    loop = asyncio.get_running_loop()
    connect = loop.connect_accepted_socket
    asked: list[float | None] = []

    async def recording(*args, **kwargs):
        asked.append(kwargs.get("ssl_shutdown_timeout"))
        return await connect(*args, **kwargs)

    monkeypatch.setattr(loop, "connect_accepted_socket", recording)
    listener = await _listening(pem, limits=Limits(handshake_seconds=7.0))
    reader, writer = await _connect(listener, client_tls)
    await _ask(reader, writer, LOGIN + b"\r")

    assert asked == [7.0]
    writer.close()
    await listener.stop()


class TestTheConfiguration:
    @pytest.fixture(autouse=True)
    def unset(self, monkeypatch):
        for name in ("SIP2_PORT", "SIP2_CERT_FILE", "SIP2_KEY_FILE"):
            monkeypatch.delenv(name, raising=False)

    def test_nothing_set_leaves_the_listener_off(self):
        assert sip2_listener.configured() is None

    def test_all_three_set_name_the_endpoint(self, monkeypatch):
        monkeypatch.setenv("SIP2_PORT", "6001")
        monkeypatch.setenv("SIP2_CERT_FILE", "/certs/sip2.crt")
        monkeypatch.setenv("SIP2_KEY_FILE", "/certs/sip2.key")

        assert sip2_listener.configured() == Endpoint(6001, Path("/certs/sip2.crt"), Path("/certs/sip2.key"))

    @pytest.mark.parametrize("given", ["SIP2_PORT", "SIP2_CERT_FILE", "SIP2_KEY_FILE"])
    def test_one_set_without_the_others_refuses_startup(self, monkeypatch, given):
        monkeypatch.setenv(given, "6001")

        with pytest.raises(RuntimeError, match="unset"):
            sip2_listener.configured()

    @pytest.mark.parametrize("port", ["0", "65536", "sip", "-1", "60 01", "١٢"])
    def test_a_port_that_is_no_port_refuses_startup(self, monkeypatch, port):
        monkeypatch.setenv("SIP2_PORT", port)
        monkeypatch.setenv("SIP2_CERT_FILE", "/certs/sip2.crt")
        monkeypatch.setenv("SIP2_KEY_FILE", "/certs/sip2.key")

        with pytest.raises(RuntimeError, match="SIP2_PORT"):
            sip2_listener.configured()

    def test_a_certificate_that_does_not_load_refuses_startup(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            sip2_listener.tls_context(Endpoint(6001, tmp_path / "missing.crt", tmp_path / "missing.key"))

    async def test_serving_unconfigured_starts_nothing(self):
        async with sip2_listener.serving(FakeDoor(), lambda: NOW) as listener:
            assert listener is None

    async def test_serving_configured_listens_until_the_block_ends(self, monkeypatch, pem, client_tls):
        endpoint = Endpoint(0, pem[0], pem[1], host="127.0.0.1")
        monkeypatch.setattr(sip2_listener, "configured", lambda: endpoint)
        async with sip2_listener.serving(FakeDoor(), lambda: NOW) as listener:
            assert listener is not None
            reader, writer = await _connect(listener, client_tls)
            assert await _ask(reader, writer, LOGIN + b"\r") == b"941\r"

        assert await _closed(reader)
        writer.close()
