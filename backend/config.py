"""Runtime configuration, resolved from the environment.

Every setting is read through a function rather than a module-level constant so
that tests can monkeypatch the environment and see the change, and so that a
change like closing registration takes effect without a restart. The exception
is DATA_DIR, which is resolved once at import because the directory has to
exist before the app starts serving from it.
"""

import logging
import os
import ssl
from pathlib import Path
from typing import Final

from ldap3 import Server

from enums import AppEnv, AuthMode, ImageExtension, LogFormat, SettingKey

# Where the SQLite database and uploaded images live. In the container this is
# the bind-mounted volume at /app/data; locally it defaults to ./data so the
# backend can be run and tested without a container.
DATA_DIR = Path(os.getenv("DATA_DIR", "/app/data" if Path("/app").is_dir() else "./data")).resolve()

COVERS_DIR = DATA_DIR / "covers"

# The compiled web client, which `main` serves to anyone at `/`. Here rather
# than in `main` so `validate_backup_dir` refuses the folder that is served.
STATIC_DIR = Path(__file__).parent / "static"

# Image formats accepted for book covers and the login background; why SVG
# is absent is on `ImageExtension`. Plain strings rather than members, so a
# caller formatting one gets its value whatever it reaches for.
ALLOWED_IMAGE_EXTENSIONS = frozenset(extension.value for extension in ImageExtension)

# Uploads are read fully into memory before being written, so this cap is also
# what stops a large request exhausting the container's memory.
MAX_UPLOAD_BYTES = 5 * 1024 * 1024

# A welcome screen image's token: 16 lowercase hex digits, random, and the name
# of its file. Here because the file's name (`cover_store`) and the request
# that names it (`schemas.welcome`) are two layers that must agree.
WELCOME_NAME_PATTERN = r"^[0-9a-f]{16}$"

# The placeholder shipped in .env.example and docker-compose.yml. Booting with
# it in production means every session token is forgeable by anyone who has
# read the repository.
_PLACEHOLDER_SECRETS = frozenset(
    {
        "dev-secret-change-in-production",
        "change-this-in-production",
        "replace-with-at-least-32-random-characters",
        "REPLACE_WITH_A_LONG_RANDOM_STRING",
    }
)

# HS256 keys shorter than the hash output add no security beyond their length.
MIN_SECRET_KEY_LENGTH = 32


def app_env() -> AppEnv:
    """Deployment posture. Anything that is not exactly "dev" is treated as
    production, so a typo fails safe rather than silently relaxing the checks."""
    return AppEnv.DEV if os.getenv("APP_ENV", "").strip().lower() == "dev" else AppEnv.PROD


def log_format() -> LogFormat:
    """How the log is rendered. Empty means JSON, or text under `APP_ENV=dev`, so the
    image logs JSON with nothing set and a checkout reads text. Any other value means
    JSON: a typo falls toward the rendering a collector can parse."""
    raw = os.getenv("LOG_FORMAT", "").strip().lower()
    if raw == "":
        return LogFormat.TEXT if app_env() is AppEnv.DEV else LogFormat.JSON
    return LogFormat.TEXT if raw == LogFormat.TEXT else LogFormat.JSON


def log_level() -> int:
    """The lowest level logged, by its standard name. An unknown name means INFO."""
    level = logging.getLevelNamesMapping().get(os.getenv("LOG_LEVEL", "INFO").strip().upper())
    return logging.INFO if level is None else level


def database_url() -> str:
    """SQLAlchemy URL. Defaults to a SQLite file inside DATA_DIR."""
    return os.getenv("DATABASE_URL", f"sqlite:///{DATA_DIR / 'library.db'}")


def database_ssl_mode() -> str:
    """How hard this deployment insists on TLS to a Postgres server, or empty.

    **Empty means the environment said nothing**, which is `env_override`'s
    convention and is here for the same reason: what the names mean, and which
    one applies when nobody chose, is one fact and it lives beside the table in
    `database.py`. A default spelled here as well would be that fact in two
    files, free to drift.

    Nothing reads this on a SQLite URL, which opens no socket at all.
    `database.py` **refuses** a value set beside one rather than ignoring it: a
    TLS setting that the connection cannot honour is the shape of a deployment
    that believes it is encrypted.
    """
    return os.getenv("DATABASE_SSL_MODE", "").strip().lower()


