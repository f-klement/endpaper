# API reference

Base URL is the app's own origin. The OpenAPI schema is at `/openapi.json`, generated from
the code so it cannot drift from it, and it is the input to the frontend's generated client.
It is at the `user` level below: the schema carries every route's description, and that is
for members.

This page covers what the schema does not express: who may call what, and why a given
status code comes back.

## Authentication

Stateless JWT, HS256, seven-day expiry. Send it as `Authorization: Bearer <token>`. There
is no refresh token and nothing to revoke. See [security.md](security.md).

| Level | Meaning |
|---|---|
| public | No token required |
| user | Any valid token |
| owner | The member who added the book, or an admin |
| admin | An account with `is_admin` |

## Pagination

Listing endpoints return an envelope, not a bare array:

```json
{ "items": [ … ], "total": 128, "page": 1, "page_size": 24 }
```

`total` is the count of rows **matching the filters**, not the length of `items`. The grid
needs it to know when to stop asking. `page` is 1-based; `page_size` defaults to 50 and is
capped at 200, which is what stops a caller requesting the whole library and undoing the
point of paging. Out-of-range values are a 422; a page past the end is an empty `items`
with the real `total`, not an error.

Ordering is always tie-broken by `id`, so paging is stable: two books with the same title
cannot swap between pages.

## Endpoints

### Auth

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/auth/config` | public | `{registration_enabled}`; read before anyone has a token |
| POST | `/auth/register` | public | 201 with a token. **403** if disabled, **400** if taken, **429** if rate-limited |
| POST | `/auth/login` | public | 200 with a token, **401** otherwise, **429** if rate-limited |
| POST | `/auth/switch` | **admin** | 200 with a token for a test account. **404** if the name is not one, **401** on a wrong password, **429** if rate-limited |
| GET | `/auth/me` | user | The current account |
| POST | `/auth/logout` | public | 204. Clears the cover cookie; the token is the client's to discard |

The first account becomes admin. Under `local` that is the first to register; under `ldap`
and `proxy`, where `register` is 403 and admin normally comes from a configured group, it
is the first person to sign in. Without that rule a deployment with no admin group
configured would have a library nobody could administer. For the same reason an existing
admin is never demoted by switching an existing deployment to a directory: the demotion
only happens when an admin group is actually configured and the account is not in it.

`ALLOW_REGISTRATION=false` blocks new signups without affecting existing accounts, and is
read per request.

Login accepts passwords shorter than the registration minimum on purpose, and reports the
same message for an unknown username as for a wrong password. Both are explained in
[security.md](security.md).

`/auth/switch` exchanges a password an admin supplies for a session on an **admin-created
test account**, which is the only way to see the library as an ordinary member sees it
under `ldap` or `proxy`, where `/auth/login` cannot reach a local password. It takes the
same body as `/auth/login` and returns the same `Token`, cover cookie included.

Two refusals are the whole of it, and the server owns both whatever the client sends. The
target must be a test account: a directory-backed account is **never** one, in any mode,
because an admin able to mint a session for a directory member could read that member's
private books. And the password is required and checked. Unlike `/auth/login` the two
refusals differ (404 and 401), because the caller is an admin who can already list every
account, so there is nothing left to enumerate.

Under `proxy`, the token this returns overrides the identity in the proxy's header until it
is discarded, and only a token naming a test account does. See [security.md](security.md).

### Books

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/api/books` | user | Paginated. Filter with `q`, `status`, `ownership`, `format`, `lending`, `no_label`, `discuss`, `series`, `author`, `location`, `collection_id`, `unfiled`, `unrated`, `tags`, `sort` |
| POST | `/api/books` | user | **409** on an ISBN already in the catalogue, or on a Calibre record (`calibre_uuid` identifier) or a store record (`asin` or `google_books` identifier) a Book the caller can see already carries. **409** with `code: in_trash` where only Books in the caller's trash view hold the ISBN and one of them another member added |
| POST | `/api/books/scan` | user | Same, named for the scan flow |
| GET | `/api/books/tags` | user | The seeded vocabulary plus the invented tags the caller can already see |
| POST | `/api/books/tags` | user | Invent a tag. Returns the existing one on a name clash |
| DELETE | `/api/books/tags/{id}` | user | Only a custom tag. **400** for a seeded one |
| GET | `/api/books/lookup?isbn=` | user | Metadata lookup, **404** if unknown |
| GET | `/api/books/export?format=csv\|txt\|html\|marcxml` | user | File download, not paginated. `marcxml` needs library mode, **403** without |
| GET | `/api/books/search?q=&harder=` | user | Free-text search for the add flow. Needs no API key. `harder` also asks the slow catalogues |
| GET | `/api/books/series` | user | Every series, with the gaps in it |
| GET | `/api/books/authors` | user | Everybody credited on the shelf, with counts, spellings and merges |
| GET | `/api/books/authors/suggestions` | user | Names that look like one person, each with the name a batch would keep. `matcher` names the strategy: `default` is every rule, `exact` keeps only the rules that group on an equal value and drops the ones that compare names in pairs. A matcher can only take rules away, so none proposes a group `default` does not. `keep_name` is **null** where the group is held back, which is where folding it would repoint a merge somebody already made |
| POST | `/api/books/authors/merge` | user | `{keys, keep_name}`. Says two spellings are one person. **404** for an author the caller cannot see |
| POST | `/api/books/authors/merge/batch` | user | `{groups: [{keys, keep_name}]}`. Folds several groups as one transaction: all of them or none. Each group keeps one of its **own** names, at least two keys, groups may not share a spelling, and the batch is bounded twice: by groups, because a batch cannot honestly exceed what one proposal offers, and by spellings, because the spellings are what is written. **404** for an author the caller cannot see, **409** for a group that would repoint a merge somebody already made |
| DELETE | `/api/books/authors/aliases/{id}` | user | 204. Undoes one merge. **404** for one the caller cannot see |
| GET | `/api/books/authors/authority` | user | What the authority files hold under a name. `author` is a key or any spelling; `q` retypes the search and forces the name route. Writes nothing. **503** if the file is unreachable, because nothing here is blocked by that |
| GET | `/api/books/authors/wikipedia` | user | `lang` is `en` or `de`, the language the reader chose in the app rather than the browser's. One row per author carrying a confirmed `wikidata` identifier and none for anybody else, so the button a client draws from this is a property of the shelf rather than of the network. `language` names the Wikipedia edition `url` points at, or is **null** where the URL is the Wikidata item's own page, which is what an author with no article anywhere and an unreachable Wikidata both fall to. Never **503**: nothing here is a supplier, so an outage costs the language and not the link. Reads which language editions exist and no article text: `docs/featurelist.md` refuses author biographies and this does not touch that |
| POST | `/api/books/authors/identifiers` | user | `{author, scheme, identifier}`. Says a candidate record is this author's. Confirming a `gnd` also stores the ISNI, LCNAF number, VIAF cluster and ORCID iD that record carries, each only where it carries exactly one, the Wikidata item where the record links at most one and Wikidata's own lookup of the GND number names no other, so an item may be stored where the record links none, **and the six national library numbers (`blbnb`, `arbabn`, `bne`, `ptbnp`, `iccu`, `bnchl`) from the VIAF cluster it names**, all re-read by the server and never from the body. A cluster that does not name the confirmed GND record back is discarded rather than stored. Where VIAF produces no cluster at all, the six are read from the Wikidata item instead: one source answers per confirmation, never both, so the two can never disagree. **409** for retyping one already held |
| DELETE | `/api/books/authors/identifiers/{id}` | user | 204. The only correction there is: an identifier is removed and re-imported, never edited |
| GET | `/api/books/locations` | user | Distinct shelf locations, most-populated first |
| GET | `/api/books/duplicates` | user | Books that look like the same work |
| GET | `/api/books/trash` | user | What the caller has deleted and could put back |
| DELETE | `/api/books/trash` | user | Deletes for good every book in the trash the caller added, and an admin also every one with no recorded adder; leaves the rest. Returns `{purged}`, counting only those destroyed |
| POST | `/api/books/merge` | user | Fold several entries into one. **409** when an entry other than `keep_id` was added by another member or by nobody and the caller is not an admin: nothing is merged. **409** also when Postgres aborted the merge to break a deadlock with another change to the same Books: nothing is merged, and the same request can be sent again. **409** `code: held_twice` when two of the entries are each put aside for a live pickup, or one is put aside and another on loan: nothing is merged. **409** `code: copy_on_loan` when an entry other than `keep_id` is out on loan, or went out while the merge ran: keep that one, or return it first. **409** `code: record_set_book` when any entry is a vendor's licensed ebook: nothing is merged |
| POST | `/api/books/bulk` | user | One verb applied to a selection of books |
| POST | `/api/books/covers/backfill?after_id=` | user | Fetch and store the covers of books that have none. Bounded per run: send the reply's `next_after_id` back to carry on, and it returns 0 at the end. `after_id` is 0 to 2^63-1; outside that is a **422** |
| GET | `/api/books/{id}` | read | **404** if absent *or* invisible |
| DELETE | `/api/books/{id}` | write | 204. Moves it to the trash, reversibly. **409** `code: copy_on_loan` for a copy out on loan or put aside for a reader: return it, or close its pickup, first |
| POST | `/api/books/{id}/restore` | trashed | Puts it back, with everything on it but a loan of its file, which the trash ended |
| DELETE | `/api/books/{id}/permanent` | trashed | 204. Destroys it and its cover file. **409** for a book another member added, or for one with no recorded adder unless the caller is an admin; it stays in the trash |
| PATCH | `/api/books/{id}/privacy` | **owner** | **403** for another member; **409** `code: approval_copy_stays_public` for a member making private a copy in an approval collection |
| PUT | `/api/books/{id}/status` | read | Sets *your* status only |
| PUT | `/api/books/{id}/refresh` | write | **400** without an ISBN |
| POST | `/api/books/{id}/cover` | write | multipart; **400** wrong format, **413** too large |
| POST/DELETE | `/api/books/{id}/tags/{tag_id}` | write | Idempotent both ways |
| PATCH | `/api/books/{id}` | write | Correct title, author, year, series or location, and the copy's details. `existing_number`, the number the copy carried before the app, is **422** in the shape of a label, a library card or an ISBN, whatever its check digit, and **409** with `code: existing_number_taken` where another copy, whoever can see it, carries it |
| PATCH | `/api/books/{id}/rating` | read | Your own 1 to 5, or null to clear |
| PATCH | `/api/books/{id}/ownership` | write | Whether a copy is physically here. **409** `code: lost_by_verb` for setting or clearing `lost`, save withdrawing a lost copy; **409** `code: ownership_moved` when the copy changed since it was read |
| POST | `/api/books/{id}/lost` | admin; in a household the adder or an admin | Mark a copy on the shelf lost. **409** `code: copy_on_loan` while it is out (declare the loan lost instead), **409** `code: not_on_the_shelf` unless it is owned |
| POST | `/api/books/{id}/found` | admin; in a household the adder or an admin | Put a lost copy back on the shelf as owned; its lost loan stays lost. **409** `code: not_lost` for any other copy |
| PATCH | `/api/books/{id}/collection` | write | File this copy into a collection, or `null` for none. **400** for an unknown collection |
| PATCH | `/api/books/{id}/discuss` | read | Offer to talk about this book, or withdraw the offer |
| POST | `/api/books/{id}/enrich` | write | Fill gaps from Google Books |
| GET | `/api/books/{id}/enrich/candidates` | read | Other editions, for picking the right one |
| GET | `/api/books/{id}/copies` | read | Every copy of this title the caller may see, this one included |
| POST | `/api/books/{id}/copies` | write | Record another copy of it. **201**. **409** `code: record_set_book` for a vendor's licensed ebook: the library's own copy is a book of its own |

"read" and "write" are the access rules in [security.md](security.md): read means the book
is public or yours; write additionally means public books are a shared shelf any member may
curate.

`/authors` and every literal path under it are declared before `/{book_id}` too, or the
first would be a request for the book with id "authors".

`/search` and `/bulk` are declared **before** the `/{book_id}` routes. FastAPI matches in
declaration order, so `/search` would otherwise be a request for the book with id
"search". `/export` is there for the same reason.

`q` matches title, author, ISBN or contents note, case-insensitively. `tags` is a comma-separated list of
ids combined with **AND**; non-numeric entries are ignored. `status=unread` matches books
with no `user_books` row as well as rows set to `unread`. `sort` accepts `title_asc`, `title_desc`, `author`, `year_asc`, `year_desc`, `newest` and
`series`. Series order sorts by name then index, with unserialised books **last**: mixing
them in by a NULL index would scatter them through the list rather than grouping them at
the end.

`unrated=true` lists what *you* have not rated. It is a correlated exists rather than a
reuse of the status join, and it names the table to correlate against explicitly, because
otherwise SQLAlchemy auto-correlates the subquery's own FROM away whenever a status filter
is also present and the request 500s. `ownership` accepts `owned`,
`not_owned` or `unknown`; `?ownership=unknown` is the query the whole bulk-confirmation
flow is built around.

`lending` accepts `happy`, `in_use` or `never`, and matches nothing on a book nobody has
answered for: null is not one of the three.

`no_label` accepts `spine` or `item` and keeps the owned copies nobody has yet confirmed a
label of that kind printed for, the selection that ends a cataloguing session in one print
job.

`collection_id` and `unfiled` are **two parameters for two questions**, and sending both is
a **400** rather than one silently winning. "Books in collection 3" and "books in no
collection" are alternatives, and a caller that asked for both has made a mistake worth
being told about: choosing one for them is how a filter quietly shows the wrong shelf. An
id no collection has selects nothing, rather than answering 404: this is a filter, not a
lookup.

`discuss=true` lists books **somebody** has offered to talk about, not the caller's own
offers. That is deliberate and matches what the grid draws: the marker is on every book
with an offer on it, whoever made it, so a filter scoped to the caller would hide half of
what it claims to select. It is a correlated exists and names the table to correlate
against for the same reason `unrated` does.

### Editing, rating and reading dates

`PATCH /{id}` is a partial update: an absent field is left alone and an explicit null
clears where the column allows one. That distinction is the whole point, and it is why the
handler uses `exclude_unset` rather than dumping the model. A null for a column the
database will not leave empty, which is `title` and nothing else today, is a **422** from
the body schema, rather than a 500 from the flush.

`PATCH /{id}/rating` needs only **read** access, like status, because a rating is one
person's opinion and changes nothing for anyone else. It deliberately does not touch the
reading dates: rating a book is not a claim to have finished it just now.

The reading dates are never sent by a client. They are stamped from status transitions;
see [data-model.md](data-model.md) for the rules.

### Willing to lend, and willing to talk

Two fields that look alike and are not.

`books.lending` is the library's standing answer to "would you lend this copy": `happy`,
`in_use` (wanted by its owner at the moment, so ask again later) or `never`. Null means
nobody has been asked. It is set through `PATCH /{id}` with everything else about the copy,
and it is **not** a fact about whether the book is out right now: that is `active_loan`.

`user_books.wants_to_discuss` is one member's "ask me about this book", set through
`PATCH /{id}/discuss` with **read** access, like status and rating. It creates the
`user_books` row when there is none, since a row appears only once somebody sets something.

The two per-member fields it produces on `BookOut` differ in scope, and that is the feature
rather than an oversight:

| Field | Whose | Why |
|---|---|---|
| `my_wants_to_discuss` | the caller's | Drives the caller's own checkbox |
| `discuss_with` | **everybody's** | A flag meaning "ask me" is worth nothing if only the person who set it can see it |

`discuss_with` discloses the usernames of members who opted in and nothing else. In
particular it says nothing about their reading status, which stays in `my_status` and stays
the caller's own.

### Reading progress

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/api/books/{id}/progress` | read | The caller's own entries, newest first |
| POST | `/api/books/{id}/progress` | read | 201. Exactly one of `page` and `percent`; optional `minutes` |
| DELETE | `/api/books/{id}/progress/{progress_id}` | read, own rows | 204 |

Read access is enough, like status and rating: a position is personal and changes nothing
for anyone else. Every query filters on `user_id` **as well** as on the book, so a member
never sees another member's progress even on a public book that both are reading.

**Exactly one unit.** `{"page": 64}` or `{"percent": 40}`, never both and never neither;
both and neither are a **422**. A percent exists for an audiobook and for a book whose
`page_count` no provider supplied. `page` must be at least 1, `percent` is 0 to 100, and
`minutes` is 1 to 1440. The same rule is a CHECK constraint in the database, because a
restore does not go through this schema.

Recording progress on an unstarted book **promotes it to `reading`** and stamps
`started_at`. A typed entry never sets `read`, whatever the page number (a KOReader
device reaching its last page does: see *KOReader progress sync*): `page_count` comes from a
metadata provider and is off by one often enough that the last page is not a finish
signal, and there is already an explicit control for finishing. A status change never
deletes progress rows, unlike the reading dates, which are derived and are cleared.

Another member's entry, and an entry belonging to a different book, are both **404**, not
403: a 403 would confirm the id exists. Deleting the last entry does not put the book back
to unread.

`BookOut` carries `my_progress_page`, `my_progress_percent` and
`my_progress_recorded_at`, all of them the caller's own. The percentage is **derived**,
never stored twice: `page / page_count` when the page count is known, else the recorded
`percent`, else null, clamped at 100. `ProgressOut` deliberately does not repeat it.

### Authors

There is no author table. `books.author` is a comma separated credit line, an author is a
name inside it, and `GET /authors` groups the column. Each entry carries a `key`
(casefolded, unaccented, punctuation turned to spaces), the `name` to show, a
`book_count`, every `spelling` on the shelf most used first, and `merged`, the spellings
folded in by a member with the alias row id behind each one.

**Link either; the key is not more durable than the name.** `GET /api/books?author=` takes
a key, a display name, or a spelling a merge has folded away, and resolves all three through
the library's alias rows, which is what keeps an old link working after a tidy-up,
**including a spelling no book carries any more**: the middle of a chain of merges is on
nothing, and resolving through the shelf instead of through the mapping answered it with an
empty library. A merge moves the key
too (folding "Le Guin" into "Ursula K. Le Guin" retires `le guin` as an entry key), so
nothing here is an identity in the sense a row id would be. The pages link the **name**,
because that is what the library's filter chip then shows back. An unknown name is an empty
shelf rather than a 404: this is a filter on a listing, and a stale bookmark should not be
an error page.

`GET /authors/suggestions` offers groups of names that look like one person, each with the
rules that produced it: `spelling` (the same name with the spaces moved), `initials` (an
abbreviated given name against a full one, which requires an abbreviation on one side or
every pair of people sharing a surname would be offered), and `fragment` (one name's words
sitting inside another's, which is what a credit line stored in catalogue order splits
into). It is a suggestion and never a verdict.

`POST /authors/merge` is reached two ways from the page, because a suggestion is not the
only case: accepting a suggested group, or selecting names by hand, which is the only path
to a **misspelling** (no rule joins `Tolkein` to `Tolkien`) and to a **rename** (one name
selected, a new one typed).

It takes `{keys, keep_name}` and writes **nothing to `books`**: it
records one row per spelling saying who that spelling means. `keep_name` is free text and
need not be a name any book carries, because "Le Guin, Ursula K." splits into two people
neither of whom is spelled correctly. A `keep_name` that is itself already folded into
somebody resolves to them, so one lookup is always enough. `DELETE
/authors/aliases/{id}` undoes exactly one merge, and since nothing was rewritten the shelf
returns to precisely what it was.

`BookOut` carries `authors`, the credit line split into the names in it, derived on every
serialisation and never stored. It costs no statement, and it exists so a client can link
each name without reimplementing the separator rule.

### Series, shelves and duplicates

`GET /series` returns each series with `missing_indexes`, which is the question a series
view exists to answer. Only gaps **below the highest number held** are reported: a series
with no known length has no meaningful missing past the end, and reporting one would invent
a book nobody said exists.

`GET /duplicates` matches on normalised title plus first author, **not** on ISBN. An
accidental exact repeat is already refused by the add door's 409, so the case left to
catch is the one it cannot see: a hardback and a paperback are the same book and two
legitimately different ISBNs. Matching is deliberately lossy, because this is a suggestion a
person confirms.

**The scan is unpaginated and the answer is capped**, which are two different statements.
Grouping needs the whole catalogue, because a pair split across two pages is two singletons,
so every request reads one row per visible book. What the cap cuts is the finished grouping:
`{groups, total_groups}`, where `total_groups` is every group the scan found that the caller
can merge and `groups` carries at most 200 books in all. A group the caller can merge is one
holding at least one entry they may fold away, and each entry says so in `may_merge_away`, which
is false for an entry out on loan, marked by `on_loan`; a group with no entry the caller may
fold away is left out, so it cannot fill the page. **It is a cap and not a page.** Nothing
resumes, because the rows here are the ones the caller is there to delete, so an offset would
name a different group on every request. A group is never split by the cap, and a group is
shown with at most the 20 members `POST /merge` accepts, chosen from the entries the caller
may fold away first, with `size` saying how many there really are: the card never sends more
ids than it renders, so showing more would be a button that cannot work.

**Deliberate copies never appear here.** Each instance is collapsed to one row before
the matching runs, so two paperbacks of one title are not offered for merge. They would
otherwise be the strongest match this endpoint can produce, and merging them destroys a
book the library holds.

`POST /merge` takes `{book_ids, keep_id}` and `keep_id` must appear in `book_ids`, spelled out
rather than inferred so a mistyped request fails instead of silently keeping whichever row
sorted first. Every entry but the survivor is deleted, so each must be one the caller added,
unless the caller is an admin; the survivor may be anybody's. The survivor absorbs only what
it is missing, and tags, notes, quotes, classifications, loans and statuses are repointed
rather than dropped. A classification both rows carry is dropped rather than moved (the pair
is unique per book, scheme and number), though the survivor takes its caption first if it had
none. The survivor is capped at 8 like every other book, and a merge that would carry it past
that drops the overflow. Where the same member holds a status on two of the merged rows, the
survivor's own row wins: deleting somebody's reading history to satisfy a unique index is not
an acceptable resolution.

Merging two rows that were copies of each other is a member saying they were never two
objects, and it works: the survivor is left the one item of its instance.

### Multiple copies of one title

A library that holds two paperbacks of one title owns two objects, and every per-object
fact in the catalogue (location, condition, what was paid, who has it) is already recorded
per book. So a copy is a **second book row**, an item of the same instance as the first.

`POST /api/books/{id}/copies` is the only way to make one. It takes the per-copy fields and
nothing else:

```json
{ "location": "Loft", "condition": "good", "format": "paperback" }
```

Everything about the work (title, author, ISBN, cover, series, description) and the tags are
taken from the book being copied. Nothing personal is: status, rating, progress, notes,
quotes and loans belong to a person and an object, and the copy is an object nobody has
read yet.
`is_private` is **inherited and cannot be set here**, because a public copy of a private
book discloses the book. The caller owns the copy, so `PATCH /{id}/privacy` can change it
afterwards.

Three consequences worth knowing before relying on any of them.

**Scanning a book already on the shelf still answers 409**, whether or not copies exist. The
overwhelmingly common reason for that scan is a second pass through the same bookcase, so a
copy is something a person asks for by pressing a button that says so, never something the
app infers. The 409 body carries `book_id` when the holder is visible, which is what lets a
client offer both actions: open the one we have, or add another copy.

**Each copy lends separately.** One open loan per book row, and a copy is a book row, so
"one is out and one is on the shelf" is expressible without any change to the loan rules.

**The library lists every copy**, and `copy_count` on every book payload says how many the
caller can see. Counting only visible copies matters: a member who makes their own copy
private does not thereby announce it on everybody else's card. Statistics count **items,
not titles**, so a library with a spare paperback has a total one higher than its number
of distinct works.

**A CSV round trip collapses them.** `/export` writes one row per copy, which is correct,
but re-importing that file creates one book: the importer matches by ISBN among the books
the caller can see, and a book the caller cannot see holds no row back. Both halves are
deliberate. A copy is something a person says they own, one press at a time, and an export
listing a book three times is an artefact of the export rather than evidence of three
paperbacks. Restore the whole library from `/api/backup` instead, which carries each row's
`instance_id` and reproduces the copies exactly.

### Collections

A collection is a named part of the shelf: physical and ebook, kept and sold, one person's
and another's. A book is in **one** or in none.

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/api/collections` | user | Every collection the caller may be told about, with their own `book_count` |
| POST | `/api/collections` | user | **201**. A name that already exists returns that collection, except a restricted one named by a non admin, which is **409** |
| PATCH | `/api/collections/{id}` | user | Rename. **404** for an id the caller may not be told about, **409** if another collection has that name |
| DELETE | `/api/collections/{id}` | **admin** | 204. Its books are unfiled, never deleted |
| PUT | `/api/collections/{id}/access` | **admin** | Body `{"access": "open" \| "reserved" \| "restricted" \| "approval"}`. **404** for an id the caller may not be told about. **409** `code: lent_from` for `restricted` while a copy on the shelf is out. Filing into an open or reserved one stays any member's; into or out of an approval one is an admin's; a restricted one is named to admins alone, save the create's 409 |

