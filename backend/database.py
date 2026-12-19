"""The engine and the session: connection settings for SQLite and Postgres, per connection setup,
and commit and rollback hooks.
"""

import logging
import os
import ssl
from collections.abc import Callable, Collection, Generator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, cast

from sqlalchemy import Select, String, bindparam, create_engine, event, exc, text
from sqlalchemy.engine import Engine, ExceptionContext, make_url
from sqlalchemy.engine.default import DefaultDialect
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import DeclarativeBase, Session, SessionTransaction, sessionmaker
from sqlalchemy.pool import QueuePool
from sqlalchemy.sql.functions import FunctionElement

import logs
from config import database_ssl_mode, database_ssl_root_cert, database_url

logger = logging.getLogger("endpaper.database")

DATABASE_URL = database_url()


# ── How much this deployment insists on TLS to the database ──────────────────
#
# **This is weaker than the standard this repository holds itself to on its
# other credentialed outbound connection, and the gap is deliberate.**
# `mailer.send` builds `ssl.create_default_context()` itself, takes no context
# from a caller, has no setting that relaxes it, and fails on a server that will
# not upgrade. Here the default tolerates a server that will not upgrade. The
# owner ruled it: a self hosted Postgres is overwhelmingly a container on the
# same compose network with no certificate at all, so the mail module's posture
# as a default would refuse the ordinary deployment on an upgrade nobody asked
# for. What the ruling does close is the *silence*: the downgrade is logged, and
# an operator who wants the mail module's posture can have it by name.
#
# **The vocabulary is libpq's**, because an operator reaching for this has met it
# in `psql`, in a connection string and in every managed Postgres' documentation,
# and inventing a second spelling for a decision they have already made once is
# how a setting gets set wrong.
#
# **`allow` is the one libpq name absent, and absent rather than approximated.**
# It means "cleartext first, TLS only if the server insists", and pg8000 has no
# spelling for it: `_make_socket` sends the SSLRequest before anything else or
# not at all. A name accepted here that did something else would be worse than
# a name that is refused.


@dataclass(frozen=True)
class _Posture:
    """What one mode name promises, in the only terms pg8000 acts on.

    **`refuse_downgrade` is also "hand pg8000 a context", and that is one fact
    rather than two.** `pg8000.core._make_socket` raises `Server refuses SSL`
    exactly when the server declined the upgrade **and** `orig_ssl_context is not
    None`; with `None` it falls through and the session continues in the clear.
    So a context is not only what verification is carried in, it is the whole of
    what makes a refusal loud. Read against pg8000 1.31.5's source.

    `verify_mode` and `check_hostname` describe the context that gets built, so
    they are read only when one is.
    """

    #: Whether the SSLRequest is sent at all.
    attempt: bool
    #: Whether a server that declines the upgrade is a failure.
    refuse_downgrade: bool
    #: What the context checks. `prefer` leaves pg8000 to build its own, which
    #: is `CERT_NONE` with `check_hostname` off; these two say so rather than
    #: leaving a reader to go and look.
    verify_mode: ssl.VerifyMode
    check_hostname: bool


#: What `DATABASE_SSL_MODE` may be set to, and what each name buys.
#:
#: **The population is derived from this table and asserted in
#: `tests/test_database.py`**, so a sixth name reds there by name rather than
#: arriving with no arm of its own.
_SSL_MODES: Final[Mapping[str, _Posture]] = {
    "disable": _Posture(False, False, ssl.CERT_NONE, False),
    "prefer": _Posture(True, False, ssl.CERT_NONE, False),
    "require": _Posture(True, True, ssl.CERT_NONE, False),
    "verify-ca": _Posture(True, True, ssl.CERT_REQUIRED, False),
    "verify-full": _Posture(True, True, ssl.CERT_REQUIRED, True),
}

#: Applied when the environment says nothing.
#:
#: **`prefer` is exactly what this engine did before the setting existed**, so no
#: deployment's behaviour changes on the upgrade that adds it: `ssl_context=None`
#: is pg8000's own default and is what `connect_args={}` left it at. The one
#: visible difference is the warning below.
DEFAULT_SSL_MODE: Final = "prefer"

#: The only driver any of this reaches. `ssl_context` is pg8000's connect
#: argument and nothing else's, so handing it to another driver would be a
#: `TypeError` at the first connection rather than a posture.
_PG8000: Final = "postgresql+pg8000"


def _ssl_context(mode: str, ca_file: str) -> bool | ssl.SSLContext | None:
    """The `ssl_context` connect argument one mode name resolves to.

    Three of pg8000's four accepted values are reached from here, and each means
    something a context cannot say: `False` is "never send the SSLRequest",
    `None` is "send it and accept either answer". Anything else is a context,
    and handing one over is what turns a declined upgrade into a raise.

    **No socket is opened and none can be**, which is what makes the per mode
    arms in `tests/test_database.py` able to read the hostname check and the
    verify mode off the thing the driver will actually use.
    """
    posture = _SSL_MODES[mode]
    if not posture.attempt:
        return False
    if not posture.refuse_downgrade:
        return None
    # `cafile=` **replaces** the default store rather than adding to it, which is
    # `create_default_context`'s own documented behaviour and libpq's for
    # `sslrootcert`. `config.database_ssl_root_cert` is where that is stated for
    # an operator.
    context = ssl.create_default_context(cafile=ca_file or None)
    # Hostname first, in this order, for every mode. `check_hostname` cannot be
    # true while `verify_mode` is `CERT_NONE`, and `create_default_context`
    # hands back both set, so clearing the flag before relaxing the mode is the
    # one ordering that raises on none of the modes that reach here.
    context.check_hostname = posture.check_hostname
    context.verify_mode = posture.verify_mode
    return context