def database_ssl_root_cert() -> str:
    """Path to the CA bundle `verify-ca` and `verify-full` check against.

    Empty means the image's own trust store, which is Alpine's
    `ca-certificates`: right for a managed server holding a publicly issued
    certificate, and useless for the self hosted case, where the CA is the
    operator's own and has to be mounted into the container before anything in
    it can read the file.

    **Supplying it replaces the default store rather than adding to it**, which
    is what libpq's `sslrootcert` does too. A private CA here means a public one
    no longer verifies, and that is the correct trade for a server whose
    certificate you issued yourself.
    """
    return os.getenv("DATABASE_SSL_ROOT_CERT", "").strip()


def secret_key() -> str:
    """HMAC key for signing JWTs."""
    return os.getenv("SECRET_KEY", "dev-secret-change-in-production")


def registration_enabled() -> bool:
    """Whether /auth/register accepts new signups."""
    return os.getenv("ALLOW_REGISTRATION", "true").strip().lower() != "false"


def overdue_ticker_enabled() -> bool:
    """Whether the in-process hourly overdue digest runs.

    On by default, because the feature is worthless if it only fires when
    somebody presses a button. Set `ENABLE_OVERDUE_TICKER=false` to run it from
    an external cron against `POST /api/loans/overdue/notify` instead, which is
    also what a deployment with more than one web process has to do: the ticker
    assumes exactly one, and the Dockerfile's single uvicorn is what makes that
    true. See `notifications.ticker`.

    **It carries the loan history prune and the patron access purge too**, so
    `false` also stops returned loans, spent patron codes, ended patron
    sessions and quiet failure counts being deleted on a schedule: a deployment
    that turns it off calls `POST /api/loans/circulation/prune`, which runs
    both, from the same cron, or keeps them all.

    The test suite sets it false. A background task that wakes on a timer in a
    suite that manipulates the clock is a source of failures that depend on how
    long the run took.
    """
    return os.getenv("ENABLE_OVERDUE_TICKER", "true").strip().lower() != "false"


def readwise_ticker_enabled() -> bool:
    """Whether the in-process daily Readwise pull runs.

    On by default, for `overdue_ticker_enabled`'s reason: a pull that happens
    only when somebody presses a button is not a sync. Set
    `ENABLE_READWISE_TICKER=false` to turn it off; each member can still pull
    from their account page. The test suite sets it false. See
    `readwise.ticker`.
    """
    return os.getenv("ENABLE_READWISE_TICKER", "true").strip().lower() != "false"


def typed_catalogues_allowed() -> bool:
    """Whether an admin may add a catalogue this build does not ship (`ALLOW_TYPED_CATALOGUES`).

    **Off by default everywhere**, because a typed catalogue is the one source whose
    address is not in the build: it goes out through `fetch.Door.TYPED`, which bounds it
    by address class and port, and what a public host does with the request is outside
    any bound this process holds (`docs/security.md`). Off, the typed routes answer 404
    and `added.with_added` adds nothing, while the rows stay in the table, so turning it
    on again restores them. Only `true` turns it on.
    """
    return os.getenv("ALLOW_TYPED_CATALOGUES", "false").strip().lower() == "true"


def serve_frontend() -> bool:
    """Whether the compiled SPA is mounted at `/`.

    On by default, because an ordinary deployment is one container serving the
    API and the bundle from one origin. `SERVE_FRONTEND=false` is for a host
    with no reader: a relay stores sealed envelopes and has no members, no
    library and nobody to show a page to, so the shell, the asset routes, the
    SPA fallback and the cache policy that goes with them are attack surface
    with no user.

    With it false an unmatched path is a plain 404 rather than the shell. That
    is correct, not a regression: the fallback exists so a client route
    survives a refresh, and a headless instance has no client routes.

    One image, one flag. The frontend files stay on disk unused.
    """
    return os.getenv("SERVE_FRONTEND", "true").strip().lower() != "false"