Names are unique **case insensitively** and outside ASCII too, enforced by a unique index on
a stored fold of the name rather than on `lower(name)`, which SQLite evaluates and which
folds only the 26 ASCII letters. Creating one
with a name already in use returns the existing row rather than an error, because somebody
typing a name that is there means that collection; renaming **onto** an occupied name is a
409, because that would silently merge two shelves.

Deleting is admin only, the same asymmetry as `DELETE /api/books/tags/{id}` and for the same
reason: creating is additive and undone by deleting, while deleting strips a label off every
book in the house at once with no undo.

**A collection is shelving, never permission.** Filing a book into one changes nothing about
who can see it: a book's visibility is `is_private` and nothing else.

**The label is filtered, not only the count.** A collection is listed to a member when a book
they can see is filed in it, when a book they can see in the trash is, or when no book at all
is:
the name of a shelf holding only books you cannot see is the evidence that those books exist.
The same question answers the rename and every write that files a book, so an id the caller
may not be told about gets the answer an unused id gets. Deleting is the exception and stays
open to any id: it is admin only, it returns no name, and refusing there would strand a
collection holding only another member's private books with nobody able to remove it. A collection with nothing in it is listed
to everybody, because it names no book and so discloses none, which is also what keeps the
shelf you just made on the page you made it on. One consequence: a `book_count` of 0 means
empty or holding only books you can see in the trash, never holding books you cannot see.

A collection is hidden while it holds one book you cannot see and listed again once that book
is destroyed. That reads backwards and is correct: the rule tracks what there is to disclose.

Two things this does not close. A name that is already taken is still answered by the create
with the existing row and by the rename with a 409, so a guessed **name** still confirms a
collection exists; what it does not buy is filing anything into it. And `id` is published
and is a consecutive integer, so a filtered list reading 1, 2, 5, 9 still says rows exist
between them or were deleted.

`BookOut` carries `collection_id` and `collection_name`. The name is a projection of the row
the id names, assembled per request in one statement for the whole page, so a rename is
visible on the next fetch and nothing has to be migrated.

Two interactions worth knowing.

**Per copy.** Two copies of one title are two objects, and each carries its own collection.
`POST /api/books/{id}/copies` does not inherit it: a new copy is unfiled unless the payload
names one. `copy_count` still counts every item of the instance across collections, so a library
filtered to one collection can show a book whose card reads 2: it answers "how many do we
own", not "how many are on this screen".

**Not a duplicate rule.** `/duplicates` ignores collections, and the add door's ISBN rule
is library wide rather than per collection. A **merge** fills the survivor's empty collection
from a loser's, like `location`, and never overrides one it already has. Adding "the same book" to a second collection is
therefore a **copy**, made with the copies endpoint, not a second Book of its own.

### Bulk actions

`POST /bulk` takes `{book_ids, action, value}` and answers with a three-way count:

```json
{ "updated": 12, "unchanged": 3, "skipped": 1 }
```


| Action | `value` |
|---|---|
| `add_tag`, `remove_tag` | a tag id |
| `set_status` | a reading status |
| `set_ownership` | an ownership status |
| `set_location` | free text; an empty string clears |
| `set_collection` | a collection id; null or an empty string unfiles them |
| `delete` | none; a copy out on loan or put aside for a reader stays, counted `unchanged` |

One endpoint rather than six, because every verb shares the same three steps: resolve the
ids the caller may actually touch, apply, and report. Six handlers would be six copies of
the permission walk, and the fifth one added would be the one that forgot it.

`skipped` covers both halves of "not yours to change", ids that do not exist and ids
belonging to another member's private book. Distinguishing them in the response would
disclose which of the two it was.

### Ownership

`PATCH /{id}/ownership` sets one book. A selection goes through `POST /bulk` with
`set_ownership`, like every other bulk verb.

`skipped` is **not an error**. A selection can include a book the caller may not modify,
and reporting success for it would be a lie. `unchanged` separates "already set" from
"changed", so the client can say what actually happened. `book_ids` is capped at 500.

### Labels

Routes under `/api/labels`: the sheets and printer profiles a job may name, two doors taking
the same body, so the count a dialog shows is the sheet that prints, and a calibration page:

| Method | Path | Answers |
|---|---|---|
| GET | `/api/labels/stocks` | Each sheet a job may name, the built in ones first: `name`, `built_in`, `per_sheet`, `symbology`, `columns`, `rows`, and its geometry in millimetres (`page_width_mm`, `page_height_mm`, `label_width_mm`, `label_height_mm`, `left_mm`, `top_mm`, `pitch_across_mm`, `pitch_down_mm`, `corner_radius_mm`). Needs a session; not rationed |
| PUT | `/api/labels/stocks` | Admin only. Replaces the library's own sheets with the list sent, in the same shape less `built_in` and `per_sheet`, and answers every sheet |
| GET | `/api/labels/profiles` | Each printer profile: `name`, `right_mm`, `down_mm`. Needs a session; not rationed |
| PUT | `/api/labels/profiles` | Admin only. Replaces the printer profiles with the list sent, and answers them |
| POST | `/api/labels/plan` | JSON: `pages`, `printable`, `skipped`, each placed label's `book_id`, `title`, `page`, `slot` and `barcode`, and each refusal's `book_id`, `title` and `reason` |
| POST | `/api/labels/pdf` | `application/pdf`, saved as `endpaper-<kind>-labels-<date>.pdf`. **409** when no label is placed |
| POST | `/api/labels/calibration` | `application/pdf`, saved as `endpaper-calibration-<date>.pdf`: one sheet with every label's outline and a crosshair on each corner. The body is `{stock, profile}` |
| POST | `/api/labels/printed` | `{stamped, skipped}`. The body is `{book_ids, kind}`, sent once the member confirms which labels came out: it stamps that kind's printed time on each copy a label door would print for (seen, owned, and numbered for an item label) and counts every other id `skipped`. Not rationed, and refused to a station |

The body is `{book_ids, kind, stock, scheme, profile, start_at, author_mark, call_number, location}`:
`kind` is `spine` or `item`, `stock` a sheet's name, `scheme` a classification scheme code,
`profile` a printer profile's name or null. An unknown stock, scheme or profile, or a
`start_at` past the sheet's last slot, is **400**.
`book_ids` is capped at 500 and `skipped` counts as `/bulk` does: an id naming nothing and
one naming a copy the caller may not see are one bucket. A reason is `not_owned` (wanted or unconfirmed), `withdrawn`, `lost`,
`no_call_number`, `no_accession`, `cannot_draw` or `does_not_fit`. An item label's `barcode`
is its accession number, which `GET /api/books/accession/{code}` resolves. The plan door has a
rate limit of its own; the PDF and calibration doors share another (`docs/security.md`).

A sheet of the library's own is held to the check every built in sheet passes: its grid fits
its page, it holds at most 1000 labels, its corner radius fits the label, and a label holds a
nine digit code. A sheet that fails it, a name a built in sheet has, or a name given twice is
**400**, and nothing is written. Each list holds at most 50 entries. A printer profile moves the print by
at most 5 mm either way on each axis: positive `right_mm` moves it right and positive
`down_mm` down. Past that is **422**, as is a sheet length past 5080 mm.

### Google Books

Three endpoints share one gate. Both the toggle and the API key are admin settings, and a
**400** naming which one is missing comes back if either is absent. The message says who
can fix it and never echoes the key.

| Endpoint | For |
|---|---|
| `GET /api/books/{id}/enrich/candidates` | The editions to choose between |
| `POST /api/books/{id}/enrich/apply?overwrite=` | Filling in from the chosen one |
| `POST /api/books/{id}/enrich?overwrite=` | Filling in without asking, from the best match |

The UI uses the first two. The button opens a picker and **nothing is written until an
edition is clicked**, because choosing automatically is wrong often enough to matter: a
paperback and its hardback are the same book, different page counts and different covers,
and a catalogue will happily return the other one.

**The candidates come from two places, and the rule between them is worth knowing.** Open
Library merges printings under a *work*, and `GET /{id}/enrich/candidates` asks that
cluster with the book's own ISBN: every row in it is a printing of the same book by Open
Library's own merge rather than by a title match. Underneath it sits the free text search
across every catalogue the library has switched on, which is the only answer for a book
with no ISBN, for a work Open Library has not merged, and for a good deal of German
publishing, where Open Library returns 404. A new install has every catalogue on except
Google Books; see the provider list below.

**Open Library switched off answers no cluster at all**, because nothing else here holds
one. The search half still answers, so the endpoint degrades rather than failing.

Three rules hold that together:

* **The cluster leads, and never fills the page.** It is capped one row short, so a work
  merged wrongly is never the whole answer.
* **A printing declaring another language is dropped, and one declaring the wanted
  language is ranked first.** A work spans translations, and an English printing cannot
  fill in a German copy's publisher or page count. An entry declaring **no** language is
  kept, because 22% to 33% of live entries declare none and the wanted printing is often
  among them. Where no entry declares the wanted language, nothing in the payload can pick
  it out and the search half is what answers: that residual is why the cluster is capped
  one row short.
* **Rows are deduplicated on the ISBN alone.** Every row here shares a title and an
  author by construction, so anything looser collapses the page to one row.

`POST /enrich` keeps the automatic behaviour for a caller that wants it. Both share the
merge rule, and it is the server's rather than the client's: only empty fields are filled
unless `overwrite=true`, so a publisher somebody typed by hand is never quietly replaced.
Neither ever takes the ISBN: a chosen printing's ISBN is not this copy's, and the column is
unique among uncopied rows so writing one could collide with a book already here.

Candidates are read only evidence. A Member selects one through `POST /enrich/apply` before
its categories, series, Google Books volume id or Classifications reach the book. Automatic
enrichment writes what Refresh Metadata writes, less the title: subtitle, author, publisher,
year, description, language, page count, contents note and cover. Neither writes the others nor reports
them in `updated_fields`, because nobody chose the record. The volume id says which volume
the book is, and a wrong one silently drops the book out of the store identifier backfill.
The exception is a record found by the book's own Google Books volume id and carrying that
id: it records it.

The candidates endpoint deliberately carries no `suggested_tag_ids`: that book already has
tags, and they are somebody's deliberate choice.

**A catalogue record the response schema refuses costs one row, on this endpoint and on
`/api/books/search` alike.** Both answer with the same model built straight from a
catalogue, and both go through one builder for that reason: a record carrying more headings
than a book may hold loses the ninth rather than the whole result, and a caption longer than
the column loses that heading. The headings are ordered by scheme before the cut, so a Dewey
number outranks a subject heading whichever catalogue supplied it. One record can exceed
the ceiling by itself: a Library of Congress record carries up to 14 LCSH headings beside
its two classifications, and the parser emits the classifications first for that reason.

**Classifications are the exception, and are added rather than merged.** `overwrite` does
not reach them: a heading is a catalogue's citation, not a value somebody typed, so there is
nothing here to overrule. A Member selected candidate adds the headings the book does not
already carry, fills in a caption where it had none, and never replaces a caption already
stored. `POST /enrich/apply` reports `classifications` in `updated_fields` when one changes.

**Neither needs an API key.** Enrichment runs the merged ISBN chain when the book has an
ISBN and the ranked search when it does not, so a 978-3 book Google does not carry is
filled in from the DNB instead of reporting that no key is configured. Google joins in as
one more source when a key is set.

### Free-text search

`GET /api/books/search?q=&limit=&lang=&harder=` is how a book with no barcode, a damaged
one, or one printed before ISBNs existed gets added. **It needs no API key.**

It answers with an object, not a bare list: `matches`, plus `asked` and `unasked` naming
the catalogues this fan out did and did not reach. See *Searching harder* below.

The search sources, in three tiers, all asked concurrently:

| Tier | Sources | For |
|---|---|---|
| Primary | Open Library, K10plus, DNB | Breadth and covers; German and European publishing; German legal deposit |
| Regional | BnF, Library of Congress, Austrian National Library, National Library of Greece | French; Spanish, Portuguese and Latin American; Austrian imprints; Greek publishing |
| Keyed | Google Books | The blurb and the categories, when an API key is configured |

Regional sources are ranked one point below the primaries, so they surface the books
nobody else holds without reordering the ones everybody does. That penalty applies only
when they are the sole source for a row.

Three things happen to the results, and each exists because leaving it out produced a
visibly wrong answer:

* **Denoising.** Digitised copies, audiobooks and sound recordings are filtered out by
  extent and resource type. A scanned copy of a novel is a real catalogue record and a
  wrong answer to "which book am I holding".
* **Merging.** One book found by several catalogues is one row, matched by ISBN or by
  title, author and year, with the gaps filled from every source that answered. Two rows
  naming different languages are never merged: a translation is not the same book. A merged
  row takes `classifications` from the first source that has any, and an **empty list counts
  as no answer**. Two populated lists are not unioned: the leading source's win.
* **Ranking.** The SRU catalogues return catalogue order, which is roughly newest first.
  Results are scored against the query: how much of it a row accounts for, then how
  complete the row is, then how recent. Completeness can never outrank matching.

`lang` is the reader's own language and breaks ties only, so an English title searched
from a German interface still returns the English book first.

A source that fails is skipped rather than failing the search, and a source that has not
answered within `SEARCH_DEADLINE_SECONDS` is cancelled. One national catalogue having a
bad afternoon degrades the results, not the latency.

#### Searching harder

A catalogue can be slow enough that the shared deadline cancels it before it ever answers,
which makes it a burned connection and never a record. Switching such a catalogue on would
therefore change nothing, so it is left out of the ordinary search and reached by asking
for it: `harder=true`, under a longer deadline of its own.

Nothing is left out on the ISBN path and nothing needed to be. That chain asks one source
at a time and stops at the first hit, so a slow catalogue there is reached only when every
faster one has already missed, which is exactly when a reader wants it.

`harder` is a request rather than an instruction, and three things can make the answer an
ordinary search anyway: this library has no such catalogue switched on, the one long fan
out allowed at a time is already running, or the query reduced to no usable terms. The
response says which catalogues were reached rather than leaving a client to infer it:

| field | meaning |
|---|---|
| `asked` | the catalogues this fan out reached |
| `unasked` | the switched on catalogues it did not, which is exactly what asking harder would add |

So a client offers the second search when `unasked` is not empty, and never has to guess
whether the first one already ran.

**An empty `asked` beside a non empty `unasked` is a distinct state from finding nothing**:
every catalogue this library has switched on is a slow one and nobody has asked for them
yet, so "no matches" would be a claim about the book from a request that asked nobody. Both
empty is the other way of asking nothing, and it is the reader's doing rather than the
library's: a query of two characters can reduce to no usable terms, `and` and `a b` both
do, and nothing was asked because there was no question. The two are told apart by
`unasked` and not by `asked` alone.

**Which catalogues are slow is a property of the catalogue, not a setting.** It is decided
from measured latency against the ordinary deadline, and the settings screen says so on the
row, so a catalogue that is off because it is slow does not read as one that is broken.

Deduplication is **across** sources only, never within one. Two printings of one book share
a title and an author, and choosing between them is the entire point of the picker.

`q` is 2 to 200 characters and `limit` is 1 to 20, both validated before any upstream call.
Results carry `suggested_tag_ids` and a `source` naming every catalogue that found the row.

**Nothing is written by a search.** The client prefills its confirm step from the chosen
result and posts it back to `/api/books/scan`, exactly as the ISBN path does.

`enrich` fills gaps only unless `overwrite=true`, which the UI never sends: a typed-in
publisher is a correction and outranks anything upstream says. It answers with
`updated_fields`, which is what makes it honest: finding the volume and having nothing to
add is the common case, and reporting plain success there is indistinguishable from a broken
button. An upstream failure is a **502**, not a 500. The fault is Google's, and a 500 sends
whoever is on call looking at the wrong service.

### Importing from Goodreads

A Goodreads export is read by the library import, `POST /api/imports/csv` with a preview
first, under *Importing a library* below; there is no route of its own.

There is no Goodreads API to connect to: they stopped issuing developer keys in December
2020. A CSV export is the only route in, and linking out to their search is the only other
integration available.

Identifier columns in an export are **spreadsheet formulas** (`="9780441013593"`), which is
the one trap that makes an import silently match nothing. Only the three exclusive shelves
map to a status (`read`, `currently-reading`, `to-read`); anything else is counted in
`skipped`. Statuses are written to the **importing member's** `user_books` rows only.

Books created by an import get `ownership=unknown`, never `owned`. See
[data-model.md](data-model.md).

### Metadata lookup

`GET /api/books/lookup` asks the lookup sources in two phases, then any picked registry catalogue, and merges what comes back.

**Phase one, asked together:** the **Deutsche Nationalbibliothek** and **K10plus**, the
union catalogue of the German library networks. Both are free, need no key, and are the
two fastest sources here that answer broadly: 0.26s and 0.51s at the ninetieth percentile
over the 500 ISBN sample below. They are asked together, so the pair costs the slower of the two rather than
the sum. Their records are merged field by field,
nothing overwritten, so a page count from one and a subject heading from the other land on
the same book.

**Phase two, asked in turn, only if neither knew the book:** the **National Library of
Greece**, then the **Polish National Library**, then the **Royal Danish Library**, then
the **SBN**, Italy's union catalogue, then **PORBASE**, Portugal's, then the **National
Széchényi Library**, Hungary's, then the **Slovak National Library**, then **Open
Library**, then the **Austrian
National Library**, then the **Czech National Library**, then the **Spanish National
Library**, then **LIBRIS**, the Swedish union catalogue, then **Melinda**, the
Finnish one, then **BIBSYS**, the Norwegian one, then the **Biblioteca Nacional
Argentina**, then the **Biblioteca Nacional de Uruguay**, then **Google Books**. Phase two
stops at the first hit, so it is ordered by how often a source answers a book phase one
missed: of 278 such ISBNs in 500, and 100 more in frames of 50 Polish, 50 Danish and 50
Hungarian ones, Open Library answers 90, the NKP 43, the BNE 40, LIBRIS 9, and Melinda and
BIBSYS 7 each, Melinda first as the faster. **A catalogue asked only about its own
registration groups is placed on those ISBNs alone**, since moving it changes the walk for
no other `978` book in a named group: on its Greek books the NLG answers 34 to Open Library's 4, on its Polish
ones the Polish library 30 to Open Library's 4, on its Danish ones the Royal Danish Library
29 to Open Library's 1, on its Italian ones the SBN 26 to Open Library's 13, on its
Portuguese ones PORBASE 25 to Open Library's 11, on its Hungarian ones the National
Széchényi Library 17 to Open Library's 3, on its `978-80` ones the Slovak National Library
4 to Open Library's 1, and on its `978-3` ones the ÖNB 1 to Open Library's 3 and the NKP's
0. The Czech National Library answers 40 of those `978-80` books and carries no remit, so it
is asked about them too, after Open Library. The Polish, Danish and Hungarian frames are there because the
500 hold no Polish, Danish or Hungarian ISBN. A `979` ISBN, or one whose group cannot be
named, reaches every such catalogue, so that lookup asks all seven before Open Library: their
measured p90s sum to about 3.4 seconds, and each Z39.50 catalogue that cannot be reached adds
up to its ten second timeout, since a lookup has no overall deadline. Open Library is the broadest source and much the slowest, which is why it is here
rather than in phase one. **After phase two come the catalogues an admin picked from the
registry**, in the registry's order and on any ISBN, so a pick costs a request only on a book
every other catalogue missed.

**Google Books and the Argentine and Uruguayan national libraries need a credential, and
only Google Books costs money**, which is why those three are last. Google Books has a key, a quota and a bill attached, so it is
last and an ordinary lookup spends no quota at all. The Argentine and Uruguayan national
libraries each need a login and charge nothing: each library publishes a username and
password on its own page for librarians and Endpaper carries those pairs, so every install
asks them, and they sit after every source measured on that sample and before the one with
the bill. The Argentine catalogue answers ten of the fifty Argentine ISBNs in that sample,
four of which no other free source in the chain holds; the Uruguayan one answers 26 of the
fifty Uruguayan ISBNs, eight of which nothing else holds.

**A login this library enters wins over the one Endpaper ships, and a login the deployment
pins wins over both.** So an institution with its own arrangement with either library uses
that arrangement. The settings screen says which of the three a
catalogue is using, and removing one an admin entered falls back to the shipped pair rather
than to nothing.

**A national catalogue is never in phase one**, however well it does on the whole sample.
Phase one is paid on every lookup by every install, and what a national catalogue answers
is concentrated in the country it serves: the NLG answers 34 of the books phase one missed
and **all 34 are Greek**. Pooled over ten countries that reads like the best second slot
there is. A Greek library can promote it in Settings, which is what the provider list is
for. A union catalogue can hide the same shape: the SBN answers more of the 500 than the DNB
does, 45% of them Italian, but **26 of the 30 books it adds to phase one are Italian**, so
phase one judges a candidate by the books it would add rather than by everything it answers.

