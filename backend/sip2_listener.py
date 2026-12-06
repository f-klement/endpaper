"""The SIP2 listener: TLS on its own port, one `sip2.Session` a connection, and every bound on them.

`sip2.py` is the protocol and `patron_access.Sip2Door` the door behind it;
this carries lines between a socket and a session and nothing else. It is off
unless `SIP2_PORT`, `SIP2_CERT_FILE` and `SIP2_KEY_FILE` are all set, and one
or two of them refuses startup: a listener an operator meant to run and that
silently is not running is the worse failure. Behind it SIP2 answers only
while its runtime switch is on (`patron_access.sip2_open`).

**In the app's process, never its own.** `main.lifespan` starts it beside
uvicorn, so the caller's window (`ratelimit.patron_validation_limiter`), the
same object the HTTP door spends, and the source's login window
(`ratelimit.sip2_login_limiter`) are that process's memory. A listener in a
second process would give every caller a second window.

**TLS only.** No plain listener exists, so a card number and a password never
cross in the clear. A connection's slot is taken before its handshake, so the
connection cap also bounds half open handshakes; one source (an address, or
an IPv6 /64) holds at most `MAX_PER_SOURCE` of them, and a source whose
connections keep failing to log in is closed before any handshake is spent.
"""

import asyncio
import contextlib
import functools
import logging
import re
import socket
import ssl
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Final

from fastapi import HTTPException

import config
import sip2
from ratelimit import sip2_login_key, sip2_login_limiter

logger = logging.getLogger(__name__)

#: Connections at once. A library has a vendor or two; one past this is closed unanswered.
MAX_CONNECTIONS: Final = 16

#: Connections at once from one source (`ratelimit.source_of`: an address, or an IPv6 /64).
#: **Below `MAX_CONNECTIONS`**, so one source with no credentials cannot hold every slot.
MAX_PER_SOURCE: Final = 4

#: Seconds a TLS handshake may take before its connection and its slot are freed.
HANDSHAKE_SECONDS: Final = 10.0

#: Seconds a connection may wait for its next line, or for a reply to drain, before it is closed.
IDLE_SECONDS: Final = 120.0

#: Seconds the listener waits after a failed accept, as asyncio's own server does.
ACCEPT_RETRY_SECONDS: Final = 1.0

#: Bytes buffered for one line: `sip2.MAX_LINE`, the CR that ends it and the LF
#: a client ending lines CR LF leaves at its head. A longer line closes the
#: connection, so no client makes the listener hold more than this.
LINE_BYTES: Final = sip2.MAX_LINE + 2

_PORT: Final = re.compile(r"[0-9]{1,5}")

_CLOSE: Final = sip2.Reply(None, close=True)


@dataclass(frozen=True)
class Limits:
    """The bounds a listener holds its connections to. The defaults are the deployment's."""

    connections: int = MAX_CONNECTIONS
    per_source: int = MAX_PER_SOURCE
    handshake_seconds: float = HANDSHAKE_SECONDS
    idle_seconds: float = IDLE_SECONDS


@dataclass(frozen=True)
class Endpoint:
    """Where the listener binds and the certificate it presents. `host` None is every interface."""

    port: int
    certificate: Path
    key: Path
    host: str | None = None


def configured() -> Endpoint | None:
    """The configured endpoint, None when none of the three variables is set; RuntimeError for one or two."""
    values = {
        "SIP2_PORT": config.sip2_port(),
        "SIP2_CERT_FILE": config.sip2_cert_file(),
        "SIP2_KEY_FILE": config.sip2_key_file(),
    }
    missing = [name for name, value in values.items() if not value]
    if len(missing) == len(values):
        return None
    if missing:
        unset = ", ".join(missing)
        raise RuntimeError(
            f"The SIP2 listener needs SIP2_PORT, SIP2_CERT_FILE and SIP2_KEY_FILE; {unset} unset."
        )
    return Endpoint(_port(values["SIP2_PORT"]), Path(values["SIP2_CERT_FILE"]), Path(values["SIP2_KEY_FILE"]))


def _port(raw: str) -> int:
    """A port number from 1 to 65535, or RuntimeError naming what was written."""
    if _PORT.fullmatch(raw) is None or not 0 < int(raw) < 65536:
        raise RuntimeError(f"SIP2_PORT must be a port number from 1 to 65535, not {raw!r}.")
    return int(raw)


def tls_context(endpoint: Endpoint) -> ssl.SSLContext:
    """A server context over the endpoint's certificate and key, TLS 1.2 at least.

    Raises at startup for a file that is missing or does not load, so a
    deployment with a broken certificate refuses to start rather than refusing
    every vendor. Read once, so a renewed certificate is served from the next
    restart, as docs/configuration.md tells the operator.
    """
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(endpoint.certificate, endpoint.key)
    return context


@dataclass
class _Serving:
    """The listening socket, and the timer that listens again after a failed accept."""

    socket: socket.socket
    retry: asyncio.TimerHandle | None = None