def cors_origins() -> list[str]:
    """Browser origins allowed to make credentialed calls.

    Empty by default, which is correct for the normal deployment: FastAPI
    serves the API and the compiled frontend from the same origin, so no
    cross-origin request happens at all. Set CORS_ORIGINS (comma-separated)
    only when the frontend is genuinely served from somewhere else.
    """
    raw = os.getenv("CORS_ORIGINS", "").strip()
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def validate_secret_key() -> None:
    """Fail startup rather than run production with a guessable signing key.

    Called from init_db(). Raising here stops the container, which is loud and
    fixable; the alternative is an app that looks healthy while every token it
    issues can be forged.
    """
    if app_env() is AppEnv.DEV:
        return

    key = secret_key()
    if key in _PLACEHOLDER_SECRETS:
        raise RuntimeError(
            "SECRET_KEY is still the example placeholder. Generate one with "
            "`python -c 'import secrets; print(secrets.token_urlsafe(48))'` and set it, "
            "or set APP_ENV=dev for local work."
        )
    if len(key.encode("utf-8")) < MIN_SECRET_KEY_LENGTH:
        raise RuntimeError(
            f"SECRET_KEY must be at least {MIN_SECRET_KEY_LENGTH} bytes; "
            f"got {len(key.encode('utf-8'))}. Set APP_ENV=dev for local work."
        )


# ── Authentication ────────────────────────────────────────────────────────────


def auth_mode() -> AuthMode:
    """Which backend authenticates members.

    An unrecognised value is a configuration mistake, and falling back to
    `local` would quietly hand out local signups on a deployment meant to be
    directory-only. So it fails loudly instead.
    """
    raw = os.getenv("AUTH_MODE", AuthMode.LOCAL.value).strip().lower()
    try:
        return AuthMode(raw)
    except ValueError:
        raise RuntimeError(
            f"AUTH_MODE={raw!r} is not one of: {', '.join(mode.value for mode in AuthMode)}"
        ) from None


def ldap_url() -> str:
    return os.getenv("LDAP_URL", "").strip()


def ldap_bind_dn() -> str:
    """Service account used to search the directory. Empty means anonymous."""
    return os.getenv("LDAP_BIND_DN", "").strip()


def ldap_bind_password() -> str:
    return os.getenv("LDAP_BIND_PASSWORD", "")


def ldap_user_base_dn() -> str:
    return os.getenv("LDAP_USER_BASE_DN", "").strip()


def ldap_user_filter() -> str:
    """Search filter for one member. `{username}` is substituted.

    The default matches the common case. Note the app escapes the username
    before substitution, so a filter is not an injection point.
    """
    return os.getenv("LDAP_USER_FILTER", "(&(objectClass=person)(uid={username}))").strip()


def ldap_username_attribute() -> str:
    return os.getenv("LDAP_USERNAME_ATTRIBUTE", "uid").strip()


def ldap_admin_group() -> str:
    """DN or name of the group whose members are admins here. Empty disables."""
    return os.getenv("LDAP_ADMIN_GROUP", "").strip()


def ldap_email_attribute() -> str:
    """Attribute carrying a member's address. Empty means the directory has none.

    **Empty by default, and the default is the load-bearing part.** It is the
    same shape as `LDAP_ADMIN_GROUP`: unset, the directory has no opinion about
    addresses, so the app does not ask for one, does not overwrite one and lets
    the member keep their own. Set (`mail` in most directories), the directory
    owns the value and re-applies it on every sign in, which is the rule
    `upsert_directory_user` already runs for admin status.

    Defaulting this to `mail` instead would add an attribute to every search
    this app makes and silently start overwriting locally typed addresses on an
    upgrade nobody configured.
    """
    return os.getenv("LDAP_EMAIL_ATTRIBUTE", "").strip()


def ldap_start_tls() -> bool:
    return os.getenv("LDAP_START_TLS", "false").strip().lower() == "true"


