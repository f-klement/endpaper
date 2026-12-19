"""Passwords and tokens: hashing, the session, cover, station, patron and door counter
tokens, and the dependencies that resolve the signed in member.
"""

import hashlib
import hmac
import logging
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Final, cast

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import CursorResult, inspect, or_, update
from sqlalchemy.orm import Session

import logs
import settings_store
import staff_log
import tallies
from config import auth_mode, secret_key
from database import get_db
from enums import AuthMode, SettingKey, StationKind
from models import STAFF_FIELD_MAX, Station, User, is_switch_target
from refusals import refuses
from shelf import join_station, joined_station

logger = logging.getLogger("endpaper.auth")

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7  # 1 week

# ── The media cookie ──────────────────────────────────────────────────────────
#
# Covers are served by a route that applies `book_for_read`, because the static
# mount they used to be had no authorization at all and cover files are named by
# book id. That fix has one consequence: an `<img src>` cannot carry an
# `Authorization` header, so under `AUTH_MODE=local`, where identity lives in a
# token in localStorage, every cover request arrives anonymous and 401s. Under
# proxy auth it is fine, because identity arrives in a request header the proxy
# sets on every request. Local is the published image's default, so unfixed this
# ships a catalogue with no covers.
#
# So a token is also placed in a cookie. Not the same token: this one is minted
# with `scope: covers` and every route other than the cover route refuses it, so
# a cookie that escapes cannot be replayed as a bearer token against the API.
# Three further properties keep it from being a CSRF hole rather than a fix:
#
#   Path=/covers   The browser never sends it anywhere else. It cannot
#                  authenticate a write because it does not reach a write.
#   HttpOnly       Script cannot read it, so an XSS cannot exfiltrate the token
#                  from here (it is still in localStorage; this adds nothing).
#   SameSite=Lax   Not None. A cross-site <img> is a GET, and Lax withholds the
#                  cookie on cross-site subresource loads, so another site
#                  embedding /covers/1.jpg gets a 401 rather than a picture.
#
# The route it guards is a GET that changes nothing, which is the whole reason
# cookie auth is acceptable here and would not be acceptable on the API.
COVER_COOKIE_NAME = "endpaper_cover"
# Claimed by the cookie token and refused by every route but the cover one.
COVER_SCOPE = "covers"
COVER_COOKIE_PATH = "/covers"

# Deliberately shorter than the token's own week. This app has no revocation
# short of rotating SECRET_KEY, and the cookie is a second copy of the token
# living outside localStorage, so bounding how long that copy is useful costs
# one silent re-login a day and shortens the window a stolen cookie is worth
# anything. The token itself is unaffected: the app keeps working from
# localStorage, and only the covers go quiet until the next sign-in.
COVER_COOKIE_MAX_AGE_SECONDS = 60 * 60 * 24

# ── The station token ─────────────────────────────────────────────────────────
#
# A device joined as a scanning station (`stations.py`) holds a token minted
# with `scope: station` and a `station` claim naming its row. It acts as the
# member the admin enrolled it for, **on the handlers marked `station_route` and
# nowhere else**: `get_current_user` accepts it only when the matched endpoint
# carries the mark, so every route nobody marked refuses it by default, the
# same strict default the cover token has. A route is widened by a decorator at
# its own site, and `tests/routers/test_stations.py` pins the marked set, so a
# widening is a failing test rather than a silent one.
#
# The refusal is a 401, as the cover token's is, rather than a 403 that would
# be more exact: `get_current_user` is in every route's dependency tree, so a
# 403 raised there would be declared on every route in the schema.
STATION_SCOPE = "station"

# Longer than a session's week, because a station is a device at a shelf or a
# desk that nobody signs in at, and shorter than for ever, because a phone left
# in a drawer should stop being a credential on its own. What makes the length
# tolerable is that it is not the only end: the row is read on every request,
# so a revocation, a restore and a password reset on the member each end it at
# once.
STATION_TOKEN_DAYS = 30

