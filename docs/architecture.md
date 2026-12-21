# Architecture

Endpaper ships as one container. Inside it, one FastAPI process serves the JSON API and the
compiled React app from the same port, keeps its data in SQLite or Postgres, and keeps cover
images on disk under `DATA_DIR`. It reaches the internet only when someone asks it to, for
catalogue lookups, covers, OPDS servers, Readwise and an admin's "Send now" digest, and on two
hourly timers, for the overdue digest and the Readwise pull. Beyond those it connects only to
the servers its settings name: a Postgres database, an LDAP directory and a mail server.

Who it is for, what it does and how to install it are in the [README](../README.md); every
setting is in [configuration.md](configuration.md). This page is for changing it. It starts
with two pictures of the whole and then goes deeper one part at a time.

**System context.** What talks to the container, and what it talks to.

```mermaid
flowchart LR
  subgraph clients ["Inbound"]
    browser["Browser or installed PWA"]
    koreader["KOReader, progress sync"]
    readers["Reader apps, the OPDS feed of file loans"]
    library["Library clients, SRU"]
    proxy["Reverse proxy, optionally asserting identity"]
  end
  subgraph container ["The Endpaper container"]
    app["One FastAPI process"]
  end
  subgraph stores ["State"]
    db["SQLite file in DATA_DIR, or a Postgres server"]
    data["DATA_DIR: covers, the login background, the welcome images"]
  end
  subgraph outbound ["Outbound"]
    catalogues["National catalogues, Open Library, Google Books"]
    opds["The household's OPDS servers"]
    directory["LDAP directory"]
    channels["Mail, Telegram, a webhook"]
    readwise["Readwise"]
    lcp["The library's Readium LCP servers"]
  end
  browser --> proxy
  koreader --> proxy
  readers --> proxy
  library --> proxy
  proxy --> app
  app --> db
  app --> data
  app --> catalogues
  app --> opds
  app --> directory
  app --> channels
  app --> readwise
  app --> lcp
```

The reverse proxy is optional for a LAN install and required for anything exposed: the
container serves plain HTTP. Under proxy sign in it is also what says who the member is.

**Inside the container.** The order things are registered in `main.py` is the order a
request meets them, and the order is load bearing.

```mermaid
flowchart TB
  request["A request on port 8000"]
  middleware["Middleware: CORS when set, security headers, body size limit, unhandled errors"]
  routers["Routers: the API, KOReader sync, the reader feed, SRU, the public catalogue, health"]
  fallback["Fallback router: JSON 404 for unknown API paths"]
  covers["Cover router"]
  spa["The compiled app, mounted last"]
  tickers["Two tickers: overdue digest, Readwise pull"]
  shelf["Shelf: every query over many Books but the backup and the digest"]
  pipeline["The catalogue lookup"]
  database["Database"]
  request --> middleware --> routers
  middleware --> fallback
  middleware --> covers
  middleware --> spa
  routers --> shelf --> database
  routers --> pipeline
  tickers --> database
```

## Contents