**And in phase two it is asked only about the ISBNs it could hold.** An ISBN names its own
registration group, `978-3` for German language publishing, `978-960` and `978-618` for
Greek, `978-83` for Polish, `978-87` for Danish, `978-9974` for Uruguayan, `978-88` for
Italian, `978-972` and `978-989` for Portuguese, `978-963` and `978-615` for Hungarian,
`978-80` for Czech and Slovak, and a
catalogue whose collecting remit is one of those is skipped for a book from another. So a
German library stops paying a round trip to Athens on every scan the German pair misses.
Measured over the same 500 ISBNs, for the chain that needs no credential: **2.376s per
lookup becoming 1.263s**, and **2,325 phase two requests becoming 781**, for the same 429
books.

**The Spanish National Library declares no remit**, unlike the two above it, and that is a
measurement rather than an omission: it alone answers four books outside `978-84`, one
Portuguese, one Argentine and two Uruguayan. A remit would stop it being asked about them.

**Any lookup that reaches phase two can reach three national catalogues**: the Czech, the
Spanish and the Argentine. The first two are measured and fail the zero book bar below.
The Argentine one is not measured at all: the survey never put these ISBNs to it, so
there is no evidence either way and a group rule there would be a guess. It carries a login
over a plaintext connection, which is what makes its fan out worth stating rather than
leaving to be discovered. The Uruguayan catalogue carries one too and is not in that list,
because all 500 were put to it: it answers nothing outside `978-9974`, so it is asked only
about Uruguayan books. The Polish catalogue is the same case by a different route: all 500
were put to it too, and the nine it answers outside `978-83` are all held by another
catalogue in the chain, so it is asked only about Polish books. LIBRIS is a union
catalogue rather than a national one and is reached by every lookup in phase two that gets
that far: it alone holds one Italian book of the 500, so a `978-91` remit would fail the bar.
The Danish catalogue is the same case again, with a twist: one Brazilian book of the 500 is
held by it and by BIBSYS, the Norwegian union catalogue, and nothing else, so one of the two
may carry a remit and not both. The Danish national library carries `978-87` and BIBSYS,
a union catalogue, carries none. Nor does Melinda, the
Finnish union catalogue: it alone holds one Greek book of the 500. The SBN, PORBASE, the
National Széchényi Library and the Slovak National Library were put to all 500 and to the
Polish, Danish and Hungarian frames, and every book each answers outside its own groups
another catalogue still asked holds, so each is asked only about its own country's books;
for the Slovak library that is `978-80`, which Czech publishers share.

**No book is lost to it, and that is a measured bound rather than an intention.** A
catalogue may carry a remit only if there is no book it alone answers outside that remit,
which rules the Czech National Library out on two: a Portuguese one and an Argentinian one
that nothing else in the surveyed sample holds. The survey covers fewer catalogues than
the roster does, so a claim here that nothing else holds a book is a claim about the
sample and not about the roster. Each catalogue declares its own remit, as
`serves_groups` on its row in `backend/targets.py`; `backend/sources.py` derives
`SERVES_GROUPS` from those rows and carries the rule and the measurement.

**Three things are asked anyway**, and each is a place the rule declines to make a claim
rather than a hole in it. Phase one is never filtered, so a catalogue a library has
promoted there is asked about every ISBN whatever its remit. An ISBN whose registration
group this build cannot decode goes to everybody. And so does one whose **Bookland
prefix** no remit mentions: `978` and `979` are separate assignment spaces, a catalogue
whose country has no `979` group yet cannot say so, and silence there is read as no claim.
Without that last one every `979` ISBN would have lost both national catalogues, and the
500 ISBN sample is entirely `978`, so nothing in it would have said so.

**The Czech National Library answers a scan and never a search**, which is the one
asymmetry in this table and is the server's rather than a preference: it returns a single
filled in record per reply whatever page size is asked for, so ten search results would be
ten requests. A lookup wants one record and gets one.

**No order of the sources finds more books than another.** Every enabled source is asked
until one answers, so the order decides latency and which records are merged, never
coverage. Reordering is not the fix for a book the chain misses.

The one thing that does change what a source is asked about is its **remit**, above, and
it is a different axis from the order: a national catalogue below phase one is asked about
the registration groups it collects and no others. The bound on that is zero books, so the
sentence above holds in practice as well as in principle.

**What the chain covers on a stock install, which is one that has typed nothing.**
Every source but those three needs no credential at all, the two libraries ship the one they
publish, and only Google Books takes a key you supply. Measured over 500
domestic ISBNs across ten countries, the sources a stock install asks answer **441 and
miss 59**,
and outside German language publishing they miss **55 of 400**.

Twelve of those books are the two credentialled catalogues': the sources that need
nothing answer **429 and miss 71**, the Argentine catalogue uniquely adds four and the
Uruguayan one eight, each in its own country's frame. Of the 429, the SBN adds 15 to the
twelve older free sources, all Italian, and PORBASE 16, all Portuguese: on the sample's fifty
Italian ISBNs the SBN answers 45, on its fifty Portuguese ones PORBASE 37. The sample holds no Polish or Nordic
frame, so the Polish catalogue adds no book of the 500, LIBRIS one, an Italian edition,
the Royal Danish Library and BIBSYS one between them, a Brazilian book, and Melinda one, a
Greek book. On fifty Polish ISBNs drawn
the same way the Polish catalogue answers 41, 25 of them books none of the seven older free
sources holds; on fifty Swedish ones LIBRIS answers 45, 22 of them books none of those seven
holds; on fifty Danish ones the Royal Danish Library answers 38, 27 of them books none of
the nine older free sources holds; on fifty Norwegian ones BIBSYS answers 48, 16 of them
books none of those nine holds; on fifty Finnish ones Melinda answers all 50, 9 of them
books none of those nine holds; on fifty Hungarian ones the National Széchényi Library
answers 40, 12 of them books none of the twelve older free sources holds; and on fifty Slovak
ones the Slovak National Library answers 27, 16 of them books none of the fifteen older free
sources holds. Neither adds a book of the 500.

A statement that this chain covers a given country is still a statement about a keyed
install. One survey put Italy at 36% missed keyless against 0% with a key, and Greece at 86%
against 54%; keyless, Greece now answers 39 of 50. The per source figures are in
`backend/sources.py`, `MEASURED`.

Open Library is read as three records rather than one: the **edition** for the printing,
the **work** behind it for the subjects and the author the edition mostly omits, and one
call for the author's name. Measured over 35 live ISBNs on 2026-08-24 against what shipped
before, with no losses: subjects on 28 records rather than 16 (178 entries rather than 36),
a page count on 20 rather than 0, a language on 27 rather than 0, an author on 35 rather
than 34, and classifications on 12 rather than 0. The cost is roughly 0.2s: the same 35
ISBNs measured 1.24s then 1.15s before the change and 1.34s then 1.46s after it, which is
network variance around two extra requests on a source that is only asked when the DNB and
K10plus have both missed.

A 404 means every source whose remit reaches this ISBN was asked and none holds it. That
is still a claim about the book rather than about the library, which is why a library whose
whole list is national catalogues and whose book is foreign to all of them gets a 404 here
and not the 409 below: the catalogues are switched on, they simply do not collect it.
The ranking and the measurements behind it are in `backend/metadata.py`.

The response carries `classifications`, each a scheme, a number and the caption the
catalogue gave it, and `suggested_tag_ids`. Four schemes are produced. `ddc` and `lcc`
arrive with no caption (MARC carries the notation and the printed schedule carries the
words). `gnd`, the German subject authority file, arrives as an authority record number with
the heading text as its caption (`gnd`, `4203576-4`, `Schatz`). `lcsh` arrives as the
authorised heading string itself, subdivisions included
(`Computer software -- Development`), with no caption: the Library of Congress publishes no
identifier for it in this record, so the string is the access point.

**`lcsh` reaches only the search response**, not this one. The Library of Congress is not
one of the sources a lookup asks, so a scan never sees an LCSH heading; a picked search
result carries it into `POST /{id}/enrich/apply`, which is how it reaches a book.

**The suggestion has two routes and they fail on opposite records.** One compares the
sources' subject strings against the seeded tag names, which works on an English record and
scores zero on a German one. The other reads the **DDC number**, which is the same in both
languages: `004` is Informatik in a German record and Computing in an English one, and both
resolve to Computing. Measured against the DNB over ten German ISBNs, eight carried a DDC
heading and none of the eight captions matched a seeded tag name.

**The server applies nothing**: the ids are returned and no endpoint writes a tag from
them. The web client pre-selects them on the confirm form, so on an ordinary scan they do
land unless the member unchecks them. Which of those two is "a suggestion" is a settled
question, in `docs/decisions.md`.

The response is not a book and nothing is persisted. The client posts it back to
`/api/books/scan` after the member has had a chance to edit it, `classifications` included,
and a row is written for each.

**A book carries at most 8 classifications, and that is a bound on the book rather than on
a payload.** `max_length` caps one request. The capped writers, creation or selected
enrichment through `POST /{id}/enrich/apply`, and merge, count the rows already there and
stop. A backup restore is deliberately uncapped because it restores a whole database. The
writes are additive across requests and neither `POST /{id}/enrich/apply` nor `POST /merge`
carries a rate limiter. At the ceiling an incoming heading is dropped rather than a stored
one evicted, and a caption still fills in on a heading already held. **Which one is dropped
is decided by order**: the list is sorted by scheme before it is cut, in the order DDC, LCC,
GND, LCSH, so a Dewey number outranks a subject heading whichever catalogue supplied it. GND
leads LCSH because its number is an identifier that outlives its own caption, where an LCSH
number is the heading text and moves when the Library of Congress revises it. The reason the number matters:
`BookOut.classifications` is on every listing row, so an inflated book is paid for on every
page that contains it. Measured on 2026-08-24 against one catalogue, which is not the whole
of what a book can carry: 3.07 headings per record over 85 DNB lookups, and 8 of 189 records
from four DNB searches above eight.

`PUT /{id}/refresh` re-runs the same lookup and overwrites the stored fields, with one
exception: a cover the member uploaded (a `/covers/` URL) is never replaced by a remote one.

### Deleting, and taking it back

`DELETE /api/books/{id}` destroys nothing and answers 204. It stamps `deleted_at`
and the row stays, with its notes, quotes, classifications, loans, tags and every
member's reading status still attached, which is what makes `POST /{id}/restore` an undo rather
than a re-add.

**`visible_to()` is what hides it.** The trashed check lives in the same
predicate as the privacy check, so every listing, search, export, statistic,
duplicate group, series gap and loans row excluded it without being edited.
That is the whole reason that predicate exists in one place. The trash view
opts out by using `in_trash_for()` instead, which is a separate function rather
than a flag, because a predicate that means "on the shelf" or "in the trash"
depending on an argument is one a caller can get backwards, and getting it
backwards shows every deleted book in the library.

Two consequences worth knowing:

* **A trashed row still holds its ISBN**, and still holds its claim on it. Deleting a book and
  re-scanning it would otherwise report "already exists" for a book nobody can
  see, and mis-scan, delete, re-scan is the most common delete in this app. So
  creating a book whose ISBN only the caller's trash view holds purges those rows
  first when the caller added every one of them. Otherwise the add answers 409
  `{"code": "in_trash", "message": ...}` with no `book_id` and purges nothing:
  that member could still restore it. Somebody else's trashed private book still
  409s without a code, because purging it would destroy data they never offered up.
* **The trash does not empty itself.** This app has no scheduler, and a sweep
  at startup would delete on restart timing rather than on any schedule anybody
  chose. `DELETE /api/books/trash` is the manual version, and it is scoped by
  `in_trash_for`, so it never reaches a book the caller could not see in it, and
  it destroys only the ones the caller added (an admin also those nobody added).
  It steps as a record set load does, since a withdrawn set can fill the trash
  with thousands: it answers `truncated` while Books it may destroy are left,
  and never for the rest.

Merge is the exception: its losing rows are destroyed rather than trashed,
because their notes, quotes, loans and statuses have already been repointed
to the survivor and restoring one would produce an empty husk.

### Tags

Two vocabularies in one table, told apart by `tags.is_predefined`.

The **curated** list (type, genre, age) is seeded at every boot by `seed_tags()`
and is the same in every deployment. It is what makes the tag picker useful on
the first day, before anybody has typed anything. Jelu and Openreads make every
tag free-form instead. A curated list is useful only with a way past it, which is
the custom group.

The **custom** group is whatever a library invents. Creating one is open to
any member rather than to admins: public books are a shared shelf anyone may
curate, and a vocabulary only an admin can extend is one nobody uses. A name
that already exists returns that tag rather than a 409, because somebody typing
a name that is already there wants that tag.

**A custom tag is listed to a member only once a book they can see carries
it.** A tag row carries no member, so what decides who may be told it exists is
the books carrying it: without that rule, a name somebody typed against a
private book, or that an import minted from one, reached every member on their
next page load with a `book_count` of zero. The seeded group is exempt because
its names are in the source. The same rule answers a tag whose every book is
hidden from the caller exactly as it answers an unused id: **404** from `POST
/api/books/{id}/tags/{tag_id}`, where the id is in the path, and **400** from
the bulk tag verbs, where it is in the body. Without that, attaching a guessed id
to a book you own would return the book with that tag's name on it.

**What it does not close.** The name space is globally unique and a create
answers a collision with the existing row, so guessing a **name** still
confirms a tag exists. A tag no book carries is attachable by id, which is what
lets a member put a tag they have just invented onto a book, so guessing the id
of one confirms its name too.

**And one thing it breaks.** Creating a tag whose name collides with one you
cannot see answers **201** with that tag, as a collision always does, and
attaching it then answers 404, because a colliding name is carried by a book
you cannot see. The name is unusable through the picker and nothing says so.
A CSV import still does the whole of it, and does more: it matches by folded
name against every tag with no viewer, its per upload cap bounds **minting**
and not matching, and it completes the attach. So the refusal withholds
nothing it is protecting. This is a regression and it is recorded here rather
than described as a narrowing.

A seeded tag **cannot be deleted**. `seed_tags()` would put it back at the next
restart, so the delete would appear to work and then quietly undo itself.

The flag is a stored column rather than "is this name in `PREDEFINED_TAGS`",
because that test would silently reclassify a tag the moment somebody renamed
one in the seed list, and renaming a seeded tag has already happened once here
(migration `95b6a61d6668`).

**`key` is sent beside it, and says *which* seeded tag the row is.** The flag
cannot: it records that a row was seeded, which is not enough to pick a
translated name for it. `name` is the English name, and the client prints the
one matching the reader's language by looking the key up in
`frontend/src/i18n/tagNames.ts`. It is null on a tag the library invented and
null on a seeded row somebody renamed, and both are then shown as typed.
`TagStat` carries it too, because the stats page prints tag names of its own.

A key the running version does not recognise is **forgotten rather than
refused** (`schemas.tag.known_key`): the tag list is one response for the whole
vocabulary, so a row written by a newer version would otherwise 500 every page
that draws a tag.

### Custom fields

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/api/books/custom-fields` | member | Every field the library has defined, in the order it defined them |
| POST | `/api/books/custom-fields` | member | 201; a name that already exists returns that field; 409 past 25 |
| PATCH | `/api/books/custom-fields/{id}` | member | Rename. Every value under it is kept. 409 on a collision |
| DELETE | `/api/books/custom-fields/{id}` | **admin** | 204, and the values go with it |
| GET | `/api/books/{book_id}/custom-fields` | member | Only the fields this book has something in |
| PUT | `/api/books/{book_id}/custom-fields/{field_id}` | member | An empty value clears it. Returns the book's whole list |

A fact the library keeps about a book that this schema has no column for. The
definition is library wide, like a tag, and the value is per book. The first
concrete use, and the reason it exists, is a link to the same book in a
calibre-web instance.

**Defining is open to any member and deleting is admin only**, the same split
`DELETE /api/books/tags/{id}` makes and the sharper case of it: deleting a field
destroys, in one request with no undo, content every member typed by hand, on
books the caller may not see.

**No usage count is published.** A count of the books carrying a field is drawn
across books the caller may not see, so it would have to be scoped to the viewer,
and a viewer-scoped number in a delete confirmation would understate what is about
to be destroyed. `TagOut.book_count` is not the exception this used to name it as:
it is the reader's count, deleting a tag is library wide, and that confirmation
says "every book" for the same reason this one does.

**A field's `kind` is chosen once and never changed.** Changing it would
reinterpret every value already under it in both directions. Delete and redefine
is the honest version, and it says out loud that the values go.

**One verb for setting and clearing.** Emptying the box and saving is what a
person does, and a separate DELETE would leave a client deciding which of two
verbs an empty box means. Clearing deletes the row rather than storing an empty
one, which is what makes "a book with no value shows nothing" a property of the
schema.

`CustomFieldValueOut.href` is what a client points an `<a>` at, and it is decided
on **this read** rather than trusted from storage: a `url` field whose value is
not an `http` or `https` URL with a real host comes back with `href` null and is
rendered as text. A write that fails the same test answers **400** rather than
degrading silently, because a field somebody declared a link and cannot click,
with nothing saying why, is worse than an error. See [security.md](security.md).

These are served here rather than on `BookOut`, like notes and quotes and unlike
tags: a page of 25 book cards has nowhere to render them, and `books_to_out` is a
fixed statement budget that a test reads out of its own docstring.

### Importing a library

| Method | Path | Access | Notes |
|---|---|---|---|
| POST | `/api/imports/preview` | user | Reads the file and reports what it is. Writes nothing |
| POST | `/api/imports/csv` | user | Applies it. `create_missing`, `apply_tags`, `overrides`, `reader`. **409** when Postgres aborted the import to break a deadlock with another change to the same Books, such as a merge: nothing is written, and the same file can be sent again |
| POST | `/api/imports/marc/preview` | user | Reads a MARCXML file and reports what it holds. Writes nothing. **403** without library mode |
| POST | `/api/imports/marc` | user | Applies it. `create_missing`, default **true**. **403** without library mode. **409** on a deadlock, as for the CSV import |

Goodreads, LibraryThing, StoryGraph, Libib, Openreads, or anything else with a
title column. The approach is taken from **BookWyrm's** `bookwyrm/importers/`,
which solves the same problem well: rather than a class per service with a fixed
column list, each field carries a list of candidate header names matched against
whatever the file actually has. Two of its properties are load bearing:

* **The first candidate that is present wins, in written order**, whatever
  order the file puts its columns in. A LibraryThing export carries `Length`
  (`5.12 inches`) before `Page Count`, and a file that decided read a 590 page
  book as 4 pages.
* **A matched header is removed from the pool**, so two fields cannot claim one
  column. No name is shared between two fields today, so this decides nothing
  yet; it is what a name added to two lists would be resolved by.

What is ours rather than theirs: the delimiter and the encoding are sniffed
instead of declared per service, because a file arrives as an upload with no
label saying where it came from. LibraryThing exports tab separated with every
value in square brackets and a few bytes that are not UTF-8, and asking
somebody to know that is asking them to debug a CSV. **Encoding is decided one
byte at a time**: a byte that is not UTF-8 is read as cp1252 and costs its own
character, rather than sending the whole file to another encoding.

Headers and values are normalised the same way (lower case, underscores and
hyphens as spaces), so `publication_year` and `Year Published` need one entry
between them. **A guess spelled with an underscore can therefore never match**,
which is the trap in that table.

`preview` exists because a column guessed wrong is invisible until after the
import, and after the import the fix is finding and deleting a few hundred
books. `overrides` (`title=Book Name,author=Written By`) corrects a guess; a
pair naming a header the file does not have is ignored rather than raising,
since it describes a different file.

**Two export shapes are not a header name, so there is more than one reader.**
A compound cell packing a publisher, a year and a format into one value, and a
library export that is nested JSON rather than a table.
`backend/import_readers.py` is the contract: a reader is handed the decoded text
and nothing about how the file arrived, `ImportReader` is the closed set of
them, and a service that fits the candidate names is names alone and no reader
at all.

Which reader read a file is chosen by a claim over the file itself, reported as
`reader` on **every** preview, and named by hand with `reader=` on either route.
**Generic is the fallback**, so a file no claim fires on is read by the reader
that reads it today, and a miss is never a regression to nothing. A claim that
fires wrongly hands the file to a reader that reads everything the generic one
reads and additionally unpacks one named cell, so it costs that cell rather than
the file. A correction is honoured by every reader there is.

**A row the file itself marks as deleted is not imported.** That is the generic
mapping's rule and not one reader's: the column is honoured wherever it appears,
so nothing has to be right about which service wrote the file. Amazon's Kindle
document listing is the attested spelling, `HasBeenDeleted`. Nothing on this
path sets `is_private` and `Book.is_private` defaults to false, so an imported
deleted row would be visible to everyone on the deployment, and naming a reader is not a
way to bring one back.

A file naming that column twice is a **400** rather than a guess: two columns of
one name collapse to one value when the table is read, so the first column's
answer is gone, and reading the survivor imports rows the file marked deleted.
Removing the duplicate column is the way through, and a refusal destroys nothing.

The count is `excluded`, on the preview and on the result, and the preview also
carries `exclusion_column`, the header it was read from or null. Both are
reported at zero, because a line shown only above zero says the same nothing for
"this file marks none" as for "this file has no such column". `excluded` is read
off the uploaded file alone, which is why it is reported plainly where `skipped`
on the result folds two refusals together.

`apply_tags` is **off by default**. A Goodreads export's tag column is its
shelves, which for most people is a few hundred one-off names, and turning all
of them into tags buries the curated list under somebody's filing habits from
another app.

Statuses are personal, so an import only ever writes the importing member's own
`user_books` rows. Created books arrive `ownership=unknown`: an export says what
somebody read, which is silent on whether a copy was ever in the house.

### MARC21, in and out

The exchange format every other library system speaks, and a **library mode**
feature at both ends: `POST /api/imports/marc` and
`GET /api/books/export?format=marcxml` both answer **403** with the mode off.
Enforced on the server rather than by hiding the controls, for the reason
`routers/public.py` states about the public catalogue: disabling a button in a
browser is advice to one client. 403 rather than the 404 the public catalogue
gives, because the caller here holds a session and
`GET /api/settings/features` already publishes `library_mode` to anybody.

**MARCXML or ISO 2709 in, MARCXML only out.** An upload is told apart by its
first bytes. An ISO 2709 file is framed and checked record by record and
converted to MARCXML by the YAZ library the image ships, so a record failing
the MARC 21 structure counts in `skipped` as a record with no title does, and
a server without the library answers such a file 400. `charset` (`utf8`,
`marc8` or `iso5426`) reads every ISO 2709 record from that set whatever its
leader/09 says; unset, `a` there is UTF-8 and anything else MARC-8. The export
never writes ISO 2709: its directory of byte offsets has to agree with the field
data after every change, and every consumer that reads it reads MARCXML too.

**The reader is the one that parses live catalogue answers.** `backend/marc.py`
composes `metadata.py`'s MARC primitives rather than restating them, so an
uploaded record is read exactly as a DNB or K10plus answer is: the non-sorting
delimiters in both spellings, NFC normalisation, the repeated `082 $a`, the
`020 $q` that marks a cross reference to another edition, the ISBD punctuation
that introduces the next subfield. What `marc.py` adds is policy, and it differs
in three places from a lookup's:

* **A record with no title is the only refusal.** A lookup also refuses a title
  naming a volume slot and refuses a disc, because a catalogue's identifier
  index matches cross references and the wrong record poisons an entry. An
  upload is a cataloguer handing over their own file.
* **Author identifiers are not read**, though `100 $0` is the same subfield the
  DNB is trusted for. A catalogue is not read for a person's identifier until
  somebody has compared it live, and nobody can compare an arbitrary upload.
* **`050` and `650 $2 lcsh` are read**, which no catalogue this app queries
  sends: they are the Library of Congress call number and subject heading, and
  both have columns here.

**Matching is ISBN, then author and title together.** A record crediting
somebody never matches on its title alone; a record crediting nobody matches a
Book crediting nobody by its title. It uses `identity.work_key`, which is also
what the duplicate finder computes. The worst case for a catalogue transfer is
two different books folded into one record, and every library holds more than
one *Selected poems*.

The CSV importer uses `identity.reading_history_title`, and it differs in two
ways rather than one: no credit in the key, **and** the title is matched as
written rather than folded. That is right for a reading history, where the worst
case is a status on the wrong edition of a book somebody read.

**One unreadable record costs one record.** A catalogue export is the product of
years and is not uniformly clean, so a record with no `245 $a` is counted in
`skipped` and the rest of the batch completes. The **file** being the wrong
thing is a 400: not XML, a doctype, an encoding this reader refuses (which
includes a declared multi-byte one such as `EUC-JP`), no `<record>` element, or
more than 20,000 records. A body declaring more than the upload cap is a 413
from the body size middleware, before a byte is spooled.

**A record's values are held to the bounds `POST /api/books` applies.** Strings
are cut to the column, and a number outside the schema's range is stored as
absent rather than clamped: `264 $c` of `9999`, MARC's own open ended date, is
no year at all, and a `245 $n` past the series ceiling is no volume number. See
[security.md](security.md#the-two-catalogue-uploads-which-are-not-images) for
what that cost before it existed.

**The preview counts what the import will not create.** `already_held` counts
what will be matched and filled in, `in_trash` what only the caller's trash holds,
and `ambiguous` what two Books on the shelf answer; `readable` less the three is the
most the import creates. Every count reads only Books the caller can see: a record
whose ISBN only a Book they cannot see holds is created as their own Book, as
`POST /api/books` does, and counts with the records nothing holds, for the reason
the 404-not-403 rule exists.

**More than 20,000 records aborts rather than truncating**, which is the
opposite of the CSV reader and deliberate. A truncated reading history is a
partial reading history. A truncated catalogue transfer is an institution being
told its holdings moved when most of them did not, silently.

**A doctype is refused, and a UTF-16 file with it.** `xml.etree` expands
internal entities, so a 5 MB upload carrying one can define an entity worth a
thousand times its own bytes and the upload cap stops bounding the work. The
doctype check is a byte scan, exact for the ASCII compatible encodings and blind
to the others, so the encodings it cannot see are refused first: that is what
makes the scan a guarantee rather than a guess.

**A MARC import writes nothing personal.** A catalogue record carries no reading
status, no rating and no review, so no `user_books` row is touched and
`statuses_updated` comes back zero. `create_missing` defaults to **true** here
and to false on the CSV path: a reading history is mostly books the household
does not own, and a catalogue transfer that adds no records has transferred
nothing.

**The export carries the classifications**, which is the half another
institution shelves by: `082` for Dewey, `050` for Library of Congress, `650`
with `$0` and `$2` for a GND or LCSH heading. It carries no `008`, because that
field encodes place of publication, illustration codes, literary form and
intended audience, none of which this app holds, and filling forty positions
with guesses writes assertions nobody here can support.

### Backup and restore

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/api/backup` | **admin** | The whole database plus every cover, as a zip |
| POST | `/api/backup/restore?confirm=true` | **admin** | multipart. Replaces everything. **400** without `confirm` |