def _ssl_connect_args(url: str, mode: str, ca_file: str) -> dict[str, Any]:
    """The TLS half of `connect_args`, with every refusal this setting has.

    **A TLS setting the connection cannot honour is refused, never ignored.**
    Both refusals below are one rule: a deployment that set something and got
    nothing reads its own compose file afterwards and believes the connection is
    protected. An ignored setting is how that belief survives.
    """
    if make_url(url).drivername != _PG8000:
        if mode or ca_file:
            raise RuntimeError(
                "DATABASE_SSL_MODE and DATABASE_SSL_ROOT_CERT are read only for a "
                f"`{_PG8000}://` URL, and this deployment's DATABASE_URL is not one. "
                "Unset them, or point DATABASE_URL at the server you meant."
            )
        return {}

    chosen = mode or DEFAULT_SSL_MODE
    if chosen not in _SSL_MODES:
        raise RuntimeError(
            f"DATABASE_SSL_MODE={chosen!r} is not one of: {', '.join(_SSL_MODES)}. "
            "These are libpq's own names less `allow`, which this driver cannot "
            "spell."
        )

    if ca_file:
        _check_the_ca_file(chosen, ca_file)

    return {"ssl_context": _ssl_context(chosen, ca_file)}


def _check_the_ca_file(chosen: str, ca_file: str) -> None:
    """Refuse a CA file the mode would never read, or one this process cannot see."""
    if _SSL_MODES[chosen].verify_mode is not ssl.CERT_REQUIRED:
        raise RuntimeError(
            f"DATABASE_SSL_ROOT_CERT is set and DATABASE_SSL_MODE={chosen} checks "
            "no certificate, so the file would never be read. Set "
            "DATABASE_SSL_MODE=verify-ca or verify-full, or unset the CA file."
        )
    # **Read it here rather than letting the context raise.** This runs in
    # the container, and the overwhelmingly likely failure is a path that
    # exists on the host and was never mounted, which `ssl` reports as a
    # bare `FileNotFoundError` naming neither the variable nor the reason.
    if not Path(ca_file).is_file():
        raise RuntimeError(
            f"DATABASE_SSL_ROOT_CERT={ca_file!r} is not a file this process can "
            "see. In a container the CA has to be mounted in, and the path is the "
            "one inside the container rather than the one on the host."
        )


def _refuse_a_driver_this_image_lacks(url: str) -> None:
    """Refuse a Postgres URL naming any driver but pg8000, before SQLAlchemy loads it.

    **A bare `postgresql://` asks SQLAlchemy for psycopg**, and this image carries
    pg8000 alone, so left to SQLAlchemy that URL dies in `create_engine` with a
    `ModuleNotFoundError` naming a package that is not the problem. `postgres://`
    fails the same way under another name, and so does any other driver spelled
    after the `+`: nothing else here is installed, and `ssl_context` and the error
    mapping below speak pg8000 alone. Refused rather than rewritten, by the
    owner's ruling: a URL that silently became a different URL would hide itself
    from somebody who installed another driver on purpose.

    **It must run before `create_engine`**, which imports the driver; `_connect_args`
    is evaluated first because it is that call's argument. The message names the
    driver and never the URL, which carries the password.
    """
    parsed = make_url(url)
    if parsed.get_backend_name() in {"postgresql", "postgres"} and parsed.drivername != _PG8000:
        raise RuntimeError(
            f"DATABASE_URL asks for the {parsed.drivername!r} Postgres driver, and this "
            f"image carries only pg8000. Spell the scheme `{_PG8000}://`, as in "
            f"`{_PG8000}://user:password@host/endpaper`."
        )


def _connect_args(url: str, mode: str, ca_file: str) -> dict[str, Any]:
    """Everything handed to the driver that the URL cannot carry."""
    _refuse_a_driver_this_image_lacks(url)
    args: dict[str, Any] = {}
    if "sqlite" in url:
        # SQLite guards connections against cross-thread use; FastAPI hands the
        # session to worker threads, so that guard has to be lifted.
        args["check_same_thread"] = False
    args.update(_ssl_connect_args(url, mode, ca_file))
    return args


#: **Read once, beside the engine they configure.** A connection argument is
#: baked into a built engine, so a later environment change cannot move it and a
#: per connection read would report a mode the pool is not using. The raw value
#: is kept too, because empty and `prefer` mean different things to the refusal
#: above: one is a deployment that said nothing, the other one that chose.
_SSL_MODE_AS_SET: Final = database_ssl_mode()
_SSL_ROOT_CERT: Final = database_ssl_root_cert()
SSL_MODE: Final = _SSL_MODE_AS_SET or DEFAULT_SSL_MODE

#: **The pool's capacity and patience, set here so the figures are this
#: repository's.** Three availability arguments are written against them:
#: `metadata._HARDER_AT_ONCE` refuses to wait because a waiter holds one of
#: these, and the backfill's slots and deadline in `routers/books.py` count how
#: many one member holds. They equal SQLAlchemy's `QueuePool` defaults; set
#: rather than inherited, a release that moves a default cannot move those
#: arguments with nothing going red.
POOL_SIZE: Final = 5
POOL_OVERFLOW: Final = 10
POOL_TIMEOUT_SECONDS: Final = 30


def _pool_args(url: str) -> dict[str, Any]:
    """The pool arguments for a URL whose pool queues, and none for one that does not.

    **Asked of the dialect rather than assumed**: an in memory SQLite URL gets a
    pool that does not queue, and `max_overflow` is a `TypeError` there.
    """
    parsed = make_url(url)
    dialect = cast(type[DefaultDialect], parsed.get_dialect())
    if not issubclass(dialect.get_pool_class(parsed), QueuePool):
        return {}
    return {
        "pool_size": POOL_SIZE,
        "max_overflow": POOL_OVERFLOW,
        "pool_timeout": POOL_TIMEOUT_SECONDS,
    }