# ── The Lectern's token ───────────────────────────────────────────────────────
#
# A Lectern, the catalogue terminal for visitors (ticket 825), is a `stations`
# row of kind `visitor` and holds a token minted with `scope: visitor` and a
# `visitor` claim naming that row. **It acts as nobody**: `sub` is the admin who
# joined it, because the claims check requires a subject, and nothing here ever
# resolves it to that admin. `get_current_user` asks for no scope and
# `_station_user` for `station`, so both refuse it by omission, and the one
# dependency that accepts it is `get_visit_caller`, on `/api/visit`.
VISITOR_SCOPE = "visitor"

# Three times a station's, because a public computer sits in a reading room
# where an admin rarely is, and renewing it is a station phone's chore (Q21 of
# ticket 825). What bounds the length is what the token reaches: the public
# catalogue's rows plus where they stand, on one revocable row.
LECTERN_PASS_DAYS = 90

# ── A door counter's token ────────────────────────────────────────────────────
#
# A gate counter posts its file to the visit import on a schedule (owner Q289),
# so it holds a credential of its own, never an admin's: a token minted with
# `scope: counter` that **acts as nobody**. `sub` is the admin who issued it,
# because the claims check requires a subject, and nothing resolves it. The
# setting `visit_counter` holds the SHA-256 of the one token in force, never the
# token, so issuing another or revoking ends it at once, and a restore ends it
# with every other token by the epoch. `get_current_user` asks for no scope, so
# every route refuses it by omission; `get_visit_importer`, on the import alone,
# is the one dependency that asks for it.
COUNTER_SCOPE = "counter"

# A year: a counter is set up once and rarely visited. Not for ever, so a
# device thrown out with the token in it stops on its own.
COUNTER_TOKEN_DAYS = 365

#: How often a joined device's `last_seen_at` is written at most. A station
#: scanning a shelf makes a request a second; a write per request would be a
#: write per scan, and the admin's list needs only to the minute. Half
#: `tallies.ONLINE_WITHIN`, so a working device is never read as offline.
SEEN_EVERY: Final = tallies.ONLINE_WITHIN / 2

# ── A patron's token ──────────────────────────────────────────────────────────
#
# A patron signed in (ticket 826) holds a token minted with `scope: patron`, a
# `sub` naming a `patron_accounts` row and a `patron_session` claim naming the
# `patron_sessions` row. **A `sub` here is never a `users.id`**, and nothing
# reads it as one: `get_current_user`, `_station_user` and `get_visit_caller`
# each ask for another scope and refuse it by omission. The one reader is
# `routers.patron.signed_in_patron`, through `patron_claims`, on the session
# routes under `/api/patron`. No `username` claim, for the Lectern token's
# reason: a token on a public screen is readable by anybody at it.
PATRON_SCOPE = "patron"
PATRON_SESSION_CLAIM = "patron_session"
#: The Lectern a session was opened at (826 phase 5), only on such a token.
PATRON_DEVICE_CLAIM = "device"

#: Where a Lectern's own token travels beside a patron's, on every request
#: under `/api/patron` from its screen. **A patron token bound to a Lectern is
#: refused without that Lectern's own live token** (`patron_access.live_session`),
#: and dies when the Lectern is revoked. Not more: the Lectern's token sits in
#: the same browser, so whoever copies both can use the pair elsewhere. A
#: header of its own rather than a second bearer, so neither token is ever read
#: as the other.
LECTERN_HEADER: Final = "X-Lectern-Token"

#: Which scope each kind of joined device's token carries. The claim naming its
#: row is spelled as the scope, so a token cannot name a row of the other kind
#: under the claim its own scope reads.
DEVICE_SCOPES: Final = {StationKind.STATION: STATION_SCOPE, StationKind.VISITOR: VISITOR_SCOPE}

_STATION_MARK = "__endpaper_station__"


def station_route[F: Callable[..., Any]](handler: F) -> F:
    """Mark a handler as one a station's token may call.

    Returns the handler itself rather than a wrapper, so FastAPI registers the
    function the mark is on and `get_current_user` reads it off the matched
    endpoint.
    """
    setattr(handler, _STATION_MARK, True)
    return handler


def is_station_route(endpoint: object) -> bool:
    """Whether `endpoint` carries the `station_route` mark."""
    return getattr(endpoint, _STATION_MARK, False) is True