The CSV export is not a backup and never was: it carries one row per book and
drops the notes, the quotes, the classifications, the loans, every other member's reading
status, the accounts and every cover file. The archive holds `endpaper.json` (every row of
every table, including the `book_tags` association, which has no model of its own and is
therefore the one that gets forgotten) plus a `covers/` directory.

JSON rather than a copy of the SQLite file. A file copy taken while the app is
running is consistent only through SQLite's backup API, and a file dropped in
underneath a running process is not consistent at all. A dump read through one
ORM session is consistent by construction, and it can be inspected and repaired
in a text editor, which is the state a backup is usually opened in.

**Admin only in both directions**, and for different reasons. The archive
carries every account's password hash and every member's private books, and it
is deliberately **not** filtered by `visible_to`: a backup that quietly omitted
other people's private books would restore to a library missing rows, which is
the one thing a backup must never do.

`confirm=true` is a query parameter rather than a body field so the destructive
call cannot be made by anything replaying a plain upload. The manifest's shape
is checked before the first row is deleted, and the rows are read as they are
inserted; nothing commits until every table is in, because a restore that
failed halfway would leave a library that is neither the backup nor what was
there before.
Cover entries are taken by filename only: a zip entry may name any path it
likes, including one outside the covers directory.

### Loans

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/api/loans?active_only=&overdue_only=` | user | Paginated; defaults to active only |
| POST | `/api/loans` | user | Exactly one borrower. Optional `due_at`. **422** for both or neither borrower, **409** if already out, marked never lent, withdrawn or lost (`code: withdrawn` or `code: lost`), **or** a digital copy (`code: digital_copy`, see below), or put aside for another borrower's pickup (`code: held_for_another`), **404** for an unknown or invisible book. **202** with the request for a member's lend of a copy on an approval shelf |
| GET | `/api/loans/requests?book_id=&pending=` | user | Requests to lend an approval copy, newest first: a member's own, every one for an admin |
| POST | `/api/loans/requests/{id}/approve` | **admin** | Puts the copy aside for the borrower asked for and lends nothing; optional body `acknowledge_not_lendable`. **409** `code: request_closed` once closed, also when another answer closed it meanwhile, `code: copy_taken_meanwhile` if the copy is out or put aside, or any refusal of `POST /api/loans` |
| POST | `/api/loans/requests/{id}/decline` | **admin** | Closes it; nothing is lent |
| POST | `/api/loans/requests/{id}/cancel` | user | Its requester alone: **404** for another member, **403** for an admin |
| PUT | `/api/loans/{id}/return` | user | Answers the loan with `held`, true where the return put the copy aside for the first patron in its title's queue, so it goes to the hold desk rather than its shelf. **400** if already returned |
| GET | `/api/loans/{id}/replacement` | as the declare below | What declaring it lost would charge with no amount typed: `amount_minor`, its `source` (`price` or `default`) and `processing_minor`, each null where nothing would be charged. Writes nothing |
| POST | `/api/loans/{id}/lost` | admin, or any joined station whoever enrolled it; in a household also the lender | Declare an open loan lost: it closes with `returned_at` and `lost_at` at one instant, the overdue fee is frozen, the patron is charged the replacement and the processing fee (`fees` in `data-model.md`), and the copy becomes `lost`. Optional body `amount_minor`: a number charges that replacement as typed, null charges none; only an admin in their own session sends it, **403** at a station or for a household lender, **422** past the fee cap, **409** `fees_not_in_force` where fees are off or the borrower is no patron. **409** `code: not_out` once closed |
| POST | `/api/loans/desk/lost` | as the declare above, so any joined station | Declare lost the open loan on the copy a desk scan names, `{scanned}` or `{book_id}` as at the desk's return: a station lists no loans, so this is its door to a declare (Q233). No amount is taken; the computed replacement is charged. Answers the desk's `done` with the copy, or `choose` where the scan names several copies out. **409** `code: not_out` for a copy on the shelf, **404** for a lost copy and, at a station, a private one; **400** for a code that reads as nothing. **403** for a member in their own session in library mode, before the code is read |
| POST | `/api/loans/{id}/claim` | **admin**, library mode | The borrower says it came back: the loan stays open and counts toward their limit, leaves the overdue lists and the digest, and its late days stop at the claim. A return, a declare lost or a stocktake that sees the copy ends it, charged to the claim. **409** `code: not_out` once closed, `code: claimed` when claimed already. **404** in a household |
| DELETE | `/api/loans/{id}/claim` | **admin**, library mode | Withdraw the claim: the chase and the late days resume from the due date. **409** `code: not_out` once closed, `code: not_claimed` with no claim |
| GET | `/api/loans/overdue` | user | The overdue loans themselves, paginated, most overdue first. **Narrower than `?overdue_only=true`**: see below |
| GET | `/api/loans/overdue/mine` | user | The in app reminder: how many overdue loans this member is being chased about |
| POST | `/api/loans/overdue/notify` | **admin** | Runs the overdue digest now and reports what it sent |
| POST | `/api/loans/lost/run` | **admin** | Declares lost now what the ticker would under `lost_after_days`, at most 500, and answers `declared`, the count; 0 where no delay is set |
| POST | `/api/loans/circulation/closed-days` | **admin** | Body `{days}`, 1 to 120 dates. Moves each open loan due on one of them that the stored hours close, from now on, to the next open day, and answers `{moved}`. **403** for a member, **401** for a station, **404** in a household |
| GET, PUT, DELETE | `/api/loans/circulation/collections/{collection_id}` | **admin** | A collection's own loan period and renewals, `{loan_period_days, renewals_allowed}`, no limits. GET answers `own`, the `rule` in force and the `source` key it came from (null for the built in terms); DELETE answers 204 with or without a row. PUT **422** for a limit in the body, **409** `code: terms_changed_meanwhile` when another write of the same key, or the collection's delete, landed first (the default and category terms PUTs answer that 409 too). **404** for a collection the admin may not be told exists, **403** for a member, **404** in a household |
| GET, PUT, DELETE | `/api/loans/circulation/categories/{category_id}/collections/{collection_id}` | **admin** | The same for one category on one collection, the first key a loan asks. PUT **409** `category_retired` for a retired category |

**The borrower is either a member or a name.** `loaned_to_user_id` names a member;
`loaned_to_name` is free text (120 characters) for somebody with no account here. Sending
both, neither, or a name that is only whitespace is a **422**. `LoanOut` carries both
fields, one of them null, and `loaned_to` is populated only for a member. The rule is a
CHECK constraint in the database as well as a schema validator, so a restore or an import
cannot write a loan nobody can be asked about.

`due_at` is optional and `is_overdue` is computed per request. `overdue_only` filters in
SQL rather than by discarding rows after serialising them, so `total` and the paging
describe the same set as `items`. A returned loan is never overdue, however late it was:
the field answers "chase this", not "was this late".

**`days_out` and `days_overdue` are computed per request too, and are whole days.**
`days_out` is how long the book has been away, counting to `returned_at` on a closed loan
and to now on an open one; it is the number that means something for lending with no
deadline, which is most of it. `days_overdue` is how far past `due_at` a loan is, and is
`0` both for a loan that is not overdue and for one that went overdue within the last day,
so it is read together with `is_overdue` rather than on its own. Both are computed on the
server so that a row on a screen and a line in an overdue reminder cannot come to disagree
about the same loan: they are one function, and the digest calls it.

**`accruing_minor` is what an open late loan would owe if it came back now**, in minor units
of the library's currency, computed per request and never stored. It is filled for an admin
alone, on an open loan to a patron charged under an overdue rule while fees are in force, and
is `0` until the loan is late; it is null for every other reader and every other loan. A
return, at the desk or by `PUT /api/loans/{loan_id}/return`, writes what is owed as a fee in
the same transaction, and a desk renewal of a late loan writes it before moving the due date,
so a refused renewal writes nothing. A copy that is out is refused the trash and a merge away
with **409** `code: copy_on_loan`, so no loan ends unreturned. Declaring a loan lost writes it
at the declare, and nothing after.
A desk return scan of a lost copy the scanner sees finds it: the copy is owned again, the
desk answers `outcome: found`, and the loan stays lost. Its replacement settles as found, and
`refund_due` says whether anything paid on it is due back, with no figure, since the desk shows
no money; the admin reads the amount in the patron's bill. A copy on loan the same scan names
is returned instead, and a lost copy beside one on the shelf answers `outcome: choose`. At a
station a private lost copy is the 404 an absent one is. [data-model.md](data-model.md) has the `fees` table.

**In library mode a due date never lands on a day the library is closed**, by the opening
hours read in the library's time zone, both on the library profile (`GET /api/library/profile`).
A due date computed at a lend, a renewal or an approval moves to the same time on the next
open day; a date the lender types is kept. **With no time zone chosen, no due date moves**,
however the hours read, because a closed day is a local date and the server has none to read
it in. Every save of the profile carries a zone, and the editor offers the server's own where
none is stored, so only an install whose profile was never saved has none. An
admin who closes the library on a date can move the loans already due on it with
`POST /api/loans/circulation/closed-days`, a typed date included; the editor's read names the
days that still have a loan due on them. A loan already overdue keeps its date, so the fee it
accrues stands, and so does a loan of a member's private copy, which the admin does not see.

A book has at most one open loan. Recording a return is a shelf action, not an ownership
one, so any member may do it for any book they can see. The listing excludes loans of books
the caller cannot see, which would otherwise disclose a private book's title and holder.

**A book marked `lending = never` is refused once, not forbidden.** The first request gets
a **409** whose detail is an object, `{"message": ..., "code": "not_lendable"}`; the same
request carrying `acknowledge_not_lendable: true` creates the loan. The code is there
because the client has to branch on it: this 409 puts a confirmation in front of the lend
button, and the already-out 409 does not, so matching on the prose would break the moment
it was reworded. The flag is **not stored**, and the book still says it is never lent
afterwards: it answers one request rather than changing the library's mind. `in_use` and
`happy` are not checked at all. The reasoning is in [decisions.md](decisions.md).

**A copy filed in a reserved collection is refused the same way**, with the same
`not_lendable`, so a client that confirms the one confirms the other. **A station's desk
refuses it outright**: `POST /api/loans/desk/checkout` from a station answers **409** with
`code: reserved_at_a_station`, and `acknowledge_not_lendable` does not pass it. The same
desk in an admin's own session asks once, as `POST /api/loans` does.

**A copy filed in a restricted collection is never lent**: every lending door answers
**409** with `code: restricted`, to an admin too, and no acknowledgement passes it.

**A copy filed in an approval collection is lent by an admin, or on one's approval.** An
admin's own session lends it as any copy. A member's lend, at `POST /api/loans` or the
desk, lends nothing and answers **202** with the request it filed (the desk's body says
`outcome: requested`); **409** `code: loan_already_requested` while that member's request
waits. An admin approves it, which refuses as a lend would and otherwise puts the copy
aside for the borrower asked for: a pickup, and the request reads `pickup: requested`
until the copy is fetched. The loan issues when the borrower collects it, through every
refusal above again, with the period asked for or the borrower's terms counted from that
day, unless the lender types a `due_at`, which stays theirs; at a member's own session or
desk that lend asks no admin a second time. Or the admin declines it. A copy marked
`lending = never` at approval asks the admin once with `not_lendable`, whatever the member acknowledged. Its requester
may cancel it. A station's desk answers **409** `code: approval_at_a_station`, though a
station acts for an admin. Filing a copy into an approval collection, or into a reserved or
reading room one, is an admin's (**403**) at every door: the book page, the bulk verb, a merge,
a create, a scan, an added copy and a stocktake's walk (Q266). Taking a copy out of an approval
collection is an admin's too, and out of any other a member's. A member may
not make a copy on one private (**409** `code: approval_copy_stays_public`). A copy
already private when its collection was marked approval is lent as any copy, since no
admin sees it to approve. A member names a patron on `POST /api/loans` in library mode
alone (**403** in a household). A renewal follows the loan rule, as any loan's does: the loan
was approved. The member, and the public, see the copy as on the shelf.

**A copy filed in a reading room collection is lent for the day**, at `POST /api/loans`
and the desk alike, a station included: the loan carries `in_building: true`, as does the
desk's copy, and is due at the library's last closing that day, else 23:59 local, never
before the lend itself. Its file is not lent: a digital loan of it is **409**
`code: reading_room`. A typed
`due_at` is **422** with an entry of `type: reading_room_due`. A renewal, at the desk or
by the patron, is **409** `code: reading_room`, read off the loan, so a shelf marked open
since does not lift it. Such a loan is overdue to staff after closing, on the overdue list
and the channel digest, and is never mailed to its patron nor charged a fee.
Every door that picks a copy for a patron, placing a hold, **Fill**, a patron's request and
a return, **offers a reading room copy last**: only where no copy that may go home is in.
A reading room copy returned while another copy is in goes back to its shelf, and the hold
waits for **Fill**. Its answer
then carries `in_building: true` (`HoldPlacedOut` on a pickup, `HeldForOut` on a return
captured or a hold filled, and `PatronRequestOut` to the patron who asked), so the desk and
the patron are told the copy is read in the room. The anonymous catalogue is told nothing.

**A patron owing fees at the limit is refused once at the desk.** With fees in force and
`block_at_minor` set, `POST /api/loans/desk/checkout` for a card whose unsettled fees reach it
answers **409** `code: fees_due`, naming no amount; the same request with
`acknowledge_fees_due: true` lends. `acknowledge_not_lendable` does not pass it, nor it that.
The limit counts frozen fees of every kind and never an open loan's `accruing_minor`. A desk
renewal is never refused for fees. A member's `POST /api/loans` naming such a patron by
`loaned_to_patron_id` answers the same 409 with nothing to acknowledge: the desk asks, the
book page does not. An admin's is not refused.

**A copy still out is returned and lent in one step once confirmed.** `POST
/api/loans/desk/checkout` of a copy on an open loan answers **409** `code: already_out`; the
same request with `acknowledge_still_out: true` takes the open loan back as `POST
/api/loans/desk/return` does, its late fee charged to the previous borrower, and lends the
copy in the same transaction. Where the lend is then refused (the patron's limit, a block,
another acknowledgement, or another patron first in the title's holds queue, answered **409**
`code: held_for_another`), the return is undone with it: the old loan stays open and charged
nothing. The patron first in that queue borrows it, collecting the pickup the return filed. A station is
refused **403** before the copy is read. A member's checkout of a copy on an approval shelf
returns nothing and stays `already_out`. A copy already back lends as any. A scan naming
several copies whose copy is out closes no loan: it answers `outcome: choose` over the copies
on loan, and the copy picked is sent again by `book_id`.

**`POST /api/loans/desk/card`** reads a scanned card from its body, `{card_number}`, for an
**admin**, any **member in library mode** and a **station**: `{patron_id, fees_due}`, where
`fees_due` is whether anything is left unsettled. No name and no amount, since the counter screen faces the queue; the amount
is the patron's bill, `GET /api/patrons/{patron_id}/fees`. **404** for an unknown card,
**409** `code: card_withdrawn` for a replaced one.

**Overdue reminders** go out as one digest on every channel switched on, hourly from a
task started with the app. Three of them **push**: a **webhook** (the JSON below, POSTed to
an admin-configured URL), **email** over SMTP, and a **Telegram** chat. Each is toggled by
itself and they all carry the same digest, rendered as JSON for the webhook and as plain
text for the two a person reads. `POST /api/loans/overdue/notify` runs the same pass
immediately, which is what makes the feature testable by a person and what an external
cron would call instead. It answers
`{sent, loans, skipped_private, reason, detail, senders}` rather than a bare 204, because
"nothing is overdue" and "the receiver refused it" both look like silence otherwise.

The fourth is the **in app** notice, and it is not a push. A member reads the count from
`GET /api/loans/overdue/mine`, which answers `{enabled, count}`, and the loans themselves
from `GET /api/loans/overdue`. It is the only channel that needs nothing obtained first, so
it is the only one that ships switched **on**.

**`GET /api/loans/overdue` is not `GET /api/loans?overdue_only=true`, and the difference is
which question the answer is to, not who may read it.** The loans list is rooted at the
shelf and stops there, so it answers with every overdue loan over a book the caller can
see, housemates' loans included. That is the household's loans list working as designed:
bare `/api/loans` with no parameter answers the same set, and `overdue_only` opens nothing
that was closed. The overdue endpoint applies `notifications.overdue_for_viewer` on top: a
member reads the loans they lent or borrowed, and staff read every overdue loan on their
shelf.

**In library mode that narrowing lifts for every member**, so the overdue endpoint answers
with every overdue loan over a book the caller can see, which is the same set
`?overdue_only=true` answers. The mode exists for a library whose volunteers are not
admins and still have to chase a book somebody else lent out. It is a clause about who is
**party to a loan** and not about which books exist: both arms are rooted at the shelf
either way, so a private book somebody else added is as far out of reach with the mode on
as with it off, for a member and for an admin alike.

That is the rule the count above is computed with, so a screen showing one and counting the
other disagrees with itself: measured for a non admin member, a nudge reading the wide set
said 2 above a page listing 1. Both are narrowed by the shelf first, so **neither can reach
a book `visible_to` excludes**, and the choice between them is about a surface being
consistent rather than about access.

It also honours `overdue_in_app_enabled` and answers an empty page when that switch is off,
because the switch is spelled "show overdue loans in the app" and this is what it shows.
The loans list is not affected: a list of the household's loans is not the reminder
channel.

`reason` is `disabled`, `no_url`, `nothing_due`, `unreachable`, `misconfigured`,
`in_app_only`, `unexpected` or `no_address`, and is **null exactly when `sent` is true**. It is a closed
set because a client has to render the difference and cannot branch on prose; `detail` is the
same outcome as a sentence, for a log or a caller with no message catalogue. A 200 with
`sent: false` is the ordinary answer for all eight: none of them is an error in the request.
`in_app_only` is the run where the in app notice is the only channel on, so nothing was sent
anywhere and nothing was meant to be. `unexpected` is a sender that failed in a way the code
does not anticipate, neither refused nor unreachable: it is that channel's failure, the
others still run, and the server log names the exception's type and where it was raised.
Its `detail` is a fixed sentence, never the exception's message.

`senders` holds one `{sender, sent, loans, skipped_private, reason, detail}` per channel this
run had something to report, in the order in app, webhook, email, Telegram, patron email. A pushing sender
is reported when it was **tried**, and a run with nothing overdue tries none, so the list is
empty in two cases: every channel off, and nothing overdue while the in app notice is off.
The in app row appears even on a run that pushed nothing, including one with nothing overdue,
because "is it on" is the question a household with no receiver is asking.

**`sent` at the top is true when any sender that pushes delivered**, which is also the
condition `notified_at` is stamped on: a reminder went out. Stamping only on a clean sweep
would turn one broken receiver into an hourly repeat of the same list on the channels that
work, so a failed channel is reported here rather than compensated for. **The in app row
never sets it**, and that is not a detail: it delivers nothing, so counting it would stamp
every overdue loan on every run and cut the three that do push from one attempt an hour to
one per reminder interval.

**The withheld count is per sender as well as at the top.** The three that push exclude the
same private books, because each goes to a channel rather than to a person, so their three
numbers agree. The in app row reports **0**: its audience is a member, so nothing is
withheld from it.

**The patron email** (`overdue_patron_mail_enabled`) sends each patron one message about
the overdue loans that patron holds, to the address on their record, over the mail server
the email channel uses. It has its own selection: a private book a patron borrowed is
named to that patron, since a reminder about a book in your own hands discloses nothing,
and never to anybody else, so its row reports a withheld count of **0**. A patron with no
usable address is not skipped silently: the row reports `no_address`, and those loans are
not stamped by it. **Each audience keeps its own stamp**: the patron email stamps
`patron_notified_at` on the loans it delivered and the channels stamp `notified_at`, so each
chases a loan at most once per reminder interval, and a failure on one never holds the other
back. The patron email stops at its first failure that is not about one address, since any
other failure would repeat for every patron: a refused recipient, and a non ASCII address on
a server without `SMTPUTF8`, go on to the next patron. The message greets the patron by name
and lists each loan with its due date. **Switching library mode on turns this and the
email channel on, once**, leaving alone either one an admin has already set; a later switch
on does not turn them on again, and switching the mode off changes neither.

**The ready notice** goes out on the same hourly tick as its own pass beside the digest, under
its own switch, `pickup_patron_mail_enabled`, off by default; library mode leaves it off. A
patron with a copy on the counter (`ready`, before `expires_at`, not trashed) is mailed once,
at the address on their record, listing each such copy and the last day to collect it in the
library's zone, private books included for the patron email's reason. A delivered mail stamps
`pickups.patron_notified_at`; a failed one leaves it null and is tried on the next run. It is
never a row of the digest's `senders`, but it has its own standing record, `pickup_ready`, as
the patron email does: a patron with no usable address reports `no_address`, and each
attempt counts as `notice_sent` or `notice_failed`.

**The lapsing notice** is the same switch's second mail, its own pass on the tick: a copy
already told ready, still on the counter, whose `expires_at` falls within
`pickup_lapsing_lead_days` (default 1, from 1 to 30), is reminded once, stamped on
`pickups.lapsing_notified_at`. A ready mail sent inside the lead stamps it too, since it named
the last day already.

**The due soon notice** has its own switch, `due_soon_patron_mail_enabled`, off by default and
left off by library mode. An open loan to a patron falling due within `due_soon_days` (default
3, from 1 to 30), not yet overdue, not claimed returned, never a reading room loan, is mailed
once with its due date, stamped on `loans.due_soon_notified_at`; a renewal after the mail makes
it due soon again. Both notices are written in the library's language and, like the ready
notice, each keeps its own standing record, `pickup_lapsing` and `due_soon`, and counts its
attempts the same way.

**The expiry notice** has its own switch, `expiry_patron_mail_enabled`, off by default and
left off by library mode. A patron whose registration ends within 30 days, the days the record
shows the card fee due, is mailed once with the end date, stamped on
`patrons.expiry_notified_on`; a renewal moving the end makes it due a notice again. Its
standing record is `expiry`, counted the same way.

**A patron's choice of mails.** Each of the pickup, due soon and expiry notices passes over a
patron who turned it off (`patrons.wants_pickup_mail`, `wants_due_soon_mail`,
`wants_expiry_mail`, all on by default). The patron sets them with `PUT /api/patron/notices`,
which takes all three and answers the card; an admin sends any of them on
`PATCH /api/patrons/{id}`. The overdue notice has no such switch.

**A channel's standing record** is `GET /api/settings/sender-health`, admin only, one
`{sender, last_run_at, sent, reason, detail, failing_since, failures, broken}` per channel
that is switched on, and one per patron notice (`patron_mail`, `pickup_ready`,
`pickup_lapsing`, `due_soon`) whose switch is on. Every run writes it, the manual one included, so a failure survives the
run that produced it rather than living only in the container log. `sent` is null until the
channel has run at all, because "not yet" and "fine" are different answers.

`broken` is a judgement rather than a fact, and it is three rules. A refusal the app made
itself (`no_url`, `misconfigured`, `no_address`) counts at once, since all of those are raised before a
socket is opened and nothing will work until a setting changes. An `unexpected` failure
counts at once too: it is a case the code does not anticipate, and nothing says it will pass.
A destination that could not be reached counts only after **24 hours** and at least **two**
consecutive failures: one failed send is a network, every send failing for a day is a
configuration, and a design that cannot tell them apart is one a household switches off.

**Any write to a channel's own settings clears its record**, not the on/off switch alone.
Replacing an expired bot token, or correcting a mail server, port or encryption choice, is
the write that repairs the channel, so it is the write that has to clear it;
`notifications._CONFIGURED_BY` is the list of rows that count. The reminder interval is
outside that rule, being about how often a loan is chased rather than about any channel.
Nothing else clears a record: a run records only the senders it **attempted**, and a run with
nothing overdue attempts none, so a household in its steady state produces no evidence either
way. One exception: a ready, lapsing or due soon run that selects nothing clears its notice's
`no_address` record, since the rows that caused it have aged out of the selection. `last_run_at` is therefore worth reading beside `broken`, because it says how old the
verdict is.

**It is per sender per run, and never per loan.** There is no loan id in the record, so no
screen built on it can say that a particular borrower was or was not told; the most it
supports is "this channel is not getting through". Two screens draw it and both say what
they are describing: Lending settings, under the switch that repairs the channel, and the
overdue page, beside the loans, where the note above the lines states in as many words that
they are about the channel and not about any one loan. The overdue page leaves out the
ready, lapsing and due soon notices, which are not about an overdue loan. Anything stronger would need a per
loan per sender table, which [decisions.md](decisions.md) records as more than this feature
warrants.

```json
{
  "event": "overdue_loans",
  "generated_at": "2026-08-22T09:00:00",
  "count": 1,
  "loans": [
    { "loan_id": 7, "book_id": 12, "title": "Dune", "borrower": "kim",
      "due_at": "2026-08-01T00:00:00", "days_overdue": 21, "in_building": false }
  ]
}
```

**The desk's counts ride the digest where an admin asks for them** (`digest_inbox_line_enabled`,
off by default, library mode only): while any pickup is to fetch or any held title is to fill,
the payload carries `"inbox": {"to_fetch": 2, "to_fill": 1}` and the mail and chat message a
line under the count, `overdue.inbox` among the library's texts. Numbers only, over the books
the public may see, as the loans are chosen. When no digest goes out, the hourly run sends the
counts alone whenever they changed since the last ones sent, to the same channels: a mail and a
chat message of their own, and a webhook payload
`{"event": "desk_counts", "subject": "...", "text": "...", "inbox": {"to_fetch": 2, "to_fill": 1}}`.

Three properties of the request are load bearing. **Private books are excluded, on every
channel that pushes to a channel**, in the query rather than afterwards: none of the three
has a member identity behind it, and each lands where the whole household reads. The patron
email is addressed to one person about their own loans, which is why it may name one. The in app notice is
the exception and it is the rule rather than a hole in it: that query is rooted at the
Shelf, so each reader gets what `visible_to()` already says they may see, their own private
books included. `skipped_private` counts what
was held back, never names it. The webhook body is signed with HMAC-SHA256 in
`X-Endpaper-Signature: sha256=<hex>` when a secret is set, over the raw bytes, so a
receiver verifying a re-serialised payload will fail. And **redirects are not followed**,
unlike the metadata lookups: these are the requests whose payload is catalogue content
going somewhere unauthenticated.

Two properties belong to the added channels. **Telegram's host is a constant, not a
setting**: `api.telegram.org`, so the app rather than the configuration chooses where the
titles go, which is the one thing this channel has that an arbitrary webhook URL does not.
The message is sent with **no `parse_mode`**, because with one set a book called
`Kiss & Tell` or `a_b` makes Telegram reject the send and the reminder stops for everyone.
**SMTP always verifies**: the TLS context is built in `mailer.send` and there is no
setting, parameter or environment variable that relaxes certificate or hostname checking. A
mail password configured with neither STARTTLS nor implicit TLS is refused before a socket
is opened, rather than sent in the clear.

A loan is chased again only once `overdue_reminder_days` have passed since its last
reminder. `notified_at` is stamped after a delivery that succeeded, so a failure retries
on the next run. The in app notice ignores that column entirely, in both directions: it
does not stamp it, and it does not read it, because a loan is on the member's screen for as
long as it is overdue.

### Holds

A patron's place in the queue for a title whose copies are all out. **Library mode only**
(404 in a household), and a member, an admin or a station may use each door. Each names a
copy, which resolves through the caller's own shelf, so a copy the caller cannot see is a
**404**; the hold names that copy's title. `docs/data-model.md` has the rules a hold is held to.

| Method | Path | Notes |
|---|---|---|
| POST | `/api/holds` | Body `book_id`, `patron_id`, optional `not_wanted_after` (the patron's last day of wanting it) and `override_limit`. **201** with `outcome: hold` and the hold with its `position`, or `outcome: pickup` and `pickup_id` where a copy is in and is put aside at once. **409** `code: not_holdable` where no copy of the title can be lent, `already_has_it` where the patron has a copy out or put aside, `already_waiting`, `request_limit` at the patron's `max_open_requests`, which an admin passes with `override_limit`, or `lost_race` where another request's write beat this one and asking again reads the outcome. **403** for `override_limit` from a member. **404** for an unknown patron |
| GET | `/api/holds?book_id=` | The title's queue, first in line first: `position`, `surname`, `given_names` and `card_last_four`, and `card_number` for an admin only. A hold past its `not_wanted_after` is left out |
| POST | `/api/holds/{id}/cancel` | Ends a waiting hold. **409** `code: not_waiting` once it was filled, cancelled or expired |
| PUT | `/api/holds/{id}/dates` | Admin only. Body `suspended_until` and `not_wanted_after`, each written as sent, null for none; the place in line is kept. **200** with the hold and its `position`. **409** `code: date_past` for a `not_wanted_after` before today, `pause_after_end` for a `suspended_until` after it, or `not_waiting`. **403** for a member |
| POST | `/api/holds/{id}/fill` | Puts the lowest copy in of the hold's title aside for its queue, for a copy that came in by no return. **200** with `pickup_id`, `surname` and `initial`, naming whoever was first in line and no card digit. **409** `code: not_waiting` once the hold no longer waits, so a second Fill files nothing, or `nothing_in` where no copy is in for the queue |

**A copy coming back meets the queue.** A return, at the desk or by
`PUT /api/loans/{loan_id}/return`, and a lost copy found, at the desk or on the book page,
put the copy aside for the first in its title's queue as a `requested` pickup. The desk
answers `outcome: held` with `held`: the `pickup_id`, the patron's `surname` and the
`initial` of their given names, and no card digit. The other two doors answer as before. A
hold suspended until a later day, and one whose patron's card has expired, are passed over
and keep their place. A loan to a patron waiting for the title, of a copy its queue could take,
takes them out of it. A private, restricted, trashed, approval, reserved or never lent copy,
or a file, is put aside for nobody. **A renewal is refused** `409` `code: wanted`, at the desk
and on the patron's card, while a hold that capture would take waits for the title and the
copy is one it could serve; the refusal names nobody.

### The fetch inbox

The copies put aside for a borrower, from the shelf to the counter and back. **Library mode
only** (404 in a household); any member's and a station's. Every list, count and verb reads
through the caller's own shelf, so a pickup on a copy the caller cannot see is a **404**.
Each verb answers the pickup: `id`, `book_id`, `state`, `ready_at`, `expires_at`,
`put_back_at` and `passed_on_to_book_id`. `docs/data-model.md` has the states.

| Method | Path | Notes |
|---|---|---|
| GET | `/api/pickups?tab=&sort=` | One list, at most 500 rows: `to_fetch` (the default; requested or being fetched), `on_the_counter` (ready, its date not passed) or `to_put_back`. `sort` is `shelf` or `surname`; the counter opens by surname, the others by shelf. A row names the copy and its borrower; `card_number` is an admin's own session's, never a station's; anybody else reads `card_last_four` |
| GET | `/api/pickups/counts` | How many wait on each list: `to_fetch`, `on_the_counter`, `to_put_back` |
| POST | `/api/pickups/{id}/fetch` | A member walks to the shelf for it. **409** `code: not_to_fetch` where somebody already is, or it is no longer to fetch |
| POST | `/api/pickups/{id}/ready` | On the counter until `expires_at`, fixed now: the borrower's terms' `pickup_hold_days` on, moved off closed days, to closing time. **409** `not_to_fetch` |
| POST | `/api/pickups/{id}/not-found` | Closes it `not_found` and puts the next copy in aside for the same borrower; `passed_on_to_book_id` names it, null where none is in, and then a hold it filled waits again. An approval's pickup is never passed on. **409** `not_to_fetch` |
| POST | `/api/pickups/{id}/cancel` | Closes a live pickup. **409** `code: not_live` once closed |
| POST | `/api/pickups/{id}/put-back` | The copy is back on its shelf. **409** `code: nothing_to_put_back` where there is no such task or the copy is out again |

### Patrons

Every route is **admin** only, gated on the router before any lookup, so a member is a
**403** for every id. `docs/data-model.md` has the rules a patron record is held to.

| Method | Path | Notes |
|---|---|---|
| POST | `/api/patrons` | Register a patron. `card_number` is optional: left out, an eleven digit number is issued; typed, it is kept upper cased. **409** `code: card_copy_shaped` for a number that reads as a copy's number or an ISBN, and a plain **409** for a number another patron carries or one withdrawn |
| PATCH | `/api/patrons/{patron_id}` | Change the fields sent. A new card number is refused as at registration and withdraws the old one for good |
| POST | `/api/patrons/{patron_id}/card` | Replace a lost card: a new number is issued and the old one withdrawn for good. Loans stay with the patron |
| POST | `/api/patrons/cards/plan` | What the PDF below prints for the same body: `pages`, `printable`, `skipped` (ids naming nobody), each card's `patron_id`, `page`, `slot` and `barcode`, the card number exactly, and each refusal with the patron's `name` and `reason`. Takes `patron_ids` (1 to 500), a label `stock`, a printer `profile`, `start_at` and `valid_until_caption`. **409** `code: library_name_missing` while the library has no name (`PUT /api/library/profile`). Rationed on the label plan's counter |
| POST | `/api/patrons/cards/pdf` | The same cards as a PDF, `endpaper-cards-<date>.pdf`. **409** when no card is placed. Rationed on the label PDF's counter |

**A free registration is renewed on the staff record**, by an admin or by any member in
library mode: `POST /api/patron-records/{patron_id}/renewal` moves it a year on from the
later of its end and today where no card fee is charged (fees off, a free or absent rule, or
the no fees mark), from 30 days before the end or once it has passed, and answers the staff
record, whose `renews_free` says whether it may. Takes `expires_on`, the end the caller saw.
**409** `code: registration_moved` where the end is no longer the one sent, `no_expiry`,
`card_fee_open` while a card fee is unsettled (its payment renews), `card_fee_charges`, and
`not_due` more than 30 days before the end.

**The desk reads a card case blind**: `POST /api/loans/desk/checkout` upper cases
`card_number` as it was stored, and answers a withdrawn number **409** `code: card_withdrawn`
rather than 404, so the counter keeps a lost card.

**A card prints the library's name, the patron's name and the card number** in bars and
digits, never an address or any other contact detail. With `card_shows_valid_until` on
(`PUT /api/settings`, off by default), a patron whose registration has an end date also
gets the line `valid_until_caption` followed by the date in ISO 8601; the caption is the
caller's, in the reader's language, since the sheet is drawn with no locale.

In library mode a patron also carries `category_id` and `fee_exempt`, the fee terms below;
**409** `code: category_unavailable` for a category that does not exist or is retired. A
household's write drops both and its read answers null. A record read in library mode carries
`card_fee_due`: fees in force, `expires_on` past or within 30 days, a rule that charges and no
card fee unsettled; never for a registration with no end, and null in a household.

### Digital copies

The files library mode may lend. Every route is **admin** only, then **404** outside library
mode, both on the router. A Book is resolved as the admin sees it, so another member's
private Book is **404**.

| Method | Path | Notes |
|---|---|---|
| GET | `/api/digital-copies/store` | `configured`: whether the operator mounted a lending store. Never the path |
| GET | `/api/digital-copies` | One page of the files on Books the admin may see, by Book id |
| GET | `/api/digital-copies/{book_id}` | The Book's file, its `rights`, `lendable` and `concurrent_loans` (null for no limit, 0 with no basis). **404** where it has none |
| PUT | `/api/digital-copies/{book_id}` | Record the ebook's `store_path` and its `rights`: a `basis` of `public_domain`, `open_licence` with its `licence_id`, `own_work`, or `licensed` with its `copies_held`. A changed basis is attested by the caller. Null `rights` records the file and leaves it not lendable. **409**, writing nothing, with `code`: `no_lending_store`, `not_an_ebook`, `outside_the_store`, `not_epub_or_pdf`, `no_such_file_in_the_store`, or `record_set_book` for a vendor's licensed ebook, whose file the vendor holds |
| DELETE | `/api/digital-copies/{book_id}` | Stop lending the file; the store keeps it. **404** where there is none |

### Readium LCP

**Experimental: verified against the test profile only.** Every route answers **404** outside
library mode, on the router, and every route but the settings answers **404** until LCP is
configured. The settings and the test are **admin** only. A refusal carries `code` beside its
message.

| Method | Path | Notes |
|---|---|---|
| GET | `/api/lcp/settings` | The settings: `has_password` and `password_unreadable`, never the password |
| PUT | `/api/lcp/settings` | Replace them, the password only when sent. **422** for a server address with a user name, a query or a fragment, or one changed while the stored password is kept. **409** with no key to seal the password |
| POST | `/api/lcp/test` | Ask each server a question that needs the login: `outcome` of `answered`, `refused`, `unreachable` or `unexpected` |
| PUT | `/api/lcp/copies/{book_id}` | **Admin.** Link the Book's file to `content_id`, asked of the License Server first. **404** for no file. **409** with `code`: `no_rights_basis`, `unknown_lcp_content` or `lcp_content_linked_to_another_file`. **502** with `code`: `lcp_credentials_refused`, `lcp_unreachable` or `lcp_unexpected` |
| DELETE | `/api/lcp/copies/{book_id}` | **Admin.** Drop the link. **404** where there is no file or no link |
| GET | `/api/lcp/passphrase` | Any member. `has_passphrase` and the hint, never the passphrase |
| PUT | `/api/lcp/passphrase` | Any member. Set the passphrase the caller's licences open with, and its hint; only its SHA 256 is stored. **422** for a passphrase under 8 characters, a common password, the user name or the account's own password, and a hint containing the passphrase |
| GET | `/api/lcp/loans/{loan_id}/licence` | The caller's own loan only: the licence, `application/vnd.readium.lcp.license.v1.0+json`, as `loan-<mark>.lcpl`. Issued at the first fetch, ending with the loan, and the same document after. **404** for another member's loan, an admin's included, an unknown one and a file with no LCP link. **410** with `loan_ended`. **409** with `no_lcp_passphrase` or `unknown_lcp_content`. **502** with `code`: `lcp_credentials_refused`, `lcp_unreachable` or `lcp_unexpected`, and a fixed message naming no server address |
| POST | `/api/lcp/copies/{book_id}/notify` | The `lcpencrypt -notify` post: its `uuid` is linked as the `PUT` links `content_id`, with its refusals. HTTP basic auth with the LCP user name and password, and nothing else, reaches a public Book, counted as a sign in is, by user name and address. **401** for any other credential or a session |

### Digital loans

Loans of a lendable file. Every route needs a session, then answers **404** outside library
mode. A loan is `active`, `returned` or `expired`, read against the clock, and `ends_soon` says an
active one ends within a day. Trashing the Book, `DELETE /api/digital-copies/{book_id}` and a
`PUT` there with null `rights` end every active loan of the file.

**The file goes out through one download link per loan**, given in `download_path` to the
borrower alone: open from the borrow for 48 hours, never past the loan's end, and for three
downloads (`downloads_left`, `link_ends_at`). It needs the borrower's own session. Each
download is marked with the loan's opaque mark, never the borrower's name or address. An EPUB
takes a colophon page at the end and a `<meta name="endpaper:loan">` in the package; a PDF, a
footer line on every page, an `/EndpaperLoan` entry in its document information and
an `endpaper:loan` property in its XMP packet. A file whose licence carries `ND` takes the
metadata marks alone. A file that cannot be marked, such as an encrypted or malformed PDF, is not
lent: the borrow is refused with `cannot_be_marked`. A PDF whose fault only the whole rewrite
finds, such as an XFA form or an attached file, which would reach the reader unmarked, is refused
at the download instead, with the same code, counting nothing. Where mail
is configured, the library's web address is set and the account's address is verified, the
borrow mails the borrower the Book's page, never the link.

| Method | Path | Notes |
|---|---|---|
| GET | `/api/digital-loans/rule` | `loan_days`: how long a new loan runs |
| PUT | `/api/digital-loans/rule` | **Admin.** Set `loan_days`, 1 to 3650. A running loan keeps its end |
| GET | `/api/digital-loans/mine` | One page of the caller's own loans, newest first; `active_only` defaults to true |
| GET | `/api/digital-loans` | **Admin.** One page of every member's loans on Books the admin may see |
| POST | `/api/digital-loans/books/{book_id}` | Record the caller's loan of the Book's file for the loan period. **409**, writing nothing, with `code`: `not_lendable`, `withdrawn`, `lost`, `restricted`, `reading_room`, `already_borrowed`, `all_copies_out` or `cannot_be_marked` |
| GET | `/api/digital-loans/download/{token}` | The marked file, counted as one download. **404** for another member's link; **410** with `code` `loan_ended` (also a forged signature), `link_expired` or `downloads_used`; **409** with `file_unavailable` or `cannot_be_marked`. Nothing is counted on a refusal |
| PUT | `/api/digital-loans/{loan_id}/return` | End the loan now: the borrower's own, or any for an admin. A loan holding a Readium LCP licence (experimental) has it revoked at the server first. **404** for a loan the caller may not read, **409** for one already ended, **502** with `lcp_not_revoked` where the licence was not revoked or LCP is no longer configured, the loan left open |

### Fees

Every route is **admin** only, then **404** outside library mode, both on the router, but for
a patron's bill and a payment, which any **member** in library mode reaches (marked
**Member**). Every amount is an integer of minor units of the library's currency.

| Method | Path | Notes |
|---|---|---|
| GET | `/api/fees/settings` | The switch, the currency with `currency_exponent`, `block_at_minor`, `lost_replacement_minor`, `lost_processing_minor`, `lost_after_days` and `in_force` |
| PUT | `/api/fees/settings` | Replaces them, but for `lost_replacement_minor`, `lost_processing_minor` and `lost_after_days` (1 to 3650 days past due before the ticker declares a patron's loan lost), which a body leaving them out keeps and a null clears. **422** for fees switched on without a currency, a code that is not an ISO 4217 currency, or a limit out of bounds, and with an entry of `type: time_zone_missing` for fees switched on while the library profile stores no time zone. **409** `code: currency_in_use`, changing nothing, for a currency changed or cleared while a rule in force carries an amount, a block limit is set or a lost amount is, since every stored amount is in the current currency |
| GET | `/api/fees/categories` | Every patron category, retired ones included, by name, each with `patron_count` |
| POST | `/api/fees/categories` | Add one. **409** `code: category_name_taken` where one not retired carries the name in any case |
| PATCH | `/api/fees/categories/{category_id}` | Rename one; its rules stay with it. **409** `category_name_taken`, and `category_retired` |
| POST | `/api/fees/categories/{category_id}/retire` | Retire one and supersede its rules. **409** `code: category_in_use` with `count` while any patron carries it, which changes nothing |
| GET | `/api/fees/rules` | Every overdue rule, those in force first, then the history, newest first |
| PUT | `/api/fees/rules/{category}/{collection}` | Set the rule for one key, superseding the one in force; `default` on either side is the null key. A body with no `amount_minor` is a free rule and carries nothing else, where `grace_days: 0` and `skip_closed_days: false` read as absent; a charging one names `per`. **404** for a key naming nothing, **409** `category_retired` |
| DELETE | `/api/fees/rules/{category}/{collection}` | Remove the rule for one key, so the lookup falls through. **204** whether or not one was in force |
| GET | `/api/fees/card-rules` | Every yearly card fee rule, those in force first, then the history, newest first |
| PUT | `/api/fees/card-rules/{category}` | Set the card fee for one category, `default` for the null key, superseding the one in force. No `amount_minor` is a free rule. **404** for a category naming nothing, **409** `category_retired` |
| DELETE | `/api/fees/card-rules/{category}` | Remove it, so the lookup falls through to the default. **204** whether or not one was in force |
| POST | `/api/fees/{fee_id}/waive` | Waive what is left of a fee, or `amount_minor` of it, with a `reason`. **422** without a reason, **400** `code: overwaived` past what is left; **409** `fee_settled`, `fee_anonymised` |
| GET | `/api/fees/log` | Paged, newest first: each payment, void, waiver, write off, hand charge, card fee, lost charge, found copy, refund, refund's void and rule change of either kind, with when, and who for every line but a write off and a rule change. Read off the rows, never stored; a rule on a collection the admin may not be told exists is left out |
| GET | `/api/patrons/{patron_id}/fees` | The patron's bill: `owed_minor`, every fee oldest first with what was paid and forgiven on it, a replacement's `replacement_source`, its `found_at` and the `refund_due_minor` paid on it once found and not yet given back, every receipt and every refund newest first, a receipt with `for_another` and the `payer_name` it was taken for another patron with. A member and a station read the fees still owed or with money due back, and no receipt or refund. A loan over a copy the reader may not see is `withheld`, with no title, id or date. **Member**, **Station** |
| POST | `/api/patrons/{patron_id}/payments` | Take a payment: `total_minor`, `method`, `request_key` (a UUID) and optional `fee_ids`. Allocated oldest fee first unless fees are named. **201** with the receipt; **200** with the first receipt for a `request_key` sent before, writing nothing. **400** `overpaid` past what is owed, `fee_not_owed`, `mixed_currencies`; **409** `request_key_taken` for another patron's key. **Member**, **Station** |
| GET | `/api/patrons/{patron_id}/pay-for-another` | What a person paying for this patron is told: `currency`, `currency_exponent`, `owed_minor` and `late_items`, the count of loans with a late fee still owed. Never a title, a date or a fee line. **Member** only: a station is **401** |
| POST | `/api/patrons/{patron_id}/pay-for-another` | Take a payment brought by another person: `total_minor`, `method`, `request_key` (a UUID) and an optional `payer_name`, sent only where the payer asks to be named. Allocated oldest fee first. **201** with the payer's receipt: the payee as `Surname, I.`, the library, currency, amount, time, `payer_name` and id, and no card, title or fee line; the patron is mailed the amount and the day, and the payer's name where given. **200** with the receipt for a `request_key` sent before, writing and mailing nothing. **400** `overpaid` past what is owed; **409** `request_key_taken` for another patron's key. **Member** only: a station is **401** |
| POST | `/api/patrons/{patron_id}/charges` | Charge by hand: `amount_minor` and a `reason`. **422** without a reason; **409** `fees_not_in_force` |
| POST | `/api/patrons/{patron_id}/card-fee` | Charge the yearly card fee at the amount of the patron's rule now: their category's, else the default's. Paid or waived in full, it moves `expires_on` a year on. **409** `fees_not_in_force`, `card_fee_open` while one is unsettled, `no_card_fee` for the no fees mark or a free or absent rule. **Member** (Q267), **Station** |
| POST | `/api/patrons/{patron_id}/refunds` | Give back money paid on a found copy's replacement: `fee_id`, `amount_minor`, `method` and `request_key` (a UUID). Changes no balance. An admin or any joined station; a member's own session is **403**. **201** with the refund; **200** with the first refund for a `request_key` sent before, writing nothing. **422** `over_refund` on `amount_minor` above what is due back on the fee; **400** `fee_not_refundable` for a fee not this patron's; **409** `request_key_taken` for another patron's key. **Station** |
| GET | `/api/receipts/{receipt_id}` | One receipt with a line per fee paid, for the print view. **Station** |
| POST | `/api/receipts/{receipt_id}/void` | Void it with a `reason`, once; what it paid is owed again, and a card fee it settled moves `expires_on` back unless an admin has edited it since. **422** without a reason; **409** `receipt_voided`, `receipt_anonymised`, `card_fee_moved_since` while a later card fee of the patron moved `expires_on` on from one it settled: that receipt is voided first; `refunded` while a refund gives back what it paid: the refund is voided first |
| POST | `/api/refunds/{refund_id}/void` | Void it with a `reason`, once; what it gave back is due back again. **422** without a reason; **409** `refund_voided`, `refund_anonymised` |

A route marked **Station** takes a scanning station's token; the waiver, the hand charge and
either void refuse one with a 401, since each is a judgement recorded against a person.

### Access to a digital copy

A digital copy is not lent, because nothing comes back: a member asks its holder for
access, and the holder grants or declines. A digital copy is an ebook, or an audiobook that
carries a digital reference; an audiobook with none is a disc, which the CSV import files
under that format, and is lent. **The holder is the member who added the book
when the request was made**, stored on the request and never changed, so merging the book
into another member's entry hands the request to nobody new. A grant records who gave
access and when; it never expires and is never returned. **It shares no file**: Endpaper
holds none, and a digital reference's path is on whichever member's machine recorded it,
so the copy itself is handed over outside the app.

A loan already open on a digital copy is left as it was and can still be returned. Only a
new one is refused.

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/api/books/{id}/access-requests` | read | The requests the caller holds or made, oldest first |
| POST | `/api/books/{id}/access-requests` | read | 201, `status: pending`. **409** with `code` `not_digital`, `no_holder` (the caller added the book, or nobody did; nothing is stored) or `already_requested` (one waiting or granted) |
| PUT | `/api/books/{id}/access-requests/{request_id}` | holder | Body `{"granted": bool}`. **403** for the requester, **404** for anybody else, **409** `already_answered` |