engine = create_engine(
    DATABASE_URL,
    connect_args=_connect_args(DATABASE_URL, _SSL_MODE_AS_SET, _SSL_ROOT_CERT),
    **_pool_args(DATABASE_URL),
    # **A statement error names its statement and never its bound values.**
    # Without this an unhandled database error carries `[parameters: ...]`,
    # and the handlers that log one with its traceback, the 500 handler and the
    # overdue ticker, write whatever was bound: a settings save under a held
    # lock wrote the bot token, a duplicate first write the mail password, and
    # any table's write a member's text or a password hash.
    hide_parameters=True,
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

#: Whether the downgrade check below has anything to look at. Derived once: the
#: listener runs per physical connection and re parsing the URL there would be a
#: parse per connection to answer a question the URL settles at import.
_SPEAKS_PG8000: Final = make_url(DATABASE_URL).drivername == _PG8000


def _speaks_postgres(url: str) -> bool:
    """Whether a URL names the Postgres dialect, whatever drives it.

    **The dialect, where the check above takes the driver, and the difference
    is deliberate.** That one reads a private pg8000 attribute, so naming the
    driver is what makes it honest. This one emits standard SQL every Postgres
    driver carries, and gating it on pg8000 would leave a deployment that
    swapped the driver carrying the defect with nothing saying so. The caveat
    on that argument is that the dependency file pins one driver, so the other
    spellings are a shape this answers for rather than a deployment that
    exists.

    **A function rather than an inline expression, because a gate written as a
    substring test is a mutation nothing could see.** `"postgresql" in url` is
    the spelling somebody reaches for and it answers `True` for
    `sqlite:///./postgresql.db`. Parsing the URL is what refuses that, and
    `TestTheZoneGateReadsTheDialectAndNotTheDriver` drives this rather than
    re-deriving the same expression beside the rule, which is what the first
    version of those arms did: they asserted a fact about SQLAlchemy and
    nothing about this gate.
    """
    return make_url(url).get_backend_name() == "postgresql"


#: Whether the session zone listener below has anything to set. Derived once,
#: for the reason the check above is.
_SPEAKS_POSTGRES: Final = _speaks_postgres(DATABASE_URL)


def _is_encrypted(dbapi_connection: Any) -> bool | None:
    """Whether this connection's socket is wrapped, or `None` for "no answer".

    **Three outcomes rather than two, and the third is the point.** The socket
    is read off pg8000's own `_usock`, a private attribute, because the driver
    publishes nothing else that distinguishes an upgraded connection from one
    that fell back. A two outcome probe would report "cleartext" whenever it
    could not read the socket at all, which is an alarm nobody believes twice.

    **`None` has two causes and this does not claim to tell them apart.** pg8000
    sets `_usock` at connect and sets it back to `None` in `close`, so a renamed
    attribute and an already closed connection arrive here identically. Naming
    one of them in the message would be a guess: the earlier wording blamed the
    driver for moving, which is false on a closed connection.

    **The listener below can only ever meet the first**, because it runs on the
    `connect` event, where the socket has just been made. The ambiguity is
    reachable only by calling this directly, which the real server arms do.
    That the attribute is there at all is not left to a reading: the pipeline's
    Postgres job asserts this answers `False` rather than `None` against a
    server with no TLS.
    """
    socket = getattr(dbapi_connection, "_usock", None)
    if socket is None:
        return None
    return isinstance(socket, ssl.SSLSocket)


@event.listens_for(engine, "connect")
def _say_so_when_the_session_is_in_the_clear(connection: Any, _record: Any) -> None:
    """The half of the owner's ruling that `prefer` carries: never silently.

    Only `prefer` can get here and be surprised. `disable` asked for cleartext,
    and every other mode hands pg8000 a context, which makes a declined upgrade
    an exception from the driver rather than a session to report on.

    **Per physical connection, not per request.** SQLAlchemy fires `connect`
    when the pool opens a socket, so a cleartext server costs one line per
    connection the pool opens and not one per query.
    """
    if SSL_MODE != "prefer" or not _SPEAKS_PG8000:
        return
    encrypted = _is_encrypted(connection)
    if encrypted is None:
        logger.error(
            "Cannot tell whether the database connection is encrypted: the driver "
            "handed back no socket to read. Set DATABASE_SSL_MODE=require or stronger "
            "to have the driver refuse a downgrade instead of relying on this check.",
            extra=logs.event("database_tls.unknown"),
        )
    elif not encrypted:
        logger.warning(
            "The database server declined TLS, so this connection carries the password "
            "and every row in the clear. DATABASE_SSL_MODE is prefer, which tolerates "
            "that; set it to require, verify-ca or verify-full to refuse it.",
            extra=logs.event("database_tls.declined"),
        )


@event.listens_for(engine, "connect")
def _sqlite_pragmas(connection: Any, _record: Any) -> None:
    """The settings SQLite does not give you by default.

    Applied per connection, because that is the only scope SQLite has for all
    but the journal mode.

    **`foreign_keys`** is off by default, which makes every `ForeignKey` in
    `models.py` and the `ON DELETE CASCADE` on `book_tags` decorative: they
    describe intent and enforce nothing. That is not theoretical here.
    Migration `d4a91f3c72e8` had to delete association rows by hand for
    exactly this reason, and `delete_tag` clears them itself rather than
    trusting the cascade. Turning it on makes the schema mean what it says.

    **WAL** lets a reader and the writer work at once. Without it, any write
    blocks every read for its duration, and this app has writes that are not
    short: an import, a restore, emptying the trash.

    **`busy_timeout`** is what turns the remaining contention into a wait
    rather than an immediate "database is locked" error. Five seconds is long
    enough for any write this app makes and short enough not to hide a
    deadlock.

    **`secure_delete`** zeroes deleted content, so an erased patron's name
    leaves the file at the next checkpoint rather than staying in free space
    until the page is reused. Off, it stays, and a copy of the volume still
    holds it after the erasure answered 204. The Alpine image's SQLite is
    built with it on, so this changes nothing there; it is set so the erasure
    does not rest on a compile flag, which the SQLite in uv's own Python
    lacks. `ON` rather than `FAST`, which keeps the I/O but leaves traces on
    free list pages: measured on SQLite 3.46, deleting 5000 books in one
    transaction took 149 to 181 ms on, 42 to 52 ms fast and 13 to 33 ms off,
    and the image already pays the first. What it leaves is in the data
    model's patron section.
    """
    if "sqlite" not in DATABASE_URL:
        return
    cursor = connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.execute("PRAGMA secure_delete=ON")
        cursor.execute(f"PRAGMA synchronous={_synchronous()}")
    finally:
        cursor.close()


#: Whether `_a_savepoint_opens_its_transaction` acts. Parsed rather than matched
#: as a substring, for `_speaks_postgres`'s reason.
_SPEAKS_SQLITE: Final = make_url(DATABASE_URL).get_backend_name() == "sqlite"


@event.listens_for(engine, "savepoint")
def _a_savepoint_opens_its_transaction(connection: Any, _name: str | None) -> None:
    """On SQLite, open the transaction a savepoint belongs to, if none is open.

    **pysqlite opens a transaction only before a write**, so a
    `Session.begin_nested()` ahead of the transaction's first write issued
    SAVEPOINT outermost, its RELEASE committed, and the rollback meant to undo
    the step undid nothing. Every `begin_nested` caller counts on that
    rollback. Remove this and
    `tests/test_database.py::TestASavepointBelongsToItsTransaction` goes red.

    **Here and not SQLAlchemy's recipe**, which turns pysqlite's handling off
    and BEGINs every transaction at its first statement. Under WAL that holds a
    read's snapshot until the first write, and a write after another writer's
    commit then fails "database is locked" at once (`SQLITE_BUSY_SNAPSHOT`,
    which `busy_timeout` does not retry): any request that reads, then writes,
    as a run of the suite under the recipe measured.

    **IMMEDIATE, for the same reason**: it takes the write lock now, waiting
    `busy_timeout` for it as a write after pysqlite's own BEGIN does, so the
    reads inside the savepoint cannot go stale before its write.

    **On the driver, not through SQLAlchemy's driver SQL call**, so the BEGIN reaches no
    `before_cursor_execute` listener, as pysqlite's own BEGIN never did.

    **Its failure is wrapped as SQLAlchemy's**, because SQLAlchemy dispatches
    this event outside its own error handling. A busy BEGIN would otherwise
    escape as the driver's `sqlite3.OperationalError`, past `tallies.counted`
    and `errors.DATABASE_ERRORS`, and a writer holding the lock would turn a
    public search into a 500.
    """
    if not _SPEAKS_SQLITE:
        return
    driver = connection.connection.driver_connection
    if not driver.in_transaction:
        _begin_immediate(connection, driver)


def _begin_immediate(connection: Any, driver: Any) -> None:
    """BEGIN IMMEDIATE on `driver`, its failure raised as SQLAlchemy's `DBAPIError` of the same kind."""
    dbapi_error = connection.dialect.loaded_dbapi.Error
    try:
        driver.execute("BEGIN IMMEDIATE")
    except dbapi_error as error:
        raise exc.DBAPIError.instance(
            "BEGIN IMMEDIATE", None, error, dbapi_error, dialect=connection.dialect
        ) from error


#: What `PRAGMA synchronous` may be set to. Anything else is refused rather than
#: passed through, because this value is read from the environment and reaches a
#: statement that cannot be parameterised.
_SYNCHRONOUS_MODES: Final = frozenset({"OFF", "NORMAL", "FULL", "EXTRA"})


def _synchronous() -> str:
    """How hard SQLite works to survive a power cut. FULL unless told otherwise.

    **FULL in production and that is not negotiable**: it is what makes a commit
    survive the machine losing power, and this database is somebody's only copy
    of a hand-built catalogue.

    **OFF in the test suite**, set by `tests/conftest.py`, and the reason is
    measurable rather than stylistic. A run performs tens of thousands of
    inserts, each fsynced, into a database deleted at the end of it. The suite
    was measured at 0.68 cores across two workers: it was not computing, it was
    waiting for a disk to acknowledge writes nobody would ever read.

    Durability is meaningless for a database thrown away at the end of the run,
    so this is one of the rare cases where the unsafe setting is the correct
    one, and it is scoped so it cannot leak: an unknown value falls back to
    FULL rather than being passed to SQLite.
    """
    mode = os.getenv("SQLITE_SYNCHRONOUS", "FULL").strip().upper()
    return mode if mode in _SYNCHRONOUS_MODES else "FULL"


#: The session setting every naive timestamp column on Postgres is cast
#: through, and the one value that makes the two writers of those columns
#: agree.
#:
#: Not an environment knob. A deployment that wants local wall clock in the
#: database has to change the columns, not this: the application's own writes
#: are naive UTC and would not move with it.
#:
#: **That sentence is held by two arms rather than stated**, because the
#: neighbour three screens up does read the environment and reaches a
#: statement that cannot be parameterised, so this file already contains the
#: shape somebody would copy. `TestTheSessionZoneIsALiteralAndNotAnEnvironmentRead`
#: holds both halves: that this value is a literal, and that the statement
#: below interpolates this name and nothing else. **One arm held only the
#: first**, and a read moved into the interpolation passed it.
_SESSION_TIME_ZONE: Final = "UTC"


@event.listens_for(engine, "connect")
def _pin_the_postgres_session_zone(connection: Any, _record: Any) -> None:
    """Pin the session zone, because every naive timestamp is cast through it.

    **Measured against a real Postgres 18.6 whose own zone is
    America/New_York**, rather than inferred from compiling the metadata. The
    thirty one `DateTime` columns in `models.py` are declared without
    `timezone=True`, and sixteen of them carry `server_default=func.now()`,
    which compiles to `now()`: a `timestamptz` implicitly cast into `TIMESTAMP
    WITHOUT TIME ZONE`, and **that cast reads the session `TimeZone`**. On that
    server one row took the database side default and the application's own
    value in the same statement, and they landed four hours apart. With this
    set they land equal.

    **UTC and not the server's zone, because the other writer is already
    fixed.** The application writes `datetime.now(UTC).replace(tzinfo=None)`.
    So this is what makes two writers of one column agree, not a preference
    about how to store time.

    **Per physical connection, like the pragmas above, because the setting is
    session scoped.** Measured on the same server: `RESET TIME ZONE` puts a
    session back on the server's own, so nothing inherits this from elsewhere.

    **Autocommit around the statement, and it is the whole of why this works.**
    Measured with pg8000 over three connections: issued plainly, the zone reads
    `UTC` until the first `rollback` on that connection and `America/New_York`
    for the rest of its life in the pool, which is **every** session the pool
    hands out after the first transaction that rolls back. With autocommit on
    for the statement it survives a rollback, a commit and the connection being
    handed out again. Remove the two assignments and the listener still sets
    the zone, still passes an arm that reads it on a fresh connection, and
    stops working in production, which is what
    `backend/tests/test_database.py::test_the_statement_runs_with_autocommit_on`
    holds.

    **Rows written before this landed keep the zone they were written in.**
    A Postgres deployment away from UTC has database side timestamps in local
    wall clock and application side ones in UTC, in the same columns, and
    nothing here moves them: this stops the divergence growing and does not
    repair it.

    **A repair needs the writer per row as well as the offset, and the writer
    is not recorded either.** A column carrying a database side default also
    takes application writes, and those rows are already in the target zone,
    so a blanket shift corrupts exactly the rows that were right. Both facts
    are absent from the rows, which is why this is a migration somebody has to
    decide about rather than something this listener can do.

    **SQLite reaches none of this and that is not an oversight.** There,
    `func.now()` compiles to `CURRENT_TIMESTAMP`, which is UTC by definition,
    so the column already agrees with the application. It also means **no arm
    in the suite can observe this listener running**, since the suite is
    SQLite: the arms below call it directly and the pipeline's Postgres job is
    where it meets a server.
    """
    if not _SPEAKS_POSTGRES:
        return
    # **No early return on a connection that is already autocommitting.** The
    # statement has to run on every physical connection whatever state the
    # driver hands it in, and an `if connection.autocommit: return` added here
    # reddened none of the twelve arms until one of them asserted the
    # statements as well as the flag.
    was_autocommitting = connection.autocommit
    connection.autocommit = True
    cursor = connection.cursor()
    try:
        # **Nothing catches this.** A `SET TIME ZONE` that fails is a
        # connection whose timestamps will disagree with the application's, so
        # the pool handing it out is worse than the connection failing.
        cursor.execute(f"SET TIME ZONE '{_SESSION_TIME_ZONE}'")
    finally:
        # **The order of these two is not load bearing and no arm holds it.**
        # Said here because every other line in this block is: closing a
        # cursor runs no statement, so swapping them changes nothing, and a
        # reader looking for the reason would otherwise invent one.
        cursor.close()
        connection.autocommit = was_autocommitting


def server_fields(error: exc.DBAPIError) -> dict[str, object] | None:
    """The server's fields of a driver error, or None where it carries none.

    pg8000 hands them over as a dict in the exception's first argument, keyed
    by Postgres's one letter field codes: `C` the SQLSTATE, `n` a constraint.
    SQLite errors carry none. The one reader of that shape, so a driver that
    moves it is followed here once.
    """
    original = error.orig
    fields = original.args[0] if original is not None and original.args else None
    return fields if isinstance(fields, dict) else None


#: The SQLAlchemy class for each SQLSTATE class the application tells apart,
#: as PEP 249 names them. Class 22 is a data exception: a value too long for
#: its VARCHAR (22001), out of range for its INTEGER (22003), a NUL in text
#: (22021). Class 23 is an integrity constraint violation: a NOT NULL (23502),
#: a foreign key (23503), a unique key (23505), a CHECK (23514).
_ERROR_CLASS_BY_SQLSTATE_CLASS: Final[dict[str, type[exc.DBAPIError]]] = {
    "22": exc.DataError,
    "23": exc.IntegrityError,
}


@event.listens_for(Engine, "handle_error", retval=True)
def _a_refusal_is_raised_as_its_kind(context: ExceptionContext) -> exc.DBAPIError | None:
    """Raise a server refusal as the class its SQLSTATE names.

    **pg8000 raises `IntegrityError` for 23505 alone** and `ProgrammingError`
    for every other SQLSTATE, so on Postgres a CHECK or a foreign key refusal
    passed every `except IntegrityError` in the application and answered 500
    where SQLite, whose driver raises `IntegrityError` for all of class 23,
    answered the route's refusal. Translated here, once, rather than at each
    catch.

    Only the class changes: the statement, the driver's own exception as
    `orig` and the hidden parameters are the original's. A SQLSTATE outside
    the map, a deadlock among them, and a driver error carrying none are left
    as they were.

    **On `Engine`, the class, and not on `engine`**, so the engine
    `migrations/env.py` builds for a revision raises a refusal as its kind
    too: an upgrade a stored row breaks a new CHECK for is an
    `IntegrityError` on both engines.
    """
    error = context.sqlalchemy_exception
    if not isinstance(error, exc.DBAPIError):
        return None
    fields = server_fields(error)
    sqlstate = fields.get("C") if fields is not None else None
    kind = _ERROR_CLASS_BY_SQLSTATE_CLASS.get(sqlstate[:2]) if isinstance(sqlstate, str) else None
    if kind is None or isinstance(error, kind):
        return None
    return kind(
        error.statement,
        error.params,
        context.original_exception,
        hide_parameters=error.hide_parameters,
        connection_invalidated=error.connection_invalidated,
    )


# ── Where a query's two dialects differ ──────────────────────────────────────
#
# **Expressions only.** A query module names a concept and the arm for each
# engine lives here, so a second dialect is a list in one file rather than a
# hunt for dialect specific calls across every module that queries.
#
# **The schema's dialect differences are not here and do not belong here**:
# they are the CHECK constraints and partial index clauses in `models.py`, and
# the DDL a deployment actually runs is `migrations/`. Claiming this file as the
# only home for both halves sends a reader to one file and past the half where
# both of this rule's bugs lived.


class MonthBucket(FunctionElement[str]):
    """A "YYYY-MM" label for a timestamp column. The stats group on it.

    `func.strftime` stood at both call sites and is SQLite only, so any other
    engine would raise on the two endpoints that used it. One construct rather
    than a branch at each call site, because the month bucket is one concept
    and both callers group and order by its label.

    An unsupported dialect fails when the query is compiled, by the default
    arm below, rather than emitting a call to a `month_bucket` function no
    database has. `backend/tests/test_dialect_portability.py` pins all three
    arms and the two endpoints.
    """

    inherit_cache = True
    name = "month_bucket"
    type = String()


@compiles(MonthBucket, "sqlite")
def _month_bucket_sqlite(element: MonthBucket, compiler: Any, **kw: Any) -> str:
    # The `%` needs no doubling because SQLite's DBAPI takes qmark parameters.
    # Under a `%` paramstyle it would read as a bind placeholder and the driver
    # would fail on the statement, which is why the Postgres arm below reaches
    # for `to_char`, whose pattern has no `%` in it at all.
    return f"strftime('%Y-%m', {compiler.process(element.clauses, **kw)})"


@compiles(MonthBucket, "postgresql")
def _month_bucket_postgresql(element: MonthBucket, compiler: Any, **kw: Any) -> str:
    return f"to_char({compiler.process(element.clauses, **kw)}, 'YYYY-MM')"


@compiles(MonthBucket)
def _month_bucket_unsupported(element: MonthBucket, compiler: Any, **kw: Any) -> str:
    """Every dialect with no arm above, refused loudly.

    Without this, SQLAlchemy compiles a `FunctionElement` generically and emits
    `month_bucket(...)`, which no database defines: the failure then arrives
    from the server as an unknown function, naming nothing about this app.
    """
    raise exc.CompileError(
        f"MonthBucket has no spelling for the {compiler.dialect.name} dialect. "
        "SQLite and Postgres are the two spelled here; add an arm in "
        "database.py rather than a dialect specific function at a call site."
    )


# ── One Book's capped child tables, one writer at a time ─────────────────────


def hold_book_ceilings(db: Session, *book_ids: int) -> bool:
    """Hold the capped child tables of `book_ids` until this transaction ends.

    **Answers whether every Book is still there.** A merge that deleted one
    while this waited releases the lock with no row left to hold, and a
    writer going on regardless writes onto a dead id: a file named for it, or
    a row its foreign key or its stale UPDATE refuses as a 500. The cover
    writers and the merge stop on False before they write anything: a route
    on one Book with its 404, a merge with `errors.MetAnotherChange`.

    **A transaction holding several Books holds them in one call**, so they are
    taken in the one lock order below. The merge does (`folding.fold`). The
    imports are the known exception: a MARC import holds each Book in record
    order until its one commit, and a CSV or OPDS gap fill holds one row's
    instance after an earlier row's flush took its items. All three answer a
    deadlock with 409 (`errors.a_lost_race_answers_409`).

    Taken before the count by the file reference report, the heading writer,
    a MARC import's link writer, the borrow of a file, and a lend or an
    approval's pickup before whether the copy is out is read, by the merge for
    its keeper and every loser before it carries rows, and by every writer of
    a Book's stored cover or further images, and by the open access accept
    before it adds a DOI or a link. `_create_book`'s identifier write takes
    none: it writes onto a Book its own transaction created, which no other
    transaction can see.
    **One lock per Book for every capped table rather than one per table**,
    because a merge carries several of them in one transaction: a lock for one
    table alone leaves the merge racing the writers of every other.

    * **Postgres** at READ COMMITTED: the Book's row, `FOR NO KEY UPDATE`,
      released by the commit or the rollback that ends the transaction. **A row
      lock rather than an advisory lock**, because an advisory lock takes an
      entry in the shared lock table and a MARC import holds one Book's lock
      for every Book it touches until its one commit: that exhausted the table
      partway through an import at the record cap. A row lock is kept on the
      row. It does not conflict with the key share lock a child row's insert
      takes, so a writer holding it still inserts under it. **It does conflict
      with the lock every `UPDATE books` takes**, so an edit to a held Book
      waits for the holder's commit. The file reference report, the heading
      writer and the link writer therefore take it only when they would add a
      row (the last two judged from the rows they loaded); the merge takes it
      always, for every Book it touches, before it reads anything.
    * **SQLite** takes no lock here and only reads the rows. It serialises
      writers from a transaction's first write to its commit, which covers a
      writer whose count follows its own insert and not one that counts before
      it writes.
    * **The instance's row is held too**, because the headings, pending
      headings, identifiers and links hang off the instance and their ceilings
      count per instance: two copies each holding only their own row would
      both count seven and both add one. It conflicts with every `UPDATE
      instances` as the item's lock does with `UPDATE books`, so a description
      edit of a held instance waits too.
    * **The items are read again under their locks** and the hold starts over
      when one names another instance: a merge that committed while this waited
      may have moved it to the keeper's, and a hold of the old instance alone
      leaves the new one's count unguarded. Started over with the items held,
      the hold waits on the new instance out of order; that needs the merge to
      commit between this function's two statements, and Postgres aborts one
      side as for any deadlock.

    **The one lock order**, for every path that locks a Book, its sibling items
    or its instance: **the instances first, in ascending id, then the items, in
    ascending id.** Its takers are this function (each door on one Book, and the
    merge for all of its Books at once) and `hold_instances`, which every other
    path takes before it locks an item: `harvest._before_flush` for every Book
    its unit of work will update or delete, every Book it stamps and every
    instance whose items it stamps, so the instance sweep's deletes are covered
    too; harvest's followers of a bulk statement on `books`, `instances` or a
    child table; and `routers.books.bulk_action` for its whole selection, before
    any flush. The unit of work then writes `instances` before `books`. No row
    lock is spelled outside this module (`tests/test_database.py` pins it), but
    an UPDATE locks without saying so, which is why a flush holds first.
    **Taken any other way, two
    transactions wait on each other**: an editor whose stamp held sibling Y
    before its `UPDATE instances` waited on a holder of Y, which held the
    instance and waited on Y, and Postgres aborts one, a 500 on a route outside
    `errors.a_lost_race_answers_409`. Book ids in ascending order do not order
    their instances, which is why every instance comes before any item.

    **Whatever is counted has to be read after this call.** A collection loaded
    before it is a count the lock did not cover, so a caller expires or
    refreshes one it may already hold, and its `instance_id` with it.
    """
    ids = sorted(set(book_ids))
    if db.get_bind().dialect.name != "postgresql":
        return len(_rows(db, _THE_ITEMS, books=ids)) == len(ids)
    while True:
        held = _held_once(db, ids)
        if held is not None:
            return held


def _held_once(db: Session, ids: list[int]) -> bool | None:
    """One pass of `hold_book_ceilings` on Postgres: whether every Book is
    there, or None to start over because one moved to another instance."""
    instances = dict(_rows(db, _HOLD_THE_INSTANCES, books=ids))
    if len(instances) < len(ids):
        # An instance it waited on was swept: gone with its Book, or emptied by
        # a merge that moved the Book to the keeper's. Read unlocked, so no item
        # lock is held while the next instance's lock is waited for.
        return None if len(_rows(db, _THE_ITEMS, books=ids)) == len(ids) else False
    now = dict(_rows(db, f"{_THE_ITEMS} FOR NO KEY UPDATE", books=ids))
    if len(now) < len(ids):
        return False
    return True if now == instances else None


def hold_instances(db: Session, instance_ids: Collection[int] = (), book_ids: Collection[int] = ()) -> None:
    """Hold `instance_ids` and the instances of `book_ids` until this transaction
    ends, in ascending id, in one statement.

    For a writer about to lock items without holding them through
    `hold_book_ceilings`, whose docstring states the one lock order and what
    breaks without it: a flush whose unit of work updates or deletes Books, a
    stamp's UPDATE of sibling items, a bulk statement on `books`. **One
    statement, never one per set**: two would take their instances in two
    ascending runs, which together are not ascending. The instances of
    `book_ids` are the ones committed when the statement runs. Postgres only:
    SQLite serialises writers whole.
    """
    if (instance_ids or book_ids) and db.get_bind().dialect.name == "postgresql":
        _rows(db, _HOLD_INSTANCES, instances=sorted(instance_ids), books=sorted(book_ids))


def hold_the_chosen(db: Session, chosen: Select[int]) -> list[int]:
    """The ids `chosen` answers, each row held until this transaction ends.

    For the patron lifecycle's tick (`lifecycle._lapsed`): the statement that
    chooses the rows locks them, so no write lands between the choice and the
    lock. **Patrons, not Books**: outside the one lock order of
    `hold_book_ceilings`, since the tick locks no instance and no item.
    `FOR UPDATE` on Postgres, taken in the statement's own order; SQLite drops
    it and serialises writers whole.
    """
    return list(db.scalars(chosen.with_for_update()))


def _rows(db: Session, statement: str, **ids: list[int]) -> list[tuple[Any, ...]]:
    """The rows `statement` answers with each `:name` bound to its ids, one
    placeholder per id; an empty list matches nothing."""
    bound = text(statement).bindparams(*(bindparam(name, expanding=True) for name in ids))
    return [tuple(row) for row in db.execute(bound, ids)]


#: The items and their instances, for `hold_book_ceilings`, in ascending id.
_THE_ITEMS: Final = "SELECT id, instance_id FROM books WHERE id IN :books ORDER BY id"

#: The instances' row locks, taken through the items, for `hold_book_ceilings`,
#: one row per Book. Only the instances' rows are locked here, in ascending
#: id; the items' follow in their own statement, in the one lock order.
_HOLD_THE_INSTANCES: Final = (
    "SELECT b.id, i.id FROM instances i JOIN books b ON b.instance_id = i.id "
    "WHERE b.id IN :books ORDER BY i.id FOR NO KEY UPDATE OF i"
)

#: The instances' row locks, named or reached through items, in ascending id,
#: for `hold_instances`. Only the instances' rows are locked: the subquery's
#: `books` rows are read, not held.
_HOLD_INSTANCES: Final = (
    "SELECT id FROM instances WHERE id IN :instances "
    "OR id IN (SELECT instance_id FROM books WHERE id IN :books) ORDER BY id FOR NO KEY UPDATE"
)


# ── What a transaction runs once it commits ──────────────────────────────────
#
# A filesystem action that destroys something, such as unlinking a cover file,
# is one no rollback restores. Run before the commit, any raise between it and
# the commit leaves a row that survived naming a file that did not. So such an
# action is handed to `on_commit`, which runs it from SQLAlchemy's own
# `after_commit` session event, and the transaction ending any other way
# forgets it.
#
# **A write is the other way round and does not belong here.** `_store_cover`
# writes `book.cover_url` onto the pending row, so it runs inside the
# transaction. An entry cannot write a row either: it runs after the COMMIT and
# before the session expires every object, so an attribute set from it is
# discarded unflushed. That is why a merge's cover move stays explicit after its
# commit: a failed move ends in a row write.
#
# **Every entry runs, and a failing one is logged rather than raised.**
# Emptying a trash of five hundred books commits once and enqueues five hundred
# unlinks. Failing fast at the third would leave 497 files nothing will ever
# remove, and the request has already committed, so raising would answer 500
# for a change that happened. The residue of a logged failure is dead bytes.
#
# What it lets through: an entry enqueued inside a SAVEPOINT that is rolled
# back is kept for the outer commit. No caller enqueues inside one.

#: The key in `Session.info` holding one session's queue. Its presence also
#: records that the two listeners are registered, so they are added once.
_AFTER_COMMIT: Final = "after_commit_queue"


def on_commit(db: Session, fn: Callable[[], None]) -> None:
    """Run `fn` once the session's current transaction commits.

    Entries run in the order they were enqueued, and only on the commit of the
    outermost transaction: releasing a SAVEPOINT also fires `after_commit`, and
    running there would unlink a file before the commit that settles whether
    its row is gone. A rollback, or a close without a commit, forgets them.
    """
    # Begun here when nothing is in progress yet, because a rollback of a
    # transaction that never began ends nothing, so the entry would survive it
    # and run on whatever commit came next.
    if not db.in_transaction():
        db.begin()
    queue: list[Callable[[], None]] | None = db.info.get(_AFTER_COMMIT)
    if queue is None:
        queue = db.info[_AFTER_COMMIT] = []
        event.listen(db, "after_commit", _run_after_commit)
        event.listen(db, "after_transaction_end", _forget_after_commit)
    queue.append(fn)


def log_on_commit(db: Session, log: logging.Logger, message: str, name: str, /, **fields: object) -> None:
    """Write `message` at INFO as event `name` once the session's transaction commits.

    **On the commit and never before it**, so a lend that rolls back writes no
    `loan.created`. `fields` are read at the call, while the rows are fresh: read
    after the commit, an expired row would go back to the database from inside
    the commit's own listener. An entry queued inside a SAVEPOINT that is later
    rolled back is still written at the outer commit.
    """
    on_commit(db, lambda: log.info(message, extra=logs.event(name, **fields)))


def _action_name(fn: Callable[[], None]) -> str:
    """What a queued action is called, for a field. The message keeps its `repr`,
    whose arguments, an id or a cover path, say which entry failed."""
    # A `functools.partial` has no name of its own; the function it wraps does.
    return getattr(getattr(fn, "func", fn), "__qualname__", type(fn).__name__)


def _run_after_commit(db: Session) -> None:
    if db.in_nested_transaction():
        return
    queue: list[Callable[[], None]] = db.info[_AFTER_COMMIT]
    # A copy, so the loop never walks a list it is clearing. An entry that
    # enqueues another from here is forgotten as this transaction ends.
    pending = queue[:]
    queue.clear()
    for fn in pending:
        try:
            fn()
        except Exception:
            # `Exception` and not `BaseException`, so an interrupt still stops
            # the process. Removing the `try` makes the first failure skip
            # every entry after it.
            logger.exception(
                "An after commit action failed: %r",
                fn,
                extra=logs.event("after_commit.failed", action=_action_name(fn)),
            )


def _forget_after_commit(db: Session, transaction: SessionTransaction) -> None:
    # Only the outermost transaction: a SAVEPOINT ending says nothing about
    # whether the work enqueued before it will commit. On a commit
    # `_run_after_commit` has already emptied the queue, so this clears only
    # what a rollback left.
    if transaction.parent is None:
        db.info[_AFTER_COMMIT].clear()


# ── What a transaction runs unless it commits ────────────────────────────────
#
# The twin of `on_commit`, for an action that undoes a write the transaction
# made outside the database: a cover file written before its row commits goes
# again if the row never does. It shares `on_commit`'s outermost transaction
# rule, and every entry runs, logged rather than raised, because the request is
# already failing and a raise here would replace its error with this one.

#: The key in `Session.info` holding one session's rollback queue.
_UNLESS_COMMITTED: Final = "unless_committed_queue"


def on_rollback(db: Session, fn: Callable[[], None]) -> None:
    """Run `fn` once the session's current transaction ends without committing.

    Only the outermost transaction counts: a SAVEPOINT released or rolled back
    says nothing about whether the outer one commits. A rollback, or a close
    without a commit, runs the entries in the order they were enqueued; a
    commit forgets them.
    """
    # Begun here for `on_commit`'s reason: a transaction that never began ends
    # nothing, so the entry would wait for whatever transaction came next.
    if not db.in_transaction():
        db.begin()
    queue: list[Callable[[], None]] | None = db.info.get(_UNLESS_COMMITTED)
    if queue is None:
        queue = db.info[_UNLESS_COMMITTED] = []
        event.listen(db, "after_commit", _forget_unless_committed)
        event.listen(db, "after_transaction_end", _run_unless_committed)
    queue.append(fn)


def _forget_unless_committed(db: Session) -> None:
    # Releasing a SAVEPOINT fires `after_commit` too, and says nothing about
    # whether the outer transaction will.
    if not db.in_nested_transaction():
        db.info[_UNLESS_COMMITTED].clear()


def _run_unless_committed(db: Session, transaction: SessionTransaction) -> None:
    # On a commit `_forget_unless_committed` has already emptied the queue, so
    # what is left here is what a rollback or a close left.
    if transaction.parent is not None:
        return
    queue: list[Callable[[], None]] = db.info[_UNLESS_COMMITTED]
    pending = queue[:]
    queue.clear()
    for fn in pending:
        try:
            fn()
        except Exception:
            logger.exception(
                "A rollback action failed: %r",
                fn,
                extra=logs.event("after_rollback.failed", action=_action_name(fn)),
            )


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