def request_is_https(request: Request) -> bool:
    """Whether the browser's connection was secure, not ours to the proxy.

    A Secure cookie is silently dropped over plain HTTP, so a LAN deployment
    without a certificate would lose its covers with nothing to explain why.
    The forwarded header is what carries the browser's side of it.

    **Stations are refused on plain HTTP on the strength of this**, and what it
    can and cannot tell is the bound of that refusal. A client can send the
    forwarded header itself, so this does not stop somebody determined to put
    their own token on the wire in the clear. It does stop the honest case, the
    app's own pages on a plain HTTP address, which is the one that leaks a
    bearer token to everybody on the network.
    """
    # A chain of proxies sends a comma list with the browser's side first, and
    # some send it upper case; a bare equality refused every enrolment behind them.
    forwarded = request.headers.get("x-forwarded-proto", "").split(",", 1)[0]
    return request.url.scheme == "https" or forwarded.strip().lower() == "https"


# bcrypt hashes at most the first 72 bytes of a password and ignores the rest.
# The C implementation truncates silently; the Python binding raises instead, so
# truncation is done here to keep the behaviour of previously stored hashes.
BCRYPT_MAX_BYTES = 72

# auto_error=False so a missing token is not an automatic 401: in proxy mode
# there is no token at all, and the caller is identified by a header instead.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)


def _password_bytes(password: str) -> bytes:
    return password.encode("utf-8")[:BCRYPT_MAX_BYTES]