A request is read only by its requester and the holder, and only on a book the caller can
see, so an invisible book is a 404 on every route here. A declined request may be followed
by a new one.

### Notes

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/api/books/{id}/notes` | read | Oldest first; the shared ones and the caller's own |
| POST | `/api/books/{id}/notes` | read | 201; content must be non-empty; shared |
| PUT | `/api/books/{id}/notes/{note_id}` | author or admin, of a note they can read | **403** otherwise |
| DELETE | `/api/books/{id}/notes/{note_id}` | author or admin, of a note they can read | 204 |

A `note_id` belonging to a different book returns 404. The ids must agree, so a note cannot
be reached through a book the caller happens to have access to.

**A note carries `is_private`**, and a private one is visible to its author and to nobody
else, an admin included. `NoteOut` reports the flag; `NoteCreate` does not accept it, so
every note written through this API is shared and the private ones are what a CSV import
writes for a review the file carried. A private note somebody else wrote is **404** on
`PUT` and `DELETE`, not 403, because a 403 confirms it exists. The 403 above is for a
**shared** note the caller did not write. [data-model.md](data-model.md) carries the rule.

### Quotes

A passage copied out of a book, the page it is on, and optionally a remark about it. A quote
is visible to whoever can see the book, and only its author or an admin may change it. It
carries no privacy flag of its own, unlike a note: a quote is a transcription of the book's
words where a note is the member's own.

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/api/books/quotes` | signed in | Every visible quote, newest first, paginated |
| GET | `/api/books/{id}/quotes` | read | In reading order: by page, unpaged last |
| POST | `/api/books/{id}/quotes` | read | 201; `text` must be non-empty |
| PUT | `/api/books/{id}/quotes/{quote_id}` | author or admin | **403** otherwise |
| DELETE | `/api/books/{id}/quotes/{quote_id}` | author or admin | 204 |