- [A request, end to end](#a-request-end-to-end)
- [The components](#the-components)
- [Which way imports point](#which-way-imports-point)
- [The privacy rule as a seam](#the-privacy-rule-as-a-seam)
- [The catalogue lookup](#the-catalogue-lookup)
- [Imports and files](#imports-and-files)
- [Identity and sessions](#identity-and-sessions)
- [Startup and migrations](#startup-and-migrations)
- [State and persistence](#state-and-persistence)
- [Outbound work](#outbound-work)
- [Development runs as two processes](#development-runs-as-two-processes)
- [The build and the image](#the-build-and-the-image)
- [Query cost](#query-cost)
- [Error responses](#error-responses)
- [Decisions taken in the code](#decisions-taken-in-the-code)
- [Testing and CI](#testing-and-ci)

## A request, end to end

One member opening one book, `GET /api/books/{book_id}`, passes every layer a request can
pass.

```mermaid
sequenceDiagram
  participant B as Browser
  participant L as logs.RequestLog
  participant M as Middleware
  participant R as routers/books.py get_book
  participant D as dependencies.book_for_read
  participant A as auth.get_current_user
  participant S as Shelf
  participant Z as serialisation.book_to_out
  participant E as errors
  B->>L: GET with a bearer token
  L->>M: opens the log context with the request id
  M->>R: refuse_a_nul has run, as every route's first dependency
  R->>D: resolve BookForRead
  D->>A: who is asking
  A-->>D: the member, bound to the log context, or 401
  D->>S: Shelf.seen_by(member).where(id).first()
  alt absent, private to someone else, or trashed
    S-->>D: None
    D->>E: 404 Book not found
    E-->>B: JSON, or the HTML error page for a navigation
  else visible
    S-->>D: the Book
    D-->>R: the Book
    R->>Z: book_to_out
    Z-->>R: BookOut, with the viewer's own fields batched
    R-->>B: 200 JSON
  end
  Note over L: one request.completed record, and X-Request-ID on the answer
```

**A book the member may not see answers exactly as a book that does not exist**, 404 with
the same detail, because a 403 would confirm that the id is taken. `dependencies._not_found`
holds that rule. A route resolves a book id through one of the `BookFor...` dependencies,
and each of them starts from a Shelf.

The Starlette middleware order is in `main.py` beside each `add_middleware`: the unhandled
error answer is added first, so it sits innermost and answers a route's exception before the
server sees it, and the body size limit sits just outside it so a refusal still carries the
security headers. The request log is added last, so it sits outermost: every record the request causes carries its
context, and its duration is what the caller waited.

## The components

The backend is flat modules under `backend/`, plus `routers/` and the `schemas/` package. A module is named for the one question it answers, and its docstring says
which. The layers group them:

| Layer | What it holds |
|---|---|
| App | `main.py` builds the app object; `middleware.py`; `recover.py`, the one command line entry point |
| Routers | one module per area of the API. A router declares routes and their refusals, resolves the caller and the book, and calls down. It holds no query over many Books |
| Request support | `dependencies.py` (who is asking, which book, pagination) and `serialisation.py` (rows to payloads) |
| Identity | accounts, sessions and the three sign in backends |
| Protocols and notifications | what speaks a protocol other than this API: the SRU server, KOReader sync, the OPDS and Readwise readers, the OAI-PMH harvester, the overdue digest and mail |
| Imports and files | applying a parsed export, reading one service's export, backup and restore, the covers directory, and label sheets and pickup slips drawn as a PDF |
| Domain | the rules about Books, Members and their records: the Shelf, reading status, lending, merging two Books, tags, categories, classifications, custom fields, highlights, and the print queue (`printing.py`, which imports `lending.py` and `shelf.py` to read what a job prints, `slips.py` to lay a slip out, and `settings_store.py` for the switches that queue a job unasked; `lending.py` imports it back to queue the slip of each pickup it files) |
| Settings | runtime settings and sealed catalogue logins |
| Catalogue | asking outside catalogues: targets as data, the order, the fetch, the decoders and the record type |
| Contracts | `schemas/`, the request and response models, one module per domain |
| Foundations | configuration, the database, migrations, the models, errors, rate limits, closed value sets, and pure rules with no database such as ISBNs and Dewey numbers |

The frontend follows one shape per page. `src/app/` is the shell: routing, providers, the top
bar. `src/pages/<Page>/` holds `index.ts`, the page, its `hooks.ts`, its types and its own
components. **Only a page's `hooks.ts` calls the API**, through the client in
`src/api/generated/`, which is generated from the backend's OpenAPI schema and committed.
`src/components/` holds general components that know nothing about books, `src/lib/` pure
helpers with no React, and `src/i18n/` the English catalogue and its German translation.
[frontend.md](frontend.md) is the long version.

The pages, read from `src/pages/`:

<!-- pages: begin -->
- [`AppearancePage`](../frontend/src/pages/AppearancePage)
- [`AuthorsPage`](../frontend/src/pages/AuthorsPage)
- [`BookDetail`](../frontend/src/pages/BookDetail)
- [`CashUpPage`](../frontend/src/pages/CashUpPage)
- [`CollectionsPage`](../frontend/src/pages/CollectionsPage)
- [`DeskPage`](../frontend/src/pages/DeskPage)
- [`DeviceLandingPage`](../frontend/src/pages/DeviceLandingPage)
- [`DuplicatesPage`](../frontend/src/pages/DuplicatesPage)
- [`FirstRunPage`](../frontend/src/pages/FirstRunPage)
- [`Home`](../frontend/src/pages/Home)
- [`LibraryStatisticsPage`](../frontend/src/pages/LibraryStatisticsPage)
- [`LoansPage`](../frontend/src/pages/LoansPage)
- [`LoginPage`](../frontend/src/pages/LoginPage)
- [`MaintainPage`](../frontend/src/pages/MaintainPage)
- [`OverduePage`](../frontend/src/pages/OverduePage)
- [`PatronJoinPage`](../frontend/src/pages/PatronJoinPage)
- [`PatronOpenAthensPage`](../frontend/src/pages/PatronOpenAthensPage)
- [`PatronPage`](../frontend/src/pages/PatronPage)
- [`PatronResetPage`](../frontend/src/pages/PatronResetPage)
- [`PatronsPage`](../frontend/src/pages/PatronsPage)
- [`PickupsPage`](../frontend/src/pages/PickupsPage)
- [`PrintQueue`](../frontend/src/pages/PrintQueue)
- [`PublicCataloguePage`](../frontend/src/pages/PublicCataloguePage)
- [`QuotesPage`](../frontend/src/pages/QuotesPage)
- [`ScanPage`](../frontend/src/pages/ScanPage)
- [`SeriesPage`](../frontend/src/pages/SeriesPage)
- [`SettingsPage`](../frontend/src/pages/SettingsPage)
- [`StationPage`](../frontend/src/pages/StationPage)
- [`StatsPage`](../frontend/src/pages/StatsPage)
- [`StocktakePage`](../frontend/src/pages/StocktakePage)
- [`TrashPage`](../frontend/src/pages/TrashPage)
- [`VisitPage`](../frontend/src/pages/VisitPage)
- [`YearlyReturnPage`](../frontend/src/pages/YearlyReturnPage)
- [`errors`](../frontend/src/pages/errors)
<!-- pages: end -->

### Every backend module

Generated from each module's docstring, its first paragraph. A module added without a row
here fails the test suite on the push that adds it; a row that no longer matches its
docstring is refused when a release is tagged. `migrations/`, `scripts/` and `tests/` are not
listed.

<!-- inventory: begin -->
| Layer | Module | What it is |
|---|---|---|
| App | [`main.py`](../backend/main.py) | The FastAPI application: startup and seeding, the middleware and routers it mounts, the health check, and the frontend it serves. |
| App | [`middleware.py`](../backend/middleware.py) | Response headers that constrain what a browser will do with our pages. |
| App | [`recover.py`](../backend/recover.py) | Set a password from the container's command line. |
| Routers | [`routers/added_catalogues.py`](../backend/routers/added_catalogues.py) | The catalogues an admin typed: the list, adding one, switching it on or off, removing it. |
| Routers | [`routers/auth.py`](../backend/routers/auth.py) | Signing in and out, registration, password resets, address verification and switching accounts. |
| Routers | [`routers/backup.py`](../backend/routers/backup.py) | Downloading the whole catalogue, and putting one back. |
| Routers | [`routers/books.py`](../backend/routers/books.py) | The book routes: listing, adding and editing, the trash, merging duplicates, lookup and search, exports, tags, custom fields, notes, series and authors. |
| Routers | [`routers/collections.py`](../backend/routers/collections.py) | Named parts of the shelf: physical and ebook, kept and sold, yours and mine. |
| Routers | [`routers/covers.py`](../backend/routers/covers.py) | Uploaded cover images, served only to members allowed to see the book. |
| Routers | [`routers/digital_copies.py`](../backend/routers/digital_copies.py) | The admin's editor for the files library mode may lend: where each is in the lending store, and the rights basis it is lent on. `digital_copies.py` holds the rules. |
| Routers | [`routers/digital_loans.py`](../backend/routers/digital_loans.py) | Loans of the files library mode lends: borrowing, giving back early, the borrower's own list, the staff's list, and the loan period. `digital_loans.py` holds the rules. |
| Routers | [`routers/fees.py`](../backend/routers/fees.py) | Fees: the settings, the patron categories and the rules an admin sets. `fees.py` holds the rules and the ledger; this is their admin's editor, and the desk's door to a patron's bill: paying, waiving, charging by hand, charging the card fee, voiding, the receipt, refunds and the fee log. |
| Routers | [`routers/imports.py`](../backend/routers/imports.py) | Bulk import from other services. |
| Routers | [`routers/kosync.py`](../backend/routers/kosync.py) | KOReader's progress sync: the device protocol, and the member's screens for it. |
| Routers | [`routers/labels.py`](../backend/routers/labels.py) | Spine and item labels for the copies a member selected: the plan and the PDF, and the sheets and printers a library keeps for them. |
| Routers | [`routers/lcp.py`](../backend/routers/lcp.py) | The library's Readium LCP servers: their settings, a test of them, and the link from a lendable file to the content its encryption is held by. |
| Routers | [`routers/library.py`](../backend/routers/library.py) | The library's name, its opening hours and its legal pages: the admin's editors, and the reads anybody may make while library mode is on. |
| Routers | [`routers/loans.py`](../backend/routers/loans.py) | Lending: lending a book, returning it, and the overdue lists and reminders. |
| Routers | [`routers/mail_texts.py`](../backend/routers/mail_texts.py) | The admin's routes over the texts the server sends (ticket 920). |
| Routers | [`routers/news.py`](../backend/routers/news.py) | Library news: the admin's editor, and the one read both reader doors share (ticket 884). |
| Routers | [`routers/oai.py`](../backend/routers/oai.py) | The OAI-PMH base URL: one route, and the two gates in front of it. |
| Routers | [`routers/opds.py`](../backend/routers/opds.py) | The household's own OPDS servers: configuring them, and syncing what they hold. |
| Routers | [`routers/open_access.py`](../backend/routers/open_access.py) | An admin's run of open access offers over the library, and the accepting of them. |
| Routers | [`routers/openathens.py`](../backend/routers/openathens.py) | The library's OpenAthens connector: the admin's settings, and a patron's session. |
| Routers | [`routers/patron.py`](../backend/routers/patron.py) | A patron's own door: joining with the desk's invite, signing in, and what a session reaches. |
| Routers | [`routers/patron_validation.py`](../backend/routers/patron_validation.py) | The patron validation door: EZproxy asks whether a patron is valid, and an admin names its callers. |
| Routers | [`routers/patrons.py`](../backend/routers/patrons.py) | Patrons: the admin's register of borrowers who are not members, and the member's search at the desk. |
| Routers | [`routers/printing.py`](../backend/routers/printing.py) | The print queue's doors: each role's layout and holders for an admin, route (a) for a member, and *Send to the label printer*. |
| Routers | [`routers/public.py`](../backend/routers/public.py) | The catalogue as a reader with no account sees it. |
| Routers | [`routers/purchase_suggestions.py`](../backend/routers/purchase_suggestions.py) | Patrons' suggestions of a title to buy, as staff read and decide them (ticket 879, Q401). |
| Routers | [`routers/reader_apps.py`](../backend/routers/reader_apps.py) | The OPDS 2.0 feed for a member's reader apps: their loans, the files they may borrow, a borrow, a download, and an LCP licence. `reader_feed.py` holds what each document says and who is asking. |
| Routers | [`routers/readwise.py`](../backend/routers/readwise.py) | A member's Readwise token and their pull, behind the ordinary session. |
| Routers | [`routers/record_reports.py`](../backend/routers/record_reports.py) | Patrons' reports of a problem with a record, as staff read and clear them (ticket 887). |
| Routers | [`routers/record_sets.py`](../backend/routers/record_sets.py) | Vendor record sets: an admin's sets and the loads of their files (ticket 896). |
| Routers | [`routers/settings.py`](../backend/routers/settings.py) | *No module docstring.* |
| Routers | [`routers/sru.py`](../backend/routers/sru.py) | The SRU base URL: one route, and everything it has to pass first. |
| Routers | [`routers/stations.py`](../backend/routers/stations.py) | Joined devices: the admin's list, showing a code, revoking, and each device's side. |
| Routers | [`routers/statistics.py`](../backend/routers/statistics.py) | The library statistics page's API, in library mode only. |
| Routers | [`routers/stats.py`](../backend/routers/stats.py) | A member's reading statistics, over the books that member can see. |
| Routers | [`routers/stocktakes.py`](../backend/routers/stocktakes.py) | Stocktaking: walk one shelf location or one collection and learn what is missing, misfiled or unknown. |
| Routers | [`routers/users.py`](../backend/routers/users.py) | Members: the list, test accounts, each member's appearance, email and security, and the admin's reset and verification queues. |
| Routers | [`routers/visit.py`](../backend/routers/visit.py) | The catalogue as a reader standing in the library sees it (ticket 825). |
| Routers | [`routers/welcome.py`](../backend/routers/welcome.py) | The Lectern's welcome screen: the admin's editor, and the read anybody may make while library mode is on. |
| Request support | [`dependencies.py`](../backend/dependencies.py) | Reusable request dependencies: book access control, pagination, the library mode gate, and the NUL refusal every published route takes. |
| Request support | [`serialisation.py`](../backend/serialisation.py) | Turning ORM rows into the payloads the API returns. |
| Identity | [`accounts.py`](../backend/accounts.py) | The account lifecycle: proving an address, and getting back in. |
| Identity | [`auth.py`](../backend/auth.py) | Passwords and tokens: hashing, the session, cover, station, patron and door counter tokens, and the dependencies that resolve the signed in member. |
| Identity | [`auth_backends.py`](../backend/auth_backends.py) | Where "who is this?" gets answered. |
| Identity | [`patron_access.py`](../backend/patron_access.py) | Patron accounts: the invite, redeeming it, signing in, a forgotten password, the validation door, SIP2. |
| Identity | [`stations.py`](../backend/stations.py) | Joined devices, scanning stations and Lecterns: showing a code, redeeming it, revoking one. |
| Protocols and notifications | [`due_calendar.py`](../backend/due_calendar.py) | A patron's due dates as an iCalendar document (RFC 5545), for a calendar app to subscribe to. |
| Protocols and notifications | [`harvester.py`](../backend/harvester.py) | The OAI-PMH harvester: another repository's records, read in as a bulk import. |
| Protocols and notifications | [`kosync.py`](../backend/kosync.py) | KOReader's progress sync, served from this library. |
| Protocols and notifications | [`lcp.py`](../backend/lcp.py) | The client for a library's own Readium LCP servers, behind a seam, and its settings. |
| Protocols and notifications | [`lcp_licences.py`](../backend/lcp_licences.py) | A Readium LCP licence per loan, and the passphrase a member's licences open with. |
| Protocols and notifications | [`mail_text.py`](../backend/mail_text.py) | The words of every message the server writes to a person, in each language the app speaks. |
| Protocols and notifications | [`mailer.py`](../backend/mailer.py) | Sending one mail, over SMTP, with the refusals that belong to that transport. |
| Protocols and notifications | [`notifications.py`](../backend/notifications.py) | Chasing overdue loans, by sending one digest on every channel that is on, and paging the admins on the same channels. |
| Protocols and notifications | [`oai.py`](../backend/oai.py) | OAI-PMH, served: an aggregator harvests the published catalogue by date. |
| Protocols and notifications | [`opds.py`](../backend/opds.py) | One reader for the self hosted OPDS servers, and it runs here rather than in the browser. |
| Protocols and notifications | [`openathens.py`](../backend/openathens.py) | Signing a library's patrons in to OpenAthens, by its API connector, behind a seam. |
| Protocols and notifications | [`reader_feed.py`](../backend/reader_feed.py) | The OPDS 2.0 feed a member's reader app reads: their file loans, and the files they may borrow, each with its availability. |
| Protocols and notifications | [`readwise.py`](../backend/readwise.py) | Pulling a member's Readwise highlights into `highlights`, and nothing back. |
| Protocols and notifications | [`reports.py`](../backend/reports.py) | The scheduled report mail: three reports an admin opts in to, sent on the hourly ticker. |
| Protocols and notifications | [`sip2.py`](../backend/sip2.py) | SIP2, the validation subset: login, patron status and patron information, as pure functions over one line. |
| Protocols and notifications | [`sip2_listener.py`](../backend/sip2_listener.py) | The SIP2 listener: TLS on its own port, one `sip2.Session` a connection, and every bound on them. |
| Protocols and notifications | [`sru.py`](../backend/sru.py) | SRU, served rather than consumed, which is the other direction from `targets.py`. |
| Imports and files | [`backup.py`](../backend/backup.py) | Taking the whole catalogue out, and putting it back. |
| Imports and files | [`cover_store.py`](../backend/cover_store.py) | The covers directory, and the only door into it. |
| Imports and files | [`csv_import.py`](../backend/csv_import.py) | Reading a library export from any of the services people leave. |
| Imports and files | [`import_readers.py`](../backend/import_readers.py) | What an import reader is, and it is never told how the file arrived. |
| Imports and files | [`importing.py`](../backend/importing.py) | Applying a parsed export to a Library: the half of importing that writes. |
| Imports and files | [`labels.py`](../backend/labels.py) | Spine and item labels and library cards: where each one goes on a sheet, and the sheet as a PDF. |
| Imports and files | [`letters.py`](../backend/letters.py) | Printed letters: the overdue notice on paper, laid out for a window envelope. |
| Imports and files | [`patron_import.py`](../backend/patron_import.py) | Patron import (ticket 862 phase 2): a CSV of patrons from another library system, each row registered as the registration form registers one. |
| Imports and files | [`record_sets.py`](../backend/record_sets.py) | Vendor record sets: a set's own row, and a load of its file in steps (ticket 896). |
| Imports and files | [`scheduled_backups.py`](../backend/scheduled_backups.py) | The daily archive the server takes of itself, the newest seven kept, and how old the newest is. |
| Imports and files | [`slips.py`](../backend/slips.py) | Pickup slips: where each one goes on a sheet, what it carries, and the sheets as a PDF. |
| Imports and files | [`uploads.py`](../backend/uploads.py) | Validation for uploaded images, and the two ways bytes reach a file. |
| Imports and files | [`welcome.py`](../backend/welcome.py) | The Lectern's welcome screen: its settings row, its images in order, and the sweep of files no entry names. |
| Domain | [`added.py`](../backend/added.py) | The catalogues an admin typed, and how they reach a request's plan. |
| Domain | [`ageing.py`](../backend/ageing.py) | A copy leaves a collection by itself after so many days. |
| Domain | [`analytics.py`](../backend/analytics.py) | What every library statistic means, and the one module that reads them. |
| Domain | [`authorship.py`](../backend/authorship.py) | Who wrote what: the half of author identity that touches the database. |
| Domain | [`book_columns.py`](../backend/book_columns.py) | What each column of a Book is about, for every writer that needs a set of them. |
| Domain | [`catalogue_access.py`](../backend/catalogue_access.py) | Whether this Library may ask an outside catalogue, and what a Member is told if not. |
| Domain | [`circulation.py`](../backend/circulation.py) | The circulation desk's rules: which copies a scan names, the loan terms, and how long loan history is kept. |
| Domain | [`classification_schemes.py`](../backend/classification_schemes.py) | The classification schemes a library's headings may quote, as rows. |
| Domain | [`classifications.py`](../backend/classifications.py) | The classifications table: what may be written to it, and how much. |
| Domain | [`custom_fields.py`](../backend/custom_fields.py) | The facts a Library keeps about its Books that this schema does not know. |
| Domain | [`desk_holds.py`](../backend/desk_holds.py) | The desk hold code: a patron's record handing that patron to one phone or station (Q137). |
| Domain | [`digital_copies.py`](../backend/digital_copies.py) | The files library mode may lend: where the server reads each one, its rights basis, and how many may borrow it at once. |
| Domain | [`digital_loans.py`](../backend/digital_loans.py) | Loans of the files library mode lends: borrowing one, giving it back early, and its end. |
| Domain | [`disclosure.py`](../backend/disclosure.py) | Who may be told a Library wide vocabulary entry exists, for any vocabulary. |
| Domain | [`evidence.py`](../backend/evidence.py) | Applying outside evidence to a Book that already exists, under a named policy. |
| Domain | [`fees.py`](../backend/fees.py) | Overdue fees: which rule a loan follows, what a late return owes, and the rule writes. |
| Domain | [`fields.py`](../backend/fields.py) | Which of the Library's own fields one Member may be told exist, and which they may name by id. |
| Domain | [`file_references.py`](../backend/file_references.py) | What one look at a file may write to its reference, and which Books hold a file. |
| Domain | [`folding.py`](../backend/folding.py) | What becomes of everything pointing at a Book when two Books turn out to be one. |
| Domain | [`forks.py`](../backend/forks.py) | A library's forks of seeded catalogue sources, and how they reach a request's plan. |
| Domain | [`harvest.py`](../backend/harvest.py) | What a harvester can see change: the OAI-PMH datestamp and the tombstone. |
| Domain | [`highlights.py`](../backend/highlights.py) | The highlight ledger: what every source's import does once it has a key. |
| Domain | [`identifiers.py`](../backend/identifiers.py) | The `book_identifiers` table: what may be written to it, and how much. |
| Domain | [`koreader_highlights.py`](../backend/koreader_highlights.py) | A KOReader sidecar's highlights as the ledger's marks: how each is keyed. |
| Domain | [`lending.py`](../backend/lending.py) | The lending desk: which Loans a reader may see, when one closes, and what a Loan is at a given moment. |
| Domain | [`lifecycle.py`](../backend/lifecycle.py) | The patron lifecycle: a lapsed patron is locked, then anonymised, then deleted. |
| Domain | [`marking.py`](../backend/marking.py) | The marks a lent file carries: the copy of an EPUB or a PDF a delivery streams, with its loan's opaque mark written into it on the fly. |
| Domain | [`patrons.py`](../backend/patrons.py) | Patrons: finding one, issuing and replacing their card, and erasing one so that no loan keeps their name. |
| Domain | [`pending_headings.py`](../backend/pending_headings.py) | A harvest's headings, held on the Book until an admin confirms or discards them. |
| Domain | [`printing.py`](../backend/printing.py) | The print queue: every `print_jobs` row, each role's layout and the printers holding it. |
| Domain | [`reading.py`](../backend/reading.py) | One Member's reading of the Books in this Library, and the only place a `user_books` row is read or written. |
| Domain | [`recognition.py`](../backend/recognition.py) | Which existing Book a record is, as one Member sees it. |
| Domain | [`registry.py`](../backend/registry.py) | The curated catalogue registry this build ships, what picking an entry writes, and the picks a lookup plan asks at its tail. |
| Domain | [`roster_log.py`](../backend/roster_log.py) | The history of this library's catalogue configuration: one writer, one reader. |
| Domain | [`shelf.py`](../backend/shelf.py) | Every query that returns or counts many Books, and the only place the privacy predicate is applied. |
| Domain | [`shelving.py`](../backend/shelving.py) | Which named parts of the shelf one Member may be told exist, and which they may file a Book into. |
| Domain | [`snapshots.py`](../backend/snapshots.py) | The month end snapshots: what the library held, who was on its register, the hours it kept and what it was owed, at each month end. |
| Domain | [`staff_log.py`](../backend/staff_log.py) | The staff action log: who changed what about a patron, a loan or a setting, and when, with the value before and after (ticket 890, owners Q404 and Q406). |
| Domain | [`stocktaking.py`](../backend/stocktaking.py) | What a stocktake found: the shelf as catalogued against the shelf as walked. |
| Domain | [`tags.py`](../backend/tags.py) | Deciding a tag from a name, how many one Book may carry, and who may be told one exists. |
| Domain | [`tallies.py`](../backend/tallies.py) | The library statistics' event counts: the only writer of the tally tables. |
| Domain | [`visits.py`](../backend/visits.py) | Visits counted at the door: the only writer of `visit_days` and `visit_months`. |
| Domain | [`vocabulary_copy.py`](../backend/vocabulary_copy.py) | The local copy of each declared subject vocabulary: filled in the background, read by exact label. |
| Domain | [`yearly_return.py`](../backend/yearly_return.py) | The yearly returns: the German library statistics (DBS) and the ISO 2789 core sheet (owner, Q219 B). |
| Settings | [`credentials.py`](../backend/credentials.py) | A login at somebody else's catalogue: sealed at rest, bound to one origin. |
| Settings | [`settings_store.py`](../backend/settings_store.py) | Admin-editable settings that survive a restart. |
| Catalogue | [`authority.py`](../backend/authority.py) | The authority files, read for a person rather than for a book. |
| Catalogue | [`bibliographic.py`](../backend/bibliographic.py) | What a bibliographic value means, whatever serialisation carried it. |
| Catalogue | [`catalogue.py`](../backend/catalogue.py) | What an outside catalogue asserted about one book, as a type rather than a dict. |
| Catalogue | [`covers.py`](../backend/covers.py) | Finding a cover that actually exists. |
| Catalogue | [`decoders.py`](../backend/decoders.py) | What a decoder is, and it is never told how the bytes arrived. |
| Catalogue | [`fetch.py`](../backend/fetch.py) | One door for the catalogue requests this app makes, and every bound on them. |
| Catalogue | [`google_books.py`](../backend/google_books.py) | Metadata enrichment from the Google Books API. |
| Catalogue | [`iso2709.py`](../backend/iso2709.py) | ISO 2709 MARC files: framed and checked here, converted to MARCXML by libyaz. |
| Catalogue | [`iso2709_yaz.py`](../backend/iso2709_yaz.py) | The ISO 2709 converter: a `ctypes` binding to YAZ's MARC code in the `libyaz` the image ships. |
| Catalogue | [`marc.py`](../backend/marc.py) | MARC21 records in and out, as pure functions over bytes. |
| Catalogue | [`marc_fields.py`](../backend/marc_fields.py) | How MARC21 spells a bibliographic value, and nothing about where it came from. |
| Catalogue | [`metadata.py`](../backend/metadata.py) | Turning a scanned ISBN into a book, across several catalogues. |
| Catalogue | [`open_access.py`](../backend/open_access.py) | Open access copies of a held book: Crossref for its DOI, Unpaywall for a free copy. |
| Catalogue | [`sources.py`](../backend/sources.py) | Which catalogues are asked about a book, and in what order. |
| Catalogue | [`targets.py`](../backend/targets.py) | One catalogue target as data: where it is, how it is asked, what reads it back. |
| Catalogue | [`vocabularies.py`](../backend/vocabularies.py) | The subject vocabularies this application knows, as ADR 0009 declares them. |
| Catalogue | [`vocabulary_dumps.py`](../backend/vocabulary_dumps.py) | Turning a vocabulary's upstream release into its JSON Lines data file. |
| Catalogue | [`xml_parse.py`](../backend/xml_parse.py) | What turning a stranger's XML into a tree may cost, and the one builder that holds it. |
| Catalogue | [`z3950.py`](../backend/z3950.py) | One door for the Z39.50 requests this app makes, and every bound on them. |
| Catalogue | [`z3950_yaz.py`](../backend/z3950_yaz.py) | The Z39.50 client: a `ctypes` binding to the ZOOM C API in the `libyaz` the image ships. |
| Contracts | [`schemas/`](../backend/schemas/) | Request and response contracts. |
| Foundations | [`accession.py`](../backend/accession.py) | The accession number: the code that names one physical copy, and its rules. |
| Foundations | [`authors.py`](../backend/authors.py) | Who wrote what, read out of one free text column. |
| Foundations | [`categories.py`](../backend/categories.py) | A Book's Categories: the stored form of `books.categories`, its bounds, and the four producer policies. |
| Foundations | [`config.py`](../backend/config.py) | Runtime configuration, resolved from the environment. |
| Foundations | [`database.py`](../backend/database.py) | The engine and the session: connection settings for SQLite and Postgres, per connection setup, and commit and rollback hooks. |
| Foundations | [`ddc.py`](../backend/ddc.py) | The Dewey Decimal Classification, and how a library reads one. |
| Foundations | [`deadline.py`](../backend/deadline.py) | What a deadline is, and the two questions every holder of one asks. |
| Foundations | [`dialect.py`](../backend/dialect.py) | What a rule written in one engine's own SQL IS, once there are two engines. |
| Foundations | [`downloads.py`](../backend/downloads.py) | What makes a response a download rather than a page. |
| Foundations | [`enums.py`](../backend/enums.py) | Closed value sets shared by the ORM, the schemas and the query parameters. |
| Foundations | [`errors.py`](../backend/errors.py) | Error responses, in whichever form the caller can use. |
| Foundations | [`filing.py`](../backend/filing.py) | How a classification scheme's call numbers sort. |
| Foundations | [`identity.py`](../backend/identity.py) | What makes two books the same book. |
| Foundations | [`isbn.py`](../backend/isbn.py) | Parsing, validation and canonicalisation of ISBNs. |
| Foundations | [`libyaz.py`](../backend/libyaz.py) | Where the image's `libyaz` is, how a binding loads it, and what a failed load says. |
| Foundations | [`logs.py`](../backend/logs.py) | What a log record is: one structured shape, the context it was written in, and what it never carries. |
| Foundations | [`logvalues.py`](../backend/logvalues.py) | How much of an untrusted value reaches a log line. |
| Foundations | [`models.py`](../backend/models.py) | The ORM: every table as a SQLAlchemy model, with the constraints the database holds. |
| Foundations | [`money.py`](../backend/money.py) | Money: which currencies a library may charge in, and how many decimals each carries. |
| Foundations | [`openurl.py`](../backend/openurl.py) | OpenURL 1.0 in the KEV form of Z39.88-2004: links out to a library's link resolver, and the referent of a link in, read off its query. |
| Foundations | [`patron_data.py`](../backend/patron_data.py) | What erasure and the export do with every table about a patron. |
| Foundations | [`ratelimit.py`](../backend/ratelimit.py) | Rate limiting for the credential endpoints, bulk import and metadata lookups. |
| Foundations | [`refusals.py`](../backend/refusals.py) | The refusals a route declares in the schema, read off what the route runs. |
| Foundations | [`schema.py`](../backend/schema.py) | Bringing the database up to date at startup. |
<!-- inventory: end -->

## Which way imports point

A layer imports from the layers beneath it. A solid arrow joins each layer to the next one
down. **A dashed arrow is an import that points up**, labelled with how many pairs of modules
make it, and the table under the diagram names each pair: read it before moving either end of
one. Generated from the import statements, function local imports included.

<!-- layers: begin -->
```mermaid
flowchart TB
  app["App, 3 modules"]
  routers["Routers, 40 modules"]
  request["Request support, 2 modules"]
  identity["Identity, 5 modules"]
  protocols["Protocols and notifications, 17 modules"]
  files["Imports and files, 13 modules"]
  domain["Domain, 44 modules"]
  settings["Settings, 2 modules"]
  catalogue["Catalogue, 20 modules"]
  contracts["Contracts, 1 module"]
  foundations["Foundations, 24 modules"]
  app --> routers
  routers --> request
  request --> identity
  identity --> protocols
  protocols --> files
  files --> domain
  domain --> settings
  settings --> catalogue
  catalogue --> contracts
  contracts --> foundations
  protocols -.->|"1"| request
  files -.->|"1"| app
  domain -.->|"4"| protocols
  domain -.->|"2"| files
  catalogue -.->|"2"| files
  catalogue -.->|"1"| domain
  contracts -.->|"2"| protocols
  contracts -.->|"3"| files
  contracts -.->|"2"| domain
  contracts -.->|"5"| catalogue
  foundations -.->|"1"| files
  foundations -.->|"2"| domain
  foundations -.->|"1"| catalogue
  foundations -.->|"1"| contracts
```

| Module | Imports, up the stack |
|---|---|
| `analytics.py` | `cover_store.py` |
| `analytics.py` | `notifications.py` |
| `backup.py` | `main.py` |
| `catalogue.py` | `custom_fields.py` |
| `covers.py` | `cover_store.py` |
| `covers.py` | `uploads.py` |
| `digital_loans.py` | `mail_text.py` |
| `digital_loans.py` | `mailer.py` |
| `lending.py` | `notifications.py` |
| `models.py` | `cover_store.py` |
| `models.py` | `covers.py` |
| `models.py` | `harvest.py` |
| `models.py` | `shelf.py` |
| `oai.py` | `serialisation.py` |
| `printing.py` | `slips.py` |
| `refusals.py` | `schemas/` |
| `schemas/` | `bibliographic.py` |
| `schemas/` | `covers.py` |
| `schemas/` | `decoders.py` |
| `schemas/` | `import_readers.py` |
| `schemas/` | `labels.py` |
| `schemas/` | `mail_text.py` |
| `schemas/` | `mailer.py` |
| `schemas/` | `open_access.py` |
| `schemas/` | `patron_import.py` |
| `schemas/` | `patrons.py` |
| `schemas/` | `stocktaking.py` |
| `schemas/` | `targets.py` |
<!-- layers: end -->

**Two of those pairs are the OAI-PMH provider's.** `models.py` imports `harvest.py` at its foot
so that any process able to name a Book has the session events that keep the datestamp and the
tombstones current; a write path added later cannot then forget them. `oai.py` imports
`serialisation.py` for `books_to_public_out`, the one builder of `PublicBookOut`, so `oai_dc`
crosses the same column boundary as the JSON catalogue rather than a second copy of it.

**`models.py` imports `shelf.py` for the instance sweep.** The session listeners that delete an
instance once its last item goes ask `shelf.instances_still_held` and
`shelf.instances_no_item_holds` which instances some item still holds. The question reads past
every viewer, since another member's private item keeps the instance too, and every query over
books belongs to `shelf.py`, so the import is local to the listeners rather than a second query
in the model.

**`schemas/stocktake.py` imports `stocktaking.py` for `StocktakeMatch`**, the kind a report gives
for how a scan matched a copy, so the reconcile and the response name one enum rather than two.

**`analytics.py` imports `notifications.py` for `overdue_clauses`**, as `lending.py` does, so the
library's overdue figure and the digest it would chase agree on what overdue means.

**`analytics.py` imports `cover_store.py` for `bytes_used`**, the storage figure's covers half.
The covers directory has one door, which measures once per `BYTES_MEASURED_FOR` in a process, so
opening the statistics tab does not stat every cover file again.

**`schemas/labels.py` imports `labels.py` for `MAX_PER_SHEET`**, which bounds a stock's columns
and rows and a print job's `start_at`, so the body a request may carry and the sheet the layout
draws are held to one figure rather than two.

**`models.py` imports `cover_store.py` for the same sweep.** A cover file is named by its
instance, and an instance is deleted only by that listener, so the listener unlinks the file once
the delete commits (`_its_cover_goes_with_it`) rather than at each door that removes an item.

**`digital_loans.py` imports `mailer.py` and `mail_text.py` for the file loan mail.**
`link_mail` decides whether a mail can go, which needs the mailer's checked configuration, and
writes it from the catalogue in the library's language, so the router that posts it after a
borrow holds no rule about either.

**`schemas/mail_text.py` imports `mail_text.py` for `TEXT_MAX` and `Channel`**, so the body
an admin's save may carry is bounded by the figure `mail_text.refusal` holds a text to, and
the listing names a message's channels by the enum the catalogue declares them with.

**One import the diagram leaves out, since it reads no revision, is from the application into a
migration**: `backup.py` restores a backup taken before copies shared one description through
`collapse` in revision `b02c2708987e`, the rule that upgrade applied, and `test_schema.py` holds
that revision to importing only the standard library, `sqlalchemy` and `alembic`, so no
application module can change the rule under either.

## The privacy rule as a seam

A Book is either public in the Library or private to the Member who added it, and a private
Book must never reach anyone else: not in a list, a count, a search, an export, a statistic or
a cover. [data-model.md](data-model.md) states the rule and [security.md](security.md) the
threat. This is where it lives in the code.

```mermaid
flowchart TB
  routes["Routers: lists, search, the book export, statistics"]
  exempt["Outside the Shelf: the backup archive reads every row, for the admin; the overdue digest has no viewer and leaves private Books out by its own clause"]
  many["Shelf.seen_by(member)"]
  trash["Shelf.trashed_by(member)"]
  public["Shelf.seen_by_the_public()"]
  door["Shelf.seen_over(door): the public shelf less the record sets closed at SRU or OAI"]
  lent["Shelf.lent_to_patron, held_for_patron and charged_to_patron(patron), for the patron's own page"]
  library["Shelf.of_the_library() and Shelf.trashed_of_the_library()"]
  analytics["analytics.py: the library statistics"]
  snapshots["snapshots.py: the month end snapshots"]
  yearly["yearly_return.py: the copies each collection and location holds, for the return's mappings"]
  one["dependencies.book_for_read and its siblings"]
  cover["routers/covers.py, through book_for_cover"]
  predicate["models.visible_to(member): on the shelf, and public or added by them"]
  intrash["models.in_trash_for(member)"]
  publicp["on the shelf and public, in no unpublished record set, with no ownership arm"]
  libraryp["not private, on any shelf, with no viewer"]
  routes --> many
  routes --> trash
  routes --> public
  routes --> door
  door --> publicp
  routes --> lent
  one --> many
  one --> trash
  cover --> many
  many --> predicate
  trash --> intrash
  public --> publicp
  analytics --> library
  snapshots --> library
  yearly --> library
  library --> libraryp
```

**`backend/shelf.py` is how the application queries many Books, with two exceptions.** The
backup archive reads every row, because a backup missing other members' private Books would
restore a library short of rows, and only an admin can take one. The overdue digest has no
viewer, and leaves private Books out of every channel it pushes to, by a clause of its own. The
allowlists in [`backend/tests/test_shelf.py`](../backend/tests/test_shelf.py) name every module
that reads Books past the Shelf, each with its reason.

The Shelf's class methods are its only constructors, and each applies its predicate
before a caller can narrow anything. `seen_by` and `trashed_by` also leave the member's private
Books out when a joined station's token marked the request's Session (`shelf.join_station`);
`at_the_desk` is `seen_by` without that narrowing, for the station's desk return alone.
The three patron roots are the ones whose viewer is no member. `lent_to_patron` reads a signed
in patron's own loans, the copies with a loan naming them, private and trashed ones included,
since the patron holds the book; `held_for_patron` the copies of each title they hold a place
for; `charged_to_patron` the copies their own fees are for, a forgotten loan's while its fee is
unsettled. Each one's viewer is a `shelf.Borrower`, never an int in the member slot, so it mints no
`Outbound` and reads no member's reading state; the patron card sends a copy's title and author
and nothing of where it stands. A caller narrows a Shelf with `where` and `matching`, and
every narrowing returns a new Shelf, so the predicate cannot be dropped on the way.

**One Book goes through the same door.** `book_for_read`, `book_for_write`, `book_for_owner`,
`book_in_trash` and `book_for_cover` in `dependencies.py` each start from a Shelf, and each
answers 404 for a Book the caller may not see.

**An instance is seen through its items.** The description copies share lives in `instances`,
which has no privacy column of its own: `Shelf` joins it to every Book it returns, so a member
reads an instance only through an item `visible_to` lets them see. The MARC export, the one
surface that writes a record per instance, pages the member's items through their Shelf in
instance order and rereads the last instance of a full page whole, so a record names only the
copies they see and an instance with none is not written. The rule is in
[data-model.md](data-model.md), *Instances and items*.

**Covers are a router, not a static mount**, for this reason. A mount has no dependencies, so
nothing would authenticate it, and a cover's file name is a number: any member could read
another member's private cover by counting. The cover file is named by its instance and its URL by
the item (owner, Q225): the route resolves the item through `book_for_cover` and serves its
instance's file, as the further image route does for an image of the item. Both accept a path
scoped cookie as well as the header because an `<img>` cannot send one.

**The public catalogue has no ownership arm at all.** `Shelf.seen_by_the_public` is
`visible_to` with its second clause removed rather than called with a sentinel id, so no input
can make a private Book match. It leaves out the Books of a record set not yet published, and
`Shelf.seen_over(door)` also those of a set closed at that SRU or OAI door.

**The library's statistics count `Shelf.of_the_library`** and its trashed twin: every copy
that is not private, of any ownership and on a restricted shelf too. An admin's figures count
the restricted copies; a member's leave them out (`analytics._for_the_reader`), since a
restricted collection is a privacy boundary. Like the public shelf it has no viewer, so the two
per member narrowings refuse it; unlike it, it may not leave the deployment, so `outbound_page`
and `outbound_first` refuse it, and it hands out no Book at all: `all`, `limited`, `first` and
`page` refuse it, so it answers counts only. Only `seen_by_the_public` and `seen_over(door)`, the
public shelf narrowed by a record set's door switch, set the flag they read.
`snapshots.py` counts it too, once a month for the month end stock, and writes each cell with
whether its copies stood on a restricted shelf, so a member's reading of the history leaves them
out as a member's live figure does.
The callers of both are counted in [`backend/tests/test_shelf.py`](../backend/tests/test_shelf.py).

## The catalogue lookup

Scanning or typing an ISBN calls `metadata.lookup`. A **target** is one catalogue described as
data in `targets.SEEDED`: where it is, which transport reaches it, which decoder reads its
records, whether it answers an ISBN lookup, a title search or both, and which ISBN groups it
covers. `sources.py` holds the order and what each tier means. Adding a catalogue is a row and,
at most, a decoder.

The default plan, generated from those two modules. A library may reorder it and switch
sources off in its settings.

<!-- roster: begin -->
```mermaid
flowchart TB
  isbn["an ISBN, canonicalised"]
  subgraph together ["asked together, answers merged"]
    dnb["DNB, SRU, MARC_GND"]
    k10plus["K10PLUS, SRU, MARC_PLAIN"]
  end
  subgraph in_turn ["asked one at a time while nothing is found"]
    nlg["NLG, SRU, MARC_GND, only 978-618 and 978-960"]
    bn_pl["BN_PL, SRU, MARC_GND, only 978-83"]
    kb_dk["KB_DK, SRU, MARC_GND, only 978-87"]
    sbn["SBN, Z3950, MARC_GND, only 978-88"]
    porbase["PORBASE, Z3950, UNIMARC, only 978-972 and 978-989"]
    oszk["OSZK, Z3950, MARC_GND, only 978-615 and 978-963"]
    snk["SNK, Z3950, MARC_GND, only 978-80"]
    open_library["OPEN_LIBRARY, BESPOKE, OPEN_LIBRARY"]
    oenb["OENB, SRU, MARC_GND, only 978-3"]
    nkp["NKP, SRU, DUBLIN_CORE_BARE"]
    bne["BNE, SRU, MARC_GND"]
    libris["LIBRIS, SRU, MARC_GND"]
    melinda["MELINDA, SRU, MARC_GND"]
    bibsys["BIBSYS, SRU, MARC_GND"]
    bna["BNA, SRU, DUBLIN_CORE_BARE, ships a login"]
    bnu["BNU, SRU, DUBLIN_CORE_BARE, ships a login, only 978-9974"]
    google_books["GOOGLE_BOOKS, BESPOKE, GOOGLE_BOOKS, metered, needs a key"]
  end
  subgraph search ["title search only"]
    bnf["BNF, SRU, DUBLIN_CORE"]
    loc["LOC, SRU, MODS"]
  end
  isbn --> together
  together -->|"no record"| in_turn
  nlg --> bn_pl
  bn_pl --> kb_dk
  kb_dk --> sbn
  sbn --> porbase
  porbase --> oszk
  oszk --> snk
  snk --> open_library
  open_library --> oenb
  oenb --> nkp
  nkp --> bne
  bne --> libris
  libris --> melinda
  melinda --> bibsys
  bibsys --> bna
  bna --> bnu
  bnu --> google_books
```
<!-- roster: end -->

1. **The ISBN is canonicalised**, and input that cannot be one costs no request. A cached
   answer returns at once.
2. **The leading pair is asked together** and their records merged by `metadata._merge`. This
   is where record quality comes from. A metered source is never in the pair, so an ordinary
   lookup spends no quota unless a library moves it up and switches the pair off. Who is
   believed about a field is `_preferred_source` and `_MATCH_PRECEDENCE`, not the order.
3. **The rest are asked one at a time** until one finds the book. A source with a remit is
   skipped for an ISBN outside it. Which source may join the pair is decided on the books it
   would add to it, so a union catalogue whose additions are one country's stays out of the
   pair.
4. **Each request goes out of the door its row's transport names**, read once from
   `metadata._DOORS`: SRU and the bespoke APIs through `fetch.py`, which bounds a request by
   deadline, body size and redirects, and Z39.50 through `z3950.py`, which bounds an
   association by deadline, record bytes and record count. A row whose `retries_as_isbn10` is
   set asks once more with the ten digit ISBN on a miss, through `metadata._first_answer`,
   which both query doors call; on Z39.50 both forms share one association and its deadline.
   A decoder in `decoders.py` turns the answer into a `catalogue.Record` and is never told
   how the bytes arrived.
5. **A found record gets a cover** from `covers.resolve`, which checks that the image exists
   before offering it.

A title search is a different path, `metadata.title_search`: it asks every search source the
plan allows within a deadline, ranks the matches by `_relevance`, and offers a slower "search
harder" with a longer one.

`z3950.py` is the bounded door for Z39.50 and `z3950_yaz.py` the client behind it, which
renders each record as MARCXML so the SRU door's readers read it. A Z39.50 row is a
`z3950://host:port/database` address, a record syntax, the character set its records arrive
in and a use attribute, and `targets.Target` refuses one missing any of them or naming a
credential, which that door cannot carry. Four seeded targets use it, the SBN, PORBASE, the
OSZK and the SNK, each for ISBN lookups only. PORBASE answers in UNIMARC alone, which
`metadata._marc21_from_unimarc` maps onto MARC21 before the MARC21 reader sees it.

### The curated registry and the source test

`registry.py` is a second, closed list of catalogues the build ships, `registry.ENTRIES`,
keyed by `enums.RegisteredCatalogue` rather than `CatalogueSource`, so no entry is in a
library's plan until somebody chooses it. `targets.Target.source` is the union of the two
enums; `targets.SEEDED` holds the first kind only. Each entry is a `targets.Target` and the
evidence of the probe it shipped on, and the module refuses at import an entry whose evidence
is not `answered`, a bespoke, metered or credentialled one, and a snapshot not dated by its
newest probe. Nothing in it opens a connection: the snapshot changes by a commit.

**A pick is a name, never an address.** `registry.pick` writes `RegisteredCatalogue` values
into one settings row, `SettingKey.PICKED_CATALOGUES`, and wherever a picked entry is reached
its target is read from `ENTRIES`. No `catalogue_targets` row holds an entry.

**A pick is asked at the tail of a lookup, and nowhere else.** `catalogue_access` builds the
request's plan and `registry.with_picks` puts the picked entries' targets in
`sources.Plan.picked`; `metadata.lookup` asks them one at a time after every seeded source in
`lookup_in_turn` missed. A pick is never in the leading tier, a title search or a narrowed
lookup, and carries no login. `Plan.lookup_roster`, the chain and then the picks, is the
lookup cache's key and the roster whose emptiness is `NO_SOURCES`. A record a pick supplies
carries its `RecordOrigin`, since every `RegisteredCatalogue` is one, and the frontend names
it under the same `providers.name.` key as a seeded source, so a new entry is refused by the
import check and by the frontend's catalogue name test until both exist. The client's type check
does not refuse it: `catalogueName` builds its key from a template.

The admin's **test** action asks one source, seeded, from the registry or typed by the library,
and returns how it answered and never what it said:

```mermaid
sequenceDiagram
  participant A as admin
  participant R as routers/settings.probe_catalogue_source
  participant C as catalogue_access.probe
  participant M as metadata.probe
  participant D as the row's door
  A->>R: POST /api/settings/catalogue-sources/name/test
  R->>R: _testable, a CatalogueSource, an AddedCatalogue or a RegisteredCatalogue, or 404
  R->>C: source and ISBN
  C->>C: charge source_test_limiter, then resolve the access
  C->>M: target, ISBN, access
  M->>D: _lookup_one, the scan's own call
  D-->>M: Lookup, with refused
  M-->>C: Disposition
  C-->>R: registry.Evidence
  R-->>A: date, ISBN asked, disposition
```

`metadata.probe` reads the key and the login off the access and does not consult its plan,
because an admin tests a catalogue to decide whether to switch it on. Its four dispositions
are `enums.Disposition`; `Lookup.refused` is what separates a host that replied with a no
from one that never replied, at every door.

### Library forks and typed catalogues

A library may change a seeded source for itself, a **fork**, and an admin may add a catalogue
the build does not ship, a **typed catalogue**. Both reach a request the way a pick does:
`catalogue_access._resolved_access` reads the stored plan and passes it through three
loaders, each filling one field of `sources.Plan`.

```mermaid
flowchart LR
  stored["settings_store.catalogue_sources"] --> forks["forks.with_forks, Plan.forked"]
  forks --> picks["registry.with_picks, Plan.picked"]
  picks --> added["added.with_added, Plan.added"]
  added --> access["metadata.Access"]
```

`sources.in_force` keeps the forks and drops the picks and the typed rows, so a narrowed lookup
asks a source it names under the library's own bound and asks no pick and no typed row.

**A fork is an overlay.** It holds only its edits, the timeout alone, and never an address.
A request to a seeded source reads its target through `sources.Plan.target`, which returns
the fork's effective target, the seeded row with the edits over it, or else
`targets.SEEDED`'s row: the lookup tiers, the title search and the admin's test all read it.
A fork keeps its seeded
`CatalogueSource`, and so its address, its measured waivers and its door. `forks.with_forks`
reads the overlays in library mode only. The settings screen reads the same forked plan through
`sources.describe`, so a row shows the bound in force beside the shipped one, and
`sources.is_measured` says when the shipped order and bounds no longer describe the list. Every
fork, revert, list reset, plan change, pick and drop is recorded by `roster_log.record` before
the change commits.

**A typed catalogue goes through its own door.** Its key is a `targets.AddedCatalogue`, and
`targets.Target.door` derives the door from that identity type alone: `fetch.Door.TYPED` for a
typed catalogue, `fetch.Door.SHIPPED` for a seeded row, a fork or a pick. No column or flag
decides it, so no stored or restored row can claim the shipped door for a host somebody typed.
`metadata._in_turn` asks typed catalogues last, after the picks, with no login, for ISBN
lookups only. `fetch.admit` is the only handle to a catalogue client or a Z39.50 address, so no
SRU or Z39.50 request can be written without naming a door; the bespoke door needs none, since
`ck_catalogue_targets_typed` refuses a typed bespoke row.

`added.py` is the typed catalogues' one writer and `routers/added_catalogues.py` their routes,
both behind `ALLOW_TYPED_CATALOGUES` and library mode. Adding one, or switching one on, builds
the `Target`, checks the address as text and resolves it once through the typed door;
`added.with_added` rebuilds each switched on row per request and skips one that no longer
builds. A restore switches every typed row off inside `backup.restore`, so switching it on is
where its checks rerun. `docs/security.md` has the bounds.

## Imports and files

**A member's book files never reach the server.** The browser reads them: EPUB, PDF, MOBI,
FB2, CBZ, audiobooks, a Calibre library folder, device databases and cloud exports, each
parsed by a reader in `src/lib/`. What crosses is the metadata and a fingerprint of the file
(`schemas/digital.py`), which the server treats as untrusted input like any catalogue record.
An export file from another service is different: it is a list of books rather than a book,
and the server parses it.

```mermaid
flowchart LR
  subgraph browser ["Browser"]
    files["Book files and folders"]
    readers["A reader per format in src/lib"]
  end
  subgraph server ["Server"]
    books["routers/books.py: add a Book, or a file's reference"]
    exports["routers/imports.py: an export file or a harvest"]
    importreaders["import_readers.py and csv_import.py: a reader per service"]
    harvester["harvester.py: an OAI-PMH repository, in library mode"]
    marc["marc.py: a MARC file, in library mode"]
    recognition["recognition.Index: which Book is this"]
    importing["importing.py: write the rows"]
  end
  files --> readers
  readers -->|"metadata and a fingerprint"| books --> recognition
  exports --> importreaders --> recognition
  exports --> marc --> recognition
  exports --> harvester
  harvester -->|"MARCXML"| marc
  harvester -->|"Dublin Core, where no MARCXML is offered"| recognition
  recognition --> importing
```

**Recognition is one question asked by every door**: given a title, an author and
identifiers, which existing Book is this, as this Member sees it. `recognition.Index` answers
it per source kind with its own key ladder, and is built once per import, so a file of
thousands of rows costs no query per row. The Readwise pull uses the same index, and adding
one Book asks `recognition.recognise_one` instead.

**The OPDS reader reads a feed on the server rather than in the browser**, because a self hosted OPDS
server rarely sends the headers a browser needs to read it, and an OPDS feed is a catalogue
rather than a file. `opds.py` says why at length.

**The OAI-PMH harvester fetches on the server too**, from the one repository an admin names.
It reads MARCXML wherever the repository offers it, each page's records through `marc.read`, so
a harvested record is read exactly as a file's. Where the repository offers none it reads
Dublin Core, which every repository must offer, through `harvester._dublin_core_record` and the
value rules in `bibliographic.py`; such a record carries no heading.
`importing.MarcImport.for_harvest` applies them as Books nobody added, public,
pointing at the run recorded in `harvests`. A record's headings are not written: on a Book the
record created, or one keyed by its identifier, `pending_headings.raise_on` keeps them as
suggestions an admin confirms or discards on the Book. `harvester.py` holds its bounds.

## Identity and sessions

`AUTH_MODE` picks one of three backends in `auth_backends.py`. It is an environment
variable, so a deployment chooses without a code change, and `local` is the default.
[configuration.md](configuration.md) has the settings for each.

| Mode | Where identities live | The login screen |
|---|---|---|
| `local` | This app's `users` table | Shown |
| `ldap` | A directory; accounts are provisioned there | Shown, credentials are checked against the directory |
| `proxy` | Whatever the upstream proxy asserts in headers | **Not shown** |

```mermaid
sequenceDiagram
  participant B as Browser
  participant P as Reverse proxy
  participant A as auth.get_current_user
  participant K as auth_backends
  participant DB as users
  alt local or ldap
    B->>K: POST the login form
    K->>DB: check the hash, or bind to the directory and upsert the row
    K-->>B: a bearer token and a cover cookie
    B->>A: later requests carry the token
    A->>DB: the member the token names
  else proxy
    B->>P: any request
    P->>A: the request, with the identity headers
    A->>A: a switch token first, if one names a test account
    A->>K: user_from_proxy_headers
    K->>DB: upsert the member, apply the admin group
  end
```

`ldap` binds twice: a service account searches for the user, then the app rebinds as that
user to verify the password. It upserts a local row so books, notes and loans still have
something to point at, and re-applies group membership on every sign in, so revoking admin in
the directory takes effect at the next login rather than never.

`proxy` is the mode with a sharp edge. It trusts request headers, which is safe only behind a
proxy that sets them and strips incoming ones. The frontend knows which mode is running and
drops its login form entirely under `proxy`.

**An admin may switch into a test account** with that account's password, through
`POST /auth/switch`. Under proxy sign in the switch token beats the header, but only while the
account it names is still a test account (`models.is_switch_target`), so no token can override
the proxy's identity for a real member.

**A scanning station holds a scoped token** for the member an admin joined it for, minted
by `routers/stations.py` from a one time code that `stations.py` spends. `get_current_user`
asks for it only after a full token is refused, outside proxy auth, and only when the matched
handler carries `auth.station_route`; it reads the `stations` row on every request, so a
revocation takes effect at once. Accepting one marks the request's Session, so every Shelf the
request builds reads the member's private Books as absent. [security.md](security.md) has the rest.

**A patron signs in apart from all of this**, at `POST /api/patron/sign-in`, in every mode
where patron accounts are on, never through `auth_backends`. `patron_access.sign_in` counts the
guess against the name in `patron_sign_in_failures` before the password, then opens a
`patron_sessions` row, and the token names that row under `scope: patron`. The session routes
of `routers/patron.py` resolve it with `signed_in_patron`, which returns the session and never
a `User`, so the token reaches no member route, and no Shelf but the three patron roots, which read
that patron's own loans, holds and fees, and `Shelf.seen_by_the_public`, for the public copy a
hold is asked through. In the browser the sign in form is
`PatronPage`, at `/patron`, and `api/mutator.ts` holds the token and sends it under
`/api/patron/` alone. [security.md](security.md) has the bounds and where the browser keeps it.

**EZproxy asks about a patron without a session**, at `POST /api/patron-validation/check` in
`routers/patron_validation.py`, by a caller's own secret from `validation_callers`.
`patron_access.validate` counts the check in `patron_sign_in_failures` under a door key of
its own, never the row the patron's sign in uses, compares the password, and answers yes or
no; it opens no session and issues no token. A wrong check counts toward the deployment's page
as a wrong sign in does, and the route pages through `patron_access.page_if`.

```mermaid
sequenceDiagram
  participant B as Browser
  participant R as routers.patron
  participant PA as patron_access
  participant DB as patron tables
  B->>R: POST /api/patron/sign-in
  R->>PA: sign_in
  PA->>DB: the guess counted against the name, then the password hash
  PA->>DB: a new patron_sessions row and the count forgotten, or the failure counted deployment wide
  R-->>B: a token naming the session, or 401, or 429
  B->>R: later requests to the session routes
  R->>R: signed_in_patron reads auth.patron_claims
  R->>PA: live_session
  PA->>DB: the row, ended if idle or past the cap
```

## Startup and migrations

`main.py` runs `init_db()` at import, before the app object exists, then registers the
middleware and the routers, checks them, and mounts the frontend. The tickers and the SIP2
listener start with the app's lifespan.

```mermaid
flowchart TB
  secret["validate_secret_key"]
  authcfg["validate_auth_config"]
  dirs["ensure_data_dirs"]
  upgrade["upgrade_to_head"]
  tags["seed_tags"]
  targets["seed_catalogue_targets"]
  routes["Routers registered, then assert_unique_operation_ids and refusals.declare"]
  mount["mount_frontend_if_enabled"]
  lifespan["Lifespan: start the enabled tickers, then sip2_listener.serving"]
  secret --> authcfg --> dirs --> upgrade --> tags --> targets --> routes --> mount --> lifespan
```

1. `validate_secret_key()`: **refuse to boot** outside `APP_ENV=dev` if `SECRET_KEY` is a
   shipped placeholder or shorter than 32 bytes. With the example key every session token is
   forgeable by anyone who has read the repository. The alternative to failing loudly is an
   app that looks healthy while being impersonable.
2. `validate_auth_config()`: **refuse to boot** on an auth setup that would silently
   misbehave, mainly an `LDAP_BIND_DN` with no bind password. See [security.md](security.md).
3. `ensure_data_dirs()`: create `DATA_DIR/covers` if missing.
4. `upgrade_to_head()`: create or migrate the database with Alembic (see below).
5. `seed_tags()`: insert any predefined tag that is missing.
6. `seed_catalogue_targets()`: write the catalogue roster `targets.SEEDED` holds, updating
   any row whose constants have moved, and run `metadata.resolve` over every
   `registry.ENTRIES` target, so an entry no reader can read fails the boot. An entry gets
   no row.

Steps 3 to 6 are idempotent, so a restart is always safe and a fresh volume
self-initialises. There is no bootstrap command.

The lifespan starts the SIP2 listener through `sip2_listener.serving` when `SIP2_PORT` and its
certificate and key are set, and **refuses to boot** on one or two of them or on a certificate
that does not load. It runs in the app's process, over `patron_access.Sip2Door`, because the
rate windows it spends with the HTTP door are this process's memory
([security.md](security.md#sip2-asks-the-same-question-over-tls)).

`assert_unique_operation_ids()` runs after the last router is registered and fails startup if
two handlers share a name. [decisions.md](decisions.md) covers why that matters, and how its
first version managed to check nothing.

### Migrations

Schema changes go through **Alembic** (`backend/migrations/`), run automatically at startup
by `backend/schema.py`. **Nothing in the application calls `create_all()`**, and `main.init_db`
says why at the call: two things that both create tables is how a database ends up in a shape
no migration accounts for. So a new table needs a revision exactly as much as a new column
does.

`schema.upgrade_to()` handles three cases, and the middle one is the awkward part:

| The database is | What happens |
|---|---|
| Empty | Every revision runs; the baseline creates the tables |
| Pre-Alembic (real tables, no `alembic_version`) | **Apply the two legacy fixups, stamp the baseline, then upgrade.** Running the baseline would try to create tables that already exist |
| Already managed | Upgrade to head |

Two details that cost time to find:

- **`render_as_batch=True`.** SQLite cannot `ALTER TABLE` to add or change a constraint;
  batch mode rebuilds the table instead. Without it most non-trivial migrations fail on
  SQLite, which is the default engine and the one every revision has to run on.
- **Alembic's `fileConfig()` replaces process-wide logging.** Running a migration in-process
  at startup silently reconfigured the application's own loggers. `env.py` honours a
  `configure_logger` attribute so the app can suppress it. The symptom was a `caplog`
  assertion going quiet, not an error.

The unique index on `user_books (user_id, book_id)` deduplicates existing rows first.
Nothing prevented duplicates before, so creating it would otherwise fail on any real
database. It is an *index* rather than a constraint for the batch-mode reason above.

## State and persistence

Everything mutable lives under `DATA_DIR`, unless `DATABASE_URL` names a Postgres server:

```
$DATA_DIR/
├── library.db          SQLite: every table, unless DATABASE_URL points elsewhere
└── covers/
    ├── 12.jpg          stored cover, named by instance id
    ├── login_bg.png    the admin-set login background
    └── welcome_<token>.webp  a welcome screen image, re-encoded, named by a random token
```

**SQLite is the default and Postgres is the one other engine**, reached through the pg8000
driver. The application code is the same for both. Where the two engines need different SQL,
for a CHECK constraint or a date bucket, `dialect.py` and `database.py` keep both spellings
side by side and refuse a third engine rather than guessing. How to choose and configure one,
TLS to Postgres included, is in [configuration.md](configuration.md).

With SQLite, backing up means copying that directory. There is no cache and no external
service to keep in step. With Postgres the database is backed up on its own, beside the
covers.

Cover files are named by instance id, so every copy of an edition shows one cover and re-uploading
replaces it. The handler deletes any existing file with a different extension first, or
`12.jpg` and `12.png` could both exist and which one won would depend on lookup order.

SQLite is a fit here rather than a stopgap: a handful of members making occasional writes.
`check_same_thread` is disabled, because FastAPI runs synchronous endpoints in a worker thread
pool, so the session is created on one thread and used on another.

### Runtime settings

Some things are configured by an admin in the app rather than by an environment variable
and a restart: the Google Books toggle and API key, the Goodreads lookup toggle, the reminder
channels, and the default language. They live in a `settings` table behind
`backend/settings_store.py`.

The split is deliberate. **Environment** holds what a deployment decides and what must be
right before the app can serve a request: the secret key, the auth mode, the data directory.
**The settings table** holds what a library decides and may change on a Tuesday.

`GET /api/settings/features` exposes only the flags, publicly, because the login page is
localised and needs the default language before anyone has a token. The full record,
including the masked API key, is admin-only.

`GET /api/settings/features` sends `google_books_ready`, which is whether Google Books will
actually work: the admin's toggle is on **and** a key exists. The UI needs it to decide
between offering a control and greying it out, because a toggle with no key behind it
produces a button that can only ever 400. It does not reveal the key.

**The raw toggle is not sent beside it**, and lives on the admin record instead: sent
together the two say more than the conjunction alone does. The rule that came out of it,
every field on this endpoint has a reader and one with none is refused, is stated on
`FeatureFlagsOut` with the argument, and held by a test on each side.

**The key has two possible homes, and the environment wins.** `GOOGLE_BOOKS_API_KEY` in the
environment overrides anything stored, cannot be edited through the app, and causes a write
attempt to be **refused rather than ignored**: silently accepting a value that does nothing
would leave an admin believing they had changed the key. The stored value is left in place
rather than deleted, so unsetting the variable restores it.
`settings_store.google_books_api_key()` is the single place that resolves the precedence.

### Sealed logins

**A login at somebody else's catalogue is not one of the app's own secrets**, so it does not
live in `settings`, whose four secrets are sealed under their own names. `credentials.py`
seals each login at rest, bound to its kind, its subject and the origin it is for, so a
ciphertext moved to another row or another address fails to open rather than being sent there.
The key comes from the deployment and is never a default.

## Outbound work

Five things leave the container without a member waiting on the answer.

| Work | Started by | Module | What leaves |
|---|---|---|---|
| The overdue digest | a ticker, hourly, and an admin's "Send now" | `notifications.py` | one digest per enabled channel: mail, Telegram, a webhook. Private Books are left out of every channel that pushes |
| A page to the admins | the hundredth failed patron sign in or invite code in an hour | `notifications.py` | one message on each channel the digest pushes on, from a thread of its own, since a route that raises drops its `BackgroundTasks`. It names nobody |
| The report mail | the overdue ticker, on its first run after the month, the week or (from 2 January) the year closed, in the library's zone | `reports.py` | a monthly, weekly or yearly report to each admin who switched it on and has a verified address, by mail alone; a failed send retried the same day; the yearly carries a CSV. Counts and public titles only, never a patron |
| The Readwise pull | a ticker, hourly, pulling each member at most daily | `readwise.py` | the member's own token and Readwise's own cursor. No passage, note or Book goes back |
| Cover fetch | adding a Book, a lookup, or a member's cover backfill | `covers.py` | a request to the image hosts `covers.py` names, checked before a cover is stored |

**Both tickers assume one process.** The image starts one uvicorn with no `--workers`, so
there is exactly one of each. Several workers would race on the same rows; a deployment
that needs them switches a ticker off (`ENABLE_OVERDUE_TICKER=false`) and calls
`POST /api/loans/overdue/notify` from outside instead.

The overdue ticker also prunes returned loans the retention period no longer keeps,
`circulation.prune`, and purges the patron codes, sessions and failure counts nothing reads,
`patron_access.purge`, after each digest. Nothing leaves the container, so it is not a row
above; but a deployment that switches the ticker off calls `POST /api/loans/circulation/prune`,
which runs both, from outside as well, or nothing is pruned. The same tick takes the month end
snapshots, `snapshots.catch_up`, and such a deployment in library mode calls
`POST /api/statistics/snapshots` for them, or no month is recorded.
Last, the tick sends the report mail that is due, `reports.tick`, handed in by `main.lifespan`
as a chore; such a deployment calls `POST /api/statistics/reports` for it.

## Development runs as two processes

```
        bun run dev                        uv run uvicorn
   ┌──────────────────────┐          ┌───────────────────────┐
   │ Vite dev server      │  proxy   │ FastAPI               │
   │ :5173                │─────────►│ :8000                 │
   │ HMR, React Refresh   │          │ /api /auth /covers    │
   └──────────────────────┘          └───────────────────────┘
```

`vite.config.ts` proxies `/api`, `/auth` and `/covers` to `localhost:8000`, so the frontend
uses the same relative URLs in both environments. The generated client emits origin-relative
paths and `src/api/mutator.ts` adds no base URL, so there is no `VITE_API_URL` to get wrong.

`bun run api:generate` regenerates that client from the backend's schema. The output is
committed, so neither the build nor the test suite needs a Python toolchain.

## The build and the image

`/covers` is a router rather than a static mount, the SPA is mounted last, and an unmatched
path is answered with the shell only when it is a navigation: what the running image serves
is this table.

| Path prefix | Served by | Notes |
|---|---|---|
| `/api/*`, `/auth/*` | FastAPI routers | The JSON API |
| unmatched `/api/*`, `/auth/*` | a fallback router | JSON 404, see below |
| `/covers/*` | a FastAPI router | Uploaded cover images, from `DATA_DIR/covers` |
| `/api/healthz` | a FastAPI route | Liveness and readiness. Runs a query **and** stats the data directory under its own timeout |
| `/kosync/*` | a FastAPI router | KOReader's progress sync protocol |
| `/opds`, `/opds/*` | a FastAPI router | The reader apps' OPDS 2.0 feed of file loans, signed in with Basic, library mode only |
| `/sru` | a FastAPI route | The SRU server, behind the public catalogue's gate and its own switch |
| `/oai` | a FastAPI route | The OAI-PMH provider, behind the same gate and a switch of its own |
| `/openurl` | a FastAPI route | An OpenURL link in, behind the same gate: a redirect to a published record |
| everything else | `StaticFiles(html=True)` | The compiled React bundle |

**`SERVE_FRONTEND=false` skips that mount**, leaving the API on its own. The shipped image
always contains `static/`, so absence never happens in production and this is the only way
to ask for it. It is one flag on one image rather than a second image: the compiled files
sit on disk unused. With it set, the whole last row of the table above is gone and an
unmatched path is a plain 404 rather than the shell. That is correct rather than a
regression: the fallback below exists so a *client route* survives a refresh, and a host
serving no frontend has no client routes.

**`html=True` alone does not make it a catch-all**, and believing it did was a real bug:
Starlette serves `index.html` for `/` and for a directory, and answers anything else 404.
Measured in the running container, with a valid session, `/book/12`, `/settings` and
`/quotes` were all 404, so a bookmark, a refresh anywhere but home, and a shared link to a
book were all broken. `CachePolicyStaticFiles.get_response` is what actually serves the
shell for an unmatched path, under three conditions: not an API path, a request that
accepts `text/html` (a navigation, not a `fetch`), and not under `assets/`. The last two
are why a missing hashed chunk still fails cleanly as a 404 instead of arriving as HTML
inside a script tag.

The covers router is registered before the mount, or cover requests would be answered with
the shell.

Between the routers and the mount sits a fallback matching `/api/{rest:path}` and
`/auth/{rest:path}`, returning a JSON 404. Its job is the **body**, not the status: without
it an unknown API path reaches the SPA mount, which refuses it the shell (`wants_html`
excludes API prefixes) and 404s, but a `fetch()` would then get this app's HTML error page
rather than the JSON every other failure returns. It is also the first of the two guards
that stop an API typo becoming a 200 with HTML in it, which is what it was written for.

Serving the API and the bundle from one origin means the browser never makes a cross-origin
request in production, which is why CORS is **off** by default. Vite proxies rather than
making cross-origin calls, so dev does not need it either. Set `CORS_ORIGINS` only for a
genuinely separate frontend host.

### The stages

```mermaid
flowchart LR
  yaz["yaz: compile YAZ into /opt/yaz-runtime"]
  frontend["frontend: install from the lockfile, build dist"]
  venv["venv: the locked runtime dependencies, no dev tools"]
  appstage["app: the backend sources, compiled"]
  notices["notices: one third party notices file"]
  final["final: Python Alpine base, uid 1000"]
  yaz -->|"/opt/yaz-runtime"| final
  frontend -->|"dist as static"| final
  venv -->|"/app/.venv"| final
  appstage -->|"/app"| final
  frontend -->|"the bundle's packages and their licence texts"| notices
  venv -->|"every installed distribution's metadata"| notices
  yaz -->|"YAZ's LICENSE"| notices
  notices -->|"static/licences/third-party.txt"| final
```

The notices stage writes one file naming every third party package the image ships, with its
licence text: the JavaScript the bundle carries (read from the build's module graph, not from
`package.json`), every distribution installed in the virtualenv, and YAZ. A package with no
licence text fails the build. The Appearance page links the file.

Only the compiled assets cross from the frontend stage, so Bun, `node_modules` and the
TypeScript sources are absent from the shipped image. Only the virtualenv crosses from the
venv stage, so uv is absent too.

Both install stages read a lockfile (`bun.lock`, `uv.lock`) and every base image the
Dockerfile names is pinned by digest, so rebuilding a commit produces the same dependency
set. The runtime dependencies exclude pytest, ruff and mypy, and the image runs as **uid
1000, non-root**. The data directory is that user's. The code and the virtualenv are
root's, compiled at build time, readable by everyone and writable only by root.

Every stage is Alpine, which sets a bar for new Python dependencies. A C-extension package
with no musllinux wheel does not fail politely: uv tries to build it from source and dies
for want of a compiler, in CI, at image-build time.

### The Z39.50 client library

The first stage compiles **YAZ**, IndexData's Z39.50 implementation, because national library
catalogues speak Z39.50 and nothing else reaches several of them. Six of the eight targets
surveyed run YAZ as their server.

**What uses it.** `backend/z3950.py` is the transport and `backend/z3950_yaz.py` is the
client behind its seam, binding `libyaz.so.5` through `ctypes` by the absolute path the
image puts it at, and no other: a library loaded by `ctypes` runs code, so the path is not
configurable. The image smoke test loads it that way in the finished image. Four seeded
targets use the transport ([The catalogue lookup](#the-catalogue-lookup)).

**Alpine packages no YAZ.** Checked across edge, v3.22, v3.21 and the pinned base's own
3.24.1, in main, community and testing: no `yaz`, no `yaz-dev`. So it is either compiled or
the base image changes, and the base image is the expensive half: `python:3.14.7-slim` is
41.4 MB compressed against alpine's 16.9 MB, so moving to Debian for a packaged `libyaz5`
costs 24.5 MB before YAZ is installed at all, and buys a larger scan surface against a
release gate that refuses a fixable HIGH. Compiling costs about a minute, once.

It compiles clean against musl with no patches, which is a narrower claim than it sounds:
configure and make complete, which is not the same as the sources being musl-correct.
Upstream 5.36.0 carries a fix, "expose gethostbyaddr with `_GNU_SOURCE`", that a clean
build would not have revealed.

What the runtime image pays, measured on the pinned base with `du -sk /` before and after,
Alpine 3.24.1, package count 30 to 32 to 40:

| | |
|---|---|
| `libxml2` and `libxslt` | 1,384 KiB |
| `gnutls`, plus nettle, gmp, p11-kit, libtasn1, libunistring, brotli-libs and libidn2 | 7,704 KiB |
| `/opt/yaz` itself, stripped: `libyaz.so.5` and `yaz-client` | 1,844 KiB |
| | **10,932 KiB** |

`gnutls` and the seven packages behind it are **70% of that**, 85% of the package cost
alone, and buy Z39.50 over TLS, which no surveyed target uses: every one answers plaintext.
Removing them is two edits rather than one, `./configure --without-gnutls` and dropping
`gnutls` from the runtime package line, and it is a capability decision rather than a build
tidy-up.

**The size is not the cost. The advisory stream is.** The three libraries and everything
they pull in carry **94 distinct CVE ids** in Alpine's security database: 52 against the
gnutls group, of which gnutls alone accounts for 36, and 42 against libxml2 and libxslt.
Counted at two scopes, v3.24 main alone and v3.24 with v3.21 and v3.19 across main and
community, which agree. They land on the scan that blocks a release, which refuses a
fixable HIGH or CRITICAL, so each one is a release held until the base image carries the
fix.

**All three are equally optional to the build**: YAZ offers `--with-xml2` and `--with-xslt`
beside `--with-gnutls`, and a build without any of them links none of them. So the 52 is
the price of TLS only against a judgement, not against a build constraint. The judgement is
about record handling: the catalogue records this application exists to read are parsed and
converted through libxml2 and libxslt, so dropping those would cost a feature, while
dropping gnutls would cost an encrypted transport that no surveyed target offers. That is
the argument for treating the 52 as separable and the 42 as not, and it is a claim about
what this application needs rather than about what YAZ requires.

**Nothing watches the library itself.** `/opt/yaz/lib/libyaz.so.5` is compiled here rather
than installed from a package, so no package database lists it and the image scanners
enumerate nothing for it: they read package manifests and lockfiles, and a C library built
from a tarball appears in neither. A YAZ advisory reaches this repository only through the
dependency bot watching upstream's release tags, and the version and its hash are then
bumped by hand together.

**What that TLS is worth is worth knowing.** YAZ verifies the peer's certificate only
when asked: the ZOOM option `check_cert` arrived in 5.38.0 and defaults to off, and this
application sets it on every connection, with no switch to turn it off. An `ssl:` target
whose certificate does not verify against the system trust fails its connect, and a `tcp:`
target never reaches the check.

**The install prefix is load bearing.** libtool records `/opt/yaz/lib` as `yaz-client`'s
RUNPATH, which is why the binary resolves its library with no `LD_LIBRARY_PATH` and no
symlink into `/usr/lib`, and why the tree has to land at exactly that path. A Python client
should load the library by absolute path for the same reason.

#### The compile does not run on every build

`docker/build-yaz.sh` stamps the tree it produces with a **build id** naming the three
things that decide what gets built: the version, the sha256 of the tarball, and the sha256
of the recipe itself. Handed a tree already carrying that id it does nothing; handed
anything else it compiles. So the build stage can take a prebuilt image as its base and an
ordinary build becomes a layer fetch.

**The id deliberately names nothing about the environment**, and that is the second
attempt. It briefly carried the musl version, so the runtime stage could refuse a library
built against a different libc. That was wrong in three ways at once. The value had to be
read before the compiler was installed, and installing it can move musl, because
`musl-dev` depends on an exact musl version. It said nothing about libxml2, libxslt or
gnutls, which libyaz also links. And it was **too strict**: measured, a YAZ compiled on
Alpine 3.24.1 against `musl-1.2.6-r2` loads and runs clean on Alpine 3.21.7 against
`musl-1.2.5-r11`, three Alpine releases apart, with `LD_BIND_NOW` set so nothing is
deferred to first call.

**That is one ordered pair, and which pair it is matters.** It runs a newly built binary
against an older libc, which is the harder direction, since symbols a new build expects
need not exist in an old library. The scenario the musl term was for is the other way
round, an older binary on a newer libc, so this result covers that case a fortiori.

So, at the strength the evidence carries: **on one pair three releases apart, in the harder
direction, a base image bump that keeps a YAZ built against the previous musl is not a
breakage.** That is a strong directional result and not a proof about every pair, and the
design does not rest on it either way. Where the ABI is compatible there is nothing to
detect; where it is not, **the load check below detects it**. What the version-and-digest
naming is worth is that the artefact is reproducible and attributable, rather than that it
averts a breakage nobody has yet been able to produce.

So the environment is not compared as a string. **It is checked by running the library**,
in the runtime stage, once its dependencies are installed: the shipped `yaz-client` is
executed and required to report the pinned version. That single line covers musl, all three
shared libraries, and the install prefix, since libtool baked `/opt/yaz/lib` into the binary
as its RUNPATH and a tree copied anywhere else cannot find itself. `LD_BIND_NOW` makes that
the whole `DT_NEEDED` closure rather than one library: everything must load and fully bind,
which is strictly more than the musl version string ever compared. **What it cannot cover is
what is loaded later by `dlopen`**, and gnutls does exactly that with p11-kit at TLS setup
time rather than at load. Moot while nothing here speaks TLS, and worth knowing before
anything does. The image smoke test
runs the same command again on the finished image, which is not duplication: the first
fails the build, in any build including somebody's own `docker build`, and the second
proves it in the artefact about to be published.

The stamp is compared once more in the runtime stage, against the tree it received. In an
ordinary build that cannot fire, because both stages inherit the same pins and copy the
same recipe file, so the two ids are equal by construction. It is a check on where the
`COPY` points, and narrower than that sounds in the safe direction: it does **not** fire
when the `COPY` points at a different subset of the same build, because the recipe writes
the same id into both `/opt/yaz` and `/opt/yaz-runtime`. Copying the full tree instead of
the runtime subset would pass this check and silently ship the headers, the documentation
and the two libraries the subset exists to leave out. It is not the guarantee that the
library works.

All of this is in this repository and in the published image's own Dockerfile. The build
pipeline additionally names its prebuilt image after the same facts so it knows when to
rebuild one, but that is a way of not paying the minute rather than a safety property.

The version and its hash are bumped by hand, together. The hash is **trust on first use**:
IndexData publish no signature and no checksum file beside the release, so it records the
bytes one fetch saw and pins them against a later substitution, which is the threat it can
actually address.

## Query cost

Listing endpoints are paginated and serialise a page in a **constant** number of queries.
`active_loan`, `my_status` and the reading-progress fields are not columns: they are
computed per request and depend on who is asking. The obvious implementation queries for
each of them per book, which is what this used to do, and listing 25 books cost 53 SELECTs
(`1 + 2N`). Each is now fetched once per page instead.

**`serialisation.books_to_out` holds the measured numbers**, and this page deliberately does
not repeat them: the count has been restated wrongly here twice, both times by someone
editing the sentence rather than measuring. The short version is that `GET /api/books` is
flat at 5 and at 25 books, and that a caller which fetches books *without*
`joinedload(Book.added_by)` pays one extra statement per distinct author, because
`BookColumns` reads that relationship.

`_latest_progress` is the one to copy if a new field needs the *newest* row per book rather
than one row per book. It ranks with a window function in a single statement rather than
fetching every row and picking in Python, so a member with a long reading history costs the
same as one with none.

If you add another per-request field it goes on `schemas.book.ViewerFields`, **not on
`BookOut`**, and it is batched the same way in `books_to_out()` rather than reached for
inside the loop. The two are one rule: a field on `ViewerFields` carries no default, so
declaring it and forgetting to write it fails to construct instead of answering 200 with a
plausible wrong value. `tests/routers/test_loans.py` holds exact counts, which is what
catches the batching half.

## Error responses

`errors.py` content-negotiates: a browser navigating to a non-API path gets a styled HTML
page from `templates/error.html`, anything else gets `{"detail": ...}`. A catch-all handler
turns an unhandled exception into a generic 500. The traceback is logged and **never**
returned: it names internal paths and can quote request data back to whoever triggered it.

The handlers are registered against **Starlette's** `HTTPException`, not FastAPI's subclass.
Routing failures (an unmatched path, a method not allowed) are raised by Starlette itself as
the base class, so a handler bound only to the subclass never sees them and every mistyped
URL falls back to a bare JSON 404.

## Decisions taken in the code

One line each; the reasoning is in [decisions.md](decisions.md).

- [The Shelf owns the privacy rule](decisions.md#the-shelf-owns-the-privacy-rule-and-the-ast-guard-is-gone), and the reading record is [a second privacy rule with one owner](decisions.md#the-reading-record-has-one-owner-and-it-is-a-second-privacy-rule).
- [The public shelf has no ownership arm](decisions.md#the-public-shelf-has-no-ownership-arm-rather-than-a-sentinel-viewer), rather than a sentinel viewer.
- [The mount serves the shell for a client route](decisions.md#the-mount-serves-the-shell-for-a-client-route-because-htmltrue-does-not), because `html=True` does not.
- [`SERVE_FRONTEND=false` is a flag on one image](decisions.md#serve_frontendfalse-is-a-flag-on-one-image-not-a-second-image), not a second image.
- [A cover is stored here, not hotlinked](decisions.md#a-cover-is-stored-here-not-hotlinked).
- [Alembic was adopted](decisions.md#alembic-adopted-rather-than-more-hand-written-alters) rather than more hand written `ALTER`s.
- [Settings are functions, not module constants](decisions.md#settings-are-functions-not-module-constants), and [`DATA_DIR` exists at all](decisions.md#data_dir-exists-at-all).
- [The ticker is one asyncio task and assumes one process](decisions.md#the-ticker-is-one-asyncio-task-and-assumes-one-process).
- [A catalogue source is a row, and its parser is not](decisions.md#a-catalogue-source-is-a-row-and-its-parser-is-not).
- [The provider order is the order sources are asked, and nothing else](decisions.md#the-provider-order-is-the-order-sources-are-asked-and-nothing-else), and [the first tier is a latency budget](decisions.md#the-first-tier-is-a-latency-budget-and-no-order-of-the-roster-covers-more).
- [The SRU server borrows the public catalogue's gate](decisions.md#the-sru-server-borrows-the-public-catalogues-gate-rather-than-growing-one).
- [OPDS is a discovery route](decisions.md#opds-is-a-discovery-route-and-the-atom-line-is-not-a-metadata-import-route), not a metadata import route.
- [The Z39.50 transport is a seam](decisions.md#the-z3950-transport-is-a-seam-and-the-client-behind-it-is-the-ctypes-binding-to-yaz), and [YAZ is compiled, not packaged](decisions.md#yaz-is-compiled-not-packaged-and-the-image-stays-alpine).
- [A test account is a column](decisions.md#a-test-account-is-a-column-not-auth_source-is-local), and [under proxy auth only a switch token beats the header](decisions.md#under-proxy-auth-a-token-beats-the-header-but-only-a-switch-token).
- [Types are generated, not hand written](decisions.md#types-are-generated-not-hand-written).

## Testing and CI

Two suites, each mirroring its source tree in a separate directory: pytest under
`backend/tests/` and vitest under `frontend/tests/`. [testing.md](testing.md) says how to work
in them, and the two `COVERAGE.md` registers say what each covers.

The pipeline runs both suites, the linters and the backend type check. A release tag also runs
the backend suite against a real Postgres server and a deeper property run, and refuses the
release if this document's generated parts no longer match the code. The released image is
built from the published tree, scanned, and started once before it is pushed.