@dataclass(eq=False)
class Listener:
    """One listening socket and the connections it is serving.

    `door` is shared by every connection: `patron_access.Sip2Door` holds no
    state, only a session factory. `clock` is naive UTC, as every stored time.

    **It accepts on its own socket and hands each one to TLS before anything
    reads it**, rather than `asyncio.start_server` and `StreamWriter.start_tls`:
    uvloop, the loop uvicorn runs, starts reading a connection as soon as the
    server's callback returns, so the client's hello lands in the plain
    stream's buffer before `start_tls` runs, the TLS layer never sees it, and
    every handshake times out. `connect_accepted_socket` puts TLS first on the
    socket under either loop, and admitting at the accept keeps the slot
    taken before the handshake.
    """

    door: sip2.Door
    clock: Callable[[], datetime]
    tls: ssl.SSLContext
    limits: Limits = field(default_factory=Limits)
    _serving: _Serving | None = field(default=None, init=False)
    _connections: set[asyncio.Task[None]] = field(default_factory=set, init=False)
    _per_source: dict[str, int] = field(default_factory=dict, init=False)

    @property
    def port(self) -> int:
        """The port bound, which a test asks for after binding port 0."""
        return int(self._started().socket.getsockname()[1])

    def _started(self) -> _Serving:
        if self._serving is None:
            raise RuntimeError("The SIP2 listener was not started.")
        return self._serving

    async def start(self, host: str | None, port: int) -> None:
        self._serving = _Serving(_bound(host, port))
        self._listen()

    async def stop(self) -> None:
        """Stop listening, cancel every connection, and return once each task has ended.

        **Each connection task is cancelled and nothing waits on a close**: a
        TLS close waits on the peer, so waiting on one, as asyncio's
        `Server.wait_closed` does, would let a silent vendor hold the app's
        shutdown. A task cancelled in its handshake closes its transport.
        """
        serving = self._started()
        _stop_listening(serving)
        tasks = list(self._connections)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        serving.socket.close()

    def _listen(self) -> None:
        serving = self._started()
        serving.retry = None
        asyncio.get_running_loop().add_reader(serving.socket, self._take_next)

    def _take_next(self) -> None:
        """Accept one connection and hand it on, run each time the listening socket is readable.

        **Accepted and handed on in one callback, never through
        `loop.sock_accept`**: a connection accepted into that future in the
        step `stop` cancels is never taken, and its socket is left to the
        collector. A callback runs whole or not at all.

        **A failed accept is logged and waited out, never raised**: the socket
        stays readable, so listening on at once would spin. Running out of
        descriptors is the usual one, so the wait gives connections time to end.
        """
        serving = self._started()
        try:
            connection, peer = serving.socket.accept()
        except BlockingIOError, InterruptedError, ConnectionAbortedError:
            return
        except OSError as error:
            logger.warning("A SIP2 accept failed with %s", type(error).__name__)
            _stop_listening(serving)
            serving.retry = asyncio.get_running_loop().call_later(ACCEPT_RETRY_SECONDS, self._listen)
            return
        connection.setblocking(False)
        self._accept(connection, str(peer[0]))

    def _accept(self, connection: socket.socket, address: str) -> None:
        """Give the connection a slot and a task of its own, or close it at once when it may not have one.

        **The task starts eagerly**, so its socket belongs to a transport
        before `stop` can cancel it; a task cancelled before its first step
        would leave the socket open. Its slot and its source's are freed by
        its done callback, which runs however the task ends.
        """
        source = sip2_login_key(address)
        if not self._admits(source):
            connection.close()
            return
        self._per_source[source] = self._per_source.get(source, 0) + 1
        task = asyncio.Task(self._connection(connection, source), eager_start=True)
        self._connections.add(task)
        task.add_done_callback(functools.partial(self._ended, source))

    def _ended(self, source: str, task: asyncio.Task[None]) -> None:
        """Free a finished connection's slot and its source's."""
        self._connections.discard(task)
        held = self._per_source.pop(source) - 1
        if held:
            self._per_source[source] = held

    async def _connection(self, connection: socket.socket, source: str) -> None:
        """One connection from handshake to close, counting a login against its source if none came."""
        session = sip2.Session(self.door)
        try:
            streams = await self._handshake(connection)
            if streams is not None:
                await self._held(*streams, session)
        finally:
            _count_if_never_logged_in(session, source)

    async def _held(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, session: sip2.Session
    ) -> None:
        """Serve a connection whose TLS is up, and close it after."""
        try:
            await self._serve(reader, writer, session)
        finally:
            writer.close()

    def _admits(self, source: str) -> bool:
        """Whether a slot is free, the source holds fewer than its share, and it has wrong logins to spare."""
        return (
            len(self._connections) < self.limits.connections
            and self._per_source.get(source, 0) < self.limits.per_source
            and _room_to_log_in(source)
        )

    async def _serve(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, session: sip2.Session
    ) -> None:
        """Each line answered until the session, the client or a bound ends it."""
        while (line := await self._next_line(reader)) is not None:
            if not await self._write(writer, await self._answer(session, line)):
                return

    async def _handshake(
        self, connection: socket.socket
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter] | None:
        """The streams once TLS is up within `handshake_seconds`; None for a plain, old or slow client.

        The reader holds at most `LINE_BYTES`, so no client makes the listener
        buffer more than one line. **The TLS shutdown is bounded as the
        handshake is**: a close waits for the peer's reply, and under the
        loop's default of 30 s a closed connection would hold its descriptor
        long after its slot was freed.
        """
        loop = asyncio.get_running_loop()
        reader = asyncio.StreamReader(limit=LINE_BYTES, loop=loop)
        protocol = asyncio.StreamReaderProtocol(reader, loop=loop)
        try:
            transport, _ = await loop.connect_accepted_socket(
                lambda: protocol,
                connection,
                ssl=self.tls,
                ssl_handshake_timeout=self.limits.handshake_seconds,
                ssl_shutdown_timeout=self.limits.handshake_seconds,
            )
        except OSError:
            return None
        return reader, asyncio.StreamWriter(transport, protocol, reader, loop)

    async def _next_line(self, reader: asyncio.StreamReader) -> bytes | None:
        """The next line without its CR, or None to close: idle too long, a line too long, the client gone."""
        try:
            async with asyncio.timeout(self.limits.idle_seconds):
                line = await reader.readuntil(b"\r")
        except OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError:
            return None
        return line[:-1]

    async def _answer(self, session: sip2.Session, line: bytes) -> sip2.Reply:
        """The session's reply, worked in a thread as a sync route's is, since the door reads the database.

        **Anything raised closes the connection and is logged by its type
        alone**, never its message: one from a query can carry the card number
        it was asked about. A caller deleted between the door's reload and its
        commit is answered as withdrawn by the door itself; this is the floor
        under whatever else a door may raise.
        """
        try:
            return await asyncio.to_thread(session.answer, line, self.clock())
        except Exception as error:  # noqa: BLE001  the floor under any door, see above
            logger.error("A SIP2 message failed with %s; its connection is closed", type(error).__name__)
            return _CLOSE

    async def _write(self, writer: asyncio.StreamWriter, reply: sip2.Reply) -> bool:
        """Write the reply if there is one; whether the connection stays up."""
        if reply.data is not None:
            writer.write(reply.data)
            try:
                async with asyncio.timeout(self.limits.idle_seconds):
                    await writer.drain()
            except OSError:
                return False
        return not reply.close