`GET /api/books/quotes` is declared **before** `/{book_id}`, like `/export` and `/trash`,
or it would be a request for the book with id "quotes". It is a book query: it returns a
title, an author and a cover per row, so `visible_to()` filters both the rows and the
count.

Bounds, all of them 422 rather than 500: `text` is 1 to 2,000 characters, `note` is at
most 1,000, and `page` is 1 to 100,000. All three are stated again as CHECK constraints
(`ck_quotes_text_bounds`, `ck_quotes_page_bounds`), because a restore inserts through Core
and never sees the schema, and because SQLite does not enforce a `VARCHAR` width.

The excerpt's ceiling is lower than a note's 10,000 on purpose: a quote is a verbatim
excerpt of somebody else's copyrighted text, and 2,000 characters is about one printed
page.

A `quote_id` belonging to a different book returns 404, for the same reason a `note_id`
does.

### Highlights

A passage a member marked on a reading device, and their note on it. **Private by default**:
a highlight is visible to its author, and to whoever can see the book once its author
shares it. There is no admin arm, on reading or on sharing.

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/api/books/{id}/highlights` | read | The caller's own and the shared ones, in page order |
| POST | `/api/books/{id}/highlights/koreader` | read | One KOReader sidecar's highlights, as the caller's |
| PUT | `/api/books/{id}/highlights/{highlight_id}/sharing` | author | `{"is_shared": bool}`; **404** for one the caller cannot read, **403** for another member's shared one |
| DELETE | `/api/books/{id}/highlights/{highlight_id}` | author | 204. Deletes it and remembers its key, so no later import or Readwise pull brings it back; **404** for any highlight the caller did not write, shared or not |

**The import is repeatable.** Each highlight is unique on its author, its source and a key
the source gives it, so a second run of the same sidecar answers `unchanged` for every row the first wrote, an
edited note or an adjusted mark answers `updated`, a new mark is `created`, and a mark the
member deleted here is `left_deleted`. KOReader gives
an annotation no id: the key is SHA-256 over the file's partial MD5 and the mark's creation
time, which KOReader does not change when a mark is adjusted. A mark with no creation time, or
two in one request made in the same second, is keyed on its start and end positions as well,
so adjusting one of those makes a new row, and so does a second mark appearing in the second
of one already imported; deleting one of such a pair leaves the other its row. The browser
sends every mark of one second in one request. A re-converted book has a new fingerprint, so
its highlights arrive as new rows. **An import never deletes**: a mark deleted in KOReader
stays here. A member deletes their own highlight by hand instead, and it stays deleted on
every later import, even while KOReader still has the mark. Sharing is kept on a re-import onto the same book. **A highlight that changes book
is private again, on every path**: one an import moves to another book, and every one a merge
moves to the survivor, because that book's readers are not the audience its author chose.

**The sidecar must match the book by fingerprint.** `partial_md5` is the sidecar's
`partial_md5_checksum`, and the book must hold a file reference carrying it, or the answer is
**409** `not_held`. The browser finds the book through `POST /api/books/file-holders` and
reports a sidecar no visible book holds, or more than one does, rather than guessing.

**`highlighted_at` is the device's wall clock with no zone**, because KOReader records none:
it is stored as the digits the sidecar gave and returned as the same text,
`YYYY-MM-DD HH:MM:SS`, rather than as a `date-time`, which would need an offset.

Bounds: `text` 1 to 10,000 characters, `note` up to 10,000, `chapter` up to 1,000, `page` 1
to 100,000, each position up to 4,096, no NUL in any of them, and up to 5,000 highlights per
request. **Sharing is held to the quote ceiling**: a passage longer than 2,000 characters,
counted in code points, answers **409** `too_long_to_share`, since a shared highlight is shown
to the shelf as a quote is.

### Digital references

Where a member says one of their book files is. **Endpaper never receives the file**: the
client parses it in the browser and sends metadata, so no bytes reach the server on any
route here and nothing the server stores has been read, opened or checked by it.

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/api/books/digital-references/missing` | signed in | Every flagged reference on the shelf the caller can see, newest miss first, paginated |
| POST | `/api/books/file-holders` | signed in | Which books the caller can see already hold each of up to 500 files; a read |
| GET | `/api/books/digital-references?root_label=` | signed in | Every reference under one root on the shelf the caller can see, oldest first, paginated |
| POST | `/api/books/digital-references/sweep` | signed in | Sightings and misses under one root, up to 500 together; a miss flags, never deletes |
| GET | `/api/books/{id}/digital-references` | read | In insertion order |
| POST | `/api/books/{id}/digital-references` | write | 200; a report, not a create |
| POST | `/api/books/{id}/digital-references/{reference_id}/missing` | write | 200; flags, never deletes |
| DELETE | `/api/books/{id}/digital-references/{reference_id}` | write | 204 |

A reference is visible to exactly whoever can see the book, and whoever may write the book
may write its references, which is the shared shelf rule tags and covers already follow. A
reference on a book the caller cannot see is a **404 on the book**, never a row. A
`reference_id` belonging to a different book is 404, for the same reason a `quote_id` is.

**The picked directory's own name belongs to `root_label`; `relative_path` is what lies
beneath it.** The server cannot enforce that, so it is a rule of the contract: a browser's
`webkitRelativePath` leads with the picked directory's name, and a client that sends it whole
and a client that strips it write two rows for one file.

**The POST is a sighting and it is idempotent on the location.** A reference is identified
by `(root_label, relative_path)`, so reporting the same file twice refreshes one row rather
than making two: re-importing a folder somebody imported last month is the case that makes
this matter, and a directory pick is hundreds of files in one gesture. It answers **200 and
not 201** for the same reason: the route is not a create.

**A report fills in a fingerprint the row is missing and never replaces a different one**,
the rule a folder sweep and a merge keep too. Size, modification time and digest are written
together, and only where every half already stored is the same as the one sent. A root is
only a folder name, so two members' folders can share it and a path beneath it, and a
replacing report would put one member's file's fingerprint on the other's. **`root_confirmed`
only rises**: a bare filename report does not undo a directory pick's corroboration.

**What the server knows, and what it only stores.** `root_label`, `relative_path`,
`root_confirmed`, `size_bytes`, `file_modified_at` and `partial_md5` are a client's claim and are accepted
as one. `created_at`, `confirmed_at` and `missing_since` are the server's clock and **a
client cannot set any of them**: a payload naming one is ignored. `confirmed_at` is when
this server was last **told** the file was there, not when anybody looked; the server
cannot see the file, so it can never say more than that.

**Staleness is reported, never detected here.** A client that goes looking either reports a
sighting, which fills in a fingerprint the row is missing and clears `missing_since`, or
reports it missing, which sets `missing_since` once and does not move it on a repeat. **A missing report never
deletes the row**: a phone that cannot reach the NAS reports every file on the NAS missing
and is telling the truth about what it can see, so acting on it would let one browser with
a drive unplugged erase where the library is. Only the DELETE removes a reference, and only
a member issues that.

**`GET /api/books/digital-references/missing` is the reader for the flag**, and the only
route in this family that is not per book. Declared before `/{id}`, like `/quotes` and
`/trash`, and paginated: it is a book query, so `visible_to()` filters the rows and the
count. The rows are references rather than books, because the flag is per location and a
book at three paths with one gone is not a missing book. Newest miss first, tied on the id
so a burst of misses sharing one clock value cannot repeat a row across a page boundary.
Each row carries `book_id`, which is what makes it actionable, plus the book's title,
author and cover.

**It is scoped by the shelf and by nothing else**, which is the same rule as the per book
listing above rather than a looser one: a reference has no member of its own, so its
visibility is its book's entirely, and a book the caller cannot see is unreachable here as
it is anywhere else. **What it changes is the price, so say what it discloses**: a
reference is an unverified path on somebody's machine, and this route hands over every
flagged one on the shelf in a single request where reading them per book is one request
each. **There is deliberately no "my own references" view.** It would need a reporter
column the table does not have: whoever may read a book may report a file on it, so the
row's reporter is not the book's adder, and scoping by the adder would hide a member's own
missing files on books somebody else added, which is the ordinary household case.

Bounds, all of them 422 rather than 500: `root_label` and `relative_path` are each 1 to
4,094 characters **and are bounded together at 4,094**, which is this host's `PATH_MAX` less
the NUL and one separator. Either half may take all but one character of that budget. A NUL
in either is refused, and nothing else about a path's shape is: a leading slash, a `..` and
a drive letter are all things a real path looks like, and this server never resolves any of
it. `size_bytes` is 0 to 9,007,199,254,740,991, which is the largest integer a browser's
`File.size` survives being a JSON number as. Every one of those is stated again as
`ck_digital_references_bounds`, because a restore inserts through Core and never sees the
schema, **except the NUL refusal, which this CHECK does not make**. `length()` cannot
express it, since it counts characters up to the first NUL and so reports a length a
NUL-carrying value does not have. The constraint bounds the pair in bytes instead, at four
times the character budget, which bounds such a value without having to detect it. That arm
refuses nothing **NUL free** that the character arm admits, and refusing the rest is what it
is for: UTF-8 is at most four bytes per character, so the widest legitimate pair lands
exactly on the byte bound.

**A new location is refused with a 409 for one of two reasons**, and the body's `detail` is
an object, `{message, code}`, whose `code` says which:

| `code` | when | also carries |
|---|---|---|
| `file_held_elsewhere` | another book the caller can see already holds the location | `book_id`, the lowest id holder, so the client can put the file there |
| `reference_ceiling` | the book already holds 16 references | nothing more |

**A location belongs to one book among those a member can see.** A book the caller cannot see
answers as no book does, and the report goes ahead: a refusal would confirm that somebody
privately holds that exact file. A location two books held before this refusal existed is
left as it is, and either may re-confirm it. The ceiling is counted **per book rather than
per request** and binds a new location only, so a book already at the ceiling can still
re-confirm what it holds.

**`partial_md5` is KOReader's fingerprint of the file**, nullable, and exactly 32 lower case
hex digits where present (422 otherwise, and `ck_digital_references_partial_md5` on the
column). The browser computes it at the pick from twelve 1 KiB windows at offsets 0 and 1,024
times 4 to the powers 0 to 10, which is KOReader's `util.partialMD5`; it is not a content
hash, since the file's length is no input. It is the key KOReader's progress sync names a
document by, which is why it is this digest and not a full one.