def ldap_ca_file() -> str:
    """Path to the CA bundle a directory's certificate is checked against, or empty.

    Empty means the image's own trust store, which holds the public authorities
    and not the self signed or private CA a household directory usually has.
    **Supplying it replaces that store rather than adding to it**, as
    `DATABASE_SSL_ROOT_CERT` does: a private CA here means a public one no
    longer verifies. There is no setting that skips the check.
    """
    return os.getenv("LDAP_CA_FILE", "").strip()


def ldap_allow_cleartext() -> bool:
    """Whether this deployment chose to send directory passwords unencrypted.

    Every sign in sends the member's password to the directory, so a connection
    with no TLS is cleartext whether or not a service account is configured.
    """
    return os.getenv("LDAP_ALLOW_CLEARTEXT", "false").strip().lower() == "true"


def proxy_user_header() -> str:
    """Header naming the authenticated member. Authelia sends Remote-User."""
    return os.getenv("PROXY_USER_HEADER", "Remote-User").strip()


def proxy_groups_header() -> str:
    return os.getenv("PROXY_GROUPS_HEADER", "Remote-Groups").strip()


def proxy_admin_group() -> str:
    """Group that grants admin. Empty means nobody is admin via the proxy."""
    return os.getenv("PROXY_ADMIN_GROUP", "").strip()


def proxy_email_header() -> str:
    """Header asserting the member's address. Empty means the upstream sends none.

    Empty by default for the reason `ldap_email_attribute` carries in full: an
    upstream that does not send this must not be read as saying a member has no
    address. Authelia's spelling is `Remote-Email`, which is what to set it to.

    Unlike `PROXY_USER_HEADER` this is not validated at startup, because an
    absent address is a supported state and an empty header is how you say so.
    """
    return os.getenv("PROXY_EMAIL_HEADER", "").strip()


def validate_auth_config() -> None:
    """Fail startup on an auth mode that cannot possibly work.

    Same reasoning as the secret key: an app that starts and then rejects every
    login is worse than one that refuses to start and says why.
    """
    mode = auth_mode()

    if mode is AuthMode.LDAP:
        _validate_ldap_config()

    if mode is AuthMode.PROXY and not proxy_user_header():
        raise RuntimeError("AUTH_MODE=proxy requires PROXY_USER_HEADER to name a header.")


def _validate_ldap_config() -> None:
    """Refuse an `AUTH_MODE=ldap` deployment missing what a sign in needs, or
    binding as a service account without its password."""
    missing = [
        name
        for name, value in (
            ("LDAP_URL", ldap_url()),
            ("LDAP_USER_BASE_DN", ldap_user_base_dn()),
        )
        if not value
    ]
    if missing:
        raise RuntimeError(f"AUTH_MODE=ldap requires {' and '.join(missing)} to be set.")

    # A bind DN with no password is an "unauthenticated bind", which the
    # directory treats as anonymous. It would appear to work while quietly
    # searching with anonymous rights, so it fails startup instead.
    if ldap_bind_dn() and not ldap_bind_password().strip():
        raise RuntimeError(
            "LDAP_BIND_DN is set but LDAP_BIND_PASSWORD is empty. The directory "
            "would treat that as an anonymous bind. Set the password, or clear "
            "LDAP_BIND_DN to search anonymously on purpose."
        )

    _validate_ldap_transport()


