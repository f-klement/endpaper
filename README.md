# Endpaper

[![license](https://img.shields.io/github/license/f-klement/endpaper)](LICENSE)
[![release](https://img.shields.io/github/v/tag/f-klement/endpaper?label=release)](https://github.com/f-klement/endpaper/tags)
[![docker hub](https://img.shields.io/docker/v/fklement/endpaper?label=docker%20hub&logo=docker)](https://hub.docker.com/r/fklement/endpaper)
[![docker pulls](https://img.shields.io/docker/pulls/fklement/endpaper)](https://hub.docker.com/r/fklement/endpaper)
![languages](https://img.shields.io/badge/languages-DE%20%7C%20EN-blue)
[![Ko-fi](https://img.shields.io/badge/Ko--fi-buy%20me%20a%20coffee-FF5E5B?logo=kofi&logoColor=white)](https://ko-fi.com/fklement)

A self-hosted catalogue for the books you share.

Built for a household's shelves and for the library or archive that has outgrown a
spreadsheet. Scan a barcode and get a real bibliographic record, or point it at a folder
of ebooks and let it draft the rows from them. Endpaper tracks who has which book across
the people and places that share it.

If you find Endpaper useful, you can offer me a coffee. It helps pay for the public server
that lets two copies of Endpaper reach each other. Every feature is free either way.

## Motivation

**A book that has been read once goes back on a shelf and stops being a book anybody reads.**
Most of a household's library is like that: finished, kept because it was good, and unseen
by everybody who might want it next. The people who would most enjoy a particular book are
often in the same building, street or group of friends, and none of them knows it is there.

Catalogue what you own once, and the question "does anybody have a copy of this" has an
answer, as does the question of what is on somebody else's shelf that you would never have
looked for. Lending is tracked because what stops people lending a book is not generosity
but forgetting who has it.

It is self hosted for the same reason. A record of what you read is not something to hand to
a company, and nothing here needs an account with anybody. Private books stay private, and
sharing is a choice made per book rather than a setting you forget.

## Quick start

Run the published image; there is nothing to clone or build:

```bash
curl -O https://raw.githubusercontent.com/f-klement/endpaper/main/docker-compose.deploy.yml
# set SECRET_KEY to 32 or more random characters (openssl rand -hex 32): it signs the login tokens
mkdir -p data
docker compose -f docker-compose.deploy.yml up -d
```

Create `data` before the first start, because the container runs as uid 1000 and a
directory Docker creates for the mount belongs to root.
[Install](docs/configuration.md#install) covers an account that is not uid 1000.

Then open port 8000 on that host in a browser. **The first account you register becomes the
admin**, so register it before anybody else can reach the port. A phone's camera, and so the
barcode scanner, needs HTTPS: [Before you expose it](docs/configuration.md#before-you-expose-it).

The compose file pins the image by digest, so it stays on one release until you change its
`image:` line: [Upgrading](docs/configuration.md#upgrading). Building from source, the image
tags and every environment variable are in [the configuration reference](docs/configuration.md).

## Features

- **Barcode scanning** with a phone camera, or type the ISBN.
- **Records from the catalogue sources**, asked in an order you choose, with the cover stored here
  rather than linked from somebody else's server.
- **Bringing a library in** from Goodreads, LibraryThing, StoryGraph, Libib, Openreads,
  Calibre or MARC records, or from a folder of ebook files that are read in your browser and
  never uploaded.
- **Private or shared, decided per book.** A private book is invisible to everybody else, in
  listings, in search, in statistics and by guessing its address.
- **Reading status, ratings, notes, quotes and highlights**, each member's own.
- **Lending**: who has which copy and until when, with overdue reminders by email, Telegram
  or a signed webhook. A borrower needs no account.
- **More than one copy** of a title, each with its own shelf, condition and loan.
- **Finding things**: search and filters, a cover grid, a dense list or a table, author
  pages, series, collections, tags and custom fields.
- **Library mode and a public catalogue**, both off by default, with SRU for other
  libraries' software.
- **Sign in** with local accounts, against an LDAP directory, or behind an authenticating
  reverse proxy.
- **Backup and restore** of the whole library, covers included, from Settings.
- **Installable on a phone** as a progressive web app, with no app store involved.
- **German and English** throughout the interface.

**The complete list, including what Endpaper deliberately does not do (no offline mode, no
Apple build, no circulation desk), is [`docs/featurelist.md`](docs/featurelist.md).** Read
it before you install.

## Documentation

| Document | For |
|---|---|
| [The handbook](docs/handbook.md) | Using it, task by task: first for members, then for admins |
| [The configuration reference](docs/configuration.md) | Installing and running it: every environment variable, the database, sign in, backups, upgrading, recovery |
| [The feature list](docs/featurelist.md) | Whether it does something, and what it deliberately does not do |
| [The glossary](GLOSSARY.md) | The words the app and these documents use |
| [The developer docs](docs/README.md) | Changing it: architecture, data model, API, security, testing |
| [The changelog](CHANGELOG.md) | What changed in each release |

## Local development

Run two processes in separate terminals: the API on `:8000`, and the Vite dev server on
`:5173`, which proxies `/api`, `/auth` and `/covers` to the API.

**Backend**, with [uv](https://docs.astral.sh/uv/) 0.9.17 or later (an older uv cannot read
`backend/uv.toml` and stops on every command) and Python 3.14:
```bash
cd backend
uv sync                       # creates .venv and installs from uv.lock
DATA_DIR=./data uv run uvicorn main:app --reload
```
`DATA_DIR` is where the SQLite file and uploaded covers live. It defaults to `/app/data`
wherever `/app` exists, as in the container, and to `./data` otherwise.
The OpenAPI schema is at `http://localhost:8000/openapi.json`, for a signed in member only:
send the token as `Authorization: Bearer <token>`.

**Frontend**, with [Bun](https://bun.com) 1.5, whose `bun check` is the type check:
```bash
cd frontend
bun install
bun run dev
```

`bun install` screens every incoming package through Bun's security scanner
(`frontend/bunfig.toml`) before any package code runs, and a critical finding stops the
install.

**Testing.** Both suites refuse to start unless `ENDPAPER_SUITE_SANCTIONED` is `1`, and
neither touches the network. [`docs/testing.md`](docs/testing.md#running) says why and how to
run them.

## Architecture

One Docker container: FastAPI (Python 3.14) serves the REST API and the compiled React 19
PWA. Storage is SQLite by default, or Postgres. [`docs/architecture.md`](docs/architecture.md)
describes the pieces, the catalogue lookup and the build, with diagrams.

## Contributing

Bug reports, questions and patches are welcome. **For anything larger than a small fix, open
an issue first**: the reason behind a surprising choice is usually written down, and reading
it is cheaper than rediscovering it.

Before proposing a change, run the suites and linters that [`docs/testing.md`](docs/testing.md)
lists. A change that ignores these conventions will be sent back:

- **Tests mirror the source tree and never sit beside the file they test**:
  [`docs/testing.md`](docs/testing.md).
- **Every query that returns or counts books goes through `backend/shelf.py`.** Skipping it
  leaks private books with a 200 and no error: [the privacy rule](docs/data-model.md#the-privacy-rule).
- **Write tersely, and explain why rather than what.** A comment that guards a trap says what
  breaks if it is removed.
- **No dashes as punctuation.** Use a colon, a comma or a full stop. A test enforces it.

**Read [`docs/decisions.md`](docs/decisions.md) before changing something that looks wrong.**
Much of what looks odd here is odd on purpose, and the register says why.

## License

MIT. The full text is in [`LICENSE`](LICENSE).