def _bound(host: str | None, port: int) -> socket.socket:
    """A non blocking listening socket. `host` None is every interface, IPv6 too where it can."""
    if host is None and socket.has_dualstack_ipv6():
        listening = socket.create_server(("", port), family=socket.AF_INET6, dualstack_ipv6=True)
    else:
        listening = socket.create_server((host or "", port))
    listening.setblocking(False)
    return listening


def _stop_listening(serving: _Serving) -> None:
    """Accept nothing more: the reader off and a pending retry dropped."""
    asyncio.get_running_loop().remove_reader(serving.socket)
    if serving.retry is not None:
        serving.retry.cancel()


def _room_to_log_in(source: str) -> bool:
    """Whether the source's connections that never logged in leave room this minute. Spends nothing."""
    try:
        sip2_login_limiter.check_without_counting(source)
    except HTTPException:
        return False
    return True


def _count_if_never_logged_in(session: sip2.Session, source: str) -> None:
    """Count a connection that ended without a login against its source, a `sip2_login_key`.

    A wrong secret closes the connection, so one login a connection is the
    most a client gets, and counting the connections that never logged in is
    counting the wrong logins: `ratelimit.LOGIN_LIMIT` a minute, a member's
    own. A plain client, a failed handshake and an idle one count the same,
    since each spent a slot and named no caller.

    **Counted at the end, so a burst passes the window by its share**: room is
    asked at the accept and spent here, so connections open together each find
    the room the first did. One source holds at most `MAX_PER_SOURCE` at once,
    so a burst passes its limit by `MAX_PER_SOURCE` less one at most.
    """
    if session.caller is None:
        with contextlib.suppress(HTTPException):
            sip2_login_limiter.check(source)


@contextlib.asynccontextmanager
async def serving(door: sip2.Door, clock: Callable[[], datetime]) -> AsyncIterator[Listener | None]:
    """The listener over `door` while the block runs, or None where it is not configured."""
    endpoint = configured()
    if endpoint is None:
        yield None
        return
    listener = Listener(door, clock, tls_context(endpoint))
    await listener.start(endpoint.host, endpoint.port)
    logger.info("SIP2 listener started on port %d", listener.port)
    try:
        yield listener
    finally:
        await listener.stop()