def _validate_ldap_transport() -> None:
    """Refuse a directory connection that would carry a password in the clear,
    and a CA file that would never be read or cannot be.

    **An anonymous search is no exception.** It sends no service password, but
    the member's own bind that follows it sends theirs, and that is every sign
    in. So without TLS the only way to start is `LDAP_ALLOW_CLEARTEXT=true`.

    Whether the URL is TLS is ldap3's own reading of it, so a spelling the
    client treats as cleartext (no scheme at all, `ldapi://`) is cleartext here.
    """
    encrypted = Server(ldap_url()).ssl or ldap_start_tls()
    if not encrypted and not ldap_allow_cleartext():
        raise RuntimeError(
            "LDAP_URL is not ldaps:// and LDAP_START_TLS is off, so every sign in "
            "would send a password to the directory in cleartext. Use an ldaps:// "
            "URL or set LDAP_START_TLS=true; or, on a network you trust, set "
            "LDAP_ALLOW_CLEARTEXT=true to accept that."
        )

    ca_file = ldap_ca_file()
    if not ca_file:
        return
    if not encrypted:
        # The same rule as `DATABASE_SSL_ROOT_CERT`: a TLS setting the
        # connection cannot honour is how a deployment comes to believe it is
        # verified.
        raise RuntimeError(
            "LDAP_CA_FILE is set and the directory connection uses no TLS, so the "
            "file would never be read. Use an ldaps:// URL or LDAP_START_TLS=true, "
            "or unset LDAP_CA_FILE."
        )
    # Loaded the way every connection will load it, so a path that was never
    # mounted, a file this user cannot read and a file holding no certificate
    # all fail here rather than at the first sign in.
    try:
        ssl.create_default_context(cafile=ca_file)
    except OSError as failure:
        raise RuntimeError(
            f"LDAP_CA_FILE={ca_file!r} could not be loaded as a CA bundle ({failure}). "
            "In a container the CA has to be mounted in, and the path is the one "
            "inside the container rather than the one on the host."
        ) from None


def lending_store_dir() -> Path | None:
    """The folder library mode lends files from, or None where none is mounted.

    **The environment's and never a runtime setting**, because a path an admin
    could type would let any admin session make this server read any file it
    can open, the database and its secrets included. The operator mounts the
    store, read only, and so decides at deployment what may ever leave it.
    """
    raw = os.getenv("LENDING_STORE_DIR", "").strip()
    return Path(raw).resolve() if raw else None


def record_set_dir() -> Path | None:
    """The folder record set files are loaded from, or None where none is mounted (owner Q329).

    Environment only and read only, for `lending_store_dir`'s reason: a path an admin could
    type would let any admin session make this server read any file it can open. A vendor's
    file too large to send through a browser is put here by the operator instead.
    """
    raw = os.getenv("RECORD_SET_DIR", "").strip()
    return Path(raw).resolve() if raw else None


def sip2_port() -> str:
    """The TCP port the SIP2 listener takes, as written; empty leaves it off.

    Read with `sip2_cert_file` and `sip2_key_file` by `sip2_listener.configured`,
    which refuses startup on one without the others. Environment and never a
    runtime setting, for `lending_store_dir`'s reason: the certificate and key
    are paths this server would open.
    """
    return os.getenv("SIP2_PORT", "").strip()


def sip2_cert_file() -> str:
    """The SIP2 listener's certificate chain, PEM, as a path inside the container."""
    return os.getenv("SIP2_CERT_FILE", "").strip()


def sip2_key_file() -> str:
    """The SIP2 listener's private key, PEM, as a path inside the container."""
    return os.getenv("SIP2_KEY_FILE", "").strip()


def backup_dir() -> Path:
    """The folder the hourly ticker writes its daily archives to (ticket 888, owner Q234).

    **The environment's and never a runtime setting**, for `lending_store_dir`'s
    reason turned round: a path an admin could type would let any admin session
    make this server write every account and patron to a place of its choosing.
    """
    raw = os.getenv("BACKUP_DIR", "").strip()
    return Path(raw).resolve() if raw else DATA_DIR / "backups"


def validate_backup_dir() -> None:
    """Fail startup on a `BACKUP_DIR` inside the web client's folder, which is served to anyone.

    An archive holds every account and patron, so one written there could be
    downloaded by a stranger who guessed its name.
    """
    if backup_dir().is_relative_to(STATIC_DIR.resolve()):
        raise RuntimeError(
            f"BACKUP_DIR={backup_dir()} is inside the web client's folder, which is served "
            "to anyone. Name a folder outside it, such as one under DATA_DIR."
        )


def ensure_data_dirs() -> None:
    """Create the data directories. Called once on app startup."""
    COVERS_DIR.mkdir(parents=True, exist_ok=True)


# ── Settings a deployment may supply instead of the admin ─────────────────────