def hash_password(password: str) -> str:
    return bcrypt.hashpw(_password_bytes(password), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(_password_bytes(plain), hashed.encode("utf-8"))
    except ValueError:
        # Malformed hash in the database: treat as a failed login, not a 500.
        return False


def create_cover_token(db: Session, user_id: int, username: str) -> str:
    """A token that can fetch covers and do nothing else.

    Deliberately not the access token. The cookie is the one place identity
    leaves the Authorization header, and a copy of the full token there means
    anything that can read a cookie can act as the account. Scoping it means
    the worst case is somebody else seeing the cover images.
    """
    return _encode(db, user_id, username, scope=COVER_SCOPE)


def create_access_token(db: Session, user_id: int, username: str) -> str:
    """Mint a signed token for `user_id`.

    Takes the session rather than defaulting the epoch, so a new call site
    cannot quietly issue a token that survives a restore.
    """
    return _encode(db, user_id, username, scope=None)


def create_station_token(db: Session, station: Station, username: str) -> str:
    """Mint the token a joined station holds, for the member it acts as.

    Takes the row rather than its id, so the claim names a station that exists,
    and ends when the row's pass does.
    """
    return _encode_device(db, station, username)


def create_lectern_token(db: Session, station: Station) -> str:
    """Mint the token a joined Lectern holds. It names no account.

    **No `username` claim**: the token sits in a public computer's storage,
    where anybody with the browser's tools can read its payload, and the
    admin who joined it is nothing a visitor needs to learn.
    """
    return _encode_device(db, station, None)


def create_patron_token(
    db: Session, account_id: int, session_id: int, ends_at: datetime, device_id: int | None = None
) -> str:
    """Mint a signed in patron's token. `ends_at` is the session's cap, naive UTC.

    The row decides whether the token still works; the expiry only stops a
    token outliving the cap if the row's check were ever skipped. `device_id`
    is the Lectern the session was opened at, None from home.
    """
    claims: dict[str, object] = {PATRON_SESSION_CLAIM: session_id}
    if device_id is not None:
        claims[PATRON_DEVICE_CLAIM] = device_id
    return _encode(db, account_id, None, scope=PATRON_SCOPE, ends_at=ends_at, claims=claims)


@dataclass(frozen=True)
class PatronClaims:
    """What a genuine patron token names: its account, its session, and its Lectern if any."""

    account_id: int
    session_id: int
    device_id: int | None


def patron_claims(token: str, db: Session) -> PatronClaims | None:
    """What a genuine patron token names, or None.

    Genuine means signed, of `scope: patron`, and minted since the last
    restore, so a restore ends every patron session as it ends every other.
    """
    payload = _token_claims(token, db, PATRON_SCOPE)
    if payload is None:
        return None
    session_id = payload.get(PATRON_SESSION_CLAIM)
    device_id = payload.get(PATRON_DEVICE_CLAIM)
    # `isascii()` beside `isdigit()`, or a superscript digit passes the check
    # and `int()` raises on it (`TestAnAlphanumericPredicateIsAlwaysNarrowedToAscii`).
    sub = str(payload["sub"])
    if not isinstance(session_id, int) or not (sub.isascii() and sub.isdigit()):
        return None
    return PatronClaims(int(sub), session_id, device_id if isinstance(device_id, int) else None)


def _encode_device(db: Session, station: Station, username: str | None) -> str:
    # Without it a pending row would fall back to a session's week rather than
    # fail, minting a token for a code nobody redeemed.
    if station.expires_at is None:
        raise ValueError("A device that has not joined has no pass to mint a token for.")
    scope = DEVICE_SCOPES[StationKind(station.kind)]
    return _encode(
        db, station.user_id, username, scope=scope, ends_at=station.expires_at, claims={scope: station.id}
    )


def _encode(
    db: Session,
    user_id: int,
    username: str | None,
    *,
    scope: str | None,
    lifetime: timedelta = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
    ends_at: datetime | None = None,
    claims: Mapping[str, object] | None = None,
) -> str:
    """A signed token. `ends_at`, naive UTC as the columns store it, wins over
    `lifetime`, so a device's token ends exactly when its row's pass does.
    `claims` adds a scope's own, such as the row a device token names."""
    issued = datetime.now(UTC)
    expire = ends_at.replace(tzinfo=UTC) if ends_at is not None else issued + lifetime
    payload: dict[str, object] = {
        "sub": str(user_id),
        "exp": expire,
        # When this token was minted. `epoch` beside it ends every session in the
        # library at once and is what a restore bumps; this is what lets
        # `users.sessions_valid_from` end the sessions on **one** account, which
        # is what a password reset needs and what a restore does not. A token
        # issued before that column existed carries no `iat` and is refused only
        # once the column is set.
        #
        # **A float, not the datetime PyJWT would round to whole seconds.**
        # RFC 7519 allows a non integer NumericDate, and the resolution is load
        # bearing: at one second, a member signing in immediately after their own
        # reset gets an `iat` that floors to **before** the cutoff, so the
        # password they had just set would be refused a session. Measured on this
        # tree before the change.
        "iat": issued.timestamp(),
        "epoch": settings_store.token_epoch(db),
    }
    if username is not None:
        payload["username"] = username
    if scope is not None:
        payload["scope"] = scope
    payload.update(claims or {})
    return jwt.encode(payload, secret_key(), algorithm=ALGORITHM)


def set_cover_cookie(response: Response, token: str, *, secure: bool) -> None:
    """Attach the media cookie to a successful sign-in.

    `secure` is decided by the caller from the request scheme rather than
    hardcoded: a LAN deployment over plain HTTP would silently drop a Secure
    cookie, and covers would stay broken with nothing to show why.
    """
    response.set_cookie(
        COVER_COOKIE_NAME,
        token,
        max_age=COVER_COOKIE_MAX_AGE_SECONDS,
        path=COVER_COOKIE_PATH,
        httponly=True,
        secure=secure,
        samesite="lax",
    )


def clear_cover_cookie(response: Response) -> None:
    response.delete_cookie(COVER_COOKIE_NAME, path=COVER_COOKIE_PATH)


def _token_claims(token: str, db: Session, scope: str | None) -> dict[str, Any] | None:
    """The token's claims if it is genuine, carries a subject, carries `scope`
    and was minted since the last restore; otherwise None. Whether that
    subject is an account here is for the caller to look up."""
    try:
        payload: dict[str, Any] = jwt.decode(token, secret_key(), algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        return None
    if payload.get("sub") is None:
        return None
    if payload.get("scope") != scope:
        return None
    # A token from before the last restore names an id in a user table that no
    # longer exists. See settings_store.bump_token_epoch.
    if payload.get("epoch") != settings_store.token_epoch(db):
        return None
    return payload


def _user_from_token(token: str, db: Session, *, scope: str | None = None) -> User | None:
    """The account a token names, or None if it does not name one usable here.

    `scope` defaults to None, which means a full access token: a scoped token
    is refused everywhere its scope is not asked for. Defaulting the other way
    would make every new call site accept the cover cookie by omission.
    """
    payload = _token_claims(token, db, scope)
    if payload is None:
        return None
    return _live_user(db, payload)


def _live_user(db: Session, payload: dict[str, Any]) -> User | None:
    """The account genuine claims name, if a token this old may still act as it."""
    user = db.get(User, int(payload["sub"]))
    if user is None:
        return None
    # Imported here rather than at module scope, for the reason
    # `user_from_proxy_headers` is: `accounts` imports this module for the
    # password hashing, so a top level import would be circular.
    #
    # **Here rather than in the two `get_current_user` functions**, because every
    # token this app accepts is decoded through this one helper and a check
    # placed in the callers is a check the next caller does not have. That is the
    # difference this file already records between the epoch reaching the cover
    # route and not the API one.
    from accounts import session_is_live

    issued_at = payload.get("iat")
    if not session_is_live(db, user, issued_at if isinstance(issued_at, int | float) else None):
        return None
    return user


def _station_user(request: Request, token: str, db: Session) -> User | None:
    """The member a station's token acts as, on a route it may call; else None.

    The route is asked first, so a station token anywhere else is refused
    before the database is read. Then the row: a station revoked, never
    enrolled, or enrolled for somebody else than the token names is no
    station. The member last, through the same liveness rule a session meets,
    so a password reset on the member ends their stations too.

    On success the request's Session is marked with the station's id
    (`shelf.join_station`), which is what narrows every Shelf the request
    builds and what `enrolled_station` reads.
    """
    if not is_station_route(request.scope.get("endpoint")):
        return None
    payload = _token_claims(token, db, STATION_SCOPE)
    if payload is None:
        return None
    station = _live_device(db, payload, StationKind.STATION)
    if station is None:
        return None
    user = _live_user(db, payload)
    if user is not None:
        join_station(db, station.id)
        _mark_seen(db, station)
    return user


def _live_device(db: Session, payload: dict[str, Any], kind: StationKind) -> Station | None:
    """The joined row of `kind` genuine claims of that kind name, or None.

    Enrolled, unrevoked, of the token's own kind, its pass not yet ended, and
    joined for the subject the claims name. **The pass is read off the row**, so
    a lapse ends the device on the request it happens rather than when the
    token's own `exp` says.
    """
    row_id = payload.get(DEVICE_SCOPES[kind])
    if not isinstance(row_id, int):
        return None
    station = db.get(Station, row_id)
    if station is None or not _is_live(station, kind):
        return None
    return station if str(station.user_id) == payload["sub"] else None


def _mark_seen(db: Session, station: Station) -> None:
    """Write when `station` was seen, at most once per `SEEN_EVERY`.

    Skipped without a statement while the row's own stamp is fresh, so a burst
    of scans costs one write a minute. **The UPDATE repeats the test**, so two
    requests racing past the read write once between them rather than twice.
    Committed at once: the request may end in a rollback, and the device was
    seen whatever the request then did.
    """
    from accounts import now  # circular at module scope, as in `_live_user`

    current = now()
    seen = station.last_seen_at
    if seen is not None and current - seen < SEEN_EVERY:
        return
    # Read before the commit expires the row, so counting reloads nothing.
    station_id, since, daily = station.id, seen or station.enrolled_at, station.kind == StationKind.VISITOR
    stamped = cast(
        CursorResult[Any],
        db.execute(
            update(Station)
            .where(
                Station.id == station_id,
                or_(Station.last_seen_at.is_(None), Station.last_seen_at <= current - SEEN_EVERY),
            )
            .values(last_seen_at=current)
            .execution_options(synchronize_session=False)
        ),
    )
    db.commit()
    # Only the request whose stamp landed counts the gap, so a race counts it
    # once. A Lectern acts as nobody, so its time online keeps the day; a
    # member's station keeps the month alone (owner, Q361).
    if stamped.rowcount == 1 and since is not None:
        tallies.counted(db, lambda: tallies.count_seen(db, station_id, since, current, daily=daily))


def _is_live(station: Station, kind: StationKind) -> bool:
    from accounts import now  # circular at module scope, as in `_live_user`

    return (
        station.kind == kind
        and station.enrolled_at is not None
        and station.revoked_at is None
        and station.expires_at is not None
        and station.expires_at > now()
    )


def _switch_session(token: str | None, db: Session, *, scope: str | None = None) -> User | None:
    """The test account a switch token names, or None if it names anything else.

    Only consulted under proxy auth, where the upstream owns identity and the
    one session this app issues itself is an admin switching into a test
    account. So the token is refused unless the account it names is still a
    switch target, which a directory-backed account never is: the acceptance is
    narrow by construction rather than by a claim somebody has to remember to
    set, and it narrows further the moment the flag comes off the row.

    That matters beyond tidiness. Accepting *any* valid token over the header
    would also revive tokens minted before a deployment moved to proxy auth,
    and those name real members with real libraries.

    A token that is expired, forged or no longer a switch target returns None,
    and the caller falls back to the header. Failing closed instead would
    strand whoever holds a stale one behind an error page, with no control on
    screen to clear it, and gains nothing: the header is the identity the
    deployment already authenticated.
    """
    if token is None:
        return None
    user = _user_from_token(token, db, scope=scope)
    return user if is_switch_target(user) else None


def _cover_user_behind_a_proxy(request: Request, token: str | None, db: Session) -> User | None:
    """The cover route's identity under proxy auth: a switch session, else the proxy's header."""
    from auth_backends import user_from_proxy_headers

    # A switch session wins over the header here too, and the cookie is the
    # half that matters: an <img> sends no Authorization header, so without
    # it a switched admin sees the test account's library with a hole where
    # every cover it may see and the proxy identity may not used to be.
    switched = _switch_session(token, db)
    if switched is None:
        switched = _switch_session(request.cookies.get(COVER_COOKIE_NAME), db, scope=COVER_SCOPE)
    if switched is not None:
        return switched
    return user_from_proxy_headers(db, request)


@refuses(401)
def get_current_user_for_cover(
    request: Request,
    token: Annotated[str | None, Depends(oauth2_scheme)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    """Identity for the cover route, and for nothing else.

    Same rules as `get_current_user`, plus the cookie fallback described at
    `COVER_COOKIE_NAME`. Kept as a separate dependency rather than folded into
    `get_current_user` on purpose: accepting a cookie on every route is how a
    GET-only convenience becomes CSRF on the write endpoints.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    # Outside proxy mode, the header still wins where there is one, so a
    # fetch() for a cover behaves identically to every other call. Each source
    # is checked against the scope it is supposed to carry: a full token from
    # the header, a covers-scoped one from the cookie, and neither accepted in
    # the other's place.
    if auth_mode() is AuthMode.PROXY:
        user = _cover_user_behind_a_proxy(request, token, db)
    elif token is not None:
        user = _user_from_token(token, db)
    else:
        cookie = request.cookies.get(COVER_COOKIE_NAME)
        user = _user_from_token(cookie, db, scope=COVER_SCOPE) if cookie else None
    if user is None:
        raise credentials_exception
    _bind_member(user)
    return user


def _credentials_refused() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


@refuses(401)
def get_current_user(
    request: Request,
    token: Annotated[str | None, Depends(oauth2_scheme)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    user = _current_user(request, token, db)
    if user is None:
        raise _credentials_refused()
    _bind_member(user)
    return user


def _bind_member(user: User) -> None:
    """Name `user` on the request's records, read off its identity key rather than `user.id`.

    A station's seen mark commits, which expires `user`, so reading the attribute
    would cost the request a SELECT its route never asked for; the Lectern listing's
    statement count pins that. A user not yet flushed has no identity key.
    """
    identity = inspect(user).identity
    logs.bind_member(user.id if identity is None else identity[0])


@dataclass(frozen=True)
class VisitCaller:
    """Who is reading the catalogue in the building, as far as `/api/visit` needs to know."""

    #: The Lectern asking, or None for a member's session or a station.
    lectern: Station | None
    #: What the visit limit counts under: the device row, or the member. Never
    #: the address, which every terminal behind one building's NAT shares.
    key: str


@refuses(401)
def get_visit_caller(
    request: Request,
    token: Annotated[str | None, Depends(oauth2_scheme)],
    db: Annotated[Session, Depends(get_db)],
) -> VisitCaller:
    """A joined Lectern, or whoever `get_current_user` accepts on this route.

    **The one dependency that accepts a Lectern's token**, and it is on the
    visit router alone (`routers/visit.py`), so the token reaches nothing else.
    Refused under proxy auth, as a station's is: the upstream owns identity.
    """
    lectern = live_lectern(token, db)
    if lectern is not None:
        return VisitCaller(lectern=lectern, key=f"lectern:{lectern.id}")
    user = _current_user(request, token, db)
    if user is None:
        raise _credentials_refused()
    _bind_member(user)
    station = joined_station(db)
    return VisitCaller(lectern=None, key=f"station:{station}" if station is not None else f"member:{user.id}")


def live_lectern(token: str | None, db: Session) -> Station | None:
    """The joined, live Lectern a genuine Lectern token names, or None; marks it seen.

    Read for `/api/visit` and, beside a patron's token, under `/api/patron`
    (`LECTERN_HEADER`). None under proxy auth, as a station's is.
    """
    if token is None or auth_mode() is AuthMode.PROXY:
        return None
    payload = _token_claims(token, db, VISITOR_SCOPE)
    lectern = _live_device(db, payload, StationKind.VISITOR) if payload is not None else None
    if lectern is not None:
        _mark_seen(db, lectern)
    return lectern


@dataclass(frozen=True)
class CounterToken:
    """The door counter's token in force, as the admin's screen shows it: never the token."""

    issued_at: datetime
    ends_at: datetime
    #: The admin who issued it; the id alone, as every log line names one.
    issued_by_user_id: int


def issue_counter_token(db: Session, admin_id: int) -> tuple[str, CounterToken]:
    """Mint a door counter's token and make it the one in force, ending any before it.

    **The token exists in this return value and nowhere else**: the setting
    keeps its digest. Commits, as every settings write does.
    """
    issued = datetime.now(UTC).replace(tzinfo=None)
    held = CounterToken(issued, issued + timedelta(days=COUNTER_TOKEN_DAYS), admin_id)
    token = _encode(db, admin_id, None, scope=COUNTER_SCOPE, ends_at=held.ends_at)
    settings_store.set_json(
        db,
        SettingKey.VISIT_COUNTER,
        {
            "digest": _counter_digest(token),
            "issued_at": held.issued_at.isoformat(),
            "ends_at": held.ends_at.isoformat(),
            "issued_by_user_id": admin_id,
            # A restore bumps the epoch, which ends the token; kept so the
            # admin's screen stops reporting it as issued from then on.
            "epoch": settings_store.token_epoch(db),
        },
    )
    logger.info(
        "Admin id %d issued a door counter's token",
        admin_id,
        extra=logs.event("counter.issued", admin_id=admin_id),
    )
    return token, held


def counter_token(db: Session) -> CounterToken | None:
    """The door counter's token in force, or None where none was issued, it was
    revoked, it ran out or a restore ended it. **Every post it makes is refused
    in each of those**, so the admin's screen must not show it as issued."""
    held = settings_store.get_json(db, SettingKey.VISIT_COUNTER)
    try:
        counter = CounterToken(
            datetime.fromisoformat(held["issued_at"]),
            datetime.fromisoformat(held["ends_at"]),
            int(held["issued_by_user_id"]),
        )
    except KeyError, TypeError, ValueError:
        return None
    return counter if _counter_alive(counter, held.get("epoch"), db) else None


def _counter_alive(counter: CounterToken, epoch: object, db: Session) -> bool:
    """Whether a counter token issued is unexpired and was issued since the last restore."""
    now = datetime.now(UTC).replace(tzinfo=None)
    return counter.ends_at > now and epoch == settings_store.token_epoch(db)


def revoke_counter_token(db: Session, admin_id: int) -> None:
    """End the door counter's token at once. None in force is no change. Commits."""
    settings_store.set_value(db, SettingKey.VISIT_COUNTER, None)
    logger.info(
        "Admin id %d revoked the door counter's token",
        admin_id,
        extra=logs.event("counter.revoked", admin_id=admin_id),
    )


def _counter_digest(token: str) -> str:
    """What the setting keeps of a counter's token. SHA-256 rather than bcrypt,
    as `stations.secret_digest`: the token is long and random, so nothing is
    left for a slow hash to slow down."""
    return hashlib.sha256(token.encode()).hexdigest()


def _is_the_counter(token: str | None, db: Session) -> bool:
    """Whether `token` is the door counter's token in force: genuine, of its
    scope, unexpired, minted since the last restore, and the one whose digest
    the setting holds. Refused under proxy auth, as a Lectern's is."""
    if token is None or auth_mode() is AuthMode.PROXY:
        return False
    held = settings_store.get_json(db, SettingKey.VISIT_COUNTER).get("digest")
    if not isinstance(held, str) or not hmac.compare_digest(held, _counter_digest(token)):
        return False
    return _token_claims(token, db, COUNTER_SCOPE) is not None


@refuses(401, 403)
def get_visit_importer(
    request: Request,
    token: Annotated[str | None, Depends(oauth2_scheme)],
    db: Annotated[Session, Depends(get_db)],
) -> int | None:
    """The admin posting a visit file, by id, or None for the door counter.

    **The one dependency that accepts a counter's token**, and it is on the
    visit import alone (`routers.statistics.counter_router`). Anybody else is
    `require_admin`'s: 401 without a session, 403 for a member.
    """
    if _is_the_counter(token, db):
        return None
    return require_admin(get_current_user(request, token, db)).id


def _current_user(request: Request, token: str | None, db: Session) -> User | None:
    """The account this request acts as, or None. `get_current_user`'s rules."""
    if auth_mode() is AuthMode.PROXY:
        # Imported here rather than at module scope: auth_backends imports this
        # module for verify_password, so a top-level import would be circular.
        from auth_backends import user_from_proxy_headers

        # An admin who exchanged a password for a session on a test account is
        # that account until the token is discarded, header or no header. That
        # is the whole of "switch back": drop the token and the proxy names the
        # admin again on the very next request.
        switched = _switch_session(token, db)
        if switched is not None:
            return switched
        return user_from_proxy_headers(db, request)

    if token is None:
        return None

    # Through the one helper rather than decoding again here. This route used
    # to carry its own copy of the same checks, which meant the epoch check
    # landed on the cover route and not on this one: the difference between a
    # restore ending every session and ending none of them.
    #
    # A station's token is asked for only once a full one has been refused, and
    # only outside proxy auth: under a proxy the upstream owns identity, so the
    # proxy branch above never reaches here, and `stations.py` refuses to enrol.
    return _user_from_token(token, db) or _station_user(request, token, db)


def enrolled_station(
    db: Annotated[Session, Depends(get_db)], _caller: Annotated[User, Depends(get_current_user)]
) -> int | None:
    """The id of the station this request came from, or None for a session.

    Takes `get_current_user` so FastAPI resolves it first: that is the one
    writer of the mark read here, and the order is what makes reading it safe.
    """
    return joined_station(db)


@refuses(403)
def require_admin(current_user: Annotated[User, Depends(get_current_user)]) -> User:
    if not current_user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    return current_user


def settings_admin(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(require_admin)],
) -> Iterator[User]:
    """`require_admin` for a route that writes a setting, which the staff action
    log then keeps (Q406, `staff_log.settings_route`).

    **Taken as `SettingsAdmin`, function scoped**, so the entry is written and
    committed before the response leaves: a request scoped exit would run after
    it, and a failed commit there would meet a client already told 200.
    `tests/test_auth.py::TestEverySettingsRouteIsLogged` refuses a route that
    writes a setting without it.

    A setting here is a library wide rule: the settings store, the credential
    key and the catalogue and OPDS server logins it seals, and the loan and
    fee terms. Patron categories, collections, custom field definitions,
    vocabularies and an OPDS server itself stay out: they are catalogue and
    membership configuration, the things a rule names rather than a rule, so a
    change to them is not logged.
    """
    route = f"{request.method} {request.url.path}"[:STAFF_FIELD_MAX]
    with staff_log.settings_route(db, admin.id, route):
        yield admin


SettingsAdmin = Annotated[User, Depends(settings_admin, scope="function")]