**`POST /api/books/file-holders` asks which books already hold some files**, so a scan queue
adds nothing twice. The body is `{"files": [...]}`, 1 to 500 entries, each a location
(`root_label` and `relative_path`, both or neither, bounded as a report's are), a
`partial_md5`, or both; an entry naming nothing is a 422. The answer is
one `{"holders": [...]}` per file in the order asked, each holder giving `book_id`,
`reference_id`, the book's `format`, and whether it matched on `same_location`,
`same_partial_md5` or both. **A book the caller cannot see answers as no book does**, an
empty list, because the lookup starts from the caller's shelf; trashed books are absent for
the same reason. A POST because up to 500 paths do not fit a query string; it writes nothing.

**A re-picked folder sweeps the references under its root.** The client lists them with
`GET /api/books/digital-references?root_label=`, compares each `relative_path` with the files
the pick holds, and answers through `POST /api/books/digital-references/sweep` with
`{"root_label", "seen": [...], "missing": [...]}`: each sighting is a `reference_id` with the
fingerprint read now, each miss a `reference_id`, 1 to 500 of them together. A miss follows
the per reference flag's rules, so it never deletes. A sighting clears `missing_since`, sets
`root_confirmed`, and writes its fingerprint **only where each stored half is unset or the same
as the one sent**, so it fills a gap and never replaces what another look recorded. **Who may
flag a reference is who may write its book**, and on this shared shelf that is every book the
caller can see, so both routes start from the caller's shelf: an id on a book the caller
cannot see, or under another root, is written to by nothing and is absent from the answer,
which lists the ids it did write as `seen` and `missing`.

**A root is only a folder name**, so two folders sharing one, such as two members' Calibre
libraries under Calibre's default name, are one root here, and a pick of either lists the
other's files as not found. The browser client therefore writes sightings at the pick and
sends misses only when the member presses to mark the files it lists, each linked to its
book; a pick holding none of the saved paths is taken for a different folder and writes
nothing. Telling two such folders apart needs a record of who saved each reference, which
the table does not keep.

### Store identifiers

What a store calls a book, where that is not an ISBN. **Asserted only when a book is
added**, by `POST /api/books` and `POST /api/books/scan`, which share one handler and are
how an import carries one in, and read back on every book a member fetches. Two other
routes write the table without asserting anything new: `POST /api/books/merge` carries the
rows of the books it folds in onto the survivor and drops what will not fit, and
`POST /api/backup/restore` reinstates this table with the rest of the database.

| Method | Path | Access | Notes |
|---|---|---|---|
| DELETE | `/api/books/{id}/identifiers/{identifier_id}` | write | 204 |

The shared shelf rule again: an identifier is visible to exactly whoever can see the book,
and whoever may write the book may write its identifiers, because the row carries no member
of its own. A row on a book the caller cannot see is a **404 on the book**, never a row, and
an `identifier_id` belonging to a different book is 404, exactly as a `reference_id` is.

**There is no route that changes one, and that is the design rather than an omission.** An
identifier is a claim about which record in somebody else's catalogue this book is, so it is
a fact rather than a preference: it is removed, never edited, which is the rule
`DELETE /api/books/authors/identifiers/{id}` states for a person's.

**Unlike that one, nothing re-asserts a book's identifier, and the way back is a detour
that is not always open.** An author's identifier is written again by the next catalogue
record the server fetches, so deleting one there is nearly free. Nothing asserts a book's
onto a book that already exists: re-reading the store's file offers the book a second time,
and merging that second book in is what carries the row across.

**Where the book already holds the ISBN that file carries, there is no second book**: the
add answers **409** on the duplicate ISBN, so nothing exists to merge. An export carrying
both an ISBN and a store identifier is the ordinary case, so this is the common half rather
than the corner. A client should ask before removing one and should not promise a way back.

### Settings, stats, users

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/api/settings/login-image` | **public** | **404** when none is set |
| POST | `/api/settings/login-image` | **admin** | **403** for a non-admin |
| GET | `/api/library/public` | **public** | The library's name and opening hours, for a Lectern before sign in: the week, dated exceptions and one off closures from 400 days ago on, kept so an overdue fee still skips a day the library was closed, and every yearly closure. **404** outside library mode; rationed by the public catalogue's limit |
| GET | `/api/library/profile` | **admin** | The same, for the editor, in either mode, with `time_zone`, the zone stored or else the server's (`TZ`, else the zone `/etc/localtime` names, else UTC), and `closed_days_due`: the dates from today on, through the 366 days ahead for a yearly closure, that a dated exception or a closure closes and a loan out is still due on, the earliest 120, which the hours form offers to move. Empty in a household and with no time zone chosen |
| PUT | `/api/library/profile` | **admin** | Replaces the name, the hours and `time_zone`, which every save carries: the one write of the zone that fees, due dates and reading room closings read. **422** for a zone the server does not hold, a span closing before it opens, a third span in a day, overlapping spans, more than 120 dated exceptions, more than 60 closures, or a closure ending before it starts or spanning more than 366 days. Exceptions dated, and one off closures ending, more than 400 days ago are dropped, and no read answers them; a yearly closure is never dropped. `opening_hours: null` removes the table. Answers as the editor's read does |
| GET | `/api/library/legal/public` | **public** | The library's imprint, privacy notice, accessibility statement and postal address: each page a text, a link to where the library publishes it, or both, and the statement's conformance status. **404** outside library mode; rationed by the public catalogue's limit |
| GET | `/api/library/legal` | **admin** | The same, for the editor, in either mode |
| PUT | `/api/library/legal` | **admin** | Replaces them whole. **422** for a link that is not an absolute http(s) URL, or a text past its bound |
| GET | `/api/settings/features` | **public** | Feature flags and the default language |
| GET | `/api/settings` | **admin** | The full record, API key masked |
| PUT | `/api/settings` | **admin** | Partial update; absent fields are left alone |
| GET | `/api/settings/sender-health` | **admin** | What each switched-on reminder channel last did. See the Loans section |
| GET | `/api/settings/credential-key` | **admin** | Whether an encryption key is in place, and where from. Never the key |
| POST | `/api/settings/credential-key` | **admin** | Makes one and returns the recovery phrase. **409** when one already exists |
| PUT | `/api/settings/credential-key` | **admin** | Takes a recovery phrase back in. **400** on a phrase that fails its checksum |
| DELETE | `/api/settings/credential-key` | **admin** | Discards the key, so a new one can be made. Reports how many logins it stranded |
| PUT | `/api/settings/catalogue-sources/{source}/credential` | **admin** | Stores one catalogue's login, sealed |
| DELETE | `/api/settings/catalogue-sources/{source}/credential` | **admin** | Drops it. Succeeds whether or not one was stored |
| GET | `/api/stats` | user | Totals, per-member, per-tag, per-month, pages read |
| GET | `/api/users` | user | The member list |
| GET | `/api/users/test-accounts` | **admin** | The accounts an admin may switch into |
| POST | `/api/users/test-accounts` | **admin** | 201, and takes an optional address. **400** if the name is taken, **422** under the 8 character floor or if the address is not one |
| GET | `/api/users/me/appearance` | user | The caller's own palette, mode and wallpaper |
| PUT | `/api/users/me/appearance` | user | Replaces all three |
| GET | `/api/users/me/email` | user | The caller's own address, whether it is theirs to change, and whether the account came from a directory |
| PUT | `/api/users/me/email` | user | Sets or clears it. **409** where the directory owns it, **422** if it is not an address |
| GET | `/api/users/emails` | **admin** | Every member's address |
| PUT | `/api/users/{user_id}/email` | **admin** | Same body and the same two refusals, for anybody. **404** for no such member |

**`editable` and `from_directory` are two flags because there are three cases.** A local
account is neither owned nor from a directory; a directory account whose directory carries
an address attribute is read only; and a directory account whose directory carries **none**
is editable, empty, and belonged to somebody nobody ever asked for an address. The third is
the only case where a screen has something to explain, and `editable` alone reads the same
on it as on the first.

`/api/settings/features` is public for the same reason the login image is: the login page
is localised, so the default language has to be known before a token exists. It carries no
secrets and nothing about the catalogue. Since the public catalogue it also carries
`public_catalogue_published`, which is what tells a browser holding no token whether there
is a catalogue to offer. It is the **server's conjunction** of library mode and the publish
switch, never either row, so a client cannot get the nesting rule wrong. `library_mode` is
on it too, as the raw row rather than a conjunction, because the server gates every MARC
route on that row and a client with no admin session still has to decide whether to offer a
MARC control the server would answer 403 to.

**Every field on this model has a reader in the client, and one with none is refused**,
which is why the raw `google_books_enabled` toggle is not here and `google_books_ready`,
that toggle conjoined with a stored key, is. Each field says at its own site in
`backend/schemas/settings.py` what it discloses to a caller holding nothing.

#### The provider list

`GET /api/settings` carries `catalogue_sources`: the **whole** roster, in the order this
library asks it, one entry per catalogue. A switched off source is still listed, because
the screen has to be able to offer it back; leaving it out would make "off" and "not in
this build" the same thing on screen.

Only `source` and `enabled` are the library's to set. The rest are computed on the server
so a browser cannot get the rule wrong: `answers_lookup` and `answers_search` say which
questions this catalogue can answer at all (the BnF and the Library of Congress answer
title search only), `asked_first` says whether it is in the leading pair asked together on
every ISBN lookup, `serves_groups` names the registration groups this catalogue's remit
covers and is empty for one with no remit to state, and `needs_a_key` with `ready` say
whether it can answer at all in this deployment.

`serves_groups` is the third thing a row can be, beside on and off: asked, at the position
it holds, for some books and not others. Without it a national catalogue reads as switched
on and answers nothing on nine scans in ten.

**It is the remit a catalogue declares, not the filter that was applied to it**, and the
difference shows on one row. Phase one is never filtered, but a catalogue promoted into
phase one still reports its remit here: a list of just the Austrian and Greek national
libraries returns both with `asked_first` true and `serves_groups` populated, and both are
then asked about every ISBN. `asked_first` is the field that answers "is this filtered",
so anything drawing this reads that one first.

**What the order decides, and what it does not.** It is the order sources are **asked**.
It is not the order they are **believed** when two disagree about one field, which stays
in the backend: no single order reproduces both of today's behaviours, so one list driving
both would silently move something nobody touched. `backend/sources.py` carries the
argument in full.

**Off means not asked**, on every path in the catalogue chain that reaches a source for a
record. It is not a claim about every request the application makes: the cover store still
asks Open Library and the DNB for an image, and the author authority still asks three more
hosts. `backend/sources.py` states that boundary.

With every capable source switched off, **all four routes that reach a catalogue answer
409** naming the setting rather than 404 or an empty page: `GET /api/books/lookup`,
`GET /api/books/search`, `GET /api/books/{id}/enrich/candidates` and
`POST /api/books/{id}/enrich`. A 404 there would be a claim about the book made by an app
that asked nobody, and an empty result page reads the same way. Enrichment refuses up
front rather than per half, so one request cannot answer 409 for its ISBN half and fail
for its search half.

**`GET /api/books/search` names the title search in its message.** The other three name
the ISBN lookup, which is what the shared sentence has always said.

`PUT /api/settings` takes `catalogue_sources` as a list of `{source, enabled}`. It is
**merged against what is stored, not taken whole**: a payload naming one source says
nothing about the others, and completing it from the defaults would read a request to
disable one catalogue as an instruction to switch six on. A name this build does not know
is refused with 422, and the list is bounded at the size of the roster.

`PUT /api/settings` accepts `library_mode`, `public_catalogue_enabled`,
`public_catalogue_indexing_enabled`, `sru_server_enabled` and `oai_provider_enabled`, and **refuses no combination
of them**: an admin may
store a publish row while library mode is off, and the catalogue stays unpublished because
the routes ask `public_catalogue_is_published` rather than reading a row. Refusing the
write instead would make the order two toggles are saved in matter, and would lose an
admin's stated intent the moment they turned library mode off to look at something.

**One pair is refused**: `oai_provider_enabled` true with `oai_admin_email`, the repository
contact address OAI-PMH's `Identify` serves, empty. A write naming either field that would
leave the switch on with no address is 409 and writes nothing, whichever of the two it
changes. `oai_admin_email` is one address or an empty string, 422 otherwise.

`GET /api/settings` never returns the Google Books API key, only a masked preview plus
`has_google_books_api_key`. A masked string is not a truth value, so the UI keys off the
boolean. On `PUT`, every field is optional and **absent means "leave alone"**: a form that
always submitted every field would blank the key whenever an admin toggled something else,
since the browser never received the real value to send back. An **empty string clears the
key**, deliberately and distinctly from omitting it.

### A catalogue login, and the key that seals it

A catalogue login is not one of this deployment's own secrets: it is an account at somebody
else's library, held here on its behalf. So it is not a settings field. It lives in its own
table as a sealed envelope, and `GET /api/settings` reports three things about each roster
row and none of the login itself: `credential_provenance`, a masked
`credential_username_preview`, and `credential_unreadable`.

**`credential_provenance` says which of four levels supplies the login**, because there are
four and they are ordered: `env` for a variable the deployment pinned, `stored` for one an
admin entered, `shipped` for one the catalogue publishes about itself and this build carries,
`none` for a source that has none. The order is the whole of what makes shipping one safe: an
institution with its own arrangement with a library enters it and that is what gets sent, and
removing it falls back to the shipped pair rather than to nothing. It is one field rather than
a flag per level, because a set of booleans is not ordered and two of them can disagree about
which login the next request will carry. Reporting where a credential comes from is not
reporting the credential.

**`credential_unreadable` is a second axis and not a fifth provenance**, because a level can
be in force and broken: a pinned variable set to nonsense is still what the deployment says,
so the edit stays refused and no lower level takes over. A shipped login is never unreadable,
being a constant in the build rather than something sealed.

**A login can be held and unopenable**, and a screen that could only say "one is stored"
would leave a member's search to discover the difference.
The envelope records which key generation wrote it, which is what turns a silent failure into
a sentence somebody can act on.

**It says that it cannot be read and not why**, because the remedy is not the row's. A
rotated key, an absent key, a locked keychain and a pinned variable set to something that is
not a credential all present here as one unreadable login, and for those the fix is on the key
and recovers every login at once. A login sealed before the origin was bound is a fifth
cause: it is refused at every address, with the key intact and the remedy on the row. `GET /api/settings/credential-key` carries the
diagnosis: `configured`, `location` as a token, `problem`, and `unreadable_sources`.

**`unreadable_sources` names them rather than counting them, and is read off the credentials
table rather than the roster.** Those two go together: the table carries no foreign key on
purpose, so a restored archive can hold a login for a catalogue this build dropped. Counting
the roster made `POST /api/settings/credential-key` refuse over a login the settings screen
showed nothing to remove.

**The generation tag itself is deliberately not served.** It is derived from the key, and a
boolean tells an admin everything they can act on without publishing key-derived material to
every admin session.

**`POST /api/settings/credential-key` is the one response body in this API that carries a
secret.** It returns the 24 word recovery phrase, and it refuses with **409** when a key
already exists, so no call renders a key that is already in being: shown once is a property
of the server rather than a promise the client makes. It **also** refuses when sealed logins
exist and no key does, which is a restore onto a new machine: ciphertext is proof a key
existed, so the answer there is the phrase rather than a second key.

`PUT` on the same path takes a phrase back in, absorbing capitals and stray whitespace, and
answers **400** on one that fails its checksum rather than storing a key that would open
nothing. 400 rather than 409 because a mistyped phrase is a bad request while a key the
deployment pinned elsewhere is a conflict with the deployment, and one status for both told
a client nothing it could act on differently. **The refusal names a word position or a
count and never the phrase**, so nothing is echoed back.

`DELETE` discards the key. It is the way back from closing the tab without writing the words
down, and it strands whatever the key was opening, which the response names rather than
hides. **409** when the environment pins the key, since a process cannot unset a variable for
its own next start, and **409** when a key is held somewhere this app cannot write, which a
read-only secret mount is: answering 200 there reported a key as discarded while it stayed in
force.

An unknown source is **404** on the write. The delete reaches a stored row whose catalogue is
no longer in the roster, because `catalogue_credentials` carries no foreign key on purpose
and an orphan nothing can remove would need a database edit; deleting sends nothing anywhere,
so the roster check buys nothing there.

A source whose credential is not a login is **409** on the write, naming that it takes none:
one that answers without a credential, and Google Books, whose key is a setting. A login is
resolved for a request only where the source's credential is one, so a login stored for any
other would be sealed and read by nothing. The delete still reaches such a row, which an
archive written before this refusal can carry.

A source whose login the deployment pinned through `CATALOGUE_CREDENTIAL_<SOURCE>` is **409**
on the write, naming the variable, the same rule every other pinned setting follows. **On the
delete it is 409 only when nothing is stored**, and that distinction is load bearing rather
than a nicety: a stored login for a pinned source is still sealed ciphertext, so it blocks
`POST /api/settings/credential-key` by name, and refusing to delete it would make a dead end
whose only exit is unsetting the variable and restarting. Deleting a sealed row does not touch the
pinned value: the environment still supplies the credential and the next request still
carries it.

**Deleting a stored login for a source this build ships one for falls back to the shipped
pair rather than to nothing**, and the response says so: the row's `credential_provenance`
comes back `shipped`. It is the same rule as the pinned case one level up, which is why the
delete is honest about it rather than reporting a source with no login at all.

The login image GET is public because the login page renders before anyone is signed in.
`/api/users` is readable by every member because the book detail page needs it for the
"Loan to…" picker; it exposes usernames and the admin flag, never password hashes.

Appearance is **not** a field on `UserOut`, which is served inside every book payload and
the member list: a field there would show every member what every other member's library
looks like. It has its own pair of endpoints instead, and they take no member id, so the
only appearance reachable is the caller's own. All three fields are nullable, null meaning
"has not chosen"; the `PUT` replaces the whole record, so an omitted field is a cleared one.
Which palettes and wallpapers exist is the frontend's business and the server does not hold
the list, but it does bound the shape: `^[a-z0-9-]{1,30}$`, and `mode` is one of three. A
client that does not have a stored palette shows its default instead, and overwrites the
stored value with that default the next time the member changes anything, because the write
is a whole record.

An address is the same case as appearance and is handled the same way: **not** a field on
`UserOut`, so no book payload and no member list carries one. It is served by the four
routes above and nowhere else, and
`tests/test_house_rules.py::TestAnAddressIsServedOnlyWhereItIsNamed` fails if **any** other
model this app builds puts an address in front of a caller, whether by naming one on the
wire or by carrying a model that does. Two models are exempt, so the third fails, and one
added to `UserOut` fails at once.

Who may write it is two rules. A member writes their own; an admin writes anybody's. Both
are **409** where the deployment's directory owns the address, which is the case when
`LDAP_EMAIL_ATTRIBUTE` or `PROXY_EMAIL_HEADER` names where one comes from: there the next
sign in overwrites whatever was typed, so the write is refused rather than reverted later.
409 and not 403, because nothing about the caller's rights is wrong and there is no
permission an admin could grant themselves. `editable` on the response carries the same
answer per member, so the client can draw the field read only instead of offering an edit
that will be refused.

The body is `{"email": ...}`; `null` and an empty string both clear it, and anything else
must pass the address rule the household recipient list already passes, which is a **422**
if it does not. That rule rejects whitespace, newlines, commas and semicolons, the
characters that turn one header into two.

Nothing sends to these addresses yet. The mail sender still posts one digest to
`overdue_mail_to`, so filling the field in changes no behaviour: see the Loans section.

`/api/users/test-accounts` is a local account with a password an admin sets, for seeing the
library the way an ordinary member sees it. It works in **every** auth mode, which is the
point: `POST /auth/register` is 403 under `ldap` and `proxy`. The body is `UserCreate`, so
registration's password policy applies unchanged, and the account is never an admin.

The GET returns only test accounts, so the client cannot offer a directory member as a
switch target. That is presentation: `POST /auth/switch` refuses one regardless. Test
accounts do appear in `/api/users` like any other account, because the loan picker is a
list of everybody who could hold a book.

`PUT /api/settings` also carries the reminder fields, for all four channels; the in app
one is a single switch, since it has no destination and no credential.
`overdue_webhook_url` and `telegram_chat_id` are returned **in full**, unlike the Google
Books key: a destination nobody can read back is a destination nobody can proofread, and an
admin who can read it is an admin who can change it. A URL whose scheme is not `http` or
`https` is a **422**, checked again in `notifications.py` before any send because a restore
writes the settings table through Core. `overdue_webhook_secret`, `mail_password` and
`telegram_bot_token` follow the API key exactly: masked on the way out, absent means "leave
alone", an empty string clears. `overdue_reminder_days` is 1 to 365; zero would mean
resending the same list on every tick.

**Ten of these settings may be pinned by the deployment**, through `GOOGLE_BOOKS_API_KEY`,
the seven standard `MAIL_*` variables, `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`. A
catalogue login is pinned the same way and is counted separately, because it is keyed by a
catalogue row rather than by a settings key. Where
one is set it **wins over the stored value**, `GET /api/settings` reports the value in
force rather than the row, and `PUT` answers **409** naming the variable rather than
storing something nothing will read. `mail_from_env` lists which of the mail settings that
applies to, so a client can disable a field instead of offering an edit that can only fail.
Reporting where a value comes from is not reporting the value: a pinned secret is still
masked. The eighth standard mail name, `MAIL_DEBUG`, is deliberately **not** honoured,
because smtplib's debug output writes the AUTH exchange to stderr.

`StatsOut.pages_by_month` is the pages the requesting member read, by month, computed from
the positive deltas between their consecutive page-unit entries per book. **Page-tracked
books only**, which the heading on the stats page says as well: an audiobook records a percentage, and converting that into a page count
would produce a number that adds up with the others while meaning something else. The
first entry on a book counts in full; a backwards step counts nothing, which covers both a
re-read and a corrected typo and refuses to let the second inflate the figure.

Every `/api/stats` aggregation applies the privacy predicate independently.

### The public catalogue

**The only endpoints in this API that answer without a session.** Off by default: both
`library_mode` and `public_catalogue_enabled` have to be on, and the conjunction is
evaluated on the server, so a publish row left on while library mode is off serves nothing.

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/api/public/books` | **public** | Search the published catalogue, by text, tag, format, series and `language` (repeated, any of the codes), and `copy_in=true` for the titles with an owned copy in now. **404** when nothing is published, and for `copy_in` while the availability switch is off |
| GET | `/api/public/books/{book_id}` | **public** | One record. **404** for a book that is private, trashed or absent |
| GET | `/api/public/books/{book_id}/availability` | **public** | `on_shelf`, `on_loan` or `not_for_loan` for the title (`not_for_loan` when every such copy is on a reserved shelf), any copy the library owns and has in counting as on the shelf, an ebook or an audiobook file as much as a printed copy: the copies the catalogue in the building counts. **404** while its own switch is off, and for every reason the record route gives one |
| POST | `/api/public/visits` | **public** | Counts one virtual visit (HRS7) and answers 204 with no body. Counts nothing when `Sec-Fetch-Site` is present and not `same-origin`, so another site's page cannot post it. Behind the same switches and rate limit. **A script can still raise the figure** within that limit: it is a count of page loads, not of people |
| GET | `/api/public/new` | **public** | "New on the shelf": the latest 24 titles the catalogue shows, newest id first, one row per title as the listing has. No date: ordered by the published id, which is the insert order, never by `added_at`. **404** while its own switch is off (on by default), as for the catalogue unpublished |
| GET | `/api/public/news` | **public** | Library news, newest first, at most ten: `PublicNewsItemOut` with `id`, `title`, `body` and `published_at`. Every item an admin wrote, whether or not it shows on the Lectern too. Behind the publish gate and no switch of its own |
| GET | `/api/public/numbers` | **public** | "The library in numbers": the ended years with a yearly return, newest first, from the first year the tallies counted or an admin typed a figure. **404** while its own switch is off, as for the catalogue unpublished |
| GET | `/api/public/numbers/{year}` | **public** | One ended year's ISO 2789 core lines as its return files them: key, value, whether the value covers the whole year, and `fewer_than`, set where active users are fewer than five and sent then in place of the count. No title, patron or money line. **404** for the year in progress, a year before anything counted, and while the switch is off |
| GET | `/sru` | **public** | The SRU base URL. Same switches plus its own, same rate limit. Not in the OpenAPI schema |
| GET | `/oai` | **public** | The OAI-PMH base URL. Same switches plus its own, same rate limit. Not in the OpenAPI schema |
| GET | `/robots.txt` | **public** | Generated from the switches. Not in the OpenAPI schema |

**The searches, records, availability answers and protocol requests above are counted** for the
library statistics: a number per day and month, never the address or the member. A
search that found nothing keeps its term only under the rule in `docs/data-model.md`
(`search_terms`). A count that fails is dropped; it never fails the answer.

**`HEAD` answers 404 where `GET` answers 200**, on these routes and on every other GET
endpoint in this API. FastAPI's `APIRoute` does not add `HEAD` the way Starlette's `Route`
does, so a HEAD request only partially matches and falls through to the JSON 404 fallback.
It is not fixed here because `custom_operation_id` drops the path from the operation id, so
declaring `methods=["GET", "HEAD"]` gives the HEAD operation the same id as its GET and
`assert_unique_operation_ids()` refuses to start the app. That is a boot failure rather
than client noise, and it is why this is a separate change. In practice crawlers issue GET,
and `robots.txt` is itself a GET, so what meets the 404 is `curl -I` and a monitor.

**Everything about these is 404 rather than 403**, which is the house rule applied where it
matters most. A 403 on the listing would confirm that this deployment holds a catalogue it
is withholding; a 403 on an item would confirm the id exists, and a stranger counting
through ids would learn how many private books a library holds.

**The listing is a row per title**, not per copy: a title the library holds several of is one
row, and `total` counts titles, as the catalogue in the building does. **The payload is
`LibraryBookOut`, not `BookOut`**: `PublicBookOut` plus the title's shelf locations. `PublicBookOut` is a separate model rather than an exclusion list, because an
exclusion list publishes every field somebody forgets to add to it. It carries the
bibliographic record, the format, the tags and the classifications, and nothing about a
member, the household or the transaction. Ownership, lending willingness, reading status,
member names, notes, purchase details, the collection and the copy count are all absent.
**`locations` is present in library mode**: each place a public copy of the title the library
holds stands, once, sorted, the places the catalogue in the building names; a copy withdrawn,
not owned, never checked or private adds none. **In a household it is absent**, not an empty list, because there the column holds room names; the catalogue is only served
in library mode, so a household reaches none of these routes anyway. A locally uploaded `cover_url` is dropped and only an
https URL from a metadata source survives, because `/covers/<id>` is served behind
`book_for_read` and a public reader cannot fetch it.

The query parameters are a subset of `GET /api/books`: `q`, `tags`, `format`, `series`,
`sort` and the paging pair. `status`, `unrated`, `discuss`, `ownership` and `lending` are
absent by construction, the first three because there is no viewer to read them against
and the last two because a filter over a column nobody can see is a way to read that
column one query at a time. **`collection_id` is absent too**: the ids are consecutive, so
the filter is enumerable, and what it enumerates is the household's own grouping of its
shelves, which the payload withholds.

`sort` is a **subset** of the signed in listing's, so `sort=newest` is a **422**: it orders
by `added_at`, a withheld column, and an ordering returns the whole ordering of its column
in one request. `tags` is bounded at 400 characters and 32 ids: a longer string is a 422
from the parameter's own bound and more than 32 ids is a 400, and neither is a truncation.

**`id` is published and discloses more than an identifier.** It is the insert order, so the
catalogue comes back in acquisition order with no `sort` at all, and `max(id)` against the
number of rows returned gives the count of rows that were withheld. It stays published
because it is the URL a record is read at; see [security.md](security.md).

Rate limited at **120 a minute, keyed on the source address**, which is the weakest key in
`ratelimit.py` and the only one available: there is no username, and `X-Forwarded-For` is
not trusted. See [security.md](security.md).

Unless indexing is separately allowed, every response carries `X-Robots-Tag: noindex,
nofollow` and `/robots.txt` disallows everything.

### Library news

An admin writes the news the public catalogue shows (ticket 884). Each item shows on the
Lectern too only where `on_lectern` is true, which is off by default. Admin only, and **404**
outside library mode.

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/api/news` | admin | `NewsItemOut[]`, every item newest first, those past what readers are shown included |
| POST | `/api/news` | admin | `NewsItemIn`: `title` (one line, up to 120 characters), `body` (up to 2000) and `on_lectern`. **201** |
| PUT | `/api/news/{news_id}` | admin | The item whole. It keeps its place, since `published_at` is not changed. **404** for no item |
| DELETE | `/api/news/{news_id}` | admin | **204**; gone from both screens. **404** for no item |

### The catalogue in the building

The public catalogue as a reader standing in the library sees it, with where to find each
title and how many copies are in. **Library mode is the gate**, not the publish switch, so a
library that keeps its catalogue off the internet still has it on the station at the counter
and on the Lectern, the catalogue terminal for visitors.

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/api/visit/books` | member, joined station or joined Lectern | A row per title, as the public listing has. The public listing's filters, sorts and paging, and `copy_in=true` for the titles with an owned copy in now. **404** outside library mode |
| GET | `/api/visit/books/{book_id}` | member, joined station or joined Lectern | One record. **404** for a book that is private, trashed or absent, whoever asks |
| GET | `/api/visit/pass` | joined Lectern | `LecternPassOut`: the Lectern's `label` and `ends_at`, when its pass ends. **401** to a station or a member's session, which hold no pass |
| GET | `/api/visit/news` | member or joined Lectern | `PublicNewsItemOut[]`: the library news an admin marked for the Lectern, newest first, at most ten (ticket 884) |

The rows are the public catalogue's for every caller, a member's own session included, so a
member's private Book is absent here even to that member. The payload is `VisitBookOut`:
`PublicBookOut` and three fields for the title, counted over its public copies the library
owns, in any format (not withdrawn, not a wishlist row or an unchecked import), the same copies
public availability reads:
`copies`, `copies_in`, the ones nobody has out now, and `locations`, each place those copies
stand once. Never a due date or a borrower. A station's token is accepted on both catalogue
routes. Every route counts 120 requests a minute per Lectern, station or member, never per
address, because a building's terminals share one.

**A Lectern joins as a kind of station.** An admin asks `POST /api/stations` for a code with
`{"kind": "visitor", "label": ...}` and no `user_id` (a station names its member and a Lectern
names nobody, and either mismatch is a 422); outside library mode that is **409**. The device
redeems the secret at `POST /api/visitor-devices/redeem` with `{secret}` and is answered
`LecternTokenOut`: `access_token`, `token_type`, `label` and `ends_at`, and no account. Its pass
lasts 90 days. The door refuses plain HTTP and proxy authentication with **409**, as the
station's does, shares its limit, and answers a station's code **403**, as the station's door
answers a Lectern's. The token reaches `/api/visit` and nothing else; every other route answers
it as it answers no token. The admin's `GET /api/stations` lists Lecterns beside stations, with
`kind`, `member` null and `pass_ends_at`, and `DELETE /api/stations/{id}` ends one at once, as
do a restore and its pass lapsing.

### SRU

`/sru` is the same catalogue over the protocol other library systems speak: CQL in a query
string, MARCXML out. It runs the **same** gate as the JSON catalogue above, which means the
same two switches, the same 404 rather than 403, and the same 120 a minute counter shared
with it rather than a second budget of its own. Then it needs its own switch,
`sru_server_enabled`, which is off by default; off, `/sru` answers the same 404 as an
unpublished catalogue. The revision adding it writes it on where the catalogue was already
published, so an upgraded deployment keeps answering.

It is **not** in the OpenAPI schema, for the reason `/robots.txt` is not: it is a document
another institution's software fetches, not an operation this application's own client
calls.

| Parameter | Taken | Notes |
|---|---|---|
| `operation` | `explain`, `searchRetrieve` | Absent means `searchRetrieve` when `query` came with it and `explain` otherwise, which is SRU 2.0's rule. `scan` is diagnostic 4 |
| `version` | `1.1`, `1.2` | Nominally mandatory and defaulted anyway, because clients omit it. `2.0` is diagnostic 5 |
| `query` | CQL | Mandatory for a search |
| `startRecord` | 1 and up | Past the end of a non-empty result set is diagnostic 61 |
| `maximumRecords` | 0 and up | **Clamped**, never refused. The cap is advertised in `explain` |
| `recordSchema` | `marcxml` or its URI | Anything else is diagnostic 66 |
| `recordPacking` | `xml` | `string` is diagnostic 71 |

Anything else is refused, `x-` prefixed extensions excepted, and **which refusal depends on
whether the specification defines the parameter**. `sortKeys` is diagnostic 80, `stylesheet`
is 110, `resultSetTTL` is 50 and `recordXPath` is 72, each the number for declining that
feature; a parameter nobody defines is diagnostic 8, which means there is no such
parameter. Telling a client that `sortKeys` does not exist would send it looking for a typo.
That set was checked against SRU 1.2's own searchRetrieve parameter table rather than
assembled from memory.

**Sorting is refused in both spellings**, because SRU 1.2 moved it out of the parameters
and into CQL: `sortby dc.date` at the end of a query is diagnostic 80, the same answer the
retired `sortKeys` parameter gets. Without that arm the client using the current spelling
was told its CQL was malformed while the one using the retired spelling got a straight
answer.

`stylesheet` is a refusal rather than a gap: honouring it would put a client supplied URL
into a processing instruction at the top of the response.

**Every refusal is an HTTP 200 carrying an SRU diagnostic**, which is what the protocol
says and what a client can read. The two exceptions are the gate's, not the protocol's: an
unpublished catalogue is 404 and a caller over the rate is 429.

`operation=explain` reports the indexes that are actually implemented, because the document
is generated from the same table the query compiler reads. Today that is `cql.serverChoice`
and `bib.anywhere`, `dc.title`, `dc.creator`, `dc.publisher`, `dc.identifier`,
`dc.language`, `dc.description`, `dc.subject`, `dc.date`, `bath.isbn` and `rec.id`.
`dc.subject` searches the library's own tags; classification headings are not indexed.

CQL is bounded five ways on the parse, because it is an outside input on an endpoint
anybody can reach: query length, nesting depth, search clauses, words in a term and masking
characters in a term. Each is refused with the diagnostic the specification has for it.
Masking (`*` and `?`) is supported and anchoring (`^`) is not.

There is a sixth bound on what the query costs to **run**, which is a different question:
comparing a term against an index is charged against a budget of **64 units** and a query
that would spend more is refused. One comparison costs **1 unit** through most indexes and
**8** through `dc.description`, which measured an order of magnitude dearer than the rest.
`dc.subject` costs 8 plus one unit for each tag per book above one, averaged over the public
catalogue, because it compares every tag of every book: 17 where books carry ten tags on
average. `cql.serverChoice` and `bib.anywhere` compare title, author and ISBN at 1 each and the
contents note at 8, so one comparison through either costs **11** and a query holds at most
five terms through them, the count `explain` states. A term is one comparison, counted as the
next paragraph says: a phrase under `=` is one, however many words it holds.

**`=` compares a term once; `any` and `all` compare once per word.** So
`dc.description all "a study of the keepers of chartreuse windmills"` is eight words,
therefore eight comparisons at 8, and spends the whole budget; the same phrase under `=` is
one comparison and spends 8.

The diagnostic names the index and what one comparison through it costs, in that same unit,
so a refusal says what to send instead: `dc.description: 8 a comparison, 64 a query`. See [security.md](security.md) for the measurements
and the corpus they were taken on.

An integer larger than the catalogue's storage can hold is refused too, on `rec.id`,
`dc.date` and `startRecord`. It was a 500 until it was not.

**CQL booleans are left associative and all have equal precedence**, which is not SQL's
rule: `a or b and c` is `(a or b) and c`. Parentheses are how a client says otherwise.

The records are `marc.py`'s, so they carry exactly the fields the MARC export does, which
is a subset of what `PublicBookOut` publishes. See [security.md](security.md).

### OAI-PMH

`/oai` is the same catalogue for harvesting: OAI-PMH 2.0, GET only. It runs the **same** gate
as `/sru` and then its own switch, `oai_provider_enabled`, off by default everywhere; off, it
answers the same 404 as an unpublished catalogue. Not in the OpenAPI schema, for `/sru`'s reason.

| Verb | Arguments | Answers |
|---|---|---|
| `Identify` | none | `deletedRecord` is `persistent`, granularity `YYYY-MM-DD`, `adminEmail` the stored contact address |
| `ListMetadataFormats` | `identifier` optional | `oai_dc` and `marc21` |
| `ListSets` | `resumptionToken` optional | always `noSetHierarchy` |
| `GetRecord` | `identifier`, `metadataPrefix` | one record, or a deleted header |
| `ListIdentifiers`, `ListRecords` | `metadataPrefix`, then `from`, `until`, `set` optional; or `resumptionToken` alone | 50 records a page, in id order |

**Identifiers** are `oai:<host>:<book id>`, the host being the one the request named
(`/sru`'s rule). **Datestamps are days**, and move on every write that changes the published
record, a tag, a classification or a link included, and on nothing else. **`from` and `until`
are both inclusive** and are days; a value with a time is `badArgument`, as the protocol says
of a granularity finer than the repository's. A record leaving the catalogue answers as a
deleted header from then on, once the provider has answered its first request.

**A resumption token is opaque and carries nothing a fresh request could not ask for**: the
format, the window in whole days and the last id served. Anything else, an old token after an upgrade
included, is `badResumptionToken`; start the harvest again.

Every refusal is an HTTP 200 carrying an OAI-PMH `<error>`. `badVerb` and `badArgument` echo
no argument back. See [security.md](security.md#oai-pmh).

### KOReader progress sync

KOReader's progress sync plugin talks to this library at `/kosync`, which the member types
into the device as a custom sync server. The protocol is KOReader's own, so it is answered
the way the reference `koreader-sync-server` answers it, status and body, and it is **not**
in the OpenAPI schema. It has no session: a device sends `x-auth-user`, the member's
username, and `x-auth-key`, the lower case MD5 of a sync password minted below, on every
call. A deployment behind a sign in proxy has to let `/kosync/` through unauthenticated,
and nothing else.

| Method | Path | Answer |
|---|---|---|
| POST | `/kosync/users/create` | **402**, code 2005: registration is off |
| GET | `/kosync/users/auth` | 200 `{"authorized": "OK"}` |
| PUT | `/kosync/syncs/progress` | 200 `{"document", "timestamp"}` |
| GET | `/kosync/syncs/progress/{document}` | 200 with the last push, or **200 `{}`** for a document never pushed |
| GET | `/kosync/healthcheck` | 200 `{"state": "OK"}` |
| any | any other path under `/kosync/` | 404 in the same envelope, never the app's page |

A refusal is `{"message", "code"}`, the reference's envelope. **401, code 2001, is the only
answer to a missing member, a wrong key or a member with no sync password**, and the three
are not told apart. Every other refusal makes a device queue the push and send it again
once, at its next connection, so they are kept to what the reference refuses: a missing or colon carrying
`document` is 403 code 2004, a `document` outside `[A-Za-z0-9_]` or past 64 characters is
403 code 2007 (a pull could not name it), a missing `progress` or `device` or a
`percentage` that is not a number is 403 code 2003, and a body that is not a JSON object
is 400.

A pull returns `document`, `progress` byte for byte, `percentage` as the float pushed,
`device`, `device_id` when one was pushed, and `timestamp`, epoch seconds by this server's
clock. The last push wins. `metadata`, when the member turns it on in KOReader, is kept for
the inbox and is never required.

**What a push does to the reading record**, once the document is linked to a Book the
member can see: a `percent` row in the reading log when the whole percent moved since the
member's latest row for that Book, at most one a day, promoting an unstarted Book to
`reading` (a push at 0 percent writes nothing); and a push that crosses into 100 percent
from below, or a first push or a link at 100 percent, marks the Book `read`, so a member who sets the status back is not overruled
by the device resting on its last page. The fingerprint links a document only when its
first push arrives, so an unlinked document stays unlinked. A document is linked by the
partial MD5 on a file reference when exactly one visible Book carries it; otherwise it
waits in the member's inbox until they link it from the book's page.

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/api/kosync/account` | member | `username`, `has_password`, `password_set_at`. Never the password |
| POST | `/api/kosync/account/password` | member | 201 `{username, password}`, shown this once. Replaces any earlier one |
| DELETE | `/api/kosync/account/password` | member | 204. Every device is refused from its next call |
| DELETE | `/api/kosync/members/{id}/password` | admin | 204. Ends that member's sessions and revokes their sync password: under proxy or directory auth, removing somebody from the directory signs out neither their devices nor a token already issued |
| GET | `/api/kosync/inbox` | member | The caller's documents no Book is linked to, newest push first, at most 100 |
| GET | `/api/kosync/books/{id}/documents` | read | The caller's documents linked to this Book |
| PUT | `/api/kosync/books/{id}/documents/{document}` | read | Link one, and apply where it is now. 404 for a document the caller never pushed |
| DELETE | `/api/kosync/books/{id}/documents/{document}` | read | 204, back to the inbox. The log rows it wrote stay |

### The reader apps' OPDS feed

In library mode a member's reader app (Thorium or another OPDS 2.0 reader; KOReader from
2026.07 reads it and downloads loans, but does not borrow) adds `/opds` as a catalogue. It is **not** in the OpenAPI schema and has no session: an app sends
`Authorization: Basic` with the member's username and their **sync password** (minted under
*KOReader progress sync* above) on every request. The account's own password and a session
token do not sign in, so revoking the sync password signs every app out too. A household
answers 404 everywhere here. A deployment behind a sign in proxy has to let `/opds` and
`/opds/` through unauthenticated, as it does `/kosync/`.

A refused sign in is **401** with `WWW-Authenticate: Basic` and an Authentication for OPDS 1.0
document (`application/opds-authentication+json`) as its body. Every link in a document is a
path, resolved against the feed's own address.

| Method | Path | Answer |
|---|---|---|
| GET | `/opds/auth` | The Authentication for OPDS document, without a credential |
| GET | `/opds` | The start: a navigation feed to the two below |
| GET | `/opds/loans` | The member's active file loans, newest first, at most 50, each with an acquisition link to its file. Its `availability` is `ready` while the link gives a download and `unavailable` once it does not, `since` and `until` being the loan's start and end. A file linked to LCP content carries a second acquisition link, to its licence (`application/vnd.readium.lcp.license.v1.0+json`), `ready` until the loan ends, wherever LCP is configured and the member has set a passphrase. A borrow link then names both in its `indirectAcquisition` |
| GET | `/opds/lendable?page=` | 50 a page, by title, of the files the member may borrow: a rights basis, not withdrawn, not on a restricted shelf. Each carries a borrow link with `availability` `available` or `unavailable`, and `copies` where the basis limits them. A file the member holds carries its acquisition link instead |
| GET, POST | `/opds/books/{id}/borrow` | **201** with the publication and its acquisition link (`application/opds-publication+json`). A GET borrows too, as an app follows the link with one. **404** for a Book the member cannot see, and for a request whose `Sec-Fetch-Site` is neither `same-origin` nor `none`; **409** with the codes `POST /api/digital-loans/books/{book_id}` answers. No mail is sent |
| GET | `/opds/download/{token}` | The marked file, counted as one of the loan's three downloads, answered as `GET /api/digital-loans/download/{token}` answers. **404** for another member's link |
| GET | `/opds/loans/{loan_id}/licence` | Experimental. The loan's Readium LCP licence, answered as `GET /api/lcp/loans/{loan_id}/licence` answers. **404** for another member's loan, a file with no LCP link, and while LCP is not configured; an app that has not signed in is asked to first |
| GET, POST | any other path under `/opds/` | 404, never the app's page |

### Readwise highlights

A member's own Readwise access token, and the pull it allows. Pull only: the token, the
time of the last pull, and the page cursor and book ids Readwise itself gave go to
`readwise.io`; nothing of the library does. A pull stopped part way through the export resumes from its
page cursor on the next; one stopped while asking for books by id asks for them again. A pull
reads `readwise.io/api/v2/export/` from where the last complete one left off, with
deletions, and runs once a day by itself (`ENABLE_READWISE_TICKER`) as well as on request.
Highlights arrive private, with `source` `readwise` and Readwise's highlight id as the
source key; a deletion at Readwise removes the row, a highlight the member deleted here is
left out and counted in `skipped`, and a row moved to another Book is private again. A Readwise book is put on a Book the member can see by an ASIN on exactly one,
else by exactly one with the same title and first author; any other waits, listed on the
account, and is asked for again once a Book matches.

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/api/readwise/account` | member | `has_token`, `token_set_at`, `last_run_at`, `last_outcome`, `waiting_count` and the first 100 `waiting` books. Never the token |
| PUT | `/api/readwise/token` | member | Checked with Readwise, then sealed. **400** `token_refused`, **502** `unavailable`, **409** `no_key` without an encryption key. Replacing one starts the pull over. Import rate limit, checked first |
| DELETE | `/api/readwise/token` | member | 204. Removes the token and the pull's state; the highlights stay |
| POST | `/api/readwise/sync` | member | Pull now. 200 with `outcome` and the counts whatever Readwise answered; **409** `no_token`, **409** `sync_running`. Import rate limit |

## System

| Method | Path | Access | Notes |
|---|---|---|---|
| GET | `/api/healthz` | public | `{"status": "ok"}`, or **503** when the database or the data volume does not answer |

The Kubernetes probes point here rather than at `/`, which the SPA mount answers from disk:
a pod whose data volume never mounted stayed Ready and kept taking traffic. Unauthenticated
because a probe holds no token, and the only thing disclosed is that the service is up.

It runs two checks, and the second is there because the first is not enough. `SELECT 1` on an
already-open SQLite handle is served from the page cache and issues no RPC, so during a total
NFS outage on 2026-08-22 this endpoint answered 200 continuously and the pod stayed 1/1 Ready
for 39 hours. A `stat` of the data directory is a namespace operation and has to cross the
wire.

### What a deployer has to set

The stat carries its own timeout, `main.STORAGE_TIMEOUT_SECONDS`, currently **2 seconds**. A
hung mount can only ever surface as a timeout, so if the handler is the slower of the two the
kubelet gives up while it is still waiting and the pod reports a hang rather than a failure,
which is the outcome the internal timeout exists to prevent.

**Set `timeoutSeconds: 5` on both probes.** Kubernetes defaults it to **1**, which is shorter
than the internal timeout and therefore wrong: leaving it unset defeats this check. The
numbers, rather than the direction of the inequality, because the person who has to act on
this is reading these docs and not the source:

| Setting | Value | Why |
|---|---|---|
| `main.STORAGE_TIMEOUT_SECONDS` | 2 | The handler gives up here and answers 503 |
| probe `timeoutSeconds` | 5 | Comfortably longer, so the failure is a 503 and not a hang |
| probe `periodSeconds` | 10 or more | Longer than the handler's worst case, so probes cannot queue |

**This is the liveness probe too, and that is intended.** Once the check works, a hung mount
restarts the pod, and the restarted pod runs `init_db()` against the same mount and blocks
there, so it will not come Ready and will keep restarting. That is the correct outcome and
not an accident: a pod whose storage is gone cannot serve, and a container in
`CrashLoopBackOff` is visible to every alert a library has, where a pod that is 1/1 Ready
and serving nothing is visible to none of them. It also recovers on its own the moment the
mount does. What would be wrong is answering 200 while the data is unreachable, which is what
happened for 39 hours.

## Errors

`{"detail": ...}`, where `detail` is a **string** for a raised `HTTPException` and an
**array of per-field objects** for a 422. A non-JSON body is possible too, from a reverse
proxy's own error page. The frontend's mutator flattens all three.

A browser navigating to a non-API path gets a styled HTML page instead; anything under
`/api` or `/auth` always answers JSON, because whatever is calling it is code. An unknown
`/api/*` path is a JSON 404. Without that it would fall through to the SPA mount and return
`index.html` with a 200, so a typo in a `fetch()` call would look like success.

| Code | Means |
|---|---|
| 400 | Understood and refused: not allowed in this state (no ISBN to refresh, already returned), or a value the route itself judged (an ISBN that is not one, a filter asking two questions at once) |
| 401 | No usable token, or from `/auth/login` wrong credentials |
| 403 | Authenticated but not permitted (non-admin, non-owner) |
| 404 | Absent, **or** invisible to this account |
| 409 | Conflicts with existing data (duplicate ISBN, book already on loan) |
| 413 | Upload over the size cap |
| 422 | Request body or query failed validation. `detail` is the array of per-field objects, and this is the only status that sends one |
| 429 | Rate-limited; carries `Retry-After` |
| 500 | A bug. Generic message only; the traceback is logged, never returned |

## Uploads

`multipart/form-data` with a single `file` field. The format is decided by the file's
**leading bytes**, not its name. JPEG, PNG and WebP are accepted, SVG is refused, and the
cap is 5 MB. A JPEG uploaded as `cover.png` is stored as `.jpg`. See
[security.md](security.md).
