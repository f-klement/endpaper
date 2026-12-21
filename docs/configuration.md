# Configuration

How to install, configure and run Endpaper. This page is for lookup: find the section you
need in the contents and read that one. How to use the app is in the
[handbook](handbook.md); what it does is in the [feature list](featurelist.md).

Endpaper reads its configuration from environment variables at startup. Most of what an
admin changes day to day is a setting in the app instead, under Settings, and takes effect
without a restart. A few of those settings can also be pinned from the environment, which
[Where a credential lives](#where-a-credential-lives) explains.

## Contents

- [Install](#install)
- [Before you expose it](#before-you-expose-it)
- [Environment variables](#environment-variables)
- [The database](#the-database)
- [Sign-in modes](#sign-in-modes)
- [Reminders](#reminders)
- [Where a credential lives](#where-a-credential-lives)
- [Catalogue logins](#catalogue-logins)
- [Google Books and Goodreads](#google-books-and-goodreads)
- [Free online copies](#free-online-copies)
- [ORCID](#orcid)
- [Readium LCP](#readium-lcp)
- [Behind a reverse proxy](#behind-a-reverse-proxy)
- [Patron validation for EZproxy](#patron-validation-for-ezproxy)
- [OpenAthens sign in](#openathens-sign-in)
- [Logs](#logs)
- [Data and backups](#data-and-backups)
- [Upgrading](#upgrading)
- [Recovering the only admin](#recovering-the-only-admin)

## Install

Endpaper is one container. It serves the API and the compiled web client from the same
origin, so there is no second web server to run and no CORS to configure. The image is on
Docker Hub as [`fklement/endpaper`](https://hub.docker.com/r/fklement/endpaper) and is
built for `linux/amd64` only.

| Tag | What it is |
|---|---|
| `:latest` | the newest release, moving with each one |
| `:vX.Y.Z` | one release |

The quickest route is the compose file in the repository root, `docker-compose.deploy.yml`.
Set `SECRET_KEY` in it, then `docker compose -f docker-compose.deploy.yml up -d`.

**That file pins one release by its digest**, the `@sha256:` part of its `image:` line.
With a digest present Docker runs exactly that image and ignores the tag, so your copy of
the file stays on the image it named when you downloaded it, `:latest` or not, until you
change the line: [Upgrading](#upgrading).

**The container runs as uid 1000**, so the host directory mounted at `/app/data` has to be
writable by uid 1000. Create it yourself before the first start, `mkdir -p data`, since a
directory Docker creates for the mount belongs to root. That is enough when your account is
uid 1000, as the first account on most Linux desktops is; otherwise follow it with
`sudo chown 1000:1000 data`.

**To build the image from source** instead, clone the repository and run
`docker compose up --build` in its root. That uses `docker-compose.yml`, which builds the
`Dockerfile` beside it. Its `SECRET_KEY` is a placeholder that startup refuses, so set it
first, as above, or add `APP_ENV=dev` on a machine nobody else reaches.

The app listens on port 8000 inside the container; the compose files map it to 8000 on the
host, and the left side of that mapping is yours to change. Open the host's address and
that port in a browser. **The first account in an empty library becomes the admin**:
under `AUTH_MODE=local` the first one registered, and under `ldap` or `proxy` the first
identity to sign in. Under `local` no route grants admin afterwards; under the other two,
the admin group grants it and, once set, takes it from an account outside the group, the
first one included ([Sign-in modes](#sign-in-modes)).

## Before you expose it

Before anybody other than you can reach the port:

1. **Set `SECRET_KEY`** to a random value of at least 32 bytes, for instance the output of
   `openssl rand -hex 32`. It signs every session token. Outside `APP_ENV=dev` the app
   refuses to start with one of the shipped placeholders or with a shorter key, because
   either would make every token forgeable. Changing the key later signs everybody out.
2. **Sign in first yourself.** The first account in an empty library is made the admin
   under every mode. Under `local` that is the first registration, which is open by
   default. Under `ldap` it is the first directory member to sign in, and under `proxy` the
   first identity the proxy names, on its first request. With no admin group set, that
   account stays the admin. With one set, it loses admin unless it is in the group: at its
   next sign in under `ldap`, and on its next request under `proxy`. Whoever reaches a
   fresh install first is made the admin, so sign in first, as a member of the group if you set
   one.
3. **Close or gate registration** once your members have accounts:
   `ALLOW_REGISTRATION=false` refuses every new signup and leaves existing accounts alone.
   To keep signups open to people you do not know, have each new account confirm its
   address instead; the [handbook](handbook.md#the-first-admin-and-accounts) describes that
   setting. Under `AUTH_MODE=ldap` or `proxy` there is no signup at all.
4. **Serve it over HTTPS.** A phone's browser opens the camera, and so the barcode scanner,
   only on a secure origin. Put it behind a reverse proxy that terminates TLS:
   [Behind a reverse proxy](#behind-a-reverse-proxy).
5. **Write down the catalogue key's recovery phrase** if you make one:
   [Catalogue logins](#catalogue-logins).

## Environment variables

Every variable Endpaper reads, by section. A variable you leave unset takes the default
shown. `.env.example` in the repository root is a commented sample file to start from.

### Core

| Variable | Default | What it does |
|---|---|---|
| `SECRET_KEY` | a development placeholder | Signs the session tokens. **Set it**: [Before you expose it](#before-you-expose-it) |
| `APP_ENV` | production | `dev` relaxes the startup check on `SECRET_KEY` and makes [`LOG_FORMAT`](#logging) default to text, nothing else. Any other value, a misspelling included, means production |
| `DATA_DIR` | `/app/data` in the container, `./data` outside one | Where the SQLite file, the cover images and the catalogue key file live. The one path worth persisting |
| `TZ` | empty | The server's time zone by name, such as `Europe/Berlin`. Until an admin saves the library profile, its editor offers this zone, else the one `/etc/localtime` names, else UTC, and an upgrade stores it for a library that has opening hours and no zone. A name the image holds no zone for is ignored |
| `ALLOW_REGISTRATION` | `true` | `false` refuses new signups. Read on every request, so it takes effect without a restart |
| `SERVE_FRONTEND` | `true` | `false` runs the API without the web client, for a host nobody browses. Every path outside the API then answers a plain 404, because there are no client routes to serve the page for |
| `CORS_ORIGINS` | empty | A comma separated list of browser origins allowed to make signed in calls. Needed only when the web client is served from a different origin than the API, which the image never does |
| `ENABLE_OVERDUE_TICKER` | `true` | `false` stops the hourly overdue digest, the scheduled deletion of returned loans past their retention period, the automatic declare of long overdue loans as lost, the purge of spent patron codes, ended patron sessions and quiet sign in failure counts, the deletion of search term digests past their fortnight, the month end snapshots of the library's statistics, the daily [scheduled backup](#data-and-backups), the minute release of print jobs timed in batches, the print outage line to the staff channels, and the [LCP licence poll](#a-licence-ends-with-its-loan): [Reminders](#reminders) |
| `ENABLE_READWISE_TICKER` | `true` | `false` stops the daily Readwise pull. Members can still pull from their account page. A pull needs outbound HTTPS to `readwise.io` |
| `ALLOW_TYPED_CATALOGUES` | `false` | `true` lets an admin add a catalogue this build does not ship, in library mode, by typing its SRU address (a typed Z39.50 catalogue waits on a measured probe). Such a catalogue is asked only by ISBN, after every other catalogue missed, through a door that refuses a non public address, a redirect and most privileged ports: [security](security.md#typed-catalogues) |
| `WEB_CONCURRENCY` | empty | Read by uvicorn: how many server processes to start, one when empty. Leave it unset or at 1. The tickers and an admin's open access run each live in one process's memory, so a second process runs its own and a poll may reach the wrong one. Above 1, the server logs a warning at startup: [Free online copies](#free-online-copies) |
| `LENDING_STORE_DIR` | empty | The folder library mode lends ebook files from, mounted read only. Endpaper reads a file there and keeps no copy; an admin records which file a copy is and the rights it is lent on. Empty means no file is lent. An environment variable and never a setting, so no admin session can point the server at a path of its choosing |
| `RECORD_SET_DIR` | empty | The folder library mode loads vendor record set files from, mounted read only, for a file too large to send through a browser: up to 256 MB and 250,000 records, ISO 2709 or MARCXML. An admin names a file in it when loading a record set; it is read in place, and a load checks the file is unchanged before each step. Empty means only uploads load. An environment variable and never a setting, for the reason `LENDING_STORE_DIR` is one |
| `BACKUP_DIR` | `$DATA_DIR/backups` | The folder the server writes its daily archive to, the newest seven kept: [Data and backups](#data-and-backups). An environment variable and never a setting, for the reason `LENDING_STORE_DIR` is one. The server refuses to start where it lies inside the web client's folder, which is served to anyone |

### Database

| Variable | Default | What it does |
|---|---|---|
| `DATABASE_URL` | `sqlite:///$DATA_DIR/library.db` | The SQLAlchemy URL. SQLite or Postgres: [The database](#the-database) |
| `DATABASE_SSL_MODE` | empty | How strictly to insist on TLS to a Postgres server: [TLS to Postgres](#tls-to-postgres) |
| `DATABASE_SSL_ROOT_CERT` | empty | The CA bundle `verify-ca` and `verify-full` check against: [TLS to Postgres](#tls-to-postgres) |
| `SQLITE_SYNCHRONOUS` | `FULL` | SQLite's `synchronous` setting. Leave it: `FULL` is what makes a commit survive a power cut, and a lower value can lose the last writes. `OFF`, `NORMAL` and `EXTRA` are taken; anything else means `FULL`. Ignored on Postgres |

### Sign in

| Variable | Default | What it does |
|---|---|---|
| `AUTH_MODE` | `local` | `local`, `ldap` or `proxy`: [Sign-in modes](#sign-in-modes). Any other value stops startup |

The `LDAP_*` and `PROXY_*` variables are in [Sign-in modes](#sign-in-modes), the `MAIL_*`
and `TELEGRAM_*` ones in [Reminders](#reminders), and the catalogue key and logins in
[Catalogue logins](#catalogue-logins).

### Catalogue lookups

| Variable | Default | What it does |
|---|---|---|
| `GOOGLE_BOOKS_API_KEY` | empty | Pins the Google Books key from the deployment rather than the settings screen: [Google Books and Goodreads](#google-books-and-goodreads) |

### Logging

| Variable | Default | What it does |
|---|---|---|
| `LOG_FORMAT` | empty | `json` writes one JSON object per line, for a log collector; `text` writes one readable line per record. Empty means `json`, or `text` under `APP_ENV=dev`. Any other value means `json`: [Logs](#logs) |
| `LOG_LEVEL` | `INFO` | The lowest level written: `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL`. Any other value means `INFO` |

## The database

**SQLite is the primary target.** It is the default, needs no server, and is what the
whole test suite runs on. The file is `library.db` in `DATA_DIR`.

**Postgres is the one other engine.** The release pipeline builds the schema on a real
Postgres server from the same migration chain, checks that a database left half migrated
is finished, and runs the engine aware tests against it before every release; the whole
suite runs against Postgres every night as well, less the tests that check SQLite's own
behaviour on purpose.

Spell the URL with the driver named:

```
DATABASE_URL=postgresql+pg8000://user:password@host/endpaper
```

The `pg8000` driver is in the image, so nothing has to be installed. **Startup refuses a
bare `postgresql://`**, and any driver but `pg8000`, with a message naming the spelling above:
the bare scheme asks SQLAlchemy for its default Postgres driver, which the image does not
carry. Do not put `?sslmode=` in the URL either: this driver does not
accept it, and the first connection fails. TLS is `DATABASE_SSL_MODE`'s job.

**A search that finds nothing sends its term to the database as a bound parameter**, even while
only its digest is kept, so a Postgres logging every statement (`log_statement = all`) or slow
queries records the term. Keep such logging off, or treat its files as you treat the backup. A
proxy access log in front of Endpaper records the term too, in a search URL's `q`.

### TLS to Postgres

**The default connection checks no certificate and can fall back to cleartext**, so either
set `DATABASE_SSL_MODE` or keep the server on a network you trust. Left empty, the mode is
`prefer`: it offers TLS and verifies neither the certificate nor the host name, and on a
server that declines TLS it carries on unencrypted and logs a warning saying so. The
default is that loose because a self hosted Postgres is usually a container with no
certificate, and a stricter default would refuse the ordinary deployment.
[`security.md`](security.md#the-database-connection-verifies-nothing-by-default-and-says-so-when-it-downgrades)
states the reasoning in full.

The names are libpq's, less `allow`, which this driver cannot express:

| `DATABASE_SSL_MODE` | Refuses | Breaks |
|---|---|---|
| `disable` | nothing; it never offers TLS | a managed server that accepts only TLS |
| `prefer` | nothing. A downgrade is logged, not refused | nothing |
| `require` | a server that declines TLS | the usual compose Postgres, which ships with TLS off |
| `verify-ca` | that, and a certificate that chains to nothing trusted | a self signed certificate with no `DATABASE_SSL_ROOT_CERT`, and a private CA not mounted into the container |
| `verify-full` | that, and a certificate whose name is not the host in `DATABASE_URL` | reaching the server by container name or IP address, which is most of compose |

`DATABASE_SSL_ROOT_CERT` is a path **inside the container**, so mount the CA file first.
It replaces the image's trust store rather than adding to it, which is what you want for a
certificate you issued yourself.

**Startup refuses a TLS setting the connection cannot honour**, rather than ignoring it:

- either variable set while `DATABASE_URL` is not a `postgresql+pg8000://` URL, SQLite
  included, and including `DATABASE_SSL_MODE=prefer` or `disable`;
- `DATABASE_SSL_ROOT_CERT` set with a mode that checks no certificate;
- `DATABASE_SSL_ROOT_CERT` naming a file the process cannot see;
- a mode name that is not in the table.

## Sign-in modes

`AUTH_MODE` decides who checks a password.

| Mode | Who holds the passwords | Signup |
|---|---|---|
| `local` | this app | the sign in page offers it, unless `ALLOW_REGISTRATION=false` |
| `ldap` | a directory. An account is created here at its first sign in, so books and notes still have an owner | none |
| `proxy` | a forward authentication portal in front of the app, which names the member in a request header. The login form is not shown at all | none |

Under every mode an admin can make local test accounts and switch into one, to see the
library as an ordinary member does: the
[handbook](handbook.md#seeing-the-library-as-a-member) explains how. A forgotten local
password is reset by another admin, and the last admin's own is
[recovered from the container](#recovering-the-only-admin).

### LDAP

| Variable | Default | What it does |
|---|---|---|
| `LDAP_URL` | empty | The directory, for instance `ldaps://directory.example:636`. Required for `ldap` |
| `LDAP_USER_BASE_DN` | empty | Where to search for accounts. Required for `ldap` |
| `LDAP_BIND_DN` | empty | The service account the search binds as. Empty searches anonymously |
| `LDAP_BIND_PASSWORD` | empty | That account's password. **Required when `LDAP_BIND_DN` is set**: most directories treat a bind with a blank password as anonymous and quietly return nothing, so startup refuses it |
| `LDAP_USER_FILTER` | `(&(objectClass=person)(uid={username}))` | The search for one member. `{username}` is escaped and then substituted |
| `LDAP_USERNAME_ATTRIBUTE` | `uid` | The attribute holding the login name |
| `LDAP_ADMIN_GROUP` | empty | Members of this group are admins here, checked again at every sign in, so leaving the group takes admin away. Empty, the directory makes nobody an admin and takes admin from nobody: an existing admin stays one, and the first account in an empty library is made one. Set, that first account is still made an admin, and loses it at its next sign in unless it is a member |
| `LDAP_EMAIL_ATTRIBUTE` | empty | The attribute holding a member's address, usually `mail`. Set, the directory owns the address: it is applied at every sign in and read only in the app. **It also clears the stored address of every member the directory has none for**, at their next sign in, and nobody can type it back. Populate the attribute in the directory first. Empty leaves members to set their own |
| `LDAP_START_TLS` | `false` | Upgrade a plain `ldap://` connection with StartTLS. If the directory will not upgrade, no password is sent |
| `LDAP_CA_FILE` | empty | A CA bundle for a self signed or private directory certificate, as a path inside the container. It **replaces** the image's trust store. Startup refuses it on a connection without TLS, and refuses a file it cannot load |
| `LDAP_ALLOW_CLEARTEXT` | `false` | `true` lets the app start on an `ldap://` URL without StartTLS. Every sign in then sends the member's password in cleartext, so startup refuses that unless this is set |

Over TLS the directory's certificate and host name are always checked, and nothing turns
that off. A certificate listing DNS names in its subjectAltName has to list the `LDAP_URL`
host among them. Python's strict X.509 checks also need a home made CA to carry key usage
and a subject key identifier, and the server certificate an authority key identifier.

### Proxy

| Variable | Default | What it does |
|---|---|---|
| `PROXY_USER_HEADER` | `Remote-User` | The header naming the signed in account |
| `PROXY_GROUPS_HEADER` | `Remote-Groups` | The header carrying the member's groups, comma separated |
| `PROXY_ADMIN_GROUP` | empty | Membership of this group makes an admin, checked again on every request. Empty, the proxy makes nobody an admin and takes admin from nobody: an existing admin stays one, and the first account in an empty library is made one. Set, that first account is still made an admin, and loses it on its next request unless it is a member |
| `PROXY_EMAIL_HEADER` | empty | The header asserting the member's address, `Remote-Email` for Authelia. The same ownership rule, and the same clearing, as `LDAP_EMAIL_ATTRIBUTE` |

> **`AUTH_MODE=proxy` trusts headers.** It is safe only behind a proxy that sets them
> itself *and strips any arriving from the client*, and only when the app's port cannot be
> reached except through that proxy. Reached directly, anyone can send the header and claim
> to be an admin.
>
> The shipped compose files publish the port as `"8000:8000"`, on every interface of the
> host. With the proxy running on the host, publish it as `"127.0.0.1:8000:8000"`. With the
> proxy in a container, remove `ports:` and put both containers on one compose network,
> where the proxy reaches the app by its service name on port 8000.

## Reminders

The overdue digest goes out on each channel an admin switches on in Settings: a webhook,
email, or a Telegram chat. The recipients, the interval and the switches are settings in
the app. The mail and Telegram connection details may come from the environment instead,
under the rule in [Where a credential lives](#where-a-credential-lives).

| Variable | Default | What it does |
|---|---|---|
| `MAIL_SERVER` | empty | The SMTP host |
| `MAIL_PORT` | `587` | The SMTP port |
| `MAIL_USERNAME` | empty | Empty for a relay that needs no login |
| `MAIL_PASSWORD` | empty | Refused unless `MAIL_USE_TLS` or `MAIL_USE_SSL` is on, since it would otherwise cross the network in the clear |
| `MAIL_USE_TLS` | `true` | STARTTLS on a plain connection |
| `MAIL_USE_SSL` | `false` | Implicit TLS. Turning on both is refused: they are two protocols |
| `MAIL_DEFAULT_SENDER` | empty | The `From` address |
| `TELEGRAM_BOT_TOKEN` | empty | The bot's token, from BotFather. It travels in every request's URL, so treat it as a password |
| `TELEGRAM_CHAT_ID` | empty | The chat the bot posts to |

Mail certificates and host names are always verified, and nothing switches that off.
`MAIL_DEBUG`, the eighth of the usual `MAIL_*` names, is deliberately not read: Python's
SMTP client writes the login exchange to the log under it, mail password included.

**Every message the server writes is in the default language**, the one an admin picks under
Settings, Appearance as *Default language for new visitors*: the digest by mail and on
Telegram, a page to the admins, a patron's overdue notice and invite, and an address
confirmation. A member's own language does not reach them, since a household mailbox has many
readers and a patron has no language setting. A sentence not yet translated is sent in English.

**The digest runs inside the web process, once an hour**, and assumes there is exactly one
such process, which the image guarantees. If you run more than one, set
`ENABLE_OVERDUE_TICKER=false` and send the digest from a scheduled job instead, through
`POST /api/loans/overdue/notify`. The same tick deletes returned loans past the retention
period the circulation settings set, so the job also calls `POST /api/loans/circulation/prune`,
or no returned loan is ever deleted. That route also purges what patron accounts no longer need,
as the tick does; without it a patron's mistyped passwords are never forgotten and add up, over
months, toward the hold that only a reset lifts. It deletes the search term digests past their
fortnight too; without it a term typed once stays until the next search that finds nothing. It
releases the print jobs a role timed in batches holds and tells the staff channels of a print
outage, as the minute print ticker does; where a role prints in batches, call it every few minutes,
or a batch waits until the next call. The
tick also takes the month end snapshots the library statistics keep, so in library mode the job
calls `POST /api/statistics/snapshots` too, or no month is recorded. The tick takes the daily
archive as well, so the job calls `POST /api/backup/scheduled`, or no archive is taken; it takes
one only when the newest is a day old, and answers 503 where the folder or the disk refused it.
Every one of these routes
is for admins only: under `local` or `ldap` the job signs in through `POST /auth/login` as an
admin and sends the token it gets back
as `Authorization: Bearer`, and under `proxy` it has to come through the proxy as an
admin. A token lasts a week, so sign in on every run.

The daily Readwise pull has the same one process assumption, so set
`ENABLE_READWISE_TICKER=false` as well. There is no route that pulls for everybody, so
with the ticker off nothing pulls on a schedule: each member pulls from their account
page.

### The words of a message

An admin can put any sentence of any mail, Telegram message or admin page in the library's
own words under Settings, Messages. A text is saved per language, and only the default
language's goes out; one saved in another language waits until that language is in force.
Wherever none is saved, the shipped text goes out.

| Part | What it does |
|---|---|
| Placeholders | Each sentence shows what it may name as chips that insert at the cursor. A security mail, such as the address check or a password reset, must keep its code and link, or the mail could not be used |
| Preview | The whole message, written by the server with sample values from the drafts as they are typed. A sentence the server cannot send is marked on its field, and nothing is saved while one is |
| Save and reset | A message saves every changed sentence at once. Saving the shipped text as it is, or resetting, deletes the library's text |
| *Shipped text changed* | A release reworded a sentence the library has its own text for. The library's text still goes out; *Keep mine* keeps it, *Use the new text* deletes it |
| *Not in use* | A release changed what a sentence must name, so the library's text no longer fits and the shipped one goes out until it is fixed |

The texts are part of a backup. The webhook digest carries data and no sentences, so nothing
in it is edited here.

## Where a credential lives

By default an admin pastes a credential into Settings and it is stored in the database.
Setting the matching environment variable hands that job to the deployment instead:

- the environment value **wins** over anything stored;
- the field in Settings is greyed out and names the variable;
- the app refuses to overwrite it, rather than accept a change the next restart would undo.

Either way a secret is never shown again once set. This holds for `GOOGLE_BOOKS_API_KEY`,
the seven `MAIL_*` variables in [Reminders](#reminders), both `TELEGRAM_*` ones, and each
`CATALOGUE_CREDENTIAL_<SOURCE>`. An empty `MAIL_*`, `TELEGRAM_*` or Google Books variable
counts as unset; an empty catalogue login does not, as the next section says.

Other admin preferences, such as the default language, the reminder interval, which
catalogues are asked, and the account policy, have no variable: a mistaken click there is
corrected by another click rather than a redeploy.

## Catalogue logins

Some catalogues need a login. [The feature list](featurelist.md#the-catalogue) says which.
**A catalogue login is somebody else's account**, held here on its behalf, so it is stored
apart from this deployment's own secrets. Both are sealed with one key that is never written
to the database: the logins, and the Google Books key, mail password, Telegram bot token and
webhook secret set under Settings. A backup carries them sealed and not the key, so nobody
can read them from the archive alone. A secret saved before the deployment had a key stays
as it was typed until a key exists, and is sealed then.

### The key

The key is a recovery phrase of **24 words**, in the shape a wallet recovery phrase takes.
It is checksummed, so a mistyped or misread word is refused rather than quietly becoming a
different key.

With no key the app starts and simply cannot store a login or one of those four secrets;
one set through the environment is never stored, and needs no key. Settings then offers to make
one and shows the words **once**; nothing can display them again. The app keeps the key in
the machine's keychain where there is one, and otherwise in a file only its own account
can read. The container has no keychain, so there the key is a file in `DATA_DIR`.

| Variable | Default | What it does |
|---|---|---|
| `CREDENTIAL_ENCRYPTION_KEY` | empty | The phrase itself. Pinned this way, Settings cannot replace or discard it |
| `CREDENTIAL_ENCRYPTION_KEY_FILE` | `$DATA_DIR/credential-key` | Read the phrase from this file instead. A Docker secret and a Kubernetes Secret both arrive as a file. On a read only mount, Settings cannot discard it |

**Write the words down.** If the key is lost or replaced, every stored catalogue login and
settings secret has to be entered again. Restoring a backup onto another machine needs the phrase, because the
archive deliberately does not carry the key.

### Which login is used

Each catalogue's login comes from the first of these that has one:

1. the environment, `CATALOGUE_CREDENTIAL_<SOURCE>`;
2. a login an admin entered in Settings;
3. a login Endpaper ships.

**Two catalogues' logins ship with Endpaper**, the Argentine and the Uruguayan national
libraries'. Each library publishes that username and password on its own page for
librarians, so carrying them discloses nothing the library has not, and both catalogues
answer on a fresh install. Removing a login from Settings falls back to the shipped one
rather than to nothing. The Settings screen names which of the three is in use.

| Variable | Default | What it does |
|---|---|---|
| `CATALOGUE_CREDENTIAL_<SOURCE>` | unset | Pins one catalogue's login as `username:password`, `<SOURCE>` being its identifier in capitals, for instance `CATALOGUE_CREDENTIAL_BNA`. Everything after the first colon is the password |

**Setting one to nothing pins that catalogue as unusable rather than clearing it.** A
compose line `- CATALOGUE_CREDENTIAL_BNA=${LOGIN}` with `LOGIN` unset stops that catalogue
answering, and Settings reports the variable as set and not a login. Remove the variable to
fall back.

## Google Books and Goodreads

Both are configured in the app: sign in as an admin and open Settings.

- **Google Books** needs an API key. Without one it is not asked; the other catalogues need
  no API key. A key pasted in Settings is stored in the database and never shown again;
  `GOOGLE_BOOKS_API_KEY` pins one from the deployment instead.
- **Goodreads** has no API here. The setting only shows or hides a link that looks a book
  up on Goodreads.

## Free online copies

A member may ask, from a book page, for a free legal online copy of a book with an ISBN or a
DOI. Crossref is asked for the DOI, and Unpaywall for the copy only once an admin sets
**Settings**, **Catalogue sources**, **Open access**: Unpaywall requires a contact address
with every request, and that address leaves the server with each lookup. Use a role address
rather than a person's. Empty, the default, means only Crossref is asked.

An admin may also ask the same two services about the whole library at once, from the card
beneath the address: every held book they can see with an ISBN and no DOI, one edition a
second, which is Crossref's limit. The run goes on in the background, can be stopped, and
lists its offers to keep one at a time or together. **It is held in the server's memory
only: a restart ends it and drops its offers**, and it is started again from the card.
**The run, like the overdue reminder ticker, needs the one server process the image starts.**
Leave `WEB_CONCURRENCY` unset or at 1: uvicorn starts that many processes, each with its own
run, and the server logs a warning at startup when it is above one.

## ORCID

In library mode, an author lookup asks ORCID's public API for a name that neither the GND nor
the Library of Congress name authority file holds. Outside library mode it asks ORCID only to
resolve an ORCID iD already stored for the author. It needs no key and has no setting of its own.

**ORCID's terms make that API free for non commercial use, and they bind whoever runs the
deployment, not Endpaper.** Its [Public APIs Terms of
Service](https://info.orcid.org/public-client-terms-of-service/) (updated 23 October 2024)
define the term:

> By "non-commercial" we mean that you may not charge any re-use fees for the Public APIs, and
> you may not make use of the public APIs in connection with any revenue-generating product or
> service.

Asking without a client registration does not change that: the terms name the anonymous API
among the APIs they cover.

## Readium LCP

**Experimental: verified against the test profile only.** Endpaper works with a Readium LCP
server; it is not certified by EDRLab, and no library has yet reported a production run. It
encrypts nothing and signs nothing: the library runs the servers, holds the production
certificate and encrypts its own files, and Endpaper asks them for licences.
[The operator's guide](readium-lcp.md) says what a library runs, what EDRLab supplies, and the
order it is set up in.

The settings exist in library mode only, and only an admin reads or writes them, under
Settings. A household is answered as if they were not there.

| Setting | What it holds |
|---|---|
| Server version | `v1`, a License Server beside a Status Server, or `v2`, one server answering both |
| License Server | The License Server's address, http or https, with no user name, query or fragment |
| Status Server | The Status Server's address, under the same rule. v1 only: a v2 server answers status at its own address, so a Status Server for it is refused |
| User name | The account the servers' private routes take. One pair serves both v1 servers |
| Password | Sealed with the [key](#the-key) and never shown again but masked, beside the other secrets. Left blank it keeps the stored one, unless a server address changed: a password goes only to the addresses it was entered with, so it is asked for again. Cleared it removes it. Refused while the deployment has no key, and asked for again once the key is lost |
| Provider URI | The provider a licence names, an absolute URI |

**LCP stays off until every setting is filled.** Until then no LCP route answers but the
settings themselves, and a partial entry is stored and waits. *Test the servers* asks each one
a question that needs the login, and says whether it answered, refused the login, could not be
reached, or answered something Endpaper cannot read.

The servers are usually on the library's own network, so their addresses may be private ones.
Endpaper follows no redirect from them and reads at most a megabyte of an answer.
Over http the login travels unencrypted, so use https unless the server is on this host or a
network you trust.

### Linking a file to its LCP content

**Experimental, like the rest of LCP.** A lendable file is linked to the content id the
License Server holds its encryption under, so a licence can name it. Endpaper asks the License
Server for the id before storing it, and refuses an id the server does not hold, an id already
linked to another file, and a file with no rights basis. Changing the file's path or
withdrawing its basis drops the link. Link the content encrypted from this very file: the
feed names the protected file's type from the clear file's, so content of another format
gets a licence link of the wrong type, which a reading app may refuse.

An admin links a file by hand through the API (`PUT /api/lcp/copies/{book_id}`), or
`lcpencrypt` posts the id itself once it has encrypted the file. Give it the Book's notify
address, with the LCP user name and password from the settings above in it:

```bash
lcpencrypt -input moby-dick.epub -contentid <content id> \
  -notify 'https://<user name>:<password>@<endpaper host>/api/lcp/copies/<book id>/notify' ...
```

`lcpencrypt` sends that pair as HTTP basic auth; Endpaper holds it to the stored LCP
credential and counts a wrong one as it counts a failed sign in. It takes no session, and
reaches a public Book only, so a file on a private Book is linked by its admin, by hand. Behind
a forward authentication portal, let `/api/lcp/copies/<book id>/notify` through it, or the
portal answers `lcpencrypt` instead of Endpaper.
The password travels in the request, so give `-notify` an https address unless Endpaper is on
the same host or a network you trust.

### A member's passphrase and a loan's licence

**Experimental, like the rest of LCP.**

A member sets an LCP passphrase and a hint under **Settings, Your account**
(`PUT /api/lcp/passphrase`), a section shown only while LCP is configured. A reader asks for
the passphrase once per licence and shows the hint beside its prompt. Endpaper stores the
passphrase's SHA 256, which the basic profile takes as the key every licence of the member
opens with, so **anyone holding one of the member's licence files can test guesses against
it**. A common password, the user name, the account's own password and a hint containing the
passphrase are refused. The digest is never served or logged, but it travels in an admin's
backup with the rest of `users`.

A loan of a linked file is served its licence (`GET /api/lcp/loans/{loan_id}/licence`) as an
`.lcpl` file, to its borrower alone. The reader feed offers it to a reading app as a second
acquisition link beside the marked file, once the borrower has set a passphrase
(`/opds/loans/{loan_id}/licence`, [api.md](api.md)); no page of the web app links to it yet.
The License Server issues it at the first fetch, ending when the loan ends, and Endpaper keeps
it on the loan, so every later fetch serves the same licence and asks the server nothing. Two
fetches racing leave one licence: the second is revoked. The licence names the member by a
random id drawn at the first passphrase, never an account id or a card number. Changing the
passphrase leaves the licences already issued as they are.

The borrower also keeps the marked download of the clear file beside the licence.

When the License Server cannot issue a licence, the borrower reads a fixed sentence and the
log records `lcp_licence.not_issued` with the loan's id; *Test the servers* says what the
server did. A surplus licence the server would not revoke is logged as
`lcp_licence.surplus_kept` with its licence id, and kept for the poll below to revoke.

### A licence ends with its loan

**Experimental, like the rest of LCP.** **A file loan does not renew**, so turn renewal off
at the License Status Server: on a v1 server, `renew: false` under `license_status` in its
configuration; on a v2 server, keep `renew_max_days` under `status`, which bounds a renewal,
as low as it accepts, and keep `allow_renew_on_expired_licenses` false, since an expired
licence is never asked about again. A reader renewing anyway does not move the loan's end,
and the licence is revoked once the loan ends.

- **An early return revokes the licence first.** Where the server does not revoke it, or LCP
  is no longer configured, the return is refused with `lcp_not_revoked` and the loan stays
  open, holding its place, so a licence still open never runs beside a free copy. A revoke
  the server refuses for a licence its reader already returned, or one it no longer opens,
  ends the loan as a revoke would.
- **Once an hour Endpaper reads the status of every licence not yet known closed.** A licence
  the reader returned, or the library revoked or cancelled at the server, ends its loan and
  frees the place. A licence still open after its loan ended, run out, given back or ended
  with its Book or file, is revoked. A licence read closed is never asked about again.
- The poll runs on the hourly ticker (`ENABLE_OVERDUE_TICKER`), and its last run is recorded
  beside the other chores' as `lcp_licences`. A licence the server answered badly is logged
  as `lcp_licence.poll_failed` with the loan's id, marks the run failed, and is asked again
  the next hour. A server that does not answer at all stops the run at the first licence it
  does not answer for, logged once as `lcp_licence.poll_stopped` with how many were left
  unread, so a server gone dark does not hold up the hourly reminders.

## Behind a reverse proxy

Run Endpaper behind Caddy, nginx or another proxy that terminates TLS, and point the proxy
at the container's port 8000.

- **HTTPS** is what lets a phone open the camera. The app sends `Strict-Transport-Security`
  only on a request that arrived over HTTPS, directly or as the proxy's
  `X-Forwarded-Proto: https` says, so a LAN install with no certificate is never locked out.
- **The request body limit** has to fit a backup archive, which holds every cover image.
  nginx's default limit refuses all but the smallest restore; raise `client_max_body_size`.
- **The read timeout** has to outlast the longest request a library makes. Two hold their
  request open until done: a patron import, which at its 20,000 row bound can take about a
  minute and is still completed when a proxy cuts off its report; and the first request of a
  vendor record set load, whether the file is uploaded or read from `RECORD_SET_DIR`, since its
  preview and its start each read the whole file before answering. At the cap, 250,000 MARCXML
  records, a start took about 30 s and a preview about a minute on a measured container, and a
  slower host takes longer. nginx's default `proxy_read_timeout` is 60 s; raise it to 300 s
  beside `client_max_body_size`.
- **Rate limits are keyed per address only where no username is available**, and the app
  does not trust `X-Forwarded-For`, since a client can set it. Behind a proxy those limits
  therefore apply to everybody together. The ones on sign in key on the username as well.
- **Under `AUTH_MODE=proxy`** the proxy has to set the identity headers itself and strip any
  the client sent: [Proxy](#proxy).
- **One origin.** The proxy serves the API and the web client together, so `CORS_ORIGINS`
  stays empty.

## Patron validation for EZproxy

A library that licenses e-content behind EZproxy can let EZproxy ask Endpaper whether a
patron's card number (or account username) and password are valid. The answer is `+VALID`
or `+INVALID` and nothing else: no name, no contact detail, no reason. It is no for an
unknown card, a wrong password and a card whose expiry date has passed in the library's time
zone. Fees at the desk's block do not change it: they stop borrowing, not e-content.

It exists only where patron accounts do: library mode, HTTPS, and not `AUTH_MODE=proxy`.
**It is off until an admin turns it on**, and each EZproxy server that may ask is a named caller with
its own secret, which the server makes and shows once. An admin manages both in
**Settings**, **Your library**, **Patron validation for EZproxy**, which shows a new caller's
secret once with its `user.txt` line filled in, or through the API (`/api/patron-validation`).

| Route | Who | What |
|---|---|---|
| `GET /api/patron-validation` | admin | the switches and the callers, never a secret |
| `PUT /api/patron-validation` | admin | `{"enabled": true, "sip2_enabled": false}`: this door, and [SIP2](#sip2); a switch left out stays as it is |
| `POST /api/patron-validation/callers` | admin | `{"name": "EZproxy"}`; answers the caller with its `secret`, this once |
| `DELETE /api/patron-validation/callers/{id}` | admin | withdraws the caller; its secret opens nothing from then on |
| `POST /api/patron-validation/check` | a caller | a form post of `secret`, `user`, `pass` and, if the proxy has it, `ip` |

In EZproxy's `user.txt`, with the secret in place of `SECRET`:

```text
::external=https://library.example/api/patron-validation/check,post=secret=SECRET&user=^u&pass=^p&ip=^i
```

The secret goes in the form body, not the URL, so it stays out of access logs. A lost secret
is not recovered: remove the caller and add another. To change a secret, add a second caller,
put its secret in `user.txt`, and remove the first. A card number may be typed in either case.
**The card number is tried first**: a patron whose username is another patron's card number
signs in at EZproxy with their own card number instead.

Each caller may check 300 times a minute, counted apart from every other caller, and each
patron's address 20 times a minute within that. `ip=^i` is what lets one person typing at the
login page shut out only themselves; without it they can spend the caller's whole minute.
Ten wrong checks in a row for one patron rest the door for that patron for 15 minutes, and each
further ten since the last right answer double the rest, up to a day; the
patron's own sign in is not affected
([security](security.md#ezproxy-may-ask-whether-a-patron-is-valid-and-learns-yes-or-no)).
EZproxy's `IntruderIPAttempts` and `IntruderUserAttempts` throttle in front of all this.

### SIP2

A vendor that speaks SIP2 rather than EZproxy's form asks the same question on a port of its
own, over TLS only: login (93), SC status (99), patron status (23), patron information (63) and
end patron session (35). Any other message closes the connection. The vendor logs in with a
caller's name as `CN` and its secret as `CO`, and sends the patron's card number or username as
`AA` and their password as `AD`; a request without a password is answered not valid. The
answer is the door's: `BL` and `CQ` both `Y` or both `N`, and no name.

The listener starts only when all three variables are set, and one or two of them stops the
app at startup. It answers only while the SIP2 switch is on, which is off until an admin turns
it on under **Settings**, **Your library**, **Patron validation for EZproxy**, or sets
`sip2_enabled` above, so an admin opens SIP2 and EZproxy apart. Turned off, it refuses every
login, and a connection already logged in is closed at its next message. Publish the port as you publish 8000, for example `6001:6001`
under `ports` in `docker-compose.yml`, and mount the certificate and key read only.

| Variable | Default | What it does |
|---|---|---|
| `SIP2_PORT` | empty | The TCP port the SIP2 listener takes inside the container. Empty leaves it off |
| `SIP2_CERT_FILE` | empty | The listener's certificate chain, PEM, as a path inside the container. TLS 1.2 or later |
| `SIP2_KEY_FILE` | empty | The certificate's private key, PEM, as a path inside the container |

A caller shares its 300 checks a minute and every patron's rest with the EZproxy door. At most
16 connections are open at once and 4 from one address (an IPv6 /64 counts as one), a handshake
has 10 seconds, a connection idle for 2 minutes is closed, and a line longer than 2,050 bytes
closes it. Ten connections in a minute from one address that end without a login close that
address's next connections before their handshake until the minute has passed
([security](security.md#sip2-asks-the-same-question-over-tls)).

The certificate and key are read once, at startup: restart the app after renewing them, or
vendors are refused once the old certificate expires.

## OpenAthens sign in

**Experimental: verified against OpenAthens' documentation only**, not against a live account.
A library that subscribes to OpenAthens can let its patrons sign in there with their library
account, so they reach the databases the library licenses through OpenAthens. Endpaper is an
API connector in OpenAthens' terms: a patron without an OpenAthens session is sent to
Endpaper, signs in, and Endpaper asks OpenAthens for a session for them.

It exists only where patron accounts do: library mode, HTTPS, and not `AUTH_MODE=proxy`. A
library needs an OpenAthens subscription that offers local directories: Compass does, and
Connect offers only Entra and Google directories.

In OpenAthens, add a connection of type API and enter as its callback address
`https://<your Endpaper>/patron/openathens`; the settings card shows it in full. Then copy
three values into **Settings**, **Lending**, **OpenAthens**:

| Setting | Where OpenAthens shows it |
|---|---|
| Connection URI | The connection's details. It must be `https://login.openathens.net/api/v1/.../local-auth/session` exactly; any other address is refused, so the API key goes to OpenAthens alone |
| Connection ID | The connection's details |
| API key | Created under API keys with the Authentication API permission. Sealed with the [key](#the-key) and never shown again; left blank it keeps the stored one. Refused while the deployment has no key |

**OpenAthens stays off until every setting is filled.** Until then the patron page says sign
in is not offered.

**OpenAthens is told a pseudonym of the patron and the name of their category, and nothing
else**: never a name, card number or address. The first API key saved draws the key the
pseudonyms are computed with; it stays here, so OpenAthens cannot turn a pseudonym back into
the patron. Give categories their resources in OpenAthens by the `category` attribute. Name
OpenAthens in the library's privacy notice, as a processor patrons' sign ins pass through.

**Keep the encryption key with the backups.** Restored without it, the pseudonym key cannot be
opened and OpenAthens reads as unconfigured; saving an API key then draws a new one, and every
patron reaches OpenAthens as a new account, losing what publishers keep for them. The card
warns before that save.

A patron whose card has expired is refused. Fees do not change it, as for EZproxy. Each
patron may start 30 sessions an hour
([security](security.md#openathens-learns-a-pseudonym-and-a-category-and-nothing-else)).

## Logs

The server writes its log to standard error, uvicorn's own lines included, in the rendering
`LOG_FORMAT` chooses. A JSON record carries these keys:

| Key | What it holds |
|---|---|
| `timestamp` | when, in UTC with its offset, to the millisecond |
| `level` | `debug`, `info`, `warning`, `error` or `critical` |
| `logger` | which part of the server wrote it, such as `endpaper.auth` |
| `event` | what happened, as a dotted name such as `sign_in.refused`, or `null` for a line not yet given one |
| `message` | the same in a sentence, for a person |
| `request_id`, `method`, `route`, `member_id` | the request it was written in, when there was one. `route` is the path template, such as `/api/books/{book_id}`, never the path itself |
| `job`, `job_id`, `member_id` | the work it was written in, when no request carries it: a listener's connection or a ticker's pass, and its own id |
| `exception` | the traceback, when the record carries one |

Any further key is the event's own detail, such as `status`, `duration_ms` or `reason`.
`member_id` is the member a request acts as; an account it acts upon, such as one an admin
resets, is `account_id`. A patron signed in at the patron door is not a member, and their
requests carry no `member_id`.

**An event name is `noun.verb`, in the past tense**: `sign_in.succeeded`,
`catalogue.lookup_failed`. A failure or a refusal is an event of its own, so counting one is a
filter on the name alone. Every request ends with one `request.completed` record carrying its
status and duration, which replaces uvicorn's access log. The duration ends at the answer's
last byte, so a background task after it, such as a mail, is not in it.

**The request id** is taken from an incoming `X-Request-ID` header of at most 64 letters,
digits, dots, underscores and hyphens, and is made up otherwise. Either way the response
carries it back in `X-Request-ID`, so a reverse proxy that sets one can find its request here.

**What a record never carries**: a name or username, an email or postal address, a password,
a token, an API key, a card number, a patron barcode or PIN, or a title from a shelf the
reader of the log could not see. A member appears by id. As a safety net, a detail key whose
name says it holds one of those is written as `[redacted]`, at any depth, and a detail whose
value is not a plain number, text, date, or a list or mapping of those is written as its
type's name, such as `<LoginRequest>`. In the text rendering a control character, a newline
included, is written as its escape.

## Data and backups

Everything lives in `DATA_DIR`, mounted from the host at `/app/data` in the compose files:

| Path | What it holds |
|---|---|
| `library.db` | the SQLite database, when `DATABASE_URL` is left at its default |
| `covers/` | the cover images, uploaded and downloaded |
| `credential-key` | the catalogue key, when the app made one and `CREDENTIAL_ENCRYPTION_KEY_FILE` names nowhere else |
| `backups/` | the daily archives, when `BACKUP_DIR` is left at its default |

**Back up from the app.** Settings has a backup that downloads the whole library, every
account and every cover in one zip, and a restore that takes it back. It works the same on
SQLite and Postgres. An archive from an older version restores on a newer one as long as
the archive format has not changed, and a migration adding a column does not change it. A
newer version that cannot read an archive refuses it and says which format it is.

- **A restore replaces everything** in the library. It asks first.
- **A restore signs everybody out**, because the accounts table it brings back may give a
  live session's account number to somebody else.
- **A restore ends every scanning station**, for the same reason. An admin enrols each one
  again; the list on Settings, Data and accounts shows which ended.
- **The archive does not carry the key** its logins and settings secrets are sealed with.
  Keep the recovery phrase with it:
  [Catalogue logins](#catalogue-logins).

**The server also takes the same archive itself, once a day**, into `BACKUP_DIR`
(`DATA_DIR/backups` by default), on the hourly ticker: [Reminders](#reminders) says how to
run it from a scheduled job instead. Each is the zip the Settings download makes, named
`endpaper-backup-` and the time it was taken in UTC, and restores the same way.

- **The newest seven are kept** and every older one is deleted. Nothing else in the folder
  is touched.
- **An archive holds every account and every patron**: names, addresses, loans and
  password hashes. Each archive is readable by the server's user alone, and so is the
  folder where the server creates it; a folder you made keeps the mode you gave it. Keep
  the copies you make as carefully.
- **Copy them off the host.** An archive on the same disk as the database is lost with it.
  Copy the folder somewhere else on your own schedule, by whatever you back the host up with.
- **Settings, Data and accounts warns an admin**, in either mode, when the newest is over two
  days old or there is none, and shows when the newest was taken. The server log says why a
  run failed, under `backup.scheduled_failed`: most often a full disk or a folder it may not
  write. A failed run leaves the older archives as they were.
- **The web app never serves the folder.** The server refuses to start with `BACKUP_DIR`
  inside the web client's folder.

**Copying `library.db` out from under a running container is not a consistent backup.**
SQLite here keeps recent writes in a separate journal file beside it until they are folded
in, so a copy of the one file can miss them. To copy files instead of using the zip, stop
the container first and copy the whole of `DATA_DIR`. That copy also holds the key file,
so store it as carefully as the phrase.

## Upgrading

Take a backup first: [Data and backups](#data-and-backups).

**Pulling alone upgrades nothing.** `docker-compose.deploy.yml` names its image by digest,
so a pull fetches the image the file already names. Change the `image:` line first, to
either of:

- `fklement/endpaper:vX.Y.Z`, the tag of the release you chose, with no digest.
- the `image:` line of `docker-compose.deploy.yml` on the `main` branch. Each release
  moves `:latest`, and a Renovate update on `main` then moves that line's digest to it,
  some time after the release is published; until it lands, the line still names an
  earlier release. The line names `:latest`, so it does not say which release it is.

**A copy of the file taken from a release tag does not pin that release.** The image is
built from the tag, so the tag's own file can only name an image published before it.

Then pull the image and recreate the container:

```bash
docker compose -f docker-compose.deploy.yml pull
docker compose -f docker-compose.deploy.yml up -d
```

Schema migrations run at startup and are logged. An `image:` line naming `:latest` with no
digest takes whatever release is newest at each pull, so you no longer choose when to
upgrade. What changed in each release is in the [changelog](../CHANGELOG.md).

## Recovering the only admin

**Keep the first admin's password.** A forgotten password is reset with another admin's
approval, so a library with exactly one admin cannot reset that admin's from inside the
app. The way back is a shell in the container:

```bash
docker exec -it endpaper python -m recover <username>
```

`endpaper` is the container's name in the shipped compose file; use yours if it differs.
The command asks for the new password twice on standard input, never on the command line,
and holds it to the same length rules as the sign up form. It signs out every session and
every KOReader device on that account. It refuses an account a directory authenticates,
whose password is held there.

It needs no new capability: whoever can run a command in the container can already read
the database.