#: The runtime settings an operator may pin from the environment, and the
#: variable that pins each.
#:
#: **The seven `MAIL_*` names are the standard ones on purpose**, matching what
#: a household `.env` and the deployment's other services already carry, so the
#: operator sets one fact once rather than learning a second spelling for it.
#: The eighth standard name, `MAIL_DEBUG`, is deliberately not here: smtplib's
#: debug output writes the AUTH exchange to stderr, so honouring it would be a
#: supported way of printing the mail password into the container log.
#:
#: **A table rather than a function per key**, so the precedence rule below has
#: one definition and adding a sender's credential is one line rather than a
#: place to forget.
#:
#: **What earns an entry is that a deployment may legitimately own the value**:
#: a credential a secret manager injects, the transport it is injected for, or
#: the address it sends as, which is what `MAIL_DEFAULT_SENDER` is and neither
#: of the first two.
#: An admin preference a click can correct does not, which is why the default
#: locale, the reminder interval, the catalogue switches and the account policy
#: are absent. `enums.py` argues the switches and the policy at their own
#: members: a variable takes a redeploy to correct, which is the wrong property
#: for something somebody turns on by mistake.
#:
#: **An entry added here obliges the reader.** `settings_store` parses a stored
#: value through one reader per type and not every one of them consults this
#: table, so a key added here and read through one that does not would be pinned
#: on the settings screen and ignored by the routine that uses it. Which readers
#: those are is argued at `settings_store.in_force` and derived by the guard, so
#: it is deliberately not listed here: a reader added later would make a list
#: wrong with nothing red.
#: `tests/test_settings_store.py::TestAnOverriddenSettingIsReadWhereItIsPinned`
#: fails until that key's reader can see this table.
#: The criterion above is prose; only the obligation is checked.
_ENV_OVERRIDES: Final[dict[SettingKey, str]] = {
    SettingKey.GOOGLE_BOOKS_API_KEY: "GOOGLE_BOOKS_API_KEY",
    SettingKey.MAIL_SERVER: "MAIL_SERVER",
    SettingKey.MAIL_PORT: "MAIL_PORT",
    SettingKey.MAIL_USERNAME: "MAIL_USERNAME",
    SettingKey.MAIL_PASSWORD: "MAIL_PASSWORD",
    SettingKey.MAIL_USE_TLS: "MAIL_USE_TLS",
    SettingKey.MAIL_USE_SSL: "MAIL_USE_SSL",
    SettingKey.MAIL_DEFAULT_SENDER: "MAIL_DEFAULT_SENDER",
    SettingKey.TELEGRAM_BOT_TOKEN: "TELEGRAM_BOT_TOKEN",
    SettingKey.TELEGRAM_CHAT_ID: "TELEGRAM_CHAT_ID",
}


def env_override(key: SettingKey) -> str:
    """What the deployment supplied for this setting, or empty.

    **Empty means "the environment said nothing", and that is why every one of
    these is a string rather than its parsed type.** `MAIL_USE_TLS=false` has to
    beat a stored `true`, and a `bool` return cannot tell that apart from a
    variable nobody set. The string is parsed by `settings_store`, which parses
    the stored value the same way, so the two sources cannot disagree about what
    "on" means.

    When set, the value **wins over the stored one and cannot be changed through
    the app**. That is the point of supplying it this way: a value injected from
    a secret manager or a compose file is managed outside the application, and an
    admin editing it in a settings form would produce a setting that silently
    disagrees with the deployment on the next restart.

    A secret supplied here is never revealed through the API either, for the same
    reason a stored one is not: the app can use a secret without being able to
    show it.
    """
    name = _ENV_OVERRIDES.get(key)
    return os.getenv(name, "").strip() if name else ""


def env_variable_name(key: SettingKey) -> str:
    """Which environment variable pins this setting, for a message that says so.

    A refusal that names the variable is one an operator can act on; "supplied
    by the environment" alone sends them looking through a compose file.
    """
    return _ENV_OVERRIDES.get(key, "")


def google_books_api_key_from_env() -> str:
    """A Google Books key supplied by the deployment, or empty.

    Named rather than left to `env_override` because it predates the table and
    has callers of its own. One definition, in the table.
    """
    return env_override(SettingKey.GOOGLE_BOOKS_API_KEY)
